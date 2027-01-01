// 電腦版券商開通與〔更新雲端主機〕的等待回饋(spec loader-2026-12-11 §二、§2.6)。四支 renderer 檔整支載入、假時鐘、假 IPC,不起 Electron、不碰券商。
//   每一顆在途的鈕跑五檔(0.1／0.25／3／15 秒、失敗):
//     · 0–200ms 再按不送第二次;200ms 前畫面不變(清單的態、鈕態都跟按之前一樣)
//     · 200ms 起:招二 = 那一列畫成進行中(pend);招一 = 那顆鈕出環
//     · 出環後至少 300ms 才寫結果(sent／msg／換畫面);失敗回到可按、原因一句、欄位內容還在
//   多段(CL4 群益本機重新確認、CC3 群益雲端重新確認、P3 統一改密碼):整段只立一次在途記號,段與段之間不收
//   關框(forget)時丟掉記號,晚到的回條不上畫面
//   〔更新雲端主機〕:200ms 起按的那顆出環;刷新沒回 → 收環、講「這一步沒有開始」;已是最新 → 收環不出字;策略清單框那顆回來才關框
// 跑法:node tests/check_shell_broker_wait.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer"), read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const app = read("app.js");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got).slice(0, 600)); } };
const WAIT = app.slice(app.indexOf("const RP_WAIT_DELAY_MS"), app.indexOf("/* ── 鈕內等待到此 ── */"));
const T0 = 1700000000000;

function mkClock() {
  const c = { now: T0, timers: [] };
  c.setTimeout = (fn, ms) => { const t = { at: c.now + (ms || 0), fn, live: true }; c.timers.push(t); return t; };
  c.clearTimeout = (t) => { if (t && typeof t === "object") t.live = false; };
  c.advance = async (ms) => {
    const end = c.now + ms;
    for (;;) {
      for (let i = 0; i < 3; i++) await new Promise((r) => setImmediate(r));
      const due = c.timers.filter((t) => t.live && t.at <= end).sort((x, y) => x.at - y.at)[0];
      if (!due) break;
      c.now = due.at; due.live = false; due.fn();
    }
    c.now = end;
    for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r));
  };
  return c;
}
function world() {
  const clock = mkClock(), ipc = [], replies = {}, boxes = [];
  const DateF = function (...a) { return a.length ? new Date(...a) : new Date(clock.now); }; DateF.now = () => clock.now; DateF.parse = Date.parse;
  const reply = (name) => (...args) => { ipc.push(name); const r = replies[name] || { code: "OK", ms: 0 }; const it = Array.isArray(r) ? r.shift() : r; return new Promise((res) => clock.setTimeout(() => res(it.v !== undefined ? it.v : { code: it.code }), it.ms)); };
  const blave = new Proxy({ platform: "win32" }, { get: (o, k) => (k in o ? o[k] : reply(k)) });
  const el = () => ({ dataset: {}, disabled: false, hidden: false, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; }, removeAttribute(k) { delete this.attrs[k]; }, classList: { toggle() {}, contains: () => false, add() {}, remove() {} }, querySelectorAll: () => [], appendChild() {}, append() {}, focus() {} });
  const nodes = {};
  const ctx = { console, Map, Set, Math, JSON, Promise, Object, Array, String, Number, Intl, Date: DateF, setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, setInterval: () => 1, clearInterval: () => {},
    window: { blave }, LANG: "zh", t: (k) => k, trackFeature: () => {}, ENV: { burst: null }, trBurstBump: () => null, TR_BURST_MS: 30000, TR_BURST_MAX_MS: 90000, trPollSoon: () => {},
    TR_BAGS: { local: { st: { running: true, report: {} } }, cloud: { st: { report: {} } } }, envCloudKind: () => "running", CXF: { venue: null, env: null }, cxLost: () => false, trSameOwner: () => true,
    kcReady: () => true, kcNext: () => null, srSay: () => {}, $: (id) => (nodes[id] = nodes[id] || el()), trEl: () => el(), btnBusy: () => {},
    confirmBox: (o) => { boxes.push(o); ctx.delCtx = o; }, delOkBusy: () => {}, delClose: () => { ctx.delCtx = null; boxes.push("closed"); }, delCtx: null,
    SINOPAC_LOCAL_ON: true, CAPL_LOCAL_ON: true, FUBON_LOCAL_ON: true };
  vm.createContext(ctx);
  vm.runInContext(WAIT, ctx);
  for (const f of ["capital.js", "president.js", "capital_local.js", "sinopac.js", "fubon.js"]) vm.runInContext(read(f), ctx, { filename: f });
  const snaps = [];
  const snap = (key, X) => () => { const S = vm.runInContext(X, ctx); snaps.push({ t: clock.now - T0, shown: ctx.waitShown(key), pendStep: S.pendStep, pendBtn: S.pendBtn || null, busy: S.busy, sent: S.sent ? S.sent.step : null, msg: S.msg ? S.msg.code || true : null }); };
  ctx.caplPaint = snap("capl", "CAPL"); ctx.capPaint = snap("cap", "CAP"); ctx.presPaint = snap("pres", "PRES"); ctx.spPaint = snap("sp", "SP"); ctx.fbPaint = snap("fb", "FB");
  return { clock, ctx, ipc, replies, snaps, boxes };
}
const TIERS = [["0.1 秒", 100], ["0.25 秒", 250], ["3 秒", 3000], ["15 秒", 15000], ["失敗", 3000, true]];
const S = (X) => `(${X})`;

// 一顆鈕的五檔:press = 在 context 裡按下的那一句;ipcName = 那一支 IPC;ok／fail = 兩種回條;stateVar = CAPL／CAP／PRES／SP;key = 在途記號
// want = { step }(招二:出環後那一列進行中) 或 { btn }(招一:那顆鈕出環);after(w) = 成功後要成立的;afterFail(w) = 失敗後要成立的
async function runButton(label, o) {
  for (const [tier, ms, fail] of TIERS) {
    const w = world();
    if (o.setup) o.setup(w);
    for (const [name, v] of Object.entries(o.replies || {})) w.replies[name] = v;
    w.replies[o.ipc] = { code: fail ? o.failCode || "FAILED" : o.okCode || "SENT", ms, v: fail ? o.failV : o.okV };
    const t3 = Math.min(199, ms - 1);
    vm.runInContext(o.press, w.ctx);
    await w.clock.advance(50); vm.runInContext(o.press, w.ctx);
    await w.clock.advance(t3 - 50);
    const early = w.snaps.filter((x) => x.t < 200);
    vm.runInContext(o.press, w.ctx);
    const calls0 = w.ipc.filter((n) => n === o.ipc).length;
    await w.clock.advance(ms + 600);
    const X = vm.runInContext(o.state, w.ctx), name = `${label} ${tier}`;
    ok(`${name}:連按三下只送一次`, calls0 === 1 && w.ipc.filter((n) => n === o.ipc).length === 1, w.ipc);
    ok(`${name}:200ms 前畫面不變(沒出環、沒有進行中的列、鈕態不變)`, early.every((x) => !x.shown), early);
    const shownAt = w.snaps.find((x) => x.shown), lastShown = [...w.snaps].reverse().find((x) => x.shown), result = w.snaps.find((x) => x.t >= (ms >= 200 ? Math.max(ms, 500) : ms) && !x.shown && !x.busy);
    if (ms >= 200) {
      ok(`${name}:200ms 出環${o.want.step ? `,那一列(${o.want.step})畫成進行中` : `,環在 ${o.want.btn}`}`, !!shownAt && shownAt.t === 200 && (o.want.step ? shownAt.pendStep === o.want.step : shownAt.pendBtn === o.want.btn), shownAt);
      ok(`${name}:出環後至少 300ms 才寫結果(${Math.max(ms, 500)}ms)`, !!result && result.t === Math.max(ms, 500) && w.snaps.filter((x) => x.t < Math.max(ms, 500)).every((x) => x.msg === null && (o.sentFrom === undefined || x.sent === o.sentFrom)), { result, lastShown });
    } else ok(`${name}:回來時沒出過環,直接寫結果`, !shownAt && !!result && result.t === ms, w.snaps);
    ok(`${name}:回來之後鎖解開、記號清掉`, !X.busy && !X.pendStep && !w.ctx.waitBusy(o.key), { busy: X.busy, pend: X.pendStep });
    if (fail) ok(`${name}:失敗回到可按、原因一句${o.keep ? "、欄位內容還在" : ""}`, (o.afterFail ? o.afterFail(X, w) : !!X.msg) && (!o.keep || o.keep(X)), { msg: X.msg, X: o.keep ? o.keep(X) : null });
    else if (o.after) ok(`${name}:成功照現況分流`, o.after(X, w), { sent: X.sent, msg: X.msg });
  }
}

