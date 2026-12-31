/* 自動下單的系統通知:跳了哪一種、一天幾則(telemetry.js NOTIF_KIND、notif;main.js notifWatch)。過了那一天每種送一列、只有分級;關掉「傳送使用資料」就不數。
 * 跑法:node tests/check_shell_notif_count.js */
const fs = require("fs"), os = require("os"), path = require("path"), T = require("../shell/telemetry.js"), J = JSON.stringify;
const read = (f) => fs.readFileSync(path.join(__dirname, "..", "shell", f), "utf8"), main = read("main.js"), src = read("telemetry.js");
let red = 0; const t = (m, ok, why) => { console.log((ok ? "PASS  " : "FAIL  ") + m); if (!ok) { red++; if (why !== undefined) console.log("      " + J(why)); } };
const ROOT = fs.mkdtempSync(path.join(os.tmpdir(), "blave-nc-")), tick = () => new Promise((r) => setTimeout(r, 5)), DAY = 86400000, D0 = Date.UTC(2026, 11, 27, 3);
let nth = 0;
const make = (o = {}) => { const dir = o.dir || path.join(ROOT, "d" + ++nth); fs.mkdirSync(dir, { recursive: true }); const w = { dir, now: o.now || D0, sent: [], status: 200 };
  w.tm = T.createTelemetry({ dir, endpoint: "https://x/t", appVersion: "0.3.1", osVersion: "15.5", lang: "zh-TW", now: () => w.now, post: (_u, b) => { w.sent.push(b); return Promise.resolve(w.status ? { status: w.status } : null); } });
  w.rows = () => w.sent.filter((b) => b.event === "sys_notif").map((b) => b.props.k).sort(); w.many = (type, n) => { for (let i = 0; i < n; i++) w.tm.notif(type); }; return w; };
const V = T.EVENTS.sys_notif.k, KIND = new Function(/const NOTIF_KIND = \{[\s\S]*?\n\};/.exec(src)[0] + " return NOTIF_KIND;")();

