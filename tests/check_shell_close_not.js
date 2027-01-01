// 「更新前按的平倉沒有送出」什麼時候收掉(設計 win-boot-update-2026-12-25 §4.1):
//   main.js 記哪個帳戶、哪些指令收得掉;trade.js 連三次新讀帳都沒有 Blave 的部位才收、〔知道了〕、畫在哪。都是原文切出來跑,不開 Electron。
// 跑法:node tests/check_shell_close_not.js
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), read = (f) => fs.readFileSync(path.join(SHELL, f), "utf8"), main = read("main.js"), tr = read("renderer/trade.js");
let red = 0, finished = false; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
process.on("exit", () => { if (!finished) { console.log("FAIL  測試沒跑完"); process.exitCode = 1; } });
const J = JSON.stringify, flush = () => new Promise((r) => setTimeout(r, 0));
const cut = (head) => { const i = tr.indexOf("\n" + head) + 1; if (!i) throw new Error("找不到 " + head); const e = tr.indexOf("\n", i); return /\}\s*(\/\/.*)?$/.test(tr.slice(i, e)) && tr.slice(i, e).includes("{") && !/\{\s*(\/\/.*)?$/.test(tr.slice(i, e)) ? tr.slice(i, e) : tr.slice(i, tr.indexOf("\n}\n", i) + 2); };

// ── main.js:記與清 ──
const SEG = main.slice(main.indexOf("let _closeNot = null;"), main.indexOf("// 有交易指令還沒做完:"));
const ACT = /onAct: (\(_cmd, args\) => \{[^\n]*\}),\n/.exec(main)[1], REFUSED = /onCloseRefused: (\(_cmd, args\) => closeNotAdd\(args\)),\n/.exec(main)[1];
const ACCT_ID_RE = new Function("return " + /const ACCT_ID_RE = (\/.*?\/),/.exec(read("daemon.js"))[1])();
const ONE = { report: {} }, TWO = { report: { trade_accounts: [{ id: "okx" }, { id: "okx__a2" }] } };
function mk(disk, host) {
  const c = { full: false, unread: null, later: [], writes: 0 };
  const api = new Function("require", "fs", "uiPrefsPath", "uiPrefsPatch", "_tradeHost", "c", "setTimeout", "let _notice = null, heldClose = false; const restarting = null;\n" + SEG
    + "\nreturn { get: closeNotGet, ack: closeNotAck, refused: " + REFUSED + ", act: (cmd, args, undelivered) => { const sent = (" + ACT + ")(cmd, args); if (!undelivered) sent(); return sent; } };")(() => ({ ACCT_ID_RE }), { readFileSync: () => { if (c.unread) throw Object.assign(new Error(c.unread), { code: c.unread }); return J(disk); } }, () => "ui-prefs.json", (x) => { if (c.full) throw new Error("ENOSPC"); c.writes++; Object.assign(disk, x); }, host === null ? null : { status: () => host }, c, (f) => c.later.push(f));
  return Object.assign(c, api, { ids: () => api.get().map((x) => x.acct) });
}
{ const d = {}, m = mk(d, TWO); m.refused("close_all", { account: "okx" }); const a = m.ids(); m.refused("close_all", { account: "okx" }); const once = m.ids(); m.refused("close_all", { account: "okx__a2" });
  t("記的是哪個帳戶、什麼時候;同一個帳戶再被拒不重複", J(a) === '["okx"]' && J(once) === '["okx"]' && J(m.ids()) === '["okx","okx__a2"]' && Date.now() - d.closeNot[0].at < 5000, d);
  m.act("resume", { accounts: ["okx__a2"] }); t("啟動另一個帳戶:只收它自己的,原本那個留著", J(m.ids()) === '["okx"]', m.ids());
  m.act("close_all", {}); t("…整台的指令收得掉", !m.ids().length && d.closeNot === null, d); }
