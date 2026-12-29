// 訪客付費買策略:電腦版那半(spec .claude/output/specs/guest-paid-strategy-journey-2026-12-14.md §3;花錢的畫面要嚴測)。真碼從原文切出來、假時鐘、假 IPC,不起 Electron、不打 api。
//   A(1) 登入後自動開到買了、這台沒裝的那支:四項判準各缺一項都不開;挑最近買的(IPC 壞 → id 最大);每支每台一次、真的開了才記;
//        讓位(登入接續、回合、輸入框有字、框開著、雲端、在途)不開也不記;上膛就先判、選完 AI 進工作頁才開;IPC 只回 id 與 purchased_at 兩欄
//        這支取代第一次對話框(設計師 12-16):開的那一刻 introTakeover(不寫 introSeen);框到了要彈時這邊還在判就等,最多一個 INTRO_SETTLE_MS,
//        等不到就退膛、照常彈框;沒候選 → 照常彈框
//   E3   開付款頁那段記 LIB.going(鈕態「前往付款頁…」),不再是「購買中…」;從報價接過來環不斷;只開一張付款頁;在途時所有入口被擋
//   C    規格列「Blave 資料」:要資料(含未標)才出,字同網頁三鍵
//   (B 登入接續停在直接付態、E1 結果句與續扣句並存的實跑在 check_shell_library_bindbuy.js ⑥)
// 跑法:node tests/check_shell_guest_paid.js
const fs = require("fs"), path = require("path"), vm = require("vm"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const read = (f) => fs.readFileSync(f, "utf8");
const lib = read(path.join(R, "library.js")), app = read(path.join(R, "app.js")), intro = read(path.join(R, "intro.js"));
const mainSrc = read(path.join(SHELL, "main.js")), pre = read(path.join(SHELL, "preload.js")), tele = read(path.join(SHELL, "telemetry.js"));
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const cutFn = (s, name) => { const i = s.search(new RegExp("(async )?function " + name + "\\(")); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = s.indexOf("{", s.indexOf(")", i)); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const PURE = lib.slice(lib.indexOf("/* ── 純邏輯("), lib.indexOf("/* ── 純邏輯到此")).replace(/^const /gm, "var ");
const STR = (() => { const sb = {}; vm.runInNewContext(read(path.join(R, "strings.js")) + "\nthis.S = STRINGS;", sb); return sb.S; })();
const tick = async (n) => { for (let i = 0; i < (n || 8); i++) await new Promise((r) => setImmediate(r)); };
const J = JSON.stringify;

(async () => {
  /* ── A(1) 純邏輯 ── */
  const P = {}; vm.createContext(P); vm.runInContext(PURE, P);
  const S = (o) => Object.assign({ id: 1, price: 600, purchased: true, is_owner: false }, o);
  const base = [S({ id: 3 }), S({ id: 9 }), S({ id: 5 })];
  ok("A1 候選:付費、買了、不是自己的、這台沒裝、這台沒自動開過", J(P.libOwnedCands(base, {}, []).map((s) => s.id)) === "[3,9,5]");
  ok("A1 四項判準各缺一項都不算候選(免費、沒買、自己的、這台已裝)",
    P.libOwnedCands([S({ price: 0 })], {}, []).length === 0 && P.libOwnedCands([S({ price: null })], {}, []).length === 0 && P.libOwnedCands([S({ purchased: false })], {}, []).length === 0
    && P.libOwnedCands([S({ is_owner: true })], {}, []).length === 0 && P.libOwnedCands([S({ id: 4 })], { 4: "btc" }, []).length === 0);
  ok("A1 這台自動開過的不再是候選;開過紀錄讀不到(null)→ 一支都不開", P.libOwnedCands(base, {}, [9]).length === 2 && !P.libOwnedCands(base, {}, [9]).some((s) => s.id === 9)
    && P.libOwnedCands(base, {}, null).length === 0 && P.libOwnedCands(null, {}, []).length === 0);
  const buys = [{ id: 3, purchased_at: "2026-12-10 01:00:00" }, { id: 5, purchased_at: "2026-12-14 09:00:00" }, { id: 9, purchased_at: "2026-11-01 00:00:00" }, { id: 77, purchased_at: "2026-12-15 00:00:00" }];
  ok("A1 挑最近買的(不在候選裡的較新那筆不算)", P.libOwnedChoose(base, buys) === 5);
  ok("A1 IPC 壞(null)、空陣列、對不上 → 候選裡 id 最大的", P.libOwnedChoose(base, null) === 9 && P.libOwnedChoose(base, []) === 9 && P.libOwnedChoose(base, [{ id: 77, purchased_at: "2026-12-15" }]) === 9
    && P.libOwnedChoose(base, [{ id: 3, purchased_at: null }]) === 9 && P.libOwnedChoose([], buys) === null);

  /* ── A(1) 實跑 libOwnedTok／libOwnedTry(真碼,假 IPC)── */
  const world = (o) => {
    o = o || {};
    const log = { opened: [], detail: [], focus: 0, track: [], loads: 0, buysCalls: 0, timers: [], takeover: [], introSyncs: 0 };
    const els = { "view-ws": { hidden: false }, "intro-scrim": { hidden: true }, lib: { hidden: false }, ta: { value: o.ta || "" } };
    const K = {
      Promise, Map, Set, Math, JSON, Object, Array, String, Number, console,
      setTimeout: (f, ms) => { log.timers.push(ms); }, log, els,
      hasToken: o.hasToken !== undefined ? o.hasToken : true, cur: o.cur !== undefined ? o.cur : "claude", planLoginBusy: false, oauthPending: false,
      INTRO: Object.assign({ done: true, b2: false, sent: false, engine: "ok", check: undefined }, o.INTRO || {}), INTRO_SETTLE_MS: 1500,
      introTakeover: (seen) => { log.takeover.push(seen); K.INTRO.b2 = true; }, introSync: () => { log.introSyncs++; },
      document: { activeElement: null },
      $: (id) => els[id] || null,
      csAnyTurn: () => !!o.turn, brModalOpen: () => !!o.modal || els["view-ws"].hidden, /* 同 browser.js:工作頁沒露出也算有框 */ envCanSwitch: () => !o.modal, libFocusFree: () => o.focusFree !== false,
      libEnv: () => o.env || "local",
      LIB: { buying: null, quoting: o.quoting || null, going: null, pending: new Map(), bbWait: null, loginGo: o.loginGo || null, ctaFocus: null, loginGoing: false, installed: {},
        data: { signedIn: true, strategies: o.list || [S({ id: 3 }), S({ id: 9 }), S({ id: 5 })] }, stale: false, ownedArm: false, ownedBusy: false, ownedTok: null, ownedPick: undefined, ownedHoldAt: null },
      libLoad: async () => { log.loads++; },
      libOpen: async () => { log.libOpen = (log.libOpen || 0) + 1; },
      libShowDetail: (id, auto) => { log.detail.push(id); log.auto = auto; }, libCtaMain: () => { const m = { cls: new Set(), on: {}, classList: { add: (c) => m.cls.add(c), remove: (c) => m.cls.delete(c) },
        addEventListener: (e, f, o) => { m.on[e] = f; m.once = !!(o && o.once); }, focus: (o) => { log.focus++; log.focusOpt = o; log.focusCls = [...m.cls]; } }; log.btn = m; return m; }, libTrack: (n) => log.track.push(n),
      window: { blave: {
        libraryInstalled: async () => Object.assign({}, o.installed || {}),
        libraryOwnedOpened: async (id) => { if (id !== undefined) log.opened.push(id); if (o.openedFail) throw new Error("x"); return (o.opened || []).slice(); },
        libraryPurchases: async () => { log.buysCalls++; if (o.buysFail) throw new Error("x"); return o.buys === undefined ? buys : o.buys; },
      } },
    };
    K.libFind = (id) => K.LIB.data.strategies.find((s) => s.id === id) || null;
    vm.createContext(K);
    vm.runInContext(PURE + "\n" + ["libInFlight", "libOwnedTok", "libOwnedOff", "libOwnedSetupWait", "libOwnedYield", "libOwnedHold", "libOwnedTry"].map((n) => cutFn(lib, n)).join("\n"), K);
    return K;
  };
  const sum = (K) => ({ detail: K.log.detail, opened: K.log.opened, track: K.log.track, focus: K.log.focus, arm: K.LIB.ownedArm, libOpen: K.log.libOpen || 0 });
  { const K = world({}); K.libOwnedTok(); await tick();
    ok("A1 登入(沒登入→登入)上膛:開最近買的那支、焦點給主鈕、這時才記這台開過、送 lib_owned_open、退膛",
      J(sum(K)) === J({ detail: [5], opened: [5], track: ["lib_owned_open"], focus: 1, arm: false, libOpen: 1 }) && K.log.auto === true, sum(K));
    K.libOwnedTok(); await tick();
    ok("A1 登入狀態沒翻轉(還是登入著,例如下架作廢清單)不再上膛、不再開", K.log.detail.length === 1, sum(K)); }
  { const K = world({}); K.libOwnedTok(); await tick(); const b = K.log.btn;
    const before = J(K.log.focusCls); b.on.blur(); 
    ok("A1 自動帶到主鈕的焦點看得到:focus 前掛 is-auto-focus、帶 focusVisible;失焦拿掉記號(只綁一次),之後滑鼠點不出圈",
      before === '["is-auto-focus"]' && K.log.focusOpt && K.log.focusOpt.focusVisible === true && b.cls.size === 0 && b.once === true, [before, K.log.focusOpt, [...b.cls]]);
    const css = read(path.join(R, "library.css"));
    ok("A1 is-auto-focus 的圈同全域 :focus-visible(2px --focus-ring、offset 2),只在 :focus 時畫、只限主鈕那一格", /^\.lib-cta \.is-auto-focus:focus \{ outline: 2px solid var\(--focus-ring\); outline-offset: 2px; \}/m.test(css)); }
  { const K = world({ opened: [5] }); K.libOwnedTok(); await tick();
    ok("A1 開過的那支不再開:換下一支最近買的", J(K.log.detail) === "[3]" && J(K.log.opened) === "[3]", sum(K)); }
  { const K = world({ opened: [3, 5, 9] }); K.libOwnedTok(); await tick();
    ok("A1 都開過 → 不開、不記、不送、退膛", J(sum(K)) === J({ detail: [], opened: [], track: [], focus: 0, arm: false, libOpen: 0 }), sum(K)); }
  { const K = world({ openedFail: true }); K.libOwnedTok(); await tick();
    ok("A1 開過紀錄讀不到 → 寧可不開", K.log.detail.length === 0 && !K.LIB.ownedArm, sum(K)); }
  { const K = world({ buysFail: true }); K.libOwnedTok(); await tick();
    ok("A1 /my/purchases IPC 失敗 → 開候選裡 id 最大的", J(K.log.detail) === "[9]", sum(K)); }
  { const K = world({ list: [S({ id: 4 })] }); K.libOwnedTok(); await tick();
    ok("A1 只有一支候選:不必問購買時間,直接開", J(K.log.detail) === "[4]" && K.log.buysCalls === 0, sum(K)); }
  { const K = world({ list: [S({ id: 4, price: 0 }), S({ id: 6, purchased: false }), S({ id: 8, is_owner: true }), S({ id: 10 })], installed: { 10: "x" } }); K.libOwnedTok(); await tick();
    ok("A1 只有免費、沒買、自己的、已裝的 → 不開、退膛", K.log.detail.length === 0 && !K.LIB.ownedArm, sum(K)); }
  { const K = world({}); K.LIB.data.signedIn = false; K.libOwnedTok(); await tick();
    ok("A1 清單是匿名的(key 被撤)→ 不開", K.log.detail.length === 0, sum(K)); }
  // 讓位:不開、不記、退膛
  const yieldCases = { loginGo: { loginGo: 7 }, turn: { turn: true }, ta: { ta: "幫我" }, modal: { modal: true }, cloud: { env: "cloud" }, inFlight: { quoting: 7 }, focus: { focusFree: false } };
  for (const [k, o] of Object.entries(yieldCases)) {
    const K = world(o); K.libOwnedTok(); await tick();
    ok("A1 讓位 " + k + ":不切到策略庫(libOpen 0 次)、不開、不記、退膛", J(sum(K)) === J({ detail: [], opened: [], track: [], focus: 0, arm: false, libOpen: 0 }), sum(K));
  }
  { const K = world({}); K.LIB.ctaFocus = 7; K.libOwnedTok(); await tick();
    ok("A1 讓位:策略庫裡按的登入在接續(ctaFocus)", K.log.detail.length === 0 && !K.LIB.ownedArm, sum(K)); }
  { const K = world({}); K.LIB.pending.set(1, {}); K.libOwnedTok(); await tick(); const a = K.log.detail.length;
    const K2 = world({}); K2.LIB.bbWait = { id: 1 }; K2.libOwnedTok(); await tick();
    ok("A1 讓位:正在裝、付款頁等結果", a === 0 && K2.log.detail.length === 0, [sum(K), sum(K2)]); }
  { const K = world({}); K.document.activeElement = K.els.ta; K.libFocusFree = () => false; K.libOwnedTok(); await tick();
    ok("A1 焦點在空的對話輸入框不算讓位(開 app 時游標本來就在那)", J(K.log.detail) === "[5]", sum(K)); }
  // 判先做、開等選完 AI 進工作頁
  { const K = world({ cur: null, INTRO: { done: false } }); K.libOwnedTok(); await tick();
    const judged = K.log.detail.length === 0 && K.LIB.ownedArm === true && K.LIB.ownedPick === 5 && K.log.opened.length === 0 && K.log.takeover.length === 0;
    K.cur = "claude"; K.els["view-ws"].hidden = true; K.libOwnedTry(); await tick();
    const waited = K.log.detail.length === 0 && K.LIB.ownedArm === true;
    const loads = K.log.loads;
    K.els["view-ws"].hidden = false; K.libOwnedTry(); await tick();
    ok("A1 還沒選 AI 就先判好(拉清單、挑好那支),工作頁露出才開;開的那一刻讓第一次對話框這次不彈(introTakeover,不寫 introSeen),不再重判",
      judged && waited && J(K.log.detail) === "[5]" && J(K.log.takeover) === "[false]" && K.INTRO.b2 === true && K.log.loads === loads, [sum(K), K.log.takeover]); }
  { const K = world({ INTRO: { done: true } }); K.libOwnedTok(); await tick();
    ok("A1 這次第一次對話框已經彈過(done):照開,不碰框", J(K.log.detail) === "[5]" && K.log.takeover.length === 0, sum(K)); }
  { const K = world({ INTRO: { done: true }, modal: true }); K.els["intro-scrim"].hidden = false; K.libOwnedTok(); await tick();
    ok("A1 第一次對話框已經開著(這邊晚到):不搶,照讓位不開不記", K.log.detail.length === 0 && !K.LIB.ownedArm && K.log.takeover.length === 0, sum(K)); }
  // libOwnedHold:框到了要彈的那一刻
  { const K = world({ INTRO: { done: false } }); let rel; K.window.blave.libraryPurchases = () => new Promise((r) => { rel = r; });
    K.libOwnedTok(); await tick();
    const h1 = K.libOwnedHold(10000), h2 = K.libOwnedHold(11000), h3 = K.libOwnedHold(11499);
    rel(buys); await tick();
    ok("A1 框要彈時這邊還在判:回剩下的毫秒(從第一次問起最多 1500);判完有候選就開、框這次不彈",
      h1 === 1500 && h2 === 500 && h3 === 1 && J(K.log.detail) === "[5]" && J(K.log.takeover) === "[false]", [h1, h2, h3, sum(K)]); }
  { const K = world({ INTRO: { done: false } }); let rel; K.window.blave.libraryPurchases = () => new Promise((r) => { rel = r; });
    K.libOwnedTok(); await tick();
    const h1 = K.libOwnedHold(10000), h2 = K.libOwnedHold(11500);
    rel(buys); await tick();
    ok("A1 等到上限(INTRO_SETTLE_MS)還沒判完:回 0(照常彈框)、退膛;之後判完也不開、不記、不碰框",
      h1 === 1500 && h2 === 0 && !K.LIB.ownedArm && K.log.detail.length === 0 && K.log.opened.length === 0 && K.log.takeover.length === 0, [h1, h2, sum(K)]); }
  { const K = world({ INTRO: { done: false }, opened: [3, 5, 9] }); let rel; K.window.blave.libraryInstalled = () => new Promise((r) => { rel = r; });
    K.libOwnedTok(); await tick();
    const h1 = K.libOwnedHold(10000), syncs = K.log.introSyncs; rel({}); await tick();
    ok("A1 框在等、這邊判出沒候選:退膛並馬上叫框再判(不等到上限),不開不記", h1 === 1500 && !K.LIB.ownedArm && K.log.introSyncs === syncs + 1 && K.log.detail.length === 0 && K.log.takeover.length === 0, [h1, K.log.introSyncs, sum(K)]); }
  { const K = world({ INTRO: { done: false } }); K.libOwnedTok(); await tick();   // 已經判好、還沒觸發開(例如剛好同一幀)
    K.LIB.ownedArm = true; K.LIB.ownedPick = 5; K.log.detail = []; K.log.takeover = []; K.INTRO.b2 = false;
    const h = K.libOwnedHold(10000); await tick();
    ok("A1 框要彈時這邊已經判好:這一下就開(同步讓框不彈),回 0", h === 0 && J(K.log.takeover) === "[false]" && K.INTRO.b2 === true && J(K.log.detail) === "[5]", [h, sum(K)]); }
  { const K = world({}); const h = K.libOwnedHold(10000);
    ok("A1 沒上膛(沒登入翻轉、這次判完了):框不等", h === 0 && K.LIB.ownedHoldAt === null); }
  { // 自己那一輪 libLoad 被新的一輪取代(回前景 libRefresh):清單還是舊的,不能當沒候選退膛;新那輪收尾再判
    const K = world({}); K.LIB.data = { signedIn: false, strategies: [] }; K.LIB.stale = true;
    K.libLoad = async () => { K.log.loads++; K.LIB.loading = true; };
    K.libOwnedTok(); await tick();
    const kept = K.log.detail.length === 0 && K.LIB.ownedArm === true;
    K.LIB.loading = false; K.LIB.stale = false; K.LIB.data = { signedIn: true, strategies: [S({ id: 4 })] }; K.libOwnedTry(); await tick();
    ok("A1 清單那一輪被取代:留膛;新清單到了才判、照開", kept && J(K.log.detail) === "[4]", sum(K)); }
  { const K = world({}); K.planLoginBusy = true; K.libOwnedTok(); await tick();
    const w = K.log.detail.length === 0 && K.LIB.ownedArm && K.log.timers.includes(1000);
    K.planLoginBusy = false; K.libOwnedTry(); await tick();
    ok("A1 登入還在路上:留膛、一秒後再判;登入完才開", w && J(K.log.detail) === "[5]", sum(K)); }
  { const K = world({ hasToken: false }); K.libOwnedTok(); await tick(); K.LIB.ownedArm = true; K.libOwnedTry(); await tick();
    ok("A1 沒登入:不上膛;膛在但登出了 → 退膛不開", K.log.detail.length === 0 && !K.LIB.ownedArm, sum(K)); }
  { // 等 IPC 的期間在策略庫按了登入(libSignIn 退膛)→ 不開
    const K = world({}); let rel; K.window.blave.libraryPurchases = () => new Promise((r) => { rel = r; });
    K.libOwnedTok(); await tick(); K.LIB.ownedArm = false; rel(buys); await tick();
    ok("A1 等購買時間的期間被退膛(策略庫裡按了登入)→ 不開、不記", K.log.detail.length === 0 && K.log.opened.length === 0, sum(K)); }
  { // 等 IPC 的期間開始打字 → 不開、退膛
    const K = world({}); let rel; K.window.blave.libraryPurchases = () => new Promise((r) => { rel = r; });
    K.libOwnedTok(); await tick(); K.els.ta.value = "x"; rel(buys); await tick();
    ok("A1 等購買時間的期間開始打字 → 不開、不記、退膛", K.log.detail.length === 0 && K.log.opened.length === 0 && !K.LIB.ownedArm, sum(K)); }
  { // 同時觸發多次只判一次
    const K = world({}); K.libOwnedTok(); K.libOwnedTry(); K.libOwnedTry(); await tick();
    ok("A1 連續觸發只開一次", J(K.log.detail) === "[5]" && J(K.log.opened) === "[5]", sum(K)); }
  { // 自動開不是用戶點的:libShowDetail 帶 auto 不記 lib_blocked;用戶點的照記
    const K = { calls: [], LIB: {}, B: {}, libBag: () => K.B, libPaint: () => {}, $: () => ({ focus: () => {}, scrollTop: 0 }), libFind: (id) => ({ id }), libCtaOf: () => ({ state: "noData", why: "no_plan" }),
      libBlockedWhy: (c) => c.why, libBlocked: (w) => K.calls.push(w) };
    vm.createContext(K); vm.runInContext(cutFn(lib, "libShowDetail"), K);
    K.libShowDetail(5, true); const a = K.calls.length; K.libShowDetail(5); 
    ok("A1 自動開(auto)不記 lib_blocked;用戶點進詳情照記;自動開那一處確實帶 auto", a === 0 && J(K.calls) === '["no_plan"]' && /libShowDetail\(id, true\);/.test(cutFn(lib, "libOwnedTry")), K.calls); }
  ok("A1 沒有送出任何訊息、沒有安裝:libOwnedTry 不呼叫 libSend／libAsk／任何購買入口",
    !/libSend|libAsk|libPurchase|libBindBuy|libPlanBuy|libBuyBox|libCardGo|csSendAway/.test(cutFn(lib, "libOwnedTry") + cutFn(lib, "libOwnedTok") + cutFn(lib, "libOwnedHold") + cutFn(lib, "libOwnedOff")));
  ok("A1 接線:libInvalidate 第一句 libOwnedTok;libLoad 收尾 libOwnedTry;libSignIn 登入成功退膛;introSync 開頭接回;框關了不再接(libOwnedAfterIntro 拿掉);app.js 開機叫 libOwnedTok",
    /function libInvalidate\(\) \{ libOwnedTok\(\);/.test(lib) && /libCtaFocusNow\(\);\n  libOwnedTry\(\);\n\}/.test(cutFn(lib, "libLoad")) && /if \(r\.ok\) \{ LIB\.ownedArm = false;/.test(cutFn(lib, "libSignIn"))
    && /^function introSync\(\) \{\n  if \(typeof libOwnedTry === "function"\) libOwnedTry\(\);/m.test(intro) && !/libOwnedAfterIntro/.test(lib + intro)
    && /if \(typeof libOwnedTok === "function"\) libOwnedTok\(\);/.test(app));

  { // intro.js introSync:要彈的那一刻先問 libOwnedHold;> 0 → introArm 等那麼久、不彈;0 → 重判一次(那邊開了 = b2)才彈
    const run = (hold, b2After) => {
      const K = { log: [], INTRO: { b2: false, check: { show: true } }, libOwnedTry: () => {}, introArm: (ms) => K.log.push("arm:" + ms), introShow: () => K.log.push("show"),
        introInputs: () => ({}), introDecide: () => (K.INTRO.b2 ? "b2" : ""), libOwnedHold: (now) => { K.log.push("hold"); if (b2After) K.INTRO.b2 = true; return hold; }, Date: { now: () => 1 } };
      vm.createContext(K); vm.runInContext(cutFn(intro, "introSync"), K); K.introSync(); return K.log.join();
    };
    const r = { wait: run(700, false), took: run(0, true), none: run(0, false) };
    ok("A1 第一次對話框:這邊還在判 → 等(introArm)不彈;這邊開了 → 不彈;這邊沒得開／逾時 → 照常彈", J(r) === J({ wait: "hold,arm:700", took: "hold", none: "hold,show" }), r); }

  { // 稽核 guest-paid P3-4:這台早就看過第一次對話框(introCheck 回 show:false)、開 app 時已登入、判完還停在連結畫面,進工作頁後才開。
    // 實跑 intro.js 的 introSync 與 introMo 回呼原文:看過時只 introUnwatch、INTRO.done 不翻 true,所以 #view-ws 露出那一刻 MutationObserver 照樣叫
    // introSync → libOwnedTry,把判好的那支開出來(焦點環 is-auto-focus 照掛)。框這次不彈(check.show false)、不碰 introTakeover 以外的東西
    const K = world({ cur: null, INTRO: { done: false, check: undefined } });
    K.els["view-ws"].hidden = true;
    let moCb = null, unwatch = 0;
    Object.assign(K, { MutationObserver: class { constructor(cb) { moCb = cb; } observe() {} disconnect() {} }, requestAnimationFrame: (f) => f(),
      introInputs: () => ({}), introDecide: () => "ipc",   /* 看過:introCheck 回 show:false,之後每次都停在 ipc 那一步、不彈 */ libOwnedHold: () => 0, introArm: () => {}, introShow: () => K.log.detail.push("show"),
      introUnwatch: () => { unwatch++; } });
    K.window.blave.introCheck = async () => ({ show: false });
    const m0 = intro.indexOf("const introMo = new MutationObserver("), mo = intro.slice(m0, intro.indexOf("\n});\n", m0) + 5);
    vm.runInContext(cutFn(intro, "introSync") + "\n" + mo.replace(/^const /, "var "), K);
    K.libOwnedTok(); await tick();
    K.introSync(); await tick();   // 開 app 那一輪:問過 introCheck(看過 → 不彈),INTRO.done 仍是 false
    const judged = K.LIB.ownedPick === 5 && K.LIB.ownedArm === true && K.log.detail.length === 0 && K.INTRO.done === false && K.INTRO.check && K.INTRO.check.show === false && unwatch === 1;
    K.cur = "claude"; K.els["view-ws"].hidden = false; moCb([]); await tick();   // 進工作頁:#view-ws 的 hidden 變了
    ok("A1 這台看過第一次對話框、開 app 時已登入、判完還在連結畫面:進工作頁(introMo → introSync)才開那支,焦點環照掛,框不彈",
      judged && J(K.log.detail) === "[5]" && J(K.log.track) === J(["lib_owned_open"]) && K.log.focus === 1 && K.log.focusCls.includes("is-auto-focus") && !K.log.detail.includes("show") && !K.LIB.ownedArm,
      [judged, sum(K), K.log.focusCls]); }

  /* ── A(1) 主行程:IPC 只回兩欄、開過紀錄 ── */
  { const M = { Number, Array, JSON, API_BASE: "https://api.test", calls: [], key: { api_key: "k", secret_key: "s" }, tok: true };
    M.loadToken = () => M.tok; M.loadDataKey = () => M.key;
    M.getJSON = async (url, h) => { M.calls.push([url, h]); return M.resp; };
    M.siteLang = () => "zh"; vm.createContext(M); vm.runInContext(cutFn(mainSrc, "libPurchaseRows") + "\n" + cutFn(mainSrc, "libraryPurchases"), M);
    M.resp = { status: 200, body: { purchases: [{ id: 5, title: "秘密", description: "d", price: 600, price_paid: 600, category: "c", purchased_at: "2026-12-14 09:00:00" }, { id: "x" }, { id: -1 }, { id: 7 }] } };
    const r = await M.libraryPurchases();
    ok("A1 主行程 /my/purchases:帶 api key、只回 id 與 purchased_at 兩欄、壞 id 丟掉", J(r) === J([{ id: 5, purchased_at: "2026-12-14 09:00:00" }, { id: 7, purchased_at: null }])
      && M.calls[0][0] === "https://api.test/openclaw/marketplace/my/purchases?lang=zh" && M.calls[0][1]["api-key"] === "k" && Object.keys(r[0]).length === 2, r);
    M.resp = { status: 403, body: {} }; const r2 = await M.libraryPurchases(); M.resp = { status: 200, body: {} }; const r3 = await M.libraryPurchases();
    M.tok = false; const n0 = M.calls.length, r4 = await M.libraryPurchases();
    M.tok = true; M.getJSON = async () => { throw new Error("net"); }; const r5 = await M.libraryPurchases();
    ok("A1 主行程:非 200、形狀不對、沒登入、網路錯 → null(沒登入不打網路)", r2 === null && r3 === null && r4 === null && r5 === null && M.calls.length === n0); }
  { const dir = fs.mkdtempSync(path.join(os.tmpdir(), "gp-owned-")), M = { Number, Array, JSON, fs, path, app: { getPath: () => dir } };
    vm.createContext(M);
    vm.runInContext(mainSrc.match(/^const libOwnedOpenedPath = [^\n]*$/m)[0].replace(/^const /, "var ") + "\n" + mainSrc.match(/^const LIB_OWNED_OPENED_MAX = [^\n]*$/m)[0].replace(/^const /, "var ") + "\n" + cutFn(mainSrc, "libraryOwnedOpened"), M);
    const a = M.libraryOwnedOpened(), b = M.libraryOwnedOpened(5), c = M.libraryOwnedOpened(5), d = M.libraryOwnedOpened("9"), e = M.libraryOwnedOpened(-1), f = M.libraryOwnedOpened(9);
    const file = path.join(dir, "library-owned-opened.json"), mode = fs.statSync(file).mode & 0o777;
    fs.writeFileSync(file, "{bad"); const g = M.libraryOwnedOpened();
    fs.writeFileSync(file, '[3,"x",-2,4.5,8]'); const h = M.libraryOwnedOpened();
    fs.rmSync(dir, { recursive: true, force: true });
    ok("A1 開過紀錄:不給 id 只讀;記一筆不重複;壞 id 不記;0600;壞檔當空、只留正整數", J([a, b, c, d, e, f]) === J([[], [5], [5], [5], [5], [5, 9]]) && mode === 0o600 && J(g) === "[]" && J(h) === "[3,8]", [a, b, c, d, e, f, g, h, mode.toString(8)]); }
  ok("A1 IPC 接線:兩支都走 handle()(只收自家頁面),拒絕回 null／[];preload 開兩支",
    /handle\("library-purchases", \(\) => libraryPurchases\(\), null\);/.test(mainSrc) && /handle\("library-owned-opened", \(_e, id\) => libraryOwnedOpened\(id\), \[\]\);/.test(mainSrc)
    && /libraryPurchases: \(\) => ipcRenderer\.invoke\("library-purchases"\),/.test(pre) && /libraryOwnedOpened: \(id\) => ipcRenderer\.invoke\("library-owned-opened", id\),/.test(pre));
  // 合進 int/023 後名單照 api 順序:pick_fix_ask → cfg_*(connect-autosave)→ lib_owned_open,它不再是最後一個;仍釘它的位置(緊接 cfg_start_nogo 與自己那行註解之後)
  ok("A1 埋點:feature_used 名單有 lib_owned_open(接在 cfg_start_nogo 後、不帶屬性),≤16 字", /"cfg_start_open", "cfg_start_left", "cfg_start_edit", "cfg_start_stuck", "cfg_start_nogo",\n[^\n]*\n    "lib_owned_open",\n/.test(tele) && "lib_owned_open".length <= 16
    && /libTrack\("lib_owned_open"\);/.test(cutFn(lib, "libOwnedTry")));

  /* ── E3 開付款頁那段:鈕態 going、環不斷、只開一張 ── */
  { const Q = {}; vm.createContext(Q); vm.runInContext(PURE, Q);
    const c0 = { running: false, env: "local", signedIn: true, dataAccess: "plan_required", why: "no_card", cloud: null, pending: null, noNew: null, buying: null, quoting: null, going: null, installedName: null, bindWait: null, bbOk: null, noCard: true, bal: 0, planMo: true, planTwd: 1440, planBlock: null };
    const s = { id: 7, price: 600, purchased: false, is_owner: false, blave_data: "required" };
    const pl = Object.assign({}, c0, { why: "no_plan" });
    ok("E3 libCta:going 是這支 → going(一般購買與一步開通兩條都是);別支或沒有 → 照舊",
      Q.libCta(s, Object.assign({}, c0, { going: 7 })).state === "going" && Q.libCta(s, Object.assign({}, pl, { going: 7 })).state === "going"
      && Q.libCta(s, Object.assign({}, c0, { going: 8 })).state === "paid" && Q.libCta(s, pl).state === "planBuy" && Q.libCta(s, Object.assign({}, c0, { buying: 7 })).state === "buying",
      [Q.libCta(s, Object.assign({}, c0, { going: 7 })).state, Q.libCta(s, Object.assign({}, pl, { going: 7 })).state]); }
  ok("E3 鈕態 going:字前環(btnBusy)＋「前往付款頁…」、aria-busy;going 只在已出環後帶進 libCta;錢包扣款段仍是「購買中…」",
    /case "going": \{ const b = btn\("btn-fill", t\("lib\.bb\.going"\)\); btnBusy\(b, true\); row\.appendChild\(b\); break; \}/.test(cutFn(lib, "libPaintCta"))
    && /if \(c\.state === "quoting" \|\| c\.state === "going"\) box\.setAttribute\("aria-busy", "true"\);/.test(cutFn(lib, "libPaintCta"))
    && /going: waitShown\("lib"\) \? LIB\.going : null/.test(cutFn(lib, "libCtaOf")) && /case "buying": row\.appendChild\(dis\(t\("lib\.buy\.busy"\)\)\); break;/.test(lib)
    && STR.zh["lib.bb.going"] === "前往付款頁…" && STR.en["lib.bb.going"] === "Opening Payment Page…" && STR.zh["lib.buy.busy"] === "購買中…");
  const WAIT = app.slice(app.indexOf("const RP_WAIT_DELAY_MS"), app.indexOf("/* ── 鈕內等待到此 ── */"));
  const mkClock = () => {
    const c = { now: 0, timers: [] };
    c.setTimeout = (fn, ms) => { const t = { at: c.now + (ms || 0), fn, live: true }; c.timers.push(t); return t; };
    c.clearTimeout = (t) => { if (t) t.live = false; };
    c.Date = { now: () => c.now };
    c.advance = async (ms) => { const end = c.now + ms; for (;;) { await new Promise((r) => setImmediate(r)); const due = c.timers.filter((t) => t.live && t.at <= end).sort((x, y) => x.at - y.at)[0]; if (!due) break; c.now = due.at; due.live = false; due.fn(); } c.now = end; for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
    return c;
  };
  for (const [qms, oms] of [[100, 50], [100, 2000], [3000, 50], [3000, 3000]]) {
    const clock = mkClock(), log = { quotes: 0, opens: 0, wallet: 0, syncs: [], boxes: 0, opts: [] };
    const K = Object.assign({ Map, Set, Promise, console, JSON, Object, Number, Math }, { setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, Date: clock.Date });
    Object.assign(K, {
      LIB: { buying: null, quoting: null, going: null, pending: new Map(), bbRes: new Map(), bbRestart: new Set(), bbWait: null }, LANG: "zh", pub: {},
      LIB_BB_WAIT_MS: 1800000, LIB_BB_POLL_MS: 3000, libBbPollSoon: () => {}, libBbTrack: (x) => log.track = x, libBpTrack: () => {}, pubLoad: async () => {},
      libCtaMain: () => null, libFocusFree: () => false, libBindBuyBox: () => log.boxes++, libBbNote: () => {}, libPlanNext: () => {}, libPlanBuy: () => {},
      window: { blave: { libraryBindBuy: (id, o) => {
        if (o && (o.confirm || o.confirmTotal)) { log.opens++; log.opts.push(o); return new Promise((res) => clock.setTimeout(() => res({ opened: true }), oms)); }
        log.quotes++; return new Promise((res) => clock.setTimeout(() => res({ status: 409, body: {} }), qms)); } } },
      libBbBox: () => ({ kind: "plain", price: 600, due: null, renew: false }),
    });
    K.libSync = () => log.syncs.push([clock.now, K.waitShown("lib"), K.LIB.quoting, K.LIB.going, K.LIB.buying]);
    vm.createContext(K);
    vm.runInContext(WAIT + "\n" + ["libInFlight", "libBindBuy", "libBindBuyGo"].map((n) => cutFn(lib, n)).join("\n"), K);
    const s = { id: 7 };
    K.libBindBuy(s, null, { direct: 600 }); await clock.advance(30); K.libBindBuy(s, null, { direct: 600 });
    const mid = []; await clock.advance(qms + 10); mid.push(K.libInFlight(), K.LIB.going, K.LIB.buying); K.libBindBuyGo(s, { kind: "plain", price: 600 }, false);
    await clock.advance(oms + 1000);
    const W = `E3 報價 ${qms}ms、開付款頁 ${oms}ms`;
    ok(`${W}:只報價一次、只開一張付款頁、沒有錢包扣款,不出框`, log.quotes === 1 && log.opens === 1 && log.boxes === 0 && log.opts[0].confirm === 600 && log.opts[0].restart === false, log);
    ok(`${W}:開付款頁在途時記 going、不是 buying,libInFlight 為真(重按與別的入口被擋)`, mid[0] === true && mid[1] === 7 && mid[2] === null, mid);
    // 鈕態:waitShown 為真的那段,每一次重畫都是 quoting 或 going 其中一個(環不斷);第一次出環在按下後 200ms
    const shown = log.syncs.filter((x) => x[1]), first = shown[0], seam = shown.every((x) => x[2] === 7 || x[3] === 7);
    const inside = log.syncs.filter((x) => x[0] > 0 && x[0] < Math.min(200, qms + oms) && x[1]);
    ok(`${W}:200ms 前不出環;出環後到付款頁開好,每次重畫都在 quoting 或 going(環不斷、不閃回原鈕)`, inside.length === 0 && seam && (qms + oms < 200 ? !first : first && first[0] === 200), log.syncs);
    const goShown = log.syncs.filter((x) => x[1] && x[3] === 7);
    if (qms + oms > 200) ok(`${W}:字換成「前往付款頁…」只在報價回來、確定要開付款頁之後`, goShown.length > 0 && goShown.every((x) => x[0] >= Math.min(qms, 200)), log.syncs);
    ok(`${W}:付款頁開好:going 清掉、進等付款結果、記 start`, K.LIB.going === null && K.LIB.bbWait && K.LIB.bbWait.id === 7 && log.track === "start" && !K.libInFlight(), [K.LIB, log.track]);
  }
  { // 報價對不上(要出框):等待正常收掉、不進 going、不開付款頁
    const clock = mkClock(), log = { opens: 0, boxes: 0 };
    const K = Object.assign({ Map, Set, Promise, console, JSON, Object, Number, Math }, { setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, Date: clock.Date });
    Object.assign(K, { LIB: { buying: null, quoting: null, going: null, pending: new Map(), bbRes: new Map(), bbRestart: new Set() }, LANG: "zh", pub: {}, pubLoad: async () => {}, libSync: () => {},
      libCtaMain: () => null, libBindBuyBox: () => log.boxes++, libBindBuyGo: () => log.opens++,
      window: { blave: { libraryBindBuy: () => new Promise((res) => clock.setTimeout(() => res({ status: 409, body: {} }), 500)) } },
      libBbBox: () => ({ kind: "plain", price: 700, due: null, renew: false }) });
    vm.createContext(K); vm.runInContext(WAIT + "\n" + ["libInFlight", "libBindBuy"].map((n) => cutFn(lib, n)).join("\n"), K);
    K.libBindBuy({ id: 7 }, null, { direct: 600 }); await clock.advance(1500);
    ok("E3 改價:出框、不開付款頁,等待收乾淨(沒有殘留的 going、鎖解開)", log.boxes === 1 && log.opens === 0 && K.LIB.going === null && !K.libInFlight() && !K.waitBusy("lib"), log); }
  ok("E3 開付款頁那段失敗(打不到、429、上一張還開著):going 收掉,錯誤照舊進結果格", /await waitEnd\("lib"\); LIB\.going = null;\n  if \(r && r\.opened\) \{/.test(cutFn(lib, "libBindBuyGo"))
    && /libBbNote\(s\.id, q2\.kind === "rate" \? "lib\.bb\.rate" : q2\.kind === "open" \? "lib\.bb\.open" : "lib\.buy\.failed"\);/.test(cutFn(lib, "libBindBuyGo")));
  ok("E3 一步開通直接付(libPlanBuy)同樣把等待接給開付款頁那段", /if \(o && o\.direct && q\.kind === "planpay" && q\.total === o\.direct\) \{ LIB\.quoting = null; libBindBuyGo\(s, q, LIB\.bbRestart\.has\(s\.id\)\); return; \}/.test(cutFn(lib, "libPlanBuy"))
    && cutFn(lib, "libPlanBuy").indexOf("libBindBuyGo(") < cutFn(lib, "libPlanBuy").indexOf('await waitEnd("lib")'));

  /* ── C 規格列 ── */
  { const P2 = {}; vm.createContext(P2); vm.runInContext(PURE, P2);
    const shows = (v) => P2.libNeeds({ blave_data: v }) !== "none";
    ok("C 判準:required 與未標(含 null、奇怪值)出,none 不出", shows("required") && shows(undefined) && shows(null) && shows("weird") && !shows("none"));
    const pd = cutFn(lib, "libPaintDetail");
    ok("C 詳情規格列:排在最高曝險之後、最後一格;標籤掛說明(同關卡 tooltip)、值寫「需要」",
      /if \(libNeeds\(s\) !== "none"\) dd\(libGateTip\(libEl\("span", "", t\("lib\.meta\.data"\)\), t\("lib\.gloss\.data"\), "lib-data-tip", true\), t\("lib\.meta\.dataNeed"\)\);/.test(pd)
      && pd.indexOf("lib.meta.data") > pd.indexOf("lib.meta.exposure") && pd.indexOf("lib.meta.data") < pd.indexOf("c3.appendChild(dl)")
      && /if \(k instanceof Node\) dt\.appendChild\(k\); else dt\.textContent = k;/.test(pd));
    { // 泡泡方向:規格列標籤在中欄左緣,泡泡要從左對齊往右長(開發版截圖靠右對齊被左緣裁掉);關卡那兩個仍靠右
      const K = { document: { createElement: (tag) => { const e = { tag, kids: [], attrs: {}, className: "", setAttribute: (k, v) => { e.attrs[k] = v; }, appendChild: (c) => e.kids.push(c), append: (...c) => e.kids.push(...c) }; return e; } } };
      vm.createContext(K); vm.runInContext(cutFn(lib, "libEl") + "\n" + cutFn(lib, "libGateTip"), K);
      const a = K.libGateTip(K.libEl("span"), "x", "a", true), b = K.libGateTip(K.libEl("span"), "x", "b");
      const css = read(path.join(R, "library.css"));
      ok("C 規格列的說明泡泡從左緣往右長(.lib-tipw.start:left 0、right auto),關卡的照舊靠右", a.className === "lib-tipw start" && b.className === "lib-tipw"
        && /^\.lib-tipw\.start \.tip \{ left: 0; right: auto; \}/m.test(css) && /^\.lib-tipw \.tip \{ left: auto; right: 0; width: max-content; \}/m.test(css)
        && !/libGateTip\([^\n]*"lib-gate-(na|rob)-tip", true\)/.test(lib), [a.className, b.className]); }
    ok("C 字:zh／en 照 spec §5.1 與設計師 en 定稿", STR.zh["lib.meta.data"] === "Blave 資料" && STR.zh["lib.meta.dataNeed"] === "需要" && STR.zh["lib.gloss.data"] === "含在 Blave Agent 方案，首次可試用。"
      && STR.en["lib.meta.data"] === "Blave data" && STR.en["lib.meta.dataNeed"] === "Required" && STR.en["lib.gloss.data"] === "Included in the Blave Agent plan. First-time users get a plan trial."); }
  ok("E2 停下那句改字(同網頁 bc_bindbuy_no_result),行為不動", STR.zh["lib.bb.expired"] === "沒收到付款結果。沒付的話不會扣款。" && STR.en["lib.bb.expired"] === "No payment result came back. If you didn't pay, nothing was charged."
    && STR.zh["lib.bb.reopen"] === "重新打開付款頁" && STR.en["lib.bb.reopen"] === "Reopen Payment Page");

  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  例外 " + (e && e.stack || e)); process.exit(1); });
