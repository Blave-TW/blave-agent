// 資料頁的登入／方案狀態(0.1.70;設計 .claude/output/designer/data-sources-batch1-2026-12-03/gates.md)。
// Blave 那一列的出口照 app.js dataGateAction("page");補歷史只在引擎是 Blave AI 且確定跑不動時擋;plan_box from=ud。
// 函式從原文切出來、配假的帳號狀態真的跑;接線讀原文比對。不開 Electron。跑法:node tests/check_shell_userdata_gates.js
const fs = require("fs"), path = require("path");
const S = path.join(__dirname, "..", "shell"), R = path.join(S, "renderer");
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const app = read("app.js"), src = read("userdata.js"), p3 = read("planv3.js"), css = read("userdata.css");
const zh = fs.readFileSync(path.join(S, "i18n", "zh.po"), "utf8"), en = fs.readFileSync(path.join(S, "i18n", "en.po"), "utf8");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };
function cut(text, name) {
  let i = text.indexOf("async function " + name + "(");
  if (i < 0) i = text.indexOf("function " + name + "(");
  if (i < 0) throw new Error("找不到 " + name);
  let d = 0, j = text.indexOf("{", i);
  for (; j < text.length; j++) { if (text[j] === "{") d++; else if (text[j] === "}" && --d === 0) break; }
  return text.slice(i, j + 1);
}
const t = (k, v) => k + (v && v.t ? ":" + v.t : "");

