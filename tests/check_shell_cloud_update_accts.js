// 「更新雲端主機」要不要先問、確認框寫什麼:雲端有好幾個帳戶時看整台(更新會重啟每個帳戶的下單),不只看原本那個。單帳戶照舊。
// trade.js 整支真的跑(_macct_world.js),app.js 切 upNow／upPlan／upCloudUpdate 等原文進去;從按〔更新雲端主機〕走到框或直接送。
// 跑法:node tests/check_shell_cloud_update_accts.js
const fs = require("fs"), path = require("path"), { world, T0 } = require("./_macct_world.js");
const app = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8"), J = JSON.stringify;
const cut = (n) => { const m = new RegExp("^(async )?function " + n + "\\(", "m").exec(app); if (!m) return ""; const nl = app.indexOf("\n", m.index), one = app.slice(m.index, nl); return /\}\s*$/.test(one) ? one : app.slice(m.index, app.indexOf("\n}", m.index) + 2); };
let red = 0; const eq = (n, got, want) => { const ok = J(got) === J(want); console.log((ok ? "PASS  " : "FAIL  ") + n + (ok ? "" : "\n      得到 " + J(got) + "\n      要是 " + J(want))); if (!ok) red++; };

const NOW = T0 / 1000, V = { credentials: true, pair: true, order: true, account: true }, RAW = { ...V, order: false, account: false };
const PAUSED = { halt: { halted: true, source: "web" } }, DEAD = { alive: false, heartbeat_at: NOW - 7200 };
const row = (id, o) => Object.assign({ id, name: "", bound: true, halt: { halted: false }, alive: true, heartbeat_at: NOW, account: { ok: true } }, o || {});
// 雲端回報:沒有 daemon 那一塊;頂層 reconciler = 原本那個帳戶的(都沒有就清單第一個)
const host = (rows, top) => Object.assign({ daemon: undefined, trade_accounts: rows, reconciler: { alive: rows[0].alive, heartbeat_at: rows[0].heartbeat_at }, config: { amounts: { a: 5 }, exchanges: {} },
  venues: Object.fromEntries(rows.filter((a) => a.bound !== false).map((a) => [a.id, /__a/.test(a.id) ? RAW : V])) }, top || {});
