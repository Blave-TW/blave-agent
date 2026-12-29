// 多帳戶解除連接的框:部位、幣別、真錢模擬的記號、下單停了沒、平倉結果,都是要解除的那個帳戶自己的,不是原本那個帳戶或整台的。跑 trade.js 本尊(假 DOM)
// Run: node tests/check_shell_unbind_account.js
const { world, T0 } = require("./_macct_world.js");
let red = 0; const J = JSON.stringify, SEC = T0 / 1000, A = "okx", B = "binance__a2";
const eq = (name, got, want) => { const good = J(got) === J(want); if (!good) red++; console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : "\n  " + J(got) + "\n  " + J(want))); };
const on = { credentials: true, pair: true, order: true, account: true }, added = { credentials: true, pair: true, order: false, account: false };   // 加開的帳戶在真回報裡下單、讀帳兩格是 false
const pos = (o) => Object.fromEntries(Object.entries(o).map(([k, size]) => [k, { side: "long", size }]));
const HALT = (at = SEC - 60) => ({ halted: true, source: "close_then_unbind", at }), copy = (x) => (x == null ? x : JSON.parse(J(x)));
/* own = 只認自己帳本的機器(部位看各帳戶的 last_reconcile),不然看讀到的帳。a、b = 原本／加開帳戶的部位;null = 讀不到、undefined = 那一格沒帶 */
function setup(a, b, o = {}) {
  const own = o.own !== false, ida = o.a || A, idb = o.b || B, SNAP = (p) => (p == null ? p : { ts: SEC - 30, orders: [], ledger: pos(p) }), LIVE = (p, ccy) => (p == null ? { ok: false, error: { msg: "timeout" } } : { ok: true, equity: 9, currency: ccy, positions: pos(p) });
  const row = (id, p, ccy) => { const x = { id, name: "名" + id, bound: true, halt: {}, alive: true, heartbeat_at: SEC, account: copy(LIVE(p, ccy)) }; if (own && p !== undefined) x.last_reconcile = copy(SNAP(p)); return x; };
  const ca = o.ca || "USDT", cb = o.cb || "USDT", rows = [row(ida, a, ca), row(idb, b, cb)];
  const w = world({ env: o.env, hold: o.hold, reply: o.reply, report: { self_ledger: own, can_close_unbind: true, unbind_clears_book: true, close_state: o.cs || {}, txf_session: { open: true }, venues: { [ida]: on, [idb]: added }, trade_accounts: rows, last_reconcile: copy(SNAP(a)),
    account: { read_at: SEC, venues: { [ida]: LIVE(a, ca), [idb]: LIVE(b, cb) } }, config: { amounts: { s: 5 }, exchanges: { s: ida }, allocations: { s: { [ida]: 5, [idb]: 5 } } }, daemon: { reconcilers: { [ida]: { wanted: true, running: true }, [idb]: { wanted: true, running: true } } } } });
  w.run("trPaintSet = () => {}; delClose = () => { __S.closed = (__S.closed || 0) + 1; }");
  w.open = (id) => { w.run("trAcctUnbind")(null, w.A(id)); return see(w.boxes[w.boxes.length - 1]); };
  w.tk = () => { w.run("trUbTick")(); return w.S.ub ? [w.S.ub.id, w.S.ub.state] : null; };
  w.shown = () => see(w.boxes[w.boxes.length - 1]);
  // 機器寫的等待紀錄與平倉結果:都在那個帳戶自己那一列,頂層是空的
  w.mark = (id, m, lf) => { const x = w.raw(id); x.unbind_after_close = m && { venues: [id], at: SEC, ...m }; if (lf) x.last_flatten = { closed: [], unclosed: [], unconfirmed: [], left: [], started_at: SEC + 1, done_at: SEC + 5, ...lf }; };
  return w;
}
const kind = (x) => (/^macct\.ubAsk|"title":"tr\.ub\.(ask|closed)Title|^tr\.ub\.askTitle/.test(x) ? "ask" : /tr\.unbind"/.test(x) ? "x0" : /^tr\.ub\.runTitle/.test(x) ? "run" : /^tr\.ub\.fail/.test(x) ? "fail" : x);
function see(b) {
  const lines = b.lines.map((x) => (typeof x === "string" ? x : x.textContent));
  return { kind: kind(b.title), title: b.title, rows: b.lead ? b.lead.querySelectorAll(".cf-row").map((r) => r.kids[0]._t + " " + r.kids[1].textContent + (r.kids[2] ? " " + r.kids[2].textContent : "")) : null, lines, alt: b.alt ? b.alt.label : null, mark: b.markKind, box: b };
}
const brief = (x) => [x.kind, x.rows, x.lines.includes("tr.ub.unreadN"), x.alt], UNREAD = ["ask", null, true, "tr.ub.closeGo"], asks = (...rows) => ["ask", rows, false, "tr.ub.closeGo"], NONE = ["x0", null, false, null];

