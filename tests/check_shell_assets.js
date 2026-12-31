// 自動下單頁的「淨值」與資產分頁要跟雲端同一個口徑(web workspace.html 的 pfLiveTotal / buildAccountBlock / appendHoldings,
// 平台 api/openclaw/agent_equity_snapshot.py):淨值 = accounts(各錢包)加總,沒有才退回 equity;資產分頁列錢包分佈與持幣。
// 0.0.4 實機:Binance 只畫出 U 本位合約那一個錢包的保證金餘額,資產分頁只有一行,現貨 / 資金 / 理財的錢都看不到。
// 跑法:node tests/check_shell_assets.js
const fs = require("fs"), os = require("os"), path = require("path");
const ROOT = path.join(__dirname, "..");
const src = fs.readFileSync(path.join(ROOT, "shell", "renderer", "trade.js"), "utf8");
let red = 0; const ok = (name, c) => { console.log((c ? "PASS  " : "FAIL  ") + name); if (!c) red++; };
const J = JSON.stringify;
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a + from.length); if (a < 0 || b < 0) return null; return src.slice(a, b); };

// ── 純邏輯區塊 ──
const block = cut("/* ── 純邏輯(", "/* ── 純邏輯到此");
if (!block) throw new Error("找不到純邏輯區塊的標記");
eval(block.replace(/^const /gm, "var "));
const has = (n) => { try { return typeof eval(n) === "function"; } catch (_) { return false; } };

// 形狀照帳戶讀取器(runtime/account_reader.read_venue)的輸出;數字是編的
const BN = {
  ok: true, equity: 12.5, currency: "USDT", error: null,
  accounts: { spot: 3, funding: 40, futures: 20, earn: 7.25, options: 0, mystery_wallet: 1 },
  positions: { ETHUSDT: { side: "long", size: 15 } },
  holdings: [
    { asset: "USDT", amount: 39.5, usdt_value: 39.5, wallet: "funding" },
    { asset: "BNB", amount: 0.0123, usdt_value: 7.4, wallet: "futures" },
    { asset: "OLD", amount: 12, usdt_value: null, wallet: "spot" },
  ],
};
const TOTAL = 3 + 40 + 20 + 7.25 + 0 + 1;
const VEN = { binance: { credentials: true, pair: true, order: true, account: true } };
const REPORT = { venues: VEN, account: { read_at: 1, venues: { binance: BN } } };

ok("trLiveTotal 存在(淨值有自己的口徑,不是直接讀 equity)", has("trLiveTotal"));
ok("有錢包分佈:淨值 = 各錢包加總,不是下單錢包的 equity", has("trLiveTotal") && trLiveTotal(BN) === TOTAL);
ok("沒有錢包分佈(模擬帳戶、舊 lib):退回 equity", has("trLiveTotal") && trLiveTotal({ ok: true, equity: 9876.5 }) === 9876.5
  && trLiveTotal({ ok: true, equity: 55, accounts: null }) === 55 && trLiveTotal({ ok: true, equity: 55, accounts: {} }) === 55);
ok("錢包裡有壞值(NaN / 字串)不加總,退回 equity;兩個都沒有 = null", has("trLiveTotal") && trLiveTotal({ equity: 8, accounts: { a: 1, b: NaN } }) === 8
  && trLiveTotal({ equity: 8, accounts: { a: 1, b: "2" } }) === 8 && trLiveTotal({ equity: null, accounts: null }) === null && trLiveTotal(null) === null);
ok("錢包分佈:大到小、同額按名稱;只有一個錢包不列", has("trWalletRows")
  && J(trWalletRows(BN).map((w) => w.key)) === J(["funding", "futures", "earn", "spot", "mystery_wallet", "options"])
  && J(trWalletRows({ accounts: { futures: 5 } })) === "[]" && J(trWalletRows({ accounts: null })) === "[]");
