/* 外語面幣別(canon pricing §2.2「外語面幣別」;設計 english-currency-2026-11-29 §0、§5)。跑法:node tests/check_shell_currency.js
 *
 * en 每一條帶 TWD／USD／{fx}／{ccy} 的字串都要歸一類,沒歸類的新字串就紅:
 *   W 錢包類(餘額、門檻、AI 超額):不得寫 TWD
 *   C 刷卡那一筆的句子:要寫 TWD(或由 libTwd 帶進 {p})並帶換算括號 {fx}／{fxx}／{fxv}
 *   B 鈕(只寫 TWD,不帶換算)
 *   P 方案價:不得寫死 TWD,幣別走 {ccy}
 *   M 行情、模擬帳戶、交易所計價:不在本規則
 *   L 舊制(時價、v3 前):現行 api 走不到,見清單旁的理由
 * 另外守:zh 不帶 {fx*}／{ccy}／{ph}(zh 畫面零變化);帶 {fx*} 的 key,每個寫死 key 的呼叫行都要傳 fx(t() 遇到沒傳的佔位會印「,」)。 */
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let bad = 0;
const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || !info ? "" : "\n      " + info)); if (!c) bad++; };
const cutFn = (src, n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } return ""; };
const S = eval(fs.readFileSync(path.join(R, "strings.js"), "utf8") + ";STRINGS");

const W = ["mp.billBal", "p3.set.over"];
// 門檻在前(錢包類)、刷的那筆在後(刷卡類):不得有「{lo} TWD」「{a} TWD 時」這種門檻寫 TWD
const WC = ["plan.topupShort", "p3.topupLine", "p3.set.topupTip"];
const C = ["env.open.trial", "pv.d.trial.m", "pv.d.trial.mNoNum", "pv.f.out.m", "pv.e.sub.m", "pv.f.running.m", "pv.f.running.trial", "pv.f.running.trialDue",
  "pv.f.running.due", "pv.f.offer.v3", "pv.f.offer.v3NoNum", "pv.f.noTrial.v3", "pv.f.noTrial.v3NoNum", "p3.h.next", "p3.h.nextY", "p3.h.nextNoNum", "p3.w.wallet",
  "p3.err.paidNoServer", "p3.topped", "p3.toppedNoCard", "p3.a.trialSub", "p3.a.verifyLine", "p3.w.trialCardUsed", "p3.w.trialNoElig", "p3.f.trialConvert", "p3.set.firstV",
  "p3.a.trialSubY", "p3.a.todayCard", "p3.a.todayCardAny", "p3.a.todayWallet", "p3.a.bindPayLine"];
// 金額由 library.js 的 libTwd 帶進 {p}(含 TWD),字串本身不寫幣別
const C_LIB = ["lib.buy.topup", "lib.bb.plain", "lib.bb.needPlan", "lib.bb.due", "lib.bb.gone", "lib.bb.owned", "lib.bb.wallet", "lib.bb.planPart", "lib.bb.planFail",
  "lib.bb.planActive", "lib.bb.renewNote", "lib.bb.trialRenewNote", "lib.pb.doneCard"];
// 策略庫的金額由呼叫端格式化後帶進 {p}／{price}／{balance}(libTwd = TWD、libPriceText／libAmount = 外語面外幣),字串本身不寫幣別
const B_LIB = ["lib.bb.planOk", "lib.bb.planB", "lib.bb.planD", "lib.bb.pay"];   // 鈕:不帶換算
const P_LIB = ["lib.price", "lib.buy.price", "lib.bb.loginBuy"];                  // 列表、詳情、登入前的售價(libPriceText)
const W_LIB = ["lib.pb.doneWallet"];                                              // 從錢包付完那句(外語面 libAmount)
const ROW_LIB = ["lib.bb.planToday"];                                             // 合計列的左標(方案 + 策略兩個整數),金額在右邊那格寫 TWD
// team.j.pay:團隊主機同意框的〔付 N TWD〕。鈕字只寫 TWD、不換算;換算在框裡的明細格(renderer/team.js teamWell,pricing 外語面幣別第 4 點)
const B = ["p3.a.okBindPay", "p3.a.okPay", "p3.s.tot", "p3.h.okPay", "p3.h.okDiff", "p3.h.okBind", "p3.w.reopenOk", "team.j.pay"];
const P = ["pv.d.noTrial.m", "pv.d.plan.m", "p3.a.unit", "p3.a.unitNoNum", "p3.a.unitY"];
const M = ["tr.cfPaperCashOver", "tr.cfPaperCashLeft", "tr.lotsNotionalTip", "tr.txfConfirmRef", "tr.amountAria", "tr.cf.capChanges", "tr.cf.capChangesOne",
  "mg.fxCached", "tr.fxOld", "tr.pick.twdVenue", "lib.currency", "tr.ov.evHlVaultNote", "tm.evHlVaultNote",   // 這兩句:Hyperliquid 金庫存入,交易所帳上的 USDC
  "tr.ov.fxRate", "tr.ov.fxRateAt"];   // 總覽換算用到的匯率
