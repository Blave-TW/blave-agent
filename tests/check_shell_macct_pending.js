// 多帳戶的在途指令,每個帳戶各一格(程式稽核 ma-ui-026 P1-1、P2-1、P2-2):整支 trade.js 真的跑起來,只換掉送指令、讀狀態、確認框與時鐘。
//   P1-1  存金額在途時按暫停:回條到了不得再送 resume／restart_reconciler(雲端、本機;暫停回條先到或後到;整台暫停;選單列暫停)
//   P2-1  啟動等待中,列尾與帳戶頁首都按得到暫停
//   P2-2  A 等待中,B 照常啟動;暫停回條到了、回報未更新前不重送、鈕停用;舊回報、逾時的字
// 跑法:node tests/check_shell_macct_pending.js
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, T0 = 1_800_000_000_000;

function world(o) {
  let now = T0;
  class Clock extends Date { constructor(...x) { super(...(x.length ? x : [now])); } static now() { return now; } }
  const ids = {};
  class El {
    constructor(tag) { this.tagName = String(tag || "div").toUpperCase(); this.kids = []; this.attrs = {}; this.dataset = {}; this.style = { setProperty() {} }; this.cls = new Set(); this.hidden = false; this.disabled = false; this._t = ""; this.on = {}; this.parent = null;
      this.classList = { add: (...c) => c.forEach((x) => this.cls.add(x)), remove: (...c) => c.forEach((x) => this.cls.delete(x)), toggle: (c, v) => ((v === undefined ? !this.cls.has(c) : v) ? this.cls.add(c) : this.cls.delete(c)), contains: (c) => this.cls.has(c) }; }
    set id(v) { this._id = v; if (v) ids[v] = this; } get id() { return this._id; }
    set className(v) { this.cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach((x) => this.cls.add(x)); } get className() { return [...this.cls].join(" "); }
    set textContent(v) { this.kids = []; this._t = String(v == null ? "" : v); } get textContent() { return this._t + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }
    append(...k) { k.forEach((x) => this.appendChild(x)); } appendChild(k) { if (k && typeof k === "object") k.parent = this; this.kids.push(k); return k; }
    insertBefore(k, ref) { const i = this.kids.indexOf(ref); if (k && typeof k === "object") k.parent = this; this.kids.splice(i < 0 ? this.kids.length : i, 0, k); return k; }
    remove() { if (this.parent) this.parent.kids = this.parent.kids.filter((x) => x !== this); if (this._id && ids[this._id] === this) delete ids[this._id]; }
    get firstChild() { return this.kids[0] || null; } get isConnected() { return true; }
    setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; } removeAttribute(k) { delete this.attrs[k]; }
    addEventListener(k, f) { (this.on[k] = this.on[k] || []).push(f); } click() { (this.on.click || []).forEach((f) => f({ detail: 1, preventDefault() {}, stopPropagation() {} })); }
    all() { return this.kids.flatMap((k) => (typeof k === "string" ? [] : [k, ...k.all()])); }
    querySelectorAll() { return []; } querySelector() { return null; } closest() { return null; } contains() { return false; } focus() {}
  }
  const $ = (id) => ids[id] || (["tr-go", "tr-go-stop", "tr-go-hint", "tr-pres-continue"].includes(id) ? null : Object.assign(new El("div"), { id }));
  const boxes = [], sent = [], held = [];
  const acct = (id, x) => Object.assign({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: { ok: true } }, x || {});
  const report = Object.assign({ reported_at: T0 / 1000, can_wait_account: true, can_flatten: true, halt: {}, reconciler: { alive: true, heartbeat_at: T0 / 1000 }, venues: { binance: { credentials: true, pair: true, order: true, account: true } },
    account: { ok: true, venues: { binance: { ok: true, equity: 10 }, okx__a2: { ok: true, equity: 20 }, okx__a3: { ok: true, equity: 30 } } }, states: { a: {} }, trade_accounts: [acct("binance"), acct("okx__a2", o.a2), acct("okx__a3", o.a3)],
    config: { amounts: { a: 5 }, exchanges: { a: "binance" }, allocations: { a: { binance: 5, okx__a2: 5, okx__a3: 5 } } },
    daemon: { reconcilers: { binance: { wanted: true, running: true }, okx__a2: { wanted: true, running: o.up !== false }, okx__a3: { wanted: true, running: true } }, restart_account: true } }, o.report || {});
  const st = { alive: true, report, cloud: { kind: "running", ok: true, reported_at: T0 / 1000, server_time: T0 / 1000, fetched_at: T0 } };
  // hold(cmd):這一趟等測試放行(回條晚到)
  const api = { tradeSend: (cmd, args) => { sent.push([cmd, args]); return new Promise((res) => { const go = (r) => res(r || { ok: true, result: {} }); if (o.hold && o.hold.includes(cmd)) held.push({ cmd, args, go }); else go(o.reply && o.reply(cmd, args)); }); }, tradeStatus: async () => st };
  const stub = function () {};
  const base = { $, document: { createElement: (x) => new El(x), createDocumentFragment: () => new El("frag"), createTextNode: (x) => x, activeElement: null, addEventListener() {}, hasFocus: () => true, visibilityState: "visible", documentElement: new El("html"), querySelector: () => null, querySelectorAll: () => [] },
    window: { blave: { platform: "darwin" }, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) }, Date: Clock, t: (k, v) => k + (v ? J(v) : ""), LANG: "zh", module: undefined, exports: undefined,
    setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame() {}, localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, confirmBox: (b) => boxes.push(b), delCtx: null, delClose: () => { $("del-scrim").hidden = true; }, srSay() {}, trackEvent() {}, trackFeature() {} };
  const env = new Proxy(base, { has: (x, k) => typeof k === "string" && (k in x || !(k in globalThis)), get: (x, k) => (k === Symbol.unscopables ? undefined : k in x ? x[k] : stub), set: (x, k, v) => { x[k] = v; return true; } });
  const run = new Function("env", "with (env) { " + src + "\n; return (c) => eval(c); }")(env);
  const cloud = o.env === "cloud"; ids.__ = null; $("del-scrim").hidden = true;
  env.__api = api; env.__st = st;
  run(`__S = TR_BAGS.${cloud ? "cloud" : "local"}; TR = __S; ENV.cur = "${cloud ? "cloud" : "local"}"; __S.api = __api; __S.st = __st; __S.open = true; __S.view = "tr"; __S.tab = "over";
    envCloudKind = () => "running"; trPaint = () => {}; trPaintSet = () => {}; trPollSoon = () => {}; poPaintCfg = () => {}; trOpen = async () => {}; trKeyBad = () => false; trLoadStrategies = async () => {};`);
  const S = run("__S"), tick = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };
  const A = (id) => run("trAcctList(trReport(), (v) => v)").find((x) => x.id === id), raw = (id) => report.trade_accounts.find((x) => x.id === id);
  return { run, S, st, report, boxes, sent, held, tick, A, raw, $, ids, El, cmds: () => sent.map((x) => x[0] + (x[1].account ? ":" + x[1].account : x[1].accounts ? ":" + x[1].accounts : "")),
    adv: (ms) => { now += ms; st.cloud.fetched_at = now; st.cloud.server_time = now / 1000; }, now: () => now, row: (id) => run("trAcctTblRows(trReport())").find((x) => x.id === id),
    // 帳戶暫停:真的 trAskStop → 框的主鈕 → trAcctDo → trSend
    pause: (id, flat) => { run("trAskStop")(null, A(id)); const b = boxes[boxes.length - 1]; (flat ? b.alt : b).onOk(); },
    pauseAll: () => { run("trAskStop")(null); boxes[boxes.length - 1].onOk(); },
    saveStart: (id, cmd) => { $("del-scrim").hidden = false; return run("trSaveAcctStart")(S, { acct: Object.assign({}, A(id), { save: { a: 9 }, onSaved() {} }), cmd: cmd || "resume", how: "h", redraw: (x) => { S.__redraw = x.err; } }); },
    start: (id) => run("trSaveStart")(S, { sending: null, cmd: "resume", how: "h", acct: id, redraw: (x) => { S.__redraw = x.err; } }) };
}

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
  console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  測試本身出錯 " + e.stack); process.exit(1); });
