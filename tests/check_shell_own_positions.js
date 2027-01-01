// 部位分頁在「只管自己的部位」(回報 self_ledger === true)時:「實際」是 Blave 的帳本(對帳器拿它比目標),
// 帳本上完全沒有的帳戶部位畫成中性的「不歸 Blave 管」列,不上買 / 賣色(lib/portfolio.own_positions_only、_auto_baseline)。
// 跑法:node tests/check_shell_own_positions.js
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
let red = 0; const ok = (name, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + name); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const J = JSON.stringify;
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a + from.length); if (a < 0 || b < 0) throw new Error("找不到 " + from); return src.slice(a, b); };
const fnSrc = (name) => {
  const a = src.indexOf("function " + name + "(");
  if (a < 0) throw new Error("找不到 " + name);
  let i = src.indexOf("{", a), depth = 0;
  for (; i < src.length; i++) { if (src[i] === "{") depth++; else if (src[i] === "}" && --depth === 0) break; }
  return src.slice(a, i + 1);
};

class N {
  constructor(tag) { this.tag = tag; this.children = []; this._t = ""; this.attrs = {}; this.dataset = {}; this.className = ""; this.title = ""; this.classList = { add: (c) => { this.className += " " + c; } }; }
  addEventListener() {}
  get lastChild() { return this.children[this.children.length - 1] || null; }
  get parentNode() { return this; }
  insertBefore(c) { this.children.push(c); return c; }
  set textContent(v) { this._t = v == null ? "" : String(v); this.children = []; }
  get textContent() { return this._t + this.children.map((c) => c.textContent).join(""); }
  appendChild(c) { if (c.frag) { this.children.push(...c.children); c.children = []; } else this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(typeof c === "string" ? document.createTextNode(c) : c)); }
  setAttribute(k, v) { this.attrs[k] = v; }
  tags(tag) { const out = []; const walk = (n) => { n.children.forEach((c) => { if (c.tag === tag) out.push(c); walk(c); }); }; walk(this); return out; }
}
var document = { createElement: (t) => new N(t), createDocumentFragment: () => { const n = new N("#frag"); n.frag = true; return n; }, createTextNode: (s) => { const n = new N("#text"); n._t = String(s); return n; } };
var t = (k) => k, LANG = "en", TR = { st: { alive: true, report: null } };
eval(cut("/* ── 純邏輯(", "/* ── 純邏輯到此").replace(/^const /gm, "var ") + "\n" + cut("/* ── 視角純邏輯(", "/* ── 視角純邏輯到此").replace(/^const /gm, "var ") + "\n"
  + cut("/* 下單方式沒做完(", "// 交給主行程的字").replace(/^const /gm, "var ") + "\n" + ["trOrderErrText", "trHaltedNow", "trPosWaitSay", "trPosLagId", "trStartAny", "trWholeEach"].map(fnSrc).join("\n") + "\n"
  + ["trEl", "trSec", "trHead", "trTipLabel", "trMoneyInto", "trFmt", "trFmt2", "trFmtPrice", "trLotsFmt", "trLotsTgtFmt", "trUnit", "trCcy", "trReport", "trContracts", "trVenueId", "trQuoteMap", "trZoneLabel", "trZoneUnit",
    "trLivePositions", "trCfBookBad", "trTwBroker", "trBook", "trTwHeldKeys", "trTwClosedKeys", "trGatedKeys", "trRowUnrouted", "trWaitReduceKeys", "trAwaitKeys", "trHoldKeys", "poPartStates", "poSigTable", "trTwNamesWant", "trTwName", "trTwNameEl", "trPosDetail", "trManualPart", "trStored", "trEquity", "trTxfPrice", "trNoSignalYet", "trVenueLabel", "trFundedHere", "trStopCaseAsk", "trCloseShut", "trCloseFactSay", "trCloseSelf", "trOverdueKey", "trCloseWaitsSay", "trCloseSome", "trEntryStreak", "trCloseNotFilled", "trCloseRowGone", "trWholeReport", "trWholeSt", "trEvStrat"].map(fnSrc).join("\n"));
var trTipSeq = 0;
var trVenueKind = (id) => (id === "binance" ? "crypto" : id === "capital" ? "tw" : null);
TR.list = []; TR.just = null; TR.env = "local";
var PAPER = "paper", CX_VENUES = { binance: { label: "Binance" } };
var envHeadState = () => "running", trPlanTotal = () => ({ ok: false, total: { segs: [], missing: true }, mult: "", n: 1 }), trRowTxf = () => null, trDisplay = (n) => n, poOpen = () => {};

const V = { binance: { credentials: true, pair: true, order: true, account: true } };
const NOW = new Date().toISOString().replace("Z", "");
// 每一個數字都是編的;形狀照 portfolio_reporter 的回報
function report(ownOnly, ledger, account, amounts) {
  const last = { ts: NOW, target: {}, actual: {}, orders: [], gates: {} };
  if (ledger) last.ledger = ledger;
  return { venues: V, self_ledger: ownOnly, last_reconcile: last, config: { amounts: amounts || {} }, states: STATES,
    account: { read_at: Math.floor(Date.now() / 1000) + 60, venues: { binance: { ok: true, equity: 10, currency: "USDT", positions: account } } } };
}
const STATES = { btc_trend: { symbol: "BTCUSDT", position: 1, market: "swap" } };
const cells = (box, n) => box.tags("tbody").flatMap((tb) => tb.tags("tr")).filter((tr) => tr.tags("td").length === n).map((tr) => tr.tags("td").map((td) => ({ text: td.textContent, cls: td.className })));
// 0.1.24 分工(split-positions spec):目標／實際／差額在策略組合 › 配置的總訊號部位表(poSigTable);帳戶持倉與「策略外」在自動下單 › 部位(trHoldings)
// 0.1.24 A 案:自動下單 › 部位一張表(poSigTable "trade"):Blave 的列是目標／帳上／差額,帳上有、帳本沒有的在區尾另一列「策略外」
function rows(r, amounts) { r.config.amounts = amounts; TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, amounts, STATES, "trade")); return cells(box, 4).filter((x) => !/tr\.unmanagedTag/.test(x[0].text)); }
function hold(r) { TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, STATES, "trade")); return { rows: cells(box, 4), foot: box.tags("div").filter((d) => /pf-foot/.test(d.className)).map((d) => d.textContent) }; }
const MANUAL = { BTCUSDT: { side: "long", size: 71.3 }, DOGEUSDT: { side: "long", size: 27.4 } };
// 策略要的標的不另列「策略外」(同網頁 00825f03):帳本沒有、帳戶有的那一份寫在那一列底下「另有手動 N」
const notes = (r) => { TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, STATES, "trade")); return cells(box, 1).map((x) => x[0].text); };
const tagged = (h, sym) => h.rows.some((r) => r[0].text.startsWith(sym) && /tr\.unmanagedTag/.test(r[0].text));