const L = {
  // 時價:方案制(2026-10-12 起)下 api 的 plan.hourly、stop_below 是 null,trade.js 要 v.h && v.m 才出
  "tr.cloud.stoppedBody": "hourly", "tr.cloud.stoppedBody2": "hourly", "tr.cloud.means.3": "hourly",
  // 例外:方案頁停機那格的時價臂(planStopKind hourly = 沒有方案列的舊制機器)沒有 v.h 守門,真有這種機器會印「 TWD an hour」空數字(待確認還有沒有)
  "pv.d.stopped": "hourly, unguarded",
  // 切換前(planMo() 為假):現行 api 給登入者一律帶 data_paths,沒登入的公開價目一律 monthly_billing_active
  "pv.d.plan": "pre-switch", "pv.d.included": "pre-switch", "pv.f.plan": "pre-switch", "pv.f.running": "pre-switch", "pv.f.offer": "pre-switch",
  // data_access billed／none 那一族(另案退役:牽動 app.js、welcome.js、library.js、main.js)
  "pv.d.billed": "data_access billed", "pv.f.billed": "data_access billed", "pv.d.none": "data_access none",
  "data.noBalance": "data_access none", "wd.note.billed": "data_access billed",
};
// 方案狀態橫幅(renderer/planbanner.js;字與網頁 pbn_* 逐字同):key 由 pbnCopy 組("b.payRestart" 接在 "pbn." 後),程式裡沒有整串字面。
// 錢包差額那一句歸錢包、帶 {fx} 的內文句歸刷卡那一筆(下面照同一套規則驗);換算由 pbnParts 補(另有斷言)。鈕字的 USDT 是付款方式,不是金額
const PBN_W = ["pbn.t.renew"];
const PBN_C = Object.keys(S.en).filter((k) => /^pbn\.b\./.test(k) && /\{fx\}/.test(S.en[k]));
const PBN_BTN = ["pbn.btn.payDue", "pbn.btn.topupUsdt", "pbn.btn.payNext"];
const all = [...PBN_W, ...PBN_C, ...PBN_BTN, ...W, ...WC, ...C, ...C_LIB, ...B_LIB, ...P_LIB, ...W_LIB, ...ROW_LIB, ...B, ...P, ...M, ...Object.keys(L)];
const en = S.en, zh = S.zh;
const MONEY = /TWD|USD|\{fx[xv]?\}|\{ccy\}/, FX0 = /\{fx[xv]?\}/;

ok("清單沒有重複的 key", new Set(all).size === all.length, all.filter((k, i) => all.indexOf(k) !== i).join(","));
const unknown = Object.keys(en).filter((k) => MONEY.test(en[k]) && !all.includes(k));
ok("en 帶幣別或換算佔位的字串都已歸類(新字串要先決定是錢包、刷卡、鈕、價格還是行情)", unknown.length === 0, unknown.join(", "));
const gone = all.filter((k) => !(k in en));
const libUnknown = Object.keys(en).filter((k) => /^lib\.(bb|pb|buy)\.|^lib\.price$/.test(k) && /\{(p|price|balance)\}/.test(en[k]) && !all.includes(k));
ok("策略庫帶金額佔位({p}／{price}／{balance})的字串都已歸類(金額由呼叫端格式化,看不到幣別字面)", libUnknown.length === 0, libUnknown.join(", "));
const libLit = [...B_LIB, ...P_LIB, ...W_LIB].filter((k) => k in en && (/TWD|USD/.test(en[k]) || FX0.test(en[k])));
ok("策略庫的鈕、售價、錢包付那句:不寫幣別字面、不帶換算", libLit.length === 0, libLit.join(", "));
ok("清單上的 key 都還在表裡(刪了字串順手從清單拿掉)", gone.length === 0, gone.join(", "));