ok("持幣:讀成功的那一家才列;一家時不掛交易所名;壞列跳過", has("trHoldingRows")
  && trHoldingRows(REPORT, ["binance"]).length === 3 && trHoldingRows(REPORT, ["binance"]).every((h) => h.venue === null)
  && trHoldingRows({ account: { venues: { binance: { ...BN, ok: false } } } }, ["binance"]).length === 0
  && trHoldingRows({ account: { venues: { binance: { ...BN, holdings: [null, { amount: 1 }, { asset: "X", amount: 1 }] } } } }, ["binance"]).length === 1);
ok("持幣排序:價值大到小,估不出價值的(null / 空 / 壞值)排最後、彼此照原順序(設計稽核 005 第 9 條)",
  J(trHoldingRows({ account: { venues: { binance: { ...BN, holdings: [{ asset: "A", amount: 1, usdt_value: 2 }, { asset: "N1", amount: 1, usdt_value: null }, { asset: "B", amount: 1, usdt_value: 900 },
    { asset: "N2", amount: 1, usdt_value: "x" }, { asset: "C", amount: 1, usdt_value: "15" }, { asset: "Z", amount: 1, usdt_value: 0 }] } } } }, ["binance"]).map((h) => h.asset)) === J(["B", "C", "A", "Z", "N1", "N2"]));

// ── 畫面:用最小的假 DOM 把原文的 trPaintAssets 跑一次 ──
class N {
  constructor(tag) { this.tag = tag; this.children = []; this._t = ""; this.attrs = {}; this.className = ""; }
  set textContent(v) { this._t = v == null ? "" : String(v); this.children = []; }
  get textContent() { return this._t + this.children.map((c) => c.textContent).join(""); }
  appendChild(c) { if (c.frag) { this.children.push(...c.children); c.children = []; } else this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(typeof c === "string" ? document.createTextNode(c) : c)); }
  setAttribute(k, v) { this.attrs[k] = v; }
  all(cls) { const out = []; const walk = (n) => { n.children.forEach((c) => { if ((" " + c.className + " ").includes(" " + cls + " ")) out.push(c); walk(c); }); }; walk(this); return out; }
  tags(tag) { const out = []; const walk = (n) => { n.children.forEach((c) => { if (c.tag === tag) out.push(c); walk(c); }); }; walk(this); return out; }
}
var document = { createElement: (t) => new N(t), createDocumentFragment: () => { const n = new N("#frag"); n.frag = true; return n; }, createTextNode: (s) => { const n = new N("#text"); n._t = String(s); return n; } };
var t = (k) => k, LANG = "en", PAPER = "paper", BINANCE = "binance";
var CX_VENUES = {};   // trVenueLabel's brand table (trade.js); empty = its capitalised fallback
const BOX = new N("div");
var $ = (id) => (id === "tr-assets" ? BOX : null);
var TR = { st: { report: REPORT }, sig: {} };
var trShould = () => true;
// 原文的函式整支切出來(數大括號;這幾支裡沒有含大括號的字串)
const fnSrc = (name) => {
  const a = src.indexOf("function " + name + "(");
  if (a < 0) throw new Error("找不到 " + name);
  let i = src.indexOf("{", a), depth = 0;
  for (; i < src.length; i++) { if (src[i] === "{") depth++; else if (src[i] === "}" && --depth === 0) break; }
  return src.slice(a, i + 1);
};
const paint = cut("function trPaintAssets(", "function trPaintHist(");
if (!paint) throw new Error("找不到 trPaintAssets");
eval(["trEl", "trSec", "trReport", "trVenueId", "trVenueLabel", "trCcy", "trUnit", "trEquity", "trFmt2", "trHead"].map(fnSrc).join("\n") + "\n" + paint);

