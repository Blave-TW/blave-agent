/* 交易所設定壞了或還指到換掉的那家,Blave 自己先不送單(order_errors[] 帶 route_held):畫面與系統通知照 designer exec-failed-and-app-stop-copy §4 的對照表選句。
 * 一、每種欄位組合選到哪句:跟照那張表另外寫的一份(want)逐格比;畫面與主行程逐格比(繁中、英文);抽樣跟 api notify._route_copy、agent_overview.repaired 比(BLAVE_API_DIR;那份 api 還不認得 route_held 就 SKIP)。
 * 二、代進去的名字、壞掉的欄位、修好了沒、部位表掛在哪一列、每個帳戶都看得到。三、系統通知跑真的 p1Sync。
 * 事件列、部位表那一行怎麼畫在 check_shell_trade.js、check_shell_own_positions.js。跑法:node tests/check_shell_route_held.js */
const fs = require("fs"), path = require("path"), { spawnSync } = require("child_process"), read = (...p) => fs.readFileSync(path.join(__dirname, "..", ...p), "utf8");
const main = read("shell", "main.js"), src = read("shell", "renderer", "trade.js"), TT = require("../shell/traytext.js"), J = JSON.stringify;
const STR = new Function(read("shell", "renderer", "strings.js") + "; return STRINGS;")(), API = process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api");
let red = 0; const ok = (m, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + m); if (!c) { red++; if (got !== undefined) console.log("      " + J(got)); } };
const cut = (s, a, b) => { const i = s.indexOf(a), j = s.indexOf(b, i + a.length); if (i < 0 || j < 0) throw new Error("找不到 " + a); return s.slice(i, j); };
const fnOf = (n) => { const i = src.indexOf("\nfunction " + n + "(") + 1; if (!i) throw new Error("找不到 " + n); const line = src.slice(i, src.indexOf("\n", i)); return /\}\s*(\/\/.*)?$/.test(line) ? line : src.slice(i, src.indexOf("\n}\n", i) + 2); };
const vars = (s) => s.replace(/^(const|let) /gm, "var ");
const NAMES = { s1: "趨勢", s2: "動能", s3: "均值" };
var LANG = "zh", TR = { st: { alive: true, report: null }, list: [], env: "local" }, PAPER = "paper", CAPITAL = "capital", CX_VENUES = { okx: { label: "OKX" }, binance: { label: "Binance" }, gateio: { label: "Gate.io" } };
var t = (k, v) => { let s = STR[LANG][k]; if (s === undefined) throw new Error("沒有這個字 " + k); for (const x of Object.keys(v || {})) s = s.split("{" + x + "}").join(String(v[x])); return s; };
eval(vars(cut(src, "/* ── 純邏輯(", "/* ── 純邏輯到此")) + "\n" + vars(cut(src, "/* ── 視角純邏輯(", "/* ── 視角純邏輯到此")) + "\n" + vars(cut(src, "const TR_EV_P1 = [", "\nfunction trOvEvents(")) + "\n"
  + ["trVenueLabel", "trVenueKind", "trTwBroker", "trWholeReport", "trHaltedNow"].map(fnOf).join("\n"));
var trEvStrat = (c) => ({ text: NAMES[c] || c }), trWholeSt = (S) => S.st;
const P1 = (lang, names) => new Function("tmLabels", "uiLang", "TT", "p1StratLabel", `const p1Str = (v) => (v == null ? "" : String(v)), remVenue = (id) => tmLabels["b_" + id];
  ${cut(main, "const P1_CLOSE_STAR_RE = ", "\n")}\n${cut(main, "function p1RouteHeld(", "\n// 帶帳戶的列,標題前面")}\nreturn { held: p1RouteHeld, say: (e) => { const h = p1RouteHeld(e); return h && p1RouteSay(h); }, sayOff: (e) => p1RouteSay(p1RouteHeld(e), true) };`)(
  Object.fromEntries(Object.keys(STR[lang]).filter((k) => k.startsWith("rh.")).map((k) => [k.replace(".", "_"), STR[lang][k]]).concat(["TXF", "MXF", "TMF"].map((k) => ["fb_" + k, STR[lang]["fb.prod." + k.toLowerCase()]])).concat([["capital", "Capital"], ["president", "President"], ["sinopac", "Sinopac"], ["fubon", "Fubon"]].map(([v, k]) => ["b_" + v, STR[lang]["tr.ov.broker" + k]]))), lang, TT, (c) => (names || NAMES)[c] || c);
const ZP = P1("zh"), EP = P1("en"), say = (e, lang) => { LANG = lang || "zh"; const w = trRouteSay(e), r = w && [w.head, trWordJoin(w.why, w.rest)]; LANG = "zh"; return r; }, note = (P, e) => { const w = P.say(e); return w && [w.head, w.note]; };

