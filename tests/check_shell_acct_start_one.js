// 一次只啟動一個帳戶(spec multi-acct-scope-next §2、§3;caps.start_one):整支 trade.js 真的跑起來(_macct_world),看得到的鈕、送出去的指令都走原文。
//   整台停著時也只啟動看著的那一個、其他帳戶留著停;主機沒帶這個能力欄位時照舊用整台那顆。
// 跑法:node tests/check_shell_acct_start_one.js
const { world, T0, wholeFails, wholeFailOpt, playWholeFail } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, A2 = "okx__a2", CAP = { caps: { accounts: 1, start_one: 1 } };
const off = () => ({ running: false, wanted: false }), idle = () => ({ daemon: { reconcilers: { binance: off(), okx__a2: off(), okx__a3: off() }, restart_account: true } });
const box = { reconciler: { alive: false, heartbeat_at: 1, stopped: { reason: "machine_restart", gated: true } } };
// 三種確定停著:整台暫停、Blave 重開過(這台電腦)／主機重開停單(雲端)、下單程式全沒在跑(雲端)
const DOWN = { local: { halt: { halt: { halted: true, source: "web", at: 1 } }, restart: idle() }, cloud: { halt: { halt: { halted: true, source: "web", at: 1 }, daemon: null }, restart: Object.assign({ daemon: null }, box), dead: { daemon: null, reconciler: { alive: false, heartbeat_at: 1 }, dead: true } } };
function page(env, rep, o) {
  rep = Object.assign({}, rep); const dead = rep.dead; delete rep.dead;
  const w = world(Object.assign({ env, report: rep }, o || {})); if (dead) w.report.trade_accounts.forEach((a) => { a.alive = false; });
  w.run(`trPresWip = trCapWip = trSpWip = () => null; presFirstGate = undefined; { const cb = confirmBox; confirmBox = (b) => { cb(b); delCtx = { box: b }; }; } $("cx-scrim").hidden = $("ps-scrim").hidden = true;`);
  const go = () => { w.run("trPaintHead()"); return w.ids["tr-go"] || null; };
  const face = () => { const b = go(); return b && !b.hidden ? [b.dataset.scope || null, b.textContent, b.className, !!b.disabled] : null; };
  return { w, S: w.S, go, face, rows: () => w.run("trAcctTblRows(trReport())").map((x) => [x.w, x.act]) };
}
(async () => {
  for (const env of ["local", "cloud"]) for (const how of Object.keys(DOWN[env])) {
    const tag = env + " " + how + ":", p = page(env, Object.assign({}, DOWN[env][how], CAP)), old = page(env, DOWN[env][how]);
    const rows = p.rows(), all = p.face(), click = p.w.run("trGoClick")(null), boxes0 = p.w.boxes.length;
    ok(tag + "看著全部帳戶,每一列都有〔啟動下單〕,右上角沒有整台的〔啟動下單〕、硬按也開不了整台的框", rows.every((r) => r[1] === "start") && (all === null || (how === "dead" && all[1] === "tr.stop")) && boxes0 === (how === "dead" ? 1 : 0) && click !== "start", [rows, all, click, boxes0]);
    p.S.scope = A2; const one = p.face(); p.w.boxes.length = 0; p.go().click(); await p.w.tick(); const b = p.w.boxes[0];
    ok(tag + "看著一個帳戶,主鈕是它自己的〔啟動下單〕,開的是它的框", J(one) === J([A2, "tr.start", "btn-fill has-ic", false]) && !!b && /^macct\.startTitle/.test(b.title) && /okx__a2/.test(b.title), [one, b && b.title]);
    p.w.start(A2); await p.w.tick(); const sent = p.w.sent.map((x) => [x[0], x[1]]);
    ok(tag + "送出去只有一則,帶 alone;不另外叫起下單程式", J(sent) === J([["resume", { accounts: [A2], alone: true }]]), sent);
    const oRows = old.rows(), oAll = old.face();
    ok(tag + "主機沒帶能力欄位:照舊,列尾沒有鈕、右上角是整台的", oRows.every((r) => r[1] === "none") && !!oAll && oAll[0] === null, [oRows, oAll]);
    const q = page(env, Object.assign({}, DOWN[env][how], CAP), { po: true }); q.S.poAcct = A2; q.S.view = "po";
    const go = q.w.run("trCfgGoKey")(false), auto = q.w.run("trSaveStarts")(A2, { a: 9 }); q.w.raw(A2).account = { ok: false, error: "x" }; q.w.report.account.venues[A2] = { ok: false, error: "x" }; const bad = q.w.run("trCfgGoKey")(false);
    ok(tag + "存完金額帶去啟動看的那個帳戶,不自己開框;它連接失敗時不帶", go === (how === "dead" ? null : "po.goHalt") && auto === null && bad === null, [go, auto, bad]);
  }
  for (const env of ["local", "cloud"]) {
    const H = { halted: true, source: "web", user: true, at: 1 }, mk = (x) => page(env, Object.assign({}, CAP, env === "cloud" ? { daemon: null } : {}), x);
    const p = mk({ a2: { halt: H } }); const rows = p.rows(), all = p.face(); p.go().click(); const b = p.w.boxes[0];
    ok(env + ":有帳戶在跑、有的停著:列上各自的鈕,右上角是整台的〔暫停下單〕,按了開暫停框", J(rows.map((r) => r[1])) === J(["pause", "start", "pause"]) && J(all) === J([null, "tr.stop", "btn-out has-ic", false]) && !!b && !/startTitle|startAll/.test(b.title), [rows, all, b && b.title]);
    p.w.start(A2); await p.w.tick(); ok(env + ":別的帳戶在跑時啟動這一個:不帶 alone", J(p.w.sent[0].slice(0, 2)) === J(["resume", { accounts: [A2] }]), p.w.sent);
    const n = mk({ a2: { halt: H }, a3: { halt: H } }); n.w.raw("binance").halt = H; ok(env + ":每個帳戶都自己停著:右上角沒有鈕", n.face() === null, n.face());
    const s = mk(); s.S.scope = A2; const run = s.face(); ok(env + ":看著在跑的帳戶:它自己的〔暫停下單〕,描邊", J(run) === J([A2, "tr.stop", "btn-out has-ic", false]) || J(run) === J([A2, "tr.stopKeep", "btn-out has-ic", false]), run);
    const d = mk({ a2: { halt: H } }); d.w.report.command_listener = { alive: false }; const t = d.w.run("trAcctTblRows(trReport())").map((x) => [x.act, x.off]);
    ok(env + ":指令通道斷線:鈕照出、停用;雲端的〔暫停下單〕照樣能按", J(t) === J([["pause", env === "local"], ["start", true], ["pause", env === "local"]]), t);
  }
  for (const env of ["local", "cloud"]) { const p = page(env, Object.assign({}, DOWN[env].halt, CAP), { hold: ["resume"] }), f0 = p.face(); p.w.start(A2); await p.w.tick(); const f = p.face(), other = p.w.run("trAcctTblRows(trReport())").find((x) => x.id === "okx__a3");
    ok(env + ":一個帳戶啟動在途:右上角有整台的〔暫停下單〕,別的帳戶的〔啟動下單〕不鎖", f0 === null && J(f) === J([null, "tr.stop", "btn-out has-ic", false]) && other.act === "start" && !other.busy && !other.off, [f0, f, other]); }
  for (const env of ["local", "cloud"]) { const p = page(env, Object.assign({}, DOWN[env].halt, CAP)); p.w.report.reported_at = p.w.now() / 1000 - 86400; const f = p.face(), c = p.w.run("trGoClick")(null); await p.w.tick();
    ok(env + ":回報停了、不在帳戶層:右上角沒有整台的〔啟動下單〕,硬按也不開整台的框", (f === null || f[1] !== "tr.start") && c !== "start" && !p.w.boxes.some((b) => /startAll/.test(b.title)), [f, c, p.w.boxes.map((b) => b.title)]); }
  { const p = page("local", Object.assign({}, DOWN.local.restart, CAP), { a2: { last_reconcile: { ledger: { BTCUSDT: { side: "long", size: 9 } } } } }), hp = () => { p.S.scope = A2; return p.w.run("(() => { const sc = trScopeHeadAcct(); return trLensRun(sc, () => trStateJoin(trHeadParts(trExecState(TR.st), null))); })()"); };
    const run1 = hp(); const bad = { ok: false, error: { type: "ReadTimeout", stage: "get_equity", message: "x" }, ever_ok: true }; p.w.raw(A2).account = bad; p.w.raw(A2).outage = { since: p.w.now() / 1000 - 10800, last: p.w.now() / 1000, venue: "okx", kind: "transient", minutes: 180, long: true }; p.w.report.account.venues[A2] = bad; const lost = hp(); p.w.raw(A2).last_reconcile = null; const flat = hp();
    ok("看著一個停著的帳戶:還有部位、又讀不到帳時,頁首照列上寫停損也不執行;沒有部位只寫已暫停", /restartStoppedLocal/.test(run1) && lost === "tr.head.pausedAll" && flat === "tr.halted", [run1, lost, flat]); }
  { const w = world({ env: "local" }), part = w.run("trHeldPartial")({ ok: true, result: "resumed accounts=okx__a2; reconciler restarted; held: okx__a2 START_FAILED" });
    ok("只啟動一個而程式沒起來:認得出是哪個帳戶", J(part) === J([{ id: A2, code: "START_FAILED" }]), part);
    w.report.caps = { start_one: 1 }; const say = (e) => w.run("trAcctRefuseText")({ ok: false, error: e }, "start", A2);
    ok("沒有啟動成:平倉還在跑、剛剛又被停、其他帳戶的暫停寫不進去、設定讀不到,各用現成的句子", J(["CLOSING: x", "MACHINE_HALTED: x", "RESTART_STOPPED: x", "PAUSE_NOT_WRITTEN: x", "RuntimeError: ENV_UNREADABLE: x", "RuntimeError: ACCOUNTS_UNREADABLE: could not read manager/accounts.json"].map((e) => say(e).replace(/\{.*/, ""))) === J(["tr.ub.busy", "macct.changed", "macct.changed", "tr.startRefused", "tr.startRefused", "tr.startRefused"]), ["CLOSING: x", "MACHINE_HALTED: x", "PAUSE_NOT_WRITTEN: x"].map(say));
    const R = (e, env) => { w.S.env = env || "local"; try { return say(e).replace(/\{.*/, ""); } finally { w.S.env = "local"; } }, NEW = ["ACCOUNT_SETUP: sinopac has not finished connecting", "NO_RECONCILER: x", "ACCOUNTS_NOT_RUN: x", "START_ONE_UNSUPPORTED"], said = ["local", "cloud"].map((env) => NEW.map((e) => R(e, env)));
    ok("沒有啟動成:還在開通、起不來、主機不支援,各用現成的句子", J(said) === J([0, 1].map(() => ["cap.pending", "tr.startRefused", "tr.startRefused", "macct.changed"])), said); }
  { const w = world({ env: "local" }), bad = []; for (const env of ["local", "cloud"]) for (const c of ["CLOSING", "PAUSE_NOT_WRITTEN", "MACHINE_HALTED", "ACCOUNT_SETUP", "WALLET_DEAD", "NO_RECONCILER", "NO_ACCOUNT", "NOT_MULTI_ACCOUNT", "ACCOUNTS_NOT_RUN", "ENV_UNREADABLE", "ACCOUNTS_UNREADABLE", "NEEDS_ROUTING", "CONTRACT_NEEDS_UPDATE", "SOMETHING_NEW"]) for (const pre of ["", "RuntimeError: "]) { w.S.env = env; const x = w.run("trAcctRefuseText")({ ok: false, error: pre + c + ": a reason", kind: "rejected" }, "start", A2); if (!x || x.indexOf(c) >= 0 || (/^(CONTRACT|SOMETHING)/.test(c) && x !== (env === "cloud" ? "tr.cloud.cmdRejected" : "tr.cmdRejected") + '{"err":"a reason"}')) bad.push([env, pre + c, x]); }
    ok("啟動被拒:每一種代碼都有句子,畫面上不出代碼", !bad.length, bad);
    w.S.env = "local"; const held = (x) => w.run("trHeldAccts")({ ok: true, result: x }), part = w.run("trHeldPartial"); ok("主機的回條:等確認帳戶、程式沒起來、等新訊號都認得", J(held("held: okx__a2 await book_account_confirm")) === J([A2]) && ["", "resumed accounts=okx__a2; ", "resumed_wait accounts=okx__a2; "].every((h) => J(part({ ok: true, result: h + "reconciler restarted; held: okx__a2 START_FAILED" })) === J([{ id: A2, code: "START_FAILED" }])) && part({ ok: true, result: "resumed_wait accounts=okx__a2; reconciler restarted" }) === null); }
  { const w = world({ env: "local" }), HL = "hyperliquid__a2", say = (check) => { w.report.reported_at = w.now() / 1000; w.report.account.venues[HL] = { ok: true, api_wallet: check ? { agent_check: check, checked_at: w.now() / 1000 - 60 } : null }; return w.run("trAcctRefuseText")({ ok: false, error: "WALLET_DEAD: the API wallet of " + HL + " cannot sign — renew it first" }, "start", HL); };
    const got = ["gone", "main_key", "foreign", "plain", null].map((c) => say(c).replace(/\{.*/, "")); ok("沒有啟動成:API 錢包不能用,照那個帳戶的狀況講,不知道是哪一種的講已失效", J(got) === J(["tr.hl.haltGone", "tr.hl.haltMainKey", "tr.hl.haltForeign", "tr.hl.haltPlain", "tr.hl.haltGone"]), got); }
  { let n = 0; const p = page("cloud", Object.assign({}, DOWN.cloud.halt, CAP), { reply: () => ({ ok: false, error: "START_ONE_UNSUPPORTED", kind: "undelivered" }) }); p.w.run("(f) => { window.blave.cloudRefresh = f; }")(() => { n++; return Promise.resolve(); }); p.w.start(A2); await p.w.tick();
    ok("主機不支援只啟動一個:重抓一次回報", n === 1, n); }
  /* 送出到回報之間(spec multi-acct-scope-next §12):整台停著、看著全部帳戶,標題下那一行也寫「啟動中…」;有帳戶在跑照舊不寫;正在寫「可能仍在下單」時以那句為準 */
  for (const env of ["local", "cloud"]) { const bad = [], off0 = env === "cloud" ? { daemon: null } : {}, fly = (w, id, want) => { w.S.pendBy = { [id]: { want: want || "running", cmd: want ? "halt" : "resume", acct: id, at: w.now(), until: w.now() + 6e4 } }; };
    const say = (w) => { w.run("trPaintHead")(); return w.$("tr-desc").hidden ? "" : w.$("tr-desc").textContent; }, row = (w, id) => { const x = w.run("trAcctTblRows(trReport())").find((y) => y.id === id); return [x.w, x.dot, x.act]; };
    const CLAIM = (w) => Object.assign(w.S, { alertText: "tr.cmdNotDelivered", alertSrc: "cmd", alertWant: "halted", alertPress: { want: "halted", cmd: "halt", at: w.now() + 36e5, halts: [], over: [], off: {} } });
    for (const how of Object.keys(DOWN[env])) { const mk = (x) => { const p = page(env, Object.assign({}, DOWN[env][how], x || CAP)); p.S.tab = "over"; return p; };
      const p = mk(), w = p.w, a = say(w); fly(w, A2); const b = say(w), r = row(w, A2); w.S.pendBy = {}; const c = say(w); if (/tr\.starting/.test(a) || !/^tr\.starting$/.test(b) || c !== a || r[0] !== "tr.starting" || r[1] !== "none" || r[2] !== "pause") bad.push([how, a, b, c, r]);
      const o = mk({}), o0 = say(o.w); fly(o.w, A2); if (say(o.w) !== o0) bad.push([how, "舊主機也換了", o0, say(o.w)]);
      const s = mk(); fly(s.w, A2, "halted"); if (/tr\.(starting|stopping)/.test(say(s.w))) bad.push([how, "暫停在途寫成啟動中", say(s.w)]);
      if (how === "halt") { const m = mk(); CLAIM(m.w); fly(m.w, A2); const d = say(m.w) + "|" + m.S.lastSaid, all = ["binance", A2, "okx__a3"].map((id) => row(m.w, id)); m.S.scope = A2; m.S.tab = "pos"; const one = say(m.w); m.S.pendBy = {}; const one0 = say(m.w);
        if (/tr\.starting/.test(d) || all.some((x) => x[0] !== "tr.cloud.mayTrade" || x[1] !== "red") || /tr\.starting/.test(one) || one !== one0) bad.push([how, "句子被蓋掉", d, all, one, one0]);
        fly(m.w, A2, "halted"); const h = row(m.w, A2); if (h[0] !== "tr.cloud.mayTrade" || h[1] !== "red") bad.push([how, "暫停在途蓋掉句子", h]); } }
    // 原本那個帳戶的程式停了、另一個還在跑:不算整台停著,念的那句也不寫啟動中
    { const q = page(env, Object.assign({ reconciler: { alive: false, heartbeat_at: 1 } }, CAP, env === "cloud" ? { daemon: null } : { daemon: { reconcilers: { binance: off(), okx__a2: { running: true, wanted: true }, okx__a3: off() }, restart_account: true } })); q.S.tab = "over"; fly(q.w, "okx__a3"); const d = say(q.w); if (/tr\.starting/.test(d + "|" + q.S.lastSaid) || !q.S.lastSaid) bad.push(["一個停一個跑", d, q.S.lastSaid]); }
    { const p = page(env, Object.assign({}, CAP, off0), { a2: { halt: { halted: true, source: "web", at: 1 } } }); p.S.tab = "over"; fly(p.w, A2); if (say(p.w) !== "") bad.push(["已有帳戶在跑", say(p.w)]); }
    ok(env + ":有帳戶在啟動:整台停著時標題下寫啟動中…,已有帳戶在跑、舊主機照舊;「可能仍在下單」不被蓋掉", !bad.length, bad); }
  /* 帳戶的啟動框開著時,這個帳戶或整台又在別處被停、被解除、換了狀態:按下不送,框照現在的樣子重畫、講「帳戶狀態剛變了」;再按一次才送 */
  for (const env of ["local", "cloud"]) { const web = (at, x) => Object.assign({ halted: true, source: "web", at }, x), NONE = env === "cloud" ? { daemon: null } : {}, bad = [];
    const CASES = [["沒有變", {}, () => {}, { accounts: [A2] }], ["沒有變、整台停著", { halt: web(1) }, () => {}, { accounts: [A2], alone: true }],
      ["整台被停", {}, (w) => { w.report.halt = web(5); }, { accounts: [A2], alone: true }], ["整台自動暫停", {}, (w) => { w.report.halt = web(5, { source: "reconciler" }); }, { accounts: [A2], alone: true }],
      ["停著、啟動過又停", { halt: web(1) }, (w) => { w.report.halt = web(5); }, { accounts: [A2], alone: true }], ["停著又按平倉", { halt: web(1, { close_id: "ca1" }) }, (w) => { w.report.halt = web(1, { close_id: "ca2" }); }, { accounts: [A2], alone: true }],
      ["整台停著變成在跑", { halt: web(1) }, (w) => { w.report.halt = {}; }, { accounts: [A2] }], ["這個帳戶又被停一次", {}, (w) => { w.raw(A2).halt = web(5); }, { accounts: [A2] }],
      ["能力欄位不見了", {}, (w) => { delete w.report.caps; }, { accounts: [A2] }],
      ["這個帳戶解除了", {}, (w) => { w.report.trade_accounts = w.report.trade_accounts.filter((a) => a.id !== A2); delete w.report.venues[A2]; }, null],
      ["解除了、剩一個帳戶", {}, (w) => { w.report.trade_accounts = null; w.report.venues = { binance: w.report.venues.binance }; w.report.config = { amounts: { a: 5 }, exchanges: { a: "binance" } }; }, null]];
    for (const [name, rep, move, want] of CASES) for (const act of ["wait", "catch"]) {
      const p = page(env, Object.assign({ can_wait_start: true, can_wait_account: true }, NONE, CAP, rep), { a2: { halt: web(1) } }), w = p.w; w.$("del-scrim").hidden = false;
      w.run("trAcctAct")(A2, "start", null); const b = w.boxes[w.boxes.length - 1], pick = (x) => x.choices.find((c) => c.id === act), hit = async (x) => { const c = pick(x); if (act === "catch" && c.disabled) { x.choices[1].onOk(); } else c.onOk(); await w.tick(); };
      const n = w.boxes.length; w.$("del-body").textContent = ""; move(w); await hit(b); const first = w.sent.length, again = w.boxes.length > n ? w.boxes[w.boxes.length - 1] : null, said = w.$("del-body").textContent;
      if (/^沒有變/.test(name)) { if (first !== 1 || J(w.sent[0][1]) !== J(want)) bad.push([name, act, w.sent]); continue; }
      if (first !== 0) bad.push([name, act, "送出去了", w.sent.map((x) => x.slice(0, 2))]);
      if (!want) { if (again) bad.push([name, act, "還開著框"]); continue; }
      if (!again || !/macct\.changed/.test(said)) { bad.push([name, act, "沒有重畫", !!again, said]); continue; }
      await hit(again); if (w.sent.length !== 1 || !/^resume/.test(w.sent[0][0]) || J(w.sent[0][1]) !== J(want)) bad.push([name, act, "再按一次", w.sent.map((x) => x.slice(0, 2))]); }
    ok(env + ":啟動框開著時帳戶或整台的狀態變了,按下不送、重畫,再按一次才照新的送", !bad.length, bad); }
  // 按下時這個帳戶已經沒有〔啟動下單〕:不送、框收掉,不留一顆還按得下去的;指令通道斷了照舊重畫
  for (const env of ["local", "cloud"]) { const web = (at) => ({ halted: true, source: "web", at }), bad = [], GONE = [["已經在跑", (w) => { w.raw(A2).halt = null; }], ["讀不到帳", (w) => { w.report.halt = web(5); w.raw(A2).account = w.report.account.venues[A2] = { ok: false, error: "x" }; }], ["重開後停沒停說不準", (w) => { w.report.reconciler = Object.assign({}, w.report.reconciler, { stopped: { reason: "machine_restart", at: 3, gated: false } }); }]];
    for (const [name, move] of GONE) for (const late of [false, true]) { const p = page(env, Object.assign({ can_wait_start: true, can_wait_account: true }, env === "cloud" ? { daemon: null } : {}, CAP), { a2: { halt: web(1) } }), w = p.w; w.$("del-scrim").hidden = false; w.run("trAcctAct")(A2, "start", null); const n = w.boxes.length, was = w.S.api.tradeStatus;
      if (late) w.S.api.tradeStatus = async () => { move(w); return was(); }; else move(w);
      w.boxes[n - 1].choices.find((c) => c.id === "wait").onOk(); await w.tick(); if (w.sent.length || w.boxes.length !== n || !w.$("del-scrim").hidden) bad.push([name, late, w.sent, w.boxes.length - n, w.$("del-scrim").hidden]); }
    ok(env + ":按下時(或送出前重讀)這個帳戶已經不能啟動:不送、框收掉", !bad.length, bad);
    { const p = page(env, Object.assign({ can_wait_start: true, can_wait_account: true, halt: web(1) }, env === "cloud" ? { daemon: null } : {}, CAP)), w = p.w, was = w.S.api.tradeStatus, seq = []; w.run("(f) => { window.blave.cloudRefresh = f; }")(async () => { seq.push("refresh"); }); w.$("del-scrim").hidden = false; w.run("trAcctAct")(A2, "start", null); w.$("del-body").textContent = "";
      w.S.api.tradeStatus = async () => { seq.push("read"); w.report.halt = web(9); return was(); }; w.boxes[0].choices.find((c) => c.id === "wait").onOk(); await w.tick(); await w.tick();
      ok(env + ":畫面還沒看到的整台暫停:送出前重讀一次,不同就不送、重畫", !w.sent.length && w.boxes.length === 2 && /macct\.changed/.test(w.$("del-body").textContent) && seq[env === "cloud" ? 1 : 0] === "read", [w.sent, w.boxes.length, seq]); } }
  { const got = [false, true].map((moved) => { const p = page("local", Object.assign({ can_wait_start: true, can_wait_account: true }, CAP), { a2: { halt: { halted: true, source: "web", at: 1 } } }), w = p.w; w.$("del-scrim").hidden = false; w.run("trAcctAct")(A2, "start", null); w.$("del-body").textContent = "";
      if (moved) w.report.halt = { halted: true, source: "web", at: 5 }; w.run(`trAskStart(null, true, false, "wait", true, null, null, { id: "${A2}", name: "x" })`); return w.$("del-body").textContent; });
    ok("框自己重畫(讀到帳、等訊號)時剛好又停了一次:重畫的框也講一句;沒變不講", got[0] === "" && /macct\.changed/.test(got[1]), got); }
  /* 整台的啟動框開著時,別處加了第二個帳戶、或舊主機更新到一次只啟動一個帳戶:按下一則都不送,框收掉、講一句,不再開整台的框。從〔啟動下單〕走到送出 */
  for (const env of ["local", "cloud"]) { const web = { halted: true, source: "web", at: 1 }, off0 = env === "cloud" ? { daemon: null } : {}, bad = [], V = (r) => r.venues.binance, SOLO = (x) => Object.assign({ trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } }, halt: web, can_wait_start: true }, off0, x);
    const two = (w, caps) => { w.report.trade_accounts = ["binance", A2].map((id) => ({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: w.now() / 1000, account: { ok: true } })); w.report.venues = { binance: V(w.report), [A2]: { credentials: true, pair: true, order: false, account: false } }; w.report.config = { amounts: { a: 10 }, exchanges: { a: "binance" }, allocations: { a: { binance: 5, [A2]: 5 } } }; if (caps) w.report.caps = CAP.caps; else delete w.report.caps; };
    const UNB = { halted: true, source: "web", at: 1, reason: "exchange unbound: binance" }, FROM = [["單帳戶、主機已經會一次啟動一個", SOLO(CAP), (w) => two(w, true)], ["單帳戶、加帳戶時主機也更新", SOLO({}), (w) => two(w, true)], ["只有補齊的舊主機", SOLO({ can_wait_start: false }), (w) => two(w, true)],
      ["舊主機看著全部帳戶", Object.assign({ halt: web, can_wait_start: true }, off0), (w) => { w.report.caps = CAP.caps; }], ["解除後又連回來、先存金額那個框", SOLO({ halt: UNB, config: { amounts: { a: 5 }, exchanges: {} }, reconciler: { alive: false, heartbeat_at: 1 }, states: { a: { symbol: "BTCUSDT", signal: 1 } } }), (w) => two(w, true)],
      ["解除後又連回來、加帳戶時金額沒動", SOLO({ halt: UNB, config: { amounts: { a: 5 }, exchanges: {} }, reconciler: { alive: false, heartbeat_at: 1 }, states: { a: { symbol: "BTCUSDT", signal: 1 } } }), (w) => { two(w, true); w.report.config = { amounts: { a: 5 }, exchanges: {} }; }]];
    let save = 0; for (const [name, rep, move] of FROM) for (const act of ["wait", "catch"]) for (const how of ["same", "moved", "old", "half", "late"]) {
      let w = null; const p = page(env, rep, { reply: (c) => { if (how === "half" && c === "amounts") move(w); if (how === "late" && /^resume/.test(c)) { move(w); return { ok: false, error: "NEW_CODE: no" }; } return { ok: true, result: {} }; } }); w = p.w; if (/^解除後/.test(name)) w.S.list = [{ name: "a", symbol: "BTCUSDT" }]; w.$("del-scrim").hidden = false; w.$("del-body").textContent = "";
      const b0 = w.run("trGoClick")(w.$("tr-x")), b = w.boxes[w.boxes.length - 1], n = w.boxes.length; if (b0 !== "start" || !b) { bad.push([name, act, how, "沒有開框", b0]); continue; }
      const c = (b.choices || []).find((x) => x.id === act), hit = c && !c.disabled ? c.onOk : b.onOk; if (!hit) { bad.push([name, act, how, "沒有鈕"]); continue; }
      if (how === "moved") move(w); if (how === "old") { move(w); delete w.report.caps; }
      w.S.alertText = ""; hit(); await w.tick(); const cmds = w.sent.filter((x) => /^(amounts|resume|restart)/.test(x[0])), start = cmds.filter((x) => x[0] !== "amounts"), shut = w.$("del-scrim").hidden, said = w.S.alertText;
      if (how === "same" && !(start.length && /^resume/.test(start[0][0]) && !start[0][1].accounts)) bad.push([name, act, "沒變卻沒送", cmds]);
      if (how === "moved" && (cmds.length || !shut || said !== "macct.changed" || w.S.alertSrc !== "cmd" || w.S.alertWant !== "running" || w.boxes.length !== n || w.S.pending)) bad.push([name, act, "變了", cmds, shut, said, w.boxes.length - n]);
      if (how === "old" && !/^(舊主機|解除後)/.test(name) && !start.length) bad.push([name, act, "舊主機照舊送", cmds]);
      // 送出去了、被主機拒絕,回條回來時主機剛好換了:照講被拒的原因,不說「沒有送出」,也不重開整台的框
      if (how === "late" && (!start.length || !shut || !said || /macct\.changed/.test(said) || w.boxes.length !== n)) bad.push([name, act, "被拒", start, shut, said, w.boxes.length - n]);
      if (how === "half" && cmds.some((x) => x[0] === "amounts")) { save++; if (start.length || !shut || said !== "macct.changed" || w.boxes.length !== n || w.S.pending) bad.push([name, act, "存金額的途中變了", cmds, shut, said, w.boxes.length - n]); } }
    // 啟動送到了、主機剛好換了:後面那一則「全部起來」不再送;沒變照送(只有這台電腦會送)
    if (env === "local") for (const moved of [false, true]) { let w = null; const p = page(env, SOLO({ daemon: { reconciler: { running: false, wanted: false } }, reconciler: { alive: false, heartbeat_at: 1 } }), { reply: (c) => { if (moved && /^resume/.test(c)) { two(w, true); w.report.daemon = { reconcilers: { binance: off(), okx__a2: off() }, restart_account: true }; } return { ok: true, result: {} }; } }); w = p.w; w.$("del-scrim").hidden = false; w.run("trGoClick")(w.$("tr-x")); w.boxes[0].choices.find((x) => x.id === "wait").onOk(); await w.tick();
      if (w.sent.filter((x) => /^resume/.test(x[0])).length !== 1 || w.sent.some((x) => x[0] === "restart_reconciler") !== !moved) bad.push(["後面那一則", moved, w.sent]); }
    // 沒有人按、框自己重畫(讀到帳、等訊號)時也一樣:收框,不再畫整台的
    { const p = page(env, SOLO(CAP)), w = p.w; w.$("del-scrim").hidden = false; w.run("trGoClick")(w.$("tr-x")); const n = w.boxes.length; two(w, true); w.run("trAskStart")(null, true, false, null, true); if (!n || w.boxes.length !== n || !w.$("del-scrim").hidden || w.S.alertText !== "macct.changed") bad.push(["自己重畫", n, w.boxes.length, w.S.alertText]); }
    ok(env + ":整台的啟動框開著時主機變成一次只啟動一個帳戶:不送(金額也不送)、收框講一句;沒變、沒有能力欄位的照舊送", !bad.length && save > 0, [save, bad]); }
  // 先存金額再啟動:存的途中下單程式都停了(不是誰按的),金額照存、啟動不送,那一列講
  for (const env of ["local", "cloud"]) for (const moved of [false, true]) { let w = null; const p = page(env, Object.assign({ can_wait_start: true, can_wait_account: true }, CAP), { reply: (c) => { if (c === "amounts" && moved) { w.report.daemon = env === "cloud" ? null : { reconcilers: { binance: off(), okx__a2: off(), okx__a3: off() }, restart_account: true }; w.report.reconciler = env === "cloud" ? box.reconciler : w.report.reconciler; } return { ok: true, result: {} }; } }); w = p.w; w.S.poAcct = A2; w.$("del-scrim").hidden = false;
    const a = Object.assign({}, w.A(A2), { save: { a: 9 }, onSaved() {} }); await w.run("trSaveAcctStart")(w.S, { acct: a, cmd: "resume", how: "h", seen: w.run("trStartSeen")(w.S, A2), redraw: () => {} }); await w.tick(); const sent = w.sent.map((x) => [x[0]].concat(x[0] === "amounts" ? [] : [x[1]])), say = ((w.S.acctErrs || {})[A2] || {}).text || "";
    ok(env + ":存金額的途中整台" + (moved ? "停了:啟動不送、講一句" : "沒變:照送啟動"), moved ? J(sent) === J([["amounts"]]) && /macct\.changed/.test(say) : J(sent) === J([["amounts"], ["resume", { accounts: [A2] }]]) && !say, [sent, say]); }
  // 頁首說它可能還在下單的帳戶(共用樣本 fixtures/macct_whole_fail.json):詞與主機有沒有能力欄位無關;鈕跟著句子,右上角一定有整台的〔暫停下單〕
  { const bad = []; let sure = 0, maybe = 0; for (const env of ["local", "cloud"]) for (const c of wholeFails()) { if (!c.expect.words || (c.press.only && c.press.only !== env) || c.press.solo) continue;
      const w = world(wholeFailOpt(c, env)); await playWholeFail(w, c, env, c.press.reply); w.report.caps = CAP.caps; w.S.tab = "over"; w.run("trPaintHead()"); let any = false;
      for (const a of w.report.trade_accounts) { const v = w.run("trAcctRowView")(w.S.st, w.A(a.id)), t = w.run("trStillSay")(w.S, w.A(a.id)), yes = w.run("trSureIs")(t); if (v.word !== c.expect.words[a.id]) bad.push([env, c.name, a.id, v.word]); if (!v.still) continue;
        any = true; if (v.word === "may") { if (yes) sure++; else maybe++; } if (v.headAct !== "pause" || v.dot !== "red" || (v.word === "may" ? v.act !== (yes ? "pause" : "none") : v.act !== "rekey")) bad.push([env, c.name, a.id, v, t]); }
      const g = w.ids["tr-go"]; if (any && !(g && !g.hidden && g.textContent === "tr.stop" && /btn-out/.test(g.className))) bad.push([env, c.name, "右上角", g && g.textContent]); }
    ok("可能仍在下單的帳戶:「還在交易」列尾留〔暫停下單〕,「可能還在下單」不放;右上角有整台的〔暫停下單〕,選進去也有", !bad.length && sure > 0 && maybe > 0, [sure, maybe, bad]); }
  // 整台停著、只有 X 的啟動還沒結果,這時整台暫停沒送到:只有 X 可能在下單,其他照寫已暫停、照樣能啟動
  for (const env of ["local", "cloud"]) { const p = page(env, Object.assign({}, DOWN[env].halt, CAP), { hold: ["resume"], reply: () => ({ ok: false, error: "x", kind: "undelivered" }) }), w = p.w; w.start(A2); await w.tick(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); w.adv(60000); w.report.reported_at = w.st.cloud.reported_at = w.now() / 1000; w.run("trPendingCheck")();
    const rows = w.report.trade_accounts.map((a) => { const v = w.run("trAcctRowView")(w.S.st, w.A(a.id)); return [v.word, v.act]; }); ok(env + ":只啟動一個還沒結果、暫停沒送到:只有它寫可能仍在下單", J(rows) === J([["paused", "start"], ["may", "none"], ["paused", "start"]]), rows); }
  for (const env of ["local", "cloud"]) { const txt = (rep, done, cap, f) => { const p = page(env, Object.assign(env === "cloud" ? { daemon: null } : {}, rep, cap ? CAP : {})); p.S.acctDone = done || null; if (f) f(p); return p.w.run("(() => trStateJoin(trHeadParts(envHeadState(TR.st, Date.now()), null)))()"); };
    const hang = { halt: { halted: true, source: "hang_watch", reason: "x", at: 1 } }, by = { halt: { halted: true, source: "web", reason: "x", at: 1 } }, DN = { venue: "okx", outcome: "kept" };
    const h = [1, 0].map((c) => txt(hang, null, c)), d = [1, 0].map((c) => txt(by, DN, c)), none = txt(by, null, 1);
    ok(env + ":看著全部帳戶:卡住三次那句不叫人按鈕、答完帳戶確認的三句不寫;主機沒帶能力欄位照舊", /tr\.haltHangWatchRows$/.test(h[0]) && /tr\.haltHangWatch$/.test(h[1]) && !/tr\.acct\.done/.test(d[0]) && d[0] === none && /tr\.acct\.done/.test(d[1]), [h, d, none]); }
  { const p = page("local", Object.assign({ halt: { halted: true, source: "reconciler", reason: "x", at: 1, unexplained: [{ park_id: "okx:ETHUSDT@1", exchange: "okx", symbol: "ETHUSDT", account: A2 }] } }, CAP)), btn = () => "po.goAmounts", run = (r) => p.w.run("trHaltReasonText")(r, null, btn);
    const one = run(p.w.run("trReport()")); delete p.w.report.caps; const was = run(p.w.run("trReport()"));
    ok("看著全部帳戶:「先核對再按」後面固定是〔啟動下單〕", /haltUnexplainedDo\{"btn":"tr\.start"/.test(one) && /haltUnexplainedDo\{"btn":"po\.goAmounts"/.test(was), [one, was]); }
  { const w = world({ env: "local" }), N = w.run("trBootNext"), base = { now: 5, here: true, fresh: true, rows: true, canStart: true };
    ok("開機提醒:多帳戶帶到帳戶表,不開整台的框;單帳戶照舊", N({ phase: "start", at: 0 }, base) === "rows" && N({ phase: "start", at: 0 }, Object.assign({}, base, { rows: false })) === "open" && N({ phase: "start", at: 0 }, Object.assign({}, base, { pending: true })) === "drop"); }
  /* 啟動一個帳戶之後怎樣算送到了:共用樣本 fixtures/macct_start_proof.json(網頁跑同一份)。從列尾的〔啟動下單〕走到框、送出、等到上限,看那一列寫什麼。
     press.stop = 按下時怎麼停的:own(帳戶自己的暫停)、halt(整台暫停,帳戶自己沒有)、restart(主機或 Blave 重開後停住)、null(沒停著,直接叫送出);down = 按下時它的下單程式也沒在跑(stop 是 null 的只有它沒在跑,別的帳戶在跑);
     ack = 回條(ok、unknown 結果不明、failed 暫停解了但程式沒起來、held 收下了但這個帳戶沒起來),ack_after = 按下後幾秒才回(沒寫 = 比回報早)。
     report:at_after = 按下後幾秒產生的(負 = 按下之前、null = 等到上限之後才來),own／whole = 那時它自己、整台停著沒有,state = 沒停著時的狀態(unreach 讀持倉滿 30 分讀不到、fail 連接失敗、dead 它的下單程式沒在跑、unreach_dead 兩樣都是、run 在跑)。
     expect:now = 看到那份回報就收掉等待(done)還是照舊等(wait);acked = 回條後到的,回來之後;limit = 等到上限後有沒有「沒有送到／可能已執行」那一句(say／""),why = 寫的是主機講的原因;late = 上限之後那份回報來了還有沒有。desk_only:要看得到每個帳戶的下單程式,只有這台電腦。舊主機(沒有 caps.start_one)只有帳戶自己停著的那幾筆按得到 */
  { const FX = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "fixtures", "macct_start_proof.json"), "utf8")), bad = []; let n = 0;
    const WORD = (x) => (!x ? "" : /^tr\.(cloud\.)?cmd(Failed|Unknown)$/.test(x) ? "say" : /did not start|macct\.heldOther/.test(x) ? "why" : "?" + x);
    const R = { ok: (h) => ({ ok: true, result: h.cmd + " accounts=" + A2 }), unknown: () => ({ ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }), failed: () => ({ ok: false, error: "RuntimeError: resumed, but the reconciler did not start: x", kind: "rejected" }), held: () => ({ ok: true, result: "reconciler restarted; held: " + A2 + " START_FAILED" }) };
    const start = async (env, skew, { stop, ack, down, ack_after }, old) => { const H = { halted: true, source: "web", user: true, at: T0 / 1000 - 600 + skew }, rep = Object.assign({ can_wait_start: true, can_wait_account: true }, env === "cloud" ? { daemon: null } : {}, old ? {} : CAP, stop === "halt" || stop === "restart" ? DOWN[env][stop] : {}, down && env === "local" ? idle() : {}), solo = down && stop === null; if (solo) rep.daemon = { reconcilers: { binance: { wanted: true, running: true }, okx__a2: off(), okx__a3: { wanted: true, running: true } }, restart_account: true };
      const p = page(env, rep, Object.assign({ hold: ["resume", "resume_wait"] }, solo ? { reply: (x) => (x === "restart_reconciler" ? R[ack]({}) : null) } : {}, stop === "own" ? { a2: { halt: H } } : {})), w = p.w, UP = env === "cloud" ? { daemon: null, reconciler: { alive: true, heartbeat_at: T0 / 1000 } } : { daemon: { reconcilers: { binance: { wanted: true, running: true }, okx__a2: { wanted: true, running: true }, okx__a3: { wanted: true, running: true } }, restart_account: true } };
      const clock = () => { w.st.cloud.server_time = w.now() / 1000 + skew; w.st.cloud.fetched_at = w.now(); }, to = (sec) => { w.adv(P + sec * 1000 - w.now()); clock(); };
      const show = (r, at) => { Object.assign(w.report, UP, { halt: {} }); if (r.whole) Object.assign(w.report, DOWN[env][r.whole]); w.report.trade_accounts.forEach((x) => { x.alive = true; }); const a = w.raw(A2), bads = { ok: false, error: "x" }; a.halt = r.own ? H : {}; delete a.outage; a.account = { ok: true }; const dead = /dead$/.test(r.state); a.alive = !dead; if (dead) { a.heartbeat_at = T0 / 1000 - 900 + skew; if (env === "local") w.report.daemon.reconcilers[A2] = { wanted: false, running: false }; }
        if (/^unreach/.test(r.state)) a.outage = { long: true, venue: "okx", since: T0 / 1000 - 2400 + skew }; if (r.state === "fail") a.account = w.report.account.venues[A2] = bads; w.report.reported_at = w.st.cloud.reported_at = at; };
      w.report.reported_at = w.st.cloud.reported_at = T0 / 1000 + skew; if (down) w.report.trade_accounts.forEach((a) => { if (!solo || a.id === A2) a.alive = false; }); w.adv(10000); clock(); const P = w.now(), at = (x) => P / 1000 + skew + x, see = () => { w.run("trPendingCheck")(); const l = w.row(A2); return [w.run("trSlot")(w.S, A2) ? "wait" : "done", WORD(l.err), l]; };
      if (stop === null) { w.start(A2); } else { w.$("del-scrim").hidden = false; const b = w.run("trAcctTbl")(w.run("trAcctTblRows(trReport())")).all().find((x) => x.dataset.fk === "macct-act:" + A2); if (b) b.click(); const bx = w.boxes[w.boxes.length - 1]; if (bx) bx.choices.find((c) => c.id === "wait").onOk(); }
      await w.tick(); const reply = async () => { const h = w.held[0]; if (h) h.go(R[solo ? "ok" : ack](h));   /* 沒停著的:解暫停照收,叫它的程式那一步才回 ack */ await w.tick(); }; if (!ack_after) await reply(); else w.$("del-scrim").hidden = true; /* 等的時候把框關了:原因寫在列上 */ return { reply, w, to, show, at, see, sent: w.sent.map((x) => x.slice(0, 2)) }; };
    const LIMIT = { local: 61, cloud: 241 };
    for (const env of ["local", "cloud"]) for (const skew of env === "cloud" ? [0, 3600, -120] : [0]) for (const old of [false, true]) for (const c of FX) { if ((c.desk_only && env === "cloud") || (old && c.press.stop !== "own")) continue; n++; const g = await start(env, skew, c.press, old), r = c.report, cmd = [[c.press.stop === null ? "resume" : "resume_wait", Object.assign({ accounts: [A2] }, ["halt", "restart"].includes(c.press.stop) ? { alone: true } : {})]].concat(c.press.stop === null && c.press.down ? [["restart_reconciler", { account: A2 }]] : []);
      if (r.at_after !== null) { g.to(Math.max(r.at_after, 1) + 1); g.show(r, g.at(r.at_after)); } else g.to(5); const now = g.see(); let acked = null; if (c.press.ack_after) { g.to(c.press.ack_after); await g.reply(); acked = g.see(); } g.to(LIMIT[env]); const end = g.see(), got = Object.assign({ now: now[0] }, acked ? { acked: acked[0] } : {}, { limit: end[1] });
      if (r.at_after === null) { g.to(LIMIT[env] + 10); g.show(r, g.at(LIMIT[env] + 9)); got.late = g.see()[1]; }
      const l = g.w.row(A2), unread = /^unreach/.test(r.state) && !r.own && !r.whole && (got.late === "" || got.limit === ""), word = !unread || (l.w === "tr.s.notTrading" && l.why === "macct.why.unread" && l.act === "none");
      if (J(got) !== J(c.expect) || (now[0] === "done" && now[1]) || end[0] !== "done" || !word || J(g.sent) !== J(cmd)) bad.push([env, skew, c.name + (old ? "(舊主機)" : ""), got, c.expect, g.sent, l]); }
    ok("啟動一個帳戶之後怎樣算送到了:從鈕走到等滿時間(共用樣本 " + FX.length + " 筆)", FX.length === 24 && n === 87 + 4 * FX.filter((c) => c.press.stop === "own").length && !bad.length, bad);
    // 送到了、還沒起來:等的時候列上寫了別件事(改名沒成),到上限不洗掉
    for (const env of ["local", "cloud"]) { const g = await start(env, 0, { stop: "own", ack: "ok" }); g.to(6); g.show({ state: "fail" }, g.at(5)); g.see(); g.w.run("trAcctNote")(g.w.S, A2, "note"); g.to(LIMIT[env]); const x = g.see(); ok(env + ":啟動送到了,到上限不洗掉列上別件事的句子", x[0] === "done" && x[2].err === "note", x); }
    // 沒停了、還沒起來,之後別處又按了暫停:啟動送到過,不寫沒有送到
    for (const env of ["local", "cloud"]) { const g = await start(env, 0, { stop: "own", ack: "ok" }); g.to(6); g.show({ state: "fail" }, g.at(5)); const a = g.see()[0]; g.to(12); g.show({ own: true, state: "fail" }, g.at(11)); g.w.raw(A2).halt = { halted: true, source: "web", user: true, at: g.at(10) }; const b = g.see()[0]; g.to(LIMIT[env]); const c = g.see();
      ok(env + ":啟動送到之後又被停了:不寫「沒有送到」", J([a, b, c[0], c[1]]) === J(["wait", "wait", "done", ""]), [a, b, c]); }
    // 自己停著、下單程式也沒在跑:解暫停的回報比回覆早到,之後照樣叫起它的程式(restart_reconciler);叫不起來的原因寫在列上,到上限也留著,後來起來了才收
    for (const [how, kind] of [["還沒起來", "dead"], ["正在起來", "starting"]]) { const g = await start("local", 0, { stop: "own", ack: "ok", ack_after: 8 }), w = g.w, rec = w.report.daemon.reconcilers, a = w.raw(A2), down = () => { w.report.daemon.reconcilers[A2] = { wanted: kind === "starting", running: false }; a.alive = false; a.heartbeat_at = kind === "starting" ? null : T0 / 1000 - 900; if (kind === "starting") a.starting = true; };
      g.to(6); g.show({ state: "unreach" }, g.at(5)); down(); const x = g.see(); g.to(8); w.S.api.tradeSend = ((f) => (cmd, args, ...z) => (cmd === "restart_reconciler" ? (w.sent.push([cmd, args]), Promise.resolve({ ok: true, result: "reconciler restarted; held: " + A2 + " START_FAILED" })) : f(cmd, args, ...z)))(w.S.api.tradeSend); await g.reply(); const sent = w.sent.map((z) => z.slice(0, 2)), y0 = g.see();
      if (kind === "starting") { a.starting = false; a.heartbeat_at = T0 / 1000 - 900; rec[A2].wanted = false; w.report.daemon.reconcilers[A2].wanted = false; } const y = g.see(); g.to(LIMIT.local); const z = g.see(); g.to(LIMIT.local + 10); g.show({ state: "run" }, g.at(LIMIT.local + 9)); w.report.daemon.reconcilers[A2] = { wanted: true, running: true }; a.starting = false; const end = g.see();
      ok("這台電腦、程式" + how + "、回報先到:照樣送 restart_reconciler;沒起來的原因到上限還在,起來了才收", x[0] === "wait" && J(sent) === J([["resume_wait", { accounts: [A2] }], ["restart_reconciler", { account: A2 }]]) && y0[1] === "why" && y[1] === "why" && z[0] === "done" && z[1] === "why" && end[1] === "", [x, sent, y0, y, z, end]); }
    // 主機講了原因的那種(沒有等到上限):解了也留著,那是真的原因
    for (const env of ["local", "cloud"]) { const p = page(env, Object.assign({}, CAP, env === "cloud" ? { daemon: null } : {}), { a2: { halt: { halted: true, source: "web", at: 1 } }, reply: () => ({ ok: false, error: "RuntimeError: resumed, but the reconciler did not start: x", kind: "rejected" }) }), w = p.w; w.start(A2); await w.tick(); w.run("trSlotAlert")(w.S, A2, "why", "running"); const a = w.raw(A2); a.halt = {}; a.account = w.report.account.venues[A2] = { ok: false, error: "x" }; w.adv(5000); w.report.reported_at = w.st.cloud.reported_at = w.now() / 1000; w.run("trPendingCheck")();
      ok(env + ":主機回的原因不跟著收", w.row(A2).err === "why", w.row(A2)); }
  }
  console.log(red ? "\n" + red + " FAIL" : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
