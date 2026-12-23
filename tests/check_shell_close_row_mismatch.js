// 停在「部位對不上」時,平倉沒做成的列不叫人再按「暫停並關閉部位」(designer close-rows-review-2026-12-23 §1、§2)。
// 頁首說先核對;帳本仍算原本的口數,統一、永豐再按就會再送一張,平到的可能是用戶自己的部位(manager/reconciler._halt_words)。
// 報告是真的機器端產出(tests/fixtures/close_rows_mismatch.json),文字是真的字串表,逐字比設計師的表(tests/_close_unx.js)。
const fs = require("fs"), path = require("path"), vm = require("vm");
const read = (f) => fs.readFileSync(path.join(__dirname, f), "utf8");
const src = read("check_shell_stale_err.js"), trade = read("../shell/renderer/trade.js"), FIX = JSON.parse(read("fixtures/close_rows_mismatch.json")).rows, U = require("./_close_unx.js"), CR = require("./_close_rows.js");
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
  + cutC("const TR_BROKER_KEY", "\n") + "\n" + cutC("const TR_CLOSE_CASE", "// epoch 秒") + cutF("trTwHm") + cutF("trCloseCase") + cutF("trCloseLapsed") + cutF("trManualCloseKnown") + cutF("trHaltUnexplained") + cutF("trHaltPark")
  + cutC("const TR_ACCT_SCOPED_RE", "\n") + "\n" + cutF("trAcctVenue") + cutF("trReadVenue") + cutF("trVenueTpl") + cutF("trVenueFill") + trade.slice(a, b)
  + "const trEventText = (type, d, s, unx) => { const out = (h, n, tip, code) => [h, n, 1, tip, code]; const trEvPayloadOnly = 0;" + cutC('  if (type === "manual_close_required" || type === "close_unconfirmed") {', '  if (type === "downtime_paused")') + "return null; };\n"
  + "return { trUnxRows, trUnxMode, trUnxSay, trCloseRowText, trCloseRed, trEventText };")(DICT, lang, /^(?:\[order_reject:[a-z_]+\]\s*)?close-all(?: spot)?:/, { binance: 1 }, (x) => x, () => null, (v) => ({ binance: "Binance" }[v] || v), () => 1);
