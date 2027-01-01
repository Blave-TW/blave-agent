// 平倉並解除沒做完的框:同一個標的的合約與現貨各一列、各寫各的結果。跑 trade.js 本尊(假 DOM),再拿同一組回報跟網頁的 pfUbFailRows 對。
// Run: BLAVE_WEB_DIR=/path/to/web node tests/check_shell_unbind_spot_row.js(沒有 web 樹時對照那段 SKIP)
const fs = require("fs"), path = require("path"), { world, T0 } = require("./_macct_world.js");
const STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")().zh;
let red = 0; const J = JSON.stringify;
const eq = (name, got, want) => { const good = J(got) === J(want); if (!good) red++; console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : "\n  " + J(got) + "\n  " + J(want))); };
const DONE = T0 / 1000 - 600, C = "ETHUSDT", S = "ETHUSDT@spot", un = (key, venue = "okx") => ({ key, venue, why: "no_fill" }), leg = (sym, v = 500) => ({ sym, v, lots: false });
const less = (key, unread) => ({ key, venue: "okx", side: "long", qty: 9, less: 2, unread });

const HELD = { closed: [], unclosed: [], unconfirmed: [], msg: "", reply: null, ok: false, started_at: DONE - 20, done_at: DONE };
const wait = (id, held) => ({ venues: [id], request_id: "u1", held, at: DONE - 25, ...(held ? { why: "unclosed" } : {}) });
// 框的每一列:[代號, 有沒有「現貨」小標, 多空, 值有沒有寫, 列尾]
const shape = (r) => { const has = (c) => r.kids[0].kids.find((k) => k.cls && k.cls.has(c)); return [r.kids[0]._t, !!has("mkt-tag"), (has("side") || {}).textContent || "", r.kids[1].textContent !== "", r.kids[2] ? r.kids[2].textContent : ""]; };
function box(lf, rows, o = {}) {
  const id = o.acct || "okx", res = { request_id: "u1", ...HELD, ...lf }, mark = wait(id, o.run !== true), halt = o.halt || { halted: true, at: DONE - 30 };
  const w = o.acct ? world({ a2: { unbind_after_close: mark, last_flatten: res, halt }, a3: { last_flatten: { ...res, request_id: "u9", closed: [], unclosed: [un("SOLUSDT@spot", "okx__a3")] } } })
    : world({ report: { trade_accounts: null, can_close_unbind: true, halt, config: { amounts: { a: 5 }, exchanges: { a: "okx" } }, venues: { okx: { credentials: true, pair: true, order: true, account: true } }, unbind_after_close: mark, last_flatten: res, ...o.report } });
  w.S.__t = (k, v) => { if (!(k in STR)) throw new Error("沒有這個 key: " + k); return STR[k].replace(/\{(\w+)\}/g, (m, n) => (v && n in v ? v[n] : m)); }; w.run("t = __S.__t;");
  if (rows) w.S.ub = { id, rid: "u1", rows, at: null, state: "run", sentAt: T0, ackAt: T0, lf: null, m: null, box: true, multi: !!o.acct };
  w.run("trUbTick")(); if (!rows || o.run) w.run("trUbShow")(w.S);
  const b = w.boxes.pop(); return { title: b.title, alt: b.alt || null, rows: b.lead ? b.lead.querySelectorAll(".cf-row").map(shape) : [] };
}
const see = (x) => [x.title, x.rows], one = "有 1 個部位沒平掉，還沒解除連接", two = "有 2 個部位沒平掉，還沒解除連接";

