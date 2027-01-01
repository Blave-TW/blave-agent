// 停在「部位對不上」時,平倉沒做成的列不叫人再按「暫停並關閉部位」(designer close-rows-review-2026-12-23 §1、§2)。
// 頁首說先核對;帳本仍算原本的口數,統一、永豐再按就會再送一張,平到的可能是用戶自己的部位(manager/reconciler._halt_words)。
// 報告是真的機器端產出(tests/fixtures/close_rows_mismatch.json),文字是真的字串表,逐字比設計師的表(tests/_close_unx.js)。
const fs = require("fs"), path = require("path"), vm = require("vm");
const read = (f) => fs.readFileSync(path.join(__dirname, f), "utf8");
const src = read("check_shell_stale_err.js"), trade = read("../shell/renderer/trade.js"), FIX = JSON.parse(read("fixtures/close_rows_mismatch.json")).rows, U = require("./_close_unx.js"), CR = require("./_close_rows.js");
U.B.zh.fubon = "富邦"; U.B.en.fubon = "Fubon";   // 富邦只有電腦版接得上;_close_unx.js 跟網頁同一份,名字加在這裡
let red = 0, n = 0; const t = (m, ok, d) => { n++; if (!ok) { console.log("FAIL  " + m + "\n      " + d); red++; } };
// 畫整張部位表的替身環境只有一份(check_shell_stale_err.js 的 paint):取它第一個檢查之前那段來用
const end = src.indexOf("\nconst ERR = {"); if (end < 0) throw new Error("paint 的邊界改了");
const H = {}; new Function("require", "__dirname", "process", "console", "H", src.slice(0, end).replace("  const ctx = {\n", "  const ctx = { SINOPAC_LOCAL_ON: true,\n") + "\nH.paint = paint;")(require, __dirname, process, console, H);
const box = {}; vm.createContext(box); vm.runInContext(read("../shell/renderer/strings.js").replace(/^const /gm, "var "), box);
const DICT = Object.values(box).find((v) => v && v.zh && v.en);
const KEYS = Object.keys(DICT.zh).sort((a, b) => b.length - a.length);
// paint 的 t() 回鍵名(與變數的 JSON):換成真的字
const said = (s) => { let out = "", x = String(s || ""); while (x) { const k = x.startsWith("tr.") && KEYS.find((y) => x.startsWith(y)); if (!k) { out += x[0]; x = x.slice(1); continue; }
  x = x.slice(k.length); const m = /^\{[^}]*\}/.exec(x); let v = DICT.zh[k]; if (m) { x = x.slice(m[0].length); for (const [a, b] of Object.entries(JSON.parse(m[0]))) v = v.split("{" + a + "}").join(DICT.zh[b] || b); } out += v; } return out; };
const HM = /^\d\d:\d\d/, twHm = (s) => new Date(s * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Taipei" });

// ① 真的字串、真的函式:每一種列 × 每一家 × here／other × 部位表／事件列 × zh／en
const a = trade.indexOf("function trUnxRows("), b = trade.indexOf("/* 「沒有 Blave 資料權限", a); if (a < 0 || b < 0) throw new Error("trUnx 那段的邊界改了");
const cutF = (name) => { const i = trade.indexOf("function " + name + "("); if (i < 0) throw new Error(name + " 不見了"); let j = trade.indexOf("\n", i); if (trade.slice(i, j).endsWith("}") || /\}\s*(\/\/.*)?$/.test(trade.slice(i, j))) return trade.slice(i, j) + "\n"; j = trade.indexOf("\n}", i); return trade.slice(i, j + 2) + "\n"; };
const cutC = (from, to) => { const i = trade.indexOf(from), j = trade.indexOf(to, i); if (i < 0 || j < 0) throw new Error(from + " 不見了"); return trade.slice(i, j); };
const build = (lang) => new Function("DICT", "LANG", "TR_CLOSE_STAR_RE", "CX_VENUES", "trOrderErrRaw", "trCloseDeferred", "trVenueLabel", "trEvLevel",
  "const t = (k, v) => { let s = DICT[LANG][k]; if (s === undefined) throw new Error('沒有這個字串 ' + k); for (const [a, b] of Object.entries(v || {})) s = s.split('{' + a + '}').join(b == null ? '' : String(b)); return s; };\n"
  + cutC("const TR_BROKER_KEY", "\n") + "\n" + cutC("const TR_CLOSE_CASE", "// epoch 秒") + cutF("trTwHm") + cutF("trCloseCase") + cutF("trCloseLapsed") + cutF("trCloseSome") + cutC("const trSent2 =", "\n") + "\n" + cutF("trCloseWaitSay") + cutF("trCloseCaseSay") + cutF("trCloseSoon") + cutF("trManualCloseKnown") + cutF("trHaltUnexplained") + cutF("trHaltPark")
  + cutC("const TR_ACCT_SCOPED_RE", "\n") + "\n" + cutF("trAcctVenue") + cutF("trReadVenue") + cutF("trVenueTpl") + cutF("trVenueFill") + trade.slice(a, b)
  + "const trEventText = (type, d, s, unx, ms) => { const out = (h, n, tip, code) => [h, n, 1, tip, code], trCloseActGone = () => GONE; const trEvPayloadOnly = 0;" + cutC('  if (type === "manual_close_required" || type === "close_unconfirmed") {', '  if (type === "downtime_paused")') + "return null; };\n"
  + "const trMs = () => 1; let GONE = false; trCloseRowGone = () => GONE; return { trUnxRows, trUnxMode, trUnxSay, trCloseRowText, trCloseRed, trEventText, gone: (x) => { GONE = x; } };")(DICT, lang, /^(?:\[order_reject:[a-z_]+\]\s*)?close-all(?: spot)?:/, { binance: 1 }, (x) => x, () => null, (v) => ({ binance: "Binance" }[v] || v), () => 1);
const halt = (...v) => ({ halt: { halted: true, unexplained: v.map((x, i) => ({ park_id: "p" + i, venue: x, symbol: "TMF" })) } });
for (const lang of ["zh", "en"]) {
  const F = build(lang), at = "15:11", before = (CR.AT - 60) * 1000, after = (CR.AT + 60) * 1000;
  for (const c of CR.ROWS.concat(CR.FUBON).filter((x) => x.level !== null)) {
    const e = c.row, v = e.exchange, k = c.kase || c.before, other = v === "capital" ? "president" : "capital", w = (m) => U.want(lang, k, m, v, at, "15:00");
    const plain = F.trCloseRowText(e, before).line, evPlain = F.trCloseRowText(e).head, lapses = U.lapses(k, e);
    t(lang + " " + c.id + " 沒有對不上:設計師的一般句", plain === (w("other") || plain) && (k === "identity") === (w("other") === null), plain);
    for (const [mode, rep] of [["here", halt(v)], ["other", halt(other)]]) {
      t(lang + " " + c.id + " 判成 " + mode, F.trUnxMode(rep, e) === mode, F.trUnxMode(rep, e));
      t(lang + " " + c.id + " " + mode + " 部位表", F.trCloseRowText(e, before, mode).line === (w(mode) || plain), F.trCloseRowText(e, before, mode).line);
      t(lang + " " + c.id + " " + mode + " 事件列", F.trCloseRowText(e, null, mode).head === (w(mode + "-ev") || evPlain) && (w(mode + "-ev") ? !F.trCloseRowText(e, null, mode).note : true), F.trCloseRowText(e, null, mode).head);
      t(lang + " " + c.id + " " + mode + " 過了時間", F.trCloseRowText(e, after, mode).line === (lapses ? U.want(lang, "fail", mode, v, at) : F.trCloseRowText(e, before, mode).line), F.trCloseRowText(e, after, mode).line);
    }
    t(lang + " " + c.id + " 過了時間、沒有對不上:請他到 app 平;還沒回報的不換", F.trCloseRowText(e, after).line === (lapses ? U.want(lang, "fail", "other", v) : plain), F.trCloseRowText(e, after).line);
    t(c.id + " 顏色", F.trCloseRed(e, before) === (U.RED.indexOf(k) >= 0) && (!lapses || F.trCloseRed(e, after)), k);
  }
  const star = (exchange) => ({ ts: CR.PRESSED, symbol: "*", exchange, error: "close-all: raw" }), L = (x, m) => F.trCloseRowText(star(x), 1, m).line;
  t(lang + " 整家沒平成", L("capital", "here") === U.want(lang, "fail", "here", "capital") && L("capital", "other") === U.want(lang, "fail", "other", "capital") && L("*", "here") === U.T[lang].failAny && L("", "here") === U.T[lang].failAny, [L("capital", "here"), L("capital", "other"), L("*", "here")].join(" | "));
  t(lang + " 整家沒平成、沒有對不上:認得的寫名字、認不得的寫交易所或券商、模擬帳戶沒有 app 可去", L("binance", "other") === U.N[lang].failBinance && L("binance") === U.N[lang].failBinance && L("*") === U.N[lang].failAny && L("paper") === U.N[lang].failPaper && L("paper__a2") === U.N[lang].failPaper,
    [L("binance", "other"), L("*"), L("paper"), L("paper__a2")].join(" | "));
  t(lang + " 整家沒平成的事件列只留前半句", F.trCloseRowText(star("capital"), null, "here").note === null && F.trCloseRowText(star("capital"), null, "here").head === U.want(lang, "fail", "here-ev", "capital"), "");
  t(lang + " 結果不明與已成交那兩句", DICT[lang]["tr.ov.evUnxUnconfirmed"] === U.T[lang].unconfirmed && DICT[lang]["tr.ov.evUnxFilled"] === U.T[lang].filled, "");
}
const F = build("zh"), E = (x) => ({ exchange: x });
t("整家沒平成:真帳戶紅、模擬灰", F.trCloseRed({ exchange: "capital", symbol: "*" }, 1) === true && F.trCloseRed({ exchange: "paper", symbol: "*" }, 1) === false && F.trCloseRed({ exchange: "paper__a2", symbol: "*" }, 1) === false, "");
// 台灣四家沒收到回覆的全部平倉(close_waits_short;統一可能同時帶 until):部位表頭 3 分鐘講先不要自己買賣,之後換回看過委託再平;事件列一直用前面那句(designer sinopac-entry-wait-copy §13.1)。替身的 trMs 回 1,所以送出 = 1
{ const row = (x, o) => ({ ts: CR.PRESSED, symbol: "TMF", symbols: "TMF", kind: "close_unconfirmed", reason: "no_report", exchange: x, close_waits_short: true, ...o }), L = (e, now, m) => F.trCloseRowText(e, now, m).line;
  const old = "永豐還沒回報平倉有沒有成交。到永豐 app 看過委託再平。", soon = "永豐還沒回報平倉有沒有成交。查到結果前（盤中約 2 分鐘）不要自己買賣這個標的，之後部位還在，再到永豐 app 平掉。", e = row("sinopac");
  t("永豐沒收到回覆的全部平倉:3 分鐘內叫他先不要自己買賣,滿 3 分鐘換回原句,事件列不換", L(e, 180000) === soon && L(e, 180000, "other") === soon && L(e, 180001) === old && L(e) === soon, [L(e, 180000), L(e, 180001), L(e)].join(" | "));
  for (const [x, n] of [["capital", "群益"], ["president", "統一"], ["sinopac", "永豐"], ["fubon", "富邦"]]) { const f = (s) => s.split("永豐").join(n), r = row(x, x === "president" ? { until: 140 } : {});
    t("…" + n + "也是同一句,帶 until 的不換成「平倉沒有完成」;解除連接之後查不出結果的(unsure)不說約 2 分鐘", L(r, 180000) === f(soon) && L(r, 180001) === f(old) && L(r) === f(soon) && [2, null].every((at) => L({ ...r, unsure: true }, at) === f(old)), [L(r, 180000), L(r, 180001), L(r), L({ ...r, unsure: true }, 2)].join(" | ")); }
  { const P = { part_filled: true }, some = "永豐平倉已成交一部分，其餘還沒回報。", got = [L({ ...e, ...P }, 2), L({ ...e, ...P }), L({ ...e, ...P }, 180001), L(row("sinopac", { ...P, close_waits_short: undefined }), 2), L({ ...e, ...P, unsure: true }, 2), L({ ...e, ...P }, 2, "here"), L({ ...e, ...P }, null, "here")];
    t("已成交幾口、其餘還沒回報(part_filled):每一格只換第一句;不是 true 照舊;查到其餘沒成交(still_open)就換別句", JSON.stringify(got) === JSON.stringify([soon, soon, old, old, old].map((s) => s.replace("永豐還沒回報平倉有沒有成交。", some)).concat([some + "先到永豐核對。", some]))
      && [1, "true", false].every((v) => L({ ...e, part_filled: v }, 2) === soon) && !/還沒回報/.test(L({ ...e, ...P, still_open: true }, 2)), got.join(" | ")); }
  t("…沒帶記號的、開盤前的、帳戶對不上的照舊;查到沒成交就講沒成交", L(row("sinopac", { close_waits_short: undefined }), 2) === old && !/2 分鐘/.test(L(row("sinopac", { reason: "wait_open", open: CR.OPEN, until: CR.AT }), 2)) && L(e, 2, "here") === U.want("zh", "no_report", "here", "sinopac", "15:11")
    && !/2 分鐘/.test(L({ ...e, still_open: true }, 2)), [L(e, 2, "here"), L({ ...e, still_open: true }, 2)].join(" | ")); }
