// 用戶開著的圖,交給 agent 的那張截圖對不對:深淺色、右側清單蓋住、線跨出畫面、換商品、回答問題之後(shell/browser/index.js tvPicture)。
// 離屏 Electron(BLAVE_TEST_WINDOW=1,全透明、不連外):頁面是本機畫的替身,線的兩端各塗一種顏色,從截圖的像素找回來跟頁面上的位置對。
// agent 認不認得那條線要真的模型,不在這裡。
// 跑法:BLAVE_TEST_WINDOW=1 node tests/check_shell_browser_chart_look.js
const GATE = require("./_electron_gate");
const path = require("path"), fs = require("fs"), os = require("os");
const BT = require("./_browser_turn");
const PAINT = require("./_painting");
const SHELL = path.join(__dirname, "..", "shell");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const CHART = "https://www.tradingview.com/chart/";

if (process.versions.electron) live(); else main();

function main() {
  const bin = GATE.bin(SHELL, "全部"); if (!bin) process.exit(0);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-cl-"));
  const run = require("child_process").spawnSync(bin, [__filename, "--use-mock-keychain"], { stdio: "inherit", env: { ...process.env, ELECTRON_ENABLE_LOGGING: "", BLAVE_TEST_USERDATA: tmp } });
  fs.rmSync(tmp, { recursive: true, force: true });
  if (run.status || run.signal) { console.log("FAIL  Electron 段", run.status, run.signal); process.exit(1); }
}

// 畫面 = S.bars 根、最右邊是第 S.last 根;線從第 a 根到第 b 根。左端綠、右端藍
const chartHtml = `<meta charset="utf-8"><title>chart</title><style>body{margin:0;overflow:hidden}#c{position:absolute;left:0;top:40px}#list{position:absolute;right:0;top:0;bottom:0;width:320px;background:#777}</style><body>
<div data-qa-id="legend-series-item"><div data-qa-id="title-wrapper legend-source-title"><button id="sym" aria-label="Change symbol" style="width:120px;height:24px">AAA</button></div></div>
<input data-qa-id="symbol-search-input" aria-label="Search" style="position:absolute;left:200px;top:0;width:120px"><button data-name="control-bar__zoom-out" aria-label="Zoom out" style="position:absolute;left:340px;top:0;width:60px;height:24px">-</button>
<canvas id="c" width="900" height="600"></canvas><div id="list" hidden><button data-name="right-toolbar-list" aria-label="Watchlist" style="width:90px;height:24px">x</button></div>
<script>window.TradingViewApi={trading:()=>({activeBroker:()=>null,connectStatus:()=>3,initialBrokerPicked:async()=>true})};
const LINES={AAA:[[40,140],[190,420]],BBB:[[60,480],[170,200]]};window.S={dark:false,sym:"AAA",bars:200,last:210};
window.ends=()=>LINES[S.sym].map(([bar,y])=>[(bar-(S.last-S.bars))*900/S.bars,y+40]);
window.draw=()=>{const g=c.getContext("2d");document.body.style.background=g.fillStyle=S.dark?"#131722":"#ffffff";g.fillRect(0,0,900,600);g.strokeStyle=S.dark?"#e0e3eb":"#131722";g.lineWidth=2;const [a,b]=ends();g.beginPath();g.moveTo(a[0],a[1]-40);g.lineTo(b[0],b[1]-40);g.stroke();
[[a,"#00ff00"],[b,"#0000ff"]].forEach(([p,k])=>{g.fillStyle=k;g.fillRect(p[0]-4,p[1]-44,8,8)});sym.textContent=S.sym;document.title=S.sym+" 1.25 ▲ +0.10%"};draw();
document.querySelector("[data-name^=control-bar]").onclick=()=>{S.bars=300;S.last=250;draw()};
document.querySelector("[data-qa-id=symbol-search-input]").onkeydown=(e)=>{if(e.key==="Enter"){S.sym=e.target.value;draw()}};</script></body>`;

