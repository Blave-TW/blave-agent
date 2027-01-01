// 暫停中、平倉沒做成、部位讀回來還開著 → 頁首與帳戶表那一列接「還有部位沒平掉」(designer close-rows-review-2026-12-23 §7.1)。
// 平掉、讀不到部位、有對不上時不接。列是真的機器端產出(tests/fixtures/close_rows_mismatch.json);網頁同一組情境在 check_pf_left_open.js。
const fs = require("fs"), path = require("path"), vm = require("vm");
const read = (f) => fs.readFileSync(path.join(__dirname, f), "utf8");
const src = read("../shell/renderer/trade.js"), FIX = JSON.parse(read("fixtures/close_rows_mismatch.json")).rows.filter((r) => !r.report.halt.park_mismatch);   // 機器自己掛的那幾格一定有對不上
let red = 0, n = 0; const t = (m, ok, d) => { n++; if (!ok) { console.log("FAIL  " + m + "\n      " + d); red++; } };
const box = {}; vm.createContext(box); vm.runInContext(read("../shell/renderer/strings.js").replace(/^const /gm, "var "), box);
const DICT = Object.values(box).find((v) => v && v.zh && v.en);
const fn = (name) => { const m = new RegExp("^(?:async )?function " + name + "\\(", "m").exec(src); if (!m) throw new Error(name + " 不見了"); const line = src.slice(m.index, src.indexOf("\n", m.index));
  return (/\}\s*(?:\/\/.*)?$/.test(line) ? line : src.slice(m.index, src.indexOf("\n}\n", m.index) + 2)) + "\n"; };
const cst = (name) => { const m = new RegExp("^(?:const|let) " + name + " = [\\s\\S]*?;[ \\t]*(?://.*)?\\n", "m").exec(src); if (!m) throw new Error(name + " 不見了"); return m[0]; };
const FNS = ["trBookKind", "trBookLevel", "trCloseLeft", "trHeadLeft", "trAcctLens", "trMulti", "trUnxRows", "trHaltUnexplained", "trHaltPark", "trVenueIds", "trLiveEntry", "trMs", "trIsCloseAll", "trCloseDeferred", "trBook", "trLivePositions", "trTwBroker", "trTwFutCanon", "trCanonSym", "trSigned", "trOwnBook", "trTwOutside", "trTwParked", "trNoUnconfirmed", "trParkAcct", "trParkEnds", "trCapitalCanon", "trCanonKey", "trLiveOrderErrs", "trRouteHeld", "trQuotaRow", "trQuotaOut", "trSamePark", "trTxfSpec", "trTwFutVenue", "trRowAcct", "trAcctVenue", "trAllocCol", "trAcctLegacy", "trAcctList", "trAcctNameClean", "trAcctFillNames", "trAcctSeq", "trAllocNames", "trAcctStartKind", "trWholeStop", "trRestartUnconfirmed", "trAcctSilent", "trRecInfos", "trStartOne", "trAcctHaltIn"];
const CST = ["TR_SILENT_MS", "TR_SHORT_HEAD", "TR_ROUTE_HELD", "trRouteWhole", "trTaipeiDay", "TR_CLOSE_ALL_RE", "trCloseResumed", "TR_STALE_MS", "TR_TXF_SPECS", "SINOPAC_LOCAL_ON", "TR_DEFER_CANCEL_RE", "TR_ACCT_SCOPED_RE", "TR_ACCT_ID_RE", "TR_CAPITAL_PREFIX", "TR_TWFUT_RE"];
const PAUSED = DICT.zh["tr.head.pausedAll"], OLD = DICT.zh["tr.head.pausedKeep"];
let alert = "";
const F = new Function("t", "TR", "trHeadAlert", CST.map(cst).join("") + FNS.map(fn).join("") + "return { trCloseLeft, trHeadLeft, trAcctLens };")((k) => DICT.zh[k], {}, () => alert);
const later = (s, sec) => new Date(Date.parse(s) + sec * 1000).toISOString();
// 機器端產出沒帶讀帳(account.json);補上這家讀回來的部位。時間都晚於那次暫停
const rep = (r, o) => { const q = Object.assign({ pos: r.report.last_reconcile.actual, ok: true, book: true }, o), v = r.venue, calm = Object.assign({}, r.report.halt); delete calm.unexplained; delete calm.park_mismatch;
  return Object.assign({}, r.report, { halt: Object.assign(calm, q.halt), account: { read_at: later(calm.at, 60), venues: { [v]: { ok: q.ok, equity: 1, currency: "TWD", positions: q.pos } } },
    last_reconcile: Object.assign({}, r.report.last_reconcile, { ts: later(calm.at, q.late || 30) }, q.book === true ? {} : { ledger: q.book === 0 ? { TMF: { side: "long", size: 0, exchange: v } } : {} }) }, q.more); };