ok("trOwnBook 存在", typeof trOwnBook === "function");
// 平倉沒成交、帳戶也讀不到部位(unseen):那一列底下寫「平倉沒有成交：…」,不寫下單失敗、不印機器那句;沒帶 unseen 的照舊
var trUnxMode = () => null, trUnxOwn = () => false, trUnxApart = () => null, trCloseRowText = () => null;
{ const go = (o) => { const r = report(true, { BTCUSDT: { side: "long", size: 50, qty: 0.0007 } }, {}, { btc_trend: 100 }); r.last_reconcile.target = { BTCUSDT: { side: "long", size: 100 } };
    r.order_errors = [{ ts: NOW, symbol: "BTCUSDT", exchange: "binance", error: "機器那句", ...o }]; if (!r.reconciler) r.reconciler = { alive: true }; return notes(r).join("|"); }, keep = t; t = (k, v) => k + (v && v.note ? "(" + v.note + ")" : v && v.err ? "(" + v.err + ")" : "");
  const a = go({ unseen: true }), b = go({});
  // 平倉單現在送不送,看這一列的帳戶:凍結、連平倉都停、下單程式沒在跑 = 不會再試;舊版暫停只擋開倉,照寫會再試
  const at = (f, o) => { const r0 = report; report = (...x) => f(r0(...x)); const v = go({ unseen: true, ...o }).includes("evCloseUnfilledNoteOff"); report = r0; return v; };
  const H = (halt) => (r) => Object.assign(r, { halt: { halted: true, ...halt } }), M = (id, halt) => (r) => Object.assign(r, { trade_accounts: [{ id: "binance", bound: true }, { id: "binance__a2", bound: true }].map((x) => x.id === id ? { ...x, halt: { halted: true, ...halt } } : x) });
  const off = [at(H({ source: "web", freeze: true })), at(H({ source: "x", holds_all: true })), at((r) => Object.assign(r, { reconciler: { alive: false } })), at(H({ source: "web", holds_all: false })),
    at(M("binance__a2", { source: "x", holds_all: true }), { account: "binance__a2" }), at(M("binance__a2", { source: "x", holds_all: true }), { account: "binance" }), at(M("binance", { source: "web", freeze: true }), { account: "binance" }),
    ...["binance", "binance__a2"].map((account) => at((r) => Object.assign(M("", {})(r), { daemon: { reconcilers: { binance: { running: true }, binance__a2: { running: false } } } }), { account }))];
  // 跟網頁 pfExitsRunFor 同一張表(web tests/check_multi_acct_manage.js):每格兩個字 = 全部帳戶的畫面、只看 binance__a2 的畫面
  const two = (x, y, z) => ["all", "binance__a2"].map((sc) => at((r) => { const w = Object.assign(r, { halt: { halted: false }, reconciler: { alive: true } }, z, { trade_accounts: [{ id: "binance", bound: true, alive: true, ...x }, { id: "binance__a2", bound: true, alive: true, ...y }] });
    if (sc === "all") return w; const l = trAcctLens(w, sc); return Object.assign(l, { last_reconcile: r.last_reconcile, account: r.account, venues: r.venues, config: r.config }); }, { account: "binance__a2" }) ? "停" : "在").join("");
  const HOLD = { halt: { halted: true, source: "web", holds_all: true } }, KEEP = { halt: { halted: true, source: "web", freeze: false } }, DEAD = { alive: false, heartbeat_at: NOW - 5000 }, LOOSE = { halted: false, freeze: true };
  const table = [two({}, {}), two(HOLD, {}), two({}, HOLD), two({}, KEEP), two({}, { halt: { halted: true, source: "reconciler" } }), two({}, DEAD), two(DEAD, {}), two({}, {}, KEEP), two({}, {}, { halt: { halted: true, source: "web", freeze: true } }), two({}, {}, { halt: LOOSE })];
  const loose = [at((r) => Object.assign(r, { halt: LOOSE })), two({ halt: LOOSE }, { halt: LOOSE }, { halt: LOOSE }), two({}, { halt: { ...LOOSE, halted: true, source: "web" } }, { halt: LOOSE })];
  const st0 = TR.st, host = (o) => { TR.st = { ...st0, ...o }; const v = at((r) => r); TR.st = st0; return v; }, up = (state) => ({ alive: false, cloud: { code: "OK", machine: { state } } });
  const gone = [host({ alive: false }), host(up("stopped")), host(up("starting")), host(up("running")), at((r) => Object.assign(r, { reconciler: { alive: false, stopped: { reason: "machine_restart", gated: true } } })), at((r) => Object.assign(r, { reconciler: { alive: false, stopped: { reason: "machine_restart", gated: false } } }))];
  // 第三種「不知道」(netted-left §6.1),由上往下第一條成立就停:[哪一句, 紅不紅];TR 的狀態與回報時間各給各的
  const kind = (f, st) => { const r0 = report, s0 = TR.st; report = (...x) => f(r0(...x)); if (st) TR.st = { ...s0, ...st };
    let row; const r = report(true, { BTCUSDT: { side: "long", size: 50, qty: 0.0007 } }, {}, { btc_trend: 100 }); r.last_reconcile.target = { BTCUSDT: { side: "long", size: 100 } };
    r.order_errors = [{ ts: NOW, symbol: "BTCUSDT", exchange: "binance", error: "機器那句", unseen: true }]; if (!("reconciler" in r)) r.reconciler = { alive: true };
    TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, STATES, "trade")); row = box.tags("span").find((x) => /closeUnfilledRow/.test(x.textContent));
    report = r0; TR.st = s0; return (/NoteUnk/.test(row.textContent) ? "不知" : /NoteOff/.test(row.textContent) ? "不會" : "會") + (/\berr\b/.test(row.className) ? "紅" : "灰") + (row.tags("span").some((x) => /\bts\b/.test(x.className)) ? "時" : ""); };
  const S = Math.floor(Date.now() / 1000), aged = (min, more) => (r) => Object.assign(r, { reported_at: S - min * 60 }, more), LOOSEEND = { reconciler: { alive: false, stopped: { reason: "machine_restart", gated: false } } }, STOP = { halt: { halted: true, source: "x", holds_all: true } };
  const cloudAt = (min, gone) => ({ alive: true, cloud: { code: "OK", machine: { state: "running" }, reported_at: S - 9000, server_time: S - 9000 + min * 60, fetched_at: Date.now() - (gone || 0) * 60000 } });
  const unk = [kind((r) => Object.assign(r, LOOSEEND)), kind(aged(16)), kind((r) => Object.assign(r, { reconciler: undefined })), kind((r) => Object.assign(r, { reconciler: { alive: null } })), kind((r) => r, cloudAt(16)), kind((r) => r, cloudAt(1, 15))];
  const sure = [kind(aged(14)), kind(aged(16, STOP)), kind((r) => Object.assign(r, LOOSEEND, STOP)), kind(aged(16, { reconciler: { alive: false } })), kind(aged(16), { alive: false }), kind((r) => r, cloudAt(1)), kind(aged(999), cloudAt(1))];
  t = keep;
  ok("…不知道會不會再試:重開沒確認停住、回報超過 15 分鐘沒來(雲端照伺服器的時間)、回報裡沒有下單程式那一塊;灰字帶時間", unk.join(" ") === "不知灰時 不知灰時 不知灰時 不知灰時 不知灰時 不知灰時", unk);
  ok("…停著的、下單程式確定停了的、常駐程式不在的排前面,回報舊了也寫不會;14 分鐘還算會再試", sure.join(" ") === "會紅 不會灰時 不會灰時 不會灰時 不會灰時 會紅 會紅", sure);
  ok("…沒暫停時機器也帶 freeze: true:照送,寫會再試(單帳戶、兩個帳戶都帶);真的暫停在凍結的那個帳戶才寫不會", J(loose) === '[false,"在在","停停"]', loose);
  ok("…照常/別的帳戶全停/它全停/它只停新倉/它自動暫停/它的下單程式停了/別的停了/整台只停新倉/整台凍結/沒暫停但帶 freeze,同網頁", table.join(" ") === "在在 在在 停停 在在 停停 停停 在在 在在 停停 在在", table);
  ok("…常駐程式不在、雲端主機停著或開機中、重開停住 = 不送;主機在跑只是這輪沒同步到 = 當還在送;重開沒確認停住不寫不會(見上面那格)", J(gone) === "[true,true,true,false,true,false]", gone);
  ok("…平倉單現在不送就不說會再試:看送不送,不是看有沒有暫停;多帳戶看這一列的那個帳戶", JSON.stringify(off) === "[true,true,true,false,true,false,true,false,true]", off);
  ok("平倉沒成交、讀不到部位:部位表那一行有標題有附註,不是下單失敗;一般拒單照舊", a.includes("po.closeUnfilledRow(tr.ov.evCloseUnfilledNote)") && !/orderFailed|機器那句/.test(a) && /po\.orderFailed\w+\(機器那句\)/.test(b), [a, b]); }
