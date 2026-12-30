// 登入鈕放在別的網站的 iframe 裡(Google 的就是):用戶第一下就要開出登入視窗;不是用戶按的不開(shell/browser/index.js 的 before-mouse-event)。
// 離屏 Electron(BLAVE_TEST_WINDOW=1,全透明、不連外):兩個網站都是本機的替身,滑鼠走 CDP(跟真滑鼠一樣由瀏覽器派到 iframe 裡)。
// 跑法:BLAVE_TEST_WINDOW=1 node tests/check_shell_browser_signin_press.js
const GATE = require("./_electron_gate");
const path = require("path"), fs = require("fs"), os = require("os");
const BT = require("./_browser_turn");
const PAINT = require("./_painting");
const SHELL = path.join(__dirname, "..", "shell");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const INPUT = /^browser_(click|fill|type|press)$/;   // agent 會送真滑鼠、真按鍵的工具
const SITE = "https://site.test/signin", IDP = "https://accounts.google.com/";

if (process.versions.electron) live(); else main();

function main() {
  const bin = GATE.bin(SHELL, "全部"); if (!bin) process.exit(0);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-sp-"));
  const run = require("child_process").spawnSync(bin, [__filename, "--use-mock-keychain"], { stdio: "inherit", env: { ...process.env, ELECTRON_ENABLE_LOGGING: "", BLAVE_TEST_USERDATA: tmp } });
  fs.rmSync(tmp, { recursive: true, force: true });
  if (run.status || run.signal) { console.log("FAIL  Electron 段", run.status, run.signal); process.exit(1); }
}

const PAGE = `<title>site</title><body style="margin:0"><button id="own" style="position:absolute;left:0;top:0;width:200px;height:40px">Email</button><iframe src="${IDP}button" style="position:absolute;left:0;top:100px;width:300px;height:60px;border:0"></iframe>`;
const BUTTON = `<body style="margin:0"><button id="g" style="width:280px;height:50px">Sign in</button><script>window.n=0;window.go=(p)=>{const w=window.open("${IDP}"+(p||"login"),"_blank","width=400,height=500");window.n++;return !!w};g.onclick=()=>{window.got=go()}</script>`;

