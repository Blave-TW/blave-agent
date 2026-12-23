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
  const w = world({ env, po: true, hold: o.hold, report: { can_wait_start: true, config: cfg, states: { btc: { symbol: "BTCUSDT", position: 1 }, tw: { symbol: "ETHUSDT", position: 1 } } } });
  if (o.single) { delete w.report.trade_accounts; delete w.report.venues.okx__a2; delete w.report.venues.okx__a3; }
  w.run(`__S.view = "po"; __S.poTab = "cfg"; __S.listLoaded = true; __S.poAcct = ${J(o.at === undefined ? A2 : o.at)}; __S.list = ["btc", "tw"].map((n) => ({ name: n, displayName: n, hasBacktest: true, symbol: n === "btc" ? "BTCUSDT" : "ETHUSDT", market: "swap", universe: [] }));
    poSigTable = () => document.createElement("div"); poHelpGroup = () => document.createElement("span"); ctTrigger = poSigTable; trPaint = () => { if (TR.view === "po") poPaintCfg(); }; ENV.cloudDirty = true;
    trPresWip = trCapWip = trSpWip = () => null; trFxView = () => ({ cached: null }); trCloudListOk = () => true; presFirstGate = undefined; $("cx-scrim").hidden = $("ps-scrim").hidden = true;
    delClose = () => { document.boxOpen = null; $("del-scrim").hidden = true; delCtx = null; };
    confirmBox = (b) => { document.boxOpen = b; delCtx = { box: b }; $("del-scrim").hidden = false; $("del-title").textContent = b.title; $("del-ok").disabled = !!b.okDisabled; $("del-ok").textContent = b.ok; const d = $("del-body"); d.textContent = ""; if (b.extra) d.appendChild(b.extra); }`);
  const q0 = w.El.prototype.querySelector; w.El.prototype.querySelector = function (s) { return s === "th:last-child" ? new w.El("th") : q0.call(this, s); };
  const box = () => w.run("document.boxOpen"), cells = () => w.$("po-cfg").all(), cell = () => cells().find((x) => x.dataset.amt === "btc"), fk = (k) => cells().find((x) => x.dataset.fk === k);
  const p = { w, S: w.S, box, cell, save: () => fk("save"), bar: () => { const b = w.$("po-cfg").querySelector(".pf-savebar"); return b && !b.hidden ? b.textContent : ""; },
    paint: () => w.run("poPaintCfg()"),
    // 打字:游標停在那一格,整張表不重畫(trShould)
    type: (v) => { const i = cell(); i.tagName = "INPUT"; w.$("po-cfg").contains = (x) => x === i; w.run("(i) => { document.activeElement = i; }")(i); i.blur = () => { w.run("(i) => { document.activeElement = null; }")(); (i.on.blur || []).forEach((f) => f({})); }; i.value = v; i.on.input.forEach((f) => f({})); return i; },
    leave: () => cell().blur && cell().blur(),
    // 按主鈕:停用就按不到;同真的共用框,先收框再叫 onOk
    press: async () => { const b = box(); if (!b || w.$("del-ok").disabled) return false; w.run("delClose()"); await b.onOk(); await w.tick(); return true; },
    poll: async () => { w.run("trPoll()"); await w.tick(); },
    drop: (id, last) => { const r = w.report; r.trade_accounts = r.trade_accounts.filter((a) => a.id !== id && (!last || a.id === last)); Object.keys(r.venues).forEach((v) => { if (v === id || (last && v !== last)) delete r.venues[v]; });
      Object.values(r.config.allocations).forEach((c) => { delete c[id]; }); if (last) { delete r.trade_accounts; delete r.config.allocations; } },
    amounts: () => w.sent.filter((x) => x[0] === "amounts").map((x) => x[1]) };
  p.paint();
  return p;
}
const GONE = 'macct.goneUnsaved{"name":"okx__a2"}';
const clean = (S) => J([S.edits, S.raw, S.picked, S.ct.edits]) === J([{}, {}, null, {}]);