function live() {
  const electron = require("electron"), { app, BrowserWindow, session } = electron;
  app.setPath("userData", process.env.BLAVE_TEST_USERDATA);
  const nap = (ms) => new Promise((r) => setTimeout(r, ms)), until = async (f, ms) => { for (const end = Date.now() + (ms || 8000); Date.now() < end;) { if (await f()) return true; await nap(50); } return false; };
  app.whenReady().then(async () => {
    const win = new BrowserWindow({ width: 1200, height: 800, show: false, focusable: false, opacity: 0, skipTaskbar: true }); await win.loadURL("data:text/html,<p>host</p>"); win.setIgnoreMouseEvents(true); win.showInactive();
    await session.fromPartition("persist:agent-browser").protocol.handle("https", () => new Response(chartHtml, { headers: { "content-type": "text/html" } }));   // 不連外
    const B = require(path.join(SHELL, "browser")).createBrowser({ electron, stateDir: path.join(app.getPath("userData"), "a"), getWin: () => win, uiLang: () => "zh", track: () => {}, trackUserTab: () => {}, version: "test", tvDraw: true, reducedMotion: () => true });
    const INPUT = /^browser_(click|fill|type|press)$/;   // agent 會送真滑鼠、真按鍵的工具
    const raw = async (n, a) => { if (INPUT.test(n)) await PAINT.ready(win, [electron.webContents.getAllWebContents().find((w) => w.getURL() === CHART)]); return B._call(n, a || {}, { live: () => true }); }, call = async (n, a) => JSON.parse((await raw(n, a)).content[0].text);
    const turn = async () => { BT.end(B); const M = await BT.begin(B, win, "desktop-chartlook1", { userSent: true }); return M.page && M.page.tab; };
    try {
      const made = B.showLive(CHART), t = B._tabs.get(made.id); B.expand(made.id, { x: 0, y: 0, width: 900, height: 700 }); await until(() => t.status === "ready");
      const wc = electron.webContents.getAllWebContents().find((w) => w.getURL() === CHART), js = (c) => wc.executeJavaScript(c);
      const set = async (o) => { await js(`Object.assign(S,${JSON.stringify(o)});draw();0`); await PAINT.ready(win, [wc]); };   // 畫完等它真的出了兩格;等不到就紅,不會一直等
      let T = await turn(), off = 0;
      /* 截圖 → { 左端, 右端 }(換回頁面的座標,找不到是 null)、左下角的亮度 */
      const look = async () => {
        const r = await raw("browser_screenshot", { tab: T }); if (r.content.length < 2) return { error: r.content[0].text };
        const img = electron.nativeImage.createFromBuffer(Buffer.from(r.content[1].data, "base64")), { width: w, height: h } = img.getSize(), px = img.toBitmap(), k = 900 / w, sum = { g: [0, 0, 0], b: [0, 0, 0] };
        for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const i = (y * w + x) * 4, bl = px[i], gr = px[i + 1], rd = px[i + 2]; const q = gr > 200 && bl < 90 && rd < 140 ? sum.g : bl > 200 && gr < 90 && rd < 90 ? sum.b : null; if (q) { q[0]++; q[1] += x + 0.5; q[2] += y + 0.5; } }
        const mid = (q) => (q[0] < 20 ? null : [q[1] / q[0] * k, q[2] / q[0] * k]), i = ((h - 3) * w + 3) * 4; return { title: JSON.parse(r.content[0].text).title, a: mid(sum.g), b: mid(sum.b), lum: (px[i] + px[i + 1] + px[i + 2]) / 3, w, h };
      };
      const fits = async (p) => { const e = await js("ends()"); return [p.a, p.b].every((q, n) => { if (!q) return false; const d = Math.hypot(q[0] - e[n][0], q[1] - e[n][1]); off = Math.max(off, d); return d < 1.5; }); };
      const press = async (re) => { const s = await call("browser_snapshot", { tab: T }), l = String(s.untrusted_content || "").split("\n").find((x) => re.test(x)), ref = l && (/@e\d+/.exec(l) || [])[0]; return ref ? call("browser_click", { tab: T, ref }) : { error: "no_ref" }; };

      let p = await look(); ok("淺色:兩端都在截圖上,位置對得回頁面", p.lum > 240 && (await fits(p)), p);
      ok("截圖長邊不超過 1568", Math.max(p.w, p.h) <= 1568, p);
      await set({ dark: true }); p = await look(); ok("深色:同一條線、同樣的位置,底是深的", p.lum < 40 && (await fits(p)), p);

      await js("list.hidden=false"); p = await look(); ok("右側清單蓋住右端:截圖照他看到的,左端在、右端不在", !!p.a && p.b === null, p);
      ok("…agent 不替他收清單", (await press(/Watchlist/)).error === "not_allowed" && (await js("list.hidden")) === false);
      await js("list.hidden=true"); T = await turn(); p = await look(); ok("…他收起來再說一次:兩端都看得到", await fits(p), p);

      await set({ dark: false, last: 260 }); p = await look(); ok("線跨出畫面左邊:截圖上只有右端", p.a === null && !!p.b, p);
      const z = await press(/Zoom out/); p = await look(); ok("…agent 縮小之後:兩端都在,位置對", z.ok === true && (await fits(p)), [z.error, p]);

      await set({ bars: 200, last: 210 }); await press(/Change symbol/); const s = await call("browser_snapshot", { tab: T }), ref = (/@e\d+/.exec(String(s.untrusted_content).split("\n").find((x) => /Search/.test(x)) || "") || [])[0];
      await call("browser_fill", { tab: T, ref, text: "BBB" }); const e = await call("browser_press", { tab: T, key: "Enter" }); p = await look(); ok("agent 換商品:下一張截圖是新的那張圖,標題也是", e.ok === true && /^BBB /.test(p.title) && (await fits(p)), [e.error, p]);
      await set({ sym: "AAA" }); const was = T; T = await turn(); p = await look(); ok("他自己換回原來的商品、回答問題送出:同一個代號,截圖與標題都是現在這張", T === was && /^AAA /.test(p.title) && (await fits(p)), [was, T, p]);
      console.log("      截圖上的端點離頁面上的位置最多 " + off.toFixed(2) + " px(頁面座標)");
    } catch (e) { ok(PAINT.label(e) || "沒有例外", false, String((e && e.stack) || e)); }
    BT.end(B); for (const t of B._tabs.all()) B._tabs.close(t.id);
    await until(() => !electron.webContents.getAllWebContents().some((w) => w.id !== win.webContents.id && !w.isDestroyed()), 5000);
    console.log(red ? `\n${red} FAILED` : "\nALL PASS"); app.exit(red ? 1 : 0);
  });
}