// 平倉的樣子:[名字, 機器的結果, 按下時的清單(只有合約), 標題, 列, 不跟網頁對的原因(同一個帳戶裡機器寫不出來的樣子)]
const CASES = [
  ["合約已平、現貨沒成交", { closed: [C], unclosed: [un(S)] }, [leg(C)], one, [[C, false, "多", true, "已平"], [C, true, "", false, "沒成交"]]],
  ["現貨已平、合約沒成交", { closed: [S], unclosed: [un(C)] }, [leg(C, -500)], one, [[C, false, "空", true, "沒成交"], [C, true, "", false, "已平"]]],
  ["兩個都沒成交:算兩個", { unclosed: [un(C), un(S)] }, [leg(C)], two, [[C, false, "多", true, "沒成交"], [C, true, "", false, "沒成交"]]],
  ["兩個都已平、別的沒成交", { closed: [C, S], unclosed: [un("BTCUSDT")] }, [leg(C), leg("BTCUSDT")], one, [[C, false, "多", true, "已平"], ["BTCUSDT", false, "多", true, "沒成交"], [C, true, "", false, "已平"]]],
  ["只有現貨:一列,不掛小標", { unclosed: [un(S)] }, [], one, [[C, false, "", false, "沒成交"]]],
  ["合約已平、現貨賣單結果不明", { closed: [C], unconfirmed: [S] }, [leg(C)], "平倉沒有完成，還沒解除連接", [[C, false, "多", true, "已平"], [C, true, "", false, STR["tr.ub.stUnconf"]]]],
  ["合約沒成交、現貨少賣:少賣的排前面", { closed: [S], unclosed: [un(C)], left: [less(S, false)] }, [leg(C)], one, [[C, true, "", false, "沒有全賣"], [C, false, "多", true, "沒成交"]]],
  ["同一個現貨又沒成交又少賣:一列,寫沒成交", { unclosed: [un(S)], left: [less(S, false)] }, [], one, [[C, false, "", false, "沒成交"]], "網頁多一列"],
  ["重開 app 後合約已經不在帳上:照樣兩列", { closed: [C], unclosed: [un(S)] }, null, one, [[C, true, "", false, "沒成交"], [C, false, "", false, "已平"]]],
  ["整家沒讀到(*):不列成一列、不算一個", { closed: [C], unclosed: [{ key: "*", venue: "okx", why: "unread" }, un(S)] }, [leg(C)], one, [[C, false, "多", true, "已平"], [C, true, "", false, "沒成交"]]],
  ["橫線寫法是同一個標的", { closed: ["ETH-USDT"], unclosed: [un("ETH-USDT@spot")] }, [leg(C)], one, [[C, false, "多", true, "已平"], [C, true, "", false, "沒成交"]], "網頁照機器的寫法印代號"],
];
for (const [name, lf, rows, title, want] of CASES) eq(name, see(box(lf, rows)), [title, want]);
{ const lf = { closed: [C], unclosed: [un(S, "okx__a2")] }, x = box(lf, [leg(C)], { acct: "okx__a2" });
  eq("多帳戶:讀那個帳戶自己的結果,一樣兩列;別的帳戶的不列", x.rows, CASES[0][4]);
  eq("…合約沒成交、現貨已平", box({ closed: [S], unclosed: [un(C, "okx__a2")] }, [leg(C, -500)], { acct: "okx__a2" }).rows, CASES[1][4]); }
eq("還在平的框:已平的現貨不接進來寫「平倉中」", box({ closed: [S] }, [leg(C)], { run: true }).rows, [[C, false, "多", true, STR["tr.ub.running"]]]);
eq("台指期:已平的合約代號對不上清單那列,不多一列", box({ closed: ["TMF"], unclosed: [un("MXF")] }, [{ sym: "TM2611", v: 1, lots: true }, { sym: "MXF", v: 1, lots: true }]).rows.map((r) => r[0]), ["TM2611", "MXF"]);
// 平倉後的暫停不在了,對帳器可能把平掉的合約開回來:「已平」留空,沒成交的照寫
{ const lf = { closed: [C], unclosed: [un(S)] }, blank = [[C, false, "多", true, ""], CASES[0][4][1]], start = { reconciler: { alive: true, heartbeat_at: DONE + 60 } };
  for (const [name, o] of [["啟動過", { halt: { halted: false }, report: start }], ["啟動過又暫停", { halt: { halted: true, at: DONE + 60 }, report: start }], ["休市被拒、機器自己解掉那次的暫停", { halt: { halted: false } }], ["多帳戶、那個帳戶啟動過", { acct: "okx__a2", halt: { halted: false } }]])
    eq(name + ":已平的那列不寫「已平」,沒成交的照寫", box(lf, [leg(C)], o).rows, blank);
  eq("平倉結果沒有做完的時間:不寫「已平」", box({ ...lf, done_at: null }, [leg(C)]).rows, blank); }
// 清單超過 6 列只畫 5 列:沒平掉的排前面
const L = ["AUSDT", "BUSDT", "DUSDT", "FUSDT", "GUSDT", "HUSDT"], done = L.map((k) => leg(k));
const LONG = [["六個已平、一個現貨沒成交", { closed: L, unclosed: [un(S)] }, done], ["少賣、沒成交、結果不明都有", { closed: L.slice(0, 4).concat("SOLUSDT@spot"), unclosed: [un("HUSDT")], unconfirmed: ["GUSDT"], left: [less("SOLUSDT@spot", false)] }, done]];
{ const at = (lf, rows) => box(lf, rows).rows.map((r) => r[0] + ":" + r[4]);
  eq("六個合約已平、一個現貨沒成交:沒成交的在最前面,不被收起來", at(LONG[0][1], done), [C + ":沒成交", ...L.slice(0, 4).map((k) => k + ":已平")]);
  eq("少賣、沒成交、結果不明依序在前,其餘照原本的順序", at(LONG[1][1], done), ["SOLUSDT:沒有全賣", "HUSDT:沒成交", "GUSDT:" + STR["tr.ub.stUnconf"], "AUSDT:已平", "BUSDT:已平"]);
  eq("剛好 6 列:順序不動", at({ closed: L.slice(0, 5), unclosed: [un(S)] }, done.slice(0, 5)), [...L.slice(0, 5).map((k) => k + ":已平"), C + ":沒成交"]); }