// 下單失敗那一行(B2):畫出來的顏色、字、有沒有時間。[頁頭狀態, 這一筆, 最近一輪對帳比它晚幾秒]
{ const keep = t, hs0 = envHeadState; t = (k, v) => k + (v && v.note ? "(" + v.note + ")" : v && v.err ? "(" + v.err + ")" : "");
  const line = (hs, o, later, acct) => { const r = report(true, { BTCUSDT: { side: "long", size: 50, qty: 0.0007 } }, acct || {}, { btc_trend: 100 }), ms = Date.parse(NOW + "Z");
    r.reconciler = { alive: true }; r.last_reconcile.target = { BTCUSDT: { side: "long", size: 100 } }; r.last_reconcile.ts = new Date(ms + (later || -1) * 1000).toISOString().replace("Z", "");
    r.order_errors = [{ ts: NOW, symbol: "BTCUSDT", exchange: "binance", error: "機器那句", ...o }]; envHeadState = () => hs; TR.st.report = r;
    const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, STATES, "trade")); envHeadState = hs0;
    const got = box.tags("span").filter((x) => /\bpf-note\b/.test(x.className)); if (got.length !== 1) return "畫了 " + got.length + " 行";
    const ts = got[0].tags("span").filter((x) => /\bts\b/.test(x.className)), ask = got[0].tags("button").length;
    return [/\berr\b/.test(got[0].className) ? "紅" : "灰", ts.length === 1 && ts[0].textContent ? "帶時間" : "沒時間", got[0].textContent.slice(ts.length ? ts[0].textContent.length : 0).replace("tr.err.ask", "").trim(), ask ? "可問" : "不問"].join("|"); };
  const NOWRED = "紅|沒時間|po.orderFailedRow(機器那句)|可問", LAST = "灰|帶時間|po.orderFailedLast(機器那句)|可問", AGAIN = "po.closeUnfilledRow(tr.ov.evCloseUnfilledNote)|可問";
  const HELD = { BTCUSDT: { side: "long", size: 50 } }, AGO = new Date(Date.parse(NOW + "Z") - 600000).toISOString().replace("Z", ""), LONG = new Date(Date.parse(NOW + "Z") - 960000).toISOString().replace("Z", ""), OCC = { still_booked: "occupied", last_at: NOW }, OCC_DO = "紅|沒時間|xw.booked: xw.occupied xw.occupiedDo|不問";
  const RH = { route_held: "elsewhere", route_old: "okx", route_symbols: ["BTCUSDT", "ETHUSDT"] };
  const got = { 在跑: line("running", {}), 重開沒確認停住: line("unconfirmed", {}), 停著: line("halted", {}), 沒在跑: line("dead", {}), 不知道: line("unknown", {}), 之後又對帳過: line("running", {}, 60),
    休市: line("running", { kind: "broker_session_closed" }), 要自己處理: line("halted", { kind: "close_book_unclear", symbol: "*", error: "標題。說明" }), 沒成交在跑: line("running", { unseen: true }), 沒成交停著: line("halted", { unseen: true }),
    追價沒做完: line("running", { exec_style: "chase", exec_filled: true }), 平倉太小: line("halted", { still_booked: "refused", error: "[order_reject:below_min_size] x" }), 認不得的值: line("running", { exec_style: "x", still_booked: "part" }),
    先不送: line("running", RH), 先不送停著: line("halted", RH), 先不送模擬: line("running", { ...RH, route_now: "paper", route_old_held: [] }), 先不送沒有那一列: line("running", { ...RH, route_symbols: ["XRPUSDT"] }), 先不送好了: line("running", { ...RH, ts: new Date(Date.parse(NOW + "Z") - 960000).toISOString().replace("Z", "") }),
    佔住張數: line("running", OCC, 0, HELD), 佔住張數第二輪起: line("running", { ...OCC, ts: AGO }, 0, HELD), 佔住張數這輪還沒試: line("running", { ...OCC, ts: AGO }, 30, HELD), 佔住張數停著: line("halted", { ...OCC, ts: AGO }, 30, HELD),
    佔住張數部位不在了: line("running", OCC, 0), 佔住張數停著部位不在了: line("halted", OCC, 0), 全部平倉被佔住: line("halted", { ...OCC, error: "close-all: x" }, 0, HELD), 全部平倉被佔住部位不在了: line("halted", { ...OCC, error: "close-all: x" }, 0),
    交易所在結算: line("halted", { still_booked: "settling", error: "close-all: x" }, 0, HELD), 交易所在結算部位不在了: line("halted", { still_booked: "settling", error: "close-all: x" }, 0),
    交易所在結算過了很久: line("halted", { still_booked: "settling", error: "close-all: x", ts: LONG }, 0, HELD), 交易所在結算過了很久又試過: line("halted", { still_booked: "settling", error: "close-all: x", ts: LONG, last_at: NOW }, 0, HELD), 交易所在結算過了很久部位不在了: line("halted", { still_booked: "settling", error: "close-all: x", ts: LONG }, 0),
    平倉太小第二輪起: line("running", { still_booked: "refused", ts: AGO, last_at: NOW }, 0, HELD) };
  const want = { 在跑: NOWRED, 重開沒確認停住: NOWRED, 停著: LAST, 沒在跑: LAST, 不知道: LAST, 之後又對帳過: LAST,
    休市: "灰|帶時間|tr.ov.evBrokerShut|不問", 要自己處理: "紅|帶時間|標題。說明|不問", 沒成交在跑: "紅|沒時間|" + AGAIN, 沒成交停著: "灰|帶時間|" + AGAIN,
    追價沒做完: "紅|沒時間|xw.chase: 機器那句. xw.filled|可問", 平倉太小: "灰|帶時間|xw.booked: xw.refused|可問", 認不得的值: NOWRED,
    先不送: "紅|帶時間|rh.some: rh.use|不問", 先不送停著: "灰|帶時間|rh.some: rh.use|不問", 先不送模擬: "灰|帶時間|rh.some: rh.use|不問", 先不送沒有那一列: "紅|帶時間|rh.some: rh.use|不問", 先不送好了: "畫了 0 行",
    佔住張數: OCC_DO, 佔住張數第二輪起: OCC_DO, 佔住張數這輪還沒試: OCC_DO.replace("沒時間", "帶時間"), 佔住張數停著: OCC_DO.replace("沒時間", "帶時間"),
    佔住張數部位不在了: "灰|帶時間|xw.booked: xw.occupied|不問", 佔住張數停著部位不在了: "灰|帶時間|xw.booked: xw.occupied|不問", 全部平倉被佔住: "紅|帶時間|xw.booked: xw.occupied xw.occupiedOff|不問", 全部平倉被佔住部位不在了: "灰|帶時間|xw.booked: xw.occupied|不問",
    交易所在結算: "紅|帶時間|xw.booked: xw.settling xw.settlingDo|不問", 交易所在結算部位不在了: "灰|帶時間|xw.booked: xw.settling|不問",
    交易所在結算過了很久: "紅|帶時間|xw.booked: xw.skipped|不問", 交易所在結算過了很久又試過: "紅|帶時間|xw.booked: xw.settling xw.settlingDo|不問", 交易所在結算過了很久部位不在了: "灰|帶時間|xw.booked: xw.skipped|不問",
    平倉太小第二輪起: "灰|帶時間|xw.booked: xw.refused xw.again|可問" };   // 這一種照舊看 ts。停著那句用哪一個字在 check_shell_order_words.js,這裡的假回報沒有 halt
  // 他照通知平掉 Blave 那份、帳戶剩他自己的(同方向、反方向、比帳本大),帳本還沒跟上:那一行不叫他去平
  const mine = [["long", 10], ["short", 10], ["long", 100]].flatMap(([side, size]) => ["running", "halted"].map((hs) => line(hs, { still_booked: "refused" }, 0, { BTCUSDT: { side, size } })));
  // 標題後面還有話的三種(原因認得的、Blave 先不送的、平倉沒有成交):標題自己一段,只有它紅;單句不分。路徑的 › → 前面是不斷行空格
  const parts = (hs, o, sep) => { const t1 = t; if (sep) t = (k, v) => (k === "po.closeUnfilledRow" ? "tr.ov.evCloseUnfilled: " + v.note : t1(k, v)); line(hs, o); envHeadState = () => hs; const box = new N("div"); box.appendChild(poSigTable(TR.st.report, TR.st.report.config.amounts, STATES, "trade")); envHeadState = hs0; t = t1;
    const n = box.tags("span").find((x) => /\bpf-note\b/.test(x.className)), hd = n.tags("span").filter((x) => x.className === "hd").map((x) => x.textContent); return [n.className, hd.join(), n.children.filter((x) => x.tag === "#text").map((x) => x.textContent).join("").trim()].join("|"); };
  const PATH = "Go to A › B → C now", split = [parts("running", { exec_style: "chase", exec_filled: true, error: PATH }), parts("halted", { exec_style: "chase", exec_filled: true, error: PATH }), parts("running", RH), parts("running", { unseen: true }, true), parts("running", {}), parts("running", { error: "x", kind: "close_book_unclear", symbol: "*" })];
  t = keep;
  ok("部位表那一行:有標題的分成標題與說明,暫停時一樣分但不是紅字;單句不分", J(split) === J(["pf-note err has-head|xw.chase|: Go to A\u00a0› B\u00a0→ C now. xw.filled", "pf-note past has-head|xw.chase|: Go to A\u00a0› B\u00a0→ C now. xw.filled", "pf-note err past has-head|rh.some|: rh.use",
    "pf-note err has-head|tr.ov.evCloseUnfilled|: tr.ov.evCloseUnfilledNote", "pf-note err||po.orderFailedRow(機器那句)", "pf-note err past||x"]), split);
  const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
  ok("…樣式:只有標題紅、粗;附註與事件列末行不只剩一個字", css.includes(".pf-note .hd { font-weight: 600; }") && css.includes(".pf-note.err.has-head { color: var(--ink-3); }") && css.includes(".pf-note.err.has-head .hd { color: var(--color-redText); }")
    && /\.pf-tbl td\.note \.pf-note, \.pf-foot \.pf-note \{ text-wrap: pretty; \}/.test(css) && /\.ev-row \.body \{[^}]*text-wrap: pretty; \}/.test(css));
  ok("平倉沒成功、帳戶剩他自己的:部位表寫原因、會再試,不叫他去平", mine.length === 6 && mine.every((x) => x.endsWith("|xw.booked: xw.refused xw.again|可問")), mine);
  Object.keys(want).forEach((k) => ok("下單失敗那一行:" + k + " = " + want[k] + "(不重寫標的)", got[k] === want[k], got[k])); }
