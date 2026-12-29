// 電腦版 0.2.0 團隊主機(spec .claude/output/specs/team-shared-host-mvp-2026-12-08 §3.5、§6;設計 team-mvp-d0-2026-12-08 v2):
//   shell/team.js 的白名單與憑證、cloudcmd.js 的拒收碼、主行程的開關、畫面 renderer/team.js 在開關關著時一個入口都不開、字串與埋點兩份對得上。
// 部署鎖的分類另比兩份(有才比,同 api 白名單比對的慣例):runtime/team_host.py 的 LOCK_POLICY／VERSIONED(BLAVE_RUNTIME_DIR 可指到別棵),
// api openclaw/deploy_lock.py 的 LOCK_POLICY(BLAVE_API_DIR)。不起 Electron、不打網路。
// 跑法:node tests/check_shell_team.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let red = 0; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  ← " + JSON.stringify(d).slice(0, 600))); if (!ok) red++; };
const read = (p) => fs.readFileSync(p, "utf8");
// 畫面裡排的長計時器(團隊資格問失敗後的重問)不讓這支測試多等:1 秒以上的 unref
const stU = (f, ms) => { const h = setTimeout(f, ms); if (ms >= 1000 && h.unref) h.unref(); return h; };
const teamSrc0 = () => read(path.join(R, "team.js"));
const STR = (() => { const box = {}; vm.runInNewContext(read(path.join(R, "strings.js")) + "\nthis.S = STRINGS;", box); return box.S; })();

