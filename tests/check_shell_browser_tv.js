// 〔TradingView〕那一格的主行程(shell/browser/tv.js;spec tv-embedded-drawing-2026-12-24)。
//   ① 純邏輯(假的分頁、假的登入、假的時間):權限只放一項、一格、一個網域;沒登入先去登入頁、登入中途失效不打斷正在用的人;
//      記錄檔不帶網址、標的
//   ② 離屏 Electron(BLAVE_TEST_WINDOW=1,視窗不顯示、不連外):真的 createBrowser——沒開在中欄時 agent 工具碰不到這一格、切回同一格、
//      兩支權限 handler、真的 cookie。agent 看得到、動得了的界線在 check_shell_browser_user_page.js
// 跑法:node tests/check_shell_browser_tv.js
const GATE = require("./_electron_gate");
const path = require("path"), fs = require("fs"), os = require("os");
const BT = require("./_browser_turn");
const SHELL = path.join(__dirname, "..", "shell");
const T = require(path.join(SHELL, "browser", "tv.js"));
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const CHART = "https://www.tradingview.com/chart/";
const SIGNIN = T.TV_SIGNIN;

if (process.versions.electron) live(); else main().then(() => process.exit(red ? 1 : 0));

async function main() {
  // ── ① 權限 ──
  const D = { isMainFrame: true, requestingUrl: CHART };
  ok("權限:寫剪貼簿、那一格、主框架、tradingview.com → 放", T.permOk("clipboard-sanitized-write", true, D) === true);
  ok("權限:讀剪貼簿與其他每一項都不放", ["clipboard-read", "deprecated-sync-clipboard-read", "notifications", "media", "geolocation", "fullscreen", "unknown", "", undefined].every((p) => !T.permOk(p, true, D)));
  ok("權限:不是那一格(agent 分頁、登入視窗、沒有 webContents)不放", [false, undefined, null, 1].every((m) => !T.permOk("clipboard-sanitized-write", m, D)));
  ok("權限:子框架、別的網域、像的網域、http、沒有網址都不放", !T.permOk("clipboard-sanitized-write", true, { isMainFrame: false, requestingUrl: CHART })
    && ["https://example.com/", "https://tradingview.com.evil.io/", "http://www.tradingview.com/", "", undefined].every((u) => !T.permOk("clipboard-sanitized-write", true, { isMainFrame: true, requestingUrl: u })) && !T.permOk("clipboard-sanitized-write", true, null));

  // ── ① 流程 ──
  const rig = (o) => {
    const s = Object.assign({ tabs: {}, sent: [], opened: [], went: [], logs: [], slept: [], busy: false, on: true, inn: true, seq: 0, url: CHART, touch: 0 }, o);
    s.tv = T.createTv({ open: (u) => { const t = { id: "p" + (++s.seq), status: "ready", visible: true }; s.tabs[t.id] = t; s.opened.push(u); s.url = u; return { tab: t }; }, go: (t, _v, u) => { s.went.push(u); s.url = u; },
      tab: (id) => s.tabs[id] || null, view: (id) => (s.tabs[id] && !s.tabs[id].noView ? s.tabs[id] : null), url: () => s.url, busy: () => s.busy, enabled: () => s.on,
      signed: async () => { if (s.inn === "err") throw new Error("x"); return s.inn; }, touched: () => s.touch > 0,
      emit: (type, p) => s.sent.push(Object.assign({ type }, p)), sleep: async (ms) => { s.slept.push(ms); if (s.onSleep) s.onSleep(); }, log: (x) => s.logs.push(x) });
    return s;
  };
  ok("認得圖表頁與登入頁", T.isChart(CHART) && T.isChart("https://tw.tradingview.com/chart/AbC123/?symbol=X") && !T.isChart("https://www.tradingview.com/charts/") && !T.isChart("https://evil.io/chart/") && T.isSignin(SIGNIN) && !T.isSignin(CHART));
  let s = rig();
  { const [a, b] = await Promise.all([s.tv.open(), s.tv.open()]), c = await s.tv.open();
    ok("入口:連按兩下只開一格,之後切回同一格", a.id === b.id && a.existing === false && c.existing === true && c.id === a.id && s.opened.join() === CHART, s.opened); }
  ok("「不進瀏覽卡」的旗標只在真的開新分頁時送一次", s.sent.filter((e) => e.type === "pine_open").length === 1, s.sent);
  s.url = "https://example.com/"; await s.tv.open(); ok("那一格離開了 tradingview.com → 導回圖表,不另開", s.went.join() === CHART && s.opened.length === 1);
  s.tabs.p1.status = "failed"; ok("那一格打不開或關掉了 → 開新的", (await s.tv.open()).id === "p2");
  s.tv.adopt("p2", "p9"); ok("失敗頁按重試換了新分頁:跟著換", s.tv.owns("p9") && !s.tv.owns("p2") && !s.tv.owns(null)); s.tv.adopt("p5", "p6"); ok("…別的分頁重試不算", s.tv.owns("p9"));
  s = rig({ busy: true }); ok("「送進 TradingView」正在貼 → 忙碌,不開、不切", (await s.tv.open()).state === "busy" && !s.opened.length && !s.sent.length);
  s = rig({ on: false }); ok("內建瀏覽器關著 → 不開", (await s.tv.open()).state === "off" && !s.opened.length);
  s = rig(); await s.tv.open(); ok("新分頁連結:tradingview.com 留在同一格,別的網域、彈出視窗、別的分頁照舊", s.tv.sameTab("p1", "https://www.tradingview.com/symbols/BTCUSD/", "foreground-tab") && !s.tv.sameTab("p1", "https://example.com/", "foreground-tab") && !s.tv.sameTab("p1", CHART, "new-window") && !s.tv.sameTab("p7", CHART, "foreground-tab"));

  // ── ① 登入 ──
  s = rig({ inn: false }); { const r = await s.tv.open(); ok("沒登入 → 直接開登入頁,登入後回圖表", r.url === SIGNIN && s.opened.join() === SIGNIN && /[?&]next=\/chart\/$/.test(SIGNIN), s.opened); }
  s.inn = true; await s.tv.open(); ok("…登入了還停在登入頁,再按一次 → 圖表", s.went.join() === CHART);
  s = rig({ inn: "err" }); await s.tv.open(); ok("問不到有沒有登入 → 當有,不擋人", s.opened.join() === CHART);
  s = rig(); await s.tv.open(); s.inn = false; s.touch = 3; s.tabs.p1.visible = false; await s.tv.open(); ok("登入中途失效、圖表上動過、不在畫面上 → 先把那一頁帶回來,不換頁", !s.went.length);
  s.tabs.p1.visible = true; await s.tv.open(); ok("…已經在畫面上還按 → 去登入", s.went.join() === SIGNIN);
  s = rig(); await s.tv.open(); s.inn = false; await s.tv.cookie(false); ok("登入中途失效:頁面不動", !s.went.length);
  await s.tv.navigated("p1"); ok("…那一頁自己重載、又是圖表 → 帶去登入頁", s.went.join() === SIGNIN);
  s.url = CHART; await s.tv.navigated("p1"); ok("…他自己又回到圖表:不再帶第二次(不打轉)", s.went.length === 1);
  await s.tv.navigated("p7"); ok("…別的分頁換頁不理", s.went.length === 1);
  s = rig({ inn: false }); await s.tv.open(); s.inn = true; await s.tv.cookie(true); ok("登入成功、那一頁沒有自己轉回 → 等一下替他轉回圖表", s.slept.join() === String(T.BACK_AFTER_MS) && s.went.join() === CHART);
  s = rig({ inn: false }); await s.tv.open(); s.inn = true; s.onSleep = () => { s.url = CHART; }; await s.tv.cookie(true); ok("…它自己轉了就不動", !s.went.length);
  s = rig({ inn: false }); await s.tv.open(); s.inn = true; s.url = "https://www.tradingview.com/accounts/two-factor/"; await s.tv.cookie(true); ok("…在兩步驟驗證那類頁面:不動", !s.went.length && !s.slept.length);

  s = rig(); await s.tv.open(); await s.tv.navigated("p1"); await s.tv.cookie(true);
  s.tv.allow("request", "p1", "notifications", D);
  ok("記錄檔:做了什麼、有沒有登入;沒有網址、標的", s.logs.some((x) => x.ev === "open" && x.signed === true) && s.logs.some((x) => x.ev === "permission" && x.ok === false) && !/https?:|BTC/.test(JSON.stringify(s.logs)), s.logs);

  // ── 接線 ──
  const ix = fs.readFileSync(path.join(SHELL, "browser", "index.js"), "utf8"), mn = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
  ok("兩支權限 handler 都走同一個判斷;別處沒有放行", (ix.match(/setPermission(Request|Check)Handler\(/g) || []).length === 2 && /setPermissionRequestHandler\(\(wc, perm, cb, details\) => cb\(tv\.allow\("request", wc \? wcTab\.get\(wc\.id\) : null, perm, details\)\)\);/.test(ix) && /setPermissionCheckHandler\(\(wc, perm, _origin, details\) => tv\.allow\("check", wc \? wcTab\.get\(wc\.id\) : null, perm, details\)\);/.test(ix));
  // 開關只有 main.js 的 TV_DRAWING 一個;照原文切出來跑,打包版(發佈與沒蓋章的)、開發版各問一次
  const sw = /const TV_DRAWING = (true|false);\nconst tvDrawOn = [^\n]+\n/.exec(mn);
  const on = (packed, stamped, env, flag) => new Function("app", "require", "process", (flag === undefined ? sw[0] : sw[0].replace(/TV_DRAWING = \w+;/, "TV_DRAWING = " + flag + ";")) + "return tvDrawOn();")({ isPackaged: packed }, () => ({ blaveRelease: stamped }), { env: env ? { BLAVE_TV_DRAWING: "1" } : {} });
  ok("發佈版的入口是開的,不靠環境變數;開發版也是", !!sw && on(true, true, false) === true && on(true, false, false) === true && on(false, false, false) === true);
  ok("常數改成 false:發佈版關掉,環境變數打不開;開發版預設關、要明確打開", !!sw && on(true, true, false, false) === false && on(true, true, true, false) === false && on(false, false, false, false) === false && on(false, false, true, false) === true);
  ok("關著時主行程不開頁、不放權限(都看 enabled),也不告訴 agent 用戶開著哪一頁", /tvDraw: tvDrawOn\(\),/.test(mn) && /enabled: \(\) => o\.tvDraw === true && !!prefs\.enabled,/.test(ix) && /function openPage\(sessionId, opts\) \{\n\s*if \(o\.tvDraw !== true /.test(ix));
  { const q = rig({ on: false }); await q.tv.open(); ok("…關著:沒有哪一格是它的,權限也不放", !q.sent.length && !q.tv.allow("request", "p1", "clipboard-sanitized-write", D)); }
  ok("記錄檔只有開發版寫", /tvLog: app\.isPackaged \? null : path\.join\(BASE, "state", "tv-drawing-dev\.log"\)/.test(mn));
  ok("agent 讀出的端點也只有開發版記", /\.\.\.\(tvDrawOn\(\) && !app\.isPackaged \? \{ BLAVE_TV_READ_LOG: path\.join\(BASE, "state", "tv-drawing-read\.log"\) \} : \{\}\),/.test(mn));
  ok("剪貼簿只有編輯器貼上會讀", fs.readdirSync(path.join(SHELL, "browser")).filter((f) => /clipboard\s*\.\s*read|\.read\(\)\) \|\| \[\]|\.readHTML\(/.test(fs.readFileSync(path.join(SHELL, "browser", f), "utf8"))).join() === "cdp.js");
  ok("登入只看那顆 cookie 在不在,不讀值", (ix.match(/cookies\.get\(/g) || []).length === 1 && /const tvSignedIn = async \(\) => \(await session\(\)\.cookies\.get\(\{ url: TV_CHART, name: TV_LOGIN \}\)\)\.length > 0;/.test(ix) && /signed: tvSignedIn,/.test(ix) && !/\bc\.value\b/.test(ix));
  const bin = GATE.bin(SHELL, "②"); if (!bin) return;
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-tv-"));
  const run = require("child_process").spawnSync(bin, [__filename, "--use-mock-keychain"], { stdio: "inherit", env: { ...process.env, ELECTRON_ENABLE_LOGGING: "", BLAVE_TEST_USERDATA: tmp } });
  fs.rmSync(tmp, { recursive: true, force: true });
  if (run.status || run.signal) { red++; console.log("FAIL  ② Electron 段", run.status, run.signal); }
}

function live() {
  const electron = require("electron"), { app, BrowserWindow, session } = electron;
  const tmp = process.env.BLAVE_TEST_USERDATA || fs.mkdtempSync(path.join(os.tmpdir(), "blave-tv-"));
  app.setPath("userData", tmp);
  const nap = (ms) => new Promise((r) => setTimeout(r, ms)), until = async (f, ms) => { for (const end = Date.now() + (ms || 8000); Date.now() < end;) { if (await f()) return true; await nap(50); } return false; };
  app.whenReady().then(async () => {
    const win = new BrowserWindow({ width: 1200, height: 800, show: false }); await win.loadURL("data:text/html,<p>host</p>");
    const ses = session.fromPartition("persist:agent-browser");
    const page = (u) => `<title>${u.hostname}</title><meta charset="utf-8"><body><article>${"Words. ".repeat(80)}</article><a id="a" target="_blank" href="https://www.tradingview.com/symbols/BTCUSD/">x</a>
      <script>window.ask=async(n)=>{try{return (await navigator.permissions.query({name:n})).state}catch(e){return "err"}}</script></body>`;
    await ses.protocol.handle("https", (req) => new Response(page(new URL(req.url)), { headers: { "content-type": "text/html" } }));   // 不連外:https 全部由這裡回
    const sent = [], realSend = win.webContents.send.bind(win.webContents);
    win.webContents.send = (ch, ev) => { if (ch === "browser-event") sent.push(ev); return realSend(ch, ev); };
    const log = path.join(tmp, "state", "tv.log");
    const B = require(path.join(SHELL, "browser")).createBrowser({ electron, stateDir: path.join(tmp, "snaps"), getWin: () => win, uiLang: () => "zh", track: () => {}, version: "test", tvLog: log, tvDraw: true });
    await BT.begin(B, win, "desktop-tvtest01");
    const call = async (n, a) => JSON.parse((await B._call(n, a || {}, { live: () => true })).content[0].text);
    try {
      const who = { url: CHART, name: "sessionid", value: "x", domain: ".tradingview.com", path: "/", secure: true };
      { const r0 = await B.tvOpen(), t0 = B._tabs.get(r0.id); ok("② 沒登入 → 登入頁", r0.url === SIGNIN && (await until(() => t0.status === "ready")), r0);
        B.expand(r0.id, { x: 0, y: 0, width: 700, height: 600 });
        await ses.cookies.set(who); const w0 = electron.webContents.getAllWebContents().find((w) => /tradingview/.test(w.getURL()));
        ok("② 登入那顆 cookie 出現 → 替他回圖表", await until(() => w0.getURL() === CHART, 8000), w0.getURL());
        B._tabs.close(r0.id); sent.length = 0; }
      const o = await B.tvOpen(), t = B._tabs.get(o.id);
      ok("② 開的是用戶的分頁,沒有給 agent 的代號", t.by === "user" && t.alias === null, t);
      ok("② 載入完成", await until(() => t.status === "ready"), t.status);
      const ev = sent.map((e) => e.type); ok("② 先送旗標、再開頁(不進 agent 的瀏覽卡)", ev.indexOf("pine_open") >= 0 && ev.indexOf("pine_open") < ev.indexOf("page_open"), ev);
      const list = await call("browser_tabs");
      ok("② 送出時沒開在中欄:agent 列不到這一格", !JSON.stringify(list).includes("tradingview"), list);
      for (const n of ["browser_read", "browser_snapshot", "browser_click"]) { const r = await call(n, { tab: o.id, ref: "@e1" }); ok("② …用分頁 id 也碰不到:" + n, r.ok === false && r.error === "not_found", r); }
      const ex = B.expand(o.id, { x: 0, y: 0, width: 700, height: 600 }); ok("② 展開:是活的那一格、標成這個功能的", ex.live === true && ex.tv === true && ex.by === "user", ex);
      ok("② 再按一次:同一格", (await B.tvOpen()).id === o.id && B._tabs.all().length === 1);
      const wc = electron.webContents.getAllWebContents().find((w) => w.getURL().startsWith(CHART));
      const q = (n) => wc.executeJavaScript(`ask(${JSON.stringify(n)})`);
      ok("② 那一格:寫剪貼簿可以、讀剪貼簿與通知不行", (await q("clipboard-write")) === "granted" && (await q("clipboard-read")) === "denied" && (await q("notifications")) === "denied", [await q("clipboard-write"), await q("clipboard-read"), await q("notifications")]);
      const ag = await call("browser_open", { url: "https://www.tradingview.com/ideas/" }); await call("browser_wait", { tab: ag.tab });
      const awc = electron.webContents.getAllWebContents().find((w) => w.getURL().includes("/ideas/"));
      ok("② agent 自己開的同網站分頁:寫剪貼簿也不行", !!awc && (await awc.executeJavaScript('ask("clipboard-write")')) === "denied");

      B.collapse();
      ok("② 收起再打開:同一份文件", B.expand(o.id, { x: 0, y: 0, width: 700, height: 600 }).live && wc.getURL() === CHART);
      { const cv = win.contentView.children.find((c) => c.webContents && c.webContents.id === wc.id), box = { x: 0, y: 0, width: 700, height: 600 }, inner = () => wc.executeJavaScript("innerWidth+'x'+innerHeight"); await until(async () => (await inner()) === "700x600"); const was = await inner();
        B.bounds(Object.assign({ away: true }, box)); const off = cv.getBounds(); ok("② 有浮層壓到:整格移到視窗外,大小不變、頁面不重排", off.x >= win.getContentSize()[0] && off.width === 700 && off.height === 600 && (await inner()) === was, [off, was]);
        B.bounds(box); ok("② 浮層收掉:回到原位", JSON.stringify(cv.getBounds()) === JSON.stringify(box), cv.getBounds()); }
      wc.focus(); wc.sendInputEvent({ type: "mouseDown", x: 5, y: 5, button: "left", clickCount: 1 }); wc.sendInputEvent({ type: "mouseUp", x: 5, y: 5, button: "left", clickCount: 1 }); await until(() => t.userControl, 2000);
      const before = B._tabs.all().length; await wc.executeJavaScript('document.getElementById("a").click()', true);
      ok("② 新分頁連結在同一格載入", (await until(() => wc.getURL().includes("/symbols/BTCUSD/"), 4000)) && B._tabs.all().length === before, [wc.getURL(), B._tabs.all().length, before]);
      await wc.loadURL("https://example.com/"); ok("② 離開網站:權限不放", (await q("clipboard-write")) === "denied");
      await B.tvOpen(); ok("② 再按入口:導回圖表", await until(() => wc.getURL() === CHART, 4000), wc.getURL());
      const text = fs.readFileSync(log, "utf8"); ok("② 記錄檔有權限名,沒有網址、cookie 的值", /"ev":"permission"/.test(text) && /"name":"clipboard-sanitized-write"/.test(text) && !/https?:|"x"/.test(text), text.slice(0, 500));
      B.setPrefs({ enabled: false }); ok("② 設定關掉:不開", (await B.tvOpen()).state === "off");
    } catch (e) { ok("② 沒有例外", false, String((e && e.stack) || e)); }
    const others = () => electron.webContents.getAllWebContents().filter((w) => w.id !== win.webContents.id && !w.isDestroyed());
    for (const t of B._tabs.all()) B._tabs.close(t.id);
    await until(() => !others().length, 5000); BT.end(B);
    console.log(red ? `\n${red} FAILED` : "\nALL PASS"); app.exit(red ? 1 : 0);
  });
}