const has = (k) => k in en;
const FX = /\{fx[xv]?\}/;
const wBad = [...W, ...PBN_W].filter((k) => has(k) && /TWD/.test(en[k]));
ok("錢包類 en 不寫 TWD(" + W.length + " 條)", wBad.length === 0, wBad.join(", "));
// 門檻與單位之間可用不斷行空白(設計審查 auto-topup-screens)
const wcBad = WC.filter((k) => has(k) && (!/\{(lo|a)\}[ \u00a0]USD/.test(en[k]) || /\{lo\}[ \u00a0]TWD/.test(en[k]) || !/TWD\{fx\}/.test(en[k])));
ok("門檻＋儲值句:門檻寫 USD、儲值那筆寫 TWD{fx}(" + WC.length + " 條)", wcBad.length === 0, wcBad.join(", "));
const cBad = [...C, ...PBN_C].filter((k) => has(k) && !(/TWD/.test(en[k]) && FX.test(en[k])));
ok("刷卡那一筆:寫 TWD 並帶換算括號(" + C.length + " 條)", cBad.length === 0, cBad.join(", "));
const clBad = C_LIB.filter((k) => has(k) && (!/\{p\}/.test(en[k]) || !/\{fx\}/.test(en[k]) || /TWD|USD/.test(en[k])));
ok("策略庫刷卡句:{p} 由 libTwd 帶 TWD、字串帶 {fx}、不另寫幣別(" + C_LIB.length + " 條)", clBad.length === 0, clBad.join(", "));
const bBad = B.filter((k) => has(k) && (!/TWD/.test(en[k]) || FX.test(en[k])));
ok("鈕只寫 TWD、不帶換算(" + B.length + " 條)", bBad.length === 0, bBad.join(", "));
const pBad = P.filter((k) => has(k) && (/TWD/.test(en[k]) || !/\{ccy\}/.test(en[k])));
ok("方案價:不寫死 TWD,幣別走 {ccy}(手訂價讀得到寫 USD、讀不到寫 TWD)", pBad.length === 0, pBad.join(", "));

const zhLeak = Object.keys(zh).filter((k) => /\{(fx[xv]?|ccy|ph)\}/.test(zh[k]) && !["tr.amountAria", "tr.cf.capChanges", "tr.cf.capChangesOne"].includes(k));
// 換算括號放哪(設計 AUDIT §5):週期是片語(every 30 days、a year、each period)時,括號緊接在 TWD 金額後;週期是單位(/year)時接在單位後
const fxPos = Object.keys(en).filter((k) => /\{fx[xv]?\}/.test(en[k]) && /(every [^.,]*|a year|each period|a month)\{fx[xv]?\}/.test(en[k]));
ok("換算括號接在 TWD 金額後(週期是片語時不放在週期後面)", fxPos.length === 0, fxPos.join(", "));
ok("zh 不帶 {fx*}／{ccy}／{ph}(zh 畫面不變)", zhLeak.length === 0, zhLeak.join(", "));
ok("lib.fxNote 拿掉了(錢包付時不刷卡,那句不對)", !("lib.fxNote" in en) && !("lib.fxNote" in zh));

