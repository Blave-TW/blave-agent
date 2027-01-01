// 存金額一定存到那張表的帳戶(安全稽核 r14 P1-1):整支 trade.js 真的跑起來(_macct_world),策略組合那張表、確認框、輪詢都走原文。
//   三條路:框開著時帳戶被解除、別處解除、開框前(還在打字)就被解除 → 都不送、講一句、草稿丟掉,不會套到退回顯示的那個帳戶上
//   照舊:沒有解除時送到那個帳戶;剩下的就是那個帳戶時送單帳戶的形狀;剛新增還沒回報的;單帳戶
// 跑法:node tests/check_shell_save_account.js
const { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, A2 = "okx__a2";

function page(env, o) {
  o = o || {};
  const cfg = o.single ? { amounts: { btc: 500, tw: 100000 }, exchanges: { btc: "binance", tw: "binance" } }
    : { amounts: { btc: 500, tw: 100000 }, exchanges: { btc: "binance", tw: "binance" }, allocations: { btc: { binance: 500, [A2]: o.a2 == null ? 200 : o.a2, okx__a3: 9 }, tw: { binance: 100000, [A2]: 0, okx__a3: 0 } } };
  const w = world({ env, po: true, hold: o.hold, reply: o.reply, report: { can_wait_start: true, config: cfg, states: { btc: { symbol: "BTCUSDT", position: 1 }, tw: { symbol: "ETHUSDT", position: 1 } } } });
  if (o.single) { delete w.report.trade_accounts; delete w.report.venues.okx__a2; delete w.report.venues.okx__a3; }
  const said = []; w.run("(f) => { srSay = f; }")((x) => said.push(x));
  w.run(`__S.view = "po"; __S.poTab = "cfg"; __S.listLoaded = true; __S.poAcct = ${J(o.at === undefined ? A2 : o.at)}; __S.list = ["btc", "tw"].map((n) => ({ name: n, displayName: n, hasBacktest: true, symbol: n === "btc" ? "BTCUSDT" : "ETHUSDT", market: "swap", universe: [] }));
    poSigTable = () => document.createElement("div"); poHelpGroup = () => document.createElement("span"); ctTrigger = poSigTable; trPaint = () => { if (TR.view === "po") poPaintCfg(); }; ENV.cloudDirty = true;
    trPresWip = trCapWip = trSpWip = () => null; trFxView = () => ({ cached: null }); trCloudListOk = () => true; presFirstGate = undefined; $("cx-scrim").hidden = $("ps-scrim").hidden = true;
    delClose = () => { document.boxOpen = null; $("del-scrim").hidden = true; delCtx = null; };
    confirmBox = (b) => { document.boxOpen = b; delCtx = { box: b, owned: b.owned }; $("del-scrim").hidden = false; $("del-title").textContent = b.title; $("del-ok").disabled = !!b.okDisabled; $("del-ok").textContent = b.ok; const d = $("del-body"); d.textContent = ""; if (b.extra) d.appendChild(b.extra); }`);
  const q0 = w.El.prototype.querySelector; w.El.prototype.querySelector = function (s) { return s === "th:last-child" ? new w.El("th") : q0.call(this, s); };
  w.El.prototype.insertAdjacentElement = function (_at, k) { return this.parent.insertBefore(k, this.nextSibling); };
  const box = () => w.run("document.boxOpen"), cells = () => w.$("po-cfg").all(), cell = (n) => cells().find((x) => x.dataset.amt === (n || "btc")), fk = (k) => cells().find((x) => x.dataset.fk === k);
  const p = { w, said, S: w.S, box, cell, save: () => fk("save"), cells: (k) => fk(k), bar: () => { const b = w.$("po-cfg").querySelector(".pf-savebar"); return b && !b.hidden ? b.textContent : ""; },
    paint: () => w.run("poPaintCfg()"),
    // 打字:游標停在那一格,整張表不重畫(trShould)
    type: (v, n) => { const i = cell(n); i.tagName = "INPUT"; w.$("po-cfg").contains = (x) => x === i; w.run("(i) => { document.activeElement = i; }")(i); i.blur = () => { w.run("(i) => { document.activeElement = null; }")(); (i.on.blur || []).forEach((f) => f({})); }; i.value = v; i.on.input.forEach((f) => f({})); return i; },
    leave: () => cell().blur && cell().blur(),
    // 按主鈕:停用就按不到;同真的共用框,先收框再叫 onOk
    press: async () => { const b = box(); if (!b || !b.onOk || w.$("del-ok").disabled) return false; w.run("delClose()"); await b.onOk(); await w.tick(); return true; },
    poll: async () => { w.run("ENV.cloudDirty = true; trPoll()"); await w.tick(); },
    drop: (id, last) => { const r = w.report; r.trade_accounts = r.trade_accounts.filter((a) => a.id !== id && (!last || a.id === last)); Object.keys(r.venues).forEach((v) => { if (v === id || (last && v !== last)) delete r.venues[v]; });
      Object.values(r.config.allocations).forEach((c) => { delete c[id]; }); if (last) { delete r.trade_accounts; delete r.config.allocations; } },
    amounts: () => w.sent.filter((x) => x[0] === "amounts").map((x) => x[1]) };
  p.paint();
  return p;
}
const GONE = 'macct.goneUnsaved{"name":"okx__a2"}';
const clean = (S) => J([S.edits, S.raw, S.picked, S.ct.edits]) === J([{}, {}, null, {}]);

let done = false; process.on("exit", (c) => { if (!done && !c) { console.log("FAIL  沒跑完(在等一個不會回來的指令)"); process.exitCode = 1; } });
(async () => {
  for (const env of ["cloud", "local"]) {
    { const p = page(env); p.type("700"); p.leave(); p.save().click(); const title = p.w.$("del-title").textContent; await p.press();
      ok(env + ":沒有解除 → 照常送到那個帳戶,別的帳戶那幾格不動;框標題寫帳戶名", J(p.amounts()) === J([{ allocations: { btc: { binance: 500, okx__a2: 700, okx__a3: 9 }, tw: { binance: 100000, okx__a2: 0, okx__a3: 0 } } }]) && title === 'macct.namedTitle{"title":"tr.cf.titleFire","name":"okx__a2"}', [p.amounts(), title]); }
    for (const last of [null, "binance"]) {
      const tail = last ? "(只剩原本那個)" : "(還有兩個)";
      { const p = page(env); p.type("700"); p.leave(); p.save().click(); p.drop(A2, last); await p.press();
        ok(env + " 路 1" + tail + ":框開著時帳戶不見,輪詢還沒到就按確定 → 不送、講一句、草稿丟掉", p.amounts().length === 0 && p.bar() === GONE && clean(p.S) && p.S.save == null, [p.amounts(), p.bar(), p.S.edits, p.S.save]); }
      { const p = page(env); p.type("700"); p.leave(); p.save().click(); p.drop(A2, last); await p.poll(); const said = p.w.$("del-body").textContent.includes(GONE), off = p.w.$("del-ok").disabled; await p.press(); const b = p.box(); if (b) { p.w.run("delClose()"); b.onOk && await b.onOk(); await p.w.tick(); }
        ok(env + " 路 1、2" + tail + ":框開著時輪詢到了 → 框裡講一句、主鈕停用;就算主鈕還是被按到也不送;框裡講過,關框後儲存列不再講", said && off && p.amounts().length === 0 && p.bar() === "" && clean(p.S), [said, off, p.amounts(), p.bar(), p.S.edits]); }
      { const p = page(env); p.type("700"); p.drop(A2, last); await p.poll(); const v = p.cell().value;
        ok(env + " 路 3" + tail + ":還在打字時帳戶不見 → 那一格放掉,表換成現在這個帳戶已存的金額,講一句", v === "500" && p.bar() === GONE && clean(p.S), [v, p.bar(), p.S.edits, p.S.raw]); }
      { const p = page(env); const i = p.type("700"), sv = p.save(); p.drop(A2, last); i.blur(); sv.click(); await p.w.tick();
        ok(env + " 路 3" + tail + ":表還沒重畫就按到舊表的儲存 → 不開框、不送、講一句", !p.box() && p.amounts().length === 0 && p.bar() === GONE && clean(p.S), [!!p.box(), p.amounts(), p.bar()]); }
    }
    { const p = page(env); const sv = (p.type("700"), p.leave(), p.save()); p.S.edits = {}; p.S.raw = {}; p.drop(A2); sv.click(); await p.w.tick();
      ok(env + ":舊表、草稿已被清掉(看起來沒改動)→ 不會不開框就把舊欄位存到別的帳戶", !p.box() && p.amounts().length === 0, [p.amounts()]); }
    { const p = page(env, { a2: 0 }); p.type("700"); p.leave(); const sv = p.save(); p.drop(A2); sv.click(); await p.w.tick();
      ok(env + ":「儲存並啟動」入口:開框前帳戶不見 → 不會變成啟動別的帳戶", !p.box() && p.w.sent.length === 0 && p.bar() === GONE, [!!p.box(), p.w.sent, p.bar()]); }
    { const p = page(env, { a2: 0 }); p.type("700"); p.leave(); p.save().click(); const t0 = p.w.$("del-title").textContent; p.drop(A2); const b = p.box(); const c = b.choices.find((x) => x.id === "wait"); await c.onOk(); await p.w.tick();
      ok(env + ":「儲存並啟動」框開著時帳戶不見 → 按下不送", /macct\.startTitle/.test(t0) && p.w.sent.length === 0, [t0, p.w.sent]); }
    { const p = page(env, { at: "binance" }); p.type("700"); p.leave(); p.save().click(); p.drop(A2); p.drop("okx__a3", "binance"); await p.press();
      ok(env + ":改的是原本那個帳戶,解除的是別的 → 照常送,形狀換成單帳戶", J(p.amounts()) === J([{ amounts: { btc: 700, tw: 100000 } }]), p.amounts()); }
    { const p = page(env, { at: "binance" }); p.type("700"); p.leave(); p.drop(A2); await p.poll();
      ok(env + ":解除的是別的帳戶 → 這張表的草稿留著", p.S.edits.btc === 700 && p.bar().indexOf("goneUnsaved") < 0, [p.S.edits, p.bar()]); }
    { const p = page(env, { at: null }); p.type("700"); p.leave(); p.save().click(); p.drop("binance"); await p.press();
      ok(env + ":沒選過帳戶(看的是第一個)、被解除的就是它 → 一樣不送到遞補的那個", p.amounts().length === 0 && p.S.poGone === 'macct.goneUnsaved{"name":"binance"}', [p.amounts(), p.S.poGone]); }
    { const p = page(env); p.type("700"); p.leave(); p.save().click(); delete p.w.report.trade_accounts; delete p.w.report.config.allocations.btc[A2]; delete p.w.report.config.allocations.tw[A2]; await p.poll(); await p.press(); const off = p.w.$("del-ok").disabled; p.w.run("delClose()"); const kept = p.S.edits.btc;
      const q = page(env); q.type("700"); q.leave(); q.save().click(); delete q.w.report.trade_accounts; delete q.w.report.config.allocations.btc[A2]; delete q.w.report.config.allocations.tw[A2]; await q.press();
      ok(env + ":回報這一份沒帶帳戶清單 → 不送、講再試一次,但不當成解除、草稿不丟", off && p.amounts().length === 0 && kept === 700 && q.amounts().length === 0 && q.S.edits.btc === 700 && q.bar().startsWith("macct.changedSave"), [off, p.amounts(), kept, q.amounts(), q.S.edits, q.bar()]); }
    { const p = page(env); p.S.poAcct = p.S.poNew = "okx__a9"; p.paint(); await p.poll(); p.type("50"); p.leave(); await p.poll(); const e = p.S.edits.btc; p.save().click(); await p.press(); const al = p.amounts()[0];
      ok(env + ":剛新增、回報還沒帶到的帳戶 → 草稿不丟,照送到新帳戶", e === 50 && !!al && al.allocations.btc.okx__a9 === 50 && al.allocations.btc.okx__a2 === 200, [e, al]);
      p.w.report.trade_accounts.push(Object.assign({}, p.w.raw(A2), { id: "okx__a9", name: "okx__a9" })); await p.poll(); p.type("60"); p.leave(); p.w.report.trade_accounts.pop(); await p.poll();
      ok(env + ":新帳戶回報過之後又被解除 → 一樣當成不見", p.S.edits.btc === undefined && /okx__a9/.test(p.S.poGone || ""), [p.S.edits, p.S.poGone]); }
    { const p = page(env); p.type("700"); p.leave(); p.w.raw(A2).unbind_after_close = { request_id: "r", venues: [A2] }; await p.poll(); const off = p.save().disabled, txt = p.bar(); p.save().click(); const none = !p.box();
      p.w.raw(A2).unbind_after_close = { request_id: "r", venues: [A2], held: true }; await p.poll();
      ok(env + ":這個帳戶正在解除 → 儲存鈕停用、講原因;停住(沒解成)就放開", off && none && txt.includes('macct.unbindNoSave{"name":"okx__a2"}') && !p.save().disabled, [off, none, txt, p.save().disabled]); }
    for (const mine of [true, false]) { const p = page(env, { at: mine ? A2 : "binance" }); p.type("700"); p.leave(); p.S.ub = { id: A2, rid: "r", rows: [], state: "run", sentAt: T0, ackAt: T0, box: false, multi: true }; p.drop(A2); await p.poll(); p.w.run("trUbTick()");
      ok(env + ":這邊按的平倉並解除做完了 → " + (mine ? "那個帳戶的草稿丟掉、講一句" : "正在改的別的帳戶,草稿留著"), p.S.ub === null && (mine ? clean(p.S) && p.bar() === GONE : p.S.edits.btc === 700), [p.S.ub, p.S.edits, p.bar()]); }
    { const p = page(env); p.type("700"); p.leave(); p.w.raw("okx__a3").unbind_after_close = { request_id: "r", venues: ["okx__a3"] }; await p.poll();
      ok(env + ":解除的是別的帳戶 → 儲存鈕照常", !p.save().disabled && p.bar().indexOf("unbindNoSave") < 0, p.bar()); }
    { const p = page(env, { hold: ["credentials_remove"] }); p.type("700"); p.leave(); p.w.run("trUbKeep")(p.S, A2); p.S.sig.cfg = null; p.paint(); const off = p.save().disabled; p.w.held[0].go({ ok: false, error: "x" }); await p.w.tick(); p.S.sig.cfg = null; p.paint();
      ok(env + ":直接解除(不平倉)在途 → 儲存鈕停用;沒成功就放開", off && !p.save().disabled, [off, p.save().disabled]); }
    { const p = page(env, { single: true, at: null }); p.type("700"); p.leave(); p.save().click(); const title = p.w.$("del-title").textContent; await p.press();
      ok(env + ":單帳戶照舊:標題不帶帳戶名,送 amounts", title === "tr.cf.titleFire" && J(p.amounts()) === J([{ amounts: { btc: 700, tw: 100000 } }]), [title, p.amounts()]); }
    { const p = page(env); p.type("700"); p.leave(); p.drop(A2); await p.poll(); const said = p.bar(); p.type("800"); const typing = p.bar(); p.leave(); p.save().click(); await p.press();
      ok(env + ":講過一句之後改現在這個帳戶 → 那句收掉,照常存到它", said === GONE && typing.indexOf("goneUnsaved") < 0 && p.amounts().length === 1 && p.amounts()[0].allocations.btc.binance === 800, [said, typing, p.amounts()]); }
  }
  { const p = page("cloud"); p.type("700"); p.leave(); p.w.st.cloud.epoch = 1; await p.poll(); p.w.st.cloud.epoch = 2; p.drop(A2); await p.poll();
    ok("雲端換了帳號 → 不拿上一個人的帳戶名講話", !p.S.poGone, p.S.poGone); }
  // ── 會不會送單看的是選到的那個帳戶,不是整台:標題旁「自動下單中」、草稿列「存了就會下單」、存金額框的標題 ──
  { const fs = require("fs"), po = fs.readFileSync(require("path").join(__dirname, "../shell/renderer/portfolio.js"), "utf8"), i = po.indexOf("function poPaint() {"), fn = po.slice(i, po.indexOf("\n}\n", i) + 2); const k = po.indexOf("function trPoIdleAmt(id) {"), idleFn = po.slice(k, po.indexOf("\n}\n", k) + 2);
    const PAUSED = { halted: true, source: "web" }, live = (p) => { p.w.run("(s) => { PO = { wired: true }; (0, eval); poPaintNow = eval('(' + s + ')'); }")(fn); p.w.run("(s) => { trPoIdleAmt = eval('(' + s + ')'); }")(idleFn); p.w.run("poPaintNow()"); return !p.w.$("po-live").hidden; };
    const see = (env, o, prep) => { const p = page(env, o); if (prep) prep(p); const l = live(p), will = p.w.run('trCfWillOrder("btc", null, {})'); p.type("700"); p.leave(); p.save().click(); const ti = p.w.$("del-title").textContent; return [l, will, /titleFire/.test(ti), /saveWarnHalted/.test(p.w.$("del-body").textContent)]; };
    for (const env of ["cloud", "local"]) {
      const halt = (id, h) => (p) => { p.w.raw(id).halt = h || PAUSED; };
      ok(env + ":選到的帳戶已暫停、別的帳戶在跑 → 不寫自動下單中,框是儲存金額、講減碼平倉照走", J(see(env, { at: A2 }, halt(A2))) === "[false,false,false,true]", see(env, { at: A2 }, halt(A2)));
      ok(env + ":…那個暫停連平倉都停 → 不講減碼平倉照走", J(see(env, { at: A2 }, halt(A2, Object.assign({ freeze: true }, PAUSED)))) === "[false,false,false,false]", see(env, { at: A2 }, halt(A2, Object.assign({ freeze: true }, PAUSED))));
      { const p = page(env, { at: A2 }); p.w.run("(on) => { trAcctIdle = () => on; }")(true); const l = live(p), idle = !p.w.$("po-idle").hidden, will = p.w.run('trCfWillOrder("btc", null, {})'); p.w.run("(on) => { trAcctIdle = () => on; }")(false);
        ok(env + ":選到的帳戶在帳戶表寫「沒有在下單」→ 標題旁照寫、不出「自動下單中」;存金額框照舊當會送單", J([l, idle, will, live(p), !p.w.$("po-idle").hidden]) === "[false,true,true,true,false]", [l, idle, will]); }
      ok(env + ":選到的帳戶在跑、別的帳戶暫停 → 照寫、儲存並下單", J(see(env, { at: "binance" }, halt(A2))) === "[true,true,true,false]" && J(see(env, { at: A2 }, halt("binance"))) === "[true,true,true,false]", see(env, { at: A2 }, halt("binance")));
      ok(env + ":選到的帳戶剛按啟動(指令在途)→ 算會送單", J(see(env, { at: A2 }, (p) => { halt(A2)(p); p.S.pendBy = { [A2]: { want: "running", until: T0 + 60000 } }; }).slice(0, 3)) === "[true,true,true]");
      ok(env + ":整台暫停 → 哪個帳戶都不算", J(see(env, { at: A2 }, (p) => { p.w.report.halt = PAUSED; }).slice(0, 3)) === "[false,false,false]");
      ok(env + ":單帳戶照舊:在跑 → 照寫;暫停 → 不寫", J(see(env, { single: true, at: null })) === "[true,true,true,false]" && J(see(env, { single: true, at: null }, (p) => { p.w.report.halt = PAUSED; }).slice(0, 3)) === "[false,false,false]", [see(env, { single: true, at: null })]);
      { // 原本那個帳戶是模擬、加開的是真錢(加開帳戶的 order 是 false,進不了 trVenueIds):記號照選到的那個帳戶寫
        const mode = (at) => { const p = page(env, { at }), r = p.w.report; r.venues.paper = r.venues.binance; delete r.venues.binance; r.trade_accounts[0].id = "paper"; Object.values(r.config.allocations).forEach((c) => { c.paper = c.binance; delete c.binance; }); r.account.venues.paper = r.account.venues.binance;
          r.venues[A2] = { credentials: true, pair: true, order: false, account: false }; r.config.exchanges = { btc: "paper", tw: "paper" }; live(p); p.S.sig.cfg = null; p.paint(); p.type("700"); p.leave(); p.save().click(); return [p.w.$("po-live").className, p.box().markKind]; };
        const got = [mode(A2), mode("paper")]; ok(env + ":模擬帳戶和加開的真錢帳戶並存 → 標題旁與存金額框的記號都照選到的那個帳戶寫(整份回報有一個真錢,雲端的框也不把模擬帳戶標成真錢)", J(got) === J([["mode real", "real"], ["mode paper", "paper"]]), got); }
      { // 沒有金額、帳上也沒有 Blave 的部位:沒有在下單,記號只寫「真錢」;有金額或帳上還有部位照寫整句。多帳戶只看選到的那個
        const say = (o, prep) => { const p = page(env, o); if (prep) prep(p); return [live(p), p.w.$("po-live").textContent, p.w.$("po-live").className]; }, FULL = [true, 'po.live{"mode":"tr.mode.real"}', "mode real"], ONLY = [true, "tr.mode.real", "mode real"], LED = { ts: T0 / 1000 - 60, ledger: { BTCUSDT: { size: 1, side: "long" } } };
        const zero = (p) => { Object.values(p.w.report.config.allocations || {}).forEach((c) => { c[A2] = 0; }); }, zeroOne = (p) => { Object.keys(p.w.report.config.amounts).forEach((n) => { p.w.report.config.amounts[n] = 0; }); };
        const got = [say({ at: A2 }), say({ at: A2 }, zero), say({ at: "binance" }, zero), say({ at: A2 }, (p) => { zero(p); p.w.raw(A2).last_reconcile = LED; }), say({ single: true, at: null }), say({ single: true, at: null }, zeroOne), say({ single: true, at: null }, (p) => { zeroOne(p); p.w.report.last_reconcile = LED; })];
        ok(env + ":沒設金額、帳上沒有部位 → 標題旁只寫「真錢」;別的帳戶沒設金額、帳上還有部位照寫整句(單帳戶同)", J(got) === J([FULL, ONLY, FULL, FULL, FULL, ONLY, FULL]), got); }
      { const p = page(env), had = () => p.S.sig.cfg, a = had(); p.w.raw(A2).halt = PAUSED; p.paint(); ok(env + ":帳戶暫停後金額表會重畫(草稿列那一句跟著換)", had() !== a); }
    } }
  // ── 回報沒帶帳戶清單(P2-1),從已存的金額也推不出正在看的 okx__a2 ──
  const derive = (p) => { const r = p.w.report, ta = r.trade_accounts, al = JSON.parse(J(r.config.allocations)); p.back = () => { r.trade_accounts = ta; r.config.allocations = al; }; delete r.trade_accounts; Object.values(r.config.allocations).forEach((c) => { delete c[A2]; }); };
  for (const env of ["cloud", "local"]) {
    { const p = page(env); p.type("700"); p.leave(); derive(p); await p.poll(); const off = p.save().disabled, before = p.bar(); p.save().click(); const box = !!p.box(); if (box) await p.press(); const after = p.bar(), said = p.said.slice(); await p.poll(); const still = p.bar();
      ok(env + ":清單讀不到、有草稿 → 沒按之前不多講;按了儲存才講,不送,草稿留著", !off && !/changedSave|unread/.test(before) && !box && p.amounts().length === 0 && p.S.edits.btc === 700 && after.startsWith("macct.changedSave") && still.startsWith("macct.changedSave") && said.filter((x) => x === "macct.changedSave").length === 1, [off, before, box, p.amounts(), after, still, said]);
      p.back(); await p.poll(); const gone = p.bar(); ok(env + ":…清單讀回來 → 那一句收掉", !/changedSave/.test(gone) && p.S.save == null && p.S.edits.btc === 700, [gone, p.S.save]); p.save().click(); await p.press(); const al = p.amounts()[0];
      ok(env + ":…清單讀回來 → 草稿還在原本那個帳戶,照常存到它", !!al && al.allocations.btc[A2] === 700 && al.allocations.btc.binance === 500, p.amounts()); }
    // 畫面留在原本那個帳戶:帳戶名、金額、接著打的字都是它的(以前退到清單第一個:掛著別的帳戶的名字打字,存進這一個)
    const trig = (p) => { p.w.run("trPaintAcctTrig()"); return p.w.$("tr-acct-trig").textContent; };
    { const p = page(env); await p.poll(); derive(p); await p.poll(); const seen = [trig(p), p.cell().value, p.bar()], pos = p.w.$("po-cfg").all().filter((x) => x.cls.has("pos")).map((x) => x.textContent); p.type("800"); p.leave(); p.save().click(); const none = !p.box(); p.back(); await p.poll(); const back = [trig(p), p.cell().value]; p.save().click(); const title = p.w.$("del-title").textContent; await p.press(); const al = p.amounts()[0];
      ok(env + ":清單讀不到、沒有草稿 → 不跳帳戶,金額照上一次的、部位寫「—」、不多講;接著打的存到同一個帳戶", J(seen) === J([A2, "200", ""]) && pos.length > 0 && pos.every((x) => x === "—") && none && J(back) === J([A2, "800"]) && /okx__a2/.test(title) && !!al && al.allocations.btc[A2] === 800 && al.allocations.btc.binance === 500, [seen, pos, none, back, title, al]); }
    { const p = page(env); p.type("700"); p.leave(); derive(p); await p.poll(); p.cells("revert").click(); const v = p.cell().value; p.type("800"); p.leave(); const at = trig(p); p.back(); await p.poll(); p.save().click(); await p.press(); const al = p.amounts()[0];
      ok(env + ":…按還原 → 回到上一次的金額、還是同一個帳戶;之後改的存到畫面上那個", v === "200" && at === A2 && !!al && al.allocations.btc[A2] === 800 && al.allocations.btc.binance === 500, [v, at, p.amounts()]); }
    for (const to of ["binance", "okx__a3"]) { const p = page(env); p.type("700"); p.leave(); derive(p); await p.poll(); p.w.run("trSetScope")(to); const q = p.box() && p.box().title, kept = p.S.edits.btc; await p.press(); const cleared = J(p.S.edits); p.back(); await p.poll();
      ok(env + ":清單讀不到、有草稿時換到 " + to + " → 先問、名字是原本那個;答應才丟,清單回來也留在換過去的", q === 'macct.switchTitle{"name":"okx__a2"}' && kept === 700 && cleared === "{}" && p.w.run("trPoAcctHere()") === to, [q, kept, cleared, p.w.run("trPoAcctHere()")]); }
    { // 回報整份沒帶帳戶清單:選著的帳戶本來就在,會不會下單照整機;清單在、但還沒有剛新增的那個 → 不會
      const on = async (at, fresh, prep) => { const p = page(env); await p.poll(); if (prep) prep(p); if (at) { p.S.poAcct = at; p.S.poNew = fresh ? at : null; p.S.poSeen = null; } await p.poll(); return p.w.run("trPoFires()"); };
      const got = [await on(null, false, null), await on(null, false, derive), await on("okx__a9", true, null), await on("okx__a9", true, derive)];
      ok(env + ":清單讀不到 → 會不會下單照整機寫;只有剛新增、清單裡還沒有的帳戶當還沒連上", J(got) === "[true,true,false,true]", got); }
    { const p = page(env); p.type("700"); p.leave(); derive(p); await p.poll(); p.back(); p.drop(A2); await p.poll();
      ok(env + ":清單讀回來、帳戶真的不在了 → 照舊丟草稿、講一句", clean(p.S) && p.bar() === GONE && p.w.run("trPoAcctHere()") === "binance", [p.S.edits, p.bar()]); }
    { const p = page(env, { a2: 0 }); p.type("700"); p.leave(); p.save().click(); derive(p); await p.box().choices.find((x) => x.id === "wait").onOk(); await p.w.tick();
      ok(env + ":「儲存並啟動」框開著時清單讀不到 → 不送,不說帳戶不在了,草稿留著", p.w.sent.length === 0 && !p.box() && p.S.edits.btc === 700 && p.bar().startsWith("macct.changedSave") && !/rej\.gone/.test(J([p.S.acctErrs, p.S.alertText])), [p.w.sent, p.S.edits, p.bar(), p.S.acctErrs]); }
    // 框被擋下:「下一輪…有單就送」跟「沒有儲存」相反,收掉;改了什麼留著;清單回來再放出來
    { const p = page(env); p.w.report.states = {}; p.type("700"); p.leave(); p.save().click(); const note = () => p.w.$("del-body").all().filter((x) => x.cls.has("cf-note")).map((x) => [x.textContent, x.hidden]), n0 = note(); derive(p); await p.poll(); const n1 = note(), said = p.w.$("del-body").textContent.includes("macct.changedBox"), rows = p.w.$("del-body").all().some((x) => x.cls.has("cf-row") && !x.hidden); p.back(); await p.poll(); const n2 = note();
      ok(env + ":框被擋下 → 「下一輪…有單就送」那類說明收掉、改了什麼留著;清單回來放回去", n0.some((x) => x[0] === "tr.cf.nextRound" && !x[1]) && n1.length === n0.length && n1.every((x) => x[1]) && said && rows && n2.every((x) => !x[1]) && !p.w.$("del-ok").disabled, [n0, n1, said, rows, n2]);
      p.drop(A2); await p.poll(); const n3 = note();
      ok(env + ":…帳戶解除了也收掉", n3.length > 0 && n3.every((x) => x[1]) && p.w.$("del-body").textContent.includes(GONE), n3); }
    { const p = page(env); derive(p); await p.poll(); p.S.edits = { btc: 700 }; p.w.run("trCfOpen({ names: trNames(), stored: trBase(), acct: trPoAcctHere(), opener: null, onCancel: () => { __S.edits = {}; } })");
      ok(env + ":…套用金額那條也不開框、不送,寫進去的草稿放回去", !p.box() && p.amounts().length === 0 && J(p.S.edits) === "{}", [!!p.box(), p.S.edits]); }
    { const p = page(env, { at: null }); p.drop("binance"); await p.poll(); p.type("700"); p.leave(); p.w.report.trade_accounts.unshift(Object.assign({}, p.w.raw(A2), { id: "binance", name: "binance" })); await p.poll(); p.save().click(); await p.press(); const al = p.amounts()[0];
      ok(env + ":沒選過帳戶、別處新增了排在前面的帳戶 → 表留在正在看的那個,存到它", !!al && al.allocations.btc[A2] === 700 && al.allocations.btc.binance !== 700, p.amounts()); }
    { const p = page(env); p.type("700"); p.leave(); p.w.run("trCfOpen({ names: trNames(), stored: trBase(), opener: null })"); const box = !!p.box(); if (box) await p.press();
      const s = page(env, { single: true, at: null }); s.type("700"); s.leave(); s.w.run("trCfOpen({ names: trNames(), stored: trBase(), opener: null })");
      ok(env + ":策略組合頁、多帳戶,沒說是哪個帳戶 → 不開框、不送;單帳戶照開", !box && p.amounts().length === 0 && !!s.box(), [box, p.amounts(), !!s.box()]); }
  }
  // ── 那一句講幾次、什麼時候收掉(設計師定稿)──
  const count = (p, x) => p.said.filter((y) => y === x).length, lost = async (env) => { const p = page(env); p.type("700"); p.leave(); p.drop(A2); return p; };
  for (const env of ["cloud", "local"]) {
    { const p = await lost(env); await p.poll(); await p.poll(); p.S.sig.cfg = null; p.paint();
      ok(env + ":帳戶不見的那一句畫出來時念一次,重畫不再念", p.bar() === GONE && count(p, GONE) === 1, [p.bar(), p.said]); }
    { const p = page(env); p.type("700"); p.leave(); p.save().click(); p.drop(A2); await p.poll(); const al = p.w.$("del-body").all().filter((x) => x.attrs.role === "alert" && x.textContent === GONE).length; await p.poll(); p.w.run("delClose()"); await p.poll();
      ok(env + ":框開著時不見 → 只有框內那條 alert 講一次:讀屏不另外念,關框後儲存列沒有", al === 1 && count(p, GONE) === 0 && p.bar() === "" && p.S.poGone === null, [al, p.said, p.bar()]); }
    { const p = page(env); p.type("700"); p.leave(); p.save().click(); p.drop(A2); await p.press(); await p.poll();
      ok(env + ":框內沒講過(輪詢還沒到就按)→ 儲存列留著那一句,念一次", p.bar() === GONE && count(p, GONE) === 1, [p.bar(), p.said]); }
    { const p = page(env); p.type("700"); p.leave(); p.S.view = "tr"; p.drop(A2); await p.poll(); const quiet = count(p, GONE); p.w.run("trPoLeft")(p.S); p.S.view = "po"; p.S.sig.cfg = null; p.paint();
      ok(env + ":人在別頁時不念、也不會先被清掉;進來畫出來才念", quiet === 0 && p.bar() === GONE && count(p, GONE) === 1, [quiet, p.bar(), p.said]); }
    { const p = await lost(env); p.w.report.config.exchanges = { btc: "", tw: "" }; await p.poll(); const before = p.bar(); p.w.run("trPoLeft")(p.S); p.paint();
      ok(env + ":念過之後離開策略組合頁再回來 → 那一句收掉,不再擋住儲存列其他鈕", before === GONE && p.S.poGone === null && p.bar() !== GONE, [before, p.bar()]); }
    { const p = page(env); p.type("700"); p.leave(); p.w.raw(A2).unbind_after_close = { request_id: "r", venues: [A2] }; await p.poll(); p.S.sig.cfg = null; p.paint(); const W = 'macct.unbindNoSave{"name":"okx__a2"}', id = p.save().attrs["aria-describedby"], el = p.w.$("po-cfg").all().find((x) => x.id === id);
      p.S.save = "failed"; p.S.saveErr = "ERR"; p.S.sig.cfg = null; p.paint(); const first = p.bar(); p.w.raw(A2).unbind_after_close.held = true; await p.poll();
      ok(env + ":正在解除的那一句:念一次、停用的〔儲存〕指到它、排在上一次的失敗之前;沒解成就還原", count(p, W) === 1 && !!el && el.textContent === W && first.startsWith(W) && !p.save().attrs["aria-describedby"] && p.bar().startsWith("ERR"), [p.said, id, first, p.bar()]); }
    { const p = page(env); p.type("700"); p.leave(); p.save().click(); derive(p); await p.poll(); const off = p.w.$("del-ok").disabled, txt = p.w.$("del-body").textContent; p.back(); await p.poll(); const on = !p.w.$("del-ok").disabled, gone = !p.w.$("del-body").textContent.includes("changedBox"); await p.press(); const al = p.amounts()[0];
      ok(env + ":框開著時清單讀不到 → 框內講關掉再試、主鈕停用;清單回來就收掉、放開,照常存到它", off && txt.includes("macct.changedBox") && on && gone && !!al && al.allocations.btc[A2] === 700, [off, txt, on, gone, p.amounts()]); }
    { const p = page(env); p.type("700"); p.leave(); p.save().click(); derive(p); await p.poll(); p.back(); p.drop(A2); await p.poll(); const n = p.w.$("del-body").all().filter((x) => x.attrs.role === "alert").map((x) => x.textContent); p.w.run("delClose()"); await p.poll();
      ok(env + ":…清單回來發現真的解除了 → 框內換成解除那一句,主鈕照樣停用,儲存列不再講", J(n) === J([GONE]) && p.w.$("del-ok").disabled && p.bar() === "" && clean(p.S), [n, p.bar(), p.S.edits]); }
  }
  { const po = require("fs").readFileSync(require("path").join(__dirname, "../shell/renderer/portfolio.js"), "utf8"), tr = require("./_macct_world.js").src;
    ok("離開策略組合頁的兩條路(從別頁回來、切換視角)都接 trPoLeft", /if \(!\(S\.open && S\.view === "po"\)\) trPoLeft\(S\);[^\n]*\n\s*if \(S\.env === "local"\) await stratSelect/.test(po) && /trPoLeft\(TR\); ENV\.cur = env;/.test(tr));
    ok("優化〔套用金額〕帶著是哪個帳戶", /source: "optimize", fxConv: mpsConvAny\(d\), acct: trPoAcctHere\(\),/.test(po)); }
  // ── 雲端沒經過登出就換成另一個人(P2-2):帳戶編號一樣也不送 ──
  const SIGNIN = "macct.signinChanged";
  const swap = (p) => { p.w.st.cloud.epoch = 2; };
  for (const single of [true, false]) {
    const tag = single ? "(單帳戶)" : "(多帳戶)", open = async (o) => { const p = page("cloud", Object.assign({ single, at: single ? null : A2 }, o)); p.w.st.cloud.epoch = 1; await p.poll(); return p; };
    { const p = await open(); p.type("700"); p.leave(); swap(p); await p.poll(); const v = p.cell().value, dirty = !!p.save() && p.bar() !== "";
      ok("雲端換人" + tag + ":只有草稿 → 清掉,表照新的這個人畫(上一個人選的帳戶不沿用,從第一個開始)", clean(p.S) && J(p.S.bad) === "{}" && v === "500" && !dirty, [p.S.edits, p.S.raw, v, p.bar()]); }
    { const p = await open(); p.type("700"); swap(p); await p.poll(); const v = p.cell().value; p.leave();
      ok("雲端換人" + tag + ":游標還在格子裡 → 也清掉,離開那一格不會寫回來", clean(p.S) && v === "500", [p.S.edits, p.S.raw, v]); }
    { const p = await open(); p.type("7x"); p.leave(); const bad = J(p.S.bad); swap(p); await p.poll();
      ok("雲端換人" + tag + ":上一個人打壞的那一格不留", bad !== "{}" && J(p.S.bad) === "{}" && clean(p.S), [bad, p.S.bad, p.S.raw]); }
    for (const polled of [false, true]) { const p = await open(); p.type("700"); p.leave(); p.save().click(); const had = !!p.box(); swap(p); if (polled) await p.poll(); const off = p.w.$("del-ok").disabled, said = p.w.$("del-body").textContent.includes(SIGNIN); const b = p.box(); p.w.run("delClose()"); await b.onOk(); await p.w.tick(); const bar = p.bar(); await p.poll();
      ok("雲端換人" + tag + ":框開著" + (polled ? ",輪詢到了 → 框裡講一句、主鈕停用;硬按也不送" : ",輪詢還沒到就按確定 → 不送、講一句、下一輪還在"), had && (!polled || (off && said)) && p.amounts().length === 0 && clean(p.S) && bar === (polled ? "" : SIGNIN) && p.bar() === bar, [had, off, said, p.amounts(), p.S.edits, bar, p.bar()]); }
    { const p = await open(); p.type("700"); p.leave(); const sv = p.save(); swap(p); sv.click(); await p.w.tick();
      ok("雲端換人" + tag + ":舊表還沒重畫就按儲存 → 不開框、不送", !p.box() && p.amounts().length === 0 && clean(p.S), [!!p.box(), p.amounts(), p.S.edits]); }
    { const p = await open(); p.type("700"); p.leave(); const sv = p.save(); swap(p); await p.poll(); sv.click(); await p.w.tick(); if (p.box()) await p.press();
      ok("雲端換人" + tag + ":輪詢過了才按到舊表的儲存(草稿已清、看起來沒改動)→ 不會不開框就把上一個人的整欄存過去", p.amounts().length === 0, p.amounts()); }
    { const p = await open(); p.type("700"); p.leave(); await p.poll(); p.save().click(); await p.press();
      ok("雲端沒換人" + tag + " → 照常送", p.amounts().length === 1, p.amounts()); }
  }
  // 「儲存並啟動」(trSaveAcctStart):每一次送之前都比,存完也不啟動別人的主機
  { const go = async (hold) => { const p = page("cloud", { a2: 0, hold }); p.w.st.cloud.epoch = 1; await p.poll(); p.type("700"); p.leave(); p.save().click(); return p; }, pick = (p, id) => p.box().choices.find((x) => x.id === id);
    for (const polled of [false, true]) { const p = await go(); swap(p); const c = pick(p, "wait"); if (polled) await p.poll(); await c.onOk(); await p.w.tick();
      ok("雲端換人:「儲存並啟動」框開著" + (polled ? "、輪詢到了" : "") + " → 按下不存、不啟動,收框講一句", p.w.sent.length === 0 && !p.box() && clean(p.S) && p.bar() === SIGNIN, [p.w.sent, !!p.box(), p.S.edits, p.bar()]); }
    { const p = await go(["amounts"]); p.box().choices.find((x) => x.id !== "wait").onOk(); await p.w.tick(); const n = p.amounts().length; swap(p); p.w.held[0].go(); await p.w.tick();
      ok("雲端換人:存金額在途時換的 → 存完不送啟動", n === 1 && p.w.sent.every((x) => x[0] === "amounts"), p.w.sent.map((x) => x[0])); }
    { const p = await go(["amounts"]); p.box().choices.find((x) => x.id !== "wait").onOk(); await p.w.tick(); p.w.held[0].go(); await p.w.tick();
      ok("…沒換人 → 存完照常送啟動", p.w.sent.some((x) => x[0] === "resume"), p.w.sent.map((x) => x[0])); } }
  // ── 同一個人換了主機(加入、離開團隊;epoch 不變):帳戶編號、策略名一樣,也不能把上一台的金額存過去 ──
  { const TEAM = { role: "member", owner_uid: 5, owner_name: "X", team_config_version: "ab" }, MOVED = "own.hostSave";
    const toTeam = (p, single) => { const c = p.w.report.config; p.w.st.cloud.team_host = TEAM; Object.assign(c, single ? { amounts: { btc: 3000, tw: 40000 } } : { amounts: { btc: 3000, tw: 40000 }, allocations: { btc: { binance: 3000, [A2]: 1000, okx__a3: 0 }, tw: { binance: 40000, [A2]: 0, okx__a3: 0 } } }); };
    const open = async (o) => { const p = page("cloud", o); p.w.st.cloud.epoch = 1; p.w.st.cloud.code = "OK"; await p.poll(); p.type("700"); p.leave(); return p; };
    for (const single of [true, false]) { const o = { single, at: single ? null : "binance" }, tag = single ? "(單帳戶)" : "(多帳戶)";
      { const p = await open(o); toTeam(p, single); await p.poll();
        ok("換主機" + tag + ":只有草稿 → 清掉,表照新的這台畫", clean(p.S) && p.cell().value === "3,000" && p.bar() === "", [p.S.edits, p.cell().value, p.bar()]); }
      for (const polled of [false, true]) { const p = await open(o); p.save().click(); toTeam(p, single); if (polled) await p.poll(); const off = p.w.$("del-ok").disabled, said = p.w.$("del-body").textContent.includes(MOVED); const b = p.box(); p.w.run("delClose()"); await b.onOk(); await p.w.tick();
        ok("換主機" + tag + ":存金額框開著" + (polled ? "、輪詢過 → 框裡講、主鈕停用,硬按也不送" : "、還沒輪詢就按 → 不送、儲存列講一句"), p.amounts().length === 0 && clean(p.S) && (polled ? off && said : p.bar() === MOVED), [off, said, p.amounts(), p.bar()]); }
      { const p = await open(o); toTeam(p, single); await p.poll(); p.type("3100"); p.leave(); p.save().click(); await p.press(); const a = p.amounts()[0];
        ok("換主機" + tag + ":換完才改 → 照常送,帶著新的那台", !!a && (single ? a.amounts.btc : a.allocations.btc.binance) === 3100 && p.w.sent[0][5] === "1|u5", p.w.sent); } }
    for (const polled of [false, true]) { const p = page("cloud", { a2: 0 }); p.w.st.cloud.epoch = 1; await p.poll(); p.type("700"); p.leave(); p.save().click(); const c = p.box().choices.find((x) => x.id !== "wait"); toTeam(p); if (polled) await p.poll(); await c.onOk(); await p.w.tick();
      ok("換主機:「儲存並啟動」框開著" + (polled ? "、輪詢過" : "") + " → 不存、不啟動,收框、儲存列講一句", p.w.sent.length === 0 && !p.box() && clean(p.S) && p.bar() === MOVED, [p.w.sent, !!p.box(), p.bar()]); }
    // 畫面還不知道、主行程先看到換了
    for (const start of [false, true]) { const p = page("cloud", { a2: start ? 0 : 200, hold: ["amounts"] }); p.w.st.cloud.epoch = 1; await p.poll(); p.type("700"); p.leave(); p.save().click(); if (start) p.box().choices.find((x) => x.id !== "wait").onOk(); else p.press(); await p.w.tick(); swap(p); p.w.held[0].go({ ok: false, error: "OWNER_CHANGED", kind: "undelivered" }); await p.w.tick(); const now = p.bar(); await p.poll();
      ok("主行程沒送" + (start ? "(儲存並啟動)" : "") + " → 不啟動、草稿丟掉、儲存列講一句,下一輪還在", p.w.sent.length === 1 && p.w.sent[0][5] === 1 && now === SIGNIN && p.bar() === SIGNIN && clean(p.S) && !p.box() && p.S.save === null, [p.w.sent, now, p.bar(), p.S.save]); } }
  // ── 存 A 還在等回覆時切到 B:A 的結果不動 B 的字與儲存列(P3-1)──
  for (const env of ["cloud", "local"]) for (const how of ["ok", "rejected", "start"]) { const p = page(env, { hold: ["amounts"], a2: how === "start" ? 0 : 200 }); p.w.st.cloud.epoch = 1; await p.poll(); p.type("700"); p.leave(); p.save().click();
    if (how === "start") { p.box().choices.find((x) => x.id === "wait").onOk(); await p.w.tick(); p.w.run("delClose()"); } else { p.press(); await p.w.tick(); }
    p.w.run("trSetScope")("binance"); if (p.box()) await p.press(); p.S.view = "po"; await p.poll(); p.type("800"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null);
    p.w.held[0].go(how === "rejected" ? { ok: false, error: "RuntimeError: nope", kind: "rejected" } : undefined); await p.w.tick(); await p.poll(); const e = (p.S.acctErrs || {})[A2], bar = p.bar();
    ok(env + ":存 A 等回覆時切到 B 打字,A " + { ok: "成功", rejected: "被拒", start: "儲存並啟動成功" }[how] + " → B 的字留著,B 的儲存列不出現 A 的結果" + (how === "rejected" ? ",原因寫在 A 那一列" : ""),
      p.S.edits.btc === 800 && p.cell().value === "800" && p.S.save !== "failed" && p.S.save !== "saved" && !/err|nope|Rejected|tr\.saved/.test(bar) && (how === "rejected" ? !!e && !!e.text : !e), [p.S.edits, p.S.save, bar, e]); }
  { const p = page("cloud", { hold: ["amounts"] }); p.type("700"); p.leave(); p.save().click(); p.press(); await p.w.tick(); p.w.held[0].go({ ok: false, error: "RuntimeError: nope", kind: "rejected" }); await p.w.tick();
    ok("沒切帳戶 → 失敗照舊寫在儲存列,草稿留著", p.S.save === "failed" && p.S.edits.btc === 700 && !(p.S.acctErrs || {})[A2], [p.S.save, p.S.edits]); }
  // ── 結果不明的那一筆,帳戶解除後不擋別的帳戶(P3-2),也不重送 ──
  for (const seen of ["okx__a2", "binance"]) { const p = page("cloud", { hold: ["amounts"] }); p.type("700"); p.leave(); p.save().click(); p.press(); await p.w.tick(); const mid = p.w.run("trAllocBusy")(p.S, "binance", T0);
    p.w.run("(id) => { TR.poAcct = id; TR.poSeen = null; }")(seen); p.drop(A2); await p.poll(); const flying = p.w.run("trAllocBusy")(p.S, "binance", T0);
    p.w.held[0].go({ ok: false, error: "UNKNOWN_RESULT", kind: "unknown", requestId: "RID-A" }); await p.w.tick(); await p.poll(); const n = p.w.sent.length;
    p.w.run("(id) => { TR.poAcct = id; TR.poSeen = null; TR.edits = {}; TR.save = null; TR.sig.cfg = null; }")("binance"); p.paint(); p.type("800"); p.leave(); p.save().click(); p.press(); await p.w.tick(); const s = p.w.sent.slice(n);
    ok("存給 A 結果不明、A 解除(當時看的是 " + seen + ")→ 在途時照擋;有結果後存 B 不擋,只送 B 那一份、不沿用 A 的編號", mid === A2 && flying === A2 && n === 1 && s.length === 1 && s[0][1].allocations.btc.binance === 800 && !J(s[0][1]).includes(A2) && s[0][2] !== "RID-A", [mid, flying, n, s, p.bar()]); }
  { const p = page("cloud", { hold: ["amounts"] }); p.type("700"); p.leave(); p.save().click(); p.press(); await p.w.tick(); p.w.held[0].go({ ok: false, error: "UNKNOWN_RESULT", kind: "unknown", requestId: "RID-A" }); await p.w.tick();
    ok("…A 還在 → 照舊擋存別的帳戶", p.w.run("trAllocBusy")(p.S, "binance", T0) === A2); }
  // ── 正在存 A 時看 B:「儲存中」只畫在 A;A 沒落地前不准存 B(底稿是回報,會把 A 寫回舊值)──
  const goto = async (p, id) => { p.w.run("trSetScope")(id); if (p.box()) await p.press(); p.S.view = "po"; p.S.sig.cfg = null; await p.poll(); p.paint(); };
  const BUSY = 'macct.allocPending{"name":"okx__a2"}', land = (p, v) => { p.w.report.config.allocations.btc[A2] = v; };
  for (const env of ["cloud", "local"]) for (const how of ["儲存", "儲存並啟動"]) { const start = how !== "儲存", p = page(env, { hold: ["amounts"], a2: start ? 0 : 200 }); p.type("700"); p.leave(); p.save().click();
    if (start) { p.box().choices.find((x) => x.id === "wait").onOk(); await p.w.tick(); p.w.run("delClose()"); } else { p.press(); await p.w.tick(); }
    const a0 = p.bar(); await goto(p, "binance"); const b0 = p.bar(); p.type("800"); p.leave(); const b1 = p.bar(), dis = p.cell().disabled || p.cell().readOnly; p.save().click(); await p.press(); const n = p.amounts().length, b2 = p.bar(); p.w.run("(i) => { document.activeElement = i; }")(null);
    ok(env + ":" + how + " A 還沒回來,切到 B → B 沒有「儲存中」、照樣能打字;按儲存不送,講 A 的金額還在套用", (start || a0 === "tr.saving") && b0 === "" && !/tr\.saving/.test(b1) && !dis && n === 1 && b2.startsWith(BUSY) && p.S.edits.btc === 800, [a0, b0, b1, dis, n, b2]);
    if (!start) { await goto(p, A2); const back = p.bar(); ok(env + ":…切回 A 還沒存完 → 照樣「儲存中」,沒有鈕", back === "tr.saving" && !p.save(), back); await goto(p, "binance"); p.type("800"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); }
    p.w.held[0].go(); await p.w.tick(); if (p.w.$("del-scrim").hidden === false) p.w.run("delClose()"); p.S.view = "po"; p.S.sig.cfg = null; p.paint(); const b3 = p.bar(); p.save().click(); await p.press(); const m = p.amounts().length;
    ok(env + ":…A 回來了、回報還是舊的 → B 不出「已儲存」,存 B 照擋(不會把 A 寫回去)", !/tr\.saved/.test(b3) && m === 1 && p.bar().startsWith(BUSY), [b3, m, p.bar()]);
    land(p, 700); await p.poll(); p.S.sig.cfg = null; p.paint(); p.save().click(); p.press(); await p.w.tick(); const al = p.amounts()[1];
    ok(env + ":…回報帶到 A 的新金額 → B 存得了,而且帶著 A 的 700", !!al && al.allocations.btc.binance === 800 && al.allocations.btc[A2] === 700, p.amounts()); }
  { const p = page("local", { hold: ["amounts"] }); p.type("700"); p.leave(); p.save().click(); p.press(); await p.w.tick(); p.w.held[0].go({ ok: false, error: "RuntimeError: nope" }); await p.w.tick(); const no = p.w.run("trAllocBusy")(p.S, "binance", p.w.now());
    p.type("710"); p.leave(); p.save().click(); p.press(); await p.w.tick(); p.w.held[1].go(); await p.w.tick(); p.S.save = null; p.type("720"); p.leave(); p.save().click(); p.press(); await p.w.tick(); p.w.held[2].go(); await p.w.tick();
    const busy = () => p.w.run("trAllocBusy")(p.S, "binance", p.w.now()), old = busy(); land(p, 710); const mid = busy(); land(p, 720); const now = busy();
    ok("local:被拒的不擋別的帳戶;同一個帳戶連存兩次,回報走到第一次的值還不算落地,第二次的值到了才放", no === null && old === A2 && mid === A2 && now === null, [no, old, mid, now]);
    land(p, 5); ok("local:…別處改成第三個值 → 放開;一直沒動靜,6 分鐘後放開", busy() === null && (land(p, 200), busy() === A2) && (p.w.adv(6 * 60000 + 1), busy() === null)); }
  // ── 雲端同一個帳戶(同一張單帳戶表)連存兩次:回報走到第一次的值是在路上,不是別處改的;到第二次的值才放 ──
  for (const single of [false, true]) for (const late of [false, true]) { const p = page("cloud", { single, hold: ["amounts"], at: single ? null : undefined }), put = (v) => { if (single) p.w.report.config.amounts.btc = v; else land(p, v); };
    const save = async (v, i) => { p.type(String(v)); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); p.press(); await p.w.tick(); p.w.held[i].go(); await p.w.tick(); };
    p.w.st.cloud.epoch = 1; await p.poll(); await save(700, 0); if (late) { p.w.adv(31000); await p.poll(); } const na = !!p.S.notApplied; await save(720, 1);
    const seen = async (v) => { put(v); await p.poll(); return [p.S.sent && p.S.sent.btc, single ? null : p.w.run("trAllocBusy")(p.S, "binance", p.w.now())]; };
    const a = await seen(single ? 500 : 200), b = await seen(700), c = await seen(720), want = [720, single ? null : A2];
    ok("cloud" + (single ? "(單帳戶)" : "") + ":同一個帳戶連存兩次" + (late ? "(第一次已經等過 30 秒)" : "") + ",回報走到第一次的值還不放,第二次的值到了才放", na === late && p.amounts().length === 2 && J(a) === J(want) && J(b) === J(want) && J(c) === J([null, null]), [na, p.amounts().length, a, b, c]); }
  { const p = page("cloud", { hold: ["amounts"] }); p.w.st.cloud.epoch = 1; await p.poll(); for (const [i, v] of [700, 720].entries()) { p.type(String(v)); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); p.press(); await p.w.tick(); p.w.held[i].go(); await p.w.tick(); if (!i) { land(p, 700); p.w.adv(40000); p.w.st.cloud.reported_at = p.w.now() / 1000; await p.poll(); } }
    const prior = p.S.sentBefore.length; land(p, 5); await p.poll(); ok("cloud:…第一次已經落地就不記它;別處改成第三個值 → 馬上放開,不講主機還沒套用", prior === 1 && p.S.sent === null && !p.S.notApplied, [prior, p.S.sent, p.S.notApplied]); }
  { const p = page("local", { single: true, at: null, hold: ["amounts"] }); p.type("700"); p.leave(); p.save().click(); p.press(); await p.w.tick(); const a = p.bar(); p.w.held[0].go(); await p.w.tick();
    ok("單帳戶照舊:儲存中 → 已儲存", a === "tr.saving" && p.bar() === "tr.saved", [a, p.bar()]); }
  // ── 存完、回報還沒跟上時再存:不可以把剛存的寫回去(稽核 host-guard P2-2、P2-3)。之後存的是同一張表的 tw(單帳戶、同一個帳戶)或別的帳戶 ──
  const K = async (o) => { const p = page(o.env, Object.assign({ hold: ["amounts"], at: o.single ? null : undefined }, o)); let n = 0; p.w.st.cloud.epoch = 1; await p.poll();
    const blur = () => p.w.run("(i) => { document.activeElement = i; }")(null), rep = async (v) => { if (o.single) p.w.report.config = Object.assign({}, p.w.report.config, { amounts: Object.assign({}, p.w.report.config.amounts, { btc: v }) }); else land(p, v); await p.poll(); };
    const save = async (v, how, name) => { p.S.save = null; p.S.sig.cfg = null; p.paint(); p.type(String(v), name); p.leave(); blur(); p.save().click(); p.press(); await p.w.tick(); const h = p.w.held[n++]; if (!h) return null; h.go(how); await p.w.tick(); return h.args; };
    return { p, rep, save, blur, btc: (a) => a && (o.single ? a.amounts.btc : a.allocations.btc[A2]), busy: () => p.w.run("trAllocBusy")(p.S, "binance", p.w.now()) }; };
  const UNK = { ok: false, error: "UNKNOWN_RESULT", kind: "unknown", requestId: "R" }, NO = { ok: false, error: "RuntimeError: nope", kind: "rejected" };
  for (const env of ["cloud", "local"]) for (const single of [true, false]) { const T = env + (single ? "(單帳戶)" : "(多帳戶)"), was = single ? 500 : 200;
    { const k = await K({ env, single }); await k.save(700); const a = await k.save(123, undefined, "tw");
      ok(T + ":存好 btc 700、回報還是舊的,接著存 tw → btc 帶 700,不寫回舊值", k.btc(a) === 700, a); }
    { const k = await K({ env, single }); await k.save(7000); await k.save(was); await k.rep(was); const b0 = k.busy(); await k.rep(7000); const b1 = k.busy(), shown = k.p.cell().value, a = await k.save(123, undefined, "tw");
      ok(T + ":打錯存成 7000、馬上改回原值,之後才來 7000 那份回報 → 表上是改回的值,存 tw 帶的也是它,別的帳戶先擋", k.btc(a) === was && shown.replace(/,/g, "") === String(was) && (single || (b0 === null && b1 === A2)), [b0, b1, shown, a]); }
    { const k = await K({ env, single }); await k.save(700, UNK); await k.save(720); await k.rep(700); const b = k.busy(), a = await k.save(123, undefined, "tw");
      ok(T + ":第一筆結果不明、第二筆成功,回報走到第一筆 → 還是當成路上,底稿是第二筆", k.btc(a) === 720 && (single || b === A2), [b, a]); }
    if (!single) { const k = await K({ env }); await k.save(700); await k.save(720, NO); const b = k.busy(); await k.rep(700); const c = k.busy(); ok(T + ":第一筆成功、第二筆被拒,回報還沒走到第一筆 → 別的帳戶照擋,走到才放", b === A2 && c === null, [b, c]);
      const q = await K({ env }); await q.save(700, UNK); await q.save(720, NO); const d = q.busy(); await q.rep(700); ok(T + ":第一筆結果不明、第二筆被拒 → 一樣照擋,走到才放", d === A2 && q.busy() === null, [d, q.busy()]); }
    { const k = await K({ env, single }), p = k.p; await k.save(700); await k.rep(700); p.w.adv(40000); if (env === "cloud") p.w.st.cloud.reported_at = p.w.now() / 1000; else p.w.report.daemon.heartbeat_at = p.w.now() / 1000; await p.poll(); await k.rep(was); p.S.save = null; p.S.sig.cfg = null; p.paint(); const v = p.cell().value, a = await k.save(123, undefined, "tw");
      ok(T + ":已經落地之後,別處又改回舊值 → 照別處改的,不拿存過的那份蓋掉", v === String(was) && k.btc(a) === was, [v, a]); }
    { const k = await K({ env, single }), p = k.p; p.type("123", "tw"); await k.rep(300); const stale = p.cell().value; p.cell("tw").blur(); p.save().click(); const b = p.box(); await (p.press(), p.w.tick()); const h = p.w.held[0];
      ok(T + ":正在打 tw 時別處改了 btc(表沒重畫)→ 按儲存帶的是現在的 btc", stale === String(was) && !!b && !!h && k.btc(h.args) === 300, [stale, !!b, h && h.args]); }
    { const k = await K({ env, single }), p = k.p; p.type("123", "tw"); p.leave(); p.cell("tw").blur && k.blur(); p.save().click(); const b0 = p.box(); await k.rep(300); p.press(); await p.w.tick(); const none = p.w.held.length === 0, again = !!p.box() && p.w.$("del-body").textContent.includes("macct.movedSave") && p.box().armMs === 600 && p.box().dblGuard === true && !b0.armMs && b0.dblGuard === true; p.press(); await p.w.tick(); const h = p.w.held[0];
      ok(T + ":框開著時別處改了 btc → 這一下不送、換成現在的重開並講一句(重開的框擋連點的第二下);再按才送,帶現在的 btc", none && again && !!h && k.btc(h.args) === 300, [none, again, h && h.args]); } }
  // 等新訊號啟動、策略還沒有訊號:先存 0 再存真的金額。回報停在 0 那一份不算別處改的
  for (const env of ["cloud", "local"]) { let n = 0; const p = page(env, { a2: 0, reply: (cmd) => (cmd === "amounts" && !n++ ? { ok: false, error: "NO_SIGNAL_YET: 「btc」", kind: "rejected" } : { ok: true, result: {} }) });
    p.w.run("(f) => { setTimeout = f; }")((f, ms) => { if (ms === 2000) { p.w.adv(5000); setImmediate(f); } return 0; }); p.type("700"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); await p.box().choices.find((x) => x.id === "wait").onOk(); await p.w.tick();
    const cols = p.amounts().map((x) => x.allocations.btc[A2]), before = p.S.allocInflight && p.S.allocInflight.before.map((x) => x.btc), busy = () => p.w.run("trAllocBusy")(p.S, "binance", p.w.now()); land(p, 0); await p.poll(); const mid = busy(), sent = env === "local" || !!p.S.sent; land(p, 700); await p.poll();
    ok(env + ":等新訊號、先存 0 再存 700 → 回報停在 0 那份時別的帳戶照擋,到 700 才放", J(cols) === J([700, 0, 700]) && before.includes(0) && mid === A2 && sent && busy() === null, [cols, before, mid, sent, busy()]); }
  // 暖機的等待有好幾分鐘:每一次送之前都比底稿(存過 0 之後比的是存進去的那一份)。other = 等的時候別處把 tw 改成 9;gone = 這次一起移出 tw;prev = 這個帳戶更早存的那一筆還在等回報
  for (const env of ["cloud", "local"]) for (const how of ["other", "gone"].concat(env === "cloud" ? ["prev", "prev+other", "prevNo+other"] : [])) { let n = 0, w0 = null; const p = page(env, { a2: 0, reply: (cmd) => (cmd === "amounts" && !n++ ? { ok: false, error: "NO_SIGNAL_YET: 「btc」", kind: "rejected" } : { ok: true, result: {} }) }), al = p.w.report.config.allocations;
    al.tw[A2] = 1; Object.assign(p.w.report.trade_accounts.find((x) => x.id === A2), { alive: false, heartbeat_at: null }); p.w.st.cloud.epoch = 1; await p.poll(); if (how.startsWith("prev")) { const old = { btc: 0, tw: 1 }; Object.assign(p.S, how.startsWith("prevNo") ? { notApplied: old, notAppliedAcct: A2 } : { sent: old, sentAcct: A2, sentAt: p.w.now(), sentBefore: [{ btc: 5, tw: 1 }], save: "sent" }); al.btc[A2] = 5; }
    if (how === "gone") p.S.picked = new Set(["btc"]); p.S.sig.cfg = null; p.paint();
    p.w.run("(f) => { setTimeout = f; }")((f, ms) => { if (ms === 2000) { p.w.adv(5000); const z = p.amounts()[1]; if (z && w0 === null) { w0 = 1; Object.keys(z.allocations).forEach((k) => { al[k][A2] = z.allocations[k][A2]; }); if (how.endsWith("other")) al.tw[A2] = 9; } setImmediate(f); } return 0; });
    p.type("700"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); await p.box().choices.find((x) => x.id === "wait").onOk(); await p.w.tick(); const cols = p.amounts().map((x) => [x.allocations.btc[A2], x.allocations.tw[A2]]), body = p.w.$("del-body").textContent;
    if (how.endsWith("other")) ok(env + ":等新訊號的時候別處改了別支的金額" + ({ "prev+other": "(更早那筆還在等回報)", "prevNo+other": "(更早那筆主機還沒套用)" }[how] || "") + " → 最後那次不送、不寫回去,框裡講一句", cols.length === 2 && al.tw[A2] === 9 && /macct\.movedBox/.test(body), [cols, al.tw[A2], body.slice(-80)]);
    else ok(env + ":等新訊號、" + (how === "gone" ? "這次一起移出別支" : "更早存的那一筆還在等回報") + " → 沒有別處改,最後那次照送", cols.length === 3 && cols[2][0] === 700 && cols[2][1] === (how === "gone" ? 0 : 1), [cols, body.slice(-80)]); }
  // 剛存過別支(tw)、回報還停在那之前,又存 btc 並啟動、還沒有訊號:先存 0 那一次照剛存的 tw,不照回報;這時關框也不留舊金額
  for (const env of ["cloud", "local"]) for (const [was, now] of [[0, 5000], [5000, 0]]) for (const left of [true, false]) { let n = 0; const p = page(env, { a2: 0, reply: (cmd) => (cmd === "amounts" && !n++ ? { ok: false, error: "NO_SIGNAL_YET: 「btc」", kind: "rejected" } : { ok: true, result: {} }) }), al = p.w.report.config.allocations;
    al.tw[A2] = was; Object.assign(p.w.report.trade_accounts.find((x) => x.id === A2), { alive: false, heartbeat_at: null }); p.w.st.cloud.epoch = 1; await p.poll();
    const col = { btc: 0, tw: now }, f = p.w.run("trAllocSend")(p.S, A2, null); p.w.run("trAllocAck")(p.S, f, { ok: true }, col); if (env === "cloud") Object.assign(p.S, { sent: col, sentAcct: A2, sentAt: p.w.now(), sentBefore: f.before, save: "sent" });
    p.S.sig.cfg = null; p.paint(); p.w.run("(f) => { setTimeout = f; }")((g, ms) => { if (ms === 2000) { p.w.adv(5000); if (left) p.w.run("delClose()"); setImmediate(g); } return 0; });
    p.type("700"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); await p.box().choices.find((x) => x.id === "wait").onOk(); await p.w.tick(); const cols = p.amounts().map((x) => [x.allocations.btc[A2], x.allocations.tw[A2]]), want = [[700, now], [0, now]].concat(left ? [] : [[700, now]]);
    ok(env + ":剛把 tw 從 " + was + " 存成 " + now + "、回報還沒跟上,等新訊號" + (left ? "的時候關框" : "算好") + " → 每一次送的 tw 都是 " + now, J(cols) === J(want), cols); }
  // 帶原因重開、這次變成「啟動」框(別處剛好把這個帳戶改成沒有金額):原因要在,連點的第二下不算
  { const p = page("cloud", { a2: 200 }); p.w.st.cloud.epoch = 1; await p.poll(); p.type("700"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); const b0 = p.box(); p.w.report.config.allocations.btc[A2] = 0; Object.assign(p.w.report.trade_accounts.find((x) => x.id === A2), { alive: false, heartbeat_at: null }); await p.press(); const b = p.box();
    ok("帶原因重開時變成「啟動」框:原因照寫、600 毫秒內的點擊不算;第一次開的框沒有", !b0.choices && !!b && !!b.choices && b.armMs === 600 && b.dblGuard === true && p.w.$("del-body").textContent.includes("macct.movedSave") && p.amounts().length === 0, [!!b0.choices, b && !!b.choices, b && b.armMs, p.w.$("del-body").textContent.slice(-80), p.amounts().length]);
    const q = page("cloud", { a2: 0 }); q.type("700"); q.leave(); q.w.run("(i) => { document.activeElement = i; }")(null); q.save().click(); ok("…一般開的「啟動」框沒有這 600 毫秒", !!q.box().choices && !q.box().armMs); }
  // 回條晚到:換了主機、在新主機又存同一個帳戶,上一台那筆的回條才回來 → 不准寫進新這一筆(新的被拒之後會拿上一台的金額當底稿)
  for (const single of [true, false]) { const p = page("cloud", { hold: ["amounts"], single, at: single ? null : undefined }), blur = () => p.w.run("(i) => { document.activeElement = i; }")(null); p.w.st.cloud.epoch = 1; p.w.st.cloud.code = "OK"; await p.poll();
    p.type("999"); p.leave(); blur(); p.save().click(); p.press(); await p.w.tick(); const c = p.w.report.config; p.w.st.cloud.team_host = { role: "member", owner_uid: 5, owner_name: "X", team_config_version: "ab" }; c.amounts = { btc: 3000, tw: 40000 }; if (!single) c.allocations = { btc: { binance: 3000, [A2]: 1000, okx__a3: 0 }, tw: { binance: 40000, [A2]: 0, okx__a3: 0 } }; await p.poll(); if (!single) { p.S.poAcct = A2; p.paint(); }
    p.type("1500"); p.leave(); blur(); p.save().click(); p.press(); await p.w.tick(); p.w.held[0].go(); await p.w.tick(); p.w.held[1].go(NO); await p.w.tick(); const f = p.S.allocInflight; p.S.save = null; p.S.edits = {}; p.S.sig.cfg = null; p.paint(); const v = p.cell().value.replace(/,/g, "");
    p.type("123", "tw"); p.leave(); blur(); p.save().click(); p.press(); await p.w.tick(); const h = p.w.held[2], sent = h && (single ? h.args.amounts.btc : h.args.allocations.btc[A2]), want = single ? 3000 : 1000;
    ok("換主機" + (single ? "(單帳戶)" : "(多帳戶)") + ":上一台的回條在新這一筆等回覆時才到、新這一筆被拒 → 底稿是新這台的,存別支不帶上一台的金額", !f && v === String(want) && sent === want, [f, v, sent]); }
  { const p = page("local", { a2: 0 }); p.type("700"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); p.w.report.config.allocations.tw[A2] = 9; await p.box().choices.find((x) => x.id === "wait").onOk(); await p.w.tick();
    ok("「儲存並啟動」框開著時別處改了這個帳戶別支的金額 → 不送,講關掉再試", p.amounts().length === 0 && /macct\.movedBox/.test(p.w.$("del-body").textContent), [p.amounts(), p.w.$("del-body").textContent.slice(-80)]); }
  // ── 正在存時換帳戶:送的就是這份草稿、沒再改 → 不問(設計 028-identity-guard-strings §4.1)──
  for (const env of ["cloud", "local"]) for (const how of ["沒再改", "又改過", "結果不明"]) { const p = page(env, { hold: ["amounts"] }); p.type("700"); p.leave(); p.w.run("(i) => { document.activeElement = i; }")(null); p.save().click(); p.press(); await p.w.tick();
    if (how === "又改過") p.S.edits.tw = 5; if (how === "結果不明") { p.w.held[0].go(UNK); await p.w.tick(); }
    const kept = p.w.run("trUnsavedAny()"); p.w.run("trSetScope")("binance"); const asked = !!p.box() && /switchTitle/.test(p.box().title);
    ok(env + ":正在存時換帳戶," + how + " → " + (how === "沒再改" ? "不問、直接換;關視窗照舊問" : "照舊問"), asked === (how !== "沒再改") && kept === true && (asked || p.S.poAcct === "binance"), [asked, kept, p.S.poAcct]); }
  // ── 存金額框列的單照要存的那個帳戶算(帳上、對帳快照、路由),不是整機回報頂層原本那個帳戶的;每個帳戶排第一、排第二都試 ──
  { const FUT = { TXF: 1, MXF: 2, TMF: 3 }, CV = { TXF: 200, MXF: 50, TMF: 10 }, HOLD = { paper: { BTCUSDT: 3000 }, kucoin: { BTCUSDT: 2000 }, fubon: FUT }, SET = { paper: { btc: 3000 }, kucoin: { btc: 2000 }, fubon: { txf: 1, mxf: 2, tmf: 3 } }, CON = { txf: "TXF", mxf: "MXF", tmf: "TMF" };
    // order = 交易所的順序:第一個是原本那個帳戶(id 就是交易所),其餘是加開的
    const desk = (env, order, at, over) => {
      const p = page(env), r = p.w.report, id = (v) => (order[0] === v ? v : v + "__a" + (order.indexOf(v) + 1)), A = order.map(id), names = ["btc", "txf", "mxf", "tmf"], ts = T0 / 1000 - 30;
      const snap = (v) => ({ ts, target: {}, actual: {}, gates: {}, caps: [], ledger: Object.fromEntries(Object.entries(HOLD[v]).map(([k, n]) => [k, { side: "long", size: n, qty: n, asset_spec: CV[k] ? { type: "futures_contracts", contract_value: CV[k], currency: "TWD", lot_size: 1 } : null }])) });
      const live = (v) => ({ ok: true, equity: 9000, currency: v === "fubon" ? "TWD" : "USDT", positions: Object.fromEntries(Object.entries(HOLD[v]).map(([k, n]) => [k, { side: "long", size: n, mark_price: k === "BTCUSDT" ? 100000 : 23000 }])) });
      const kept = p.w.raw("binance"); r.trade_accounts = order.map((v) => Object.assign({}, kept, { id: id(v), name: id(v), venue: v, last_reconcile: snap(v) }));
      r.self_ledger = true; r.last_reconcile = r.trade_accounts[0].last_reconcile; r.account = { read_at: ts, venues: Object.fromEntries(order.map((v) => [id(v), live(v)])) };
      r.venues = Object.fromEntries(A.map((a, i) => [a, { credentials: true, pair: true, order: i === 0, account: i === 0 }]));
      r.config = { amounts: {}, exchanges: Object.fromEntries(names.map((n) => [n, id(n === "btc" ? order.find((v) => v !== "fubon") : "fubon")])), contracts: CON, allocations: Object.fromEntries(names.map((n) => [n, Object.fromEntries(order.filter((v) => SET[v][n]).map((v) => [id(v), SET[v][n]]))])) };
      r.save_routing = { bound: A.slice(), default: "", routes: Object.assign({}, r.config.exchanges) };
      r.quote_ccy = { btc: "USDT" }; r.states = { btc: { symbol: "BTCUSDT", position: 1, market: "swap" } }; ["txf", "mxf", "tmf"].forEach((n) => { r.states[n] = { symbol: "TXF", position: 1, market: "swap" }; });
      r.daemon.reconcilers = Object.fromEntries(A.map((a) => [a, { wanted: true, running: true }]));
      p.S.list = names.map((n) => ({ name: n, displayName: n, hasBacktest: true, symbol: n === "btc" ? "BTCUSDT" : "TXF", market: "swap", universe: [] })); p.S.poAcct = id(at); p.S.poSeen = null; p.S.picked = new Set(names);
      if (over) over(r, id); p.S.sig = {}; p.paint(); p.id = id; return p; };
    const see = (p, edit) => { Object.keys(edit).forEach((n) => { p.type(edit[n], n); p.w.$("po-cfg").contains = () => false; p.w.run("() => { document.activeElement = null; }")(); }); p.save().click(); const b = p.w.$("del-body").all();
      return { title: /"title":"([^"]+)"/.exec(p.w.$("del-title").textContent)[1], cap: (b.find((x) => x.cls.has("cf-sub")) || { textContent: "" }).textContent, rows: b.filter((x) => x.cls.has("cf-row")).map((x) => x.textContent) }; };
    for (const env of ["cloud", "local"]) for (const order of [["paper", "kucoin", "fubon"], ["kucoin", "fubon", "paper"], ["fubon", "paper", "kucoin"]]) {
      const who = env + " [" + order.join(" ") + "] ";
      for (const v of ["kucoin", "paper"]) { const got = see(desk(env, order, v), { btc: String(SET[v].btc + 500) });
        ok(who + v + ":加 500 → 只列買進這 500,不拿別的帳戶的帳算", got.title === "tr.cf.titleFire" && got.rows.length === 1 && /^tr\.cf\.buyBTCUSDT0\.005 /.test(got.rows[0]), got); }
      { const got = see(desk(env, order, "kucoin"), { btc: "1500" }); ok(who + "kucoin:減 500 → 只列賣出這 500", got.rows.length === 1 && /^tr\.cf\.sellBTCUSDT0\.005 /.test(got.rows[0]), got); }
      { const got = see(desk(env, order, "fubon"), { txf: "2" }); ok(who + "fubon:大台 1 口改 2 口 → 只列買進大台 1 口", got.title === "tr.cf.titleFire" && J(got.rows) === J(["tr.cf.buytr.txfProd.txf1 tr.lotUnit"]), got); }
      { const p = desk(env, order, "fubon"), tag = p.w.$("po-cfg").all().filter((x) => x.cls.has("no-auto")).length, got = see(p, { btc: "1000" });
        ok(who + "fubon:填這家下不了的 BTC → 表上掛「不能自動下單」,框是儲存金額、不列別的帳戶的單", tag === 1 && got.title === "tr.cf.title" && got.rows.length === 1 && !/tr\.cf\.(buy|sell)/.test(got.rows[0]), [tag, got]); }
      { // 等新訊號只擋它自己那個帳戶
        const hold = (on) => (r, id) => { r.trade_accounts.find((a) => a.id === id(on)).last_reconcile.target = { BTCUSDT: { side: "long", size: 0, gated: true, market: "swap", contributors: [{ strategy: "btc", gated: true, contribution: 0, position: 1 }] } }; };
        const mine = see(desk(env, order, "kucoin", hold("kucoin")), { btc: "2500" }), other = see(desk(env, order, "kucoin", hold("paper")), { btc: "2500" });
        ok(who + "kucoin:自己在等新訊號 → 不列單;在等的是別的帳戶 → 照列", mine.rows.every((x) => !/tr\.cf\.buy/.test(x)) && other.rows.length === 1 && /tr\.cf\.buy/.test(other.rows[0]), [mine, other]); }
      { // 移出:帳上有沒有部位看它自己的
        const p = desk(env, order, "kucoin", (r, id) => { r.trade_accounts.find((a) => a.id === id("kucoin")).last_reconcile.ledger = {}; r.account.venues[id("kucoin")].positions = {}; }), held = desk(env, order, "kucoin");
        ok(who + "kucoin:這支帳上有沒有部位看它自己的帳", p.w.run("trStratHeld")("btc") === false && held.w.run("trStratHeld")("btc") === true, [p.w.run("trStratHeld")("btc"), held.w.run("trStratHeld")("btc")]); }
      { const p = desk(env, order, "kucoin", (r) => { r.trade_accounts.forEach((a) => { a.last_reconcile.gates = { BTCUSDT: { usd: a.venue === "kucoin" ? 77 : 11 } }; }); }); ok(who + "kucoin:下單門檻看它自己的", p.w.run("trPoLast()").gates.BTCUSDT.usd === 77, p.w.run("trPoLast()")); }
      { // 同標的有兩支、歸 0 的那支現在空手:標的正在等新訊號就不動,不講「可能會平倉」;在等的是別的帳戶照講
        const two = (on) => { const p = desk(env, order, "kucoin", (r, id) => { r.states.btc2 = { symbol: "BTCUSDT", position: 0, market: "swap" }; r.quote_ccy.btc2 = "USDT"; r.config.allocations.btc2 = { [id("kucoin")]: 500 }; r.config.exchanges.btc2 = id("kucoin");
          r.trade_accounts.find((a) => a.id === id(on)).last_reconcile.target = { BTCUSDT: { side: "long", size: 0, gated: true, market: "swap", contributors: [{ strategy: "btc", gated: true, contribution: 0, position: 1 }] } }; });
          p.S.list.push(Object.assign({}, p.S.list[0], { name: "btc2", displayName: "btc2" })); p.S.picked.add("btc2"); p.S.sig = {}; p.paint(); see(p, { btc2: "0" }); return p.w.$("del-body").textContent.includes("tr.cf.closeMaybe"); };
        ok(who + "kucoin:歸 0 那支的標的在不在等新訊號,看它自己的", two("kucoin") === false && two("paper") === true, [two("kucoin"), two("paper")]); }
      { const ct = (own) => { const p = desk(env, order, "fubon", (r, id) => { if (!own) r.trade_accounts.find((a) => a.id === id("fubon")).last_reconcile.ledger = {}; }); p.S.ct.edits = { mxf: "TMF" }; return p.w.run("trCtCloseTag")("mxf", { txf: 1, mxf: 10, tmf: 3 }, { txf: 1, mxf: 2, tmf: 3 }); };
        ok(who + "fubon:換合約要不要標舊合約平倉,看它自己的帳", /ct\.tagClose/.test(ct(true) || "") && ct(false) === null, [ct(true), ct(false)]); }
      { const p = desk(env, order, "kucoin"); p.S.poAcct = p.S.poNew = "okx__a9"; p.S.poSeen = null; p.S.sig = {}; p.paint(); const got = see(p, { btc: "500" }); ok(who + "剛新增、回報還沒帶到的帳戶 → 不列別的帳戶的單", !got.rows.some((x) => /tr\.cf\.(buy|sell)/.test(x)), got); }
      { // 草稿列那句跟框一致:原本的帳戶在跑時照寫,剛新增、回報還沒帶到的不寫、框是儲存金額
        const draft = (fresh) => { const p = desk(env, order, order[0], (r) => { ["btc", "txf"].forEach((n) => { delete r.config.allocations[n]; delete r.config.exchanges[n]; }); }); if (fresh) { p.S.poAcct = p.S.poNew = "okx__a9"; p.S.poSeen = null; p.S.sig = {}; p.paint(); }
          const n = order[0] === "fubon" && !fresh ? "txf" : "btc", all = p.w.$("po-cfg").all(); return [all.some((x) => x.textContent === "po.unsaved"), all.some((x) => x.textContent === "po.willOrder"), see(p, { [n]: "2" }).title]; };
        const old = draft(false), fresh = draft(true); ok(who + "還沒存的草稿列:在跑的帳戶寫「存了就會下單」、剛新增還沒回報的不寫,都跟框的標題一致", J(old) === J([true, true, "tr.cf.titleFire"]) && J(fresh) === J([true, false, "tr.cf.title"]), [old, fresh]); }
      { // 訊號暫停那句看它自己的那一列
        const said = (on) => desk(env, order, "kucoin", (r, id) => { r.signals_frozen = null; r.trade_accounts.forEach((a) => { a.signals_frozen = a.id === id(on) ? { since: 1, pending: [] } : null; }); }).w.$("po-cfg").all().some((x) => x.textContent === "po.signalsPaused");
        ok(who + "kucoin:「訊號暫停更新」看它自己那一列,不看整台的", said("kucoin") === true && said("paper") === false, [said("kucoin"), said("paper")]); }
    } }
  done = true; console.log(red ? red + " FAIL" : "ALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