// 一、選句。want 照對照表的列序寫,跟程式那兩份分開
const NAME = { okx: "OKX", binance: "Binance", capital: "群益", paper: "模擬帳戶" };
const pad = (s) => s.replace(/ ?(群益|模擬帳戶|另一家交易所) ?(?=[\u4e00-\u9fff，。])/g, "$1").replace(/ (群益|模擬帳戶|另一家交易所)/g, "$1");
const list = (a) => { const u = [...new Set(a.map((s) => s.replace("@spot", "")))]; return u.length > 3 ? u.slice(0, 3).join("、") + " 等 " + u.length + " 個標的" : u.join("、"); };
function want(d) {
  const how = d.route_held, why = d.route_held_why, has = d.route_old !== undefined, left = d.route_old_held, some = left !== undefined && left.length > 0, link = d.route_old_linked;
  const nowId = d.route_now || d.exchange, old = NAME[d.route_old] || "另一家交易所", now = NAME[nowId];
  if (how === "entry" && why === "split_layout") return ["新倉先不送，平倉照常", "CoinW 帳戶是分倉模式，Blave 不支援。到 CoinW 把倉位模式改成合倉，改好會自動恢復。", (d.route_now || d.exchange) === "paper" && (!has || d.route_old === "paper" || (left !== undefined && !left.length))];
  const T = how === "all" ? 1 : how !== "entry" ? 2 : why === undefined && (!has || (left !== undefined && !left.length)) ? 3 : why === undefined && some ? 4 : 5;
  const head = [, "什麼單都先不送，平倉與停損也不送", "有策略的單先不送，平倉與停損也不送", "新倉先不送，平倉與停損照常", "新倉先不送，Blave 也不會平 " + old + " 的部位", "新倉先不送"][T];
  const syms = list(d.route_symbols && d.route_symbols.length ? d.route_symbols : d.symbol === "*" || d.symbol.includes(",") ? [] : [d.symbol]);
  const whose = !syms ? "" : /個標的$/.test(syms) ? syms + "，" : syms + " 的", n = (d.route_strategies || []).map((c) => "「" + NAMES[c] + "」");
  let W, w = "";
  if (why === "book_unreadable") { W = 1; w = "連著不只一家交易所，Blave 讀不到帳本，分不出部位在哪一家。"; } else if (why !== undefined) W = 0;
  else if (how === "all" || how === "part") { W = 2; w = (n.length ? n.slice(0, 2).join("、") + (n.length > 2 ? "等 " + n.length + " 支" : "") + "的" : "") + "交易所設定壞了，分不出要送去哪一家。" + (how === "part" && n.length ? "同標的的其他策略也一樣。" : ""); }
  else if (!has) { W = 3; w = whose + "交易所設定壞了。"; }
  else { W = link === false ? 4 : 5; w = whose + "下單設定還指到 " + old + "，" + (!now ? "不是現在用的那一家" + (link === true ? "，兩家都連著" : "") : W === 4 ? "現在連接的是 " + now : "現在用的是 " + now + (link === true ? "，兩家都連著" : "")) + "。"; }
  const SAVE = "到「策略組合」確認金額，存一次就恢復。";
  const h = W === 1 ? "讀到就自動恢復，一直沒好就請 agent 帶你處理。" : W === 5 ? "先別解除連接，請 agent 帶你處理。" : W !== 4 ? "請 agent 處理。" : T === 4 ? "Blave 在 " + old + " 開的 " + list(left) + " 如果還在，先到 " + old + " app 只平掉 Blave 那一份。再" + SAVE : SAVE;
  const spot = d.route_symbols ? d.route_symbols.length > 0 && d.route_symbols.every((s) => s.endsWith("@spot")) : d.symbol === "*" || (d.symbol.includes(",") ? d.symbol.split(",").slice(0, -1) : [d.symbol]).every((s) => s.endsWith("@spot"));
  const calm = nowId === "paper" && (!has || d.route_old === "paper" || (left !== undefined && !left.length));
  let x = "";
  if (how === "entry") { if (T === 4 && W === 5) x = link === true && d.own_only === true && !d.account ? "急著平倉，就按「暫停並關閉部位」，Blave 在兩家開的都會平。" : "急著平倉，到 " + old + " app 看過委託再平。"; }
  else if (calm) x = "";
  else if (spot) x = "先別自己賣，恢復後 Blave 可能會再賣一次。";
  else if (how === "elsewhere" && why === undefined && nowId === "paper") x = "要平倉，到 " + old + " app 看過委託再平。";
  else if (how === "elsewhere" && why === undefined && now) x = "要平倉，到 " + now + (some && has ? " 和 " + old : "") + " app 看過委託再平。";
  else x = "要平倉，到開倉的交易所或券商 app 看過委託，只平掉 Blave 那一份。";
  return [pad(head), pad(w + h + x).replace(/標的 如果/, "標的如果"), calm];
}
const grid = [], opt = (o, k, vals) => vals.map((v) => (v === undefined ? o : { ...o, [k]: v }));
let g = [{ exchange: "binance", error: "x" }];
for (const [k, v] of [["route_held", ["all", "part", "entry", "elsewhere"]], ["route_held_why", [undefined, "book_unreadable", "split_layout", "new_kind"]], ["route_old", [undefined, "okx", "capital", "paper", "mycex"]], ["route_now", [undefined, "okx", "paper", "mycex2"]], ["route_old_linked", [undefined, true, false]],
  ["route_old_held", [undefined, [], ["BTCUSDT"], ["AUSDT", "BUSDT", "CUSDT", "DUSDT@spot"]]], ["own_only", [undefined, true]], ["account", [undefined, "binance__a2"]]]) g = g.flatMap((o) => opt(o, k, v));