(async () => { try {
  t("值 = 種類 × 四級,每個 ≤ 16 字、不重複;畫面不能送", V.length === new Set(V).size && V.every((v) => v.length <= 16 && /^[a-z_]{1,11}\.(1|2_5|6_20|21)$/.test(v)) && !T.FROM_RENDERER.includes("sys_notif"), V.filter((v) => v.length > 16));
  { // main.js 會跳的每一型都對得到,漏了會變成 other、看不出是哪一種
    const list = (n) => new Function(["P1_SAY_KINDS", "P1_UNSURE_TYPES", "P1_HELD_KINDS", "P1_TYPES", "P2_NOTIFY_TYPES"].map((k) => new RegExp("const " + k + " = \\[[\\s\\S]*?\\];").exec(main)[0]).join("\n") + "return " + n + ";")();
    const all = [...new Set([...list("P1_TYPES"), ...list("P1_SAY_KINDS"), ...list("P1_UNSURE_TYPES"), ...list("P1_HELD_KINDS"), ...list("P2_NOTIFY_TYPES"), "manual_close_required", "close_unconfirmed", ...Object.keys(new Function("return " + /const REM_TM = (\{[^}]*\})/.exec(main)[1])())])];
    t("系統通知的每一型都對得到種類(" + all.length + " 型);漏的那型先問是不是只有一家交易所會有:是就併進通用的種類,並補進下面的 ONE", all.length > 30 && all.every((k) => Object.prototype.hasOwnProperty.call(KIND, k)), all.filter((k) => !KIND[k]));
    const calls = [...main.matchAll(/notifWatch\((?:n|new Notification\([\s\S]*?\}\)), ("[a-z0-9 ]+"(?: \+ [a-z.]+)?)(?:, ([^)]+))?\)/g)].map((m) => [m[1], m[2] || null]);
    t("每一處 new Notification 都給了種類;不是自動下單的三處(回覆好了、瀏覽器要驗證、手機對話)不給", J(calls.sort()) === J([['"binance " + v.reason', '"binance_key"'], ['"browser " + kind', null], ['"hidden"', '"hidden"'], ['"login boot"', '"boot"'], ['"p1 " + e.type', "e.type"], ['"p1 hyperliquid key"', '"hl_key"'], ['"p1 more"', '"more"'],
      ['"paused"', '"paused"'], ['"phone halt"', '"phone_halt"'], ['"phone hidden"', null], ['"remind " + e.type', "e.type"], ['"reply " + show', null]].sort()) && (main.match(/new Notification\(/g) || []).length === calls.length && calls.every((c) => !c[1] || c[1] === "e.type" || KIND[J(c[1]).slice(3, -3)]), calls);
    // 只有一家會有的:停損紀錄讀不到與恢復(CoinW)、查詢用完(永豐)、停損沒帶過來(Bitget)、平倉單被撤(KuCoin)、抵銷後補不回與存進金庫與找不到私鑰與 API 錢包到期(Hyperliquid)、金鑰重查(Binance)
    const ONE = ["stop_records_unread", "stop_records_read", "close_quota_out", "venue_stops_missing", "netted_writeoff", "hl_vault_deposit", "hl_key", "broker_cert_expiring_live", "binance_key", "close_order_cut"];
    // 不只一家會寫的(12-27 逐型對過機器端誰在寫)。新型別要歸進其中一張,沒歸就紅
    const MANY = ["halt", "halt_remind", "unreach", "unreach_back", "order_error", "execution_interrupted", "execution_stuck", "machine_restart_stopped", "reconciler_hang_halted", "accounts_runtime_missing", "protect_not_resized", "order_unconfirmed", "order_unconfirmed_released", "manual_close_required", "close_unconfirmed", "close_seen_filled", "close_book_unclear",
      "position_left_open", "exit_leftover", "ledger_short", "ledger_short_unsure", "ledger_back", "book_unplaced", "order_records_unread", "settings_unread_all", "hand_close_unread", "hand_close_broken", "clock_skew_hold", "tw_entry_hold", "tw_clock_unchecked", "data_gap_exposed", "strategy_failed", "venue_login_blocked", "machine_woke", "more", "boot", "hidden", "paused", "phone_halt"];
    t("每一型都判過是一家才有、還是不只一家", J([...ONE, ...MANY].sort()) === J(Object.keys(KIND).sort()), [Object.keys(KIND).filter((k) => !ONE.includes(k) && !MANY.includes(k)), [...ONE, ...MANY].filter((k) => !(k in KIND))]);
    // 隱私頁寫「不含…交易所」:名字裡沒有交易所;只有一家會有的併進通用的
    t("種類的名字沒有交易所;只有一家會有的併進別的種類", !V.some((v) => /hl|hyper|bin|okx|coinw|bitget|sino|capital|presid|fubon|vault/.test(v)) && ONE.every((k) => KIND[k] === "other" || MANY.some((o) => KIND[o] === KIND[k])), ONE.map((k) => [k, KIND[k]])); }
  { const h = {}, n = { on(k, f) { (h[k] = h[k] || []).push(f); } }, got = [], i = main.indexOf("function notifWatch("), fn = new Function("tm", "console", main.slice(i, main.indexOf("\n}\n", i) + 2) + " return notifWatch;")(() => ({ notif: (k) => got.push(k) }), { error() {} });
    fn(n, "p1 x", "halt"); const before = got.length; h.show[0](); h.failed[0](null, "x"); t("系統真的顯示了才算一則;跳不出來的不算", before === 0 && J(got) === '["halt"]', got); }
  { const w = make(); w.many("order_error", 1); w.many("halt", 2); w.many("unreach", 5); w.many("protect_not_resized", 6); w.many("ledger_short", 20); w.many("woke_unknown", 21); w.tm.notif(undefined); await tick(); const today = w.rows(); w.now += DAY; w.tm.start(); await tick();
    t("當天不送,過了那一天每種一列、分級對(1、2–5、6–20、21 以上);沒給種類的不數", !today.length && J(w.rows()) === J(["book_short.6_20", "halt.2_5", "order_error.1", "other.21", "stops.6_20", "unreach.2_5"]), [today, w.rows()]);
    const b = w.sent.find((x) => x.event === "sys_notif"); t("…只有種類與分級,時間是那一天的", J(Object.keys(b.props)) === '["k"]' && w.sent.filter((x) => x.event === "sys_notif").every((x) => x.client_ts === D0), b);
    w.tm.start(); await tick(); const again = make({ dir: w.dir, now: w.now }); again.tm.start(); await tick(); t("…送過的不再送,重開也不會", w.rows().length === 6 && !again.rows().length, again.rows()); }
  { const w = make(); w.many("halt", 2); const v = make({ dir: w.dir, now: D0 + 3600000 }); v.many("halt", 4); const x = make({ dir: w.dir, now: D0 + DAY }); x.tm.notif("halt"); await tick();
    t("一天裡重開 app:則數接著加;下一天跳第一則時就把昨天的送出去", J(x.rows()) === '["halt.6_20"]', x.rows()); }
  { const w = make(); w.many("halt", 3); w.tm.setEnabled(false); w.many("halt", 3); w.now += DAY; w.tm.setEnabled(true); w.many("halt", 1); await tick(); const a = w.rows(); w.now += DAY; w.tm.start(); await tick();
    t("關掉「傳送使用資料」:還沒送的丟掉、關著時不數;再打開從那之後算起", !a.length && J(w.rows()) === '["halt.1"]', [a, w.rows()]); }
  { const w = make(); w.many("halt", 1); w.now += DAY; w.status = 0; w.tm.start(); await tick(); w.status = 503; w.tm.start(); await tick(); const tries = w.rows().length; w.many("halt", 1); w.now += DAY; w.status = 200; w.tm.start(); await tick(); const first = w.rows().length - tries; w.now += DAY; w.tm.start(); await tick();
    t("沒網路或伺服器出錯:留著再試;補前幾天時同一種同一級一天只送一列,另一列隔天送(伺服器一天只收一列)", tries >= 2 && first === 1 && w.rows().length - tries === 2 && J(w.sent.filter((b) => b.event === "sys_notif").slice(-2).map((b) => b.client_ts)) === J([D0, D0 + DAY]), [tries, first, w.rows()]);
    const k = make(); for (let i = 0; i < 12; i++) { k.status = 0; k.many("halt", 1); k.now += DAY; } await tick(); t("…最多留 7 天", JSON.parse(fs.readFileSync(path.join(k.dir, "telemetry.json"), "utf8")).notif.length === 7);
    const r = make(); r.many("halt", 1); r.now += DAY; r.status = 400; r.tm.start(); await tick(); r.status = 200; r.tm.start(); await tick(); t("…伺服器說不收的(4xx)不再送", r.rows().length === 1, r.rows()); }
  { const w = make(); w.many("halt", 1); const f = path.join(w.dir, "telemetry.json"), j = JSON.parse(fs.readFileSync(f, "utf8")); for (const bad of ["x", { a: 1 }, [null, 3, { day: "x", at: 1, n: {} }, { day: "20261226", at: 1, n: { halt: "9", "BTCUSDT 多單": 2 } }]]) { fs.writeFileSync(f, J({ ...j, notif: bad })); const v = make({ dir: w.dir }); v.tm.start(); await tick(); t("紀錄檔壞了不炸、認不得的不送出去", !v.rows().length && v.sent.some((b) => b.event === "app_open"), v.sent); } }
  { const py = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(py)) console.log("SKIP  api 端比對(需要 monorepo 版面)");
    else { const s = fs.readFileSync(py, "utf8"), vals = (n) => [...((new RegExp("^" + n + " = \\(([^()]*)\\)", "m").exec(s) || [])[1] || "").matchAll(/"([a-z0-9_]+)"/g)].map((m) => m[1]), K = vals("NOTIF_KINDS"), B = vals("NOTIF_BUCKETS");
      t("api 收得下每一個值(api 先上)", K.length > 0 && V.every((v) => { const [k, b] = v.split("."); return K.includes(k) && B.includes(b); }) && /"sys_notif": \{"props": \{"k": tuple\(f"\{k\}\.\{b\}" for k in NOTIF_KINDS for b in NOTIF_BUCKETS\)\}, "once": False\}/.test(s), V.filter((v) => !K.includes(v.split(".")[0]))); } }
  console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exitCode = red ? 1 : 0;
} finally { fs.rmSync(ROOT, { recursive: true, force: true }); } })();
