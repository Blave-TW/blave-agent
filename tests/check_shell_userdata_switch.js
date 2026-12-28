// 資料頁(接資料批 1)總開關:shell/main.js USER_DATA_ON。0.1.69 關;0.1.70 開(出貨狀態)。
// 關:選單沒有「資料」、ud-* 回 DISABLED、報告與自動下單頁不出舊資料句、ud_* 埋點不送、隱私清單不列第 16 條。
// 開:同一批函式照舊。兩種都用從原文切出來的函式真的跑一次,不只比對字。機器端只看外殼帶的 BLAVE_USER_DATA(tests/check_userdata.py)。不開 Electron。
// 跑法:node tests/check_shell_userdata_switch.js
const fs = require("fs"), path = require("path");
const S = path.join(__dirname, "..", "shell"), R = path.join(S, "renderer");
const main = fs.readFileSync(path.join(S, "main.js"), "utf8"), src = fs.readFileSync(path.join(R, "userdata.js"), "utf8"), app = fs.readFileSync(path.join(R, "app.js"), "utf8");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };
// 從 "function name(" 切到配對的右大括號
function cut(text, name) {
  let i = text.indexOf("async function " + name + "(");
  if (i < 0) i = text.indexOf("function " + name + "(");
  if (i < 0) throw new Error("找不到 " + name);
  let d = 0, j = text.indexOf("{", i);
  for (; j < text.length; j++) { if (text[j] === "{") d++; else if (text[j] === "}" && --d === 0) break; }
  return text.slice(i, j + 1);
}

