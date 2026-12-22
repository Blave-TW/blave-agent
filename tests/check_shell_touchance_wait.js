// 達錢的等待回饋(spec loader-2026-12-11 §2.5 T1–T5;shell/renderer/touchance.js + trade.js trPoll)。不起 Electron、不連達錢:
//   1. 失敗對照表每個碼各回一次(check／start／stop):OK、SENT 算送出;BUSY 只有 check、不出字;DAEMON_DOWN = 已停機;其餘 = 後備句
//   2. tcAct:TC.act 擋重入(連按只送一次)、200ms 才出環、出環後至少 300ms 才寫結果;結果寫完 act 清掉、可再按
//   3. T1／T2:按下就記 sentAt、回條沒開始就放回 null;tc_check 埋點只在 OK／SENT
//   4. 輪詢:在等結果時 trPoll 下一輪排 TR_POLL_PENDING(≤ 4 秒),不等時照舊 15 秒;真的 trade.js 那一行拿來算
// 跑法:node tests/check_shell_touchance_wait.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer"), read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const tcs = read("touchance.js"), app = read("app.js"), trade = read("trade.js");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const WAIT = app.slice(app.indexOf("const RP_WAIT_DELAY_MS"), app.indexOf("/* ── 鈕內等待到此 ── */"));
const STR = (() => { const sb = {}; vm.runInNewContext(read("strings.js") + "\nthis.S = STRINGS;", sb); return sb.S; })();

function mkClock() {
  const c = { now: 1700000000000, timers: [] };
  c.setTimeout = (fn, ms) => { const t = { at: c.now + (ms || 0), fn, live: true }; c.timers.push(t); return t; };
  c.clearTimeout = (t) => { if (t) t.live = false; };
  c.setInterval = () => 1; c.clearInterval = () => {};
  c.Date = { now: () => c.now };
  c.advance = async (ms) => {
    const end = c.now + ms;
    for (;;) {
      await new Promise((r) => setImmediate(r));
      const due = c.timers.filter((t) => t.live && t.at <= end).sort((x, y) => x.at - y.at)[0];
      if (!due) break;
      c.now = due.at; due.live = false; due.fn();
    }
    c.now = end;
    for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
  };
  return c;
}
function world(reply, ms) {
  const clock = mkClock(), log = { steps: [], tracked: [], paints: [], soon: 0 };
  const ctx = { Map, Set, Promise, Math, JSON, Intl, console, setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, setInterval: clock.setInterval, clearInterval: clock.clearInterval,
    Date: Object.assign(function () {}, { now: clock.Date.now }),
    trackFeature: (n) => log.tracked.push(n), trPollSoon: () => log.soon++, btnBusy: () => {}, UD: { m: null, open: false, id: null }, trReport: () => null,
    window: { blave: { platform: "win32", tcStep: (op) => { log.steps.push(op); return new Promise((res) => clock.setTimeout(() => res(typeof reply === "function" ? reply(op) : reply), ms)); } } } };
  vm.createContext(ctx);
  vm.runInContext(WAIT + "\n" + tcs + "\n;this.api = { TC, tcAct, tcCheck, tcConnect, tcDisconnect, tcSeen, tcSentOk, tcFailKey, tcWaiting, tcOpen, waitShown, tcLocked };", ctx);
  const A = ctx.api;
  const paint = () => log.paints.push([clock.now - 1700000000000, A.waitShown("tc"), A.TC.act]);
  return { clock, ctx, A, log, paint };
}

