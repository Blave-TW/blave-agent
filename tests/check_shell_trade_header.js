// 自動下單頁首簡化(spec trade-header-simplify-2026-12-14)的判斷,從 trade.js 原文切出來跑:
//   trReroute / trSetupZ / trNoAmounts   解除連接後又連回來、金額還在 → 啟動下單能按(先存再啟動);金額全是 0 → 〔設定金額〕
//   trHeadSimple                         §7 那幾態寫成一行「狀態詞(含後果)· 原因」、tooltip 掛什麼;其餘各態照舊(null)
//   trZView                              只剩自己的策略程式要放行:原因併進狀態句,不另起原因行
//   trSelfOrdering                       本機主行程的 selfOrdering 優先,雲端看 runtime 回報的 self_ordering(R3)
//   trRecTip / trSetupGo / 頁首接線      執行中的對帳時間進 tooltip;〔設定金額〕開本頁的框;最多一顆主鈕;紅字佔狀態句那一格、原因不在就清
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
  trReroute(rep()) === true && trNoAmounts(rep()) === false && JSON.stringify(trZView("halted", rep())) === JSON.stringify({ off: false, release: false, reason: null }));
ok("金額全是 0 → 不是 reroute、照舊 Z(停用);路由好了 → 不是 reroute;多帳戶主機(trade_accounts)不算;沒連交易所不算",
  trReroute(rep({ config: { amounts: { trend: 0 }, exchanges: { trend: "" } } })) === false && trNoAmounts(rep({ config: { amounts: { trend: 0 }, exchanges: { trend: "" } } })) === true
  && trReroute(rep({ config: { amounts: { trend: 500 }, exchanges: { trend: "binance" } } })) === false
  && trReroute(rep({ trade_accounts: [] })) === false && trReroute(rep({ venues: {} })) === false);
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
ok("…凍結:同一句;對帳器還活著時不算補路由(稽核 B12),照舊那句(null)",
  hs({ halt: Object.assign({}, UNB, { freeze: true }) }).text === "tr.head.pausedAll" && hs(live) === null && trReroute(rep(live)) === false);
ok("trExitsRun(稽核 M-3):對帳器活著、沒凍結、不是全停(holds_all)才算平倉停損照走;換帳戶在 holds_all 時寫停損也不執行",
  trExitsRun(rep(Object.assign({ halt: { halted: true, source: "desktop" } }, live))) === true
  && trExitsRun(rep(Object.assign({ halt: { halted: true, source: "desktop", holds_all: true } }, live))) === false
  && trExitsRun(rep(Object.assign({ halt: { halted: true, source: "desktop", freeze: true } }, live))) === false
  && trExitsRun(rep({ halt: { halted: true, source: "desktop" } })) === false
  && hs(Object.assign({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web", holds_all: true }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedAll");
ok("舊 lib(沒有等新訊號)不算補路由:照舊停用、到策略組合存一次;多帳戶主機不算清過帳本(trBookReset)",
  trReroute(rep({ can_wait_start: false })) === false && trBookReset(rep({ unbind_clears_book: true, trade_accounts: [] })) === false);
ok("重新連接後、金額全是 0:「已暫停，停損也不執行 · 還沒有策略設定金額」;還沒連回來(沒有交易所)照舊那句(null)",
  hs({ config: { amounts: { trend: 0 }, exchanges: { trend: "" } } }).text === "tr.head.pausedAllZ" && hs({ venues: {} }) === null);
ok("換金鑰後要確認帳戶:「…認不出是不是原來的帳戶」優先(重新連接也一樣)",
  hs({ account_guard: { book_hold: { venue: "binance", reason: "x", since: 1 } } }).text === "tr.head.acct");
ok("自己按的凍結暫停:「已暫停，停損也不執行」;不凍結、平倉照走:「已暫停 · 不開新倉，平倉停損照常」",
  hs(Object.assign({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedAll"
  && hs(Object.assign({ halt: { halted: true, source: "desktop" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedKeep");
ok("選了策略、金額全是 0(有沒有自己下單的策略都一樣):「已暫停，停損也不執行 · 還沒有策略設定金額」(主鈕〔設定金額〕,設計實作審查必改 6)",
  hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 0 }, exchanges: { a: "binance" } } }).text === "tr.head.pausedAllZ"
  && hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 0 }, exchanges: { a: "binance" } }, selfOrdering: false }).text === "tr.head.pausedAllZ");
ok("一支策略都沒選、機器上有自己下單的策略:「已暫停 · 你的策略程式下的單也被擋著」;沒有自己下單的策略不出這句",
  hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: {} } }).text === "tr.head.selfOnly"
  && (hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: {} }, selfOrdering: false }) || {}).text !== "tr.head.selfOnly");
