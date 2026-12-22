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
  constructor(tag) { this.tag = tag; this.children = []; this._t = ""; this.attrs = {}; this.dataset = {}; this.className = ""; this.title = ""; this.classList = { add() {} }; }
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
  + ["trEl", "trSec", "trHead", "trTipLabel", "trMoneyInto", "trFmt", "trFmt2", "trFmtPrice", "trLotsFmt", "trLotsTgtFmt", "trUnit", "trCcy", "trReport", "trContracts", "trVenueId", "trQuoteMap", "trZoneLabel", "trZoneUnit",
    "trLivePositions", "trCfBookBad", "trTwBroker", "trBook", "trTwClosedKeys", "trGatedKeys", "trWaitReduceKeys", "trAwaitKeys", "poPartStates", "poSigTable", "trTwNamesWant", "trTwName", "trTwNameEl", "trPosDetail", "trManualPart", "trStored", "trEquity", "trTxfPrice", "trNoSignalYet", "trVenueLabel"].map(fnSrc).join("\n"));
var trTipSeq = 0;
var trCtpCells = () => {};   // CTPro 送單的格子另由 tests/check_shell_ctpro.js 驗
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
  ok("永豐送單後等快照:同一行圓環＋sp.posPending", J(waitFoot(lag, "running")) === J([{ cls: "pf-foot cx-wait", text: "sp.posPending", spin: 1 }]));
  ok("常駐程式死了／不知道:第一次讀帳與永豐那句都不出(沒人在讀)", ["dead", "unknown"].every((hs) => J(waitFoot(first, hs)) === "[]" && J(waitFoot(lag, hs)) === "[]"));
  ok("讀到帳了:沒有等待那一行", !waitFoot(report(false, null, {}, AMT), "running").some((f) => /cap\.s\.readRun|sp\.posPending/.test(f.text))); }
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
console.log(red ? `\n${red} 項沒過` : "\n全部通過");
process.exit(red ? 1 : 0);
