// 合約月份已經結算、帳戶還列著的部位:部位列底下與事件列寫同一句,不是平倉失敗(頁首不接「還有部位沒平掉」);帳戶不再列就收掉。
// 機器端那份結果的樣子由 check_settled_month_close.py 釘住。跑法:node tests/check_shell_settled_month.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const read = (f) => fs.readFileSync(path.join(__dirname, f), "utf8"), src = read("../shell/renderer/trade.js");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const box = {}; vm.createContext(box); vm.runInContext(read("../shell/renderer/strings.js").replace(/^const /gm, "var "), box);
const DICT = Object.values(box).find((v) => v && v.zh && v.en);
const fn = (name) => { const i = src.search(new RegExp("^function " + name + "\\(", "m")), line = src.slice(i, src.indexOf("\n", i)); if (i < 0) throw new Error(name + " 不見了");
  return (/\}\s*(?:\/\/.*)?$/.test(line) ? line : src.slice(i, src.indexOf("\n}\n", i) + 2)) + "\n"; };
const F = (LANG) => new Function("t", "LANG", /^const TR_FB_PROD = .*$/m.exec(src)[0] + "\n" + ["trSettledSay", "trSettledRows", "trVenueIds", "trLiveEntry", "trSigned"].map(fn).join("") + "return { trSettledSay, trSettledRows };")(
  (k, v) => Object.entries(v || {}).reduce((s, [a, b]) => s.replace("{" + a + "}", b), DICT[LANG][k]), LANG);
const zh = F("zh"), en = F("en");
ok("那句的繁中與英文", zh.trSettledSay("TXF", "2027-01") === "1 月大台已經結算，不用平倉" && zh.trSettledSay("TMF", "2027-12") === "12 月微台已經結算，不用平倉"
  && en.trSettledSay("MXF", "2027-01") === "The January Mini TAIEX contract has settled. Nothing to close", [zh.trSettledSay("TXF", "2027-01"), en.trSettledSay("MXF", "2027-01")]);
ok("月份或商品讀不懂:整句不出", [["TXF", "2027-13"], ["TXF", null], ["BTCUSDT", "2027-01"], ["toString", "2027-01"], [undefined, "2027-01"]].every((a) => zh.trSettledSay(...a) === null));
const ROW = [{ key: "TXF", venue: "capital", code: "TX2701", month: "2027-01" }], cred = { credentials: true, pair: true, order: true, account: true };
const rep = (positions, o) => Object.assign({ venues: { capital: cred }, account: { venues: { capital: { ok: true, positions } } }, last_flatten: { ok: true, settled: ROW } }, o);
const say = (r) => [...zh.trSettledRows(r)].map((x) => x.join(":")).join();
const HELD = { TX2701: { side: "long", size: 1 } }, WANT = "TXF:1 月大台已經結算，不用平倉";
ok("帳戶還列著那個月份:掛在那一列;全部平倉的結果與對帳快照都認,只寫一次", say(rep(HELD)) === WANT && say(rep(HELD, { last_flatten: null, last_reconcile: { settled: ROW } })) === WANT && say(rep(HELD, { last_reconcile: { settled: ROW } })) === WANT, say(rep(HELD)));
ok("帳戶不再列、只剩別的月份、讀不到:收掉", [rep({}), rep({ TX2702: { side: "long", size: 1 } }), rep(HELD, { account: { venues: { capital: { ok: false, positions: HELD } } } }), rep(HELD, { account: null })].every((r) => say(r) === ""));
ok("舊機器沒有這一欄、欄位壞掉:不出", [null, {}, { settled: "x" }, { settled: [null, 3] }].every((x) => say(rep(HELD, { last_flatten: x })) === ""));
ok("部位列:灰字,不接「請 agent 查原因」", /trSettledRows\(r\)\.forEach\(\(say, key\) => \{\n[^\n]*\n[^\n]*trEl\("span", "pf-note past", say\)\); er\.appendChild\(td\);\n/.test(src));
{ const T = new Function("trEvLevel", "trVenueLabel", "trExUnreachP1", "trSettledSay", fn("trEventText") + "return trEventText;")(() => 3, String, () => false, zh.trSettledSay);
  const row = T("close_settled", { venue: "capital", symbol: "TXF", month: "2027-01" });
  ok("事件列:那句就是標題,一般字、沒有說明", row[0] === "1 月大台已經結算，不用平倉" && row.slice(1).join() === ",3,,,,", row);
  ok("事件列:讀不懂不畫", T("close_settled", { symbol: "TXF" }) === null);
  ok("級別是一般(不進 P1、P2 名單)", !/close_settled/.test(/^const TR_EV_P1 = [\s\S]*?;$/m.exec(src)[0] + /^const TR_EV_P2 = [\s\S]*?;$/m.exec(src)[0]) && !/close_settled/.test(fn("trEvLevel"))); }
process.exit(red ? 1 : 0);
