// 電腦版更新提示(designer spec-desktop-update-prompt-0.1.10):
//   §0 / §1 restartToUpdate:聊天那一格、關於列、選單列共用的「重新啟動以完成更新」。沒在下單直接裝;下單中先問(同結束攔截的框),
//            確認後 quitConfirmed → noteQuit → stop 收完 → install;install 還說在下單就改走 app.quit()。重開後不自動接回下單
//   §4 askMoveToApps:不在「應用程式」資料夾就問一次;「不要移」記下來、之後不問;授權框取消 / 出錯不記
//   §5 明確不做:quitAndInstall 只在 updater.js install();install 只由 restartToUpdate 叫;更新這條路沒有計時器、沒有系統通知
// 從 shell/main.js 原文切出來,配假的 dialog / tradeHost / updater / app 跑。不開 Electron、不碰真的收工路徑。
// 跑法:node tests/check_shell_update_restart.js
const fs = require("fs"), os = require("os"), path = require("path");
require("./_own_tmp.js")();
const SHELL = path.join(__dirname, "..", "shell");
const src = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), upSrc = fs.readFileSync(path.join(SHELL, "updater.js"), "utf8");
const cut = (s, head) => { const i = s.indexOf(head); if (i < 0) throw new Error("找不到 " + head); let d = 0; for (let k = s.indexOf("{", s.indexOf(")", i)); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("切不出 " + head); };
const { planRestart, movePlan } = require("../shell/updater.js");
const TT = require("../shell/traytext.js");
let red = 0; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
const tick = () => new Promise((r) => setImmediate(r));
const S = fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8");
const zh = (k) => { const m = new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"').exec(S.slice(S.indexOf("zh:"))); if (!m) throw new Error("字串表沒有 " + k); return m[1]; };
const L = { quitTitle: zh("tm.quitTitle"), quitCloudNote: zh("tm.quitCloudNote"), quitStay: zh("tm.quitStay"), updateReady: zh("tm.updateReady"), paperVenue: "模擬交易",
  moveTitle: zh("tm.move.title"), moveBody: zh("tm.move.body"), moveGo: zh("tm.move.go"), moveNo: zh("tm.move.no"),
  moveAuthExists: zh("tm.move.authExists"), moveAuthApps: zh("tm.move.authApps"), gotIt: zh("src.gotIt"), movePauseFirst: zh("tm.move.pauseFirst"), movePauseFirstBody: zh("tm.move.pauseFirstBody"), moveClosingBody: zh("tm.move.closingBody"), moveJobBody: zh("tm.move.jobBody"), moveWaitEngine: zh("tm.move.waitEngine"), moveClosingUnsureBody: zh("tm.move.closingUnsureBody"), moveTurn: zh("tm.move.turn"), moveFail: zh("tm.move.fail") };

const RESTART = cut(src, "async function restartToUpdate("), MOVE = cut(src, "async function askMoveToApps(");
// 搬移整段原文(旗標改讀 rig 的 ctx)
const MOVE_ALL = src.slice(src.indexOf("const moveDeclinedPath ="), src.indexOf("/* 選單列 / Dock 的狀態行")).replace(/^let moveChecked[^\n]*$/m, "");

// ── §0 / §1 restartToUpdate(0.1.36 起確認一律在 app 內的更新 modal:updAsk 叫畫面開框;spec desktop-update-pill §4)──
// 假收工同 probe(稽核 scratchpad/audit-0110/probe.js):stop 收完 child 才清掉,之後 tradeMaybeLive 才變 null(daemon.js 的實際行為)
// updAsk 用假的(畫面那一端);真的 updAsk 往返與取消在 tests/check_shell_update_pill.js
const READY = { credentials: true, pair: true, order: true, account: true };
function rig(o) {
  const log = [], boxes = [], tracked = [], stops = [];
  let quitConfirmed = false, child = !!o.trading, phase = o.phase || "blocked", nAsk = 0;
  const ctx = {
    // 草稿:沒給 o.draft = 已經問過(draftOk);給了就是畫面上有 / 沒有草稿(draftDirty 只在下單中那一支叫)
    draftOk: o.draft === undefined, draftNote: false,
    draftDirty: async () => { log.push("draftDirty"); if (o.stopDuringDraft) child = false; return o.draft === "dirty"; },
    draftGate: async () => { log.push("draftGate"); return true; },
    quitAsking: !!o.asking, moveAsking: !!o.moveAsking, quitting: false, restarting: null, setRestarting: (v) => { ctx.restarting = v; }, noteManualTarget: () => { log.push("noteManual"); }, installWatch: () => { log.push("installWatch"); }, tradeBusyCode: () => "TRADE_BUSY", tradePending: () => (typeof o.pending === "function" ? o.pending(log) : !!o.pending), heldClose: false, installCalled: false, anyTurn() { return !!(this.activeTurn || this.turnStarting); }, anyTurnOrQueued() { return !!(this.activeTurn || this.turnStarting); }, turnQueue: [], liveTurnCount() { return this.activeTurn || this.turnStarting ? 1 : 0; }, activeTurn: o.turn ? {} : null, turnStarting: false, tmLabels: { ...L }, TT: { ...TT, quitDetail: TT.quitDetail, cloudTrading: (s) => !!(s && s.trading), stayGo: TT.stayGo }, process: { platform: o.platform || "darwin" },
    planRestart, cloudSt: () => (o.cloud ? { trading: true } : null), BrowserWindow: { getAllWindows: () => [] },
    tradeMaybeLive: () => (child ? { venue: "binance" } : null), venueName: (id) => (id === "binance" ? "Binance" : ""), siteLang: () => "zh", tmLabels: {},
    showMain: () => { log.push("showMain"); },
    tm: () => ({ track: (ev, p) => { tracked.push(ev + ":" + p.name); log.push("used"); } }),
    dialog: { showMessageBox: () => { log.push("NATIVE DIALOG"); return Promise.resolve({ response: 0 }); } },
    updAsk: (kind, data) => { boxes.push({ kind, data }); log.push("ask:" + kind); nAsk++; if (o.onAsk) o.onAsk(nAsk, kind); const go = typeof o.go === "function" ? o.go(nAsk, kind) : !!o.go; return Promise.resolve(go); },
    updater: () => ({ state: () => ({ phase, version: "0.1.36" }), install: () => { const res = o.installRes || (phase !== "ready" && phase !== "blocked" ? { ok: false, error: "NOT_READY" } : child ? { ok: false, error: "TRADING" } : { ok: true }); log.push("install:" + (res.ok ? "ok" : res.error)); if (o.installThrows) throw new Error("boom"); return res; } }),
    app: { quit: () => log.push("app.quit") },
    _tradeHost: { status: () => ({ report: o.report || { venues: o.venues || { binance: READY } } }), noteQuit: () => { log.push("noteQuit"); if (o.noteQuitThrows) throw new Error("note"); },
      stop: () => { log.push("stop:start"); if (o.stopThrows) return Promise.reject(new Error("stop")); return new Promise((ok) => setTimeout(() => { child = false; log.push("stop:done"); ok(); }, 30)); } },
    console: { error: () => {} },
    // 0.2.3 trade_stopped:收工前判類(tests/check_shell_telemetry.js 測判法);記下在 log 的第幾步叫的
    startStep: (_w, fn) => fn(), tradeStopQuit: (c) => { stops.push({ c, at: log.length }); return null; },
    // 0.1.12:背景安裝的 pip 在跑時要先收掉(稽核 0.1.12 P1-1);沒在裝時是立刻回來的 no-op,不進 log
    engineAbort: () => (o.installing ? new Promise((ok) => setTimeout(() => { log.push("engineAbort"); if (o.closeInAbort) ctx.heldClose = true; ok(true); }, 10)) : Promise.resolve(false)),
  };
  Object.defineProperty(ctx, "quitConfirmed", { get: () => quitConfirmed, set: (v) => { quitConfirmed = v; log.push("quitConfirmed=" + v); } });
  ctx.venueReady = (v) => !!(v && v.credentials && v.pair && v.order && v.account);
  ctx.stopPaperOnly = new Function("ctx", "with (ctx) { " + cut(src, "function stopPaperOnly(") + "\n return stopPaperOnly; }")(ctx);
  ctx.quitVenue = new Function("ctx", "with (ctx) { " + src.match(/\nconst venueName = [^\n]+/)[0] + "\n" + cut(src, "function quitVenue(") + "\n return quitVenue; }")(ctx);
  const fn = new Function("ctx", "with (ctx) { " + RESTART + "\n return restartToUpdate; }")(ctx);
  return { run: (opts) => fn(opts), log, boxes, tracked, stops, ctx, confirmed: () => quitConfirmed, setPhase: (p) => { phase = p; } };
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  { const r = rig({ trading: false, phase: "ready", draft: "clean" }), res = await r.run({ confirmed: true });
    t("沒在下單、畫面已開過 §4.1(confirmed):直接 install,不再問、不跑 draftGate;裝成才送埋點 feature_used update_restart", res.ok === true && r.log.join() === "install:ok,noteManual,used,installWatch" && r.ctx.restarting === "installing" && r.boxes.length === 0 && r.tracked.join() === "feature_used:update_restart" && r.ctx.draftOk === true, r.log);
    t("…trade_stopped:沒在下單那條裝成之後照狀態判一次(不帶確認)", JSON.stringify(r.stops) === JSON.stringify([{ c: null, at: r.log.indexOf("install:ok") + 1 }]), r.stops); }
  { const r = rig({ trading: false, phase: "ready", draft: "dirty" }), res = await r.run({ confirmed: true });
    t("…有草稿也不跑 draftGate、不跳系統框(草稿那句 §4.1 已經講了)", res.ok === true && !r.log.includes("draftGate") && !r.log.includes("draftDirty") && !r.log.includes("NATIVE DIALOG"), r.log); }
  { const r = rig({ trading: false, phase: "ready", go: true }), res = await r.run();
    t("沒在下單、沒帶 confirmed(選單列入口):主行程叫畫面開 §4.1(plain、帶已暫存的版號),按重新啟動才 install", res.ok === true && r.log.join() === "ask:plain,install:ok,noteManual,used,installWatch" && r.boxes[0].data.v === "0.1.36", r.log); }
  { const r = rig({ trading: false, phase: "ready", go: false, draft: "clean" }), res = await r.run();
    t("…§4.1 按取消:回 CANCELED,不 install、不送埋點、draftOk 不設", res.error === "CANCELED" && r.log.join() === "ask:plain" && r.tracked.length === 0 && r.ctx.draftOk === false, r.log); }
  for (const bad of [{ confirmed: "true" }, { confirmed: 1 }, "confirmed", null]) {
    const r = rig({ trading: false, phase: "ready", go: false }); await r.run(bad);
    t("confirmed 只認 === true(" + JSON.stringify(bad) + " 當沒帶,照樣先問)", r.log.join() === "ask:plain", r.log); }
  { const r = rig({ trading: false, phase: "ready", draft: "clean", installRes: { ok: false, error: "NOT_READY" } }), res = await r.run({ confirmed: true });
    t("…install 沒成:收回 draftOk、不送埋點(不多算,稽核 P2-6)", res.ok === false && r.ctx.draftOk === false && r.tracked.length === 0, r.log);
    t("…install 沒成:trade_stopped 不判(app 照常開著,交給 traySync)", r.stops.length === 0, r.stops); }
  { const r = rig({ trading: true, go: true, draft: "dirty" }), res = await r.run();
    t("下單中、有草稿:主行程用 draftDirty 判,草稿那句併進 §4.2(unsaved: true);按確認照樣停單收工再 install,draftOk 記下",
      res.ok === true && r.log[0] === "draftDirty" && !r.log.includes("draftGate") && r.boxes.length === 1 && r.boxes[0].kind === "trading" && r.boxes[0].data.unsaved === true && r.log.includes("install:ok") && r.ctx.draftOk === true, [r.log, r.boxes]); }
  { const r = rig({ trading: true, go: false, draft: "dirty" }), res = await r.run();
    t("…按取消:什麼都不動、draftOk 不設", res.error === "CANCELED" && !r.log.includes("stop:start") && !r.log.some((x) => /^install/.test(x)) && r.ctx.draftOk === false, r.log); }
  { const r = rig({ trading: true, go: false, draft: "clean" }); await r.run();
    t("…下單中、沒有草稿:§4.2 的 unsaved 是 false", r.boxes.length === 1 && r.boxes[0].data.unsaved === false, r.boxes); }
  { const r = rig({ trading: true, go: false }); await r.run({ confirmed: true });
    t("下單中帶 confirmed(§4.1 開著時開始下單):照樣改問 §4.2,不直接裝", r.boxes.length === 1 && r.boxes[0].kind === "trading" && !r.log.some((x) => /^install/.test(x)), r.log); }
  // 稽核 P3-2:下單中按更新、查草稿那段剛好停了單 → 改走直接裝之前要先開 §4.1(草稿那句在那裡)
  { const r = rig({ trading: true, phase: "blocked", draft: "dirty", stopDuringDraft: true, go: false }), res = await r.run();
    t("P3-2 下單中查草稿時剛好停單:改開 §4.1,按取消就不 install", res.error === "CANCELED" && r.log.join() === "draftDirty,ask:plain", r.log); }
  { const r = rig({ trading: true, phase: "blocked", draft: "dirty", stopDuringDraft: true, go: true }), res = await r.run();
    t("P3-2 …§4.1 按重新啟動:問過才 install", res.ok === true && r.log.join() === "draftDirty,ask:plain,install:ok,noteManual,used,installWatch" && r.ctx.draftOk === true, r.log); }
  { const r = rig({ trading: false, phase: "ready" }); let n = 0;
    r.ctx.updAsk = (kind) => { r.boxes.push({ kind }); r.log.push("ask:" + kind); n++; if (n === 1) r.ctx.tradeMaybeLive = () => ({ venue: "binance" }); return Promise.resolve(n === 1); };
    const res = await r.run();
    t("§4.1 開著時開始下單:按重新啟動後主行程改問 §4.2(由主行程回畫面開),不直接裝", r.log.join() === "ask:plain,ask:trading" && res.error === "CANCELED", r.log); }
  // 稽核 P3-1:直接裝送出之後 Squirrel／NSIS 才失敗(onState phase error、restarting 不是 installing):收回 draftOk
  { const ON = cut(src, "const onState = (st) =>").replace(/^const onState = /, ""), log = [];
    const ctx = { BrowserWindow: { getAllWindows: () => [] }, _officialBackup: null, restarting: null, draftOk: true, app: { quit: () => log.push("app.quit") }, installFailed: () => log.push("installFailed"), updReadyNote: () => {}, upNotesKick: (v) => log.push("notes:" + v), _upStaged: null };
    const on = new Function("ctx", "with (ctx) { return (" + ON + "); }")(ctx);
    on({ phase: "ready", version: "0.1.36" }); const kept = ctx.draftOk;
    on({ phase: "error" }); const dropped = ctx.draftOk === false && log.join() === "notes:0.1.36";
    ctx.draftOk = true; ctx.restarting = "installing"; on({ phase: "error" });
    t("P3-1 直接裝之後才失敗:draftOk 收回(下次結束照樣問草稿);installing 之後失敗走 installFailed;進 ready 時抓一次更新說明", kept === true && dropped && log.join() === "notes:0.1.36,installFailed", [kept, dropped, log]); }
  { const r = rig({ trading: false, phase: "ready", installing: true }), res = await r.run({ confirmed: true });
    t("0.1.12 背景安裝的 pip 在跑:先收掉 pip(等它結束)再 install", res.ok === true && r.log.join() === "engineAbort,install:ok,noteManual,used,installWatch", r.log); }
  { const r = rig({ trading: true, go: true, installing: true }), res = await r.run();
    t("0.1.12 下單中、按確認、pip 也在跑:停單收完 → 收 pip → install", res.ok === true && r.log.join() === "ask:trading,used,quitConfirmed=true,noteQuit,stop:start,stop:done,engineAbort,install:ok,noteManual,installWatch", r.log); }
  { const r = rig({ trading: true, go: false }), res = await r.run();
    t("下單中、按取消:沒 noteQuit、沒 stop、沒 install;回 CANCELED", res.error === "CANCELED" && r.log.join() === "ask:trading", r.log);
    t("…取消後旗標都還原:quitConfirmed 沒設、restarting 沒設(下次結束 / 再按照樣會問)", r.confirmed() === false && r.ctx.restarting === null);
    t("…按取消不送埋點(沒有用到)", r.tracked.length === 0);
    t("§4.2 的內容由主行程算:交易所名(venueName)、雲端在下單與否、草稿;畫面不重算", JSON.stringify(r.boxes[0].data) === '{"venue":"Binance","cloud":false,"unsaved":false,"paper":false}', r.boxes[0]); }
  // 原本接模擬、後來加開真錢帳戶(形狀同 runtime trade_accounts／local_daemon infos):記號跟框裡列的交易所同一回事
  { const RAW = { ...READY, order: false, account: false }, run = { running: true, wanted: true };
    const box = async (row, rec, extra) => { const r = rig({ trading: true, go: false, report: { self_ledger: true, close_state: { paper: "nothing", okx__a2: "nothing" }, venues: { paper: READY, okx__a2: RAW }, halt: { halted: false }, trade_accounts: [{ id: "paper", bound: true }, { id: "okx__a2", bound: true, ...row }], daemon: { reconciler: run, reconcilers: { paper: run, okx__a2: rec || run } }, ...extra } });
      r.ctx.tradeMaybeLive = () => ({ venue: "paper" }); r.ctx.tmLabels = L; await r.run(); return r.boxes[0].data; };
    const web = { halt: { halted: true, source: "web", at: "2026-12-30T00:00:01" } }, a = await box({}), b = await box(web), d = await box({}, { running: false, wanted: true });
    t("§4.2 模擬加真錢:真錢帳戶在下單(含當掉正要自己再起來)→ 標真錢;它停著、那裡也沒有部位 → 標模擬、只列模擬", a.paper === false && a.venue === "模擬交易、OKX" && d.paper === false && b.paper === true && b.venue === "模擬交易", [a, b, d]);
    const held = await box({ ...web, last_reconcile: { ts: new Date().toISOString(), ledger: { BTCUSDT: { size: 1 } }, orders: [] } }, null, { close_state: { paper: "nothing" } });
    t("§4.2 …真錢帳戶停著但還有部位(框裡會列它)→ 標真錢", held.paper === false && held.venue === "模擬交易、OKX", held);
    const err = rig({ trading: true, go: false, report: { error: "x", daemon: { reconciler: run, reconcilers: { paper: run, okx__a2: run } } } }); err.ctx.tradeMaybeLive = () => ({ venue: "paper" }); err.ctx.tmLabels = L; await err.run();
    t("§4.2 這一輪讀不到回報:照各帳戶的對帳器列、不標模擬", err.boxes[0].data.paper === false && err.boxes[0].data.venue === "模擬交易、OKX", err.boxes[0]); }
  { const r = rig({ trading: true, go: false, venues: { paper: READY } }); r.ctx.tradeMaybeLive = () => ({ venue: "paper" }); r.ctx.venueName = () => "模擬交易"; await r.run();
    t("§4.2 只有模擬帳戶:paper: true(畫面出模擬記號)", r.boxes[0].data.paper === true, r.boxes[0]); }
  { const r = rig({ trading: true, go: false, venues: { paper: READY, president: READY, binance: { credentials: true } } }); r.ctx.tradeMaybeLive = () => ({ venue: "paper" }); await r.run();
    t("§4.2 模擬加真錢(統一)同時下單:排序後第一個是 paper 也標真錢(paper: false;同畫面 trCfPaperOnly,沒連好的不算)", r.boxes[0].data.paper === false, r.boxes[0]); }
  { const r = rig({ trading: true, go: false }); r.ctx.tradeMaybeLive = () => ({ venue: null }); r.ctx.venueName = () => ""; await r.run();
    t("§4.2 讀不到交易所(tradeMaybeLive 只知道可能在下單):不給 paper、venue 空字串(畫面不出記號、換不帶名字的那句)", !("paper" in r.boxes[0].data) && r.boxes[0].data.venue === "", r.boxes[0]); }
  { const r = rig({ trading: true, cloud: true, go: false }); await r.run();
    t("雲端也確定在下單:§4.2 帶 cloud: true(畫面加 tm.quitCloudNote)", r.boxes[0].data.cloud === true); }
  t("系統原生框退役:restartToUpdate 裡沒有 dialog.showMessageBox、沒有 stayGo、沒有 updateBody", !/showMessageBox|stayGo|updateBody/.test(RESTART));
  { const r = rig({ trading: true, go: true }), res = await r.run();
    t("按確認:順序 quitConfirmed=true → noteQuit → stop 收完 → install(收工走結束 app 同一條)", r.log.join() === "ask:trading,used,quitConfirmed=true,noteQuit,stop:start,stop:done,install:ok,noteManual,installWatch" && res.ok === true, r.log);
    t("…trade_stopped:按確認之後、noteQuit 之前判成 update,只一次", JSON.stringify(r.stops) === JSON.stringify([{ c: "update", at: r.log.indexOf("noteQuit") }]), r.stops);
    t("…交給 quitAndInstall 之後 restarting = installing(紅燈、Cmd+Q 放行,它要關視窗才能重開)", r.ctx.restarting === "installing");
    t("…沒有另外接回下單(重開後對帳器照規矩停著)", !/_tradeHost\.(start|send)\(|tradeHost\(\)\.(start|send)\(|tradeStartIfReady|"resume"/.test(RESTART));
    t("…埋點 feature_used update_restart 一次(確認後,stop 最多 11 秒,送得出去)", r.tracked.join() === "feature_used:update_restart"); }

  // ── 稽核 P1-1:確認到裝好之間(probe A / A2 / B)──
  { const r = rig({ trading: true, go: true }); const p1 = r.run(); await sleep(10);
    t("收工中 restarting = stopping(send-message 回忙碌、選單列那一行停用、紅燈只收視窗都看它)", r.ctx.restarting === "stopping");
    const p2 = r.run(); const res = await Promise.all([p1, p2]);
    t("A 收工中再按一次:不開第二個框、noteQuit / stop / install 各一次,第二次回 ASKING", r.boxes.length === 1 && r.log.filter((x) => x === "noteQuit").length === 1 && r.log.filter((x) => x === "stop:start").length === 1
      && r.log.filter((x) => /^install:/.test(x)).length === 1 && res[1].error === "ASKING", [r.log, res]); }
  { const r = rig({ trading: true, go: true }); const p1 = r.run(); await sleep(10);
    const src2 = cut(src, "async function startTurn(");
    t("B 收工中送聊天:startTurn 把 restarting 算進忙碌(回合開不起來,不會被無聲砍掉)", /if \(restarting \|\| turns\.has\(sid\)\) return \{ busy: true \};/.test(src2) && !!r.ctx.restarting); await p1; }
  { const r = rig({ trading: true }); r.ctx.updAsk = (kind) => { r.boxes.push({ kind }); r.log.push("ask:" + kind); r.ctx.turnStarting = true; return Promise.resolve(true); };
    const res = await r.run();
    t("框開著時回合開始了(程式觸發):按確認也不收工,回 TURN_BUSY,旗標不動", res.error === "TURN_BUSY" && !r.log.includes("noteQuit") && !r.log.includes("stop:start") && r.confirmed() === false && r.ctx.restarting === null, r.log); }
  // ── 稽核 P1-2:收工前 phase 變了 / 收工後沒裝成(probe C)──
  { const r = rig({ trading: true }); r.ctx.updAsk = (kind) => { r.boxes.push({ kind }); r.log.push("ask:" + kind); r.setPhase("error"); return Promise.resolve(true); };
    const res = await r.run();
    t("C 框開著時 updater 出錯(phase → error):不收工、回 NOT_READY、quitConfirmed 沒設", res.error === "NOT_READY" && !r.log.includes("noteQuit") && !r.log.includes("stop:start") && r.confirmed() === false && r.ctx.restarting === null, r.log); }
  { const r = rig({ trading: true, go: true }); const p = r.run(); await sleep(10); r.setPhase("error"); const res = await p;
    t("C' 收工期間 phase → error、install 回 NOT_READY:改走 app.quit()(已同意停單,不留停一半、app 沒重開)", r.log.slice(-2).join() === "install:NOT_READY,app.quit" && res.quit === true, r.log); }
  { const r = rig({ trading: true, go: true, installRes: { ok: false, error: "TRADING" } }), res = await r.run();
    t("收工後 install 不管回什麼錯(TRADING 也一樣):一律 app.quit()", r.log.slice(-2).join() === "install:TRADING,app.quit" && res.quit === true, r.log); }
  { const r = rig({ trading: true, go: true, noteQuitThrows: true }); let threw = false, res = null; try { res = await r.run(); } catch (_) { threw = true; }
    t("確認後整段拋例外(noteQuit 炸了):不往外拋,改走 app.quit()", !threw && res && res.quit === true && r.log.slice(-1)[0] === "app.quit", r.log); }
  for (const k of ["noteQuitThrows", "stopThrows"]) { const r = rig({ trading: true, go: true, installing: true, [k]: true }); let threw = false; try { await r.run(); } catch (_) { threw = true; }
    t("…" + k + ":改走 app.quit() 之前照樣收掉背景編譯／預熱(installing 時 before-quit 不看 compiling(),這裡不收會留孤兒;稽核 rel-020 P3-B)",
      !threw && r.log.slice(-2).join() === "engineAbort,app.quit" && r.ctx.restarting === "installing", r.log); }
  { const r = rig({ trading: true, go: true, installThrows: true }); let threw = false; try { await r.run(); } catch (_) { threw = true; }
    t("install 拋例外:同上,app.quit()", !threw && r.log.slice(-1)[0] === "app.quit", r.log); }
  { const r = rig({ trading: true, asking: true }), res = await r.run();
    t("已經有確認框開著(quitAsking,跟結束攔截共用):不疊第二個,回 ASKING", res.error === "ASKING" && r.boxes.length === 0 && r.log.length === 0); }
  { const r = rig({ trading: true, moveAsking: true }), res = await r.run();
    t("搬移框開著(moveAsking):更新重開也不疊框,回 ASKING(稽核 integ-0124 P2-2)", res.error === "ASKING" && r.boxes.length === 0 && r.log.length === 0); }
  { const r = rig({ trading: true }); r.ctx.quitting = true; const res = await r.run();
    t("app 已經在結束(quitting):不問、不收工,回 ASKING", res.error === "ASKING" && r.log.length === 0); }
  { const r = rig({ trading: false, turn: true, phase: "ready" }), res = await r.run({ confirmed: true });
    t("本機回合在跑:回 TURN_BUSY、不裝(帶 confirmed 也一樣)", res.error === "TURN_BUSY" && r.log.length === 0); }
  { const r = rig({ trading: false, phase: "downloading" }), res = await r.run({ confirmed: true });
    t("還沒下載好:回 NOT_READY", res.error === "NOT_READY" && r.log.length === 0); }
  // ── 設計複驗 0.1.10:restarting 一變就推給畫面、重建選單列(不等 5 秒)──
  { const SR = cut(src, "function setRestarting("), sent = [], steps = [];
    const ctx = { restarting: null, _officialBackup: null, updater: () => ({ state: () => ({ phase: "blocked" }) }), startStep: (w, f) => steps.push(w), traySync: () => {},
      BrowserWindow: { getAllWindows: () => [{ isDestroyed: () => false, webContents: { send: (ch, a) => sent.push([ch, a]) } }] } };
    const setR = new Function("ctx", "with (ctx) { " + SR + "\n return setRestarting; }")(ctx);
    setR("stopping");
    t("setRestarting:設旗標、當下推 update-state(restarting: true)、重建選單列", ctx.restarting === "stopping" && sent.length === 1 && sent[0][0] === "update-state" && sent[0][1].restarting === true && sent[0][1].phase === "blocked" && steps.join() === "tray", sent);
    const trS = fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8");
    t("選單列的「重新啟動中…」:trPushLabels 交 tm.restarting、主行程英文退路 Restarting…;兩語逐字", /restarting: t\("tm\.restarting"\)/.test(trS) && /restarting: "Restarting…",/.test(src)
      && zh("tm.restarting") === "重新啟動中…" && zh("up.restarting") === "重新啟動中…" && /"tm\.restarting": "Restarting…"/.test(S) && /"up\.restarting": "Restarting…"/.test(S));
    t("restartToUpdate 設 restarting 一律經 setRestarting(沒有直接賦值)", !/\brestarting = /.test(RESTART) && (RESTART.match(/setRestarting\(/g) || []).length === 5
      && /handle\("update-state", \(\) => \(\{ \.\.\.updater\(\)\.state\(\), backup: _officialBackup, restarting: !!restarting \}\)\);/.test(src)
      && /send\("update-state", \{ \.\.\.st, backup: _officialBackup, restarting: !!restarting \}\)/.test(src)); }

  // ── 主行程其他接點(原文)──
  { const bq = cut(src, 'app.on("before-quit", (e) =>'), close = cut(src, 'app.on("browser-window-created", (_e, win) =>'), up = cut(src, "function updater(");
    t("收工中按 Cmd+Q:before-quit 先擋(restarting === stopping),不再跑一次 stop、不跟 quitAndInstall 搶", /^app\.on\("before-quit", \(e\) => \{\n[^\n]*\n  if \(restarting === "stopping"\) \{ e\.preventDefault\(\); return; \}/.test(bq));
    t("收工中按紅燈:只收視窗;交給 quitAndInstall 之後放行(它要關視窗才能重開)", /if \(restarting === "stopping"\) \{ e\.preventDefault\(\); win\.hide\(\); return; \}/.test(close));
    t("before-quit 兩道確認框:showMain 在設 quitAsking 之前、包在 try(稽核 P2-1)", (bq.match(/try \{ showMain\(\); \} catch \(_\) \{[^}]*\}\n    quitAsking = true;/g) || []).length === 2 && !/quitAsking = true;\n    showMain\(\);/.test(bq));
    t("quitAndInstall 自己失敗(Squirrel 非同步出錯,phase → error)而 restarting = installing:走 installFailed(下面逐條跑)", /if \(restarting === "installing" && st\.phase === "error"\) installFailed\(\);/.test(up)); }

  // ── §4 askMoveToApps ──
  // 搬移整段、before-quit、草稿框、下單判定都用 main.js 原文;只有 Electron、常駐程式的狀態、畫面是假的
  const ORIG = [cut(src, "function tradeLive("), cut(src, "function tradeMaybeLive("), cut(src, "function draftMainWin("), "async " + cut(src, "function draftDirty("), "async " + cut(src, "function draftGate("), cut(src, "function quitCanceled("), cut(src, "function updSchedJobs("), "const STRAT_DIR = () => path.join(stratHome, \"strategies\");"].join("\n").replace(/async async/g, "async");
  const BQ_SRC = cut(src, 'app.on("before-quit", (e) =>') + ");";
  const LIVE_ST = { alive: true, running: true, report: { venues: { paper: { credentials: 1, pair: 1, order: 1, account: 1 } }, halt: { halted: false }, reconciler: { alive: true }, daemon: { heartbeat_at: Date.now() / 1000, reconciler: { running: true } } } };
  const mkSt = (o) => { const x = JSON.parse(JSON.stringify(LIVE_ST)); if (o.halted) x.report.halt.halted = true; if (o.stopped) { x.report.reconciler.alive = false; x.report.daemon.reconciler = { running: false }; } if (o.flat) x.report.daemon.flattening = true; if (o.stale) { x.alive = false; x.report.daemon.heartbeat_at = Date.now() / 1000 - o.stale; } if (o.gone) x.running = false; if (o.sent) x.closing = true; Object.assign(x.report, o.rep || {}); Object.assign(x.report.daemon, o.dm || {}); return x; };
  const IDLE_ST = mkSt({ stopped: true });
  const moveRig = (o) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "blave-move-")), log = [], errs = [], tracked = [], boxes = [], on = {};
    if (o.declined) fs.writeFileSync(path.join(dir, "move-declined.json"), "{}");
    const win = { destroyed: false, focused: !o.back, isDestroyed() { return this.destroyed; }, isFocused() { return this.focused; }, webContents: { getURL: () => "ours", executeJavaScript: () => Promise.resolve(!!ctx.dirty) } };
    const ctx = { tmLabels: o.noLabels ? { moveTitle: "", moveBody: "", moveGo: "", moveNo: "" } : o.noAuthLabels ? { ...L, moveAuthExists: "", moveAuthApps: "", gotIt: "" } : { ...L, unsavedTitle: "DRAFT", unsavedGo: "go", presQuitTitle: "TW", quitTurnTitle: "TURN", quitTurnBody: "" },
      movePlan, fs, path, stratHome: dir, setTimeout, win, dirty: !!o.dirty, moveChecked: true, moveAsked: !!o.askedBefore, moveOwed: false, moveAsking: false, st: o.st || (o.trading ? LIVE_ST : IDLE_ST), stuck: o.stuck !== false,
      startStep: (_w, fn) => fn(), tradeStopQuit: () => null, quitTradeOk: null,   // 0.2.3 trade_stopped(tests/check_shell_telemetry.js 另外測)
      quitting: false, quitConfirmed: false, quitAsking: false, restarting: null, draftOk: false, draftNote: false, lastVenue: "paper", venueReady: (v) => !!(v && v.credentials && v.pair && v.order && v.account), twHeld: !!o.held, moved: false,
      turns: o.turn ? 1 : 0, turnQueue: [], anyTurn: () => ctx.turns > 0, anyTurnOrQueued: () => ctx.turns > 0 || ctx.turnQueue.length > 0, liveTurnCount: () => ctx.turns, quitTurnBody: () => "", draftNoted: (x) => x, twLots: () => ({ held: ctx.twHeld, pres: { lots: 1, known: true }, cap: { lots: 0, known: true } }),
      process: { platform: o.platform || "darwin" }, BrowserWindow: { getAllWindows: () => (o.noMain ? [] : [win]) }, isOurPageUrl: () => true, get _tradeHost() { return { status: () => ctx.st, isRunning: () => !!ctx.daemon, noteQuit() {}, stop: async () => { log.push("stop"); ctx.daemon = false; } }; },
      TT: { stayGo: TT.stayGo, quitDetail: () => "", cloudTrading: () => false, recAny: TT.recAny, addedBound: TT.addedBound, paused: TT.paused, recsOff: TT.recsOff }, cloudSt: () => null, venueName: () => "", showMain: () => log.push("showMain"), setRestarting: (v) => { ctx.restarting = v; }, engineAbort: async () => {}, _codexPkg: null,
      tm: () => ({ track: (ev, p) => tracked.push(ev + ":" + p.name) }), console: { error: (e) => errs.push(String(e)) }, updater: () => ({ state: () => ({ error: ctx.stuck ? "MOVE_NEEDED" : null }) }),
      engineBusy: !!o.engineBusy, engineSetup: () => ({ busy: () => ctx.engineBusy, compiling: () => false }), _engineSetup: null, _engineRun: null, needsAuth: o.needsAuth || null, moveNeedsAuth: () => !!ctx.needsAuth, moveAuthReason: () => ctx.needsAuth || null,
      app: { isPackaged: o.packaged !== false, getPath: () => dir, isInApplicationsFolder: () => { log.push("inApps?"); return !!o.inApps; }, on: (ev, f) => { on[ev] = f; },
        quit: () => { const e = { p: false, preventDefault() { this.p = true; } }; on["before-quit"](e); if (!e.p) log.push("ended"); },
        // 同 Electron bundle mover:bundle 已經搬走,最後才 Quit;before-quit 擋下也照樣回 true
        moveToApplicationsFolder: () => { log.push("move"); if (o.moveThrows) throw new Error("perm"); if (o.moveRes === false) return false; ctx.moved = true; ctx.app.quit(); return true; } },
      dialog: { showMessageBox: (_w, opts) => { log.push("dialog"); boxes.push(opts); ctx.box = opts; if (o.onDialog) o.onDialog(ctx, opts, boxes.length);
        const res = opts.message === L.moveTitle ? o.response : opts.message === "DRAFT" ? (o.leave ? TT.stayGo("darwin", "", "").goIndex : TT.stayGo("darwin", "", "").cancelId) : opts.cancelId; return Promise.resolve({ response: res }); } } };
    const api = new Function("ctx", "with (ctx) { " + MOVE_ALL + "\n" + ORIG + "\n" + BQ_SRC + "\n return { askMoveToApps, moveKick, quitCanceled, draftGate }; }")(ctx);
    const marked = () => fs.existsSync(path.join(dir, "move-declined.json"));
    const settle = async () => { for (let i = 0; i < 8; i++) await tick(); };
    const kick = async () => { api.moveKick(); await settle(); };
    const asks = () => boxes.filter((b) => b.message === L.moveTitle).length;
    return { fn: api.askMoveToApps, api, kick, settle, log, errs, tracked, ctx, marked, dir, boxes, asks };
  };
  // 長工作:組合回測與最佳化在狀態檔,成交測試、更新績效、版本還原重跑在策略資料夾(updSchedJobs 原文讀)
  const JOB_BT = { manager: { backtest_job: { status: "running", started_at: Date.now() / 1000 } } }, JOB_ST = mkSt({ stopped: true, dm: { pid: 42 } });
  const jobFile = (m, rel, doc) => { const f = path.join(m.dir, "strategies", "s1", rel); fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f, JSON.stringify(doc)); };
  const FILES = [["成交測試", "perf_refresh.json", { status: "running", pid: 42, at: Date.now() / 1000, exec_test: true }], ["更新績效", "perf_refresh.json", { status: "running", pid: 42, at: Date.now() / 1000 }], ["版本還原重跑", "versions/rerun.json", { status: "running", at: Date.now() / 1000 }]];
  const tell = (m, message, detail) => { const b = m.ctx.box || {}; return b.type === "info" && b.message === message && (detail ? b.detail === detail : !b.detail) && JSON.stringify(b.buttons) === JSON.stringify([L.gotIt]) && b.defaultId === 0 && b.cancelId === 0; };
  const LOCATION = "新版在這個位置裝不上";
  { const seen = [], m = moveRig({ response: 1, onDialog: (c) => seen.push(c.moveAsking) }), r = await m.fn();
    const a = [], n = moveRig({ response: 0, needsAuth: "apps", onDialog: (c) => a.push(c.moveAsking) }); await n.fn();
    t("P2-2 搬移框與授權提示框開著時 moveAsking = true,關了還原(before-quit / 更新重開看它不疊框)", r === true && seen.join() === "true" && m.ctx.moveAsking === false && a.join() === "true" && n.ctx.moveAsking === false, [seen, a]); }
  { const m = moveRig({ response: 0 }), r = await m.fn();
    t("按「不要移」:寫下記號、沒呼叫 move;不送埋點", r === false && m.marked() && !m.log.includes("move") && m.tracked.length === 0, m.log);
    const b = m.ctx.box;
    t("詢問框:question、標題 / 內文 tm.move.*、鈕 [不要移, 移到應用程式](原生框的鈕不加「…」)、預設是「移」、Esc 是「不要移」", b.type === "question" && b.message === L.moveTitle && b.detail === L.moveBody
      && JSON.stringify(b.buttons) === JSON.stringify([L.moveNo, L.moveGo]) && !/…/.test(L.moveGo) && b.defaultId === 1 && b.cancelId === 0, b);
    t("…同一次啟動再叫:不問第二次", (await m.fn()) === false && m.asks() === 1);
    t("…之後的啟動:有記號就不再自動問", await (async () => { const n = moveRig({ response: 1, declined: true }); return (await n.fn()) === false && n.boxes.length === 0; })()); }
  { const m = moveRig({ response: 1 }), r = await m.fn();
    t("按「移」、搬成功(true):沒寫記號、回 true;按下就送 feature_used app_move;app 真的結束", r === true && !m.marked() && m.ctx.moved && m.log[m.log.length - 1] === "ended" && m.tracked.join() === "feature_used:app_move", m.log); }
  { const m = moveRig({ response: 1, noLabels: true });
    t("畫面還沒交字(tmLabels 空的):不問(中文用戶不先看到英文)", (await m.fn()) === false && m.log.length === 0); }
  { const m = moveRig({ response: 1, inApps: true });
    t("已經在「應用程式」裡:不問", (await m.fn()) === false && m.boxes.length === 0); }
  { const m = moveRig({ response: 1, platform: "win32", needsAuth: "apps" }), n = moveRig({ response: 1, packaged: false, needsAuth: "apps" });
    t("Windows、開發版:不問,也不叫 macOS 限定的 isInApplicationsFolder", (await m.fn()) === false && m.log.length === 0 && (await n.fn()) === false && n.log.length === 0); }

  // ── 自動那一問:下單中、按過「不要移」、平倉中、部位、引擎、回合 ──
  for (const [name, o] of [["下單中", { trading: true }], ["讀不到狀態(可能在下單)", { st: { alive: false, running: true, report: null } }], ["按過「不要移」", { declined: true }], ["統一／群益有部位", { held: true }]]) {
    const m = moveRig({ response: 1, ...o }); await m.fn(); m.ctx.moveOwed = true; await m.kick();
    t("自動不跳框(啟動、唯讀失敗、引擎或回合收尾、視窗到前面都走這支):" + name, m.boxes.length === 0 && !m.ctx.moved && m.ctx.moveAsked === false, m.log); }
  for (const [name, o, clear] of [["引擎安裝中(pip 在跑)", { engineBusy: true }, (c) => { c.engineBusy = false; }], ["回合在跑", { turn: true }, (c) => { c.turns = 0; }], ["全部平倉中(halted+flattening)", { st: mkSt({ halted: true, flat: true }) }, (c) => { c.st = IDLE_ST; }],
    ["剛送出平倉、狀態檔還沒跟上", { st: mkSt({ halted: true, sent: true }) }, (c) => { c.st = IDLE_ST; }], ["回測在跑", { st: mkSt({ stopped: true, rep: JOB_BT }) }, (c) => { c.st = IDLE_ST; }], ["參數最佳化", { st: mkSt({ stopped: true, dm: { optimizing: true } }) }, (c) => { c.st = IDLE_ST; }]]) {
    const m = moveRig({ response: 1, ...o }), r = await m.fn();
    const held = r === false && m.boxes.length === 0 && !m.marked() && m.tracked.length === 0 && m.ctx.moveAsked === false && m.ctx.moveOwed === true;
    await m.kick(); const still = m.boxes.length === 0 && m.ctx.moveOwed === true;
    clear(m.ctx); await m.kick();
    t("自動:" + name + " → 不問、不記、欠著;還沒好再叫仍欠著;好了同一輪補問、照常搬", held && still && m.asks() === 1 && m.ctx.moved, m.log);
    t("…補問之後不再欠、不問第二次", m.ctx.moveOwed === false && (await m.kick(), m.asks() === 1)); }
  { const m = moveRig({ response: 1 }); m.ctx._engineRun = Promise.resolve(); await m.fn(); const early = m.boxes.length; m.ctx._engineRun = null; await m.kick();
    t("引擎那一輪還沒判完(_engineRun 在、沒有子行程):先不問;收尾才問", early === 0 && m.asks() === 1); }
  { const m = moveRig({ response: 1 }); m.ctx.turnQueue.push("x"); await m.fn();
    t("只有排隊中的回合:一樣先等", m.boxes.length === 0 && m.ctx.moveOwed === true); }
  for (const [name, o] of [["主視窗不在最前面(收進背景、最小化、Cmd+H、被蓋住)", { back: true }], ["沒有主視窗", { noMain: true }]]) {
    const m = moveRig({ response: 1, ...o }), r = await m.fn();
    t("自動:" + name + " → 不開框、欠著", r === false && m.boxes.length === 0 && m.ctx.moveOwed === true && m.ctx.moveAsked === false, m.log);
    if (o.back) { await m.kick(); const still = m.boxes.length === 0 && m.ctx.moveOwed; m.ctx.win.focused = true; await m.kick(); t("…主視窗到最前面(focus 叫 moveKick):問", still && m.asks() === 1); } }
  for (const [name, f] of [["quitAsking", (c, v) => { c.quitAsking = v; }], ["restarting", (c, v) => { c.restarting = v ? "installing" : null; }], ["搬移提示框開著", (c, v) => { c.moveAsking = v; }]]) {
    const m = moveRig({ response: 1 }); f(m.ctx, true); await m.fn(); const owed = m.ctx.moveOwed; await m.kick();
    const kept = m.boxes.length === 0 && m.ctx.moveOwed === true; f(m.ctx, false); await m.kick();
    t("P2-3／P2-4 " + name + " 時:不開框、欠著不丟(第一次與補問都是);放開後補問", owed === true && kept && m.asks() === 1, m.log); }
  { const m = moveRig({ response: 0, dirty: true }); m.ctx.moveOwed = true; await m.api.draftGate(null, true); await m.settle();
    const n = moveRig({ response: 0 }); n.ctx.moveOwed = true; n.api.quitCanceled(); await n.settle();
    t("草稿框選留下、結束框按取消之後補問", m.asks() === 1 && n.asks() === 1, [m.log, n.log]); }
  for (const [name, f] of [["quitting", (c) => { c.quitting = true; }], ["要重開更新(restarting)", (c) => { c.restarting = "installing"; }], ["parent 視窗被關掉", (c) => { c.win.destroyed = true; }]]) {
    const m = moveRig({ response: 0, onDialog: f }), r = await m.fn();
    t("框是因為「" + name + "」才回 cancelId:用戶沒選,不記「不要」", r === false && !m.marked(), m.log); }

  // ── 要授權 ──
  for (const [reason, text] of [["exists", L.moveAuthExists], ["apps", L.moveAuthApps]]) {
    const m = moveRig({ needsAuth: reason }), r = await m.fn();
    t("要系統授權(" + reason + "):自動也只跳「知道了」提示、一輪一次;不搬、不記", r === false && tell(m, text) && !m.ctx.moved && !m.marked() && m.tracked.length === 0 && (await m.fn(), m.boxes.length === 1), m.ctx.box);
    const n = moveRig({ needsAuth: reason, declined: true, askedBefore: true }); await n.fn("manual");
    t("…manual 同", tell(n, text) && !n.ctx.moved);
    const k = moveRig({ needsAuth: reason, noAuthLabels: true }); await k.fn();
    t("…提示的字還沒交:不跳、留一行 log", k.boxes.length === 0 && k.errs.some((e) => /\[move\] auth/.test(e))); }

  // ── manual(關於列的連結、更新圓鈕)──
  { const m = moveRig({ response: 1, declined: true, askedBefore: true, back: true }), r = await m.fn("manual");
    t("manual:按過「不要」、這一輪問過、視窗焦點在別處都照問;按「移」就搬", r === true && m.ctx.moved, m.log); }
  for (const [name, o, msg, det] of [["下單中", { trading: true }, LOCATION, L.movePauseFirstBody], ["全部平倉中(掛 HALT)", { st: mkSt({ halted: true, flat: true }) }, LOCATION, L.moveClosingBody], ["全部平倉中(重開後停著、沒掛 HALT,restart_stopped)", { st: mkSt({ stopped: true, flat: true }) }, LOCATION, L.moveClosingBody],
    ["剛送出平倉(早就 HALT、狀態檔還沒有 flattening)", { st: mkSt({ halted: true, sent: true }) }, LOCATION, L.moveClosingBody], ["平倉與回測同時:講平倉", { st: mkSt({ halted: true, flat: true, rep: JOB_BT }) }, LOCATION, L.moveClosingBody],
    ["組合回測在跑", { st: mkSt({ stopped: true, rep: JOB_BT }) }, LOCATION, L.moveJobBody], ["參數最佳化在跑", { st: mkSt({ stopped: true, dm: { optimizing: true } }) }, LOCATION, L.moveJobBody],
    ["說在平倉但 daemon 沒心跳:擋,講可能還在平倉", { st: mkSt({ halted: true, flat: true, stale: 600, gone: true }) }, LOCATION, L.moveClosingUnsureBody], ["引擎在裝", { engineBusy: true }, L.moveWaitEngine], ["統一／群益有部位", { held: true }, L.moveAuthApps], ["已在應用程式(skip)", { inApps: true }, L.moveAuthApps]]) {
    const m = moveRig({ response: 1, ...o }), r = await m.fn("manual");
    t("manual " + name + ":講原因(只有「知道了」)、不搬、不問", r === false && tell(m, msg, det) && m.asks() === 0 && !m.ctx.moved, m.ctx.box); }
  for (const [name, rel, doc] of FILES) {
    const m = moveRig({ response: 1, st: JOB_ST }); jobFile(m, rel, doc); await m.fn("manual");
    const n = moveRig({ response: 1, st: JOB_ST }); jobFile(n, rel, doc); await n.fn(); const owed = n.boxes.length === 0 && n.ctx.moveOwed; fs.rmSync(path.join(n.dir, "strategies"), { recursive: true }); await n.kick();
    const k = moveRig({ response: 1, st: JOB_ST, onDialog: (c, b) => { if (b.message === L.moveTitle) jobFile(k, rel, doc); } }); await k.fn("manual");
    t(name + "在跑:manual 講、不搬;自動不跳框、欠著、跑完補問;框開著時開始跑 → 不搬、講", tell(m, LOCATION, L.moveJobBody) && !m.ctx.moved && owed && n.asks() === 1 && n.ctx.moved && !k.ctx.moved && tell(k, LOCATION, L.moveJobBody), [m.log, n.log, k.log]); }
  { const m = moveRig({ response: 1, st: mkSt({ stopped: true, rep: JOB_BT, dm: { optimizing: true }, stale: 600, gone: true }) }); await m.fn("manual");
    t("長工作:daemon 不活著就當沒有(同 06:00 排程),不擋", m.ctx.moved, m.log); }
  { const m = moveRig({ response: 1, st: mkSt({ halted: true, flat: true, stale: 7 * 3600, gone: true }) }); await m.fn("manual");
    t("flattening 的紀錄超過 6 小時(daemon 早就不在):不擋", m.ctx.moved, m.log); }
  { const m = moveRig({ response: 1, turn: true }), r = await m.fn("manual");
    t("manual 回合在跑:不開框、回 turn(畫面講)", r === "turn" && m.boxes.length === 0 && !m.ctx.moved); }
  for (const [name, o] of [["回 false", { moveRes: false }], ["丟例外", { moveThrows: true }]]) for (const mode of [undefined, "manual"]) {
    const m = moveRig({ response: 1, ...o }); let threw = false; try { await m.fn(mode); } catch (_) { threw = true; }
    t("搬移失敗(" + name + ",mode " + mode + "):不往外拋、沒寫記號、跳「沒有移成功」提示;放行旗標收回", !threw && !m.marked() && tell(m, L.moveFail) && m.ctx.draftOk === false && m.ctx.quitConfirmed === false && !m.log.includes("ended"), m.log); }
  { const m = moveRig({ response: 1, trading: true }); await m.fn("manual"); m.ctx.st = IDLE_ST; m.ctx.moveOwed = true; await m.kick();
    t("manual 的提示不算問過:欠著的自動那一問照補", m.asks() === 1); }

  // ── 按了「移」之後:同步重判,會攔的都先過,搬了就一定結束 ──
  const LATE = [["開始下單", (c) => { c.st = LIVE_ST; }, LOCATION], ["全部平倉開始", (c) => { c.st = mkSt({ halted: true, flat: true }); }, LOCATION], ["重開後停著的平倉(restart_stopped)", (c) => { c.st = mkSt({ stopped: true, flat: true }); }, LOCATION], ["剛送出平倉", (c) => { c.st = mkSt({ halted: true, sent: true }); }, LOCATION], ["回測開始", (c) => { c.st = mkSt({ stopped: true, rep: JOB_BT }); }, LOCATION], ["回合開始", (c) => { c.turns = 1; }, "turn"], ["只剩排隊中的回合", (c) => { c.turnQueue.push("x"); }, "turn"],
    ["引擎開始裝(pip)", (c) => { c.engineBusy = true; }, L.moveWaitEngine], ["引擎那一輪剛開始(還沒有子行程)", (c) => { c._engineRun = Promise.resolve(); }, L.moveWaitEngine], ["統一／群益有部位", (c) => { c.twHeld = true; }, L.moveAuthApps], ["變成要授權", (c) => { c.needsAuth = "apps"; }, L.moveAuthApps], ["按了重新啟動更新", (c) => { c.restarting = "installing"; }, null], ["收工中", (c) => { c.restarting = "stopping"; c.quitConfirmed = true; }, null], ["結束中", (c) => { c.quitting = true; }, null]];
  for (const [name, f, msg] of LATE) for (const mode of [undefined, "manual"]) {
    const m = moveRig({ response: 1, onDialog: (c, b) => { if (b.message === L.moveTitle) f(c); } }), r = await m.fn(mode), said = msg === "turn" ? (mode ? null : L.moveTurn) : msg;
    t("框開著時" + name + "、按「移」(" + (mode || "自動") + "):不搬、不記、不送埋點" + (msg ? ",講原因" : ""), r !== true && !m.ctx.moved && !m.log.includes("move") && !m.marked() && m.tracked.length === 0 && (said ? m.boxes.length === 2 && m.ctx.box.message === said : m.boxes.length === 1), [m.log, m.ctx.box && m.ctx.box.message]); }
  { const m = moveRig({ response: 1, onDialog: (c, b) => { if (b.message === L.moveTitle) c.turns = 1; } });
    t("…manual 回合開始:回 turn 給畫面講", (await m.fn("manual")) === "turn"); }
  // canon「一次啟動最多一次」:框出過就不再自動問,不管按完是被什麼擋下、搬移失敗、草稿選留下
  for (const [name, o] of [["回合開始", { f: (c) => { c.turns = 1; }, u: (c) => { c.turns = 0; } }], ["引擎開始裝", { f: (c) => { c.engineBusy = true; }, u: (c) => { c.engineBusy = false; } }], ["平倉開始", { f: (c) => { c.st = mkSt({ halted: true, flat: true }); }, u: (c) => { c.st = IDLE_ST; } }], ["回測開始", { f: (c) => { c.st = mkSt({ stopped: true, rep: JOB_BT }); }, u: (c) => { c.st = IDLE_ST; } }],
    ["重開更新", { f: (c) => { c.restarting = "installing"; }, u: (c) => { c.restarting = null; } }], ["搬移失敗", { r: { moveRes: false } }], ["草稿選留下", { r: { dirty: true } }], ["按了「不要移」", { r: { response: 0 } }]]) {
    const m = moveRig({ response: 1, ...(o.r || {}), onDialog: (c, b) => { if (o.f && b.message === L.moveTitle) o.f(c); } }); await m.fn(); if (o.u) o.u(m.ctx); try { fs.unlinkSync(path.join(m.dir, "move-declined.json")); } catch (_) { /* 沒記 */ }
    const owed = m.ctx.moveOwed; await m.kick(); await m.fn();
    t("自動問過一次之後(" + name + "):不再自動問、不欠", m.asks() === 1 && owed === false && m.ctx.moveAsked === true && !m.ctx.moved, [m.log, owed]); }
  for (const [name, f, u] of [["結束中又取消", (c) => { c.quitting = true; }, (c) => { c.quitting = false; }], ["重開更新", (c) => { c.restarting = "installing"; }, (c) => { c.restarting = null; }], ["視窗被關掉", (c) => { c.win.destroyed = true; }, (c) => { c.win.destroyed = false; }]]) {
    const m = moveRig({ response: 0, onDialog: (c, b) => { if (b.message === L.moveTitle) f(c); } }); await m.fn(); u(m.ctx); await m.kick(); await m.fn();
    t("框是因為「" + name + "」收掉的也算問過:不記「不要」、這一輪不再問、不欠", m.asks() === 1 && !m.marked() && m.ctx.moveAsked === true && m.ctx.moveOwed === false, m.log); }
  { const seen = [], m = moveRig({ response: 1, dirty: true, onDialog: (c, b) => seen.push([b.message === L.moveTitle ? "ask" : b.message, c.moveAsking]) });
    m.ctx.win.webContents.executeJavaScript = () => { seen.push(["dirty?", m.ctx.moveAsking]); return Promise.resolve(true); }; await m.fn("manual");
    const n = moveRig({ response: 1, moveRes: false, onDialog: (c, b) => seen.push([b.message === L.moveFail ? "fail" : "ask", c.moveAsking]) }); await n.fn("manual");
    t("問草稿、草稿框、失敗提示那一整段 moveAsking 都是 true(Cmd+Q、更新重開不疊框),結束才放", seen.map((x) => x[0]).join() === "ask,dirty?,DRAFT,ask,fail" && seen.every((x) => x[1] === true) && m.ctx.moveAsking === false && n.ctx.moveAsking === false, seen); }
  { const m = moveRig({ response: 1, needsAuth: null, stuck: false, onDialog: (c, b) => { if (b.message === L.moveTitle) c.st = mkSt({ stopped: true, rep: JOB_BT }); } }); await m.fn();
    const n = moveRig({ response: 1, stuck: false, onDialog: (c, b) => { if (b.message === L.moveTitle) c.st = mkSt({ halted: true, flat: true }); } }); await n.fn();
    t("自動、不是裝不上的位置:長工作、平倉剛開始也不講那句,不搬", [m, n].every((x) => x.boxes.length === 1 && !x.ctx.moved)); }
  { const m = moveRig({ needsAuth: "apps" }); await m.fn(); m.ctx.needsAuth = null; await m.fn();
    t("自動出過授權提示也算問過", m.asks() === 0 && m.boxes.length === 1); }
  { const m = moveRig({ response: 1, stuck: false, onDialog: (c, b) => { if (b.message === L.moveTitle) c.st = LIVE_ST; } }); await m.fn();
    t("…自動、不是裝不上的位置:下單中不講「新版在這個位置裝不上」(不是事實),不搬", m.boxes.length === 1 && !m.ctx.moved);
    const n = moveRig({ response: 1, stuck: false, onDialog: (c, b) => { if (b.message === L.moveTitle) c.needsAuth = "exists"; } }); await n.fn();
    t("…其餘(要授權、部位、引擎)不分位置都講", tell(n, L.moveAuthExists) && !n.ctx.moved); }
  { const m = moveRig({ response: 1, dirty: true }), r = await m.fn("manual");
    t("P2-1 有沒存的草稿、草稿框選留下:不搬、放行旗標不動、不記「不要」", r === false && !m.ctx.moved && !m.ctx.draftOk && !m.ctx.quitConfirmed && !m.marked() && m.boxes.map((b) => b.message).join() === L.moveTitle + ",DRAFT" && m.ctx.quitAsking === false && m.ctx.moveAsking === false, m.log); }
  { const m = moveRig({ response: 1, dirty: true, leave: true }), r = await m.fn("manual");
    t("…選離開:搬,before-quit 不再問草稿,app 結束", r === true && m.ctx.moved && m.boxes.length === 2 && m.log[m.log.length - 1] === "ended", m.log); }
  { const m = moveRig({ response: 1, dirty: true, leave: true, onDialog: (c, b) => { if (b.message === "DRAFT") c.st = LIVE_ST; } }); await m.fn("manual");
    t("…草稿框開著時開始下單:不搬", !m.ctx.moved && m.ctx.box.message === LOCATION, m.log); }
  // 假搬移會發 before-quit(同 Electron):關卡用各種組合,搬了就一定結束、沒搬就一定沒發過結束
  { const bad = []; let moved = 0, n = 0;
    for (const dirty of [0, 1]) for (const leave of [0, 1]) for (const held of [0, 1]) for (const queued of [0, 1]) for (const when of ["before", "during", "draft"]) for (const k of ["none", "live", "flat", "sent", "job", "turn", "engine", "restart"]) for (const daemon of [0, 1]) {
      const set = (c) => { if (held) c.twHeld = true; if (queued) c.turnQueue.push("q"); if (k === "live") c.st = LIVE_ST; if (k === "flat") c.st = mkSt({ halted: true, flat: true }); if (k === "sent") c.st = mkSt({ halted: true, sent: true }); if (k === "job") c.st = mkSt({ stopped: true, rep: JOB_BT }); if (k === "turn") c.turns = 1; if (k === "engine") c.engineBusy = true; if (k === "restart") c.restarting = "installing"; };
      const m = moveRig({ response: 1, dirty, leave, onDialog: (c, b) => { if ((when === "during" && b.message === L.moveTitle) || (when === "draft" && b.message === "DRAFT")) set(c); } });
      m.ctx.daemon = !!daemon; if (when === "before") set(m.ctx);
      await m.fn("manual"); await m.settle(); n++; if (m.ctx.moved) moved++;
      const gated = held || queued || k !== "none", took = m.ctx.moved && gated && !(when === "draft" && !dirty);
      if (m.ctx.moved ? !m.log.includes("ended") || m.boxes.some((b) => ["TW", "TURN"].includes(b.message)) || took || (dirty && !leave) : m.log.includes("ended") || m.ctx.quitConfirmed) bad.push([dirty, leave, held, queued, when, k, daemon, m.log]); }
    t("P2-1 假搬移會發 before-quit:" + n + " 種組合,搬了(" + moved + " 次)就一定結束、中途沒有別的結束框;關卡成立時一次都沒搬", bad.length === 0 && moved > 0, bad.slice(0, 2)); }
  { const m = moveRig({ response: 1 }); m.ctx.daemon = true; let tel = 0; m.ctx.quitTelOnce = () => tel++ === 0; m.ctx.quitTelemetry = async () => { await tick(); };   // before-quit 先等 app_quit 埋點出門再走第二次
    await m.fn("manual"); m.ctx.turns = 1; m.ctx.st = LIVE_ST; await m.settle(); await m.settle();
    t("搬完、等埋點與 daemon 收工那幾秒新開了回合或下單:照樣結束,不再跳框(bundle 已經不在)", m.ctx.moved && m.log.includes("stop") && m.log.includes("ended") && m.boxes.length === 1, m.log); }
  { const m = moveRig({ response: 1 }); m.ctx.moveAsking = true; m.ctx.app.quit();
    t("P2-2 搬移框開著時按結束:擋、不疊框,把視窗帶到前面(showMain);沒開搬移框的不多叫", m.log.join() === "showMain" && (() => { const n = moveRig({}); n.ctx.draftOk = true; n.ctx.app.quit(); return n.log.join() === "ended"; })(), m.log); }
  // ── P2-7 位置的接線 ──
  { const LOC = /^const appLoc = [^\n]*$/m.exec(src)[0], { appLocation } = require("../shell/updater.js"), asked = [];
    const run = (exe, inApps, o = {}) => new Function("ctx", "with (ctx) { " + LOC + "\nreturn appLoc(); }")({ appLocation: (x) => { asked.push(x); return appLocation({ ...x, access: () => {} }); }, process: { platform: o.platform || "darwin" }, app: { isPackaged: o.packaged !== false, getPath: (k) => (k === "exe" ? exe : null), isInApplicationsFolder: () => inApps } });
    t("appLoc(main.js 原文):真的把 exe 路徑、平台、打包、是否在應用程式交給 appLocation", run("/private/var/folders/x/AppTranslocation/U/d/Blave.app/Contents/MacOS/Blave", false) === "translocated" && run("/Applications/Blave.app/Contents/MacOS/Blave", true) === "apps" && run("/Users/x/Blave.app/Contents/MacOS/Blave", false) === "other_writable" && run("C:/x", false, { platform: "win32" }) === "na" && run("/x/Blave.app/Contents/MacOS/Blave", false, { packaged: false }) === "na");
    const up = cut(src, "function updater(");
    t("updater 接上 location 與 onReadOnly(拿掉就永遠是 na、MOVE_NEEDED 不會出現)", /\n    location: appLoc,\n/.test(up) && /\n    onReadOnly: \(\) => \{ askMoveToApps\(\)\.catch\(/.test(up)); }
  t("接線:trade-labels 第一次收到字才判一次(moveChecked),包在 startStep 裡、Promise 的錯誤只留 log",
    /if \(!moveChecked\) \{ moveChecked = true; startStep\("move to apps", \(\) => \{ askMoveToApps\(\)\.catch\(/.test(cut(src, 'ipcMain.on("trade-labels", (e, labels) =>')));
  t("記號檔在 userData(同 p1-notified.json 的做法)、只寫一個小 JSON", /const moveDeclinedPath = \(\) => path\.join\(app\.getPath\("userData"\), "move-declined\.json"\);/.test(src) && /fs\.writeFileSync\(moveDeclinedPath\(\), JSON\.stringify\(\{ declined: true \}\), \{ mode: 0o600 \}\)/.test(MOVE));

  // ── 稽核 P2-4:.app 換了位置之後 venv 的 python 是斷掉的連結 → 開機就修、修好就起 daemon(不等送第一句話)──
  { const TSI = cut(src, "function tradeStartIfReady("), VLB = cut(src, "function venvLinkBroken("), EES = cut(src, "function ensureEngineShared(");
    const venv = (o) => {
      const log = []; let linkOk = !o.broken, runs = 0; const pend = [];
      const ctx = { WIN: !!o.win, VENV_PY: "/b/venv/bin/python", WS: "/b/ws", venvRepairTried: false, _engineRun: null, console: { error: (m) => log.push("err:" + m) }, moveKick: () => {},
        fs: { existsSync: (p) => (p === "/b/venv/bin/python" ? linkOk : true), lstatSync: () => ({ isSymbolicLink: () => true }) },
        tradeHost: () => ({ start: () => log.push("daemon") }), binanceLink: () => ({ start: () => log.push("binance") }),
        ensureEngine: () => { runs++; log.push("ensure"); return new Promise((ok, no) => pend.push(() => { if (o.fail) no(new Error("pip")); else { if (!o.stillBroken) linkOk = true; ok(); } })); } };
      const api = new Function("ctx", "with (ctx) { " + [TSI, VLB, EES].join("\n") + "\n return { tradeStartIfReady, ensureEngineShared }; }")(ctx);
      return { api, log, ctx, runs: () => runs, finish: async () => { while (pend.length) pend.shift()(); await tick(); await tick(); } };
    };
    { const v = venv({ broken: false }); v.api.tradeStartIfReady();
      t("venv 好的:照舊直接起 daemon,不修", v.log.join() === "daemon,binance"); }
    { const v = venv({ broken: true }); v.api.tradeStartIfReady();
      t("斷掉的連結:不起 daemon、先修(ensureEngine)", v.log.join() === "ensure" && v.runs() === 1);
      const p2 = v.api.ensureEngineShared();
      t("修的途中送第一句話(ensure-engine):共用同一份,不再跑第二支 -m venv / pip", v.runs() === 1);
      await v.finish(); await p2;
      t("修好之後自己起 daemon(進度不經這裡:enginesetup 的快照推給畫面)", v.log.join() === "ensure,daemon,binance", v.log);
      v.api.tradeStartIfReady(); t("…之後再叫:照舊起(不再修)", v.runs() === 1); }
    { const v = venv({ broken: true, fail: true }); v.api.tradeStartIfReady(); await v.finish();
      t("修失敗:只留一行 log、不起 daemon、不拋;這次啟動不再自動試(留給送訊息那條路)", v.log[0] === "ensure" && v.log.some((x) => /venv repair failed/.test(x)) && !v.log.includes("daemon") && (v.api.tradeStartIfReady(), v.runs() === 1), v.log); }
    { const v = venv({ broken: true, stillBroken: true }); v.api.tradeStartIfReady(); await v.finish();
      t("修完還是斷的:不起、不迴圈", v.runs() === 1 && !v.log.includes("daemon")); }
    { const v = venv({ broken: true, win: true }); v.api.tradeStartIfReady();
      t("Windows:venv 沒有連結,不走這條", v.runs() === 0 && v.log.length === 0); }
    t("接線:ensure-engine 與開 app 的背景安裝都走 ensureEngineShared(同一份);快照只送給我們的頁", /handle\("ensure-engine", \(\) => ensureEngineShared\(\)\.then\(\(r\) => \{ tradeStartIfReady\(\); return r; \}\)\);/.test(src)
      && /function engineKick\(\) \{\s*ensureEngineShared\(\)/.test(src) && (src.match(/ensureEngine\(/g) || []).length === 2
      && /if \(!w\.isDestroyed\(\) && isOurPageUrl\(w\.webContents\.getURL\(\)\)\) w\.webContents\.send\("engine-state", s\)/.test(src)); }

  // ── 0.1.12 結束 app:背景安裝的 pip 在跑就先收掉(稽核 0.1.12 P1-1);沒在裝、常駐程式也沒在跑就直接放行 ──
  { const BQ = cut(src, 'app.on("before-quit", (e) => {');
    const NAME = (tmLabels) => new Function("TT", "tmLabels", src.match(/\nconst venueName = [^\n]+/)[0] + "; return venueName;")(TT, tmLabels);
    const quitRig = (o) => {
      const log = [], ctx = { restarting: null, quitting: false, quitConfirmed: false, quitAsking: false, draftOk: true, draftNote: false, draftNoted: (d) => d, moveAsking: !!o.moveAsking, anyTurn() { return !!(this.activeTurn || this.turnStarting); }, anyTurnOrQueued() { return !!(this.activeTurn || this.turnStarting); }, turnQueue: [], liveTurnCount() { return this.activeTurn || this.turnStarting ? 1 : 0; }, activeTurn: o.turn ? {} : null, turnStarting: false,
        tradeMaybeLive: () => (o.live ? { venue: "binance" } : null), showMain: () => log.push("showMain"), BrowserWindow: { getAllWindows: () => [] }, tmLabels: { ...L, quitBody: o.body || "q {venue}", quitTitle: "t", quitTurnTitle: "tt", quitTurnBody: "tb" }, venueName: () => o.venue || "Binance", siteLang: () => o.lang || "zh", quitVenue: (...a) => ctx.qv(...a), cloudSt: () => null, twLots: () => { const z = { lots: 0, known: true }, w = { pres: z, cap: z, ...o.tw }; return { ...w, held: [w.pres, w.cap].some((x) => !x.known || x.lots > 0) }; },
        TT: { ...TT, cloudTrading: () => !!o.cloudOn }, process: { platform: "darwin" }, dialog: { showMessageBox: (_w, b) => { log.push("dialog"); ctx.detail = b && b.detail; return new Promise(() => {}); } },
        _tradeHost: o.report ? { isRunning: () => true, status: () => ({ report: o.report }), stop: async () => {} } : o.daemon ? { isRunning: () => true, status: () => null, stop: () => new Promise((ok) => setTimeout(() => { log.push("daemon:stopped"); ok(); }, 10)) } : null,
        _codexPkg: o.codex ? { busy: () => true, abort: () => new Promise((ok) => setTimeout(() => { log.push("codexAbort"); ok(true); }, 5)) } : null,   // 0.1.39 Codex 引擎套件下載中
        _engineSetup: { busy: () => !!o.installing, compiling: () => !!o.compiling }, engineAbort: () => new Promise((ok) => setTimeout(() => { log.push("engineAbort"); ok(true); }, 5)),
        app: { on: (ev, fn) => { ctx.handler = fn; }, quit: () => log.push("app.quit") } };
      if (o.names) ctx.venueName = NAME(ctx.tmLabels);
      if (o.real) ctx.tradeMaybeLive = new Function("TT", "venueReady", "_tradeHost", "lastVenue", cut(src, "function tradeLive(") + "\n" + cut(src, "function tradeMaybeLive(") + "; return tradeMaybeLive;")(TT, () => true, { status: () => ({ alive: true, running: true, report: o.report }) }, "binance");
      new Function("ctx", "with (ctx) { ctx.qv = " + cut(src, "function quitVenue(") + ";\n" + BQ + "); }")(ctx);
      return { fire: async () => { const e = { prevented: false, preventDefault() { this.prevented = true; } }; ctx.handler(e); await sleep(40); return e.prevented; }, log, ctx };
    };
    { const T = new Function(fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), say = async (lang, venue) => { const q = quitRig({ live: true, lang, venue, body: T[lang]["tm.quitBody"] }); await q.fire(); return q.ctx.detail; };
      const zh = [await say("zh", "Binance"), await say("zh", "模擬交易"), await say("zh", "群益")], en = await say("en", "Binance");
      t("結束確認框:中文裡英文交易所名前面空一格、中文名不空,英文照原句", zh[0].includes("部位留在 Binance。") && zh[1].includes("部位留在模擬交易。") && zh[2].includes("部位留在群益。") && en.includes("stay at Binance. "), [zh, en]); }
    { const T = new Function(fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), NAMES = (S) => ({ venueCapital: S["cap.venue"], venuePresident: S["pres.venue"], venueSinopac: S["sp.venue"], venueFubon: S["fb.venue"], paperVenue: S["cx.paperShort"] });
      // on = 對帳器在跑的帳戶;o.off 停著、o.back 當掉了正要自己再起來、o.paused 那個帳戶自己暫停、o.unbound 沒綁著、o.held Blave 在那裡還有部位、o.row 換掉那幾列的欄位
      const ago = (min) => new Date(Date.now() - min * 60000).toISOString().slice(0, -1);   // 快照的時間:UTC、不帶時區
      const rep = (on, o = {}) => { const all = on.concat(o.off || [], o.back || []); return { venues: { binance: {} }, halt: {}, self_ledger: true, close_state: o.cs, daemon: { reconciler: { running: false, wanted: false }, reconcilers: Object.fromEntries(all.map((id) => [id, { running: on.includes(id), wanted: !(o.off || []).includes(id) }])) },
        trade_accounts: all.map((id) => ({ id, bound: !(o.unbound || []).includes(id), halt: (o.paused || []).includes(id) ? { halted: true, at: ago(6) + "Z" } : { halted: false }, order_unconfirmed: [], last_reconcile: { ts: ago(1), orders: [], ledger: (o.held || []).includes(id) ? { BTCUSDT: { side: "long", size: 5, qty: 1 } } : { ETHUSDT: { size: 0 } } }, ...(o.row || {})[id] })) }; };
      const at = async (lang, report) => { const q = quitRig({ live: true, lang, report, names: true, body: T[lang]["tm.quitBody"] }); Object.assign(q.ctx.tmLabels, NAMES(T[lang])); await q.fire(); const m = /(?:部位留在|positions stay at )(.*?)(?:。| ?\. When)/.exec(q.ctx.detail); return m ? m[1] : q.ctx.detail; };
      const same = async (name, report, zh, en) => { const got = [await at("zh", report), await at("en", report)]; t("結束確認框,多帳戶:" + name, got[0] === zh && got[1] === en, got); };
      await same("兩家都在下單 → 都寫", rep(["binance__a2", "okx"]), " OKX、Binance", "OKX and Binance");
      await same("三家以上照帳戶順序(不照字母、不照兩位數的字面),券商寫中文名", rep(["sinopac__a10", "binance__a2", "okx", "president__a3"]), " OKX、Binance、統一期貨、永豐期貨", "OKX, Binance, President Futures, and SinoPac Futures");
      await same("第一家是中文名 → 前面不空格", rep(["capital", "okx__a2", "fubon__a3"]), "群益期貨、OKX、富邦期貨", "Capital Futures, OKX, and Fubon Futures");
      await same("同一家兩個帳戶 → 只寫一次", rep(["okx", "okx__a2", "binance__a3"]), " OKX、Binance", "OKX and Binance");
      await same("暫停、停著而且沒有部位的,沒綁著的:不寫", rep(["binance", "okx__a2", "bybit__a3", "coinw__a4"], { paused: ["binance"], unbound: ["bybit__a3"], off: ["bingx__a5"] }), " OKX、CoinW", "OKX and CoinW");
      { const P = (o) => rep(["binance", "okx__a2", "bybit__a3"], { paused: ["okx__a2"], ...o }), R = (row) => P({ row: { okx__a2: row } }), BOTH = [" Binance、OKX、Bybit", "Binance, OKX, and Bybit"], LESS = [" Binance、Bybit", "Binance and Bybit"], L = (x) => ({ last_reconcile: { ts: ago(1), orders: [], ledger: {}, ...x } }), NOW = Date.now() / 1000;
        await same("暫停著、Blave 還有部位的也寫", P({ held: ["okx__a2"] }), ...BOTH);
        await same("…只剩現貨也算", R(L({ ledger: { "ETHUSDT@spot": { qty: 0.5 } } })), ...BOTH);
        await same("停著、還有部位的也寫", rep(["binance", "bybit__a3"], { off: ["okx__a2"], held: ["okx__a2"] }), ...BOTH);
        for (const [why, row] of [["還沒有快照", { last_reconcile: null }], ["快照沒有帳本", L({ ledger: undefined })], ["有結果不明的單", { order_unconfirmed: [{ key: "BTCUSDT" }] }], ["結果不明的單讀不到", { order_unconfirmed: null }], ["暫停前那一輪有單", L({ ts: ago(7), orders: [{}] })], ["快照沒有時間", L({ ts: null })], ["有單、不知道暫停是什麼時候", { halt: { halted: true }, ...L({ orders: [{}] }) }]])
          await same("暫停著、看不出有沒有部位(" + why + ")→ 寫", R(row), ...BOTH);
        // 休市讀不到帳戶的那幾輪不寫快照:對帳器在跑,收盤前那一份照算。沒在跑的,舊快照不算數
        await same("暫停著、對帳器在跑,9 小時前的快照沒有部位(休市)→ 不寫", R({ ...L({ ts: ago(540) }), halt: { halted: true, at: ago(600) + "Z" } }), ...LESS);
        await same("…對帳器沒在跑 → 寫", rep(["binance", "bybit__a3"], { off: ["okx__a2"], row: { okx__a2: L({ ts: ago(540) }) } }), ...BOTH);
        await same("…對帳器沒在跑,剛寫的快照沒有部位 → 不寫", rep(["binance", "bybit__a3"], { off: ["okx__a2"], row: { okx__a2: L({ ts: ago(9) }) } }), ...LESS);
        await same("…機器說帳本可能漏了一筆成交 → 寫", P({ cs: { okx__a2: "check" } }), ...BOTH);
        await same("暫停後才算出來的單沒有送(關閉部位後訊號還在)→ 不寫", R(L({ orders: [{}] })), ...LESS);
        await same("Blave 從沒在那裡下過單 → 不寫", P({ cs: { okx__a2: "nothing" }, row: { okx__a2: { last_reconcile: null } } }), ...LESS);
        const whole = (account) => ({ ...R({ account }), self_ledger: false });
        await same("不看自己帳本的機器:讀到帳戶有部位 → 寫", whole({ ok: true, read_at: NOW, positions: { BTCUSDT: { size: 3 } } }), ...BOTH);
        await same("…剛讀到、沒有部位 → 不寫", whole({ ok: true, read_at: NOW, positions: {} }), ...LESS);
        await same("…讀不到或讀數舊了 → 寫", whole({ ok: true, read_at: NOW - 600, positions: {} }), ...BOTH);
        await same("…這一輪沒讀到(ok 不是 true)→ 寫", whole({ ok: false, read_at: NOW, positions: {} }), ...BOTH);
        await same("這一輪讀不到 .env(每一列都寫沒綁)→ 不當成解除了", { ...P({ held: ["okx__a2"], unbound: ["binance", "okx__a2", "bybit__a3"] }), venues: {}, venues_unread: true }, ...BOTH);
        // 統一、群益有自己那一句時,別家與雲端那兩句接在後面
        const S = T.zh, box = async (o) => { const q = quitRig({ real: true, lang: "zh", names: true, body: S["tm.quitBody"], ...o }); Object.assign(q.ctx.tmLabels, NAMES(S), { presQuitTitle: S["pres.quit.title"], presQuitBody: S["pres.quit.body"], presQuitUnknown: S["pres.quit.unknown"], caplQuitBody: S["capl.quit.body"], caplQuitUnknown: S["capl.quit.unknown"], quitCloudNote: S["tm.quitCloudNote"] }); await q.fire(); return q.ctx.detail; };
        const pres = { pres: { lots: 2, known: true } }, P2 = S["pres.quit.body"].replace("{lots}", "2"), Q = (v) => S["tm.quitBody"].replace("{venue}", v), N = S["tm.quitCloudNote"], TWO = rep(["president", "okx__a2"], { held: ["president"] });
        const got = [await box({ tw: pres, report: TWO }), await box({ tw: pres, report: TWO, cloudOn: true }), await box({ tw: pres, report: rep(["president"], { held: ["president"] }), cloudOn: true }),
          await box({ tw: pres, report: rep(["president", "okx__a2"], { held: ["president", "okx__a2"], paused: ["president", "okx__a2"] }) }), await box({ tw: pres, report: rep(["president", "okx__a2"], { held: ["president"], paused: ["president", "okx__a2"] }), cloudOn: true }),
          await box({ tw: pres, report: rep(["president", "capital"], { held: ["president"] }) }), await box({ tw: { pres: { lots: 0, known: false } }, report: { ...rep(["president", "okx__a2"], { held: ["president", "okx__a2"] }), halt: { halted: true } } }), await box({ tw: pres, report: { ...TWO, halt: { halted: true } } })];
        const want = [P2 + "\n\n" + Q(" OKX"), P2 + "\n\n" + Q(" OKX") + "\n\n" + N, P2 + "\n\n" + N, P2 + "\n\n" + Q(" OKX"), P2, P2 + "\n\n" + Q("群益期貨"), S["pres.quit.unknown"] + "\n\n" + Q(" OKX"), P2];
        t("結束確認框,統一有部位:別家在下單或還有部位時那一句接在後面,不重複寫統一;雲端在下單的那一句也在", JSON.stringify(got) === JSON.stringify(want), got); }
      await same("只剩一家在下單 → 寫那一家,不是第一家", rep(["binance", "okx__a2"], { paused: ["binance"] }), " OKX", "OKX");
      await same("各帳戶那一塊沒有(單帳戶、舊 daemon)或都對不上 → 照舊那一家", { venues: {} }, " Binance", "Binance");
      await same("當掉了正要自己再起來的也寫", rep(["binance"], { back: ["okx__a2"] }), " Binance、OKX", "Binance and OKX");
      // 問不問用 main.js 原文判:每個帳戶都各自暫停 = 沒有在下單,跟整台暫停一樣不跳框
      const asks = async (report) => { const q = quitRig({ real: true, lang: "zh", report, names: true, body: T.zh["tm.quitBody"] }); await q.fire(); return q.log.includes("dialog") ? (/部位留在 ?(.*?)。/.exec(q.ctx.detail) || [])[1] : null; };
      const got = [await asks(rep(["binance", "okx__a2"], { paused: ["binance", "okx__a2"] })), await asks(rep(["okx__a2"], { paused: ["okx__a2"] })), await asks({ ...rep(["binance", "okx__a2"]), halt: { halted: true } }),
        await asks(rep(["binance", "okx__a2"], { paused: ["binance"] })), await asks(rep(["binance", "okx__a2"], { paused: ["binance", "okx__a2"], back: ["bybit__a3"] })), await asks(rep([], { off: ["binance"], back: ["okx__a2"] })), await asks(rep([], { off: ["binance", "okx__a2"] }))];
      t("結束確認框,多帳戶:每個帳戶都各自暫停、整台暫停、都停著 → 不問;還有一個沒暫停、或正要自己再起來 → 照問、寫那一家", JSON.stringify(got) === JSON.stringify([null, null, null, "OKX", "Bybit", "OKX", null]), got);
      // 更新重開的框:同一句、同一份名單
      const upd = async (o) => { const r = rig({ trading: true, go: false, ...o }); await r.run(); const b = r.boxes.find((x) => x.kind === "trading"); return b ? b.data.venue : null; };
      const u = [await upd({ report: rep(["okx", "binance__a2"]) }), await upd({ report: rep(["binance", "okx__a2"], { paused: ["binance"] }) }), await upd({ report: rep(["binance", "okx__a2"], { paused: ["binance"], held: ["binance"] }) }), await upd({})];
      t("更新重開的框:在下單的幾家都寫、暫停的有部位才寫、單帳戶照舊", JSON.stringify(u) === JSON.stringify(["OKX、Binance", "OKX", "Binance、OKX", "Binance"]), u);
      { const r = rig({ trading: true, go: false, report: rep(["okx", "binance__a2"]) }); let n = 0; const live = r.ctx.tradeMaybeLive; r.ctx.tradeMaybeLive = () => (++n > 2 ? null : live()); await r.run(); const d = (r.boxes.find((x) => x.kind === "trading") || {}).data;
        t("…問之前剛好停了:交易所名留空,不列出別家", !!d && d.venue === "" && !("paper" in d), r.boxes); }
      await same("這一輪沒有帳戶清單 → 看對帳器那一塊,停著的看不出有沒有部位、也寫", { error: "x", daemon: { reconcilers: { okx: { running: true }, binance__a2: { running: true }, "Bad id": { running: true }, bybit__a3: null, coinw__a4: { running: false, wanted: false } } } }, " OKX、Binance、CoinW", "OKX, Binance, and CoinW"); }
    { const q = quitRig({ installing: true }); const prevented = await q.fire();
      t("結束 app、pip 在跑:先攔下、收掉 pip、再 app.quit()", prevented && q.log.join() === "engineAbort,app.quit" && q.ctx.quitting === true, q.log); }
    { const q = quitRig({ installing: true, daemon: true }); await q.fire();
      t("…常駐程式也在跑:兩個都收完才 app.quit()", q.log.includes("engineAbort") && q.log.includes("daemon:stopped") && q.log[q.log.length - 1] === "app.quit", q.log); }
    { const q = quitRig({ compiling: true }); const prevented = await q.fire();
      t("…只有背景編 .pyc 在跑(0.1.28):同樣先攔下、收掉(engineAbort 連它一起收)、再 app.quit(),不留孤兒 python", prevented && q.log.join() === "engineAbort,app.quit", q.log); }
    { const q = quitRig({ codex: true }); const prevented = await q.fire();
      t("…只有 Codex 引擎套件在下載(0.1.39):同樣先攔下、收掉下載(殺 tar／關 socket)、再 app.quit()", prevented && q.log.includes("codexAbort") && q.log[q.log.length - 1] === "app.quit", q.log); }
    { const q = quitRig({}); const prevented = await q.fire();
      t("…都沒在跑:不攔、不收", !prevented && q.log.length === 0, q.log); }
    { const a = quitRig({ live: true, moveAsking: true }), b = quitRig({ turn: true, moveAsking: true }), c = quitRig({ live: true });
      const pa = await a.fire(), pb = await b.fire(), pc = await c.fire();
      t("P2-2 搬移框開著時按 Cmd+Q:下單中 / 回合在跑兩道都先擋、不疊結束確認框;沒開搬移框照常問", pa && pb && !a.log.includes("dialog") && !b.log.includes("dialog") && pc && c.log.includes("dialog"), [a.log, b.log, c.log]); } }
  // ── 接線:三個入口都走 restartToUpdate ──
  t("IPC update-install 改叫 restartToUpdate;confirmed 只在過了 fromOurPage 之後才交進去、只認 === true", /ipcMain\.handle\("update-install", \(e, opts\) => \(!fromOurPage\(e\) \? \{ ok: false, error: "NOT_ALLOWED" \} : restartToUpdate\(\{ confirmed: !!\(opts && opts\.confirmed === true\) \}\)\)\);/.test(src));
  t("選單列那一行 click = restartToUpdate()", /click: \(\) => \{ restartToUpdate\(\)\.catch\(/.test(cut(src, "function trayMenu(")));
  t("埋點只用 feature_used 的兩個 name(不開新事件型別):update_restart 在 restartToUpdate、app_move 在 askMoveToApps", (RESTART.match(/tm\(\)\.track\(/g) || []).length === 1 && /tm\(\)\.track\("feature_used", \{ name: "update_restart" \}\)/.test(RESTART)
    && (MOVE.match(/tm\(\)\.track\(/g) || []).length === 1 && /tm\(\)\.track\("feature_used", \{ name: "app_move" \}\)/.test(MOVE) && !/update_restart|app_move/.test(Object.keys(require("../shell/telemetry.js").EVENTS).join()));

  // ── §5 明確不做(列舉式原文掃描)──
  const shellJs = fs.readdirSync(SHELL).filter((f) => /\.js$/.test(f)).map((f) => [f, fs.readFileSync(path.join(SHELL, f), "utf8")])
    .concat(fs.readdirSync(path.join(SHELL, "renderer")).filter((f) => /\.js$/.test(f)).map((f) => ["renderer/" + f, fs.readFileSync(path.join(SHELL, "renderer", f), "utf8")]));
  const qai = shellJs.flatMap(([f, s]) => [...s.matchAll(/quitAndInstall\(/g)].map((m) => [f, m.index]));
  const upInstall = cut(upSrc, "function install(");
  t("§5 quitAndInstall 整個外殼只出現一次,在 updater.js 的 install() 裡", qai.length === 1 && qai[0][0] === "updater.js" && upInstall.includes("quitAndInstall("), qai);
  const rs = src.indexOf(RESTART), re = rs + RESTART.length;
  // 0.1.36 起第二條:每天 06:00 的 scheduledInstall(spec desktop-update-pill §5)。只有它與 restartToUpdate 叫得到 install()
  const SCHED = cut(src, "async function scheduledInstall("), ss = src.indexOf(SCHED), se = ss + SCHED.length;
  const installs = [...src.matchAll(/\.install\(/g)].map((m) => m.index);
  t("§5 main.js 裡的 .install( 剛好三處,都在 restartToUpdate 或 scheduledInstall 裡面", installs.length === 3 && installs.every((i) => (i > rs && i < re) || (i > ss && i < se)), installs.length);
  t("§5 每個 .install( 前一句都是 installCalled = true(平倉那道閘靠它知道已經交出去了)", installs.every((i) => /installCalled = true;\s*(?:const )?res = updater\(\)$/.test(src.slice(0, i))));
  const named = src.replace(/\/\*[\s\S]*?\*\//g, "").split("\n").map((l) => l.replace(/\/\/.*$/, "")).filter((l) => /\bscheduledInstall\b/.test(l));
  t("§5 scheduledInstall 這個字在註解以外剛好三行(定義、每分鐘計時器、updBootStart):當成函式傳出去也算", named.length === 3, named);
  const schedCallers = src.split("\n").filter((l) => /scheduledInstall\(/.test(l) && !/async function scheduledInstall\(/.test(l) && !/^\s*(\/\/|\/\*|\*)/.test(l));
  t("§5 scheduledInstall 只有兩個呼叫點:啟動時掛的每分鐘計時器、剛開 app 那一次(updBootStart);IPC 叫不到它(handle / ipcMain 那幾行沒有它)", schedCallers.length === 2 && /setInterval\(\(\) => \{ scheduledInstall\(\)\.catch\(/.test(schedCallers[0])
    && /judge: \(r\) => scheduledInstall\(Date\.now\(\), r\)/.test(schedCallers[1]) && cut(src, "function updBootStart(").includes(schedCallers[1])
    && !src.split("\n").some((l) => /ipcMain\.|\bhandle\("/.test(l) && /scheduledInstall/.test(l)), schedCallers);
  t("§5 scheduledInstall 不跳任何框、不送 update_restart、不叫 restartToUpdate;判斷交給 schedupdate.js", !/showMessageBox|updAsk|update_restart|restartToUpdate|new Notification/.test(SCHED) && /require\("\.\/schedupdate"\)/.test(SCHED));
  const callers = src.split("\n").filter((l) => /restartToUpdate\(/.test(l) && !/async function restartToUpdate\(/.test(l) && !/^\s*(\/\/|\/\*|\*)/.test(l));
  t("§5 restartToUpdate 只有兩個呼叫點(IPC、選單列那一行),都不在計時器裡", callers.length === 2 && callers.every((l) => !/setTimeout|setInterval|setImmediate/.test(l)), callers);
  t("§5 restartToUpdate / askMoveToApps 裡沒有計時器;updater.js 沒有系統通知;除了排程那一支,沒有計時器叫 install / restartToUpdate", ![RESTART, MOVE_ALL].some((s) => /setTimeout|setInterval|new Notification/.test(s)) && !/new Notification/.test(upSrc)
    && !/setTimeout\([^\n]*(install|restartToUpdate)/i.test(src) && src.split("\n").filter((l) => /setInterval\([^\n]*(install|restartToUpdate)/i.test(l)).length === 1);
  t("§5 5 秒那一輪只叫 poll()(推畫面),不叫 install / restartToUpdate", /startStep\("update poll", \(\) => updater\(\)\.poll\(\)\)/.test(cut(src, "function trayStart(")) && !/install|restartToUpdate/.test(cut(src, "function trayStart(")));

  // ── 字 ──
  const po = { zh: fs.readFileSync(path.join(SHELL, "i18n", "zh.po"), "utf8"), en: fs.readFileSync(path.join(SHELL, "i18n", "en.po"), "utf8") };
  const W = { zh: { "tm.updateBody": "重新啟動後，這台電腦不會再下單，也不會平倉。部位留在{venue}，重開後要按「啟動下單」。", "tm.move.title": "把 Blave 移到「應用程式」資料夾？",
      "tm.move.body": "在這裡 Blave 無法自動更新。移過去後會自動重新開啟。", "tm.move.go": "移到應用程式", "tm.move.no": "不要移" },
    en: { "tm.updateBody": "After the restart, this computer places no more orders and closes no positions. Positions stay at {venue}, and it won't trade again until you press Start Trading.",
      "tm.move.title": "Move Blave to the Applications folder?", "tm.move.body": "Blave can’t update itself from here. It reopens after the move.", "tm.move.go": "Move to Applications", "tm.move.no": "Don’t Move" } };
  t("五個 key 兩語逐字在 .po(spec §1 / §4;tm.updateBody 0.1.36 改成兩句、去分號)", ["zh", "en"].every((l) => !/[；;]/.test(W[l]["tm.updateBody"])) && ["zh", "en"].every((l) => Object.keys(W[l]).every((k) => po[l].includes('msgid "' + k + '"\nmsgstr "' + W[l][k] + '"\n'))));
  const trSrc = fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8");
  t("trPushLabels 交 move 四個、不再交 updateBody(§4.2 改由畫面自己翻);tmLabels 沒有 updateBody 退路、move 四個預設空的(沒交字就不問)", /moveTitle: t\("tm\.move\.title"\), moveBody: t\("tm\.move\.body"\), moveGo: t\("tm\.move\.go"\), moveNo: t\("tm\.move\.no"\)/.test(trSrc)
    && !/updateBody/.test(trSrc) && !/updateBody/.test(src) && /moveTitle: "", moveBody: "", moveGo: "", moveNo: "",/.test(src));
  t("提示框的字:兩語逐字在 .po、trPushLabels 交這三個、tmLabels 預設空的",
    po.zh.includes('msgid "tm.move.authExists"\nmsgstr "應用程式資料夾已經有 Blave，請改開那一份。"\n') && po.zh.includes('msgid "tm.move.authApps"\nmsgstr "請把 Blave 拖進應用程式資料夾，才收得到更新。"\n')
    && po.en.includes('msgid "tm.move.authExists"\nmsgstr "Blave is already in your Applications folder. Please open that copy instead."\n') && po.en.includes('msgid "tm.move.authApps"\nmsgstr "Drag Blave into your Applications folder to receive updates."\n')
    && /moveAuthExists: t\("tm\.move\.authExists"\), moveAuthApps: t\("tm\.move\.authApps"\), gotIt: t\("src\.gotIt"\)/.test(fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8"))
    && /moveAuthExists: "", moveAuthApps: "", gotIt: "",/.test(src));
  { const has = (l, k, v) => po[l].includes('msgid "' + k + '"\nmsgstr "' + v + '"\n'), tr = fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8");
    t("裝不上的位置:十一句兩語逐字在 .po", has("zh", "up.moveNeeded", "新版 {nv} 在這個位置裝不上") && has("en", "up.moveNeeded", "Version {nv} can’t be installed from this location")
      && has("zh", "tm.move.pauseFirst", "新版在這個位置裝不上") && has("en", "tm.move.pauseFirst", "The new version can’t be installed from this location")
      && has("zh", "tm.move.pauseFirstBody", "先暫停這台電腦的下單，再到「設定 → 一般」按「移到應用程式」。") && has("en", "tm.move.pauseFirstBody", "First pause trading on this computer, then choose Move to Applications in Settings → General.")
      && has("zh", "tm.move.waitEngine", "這台電腦還在準備。準備好再移到「應用程式」資料夾。") && has("en", "tm.move.waitEngine", "This computer is still being set up. Move Blave once setup finishes.")
      && has("zh", "tm.move.closingBody", "這台電腦正在平倉，平完再到「設定 → 一般」按「移到應用程式」。") && has("en", "tm.move.closingBody", "This computer is closing positions. When it finishes, choose Move to Applications in Settings → General.")
      && has("zh", "tm.move.jobBody", "這台電腦正在跑回測或成交測試。跑完再到「設定 → 一般」按「移到應用程式」。") && has("en", "tm.move.jobBody", "A backtest or fill test is running on this computer. When it finishes, choose Move to Applications in Settings → General.")
      && has("zh", "tm.move.fail", "沒有移成功。請自己把 Blave 拖進「應用程式」資料夾。") && has("en", "tm.move.fail", "Blave couldn’t be moved. Drag it into your Applications folder yourself.")
      && has("zh", "tm.move.closingUnsureBody", "這台電腦可能還在平倉，先到「自動下單」確認部位。過幾分鐘再試，一直這樣就重開 Blave。") && has("en", "tm.move.closingUnsureBody", "This computer may still be closing positions, so check Auto Trading first. Try again in a few minutes, and reopen Blave if this keeps showing.")
      && has("zh", "tm.move.turn", "有對話正在回覆，這次先不移。下次打開 Blave 會再問。") && has("en", "tm.move.turn", "A conversation is still replying, so Blave wasn’t moved. It will ask again next time you open it.")
      && has("zh", "up.pillMoveV", "移到「應用程式」才能更新：{v}") && has("en", "up.pillMoveV", "Move to Applications to update: {v}") && has("zh", "up.pillMove", "移到「應用程式」才能更新") && has("en", "up.pillMove", "Move to Applications to update"));
    const PUSH = cut(tr, "function trPushLabels("), want = [...new Set([...(MOVE_ALL.match(/\bL\.(move\w+|gotIt)\b/g) || [])].map((x) => x.slice(2)))];
    const TML = src.slice(src.indexOf("let tmLabels = {"), src.indexOf("};", src.indexOf("let tmLabels = {")) + 1);
    const key = (n) => { const m = new RegExp("\\b" + n + ': t\\("([^"]+)"\\)').exec(PUSH); return m && m[1]; };
    t("搬移用到的每個 tmLabels 欄位:預設物件有、trPushLabels 有交、兩語 ≤ 400 字(" + want.join(" / ") + ")", want.length >= 11 && want.every((n) => new RegExp("\\b" + n + ': ""').test(TML) && key(n) && ["zh", "en"].every((l) => { const m = new RegExp('msgid "' + key(n).replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]+)"').exec(po[l]); return m && m[1].length > 0 && m[1].length <= 400; })), want.filter((n) => !key(n))); }
  t("接線:關於列與更新圓鈕的 update-move 走 handle()(只收自家頁面)、叫 askMoveToApps(\"manual\");引擎那一輪、回合收尾、取消排隊、主視窗到前面、結束框取消、重開取消、更新框取消都叫 moveKick",
    /\n  handle\("update-move", \(\) => askMoveToApps\("manual"\), false\);/.test(src)
    && /_engineRun = ensureEngine\(\)\.finally\(\(\) => \{ _engineRun = null; moveKick\(\); \}\);/.test(src) && /  turnPump\(\);\n  moveKick\(\);/.test(cut(src, "function turnFinish(")) && /canceled: true \}\);\n  moveKick\(\);/.test(cut(src, "function turnDequeue("))
    && /win\.on\("focus", \(\) => setImmediate\(moveKick\)\);/.test(src) && /startStep\("move owed", moveKick\);/.test(cut(src, "function trayStart(")) && /moveKick\(\); \}$/.test(cut(src, "function quitCanceled(")) && /if \(!v\) \{ turnPump\(\); moveKick\(\); \}/.test(cut(src, "function setRestarting(")) && /if \(ok !== true\) moveKick\(\);/.test(cut(src, "function updAsk("))
    && /if \(!go\) moveKick\(\);/.test(cut(src, "async function draftGate("))
    && /updateMove: \(\) => ipcRenderer\.invoke\("update-move"\)/.test(fs.readFileSync(path.join(SHELL, "preload.js"), "utf8")));
  t("up.row.readyQuit 刪乾淨(.po、strings.js、程式都沒有)", !/readyQuit/.test(po.zh + po.en + S + shellJs.map((x) => x[1]).join("")));

  // ── 手機對話開著按更新(0.1.45;11-03 Wei 真機:視窗收掉、app 沒結束、沒裝)──
  // Mac 的 quitAndInstall 要所有視窗關掉才交給 Squirrel;假 install 當場觸發真的 close handler,看有沒有被藏窗攔下
  { const CLOSE = cut(src, 'app.on("browser-window-created", (_e, win) => {') + ");", SCHED = cut(src, "async function scheduledInstall(");
    const line = (re) => { const m = re.exec(src); if (!m) throw new Error("找不到 " + re); return m[0]; };
    const PHONE_ON = line(/^const phoneOn = [^\n]*$/m);
    const LIVE = cut(src, "function tradeLive(") + "\n" + cut(src, "function tradeMaybeLive(");
    const BG = cut(src, "function bgEligible("), BACK = cut(src, "function installBack("), FAILED = cut(src, "function installFailed("), WATCH = cut(src, "function installWatch("), QC = cut(src, "function quitCanceled(");
    const AT = (h, m) => new Date(2026, 10, 4, h, m).getTime();
    const rigC = (o) => {
      const on = {}, log = [], prefs = { ...(o.prefs || {}) }, tracked = [], windows = [];
      const mkWin = (visible) => { const win = { h: {}, visible, isDestroyed: () => false, isVisible: () => win.visible, hide() { win.visible = false; ctx.hid = true; }, webContents: { getURL: () => "file:///ours" }, on(ev, f) { win.h[ev] = f; } }; on["browser-window-created"](null, win); windows.push(win); return win; };
      const fireClose = (win) => { const e = { defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } }; win.h.close(e); return e.defaultPrevented; };
      const halted = o.trade === "halt", live = o.trade === "live";
      const status = () => (halted || live ? { alive: true, running: true, report: { venues: { paper: { credentials: 1, pair: 1, order: 1, account: 1 } }, halt: { halted }, reconciler: { alive: true }, daemon: { reconciler: { running: true } } } } : { alive: false, running: false, report: null });
      const ctx = { app: { on: (ev, f) => { on[ev] = f; }, quit: () => log.push("app.quit"), relaunch: () => log.push("app.relaunch"), getVersion: () => "0.1.45" },
        restarting: null, quitConfirmed: false, quitting: false, quitAsking: false, moveAsking: false, moveKick: () => {}, appLoc: () => "na", draftOk: false, draftNote: false, hiddenSaid: false, bgHidden: !!o.bgHidden, bgAuto: false,
        _relay: { isOn: () => o.phone !== false, isVisible: () => o.phone !== false }, _tradeHost: { status }, lastVenue: "paper", venueReady: (v) => !!(v && v.credentials && v.pair && v.order && v.account),
        anyTurn: () => !!o.turn, anyTurnOrQueued: () => !!(o.turn || o.queued), twLots: () => ({ held: !!o.twHeld, updHeld: !!o.twHeld }), isOurPageUrl: () => true, draftGate: async () => { log.push("draftGate"); return false; }, draftDirty: async () => false, tmLabels: {},
        tradeBusyCode: () => "TRADE_BUSY", tradePending: () => !!o.pending, bootLog: () => ({ add() {}, ungo() {}, release() { log.push("bootLog.release"); } }), _notice: null, heldClose: false, installCalled: false,
        Notification: { isSupported: () => false }, notifWatch: (n) => n, phoneHiddenSaid: () => true, phoneHiddenSaidSet() {}, setRestarting: (v) => { ctx.restarting = v; log.push("restarting:" + v); },
        engineAbort: async () => { if (o.onAbort) o.onAbort(ctx, windows); }, planRestart, updAsk: async () => true, tm: () => ({ track: (ev, p) => tracked.push(ev + ":" + (p.name || p.stage)) }),
        updAutoGet: () => o.on !== false, updSchedRec: () => ({ target: prefs.updSchedTarget || null, failed: prefs.updSchedFailed || null, manual: prefs.updManualTarget || null }), updSchedReports: () => ({ running: false, next_due_at: null }), updSchedJobs: () => ({}), engineSetup: () => ({ busy: () => false }), _engineRun: null,
        pageAsk: async (x) => (/upIdleUi/.test(x) ? o.uiIdle !== false : !!o.dirty), uiPrefsPatch: (p) => { Object.assign(prefs, p); log.push("prefs:" + Object.keys(p).join("+")); }, _schedRunning: false, _schedStuck: false, venueName: () => "", cloudSt: () => null, TT: { recAny: TT.recAny, addedBound: TT.addedBound, paused: TT.paused, recsOff: TT.recsOff }, stopPaperOnly: () => false, showMain: () => log.push("showMain"), draftMainWin: () => (o.noMain ? null : windows[0] || null),
        startStep: (_w, fn) => fn(), tradeStopQuit: () => null,   // 0.2.3 trade_stopped(tests/check_shell_telemetry.js 另外測)
        INSTALL_WATCH_MS: 5, console: { error() {}, log() {} }, setTimeout, process: { platform: o.platform || "darwin" }, BrowserWindow: { getAllWindows: () => windows.filter((w) => !w.closed) }, noteManualTarget: () => log.push("noteManual"), installWatch: () => log.push("installWatch"),
        require: (m) => (m === "electron" ? { powerMonitor: { getSystemIdleTime: () => (o.idle === undefined ? 9999 : o.idle) } } : require(path.join(SHELL, m))), Date: class extends Date { static now() { return o.now || AT(6, 5); } },
        bgWinOn: () => !!o.winOn, updater: () => ({ state: () => ({ phase: o.phase || "ready", version: "0.1.99" }), install: (a) => { log.push("install"); ctx.installArg = a; if (o.installThrows) throw new Error("install"); if (o.installRes) return o.installRes; const win = mkWin(true); ctx.fired = true; ctx.prevented = fireClose(win); return { ok: true }; } }) };
      new Function("ctx", "with (ctx) {" + LIVE + "\n" + PHONE_ON + "\n" + CLOSE + "\n" + BG + "\n" + RESTART + "\n" + SCHED + "\n" + BACK + "\n" + FAILED + "\n" + QC + "\nctx.r = restartToUpdate; ctx.s = scheduledInstall; ctx.tml = tradeMaybeLive; ctx.back = installBack; ctx.failed = installFailed; ctx.qc = quitCanceled; ctx.bge = bgEligible; ctx.watch = () => {" + WATCH.replace(/^function installWatch\(\) \{/, "").replace(/\}$/, "") + "}; }")(ctx);
      return { ctx, log, prefs, tracked, mkWin, fireClose, windows };
    };
    for (const entry of ["pill", "tray", "sched"]) for (const phone of [true, false]) {
      const r = rigC({ phone, trade: "halt" });
      await (entry === "sched" ? r.ctx.s(AT(6, 5)) : r.ctx.r(entry === "pill" ? { confirmed: true } : undefined));
      t(`手機${phone ? "開" : "關"} × ${entry}:install 當下關窗不被攔、不藏窗(修法拿掉這一格會紅)`, r.ctx.fired === true && r.ctx.prevented === false && !r.ctx.hid && r.ctx.restarting === "installing", r.log);
    }
    { const r = rigC({}), win = r.mkWin(true);
      t("平常手機開著紅燈仍是收進背景,bgHidden 立起來;視窗再出現(show 事件)就收回", r.fireClose(win) === true && r.ctx.hid === true && r.ctx.bgHidden === true && (win.h.show(), r.ctx.bgHidden === false)); }
    { const r = rigC({ queued: true }), res = await r.ctx.r({ confirmed: true });
      t("排隊中的回合:按重新啟動不裝(不然視窗關了才跳回合框)", res.error === "TURN_BUSY" && !r.log.includes("install") && r.ctx.restarting === null, r.log); }
    { const r = rigC({ installRes: { ok: false, error: "NOT_READY" } }), res = await r.ctx.r({ confirmed: true });
      t("install 當場失敗:restarting 與 draftOk 都收回", res.ok === false && r.ctx.restarting === null && r.ctx.draftOk === false && !r.log.includes("noteManual"), r.log); }
    for (const [who, run] of [["人按的", (r) => r.ctx.r({ confirmed: true })], ["排程", (r) => r.ctx.s(AT(6, 5))]]) {
      { const r = rigC({ onAbort: () => { throw new Error("abort"); } }); let threw = false; await run(r).catch(() => { threw = true; });
        t(who + ":還沒叫安裝就丟例外 → restarting、draftOk 收回再往外丟(不收的話交易指令會一直被擋)", threw && r.ctx.restarting === null && r.ctx.draftOk === false && !r.log.includes("install") && !r.log.includes("installWatch"), r.log); }
      { const r = rigC({ installThrows: true }); let threw = false; await run(r).catch(() => { threw = true; });
        t("…叫了安裝才丟:旗標不動,交給看門狗", threw && r.ctx.restarting === "installing" && r.log[r.log.length - 1] === "installWatch", r.log); } }
    { const r = rigC({}); r.ctx.anyTurnOrQueued = () => { throw new Error("read"); }; r.ctx.restarting = "stopping"; await r.ctx.s(AT(6, 5)).catch(() => {});
      t("排程在自己設旗標之前丟例外:不動別人設的 restarting", r.ctx.restarting === "stopping", r.log); }
    { const r = rigC({ installRes: { ok: false, error: "NOT_READY" } }), res = await r.ctx.s(AT(6, 5));
      t("排程 install 當場失敗:restarting 收回、不寫目標版號、窗內不會每分鐘卡住", res.go === false && r.ctx.restarting === null && r.prefs.updSchedTarget === null, r.log); }

    // Squirrel 之後才失敗:不能留在視窗收掉卻沒更新的狀態
    { const r = rigC({ prefs: { updManualTarget: "0.1.99" } }); r.ctx.restarting = "installing"; r.ctx.failed();
      t("人按的:回錯時視窗已全關 → 結束,不重開(ShipIt 可能還排著那份安裝)", r.log.join() === "app.quit" && r.prefs.updManualTarget === "0.1.99", r.log); }
    { const r = rigC({ prefs: { updSchedTarget: "0.1.99", updHiddenBoot: { v: "0.1.99", at: 1 } } }); r.ctx.restarting = "installing"; r.ctx.bgAuto = true; r.ctx.failed();
      t("閒著自動裝:回錯時視窗已全關 → 用舊版重開回背景(標記改舊版版號)、目標版號留給下次啟動記失敗", r.log.join() === "prefs:updHiddenBoot,app.relaunch,app.quit" && r.prefs.updHiddenBoot.v === "0.1.45" && r.prefs.updSchedTarget === "0.1.99", r.log); }
    { const r = rigC({}); r.ctx.restarting = "installing"; r.ctx.bgAuto = true; r.ctx.quitting = true; r.ctx.failed();
      t("回錯時 before-quit 正在等收工:照叫 relaunch,但不再叫 app.quit(會切斷對帳器撤單與手機回 not_run)", r.log.includes("app.relaunch") && !r.log.includes("app.quit"), r.log); }
    { const r = rigC({ prefs: { updManualTarget: "0.1.99" } }), w = r.mkWin(true); r.ctx.restarting = "installing"; r.ctx.draftOk = true; r.ctx.failed();
      t("視窗還在(Windows NSIS 在 app.quit 前就失敗):不結束、回原畫面、送 update_failed、清標記", !r.log.includes("app.quit") && r.ctx.restarting === null && r.ctx.draftOk === false && r.prefs.updManualTarget === null && r.tracked.join() === "update_failed:install" && w.visible, r.log); }
    { const r = rigC({ prefs: { updSchedTarget: "0.1.99" } }); r.mkWin(false); r.ctx.restarting = "installing"; r.ctx.bgAuto = true; r.ctx.draftOk = true; r.ctx.back();
      t("收回時是閒著那條:不叫視窗、同一版記成失敗不再試", !r.log.includes("showMain") && r.prefs.updSchedFailed === "0.1.99" && r.prefs.updSchedTarget === null && r.ctx.bgAuto === false, r.log); }
    { const r = rigC({ prefs: { updManualTarget: "0.1.99" } }); r.mkWin(false); r.ctx.restarting = "installing"; r.ctx.back();
      t("收回時是人按的:視窗叫回來、不記成排程失敗", r.log.includes("showMain") && !r.prefs.updSchedFailed, r.log); }
    { const r = rigC({}); r.mkWin(false); r.ctx.restarting = "installing"; r.ctx.watch(); await new Promise((ok) => setTimeout(ok, 25));
      t("看門狗:install 回 ok 之後 app 還活著 → 收回(Windows 的 BaseUpdater 找不到安裝檔時不發事件)", r.ctx.restarting === null && r.tracked.join() === "update_failed:install", r.log); }
    { const r = rigC({}); r.mkWin(true); r.ctx.restarting = "installing"; r.ctx.quitConfirmed = true; r.ctx.watch(); await new Promise((ok) => setTimeout(ok, 25));
      t("看門狗:下單中確認過的那條已經停單 → 走結束 app,不停在「重新啟動中」", r.log.join() === "app.quit", r.log); }
    { const r = rigC({}); r.mkWin(false); r.ctx.restarting = "installing"; r.ctx.quitAsking = true; r.ctx.installWatch = r.ctx.watch; r.ctx.watch(); await new Promise((ok) => setTimeout(ok, 25)); const held = r.ctx.restarting === "installing";
      r.ctx.quitAsking = false; await new Promise((ok) => setTimeout(ok, 25));
      t("看門狗:結束框開著時等它,框收了才判", held && r.ctx.restarting === null, r.log); }
    { const r = rigC({}); r.mkWin(false); r.ctx.restarting = "installing"; r.ctx.quitting = true; r.ctx.watch(); await new Promise((ok) => setTimeout(ok, 25));
      t("看門狗:已經在結束就不動", r.ctx.restarting === "installing" && r.tracked.length === 0, r.log); }
    { const r = rigC({}); r.ctx.restarting = "installing"; r.ctx.draftOk = true; r.ctx.qc();
      t("結束框(統一／群益部位)按取消:restarting 收回,不卡在重新啟動中", r.ctx.restarting === null && r.ctx.draftOk === false, r.log); }

    // 閒著自動裝
    const bgRig = (o = {}) => { const r = rigC({ bgHidden: true, now: AT(14, 0), trade: "none", ...o }); r.mkWin(false); return r; };
    { const r = bgRig(), res = await r.ctx.s(AT(14, 0));
      t("閒著:窗外也裝;先寫隱藏標記與 upd_idle_run 才 install,寫目標版號、不送 upd_sched_run", res.go === true && r.log.indexOf("prefs:updHiddenBoot") < r.log.indexOf("install") && r.tracked.join() === "feature_used:upd_idle_run" && r.prefs.updHiddenBoot.v === "0.1.99" && r.prefs.updSchedTarget === "0.1.99" && r.ctx.bgAuto === true && r.ctx.prevented === false, r.log); }
    { const r = bgRig({ trade: "halt" }), res = await r.ctx.s(AT(14, 0));
      t("暫停中(HALT):tradeMaybeLive 回 null,算閒著", r.ctx.tml() === null && res.go === true, [res, r.log]); }
    { const r = bgRig({ trade: "live" }), res = await r.ctx.s(AT(14, 0));
      t("下單中:不動", !!r.ctx.tml() && res.go === false && res.why === "trading" && !r.log.includes("install") && r.ctx.restarting === null, [res, r.log]); }
    for (const [name, o, why] of [["手機對話關著", { phone: false }, "window"], ["視窗沒收進背景", { bgHidden: false }, "window"], ["開關關掉(用戶說不要自動重開)", { on: false }, "off"], ["Windows 預設關", { platform: "win32" }, "window"], ["回合在跑", { turn: true }, "turn"], ["回合排隊", { queued: true }, "turn"],
      ["統一／群益有部位", { twHeld: true }, "tw_held"], ["有草稿", { dirty: true }, "draft"], ["畫面有框或輸入框不空", { uiIdle: false }, "ui"], ["同一版失敗過", { prefs: { updSchedFailed: "0.1.99" } }, "failed"], ["還沒暫存好", { phase: "staging" }, "phase"]]) {
      const r = bgRig(o), res = await r.ctx.s(AT(14, 0));
      t("閒著不裝:" + name + " → " + why, res.go === false && res.why === why && !r.log.includes("install") && !("updHiddenBoot" in r.prefs) && r.ctx.restarting === null, [res, r.log]);
    }
    { const r = bgRig({ idle: 0 }), res = await r.ctx.s(AT(14, 0));
      t("閒著:用戶正在用電腦(鍵鼠剛動過)也裝,只看視窗藏著", res.go === true && r.log.includes("install"), [res, r.log]); }
    { const r = rigC({ idle: 30, trade: "none", now: AT(6, 5) }), res = await r.ctx.s(AT(6, 5));
      t("06:00 視窗看得到:仍要鍵鼠閒置", res.go === false && res.why === "active", res); }
    { const r = bgRig({ platform: "win32", winOn: true }), res = await r.ctx.s(AT(14, 0));
      t("Windows 打開旗標:閒著走靜默安裝、寫隱藏標記", res.go === true && r.ctx.installArg && r.ctx.installArg.silent === true && !!r.prefs.updHiddenBoot, [res, r.log]); }
    { const r = bgRig(), res = await r.ctx.s(AT(14, 0));
      t("Mac 閒著:install 不帶 silent", res.go === true && r.ctx.installArg === undefined, res); }
    { const r = rigC({ platform: "win32", winOn: true, trade: "none", now: AT(6, 5) }), res = await r.ctx.s(AT(6, 5));
      t("Windows 06:00 視窗看得到:不靜默", res.go === true && r.ctx.installArg === undefined, res); }
    { const r = rigC({ platform: "win32", winOn: true, phone: true }), res = await r.ctx.r({ confirmed: true });
      t("Windows 人按的:不靜默", res.ok === true && r.ctx.installArg === undefined, [res, r.log]); }
    { const { createUpdater } = require("../shell/updater.js"), calls = [], au = { quitAndInstall: (...a) => calls.push(a), on() {}, setFeedURL() {} };
      let fire = null; const on0 = au.on; au.on = (ev, f) => { if (ev === "update-downloaded") fire = f; return on0.call(au, ev, f); };
      const u = createUpdater({ autoUpdater: au, nativeUpdater: null, feedUrl: "http://x", currentVersion: "1.0.0", isTrading: () => false, onState() {}, setTimer: () => {} });
      u.start(); fire({ version: "1.0.1" }); u.install(); await tick(); u.install({ silent: true }); await tick();
      t("updater.install:預設 quitAndInstall(false, true);silent 才 (true, true)", JSON.stringify(calls) === "[[false,true],[true,true]]", calls); }
    { const r = bgRig(); r.windows[0].visible = true; const res = await r.ctx.s(AT(14, 0));
      t("還有視窗看得到(標記漏收的保險):不裝", res.go === false && res.why === "window", res); }
    { const r = bgRig({ onAbort: (c, w) => { w[0].visible = true; } }), res = await r.ctx.s(AT(14, 0));
      t("收引擎那段用戶把視窗叫回來:放掉這一輪、restarting 收回、不送埋點", res.go === false && res.why === "shown" && !r.log.includes("install") && r.ctx.restarting === null && r.ctx.draftOk === false && r.tracked.length === 0, [res, r.log]); }
    { const r = rigC({ bgHidden: true, trade: "none" }); r.mkWin(false); const res = await r.ctx.s(AT(6, 5));
      t("06:00 窗內也符合閒著:走同一次、只裝一次,照閒著那條藏窗", res.go === true && r.log.filter((x) => x === "install").length === 1 && r.tracked.join() === "feature_used:upd_idle_run" && !!r.prefs.updHiddenBoot, r.log); }
    { const r = rigC({ trade: "none" }), res = await r.ctx.s(AT(6, 5));
      t("06:00 視窗看得到:照舊重開(不寫隱藏標記、送 upd_sched_run)", res.go === true && !("updHiddenBoot" in r.prefs) && r.tracked.join() === "feature_used:upd_sched_run", r.log); }

    // 重開那一端
    const { hiddenBoot, HIDDEN_BOOT_MAX_MS, schedPlan } = require("../shell/schedupdate.js");
    const HB = { current: "0.1.46", now: 1e12, platform: "darwin" };
    t("隱藏啟動:版號對、時間內才藏(Windows 同一份標記)", hiddenBoot({ v: "0.1.46", at: 1e12 - 60000 }, HB) === true && hiddenBoot({ v: "0.1.46", at: 1e12 }, { ...HB, platform: "win32" }) === true);
    t("隱藏啟動:沒裝上(舊版被打開)、標記過期、未來時間、其他平台、壞標記 → 視窗照常", [[{ v: "0.1.45", at: 1e12 }, HB], [{ v: "0.1.46", at: 1e12 - HIDDEN_BOOT_MAX_MS }, HB], [{ v: "0.1.46", at: 1e12 + 1 }, HB], [{ v: "0.1.46", at: 1e12 }, { ...HB, platform: "linux" }], [null, HB], [{ v: "0.1.46" }, HB], ["x", HB]].every(([m, c]) => hiddenBoot(m, c) === false));
    const ok6 = { now: AT(14, 0), on: true, phase: "ready", version: "1", idleSec: 9999, reports: { running: false, next_due_at: null }, dirty: false, uiBusy: false };
    t("schedPlan:background 只免時間窗與鍵鼠閒置,其餘條件一條都不少", schedPlan(ok6).why === "window" && schedPlan({ ...ok6, background: true }).go === true && ["trading", "turn", "twHeld", "asking", "engineBusy", "backtesting", "optimizing", "exectesting", "refreshing", "rerunning", "closing"].every((k) => schedPlan({ ...ok6, background: true, [k]: true }).go === false) && schedPlan({ ...ok6, background: true, on: false }).go === false && schedPlan({ ...ok6, background: true, idleSec: 0 }).go === true);
    { const BOOT = cut(src, "function bgBootCheck(") + "\n" + cut(src, "function enterHiddenBoot(");   // 0.1.70 藏窗那幾行抽成 enterHiddenBoot,開機自動開啟共用
      const go = (prefs, o = {}) => { const log = [], cur = { ...prefs }; const ctx = { app: { hasSingleInstanceLock: () => o.lock !== false, getVersion: () => "0.1.46", hide: () => log.push("hide") }, fs: { readFileSync: () => { if (o.noFile) throw new Error("ENOENT"); return JSON.stringify(cur); } }, uiPrefsPath: () => "x", uiPrefsPatch: (p) => { Object.assign(cur, p); log.push("patch"); }, process: { platform: "darwin" }, require: (m) => require(path.join(SHELL, m)), bgBoot: false, bgHidden: false, moveChecked: false, bgBootQuietUntil: 0, BG_BOOT_QUIET_MS: 5000, Date };
        new Function("ctx", "with (ctx) {" + BOOT + "\nbgBootCheck(); }")(ctx); return { ctx, log, cur }; };
      const fresh = go({ updHiddenBoot: { v: "0.1.46", at: Date.now() } });
      t("啟動讀到標記:藏窗、app.hide 把焦點還回去、之後幾秒 activate 不算人按、不問搬移、讀完就清", fresh.ctx.bgBoot === true && fresh.ctx.bgHidden === true && fresh.ctx.moveChecked === true && fresh.ctx.bgBootQuietUntil > Date.now() && fresh.log.join() === "patch,hide" && fresh.cur.updHiddenBoot === null);
      const old = go({ updHiddenBoot: { v: "0.1.45", at: Date.now() } });
      t("標記版號對不上:照常開視窗,標記一樣清掉(一次性)", old.ctx.bgBoot === false && old.log.join() === "patch" && old.cur.updHiddenBoot === null);
      t("沒標記、第二份 app:什麼都不動(第二份不能清第一份的標記)", go({}).log.length === 0 && go({ updHiddenBoot: { v: "0.1.46", at: Date.now() } }, { lock: false }).log.length === 0); }
    { const BOOT2 = cut(src, "function updSchedBoot(");
      const go = (rec, ver) => { const tracked = [], patched = []; const ctx = { appLoc: () => "na", updSchedRec: () => rec, require: (m) => require(path.join(SHELL, m)), app: { getVersion: () => ver }, uiPrefsPatch: (p) => patched.push(p), tm: () => ({ track: (e, p) => tracked.push(e + ":" + p.stage) }) };
        new Function("ctx", "with (ctx) {" + BOOT2 + "\nupdSchedBoot(); }")(ctx); return { tracked, patched }; };
      const a = go({ target: null, failed: null, manual: "0.1.46" }, "0.1.45");
      t("人按的沒裝上:下次啟動送 update_failed stage=install,清掉記號,不記成排程失敗", a.tracked.join() === "update_failed:install" && a.patched[0].updManualTarget === null && a.patched[0].updSchedFailed === null);
      const b = go({ target: null, failed: null, manual: "0.1.46" }, "0.1.46");
      t("人按的裝上了:不送", b.tracked.length === 0 && b.patched[0].updManualTarget === null); }
    // 隱藏重開的頁:第一次顯示前不能把提示算成看過。真的 hidden-boot.js + 真的 phAskMaybe
    { const HB_SRC = fs.readFileSync(path.join(SHELL, "renderer", "hidden-boot.js"), "utf8"), APP = fs.readFileSync(path.join(SHELL, "renderer", "app.js"), "utf8"), vm = require("vm");
      const pg = (hidden, stored) => { const seen = [], ls = {}, listeners = []; let shown = null; const doc = Object.assign(Object.create({ visibilityState: "visible", hidden: false }), { querySelectorAll: () => [], addEventListener: (_e, f) => listeners.push(f), dispatchEvent: () => listeners.forEach((f) => f()) });
        const c = { document: doc, Event: function () {}, sessionStorage: { getItem: (k) => (stored ? "1" : ls[k] || null), setItem: (k, v) => { ls[k] = v; } }, window: { blave: { hiddenBoot: hidden, onHiddenBootShown: (f) => { shown = f; }, relayAskShown: async (id) => { seen.push("askShown:" + id); } } }, Object,
          PH: { ask: { id: "a1" }, signedIn: true, on: false }, PH_ASKED: null, PH_BUSY: false, phShown: () => true, trackFeature: (n) => seen.push(n) };
        c.$stub = () => {}; vm.createContext(c); vm.runInContext(HB_SRC, c);
        vm.runInContext(cut(APP, "function phAskMaybe(").replace(/\n  PH_ASKED = a\.id;[\s\S]*$/, '\n  PH_ASKED = a.id;\n  window.blave.relayAskShown(a.id);\n  trackFeature("phone_ask_shown");\n}'), c); doc.addEventListener("visibilitychange", () => vm.runInContext("phAskMaybe()", c));
        return { c, doc, seen, show: () => shown && shown(), ask: () => vm.runInContext("phAskMaybe()", c), stored: () => ls.blaveHiddenBootShown }; };
      { const p = pg(true); p.ask(); const before = p.seen.length; p.show();
        t("藏窗啟動:顯示前配對框不算看過;第一次顯示才算(靠補的 visibilitychange)、記下顯示過", before === 0 && p.doc.visibilityState === "visible" && p.seen.join() === "askShown:a1,phone_ask_shown" && p.stored() === "1", p.seen); }
      { const p = pg(false); p.ask(); t("一般啟動:不動 visibilityState,照舊當下就算", p.seen.length === 2 && p.doc.visibilityState === "visible", p.seen); }
      { const p = pg(true, true); p.ask(); t("顯示過之後重新載入:不再回報 hidden", p.seen.length === 2, p.seen); }
      const html = fs.readFileSync(path.join(SHELL, "renderer", "index.html"), "utf8");
      t("hidden-boot.js 在所有頁面腳本之前(theme-boot.js 不讀 visibilityState,排它前面);只有藏窗那一扇帶參數;顯示時才通知", (html.match(/<script[^>]*>/g) || []).slice(0, 2).join().replace(/\s+/g, " ") === '<script src="theme-boot.js">,<script src="hidden-boot.js">' && /\.\.\.\(bgBoot \? \["--blave-hidden-boot"\] : \[\]\)/.test(src) && /win\.once\("show", \(\) => \{ shown = true; tell\(\); \}\);/.test(src) && /win\.webContents\.once\("did-finish-load", tell\);/.test(src)); }
    { const sm = cut(src, "function showMain(");
      t("showMain 先解除 app.hide,不然隱藏重開之後點選單列也叫不出視窗", /^function showMain\(\) \{\n  if \(!HEADLESS && app\.isHidden && app\.isHidden\(\)\) app\.show\(\);/.test(sm));
      t("隱藏重開剛起來那幾秒 activate 不叫視窗", /app\.on\("activate", \(\) => \{ if \(Date\.now\(\) >= bgBootQuietUntil\) showMain\(\); \}\);/.test(src));
      // 0.1.55 起每一扇都 show:false 建好、畫出第一格才顯示(tests/check_shell_bootguard.js);藏窗那一扇不掛顯示的路
      t("createWindow 只有啟動那一扇藏:藏窗那一扇不掛 showWhenReady、之後重建的照常顯示", /\n    show: false, paintWhenInitiallyHidden: true,\n/.test(cut(src, "function createWindow(")) && /if \(!HEADLESS && !bgBoot\) require\("\.\/bootguard"\)\.showWhenReady\(win, [^\n]*\n  bgBoot = false;   \/\/ 只有啟動那一扇/.test(cut(src, "function createWindow("))); }
  }

  await tick();
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