const SYM = [{ symbol: "BTCUSDT" }, { symbol: "ETHUSDT@spot" }, { symbol: "*" }, { symbol: "BTCUSDT@spot,ETHUSDT@spot,SOLUS" }, { symbol: "BTCUSDT,ETHUSDT" }, { symbol: "*", route_symbols: [] }, { symbol: "x", route_symbols: ["BTCUSDT@spot", "BTCUSDT"] }, { symbol: "x", route_symbols: ["BTCUSDT@spot", "ETHUSDT@spot"] }, { symbol: "x", route_symbols: ["AUSDT", "BUSDT", "CUSDT", "DUSDT", "EUSDT"] }];
const STR5 = [{}, { route_strategies: [] }, { route_strategies: ["s1"] }, { route_strategies: ["s1", "s2"] }, { route_strategies: ["s1", "s2", "s3"] }];
g.forEach((o, i) => SYM.forEach((s, j) => grid.push({ ...o, ...s, ...STR5[(i + j) % 5] })));
{ const bad = grid.filter((d) => J([...say(d), trRouteHeld(d).paper]) !== J(want(d)));
  ok("每種欄位組合都選到對照表那句(" + grid.length + " 格)", !bad.length, bad.slice(0, 3).map((d) => [d, want(d), say(d)]));
  const seen = new Set(grid.map((d) => say(d).join("|"))); ok("…真的走到很多種(" + seen.size + " 種)", seen.size > 300);
  const off = grid.filter((d) => J([say(d), say(d, "en"), trRouteHeld(d).paper]) !== J([note(ZP, d), note(EP, d), ZP.held(d).paper]));
  ok("系統通知跟畫面同一段,繁中與英文", !off.length, off.slice(0, 2).map((d) => [d, say(d), note(ZP, d), say(d, "en"), note(EP, d)]));
  const holes = grid.map((d) => say(d, "en").join("|")).filter((x) => /[{}]|undefined|null|rh\.|  |\.\.| [,.]/.test(x)); ok("英文接起來沒有漏字、多空格", !holes.length, holes.slice(0, 3)); }
// 富邦的標的寫商品名(designer fubon-market-open copy-lots §1),畫面與通知同一段;別家照舊寫代號
{ const d = { symbol: "TMF", exchange: "fubon", error: "x", route_held: "entry", route_old: "okx", route_old_linked: false, route_old_held: ["BTCUSDT"], route_symbols: ["TMF", "TXF", "BTCUSDT"] }, z = say(d), e = say(d, "en");
  ok("富邦的標的寫商品名,畫面與通知一樣;別家寫代號", /微台、大台/.test(z[1]) && /Micro TAIEX/.test(e[1]) && !/T[XM]F/.test(z[1] + e[1]) && J(z) === J(note(ZP, d)) && J(e) === J(note(EP, d)) && /TMF/.test(say({ ...d, exchange: "sinopac" })[1]), [z, note(ZP, d), e, note(EP, d)]); }
// CoinW 分倉(lib/account_coinw.require_mode):只有新倉不送的那種才是;部位表那一行連怎麼改一起寫;下單停著就不寫會自動恢復
{ const d = { symbol: "BTCUSDT", exchange: "coinw", error: "x", route_held: "entry", route_held_why: "split_layout", route_symbols: ["BTCUSDT"] }, both = (lang, off) => { LANG = lang; const w = trRouteSay(d, off), r = [w.head, trWordJoin(w.why, w.rest), trRouteLine(w)]; LANG = "zh"; return r; };
  const off = (P) => { const w = P.sayOff(d); return [w.head, w.note]; };
  ok("分倉:部位表那一行、下單停著時,繁中與英文", J(both("zh")[2]) === J("新倉先不送，平倉照常：CoinW 帳戶是分倉模式，Blave 不支援。到 CoinW 把倉位模式改成合倉，改好會自動恢復。")
    && J(both("zh", true).slice(0, 2)) === J(["新倉沒有送出", "CoinW 帳戶是分倉模式，Blave 不支援。到 CoinW 把倉位模式改成合倉。"])
    && J(both("en", true).slice(0, 2)) === J(["New entries weren’t sent", "Your CoinW account is in Split position mode, which Blave doesn’t support. Set it to Merge on CoinW."])
    && J(off(ZP)) === J(both("zh", true).slice(0, 2)) && J(off(EP)) === J(both("en", true).slice(0, 2)), [both("zh"), both("zh", true), both("en", true), off(ZP)]); }
