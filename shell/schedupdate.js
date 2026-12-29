/* 每天 06:00 自動更新(spec desktop-update-pill §5.2)、閒著自動裝與剛開 app 那一次(bootupdate.js)的判斷。純函式,不依賴 electron;main.js scheduledInstall 照它做。
   06:00 那條只在本地 06:00–06:30 判;窗外、醒來時窗已過都不補做。background = 手機對話開著、視窗收進背景:不看時間窗與鍵鼠閒置,其餘條件完全相同。
   boot = 剛開 app(只有 Windows):同樣只跳過時間窗與鍵鼠閒置。
   在下單的人永遠不會被自動重開。 */
const { isBlocked } = require("./minversion");
const { readFailing, pausedHalts } = require("./traytext");

const WINDOW_HOUR = 6, WINDOW_MIN = 30, IDLE_SEC = 600, REPORT_AHEAD_MS = 10 * 60000, HIDDEN_BOOT_MAX_MS = 15 * 60000;

const inWindow = (ms) => { const d = new Date(ms); return d.getHours() === WINDOW_HOUR && d.getMinutes() < WINDOW_MIN; };
/* reports = 狀態檔 daemon.reports(runtime 1.1.148 起);daemon 不新鮮或沒有這兩個欄位 = 不知道 → 當作有報告 */
function reportsClear(reports, now) {
  if (!reports || typeof reports !== "object" || reports.running !== false || !("next_due_at" in reports)) return false;
  if (reports.next_due_at === null) return true;
  const t = typeof reports.next_due_at === "string" ? Date.parse(reports.next_due_at) : NaN;
  return Number.isFinite(t) && t - now > REPORT_AHEAD_MS;
}
/* 下單停著、用戶可能還不知道:自動急停(source 不是用戶按的 web／user／flatten,同 renderer envAutoHalt;含 hang_watch、execute、close_symbol),或對帳器讀不到券商帳戶滿 30 分、
   一直重試(traytext.readFailing)。這兩種都不自動重開:照設計重開不改變下單,但會把那則通知的脈絡帶走,讓人以為是更新弄停的(spec desktop-halt-silent D1,Wei 12-15)。
   狀態檔讀不到(沒報告、這一輪 build 失敗)= 兩個都 false,交給 trading / twHeld 那兩條保守判 */
const USER_HALT_SOURCES = ["web", "user", "flatten", "close_then_unbind"];   // close_then_unbind:平倉後解除連接那一流程在原 HALT 讀不到時補寫的(runtime command_listener._restore_halt),是用戶自己按的
function schedHeld(report) {
  const r = report && typeof report === "object" && !report.error ? report : null;   // 多帳戶每個帳戶都停著、其中有自動停的也算;account_added = runtime 1.1.200 以前加開帳戶時掛的,不是出事
  return { autoHalt: pausedHalts(r).some((h) => typeof h.source === "string" && h.source && h.source !== "account_added" && USER_HALT_SOURCES.indexOf(h.source) < 0), readFailing: !!r && readFailing(r) };
}
/* o:{ now, on, background, boot, phase, version, failed, trading, turn, idleSec, dirty, uiBusy, twHeld, autoHalt, readFailing, asking, engineBusy, reports, backtesting, optimizing, exectesting, refreshing, rerunning, closing, commands }
   commands = 有交易指令還沒做完(daemon.js pending)。
   dirty / uiBusy:畫面回的值;逾時、出錯傳 null(= 有東西,不重開)。回 { go, why } */
