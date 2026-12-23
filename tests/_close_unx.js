// 平倉沒做成的列要寫的整句(designer close-rows-review-2026-12-23 §1、§7.2,zh／en 逐字)。兩個 repo 同一份(網頁 tests/_close_unx.js)。
// N = 一般句(沒有對不上,或對不上的是同一個暫停裡的別家);T = 帳戶對不上的那一家:[部位表整句, 事件列 here, 事件列 other],一格的三處同一句、沒列的不換
const B = { zh: { capital: "群益", president: "統一", sinopac: "永豐" }, en: { capital: "Capital", president: "President", sinopac: "SinoPac" } };
const N = {
  zh: {
    wait_open: "{b}已收到平倉單，{open} 開盤後才知道有沒有成交。{at} 前不要再按，也不要自己平倉。",
    wait_open_unknown: "平倉單已送出，{open} 開盤後才知道{b}有沒有成交。{at} 前不要再按，也不要自己平倉。",
    queued_open: "這次沒有再送：{b}上一筆平倉還在等開盤。{at} 前不要自己平倉，之後部位還在，再到{b} app 平掉。",
    no_record: "沒替{b}平倉：讀不到先前的下單紀錄。{at} 前不要自己平倉，之後部位還在，再到{b} app 平掉。",
    no_report: "{b}還沒回報平倉有沒有成交。到{b} app 看過委託再平。",
    queued: "沒替{b}平倉：上一筆單的結果還沒確定。到{b} app 看過委託再平。",
    snapshot_lag: "沒替{b}平倉：還沒讀到最新的部位。到{b} app 看過委託再平。",
    ended: "這次沒有再送：{b}上一筆平倉沒有成交，部位還在。{open} 開盤後到{b} app 平掉。",
    no_fill_open: "{b}這筆平倉沒有成交，部位還在。{open} 開盤後到{b} app 平掉。",
    no_fill: "{b}這筆平倉沒有成交，部位還在。到{b} app 平掉。",
    fail: "{b}的平倉沒有完成，部位可能還在。到{b} app 看過委託再平。",
    failAny: "平倉沒有完成，部位可能還在。到交易所或券商 app 看過委託再平。",
    failPaper: "平倉沒有完成，部位可能還在。跟 agent 說要平倉。",
    failBinance: "Binance 的平倉沒有完成，部位可能還在。到 Binance app 看過委託再平。",
  },
  en: {
    wait_open: "{b} has the close order, but you won’t know if it filled until the {open} open (Taiwan time). Don’t press again or close the position yourself before {at}.",
    wait_open_unknown: "The close order was sent, but you won’t know if {b} filled it until the {open} open (Taiwan time). Don’t press again or close the position yourself before {at}.",
    queued_open: "Not sent again: the last close on {b} is waiting for the open. Don’t close it yourself before {at} (Taiwan time). If it’s still open after that, close it in {b}’s app.",
    no_record: "Not closed on {b}: Blave can’t read its record of earlier orders. Don’t close the position yourself before {at} (Taiwan time). If it’s still open after that, close it in {b}’s app.",
    no_report: "{b} hasn’t reported whether the close filled. Check your orders in {b}’s app before closing there.",
    queued: "Not closed on {b}: the last order’s result isn’t confirmed yet. Check your orders in {b}’s app before closing there.",
    snapshot_lag: "Not closed on {b}: Blave hasn’t read the latest positions yet. Check your orders in {b}’s app before closing there.",
    ended: "Not sent again: the last close on {b} didn’t fill, so the position is still open. After the {open} open (Taiwan time), close it in {b}’s app.",
    no_fill_open: "The close on {b} didn’t fill, so the position is still open. After the {open} open (Taiwan time), close it in {b}’s app.",
    no_fill: "The close on {b} didn’t fill, so the position is still open. Close it in {b}’s app.",
    fail: "The close on {b} didn’t finish. Positions may still be open. Check your orders in {b}’s app before closing there.",
    failAny: "The close didn’t finish. Positions may still be open. Check your orders in your exchange or broker app before closing there.",
    failPaper: "The close didn’t finish. Positions may still be open. Ask your agent to close them.",
    failBinance: "The close on Binance didn’t finish. Positions may still be open. Check your orders in Binance’s app before closing there.",
  },
};
const T = {
  zh: {
    queued_open: ["這次沒有再送：{b}上一筆平倉還在等開盤。{at} 前不要自己平倉。"],
    no_record: ["沒替{b}平倉：讀不到先前的下單紀錄。{at} 前不要自己平倉。"],
    no_report: ["{b}還沒回報平倉有沒有成交。先到{b}核對。", "{b}還沒回報平倉有沒有成交。"],
    queued: ["沒替{b}平倉：上一筆單的結果還沒確定。先到{b}核對。", "沒替{b}平倉：上一筆單的結果還沒確定。"],
    snapshot_lag: ["沒替{b}平倉：還沒讀到最新的部位。先到{b}核對。", "沒替{b}平倉：還沒讀到最新的部位。"],
    ended: ["這次沒有再送：{b}上一筆平倉沒有成交。先到{b}核對。", "這次沒有再送：{b}上一筆平倉沒有成交。", "這次沒有再送：{b}上一筆平倉沒有成交，部位還在。"],
    no_fill_open: ["{b}這筆平倉沒有成交。先到{b}核對。", "{b}這筆平倉沒有成交。", "{b}這筆平倉沒有成交，部位還在。"],
    no_fill: ["{b}這筆平倉沒有成交。先到{b}核對。", "{b}這筆平倉沒有成交。", "{b}這筆平倉沒有成交，部位還在。"],
    fail: ["{b}的平倉沒有完成，部位可能還在。先到{b}核對。", "{b}的平倉沒有完成，部位可能還在。"],
    failAny: "平倉沒有完成，部位可能還在。先核對帳戶。",
    unconfirmed: "有一筆單結果不明，不在這次平倉裡。不要自己下單，告訴 agent 成交多少。",
    filled: "這筆單已成交、已記進帳本。",
  },
  en: {
    queued_open: ["Not sent again: the last close on {b} is waiting for the open. Don’t close the position yourself before {at} (Taiwan time)."],
    no_record: ["Not closed on {b}: Blave can’t read its record of earlier orders. Don’t close the position yourself before {at} (Taiwan time)."],
    no_report: ["{b} hasn’t reported whether the close filled. Check at {b} first.", "{b} hasn’t reported whether the close filled."],
    queued: ["Not closed on {b}: the last order’s result isn’t confirmed yet. Check at {b} first.", "Not closed on {b}: the last order’s result isn’t confirmed yet."],
    snapshot_lag: ["Not closed on {b}: Blave hasn’t read the latest positions yet. Check at {b} first.", "Not closed on {b}: Blave hasn’t read the latest positions yet."],
    ended: ["Not sent again: the last close on {b} didn’t fill. Check at {b} first.", "Not sent again: the last close on {b} didn’t fill.", "Not sent again: the last close on {b} didn’t fill, so the position is still open."],
    no_fill_open: ["The close on {b} didn’t fill. Check at {b} first.", "The close on {b} didn’t fill.", "The close on {b} didn’t fill, so the position is still open."],
    no_fill: ["The close on {b} didn’t fill. Check at {b} first.", "The close on {b} didn’t fill.", "The close on {b} didn’t fill, so the position is still open."],
    fail: ["The close on {b} didn’t finish. Positions may still be open. Check at {b} first.", "The close on {b} didn’t finish. Positions may still be open."],
    failAny: "The close didn’t finish. Positions may still be open. Check your account first.",
    unconfirmed: "An order here has an unknown outcome and was left out of this close. Don’t trade it yourself: tell your agent how much filled.",
    filled: "It filled and is in the book.",
  },
};
// 部位表 at = "here"／"other"("other" 與沒有對不上都是一般句);事件列 at = "here-ev"／"other-ev"。設計師的表沒有這一型(登不進群益)或不換 → null
function want(lang, kase, at, broker, hm, open) {
  const has = (o) => Object.prototype.hasOwnProperty.call(o[lang], kase), ev = /-ev$/.test(at), x = has(T) ? T[lang][kase] : null;
  const s = at === "other" || !x ? (!ev && has(N) ? N[lang][kase] : null) : x.length === 1 || !ev ? x[0] : (at === "other-ev" && x[2]) || x[1];
  return s === null ? null : s.split("{b}").join(B[lang][broker]).split("{at}").join(hm).split("{open}").join(open);
}
// 過了 {at}、部位還開著要不要換成「平倉沒有完成」:還沒回報的(C1、D1)句子裡沒有時間,不換
const lapses = (kase, row) => !!row.until && ["no_report", "queued", "identity"].indexOf(kase) < 0;
// 部位表的顏色(§2):紅 = 現在就要處理;其餘灰,過了可以再按的時間一律紅
const RED = ["no_report", "queued", "snapshot_lag", "no_fill", "identity"];
// 叫用戶去平、卻沒叫他先看委託的句子。同一家還有單在排(等開盤)時不可以出現:照做會平兩次,開盤那張再成交就變反向部位
const bareClose = (text) => /平掉|再平|close (?:it|them) in|before closing/i.test(text) && !/看過委託|Check your orders/.test(text);
module.exports = { want, lapses, bareClose, N, T, B, RED };