const left = (r, o) => F.trCloseLeft(rep(r, o));
const head = (r, o, text) => F.trHeadLeft(text || PAUSED, rep(r, o));
for (const r of FIX) {
  t(r.id + ":部位還開著 → 接", head(r) === "已暫停，停損也不執行 · 還有部位沒平掉", head(r));
  t(r.id + ":平掉了、讀不到部位、還沒讀完、還有對不上 → 不接", !left(r, { pos: {} }) && !left(r, { ok: false }) && !left(r, { ok: false, late: 90 }) && !left(r, { pos: null, late: 90 })
    && !left(r, { halt: { unexplained: [{ park_id: "p", venue: r.venue, symbol: "TMF" }] } }) && !left(r, { halt: { park_mismatch: { park_id: null, venue: r.venue, symbol: "TMF" } } }),
    JSON.stringify([left(r, { pos: {} }), left(r, { ok: false }), left(r, { pos: null })]));
  t(r.id + ":沒在暫停、失敗是上一次暫停之前的、部位不在 Blave 的紀錄裡 → 不接", !left(r, { halt: { halted: false } }) && !left(r, { halt: { at: later(r.report.halt.at, 40) } }) && !left(r, { book: false }) && !left(r, { book: 0 }), "");
}
const one = FIX.find((r) => r.venue === "sinopac");
t("平倉停損照常的舊機器:換掉後半句,不並排", head(one, {}, OLD) === "已暫停 · 還有部位沒平掉", head(one, {}, OLD));
t("其他頁首句(有原因行、點名帳戶、沒有平倉失敗)一字不動", ["已暫停 · R", "已暫停", ""].every((x) => F.trHeadLeft(x, rep(one)) === x) && head(one, { more: { order_errors: [] } }) === PAUSED, "");
alert = DICT.zh["tr.ov.evCloseAllFailAny"]; t("剛按完的紅字已經講平倉沒有完成:不接,不講兩次;別的失敗句照接", head(one) === PAUSED && (alert = "別的") && head(one) !== PAUSED, ""); alert = "";
// 加密、模擬整家沒平成的 "*":部位表不掛那一列,頁首照樣要講
{ const star = (ex, sym) => { const at = "2026-12-23T04:43:35+00:00", pos = { [sym]: { side: "long", size: 5 } };
    return { venue: ex, report: { venues: { [ex]: { credentials: true, pair: true, order: true, account: true } }, halt: { halted: true, at, freeze: true, holds_all: true }, self_ledger: true, orders: [],
      order_errors: [{ ts: "2026-12-23T04:43:36.1", symbol: "*", exchange: ex, error: "close-all: x" }], last_reconcile: { ts: at, actual: pos, target: {}, ledger: { [sym]: { side: "long", size: 5 } } } } }; };
  t("整家沒平成:加密、模擬、台指期都接;平掉就消失", ["binance", "paper"].every((x) => left(star(x, "BTCUSDT")) && !left(star(x, "BTCUSDT"), { pos: {} })) && left(star("capital", "TMF")) && !left(star("capital", "TMF"), { pos: {} }), ""); }
// 平倉途中按了啟動下單、剩下沒平的(reason resumed)不是平倉失敗;同一份裡還有別的沒平成才接
{ const mark = (rs) => ({ more: { order_errors: rs.flatMap((x) => one.report.order_errors.map((e) => { const y = Object.assign({}, e, { symbol: "*", error: "close-all: x" }, x ? { reason: x } : {}); delete y.kind; if (!x) delete y.reason; return y; })) } });
  t("沒平掉的只剩中途按了啟動下單的 → 不接;還有別的原因 → 接", !left(one, mark(["resumed"])) && left(one, mark(["resumed", null])), ""); }
// 群益:Blave 那個月份已經不在、用戶自己有別的月份。讀帳較新時帳戶那格是用戶的口數 → 接;快照較新時靠 outside 補上同一個數,不能變成不接
{ const cap = { venue: "capital", report: Object.assign({}, one.report, { venues: { capital: one.report.venues.sinopac }, order_errors: [{ ts: later(one.report.halt.at, 1), symbol: "*", exchange: "capital", error: "close-all: x" }] }) };
  const at = one.report.halt.at, lr = (sec, o) => ({ more: { last_reconcile: Object.assign({ ts: later(at, sec), target: {}, actual: {}, ledger: { TMF: { side: "long", size: 1, exchange: "capital" } } }, o) }, pos: { TM2702: { side: "long", size: 2 } } });
  const o = { outside: { capital: { TMF: 2 } } };
  t("用戶自己有別的月份:讀帳與快照誰較新都一樣;舊機器沒有 outside 照舊", left(cap, lr(30, o)) && left(cap, lr(90, o)) && !left(cap, lr(90, {})), JSON.stringify([left(cap, lr(30, o)), left(cap, lr(90, o)), left(cap, lr(90, {}))])); }