// 1. 帳本在快照裡:Blave 那一份是「實際」;帳本沒有的 DOGE 不進總訊號部位表,在帳戶持倉標「策略外」
{ const r = report(true, { BTCUSDT: { side: "long", size: 50, qty: 0.0007 } }, { BTCUSDT: { side: "long", size: 121.3 }, DOGEUSDT: MANUAL.DOGEUSDT });
  const R = rows(r, { btc_trend: 50 }), btc = R.find((x) => x[0].text.startsWith("BTCUSDT"));
  ok("帳本在:BTC 的「實際」是 Blave 的 50(不是帳戶的 121.3),差額 0、不上色", btc && btc[2].text.startsWith("+50") && btc[3].text.startsWith("0") && !/buy|sell/.test(btc[3].cls));
  ok("帳本沒有的 DOGE:總訊號部位表不列", !R.some((x) => x[0].text.startsWith("DOGEUSDT")));
  const h = hold(r);
  ok("策略外:DOGE 在區尾另一列標「策略外」、帳上 +27.4、目標與差額「—」;BTC 不標;表底一行 tr.unmanagedTip", (() => { const d = h.rows.find((x) => /tr\.unmanagedTag/.test(x[0].text)); return tagged(h, "DOGEUSDT") && !tagged(h, "BTCUSDT") && d[1].text === "—" && d[2].text.startsWith("+27.4") && d[3].text === "—" && h.foot.includes("tr.unmanagedTip"); })());
  const h2 = hold(report(true, { BTCUSDT: { side: "long", size: 50, qty: 0.0007 } }, { BTCUSDT: { side: "long", size: 50 } }));
  ok("沒有策略外的列:不出那一行", !h2.foot.includes("tr.unmanagedTip") && !tagged(h2, "BTCUSDT")); }
