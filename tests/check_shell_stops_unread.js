/* CoinW 的標的讀不到停損紀錄、進出場都先不送(order_errors 的 stop_records_unread)與之後恢復(stop_records_read;lib/portfolio._tell_stops_unread):
 *   1. 用戶自己有多少(own_qty、own_contracts):主行程、畫面、api notify.own_share 同一個答案——0 是「沒有自己的」,沒帶是「不知道」,兩句相反
 *   2. 系統通知的標題與內文跟 api 逐字同;已經收掉的不叫,重講的再叫,恢復那則只接在這台叫過的那一次後面
 *   3. 事件列、部位表、雲端的平台事件:不寫「下單失敗」,收掉之後只留標題、一般字,同一則只有一列
 * 跑法:node tests/check_shell_stops_unread.js */
const fs = require("fs"), path = require("path");
const read = (...p) => fs.readFileSync(path.join(__dirname, "..", ...p), "utf8"), main = read("shell", "main.js"), trade = read("shell", "renderer", "trade.js");
const STR = new Function(read("shell", "renderer", "strings.js") + "; return STRINGS;")(), TT = require("../shell/traytext.js"), J = JSON.stringify;
let red = 0; const t = (m, ok, why) => { console.log((ok ? "PASS  " : "FAIL  ") + m); if (!ok) { red++; if (why) console.log("      " + why); } };
const cutF = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) throw new Error(name + " 不見了"); return s.slice(i, s.indexOf("\n}\n", i) + 3); };
const NOW = 1_800_000_000, iso = (s) => new Date(s * 1000).toISOString().replace("Z", "000");
const U = (o) => ({ kind: "stop_records_unread", symbol: "BTCUSDT", exchange: "coinw", side: "long", since: iso(NOW - 400), waits: "exit", own_qty: "0.005 BTC", own_contracts: 5, ts: iso(NOW - 4), error: "RAW_HELD", ...o });
const B = (o) => ({ kind: "stop_records_read", symbol: "BTCUSDT", exchange: "coinw", ts: iso(NOW - 2), error: "RAW_BACK", ...o }), DONE = { released: true, released_at: iso(NOW - 2), filled: false };
const OWN = [{ own_qty: "0.005 BTC", own_contracts: 5 }, { own_qty: "0.001 BTC", own_contracts: 1 }, { own_qty: "0 BTC", own_contracts: 0 }, {}];

