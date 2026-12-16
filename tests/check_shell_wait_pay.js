// 電腦版扣款相關的鈕內等待(spec loader-2026-12-11 §3.2 K1–K3;花錢的畫面要嚴測)。真碼從原文切出來、假時鐘、假 IPC,不起 Electron、不打 api。
//   K1／K2 開方案框、加購框前先問報價(planv3.js p3OpenAgent／p3OpenAddon):五檔回應(0.1／0.25／3／15 秒、失敗)
//     · 連點(0–200ms 內、等待中)只問一次報價;200ms 前按的那顆鈕完全不變;200ms 起出環;出環後至少 300ms 才開框;失敗開錯誤框、環收掉、可再按
//     · opener 空的入口取按下當下有焦點的鈕;只鎖不出環的三處(noRing)、鈕裡有節點的、側欄膠囊都不出環
//   K3 策略庫報價(library.js libBindBuy／libPlanBuy):報價段與扣款段分開記(LIB.quoting／LIB.buying)
//     · 連點只問一次;200ms 前主鈕態不變;200ms 起「quoting」= 原字前出環、不是停用的「購買中…」;至少 300ms;失敗回到可按
//     · 報價在途時,任何一支的扣款入口(libPurchase／libBuyOneGo／libBindBuyGo／libCardGo)與其他開框入口都直接返回,不送任何扣款
// 跑法:node tests/check_shell_wait_pay.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer"), read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const app = read("app.js"), p3 = read("planv3.js"), lib = read("library.js");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const fnOf = (src, name) => { const i = src.search(new RegExp("(async )?function " + name + "\\(")); if (i < 0) throw new Error("找不到 " + name); let d = 0; for (let k = src.indexOf("{", src.indexOf(")", i)); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const WAIT = app.slice(app.indexOf("const RP_WAIT_DELAY_MS"), app.indexOf("/* ── 鈕內等待到此 ── */"));

