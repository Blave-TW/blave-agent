/* 剛開 app 那一次的更新(spec win-update-after-shutdown-2026-12-25;只有 Windows 會裝,Mac 只記)。不依賴 electron,main.js 接線,tests/check_shell_boot_update.js 直接跑。
   背景:Windows 關機、登出時 Electron 不發 quit,「結束時安裝」不會跑,所以下一次開 app 再裝。能不能裝仍由 schedupdate.js schedPlan 判。 */
const { isBlocked } = require("./minversion");

const OPEN_MS = 60000, HIDDEN_MS = 10 * 60000, TICK_MS = 3000, RECHECK_MS = 60000;   // 估的,實機量過再定
const NOTICE_MS = 5000, HOVER_MAX_MS = 30000;
const LOG_MAX = 3, RESEND_MS = 10 * 60000;

// upd_boot 的 r / was:值與順序同 telemetry.js EVENTS 與 api(tests 比對)
const R = ["mac", "off", "failed", "go", "later", "sig", "slow_net", "slow_dl", "g_trading", "g_halt", "g_report", "g_ui", "g_other"];
const WAS = ["os", "quit", "kill", "unk"];
// schedPlan 擋下的原因 → r;沒列的都是 g_other。有部位不另分一格:使用事件不收部位,跟「下單中、狀態還沒更新」混成一格
const HELD = { trading: "g_trading", tw_held: "g_trading", commands: "g_trading", closing: "g_trading", close: "g_trading", auto_halt: "g_halt", read_failing: "g_halt", report: "g_report",
  turn: "g_ui", draft: "g_ui", ui: "g_ui", asking: "g_ui", unseen: "g_ui", shown: "g_ui" };
// 這幾種這次啟動就不再試:用戶取消、平倉進來、提示會被擋住、目標版號記不下來
const STOP = ["later", "close", "unseen", "target"];

const newer = (v, current) => typeof v === "string" && !!v && isBlocked(current, v);

/* 時間到(或不再試)那一刻記哪一格。o:{ why = 最後一次判斷擋下的原因, phase, failed = 這版失敗過, sig = 最後一次失敗是驗章, checked = 查過而且沒有新版 } */
function outcome(o) {
  if (o.why === "off") return "off";
  if (o.failed) return "failed";
  if (o.why === "later") return "later";
  if (o.phase === "error") return o.sig ? "sig" : "slow_net";
  if (o.phase === "downloading" || o.phase === "staging") return "slow_dl";
  if (o.phase === "checking" || (o.phase === "idle" && !o.checked)) return "slow_net";
  if (o.phase === "blocked") return "g_trading";
  return HELD[o.why] || "g_other";
}

/* 開 app 後的那一輪。o:{ now(), hidden() = 視窗還沒給人看過, state() → updater 狀態, check(), failed(版號), sig(), dlFailed?() = 下載失敗過, judge(run) → Promise<{ go, why }>, done(r) }
   一般開 app 判 60 秒;開機自動啟動、視窗還藏著時 10 分鐘(剛登入時網路常常還沒好),中途被點開就剩 60 秒(跟原本的取較早)。
   時間過了才下載好的不裝。tick() 由呼叫端每 TICK_MS 叫一次;回 true = 不用再叫 */