ok("換帳戶(venue rebind)同重新連接:下單程式沒在跑 → 已暫停，停損也不執行;在跑、沒凍結 → 平倉停損照常",
  hs({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }).text === "tr.head.pausedAll"
  && hs(Object.assign({ halt: { halted: true, reason: "venue rebind (paper evicted)", source: "web" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)).text === "tr.head.pausedKeep");
ok("台灣期貨券商(群益、統一、永豐)沒有券商端停損單:不掛「交易所上的停損單照常有效」",
  ["capital", "president", "sinopac"].every((v) => hs({ venues: { [v]: V.binance }, config: { amounts: { a: 5 }, exchanges: { a: v } }, states: { a: { symbol: "TXF" } }, halt: { halted: true, source: "desktop", freeze: true } }).tip === null));
ok("其餘各態照舊(null):重開停住、帳戶對不上(unexplained)、Bitget 跟單金鑰、結果不明、讀帳是空的、卡住三次、剛答完帳戶確認",
  [hs({ reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }),
    hs({ halt: Object.assign({}, UNB, { unexplained: [{ park_id: "p1" }] }) }),
    hs({ halt: { halted: true, reason: "[bitget_copy_trading_key] x", source: "reconciler" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }),
    hs({ halt: { halted: true, reason: "[order_unconfirmed_unparked] BTCUSDT: x", source: "reconciler" }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }),
    hs(Object.assign({ halt: { halted: true, reason: "positions read back empty", source: "reconciler", holds_all: false }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)),
    hs(Object.assign({ halt: { halted: true, reason: "x", source: "hang_watch", holds_all: false }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, live)),
    hs({ halt: { halted: true, source: "desktop", freeze: true }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } }, { venue: "binance", outcome: "kept" })].every((x) => x === null));
ok("沒暫停:null", trHeadSimple(rep({ halt: {} }), null) === null);

// ── trZView:只剩自己的策略程式 → 原因併進狀態句 ──
{ const zr = { venues: V, config: { amounts: { a: 0 }, exchanges: { a: "binance" } }, states: {}, halt: { halted: true, source: "desktop" } };
  ok("Z + 暫停 + 有自己下單的策略:出〔解除暫停〕、不另起原因行(reason null);沒有自己下單的策略:不出、原因行照舊",
    JSON.stringify(trZView("halted", zr)) === JSON.stringify({ off: true, release: true, reason: null })
    && JSON.stringify(trZView("halted", Object.assign({}, zr, { selfOrdering: false }))) === JSON.stringify({ off: true, release: false, reason: "tr.startOffNoAmt" })); }

// ── trSelfOrdering ──
ok("selfOrdering(本機主行程)優先;雲端看 self_ordering;都沒有 = 照現行(true);只認嚴格 false",
  trSelfOrdering({ self_ordering: false }) === false && trSelfOrdering({ self_ordering: true }) === true && trSelfOrdering({ selfOrdering: true, self_ordering: false }) === true
  && trSelfOrdering({ selfOrdering: false, self_ordering: true }) === false && trSelfOrdering({}) === true && trSelfOrdering({ self_ordering: 0 }) === true && trSelfOrdering(null) === true);

// ── trRecTip / trSetupGo(純邏輯區外,照原文切) ──
{ const ctx = { t: globalThis.t, trMs, trStamp: (s) => "T" + s };
  const f = new Function(...Object.keys(ctx), cutF("trRecTip") + "; return trRecTip;")(...Object.values(ctx));
  ok("執行中:頂列 tooltip「上次對帳 {t}」;不是執行中、沒有快照不出", f("running", { last_reconcile: { ts: 1700000000 } }) === 'tr.head.recTip{"t":"T1700000000"}'
    && f("halted", { last_reconcile: { ts: 1700000000 } }) === "" && f("running", {}) === ""); }
{ let R0 = null; const ctx = { trReport: () => R0, trSetupZ };
  const g = new Function(...Object.keys(ctx), cutF("trSetupGo") + "; return trSetupGo;")(...Object.values(ctx));
  const z = { config: { amounts: { a: 0 } }, can_wait_start: true }, zv = { off: true, release: false };
  R0 = z; const yes = g("halted", zv, null);
  R0 = Object.assign({}, z, { can_wait_start: false }); const oldLib = g("halted", zv, null);
  R0 = z;
  ok("〔設定金額〕開本頁的框:暫停中、金額全是 0、不在等回報、機器懂等新訊號(有解除暫停也一樣,它退成次鈕);其餘(尚未啟動、會平倉那顆、等回報、舊 lib)照舊",
    yes === true && oldLib === false && g("dead", zv, null) === false && g("halted", { off: true, release: true }, null) === true && g("halted", { off: true, release: true, close: true }, null) === false && g("halted", zv, "tr.cloud.startPendAmounts") === false); }

// ── 頁首接線(原文) ──
const trDescSegsF = new Function(cutF("trDescSegs") + "; return trDescSegs;")(), trHeadAlertF = new Function(cutF("trHeadAlert") + "; return trHeadAlert;")();
const head = cutF("trPaintHead");
ok("最多一顆主鈕:啟動停用、旁邊有解除暫停(不會平倉的那顆)或導引鈕時,停用的啟動下單藏起來;焦點先交給標題",
  /const lone = zv\.off && \(\(zv\.release && !zv\.close\) \|\| !!zg\.btn\);\n  if \(lone && document\.activeElement === b\) \$\("tr-h"\)\.focus\(\);\n  b\.hidden = lone;/.test(head)
  && /trPaintGoRel\(zv\.release, zv\.noStart \|\| \(zv\.off && !zv\.close && !setupGo\), zv\.close\);/.test(head) && /b\.disabled = false; b\.hidden = false;/.test(head)
  && /const cfgB = \$\("tr-go-cfg"\); if \(cfgB\) cfgB\.disabled = setupGo && \(ubRun \|\| busy \|\| !usable\);/.test(head));
ok("〔設定金額〕在本頁開框:trSetupGo 成立時頁首鈕換 po.goAmounts(實心)、原因行收掉;trZGo('setup') 開 trAskSaveStart 並記 amt_inline_setup",
  /const setupGo = trSetupGo\(state, zv, pend\);\n  if \(setupGo\) \{ zg\.btn = "po\.goAmounts"; zg\.fill = true; zg\.zc = "setup"; zg\.reason = null; \}/.test(head)
  && /if \(TR\.pending \|\| \(TR\.ub && TR\.ub\.state === "run"\) \|\| \(from && from\.disabled\)\) return;\n\s*trackFeature\("amt_inline_setup"\);\n\s*if \(typeof presFirstGate === "function"\) presFirstGate\(\(\) => trAskSaveStart\(from, "setup"\), from\); else trAskSaveStart\(from, "setup"\);/.test(cutF("trZGo")));
ok("狀態句的 tooltip:title＋可聚焦(過場中不掛);頂列執行中掛上次對帳",
  /if \(hp\.tip && !TR\.pending\) \{ const hw = t\("tr\.halted"\), f0 = tx\.firstChild;\n\s*if \(f0 && f0\.nodeType === 3 && f0\.nodeValue\.indexOf\(hw\) === 0\) \{ const s0 = trEl\("span", "has-tip", hw\); s0\.title = hp\.tip; s0\.tabIndex = 0;/.test(head) && /tbTip = trRecTip\(state, hr\)/.test(head)
  && /const hs = trHeadSimple\(r, TR\.acctDone\);\n\s*p = hs \? P\(w, null, hs\.text\) : P\(w, w, trHaltReasonText\(r, TR\.acctDone\)\); p\.tip = hs \? hs\.tip : null;/.test(cutF("trStateParts")));
ok("啟動下單框:路由空著又有金額(trReroute)、這一輪還沒存過,或清過帳本還沒重新啟動(trBookReset)→ 開先存再啟動的框;一般的框也在框裡等 ack(trSaveStart)",
  /if \(\(trReroute\(r\) && !trRerouted\(TR\)\) \|\| trBookReset\(r\)\) \{ trAskSaveStart\(opener, "reroute"\); return; \}/.test(cutF("trAskStart"))
  && /return trSaveStart\(TR, \{ sending: null, cmd, how,/.test(cutF("trAskStart")) && !/trRun\(/.test(cutF("trAskStart")));
ok("trBookReset:HALT 還是解除連接那一筆、機器解除就清帳本 → true;舊 lib、別的暫停、沒暫停 → false",
  trBookReset(rep({ unbind_clears_book: true })) === true && trBookReset(rep({ unbind_clears_book: false })) === false && trBookReset(rep({ halt: { halted: true, source: "desktop" }, unbind_clears_book: true })) === false && trBookReset(rep({ halt: {}, unbind_clears_book: true })) === false);
ok("下單程式在跑(沒暫停)、路由空著:不算 reroute(照舊 Z 那句,不講「執行中」)", trReroute(rep({ halt: {}, reconciler: { alive: true } })) === false);
ok("頁首失敗句只換原因那一段(只收指令的失敗 src cmd;讀不到雲端與 CTPro 那類帶鈕的提示照舊自己一行):狀態詞與後果照留",
  JSON.stringify(trDescSegsF("已暫停，停損也不執行 · 原因", "失敗")) === JSON.stringify([{ t: "已暫停，停損也不執行" }, { t: " · " }, { t: "失敗", c: "danger" }])
  && JSON.stringify(trDescSegsF("", "失敗")) === JSON.stringify([{ t: "失敗", c: "danger" }])
  && trHeadAlertF({ alertText: "x", alertSrc: "cmd" }) === "x" && trHeadAlertF({ alertText: "x", alertSrc: "unreach" }) === "" && trHeadAlertF({ alertText: "x", alertSrc: "ctpro" }) === ""
  && /const alc = trHeadAlert\(TR_BAGS\[ENV\.cur\]\);/.test(head) && /if \(alc\) \{ tx\.textContent = ""; trDescSegs\(vis, alc\)\.forEach/.test(head));
// 紅字:佔狀態句那一格、原因不在就清(真的跑 trAlert／trAlertShow／trPendingCheck 那兩行)
{ const desc = { cls: new Set(), classList: { toggle: (k, on) => (on ? desc.cls.add(k) : desc.cls.delete(k)) } }, alert = { hidden: true, textContent: "" };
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
  ok("…別的失敗不歸這條清(沒有碼)", TRb.alertText === "tr.cmdFailed" && TRb.alertCode === null); }
// 字串:兩語都在、zh 照 spec §7 逐字
{ const zh = S.slice(S.indexOf("\n  zh: {")), en = S.slice(S.indexOf("\n  en: {"), S.indexOf("\n  zh: {"));
  const g = (blk, k) => (blk.match(new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"')) || [])[1];
  const ZH = { "tr.head.pausedAll": "已暫停，停損也不執行", "tr.head.pausedAllZ": "已暫停，停損也不執行 · 還沒有策略設定金額", "tr.head.pausedKeep": "已暫停 · 不開新倉，平倉停損照常",
    "tr.head.acct": "已暫停，停損也不執行 · 認不出是不是原來的帳戶", "tr.head.selfOnly": "已暫停 · 你的策略程式下的單也被擋著", "tr.head.stopTip": "交易所上的停損單照常有效。",
    "tr.reuse.unbind": "沿用解除連接前的金額", "env.st.autoPaused": "已暫停", "tr.reroute.halfNotSent": "金額已存，啟動沒有成功：指令沒有送到。",
    "tr.setup.zero": "至少一支策略要填大於 0 的金額。", "tr.opt.catchBookReset": "解除連接時清過帳本，算不出要補的單。", "tr.startUnsure": "還不確定有沒有啟動。", "tr.reuse.edit": "改金額", "tr.setup.ok": "存金額並啟動", "tr.reroute.half": "金額已存，啟動沒有成功：{why}" };
  ok("spec §7、§3 的句子逐字(zh),en 也都有;tr.reuse.saved 已拿掉(Wei 12-14 裁示 B3:只有解除連接才沿用)", !/tr\.reuse\.saved/.test(src) && !/"tr\.reuse\.saved"/.test(S) && Object.keys(ZH).every((k) => g(zh, k) === ZH[k] && !!g(en, k)), Object.keys(ZH).filter((k) => g(zh, k) !== ZH[k] || !g(en, k))); }
console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
