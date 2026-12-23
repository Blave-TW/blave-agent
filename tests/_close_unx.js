// 帳戶對不上時,平倉沒做成的列要寫的整句(designer close-rows-review-2026-12-23 §1,zh／en 逐字)。兩個 repo 同一份(網頁 tests/_close_unx.js)。
// 列型 → { here: 對不上那家, other: 同一個暫停裡的別家, fact: [事件列 here, 事件列 other] };null = 不換
const B = { zh: { capital: "群益", president: "統一", sinopac: "永豐" }, en: { capital: "Capital", president: "President", sinopac: "SinoPac" } };
const T = {
  zh: {
    queued_open: ["這次沒有再送：{b}上一筆平倉還在等開盤。{at} 前不要自己平倉。"],
    no_record: ["沒替{b}平倉：讀不到先前的下單紀錄。{at} 前不要自己平倉。"],
    no_report: ["{b}還沒回報平倉有沒有成交。先到{b}核對。", "{b}還沒回報平倉有沒有成交。要平就到券商看過委託再平。", "{b}還沒回報平倉有沒有成交。"],
    queued: ["沒替{b}平倉：上一筆平倉還在等回報。先到{b}核對。", "沒替{b}平倉：上一筆平倉還在等回報。要平就到券商看過委託再平。", "沒替{b}平倉：上一筆平倉還在等回報。"],
    snapshot_lag: ["沒替{b}平倉：還沒讀到最新的部位。先到{b}核對。", "沒替{b}平倉：還沒讀到最新的部位。要平就到券商看過委託再平。", "沒替{b}平倉：還沒讀到最新的部位。"],
    ended: ["這次沒有再送：{b}上一筆平倉沒有成交。先到{b}核對。", "這次沒有再送：{b}上一筆平倉沒有成交，部位還在。", "這次沒有再送：{b}上一筆平倉沒有成交。", "這次沒有再送：{b}上一筆平倉沒有成交，部位還在。"],
    no_fill_open: ["{b}這筆平倉沒有成交。先到{b}核對。", "{b}這筆平倉沒有成交，部位還在。", "{b}這筆平倉沒有成交。", "{b}這筆平倉沒有成交，部位還在。"],
    no_fill: ["{b}這筆平倉沒有成交。先到{b}核對。", "{b}這筆平倉沒有成交，部位還在。要平就到券商平倉。", "{b}這筆平倉沒有成交。", "{b}這筆平倉沒有成交，部位還在。"],
    fail: ["{b}的平倉沒有完成，部位可能還在。先到{b}核對。", "{b}的平倉沒有完成，部位可能還在。到{b}看過再平。", "{b}的平倉沒有完成，部位可能還在。"],
    failAny: "平倉沒有完成，部位可能還在。先核對帳戶。",
    unconfirmed: "有一筆單結果不明，不在這次平倉裡。不要自己下單，告訴 agent 成交多少。",
    filled: "這筆單已成交、已記進帳本。",
  },
  en: {
    queued_open: ["Not sent again: the last close on {b} is waiting for the open. Don’t close the position yourself before {at} (Taiwan time)."],
    no_record: ["Not closed on {b}: Blave can’t read its record of earlier orders. Don’t close the position yourself before {at} (Taiwan time)."],
    no_report: ["{b} hasn’t reported whether the close filled. Check at {b} first.", "{b} hasn’t reported whether the close filled. To close it, check your orders at your broker first.", "{b} hasn’t reported whether the close filled."],
    queued: ["Not closed on {b}: the last close there is not reported yet. Check at {b} first.", "Not closed on {b}: the last close there is not reported yet. To close it, check your orders at your broker first.", "Not closed on {b}: the last close there is not reported yet."],
    snapshot_lag: ["Not closed on {b}: Blave hasn’t read the latest positions yet. Check at {b} first.", "Not closed on {b}: Blave hasn’t read the latest positions yet. To close it, check your orders at your broker first.", "Not closed on {b}: Blave hasn’t read the latest positions yet."],
    ended: ["Not sent again: the last close on {b} didn’t fill. Check at {b} first.", "Not sent again: the last close on {b} didn’t fill, so the position is still open.", "Not sent again: the last close on {b} didn’t fill.", "Not sent again: the last close on {b} didn’t fill, so the position is still open."],
    no_fill_open: ["The close on {b} didn’t fill. Check at {b} first.", "The close on {b} didn’t fill, so the position is still open.", "The close on {b} didn’t fill.", "The close on {b} didn’t fill, so the position is still open."],
    no_fill: ["The close on {b} didn’t fill. Check at {b} first.", "The close on {b} didn’t fill, so the position is still open. To close it, use your broker.", "The close on {b} didn’t fill.", "The close on {b} didn’t fill, so the position is still open."],
    fail: ["The close on {b} didn’t finish. Positions may still be open. Check at {b} first.", "The close on {b} didn’t finish. Positions may still be open. Check at {b} before closing there.", "The close on {b} didn’t finish. Positions may still be open."],
    failAny: "The close didn’t finish. Positions may still be open. Check your account first.",
    unconfirmed: "An order here has an unknown outcome and was left out of this close. Don’t trade it yourself: tell your agent how much filled.",
    filled: "It filled and is in the book.",
  },
};
T.zh.no_report_soon = T.zh.no_report; T.en.no_report_soon = T.en.no_report;
// 部位表 at = "here"／"other";事件列 at = "here-ev"／"other-ev"。不換的列型回 null
function want(lang, kase, at, broker, hm) {
  const x = Object.prototype.hasOwnProperty.call(T[lang], kase) ? T[lang][kase] : null; if (!x) return null;
  const ev = /-ev$/.test(at), other = /^other/.test(at);
  const s = x.length === 1 ? x[0] : ev ? (other && x[3]) || x[2] : x[other ? 1 : 0];
  return s.split("{b}").join(B[lang][broker]).split("{at}").join(hm);
}
// 部位表的顏色(§2):紅 = 現在就要處理;其餘灰,過了可以再按的時間一律紅
const RED = ["no_report", "no_report_soon", "queued", "snapshot_lag", "no_fill", "identity"];
module.exports = { want, T, B, RED };