(async () => {
  const PA = { BTCUSDT: 480 }, PB = { SOLUSDT: 600 }, RA = asks("BTCUSDT 480USDT"), RB = asks("SOLUSDT 600USDT");
  for (const env of ["local", "cloud"]) for (const own of [true, false]) {
    const n = env + (own ? " 帳本" : " 帳上") + ":", both = (a, b, o) => { const w = setup(a, b, { env, own, ...o }); return [brief(w.open(A)), brief(w.open(B))]; };
    eq(n + "兩個都有部位,各列各的", both(PA, PB), [RA, RB]);
    eq(n + "只有原本的有:加開的說沒有部位、不列原本的", both(PA, {}), [RA, NONE]);
    eq(n + "只有加開的有:照樣問要不要先平、列它的", both({}, PB), [NONE, RB]);
    eq(n + "兩個都沒有", both({}, {}), [NONE, NONE]);
    eq(n + "加開的讀不到:說讀不到,不說沒有部位,也不列原本的(原本的有、沒有都一樣)", [both(PA, null)[1], both({}, null)[1]], [UNREAD, UNREAD]);
    eq(n + "原本的讀不到、加開的有", both(null, PB), [UNREAD, RB]);
    { const w = setup({}, PB, { env, own }); w.open(B); const a = w.A(B); w.report.trade_accounts = w.report.trade_accounts.filter((x) => x.id !== B); w.run("trAcctUnbind")(null, a); eq(n + "框開到一半帳戶從清單上不見:當讀不到", brief(w.shown()).slice(0, 3), ["ask", null, true]); }
    // 機器回「平不了」時重開的框
    for (const say of ["unsupported", "market_closed", "key_rejected"]) { const w = setup(PA, PB, { env, own, reply: (c) => ({ ok: true, result: "close_then_unbind=" + say }) }); w.open(B).box.alt.onOk(); await w.tick(); const g = w.shown(), w2 = setup({}, null, { env, own, reply: () => ({ ok: true, result: "close_then_unbind=" + say }) }); w2.open(B).box.alt.onOk(); await w2.tick(); const h = w2.shown();
      eq(n + "機器回 " + say + ":重開的框列它自己的;讀不到照講讀不到", [g.kind, g.rows, g.alt, h.kind, h.rows, h.lines.includes("tr.ub.unreadN")], ["ask", ["SOLUSDT 600USDT"], null, "ask", null, true]); }
  }
  { const w = setup({}, undefined); eq("那一列沒帶對帳快照:當讀不到", brief(w.open(B)), UNREAD);
    w.raw(B).last_reconcile = { ts: SEC, needs_baseline: true }; eq("帳本還沒建立:當讀不到", brief(w.open(B)), UNREAD);
    w.raw(B).last_reconcile = { ts: SEC, orders: [{ symbol: "SOLUSDT" }], ledger: {} }; eq("帳本是空的但那一輪有送單:當讀不到", brief(w.open(B)), UNREAD); }
  eq("機器說紀錄可能漏了一筆:看那個帳戶的,不看原本的", [brief(setup({}, {}, { cs: { [B]: "check" } }).open(B)), brief(setup({}, {}, { cs: { [A]: "check" } }).open(B))], [UNREAD, NONE]);
  { const w = setup({}, PB, { b: "capital__a2", cb: "TWD" }); w.report.txf_session = { open: false, next_open: null }; const x = w.open("capital__a2"); eq("加開的台灣期貨帳戶、舊機器休市:不給平倉", [/closedTitle/.test(x.title), x.alt], [true, null]); }
  // 解除統一、永豐、富邦會刪帳密與憑證檔(tests/check_local_accounts_add.py 量的):原本的、加開的都要講;別家不講
  for (const env of ["local", "cloud"]) { const of = (w, id) => w.open(id).lines.filter((l) => /x0Pres|sp\.ub\.x0|fb\.ub\.x0/.test(l)).join(), added = (v) => of(setup({}, {}, { env, b: v + "__a2" }), v + "__a2"), first = (v) => of(setup({}, {}, { env, a: v }), v);
    const say = { president: "tr.ub.x0Pres", sinopac: "sp.ub.x0", fubon: "fb.ub.x0", capital: "", okx: "" };
    for (const v of Object.keys(say)) eq(env + " " + v + ":加開的、原本的同一句" + (say[v] ? "" : "(都不講)"), [added(v), first(v)], [say[v], say[v]]); }
  // 幣別與記號
  { const w = setup(PA, PB, { ca: "TWD" }); eq("兩個帳戶的幣不同:金額各寫各的幣", [w.open(B).rows, w.open(A).rows], [["SOLUSDT 600USDT"], ["BTCUSDT 480TWD"]]);
    w.open(B).box.alt.onOk(); await w.tick(); eq("…平倉中的框也一樣", w.shown().rows, ["SOLUSDT 600USDT tr.ub.running"]); }
  { const w = setup(PA, PB, { a: "paper" }); eq("原本的是模擬、加開的是真錢:記號各自標", [w.open("paper").mark, w.open(B).mark], ["paper", "real"]); }

  // 失敗框的「下單停了沒」
  const fail = (o = {}) => { const w = setup(PA, PB, { env: o.env }); if (o.own) w.raw(B).halt = HALT(); if (o.other) w.raw(A).halt = HALT(); if (o.all) w.report.halt = HALT(); if (o.deaf) w.report.command_listener = { alive: false, last_poll_at: SEC - 9999 };
    w.mark(B, { request_id: "u1", held: true, why: "unclosed" }, { request_id: "u1", unclosed: [{ key: "SOLUSDT", why: "no_fill" }] }); w.tk(); if (w.run("trDeaf")(w.S.st) !== !!o.deaf) throw new Error("指令通道的樣子不對"); const x = w.open(B); return x.lines.filter((l) => /^tr\.ub\.failState/.test(l)).join(); };
  for (const env of ["local", "cloud"]) for (const deaf of [false, true]) eq(env + (deaf ? " 指令通道掛了" : "") + " 沒平成的框:它自己停、整台停 = 維持暫停;只有別的帳戶停、都沒停 = 沒有暫停", [fail({ env, deaf, own: true }), fail({ env, deaf, all: true }), fail({ env, deaf, other: true }), fail({ env, deaf })], ["tr.ub.failState", "tr.ub.failState", "tr.ub.failStateRun", "tr.ub.failStateRun"]);
  { const w = setup(PA, PB); w.mark(B, { request_id: "u1", held: true, why: "error" }); w.tk(); w.report.trade_accounts = w.report.trade_accounts.filter((x) => x.id !== B); w.run("trUbShow")(w.S); eq("清單裡沒有它:停了沒不知道,不講", w.shown().lines.filter((l) => /failState/.test(l)), []); }

  const started = () => ({ ok: true, result: "close_then_unbind=started" });
  for (const env of ["local", "cloud"]) {
    // 一個帳戶一份結果
    { const w = setup(PA, null, { env, reply: started }); w.open(A).box.alt.onOk(); await w.tick(); w.mark(A, { request_id: w.S.ub.rid, held: true, why: "unclosed" }, { request_id: w.S.ub.rid, closed: ["ETHUSDT"], unclosed: [{ key: "BTCUSDT", why: "no_fill" }] }); w.raw(A).halt = HALT(); const a = w.tk(); w.shown().box.onCancel();
      const b = brief(w.open(B)); w.shown().box.alt.onOk(); await w.tick(); w.mark(A, null); const run = w.shown(); w.mark(B, { request_id: w.S.ub.rid, held: true, why: "error" }, { request_id: w.S.ub.rid }); const st = w.tk(), f = w.shown();
      eq(env + " 原本的平過、沒解成,再平讀不到部位的加開帳戶:每個框都不列原本那個帳戶的", [a, b, run.kind, run.rows, st, f.kind, f.rows], [[A, "fail"], UNREAD, "run", [], [B, "fail"], "fail", null]); }
    // 重新平倉
    { const w = setup(PA, { SOLUSDT: 600, ETHUSDT: 300 }, { env, reply: started }), gate = () => w.run("trUbGateAcct")(w.A(B)); w.open(B).box.alt.onOk(); await w.tick(); const r1 = w.S.ub.rid; w.raw(B).halt = HALT();
      w.mark(B, { request_id: r1, held: false }); const s0 = [w.tk()[1], gate()]; w.mark(B, { request_id: r1, held: true, why: "unclosed" }, { request_id: r1, closed: ["ETHUSDT"], unclosed: [{ key: "SOLUSDT", why: "no_fill" }] }); const s1 = [w.tk()[1], gate()];
      eq(env + " 平倉中擋啟動、停住就放開", [s0, s1, w.shown().rows], [["run", true], ["fail", false], ["SOLUSDT 600USDT tr.ub.stNoFill", "ETHUSDT 300USDT tr.ub.stDone"]]);
      w.shown().box.alt.onOk(); const s2 = [w.tk()[1], gate()]; await w.tick(); const r2 = w.S.ub.rid, s3 = [w.tk()[1], gate(), w.shown().kind];
      eq(env + " 重新平倉後回報還是上一次停住的那一筆:照樣平倉中、照樣擋,認的是這一次的請求", [r1 !== r2, s2, s3, w.S.ub.rid === r2], [true, ["run", true], ["run", true, "run"], true]);
      w.mark(B, { request_id: r2, held: false, at: SEC + 9 }); const s4 = [w.tk()[1], gate()]; w.mark(B, { request_id: r2, held: true, why: "unclosed", at: SEC + 9 }, { request_id: r2, unclosed: [{ key: "SOLUSDT", why: "no_fill" }], started_at: SEC + 10, done_at: SEC + 15 }); const s5 = [w.tk()[1], gate()];
      eq(env + " …這一次也停住了才放開;上一次就平掉的那一列照樣寫已平", [s4, s5, w.shown().rows], [["run", true], ["fail", false], ["SOLUSDT 600USDT tr.ub.stNoFill", "ETHUSDT 300USDT tr.ub.stDone"]]);
      w.raw(B).halt = HALT(SEC + 100); w.run("trUbShow")(w.S); w.shown().box.alt.onOk(); await w.tick(); const r3 = w.S.ub.rid; w.mark(B, { request_id: r3, held: true, why: "unclosed", at: SEC + 110 }, { request_id: r3, unclosed: [{ key: "SOLUSDT", why: "no_fill" }], started_at: SEC + 111, done_at: SEC + 115 }); w.tk();
      eq(env + " …中間啟動過又停:上一次平掉的可能又開了,不寫已平", w.shown().rows, ["SOLUSDT 600USDT tr.ub.stNoFill", "ETHUSDT 300USDT"]); }
    { const w = setup(PA, PB, { env, reply: () => ({ ok: true, result: "close_then_unbind=" + w.say }) }); w.say = "started"; w.open(B).box.alt.onOk(); await w.tick(); w.mark(B, { request_id: w.S.ub.rid, held: true, why: "unconfirmed" }, { request_id: w.S.ub.rid, unconfirmed: ["SOLUSDT"] }); w.tk(); w.say = "unconfirmed"; w.run("trUbClose")(w.S, B, w.S.ub.rows, null, true); await w.tick();
      eq(env + " 機器說上一次還沒確認、沒有另起一次:回到上一次停住的那一筆", [w.tk(), w.shown().kind], [[B, "fail"], "fail"]); }
    // 回報說在跑
    { const w = setup(PA, PB, { env }); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); w.report.halt = HALT(); const go = () => { w.run("trPaintHead")(); const g = w.$("tr-go"); return !g || g.disabled; }, free = go();
      w.mark(B, { request_id: "web1", held: false }); const early = go(), got = w.tk(), after = go(); w.adv(3600000); if (env === "cloud" && !w.run("trHostSilent")(w.S.st)) throw new Error("主機該算沒聲音了"); const late = [w.tk(), go(), w.run("trUbGateAcct")(w.A(B)), w.run("trUbGateAcct")(w.A(A))];
      eq(env + " 別的地方按的、或重開 app:回報說加開的帳戶在平倉就擋啟動、接回那個框;回報停在那裡一小時也照擋,別的帳戶不擋", [free, early, got, after, late, w.open(B).kind], [false, true, [B, "run"], true, [[B, "run"], true, true, false], "run"]);
      w.S.ub = { id: A, rid: "u9", rows: [], state: "fail", sentAt: 0, multi: true, m: null }; eq(env + " …這邊記著的是別的帳戶停住的那一筆:整台啟動、那個帳戶自己的啟動照樣擋", [go(), w.run("trUbGateAcct")(w.A(B))], [true, true]); }
    // 頁首那顆:寫〔暫停下單〕時不因為有帳戶在平倉就停用(別的帳戶還在交易、主機沒聲音);寫〔啟動下單〕才擋
    for (const many of [false, true]) for (const [now, min, deaf, halted] of [["正常", 0], ["主機 20 分鐘沒聲音", 20], ["主機 61 分鐘沒聲音", 61], ["指令通道掛了", 0, true], ["停著", 0, false, true]]) {
      const head = (by) => { const w = setup(PA, PB, { env, reply: started }), id = many ? B : A, me = many ? w.raw(B) : w.report; if (!many) { delete w.report.trade_accounts; delete w.report.config.allocations; delete w.report.venues[B]; delete w.report.account.venues[B]; delete w.report.daemon.reconcilers[B]; }
        w.report.can_flatten = true; if (halted) w.report.halt = HALT(); if (deaf) w.report.command_listener = { alive: false }; if (by === "rep") me.unbind_after_close = { venues: [id], request_id: "x", held: false, at: SEC }; if (by === "app") w.S.ub = { id, rid: "x", rows: [], state: "run", sentAt: w.now(), m: null, multi: many };
        w.adv(min * 60e3); w.S.tab = "pos"; w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); w.run("trPaintHead")(); const g = w.$("tr-act").kids.find((x) => x.id === "tr-go"), n = w.boxes.length; if (!g) return null; if (!g.disabled) w.run("trGoClick")(g); return [g.textContent, !!g.disabled, g.title || "", w.boxes.length > n ? w.boxes[n].title : null]; };
      const free = head(), off = env === "local" && deaf;   // 這台電腦的指令通道斷線:有沒有在平倉都送不出暫停,照舊停用、講的是通道
      eq(env + (many ? " 兩個帳戶" : " 一個帳戶") + "、" + now + ":" + (halted ? "平倉中不給啟動" : "平倉中〔暫停下單〕照樣按得下去"), [free && free.slice(0, 2), head("rep"), head("app")], many && !min && !deaf && !halted ? [null, null, null] : halted ? [["tr.start", false], ["tr.start", true, "tr.ub.runLine", null], ["tr.start", true, "tr.ub.runLine", null]] : [["tr.stop", !!off], free, free]);
      if (!halted && free) eq(env + (many ? " 兩個帳戶" : " 一個帳戶") + "、" + now + " …按下去開的是暫停框", free[3], off ? null : many ? "macct.stopAllTitle" : "tr.stop"); }
    // 重新平倉之後讀不到設定、也沒看到這一次的紀錄:照期限收,不一直停在平倉中;看過這一次的紀錄就等
    for (const seen of [false, true]) { const w = setup(PA, PB, { env, reply: started }); w.open(B).box.alt.onOk(); await w.tick(); const r1 = w.S.ub.rid; w.mark(B, { request_id: r1, held: true, why: "error" }, { request_id: r1 }); w.tk(); w.shown().box.alt.onOk(); await w.tick(); const r2 = w.S.ub.rid; if (seen) { w.mark(B, { request_id: r2, held: false, at: SEC + 9 }); w.tk(); }
      w.report.venues = {}; w.report.venues_unread = true; w.report.trade_accounts = null; const lim = env === "cloud" ? 90000 : 20000; w.adv(lim - 1000); const a = w.tk(); w.adv(2000); const b = w.tk(); eq(env + " 重新平倉後讀不到設定" + (seen ? "、看過這一次的紀錄:繼續等" : "、沒看過這一次的紀錄:滿 " + lim / 1000 + " 秒就不再寫平倉中"), [r1 !== r2, a, b], [true, [B, "run"], [B, seen ? "run" : "fail"]]); }
    // 一個在解除,對另一個按解除:先擋,原因寫在那一列(機器一次只解一個)
    { const w = setup(PA, null, { env, reply: started }), WHY = 'macct.rej.unbindBusy{"name":"名okx"}'; w.run("trSetTab = (k) => { TR.tab = k; }"); w.S.tab = "set";
      const row = (id) => { const li = w.run("trAcctRows")(w.report).kids[0].kids.find((x) => x.dataset.acct === id), b = li.querySelectorAll(".pf-act").find((x) => x.id === "macct-ub-" + id); return [b.getAttribute("aria-disabled") === "true", b.title || "", li.querySelectorAll(".macct-err").map((x) => x.textContent)]; };
      const press = (id) => { const n = w.boxes.length; w.run("trAcctUnbind")(null, w.A(id)); return w.boxes.length > n ? w.shown().kind : null; }, sig = () => w.run("trAcctRowsSig")(w.report);
      const free = row(B), s0 = sig(); w.open(A).box.alt.onOk(); await w.tick(); const r1 = w.S.ub.rid; w.mark(A, { request_id: r1, held: false }); w.tk(); w.shown().box.onCancel(); const s1 = sig(), dim = row(B), got = press(B), s2 = sig(), told = row(B);
      eq(env + " 原本的在平倉中、對連接失敗的加開帳戶按解除連接:不開框、講是誰還在解除,在解的那一筆不動", [free, dim, got, told, w.S.ub.id, w.S.ub.rid === r1], [[false, "", []], [true, WHY, []], null, [true, WHY, [WHY]], A, true]);
      eq(env + " …那一列跟著重畫;灰字不是紅字", [s0 !== s1, s1 !== s2, w.run("trAcctRows")(w.report).kids[0].querySelectorAll(".macct-err").map((x) => x.className)], [true, true, ["pf-note macct-err"]]);
      w.mark(A, { request_id: r1, held: true, why: "unclosed" }, { request_id: r1, unclosed: [{ key: "BTCUSDT", why: "no_fill" }] }); w.tk(); eq(env + " …它停住了:另一個的鈕放開、那句收掉,框問它自己的", [row(B), press(B), w.shown().lines.includes("tr.ub.unreadN")], [[false, "", []], "ask", true]);
      w.S.ub = null; w.mark(A, { request_id: "web1", held: false }); const web = [row(B)[2].length, press(B), row(B)[2].length]; w.mark(A, null); const off = row(B)[0]; w.S.ubKeep = { id: A, at: w.now() }; w.S.tab = "over"; const direct = [press(B), row(B)[0], w.S.tab]; w.S.ubKeep = null; w.S.ub = { id: "okx__a9", state: "run", rows: [], sentAt: w.now() };
      eq(env + " …別處按的、直接解除還在途也擋;從別的分頁按就帶到設定;在解的不在清單裡就不點名", [web, off, direct, press(B), row(B)[1]], [[0, null, 1], false, [null, true, "set"], null, "macct.rej.unbindBusyAny"]); }
    { const w = setup(PA, PB, { env, hold: ["close_then_unbind"] }); const x = w.open(B); w.mark(A, { request_id: "web1", held: false }); w.tk(); x.box.alt.onOk(); await w.tick(); w.held[0].go({ ok: true, result: "close_then_unbind=market_closed" }); await w.tick(); const g = w.shown(); eq(env + " 框先開著、別的帳戶才開始解除,機器回平不了:照樣換成不給平倉的那個框,不停在平倉中", [g.kind, g.rows, g.alt, w.tk()], ["ask", ["SOLUSDT 600USDT"], null, [A, "run"]]); }
    // 正在解除的那一列自己
    for (const [a, b, id] of [[A, B, A], [A, B, B], ["hyperliquid", B, "hyperliquid"], [A, "hyperliquid__a2", "hyperliquid__a2"], [A, "sinopac__a2", "sinopac__a2"]]) {
      const w = setup(PA, PB, { env, a, b, reply: started }); w.run("trAcctCanRekey = () => true; trTwRekeyOk = () => true; trAcctExit = () => 'rekey'; trAcctStateHere = () => 'auto'");
      const row = () => { const li = w.run("trAcctRows")(w.report).kids[0].kids.find((x) => x.dataset.acct === id), g = (p) => li.querySelectorAll(".pf-act").find((x) => x.id === p + id); return { u: g("macct-ub-"), k: g("macct-rk-") }; };
      const say = () => { const { u, k } = row(); return [u.textContent, u.getAttribute("aria-disabled") === "true", !!u.disabled, u.title || "", !!k.disabled]; }, sig = () => w.run("trAcctRowsSig")(w.report), other = w.report.trade_accounts.find((x) => x.id !== id).id;
      const FREE = ["tr.unbind", false, false, "", false], CLOSE = ["tr.ub.runningBtn", true, false, "tr.ub.runLine", true], s0 = sig(), v0 = say(); w.open(id).box.alt.onOk(); await w.tick(); const rid = w.S.ub.rid, v1 = say(), s1 = sig(); w.mark(id, { request_id: rid, held: false }); w.tk(); const v2 = say();
      w.shown().box.onCancel(); const c = w.boxes.length; row().u.click(); const still = w.boxes.length === c; w.mark(id, { request_id: rid, held: true, why: "error" }, { request_id: rid }); w.tk(); const v3 = say(), s3 = sig();
      eq(env + " " + id + " 平倉後解除的那一列:寫平倉中、點了不動作、換金鑰停用;停住就變回來", [v0, v1, v2, still, v3, s0 !== s1, s1 !== s3], [FREE, CLOSE, CLOSE, true, FREE, true, true]);
      w.S.ub = null; w.mark(id, { request_id: "web1", held: false }); const web = say(), sw = sig(); w.mark(id, null); const s4 = sig(); w.S.ubKeep = { id, at: w.now() }; const v5 = say(), s5 = sig(), d = w.boxes.length; row().u.click(); const quiet = w.boxes.length === d; w.S.ubKeep = { id: other, at: w.now() }; const v6 = say()[4]; w.S.ubKeep = null;
      eq(env + " " + id + " 別處按的一樣;直接解除寫解除中;別的帳戶在解除不停用這一列的換金鑰", [web, v5, quiet, v6, [s4 !== s5, sw !== s5], say()], [CLOSE, ["tr.unbinding", true, false, "", true], true, false, [true, true], FREE]); }
    // 直接解除:回報裡沒有它了就收掉記號,接回同一家的新列是一般的〔解除連接〕;還在、讀不到設定時留著
    for (const many of [true, false]) { const w = setup(PA, PB, { env, reply: () => ({ ok: true, result: "credentials_remove=3" }) }), rows = w.report.trade_accounts, vs = w.report.venues; w.run("trAcctStateHere = () => 'auto'"); const say = () => w.run("trAcctRows")(w.report).kids[0].kids.find((x) => x.dataset.acct === A).querySelectorAll(".pf-act").find((x) => x.id === "macct-ub-" + A).textContent;
      w.run("trUbKeep")(w.S, A); await w.tick(); w.tk(); const v0 = say(); w.report.venues = {}; w.report.trade_accounts = []; w.report.venues_unread = true; w.tk(); const kept = !!w.S.ubKeep; w.report.venues_unread = false; w.report.venues = { [B]: added }; if (many) w.report.trade_accounts = [rows[1]]; else delete w.report.trade_accounts; w.tk(); const left = w.S.ubKeep; w.report.venues = vs; w.report.trade_accounts = rows; w.adv(60e3); w.tk();
      eq(env + (many ? "" : "(回報沒帶帳戶清單)") + " 直接解除成功、一分鐘後接回同一家:新列不寫解除中", [v0, kept, left, say()], ["tr.unbinding", true, null, "tr.unbind"]); }
    { const w = setup(PA, PB, { env, hold: ["credentials_remove"] }); w.S.seen = []; w.run("trAcctStateHere = () => 'auto'; trPaintSet = () => { __S.seen.push(trPoUnbinding('" + A + "')); }"); w.run("trUbKeep")(w.S, A); await w.tick(); const mid = w.S.seen.slice(); w.held[0].go({ ok: false, error: "x" }); await w.tick(); eq(env + " 直接解除一按下去那一列就寫解除中,不等下一輪;沒成就變回來", [mid, w.S.seen.pop()], [[true], false]); }
    // 一直沒等到回報跟上:時間到那一列要重畫(清單只剩它一個時,沒有別列跟著變)
    { const w = setup(PA, PB, { env }); w.report.trade_accounts = w.report.trade_accounts.filter((x) => x.id === B); const sig = () => w.run("trAcctRowsSig")(w.report); w.S.ubKeep = { id: B, at: w.now() }; const on1 = [w.run("trPoUnbinding")(B), sig()]; w.adv(w.run("TR_CONFIRM_CLOUD_MS") + 1000); const off1 = [w.run("trPoUnbinding")(B), sig()];
      eq(env + " 直接解除滿時限:記號失效,那一列跟著重畫", [on1[0], off1[0], on1[1] !== off1[1]], [true, false, true]); }
    // 帳戶表與頁首那顆換金鑰;關框後焦點回那一列的鈕
    { const w = setup(PA, PB, { env, reply: started }); w.run("trAcctActNow = () => 'rekey'; trScopeLayer = () => true; trAcctCanRekey = () => true"); const at = (id) => { const b = w.$("x-" + id); w.run("trAcctBtnGate")(b, w.A(id), "rekey"); return [w.row(id).ub, b.getAttribute("aria-disabled")]; }, v0 = at(B); w.open(B).box.alt.onOk(); await w.tick(); let hit = null; w.$("macct-ub-" + B).focus = () => { hit = B; }; w.run("$ = ((f) => (id) => (id === 'tr-unbind' ? null : f(id)))($)"); w.shown().box.opener.focus();
      eq(env + " 帳戶表與頁首的換金鑰也停用,別的帳戶照常;關框後焦點回那一列", [v0, at(B), at(A), hit], [[false, "false"], [true, "true"], [false, "false"], B]); }
    // 框先開著,別的帳戶才開始解除:照送,機器自己擋
    for (const say of ["error", "keep"]) { const w = setup(PA, null, { env, hold: ["close_then_unbind", "credentials_remove"] }); const x = w.open(B); w.mark(A, { request_id: "web1", held: false }); w.tk(); w.raw(A).last_reconcile.ledger = {};   // 帳上已經平掉了:清單只剩接回時記著的那一份
      if (say === "keep") { x.box.onOk(); await w.tick(); eq(env + " 框先開著,直接解除加開的:原本那一筆還在平倉中,清單也還在", [w.tk(), w.open(A).rows], [[A, "run"], ["BTCUSDT 480USDT tr.ub.running"]]); continue; }
      x.box.alt.onOk(); await w.tick(); w.held[0].go({ ok: false, error: "UNBIND_BUSY: " + A + " is being removed — one at a time" }); await w.tick(); const back = w.tk(), box = w.open(A);
      eq(env + " …機器說一次只能解一個:還是原本那一筆,清單也還在", [back, w.S.ub.rid, box.kind, box.rows], [[A, "run"], "web1", "run", ["BTCUSDT 480USDT tr.ub.running"]]); }
  }
  // 解除完成、框沒開著:不把焦點搶走
  { const w = setup(PA, PB); let hit = 0; w.$("tr-nav").focus = () => { hit++; }; w.mark(B, { request_id: "web1", held: false }); w.tk(); delete w.report.venues[B]; w.report.trade_accounts.pop(); eq("別處解除的帳戶完成了:收掉那一筆,不搶焦點", [w.tk(), hit], [null, 0]); }
  // 事件列的策略名稱
  { const w = setup(PA, PB), names = []; w.run("trOvEvents = () => { __S.names.push(trEvStrat('s').text); return trEl('div'); }"); w.S.names = names; w.S.ov.curve = {}; w.S.ov.at = T0; w.run("trPaintOver")(); w.S.list = [{ name: "s", displayName: "趨勢" }]; w.run("trPaintOver")(); w.run("trPaintOver")(); eq("策略清單到了,事件列馬上換成策略名稱(不等下一輪),內容沒變不重畫", names, ["s", "趨勢"]); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + e.stack); process.exit(1); });