// ── 1. dataGateAction("page"):鈕字、去處、state、埋點名 ──
function gate(st) {
  const log = [];
  const env = { hasToken: true, planLoginBusy: false, acct: null, revoked: false, starting: false, v3: true, t: "14", ...st };
  const f = new Function("env", "log", "t",
    "let hasToken = env.hasToken, planLoginBusy = env.planLoginBusy, acct = env.acct;"
    + "const planVars = () => ({ t: env.t }), authRevoked = () => env.revoked, planState = () => (env.starting ? 'starting' : 'ok');"
    + "const trackFeature = (n) => log.push('f:' + n), bindGo = (n) => log.push('bind:' + n), planRepay = () => log.push('repay'), planOpen = () => log.push('planOpen');"
    + "const p3Live = () => env.v3, p3OpenAgent = (a, b, from) => log.push('p3:' + from), planSignIn = async () => { log.push('signin'); return { ok: true }; };"
    + app.match(/^function dataAccessOf\(s\) \{[\s\S]*?\n\}/m)[0] + "\n" + app.match(/^const hasData = [^\n]+/m)[0] + "\n" + app.match(/^const acctNoCard = [^\n]+/m)[0] + "\n" + app.match(/^const acctOffer = [^\n]+/m)[0] + "\n"
    + cut(app, "dataGateAction") + "\nreturn dataGateAction;")(env, log, t);
  return { g: f("page", {}), log, card: f("card", {}), ev: f("event", {}) };
}
(async () => {
  { const x = gate({ hasToken: false }); await x.g.on();
    ok("沒登入:〔登入 Blave〕、state out、按下去記 login_ud 再登入", x.g.label === "pv.signin" && x.g.idle === "pv.signin" && x.g.state === "out" && x.log.join() === "f:login_ud,signin"); }
  { const x = gate({ hasToken: false, planLoginBusy: true }); await x.g.on();
    ok("等待中:鈕字〔取消等待〕,再按是取消,不記", x.g.label === "oauth.cancel" && x.log.join() === "signin"); }
  { const x = gate({ revoked: true }); ok("登入失效:〔重新登入 Blave〕、state relogin", x.g.label === "fault.authBtn" && x.g.state === "relogin"); }
  { const x = gate({ acct: { data_access: "plan_required", has_card: false, trial_eligible: true } }); x.g.on();
    ok("沒方案、有試用資格:〔綁卡免費試用 14 天〕、state trial、bindGo(bind_ud)", x.g.label === "lib.gate.trial:14" && x.g.state === "trial" && x.log.join() === "bind:bind_ud"); }
  { const x = gate({ t: "", acct: { data_access: "plan_required", has_card: false, trial_eligible: true } });
    ok("拿不到天數:〔前往綁卡〕", x.g.label === "plan.addCard"); }
  { const x = gate({ acct: { data_access: "plan_required", has_card: true } }); x.g.on();
    ok("沒方案、沒有試用資格:〔看方案〕、state plan、記 plan_ud、方案框 from=ud", x.g.label === "data.seePlan" && x.g.state === "plan" && x.log.join() === "f:plan_ud,p3:ud"); }
  { const x = gate({ v3: false, acct: { data_access: "plan_required", has_card: true } }); x.g.on();
    ok("v3 沒開:planOpen()", x.log.join() === "f:plan_ud,planOpen"); }
  { const x = gate({ acct: { data_access: "payment_failed" } }); x.g.on();
    ok("扣款失敗:〔重新付款〕、state repay、planRepay()", x.g.label === "plan.repay" && x.g.state === "repay" && x.log.join() === "repay"); }
  { const x = gate({ acct: { data_access: "none", reason: "NO_CARD" } }); x.g.on();
    ok("舊制沒卡:〔前往綁卡〕、state card、bind_ud", x.g.label === "acct.addCard" && x.g.state === "card" && x.log.join() === "bind:bind_ud"); }
  { const x = gate({ acct: { data_access: "none", reason: "NO_CREDIT" } }); x.g.on();
    ok("舊制付不出:〔前往儲值〕、state topup、topup_ud", x.g.label === "fault.noCreditBtn" && x.g.state === "topup" && x.log.join() === "bind:topup_ud"); }
  ok("拿得到資料、啟動中、查不到:null(留白)", gate({ acct: { data_access: "included" } }).g === null && gate({ starting: true, acct: { data_access: "plan_required" } }).g === null && gate({}).g === null);
  { const x = gate({ acct: { data_access: "none", reason: "NO_CARD" } }); x.card.on(); x.ev.on();
    ok("資料卡、事件列照舊記 *_data／*_event", x.log.join() === "bind:bind_data,bind:bind_event"); }
  ok("p3Route:bind_ud → plan_box from=ud(不落到 set)", /bind_data: "data", bind_event: "data", bind_ud: "ud",/.test(p3));

  // ── 2. Blave 那一列 ──
  const mkRow = (booted, g, blaveOk) => {
    const made = [];
    const udBtn = (cls, text, on) => { const b = { cls, text, on, dataset: {} }; made.push(b); return b; };
    const td = { kids: [], set textContent(_) { this.kids = []; }, appendChild(c) { this.kids.push(c); } };
    const udStatusCell = (stale) => ({ firstChild: { okCell: !stale } });
    const fn = new Function("udBtn", "dataGateAction", "sideBooted", "udBlaveOk", "udStatusCell", cut(src, "udGateFill") + "; return udGateFill;")(udBtn, () => g, booted, () => !!blaveOk, udStatusCell);
    return { state: fn(td), td, made };
  };
  { const r = mkRow(false, { label: "pv.signin", idle: "pv.signin", state: "out", on() {} });
    ok("開機讀到 token 之前不畫鈕(同 sideBooted)", r.state === null && r.td.kids.length === 0); }
  { const r = mkRow(true, { label: "pv.signin", idle: "pv.signin", state: "out", on() {} });
    ok("畫出鈕:btn-quiet hit44、等待中換回原字用的 data-signin、回 state 給 ud_gate_shown", r.state === "out" && r.td.kids.length === 1 && r.made[0].cls === "btn-quiet hit44" && r.made[0].dataset.signin === "pv.signin"); }
  { const r = mkRow(true, null); ok("沒有鈕、確定不了拿得到資料(udBlaveOk 不成立):留白、不記曝光", r.state === null && r.td.kids.length === 0); }
  { const r = mkRow(true, null, true); ok("沒有鈕、確定拿得到資料:畫「正常」那一格(同手動資料、達錢),不記曝光(0.1.72;細節 check_shell_ud_blave_status.js)", r.state === null && r.td.kids.length === 1 && r.td.kids[0].okCell === true && r.made.length === 0); }
  ok("清單:狀態格 td.ud-gate、畫完才記 ud_gate_shown(頁面看得到才記)", /blave\.append\(udEl\("td", "", "Blave"\), udEl\("td", "u", t\("ud\.builtin"\)\), gate\);/.test(src)
    && /udGateSeen\(gateState\);\n\}/.test(src) && /function udGateSeen\(state\) \{ const root = \$\("ud"\); if \(state && root && !root\.hidden && UD\.open\) trackEvent\("ud_gate_shown", \{ state \}\); \}/.test(src));
  ok("狀態格不換行、名稱欄讓位", /\.ud-tbl td\.ud-gate \{ white-space: nowrap; \}/.test(css));
  ok("帳號狀態變了就重畫那一格:登出、acctPaint、能跑的人那一支(同 wdPaint 的掛法)", (app.match(/wdPaint\(\); if \(typeof udGatePaint === "function"\) udGatePaint\(\);/g) || []).length === 3);
  { const focus = []; let active = "btn";
    const mk = (after) => new Function("$", "UD", "document", "udGateFill", "udFocusHead", "udGateSeen", cut(src, "udGatePaint") + "; return udGatePaint;")(
      () => ({ hidden: false, querySelector: () => ({ contains: () => active === "btn", querySelector: () => after }) }), { open: true, id: null }, { activeElement: "btn" },
      () => (after ? "trial" : null), () => focus.push("head"), () => {});
    mk(null)(); ok("鈕消失時焦點交給標題「資料」", focus.join() === "head");
    focus.length = 0; const nb = { focus: () => focus.push("btn") }; mk(nb)(); ok("鈕換了字還在:焦點留在新鈕上", focus.join() === "btn"); }

  // ── 3. 補歷史的擋法 ──
  const fill = (st) => {
    const log = [];
    const env = { cur: "blave", hasToken: true, revoked: false, acct: { can_run: false }, busy: false, ...st };
    const f = new Function("env", "log", "t",
      "const cur = env.cur, hasToken = env.hasToken, acct = env.acct, planLoginBusy = env.busy, authRevoked = () => env.revoked;"
      + "const trackFeature = (n) => log.push('f:' + n), bindGo = (n) => log.push('bind:' + n), planSignIn = async () => ({ ok: true });"
      + app.match(/^const acctNoCard = [^\n]+/m)[0] + "\n" + cut(src, "udFillGate") + "; return udFillGate;")(env, log, t);
    return { g: f(), log };
  };
  { const x = fill({ hasToken: false }); const done = await x.g.run({});
    ok("沒登入:「檢查檔案要用 Blave AI。」〔登入 Blave〕,框留著、登入成功才關,記 login_ud", x.g.text === "ud.fillGate.out" && x.g.ok === "pv.signin" && x.g.stay === true && done === true && x.log.join() === "f:login_ud"); }
  { const x = fill({ revoked: true }); ok("登入失效:pv.e.relogin〔重新登入 Blave〕", x.g.text === "pv.e.relogin" && x.g.ok === "fault.authBtn"); }
  { const x = fill({ acct: { can_run: false, has_card: false, free_ai_credit_used_up: true } }); x.g.run();
    ok("沒卡、登入送的額度用完:acct.freeUpNoNum〔前往綁卡〕→ bind_ud", x.g.text === "acct.freeUpNoNum" && x.g.ok === "acct.addCard" && x.log.join() === "bind:bind_ud"); }
  { const x = fill({ acct: { can_run: false, has_card: false } }); ok("沒卡:acct.noCard〔前往綁卡〕", x.g.text === "acct.noCard" && x.g.ok === "acct.addCard"); }
  { const x = fill({ acct: { can_run: false, has_card: true, reason: "NO_CREDIT" } }); x.g.run();
    ok("餘額是 0:acct.noCredit〔前往儲值〕→ topup_ud", x.g.text === "acct.noCredit" && x.g.ok === "fault.noCreditBtn" && x.log.join() === "bind:topup_ud"); }
  ok("不擋:帳號查不到／還在查、跑得動、引擎不是 Blave AI", fill({ acct: null }).g === null && fill({ acct: { can_run: true } }).g === null && fill({ cur: "claude", hasToken: false }).g === null && fill({ cur: "codex", acct: { can_run: false, has_card: false } }).g === null);
  ok("按〔補歷史〕當下先檢查,擋的話開共用確認框(標題「補歷史」、記 ud_fill_gate),不開補歷史框", /function udFillOpen\(opener\) \{\n  if \(!UD\.detail\) return;\n  const g = udFillGate\(\); if \(g\) \{ udFillGateBox\(g, opener\); return; \}/.test(src)
    && /trackFeature\("ud_fill_gate"\);\n  confirmBox\(\{ title: t\("ud\.fill"\), lines: \[g\.text\], ok: g\.ok, opener, stay: !!g\.stay,/.test(src));
  ok("退路:那一輪結束沒寫出對應 → 先畫「再試一次」、重查帳號,跑不動就換成擋法那一句和鈕", /else if \(m\.turn && !csTurnLive\(m\.turn\.sid, m\.turn\.seq\)\) \{ udFillNoMap\(m\); return; \}/.test(src)
    && /udQuietDrop\(m\); m\.step = "fail"; m\.err = "ud\.h\.noMap"; m\.gate = null; udFillPaint\(\);\n  try \{ if \(typeof acctCheck === "function"\) await acctCheck\(\); \}/.test(src)
    && /const g = udFillGate\(\); if \(g\) \{ m\.gate = g; udFillPaint\(\); \}/.test(src) && /\} else if \(m\.step === "fail" && m\.gate\) \{/.test(src));
  ok("新字只有一句 ud.fillGate.out(zh／en)", /msgid "ud\.fillGate\.out"\nmsgstr "檢查檔案要用 Blave AI。"/.test(zh) && /msgid "ud\.fillGate\.out"\nmsgstr "Checking the file uses Blave AI\."/.test(en));
  // ── 4. 送上雲端:用到這台電腦的手動資料就擋(雲端主機讀不到) ──
  { const main = fs.readFileSync(path.join(S, "main.js"), "utf8"), ho = read("handoff.js"), pre = fs.readFileSync(path.join(S, "preload.js"), "utf8");
    const mk = (uses, on = true, udOn = true) => {
      const reg = {}, handle = (ch, fn, denied) => { reg[ch] = { fn, denied }; };
      const block = main.slice(main.indexOf("  const xfDenied = "), main.indexOf('  handle("transfer-down"'));
      let sent = 0;
      const req = (m) => (m === "./transfer" ? { NAME_RE: /^[a-z0-9_]{1,40}$/, up: async () => { sent++; return { ok: true }; } } : m === "./cloudcmd" ? { REQUEST_ID_RE: /^x$/ } : {});
      new Function("handle", "cloudHandoffOn", "userData", "require", "WS", "fs", "path", "stratDataSources", "ownedSend", "tm", "cloudHost", "USER_DATA_ON", "routedTo", block)(
        handle, () => on, { usesLocalData: (n) => uses.includes(n) }, req, "/ws", { readFileSync: () => "" }, path, () => [], () => ({}), () => ({ track() {} }), () => ({ start() {}, refresh: async () => {} }), udOn, () => []);
      return { reg, sent: () => sent };
    };
    const x = mk(["boom"]);
    const r1 = await x.reg["transfer-up"].fn({}, "boom", null), r2 = await x.reg["transfer-up"].fn({}, "plain", null);
    ok("transfer-up:用到手動資料的那支回 USES_USERDATA(local)、不送出;別支照送", r1.error === "USES_USERDATA" && r1.kind === "local" && r2.ok === true && x.sent() === 1);
    ok("transfer-up-check:開確認框之前先問,同一個判準", x.reg["transfer-up-check"].fn({}, "boom").error === "USES_USERDATA" && x.reg["transfer-up-check"].fn({}, "plain").ok === true
      && x.reg["transfer-up-check"].fn({}, "../x").ok === true && /transferUpCheck: \(name\) => ipcRenderer\.invoke\("transfer-up-check", name\),/.test(pre));
    ok("判準走 userData.usesLocalData(同資料頁 usage 的掃法,多了讀用戶資料的寫法;spec data-sources-scripts §12-2);讀不到不擋",
      /const xfUsesUserData = \(n\) => \{ if \(!USER_DATA_ON\) return false; try \{ return !!userData && userData\.usesLocalData\(n\); \} catch \(_\) \{ return false; \} \};/.test(main));
    { const off = mk(["boom"], true, false);
      ok("B19 總開關關著:送上雲端的掃描回「沒有命中」(同現況)", off.reg["transfer-up-check"].fn({}, "boom").ok === true && (await off.reg["transfer-up"].fn({}, "boom", null)).ok === true); }
    ok("畫面:畫〔送上雲端〕鈕時先問;用到就不開確認框、講那一句(不帶〔切到雲端〕);主行程擋下時錯誤句同一句", /if \(dir === "up"\) hoUdAsk\(B\.name\);/.test(ho)
      && /if \(dir === "up" && typeof HO_UD !== "undefined" && HO_UD\.get\(id\) === true\) \{ hoNoteOnly\("ho\.err\.userdata"\); trackEvent\("ud_xfer_blocked", \{\}\); return; \}/.test(ho)
      && ho.indexOf('hoNoteOnly("ho.err.userdata")') < ho.indexOf("confirmBox(trOwned({", ho.indexOf("function hoAsk(")) && /USES_USERDATA: "ho\.err\.userdata"/.test(ho));
    { const hoErr = new Function(ho.match(/^const HO_REFUSE = [\s\S]*?\};/m)[0] + "\n" + cut(ho, "hoNameWhy") + "\n" + cut(ho, "hoErr") + "; return hoErr;")();
      ok("主行程擋下(local USES_USERDATA)→ 搬家那一行講同一句", hoErr({ ok: false, error: "USES_USERDATA", kind: "local" }).key === "ho.err.userdata"); }
    { const set = new Map(); const ask = new Function("window", "HO_UD", cut(ho, "hoUdAsk") + "; return hoUdAsk;")({ blave: { transferUpCheck: async (n) => (n === "boom" ? { ok: false, error: "USES_USERDATA" } : { ok: true }) } }, set);
      ask("boom"); ask("plain"); await new Promise((r) => setTimeout(r, 10));
      ok("hoUdAsk:問到的結果記在 HO_UD(用到 true、沒用到 false)", set.get("boom") === true && set.get("plain") === false); }
    ok("提示沿用那一句(zh／en)", /msgid "ho\.err\.userdata"\nmsgstr "這支策略用到你在這台電腦的資料，雲端主機這版還不能用，先留在這台電腦。"/.test(zh) && /msgid "ho\.err\.userdata"\nmsgstr "This strategy uses your data on this computer\./.test(en)); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})();
