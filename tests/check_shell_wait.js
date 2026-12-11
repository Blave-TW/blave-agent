// 鈕內等待的 helper(shell/renderer/app.js waitBegin／waitEnd／waitBusy／waitShown／waitDrop;spec loader-2026-12-11 §一.2、§七「新 helper 各留一個最小檢查」)。
//   從原文切出來、用假時鐘跑:0.1 秒回來不出環也不重畫;0.25 秒回來 200ms 出環、留滿 300ms 才清;重入回 false;丟掉之後晚到的計時不再叫重畫。
//   btnBusy 與 delOkBusy:環在字前、字不換、.is-busy＋aria-disabled;delOkBusy 改叫 btnBusy。
// 跑法:node tests/check_shell_wait.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const a = src.indexOf("const RP_WAIT_DELAY_MS"), b = src.indexOf("/* ── 鈕內等待到此 ── */");
if (a < 0 || b < 0) { console.log("FAIL  app.js 找不到鈕內等待那一段"); process.exit(1); }
const fnOf = (name) => { const i = src.indexOf("function " + name + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } return ""; };

// 假時鐘:Date.now 與 setTimeout 都由這裡推
let now = 1000;
const timers = [];
const clock = {
  setTimeout: (fn, ms) => { const t = { at: now + ms, fn, live: true }; timers.push(t); return t; },
  clearTimeout: (t) => { if (t) t.live = false; },
  Date: { now: () => now },
};
async function advance(ms) {
  const end = now + ms;
  for (;;) {
    const due = timers.filter((t) => t.live && t.at <= end).sort((x, y) => x.at - y.at)[0];
    if (!due) break;
    now = due.at; due.live = false; due.fn();
    await new Promise((r) => setImmediate(r));
  }
  now = end;
  await new Promise((r) => setImmediate(r));
}
const ctx = Object.assign({ Map, Promise }, clock); vm.createContext(ctx);
vm.runInContext(src.slice(a, b) + "\nthis.W = { waitBegin, waitEnd, waitBusy, waitShown, waitDrop, RP_WAIT_DELAY_MS, RP_WAIT_MIN_MS };", ctx);
const W = ctx.W;