// ② 範圍(單帳戶、整台、只停一個帳戶)。帳戶自己的 unexplained 是照同一個形狀手寫的(blave-agent 5d17db0e 的 _account_halt)
t("沒有對不上、沒在暫停 → 照舊", F.trUnxMode({ halt: { halted: true } }, E("capital")) === null && F.trUnxMode({ halt: { halted: false, unexplained: halt("capital").halt.unexplained } }, E("capital")) === null, "");
t("有一筆認不出是哪一家 → 每一家都用對不上那張表", F.trUnxMode(halt("sinopac", undefined), E("capital")) === "here" && F.trUnxMode(halt("newbroker"), E("capital")) === "here", "");
const ACC = (m) => ({ halt: { halted: m }, trade_accounts: [{ id: "sinopac", halt: { halted: false } }, { id: "sinopac__a2", halt: { halted: true, unexplained: halt("sinopac").halt.unexplained } }, { id: "capital", halt: { halted: true } }] });
t("只停一個帳戶:只換它的列", F.trUnxMode(ACC(false), { exchange: "sinopac", account: "sinopac__a2" }) === "here" && F.trUnxMode(ACC(false), { exchange: "sinopac" }) === null && F.trUnxMode(ACC(false), E("capital")) === null, "");
t("整台停著:所有帳戶都換", F.trUnxMode(ACC(true), { exchange: "sinopac" }) === "here" && F.trUnxMode(ACC(true), E("capital")) === "other", "");
t("對不上的是富邦:別家照一般句", F.trUnxMode(halt("fubon"), E("sinopac")) === "other" && F.trUnxMode(halt("sinopac"), E("fubon")) === "other" && F.trUnxMode(halt("fubon"), E("fubon")) === "here", "");
const lens = (id, m) => Object.assign(ACC(m), { __acct: id, __mhalt: m, halt: m ? { halted: true } : ACC(m).trade_accounts.find((x) => x.id === id).halt });
t("看著一個帳戶(視圖把 halt 換成它自己的):同一個答案", F.trUnxMode(lens("sinopac__a2", false), E("sinopac")) === "here" && F.trUnxMode(lens("capital", false), E("capital")) === null && F.trUnxMode(lens("capital", true), E("capital")) === "other", "");
t("判斷只有一份:部位表、兩處事件列都走 trUnxMode;能不能請他自己平(trStillOpenAsk、trUnxApart)走 trUnxOwn", (trade.match(/(?<!function )trUnxMode\(r, /g) || []).length === 4 && ["trStillOpenAsk", "trUnxApart"].every((n) => /!trUnxOwn\(r, e\)/.test(cutF(n))), "");
t("對不上晚到也要重畫:部位表的指紋帶 trUnxMode、總覽的指紋帶各帳戶的 unexplained", /trCloseLapsed\(e, now\), trCloseSoon\(e, now\), trUnxMode\(r, e\), trCloseRowGone\(e\), trHaltedNow\(r, e\), trQuotaOut\(e, errs, now\)\]/.test(cutF("trPaintPos")) && /stamps, errs\.map\(\(e\) => trUnxOwn\(r, e\)\)/.test(cutF("trPaintPos")) && /r\.halt, \(r\.trade_accounts \|\| \[\]\)\.map\(\(a\) => trHaltUnexplained/.test(cutF("trPaintOver")), "");

// ③ 真的報告畫整張部位表:字、顏色、時間
const show = (r, now, h) => H.paint({ ...r.report, halt: h || r.report.halt }, { now, ov: { ui: [], uiAt: 1 } });   // 事件載到了、沒有啟動過:機器自己停住的那種 halt.at 比列晚,要看事件才知道一直停著
{ const r = FIX.find((x) => !x.report.halt.park_mismatch), ts = "2027-01-14T01:00:00.000000", at = Date.parse(ts.slice(0, 23) + "Z"), one = (now, o) => show({ report: { ...r.report, order_errors: [{ ts, symbol: "TMF", symbols: "TMF", kind: "close_unconfirmed", reason: "no_report", exchange: r.venue, park_id: "p", error: "close-all: x", close_waits_short: true, ...o }] } }, now, { halted: true }).notes.join("|");
  const has = (s) => /evUnxNoReport.*tr\.ov\.evCloseWaitTrade/.test(s), old = (s) => /evCloseNoReport/.test(s), a = one(at + 60000), b = one(at + 181000);
  t("整張部位表、機器寫的時間(UTC,不帶時區):一分鐘時寫先不要自己買賣,滿 3 分鐘換回原句;停住過、結果不明的不說部位還在", has(a) && !old(a) && old(b) && !has(b) && old(one(at + 9e5, { unsure: true })) && !/CloseAllOpen/.test(one(at + 9e5, { unsure: true })), [a, b].join(" || ")); }
// 整張部位表:查到沒成交、對不上帳的是別的帳戶 → 部位還在、請他去平;是它自己 → 先核對
{ const r = FIX.find((x) => !x.report.halt.park_mismatch), ts = "2027-01-14T01:00:00.000000", at = Date.parse(ts.slice(0, 23) + "Z"), see = (id) => show({ report: { ...r.report, trade_accounts: [r.venue, r.venue + "__a2"].map((x) => ({ id: x, venue: r.venue, bound: true, halt: x === id ? { halted: true, unexplained: [{ park_id: "z", venue: r.venue, symbol: "X" }] } : { halted: false } })), order_errors: [{ ts, symbol: "TMF", symbols: "TMF", kind: "close_unconfirmed", reason: "no_report", exchange: r.venue, park_id: "p", error: "close-all: x", still_open: true, still_open_at: at + 90000 }] } }, at + 181000, { halted: true }).notes.join("|");
  const a = see(r.venue + "__a2"), b = see(r.venue);
  t("整張部位表、查到沒成交:對不上的是別的帳戶請他去平,是它自己照舊先核對", /evUnconfirmedReleasedCloseAllOpen/.test(a) && !/evUnx|CloseAllNone/.test(a) && /evUnxNoReport.*evUnxCheck/.test(b) && !/CloseAll(None|Open)/.test(b), [a, b].join(" || ")); }
// 永豐當天查帳戶查滿、等結果的平倉(kind close_quota_out):台北當天整句紅字、取代同一筆的「結果不明」;過 0 點、查到結果就換回去;欄位不齊照舊當下單失敗
{ const r = FIX.find((x) => !x.report.halt.park_mismatch && x.venue === "sinopac"), at = Date.parse("2027-01-14T01:00:00Z"), Q = { ts: "2027-01-14T01:00:00.000000", symbol: "TMF", kind: "close_quota_out", exchange: "sinopac", lots: 2, park_id: "p", error: "RAW" }, UN = { ts: "2027-01-14T00:59:00.000000", symbol: "TMF", kind: "order_unconfirmed", exchange: "sinopac", close_waits: true, park_id: "p", error: "RAW2" };
  const see = (rows, now, h) => show({ report: { ...r.report, config: { ...r.report.config, amounts: { s: 0 } }, order_errors: rows } }, now, h || { halted: true }), one = (rows, now) => see(rows, now).notes, SAY = "tr.ov.evCloseQuotaOutNote" + JSON.stringify({ broker: "tr.ov.brokerSinopac" }), MID = Date.parse("2027-01-14T16:00:00Z");
  const a = [[UN, Q], [Q, UN]].map((x) => see(x, at + 60000)), run = see([UN, Q], at + 60000, { halted: false });
  t("查滿的平倉:整句紅字、一筆一句、不問 agent;停著(整台、只有那個帳戶)少「0 點後會再送」那句", a.concat(run).every((x, i) => x.notes.length === 1 && x.red === x.notes[0] && x.red.replace(HM, "") === (i < 2 ? SAY.replace("Note", "NoteOff") : SAY) && HM.test(x.red)), JSON.stringify(a.concat(run)));
  { const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), AG = "tm.evCloseQuotaOutAgain", K = "tr.ov.evCloseQuotaOutNote";
    t("…停著那句 = 原句去掉最後一句,沒有別的字", ["zh", "en"].every((l) => S[l][K] === S[l][K + "Off"] + (l === "zh" ? "" : " ") + S[l][AG]), ""); }
  t("…台北 0 點前一刻還在,0 點換回「結果不明」", one([UN, Q], MID - 1)[0].includes("QuotaOut") && one([UN, Q], MID).length === 1 && !one([UN, Q], MID)[0].includes("QuotaOut"), JSON.stringify([one([UN, Q], MID - 1), one([UN, Q], MID)]));
  t("…同一筆查到結果就不寫;別筆、別的帳戶查到的不算", [{ released: true, filled: true }, { still_open: true }].every((o) => !one([{ ...UN, ...o }, Q], at + 60000).some((x) => x.includes("QuotaOut"))) && !one([{ ...Q, released: true }], at + 60000).length
    && [{ park_id: "q" }, { account: "sinopac__a2" }].every((o) => one([{ ...UN, released: true, ...o }, Q], at + 60000).some((x) => x.includes("QuotaOut"))), "");
  t("…欄位不齊、別家帶這個 kind 的照舊是下單失敗", [{ lots: 0 }, { lots: "2" }, { exchange: "president" }].every((o) => { const x = one([{ ...Q, ...o }], at + 60000); return x.length === 1 && /RAW/.test(x[0]) && !x[0].includes("QuotaOut"); }), JSON.stringify(one([{ ...Q, lots: 0 }], at + 60000))); }
const text = (r, p) => said(p.past || p.red).replace(HM, "").replace(/ ?\{venue\}(?: (?!app))?/g, U.B.zh[r.venue]);   // paint 的 t() 不填值;真的填法在 ① 比過
// 同一家同時有「等開盤」列與整家沒平成的 * 列(manager/flatten:舊的 * 列還掛著,或送出後那個帳戶逾時):單還在排,不可以有一句直接叫他去平
{ const base = FIX.find((r) => !r.report.halt.park_mismatch).report, calm = { halted: true }, zh = build("zh"), ms = (s) => new Date(s * 1000).toISOString().replace("Z", "000");
  for (const c of CR.ROWS.filter((x) => /^A( |$)/.test(x.id))) { const v = c.row.exchange, star = { symbol: "*", exchange: v, error: "close-all: raw" };
    for (const [when, now] of [["還沒到", CR.AT - 60], ["過了", CR.AT + 60]]) for (const [m, h] of [["", calm], ["對不上 ", halt(v).halt], ["別家對不上 ", halt(v === "capital" ? "president" : "capital").halt]]) {
      const rows = [{ ...star, ts: ms(CR.OPEN - 900) }, c.row], notes = show({ report: { ...base, order_errors: rows } }, now * 1000, h).notes.map(said).filter((x) => /平倉單|平倉沒有完成/.test(x));
      const lines = rows.map((e) => zh.trCloseRowText(e, now * 1000, zh.trUnxMode({ halt: h }, e)).line);
      t(c.id + " 與 * 列並存 " + m + when + ":部位表兩句都在、沒有一句沒帶「看過委託」就叫人平", notes.length === 2 && !notes.concat(lines).some(U.bareClose), notes.concat(lines).join("\n      ")); } }
  t("抓得到沒帶「看過委託」的句子", U.bareClose("到統一 app 平掉。") && U.bareClose("Close them in President’s app.") && !U.bareClose(U.N.zh.wait_open) && !U.bareClose(U.N.en.wait_open), ""); }