// 2. 帳本是空的、有金額的策略在交易 BTC、帳戶上有手動 BTC:Blave 那一份 0 → 買 50;手動那一整份是策略外
{ const r = report(true, {}, MANUAL), R = rows(r, { btc_trend: 50 }), btc = R.filter((x) => x[0].text.startsWith("BTCUSDT"));
  ok("帳本 0:BTC 一列(Blave 的):實際 0、買 50", btc.length === 1 && btc[0][2].text.startsWith("0") && /buy/.test(btc[0][3].cls) && btc[0][3].text.startsWith("+50"));
  ok("沒有任何一列是紅色的「賣」(Wei 的手動多單不會被畫成要平)", R.every((x) => !/sell/.test(x[3].cls)));
  ok("手動的 BTC(策略也要這個標的)不另列策略外,那一列底下寫「另有手動 +71.30」;DOGE(沒有策略)照舊標「策略外」",
    !tagged(hold(r), "BTCUSDT") && tagged(hold(r), "DOGEUSDT") && notes(r).some((x) => /po\.manualPart/.test(x)), JSON.stringify(notes(r))); }
// 3. 新規則的第一輪還沒跑(快照沒有 ledger):照機器端那條規則先算——同方向取 min(|帳戶|, |目標|)
{ const r = report(true, null, MANUAL), R = rows(r, { btc_trend: 50 }), btc = R.filter((x) => x[0].text.startsWith("BTCUSDT"));
  ok("快照沒有帳本:BTC 先算 min(71.3, 50) = 50 是 Blave 的,差額 0", btc.length === 1 && btc[0][2].text.startsWith("+50") && btc[0][3].text.startsWith("0"));
  ok("…DOGE(沒有策略)在帳戶持倉是策略外、BTC 不是", tagged(hold(r), "DOGEUSDT") && !tagged(hold(r), "BTCUSDT"));
  const ro = report(true, null, { BTCUSDT: { side: "short", size: 40 } }), opp = rows(ro, { btc_trend: 50 }).filter((x) => x[0].text.startsWith("BTCUSDT"));
  ok("…反方向(空 40、目標多 50):Blave 的是 0、買 50;不另列策略外(快照沒有帳本,手動量判不出來)", opp.length === 1 && opp[0][2].text.startsWith("0") && /buy/.test(opp[0][3].cls) && !tagged(hold(ro), "BTCUSDT") && !notes(ro).some((x) => /po\.manualPart/.test(x)));   // 快照沒有帳本:手動量判不出來,不畫
  const re = report(true, null, MANUAL);
  ok("…空的組合(Wei):總訊號部位表整段不出;帳戶持倉兩列都是策略外", rows(re, {}).length === 0 && tagged(hold(re), "BTCUSDT") && tagged(hold(re), "DOGEUSDT")); }
// 4. 舊 lib(回報 self_ledger 不是 true):照舊把整個帳戶當成 Blave 的——對帳器真的會平,目標 0、差額紅字是實話
{ const r = report(false, null, MANUAL), R = rows(r, {});
  ok("舊 lib:帳戶上的部位列成目標 0、差額賣(對帳器會平掉);帳戶持倉不標策略外", R.length === 2 && R.every((x) => /sell/.test(x[3].cls) && x[1].text.startsWith("0")) && !tagged(hold(r), "BTCUSDT")); }
// 投資組合(Type C):目標 = 金額 × 每個資產的權重;現貨負權重壓 0(同 lib/portfolio.aggregate_portfolio)
{ const tg = trClientTargets({ basket: 1000, btc: 200 }, { basket: { weights: { BTCUSDT: 0.5, "ETH-USDT": 0.3, SOLUSDT: 0 }, market: "swap" },
    btc: { symbol: "BTCUSDT", position: -1, market: "swap" } });
  // 權重 0 的候選不開一列(units spec §8.3:上表「N 檔」只數持有的,下表列數同一個篩選)
  ok("Type C 目標:每個持有的資產各自一列,跟同標的的單一策略淨額相加;權重 0 的不出列", tg.BTCUSDT === 300 && tg.ETHUSDT === 300 && !("SOLUSDT" in tg));
  const sp = trClientTargets({ sb: 1000, s1: 100 }, { sb: { weights: { BTCUSDT: -0.5, ETHUSDT: 0.5 }, market: "spot" },
    s1: { symbol: "BTCUSDT", position: 1, market: "spot" } });
  ok("Type C 現貨:這支策略的負權重先壓 0,不去抵別的策略的多單", sp["BTCUSDT@spot"] === 100 && sp["ETHUSDT@spot"] === 500);
  const x = { portfolio: true }, lockedSrc = /const locked = usLock \|\| \(!!x\.portfolio && !\(stored\[n\] > 0\) && !\(\(trReport\(\) \|\| \{\}\)\.can_trade_portfolio === true\)\);/.test(src);
  ok("投資組合策略:機器回報 can_trade_portfolio 時不鎖撥款", lockedSrc && !!x); }
ok("字串表有兩個 key(策略外小標、表底說明)", /"tr\.unmanagedTag":/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"))
  && /"tr\.unmanagedTip":/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8")));

// 稽核 P1-1:群益讀帳回的是解析後的合約代碼(TM2608),要轉回 TMF 才對得上帳本——同口數、沒有手動單時不能出「另有手動」,也不能多一列「策略外」
{ const VC = { capital: { credentials: true, pair: true, order: true, account: true } }, ST = { txf: { symbol: "TXF", position: 1, market: "swap" } };
  const r = { venues: VC, self_ledger: true, last_reconcile: { ts: NOW, target: {}, actual: {}, orders: [], gates: {}, ledger: { TMF: { side: "long", size: 2 } } }, config: { amounts: { txf: 2 }, contracts: { txf: "TMF" } }, states: ST,
    account: { read_at: Math.floor(Date.now() / 1000) + 60, venues: { capital: { ok: true, equity: 10, currency: "TWD", positions: { TM2608: { side: "long", size: 2 } } } } } };
  TR.st.report = r; TR.list = [{ name: "txf", symbol: "TXF" }];
  const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, ST, "trade"));
  const rs = cells(box, 4).map((x) => x.map((c) => c.text)), one = cells(box, 1).map((x) => x[0].text);
  ok("群益:讀帳 TM2608 多 2、帳本 TMF 多 2 → 一列、帳上 +2、差額 0;沒有「另有手動」、沒有「策略外」列", rs.length === 1 && rs[0][2].startsWith("+2") && rs[0][3].startsWith("0") && !one.some((x) => /po\.manualPart/.test(x)) && !rs.some((x) => /tr\.unmanagedTag/.test(x[0])), JSON.stringify([rs, one]));
  ok("trLivePositions:台灣期貨券商走 trTwFutCanon(TM2608 → TMF、TX2608 → TXF、MTX2608 → MXF);其他照舊", JSON.stringify(trLivePositions({ venues: VC, account: { venues: { capital: { ok: true, positions: { TM2608: { side: "long", size: 2 }, TX2608: { side: "short", size: 1 }, MTX2608: { side: "long", size: 3 } } } } } })) === JSON.stringify({ TMF: 2, TXF: -1, MXF: 3 }));
  TR.list = []; }