// 多帳戶:帳戶表那一列只看自己的;全部帳戶的頁首 = 有一個成立
{ const S = one.report, id = (x, o) => Object.assign({ id: x, name: x, bound: true, halt: { halted: false }, last_reconcile: Object.assign({}, S.last_reconcile, { ts: later(S.halt.at, 30) }) }, o);
  const multi = (halt, errAcct, b) => Object.assign({}, rep(one), { caps: ["multi_account"], halt, trade_accounts: [id("sinopac", {}), id("sinopac__a2", b)], venues: { sinopac: one.report.venues.sinopac, sinopac__a2: one.report.venues.sinopac },
    account: { read_at: later(S.halt.at, 60), venues: { sinopac: { ok: true, equity: 1, positions: S.last_reconcile.actual }, sinopac__a2: { ok: true, equity: 1, positions: S.last_reconcile.actual } } },
    order_errors: S.order_errors.map((e) => Object.assign({}, e, { account: errAcct })) });
  const h = rep(one).halt, see = (x) => [F.trCloseLeft(F.trAcctLens(x, "sinopac")), F.trCloseLeft(F.trAcctLens(x, "sinopac__a2")), F.trCloseLeft(x)].join();
  t("多帳戶整台暫停:只有平倉沒做成的那個帳戶", see(multi(h, "sinopac__a2")) === "false,true,true", see(multi(h, "sinopac__a2")));
  t("只停一個帳戶:看它自己的暫停", see(multi({ halted: false }, "sinopac__a2", { halt: h })) === "false,true,true" && see(multi({ halted: false }, "sinopac", { halt: h })) === "false,false,false", see(multi({ halted: false }, "sinopac__a2", { halt: h })));
  t("…別的帳戶對不上:整台暫停時頁首已經叫人先核對,都不接", see(multi(h, "sinopac__a2", { halt: Object.assign({}, h, { unexplained: [{ park_id: "p", venue: "sinopac", symbol: "TMF" }] }) })) === "false,false,false", ""); }
// 那個月份已經結算(last_flatten.settled):沒有東西要平。結算那次本身不寫失敗列;同一次暫停裡更早的失敗列也不再算,之後的、同一次裡還有別的月份沒平成的照算
{ const cap = { venue: "capital", report: Object.assign({}, one.report, { venues: { capital: one.report.venues.sinopac }, order_errors: [{ ts: later(one.report.halt.at, 5), symbol: "TMF", exchange: "capital", error: "close-all: x" }],
    last_reconcile: Object.assign({}, one.report.last_reconcile, { actual: { TMF: { side: "long", size: 1, exchange: "capital" } }, ledger: { TMF: { side: "long", size: 1, exchange: "capital" } } }) }) };
  const lf = (sec, o) => ({ pos: { TM2701: { side: "long", size: 1 } }, more: Object.assign({ last_reconcile: Object.assign({ ts: later(one.report.halt.at, 30) }, { target: {}, actual: cap.report.last_reconcile.actual, ledger: cap.report.last_reconcile.ledger }),
    last_flatten: { ok: true, started_at: Date.parse(later(one.report.halt.at, sec)) / 1000, unclosed: [], settled: [{ key: "TMF", venue: "capital", code: "TM2701", month: "2027-01" }] } }, o) });
  const open = lf(20); open.more.last_flatten.unclosed = [{ key: "TMF", venue: "capital" }];
  const none = lf(20); delete none.more.last_flatten.settled;
  const got = [left(cap, none), left(cap, lf(20)), left(cap, lf(2)), left(cap, open), left(cap, lf(20, { order_errors: [] }))];
  t("已經結算的那一口不算沒平掉", got.join() === "true,false,true,true,false", got.join()); }
t("頁首與帳戶表那一列真的經過這裡", /p = hs \? P\(w, null, trHeadLeft\(hs\.text, sc \? trAcctLens\(r, sc\.id\) : r\)\)/.test(fn("trStateParts")) && /v\.word === "paused" && err !== t\("tr\.ov\.evCloseAllFailAny"\) && trCloseLeft\(trAcctLens\(r, a\.id\)\) \? " · " \+ t\("tr\.head\.leftOpen"\)/.test(fn("trAcctTblRows")), "");
console.log(red ? red + " 紅 / " + n : "ALL PASS " + n); process.exit(red ? 1 : 0);
