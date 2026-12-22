// CTPro 送單的電腦版這一側(spec ctpro-desktop-2026-11-14 §13 E;設計 ctpro-desktop-d1-2026-12-12 v2)。不起 Electron、不連網。
//   0. 開關:main.js 與 trade.js 的 CTPRO_BROKERS 同值;停用的判斷式兩邊同一句
//   1. 本機通知(main.js p1FromState):停用 = ctpro_lag+why ctpro_disabled 或 ctpro_off → P1 ctpro_off;ctpro_lag 只有 p1 那列叫;解除的不叫
//   2. 頁首與停用框(trade.js):開關空 = 什麼都不出;停用列每個商品取最新、解除的不算;連續下單才出 ③④;指令失敗那句在時讓它
//   3. 事件列:停用 P1 紅字加附註、恢復一列;沒跟上 P2／P1／跟上
//   4. 埋點 ctpro_off_shown 在外殼白名單、只送一次;新字串兩語都有
// 跑法:node tests/check_shell_ctpro.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell");
const mainSrc = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), tradeSrc = fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8");
let red = 0; const later = []; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const J = JSON.stringify;

// 0. 開關與判斷式
const mf = /^const CTPRO_BROKERS = (\[[^\]\n]*\]);$/m.exec(mainSrc), tf = /^const CTPRO_BROKERS = (\[[^\]\n]*\]);$/m.exec(tradeSrc);
ok("0 main.js 與 trade.js 都有 CTPRO_BROKERS,值相同", !!mf && !!tf && J(JSON.parse(mf[1])) === J(JSON.parse(tf[1])), [mf && mf[1], tf && tf[1]]);
ok("0 開關填三家(群益、統一、永豐;Wei 12-22 開永豐)", !!mf && J(JSON.parse(mf[1])) === J(["capital", "president", "sinopac"]), mf && mf[1]);
{ const lo = /^OPEN = \(([^)\n]*)\)$/m.exec(fs.readFileSync(path.join(__dirname, "..", "lib", "ctpro_route.py"), "utf8"));
  const lib = lo ? lo[1].split(",").map((x) => x.trim().replace(/^venue_traits\./, "").toLowerCase()).filter(Boolean) : null;
  const left = ["CTPRO_LATER", "trCtpLater", "tr-ctp-later"].filter((w) => tradeSrc.includes(w) || mainSrc.includes(w));
  ok("0 外殼開關 = lib/ctpro_route.OPEN(拿掉一家時舊外殼由 lib 擋);「還沒開放」的停用列(CTPRO_LATER)已拿掉",
    !!lib && !!mf && J(lib) === J(JSON.parse(mf[1])) && !left.length, [lib, left]); }
{ const c0 = { trReport: () => null }; vm.createContext(c0);
  vm.runInContext(/const trCtpLibReady = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\nvar CTPRO_BROKERS = ['capital'];\n"
    + /const trCtproOn = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + /const trCtpRouted = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n"
    + /const trCtpVisible = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var "), c0);
  const vis = (cl) => vm.runInContext("trCtpVisible(" + J({ ctpro_local: cl }) + ", 'capital')", c0);
  ok("0b lib 的 B_READY 還關著(ctpro_local.lib_ready 不是 true、舊 runtime 沒這欄):入口不出;已經走 CTPro 的照舊看得到;lib 好了才出",
    !vis({ route: null }) && !vis({ route: null, lib_ready: false }) && vis({ route: null, lib_ready: true })
    && vis({ route: { venue: "capital", on: true }, lib_ready: false }) && !vm.runInContext("trCtpVisible(null, 'capital')", c0)); }
{ const fnSrc = /function ctproLibReady\(\) \{[\s\S]*?\n\}/.exec(mainSrc)[0];
  const run = (text) => { const c1 = { fs: { readFileSync: () => { if (text === null) throw new Error("ENOENT"); return text; } }, path, WS: "/ws" };
    vm.createContext(c1); vm.runInContext(fnSrc + "\nthis.r = ctproLibReady();", c1); return c1.r; };
  const cases = { on: ["B_READY = True\n", true], off: ["B_READY = False\n", false], missing: [null, false], two: ["B_READY = True\nB_READY = False\n", false],
    doc: ['"""\nB_READY = True\n"""\nB_READY = False\n', false], spelling: ["B_READY=True\n", false], comment: ["B_READY = True  # on\n", false],
    indented: ["    B_READY = True\n", false], prose: ['"""B_READY: notes"""\nB_READY = True\n', true] };
  const bad = Object.entries(cases).filter(([, [txt, want]]) => run(txt) !== want).map(([k]) => k);
  ok("0b 主行程讀 lib 的 B_READY:行首原樣、全檔一行、是 True 才算(同 runtime ctpro_local.lib_ready,稽核 R6-2)", !bad.length, bad);
  ok("0b 主行程:開新路徑(folder／check／start)也要 lib 的 B_READY", mainSrc.includes("const ctNew = (op, o) => ctproLibReady() && (op === \"folder\"")); }
const mp = /^const p1CtproOff = (\(e\) => .*);$/m.exec(mainSrc), tp = /^const trCtproOff = (\(e\) => .*);$/m.exec(tradeSrc);
ok("0 停用的判斷式兩邊同一句(認 ctpro_off,也認 ctpro_lag + why ctpro_disabled)", !!mp && !!tp && mp[1] === tp[1], [mp && mp[1], tp && tp[1]]);
{ const f = eval(tp[1]);
  ok("0 判斷式:兩種寫法都認,沒跟上與別的 why 不認", f({ kind: "ctpro_off" }) && f({ kind: "ctpro_lag", why: "ctpro_disabled" })
    && !f({ kind: "ctpro_lag" }) && !f({ kind: "ctpro_lag", why: "write_failed" }) && !f({ kind: "order_unconfirmed", why: "ctpro_disabled" }) && !f(null)); }

// 1. 本機通知
{ const a = mainSrc.indexOf("const P1_TYPES"), b = mainSrc.indexOf("function p1Sync()");
  const c = { app: { getPath: () => "/nonexistent" }, path, uiLang: "zh", tmLabels: { prod_TMF: "微台", prod_MXF: "小台" }, CTPRO_BROKERS: ["capital"] };
  vm.createContext(c); vm.runInContext(mainSrc.slice(a, b).replace(/^const /gm, "var ").replace(/^let /gm, "var "), c);
  const NOW = 1_800_000_000, R = (errs) => ({ halt: { halted: false }, order_errors: errs, venues: {} });
  const pick = (errs) => c.p1FromState(R(errs), { halt: 0, err: 0 }, NOW).show;
  const off = { ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "ctpro_disabled", p1: true, note: "連續下單", error: "x" };
  let s = pick([off]);
  ok("1 停用那列 → 一則 ctpro_off,帶 root", s.length === 1 && s[0].type === "ctpro_off" && s[0].payload.root === "TMF", s);
  s = pick([{ ts: NOW - 20, symbol: "MXF", exchange: "capital", kind: "ctpro_off" }]);
  ok("1 將來的 kind ctpro_off 也是 ctpro_off", s.length === 1 && s[0].type === "ctpro_off" && s[0].payload.root === "MXF", s);
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", p1: false, why: "write_failed" },
    { ts: NOW - 15, symbol: "MXF", exchange: "capital", kind: "ctpro_lag", p1: true }]);
  ok("1 沒跟上:過寬限那列(P2)不叫、滿 10 分鐘那列叫 ctpro_lag", s.length === 1 && s[0].type === "ctpro_lag" && s[0].payload.root === "MXF", s);
  s = pick([Object.assign({}, off, { released: true, released_at: "x" })]);
  ok("1 已解除(CTPro 重新啟用)的那列不叫", s.length === 0, s);
  s = pick([{ ts: NOW - 5, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", p1: true, why: "recovered_short", held: 1, target: 2 }]);
  ok("1 恢復後帳上跟檔案不同(why recovered_short,Wei 12-14):叫 P1,另一型 ctpro_short,帶帳上與目標", s.length === 1 && s[0].type === "ctpro_short" && s[0].payload.root === "TMF"
    && s[0].payload.held === 1 && s[0].payload.target === 2, s);
  ok("1 通知字:{held}／{tgt} 帶正負號,負號 U+2212(UX 稽核 F5)", c.p1Fill("Holds {held}, target {tgt}.", { held: 1, target: -2 }) === "Holds +1, target \u22122.");
  s = pick([Object.assign({}, off, { again: true })]);
  ok("1 再寫一次的停用列(again:路徑關掉又打開、被擠掉後補回)不再叫", s.length === 0, s);
  c.CTPRO_BROKERS = [];
  s = pick([off, { ts: NOW - 15, symbol: "MXF", exchange: "capital", kind: "ctpro_lag", p1: true }]);
  ok("1 開關名單外的券商:停用與沒跟上都不叫(也不落成一般拒單)", s.length === 0, s);
  const routedR = { halt: { halted: false }, order_errors: [off], venues: {}, ctpro_local: { route: { venue: "capital", on: true } } };
  s = c.p1FromState(routedR, { halt: 0, err: 0 }, NOW).show;
  ok("1 開關清空、這台已經走 CTPro(路徑開著):停用照叫(Wei 12-14)", s.length === 1 && s[0].type === "ctpro_off", s);
  c.CTPRO_BROKERS = ["capital"];
  ok("1 通知 60 秒節流照商品分:同一輪兩個商品停用兩則都叫", /\(e\.type === "ctpro_off" \|\| e\.type === "ctpro_lag" \|\| e\.type === "ctpro_short" \|\| e\.type === "ctpro_over" \|\| e\.type === "ctpro_mismatch" \|\| e\.type === "ctpro_reentered"\) && e\.payload && e\.payload\.root \? ":" \+ e\.payload\.root : ""\);/.test(mainSrc));
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "unexplained", p1: true, held: 3, target: 2 }]);
  ok("1 多出曝險每小時提醒(why unexplained):另一型 ctpro_over,帶帳上與目標,不落成「沒跟上」", s.length === 1 && s[0].type === "ctpro_over"
    && s[0].payload.root === "TMF" && s[0].payload.held === 3 && s[0].payload.target === 2, s);
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "unexplained", p1: true, over: false, held: -1, target: 2 }]);
  ok("1 對不上但不是比目標多(over false):另一型 ctpro_mismatch,帶帳上與目標", s.length === 1 && s[0].type === "ctpro_mismatch"
    && s[0].payload.held === -1 && s[0].payload.target === 2, s);
  { const STR = new Function(fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), en = (k) => STR.en[k];
    ok("1 主行程英文預設字 = 定稿(ev_ctpro_over 標題與內文、mismatch 內文)", mainSrc.includes('ev_ctpro_over: ' + JSON.stringify(en("ctp.evOver")))
      && mainSrc.includes('ev_ctpro_over_n: ' + JSON.stringify(en("ctp.notifOverNote")))
      && mainSrc.includes('ev_ctpro_mismatch_n: ' + JSON.stringify(en("ctp.notifMismatchNote").replace(/ Reminded hourly until it matches\.$/, "")))
      && !/ev_ctpro_over_nonum_n|ev_ctpro_mismatch_roll_n/.test(mainSrc)); }
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "unexplained", p1: true, over: true, held: 3, target: 2, far: 1, n: 2 }]);
  ok("1 多出曝險帶口數:payload 有 n,目標換成 far(內文「平掉多的 n 口」)", s.length === 1 && s[0].type === "ctpro_over" && s[0].payload.n === 2 && s[0].payload.target === 1, s);
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "unexplained", p1: true, over: true, held: 3, target: 2 }]);
  ok("1 舊列沒有 n(只在 ctpro-test 出現過):通知內文照帳上減檔案目標算口數,{n} 由 p1Fill 代入", !!s[0] && s[0].payload.n === 1 && s[0].payload.target === 2
    && mainSrc.includes('.replace(/\\{n\\}/g, () => (Number.isInteger(p.n) ? String(p.n) : ""))'), s);
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "manual_short", p1: false, state: "reentered", held: 0, target: 2 }]);
  ok("1 手動平倉後照策略重新進場(manual_short、state reentered;Wei 12-18 要推播):型別 ctpro_reentered、P2 推播不亮紅點,標題代入商品",
    s.length === 1 && s[0].type === "ctpro_reentered" && s[0].payload.root === "TMF" && c.p2Notify(s[0]) && c.P1_TYPES.includes("ctpro_reentered"), s);
  // 帳戶設定檔讀不到滿 10 分鐘(manager/reconciler kind ctpro_owner_unknown,稽核 int025 P3-B):自己一型、P1 亮紅點,不是「下單失敗」;解除的不叫
  s = pick([{ ts: NOW - 20, symbol: "TXF,MXF,TMF", exchange: "capital", kind: "ctpro_owner_unknown", error: "帳戶設定檔讀不到，Blave 停止改台指期口數。" }]);
  ok("1 帳戶設定檔讀不到:型別 ctpro_owner_unknown(在 P1_TYPES、P1_ERR_KINDS),P1 不是 P2,不是 order_error",
    s.length === 1 && s[0].type === "ctpro_owner_unknown" && !c.p2Notify(s[0]) && c.P1_TYPES.includes("ctpro_owner_unknown")
    && c.P1_ERR_KINDS.includes("ctpro_owner_unknown") && !s[0].payload.root, s);
  s = pick([{ ts: NOW - 20, symbol: "TXF,MXF,TMF", exchange: "capital", kind: "ctpro_owner_unknown", released: true }]);
  ok("1 …讀回來解除的那列不叫", !s.length, s);
  s = pick([{ ts: NOW - 20, symbol: "TXF,MXF,TMF", exchange: "binance", kind: "ctpro_owner_unknown" }]);
  ok("1 …不是 CTPro 券商、這台也沒走 CTPro 的不叫", !s.length, s);
  { const STR3 = new Function(fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
    ok("1 …通知英文預設字 = .po 定稿(ctp.evOwner／ctp.notifOwnerNote),renderer 給同兩個 key,標題不接商品字串",
      mainSrc.includes("ev_ctpro_owner_unknown: " + JSON.stringify(STR3.en["ctp.evOwner"]))
      && mainSrc.includes("ev_ctpro_owner_unknown_n: " + JSON.stringify(STR3.en["ctp.notifOwnerNote"]))
      && STR3.en["ctp.evOwner"] === "Can’t read account settings: Taiwan index futures lots on hold"
      && STR3.zh["ctp.evOwner"] === "讀不到帳戶設定檔，台指期停止改口數"
      && STR3.zh["ctp.notifOwnerNote"] === "CTPro 照最後的口數守著，沒有停損出場。要平倉，先按「暫停下單」，在 CTPro 關掉「交易進行中」，再到期貨商平。"
      && STR3.en["ctp.notifOwnerNote"] === "CTPro holds the last lots, and no stop will exit. To close, press “Pause Trading”, turn off “交易進行中” (trading on) in CTPro, then close at the broker."
      && STR3.zh["ctp.evOwnerNote"] === STR3.zh["ctp.notifOwnerNote"] && STR3.en["ctp.evOwnerNote"] === STR3.en["ctp.notifOwnerNote"]
      && tradeSrc.includes('ev_ctpro_owner_unknown: t("ctp.evOwner"), ev_ctpro_owner_unknown_n: t("ctp.notifOwnerNote"),')
      && mainSrc.includes('e.type !== "ctpro_off" && e.type !== "ctpro_owner_unknown" ? " · " + sym : ""')); }
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "manual_short", p1: false, state: "lowered", held: 0, target: 0 }]);
  ok("1 …其他三種狀態(lowered 等)照舊不叫", !s.some((x) => x.type.startsWith("ctpro")), s);
  { const STR2 = new Function(fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
    ok("1 重新進場通知的英文預設字 = .po(ctp.evReentered／ctp.evReenteredNote;UX 稽核 F6)、兩個月份那句 = ctp.evMismatchNoteRoll",
      mainSrc.includes("ev_ctpro_reentered: " + JSON.stringify(STR2.en["ctp.evReentered"]))
      && mainSrc.includes("ev_ctpro_reentered_n: " + JSON.stringify(STR2.en["ctp.evReenteredNote"]))
      && mainSrc.includes("ev_ctpro_mismatch: " + JSON.stringify(STR2.en["ctp.evMismatch"]))
      && mainSrc.includes("ev_ctpro_mismatch_n: " + JSON.stringify(STR2.en["ctp.notifMismatchNote"]))
      && mainSrc.includes("ev_ctpro_over: " + JSON.stringify(STR2.en["ctp.evOver"]))
      && !STR2.en["ctp.evManualNote"] && !STR2.zh["ctp.evManualNote"]);
    s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "manual_short", p1: false, state: "reentered", held: 0, target: 2 }]);
    ok("1 重新進場通知帶寫給 CTPro 的口數(payload target,{tgt})", s[0] && s[0].payload.target === 2, s);
    ok("1 通知的 variant 那一行與內文查表維持原樣(CTPro 不另加 variant;兩個月份那句只在事件列)",
      /const variant = hang \? "_hang" :[^\n]*\n[^\n]*clock \? "_" \+ clock : "";/.test(mainSrc) && mainSrc.includes('tmLabels["ev_" + e.type + (variant || protect) + "_n"]')); }
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "manual_short", p1: false, held: 0, target: 0 }]);
  ok("1 手動平倉改帳(why manual_short,P2):不叫", !s.some((x) => x.type.startsWith("ctpro")), s);
  // api 稽核:manual_short 不是 reentered 一律 quiet,列上帶了 p1 也不叫成「沒跟上」(= api ctpro_manual_short P3)
  s = pick([{ ts: NOW - 20, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", why: "manual_short", p1: true, state: "lowered", held: 0, target: 0 },
    { ts: NOW - 19, symbol: "MXF", exchange: "capital", kind: "ctpro_lag", why: "manual_short", p1: true, held: 0, target: 0 }]);
  ok("1 …manual_short 帶 p1 true、state 不是 reentered(或沒帶):照樣不叫,不落成 ctpro_lag", !s.some((x) => x.type.startsWith("ctpro")), s);
  s = pick([{ ts: NOW - 20, symbol: "BTCUSDT", exchange: "okx", error: "boom" }]);
  ok("1 對照:一般拒單照舊 order_error", s.length === 1 && s[0].type === "order_error", s);
  ok("1 兩型是 P1 型別、但不從 events 來", ["ctpro_lag", "ctpro_off"].every((ty) => c.P1_TYPES.includes(ty) && !c.P1_EVENT_TYPES.includes(ty)));
  ok("1 通知字:{file} 換成訊號檔名、{prod} 換成商品名;root 認不得兩格留空",
    c.p1Fill("CTPro 停用了 {file}", { root: "TMF" }) === "CTPro 停用了 Blave_TMF" && c.p1Fill("{prod}不會再跟口數，平倉也一樣。", { root: "TMF" }) === "微台不會再跟口數，平倉也一樣。"
    && c.p1Fill("CTPro 停用了 {file}", {}) === "CTPro 停用了 ");
  ok("1 停用那則標題已帶檔名、帳戶設定檔那則講三個商品,都不再接「· 標的」", /title \+ \(sym && e\.type !== "ctpro_off" && e\.type !== "ctpro_owner_unknown" \? " · " \+ sym : ""\)/.test(mainSrc));
  ok("1 主行程的英文預設字與畫面交的字都有兩型的標題、內文與三個商品名",
    ["ev_ctpro_off:", "ev_ctpro_off_n:", "ev_ctpro_lag:", "ev_ctpro_lag_n:", "prod_TXF:", "prod_MXF:", "prod_TMF:"].every((k) => mainSrc.includes(k) && tradeSrc.includes(k))); }

// 2／3. 畫面:純邏輯段的 trCtproOffRows,加上頁首、停用框、事件列(DOM 換成假的)
const el = (tag, cls, text) => { const n = { tag, className: cls || "", kids: [], text: text == null ? "" : String(text), id: "", type: "",
  append(...xs) { xs.forEach((x) => n.kids.push(typeof x === "string" ? { tag: "#text", text: x, kids: [] } : x)); }, appendChild(x) { n.kids.push(x); return x; },
  addEventListener(ev, fn) { n.on = fn; } }; return n; };
