// 停損要用戶自己處理的那幾則(protect_not_resized:left_to_user、took_yours、stop_stuck、stop_short、failed 帶 unsure),多帳戶時:
// 60 秒節流照帳戶分、標題接帳戶名;單帳戶不變。跑真的 p1Sync(抽 shell/main.js)。跑法:node tests/check_shell_protect_account_key.js
const fs = require("fs"), path = require("path"), TT = require("../shell/traytext.js"), D0 = require("../shell/daemon.js");
let red = 0; const t = (n, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); console.log((ok ? "PASS  " : "FAIL  ") + n + (ok ? "" : " " + JSON.stringify(got))); if (!ok) red++; };
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
const between = (a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i); if (i < 0 || j < 0) throw new Error("找不到 " + a); return src.slice(i, j); };
const fn = (n) => between("function " + n + "(", "\n}\n") + "\n}\n";
const NOW = Math.floor(Date.now() / 1000), NAMES = "P1_SAY_KINDS P1_HELD_KINDS P1_UNSURE_TYPES P1_EACH PROTECT_REASONS PROTECT_P1 P2_NOTIFY_TYPES P1_AMR_REASONS P1_ACCT_TYPES p1Str protectLeftSame".split(" ");
const code = NAMES.map((n) => between("const " + n + " = ", "\n")).join("\n") + "\n" + ["protectStopCovers", "protectCase", "protectP1", "protectVariant", "p1Fill", "p1CloseWaits", "p1CloseWaitsNote", "p1CloseAcct", "p1HangAcct", "p1Throttle", "p1TwapSym", "p1SpotSay", "p1Words"].map(fn).join("\n") + between("const p2Notify = ", "\n") + "\n"
  + between("const p1FbProd = ", "const p1RouteVenue = ")
  + between("const P1_MERGE = ", "\n/* 點了併成一則") + "\n" + between("function p1Sync()", "\n/* 重複提醒那三則的字");
const show = (payloads, accts) => { const out = [], N = Object.assign(function (x) { out.push(x.title); return { on() {}, show() {} }; }, { isSupported: () => true });
  new Function("Notification", "TT", "events", "_tradeHost", "require", `let p1Marks = { id: 0, halt: 0, err: 0, unx: [], rem: {} }, p1Badge = 0; const p1Num = (v) => (typeof v === "number" ? v : null), p1LastShown = {}, p1ErrCool = {}, p1Alive = new Set(), app = {}, BrowserWindow = {}, uiLang = "zh", p1StratLabel = null, tmLabels = { ev_protect_not_resized: "標題", ev_protect_not_resized_n: "句", ev_protect_not_resized_enlarged: "標題 {venue} 停損比 Blave 的部位大" };
    const p1Pick = () => ({ mark: 0, show: events, rem: [] }), p1FromState = () => ({ halt: 0, err: 0, unx: [], show: [] }), p1Remind = () => ({ show: [], rem: {} }), p1RemindEvents = p1Remind, p1Cooling = () => false, p1CoolStamp = () => {}, p1Save = () => {}, remLabelsIn = () => false, remNotify = () => {}, notifWatch = () => {}, showMain = () => {}, tradePaperOnly = () => false, venueName = TT.venueLabel, remVenue = TT.venueLabel, p1WithStrat = (_s, n) => n;
    ${code}\np1Sync();`)(N, TT, payloads.map((p, i) => ({ id: i + 1, ts: NOW, type: "protect_not_resized", payload: { venue: "coinw", symbol: "BTCUSDT", side: "long", price: "62,000", stop_qty: "1 BTC", qty: "0 BTC", ...p } })),
    { status: () => ({ alive: true, report: { halt: { halted: false }, order_errors: [], ...(accts ? { trade_accounts: accts } : {}) } }) }, () => D0);
  return out.map((x) => x.replace(/^.*?標題/, "標題")); };
const A = { account: "coinw" }, B = { account: "coinw__a2" }, C = { account: "coinw__a3" }, AC = [{ id: "coinw", name: "主力" }, { id: "coinw__a2", name: "波段" }, { id: "coinw__a3", name: "" }], one = "標題 · BTCUSDT";
for (const [n, p] of [["left_to_user closed", { reason: "left_to_user", change: "closed" }], ["left_to_user up", { reason: "left_to_user", change: "up" }], ["took_yours", { reason: "took_yours" }], ["stop_stuck", { reason: "stop_stuck", change: "moved" }],
  ["stop_short", { reason: "stop_short", change: "fired" }], ["failed 帶 unsure", { reason: "failed", unsure: true }]]) {
  t(n + ":同一家幾個帳戶、同一個標的同一分鐘各叫一則,標題接帳戶名;沒取名的寫交易所名", show([{ ...p, ...A }, { ...p, ...B }, { ...p, ...C }], AC), ["標題 · 主力 · BTCUSDT", "標題 · 波段 · BTCUSDT", "標題 · CoinW · BTCUSDT"]);
  t("…同一個帳戶的同一張 60 秒內還是一則;換標的、多空照叫", [show([{ ...p, ...B }, { ...p, ...B }], AC).length, show([{ ...p, ...B }, { ...p, ...B, symbol: "ETHUSDT" }, { ...p, ...B, side: "short" }], AC).length], [1, 3]);
  t("…單帳戶、沒帶帳戶:兩個標的數量一樣也各叫一則,同一張還是一則", [show([p, { ...p, symbol: "ETHUSDT" }]).length, show([p, p]).length], [2, 1]);
  t("…單帳戶(沒有清單、清單只有一個)標題不接", [show([p, p]), show([p], [AC[0]]), show([{ ...p, ...A }], [AC[0]])], [[one], [one], [one]]);
}
{ const p = { reason: "larger_by_user", change: "down", stop_qty: "2 BTC", qty: "1 BTC" }, h = "標題 CoinW 停損比 Blave 的部位大";
  t("停損比部位大:標題自己有交易所名,有取名的才接帳戶名", [show([{ ...p, ...A }, { ...p, ...B }, { ...p, ...C }], AC), show([p])], [[h + " · 主力 · BTCUSDT", h + " · 波段 · BTCUSDT", h + " · BTCUSDT"], [h + " · BTCUSDT"]]); }
t("其他原因的標題也接帳戶名", show([{ reason: "missing", ...B }], AC), ["標題 · 波段 · BTCUSDT"]);
console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0);