let hit = 0;
for (const r of FIX) {
  const e = r.report.order_errors[r.report.order_errors.length - 1], made = Date.parse(e.ts + "Z"), pm = r.report.halt.park_mismatch, rows = r.report.halt.unexplained || (pm ? [pm] : []), calm = { ...r.report.halt }; delete calm.unexplained; delete calm.park_mismatch;
  for (const [when, now] of [["還沒到", made + 30000], ["過了", ((e.until || made / 1000 + 600) + 60) * 1000]]) {
    const k = F_case(e), past = when === "過了" && U.lapses(k, e), p0 = show(r, now, calm), p = show(r, now), s = text(r, p);
    if (!rows.length) { t(r.id + " " + when + ":沒有對不上 → 照舊", s === text(r, p0), s); continue; }
    hit++;
    const w = past ? U.want("zh", "fail", "here", r.venue) : U.want("zh", k, "here", r.venue, twHm(e.until), twHm(e.open)) || text(r, p0);
    t(r.id + " " + when + ":整句", s === w, s + "\n      要 " + w);
    t(r.id + " " + when + ":不叫人再按", !/再按[^。]*「暫停並關閉部位」/.test(s), s);
    const wantRed = past || U.RED.indexOf(k) >= 0;
    t(r.id + " " + when + ":顏色 " + (wantRed ? "紅" : "灰") + "、時間都留著", (wantRed ? !!p.red && !p.past : !!p.past && !p.red) && HM.test(p.red || p.past), JSON.stringify([p.red, p.past]).slice(0, 160));
    const vo = r.venue === "capital" ? "sinopac" : "capital", q = show(r, now, pm ? { ...r.report.halt, park_mismatch: { ...pm, venue: vo } } : { ...r.report.halt, unexplained: rows.map((u) => ({ ...u, venue: vo })) }), so = text(r, q);
    t(r.id + " " + when + ":對不上的是別家", so === text(r, p0) && so === (past ? U.want("zh", "fail", "other", r.venue) : U.want("zh", k, "other", r.venue, twHm(e.until), twHm(e.open)) || so), so);
  }
}
function F_case(e) { return new Function(cutF("trTwHm") + cutF("trCloseCase") + "return trCloseCase;")()(e.kind, e) || e.reason; }
// ④ 帳戶(§3):同一家兩個帳戶不是同一則;沒帶帳戶的事件對回原本那個帳戶
{ const S = new Function(cutC("const TR_CLOSE_CASE", "// epoch 秒") + cutF("trTwHm") + cutF("trCloseCase") + cutF("trManualCloseSame") + cutC("const TR_ACCT_SCOPED_RE", "\n") + "\n" + cutF("trAcctVenue") + cutC("const TR_BOOK_KIND", "\n") + "\n" + cutC("const TR_SHORT_HEAD", "\n") + "\n" + cutC("const TR_EV_ACCT_TYPES", "\n") + "\n" + cutF("trEvLegacyAcct")
    + "const trEvPayload = (ev) => ev.data, trMs = (x) => Date.parse(x + 'Z'), trAcctList = (r) => r.list; return { trManualCloseSame, trEvLegacyAcct };")();
  const row = CR.ROWS.find((r) => r.id === "C2 sinopac").row, ev = (o) => ({ type: row.kind, ts: Date.parse(CR.PRESSED + "Z") / 1000, data: { ...row, ...o } }), same = (x, y) => S.trManualCloseSame(ev(x), { ...row, ...y });
  { const at = (sec, r) => ({ type: r.kind, ts: Date.parse(CR.PRESSED + "Z") / 1000 + sec, data: r }), lag = CR.ROWS.find((x) => x.id === "D2 capital").row;
    t("盤中送出去的每按一次一則:一分鐘前那則不算同一件,那一列照留;沒送單的照舊看台北日", S.trManualCloseSame(at(0, row), row) && !S.trManualCloseSame(at(-60, row), row) && S.trManualCloseSame(at(-60, lag), lag)); }
  t("trManualCloseSame 比帳戶;沒帶的就是原本那個", same({}, {}) && same({}, { account: "sinopac" }) && same({ account: "sinopac" }, {}) && same({ account: "sinopac__a2" }, { account: "sinopac__a2" }) && !same({ account: "sinopac__a2" }, {}) && !same({}, { account: "sinopac__a2" }), "");
  const L = (ids, d, type) => S.trEvLegacyAcct({ list: ids.map((id) => ({ id })) }, d, type), two = ["sinopac", "sinopac__a2", "capital"];
  t("右欄:沒帶帳戶的寫原本那個帳戶;同一家有兩個帳戶時,不帶帳戶的那幾型說不準、不寫;整台的(*、沒有交易所)不寫",
    L(["sinopac", "capital"], { exchange: "capital" }, "tw_entry_hold") === "capital" && L(two, { exchange: "sinopac" }, "close_unconfirmed") === "sinopac" && L(two, { exchange: "sinopac" }, "tw_entry_hold") === ""
    && L(two, { exchange: "*" }, "order_error") === "" && L(two, {}, "halt") === "" && L(["sinopac__a2"], { exchange: "sinopac" }, "order_error") === "", ""); }
// ③ 叫人按「暫停並關閉部位」的事件字串,同一則一定要叫他先看委託(停住時沒有那顆鈕);過期的那幾列見 ⑤。
//    只有平倉沒確認那一句例外(designer topbar-running §14.3、§19):定稿就是請他再按,有帳戶對不上時換成別句,見 ⑦
{ const LOOK = { zh: "看過委託", en: "Check your orders in your exchange or broker app" };
  const bad = (D) => ["zh", "en"].flatMap((lang) => { const q = lang === "zh" ? "「" + D.zh["tr.stopFlat"] + "」" : "“" + D.en["tr.stopFlat"] + "”";
    return Object.keys(D[lang]).filter((k) => /^(tr\.ov\.ev|tm\.)/.test(k) && D[lang][k].includes(q) && !D[lang][k].includes(LOOK[lang]) && k !== "tr.ov.evCloseUnsureNote").map((k) => lang + " " + k); });
  t("事件字串叫人按「暫停並關閉部位」時,同一則一定叫他先看委託", !bad(DICT).length, bad(DICT).join(" | "));
  for (const [lang, tell] of [["zh", "還要平倉，就再按一次「暫停並關閉部位」。"], ["en", "Press “Pause and Close Positions” again."]])
    t("反例 " + lang + ":沒叫他看委託就叫人按 → 紅", bad({ ...DICT, [lang]: { ...DICT[lang], "tr.ov.evAnyOther": tell } }).length === 1, "");
}
const LATE = [];
// ⑦ 整台的平倉沒確認、沒送到,而且有帳戶對不上(A 停著對不上、B 還在跑、整台沒停;designer topbar-running §19):不叫他再按平倉
{ const NOW = 1793926800, A = { id: "sinopac", halt: { halted: true, park_mismatch: { venue: "sinopac", symbol: "TMF", park_id: "p" } } }, A2 = { id: "sinopac", halt: { halted: true, unexplained: [{ park_id: "p" }] } }, B = { id: "okx", halt: { halted: false } }, OK = { id: "capital", halt: { halted: true } };
  const REP = (...accts) => ({ halt: { halted: false }, trade_accounts: accts });
  const F = (lang, env, rep, o) => new Function("DICT", "LANG", "TR", "const t = (k) => { const s = DICT[LANG][k]; if (s === undefined) throw new Error('沒有這個字串 ' + k); return s; }, trAcctNameClean = (x) => x, trMs = () => null, envCloudKind = (st) => st.kind, trEvPayload = (ev) => ev.data;\n"
    + cutC("const TR_ACCT_SCOPED_RE", "\n") + "\n" + cutC("const TR_ACCT_ID_RE", "\n") + "\n" + ["trAcctVenue", "trAcctSeq", "trAcctFillNames", "trMulti", "trAcctList", "trAllAcctsPaused", "trHaltUnexplained", "trAnyUnx", "trHaltPark", "trDeaf", "trWholeSt", "trWholeReport", "trStopCut", "trStopUnx"].map(cutF).join("")
    + cutC("const TR_EXP_CMD", "function trExpired(") + cutF("trExpired") + cutC("const trExpiredAccts", "\n") + "\n" + cutF("trRestartStopped") + cutF("trExpiredScope") + cutF("trExpiredPaused") + cutF("trCloseAgain") + cutF("trUnsureNote")
    + "return { note: (d, type) => trUnsureNote(type || 'close_all_unsure', d || {}, " + NOW * 1000 + "), say: trStopUnx };")(DICT, lang, { env, st: { report: rep, kind: (o && o.kind) || "running" }, ov: { ui: (o && o.ui) || [] } });
  // 之後啟動過:整台的平倉,任何一個帳戶啟動過就只留標題;帳戶自己的只看自己(和整台的)。整台的暫停照舊只看整台啟動
  { const bad = [], go = (type, account, at) => [{ type, ts: NOW + (at || 60), data: account ? { account } : {} }];
    for (const env of ["cloud", "local"]) for (const rep of [REP(OK, B), REP(A, B)]) for (const type of ["resume", "resume_wait"]) for (const [d, by, gone] of [[{}, null, true], [{}, "okx", true], [{}, "capital", true], [{ account: "okx" }, "okx", true], [{ account: "okx" }, null, true], [{ account: "okx" }, "capital", false]]) {
      const got = F("zh", env, rep, { ui: go(type, by) }).note(d); if (gone ? got !== null : !got) bad.push([env, type, d, by, got]);
      if (F("zh", env, rep, { ui: go(type, by, -60) }).note(d) === null) bad.push([env, type, d, by, "這列之前的也算了"]); }
    if (F("zh", "cloud", REP(OK, B), { ui: go("resume", "okx") }).note({}, "halt_unsure") === null) bad.push("整台的暫停也收了");
    t("⑦ 平倉沒確認:之後任何一個帳戶啟動過,整台那則只留標題;帳戶自己那則只看自己", !bad.length, JSON.stringify(bad.slice(0, 4))); }
  const off = [];
  for (const lang of ["zh", "en"]) { const D = DICT[lang], q = lang === "zh" ? "「" + D["tr.stopFlat"] + "」" : D["tr.stopFlat"], K = (s) => D["tr.ov.evCloseUnsure" + s], P = D["tr.ov.evExpPausedNote"], DEAF = { command_listener: { alive: false } };
    const note = (rep, d, o) => F(lang, "cloud", rep, o).note(d), is = (what, got, want) => { if (got !== want) off.push([lang, what, got]); };
    for (const a of [A, A2]) { is("對不上", note(REP(a, B)), K("Unx")); is("對不上又斷線", note({ ...REP(a, B), ...DEAF }), K("Unx")); is("對不上又停機", note(REP(a, B), {}, { kind: "stopped" }), K("Off")); is("每個帳戶都停著", note(REP(a, OK)), P);
      is("只有另一個帳戶的", note(REP(a, B), { account: "okx" }), K("Note")); is("它自己的", note(REP(a, B), { account: "sinopac" }), P); }
    is("對上了", note(REP(OK, B)), K("Note")); is("斷線", note({ ...REP(OK, B), ...DEAF }), K("Deaf")); is("一個帳戶、斷線", note({ ...REP(OK, B), ...DEAF }, { account: "okx" }), K("Deaf")); is("停機", note(REP(OK, B), { account: "okx" }, { kind: "stopped" }), K("Off")); is("舊機器", note({ halt: { halted: false } }), K("Note"));
    // 原句一定寫撤銷金鑰:換掉的那句沒寫,靠它補
    for (const k of ["tr.cloud.cmdNotDelivered", "tr.cmdNotDelivered"]) if (!(lang === "zh" ? /撤銷.*金鑰/ : /revoke .*key/).test(D[k]) || D[k + "Unx"].includes(q) || !D[k + "Unx"].includes(D["tr.stop"])) off.push([lang, k]);
    if (K("Unx").includes(q) || !K("Note").includes(q)) off.push([lang, "對不上那句還叫人按平倉"]);
    // 頁首「沒送到,還在交易。再按一次」
    for (const env of ["cloud", "local"]) { const k = env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered", say = (rep, p, x) => F(lang, env, rep).say(p, x || D[k]), all = { cmd: "close_all" };
      is(env + " 整台平倉沒送到", say(REP(A, B), all), D[k + "Unx"]); is(env + " 對上了", say(REP(OK, B), all), D[k]); is(env + " 按的是暫停", say(REP(A, B), { cmd: "halt" }), D[k]); is(env + " 只平一個帳戶", say(REP(A, B), { cmd: "close_all", acct: "okx" }), D[k]);
      is(env + " 沒按過", say(REP(A, B), null), D[k]); is(env + " 別的句子", say(REP(A, B), all, "x"), "x"); } }
  t("⑦ 有帳戶對不上、斷線、停機:事件列與頁首不叫人再按整台的平倉;按暫停、只平一個帳戶、對上了、舊機器照舊", !off.length, JSON.stringify(off.slice(0, 4)));
  // 整台的平倉被限速(§19.9):畫的、念的都換,存著的是原句;之後暫停也沒送到就寫「沒送到」,不再叫他等一下再按
  const soon = (lang, rep, press) => new Function("DICT", "LANG", "TR", "press", "const t = (k) => { const s = DICT[LANG][k]; if (s === undefined) throw new Error('沒有這個字串 ' + k); return s; }, heard = [], srSay = (x) => heard.push(x), trAlertShow = () => {}, trPaintHead = () => {}, setTimeout = () => {}, ENV = { cur: 'cloud' }, TR_BAGS = { cloud: TR }, trStopSay = (p, x) => x;\n"
    + cutC("const TR_ACCT_SCOPED_RE", "\n") + "\n" + cutC("const TR_ACCT_ID_RE", "\n") + "\n" + cutC("const TR_STILL_UNX", "\n") + "\n" + ["trAcctVenue", "trAcctSeq", "trAcctFillNames", "trMulti", "trAcctList", "trHaltUnexplained", "trAnyUnx", "trHaltPark", "trWholeSt", "trWholeReport", "trStopText", "trStopUnx", "trSureIs", "trStartOpen", "trHaltNot", "trAlert"].map(cutF).join("") + "\nfunction trWholeInParts() { return null; } function trWholeInSay() { return ''; }\n"   /* 點名那句在 check_shell_macct_pending 驗 */
    + "const now = () => [TR.alertText, trStopText(TR.alertPress, TR.alertText, null), heard[heard.length - 1]]; trAlert(t('tr.cloud.tooSoonStop'), 'halted', TR, '', press); const a = now(); trHaltNot(TR, { cmd: 'halt', want: 'halted', at: 200 }); return [a, now()];")(DICT, lang, { env: "cloud", st: { report: rep } }, Object.assign({ want: "halted", at: 100 }, press));
  const bad9 = [];
  for (const lang of ["zh", "en"]) { const D = DICT[lang], RAW = D["tr.cloud.tooSoonStop"], NEW = D["tr.cloud.tooSoonStopUnx"], NOT = D["tr.cloud.cmdNotDelivered"], is = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) bad9.push([lang, what, got]); };
    is("字", [!!NEW && NEW.includes(D["tr.stop"]), !!NEW && NEW.includes(lang === "zh" ? "「" + D["tr.stopFlat"] + "」" : D["tr.stopFlat"])], [true, false]); if (!NEW) continue;
    for (const a of [A, A2]) is("整台平倉、對不上,接著暫停也沒送到", soon(lang, REP(a, B), { cmd: "close_all" }), [[RAW, NEW, NEW], [RAW, NOT, NOT]]);
    is("按的是暫停", soon(lang, REP(A, B), { cmd: "halt" }), [[RAW, RAW, RAW], [RAW, RAW, RAW]]);
    is("只平一個帳戶", soon(lang, REP(A, B), { cmd: "close_all", acct: "okx" }), [[RAW, RAW, RAW], [RAW, RAW, RAW]]);
    is("對得上", soon(lang, REP(OK, B), { cmd: "close_all" }), [[RAW, RAW, RAW], [RAW, RAW, RAW]]); }
  t("⑦ 整台的平倉被限速、有帳戶對不上:不叫他等一下再按平倉;暫停也沒送到時照實寫;按暫停、只平一個帳戶、對得上照舊", !bad9.length, JSON.stringify(bad9.slice(0, 4))); }
