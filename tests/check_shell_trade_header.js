// 自動下單頁首簡化(spec trade-header-simplify-2026-12-14)的判斷,從 trade.js 原文切出來跑:
//   trReroute / trSetupZ / trNoAmounts   解除連接後又連回來、金額還在 → 啟動下單能按(先存再啟動);金額全是 0 → 〔設定金額〕
//   trHeadSimple                         §7 那幾態寫成一行「狀態詞(含後果)· 原因」、tooltip 掛什麼;其餘各態照舊(null)
//   trZView                              只剩自己的策略程式要放行:原因併進狀態句,不另起原因行
//   trSelfOrdering                       本機主行程的 selfOrdering 優先,雲端看 runtime 回報的 self_ordering(R3)
//   trRecTip / trRefillGo / 頁首接線     執行中的對帳時間進 tooltip;金額全是 0、要重新設定金額時〔到策略組合設定〕(Wei 12-14 裁示 7);最多一顆主鈕;紅字佔狀態句那一格、原因不在就清
// 跑法:node tests/check_shell_trade_header.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8"), S = fs.readFileSync(path.join(R, "strings.js"), "utf8");
const a = src.indexOf("/* ── 純邏輯("), b = src.indexOf("/* ── 純邏輯到此");
if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊的標記");
globalThis.t = (k, v) => k + (v ? JSON.stringify(v) : "");
eval(src.slice(a, b).replace(/^const /gm, "var "));
const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", src.indexOf(")", i)); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };

const V = { binance: { credentials: true, pair: true, order: true, account: true } }, P = { paper: { credentials: true, pair: true, order: true, account: true } };
const UNB = { halted: true, reason: "exchange unbound (binance)", source: "web" };
const off = { reconciler: { alive: false }, daemon: { reconciler: { running: false } } }, live = { reconciler: { alive: true }, daemon: { reconciler: { running: true } } };
const rep = (o) => Object.assign({ venues: V, can_wait_start: true, config: { amounts: { trend: 500, grid: 0 }, exchanges: { trend: "", grid: "" } }, states: {}, halt: UNB }, off, o || {});

// ── trReroute / trSetupZ / trNoAmounts ──
ok("解除連接後又連回來、路由空著、有金額 → trReroute;不是 Z、啟動下單能按(trZView 全 false)",
  trReroute(rep()) === true && trNoAmounts(rep()) === false && JSON.stringify(trZView("halted", rep())) === JSON.stringify({ off: false, reason: null }));
ok("金額全是 0 → 不是 reroute、照舊 Z(停用);路由好了 → 不是 reroute;多帳戶主機(trade_accounts)不算;沒連交易所不算",
  trReroute(rep({ config: { amounts: { trend: 0 }, exchanges: { trend: "" } } })) === false && trNoAmounts(rep({ config: { amounts: { trend: 0 }, exchanges: { trend: "" } } })) === true
  && trReroute(rep({ config: { amounts: { trend: 500 }, exchanges: { trend: "binance" } } })) === false
  && trReroute(rep({ trade_accounts: [{ id: "binance", venue: "binance" }] })) === false && trReroute(rep({ trade_accounts: [], config: { amounts: { trend: 500, grid: 0 }, exchanges: { trend: "", grid: "" }, allocations: { trend: { binance: 500 } } } })) === false && trReroute(rep({ venues: {} })) === false);
ok("有一支還指到別家(換帳戶時路由沒清掉) → 不是 reroute,落 Z:啟動下單不會把替那一家設的金額存給現在這家",
  ["paper", "okx"].every((v) => { const r = rep({ config: { amounts: { trend: 500, grid: 0 }, exchanges: { trend: v, grid: "" } } }); return trReroute(r) === false && trNoAmounts(r) === true; })
  && trReroute(rep({ config: { amounts: { trend: 500, grid: 0 }, exchanges: { trend: "", grid: "paper" } } })) === false);
ok("這家下不了的金額不算能沿用(統一綁加密策略):不是 reroute",
  trReroute(rep({ venues: { president: V.binance }, config: { amounts: { c: 500 }, exchanges: { c: "" } }, states: { c: { symbol: "BTCUSDT" } } })) === false);
ok("trSetupZ:選了策略、金額全是 0(含路由空著的)→ true;有金額、一支都沒選、設定讀不到 → false",
  trSetupZ(rep({ config: { amounts: { a: 0, b: 0 }, exchanges: { a: "", b: "" } } })) === true && trSetupZ(rep({ config: { amounts: { a: 0 } } })) === true
  && trSetupZ(rep()) === false && trSetupZ(rep({ config: { amounts: {} } })) === false && trSetupZ(rep({ config: null })) === false);

