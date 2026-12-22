// 多帳戶的在途指令,每個帳戶各一格(程式稽核 ma-ui-026 P1-1、P2-1、P2-2):整支 trade.js 真的跑起來,只換掉送指令、讀狀態、確認框與時鐘。
//   P1-1  存金額在途時按暫停:回條到了不得再送 resume／restart_reconciler(雲端、本機;暫停回條先到或後到;整台暫停;選單列暫停)
//   P2-1  啟動等待中,列尾與帳戶頁首都按得到暫停
//   P2-2  A 等待中,B 照常啟動;暫停回條到了、回報未更新前不重送、鈕停用;舊回報、逾時的字
// 跑法:node tests/check_shell_macct_pending.js
const { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify;

(async () => {
  for (const env of ["cloud", "local"]) {
    { const w = world({ env, up: false }); w.saveStart("okx__a2"); await w.tick();
      ok(env + ":照常存金額＋補齊 → amounts、resume 這個帳戶" + (env === "local" ? "、它沒在跑補 restart" : ""), J(w.cmds()) === J(["amounts", "resume:okx__a2"].concat(env === "local" ? ["restart_reconciler:okx__a2"] : [])), w.cmds()); }
    { const w = world({ env, up: false, hold: ["amounts"] }); w.saveStart("okx__a2"); await w.tick(); w.$("del-scrim").hidden = true;
      w.pause("okx__a2"); await w.tick(); w.held[0].go(); await w.tick();
      ok(env + " P1-1:存檔在途關框、按暫停(暫停回條先到)→ 存檔回條到了不送 resume,也不補 restart", J(w.cmds()) === J(["amounts", "halt:okx__a2"]), w.cmds()); }
    { const w = world({ env, up: false, hold: ["amounts", "halt"] }); w.saveStart("okx__a2"); await w.tick(); w.$("del-scrim").hidden = true;
      w.pause("okx__a2"); await w.tick(); w.held[0].go(); await w.tick(); const mid = w.cmds(); w.held[1].go(); await w.tick();
      ok(env + " P1-1:暫停還在路上、存檔回條先到 → 一樣不送", J(mid) === J(["amounts", "halt:okx__a2"]) && J(w.cmds()) === J(mid), w.cmds()); }
    { const w = world({ env, up: false, hold: ["amounts"] }); w.saveStart("okx__a2"); await w.tick(); w.$("del-scrim").hidden = true;
      w.pause("okx__a2", true); await w.tick(); w.held[0].go(); await w.tick();
      ok(env + " P1-1:按的是暫停並關閉部位 → 一樣不送", J(w.cmds()) === J(["amounts", "close_all:okx__a2"]), w.cmds()); }
    { const w = world({ env, hold: ["amounts"] }); w.saveStart("okx__a2"); await w.tick(); w.$("del-scrim").hidden = true;
      w.pauseAll(); await w.tick(); w.held[0].go(); await w.tick();
      ok(env + " P1-1:整台暫停 → 一樣不送", J(w.cmds()) === J(["amounts", "halt"]), w.cmds()); }
    { // 先存金額再啟動(整台)那條:存檔在途時按暫停,暫停自己的回條還沒到,存檔先回來(網頁稽核 int-026-web P3-1)
      const go = async (press) => { const w = world({ env, hold: ["amounts", "halt"] }); w.run("trSaveStart")(w.S, { sending: { a: 9 }, cmd: "resume_wait", how: "h", acct: null, redraw() {} }); await w.tick(); w.$("del-scrim").hidden = true;
        if (press) w.pauseAll(); await w.tick(); w.held[0].go(); await w.tick(); return [w.cmds(), w.S.pending && w.S.pending.want]; };
      const a = await go(true), b = await go(false);
      ok(env + " P3-1:先存金額再啟動,存檔在途按整台暫停 → 啟動不送,畫面停在等暫停;沒按的照常啟動", J(a) === J([["amounts", "halt"], "halted"]) && b[0].slice(0, 2).join() === "amounts,resume_wait" && b[1] === "running", [a, b]); }
    { const w = world({ env, hold: ["amounts"] }); w.saveStart("okx__a2"); await w.tick();
      w.raw("okx__a2").halt = { halted: true, source: "desktop", at: w.now() / 1000 }; w.held[0].go(); await w.tick();
      ok(env + " P1-1:別處按的暫停(選單列、手機)只在狀態裡看得到 → 送之前重讀,不送", J(w.cmds()) === J(["amounts"]), w.cmds()); }
    { const w = world({ env, hold: ["amounts"] }); w.saveStart("okx__a2"); await w.tick(); w.$("del-scrim").hidden = true;
      w.pause("okx__a3"); await w.tick(); w.held[0].go(); await w.tick();
      ok(env + " P1-1:暫停的是別的帳戶 → 這個照常啟動", J(w.cmds().slice(0, 3)) === J(["amounts", "halt:okx__a3", "resume:okx__a2"]), w.cmds()); }
    { const w = world({ env, up: false, hold: ["resume"], a2: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } } }); w.start("okx__a2"); await w.tick(); w.pause("okx__a2"); await w.tick(); w.held[0].go(); await w.tick();
      ok(env + " P1-1:resume 在途時按暫停 → 之後不補 restart_reconciler", J(w.cmds()) === J(["resume:okx__a2", "halt:okx__a2"]), w.cmds()); }

    // ── P2-2:每個帳戶一格 ──
    const H = { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } };
    { const w = world({ env, a2: H, a3: H, hold: ["resume"] }); w.start("okx__a2"); await w.tick(); w.start("okx__a3"); await w.tick();
      ok(env + " P2-2:A 等待中啟動 B → B 的 resume 照送", J(w.cmds()) === J(["resume:okx__a2", "resume:okx__a3"]), w.cmds());
      w.saveStart("binance"); await w.tick();
      ok(env + " P2-2:A 等待中,另一個帳戶存金額＋補齊 → amounts 與 resume 都送", w.cmds().slice(2).join() === "amounts,resume:binance", w.cmds()); }
    { const w = world({ env, a2: H, a3: H }); w.start("okx__a2"); w.start("okx__a3"); await w.tick(); w.raw("okx__a2").halt = {}; w.run("trPendingCheck()");
      ok(env + " P2-2:A 收斂不清掉 B 的等待", w.row("okx__a2").w !== "tr.starting" && w.row("okx__a3").w === "tr.starting", [w.row("okx__a2").w, w.row("okx__a3").w]); }
    { const w = world({ env }); w.S.reqIds["close_all|okx__a3"] = "R3"; w.S.reqIds["resume|okx__a2"] = "R2"; w.raw("okx__a2").halt = H.halt; w.start("okx__a2"); await w.tick(); w.S.reqIds["resume|okx__a2"] = "R2"; w.raw("okx__a2").halt = {}; w.run("trPendingCheck()");
      ok(env + " P2-2:A 收斂只清自己的 request_id(B 的 close_all 重按要沿用同一顆,不能平兩次)", w.S.reqIds["close_all|okx__a3"] === "R3" && !("resume|okx__a2" in w.S.reqIds), w.S.reqIds); }
    { const w = world({ env }); w.pause("okx__a2"); await w.tick(); w.run("trPendingCheck()"); const r1 = w.row("okx__a2"), r3 = w.row("okx__a3"); w.pause("okx__a2"); await w.tick(); w.pause("okx__a2", true); await w.tick(); const c = w.cmds();
      w.raw("okx__a2").halt = { halted: true, source: "web", at: w.now() / 1000 + 1 }; w.run("trPendingCheck()"); const r2 = w.row("okx__a2");
      ok(env + " P2-2:暫停回條到了、回報還沒更新 → 那一列停用、寫暫停中…,再按不重送;別列照常;回報更新才換成〔啟動下單〕",
        r1.busy === true && r1.w === "tr.stopping" && r3.busy === false && c.filter((x) => x === "halt:okx__a2").length === 1 && r2.busy === false && r2.act === "start", [r1, r3.busy, c, r2.act]);
      ok(env + " P2-2:暫停在途時改按平倉照送(停的方向不擋)", c.includes("close_all:okx__a2"), c); }
    { const w = world({ env, reply: (c) => (c === "halt" ? { ok: false, error: "rejected", kind: "undelivered" } : null) }); w.pause("okx__a2"); await w.tick(); const r = w.row("okx__a2");
      ok(env + " P2-2:暫停沒送到 → 當場放開、原因寫在那一列,可以再按", r.busy === false && r.act === "pause" && !!r.err, r); }
    // 舊回報本來就寫著暫停(啟動剛送出):不能當成這一次暫停已生效
    { const w = world({ env, a2: H }); w.start("okx__a2"); await w.tick(); w.pause("okx__a2"); await w.tick(); w.run("trPendingCheck()"); const b1 = w.row("okx__a2").busy;
      w.raw("okx__a2").halt = { halted: true, source: "web", at: w.now() / 1000 + 1 }; w.run("trPendingCheck()"); const b2 = w.row("okx__a2").busy;
      ok(env + " P2-2:啟動等待中按暫停,舊回報還寫著之前的暫停 → 繼續等;這一次的暫停時間到了才收", b1 === true && b2 === false, [b1, b2]); }
    { const w = world({ env, a2: H }); w.start("okx__a2"); await w.tick(); w.pause("okx__a2"); await w.tick(); w.adv(300000); w.run("trPendingCheck()"); const r = w.row("okx__a2");
      ok(env + " P2-2:等到逾時、帳戶確實停著 → 安靜收掉,不講沒送到、不叫人撤金鑰", r.busy === false && !r.err && !w.S.alertText, [r.err, w.S.alertText]); }
    { const w = world({ env }); w.pause("okx__a2"); await w.tick(); w.adv(300000); w.run("trPendingCheck()"); const r = w.row("okx__a2");
      ok(env + " P2-2:等到逾時還在跑 → 原因寫在那一列(" + (env === "cloud" ? "結果不明" : "沒送到") + "),鈕放開", r.busy === false && r.err === (env === "cloud" ? "tr.cloud.cmdUnknown" : "tr.cmdNotDelivered") && !w.S.alertText, [r.err, w.S.alertText]); }
    { const w = world({ env, a2: H, a3: H }); w.start("okx__a2"); w.start("okx__a3"); await w.tick(); w.pauseAll(); await w.tick(); w.S.pending = null;
      ok(env + " P2-2:整台暫停作廢所有帳戶的啟動等待", !w.row("okx__a2").busy && !w.row("okx__a3").busy); }

    // ── P2-1:等待中按得到暫停 ──
    { const w = world({ env, a2: H }); w.start("okx__a2"); await w.tick(); const r = w.row("okx__a2"), tbl = w.run("trAcctTbl")(w.run("trAcctTblRows(trReport())")), b = tbl.all().find((x) => x.dataset.fk === "macct-act:okx__a2");
      const n0 = w.boxes.length; b.click(); const bx = w.boxes[n0]; if (bx) bx.onOk(); await w.tick();
      ok(env + " P2-1:啟動等待中,列上寫啟動中…、列尾〔暫停下單〕按得下去,送這個帳戶的 halt", r.w === "tr.starting" && r.act === "pause" && b.attrs["aria-disabled"] !== "true" && !!bx && J(w.cmds()) === J(["resume:okx__a2", "halt:okx__a2"]), [r.w, r.act, b.attrs, w.cmds()]); }
    { const w = world({ env, a2: H }); w.S.scope = "okx__a2"; w.start("okx__a2"); await w.tick(); const g = new w.El("button"); g.id = "tr-go"; const on = w.run("trPaintScopeBtn")(g), s = w.ids["tr-go-stop"], keep = s; w.run("trPaintScopeBtn")(g);
      const n0 = w.boxes.length; if (s) s.click(); const bx = w.boxes[n0]; if (bx) bx.onOk(); await w.tick(); w.run("trPaintScopeBtn")(g);
      ok(env + " P2-1:選了這個帳戶 → 主鈕啟動中…(停用),旁邊〔暫停下單〕按得下去、重畫是同一顆;按完主鈕暫停中…、旁邊那顆收掉",
        on && !!s && w.boxes.length === n0 + 1 && J(w.cmds()) === J(["resume:okx__a2", "halt:okx__a2"]) && keep === s && g.textContent === "tr.stopping" && g.attrs["aria-disabled"] === "true" && !w.ids["tr-go-stop"], [on, !!s, w.cmds(), g.textContent]);
      w.S.scope = "okx__a3"; w.run("trPaintScopeBtn")(g); ok(env + " P2-1:切到別的帳戶 → 照常的主鈕,不帶別人的等待", g.textContent === "tr.stopKeep" && g.attrs["aria-disabled"] === "false", [g.textContent, g.attrs]); }
    // 不是新增帳戶的指令被 MULTI_ACCOUNT_UNAVAILABLE 擋下:啟動、存金額＋啟動也講帳戶狀態剛變了
    { const no = { ok: false, error: "MULTI_ACCOUNT_UNAVAILABLE", refused: "MULTI_ACCOUNT_UNAVAILABLE", kind: "undelivered" };
      const w = world({ env, a2: H, reply: (c) => (c === "resume" ? no : null) }); w.start("okx__a2"); await w.tick();
      const v = world({ env, reply: (c) => (c === "amounts" ? no : null) }); v.saveStart("okx__a2"); await v.tick();
      ok(env + ":啟動、存金額被 MULTI_ACCOUNT_UNAVAILABLE 擋下 → 帳戶狀態剛變了", w.row("okx__a2").err === "macct.changed" && v.S.saveErr === "macct.changed", [w.row("okx__a2").err, v.S.saveErr]); }
    { const no = { ok: false, error: "UNBIND_BUSY: okx__a3 is being removed", kind: "rejected" };
      const w = world({ env, reply: (c) => (/^(credentials_remove|close_then_unbind)$/.test(c) ? no : null) });
      await w.run("trUbKeep")(w.S, "okx__a2"); await w.tick(); const k = w.S.alertText; w.S.alertText = ""; await w.run("trUbClose")(w.S, "okx__a2", [], null, false); await w.tick();
      ok(env + ":解除帳戶被擋下(另一個帳戶在解)→ 講是哪一個,不講一般失敗句", /^macct\.rej\.unbindBusy\{/.test(k) && /^macct\.rej\.unbindBusy\{/.test(w.S.alertText), [k, w.S.alertText]); }
    { const w = world({ env, up: false, hold: ["amounts"] }); w.saveStart("okx__a2"); await w.tick(); w.$("del-scrim").hidden = true;
      w.run("trUbClose")(w.S, "okx__a2", [], null, false); await w.tick(); w.held[0].go(); await w.tick();
      ok(env + " P1-1:存檔在途時按平倉並解除 → 不送 resume", !w.cmds().some((c) => c.startsWith("resume")), w.cmds()); }
    // 失敗句:看著那個帳戶時頁首要看得到
    { const w = world({ env, reply: (c) => (c === "halt" ? { ok: false, error: "x", kind: "undelivered" } : null) }); w.S.scope = "okx__a2"; w.pause("okx__a2"); await w.tick();
      ok(env + ":看著這個帳戶、暫停失敗 → 頁首原因那一段講得到;回到全部帳戶只留在那一列", w.run("trHeadAlert(TR)") !== "" && ((w.S.scope = null), w.run("trHeadAlert(TR)") === ""), w.S.acctErr); }
  }
  // 程式稽核 P3:解除框的「到{app} app 自己平」講交易所,不講帳戶暱稱或內部代號
  { const w = world({ env: "local", a2: { name: "我的副帳" } }), v = w.run('[trUbApp("okx__a2"), trUbVenue("okx__a2"), trUbVenue("okx")]');
    ok("解除框的交易所名:帳戶 id 進來也講交易所(OKX),不帶帳戶名", v[0] === v[2].trim() && v[1] === v[2] && !/副帳|__a/.test(v.join()), v); }
  // 存金額會不會送單:只看這個帳戶與整台的啟動等待
  { const w = world({ env: "local", a2: { halt: { halted: true, source: "web", at: 1 } } }); w.start("okx__a2"); await w.tick();
    const f = w.run("(id) => trLensRun({ id }, () => trStartPending(trPendHere(trReport())), () => null)");
    ok("帳戶視圖只看自己的啟動等待;單帳戶看整台那一格", f("okx__a2") === true && f("okx__a3") === false && w.run("trPendHere({})") === null); }
  // R7.6:計畫句的支數不算「不會恢復」的帳戶;策略組合表底的合計照舊全算
  { const n = (check) => { const w = world({ env: "local" }), H = "hyperliquid__a2"; w.report.config.allocations = { a: { binance: 5 }, b: { [H]: 7 } }; w.report.config.amounts = { a: 5, b: 7 }; w.S.list = [{ name: "a", symbol: "BTCUSDT" }, { name: "b", symbol: "ETHUSDT" }];
      w.report.account.venues[H] = { ok: true, api_wallet: { agent_check: check, valid_until: 4e15, checked_at: T0 / 1000 - 600 } }; w.report.trade_accounts.splice(1, 9, { id: H, name: "海", bound: true, halt: {} });
      return [w.run("trPlanTotal(trWholeAmounts(trReport()), true)").n, w.run("trPlanTotal({ a: 5, b: 7 })").n]; };
    ok("R7.6:計畫句的支數不算「不會恢復」的帳戶,策略組合表底的合計照舊", J([n("gone"), n("ok")]) === J([[1, 2], [2, 2]]), [n("gone"), n("ok")]); }
  // R7.6:整台的暫停解了、一個帳戶都不會恢復(機器留著它們的暫停)→「啟動中…」當場收掉,不等到逾時再說沒送到
  { const run = async (check) => { const w = world({ env: "local" }), H = "hyperliquid__a2"; w.report.halt = { halted: true, source: "web", at: 1 };
      w.report.account.venues[H] = { ok: true, api_wallet: { agent_check: check, valid_until: 4e15, checked_at: T0 / 1000 - 600 } }; w.report.trade_accounts.splice(0, 9, { id: H, name: "海", bound: true, halt: { halted: true, source: "portfolio", at: 3, reason: "Hyperliquid (" + H + "): x [hl_agent_gone]" } });
      w.start(null, "resume_wait"); await w.tick(); w.run("trPendingCheck")(); const before = !!w.S.pending; w.report.halt = { halted: false }; w.run("trPendingCheck")(); return [before, !!w.S.pending, w.S.alertText || ""]; };
    const a = await run("gone"), b = await run("ok");
    ok("R7.6:一個帳戶都不會恢復,整台的暫停解了就算啟動完成;錢包是好的照舊等帳戶起來", J(a) === J([true, false, ""]) && J(b) === J([true, true, ""]), [a, b]); }
  console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  測試本身出錯 " + e.stack); process.exit(1); });