// 網頁:同一組回報跑 pfUbFailRows 與 pfReleaseList 本尊
const WEB = path.join(process.env.BLAVE_WEB_DIR || path.join(__dirname, "..", "..", "web"), "app", "main", "templates", "agent", "workspace.html");
if (!fs.existsSync(WEB)) console.log("SKIP  與網頁逐列對(需要 BLAVE_WEB_DIR 或 monorepo 版面)");
else {
  const web = fs.readFileSync(WEB, "utf8"), { El } = world({});
  const cut = (sig, end) => { const a = web.indexOf(sig); if (a < 0) throw new Error("網頁找不到 " + sig); return web.slice(a, web.indexOf(end, a) + end.length); };
  const fn = (n) => cut("        function " + n + "(", "\n        }\n"), con = (n, end) => cut("        const " + n + " = ", end);
  const T = { ubStUnconf: STR["tr.ub.stUnconf"], ubStNoFill: STR["tr.ub.stNoFill"], ubStDone: STR["tr.ub.stDone"], ubStManual: STR["tr.ub.stManual"], ubStSpotUnsold: STR["tr.ub.stUnsold"], ubStSpotLess: STR["tr.ub.stLess"], pfMktSpot: STR["tr.mkt.spot"], pfRelMore: STR["tr.relMore"], pfSideLong: "多", pfSideShort: "空" };
  const el = (tag, cls, text) => { const e = new El(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }, doc = { createDocumentFragment: () => new El("frag"), createTextNode: (x) => x };
  const draw = new Function("I18N", "el", "document", "lens", "pfData", [con("PF_ACCT_SCOPED_RE", ";\n"), con("PF_TWFUT_RE", ";\n"), con("CAPITAL_RESOLVED_PREFIX", "];\n"), con("TW_FUT_VENUES", "};\n"), con("TXF_SPECS", "};\n"), "const pfLensId = () => lens, paintVenueLots = (d, v) => { d.textContent = String(v); }, paintVenueMoney = paintVenueLots, pfRestartStopped = () => false, pfRestartUnconfirmed = () => false, pfAcctById = () => null;",
    ...["canonSym", "pfCanonKey", "capitalCanon", "twFutVenue", "twFutCanon", "pfAcctVenue", "pfUbSame", "pfUbLess", "stampMs", "pfUbStillPaused", "pfUbFailRows", "pfReleaseList"].map(fn), "return (v) => pfReleaseList(pfUbFailRows(v), null, { st: (l) => l.st || null });"].join("\n"));
  const webRows = (lf, rows, lens, halt) => draw(T, el, doc, lens || null, { halt: halt || { halted: true, at: DONE - 30 } })({ lf: { ...HELD, ...lf }, manual: [], legs: (rows || []).map((x) => ({ sym: x.sym, v: x.v, venue: "okx" })) }).querySelectorAll(".cf-row").filter((r) => !r.cls.has("rel-more")).map((r) => { const has = (c) => r.kids[0].kids.find((k) => k.cls.has(c)); return [has("mono").textContent, !!has("mkt-tag"), (has("buy") || has("sell") || {}).textContent || "", r.kids[1].textContent !== "", r.kids[2] ? r.kids[2].textContent : ""]; });
  for (const [name, lf, rows, , want, skip] of CASES) if (!skip) eq("網頁同一組:" + name, webRows(lf, rows), want);
  eq("網頁同一組:多帳戶", webRows({ closed: [S], unclosed: [un(C, "okx__a2")] }, [leg(C, -500)], "okx__a2"), CASES[1][4]);
  // 同一份回報兩邊各畫一次,逐列相同
  for (const [state, halt] of [["停著", { halted: true, at: DONE - 30 }], ["啟動過", { halted: false }], ["啟動過又暫停", { halted: true, at: DONE + 60 }]])
    for (const [name, lf, rows, , , skip] of [...CASES, ...LONG]) if (!skip) eq("兩邊逐列相同(" + state + "):" + name, box(lf, rows, { halt }).rows, webRows(lf, rows, null, halt));
}
console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
