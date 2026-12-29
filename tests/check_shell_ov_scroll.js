// 自動下單每分鐘自己重畫,正在看下面的人不能被拉回上面(12-29 Wei 實機)。假節點量不到捲動,所以在真的 Chromium 裡量(看不見的視窗)。
// 根因:總覽邊清空邊接,接到一半為了記號的字寬量了一次版面,捲動位置被夾到還沒接完的高度。
//   總覽:重畫、權益／績效讀不到、讀回來,捲到一半與捲到底都留在原處,整頁高度也不變;連著讀不到滿 3 分鐘才在圖下面講;換期間就不留上一份
//   其他分頁:重畫後留在原處
// 跑法:BLAVE_TEST_WINDOW=1 node tests/check_shell_ov_scroll.js(沒設就 SKIP)
const fs = require("fs"), path = require("path"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell");
const GATE = require("./_electron_gate");
if (!process.versions.electron) {
  const bin = GATE.bin(SHELL, "總覽捲動"); if (!bin) process.exit(0);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-ovscroll-"));
  const r = require("child_process").spawnSync(bin, [__filename], { stdio: "inherit", env: { ...process.env, BLAVE_TEST_USERDATA: tmp } });
  fs.rmSync(tmp, { recursive: true, force: true }); process.exit(r.status == null ? 1 : r.status);
}
const { app, BrowserWindow } = require("electron");
app.setPath("userData", process.env.BLAVE_TEST_USERDATA);
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  ← " + JSON.stringify(d))); if (!c) red++; };
setTimeout(() => { console.log("FAIL  逾時(120 秒)"); process.exit(1); }, 120000).unref();
const STUB = `window.blave = new Proxy({}, { get: (_, k) => typeof k !== "string" ? undefined : k.startsWith("on") || k === "tradeLabels" ? () => {}
  : async () => ({ getLocale: "zh-TW", loadConnection: { kind: "claude" }, detectAgents: { claude: { installed: true, loggedIn: true }, codex: { installed: false } }, listStrategies: [], listSessions: [], loadSession: [], loadSessionImages: [], updateState: { phase: "idle", current: "0.0.0" } })[k] });`;

// 頁面裡跑的:假的讀取(X.eq／X.pf = ok｜bad｜throw),其餘都是 trade.js 本尊
function page() {
  clearTimeout(TRP.timer); trPoll = async () => {}; trPollSoon = () => {}; TRP.started || trInit(); clearTimeout(TRP.timer);
  const D = 86400, NOW = Math.floor(Date.now() / 1000), X = { eq: "ok", pf: "ok" }, m = (value) => ({ status: "ok", value, window_days: 90 });
  const curve = (n) => Array.from({ length: n + 1 }, (_, i) => ({ ts: NOW - (n - i) * D, equity: 1000 + i * 3 + (i % 4), basis: "total" }));
  const eq = (q) => ({ code: "OK", curve: curve(q.days), currency: "USDT", venue: "okx", baseline_ts: NOW - 200 * D, today: { pnl: 3, start_equity: 1000 }, unrealized: 4, total: 90 });
  const flow = { id: "f1", day: "2026-12-10", ts: NOW - 5 * D, venue: "okx", currency: "USDT", type: "in", source: "detected", amount: 100, mark_amount: null, mark_direction: null, adjusted: "none", markable: true };
  const pf = (q) => ({ code: "OK", currency: "USDT", pnl_curve: curve(q.days).map((p) => ({ ts: p.ts, pnl: p.equity - 1000 })), drawdown_curve: curve(q.days).map((p) => ({ ts: p.ts, value: 0.01 })), monthly_returns: [{ year: 2026, month: 11, value: 0.02 }], yearly_returns: [{ year: 2026, value: 0.02 }],
    flows: [flow], markable_venues: ["okx"], metrics: { cumulative_return: m(0.1), max_drawdown: m(0.05), current_drawdown: m(0.01), annual_return: m(0.4), sharpe: m(1.2), win_day_ratio: m(0.5), volatility: m(0.2), trade_count: m(9) } });
  const read = (k, f, bad) => async (q) => { if (X[k] === "throw") throw new Error("x"); return X[k] === "ok" ? f(q) : bad; };
  const on = { credentials: true, pair: true, order: true, account: true }, live = { ok: true, equity: 1200, currency: "USDT", positions: {} }, row = (id) => ({ id, venue: id.replace(/__a\d+$/, ""), name: id, kind: "normal", bound: true, halt: { halted: false }, heartbeat_at: NOW, alive: true, account: live });
  const report = (multi) => ({ reported_at: NOW, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: NOW }, venues: multi ? { okx: on, bybit__a2: { ...on, order: false, account: false } } : { okx: on }, ...(multi ? { trade_accounts: ["okx", "bybit__a2"].map(row) } : {}),
    account: { ok: true, read_at: NOW, venues: { okx: live, ...(multi ? { bybit__a2: live } : {}) } }, config: { amounts: { a: 5 }, exchanges: { a: "okx" }, allocations: multi ? { a: { okx: 5 } } : {} }, states: { a: { symbol: "BTCUSDT", position: 1 } }, events: [], order_errors: [],
    orders: Array.from({ length: 60 }, (_, i) => ({ ts: NOW - 60 * (i + 1), symbol: "BTCUSDT", action: "BUY", signed_diff: 10, exchange: "okx", account: "okx", legs: [], fill_state: i % 9 ? "filled" : "unconfirmed" })) });
  const api = { tradeEquity: read("eq", eq, { code: "UNREACH", curve: [] }), tradePerformance: read("pf", pf, { code: "UNREACH" }), mobileViewState: async () => ({ signedIn: true, visible: true, on: true }),
    tradeEvents: async () => ({ code: "OK", events: Array.from({ length: 12 }, (_, i) => ({ id: i + 1, ts: NOW - 3600 * (i + 1), type: i % 2 ? "halt" : "resume", venue: null, payload: { source: "web" } })) }) };
  let box = null;
  window.T = { X,
    async open(env, multi, tab, scope) {
      Object.assign(X, { eq: "ok", pf: "ok" }); ENV.cur = env; TR = TR_BAGS[env]; Object.assign(TR.api, api); TR.open = true; TR.view = "tr"; TR.tab = tab; TR.scope = scope || null; TR.sig = {}; TR.list = [{ name: "a", displayName: "a" }]; TR.listLoaded = true;
      TR.st = { running: true, alive: true, report: report(multi), cloud: { code: "OK", epoch: 1, machine: { state: "running" }, strategies: [] } };
      Object.assign(TR.ov, { days: 30, at: Date.now(), auth: trOvAuthSig(), curve: null, perf: null, got: null, more: false, gate: null });
      for (const id of ["main-empty", "rp"]) $(id).hidden = true; $("tr").hidden = false; for (const x of ["over", "pos", "assets", "hist", "set"]) $("tr-" + x).hidden = x !== tab;
      box = $("tr-" + tab); if (tab === "over") await trLoadCurve(); else trPaintTab(); box.scrollTop = 0; return box.scrollHeight - box.clientHeight; },
    async load(eq, pf) { Object.assign(X, { eq, pf }); await trLoadCurve(); return this.at(); },
    async days(n) { TR.ov.days = n; return this.load("bad", "bad"); },
    paint() { TR.sig = {}; trPaintTab(); return this.at(); },
    to(y) { box.scrollTop = y; return this.at(); },
    late() { for (const k in TR.ov.got) TR.ov.got[k].at -= 180000; },
    // [捲到哪, 整頁多高, 還有沒有曲線, 「讀不到」講了幾句]
    at: () => [Math.round(box.scrollTop), box.scrollHeight, box.querySelectorAll(".ov-frame").length, [...box.querySelectorAll(".pf-state, .pf-foot")].filter((x) => /讀不到/.test(x.textContent)).length] };
}
app.whenReady().then(async () => {
  const pre = path.join(app.getPath("userData"), "stub.js"); fs.writeFileSync(pre, STUB);
  const w = new BrowserWindow({ width: 1280, height: 640, show: false, webPreferences: { offscreen: true, preload: pre, contextIsolation: false, sandbox: false } });
  await w.loadFile(path.join(SHELL, "renderer", "index.html")); await new Promise((r) => setTimeout(r, 1000));
  const js = (s) => w.webContents.executeJavaScript(s, true).catch((e) => { throw new Error(s.slice(0, 80) + ": " + e.message); }), J = JSON.stringify;
  await js("(" + page + ")()");
  for (const [env, multi, scope] of [["cloud", false], ["cloud", true], ["local", false], ["local", true, "okx"]]) {
    const n = (env === "cloud" ? "雲端" : "這台電腦") + (multi ? scope ? "、多帳戶看一個" : "、全部帳戶" : "、單帳戶"), max = await js(`T.open(${J(env)}, ${multi}, "over", ${J(scope || null)})`);
    for (const [say, y] of [["捲到一半", 370], ["捲到底", max]]) {
      const was = await js(`T.to(${y})`), got = {};
      for (const [k, s] of [["重畫", "T.paint()"], ["權益讀不到", 'T.load("bad", "ok")'], ["權益讀回來", 'T.load("ok", "ok")'], ["績效讀不到", 'T.load("ok", "bad")'], ["績效讀回來", 'T.load("ok", "ok")'], ["兩份都斷線", 'T.load("throw", "throw")'], ["又一輪", 'T.load("throw", "throw")'], ["都讀回來", 'T.load("ok", "ok")']]) got[k] = await js(s);
      ok(`${n} ${say}:${Object.keys(got).join("、")},位置與整頁高度都不變`, max > 400 && was[0] === y && was[2] === 1 && Object.values(got).every((g) => J(g) === J(was)), { max, was, got });
    }
    await js("T.to(370)"); await js("T.late()"); const late = await js('T.load("bad", "bad")'), back = await js('T.load("ok", "ok")');
    ok(`${n} 連著 3 分鐘讀不到:曲線還在、位置不變,績效與曲線下面各講一句;讀回來就收掉`, late[0] === 370 && late[2] === 1 && late[3] === 2 && back[0] === 370 && back[3] === 0, [late, back]);
    const other = await js("T.days(7)"); ok(`${n} 換了期間又讀不到:不拿上一個期間的來畫`, other[2] === 0 && other[3] === 2, other);
  }
  for (const env of ["cloud", "local"]) for (const multi of [false, true]) for (const tab of ["pos", "assets", "hist", "set"]) {
    w.setContentSize(1280, tab === "hist" ? 640 : 300); await new Promise((r) => setTimeout(r, 150));
    const max = await js(`T.open(${J(env)}, ${multi}, ${J(tab)})`); if (max < 1) continue;   // 這一頁沒有得捲
    const was = await js(`T.to(${max})`), now = await js("T.paint()"); ok(`${env}${multi ? " 多帳戶" : ""} ${tab}:重畫後留在原處`, now[0] === was[0] && was[0] > 0, [was, now]);
  }
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
}).catch((e) => { console.log("FAIL  " + e.stack); process.exit(1); });
