// 台指期平倉沒做成的那幾列(manager/flatten._held_row、_no_report_row、_no_fill_row 寫的樣子),給各支測試共用。
// 每一格:名字、券商、列、是哪一種(api notify.close_case 的鍵;null = 不是這幾種)、舊畫面本來就認得的原因、級別。
// 2027-01-14(四)14:55 台灣時間按的:15:00 開盤(OPEN),15:11 可以再按(AT)
const OPEN = 1799910000, AT = 1799910660, PRESSED = "2027-01-14T06:55:00.000000";
const ALL = ["capital", "president", "sinopac"], TWO = ["president", "sinopac"];
const pre = { open: OPEN, until: AT };
const CU = "close_unconfirmed", MC = "manual_close_required";
const DEF = [
  ["A", CU, { reason: "wait_open", ...pre, accepted: true }, ALL, "wait_open", 2],
  ["A 沒回覆收到", CU, { reason: "wait_open", ...pre, accepted: false }, ALL, "wait_open_unknown", 2],
  ["A 沒帶 accepted", CU, { reason: "wait_open", ...pre }, ALL, "wait_open_unknown", 2],
  ["B", MC, { reason: "queued", ...pre }, ALL, "queued_open", 3],
  ["C1", CU, { reason: "no_report", until: AT }, ALL, "no_report", 1],
  ["C2", CU, { reason: "no_report" }, ALL, "no_report", 1],
  ["E", MC, { reason: "ended", ...pre }, TWO, "ended", 2],
  ["F", MC, { reason: "no_record", ...pre }, ALL, "no_record", 2],
  ["G1", MC, { reason: "no_fill", ...pre }, TWO, "no_fill_open", 2],
  ["G2", MC, { reason: "no_fill" }, TWO, "no_fill", 1],
  // 本來就認得的
  ["D1", MC, { reason: "queued", until: AT }, ALL, null, 1, "queued"],
  ["D1 沒有時間", MC, { reason: "queued" }, ALL, null, 1, "queued"],
  ["D2", MC, { reason: "snapshot_lag" }, ALL, null, 1, "snapshot_lag"],
  ["身分", MC, { reason: "identity" }, ["capital"], null, 1, "identity"],
  ["舊機沒帶 reason", MC, {}, ["capital"], null, 1, "identity"],
  // 認不得:照舊當一般下單失敗,不猜
  ["群益沒有 ended", MC, { reason: "ended", ...pre }, ["capital"], null, null],
  ["群益沒有 no_fill", MC, { reason: "no_fill" }, ["capital"], null, null],
  ["ended 少了 open", MC, { reason: "ended", until: AT }, TWO, null, null],
  ["no_record 少了 until", MC, { reason: "no_record", open: OPEN }, ALL, null, null],
  ["no_fill 只有 until", MC, { reason: "no_fill", until: AT }, TWO, null, null],
  ["queued 只有 open(統一、永豐)", MC, { reason: "queued", open: OPEN }, TWO, null, null],
  ["wait_open 少了 until", CU, { reason: "wait_open", open: OPEN }, ALL, null, null],
  ["wait_open 時間是 true", CU, { reason: "wait_open", open: true, until: true }, ALL, null, null],
  ["no_report 帶了 open", CU, { reason: "no_report", ...pre }, ALL, null, null],
  ["沒看過的 reason", CU, { reason: "new_one", ...pre }, ALL, null, null],
  ["時間大到不合理", MC, { reason: "no_record", open: 4102444800, until: 4102444800 }, ALL, null, null],
  ["別家交易所", CU, { reason: "wait_open", ...pre, accepted: true }, ["binance", "constructor"], null, null],
];
const ROWS = [];
for (const [name, kind, extra, venues, kase, level, before] of DEF)
  for (const exchange of venues) ROWS.push({ id: name + " " + exchange, name, kase, level, before: before || null,
    row: { ts: PRESSED, symbol: "TMF", symbols: "TMF", exchange, kind, error: "close-all: RAW", ...extra } });
// 富邦(只有電腦版接得上):每一種都同永豐,只有券商名不同。api、網頁還不認得,所以不放進四邊逐格比的 ROWS
const FUBON = ROWS.filter((r) => r.row.exchange === "sinopac").map((r) => ({ ...r, id: r.name + " fubon", row: { ...r.row, exchange: "fubon" } }));
module.exports = { ROWS, FUBON, OPEN, AT, PRESSED, OPEN_HM: "15:00", AT_HM: "15:11" };