ok("總覽 / 金額表用的 trEquity() = 整個帳戶", Math.abs(trEquity() - TOTAL) < 1e-9);
let paintErr = null;
try { trPaintAssets(); } catch (e) { paintErr = e; }
ok("資產分頁畫得出來(不拋)", !paintErr);
const acct = BOX.all("pf-acct")[0], amtText = acct ? acct.all("amt")[0].textContent : "";
ok("帳戶那一列的淨值是整個帳戶(71.25),不是合約錢包的 12.50", amtText.includes("71.25") && !amtText.includes("12.50"));
const wrows = BOX.all("pf-wallet-row");
ok("有「錢包分佈」小標與每個錢包一列(含 0 的錢包,錢不能看起來不見)", BOX.all("pf-wallets-cap").length === 1 && wrows.length === 6);
ok("錢包列:顯示名走字串表(資金 / 合約…),沒對到的 key 原樣顯示,金額大到小", wrows.length === 6
  && J(wrows.map((r) => r.all("w-name")[0].textContent)) === J(["tr.acct.fund", "tr.acct.swap", "tr.acct.earn", "tr.acct.spot", "mystery_wallet", "tr.acct.options"])
  && wrows[0].all("w-amt")[0].textContent.startsWith("40.00"));
const rows = BOX.tags("tbody").length ? BOX.tags("tbody")[0].tags("tr") : [];
ok("持倉表:區段標籤 + 每個幣一列", BOX.textContent.includes("tr.holdings") && rows.length === 3);
ok("持倉列:幣名 + 錢包標、數量不再接幣名(第一欄就是它,設計稽核 005 第 9 條)、價值帶 USDT;估不出價值的畫「—」但照列", rows.length === 3
  && rows[0].textContent.startsWith("USDT") && rows[0].all("mkt-tag")[0].textContent === "tr.acct.fund"
  && rows[1].tags("td")[1].textContent === "0.0123" && rows[1].tags("td")[2].textContent === "7.40USDT"
  && rows[2].tags("td")[2].textContent === "—");

// 模擬帳戶(沒有 accounts、沒有 holdings):一行淨值,不多畫
BOX.textContent = "";
TR.st.report = { venues: { paper: VEN.binance }, account: { venues: { paper: { ok: true, equity: 9876.5, currency: "USDT" } } } };
try { trPaintAssets(); } catch (e) { paintErr = e; }
ok("模擬帳戶:淨值 = equity,沒有錢包分佈、沒有持倉表", !paintErr && BOX.all("pf-acct")[0].textContent.includes("9,876.50")
  && BOX.all("pf-wallets-cap").length === 0 && BOX.tags("table").length === 0 && Math.abs(trEquity() - 9876.5) < 1e-9);

