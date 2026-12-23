// 平倉沒做成、句子叫用戶自己到 app 平掉的那幾列,什麼時候收掉(canon notifications.md「停車解除」):網頁與電腦版各有一份,內容要一樣(check_web_desktop_parity.js 逐字比)。
// 那一列的實際時間是 T + 0.4 秒;平台存整秒,事件的 ts 是 T。秒數都相對 T
const CLS = { closing: true };
// [情境, 收掉?, 暫停幾秒前掛上(h 整台、a 這個帳戶、b 別的帳戶;"" = 讀不到時間;沒列 = 沒停), 事件 [型別, a 或 b 或 null, 秒, 欄位], close_id 的秒, 機器後來多的列 [秒, 欄位], 那次平倉的紀錄(沒寫 = 每個帳戶都平了;[帳戶] = 只平了那幾個;"old" = 還是更早那次的;null = 讀不到), "single" = 沒開多帳戶,b 是另一家]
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
  ["停著時只平了別家(多帳戶)", false, { h: -60 }, [], 60, undefined, ["b"]],
  ["停著時只平了別家(沒開多帳戶、接兩家)", false, { h: -60 }, [], 60, undefined, ["b"], "single"],
  ["停著時平了這一家(沒開多帳戶、接兩家)", true, { h: -60 }, [], 60, undefined, ["a"], "single"],
  ["停著時又按、那次平倉的紀錄還沒寫好", false, { h: -60 }, [], 60, undefined, "old"],
  ["停著時又按、讀不到那次平倉的紀錄", false, { h: -60 }, [], 60, undefined, null],
  ["…新的一列是別的商品的", true, { h: -60 }, [], 60, [[63.4, { symbols: "TXF" }]]],
  ["啟動過、又按一次,機器有新的一列(暫停 .55、列 .9)", [false, true], { h: 100.55 }, [["resume", null, 60], ["halt", null, 101, CLS]], undefined, [[100.9]]],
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
// 平台的事件存整秒、會進位;機器那一列與暫停帶小數。[情境, 收掉?, 暫停的秒, 列的秒, 事件(列與「暫停並關閉部位」都是)的秒]
const HALF = [
  ["列寫在 .6 秒", false, 0.3, 0.6, 1, 0],
  ["暫停 .55、列 .9", false, 0.55, 0.9, 1, 1],
  ["…之後真的又按一次", true, 2.55, 0.9, 1, 3],
  ["列 .2、.8 又按一次", true, 0.8, 0.2, 0, 1],
];
// 休市被拒的平倉(manager/flatten._refuse_tw_futures):沒有 kind,認 token
const SHUT = { symbol: "TMF", error: "[order_reject:market_closed] close-all: 休市中沒有平倉，部位還在、沒有停損，開盤後要自己平" };
// 情境 → 回報上的帳戶與那次平倉的紀錄。T = 列的整秒,v = 券商
const acct = (c, v, x) => (x === "a" ? v : x === "b" ? (c[7] ? "okx" : v + "__a2") : undefined);
const press = (sec, T) => "ca" + Math.round((T + sec) * 1000);
const flat = (c, v, T) => (c[4] == null || c[6] === null ? {} : { last_flatten: { close_id: press(c[6] === "old" ? c[4] - 600 : c[4], T), venues: (Array.isArray(c[6]) ? c[6] : ["a", "b"]).map((x) => acct(c, v, x)) } });
module.exports = { acct, press, flat, CASES, KINDS, LOOK, HALF, SHUT };
