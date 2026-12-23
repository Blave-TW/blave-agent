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
      ok(env + " P2-2:等到逾時、帳戶停著但那是按下之前的暫停 → 鈕放開、照樣出句(R7.13:不能因為它停著就不出聲)", r.busy === false && r.err === (env === "cloud" ? "tr.cloud.cmdUnknown" : "tr.cmdNotDelivered") && !w.S.alertText, [r.err, w.S.alertText]); }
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
     press = 按下那一刻(cmd、whole 整台停著、halted 自己停著的帳戶、start 被蓋掉的啟動後來怎樣),sent／started = 之後各自按過暫停／啟動的列;時間 now±秒、close_id 寫 ca±秒,都從按下起算。
     press.reply = 主機回了什麼(有這格就是送到了;ma-manage R7.17),從按下等滿 60 秒才看;press.only = 只在雲端跑;press.at = 按下後第幾秒看(沒寫 = 60 秒之後)。
     expect:kept = 記錄還在;waiting = 還在「暫停中…」(有寫才看);寫哪一句 —— "say" 原本那句、"undone" = 平倉沒有完成,部位可能還在、"unknown" = 可能已執行、"" 不寫;
     head = 全部帳戶的總覽頁首、other = 其他分頁與策略組合頁的頁首、rows = 總覽每一列、scoped = 選進那個帳戶的頁首 */
  { const raw = require("fs").readFileSync(require("path").join(__dirname, "fixtures", "macct_whole_fail.json"), "utf8"), FX = JSON.parse(raw, (k, v) => { const m = typeof v === "string" && /^(now|ca)([+-]\d+)$/.exec(v); return !m ? v : m[1] === "ca" ? "ca" + (T0 + Number(m[2]) * 1000) : T0 / 1000 + Number(m[2]); });
    for (const env of ["local", "cloud"]) { const off = [];
      for (const c of FX) { if (c.press.only && c.press.only !== env) continue; const rp = c.press.reply, w = world({ env, hold: ["resume", "halt", "close_all"] }), H = { halted: true, source: "web", at: T0 / 1000 - 600 }, chk = () => w.run("trPendingCheck")(), NO = { ok: false, error: "x", kind: "undelivered" };
        if (c.press.whole) w.report.halt = H; w.report.trade_accounts.forEach((a) => { if (c.press.halted.includes(a.id)) a.halt = H; });
        w.start(null); await w.tick(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, c.press.cmd, {})], c.press.cmd); await w.tick(); w.held.find((x) => x.cmd === c.press.cmd).go(rp === undefined ? NO : { ok: true, result: rp }); await w.tick(); const text = rp === undefined ? w.S.alertText : env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered"; const pd = w.S.pending; chk();
        w.held.find((x) => x.cmd === "resume").go(c.press.start === "ok" ? { ok: true, result: {} } : c.press.start === "never" ? NO : { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }); await w.tick();
        w.adv(c.press.at ? c.press.at * 1000 : rp === undefined ? 60000 : rp.startsWith("close_all=") && !/started$/.test(rp) ? 60001 : 240001); Object.keys(w.report).forEach((k) => delete w.report[k]); Object.assign(w.report, JSON.parse(JSON.stringify(c.report))); w.st.cloud.reported_at = w.report.reported_at; if (!c.sent.length && !c.started.length) chk();
        for (const id of c.sent) { w.run("trAcctDo")(w.A(id), "halt", { account: id }); await w.tick(); w.run("trSlotSet")(w.S, id, null); }
        for (const id of c.started) { w.start(id); await w.tick(); w.run("trSlotSet")(w.S, id, null); }
        chk();
        const kind = (x) => (x === text ? "say" : x === "tr.ov.evCloseAllFailAny" ? "undone" : x === "tr.cloud.cmdUnknown" ? "unknown" : x ? "?" + x : ""), ids = c.report.trade_accounts.map((a) => a.id), per = (f) => ids.reduce((o, id) => Object.assign(o, { [id]: f(id) }), {});
        const at = (id, tab, view) => { Object.assign(w.S, { scope: id, tab, view }); const x = id && view === "tr" ? w.run("trLensRun")({ id }, () => w.run("trHeadAlert")(w.S)) : w.run("trHeadAlert")(w.S); Object.assign(w.S, { scope: null, tab: "over", view: "tr" }); return kind(x); };
        const got = { kept: !!w.S.alertText, ...("waiting" in c.expect ? { waiting: !!w.S.pending } : {}), head: at(null, "over", "tr"), other: at(null, "pos", "tr"), rows: per((id) => { const x = w.row(id); return x.err === (x.why || null) || !x.err ? kind(x.err) : "why≠err"; }), scoped: per((id) => at(id, "over", "tr")) };
        if (!text || J(got) !== J(c.expect) || at(null, "over", "po") !== c.expect.other || at(ids[0], "over", "po") !== c.expect.other || ids.some((id) => at(id, "pos", "tr") !== c.expect.scoped[id])) off.push([c.name, got, at(null, "over", "po")]); }
      ok(env + " R7.14、R7.15 整台暫停沒送到的句子寫在哪、寫哪一句、什麼時候收(" + FX.length + " 筆)", FX.length === 84 && !off.length, off); }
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
      ok("R7.14 整台暫停結果不明、" + (stop ? "帳戶都停了 → 到上限不出句" : "還在下單 → 到上限寫在每一列"), J([a, !!w.S.pending, w.run("trHeadAlert")(w.S), w.row("okx__a2").err]) === J([[true, true], false, "", stop ? null : "tr.cloud.cmdUnknown"]), [a, w.S.pending, w.S.alertText, w.row("okx__a2").err]); }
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
        const text = w.S.alertText; w.adv(600000); Object.assign(w.st.cloud, { reported_at: (w.now() - (c.stale ? 600000 : 1000)) / 1000, server_time: w.now() / 1000, fetched_at: w.now(), stale: !!c.stale, transient: c.transient || null, last_ok_at: w.now() - (c.ago || 0) }); w.report.reconciler.heartbeat_at = w.report.reported_at = w.now() / 1000; w.S.pending = null;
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
    for (const env of ["local", "cloud"]) for (const id of ["", "okx__a2"]) { const SENT = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered", MAYBE = env === "cloud" ? "tr.cloud.cmdUnknown" : "tr.cmdUnknown";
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
        "結果不明:停了不換字,有證據才收": [[MAYBE, MAYBE, ""], await go(UNK, [(w, put) => put(H(20)), (w) => read(w, id, 50, 0)])],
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
  console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  測試本身出錯 " + e.stack); process.exit(1); });