// 0.1.62(設計 sinopac-equity-loader §3 #3／#4):等讀帳時表底一行圓環＋一句;常駐程式沒在跑就沒人在讀,不轉圈
{ const AMT = { btc_trend: 100 }; var trVenueCcy = () => "USDT";   // 第一次讀帳前沒有讀帳結果,幣別退回交易所預設
  const waitFoot = (r, hs) => { const keep = envHeadState; envHeadState = () => hs; TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, AMT, STATES, "trade")); envHeadState = keep;
    return box.tags("div").filter((d) => /pf-foot/.test(d.className)).map((d) => ({ cls: d.className, text: d.textContent, spin: d.tags("span").filter((x) => x.className === "spin16" && x.attrs["aria-hidden"] === "true").length })); };
  const first = Object.assign(report(false, null, {}, AMT), { last_reconcile: null }); delete first.account;
  const lag = report(false, null, {}, AMT); lag.account.venues.binance = { ok: false, equity: 10, currency: "USDT", positions: null, error: { type: "SnapshotLag", stage: "get_positions", msg: "x" } };
  ok("第一次讀帳還沒回來:表底一行圓環＋cap.s.readRun(不帶券商名)", J(waitFoot(first, "running")) === J([{ cls: "pf-foot cx-wait", text: "cap.s.readRun", spin: 1 }]));
  ok("永豐送單後等快照:同一行圓環＋tr.posPending", J(waitFoot(lag, "running")) === J([{ cls: "pf-foot cx-wait", text: "tr.posPending", spin: 1 }]));
  ok("常駐程式死了／不知道:第一次讀帳與永豐那句都不出(沒人在讀)", ["dead", "unknown"].every((hs) => J(waitFoot(first, hs)) === "[]" && J(waitFoot(lag, hs)) === "[]"));
  ok("讀到帳了:沒有等待那一行", !waitFoot(report(false, null, {}, AMT), "running").some((f) => /cap\.s\.readRun|tr\.posPending/.test(f.text))); }
// 台灣期貨商等開盤／等登入(帳戶讀數帶 waiting):部位是「讀不到」,不是 0——帳上與差額寫「—」、不列策略外、表底不加字;讀到了照舊有數字
{ globalThis.SINOPAC_LOCAL_ON = true; globalThis.spWip = globalThis.spLoginStopped = () => false; globalThis.spRetryAt = () => null;
  const st = { txf_a: { symbol: "TXF", position: 1, market: "tw" } };
  const go = (entry, vid = "president") => { const r = report(false, null, {}, { txf_a: 1 }); r.states = st; r.venues = { [vid]: { credentials: true, pair: true, order: true, account: true } }; r.account.venues = { [vid]: entry };
    r.president_connect = { worker: { status: "ok", ok_at: 1 } }; r.last_reconcile.target = { TXF: 1 }; r.last_reconcile.actual = {};
    TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, st, "trade")); return { rows: cells(box, 4).map((x) => x.map((c) => c.text)), foot: box.tags("div").filter((d) => /pf-foot|pf-wait/.test(d.className)).map((d) => d.textContent).join("|") }; };
  const read = go({ ok: true, equity: 1, currency: "TWD", positions: {} }), wait = ["closed", "login", "account", "login_retry"].map((w) => go({ ok: false, waiting: w, retry_at: 9e9, error: { msg: "x" } }));
  ok("讀到帳:TXF 那一列帳上、差額是數字", read.rows.length === 1 && read.rows[0].slice(2).every((x) => x !== "—"), read);
  ok("等開盤／等登入:帳上、差額都是「—」、不是 0,沒有策略外", wait.every((w) => w.rows.length === 1 && w.rows[0].slice(2).every((x) => x === "—")), wait);
  // 已暫停、對帳器沒在跑時也一樣;永豐的每一種 waiting 都是沒讀到部位
  { const keep = envHeadState, W = { ok: false, waiting: "closed", error: { msg: "x" } }; const got = ["halted", "dead", "unknown"].map((hs) => { envHeadState = () => hs; const g = go(W); envHeadState = keep; return g; });
    ok("等開盤而且已暫停／沒在跑:照樣「—」不是 0", got.every((w) => w.rows.length === 1 && w.rows[0].slice(2).every((x) => x === "—")), got); }
  ok("永豐 closed／login／login_retry／session／budget:都是「—」", ["closed", "login", "login_retry", "session", "budget"].every((w) => go({ ok: false, waiting: w, positions: null, error: { msg: "x" } }, "sinopac").rows[0].slice(2).every((x) => x === "—")));
  // 同一台另外綁著讀得到的加密交易所:統一可能等整個週末,那幾列照畫數字,策略外也照列;只有台指期那列「—」
  { const st3 = Object.assign({}, st, STATES), kind = trVenueKind; trVenueKind = () => null;
    const mix = (pres) => { const r = report(true, null, { BTCUSDT: { side: "long", size: 50 }, ETHUSDT: { side: "long", size: 30 } }, { txf_a: 1, btc_trend: 100 }); r.states = st3; r.venues.president = V.binance; r.account.venues.president = pres;
      r.president_connect = { worker: { status: "ok", ok_at: 1 } }; TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, st3, "trade")); return cells(box, 4).map((x) => x.map((c) => c.text)); };
    const m = mix({ ok: false, waiting: "closed", retry_at: 9e9, error: { msg: "x" } }), of = (k) => m.find((x) => x[0].startsWith(k)); trVenueKind = kind;
    ok("加密＋統一等開盤、沒有帳本:BTC 帳上、差額照畫,策略外的 ETH 照列,只有 TXF 是「—」", !!of("BTC") && of("BTC")[2].includes("50") && of("BTC")[3] !== "—" && !!of("ETH") && !!of("tr.txfProd.txf") && of("tr.txfProd.txf").slice(2).every((x) => x === "—"), m); }
  /* 機器有自己的帳本(self_ledger 而且快照帶 ledger):口數是知道的,照帳本寫,跟補齊停不停用同一個判斷(trCfBookBad);帳戶本身沒讀到,
     底下不能講「帳戶實際 0 口」;執行中差額也不上買賣色(現在還沒連上,不會去買賣) */
  { const book = (entry, ledger) => { const r = report(true, ledger, {}, { txf_a: 2 }); r.states = st; r.venues = { president: V.binance }; r.account.venues = { president: entry }; r.president_connect = { worker: { status: "ok", ok_at: 1 } };
      r.last_reconcile.target = { TXF: { side: "long", size: 2 } }; r.last_reconcile.actual = {}; TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, st, "trade")); return { row: cells(box, 4)[0], notes: cells(box, 1).map((x) => x[0].text), bad: trCfBookBad(r) }; };
    const LED = { TXF: { side: "long", size: 1 } }, W = { ok: false, waiting: "closed", retry_at: 9e9, error: { msg: "x" } }, OKR = { ok: true, equity: 1, currency: "TWD", positions: { TX2701: { side: "long", size: 1 } } };
    const has = book(W, LED), none = book(W, null), live = book(OKR, LED);
    ok("等開盤、有帳本:帳上與差額照帳本寫(+1、+1),啟動框的補齊也照舊能選", has.bad === false && has.row[2].text.startsWith("+1") && has.row[3].text.startsWith("+1"), has);
    ok("等開盤、沒有帳本:「—」,啟動框的補齊也停用", none.bad === true && none.row.slice(2).every((x) => x.text === "—"), none);
    ok("等開盤、有帳本:底下沒有「帳戶實際」「另有手動」那一行", has.notes.length === 0, has.notes);
    ok("等開盤、執行中:差額灰(hold)、不上買賣色;讀到帳就照舊上色", /\bhold\b/.test(has.row[3].cls) && !/\b(buy|sell)\b/.test(has.row[3].cls) && /\bbuy\b/.test(live.row[3].cls), [has.row[3], live.row[3]]);
    const U = { BTCUSDT: { side: "long", size: 50, unrealized_pnl: 3 } }, st3 = Object.assign({}, st, STATES), kind = trVenueKind; trVenueKind = () => null;
    const r = report(true, Object.assign({ BTCUSDT: { side: "long", size: 50 } }, LED), U, { txf_a: 2, btc_trend: 100 }); r.states = st3; r.venues.president = V.binance; r.account.venues.president = W; r.president_connect = { worker: { status: "ok", ok_at: 1 } };
    TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, st3, "trade")); trVenueKind = kind;
    const foot = box.tags("div").filter((d) => /po-foot/.test(d.className)).map((d) => d.textContent).join("|");
    ok("加密＋統一等開盤、有帳本:台指期那一口的未實現不知道,表底不拿其他列的和當合計", cells(box, 4).length === 2 && !/po\.dUpnl/.test(foot), foot); }
  ok("等開盤／等登入:表底不加「讀取中」", wait.every((w) => !/readRun|posPending/.test(w.foot)), wait.map((w) => w.foot)); }