// ── 連上了但帳戶是空的:錢包分佈下面一句 ──
{ const CW = { ok: true, equity: 0, currency: "USDT", error: null, accounts: { futures: 0, spot: 0 }, positions: {}, holdings: [] };
  const key = (id, over, r) => trEmptyKey(r || {}, id, { ...CW, ...(over || {}) });
  ok("空帳戶:合約錢包的講合約(CoinW、Binance、BingX、Bitunix、StockCoin、Bitget 經典),交易帳戶的講交易(OKX、Bybit、Bitget 統一帳戶)",
    ["coinw", "bitunix", "binance", "stockcoin", "bitget"].every((v) => key(v) === "tr.acctEmpty.futures") && key("bingx", { accounts: { swap: 0, spot: 0, fund: 0, std_futures: 0 } }) === "tr.acctEmpty.futures"
    && key("okx", { accounts: { trading: 0, funding: 0 } }) === "tr.acctEmpty.trading" && key("bybit", { accounts: { unified: 0, fund: 0 } }) === "tr.acctEmpty.trading" && key("bitget", { accounts: { unified: 0 } }) === "tr.acctEmpty.trading");
  ok("空帳戶:畫出來是 0.00 就算(0.004),0.01 不算", key("coinw", { equity: 0.004, accounts: { futures: 0.004, spot: 0 } }) === "tr.acctEmpty.futures" && key("coinw", { equity: 0.01, accounts: { futures: 0.01, spot: 0 } }) === null);
  const none = { "這一輪讀失敗": key("coinw", { ok: false }), "equity 是 null": key("coinw", { equity: null }), "equity 沒有這一欄": trEmptyKey({}, "coinw", { ok: true, accounts: CW.accounts, positions: {} }),
    accounts_partial: key("coinw", { accounts_partial: true }), "少了現貨那一列(沒讀到、也沒標)": key("coinw", { accounts: { futures: 0 } }), "OKX 少了資金錢包": key("okx", { accounts: { trading: 0 } }),
    "BingX 少了資金錢包": key("bingx", { accounts: { swap: 0, spot: 0, std_futures: 0 } }), "錢包是壞值": key("coinw", { accounts: { futures: 0, spot: null } }), "沒有 accounts": key("coinw", { accounts: null }),
    "合約 0、現貨 100": key("coinw", { accounts: { futures: 0, spot: 100 } }), "交易所上有部位": key("coinw", { positions: { BTCUSDT: { side: "long", size: 6 } } }), "部位沒讀到": key("coinw", { positions: null }),
    "帳本上有部位": key("coinw", null, { last_reconcile: { ledger: { BTCUSDT: { side: "long", size: 6 } } } }), "模擬帳戶": key("paper"), "台灣券商": key("president"), Hyperliquid: key("hyperliquid"), "Gate.io(分不出 0 和沒讀到)": key("gateio", { accounts: { futures: 0 } }), "還沒讀過": trEmptyKey({}, "coinw", null) };
  ok("空帳戶:其他情況都不出", Object.values(none).every((v) => v === null), J(none));
  const kc = (over) => key("kucoin", { accounts: { futures: 0, main: 500 }, ...over });
  ok("KuCoin:合約是 0 就出,錢在別的錢包、別的錢包沒讀到都一樣;合約有錢、有部位、沒讀到合約不出", kc() === "tr.acctEmpty.futures" && kc({ accounts: { futures: 0 }, accounts_partial: true }) === "tr.acctEmpty.futures"
    && [kc({ equity: 5, accounts: { futures: 5, main: 0 } }), kc({ accounts: { main: 500 } }), kc({ equity: null }), kc({ positions: { BTCUSDT: { side: "long", size: 6 } } }), kc({ ok: false })].every((v) => v === null));
  ok("帳本上的部位已經是 0:照出", key("coinw", null, { last_reconcile: { ledger: { BTCUSDT: { side: "long", size: 0, qty: 0 } } } }) === "tr.acctEmpty.futures");
  const V = { credentials: true, pair: true, order: true, account: true }, say = () => BOX.all("is-ink2").map((n) => n.textContent), sigs = [];
  const real = trShould; trShould = (k, b, d) => { sigs.push(J(d)); return true; };
  const draw = (venues, last) => { TR.st.report = { venues: Object.fromEntries(Object.keys(venues).map((k) => [k, V])), account: { venues }, last_reconcile: last || null }; trPaintAssets(); };
  draw({ coinw: CW }); const kids = BOX.children.map((n) => n.className), one = say();
  ok("畫面:出一次,緊接在錢包分佈後面", J(one) === J(["tr.acctEmpty.futures"]) && kids[kids.indexOf("pf-wallets") + 1] === "pf-foot is-ink2", J([one, kids]));
  draw({ coinw: { ...CW, equity: 100, accounts: { futures: 100, spot: 0 } } }); ok("0 變 100:下一次讀數就消失", say().length === 0);
  draw({ stockcoin: { ...CW, accounts: { futures: 0 } } }); ok("只有一個錢包、不列分佈的:接在淨值那一列下面", say().length === 1 && BOX.children[BOX.children.length - 1].className === "pf-foot is-ink2" && BOX.children[BOX.children.length - 2].className === "pf-acct");
  draw({ coinw: CW, okx: { ...CW, equity: 5, accounts: { trading: 5, funding: 0 } } }); ok("兩個帳戶一個空、一個有錢:只有空的那個出", J(say()) === J(["tr.acctEmpty.futures"]));
  sigs.length = 0; draw({ coinw: CW }); draw({ coinw: CW }, { ledger: { BTCUSDT: { side: "long", size: 6 } } });
  ok("只有帳本變了(讀帳沒變):也重畫,那句消失", sigs[0] !== sigs[1] && say().length === 0);
  trShould = real; }

