// 內建瀏覽器的頁面是原生層,永遠疊在網頁上面:浮層(選單、下拉、tooltip、面板、框)壓到它時要先移開,不然浮層會被切掉。
//   ① 樣式裡每一個浮層(z-index 用 --z-*、或 position: fixed)都在 browser.js 的 BR_FLOATS 名單上——新增浮層漏列就紅
//   ② brSync 真的函式配假 DOM:壓到才移、大小不變、看不到的不算、modal 照舊整個停走、收掉就回來
//   ③ 接線:DOM 變動、指標、焦點、進場動畫都會重算;主行程的 away 只換 x
// 跑法:node tests/check_shell_browser_float.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer"), js = fs.readFileSync(path.join(R, "browser.js"), "utf8"), ix = fs.readFileSync(path.join(R, "..", "browser", "index.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const FLOATS = (/const BR_FLOATS = "([^"]+)";/.exec(js) || ["", ""])[1].split(", ");

// ── ① ──
const missing = [], seen = [];
for (const f of fs.readdirSync(R).filter((x) => x.endsWith(".css"))) {
  const css = fs.readFileSync(path.join(R, f), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (!/position:\s*fixed|z-index:\s*var\(--z-(?!sticky)/.test(m[2])) continue;
    for (const sel of m[1].split(",")) {
      const last = sel.trim().split(/[\s>+~]+/).pop(), cls = last.match(/\.[\w-]+/g) || []; seen.push(last);
      if (!cls.some((c) => FLOATS.includes(c))) missing.push(f + ": " + sel.trim());
    }
  }
}
ok("① 樣式裡的浮層都在名單上", seen.length >= 12 && !missing.length, missing);
ok("① 選單、下拉、tooltip、框、設定都認得", [".side-menu", ".ct-menu", ".mp-panel", ".tip", ".ov-pop", ".scrim"].every((c) => FLOATS.includes(c)), FLOATS);

// ── ② ──
const cut = (n) => { const i = js.indexOf("\nfunction " + n + "("); let d = 0; for (let k = js.indexOf("{", i); k < js.length; k++) { if (js[k] === "{") d++; else if (js[k] === "}" && --d === 0) return js.slice(i, k + 1); } throw new Error(n); };
const rect = (l, t, w, h) => ({ left: l, top: t, width: w, height: h, right: l + w, bottom: t + h });
const w = { floats: [], modal: false, page: rect(128, 60, 700, 530), sent: [], asked: 0 };
const fl = (r, vis) => ({ checkVisibility: () => vis !== false, getBoundingClientRect: () => r });
const api = new Function("document", "$", "brPageEl", "window", 'let brLastBounds = "";\nconst BR_FLOATS = "x";' + cut("brModalOpen") + cut("brCovered") + cut("brSendBounds") + cut("brSync") + "\nreturn brSync;")(
  { querySelector: () => (w.modal ? {} : null), querySelectorAll: () => { w.asked++; return w.floats; } }, () => ({ hidden: false }), () => (w.page ? { getBoundingClientRect: () => w.page } : null), { blave: { browserBounds: (b) => w.sent.push(b) } });
const go = () => { api(); return w.sent[w.sent.length - 1]; };
const base = { x: 128, y: 60, width: 700, height: 530 }, same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
ok("② 沒有浮層:放在頁面框", same(go(), base), w.sent);
w.floats = [fl(rect(8, 144, 240, 390))]; ok("② 左下選單壓到左半邊 → 移開,大小不變", same(go(), Object.assign({}, base, { away: true })), w.sent);
const n = w.sent.length; go(); ok("② 沒變就不再送", w.sent.length === n);
w.floats = [fl(rect(8, 144, 240, 390), false)]; ok("② 收掉(看不到)→ 回原位", same(go(), base), w.sent);
for (const [name, r] of [["在旁邊", rect(8, 144, 100, 390)], ["剛好貼著邊", rect(8, 144, 120, 390)], ["在上面", rect(200, 10, 200, 50)]]) { w.floats = [fl(r)]; go(); ok("② " + name + "的不算", same(w.sent[w.sent.length - 1], base)); }
w.floats = [fl(rect(300, 300, 40, 20))]; ok("② 整個落在頁面裡的小提示也算", go().away === true);
w.modal = true; ok("② 框開著:照舊整個停走", go() === null); w.modal = false; w.floats = []; ok("② …關掉就回來", same(go(), base));
w.page = null; w.asked = 0; ok("② 中欄沒有開著網頁:不找浮層", go() === null && w.asked === 0);

// ── ③ ──
ok("③ 選單開合、樣式切換、面板掛上拿掉都會重算", /new MutationObserver\(soon\)\.observe\(document\.body, \{ attributes: true, attributeFilter: \["hidden", "class", "style", "data-tip-off"\], childList: true, subtree: true \}\);/.test(js));
ok("③ 純 CSS 的 tooltip:指標、焦點、進場動畫", ["pointerover", "pointerout", "focusin", "focusout", "animationstart", "animationend", "transitionstart", "transitionend"].every((e) => js.includes('"' + e + '"')) && /\]\.forEach\(\(ev\) => document\.addEventListener\(ev, soon, true\)\);/.test(js));
ok("③ 主行程:away 只把 x 換到視窗外", /const nb = \{ x: b\.away === true \? PARK_X : Math\.round\(b\.x \* z\), y: Math\.round\(b\.y \* z\), width: Math\.round\(b\.width \* z\), height: Math\.round\(b\.height \* z\) \};/.test(ix));
console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