// 交易所名:字表上每一家,畫面與通知寫的一樣;用戶自己接的、亂寫的都不照印
{ const ids = ["binance", "okx", "bingx", "gateio", "bybit", "bitget", "stockcoin", "bitunix", "hyperliquid", "coinw", "kucoin"], keep = CX_VENUES;
  CX_VENUES = new Function(cut(src, "const BITGET_VERIFIED_MODES", ";") + ";" + cut(src, "const BITUNIX_VERIFIED_MODES", ";") + ";" + cut(src, "const COINW_VERIFIED_MODES", ";") + ";" + cut(src, "const KUCOIN_VERIFIED_MODES", ";") + ";" + cut(src, "const CX_VENUES = {", "\nconst CX_LOCAL_REAL") + "; return CX_VENUES;")();
  const at = (v) => { const d = { route_held: "elsewhere", route_old: "x", route_now: v, symbol: "BTCUSDT", error: "x" }; return [say(d)[1], note(ZP, d)[1]]; }, rows = Object.keys(CX_VENUES).concat(ids, "capital", "president", "sinopac", "fubon", "paper").map((v) => [v, ...at(v)]);
  const bad = rows.filter(([, a, b]) => a !== b || a.includes("不是現在用的那一家")), odd = ["mycex", "toString", "crypto_other", "", "touchance"].map(at).filter(([a, b]) => a !== b || !a.includes("不是現在用的那一家"));
  ok("每一家的名字畫面與通知一樣(" + rows.length + " 家);認不得的寫不是現在用的那一家", rows.length > 15 && !bad.length && !odd.length, [bad, odd]); CX_VENUES = keep; }
{ const OLD = { symbol: "BTCUSDT", exchange: "okx", error: "bad price" }, H = { ...OLD, route_held: "entry", route_old: "okx" };
  const none = [OLD, { ...OLD, route_symbols: ["A"], route_old: "okx" }, { ...H, route_held: "toString" }, { ...H, route_held: true }, { ...H, route_held_why: 1 }, { ...H, route_old: {} }, { ...H, kind: "order_unconfirmed" }, { ...H, close_all: true }, { ...H, unseen: true }, { ...H, reason: "resumed" }, { ...H, error: "close-all: x" }, null];
  ok("沒帶 route_held(舊機器)、認不得、型別不對、別種列:照舊", none.every((x) => trRouteHeld(x) === null && ZP.held(x) === null), none.map((x) => [trRouteHeld(x), ZP.held(x)]));
  const e = { symbol: "*", route_held: "part", route_strategies: ["a", "b"], error: "x" }, odd = { a: "{old} {whose}", b: "<b>$&</b>" }, keep = trEvStrat; trEvStrat = (c) => ({ text: odd[c] });
  const b = [say(e)[1], note(P1("zh", odd), e)[1]]; trEvStrat = keep;
  ok("策略名帶 {…}、$& 照樣印,不當佔位", b[0] === b[1] && b[0].startsWith("「{old} {whose}」、「<b>$&</b>」的交易所設定壞了"), b); }
