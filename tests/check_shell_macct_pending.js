// 多帳戶的在途指令,每個帳戶各一格(程式稽核 ma-ui-026 P1-1、P2-1、P2-2):整支 trade.js 真的跑起來,只換掉送指令、讀狀態、確認框與時鐘。
//   P1-1  存金額在途時按暫停:回條到了不得再送 resume／restart_reconciler(雲端、本機;暫停回條先到或後到;整台暫停;選單列暫停)
//   P2-1  啟動等待中,列尾與帳戶頁首都按得到暫停
//   P2-2  A 等待中,B 照常啟動;暫停回條到了、回報未更新前不重送、鈕停用;舊回報、逾時的字
// 跑法:node tests/check_shell_macct_pending.js
const { world, wholeFails, wholeFailOpt, playWholeFail, T0 } = require("./_macct_world.js");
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
    // 雲端指令通道斷線:啟動與答帳戶不排進佇列(通道一通就會開始下單),講送不出去;暫停照送。這台電腦的指令沒被取走會收回,照送
    { const deaf = () => { const w = world({ env, a2: H }); w.report.command_listener = { alive: false }; return w; }, a = deaf(); a.start("okx__a2"); await a.tick(); a.pause("okx__a3"); await a.tick();
      const b = deaf(), said = []; b.run("trSaveStart")(b.S, { sending: null, cmd: "resume_wait", how: "h", acct: null, redraw: (x) => said.push(x.err) }); await b.tick(); const c = await deaf().run("trSend")(a.S, "book_account_confirm", { account: "okx__a2", same: true });
      ok(env + " 指令通道斷線:" + (env === "cloud" ? "啟動、整台啟動、答帳戶都不送,暫停照送" : "照送(沒被取走的會收回)"), env === "cloud" ? J(a.cmds()) === J(["halt:okx__a3"]) && !b.cmds().length && c.ok === false && b.run("trSendError")(c, "start", "cloud") === "tr.cloud.cmdUnavailable" && a.S.pendBy && !a.S.pendBy.okx__a2 : a.cmds()[0] === "resume:okx__a2" && b.cmds()[0] === "resume_wait", [a.cmds(), b.cmds(), c, said]); }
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
      ok(env + " P2-2:等到逾時、帳戶停著但那是按下之前的暫停 → 鈕放開、照樣出句(R7.13:不能因為它停著就不出聲);啟動也還沒結果,不說死「還在交易」(§20.3)", r.busy === false && r.act === "pause" && r.err === (env === "cloud" ? "tr.cloud.cmdUnknown" : "tr.ov.evHaltUnsure \u00b7 tr.ov.evHaltUnsureNotetr.ov.evHaltUnsureKey") && !w.S.alertText, [r.err, w.S.alertText]); }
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
      await w.run("trUbKeep")(w.S, "okx__a2"); await w.tick(); const say = () => (w.run("trAcctSay")(w.S, "okx__a2") || {}).text || "", k = say(); w.run("trAcctSaySet")(w.S, "okx__a2", ""); await w.run("trUbClose")(w.S, "okx__a2", [], null, false); await w.tick();
      ok(env + ":解除帳戶被擋下(另一個帳戶在解)→ 講是哪一個,不講一般失敗句;寫在那個帳戶自己那一列,不佔整台那一格(八-2)", !w.S.alertText && /^macct\.rej\.unbindBusy\{/.test(k) && /^macct\.rej\.unbindBusy\{/.test(say()), [k, say(), w.S.alertText]); }
    { const w = world({ env, up: false, hold: ["amounts"] }); w.saveStart("okx__a2"); await w.tick(); w.$("del-scrim").hidden = true;
      w.run("trUbClose")(w.S, "okx__a2", [], null, false); await w.tick(); w.held[0].go(); await w.tick();
      ok(env + " P1-1:存檔在途時按平倉並解除 → 不送 resume", !w.cmds().some((c) => c.startsWith("resume")), w.cmds()); }
    // 失敗句:看著那個帳戶時頁首要看得到
    { const w = world({ env, reply: (c) => (c === "halt" ? { ok: false, error: "x", kind: "undelivered" } : null) }); w.S.scope = "okx__a2"; w.pause("okx__a2"); await w.tick();
      ok(env + ":看著這個帳戶、暫停失敗 → 頁首原因那一段講得到;回到全部帳戶只留在那一列", w.run("trHeadAlert(TR)") !== "" && ((w.S.scope = null), w.run("trHeadAlert(TR)") === ""), w.S.acctErrs); }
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
      w.start(null, "resume_wait"); await w.tick(); w.run("trPendingCheck")(); const before = !!w.S.pending; w.adv(16000); w.report.halt = { halted: false }; w.report.reported_at = w.now() / 1000; w.run("trPendingCheck")(); return [before, !!w.S.pending, w.S.alertText || ""]; };
    const a = await run("gone"), b = await run("ok");
    ok("R7.6:一個帳戶都不會恢復,整台的暫停解了就算啟動完成;錢包是好的照舊等帳戶起來", J(a) === J([true, false, ""]) && J(b) === J([true, true, ""]), [a, b]); }
  // 稽核 P3-6:整台本來就沒暫停(對帳器停著、重開停著),回條一到手上還是舊回報 → 等回條之後才產生的回報再收;沒收到回條也不收
  for (const env of ["local", "cloud"]) { const H = "hyperliquid__a2", w = world({ env, hold: ["resume"] }), chk = () => { w.run("trPendingCheck")(); return !!w.S.pending; };
    const at = () => { w.report.reported_at = w.st.cloud.reported_at = w.now() / 1000; };
    w.report.account.venues[H] = { ok: true, api_wallet: { agent_check: "gone", valid_until: 4e15, checked_at: T0 / 1000 - 600 } }; w.report.trade_accounts.splice(0, 9, { id: H, name: "海", bound: true, halt: { halted: true, source: "portfolio", at: 3, reason: "Hyperliquid (" + H + "): x [hl_agent_gone]" } });
    w.start(null); await w.tick(); w.adv(30000); at(); const noAck = chk(); w.held[0].go(); await w.tick(); const old = chk(); w.adv(30000); at(); const fresh = chk();
    ok(env + " P3-6:一個帳戶都不會起來時,沒收到回條不收、手上還是舊回報不收,新回報到了才收、不出紅字", J([noAck, old, fresh, w.S.alertText || ""]) === J([true, true, false, ""]), [noAck, old, fresh, w.S.alertText]); }
  // 稽核 P3-1:先存金額再啟動,啟動帶著存檔那一刻的暫停次數(主行程回的),存檔途中別處按的暫停才比得出來
  { const go = async (o) => { const w = world({ env: "local", ...o }); w.run("trSaveStart")(w.S, { sending: { a: 9 }, cmd: "resume_wait", how: "h", acct: null, redraw() {} }); await w.tick(); return w.sent.find((x) => x[0] === "resume_wait"); };
    const a = await go({ reply: (c) => (c === "amounts" ? { ok: true, stops: 3 } : { ok: true, result: {} }) }), b = await go({ env: "cloud", reply: () => ({ ok: true, result: {} }) });
    ok("P3-1:啟動帶存檔那一刻的暫停次數;雲端沒有這個數字、不帶", !!a && a[3] === "h" && a[4] === 3 && !!b && b[4] === undefined, [a, b]); }
  // 每個帳戶的失敗句各一份:操作 B 不洗掉 A 的;再操作 A 才收 A 的;帳戶解除了就丟(加回來可能是同一個 id)
  { const w = world({ env: "local", reply: (c, x) => (c === "halt" && x.account === "okx__a2" ? { ok: false, error: "x", kind: "undelivered" } : null) }), e = (id) => { const r = w.row(id); return !!(r && r.err); };
    w.pause("okx__a2"); await w.tick(); const a = e("okx__a2"); w.pause("okx__a3"); await w.tick(); const b = [e("okx__a2"), e("okx__a3")]; w.run("trAcctAct")("binance", "pause"); const c = e("okx__a2"); w.run("trPendingCheck")(); const d = e("okx__a2");
    const gone = w.report.trade_accounts.splice(1, 1)[0]; w.run("trPendingCheck")(); w.report.trade_accounts.splice(1, 0, gone); const g = e("okx__a2");
    ok("失敗句每個帳戶各一份:操作別的帳戶不洗掉;帳戶解除後不留給之後同一個 id 的", J([a, b, c, d, g]) === J([true, [true, false], true, true, false]), [a, b, c, d, g]); }
  { const w = world({ env: "local", reply: () => ({ ok: false, error: "x", kind: "undelivered" }) }); w.pause("okx__a2"); await w.tick(); w.pause("okx__a3"); await w.tick(); const two = [!!w.row("okx__a2").err, !!w.row("okx__a3").err]; w.run("trSlotAlert")(w.S, "okx__a2", "");
    ok("…兩個都失敗就兩列都寫;收掉一個不動另一個", J([two, !!w.row("okx__a2").err, !!w.row("okx__a3").err]) === J([[true, true], false, true]), two); }
  // 整台暫停沒送到:之後每個帳戶都停了,句子收掉(R7.14);等待照舊只看整台的暫停
  for (const env of ["local", "cloud"]) { const own = () => ({ halted: true, source: "web", at: T0 / 1000 - 60 }), all = (w) => { w.report.trade_accounts.forEach((a) => { a.halt = own(); }); w.report.reported_at = w.st.cloud.reported_at = T0 / 1000 + 5; };   // 按下之後的回報
    const w = world({ env, reply: () => ({ ok: false, error: "x", kind: "undelivered" }) }); w.pauseAll(); await w.tick(); const s0 = w.S.alertText; all(w); w.run("trPendingCheck")(); const s1 = w.S.alertText; w.report.halt = own(); w.run("trPendingCheck")(); const s2 = w.S.alertText;
    const v = world({ env }); v.pauseAll(); await v.tick(); all(v); v.run("trPendingCheck")(); const p1 = !!v.S.pending; v.report.halt = own(); v.run("trPendingCheck")(); const p2 = !!v.S.pending;
    ok(env + ":每個帳戶都停了 → 「整台暫停沒送到」收掉;等待不當成等到了,整台的暫停出現才收", !!s0 && s1 === "" && s2 === "" && p1 && !p2, [s0, s1, s2, p1, p2]); }
  /* ── ma-manage R7.14 第 3 題、R7.15:整台暫停沒送到、啟動又生效 → 句子跟著鈕走。共用樣本 fixtures/macct_whole_fail.json(網頁跑同一份):
     press = 按下那一刻(cmd、whole 整台停著、halted 自己停著的帳戶、start 被蓋掉的啟動後來怎樣),sent／started = 之後各自按過暫停／啟動的列,failed(可省)= 自己按了暫停、又沒送到的;時間 now±秒、close_id 寫 ca±秒,都從按下起算。
     press.reply = 主機回了什麼(有這格就是送到了;ma-manage R7.17),從按下等滿 60 秒才看;press.only = 只在雲端跑;press.at = 按下後第幾秒看(沒寫 = 60 秒之後)。
     expect:kept = 記錄還在;waiting = 還在「暫停中…」(有寫才看);寫哪一句 —— "say" 原本那句、"undone" = 平倉沒有完成,部位可能還在、"unknown" = 可能已執行、"" 不寫;
     ["帳戶代號", …] = 點名那句(沒送到,這幾個還在交易),照帳戶表的順序;"maybe" = 按暫停時啟動還沒結果,「暫停可能沒有生效 · …」(按平倉的是「平倉可能沒有執行 · …」),{ maybe: ["帳戶代號", …] } = 前面加名字的同一句(designer topbar-running §20.3);head = 全部帳戶的總覽頁首(只列「列上寫不出來」的)、other = 其他分頁與策略組合頁的頁首、rows = 總覽每一列、scoped = 選進那個帳戶的頁首。
     press.solo = 只有一個帳戶(回報沒有 trade_accounts;rows、scoped 是空的);press.start_acct = 按暫停前啟動的是哪一個帳戶(沒寫 = 整台)。
     expect.btn(可省)= 鈕(§20.2):head = 看全部帳戶時頁首那顆("pause"、"start"、"" 沒有),word = 頂列與句子前面有沒有狀態詞(紅記號不算,看 dots),rows = 每一列列尾,heads = 選進那個帳戶的頁首(兩顆寫「出口+pause」),
     sp = 策略頁頁頭(多帳戶看 okx__a3;在 check_shell_sp_acct.js 跑)
     expect.words(可省)= 帳戶表每一列的狀態(fixtures/macct_row_states.json 的詞碼):句子管到的帳戶寫 may(可能仍在下單),不寫「已暫停」「已自動暫停」,寫在頁首時也一樣。
     expect.dots(跟 words 一起出現)= 那一列的圓點:"red"、"grey"、"none";寫 may 的都是紅點 */
  { const FX = wholeFails();
    for (const env of ["local", "cloud"]) { const off = [];
      for (const c of FX) { if (c.press.only && c.press.only !== env) continue; const rp = c.press.reply, solo = !!c.press.solo, w = world(wholeFailOpt(c, env)), text = await playWholeFail(w, c, env, rp), ids = (c.report.trade_accounts || []).map((a) => a.id), per = (f) => ids.reduce((o, id) => Object.assign(o, { [id]: f(id) }), {});
        // 照名字切開:「A、B：可能…」與「沒送到，A、B還在交易」都是點名
        const names = (x) => { const nm = (id) => w.run("(id) => trAcctList(trReport(), (v) => trVenueLabel(v, true)).find((a) => a.id === id).name")(id), l = x.trim().split("\u3001"); return ids.filter((id) => l.includes(nm(id))); };
        const MB = /^tr\.ov\.ev(Halt|Close)Unsure \u00b7 tr\.ov\.ev\1Unsure(Note|Unx|Deaf)(tr\.ov\.evHaltUnsureKey)?$/;
        const kind = (x) => { const m = /^tr\.cmdNotDeliveredIn(?:Unx)?(.*)$/.exec(x || ""), i = (x || "").indexOf("\uff1a"), q = i >= 0 ? MB.exec(x.slice(i + 1)) : MB.exec(x || ""), cl = c.press.cmd === "close_all" && !(c.failed || []).length ? "Close" : "Halt";
          return m ? names(m[1]) : q && q[1] !== cl ? "?" + x : q && i >= 0 ? { maybe: names(x.slice(0, i)) } : q ? "maybe" : x === text ? "say" : x === "tr.ov.evCloseAllFailAny" ? "undone" : x === "tr.cloud.cmdUnknown" ? "unknown" : x ? "?" + x : ""; };
        const at = (id, tab, view) => { Object.assign(w.S, { scope: id, tab, view }); const x = id && view === "tr" ? w.run("trLensRun")({ id }, () => w.run("trHeadAlert")(w.S)) : w.run("trHeadAlert")(w.S); Object.assign(w.S, { scope: null, tab: "over", view: "tr" }); return kind(x); };
        const got = { kept: !!w.S.alertText, ...("waiting" in c.expect ? { waiting: !!w.S.pending } : {}), head: at(null, "over", "tr"), other: at(null, "pos", "tr"), rows: per((id) => { const x = w.row(id); return x.err === (x.why || null) || !x.err ? kind(x.err) : "why≠err"; }), scoped: per((id) => at(id, "over", "tr")) };
        const want = Object.assign({}, c.expect); delete want.btn; delete want.words; delete want.dots;
        // 頂列不寫「沒有在下單」又在頁首說它可能還在下單(§20.4)
        { const both = ids.filter((id) => { Object.assign(w.S, { scope: id, tab: "pos", view: "tr" }); const x = w.run("trTopView")().top; Object.assign(w.S, { scope: null, tab: "over" }); return x === "tr.s.notTrading" && w.run("trStillSay")(w.S, w.A(id)); }); if (both.length) off.push([c.name, "頂列寫沒有在下單", both]); }
        if (c.expect.words) { const ws = per((id) => { const x = w.row(id), v = w.run("trAcctRowView")(w.S.st, w.A(id)); return v.still && x.w !== w.run("trAcctWord")(v.word) ? "詞不一樣:" + x.w : v.word; }), ds = per((id) => w.row(id).dot); ok(env + " 列的狀態:" + c.name, J(ws) === J(c.expect.words) && J(ds) === J(c.expect.dots), [ws, ds]);
          // 頂列:選了哪個帳戶就看它的紅點;看全部時有一個紅就留著紅記號
          const top = (id) => { Object.assign(w.S, { scope: id, tab: "pos", view: "tr" }); const x = w.run("trTopView")(); Object.assign(w.S, { scope: null, tab: "over" }); return !!x.mark && x.mark === "bad"; };
          ok(env + " …頂列的紅記號跟那一列一樣", J(per(top)) === J(per((id) => c.expect.dots[id] === "red")), per(top)); }
        if (!text || J(got) !== J(want) || J(at(null, "over", "po")) !== J(want.other) || (!solo && J(at(ids[0], "over", "po")) !== J(want.other)) || ids.some((id) => at(id, "pos", "tr") !== want.scoped[id])) off.push([c.name, got, at(null, "over", "po")]);
        const B = c.expect.btn; if (!B) continue;
        /* 鈕與狀態詞(designer topbar-running §20.2):真的畫頁首,看鈕上的字;照字再真的按一次,開的框要是同一件事 */
        const paint = (id) => { Object.assign(w.S, { scope: id, tab: "pos", view: "tr" }); w.run("trPaintHead")(); const g = w.$("tr-go"), x = w.$("tr-acct-exit"), cfg = w.$("tr-go-cfg"), one = cfg && cfg.dataset.go === "amt" ? "amt" : !g || g.hidden ? "" : g.disabled ? "disabled" : g.dataset.scope ? g.dataset.act : { "tr.stop": "pause", "tr.start": "start", "tr.acct.btn": "confirm" }[g.textContent] || g.textContent; return { g, out: (x && id ? x.dataset.act + "+" : "") + one, desc: w.$("tr-desc").hidden ? "" : w.$("tr-desc").textContent }; };
        w.$("del-scrim").hidden = true; const h = paint(null), top = w.run("trTopView")().cell, word = !!top.word || (!!top.dot && top.dot !== "bad") || /^tr\.(s\.off|halted|notStarted|head\.pausedAll)|^env\.st/.test(h.desc);
        const btn = { head: h.out, ...("word" in B ? { word } : {}), ...(B.rows ? { rows: per((id) => w.row(id).act), heads: per((id) => paint(id).out) } : {}) }, wb = Object.assign({}, B); delete wb.sp;
        if (B.head && B.head !== "amt") { const n = w.boxes.length; w.run("(f) => { trAskStart = () => f('start'); trAskAccount = () => f('confirm'); }")((x) => w.boxes.push({ title: x })); paint(null).g.click(); const box = w.boxes[n]; btn.click = !box ? "" : /stop/i.test(box.title) ? "pause" : box.title; wb.click = B.head; }
        // 有任何一顆〔暫停下單〕是跟著句子來的:點開機提醒不跳啟動框,儲存列也不導去啟動
        Object.assign(w.S, { scope: null, tab: "over", view: "tr" }); const any = [B.head].concat(Object.values(B.rows || {}), Object.values(B.heads || {})).some((x) => /pause/.test(x || "")), cs = w.run("trWith")(w.S, () => w.run("trBootFacts")(w.S).canStart), ck = w.run("trCfgGoKey")(false);
        if (any && (cs || ck)) off.push([c.name, "自己跳的啟動框", cs, ck]); if (process.env.SHOW) console.log(env, c.name, any, cs, ck);
        if (J(btn) !== J(wb)) off.push([c.name, "鈕", btn, h.desc, top]); }
      ok(env + " R7.14、R7.15 整台暫停沒送到的句子寫在哪、寫哪一句、什麼時候收;鈕跟著句子(" + FX.length + " 筆)", FX.length === 108 && !off.length, off); }
    { const css = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"); ok("頁首與帳戶列的句子最後一行不只剩一個字(text-wrap: pretty,§20.4)", [/^\.main-head-desc\.wrap \{[^}]*\}/m, /^\.ar \.err \{[^}]*\}/m].every((re) => /text-wrap: pretty/.test((re.exec(css) || [""])[0]))); }
    // 帳戶讀不到帳、下單程式又沒心跳,頁首還說可能在下單:頂列寫「連接失敗」,不寫「沒有在下單」;句子收掉後照舊(§20.4)
    for (const env of ["local", "cloud"]) for (const [i, how] of [[88, "帳戶自己停著"], [106, "整台停著"]]) { const c = JSON.parse(JSON.stringify(wholeFails()[i])), a = c.report.trade_accounts[1]; a.alive = false;
      const w = world(wholeFailOpt(c, env)); await playWholeFail(w, c, env); Object.assign(w.S, { scope: "okx__a2", tab: "pos", view: "tr" }); const top = () => { const x = w.run("trTopView")(); return [x.top, x.mark, w.row("okx__a2").w, w.row("okx__a2").dot]; }, on = top(); w.run("trAlert")(""); const off = top();
      ok(env + " " + how + "、讀不到帳、下單程式沒心跳:頂列寫「連接失敗」", J(on) === J(["cx.failShort", "bad", "cx.failShort", "red"]) && off[1] === "bad", [on, off]); }
    // 頁首有〔暫停下單〕、那句也在:讀不到滿 30 分的帳戶,頂列寫「連接失敗」。句子收掉後照舊寫「沒有在下單」
    for (const env of ["local", "cloud"]) { const top = async (i, f) => { const c = JSON.parse(JSON.stringify(wholeFails()[i])); f(c.report.trade_accounts[1], c.report); const w = world(wholeFailOpt(c, env)); await playWholeFail(w, c, env); Object.assign(w.S, { scope: "okx__a2", tab: "pos", view: "tr" });
        const at = () => { const x = w.run("trTopView")(); const l = w.row("okx__a2"), h = w.run("trAcctRowView")(w.S.st, w.A("okx__a2")).headAct; w.run("trPaintHead")(); return [x.top, x.mark, l.w, l.dot, l.act, l.why, h, /notTrading/.test(w.$("tr-desc").textContent)]; }, on = at(); w.run("trAlert")(""); return [on, at()]; };
      const got = [await top(16, () => {}), await top(18, () => {})], W = (act) => ["red", act, "macct.why.unread", "pause"], one = [["cx.failShort", "bad", "tr.cloud.mayTrade", ...W("pause"), false], ["tr.s.notTrading", "bad", "tr.s.notTrading", ...W("none"), true]];
      ok(env + " 讀不到滿 30 分、暫停沒送到:頂列寫「連接失敗」,列上寫「可能仍在下單」,列尾〔暫停下單〕,紅點與原因不變;句子收掉後都寫「沒有在下單」、列尾沒有鈕", J(got) === J([one, one]), got); }
    // 同一列從鈕走到送出:現有的帳戶暫停框,送出的只停它;有沒有 caps.start_one 都一樣。帳戶已經不在就不送
    for (const env of ["local", "cloud"]) for (const caps of [null, { accounts: 1, start_one: 1 }]) for (const how of ["whole", "own", "gone"]) { const c = JSON.parse(JSON.stringify(wholeFails()[16])); if (caps) c.report.caps = caps; if (how === "own") c.failed = ["okx__a2"];
      const w = world(wholeFailOpt(c, env)); await playWholeFail(w, c, env); Object.assign(w.S, { scope: null, tab: "over", view: "tr" }); w.$("del-scrim").hidden = true; w.boxes.length = 0; const n = w.sent.length, l = w.row("okx__a2"), b = w.run("trAcctTbl")(w.run("trAcctTblRows(trReport())")).all().find((x) => x.dataset.fk === "macct-act:okx__a2");
      if (b) b.click(); const box = w.boxes[0]; if (how === "gone") { w.report.trade_accounts = w.report.trade_accounts.filter((x) => x.id !== "okx__a2"); delete w.report.venues.okx__a2; } if (box) box.onOk(); await w.tick(); const out = w.sent.slice(n).map((x) => [x[0], x[1].account || null, x[1].accounts || null]);
      ok(env + (caps ? " 一次只啟動一個帳戶" : " 舊主機") + "、讀不到滿 30 分、暫停沒送到(" + how + "):列尾〔暫停下單〕→ 那個帳戶的暫停框 → " + (how === "gone" ? "帳戶不在了,不送" : "只停它"), l.w === "tr.cloud.mayTrade" && l.act === "pause" && !l.off && w.boxes.length === 1 && /pauseTitle/.test(box.title) && /okx__a2|OKX/.test(box.title) && J(out) === J(how === "gone" ? [] : [["halt", "okx__a2", null]]), [l, box && box.title, out]); }
    for (const env of ["local", "cloud"]) for (const how of ["bound", "list"]) { const c = JSON.parse(JSON.stringify(wholeFails()[16])), w = world(wholeFailOpt(c, env)); await playWholeFail(w, c, env); if (how === "bound") w.A("okx__a2") && (w.report.trade_accounts.find((x) => x.id === "okx__a2").bound = false); else w.report.trade_accounts = w.report.trade_accounts.filter((x) => x.id !== "okx__a2");
      const l = w.row("okx__a2"); ok(env + " 同一列、帳戶確定不在(" + how + "):不寫「可能仍在下單」、列尾沒有〔暫停下單〕", !l || (l.w !== "tr.cloud.mayTrade" && l.act !== "pause"), l); }
    for (const env of ["local", "cloud"]) { const c = JSON.parse(JSON.stringify(wholeFails()[16]).split("okx__a2").join("hyperliquid__a2")), a = c.report.trade_accounts[1]; delete a.outage; a.account.api_wallet = { agent_check: "gone", valid_until: T0 * 1000 + 9e9, checked_at: T0 / 1000 - 600 }; a.venue = "hyperliquid"; const ac = c.report.account; if (ac && ac.venues) ac.venues.hyperliquid__a2 = a.account;
      const w = world(wholeFailOpt(c, env)); await playWholeFail(w, c, env); Object.assign(w.S, { scope: "hyperliquid__a2", tab: "pos", view: "tr" }); const at = () => { const x = w.run("trTopView")(); return [x.top, x.mark, w.row("hyperliquid__a2").w]; }, on = at(); w.run("trAlert")(""); const off = at();
      ok(env + " API 錢包失效、暫停沒送到:頂列寫那一列的詞「連接失敗」", J([on, off]) === J([["cx.failShort", "bad", "cx.failShort"], ["tr.s.notTrading", "bad", "cx.failShort"]]), [on, off]); }
    // 啟動還在路上、暫停沒送到:句子一出現,灰的〔啟動中…〕就拿掉,只留一顆〔暫停下單〕;還沒按暫停時照舊是〔啟動中…〕加文字鈕(§20.4)
    for (const env of ["local", "cloud"]) for (const one of [null, "okx__a2"]) { const H = { halted: true, source: "reconciler", at: T0 / 1000 - 600 }, w = world({ env, hold: ["resume"], report: one ? {} : { halt: H }, a2: one ? { halt: H } : {}, reply: (c) => (c === "resume" ? null : { ok: false, error: "x", kind: "undelivered" }) });
      const look = () => { Object.assign(w.S, { scope: one, tab: "pos", view: "tr" }); w.run("trPaintHead")(); const g = w.$("tr-go"); return [g.textContent, g.disabled || g.cls && g.cls.has("is-busy") || g.classList.contains("is-busy"), !!w.run("$")("tr-go-stop")]; };
      w.start(one); await w.tick(); const a = look(); if (one) w.pause(one); else w.pauseAll(); await w.tick(); const b = look();
      ok(env + (one ? " 一個帳戶" : " 整台") + "啟動還在路上、暫停沒送到:只有〔暫停下單〕,沒有〔啟動中…〕", a[0] === "tr.starting" && a[2] === true && b[0] === (one ? "tr.stopKeep" : "tr.stop") && !b[1] && !b[2], [a, b]); }
    // 那一列自己又失敗:寫它自己的,別列照寫整台那句;那一列按了啟動也不再寫整台那句;帳戶自己那句收掉後不會跑回整台那句
    for (const env of ["local", "cloud"]) { const w = world({ env, hold: ["resume"], report: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } }, reply: (c, a) => (c === "resume" ? null : { ok: false, error: a.account ? "RuntimeError: y" : "x", kind: a.account ? "rejected" : "undelivered" }) });
      w.start(null); await w.tick(); w.pauseAll(); await w.tick(); const whole = w.S.alertText; w.held[0].go(); await w.tick(); w.report.halt = {}; w.run("trPendingCheck")(); const e = () => ["binance", "okx__a2", "okx__a3"].map((id) => (w.row(id).err === whole ? "W" : w.row(id).err ? "O" : "-")).join("");
      const a = e(); w.pause("okx__a2"); await w.tick(); const b = e(); w.run("trAcctSaySet")(w.S, "okx__a2", ""); const c = e(); w.start("okx__a3"); await w.tick(); const d = e(); w.run("trSlotSet")(w.S, "okx__a3", null); const f = e();
      ok(env + " R7.14 各列按過暫停／啟動之後照它自己的結果寫,不再回到整台那句", J([a, b, c, d, f]) === J(["WWW", "WOW", "W-W", "W--", "W--"]), [whole, a, b, c, d, f]); }
    // 沒有啟動在途(從別處停的):按之前就停著的那個帳戶不擋,其他都停了就收;暫停沒帶時間也算
    { const w = world({ env: "local", a2: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } }, reply: () => ({ ok: false, error: "x", kind: "undelivered" }) }); w.pauseAll(); await w.tick(); const a = !!w.S.alertText;
      w.report.reported_at = T0 / 1000 + 5; w.raw("binance").halt = { halted: true, source: "web" }; w.run("trPendingCheck")(); const b = !!w.S.alertText; w.raw("okx__a3").halt = { halted: true, source: "web" }; w.run("trPendingCheck")(); ok("R7.14 沒有啟動在途:其他帳戶都停了就收,只停一個不收", a && b && !w.S.alertText, [a, b, w.S.alertText]); }
    // 結果不明:等的時候照舊在頁首;到上限時每個帳戶都停了就不出句;沒停的寫在列上
    for (const stop of [true, false]) { const w = world({ env: "cloud", hold: ["resume"], report: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } }, reply: (c) => (c === "halt" ? { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" } : null) });
      w.start(null); await w.tick(); w.pauseAll(); await w.tick(); w.held[0].go(); await w.tick(); w.report.halt = {}; if (stop) w.report.trade_accounts.forEach((a) => { a.halt = { halted: true, source: "web", at: T0 / 1000 + 5 }; });
      w.run("trPendingCheck")(); const a = [!!w.S.pending, !!w.run("trHeadAlert")(w.S)]; w.adv(300000); w.run("trPendingCheck")();
      ok("R7.14 整台暫停結果不明、" + (stop ? "帳戶都停了 → 到上限不出句" : "還在下單 → 到上限寫在每一列"), J([a, !!w.S.pending, w.run("trHeadAlert")(w.S), w.row("okx__a2").err]) === J([[true, true], false, "", stop ? null : "tr.cloud.haltWaiting"]), [a, w.S.pending, w.S.alertText, w.row("okx__a2").err]); }
  }
  // 點名那句畫在頁首:紅字裡每個帳戶名是一顆鈕;點了只切過去、留在同一個分頁、焦點放〔暫停下單〕,不送任何指令(designer topbar-running §20)
  { const NO = { ok: false, error: "x", kind: "undelivered" }, HT = (x) => Object.assign({ halted: true, source: "web", at: T0 / 1000 - 60 }, x), BAD = { ok: false, ever_ok: true, error: { stage: "get_equity", type: "AuthError", msg: "401" } }, off = [], still = (x) => /^tr\.(cloud\.)?cmdNotDelivered$/.test(x || "");
    for (const env of ["local", "cloud"]) for (const [cmd, tab, view, unx, bad, names] of [["halt", "over", "tr", false, ["okx__a2"], ["okx__a2"]], ["halt", "pos", "tr", false, ["okx__a2", "okx__a3"], ["binance", "okx__a2", "okx__a3"]], ["close_all", "over", "tr", true, ["okx__a2"], ["okx__a2"]], ["close_all", "hist", "tr", true, ["okx__a2"], ["okx__a2"]], ["halt", "pos", "po", false, ["okx__a2"], ["binance", "okx__a2", "okx__a3"]]]) {
      const w = world({ env, reply: (c) => (c === cmd ? NO : null) }), one = unx || names.length === 1; w.report.account.read_at = T0 / 1000; for (const id of bad) { w.raw(id).account = BAD; w.report.account.venues[id] = BAD; }
      if (one) { w.raw("binance").halt = HT(); w.raw("okx__a3").halt = HT(unx ? { source: "reconciler", unexplained: [{ park_id: "p", account: "okx__a3" }] } : {}); }
      w.$("del-scrim").hidden = true; w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); const said = [], foc = []; w.El.prototype.focus = function () { foc.push(this.id + ":" + this.dataset.scope + ":" + this.dataset.act); }; w.run("(f) => { srSay = f; trPaint = trPaintHead; trOpen = async (tab) => { __S.view = 'tr'; __S.tab = tab; }; }")((x) => said.push(x));
      Object.assign(w.S, { tab, view }); w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd, {})], cmd); await w.tick(); w.run("trPendingCheck")(); w.run("trPaintHead")();
      const d = w.$("tr-desc"), red = d.querySelectorAll(".danger")[0], ln = d.querySelectorAll(".acct-ln"), key = "tr.cmdNotDeliveredIn" + (unx ? "Unx" : ""), line = key + names.join("\u3001") + " ", n = w.sent.length; if (ln.length) ln[ln.length - 1].click(); await w.tick();
      const got = [red && red.textContent, ln.map((b) => b.textContent), said.includes(line), w.S.scope, w.S.view, w.S.tab, w.sent.length - n, foc.slice(-1)], want = [line, names, true, names[names.length - 1], "tr", view === "po" ? "over" : tab, 0, ["tr-go:" + names[names.length - 1] + ":pause"]];
      if (J(got) !== J(want)) off.push([env, cmd, tab, view, got, want, said]); }
    // 從來沒按過整台暫停、只有一個帳戶自己沒送到:沒有帳戶表的分頁點名它,總覽寫在它那一列;等著的時候、停了之後都不列;只換分頁不念
    for (const env of ["local", "cloud"]) { const w = world({ env, hold: ["halt"] }), said = [], IN = (n) => "tr.cmdNotDeliveredIn" + n + " ", at = () => [["over", "tr"], ["pos", "tr"], ["set", "tr"], ["over", "po"]].map(([tab, view]) => { Object.assign(w.S, { tab, view }); w.run("trPaintHead")(); return w.run("trHeadAlert")(w.S); });
      w.pause("okx__a2"); await w.tick(); const wait = at(); w.held[0].go(NO); await w.tick(); w.run("(f) => { srSay = f; }")((x) => said.push(x)); const a = at(), err = w.row("okx__a2").err; w.raw("okx__a2").halt = HT({ at: T0 / 1000 + 5 }); w.report.reported_at = w.st.cloud.reported_at = T0 / 1000 + 6; w.run("trPendingCheck")(); const b = at(), n = IN(w.row("okx__a2").name);
      if (J([wait, a, b]) !== J([["", "", "", ""], ["", n, n, n], ["", "", "", ""]]) || !still(err) || said.length) off.push([env, "只有自己沒送到", wait, a, err, b, said]); }
    // 念的那句點全部還在交易的(列上寫了的也點);頁首沒點名時也用這句。列到的有一個對不上,整句用對不上那版,不只看第一個
    for (const env of ["local", "cloud"]) for (const bad of [true, false]) { const w = world({ env, reply: () => NO }), said = []; if (bad) { w.raw("okx__a2").account = BAD; w.report.account.read_at = T0 / 1000; w.report.account.venues.okx__a2 = BAD; } w.run("(f) => { srSay = f; }")((x) => said.push(x));
      w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); w.run("trPendingCheck")(); const nm = ["binance", "okx__a2", "okx__a3"].map((id) => w.row(id).name), head = w.run("trHeadAlert")(w.S);
      if (!said.includes("tr.cmdNotDeliveredIn" + nm.join("\u3001") + " ") || said.length !== 1 || head !== (bad ? "tr.cmdNotDeliveredIn" + nm[1] + " " : "")) off.push([env, "念全部", bad, said, head]); }
    { const w = world({ env: "local" }), T = w.run("(f) => { const o = trWholeSay; trWholeSay = f; const r = trWholeInParts(__S).map((x) => x.t).join(''); trWholeSay = o; return r; }"), k = "tr.cmdNotDelivered"; w.S.tab = "pos"; const got = [T((S, id) => (id === "okx__a3" ? k + "Unx" : k)), T(() => k)].map((x) => /^tr\.cmdNotDeliveredInUnx/.test(x)); if (J(got) !== J([true, false])) off.push(["第三個才對不上", got]); }
    // 從策略組合頁點、有沒存的金額:先問;還沒答、按取消都留在原頁,按了才換頁再切帳戶
    for (const env of ["local", "cloud"]) { const w = world({ env, reply: () => NO }), box = []; w.$("del-scrim").hidden = true; w.run("(f) => { confirmBox = f; trDraftUnsaved = () => true; trPaint = trPaintHead; trOpen = async (tab) => { __S.view = 'tr'; __S.tab = tab; }; }")((o) => box.push(o));
      w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); w.run("trPendingCheck")(); Object.assign(w.S, { view: "po", tab: "pos" }); w.run("trPaintHead")(); const ln = w.$("tr-desc").querySelectorAll(".acct-ln"), n = w.sent.length, at = () => [w.S.view, w.S.tab, w.S.scope || null], was = at(); ln[ln.length - 1].click(); await w.tick(); const held = at(); if (box[0]) box[0].onOk(); await w.tick();
      if (box.length !== 1 || J(held) !== J(was) || J(at()) !== J(["tr", "over", "okx__a3"]) || w.sent.length !== n) off.push([env, "沒存先問", box.length, was, held, at()]); }
    // 按之前就停著、啟動還沒結果:回報上還是停著(可能是舊的),句子說還在交易 → 鈕跟著句子給〔暫停下單〕,列與頁首都是,狀態詞寫可能仍在下單、紅點;更新的回報證實停了才換回〔啟動下單〕與「已暫停」
    for (const env of ["local", "cloud"]) { const w = world({ env, a2: { halt: HT() }, a3: { halt: HT() }, hold: ["resume"], reply: (c, x) => (c === "close_all" ? NO : null) }), foc = []; w.raw("binance").halt = HT(); w.run("trPaint = trPaintHead"); w.$("del-scrim").hidden = true; w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); w.El.prototype.focus = function () { foc.push(this.id + ":" + this.dataset.act); };
      const see = () => { w.run("trPaintHead")(); const r = w.row("okx__a2"), g = w.$("tr-go"); return [r.act, r.w, r.dot, w.run("trPaintHeadText") && w.$("tr-desc").textContent.split("tr.")[1], g && g.dataset.act]; };
      w.start(null); await w.tick(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "close_all", {})], "close_all"); await w.tick(); w.run("trPendingCheck")(); w.S.tab = "pos"; w.run("trPaintHead")(); const ln = w.$("tr-desc").querySelectorAll(".acct-ln"), n = w.sent.length; if (ln[1]) ln[1].click(); await w.tick();
      const a = see(), quiet = w.sent.length === n; w.run("trAcctAct")("okx__a2", "pause", w.$("tr-go")); const box = w.boxes[w.boxes.length - 1]; if (box) box.onOk(); await w.tick(); const sent = w.sent.slice(n).map((x) => x[0] + ":" + (x[1] || {}).account);
      w.run("trSlotSet")(w.S, "okx__a2", null); w.raw("okx__a2").halt = HT({ at: T0 / 1000 + 5 }); w.report.reported_at = w.st.cloud.reported_at = T0 / 1000 + 9; w.run("trPendingCheck")(); w.run("trPaintHead")(); const b = see();
      if (ln.length !== 3 || w.S.scope !== "okx__a2" || !quiet || J(a) !== J(["pause", w.run("trAcctWord")("may"), "red", (env === "cloud" ? "cloud.cmdNotDelivered" : "cmdNotDelivered"), "pause"]) || foc[0] !== "tr-go:pause" || J(sent) !== J(["halt:okx__a2"]) || b[0] === "pause" || b[1].indexOf(w.run("trAcctWord")("paused")) !== 0 || b[4] === "pause") off.push([env, "回報還寫停著", ln.length, a, foc, sent, b]); }
    // 焦點在帳戶名上,重畫後還在同一個名字:還焦點那一刻,鈕要已經接在頁面那一行裡(沒接上的節點收不到焦點)
    for (const view of ["tr", "po"]) { const w = world({ env: "local", reply: () => NO }), host = w.$(view === "po" ? "po-desc" : "tr-desc"), foc = []; w.El.prototype.contains = function (n) { for (; n; n = n.parent) if (n === this) return true; return false; }; w.El.prototype.focus = function () { if (host.contains(this)) foc.push(this.dataset.ln); };
      w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); w.run("trPendingCheck")(); Object.assign(w.S, { view, tab: "pos" }); const paint = () => w.run(view === "po" ? "trPaintPoDesc" : "trPaintHead")(); paint(); const old = host.querySelectorAll(".acct-ln")[1]; w.run("document").activeElement = old; paint();
      if (J(foc) !== J(["okx__a2"]) || host.querySelectorAll(".acct-ln").includes(old)) off.push([view, "重畫後焦點", foc]); }
    // 已經解除連接的、句子不是暫停那一類的,不點名(自己那則還留著也一樣)
    for (const env of ["local", "cloud"]) { const w = world({ env, reply: () => NO }), S = w.S, key = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered", at = () => w.run("trHeadAlert")(S); w.pause("okx__a2"); await w.tick(); S.tab = "pos"; const a = at(); S.acctErrs.okx__a2.want = "running"; const b = at(); S.acctErrs.okx__a2.want = "halted"; w.raw("okx__a2").bound = false; const c = at();
      if (J([a, b, c]) !== J(["tr.cmdNotDeliveredInokx__a2 ", "", ""]) || S.acctErrs.okx__a2.text !== key) off.push([env, "解除的、不是暫停的", a, b, c]); }
    // 設定分頁那一列自己會念(role=alert):頁首不再念;換到別的分頁也不補念
    { const w = world({ env: "local", reply: () => NO }), said = []; w.run("(f) => { srSay = f; }")((x) => said.push(x)); Object.assign(w.S, { scope: "okx__a2", tab: "set" }); w.pause("okx__a2"); await w.tick(); said.length = 0; w.run("trPaintHead")(); w.S.tab = "pos"; w.run("trPaintHead")(); if (said.filter(still).length) off.push(["設定分頁念兩次", said]); }
    // 兩處計數、提示不照舊回報講:帳戶選單的「N 個沒在下單」、切換器的「已暫停」
    for (const env of ["local", "cloud"]) { const w = world({ env, a2: { halt: HT() }, a3: { halt: HT({ source: "reconciler" }) }, hold: ["resume"], reply: () => NO }); w.raw("binance").halt = HT(); const see = () => { w.run("trPaintAcctTrig")(); const c = w.run("trTopView")().cell; return [w.$("tr-acct-trig").attrs["aria-label"], c.word, c.dot, w.run("trWith")(w.S, () => w.run("trBootFacts")(w.S).canStart)]; }, a = see(); w.start("okx__a2"); await w.tick(); w.pause("okx__a2"); await w.tick(); const b = see();
      if (!/"n":3/.test(a[0]) || !a[1] || !/"n":2/.test(b[0]) || b[1] || b[2] !== "bad" || a[3] !== true || b[3] !== false) off.push([env, "計數與提示", a, b]); }
    // 字:都是模擬帳戶不叫人撤銷金鑰;平倉、有帳戶對不上就不叫人再按平倉;再按暫停又沒送到,換暫停那句
    { const w = world({ env: "local", report: { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "paper" } }, daemon: {}, venues: { paper: { credentials: true, pair: true, order: true, account: true } }, halt: HT() }, hold: ["resume"], reply: () => NO }); w.start(null); await w.tick(); w.pauseAll(); await w.tick(); const x = w.run("trHeadAlert")(w.S); if (x !== "tr.ov.evHaltUnsure \u00b7 tr.ov.evHaltUnsureNote") off.push(["模擬帳戶", x]); }
    { const w = world({ env: "local", a2: { halt: HT({ source: "reconciler" }) }, a3: { halt: HT({ source: "reconciler", unexplained: [{ park_id: "p", account: "okx__a3" }] }) }, hold: ["resume"], reply: () => NO }); w.raw("binance").halt = HT({ source: "reconciler" }); w.S.tab = "pos"; const press = async (cmd) => { w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd, {})], cmd); await w.tick(); return w.run("trHeadAlert")(w.S).split("\uff1a").pop(); }; w.start(null); await w.tick(); const a = await press("close_all"); w.adv(1000); const b = await press("halt");
      if (a !== "tr.ov.evCloseUnsure \u00b7 tr.ov.evCloseUnsureUnx" || !/^tr\.ov\.evHaltUnsure \u00b7 /.test(b)) off.push(["對不上", a, b]); }
    // 啟動還沒結果,暫停一次沒送到、再按一次又沒送到:句子與〔暫停下單〕都還在,不會變回〔啟動下單〕;打開暫停框又取消也一樣
    for (const env of ["local", "cloud"]) for (const whole of [true, false]) { const HR = HT({ source: "reconciler" }), w = world({ env, a2: { halt: HR }, a3: { halt: HR }, hold: ["resume"], reply: () => NO }), see = () => { const r = w.row("okx__a2"); return [r.act, /^tr\.ov\.evHaltUnsure /.test(r.err || "")]; }; w.raw("binance").halt = HR; w.$("del-scrim").hidden = true;
      w.start(whole ? null : "okx__a2"); await w.tick(); const press = async () => { if (whole) { w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); } else { w.run("trAcctAct")("okx__a2", "pause"); w.boxes[w.boxes.length - 1].onOk(); } await w.tick(); };
      await press(); const a = see(); await press(); const b = see(); w.run("trAcctAct")("okx__a2", "pause"); const c = see(); if (J([a, b, c]) !== J([["pause", true], ["pause", true], ["pause", true]])) off.push([env, whole, "連按兩次", a, b, c]); }
    // 出口在左、〔暫停下單〕在右:兩顆都按得到自己那件事;存好金額自動開、點開機提醒的啟動框都不跳
    for (const env of ["local", "cloud"]) { const BADX = { okx__a2: BAD }, w = world({ env, a2: { halt: HT(), account: BAD }, reply: () => NO }); Object.assign(w.report.account.venues, BADX); w.report.account.read_at = T0 / 1000; w.$("del-scrim").hidden = true; const got = [], was = w.row("okx__a2").act; w.run("(f) => { trAcctKeyOpen = () => f('key'); trAcctPause = () => f('pause'); trAcctStart = () => f('start'); }")((x) => got.push(x));
      w.run("trAcctDo")(w.A("okx__a2"), "halt", { account: "okx__a2" }); await w.tick(); Object.assign(w.S, { scope: "okx__a2" }); const both = () => { w.run("trPaintHead")(); const x = w.$("tr-acct-exit"), g = w.$("tr-go"); return [x && x.dataset.act + "|" + x.className, g && g.dataset.act + "|" + g.className]; }, a = both(); w.$("tr-go").click(); const keep = JSON.stringify(got); if (a[0] !== was + "|btn-fill" || a[1] !== "pause|btn-out has-ic" || keep !== '["pause"]') off.push([env, "出口與暫停並排", was, a, got]); }
    for (const env of ["local", "cloud"]) { const w = world({ env, report: { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } }, daemon: {}, reconciler: { alive: false, heartbeat_at: T0 / 1000 - 900 } }, reply: () => NO }), facts = () => [w.run("trWith")(w.S, () => w.run("trBootFacts")(w.S).canStart), w.run("trCfgGoKey")(false)], a = facts(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); const b = facts(); if (J([a, b]) !== J([[true, "po.goIdle"], [false, null]])) off.push([env, "自己跳的啟動框", a, b]); }
    // 暫停沒成那句還在(回報寫停著),別的事也沒成(改名、撞名、解除、重新測試):不蓋掉它,鈕還是〔暫停下單〕;原因在設定那一列看得到。帳戶自己按的、整台按的、單帳戶都一樣;暫停是「結果不明」(unk,等到逾時)也一樣
    const UNK = { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }, ans = (unk) => (c) => (unk && c === "halt" ? UNK : NO), late = async (w, unk) => { if (unk) { w.adv(240001); w.run("trPendingCheck")(); await w.tick(); } }, SAID = (unk) => (unk ? /tr\.cmdUnknown|tr\.cloud\.(haltWaiting|cmdUnknown)/ : /tr\.ov\.evHaltUnsure/);
    for (const unk of [false, true]) for (const env of ["local", "cloud"]) for (const whole of [false, true]) for (const [how, act, why] of [["改名", (w) => w.run("trAcctRename")(w.A("okx__a2"), { value: "\u65b0" }), env === "cloud" ? "tr.cloud.cmdFailed" : "tr.cmdFailed"], ["撞名", (w) => w.run("trAcctRename")(w.A("okx__a2"), { value: "binance" }), env === "cloud" ? "macct.dupNameC" : "macct.dupName"], ["解除", (w) => w.run("trUbTell")(w.S, true, "okx__a2", "UB"), "UB"], ["重新測試", (w) => w.run("cxRetest")(), null]]) {
      const HR = HT({ source: "reconciler" }), w = world({ env, a2: { halt: HR }, a3: { halt: HR }, hold: ["resume"], reply: ans(unk) }); w.raw("binance").halt = HR; w.start(whole ? null : "okx__a2"); await w.tick(); if (whole) w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); else w.pause("okx__a2"); await w.tick(); await late(w, unk);
      const see = () => [w.row("okx__a2").act, w.run("trAcctHeadBtns")(w.report, w.A("okx__a2")).act, SAID(unk).test((w.S.scope = "okx__a2", w.run("trHeadAlert")(w.S)))]; const a = see(); act(w); await w.tick(); const b = see(), set = w.run("trAcctRows")(w.report).textContent;
      if (J([a, b]) !== J([["pause", "pause", true], ["pause", "pause", true]]) || (why && !set.includes(why)) || (!whole && !SAID(unk).test(set))) off.push([env, unk ? "不明" : "沒送到", whole ? "整台" : "帳戶", how + "沒成", a, b]);
      if (how === "撞名" && !whole) { w.run("trAcctRename")(w.A("okx__a2"), { value: "okx__a2" }); if (w.run("trAcctRows")(w.report).textContent.includes(why) || !see()[2]) off.push([env, "放棄改名只收撞名那句"]); } }
    // 整台停著(HALT 在整台那一層)、選進一個帳戶:頁首照寫整台那句
    for (const unk of [false, true]) for (const env of ["local", "cloud"]) { const w = world({ env, report: { halt: HT() }, hold: ["resume"], reply: ans(unk) }); w.start(null); await w.tick(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); await late(w, unk); w.S.scope = "okx__a2"; const a = w.run("trHeadAlert")(w.S); w.run("trUbTell")(w.S, true, "okx__a2", "UB"); const b = w.run("trHeadAlert")(w.S); if (!SAID(unk).test(a) || a !== b) off.push([env, unk, "整台停著、解除沒成", a, b]); }
    for (const unk of [false, true]) for (const env of ["local", "cloud"]) { const w = world({ env, report: { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } }, daemon: {}, halt: HT() }, hold: ["resume"], reply: ans(unk) }), see = () => { w.run("trPaintHead")(); return w.$("tr-go").textContent; }; w.start(null); await w.tick(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); await late(w, unk); const a = see(); w.run("trUbTell")(w.S, false, "binance", "UB"); const b = see(); if (J([a, b, w.S.cx.err]) !== J(["tr.stop", "tr.stop", "UB"])) off.push([env, unk, "單帳戶解除沒成", a, b, w.S.cx.err]); }
    // Hyperliquid 的錢包失效又停著:〔續期〕實心在左,旁邊有〔暫停下單〕;句子收掉就只剩〔續期〕。多帳戶那一列照舊〔續期〕
    for (const env of ["local", "cloud"]) { const H = "hyperliquid", w = world({ env, report: { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: H } }, daemon: {}, venues: { [H]: { credentials: true, pair: true, order: true, account: true } }, halt: HT(),
        account: { read_at: T0 / 1000, venues: { [H]: { ok: true, api_wallet: { agent_check: "gone", valid_until: 4e15, checked_at: T0 / 1000 - 600 } } } } }, hold: ["resume"], reply: () => NO }), see = () => { w.run("trPaintHead")(); const h = w.$("tr-hl-go"), g = w.$("tr-go"); return [h && h.textContent + "|" + h.className, g && !g.hidden ? g.textContent + "|" + g.className : ""]; };
      w.st.cloud.config_supports_hyperliquid = true; const a = see(); w.start(null); await w.tick(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); const b = see(); if (!/^cx\.hl\.renew\|btn-fill/.test(a[0]) || a[1] !== "" || !/^cx\.hl\.renew\|btn-fill/.test(b[0]) || !/^tr\.stop\|.*btn-out/.test(b[1])) off.push([env, "續期與暫停並排", a, b]);
      const m = world({ env, reply: () => NO }); m.st.cloud.config_supports_hyperliquid = true; m.report.account.venues[H] = { ok: true, api_wallet: { agent_check: "gone", valid_until: 4e15, checked_at: T0 / 1000 - 600 } }; m.report.trade_accounts.splice(1, 9, { id: H, name: "海", bound: true, halt: HT() }); m.report.config.allocations = { a: { binance: 5, [H]: 5 } };
      const r0 = m.row(H).act; m.pause(H); await m.tick(); m.S.scope = H; m.run("trPaintHead")(); const x = m.$("tr-acct-exit"), g = m.$("tr-go"), r1 = [r0, m.row(H).act, x && x.dataset.act, g && g.dataset.act]; if (J(r1) !== J(["rekey", "rekey", "rekey", "pause"])) off.push([env, "多帳戶續期與暫停", r1]); }
    // 平倉沒送到、都停了:策略組合頁那一行寫「平倉沒有完成」,沒有名字可點
    { const w = world({ env: "local", reply: () => NO }), d = w.$("po-desc"); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "close_all", {})], "close_all"); await w.tick(); w.report.trade_accounts.forEach((a) => { a.halt = HT({ at: T0 / 1000 + 5 }); }); w.report.reported_at = T0 / 1000 + 9; w.run("trPendingCheck")(); w.S.view = "po"; w.run("trPaintPoDesc")();
      if (d.hidden || d.textContent !== "tr.ov.evCloseAllFailAny" || d.querySelectorAll(".acct-ln").length) off.push(["策略組合頁寫平倉沒有完成", d.hidden, d.textContent]); }
    // 看著一個帳戶、它自己的暫停沒送到:念那一整句(撤銷金鑰在這句),只念一次;換分頁、切走再切回不重念;又按一次又沒送到再念
    for (const env of ["local", "cloud"]) { const w = world({ env, reply: () => NO }), said = []; w.run("(f) => { srSay = f; trPaint = trPaintHead; }")((x) => said.push(x)); w.$("del-scrim").hidden = true; const hit = () => said.filter(still).length, go = () => w.run("trPaintHead")();
      Object.assign(w.S, { scope: "okx__a2", tab: "pos" }); go(); w.pause("okx__a2"); await w.tick(); go(); go(); const a = hit(); w.S.tab = "hist"; go(); w.S.scope = null; go(); w.S.scope = "okx__a2"; go(); const b = hit(); w.pause("okx__a2"); await w.tick(); go(); const c = hit();
      if (J([a, b, c]) !== J([1, 1, 2])) off.push([env, "自己沒送到念整句", a, b, c, said]); }
    // 停著、可是句子不是「還在交易」(平倉沒有完成):鈕與狀態詞照回報
    { const w = world({ env: "local", reply: (c) => (c === "close_all" ? NO : null) }); w.report.trade_accounts.forEach((a) => { a.halt = HT({ at: T0 / 1000 + 5 }); }); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "close_all", {})], "close_all"); await w.tick(); const r = w.row("okx__a2"); if (r.act === "pause" || r.w.indexOf(w.run("trAcctWord")("paused")) !== 0) off.push(["平倉沒有完成照回報", r.act, r.w, r.err]); }
    // 策略組合頁:標題下那一行真的看得到(它自己與每一層外框都沒藏),沒有句子整行收掉;只寫暫停、平倉沒成的;換字當場重畫;點名字照樣
    { const html = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "index.html"), "utf8").replace(/<!--[\s\S]*?-->/g, ""), up = [], re = /<(\/?)([a-z][\w-]*)([^>]*)>/g, end = html.indexOf('id="po-desc"'); let m;
      while ((m = re.exec(html)) && m.index < end) { if (m[1]) up.pop(); else if (m.index + m[0].length > end) break; else if (!/^(meta|link|img|input|br|hr|path|circle|rect|line|source)$/.test(m[2]) && !/\/$/.test(m[3])) up.push((/ id="([^"]+)"/.exec(m[3]) || [])[1] || ""); }
      const outer = up.filter(Boolean); if (outer[outer.length - 1] !== "po" || outer.includes("tr")) off.push(["那一行不在策略組合頁裡", outer]);
      for (const env of ["local", "cloud"]) { const w = world({ env, reply: () => NO }), seen = () => (w.$("po-desc").hidden || w.$("po").hidden ? "" : w.$("po-desc").textContent); w.run("(f) => { setTimeout = f; }")((f) => { f(); return 0; }); w.$("cv-empty").hidden = true; w.$("po-desc").hidden = true;
        Object.assign(w.S, { view: "po", open: true }); w.run("envShowMain")(); w.run("trPaintPoDesc")(); const a = seen(); w.run("trAlert")("別的指令沒成", "running", w.S); const o = seen(); w.run("trAlert")("", null, w.S);
        w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); const b = seen(), ln = w.$("po-desc").querySelectorAll(".acct-ln"); w.report.trade_accounts.forEach((x) => { x.halt = HT({ at: T0 / 1000 + 5 }); }); w.report.reported_at = w.st.cloud.reported_at = T0 / 1000 + 9; w.run("trPendingCheck")(); const c = seen(); w.S.view = "tr"; w.run("envShowMain")(); const hid = w.$("po").hidden;
        const all = "tr.cmdNotDeliveredIn" + ["binance", "okx__a2", "okx__a3"].map((id) => w.row(id).name).join("\u3001") + " "; if (J([a, o, b, ln.length, c, w.$("po-desc").hidden, hid]) !== J(["", "", all, 3, "", true, true])) off.push([env, "策略組合頁那一行", a, o, b, ln.length, c, hid]); }
      if (!/if \(TR\.view === "po"\) \{ trPaintPoDesc\(\); poPaint\(\); return; \}/.test(require("./_macct_world.js").src)) off.push(["每一輪重畫沒接上"]); }
    ok("暫停沒送到、看全部帳戶:頁首點名還在交易的帳戶,名字點得到、只切過去不送指令、焦點在〔暫停下單〕(回報還寫停著也是);策略組合頁有沒存的金額先問再換頁;按的是平倉又有對不上的 → 換那一句;念的那句點全部還在交易的;帳戶自己又按、又沒送到的一樣點名", !off.length, off); }
  // 只剩一個帳戶還在下單、它又讀不到帳:那一列照寫讀不到帳,「沒送到,還在交易」寫在頁首,每個分頁都看得到;它停了、之後自己按過、解除了就不寫
  { const NO = { ok: false, error: "x", kind: "undelivered" }, HT = { halted: true, source: "web", at: T0 / 1000 - 60 }, BAD = { ok: false, ever_ok: true, error: { stage: "get_equity", type: "AuthError", msg: "401" } };
    const heads = (w) => [["over", "tr"], ["pos", "tr"], ["over", "po"]].map(([tab, view]) => { Object.assign(w.S, { tab, view }); const x = w.run("trHeadAlert")(w.S); Object.assign(w.S, { tab: "over", view: "tr" }); return x; });
    for (const env of ["local", "cloud"]) for (const [cmd, ans, want] of [["halt", NO, ""], ["close_all", NO, ""], ...(env === "cloud" ? [["halt", { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }, "tr.cloud.haltWaiting"]] : [])]) {
      const mk = async (more) => { const w = world({ env, a2: { account: BAD }, a3: { halt: HT }, reply: (c) => (c === cmd ? ans : null) }); w.raw("binance").halt = HT; w.report.account = w.report.account || { read_at: T0 / 1000, venues: {} }; w.report.account.venues = Object.assign({}, w.report.account.venues, { okx__a2: BAD }); if (more) more(w);
        w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd, {})], cmd); await w.tick(); if (want) w.adv(300000); w.run("trPendingCheck")(); return w; };
      const own = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered", w = await mk(), r = w.row("okx__a2"), h = heads(w), IN = (...ids) => "tr.cmdNotDeliveredIn" + ids.map((id) => w.row(id).name).join("\u3001") + (/[\x21-\x7e]$/.test(w.row(ids[ids.length - 1]).name) ? " " : ""), say = want || IN("okx__a2");
      ok(env + " " + cmd + " 只剩讀不到帳的帳戶在跑:「" + say + "」寫在頁首,那一列照寫讀不到帳", J([h, r.err, r.why]) === J([[say, say, say], null, "macct.why.key"]) && (cmd !== "close_all" || w.row("binance").err === "tr.ov.evCloseAllFailAny"), [h, r, w.S.alertText]);
      if (cmd !== "halt" || want) continue;
      const stop = await mk((x) => { x.raw("okx__a2").halt = {}; }); stop.raw("okx__a2").halt = { halted: true, source: "web", at: T0 / 1000 - 60 }; const off = await mk(); off.run("trWholeOff")(off.S, "okx__a2"); const gone = await mk(); gone.raw("okx__a2").bound = false; const two = await mk((x) => { x.raw("okx__a3").halt = {}; });
      ok(env + " …它停了、自己按過、解除了 → 頁首不寫;另一個讀得到帳的也在跑 → 它寫在自己那一列,總覽頁首只點名列上寫不出來的,其他分頁兩個都點名", J([heads(stop), heads(off), heads(gone)]) === J([["", "", ""], ["", "", ""], ["", "", ""]]) && J(heads(two)) === J([say, IN("okx__a2", "okx__a3"), IN("okx__a2", "okx__a3")]) && two.row("okx__a3").err === own, [heads(stop), heads(off), heads(gone), heads(two), two.row("okx__a3").err]); }
  }
  // ── 稽核 ma-ui-026 複審七 ──
  { const H = (ms) => ({ halted: true, source: "web", at: (T0 + ms) / 1000 }), NO = { ok: false, error: "x", kind: "undelivered" }, rep = (w) => { w.report.reported_at = w.st.cloud.reported_at = w.now() / 1000; }, chk = (w) => w.run("trPendingCheck")();
    const press = (w, id, cmd) => (id ? w.run("trAcctDo")(w.A(id), cmd, { account: id }) : w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd, {})], cmd));
    const say = (w, id) => (id ? !!w.run("trAcctSay")(w.S, id) : !!w.S.alertText), put = (w, id, h) => { if (id) w.raw(id).halt = h; else w.report.halt = h; };
    // 七-1:暫停、平倉已經排進去但回應掉了 → 之後再按要用新的 request_id(api 對同一顆 15 分鐘內只回 duplicate、不排)
    { const off = []; for (const id of [null, "okx__a2"]) for (const cmd of ["halt", "close_all"]) for (const how of ["看到停了、這台啟動", "看到停了、別處啟動", "沒看到停、別處啟動", "沒看到停、這台啟動", "馬上重按"]) {
        let n = 0; const w = world({ env: "cloud", reply: (c) => (c === cmd ? { ok: false, error: "OFFLINE", kind: "undelivered", requestId: "RID" + ++n } : null) });
        await press(w, id, cmd); await w.tick(); chk(w); w.adv(5000);
        if (how.startsWith("看到停了")) { put(w, id, H(3000)); rep(w); chk(w); if (Object.keys(w.S.reqIds).length) off.push([id, cmd, how, "收句時沒清", w.S.reqIds]); }
        if (how.endsWith("這台啟動")) { w.start(id); await w.tick(); } else if (how.endsWith("別處啟動")) { put(w, id, {}); if (cmd === "close_all") (id ? w.raw(id) : w.report).last_flatten = { close_id: "ca" + (T0 + 1000), done_at: T0 / 1000 + 3 }; rep(w); chk(w); }
        await press(w, id, cmd); await w.tick(); const rid = w.sent.filter((x) => x[0] === cmd).map((x) => x[2]); if (J(rid) !== J([null, how === "馬上重按" ? "RID1" : null])) off.push([id, cmd, how, rid]); }
      ok("七-1 暫停／平倉的回應掉了:停過、或又啟動過(這台、別處)之後再按用新的 request_id;馬上重按沿用同一顆", !off.length, off); }
    // 八-1:api 說重複(這一次沒排進去)→ 用新的 id 補一次暫停,不補平倉。假的 api(同一顆 900 秒只排一次)＋主機(平倉鎖、暫停、啟動)真的跑一遍
    { const off = []; for (const id of [null, "okx__a2"]) for (const cmd of ["halt", "close_all"]) for (const phone of [true, false]) for (const closing of [true, false]) for (const again of ["回條還在", "回條過期"]) { const seen = {}, host = { halted: false, closes: 0, busy: false, halts: 0 }; let lost = true;
        const w = world({ env: "cloud", reply: () => null }); w.S.api.tradeSend = async (c, a, rid) => { w.sent.push([c, a, rid]); const q = rid || "R" + w.sent.length, dup = !!seen[q];
          if (!dup) { if (c === "halt" || c === "close_all") { host.halted = true; host.halts++; } if (c === "close_all" && !host.busy) { host.closes++; host.busy = closing; } if (c === "resume") host.halted = false; seen[q] = { ok: true, result: c === "close_all" ? "close_all=started" : "halted" }; }
          if (lost) { lost = false; return { ok: false, error: "OFFLINE", kind: "undelivered", requestId: q }; } return Object.assign({ requestId: q, duplicate: dup }, dup && again === "回條過期" ? { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" } : seen[q]); };
        await press(w, id, cmd); await w.tick(); w.adv(5000); if (phone) host.halted = false;   // 手機按了啟動,電腦還沒讀到新回報
        await press(w, id, cmd); await w.tick(); const extra = w.sent.slice(2), p = id ? w.run("trSlot")(w.S, id) : w.S.pending;
        if (!host.halted || host.closes !== (cmd === "close_all" ? 1 : 0) || J(extra) !== J([["halt", id ? { account: id } : {}, null]]) || !p || !p.acked || (cmd === "close_all" && p.result)) off.push([id, cmd, phone, closing, again, host, w.sent, p]);
        // 這次的平倉沒有排進去:停了之後要寫出來,下一次按用新的 id
        w.adv(20000); put(w, id, H(20000)); rep(w); chk(w); const said = id ? w.row(id).err || "" : w.run("trHeadAlert")(w.S), wait = id ? w.run("trSlot")(w.S, id) : w.S.pending;
        if (said !== (cmd === "close_all" ? "tr.ov.evCloseAllFailAny" : "") || wait || Object.keys(w.S.reqIds).length) off.push([id, cmd, phone, closing, again, "停了之後", said, !!wait, w.S.reqIds]); }
      ok("八-1 重複的暫停／平倉補一次新的暫停,平倉只跑一次;這次平倉沒排進去,停了寫「平倉沒有完成」,下一次按用新的 id", !off.length, off); }
    // 九-1:回條掉了再按、拿到重複。補的暫停會改寫整台的 halt.at(command_listener._cmd_halt):還在平先不寫;平完了,中間有沒有啟動過分不出來,寫出來,等停了之後那一輪對帳確定全平才收
    { const w = world({ env: "cloud", reply: (c) => (c === "close_all" ? { ok: true, result: "close_all=started", duplicate: true } : null) }), ids = ["binance", "okx__a2", "okx__a3"], got = [];
      const all = (f) => ids.forEach((i) => f(w.raw(i))), see = () => { rep(w); chk(w); got.push([w.run("trHeadAlert")(w.S), !!w.S.alertText].join()); };
      put(w, null, H(-31000)); all((a) => { a.last_flatten = { close_id: "ca" + (T0 - 30000), request_id: null, started_at: T0 / 1000 - 30, done_at: null }; }); await press(w, null, "close_all"); await w.tick();
      w.adv(25000); put(w, null, H(500)); see(); all((a) => Object.assign(a.last_flatten, { done_at: T0 / 1000 + 20, ok: true })); see();
      w.adv(60000); w.report.self_ledger = true; w.report.order_errors = []; all((a) => { a.order_unconfirmed = []; a.last_reconcile = { ts: T0 / 1000 + 60, orders: [], ledger: {} }; }); see();
      ok("九-1 多帳戶平倉說重複:還在平先不寫;平完了,對帳確定全平才收", J(got) === J([",true", "tr.ov.evCloseAllFailAny,true", ",false"]), got); }
    // 十-1:更早那次平倉平完、一直停著,別處按了啟動,這台按平倉(或只按暫停)沒送到:先收到啟動之前產生的回報,句子不能收;下一份回報在下單,寫「沒送到」
    { const off = []; for (const env of ["local", "cloud"]) for (const how of ["單帳戶", "整台", "一個帳戶", "整台、帳戶各自停著", "一個帳戶、整台停著"]) for (const cmd of ["close_all", "halt"]) { const id = how.startsWith("一個帳戶") ? "okx__a2" : null, w = world({ env, report: how === "單帳戶" ? { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } } : {}, reply: (c) => (c === cmd ? NO : null) });
        const xs = () => (how === "單帳戶" ? [w.report] : (w.report.trade_accounts || []).filter((a) => !id || a.id === id)), see = () => (id ? w.row(id).err || "" : w.run("trHeadAlert")(w.S) || (w.row("okx__a2") || {}).err || ""), at = (ms) => { w.report.reported_at = w.st.cloud.reported_at = (T0 + ms) / 1000; };
        const put1 = (h) => { if (how === "整台、帳戶各自停著") w.report.trade_accounts.forEach((x) => { x.halt = h; }); else if (how === "一個帳戶") w.raw(id).halt = h; else w.report.halt = h; };
        const stop = () => { put1(H(-31000)); xs().forEach((x) => { x.last_flatten = { close_id: "ca" + (T0 - 30000), request_id: null, started_at: T0 / 1000 - 30, done_at: T0 / 1000 - 10, ok: true }; }); };
        await press(w, id, cmd); await w.tick(); const said = see(); w.adv(2000); stop(); at(-5000); chk(w); const old = see();
        w.adv(20000); put1({}); at(20000); chk(w); const live = see();
        const v = world({ env, reply: (c) => (c === cmd ? NO : null) }); if (!id && how === "整台") { const set = () => { v.report.halt = H(-31000); v.report.trade_accounts.forEach((x) => { x.last_flatten = { close_id: "ca" + (T0 - 30000), request_id: null, started_at: T0 / 1000 - 30, done_at: T0 / 1000 - 10, ok: true }; }); }; if (cmd === "close_all") set(); await press(v, null, cmd); await v.tick(); if (cmd === "halt") set(); v.adv(20000); v.report.reported_at = v.st.cloud.reported_at = T0 / 1000 + 10; chk(v); if (v.S.alertText) off.push([env, how, cmd, "新回報仍停著要收", v.S.alertText]); }
        if (!said || live !== said || (cmd === "close_all" && old !== "tr.ov.evCloseAllFailAny")) off.push([env, how, cmd, said, old, live]); }
      ok("十-1 按下之前產生的回報寫著「平完了、停著」:不收;之後在下單照寫沒送到。按下之後的回報仍停著才收", !off.length, off); }
    // R7.17:主機回了、沒有起平倉。從按下等滿 60 秒才寫、雲端也是(停了早早看到也一樣);回覆比逾時晚到照樣換句;等的時候帳本空了就不寫;之後這裡按了啟動就不寫;還沒有新回報不說還在交易
    { const off = [], U = "tr.ov.evCloseAllFailAny"; for (const env of ["local", "cloud"]) for (const id of [null, "okx__a2"]) { const span = 60000, say = (w) => (id ? w.row(id).err || "" : w.run("trHeadAlert")(w.S) || w.row("okx__a2").err || ""), wait = (w) => (id ? w.run("trSlot")(w.S, id) : w.S.pending);
        const go = async (how) => { const w = world({ env, hold: ["close_all", "resume"] }), out = [], said = w.run("__said = [], srSay = (x) => __said.push(x), __said"); press(w, id, "close_all"); await w.tick(); const ack = async () => { w.held[0].go({ ok: true, result: "close_all=already_running" }); await w.tick(); chk(w); };
          if (how === "回覆晚到" || how === "回覆比雲端上限還晚") { w.adv(how === "回覆晚到" ? span + 1000 : 241000); chk(w); out.push(say(w)); await ack(); out.push(say(w)); return out; }
          if (how === "回覆前又按了啟動") { w.adv(241000); chk(w); w.start(id); await w.tick(); w.held[1].go(); await w.tick(); w.adv(5000); rep(w); chk(w); await ack(); return [say(w) === U || wait(w) ? "多寫" : ""]; }
          await ack(); if (how === "回覆後馬上的回報還在下單") { w.adv(5000); rep(w); chk(w); out.push(say(w)); w.adv(span); chk(w); out.push(say(w)); return out; }
          if (how !== "沒有新回報") { w.adv(5000); put(w, id, H(1000)); rep(w); chk(w); } out.push(say(w) + (wait(w) && how !== "沒有新回報" ? "|等" : ""));
          if (how === "又按了啟動") { w.start(id); await w.tick(); } if (how === "帳本空了") { w.adv(30000); w.report.self_ledger = true; w.report.order_errors = []; const lr = { ts: w.now() / 1000, orders: [], ledger: {} }; w.report.trade_accounts.forEach((a) => { a.order_unconfirmed = []; a.last_reconcile = lr; }); rep(w); chk(w); }
          if (said.includes(U)) out.push("先唸了"); w.adv(span - 10000 - (how === "帳本空了" ? 30000 : 0)); chk(w); out.push(say(w)); w.adv(11000); chk(w); out.push(say(w)); return out; };
        const want = { "看到停了": ["", "", U], "沒有新回報": ["", "", U], "帳本空了": ["", "", ""], "又按了啟動": ["", "", ""], "回覆晚到": [null, U], "回覆比雲端上限還晚": [null, U], "回覆前又按了啟動": [""], "回覆後馬上的回報還在下單": ["", env === "cloud" ? U : "tr.cmdNotDelivered"] };   // 雲端回覆後 20 秒內的回報可能是回覆前就在路上的
       
        for (const k of Object.keys(want)) { const g = await go(k); if (/^回覆.*晚/.test(k) ? (k !== "回覆晚到" || env === "local" ? !g[0] : g[0]) || g[1] !== U : k === "又按了啟動" ? g[1] || g[2] === U : J(g) !== J(want[k])) off.push([env, id, k, g]); } }
      ok("R7.17 主機回了、沒有起平倉:等滿時間寫「平倉沒有完成」;晚到、有證據、又按啟動、沒有新回報;畫面沒寫之前讀屏也不唸", !off.length, off); }
    { const w = world({ env: "cloud", a2: H }), said = w.run("__said = [], srSay = (x) => __said.push(x), __said"), base = w.run("trAcctTblRows(trReport())"), draw = (errs) => w.run("trAcctTbl")(base.map((d, i) => ({ ...d, name: "N" + i, err: errs[i] || null })));
      const both = w.run("LANG") === "zh" ? ["N0、N1：X", "N0：Y"] : ["N0, N1: X", "N0: Y"]; draw(["X", "X"]); draw(["X", "X"]); draw(["Y", "X"]);
      ok("帳戶表的失敗句:讀屏先唸是哪個帳戶,同一句的幾個帳戶合著唸,重畫不重唸", J(said) === J(both), said); }
    // R7.17 第 7 條只改那一種:其他的雲端照舊等 240 秒(按了啟動之後才到的回覆也是)
    { const off = []; for (const id of [null, "okx__a2"]) for (const [cmd, rep] of [["close_all", { ok: true, result: "close_all=started" }], ["close_all", { ok: true, result: "close_all=restart_stopped:started" }], ["close_all", { ok: true, result: "halted" }], ["close_all", { ok: true, result: {} }], ["close_all", { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }], ["halt", { ok: true, result: "halted" }], ["resume", { ok: true, result: {} }], ["close_all", { ok: true, result: "close_all=halted_only" }]]) {
        const w = world({ env: "cloud", reply: () => rep, report: cmd === "resume" ? { halt: H(-60000) } : {} }), p = () => (id ? w.run("trSlot")(w.S, id) : w.S.pending); if (cmd === "resume") w.start(id); else press(w, id, cmd); await w.tick(); const left = p() && p().until - p().at; w.adv(61000); chk(w); const at61 = !!p(); w.adv(180000); chk(w);
        if (rep.result === "close_all=halted_only" ? left !== 60000 || at61 : left !== 240000 || !at61 || p()) off.push([id, cmd, rep, left, at61, !!p()]); }
      ok("R7.17 第 7 條:雲端只有「主機回了、沒有起平倉」等 60 秒;已開始、沒有 close_all=、結果不明、只按暫停、啟動都照舊 240 秒", !off.length, off); }
    // 八-1:補的那次暫停沒送到 → 照沒送到寫;等回條時這台按了啟動 → 不補;不是重複的不多送
    { const mk = () => { const w = world({ env: "cloud", hold: ["halt", "resume"] }); w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); return w; }, n = (w) => w.sent.filter((x) => x[0] === "halt").length;
      const a = mk(); await a.tick(); a.held[0].go({ ok: true, result: "halted", duplicate: true }); await a.tick(); const a1 = n(a); a.held[1].go({ ok: false, error: "OFFLINE", kind: "undelivered", requestId: "RID9" }); await a.tick();
      const b = mk(); await b.tick(); b.S.pending = null; b.start(null); await b.tick(); b.held[0].go({ ok: true, result: "halted", duplicate: true }); await b.tick();
      const c = mk(); await c.tick(); c.held[0].go({ ok: true, result: "halted", duplicate: false }); await c.tick();
      ok("八-1 補的暫停沒送到照寫、id 留著;又按了啟動就不補;不是重複的只送一次", J([a1, a.S.alertText, a.S.reqIds.halt, n(b), n(c)]) === J([2, "tr.cloud.cmdNotDelivered", "RID9", 1, 1]), [a1, a.S.alertText, a.S.reqIds, n(b), n(c)]);
      const d = world({ env: "cloud", reply: (c) => (c === "halt" ? Object.assign({ requestId: "RIDH" }, NO) : { ok: true, result: "close_all=started", duplicate: true, requestId: "RID1" }) }); await press(d, null, "close_all"); await d.tick(); ok("八-1 平倉說重複、補的暫停沒送到:寫「暫停沒送到」,不當成平倉成功;補停的 id 不留給平倉", d.S.alertText === "tr.cloud.cmdNotDelivered" && !d.S.pending && !d.S.reqIds.close_all, [d.S.alertText, d.S.pending, d.S.reqIds]); }
    // 八-2:解除一個帳戶(成功、沒送到、平倉並解除),別的帳戶列上的「暫停沒送到」留著
    { const off = []; for (const env of ["local", "cloud"]) for (const how of ["trUbKeep", "trUbClose"]) for (const good of [true, false]) { const W = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered", w = world({ env, reply: (c) => (c === "halt" || (!good && /credentials_remove|close_then_unbind/.test(c)) ? NO : c === "close_then_unbind" ? { ok: true, result: "close_then_unbind=started" } : null) });
        w.pauseAll(); await w.tick(); const e = () => w.report.trade_accounts.map((a) => (w.row(a.id).err === W ? "W" : w.row(a.id).err ? "x" : "-")).join(""), a = e(); await (how === "trUbKeep" ? w.run(how)(w.S, "okx__a3") : w.run(how)(w.S, "okx__a3", [], null, false)); await w.tick(); const b = e();
        if (how === "trUbClose" && good) { w.report.trade_accounts = w.report.trade_accounts.filter((x) => x.id !== "okx__a3"); w.run("trUbTick")(); } const d = e(); if (a !== "WWW" || !d.startsWith("WW") || !b.startsWith("WW") || (!good && b !== "WWx") || (good && how === "trUbKeep" && b !== "WW-")) off.push([env, how, good, a, b, d]); }
      ok("八-2 解除一個帳戶:別的帳戶的「暫停沒送到」留著;沒解除成寫在那個帳戶自己那一列", !off.length, off); }
    { const w = world({ env: "local", reply: (c) => (c === "halt" ? NO : { ok: true, result: "close_then_unbind=started" }) }); w.pauseAll(); await w.tick(); await w.run("trUbClose")(w.S, "okx__a3", [], null, false); w.report.trade_accounts = null; w.report.venues = { binance: w.report.venues.binance }; w.report.config = { amounts: { a: 5 }, exchanges: { a: "binance" } }; w.run("trUbTick")();
      ok("八-2 平倉並解除之後只剩一個帳戶:「暫停沒送到」在頁首", w.S.ub === null && w.run("trHeadAlert")(w.S) === "tr.cmdNotDelivered", [w.S.ub, w.S.alertText]); }
    // 整台平倉沒送到、每個帳戶都停了:那句留著,舊 id 丟掉(下一次按是新的)
    { const w = world({ env: "cloud", reply: () => Object.assign({ requestId: "RID1" }, NO) }); press(w, null, "close_all"); await w.tick(); const a = w.S.reqIds.close_all; w.report.trade_accounts.forEach((x) => { x.halt = H(3000); }); w.adv(5000); rep(w); chk(w); ok("七-1 整台平倉沒送到、帳戶各自停了:句子留著、舊 id 丟掉", a === "RID1" && !w.S.reqIds.close_all && say(w), [a, w.S.reqIds, w.S.alertText]); }
    // 整台啟動 = 每個帳戶都再按過:帳戶自己的「平倉沒有完成」收掉
    { const w = world({ env: "local", reply: (c) => (c === "close_all" ? NO : null) }); await press(w, "okx__a2", "close_all"); await w.tick(); w.raw("okx__a2").halt = H(3000); chk(w); const a = w.row("okx__a2").err; w.report.halt = H(4000); w.start(null); await w.tick(); ok("R7.15 整台啟動之後,帳戶自己的「平倉沒有完成」收掉", a === "tr.ov.evCloseAllFailAny" && !say(w, "okx__a2"), [a, w.S.acctErrs]); }
    // 八-3:斷線夠久、又連回來,「暫停沒送到」還在
    { const w = world({ env: "cloud", report: { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, reply: () => NO }); w.pauseAll(); await w.tick(); const a = w.S.alertText;
      Object.assign(w.st.cloud, { transient: true, last_ok_at: w.now() - 600000 }); const cut = w.run("envUnreachAlert")(w.st.cloud, w.now()); w.run("trPaintHead")(); const b = w.S.alertText; Object.assign(w.st.cloud, { transient: false, last_ok_at: w.now() }); w.run("trPaintHead")();
      w.S.alertText = ""; w.S.alertSrc = null; Object.assign(w.st.cloud, { transient: true, last_ok_at: w.now() - 600000 }); const c0 = w.S.alertText; w.run("trPaintHead")();
      ok("八-3 雲端斷線超過 3 分鐘又連回來:「暫停沒送到」還在;沒有那句時照舊寫連不上雲端", cut === true && a === "tr.cloud.cmdNotDelivered" && b === a && c0 === "" && w.S.alertSrc === "unreach", [cut, a, b, w.S.alertText, w.S.alertSrc]); }
    // R7.16 第 1 題:讀不到雲端、又有指令的失敗句 → 頁首同時有失敗句(紅)與「最後更新」(不紅,只出現一次),另起的那一行是空的;沒有失敗句就照舊寫讀不到雲端
    { const off = [], one = { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } };
      for (const [who, report, scope] of [["單帳戶", one, null], ["多帳戶選進一個", {}, "okx__a2"], ["多帳戶、其他分頁", {}, null]]) for (const cmd of ["halt", "resume"]) for (const c of [{ transient: "OFFLINE", ago: 600000 }, { transient: "OFFLINE", ago: 30000 }, { stale: true }, {}]) {
        const w = world({ env: "cloud", report: Object.assign(cmd === "resume" ? { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } } : {}, report), reply: () => NO }); w.S.scope = scope; w.S.tab = "pos";
        if (cmd === "halt") w.pauseAll(); else { w.start(null); } await w.tick(); w.S.saveErr = null; if (cmd === "resume" && !w.S.alertText) { w.run("trAlert")("tr.cloud.cmdFailed", "running", w.S); }
        const text = cmd === "halt" && who === "多帳戶、其他分頁" ? "tr.cmdNotDeliveredInbinance\u3001okx__a2\u3001okx__a3 " : w.S.alertText; w.adv(600000); Object.assign(w.st.cloud, { reported_at: (w.now() - (c.stale ? 600000 : 1000)) / 1000, server_time: w.now() / 1000, fetched_at: w.now(), stale: !!c.stale, transient: c.transient || null, last_ok_at: w.now() - (c.ago || 0) }); w.report.reconciler.heartbeat_at = w.report.reported_at = w.now() / 1000; w.S.pending = null;
        const read = () => { w.run("trPaintHead")(); const d = w.$("tr-desc"), al = w.$("tr-alert"); return [d.textContent, d.querySelectorAll(".danger").map((x) => x.textContent).join("|"), al.hidden ? "" : al.textContent]; };
        const [d, red, line] = read(), n = d.split("tr.cloud.stale").length - 1, want = c.transient || c.stale ? 1 : 0;
        if (!text || red !== text || n !== want || (want && d.indexOf("tr.cloud.stale") < d.indexOf(text)) || line) off.push([who, cmd, c, text, d, red, line]);
        w.run("trAlert")("", null, w.S); const [, red2, line2] = read(); if (red2 || (c.ago === 600000) !== /tr\.cloud\.unreach/.test(line2)) off.push([who, cmd, c, "收掉之後", red2, line2]); }
      ok("R7.16 讀不到雲端時,失敗句後面接「最後更新」(不紅、只一次),不另寫讀不到雲端;收掉之後照舊寫", !off.length, off); }
    // 八-5:「平倉後解除」每按一次都是新的 id
    { const off = []; for (const multi of [true, false]) { let n = 0; const w = world({ env: "cloud", report: multi ? {} : { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, reply: () => ({ ok: false, error: "UNKNOWN_RESULT", kind: "unknown", requestId: "RID" + ++n }) }), id = multi ? "okx__a2" : "binance";
        for (let k = 0; k < 2; k++) { await w.run("trUbClose")(w.S, id, [], null, k > 0); await w.tick(); w.adv(60000); } const rid = w.sent.map((x) => x[2] || null); if (J(rid) !== J([null, null])) off.push([multi, rid]); }
      ok("八-5 平倉後解除:回應掉了再按一次,用新的 request_id", !off.length, off); }
    // 兩支平倉同時跑會反手(manager/flatten.py SINGLE-FLIGHT,主機有鎖);做完再送一次是安全的,只是多平一次:只有新回報、還停著(自己的、整台的)、或看到的是更早那一次,都沿用同一顆。還在平也換:主機的鎖會回 already_running,不會平第二次,暫停要補上(八-1)
    { const off = []; for (const skew of [0, 3600]) for (const id of [null, "okx__a2"]) for (const [why, lf, halted, fresh] of [["只有新回報", null, false, false], ["還沒做完又在下單", { close_id: 1000, done_at: null }, false, true], ["做完了還停著", { close_id: 1000, done_at: 4 }, true, false], ["帳戶平倉、整台停著", { close_id: 1000, done_at: 4 }, "whole", false], ["更早那一次", { close_id: -9000, done_at: -5 }, false, false], ["做完了又在下單", { close_id: 1000, done_at: 4 }, false, true]]) {
        let n = 0; const w = world({ env: "cloud", reply: (c) => (c === "close_all" ? { ok: false, error: "OFFLINE", kind: "undelivered", requestId: "RID" + ++n } : null) }), clock = () => { w.st.cloud.server_time = w.now() / 1000 + skew; w.st.cloud.fetched_at = w.now(); };
        clock(); await press(w, id, "close_all"); await w.tick(); w.adv(30000); clock(); w.report.reported_at = w.st.cloud.reported_at = w.now() / 1000 + skew; if (halted) put(w, halted === "whole" ? null : id, { halted: true, source: "web", at: T0 / 1000 + skew + 1 });
        if (lf) (id ? w.raw(id) : w.report).last_flatten = { close_id: "ca" + (T0 + skew * 1000 + lf.close_id), done_at: lf.done_at && T0 / 1000 + skew + lf.done_at };
        await press(w, id, "close_all"); await w.tick(); const rid = w.sent.map((x) => x[2]); if (J(rid) !== J([null, fresh ? null : "RID1"])) off.push([why, id, skew, rid]); }
      ok("七-1、八-1 平倉只有「那一次跑過了、現在又在下單」才換新的 id,其他重按都沿用", !off.length, off); }
    // 整台啟動連帳戶的也清、帳戶啟動連整台的也清;別的帳戶的留著
    { const go = async (acct) => { const w = world({ env: "cloud" }); Object.assign(w.S.reqIds, { close_all: "W", "close_all|okx__a2": "A", "close_all|okx__a3": "B", halt: "H" }); w.start(acct); await w.tick(); return Object.keys(w.S.reqIds).sort(); }, g = [await go(null), await go("okx__a2")];
      ok("七-1 送啟動時清掉暫停側的 request_id:整台連每個帳戶,帳戶連整台、不碰別的帳戶", J(g) === J([[], ["close_all|okx__a3"]]), g); }
    // 七-2:按暫停那一刻讀不到回報 → 當成按下時已經停著,舊回報不算
    { const off = []; for (const env of ["local", "cloud"]) for (const id of [null, "okx__a2"]) for (const bad of ["error", "empty", "none", "nolist"]) { const w = world({ env, hold: ["resume"], a2: id ? { halt: H(-60000) } : {}, report: id ? {} : { halt: H(-60000) }, reply: () => NO });
        const a = w.A(id || "okx__a2"), old = w.st.report; w.start(id); await w.tick(); w.st.report = bad === "error" ? { error: "x" } : bad === "empty" ? {} : bad === "none" ? null : Object.assign({}, old, { trade_accounts: undefined }); if (bad === "nolist" && !id) continue;
        if (id) await w.run("trAcctDo")(a, "halt", { account: id }); else await press(w, null, "halt"); await w.tick(); w.st.report = old; chk(w); const x = say(w, id); w.adv(5000); put(w, id, H(3000)); chk(w); if (!x || say(w, id)) off.push([env, id, bad, x, say(w, id)]); }
      ok("七-2 按暫停時讀不到回報:下一份舊回報寫已停不收,更新的暫停才收", !off.length, off); }
    // 七-3:主機回「resumed, but …」= 暫停已經解了,不算啟動確定沒執行
    { const off = []; for (const env of ["local", "cloud"]) { const w = world({ env, hold: ["resume", "halt"], report: { halt: H(-60000) } }); w.start(null); await w.tick(); press(w, null, "halt"); await w.tick(); w.held[1].go(NO); await w.tick();
        w.held[0].go({ ok: false, error: "RuntimeError: resumed, but the reconciler did not start: TimeoutExpired: x", kind: "rejected" }); await w.tick(); chk(w); if (!say(w)) off.push(env); }
      ok("七-3 啟動回「resumed, but …」:「暫停沒送到」留著", !off.length, off); }
    // 七-4:主機重開停住、沒有 HALT:啟動還在途就留著;確定啟動沒送到就收;平倉有回條、之後的回報還停著就收
    { const off = []; for (const env of ["local", "cloud"]) for (const one of [false, true]) { const mk = async (cmd) => { const w = world({ env, hold: ["resume", "halt", "close_all"], report: Object.assign({ reconciler: { alive: false, heartbeat_at: T0 / 1000 - 600, stopped: { reason: "machine_restart", at: T0 / 1000 - 600, gated: true } }, daemon: {} }, one ? { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } } : {}) }); w.start(null); await w.tick(); press(w, null, cmd); await w.tick(); return w; };
        const a = await mk("halt"); a.held[1].go(NO); await a.tick(); chk(a); const x = say(a); a.held[0].go(NO); await a.tick(); chk(a); const y = say(a);
        const b = await mk("close_all"); b.held[1].go(); await b.tick(); b.held[0].go(NO); await b.tick(); chk(b); const p = !!b.S.pending; b.adv(30000); rep(b); chk(b); const g = [x, y, p, !!b.S.pending, say(b)]; if (J(g) !== J([true, false, true, false, false])) off.push([env, one ? "單帳戶" : "多帳戶", g]); }
      ok("七-4 主機重開停住(沒有 HALT)也照同一套證據:在途留著、確定沒啟動或回條後的回報才收", !off.length, off); }
    // 七-5:已停著再按平倉,主機只換 close_id(ca+毫秒):比按下晚才算,不是換了就算
    { const off = []; for (const [env, skew] of [["local", 0], ["cloud", 0], ["cloud", 3600], ["cloud", -3600]]) { const go = async (id) => { const h0 = Object.assign(H(-60000 + skew * 1000), { close_id: "ca" + (T0 - 60000 + skew * 1000) }), w = world({ env, hold: ["resume"], report: { halt: h0 }, reply: () => ({ ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }) }), clock = () => { w.st.cloud.server_time = w.now() / 1000 + skew; w.st.cloud.fetched_at = w.now(); };
          clock(); w.start(null); await w.tick(); w.adv(10000); clock(); press(w, null, "close_all"); await w.tick(); w.report.halt = Object.assign({}, h0, { close_id: id }); w.adv(5000); clock(); chk(w); return [!!w.S.pending, say(w)].join(); };
        const g = [await go("ca" + (T0 + 12000 + skew * 1000)), await go("ca" + (T0 + 3000 + skew * 1000)), await go("cb" + (T0 + 12000 + skew * 1000)), await go("ca9")]; if (J(g) !== J(["false,true", "true,true", "true,true", "true,true"])) off.push([env, skew, g]); }
      ok("七-5 close_id 的時間比按下晚才算停了、放開鈕;按下之前那一次的、格式不合的都不算。平倉那句另看證據,不跟著收(R7.15)", !off.length, off); }
    /* 判準逐條(R7.13、七-3 到七-5、held):共用樣本 fixtures/macct_pause_proof.json,網頁跑同一份(雲端)。整台已經停著 → 送啟動 → 等的時候按暫停(cmd)→ 看下一份回報。
       before = 按之前怎麼停的(halt = HALT、restart = 主機重開停住,沒有 HALT);start = 那則啟動後來怎樣;ack_after = 暫停的回條在按下後幾秒(null = 沒送到);
       report 的時間都是按下後幾秒:at_after 產生回報、halt_at_after = halt.at、close_id_after = close_id 裡的時間(null = 沒有)。proven = 算不算暫停成功(過場與失敗句都收) */
    { const FX = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "fixtures", "macct_pause_proof.json"), "utf8")), off = [];
      const R = { ok: { ok: true, result: "resumed" }, held: { ok: true, result: "held: okx awaits book_account_confirm" }, undelivered: NO, rejected: { ok: false, error: "RuntimeError: x", kind: "rejected" }, offline: { ok: false, error: "OFFLINE", kind: "undelivered" },
        resumed_but: { ok: false, error: "RuntimeError: resumed, but the reconciler did not start: x", kind: "rejected" }, unknown: { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" } };
      for (const skew of [0, 3600, -3600]) for (const c of FX) { const w = world({ env: "cloud", hold: ["resume", "halt", "close_all"] }), P = T0 + 10000, at = (x) => P / 1000 + skew + x, clock = () => { w.st.cloud.server_time = w.now() / 1000 + skew; w.st.cloud.fetched_at = w.now(); };
        const GATED = { alive: false, heartbeat_at: at(-900), stopped: { reason: "machine_restart", at: at(-900), gated: true } }, UP = w.report.reconciler; w.report.daemon = {};
        if (c.before === "restart") w.report.reconciler = GATED; else w.report.halt = Object.assign({ halted: true, source: "web", at: at(-60), close_id: "ca" + Math.round(at(-60) * 1000) }, c.report.marked_before ? { already_halted: true } : {});
        w.st.cloud.reported_at = w.report.reported_at = T0 / 1000 + skew;   // 開場那份回報也照主機的鐘,不然時鐘差會被看成一小時前的回報
        clock(); w.start(null); await w.tick(); w.adv(10000); clock(); press(w, null, c.press.cmd); await w.tick(); const [st, ps] = w.held;
        if (c.press.ack_after != null) { w.adv(c.press.ack_after * 1000); ps.go(); } else ps.go(NO); await w.tick(); st.go(R[c.press.start]); await w.tick();
        const r = c.report; w.adv(P + r.at_after * 1000 - w.now()); clock(); w.st.cloud.reported_at = w.report.reported_at = at(r.at_after); w.report.reconciler = r.restart_stopped ? GATED : UP;
        w.report.halt = r.halted ? Object.assign({ halted: true, source: "web", at: at(r.halt_at_after) }, r.close_id_after == null ? {} : { close_id: "ca" + Math.round(at(r.close_id_after) * 1000) }, r.marked ? { already_halted: true } : {}) : { halted: false };
        chk(w); const p0 = w.S.alertPress, got = !w.S.pending && (c.press.cmd === "close_all" && p0 ? w.run("trPauseProven")(p0, w.report.halt, true, w.run("trPendState")(w.st, null) === "halted") : !say(w)); if (got !== c.proven) off.push([c.name, skew, got, w.S.alertText]); }
      ok("暫停算不算成功(共用樣本 " + FX.length + " 筆 × 時鐘差)", FX.length === 24 && !off.length, off); }
    // 每個帳戶都自己停著時,舊回報不能當成「帳戶都停了」:按下時讀不到回報、或整台的暫停還沒解(啟動還沒生效)
    { const own = { halt: H(-60000) }, go = async (whole, blind) => { const w = world({ env: "local", hold: ["resume"], a2: own, a3: own, report: { halt: whole ? H(-60000) : {} }, reply: () => NO }); w.raw("binance").halt = H(-60000);
        w.start(null); await w.tick(); const old = w.st.report; if (blind) w.st.report = { error: "x" }; await press(w, null, "halt"); await w.tick(); w.st.report = old; chk(w); return say(w); }, g = [await go(false, true), await go(true, false), await go(false, false)];
      ok("每個帳戶按之前就停著、啟動還在途:讀不到回報時按的、整台還停著的,都留著", J(g) === J([true, true, true]), g); }
    // 單一帳戶:啟動被擋下(held)算沒執行;暫停沒送到之後主機重開停住,也收
    { const w = world({ env: "local", hold: ["resume"], a2: { halt: H(-60000) }, reply: () => NO }); w.start("okx__a2"); await w.tick(); await press(w, "okx__a2", "halt"); await w.tick(); chk(w); const a = say(w, "okx__a2"); w.held[0].go({ ok: true, result: "held: okx__a2 await book_account_confirm" }); await w.tick(); chk(w); const b = say(w, "okx__a2");
      const v = world({ env: "local", reply: () => NO }); await press(v, "okx__a2", "halt"); await v.tick(); chk(v); const c = say(v, "okx__a2"); v.report.daemon = {}; v.report.reconciler = { alive: false, heartbeat_at: T0 / 1000 - 600, stopped: { reason: "machine_restart", at: T0 / 1000 - 600, gated: true } }; v.adv(5000); rep(v); chk(v);
      ok("單一帳戶:啟動被 held 擋下、還停著就收;主機重開停住也收", J([a, b, c, say(v, "okx__a2")]) === J([true, false, true, false]), [a, b, c, say(v, "okx__a2")]); }
    // 七-6:原本沒有測試守的五個條件
    { const w = world({ env: "cloud", hold: ["resume", "halt"], report: { halt: H(-60000) } }); w.start(null); await w.tick(); press(w, null, "halt"); await w.tick(); w.held[1].go(); await w.tick(); w.adv(15000); rep(w); chk(w); const a = !!w.S.pending; w.adv(10000); rep(w); chk(w);
      ok("七-6 雲端回條後 20 秒內的回報可能是回條前就在路上的,不算", a && !w.S.pending, [a, !!w.S.pending]); }
    { // over = 被蓋掉的啟動:帳戶按暫停要算進整台的,整台按暫停要算進每個帳戶的,連按兩次暫停要帶到下一次;每一則都確定沒執行才收
      const two = async (first, second, starts) => { const seen = []; for (const order of [[0, 1], [1, 0]]) { const w = world({ env: "local", hold: ["resume"], a2: { halt: H(-60000) }, a3: { halt: H(-60000) }, report: { halt: starts.includes(null) ? H(-60000) : {} }, reply: () => NO });
          for (const x of starts) { if (x !== null && w.S.pending) w.run("trSlotSet")(w.S, x, w.run("({want:'running', cmd:'resume', acct:'" + x + "', at: Date.now(), until: Date.now() + 60000})")); else w.start(x); } await w.tick(); const me = w.run("trSlot")(w.S, "okx__a2");
          for (const x of first) { await press(w, x, "halt"); await w.tick(); } const at = second; chk(w); const a = say(w, at), ps = w.held.map((h) => h.go);
          const settle = [() => ps[0](NO), () => { if (ps[1]) ps[1](NO); else if (me) me.never = true; }]; settle[order[0]](); await w.tick(); chk(w); const b = say(w, at); settle[order[1]](); await w.tick(); chk(w); seen.push(a, b, say(w, at)); } return seen; };
      const g = { "帳戶按暫停、整台與帳戶的啟動都在途": await two(["okx__a2"], "okx__a2", [null, "okx__a2"]) };
      ok("七-6 帳戶按暫停:整台還在等的啟動也算;兩則都確定沒執行才收", J(g["帳戶按暫停、整台與帳戶的啟動都在途"]) === J([true, true, false, true, true, false]), g); }
    { const w = world({ env: "local", hold: ["resume"], a2: { halt: H(-60000) }, a3: { halt: H(-60000) }, report: { trade_accounts: undefined }, reply: () => NO }), all = [["binance", {}], ["okx__a2", { halt: H(-60000) }], ["okx__a3", { halt: H(-60000) }]].map(([id, x]) => Object.assign({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: { ok: true } }, x));
      w.report.trade_accounts = all; w.start("okx__a2"); w.start("okx__a3"); await w.tick(); w.report.halt = H(-1000); press(w, null, "halt"); await w.tick(); chk(w); const a = say(w); w.held[0].go(NO); await w.tick(); chk(w); const b = say(w); w.held[1].go(NO); await w.tick(); chk(w);
      ok("七-6 整台按暫停:各帳戶還在等的啟動也算,全部確定沒執行才收", a && b && !say(w), [a, b, say(w)]); }
    { const w = world({ env: "local", hold: ["resume", "halt"], report: { halt: H(-60000) } }); w.start(null); await w.tick(); press(w, null, "halt"); await w.tick(); w.adv(1000); w.S.sending = {}; press(w, null, "halt"); await w.tick(); w.held[2].go(NO); await w.tick(); chk(w); const a = say(w); w.held[0].go(NO); await w.tick(); chk(w);
      ok("七-6 連按兩次暫停:第一次蓋掉的啟動要帶到第二次", a && !say(w), [a, say(w)]); }
  }
  // ── R7.15 第 4 題:單帳戶主機、只對一個帳戶按的,同一個判準(整台多帳戶在上面的樣本) ──
  { const NO = { ok: false, error: "x", kind: "undelivered" }, UNK = { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }, U = "tr.ov.evCloseAllFailAny", off = [], H = (s, x) => Object.assign({ halted: true, source: "web", at: T0 / 1000 + s }, x);
    // 之後的一輪對帳(證據三):size = 帳本上那一格。單帳戶主機的回報沒有 order_unconfirmed,從 order_errors 看
    const read = (w, id, s, size, x) => { const o = id ? w.raw(id) : w.report; w.report.self_ledger = true; w.report.order_errors = []; if (id) o.order_unconfirmed = []; o.last_reconcile = Object.assign({ ts: T0 / 1000 + s, orders: [], ledger: { BTCUSDT: { side: "long", size } } }, x); };
    const ui = (w, s, account, pressed) => { w.S.ov.ui = [{ id: 1, ts: T0 / 1000 + s, type: "close_all_unsure", data: Object.assign(account ? { account } : {}, pressed === undefined ? {} : { pressed_at: T0 / 1000 + pressed }) }]; };
    for (const env of ["local", "cloud"]) for (const id of ["", "okx__a2"]) { const SENT = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered", MAYBE = env === "cloud" ? "tr.cloud.cmdUnknown" : "tr.cmdUnknown", SEEN = env === "cloud" ? "tr.cloud.closeUnknown" : "tr.closeUnknown";
      const go = async (rep, steps, cmd) => { const w = world({ env, hold: ["close_all", "halt"], report: id ? {} : { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } }, daemon: {} } }), out = [];
        const say = () => (id ? (w.row(id).err || "") + (w.run("trLensRun")({ id }, () => { w.S.scope = id; const x = w.run("trHeadAlert")(w.S); w.S.scope = null; return x; }) === (w.row(id).err || "") ? "" : "≠頁首") : w.run("trHeadAlert")(w.S)), put = (h) => { if (id) w.raw(id).halt = h; else w.report.halt = h; };
        if (id) w.run("trAcctDo")(w.A(id), cmd || "close_all", { account: id }); else w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd || "close_all", {})], cmd || "close_all"); await w.tick(); w.held[0].go(rep); await w.tick(); w.run("trPendingCheck")(); out.push(say());
        for (const f of steps) { w.adv(30000); w.report.reported_at = w.st.cloud.reported_at = w.now() / 1000; await f(w, put); w.run("trPendingCheck")(); out.push(say()); } return out; };
      const cases = { "停了→帳本還有→帳本歸 0": [[SENT, U, U, ""], await go(NO, [(w, put) => put(H(20)), (w) => read(w, id, 50, 50), (w) => read(w, id, 80, 0)])],
        "按之前那一輪、那一輪還有單要送、沒有帳本,都不算": [[SENT, U, U, U], await go(NO, [(w, put) => { put(H(20)); read(w, id, -5, 0); }, (w) => read(w, id, 50, 0, { orders: [{}] }), (w) => read(w, id, 80, 0, { ledger: undefined })])],
        "有一張單結果不明、讀不到有沒有,都不算": [[SENT, U, U], await go(NO, [(w, put) => { put(H(20)); read(w, id, 25, 0); if (id) w.raw(id).order_unconfirmed = [{ park_id: "k" }]; else w.report.order_errors = [{ kind: "order_unconfirmed", park_id: "k" }]; }, (w) => { if (id) w.raw(id).order_unconfirmed = null; else w.report.order_errors = null; }])],
        "沒開帳本模式、暫停上寫著有單結果不明:不算": [[SENT, U, U], await go(NO, [(w, put) => { put(H(20)); read(w, id, 25, 0); w.report.self_ledger = false; }, (w, put) => { put(H(20, { source: "portfolio", reason: "[order_unconfirmed_unparked] BTCUSDT: x" })); read(w, id, 80, 0); }])],
        "帳戶讀數是 0、帳本還有:不看帳戶讀數": [[SENT, U], await go(NO, [(w, put) => { put(H(20)); read(w, id, 25, 50); w.report.account = { read_at: T0 / 1000 + 25, venues: { [id || "binance"]: { ok: true, equity: 1, positions: {} } } }; }])],
        "平倉起來之前就寫的暫停編號、多帳戶整台那份平倉紀錄:不算": [[SENT, U], await go(NO, [(w, put) => { put(H(20, { close_id: "ca" + (T0 + 20000), closing: true })); if (id) w.report.last_flatten = { close_id: "ca" + (T0 + 20000), request_id: null }; }])],
        "比按下更新的平倉開始跑了": [[SENT, ""], await go(NO, [(w, put) => { put(H(20)); const f = { close_id: "ca" + (T0 + 20000), request_id: null, started_at: T0 / 1000 + 20, done_at: null }; (id ? w.raw(id) : w.report).last_flatten = f; }])],
        "結果不明:停了、有證據才收(雲端沒收到回條:停了換成「可能已執行」)": [env === "cloud" ? ["tr.cloud.closeWaiting", SEEN, ""] : [MAYBE, SEEN, ""], await go(UNK, [(w, put) => put(H(20)), (w) => read(w, id, 50, 0)])],
        "結果不明、之後的暫停帶著這次平倉的編號(主機收到了)": [env === "cloud" ? ["tr.cloud.closeWaiting", ""] : [MAYBE, SEEN], await go(UNK, [(w, put) => put(H(20, { close_id: "ca" + (T0 + 20000), closing: true }))])],
        "結果不明、停著的是按下之前那一次平倉的編號:不算收到": [env === "cloud" ? ["tr.cloud.closeWaiting", SEEN] : [MAYBE, SEEN], await go(UNK, [(w, put) => put(H(20, { close_id: "ca" + (T0 - 60000) }))])],
        "結果不明、停了,但主機重開後沒確認停住:頁面上還有〔暫停並關閉部位〕,要不要重按那半句照寫": [[env === "cloud" ? "tr.cloud.closeWaiting" : MAYBE, MAYBE], await go(UNK, [(w, put) => { put(H(20)); w.report.reconciler = { ...w.report.reconciler, stopped: { reason: "machine_restart", at: T0 / 1000, gated: false } }; }])],
        // 滿 15 分鐘沒有回條(designer topbar-running §18.1):只有雲端換句;停了照舊,事件列有這一次的結果就收,前一次的(早於滿 15 分鐘)不算
        "結果不明滿 15 分鐘:差 1 毫秒照舊、到了換句、之後停了寫「可能已執行」": [env === "cloud" ? ["tr.cloud.closeWaiting", "tr.cloud.closeWaiting", "tr.cloud.closeOverdue", SEEN] : [MAYBE, MAYBE, MAYBE, SEEN],
          await go(UNK, [(w) => w.adv(869999), (w) => w.adv(1), (w, put) => put(H(920))])],
        "結果不明滿 15 分鐘、事件列:前一次的結果不收,別的帳戶的不收,這一次的收": [env === "cloud" ? ["tr.cloud.closeWaiting", "tr.cloud.closeOverdue", "tr.cloud.closeOverdue", ""] : [MAYBE, MAYBE, MAYBE, MAYBE],
          await go(UNK, [(w) => { w.adv(900000); ui(w, 600); }, (w) => ui(w, id ? 905 : 600, id && "okx__a3"), (w) => ui(w, 905, id)])],
        // 連按兩次都沒回條:第一次的事件比這一次滿 15 分鐘還晚到,要看它帶的按下時間才分得出來
        "結果不明滿 15 分鐘、事件帶著按下時間:前一次按的再晚到也不收,這一次的收": [env === "cloud" ? ["tr.cloud.closeWaiting", "tr.cloud.closeOverdue", ""] : [MAYBE, MAYBE, MAYBE],
          await go(UNK, [(w) => { w.adv(900000); ui(w, 960, id, -60); }, (w) => ui(w, 960, id, 0)])],
        "結果不明滿 15 分鐘、之後又從別處按了一次:那次的事件也收": [env === "cloud" ? ["tr.cloud.closeWaiting", ""] : [MAYBE, MAYBE], await go(UNK, [(w) => { w.adv(1200000); ui(w, 1210, id, 300); }])],
        "只按暫停、結果不明滿 15 分鐘:不套平倉那句": [env === "cloud" ? ["tr.cloud.haltWaiting", "tr.cloud.haltWaiting"] : [MAYBE, MAYBE], await go(UNK, [(w) => w.adv(900000)], "halt")],
        "只按暫停、結果不明:停了就收": [[env === "cloud" ? "tr.cloud.haltWaiting" : MAYBE, ""], await go(UNK, [(w, put) => put(H(20))], "halt")],
        "只按暫停:停了就收": [[SENT, ""], await go(NO, [(w, put) => put(H(20))], "halt")],
        "回條說已開始、等到上限才停:停了就收": [["", env === "cloud" ? MAYBE : SENT, ""], await go({ ok: true, result: "close_all=started" }, [(w) => w.adv(300000), (w, put) => put(H(400))])],
        "回條說只掛了暫停:不是平倉的證據;還在下單先寫還在交易(R7.17)": [["", SENT, U], await go({ ok: true, result: "close_all=halted_only" }, [(w) => w.adv(300000), (w, put) => put(H(400))])],
        "整台後來暫停了(這個帳戶也停了):不收": [[SENT, U], await go(NO, [(w) => { w.report.halt = H(20); }])],
        "回條說已經有平倉在跑:不算;還在下單先寫還在交易(R7.17)": [["", SENT, U], await go({ ok: true, result: "close_all=already_running" }, [(w) => w.adv(300000), (w, put) => put(H(400))])],
        "更早那一次的平倉:還在跑先不寫,做完平掉、一直停著就收": [[SENT, "", ""], await go(NO, [(w, put) => { put(H(-31)); (id ? w.raw(id) : w.report).last_flatten = { close_id: "ca" + (T0 - 30000), request_id: null, started_at: T0 / 1000 - 30, done_at: null }; }, (w) => { Object.assign((id ? w.raw(id) : w.report).last_flatten, { done_at: T0 / 1000 - 5, ok: true }); }])],
        "更早那一次的平倉做完,但沒平掉、是平倉後解除的、之後才停的:都不算": [[SENT, U, U, U], await go(NO, [(w, put) => { put(H(-31)); (id ? w.raw(id) : w.report).last_flatten = { close_id: "ca" + (T0 - 30000), request_id: null, started_at: T0 / 1000 - 30, done_at: T0 / 1000 - 5, ok: false }; }, (w) => { Object.assign((id ? w.raw(id) : w.report).last_flatten, { ok: true, request_id: "r1" }); }, (w, put) => { (id ? w.raw(id) : w.report).last_flatten.request_id = null; put(H(10)); }])],
        "平倉後解除的平倉:不算": [[SENT, U], await go(NO, [(w, put) => { put(H(20)); (id ? w.raw(id) : w.report).last_flatten = { close_id: "ca" + (T0 + 20000), request_id: "r1", venues: ["binance"] }; }])] };
      Object.keys(cases).forEach((k) => { if (J(cases[k][0]) !== J(cases[k][1])) off.push([env, id || "單帳戶主機", k, cases[k][1]]); }); }
    ok("R7.15 平倉沒送到:單帳戶主機、單一帳戶,停了換成「平倉沒有完成」,有平倉的證據才收", !off.length, off);
    // 整台平倉沒送到、還在交易,A 停著而且部位對不上(designer topbar-running §19.3):頁首與讀屏改叫他按〔暫停下單〕;對上了、按的是暫停、只平一個帳戶照舊
    // 帳戶層的那句寫在每一列,不在頁首(R7.14)
    // 念的那句點名還在交易的(§20.1),畫在每一列的照舊
    const NAMED = "tr.cmdNotDeliveredIn", BOTH = "binance\u3001okx__a3 ", spoke = (w, SENT) => w.S.said.filter((x) => String(x).startsWith(SENT) || String(x).startsWith(NAMED));
    const shown = (w) => w.run("trHeadAlert")(w.S) || w.row("okx__a3").err || "";
    { const off3 = []; for (const env of ["local", "cloud"]) { const SENT = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered";
        const go = async (cmd, id) => { const w = world({ env, hold: ["close_all", "halt"], a2: { halt: H(-60, { source: "reconciler", unexplained: [{ park_id: "p1", symbol: "BTCUSDT" }] }) } }); w.run("__S.said = []; srSay = (x) => { __S.said.push(x); }");
          if (id) w.run("trAcctDo")(w.A(id), cmd, { account: id }); else w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd, {})], cmd); await w.tick(); w.held[0].go(NO); await w.tick(); w.run("trPendingCheck")();
          const say = () => (id ? w.row(id).err || "" : shown(w)), a = say(), said = spoke(w, SENT); w.raw("okx__a2").halt = H(-60); return [a, id ? null : said, say()]; };
        const got = [await go("close_all"), await go("halt"), await go("close_all", "okx__a3")], want = [[SENT + "Unx", [NAMED + "Unx" + BOTH], SENT], [SENT, [NAMED + BOTH], SENT], [SENT, null, SENT]];
        if (J(got) !== J(want)) off3.push([env, got]); }
      ok("整台平倉沒送到、有帳戶對不上:畫面與念的都換成改按暫停,對上了就回原句;按暫停、只平另一個帳戶照舊", !off3.length, off3); }
    // 換掉的那句沒寫撤銷金鑰:他改按的〔暫停下單〕也沒送到時一定要回原句。兩則誰先回來、暫停是被拒、等到上限、平台放棄都一樣;平倉之前按的暫停不算
    { const off4 = [], GAVE = "平台放棄"; for (const env of ["local", "cloud"]) for (const c of ["平倉失敗後才按暫停", "平倉先回來", "暫停先回來", "暫停等到上限", "結果不明到上限", GAVE, "暫停是平倉之前按的", "又按一次平倉"]) { if (c === GAVE && env === "local") continue;
        const SENT = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered", w = world({ env, hold: ["close_all", "halt"], a2: { halt: H(-60, { source: "reconciler", unexplained: [{ park_id: "p1", symbol: "BTCUSDT" }] }) } });
        w.run("__S.said = []; srSay = (x) => { __S.said.push(x); }"); let k = 0;
        const press = async (cmd) => { w.adv(1000); w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd, {})], cmd); await w.tick(); return w.held[k++]; }, back = async (h, r) => { h.go(r); await w.tick(); w.run("trPendingCheck")(); }, head = () => shown(w), end = async () => { w.adv(300000); w.run("trPendingCheck")(); };
        let mid = SENT + "Unx", got, want = SENT;
        if (c === "平倉失敗後才按暫停") { await back(await press("close_all"), NO); mid = head(); await back(await press("halt"), NO); got = head(); }
        else if (c === "暫停是平倉之前按的") { await back(await press("halt"), NO); await back(await press("close_all"), NO); got = head(); want = SENT + "Unx"; }
        else { const cl = await press("close_all"), h = await press("halt");
          if (c === "暫停先回來") { await back(h, NO); await back(cl, NO); } else { await back(cl, NO); mid = head();
            if (c === "平倉先回來" || c === "又按一次平倉") await back(h, NO);
            else if (c === "暫停等到上限") { await back(h, { ok: true, result: {} }); await end(); }
            else if (c === GAVE) { await back(h, { ok: false, error: "UNKNOWN_RESULT", kind: "unknown", id: "Q1" }); if (head() !== SENT + "Unx") off4.push([env, c, "還不知道就換了", head()]); w.run("trStopTold")(w.S, [w.S.pending], { state: "gave_up" }); }
            else { await back(h, { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }); await end(); } }
          got = head(); if (c === "又按一次平倉") { if (got !== SENT) off4.push([env, c, got]); await back(await press("close_all"), NO); got = head(); want = SENT + "Unx"; } }
        const last = spoke(w, SENT).pop(); if (mid !== SENT + "Unx" || got !== want || last !== NAMED + want.slice(SENT.length) + BOTH) off4.push([env, c, mid, got, last]);
        if (c === "平倉失敗後才按暫停") { const v = world({ env, a2: { halt: H(-60, { source: "reconciler", unexplained: [{ park_id: "p1", symbol: "BTCUSDT" }] }) }, reply: () => NO }), e = () => ["binance", "okx__a3"].map((x) => v.row(x).err);
          await v.run("trRun")("halted", [(S) => v.run("trSend")(S, "close_all", {})], "close_all"); const a = e(); v.adv(1000); await v.run("trAcctDo")(v.A("okx__a3"), "halt", { account: "okx__a3" }); const b = e();
          if (J([a, b]) !== J([[SENT + "Unx", SENT + "Unx"], [SENT + "Unx", SENT]])) off4.push([env, "按那一列自己的暫停", a, b]); } }
      ok("改按的〔暫停下單〕也沒送到:畫面回原句(寫撤銷金鑰那句)、念的也不再是對不上那版,誰先回來都一樣;只按一列的,那一列回原句;還不知道結果、平倉之前按的暫停、之後又按平倉,照換掉的那句", !off4.length, off4); }
    // 先按平倉、又按暫停:平倉那則沒送到,暫停成功不能把它收掉;暫停也沒送到時,留的是平倉那一則
    { const off2 = []; for (const id of ["", "okx__a2"]) for (const order of ["平倉先失敗", "暫停先成功"]) for (const halt of [true, false, "不明", "到上限"]) { const w = world({ env: "local", hold: ["close_all", "halt"], report: id ? {} : { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } }, daemon: {} } });
        const press = (c) => { if (id) w.run("trAcctDo")(w.A(id), c, { account: id }); else w.run("trRun")("halted", [(S) => w.run("trSend")(S, c, {})], c); }, say = () => (id ? w.row(id).err || "" : w.run("trHeadAlert")(w.S)), stop = () => { const h = H(w.now() / 1000 - T0 / 1000); if (id) w.raw(id).halt = h; else w.report.halt = h; w.run("trPendingCheck")(); };
        press("close_all"); await w.tick(); w.adv(1000); press("halt"); await w.tick(); const [c, h] = w.held; if (order === "平倉先失敗") { c.go(NO); await w.tick(); } h.go(halt === "不明" ? UNK : halt === false ? NO : undefined); await w.tick(); w.adv(halt === "到上限" ? 300000 : 9000); w.run("trPendingCheck")(); stop(); if (order !== "平倉先失敗") { c.go(NO); await w.tick(); } w.run("trPendingCheck")(); const a = say();
        read(w, id, 900, 0); w.adv(60000); w.run("trPendingCheck")(); if (a !== U || say() !== "") off2.push([id, order, halt, a, say()]); }
      ok("R7.15 平倉沒送到之後,別的暫停成功或失敗都不把它洗掉", !off2.length, off2); }
  }
  // 帳戶「暫停沒送到」:帳戶後來真的停了(別處按的、或整台暫停)就收;還在交易就留著。按之前就停著的,要更新的暫停才算——平倉沒送到不能下一輪就不見
  for (const env of ["local", "cloud"]) { const no = { ok: false, error: "x", kind: "undelivered" }, H = (ms) => ({ halted: true, source: "web", at: (T0 + ms) / 1000 });
    const go = async (press, after) => { const w = world({ env, a2: press.a2, report: press.halt ? { halt: press.halt } : {}, reply: () => no }); await w.run("trAcctDo")(w.A("okx__a2"), press.cmd || "halt", { account: "okx__a2" });
      const e = () => !!w.run("trAcctSay")(w.S, "okx__a2"), a = e(); w.run("trPendingCheck")(); const b = e(); w.adv(60000); w.report.reported_at = w.st.cloud.reported_at = w.now() / 1000; after(w); w.run("trPendingCheck")(); return [a, b, e()]; };
    const g = { own: await go({}, (w) => { w.raw("okx__a2").halt = H(30000); }), whole: await go({}, (w) => { w.report.halt = H(30000); }), other: await go({}, (w) => { w.raw("okx__a3").halt = H(30000); }),
      close: await go({ cmd: "close_all", a2: { halt: H(-60000) } }, () => {}), close2: await go({ cmd: "close_all", a2: { halt: H(-60000) } }, (w) => { w.raw("okx__a2").halt = H(30000); }), closeAll: await go({ cmd: "close_all", halt: H(-60000) }, () => {}) };
    ok(env + ":帳戶「暫停沒送到」後來真的停了就收(自己的、整台的);沒停、按之前就停著的留著;平倉停了也留著(R7.15)", J(g) === J({ own: [true, true, false], whole: [true, true, false], other: [true, true, true], close: [true, true, true], close2: [true, true, true], closeAll: [true, true, true] }), g); }
  // 改名撞名的提示:再點進名字又離開(沒改)就收;剛撞名那一次的離開不收
  { const w = world({ env: "local", report: {} }); w.report.trade_accounts[2].name = "主"; w.report.trade_accounts[1].name = "副"; const inp = () => w.run("trAcctRows")(w.report).all().find((x) => x.id === "macct-nm-okx__a2"), fire = (el, k) => (el.on[k] || []).forEach((f) => f({})), has = () => !!(w.S.acctErrs || {}).okx__a2;
    const a = inp(); a.value = "主"; fire(a, "change"); fire(a, "blur"); const x = has(), b = inp(); fire(b, "blur"); ok("撞名提示:剛撞名留著,再點進去又離開才收", x && !has(), [x, has()]); }
  // ── R7.13 按下時已經停著的,不算暫停成功:要看到更新的那一次暫停,或主機執行過這次暫停之後才產生的回報 ──
  { const NO = { ok: false, error: "x", kind: "undelivered" }, UNK = { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }, bad = [], ok2 = [], early = [];
    for (const env of ["local", "cloud"]) for (const id of [null, "", "okx__a2"]) for (const cmd of ["halt", "close_all"]) for (const skew of env === "cloud" ? [0, 3600, -3600] : [0]) {
      const tag = [env, id ? "一個帳戶" : id === "" ? "單帳戶主機" : "整台", cmd, skew].join("/"), H = (at) => ({ halted: true, source: "web", at });
      const mk = async () => { const w = world({ env, hold: ["resume", "halt", "close_all"], a2: id ? { halt: H(T0 / 1000 - 60 + skew) } : {}, report: id ? {} : Object.assign({ halt: H(T0 / 1000 - 60 + skew) }, id === "" ? { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } }, daemon: {} } : {}) });
        const mt = () => w.now() / 1000 + skew, clock = () => { w.st.cloud.server_time = mt(); w.st.cloud.fetched_at = w.now(); }, chk = () => { clock(); w.run("trPendingCheck")(); };
        const say = () => (id ? !!w.run("trAcctSay")(w.S, id) : !!w.S.alertText), wait = () => { const p = w.run("trSlot")(w.S, id); return !!p && p.want === "halted"; };
        const halt = (h) => { if (id) w.raw(id).halt = h; else w.report.halt = h; }, rep = () => { if (env === "cloud") w.st.cloud.reported_at = mt(); else w.report.reported_at = mt(); };
        clock(); rep(); w.start(id); await w.tick(); w.adv(2000); clock();
        if (id) w.run("trAcctDo")(w.A(id), cmd, { account: id }); else w.run("trRun")("halted", [(S) => w.run("trSend")(S, cmd, {})], cmd);
        await w.tick(); const [st, ps] = [w.held.find((x) => x.cmd === "resume"), w.held.find((x) => x.cmd === cmd)];
        return { w, chk, say, wait, halt, rep, H, mt, start: async (r) => { st.go(r); await w.tick(); }, stop: async (r) => { ps.go(r); await w.tick(); } }; };
      // 兩種順序:失敗先回來、畫面先更新一輪才失敗。之後啟動生效也還在;更新的那一次暫停才收
      for (const first of ["失敗先", "更新先"]) { const x = await mk(); if (first === "更新先") x.chk(); const w0 = x.wait(); await x.stop(NO); x.chk(); const s1 = x.say(); x.w.adv(3000); await x.start({ ok: true, result: {} }); x.halt({}); x.rep(); x.chk(); const s2 = x.say(); x.w.adv(5000); x.halt(x.H(x.mt() - 1)); x.rep(); x.chk(); const s3 = x.say();
        (id ? [x.w.raw(id)] : [x.w.report].concat(x.w.report.trade_accounts || [])).forEach((o) => { o.last_flatten = { close_id: "ca" + Math.round((x.mt() - 1) * 1000), request_id: null }; }); x.rep(); x.chk(); const s4 = x.say();   // 平倉:停了不收,那一次平倉開始跑了才收(R7.15)
        if (J([w0, s1, s2, s3, s4]) !== J([true, true, true, cmd === "close_all", false])) bad.push([tag, first, w0, s1, s2, s3, s4]); }
      // 暫停真的執行了:回條前的舊回報不收;回條之後才產生的回報仍寫著停就收,不出句(主機不改原本的暫停時間)
      { const x = await mk(); await x.stop({ ok: true, result: {} }); x.chk(); const a = x.wait(); x.w.adv(12000); x.chk(); const b = x.wait(); x.w.adv(20000); x.rep(); x.chk(); const c = x.wait(), d = x.say(); if (J([a, b, c, d]) !== J([true, true, false, false])) ok2.push([tag, "回條", a, b, c, d]); }
      // 等到上限還沒有證據:照現有的句子寫,下一輪也還在;結果不明也一樣
      for (const r of [{ ok: true, result: {} }, UNK]) { const x = await mk(); await x.stop(r); x.chk(); const m = x.say(), n = x.wait(); x.w.adv(300000); x.chk(); const a = x.wait(), b = x.say(); x.chk(); if (J([m, n, a, b, x.say()]) !== J([r === UNK, true, false, true, true])) ok2.push([tag, "到上限", m, n, a, b, x.say()]); }
      // R6-2:確定啟動沒送到或被拒、還停著 → 暫停那句提早收;平倉的留著;啟動結果不明、有送到、已經不停了都留著
      const e = async (r, up) => { const x = await mk(); await x.stop(NO); await x.start(r); if (up) x.halt({}); x.chk(); return x.say(); }, k = cmd === "close_all";
      const g = [await e(NO), await e({ ok: false, error: "RuntimeError: x", kind: "rejected" }), await e(UNK), await e({ ok: true, result: {} }), await e(NO, true), await e(null)]; if (J(g) !== J([k, k, true, true, true, true])) early.push([tag, g]);
      // 啟動先有結果、畫面更新一輪、暫停才失敗:同一個答案
      { const x = await mk(); await x.start(NO); x.chk(); await x.stop(NO); x.chk(); if (x.say() !== k) early.push([tag, "啟動先回來", x.say()]); }
      // 雲端連線斷了、伺服器 5xx:api 可能已經排進去(shell/cloudcmd.js interpret 的 OFFLINE),不是「確定沒送到」
      if (env === "cloud") for (const c of ["OFFLINE", "BAD_RESPONSE", "ACCOUNT_CHANGED"]) { const s = await e({ ok: false, error: c, kind: "undelivered" }); if (s !== true) early.push([tag, c, s]); }
    }
    ok("R7.13 按下時已經停著、暫停沒送到:兩種順序都留著,啟動生效後也在,有更新的暫停才收、平倉要更新的平倉才收(本機／雲端、整台／帳戶／單帳戶主機、暫停／平倉、時鐘差)", !bad.length, bad);
    ok("R7.13 暫停真的執行了:回條之後才產生的回報仍寫著停才收;等到上限沒有證據照樣出句", !ok2.length, ok2);
    ok("R6-2 確定啟動沒送到或被拒、還停著 → 「暫停沒送到」提早收;啟動結果不明、有送到、不停了、按的是平倉都留著", !early.length, early); }
  // R6-2:啟動先存金額,存檔在途就按暫停 → 啟動沒有送出去,也算確定沒執行
  for (const env of ["local", "cloud"]) { const w = world({ env, hold: ["amounts", "halt"], report: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } } }); w.run("trSaveStart")(w.S, { sending: { a: 9 }, cmd: "resume", how: "h", acct: null, redraw() {} }); await w.tick(); w.adv(2000);
    w.run("trRun")("halted", [(S) => w.run("trSend")(S, "halt", {})], "halt"); await w.tick(); w.held[1].go({ ok: false, error: "x", kind: "undelivered" }); await w.tick(); w.run("trPendingCheck")(); const a = !!w.S.alertText; w.held[0].go(); await w.tick(); w.run("trPendingCheck")();
    ok(env + " R6-2 啟動停在存金額那一步、沒送出去 → 「暫停沒送到」收掉", a && !w.S.alertText && !w.cmds().includes("resume"), [a, w.S.alertText, w.cmds()]); }
  // 帳戶的失敗句、整台按下時就停著:更新的整台暫停才收;雲端用伺服器時鐘比(R6-3)
  { const go = async (env, skew, dt) => { const w = world({ env, report: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 + skew } }, reply: () => ({ ok: false, error: "x", kind: "undelivered" }) }), clock = () => { w.st.cloud.server_time = w.now() / 1000 + skew; w.st.cloud.fetched_at = w.now(); }; clock();
      await w.run("trAcctDo")(w.A("okx__a2"), "halt", { account: "okx__a2" }); clock(); w.adv(60000); clock(); w.report.halt = { halted: true, source: "web", at: T0 / 1000 + dt + skew }; w.run("trPendingCheck")(); return !!w.run("trAcctSay")(w.S, "okx__a2"); };
    const g = [await go("local", 0, 30), await go("local", 0, -30), await go("cloud", 3600, 30), await go("cloud", 3600, -30), await go("cloud", -3600, 30)];
    ok("R6-3 整台按下時就停著:更新的整台暫停才收帳戶那句,雲端換算時鐘差", J(g) === J([false, true, false, true, false]), g); }
  // 設計 ma-manage R7.10:送出前又按了暫停(SUPERSEDED)不是「沒送到」:框開著講一句、整句換;框關了或那條路收框,頁首不留字
  { const run = async (f, shut) => { const w = world({ env: "local", up: false, reply: (c) => (/^resume/.test(c) ? { ok: false, error: "SUPERSEDED" } : { ok: true, stops: 1 }) }); let r = null; w.$("del-scrim").hidden = !!shut;
      if (!shut) w.run("delCtx = {}"); w.S.__redraw = null; await f(w, (x) => { r = x.err; }); await w.tick(); return [r || w.S.__redraw, w.S.alertText || "", Object.keys(w.S.acctErrs || {}).join(), !!w.S.pending, Object.keys(w.S.pendBy || {}).length]; };
    const ss = (sending) => (w, redraw) => w.run("trSaveStart")(w.S, { sending, cmd: "resume_wait", how: "h", acct: null, redraw });
    const g = [await run(ss(null)), await run(ss({ a: 9 })), await run(ss(null), true), await run(ss({ a: 9 }), true), await run((w) => w.saveStart("okx__a2"))];
    ok("R7.10 啟動途中又按了暫停:框裡一句,金額先存好的換另一句;框關了、從帳戶列存金額那條都不留字,「啟動中…」都收掉", J(g) === J([["tr.startPaused", "", "", false, 0], ["tr.reroute.halfPaused", "", "", false, 0], [null, "", "", false, 0], [null, "", "", false, 0], [null, "", "", false, 0]]), g);
    const po = (l) => require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8"), has = (l, k, v) => po(l).includes('msgid "' + k + '"\nmsgstr "' + v + '"');
    ok("R7.10 …兩句的字照設計定稿", has("zh", "tr.startPaused", "剛才按了暫停，這次沒有啟動。") && has("zh", "tr.reroute.halfPaused", "金額已存，但剛才按了暫停，沒有啟動。") && has("en", "tr.startPaused", "Trading was just paused, so it didn't start.") && has("en", "tr.reroute.halfPaused", "Amounts saved. Trading was just paused, so it didn't start.")); }
  // 稽核 P3-7:剛新增的帳戶不是用戶按的暫停;策略報錯的原因只看會啟動的帳戶
  { const w = world({ env: "local" }), up = (h) => w.run("trAcctUserPaused")({ id: "okx__a2", bound: true, halt: h }), H = "hyperliquid__a2";
    ok("P3-7:剛新增(account_added)的帳戶不算「你暫停的」", up({ halted: true, source: "account_added", user_paused: true }) === false && up({ halted: true, source: "web" }) === true && up({ halted: true, source: "reconciler", user_paused: true }) === true);
    const fail = (check) => { const x = world({ env: "local" }); x.report.config.allocations = { a: { binance: 5 }, b: { [H]: 7 } }; x.report.config.amounts = { a: 5, b: 7 };
      x.report.account.venues[H] = { ok: true, api_wallet: { agent_check: check, valid_until: 4e15, checked_at: T0 / 1000 - 600 } }; x.report.trade_accounts.splice(1, 9, { id: H, name: "海", bound: true, halt: {} });
      x.report.events = [{ type: "strategy_failed", ts: T0 / 1000, payload: { strategy: "b", error: "x" } }]; const f = x.run("trStartFail(trReport())"); return f && f.name; };
    ok("P3-7:啟動框「策略報錯」只看會啟動的帳戶:只有錢包壞掉的帳戶在跑的那支不算", J([fail("gone"), fail("ok")]) === J([null, "b"]), [fail("gone"), fail("ok")]); }
  // 新增的永豐先停著:沒設金額(只有自己排時間跑的策略)也看得到已暫停、按得動啟動,只送那一個帳戶
  { const ID = "sinopac__a2", v = { credentials: true, pair: true, order: true, account: true }, bad = [];
    const mk = (env, halt, cfg, whole) => world({ env, pf: true, report: { venues: { paper: v, sinopac: v, [ID]: v }, account: { ok: true, venues: { paper: { ok: true, equity: 1 }, [ID]: { ok: true, equity: 1 } } }, states: {}, own_schedule: ["g"], halt: whole || {}, config: cfg || { amounts: {}, exchanges: {}, allocations: {} },
      trade_accounts: [{ id: "paper", name: "p", bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: { ok: true } }, { id: ID, name: "y", bound: true, halt, alive: true, heartbeat_at: T0 / 1000, account: { ok: true } }] } });
    const ADDED = { halted: true, source: "account_added", user: false, user_paused: false, at: T0 / 1000 }, WEB = { halted: true, source: "web", user: true, user_paused: true, at: T0 / 1000 }, FUND = { amounts: { a: 5 }, exchanges: { a: "paper" }, allocations: { a: { paper: 5 } } };
    const see = async (w) => { w.run("(d) => { delCtx = d; }")({}); w.run("trAskStart")(null, true, false, null, false, null, null, { id: ID, name: "y" }); await w.tick(); const b = w.boxes[w.boxes.length - 1], x = w.run("(a) => trAcctRowView(TR.st, a)")(w.A(ID)); if (!b.okDisabled) { b.onOk(); await w.tick(); } return [x.word, x.act, x.headAct, !!b.okDisabled, w.cmds().filter((c) => /^resume/.test(c)).join()]; };
    for (const env of ["cloud", "local"]) for (const [m, cfg] of [["沒有任何金額", null], ["只有模擬有金額", FUND]]) { const n = env + " " + m, g = await see(mk(env, ADDED, cfg)); if (J(g) !== J(["paused", "start", "start", false, "resume:" + ID])) bad.push([n, g]);
      const h = await see(mk(env, WEB, cfg)); if (J(h.slice(0, 4)) !== J(["noamt", "amt", "amt", true])) bad.push([n + ",自己按的暫停照舊", h]); }
    ok("新增後還沒啟動過、沒設金額的帳戶:列上寫已暫停、給〔啟動下單〕,框按得動,只送那一個帳戶;用戶自己按的暫停照舊(這台電腦與雲端)", !bad.length, bad); }
  // 同一個帳戶的頁首。這兩段都連 portfolio.js 一起跑(pf):兩支檔的頂層名字共用,只跑 trade.js 看不出它的判斷被後面那支換掉
  for (const env of ["cloud", "local"]) { const ID = "sinopac__a2", v = { credentials: true, pair: true, order: true, account: true }, at = T0 / 1000;
    const head = (halt) => { const w = world({ env, pf: true, report: { venues: { paper: v, [ID]: v }, account: { ok: true, read_at: at, venues: { paper: { ok: true, equity: 1 }, [ID]: { ok: true, equity: 1 } } }, states: {}, config: { amounts: {}, exchanges: {}, allocations: {} },
        trade_accounts: [{ id: "paper", name: "p", bound: true, halt: {}, alive: true, heartbeat_at: at, account: { ok: true } }, { id: ID, name: "y", bound: true, halt, alive: true, heartbeat_at: at, account: { ok: true } }] } });
      w.S.scope = ID; w.$("ta").closest = () => w.$("ta-box"); w.run("trPaintVerdict = () => {}"); w.run("trPaintHead")(); const go = w.$("tr-go"), why = w.$("tr-noamt");
      return [w.$("tr-tb-txt").textContent, w.$("tr-desc").hidden ? "" : w.$("tr-desc").textContent, go && !go.hidden ? go.textContent + (go.disabled ? "(停)" : "") : null, why.hidden ? "" : why.textContent]; };
    const added = head({ halted: true, source: "account_added", user: false, user_paused: false, at }), web = head({ halted: true, source: "web", user: true, user_paused: true, at });
    ok(env + " 剛新增、沒設金額的帳戶,頁首:標題下只寫已暫停、不接原因,〔啟動下單〕按得動,鈕下沒有原因那行;自己按的暫停照舊(寫沒設金額、鈕是去設金額)", J(added) === J(["", "tr.halted", "tr.start", ""]) && J(web) === J(["", "macct.st.noamt", "tr.goCfgSet", ""]), [added, web]); }
  console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  測試本身出錯 " + e.stack); process.exit(1); });