const halt = (...v) => ({ halt: { halted: true, unexplained: v.map((x, i) => ({ park_id: "p" + i, venue: x, symbol: "TMF" })) } });
for (const lang of ["zh", "en"]) {
  const F = build(lang), at = "15:11", before = (CR.AT - 60) * 1000, after = (CR.AT + 60) * 1000;
  for (const c of CR.ROWS.filter((x) => x.level !== null)) {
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
// ② 範圍(單帳戶、整台、只停一個帳戶)。帳戶自己的 unexplained 是照同一個形狀手寫的(blave-agent 5d17db0e 的 _account_halt)
t("沒有對不上、沒在暫停 → 照舊", F.trUnxMode({ halt: { halted: true } }, E("capital")) === null && F.trUnxMode({ halt: { halted: false, unexplained: halt("capital").halt.unexplained } }, E("capital")) === null, "");
t("有一筆認不出是哪一家 → 每一家都用對不上那張表", F.trUnxMode(halt("sinopac", undefined), E("capital")) === "here" && F.trUnxMode(halt("newbroker"), E("capital")) === "here", "");
const ACC = (m) => ({ halt: { halted: m }, trade_accounts: [{ id: "sinopac", halt: { halted: false } }, { id: "sinopac__a2", halt: { halted: true, unexplained: halt("sinopac").halt.unexplained } }, { id: "capital", halt: { halted: true } }] });
t("只停一個帳戶:只換它的列", F.trUnxMode(ACC(false), { exchange: "sinopac", account: "sinopac__a2" }) === "here" && F.trUnxMode(ACC(false), { exchange: "sinopac" }) === null && F.trUnxMode(ACC(false), E("capital")) === null, "");
t("整台停著:所有帳戶都換", F.trUnxMode(ACC(true), { exchange: "sinopac" }) === "here" && F.trUnxMode(ACC(true), E("capital")) === "other", "");
const lens = (id, m) => Object.assign(ACC(m), { __acct: id, __mhalt: m, halt: m ? { halted: true } : ACC(m).trade_accounts.find((x) => x.id === id).halt });
t("看著一個帳戶(視圖把 halt 換成它自己的):同一個答案", F.trUnxMode(lens("sinopac__a2", false), E("sinopac")) === "here" && F.trUnxMode(lens("capital", false), E("capital")) === null && F.trUnxMode(lens("capital", true), E("capital")) === "other", "");
t("判斷只有一份:部位表與兩處事件列都走 trUnxMode", (trade.match(/(?<!function )trUnxMode\(r, /g) || []).length === 4, "");
t("對不上晚到也要重畫:部位表的指紋帶 trUnxMode、總覽的指紋帶各帳戶的 unexplained", /trCloseLapsed\(e, now\), trUnxMode\(r, e\)\]/.test(cutF("trPaintPos")) && /r\.halt, \(r\.trade_accounts \|\| \[\]\)\.map\(\(a\) => trHaltUnexplained/.test(cutF("trPaintOver")), "");

// ③ 真的報告畫整張部位表:字、顏色、時間
const show = (r, now, h) => H.paint({ ...r.report, halt: h || r.report.halt }, { now });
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
{ const S = new Function(cutC("const TR_CLOSE_CASE", "// epoch 秒") + cutF("trTwHm") + cutF("trCloseCase") + cutF("trManualCloseSame") + cutC("const TR_ACCT_SCOPED_RE", "\n") + "\n" + cutF("trAcctVenue") + cutC("const TR_EV_ACCT_TYPES", "\n") + "\n" + cutF("trEvLegacyAcct")
    + "const trEvPayload = (ev) => ev.data, trMs = (x) => Date.parse(x + 'Z'), trAcctList = (r) => r.list; return { trManualCloseSame, trEvLegacyAcct };")();
  const row = CR.ROWS.find((r) => r.id === "C2 sinopac").row, ev = (o) => ({ type: row.kind, ts: Date.parse(CR.PRESSED + "Z") / 1000, data: { ...row, ...o } }), same = (x, y) => S.trManualCloseSame(ev(x), { ...row, ...y });
  { const at = (sec, r) => ({ type: r.kind, ts: Date.parse(CR.PRESSED + "Z") / 1000 + sec, data: r }), lag = CR.ROWS.find((x) => x.id === "D2 capital").row;
    t("盤中送出去的每按一次一則:一分鐘前那則不算同一件,那一列照留;沒送單的照舊看台北日", S.trManualCloseSame(at(0, row), row) && !S.trManualCloseSame(at(-60, row), row) && S.trManualCloseSame(at(-60, lag), lag)); }
  t("trManualCloseSame 比帳戶;沒帶的就是原本那個", same({}, {}) && same({}, { account: "sinopac" }) && same({ account: "sinopac" }, {}) && same({ account: "sinopac__a2" }, { account: "sinopac__a2" }) && !same({ account: "sinopac__a2" }, {}) && !same({}, { account: "sinopac__a2" }), "");
  const L = (ids, d, type) => S.trEvLegacyAcct({ list: ids.map((id) => ({ id })) }, d, type), two = ["sinopac", "sinopac__a2", "capital"];
  t("右欄:沒帶帳戶的寫原本那個帳戶;同一家有兩個帳戶時,不帶帳戶的那幾型說不準、不寫;整台的(*、沒有交易所)不寫",
    L(["sinopac", "capital"], { exchange: "capital" }, "tw_entry_hold") === "capital" && L(two, { exchange: "sinopac" }, "close_unconfirmed") === "sinopac" && L(two, { exchange: "sinopac" }, "tw_entry_hold") === ""
    && L(two, { exchange: "*" }, "order_error") === "" && L(two, {}, "halt") === "" && L(["sinopac__a2"], { exchange: "sinopac" }, "order_error") === "", ""); }
// ③ 叫人按「暫停並關閉部位」的事件字串,同一則一定要叫他先看委託(停住時沒有那顆鈕);過期的那幾列見 ⑤
{ const LOOK = { zh: "看過委託", en: "Check your orders in your exchange or broker app" };
  const bad = (D) => ["zh", "en"].flatMap((lang) => { const q = lang === "zh" ? "「" + D.zh["tr.stopFlat"] + "」" : "“" + D.en["tr.stopFlat"] + "”";
    return Object.keys(D[lang]).filter((k) => /^(tr\.ov\.ev|tm\.)/.test(k) && D[lang][k].includes(q) && !D[lang][k].includes(LOOK[lang])).map((k) => lang + " " + k); });
  t("事件字串叫人按「暫停並關閉部位」時,同一則一定叫他先看委託", !bad(DICT).length, bad(DICT).join(" | "));
  for (const [lang, tell] of [["zh", "還要平倉，就再按一次「暫停並關閉部位」。"], ["en", "Press “Pause and Close Positions” again."]])
    t("反例 " + lang + ":沒叫他看委託就叫人按 → 紅", bad({ ...DICT, [lang]: { ...DICT[lang], "tr.ov.evAnyOther": tell } }).length === 1, "");
}
// ⑤ 主機離線、過期沒做的平倉(designer 028-identity-guard-strings §10):一律先看委託;之後處理過就只留標題
{ const PAUSED = { zh: "下單已暫停，Blave 不會平。到交易所或券商 app 看過委託再平。", en: "Check your orders in your exchange or broker app before closing there." }, MS = 1793926800000, CA = "close_all", CU = "close_then_unbind";
  const row = (D, lang, rep, d, ui) => new Function("DICT", "LANG", "TR", "d", "ms", "const t = (k, v) => { let s = DICT[LANG][k]; if (s === undefined) throw new Error('沒有這個字串 ' + k); for (const [a, b] of Object.entries(v || {})) s = s.split('{' + a + '}').join(String(b)); return s; };\n"
    + "const type = 'command_expired', out = (h, n, tip) => ({ head: h, note: n || '', tip }), trReport = () => TR.st.report, trWholeReport = trReport, trAcctList = (r) => r.trade_accounts || [], trMs = (x) => (x ? Date.parse(x) : null);\n"
    + cutC("const TR_EXP_CMD", "function trExpired(") + cutF("trExpired") + cutC("const trExpiredAccts", "\n") + "\n" + cutF("trExpiredAcct") + cutF("trExpiredDone") + cutF("trExpiredNote") + cutF("trAcctNameClean")
    + cutC("const TR_CLOSE_ALL_REASON", "\n") + "\n" + cutF("trHaltCloses") + cutF("trHaltNow") + cutF("trHaltIsNow") + cutC('  if (type === "command_expired") {\n', "  // 有錢從 Hyperliquid"))(D, lang, { st: { report: rep }, ov: { ui: ui || [] } }, d, MS);
  const RUN = { halt: { halted: false }, trade_accounts: [{ id: "okx" }, { id: "okx__a2", halt: { halted: true } }] }, ALL = { ...RUN, halt: { halted: true } };
  const cases = (D) => { const bad = [];
    for (const lang of ["zh", "en"]) for (const rep of [RUN, ALL]) for (const account of [undefined, "okx", "okx__a2"]) {
      for (const commands of [[CA], [CA, "amounts"], [CA, CU], [CU, CA]]) { const r = row(D, lang, rep, { commands, account }); if (!r.note.includes(PAUSED[lang]) || r.note.includes(D[lang]["tr.stopFlat"]) || U.bareClose(r.note)) bad.push(r.note); }
      const r = row(D, lang, rep, { commands: [CU], account }), idle = rep === RUN && account !== "okx__a2", said = /沒有暫停下單|isn’t paused/.test(r.note);
      if (U.bareClose(r.note) || !/看過委託|Check your orders/.test(r.note) || said !== idle) bad.push(r.note); }
    return bad; };
  t("暫停並關閉部位過期:不看現在有沒有暫停,都說已暫停、看過委託再平,兩種平倉一起過期(兩種順序)也是;平倉並解除先看委託,只有現在沒停才說沒有暫停", !cases(DICT).length, cases(DICT).join(" | "));
  for (const [k, from, to] of [["evExpPausedNote", "看過委託再平", "平掉"], ["evExpUnbindNote", "先到交易所或券商 app 看過委託，再", ""], ["evExpUnbindPausedNote", "部位可能還在", "部位可能還在，也沒有暫停下單"]])
    t("反例 " + k + " → 紅", DICT.zh["tr.ov." + k].includes(from) && cases({ ...DICT, zh: { ...DICT.zh, ["tr.ov." + k]: DICT.zh["tr.ov." + k].replace(from, to) } }).length > 0, "");
  const at = (type, data, sec) => ({ type, ts: MS / 1000 + (sec == null ? 60 : sec), data: data || {} }), note = (d, ui, rep) => row(DICT, "zh", rep || RUN, d, ui).note, one = { commands: [CA], account: "okx" }, all = { commands: [CA] };
  const DONE = [["啟動", "resume"], ["等新訊號啟動", "resume_wait"], ["又平過一次", "halt", { closing: true }], ["又過期一次", "command_expired", { commands: [CA] }], ["解除連接", "venue_disconnected", { venue: "okx" }]];
  for (const [n, type, data] of DONE) { const mk = (account) => [at(type, { ...data, ...(account ? { account } : {}) })];
    t("之後" + n + ":同一個帳戶、其中一邊是整台 → 只留標題,原因提示照留", !note(one, mk("okx")) && !note(one, mk()) && !note(all, mk()) && !note(all, mk("okx__a2")) && row(DICT, "zh", RUN, one, mk()).tip === DICT.zh["tr.ov.evExpWhy"], "");
    t("之後" + n + ",是別的帳戶,或在這列之前 → 照寫", !!note(one, mk("okx__a2")) && !!note(one, [at(type, data, -60)]) && !!note(one, [at(type, data, 0)]), ""); }
  t("只有交易所、沒有帳戶的解除連接(單帳戶主機):別家的不算", !!note(one, [at("venue_disconnected", { venue: "bybit" })]) && !note(all, [at("venue_disconnected", { venue: "bybit" })]), "");
  t("之後單純暫停、改金額過期:不算處理過", !!note(one, [at("halt", { closing: false }), at("halt", { reason: "user" }), at("command_expired", { commands: ["amounts"] }), at("venue_connected", { venue: "okx" })]), "");
  t("平倉那次的 closing 後來才補在回報上(整台、單一帳戶)也認得", [[undefined, { ...RUN, halt: { halted: true, closing: true, reason: "x", at: new Date(MS + 60000).toISOString() } }], ["okx", { ...RUN, trade_accounts: [{ id: "okx", halt: { halted: true, closing: true, reason: "x", at: new Date(MS + 60000).toISOString() } }] }]]
    .every(([account, rep]) => !note(one, [at("halt", { reason: "x", closing: false, account })], rep)), "");
  t("平倉並解除過期、之後解除了 → 只留標題;同時過期的其他操作照列", !note({ commands: [CU], account: "okx" }, [at("venue_disconnected", { venue: "okx", account: "okx" })]) && note({ commands: [CA, "amounts"] }, [at("resume")]) === "這些也沒有執行：" + DICT.zh["tr.cf.title"] + "。", "");
  const two = { commands: [CU, CA], account: "okx", command_accounts: [{ cmd: CU, account: "okx__a2", name: "短線" }, { cmd: CA, account: "okx", name: "OKX" }] };
  t("一起過期的另一個帳戶寫得出來;舊事件沒有這一欄就不寫", note(two).endsWith("這些也沒有執行：" + DICT.zh["tr.ub.closeGo"] + "（短線）。") && row(DICT, "en", RUN, two).note.endsWith("Also not carried out: " + DICT.en["tr.ub.closeGo"] + " (短線).") && note({ ...two, command_accounts: undefined }).endsWith("：" + DICT.zh["tr.ub.closeGo"] + "。"), note(two));
  t("事件沒帶帳戶、過期的平倉只有一個帳戶:照那個帳戶看", !!note({ commands: [CU, "amounts"], command_accounts: [two.command_accounts[0]] }, [at("resume", { account: "okx" })]) && note({ commands: [CU, "amounts"], command_accounts: [two.command_accounts[0]] }, [at("resume", { account: "okx__a2" })]).startsWith("這些也沒有執行"), "");
}
t("真的有撞到的格子(" + hit + ")", hit === 52, String(hit));
console.log(red ? red + " 紅 / " + n : "ALL PASS " + n); process.exit(red ? 1 : 0);