function createBootRun(o) {
  let hid = o.hidden(), until = o.now() + (hid ? HIDDEN_MS : OPEN_MS), checkAt = o.now(), why = null, busy = false, over = false;
  const look = () => { if (hid && !o.hidden()) { hid = false; until = Math.min(until, o.now() + OPEN_MS); } };
  const run = { hidden: () => hid && o.hidden(), late: () => { look(); return o.now() >= until; } };
  const finish = (st) => { over = true; o.done(outcome({ why, phase: st.phase, checked: !!st.checkedAt, failed: o.failed(st.version), sig: o.sig() })); return true; };
  async function tick() {
    if (over || busy) return over;
    const st = o.state(), ready = st.phase === "ready" || st.phase === "blocked";
    if (run.late()) return finish(st);
    // 驗章不過的重抓也不會過,不重試;下載失敗過的照 updater.js 的 5／15／60 分鐘,不在這裡每 60 秒重抓一整包
    if (run.hidden() && st.phase === "error" && !o.sig() && !(o.dlFailed && o.dlFailed()) && o.now() - checkAt >= RECHECK_MS) { checkAt = o.now(); o.check(); return false; }
    if (!ready) { why = null; return false; }
    busy = true;
    let d = null;
    try { d = await o.judge(run); } catch (_) { d = null; } finally { busy = false; }
    why = d ? d.why : "error";
    if (d && d.go) { over = true; return true; }   // go 在交給安裝程式前就記了
    return STOP.indexOf(why) >= 0 ? finish(o.state()) : false;
  }
  return { tick };
}

/* 裝之前那一則提示的等待:NOTICE_MS 到了回 "go",取消回 "later"。計時只在主行程;畫面只能取消或按住(游標移到提示上),按住滿 HOVER_MAX_MS 當取消。
   cancelled = 等完之後、開始收工之前才取消的(那段還在重判) */
function createNotice(o = {}) {
  const later = o.setTimer || setTimeout, stop = o.clearTimer || clearTimeout;
  let timer = null, end = null, held = false, off = false;
  const wait = new Promise((r) => { end = r; });
  const say = (v) => { stop(timer); timer = null; end(v); };
  const arm = () => { stop(timer); timer = held ? later(() => say("later"), HOVER_MAX_MS) : later(() => say("go"), NOTICE_MS); };
  return { wait, start: arm, cancel: () => { off = true; say("later"); }, cancelled: () => off, hold: (on) => { if (on === held) return; held = on; if (timer !== null) arm(); } };
}

/* 結果先存再送(剛開機常常沒網路,track 送不出去就丟)。最多 LOG_MAX 則、照順序送、不互相蓋;滿了就不再收新的。
   go 由重開後的那一份送(那時的 app_version 就是結果),同一次啟動不送自己的,除非安裝沒成、app 還活著(release)。
   o:{ launch, read() → 陣列, write(list), enabled(), track(props, done) → bool };write 丟例外不影響這次啟動 */
function createBootLog(o) {
  let list = null, sending = false, released = false;
  const load = () => list || (list = [].concat(o.read() || []).filter((x) => x && R.indexOf(x.r) >= 0 && WAS.indexOf(x.was) >= 0 && typeof x.id === "string").slice(0, LOG_MAX));
  const save = () => { try { o.write(list); } catch (_) { /* 記不下:這次啟動照樣送 */ } };
  const drop = (x) => { list = list.filter((y) => y !== x); save(); };
  function flush() {
    const x = load()[0];
    if (sending || !x || (x.r === "go" && x.id === o.launch && !released)) return;
    sending = true;
    const out = o.track({ r: x.r, was: x.was }, (resp) => {
      sending = false;
      const code = resp && resp.status;
      if (!code || code === 429 || code >= 500) return;   // 下一輪(RESEND_MS)或下次啟動再送
      drop(x); flush();
    });
    if (!out) { sending = false; drop(x); flush(); }   // 開關關著、今天送過同一組
  }
  const mine = (x) => x.r === "go" && x.id === o.launch;
  return {
    add(r, was) { if (!o.enabled() || load().length >= LOG_MAX) return; list.push({ r, was, id: o.launch }); save(); flush(); },
    ungo() { if (load().some(mine)) { list = list.filter((x) => !mine(x)); save(); } },   // 安裝程式當場就沒叫起來:這次不算去裝了
    release() { released = true; flush(); },
    clear() { if (load().length) { list = []; save(); } },   // 關掉使用資料:沒送的一起清
    flush,
  };
}
module.exports = { createBootRun, createNotice, createBootLog, outcome, newer, R, WAS, OPEN_MS, HIDDEN_MS, TICK_MS, RECHECK_MS, NOTICE_MS, HOVER_MAX_MS, LOG_MAX, RESEND_MS };