// 假時鐘(同 check_shell_wait.js)
function mkClock() {
  const c = { now: 0, timers: [] };
  c.setTimeout = (fn, ms) => { const t = { at: c.now + (ms || 0), fn, live: true }; c.timers.push(t); return t; };
  c.clearTimeout = (t) => { if (t) t.live = false; };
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
// 回應在 ms 之後到(用假時鐘);fail = 回 500
const TIERS = [["0.1 秒", 100], ["0.25 秒", 250], ["3 秒", 3000], ["15 秒", 15000], ["失敗", 3000, true]];

// 假的按鈕:記 btnBusy 開關的時間點
function mkBtn(clock, o) {
  const b = { tagName: "BUTTON", id: (o && o.id) || "", children: (o && o.kids) || [], isConnected: true, busyLog: [], cls: new Set(),
    classList: { contains: (c) => b.cls.has(c) } };
  return b;
}

/* ── K1／K2 ── */
async function k1(kind, tier) {
  const clock = mkClock(), [_, ms, fail] = tier, log = { quotes: 0, opened: [], errs: [], legacy: 0 };
  const ctx = Object.assign({ Map, Promise, console }, { setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, Date: clock.Date });
  const btn = mkBtn(clock);
  Object.assign(ctx, {
    P3: { busy: false, q: null, sel: null, cycle: "annual", addonCycle: "annual" }, hasToken: true, pub: {}, pubAt: 0, LANG: "zh",
    document: { activeElement: null },
    btnBusy: (b, on) => { b.busyLog.push([clock.now, on]); if (on) b.cls.add("is-busy"); else b.cls.delete("is-busy"); },
    window: { blave: { plan3Quote: () => { log.quotes++; return new Promise((res) => clock.setTimeout(() => res(fail ? { status: 500 } : { status: 200, body: { q: 1 } }), ms)); }, openExternal: () => log.legacy++ } },
    pubLoad: async () => {}, p3ResumeToken: () => null, p3Cyc: (c) => c, p3Pv: () => ({}), p3Capital: () => null,
    p3AgentModel: () => ({ kind: "pay" }), p3HostBlocked: () => false, p3AddonModel: () => ({ tier: "x" }),
    p3AgentBox: () => log.opened.push(clock.now), p3AddonBox: () => log.opened.push(clock.now), p3Legacy: () => log.legacy++,
    confirmBox: (x) => log.errs.push([clock.now, x.lines[0]]), t: (k) => k, trackEvent: () => {}, acctCheck: () => {}, planSignIn: async () => ({ ok: false }),
  });
  vm.createContext(ctx);
  vm.runInContext(WAIT + "\n" + ["p3RingBtn", "p3QuoteWait", "p3OpenAgent", "p3OpenAddon"].map((n) => fnOf(p3, n)).join("\n") + "\nthis.open = (o, x) => (" + JSON.stringify(kind) + " === 'agent' ? p3OpenAgent(o, null, 'set', undefined, undefined, x) : p3OpenAddon(o, undefined, undefined, 'cloud', undefined, x));", ctx);
  return { clock, ctx, log, btn };
}
// 有一支 await 永遠等不到(例如擋重入壞掉、第二次送出卡在假時鐘上)時 node 會直接收工:沒跑到最後一行就算紅
let finished = false;
process.on("exit", (code) => { if (!finished && code === 0) { console.log("FAIL  沒跑完(有一支 await 卡住)"); process.exitCode = 1; } });
(async () => {
  for (const kind of ["agent", "addon"]) {
    const K = kind === "agent" ? "K1 方案框" : "K2 加購框";
    for (const tier of TIERS) {
      const { clock, ctx, log, btn } = await k1(kind, tier), [name, ms, fail] = tier;
      const t3 = Math.min(199, ms - 1);   // 第三下:回來之前、而且在 200ms 之前的最後一刻
      ctx.open(btn);
      await clock.advance(50); ctx.open(btn);   // 0–200ms 內再按
      await clock.advance(t3 - 50);
      const before200 = btn.busyLog.length === 0 && log.opened.length === 0 && log.errs.length === 0;
      ctx.open(btn);   // 等待中再按
      await clock.advance(ms + 400);
      ctx.open(btn);   // 已經開框之後(P3.busy 已放)再按:那是新的一次
      const firstOpen = (fail ? log.errs.map((e) => e[0]) : log.opened)[0];
      const ringOn = btn.busyLog.find((x) => x[1] === true), ringOff = btn.busyLog.find((x) => x[1] === false);
      const shown = ms >= 200;
      ok(`${K} ${name}:連按三下(0、50、回來前)只問一次報價;開框後再按才是新的一次`, log.quotes === 2, log.quotes);
      ok(`${K} ${name}:200ms 前鈕完全不變、框沒開`, before200, btn.busyLog);
      if (shown) {
        ok(`${K} ${name}:200ms 出環,環留到框打開(至少 300ms)`, !!ringOn && ringOn[0] === 200 && !!ringOff && ringOff[0] === Math.max(ms, 500) && firstOpen === ringOff[0], { ringOn, ringOff, firstOpen });
      } else {
        ok(`${K} ${name}:0.2 秒內回來不出環、直接開框`, !ringOn && firstOpen === ms, { log: btn.busyLog, firstOpen });
      }
      if (fail) ok(`${K} ${name}:失敗開錯誤框(讀不到價格)、環收掉、鎖解開可再按`, log.errs.length >= 1 && log.errs[0][1] === "p3.err.quote" && !btn.cls.has("is-busy") && log.opened.length === 0, log.errs);
      else ok(`${K} ${name}:框只開一次;開完鎖解開(再按會是新的一次報價)`, log.opened.length === 1 && log.quotes === 2, { opened: log.opened, quotes: log.quotes });
    }
    // 環出在誰身上
    { const { clock, ctx, btn } = await k1(kind, TIERS[2]);
      const focused = mkBtn(clock); ctx.document.activeElement = focused;
      ctx.open(null); await clock.advance(3500);
      ok(`${K}:opener 空的入口 → 環出在按下當下有焦點的那顆鈕`, focused.busyLog.length === 2 && focused.busyLog[0][0] === 200 && btn.busyLog.length === 0, focused.busyLog); }
    { const { clock, ctx, log } = await k1(kind, TIERS[2]);
      const focused = mkBtn(clock); ctx.document.activeElement = focused;
      ctx.open(null, true); await clock.advance(50); ctx.open(null, true); await clock.advance(3500);
      ok(`${K}:noRing(登入後重入、先關連接框才叫)只鎖不出環,連按照樣只問一次`, focused.busyLog.length === 0 && log.quotes === 1, { busy: focused.busyLog, q: log.quotes }); }
    { const { clock, ctx } = await k1(kind, TIERS[2]);
      const icon = mkBtn(clock, { kids: [{}] }), pill = mkBtn(clock, { id: "side-cv" }), link = Object.assign(mkBtn(clock), { tagName: "A" });
      for (const o of [icon, pill, link]) { ctx.open(o); await clock.advance(3500); }
      ok(`${K}:鈕裡有節點、側欄膠囊、不是 <button> → 只鎖不出環`, [icon, pill, link].every((b) => b.busyLog.length === 0)); }
  }
  ok("K1:付款框重問(note)不出環", /return p3QuoteWait\(opener, noRing \|\| !!note, async \(\) => \{/.test(fnOf(p3, "p3OpenAgent")) && /return p3QuoteWait\(opener, noRing \|\| !!note, async \(\) => \{/.test(fnOf(p3, "p3OpenAddon")));
  ok("K1／K2 只鎖不出環的三處帶 noRing:登入後重入兩處、Mac 台灣期貨先關連接框那處",
    /planSignIn\(null\)\.then\(\(res\) => \{ if \(res && res\.ok\) p3OpenAgent\(opener, null, P3\.from, undefined, c, true\); \}\);/.test(p3)
    && /planSignIn\(null\)\.then\(\(res\) => \{ if \(res && res\.ok\) p3OpenAddon\(opener, pre, note, from, cycle, true\); \}\);/.test(p3)
    && /cxModalClose\(false\); p3OpenAddon\(null, p3TierOf\("windows", "starter"\), undefined, "cloud", undefined, true\);/.test(read("trade.js")));

  /* ── K3 ── */
  const PAY_ENTRIES = ["libBuyBox", "libPurchase", "libBuyOneGo", "libBindBuyGo", "libCardGo", "libBindBuy", "libPlanBuy"];
  for (const which of ["libPlanBuy", "libBindBuy"]) {
    for (const tier of TIERS) {
      const clock = mkClock(), [name, ms, fail] = tier, log = { quotes: 0, next: [], syncs: [], charges: 0 };
      const ctx = Object.assign({ Map, Set, Promise, console, JSON, Object, Number, Math }, { setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, Date: clock.Date });
      Object.assign(ctx, {
        LIB: { buying: null, quoting: null, going: null, pending: new Map(), bbRes: new Map(), bbRestart: new Set() }, LANG: "zh", pub: {},
        $: () => null, envCanSwitch: () => true, libCtaMain: () => null, pubLoad: async () => {},
        window: { blave: {
          libraryCheckoutQuote: () => { log.quotes++; return new Promise((res) => clock.setTimeout(() => res(fail ? { status: 500, body: null } : { status: 200, body: {} }), ms)); },
          libraryBindBuy: (id, o) => { if (o && o.confirm) log.charges++; else log.quotes++; return new Promise((res) => clock.setTimeout(() => res(fail ? { status: 500, body: null } : { status: 409, body: {} }), ms)); },
          libraryPurchase: () => { log.charges++; return new Promise(() => {}); }, libraryCardCheckout: () => { log.charges++; return new Promise(() => {}); },
        } },
        libPqOf: () => ({ kind: fail ? "fallback" : "cardplan" }), libBbBox: () => ({ kind: fail ? "fallback" : "plain" }),
        libPlanNext: () => log.next.push(clock.now), libBindBuyBox: () => log.next.push(clock.now), libBbFallback: () => log.next.push(clock.now), libBindBuyGo: () => log.charges++,
      });
      // libSync 記每次重畫當下的 CTA 鈕態(只看 quoting 是不是這支;實際 ctx 那一行在下面另驗)
      ctx.libSync = () => log.syncs.push([clock.now, ctx.waitShown("lib") ? ctx.LIB.quoting : null]);
      vm.createContext(ctx);
      vm.runInContext(WAIT + "\n" + fnOf(lib, "libInFlight") + "\n" + fnOf(lib, which), ctx);
      const s = { id: 7 };
      const t3 = Math.min(199, ms - 1);
      ctx[which](s, null); await clock.advance(50); ctx[which](s, null); await clock.advance(t3 - 50);
      const before = log.syncs.every((x) => x[1] === null) && log.next.length === 0;
      ctx[which](s, null);
      // 報價在途時,另一支的扣款與開框入口都不動
      const blocked = [];
      for (const n of PAY_ENTRIES) {
        // 在同一個 context 裡跑那支的開頭:第一句一定是 libInFlight 擋下
        blocked.push(new RegExp("^(async )?function " + n + "\\([^)]*\\) \\{\\n  if \\(libInFlight\\(\\)\\) return;").test(fnOf(lib, n)));
      }
      const inFlight = ctx.libInFlight();
      await clock.advance(ms + 400);
      const on = log.syncs.find((x) => x[1] === 7), off = log.syncs.filter((x) => x[1] === null && x[0] >= 200).pop();
      const W = `K3 ${which} ${name}`;
      ok(`${W}:連按三下只問一次報價、沒有任何扣款`, log.quotes === 1 && log.charges === 0, { q: log.quotes, c: log.charges });
      ok(`${W}:200ms 前主鈕態不變、框沒開`, before, log.syncs);
      ok(`${W}:報價在途時 libInFlight 為真;扣款與開框入口開頭都先看它`, inFlight && blocked.every(Boolean), blocked);
      if (ms >= 200) ok(`${W}:200ms 起鈕態 quoting,至少留 300ms 才開框`, !!on && on[0] === 200 && log.next[0] === Math.max(ms, 500), { on, next: log.next });
      else ok(`${W}:0.2 秒內回來不出 quoting、直接開框`, !on && log.next[0] === ms, { syncs: log.syncs, next: log.next });
      ok(`${W}:回來之後鎖解開、quoting 清掉`, !ctx.libInFlight() && ctx.LIB.quoting === null && ctx.LIB.buying === null);
      if (fail) ok(`${W}:失敗照現況出框(讀不到報價的那一條),不扣款`, log.next.length === 1 && log.charges === 0, log);
    }
  }
  ok("K3:一鍵購買框讀完餘額那一下也看 libInFlight(報價在途就不開框)", /if \(libInFlight\(\) \|\| LIB\.pending\.size \|\| \$\("lib"\)\.hidden/.test(fnOf(lib, "libBuyOneOpen")));
  // 鈕態:quoting 只看已出環(waitShown),報價段不再用 buying(那是扣款段的「購買中…」)
  ok("K3:libCtaOf 的 quoting 只在出環後才帶;扣款段照舊 buying", /quoting: waitShown\("lib"\) \? LIB\.quoting : null/.test(fnOf(lib, "libCtaOf")));
  ok("K3:報價那兩支設 LIB.quoting、不設 LIB.buying", ["libBindBuy", "libPlanBuy"].every((n) => /LIB\.quoting = s\.id/.test(fnOf(lib, n)) && !/LIB\.buying = /.test(fnOf(lib, n))));
  ok("K3:錢包／卡扣款那三支仍設 LIB.buying(「購買中…」只留給扣款段)", ["libPurchase", "libBuyOneGo", "libCardGo"].every((n) => /LIB\.buying = s\.id/.test(fnOf(lib, n))));
  // spec guest-paid-strategy-journey §3.3 E3:開付款頁那段改記 LIB.going(鈕態「前往付款頁…」),不設 buying;libInFlight 把它算進去,所有扣款入口照樣被擋
  ok("E3:libBindBuyGo 設 LIB.going、不設 LIB.buying;libInFlight 三個欄位都算", /LIB\.going = s\.id/.test(fnOf(lib, "libBindBuyGo")) && !/LIB\.buying = /.test(fnOf(lib, "libBindBuyGo"))
    && /function libInFlight\(\) \{ return LIB\.buying !== null \|\| LIB\.quoting !== null \|\| LIB\.going !== null; \}/.test(lib));
  { // libCta 純函式:quoting 那兩支判斷
    const P = {}; vm.createContext(P);
    vm.runInContext(lib.slice(lib.indexOf("/* ── 純邏輯("), lib.indexOf("/* ── 純邏輯到此")).replace(/^const /gm, "var "), P);
    const base = { running: false, env: "local", signedIn: true, dataAccess: "included", cloud: null, pending: null, noNew: null, buying: null, quoting: null, going: null, installedName: null, bindWait: null, bbOk: null };
    const paid = { id: 7, price: 600, purchased: false, is_owner: false, blave_data: "none" };
    const q = P.libCta(paid, Object.assign({}, base, { quoting: 7 })), b = P.libCta(paid, Object.assign({}, base, { buying: 7 })), other = P.libCta(paid, Object.assign({}, base, { quoting: 8 }));
    ok("K3:付費鈕報價中 → quoting(from paid);扣款中 → buying;別支在報價 → 照常 paid", q.state === "quoting" && q.from === "paid" && b.state === "buying" && other.state === "paid", { q, b, other });
    const pb = Object.assign({}, base, { dataAccess: "plan_required", why: "no_plan", planMo: true, noCard: true, bal: 0, planTwd: 1440, planBlock: null });
    const s2 = { id: 7, price: 0, purchased: false, is_owner: false, blave_data: "required" };
    const q2 = P.libCta(s2, Object.assign({}, pb, { quoting: 7 }));
    ok("K3:一步開通鈕報價中 → quoting(from planBuy)", q2.state === "quoting" && q2.from === "planBuy", q2);
  }
  ok("K3:quoting 鈕 = 原字＋環(btnBusy)、不用 dis()(停用的「購買中…」)", /case "quoting": \{[\s\S]*?btnBusy\(b, true\); row\.appendChild\(b\);[\s\S]*?break;\n    \}/.test(fnOf(lib, "libPaintCta")) && !/case "quoting":[^}]*dis\(/.test(fnOf(lib, "libPaintCta")));

  finished = true;
  console.log(red ? `\n${red} FAIL` : "\nall pass");
  process.exit(red ? 1 : 0);
})();