// ── 出貨狀態 ──
ok("出貨狀態:主行程 USER_DATA_ON 是開的(只有這一個常數決定)", /^const USER_DATA_ON = true;$/m.test(main) && (main.match(/USER_DATA_ON = /g) || []).length === 1);
{ const envOf = (on) => new Function("USER_DATA_ON", main.match(/^(const USER_DATA_ENV = [^\n]+)$/m)[1] + "; return USER_DATA_ENV;")(on);
  ok("機器端的開關由 USER_DATA_ON 推出來:開 → BLAVE_USER_DATA=1、關 → 不帶", JSON.stringify(envOf(true)) === '{"BLAVE_USER_DATA":"1"}' && JSON.stringify(envOf(false)) === "{}"
    && /^ENABLED = os\.environ\.get\("BLAVE_USER_DATA"\) == "1"$/m.test(fs.readFileSync(path.join(__dirname, "..", "lib", "userdata.py"), "utf8")));
  ok("會寫 userdata/ 的四條子行程都帶 USER_DATA_ENV:聊天回合、資料頁的 python、收集腳本的 python、常駐程式", (main.match(/USER_DATA_ENV\b/g) || []).length === 5
    && /createCollect\(\{ ws: WS, python: VENV_PY, extraEnv: USER_DATA_ENV[,}]/.test(main)
    && /Object\.assign\(e, \{ BLAVE_AGENT_LOCAL: "1", PYTHONIOENCODING: "utf-8" \}, opts\.extraEnv \|\| \{\}, extra \|\| \{\}\);/.test(fs.readFileSync(path.join(S, "collect.js"), "utf8"))
    && /    \.\.\.USER_DATA_ENV,\n    LANG: process\.env\.LANG \|\| "zh_TW\.UTF-8",/.test(main)
    && /ws: WS, python: VENV_PY, extraEnv: USER_DATA_ENV,/.test(main)
    && /extraEnv: \{ \.\.\.testHangEnv\(process\.env, app\.isPackaged\), \.\.\.USER_DATA_ENV \},/.test(main)
    && /Object\.assign\(env, opts\.extraEnv\);/.test(fs.readFileSync(path.join(S, "userdata.js"), "utf8"))); }
ok("畫面起手是關的,只認主行程 feature-flags 回的 userData === true", /^const UD = \{ on: false,/m.test(src) && /UD\.on = !!\(f && f\.userData === true\);/.test(src) && /\.catch\(\(\) => \{ UD\.on = false; srcCat\(false\); \}\)/.test(src));
ok("feature-flags 多帶 userData(拒收時也是 false;0.2.0 另帶團隊開關 team)", /handle\("feature-flags", \(\) => \(\{ cloudHandoff: cloudHandoffOn\(\), userData: USER_DATA_ON, team: TEAM_ON \}\), \{ cloudHandoff: false, userData: false, team: false \}\);/.test(main));

// ── ud-* IPC ──
const chans = main.match(/udHandle\("ud-[a-z-]+"/g) || [], plain = main.match(/[^d]handle\("ud-/g) || [];
ok("27 個 ud-*(批 1 的 16 個＋收集腳本 11 個 ud-sc-*;0.1.74 加 ud-sc-drafts 待啟用列)全部經過 udHandle,沒有漏掉直接 handle 的", chans.length === 27 && plain.length === 0
  && ["try", "cards", "drafts", "target", "discard", "enable", "reconfirm", "run", "pause", "resume", "log"].every((k) => chans.includes('udHandle("ud-sc-' + k + '"')));
ok("ud_sc_run 的游標掃描在總開關關著時不跑(主行程每分鐘那一支先看 USER_DATA_ON)", /setInterval\(\(\) => \{\n    if \(!USER_DATA_ON \|\| !fs\.existsSync\(WS\)\) return;\n    try \{ for \(const ev of collect\.runEvents/.test(main));
const mkHandle = (on) => {
  const reg = {};
  const handle = (ch, fn, denied) => { reg[ch] = { fn, denied }; };
  new Function("handle", "USER_DATA_ON", "reg", cut(main, "udOffReply") + "\nconst udHandle = " + main.match(/const udHandle = ([^\n]+?);   \/\//)[1] + ";\n"
    + "udHandle('ud-list', () => ({ ok: true, sets: [1] }), { ok: false, error: 'NOT_ALLOWED', sets: [] });"
    + "udHandle('ud-has-map', () => true, false); udHandle('ud-snap', () => ({ a: 1 }), {}); udHandle('ud-stale', () => ['x'], []);")(handle, on, reg);
  return reg;
};
{ const off = mkHandle(false), on = mkHandle(true);
  ok("關:ud-list 回 { ok:false, error:DISABLED, sets:[] }(形狀同拒收,畫面讀得懂)", JSON.stringify(off["ud-list"].fn()) === '{"ok":false,"error":"DISABLED","sets":[]}');
  ok("關:回 false／{}／[] 的那幾條照原本的拒收值回,不跑真的函式", off["ud-has-map"].fn() === false && JSON.stringify(off["ud-snap"].fn()) === "{}" && JSON.stringify(off["ud-stale"].fn()) === "[]");
  ok("開:照舊呼叫真的函式", on["ud-list"].fn().sets[0] === 1 && on["ud-has-map"].fn() === true && on["ud-snap"].fn().a === 1 && on["ud-stale"].fn()[0] === "x");
  ok("頁面來源不對時的拒收值不變(仍是原本的 denied)", off["ud-list"].denied.error === "NOT_ALLOWED" && on["ud-list"].denied.error === "NOT_ALLOWED"); }

// ── 埋點 ──
{ const udTmName = new Function(cut(main, "udTmName") + "; return udTmName;")();
  ok("資料頁的埋點名:ud_* 與 side_menu_data;別的不算(收集腳本的新名字都是 ud_ 開頭)", ["ud_add_script", "ud_sc_reconfirm", "ud_sc_run_now", "ud_sc_pause", "ud_sc_resume", "ud_sc_err_view", "ud_sc_fix", "ud_sc_card_shown", "ud_sc_bad_shown", "ud_sc_run", "ud_xfer_blocked"].every(udTmName) && udTmName("ud_fill_ok") && udTmName("ud_stale_shown") && udTmName("side_menu_data") && !udTmName("side_menu_set") && !udTmName("lib_pick") && !udTmName(null));
  const relay = (on, name, ev) => {
    const sent = [];
    const ipc = {}; const ipcMain = { on: (ch, f) => { ipc[ch] = f; } };
    const lines = main.match(/  ipcMain\.on\("track-feature"[^\n]+\n[^\n]*\n  ipcMain\.on\("track-event"[^\n]+/)[0];
    // TEAM_ON／teamTmName:0.2.0 同一行多一道團隊開關(這裡只驗資料頁那一道,團隊那道在 tests/check_shell_team.js);給開著,不擋這裡的事件
    new Function("ipcMain", "fromOurPage", "USER_DATA_ON", "udTmName", "TEAM_ON", "teamTmName", "tm", "require", lines)(ipcMain, () => true, on, udTmName, true, () => false, () => ({ track: (e, p) => sent.push(e + ":" + (p && p.name || "")) }), () => ({ FROM_RENDERER: ["ud_stale_shown", "lib_pick"] }));
    if (name) ipc["track-feature"]({}, name); else ipc["track-event"]({}, ev, {});
    return sent;
  };
  ok("關:畫面送來的 ud_* 功能名、side_menu_data、ud_stale_shown 事件都不送", relay(false, "ud_stale_go").length === 0 && relay(false, "side_menu_data").length === 0 && relay(false, null, "ud_stale_shown").length === 0);
  ok("關:別的埋點照送", relay(false, "lib_pick").length === 1 && relay(false, null, "lib_pick").length === 1);
  ok("開:ud_* 照送", relay(true, "ud_stale_go").length === 1 && relay(true, null, "ud_stale_shown").length === 1); }

// ── 畫面 ──
const mkUi = (on) => {
  const els = { "rp-ud": { hidden: false }, "tr-ud": { hidden: false } }, calls = [];
  const ctx = new Function("$", "ENV", "calls", "on",
    "const UD = { on, tradeCache: null }; const UD_STALE_TTL_MS = 1;"
    + "async function udStaleFor() { calls.push('stale'); return []; }"
    + "const window = { blave: { udTradeStale: async () => { calls.push('trade'); return []; }, udList: async () => { calls.push('list'); return { ok: true, sets: [] }; } } };"
    + "function udStaleLine() {} function udCountSet() {}"
    + cut(src, "udOn") + "\n" + cut(src, "udPaintRp") + "\n" + cut(src, "udCount") + "\n" + cut(src, "udOpen")
    + "\nreturn { udPaintRp, udCount, udOpen };")((id) => els[id], { cur: "local" }, calls, on);
  return { ctx, els, calls };
};
(async () => {
  { const u = mkUi(false);
    await u.ctx.udPaintRp("txf_ma"); await u.ctx.udCount(); const opened = await u.ctx.udOpen(null);
    ok("關:策略頁的舊資料句藏著、不去讀;選單不數過期;資料頁打不開", u.els["rp-ud"].hidden === true && u.calls.length === 0 && opened === undefined); }
  { const u = mkUi(true);
    await u.ctx.udPaintRp("txf_ma"); await u.ctx.udCount();
    ok("開:策略頁照舊去讀這支用到的資料、選單照舊數過期", u.calls.includes("stale") && u.calls.includes("list")); }
  ok("關:自動下單頁那一句同一道擋", /async function udPaintTrade\(force\) \{\n  const n = \$\("tr-ud"\); if \(!n\) return;\n  if \(!udOn\(\) \|\| /.test(src));
  ok("選單「資料」列只在開著時出", /if \(typeof udMenuRow === "function" && udOn\(\)\) \{/.test(app));
  { const keys = ["priv.c.feat.15", "priv.c.feat.16", "priv.c.feat.17"], tvKeys = ["priv.c.feat.26", "priv.c.feat.27", "priv.c.feat.28", "priv.c.feat.29"];
    // 0.2.0 同一個 filter 多一道團隊開關(第 19 條;tests/check_shell_team.js、check_shell_settings.js 驗),這裡只看資料頁那一道
    const line = app.match(/keys\.filter\((\(k\) => \(k !== "priv\.c\.feat\.16" \|\| \(typeof udOn === "function" && udOn\(\)\)\) && \(k !== "priv\.c\.feat\.19" \|\| \(typeof teamOn === "function" && teamOn\(\)\)\) && \(!\["priv\.c\.feat\.27", "priv\.c\.feat\.28", "priv\.c\.feat\.29"\]\.includes\(k\) \|\| \(typeof TV !== "undefined" && TV\.draw === true\)\))\)\.forEach/);
    const f = (on) => keys.filter(new Function("udOn", "teamOn", "return " + line[1] + ";")(() => on, () => false));
    ok("隱私清單:關著不列第 16 條(資料頁),開著照列", line && f(false).join() === "priv.c.feat.15,priv.c.feat.17" && f(true).length === 3);
    const g = (TV) => tvKeys.filter(new Function("udOn", "teamOn", "TV", "return " + line[1] + ";")(() => true, () => true, TV));
    ok("隱私清單:TradingView 入口沒開就不列第 27、28、29 條,開著照列", line && g({ draw: false }).join() === "priv.c.feat.26" && g({ draw: true }).length === 4); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})();