// ── 權益曲線(shell/daemon.js):曲線與當日損益記的也要是整個帳戶,否則總權益跟曲線對不起來 ──
// 每個點帶 basis("wallets" 各錢包加總 / "equity" 只有下單錢包;0.0.4 的點沒有 basis = "equity")。
// 當日損益只在同一個口徑裡算;錢包分佈讀失敗(accounts_partial)那一輪不記點、不算當日損益
const { createDaemonHost } = require("../shell/daemon.js");
const { EventEmitter } = require("events");
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), "blave-assets-")), WS = path.join(BASE, "workspace");
fs.mkdirSync(path.join(WS, "state"), { recursive: true });
const now = Math.floor(Date.now() / 1000);
const HIST = path.join(WS, "state", "equity_history.jsonl"), STATUS = path.join(WS, "state", "local_status.json");
const spawnFn = () => { const c = new EventEmitter(); c.stdin = new EventEmitter(); c.stdin.write = () => true; c.stdin.end = () => {};
  c.stderr = new EventEmitter(); c.kill = () => { setTimeout(() => c.emit("exit", 0, null), 5); return true; }; return c; };
const host = createDaemonHost({ python: "python3", script: "/nonexistent", base: BASE, workspace: WS, env: {}, spawnFn });
host.start();
const setup = (entry, hist) => {
  fs.writeFileSync(STATUS, J({ ...REPORT, daemon: { heartbeat_at: Math.floor(Date.now() / 1000) }, account: { read_at: now, venues: { binance: entry } } }));
  fs.writeFileSync(HIST, hist.map((r) => J(r) + "\n").join(""));
};
const rowsOf = () => fs.readFileSync(HIST, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));

setup(BN, [{ ts: now - 5, venue: "binance", equity: 60, basis: "wallets", currency: "USDT" }]);
let eq = host.equity({ days: 1 });
ok("當日損益 = 整個帳戶 − 今天同口徑的基準(71.25 − 60),不是合約錢包的 12.5 − 60", eq.today && Math.abs(eq.today.pnl - (TOTAL - 60)) < 1e-9);

// 升級那一天:0.0.4 今天記的點只有合約錢包(沒有 basis)
setup(BN, [{ ts: now - 5, venue: "binance", equity: 12.5, currency: "USDT" }]);
eq = host.equity({ days: 1 });
ok("升級那天:0.0.4 的合約錢包點不拿來當基準——當日損益是「—」,不是把現貨、資金算成 +470%", eq.today === null);
ok("…曲線的點帶口徑(舊點 = equity),畫面才知道在哪裡斷線", eq.curve.length === 1 && eq.curve[0].basis === "equity");
host._eqTick();
const up = rowsOf();
ok("…同一小時照記一個全帳戶的點(口徑換了不等下一個整點),帶 basis: wallets", up.length === 2 && up[1].basis === "wallets" && Math.abs(up[1].equity - TOTAL) < 1e-9);
eq = host.equity({ days: 1 });
ok("…之後當日損益從新口徑的第一點算起", eq.today && Math.abs(eq.today.pnl) < 1e-9 && Math.abs(eq.today.start_equity - TOTAL) < 1e-9);