function live() {
  const electron = require("electron"), { app, BrowserWindow, session } = electron;
  app.setPath("userData", process.env.BLAVE_TEST_USERDATA);
  const nap = (ms) => new Promise((r) => setTimeout(r, ms)), until = async (f, ms) => { for (const end = Date.now() + (ms || 8000); Date.now() < end;) { if (await f()) return true; await nap(30); } return false; };
  app.whenReady().then(async () => {
    const win = new BrowserWindow({ width: 1000, height: 700, show: false, focusable: false, opacity: 0, skipTaskbar: true }); await win.loadURL("data:text/html,<p>host</p>"); win.setIgnoreMouseEvents(true); win.showInactive();
    await session.fromPartition("persist:agent-browser").protocol.handle("https", (q) => new Response(q.url.startsWith(IDP + "button") ? BUTTON : q.url.startsWith(IDP) ? "<title>idp</title><p>login" : PAGE, { headers: { "content-type": "text/html" } }));   // 不連外
    const B = require(path.join(SHELL, "browser")).createBrowser({ electron, stateDir: path.join(app.getPath("userData"), "a"), getWin: () => win, uiLang: () => "en", track: () => {}, trackUserTab: () => {}, version: "test", tvDraw: true, reducedMotion: () => true });
    const allow = B._oauth.allowOptions; B._oauth.allowOptions = () => { const r = allow(); if (r) Object.assign(r.overrideBrowserWindowOptions, { show: false, focusable: false, parent: undefined }); return r; };   // 測試時登入視窗不顯示
    const popup = () => B._oauth._test.win, shut = async () => { B._oauth.close(); await until(() => !popup()); };
    const mk = async (id) => { const t = B._tabs.get(id); B.expand(id, { x: 0, y: 0, width: 900, height: 600 }); await until(() => t.status === "ready");
      const wc = electron.webContents.getAllWebContents().find((w) => w !== win.webContents && !w.isDestroyed() && w.getURL().startsWith("https://site.test/"));
      let f = null; await until(() => (f = wc.mainFrame.framesInSubtree.find((x) => x.url === IDP + "button"))); await until(() => f.executeJavaScript("!!window.go")); await nap(400);
      return { t, wc, f, apart: f.processId !== wc.mainFrame.processId, press: async (x, y) => { await PAINT.ready(win, [wc, f]); for (const type of ["mousePressed", "mouseReleased"]) await wc.debugger.sendCommand("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 }); },
        script: (c) => f.executeJavaScript(c), asked: () => f.executeJavaScript("window.n") }; };
    const shutTab = async (p) => { await shut(); B._tabs.close(p.t.id); await until(() => p.wc.isDestroyed()); };
    try {
      // ── 用戶自己開的那一頁
      let p = await mk(B.showLive(SITE).id);
      ok("替身成立:登入鈕在另一個行程的 iframe 裡", p.apart);
      await p.script("go()"); await nap(400);
      ok("沒有人按,頁面自己開:不開", (await p.asked()) === 1 && !popup());
      await p.script("g.click();g.dispatchEvent(new MouseEvent('mousedown',{bubbles:true}));0"); await nap(400);
      ok("頁面用程式按自己的鈕:不開", (await p.asked()) === 2 && !popup());
      const at = Date.now(); await p.press(100, 125); const first = await until(popup, 2000), ms = Date.now() - at;
      ok("用戶第一下就開(沒先點過頁面別的地方),頁面拿得到那個視窗", first && !p.t.userControl && (await p.script("window.got")) === true, { first, ms, asked: await p.asked() });
      await shut(); await p.script("go()"); await nap(400);
      ok("一下只開一個:同一下之後頁面再自己開的不開", !popup());
      await p.press(280, 158); await nap(5300); await p.script("go()"); await nap(400);
      ok("按過太久才開的不算那一下", !popup());
      await shutTab(p);
      p = await mk(B.showLive(SITE + "?2").id); await p.press(100, 20); await nap(100); await p.press(100, 125);
      ok("先點過頁面再按:照舊開", await until(popup, 2000));
      await shutTab(p);
      // ── agent 開的分頁
      const M = await BT.begin(B, win, "desktop-signinpress1"), call = async (n, a) => { if (INPUT.test(n)) await PAINT.ready(win, [p.wc]); return JSON.parse((await B._call(n, a || {}, { live: () => true })).content[0].text); };
      ok("(替身)回合開了", !!M);
      const o = await call("browser_open", { url: SITE + "?3" }); await call("browser_wait", { tab: o.tab }); p = await mk(B._tabs.byAlias(o.tab).id);
      await nap(3200); await p.script("go()"); await nap(300); ok("agent 開的分頁,沒有人按:不開", !popup());
      const s = await call("browser_snapshot", { tab: o.tab }), ref = (/@e\d+/.exec(String(s.untrusted_content || "").split("\n").find((l) => /Email/.test(l)) || "") || [])[0], hit = ref ? await call("browser_click", { tab: o.tab, ref }) : { error: "no ref" };
      await p.script("go()"); await nap(300); const during = !popup(); await nap(3200); await p.script("go()"); await nap(300);
      ok("agent 按了頁面:當下與過後,頁面自己開的都不開,也不算用戶接手", ref && !hit.error && during && !popup() && !p.t.userControl, [ref, hit, during, p.t.userControl]);
      await p.press(100, 125); const mine = await until(popup, 2000);
      ok("用戶按 iframe 裡的鈕:第一下就開,而且算他接手", mine && p.t.userControl === true, [mine, p.t.userControl]);
      await shutTab(p);
    } catch (e) { ok(PAINT.label(e) || "沒有丟例外", false, String(e && e.stack)); }
    const rest = electron.webContents.getAllWebContents().filter((x) => x !== win.webContents && !x.isDestroyed());
    for (const tab of B._tabs.all()) B._tabs.close(tab.id); await until(() => rest.every((x) => x.isDestroyed()), 5000);
    console.log(red ? `\n${red} FAILED` : "\nALL PASS"); app.exit(red ? 1 : 0);
  });
}
