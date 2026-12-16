// 設定 › 一般的「雲端顯示幣別」拿掉(spec output/display-ccy-consistency-2026-12-11 v5 §2-2、§14 第 3 顆)。不起 Electron。
//   ① 設定頁沒有幣別列、沒有 cloudSetCcy 那條 IPC、cloud.js 沒有 setBaseCurrency、新版不送 display_ccy_set、兩支字串刪了
//   ② 留著的:信封的 currency 欄(優化分頁沒記幣別的舊存檔定幣時讀)、PREFS_ENDPOINT(側欄偏好、資料夾、主要市場還在用)、
//      白名單的 display_ccy_set(舊版還在送,退場要等舊版退完、三處一起拿;product-telemetry.md)
// 跑法:node tests/check_shell_display_ccy.js
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || !info ? "" : "\n      " + info)); if (!c) red++; };
const read = (p) => fs.readFileSync(p, "utf8");
const app = read(path.join(R, "app.js")), html = read(path.join(R, "index.html")), css = read(path.join(R, "app.css")), trade = read(path.join(R, "trade.js")), pf = read(path.join(R, "portfolio.js"));
const S = read(path.join(R, "strings.js")), zh = read(path.join(SHELL, "i18n", "zh.po")), en = read(path.join(SHELL, "i18n", "en.po"));
const main = read(path.join(SHELL, "main.js")), pre = read(path.join(SHELL, "preload.js")), cloudSrc = read(path.join(SHELL, "cloud.js")), tel = read(path.join(SHELL, "telemetry.js"));
const { interpret, createCloudHost, PREFS_ENDPOINT } = require(path.join(SHELL, "cloud.js"));

// ①
ok("設定 › 一般沒有幣別列與它的錯誤行(#set-ccy-row／#set-ccy／#set-ccy-err)、app.css 沒有 .set-ccy-err", !/set-ccy/.test(html) && !/set-ccy/.test(app) && !/\.set-ccy-err/.test(css));
ok("app.js 沒有 CCY／ccyCloud／ccyOptions／ccyPaint／ccyPick;trade.js 收到信封時不再叫 ccyPaint", !/\bccy(Cloud|Options|Paint|Pick)\b|^const CCY\b/m.test(app) && !/ccyPaint/.test(trade));
ok("IPC 整條拿掉:preload 沒有 cloudSetCcy、main 沒有 cloud-set-ccy、cloud.js 沒有 setBaseCurrency", !/cloudSetCcy/.test(pre) && !/cloud-set-ccy/.test(main) && !/setBaseCurrency/.test(cloudSrc)
  && typeof createCloudHost({ apiBase: "https://x", getCreds: () => null, post: async () => ({ status: 500 }), now: () => 0, setTimer: () => 0, clearTimer: () => {} }).setBaseCurrency === "undefined");
ok("新版不送 display_ccy_set(沒有送出點)", !/trackFeature\("display_ccy_set"\)/.test(app + trade + pf));
ok("set.ccy／set.ccyFail 兩語都刪了(.po 與 strings.js)", !/"set\.ccy(Fail)?"/.test(S) && !/msgid "set\.ccy(Fail)?"/.test(zh + en));
ok("信封不再整理 base_currency_options(沒有讀者)", interpret({ status: 200, body: { machine: { state: "running" }, portfolio: { config: {} }, base_currency_options: ["USD", "TWD"] } }).base_currency_options === undefined);
// ②
ok("留著:信封的 currency 欄、它換了照樣推(summaryKey);PREFS_ENDPOINT 還在(側欄偏好、資料夾、主要市場)",
  interpret({ status: 200, body: { machine: { state: "running" }, portfolio: { config: {} }, currency: "TWD" } }).currency === "TWD" && /s\.currency\]\.join\("\|"\)/.test(cloudSrc) && PREFS_ENDPOINT === "/oauth/desktop/cloud/prefs");
ok("留著:顯示幣別(trFxView().base)只剩優化分頁舊存檔定幣一個讀者(mgLegacyCcy)", (pf.match(/trFxView\(\)\.base/g) || []).length === 1 && /function mgLegacyCcy\(\) \{[\s\S]*?trFxView\(\)\.base/.test(pf)
  && !/trFxView\(\)\.base|fv\.base/.test(trade));
ok("留著:白名單的 display_ccy_set(舊版還在送,api 照收;退場三處一起拿)", /"display_ccy_set"[\],]/.test(tel));
console.log(red ? `\n${red} 項沒過` : "\nALL PASS"); process.exit(red ? 1 : 0);