// 錢包分佈讀失敗:lib 退回只有合約錢包,帶 accounts_partial
const PART = { ...BN, accounts: { futures: 12.5 }, accounts_partial: true };
setup(PART, [{ ts: now - 3700, venue: "binance", equity: TOTAL, basis: "wallets", currency: "USDT" }]);   // 上一個整點:這一小時還沒記過
host.stop();
const host2 = createDaemonHost({ python: "python3", script: "/nonexistent", base: BASE, workspace: WS, env: {}, spawnFn });   // 記憶體裡沒有「這一小時記過」
host2.start();
eq = host2.equity({ days: 1 });
ok("錢包分佈讀失敗:當日損益是「—」,不是 12.5 − 71.25(−82%)", eq.today === null);
host2._eqTick();
ok("…這一輪不記點", rowsOf().length === 1);
setup({ ok: true, equity: 9876.5, currency: "USDT" }, []);
host2._eqTick();
ok("模擬帳戶(沒有錢包分佈):照記,口徑 equity", rowsOf().length === 1 && rowsOf()[0].basis === "equity");
// 換綁後還沒有這次綁定的點(.env 的 BINANCE_BOUND_TS 換了、檔裡只有舊綁定與沒帶 bound 的點):曲線照畫舊點,起算點給 null
// (畫面送「現在」,組合績效不拿換綁前的歷史算;稽核 desktop-overview-024 P3-1)。有這次綁定的點時,起算點 = 它的第一點
fs.writeFileSync(path.join(WS, ".env"), "BINANCE_BOUND_TS=1700000500\n");
setup(BN, [{ ts: now - 7200, venue: "binance", equity: 50, basis: "wallets", currency: "USDT" }, { ts: now - 3600, venue: "binance", equity: 55, basis: "wallets", currency: "USDT", bound: 1700000000 }]);
eq = host2.equity({ days: 1 });
const nb = { n: eq.curve.length, b: eq.baseline_ts };
setup(BN, [{ ts: now - 7200, venue: "binance", equity: 50, basis: "wallets", currency: "USDT", bound: 1700000500 }, { ts: now - 3600, venue: "binance", equity: 55, basis: "wallets", currency: "USDT", bound: 1700000500 }]);
eq = host2.equity({ days: 1 });
ok("換綁後還沒有這次綁定的點:曲線照畫沒帶 bound 的舊點、baseline_ts 給 null;有了之後 = 這次綁定的第一點", nb.n === 1 && nb.b === null && eq.baseline_ts === now - 7200, J([nb, eq.baseline_ts]));
// 曲線的 now／total(spec empty-no-sentences §3):now 要跟紀錄同一種算法,對不上就是 null——硬接會畫出假的漲跌
{ const P1 = [{ ts: now - 40 * 86400, venue: "binance", equity: 50, basis: "wallets", currency: "USDT", bound: 1700000500 }, { ts: now - 3600, venue: "binance", equity: 55, basis: "wallets", currency: "USDT", bound: 1700000500 }];
  const at = (o) => { const r = JSON.parse(fs.readFileSync(STATUS, "utf8")); fs.writeFileSync(STATUS, J({ ...r, ...o(r) })); return host2.equity({ days: 1 }); };
  setup(BN, P1); const size0 = fs.statSync(HIST).size;
  const a = host2.equity({ days: 1 }), b = host2.equity({ days: "all" });
  ok("total = 起算點之後的總筆數,不受區間影響(1D 只剩 1 筆、total 仍是 2);now = 現在的整個帳戶、同口徑,而且不寫進紀錄檔", a.curve.length === 1 && a.total === 2 && b.curve.length === 2 && b.total === 2
    && a.now && Math.abs(a.now.equity - TOTAL) < 1e-9 && a.now.basis === "wallets" && Math.abs(a.now.ts - Date.now() / 1000) < 5 && fs.statSync(HIST).size === size0, J([a, b]));
  setup(BN, []); const z0 = host2.equity({ days: 1 });
  ok("一筆都沒有:total 是 0(不是缺),now 照給", z0.total === 0 && z0.curve.length === 0 && !!z0.now, J(z0));
  setup(BN, P1);
  const stale = at((r) => ({ account: { ...r.account, read_at: now - 600 } })), noAt = at((r) => ({ account: { ...r.account, read_at: undefined } })), dead = at((r) => ({ account: { ...r.account, read_at: now }, daemon: { heartbeat_at: now - 600 } }));
  setup(PART, P1); const part = host2.equity({ days: 1 }); setup({ ok: false }, P1); const bad = host2.equity({ days: 1 });
  setup({ ok: true, equity: 71, currency: "USDT" }, P1); const basis = host2.equity({ days: 1 });
  setup(BN, [{ ts: now - 3600, venue: "binance", equity: 55, basis: "wallets", currency: "USDT" }]); const rebound = host2.equity({ days: 1 });
  ok("now 是 null:帳戶超過 6 分鐘沒讀到、沒有讀取時間、下單機沒在跑、錢包分佈沒讀全、帳戶讀不到、口徑跟最後一筆不同、還沒有這次綁定的點;total 照給",
    [stale, noAt, dead, part, bad, basis, rebound].every((x) => x.now === null) && [stale, noAt, dead, part, bad, basis].every((x) => x.total === 2) && rebound.total === 1, J([stale.now, noAt.now, dead.now, part.now, bad.now, basis.now, rebound.now])); }