// ⑤ 主機離線、過期沒做的平倉(designer 028-identity-guard-strings §10):一律先看委託;之後處理過就只留標題
{ const PAUSED = { zh: "下單已暫停，Blave 不會平。到交易所或券商 app 看過委託再平。", en: "Check your orders in your exchange or broker app before closing there." }, MS = 1793926800000, CA = "close_all", CU = "close_then_unbind";
  const row = (D, lang, rep, d, ui, late) => new Function("DICT", "LANG", "TR", "d", "ms", "const t = (k, v) => { let s = DICT[LANG][k]; if (s === undefined) throw new Error('沒有這個字串 ' + k); for (const [a, b] of Object.entries(v || {})) s = s.split('{' + a + '}').join(String(b)); return s; };\n"
    + "const type = 'command_expired', out = (h, n, tip) => ({ head: h, note: n || '', tip }), trReport = () => TR.st.report, trWholeReport = trReport, trMulti = (r) => !!r.trade_accounts, trAcctList = (r) => r.trade_accounts || [], trMs = (x) => (x ? Date.parse(x) : null);\n"
    + cutC("const TR_EXP_CMD", "function trExpired(") + cutF("trExpired") + cutC("const trExpiredAccts", "\n") + "\n" + cutF("trRestartStopped") + cutF("trExpiredScope") + cutF("trExpiredPaused") + cutC("const TR_EXP_SETTLE_MS", "\n") + "\n" + cutF("trExpiredDone") + cutF("trCloseAgain") + cutF("trExpiredNote") + cutF("trAcctNameClean")
    + cutC("const TR_CLOSE_ALL_REASON", "\n") + "\n" + cutF("trHaltCloses") + cutF("trHaltNow") + cutF("trHaltIsNow") + cutC('  if (type === "command_expired") {\n', "  // 有錢從 Hyperliquid"))(D, lang, { env: "cloud", st: { report: rep, cloud: { reported_at: MS / 1000 + (late == null ? 600 : late) } }, ov: { ui: ui || [] } }, d, MS);
  const REP = (whole, ...off) => ({ halt: { halted: whole }, trade_accounts: ["okx", "okx__a2"].map((id) => ({ id, halt: { halted: off.includes(id) } })) }), RUN = REP(false, "okx__a2"), ALL = REP(true, "okx__a2"), GO = REP(false), OFF = REP(true);
  const cases = (D) => { const bad = [];
    for (const lang of ["zh", "en"]) for (const rep of [RUN, ALL]) for (const account of [undefined, "okx", "okx__a2"]) {
      for (const commands of [[CA], [CA, "amounts"], [CA, CU], [CU, CA]]) { const r = row(D, lang, rep, { commands, account }, [], 60); if (!r.note.includes(PAUSED[lang]) || r.note.includes(D[lang]["tr.stopFlat"]) || U.bareClose(r.note)) bad.push(r.note); }
      const r = row(D, lang, rep, { commands: [CU], account }), idle = rep === RUN && account !== "okx__a2", said = /沒暫停下單|isn’t paused/.test(r.note);
      if (U.bareClose(r.note) || !/看過委託|Check your orders/.test(r.note) || said !== idle) bad.push(r.note); }
    return bad; };
  t("暫停並關閉部位過期:不看現在有沒有暫停,都說已暫停、看過委託再平,兩種平倉一起過期(兩種順序)也是;平倉並解除先看委託,只有現在沒停才說沒有暫停", !cases(DICT).length, cases(DICT).join(" | "));
  for (const [k, from, to] of [["evExpPausedNote", "看過委託再平", "平掉"], ["evExpUnbindNote", "先到交易所或券商 app 看過委託，再", ""], ["evExpUnbindPausedNote", "部位可能還在", "部位可能還在，也沒暫停下單"]])
    t("反例 " + k + " → 紅", DICT.zh["tr.ov." + k].includes(from) && cases({ ...DICT, zh: { ...DICT.zh, ["tr.ov." + k]: DICT.zh["tr.ov." + k].replace(from, to) } }).length > 0, "");
  const at = (type, data, sec) => ({ type, ts: MS / 1000 + (sec == null ? 60 : sec), data: data || {} }), note = (d, ui, rep, late) => row(DICT, "zh", rep || OFF, d, ui, late).note, one = { commands: [CA], account: "okx" }, all = { commands: [CA] }, unbind = { commands: [CU], account: "okx" };
  // ① 之後同一個範圍又平過、又過期、解除連接。停著也一樣(OFF)
  const DONE = [["又平過一次", "halt", { closing: true }], ["又過期一次", "command_expired", { commands: [CA] }], ["解除連接", "venue_disconnected", { venue: "okx" }]];
  for (const [n, type, data] of DONE) { const mk = (account) => [at(type, { ...data, ...(account ? { account } : {}) })];
    t("之後" + n + ":蓋得住這列(同一個帳戶,或整台的)→ 只留標題,原因提示照留", [one, unbind].every((d) => !note(d, mk("okx")) && !note(d, mk())) && !note(all, mk()) && row(DICT, "zh", OFF, one, mk()).tip === DICT.zh["tr.ov.evExpWhy"], "");
    t("之後" + n + ",只有其中一個帳戶 → 整台那列照寫;別的帳戶、這列之前的也不算", ["okx", "okx__a2"].every((id) => !!note(all, mk(id))) && [one, unbind].every((d) => !!note(d, mk("okx__a2")) && !!note(d, [at(type, data, -60)]) && !!note(d, [at(type, data, 0)])), ""); }
  t("只有交易所、沒有帳戶的解除連接(單帳戶主機):算整台;別家的對帳戶那列不算", !!note(one, [at("venue_disconnected", { venue: "bybit" })]) && !note(all, [at("venue_disconnected", { venue: "bybit" })]), "");
  t("之後單純暫停、改金額過期:不算處理過", !!note(one, [at("halt", { closing: false }), at("halt", { reason: "user" }), at("command_expired", { commands: ["amounts"] }), at("venue_connected", { venue: "okx" })]), "");
  t("平倉那次的 closing 後來才補在回報上(整台、單一帳戶)也認得", [[undefined, { ...OFF, halt: { halted: true, closing: true, reason: "x", at: new Date(MS + 60000).toISOString() } }], ["okx", { ...OFF, trade_accounts: [{ id: "okx", halt: { halted: true, closing: true, reason: "x", at: new Date(MS + 60000).toISOString() } }] }]]
    .every(([account, rep]) => !note(one, [at("halt", { reason: "x", closing: false, account })], rep)), "");
  // ② 看現在停了沒有,不看啟動事件
  const RESUME = [[], [at("resume")], [at("resume", { account: "okx" })], [at("resume_wait")]], every = (f) => RESUME.every(f);
  t("帳戶那列:自己停著或整台停著 → 照寫;都沒停 → 只留標題(有沒有記到啟動都一樣)", every((ev) => !!note(one, ev, REP(false, "okx")) && !!note(one, ev, OFF) && !note(one, ev, GO) && !note(one, ev, REP(false, "okx__a2"))), "");
  t("整台那列:整台停著 → 照寫;整台沒停 → 只留標題,某個帳戶自己還停著也是", every((ev) => !!note(all, ev, OFF) && !note(all, ev, GO) && !note(all, ev, REP(false, "okx"))), "");
  t("主機重開後停住,沒有 HALT 也算停著", [one, all].every((d) => !!note(d, [], { ...GO, reconciler: { stopped: { reason: "machine_restart", at: 1 } } })), "");
  t("回報比這列晚不到 2 分鐘(補做的暫停可能還沒報上來)→ 照寫;滿 2 分鐘才看", [one, all].every((d) => [-600, 0, 119].every((s) => !!note(d, [], GO, s)) && !note(d, [], GO, 120)) && !!note(all, [], GO, NaN), "");
  t("讀不到停了沒有 → 照寫", !!note(all, [], {}) && !!note(one, [], { ...GO, trade_accounts: [{ id: "okx" }] }) && !!note(one, [], { ...GO, trade_accounts: [] }) && !!note(one, [], { trade_accounts: GO.trade_accounts }), "");
  t("單帳戶主機:看整台那一個", !note(all, [], { halt: { halted: false } }) && !!note(all, [], { halt: { halted: true } }) && !note(one, [], { halt: { halted: false } }) && !!note(one, [], { halt: { halted: true } }), "");
  t("平倉並解除過期:沒有連帶暫停,啟動過、現在沒停都照寫", every((ev) => !!note(unbind, ev, GO) && !!note({ commands: [CU] }, ev, GO)), "");
  // 稽核 expired-close-row-recheck A:短線的平倉過期、停著;之後整台暫停再整台啟動,短線是用戶停的、照留
  { const ui = [at("halt", { account: "okx__a2", reason: "user request", source: "web" }, 1), at("halt", { reason: "user request", source: "web" }, 300), at("resume", {}, 360)], d = { commands: [CA], account: "okx__a2" };
    t("稽核 A:整台啟動後短線還停著 → 短線那列照寫;它也啟動了才收", !!note(d, ui, REP(false, "okx__a2")) && !note(d, ui.concat(at("resume", { account: "okx__a2" }, 500)), GO), ""); }
  // 稽核 B:整台的平倉過期,幾秒後另一個帳戶的也過期;之後只解除、只平那個帳戶
  { const late = at("command_expired", { commands: [CA], account: "okx__a2" }, 5), gone = at("venue_disconnected", { venue: "okx", account: "okx__a2" }, 400), shut = at("halt", { account: "okx__a2", closing: true }, 400);
    t("稽核 B:整台那列照寫(okx 的部位還在、整台停著),帳戶那列照自己的", [[late], [late, gone], [late, shut]].every((ui) => !!note(all, ui)) && !note({ commands: [CA], account: "okx__a2" }, [gone]), ""); }
  // 刻意的:啟動後又暫停,那句會回來。那時確實停著,句子也是叫他先看委託;不看 halt.at,整台再按一次暫停會改寫它
  { const ui = [at("resume", {}, 300)], again = ui.concat(at("halt", { reason: "user request", source: "web" }, 900));
    t("啟動後收起,又暫停時那句回來(刻意)", !note(all, ui, GO) && !!note(all, again, OFF) && !note(one, ui, GO) && !!note(one, again, OFF), ""); }
  t("後來那次過期的是兩個帳戶的平倉並解除,不是整台的:整台那列、別的帳戶那列照寫", !!note(all, [at("command_expired", { commands: [CU], command_accounts: ["okx", "okx__a2"].map((account) => ({ cmd: CU, account, name: account })) })])
    && !note(one, [at("command_expired", { commands: [CU], command_accounts: ["okx", "okx__a2"].map((account) => ({ cmd: CU, account, name: account })) })]), "");
  t("平倉並解除過期、之後解除了 → 只留標題;同時過期的其他操作照列", !note(unbind, [at("venue_disconnected", { venue: "okx", account: "okx" })]) && note({ commands: [CA, "amounts"] }, [], GO) === "這些也沒有執行：" + DICT.zh["tr.cf.title"] + "。", "");
  const two = { commands: [CU, CA], account: "okx", command_accounts: [{ cmd: CU, account: "okx__a2", name: "短線" }, { cmd: CA, account: "okx", name: "OKX" }] };
  t("一起過期的另一個帳戶寫得出來;舊事件沒有這一欄就不寫", note(two).endsWith("這些也沒有執行：" + DICT.zh["tr.ub.closeGo"] + "（短線）。") && row(DICT, "en", OFF, two).note.endsWith("Also not carried out: " + DICT.en["tr.ub.closeGo"] + " (短線).") && note({ ...two, command_accounts: undefined }).endsWith("：" + DICT.zh["tr.ub.closeGo"] + "。"), note(two));
  { const d = { commands: [CU, "amounts"], command_accounts: [two.command_accounts[0]] }, gone = (account) => [at("venue_disconnected", { venue: "okx", account })];
    t("事件沒帶帳戶、過期的平倉只有一個帳戶:照那個帳戶看", !note(d, gone("okx")).startsWith("這些也沒有執行") && note(d, gone("okx__a2")).startsWith("這些也沒有執行"), ""); }
}
// ⑥ 查到結果的平倉單:「到 app 平掉」什麼時候收掉(canon notifications.md「停車解除」;designer close-rows-review §9.4;網頁同一組在 check_ov_event_manual_close.js)。比 ⑤ 嚴
{ const T = 1793926800, MS = T * 1000, S = { env: "cloud", open: true, tab: "pos", st: {}, ov: {}, sig: {} }, paints = [];
  const F = new Function("TR", "trPaintTab", "const trWholeReport = () => TR.st.report, trMulti = (r) => !!r.trade_accounts, trAcctList = (r) => r.trade_accounts || [], TR_EV_DAYS = 90;\n" + cutF("trMs")
    + cutC("const TR_EXP_CMD", "function trExpired(") + "const t = (k) => k, trAcctNameClean = (x) => x, LANG = 'zh';\n" + cutF("trExpired") + cutC("const trExpiredAccts", "\n") + "\n" + cutF("trRestartStopped") + cutF("trExpiredScope") + cutF("trExpiredPaused") + cutF("trCloseAgain") + cutF("trStoppedSince") + cutF("trCloseActGone")
    + cutC("const TR_CLOSE_ALL_REASON", "\n") + "\n" + cutF("trHaltCloses") + cutF("trHaltNow") + cutF("trHaltIsNow") + cutC("const trEvPayload", "\n") + "\n" + cutF("trCloseSeenMs") + "const trCloseCase = () => 'x', trCloseFactSay = () => null, trCloseShut = () => false;\n" + cutF("trCloseSelf") + cutF("trCloseRowAt") + cutF("trCloseNotFilled") + cutF("trCloseRowGone") + cutF("trLoadEvents") + cutF("trEvOld") + cutF("trCloseEvLoad")
    + "return { trCloseRowGone, trCloseActGone, trCloseEvLoad, trLoadEvents, trEvOld };")(S, () => paints.push(1));
  const REP = (whole, ...off) => ({ halt: { halted: whole }, trade_accounts: ["okx", "okx__a2"].map((id) => ({ id, halt: { halted: off.includes(id) } })) }), GO = REP(false), OFF = REP(true);
  const TW = { kind: "close_unconfirmed", still_open: true, still_open_at: MS, exchange: "okx", symbol: "X", ts: T - 600 }, RL = { kind: "order_unconfirmed", released: true, close_all: true, released_at: new Date(MS).toISOString().replace("Z", ""), exchange: "okx", symbol: "X", ts: T - 600 };
  const gone = (ui, rep, o, ov) => { S.st = { report: rep || OFF }; S.ov = { ui, uiErr: false, uiAt: 1, ...ov }; const two = [TW, RL].map((e) => F.trCloseRowGone({ ...e, ...o })); if (two[0] !== two[1]) throw new Error("兩種列答案不同"); return two[0]; };
  const at = (type, account, sec, data) => ({ type, ts: T + (sec == null ? 60 : sec), data: { ...data, ...(account ? { account } : {}) } }), CL = { closing: true }, all = (xs, want) => xs.every((x) => x === want), id = (sec) => "ca" + String((T + sec) * 1000);
  t("還停著、之後沒動過 → 留著(整台停、只停那個帳戶、主機重開後停住)", all([gone([]), gone([], REP(false, "okx")), gone([], REP(false, "okx__a2"), { account: "okx__a2" }), gone([], { ...GO, reconciler: { stopped: { reason: "machine_restart" } } }), gone([], { halt: { halted: true } })], false));
  t("①現在沒停、停的是別的帳戶、讀不到 → 收掉(⑤ 讀不到時照寫,預設相反)", all([gone([], GO), gone([], REP(false, "okx__a2")), gone([], {}), gone([], { ...GO, trade_accounts: [{ id: "okx" }] })], true));
  for (const [n, type, data] of [["又平過", "halt", CL], ["這台電腦記的又平過", "halt_close", {}], ["又過期", "command_expired", { commands: ["close_all"] }], ["解除連接", "venue_disconnected", { venue: "okx" }]])
    t("②之後" + n + " → 收掉;別的帳戶、這列之前的不算", all([gone([at(type, "okx", 60, data)]), gone([at(type, null, 60, data)])], true) && all([gone([at(type, "okx__a2", 60, data)]), gone([at(type, null, -60, data)])], false));
  t("②停著時又按一次:看暫停上的 close_id;同一次的(查到之前)、別的帳戶的不算", gone([], { ...OFF, last_flatten: { close_id: id(60), venues: ["okx"] }, halt: { halted: true, close_id: id(60) } }) && gone([], { ...OFF, trade_accounts: [{ id: "okx", last_flatten: { close_id: id(60), venues: ["okx"] }, halt: { halted: true, close_id: id(60) } }] })
    && !gone([at("halt", null, -90, CL)], { ...OFF, halt: { halted: true, closing: true, close_id: id(-90) } }) && !gone([], { ...OFF, trade_accounts: [{ id: "okx__a2", last_flatten: { close_id: id(60), venues: ["okx__a2"] }, halt: { halted: true, close_id: id(60) } }] }));
  for (const go of ["resume", "resume_wait"]) t("③之後啟動過(" + go + "),又暫停也不回來;別的帳戶、這列之前的不算", all([gone([at(go), at("halt", null, 90)]), gone([at(go, "okx"), at("halt", "okx", 90)])], true) && all([gone([at(go, "okx__a2")]), gone([at(go, null, -60)])], false));
  t("交易所 *:任一個帳戶停著就算;全沒停、任一個啟動過 → 收掉;只有整台的平倉才算又平過", all([gone([], REP(false, "okx__a2"), { exchange: "*" }), gone([at("halt", "okx__a2", 60, CL)], OFF, { exchange: "*" })], false) && all([gone([], GO, { exchange: "*" }), gone([at("resume", "okx__a2")], OFF, { exchange: "*" }), gone([at("halt", null, 60, CL)], OFF, { exchange: "*" })], true));
  t("沒有查到的時間、事件沒載到或讀不到 → 收掉", all([gone([], OFF, { still_open_at: undefined, released_at: undefined }), gone([], OFF, {}, { uiAt: 0 }), gone([], OFF, {}, { uiAt: 0, uiErr: true })], true));
  const PF = (o, sec) => at("order_unconfirmed_released", null, sec == null ? 0 : sec, { still_open: true, exchange: "okx", symbol: "X", ...o }), old = (ui) => { S.st = { report: OFF }; S.ov = { ui, uiAt: 1 }; return F.trCloseRowGone({ ...TW, still_open_at: undefined }); };
  t("舊機器的列沒帶時間:用平台那則事件的,要同一家、同標的、同帳戶、在送單之後", !old([PF()]) && old([PF(), at("resume")]) && all([PF({ symbol: "Y" }), PF({ exchange: "bybit" }), PF({ account: "okx__a2" }), PF({}, -900)].map((x) => old([x])), true));
  t("不是全部平倉的、還沒查到的:不判", [{ ...RL, close_all: undefined }, { ...TW, still_open: 1 }, { ...RL, released: undefined }].every((e) => F.trCloseRowGone(e) === false));
  // 之後啟動過沒有:先看暫停的時間,證明不了才看事件。兩邊同一組(網頁 check_ov_event_manual_close.js、電腦版 check_shell_close_row_mismatch.js),改一邊要一起改
  // [收掉?, 暫停在查到結果之後幾秒(h 整台、a 這個帳戶、b 別的帳戶;"" = 停著、讀不到時間;沒列 = 沒停), 事件 [型別, 帳戶, 秒, 欄位](null = 沒載到), 有成交, close_id 的秒]
  const CLS = { closing: true }, STOP = [
    ["held:整台啟動沒解掉暫停", false, { h: -60 }, [["resume", null, 60]]],
    ["整台啟動了,它自己的暫停還留著", false, { a: -60 }, [["resume", null, 60]]],
    ["同上,有成交", false, { a: -60 }, [["resume", null, 60], ["resume_wait", null, 90]], true],
    ["啟動後又停", true, { a: 90 }, [["resume", null, 60]]],
    ["啟動後馬上又停,平台的啟動事件記得比暫停晚", true, { a: 70 }, [["resume", null, 90]]],
    ["啟動過,暫停時間讀不到", true, { a: "" }, [["resume", null, 60]]],
    ["啟動過,暫停時間剛好等於查到的時間", true, { a: 0 }, [["resume", null, 60]]],
    ["啟動過,停得早的是別的帳戶", true, { a: 90, b: -60 }, [["resume", null, 60]]],
    ["一直停著,但又平過", true, { h: -60 }, [["halt", null, 90, CLS]]],
    ["一直停著,但又平過(只看得到 close_id)", true, { h: -60 }, null, false, 60],
    ["一直停著,close_id 是查到之前那次", false, { h: -60 }, null, false, -60],
    ["事件沒載到,整台一直停著", false, { h: -60 }, null],
    ["事件沒載到,這個帳戶一直停著", false, { a: -60 }, null, true],
    ["事件沒載到,暫停比較晚", true, { h: 60 }, null],
    ["事件沒載到,暫停時間讀不到", true, { h: "" }, null],
    ["事件沒載到,停得早的是別的帳戶", true, { a: 60, b: -60 }, null],
    ["載到了,暫停比較晚、沒有新的事件", false, { h: 90 }, [], true],
    ["有成交,之後整台又暫停", true, { h: 90 }, [["halt", null, 90]], true],
    ["有成交,之後這個帳戶又暫停", true, { a: 90 }, [["halt", "okx", 90]], true],
    ["沒成交,之後又暫停", false, { h: 90 }, [["halt", null, 90]]],
    ["有成交,又暫停的是別的帳戶", false, { a: "" }, [["halt", "okx__a2", 90]], true],
    ["有成交,暫停在查到之前", false, { h: "" }, [["halt", null, -30]], true],
    ["有成交,停著時才對不上帳", false, { h: "" }, [["halt", null, 90, { unexplained: true }]], true],
    ["有成交、一直停著,別的層又暫停", false, { h: -60 }, [["halt", "okx", 90]], true],
  ];
  { const rep = (p, press) => { const h = (k) => !(k in p) ? { halted: false } : { halted: true, at: p[k] === "" ? null : new Date((T + p[k]) * 1000).toISOString().replace("Z", "000+00:00") };
      return { last_flatten: press == null ? null : { close_id: id(press), venues: ["okx", "okx__a2"] }, halt: { ...h("h"), ...(press == null ? {} : { close_id: id(press) }) }, trade_accounts: [{ id: "okx", halt: h("a") }, { id: "okx__a2", halt: h("b") }] }; };
    const was = (x, ov) => { S.st = { report: rep(x[2], x[5]) }; S.ov = ov; return F.trCloseActGone({ ...RL, filled: !!x[4] }, MS); }, evs = (x, local) => (x[3] || []).map((e) => { const y = at(e[0], e[1], e[2], e[3]); return local ? { ts: y.ts, type: y.type, ...y.data } : y; });
    for (const x of STOP) { const want = x[1], tag = "停多久:" + x[0] + " → " + (want ? "收掉" : "留著");
      if (x[3]) t(tag + "(平台、這台電腦兩種格式)", was(x, { ui: evs(x), uiAt: 1 }) === want && was(x, { ui: evs(x, true), uiAt: 1 }) === want);
      else t(tag + "(還沒載、載失敗、送出啟動後手上那份作廢)", [{ ui: [], uiAt: 0 }, { ui: [], uiAt: 0, uiErr: true }, { ui: [at("resume_x")], uiAt: 0 }, undefined].every((ov) => was(x, ov) === want)); }
    t("這台電腦記的平倉(halt_close)沒平成:有成交那句也算新的暫停", was(["", 0, { h: 90 }, 0, true], { ui: [at("halt_close", null, 90, { closing: false })], uiAt: 1 }) && !was(["", 0, { h: 90 }, 0, false], { ui: [at("halt_close", null, 90, { closing: false })], uiAt: 1 }));
    t("主機重開的停住不拿它的時間來證明(那是最後一次心跳)", gone([at("resume")], { ...GO, reconciler: { stopped: { reason: "machine_restart", at: T - 60 } } }));
    t("交易所 *:只有整台的暫停能證明", !gone([at("resume")], rep({ h: -60 }), { exchange: "*" }) && gone([at("resume")], rep({ a: -60 }), { exchange: "*" })); }
  // 部位表有這種列才載事件:同時只載一次,載到後重畫;載失敗隔 60 秒再試;60 秒內不重載
  LATE.push((async () => { let calls = 0, reply = () => ({ code: "OK", events: [] }); S.api = { tradeEvents: async () => { calls++; return reply(); } };
    const fresh = (o) => { S.ov = { ui: [], uiErr: false, uiAt: 0, uiTry: 0, uiSeq: 0, uiReq: null, ...o }; calls = 0; paints.length = 0; }, rest = () => new Promise((r) => setTimeout(r, 5)), go = async () => { F.trCloseEvLoad(); F.trCloseEvLoad(); await rest(); F.trCloseEvLoad(); await rest(); return [calls, paints.length].join(); };
    fresh(); const a = await go(); fresh(); reply = () => { throw new Error("x"); }; const b = await go(), bad = [S.ov.uiErr, S.ov.uiAt].join(); fresh(); reply = () => ({ code: "UNREACH" }); const c = await go(); reply = () => ({ code: "OK", events: [] });
    fresh({ uiAt: Date.now() - 61000 }); const d = await go(); fresh(); await Promise.all([F.trLoadEvents(S), F.trLoadEvents(S)]); const e = calls; fresh(); S.tab = "over"; const f = await go(); S.tab = "pos";
    fresh(); F.trCloseEvLoad(); const was = S.ov; S.ov = { ui: ["新的人"], uiAt: 0 }; await rest(); const g = S.ov.ui[0] === "新的人" && !S.ov.uiAt && !was.uiAt && !paints.length;
    // 60 秒:失敗過的看上次試的時間。載到過的留著上一份;送出啟動後手上那份作廢、在途那一趟不算
    reply = () => ({ code: "UNREACH" }); fresh({ uiErr: true, uiTry: Date.now() - 59000 }); const h1 = await go(); fresh({ uiErr: true, uiTry: Date.now() - 61000 }); const h2 = await go();
    fresh({ ui: ["上一份"], uiAt: 5 }); const h3 = await go(), kept = [S.ov.ui[0], S.ov.uiAt, S.ov.uiErr].join(); reply = () => ({ code: "OK", events: ["新"] }); S.ov.uiTry -= 61000; const h4 = await go(), back = [S.ov.ui[0], S.ov.uiAt > 5, S.ov.uiErr].join();
    t("載失敗:滿 60 秒才再打一次,不會更密;載到過的留著上一份,再載到就換", h1 === "0,0" && h2 === "1,1" && h3 === "1,1" && kept === "上一份,5,true" && h4 === "2,2" && back === "新,true,false", [h1, h2, h3, kept, h4, back].join(" | "));
    fresh({ ui: ["啟動前"], uiAt: Date.now() }); F.trEvOld(S); const o1 = S.ov.uiAt, o2 = await go(); fresh(); F.trLoadEvents(S); F.trEvOld(S); await rest(); const o3 = S.ov.uiAt, o4 = await go();
    reply = () => ({ code: "UNREACH" }); F.trEvOld(S); await go(); const o5 = [S.ov.ui[0], S.ov.uiAt].join();
    t("送出啟動:手上那份作廢、馬上重載;在途那一趟載到的不算;重載失敗也還是作廢", o1 === 0 && o2 === "1,1" && o3 === 0 && o4 === "2,1" && o5 === "新,0", [o1, o2, o3, o4, o5].join(" | ")); reply = () => ({ code: "OK", events: [] });
    t("載事件:只打一次、載到後重畫一次;剛失敗不再打;超過 60 秒才再打;總覽也在載就等同一份;換了人不寫進新的那份", a === "1,1" && b === "1,1" && bad === "true,0" && c === "1,1" && d === "1,1" && e === 1 && f === "1,0" && g, [a, b, bad, c, d, e, f, g].join(" | ")); })());
  // 部位表那一行:每一種「還沒回報」的列 × 每一家,盤前那幾種過了時間也一樣:查到了就不看時間
  for (const lang of ["zh", "en"]) { const G = build(lang), OPEN = DICT[lang]["tr.ov.evUnconfirmedReleasedCloseAllOpen"], NONE = DICT[lang]["tr.ov.evUnconfirmedReleasedCloseAllNone"], REST = DICT[lang]["tr.ov.evUnconfirmedReleasedNoneRestHalted"], LEFT = DICT[lang]["tr.ov.evUnconfirmedReleasedCloseAllRestOpen"];
    for (const c of CR.ROWS.filter((x) => x.level !== null && x.row.kind === "close_unconfirmed")) for (const [when, ms] of [["還沒到", (CR.AT - 60) * 1000], ["過了", (CR.AT + 60) * 1000]]) {
      const x = (gone, o, unx) => { G.gone(gone); const y = G.trCloseRowText({ ...c.row, ...o }, ms, unx); return [y.line, y.red].join("|"); }, S = { still_open: true };
      t(lang + " " + c.id + " " + when + ":收掉 → 只講沒有成交、一般字;還停著 → 到 app 平;對不上、不是 true → 不變", x(true, S) === NONE + "|false" && x(false, S) === OPEN + "|true" && x(true, S, "other") === NONE + "|false"
        && [true, false].every((g) => x(g, S, "here") === x(g, {}, "here") && [1, false].every((v) => x(g, { still_open: v }) === x(g, {}))) && ![NONE, OPEN].includes(x(true, {}).split("|")[0]), x(true, S) + " / " + x(false, S));
      const P = { still_open: true, part_filled: true };
      t(lang + " " + c.id + " " + when + "、已成交幾口:收掉 → 只講其餘的沒有成交;還停著 → 其餘的沒有成交、部位還在;對不上、不是 true → 跟沒帶一樣;還沒查到的是別的句子", x(true, P) === REST + "|false" && x(false, P) === LEFT + "|true" && x(false, P, "other") === LEFT + "|true"
        && [true, false].every((g) => x(g, P, "here") === x(g, S, "here") && (x(g, { part_filled: true }) === x(g, {})) === (c.kase !== "no_report") && [1, "true", null].every((v) => x(g, { ...S, part_filled: v }) === x(g, S))), x(true, P) + " / " + x(false, P)); } }
  // 平倉沒做成、叫他自己平的那幾種(tests/_close_act.js,網頁同一份):整支 trade.js 真的跑,事件列(雲端走平台事件、這台電腦走機器的列)與部位表那一行
  { const { world, T0 } = require("./_macct_world.js"), ACT = require("./_close_act.js"), T1 = T0 / 1000 - 600, isoAt = (s) => new Date((T1 + s) * 1000).toISOString().replace("Z", "");
    const headOnly = (p) => p.line.startsWith("tr.ov.evCloseAllFail") && !/evCloseAllFailDo|evUnxCheck/.test(p.line);
    const KEY = (k) => "tr.ov.e" + k.slice(3), byCls = (n, c) => n.all().filter((x) => x.cls.has(c));
    const run = (env, v, c, rows, evs, unx) => { const id = (x) => ACT.acct(c, v, x), h = (k) => (!(k in c[2]) ? { halted: false } : { halted: true, source: "web", at: c[2][k] === "" ? null : isoAt(c[2][k]) }), OWN = { credentials: true, pair: true, order: true, account: true };
      const w = world({ env, report: { halt: { ...h("h"), ...(c[4] == null ? {} : { close_id: ACT.press(c[4], T1) }), ...unx }, venues: c[7] ? { [v]: OWN, okx: OWN } : { [v]: OWN }, ...ACT.flat(c, v, T1), trade_accounts: c[7] ? undefined : [v, v + "__a2"].map((x, i) => ({ id: x, name: x, venue: v, bound: true, halt: h(i ? "b" : "a"), account: { ok: true } })), order_errors: rows } });
      const ui = c[3].map(([type, x, sec, data]) => ({ type, ts: T1 + sec, data: { ...data, ...(id(x) ? { account: id(x) } : {}) } })).concat(evs || []); w.S.ov.ui = env === "cloud" ? ui : ui.map((e) => ({ type: e.type, ts: e.ts, ...e.data })); w.S.ov.uiAt = 1;
      const list = byCls(w.run("trOvEvents")(w.run("trReport")(), false), "ev-row").map((x) => byCls(x, "body")[0]).filter((b) => /tr\.ov\.ev(Close|Unx|ManualClose|Unconfirmed)/.test(b.textContent)).map((b) => ({ text: b.textContent, lv: b.kids[0].cls.has("err") ? 1 : b.kids[0].cls.has("hl") ? 2 : 3 }));
      return { list, pos: (e, now, unx) => w.run("trCloseRowText")(e, now, unx || null), sig: w.run("trCloseFactSig")().concat(rows.map((e) => w.run("trCloseRowGone")(e))) }; };
    // 查滿的平倉的事件列:這台電腦畫機器那列;雲端平台已經有同一則(同一筆、同帳戶、同一天)就不再畫;過了 0 點才回報到的(late)一般字
    { const mk = (o) => ({ ts: isoAt(0.4), symbol: "TMF", kind: "close_quota_out", exchange: "sinopac", lots: 2, park_id: "p", error: "RAW", ...o }), ev = (o, ts = T1) => ({ type: "close_quota_out", ts, level: "P1", data: { symbol: "TMF", exchange: "sinopac", lots: 2, park_id: "p", ...o } });
      const L = (env, rows, evs) => run(env, "sinopac", ACT.CASES[0], rows, evs).list, SAY = "tr.ov.evCloseQuotaOut TMF — tr.ov.evCloseQuotaOutNote" + JSON.stringify({ broker: "tr.ov.brokerSinopac" });
      const good = (l, n, lv = 1) => l.length === n && l.every((x) => x.text === SAY && x.lv === lv);
      t("查滿的平倉:這台電腦、還沒有平台那則的雲端,事件列一列紅標題加說明;查到結果的不畫", good(L("local", [mk()]), 1) && good(L("cloud", [mk()]), 1) && !L("local", [mk({ released: true })]).length, JSON.stringify(L("local", [mk()])));
      t("…雲端平台有同一則就只畫一列;別筆、別的帳戶、別天的各畫各的", good(L("cloud", [mk()], [ev()]), 1) && [ev({ park_id: "q" }), ev({ account: "sinopac__a2" }), ev({}, T1 - 86400)].every((x) => good(L("cloud", [mk()], [x]), 2)), JSON.stringify(L("cloud", [mk()], [ev()])));
      t("…late 的一般字", good(L("cloud", [], [{ ...ev({ late: true }), level: "P3" }]), 1, 3) && good(L("cloud", [], [{ ...ev({ late: true }), level: undefined }]), 1, 3), JSON.stringify(L("cloud", [], [ev({ late: true })]))); }
    for (const [name, v, d, once, key, lv, again] of ACT.KINDS(T1)) { const data = { ...d, exchange: v, symbols: "TMF" }, mk = (o, sec) => ({ ...data, symbol: "TMF", error: "close-all: RAW", ts: isoAt(sec), ...o }), ev = { type: d.kind, ts: T1, level: "P" + lv, data }, own = KEY(key), rest = (s) => s.slice(own.length);
      const told = (s) => s.startsWith(own) && !/Note/.test(s) && /^(\{[^}]*\})? TMF$/.test(rest(s));
      for (const c of ACT.CASES) { const more = (c[5] || []).map(([sec, o]) => mk({ ...(again ? { reason: again } : {}), ...o, ...(o && o.account ? { account: v + "__a2" } : {}) }, sec)), want = Array.isArray(c[1]) ? c[1][once ? 0 : 1] : c[1], rows = [mk({}, 0.4)].concat(more), tag = name + " " + v + ":" + c[0] + " → " + (want ? "收掉" : "留著");
        const good = (x) => !!x && (want ? told(x.text) && x.lv === 3 : !told(x.text) && x.lv === lv), cl = run("cloud", v, c, rows, [ev]), a = cl.list[cl.list.length - 1];
        t(tag + " 雲端事件列", good(a) && (!!c[5] || cl.list.length === 1) && cl.sig[0] === want, JSON.stringify([cl.list, cl.sig]));
        if (c[5]) continue;
        const lo = run("local", v, c, rows); t(tag + " 這台電腦的事件列", lo.list.length === 1 && good(lo.list[0]), JSON.stringify(lo.list));
        const p = lo.pos(rows[0], T0); t(tag + " 部位表", want ? p.line.startsWith(own) && !/Note/.test(p.line) && p.red === false : !(p.line.startsWith(own) && !/Note/.test(p.line)) && p.red === (lv === 1), JSON.stringify(p)); }
      for (const x of [v, v === "capital" ? "president" : "capital"]) { const unx = { unexplained: [{ park_id: "p", venue: x, symbol: "TMF", at: T1 }] }, two = [7, 0].map((i) => run("cloud", v, ACT.CASES[i], [mk({}, 0.4)], [ev], unx).list.filter((y) => !/HaltUnexplained/.test(y.text))); t(name + " " + v + ":" + x + " 對不上 → 照對不上的寫法,不受影響;本來就沒有另一種寫法的(群益登不進 API)照收", two.every((y) => y.length === 1) && (d.reason === "identity" ? told(two[0][0].text) && two[0][0].lv === 3 && /Note/.test(two[1][0].text) && two[1][0].lv === 1 : JSON.stringify(two[0]) === JSON.stringify(two[1])), JSON.stringify(two)); }
      { const y = [3, 0].map((i) => run("cloud", v, ACT.CASES[i], [], [ev]).list); t(name + " " + v + ":機器那一列已經被擠掉,同一秒按下的那次平倉也不算又按", JSON.stringify(y[0]) === JSON.stringify(y[1]) && y[0].length === 1 && y[0][0].lv === lv, JSON.stringify(y)); }
      { const y = [7, 0].map((i) => run("local", v, ACT.CASES[i], [mk({}, 0.4)]).pos(mk({}, 0.4), T0, "here")); t(name + " " + v + ":對不上的部位表那一行,照對不上的寫法", d.reason === "identity" ? y[0].line.startsWith(own) && !/Note/.test(y[0].line) && !y[0].red && /Note/.test(y[1].line) : y[0].line === y[1].line && y[0].red === y[1].red, JSON.stringify(y)); }
      if (d.until) { const p = run("local", v, ACT.CASES[7], [mk({}, 0.4)]).pos(mk({}, 0.4), (d.until + 60) * 1000); t(name + " " + v + ":啟動過、又停,時間也過了", !p.red && (d.reason === "queued" || d.reason === "no_record" ? headOnly(p) : p.line.startsWith(own)), JSON.stringify(p)); }
      { const p = run("local", v, ACT.CASES[0], []).pos(mk({ ts: undefined }, 0.4), T0); t(name + " " + v + ":那一列沒有時間 → 收掉", p.line.startsWith(own) && !/Note/.test(p.line) && !p.red, JSON.stringify(p)); }
      // 平台存整秒、會進位;同一筆只畫一列
      for (const [say, want, at, sec, ets, press] of ACT.HALF) { const c = ["", want, { h: at }, [["halt", null, press, ACT.CASES[3][3][0][3]]]], rows = [mk({}, sec)], a = run("cloud", v, c, rows, [{ ...ev, ts: T1 + ets }]), b = run("local", v, c, rows), p = b.pos(rows[0], T0);
        t(name + " " + v + ":" + say, a.list.length === 1 && b.list.length === 1 && told(a.list[0].text) === want && told(b.list[0].text) === want && (p.line.startsWith(own) && !/Note/.test(p.line)) === want && a.sig.every((x) => x === want), JSON.stringify([a.list, b.list, p])); } }
    // 查到沒成交、部位還在:沒有對不上、對不上的是別家 → 事件列跟部位表同一句、叫他去平;對不上的就是這一家 → 兩邊都不叫他去平。第二格是之後啟動過、又停
    for (const v of ["capital", "president", "sinopac", "fubon"]) for (const [who, x] of [["沒有對不上", null], ["別家對不上", v === "capital" ? "president" : "capital"], ["這一家對不上", v]]) for (const part of [undefined, true]) for (const env of ["cloud", "local"]) {
      const S = { ts: isoAt(0.4), symbol: "TMF", symbols: "TMF", exchange: v, kind: "close_unconfirmed", reason: "no_report", error: "x", part_filled: part }, sy = v === "fubon" ? "fb.prod.tmf" : "TMF", two = [-60, 200].map((at) => { const w = world({ env, report: { halt: { halted: true, source: "web", at: isoAt(at), ...(x ? { unexplained: [{ park_id: "p", venue: x, symbol: "TMF", at: T1 }] } : {}) }, trade_accounts: undefined, order_errors: [{ ...S, still_open: true, still_open_at: (T1 + 100) * 1000 }] } });
        w.S.ov.ui = at > 0 ? [{ type: "resume", ts: T1 + 150, data: {} }] : []; w.S.ov.uiAt = 1; const r = w.run("trReport")(), e = r.order_errors[0], p = w.run("trCloseRowText")(e, T0, w.run("trUnxMode")(r, e));
        const b = byCls(w.run("trOvEvents")(r, false), "ev-row").map((n) => byCls(n, "body")[0]).filter((n) => n.textContent.includes(sy) && !/HaltUnexplained/.test(n.textContent)); return { n: b.length, ev: b[0].textContent, red: b[0].kids[0].cls.has("err"), line: p.line, lineRed: p.red }; });
      const U = "tr.ov.evUnconfirmedReleased", want = (k, red) => (y) => y.n === 1 && y.ev === U + " " + sy + " — " + U + k && y.red === red && y.line === U + k && y.lineRed === red;
      t(`查到沒成交 ${env} ${v}:${who}${part ? "、已成交幾口" : ""}`, x === v ? two.every((y) => y.n === 1 && /^tr\.ov\.evUnxNoReport\{/.test(y.ev) && /^tr\.ov\.evUnxNoReport\{.*\}tr\.ov\.evUnxCheck$/.test(y.line) && !/CloseAll/.test(y.ev + y.line))
        : want(part ? "CloseAllRestOpen" : "CloseAllOpen", true)(two[0]) && want(part ? "NoneRestHalted" : "CloseAllNone", false)(two[1]), JSON.stringify(two)); }
    // 整台停著、對不上帳的是別的帳戶(別家交易所、同一家的另一個帳戶):已經查到沒成交,跟沒有對不上帳的一樣,紅字請他去平,之後啟動過就只講沒有成交;是它自己、同一家、認不出是哪一家 → 照舊先核對
    for (const v of ["capital", "president", "sinopac", "fubon"]) for (const env of ["cloud", "local"]) { const sy = v === "fubon" ? "fb.prod.tmf" : "TMF", U = "tr.ov.evUnconfirmedReleased", X = (x) => ({ unexplained: [{ park_id: "p", venue: x, symbol: "X", at: T1 }] }), a2 = v + "__a2", H1 = (more) => ({ halted: true, source: "web", at: isoAt(-60), ...more });
      const see = (whole, accts, o, ui = []) => { const w = world({ env, report: { halt: whole, trade_accounts: accts && accts.map(([id, h]) => ({ id, name: id, venue: id.replace(/__a\d+$/, ""), bound: true, halt: h || { halted: false }, account: { ok: true } })), order_errors: [{ ts: isoAt(0.4), symbol: "TMF", symbols: "TMF", exchange: v, kind: "close_unconfirmed", reason: "no_report", error: "x", still_open: true, still_open_at: (T1 + 100) * 1000, ...o }] } });
          w.S.ov.ui = ui; w.S.ov.uiAt = 1; const r = w.run("trReport")(), e = r.order_errors[0], p = w.run("trCloseRowText")(e, T0, w.run("trUnxApart")(r, e, w.run("trUnxMode")(r, e)));
          const b = byCls(w.run("trOvEvents")(r, false), "ev-row").map((n) => byCls(n, "body")[0]).filter((n) => n.textContent.includes(sy)); return [b.length, b[0].textContent, b[0].kids[0].cls.has("err"), p.line, p.red].join("|"); };
      const apart = [[H1(), [[v], ["binance", H1(X("binance"))]]], [H1(), [[v], [a2, H1(X(v))]]], [H1(X("binance"))], [H1(), [[v], [a2], ["binance", H1({ park_mismatch: { park_id: "p", venue: "binance", symbol: "X" } })]], { account: a2 }]];
      const own = [[H1(X(v))], [H1(X("newbroker"))], [H1({ park_mismatch: { park_id: "p", venue: v, symbol: "X" } })], [H1(), [[v, H1(X(v))], ["binance", H1(X("binance"))]]], [H1(), [[v], [a2, H1(X(v))]], { account: a2 }]];
      t(`查到沒成交 ${env} ${v}:對不上的是別的帳戶 → 兩處都講部位還在、請他去平,紅字;已成交幾口的講其餘的;之後啟動過、又停只講沒有成交、一般字`, [[[], "CloseAllOpen", "CloseAllRestOpen", true], [[{ type: "resume", ts: T1 + 150, data: {} }], "CloseAllNone", "NoneRestHalted", false]].every(([ui, all, rest, red]) =>
        apart.every(([h, a, o]) => [[o, all], [{ ...o, part_filled: true }, rest]].every(([p, k]) => see(ui.length ? { ...h, at: isoAt(200) } : h, a, p, ui) === `1|${U} ${sy} — ${U}${k}|${red}|${U}${k}|${red}`))), apart.map((x) => see(...x)).join("\n"));
      t(`查到沒成交 ${env} ${v}:對不上的就是它、同一家、認不出是哪一家 → 照舊先核對`, own.every((x) => /^1\|tr\.ov\.evUnxNoReport\{.*\|tr\.ov\.evUnxNoReport\{.*\}tr\.ov\.evUnxCheck\|/.test(see(...x))), own.map((x) => see(...x)).join("\n"));
      t(`查到沒成交 ${env} ${v}:還沒查到的(沒帶 still_open)不受影響`, apart.every(([h, a, o]) => /evUnxNoReport/.test(see(h, a, { ...o, still_open: undefined })) && !/CloseAll/.test(see(h, a, { ...o, still_open: undefined }))), ""); }
    // 查到結果、解除了的那種列(order_unconfirmed 帶 released)也同一個條件:對不上的是別的帳戶 → 紅字請他去平;是它自己、同一家、有一邊認不出 → 只講結果、一般字。全部平倉之後才成交的新倉、停損觸發的也是
    const isFubon = (x) => /^fubon/.test(x);   // 富邦的列寫商品名,別家寫代號
    for (const v of ["capital", "fubon", "binance"]) for (const env of ["cloud", "local"]) { const U = "tr.ov.evUnconfirmedReleased", a2 = v + "__a2", o1 = v === "binance" ? "okx" : "binance", H1 = (x) => ({ halted: true, source: "web", at: isoAt(-60), ...(x === undefined ? {} : { unexplained: [{ park_id: "p", venue: x, symbol: "X", at: T1 }] }) });
      const see = (whole, accts, o) => { const w = world({ env, report: { halt: whole, trade_accounts: accts && accts.map(([id, h]) => ({ id, name: id, venue: id.replace(/__a\d+$/, ""), bound: true, halt: h || { halted: false }, account: { ok: true } })), order_errors: [{ ts: isoAt(0.4), symbol: "TMF", exchange: v, kind: "order_unconfirmed", park_id: "k", error: "x", released: true, released_at: isoAt(100), ...o }] } });
          w.S.ov.ui = []; w.S.ov.uiAt = 1; const b = byCls(w.run("trOvEvents")(w.run("trReport")(), false), "ev-row").map((n) => byCls(n, "body")[0]).filter((n) => n.textContent.includes(isFubon(o.exchange || v) ? "fb.prod.tmf" : "TMF")); return b.length + "|" + b[0].textContent.split("— ").pop() + "|" + b[0].kids[0].cls.has("err"); };
      const NF = { close_all: true, filled: false, still_open: true }, ROWS = [[NF, "CloseAllOpen", "CloseAllNone"], [{ ...NF, part_filled: true }, "CloseAllRestOpen", "NoneRestHalted"], [{ ...NF, stop_fired: true }, "StopOpen", "Stop"], [{ after_close_all: true, filled: true }, "CloseAllFilled", "CloseAllFilledOnly"]];
      const apart = [[H1(), [[v], [o1, H1(o1)]]], [H1(), [[v], [a2, H1(v)]]], [H1(o1)], [H1(), [[v, H1(v)], [a2]], { account: a2 }]], own = [[H1(v)], [H1("newbroker")], [H1(), [[v, H1(v)], [o1]]], [H1(), [[v], [a2, H1(v)]], { account: a2 }]];
      for (const [cases, i, red] of [[apart, 1, true], [own, 2, false]]) t(`查到結果的列 ${env} ${v}:對不上的${red ? "是別的帳戶 → 請他去平" : "就是它、同一家、認不出 → 只講結果"}`, cases.every(([h, a, o]) => ROWS.every((R) => see(h, a, { ...R[0], ...o }) === `1|${U}${R[i]}|${red}`)), cases.map(([h, a, o]) => ROWS.map((R) => see(h, a, { ...R[0], ...o })).join(" ")).join("\n"));
      t(`查到結果的列 ${env} ${v}:這一列自己認不出是哪一家、又有對不上的 → 只講結果`, see(H1(o1), undefined, { ...NF, exchange: "newbroker" }) === `1|${U}CloseAllNone|false` && see(H1(), undefined, { ...NF, exchange: "newbroker" }) === `1|${U}CloseAllOpen|true`, see(H1(o1), undefined, { ...NF, exchange: "newbroker" })); }
    // 過了時間才換句的都一樣:每一個情境、停在對不上的不動
    for (const [v, d] of [["sinopac", { reason: "wait_open", accepted: true }], ["president", { reason: "wait_open" }], ["capital", { reason: "wait_open" }]]) {
      const e = { kind: "close_unconfirmed", exchange: v, symbol: "TMF", symbols: "TMF", error: "x", ts: isoAt(0.4), open: T1 + 3000, until: T1 + 3660, ...d }, at = (c, sec, unx) => run("local", v, c, [e]).pos(e, (T1 + sec) * 1000, unx), first = at(ACT.CASES[0], 60), full = at(ACT.CASES[0], 3700);
      t("等開盤 " + v + ":停著、時間過了 → 整句紅字", full.red && /evCloseAllFailDo/.test(full.line), JSON.stringify(full));
      for (const c of ACT.CASES.filter((x) => !x[5])) { const p = at(c, 3700), q = at(c, 60); t("等開盤 " + v + " 時間過了:" + c[0], (c[1] ? headOnly(p) && !p.red : p.line === full.line && p.red) && q.line === first.line && q.red === first.red && run("local", v, c, [e]).sig[0] === c[1], JSON.stringify([p, q])); }
      const two = [7, 0].map((i) => at(ACT.CASES[i], 3700, "here")); t("等開盤 " + v + ":對不上帳的不動", two[0].line === two[1].line && two[0].red && /evUnxCheck/.test(two[0].line), JSON.stringify(two)); }
    // 休市被拒(沒有 kind,認 token):電腦版兩個視角都從機器的列畫,一次一列;停著又按一次 → 舊的收、新的留
    { const shutOf = (env, v, c, rows, evs) => { const id = (x) => ACT.acct(c, v, x), h = (k) => (!(k in c[2]) ? { halted: false } : { halted: true, source: "web", at: c[2][k] === "" ? null : isoAt(c[2][k]) }), OWN = { credentials: true, pair: true, order: true, account: true };
        const w = world({ env, report: { halt: { ...h("h"), ...(c[4] == null ? {} : { close_id: ACT.press(c[4], T1) }) }, venues: c[7] ? { [v]: OWN, okx: OWN } : { [v]: OWN }, ...ACT.flat(c, v, T1), trade_accounts: c[7] ? undefined : [v, v + "__a2"].map((x, i) => ({ id: x, name: x, venue: v, bound: true, halt: h(i ? "b" : "a"), account: { ok: true } })), order_errors: rows } });
        const ui = c[3].map(([type, x, sec, data]) => ({ type, ts: T1 + sec, data: { ...data, ...(id(x) ? { account: id(x) } : {}) } })).concat(evs || []); w.S.ov.ui = env === "cloud" ? ui : ui.map((e) => ({ type: e.type, ts: e.ts, ...e.data })); w.S.ov.uiAt = 1;
        const list = byCls(w.run("trOvEvents")(w.run("trReport")(), false), "ev-row").map((x) => byCls(x, "body")[0]).filter((b) => /tr\.err\.marketClosed/.test(b.textContent)).map((b) => ({ text: b.textContent, lv: b.kids[0].cls.has("err") ? 1 : b.kids[0].cls.has("hl") ? 2 : 3 }));
        return { list, gone: rows.map((e) => w.run("trCloseRowGone")(e)), self: rows.map((e) => w.run("trCloseSelf")(e)), shut: rows.map((e) => w.run("trCloseShut")(e)), say: (e, g) => w.run("trOrderErrText")("", e.error, e, g) }; };
      const good = (x, want) => !!x && /tr\.err\.marketClosedThen/.test(x.text) === want && x.lv === (want ? 3 : 1);
      for (const v of ["president", "capital", "sinopac"]) { const mk = (sec, o) => ({ ...ACT.SHUT, exchange: v, ts: isoAt(sec), ...o }), ev = (ts) => ({ type: "order_error", ts: T1 + ts, level: "P1", data: { ...ACT.SHUT, exchange: v } });
        for (const env of ["cloud", "local"]) {
          for (const c of ACT.CASES) { const want = Array.isArray(c[1]) ? c[1][1] : c[1], more = (c[5] || []).map(([sec, o]) => mk(sec, o && o.account ? { account: v + "__a2" } : o && o.symbols ? { symbol: "TXF" } : {})), x = shutOf(env, v, c, [mk(0.4)].concat(more), [ev(0)]), old = x.list[x.list.length - 1];
            t("休市被拒 " + env + " " + v + ":" + c[0], x.list.length === 1 + more.length && good(old, want) && x.gone[0] === want && (c[0] !== ACT.CASES[13][0] || good(x.list[0], false)), JSON.stringify(x)); }
          for (const [say, want, at, sec, , press] of ACT.HALF) { const x = shutOf(env, v, ["", want, { h: at }, [["halt", null, press, ACT.CASES[3][3][0][3]]]], [mk(sec)]); t("休市被拒 " + env + " " + v + ":" + say, x.list.length === 1 && good(x.list[0], want) && x.gone[0] === want, JSON.stringify(x)); }
          { const x = shutOf(env, v, ACT.CASES[13], [mk(0.4, { last_at: isoAt(63.4) })]); t("休市被拒 " + env + " " + v + ":同一列只更新 last_at → 看 last_at", good(x.list[0], false) && x.gone[0] === false, JSON.stringify(x)); }
          { const l = mk(0.4, { halt_lifted: true }), x = shutOf(env, v, ACT.CASES[7], [l]); t("休市被拒 " + env + " " + v + ":halt_lifted 那句不動", x.list.length === 1 && /marketClosedRun/.test(x.list[0].text) && x.list[0].lv === 1 && !x.self[0] && x.say(l, true).startsWith("tr.err.marketClosedRun"), JSON.stringify(x)); } } }
      { const e = { ...ACT.SHUT, exchange: "president", symbol: "*", ts: isoAt(0.4) }, x = shutOf("local", "president", ACT.CASES[7], [e]); t("休市被拒,整家的(*)不算這一種", x.shut[0] === false && x.self[0] === false, JSON.stringify(x)); }
      t("休市被拒:部位表那一行也看同一個判斷", /trOrderErrText\("", err, le, trCloseShut\(le\) && trCloseRowGone\(le\)\)/.test(cutF("poSigTable")), ""); }
    const u = { exchange: "sinopac", symbol: "TMF", close_all: true, park_id: "p", kind: "order_unconfirmed", error: "x", ts: isoAt(0.4) };
    for (const c of ACT.CASES.filter((x) => !x[5])) for (const env of ["cloud", "local"]) { const x = run(env, "sinopac", c, [u]); t("沒有一起平倉 " + env + ":" + c[0], x.list.length === 1 && x.list[0].lv === 1 && x.list[0].text.endsWith("— " + (c[1] ? "tr.ov.evUnxUnconfirmed" : "tr.ov.evUnconfirmedCloseAllNote")) && x.sig[0] === c[1], JSON.stringify(x.list)); }
    for (const [v, d] of ACT.LOOK) { const data = { ...d, exchange: v, symbols: "TMF" }, ev = { type: d.kind, ts: T1, level: "P1", data }, two = [4, 0].map((i) => run("cloud", v, ACT.CASES[i], [], [ev]).list); t("看過委託再平的(" + d.reason + "):啟動過也不換", JSON.stringify(two[0]) === JSON.stringify(two[1]) && two[0].length === 1 && two[0][0].lv === 1, JSON.stringify(two)); }
    t("部位表的「沒有一起平倉」也看同一個判斷;總覽的指紋帶平台那幾則", /unx === "here" \|\| trCloseRowGone\(le\) \? "tr\.ov\.evUnxUnconfirmed"/.test(cutF("poSigTable")) && /trExpiredSig\(\), trCloseFactSig\(\)/.test(cutF("trPaintOver")), "");
  }
  t("畫部位表時有這種列才載", /if \(errs\.some\(trCloseSelf\)\) trCloseEvLoad\(\);/.test(cutF("trPaintPos")) && /map\(trCloseRowGone\)/.test(cutF("trPaintOver")));
}
Promise.all(LATE).then(() => {
t("真的有撞到的格子(" + hit + ")", hit === 52, String(hit));
console.log(red ? red + " 紅 / " + n : "ALL PASS " + n); process.exit(red ? 1 : 0);
}).catch((e) => { console.log("FAIL", e); process.exit(1); });
