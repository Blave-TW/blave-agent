// 平倉沒做成、句子叫用戶自己到 app 平掉的那幾列,什麼時候收掉(canon notifications.md「停車解除」):網頁與電腦版各有一份,內容要一樣(check_web_desktop_parity.js 逐字比)。
// 那一列的實際時間是 T + 0.4 秒;平台存整秒,事件的 ts 是 T。秒數都相對 T
const CLS = { closing: true };
// [情境, 收掉?, 暫停幾秒前掛上(h 整台、a 這個帳戶、b 別的帳戶;"" = 讀不到時間;沒列 = 沒停), 事件 [型別, a 或 b 或 null, 秒, 欄位], close_id 的秒, 機器後來多的列 [秒, 欄位]]
// 收掉? 給兩格時:[同一盤只留一則的那幾種, 每按一次一則的]
const CASES = [
  ["停著、沒動過", false, { h: -60 }, []],
  ["只停這個帳戶、沒動過", false, { a: -60 }, []],
  ["停著、讀不到時間", false, { h: "" }, []],
  ["同一秒按下的那次平倉", false, { h: 0.1 }, [["halt", null, 0, CLS]], 0.2],
  ["啟動了、沒在停", true, {}, [["resume", null, 60]]],
  ["停的是別的帳戶", true, { b: -60 }, []],
  ["整台啟動了,它自己的暫停還留著", false, { a: -60 }, [["resume", null, 60]]],
  ["啟動過、又停", true, { h: 90 }, [["halt", null, 90], ["resume", null, 60]]],
  ["只啟動別的帳戶、又停", false, { h: 90 }, [["halt", null, 90], ["resume", "b", 60]]],
  ["這一列之前的啟動", false, { h: "" }, [["resume", null, -60]]],
  ["又平過", true, { h: 90 }, [["halt", null, 90, CLS]]],
  ["又過期", true, { h: -60 }, [["command_expired", null, 90, { commands: ["close_all"] }]]],
  ["停著又按一次,機器沒寫新的一列", true, { h: -60 }, [], 60],
  ["停著又按一次,機器有新的一列", [false, true], { h: -60 }, [], 60, [[63.4]]],
  ["…新的一列之後又啟動、又停", true, { h: 190 }, [["halt", null, 190], ["resume", null, 160]], 60, [[63.4]]],
  ["…新的一列是別的帳戶的", true, { h: -60 }, [], 60, [[63.4, { account: "b" }]]],
  ["…新的一列是別的商品的", true, { h: -60 }, [], 60, [[63.4, { symbols: "TXF" }]]],
];
// 每一種列:[名字, 券商, 列, 同一盤只留一則?, 收掉後的句子(網頁的鍵), 原本的級別, 又按一次時機器寫的原因(沒寫 = 一樣)]
const NONE = "ovEvUnconfirmedReleasedCloseAllNone", MC = "manual_close_required";
const pre = (T) => ({ open: T + 3000, until: T + 3660 });
const KINDS = (T) => [
  ["盤中沒成交", "sinopac", { kind: MC, reason: "no_fill" }, false, NONE, 1],
  ["盤中沒成交", "president", { kind: MC, reason: "no_fill" }, false, NONE, 1],
  ["開盤前沒成交", "sinopac", { kind: MC, reason: "no_fill", ...pre(T) }, true, NONE, 2, "ended"],
  ["上一筆沒成交", "president", { kind: MC, reason: "ended", ...pre(T) }, true, "ovEvUnxEnded", 2],
  ["上一筆還在等開盤", "capital", { kind: MC, reason: "queued", ...pre(T) }, true, "ovEvUnxWaitOpen", 3],
  ["讀不到下單紀錄", "sinopac", { kind: MC, reason: "no_record", ...pre(T) }, true, "ovEvUnxNoRecord", 2],
  ["群益登不進 API", "capital", { kind: MC, reason: "identity" }, true, "ovEvManualClose", 1],
];
// 「看過委託再平」的不收:本來就先叫他看委託
const LOOK = [["sinopac", { kind: MC, reason: "snapshot_lag" }], ["capital", { kind: MC, reason: "queued" }], ["president", { kind: "close_unconfirmed", reason: "no_report" }]];
module.exports = { CASES, KINDS, LOOK };