// 有一支 await 永遠等不到(例如擋重入壞掉、第二次送出卡在假時鐘上)時 node 會直接收工:沒跑到最後一行就算紅
let finished = false;
process.on("exit", (code) => { if (!finished && code === 0) { console.log("FAIL  沒跑完(有一支 await 卡住)"); process.exitCode = 1; } });
(async () => {
  // 1. 失敗對照表
  const CODES = ["OK", "SENT", "BUSY", "DAEMON_DOWN", "TIMEOUT", "WRITE_FAILED", "TOO_LARGE", "FAILED", "WHATEVER"];
  const want = (act, code) => (code === "OK" || code === "SENT" || (act === "check" && code === "BUSY") ? null : code === "DAEMON_DOWN" ? "side.stopped" : act === "start" ? "tc.fail.start" : "pres.err.generic");
  for (const [act, run, where] of [["check", "tcCheck", "modal"], ["check", "tcCheck", "detail"], ["start", "tcConnect", "modal"], ["stop", "tcDisconnect", "detail"]]) {
    const got = {};
    for (const code of CODES) {
      const { clock, A, log, paint } = world({ code }, 300);
      A.tcOpen();
      const p = A.tcAct(act, where, A[run], paint);
      await clock.advance(1000); await p;
      got[code] = { msg: A.TC.msg ? A.TC.msg.key : null, where: A.TC.msg ? A.TC.msg.where : null, act: A.TC.act, sentAt: A.TC.sentAt, tracked: log.tracked.slice() };
    }
    const bad = CODES.filter((c) => got[c].msg !== want(act, c) || (got[c].msg && got[c].where !== where) || got[c].act !== null);
    ok(`1 ${act}(${where}):每個回傳碼的那一句照對照表、出在按的那一邊、act 清掉`, bad.length === 0, bad.map((c) => [c, got[c]]));
    if (act === "check") {
      ok(`1 check(${where}):OK／SENT／BUSY 留著 sentAt(畫檢查中);其他碼放回 null(畫回上一次的結果)`,
        ["OK", "SENT", "BUSY"].every((c) => typeof got[c].sentAt === "number") && CODES.filter((c) => !["OK", "SENT", "BUSY"].includes(c)).every((c) => got[c].sentAt === null), got);
      ok(`1 check(${where}):tc_check 埋點只在 OK／SENT(BUSY 與失敗不算分母)`, CODES.every((c) => (["OK", "SENT"].includes(c) ? got[c].tracked.join() === "tc_check" : got[c].tracked.length === 0)), got);
    }
    if (act === "stop") ok("1 stop:tc_disconnect 照舊只在 OK", got.OK.tracked.join() === "tc_disconnect" && got.SENT.tracked.length === 0);
  }
  ok("1 後備句兩語都有:tc.fail.start(新)、pres.err.generic、side.stopped", ["tc.fail.start", "pres.err.generic", "side.stopped"].every((k) => typeof STR.zh[k] === "string" && typeof STR.en[k] === "string")
    && STR.zh["tc.fail.start"] === "達錢沒連上，再按一次「連接」。" && STR.en["tc.fail.start"] === "TOUCHANCE didn't connect. Press Connect again.");

  // 2. 時機與擋重入(五檔)
  for (const [name, ms] of [["0.1 秒", 100], ["0.25 秒", 250], ["3 秒", 3000], ["15 秒", 15000]]) {
    const { clock, A, log, paint } = world({ code: "SENT" }, ms);
    const p = A.tcAct("start", "modal", A.tcConnect, paint);
    await clock.advance(50);
    let again = "pending"; A.tcAct("start", "modal", A.tcConnect, paint).then((x) => { again = x; });
    await clock.advance(Math.min(199, ms - 1) - 50);
    const before = log.paints.every((x) => x[1] === false);
    let again2 = "pending"; A.tcAct("check", "modal", A.tcCheck, paint).then((x) => { again2 = x; });
    await clock.advance(ms + 400); await p;
    const shownAt = log.paints.find((x) => x[1] === true), last = log.paints[log.paints.length - 1];
    ok(`2 ${name}:0–200ms 與等待中再按都不送第二次`, log.steps.length === 1 && again === null && again2 === null, { steps: log.steps, again, again2 });
    ok(`2 ${name}:200ms 前畫面不變(只畫 0ms 那一次,沒出環)`, before && log.paints[0][0] === 0, log.paints);
    if (ms >= 200) ok(`2 ${name}:200ms 出環、結果在 ${Math.max(ms, 500)}ms 才寫(至少 300ms)`, !!shownAt && shownAt[0] === 200 && last[0] === Math.max(ms, 500) && last[2] === null && !last[1], log.paints);
    else ok(`2 ${name}:回來時沒出過環,直接寫結果`, !shownAt && last[0] === ms && last[2] === null, log.paints);
    ok(`2 ${name}:按下就把排在後面的那一輪輪詢拉近`, log.soon >= 1);
  }
  { const { clock, A, paint } = world({ code: "FAILED" }, 3000);
    const p = A.tcAct("stop", "detail", A.tcDisconnect, paint); await clock.advance(3600); await p;
    const second = A.tcAct("stop", "detail", A.tcDisconnect, paint);
    ok("2 失敗:鈕恢復可再按(act 清掉、再按會送新的一次)、再按就把那一句收掉", A.TC.act === "stop" && A.TC.msg === null);
    await clock.advance(3600); await second; }

  { // D-2:〔連接〕送出 200ms 起框的出口鎖住(tcLocked),回來就放
    const { clock, A, paint } = world({ code: "FAILED" }, 3000);
    const p = A.tcAct("start", "modal", A.tcConnect, paint); await clock.advance(150); const early = A.tcLocked();
    await clock.advance(100); const mid = A.tcLocked(); await clock.advance(3500); await p;
    ok("2 D-2 〔連接〕送出:200ms 前出口不鎖、出環後鎖、回來就放", !early && mid && !A.tcLocked(), { early, mid });
  }
  // 2b. tcConnect:OK 與 SENT 都記 connecting,之後第一次看到 worker ok 送 tc_connected(只送一次;稽核 M2)
  for (const code of ["OK", "SENT", "FAILED"]) {
    const { clock, A, log, ctx } = world({ code }, 300);
    const p = A.tcConnect(); await clock.advance(400); await p;
    const seen = () => A.tcSeen({ touchance_connect: { wanted: true, worker: { status: "ok" } } });
    seen(); seen();
    const n = log.tracked.filter((x) => x === "tc_connected").length;
    ok(`2b tcConnect ${code}:${code === "FAILED" ? "沒送出不記" : "記 connecting,worker ok 時 tc_connected 送一次"}`, code === "FAILED" ? n === 0 && !A.TC.connecting : n === 1 && !A.TC.connecting, { n, connecting: A.TC.connecting });
  }

  // 3. tcWaiting
  { const { A, ctx } = world({ code: "OK" }, 10);
    const C = (o) => ({ wanted: true, busy: null, check: { at: 100, alive: "ok", quote: "ok", match: "ok" }, worker: { status: "ok" }, ...(o || {}) });
    let rep = null; ctx.trReport = () => ({ touchance_connect: rep });
    const nowS = Math.floor(ctx.Date.now() / 1000);   // 假時鐘的現在(秒)
    A.TC.act = null; A.TC.sentAt = null; ctx.UD.m = null; ctx.UD.open = false; rep = C();
    const idle = A.tcWaiting();
    A.TC.act = "stop"; const acting = A.tcWaiting(); A.TC.act = null;
    ctx.UD.m = { kind: "tc", step: "conn" }; A.TC.sentAt = nowS; const modalChecking = A.tcWaiting();
    A.TC.sentAt = 50; const modalDone = A.tcWaiting(); ctx.UD.m = null;
    ctx.UD.open = true; ctx.UD.id = "__touchance__"; rep = C({ worker: { status: "running" } }); const detailStarting = A.tcWaiting();
    const realNow = ctx.Date.now; let fake = realNow() + 91000; ctx.Date.now = () => fake; const startingStale = A.tcWaiting(); ctx.Date.now = realNow;
    ok("3 詳情頁連接中也有上限:看到 worker running 起算 90 秒後回到平常的輪詢(稽核 S2)", detailStarting && !startingStale);
    rep = C(); A.tcWaiting(); rep = C({ worker: { status: "running" } });   // 離開連接中再回來:重新起算
    rep = C({ busy: "check" }); const detailChecking = A.tcWaiting();
    rep = C(); A.TC.sentAt = 50; const detailOk = A.tcWaiting();
    // 送出 90 秒後還沒看到這一次的結果(回條 SENT、結果一直沒來):不再當檢查中,不會永遠轉、不會一直快輪詢
    ctx.UD.open = false; ctx.UD.m = { kind: "tc", step: "conn" }; rep = C(); A.TC.sentAt = nowS - 30; const fresh30 = A.tcWaiting();
    A.TC.sentAt = nowS - 91; const stale91 = A.tcWaiting(); ctx.UD.m = null;
    ok("3 檢查送出 30 秒仍算檢查中;過了 90 秒沒結果就放掉(T4 的環與鎖、輪詢都跟著停)", fresh30 && !stale91, { fresh30, stale91 });
    ok("3 tcWaiting:按了在途、框在檢查中、詳情頁連接中／檢查中 → 在等;結果出來、沒開框 → 不等",
      !idle && acting && modalChecking && !modalDone && detailStarting && detailChecking && !detailOk, { idle, acting, modalChecking, modalDone, detailStarting, detailChecking, detailOk });
  }

  // 4. trade.js 的下一輪間隔:拿真的那一行算
  const m = /clearTimeout\(TRP\.timer\); TRP\.timer = setTimeout\(trPoll, (TRP\.again \? 0 : [^;]*)\);/.exec(trade);
  const consts = /^const TR_POLL_OPEN = (\d+), TR_POLL_IDLE = (\d+), TR_POLL_PENDING = (\d+)/m.exec(trade);
  ok("4 trade.js 讀得到排下一輪那一行與三個間隔常數", !!m && !!consts && /\|\| tcWait \?/.test(m[1]));
  if (m && consts) {
    const delay = (o) => new Function("TRP", "trStartWaitOn", "TR_START_POLL_MS", "L", "C", "trBurstOn", "ENV", "tcWait", "TR_POLL_PENDING", "TR_BAGS", "cxOn", "TR_POLL_OPEN", "TR_POLL_IDLE", "Date", "trPendAny",
      "return " + m[1] + ";")({ again: false }, () => false, 2000, { pending: false }, { pending: false }, () => false, { burst: null, cur: "local" }, o.tcWait, +consts[3], { local: { open: o.open } }, false, +consts[1], +consts[2], Date, () => false);
    const wait = delay({ tcWait: true, open: false }), idle = delay({ tcWait: false, open: false });
    ok("4 資料頁開著(本機自動下單頁沒開)、達錢在等結果 → 下一輪 ≤ 4 秒;不等時照舊 15 秒", wait <= 4000 && wait === +consts[3] && idle === 15000, { wait, idle });
  }
  ok("4 tcWaiting 丟例外不會斷輪詢鏈(包在 try 裡,排下一輪在 finally)", /let tcWait = false; try \{ tcWait = typeof tcWaiting === "function" && tcWaiting\(\); \} catch \(_\) \{ \}/.test(trade));
  ok("4 新的那份一到就畫(trPoll 在等結果時叫 tcTick),不等 1.5 秒那一拍", /if \(typeof tcWaiting === "function" && tcWaiting\(\)\) tcTick\(\);/.test(trade));

  // 5. 畫面接線(DOM 段):鎖與環照 TC.act＋waitShown,不寫在節點上;各句的位置
  ok("5 T1 磚:按下就換到三項檢查、記 fresh(0–200ms 三列未開始)", /if \(TC\.act\) return; m\.step = "conn"; tcOpen\(\); tcPoll\(true\); TC\.fresh = true; TC\.prevAt = null; tcAct\("check", "modal", tcCheck, tcPaintModal\);/.test(tcs)
    && /const v = pend \? \(TC\.fresh \? tcModal\(null, null\) : tcModal\(c, TC\.prevAt\)\) : tcModal\(c, tcSentAt\(\)\)/.test(tcs));
  ok("5 T3〔連接〕:TC.act 擋、環照 tcShown(\"start\")、OK 與 SENT 都關框開詳情頁、取消 200ms 才鎖", /if \(TC\.act \|\| go\.getAttribute\("aria-disabled"\) === "true"\) return;/.test(tcs)
    && /tcBtnWait\(go, tcShown\("start"\)\)/.test(tcs) && /if \(r && tcSentOk\("start", r\.code\) && UD\.m && UD\.m\.kind === "tc"\)/.test(tcs) && /if \(tcShown\("start"\)\) \{ cancel\.disabled = true;/.test(tcs));
  ok("5 T1–T3 那一句在清單下方 capErr(role=status)", /if \(TC\.msg && TC\.msg\.where === "modal"\) body\.appendChild\(capErr\(t\(TC\.msg\.key\)\)\);/.test(tcs));
  ok("5 T4 詳情頁〔重新檢查〕:檢查中只剩這顆鈕＋環(回報 busy 也一樣,不再真 disabled);沒送出那句在「{time} 檢查」的位置、role=status",
    /const checking = tcShown\("check"\) \|\| \(TC\.act !== "check" && tcModal\(c, tcSentAt\(\)\)\.phase === "checking"\);/.test(tcs) && /match = checking \? \[re\]/.test(tcs)
    && /if \(fail\) fail\.setAttribute\("role", "status"\);/.test(tcs) && !/c\.busy === "check"\) re\.disabled/.test(tcs));
  ok("5 T5〔解除連接〕:OK 與 SENT 都回清單;失敗句在那排鈕下方 p.note role=status", /if \(r && tcSentOk\("stop", r\.code\) && UD\.open && UD\.id === TC_ID\)/.test(tcs)
    && /const p = udEl\("p", "note", t\(TC\.msg\.key\)\); p\.setAttribute\("role", "status"\);/.test(tcs));
  ok("5 tc_check／tc_disconnect 埋點留在原本的 OK／SENT 分支(tcCheck、tcDisconnect),tcAct 不送埋點", !/track/.test((/async function tcAct\([\s\S]*?\n\}/.exec(tcs) || [""])[0]));

  finished = true;
  console.log(red ? `\n${red} FAIL` : "\nall pass");
  process.exit(red ? 1 : 0);
})();