function schedPlan(o) {
  const no = (why) => ({ go: false, why });
  if (!o.on) return no("off");
  if (!o.background && !o.boot && !inWindow(o.now)) return no("window");
  if (o.phase !== "ready") return no("phase");
  if (typeof o.version !== "string" || !o.version) return no("version");
  if (o.failed && o.failed === o.version) return no("failed");
  if (o.trading) return no("trading");
  if (o.autoHalt) return no("auto_halt");
  if (o.readFailing) return no("read_failing");
  if (o.turn) return no("turn");
  if (!o.background && !o.boot && !(o.idleSec >= IDLE_SEC)) return no("active");   // 收進背景的人知道會更新(Wei):不必等人離開
  if (o.twHeld) return no("tw_held");
  if (o.asking) return no("asking");
  if (o.engineBusy) return no("engine");
  if (!reportsClear(o.reports, o.now)) return no("report");
  if (o.backtesting) return no("backtest");
  if (o.optimizing) return no("optimize");
  if (o.exectesting) return no("exectest");
  if (o.refreshing) return no("stats");
  if (o.rerunning) return no("rerun");
  if (o.closing) return no("closing");
  if (o.commands) return no("commands");
  if (o.dirty !== false) return no("draft");
  if (o.uiBusy !== false) return no("ui");
  return { go: true, why: "go" };
}
/* 放行那一刻寫進 main.log 的一行(spec desktop-halt-silent D2):事後要還原得出當時每一道閘的值。12-15 查不出「統一有部位那道為什麼沒擋」就是缺這行。
   o = 最後一次 schedPlan 的輸入;tw = twLots()(統一、群益、永豐、富邦各自的口數與 known)。只寫值,不寫帳號、金鑰或路徑 */
function schedGoLine(o, tw) {
  const b = (v) => (v ? 1 : 0), n = (v) => (typeof v === "number" && Number.isFinite(v) ? Math.round(v) : "?");
  const lots = (x) => (x && typeof x === "object" ? n(x.lots) + "/" + (x.known === false ? "unknown" : "known") : "-");
  const rep = !o.reports || typeof o.reports !== "object" ? "none" : o.reports.running === false ? (o.reports.next_due_at == null ? "idle" : "due:" + String(o.reports.next_due_at).slice(0, 32)) : "running";
  return "[update] scheduled install go: v=" + String(o.version || "?").slice(0, 32) + " bg=" + b(o.background) + (o.boot ? " boot=1" : "") + " idle=" + n(o.idleSec)
    + " trading=" + b(o.trading) + " auto_halt=" + b(o.autoHalt) + " read_failing=" + b(o.readFailing) + " tw_held=" + b(o.twHeld)
    + " pres=" + lots(tw && tw.pres) + " cap=" + lots(tw && tw.cap) + " sino=" + lots(tw && tw.sino) + " fubon=" + lots(tw && tw.fubon) + " turn=" + b(o.turn) + " asking=" + b(o.asking) + " engine=" + b(o.engineBusy)
    + " reports=" + rep + " jobs=" + ["backtesting", "optimizing", "exectesting", "refreshing", "rerunning", "closing"].filter((k) => o[k]).join(",")
    + " dirty=" + String(o.dirty) + " ui=" + String(o.uiBusy);
}
/* 啟動時:上次排程寫下的目標版號(target)與已記的失敗版號(failed)對現在的版號。
   回 { target, failed, report }:report = 這次要送 update_failed stage=install(換版失敗、第一次發現) */
function schedBoot({ current, target, failed }) {
  const behind = (v) => typeof v === "string" && !!v && isBlocked(current, v);
  if (behind(target)) return { target: null, failed: target, report: true };
  return { target: null, failed: behind(failed) ? failed : null, report: false };
}
/* 這次啟動要不要藏窗。版號要等於標記:裝失敗、舊版被用戶自己打開時視窗一定要出來。上限防的是 ShipIt 沒重開、用戶隔很久才自己打開新版(看過最慢的驗章約 2 分 39 秒) */
function hiddenBoot(m, { current, now, platform }) {
  if ((platform !== "darwin" && platform !== "win32") || !m || m.v !== current || !Number.isFinite(m.at)) return false;
  const age = now - m.at;
  return age >= 0 && age < HIDDEN_BOOT_MAX_MS;
}
module.exports = { schedPlan, schedHeld, schedGoLine, schedBoot, hiddenBoot, inWindow, reportsClear, IDLE_SEC, REPORT_AHEAD_MS, HIDDEN_BOOT_MAX_MS };