// ── trHeadSimple:§7 那幾態 ──
const hs = (o, done) => trHeadSimple(rep(o), done || null);
ok("重新連接後、金額還在、下單程式沒在跑:「已暫停，停損也不執行」,tooltip 交易所停損單照常(真錢)",
  JSON.stringify(hs()) === JSON.stringify({ text: "tr.head.pausedAll", tip: "tr.head.stopTip" }), hs());
{ const appR = { reconciler: { alive: false, heartbeat_at: 9 }, daemon: { reconciler: { running: false, wanted: false } } };
  ok("…解除時對帳器被停掉、報告看起來像 Blave 重開過(rk app):照樣是這一行(排在重開之前,同 trHaltReasonBase);一般暫停遇到重開照舊(null)",
    trRestartKind(rep(appR)) === "app" && hs(appR).text === "tr.head.pausedAll"
    && hs(Object.assign({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, appR)) === null); }
ok("…模擬帳戶:沒有交易所端停損單,不出 tooltip", hs({ venues: P }).tip === null && hs({ venues: P }).text === "tr.head.pausedAll");
ok("…凍結:同一句;對帳器還活著時不算補路由(稽核 B12),改講要重新設定金額(平倉停損照走就不講停損也不執行)",
  hs({ halt: Object.assign({}, UNB, { freeze: true }) }).text === "tr.head.pausedAll" && hs(live).text === "tr.halted · tr.head.needAmt" && trReroute(rep(live)) === false);
ok("trExitsRun(稽核 M-3):對帳器活著、沒凍結、不是全停(holds_all)才算平倉停損照走;換帳戶在 holds_all 時寫停損也不執行",
  trExitsRun(rep(Object.assign({ halt: { halted: true, source: "desktop" } }, live))) === true
  && trExitsRun(rep(Object.assign({ halt: { halted: true, source: "desktop", holds_all: true } }, live))) === false
  && trExitsRun(rep(Object.assign({ halt: { halted: true, source: "desktop", freeze: true } }, live))) === false
  && trExitsRun(rep({ halt: { halted: true, source: "desktop" } })) === false
  && hs(Object.assign({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web", holds_all: true }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedAll");
ok("舊 lib(沒有等新訊號)不算補路由:照舊停用、到策略組合存一次;多帳戶主機不算清過帳本(trBookReset)",
  trReroute(rep({ can_wait_start: false })) === false && trBookReset(rep({ unbind_clears_book: true, trade_accounts: [{ id: "binance", venue: "binance" }] })) === false);
ok("重新連接後、金額全是 0:「已暫停，停損也不執行 · 要先設定金額」(Wei 12-15 簡化稽核 #1);還沒連回來(沒有交易所)照舊那句(null)",
  hs({ config: { amounts: { trend: 0 }, exchanges: { trend: "" } } }).text === "tr.head.pausedAll · tr.head.needAmt" && hs({ venues: {} }) === null);
ok("換金鑰後要確認帳戶:「…認不出是不是原來的帳戶」優先(重新連接也一樣)",
  hs({ account_guard: { book_hold: { venue: "binance", reason: "x", since: 1 } } }).text === "tr.head.acct");
ok("自己按的凍結暫停:「已暫停，停損也不執行」;不凍結、平倉照走:「已暫停 · 不開新倉，平倉停損照常」",
  hs(Object.assign({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedAll"
  && hs(Object.assign({ halt: { halted: true, source: "desktop" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedKeep");
ok("選了策略、金額全是 0:「已暫停，停損也不執行 · 要先設定金額」(主鈕〔到策略組合設定〕);有沒有 selfOrdering 都一樣",
  hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 0 }, exchanges: { a: "binance" } } }).text === "tr.head.pausedAll · tr.head.needAmt"
  && hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 0 }, exchanges: { a: "binance" } }, selfOrdering: true }).text === "tr.head.pausedAll · tr.head.needAmt");
ok("一支策略都沒選:不再有「你的策略程式下的單也被擋著」那句(Wei 12-15 裁示 8;空狀態照現行走〔選擇策略〕)",
  hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: {} } }) === null && hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: {} }, selfOrdering: true }) === null);