// 帶 {fx*} 的 key:寫死 key 的每一行都要傳 fx(planVars 那包 v／tv 已帶 fx、fxx、fxv;p3T 自己補自動儲值那幾句;libBbText 一律帶)。
// planv3.js 純邏輯段只回 [key, vars],換算在畫面那段補(where／付款回程那兩處各有斷言)
const files = fs.readdirSync(R).filter((f) => /\.js$/.test(f) && f !== "strings.js").map((f) => [f, fs.readFileSync(path.join(R, f), "utf8")]);
const p3src = fs.readFileSync(path.join(R, "planv3.js"), "utf8"), libsrc = fs.readFileSync(path.join(R, "library.js"), "utf8");
const autoP3 = (/\[([^\]]*)\]\.includes\(key\) && v\.fx === undefined/.exec(p3src) || [])[1] || "";
const viaBbText = /function libBbText\(l\) \{[\s\S]*?fx, d:/.test(libsrc);
const BBTEXT = ["lib.bb.gone", "lib.bb.owned", "lib.bb.wallet", "lib.bb.planPart", "lib.bb.planFail", "lib.bb.planActive", "lib.pb.doneCard"];
// pvK 組出來的 key(程式裡沒有字面):查組它的那一行
// planv3.js 純邏輯段回的 key(框腳 where、付款回程):換算由畫面段補,下面另有斷言
const FROM_PURE = ["p3.h.next", "p3.h.nextY", "p3.h.nextNoNum", "p3.w.wallet", "p3.w.trialCardUsed", "p3.w.trialNoElig", "p3.a.todayCard", "p3.a.todayCardAny", "p3.a.todayWallet"];
const pure = p3src.slice(p3src.indexOf("/* ── 純邏輯("), p3src.indexOf("/* ── 純邏輯到此"));
const VIA_PVK = { "pv.f.out.m": "pv.f.out", "pv.e.sub.m": "pv.e.sub" };
const leaks = [], unseen = [];
// 每個 key 寫死在哪幾行(planv3.js 純邏輯段除外);行裡要有 need 裡的每個名字之一
function callLines(lit) {
  const out = [];
  for (const [f, src] of files) {
    const a = f === "planv3.js" ? src.indexOf("/* ── 純邏輯(") : -1, z = f === "planv3.js" ? src.indexOf("/* ── 純邏輯到此") : -1;
    let at = 0;
    src.split("\n").forEach((line, i) => {
      const pos = at; at += line.length + 1;
      if ((pos > a && pos < z) || !line.includes(lit) || /^\s*(\/\/|\*)/.test(line)) return;
      out.push([f + ":" + (i + 1), line]);
    });
  }
  return out;
}
const PASSES_V = /, (v|tv|vv|tu)\)|, \{ \.\.\.v, /;
for (const k of Object.keys(en).filter((x) => /\{(fx[xv]?|ph)\}/.test(en[x]) || (/\{ccy\}/.test(en[x]) && !M.includes(x)))) {
  if (autoP3.includes('"' + k + '"') || (viaBbText && BBTEXT.includes(k))) continue;
  if (PBN_C.includes(k)) continue;
  if (FROM_PURE.includes(k)) { if (!pure.includes('"' + k + '"')) unseen.push(k); continue; }
  const lines = VIA_PVK[k] ? callLines('pvK("' + VIA_PVK[k] + '")') : callLines('"' + k + '"');
  if (!lines.length) unseen.push(k);
  lines.forEach(([at, line]) => { if (!/fx|ccy|\bph\b/i.test(line) && !PASSES_V.test(line)) leaks.push(at + " " + k); });
}
ok("帶 {fx*}／{ccy}／{ph} 的字串,寫死 key 的呼叫行都有傳值", leaks.length === 0, leaks.join("\n      "));
{ const pb = fs.readFileSync(path.join(R, "planbanner.js"), "utf8"), amt = [...Object.keys(en).filter((k) => /^pbn\./.test(k) && /TWD|USD/.test(en[k]) && !PBN_BTN.includes(k))];
  ok("方案狀態橫幅:帶金額的 " + amt.length + " 句都已歸類(17 句刷卡那一筆帶 {fx}、1 句錢包差額);{fx} 由 pbnParts 接 p3FxHand、差額走 fxWallet;鈕字不帶金額佔位",
    PBN_C.length === 17 && amt.every((k) => PBN_C.includes(k) || PBN_W.includes(k)) && /k\[1\] === "fx"\) return \{ text: p3FxHand\(v\.p\)/.test(pb) && /fxWallet\(v\.s, true\)/.test(pb) && PBN_BTN.every((k) => !/\{/.test(en[k])), [PBN_C.length, amt.length]); }
ok("帶 {fx*} 的字串都找得到呼叫行(找不到 = 這支 check 沒驗到,要補進 VIA_PVK 或上面的豁免)", unseen.length === 0, unseen.join(", "));
// zh 的佔位 en 沒有的(例 lib.buy.topup 的 {price}):呼叫行要照樣傳,否則 zh 印出字面 {price}
const ph = (x) => new Set([...String(x || "").matchAll(/\{(\w+)\}/g)].map((m) => m[1]));
const zhMiss = [];
for (const k of all.filter((x) => x in zh && x in en)) {
  const extra = [...ph(zh[k])].filter((n) => !ph(en[k]).has(n));
  if (!extra.length) continue;
  const lines = callLines('"' + k + '"');
  lines.forEach(([at, line]) => extra.forEach((n) => { if (!new RegExp("[{,]\\s*" + n + "\\s*[,:}]").test(line) && !PASSES_V.test(line)) zhMiss.push(at + " " + k + " {" + n + "}"); }));
}
ok("planv3 畫面段替純邏輯回的那幾句補換算:框腳 where、付款回程結果句、方案框鈕上方那句",
  /m\.where\.map\(\(w\) => p3T\(w\.key, Object\.assign\(\{ fx:/.test(p3src) && /const text = \(\) => p3T\(v\.key, Object\.assign\(\{ fx \}, v\.vars\)\)/.test(p3src)
  && /p3T\(ps\[0\], Object\.assign\(\{ p: m\.price, fx: p3FxHand\(m\.price\) \}, ps\[1\]\)\)/.test(p3src));
ok("策略庫不講自動儲值(libBbTopup、lib.bb.topup、plan.topupShort 都不在 library.js);方案框那句 p3.topupLine 由 p3T 補 {fx}、門檻與金額讀 ai_credit",
  !/libBbTopup|lib\.bb\.topup|plan\.topupShort/.test(libsrc) && autoP3.includes('"p3.topupLine"') && !/"p3\.topupTip"|"p3\.low\.then"/.test(autoP3)
  && /p3T\("p3\.topupLine", \{ lo: ac\.auto_topup_min, a: ac\.auto_topup_amount \}\)/.test(p3src));
ok("zh 字串多出來的佔位(en 改寫後沒有的),呼叫行照樣傳", zhMiss.length === 0, zhMiss.join("\n      "));
console.log(bad ? `\n${bad} 項沒過` : "\nALL PASS");
process.exit(bad ? 1 : 0);