for (const [cmd, args] of [["close_all", { account: "okx" }], ["resume", { accounts: ["okx"] }], ["close_then_unbind", { env: ["OKX_API_KEY", "OKX_SECRET_KEY"] }], ["close_then_unbind", { env: ["OKX_API_KEY"], account: "okx" }], ["resume_wait", {}]]) {
  const m = mk({ closeNot: [{ acct: "okx", at: 1 }, { acct: "bybit", at: 1 }] }, { report: { trade_accounts: [{ id: "okx" }, { id: "bybit" }] } }); m.act(cmd, args);
  t("對那個帳戶(或整台)的指令送到了就收:" + cmd + " " + J(args), J(m.ids()) === (cmd === "resume_wait" ? "[]" : '["bybit"]'), m.ids()); }
{ const m = mk({}, TWO); m.refused("close_all", {}); m.act("resume", { accounts: ["okx"] }); const kept = m.ids(); m.act("close_all", {});
  t("按的是整台平倉:只啟動一個帳戶收不掉,整台的才收", J(kept) === "[null]" && !m.ids().length, kept); }
{ const m = mk({}, ONE); m.refused("close_then_unbind", { env: ["OKX_API_KEY"] }); const a = m.ids(); m.act("close_then_unbind", { env: ["OKX_API_KEY"] }); t("只有一個帳戶的機器:一律算整台", J(a) === "[null]" && !m.ids().length, a); }
{ const m = mk({ closeNot: [{ acct: "okx", at: 1 }] }, TWO), sent = m.act("close_all", { account: "okx" }, true), kept = m.ids().length; sent();
  t("再按一次平倉但確定沒送到:記號留著;送到了才清", kept === 1 && !m.ids().length); }
t("暫停不收這句(部位還在):daemon.js 的暫停不經過 onAct", /if \(cmd === "halt"\) return deliver\(cmd, args, opts\);/.test(read("daemon.js")));
{ const host = { report: { trade_accounts: [{ id: "okx" }, { id: "bybit" }] } }, m = mk({ closeNot: [{ acct: "okx", at: 1 }, { acct: "bybit", at: 1 }] }, host), sent = m.act("close_then_unbind", { account: "okx" }, true); host.report = { trade_accounts: [{ id: "bybit" }] }; sent();
  t("平倉後解除、回覆時那個帳戶已經不在回報裡:只收它自己的", J(m.ids()) === '["bybit"]', m.ids()); }
{ const m = mk({ closeNot: [{ acct: "okx", at: 1 }] }, TWO); m.unread = "EBUSY"; const first = m.get(); m.ack(["okx"]); m.act("close_all", {}); m.unread = null; const a = m.ids(); m.unread = "EBUSY"; const kept = m.ids(); m.unread = "ENOENT"; const none = m.get(), n = m.writes; m.unread = "EBUSY"; m.act("close_all", {}); const wrote = m.writes !== n;
  t("…讀不到時不寫檔(會拿空的當底,整份設定不見)", !wrote);
  const x = mk({}, TWO); x.unread = "EBUSY"; x.refused("close_all", { account: "okx" }); const w0 = x.writes; x.unread = null; x.later.shift()(); const got = x.ids(), y = mk({}, TWO); y.unread = "EBUSY"; y.refused("close_all", {}); let n2 = 0; while (y.later.length && n2 < 20) { y.later.shift()(); n2++; }
  t("…平倉沒收那一刻讀不到:隔一下再記,試幾次就停", w0 === 0 && J(got) === '["okx"]' && n2 === 4 && y.writes === 0, [w0, got, n2]);
  t("設定檔一時讀不到:沒讀到過回 null、讀到過回上一次的,不當成已經收掉;檔案不存在才是沒有", first === null && J(a) === '["okx"]' && J(kept) === '["okx"]' && J(none) === "[]", [first, a, kept, none]); }
{ const m = mk({ closeNot: true }, TWO), old = m.get(); m.act("close_all", { account: "okx" }); const kept = m.ids().length; m.ack([null]);
  t("舊格式(true)當成整台;〔知道了〕收得掉", J(old) === '[{"acct":null,"at":0}]' && kept === 1 && !m.ids().length); }
{ const m = mk({ closeNot: [{ acct: "../x", at: 1 }, null, 5, { acct: "okx", at: 1 }] }, TWO), a = m.ids(); m.ack("okx"); m.full = true; let threw = false; try { m.refused("close_all", {}); m.act("close_all", {}); } catch (_) { threw = true; }
  t("改壞的檔只留認得的;畫面傳來的不是清單就不動;寫不進去不拋", J(a) === '["okx"]' && J(m.ids()) === '["okx"]' && !threw); }
{ const d = {}, m = mk(d, null); m.act("close_all", {}); t("沒有那句時按什麼都不寫檔", !("closeNot" in d)); }