// ── 跟 api 真的函式比 ──
const api = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py");
const py = (input) => { const g = require("child_process").spawnSync(process.env.BLAVE_PYTHON || "python3", ["-I", "-c", `
import ast, json, re, sys
ns = {"re": re}; want = {"own_share", "_stops_unread_fields", "_VENUE_NAMES", "_app_zh", "_pad", "_ASCII_ALNUM"}; copy = {}; title = {}
for n in ast.parse(open(sys.argv[1], encoding="utf-8").read()).body:
    k = getattr(n, "name", None) or (getattr(n.targets[0], "id", None) if isinstance(n, ast.Assign) else None)
    if k in want: exec(compile(ast.Module([n], []), "notify", "exec"), ns)
    if k in ("_AGENT_EVENT_COPY", "_P1_TITLES", "_P2_TITLES"):
        for a, v in zip(n.value.keys, n.value.values):
            if getattr(a, "value", None) in ("stop_records_unread", "stop_records_read"): (copy if k == "_AGENT_EVENT_COPY" else title)[a.value] = ast.literal_eval(v)
ns["_venue_id"] = lambda d: d.get("exchange") or ""
q = json.load(sys.stdin); out = {"own": [ns["own_share"](d) for d in q["own"]], "say": []}
for k, d in q["say"]:
    f = ns["_stops_unread_fields"](d, None); out["say"].append({"zh": [title[k][0].format(**f), copy[k][1].format(**f)], "en": [title[k][2].format(**f), copy[k][0].format(**f)]})
print(json.dumps(out))`, api], { input: J(input), encoding: "utf8" }); try { return JSON.parse(g.stdout); } catch (e) { return { own: [], say: [], err: String(g.stderr).slice(-400) }; } };
const QTY = [undefined, null, "", "0", "0 BTC", "0.0 BTC", "0.0004 BTC", "0.005 BTC", "5 BTC", "nan BTC", "-1 BTC", "1e3 BTC", ".5 BTC", "5. BTC", "0.005BTC", "0.005  BTC", "0.005 BTC ", " 0.005 BTC", "0.005 BTC x", 0, 5, true, false, ["0 BTC"], ["5 BTC"], { a: 1 }];
const CON = [undefined, null, 0, 1, 5, -1, 1.5, "0", "5", "", true, false, [0], [5], {}];
const grid = QTY.flatMap((own_qty) => CON.map((own_contracts) => ({ own_qty, own_contracts }))), mainOwn = new Function(cutF(main, "p1OwnShare") + "return p1OwnShare;")(), pageOwn = new Function(cutF(trade, "trOwnShare") + "return trOwnShare;")();
const SAY = [["stop_records_read", B()]]; for (const side of ["long", "short", undefined, "x"]) for (const o of OWN.concat({ own_contracts: 0 }, { own_qty: "0.005 BTC" }, { own_qty: "1.2 BTC", own_contracts: 1200 })) for (const symbol of ["BTCUSDT", "ETHUSDT@spot"]) SAY.push(["stop_records_unread", U({ own_qty: undefined, own_contracts: undefined, side, symbol, ...o })]);
const A = fs.existsSync(api) ? py({ own: grid, say: SAY }) : null;
if (!A) console.log("SKIP  跟 api 的真函式比(需要 monorepo 版面或 BLAVE_API_DIR)");
for (const [who, f] of [["主行程", mainOwn], ["畫面", pageOwn]]) {
  t(who + ":0 張是沒有自己的,沒帶、只帶一個、對不起來都是不知道", J(OWN.map(f)) === J([["0.005 BTC", 5], ["0.001 BTC", 1], [null, 0], null]) && [{ own_contracts: 0 }, { own_qty: "0 BTC" }, { own_qty: "0.0004 BTC", own_contracts: 0 }, { own_qty: "0 BTC", own_contracts: 5 }].every((d) => f(d) === null));
  if (A) { const bad = grid.filter((d, i) => J(f(d)) !== J(A.own[i] === undefined ? "?" : A.own[i])); t("…跟 api own_share 同一個答案(" + grid.length + " 格)", !bad.length && A.own.filter(Boolean).length > 4, A.err || bad.slice(0, 4).map(J).join(" ")); }
}

