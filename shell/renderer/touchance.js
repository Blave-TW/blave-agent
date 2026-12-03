/* 達錢 TOUCHANCE 在資料頁的畫面邏輯(spec touchance-live-tail-2026-12-03 §5、§6、§9.1)——獨立模組,還沒接上畫面。
   資料頁(0.1.69 renderer/userdata.js)進 main 之後才接:「即時行情」那一步的磚、連接框、詳情頁與清單列各呼叫這裡,
   字由設計師照 §6 改好 mockup 後在接上時給 key(這裡只回「哪一態」的代號,不組句子)。
   讀的是回報的 touchance_connect(runtime/touchance_local.py 寫 state/touchance_connect.json、reporter 原樣帶出):
     {wanted, at, busy, check: {at, alive, quote, match, price?, price_at?, match_n?, match_rate?, why?},
      worker: {status: idle|running|ok|closed|error|failed, error, ok_at, last_at?, last_close?}}
   用到 app.js 的 trackFeature 與 preload 的 window.blave.tcStep;載入順序在 app.js 之後。 */

// 錯誤碼 → 連接框 ① ② 的失敗類別(§5.2)。TC_DOWN 只會在 worker 跑著時出現,畫面上跟「沒偵測到」同一句
const TC_FAIL = { TC_NOT_RUNNING: "absent", TC_DOWN: "absent", TC_LOGIN_REFUSED: "refused", TC_NO_QUOTE: "noquote", TC_NO_LIB: "nolib" };
const TC_FAIL_FEATURE = { absent: "tc_fail_absent", refused: "tc_fail_refused", noquote: "tc_fail_noquote", nolib: "tc_fail_nolib" };
const TC_MATCH_FEATURE = { bad: "tc_match_bad", skip: "tc_match_skip" };
// 這一次開框的狀態:送出檢查的時刻(秒)、送過的埋點名字(每次開框每個名字最多一次)、按了連接還沒看到 ok
const TC = { sentAt: null, sent: new Set(), connecting: false };

const tcConn = (r) => (r && r.touchance_connect && typeof r.touchance_connect === "object" ? r.touchance_connect : null);

/* 「即時行情」那一步的達錢磚:只有 Windows 本機能按;Mac 本機、雲端視角停用並給原因代號(§5.4,Wei 12-03 裁示)。
   env = TR.env("local"／"cloud"),win = 這台是不是 Windows */
function tcTile(env, win) {
  if (env !== "local") return { enabled: false, why: "cloud" };
  if (!win) return { enabled: false, why: "mac" };
  return { enabled: true, why: null };
}

/* 連接框三項檢查(§5.2):每項 run／ok／fail／none(前一項沒過就不跑);③ 是 ok／bad／skip,三種都不擋主鈕(Wei 裁示)。
   sentAt 之後才算這一次的結果:狀態檔的 check.at 比它早 = 還在跑 */
function tcModal(c, sentAt) {
  const k = c && c.check && typeof c.check === "object" ? c.check : null;
  const checking = !!(c && c.busy === "check") || (sentAt != null && !(k && typeof k.at === "number" && k.at >= sentAt));
  if (checking) return { phase: "checking", alive: "run", quote: "run", match: "run", why: null, canConnect: false };
  if (!k) return { phase: "idle", alive: "none", quote: "none", match: "none", why: null, canConnect: false };
  const alive = k.alive === "ok" ? "ok" : "fail";
  const quote = alive !== "ok" ? "none" : k.quote === "ok" ? "ok" : "fail";
  const match = quote !== "ok" ? "none" : ["ok", "bad", "skip"].indexOf(k.match) >= 0 ? k.match : "skip";
  const why = alive !== "ok" ? TC_FAIL[k.why] || "absent" : quote !== "ok" ? "noquote" : null;
  return { phase: "done", alive, quote, match, why, canConnect: alive === "ok" && quote === "ok",
    price: typeof k.price === "number" ? k.price : null, priceAt: typeof k.price_at === "number" ? k.price_at : null,
    n: typeof k.match_n === "number" ? k.match_n : null, rate: typeof k.match_rate === "number" ? k.match_rate : null, at: k.at };
}

/* 詳情頁與清單列(§6 第 2、4 點):狀態 ok(正常;休市也算)／down(沒連上,附原因類別)／starting／off;
   最新一根從 worker.last_*;「K 線比對」那一列一直顯示最近一次 check 的結果與時間(只提示,稽核 N1) */
function tcDetail(c) {
  const w = c && c.worker && typeof c.worker === "object" ? c.worker : {};
  const state = !c || !c.wanted ? "off" : w.status === "ok" || w.status === "closed" ? "ok" : w.status === "running" ? "starting"
    : w.status === "error" || w.status === "failed" ? "down" : "off";
  const k = c && c.check && typeof c.check === "object" ? c.check : null;
  return { state, why: state === "down" ? TC_FAIL[w.error] || "absent" : null,
    lastAt: typeof w.last_at === "number" ? w.last_at : null, lastClose: typeof w.last_close === "number" ? w.last_close : null,
    match: k && ["ok", "bad", "skip"].indexOf(k.match) >= 0 && k.alive === "ok" && k.quote === "ok" ? { kind: k.match, at: k.at, n: k.match_n, rate: k.match_rate } : null };
}

// 開框時呼叫:這一次開框重新去重
function tcOpen() { TC.sentAt = null; TC.sent = new Set(); }

/* 〔連接達錢〕／〔重新偵測〕／〔重新檢查〕:送 check;daemon 收走(OK／SENT)才算真的開始跑 → tc_check(tc_fail_*、tc_match_* 的分母) */
async function tcCheck() {
  const at = Math.floor(Date.now() / 1000);
  const r = await window.blave.tcStep("check");
  if (r && (r.code === "OK" || r.code === "SENT")) {
    TC.sentAt = at;
    if (!TC.sent.has("tc_check")) { TC.sent.add("tc_check"); trackFeature("tc_check"); }
  }
  return r;
}

/* 每次回報進來時叫(連接框開著、或剛按過連接):這一次的檢查結果出來就記一次結果類別;按了連接後第一次看到 worker ok → tc_connected */
function tcSeen(report) {
  const c = tcConn(report);
  if (TC.sentAt != null) {
    const m = tcModal(c, TC.sentAt);
    if (m.phase === "done") {
      const fail = m.alive !== "ok" ? m.why : m.quote !== "ok" ? "noquote" : null;
      if (fail && TC_FAIL_FEATURE[fail] && !TC.sent.has(TC_FAIL_FEATURE[fail])) { TC.sent.add(TC_FAIL_FEATURE[fail]); trackFeature(TC_FAIL_FEATURE[fail]); }
      if (!fail && TC_MATCH_FEATURE[m.match] && !TC.sent.has(TC_MATCH_FEATURE[m.match])) { TC.sent.add(TC_MATCH_FEATURE[m.match]); trackFeature(TC_MATCH_FEATURE[m.match]); }
    }
  }
  if (TC.connecting && c && c.worker && c.worker.status === "ok") { TC.connecting = false; trackFeature("tc_connected"); }
}

// 主鈕〔連接〕(只有 ① ② 都過才能按)
async function tcConnect() {
  const r = await window.blave.tcStep("start");
  if (r && r.code === "OK") TC.connecting = true;
  return r;
}

// 〔解除連接〕:不擋(解除只是退回券商或 Blave,沒有錢的風險)
async function tcDisconnect() {
  const r = await window.blave.tcStep("stop");
  if (r && r.code === "OK") { TC.connecting = false; trackFeature("tc_disconnect"); }
  return r;
}