ok("換帳戶(venue rebind)同重新連接:下單程式沒在跑 → 已暫停，停損也不執行;在跑、沒凍結 → 平倉停損照常",
  hs({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }).text === "tr.head.pausedAll"
  && hs(Object.assign({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedKeep");
// 第一次接真實帳戶先暫停(first bind;字與排法照 designer first-connect-pause-copy-2026-12-29)
{ if (typeof globalThis.LANG === "undefined") globalThis.LANG = "zh";
  const FB = { halted: true, reason: "first bind with self-ordering schedules (binance)", source: "web" }, one = { config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, zero = { config: { amounts: { a: 0 }, exchanges: { a: "binance" } } }, none = { config: { amounts: {} } };
  const at = (...o) => hs(Object.assign({ halt: FB }, ...o)).text, W = "tr.head.bindWhy", ALL = "tr.head.pausedAll · " + W;
  ok("第一次接帳戶先暫停:有金額接 C、沒選策略與金額全是 0 接 B(不並排要先設定金額)、主機太舊接 D;下單程式在跑、沒凍結時狀態句換成平倉停損照常",
    at(one) === ALL + "tr.head.bindStart" && at(none) === ALL + "tr.head.bindAsk" && at(zero) === ALL + "tr.head.bindAsk" && at(none, { workspace_version: "2026-12-14" }) === ALL + "tr.head.bindUpd"
    && at(zero, { workspace_version: "2026-11-30-c" }) === ALL + "tr.head.bindUpd" && at(none, { workspace_version: "2026-12-14-s" }) === ALL + "tr.head.bindUpd" && at(none, { workspace_version: "2026-12-17" }) === ALL + "tr.head.bindAsk" && at(none, { workspace_version: "2026-12-29" }) === ALL + "tr.head.bindAsk"
    && at(one, { workspace_version: "2026-11-30" }) === ALL + "tr.head.bindStart" && at(one, live) === "tr.head.pausedKeep · " + W + "tr.head.bindStart", [at(one), at(none), at(zero), at(one, live)]);
  ok("…有金額但這家下不了:兩個出口都不通,只講原因;有金額沒路由照「要先設定金額」;帶停損單提示;解除了就沒有",
    at({ venues: { president: V.binance }, config: { amounts: { c: 500 }, exchanges: { c: "president" } }, states: { c: { symbol: "BTCUSDT" } } }) === ALL
    && at({ config: { amounts: { a: 5 }, exchanges: { a: "okx" } } }) === "tr.head.pausedAll · tr.head.needAmt" && hs(Object.assign({ halt: FB }, one)).tip === "tr.head.stopTip" && hs(Object.assign({}, one, { halt: {} })) === null);
  ok("trHaltFirstBind:只認開頭、要真的停著;主機重開停住時頁首講重開,不算", trHaltFirstBind({ halt: FB }) === true && !trHaltFirstBind({ halt: { ...FB, halted: false } }) && !trHaltFirstBind({ halt: { ...FB, reason: "x first bind" } }) && !trHaltFirstBind(rep()) && !trHaltFirstBind(null)
    && !trHaltFirstBind({ halt: FB, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }));
  ok("hd_first_bind:雲端視角、那一句看得到時記一次", /if \(!trFirstBindSeen && ro && !stopped && !quiet && !alc && !pendH && state === "halted" && TR\.open && TR\.view !== "po" && vis\.indexOf\(t\("tr\.head\.bindWhy"\)\) >= 0\) \{ trFirstBindSeen = true; trackFeature\("hd_first_bind"\); \}/.test(src) && (src.match(/hd_first_bind"\)/g) || []).length === 1);
  const own = (l, x) => trOwnRun(rep(Object.assign({ halt: {}, own_schedule: l }, none, x)));
  ok("放行之後(trOwnRun):沒有能下的金額、排程裡有策略 → run;讀不到 → blind;沒有排程、沒有這一欄、有金額、帳戶視圖 → 照舊",
    own(["g"]) === "run" && own(["g"], zero) === "run" && own(null) === "blind" && own([]) === null && own(undefined) === null && own(["g"], one) === null && own(null, one) === null && own(["g"], { __acct: "binance" }) === null);
  ok("…頁首取代整句(不接上次執行)、切換器同一個詞、讀不到就空著;啟動框兩處都接 F(看著一個帳戶的不接)",
    src.includes(': trOwnRun(r) ? { ...P(null, trOwnRun(r) === "run" ? t("tr.ownRun") : null), own: true }') && src.includes(': trOwnRun(r) === "run" ? "tr.ownRun" : trOwnRun(r) ? null : "tr.notStarted", fail);')
    && src.includes('!acct && trHaltFirstBind(r) ? [t("tr.startOwnToo")] : []') && src.includes('if (trHaltFirstBind(r)) lines.push(t("tr.startOwnToo"));')); }
ok("台灣期貨券商(群益、統一、永豐、富邦)沒有券商端停損單:不掛「交易所上的停損單照常有效」",
  ["capital", "president", "sinopac", "fubon"].every((v) => hs({ venues: { [v]: V.binance }, config: { amounts: { a: 5 }, exchanges: { a: v } }, states: { a: { symbol: "TXF" } }, halt: { halted: true, source: "desktop", freeze: true } }).tip === null));
ok("其餘各態照舊(null):重開停住、帳戶對不上(unexplained)、Bitget 跟單金鑰、結果不明、讀帳是空的、卡住三次、剛答完帳戶確認",
  [hs({ reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }),
    hs({ halt: Object.assign({}, UNB, { unexplained: [{ park_id: "p1" }] }) }),
    hs({ halt: { halted: true, reason: "[bitget_copy_trading_key] x", source: "reconciler" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }),
    hs({ halt: { halted: true, reason: "[order_unconfirmed_unparked] BTCUSDT: x", source: "reconciler" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }),
    hs(Object.assign({ halt: { halted: true, reason: "positions read back empty", source: "reconciler", holds_all: false }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)),
    hs(Object.assign({ halt: { halted: true, reason: "x", source: "hang_watch", holds_all: false }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)),
    hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, { venue: "binance", outcome: "kept" })].every((x) => x === null));
ok("沒暫停:null", trHeadSimple(rep({ halt: {} }), null) === null);

// ── 停損單那句照範圍裡接了哪幾家(= 網頁 pfExStopSay)──
{ const ven = (...l) => ({ venues: Object.fromEntries(l.map((v) => [v, V.binance])) }), multi = (l, x) => Object.assign({ venues: {}, trade_accounts: l.map((id) => (typeof id === "string" ? { id, bound: true, halt: {} } : id)) }, x);
  const EX = "tr.head.stopTip", HL = "tr.head.stopTipHl", MIX = "tr.head.stopTipHlMix", gone = (id) => ({ id, bound: false, halt: {} });
  const cases = [["只有 Hyperliquid", ven("hyperliquid"), null, HL], ["Hyperliquid＋OKX", ven("okx", "hyperliquid"), null, MIX], ["排第一的不是 Hyperliquid 也算到", ven("binance", "hyperliquid"), null, MIX],
    ["Hyperliquid＋統一:統一沒有券商端停損單,不寫「其他交易所的照常有效」", ven("hyperliquid", "president"), null, HL], ["Hyperliquid＋模擬", ven("hyperliquid", "paper"), null, HL], ["只有別家", ven("okx"), null, EX],
    ["只有台灣期貨", ven("president"), null, null], ["只有模擬", ven("paper"), null, null], ["一家都沒連:照舊通用那句", ven(), null, EX],
    ["加開的 Hyperliquid", multi(["hyperliquid", "hyperliquid__a2"]), null, HL], ["多帳戶混了別家", multi(["okx", "hyperliquid__a2"]), null, MIX], ["解除了的別家不算", multi([gone("okx"), "hyperliquid__a2"]), null, HL], ["解除了的 Hyperliquid 不算", multi(["okx", gone("hyperliquid__a2")]), null, EX],
    ["永豐＋Hyperliquid", multi(["sinopac", "hyperliquid__a2"]), null, HL], ["看著 Hyperliquid 那個帳戶", multi(["okx", "hyperliquid__a2"]), { id: "hyperliquid__a2" }, HL], ["看著 OKX 那個帳戶", multi(["okx", "hyperliquid__a2"]), { id: "okx" }, EX],
    ["帳戶視圖(還沒讀到帳也認得交易所)", multi(["okx", "hyperliquid__a2"], { __acct: "hyperliquid__a2" }), null, HL], ["帳戶視圖是永豐", multi(["sinopac", "hyperliquid__a2"], { __acct: "sinopac" }), null, null]];
  const bad = cases.filter(([, r, sc, want]) => trExStopSay(r, sc) !== want).map(([n, r, sc, want]) => [n, trExStopSay(r, sc), want]);
  ok("停損單那句:只有 Hyperliquid／混了別家／只有別家;台灣期貨與模擬不出;看著一個帳戶只算那一個", !bad.length, bad);
  ok("頁首的提示就是這一句", [["hyperliquid"], ["okx", "hyperliquid"], ["okx"], ["president"]].every((l, i) => { const h = hs(Object.assign({ halt: { halted: true, source: "desktop", holds_all: true }, config: { amounts: { a: 0 }, exchanges: { a: l[0] } } }, ven(...l))); return !!h && h.tip === [HL, MIX, EX, null][i]; })); }

// ── trZView:頁首不再出〔解除暫停〕(Wei 12-15 裁示 8)──
{ const zr = { venues: V, config: { amounts: { a: 0 }, exchanges: { a: "binance" } }, states: {}, halt: { halted: true, source: "desktop" } };
  ok("Z + 暫停:不出〔解除暫停〕(有沒有 selfOrdering／self_ordering 都一樣),原因照 Z 那句;沒有交易所的重開停止(B0)也不出(設計簡化複看 §1)",
    [zr, Object.assign({}, zr, { selfOrdering: true }), Object.assign({}, zr, { self_ordering: true })].every((x) => JSON.stringify(trZView("halted", x)) === JSON.stringify({ off: true, reason: "tr.startOffNoAmt" }))
    && trZView("noaccount", { venues: {}, config: { amounts: {} }, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }).release === undefined
    && typeof trSelfOrdering === "undefined"); }

// ── trRecTip / trRefillGo(純邏輯區外,照原文切) ──
{ const ctx = { t: globalThis.t, trMs, trStamp: (s) => "T" + s };
  const f = new Function(...Object.keys(ctx), cutF("trRecTip") + "; return trRecTip;")(...Object.values(ctx));
  ok("執行中:頂列 tooltip「上次對帳 {t}」;不是執行中、沒有快照不出", f("running", { last_reconcile: { ts: 1700000000 } }) === 'tr.head.recTip{"t":"T1700000000"}'
    && f("halted", { last_reconcile: { ts: 1700000000 } }) === "" && f("running", {}) === ""); }
{ let R0 = null; const ctx = { trReport: () => R0, trSetupZ, trUnrouted, trReroute, trMulti };
  const g = new Function(...Object.keys(ctx), cutF("trRefillGo") + "; return trRefillGo;")(...Object.values(ctx));
  const zv = { off: true };
  const at = (r, z0, p) => { R0 = r; return g("halted", z0 || zv, p || null); };
  const zero = rep({ config: { amounts: { a: 0 }, exchanges: { a: "binance" } } }), rebind = rep({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web" } });
  ok("Wei 12-14 裁示 7:〔到策略組合設定〕出在金額全是 0(舊 lib 也一樣,只是跳頁)、換交易所／缺路由要重新設定金額;重新連接後金額還在(trReroute)不出;啟動沒停用不出",
    at(zero) === true && at(Object.assign({}, zero, { can_wait_start: false })) === true && at(rebind) === true && at(rep()) === false
    && at(zero, { off: false }) === false && !/zv\.close|zv\.release/.test(cutF("trRefillGo"))
    && at(zero, zv, "tr.cloud.startPendAmounts") === false && (R0 = zero, g("dead", zv, null)) === false && at(Object.assign({}, zero, { trade_accounts: [{ id: "binance", venue: "binance" }] })) === false);
  ok("換交易所／缺路由要重新設定金額:狀態句「已暫停，停損也不執行 · 換了帳戶，金額要重新設定」;其他缺路由講還沒有對應的交易所",
    hs({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web" } }).text === "tr.head.pausedAll · tr.head.needAmt"
    && hs({ halt: { halted: true, source: "desktop", freeze: true } }).text === "tr.head.pausedAll · tr.head.needAmt"
    && trReroute(rebind) === false && trNoAmounts(rebind) === true); }

// ── trHeadBtn:頁首那顆鈕與原因句的 {btn} 同一份判斷(r2 稽核 M7)──
{ let R0 = null; const TR = { listLoaded: true, view: "tr", tab: "set", pending: null }, rows = [{ name: "a", locked: false }];
  if (typeof globalThis.LANG === "undefined") globalThis.LANG = "zh";   // trHaltReasonText 的句間接法與券商名(純邏輯區外的兩個)
  if (typeof globalThis.trVenueLabel === "undefined") globalThis.trVenueLabel = (v) => v;
  const ctx = { trReport: () => R0, TR, trFailStopped: () => false, trAmountsEdited: () => false, trPendKey: () => null, trZRows: () => rows, trZDraft: () => false, trPickOff: () => false,
    trZCase, trZGuide, TR_ZCASE_BTN, trZView, trAcctAsk, trStopSide, trStopSideNow, trRestartUnconfirmed, trHaltInFlight, trBtnLocked, trStartPending, trFirstReadPending: () => false, trDeadKind, trSetupZ, trUnrouted, trReroute, trMulti, trHaltFirstBind };
  const H = new Function(...Object.keys(ctx), [cutF("trGoView"), cutF("trZNow"), cutF("trRefillGo"), cutF("trHeadBtn")].join("\n") + "; return trHeadBtn;")(...Object.values(ctx));
  const UX = { halted: true, at: 1, source: "web", reason: "close all positions", unexplained: [{ park_id: "capital:TMF@1", venue: "capital", symbol: "TMF", at: 2, reason: "x" }] };
  const hr = (o) => rep(Object.assign({ halt: UX, config: { amounts: { a: 0 }, exchanges: { a: "binance" } } }, o));
  const key = (r) => { R0 = r; return H("halted").key; }, said = (r) => { R0 = r; return trHaltReasonText(r, null, () => H("halted").key); };
  const single0 = hr(), noPick = hr({ config: { amounts: {}, exchanges: {} } }), multi = hr({ trade_accounts: [{ id: "main" }] }), funded = hr({ config: { amounts: { a: 500 }, exchanges: { a: "binance" } } });
  ok("頁首那顆:單帳戶金額全是 0 =〔到策略組合設定〕、沒選策略 =〔選擇策略〕、多帳戶金額全是 0 =〔設定金額〕、有金額 =〔啟動下單〕",
    key(single0) === "tr.goCfgSet" && key(noPick) === "tr.pick" && key(multi) === "po.goAmounts" && key(funded) === "tr.start", [key(single0), key(noPick), key(multi), key(funded)]);
  ok("原因句「先核對再按「{btn}」」填的就是頁首那顆(四態各一)",
    said(single0).includes('tr.haltUnexplainedDo{"btn":"tr.goCfgSet"}') && said(noPick).includes('tr.haltUnexplainedDo{"btn":"tr.pick"}')
    && said(multi).includes('tr.haltUnexplainedDo{"btn":"po.goAmounts"}') && said(funded).includes('tr.haltUnexplainedDo{"btn":"tr.start"}'), [said(noPick), said(multi)]);
  const askR = hr({ account_guard: { book_hold: { venue: "binance", reason: "x", since: 1 } } }), ucR = hr({ config: { amounts: { a: 500 }, exchanges: { a: "binance" } }, reconciler: { alive: true, stopped: { reason: "machine_restart", at: 1, gated: false } } });
  ok("主鈕字不是啟動下單的那幾態(確認帳戶、重開沒確認停住的暫停下單):{btn} 照網頁 pfHaltUnxBtn 退回〔啟動下單〕",
    key(askR) === "tr.start" && key(ucR) === "tr.start" && (R0 = askR, H("halted").zg !== null), [key(askR), key(ucR)]);
  TR.tab = "pos";
  ok("部位分頁上了霧(沒選策略):頁首不出導引鈕,{btn} 是霧上那顆〔選擇策略〕,不是停用的啟動下單", key(noPick) === "tr.pick" && (R0 = noPick, H("halted").zg.btn === null && H("halted").zg.fogOn === true));
  TR.tab = "set";
  ok("接線:頁首畫鈕與兩處原因句都走 trHeadBtn(不另判)",
    /const zg = trHeadBtn\(state, gv, pend\)\.zg;/.test((cutF("trPaintHeadText") + cutF("trPaintHead"))) && (src.match(/trHaltReasonText\(\w+, TR\.acctDone, \(\) => trHeadBtn\(state\)\.key\)/g) || []).length === 2
    && !/trZView|goCfgSet/.test(cutF("trHaltReasonText"))); }

// ── 頁首接線(原文) ──
const trDescSegsF = new Function(cutF("trDescSegs") + "; return trDescSegs;")(), trHeadAlertF = new Function(cutF("trHeadAlert") + cutF("trWholeMoved") + "function trWholeInParts() { return null; }; return trHeadAlert;")();
const head = (cutF("trPaintHeadText") + cutF("trPaintHead"));
ok("最多一顆主鈕:啟動停用、旁邊有導引鈕時,停用的啟動下單藏起來;焦點先交給標題;頁首沒有〔解除暫停〕(Wei 12-15 裁示 8,r2 稽核建議 3 刪死碼)",
  /const lone = \(zv\.off && !!zg\.btn\) \|\| contOnly \|\| hlOnly;\n  if \(lone && document\.activeElement === b\) \$\("tr-h"\)\.focus\(\);\n  b\.hidden = lone;/.test(head)
  && !/trPaintGoRel|tr-go-rel|trAskRelease|trReleaseKind|trReleaseLive|"released"|zv\.release|zv\.close/.test(src) && /b\.disabled = false; b\.hidden = false;/.test(head)
  && !/cfgB/.test(head));   // 〔到策略組合設定〕只跳頁,不送指令:不跟啟動鈕共用停用條件
ok("〔到策略組合設定〕:trRefillGo 成立時頁首鈕換 tr.goCfgSet(實心)、按了走 trZGo('amt')(到策略組合、焦點在第一個金額格)、原因行收掉;本頁設定金額框與它的字拿掉",
  /const zg = trHeadBtn\(state, gv, pend\)\.zg;/.test(head)
  && /if \(trRefillGo\(state, zv, pend\)\) \{ zg\.btn = "tr\.goCfgSet"; zg\.fill = true; zg\.zc = "amt"; zg\.reason = null; \}/.test(cutF("trHeadBtn"))
  && /if \(kind === "amt" \|\| kind === "draft"\) \{ trFocusFirstAmt\(names\); return; \}/.test(cutF("trZGo")) && !/"setup"/.test(cutF("trZGo"))
  && !/trAskSaveStart\(from/.test(src) && !/tr\.setup\.ok|amt_inline_setup/.test(src.replace(/\/\/[^\n]*/g, "")) && !/"tr\.setup\.ok"/.test(S));
ok("狀態句的 tooltip:title＋可聚焦(過場中不掛);頂列那句不可聚焦、沒有虛線,上次對帳只接在切換器與帳戶觸發器的 title",
  /if \(hp\.tip && !pendH && !quiet\) \{ const hw = t\("tr\.halted"\), f0 = tx\.firstChild;\n\s*if \(f0 && f0\.nodeType === 3 && f0\.nodeValue\.indexOf\(hw\) === 0\) \{ const s0 = trEl\("span", "has-tip", hw\); s0\.title = hp\.tip; s0\.tabIndex = 0;/.test(head) && !/trRecTip|tabindex|txt\.classList/.test(cutF("trPaintHeadText")) && /trRecTip\(/.test(cutF("envPaintCell")) && /trRecTip\(/.test(cutF("trPaintAcctTrig"))
  && /const sc = r\.__acct \? null : trScopeAcct\(r\), hs = trHeadSimple\(r, TR\.acctDone, sc\), why = hs \? "" : trHaltReasonText\(r, TR\.acctDone, \(\) => trHeadBtn\(state\)\.key\);\n(?:[^\n]*\n){4}\s*p = hs \? P\(w, null, trHeadLeft\(hs\.text, sc \? trAcctLens\(r, sc\.id\) : r\)\) : rd \? P\(w, null, [^\n]*\) : P\(w, w, why\); p\.tip = hs \? hs\.tip : null;/.test(cutF("trStateParts")));
ok("啟動下單框:路由空著又有金額(trReroute)、這一輪還沒存過,或清過帳本還沒重新啟動(trBookReset)又不符合可補齊的條件(trResetClean)→ 開先存再啟動的框;一般的框也在框裡等 ack(trSaveStart)",
  /if \(!acct && \(\(trReroute\(r\) && !trRerouted\(TR\)\) \|\| \(trBookReset\(r\) && !trResetClean\(r\)\)\)\) \{\n/.test(cutF("trAskStart")) && /TR\.startUnread = null; trAskSaveStart\(opener, \{ changed: changed === true, err \}\); return;\n/.test(cutF("trAskStart"))
  && /return trSaveStart\(TR, \{ sending: null, cmd, how,/.test(cutF("trAskStart")) && !/trRun\(/.test(cutF("trAskStart")));
ok("trBookReset:HALT 還是解除連接那一筆、機器解除就清帳本 → true;舊 lib、別的暫停、沒暫停 → false",
  trBookReset(rep({ unbind_clears_book: true })) === true && trBookReset(rep({ unbind_clears_book: false })) === false && trBookReset(rep({ halt: { halted: true, source: "desktop" }, unbind_clears_book: true })) === false && trBookReset(rep({ halt: {}, unbind_clears_book: true })) === false);
ok("下單程式在跑(沒暫停)、路由空著:不算 reroute(照舊 Z 那句,不講「執行中」)", trReroute(rep({ halt: {}, reconciler: { alive: true } })) === false);
ok("頁首失敗句只換原因那一段(只收指令的失敗 src cmd;讀不到雲端那類提示照舊自己一行):狀態詞與後果照留",
  JSON.stringify(trDescSegsF("已暫停，停損也不執行 · 原因", "失敗")) === JSON.stringify([{ t: "已暫停，停損也不執行" }, { t: " · " }, { t: "失敗", c: "danger" }])
  && JSON.stringify(trDescSegsF("", "失敗")) === JSON.stringify([{ t: "失敗", c: "danger" }])
  && trHeadAlertF({ alertText: "x", alertSrc: "cmd" }) === "x" && trHeadAlertF({ alertText: "x", alertSrc: "unreach" }) === ""
  && /const alc = trHeadAlert\(TR_BAGS\[ENV\.cur\]\);/.test(head) && /if \(alc\) \{ tx\.textContent = ""; trDescSegs\(vis, alc, stale\)\.forEach/.test(head));
ok("{orders} en 寫「Buy SOL 500 USDT」:每筆句首大寫、逗號串;zh 照頓號(設計簡化複看 §4)",
  /return LANG === "zh" \? x : x\.charAt\(0\)\.toUpperCase\(\) \+ x\.slice\(1\);/.test(cutF("trCatchPlan")) && /const bare = bareArr\.slice\(0, 3\)\.join\(LANG === "zh" \? "、" : ", "\) \+ more;/.test(cutF("trCatchPlan")));
// 紅字:佔狀態句那一格、原因不在就清(真的跑 trAlert／trAlertShow／trPendingCheck 那兩行)
{ const desc = { cls: new Set(), classList: { toggle: (k, on) => (on ? desc.cls.add(k) : desc.cls.delete(k)) } }, alert = { hidden: true, textContent: "", dataset: {} };   // dataset:紅字槽記著上一句與來源(trAlertShow 的去重)
  const env = { $: (id) => (id === "tr-desc" ? desc : alert), srSay: () => {}, ENV: { cur: "local" } };
  const TRb = { alertText: "", alertWant: null, alertSrc: null, alertCode: null }; env.TR_BAGS = { local: TRb };
  const fns = new Function(...Object.keys(env), "TR", "trKindOf", "trRejectCode", cutF("trAlert") + cutF("trAlertCode") + cutF("trAlertShow") + cutF("trHeadAlert") + cutF("trDescSegs") + "; return { trAlert, trAlertCode };")(...Object.values(env), TRb, trKindOf, trRejectCode);
  fns.trAlert("tr.needsRouting.rejected", "running", TRb); fns.trAlertCode(TRb, { ok: false, kind: "rejected", error: "RuntimeError: NEEDS_ROUTING: 「a」 還沒有對應的交易所" });
  ok("指令失敗:不另開 #tr-alert 那一行(畫在狀態句的原因那一段)、紅字記著被拒的碼", alert.hidden === true && TRb.alertCode === "NEEDS_ROUTING");
  const pc = cutF("trPendingCheck"), line = pc.split("\n").find((l) => /alertCode === "NEEDS_ROUTING"/.test(l));
  const clear = (r) => new Function("TR", "trAlert", "trUnrouted", "trReport", line)(TRb, (x) => fns.trAlert(x, null, TRb), trUnrouted, () => r);
  clear(rep()); const still = TRb.alertText;
  clear(rep({ config: { amounts: { trend: 500 }, exchanges: { trend: "binance" } } }));
  ok("§5 ②:缺路由被拒的那句,路由還空著就留著;補上之後自己清", still === "tr.needsRouting.rejected" && TRb.alertText === "");
  fns.trAlert("tr.cloud.unreach", null, TRb, "unreach");
  ok("讀不到雲端那一則照舊自己一行(#tr-alert)", alert.hidden === false && alert.textContent === "tr.cloud.unreach"); fns.trAlert("", null, TRb);
  fns.trAlert("tr.cmdFailed", "running", TRb); fns.trAlertCode(TRb, { ok: false, error: "TIMEOUT" });
  clear(rep({ config: { amounts: { trend: 500 }, exchanges: { trend: "binance" } } }));
  ok("…別的失敗不歸這條清(沒有碼)", TRb.alertText === "tr.cmdFailed" && TRb.alertCode === null);
  // 多帳戶整機啟動部分成功那句(稽核 desktop-ma-r2 R-P3-b):沒起來的帳戶後來也起來(trRecAll)才清;別的指令換了字就不歸它清
  const hl = pc.split("\n").find((l) => /TR\.heldPart && trRecAll\(TR\.st\)/.test(l)) || "";
  const clearH = (all) => new Function("TR", "trAlert", "trRecAll", hl)(TRb, (x) => fns.trAlert(x, null, TRb), () => all);
  fns.trAlert("macct.heldOther", null, TRb); TRb.heldPart = true;
  clearH(false); const keptH = TRb.alertText; clearH(true);
  const goneH = TRb.alertText === "" && TRb.heldPart === false;
  fns.trAlert("macct.heldOther", null, TRb); TRb.heldPart = true; fns.trAlert("tr.cmdFailed", "running", TRb); clearH(true);
  ok("R-P3-b 部分成功那句:還有帳戶沒起來就留著、全部起來就清;被別句換掉後不歸它清", !!hl && keptH === "macct.heldOther" && goneH && TRb.alertText === "tr.cmdFailed"); fns.trAlert("", null, TRb); }
// 字串:兩語都在、zh 照 spec §7 逐字
{ const zh = S.slice(S.indexOf("\n  zh: {")), en = S.slice(S.indexOf("\n  en: {"), S.indexOf("\n  zh: {"));
  const g = (blk, k) => (blk.match(new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"')) || [])[1];
  const ZH = { "tr.head.pausedAll": "已暫停，停損也不執行", "tr.head.pausedKeep": "已暫停 · 不開新倉，平倉停損照常", "tr.head.needAmt": "要先設定金額",
    "tr.head.acct": "已暫停，停損也不執行 · 認不出是不是原來的帳戶", "tr.head.stopTip": "交易所上的停損單照常有效。", "tr.head.stopTipHl": "Blave 沒在 Hyperliquid 掛停損單。", "tr.head.stopTipHlMix": "Blave 沒在 Hyperliquid 掛停損單，其他交易所的照常有效。", "env.st.autoPaused": "已暫停",
    "tr.reroute.halfNotSent": "金額已存，啟動沒有成功：指令沒有送到。", "tr.opt.catchBookReset": "解除連接時清過帳本，算不出要補的單。", "tr.startUnsure": "還不確定有沒有啟動。",
    "tr.goCfgSet": "到策略組合設定", "tr.reroute.half": "金額已存，啟動沒有成功：{why}", "tr.reuse.plan": "沿用解除連接前的金額，合計 {total}，下到{venue}。", "tr.reuse.toPo": "到策略組合改",
    "tr.reuse.waitOnly": "現在不會下單，等新訊號才進場。", "tr.opt.catchNow": "現在{orders}", "tr.opt.waitNow": "訊號換方向前不下單", "tr.opt.catchNoneNow": "現在沒有要補的單", "tr.head.noVenue": "已暫停 · 還沒連接交易所",
    "tr.head.bindWhy": "連接帳戶時先停住，可能有策略照排程下單。", "tr.head.bindAsk": "要開始就跟 agent 說。", "tr.head.bindStart": "按「啟動下單」，照排程的策略也會一起開始。",
    "tr.head.bindUpd": "先更新雲端主機，再跟 agent 說要開始。", "tr.ownRun": "有策略照排程執行", "tr.startOwnToo": "照排程的策略也會一起開始。" };
  const GONE = ["tr.opt.catchNone", "tr.opt.noOrdersNow", "minv.release", "tr.release", "tr.releaseClose", "tr.releasing", "tr.releaseHint", "tr.relTitle", "tr.relBody", "tr.relAuto", "tr.relSelfCode", "tr.relNotNow", "tr.relCloseGo",
    "tr.relX1Title", "tr.relX1TitleN", "tr.relX1Lead", "tr.relX1BodyN", "tr.relX2Title", "tr.relX2TitleN", "tr.relX2Lead", "tr.relX2BodyN", "tr.reuse.planN", "tr.reuse.saved", "tr.reuse.edit", "tr.reuse.stack", "tr.setup.zero", "tr.setup.ok", "tr.head.selfOnly", "tr.head.pausedAllZ", "tr.head.refill", "tr.head.refillRoute", "tr.restartStoppedLocalZH", "tr.startOffNoAmtRelease", "tr.startOffNoAmtReleaseClose"];
  ok("spec 與簡化稽核的句子逐字(zh),en 也都有;拿掉的字(本頁設定金額框、框內改金額、解除暫停那幾句)兩邊都不在", GONE.every((k) => src.indexOf('"' + k + '"') < 0 && S.indexOf('"' + k + '"') < 0) && g(en, "tr.goCfgSet") === "Set Up in Portfolio" && g(en, "tr.head.stopTipHl") === "Blave places no stop orders on Hyperliquid." && g(en, "tr.head.stopTipHlMix") === "Blave places no stop orders on Hyperliquid. Those on other exchanges stay active." && g(en, "tr.head.needAmt") === "Set amounts first" && g(en, "tr.reuse.toPo") === "Edit in Portfolio"
    && g(en, "tr.reuse.plan") === "Using your amounts from before you disconnected: {total} in total, on {venue}." && g(en, "tr.reuse.waitOnly") === "No orders now. Trading starts on the next signal."
    && g(en, "tr.opt.catchNow") === "Now: {orders}" && g(en, "tr.opt.waitNow") === "No orders until the signal flips"
    && g(en, "tr.opt.catchNoneNow") === "Nothing to catch up on now" && g(en, "tr.head.pausedAll") === "Paused, stops won’t run either"
    && g(en, "tr.head.acct") === "Paused, stops won’t run either · Can’t tell if this is the same account" && g(en, "tr.head.noVenue") === "Paused · No exchange connected" && Object.keys(ZH).every((k) => g(zh, k) === ZH[k] && !!g(en, k)), Object.keys(ZH).filter((k) => g(zh, k) !== ZH[k] || !g(en, k))); }
console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
