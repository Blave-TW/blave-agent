// 只接富邦的人看到的字不提別家期貨商(永豐、群益、統一)。整份 renderer 照 index.html 的順序真的載入(DOM 是空殼),
//   t() 每吐一句就記下來:自動下單各頁與各狀態、每一種事件與下單失敗列、等回報、解除連接框、設定 › 一般的防睡句,Mac／Windows × 中英。
//   不在內:選交易所那個框(本來就在列有哪幾家)、方案頁、交給主行程的整包字(tradeLabels;主行程照交易所挑,見 check_shell_p1_notify.js)。
// 跑法:node tests/check_shell_fubon_only.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer"), rd = (f) => fs.readFileSync(path.join(R, f), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "\n      " + JSON.stringify(d).slice(0, 1500))); if (!c) red++; };
const OTHERS = /永豐|群益|統一(?!帳戶|回測)|SinoPac|Capital(?: Futures|’s|'s| app| login| connection| positions)|\bPresident\b/;

const shell = () => new Proxy(function () {}, { get(o, k) { if (k === Symbol.toPrimitive) return () => ""; if (k === Symbol.iterator) return function* () {}; if (k === "length") return 0; if (k === "then") return undefined;
  if (k in o && k !== "name") return o[k]; return (o[k] = shell()); }, set(o, k, v) { o[k] = v; return true; }, apply: () => shell(), construct: () => shell() });
function page(platform) {
  const c = { console, Date, Math, JSON, Intl, URL, Promise, performance: { now: () => 0 }, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame: () => 0, cancelAnimationFrame() {}, queueMicrotask() {} };
  ["document", "navigator", "localStorage", "sessionStorage", "location", "matchMedia", "ResizeObserver", "MutationObserver", "IntersectionObserver", "CSS", "Node", "HTMLElement", "Element", "getComputedStyle", "addEventListener", "removeEventListener", "Image", "Audio",
    "Event", "CustomEvent", "KeyboardEvent", "history", "screen", "fetch", "Notification", "FileReader", "Blob", "dispatchEvent"].forEach((k) => { c[k] = shell(); });
  c.blave = new Proxy({ platform }, { get: (o, k) => (k in o ? o[k] : () => new Promise(() => {})) });   // 主行程從不回話
  const nodes = {}; c.document.fonts = undefined;
  c.document.getElementById = (id) => { if (!nodes[id]) { nodes[id] = shell(); nodes[id].hidden = false; } return nodes[id]; };
  c.window = c.self = c.globalThis = c;
  vm.createContext(c);
  // 載入時就去問主行程的那幾行在空殼上會丟,函式都已經宣告好了;真的少了哪一支,下面叫它的時候會丟
  for (const m of rd("index.html").matchAll(/<script[^>]*src="([^":]*)"/g)) if (!m[1].startsWith("..")) try { vm.runInContext(rd(m[1]), c, { filename: m[1] }); } catch (e) { if (!/is not (a function|defined)|reading|before init/i.test(String(e))) throw e; }
  vm.runInContext("var SAID = [], _t = t; t = (k, v) => { const s = _t(k, v); SAID.push([k, String(s)]); return s; };", c);
  return { c, run: (src) => vm.runInContext(src, c) };
}
const trade = rd("trade.js"), body = (n) => { const i = trade.indexOf("function " + n + "("), j = trade.indexOf("\nfunction ", i + 1); return trade.slice(i, j); };
const lits = (src, re) => [...new Set([...src.matchAll(re)].map((m) => m[1]))];
const TYPES = lits(body("trEventText"), /type === "([a-z_]+)"/g), KINDS = [...new Set([...lits(trade, /kind === "([a-z_]+)"/g), ...lits(trade, /\b([a-z]+(?:_[a-z]+)+): "tr\./g)])];
const REASONS = [undefined, "snapshot_lag", "queued", "no_fill", "no_fill_open", "ended", "queued_open", "no_record", "wait_open", "no_report", "identity", ...lits(rd("trade.js").slice(trade.indexOf("const TR_FB_REASON")).slice(0, 400), /\b([A-Z_]{4,}):/g)];

const PAINT = ["trPaintHead()", "trPaintOver()", "trPaintPos()", "trPaintAssets()", "trPaintHist()", "trPaintSet()", "trPaint()", "poPaint()", "TR.view = 'po'; poPaintCfg()", "poSigTable(REP, { tmf: 1 }, REP.states, 'trade')", "trOvEvents(REP)",
  "awakePaint()", "trAskStart(null)", "trUnbind(null, 'fubon')", "CXF.venue = 'fubon'; fbPaint()", "trPosWaitSay('fubon')"];
const NOW = new Date().toISOString(), S = Date.now() / 1000;
const rep = (o) => Object.assign({ venues: { fubon: { credentials: true, pair: true, order: true, account: true } }, self_ledger: true, reconciler: { running: true, alive: true }, halt: { halted: false }, states: { tmf: { symbol: "TMF", position: 1, ts: NOW, market: "twfutures" } },
  config: { amounts: { tmf: 1 }, exchanges: { tmf: "fubon" }, self_ledger: true }, strategies: ["tmf"], order_errors: [], events: [], account: { read_at: NOW, venues: { fubon: { ok: true, equity: 50000, currency: "TWD", positions: { TMF: { side: "long", size: 1 } } } } },
  last_reconcile: { ts: NOW, target: { TMF: 1 }, actual: { TMF: 1 }, orders: [], gates: {}, ledger: { TMF: { qty: 1, side: "long" } } }, fubon_connect: { v: 1, updated_at: S, busy: null, setup: { status: "ok", at: S }, cert: { status: "ok", at: S }, probe: { status: "ok", at: S }, worker: { status: "ok", at: S } } }, o || {});
const acct = (e) => rep({ account: { read_at: NOW, venues: { fubon: e } } });
const lag = { ok: false, equity: 50000, currency: "TWD", positions: null, error: { type: "SnapshotLag", stage: "get_positions", msg: "x" } };
const STATES = { "照常": rep(), "送單後等回報": acct(lag), "重試登入": acct({ ok: false, waiting: "login", error: { type: "RuntimeError", stage: "get_positions", msg: "x" }, positions: null }), "等開盤": acct({ ok: false, waiting: "wait", positions: null }),
  "讀帳失敗": Object.assign(acct({ ok: false, positions: null, error: { type: "RuntimeError", stage: "get_equity", msg: "x" } }), { reconciler: { running: true, alive: true, outage: { long: true, venue: "fubon", since: S - 4000 } } }),
  "暫停": rep({ halt: { halted: true, source: "web", reason: "x", at: NOW } }), "自動暫停": rep({ halt: { halted: true, source: "reconciler", reason: "positions read back empty", kind: "read", venue: "fubon", at: NOW } }),
  "登入停了": Object.assign(acct({ ok: false, positions: null, error: { type: "RuntimeError", stage: "get_equity", msg: "login stopped" } }), { fubon_connect: { v: 1, updated_at: S, stop: { reason: "UNKNOWN", at: S }, probe: { status: "failed", state: "KEY_REVOKED", at: S }, worker: { status: "stopped" } } }) };
const row = (kind, reason, o) => Object.assign({ ts: NOW, symbol: "TMF", exchange: "fubon", venue: "fubon", kind, reason, symbols: "TMF", error: "x", strategies: ["tmf"] }, o || {});

for (const platform of ["darwin", "win32"]) for (const lang of ["zh", "en"]) {
  const p = page(platform), bad = {}, where = `${platform} ${lang}`;
  p.run(`LANG = "${lang}"; AWAKE = false;`);
  const see = (what, src, arg) => { p.c.ARG = arg; p.run("SAID.length = 0"); let out, err = null; try { out = p.run(src); } catch (e) { err = String(e.stack).split("\n").slice(0, 2).join(" "); }
    for (const [k, s] of p.run("SAID")) if (OTHERS.test(s)) (bad[k] = bad[k] || [s, what]); return { out, err, n: p.run("SAID.length") }; };
  const thrown = [], count = {};
  for (const [name, r] of Object.entries(STATES)) {
    p.run("ENV.sig = {}; TR.env = 'local'"); p.c.REP = r; p.run("TR.st = { alive: true, report: REP }; TR.list = [];");
    for (const f of PAINT) {
      const o = see(name + " " + f, f); count[f] = (count[f] || 0) + o.n; if (o.err) thrown.push(name + " " + f + ": " + o.err); }
  }
  p.c.REP = STATES["照常"]; p.run("TR.st = { alive: true, report: REP }");
  let lines = 0;
  for (const type of TYPES) for (const reason of REASONS) for (const more of [{}, { minutes: 25 }, { minutes: 200, gated: true }]) {
    const o = see(`事件 ${type} ${reason}`, "trEventText(ARG[0], ARG[1], null, null)", [type, row(undefined, reason, more)]); lines += o.n; if (o.err) thrown.push(type + ": " + o.err); }
  for (const kind of [undefined, ...KINDS]) for (const reason of REASONS) {
    const o = see(`下單失敗列 ${kind} ${reason}`, "REP.order_errors = [ARG]; trOrderErrText('TMF', ARG.error, ARG, false); trCloseFactSay(ARG.kind, ARG);", row(kind, reason)); lines += o.n; if (o.err) thrown.push(kind + ": " + o.err); }
  ok(`${where}:每一面都真的畫了字、沒有一面中途丟錯`, thrown.length === 0 && PAINT.every((f) => count[f] > 0) && TYPES.length > 25 && KINDS.length > 15 && lines > 1000, { thrown: [...new Set(thrown)].slice(0, 8), count, types: TYPES.length, kinds: KINDS.length, lines });
  // 商品名(designer fubon-market-open copy-lots §1):事件列、重新連接後的啟動框寫大台／小台／微台;別家照舊寫代號
  const PR = lang === "zh" ? { TXF: "大台", MXF: "小台", TMF: "微台" } : { TXF: "Full-size TAIEX", MXF: "Mini TAIEX", TMF: "Micro TAIEX" };
  const list = lang === "zh" ? "大台、微台" : "Full-size TAIEX, Micro TAIEX";
  ok(`${where}:代號換商品名,加開的帳戶、月份碼、逗號串起的都換;策略名、別的標的、別家不動`, Object.entries(PR).every(([k, v]) => p.run(`trFbSyms({ exchange: "fubon" }, "${k}")`) === v && p.run(`trFbSyms({ account: "fubon__a2" }, "${k}A7")`) === v && p.run(`trFbSyms({ exchange: "sinopac" }, "${k}")`) === k)
    && p.run(`trFbSyms({ venue: "fubon" }, "TXF,TMF")`) === list && p.run(`trFbSyms({ venue: "fubon" }, "TMF_trend")`) === "TMF_trend" && p.run(`trFbSyms({ park_id: "fubon:TMFA7@1" }, "TMFA7")`) === PR.TMF);
  { const text = (o, r) => { p.c.ROW = o; p.c.REP = rep(r || (o.type ? { events: [o] } : {})); return p.run(`(() => { const out = []; const mk = (tag, cls, s) => { const n = { append: (...a) => a.forEach((x) => n.appendChild(x)), appendChild: (x) => { if (typeof x === "string") out.push(x); return x; }, setAttribute() {}, addEventListener() {}, classList: { add() {}, remove() {}, toggle() {} }, dataset: {}, style: {} }; if (s != null) out.push(String(s)); return n; };
        const was = trEl; trEl = mk; try { REP.order_errors = ROW.symbol && !ROW.type ? [ROW] : []; TR.st = { alive: true, report: REP }; TR.env = "local"; trOvEvents(REP); } finally { trEl = was; } return out.join(" "); })()`); };
    const miss = [], rows = [[{ error: "[order_reject:reduce_only_rejected] x" }, "平倉被拒"], [{ error: "[order_reject:insufficient_margin] x" }, "保證金不足"], [{ error: "boom" }, "一般拒單"], [{ kind: "order_unconfirmed", close_waits: true }, "還沒回報"], [{ kind: "manual_close_required", reason: "no_fill", symbols: "TMF", error: "close-all: x" }, "平倉沒做成"]];
    for (const [o, what] of rows) for (const ex of ["fubon", "fubon__a2", "sinopac"]) { const s = text({ ts: NOW, symbol: "TMF", exchange: ex, strategies: ["tmf"], ...o }), want = ex !== "sinopac"; if (s.includes(PR.TMF) !== want || /\bTMF\b/.test(s) === want || /微台 [\u3400-\u9fff]/.test(s.split("— ").pop())) miss.push([what, ex, s]); }
    for (const ex of ["fubon", "sinopac"]) { const s = text({ type: "manual_close_required", ts: S, payload: { exchange: ex, venue: ex, symbols: "TMF", reason: "no_fill" }, exchange: ex, symbols: "TMF", reason: "no_fill" }); if (s.includes(PR.TMF) !== (ex === "fubon") || /\bTMF\b/.test(s) === (ex === "fubon")) miss.push(["機器事件", ex, s]); }
    for (const v of ["fubon", "sinopac"]) { const s = text({}, { halt: { halted: true, source: "web", reason: "x", at: NOW, unexplained: [{ park_id: v + ":TMFA7@1", venue: v, at: NOW, reason: "x" }] } }); if (s.includes(PR.TMF) !== (v === "fubon") || s.includes("TMFA7") === (v === "fubon")) miss.push(["部位對不上", v, s]); }
    ok(`${where}:下單失敗、平倉被拒、還沒回報、平倉沒做成的事件列寫商品名`, miss.length === 0, miss); }
  // 帳戶列與頁首的暫停原因;機器自己掛的那筆沒寫是哪一家(lib/portfolio trip_halt),看這台接了哪些期貨商
  { const TAG = "[order_unconfirmed_unparked] TMF: x", H = (o) => Object.assign({ halted: true, source: "reconciler", reason: TAG, at: NOW }, o), only = (id) => ({ [id]: { credentials: true, pair: true, order: true, account: true } }), miss = [];
    const has = (what, v, s) => { if (typeof s !== "string" || s.includes(PR.TMF) !== v || /\bTMF\b/.test(s) === v || (v && /[\u3400-\u9fff] 微台|微台 [\u3400-\u9fff]/.test(s))) miss.push([what, s]); };
    for (const id of ["fubon", "sinopac"]) { p.c.REP = rep({ halt: H(), venues: only(id) }); p.run("TR.st = { alive: true, report: REP }; TR.env = 'local'"); has(id + " 頁首", id === "fubon", p.run("trHaltReasonText(REP, null, () => 'start')")); has(id + " 事件列", id === "fubon", p.run("trHaltUnconfirmedNote(REP.halt, null, REP)"));
      p.c.REP = rep({ halt: H({ source: "web", reason: "x", unexplained: [{ park_id: id + ":TMFA7@1", venue: id, at: NOW, reason: "x", symbol: "TMF" }] }), venues: only(id) }); has(id + " 對不上", id === "fubon", p.run("trHaltReasonText(REP, null, () => 'start')")); }
    for (const id of ["fubon__a2", "sinopac__a2"]) { p.c.ARG = { id, venue: id.split("__")[0], bound: true, halt: H() }; has(id + " 帳戶列", id === "fubon__a2", p.run("trHaltWhyShort(ARG.halt, ARG)")); }
    p.c.REP = rep({ halt: H(), venues: { ...only("fubon"), ...only("sinopac") } }); has("兩家期貨商都接了、沒寫是哪一家", false, p.run("trHaltUnconfirmedNote(REP.halt, null, REP)"));
    ok(`${where}:暫停的原因寫商品名,帳戶列、頁首、事件列都是;別家、分不出是哪一家的照舊`, miss.length === 0, miss); }
  // 富邦的兩種下單失敗:字同富邦下單程式自己擋的那句、同頁首問帳戶的那句;別家照舊
  { const HELD = /f"\{venue\}: (the bound key's exchange account is not confirmed as the one )"/.exec(fs.readFileSync(path.join(__dirname, "..", "lib", "guard.py"), "utf8"))[1], say = (e, o) => { p.c.ARG = [e, Object.assign({ ts: NOW, symbol: "TMF", exchange: "fubon", error: e }, o)]; return p.run("trOrderErrText('TMF', ARG[0], ARG[1], false)"); };
    const no = "[order_reject:reduce_only_rejected] x", want = p.run(`_t("fb.err.notClosable", { sym: "${PR.TMF}" })`), ask = p.run('trAcctAskSay("fubon")');
    ok(`${where}:可平的量不夠 → 商品名與去富邦 app 撤單;還認不出帳戶 → 問帳戶那句;別家照舊`, say(no) === want && say("close-all: " + no) === want && say(no, { exchange: "fubon__a2" }) === want && say(no, { exchange: "sinopac" }) !== want
      && ["", "close-all: "].every((x) => say(x + "fubon: " + HELD + "Blave's positions are on", {}) === ask) && say("okx: " + HELD, { exchange: "okx" }) !== ask, [say(no), want, say("fubon: " + HELD), ask]); }
  // 還沒開通過、登入沒過:頁首寫哪一種;測試過了、在跑、還沒登入過照舊開通中
  { const at = (probe, o) => { p.c.REP = rep(Object.assign({ account: { read_at: NOW, venues: { fubon: { ok: false, error: { msg: "x" } } } }, reconciler: { alive: false }, fubon_connect: { v: 1, updated_at: S, busy: null, setup: { status: "ok", at: S - 9 }, cert: { status: "ok", at: S - 9 }, probe, worker: { status: "idle" } } }, o)); return p.run("TR.st = { alive: true, report: REP }; TR.env = 'local'; fbSetupWhy(REP, Date.now())"); };
    const f = (state) => at({ status: "failed", state, at: S - 5 }), T = (k) => p.run(`_t("${k}")`);
    ok(`${where}:頁首的登入原因`, f("no_key") === T("fb.err.noKey") && f("not_signed") === T("fb.err.notSigned") && f("version") === T("fb.err.version") && [f("tested"), f("no_credentials"), at({ status: "running", at: S }), at({ status: "idle", at: null })].every((x) => x === null), ["no_key", "not_signed", "version", "tested", "no_credentials"].map(f));
    f("no_key"); const head = p.run("JSON.stringify(trStateParts('setup'))"); f("tested"); const calm = p.run("JSON.stringify(trStateParts('setup'))");
    ok(`${where}:頁首那一行:短詞照舊開通中,後面接原因`, head.includes(T("fb.err.noKey")) && head.includes(T("cap.pending")) && !calm.includes(T("fb.err.tested")) && calm.includes(T("cap.pending")), [head, calm]); }
  { const live = (state) => { p.c.REP = rep({ account: { read_at: NOW, venues: { fubon: { ok: false, error: { msg: "x" } } } }, fubon_connect: { v: 1, updated_at: S, busy: null, setup: { status: "ok", at: S - 9 }, cert: { status: "ok", at: S - 9 }, probe: { status: "failed", state, at: S - 5 }, worker: { status: "idle" } } }); return p.run("TR.st = { alive: true, report: REP }; TR.env = 'local'; [trTwIdle('running', REP), trStateParts('running').lead]"); };
    const a = live("no_key"), b = live("tested"); ok(`${where}:對帳器在跑、重新開通到一半:頁首同樣寫原因`, a[0] === "setup" && a[1] === p.run('_t("fb.err.noKey")') && b[1] === p.run('_t("cap.pending")'), [a, b]); }
  ok(`${where}:登入停了的通知:測試過了那句兩個半句都在,其他只取第一句`, p.run('trFbStopNote("TESTED")').includes(lang === "zh" ? "測試過了，富邦隔天開通" : "Test passed. Fubon opens access the next day") && !/\.\./.test(p.run('trFbStopNote("TESTED")')) && p.run('trFbStopNote("NO_KEY")').includes(lang === "zh" ? "富邦查不到這把金鑰" : "Fubon can’t find this key"));
  { p.c.REP = rep({ halt: { halted: true, source: "web", reason: "exchange unbound (fubon)", at: NOW }, unbind_clears_book: true, config: { amounts: { tmf: 1 }, exchanges: {}, self_ledger: true } }); p.run(`TR.st = { alive: true, report: REP }; TR.env = "local"; TR.list = [{ name: "tmf", symbol: "TMF", display: "tmf" }]; SAID.length = 0; BOX = []; WAS = trEl; trEl = (g, c, s) => { if (s != null) BOX.push([c, String(s)]); return WAS(g, c, s); }; try { trAskSaveStart(null, {}); } finally { trEl = WAS; TR.list = []; }`);
    const row = p.run("BOX").filter((x) => x[0] === "cf-reuse-l").map((x) => x[1]).join(), keys = p.run("SAID").map((x) => x[0]);
    ok(`${where}:重新連接後的啟動框:口數前面有商品名,細節沒有雲端出口`, new RegExp("^\\S+ " + PR.TMF + " 1 ").test(row) && keys.includes("tr.means.3") && !keys.includes("tr.means.cloud"), [row, keys.filter((k) => /means/.test(k))]); }
  { const said = (fix) => { p.run(`SAID.length = 0; Object.assign(FB, fbBlank(), { fix: ${JSON.stringify(fix)} }); fbFormBody();`); return p.run("SAID").filter((x) => x[0] === "fb.stops").length; };
    ok(`${where}:第一次連接的表單講停損不掛在富邦,換金鑰、換憑證不重講`, said(null) === 1 && said("key") === 0 && said("cert") === 0);
    said(null); const at = (k) => p.run("SAID").findIndex((x) => x[0] === k); ok(`${where}:那句緊接在「換一家」下面、第 1 步前面`, at("cx.change") >= 0 && at("cx.change") < at("fb.stops") && at("fb.stops") < at("fb.sign")); }
  ok(`${where}:沒有一句提到別家期貨商`, Object.keys(bad).length === 0, bad);
}
console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