// venue:這份是哪個帳戶的(接了兩個以上帳戶時畫面照它放,不自己推)。讀不到的那一輪也是同一個、歷史照它篩
{ const ok1 = (v, currency) => ({ ok: true, equity: v, currency }), row = (venue, equity, currency, ago) => ({ ts: now - ago, venue, equity, currency }), on = { credentials: true, account: true };
  const go = (accts, hist, o) => { const x = o || {}; fs.writeFileSync(STATUS, J({ venues: x.venues || Object.fromEntries(Object.keys(accts).map((id) => [id, on])), ...(x.ta ? { trade_accounts: x.ta.map((id) => ({ id })) } : {}), daemon: { heartbeat_at: Math.floor(Date.now() / 1000) }, account: { read_at: now, venues: accts } }));
    fs.writeFileSync(HIST, hist.map((r) => J(r) + "\n").join("")); return host2.equity({ days: "all" }); };
  const H = [row("paper", 10000, "USDT", 9000), row("okx", 300, "USDT", 7200), row("okx", 301, "USDT", 3600)], pts = (e) => e.curve.map((r) => r.equity);
  const a = go({ okx: ok1(302, "USDT") }, H), b = go({ okx: { ok: false } }, H);
  ok("讀得到、讀不到:都說是 okx、歷史與起算點一樣(以前別家的點不混進來)、幣別也一樣;讀不到時沒有當日損益與現在", J([a, b].map((e) => [e.venue, pts(e), e.baseline_ts, e.currency])) === J([1, 2].map(() => ["okx", [300, 301], now - 7200, "USDT"])) && !!a.now && b.now === null && b.today === null, J([a, b]));
  const c = go({ okx: ok1(302, "USDT"), capital__a2: ok1(9, "TWD") }, H, { venues: { capital: on, okx: on, capital__a2: { credentials: true, account: false } }, ta: ["okx", "capital__a2"] }); host2._eqTick();
  ok("旁邊加了期貨商(venues 裡是交易所名、清單上是 capital__a2):照舊記 okx,那個名字不當帳戶", c.venue === "okx" && !!c.now && J(pts(c)) === J([300, 301]) && rowsOf().filter((r) => r.venue !== "okx" && r.venue !== "paper").length === 0, J([c, rowsOf()]));
  const d = go({ capital: ok1(5, "TWD") }, [], { ta: ["capital"] }), e = go({}, H, { venues: {} }), f = go({ okx: ok1(5, null) }, []);
  ok("期貨商自己就是帳戶:照記它;說不出記哪一個 → venue 是 null、只看最後一筆那一家;幣別不明就是 null,不當成 USDT", d.venue === "capital" && d.currency === "TWD" && e.venue === null && J(pts(e)) === J([300, 301]) && f.venue === "okx" && f.currency === null, J([d, e, f]));
  // 原本的帳戶解除了、只剩後來加開的:記最早加開、還綁著的那一個;已經解除的那一個的歷史不掛上去
  const half = { credentials: true, account: false }, ta = (o) => ({ trade_accounts: Object.entries(o).map(([id, bound]) => ({ id, bound })) }), left = (accts, venues, list, hist) => { go(accts, hist || H, { venues }); const r = JSON.parse(fs.readFileSync(STATUS, "utf8")); fs.writeFileSync(STATUS, J({ ...r, ...ta(list) })); return host2.equity({ days: "all" }); };
  const h1 = left({ binance__a2: ok1(50, "USDT") }, { binance__a2: half }, { binance__a2: true }), h2 = left({ capital__a2: ok1(90000, "TWD") }, { capital: on }, { capital__a2: true });
  ok("只剩 binance__a2、只剩 capital__a2:說的是它、它的幣,一點舊帳戶的歷史都沒有,也沒有當日損益與起算點", J([h1, h2].map((x) => [x.venue, x.currency, x.curve, x.total, x.baseline_ts, x.today])) === J([["binance__a2", "USDT", [], 0, null, null], ["capital__a2", "TWD", [], 0, null, null]]) && h1.now.equity === 50 && h2.now.equity === 90000, J([h1, h2]));
  host2._eqTick(); const h3 = left({ capital__a2: ok1(90100, "TWD") }, { capital: on }, { capital__a2: true }, rowsOf());
  ok("…之後從它自己的第一筆開始記:只有它的點", J(rowsOf().map((r) => r.venue)) === J(["paper", "okx", "okx", "capital__a2"]) && J(pts(h3)) === J([90000]) && h3.today.pnl === 100, J([rowsOf(), h3]));
  const none = [{ binance__a2: false }, { capital__a2: false }].map((l) => left({}, {}, l)), kept = left({}, {}, { okx: false, binance__a2: false });
  ok("一個綁著的都沒有:最後一筆那一家不在清單上就給空的;還在清單上照舊看得到", none.every((x) => x.venue === null && !x.curve.length && x.total === 0 && x.currency === null) && J(pts(kept)) === J([300, 301]), J([none, kept]));
  const V3 = { binance__a3: half, okx__a2: half, bybit__a10: half }, A3 = { okx__a2: ok1(1, "USDT"), binance__a3: ok1(2, "USDT"), bybit__a10: ok1(3, "USDT") };
  const m = [left(A3, V3, { binance__a3: true, bybit__a10: true, okx__a2: true }), left(A3, V3, { binance__a3: true, bybit__a10: true, okx__a2: false }), left({ okx: ok1(302, "USDT"), capital__a2: ok1(9, "TWD") }, { capital: on, okx: on }, { capital__a2: true, okx: true })].map((x) => x.venue);
  ok("好幾個加開的:最早加開的那一個(不照名字排,之後再加開也不換人)、沒綁著的不算;原本的帳戶還在就還是它", J(m) === J(["okx__a2", "binance__a3", "okx"]), J(m)); }