(async () => {
  for (const env of ["cloud", "local"]) {
    { const p = page(env); p.type("700"); p.leave(); p.save().click(); const title = p.w.$("del-title").textContent; await p.press();
      ok(env + ":沒有解除 → 照常送到那個帳戶,別的帳戶那幾格不動;框標題寫帳戶名", J(p.amounts()) === J([{ allocations: { btc: { binance: 500, okx__a2: 700, okx__a3: 9 }, tw: { binance: 100000, okx__a2: 0, okx__a3: 0 } } }]) && title === 'macct.namedTitle{"title":"tr.cf.titleFire","name":"okx__a2"}', [p.amounts(), title]); }
    for (const last of [null, "binance"]) {
      const tail = last ? "(只剩原本那個)" : "(還有兩個)";
      { const p = page(env); p.type("700"); p.leave(); p.save().click(); p.drop(A2, last); await p.press();
        ok(env + " 路 1" + tail + ":框開著時帳戶不見,輪詢還沒到就按確定 → 不送、講一句、草稿丟掉", p.amounts().length === 0 && p.bar() === GONE && clean(p.S) && p.S.save == null, [p.amounts(), p.bar(), p.S.edits, p.S.save]); }
      { const p = page(env); p.type("700"); p.leave(); p.save().click(); p.drop(A2, last); await p.poll(); const said = p.w.$("del-body").textContent.includes(GONE), off = p.w.$("del-ok").disabled; await p.press(); const b = p.box(); if (b) { p.w.run("delClose()"); b.onOk && await b.onOk(); await p.w.tick(); }
        ok(env + " 路 1、2" + tail + ":框開著時輪詢到了 → 框裡講一句、主鈕停用;就算主鈕還是被按到也不送", said && off && p.amounts().length === 0 && p.bar() === GONE && clean(p.S), [said, off, p.amounts(), p.bar(), p.S.edits]); }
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
      ok(env + ":回報這一份沒帶帳戶清單 → 不送、講再按一次,但不當成解除、草稿不丟", off && p.amounts().length === 0 && kept === 700 && q.amounts().length === 0 && q.S.edits.btc === 700 && q.bar().startsWith("macct.changed"), [off, p.amounts(), kept, q.amounts(), q.S.edits, q.bar()]); }
    { const p = page(env); p.S.poAcct = p.S.poNew = "okx__a9"; p.paint(); await p.poll(); p.type("50"); p.leave(); await p.poll(); const e = p.S.edits.btc; p.save().click(); await p.press(); const al = p.amounts()[0];
      ok(env + ":剛新增、回報還沒帶到的帳戶 → 草稿不丟,照送到新帳戶", e === 50 && !!al && al.allocations.btc.okx__a9 === 50 && al.allocations.btc.okx__a2 === 200, [e, al]);
      p.w.report.trade_accounts.push(Object.assign({}, p.w.raw(A2), { id: "okx__a9", name: "okx__a9" })); await p.poll(); p.type("60"); p.leave(); p.w.report.trade_accounts.pop(); await p.poll();
      ok(env + ":新帳戶回報過之後又被解除 → 一樣當成不見", p.S.edits.btc === undefined && /okx__a9/.test(p.S.poGone || ""), [p.S.edits, p.S.poGone]); }
    { const p = page(env); p.type("700"); p.leave(); p.w.raw(A2).unbind_after_close = { request_id: "r", venues: [A2] }; await p.poll(); const off = p.save().disabled, txt = p.bar(); p.save().click(); const none = !p.box();
      p.w.raw(A2).unbind_after_close = { request_id: "r", venues: [A2], held: true }; await p.poll();
      ok(env + ":這個帳戶正在解除 → 儲存鈕停用、講原因;停住(沒解成)就放開", off && none && txt.includes('macct.rej.unbindBusy{"name":"okx__a2"}') && !p.save().disabled, [off, none, txt, p.save().disabled]); }
    for (const mine of [true, false]) { const p = page(env, { at: mine ? A2 : "binance" }); p.type("700"); p.leave(); p.S.ub = { id: A2, rid: "r", rows: [], state: "run", sentAt: T0, ackAt: T0, box: false, multi: true }; p.drop(A2); await p.poll(); p.w.run("trUbTick()");
      ok(env + ":這邊按的平倉並解除做完了 → " + (mine ? "那個帳戶的草稿丟掉、講一句" : "正在改的別的帳戶,草稿留著"), p.S.ub === null && (mine ? clean(p.S) && p.bar() === GONE : p.S.edits.btc === 700), [p.S.ub, p.S.edits, p.bar()]); }
    { const p = page(env); p.type("700"); p.leave(); p.w.raw("okx__a3").unbind_after_close = { request_id: "r", venues: ["okx__a3"] }; await p.poll();
      ok(env + ":解除的是別的帳戶 → 儲存鈕照常", !p.save().disabled && p.bar().indexOf("unbindBusy") < 0, p.bar()); }
    { const p = page(env, { hold: ["credentials_remove"] }); p.type("700"); p.leave(); p.w.run("trUbKeep")(p.S, A2); p.S.sig.cfg = null; p.paint(); const off = p.save().disabled; p.w.held[0].go({ ok: false, error: "x" }); await p.w.tick(); p.S.sig.cfg = null; p.paint();
      ok(env + ":直接解除(不平倉)在途 → 儲存鈕停用;沒成功就放開", off && !p.save().disabled, [off, p.save().disabled]); }
    { const p = page(env, { single: true, at: null }); p.type("700"); p.leave(); p.save().click(); const title = p.w.$("del-title").textContent; await p.press();
      ok(env + ":單帳戶照舊:標題不帶帳戶名,送 amounts", title === "tr.cf.titleFire" && J(p.amounts()) === J([{ amounts: { btc: 700, tw: 100000 } }]), [title, p.amounts()]); }
    { const p = page(env); p.type("700"); p.leave(); p.drop(A2); await p.poll(); const said = p.bar(); p.type("800"); const typing = p.bar(); p.leave(); p.save().click(); await p.press();
      ok(env + ":講過一句之後改現在這個帳戶 → 那句收掉,照常存到它", said === GONE && typing.indexOf("goneUnsaved") < 0 && p.amounts().length === 1 && p.amounts()[0].allocations.btc.binance === 800, [said, typing, p.amounts()]); }
  }
  { const p = page("cloud"); p.type("700"); p.leave(); p.w.st.cloud.epoch = 1; await p.poll(); p.w.st.cloud.epoch = 2; p.drop(A2); await p.poll();
    ok("雲端換了帳號 → 不拿上一個人的帳戶名講話", !p.S.poGone, p.S.poGone); }
  console.log(red ? red + " FAIL" : "ALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