// 跟 api 比
const py = path.join(API, "openclaw", "notify.py");
if (!fs.existsSync(py) || !/^def order_on_paper\(/m.test(fs.readFileSync(py, "utf8"))) console.log("SKIP  api 端比對(需要 monorepo 版面或 BLAVE_API_DIR,而且那份 api 認得 route_held)");
else { const rows = grid.filter((_, i) => i % 7 === 0), r = spawnSync("python3", ["-I", "-c", `
import ast, json, re, sys, types
d = sys.argv[1]
ns = {"re": re, "account_label": lambda x: None}
def load(name, want):
    tree = ast.parse(open(d + "/" + name + ".py", encoding="utf-8").read())
    keep = [n for n in tree.body if want(getattr(n, "name", None) or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None)) or "")]
    exec(compile(ast.Module(body=keep, type_ignores=[]), name, "exec"), ns)
acc = types.ModuleType("openclaw.accounts"); acc.venue_of = lambda v: re.sub(r"__a\\d+$", "", v) if isinstance(v, str) else v
ev = types.ModuleType("openclaw.agent_events"); ev.P1 = "P1"; ev.level_for = lambda t, x: "P1"
sys.modules.update({"openclaw": types.ModuleType("openclaw"), "openclaw.accounts": acc, "openclaw.agent_events": ev})
load("notify", lambda n: n.startswith(("_ROUTE", "_route")) or n in ("_VENUE_NAMES", "_ASCII_ALNUM", "route_held", "order_on_paper", "_venue_id", "_pad", "_app_zh"))
load("agent_events", lambda n: n in ("ROUTE_HELD", "ROUTE_FIELDS", "_route_fields"))
out = []
for e in json.load(sys.stdin):
    e = ns["_route_fields"](e)
    if e.get("route_strategies"): e["route_strategies"] = [{"s1": "趨勢", "s2": "動能", "s3": "均值"}[x] for x in e["route_strategies"]]
    w = ns["_route_words"](e); en, zh = ns["_route_copy"](e)
    out.append([zh.format(**w), en.format(**w), ns["order_on_paper"](e)])
print(json.dumps(out))`, path.dirname(py)], { input: J(rows), encoding: "utf8", maxBuffer: 1 << 28 }), c = JSON.parse(r.stdout || "null");
  const mine = rows.map((d) => { const z = say(d), e = say(d, "en"); return ["🚨 " + z[0] + "。" + z[1], "🚨 " + e[0] + ". " + e[1], trRouteHeld(d).paper]; }), diff = c ? rows.map((d, i) => [d, mine[i], c[i]]).filter((x) => J(x[1]) !== J(x[2])) : [];
  ok("api 選的句子一字不差,繁中與英文(抽 " + rows.length + " 格)", !!c && !diff.length, c ? [diff.length, diff.slice(0, 2)] : r.stderr.slice(-600)); }

// 二、修好了沒
const now = Date.now(), iso = (min) => new Date(now - min * 60000).toISOString().replace("Z", ""), sec = (min) => Math.round((now + min * 60000) / 1000);
const rep = (o) => { TR.st = { alive: true, report: o || {} }; }, HE = { symbol: "BTCUSDT,ETHUSDT", exchange: "okx", error: "x", route_held: "elsewhere", route_old: "binance", route_symbols: ["BTCUSDT", "ETHUSDT"] };
{ const cfgs = [undefined, null, "x", {}, { exchanges: null }, { exchanges: [] }, ...[{}, { s1: "okx" }, { s1: " Binance " }, { s1: "okx", s2: "binance" }, { s1: {} }, { s1: { a: 1 } }, { s1: [] }, { s1: ["x"], s2: "okx" }, { s1: 0, s2: 5 }, { s1: null, s3: "binance" }, { s1: "x".repeat(40) }].map((exchanges) => ({ exchanges }))];
  const evs = [undefined, "binance", "x".repeat(40), "toString"].flatMap((route_old) => [{}, { route_strategies: ["s1"] }, { route_strategies: ["s1", "s2"] }, { route_strategies: [], strategies: ["s2"] }, { strategies: ["s1"] }, { strategies: "s1" }, { route_strategies: ["toString"] }, { route_strategies: ["gone"] }]
    .flatMap((o) => [{}, { account: "okx__a2" }, { route_held_why: "book_unreadable" }].map((x) => JSON.parse(J({ route_held: "entry", symbol: "BTCUSDT", error: "x", route_old, ...o, ...x })))));
  const cases = cfgs.flatMap((config) => evs.map((e) => [config === undefined ? null : config, e])), mine = cases.map(([config, e]) => { rep({ config }); return trRouteFixed(e); });
  const some = (exchanges, e) => { rep(exchanges && { config: { exchanges } }); return trRouteFixed({ route_held: "entry", ...e }); }, B = { route_old: "binance", route_strategies: ["s1"] };
  const got = [some({ s1: "okx" }, B), some({ s1: "binance" }, B), some({ s1: "okx", s2: "binance" }, B), some({ s1: "okx", s2: "binance" }, { route_old: "binance" }), some({ s1: { a: 1 } }, {}), some({ s1: "okx" }, {}), some(null, B), some({ s1: "okx" }, { ...B, account: "okx__a2" }), some({ s1: "okx" }, { route_held_why: "book_unreadable" })];
  ok("設定改好就算修好:列上的策略都不再指到舊的那家、壞的都變回文字;讀不到、帶帳戶、原因不在設定的不算", J(got) === J([true, false, true, false, false, true, false, false, false]), got);
  const ov = path.join(API, "openclaw", "agent_overview.py");
  if (!fs.existsSync(ov) || !/^ +def repaired\(/m.test(fs.readFileSync(ov, "utf8"))) console.log("SKIP  設定改好了沒跟 api 比(那份 api 還沒有 repaired)");
  else { const r = spawnSync("python3", ["-I", "-c", `
import ast, json, sys
fn = next(n for n in ast.walk(ast.parse(open(sys.argv[1], encoding="utf-8").read())) if isinstance(n, ast.FunctionDef) and n.name == "repaired")
out = []
for config, e in json.load(sys.stdin):
    ns = {"raw": {"config": config}}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "repaired", "exec"), ns)
    out.append(bool(ns["repaired"](e, {k: (v[:32] if k == "route_old" else v) for k, v in e.items()})))
print(json.dumps(out))`, ov], { input: J(cases), encoding: "utf8" }), c = JSON.parse(r.stdout || "null"), diff = c ? cases.filter((_, i) => c[i] !== mine[i]) : [];
    ok("…跟 api 的 repaired 逐格一樣(" + cases.length + " 格,改好的 " + mine.filter(Boolean).length + ")", !!c && !diff.length, c ? [diff.length, diff.slice(0, 3)] : r.stderr.slice(-500)); } }
{ const T = (o, r) => { rep(r); return trRouteDone({ ...HE, ts: iso(600), ...o }); };
  const got = [T({ last_at: iso(14) }), T({ ts: iso(14) }), T({ last_at: iso(16) }), T({ last_at: iso(300), next_retry_at: sec(-14) }), T({ last_at: iso(300), next_retry_at: sec(-16) }), T({ last_at: iso(300), next_retry_at: sec(50) }), T({ last_at: iso(16), next_retry_at: sec(600) }), T({ last_at: iso(16), next_retry_at: "x" })];
  ok("15 分鐘沒更新才算修好;有 next_retry_at 從那時起算,遠過 6 小時的不算", J(got) === J([false, false, true, false, true, false, true, true]), got);
  const off = (min, o) => T(o, { reported_at: sec(-min) }), g3 = [off(300, { last_at: iso(301) }), off(300, { last_at: iso(320) }), off(14, { last_at: iso(20) }), off(0, { last_at: iso(20) }), off(300, { last_at: iso(400), next_retry_at: sec(-310) }), off(300, { last_at: iso(400), next_retry_at: sec(-320) })];
  ok("沒有新的回報以後不照時間變成修好:那之前還在試的照舊,已經修好的維持修好", J(g3) === J([false, true, false, true, false, true]), g3);
  ok("…設定改好了的,沒有新的回報也算修好", T({ ts: iso(301) }, { reported_at: sec(-300), config: { exchanges: { s1: "okx" } } }) === true);
  const cl = (skew, min, last) => { TR.env = "cloud"; TR.st = { report: {}, cloud: { reported_at: sec(skew - min), server_time: sec(skew), fetched_at: now } }; const r = trRouteDone({ ...HE, ts: iso(600), last_at: iso(last - skew) }); TR.env = "local"; return r; };
  ok("雲端照伺服器的時間,本機的鐘快慢 30 分鐘不影響;主機斷線後不變", J([cl(30, 0, 5), cl(30, 0, 20), cl(-30, 0, 5), cl(-30, 0, 20), cl(0, 300, 301)]) === J([false, true, false, true, false]));
  // 帳戶視圖換過 exchanges(每支都指到那個帳戶的交易所),設定要看整台的
  const R = { config: { exchanges: { s1: "binance" }, amounts: {} } }; TR.st = { alive: true, report: { ...R, config: { exchanges: { s1: "okx" } } }, whole: { report: R } }; const keep = trWholeSt; trWholeSt = (S) => S.st.whole || S.st;
  ok("看著一個帳戶:設定看整台的那份", trRouteFixed({ ...HE, route_strategies: ["s1"] }) === false); trWholeSt = keep; }
// 同一組:被停的標的變了,機器另寫一列 silent
{ const KINDS = [["part", { exchange: undefined, route_held: "part", route_old: undefined }, ["okx"]], ["elsewhere", { route_now: "okx" }, "binance"], ["entry", { route_held: "entry", route_now: "okx", route_old_held: [] }, "binance"]];
  const got = KINDS.map(([n, o, cfg]) => { const was = { ...HE, route_strategies: ["s1"], symbol: "BTCUSDT", route_symbols: ["BTCUSDT"], ...o, ts: iso(120), last_at: iso(41) }, then = { ...was, symbol: "BTCUSDT,ETHUSDT", route_symbols: ["BTCUSDT", "ETHUSDT"], ts: iso(40), last_at: iso(1), silent: true };
    const T = (rows) => { rep({ reported_at: sec(0), config: { exchanges: { s1: cfg, s2: cfg } } }); return [trRouteDone(rows[0], rows), rows.map((e) => trRouteCovered(e, rows)).join()]; };
    return [T([was]), T([was, then]), T([was, { ...then, last_at: iso(20) }]), T([was, { ...then, silent: undefined }]), T([was, { ...then, route_strategies: ["s2"] }]), T([then])]; });
  const W = [[true, "false"], [false, "false,true"], [true, "false,true"], [true, "false,false"], [true, "false,false"], [false, "false"]];
  ok("事件列:標的變了、另寫一列 silent 的,只畫前面那列、照後面那列看還在不在;不是 silent、別組策略的各畫各的;前面那列被擠掉就畫它自己", J(got) === J(KINDS.map(() => W)), got); }
// 部位表掛在哪
{ rep({}); const at5 = { ts: iso(5), exchange: "okx", error: "x", route_symbols: ["BTCUSDT", "ETH-USDT", "SOLUSDT@spot"], symbol: "*" }, k = (o, pend, shown, orders) => [...trLiveOrderErrs([{ ...at5, ...o }], new Set(pend), { open: new Set(), shown: new Set(shown), orders: orders || [], report: { venues: { okx: { credentials: true } } } }).keys()];
  const FILL = [{ ts: iso(1), symbol: "SOLUSDT@spot", exchange: "okx", legs: [{ executed_qty: 1 }] }];
  const got = [k({ route_held: "all" }, [], ["ETHUSDT", "SOLUSDT@spot"]), k({ route_held: "entry" }, ["SOLUSDT@spot"], ["ETHUSDT", "SOLUSDT@spot"], FILL), k({ route_held: "all" }, [], ["XRPUSDT"]).length, k({ route_held: "entry" }, [], ["ETHUSDT"]).length, k({ route_held: "all", ts: iso(20) }, [], ["ETHUSDT"]).length,
    k({ route_held: "elsewhere", route_now: "president", route_symbols: ["TXFJ6"] }, [], ["TXF"])];
  // 標的變了以後舊的那列過期、只剩 silent 那列在更新:部位表那一行掛在新的那列
  const was = { route_held: "part", symbol: "ETHUSDT", route_symbols: ["ETHUSDT"], ts: iso(120), last_at: iso(41) }, both = trLiveOrderErrs([{ ...at5, ...was }, { ...at5, ...was, symbol: "ETHUSDT,BTCUSDT", route_symbols: ["ETHUSDT", "BTCUSDT"], ts: iso(40), last_at: iso(1), silent: true }], new Set(), { open: new Set(), shown: new Set(["ETHUSDT"]), orders: [], report: { venues: { okx: { credentials: true } } } });
  ok("部位表:標的變了、只剩 silent 那列在更新的,那一行還在", both.size === 1 && (both.get("ETHUSDT") || {}).silent === true, [...both]);
  ok("部位表掛在 route_symbols 裡第一個有列的,只停新倉的掛在還欠著單的那個、之後成交過照掛;都沒有列放表底;修好就拿掉", J(got) === J([["ETHUSDT"], ["SOLUSDT@spot"], 1, 0, 0, ["TXF"]]), got);
  const r = { trade_accounts: [{ id: "okx", bound: true }, { id: "binance", bound: true }], venues: {}, config: { exchanges: {}, amounts: {} }, order_errors: [{ ...at5, exchange: undefined, route_held: "all" }, { ...at5, route_held: "part" }, { ...at5, exchange: undefined, route_held: "entry" }] };
  ok("兩個帳戶:整台的那種每個帳戶都看得到;帶交易所的只在那個帳戶;不是整台的照舊不列", J(["okx", "binance"].map((id) => trAcctLens(r, id).order_errors.map((e) => e.route_held))) === J([["all", "part"], ["all"]])); }
// 級別
{ const lv = (o) => trEvLevel("order_error", { ...HE, ...o }), got = [lv({}), lv({ exchange: "paper", route_now: "okx" }), lv({ route_now: "paper" }), lv({ route_now: "paper", route_old_held: ["BTCUSDT"] }), lv({ route_now: "paper", route_old_held: [] }), lv({ route_old: undefined, route_held: "all", exchange: "paper" }), lv({ reminder: true }), trEvLevel("order_error", { exchange: "paper" })];
  ok("級別看現在用的那一家:真帳戶、或舊的那家可能還有真的部位是最高級;模擬、滿 24 小時的提醒是一般", J(got) === J([1, 1, 1, 1, 2, 2, 2, 2]), got); }

// 三、系統通知
{ const NOW = 1_800_000_000, at = (s) => new Date((NOW - s) * 1000).toISOString().replace("Z", ""), lab = (lang) => { LANG = lang; const o = trOrderWordLabels(); LANG = "zh"; return { ...o, ev_order_error: STR[lang]["tr.ov.evErr"], ev_order_error_n: "舊句", notifPrefixLocal: "", withStrat: STR[lang]["tm.evWithStrat"], stratOne: STR[lang]["tr.ov.evStratOne"], stratTwo: "x", stratMany: "x", moneyPaper: "模擬", brokerCapital: STR[lang]["tr.ov.brokerCapital"], brokerPresident: STR[lang]["tr.ov.brokerPresident"], brokerSinopac: STR[lang]["tr.ov.brokerSinopac"], brokerFubon: STR[lang]["tr.ov.brokerFubon"],
    venueCapital: STR[lang]["cap.venue"], venuePresident: STR[lang]["pres.venue"], venueSinopac: STR[lang]["sp.venue"], venueFubon: STR[lang]["fb.venue"] }; };
  const show = (rows, r, lang = "zh", labels) => { const out = [], N = Object.assign(function (x) { return { on() {}, show() { out.push(x.title + "|" + x.body); } }; }, { isSupported: () => true }), T = class extends Date { static now() { return NOW * 1000; } };
    new Function("Notification", "tmLabels", "uiLang", "TT", "Date", "rep", "require", "NAMES", `const _tradeHost = { status: () => ({ alive: true, report: rep }) }, app = { getPath: () => "/x" }, BrowserWindow = {}, path = { join: () => "f" }, fs = { readFileSync: () => '{"id":0,"halt":0,"err":1799999000,"unx":[],"rem":{}}', writeFileSync() {} };
      const venueName = TT.venueLabel, tradePaperOnly = () => false, tradeHasHl = () => false, showMain = () => {}, p1StratLabel = (c) => NAMES[c] || c, console = { error(...a) { throw a[a.length - 1]; } }, remLabelsIn = () => false, remNotify = () => {};
      ${cut(main, "const P1_TYPES", "\n/* 重複提醒那三則的字")}\n${/const remVenue = [\s\S]*?;\n/.exec(main)[0]}\np1Sync();`)(N, labels || lab(lang), lang, TT, T, { halt: { halted: false }, events: [], order_errors: [].concat(rows).map((o) => ({ ts: at(3), ...HE, ...o })), ...r }, (m) => require(m === "./daemon" ? "../shell/daemon.js" : m), NAMES); return out; };
  const S = { route_strategies: ["s1"], strategies: ["s1"], since: at(3), count: 1 }, T2 = "有策略的單先不送，平倉與停損也不送", B2 = "BTCUSDT、ETHUSDT 的下單設定還指到 Binance，現在用的是 OKX。先別解除連接，請 agent 帶你處理。要平倉，到 OKX app 看過委託再平。";
  const one = show(S), all = show({ ...S, symbol: "*", exchange: undefined, route_held: "all", route_old: undefined, route_symbols: undefined });
  ok("一則:標題＋原因＋怎麼處理＋要平倉;標題後面不接標的,內文前面不再接策略名", J(one) === J([T2 + "|" + B2]) && J(all) === J(["什麼單都先不送，平倉與停損也不送|「趨勢」的交易所設定壞了，分不出要送去哪一家。請 agent 處理。先別自己賣，恢復後 Blave 可能會再賣一次。"]), [one, all]);
  const acc = { trade_accounts: [{ id: "binance", name: "Binance" }, { id: "okx", name: "OKX" }, { id: "okx__a2", name: "帶單 A" }, { id: "okx__a3", name: "OKX 2" }] }, who = (account, lang) => show({ ...S, account }, acc, lang).map((x) => x.split("|")[0]);
  ok("帶帳戶的標題前面加帳戶名;沒取名的只寫交易所,讀不到的不露 id;沒帶帳戶的不加", J([who("okx__a2"), who("okx__a3"), who("okx"), who("okx__a9"), who(undefined), who("okx__a2", "en")]) === J([["「帶單 A」（OKX）：" + T2], ["OKX 2：" + T2], ["OKX：" + T2], ["OKX：" + T2], [T2], ["帶單 A (OKX): Some strategies’ orders are on hold, exits and stops included"]]), [who("okx__a2"), who("okx__a3"), who("okx"), who("okx__a9"), who(undefined), who("okx__a2", "en")]);
  if (!fs.existsSync(py)) console.log("SKIP  標題前面的帳戶名沒跟 api 比(需要 monorepo 版面或 BLAVE_API_DIR)");
  else { const D = { capital: "群益期貨", president: "統一期貨", sinopac: "永豐期貨", fubon: "富邦期貨" }, V = { okx: "OKX", binance: "Binance", gateio: "Gate.io", bitget: "Bitget", hyperliquid: "Hyperliquid", coinw: "CoinW", capital: "群益", president: "統一", sinopac: "永豐", fubon: "富邦" }, box = [];
    for (const [v, n] of Object.entries(V)) for (const x of [undefined, "", n, n + " 2", v, n.toUpperCase(), "帶單 A", "Lead 2", n + " 帶單", ...(D[v] ? [D[v], D[v] + " 2", D[v] + "帶單"] : [])]) box.push([v + "__a2", x]);
    const r = spawnSync("python3", ["-I", "-c", `
import ast, json, re, sys, types
ns = {"re": re}
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read())
exec(compile(ast.Module(body=[n for n in tree.body if (getattr(n, "name", None) or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None))) in ("account_label", "_VENUE_NAMES", "ACCOUNT_NAMES")], type_ignores=[]), "notify", "exec"), ns)
acc = types.ModuleType("openclaw.accounts"); acc.venue_of = lambda v: re.sub(r"__a\\d+$", "", v)
sys.modules.update({"openclaw": types.ModuleType("openclaw"), "openclaw.accounts": acc})
print(json.dumps([ns["account_label"]({"account": a, "account_name": n})[:2] for a, n in json.load(sys.stdin)]))`, py], { input: J(box.map(([a, n]) => [a, n === undefined ? null : n])), encoding: "utf8" }), c = JSON.parse(r.stdout || "null");
    const mine = box.map(([a, name]) => { const at2 = (l) => show({ ...S, account: a }, { trade_accounts: [{ id: a, name }, { id: "x", name: "y" }] }, l)[0].split("|")[0]; return [at2("en").replace(/: Some strategies.*$/, ""), at2("zh").replace("：" + T2, "")]; });
    const diff = c ? box.map((b, i) => [b, mine[i], c[i]]).filter(([b, m, x]) => m[1] !== x[1] || m[0] !== x[0] && !(D[b[0].slice(0, -4)] && b[1] === V[b[0].slice(0, -4)] && m[0] === b[1] + " (" + x[0] + ")")) : [];   // 英文介面、帳戶剛好取名「群益」:api 只寫 Capital,這裡寫 群益 (Capital)
    ok("…跟 api 的 account_label 一樣(" + box.length + " 種,繁中與英文)", !!c && !diff.length, c ? diff.slice(0, 6) : r.stderr.slice(-500)); }
  const calm = [{ route_now: "paper", route_old_held: [] }, { route_held: "part", route_old: undefined, exchange: "paper" }, { reminder: true }, { silent: true }, { halt_lifted: true }].map((o) => show({ ...S, ...o }).length);
  const loud = [{ route_now: "paper" }, { route_now: "paper", route_old_held: ["BTCUSDT"] }, { route_now: "okx", exchange: "paper" }].map((o) => show({ ...S, ...o }).length);
  ok("模擬、提醒、silent 不叫;現在用模擬、舊的那家真的部位可能還在,要叫", J([calm, loud]) === J([[0, 0, 0, 0, 0], [1, 1, 1]]), [calm, loud]);
  const two = [show([S, { ...S, symbol: "SOLUSDT", route_symbols: ["SOLUSDT"] }]).length, show([S, { ...S, route_old: "bybit" }]).length, show([S, { ...S, account: "okx__a2" }], acc).length, show([S, { ts: at(2), route_held: undefined, symbol: "BTCUSDT" }]).length];
  ok("60 秒內同一家只叫一則,標的變了也是;別家、別的帳戶、一般拒單各自叫", J(two) === J([1, 2, 2, 2]), two);
  ok("畫面還沒交字:照舊那則,不出空白", show(S, {}, "zh", { ...lab("zh"), rh_all: "" })[0] === "下單失敗|舊句", show(S, {}, "zh", { ...lab("zh"), rh_all: "" })); }
console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