host2.stop();
fs.rmSync(BASE, { recursive: true, force: true });

// 畫面:口徑換過的地方斷線;累積損益只從最後一段起算
ok("曲線:口徑不同的相鄰兩點不連線(moveTo)", /i && p\.b === pts\[i - 1\]\.b \? ctx\.lineTo/.test(src));
// spec overview-perf-and-flows A-6:累積損益只讀平台那條(這台電腦也有了),讀不到就說讀不到,不再本機推算
ok("累積損益:只讀平台算好的那條;權益整段畫(口徑換過照舊斷線)", /const pts = isPnl \? \(srv \? srv\.pts : \[\]\) : all/.test(src) && /if \(isPnl && !srv\) \{/.test(src)
  && /\.map\(\(p\) => \(\{ t: p\.ts, v: p\.equity, b: p\.basis \|\| "equity" \}\)\)/.test(src));

// 啟動確認框:機器端證明只碰帳本裡的部位(回報 self_ledger === true)才講「你自己開的倉不會動」;舊 lib 不講(它會平)
ok("啟動確認框:只碰 Blave 的部位那一句只在 self_ledger === true 時出現(而且只給真錢;check_shell_start_box.js)", /own: r\.self_ledger === true, book: trBookBaseline\(r\),/.test(src) && /if \(o\.own && o\.real\) \{\n    \/\/ 統一[^\n]*\n    keep\.push\(t\(o\.pres \? "tr\.keep\.pres" : o\.book === "none" \? "tr\.keep\.ownFirst" : o\.book === "built" \? "tr\.keep\.ownBuilt" : "tr\.keep\.own"\)\);/.test(src));

console.log(red ? `\n${red} 項沒過` : "\n全部通過");
process.exit(red ? 1 : 0);
