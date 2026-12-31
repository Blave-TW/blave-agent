// 叫 AI 平倉、那張單沒送出去(manager/close_symbol._send):錯誤列在中文介面出中文、英文介面出英文,不照印機器的原句。
// 機器那句從 close_symbol.py 切出來填值,兩邊改了一邊就紅。
// 跑法:node tests/check_shell_close_not_sent.js(不起 Electron)
const fs = require("fs"), path = require("path"), vm = require("vm");
const ROOT = path.join(__dirname, ".."), read = (...p) => fs.readFileSync(path.join(ROOT, ...p), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  -> " + JSON.stringify(d))); if (!c) red++; };
const src = read("shell", "renderer", "trade.js"), raw = read("shell", "renderer", "strings.js");
const STR = (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")");
const cut = (head) => { const i = src.indexOf(head); if (i < 0) throw new Error("no " + head); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } };
const ctx = { LANG: "zh", BITGET_VERIFIED_MODES: [], BITUNIX_VERIFIED_MODES: [], COINW_VERIFIED_MODES: [], KUCOIN_VERIFIED_MODES: [], SINOPAC_LOCAL_ON: true, PAPER: "paper", trFmt: String, trCcy: () => "USDT" };
ctx.t = (k, v) => Object.entries(v || {}).reduce((s, [a, b]) => s.split("{" + a + "}").join(b), STR[ctx.LANG][k] === undefined ? k : STR[ctx.LANG][k]);
vm.createContext(ctx);
vm.runInContext(["const TR_HL_HALT =", "const TR_REJECT_TEXT =", "const CX_VENUES ="].map((h) => cut(h).replace("const ", "var ")).concat(["trHlTag", "trErrToken", "trPaperTwCashRow", "trPaperSellRow", "trOrderErrParse", "trTwBroker",
  "trVenueKind", "trVenueLabel", "trLevContractSym", "trLevMarginRow", "trOrderErrText"].map((f) => cut("function " + f + "("))).join("\n"), ctx);

const said = /_record_order_error\(sym, ctx\.venue, f"(close_symbol: \{side\} \{sym\} close not sent [^"]*)"\)/.exec(read("manager", "close_symbol.py"));
ok("close_symbol.py 還是用那一句記", !!said);
const row = (side, sym) => ({ symbol: sym, exchange: "bingx", error: (said ? said[1] : "").replace("{side}", side).replace("{sym}", sym) });
const text = (lang, sym, r) => { ctx.LANG = lang; return ctx.trOrderErrText(sym, r.error, r); };
for (const [side, sym] of [["long", "BTCUSDT"], ["short", "1000PEPE-USDT"]]) {
  const r = row(side, sym), zh = text("zh", sym, r), en = text("en", sym, r);
  ok(`中文、${side} ${sym}:逐字,前面帶標的`, zh === sym + " 沒有送出：金額可能低於交易所最低", zh);
  ok(`英文、${side} ${sym}:沒有中文,也不是機器原句`, en === sym + " not sent: the amount may be below the exchange minimum" && !/close_symbol/.test(en), en);
}
{ // 部位表那一行不帶標的:照 trPaintPositions 那兩個 replace
  const m = /trOrderErrText\("", err, le, [^\n]*?\)((?:\.replace\((?:\/(?:[^\/\\]|\\.)*\/), (?:""|\(c\) => c\.toUpperCase\(\))\))+)/.exec(src);
  const line = (lang) => (0, eval)("(x) => x" + (m ? m[1] : ""))(text(lang, "", row("long", "BTCUSDT")));
  ok("部位表那一行:中文從「沒有送出」開始,英文開頭大寫", !!m && line("zh") === "沒有送出：金額可能低於交易所最低" && line("en") === "Not sent: the amount may be below the exchange minimum", m && [line("zh"), line("en")]); }
for (const [n, e, want] of [["交易所回太小的照舊是自己那句", "[order_reject:below_min_size] close_symbol: x", "below_min_size"],
  ["close_symbol 的其他失敗照舊原文", "close_symbol: Binance error -2019: x", undefined], ["別的程式的句子照舊原文", "long BTCUSDT close not sent (nothing closable)", undefined],
  ["後面還有字的照舊原文", "close_symbol: long BTCUSDT close not sent (nothing closable) and more", undefined]]) {
  const p = ctx.trOrderErrParse(e, { symbol: "BTCUSDT", exchange: "bingx" }); ok("對照:" + n, (p ? p.kind : undefined) === want, p); }
console.log(red ? red + " FAILED" : "ALL PASS"); process.exit(red ? 1 : 0);