// 有一支 await 永遠等不到(例如擋重入壞掉、第二次送出卡在假時鐘上)時 node 會直接收工:沒跑到最後一行就算紅
let finished = false;
process.on("exit", (code) => { if (!finished && code === 0) { console.log("FAIL  沒跑完(有一支 await 卡住)"); process.exitCode = 1; } });
(async () => {
  ok("常數照 canon:200ms 才出、出了留 300ms", W.RP_WAIT_DELAY_MS === 200 && W.RP_WAIT_MIN_MS === 300);

  // 0.1 秒回來:不出環、只在 waitEnd 叫一次重畫
  let paints = 0; const paint = () => { paints++; };
  ok("按下:回 true、在途、還沒出環、沒有重畫", W.waitBegin("k", paint) === true && W.waitBusy("k") && !W.waitShown("k") && paints === 0);
  ok("在途時再按:回 false(擋重入)", W.waitBegin("k", paint) === false);
  await advance(100);
  const t0 = now; let doneAt = 0;
  await W.waitEnd("k", paint).then(() => { doneAt = now; });
  ok("0.1 秒回來:沒出過環、不必等、清掉、只重畫一次", paints === 1 && doneAt === t0 && !W.waitBusy("k") && !W.waitShown("k"), { paints, doneAt, t0 });
  await advance(300);
  ok("0.1 秒回來:200ms 的計時被收掉,不再重畫", paints === 1, paints);

  // 0.25 秒回來:200ms 出環、留到 500ms
  paints = 0; const start = now;
  W.waitBegin("k", paint);
  await advance(199);
  ok("199ms 還沒出環", !W.waitShown("k") && paints === 0);
  await advance(1);
  ok("200ms 出環並叫一次重畫", W.waitShown("k") && paints === 1);
  await advance(50);
  let ended = false; const p = W.waitEnd("k", paint).then(() => { ended = true; });
  await advance(1);
  ok("250ms 回來:環還在、還在途(補滿前不能再按)", !ended && W.waitShown("k") && W.waitBusy("k") && W.waitBegin("k", paint) === false);
  await advance(248);
  ok("499ms:還沒清", !ended && W.waitShown("k"));
  await advance(1); await p;
  ok("500ms:清掉、再重畫一次(出環那次＋收環那次)", ended && now - start === 500 && !W.waitBusy("k") && paints === 2, { at: now - start, paints });

  // 3 秒回來:出環後早就超過 300ms,回來不必再等
  W.waitBegin("k", paint);
  await advance(3000);
  const t3 = now; let at3 = 0; await W.waitEnd("k", paint).then(() => { at3 = now; });
  ok("3 秒回來:不再多等", at3 === t3 && !W.waitBusy("k"));

  // 不同 key 互不影響
  W.waitBegin("a"); W.waitBegin("b");
  ok("不同 key 各記各的", W.waitBusy("a") && W.waitBusy("b"));
  await W.waitEnd("a"); ok("收 a 不動 b", !W.waitBusy("a") && W.waitBusy("b"));
  W.waitDrop("b");

  // 丟掉(關框):晚到的 200ms 計時不再叫重畫;之後同 key 可以重新開始,舊的那支 waitEnd 不會把新的清掉
  paints = 0;
  W.waitBegin("k", paint); W.waitDrop("k");
  await advance(300);
  ok("丟掉後:不在途、計時不再重畫", !W.waitBusy("k") && paints === 0);
  ok("丟掉後可以重新開始", W.waitBegin("k", paint) === true);
  W.waitDrop("k");

  // btnBusy／delOkBusy(假 DOM)
  const el = (text) => { const kids = []; const attrs = {}; const cls = new Set(); const n = { kids, attrs,
    get textContent() { return kids.map((k) => (typeof k === "string" ? k : k.textContent || "")).join(""); }, set textContent(v) { kids.length = 0; if (v) kids.push(String(v)); },
    append: (...x) => kids.push(...x), setAttribute: (k, v) => { attrs[k] = String(v); }, removeAttribute: (k) => { delete attrs[k]; }, getAttribute: (k) => (k in attrs ? attrs[k] : null),
    classList: { toggle: (c, on) => { if (on) cls.add(c); else cls.delete(c); }, contains: (c) => cls.has(c) }, className: "" }; n.textContent = text; return n; };
  const btn = el("開啟憑證精靈"), modal = el("");
  const dctx = { document: { createElement: () => { const s = el(""); return s; } }, $: (id) => (id === "del-ok" ? btn : modal) };
  vm.createContext(dctx); vm.runInContext(fnOf("btnBusy") + "\n" + fnOf("delOkBusy") + "\nthis.btnBusy = btnBusy; this.delOkBusy = delOkBusy;", dctx);
  dctx.btnBusy(btn, true);
  ok("btnBusy 開:環在字前、字不換、.is-busy＋aria-disabled", typeof btn.kids[0] === "object" && btn.kids[0].className === "spin16" && btn.kids[0].attrs["aria-hidden"] === "true"
    && btn.textContent.trim() === "開啟憑證精靈" && btn.classList.contains("is-busy") && btn.getAttribute("aria-disabled") === "true", btn.kids);
  dctx.btnBusy(btn, false);
  ok("btnBusy 關:環拿掉、字還在、屬性清掉", btn.kids.length === 1 && btn.textContent === "開啟憑證精靈" && !btn.classList.contains("is-busy") && btn.getAttribute("aria-disabled") === null);
  dctx.delOkBusy(true);
  ok("delOkBusy 改叫 btnBusy,另掛框的 aria-busy", /btnBusy\(\$\("del-ok"\), on\)/.test(fnOf("delOkBusy")) && btn.classList.contains("is-busy") && modal.getAttribute("aria-busy") === "true");
  dctx.delOkBusy(false);
  ok("delOkBusy 關:框的 aria-busy 拿掉", modal.getAttribute("aria-busy") === null && !btn.classList.contains("is-busy"));

  // 樣式:停用色掛在 .is-busy(不掛 [aria-disabled]);三種鈕都有;環色固定 --ink-3
  const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
  ok("trade.css:.btn-fill.is-busy 游標改 not-allowed", /\.btn-fill\.is-busy \{[^}]*cursor: not-allowed/.test(css));
  ok("trade.css:.btn-quiet.is-busy(含 hover)= ink-disabled、不加底線、not-allowed", /\.btn-quiet\.is-busy, \.btn-quiet\.is-busy:hover \{ color: var\(--ink-disabled\); text-decoration: none; cursor: not-allowed; \}/.test(css));
  ok("trade.css:.btn-out.is-busy(含 hover)= ink-disabled、底透明、框 hairline", /\.btn-out\.is-busy, \.btn-out\.is-busy:hover \{ color: var\(--ink-disabled\); background: transparent; border-color: var\(--border-hairline\); cursor: not-allowed; \}/.test(css));
  ok("trade.css:.is-busy > .spin16 環色 --ink-3、vertical-align -3px", /\.is-busy > \.spin16 \{ color: var\(--ink-3\); vertical-align: -3px; \}/.test(css));
  ok("capital.css:清單列首的環 16px", /\.cap-mk \.spin16 \{ width: 16px; height: 16px;/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "capital.css"), "utf8")));

  finished = true;
  console.log(red ? `\n${red} FAIL` : "\nall pass");
  process.exit(red ? 1 : 0);
})();