/* 停損自己平掉的還記在帳本上(帳本列的 book_size):帳上寫停損剩下的,差額灰、標「等新訊號」;金額改了、下一輪真的會動,寫機器會動的量(trBookStep;lib/portfolio._shown_book、_shown_target) */
{ const took = (size, amt, can) => { const r = report(true, { BTCUSDT: { side: "long", size, qty: size / 60000, book_size: 480 } }, {}, { btc_trend: 480 }); r.can_wait_reduce = can;
    r.last_reconcile.target = { BTCUSDT: { side: "long", size: 480, gated: true, contributors: [{ strategy: "btc_trend", position: 1 }] } }; return rows(r, { btc_trend: amt })[0]; };
  const a = took(0, 480, true), b = took(300, 480, true), c = took(0, 600, true), d = took(300, 300, true), e = took(0, 480, false);
  ok("停損平光:差額灰、標等新訊號(新舊 lib 都標)", [a, e].every((x) => /\bhold\b/.test(x[3].cls) && /tr\.opt\.waitMarkOld/.test(x[3].text) && x[3].text.startsWith("+480")), [a, e]);
  ok("停損平掉一部分:帳上寫剩的 300,差的 180 灰、標等新訊號", b[2].text.startsWith("+300") && b[3].text.startsWith("+180") && /\bhold\b/.test(b[3].cls) && /waitMarkOld/.test(b[3].text), b);
  ok("金額 480→600:寫會買的 120,上買色、不標", /\bbuy\b/.test(c[3].cls) && c[3].text === "+120", c);
  ok("金額 480→300、停損剩 300:寫會賣的 180,上賣色", /\bsell\b/.test(d[3].cls) && /180$/.test(d[3].text), d);
  // 機器其實不送的(同網頁 11-28 那一組例子):灰。G = 進場門檻 100、減倉 50、平倉 10
  const G = { BTCUSDT: { entry_usd: 100, reduce_usd: 50, close_usd: 10 } }, one = (full, size, amt, pos, row, gates) => { const r = report(true, { BTCUSDT: { side: "long", size, qty: size / 60000, book_size: full } }, {}, {}), sts = { btc_trend: { symbol: "BTCUSDT", position: pos, market: "swap" } };
      Object.assign(r, { can_wait_reduce: true, states: sts }); r.config.amounts = { btc_trend: amt }; Object.assign(r.last_reconcile, { gates: gates || {}, caps: ["first_signal_wait"], target: { BTCUSDT: Object.assign({ side: "long", size: full, contributors: [{ strategy: "btc_trend", position: 1 }] }, row) } });
      TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, sts, "trade")); return Object.assign(cells(box, 4)[0], { tip: box.tags("td").map((x) => x.title).join("") }); };
  const hold = (x) => /\bhold\b/.test(x[3].cls) && !/\b(buy|sell)\b/.test(x[3].cls), mark = (x) => /waitMark/.test(x[3].text), sells = (x, n) => /\bsell\b/.test(x[3].cls) && x[3].text.endsWith(String(n)) && !mark(x);
  const u = one(480, 300, 240, 1, { gated: true, unrouted: ["other"] }), w = one(960, 300, 480, 1, { awaiting: { other: Date.now() / 1000 + 600 } }), f = one(480, 0, 10, -1, { gated: true }, G);
  ok("同標的另一支沒選交易所(快照列 unrouted、貢獻列沒有 gated):整列不動 → 灰,不標等新訊號、tooltip 也不講", hold(u) && /240$/.test(u[3].text) && !mark(u) && !/waitTip/.test(u.tip), [u, u.tip]);
  ok("等第一個訊號的窗內目標就是整本(960,停損剩 300,目標 480)→ 這一輪不動,灰", hold(w) && !mark(w), w);
  ok("停損平光後翻向、新倉 10 低於進場門檻 100 → 灰,不標等新訊號", hold(f) && !mark(f), f);
  ok("翻向、停損還剩 300 → 照樣寫會賣", sells(one(480, 300, 10, -1, {}, G), 310));
  ok("停損剩 5、減到 300 或出場:差的過門檻,機器會賣剩下的 5 → 上賣色、不標等新訊號", sells(one(480, 5, 300, 1, { gated: true }, G), 5) && sells(one(480, 5, 480, 0, { gated: true }, G), 5), [one(480, 5, 300, 1, {}, G), one(480, 5, 480, 0, {}, G)]);
  ok("停損剩 5、翻向到 −3:兩邊都不到門檻,平倉那張機器照送", sells(one(480, 5, 3, -1, {}, G), 8), one(480, 5, 3, -1, {}, G));
  const near = one(480, 300, 450, 1, { gated: true }, G);
  ok("差整本 30、不到減倉門檻 50 → 不動", hold(near) && mark(near), near); }