(async () => { try {
  // ── shell/team.js:op 白名單、欄位形狀、憑證與 app_version 由主行程補、換帳號丟掉回應 ──
  const T = require(path.join(SHELL, "team.js"));
  const sent = []; let who = "A";
  const team = T.createTeam({ apiBase: "https://api.x", appVersion: "0.2.0", getCreds: () => ({ token: "tok" + who, appSecret: "sec", who }),
    post: async (u, b) => { sent.push({ u, b }); return { status: 200, body: { role: "none" } }; } });
  let r = await team.call("team", {});
  t("讀團隊打 /oauth/desktop/team,body 帶兩顆憑證與 app_version", r.ok && sent[0].u === "https://api.x/oauth/desktop/team" && sent[0].b.token === "tokA" && sent[0].b.app_secret === "sec" && sent[0].b.app_version === "0.2.0", sent[0]);
  r = await team.call("join_confirm", { request_id: 7, confirm_twd: 888, confirm_action: "start" });
  t("join_confirm 打子路徑、欄位照送", r.ok && sent[1].u.endsWith("/team/join_confirm") && sent[1].b.request_id === 7 && sent[1].b.confirm_action === "start");
  r = await team.call("join_confirm", { request_id: 8, confirm_twd: 888, confirm_action: "start", enable_host: true });
  t("join_confirm 收 enable_host:true(第一次同意同一個請求開主機);false 或字串不收", r.ok && sent[2].b.enable_host === true && (await team.call("join_confirm", { request_id: 8, enable_host: "yes" })).code === "BAD_ARGS");
  const n0 = sent.length;
  t("表外的 op 不送(preview／apply／token 換新／單獨開主機都不在 v2 的畫面上)", (await Promise.all(["preview", "apply", "cancel", "token/rotate", "token/cancel", "host/enable", "../plan/start"].map((op) => team.call(op, {})))).every((x) => x.code === "BAD_ARGS") && sent.length === n0);
  t("表外的欄位、形狀不對的值不送;憑證欄位畫面塞不進來", (await team.call("remove", { member_key: "m1", token: "evil" })).code === "BAD_ARGS" && (await team.call("join_confirm", { confirm_action: "free" })).code === "BAD_ARGS"
    && (await team.call("remove", { member_key: "x1" })).code === "BAD_ARGS" && (await team.call("rename", { name: "" })).code === "BAD_ARGS" && sent.length === n0);
  const slow = T.createTeam({ apiBase: "", appVersion: "0.2.0", getCreds: () => ({ token: "t" + who, appSecret: "s", who }), post: async () => { who = "B"; return { status: 200, body: { role: "owner" } }; } });
  who = "A"; t("在途時換了帳號:回應丟掉(ACCOUNT_CHANGED),上一個帳號的團隊不畫給下一個人", (await slow.call("team", {})).code === "ACCOUNT_CHANGED"); who = "A";
  const it = T.interpret;
  t("interpret:PAY_CONFIRM_REQUIRED 帶報價、只留畫面要的欄", (() => { const x = it({ status: 409, body: { error_code: "PAY_CONFIRM_REQUIRED", quote: { action: "schedule", amount_twd: 888, next_charge_at: "2026-12-20T00:00:00Z", member_cancelled: true, card_last4: "4242" } } });
    return x.code === "PAY_CONFIRM_REQUIRED" && x.quote.action === "schedule" && x.quote.amount_twd === 888 && x.quote.member_cancelled === true && !("card_last4" in x.quote); })());
  t("interpret:TEAM_PAY_FAILED 的 cause、TEAM_PAY_REFUSED 的 reason、UPDATE_APP、401、429、5xx、連不上", it({ status: 402, body: { error_code: "TEAM_PAY_FAILED", cause: "declined" } }).cause === "declined"
    && it({ status: 403, body: { error_code: "TEAM_PAY_REFUSED", reason: "PAYER_NO_CARD" } }).reason === "PAYER_NO_CARD" && it({ status: 409, body: { error_code: "UPDATE_APP" } }).code === "UPDATE_APP"
    && it({ status: 401, body: {} }).code === "INVALID_CREDENTIALS" && it({ status: 429 }).code === "RATE_LIMITED" && it({ status: 502 }).code === "OFFLINE" && it(null).code === "OFFLINE"
    && it({ status: 400, body: { error_code: "<script>" } }).code === "BAD_RESPONSE");

  // ── balance.js:成員只拿到團隊池狀態與付款人名字(不含建立者的錢);建立者多一個團隊池已用 %(api feat/team-ai a533afdd)──
  const B = require(path.join(SHELL, "balance.js"));
  const bm = B.interpret({ status: 200, body: { payer: "team", payer_name: "阿哲", team_ai_credit: { state: "low" }, balance: 999, card_last4: "4242" } });
  const bo = B.interpret({ status: 200, body: { balance: 120, team_ai_credit: { state: "ok", used_pct: 61.6 } } });
  t("balance:成員 → payer team、狀態、名字,沒有餘額與卡;建立者 → teamPct;沒團隊 → teamPct null", bm.payer === "team" && bm.teamCredit === "low" && bm.payerName === "阿哲" && !("balance" in bm) && !("last4" in bm)
    && bo.balance === 120 && bo.teamPct === 62 && B.interpret({ status: 200, body: { balance: 1 } }).teamPct === null);
  const appSrc0 = read(path.join(R, "app.js"));
  t("503 PAYER_UNAVAILABLE:開關開著才認,給稍後再試那句、沒有綁卡儲值鈕", /typeof teamOn === "function" && teamOn\(\) && \/\^API Error: 503\\b\/\.test\(text \|\| ""\) && \/PAYER_UNAVAILABLE\/\.test\(text \|\| ""\)\) return \{ text: t\("team\.payerNa"\) \};/.test(appSrc0));

  // ── cloudcmd.js:部署鎖與版本的拒收碼(api 事前檢查 + 機器 ack 的字串)──
  const C = require(path.join(SHELL, "cloudcmd.js"));
  const lockApi = C.interpret({ status: 409, body: { error_code: "DEPLOY_LOCKED", holder_name: "小明", retry_after_min: 4 } });
  t("api 409 DEPLOY_LOCKED 不當成主機沒在跑", lockApi.code === "DEPLOY_LOCKED" && lockApi.lock.name === "小明" && lockApi.lock.min === 4 && C.KIND.DEPLOY_LOCKED === "undelivered");
  t("api 409 TOKEN_ROTATING(憑證換新中擋綁金鑰)不當成主機沒在跑、算沒送出;雲端錯誤句照 api 的字", C.interpret({ status: 409, body: { error_code: "TOKEN_ROTATING", message: "x" } }).code === "TOKEN_ROTATING" && C.KIND.TOKEN_ROTATING === "undelivered"
    && /if \(e === "TOKEN_ROTATING"\) return t\("tr\.cloud\.tokenRotating"\);/.test(read(path.join(R, "trade.js"))) && STR.zh["tr.cloud.tokenRotating"] === "連線憑證換新中，換完再連接。" && STR.en["tr.cloud.tokenRotating"] === "The machine credential is being renewed. Connect after it finishes.");
  // 稽核 P2-2:TEAM_HOST_ACCESS_LOST 與其他帶碼的 409 不吞成主機沒在跑
  t("409 TEAM_HOST_ACCESS_LOST 照碼、算沒送出;別的帶碼 409 照碼;MACHINE_NOT_RUNNING 與沒帶碼的照舊", C.interpret({ status: 409, body: { error_code: "TEAM_HOST_ACCESS_LOST" } }).code === "TEAM_HOST_ACCESS_LOST" && C.KIND.TEAM_HOST_ACCESS_LOST === "undelivered"
    && C.interpret({ status: 409, body: { error_code: "EVICT_PENDING" } }).code === "EVICT_PENDING" && C.interpret({ status: 409, body: { error_code: "MACHINE_NOT_RUNNING", machine_state: "starting" } }).machineState === "starting"
    && C.interpret({ status: 409, body: { error_code: "<x>" } }).code === "BAD_RESPONSE"
    && /if \(e === "TEAM_HOST_ACCESS_LOST"\) \{ const c = [^\n]*\n[^\n]*\n\s*return t\(kind === "stop" && !\(own && trOwnHalted\(acct\)\) \? \(own \? "own\.selfStop" : "own\.teamStop"\) : !own \? "team\.accessLost" : kind === "save" \? "own\.selfSave" : "own\.self"\); \}/.test(read(path.join(R, "trade.js"))));
  // 團隊主機的 Hyperliquid 只有擁有者能操作(api feat/028-hl-owner-only-api)
  t("403 NOT_TEAM_OWNER 照碼、算沒送出、有自己的句子", C.interpret({ status: 403, body: { error_code: "NOT_TEAM_OWNER" } }).code === "NOT_TEAM_OWNER" && C.KIND.NOT_TEAM_OWNER === "undelivered"
    && /NOT_TEAM_OWNER[^\n]*t\("team\.ownerOnly"\)/.test(read(path.join(R, "trade.js"))) && !!STR.zh["team.ownerOnly"] && !!STR.en["team.ownerOnly"]);
  // 稽核 P2-3:連接交易所、群益／永豐開通也認團隊拒收(api 409 與機器拒收句),畫面照碼出字
  { const apiLock = { ok: false, error: "DEPLOY_LOCKED", kind: "undelivered", lock: { name: "小明", owner: false, min: 3 } }, mLock = { ok: false, kind: "rejected", error: 'RuntimeError: DEPLOY_LOCKED: "小明" 正在操作，請稍後再試（約 3 分鐘後自動放開）' };
    const c1 = C.interpretConnect(apiLock, {}), c2 = C.interpretConnect(mLock, {}), CC = require(path.join(SHELL, "cloud_capital.js"));
    const k1 = CC.interpret(apiLock), k2 = CC.interpret(mLock);
    const tr0 = read(path.join(R, "trade.js")), cap0 = read(path.join(R, "capital.js")), sp0 = read(path.join(R, "sinopac.js"));
    t("連接交易所:部署鎖(api 409／機器拒收句)→ UNDELIVERED 帶 team,不把 runtime 原句塞進框", c1.code === "UNDELIVERED" && c1.detail.team.code === "DEPLOY_LOCKED" && c2.code === "UNDELIVERED" && c2.detail.team.name === "小明"
      && /machineState: d\.machineState, team: d\.team \}, "connect", "cloud"\)/.test(tr0));
    t("群益／永豐開通:cloud_capital interpret 同樣帶 team;capMsgText 與永豐框底接上", k1.code === "UNDELIVERED" && k1.team.code === "DEPLOY_LOCKED" && k2.team && k2.team.min === 3
      && /machineState: m\.machineState, team: m\.team \}, "connect", "cloud"\)/.test(cap0) && /team: r\.team \}\);/.test(sp0) && /tmMsg && view === "f" \? tmMsg/.test(sp0)); }
  t("一般 409 照舊是 MACHINE_NOT_RUNNING", C.interpret({ status: 409, body: { machine_state: "stopped" } }).code === "MACHINE_NOT_RUNNING");
  const rj = (e) => C.teamRefusal({ ok: false, kind: "rejected", error: e });
  const a = rj('RuntimeError: DEPLOY_LOCKED: "Ray \\"R\\"" 正在操作，請稍後再試（約 3 分鐘後自動放開）'), b2 = rj("RuntimeError: DEPLOY_LOCKED: 建立者 正在操作，請稍後再試（約 1 分鐘後自動放開）");
  t("機器的 DEPLOY_LOCKED:名字是 JSON 字串(含跳脫的引號)、建立者、分鐘", a && a.code === "DEPLOY_LOCKED" && a.name === 'Ray "R"' && a.min === 3 && b2 && b2.owner === true && b2.name === null, [a, b2]);
  const c = rj('RuntimeError: CONFIG_CHANGED: 設定已被 "佳穎" 改過，請重新載入'), u = rj("RuntimeError: UPDATE_APP: 這台是團隊主機，存設定要先更新 App（指令沒帶 config_version）");
  t("機器的 CONFIG_CHANGED、UPDATE_APP", c && c.code === "CONFIG_CHANGED" && c.name === "佳穎" && u && u.code === "UPDATE_APP");
  t("名字截 20 字;別的拒收不認", rj('RuntimeError: CONFIG_CHANGED: 設定已被 "' + "長".repeat(40) + '" 改過').name.length === 20 && rj("ValueError: BAD_ROUTE: x") === null && C.teamRefusal({ ok: true }) === null);
  // 存檔版本是機器設定的內容雜湊(runtime team_host.config_hash = sha256 hexdigest 前 16 位),不是整數
  const HEX = "a1b2c3d4e5f60718";
  t("ack 帶回 team_config_version(hex 字串)才往上交;整數、大寫、api 的 config_version(workspace VERSION)都不認", C.interpretAck({ status: 200, body: { status: "done", ok: true, result: "x", team_config_version: HEX } }).configVersion === HEX
    && !("configVersion" in C.interpretAck({ status: 200, body: { status: "done", ok: true, team_config_version: 5 } })) && !("configVersion" in C.interpretAck({ status: 200, body: { status: "done", ok: true, team_config_version: "ABC" } }))
    && !("configVersion" in C.interpretAck({ status: 200, body: { status: "done", ok: true } })) && !("configVersion" in C.interpretAck({ status: 200, body: { status: "done", ok: true, config_version: HEX } })));

  // ── 部署鎖分類兩份對得上(有才比):外殼送得出去的雲端指令都要在 LOCK_POLICY 裡、兩邊同值 ──
  const trSrc = read(path.join(R, "trade.js")), envCmds = JSON.parse("[" + /const ENV_CLOUD_CMDS = \[([^\]]*)\]/.exec(trSrc)[1] + "]");
  const policy = (src) => { const m = /LOCK_POLICY = \{([\s\S]*?)\n\}/.exec(src); return m ? Object.fromEntries([...m[1].matchAll(/"([a-z_]+)": "(lock|free)"/g)].map((x) => [x[1], x[2]])) : null; };
  const rtPy = path.join(process.env.BLAVE_RUNTIME_DIR || path.join(__dirname, "..", "runtime"), "team_host.py");
  if (fs.existsSync(rtPy)) {
    const src = read(rtPy), rt = policy(src), ver = /VERSIONED = \(([^)]*)\)/.exec(src);
    t("外殼的雲端指令每一個都在 runtime LOCK_POLICY 裡", !!rt && envCmds.every((k) => rt[k]), envCmds.filter((k) => !rt || !rt[k]));
    t("要帶 config_version 的指令 = runtime VERSIONED", !!ver && JSON.stringify([...ver[1].matchAll(/"([a-z_]+)"/g)].map((x) => x[1])) === JSON.stringify(C.TEAM_VERSIONED));
    // 用 runtime 真的雜湊跑一次:機器算出來的版本,電腦版的檢查(cloud.js、cloudcmd ack)都收
    const tmp = fs.mkdtempSync(path.join(require("os").tmpdir(), "tcv-")); fs.mkdirSync(path.join(tmp, "state"));
    const py = require("child_process").spawnSync(process.env.PYTHON || "python3", ["-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import team_host; print(team_host.config_hash(sys.argv[2]))", path.dirname(rtPy), path.join(tmp, "state")], { encoding: "utf8" });
    fs.rmSync(tmp, { recursive: true, force: true });
    const real = (py.stdout || "").trim();
    t("runtime config_hash 算出的版本(" + real + "),電腦版 cloud.js 與 ack 都收", require(path.join(SHELL, "cloud.js")).TEAM_CV_RE.test(real) && C.interpretAck({ status: 200, body: { status: "done", ok: true, team_config_version: real } }).configVersion === real, py.stderr);
  } else console.log("SKIP  runtime/team_host.py 還不在這棵(L1 批進 main 之後才比;BLAVE_RUNTIME_DIR 可指別棵)");
  const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "deploy_lock.py");
  if (fs.existsSync(apiPy) && fs.existsSync(rtPy)) {
    const api = policy(read(apiPy)), rt = policy(read(rtPy));
    t("外殼的雲端指令在 api LOCK_POLICY(L2)與 runtime 同值", !!api && envCmds.every((k) => api[k] && api[k] === rt[k]), envCmds.filter((k) => !api || api[k] !== rt[k]));
  } else console.log("SKIP  api openclaw/deploy_lock.py 不在旁邊(L2 批;BLAVE_API_DIR 可指別棵)");

  // ── 主行程:0.2.0 起開關開著(能不能用另看 api eligible);關著時 team IPC 一律拒、cloud-send 不加版本、team_* 埋點不轉送 ──
  const mainSrc = read(path.join(SHELL, "main.js"));
  t("TEAM_ON 0.2.0 起開著", /^const TEAM_ON = true;$/m.test(mainSrc));
  t("team IPC 照開關;feature-flags 帶 team", /handle\("team", \(_e, op, fields\) => \(TEAM_ON \? teamHost\(\)\.call\(op, fields\) : \{ ok: false, code: "TEAM_OFF" \}\)/.test(mainSrc) && /team: TEAM_ON \}\), \{ cloudHandoff: false, userData: false, team: false \}/.test(mainSrc));
  t("cloud-send 只在開關開著、而且是 amounts／execution 時帶 team_config_version(不是 config_version);拒收碼另帶 team", /const cv = TEAM_ON && require\("\.\/cloudcmd"\)\.TEAM_VERSIONED\.indexOf\(cmd\) >= 0 && typeof configVersion === "string" && require\("\.\/cloud"\)\.TEAM_CV_RE\.test\(configVersion\) \? \{ team_config_version: configVersion \} : \{\};/.test(mainSrc) && /if \(TEAM_ON && r && !r\.ok\)/.test(mainSrc));
  t("track-event 開關關著不轉送 team_*", /\(TEAM_ON \|\| !teamTmName\(ev\)\)/.test(mainSrc));
  // 開關可注入:把主行程那幾行原樣取出,TEAM_ON 給 true／false 各跑一次(開關兩邊都測,不只看字面)
  { const line = (re) => { const m = re.exec(mainSrc); if (!m) throw new Error("main.js 找不到 " + re); return m[0]; };
    const teamLine = line(/  handle\("team", [^\n]+/), flagLine = line(/  handle\("feature-flags", [^\n]+/);
    const cvLine = line(/    const cv = TEAM_ON && [^\n]+/), rfLine = line(/    if \(TEAM_ON && r && !r\.ok\) [^\n]+/), evLine = line(/  ipcMain\.on\("track-event", [^\n]+/);
    const C2 = require(path.join(SHELL, "cloudcmd.js")), CL2 = require(path.join(SHELL, "cloud.js"));
    const req = (m) => (m === "./cloudcmd" ? C2 : m === "./cloud" ? CL2 : m === "./telemetry" ? { FROM_RENDERER: ["team_action", "lib_pick"] } : null);
    const main = (on) => {
      const reg = {}, handle = (ch, fn, denied) => { reg[ch] = { fn, denied }; }, calls = [];
      new Function("handle", "TEAM_ON", "teamHost", "cloudHandoffOn", "USER_DATA_ON", teamLine + "\n" + flagLine)(handle, on, () => ({ call: (op) => (calls.push(op), { ok: true, body: { eligible: true } }) }), () => false, false);
      const send = new Function("TEAM_ON", "require", "cmd", "configVersion", "r", cvLine + "\n" + rfLine + "\nreturn { cv, r };");
      const sent = [], ipc = {};
      new Function("ipcMain", "fromOurPage", "USER_DATA_ON", "udTmName", "TEAM_ON", "teamTmName", "tm", "require", evLine)({ on: (ch, f) => { ipc[ch] = f; } }, () => true, true, () => false, on,
        (ev) => typeof ev === "string" && ev.indexOf("team_") === 0, () => ({ track: (e) => sent.push(e) }), req);
      return { reg, calls, send: (cmd, cv, r) => send(on, req, cmd, cv, r), track: (ev) => { ipc["track-event"]({}, ev, {}); return sent.slice(); } };
    };
    const lockErr = { ok: false, kind: "rejected", error: 'RuntimeError: DEPLOY_LOCKED: "小明" 正在操作，請稍後再試（約 3 分鐘後自動放開）' };
    const res = {};
    for (const on of [true, false]) {
      const m = main(on), k = on ? "on" : "off";
      res[k] = { team: m.reg.team.fn(null, "team", {}), calls: m.calls.length, flag: m.reg["feature-flags"].fn().team, denied: m.reg["feature-flags"].denied.team,
        cv: m.send("amounts", "a1b2c3d4e5f60718", { ok: true }).cv, cvHalt: m.send("halt", "a1b2c3d4e5f60718", { ok: true }).cv,
        rf: !!m.send("amounts", null, Object.assign({}, lockErr)).r.team, ev: m.track("team_action"), evOther: m.track("lib_pick") };
    }
    t("開關開著:team IPC 轉給 api、feature-flags 帶 team:true、amounts 帶 team_config_version(halt 不帶)、拒收碼帶 team、team_* 埋點轉送",
      res.on.calls === 1 && res.on.team.ok === true && res.on.flag === true && res.on.denied === false && res.on.cv.team_config_version === "a1b2c3d4e5f60718" && !("team_config_version" in res.on.cvHalt)
      && res.on.rf === true && res.on.ev.indexOf("team_action") >= 0, res.on);
    t("開關關著:team IPC 回 TEAM_OFF 不打 api、feature-flags 帶 team:false、不帶版本、拒收不帶 team、team_* 埋點不轉送,別的照送",
      res.off.calls === 0 && res.off.team.code === "TEAM_OFF" && res.off.flag === false && JSON.stringify(res.off.cv) === "{}" && res.off.rf === false
      && res.off.ev.indexOf("team_action") < 0 && res.off.evOther.indexOf("lib_pick") >= 0, res.off); }
  const html = read(path.join(R, "index.html"));
  t("設定的「團隊」分類預設 hidden、排在帳號與方案與隱私之間", /data-set-cat="plan"[^\n]*\n[\s\S]*?data-set-cat="team" data-i18n="team\.cat" hidden><\/button>\s*\n\s*<!--[^\n]*-->\s*\n\s*<button type="button" class="set-cat" data-set-cat="priv"/.test(html));

  // ── 畫面:開關關著(feature-flags 沒給 team)時,每個入口回「不是團隊」,呼叫點走原本那條 ──
  const mkCtx = (flags) => {
    const el = () => ({ hidden: true, setAttribute() {}, getAttribute: () => null, querySelector: () => null, classList: { add() {}, remove() {}, contains: () => false }, appendChild() {}, append() {}, dataset: {} });
    const mkBtn = () => { const b = { listeners: {}, dataset: {}, type: "", className: "", textContent: "", setAttribute() {}, addEventListener(k, f) { b.listeners[k] = f; } }; return b; };
    const ctx = { LANG: "zh", STRINGS: STR, acct: { payer: "team", payer_name: "阿哲", can_run: false }, hasToken: true, document: { querySelector: () => el(), activeElement: null, createElement: mkBtn },
      window: { blave: { featureFlags: async () => flags, team: async () => ({ ok: false, code: "TEAM_OFF" }) } }, $: () => el(), localStorage: { getItem: () => null, setItem() {} },
      trackEvent() { ctx.tracked = (ctx.tracked || 0) + 1; }, setCat() {}, console, Promise, setTimeout: stU };
    ctx.t = (k, v) => { let s = (STR.zh && STR.zh[k]) || k; if (v) for (const x in v) s = s.split("{" + x + "}").join(v[x]); return s; };
    vm.createContext(ctx); vm.runInContext(read(path.join(R, "team.js")), ctx); return ctx;
  };
  const off = mkCtx({ team: false }); await new Promise((r2) => setTimeout(r2, 5));
  const cloudTeam = { cloud: { code: "OK", team_host: { role: "member", owner_name: "阿哲" }, deploy_lock: { holder_name: "小明", remaining_s: 60, mine: false } } };
  const card = { set() { card.drawn = true; } };
  t("開關關著:成員付款、雲端頂列、停機句、事件欄、灰點、拒收句、402 卡全部不接手", off.teamPayer() === false && off.teamTbLead(cloudTeam) === null && off.teamTbEditing(cloudTeam) === null && off.teamStoppedText(cloudTeam) === null
    && off.teamEvWho(cloudTeam, { actor_name: "x" }) === null && off.teamNewDot(cloudTeam, false) === false && off.teamRefusalText({ team: { code: "DEPLOY_LOCKED", name: "x", min: 2 } }) === null
    && off.teamPayerEmptyCard(card) === false && !card.drawn && off.teamPlanRows({}) === false && off.teamCloudWait() === null && !off.tracked);
  const on = mkCtx({ team: true }); await new Promise((r2) => setTimeout(r2, 5)); vm.runInContext("TEAM.eligible = true", on);   // api 說這個帳號能用(eligible 另測)
  t("開關開著:成員看到「團隊主機（阿哲）」與「小明正在修改」,名字與中文之間不補多餘空格", on.teamTbLead(cloudTeam) === "團隊主機（阿哲）" && on.teamTbEditing(cloudTeam) === "小明正在修改");
  t("英數名字代入時補中英之間的空格(copy.md 標點 13)", on.teamTbEditing({ cloud: { code: "OK", team_host: { role: "owner" }, deploy_lock: { holder_name: "Ray", remaining_s: 9, mine: false } } }) === "Ray 正在修改");
  t("自己拿著鎖時不出「正在修改」;單人主機事件列不加操作者欄", on.teamTbEditing({ cloud: { code: "OK", team_host: { role: "owner" }, deploy_lock: { holder_name: "Ray", remaining_s: 9, mine: true } } }) === null && on.teamEvWho({ cloud: { code: "OK", team_host: null } }, { actor_name: "x" }) === null);
  // 團隊主機的回報讀不到存檔版本(team_config_version null):envApi 不呼叫主行程、回 CFG_UNREAD;句子帶〔重新載入〕
  { const trSrc0 = read(path.join(R, "trade.js")), envSrc = trSrc0.slice(trSrc0.indexOf("function envApi("), trSrc0.indexOf("function envCloudList("));
    // 雲端狀態照 api 真的形狀走 cloud.js 的 interpret:版本在 team_host.team_config_version(api deploy_lock.cloud_state_fields)
    const CL = require(path.join(SHELL, "cloud.js")), now = Math.floor(Date.now() / 1000);
    const status = (cv) => { const c = CL.interpret({ status: 200, body: { machine: { state: "running" }, portfolio: { ts: now }, portfolio_stale: false,
      team_host: { role: "member", owner_name: "阿哲", owner_uid: 7, team_config_version: cv } } }); return { cloud: c, report: c.report }; };
    const sent = [];
    let cur = null;
    const host = { cloudStatus: async () => cur, cloudSend: async (...a) => { sent.push(a); return { ok: true }; } };
    const ctx = { ENV_CLOUD_CMDS: ["amounts", "execution", "halt"], ENV_API: [], teamOn: on.teamOn, teamCloud: on.teamCloud, srnShown: null };
    vm.createContext(ctx); vm.runInContext(envSrc + "\nthis.api = envApi('cloud', HOST);", Object.assign(ctx, { HOST: host }));
    cur = status(null); await ctx.api.tradeStatus(); const r1 = await ctx.api.tradeSend("amounts", { amounts: {} }, null);
    const r2 = await ctx.api.tradeSend("halt", {}, null);
    cur = status(4); await ctx.api.tradeStatus(); const r4 = await ctx.api.tradeSend("amounts", { amounts: {} }, null);
    cur = status(HEX); await ctx.api.tradeStatus(); const r3 = await ctx.api.tradeSend("amounts", { amounts: {} }, null);
    t("cloud.js 留住 team_host 的 owner_uid 與 hex 版本;整數版本當讀不到", cur.cloud.team_host.owner_uid === 7 && cur.cloud.team_host.team_config_version === HEX && status(4).cloud.team_host.team_config_version === null);
    t("團隊主機讀不到存檔版本(null、整數):amounts 不送出、回 CFG_UNREAD;暫停照送;讀得到版本照送並帶上同一個 hex", r1.ok === false && r1.team && r1.team.code === "CFG_UNREAD" && r4.ok === false && r2.ok === true && r3.ok === true
      && sent.length === 2 && sent[0][0] === "halt" && sent[1][0] === "amounts" && sent[1][3] === HEX, { r1, sent });
    const tx = on.teamRefusalText(r1);
    t("讀不到存檔版本那句 + 〔重新載入〕", tx === "讀不到主機上的設定，重新載入後再改。" && !!on.teamErrBtn && /rf\.code === "CONFIG_CHANGED" \|\| rf\.code === "CFG_UNREAD"\) && onReload/.test(teamSrc0())); }
  // 策略頁頭〔儲存〕直送失敗(portfolio.js spPaintNote,沒有框可重開):讀不到存檔版本那句旁邊也要有〔重新載入〕,按了清掉那句並重讀
  { const pf = read(path.join(R, "portfolio.js")), i = pf.indexOf("function spPaintNote("), body = pf.slice(i, pf.indexOf("\nfunction ", i + 10));
    const tx = on.teamRefusalText({ team: { code: "CFG_UNREAD", name: null, owner: false } }), node = { kids: [], classList: { remove() {}, toggle() {} }, set textContent(v) { node.kids = v ? [v] : []; }, append(...a) { node.kids.push(...a); } };
    let reloaded = 0, repainted = 0;
    const pc = { $: () => node, t: on.t, trEl: () => ({}), teamErrBtn: on.teamErrBtn, TR_BAGS: { cloud: { spErr: tx } }, trTeamReload: () => { reloaded++; }, hoPaint: () => { repainted++; }, trOpen() {}, poOpen() {} };
    vm.createContext(pc); vm.runInContext(body + "\nthis.f = spPaintNote;", pc);
    pc.f({ text: tx, err: true });
    const btn = node.kids.find((k) => k && typeof k === "object" && k.listeners);
    if (btn) btn.listeners.click();
    t("策略頁頭:讀不到存檔版本那句接〔重新載入〕(同一支 teamErrBtn),按了清掉那句、重讀、重畫頁頭", node.kids[0] === tx && !!btn && btn.textContent === "重新載入"
      && reloaded === 1 && repainted === 1 && pc.TR_BAGS.cloud.spErr === null, node.kids);
    const n2 = { kids: [], classList: { remove() {}, toggle() {} }, set textContent(v) { n2.kids = v ? [v] : []; }, append(...a) { n2.kids.push(...a); } };
    pc.$ = () => n2; pc.f({ text: "別的失敗", err: true });
    t("策略頁頭:別的失敗句照舊只有字", n2.kids.length === 1 && n2.kids[0] === "別的失敗"); }
  t("拒收句:分鐘 ≥2、1 分鐘內、讀不到名字的版本衝突", on.teamRefusalText({ team: { code: "DEPLOY_LOCKED", name: "小明", min: 4 } }) === "小明正在修改團隊主機，約 4 分鐘後放開。" && on.teamRefusalText({ team: { code: "DEPLOY_LOCKED", name: "Ray", min: 1 } }) === "Ray 正在修改團隊主機，1 分鐘內放開。"
    && on.teamRefusalText({ team: { code: "CONFIG_CHANGED", name: null, owner: false } }) === "下單設定剛被改過，重新載入後再改。"
    && on.teamRefusalText({ team: { code: "DEPLOY_LOCKED", name: null, owner: false, min: 3 } }) === "有人正在修改團隊主機，約 3 分鐘後放開。");   // 讀不到名字寫「有人」,不寫「建立者」或「隊友」
  t("灰點:沒看過才亮;人在雲端那一邊就記成看過", on.teamNewDot(cloudTeam, false) === true);
  t("402 卡:reason 是 TEAM_PAYER_EMPTY 才講請建立者儲值,沒有鈕,只記一次埋點", (() => { let s = null; const cd = { set(x) { s = x; } }, n0 = on.tracked || 0; on.sysLz = (f) => f(); const r = { reason: "TEAM_PAYER_EMPTY" }; on.teamPayerEmptyCard(cd, r); on.teamPayerEmptyCard(cd, r);
    return !!s && s.text === "團隊的 Blave AI 額度用完了，這一輪沒有跑。請阿哲儲值。" && !s.label && on.tracked - n0 === 1; })());
  t("402 卡:別的不能跑原因不講儲值、不記 payer_empty 埋點(稽核 P2-5)", (() => { let s = null; const cd = { set(x) { s = x; } }, n0 = on.tracked || 0; on.teamPayerEmptyCard(cd, { reason: "PLAN_REQUIRED" });
    return !!s && s.text === "這一輪沒有跑，稍後再送一次。" && !s.label && on.tracked === n0; })());
  t("名字放在最後代入:名字裡寫 {m} 不會被換成分鐘數(稽核 P3-2)", on.teamRefusalText({ team: { code: "DEPLOY_LOCKED", name: "{m}", owner: false, min: 4 } }) === "{m}正在修改團隊主機，約 4 分鐘後放開。");
  t("讀不到建立者名字:頂列不出空括號、停機句與 402 卡換沒有名字的句子(稽核 P3-3)", on.teamTbLead({ cloud: { code: "OK", team_host: { role: "member", owner_name: null } } }) === "團隊主機"
    && on.teamStoppedText({ cloud: { code: "OK", team_host: { role: "member", owner_name: "" } } }) === "團隊主機停機中，等建立者開機。");

  // ── 〔強制放開〕的鈕字照放開之後會發生什麼(設計 SPEC §十):金額那兩處不說「並儲存」、也不替建立者按儲存;下單方式才說並重送 ──
  { const tr = read(path.join(R, "trade.js")), cf = /teamErrBtn\(opt\.err, ([^\n]*?)\) : null;/.exec(tr), bar = /teamErrBtn\(TR\.saveErr, ([\s\S]{0,700}?), trTeamReload\) : null;/.exec(tr);
    t("金額確認框與策略組合儲存列:放開後只收掉錯誤、焦點回〔儲存〕,不 click、鈕字不是「並儲存」;下單方式帶 saveToo", !!cf && !!bar && !/\.click\(\)/.test(cf[1] + bar[1]) && !/, true$/.test(cf[1])
      && /teamErrBtn\(S\.exec\.err, \(\) => \{ if \(!S\.execLast \|\| S\.sending\.execution \|\| ENV\.cur !== S\.env\) return false; trExecSend\(S\.execLast\); return true; \}, trTeamReload, true\)/.test(tr)
      && /if \(again\(\) === false\) srSay\(t\("team\.err\.busy"\)\);/.test(teamSrc0()) && STR.zh["team.lock.force"] === "強制放開" && STR.zh["team.lock.forceSave"] === "強制放開並儲存"); }
  t("沒有共用主機的團隊才出 rm.plain／lv.plain(共用中的框只讀一句)", /if \(!on\) \{ teamSimpleAsk\(\{ title: tt\("team\.rm\.t", \{ name \}\), lines: \[t\("team\.rm\.plain"\)\]/.test(teamSrc0()) && /lines: \[t\(host \? "team\.lv\.key" : "team\.lv\.plain"\)\]/.test(teamSrc0()));

  // ── 稽核 P1-2:成員開著帳號與方案頁、團隊讀取失敗時不可以無限重打(teamPlanRows → teamLoad → planPaint → teamPlanRows)──
  { let calls = 0; const node = { hidden: false, setAttribute() {}, getAttribute: () => null, querySelector: () => null, classList: { add() {}, remove() {} }, appendChild() {}, append() {}, dataset: {} };
    const ctx = { LANG: "zh", STRINGS: STR, acct: { payer: "team", payer_name: "阿哲", plan: {} }, hasToken: true, document: { querySelector: () => node, activeElement: null, createElement: () => ({ dataset: {}, setAttribute() {}, addEventListener() {}, appendChild() {}, append() {} }) },
      window: { blave: { featureFlags: async () => ({ team: true }), team: async () => { calls++; return calls > 5 ? new Promise(() => {}) : { ok: false, code: "OFFLINE" }; } } }, $: () => node, localStorage: { getItem: () => null, setItem() {} },
      trackEvent() {}, setCat() {}, console, Promise, setTimeout: stU, Date };
    ctx.t = (k) => k;
    ctx.planPaint = () => { ctx.teamPlanRows({ appendChild() {} }); };   // 真的 planPaint 也會再走一次 teamPlanRows
    vm.createContext(ctx); vm.runInContext(read(path.join(R, "team.js")), ctx); await new Promise((r) => setTimeout(r, 5)); vm.runInContext("TEAM.eligible = true", ctx);
    // 舊寫法會一直重打:第 6 次起假的 IPC 不回(不卡住這支測試),照樣看得出打了幾次
    ctx.planPaint(); for (let i = 0; i < 20; i++) await new Promise((r) => setTimeout(r, 1));
    t("帳號與方案頁:團隊讀取失敗後不再自己重打(同時一個請求、失敗後冷卻)", calls === 1, calls);
    const T0 = vm.runInContext("TEAM", ctx), E0 = vm.runInContext("TEAM_ERR", ctx);
    T0.failAt = Date.now() - 61 * 1000; ctx.planPaint(); for (let i = 0; i < 20; i++) await new Promise((r) => setTimeout(r, 1));
    t("冷卻過了才再試一次", calls === 2, calls);
    // 稽核 P2-1:換帳號清掉上一個帳號的團隊(含邀請連結),在途的回應回來也丟掉
    T0.data = { role: "owner", invite: { token: "1.abcdefgh" } }; E0.text = "x"; ctx.teamReset();
    t("換帳號:teamReset 清掉團隊、用量、拒收句記憶", T0.data === null && T0.usage === null && T0.failAt === 0 && E0.text === null);
    let release; ctx.window.blave.team = () => new Promise((r) => { release = r; });
    const p = ctx.teamLoad(); ctx.teamReset(); release({ ok: true, body: { role: "owner", team: { name: "A 的團隊" } } }); await p;
    t("換帳號時在途的讀取回來不畫上去", T0.data === null); }
  t("每個作廢策略庫快取的地方(登入、登出、換帳號)都一起 teamReset", (() => { const a = read(path.join(R, "app.js")); return (a.match(/libInvalidate\(\); if \(typeof teamReset === "function"\) teamReset\(\);/g) || []).length === (a.match(/libInvalidate\(\)/g) || []).length; })());

  // ── 扣款日過了、還沒扣到:帳戶頁寫「扣款確認中」,移除框不出「用到 {d}」;兩處都不印過去的日期 ──
  { const mk = (tag) => { const e = { tag, kids: [], textContent: "", className: "", dataset: {}, setAttribute() {}, addEventListener() {}, appendChild(c) { e.kids.push(c); return c; }, append(...c) { e.kids.push(...c); } }; return e; };
    const cx = { acct: { payer: "team", payer_name: "阿哲", plan: {} }, document: { createElement: mk, documentElement: {}, querySelector: () => null }, window: { blave: { featureFlags: async () => ({ team: true }), team: async () => ({ ok: false, code: "OFFLINE" }) } }, localStorage: { getItem: () => null }, trackEvent() {}, console, Promise, setTimeout: stU, Date };
    vm.createContext(cx); vm.runInContext(read(path.join(R, "strings.js")) + "\n" + read(path.join(R, "i18n.js")) + "\n" + read(path.join(R, "team.js")), cx);
    vm.runInContext("setLang('zh'); teamPayer = () => true; teamEnsure = () => {}; TEAM.data = { role: 'owner', team: { name: '甲隊' }, team_host_detail: { enabled_at: '2026-12-01T00:00:00Z' } }; var asked; teamSimpleAsk = (o) => { asked = o; };", cx);
    const at = (h) => new Date(Date.now() + h * 3600e3).toISOString();
    const sub = (plan) => { cx.acct.plan = plan; const box = mk("div"); cx.teamPlanRows(box); const s = box.kids[0].kids[1].kids[0]; return s ? s.textContent : null; };
    const ahead = at(48), rm = (iso) => { cx.teamRemoveAsk({ name: "乙", member_key: "m", billing: { paid_by_owner: true, next_charge_at: iso } }, null); return cx.asked.more.filter((x) => typeof x === "string").length; };
    t("由團隊付款:還沒到照寫續扣日;過了寫「扣款確認中」;過了又是扣款失敗、已取消就不出小字", sub({ paid_until: ahead }) === cx.teamMD(ahead) + " 續扣" && sub({ paid_until: at(-1) }) === "扣款確認中"
      && sub({ paid_until: at(-1), failing: true }) === null && sub({ paid_until: at(-1), cancel_at_period_end: true }) === null && sub({}) === null, JSON.stringify([sub({ paid_until: ahead }), sub({ paid_until: at(-1) })]));
    t("移除成員框:還沒到講他用到哪天;過了那句不出(跟扣款失敗時一樣)", rm(ahead) === 3 && rm(at(-1)) === 2 && rm(null) === 2, JSON.stringify([rm(ahead), rm(at(-1)), rm(null)])); }

  // ── 稽核 P2-4:同意框的金額在外語面寫 TWD 附換算(pricing 外語面幣別第 4 點),zh 不變;鈕字只寫 TWD ──
  { const mk = (tag) => { const e = { tag, kids: [], textContent: "", className: "", dataset: {}, setAttribute() {}, addEventListener() {}, appendChild(c) { e.kids.push(c); return c; }, append(...c) { e.kids.push(...c); } }; return e; };
    const cx = { document: { createElement: mk, documentElement: {}, querySelector: () => null }, window: { blave: { featureFlags: async () => ({ team: true }) } }, localStorage: { getItem: () => null }, console, Promise, setTimeout: stU };
    vm.createContext(cx); vm.runInContext(read(path.join(R, "strings.js")) + "\n" + read(path.join(R, "i18n.js")) + "\n" + read(path.join(R, "team.js")), cx);
    const unitOf = (well, i) => well.kids[i].kids[1].kids[0].textContent;
    vm.runInContext("setLang('en')", cx); const en = vm.runInContext("teamWell({ action: 'start', amount_twd: 888 })", cx), enS = vm.runInContext("teamWell({ action: 'schedule', amount_twd: 888, next_charge_at: '2026-12-20T00:00:00Z' })", cx);
    vm.runInContext("setLang('zh')", cx); const zh = vm.runInContext("teamWell({ action: 'start', amount_twd: 888 })", cx);
    // 稽核 R-P2-1:有手訂價先用手訂價(pricing 外語面幣別:888 → 30 USD),跟方案頁、付款框同一個數字;沒有才 ÷ 匯率
    { const pv3 = read(path.join(R, "planv3.js")), cutFn = (name) => { const i = pv3.indexOf("function " + name + "("); let d = 0; for (let k = pv3.indexOf("{", i); k < pv3.length; k++) { if (pv3[k] === "{") d++; else if (pv3[k] === "}" && --d === 0) return pv3.slice(i, k + 1); } return ""; };
      vm.runInContext(cutFn("p3Pv") + "\n" + cutFn("p3Hand") + "\nvar pub = { plan: { v3: { agent: { monthly_twd: 888, annual_twd: 8880 }, addons: [], fx: { USD: { agent: { monthly: 30, annual: 300 }, addons: {} } } } } };", cx);
      vm.runInContext("setLang('en')", cx);
      const hand = unitOf(vm.runInContext("teamWell({ action: 'start', amount_twd: 888 })", cx), 0), rate = unitOf(vm.runInContext("teamWell({ action: 'resume', amount_twd: 1440 })", cx), 0);
      vm.runInContext("setLang('zh')", cx);
      t("同意框:888 有手訂價寫 about 30 USD(跟方案頁同一個數字);表上沒有的金額才 ÷ 匯率", /^TWD \(about[ \u00a0]30[ \u00a0]USD\)$/.test(hand) && /^TWD \(about[ \u00a0][0-9.]+[ \u00a0]USD\)$/.test(rate) && !/[ \u00a0]30[ \u00a0]/.test(rate), [hand, rate]); }
    t("同意框明細格:en 第一個金額寫 TWD 附換算、第二列不重複;schedule 換算接在每 30 天那一列;zh 只寫 TWD", /^TWD \(about[ \u00a0][0-9.,]+\u00a0USD\)$/.test(unitOf(en, 0)) && unitOf(en, 1) === "TWD"
      && /^TWD \(about[ \u00a0]/.test(unitOf(enS, 1)) && unitOf(zh, 0) === "TWD" && unitOf(zh, 1) === "TWD", [unitOf(en, 0), unitOf(en, 1), unitOf(enS, 1), unitOf(zh, 0)]); }

  // ── 稽核 S-2:成員的對話欄計費行不寫「從 Blave 餘額扣款」、方案狀態橫幅不出 ──
  { const a = read(path.join(R, "app.js")), pb = read(path.join(R, "planbanner.js"));
    t("成員:對話欄計費行換成誰付費、不出餘額;方案狀態橫幅不出", /if \(typeof teamPayer === "function" && teamPayer\(\)\) \{ \$\("mp-bill-rule"\)\.textContent = teamPayerLine\(\); \$\("mp-bill-sep"\)\.hidden = true; \$\("mp-bill-bal"\)\.hidden = true;/.test(a)
      && /!pbnHidden\(v\) && !\(typeof teamPayer === "function" && teamPayer\(\)\)/.test(pb) && on.teamPayerLine() === "由阿哲付費"); }

  // ── 設計視覺稽核 M1–M3、S1 ──
  { const src = teamSrc0(), css = read(path.join(R, "team.css")), body = src.slice(0, src.indexOf("function teamErrBtn("));
    // M1:團隊頁與框裡的文字鈕熱區 44(app.css .btn-quiet.hit44);錯誤行句尾的鈕(teamErrBtn)在別的頁,不在這一頁的列裡
    t("M1 團隊頁的每一顆文字鈕都帶 hit44(改名、重設、拒絕、移除、頁底、綁卡、重試、細節裡的檢查主機)", (body.match(/teamBtn\("btn-quiet[^"]*"/g) || []).length >= 10 && (body.match(/teamBtn\("btn-quiet"/g) || []).length === 0);
    // M2:頁面層錯誤用紅記號＋--ink-2(同框內 .m-err),放在團隊名正下方、新出現時捲到頂;整句紅字那一套拿掉
    t("M2 頁面錯誤:teamBoxErr(紅記號)插在 .tm-top 之後、新錯誤把內容區捲到頂;.tm-msg.is-err 拿掉", /const p = teamBoxErr\(TEAM\.msg\), top = box\.querySelector\("\.tm-top"\);/.test(src) && /if \(top\) top\.after\(p\); else box\.prepend\(p\);/.test(src)
      && /if \(TEAM\.msgNew\) \{ TEAM\.msgNew = false; const sc = box\.closest\("\.set-content"\); if \(sc\) sc\.scrollTop = 0; \}/.test(src) && !/is-err/.test(src + css) && /\.tm-pane \.m-err \{ display: flex;/.test(css));
    // M3:框內錯誤行排在〔細節〕之後、緊貼框腳:真的跑一次 teamBox,看 del-body 的最後一個子節點
    const kids = [], bodyEl = { appendChild(c) { kids.push(c); return c; }, querySelectorAll: () => [] };
    const bc = { $: (id) => (id === "del-body" ? bodyEl : null), confirmBox: (o) => { if (o.extra) kids.push(o.extra); if (o.details) kids.push("DETAILS"); } };
    vm.createContext(bc); vm.runInContext(src.slice(src.indexOf("function teamBox("), src.indexOf("function teamSimpleAsk(")) + "\nthis.f = teamBox;", bc);
    const errNode = { err: 1 }; bc.f({ title: "x", lines: [], ok: "y", more: ["a"], err: errNode, onOk() {} });
    t("M3 框內錯誤行在〔細節〕之後(最後一個),同意框與移除、關掉、退出框都走 err 不走 extra", kids[kids.length - 1] === errNode && kids.indexOf("DETAILS") === kids.length - 2
      && /err: teamBoxErr\(teamErrText\(r\)\), moreOpen, onOk: run/.test(src) && /err: err \? teamBoxErr\(err\) : null, onOk: \(\) => run\(q\)/.test(src) && !/extra: teamBoxErr/.test(src));
    // 錯誤行句尾的〔強制放開〕〔重新載入〕(teamErrBtn)也帶 hit44;共用的 .btn-quiet 不動
    { const eb = src.slice(src.indexOf("function teamErrBtn("), src.indexOf("\n}\n", src.indexOf("function teamErrBtn(")));
      t("錯誤行的〔強制放開〕〔重新載入〕兩顆都帶 hit44", (eb.match(/teamBtn\("btn-quiet hit44"/g) || []).length === 2 && (eb.match(/teamBtn\("btn-quiet"/g) || []).length === 0); }
    // S1:表頭「本期 AI」tooltip 觸發字熱區上下補到 44
    t("S1 本期 AI 的 tooltip 觸發字熱區 44 高", /\.tm-gl \.tipl::before \{[^}]*height: 44px;/.test(css)); }

  // ── Wei 第 30 條(設計 D0 §十第七輪):原因句照 沒有 Linux → 停機 → 沒回報 → 太舊 → 試用 → 沒卡 → 開關 只出第一句;
  //    名下主機那幾條看 api team_host_detail.machine_refusal;不接任何鈕(runtime 自己更新,〔更新雲端主機〕解不掉)──
  { const mk = (tag) => { const e = { tag, kids: [], textContent: "", className: "", dataset: {}, listeners: {}, hidden: false, classList: { add() {}, contains: () => false },
      setAttribute() {}, addEventListener(k, f) { e.listeners[k] = f; }, appendChild(c) { e.kids.push(c); return c; }, append(...c) { e.kids.push(...c.filter((x) => typeof x === "object")); },
      querySelector: () => null, querySelectorAll: () => [], contains: () => false, closest: () => null, after() {}, prepend(c) { e.kids.unshift(c); }, focus() { cx.document.activeElement = e; } }; return e; };
    const all = (e, out = []) => { out.push(e); (e.kids || []).forEach((k) => all(k, out)); return out; };
    const page = mk("div");
    Object.defineProperty(page, "textContent", { set() { page.kids = []; }, get: () => "" });   // teamPaint 每次先清空再畫
    page.querySelectorAll = (sel) => (sel === "[data-k]" ? all(page).filter((e) => e !== page && e.dataset.k) : []);
    const cx = { document: { createElement: mk, documentElement: {}, querySelector: () => null, activeElement: null }, window: { blave: { featureFlags: async () => ({ team: true }) } },
      localStorage: { getItem: () => null }, console, Promise, setTimeout: stU, Object, $: (id) => (id === "set-team" ? page : mk("div")), hasToken: true,
      TR_BAGS: { cloud: { st: null } }, acct: {}, planVars: () => ({}), planTrialOn: () => cx.trial, acctNoCard: () => cx.noCard, bindGo() {}, trackEvent() {}, srSay() {}, planPaint() {} };
    vm.createContext(cx); vm.runInContext(read(path.join(R, "strings.js")) + "\n" + read(path.join(R, "i18n.js")) + "\n" + read(path.join(R, "team.js")), cx); vm.runInContext("setLang('zh')", cx);
    const T = vm.runInContext("TEAM", cx), key = () => vm.runInContext("teamRefuseKey()", cx), src = read(path.join(R, "team.js"));
    const set = (o) => { cx.TR_BAGS.cloud.st = o.m ? { cloud: { code: "OK", machine: o.m } } : null; T.data = { role: "owner", team: { name: "A 的團隊" }, members: [], pending: [], team_host_detail: { enabled_at: null, machine_refusal: o.mr || null } };
      cx.trial = !!o.trial; cx.noCard = !!o.card; T.refused = o.off ? "TEAM_HOST_OFF" : null; };
    const MC = ["TEAM_HOST_NO_MACHINE", "TEAM_HOST_LINUX_ONLY", "TEAM_HOST_STOPPED", "TEAM_HOST_NO_REPORT", "TEAM_HOST_UPDATE_MACHINE"];
    const map = {}; for (const mr of MC) { set({ mr }); map[mr] = key(); }
    t("machine_refusal 五個碼各對到一句(沒主機與 Linux only 同一句、停機沿用 team.r.stopped、沒回報 team.r.noReport、太舊 team.r.update)", map.TEAM_HOST_NO_MACHINE === "team.r.noHost" && map.TEAM_HOST_LINUX_ONLY === "team.r.noHost"
      && map.TEAM_HOST_STOPPED === "team.r.stopped" && map.TEAM_HOST_NO_REPORT === "team.r.noReport" && map.TEAM_HOST_UPDATE_MACHINE === "team.r.update", map);
    t("TEAM_MACHINE_CODES 就是這五個碼(含 STOPPED、NO_REPORT)", JSON.stringify(vm.runInContext("TEAM_MACHINE_CODES", cx).slice().sort()) === JSON.stringify(MC.slice().sort()));
    { set({ mr: "constructor" }); const a = key(); set({}); T.refused = "toString"; const b = key(); T.refused = null;
      t("碼查表只認自己的鍵(Object.hasOwn):constructor／toString 不會變成原因句", a === null && b === null, { a, b }); }
    // api 的開關碼(share_refusal 先問開關)排在本機看到的主機狀態前面:開關一關著又停機,出的是「暫停開放」不是「開機後」
    const sw = [];
    for (const mr of ["TEAM_HOST_OFF", "TEAM_HOST_CUT"]) {
      set({ m: { state: "running", os_type: "windows" }, mr, trial: true, card: true }); sw.push(key());
      set({ m: { state: "none" }, mr, trial: true, card: true }); sw.push(key());
      set({ m: { state: "stopped" }, mr, trial: true, card: true }); sw.push(key());
      set({ m: { state: "running" }, mr, trial: true, card: true }); sw.push(key()); }
    t("開關一關著(TEAM_HOST_OFF)與開關二拉下(TEAM_HOST_CUT)都出「暫停開放」那句,排在沒有 Linux／停機／試用／沒卡前面", sw.length === 8 && sw.every((k) => k === "team.r.off"), sw);
    const seq = [];
    set({ m: { state: "stopped" }, mr: "TEAM_HOST_CUT", trial: true, card: true }); seq.push(key());
    set({ m: { state: "running", os_type: "windows" }, mr: "TEAM_HOST_NO_REPORT", trial: true, card: true, off: true }); seq.push(key());
    set({ m: { state: "stopped" }, mr: "TEAM_HOST_NO_REPORT", trial: true, card: true, off: true }); seq.push(key());
    set({ mr: "TEAM_HOST_STOPPED", trial: true, card: true, off: true }); seq.push(key());
    set({ m: { state: "running" }, mr: "TEAM_HOST_NO_REPORT", trial: true, card: true, off: true }); seq.push(key());
    set({ m: { state: "running" }, mr: "TEAM_HOST_UPDATE_MACHINE", trial: true, card: true, off: true }); seq.push(key());
    set({ m: { state: "running" }, trial: true, card: true, off: true }); seq.push(key());
    set({ m: { state: "running" }, card: true, off: true }); seq.push(key());
    set({ m: { state: "running" }, off: true }); seq.push(key());
    set({ m: { state: "running" } }); seq.push(key());
    t("原因句順序:開關(api)→ 沒有 Linux → 停機(本機看到的與 api 說的)→ 沒回報 → 太舊 → 試用 → 沒卡 → 本機記的開關 → 都過了不出", JSON.stringify(seq) === JSON.stringify(["team.r.off", "team.r.noHost", "team.r.stopped", "team.r.stopped", "team.r.noReport", "team.r.update", "team.r.trial", "team.r.card", "team.r.off", null]), seq);
    const et = (c) => vm.runInContext(`teamErrText({ ok: false, code: '${c}' })`, cx);
    t("409 沒回報／太舊／停機照碼出原因句(第七輪字面,兩語)", et("TEAM_HOST_NO_REPORT") === "主機一段時間沒有回報，成員還不能共用。過幾分鐘還是這樣，請聯繫我們。"
      && et("TEAM_HOST_UPDATE_MACHINE") === "主機程式會自動更新，更新後成員才能共用。" && et("TEAM_HOST_STOPPED") === "主機開機後，成員才能共用。"
      && STR.en["team.r.noReport"] === "Your machine hasn't reported in a while, so members can't share it yet. If this lasts more than a few minutes, contact us."
      && STR.en["team.r.update"] === "Your machine's software updates itself. Members can share it after that.");
    const btns = () => all(page).filter((e) => e.tag === "button" && (e.textContent === "更新雲端主機" || e.dataset.k === "upd"));
    const reason = () => all(page).find((e) => e.className === "tm-reason");
    const paintN = {};
    for (const mr of ["TEAM_HOST_NO_REPORT", "TEAM_HOST_UPDATE_MACHINE"]) { set({ m: { state: "running" }, mr, card: true }); vm.runInContext("teamPaint()", cx); const r = reason(); paintN[mr] = { text: r && r.textContent, kids: r ? r.kids.length : -1, btns: btns().length }; }
    set({ m: { state: "running" } }); T.msg = et("TEAM_HOST_UPDATE_MACHINE"); vm.runInContext("teamPaint()", cx); paintN.msg = btns().length; T.msg = null;
    t("沒回報與太舊都只出句子、不接任何鈕(原因行與頁面錯誤行;team.js 不再碰 upCloudUpdate)", paintN.TEAM_HOST_NO_REPORT.text === et("TEAM_HOST_NO_REPORT") && paintN.TEAM_HOST_NO_REPORT.kids === 0 && paintN.TEAM_HOST_NO_REPORT.btns === 0
      && paintN.TEAM_HOST_UPDATE_MACHINE.text === et("TEAM_HOST_UPDATE_MACHINE") && paintN.TEAM_HOST_UPDATE_MACHINE.kids === 0 && paintN.TEAM_HOST_UPDATE_MACHINE.btns === 0
      && paintN.msg === 0 && !/upCloudUpdate|teamUpd|up\.cloud\.go/.test(src), paintN);
    // 同意框(開放團隊主機)送出時才被名下主機那幾條 409 擋:框關掉、記在 machine_refusal,一律不進 TEAM.refused(稽核 M16);讀不到 team_host_detail 也一樣
    const join409 = async (code, noDetail, rid = 5) => {
      set({ m: { state: "running" } }); if (noDetail) delete T.data.team_host_detail;
      T.data.pending = [{ request_id: 5, name: "小明", requested_at: null }, { request_id: 6, name: "小華", requested_at: null }]; cx.document.activeElement = null;
      let closed = 0, box = null; const replies = [{ ok: false, code: "PAY_CONFIRM_REQUIRED", quote: { action: "start", amount_twd: 888 } }, { ok: false, code }];
      Object.assign(cx, { confirmBox: (o) => { box = o; }, delClose: () => { closed++; }, delOkBusy() {}, window: { blave: { featureFlags: async () => ({ team: true }), team: async () => replies.shift() } } });
      const body = mk("div"); cx.$ = (id) => (id === "set-team" ? page : id === "del-body" ? body : mk("div"));
      await vm.runInContext(`teamJoinAsk({ request: { request_id: ${rid}, name: '${rid === 5 ? "小明" : "小華"}' } }, null)`, cx); if (box) await box.onOk();
      const f = cx.document.activeElement;
      return { closed, refused: T.refused, mr: T.data.team_host_detail && T.data.team_host_detail.machine_refusal, key: key(), btns: btns().length, focus: f && f.dataset ? f.dataset.k : null, live: !!f && all(page).includes(f) };
    };
    const want = { TEAM_HOST_NO_MACHINE: "team.r.noHost", TEAM_HOST_STOPPED: "team.r.stopped", TEAM_HOST_NO_REPORT: "team.r.noReport", TEAM_HOST_UPDATE_MACHINE: "team.r.update" }, got = {};
    for (const c of Object.keys(want)) got[c] = await join409(c);
    got.noDetail = await join409("TEAM_HOST_STOPPED", true);
    for (const c of ["TEAM_HOST_OFF", "TEAM_HOST_CUT"]) got[c] = await join409(c);
    t("同意框被名下主機或開關擋(NO_MACHINE／STOPPED／NO_REPORT／UPDATE／OFF／CUT):框關掉、記進 machine_refusal、TEAM.refused 一律是 null、原因行出對應那句、沒有鈕",
      Object.keys(want).every((c) => got[c].closed === 1 && got[c].mr === c && got[c].refused === null && got[c].key === want[c] && got[c].btns === 0)
      && got.noDetail.closed === 1 && got.noDetail.refused === null && got.noDetail.mr === "TEAM_HOST_STOPPED"
      && ["TEAM_HOST_OFF", "TEAM_HOST_CUT"].every((c) => got[c].closed === 1 && got[c].mr === c && got[c].refused === null && got[c].key === "team.r.off"), got);
    t("同意框被 409 擋、框關掉後:焦點回到小明那一列的〔同意〕(重畫後的那顆,不是小華的)", Object.values(got).every((g) => g.focus === "ok:5" && g.live), Object.fromEntries(Object.entries(got).map(([k, g]) => [k, g.focus])));
    { const g6 = await join409("TEAM_HOST_STOPPED", false, 6);
      t("被擋的是第二位申請者(小華):焦點回到小華那一列的〔同意〕,不是清單第一顆(稽核 G-P3-1)", g6.closed === 1 && g6.focus === "ok:6" && g6.live, g6); }
    // 稽核 G-P3-2:開關一關著時同意 → api 回 approved_only + reason TEAM_HOST_OFF。這個碼不記在本機(api 的 machine_refusal 照現況帶),平台把開關打開後同頁不再卡「暫停開放」
    { set({ m: { state: "running" } }); T.data.pending = [{ request_id: 5, name: "小明", requested_at: null }]; T.inflight = false;
      const detail = (mr) => ({ ok: true, body: { eligible: true, role: "owner", team: { name: "A 的團隊" }, members: [], pending: [], team_host_detail: { enabled_at: null, machine_refusal: mr } } });
      let box = null; const replies = [{ ok: false, code: "PAY_CONFIRM_REQUIRED", quote: { action: "start", amount_twd: 888 } }, { ok: true, body: { ok: true, approved_only: true, reason: "TEAM_HOST_OFF" } }, detail("TEAM_HOST_OFF")];
      Object.assign(cx, { confirmBox: (o) => { box = o; }, delClose() {}, delOkBusy() {}, window: { blave: { featureFlags: async () => ({ team: true }), team: async () => replies.shift() } } });
      await vm.runInContext("teamJoinAsk({ request: { request_id: 5, name: '小明' } }, null)", cx); if (box) await box.onOk();
      const whileOff = key(), refusedOff = T.refused;
      cx.window.blave.team = async () => detail(null); T.inflight = false; T.failAt = 0;
      await vm.runInContext("teamLoad()", cx);
      t("approved_only 帶開關碼:不記進 TEAM.refused;開關關著時照 api 出「暫停開放」,開關打開後重讀就不再出(稽核 G-P3-2)", whileOff === "team.r.off" && refusedOff === null && key() === null, { whileOff, refusedOff, after: key() });
      // 試用中的 approved_only 照舊記在本機(api 不帶試用碼)
      set({ m: { state: "running" } }); T.data.pending = [{ request_id: 5, name: "小明", requested_at: null }]; box = null;
      replies.splice(0, replies.length, { ok: false, code: "PAY_CONFIRM_REQUIRED", quote: { action: "start", amount_twd: 888 } }, { ok: true, body: { ok: true, approved_only: true, reason: "TEAM_HOST_TRIAL" } }, detail(null));
      cx.window.blave.team = async () => replies.shift(); T.inflight = false;
      await vm.runInContext("teamJoinAsk({ request: { request_id: 5, name: '小明' } }, null)", cx); if (box) await box.onOk();
      t("approved_only 帶試用碼:照舊記在本機,原因行出試用那句", T.refused === "TEAM_HOST_TRIAL" && key() === "team.r.trial", { refused: T.refused, key: key() }); }
    // 重新進 設定 › 團隊(teamOpen):照 api 現況重讀 machine_refusal,主機好了那句就不再掛著
    { set({ m: { state: "running" }, mr: "TEAM_HOST_NO_REPORT" }); T.refused = "PAYER_NO_CARD"; T.on = true; T.inflight = false;
      cx.window = { blave: { featureFlags: async () => ({ team: true }), team: async (op) => (op === "team" ? { ok: true, body: { eligible: true, role: "owner", team: { name: "A 的團隊" }, members: [], pending: [], team_host_detail: { enabled_at: null, machine_refusal: null } } } : { ok: false }) } };
      const before = key(); vm.runInContext("teamOpen()", cx); await new Promise((r) => setTimeout(r, 0)); await new Promise((r) => setTimeout(r, 0));
      t("重新進 設定 › 團隊:重讀 machine_refusal、丟掉本機記的拒收碼(TEAM.refused),回報恢復後原因行消失", before === "team.r.noReport" && key() === null && T.refused === null && !reason(), { before, after: key(), refused: T.refused }); } }

  // ── G-P2-1:團隊分類只在 TEAM_ON 開著、而且 api 讀團隊頁明說 eligible: true 時出;錯誤、逾時、舊 api 沒帶欄位一律不出(fail closed)──
  { const mkE = (flags, reply) => {
      const cat = { hidden: true, attrs: {}, setAttribute(k, v) { cat.attrs[k] = v; }, getAttribute: (k) => cat.attrs[k] || null };
      const node = { hidden: true, setAttribute() {}, getAttribute: () => null, querySelector: () => null, classList: { add() {}, remove() {} }, appendChild() {}, append() {}, dataset: {} };
      const ctx = { LANG: "zh", STRINGS: STR, acct: { payer: "team", payer_name: "阿哲", plan: {} }, hasToken: true, calls: 0, cats: [],
        document: { querySelector: (sel) => (sel === '.set-cat[data-set-cat="team"]' ? cat : null), activeElement: null, createElement: () => ({ dataset: {}, setAttribute() {}, addEventListener() {}, appendChild() {}, append() {} }) },
        window: { blave: { featureFlags: async () => flags, team: async (op) => { ctx.calls++; return typeof reply === "function" ? reply(op) : reply; } } }, $: () => node,
        localStorage: { getItem: () => null, setItem() {} }, trackEvent() {}, setCat(c) { ctx.cats.push(c); }, console, Promise, Date, cat, timers: [],
        setTimeout: (f, ms) => (ms >= 1000 ? ctx.timers.push({ f, ms }) : setTimeout(f, ms)) };
      ctx.t = (k) => k; ctx.planPaint = () => {};
      vm.createContext(ctx); vm.runInContext(read(path.join(R, "team.js")), ctx); return ctx; };
    const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 1)); };
    const st = (c) => ({ calls: c.calls, hidden: c.cat.hidden, on: c.teamOn(), eligible: vm.runInContext("TEAM.eligible", c) });
    const body = (extra) => ({ ok: true, body: Object.assign({ role: "none", request: null }, extra) });
    const yes = mkE({ team: true }, body({ eligible: true })); await settle();
    t("eligible:true → 分類出現、teamOn 為真、讀到的團隊留著(只問一次)", yes.calls === 1 && yes.cat.hidden === false && yes.teamOn() === true && vm.runInContext("TEAM.data && TEAM.data.role", yes) === "none", st(yes));
    const no = mkE({ team: true }, { ok: true, body: { eligible: false } }); await settle();
    vm.runInContext("TEAM.failAt = 0", no); no.teamCatSync(); no.teamEnsure(); no.teamCloudWait(); no.teamPlanRows({ appendChild() {} }); await settle();
    t("eligible:false → 分類不出、各入口都當不是團隊;之後不再打(雲端起點不會每 60 秒打一次)", no.calls === 1 && no.cat.hidden === true && no.teamOn() === false && no.teamPayer() === false && no.teamCloudWait() === null, st(no));
    const fails = {};
    for (const [k, rep] of Object.entries({ OFFLINE: { ok: false, code: "OFFLINE" }, NOT_FOUND: { ok: false, code: "NOT_FOUND" }, BAD_RESPONSE: { ok: false, code: "BAD_RESPONSE" },
      noField: body({}), truthy: body({ eligible: 1 }), RATE_LIMITED: { ok: false, code: "RATE_LIMITED" }, ipcNull: null })) {
      const c = mkE({ team: true }, rep); await settle(); fails[k] = st(c); }
    t("讀團隊失敗(連不上／逾時、舊 api 的 404、壞回應、沒帶 eligible、非 true 的真值、限速)→ 分類不出、teamOn 為假", Object.values(fails).every((x) => x.calls === 1 && x.hidden === true && x.on === false && x.eligible === null), fails);
    { const c = mkE({ team: true }, { ok: false, code: "OFFLINE" }); await settle(); c.teamCatSync(); await settle(); const n1 = c.calls;
      vm.runInContext("TEAM.failAt = Date.now() - 61 * 1000", c); c.teamCatSync(); await settle();
      t("問不到:60 秒內不重問,冷卻過了才再問一次", n1 === 1 && c.calls === 2, { n1, n2: c.calls }); }
    { let n = 0; const c = mkE({ team: true }, () => (++n <= 2 ? { ok: false, code: "OFFLINE" } : body({ eligible: true }))); await settle();
      const t1 = c.timers.length === 1 && c.timers[0].ms > 60 * 1000;
      vm.runInContext("TEAM.failAt = Date.now() - 61 * 1000", c); (c.timers.shift() || { f() {} }).f(); await settle();
      const t2 = c.calls === 2 && c.timers.length === 1 && c.timers[0].ms > 120 * 1000;
      vm.runInContext("TEAM.failAt = Date.now() - 61 * 1000", c); (c.timers.shift() || { f() {} }).f(); await settle();
      t("問失敗後自己排下一次(1、2…分鐘遞增),不靠別的畫面觸發;問到 eligible:true 後分類出現、不再排", t1 && t2 && c.calls === 3 && c.cat.hidden === false && c.timers.length === 0, { t1, t2, calls: c.calls, timers: c.timers.map((x) => x.ms) });
      t("eligible:false 之後不排重問", no.timers.length === 0, no.timers.map((x) => x.ms)); }
    // 稽核 D-P3-1:遞增封頂 16 分鐘;問到一次之後歸零,下次再問失敗從 1 分鐘重來
    { const c = mkE({ team: true }, { ok: false, code: "OFFLINE" }); await settle(); const waits = [];
      for (let i = 0; i < 7; i++) { const x = c.timers.shift(); if (!x) break; waits.push(Math.round(x.ms / 60000)); vm.runInContext("TEAM.failAt = 0", c); x.f(); await settle(); }
      t("問失敗的重問間隔 1、2、4、8、16 分鐘,之後停在 16", JSON.stringify(waits) === JSON.stringify([1, 2, 4, 8, 16, 16, 16]), waits); }
    { let ok = false; const c = mkE({ team: true }, () => (ok ? body({ eligible: true }) : { ok: false, code: "OFFLINE" })); await settle();
      for (let i = 0; i < 3; i++) { const x = c.timers.shift(); vm.runInContext("TEAM.failAt = 0", c); x.f(); await settle(); }
      ok = true; { const x = c.timers.shift(); vm.runInContext("TEAM.failAt = 0", c); x.f(); await settle(); }
      const shown = c.cat.hidden === false;
      ok = false; vm.runInContext("TEAM.eligible = null; TEAM.data = null; TEAM.failAt = 0", c); c.teamCatSync(); await settle();
      const w = c.timers.length ? Math.round(c.timers[0].ms / 60000) : null;
      t("問到之後遞增歸零:再一次問失敗從 1 分鐘重來", shown && w === 1, { shown, w }); }
    { const c = mkE({ team: true }, { ok: false, code: "OFFLINE" }); await settle(); const tm = c.timers.shift();
      c.teamReset(); vm.runInContext("TEAM.failAt = 0", c); if (tm) tm.f(); await settle();
      t("換帳號後,上一個帳號排的重問到點不打", !!tm && c.calls === 1, { calls: c.calls }); }
    const upd = mkE({ team: true }, { ok: false, code: "UPDATE_APP" }); await settle();
    t("UPDATE_APP(api 只回給名單內的人)→ 分類出現,裡面是請更新那句", upd.cat.hidden === false && upd.teamOn() === true && vm.runInContext("TEAM.readErr", upd) === "team.err.update", st(upd));
    const off = mkE({ team: false }, body({ eligible: true })); await settle();
    t("TEAM_ON 關著:不問 api、分類不出", off.calls === 0 && off.cat.hidden === true && off.teamOn() === false, st(off));
    { let n = 0; const c = mkE({ team: true }, () => (++n === 1 ? body({ eligible: true }) : { ok: false, code: "OFFLINE" })); await settle();
      vm.runInContext("TEAM.data = null", c); await c.teamLoad();
      t("問到 eligible:true 之後某次讀取失敗:分類留著、出讀不到那句加〔重試〕(不踢回別的分類)", c.cat.hidden === false && c.teamOn() === true && vm.runInContext("TEAM.readErr", c) === "team.readFail" && c.cats.length === 0, st(c)); }
    { let release; const c = mkE({ team: true }, body({ eligible: true })); await settle();
      const was = c.cat.hidden === false && c.teamOn() === true;
      c.window.blave.team = () => new Promise((r) => { release = r; }); vm.runInContext("TEAM.data = null", c); c.teamLoad();
      c.teamReset(); release(body({ eligible: true })); await settle();
      if (!was) t("換帳號前提:上一個帳號問到 eligible:true", false, st(c));
      t("換帳號:teamReset 清掉 eligible、藏分類;上一個帳號在途的 eligible:true 回來不算", vm.runInContext("TEAM.eligible", c) === null && c.cat.hidden === true && c.teamOn() === false, st(c)); }
    { const c = mkE({ team: true }, body({ eligible: true })); await settle(); c.cat.attrs["aria-current"] = "true";
      c.window.blave.team = async () => ({ ok: true, body: { eligible: false } }); vm.runInContext("TEAM.data = null", c); await c.teamLoad();
      t("開著團隊分類時 api 改說 eligible:false:分類藏起來、切回 display", c.cat.hidden === true && c.cats.indexOf("display") >= 0, { cats: c.cats, hidden: c.cat.hidden }); }
    { const T2 = require(path.join(SHELL, "team.js")), tm = T2.createTeam({ apiBase: "", appVersion: "0.2.0", getCreds: () => ({ token: "t", appSecret: "s", who: "A" }), post: async () => { throw new Error("timeout"); } });
      t("主行程:請求逾時或連不上(postJSON reject)→ OFFLINE(畫面照上面當不能用)", (await tm.call("team", {})).code === "OFFLINE"); } }

  // ── 字串:畫面用到的 team.* 兩語都有;.po 裡沒有畫面沒用到的 team.* ──
  const teamSrc = read(path.join(R, "team.js")), used = new Set([...(teamSrc + read(path.join(R, "trade.js")) + read(path.join(R, "app.js")) + read(path.join(R, "planv3.js")) + html).matchAll(/["'](team\.[a-zA-Z0-9.]+)["']/g)].map((m) => m[1]).filter((k) => !/\.(js|css)$/.test(k)));
  const keys = (lang) => Object.keys(STR[lang]).filter((k) => k.indexOf("team.") === 0);
  t("畫面用到的 team.* 在 zh、en 都有", [...used].every((k) => STR.zh[k] && STR.en[k]), [...used].filter((k) => !STR.zh[k] || !STR.en[k]));
  t("沒有畫面沒用到的 team.* 字串(v1 退場的字不留)", keys("zh").every((k) => used.has(k)) && keys("en").length === keys("zh").length, keys("zh").filter((k) => !used.has(k)));

  // ── 埋點:畫面送的 team_action 值都在白名單上 ──
  const { EVENTS, FROM_RENDERER } = require(path.join(SHELL, "telemetry.js"));
  const acts = [...teamSrc.matchAll(/teamAct\("([a-z_]+)"\)|action: "([a-z_]+)"|teamDo\("[a-z/_]+", [^;\n]*?, "([a-z_]+)"\)/g)].map((m) => m[1] || m[2] || m[3]);
  t("team_action 的值都在白名單、四個事件都准畫面送", acts.length > 0 && acts.every((x) => EVENTS.team_action.action.includes(x)) && ["team_action", "team_join_confirmed", "team_member_removed", "team_ai_payer_empty"].every((e) => FROM_RENDERER.includes(e) && e in EVENTS), acts.filter((x) => !EVENTS.team_action.action.includes(x)));
  t("白名單上的 team_action 值畫面都有送出點", EVENTS.team_action.action.every((x) => acts.includes(x)), EVENTS.team_action.action.filter((x) => !acts.includes(x)));

  console.log(red ? `\n${red} 條沒過` : "\n全部通過");
  process.exit(red ? 1 : 0);
} catch (e) { console.error(e); process.exit(1); } })();