// ── 系統通知:跑真的 p1Sync,字取畫面交給主行程的那一份 ──
const LAB = (lang) => { const L = { notifPrefixLocal: "" }; for (const m of trade.matchAll(/\b((?:ev_|held_|side_|more_)\w+): t\("([^"]+)"\)/g)) L[m[1]] = STR[lang][m[2]];
  for (const m of trade.matchAll(/\b(ev_stop_\w+): pn\(\[([^\]]+)\]\)/g)) L[m[1]] = [...m[2].matchAll(/t\("([^"]+)"\)|"(\{exit\})"/g)].map((x) => (x[1] ? STR[lang][x[1]] : x[2])).join(lang === "zh" ? "" : " "); return L; };
const engine = (lang, accts) => { const out = [], N = Object.assign(function (x) { out.push(x); return { on() {}, show() {} }; }, { isSupported: () => true }); let now = NOW, rows = [], file = null;
  class D extends Date { static now() { return now * 1000; } }
  const make = () => new Function("Notification", "tmLabels", "uiLang", "TT", "Date", "rep", "disk", "require", `
    const _tradeHost = { status: () => ({ alive: true, report: rep() }) }, app = { getPath: () => "/x" }, BrowserWindow = {}, path = { join: () => "f" }, fs = { readFileSync: () => { if (!disk.v) throw 1; return disk.v; }, writeFileSync: (_f, s) => { disk.v = s; } };
    const venueName = TT.venueLabel, tradePaperOnly = () => false, tradeHasHl = () => false, showMain = () => {}, p1StratLabel = null, console = { error() {} };
    const remLabelsIn = () => false, remNotify = () => {};
    ${main.slice(main.indexOf("const P1_TYPES"), main.indexOf("\n/* 重複提醒那三則的字"))}
    ${/const remVenue = [\s\S]*?;\n/.exec(main)[0]}
    return { sync: p1Sync, badge: () => p1Badge };`)(N, LAB(lang), lang, TT, D, () => ({ halt: { halted: false }, events: [], order_errors: rows, ...(accts ? { trade_accounts: accts } : {}) }), disk, (m) => require(m === "./daemon" ? "../shell/daemon.js" : m));
  const disk = { v: J({ id: 0, halt: 0, err: NOW - 600, unx: [], rem: {} }) }; let app = make();
  return { see: (list, at) => { rows = list; if (at) now = at; const n = out.length; app.sync(); return out.slice(n); }, restart: () => { app = make(); }, badge: () => app.badge(), disk }; };
const one = (lang, e, accts) => { const x = engine(lang, accts); if (e.kind === "stop_records_read") { x.see([U()]); return x.see([U(DONE), e])[0]; } return x.see([e])[0]; };
if (A) { const bad = []; let n = 0; for (const lang of ["zh", "en"]) SAY.forEach(([k, e], i) => { n++; const g = one(lang, e) || {}, w = A.say[i] && A.say[i][lang]; if (!w || g.title !== w[0] || g.body !== w[1].replace(/^(🚨|✅) /u, "")) bad.push(J([lang, g, w])); });
  t("通知的標題與內文跟 api 逐字同(" + n + " 格:兩語 × 多空讀不到 × 自己有、1 張、沒有、不知道、只帶一個)", !bad.length && n > 90, A.err || bad.slice(0, 2).join("\n      ")); }
{ const e = engine("zh"), T = "BTCUSDT 先不下單，出場也不會送", BK = "BTCUSDT 恢復下單", ty = (x) => x.map((y) => y.title).join("|"), H6 = 6 * 3600;
  const a = ty(e.see([U()])), again = ty(e.see([U()])), six = ty(e.see([U(DONE), U({ ts: iso(NOW + H6 - 4) })], NOW + H6)), back = ty(e.see([U(DONE), U({ ts: iso(NOW + H6 - 4), ...DONE }), B({ ts: iso(NOW + H6 + 56) })], NOW + H6 + 60)), n = e.badge();
  const S2 = iso(NOW + H6 + 70), re = ty(e.see([U({ ts: iso(NOW + H6 - 4), ...DONE }), B({ ts: iso(NOW + H6 + 56) }), U({ since: S2, ts: iso(NOW + H6 + 400) })], NOW + H6 + 401));
  t("停住叫一則、同一列不再叫;6 小時後、恢復後又停住各再叫一則;恢復叫一則、不亮數字", J([a, again, six, back, re]) === J([T, "", T, BK, T]) && n === 2, J([a, again, six, back, re, n])); }
{ const none = (list, at) => engine("zh").see(list, at).length === 0, T = "BTCUSDT 恢復下單";
  t("第一次看到就已經收掉的不叫,也不叫後面那則恢復;沒有先講過的恢復、超過 15 分鐘的不叫", none([U(DONE)]) && none([U(DONE), B()]) && none([B()]) && none([U({ ts: iso(NOW - 1000) })]));
  const e = engine("zh"); e.see([U()]); e.restart(); const x = e.see([U(DONE), B()]), y = e.see([U(DONE), B(), B({ ts: iso(NOW - 1) })]);
  t("叫過之後重開 app,恢復照叫;一則配一則", x.length === 1 && x[0].title === T && y.length === 0, J([x, y]));
  const f = engine("zh"); f.see([U()]); const late = f.see([U({ ...DONE }), U({ since: iso(NOW + 1000), ts: iso(NOW + 1400), ...DONE }), B({ ts: iso(NOW + 2000) })], NOW + 2001);
  t("上一次叫過、這一次沒叫到(app 關著)的恢復不叫", late.length === 0, J(late));
  const g = engine("zh"); g.see([U()]); t("那一列被擠掉了,叫過的恢復照叫;別的標的、別的帳戶的不叫", g.see([B({ symbol: "ETHUSDT" }), B({ account: "coinw__a2" }), B()]).length === 1); }
{ const AC = [{ id: "coinw", name: "主力" }, { id: "coinw__a2", name: "coinw" }], e = engine("zh", AC), x = e.see([U({ account: "coinw" }), U({ account: "coinw__a2" }), U({ account: "coinw", symbol: "ETHUSDT" })]);
  t("多帳戶:每個帳戶、每個標的各一則,標題接帳戶名、標的只出現一次", J(x.map((y) => y.title)) === J(["BTCUSDT 先不下單，出場也不會送 · 主力", "BTCUSDT 先不下單，出場也不會送 · CoinW", "ETHUSDT 先不下單，出場也不會送 · 主力"]), J(x.map((y) => y.title))); }
{ const fall = new Function("return {" + /  ev_stop_records_unread: "[\s\S]*?ev_stop_records_read_n: "[^"]*",/.exec(main)[0] + "}")(), L = LAB("en"); t("畫面還沒交字之前的英文跟字串表同一份", Object.keys(fall).length === 13 && Object.keys(fall).every((k) => fall[k] === L[k]), J(Object.keys(fall).filter((k) => fall[k] !== L[k]))); }

// ── 事件列:整支 trade.js 真的跑(CoinW 的閘門還關著時 CX_VENUES 沒有這一家,名字先補上)──
const { world, T0 } = require("./_macct_world.js"), say = (lang) => (k, v) => { let s = STR[lang][k]; if (s === undefined) return k; for (const [a, b] of Object.entries(v || {})) s = s.split("{" + a + "}").join(b == null ? "" : String(b)); return s; };
const at = (s) => T0 / 1000 - s, byCls = (n, c) => n.all().filter((x) => x.cls.has(c)), L = (o, s = 600) => U({ ts: iso(at(s)), since: iso(at(s + 400)), ...o }), R = (o, s = 60) => B({ ts: iso(at(s)), ...o });
const EV = (e, ago, o) => ({ type: e.kind, ts: Math.round(at(ago)), level: e.kind === "stop_records_read" ? "P2" : "P1", data: { symbol: e.symbol, side: e.side, exchange: e.exchange, since: e.since, own_qty: e.own_qty, own_contracts: e.own_contracts, account: e.account, ...o } });
const list = (rows, o = {}) => { const w = world({ env: o.env || "local" }); w.run("(f, l) => { t = f; LANG = l; CX_VENUES.coinw = CX_VENUES.coinw || { label: 'CoinW' }; }")(say(o.lang || "zh"), o.lang || "zh"); w.S.ov = { ...(w.S.ov || {}), days: 30, ui: o.ui || [], uiErr: false }; w.S.scope = o.scope || null; const r = w.run("__S").st.report;
  r.order_errors = rows; r.halt = o.halt || {}; const C = (id, x) => ({ id, name: id, bound: true, halt: {}, account: { ok: true }, ...x }); r.trade_accounts = o.accts || [C("coinw")]; r.venues = Object.fromEntries(r.trade_accounts.map((x) => [x.id, { credentials: true, pair: true, order: true, account: true }]));
  const v = w.run("trReport")(), frag = w.run("trOvEvents")(o.scope ? w.run("trAcctLens")(v, o.scope) : v, false);
  return byCls(frag, "ev-row").map((x) => { const b = byCls(x, "body")[0], h = b.all().find((k) => k.cls.has("err") || k.cls.has("hl")), e = byCls(x, "ex")[0]; return { text: b.textContent, lv: h ? h.className : "", ...(o.accts ? { ex: e ? e.textContent : null } : {}) }; }); };
const TI = "BTCUSDT 先不下單，出場也不會送", NOTE = "讀不到停損紀錄，讀到就自動恢復。要現在出場，到 CoinW app 把多單平到剩你自己的 0.005 BTC（5 張，全部平倉時的數字），再取消 Blave 掛的停損停利單。恢復後不要 Blave 開回來，就先暫停下單，再啟動時選「等新訊號」，其他策略也會一起等。", LIVE = J([{ text: TI + " — " + NOTE, lv: "err" }]), PAST = J([{ text: TI, lv: "" }]);
{ const a = list([L()]), b = list([L(DONE)]), c = list([L()], { halt: { halted: true, at: at(30), source: "web" } }).filter((x) => /先不下單/.test(x.text)), d = list([L(DONE), R()]);
  t("事件列:紅字標題＋說明;收掉的、下單停著的只留標題、一般字;恢復一列,不接說明", J(a) === LIVE && J(b) === PAST && J(c) === PAST && J(d) === J([{ text: "BTCUSDT 恢復下單", lv: "hl" }, JSON.parse(PAST)[0]]), J([a, b, c, d]));
  const ex = ["，出場也不會送 — 讀不到停損紀錄，讀到就自動恢復。要現在出場，到 CoinW app 把空單平到剩你自己的 0.001 BTC（1 張，全部平倉時的數字），再取消 Blave 掛的停損停利單。", "把空單全部平掉（全部平倉時沒有你自己的），再取消 Blave 掛的停損停利單。", "把空單平到只剩你自己的，再取消 Blave 掛的停損停利單。"], g = OWN.slice(1).map((o) => list([L({ own_qty: undefined, own_contracts: undefined, side: "short", ...o })])[0].text);
  t("…出場句三種:自己有幾張、沒有自己的、不知道", ex.every((s, i) => g[i].includes(s)), J(g));
  t("…張數上千的加千分位(同網頁)", list([L({ own_qty: "1.2 BTC", own_contracts: 1200 })])[0].text.includes("你自己的 1.2 BTC（1,200 張，"));
  const en = [L(), L({ own_qty: "0.001 BTC", own_contracts: 1 }), L({ own_qty: undefined }), R()].map((e) => list([e], { lang: "en" })[0].text), T2 = " If you don’t want Blave to reopen it after that, pause trading, then start with “Wait for new signals”, which applies to all your strategies.", H2 = "BTCUSDT on hold, exits included — Blave can’t read the stop-loss records. Orders resume on their own once it can. To exit now, close your long in the CoinW app down to ";
  t("…英文(1 張寫 contract)", J(en) === J([H2 + "your own 0.005 BTC (5 contracts, as of when you closed all), then cancel Blave’s stop-loss / take-profit." + T2, H2 + "your own 0.001 BTC (1 contract, as of when you closed all), then cancel Blave’s stop-loss / take-profit." + T2, H2 + "just your own part, then cancel Blave’s stop-loss / take-profit." + T2, "BTCUSDT orders resumed"]), J(en));
  const AC = [{ id: "coinw", name: "主力", bound: true, halt: {}, account: { ok: true } }, { id: "coinw__a2", name: "波段", bound: true, halt: { halted: true, at: at(30) }, account: { ok: true } }], m = list([L(), L({ account: "coinw__a2" }, 500)], { accts: AC }), only = list([L(), L({ account: "coinw__a2" }, 500)], { accts: AC, scope: "coinw" });
  t("…多帳戶:右欄寫是哪一個;只有停著的那個帳戶收成標題;看著一個帳戶只列它的", J(m.map((x) => [x.ex, x.lv])) === J([["波段", ""], ["主力", "err"]]) && only.length === 1 && only[0].lv === "err", J([m, only])); }

// 雲端:平台事件流跟狀態檔的列
{ const c = (rows, ui, o) => list(rows, { env: "cloud", ui, ...o }), e = L(), old = L({}, 7 * 3600), DEV = EV(e, 600);
  t("雲端:平台那則會畫、字跟本機同;狀態檔也有同一則時只有一列", J(c([], [DEV])) === LIVE && J(c([e], [DEV])) === LIVE && J(c([e], [])) === LIVE, J([c([], [DEV]), c([e], [DEV])]));
  t("…狀態檔那列收掉了、恢復了、又講了一次、之後暫停過:先前那則只留標題、一般字(蓋過平台的級別)", J(c([L(DONE)], [DEV])) === PAST && c([], [DEV, EV(R(), 60)]).filter((x) => /先不下單/.test(x.text)).every((x) => x.lv === "" && x.text === TI) && J(c([], [EV(old, 7 * 3600), DEV]).map((x) => x.lv)) === J(["err", ""])
    && c([], [DEV, { type: "halt", ts: at(300), data: { source: "web" } }]).some((x) => x.text === TI && x.lv === ""), J([c([L(DONE)], [DEV]), c([], [DEV, EV(R(), 60)]), c([], [EV(old, 7 * 3600), DEV])]));
  t("…狀態檔那列還在的,之前別的暫停不算過去;別的標的、別的帳戶恢復不算", J(c([e], [{ type: "halt", ts: at(900), data: { source: "web" } }, DEV]).filter((x) => /先不下單/.test(x.text))) === LIVE && c([], [DEV, EV(R({ symbol: "ETHUSDT" }), 60), EV(R({ account: "coinw__a2" }), 50)]).some((x) => x.lv === "err"));
  // 雲端、兩個帳戶、只看「主力」:別的帳戶同一個標的後到的事件不收掉它、也不頂掉它
  const AC = ["coinw", "coinw__a2"].map((id) => ({ id, name: id, bound: true, halt: {}, account: { ok: true } })), mine = L({ account: "coinw" }), his = (o, s = 598) => EV(L({ account: "coinw__a2", ...o }, s), s), DM = EV(mine, 600);
  const see = (rows, ui, scope = "coinw") => c(rows, ui, { accts: AC, scope }).map((x) => [x.text === TI ? "收" : x.text === TI + " — " + NOTE ? "講" : x.text, x.lv]), LIV = J([["講", "err"]]);
  const late = { "同時停住": his(), "又停住": his({}, 60), "恢復": EV(R({ account: "coinw__a2" }), 60), "改成問用戶": { type: "order_unconfirmed", level: "P1", ts: at(60), data: { symbol: "BTCUSDT", exchange: "coinw", account: "coinw__a2" } }, "暫停": { type: "halt", ts: at(60), data: { source: "web", account: "coinw__a2" } }, "解除連接": { type: "venue_disconnected", ts: at(60), data: { venue: "coinw", account: "coinw__a2" } } };
  { const off = Object.keys(late).filter((k) => J(see([], [DM, late[k]])) !== LIV); t("雲端、只看一個帳戶、自己那列被擠掉:別的帳戶後到的(" + Object.keys(late).join("、") + ")都不收", !off.length, off.map((k) => k + J(see([], [DM, late[k]]))).join(" ")); }
  t("…自己那列還在、平台那則還沒到,別的帳戶同一分鐘的先到:照列;平台那則到了只有一列", J(see([mine], [his()])) === LIV && J(see([mine], [DM, his()])) === LIV, J([see([mine], [his()]), see([mine], [DM, his()])]));
  t("…自己的恢復照收;看另一個帳戶時列它自己的;看全部時兩個帳戶各一列", J(see([], [DM, EV(R({ account: "coinw" }), 60)])) === J([["BTCUSDT 恢復下單", "hl"], ["收", ""]]) && J(see([], [DM, his()], "coinw__a2")) === LIV && J(see([], [DM, his()], null)) === J([["講", "err"], ["講", "err"]]), J([see([], [DM, EV(R({ account: "coinw" }), 60)]), see([], [DM, his()], "coinw__a2"), see([], [DM, his()], null)]));
  const after = (type, data) => { const x = c([], [DEV, { type, ts: at(300), data: data || {} }]).find((y) => y.text.startsWith(TI)); return x.text === TI && x.lv === ""; };
  t("…狀態檔那列被擠掉時,之後啟動過、改成問用戶、又全部平倉、解除連接也算過去;對不上帳的通知、別的標的或帳戶的不算", [["resume"], ["resume_wait"], ["order_unconfirmed", { symbol: "BTCUSDT", exchange: "coinw" }], ["venue_disconnected", { venue: "coinw" }], ["close_all_unsure"]].every((x) => after(...x))
    && ![["halt", { source: "reconciler", unexplained: true, park_id: "z", venue: "coinw" }], ["order_unconfirmed", { symbol: "ETHUSDT", exchange: "coinw" }], ["resume", { account: "coinw__a2" }], ["venue_disconnected", { venue: "okx" }]].some((x) => after(...x)));
  t("…恢復那則一列;兩個帳戶同一刻各一列", J(c([L(DONE), R()], [DEV, EV(R(), 60)]).map((x) => x.text)) === J(["BTCUSDT 恢復下單", TI]) && c([e], [EV(e, 600, { account: "coinw__a2" })]).length === 2); }
t("哪裡都不寫「下單失敗」、不印機器的暫代句", ["local", "cloud"].every((env) => !/RAW_|下單失敗/.test(J([list([L(), R()], { env }), list([L(DONE)], { env })]))));

// ── 部位表那一行(整張表的替身在 check_shell_stale_err.js)──
{ const src = read("tests", "check_shell_stale_err.js"), H = {}; new Function("require", "__dirname", "process", "console", "H", src.slice(0, src.indexOf("\nconst ERR = {")) + "\nH.paint = paint;")(require, __dirname, process, console, H);
  const at2 = Date.parse("2026-09-21T14:30:00Z"), row = (o) => U({ ts: "2026-09-21T14:26:00", ...o }), tr = (size) => ({ side: "long", size, exchange: "coinw", asset_spec: null, market: "swap", contributors: [{ strategy: "s", position: 1, amount: size, contribution: size }], gated: false });
  const pos = (errs, o = {}) => H.paint({ venues: { coinw: { credentials: true, pair: true, order: true, account: true } }, halt: o.halt || { halted: false }, reconciler: { heartbeat_at: at2 / 1000 - 3, alive: o.alive !== false }, account: { venues: { coinw: { ok: true, equity: 50000, positions: {} } } }, orders: o.orders || [], events: [], order_errors: errs,
    config: { amounts: { s: o.target || 20000 } }, states: { s: { symbol: "BTCUSDT", market: "swap", position: o.flat ? 0 : 1 } }, last_reconcile: { ts: "2026-09-21T14:29:59", target: { BTCUSDT: o.flat ? { ...tr(0), side: "flat", contributors: [{ strategy: "s", position: 0, amount: 20000, contribution: 0 }] } : tr(o.target || 20000) }, actual: o.flat ? {} : { BTCUSDT: { side: "long", size: 20000, exchange: "coinw" } }, orders: [], gates: {} } }, { ov: { ui: [], uiAt: 1 } });
  const live = pos([row()]), diff = pos([row()], { target: 60000 }), now2 = pos([row({ ts: "2026-09-21T14:29:59.500000" })], { target: 60000 }), HM = /^\d\d:\d\d/;
  t("部位表:紅字一行、帶時間,有沒有等著送的單、這一輪剛寫的都一樣;不問 agent、不寫下單失敗", [live, diff, now2].every((x) => x.notes.length === 1 && x.red && HM.test(x.red) && x.red.replace(HM, "") === "tr.err.stopsHeld"), J([live.notes, diff.notes, now2.notes]));
  const fill = [{ ts: "2026-09-21T14:28:00", symbol: "BTCUSDT", exchange: "coinw", legs: [{ executed_qty: 1 }] }];
  t("…那一列還在、沒有部位也沒有等著送的單,照掛(同網頁)", pos([row()], { flat: true }).notes.length === 1, J(pos([row()], { flat: true })));
  t("…只掛在那個標的自己那一列:沒有那一列就不掛,也不掉到表底", (() => { const x = pos([row({ symbol: "ETHUSDT" })]); return !x.notes.length && !x.red; })());
  t("…收掉的、下單停著的、只有恢復那則的都不掛;之後有成交照掛(等機器收)", !pos([row(DONE)]).notes.length && !pos([row()], { halt: { halted: true, at: "2026-09-21T14:28:00", source: "web" } }).notes.length && ![pos([B({ ts: "2026-09-21T14:29:00" })], { target: 60000 }), pos([row(DONE), B({ ts: "2026-09-21T14:29:00" })], { target: 60000 })].some((x) => x.notes.length) && pos([row()], { orders: fill }).notes.length === 1);
  t("…字照設計稿", STR.zh["tr.err.stopsHeld"] === "先不下單，出場也不會送：讀不到停損紀錄，讀到就自動恢復。" && STR.en["tr.err.stopsHeld"] === "On hold, exits included: can’t read the stop-loss records. Orders resume once it can."); }
console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0);