const flatText = (n) => (n.text || "") + (n.kids || []).map(flatText).join("");
const cut = (start, endMark) => { const i = tradeSrc.indexOf(start); const j = tradeSrc.indexOf(endMark, i); return tradeSrc.slice(i, j); };
// libReady:workspace lib 的 B_READY(狀態檔 ctpro_local.lib_ready)。這一段的案例都是「開關裡有券商、lib 也好了」;
// 沒好時入口不出那一半在下面「0b」直接拿真的 trCtpLibReady 測
const mkCtx = (brokers, libReady = true) => {
  const c = { t: (k, v) => k + (v ? J(v) : ""), trEl: el, document: { createDocumentFragment: () => el("frag") }, boxes: [], tracked: [], alerts: [],
    trMs: (x) => (typeof x === "number" ? x * 1000 : null), fmtDur: (sec) => Math.round(sec) + "s", LANG: "zh" };
  c.confirmBox = (o) => c.boxes.push(o); c.trackFeature = (n) => c.tracked.push(n);
  vm.createContext(c);
  c.trVenueIds = (r) => Object.keys((r && r.venues) || {});
  c.trVenueId = () => "capital";
  c.caplTodo = (items) => Object.assign(el("ol", "pres-todo"), { items: items.map(([a, b]) => [typeof a === "string" ? a : a.text, b || null]) });
  c.trLiveEntry = (r, id) => (r && r.live && r.live[id]) || null;
  c.trTwFutCanon = (k) => ({ TM2701: "TMF", MTX2701: "MXF" })[k] || k;
  c.trSigned = (p) => (p.side === "short" ? -p.size : p.size);
  const pure = cut("/* CTPro 送單(只在 Windows 電腦版", "\nconst TR_CTPRO_CHURN") + "\n" + /const TR_CTPRO_CHURN = [^\n]*/.exec(tradeSrc)[0] + "\n" + /const trCtproChurn = [^\n]*/.exec(tradeSrc)[0];
  vm.runInContext(pure.replace(/const CTPRO_BROKERS = \[[^\]]*\];/, "var CTPRO_BROKERS = " + J(brokers) + ";").replace(/^const /gm, "var ")
    + "\n" + cut("const TR_CTPRO_PROD = ", "let trCtproOffSeen").replace(/^const /gm, "var ") + "\nvar trCtproOffSeen = false;\n" + /const trCtpSign = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n"
    + ["TR_CTP_PRE", "trCtpHome", "TR_ACCT_SCOPED_RE"].map((k) => new RegExp("^const " + k + " = [^\\n]*", "m").exec(tradeSrc)[0].replace(/^const /, "var ")).join("\n") + "\n" + /function trAcctVenue\([^\n]*/.exec(tradeSrc)[0] + "\n"
    + cut("function trEvCount(", "// 策略段") + cut("function trCtproEvRow(", "function trOvEvents(") + "\nthis.lagRows = trCtproLagRows; this.lagText = trCtproLagText; this.checkBox = trCtproCheckBox; this.rows = trCtproOffRows; this.box = trCtproOffBox; this.text = trCtproOffText; this.ev = trCtproEvRow; this.short = trCtproShortRows; this.shortBox = trCtproShortBox; this.shortText = trCtproShortText;", c);
  if (libReady) c.trCtpLibReady = () => true;
  return c;
};
{ const off = (sym, ts, extra) => Object.assign({ ts, symbol: sym, exchange: "capital", kind: "ctpro_lag", why: "ctpro_disabled", p1: true, note: "連續下單" }, extra || {});
  const shut = mkCtx([]), on = mkCtx(["capital"]);
  const V = { capital: {}, president: {} };
  const rep = { venues: V, order_errors: [off("TMF", 10), off("TMF", 20, { note: "" }), off("MXF", 15), off("TXF", 5, { released: true }),
    off("TMF", 30, { exchange: "president" }), { ts: 40, symbol: "MXF", exchange: "capital", kind: "ctpro_lag", p1: true }] };
  ok("2 開關空:停用列一列都不算(頁首、停用框都不出)", shut.rows(rep).length === 0);
  const rows = on.rows(rep);
  ok("2 開關有群益:每個商品取最新那列、解除的不算、別家券商不算、一般沒跟上不算;照 TXF／MXF／TMF 排",
    J(rows.map((e) => e.symbol + ":" + e.ts)) === J(["MXF:15", "TMF:20"]), rows.map((e) => e.symbol + ":" + e.ts));
  ok("2 解除連接了(券商不在已連接的帳戶):停用列不算", on.rows(Object.assign({}, rep, { venues: { president: {} } })).length === 0);
  ok("2 頁首那句:好幾個檔用複數句,最後一項前接 listAnd;一個檔用單數句", on.text(rows) === 'ctp.alertOffN{"file":"Blave_MXFctp.listAndBlave_TMF","prod":"tr.txfProd.mxfctp.listAndtr.txfProd.tmf"}'
    && on.text(rows.slice(1)) === 'ctp.alertOff{"file":"Blave_TMF","prod":"tr.txfProd.tmf"}', on.text(rows));
  ok("2 三項:前兩項用 listSep、最後一項前 listAnd", vm.runInContext("trCtproList(['A','B','C'])", on) === "Actp.listSepBctp.listAndC");
  // 停用框
  on.TR_BAGS = { local: { st: { report: { venues: V, live: { capital: { ok: true, positions: {} } }, order_errors: [off("TMF", 10, { target: 0 })] } } } };
  on.box("opener"); let bx = on.boxes.pop();
  const extraText = (b) => b.extra.kids.map((k) => k.className + "|" + k.text);
  const steps = (b) => { const ol = b.extra.kids.find((k) => k.className === "pres-todo"); return ol ? ol.items : null; };
  ok("2 停用框(連續下單):①off1 ③off3,接廠商恢復步驟(.pres-todo;帳上等於目標時四步、沒有 rec6);不再有「救不回」與 chkManual;只有一顆〔關閉〕",
    J(bx.lines) === J(["ctp.off1", "ctp.off3"]) && J(steps(bx)) === J([["ctp.rec1", null], ['ctp.rec2{"file":"Blave_TMF"}', null], ['ctp.rec3{"file":"Blave_TMF"}', "ctp.rec3sub"], ["ctp.rec5", null]])
    && extraText(bx).length === 1 && bx.single === true && bx.ok === "set.close"
    && bx.title === 'ctp.offTitle{"file":"Blave_TMF"}', bx);
  const L2 = { capital: { ok: true, positions: { TM2701: { side: "long", size: 2 } } }, president: { ok: true, positions: { TM2701: { side: "long", size: 5 } } } };
  on.TR_BAGS = { local: { st: { report: { venues: V, live: L2, order_errors: [off("TMF", 10, { target: 0 })] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框 ②:帳上跟目標不同才出,帶正負號;只算那一家(別家的口數不加進來)", J(bx.lines) === J(["ctp.off1", 'ctp.off2{"prod":"tr.txfProd.tmf","held":"+2","tgt":"0"}', "ctp.off3"]), bx.lines);
  ok("2 停用框:② 出現時恢復步驟最後多一步,在開交易 rec5 之後(甲版);目標是 0 → 帳戶區按「清」rec6Zero(補／清 12-14),副行是「庫存」前提 invSub(ctpro-check6 12-20)",
    J(steps(bx).slice(-2)) === J([["ctp.rec5", null], ["ctp.rec6Zero", "ctp.invSub"]]), steps(bx));
  on.TR_BAGS = { local: { st: { report: { venues: V, live: L2, last_reconcile: { target: { TMF: 45000 } }, ctpro_local: { written: { TMF: { target: 1, at: 1 } } }, order_errors: [off("TMF", 10, { target: 0 })] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框 ②:目標取 Blave 最後寫進檔案的口數(ctpro_local.written),不讀 last_reconcile.target(單位不是口)", bx.lines[1] === 'ctp.off2{"prod":"tr.txfProd.tmf","held":"+2","tgt":"+1"}', bx.lines);
  ok("2 停用框:一個商品、目標不是 0 → 按「補」並核對補單口數 {diff}(目標減帳上,帶正負號)", J(steps(bx).slice(-1)) === J([['ctp.rec6Leadctp.rec6{"diff":"−1"}', "ctp.rec6sub"]]), steps(bx));
  on.TR_BAGS = { local: { st: { report: { venues: V, live: { capital: { ok: true, positions: { TM2701: { side: "long", size: 2 }, MTX2701: { side: "short", size: 1 } } } },
    ctpro_local: { written: { TMF: { target: 1, at: 1 }, MXF: { target: 0, at: 1 } } }, order_errors: [off("TMF", 10), off("MXF", 11)] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框:目標不是 0 與是 0 的商品都有 → 兩句都出(補在前、清在後;補照舊 rec6sub、清換 invSub)", J(steps(bx).slice(-2)) === J([['ctp.rec6Leadctp.rec6{"diff":"−1"}', "ctp.rec6sub"], ["ctp.rec6Zero", "ctp.invSub"]]), steps(bx));
  on.TR_BAGS = { local: { st: { report: { venues: V, live: { capital: { ok: true, positions: { TM2701: { side: "long", size: 2 }, MTX2701: { side: "short", size: 1 } } } },
    ctpro_local: { written: { TMF: { target: 3, at: 1 }, MXF: { target: -2, at: 1 } } }, order_errors: [off("TMF", 10), off("MXF", 11)] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框:好幾個商品目標都不是 0 → 通則句 rec6N(不逐一列 diff)", J(steps(bx).slice(-1)) === J([["ctp.rec6Leadctp.rec6N", "ctp.rec6sub"]]), steps(bx));
  on.TR_BAGS = { local: { st: { report: { venues: V, live: { capital: { ok: false } }, order_errors: [off("TMF", 10, { target: 0 })] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框 ②:帳戶讀不到 → 不出(不講成 0 口)", J(bx.lines) === J(["ctp.off1", "ctp.off3"]), bx.lines);
  on.TR_BAGS = { local: { st: { report: { venues: V, order_errors: [off("TMF", 10, { note: "", by: "log" })] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框:日誌認出的(by log、沒有 note)只會是防呆那行 → 照連續下單出完整框", J(bx.lines) === J(["ctp.off1", "ctp.off3"]) && steps(bx) && steps(bx).length === 4, bx.lines);
  on.TR_BAGS = { local: { st: { report: { venues: V, order_errors: [off("TMF", 10), off("MXF", 11)] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框好幾個檔:①③ 用複數句;恢復步驟的檔名串起來、第 2 步多一句「做幾次」", J(bx.lines) === J(["ctp.off1N", "ctp.off3N"])
    && J(steps(bx)[1]) === J(['ctp.rec2{"file":"Blave_MXFctp.listAndBlave_TMF"}', "ctp.rec2subN"]), [bx.lines, steps(bx)]);
  on.TR_BAGS = { local: { st: { report: { venues: V, order_errors: [off("TMF", 10, { note: "", by: "db" }), off("MXF", 11, { note: "", by: "db" })] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框好幾個檔、原因不是連續下單:①b 複數句", J(bx.lines) === J(["ctp.off1bN"]), bx.lines);
  on.TR_BAGS = { local: { st: { report: { venues: V, order_errors: [off("TMF", 10, { note: "", by: "db" })] } } } };
  on.box("opener"); bx = on.boxes.pop();
  ok("2 停用框(原因不是連續下單):①換 off1b,不出 ③ 與恢復步驟(沒測過)", J(bx.lines) === J(["ctp.off1b"]) && extraText(bx).length === 0, bx);
  on.TR_BAGS = { local: { st: { report: { venues: V, order_errors: [] } } } };
  on.box("opener");
  ok("2 已經恢復了才按〔怎麼處理〕:不開框", on.boxes.length === 0);
  ok("2 停用框不再有「救不回」的過渡句與 TODO(廠商步驟已落地)", !/ctp\.offWait|TODO\(ctpro-vendor\)/.test(tradeSrc) && !/TODO\(ctpro-vendor\)|救不回/.test(fs.readFileSync(path.join(SHELL, "..", "lib", "ctpro_route.py"), "utf8")));
  // 頁首:那段原文拿出來跑(假的 trAlert)
  const head = cut("  // CTPro 停用了策略(本機視角)", "  trAlertShow();\n");
  const runHead = (brokers, env, alertSrc, report) => {
    const c = mkCtx(brokers); c.TR = { alertSrc }; c.ro = env === "cloud"; c.trReport = () => report; c.trHlLost = () => [];
    c.trAlert = (text, want, bag, src) => { c.alerts.push([text, src || null]); c.TR.alertSrc = text ? src || "cmd" : null; };
    vm.runInContext("(function () { const ro = this.ro;\n" + head + "\n}).call(this);", c); return c; };
  const R1 = { venues: V, order_errors: [off("TMF", 10)] };
  let h = runHead([], "local", null, R1);
  ok("2 頁首:開關空、沒有路徑 → 不寫、不埋", h.alerts.length === 0 && h.tracked.length === 0);
  h = runHead([], "local", null, Object.assign({}, R1, { ctpro_local: { route: { venue: "capital", on: true } } }));
  ok("2 頁首:開關空、這台已經走 CTPro → 照寫停用句(Wei 12-14)", h.alerts.length === 1 && h.alerts[0][1] === "ctpro", h.alerts);
  h = runHead(["capital"], "local", null, R1);
  ok("2 頁首:開關有群益、有停用 → 寫狀態句(src ctpro)、埋 ctpro_off_shown", h.alerts.length === 1 && h.alerts[0][1] === "ctpro" && J(h.tracked) === J(["ctpro_off_shown"]), h.alerts);
  h = runHead(["capital"], "local", "cmd", R1);
  ok("2 頁首:指令失敗那句在 → 讓它(不蓋)", h.alerts.length === 0);
  h = runHead(["capital"], "cloud", null, R1);
  ok("2 頁首:雲端視角不出(CTPro 只在這台電腦)", h.alerts.length === 0);
  h = runHead(["capital"], "local", "ctpro", { venues: V, order_errors: [off("TMF", 10, { released: true })] });
  ok("2 頁首:恢復了 → 收掉自己那句", h.alerts.length === 1 && h.alerts[0][0] === "", h.alerts);
  h = runHead(["capital"], "local", "unreach", { order_errors: [] });
  ok("2 頁首:沒有停用 → 不動別人的句子", h.alerts.length === 0);
  ok("2 〔怎麼處理〕只接在 CTPro 那兩句後面、熱區 44(.hit44sq);停用句開停用框、恢復後對不上那句開自己的框",
    /if \(\(S\.alertSrc === "ctpro" \|\| S\.alertSrc === "ctpro_short" \|\| S\.alertSrc === "ctpro_lag"\) && S\.alertText\) \{[^\n]*\n\s+const short = S\.alertSrc === "ctpro_short", lag = S\.alertSrc === "ctpro_lag";\n\s+const b = trEl\("button", "btn-quiet hit44sq", t\(lag \? "ctp\.checkBtn" : "ctp\.offHow"\)\);[^\n]*\n\s+b\.addEventListener\("click", \(\) => \{ if \(lag\) \{ trackFeature\("ctpro_lag_check"\); trCtproCheckBox\(b\); \} else if \(short\) trCtproShortBox\(b\); else trCtproOffBox\(b\); \}\);/.test(tradeSrc));
  // 恢復後帳上跟目標不同(why recovered_short,Wei 12-14;設計 12-14「恢復第 4–6 步」)
  { const sh = (sym, ts, extra) => Object.assign({ ts, symbol: sym, exchange: "capital", kind: "ctpro_lag", p1: true, why: "recovered_short", held: 1, target: 2 }, extra || {});
    const R = { venues: V, live: { capital: { ok: true, positions: { TM2701: { side: "long", size: 1 } } } }, ctpro_local: { written: { TMF: { target: 3, at: 1 } } },
      order_errors: [sh("TMF", 10), sh("MXF", 11, { released: true }), off("TXF", 12), sh("TXF", 13), { ts: 14, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", p1: true }] };
    const rs = on.short(R);
    ok("2 恢復後對不上的列:沒解除的、不在停用中的商品;一般沒跟上不算", J(rs.map((e) => e.symbol)) === J(["TMF"]), rs);
    on.rep = R; on.trReport = () => R;
    ok("2 頁首那句:帳上每輪從帳戶讀、目標從寫進檔案的口數(不是列上記的舊值)", on.shortText(rs) === 'ctp.alertShort{"prod":"tr.txfProd.tmf","held":"+1","tgt":"+3"}', on.shortText(rs));
    ok("2 頁首那句:好幾個檔用複數句", /^ctp\.alertShortN/.test(on.shortText([sh("MXF", 1), sh("TMF", 2)])));
    on.TR_BAGS = { local: { st: { report: R } } };
    on.shortBox("opener"); const sb = on.boxes.pop();
    ok("2 〔怎麼處理〕打開的框:標題 shortTitle、② 一句、兩步(甲版:開交易 rec5、補 rec6＋rec6sub)、一顆〔關閉〕",
      sb.title === "ctp.shortTitle" && J(sb.lines) === J(['ctp.off2{"prod":"tr.txfProd.tmf","held":"+1","tgt":"+3"}']) && J(sb.extra.items) === J([["ctp.rec5", null], ['ctp.rec6Leadctp.rec6{"diff":"+2"}', "ctp.rec6sub"]])
      && sb.single === true, sb);
    const hs = runHead(["capital"], "local", null, R);
    ok("2 頁首:有停用就只講停用(停用 > 恢復後對不上)", hs.alerts.length === 1 && hs.alerts[0][1] === "ctpro", hs.alerts);
    const hs2 = runHead(["capital"], "local", null, Object.assign({}, R, { order_errors: [sh("TMF", 10)] }));
    ok("2 頁首:沒有停用、有恢復後對不上 → 那一句(src ctpro_short)", hs2.alerts.length === 1 && hs2.alerts[0][1] === "ctpro_short", hs2.alerts);
    const hs3 = runHead(["capital"], "local", "ctpro_short", Object.assign({}, R, { order_errors: [sh("TMF", 10, { released: true })] }));
    ok("2 頁首:對上了(那列解除)→ 收掉自己那句", hs3.alerts.length === 1 && hs3.alerts[0][0] === "", hs3.alerts); }
  { // 紅字槽每輪重畫:同一句同一來源不重建〔怎麼處理〕(停用框關掉時焦點要回到同一顆鈕)
    const slot = el("p"); slot.dataset = {}; let tc = "";
    Object.defineProperty(slot, "textContent", { get: () => tc + slot.kids.map(flatText).join(""), set: (v) => { tc = String(v); slot.kids = []; } });
    const c = mkCtx(["capital"]); c.$ = () => slot; c.ENV = { cur: "local" }; c.TR_BAGS = { local: { alertSrc: "ctpro", alertText: "X" } };
    vm.runInContext(cut("function trAlertShow() {", "\n/* kind:") + "\nthis.show = trAlertShow;", c);
    c.show(); const b1 = slot.kids.find((k) => k.tag === "button"); c.show(); const b2 = slot.kids.find((k) => k.tag === "button");
    c.TR_BAGS.local.alertText = "Y"; c.show(); const b3 = slot.kids.find((k) => k.tag === "button");
    c.TR_BAGS.local = { alertSrc: "unreach", alertText: "U" }; c.show(); const u = [slot.textContent, slot.hidden, slot.kids.some((k) => k.tag === "button")];
    // 指令的失敗(src cmd)從 0.2.3 頁首簡化起畫在頁首狀態句的原因那一段(trHeadAlert),#tr-alert 清空、藏起來
    c.TR_BAGS.local = { alertSrc: "cmd", alertText: "Z" }; c.show();
    ok("2 紅字槽:同一句重畫不換掉〔怎麼處理〕;句子變了才重建;別的來源不接鈕(讀不到雲端照畫字);指令失敗不畫在這一格", !!b1 && b1 === b2 && !!b3 && b3 !== b1 && b1.id === "tr-ctp-off"
      && J(u) === J(["U", false, false]) && !slot.kids.some((k) => k.tag === "button") && slot.textContent === "" && slot.hidden === true, [u, slot.textContent, slot.hidden]); }
  // 沒跟上(12-07 §2.4;一般沒跟上的列還沒有寫入點,畫面先接好)
  { const lg = (sym, ts, extra) => Object.assign({ ts, symbol: sym, exchange: "capital", kind: "ctpro_lag", p1: false, since: 100 }, extra || {});
    const R = { venues: V, live: { capital: { ok: true, positions: { TM2701: { side: "long", size: 1 } } } },
      ctpro_local: { route: { venue: "capital", on: true, folder: "C:\\CT" }, written: { TMF: { target: 3, at: 1 } } },
      order_errors: [lg("TMF", 10), lg("TMF", 12), lg("MXF", 11, { released: true }), lg("TXF", 13, { why: "write_failed" }), off("MXF", 14),
        lg("MXF", 15), lg("TXF", 16, { why: "recovered_short" }), lg("TXF", 17), lg("TMF", 18, { exchange: "president" })] };
    const L = on.lagRows(R);
    ok("2 沒跟上的列:每個商品最新那列;解除的、寫不進檔(write_failed)、恢復後對不上、別家券商都不算;停用中或恢復後對不上的商品整個讓位",
      J(L.map((e) => e.symbol + ":" + e.ts)) === J(["TMF:12"]), L);
    ok("2 沒跟上:檔案被佔用寫不進去(write_failed)那列自己講,不算沒跟上", on.lagRows(Object.assign({}, R, { order_errors: [lg("TXF", 13, { why: "write_failed" })] })).length === 0);
    ok("2 沒跟上:開關空、沒有路徑不算;開關空但這台走 CTPro 照算(Wei 12-14)", shut.lagRows(Object.assign({}, R, { ctpro_local: {} })).length === 0 && shut.lagRows(R).length === 1);
    on.trReport = () => R; on.trCtpRoute = (r) => r.ctpro_local.route; on.TR_BAGS = { local: { st: { report: R } } };
    const lt = on.lagText([Object.assign({}, L[0], { since: Date.now() / 1000 - 60 })]);
    ok("2 沒跟上那句:還差幾口＝寫進檔案的目標減帳上(每輪讀);不講時長(review-e3 必改 4)", lt === 'ctp.lagLine{"list":"ctp.lagItem{\\"prod\\":\\"tr.txfProd.tmf\\",\\"n\\":\\"2\\"}"}', lt);
    const lt2 = on.lagText([lg("MXF", 1), lg("TMF", 2)]);
    ok("2 沒跟上那句:好幾個商品同一句,每個商品帶口數(讀不到寫「—」),最後一項前接 listAnd", lt2 === 'ctp.lagLine{"list":"ctp.lagItem{\\"prod\\":\\"tr.txfProd.mxf\\",\\"n\\":\\"—\\"}ctp.listAndctp.lagItem{\\"prod\\":\\"tr.txfProd.tmf\\",\\"n\\":\\"2\\"}"}'
      && !/lagMin|lagLineN/.test(tradeSrc), lt2);
    on.checkBox("opener"); const cb = on.boxes.pop();
    ok("2 〔檢查 CTPro〕的框:開頭講哪幾口沒到帳、六項(檔名、資料夾照路徑檔;第 6 項 CTPro 庫存帶對不上的出口)、最後手動平倉提醒、一顆〔關閉〕",
      cb.title === "ctp.checkBtn" && J(cb.lines) === J(['ctp.chkLead{"list":"ctp.chkItem{\\"prod\\":\\"tr.txfProd.tmf\\",\\"n\\":\\"2\\"}"}']) && cb.single === true
      && J(cb.extra.kids[0].items) === J([["ctp.chk1", null], ["ctp.chk2", null], ["ctp.chk3", null], ['ctp.chk4{"file":"Blave_TMF"}', 'ctp.chk4sub{"list":"ctp.cfgHomeItem{\\"file\\":\\"Blave_TMF\\",\\"pre\\":\\"TM\\"}"}'], ['ctp.chk5{"dir":"C:\\\\CT"}', null], ["ctp.chk6", "ctp.chk6sub"]])
      && cb.extra.kids[1].className === "cf-note" && cb.extra.kids[1].text === "ctp.chkManual", cb);
    const RS = Object.assign({}, R, { venues: { sinopac: R.venues.capital }, live: { sinopac: R.live.capital }, ctpro_local: Object.assign({}, R.ctpro_local, { route: Object.assign({}, R.ctpro_local.route, { venue: "sinopac" }) }),
      order_errors: R.order_errors.map((e) => Object.assign({}, e, { exchange: "sinopac" })) });
    on.trReport = () => RS; on.TR_BAGS = { local: { st: { report: RS } } };
    on.checkBox("opener"); const sb = on.boxes.pop();
    ok("2 〔檢查 CTPro〕的框:永豐的「商品」欄不出字頭,講是哪個商品", !!sb && sb.extra.kids[0].items[3][1] === 'ctp.chk4sub{"list":"ctp.cfgHomeProd{\\"file\\":\\"Blave_TMF\\",\\"prod\\":\\"tr.txfProd.tmf\\"}"}', sb && sb.extra.kids[0].items[3]);
    on.trReport = () => R; on.TR_BAGS = { local: { st: { report: R } } };
    { const S6 = new Function(fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
      const nums = { 5: "五", 6: "六", 7: "七" };
      ok("2 …開頭講的項數 = 框裡的項數;第 6 項看 CTPro 的「庫存」,副行叫人別按補／清、改回直接送(同 ctp.rec6sub 的去處)",
        S6.zh["ctp.chkLead"].includes("看這" + nums[cb.extra.kids[0].items.length] + "項")
        && S6.zh["ctp.chk6"].includes("「庫存」") && S6.en["ctp.chk6"].includes("“庫存”")
        && /別按「補」或「清」/.test(S6.zh["ctp.chk6sub"]) && S6.zh["ctp.chk6sub"].endsWith("到設定 › 送單改回 Blave 直接送")
        && S6.en["ctp.chk6sub"].endsWith(". Switch back to Blave Direct in Settings › Order Routing"), [S6.zh["ctp.chkLead"], S6.zh["ctp.chk6"], S6.zh["ctp.chk6sub"]]);
      ok("2 …第 6 項定稿(ctpro-check6 12-20):zh 寫「帳上」不寫「口數」;en 跟 the account 比(不是 your account)、副行不用分號、「清」帶 (close out)",
        !S6.zh["ctp.chk6"].includes("口數") && S6.en["ctp.chk6"].endsWith("matches the account") && !S6.en["ctp.chk6sub"].includes(";")
        && S6.en["ctp.chk6sub"].includes("“清” (close out)"), [S6.zh["ctp.chk6"], S6.en["ctp.chk6"], S6.en["ctp.chk6sub"]]);
      ok("2 叫人按「補」「清」的句子都帶 CTPro「庫存」前提:平倉副行 invSubClose 出口自己到{venue}平;恢復步驟 invSub 出口改回直接送;事件附註把前提併進句子(ctpro-check6 12-20 §1-2)",
        ["zh", "en"].every((l) => ["ctp.invSubClose", "ctp.invSub", "ctp.evShortNote", "ctp.evShortNoteZero"].every((k) => S6[l][k].includes(l === "zh" ? "「庫存」" : "“庫存” (position)")))
        && S6.zh["ctp.invSubClose"].endsWith("到{venue}自己平掉。") && S6.en["ctp.invSubClose"].endsWith("don’t press “清”. Close it yourself at {venue}.")
        && S6.zh["ctp.invSub"].endsWith("到設定 › 送單改回 Blave 直接送") && S6.en["ctp.invSub"].endsWith("Switch back to Blave Direct in Settings › Order Routing")
        && S6.zh["ctp.evShortNote"].endsWith("才在那一列按「補」。") && S6.zh["ctp.evShortNoteZero"].endsWith("才在那一列按「清」（清倉欄）。")
        && S6.en["ctp.evShortNote"].includes(" only if “庫存”") && S6.en["ctp.evShortNoteZero"].includes(" only if “庫存”"),
        ["ctp.invSubClose", "ctp.invSub", "ctp.evShortNote", "ctp.evShortNoteZero"].map((k) => S6.zh[k] + " | " + S6.en[k]));
      ok("2 改回被擋的出路不寫「補上」／fill(跟剛叫人別按的「補」同字;ctpro-check6 12-20)",
        S6.zh["ctp.backBlockDo"] === "剛成交或手動平過倉，等 Blave 跟上再檢查，多半 20 分鐘內。不是的話，到{venue}把部位調成 Blave 記的口數。" && !/fill/i.test(S6.en["ctp.backBlockDo"]) && S6.en["ctp.backBlockDo"].includes("{venue}"),
        [S6.zh["ctp.backBlockDo"], S6.en["ctp.backBlockDo"]]);
      ok("2 …外殼用「換倉」不用「轉倉」(暫停那三句;跟換倉中、換倉表同一個詞)",
        !Object.values(S6.zh).some((v) => String(v).replace(/「市價轉倉」/g, "").includes("轉倉"))
        && ["ctp.halt", "ctp.stop1", "ctp.haltShort"].every((k) => S6.zh[k].includes("到期前也會換倉"))); }
    let hl = runHead(["capital"], "local", null, R);
    ok("2 頁首:有停用就只講停用(停用 > 沒跟上)", hl.alerts.length === 1 && hl.alerts[0][1] === "ctpro", hl.alerts);
    const R2 = Object.assign({}, R, { order_errors: [lg("TMF", 12)] });
    hl = runHead(["capital"], "local", null, R2);
    ok("2 頁首:只有沒跟上 → 那一句(src ctpro_lag)、埋 ctpro_lag_shown", hl.alerts.length === 1 && hl.alerts[0][1] === "ctpro_lag" && J(hl.tracked) === J(["ctpro_lag_shown"]), hl);
    hl = runHead(["capital"], "local", null, Object.assign({}, R, { order_errors: [lg("TMF", 12), lg("TMF", 13, { why: "recovered_short", p1: true })] }));
    ok("2 頁首:恢復後對不上 > 沒跟上", hl.alerts.length === 1 && hl.alerts[0][1] === "ctpro_short", hl.alerts);
    hl = runHead(["capital"], "local", "cmd", R2);
    ok("2 頁首:指令失敗那句在 → 沒跟上讓它", hl.alerts.length === 0);
    hl = runHead(["capital"], "local", "ctpro_lag", Object.assign({}, R, { order_errors: [lg("TMF", 12, { released: true })] }));
    ok("2 頁首:跟上了(那列解除)→ 收掉自己那句", hl.alerts.length === 1 && hl.alerts[0][0] === "", hl.alerts);
    hl = runHead(["capital"], "cloud", null, R2);
    ok("2 頁首:雲端視角不出沒跟上", hl.alerts.length === 0);
    const slot = el("p"); slot.dataset = {}; let tc = "";
    Object.defineProperty(slot, "textContent", { get: () => tc + slot.kids.map(flatText).join(""), set: (v) => { tc = String(v); slot.kids = []; } });
    const c = mkCtx(["capital"]); c.$ = () => slot; c.ENV = { cur: "local" }; c.TR_BAGS = { local: { alertSrc: "ctpro_lag", alertText: "X", st: { report: R2 } } };
    c.trCtpRoute = (r) => r.ctpro_local.route; c.trReport = () => R2;
    vm.runInContext(cut("function trAlertShow() {", "\n/* kind:") + "\nthis.show = trAlertShow;", c);
    c.show(); const b = slot.kids.find((k) => k.tag === "button"); b.on();
    ok("2 沒跟上那句後面接〔檢查 CTPro〕(id tr-ctp-check),按下記 ctpro_lag_check 並開檢查框", b.id === "tr-ctp-check" && b.text === "ctp.checkBtn"
      && J(c.tracked) === J(["ctpro_lag_check"]) && c.boxes.length === 1 && c.boxes[0].title === "ctp.checkBtn", [b, c.tracked]);
    ok("2 沒跟上的埋點每次開 app 最多一次", /if \(!trCtproLagSeen\) \{ trCtproLagSeen = true; trackFeature\("ctpro_lag_shown"\); \}/.test(tradeSrc)); }
  // 啟動框、頁首原因行、暫停框的 CTPro 版(12-07 §2.5／§2.6)
  { const cf = (name) => { const i = tradeSrc.indexOf("function " + name + "("); let d = 0, j = tradeSrc.indexOf("{", i);
      for (; j < tradeSrc.length; j++) { if (tradeSrc[j] === "{") d++; else if (tradeSrc[j] === "}" && --d === 0) break; } return tradeSrc.slice(i, j + 1); };
    const c = vm.createContext({ t: (k, v) => k + (v ? J(v) : ""), trTidyZh: (x) => x, LANG: "zh" });
    vm.runInContext(/function trCtpLive[^\n]*/.exec(tradeSrc)[0] + "\n" + cf("trStartNotes") + "\nthis.N = trStartNotes; this.live = trCtpLive;", c);
    const n = c.N({ ctpro: true, real: true, own: true, book: "none", venue: "群益", awake: true });
    ok("2 啟動框 CTPro 版:常駐句講 CTPro 要開著、同月份手動那句不出;說明行換 CTPro 守著;細節三句(真錢才有券商端停損那句)",
      J(n.keep) === J(["ctp.keep"]) && n.note === "ctp.meansLine" && J(n.details) === J([{ items: ["ctp.means1", "ctp.means3", 'ctp.meansStop{"venue":"群益"}'] }]), n);
    ok("2 啟動框 CTPro 版:模擬帳戶沒有券商端停損那句", J(c.N({ ctpro: true, real: false }).details[0].items) === J(["ctp.means1", "ctp.means3"]));
    ok("2 trCtpLive:路徑開著才回那一家(不看開關);關著、沒路徑、壞值都 null",
      c.live({ ctpro_local: { route: { on: true, venue: "capital" } } }) === "capital" && c.live({ ctpro_local: { route: { on: false, venue: "capital" } } }) === null
      && c.live({ ctpro_local: { route: null } }) === null && c.live(null) === null && c.live({ ctpro_local: { route: { on: true, venue: 1 } } }) === null);
    const st = tradeSrc.slice(tradeSrc.indexOf("function trStartNotes("), tradeSrc.indexOf("function trStartNotes(") + 400);
    ok("2 啟動框:只有這台電腦、這台走 CTPro 才換;補齊的「怎麼下」與第一筆主詞、等新訊號那句跟著換",
      /trStartNotes\(\{ ctpro: !cloud && !!trCtpLive\(r\),/.test(tradeSrc) && /const ctpS = !!trCtpLive\(r\) && TR\.env === "local";\n(?:  [^\n]*\n){2}\s*const catchDesc = ctpS \? t\("ctp\.catchDesc"\) : mix \? [^\n]*\n\s*: t\("tr\.opt\.catchDesc", \{ how: trCatchHow\(r, whole && other \? other : trVenueId\(\)\) \}\);\n\s*if \(canWait\) notes\.details\[notes\.details\.length - 1\]\.items\.unshift\(catchDesc,\n\s*t\(\(ctpS \? "ctp\." : "tr\.opt\."\) \+ \(r\.can_wait_reduce === true \? "waitDesc" : "waitDescOld"\)\)\)/.test(tradeSrc)
      && /t\(i \? "tr\.opt\.catchWillMore" : ct \? "ctp\.catchWill" : "tr\.opt\.catchWill", o\)/.test(tradeSrc) && !!st);
    // 頁首原因行:把 CTPro 那段拿出來跑
    const hb = cf("trHaltReasonBase"), blk = hb.slice(hb.indexOf("  if (trCtpHaltMode(r)) {"), hb.indexOf("  // ZH(「新倉也被擋著"));
    const tamperSrc = /const TR_CTP_TAMPER = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + /const trCtpTamperKind = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ")
      + "\n" + cf("trCtpTamperText") + "\n" + cf("trCtpCloseRoots") + "\n" + cf("trCtpHaltMode");
    const mkX = (lang) => { const x = vm.createContext({ t: (k, v) => k + (v ? J(v) : ""), LANG: lang || "zh", String, Array, trCtpLive: c.live, TR_CTPRO_ROOTS: ["TXF", "MXF", "TMF"],
      trTwBroker: (id) => id === "capital" || id === "president", trVenueIds: (r) => Object.keys((r && r.venues) || {}),
      trCtproList: (a) => a.join(lang === "en" ? " and " : "、") });
      vm.runInContext(tamperSrc + "\nthis.text = trCtpTamperText; this.roots = trCtpCloseRoots;", x); return x; };
    const hr = (r, rk, lang, z) => { const x = mkX(lang);
      return vm.runInContext("(function (r, rk, H, z) {\n" + blk + "\nreturn 'generic'; })", x)(r, rk, !!(r.halt && r.halt.halted), !!z); };
    const RT = { ctpro_local: { route: { on: true, venue: "capital" } } };
    const UR = (venue) => ({ venues: { [venue]: {} }, ctpro_local: { route: "unreadable" }, halt: { halted: true, source: "web", reason: "desktop ui" } });
    ok("2 路徑檔讀不到、這一家是台灣期貨券商:頁首走 CTPro 那套(ctp.halt),不退回「平倉與停損停利照常執行」(補／清 shots8 必改)",
      hr(UR("capital"), null) === "ctp.halt" && hr(UR("president"), null) === "ctp.halt" && hr(UR("okx"), null) === "generic"
      && hr(Object.assign(UR("okx"), { venues: { okx: {}, capital: {} } }), null) === "ctp.halt"   // 不只看第一家(稽核第七輪 S29)
      && hr({ venues: { capital: {} }, ctpro_local: { route: null }, halt: { halted: true, source: "web" } }, null) === "generic");
    const tam = "CTPro 訊號檔 Blave_TMF 被 Blave 以外的程式改過並暫停。請先在 CTPro 關掉交易開關，到這裡。";
    const back = "CTPro 訊號檔 Blave_TMF 被 Blave 以外的程式改過，已改回並暫停。請先在 CTPro 關掉交易開關再檢查。";
    ok("2 原因行:走 CTPro 暫停中 → ctp.halt;Blave 重開 → ctp.restart;電腦重開 → ctp.restartMachine",
      hr(Object.assign({ halt: { halted: true, source: "web", reason: "desktop ui" } }, RT), null) === "ctp.halt" && hr(RT, "app") === "ctp.restart" && hr(RT, "machine") === "ctp.restartMachine");
    { // 走頁首那一行(trStateParts → trHeadSimple → 原因行):機器端暫停 = 凍結(halt.freeze),一行句不能搶在 ctp.halt 前面
      const V = { credentials: true, pair: true, order: true, account: true }, now = Math.floor(Date.now() / 1000);
      const HR = (venue, route, extra) => Object.assign({ venues: { [venue]: V }, config: { amounts: { a: 1 }, exchanges: { a: venue } }, states: {}, account: { venues: { [venue]: { ok: true, equity: 1 } } },
        halt: { halted: true, freeze: true, source: "web", reason: "desktop ui" }, reconciler: { alive: true, heartbeat_at: now }, daemon: { reconciler: { running: true, wanted: true } }, ctpro_local: { route } }, extra || {});
      const x = vm.createContext({ t: (k, v) => k + (v ? J(v) : ""), LANG: "zh", SINOPAC_LOCAL_ON: true, window: { blave: { platform: "win32" } }, trStamp: () => "—", envHeadWord: () => null, trKeyBad: () => false, trScopeAcct: () => null });
      vm.runInContext(cut("/* ── 純邏輯(", "/* ── 純邏輯到此").replace(/^const /gm, "var ") + "\nvar TR = { env: 'local' }, trReport = () => TR.st.report;\n"
        + ["trTwBroker", "trStateParts", "trLeadCut", "trStateJoin"].map(cf).join("\n") + "\nthis.head = (r) => { TR.st = { alive: true, report: r }; return trStateJoin(trStateParts('halted')); };", x);
      const on = (v) => ({ on: true, venue: v }), got = ["capital", "president", "sinopac"].map((v) => x.head(HR(v, on(v))));
      ok("2 頁首:交給 CTPro 後按暫停(凍結)→ 三家都出 ctp.halt,不講「停損也不執行」", got.every((s) => s.includes("ctp.halt") && !s.includes("tr.head.paused")), got);
      const un = x.head(HR("capital", "unreadable")), nf = x.head(HR("capital", on("capital"), { halt: { halted: true, source: "web", reason: "desktop ui" } })), off = x.head(HR("capital", { on: false, venue: "capital" }));
      ok("2 頁首:路徑檔讀不到、舊 lib 沒帶 freeze 也出 ctp.halt;路徑關著照舊一行「停損也不執行」", un.includes("ctp.halt") && nf.includes("ctp.halt") && off.includes("tr.head.pausedAll") && !off.includes("ctp."), [un, nf, off]);
      // 帳戶視圖(trAcctLens)帶著整台的 ctpro_local:只有台灣期貨券商的視圖講 CTPro(稽核 R8)
      const hold = { halted: true, freeze: true, source: "web", reason: "desktop ui" }, acct = (id, venue) => ({ id, venue, name: id, bound: true, alive: true, heartbeat_at: now, halt: hold, account: { ok: true, equity: 1 } });
      const two = (tw) => HR("capital", on("capital"), { venues: { okx: V, [tw]: V }, halt: { halted: false, freeze: true }, trade_accounts: [acct("okx", "okx"), acct(tw, "capital")], account: { venues: { okx: { ok: true, equity: 1 }, [tw]: { ok: true, equity: 1 } } },
        config: { amounts: { a: 1 }, exchanges: { a: "okx" }, allocations: { a: { okx: 1, [tw]: 1 } } } });
      const vw = ["capital", "capital__a5"].map((tw) => [x.head(x.trAcctLens(two(tw), "okx")), x.head(x.trAcctLens(two(tw), tw))]);
      ok("2 頁首:群益走 CTPro、另有 OKX:看 OKX 是「已暫停，停損也不執行」、看群益(含加開的)是 ctp.halt", vw.every(([o, c]) => o === "tr.head.pausedAll" && c.includes("ctp.halt")), vw); }
    ok("2 原因行:沒有策略設金額(Z)→ 重開那兩句換不叫人按啟動的 Z 版(review-e3 E)", hr(RT, "app", "zh", true) === "ctp.restartZ" && hr(RT, "machine", "zh", true) === "ctp.restartMachineZ");
    const TH = (kind, extra) => Object.assign({ halt: Object.assign({ halted: true, source: "reconciler", reason: tam, ctpro_tamper_kind: kind, ctpro_files: ["Blave_TMF"] }, extra || {}) }, RT);
    ok("2 篡改暫停照 kind 出字、不印機器句(review-e3 A):occupied／stuck＋出口／unchecked＋出口／quarantine moved／left＋出口／restored",
      hr(TH("occupied"), null) === 'ctp.tamperOccupied{"files":"Blave_TMF"}'
      && hr(TH("stuck"), null) === 'ctp.tamperStuck{"files":"Blave_TMF"}ctp.tamperCloseDo' && hr(TH("stuck"), null, "en") === 'ctp.tamperStuck{"files":"Blave_TMF"} ctp.tamperCloseDo'
      && hr(TH("unchecked"), null) === 'ctp.tamperUnchecked{"files":"Blave_TMF"}ctp.tamperCloseDo'
      && hr(TH("quarantine", { ctpro_state: "moved", ctpro_files: ["x.txt"] }), null) === 'ctp.tamperMoved{"files":"x.txt"}'
      && hr(TH("quarantine", { ctpro_state: "left", ctpro_files: ["x.txt"] }), null) === 'ctp.tamperLeft{"files":"x.txt"}ctp.tamperLeftDo'
      && hr(TH("restored"), null) === "ctp.haltTamperBack" && hr(TH("stuck", { ctpro_files: ["Blave_TMF", "Blave_MXF"] }), null).indexOf('"files":"Blave_TMF、Blave_MXF"') > 0,
      hr(TH("stuck"), null));
    const X = mkX("zh");
    ok("2 〔關閉部位〕只給 occupied／stuck／unchecked,平那幾個檔的商品;其餘兩種、別人掛的暫停、沒暫停都不給",
      J(X.roots(TH("stuck", { ctpro_files: ["Blave_MXF", "Blave_TMF"] }))) === J(["MXF", "TMF"]) && J(X.roots(TH("occupied", { ctpro_files: ["Blave_TXF.txt"] }))) === J(["TXF"])
      && X.roots(TH("restored")).length === 0 && X.roots(TH("quarantine", { ctpro_state: "left" })).length === 0
      && X.roots(TH("stuck", { source: "web" })).length === 0 && X.roots(TH("stuck", { halted: false })).length === 0 && X.roots({}).length === 0);
    ok("2 原因行:舊 runtime 的篡改暫停(沒有 kind):不印機器句,zh／en 都走 key",
      hr(Object.assign({ halt: { halted: true, source: "reconciler", reason: tam } }, RT), null) === "ctp.haltTamper"
      && hr(Object.assign({ halt: { halted: true, source: "reconciler", reason: tam } }, RT), null, "en") === "ctp.haltTamper"
      && hr(Object.assign({ halt: { halted: true, source: "reconciler", reason: "positions read back empty" } }, RT), null) === "ctp.halt"
      && hr(Object.assign({ halt: { halted: true, source: "reconciler", reason: back } }, RT), null) === "ctp.haltTamperBack"
      && hr(Object.assign({ halt: { halted: true, source: "reconciler", reason: back } }, RT), null, "en") === "ctp.haltTamperBack");
    ok("2 原因行:帳戶對不上加 CTPro:「先關 CTPro 的交易」放最前面,底句換短版(不再講第二次關交易;review-e3〈可以〉)",
      /if \(trCtpHaltMode\(r\)\) return \[t\("ctp\.haltFirst"\), head, t\("tr\.haltUnexplainedDo", \{ btn: unxBtn \}\), base === t\("ctp\.halt"\) \? t\("ctp\.haltShort"\) : base\]\.join/.test(tradeSrc));
    ok("2 原因行:沒走 CTPro(路徑關著)照舊句", hr({ halt: { halted: true, source: "web" }, ctpro_local: { route: { on: false, venue: "capital" } } }, null) === "generic");
    // 暫停框
    on.TR_BAGS = { local: { st: { report: {} } } };
    const RS = { live: { capital: { ok: true, positions: { TM2701: { side: "long", size: 2 }, MTX2701: { side: "short", size: 1 }, BTC: { side: "long", size: 1 } } } } };
    vm.runInContext(/const trCtpSign = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + cf("trCtpHeldText") + "\nthis.held = trCtpHeldText;", on);
    ok("2 暫停框 ③ 的 {rows}:帳上那一欄(小台 −1、微台 +2;不是台指期的不算;讀不到 → 空,③ 不出)",
      on.held(RS, "capital") === "tr.txfProd.mxf −1ctp.listSeptr.txfProd.tmf +2" && on.held({ live: { capital: { ok: false } } }, "capital") === "", on.held(RS, "capital"));
    ok("2 暫停框 CTPro 版:① ② 兩句,有部位才接 ③;閉部位的警告句照舊接在最後",
      /lines: \(ct \? \[t\("ctp\.stop1"\), t\("ctp\.stop2"\)\]\.concat\(ctRows \? \[t\("ctp\.stop3", \{ rows: ctRows \}\)\] : \[\]\) : /.test(tradeSrc)
      && /const ct = TR\.env === "local" && trCtpLive\(r\), ctRows = ct \? trCtpHeldText\(r, ct\) : "";/.test(tradeSrc)); }
  // 解除連接的 CTPro 版(12-07 §2.8;m-ub、m-ub-run、m-ub-fail、m-ub-direct)
  { const cf = (name) => { const i = tradeSrc.indexOf("function " + name + "("); let d = 0, j = tradeSrc.indexOf("{", i);
      for (; j < tradeSrc.length; j++) { if (tradeSrc[j] === "{") d++; else if (tradeSrc[j] === "}" && --d === 0) break; } return tradeSrc.slice(tradeSrc.lastIndexOf("\n", i) + 1, j + 1); };
    ok("2 解除詢問框:這台走 CTPro、就是這一家才換三句後果(+ 機器解除會清帳本才接 keepRejoin);雲端照舊",
      /const ct = !cloud && trCtpLive\(r\) === id;/.test(tradeSrc) && /lines: head\.concat\(ct \? \[t\("ctp\.ubClose"\), t\("ctp\.ubKeep"\), t\("ctp\.ubKeep2"\)\]\.concat\(r\.unbind_clears_book === true \? \[t\("tr\.ub\.keepRejoin"\)\] : \[\]\)/.test(tradeSrc));
    ok("2 平倉中:CTPro 版列上寫「等 CTPro」(平掉的寫已平)、說明句換 ctp.ubRun;平不掉交給 trCtpUbFail",
      /run = ct \? \(x\) => \(closed\.has\(trTwFutCanon\(x\.sym\)\) \|\| closed\.has\(x\.sym\) \? \{ text: t\("tr\.ub\.stDone"\), done: true \} : \{ text: t\("ctp\.ubSt"\) \}\)/.test(tradeSrc)
      && /const same = \(x, k\) => x\.sym === k \|\| \(ct && trTwFutCanon\(x\.sym\) === k\);/.test(tradeSrc)
      && /lines: \[t\(ct \? "ctp\.ubRun" : "tr\.ub\.runLine"\)\]/.test(tradeSrc) && /if \(ct\) \{ trCtpUbFail\(S, u, rows, closed, unclosed, onCancel\); return; \}/.test(tradeSrc)
      && /const rep0 = trReport\(\) \|\| \{\}, ct = S\.env === "local" && \(trCtpLive\(rep0\) === u\.id \|\| u\.ctWarn === true\n\s+\|\| \(lf\.unclosed \|\| \[\]\)\.some\(\(x\) => x && x\.why === "ctpro_route_unreadable"\)\);/.test(tradeSrc));
    ok("2 R10 逾時:路徑已經關了(trCtpLive 不再是這一家)也照 CTPro 版平不掉框畫(ctWarn),不退回一般版", /\|\| u\.ctWarn === true\n/.test(tradeSrc));
    const c = mkCtx(["capital"]), sent = [], sentArgs = [], closes = [];
    let polls = 0, lastBack = null;
    const alt = { disabled: false, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; } }, halts = [], dom = { "del-alt": alt, "del-scrim": { dataset: {} }, "del-cancel": { disabled: false }, "del-close": { disabled: false } };
    const locked = () => dom["del-scrim"].dataset.lock === "1" && dom["del-cancel"].disabled === true && dom["del-close"].disabled === true;
    const seen = [];   // 每次讀 back 結果時框鎖了沒(back 跑的時候取消、✕、Esc 都不能關)
    Object.assign(c, { TR_UB_OPENER: "ub", trUbMark: (o) => o, trUbRowsEl: (rows, at, st) => ({ rows: rows.map((x) => [x.sym, st(x)]) }), $: (id) => dom[id] || null,
      trUbClose: (...a) => closes.push(a), trUbShow: () => c.boxes.push({ title: "fail-again" }), CTP: { sent: null }, TR_CTP_LIB_CODES: ["MISMATCH", "FAILED"],
      trCtpSend: async (op, o) => { sent.push(op); sentArgs.push(o); return { code: "SENT" }; }, trPoll: async () => { polls++; if (c.pollBoom) throw new Error("poll"); }, trCtpLast: () => { seen.push(locked()); c.pollAtLast = polls; return lastBack; }, setTimeout: (f) => f(), Promise });
    c.trReport = () => c.rep; c.trVenueLabel = (v) => v; c.trCanonKey = (k) => k; c.srSay = () => {}; c.LANG = "zh";
    c.paused = true; c.trCtpPaused = () => c.paused; c.trSend = async (S0, cmd, a) => { halts.push([cmd, a]); c.paused = true; return { ok: true }; };
    vm.runInContext(/const trCtpSign = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + ["trCtpHeldText", "trCtpUbCase", "trCtpUbFail", "trCtpOffBox", "trCtpUbDirect", "trCtpUbDirectRun", "trCtpErrText"].map(cf).join("\n")
      + "\n" + [/const TR_CTP_FAIL = \[[\s\S]*?\]\];/, /const TR_CTP_FAIL_LINE = [^\n]*/].map((re) => re.exec(tradeSrc)[0].replace(/^const /, "var ")).join("\n")
      + "\nthis.fail = trCtpUbFail; this.dir = trCtpUbDirect; this.dirRun = trCtpUbDirectRun;", c);
    c.rep = { venues: V, live: { capital: { ok: true, positions: { TM2701: { side: "long", size: 2 } } } }, order_errors: [] };
    const S = { env: "local" }, u = { id: "capital", rows: [{ sym: "MXF" }, { sym: "TMF" }], at: 5 }; S.ub = u;
    u.lf = { closed: ["MXF"], unclosed: [{ key: "TMF", why: "ctpro_lag" }] };
    c.fail(S, u, u.rows, new Set(["MXF"]), new Set(["TMF"]), () => {}); let fb = c.boxes.pop();
    ok("2 平不掉(m-ub-fail):標題 1 個、列上平掉的「已平」、沒平的「沒跟上」(紅);一句;〔重新檢查〕再寫 0、〔改由 Blave 直接平〕開第二個框",
      fb.title === "ctp.ubFailTitle1" && J(fb.lead.rows) === J([["MXF", { text: "tr.ub.stDone", done: true }], ["TMF", { text: "ctp.lagCt", bad: true }]]) && J(fb.lines) === J(["ctp.ubFail"])
      && fb.ok === "ctp.recheck" && fb.alt.label === "ctp.ubDirect" && !fb.alt.danger && u.box === true, fb);
    fb.onOk(); { const x = closes.pop(); ok("2 〔重新檢查〕＝重新平倉並解除(retry)", x[0] === S && J(x.slice(1)) === J(["capital", u.rows, 5, true]), x); }
    vm.runInContext("CTPRO_BROKERS = ['capital', 'president']", c);   // 兩家都在開關裡:停用那句仍只算這一家
    c.rep.order_errors = [off("TMF", 10), off("MXF", 11, { exchange: "president" })];
    u.lf = { closed: [], unclosed: [{ key: "MXF", why: "ctpro_lag" }, { key: "TMF", why: "ctpro_disabled" }] };
    c.fail(S, u, u.rows, new Set(), new Set(["MXF", "TMF"]), () => {}); fb = c.boxes.pop();
    ok("2 平不掉、CTPro 停用了那個檔:停用句換掉那個商品的一般句(只算這一家、還沒平的),列上寫「CTPro 已停用」;2 個用複數標題(review-e3 必改 3／8)",
      fb.title === 'ctp.ubFailTitle{"n":2}' && J(fb.lines) === J(['ctp.alertOff{"file":"Blave_TMF","prod":"tr.txfProd.tmf"}', "ctp.ubFail"])
      && J(fb.lead.rows) === J([["MXF", { text: "ctp.lagCt", bad: true }], ["TMF", { text: "ctp.offCt", bad: true }]]), [fb.lines, fb.lead.rows]);
    u.lf = { closed: ["TMF"], unclosed: [{ key: "MXF", why: "ctpro_lag" }] };
    c.fail(S, u, u.rows, new Set(["TMF"]), new Set(["MXF"]), () => {}); fb = c.boxes.pop();
    ok("2 停用的檔已經平掉了:不出停用句(只算這個框裡還沒平的)", J(fb.lines) === J(["ctp.ubFail"]), fb.lines);
    c.rep.order_errors = [off("TMF", 10), off("MXF", 11)];
    u.lf = { closed: ["TMF"], unclosed: [{ key: "MXF", why: "ctpro_disabled" }] };
    c.fail(S, u, u.rows, new Set(["TMF"]), new Set(["MXF"]), () => {}); fb = c.boxes.pop();
    c.rep.order_errors = [];
    u.lf = { closed: [], unclosed: [{ key: "TMF", why: "ctpro_disabled" }, { key: "MXF", why: "ctpro_lag" }] };
    { c.fail(S, u, u.rows, new Set(), new Set(["TMF", "MXF"]), () => {}); const f25 = c.boxes.pop();
      ok("2 flatten 說停用(why ctpro_disabled)但停用列不在:照停用講(稽核第六輪 S25)", J(f25.lines) === J(['ctp.alertOff{"file":"Blave_TMF","prod":"tr.txfProd.tmf"}', "ctp.ubFail"])
        && f25.lead.rows.find((r) => r[0] === "TMF")[1].text === "ctp.offCt", [f25.lines, f25.lead.rows]); }
    c.rep.order_errors = [off("TMF", 10), off("MXF", 11)];
    u.lf = { closed: ["TMF"], unclosed: [{ key: "MXF", why: "ctpro_disabled" }] };
    c.fail(S, u, u.rows, new Set(["TMF"]), new Set(["MXF"]), () => {}); fb = c.boxes.pop();
    ok("2 兩個檔都停用、其中一個已經平掉:停用句只點名還沒平的那個", J(fb.lines) === J(['ctp.alertOff{"file":"Blave_MXF","prod":"tr.txfProd.mxf"}']), fb.lines);
    // 七種情況:每個沒平的商品照它的情況一句、列上狀態跟著換,好幾種照順序各一句
    c.rep.order_errors = [];
    const rows3 = [{ sym: "TX2701" }, { sym: "MTX2701" }, { sym: "TM2701" }];
    c.trTwFutCanon = (k) => ({ TX2701: "TXF", MTX2701: "MXF", TM2701: "TMF" })[k] || k;
    const F = (unclosed, extra) => { const u3 = Object.assign({ id: "capital", rows: rows3, at: 1, lf: Object.assign({ closed: [], unclosed }, extra || {}) }, {});
      c.fail(S, u3, rows3, new Set(), new Set(unclosed.map((x) => x.key)), () => {}); return c.boxes.pop(); };
    let f3 = F([{ key: "TXF", why: "ctpro_queued" }, { key: "MXF", why: "ctpro_write" }, { key: "TMF", why: "ctpro_lag", held_known: false }]);
    ok("2 失敗框分情況:寫入失敗 → 讀不到帳上 → 收盤 照順序各一句;列上「沒寫入」「未確認」「等開盤」;重新檢查與直接平照給",
      J(f3.lines) === J(["ctp.ubFailWrite", "ctp.ubFailRead", "ctp.ubFailShut"]) && f3.title === 'ctp.ubFailTitle{"n":3}'
      && J(f3.lead.rows.map((r) => r[1].text)) === J(["ctp.stWaitOpen", "ctp.stNotWritten", "tr.ub.stUnconf"]) && f3.lead.rows[0][1].bad === false, [f3.lines, f3.lead.rows]);
    f3 = F([{ key: "TMF", why: "ctpro_route_unreadable" }]);
    ok("2 失敗框:送單設定讀不到 → ubFailPath;次鈕換〔自己處理並解除〕(back 讀不到路徑檔走不通),重新檢查照留(review-e3 複看)",
      J(f3.lines) === J(["ctp.ubFailPathctp.ubFailPathDo"]) && f3.title === "ctp.ubFailTitle1" && f3.alt.label === "tr.ub.keepGo" && f3.ok === "ctp.recheck", [f3.lines, f3.alt]);
    c.trUbKeep = (S0, id) => closes.push(["keep", id]); f3.alt.onOk();
    ok("2 〔自己處理並解除〕接 trUbKeep(credentials_remove)", J(closes.pop()) === J(["keep", "capital"]));
    f3 = F([{ key: "TMF", why: "ctpro_route_unreadable" }, { key: "MXF", why: "ctpro_lag" }]);
    { const u5 = { id: "capital", rows: rows3, at: 1, lf: { closed: [], unclosed: [{ key: "*", why: "ctpro_route_unreadable" }] } };
      c.fail(S, u5, rows3, new Set(), new Set(["*"]), () => {}); const f5 = c.boxes.pop();
      ok("2 帳本沒有 CTPro 商品(key *)、送單設定讀不到:照樣出那句、次鈕換〔自己處理並解除〕(稽核第七輪 R15)",
        J(f5.lines) === J(["ctp.ubFailPathctp.ubFailPathDo"]) && f5.alt.label === "tr.ub.keepGo", [f5.lines, f5.alt.label]); }
    ok("2 只要有一列送單設定讀不到,整個框的次鈕就換〔自己處理並解除〕", f3.alt.label === "tr.ub.keepGo" && J(f3.lines) === J(["ctp.ubFailPathctp.ubFailPathDo", "ctp.ubFail"]), [f3.lines, f3.alt.label]);
    f3 = F([{ key: "TMF", why: "ctpro_lag" }]);
    ok("2 沒有讀不到設定的列:次鈕照舊〔改由 Blave 直接平〕", f3.alt.label === "ctp.ubDirect");
    const u4 = { id: "capital", rows: rows3, at: 1, lf: null };
    c.fail(S, u4, rows3, new Set(), new Set(), () => {}); f3 = c.boxes.pop();
    ok("2 失敗框:沒等到這一筆的 last_flatten(確認逾時)→ ubFailAck、全部未確認、沒有數字的標題 ubFailTitleN(n=0)",
      J(f3.lines) === J(["ctp.ubFailAck"]) && f3.title === "ctp.ubFailTitleN" && f3.lead.rows.every((r) => r[1].text === "tr.ub.stUnconf"), [f3.lines, f3.title]);
    f3 = F([{ key: "*", why: "unconfirmed" }], { unconfirmed: ["TMF"] });
    ok("2 失敗框:只剩未確認(*)時標題不寫「1 個」(ubFailTitleN)", f3.title === "ctp.ubFailTitleN", f3.title);
    c.trTwFutCanon = (k) => ({ TM2701: "TMF", MTX2701: "MXF" })[k] || k;
    fb.alt.onOk(); const db = c.boxes.pop();
    ok("2 改由 Blave 直接平(m-ub-direct):真錢框(trUbMark)、先講關 CTPro(lead)、再講口數與完成條件;danger「市價平倉並解除」在次鈕、主鈕藏起來(.ctp-dir)",
      db.title === "ctp.ubDirect" && db.lead.className === "lead ctp-dir" && db.lead.text === "ctp.back1" && J(db.lines) === J(['ctp.ubDir2{"rows":"tr.txfProd.tmf +2"}'])
      && db.alt.danger === true && db.alt.label === "ctp.ubDirGo" && /\.del-modal:has\(\.ctp-dir\) #del-ok \{ display: none; \}/.test(fs.readFileSync(path.join(SHELL, "renderer", "capital.css"), "utf8")), db);
    { const tick = db.extra.kids[0]; alt.disabled = true; tick.on(); const kept = alt.disabled; db.alt.onOk(); const none = sent.length === 0;
      tick.checked = true; tick.on(); const open = !alt.disabled; tick.checked = false; tick.on();
      ok("2 直接平的框帶勾選「CTPro 已關掉交易進行中」:沒勾鈕停用、程式觸發的點也不送;勾了才開、取消勾又停用",
        db.alt.disabled === true && tick.type === "checkbox" && db.extra.tag === "label" && flatText(db.extra) === "ctp.backOff" && kept && none && open && alt.disabled); alt.disabled = false; }
    db.onCancel(); ok("2 直接平的框按〔取消〕回平不掉那個框", c.boxes.pop().title === "fail-again");
    later.push((async () => {
      c.paused = false; lastBack = { code: "OK" }; await c.dirRun(S, u, u.rows);
      ok("2 下單沒停(按過啟動或解除流程撤了暫停):先送一次暫停再改回(ubNotHalted 的「稍等再按」才走得下去)", J(halts) === J([["halt", { reason: "desktop ui" }]]), halts);
      ok("2 鎖住時次鈕換等待樣式「改回中…」、aria-disabled,跑完放開(review-e3 必改 10)", alt.textContent === "ctp.backing" && !alt.attrs["aria-disabled"]);
      ok("2 R10 back 跑的時候框鎖住:〔取消〕、✕ 停用,Esc／框外不關(dataset.lock);回來就放開", seen.length > 0 && seen.every(Boolean) && !locked() && dom["del-scrim"].dataset.lock === undefined, seen);
      ok("2 按下直接平:先送 back(切回送單路徑),成功才走原本的平倉並解除(retry)、記 ctpro_back", J(sent) === J(["back"]) && J(sentArgs) === J([{ ctproOff: true }]) && J(closes.pop().slice(1)) === J(["capital", u.rows, 5, true]) && c.tracked.indexOf("ctpro_back") >= 0);
      alt.disabled = false; lastBack = { code: "MISMATCH", rows: [{ root: "TMF", book: 2, held: 1 }, { root: "MXF", book: 0, held: 0 }] }; await c.dirRun(S, u, u.rows);
      const eb = c.boxes.pop();
      ok("2 back 被擋(帳本跟帳上對不上):不平倉,框裡講哪個商品對不上", closes.length === 0 && /ctp\.backBlock\{"prod":"tr\.txfProd\.tmf","a":"\+2","b":"\+1"\}/.test(eb.lines.join("|")) && eb.lines.length === 2, eb.lines);
      alt.disabled = false; u.busyBack = true; sent.length = 0; await c.dirRun(S, u, u.rows);
      ok("2 已經在跑(這一筆記著)再按不重送——就算框重畫把次鈕的 disabled 清掉", sent.length === 0);
      u.busyBack = false;
      alt.disabled = false; lastBack = { code: "NOT_HALTED" }; await c.dirRun(S, u, u.rows);
      { const nb = c.boxes.pop(); ok("2 S18 解除流程裡 back 被擋成 NOT_HALTED:不叫人暫停,講解除流程還沒停住(待設計)", nb && nb.lines.indexOf("ctp.ubNotHalted") >= 0 && nb.lines.indexOf("ctp.needPause") < 0, nb && nb.lines); }
      c.paused = false; alt.disabled = false; lastBack = { code: "MISMATCH", rows: [] }; await c.dirRun(S, u, u.rows);
      { const nb = c.boxes.pop(); ok("2 S26 這次是 Blave 先替用戶暫停、改回又被擋:擋下那句後面接 ctp.ubPausedNote", nb && /ctp\.ubPausedNote$/.test(nb.lines[nb.lines.length - 1]), nb && nb.lines); }
      c.paused = true; alt.disabled = false; lastBack = { code: "MISMATCH", rows: [{ root: "TMF", book: 1, held: 1 }] }; await c.dirRun(S, u, u.rows);
      { const nb = c.boxes.pop(); ok("2 沒有一列對不上時不講「口數不同」,講這一步沒完成(稽核 ctpro-shared-reads P2-3)", nb && nb.lines.indexOf("ctp.stepFail") >= 0 && !/mismatch|backBlock/.test(nb.lines.join("|")), nb && nb.lines); }
      c.paused = true; alt.disabled = false; lastBack = { code: "MISMATCH", rows: [] }; await c.dirRun(S, u, u.rows);
      { const nb = c.boxes.pop(); ok("2 S26 本來就暫停著(沒替他按):不出那句", nb && !/ubPausedNote/.test(nb.lines.join("|")), nb && nb.lines); }
      alt.disabled = false; lastBack = { code: "FLATTEN_BUSY" }; await c.dirRun(S, u, u.rows);
      { const nb = c.boxes.pop(); ok("2 平倉還在跑(FLATTEN_BUSY):框裡講平倉還在跑、不平倉", nb && nb.lines.indexOf("ctp.flattenBusy") >= 0 && closes.length === 0, nb && nb.lines); }
      c.pollBoom = true; alt.disabled = false;
      try { await c.dirRun(S, u, u.rows); } catch (_) {}
      ok("2 讀回報丟例外也放開框(不會永遠關不掉)", !locked() && dom["del-scrim"].dataset.lock === undefined && u.busyBack === false);
      c.pollBoom = false;
      // 130 秒等不到結果:fake 時鐘每次讀快 2 秒;逾時後再讀一次回報,回平不掉的框(CTPro 版、帶先關 CTPro),不平倉、不開直接平的錯誤框
      { const D0 = vm.runInContext("Date", c); let fake = 0; c.Date = { now: () => (fake += 2000) };
        alt.disabled = false; lastBack = { code: "RUNNING" }; const p0 = polls; c.boxes.length = 0;
        await c.dirRun(S, u, u.rows); c.Date = D0;
        ok("2 R10 逾時:不當一般失敗——記 ctWarn、回平不掉的框(trUbShow)、逾時後多讀一次回報、沒有平倉、框放開",
          u.ctWarn === true && c.boxes.length === 1 && c.boxes[0].title === "fail-again" && closes.length === 0 && polls - p0 >= 2 && polls > c.pollAtLast && !locked(), [u.ctWarn, c.boxes, polls - p0, c.pollAtLast]);
        c.boxes.length = 0;
        c.fail(S, u, u.rows, new Set(), new Set(["TMF"]), () => {}); const wb = c.boxes.pop();
        ok("2 R10 逾時後的平不掉框:第一句先講關 CTPro(ctp.back1),鈕照舊〔重新檢查〕〔改由 Blave 直接平〕", wb.lines[0] === "ctp.back1" && wb.lines[1] === "ctp.ubFail" && wb.ok === "ctp.recheck" && wb.alt.label === "ctp.ubDirect", wb.lines);
        u.ctWarn = false; }
      alt.disabled = false; lastBack = { code: "NOT_HALTED" }; S.ub = null; await c.dirRun(S, u, u.rows);
      ok("2 跑完時這一筆已經不在(解除完了或換一筆):不再開框、不平倉", closes.length === 0 && c.boxes.length === 0);
    })());
  }
  // 設定框第 3 步螢幕太矮(D1 v2 §2.2)
  { const c = vm.createContext({}); vm.runInContext(/const TR_CTPRO_WIN_H = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + /function trCtpSmall\(s\) \{[\s\S]*?\n\}/.exec(tradeSrc)[0] + "\nthis.f = trCtpSmall;", c);
    const f = c.f;
    ok("2 螢幕太矮:1080p 100% 放得下不講;1080p 150%(可用 680)調小縮放就放得下 → A;1366×768 100%(可用 728)→ B;剛好 800 不講",
      f({ h: 1040, scale: 1 }) === null && f({ h: 680, scale: 1.5 }) === "a" && f({ h: 728, scale: 1 }) === "b" && f({ h: 800, scale: 1.25 }) === null && f({ h: 600, scale: 1.25 }) === "b");
    ok("2 螢幕太矮:不是 Windows(null)、壞值都不講", [null, undefined, {}, { h: 0, scale: 1 }, { h: 700, scale: 0 }, { h: "700", scale: 1 }].every((x) => f(x) === null || (x && x.h === "700")) && f({ h: NaN, scale: 1 }) === null);
    ok("2 螢幕太矮:清單上方一句,A 句接〔開啟顯示設定〕、B 句不出鈕;開框時問主行程一次,回來時在第 3 步就重畫",
      /const small = trCtpSmall\(CTP\.scr\), smallP = small \? capFrag\(capDo\(t\(small === "a" \? "ctp\.small" : "ctp\.smallB"\)\),\n\s+small === "a" \? capActs\(capBtn\("btn-quiet", t\("ctp\.openDisplay"\)/.test(tradeSrc)
      && /x3 = capFrag\(smallP, movedP, caplTodo\(/.test(tradeSrc) && /CTP\.scr = null;\n\s+window\.blave\.ctpScreen\(\)\.then\(\(s\) => \{ CTP\.scr = s; if \(CTP\.open && CTP\.step === 3\) trCtpPaint\(\); \}\)/.test(tradeSrc));
    ok("2 主行程:ctp-screen 只在 Windows 回主螢幕可用高度與縮放;ctp-display 只開 ms-settings:display(不收 renderer 給的網址)",
      /handle\("ctp-screen", \(\) => \{\n\s+if \(process\.platform !== "win32"\) return null;\n\s+const d = require\("electron"\)\.screen\.getPrimaryDisplay\(\);\n\s+return \{ h: d\.workAreaSize\.height, scale: d\.scaleFactor \};/.test(mainSrc)
      && /handle\("ctp-display", \(\) => \(process\.platform === "win32" \? shell\.openExternal\("ms-settings:display"\)/.test(mainSrc)
      && /ctpScreen: \(\) => ipcRenderer\.invoke\("ctp-screen"\),\n\s+ctpDisplay: \(\) => ipcRenderer\.invoke\("ctp-display"\),/.test(fs.readFileSync(path.join(SHELL, "preload.js"), "utf8"))); }
  { // 暫停中〔關閉部位〕(review-e3 必改 1,Wei 12-14):鈕在主鈕旁邊、確認框、一個一個商品送 close、框鎖著等結果
    const cf2 = (name) => { const i = tradeSrc.indexOf("function " + name + "("); let d = 0, j = tradeSrc.indexOf("{", i);
      for (; j < tradeSrc.length; j++) { if (tradeSrc[j] === "{") d++; else if (tradeSrc[j] === "}" && --d === 0) break; } return tradeSrc.slice(tradeSrc.lastIndexOf("\n", i) + 1, j + 1); };
    const c = mkCtx(["capital"]), sends = [], dom = {}, act = el("div");
    const btn = (id) => dom[id] || (dom[id] = { id, disabled: false, textContent: "", attrs: {}, dataset: {}, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; } });
    ["del-alt", "del-cancel", "del-close", "del-scrim"].forEach(btn); dom["tr-act"] = act;
    act.appendChild = (x) => { act.kids.push(x); dom[x.id] = x; return x; };
    Object.assign(c, { $: (id) => dom[id] || null, document: { activeElement: null, createDocumentFragment: () => el("frag") }, srSay() {}, closed: 0, delClose: () => { c.closed++; }, trPollSoon() {},
      CTP: {}, trVenueLabel: (v, short) => "L:" + v + (short ? ":s" : ""), trCtpLive: (r) => (r && r.ctpro_local && r.ctpro_local.route && r.ctpro_local.route.on ? r.ctpro_local.route.venue : null),
      trCtpInfo: (r) => r && r.ctpro_local, Promise, setTimeout: (f) => f() });
    c.rep = { venues: V, live: { capital: { ok: true, positions: { TM2701: { side: "long", size: 2 }, MTX2701: { side: "short", size: 1 } } } },
      ctpro_local: { route: { venue: "capital", on: true }, last: {} },
      halt: { halted: true, source: "reconciler", ctpro_tamper_kind: "stuck", ctpro_files: ["Blave_TMF"] } };
    c.trReport = () => c.rep;
    c.trCtpSend = async (op, o) => { sends.push([op, o && o.root]); return { code: "SENT" }; };
    c.reply = (root) => ({ code: "OK", root });
    c.trPoll = async () => { const l = sends.length && sends[sends.length - 1]; if (l) c.rep.ctpro_local.last.close = Object.assign({ at: Math.floor(Date.now() / 1000) + 1 }, c.reply(l[1])); c.lockSeen = (c.lockSeen || []).concat([dom["del-scrim"].dataset.lock === "1" && dom["del-cancel"].disabled && dom["del-close"].disabled]); };
    vm.runInContext(/const trCtpSign = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + /const TR_CTP_TAMPER = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ")
      + "\n" + /const trCtpTamperKind = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + /const TR_CTP_CLOSE_ERR = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ")
      + "\n" + ["trCtpHeldText", "trCtpCloseRoots", "trPaintCtpClose", "trCtpCloseAsk", "trCtpCloseRun"].map(cf2).join("\n")
      + "\nthis.paint = trPaintCtpClose; this.ask = trCtpCloseAsk; this.run = trCtpCloseRun;", c);
    c.paint(true); const cb = dom["tr-ctp-close"];
    ok("2 〔關閉部位〕畫在主鈕那一列(#tr-act,id tr-ctp-close,btn-quiet);on=false 就收", !!cb && cb.className === "btn-quiet tr-go-stop" && cb.text === "ctp.closeTitle");
    c.ask("op"); const box = c.boxes.pop();
    ok("2 〔關閉部位〕確認框:真錢、①只寫被篡改那個商品的帳上口數 ②要在交易進行中才會平＋「庫存」不對就別按、自己到券商(短名)平;danger 在次鈕、主鈕藏起來(.ctp-dir)",
      box.title === "ctp.closeTitle" && box.markKind === "real" && J(box.lines) === J(['ctp.close1{"rows":"tr.txfProd.tmf +2"}', "ctp.close2", 'ctp.invSubClose{"venue":"L:capital:s"}'])
      && box.alt.danger === true && box.alt.label === "ctp.closeTitle" && box.extra.className === "ctp-dir", box);
    { // 模擬交易＋統一同綁(稽核 ctpro-check6 B1／M7):排序第一家是 paper,{venue} 要寫 CTPro 路徑那家(統一),關閉部位副行與改回被擋的出路同一案例守
      const rep0 = c.rep, vid0 = c.trVenueId, vids0 = c.trVenueIds, bound = { credentials: true, pair: true, order: true, account: true };
      vm.runInContext(cf2("trVenueIds") + "\n" + cf2("trVenueId") + "\n" + cf2("trCtpOffBox") + "\n" + cf2("trCtpErrText") + "\n" + cf2("trCtpBack") + "\n" + cf2("trCtpBackRun") + "\nthis.back = trCtpBack; this.backRun = trCtpBackRun;", c);
      c.rep = { venues: { paper: bound, president: bound }, live: { president: { ok: true, positions: { TM2701: { side: "long", size: 1 } } } },
        ctpro_local: { route: { venue: "president", on: true }, last: {} }, halt: { halted: true, source: "reconciler", ctpro_tamper_kind: "stuck", ctpro_files: ["Blave_TMF"] } };
      const first = c.trVenueId();
      c.ask("op"); const pb = c.boxes.pop();
      c.back("op", "MISMATCH", [{ root: "TMF", book: 2, held: 1 }]); const bb = c.boxes.pop();
      ok("2 模擬交易＋統一同綁:排第一的是 paper,關閉部位的「庫存」副行與改回被擋的 backBlockDo 都寫統一(CTPro 路徑那家、短名)",
        first === "paper" && pb && pb.lines.indexOf('ctp.invSubClose{"venue":"L:president:s"}') >= 0
        && bb && bb.lines[bb.lines.length - 1] === 'ctp.backBlockDo{"venue":"L:president:s"}', [first, pb && pb.lines, bb && bb.lines]);
      c.rep = rep0; c.trVenueId = vid0; c.trVenueIds = vids0; }
    { // CTPro 還沒平掉的出場(CONFIRM_OFF):框換成勾選,勾了才帶著 ctproOff 再送一次(稽核 ctpro-shared-reads P2-2)
      const d = mkCtx(["capital"]), okBtn = { disabled: true, classList: { contains: () => false } }, runs = [];
      let next = { code: "CONFIRM_OFF", rows: [{ root: "MXF", book: 0, held: 0 }, { root: "TMF", book: 1, held: 1 }], exits: ["TMF"] };
      Object.assign(d, { $: () => okBtn, CTP: {}, TR: { sig: {} }, TR_CTP_LIB_CODES: ["CONFIRM_OFF"], delOkBusy() {}, delClose() {}, trPaintSet() {}, trReport: () => ({}), trCtpLive: () => "capital", trVenueLabel: (v) => v,
        trCtpLast: () => next, trPoll: async () => {}, trCtpSend: async (op, o) => { runs.push([op, o || null]); return { code: "SENT" }; }, Promise, setTimeout: (f) => f() });
      vm.runInContext(/const trCtpSign = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + ["trCtpOffBox", "trCtpErrText", "trCtpHeldTgt", "trCtpHolding", "trCtpBack", "trCtpBackRun"].map(cf2).join("\n") + "\nthis.back = trCtpBack; this.backRun = trCtpBackRun;", d);
      later.push((async () => {
        await d.backRun("op"); const qb = d.boxes.pop(), tick = qb.extra.kids[0];
        ok("2 改回:CTPro 還沒平掉的出場 → 講哪個商品幾口、主鈕停用、要勾「CTPro 已關掉交易進行中」",
          J(qb.lines) === J(['ctp.backExit{"rows":"tr.txfProd.tmf +1"}']) && qb.okDisabled === true && flatText(qb.extra) === "ctp.backOff" && J(runs) === J([["back", null]]), [qb, runs]);
        qb.onOk(); ok("2 改回:沒勾就算點到也不送", runs.length === 1);
        next = { code: "OK" }; tick.checked = true; tick.on(); const open = okBtn.disabled === false; qb.onOk(); await new Promise((r) => setTimeout(r, 5));
        ok("2 改回:勾了才開主鈕,帶 ctproOff 再送一次、過了記 ctpro_back", open && J(runs[1]) === J(["back", { ctproOff: true }]) && d.tracked.indexOf("ctpro_back") >= 0 && !d.boxes.length, runs);
        ok("2 改回:勾選框畫出記 ctpro_tick_shown、勾了按下去記 ctpro_tick,各一次", J(d.tracked) === J(["ctpro_tick_shown", "ctpro_tick", "ctpro_back"]), d.tracked);
        // 只是抱著(檔案不是 0):lib 沒講是哪個出場 → 不說「還沒平完」
        next = { code: "CONFIRM_OFF", rows: [{ root: "TMF", book: 1, held: 1 }], exits: [] };
        await d.backRun("op"); const hb = d.boxes.pop();
        ok("2 改回:只是抱著 → 先講關 CTPro,照樣要勾", J(hb.lines) === J(["ctp.back1", "ctp.back2"]) && hb.okDisabled === true && flatText(hb.extra) === "ctp.backOff", hb.lines);
        // 畫面自己看得出抱著:第一框就勾,不用再跳第二框
        const rep = (held, tgt) => { d.trReport = () => ({ live: { capital: { ok: true, positions: held ? { TM2701: { side: "long", size: held } } : {} } }, ctpro_local: { written: { TMF: { target: tgt } } } }); };
        const first = (held, tgt) => { rep(held, tgt); d.back("op"); return d.boxes.pop(); };
        const h1 = first(2, 2), h0 = first(0, 0), hx = first(2, 0), hp = first(2, 1), he = first(0, 1);
        ok("2 改回:抱著而且沒有走到一半的單 → 第一框就放勾選;沒有口數、出場或進場還沒走完的先不放(由 lib 講)", h1.okDisabled === true && h1.extra && J(h1.lines) === J(["ctp.back1", "ctp.back2"])
          && [h0, hx, hp, he].every((b) => !b.extra && !b.okDisabled && J(b.lines) === J(["ctp.back1", "ctp.back2"])), [h1.lines, h0.extra, hx.extra, hp.extra, he.extra]);
        runs.length = 0; next = { code: "READ_FAILED" }; h1.extra.kids[0].checked = true; h1.onOk(); await new Promise((r) => setTimeout(r, 5));
        const rb = d.boxes.pop(); next = { code: "MISMATCH", rows: [{ root: "TMF", book: 1, held: 2 }] }; rb.onOk(); await new Promise((r) => setTimeout(r, 5));
        const mb = d.boxes.pop(); next = { code: "OK" }; mb.onOk(); await new Promise((r) => setTimeout(r, 5));
        ok("2 改回:勾過再〔重新檢查〕不用重勾;口數不同那框之後要重新勾(可能又打開 CTPro 讓它送)", J(runs.map((x) => x[1])) === J([{ ctproOff: true }, { ctproOff: true }, null]) && !d.boxes.length, runs);
        const nh = first(2, 2); runs.length = 0; next = { code: "NOT_HALTED" }; nh.extra.kids[0].checked = true; nh.onOk(); await new Promise((r) => setTimeout(r, 5));
        const nb = d.boxes.pop(); next = { code: "OK" }; nb.onOk(); await new Promise((r) => setTimeout(r, 5));
        ok("2 改回:「先暫停下單」那框之後也要重新勾(中間啟動過下單,CTPro 可能又打開了)", J(runs.map((x) => x[1])) === J([{ ctproOff: true }, null]) && !d.boxes.length, runs);
        d.trReport = () => ({});
        d.back("op", "MISMATCH", [{ root: "TMF", book: 1, held: 1 }]); const eq = d.boxes.pop();
        ok("2 改回:沒有一列對不上 → 講這一步沒完成,不叫人等 CTPro 或到券商處理", J(eq.lines) === J(["ctp.stepFail"]), eq.lines);
      })()); }
    later.push((async () => {
      await c.run("op", ["TMF"]);
      ok("2 按下:只送 close TMF(不送 close_all)、框鎖著等結果、平完收框、記 ctpro_close", J(sends) === J([["close", "TMF"]]) && c.lockSeen.length > 0 && c.lockSeen.every(Boolean)
        && dom["del-scrim"].dataset.lock === undefined && !dom["del-cancel"].disabled && c.closed === 1 && c.tracked.indexOf("ctpro_close") >= 0, [sends, c.lockSeen]);
      sends.length = 0; c.reply = (root) => ({ code: root === "MXF" ? "OK" : "REFUSED", root });
      c.rep.halt.ctpro_files = ["Blave_MXF", "Blave_TMF"];
      await c.run("op", ["MXF", "TMF"]); const eb = c.boxes.pop();
      ok("2 好幾個商品一個一個送;擋下就停、框裡講原因(REFUSED → closeRefused)、不收框", J(sends) === J([["close", "MXF"], ["close", "TMF"]]) && c.closed === 1
        && eb && eb.lines[eb.lines.length - 1] === "ctp.closeRefused" && dom["del-scrim"].dataset.lock === undefined, [sends, eb && eb.lines]);
      // 5 秒內就跑完的 close:主行程直接回那個代碼(不是 SENT),畫面不讀 last——收盤也要講開盤後才平(稽核第七輪 R14)
      { const send0 = c.trCtpSend; c.trCtpSend = async (op, o) => { sends.push([op, o && o.root]); return { code: "QUEUED" }; };
        sends.length = 0; await c.run("op", ["TMF"]); const qb = c.boxes.pop(); c.trCtpSend = send0;
        ok("2 〔關閉部位〕收盤、5 秒內就回來(主行程直接回 QUEUED):講 closeShut＋「庫存」副行,不講沒平(R14;副行 Wei 12-21)", qb && J(qb.lines.slice(-2)) === J(["ctp.closeShut", 'ctp.invSubClose{"venue":"L:capital:s"}']), qb && qb.lines); }
      for (const [reply, key] of [[{ code: "FAILED" }, "ctp.closeLag"], [{ code: "QUEUED" }, "ctp.closeShut"], [{ code: "UNCONFIRMED" }, "ctp.closeAck"],
        [{ code: "RESUMED" }, "ctp.closeResumed"], [{ code: "NOT_HALTED" }, "ctp.ubNotHalted"], [{ code: "FLATTEN_BUSY" }, "ctp.flattenBusy"], [{ code: "BUSY" }, "ctp.flattenBusy"]]) {
        c.reply = (root) => Object.assign({ root }, reply); sends.length = 0;
        await c.run("op", ["TMF"]); const xb = c.boxes.pop();
        const said = xb && xb.lines.filter((x) => x !== 'ctp.invSubClose{"venue":"L:capital:s"}');
        ok("2 〔關閉部位〕回來 " + J(reply) + " → " + key + "(R12:不再借失敗框的句子;收盤要 reason 才分得出)", said && said[said.length - 1] === key, xb && xb.lines);
      }
      ok("2 〔關閉部位〕確認框的第 0 關句是 ctp.close2(主墨,在 lines 裡、不在 .cf-note),緊接「庫存」副行 invSubClose", J(box.lines.slice(-2)) === J(["ctp.close2", 'ctp.invSubClose{"venue":"L:capital:s"}']));
      for (const [code, key] of [["FAILED", "ctp.closeLag"], ["QUEUED", "ctp.closeShut"]]) {
        c.reply = (root) => ({ code, root }); sends.length = 0; await c.run("op", ["TMF"]); const db2 = c.boxes.pop();
        ok("2 〔關閉部位〕回 " + code + ":只留 ① 與回報句,兩句都叫人按「清」→ 接「庫存」副行(收盤 closeShut 也接,Wei 12-21)、鈕只剩〔關閉〕(檔案已是 0,再按沒事;R11 最終 必改 2)",
          db2 && /^ctp\.close1\{/.test(db2.lines[0]) && J(db2.lines.slice(1)) === J([key, 'ctp.invSubClose{"venue":"L:capital:s"}']) && db2.single === true && !db2.alt, db2);
      }
      c.reply = (root) => ({ code: "NOT_WRITTEN", root }); sends.length = 0; await c.run("op", ["TMF"]);
      { const nb2 = c.boxes.pop(); ok("2 〔關閉部位〕回 NOT_WRITTEN(0 沒寫進檔):講沒寫進去、留〔關閉部位〕再按(稽核第九輪 R17)",
          nb2 && nb2.alt && nb2.alt.label === "ctp.closeTitle" && nb2.lines[nb2.lines.length - 1] === "ctp.closeNotWritten", nb2 && nb2.lines); }
      c.reply = (root) => ({ code: "UNCONFIRMED", root }); sends.length = 0; await c.run("op", ["TMF"]);
      { const ab = c.boxes.pop(); ok("2 〔關閉部位〕回 UNCONFIRMED:照舊留〔關閉部位〕與第 0 關句(再寫一次 0 是對的出口)", ab && ab.alt && ab.alt.label === "ctp.closeTitle"
          && ab.lines.length === 4 && /^ctp\.close1\{/.test(ab.lines[0]) && J(ab.lines.slice(1)) === J(["ctp.close2", 'ctp.invSubClose{"venue":"L:capital:s"}', "ctp.closeAck"]), ab && ab.lines); }
      c.reply = (root) => ({ code: "RESUMED", root }); sends.length = 0; await c.run("op", ["TMF"]); const rb = c.boxes.pop();
      ok("2 〔關閉部位〕等的時候下單恢復了:框裡只留 closeResumed 與〔關閉〕(再按只會被擋;設計 closeResumed)", rb && J(rb.lines) === J(["ctp.closeResumed"]) && rb.single === true && !rb.alt, rb);
      c.CTP.busyClose = true; sends.length = 0; await c.run("op", ["TMF"]);
      ok("2 已經在跑再按不重送", sends.length === 0); c.CTP.busyClose = false;
      const b0 = dom["tr-ctp-close"]; b0.remove = () => { act.kids.splice(act.kids.indexOf(b0), 1); delete dom["tr-ctp-close"]; };
      c.paint(false); ok("2 on=false:鈕收掉", !dom["tr-ctp-close"] && act.kids.indexOf(b0) < 0);
    })());
    ok("2 頁首:暫停中、這台電腦、走 CTPro、篡改那三種才畫〔關閉部位〕;其他分支都收", /trPaintCtpClose\(state === "halted" && !TR\.pending && TR\.env === "local" && !!trCtpLive\(trReport\(\)\) && trCtpCloseRoots\(trReport\(\)\)\.length > 0\);/.test(tradeSrc)
      && (tradeSrc.match(/trPaintGoStop\(false\); trPaintCtpClose\(false\);/g) || []).length === 5 && /if \(!starting\) trPaintGoStop\(false\);\n  trPaintCtpClose\(false\);/.test(tradeSrc));   // 第 5 處:全部帳戶、帳戶層時頁首沒有鈕;頂列選了帳戶的頁首主鈕(trPaintScopeBtn)啟動在途時留〔暫停下單〕
    ok("2 送單選單當機重試中那句後面接〔暫停下單〕(送現行的 halt、記 ctpro_halt);暫停了那句就收(review-e3 必改 2)",
      /if \(TR\.ctpNote === "ctp\.retryRoute"\) \{\n\s+const b = trEl\("button", "btn-quiet hit44sq", t\("tr\.stop"\)\);[^\n]*\n\s+b\.addEventListener\("click", \(\) => \{ trackFeature\("ctpro_halt"\); trRun\("halted", \[\(S\) => trSend\(S, "halt", \{ reason: "desktop ui" \}\)\], "halt"\); \}\);/.test(tradeSrc)
      && /if \(TR\.ctpNote && trCtpPaused\(r\)\) TR\.ctpNote = false;/.test(tradeSrc));
  }
  { // S21:直接平的 back 還在跑(u.busyBack)時,trUbTick 換狀態叫 trUbShow 也不准蓋框
    const i = tradeSrc.indexOf("function trUbShow("), body = tradeSrc.slice(i, tradeSrc.indexOf("\n}\n", i) + 2);
    const boxes = []; const c = vm.createContext({ confirmBox: (o) => boxes.push(o), trCanonKey: (k) => k, trCtpLive: () => "capital", trReport: () => ({}), t: (k) => k,
      trUbMark: (o) => o, trUbRowsEl: () => null, delOkBusy() {}, trCtpUbFail: () => boxes.push("ctfail"), TR_UB_OPENER: null, trPaintSet() {}, TR: {},
      trUbVenue: (v) => v, trPadLatin: (x) => x, trUbApp: (v) => v, trUbSay: (k) => k, trUbTitle: (k) => k, trEl: () => ({}), trUbFailStateKey: () => "k", trUbKeep() {}, trUbClose() {} });
    vm.runInContext(body + "\nthis.show = trUbShow;", c);
    const u = { id: "capital", rows: [], state: "fail", lf: {}, m: {}, busyBack: true };
    c.show({ ub: u, env: "local" });
    const blocked = boxes.length === 0;
    u.busyBack = false; c.show({ ub: u, env: "local" });
    ok("2 S21 back 跑的時候 trUbShow 不開框;跑完照常開", blocked && boxes.length === 1, boxes); }
  ok("2 埋點每次開 app 最多一次", /if \(!trCtproOffSeen\) \{ trCtproOffSeen = true; trackFeature\("ctpro_off_shown"\); \}/.test(tradeSrc));
  ok("3 總覽事件列:CTPro 模式(含路徑檔讀不到)暫停的附註寫 CTPro 守住最後的口數,不寫「平倉與停損停利照常執行」;紀錄的那列與畫面補的那列都換(R11 最終 必改 4)",
    /closes \? null\n\s+: trCtpHaltMode\(r\) \? t\("ctp\.evHaltNote"\) : trHaltStopsAll\(d\) \|\| trHaltFreeze\(r\) \? null : t\("tr\.ov\.evHaltNote"\);/.test(tradeSrc)
    && /else if \(!closes && trCtpHaltMode\(r\)\) body\.append\(" ", trEl\("span", "dim", "— " \+ t\("ctp\.evHaltNote"\)\)\);[^\n]*\n\s*else if \(!closes && trExitsRun\(r\)\)/.test(tradeSrc));
  // 3. 事件列
  const evRow = (e, back) => { const b = el("div"); on.ev(b, e, back); return b.kids.map((k) => (k.className ? k.className + ":" : "") + k.text); };
  { const r0 = { ts: 1, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", p1: true, why: "recovered_short", held: 1, target: 2 };
    ok("3 恢復後對不上:另一組標題與附註(記的是寫入當下的數字),不寫成「沒跟上」;對上那列照用「已跟上」",
      J(evRow(r0, false)) === J(['err:ctp.evShort{"prod":"tr.txfProd.tmf"}', " ", 'dim:— ctp.evShortNote{"held":"+1","tgt":"+2"}']) && evRow(r0, true)[0] === "ctp.evLagOk", evRow(r0, false));
    const r00 = Object.assign({}, r0, { target: 0 });
    ok("3 恢復後對不上、目標是 0:附註換成按「清」那一版(evShortNoteZero;補／清 12-14)", evRow(r00, false)[2] === 'dim:— ctp.evShortNoteZero{"held":"+1"}', evRow(r00, false)); }
  { const ov = { ts: 1, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", p1: true, why: "unexplained", held: 3, target: 2 };
    ok("3 多出曝險提醒(舊列沒存 n):紅字自己的標題,附註走不帶口數那句(NoN),不是「沒跟上」",
      J(evRow(ov, false)) === J(['err:ctp.evOver{"prod":"tr.txfProd.tmf"}', " ", 'dim:— ctp.evOverNoteNoN{"held":"+3","tgt":"+2"}']), evRow(ov, false));
    const ovn = Object.assign({}, ov, { n: 2, far: 1, target: 2 });
    ok("3 多出曝險提醒(帶 n、far):附註帶要平的口數,目標用機器算口數的那個(far)",
      J(evRow(ovn, false)) === J(['err:ctp.evOver{"prod":"tr.txfProd.tmf"}', " ", 'dim:— ctp.evOverNote{"held":"+3","tgt":"+1","n":"2"}']), evRow(ovn, false));
    const mm = Object.assign({}, ov, { over: false, held: -1 });
    ok("3 對不上但不是比目標多(over false):evMismatch 那組", J(evRow(mm, false)) === J(['err:ctp.evMismatch{"prod":"tr.txfProd.tmf"}', " ", 'dim:— ctp.evMismatchNote{"held":"\u22121","tgt":"+2"}']), evRow(mm, false));
    const roll = Object.assign({}, mm, { months: 2, held: 2, target: 1 });
    ok("3 對不上而帳上兩個月份(F9):evMismatchNoteRoll", evRow(roll, false)[2] === 'dim:— ctp.evMismatchNoteRoll{"held":"+2","tgt":"+1"}', evRow(roll, false));
    const ovc = Object.assign({}, ov, { n: 1, far: 2, count: 4 });
    ok("3 多出提醒開著的那列帶 ×N(F2)", J(evRow(ovc, false).slice(0, 3)) === J(['err:ctp.evOver{"prod":"tr.txfProd.tmf"}', " ", "mono dim:×4"]), evRow(ovc, false));
    ok("3 多出提醒結束、帳上對上目標:「帳上已對上目標」,不是「CTPro 已跟上」(F8)", J(evRow(ov, true)) === J(['ctp.evOverOk{"prod":"tr.txfProd.tmf"}']), evRow(ov, true));
    const ms = (state, target) => ({ ts: 1, symbol: "TMF", exchange: "capital", kind: "ctpro_lag", p1: false, why: "manual_short", held: 0, target, state });
    const note = (e) => evRow(e, false)[2];
    ok("3 手動平倉改帳:附註照機器 state——只有 reentered 講重新進場,沒帶 state 的舊列當 lowered(稽核 R3-2)",
      evRow(ms("lowered", 0), false)[0] === 'hl:ctp.evManual{"prod":"tr.txfProd.tmf"}' && note(ms("lowered", 0)) === 'dim:— ctp.evManualNoteLowered{"tgt":"0"}'
      && note(ms("pending", 0)) === 'dim:— ctp.evManualNotePending{"tgt":"0"}' && note(ms("reentered", 2)) === 'dim:— ctp.evReenteredNote{"tgt":"+2"}'
      && evRow(ms("reentered", 2), false)[0] === 'hl:ctp.evReentered{"prod":"tr.txfProd.tmf"}'
      && note(ms("reentry_held", 2)) === 'dim:— ctp.evManualNoteHeld{"tgt":"+2"}' && note(ms(undefined, 0)) === 'dim:— ctp.evManualNoteLowered{"tgt":"0"}',
      [note(ms("lowered", 0)), note(ms("reentered", 2))]); }
  ok("3 被換掉的列(ended superseded:每小時換列、改寫成重新進場)整列不畫,同一商品只留開著那一列(F2)",
    tradeSrc.includes('if (e.ended === "superseded" && (e.why === "unexplained" || e.why === "manual_short")) return;')
    && tradeSrc.indexOf('if (e.ended === "superseded"') < tradeSrc.indexOf("push(ms, (body) => trCtproEvRow(body, e, !!back)); return;"));
  ok("3 核對口數:帳上比帳本多(同一邊)講平掉多的(F12;不帶口數,表格已逐列列出,設計師 12-21),其他照原句",
    /const extra = CTP\.rows\.find\(\(x\) => x\.held && \(x\.book === 0 \|\| \(x\.book > 0\) === \(x\.held > 0\)\) && Math\.abs\(x\.held\) > Math\.abs\(x\.book\)\);/.test(tradeSrc)
    && tradeSrc.includes('t("ctp.mismatchDoOver", { venue: trVenueLabel(CTP.venue, true) })'));
  ok("3 頁首「沒跟上」不收有自己句子的 ctpro_lag(恢復後對不上、寫不進去、unexplained、manual_short)",
    /const TR_CTPRO_OWN_WHY = \["recovered_short", "write_failed", "unexplained", "manual_short"\];/.test(tradeSrc)
    && tradeSrc.includes("trCtproOff(e) || TR_CTPRO_OWN_WHY.indexOf(e.why) >= 0 || e.released === true"));
  ok("3 停用:紅字標題、附註講後果與請聯繫我們", J(evRow(off("TMF", 10), false)) === J(['err:ctp.evOff{"file":"Blave_TMF"}', " ", 'dim:— ctp.evOffNote{"prod":"tr.txfProd.tmf"}']), evRow(off("TMF", 10), false));
  ok("3 恢復:強調色一列「CTPro 恢復跟 Blave_TMF」", J(evRow(off("TMF", 10), true)) === J(['hl:ctp.evOn{"file":"Blave_TMF"}']));
  const lag = (p1) => ({ ts: 1, symbol: "MXF", exchange: "capital", kind: "ctpro_lag", p1 });
  ok("3 沒跟上:P2 強調色、P1 紅字加附註、跟上一般字", evRow(lag(false), false)[0] === "hl:ctp.evLag" && evRow(lag(true), false)[0] === "err:ctp.evLag1"
    && evRow(lag(true), false).slice(-1)[0] === "dim:— ctp.evLag1Note" && evRow(lag(false), true)[0] === "ctp.evLagOk");
  { const c = { trMs: (x) => (typeof x === "number" ? x * 1000 : null) }; vm.createContext(c);
    vm.runInContext(cut("function trUnconfirmedRows(errs) {", "\n/* 列下面那一句") + "\nthis.f = trUnconfirmedRows;", c);
    const marks = (e) => c.f([e]).map((x) => (x.back ? "back" : "row"));
    ok("3 解除的停用列:CTPro 重新啟用多畫一列恢復;送單路徑關掉而解除的(ended route_off)不畫恢復",
      J(marks(off("TMF", 10, { released: true, released_at: 20 }))) === J(["row", "back"]) && J(marks(off("TMF", 10, { released: true, released_at: 20, ended: "route_off" }))) === J(["row"])
      && J(marks(off("TMF", 10))) === J(["row"])); }
  ok("3 事件列:CTPro 那兩型只在開關裡、或這台已經走 CTPro 的券商才走自己的列;解除那列(back)別家照舊不畫",
    tradeSrc.includes("if ((trCtproOff(e) || e.kind === \"ctpro_lag\") && trCtpVisible(r, e.exchange) && TR_CTPRO_ROOTS.indexOf(e.symbol) >= 0) {\n")
    && tradeSrc.includes("      push(ms, (body) => trCtproEvRow(body, e, !!back)); return;\n    }\n    if (back) return;")
    && tradeSrc.includes("if (back && (e.why === \"manual_short\" || (e.why === \"unexplained\" && e.ended))) return;")); }

// 4. 埋點與字串
const tel = fs.readFileSync(path.join(SHELL, "telemetry.js"), "utf8");
ok("4 ctpro_off_shown 在外殼 feature_used 白名單、≤16 字", tel.includes('"ctpro_off_shown"') && "ctpro_off_shown".length <= 16);
{ const strings = fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8");
  const keys = [...new Set([...tradeSrc.matchAll(/t\("(ctp\.[A-Za-z0-9.]+)"/g)].map((m) => m[1]))];
  const miss = keys.filter((k) => (strings.match(new RegExp('"' + k.replace(/\./g, "\\.") + '":', "g")) || []).length !== 2);
  ok("4 畫面用到的 ctp.* 字串兩語都有", keys.length >= 15 && miss.length === 0, miss);
  ok("4 前綴不用 ct.(那是換合約)", !/t\("ct\.(?:off|ev|alert|chk)/.test(tradeSrc)); }

{ const app = fs.readFileSync(path.join(SHELL, "renderer", "app.js"), "utf8"), po = fs.readFileSync(path.join(SHELL, "i18n", "zh.po"), "utf8");
  ok("4 隱私清單第 22 條講 CTPro 送單;開關非空、或這台路徑還開著(開關清空後照樣會埋點)才列", /msgid "priv\.c\.feat\.22"\nmsgstr "CTPro 送單：/.test(po)
    && app.includes('(k !== "priv.c.feat.22" || (typeof CTPRO_BROKERS !== "undefined" && (trCtpAny() || trCtpAnyRouted())))')
    && /function trCtpAnyRouted\(\) \{ const rt = trCtpRoute\(TR_BAGS\.local\.st && TR_BAGS\.local\.st\.report\); return !!rt && rt\.on === true; \}/.test(tradeSrc)); }

// 6. 設定框與部位表(畫面這層;純函式切出來跑,DOM 換成假的)
{ const cutF = (name) => { const i = tradeSrc.indexOf(name), j = tradeSrc.indexOf("\n}\n", i); return tradeSrc.slice(i, j + 3); };
  const mkC = (rep, brokers) => {
    const c = mkCtx(brokers || ["capital"]); c.rep = rep; c.trReport = () => c.rep; c.trVenueId = () => "capital"; c.tr2 = (n) => String(n).padStart(2, "0");
    c.trTwFutCanon = (k) => k; c.CTP = { open: false };
    vm.runInContext([/const trCtpInfo = [^\n]*/, /const trCtpRoute = [^\n]*/, /const trCtpHalted = [^\n]*/].map((re) => re.exec(tradeSrc)[0].replace(/^const /, "var ")).join("\n")
      + "\n" + /function trCtpOn\([^\n]*/.exec(tradeSrc)[0] + "\n" + cutF("function trCtpCells(") + cutF("function trCtpLast(") + "\nthis.cells = trCtpCells;", c);
    return c;
  };
  const cell = () => { const n = el("td", "n buy"); n.querySelectorAll = () => n.kids.filter((k) => k.className && k.className.indexOf("sub") >= 0).map((k) => Object.assign(k, { remove: () => { n.kids.splice(n.kids.indexOf(k), 1); } })); return n; };
  const base = (extra) => Object.assign({ venues: { capital: {} }, halt: { halted: false }, order_errors: [], ctpro_local: { route: { venue: "capital", on: true, folder: "C:\\x" }, written: { TMF: { target: 3, at: 1797000000 } } } }, extra || {});
  const run = (rep, d, wait, ts = 3) => { const c = mkC(rep), tc = cell(), dc = cell(); c.cells("TMF", ts, ts - d, tc, dc, !!wait); return { tip: tc.title || "", tc: tc.kids.map((k) => k.text), dc: [dc.className].concat(dc.kids.map((k) => k.text)) }; };
  let r = run(base(), 1);
  ok("6 部位表:寫檔後還在寬限內 → 差額灰字、不上買賣綠紅,小字等 CTPro;目標格小字寫入時間", J(r.dc) === J(["n hold", "ctp.waitCt"]) && /^ctp\.written/.test(r.tc[0]), r);
  r = run(base({ order_errors: [{ kind: "ctpro_lag", symbol: "TMF", exchange: "capital", p1: false }] }), 1);
  ok("6 部位表:沒跟上 → 紅(ct-bad)、小字沒跟上", J(r.dc) === J(["n ct-bad", "ctp.lagCt"]), r);
  r = run(base({ order_errors: [{ kind: "ctpro_lag", why: "ctpro_disabled", symbol: "TMF", exchange: "capital", p1: true }, { kind: "ctpro_lag", symbol: "TMF", exchange: "capital" }] }), -2);
  ok("6 部位表:停用蓋過沒跟上 → 小字 CTPro 已停用", J(r.dc) === J(["n ct-bad", "ctp.offCt"]), r);
  r = run(base({ halt: { halted: true } }), 1);
  ok("6 部位表:暫停中照常判斷 → 等 CTPro(Blave 不改檔,CTPro 照最後寫的口數守著)", J(r.dc) === J(["n hold", "ctp.waitCt"]), r);
  { const closed = (extra) => Object.assign(base({ halt: { halted: true } }), { ctpro_local: { route: { venue: "capital", on: true, folder: "C:\\x" }, written: extra } });
    r = run(closed({ TMF: { target: 0, at: 1797000000 } }), 1, false, 1);
    ok("6 部位表:平倉完、還在暫停(檔 0、帳上 0、策略目標 +1)→ 差額灰字,不說等 CTPro;目標格不掛寫 0 的時間、提示也不說那是寫給 CTPro 的口數", J(r.dc) === J(["n hold"]) && r.tc.length === 0 && r.tip === "", r);
    r = run(closed({ TMF: { target: 0, at: 1797000000 } }), 0, false, 1);
    ok("6 部位表:寫了 0、帳上還有 1(策略目標也是 1)→ 差額 0,照舊不掛字", J(r.dc) === J(["n na"]) && r.tc.length === 0, r);
    r = run(closed({ TMF: { target: 0, at: 1797000000 } }), -1, false, 1);
    ok("6 部位表:檔跟帳上不同(CTPro 還有得送)→ 等 CTPro,但目標不是寫的那個數就不掛時間", J(r.dc) === J(["n hold", "ctp.waitCt"]) && r.tc.length === 0, r);
    r = run(closed({}), 1, false, 1);
    ok("6 部位表:Blave 還沒寫過這個商品的檔 → 沒有在等 CTPro", J(r.dc) === J(["n hold"]) && r.tc.length === 0 && r.tip === "", r); }
  r = run(base({ halt: { halted: true }, order_errors: [{ kind: "ctpro_lag", symbol: "TMF", exchange: "capital", p1: false }] }), 1);
  ok("6 部位表:暫停中沒跟上照樣紅", J(r.dc) === J(["n ct-bad", "ctp.lagCt"]), r);
  r = run(base(), 0);
  ok("6 部位表:差額 0 → na,不寫寫入時間", J(r.dc) === J(["n na"]) && r.tc.length === 0, r);
  r = run(Object.assign(base(), { ctpro_local: { route: { venue: "capital", on: false } } }), 1);
  ok("6 部位表:送單路徑沒開 → 照舊(不動格子)", J(r.dc) === J(["n buy"]), r);
  const c0 = mkC(base(), []); const tc0 = cell(), dc0 = cell(); c0.cells("TMF", 3, 2, tc0, dc0, false);
  ok("6 部位表:開關空、這台已經走 CTPro → 照畫 CTPro 模式(Wei 12-14)", dc0.className === "n hold" && dc0.kids.some((k) => k.text === "ctp.waitCt"), dc0.className);
  { const cn = mkC(Object.assign(base(), { ctpro_local: { route: { venue: "capital", on: false } } }), []); const t1 = cell(), d1 = cell(); cn.cells("TMF", 3, 2, t1, d1, false);
    ok("6 部位表:開關空、路徑沒開 → 照舊", d1.className === "n buy" && !d1.kids.length); }
  { const vis = (brokers, rep) => { const c = mkC(rep, brokers); c.TR = { env: "local" }; c.window = { blave: { platform: "win32" } };
      vm.runInContext(/function trCtpShown\([^\n]*/.exec(tradeSrc)[0] + "\nthis.shown = trCtpShown;", c); return c.shown("capital"); };
    ok("6 設定 › 送單:開關空時,有路徑的人看得到(才改得回來)、沒路徑的人看不到;開關有券商時都看得到",
      vis([], base()) === true && vis([], Object.assign(base(), { ctpro_local: { route: { venue: "capital", on: false } } })) === false
      && vis([], Object.assign(base(), { ctpro_local: { route: null } })) === false && vis(["capital"], Object.assign(base(), { ctpro_local: { route: null } })) === true); }
  // 上一步的結果:送出之後的才算
  const c1 = mkC(base({ ctpro_local: { route: {}, last: { check: { code: "OK", at: 100 } } } }));
  c1.CTP.sent = { op: "check", at: 200000 };
  ok("6 結果比送出早 → 不算(等新的那份)", vm.runInContext("trCtpLast('check')", c1) === null);
  c1.CTP.sent = { op: "check", at: 100000 };
  ok("6 結果比送出晚 → 算", vm.runInContext("trCtpLast('check')", c1).code === "OK");
  { // 送單選單(行為):照 runtime 交的 can_route 放行;擋下時下單程式在跑講先暫停、沒在跑講等幾分鐘(稽核第二輪 R2、S7)
    const pick = (rep, state, brokers, want, daemon) => {
      const c = mkC(rep, brokers); const box = el("div"); const sels = [], calls = [];
      c.TR = { env: "local", sig: {}, ctpNote: null, st: { report: { daemon: daemon || {} } } }; c.window = { blave: { platform: "win32" } };
      c.trSec = (x) => x; c.trExecState = () => state; c.trPaintSet = () => {}; c.srSay = () => {};
      c.trCtpOpen = () => calls.push("open"); c.trCtpBack = () => calls.push("back");
      const realEl = c.trEl; c.trEl = (tag, cls, text) => { const n = realEl(tag, cls, text); n.setAttribute = () => {}; if (tag === "select") sels.push(n); return n; };
      vm.runInContext(/const trCtpPaused = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + cutF("const trCtpWhyNot = () => {").replace(/^const /, "var ")
        + "\n" + /function trCtpShown\([^\n]*/.exec(tradeSrc)[0] + "\n" + cutF("function trSetRow(") + "\n" + cutF("function trCtproSection(")
        + "\n" + /const TR_ACCT_ID_RE = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + cutF("function trMulti(") + "\n" + /function trAcctVenue\([^\n]*/.exec(tradeSrc)[0] + "\n" + cutF("function trCtpMulti(")
        + "\nthis.sec = trCtproSection;", c);
      c.sec(box, rep, "capital");
      const sel = sels[0]; if (!sel) return { shown: false };
      sel.value = want; sel.on();
      return { shown: true, calls, note: c.TR.ctpNote, value: sel.value };
    };
    const routed = (extra) => Object.assign(base(), { halt: { halted: false } }, { ctpro_local: Object.assign({ route: { venue: "capital", on: true, folder: "C:\\x" } }, extra) });
    let r6 = pick(routed({ can_route: true }), "halted", [], "d");
    ok("6 開關清空、app 重開(畫面「已暫停」、沒有 HALT 檔)、路徑開著:選 Blave 直接送 → 開改回框(runtime can_route 放行)",
      r6.shown && J(r6.calls) === J(["back"]) && !r6.note, r6);
    r6 = pick(routed({ can_route: false }), "halted", [], "d");
    ok("6 runtime 還沒確定(重開後幾分鐘、當機重試中):彈回,講等幾分鐘,不叫人按不存在的暫停鈕", r6.calls.length === 0 && r6.note === "ctp.waitRoute" && r6.value === "c", r6);
    r6 = pick(routed({ can_route: false }), "dead", [], "d", { reconciler: { wanted: true } });
    ok("6 當機重試中(supervisor 還想重啟):彈回,講另一句(不是「幾分鐘」)", r6.calls.length === 0 && r6.note === "ctp.retryRoute", r6);
    r6 = pick(routed({ can_route: false }), "running", ["capital"], "d");
    ok("6 下單程式在跑:彈回,講先暫停", r6.calls.length === 0 && r6.note === "ctp.needPause", r6);
    r6 = pick(Object.assign(base(), { ctpro_local: { route: null, can_route: true } }), "dead", ["capital"], "c");
    ok("6 從沒啟動過(runtime 放行):選交給 CTPro → 開設定框", J(r6.calls) === J(["open"]), r6);
    r6 = pick(Object.assign(base(), { halt: { halted: true }, ctpro_local: { route: null } }), "halted", ["capital"], "c");
    ok("6 舊 runtime 沒有 can_route:退回看 HALT", J(r6.calls) === J(["open"]), r6); }
  { // 三家全開(Wei 12-22):永豐跟統一一樣畫,「交給 CTPro…」能選;同券商兩個帳戶只出 multiAcct;不在開關裡的券商整區不出(沒有「還沒開放」列)
    const draw = (rep, venue, brokers, env, platform) => {
      const c = mkC(rep, brokers); const box = el("div"); const sels = [];
      vm.runInContext(/const trCtpLibReady = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var "), c);   // 真的讀 lib_ready,不用 mkCtx 的「已好」
      c.TR = { env: env || "local", sig: {}, ctpNote: null, st: { report: {} } }; c.window = { blave: { platform: platform || "win32" } };
      c.trSec = (x) => x; c.trExecState = () => "halted"; c.trPaintSet = () => {}; c.srSay = () => {}; c.trCtpOpen = () => {}; c.trCtpBack = () => {};
      c.trVenueLabel = (v) => "L:" + v;
      const realEl = c.trEl; c.trEl = (tag, cls, text) => { const n = realEl(tag, cls, text); n.attrs = {}; n.setAttribute = (k, v) => { n.attrs[k] = v; };
        n.querySelector = (q) => n.kids.find((k) => k.tag === "option" && q === 'option[value="' + k.value + '"]') || null; if (tag === "select") sels.push(n); return n; };
      vm.runInContext(/const trCtpPaused = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + cutF("const trCtpWhyNot = () => {").replace(/^const /, "var ")
        + "\n" + /function trCtpShown\([^\n]*/.exec(tradeSrc)[0] + "\n" + cutF("function trSetRow(") + "\n" + cutF("function trCtproSection(")
        + "\n" + /const TR_ACCT_SCOPED_RE = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + /const TR_ACCT_ID_RE = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + cutF("function trMulti(") + "\n" + /function trAcctVenue\([^\n]*/.exec(tradeSrc)[0] + "\n" + cutF("function trCtpMulti(")
        + "\nthis.sec = trCtproSection;", c);
      c.sec(box, rep, venue);
      const sel = sels[0], opt = sel ? sel.querySelector('option[value="c"]') : null;
      return { shown: !!sel, off: !!(opt && opt.disabled), desc: sel ? sel.attrs["aria-describedby"] || null : null,
        notes: box.kids.filter((k) => k.tag === "p").map((k) => k.id) };
    };
    const brk = JSON.parse(mf[1]), sp = (cl) => ({ venues: { sinopac: {} }, halt: { halted: true }, ctpro_local: Object.assign({ lib_ready: true, route: null, can_route: true }, cl || {}) });
    let d = draw(sp(), "sinopac", brk);
    ok("6 永豐在開關裡:送單區照畫,「交給 CTPro…」能選、沒有原因句",
      d.shown && !d.off && d.desc === null && J(d.notes) === J([]), d);
    d = draw(sp(), "sinopac", ["capital", "president"]);
    ok("6 不在開關裡的券商:整區不出(「還沒開放」那列已拿掉)", !d.shown && J(d.notes) === J([]), d);
    d = draw(sp({ lib_ready: false }), "sinopac", brk);
    ok("6 永豐、lib 還沒好:整區不出(跟其他券商一樣)", !d.shown, d);
    d = draw(sp(), "sinopac", brk, "cloud");
    ok("6 永豐、雲端視角:不出", !d.shown, d);
    d = draw(sp(), "sinopac", brk, "local", "darwin");
    ok("6 永豐、不是 Windows:不出", !d.shown, d);
    d = draw(sp({ route: { venue: "sinopac", on: true, folder: "C:\\x" } }), "sinopac", brk);
    ok("6 永豐已經走 CTPro:照常畫、不停用、沒有原因句(能改回直接送)", d.shown && !d.off && J(d.notes) === J([]), d);
    d = draw(Object.assign(sp(), { trade_accounts: [{ id: "sinopac" }, { id: "sinopac__a2" }] }), "sinopac", brk);
    ok("6 永豐兩個帳戶:跟統一一樣只出 multiAcct,aria-describedby 指它",
      d.shown && d.off && d.desc === "tr-ctp-ma" && J(d.notes) === J(["tr-ctp-ma"]), d);
    d = draw(Object.assign(sp(), { venues: { president: {} }, trade_accounts: [{ id: "president" }, { id: "president__a2" }] }), "president", brk);
    ok("6 統一兩個帳戶:照舊只出 multiAcct", d.shown && d.off && d.desc === "tr-ctp-ma" && J(d.notes) === J(["tr-ctp-ma"]), d);
    d = draw(Object.assign(sp(), { venues: { president: {} } }), "president", brk);
    ok("6 統一在開關裡:不停用、沒有原因句", d.shown && !d.off && J(d.notes) === J([]), d); }
  ok("6 設定框:第 4 步才能按〔開始交給 CTPro〕(aria-disabled + title 先完成前三步);第 5 步換〔關閉〕〔啟動下單〕",
    /if \(CTP\.step === 4\) \{ ok\.removeAttribute\("title"\); if \(CTP\.busy\) delOkBusy\(true\); else ok\.removeAttribute\("aria-disabled"\); \}[^\n]*\n\s+else \{ ok\.setAttribute\("aria-disabled", "true"\); ok\.title = t\("ctp\.goWhy"\); \}/.test(tradeSrc)
    && /if \(CTP\.step === 5\) \{ ok\.textContent = t\("tr\.start"\);/.test(tradeSrc));
  { // 第 3～5 步真的畫一次:商品那一項、首頁核對、CTPro 裡沒有這個商品、交出去途中、換到第 5 步的 0.6 秒(ctpro-guide-review-2026-12-22 §6)
    const appSrc = fs.readFileSync(path.join(SHELL, "renderer", "app.js"), "utf8"), capSrc = fs.readFileSync(path.join(SHELL, "renderer", "capital.js"), "utf8");
    const fnOf = (src, name) => { const i = src.search(new RegExp("^(async )?function " + name + "\\(", "m")); return src.slice(i, src.indexOf("\n}", i) + 2); };
    const node = (tag, cls, text) => { const n = el(tag, cls, text), on = new Set(); Object.defineProperty(n, "textContent", { get: () => flatText(n), set: (v) => { n.kids = []; n.text = String(v); } });
      return Object.assign(n, { attrs: {}, disabled: false, title: "", setAttribute(k, v) { n.attrs[k] = v; }, getAttribute: (k) => (k in n.attrs ? n.attrs[k] : null), removeAttribute(k) { if (k === "title") n.title = ""; delete n.attrs[k]; },
        classList: { contains: (x) => on.has(x), toggle: (x, v) => { if (v) on.add(x); else on.delete(x); } }, contains: () => false, querySelector: () => null, focus() {} }); };
    const dom = {}, started = [], paint = {};
    ["del-ok", "del-cancel", "del-modal", "tr-tab-set"].forEach((k) => { dom[k] = node("button"); });
    const c = { t: (k, v) => k + (v ? J(v) : ""), LANG: "zh", $: (id) => dom[id], trEl: node, document: { activeElement: null, createElement: (x) => node(x), createDocumentFragment: () => node("frag") }, window: { blave: {} },
      delCtx: { armAt: 0, dblGuard: false }, now: 1000000, tracked: [], trackFeature: (n) => c.tracked.push(n), trReport: () => ({}), trCtpRoute: () => ({ folder: "C:\\CT" }), trCtpLast: () => c.last, trCtpSmall: () => null, trCtpSend: async () => ({ code: "SENT" }), trPollSoon() {},
      trCtproList: (x) => x.join("+"), trCtpErrText: (x) => "ERR:" + x, capErr: (x) => node("p", "err", x), capDo: (x) => node("p", "", x), capActs: (...x) => { const n = node("div"); n.append(...x.filter(Boolean)); return n; },
      capBtn: (cls, s, fn, id) => Object.assign(node("button", cls, s), { id, go: fn }), caplTodo: (items) => { paint.items = items.map(([m, s]) => [typeof m === "string" ? m : m.textContent, s || null]); return node("ol"); },
      capRow: (st, n, r, x) => { const li = node("li"); if (x) li.append(x); return li; }, delClose() {}, trCtpClose() {}, trAskStart: () => started.push(1), last: null };
    c.Date = { now: () => c.now }; vm.createContext(c);
    const line = (src, k) => new RegExp("^const " + k + " = [^\\n]*", "m").exec(src)[0].replace(/^const /, "var ");
    vm.runInContext(["TR_CHANGED_ARM_MS", "TR_CTPRO_PROD", "trCtproProd", "TR_CTP_LIB_CODES", "TR_CTP_PRE", "trCtpHome", "TR_ACCT_SCOPED_RE", "trCtpLots", "trCtpFiles", "trCtpSign"].map((k) => line(tradeSrc, k)).join("\n") + "\n" + line(capSrc, "capFrag") + "\n"
      + ["btnBusy", "delOkBusy"].map((n) => fnOf(appSrc, n)).join("\n") + "\n" + ["trAcctVenue", "trCtpProdItems", "trCtpPaint", "trCtpStep", "trCtpTick", "trCtpFoot"].map((n) => fnOf(tradeSrc, n)).join("\n")
      + "\nfunction press(detail) { const e = { detail };\n" + /  if \(delCtx && \(\(delCtx\.dblGuard[^\n]*/.exec(appSrc)[0] + "\n trCtpFoot(); }", c);
    const main = dom["del-ok"], find = (n, id) => (n.id === id ? n : (n.kids || []).map((k) => find(k, id)).find(Boolean));
    let venue = "capital";
    const show = (...roots) => { c.CTP = { open: true, box: node("div"), step: 3, venue, rows: roots.map((root) => ({ root, book: 0, held: 0 })) }; vm.runInContext("trCtpPaint()", c); return paint.items; };
    const F = (k, v) => k + J(v), pick = (r, p) => F("ctp.cfgPick2", { file: "Blave_" + r, prod: "tr.txfProd." + p, code: r }), home = (r, pre) => F("ctp.cfgHomeItem", { file: "Blave_" + r, pre }), is = (r, p) => F("ctp.cfgHomeProd", { file: "Blave_" + r, prod: "tr.txfProd." + p });
    let it = show("TMF");
    ok("6 第 3 步只有微台:先勾「模」、商品自己一項(預設小台、差 5 倍)、倍數、最後回首頁核對", J(it.slice(2)) === J([["ctp.cfg3ctp.cfg3warn", null],
      [F("ctp.cfgProdTmf", { list: pick("TMF", "tmf") }), "ctp.cfgProdSub"], ["ctp.cfg4", null], [F("ctp.cfgHome", { list: home("TMF", "TM") }), "ctp.cfgHomeSub"]]), it);
    it = show("TXF", "MXF", "TMF");
    ok("6 第 3 步三個都有:要改的只列大台、微台,核對三個都列", it[3][0] === F("ctp.cfgProdTmf", { list: pick("TXF", "txf") + "ctp.listSep" + pick("TMF", "tmf") })
      && it[5][0] === F("ctp.cfgHome", { list: [is("TXF", "txf"), home("MXF", "M"), home("TMF", "TM")].join("ctp.listSep") }), it);
    it = show("TXF", "MXF");
    ok("6 第 3 步沒有微台:不講 5 倍、沒有往下捲那句", it[3][0] === F("ctp.cfgProd", { list: pick("TXF", "txf") }) && it[3][1] === null, it);
    const homeOf = (v) => { venue = v; const s = show("TXF", "MXF", "TMF")[5][0]; venue = "capital"; return s; }, H = (...x) => F("ctp.cfgHome", { list: x.join("ctp.listSep") });
    ok("6 首頁核對的字頭照券商、只講量過的:統一只有微台;永豐不出字頭、三個都講商品名(帶帳戶尾碼也一樣)", homeOf("president") === H(is("TXF", "txf"), is("MXF", "mxf"), home("TMF", "TM"))
      && ["sinopac", "sinopac__a2"].every((v) => homeOf(v) === H(is("TXF", "txf"), is("MXF", "mxf"), is("TMF", "tmf"))) && homeOf("capital__a2") === homeOf("capital"), ["president", "sinopac"].map(homeOf));
    ok("6 第 3 步只有小台:用預設、首頁核對不出;沒有商品時兩項都不出", J(show("MXF").slice(3)) === J([["ctp.cfgProdMxf", null], ["ctp.cfg4", null]]) && J(show().slice(3)) === J([["ctp.cfg4", null]]));
    { const any = (r, p) => F("ctp.cfgPickAny", { file: "Blave_" + r, prod: "tr.txfProd." + p, code: r });
      const spOf = (v, ...roots) => { venue = v; const x = show(...roots).slice(3); venue = "capital"; return J(x); };
      const want = (list, hm) => J([[F("ctp.cfgProdAny", { list }), null], ["ctp.cfg4", null], [H(hm), "ctp.cfgHomeSub"]]);
      ok("6 永豐第 3 步只有小台:照檔名選、首頁核對都出", ["sinopac", "sinopac__a2"].every((v) => spOf(v, "MXF") === want(any("MXF", "mxf"), is("MXF", "mxf"))), spOf("sinopac", "MXF"));
      ok("6 永豐第 3 步有微台:小台也列,不講預設、不講往下捲", spOf("sinopac", "MXF", "TMF") === want(any("MXF", "mxf") + "ctp.listSep" + any("TMF", "tmf"), is("MXF", "mxf") + "ctp.listSep" + is("TMF", "tmf"))
        && spOf("sinopac") === J([["ctp.cfg4", null]]), spOf("sinopac", "MXF", "TMF")); }
    show("TMF"); find(c.CTP.box, "ctp-done").go();
    ok("6 第 4 步:主鈕能按、沒有環", c.CTP.step === 4 && main.getAttribute("aria-disabled") === null && !main.classList.contains("is-busy"));
    later.push((async () => {
      const handOver = async (last) => { vm.runInContext("press(1)", c); await new Promise((r) => setTimeout(r, 2)); const run = [main.classList.contains("is-busy"), main.title, main.getAttribute("aria-disabled"), main.textContent.trim()]; c.last = last; vm.runInContext("trCtpTick()", c); return run; };
      const run = await handOver({ code: "PRODUCT", prods: ["TMF", "X"] });
      ok("6 交出去途中:主鈕出環、字不變、沒有「先完成前三步」、再按不算", J(run) === J([true, "", "true", "ctp.goBtn"]), run);
      ok("6 CTPro 裡沒有微台的群組:回第 3 步,〔都設好了〕上面紅字講哪個商品、代碼要是什麼;環收掉", c.CTP.step === 3 && !main.classList.contains("is-busy") && main.title === "ctp.goWhy"
        && c.CTP.box.textContent.includes(F("ctp.prodWrong", { prod: "tr.txfProd.tmf", file: "Blave_TMF", code: "TMF" }) + "ctp.cfgDone"), [c.CTP.step, c.CTP.box.textContent]);
      c.last = null; find(c.CTP.box, "ctp-done").go();
      ok("6 改好再按〔都設好了〕:紅字收掉,能再交一次", c.CTP.step === 4 && c.CTP.err === null && main.getAttribute("aria-disabled") === null && !c.CTP.box.textContent.includes("prodWrong"));
      await handOver({ code: "OK" }); ok("6 沒有對不上的商品:到第 5 步、沒有紅字;ctpro_prod_warn 只有擋下那次", c.CTP.step === 5 && !c.CTP.box.textContent.includes("prodWrong") && c.tracked.filter((x) => x === "ctpro_prod_warn").length === 1);
      const at5 = c.CTP.step === 5 && main.textContent === "tr.start" && main.getAttribute("aria-disabled") === null;
      c.now += 300; vm.runInContext("press(1)", c); const early = started.length;
      c.now += 400; vm.runInContext("press(2)", c); const dbl = started.length; vm.runInContext("press(1)", c);
      ok("6 換到第 5 步 0.3 秒內按〔啟動下單〕不算;0.7 秒後雙擊的第二下不算、正常按才開啟動框", at5 && early === 0 && dbl === 0 && started.length === 1, [at5, early, dbl, started.length]);
    })()); }
  ok("6 設定框只在這台電腦、Windows、開關裡(或已經走 CTPro)的券商出", /function trCtpShown\(id\) \{ return TR\.env === "local" && window\.blave\.platform === "win32" && trCtpVisible\(trReport\(\), id\); \}/.test(tradeSrc));
  ok("6 埋點四個送出點:pick 開框、seen〔都設好了〕、start 機器 ack、back 機器 ack",
    /trackFeature\("ctpro_pick"\)/.test(tradeSrc) && /trackFeature\("ctpro_seen"\)/.test(tradeSrc) && /else if \(op === "start"\) \{ trackFeature\("ctpro_start"\);/.test(tradeSrc)
    && /if \(code === "OK"\) \{ trackFeature\("ctpro_back"\);/.test(tradeSrc));
  { // 長步驟幾秒內就跑完、回條直接帶 lib 代碼:照樣等回報裡那一份(對不上的列在那裡)
    const c = mkC(base({ ctpro_local: { route: {}, last: {} } }));
    c.trCtpPaint = () => {}; c.trPollSoon = () => {}; c.Date = Date;
    vm.runInContext(/const TR_CTP_LIB_CODES = [^\n]*/.exec(tradeSrc)[0].replace(/^const /, "var ") + "\n" + cutF("async function trCtpStep(") + cutF("function trCtpTick(") + "\nvar trCtpSend = async () => ({ code: 'MISMATCH' });", c);
    c.CTP = { open: true, step: 2 };
    vm.runInContext("trCtpStep('check')", c).then(() => {
      c.rep.ctpro_local.last = { check: { code: "MISMATCH", rows: [{ root: "TMF", book: 2, held: 3 }], at: Math.floor(Date.now() / 1000) } };
      vm.runInContext("trCtpTick()", c);
      ok("6 回條直接帶 MISMATCH:留著等回報,拿到對不上的列", c.CTP.err === "MISMATCH" && Array.isArray(c.CTP.rows) && c.CTP.rows.length === 1, c.CTP);
    }); }
  ok("6 設定框關掉:共用主鈕的停用與 title 清掉", /function trCtpClose\(\) \{\n\s+CTP\.open = false; CTP\.box = null;\n[^\n]*\n\s+\$\("del-ok"\)\.removeAttribute\("aria-disabled"\); \$\("del-ok"\)\.removeAttribute\("title"\);/.test(tradeSrc));
  ok("6 設定框第 3 步:寫初始檔時移走的檔名講一句(唯一看得到有人寫過這個資料夾的地方)",
    /CTP\.moved = Array\.isArray\(l\.moved\)/.test(tradeSrc) && /const movedP = CTP\.moved && CTP\.moved\.length \? capDo\(t\("ctp\.moved", \{ files: CTP\.moved\.join\(t\("ctp\.listSep"\)\) \}\)\) : null;/.test(tradeSrc)
    && /x3 = capFrag\(smallP, movedP, caplTodo\(/.test(tradeSrc));
  ok("6 事件列:帳戶設定檔讀不到畫紅字標題 ctp.evOwner 加附註 ctp.evOwnerNote,不帶機器原文、不走一般拒單列",
    /if \(e\.kind === "ctpro_owner_unknown"\) \{[^\n]*\n\s+push\(ms, \(body\) => \{ body\.appendChild\(trEl\("span", "err", t\("ctp\.evOwner"\)\)\); body\.append\(" ", trEl\("span", "dim", "— " \+ t\("ctp\.evOwnerNote"\)\)\); \}\);\n\s+return;/.test(tradeSrc)
    && tradeSrc.indexOf('if (e.kind === "ctpro_owner_unknown") {') < tradeSrc.indexOf('const sym = String(e.symbol || "").replace(/@spot$/, ""), raw'));
  ok("6 CTPro 那三型(含帳戶設定檔讀不到)不掛在列下當「上次下單失敗」", tradeSrc.includes('if (e.kind === "ctpro_lag" || e.kind === "ctpro_off" || e.kind === "ctpro_owner_unknown") return;   // CTPro 沒跟上'));
}

// 5. 主行程這一側(shell/ctpro_local.js、daemon.js 的形狀、main.js 的 IPC 只在開關有券商時註冊)
(async () => {
  const CL = require("../shell/ctpro_local.js"), D = require("../shell/daemon.js");
  ok("5 ctpro_local 只准主行程送(MAIN_ONLY,不在 UI_COMMANDS)", D.MAIN_ONLY_COMMANDS.has("ctpro_local") && !D.UI_COMMANDS.has("ctpro_local"));
  ok("5 daemon 形狀:folder 帶券商與路徑;其餘只帶 op;壞路徑、別的券商、多一格一律不收",
    D.argsOk("ctpro_local", { op: "folder", venue: "capital", folder: "C:\\Blave-CTPro" }) && D.argsOk("ctpro_local", { op: "check" })
    && !D.argsOk("ctpro_local", { op: "folder", venue: "okx", folder: "C:\\x" }) && !D.argsOk("ctpro_local", { op: "folder", venue: "capital", folder: "C:\\x\n" })
    && D.argsOk("ctpro_local", { op: "back", ctpro_off: true }) && ![false, 1, "true"].some((x) => D.argsOk("ctpro_local", { op: "back", ctpro_off: x }))
    && !D.argsOk("ctpro_local", { op: "start", ctpro_off: true }) && !D.argsOk("ctpro_local", { op: "back", ctpro_off: true, x: 1 })
    && !D.argsOk("ctpro_local", { op: "folder", venue: "capital" }) && !D.argsOk("ctpro_local", { op: "check", folder: "x" }) && !D.argsOk("ctpro_local", { op: "nope" }));
  const sent = [];
  const mk = (reply, win = true, picked = "D:\\CT") => CL.createCtpro({ host: () => ({ send: async (cmd, args, o) => { sent.push([cmd, args, o]); return reply; } }),
    win: () => win, pickDir: async () => picked, openDir: async () => "" });
  let r = await mk({ ok: true, result: { folder: "C:\\Blave-CTPro" } }).step("folder", { venue: "capital" });
  ok("5 folder 沒選:送預設資料夾、trusted", r.code === "OK" && sent[0][1].folder === CL.DEFAULT_FOLDER && sent[0][2].trusted === true, r);
  r = await mk({ ok: false, error: "FOLDER_SYNC: OneDrive" }).step("folder", { venue: "capital", pick: true });
  ok("5 folder 選了別的:送選的那條;被拒帶原因碼與同步軟體名", r.code === "FOLDER_SYNC" && r.app === "OneDrive" && r.folder === "D:\\CT" && sent[1][1].folder === "D:\\CT", r);
  r = await mk({ ok: true }, true, null).step("folder", { venue: "capital", pick: true });
  ok("5 選擇器取消:不送", r.code === "CANCELED" && sent.length === 2);
  r = await mk({ ok: false, error: "UNKNOWN_RESULT" }).step("check");
  ok("5 長步驟收走了:SENT(結果看回報)", r.code === "SENT" && sent[2][1].op === "check" && Object.keys(sent[2][1]).length === 1, r);
  await mk({ ok: true }).step("back", { ctproOff: true }); await mk({ ok: true }).step("back", { ctproOff: 1 });
  ok("5 back:勾了才帶 ctpro_off:true", J(sent.splice(3).map((x) => x[1])) === J([{ op: "back", ctpro_off: true }, { op: "back" }]));
  ok("5 不是 Windows:NOT_WINDOWS,不送", (await mk({ ok: true }, false).step("check")).code === "NOT_WINDOWS" && sent.length === 3);
  { // main 的 ctp-step 閘門(行為):讀路徑檔、不讀狀態檔快取;op 先正規化(稽核第二輪 R1、S5)
    const fsx = require("fs"), osx = require("os"), base0 = fsx.mkdtempSync(path.join(osx.tmpdir(), "ctpmain-"));
    fsx.mkdirSync(path.join(base0, "credentials"));
    const i = mainSrc.indexOf("const ctproRouteFile = "), j = mainSrc.indexOf("\n", mainSrc.indexOf("const ctproVenue = "));
    const blk = mainSrc.slice(mainSrc.indexOf("  {\n    const ctDenied = { code: \"NOT_ALLOWED\" };"), mainSrc.indexOf("    handle(\"ctp-open\""));
    const H = {}, steps = [];
    const LIB = [true];   // workspace lib 的 B_READY(ctproLibReady 讀檔那一句另在 0b 釘)
    const cm = { fs: fsx, path, BASE: base0, CTPRO_BROKERS: ["capital"], ctproLibReady: () => LIB[0], handle: (n, fn) => { H[n] = fn; },
      ctpro: () => ({ step: async (op, o) => { steps.push(op === "close" ? [op, o.root] : [op, o.venue]); return { code: "OK" }; } }),
      _tradeHost: { status: () => ({ report: { ctpro_local: { route: null } } }) } };   // 狀態檔還沒重建:route 還是 null
    vm.createContext(cm); vm.runInContext(mainSrc.slice(i, j).replace(/^const /gm, "var ") + "\n" + blk + "\n}", cm);
    LIB[0] = false;
    let g0 = await H["ctp-step"]({}, "folder", { venue: "capital" });
    ok("5 lib 的 B_READY 還關著:開新路徑(folder)擋,開關裡的券商也一樣", g0.code === "NOT_ALLOWED" && steps.length === 0, g0);
    LIB[0] = true;
    fsx.writeFileSync(path.join(base0, "credentials", "ctpro_route.json"), JSON.stringify({ venue: "capital", on: false, folder: "C:\\x" }));
    let g = await H["ctp-step"]({}, "check", {});
    ok("5 folder 剛回 OK、狀態檔還沒重建:check 照路徑檔的券商過閘(第一次設定不先失敗一次)", g.code === "OK" && J(steps.pop()) === J(["check", undefined]), g);
    g = await H["ctp-step"]({}, ["folder"], { venue: "okx" });
    ok("5 op 不是字串(陣列 folder):先正規化,不能借路徑檔的券商過閘", g.code === "NOT_ALLOWED" && steps.length === 0, g);
    g = await H["ctp-step"]({}, "folder", { venue: "president" });
    ok("5 folder 只收開關裡的券商", g.code === "NOT_ALLOWED");
    cm.CTPRO_BROKERS = [];
    g = await H["ctp-step"]({}, "start", {});
    ok("5 開關清空:start 擋", g.code === "NOT_ALLOWED");
    g = await H["ctp-step"]({}, "back", {});
    ok("5 開關清空:back 照給(已走 CTPro 的人改得回來)", g.code === "OK" && J(steps.pop()) === J(["back", undefined]));
    g = await H["ctp-step"]({}, "close", { root: "TMF", venue: "okx" });
    ok("5 close(暫停中〔關閉部位〕)開關清空也給,只帶商品", g.code === "OK" && J(steps.pop()) === J(["close", "TMF"]));
    g = await H["ctp-step"]({}, "close", { root: ["TMF"] });
    ok("5 close 的商品不是字串:交空字串(主行程那一側再擋)", J(steps.pop()) === J(["close", ""]));
    ok("5 打開資料夾只開路徑檔那一個", /handle\("ctp-open", \(\) => ctpro\(\)\.open\(ctproFolder\(\)\), false\);/.test(mainSrc)); }
  { // 主行程那一側的 ctpro_local.js:close 只收三個商品,只帶 root 給 daemon
    const { createCtpro } = require(path.join(SHELL, "ctpro_local.js")), sent = [];
    const ct = createCtpro({ host: () => ({ send: async (cmd, args) => { sent.push([cmd, args]); return { ok: true, result: {} }; } }), win: () => true });
    const a = await ct.step("close", { root: "BTC" }), b = await ct.step("close", { root: "TMF", venue: "x" });
    ok("5 ctpro_local.js:close 商品不對 BAD_ARGS、不送;對的只送 { op, root }", a.code === "BAD_ARGS" && b.code === "OK" && J(sent) === J([["ctpro_local", { op: "close", root: "TMF" }]]), sent); }
  await Promise.all(later);
  console.log(red ? `\n${red} FAILED` : "\nall passed");
  process.exit(red ? 1 : 0);
})();