/* 策略還沒用新的 K 算過(快照列帶 wake_hold):加倉不送,差額灰、掛「還沒算出最新訊號」;減倉照送 */
{ const go = (book, pos, row, more) => { const st = { txf_a: { symbol: "TXF", position: pos, market: "tw" }, txf_b: { symbol: "TXF", position: 1, market: "tw" } }, r = report(true, book ? { TXF: { side: "long", size: book } } : {}, {}, Object.assign({ txf_a: 2 }, more));
    r.states = st; r.venues = { capital: V.binance }; r.account.venues = { capital: { ok: true, equity: 1, currency: "TWD", positions: book ? { TX2702: { side: "long", size: book } } : {} } };
    r.last_reconcile.target = { TXF: Object.assign({ side: "long", size: 2, contributors: ["txf_a"].concat(Object.keys(more || {})).map((strategy) => ({ strategy, contribution: 2 })) }, row) };
    TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, st, "trade")); const c = box.tags("tr").map((x) => x.tags("td")).find((x) => x.length === 4)[3]; return { cls: c.className, text: c.textContent, tip: c.title }; };
  const H = { wake_hold: ["txf_a"], stale_target: ["txf_a"] }, waits = (x, n) => /\bhold\b/.test(x.cls) && x.text === n && x.tip === "tr.sigNotYet", buys = (x) => /\bbuy\b/.test(x.cls) && x.tip !== "tr.sigNotYet";
  ok("新倉、加倉在等:差額灰,掛「還沒算出最新訊號」", waits(go(0, 1, H), "+2") && waits(go(1, 1, H), "+1"), [go(0, 1, H), go(1, 1, H)]);
  ok("減倉、平倉照送:照舊上賣色,不掛", [go(2, 0.5, H), go(2, 0, H)].every((x) => /\bsell\b/.test(x.cls) && x.tip !== "tr.sigNotYet"), [go(2, 0.5, H), go(2, 0, H)]);
  ok("沒有在等、或同標的另一支照常下單:照舊上買色", buys(go(0, 1, {})) && buys(go(0, 1, H, { txf_b: 1 })), [go(0, 1, {}), go(0, 1, H, { txf_b: 1 })]);
}
/* 台灣期貨商的「策略外」:讀帳與對帳誰較新都畫一樣、讀不到留列寫「—」、Blave 的單在等回報時不出(designer tw-outside-display)。跟網頁吃同一份 fixture */
{ const FX = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "outside_lots_view.json"), "utf8")), keep = t, kind = trVenueKind; trVenueKind = () => null;
  t = (k, v) => k + (v && v.n !== undefined ? "(" + v.n + ")" : v && v.v !== undefined ? "(" + v.v + ")" : "");
  const at = Date.parse(FX.snap + "Z") / 1000, PR = { TMF: "txfProd.tmf", MXF: "txfProd.mxf", TXF: "txfProd.txf" }, num = (s) => { const m = /[+−-]?\d+/.exec(s); return m ? Number(m[0].replace("−", "-")) : null; };
  const pos = (o) => Object.fromEntries(Object.keys(o || {}).map((k) => [k, { side: o[k] < 0 ? "short" : "long", size: Math.abs(o[k]), exchange: "x" }]));
  const tds = (tr) => tr.children.filter((x) => x.tag === "td");   // 只看這一列自己的格:拒單那行在樁上會掛進這一列
  const withDet = (c) => { const o = pos(c.positions); Object.keys(c.detail || {}).forEach((k) => Object.assign(o[k], c.detail[k])); return o; };
  const st = { S_TMF: { symbol: "TMF", position: 1, market: "tw" }, S_MXF: { symbol: "MXF", position: 1, market: "tw" } };
  const rep = (c, src) => ({ venues: { [c.venue]: V.binance }, self_ledger: true, states: st, order_errors: c.errors, config: { amounts: Object.fromEntries(Object.keys(c.target).map((k) => ["S_" + k, c.target[k]])) },
    president_connect: { worker: { status: "ok", ok_at: 1 } }, reconciler: { alive: true }, order_unconfirmed: [],
    last_reconcile: Object.assign({ ts: FX.snap, target: {}, actual: pos(c.actual), orders: [], gates: {} }, c.ledger ? { ledger: pos(c.ledger) } : {}, "outside" in c ? { outside: c.outside } : {}),
    account: { read_at: at + (src === "account" ? 60 : -60), venues: c.entry === null ? {} : { [c.venue]: c.entry || { ok: true, equity: 5, currency: "TWD", positions: withDet(c) } } } });
  const draw = (r) => { TR.st.report = r; const box = new N("div"), out = []; box.appendChild(poSigTable(r, r.config.amounts, st, "trade"));
    box.tags("tbody").flatMap((tb) => tb.tags("tr")).forEach((tr) => { const td = tds(tr).map((x) => x.textContent), m = /po\.(manualPart|acctActual)\(([^ )]+)/.exec(td[0]);
      if (td.length === 4) out.push([Object.keys(PR).find((k) => td[0].includes(PR[k])), /unmanagedTag/.test(td[0]) ? "out" : "in", num(td[2]), num(td[3]), ""]); else if (m && out.length) out[out.length - 1][4] = (m[1] === "manualPart" ? "manual " : "acct ") + num(m[2]); }); return out; };
  FX.cases.forEach((c) => { const bad = []; for (let i = 0; i < 5; i++) ["account", "snapshot"].forEach((src) => { const r = rep(c, src), was = J(r), got = draw(r); if (J(got) !== J(c.want[src]) || J(r) !== was) bad.push([src, got]); });
    ok("策略外 · " + c.name, !bad.length, bad.slice(0, 2)); });
  /* 細節行與表底合計:均價、未實現、保證金是整個帳戶那一檔的,Blave 的單等回報時分不出含不含用戶的,那一列不寫、不進合計 */
  FX.cases.filter((c) => c.want.lines).forEach((c) => ["account", "snapshot"].forEach((src) => { const r = rep(c, src); TR.st.report = r; const box = new N("div"); box.appendChild(poSigTable(r, r.config.amounts, st, "trade"));
    const lines = []; let at0 = null; box.tags("tbody").flatMap((tb) => tb.tags("tr")).forEach((tr) => { const td = tds(tr); if (td.length === 4) at0 = Object.keys(PR).find((k) => td[0].textContent.includes(PR[k])); else if (/po\.dEntry/.test(tr.textContent)) lines.push(at0); });
    const f = box.tags("div").filter((d) => /po-foot/.test(d.className)).map((d) => d.textContent).join(""), got = (k) => { const m = new RegExp(k + "\\(([+\\d,]+)").exec(f); return m ? Number(m[1].replace(/[+,]/g, "")) : null; }, sums = [got("po\\.dUpnl"), got("po\\.dMargin")];
    ok("策略外(" + src + ")· " + c.name, J(lines) === J(c.want.lines) && J(sums) === J(c.want.foot || [null, null]), [lines, sums, f]); }));
  /* 兩個帳戶:只有 a2 在等回報 → a2 不列、原本那個照列(帳戶視圖把交易所名換回來,快照的鍵是交易所名) */
  const c = FX.cases[0], one = rep(c, "snapshot"), e = Object.assign({}, FX.cases.find((x) => x.errors.length).errors[0]), row = (id) => ({ id, name: id, bound: true, alive: true, last_reconcile: one.last_reconcile, account: one.account.venues[c.venue] });
  const two = Object.assign({}, one, { caps: ["multi_account"], trade_accounts: [row(c.venue), row(c.venue + "__a2")], order_errors: [e], venues: { [c.venue]: V.binance, [c.venue + "__a2"]: V.binance }, account: { read_at: at - 60, venues: { [c.venue]: one.account.venues[c.venue], [c.venue + "__a2"]: one.account.venues[c.venue] } } });
  const seen = [c.venue, c.venue + "__a2"].map((id) => { const l = trAcctLens(two, id), bk = trBook(l, {}); return J([bk.unmanaged.MXF || null, bk.mute.has("MXF")]); });
  ok("兩個帳戶同一個商品:只擋在等回報的那個", J(seen) === J(["[2,false]", "[null,true]"]), seen);
  t = keep; trVenueKind = kind; }
console.log(red ? `\n${red} 項沒過` : "\n全部通過");
process.exit(red ? 1 : 0);