(async () => {
  /* ── 群益本機 ── */
  await runButton("CL5 列上的鈕(caplStep probe)", { key: "capl", state: "CAPL", ipc: "caplStep", press: "caplStep('probe')", want: { step: "probe" }, sentFrom: null,
    after: (X) => X.sent && X.sent.step === "probe" && !X.msg, afterFail: (X) => X.msg && X.msg.code === "FAILED" && !X.sent });
  await runButton("CL1 開啟憑證精靈", { key: "capl", state: "CAPL", ipc: "caplWizard", press: "caplOpenWizard(false, 'go')", want: { btn: "go" }, okCode: "OK",
    after: (X) => X.wiz === true, afterFail: (X) => X.err === "launch" && !X.wiz });
  await runButton("CL1 還是要開", { key: "capl", state: "CAPL", ipc: "caplWizard", press: "caplOpenWizard(true)", want: { btn: "anyway" }, okCode: "OK", after: (X) => X.wiz === true, afterFail: (X) => X.err === "launch" });
  await runButton("CL1 再開一次憑證精靈", { key: "capl", state: "CAPL", ipc: "caplWizard", press: "caplOpenWizard(false, 'again')", want: { btn: "again" }, okCode: "OK", after: (X) => X.wiz === true, afterFail: (X) => X.err === "launch" });
  await runButton("CL2 匯入", { key: "capl", state: "CAPL", ipc: "caplImport", setup: (w) => vm.runInContext("CAPL.picked = true; CAPL.ppw = 'pfxpw';", w.ctx), press: "caplImport()", want: { btn: "go" },
    okV: { code: "OK", expiry: "2027/01/01" }, after: (X) => X.done === "2027/01/01" && X.ppw === "", failCode: "PFX_PASSWORD", failV: { code: "PFX_PASSWORD" }, afterFail: (X) => X.pfxErr === "PFX_PASSWORD", keep: (X) => X.ppw === "pfxpw" });
  await runButton("CL3 開始開通", { key: "capl", state: "CAPL", ipc: "caplConnect", setup: (w) => vm.runInContext("CAPL.id = 'A123456789'; CAPL.pw = 'pw1';", w.ctx), press: "caplGo()", want: { btn: "go" },
    after: (X) => X.flow && X.sent && X.sent.step === "bind" && X.pw === "", afterFail: (X) => X.msg && X.msg.code === "FAILED" && !X.flow, keep: (X) => X.id === "A123456789" && X.pw === "pw1" });
  { // CL4 多段:存密碼 → 確認帳密,一路同一個記號
    for (const [tier, ms, fail] of TIERS) {
      const w = world(); vm.runInContext("CAPL.pw = 'newpw'; CAPL.recheck = true; CAPL.flow = true;", w.ctx);
      w.replies.caplConnect = fail ? { code: "BAD_PW", ms } : { code: "OK", ms }; w.replies.caplStep = { code: "SENT", ms };
      vm.runInContext("caplRecheck()", w.ctx); await w.clock.advance(50); vm.runInContext("caplRecheck()", w.ctx);
      const gaps = []; for (let i = 0; i < Math.ceil((2 * ms + 800) / 50); i++) { await w.clock.advance(50); if (w.ctx.waitBusy("capl") === false && vm.runInContext("CAPL.busy", w.ctx)) gaps.push(w.clock.now - T0); }
      const X = vm.runInContext("CAPL", w.ctx);
      ok(`CL4 重新確認 ${tier}:連按只存一次密碼;${fail ? "沒存成 → 收環才寫那一句、密碼還在" : "兩段之間記號不收、最後一段回來才收"}`,
        w.ipc.filter((n) => n === "caplConnect").length === 1 && gaps.length === 0 && !X.busy && (fail ? X.msg && X.msg.code === "BAD_PW" && X.pw === "newpw" && w.ipc.indexOf("caplStep") < 0
          : w.ipc.filter((n) => n === "caplStep").length === 1 && X.sent && X.sent.step === "probe" && X.pw === "" && (ms < 200 || w.snaps.filter((x) => x.shown).every((x) => x.pendStep === "probe"))), { ipc: w.ipc, gaps, msg: X.msg, sent: X.sent });
    }
  }
  { // CL6 刪舊證:框留著(stay)、200ms 才鎖、刪不掉寫在框裡;刪掉了接著確認帳密,回來才解鎖關框
    for (const fail of [false, true]) {
      const w = world(); vm.runInContext("CAPL.old = { n: 2, keep: null }; CAPL.flow = true;", w.ctx);
      w.replies.caplOld = { ms: 3000, v: fail ? { code: "OK", n: 1, keep: null } : { code: "OK", n: 0 } }; w.replies.caplStep = { code: "SENT", ms: 3000 };
      let locks = []; w.ctx.delOkBusy = (on) => locks.push([w.clock.now - T0, on]);
      vm.runInContext("caplOldConfirm(null)", w.ctx);
      const box = w.boxes[0];
      ok(`CL6 確認框帶 stay(按了不先關框)${fail ? "" : ""}`, box && box.stay === true);
      box.onOk(); await w.clock.advance(50); box.onOk(); await w.clock.advance(100);
      const early = locks.slice();
      await w.clock.advance(7000);
      const closed = w.boxes.includes("closed");
      ok(`CL6 ${fail ? "刪不掉" : "刪掉"}:連按只刪一次;200ms 前不鎖;${fail ? "解鎖、框留著、那一句寫在框裡" : "接著確認帳密,回來才解鎖並關框"}`,
        w.ipc.filter((n) => n === "caplOld").length === 1 && early.length === 0 && locks[0] && locks[0][0] === 200 && locks[0][1] === true && locks[locks.length - 1][1] === false
          && (fail ? !closed && w.ipc.indexOf("caplStep") < 0 && locks[locks.length - 1][0] === 3000 : closed && w.ipc.filter((n) => n === "caplStep").length === 1 && locks[locks.length - 1][0] === 6000),
        { ipc: w.ipc, locks, closed });
    }
  }
  { // 刪舊證框:等待中 CAPL 被換掉(關框／換交易所),框的鎖照樣放掉(稽核 S1)
    for (const stage of ["old", "probe"]) {
      const w = world(); vm.runInContext("CAPL.old = { n: 2, keep: null }; CAPL.flow = true;", w.ctx);
      w.replies.caplOld = { ms: 3000, v: { code: "OK", n: 0 } }; w.replies.caplStep = { code: "SENT", ms: 3000 };
      const locks = []; w.ctx.delOkBusy = (on) => locks.push(on);
      vm.runInContext("caplOldConfirm(null)", w.ctx); w.boxes[0].onOk();
      await w.clock.advance(stage === "old" ? 1000 : 4000);
      vm.runInContext("CAPL = caplBlank();", w.ctx);   // 不走 caplForget 的 waitDrop:最壞情況
      await w.clock.advance(6000);
      ok(`CL6 第 ${stage === "old" ? "一" : "二"} 段等待中 CAPL 被換掉:鎖照樣放掉(取消與 ✕ 不會一直停用)`, locks[0] === true && locks[locks.length - 1] === false && !w.ctx.$("del-scrim").dataset.lock && !w.ctx.$("del-cancel").disabled, { locks });
    }
  }
  { // 關框:記號丟掉,晚到的回條不上畫面
    const w = world(); w.replies.caplStep = { code: "SENT", ms: 3000 };
    vm.runInContext("caplStep('probe')", w.ctx); await w.clock.advance(300);
    vm.runInContext("caplForget()", w.ctx); await w.clock.advance(3500);
    const X = vm.runInContext("CAPL", w.ctx);
    ok("群益本機:等待中關框 → 記號丟掉、晚到的回條不寫進新開的框", !w.ctx.waitBusy("capl") && !X.sent && !X.busy && vm.runInContext("caplStep('probe'); CAPL.busy", w.ctx) === true);
  }

  /* ── 群益雲端 ── */
  await runButton("CC2 列上的鈕(capStep probe)", { key: "cap", state: "CAP", ipc: "capitalStep", setup: (w) => vm.runInContext("CAP.phase = 'flow';", w.ctx), press: "capStep('probe')", want: { step: "probe" }, sentFrom: null,
    after: (X) => X.sent && X.sent.step === "probe", afterFail: (X) => X.msg && X.msg.code === "FAILED" });
  await runButton("CC1 上傳並匯入", { key: "cap", state: "CAP", ipc: "capitalUpload", setup: (w) => vm.runInContext("CAP.phase = 'flow'; CAP.file = { name: 'a.pfx' }; CAP.ppw = 'pp';", w.ctx), press: "capUpload()", want: { step: "pfx" },
    after: (X) => X.sent && X.sent.step === "pfx" && X.ppw === "", afterFail: (X) => !!X.msg, keep: (X) => X.ppw === "pp" });
  for (const [tier, ms, fail] of TIERS) {   // CC3 多段
    const w = world(); vm.runInContext("CAP.phase = 'flow'; CAP.recheck = true; CAP.id = 'A123456789'; CAP.pw = 'npw';", w.ctx);
    w.replies.capitalCreds = fail ? { code: "REJECTED", ms } : { code: "OK", ms }; w.replies.capitalStep = { code: "SENT", ms };
    vm.runInContext("capRecheck()", w.ctx); await w.clock.advance(50); vm.runInContext("capRecheck()", w.ctx);
    const gaps = []; for (let i = 0; i < Math.ceil((2 * ms + 800) / 50); i++) { await w.clock.advance(50); if (!w.ctx.waitBusy("cap") && vm.runInContext("CAP.busy", w.ctx)) gaps.push(w.clock.now - T0); }
    const X = vm.runInContext("CAP", w.ctx);
    ok(`CC3 重新確認 ${tier}:連按只存一次;${fail ? "沒存成 → 那一句、帳密還在" : "兩段之間記號不收、確認帳密回來才收"}`,
      w.ipc.filter((n) => n === "capitalCreds").length === 1 && gaps.length === 0 && !X.busy && !w.ctx.waitBusy("cap")
        && (fail ? !!X.msg && X.pw === "npw" && w.ipc.indexOf("capitalStep") < 0 : w.ipc.filter((n) => n === "capitalStep").length === 1 && X.sent && X.sent.step === "probe"), { ipc: w.ipc, gaps, msg: X.msg });
  }

  /* ── 統一 ── */
  await runButton("P4 列上的鈕(presStep test_order)", { key: "pres", state: "PRES", ipc: "presidentStep", setup: (w) => vm.runInContext("PRES.phase = 'flow';", w.ctx), press: "presStep('test_order')", want: { step: "test_order" }, sentFrom: null,
    after: (X) => X.sent && X.sent.step === "test_order", afterFail: (X) => X.msg && X.msg.step === "test_order" });
  await runButton("P2 用這張憑證", { key: "pres", state: "PRES", ipc: "presidentCert", setup: (w) => vm.runInContext("PRES.phase = 'flow'; PRES.caPw = 'ca';", w.ctx), press: "presUseCert()", want: { step: "cert" },
    after: (X) => X.sent && X.sent.step === "cert" && X.caPw === "", failCode: "PFX_PASSWORD", afterFail: (X) => X.msg && X.msg.code === "PFX_PASSWORD", keep: (X) => X.caPw === "ca" });
  await runButton("P1 開啟憑證e總管", { key: "pres", state: "PRES", ipc: "presidentTcem", press: "presOpenTcem('go')", want: { btn: "go" }, okCode: "OK",
    after: (X) => X.waitTcem === true, afterFail: (X) => X.tcemMsg === "pres.tcem.fail" });
  await runButton("P5 開始開通", { key: "pres", state: "PRES", ipc: "presidentCreds", setup: (w) => vm.runInContext("PRES.phase = 'form'; PRES.acct = '70000011234'; PRES.pw = 'pw';", w.ctx), press: "presGo()", want: { btn: "go" }, okCode: "OK",
    replies: { presidentInfo: { ms: 0, v: { saved: true } } }, after: (X) => X.phase === "flow", afterFail: (X) => X.msg && X.msg.step === "creds" && X.phase === "form", keep: (X) => X.pw === "pw" && X.acct === "70000011234" });
  for (const [tier, ms, fail] of TIERS) {   // P3 多段
    const w = world(); vm.runInContext("PRES.phase = 'flow'; PRES.recheck = true; PRES.pw = 'npw'; PRES.info = { account: '70000011234', saved: true };", w.ctx);
    w.replies.presidentCreds = { code: "OK", ms }; w.replies.presidentInfo = { ms: 0, v: { account: "70000011234", saved: true } }; w.replies.presidentCert = fail ? { code: "FAILED", ms } : { code: "OK", ms }; w.replies.presidentStep = { code: "SENT", ms };
    vm.runInContext("presRecheck()", w.ctx); await w.clock.advance(50); vm.runInContext("presRecheck()", w.ctx);
    const gaps = []; for (let i = 0; i < Math.ceil((3 * ms + 900) / 50); i++) { await w.clock.advance(50); if (!w.ctx.waitBusy("pres") && vm.runInContext("PRES.busy", w.ctx)) gaps.push(w.clock.now - T0); }
    const X = vm.runInContext("PRES", w.ctx);
    ok(`P3 用新密碼確認 ${tier}:連按只存一次;三段之間記號不收;${fail ? "重綁沒成 → 回選憑證、那一句" : "確認登入回來才收"}`,
      w.ipc.filter((n) => n === "presidentCreds").length === 1 && gaps.length === 0 && !X.busy && !w.ctx.waitBusy("pres")
        && (fail ? X.recert === true && X.msg && X.msg.step === "cert" : w.ipc.filter((n) => n === "presidentStep").length === 1 && X.sent && X.sent.step === "probe"), { ipc: w.ipc, gaps, msg: X.msg });
  }

  /* ── 永豐 ── */
  await runButton("S1 列上的鈕(spStep sim_test)", { key: "sp", state: "SP", ipc: "sinopacStep", setup: (w) => vm.runInContext("SP.phase = 'flow';", w.ctx), press: "spStep('sim_test')", want: { step: "sim_test" }, sentFrom: null,
    after: (X) => X.sent && X.sent.step === "sim_test", afterFail: (X) => X.msg && X.msg.step === "sim_test" });
  { const w = world(); vm.runInContext("SP.phase = 'flow';", w.ctx); w.replies.sinopacStep = { code: "REBOUND", ms: 300 };
    vm.runInContext("spStep('probe')", w.ctx); await w.clock.advance(1000);
    ok("S1 回條是換畫面的碼(REBOUND):環收了照現況回表單", vm.runInContext("SP.phase", w.ctx) === "form" && !w.ctx.waitBusy("sp")); }
  { const w = world(); vm.runInContext("PRES.phase = 'flow';", w.ctx); w.replies.presidentStep = { code: "SECRETS_STALE", ms: 300 };
    vm.runInContext("presStep('probe')", w.ctx); await w.clock.advance(1000);
    ok("P4 回條是換畫面的碼(SECRETS_STALE):環收了照現況回選憑證", vm.runInContext("PRES.recert", w.ctx) === true && !w.ctx.waitBusy("pres")); }
  /* ── 富邦 ── */
  await runButton("富邦 列上的鈕(fbStep probe)", { key: "fb", state: "FB", ipc: "fubonStep", setup: (w) => vm.runInContext("FB.phase = 'flow';", w.ctx), press: "fbStep('probe')", want: { step: "probe" }, sentFrom: null,
    after: (X) => X.sent && X.sent.step === "probe", afterFail: (X) => X.msg && X.msg.step === "probe" });
  for (const [code, ok2] of [["OK", true], ["SENT", false], ["LOG_NOT_SDK", false]]) { const w = world(); vm.runInContext("FB.phase = 'flow';", w.ctx); let n = 0; const step = w.ctx.window.blave.fubonStep;
    w.ctx.window.blave.fubonStep = (name) => { n++; w.replies.fubonStep = { code: name === "clear_log" ? code : "OK", ms: 50 }; return step(name); };
    vm.runInContext("fbStep('clear_log')", w.ctx); await w.clock.advance(3000);
    ok("富邦 刪掉紀錄檔回 " + code + (ok2 ? " → 接著登入" : " → 不接著登入、講出來"), n === (ok2 ? 2 : 1) && (ok2 || (vm.runInContext("FB.msg", w.ctx) || {}).code === code)); }
  // 送到雲端主機的每一步都帶開框時那一台;被擋下、或等的時候換了,下一步都不接著送
  for (const how of ["被擋下", "等的時候換了", "沒換"]) { const w = world(), lost = []; let given = null; w.ctx.cxLost = (r, own) => { lost.push([r && r.code, own]); return !!r && r.code === "UNDELIVERED"; }; w.ctx.trSameOwner = (_S, own) => { given = own; return how !== "等的時候換了"; };
    w.replies.capitalCreds = { code: how === "被擋下" ? "UNDELIVERED" : "OK", ms: 10 }; w.replies.capitalStep = { code: "SENT", ms: 10 };
    vm.runInContext("CXF.own = '1|u5'; CAP.phase = 'flow'; CAP.id = 'A123456789'; CAP.pw = 'pw'; capSaveCreds(() => capStep('setup'))", w.ctx); await w.clock.advance(2000);
    ok("雲端群益存帳密:" + how + (how === "沒換" ? " → 接著裝元件" : " → 不接著裝元件"), w.ipc.filter((n) => n === "capitalStep").length === (how === "沒換" ? 1 : 0) && lost[0][1] === "1|u5" && (how === "被擋下" || given === "1|u5"), [w.ipc, lost, given]); }
  { const w = world(); vm.runInContext("CAP.phase = 'flow';", w.ctx); w.replies.capitalStep = { code: "NOT_CAPABLE", ms: 300 };
    vm.runInContext("capStep('setup')", w.ctx); await w.clock.advance(1000);
    ok("CC2 回條是換畫面的碼(NOT_CAPABLE):環收了照現況交給 agent", vm.runInContext("CAP.notCapable", w.ctx) === true && !w.ctx.waitBusy("cap")); }
  { const w = world(); vm.runInContext("CAPL.flow = true;", w.ctx); w.replies.caplStep = { code: "PW_RECHECK_NEEDED", ms: 300 };
    vm.runInContext("caplStep('probe')", w.ctx); await w.clock.advance(1000);
    ok("CL5 回條是換畫面的碼(PW_RECHECK_NEEDED):環收了照現況回重填密碼", vm.runInContext("CAPL.recheck", w.ctx) === true && !w.ctx.waitBusy("capl")); }

  /* ── 連好之後群益登入停了、原因不明,確認帳密被主機當場拒絕(設計 capital-login-stopped §10.4 第 6、7 點)。判停用 trade.js 的真 code ── */
  { const tr = read("trade.js"), fn = (n) => tr.slice(tr.indexOf("function " + n + "("), tr.indexOf("\n}\n", tr.indexOf("function " + n + "(")) + 2), line = (n) => { const i = tr.indexOf("function " + n + "("); return tr.slice(i, tr.indexOf("\n", i)); };
    const el = (tag, cls, text) => ({ tag, cls, text: text || "", id: "", kids: [], dataset: {}, attrs: {}, on: {}, append(...k) { this.kids.push(...k); }, appendChild(k) { this.kids.push(k); return k; }, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; }, addEventListener(k, f) { this.on[k] = f; }, set textContent(v) { this.text = v; } });
    const view1 = (F, c) => vm.runInContext(F.view, c), flat = (n) => [n].concat(...n.kids.map(flat)), S0 = T0 / 1000, UNK = { reason: "UNKNOWN", at: S0 - 60 };
    const mk = (stop, o) => { const w = world(), c = w.ctx; c.trEl = el; c.document = { createDocumentFragment: () => el("frag"), createElementNS: (_n, t2) => el(t2) };
      vm.runInContext([fn("trCapCloudStop"), fn("trCapWip"), line("trCaplStopped"), line("trCaplLoginStopped")].join("\n") + "\nCAP.phase = 'flow'; CAPL.flow = true; CAPL.setupSent = true;", c);
      w.set = (s, p) => { const cc = Object.assign({ updated_at: S0 - 5, busy: null, setup: { status: "ok", at: S0 - 900 }, cert: { status: "ok", at: S0 - 800 }, probe: Object.assign({ status: "ok", state: "ok", at: S0 - 700, code: null }, p), worker: { status: "ok", at: S0 - 690 } }, (o || {}).cc); if (s !== undefined) cc.login_stop = s;
        c.TR_BAGS.cloud.st = { report: { capital_connect: cc, account: { venues: { capital: (o || {}).acct || { ok: false, ever_ok: true } } } } }; };
      w.set(stop, (o || {}).probe); vm.runInContext("CAP.credsUpd = " + (S0 - 100) + "; CAP.setupSent = true;", c);   // 剛重新填過帳密:之前那份確認不算
      w.rows = () => { const view = vm.runInContext("CAP.view = capView(capCC(), CAP, { win: true, now: Date.now() })", c), ol = vm.runInContext("capRows(capCC() && CAP.view, capCC())", c); const list = (Array.isArray(ol) ? ol : ol.kids).map((li) => { const all = flat(li), mk2 = all.find((n) => n.cls === "cap-mk"); return { name: all.find((n) => n.cls === "cap-n").text, mark: mk2.kids[0].tag === "svg" ? "done" : mk2.kids[0].cls, all: all.map((n) => n.text), say: all.filter((n) => /^cap-do/.test(n.cls || "")).map((n) => n.text), btn: all.filter((n) => n.tag === "button").map((n) => n.id) }; }); return { view, list, row: (k) => list.find((x) => x.name === k) }; };
      return w; };
    const refuse = async (w, name) => { w.replies.capitalStep = { code: "PW_RECHECK_NEEDED", ms: 300 }; vm.runInContext("capStep('" + name + "')", w.ctx); await w.clock.advance(1000); };
    { const w = mk(UNK); await refuse(w, "probe"); const r = w.rows(), rd = r.row("cap.s.read"), sg = r.row("cap.s.sign"), X = vm.runInContext("CAP", w.ctx);
      ok("原因不明被拒:不當成密碼不對;讀取帳戶那列「這一步沒成功」+ 再查一次 + 交給 agent;簽署打勾", X.recheck === false && r.view === "c-probe-fail" && rd.mark === "fault-mark" && rd.say.join() === "capl.stepFail" && rd.btn.join() === "cap-probe,cap-ho" && sg.mark === "done" && !r.row("cap.s.pw"), r);
      const n0 = w.ipc.length; for (let i = 0; i < 20; i++) { vm.runInContext("capAdvance(capView(capCC(), CAP, { win: true, now: Date.now() }), capCC())", w.ctx); await w.clock.advance(3000); }
      ok("被拒之後不自己再送;按一次〔再查一次〕只送一次", w.ipc.length === n0 && (vm.runInContext("capStep('probe'); capStep('probe')", w.ctx), await w.clock.advance(1000), w.ipc.length === n0 + 1), w.ipc);
      w.set({ reason: "LOCKED", at: S0 - 60 }); const a = w.rows(); w.set({ reason: "LOCKED", at: null }); const a2 = w.rows(); w.set({ reason: "PASSWORD", at: S0 - 60 }); const b = w.rows(); w.set({ reason: "PASSWORD", at: null }); const b2 = w.rows();
      ok("回報講出原因:同一個框換成被鎖、密碼不對那一格;PASSWORD 沒帶時間的還是不明", [a, a2, b, b2].map((x) => x.view).join() === "c-pw-locked,c-pw-locked,c-pw-err,c-probe-fail" && !!a.row("cap.s.pw") && !!b.row("cap.s.pw"), [a.view, a2.view, b.view, b2.view]);
      w.set(UNK, { status: "failed", state: "timeout", at: S0 + 5 }); const d = w.rows(); w.set(UNK, { status: "failed", state: "unknown", at: S0 + 5 }); const e = w.rows(); w.set(UNK, { status: "failed", state: "no_accounts", at: S0 + 5 }); const g = w.rows();
      ok("之後的確認有了結果:照新的結果畫(逾時講逾時、沒有代碼的是「這一步沒成功」、沒簽署的到簽署)", d.view === "c-probe-fail" && d.row("cap.s.read").say.join() === "cap.err.timeout" && e.row("cap.s.read").say.join() === "capl.stepFail" && e.row("cap.s.sign").mark === "done" && g.view === "c-sign", [d, e, g.view]); }
    { const old = (state) => ({ probe: { status: "failed", state, at: S0 - 700 } }), w = mk(UNK, old("timeout")); await refuse(w, "probe"); const r = w.rows();
      const x = mk(UNK, old("no_credentials")); await refuse(x, "probe"); x.set({ reason: "PASSWORD", at: S0 - 60 }, old("no_credentials").probe); const p = x.rows().row("cap.s.pw");
      ok("被拒時畫面還留著更早那次確認的結果:不拿來講(逾時、讀不到帳密都是舊的)", r.row("cap.s.read").say.join() === "capl.stepFail" && p.all.includes("cap.err.pw") && !p.all.includes("cap.err.noCreds"), [r.row("cap.s.read"), p]);
      x.replies.capitalCreds = { code: "OK", ms: 10 }; vm.runInContext("CAP.id = 'A123456789'; CAP.pw = 'pw'; capSaveCreds(null)", x.ctx); await x.clock.advance(2000);
      ok("重新存過帳密:被拒那個記號一起清", vm.runInContext("CAP.refused", x.ctx) === null && x.ipc.includes("capitalCreds")); }
    for (const [label, stop, o, name] of [["停的原因是密碼不對", { reason: "PASSWORD", at: S0 - 60 }, null, "probe"], ["停的原因是被鎖", { reason: "LOCKED", at: S0 - 60 }, null, "probe"], ["沒停", null, null, "probe"], ["舊主機沒回報", undefined, null, "probe"], ["第一次開通", UNK, { acct: { ok: false }, cc: { worker: { status: "idle", at: null } } }, "probe"], ["送的是我已解鎖", UNK, null, "unlock"]]) {
      const w = mk(stop, o); await refuse(w, name); const X = vm.runInContext("CAP", w.ctx);
      ok("被拒照舊當帳密要重填:" + label, X.recheck === true && X.refused === null && w.rows().view === (name === "unlock" ? "c-pw-change" : "c-pw-err"), X); }
    { const w = mk(UNK); await refuse(w, "finish"); ok("起下單程式那一步被拒也一樣:不說密碼不對", vm.runInContext("CAP.recheck", w.ctx) === false && w.rows().view === "c-probe-fail", w.rows()); }
    { const w = mk(UNK, { acct: { ok: false }, cc: { worker: { status: "idle", at: null } }, probe: { status: "failed", state: "unknown", at: S0 - 5 } }), r = w.rows();
      ok("第一次開通失敗在讀取帳戶:簽署照舊是還沒做、字照舊", r.view === "c-probe-fail" && r.row("cap.s.sign").mark === "todo" && r.row("cap.s.read").say.join() === "cap.err.unknownCode", r); }
    { const w = mk(UNK, { cc: { cert: { status: "idle", at: null } }, probe: { status: "failed", state: "timeout", at: S0 - 5 } }), r = w.rows();
      ok("連好過、沒有憑證紀錄的主機:失敗掛在讀取帳戶,不倒回憑證那一列", r.row("cap.s.read").mark === "fault-mark" && r.row("cap.s.sign").mark === "done", r); }
    { const w = mk(UNK); w.replies.capitalStep = { code: "PW_RECHECK_NEEDED", ms: 300 }; vm.runInContext("capStep('probe')", w.ctx); await w.clock.advance(100); w.set({ reason: "LOCKED", at: S0 - 60 }); await w.clock.advance(900);
      ok("送出去到被拒之間,回報已經講是被鎖:畫被鎖那一格,不叫他重打密碼", vm.runInContext("CAP.recheck", w.ctx) === false && w.rows().view === "c-pw-locked", w.rows().view); }
    { // 這台電腦:同一件事。worker.error 是機器寫的停因(runtime capital_local)
      const LW = (why, p, at) => ({ updated_at: S0, setup: { status: "ok", at: 1 }, probe: p || { status: "ok", state: "ok", at: S0 - 900 }, worker: { status: "failed", error: "LOGIN_FAILED:" + why, at: at || S0 - 60, ok_at: S0 - 800 } });
      const lm = (lc) => { const w = mk(null); w.lset = (x) => { w.ctx.TR_BAGS.local.st = { running: true, report: { capital_local_connect: x } }; }; w.lset(lc); w.replies.caplStep = { code: "PW_RECHECK_NEEDED", ms: 300 };
        w.lview = () => vm.runInContext("caplFlowView(caplCC(), CAPL, Date.now())", w.ctx); w.lread = () => flat(vm.runInContext("caplFlowRows(caplFlowView(caplCC(), CAPL, Date.now()), caplCC())", w.ctx)); w.X = () => vm.runInContext("CAPL", w.ctx); w.tick = () => vm.runInContext("caplAdvance(caplFlowView(caplCC(), CAPL, Date.now()), caplCC())", w.ctx); return w; };
      const w = lm(LW("unknown")); w.tick(); await w.clock.advance(1000); const n = () => w.ipc.filter((x) => x === "caplStep").length, r = w.lread();
      ok("這台電腦:自動確認被拒 → 「這一步沒成功」+ 再查一次、簽署打勾;不是重填密碼", n() === 1 && w.lview() === "l-probe-fail" && w.X().recheck === false && r.some((x) => x.text === "capl.stepFail") && r.some((x) => x.id === "capl-probe") && !r.some((x) => x.id === "capl-recheck"), w.lview());
      for (let i = 0; i < 20; i++) { w.tick(); await w.clock.advance(3000); }
      ok("這台電腦:被拒之後不自己再送", n() === 1, w.ipc);
      const seen = ["pw_locked", "pw_wrong", "unknown"].map((why) => { w.lset(LW(why, null, S0 - 1)); return w.lview(); });
      ok("這台電腦:機器寫出原因就換成被鎖、密碼不對那一格,不用重開框", seen.join() === "l-pw-locked,l-pw-err,l-probe-fail", seen);
      const q = lm(LW("unknown")); vm.runInContext("caplStep('probe')", q.ctx); await q.clock.advance(100); q.lset(LW("pw_locked", null, S0)); await q.clock.advance(900);
      ok("這台電腦:送出去到被拒之間,機器已經寫出被鎖:畫被鎖那一格", q.X().recheck === false && q.lview() === "l-pw-locked", q.lview());
      const k = lm(LW("pw_wrong")); vm.runInContext("caplStep('probe')", k.ctx); await k.clock.advance(1000); const u = lm(LW("unknown")); vm.runInContext("caplStep('probe', { afterUnlock: true })", u.ctx); await u.clock.advance(1000);
      ok("這台電腦:原因本來就清楚、或送的是我已解鎖,被拒照舊重填", k.X().recheck === true && k.lview() === "l-pw" && u.X().recheck === true && u.lview() === "l-pw-change", [k.lview(), u.lview()]); }
    // 裝元件、起下單程式沒送成:那一列有〔再試一次〕,不是一直轉圈;不自己重送,連按只送一次。兩個框同一張表
    { const cloud = { X: "CAP", ipc: "capitalStep", adv: "capAdvance(capView(capCC(), CAP, { win: true, now: Date.now() }), capCC())", view: "capView(capCC(), CAP, { win: true, now: Date.now() })", rows: "capRows(capView(capCC(), CAP, { win: true, now: Date.now() }), capCC())", retry: "cap-retry", btns: { setup: "cap-retry", finish: "cap-retry,cap-ho" } };
      const local = { X: "CAPL", ipc: "caplStep", adv: "caplAdvance(caplFlowView(caplCC(), CAPL, Date.now()), caplCC())", view: "caplFlowView(caplCC(), CAPL, Date.now())", rows: "caplFlowRows(caplFlowView(caplCC(), CAPL, Date.now()), caplCC())", retry: "capl-retry", btns: { setup: "capl-retry", start: "capl-retry" } };
      const okS = { status: "ok", at: S0 - 900 }, idle = { status: "idle", at: null }, pok = { status: "ok", state: "ok", at: S0 - 9 }, base = (o) => Object.assign({ updated_at: S0, busy: null, setup: okS, cert: okS, probe: pok, worker: idle }, o);
      const stopped = { status: "failed", error: "LOGIN_FAILED:pw_locked", at: S0 - 60, ok_at: S0 - 800 };
      const CASES = [["雲端裝元件", cloud, "setup", base({ setup: idle, cert: idle, probe: idle }), "c-setup-fail", "cap.s.setup", "setup"], ["雲端裝元件(主機還沒有回報)", cloud, "setup", null, "c-setup-fail", "cap.s.setup", "setup"],
        ["雲端起下單程式", cloud, "finish", base(), "c-finish-fail", "cap.s.read", "worker"],
        ["這台電腦裝元件", local, "setup", base({ setup: idle, probe: idle }), "l-setup-fail", "cap.s.setup", "setup"], ["這台電腦起下單程式", local, "start", base(), "l-start-fail", "cap.s.read", "worker"],
        ["這台電腦停單後重新登入", local, "start", base({ worker: stopped }), "l-start-fail", "cap.s.read", "worker"]];
      for (const [label, F, step, cc0, want, rowName, sec] of CASES) for (const how of ["斷線", "BUSY", "REJECTED"]) {
        const w = mk(null), c = w.ctx, put = (cc) => { c.TR_BAGS.cloud.st = c.TR_BAGS.local.st = { running: true, report: { capital_connect: cc, capital_local_connect: cc } }; }; put(cc0);
        vm.runInContext("CAP.credsUpd = undefined; CAP.setupSent = false; CAPL.setupSent = false;", c);
        w.replies[F.ipc] = how === "斷線" ? { v: null, ms: 300 } : { code: how, ms: 300 };
        const press = (x) => x.btn[0] && x.btn[0].on.click(), n = () => w.ipc.filter((x) => x === F.ipc).length, view = () => vm.runInContext(F.view, c), row = () => { const li = flat(vm.runInContext(F.rows, c)).filter((x) => /^cap-step( |$)/.test(x.cls || "")).find((x) => flat(x).some((y) => y.cls === "cap-n" && y.text === rowName)); const all = flat(li); return { mark: all.find((x) => x.cls === "cap-mk").kids[0].cls, say: all.filter((x) => /^cap-do/.test(x.cls || "")).map((x) => x.text), btn: all.filter((x) => x.tag === "button") }; };
        vm.runInContext(F.adv, c); await w.clock.advance(1000); const r = row(), v = view();
        for (let i = 0; i < 10; i++) { vm.runInContext(F.adv, c); await w.clock.advance(3000); }
        const auto = n(); press(r); press(r); await w.clock.advance(1000); const again = n(), still = view();
        w.replies[F.ipc] = { code: "SENT", ms: 300 }; press(row()); await w.clock.advance(1000); const run = view();
        put(Object.assign(base(), cc0, { updated_at: S0 + 9, [sec]: { status: "ok", at: S0 + 9 } })); vm.runInContext(F.adv, c); await w.clock.advance(1000);
        ok(`${label}沒送成(${how}):「這一步沒成功」+〔再試一次〕、不自己重送;連按只送一次;送成了照常往下`, v === want && r.mark === "fault-mark" && r.say.join() === "capl.stepFail" && r.btn.map((b) => b.id).join() === F.btns[step] && auto === 1 && again === 2 && still === want
          && !/-fail$/.test(run) && !/-fail$/.test(view()) && vm.runInContext(F.X + ".failed", c) === null, { v, r, auto, again, still, run, end: view() }); }
      for (const [label, F, step, , want, , sec] of CASES.filter((x) => x[2] !== "setup")) { const w = mk(null), c = w.ctx, put = (cc) => { c.TR_BAGS.cloud.st = c.TR_BAGS.local.st = { running: true, report: { capital_connect: cc, capital_local_connect: cc } }; }; put(base());
        vm.runInContext("CAP.credsUpd = undefined;", c); w.replies[F.ipc] = { v: null, ms: 300 }; vm.runInContext(F.adv, c); await w.clock.advance(100); put(base({ [sec]: { status: "running", at: S0 + 1 } })); await w.clock.advance(900); const a = view1(F, c); put(base({ [sec]: { status: "failed", error: "SNAPSHOT_ERROR", at: S0 + 2 } }));
        const say = flat(vm.runInContext(F.rows, c)).filter((x) => /^cap-do/.test(x.cls || "")).map((x) => x.text);
        ok(`${label}:回條沒來但其實有跑到 → 照回報畫`, !/-fail$/.test(a) && view1(F, c) === want && say.join() === "cap.err.snapshot", [a, say]); }
      { const w = mk(null), c = w.ctx; vm.runInContext("CAP.failed = { step: 'finish', at: null }; CAP.id = 'A123456789'; CAP.pw = 'pw';", c); w.replies.capitalCreds = { code: "OK", ms: 10 }; vm.runInContext("capSaveCreds(null)", c); await w.clock.advance(2000);
        const u = mk(null); u.ctx.TR_BAGS.local.st = { running: true, report: { capital_local_connect: base() } }; vm.runInContext("CAPL.failed = { step: 'start', at: null }; CAPL.pw = 'pw';", u.ctx); u.replies.caplConnect = { v: { code: "OK", resume: true }, ms: 10 }; vm.runInContext("caplRecheck()", u.ctx); await u.clock.advance(2000);
        const z = mk(null); vm.runInContext("CAP.failed = { step: 'finish', at: null }; CAPL.failed = { step: 'start', at: null }; capStep('probe'); caplStep('probe')", z.ctx); await z.clock.advance(1000);
        ok("送別的一步不清掉起下單程式那個記號(自動那次用掉了,清了會一直轉圈)", !!vm.runInContext("CAP.failed && CAPL.failed", z.ctx) && z.ipc.includes("capitalStep") && z.ipc.includes("caplStep"));
        ok("重存交易密碼:沒送成的記號一起清", vm.runInContext("CAP.failed", c) === null && w.ipc.includes("capitalCreds") && vm.runInContext("CAPL.failed", u.ctx) === null && u.ipc.includes("caplConnect")); } }
    { // 同一次開框:起過下單程式、登入又停,解鎖或再查一次確認成功 → 再起一次;同一次成功的確認不起第二次
      const fail = { status: "failed", error: "LOGIN_FAILED:pw_locked", ok_at: S0 - 800 }, L0 = (p, w2, o) => Object.assign({ updated_at: S0 + ++seq, busy: null, setup: { status: "ok", at: 1 }, cert: { status: "ok", at: 1 }, probe: p, worker: w2 }, o); let seq = 0;
      const P = (at) => ({ status: "ok", state: "ok", at: S0 + at });
      for (const press of ["caplStep('probe', { afterUnlock: true })", "caplStep('probe')"]) { const w = mk(null), c = w.ctx, sent = [], real = c.window.blave.caplStep;
        c.window.blave.caplStep = (name, o) => { sent.push(name); return real(name, o); }; w.replies.caplStep = { code: "SENT", ms: 10 };
        const put = async (cc) => { c.TR_BAGS.local.st = { running: true, report: { capital_local_connect: cc } }; for (let i = 0; i < 6; i++) { vm.runInContext("caplAdvance(caplFlowView(caplCC(), Object.assign({}, CAPL, { pend: null }), Date.now()), caplCC())", c); await w.clock.advance(1500); } };
        const view = () => vm.runInContext("caplFlowView(caplCC(), CAPL, Date.now())", c), idle = { status: "idle", at: null };
        await put(L0(P(1), idle)); await put(L0(P(1), idle)); const first = sent.join();   // 第一次自動起;回報動了、下單程式還沒動,不再送
        await put(L0(P(1), { status: "ok", at: S0 + 5, ok_at: S0 + 5 })); await put(L0(P(1), Object.assign({ at: S0 + 9 }, fail))); const locked = view(), stop = sent.join();
        vm.runInContext(press, c); await w.clock.advance(1000); await put(L0(P(1), Object.assign({ at: S0 + 9 }, fail), { busy: "capital_local:probe" })); const wait = sent.join();
        await put(L0(P(20), Object.assign({ at: S0 + 9 }, fail))); await put(L0(P(20), Object.assign({ at: S0 + 9 }, fail))); const again = sent.join();
        await put(L0(P(20), { status: "ok", at: S0 + 30, ok_at: S0 + 30 })); const end = view(); await put(L0(P(20), Object.assign({ at: S0 + 40 }, fail))); await put(L0(P(20), Object.assign({ at: S0 + 40 }, fail)));
        ok(`這台電腦:登入又停、確認又成功(${press})→ 再起一次下單程式,只一次;又停了要人按`, first === "start" && locked === "l-pw-locked" && stop === "start" && wait === "start,probe" && again === "start,probe,start" && end === "l-done" && sent.join() === again, [first, locked, wait, again, end, sent]); }
      { const w = mk(UNK), c = w.ctx, sent = [], real = c.window.blave.capitalStep; let code = "PW_RECHECK_NEEDED"; c.window.blave.capitalStep = (name, own) => { sent.push(name); w.replies.capitalStep = { code: name === "finish" ? code : "SENT", ms: 10 }; return real(name, own); };
        const go = async (o) => { w.set(UNK, o); for (let i = 0; i < 6; i++) { vm.runInContext("capAdvance(capView(capCC(), CAP, { win: true, now: Date.now() }), capCC())", c); await w.clock.advance(1500); } };
        await go({ at: S0 - 50 }); const a = sent.join(), v = w.rows().view; vm.runInContext("capStep('probe')", c); await w.clock.advance(1000); vm.runInContext("CAP.sent = null", c); code = "SENT"; await go({ at: S0 - 20 }); vm.runInContext("CAP.sent = null", c); await go({ at: S0 - 20 });
        ok("看雲端:起下單程式被拒、再查一次成功 → 再起一次,只一次", a === "finish" && v === "c-probe-fail" && sent.join() === "finish,probe,finish", [a, v, sent]); }
      { const w = mk(null), c = w.ctx; w.replies.caplStep = { v: null, ms: 10 }; w.replies.capitalStep = { v: null, ms: 10 }; const cc = L0(P(1), { status: "idle", at: null }); c.TR_BAGS.local.st = c.TR_BAGS.cloud.st = { running: true, report: { capital_local_connect: cc, capital_connect: cc } };
        vm.runInContext("CAP.credsUpd = undefined; CAP.finishSent = CAPL.startSent = true; capStep('finish'); caplStep('start')", c); await w.clock.advance(1000); vm.runInContext("CAP.failed = CAPL.failed = null", c); for (let i = 0; i < 6; i++) { vm.runInContext("capAdvance('c-finish', capCC()); caplAdvance('l-start', caplCC())", c); await w.clock.advance(1500); }
        ok("人按〔再試一次〕送的也算那次確認的一次:之後不再自動起", w.ipc.filter((x) => x === "caplStep").length === 1 && w.ipc.filter((x) => x === "capitalStep").length === 1, w.ipc); } }
    { const w = mk(null), sign = (worker, probe) => { w.ctx.LC = { updated_at: S0, setup: { status: "ok", at: 1 }, probe: probe || { status: "failed", state: "timeout", at: S0 - 1 }, worker }; return flat(vm.runInContext("caplFlowRows(caplFlowView(LC, CAPL, Date.now()), LC)", w.ctx)).filter((n) => /^cap-step/.test(n.cls || "")).map((li) => { const all = flat(li); return [all.find((n) => n.cls === "cap-n").text, all.find((n) => n.cls === "cap-mk").kids[0].tag]; }).find((x) => x[0] === "cap.s.sign")[1]; };
      const on = { status: "failed", error: "LOGIN_FAILED:unknown", at: S0 - 9, ok_at: S0 - 900 }, first = { status: "failed", error: "LOGIN_FAILED:unknown", at: S0 - 9 };
      ok("這台電腦:登入停了、失敗在讀取帳戶 → 簽署打勾;第一次開通照舊是還沒做;沒簽署聲明書的不打勾", sign(on) === "svg" && sign(first) === "span" && sign({ status: "idle", at: null }) === "span" && sign(on, { status: "failed", state: "no_accounts", at: S0 - 1 }) === "span"); }
  }

  /* ── 清單的態:pend 只在出環後才讓那一列進行中(純邏輯) ── */
  { const w = world(), c = w.ctx;
    const cc = { updated_at: T0 / 1000, setup: { status: "ok" }, probe: { status: "failed", state: "pw_wrong", at: T0 / 1000 - 5 }, worker: {} };
    const ui = (pend) => Object.assign({}, vm.runInContext("CAPL", c), { flow: true, pend });
    ok("群益本機:pend = null → 照原本那一態(密碼錯);pend probe → 確認帳密那一列進行中", c.caplFlowView(cc, ui(null), T0) === "l-pw-err" && c.caplFlowView(cc, ui({ step: "probe" }), T0) === "l-probe");
    const pc = { env: "test", updated_at: T0 / 1000, setup: { status: "ok" }, cert: { status: "ok" }, probe: { status: "ok", state: "ok", env: "test", at: T0 / 1000 - 9 }, test_order: {}, worker: {} };
    const pu = (pend) => Object.assign({}, vm.runInContext("PRES", c), { phase: "flow", pend });
    ok("統一:pend = null → 下測試單那一態;pend test_order → 測試單那一列進行中", c.presView(pc, pu(null), { win: true, now: T0 }) === "d-t-order" && c.presView(pc, pu({ step: "test_order" }), { win: true, now: T0 }) === "d-t-order-run");
    const capcc = { updated_at: T0 / 1000, setup: { status: "ok" }, cert: { status: "ok" }, probe: { status: "failed", state: "no_accounts", at: T0 / 1000 - 5 }, worker: {} };
    const cu = (pend) => Object.assign({}, vm.runInContext("CAP", c), { phase: "flow", pend });
    ok("群益雲端:pend = null → 簽署那一態;pend probe → 進行中", c.capView(capcc, cu(null), { win: true, now: T0 }) === "c-sign" && c.capView(capcc, cu({ step: "probe" }), { win: true, now: T0 }) === "c-probe");
  }

  /* ── 原文接線:畫面看 waitShown、不看 busy;同組控件 200ms 才鎖;焦點後備 ── */
  { const capl = read("capital_local.js"), cap = read("capital.js"), pres = read("president.js"), sp = read("sinopac.js");
    const domOf = (src) => src.slice(src.indexOf("// ── DOM"));
    ok("群益本機、統一的 DOM 段不再拿 busy 畫鈕態(只在旗標與 begin／settle 用)", !/CAPL\.busy/.test(domOf(capl).replace(/function caplOldConfirm[\s\S]*?\n\}\n/, "")) && !/PRES\.busy/.test(domOf(pres).replace(/const choose = [^\n]*/, "")));
    ok("群益雲端、永豐:清單用 capShown／spShown;表單與驗證碼(這批不動)照舊看 busy", /off = capShown\(\) \|\| capDown\(\)/.test(cap) && /const formBusy = view === "c-form" \|\| !!CAP\.kc \? CAP\.busy : capShown\(\);/.test(cap)
      && /const spOff = \(sc\) => spShown\(\)/.test(sp) && /const formBusy = view === "f" \|\| !!SP\.kc \? SP\.busy : spShown\(\);/.test(sp));
    ok("四家的 forget 都丟掉自己的在途記號", /CAPL = caplBlank\(\); waitDrop\("capl"\);/.test(capl) && /CAP = capBlank\(\); waitDrop\("cap"\);/.test(cap) && /PRES = presBlank\(\); waitDrop\("pres"\);/.test(pres) && /SP = spBlank\(\); waitDrop\("sp"\);/.test(sp));
    ok("pend 算進 sig(簽章):清單的態由 pend 改,出環那一次一定重畫;主鈕的環另算 shown 與哪一顆", /caplShown\(\), CAPL\.pendBtn,/.test(capl) && /presShown\(\), PRES\.pendBtn,/.test(pres));
    ok("進行中那一列 li tabindex=-1(按了列上的鈕、鈕不在了焦點落在列上);四家重畫後都走 capRefocus(統一、群益本機、永豐補上後備)",
      /if \(st === "run"\) \{ li\.tabIndex = -1; li\.dataset\.run = ""; \}/.test(cap) && [capl, cap, pres, sp].every((s) => /const hadId = capFocusKey\(box\);/.test(s)) && [capl, cap, pres, sp].every((s) => /capRefocus\(box, hadId\);/.test(s)));
    ok("同組:分段鈕在主鈕出環時鎖住(群益本機、統一)", /b\.disabled = caplShown\(\); seg\.appendChild\(b\);/.test(capl) && /b\.disabled = presShown\(\); seg\.appendChild\(b\);/.test(pres));
    ok("CL3 開始開通出環時字換「連接中…」;P5 照舊「連接中…」、補環", /capGoLabel\(go, t\(ring && s\.go === "cap\.go" \? "cx\.connecting" : CAPL\.rekey && s\.go === "cap\.go" \? "tw\.changePw" : s\.go\), ring\)/.test(capl) && /busyRing \? t\("cx\.connecting"\)/.test(pres) && /capGoLabel\(go, label, busyRing\)/.test(pres));
    ok("不要動的:群益雲端開始開通、驗證碼確認;永豐連接帳戶／換金鑰照舊看 busy", /capGoLabel\(go, t\("cx\.kc\.ok"\), CAP\.busy\)/.test(cap) && /if \(label\) capGoLabel\(go, label, view === "c-form" && CAP\.busy\);/.test(cap) && /view === "f" \? \(SP\.busy \? t\("cx\.connecting"\)/.test(sp));
  }

  /* ── 設計稽核 D-1／D-2／D-3 ── */
  { const css = read("app.css"), capl = read("capital_local.js"), pres = read("president.js"), tc = read("touchance.js"), trade = read("trade.js"), ud = read("userdata.js");
    const G = ":is(.cn-lang, .set-seg, .lib-seg, .mp-rail, .rob-seg, .pres-seg, .envsw, .mg-size-seg, .ov-modes, .ov-ranges) > button";
    ok("D-1 共用分段選擇器:停用(含 hover)= --ink-disabled、not-allowed;選中又停用 = 底透明、1px --ink-disabled 框、字 --ink-disabled、600;不用 opacity",
      css.includes(G + ":disabled,\n" + G + ":disabled:hover { color: var(--ink-disabled); cursor: not-allowed; }")
      && css.includes(G + ':disabled:is([aria-pressed="true"], [aria-checked="true"]) {\n  background: transparent; border-color: var(--ink-disabled); color: var(--ink-disabled); font-weight: 600;\n}')
      && !/:disabled[^{]*\{[^}]*opacity/.test(css.slice(css.indexOf(G + ":disabled"), css.indexOf(G + ":disabled") + 600)));
    // 設計截圖稽核 desktop-023-shots-review #1、#2:返回鍵 ← 鎖著時也是停用色(含 hover);.btn-fill.is-busy 的框色同 .btn-fill:disabled
    { const udc = read("userdata.css"), trc = read("trade.css");
      ok("D-2 返回鍵 ←(.ud-modal .ud-back)真 disabled 時停用色:--ink-disabled、底透明、not-allowed,hover 也一樣",
        udc.includes(".ud-modal .ud-back:disabled, .ud-modal .ud-back:disabled:hover { color: var(--ink-disabled); background: transparent; cursor: not-allowed; }")
        && udc.indexOf(".ud-modal .ud-back:disabled") > udc.indexOf(".ud-modal .ud-back:hover"));
      ok("鈕內等待的實心鈕(.btn-fill.is-busy)框色 --color-greyMedium,同 .btn-fill:disabled", /\.btn-fill\.is-busy \{[^}]*border-color: var\(--color-greyMedium\);/.test(trc)); }
    // D-2:capFootLock 真的鎖／解;cxDismiss 鎖著不關
    const w = world(), c = w.ctx;
    c.capFootLock(true);
    const locked = !!c.$("cx-scrim").dataset.lock && c.$("cx-cancel").disabled === true && c.$("cx-close").disabled === true;
    c.capFootLock(false);
    ok("D-2 capFootLock:鎖 = 框腳另一顆與 ✕ 真 disabled、框記 lock;解 = 全放", locked && !c.$("cx-scrim").dataset.lock && !c.$("cx-cancel").disabled && !c.$("cx-close").disabled);
    ok("D-2 鎖著時 Esc、點框外、取消、✕ 都不關(都走 cxDismiss);程式關框與換交易所會解", /function cxDismiss\(\) \{\n  if \(\$\("cx-scrim"\)\.dataset\.lock\) return;/.test(trade)
      && /if \(typeof capFootLock === "function"\) capFootLock\(false\);/.test(trade) && /function caplFootRestore\(\) \{\n  capFootLock\(false\);/.test(capl) && /function presFootRestore\(\) \{[^\n]*capFootLock\(false\); \}/.test(pres));
    ok("D-2 有總時限的鎖(CL3、P5、T3),沒有總時限的不鎖(CL1／P1 下載、CL2 匯入)", /capFootLock\(ring && s\.go === "cap\.go"\);/.test(capl) && /capFootLock\(busyRing && view === "d-form"\);/.test(pres)
      && /if \(tcShown\("start"\)\) \{ cancel\.disabled = true; box\.querySelectorAll\("\.modal-head button"\)\.forEach\(\(b\) => \{ b\.disabled = true; \}\); \}/.test(tc)
      && /if \(UD\.m && UD\.m\.kind === "tc" && typeof tcLocked === "function" && tcLocked\(\)\) return;/.test(ud) && /if \(TC\.act === "start"\) return; tcPoll\(false\); m\.step = "rt";/.test(tc));
    ok("D-3 詳情頁:解除連接在轉 → 〔重新檢查〕真 disabled;這台按的檢查在轉 → 〔解除連接〕真 disabled(回報 busy 不鎖)",
      /if \(tcShown\("stop"\)\) re\.disabled = true;/.test(tc) && /if \(tcShown\("check"\)\) off\.disabled = true;/.test(tc));
  }

  /* ── 〔更新雲端主機〕 ── */
  { const fnOf = (name) => { const i = app.indexOf("function " + name + "("); let d = 0; for (let k = app.indexOf("{", app.indexOf(")", i)); k < app.length; k++) { if (app[k] === "{") d++; else if (app[k] === "}" && --d === 0) return app.slice(i, k + 1); } return ""; };
    const upc = app.slice(app.indexOf("const UPC = "), app.indexOf("/* o.ring = 要出環的那顆"));
    const caseRun = async (o) => {
      const clock = mkClock(), log = { ring: [], say: [], box: 0, send: 0, before: 0 };
      const btn = { dataset: { fk: o.fk || undefined }, isConnected: true, cls: new Set(), id: "", classList: { contains: (c) => btn.cls.has(c) } };
      const ctx = { Map, Promise, console, setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, Date: { now: () => clock.now },
        UP_CLOUD_BUSY: false, TR_BAGS: { cloud: { st: { alive: true } } }, upDirect: () => true, upCloudTurn: () => null, busyTell: () => log.say.push("busy"), busySlot: () => ({}), upCloudAnchor: () => null,
        upCloudSay: (txt) => { if (txt) log.say.push(txt); }, trackFeature: () => {}, upPaint: () => {}, t: (k) => k,
        upCloudRefresh: () => { log.refresh = (log.refresh || 0) + 1; return new Promise((res, rej) => clock.setTimeout(() => (o.throws ? rej(new Error("paint threw")) : res(!o.fail)), o.ms)); }, upNow: () => ({ cloud: { link: o.latest ? null : { disabled: false, ask: o.ask } } }),
        upCloudSend: async () => { log.send++; }, trOwned: (o) => o, confirmBox: () => { log.box++; }, upExec: () => "running", upRich: () => {}, upCloudWhere: () => "", $: () => null,
        btnBusy: (b, on) => { log.ring.push([clock.now - T0, on]); if (on) b.cls.add("is-busy"); else b.cls.delete("is-busy"); },
        document: { querySelector: () => (o.gone ? null : btn), createElement: () => ({}) } };
      vm.createContext(ctx);
      vm.runInContext(WAIT + "\n" + upc.replace(/^const /m, "var ") + "\nasync " + fnOf("upCloudUpdate"), ctx);
      const opts = o.ps ? { ring: btn, before: () => log.before++ } : undefined;
      ctx.upCloudUpdate(o.ps ? null : btn, opts); await clock.advance(50); ctx.upCloudUpdate(o.ps ? null : btn, opts);
      await clock.advance(o.ms + 800);
      if (o.again) { log.busyAfter = ctx.waitBusy("upc") || ctx.UP_CLOUD_BUSY; o.throws = false; ctx.upCloudUpdate(btn, opts); await clock.advance(o.ms + 800); }
      return log;
    };
    for (const [tier, ms] of [["0.1 秒", 100], ["0.25 秒", 250], ["3 秒", 3000]]) {
      const a = await caseRun({ ms, ask: true, fk: "cx-upd" });
      ok(`2.6 ${tier} 要先問:連按只刷新一次;${ms >= 200 ? "200ms 出環、" + Math.max(ms, 500) + "ms 收環開確認框" : "沒出環、直接開確認框"}`,
        a.box === 1 && (ms >= 200 ? a.ring.length === 2 && a.ring[0][0] === 200 && a.ring[1][0] === Math.max(ms, 500) && !a.ring[1][1] : a.ring.length === 0), a);
    }
    const f = await caseRun({ ms: 3000, fail: true, fk: "mg-upd" });
    ok("2.6 刷新沒回:收環、按的那顆下講「這一步沒有開始」", f.ring.length === 2 && !f.ring[1][1] && f.say.join() === "pres.err.generic" && f.box === 0, f);
    const l = await caseRun({ ms: 3000, latest: true, fk: "mg-why-fix" });
    ok("2.6 已是最新:收環、不出字", l.ring.length === 2 && !l.ring[1][1] && l.say.length === 0 && l.box === 0 && l.send === 0, l);
    const d = await caseRun({ ms: 3000, ask: false, fk: "cx-upd" });
    ok("2.6 不必問直接送:更新接手才收環", d.send === 1 && d.ring.length === 2 && !d.ring[1][1], d);
    const th = await caseRun({ ms: 3000, ask: true, fk: "cx-upd", throws: true, again: true });
    ok("2.6 刷新那一輪丟例外(trPoll 的畫面函式):\"upc\" 清掉、環收掉、講「這一步沒有開始」,之後再按照常刷新(稽核 M1)",
      th.busyAfter === false && th.say[0] === "pres.err.generic" && th.refresh === 2 && th.box === 1 && th.ring.filter((x) => x[1] === false).length === 2, th);
    const p = await caseRun({ ms: 3000, ask: true, ps: true });
    ok("2.6 策略清單框那顆:直接套節點出環;刷新回來才關框(before)再開確認框", p.before === 1 && p.box === 1 && p.ring.length === 2 && p.ring[0][0] === 200, p);
    ok("2.6 三顆會重畫的鈕建鈕時照記號畫環(連接框、警示條、修復鈕);設定頁那顆照舊由 upPaint 畫", /if \(upcRingOn\("cx-upd"\)\) btnBusy\(b, true\);/.test(read("trade.js"))
      && /if \(cloud && upcRingOn\("mg-upd"\)\) btnBusy\(b, true\);/.test(read("portfolio.js")) && /if \(fix\.go === "update" && upcRingOn\(fk\)\) btnBusy\(b, true\);/.test(read("portfolio.js"))
      && /ring = r0 && r0\.id === "set-upc-btn" \? null : r0/.test(app));
    ok("2.6 回合在跑(刷新前就擋下):不出環;策略清單框先關再出句", /if \(cloudSid\) \{ if \(before\) before\(\); busyTell\(/.test(fnOf("upCloudUpdate")) && fnOf("upCloudUpdate").indexOf("if (cloudSid)") < fnOf("upCloudUpdate").indexOf("waitBegin("));
  }

  /* ── 期貨商換金鑰／換帳號:交出去了 → 總覽留著的上一份丟掉(trade.js trOvDrop),只丟這一邊的;被擋下 → 不丟 ── */
  { const id = "'A123456789'", sp = `SP.apiKey = 'AK'; SP.secret = 'SK'; SP.id = ${id}; SP.info = { picked: true };`;
    const LOGINS = [
      ["永豐(這台電腦)", "sinopacBind", "local", sp, "spcGo()", "spForget()", "SENT"],
      ["永豐(雲端)", "sinopacCloudUpload", "cloud", sp, "spcGo()", "spForget()", "SENT"],
      ["統一", "presidentCert", "local", "PRES.phase = 'flow'; PRES.caPw = 'ca';", "presUseCert()", "presForget()", "SENT"],
      ["群益(這台電腦)", "caplConnect", "local", `CAPL.id = ${id}; CAPL.pw = 'pw';`, "caplGo()", "caplForget()", "SENT"],
      ["群益(雲端)", "capitalCreds", "cloud", `CAP.id = ${id}; CAP.pw = 'pw';`, "capSaveCreds(null)", "capForget()", null],
      ["富邦", "fubonBind", "local", `FB.apiKey = 'AK'; FB.id = ${id}; FB.info = { picked: true };`, "fbGo()", "fbForget()", "SENT"],
    ];
    const login = async ([, ipc, env, setup, press], code, during) => {
      const w = world(), drops = []; w.ctx.CXF.env = env; w.ctx.$("cx-scrim").hidden = false;
      w.ctx.trOvDrop = (b) => drops.push(Object.keys(w.ctx.TR_BAGS).find((k) => w.ctx.TR_BAGS[k] === b) || "?");
      w.replies[ipc] = { code, ms: 1000 }; vm.runInContext(setup + press, w.ctx);
      await w.clock.advance(300); const early = drops.length;
      if (during) { w.ctx.CXF.env = env === "cloud" ? "local" : "cloud"; vm.runInContext(during, w.ctx); }
      await w.clock.advance(2000);
      return { sent: w.ipc.filter((n) => n === ipc).length, early, drops: drops.join() };
    };
    for (const L of LOGINS) {
      const good = [await login(L, "OK")].concat(L[6] ? [await login(L, L[6])] : []), shut = await login(L, "OK", L[5]), bad = await login(L, "REJECTED");
      ok(`${L[0]}:登入交出去了 → 丟一次,而且只丟${L[2] === "cloud" ? "雲端" : "這台電腦"}那一份;回來之前不丟`, good.every((g) => g.sent === 1 && g.early === 0 && g.drops === L[2]), good);
      ok(`${L[0]}:等的時候關了框、改開另一邊的 → 照樣丟對的那一份`, shut.sent === 1 && shut.drops === L[2], shut);
      ok(`${L[0]}:被擋下 → 不丟`, bad.sent === 1 && bad.drops === "", bad);
    }
    for (const [who, v, X, ipc, form, go, prim] of [["富邦", "fubon", "FB", "fubonBind", `FB.phase = "form"; FB.apiKey = 'AK'; FB.id = ${id}; FB.info = { picked: true };`, "fbGo()", "fbPrimary()"],
      ["永豐", "sinopac", "SP", "sinopacBind", `SP.phase = "form"; ${sp}`, "spcGo()", "spPrimary()"]]) { // 〔新增帳戶〕走期貨商:存好那一刻就算加了一個(框關了也算),同一個框換金鑰不再算;完成頁按下去跳策略組合,其他帳戶的總覽不丟
      const add = (o) => { const w = world(), c = w.ctx, log = []; c.CXF.env = "local"; c.CXF.venue = v; c.CXF.acct = o.acct === undefined ? { kind: "add" } : o.acct; c.$("cx-scrim").hidden = false;
        Object.assign(c, { trackEvent: (n, p) => log.push([n, p]), cxAcctKind: (e, v) => e + ":" + v, trOvDrop: () => log.push(["drop"]), cxModalClose: (x) => log.push(["close", x]), cxAcctGo: (b, id) => log.push(["go", b === c.TR_BAGS.local, id]), trOpen: () => log.push(["open"]), TR: {},
          trAcctRefuse: (x) => (/ONE_PER_MACHINE/.test(x) ? { code: x } : null), trAcctRefuseText: (r, k) => "SAY:" + r.error + ":" + k, trAcctRefuseTrack: (r) => log.push(["refused", r.error]) });
        const args = []; c.window.blave = { platform: "darwin", [v + "Info"]: async () => null, [v + "Close"]: async () => {}, [ipc]: (a) => { args.push(a); return new Promise((res) => w.clock.setTimeout(() => res(o.reply), 1000)); } };
        const press = async (during) => { vm.runInContext(form + go, c); await w.clock.advance(300); if (during) vm.runInContext(during, c); await w.clock.advance(1200); };
        return { c, log, args, press, S: () => vm.runInContext(X, c), primary: () => vm.runInContext(X + ".view = 'done'; " + prim, c) }; };
      const OK2 = { code: "OK", account: v + "__a2" }, added = JSON.stringify(["macct_added", { kind: "local:" + v }]), has = (l, n) => l.filter((x) => x[0] === n).length;
      const a = add({ reply: OK2 }); await a.press(); const first = JSON.stringify(a.log); await a.press();
      ok(who + "(新增帳戶):送出帶 add;存好記一次 macct_added,同一個框換金鑰不再記;不丟別的帳戶的總覽", a.args.every((x) => x.add === true) && first === "[" + added + "]" && has(a.log, "macct_added") === 1 && has(a.log, "drop") === 0, a.log);
      a.log.length = 0; a.primary();
      ok(who + "(新增帳戶):完成頁按下去 → 關框、跳到它的策略組合,不是回自動下單頁", JSON.stringify(a.log) === JSON.stringify([["close", true], ["go", true, v + "__a2"]]), a.log);
      const shut = add({ reply: OK2 }); await shut.press(X === "FB" ? "fbForget()" : "spForget()"); ok(who + "(新增帳戶):等的時候關了框 → 照樣算加了一個", JSON.stringify(shut.log) === "[" + added + "]", shut.log);
      const no = add({ reply: { code: "ONE_PER_MACHINE" } }); await no.press(); const m = no.S().msg;
      ok(who + "(新增帳戶):被拒收 → 帳戶那組句子、點名那一家、記一次;不算加了", m.text === "SAY:ONE_PER_MACHINE: " + v + ":add" && m.code === "ONE_PER_MACHINE" && JSON.stringify(no.log) === JSON.stringify([["refused", "ONE_PER_MACHINE: " + v]]), [m, no.log]);
      const bad = add({ reply: { code: "PFX_PASSWORD" } }); await bad.press(); ok(who + "(新增帳戶):憑證密碼不對照舊寫在欄位下,不算帳戶類拒收", bad.S().msg.text === undefined && bad.log.length === 0, [bad.S().msg, bad.log]);
      for (const acct of [null, { kind: "rekey", a: { id: "okx__a2" } }]) { const o = add({ reply: OK2, acct }); await o.press(); const l = has(o.log, "drop"); o.log.length = 0; o.primary();
        ok(`${who}(${acct ? "帳戶模式是換金鑰" : "一般連接"}):不帶 add、不記、照舊丟總覽與回自動下單頁`, o.args[0].add === false && l === 1 && has(o.log, "go") === 0 && has(o.log, "open") === 1, o.log); }
    }
    { // 等的時候關了框、又開一個:前一個沒存成的結果不寫進後來那個
      const w = world(); w.ctx.CXF.env = "cloud"; w.replies.capitalCreds = { code: "NO_ANSWER", ms: 60000 };
      vm.runInContext(`CAP.id = ${id}; CAP.pw = 'pw'; capSaveCreds(null)`, w.ctx); await w.clock.advance(300);
      vm.runInContext("capForget(); CAP.busy = true;", w.ctx); await w.clock.advance(60000);
      ok("群益(雲端):等的時候關框再開,前一個的結果不寫進後來那個", vm.runInContext("CAP.msg === null && CAP.busy === true", w.ctx), vm.runInContext("CAP.msg", w.ctx)); }
    const land = (status) => { const w = world(), drops = []; w.ctx.CXF.env = "cloud"; w.ctx.trOvDrop = (b) => drops.push(b === w.ctx.TR_BAGS.cloud ? "cloud" : "?");
      vm.runInContext(`SP.awaitCert = { at: 100 }; SP.busy = true; spAdvance("r-setup", { cert: { status: "${status}", at: 101 } })`, w.ctx); return drops.join(); };
    ok("永豐(雲端):主機回報憑證收好了 → 再丟一次;打不開 → 不丟", land("ok") === "cloud" && land("failed") === "", [land("ok"), land("failed")]);
  }

  finished = true;
  console.log(red ? `\n${red} FAIL` : "\nall pass");
  process.exit(red ? 1 : 0);
})();
let finished = false;
process.on("exit", (code) => { if (!finished && code === 0) { console.log("FAIL  沒跑完(有一支 await 卡住)"); process.exitCode = 1; } });