// ── trade.js:讀帳那條與畫面 ──
class El { constructor(tag) { this.tag = tag; this.kids = []; this.dataset = {}; this.hidden = false; this.on = {}; this._t = ""; } get textContent() { return this._t + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); } set textContent(v) { this._t = String(v); this.kids = []; } append(...c) { this.kids.push(...c); } get lastChild() { return this.kids[this.kids.length - 1]; } get firstChild() { const me = this; return { set data(v) { me._t = String(v); } }; } addEventListener(e, f) { this.on[e] = f; } focus() { El.at = this.id; } }
function page(list, rep) {
  const E = {}, $ = (id) => E[id] || (E[id] = Object.assign(new El("p"), { id })), said = [], acks = [], main = { list };
  const L = { env: "local", scope: null, alertText: "", alertSrc: null, st: { report: rep }, closeNot: list.slice() }, bags = { local: L, cloud: { alertText: "", alertSrc: null } };
  const ctx = { $, TR: L, TR_BAGS: bags, ENV: { cur: "local" }, LANG: "zh", t: (k, v) => (v ? k + "|" + v.accts + "|" : k), trVenueLabel: (v) => ({ okx: "OKX", bybit: "Bybit" })[v] || v, srSay: (x) => said.push(x), trStopUnx: (_p, x) => x, trPaintHead() {}, setTimeout: () => 0, trEl: (tag, cls, x) => Object.assign(new El(tag), { className: cls, _t: x || "" }), PAPER: "paper", SINOPAC_LOCAL_ON: true, FUBON_LOCAL_ON: true, trParkAcct: () => "", trParkEnds: () => false,
    window: { blave: { tradeCloseNot: async () => main.list, tradeCloseNotAck: async (x) => { acks.push(x); main.list = main.list.filter((y) => !x.includes(y.acct)); return main.list; } } } };
  const names = ["trAlert(", "trAlertShow(", "trCloseNotRows(", "trCloseNotSay(", "trCloseNotAck(", "trCloseNotFlat(", "trCloseNotTick(", "trVenueIds(", "trLiveEntry(", "trHaltUnexplained(", "trHaltPark(", "trNoUnconfirmed(", "trReleaseRows(", "trCanonSym(", "trSigned(", "trTwBroker(", "trCapitalCanon(", "trTxfSpec(", "trAcctVenue(", "trMs(", "trMulti(", "trAcctList(", "trAcctNameClean(", "trAcctFillNames(", "trAcctSeq("];
  const consts = ["TR_ACCT_SCOPED_RE", "TR_CLOSE_NOT_READS", "TR_CAPITAL_PREFIX", "TR_TWFUT_RE", "TR_TXF_SPECS", "TR_ACCT_ID_RE"].map((n) => new RegExp("^const " + n + " = [^\\n]*", "m").exec(tr)[0]);
  const api = new Function("ctx", "with (ctx) { " + consts.join("\n") + "\n" + names.map((n) => cut("function " + n)).join("\n") + "\nreturn { tick: trCloseNotTick, flat: trCloseNotFlat, show: trAlertShow, alert: trAlert }; }")(ctx);
  api.show(); let at = Math.floor(Date.now() / 1000) + 60;
  const p = { L, bags, ctx, $, said, acks, main, api, shown: () => (!$("tr-alert").hidden && $("tr-alert").textContent.startsWith("tr.updatedCloseNot")), btn: () => $("tr-alert").kids.find((k) => typeof k !== "string"),
    poll: async () => { if (L.closeNot.length) api.tick(L); await flush(); }, read: async (f, step = 60) => { at += step; f(L.st.report); L.st.report.account.read_at = at; await p.poll(); await p.poll(); return p.shown(); } };
  return p;
}
const V = { credentials: true, pair: true, order: true, account: true }, POS = (o) => ({ ok: true, positions: Object.fromEntries(Object.entries(o).map(([k, v]) => [k, { side: v < 0 ? "short" : "long", size: Math.abs(v) }])) });
const one = (x = {}) => ({ self_ledger: true, venues: { okx: V }, halt: { halted: false }, order_errors: [], account: { read_at: 1, venues: { okx: POS({ BTCUSDT: 100 }) } }, last_reconcile: { ts: 1, orders: [], ledger: { "BTC-USDT": { side: "long", size: 100, qty: 0.001 } } }, ...x });
const set = (o) => (r) => { r.account.venues.okx = o; }, NONE = set(POS({})), HAS = set(POS({ BTCUSDT: 100 })), FAIL = set({ ok: false, positions: null, error: { stage: "get_positions" } });
(async () => {
  { const p = page([{ acct: null, at: 1 }], one()), b = p.btn();
    t("開 app 就畫在頁首自己一行、後面接〔知道了〕(熱區 44);還沒有狀態之前不念", p.shown() && !p.said.length && !!b && b.textContent === "src.gotIt" && b.className === "btn-quiet hit44sq", p.$("tr-alert").textContent);
    await p.poll(); const said = p.said.join(), same = p.btn() === b; b.on.click(); await flush();
    t("…輪詢不重畫那顆鈕、只念一次;按了就收、記號清掉、焦點回標題、不出別的字", same && !p.shown() && p.$("tr-alert").textContent === "" && J(p.acks) === "[[null]]" && El.at === "tr-h" && !p.main.list.length && said === "tr.updatedCloseNot" && p.said.length === 1); }
  { const p = page([{ acct: null, at: 1 }], one()), a = [await p.read(NONE), await p.read(NONE), await p.read(HAS), await p.read(NONE), await p.read(NONE)];
    t("讀到兩次 0、第三次又有:留著,重新數", a.every(Boolean) && !p.acks.length, a); t("連續三次 0:收,記號清掉", (await p.read(NONE)) === false && J(p.acks) === "[[null]]"); }
  { const p = page([{ acct: null, at: 1 }], one()); await p.read(NONE); await p.read(NONE); await p.read(FAIL); const a = p.shown(); await p.read(NONE); await p.read(NONE); const b = p.shown(); await p.read(NONE);
    t("讀失敗夾在中間:不算一次,也不算連續", a && b && !p.shown()); }
  { const p = page([{ acct: null, at: 1 }], one()); await p.read(NONE); for (let i = 0; i < 9; i++) await p.poll(); const b = p.shown(); p.L.st.report.account.read_at = 5; for (let i = 0; i < 9; i++) await p.poll();
    t("同一次讀帳輪詢很多遍只算一次;重開之前的讀帳不算", b && p.shown()); }
  { const p = page([{ acct: null, at: 1 }], one()), mine = set(POS({ ETHUSDT: 50 })); await p.read(mine); await p.read(mine); t("只剩用戶自己在別的標的的部位:收", (await p.read(mine)) === false); }
  for (const [why, x] of [["部位對不上", { halt: { halted: true, unexplained: [{ park_id: "a" }] } }], ["有單子結果不明", { order_errors: [{ kind: "order_unconfirmed", park_id: "a" }] }], ["沒有 Blave 的紀錄", { last_reconcile: null }], ["紀錄是空的但那一輪有送單", { last_reconcile: { ts: 1, orders: [{}], ledger: {} } }], ["機器說可能漏了一筆成交", { last_reconcile: { ts: 1, orders: [], ledger: {} }, close_state: { okx: "check" } }], ["紀錄裡有現貨", { last_reconcile: { ts: 1, orders: [], ledger: { "BTCUSDT@spot": { side: "long", size: 5 } } } }]]) {
    const p = page([{ acct: null, at: 1 }], one(x)); for (let i = 0; i < 4; i++) await p.read(NONE); t("判不出來就不收:" + why, p.shown()); }
  // 紀錄裡有別的部位,但漏了一個:BTC 平掉了、ETH 還在
  for (const [why, x] of [["那一輪又買了 ETH,紀錄還沒重寫", { last_reconcile: { ts: 1, orders: [{ symbol: "ETHUSDT" }], ledger: { BTCUSDT: { side: "long", size: 9, qty: 1 } } } }], ["ETH 那筆成交可能沒寫進紀錄", { close_state: { okx: "check" } }]]) {
    const p = page([{ acct: null, at: 1 }], one(x)); for (let i = 0; i < 4; i++) await p.read(set(POS({ ETHUSDT: 50 }))); t("紀錄漏了一個部位:不收(" + why + ")", p.shown()); }
  { const p = page([{ acct: null, at: 1 }], one()), no = set({ ok: true, positions: {}, positions_no_data: true, positions_untrusted: true }); for (let i = 0; i < 4; i++) await p.read(no); t("券商回查無資料、機器標成不可信的 0:不收", p.shown()); }
  { const f = page([], one()).api.flat;
    t("台股券商:同一次讀數會重報新時間,不靠讀帳收", ["sinopac", "president", "capital", "fubon"].every((v) => f({ ...one(), venues: { [v]: V }, account: { venues: { [v]: POS({}) } }, last_reconcile: { orders: [], ledger: { TMF: { side: "long", qty: 1, size: 1 } } } }, null) === null));
    t("帳本與讀帳的寫法不同也對得到(BTC-USDT／btcusdt、1000PEPE)", ["BTC-USDT|BTCUSDT", "btcusdt|BTC-USDT", "1000PEPEUSDT|1000PEPE-USDT"].every((x) => { const [k, q] = x.split("|"); return f({ ...one(), last_reconcile: { orders: [], ledger: { [k]: { side: "long", size: 9, qty: 1 } } }, account: { venues: { okx: POS({ [q]: 9 }) } } }, null) === false; }));
    t("整個帳戶都歸 Blave 管的:有任何部位都算還在", f({ ...one({ self_ledger: false }), account: { venues: { okx: POS({ ETHUSDT: 1 }) } } }, null) === false); }
  // 多帳戶:點名
  const A = (id) => ({ id, halt: { halted: false }, order_unconfirmed: [], last_reconcile: { ts: 1, orders: [], ledger: { BTCUSDT: { side: "long", size: 9, qty: 1 } } } });
  const two = () => ({ ...one(), trade_accounts: [A("okx"), A("okx__a2")], account: { read_at: 1, venues: { okx: POS({ BTCUSDT: 9 }), okx__a2: POS({ BTCUSDT: 9 }) } } }), both = (r) => { r.account.venues.okx = POS({}); r.account.venues.okx__a2 = POS({}); };
  { const say = (list, rep, set) => { const p = page(list, rep); if (set) { set(p); p.api.show(); } return p.$("tr-alert").textContent.replace(/ src\.gotIt$/, ""); }, S1 = "tr.updatedCloseNot", IN = "tr.updatedCloseNotIn|", a1 = { acct: "okx", at: 1 }, a2 = { acct: "okx__a2", at: 1 };
    const nm = (x, y) => { const r = two(); r.trade_accounts[0].name = x; r.trade_accounts[1].name = y; return r; };
    t("看全部帳戶、記的是某個帳戶:點名;中文名後不空、英數結尾空一格", say([a2], nm("主力", "短線")) === IN + "短線|" && say([a1], nm("OKX", "短線")) === IN + "OKX |", [say([a2], nm("主力", "短線")), say([a1], nm("OKX", "短線"))]);
    t("…兩個帳戶照帳戶表的順序、頓號隔開;英文用逗號、後面不空", say([a2, a1], nm("主力", "短線")) === IN + "主力、短線|" && say([a2, a1], nm("Main", "Swing"), (p) => { p.ctx.LANG = "en"; }) === IN + "Main, Swing|");
    t("原句:整台平倉、整台和某個帳戶都有、選進那個帳戶、只有一個帳戶、還沒有回報、帳戶已經不在清單上", [say([{ acct: null, at: 1 }], two()), say([{ acct: null, at: 1 }, a1], two()), say([a1], two(), (p) => { p.L.scope = "okx"; }), say([a1], one()), say([a1], { ...two(), trade_accounts: [A("okx")] }), say([a1], null), say([a1, { acct: "bybit", at: 1 }], two())].every((x) => x === S1));
    const p = page([a1, a2], nm("主力", "短線")), b = p.btn(); await p.poll(); p.main.list = [a2]; await p.poll();
    t("…收掉一個只換字、鈕不重畫;念的是點了名的那句,只念一次", p.$("tr-alert").textContent === IN + "短線| src.gotIt" && p.btn() === b && p.said.join() === IN + "主力、短線|", [p.$("tr-alert").textContent, p.said]); }
  { const p = page([{ acct: "okx", at: 1 }], two()); for (let i = 0; i < 3; i++) await p.read(NONE); t("多帳戶:只看那個帳戶,另一個還有部位不影響", !p.shown() && J(p.acks) === '[["okx"]]'); }
  { const lone = () => ({ ...two(), last_reconcile: null, trade_accounts: [A("okx")] }), p = page([{ acct: null, at: 1 }], lone()); for (let i = 0; i < 3; i++) await p.read(NONE);
    const q = page([{ acct: null, at: 1 }], { ...lone(), trade_accounts: [{ ...A("okx"), order_unconfirmed: [{ park_id: "a" }] }] }); for (let i = 0; i < 4; i++) await q.read(NONE);
    t("清單只列一個帳戶:看那個帳戶自己的紀錄;它有單子結果不明就不收", !p.shown() && q.shown()); }
  { const p = page([{ acct: null, at: 1 }], two()); for (let i = 0; i < 4; i++) await p.read(NONE); const kept = p.shown(); p.L.st.report.trade_accounts.push({ ...A("bybit"), bound: false }); for (let i = 0; i < 3; i++) await p.read(both); t("…按的是整台平倉:每個連著的帳戶都要沒有", kept && !p.shown()); }
  { const p = page([{ acct: "okx", at: 1 }, { acct: "okx__a2", at: 1 }], two()); p.main.list = [{ acct: "okx", at: 1 }]; await p.poll(); const left = p.shown() && p.L.closeNot.length === 1; p.L.scope = "okx__a2"; await p.poll(); const other = p.shown(); p.L.scope = "okx"; await p.poll();
    t("主行程那邊收掉一個(按了啟動):另一個留著;看著別的帳戶時不出,看回來再出", left && !other && p.shown()); }
  { const p = page([{ acct: null, at: 1 }], one()), b = p.btn(); p.api.alert("指令失敗", "halted", p.L); const beside = p.shown() && p.btn() === b; p.api.alert("", null, p.L);
    t("別的指令失敗寫在狀態句那一格、收斂又清掉:這句都不動、鈕不重畫、不重念", beside && p.shown() && p.btn() === b && !p.said.includes("tr.updatedCloseNot"));
    p.api.alert("沒有帳戶", null, p.L, "noaccount"); const other = !p.shown() && p.$("tr-alert").textContent === "沒有帳戶"; p.api.alert("", null, p.L); t("同一行有別的事先講它,收掉這句馬上回來", other && p.shown()); }
  { const p = page([{ acct: null, at: 1 }], one()); p.ctx.ENV.cur = "cloud"; await p.poll(); t("看著雲端時不出", !p.shown()); }
  { const L = {}, wait = [], ans = [null, null, [{ acct: null, at: 1 }]]; let shown = 0;
    new Function("window", "TR_BAGS", "setTimeout", "trAlertShow", cut("function trCloseNotLoad(") + "; trCloseNotLoad();")({ blave: { tradeCloseNot: async () => ans.shift() } }, { local: L }, (f) => wait.push(f), () => shown++);
    await flush(); const first = !L.closeNot && wait.length === 1; wait.shift()(); await flush(); wait.shift()(); await flush(); t("開 app 時設定檔讀不到:過一下再問,讀到了才畫,之後不再問", first && L.closeNot.length === 1 && shown === 1 && !wait.length, [L, shown, wait.length]); }
  { const p = page([{ acct: null, at: 1 }], one()); p.main.list = null; await p.poll(); t("輪詢時主行程說不知道(null):句子留著", p.shown()); }
  t("接線:開 app 問一次;每輪輪詢只在有那句時跑;兩支都只收自家頁面", /if \(typeof window\.blave\.tradeCloseNot === "function"\) trCloseNotLoad\(\);/.test(tr) && /if \(L\.closeNot && L\.closeNot\.length\) trCloseNotTick\(L\);/.test(cut("async function trPoll("))
    && /handle\("trade-close-not", \(\) => closeNotGet\(\), \[\]\);\n\s*handle\("trade-close-not-ack", \(_e, accts\) => closeNotAck\(accts\), \[\]\);/.test(main));
  finished = true; console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
