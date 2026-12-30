// tests/_painting.js:開窗測試按下去之前的那一關。純 node,頁面與視窗都是假的。
//   在畫就放行;沒在畫先把視窗帶回最上層一次再等;等不到要紅,不能放行。真的送滑鼠、按鍵的測試要有接。
// 跑法:node tests/check_shell_browser_painting.js
const fs = require("fs"), path = require("path"), P = require("./_painting");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const T = { before: 150, after: 300 };
const win = (on, host) => { const w = { did: [], webContents: page(() => host === true), setAlwaysOnTop: (v) => w.did.push("top:" + v), showInactive: () => { w.did.push("show"); if (on) on(); } }; return w; };
const page = (f) => ({ asked: 0, executeJavaScript(c) { this.asked++; this.code = c; return f(); } });
const run = async (w, frames) => { try { await P.ready(w, frames, T); return null; } catch (e) { return e; } };
const brought = '["top:true","show"]';

(async () => {
  { const w = win(), a = page(() => true), b = page(async () => true); const e = await run(w, [a, b]);
    ok("都在畫:放行,不動視窗", e === null && !w.did.length && a.asked === 1 && b.asked === 1, [String(e), w.did]); }
  { let on = false; const w = win(() => { on = true; }), e = await run(w, [page(() => on)]);
    ok("沒在畫:帶回最上層一次,有在畫了才放行", e === null && JSON.stringify(w.did) === brought, [String(e), w.did]); }
  { const w = win(), e = await run(w, [page(() => false)]);
    ok("帶回來也沒有:紅,講得出原因", !!e && P.label(e) === "測試視窗沒在畫" && JSON.stringify(w.did) === brought, [String(e), w.did]); }
  { const e = await run(win(null, true), [page(() => false)]), x = win(); delete x.webContents; const e2 = await run(x, [page(() => false)]);
    ok("外層視窗在畫、分頁沒有:一樣紅,說的是分頁、叫人先查產品;外層問不出來就照沒在畫說", /分頁沒畫.*先查產品/.test(P.label(e)) && P.label(e2) === "測試視窗沒在畫", [String(e), String(e2)]); }
  { const log = console.log, said = async (f) => { const out = []; console.log = (...a) => out.push(a.join(" ")); let e; try { e = await run(win(), [page(f)]); } finally { console.log = log; } return [e, out.join("|")]; };
    const slow = await said(() => new Promise((r) => setTimeout(() => r(true), 1100))), fast = await said(() => true);
    ok("等超過 1 秒才在畫:放行,印出等了多久;馬上就在畫的不印", slow[0] === null && /等了 1\.\d 秒才在畫/.test(slow[1]) && fast[0] === null && fast[1] === "", [slow, fast].map(String)); }
  { const e = await run(win(), [page(() => true), page(() => false)]); ok("頁面在畫、iframe 沒有:一樣紅", !!P.label(e), String(e)); }
  { const bad = [page(() => { throw new Error("gone"); }), page(() => Promise.reject(new Error("gone"))), page(() => "visible"), page(() => undefined)], es = []; for (const f of bad) es.push(P.label(await run(win(), [f])));
    ok("問不出來、答的不是 true:都不算在畫", es.every(Boolean), es); }
  { const es = [await run(win(), []), await run(win(), [undefined])]; ok("沒給頁面:不放行(也不說成沒在畫)", es.every((e) => e && !P.label(e)), es.map(String)); }
  ok("別的錯不會被說成沒在畫", P.label(new Error("x")) === null && P.label(null) === null);

  // 在頁面裡跑的那一段:要 visible,而且連著兩格
  { const p = page(() => true); await run(win(), [p]);
    const ask = (state, n) => new Function("document", "requestAnimationFrame", "setTimeout", "return " + p.code)({ visibilityState: state }, (f) => { if (n-- > 0) f(); }, (f) => setTimeout(f, 5));
    ok("看不到 / 一格都沒有 / 只有一格 → 不算;兩格 → 算", (await ask("hidden", 9)) === false && (await ask("visible", 0)) === false && (await ask("visible", 1)) === false && (await ask("visible", 2)) === true); }

  // 接線:送真滑鼠的地方前面要有這一關
  for (const f of ["check_shell_browser_signin_press.js", "check_shell_browser_user_page.js"]) {
    const s = fs.readFileSync(path.join(__dirname, f), "utf8"), sends = s.split("\n").filter((l) => /dispatchMouseEvent", \{|sendInputEvent\(/.test(l));
    ok(f + ":每一處真滑鼠前面都先確認,agent 的動作也是,紅了講得出原因", sends.length > 0 && sends.every((l) => /await PAINT\.ready\(win, .*(dispatchMouseEvent|sendInputEvent)/.test(l)) && /INPUT\.test\(n\)[^\n]*await PAINT\.ready\(win, /.test(s) && /catch \(e\) \{ ok\(PAINT\.label\(e\) \|\| /.test(s), sends.map((l) => l.trim().slice(0, 120)));
  }
  { const s = fs.readFileSync(path.join(__dirname, "check_shell_browser_chart_look.js"), "utf8");
    ok("check_shell_browser_chart_look.js:agent 的動作、換圖之後都先確認;沒有自己等畫面(沒設上限會一直等)", /INPUT\.test\(n\)[^\n]*await PAINT\.ready\(win, /.test(s) && /draw\(\);0`\); await PAINT\.ready\(win, \[wc\]\)/.test(s) && !/requestAnimationFrame/.test(s) && /catch \(e\) \{ ok\(PAINT\.label\(e\) \|\| /.test(s)); }
  { const s = fs.readFileSync(path.join(__dirname, "check_shell_browser_e2e.js"), "utf8"), body = s.slice(s.indexOf("app.whenReady()")), on = body.split("win.setAlwaysOnTop(true)").slice(1).map((x) => x.split("win.hide()")[0]);
    const clicks = on.flatMap((x) => { const l = x.split("\n"); return l.map((y, i) => /call\("browser_click"/.test(y) && l.slice(Math.max(0, i - 2), i).some((z) => /await painted\(win, /.test(z))).filter((_, i) => /call\("browser_click"/.test(l[i])); });
    ok("check_shell_browser_e2e.js:畫面上的四下都先確認;等不到不略過", clicks.length === 4 && clicks.every(Boolean) && !/SKIP/.test(body) && /PAINT\.label\(e\)/.test(body), [clicks, /SKIP/.test(body)]); }
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