// 按下去 → [正在跑那句, 鈕上方那一行];沒有問、直接送 → "直接送"
async function press(report, o) {
  const w = world({ env: "cloud", report }), x = o || {}; if (x.alive === false) w.st.alive = false; w.st.cloud.config_version = "v1"; w.st.cloud.latest_config_version = "v2";
  if (!report.trade_accounts) delete w.report.trade_accounts;
  const go = w.run(`(async () => { LANG = "${x.lang || "zh"}"; const UP = {}, UPD = {}, UPC = {}, UP_RETRY_MS = 1, UP_WU_STATES = [], UP_WU_OUTCOMES = []; let UP_CHECKING = false, UP_CLOUD_BUSY = false, sends = 0;
    const waitBusy = () => false, upLocalTurn = () => false, upCloudTurn = () => null, upCloudRefresh = async () => true, waitBegin = () => {}, waitEnd = async () => {}, upPaint = () => {}, upCloudSay = () => {}, upcRing = () => {}, trackFeature = () => {};
    const upCloudSend = async () => { sends++; };
    ${["upWu", "upPlan", "upDirect", "upNow", "upExec", "upCloudWhere", "upRich", "upCloudUpdate"].map(cut).join("\n")}
    await upCloudUpdate(null); return sends; })()`);
  const sends = await go, b = w.boxes[0]; return b ? [b.lines[b.lines.length - 1], b.footWhere] : sends === 1 ? "直接送" : "沒有反應";
}
const RUN = "up.cf.body1", UNK = "up.cf.body1Unknown", at = (s) => { const m = /"money":"([^"]*)","venue":"([^"]*)"/.exec(s); return m ? m[1] + " " + m[2] : s; };
const see = async (r, o) => { const x = await press(r, o); return Array.isArray(x) ? [x[0], at(x[1])] : x; };

(async () => {
  const B = "bybit__a2";
  eq("原本那個暫停、加開的在下單 → 先問、寫正在跑,兩家都列", await see(host([row("okx", PAUSED), row(B)])), [RUN, "tr.mode.real OKX、Bybit"]);
  eq("原本那個停了、加開的在下單 → 先問、寫正在跑(以前不問就更新)", await see(host([row("okx", DEAD), row(B)])), [RUN, "tr.mode.real OKX、Bybit"]);
  eq("原本那個在下單、加開的暫停 → 先問", await see(host([row("okx"), row(B, PAUSED)])), [RUN, "tr.mode.real OKX、Bybit"]);
  eq("原本是模擬、加開真錢 → 真錢,只列真的交易所", await see(host([row("paper"), row(B)])), [RUN, "tr.mode.real Bybit"]);
  eq("全部是模擬 → 模擬", await see(host([row("paper"), row("paper__a2")])), [RUN, "tr.mode.paper cx.paperShort"]);
  eq("同一家兩個帳戶只列一次;寫交易所名,不寫帳戶名;英文用逗號", [await see(host([row("okx"), row("okx__a2", { name: "帶單" }), row("bybit__a3")])), await see(host([row("okx"), row(B)]), { lang: "en" })], [[RUN, "tr.mode.real OKX、Bybit"], [RUN, "tr.mode.real OKX, Bybit"]]);
  eq("已解除連接的不列,也不算在下單", [await see(host([row("paper"), row(B, { bound: false })])), await see(host([row("okx", PAUSED), row(B, { bound: false })]))], [[RUN, "tr.mode.paper cx.paperShort"], "直接送"]);
  eq("加開的剛新增、正在等它起來 → 先問", await see(host([row("okx", PAUSED), row(B, { alive: false, heartbeat_at: null, starting: true })])), [RUN, "tr.mode.real OKX、Bybit"]);
  eq("每個都暫停、停了加暫停、都停了、整台暫停 → 直接送、不問", [await see(host([row("okx", PAUSED), row(B, PAUSED)])), await see(host([row("okx", DEAD), row(B, PAUSED)])), await see(host([row("okx", PAUSED), row(B, DEAD)])), await see(host([row("okx", DEAD), row(B, DEAD)])),
    await see(host([row("okx"), row(B)], { halt: { halted: true, source: "web" } }))], Array(5).fill("直接送"));
  eq("重開後停著 → 直接送;沒確認停住 → 那一句", [await see(host([row("okx"), row(B)], { reconciler: { alive: false, heartbeat_at: NOW, stopped: { reason: "machine_restart", gated: true } } })), (await see(host([row("okx"), row(B)], { reconciler: { alive: false, heartbeat_at: NOW, stopped: { reason: "machine_restart", gated: false } } })))[0]],
    ["直接送", "up.cf.body1Unconfirmed"]);
  eq("回報過期 → 讀不到那句,帳戶照列", await see(host([row("okx", PAUSED), row(B)]), { alive: false }), [UNK, "tr.mode.real OKX、Bybit"]);
  // 單帳戶:有沒有帳戶清單都跟以前一樣
  const solo = (id, o, top) => { const r = host([row(id, o)], top); return [r, { ...r, trade_accounts: undefined }]; }, two = async (rs) => [await see(rs[0]), await see(rs[1])];
  eq("單帳戶:在跑先問、停了與暫停直接送、模擬寫模擬", [await two(solo("okx")), await two(solo("okx", DEAD)), await two(solo("okx", PAUSED, PAUSED)), await two(solo("paper"))],
    [[[RUN, "tr.mode.real OKX"], [RUN, "tr.mode.real OKX"]], ["直接送", "直接送"], ["直接送", "直接送"], [[RUN, "tr.mode.paper cx.paperShort"], [RUN, "tr.mode.paper cx.paperShort"]]]);
  eq("只剩一個加開的帳戶 → 寫得出它的交易所", await see(host([row(B)])), [RUN, "tr.mode.real Bybit"]);
  process.exit(red ? 1 : 0);
})();
