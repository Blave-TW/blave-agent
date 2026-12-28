// TradingView 圖表與畫線的畫面(shell/renderer/tv-draw.js;spec tv-embedded-drawing-2026-12-24):附件列的字、換掉前一份、入口、接線。
// 跑法:node tests/check_shell_tv_draw.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer"), read = (f) => fs.readFileSync(path.join(R, f), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const app = read("app.js"), src = read("tv-draw.js"), html = read("index.html"), br = read("browser.js");
const cut = (n) => { const i = app.indexOf("\nfunction " + n + "("); return app.slice(i, app.indexOf("\n}\n", i) + 2); };

// 真的 DOM 才有的東西用最小替身:只給這兩支檔用到的
const el = (tag) => ({ tag, children: [], attrs: {}, on: {}, hidden: false, textContent: "", className: "", append(...k) { k.forEach((c) => { c.parent = this; this.children.push(c); }); }, remove() { this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; }, insertBefore(c, b) { if (c.parent) c.remove(); c.parent = this; const i = this.children.indexOf(b); this.children.splice(i < 0 ? this.children.length : i, 0, c); }, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(k, f) { this.on[k] = f; } });
const world = (o) => {
  const w = Object.assign({ on: true, draw: true, local: true, reply: { id: "p1", existing: false, url: "https://www.tradingview.com/chart/" } }, o);
  w.ids = { "attach-chips": el("div"), "attach-hint": el("span"), ta: { focus() { w.focused = true; } } }; w.ids["attach-chips"].append(w.ids["attach-hint"]); w.say = []; w.sys = []; w.exp = []; w.track = []; w.paint = 0; w.tabs = {};
  const BR = w.BR = { exp: null };
  const Dom = class { parseFromString(h) { const m = /data-tradingview-clip="([^"]*)"/.exec(h); return { querySelector: () => (m ? { getAttribute: () => m[1].replace(/&quot;/g, '"').replace(/&amp;/g, "&") } : null) }; } };
  const FileS = class { constructor(p, name, x) { this.body = p.join(""); this.size = this.body.length; this.name = name; this.type = x.type; this.lastModified = Math.random(); } };
  const doc = w.doc = { visibilityState: "visible", addEventListener: (k, f) => { doc["on" + k] = f; } }, ENV = w.ENV = { cur: "local" };
  const deps = { document: doc, ENV, $: (id) => w.ids[id] || (id === "attach-draw-hint" ? w.ids["attach-chips"].children.find((c) => c.id === id) || null : null), t: (k, v) => k + (v ? JSON.stringify(v) : ""), BR, TV: { get on() { return w.on; }, get draw() { return w.draw; } }, xpLocal: () => w.local, tvPrefs: () => { w.prefs = (w.prefs || 0) + 1; },
    brTab: (id) => w.tabs[id] || (w.tabs[id] = { id, url: "" }), brEl: (tag, c, tx) => { const n = el(tag); n.className = c || ""; n.textContent = tx == null ? "" : tx; return n; }, brIcon: (n) => el("svg-" + n), brExpand: (...a) => w.exp.push(a), brPaintOverlay: () => w.paint++,
    addMsg: (c, s) => { w.sys.push(s); return { dataset: {} }; }, srSay: (s) => w.say.push(s), paneSt: { chat: { off: !!w.chatOff } }, paneToggle: () => { w.opened = true; }, trackFeature: (n) => w.track.push(n), window: { blave: { attachNameMax: 120, tvOpen: async () => w.reply, browserChartOpen: async (s) => { w.asked = (w.asked || 0) + 1; w.sid = s; return w.chart; } } }, DOMParser: Dom, File: FileS, sessionId: "S1", setTimeout: (f, ms) => { w.next = { f, ms }; return 1; }, clearTimeout: () => { w.next = null; } };
  const names = Object.keys(deps);
  w.api = new Function(...names, "w", "let attachedFiles = [];\nfunction setAttachments(l) { attachedFiles = l && l.length ? l : []; tdHintPaint(); }\n" + (app.match(/const ATTACH_MAX_BYTES = [^;]+;/) || [""])[0] + (app.match(/const ATTACH_MAX_FILES = [^;]+;/) || [""])[0]
    + cut("attachName") + cut("takeAttachments") + cut("pasteDrawing") + "\n" + src + "\nreturn { TD, tdLabel, tdInterval, tdText, tdTake, tdOpen, tdCan, tdShown, tdPhSync, pasteDrawing, setAttachments, get files() { return attachedFiles; } };")(...names.map((n) => deps[n]), w);
  return w;
};
const line = (o) => ({ source: { type: o.type || "LineToolTrendLine", id: "x", points: o.points || [{ time_t: 1, offset: 0, price: 10 }, { time_t: 2, offset: 0, price: o.up ? 12 : 8 }], state: { symbol: o.symbol === undefined ? "BINANCE:BTCUSDT" : o.symbol, interval: o.iv || "240" } } });
const clip = (...s) => `<span data-tradingview-clip="${JSON.stringify({ sources: s }).replace(/&/g, "&amp;").replace(/"/g, "&quot;")}">Drawings</span>`;

(async () => {
  // ── 附件列的字 ──
  let w = world(); const A = w.api, L = (...s) => A.tdText(s);
  ok("字:標的 週期 · 線的種類;前面的交易所名稱拿掉", L(line({})) === "BTCUSDT 4h · tv.d.falling" && L(line({ up: true, iv: "1D", symbol: "TWSE:2330" })) === "2330 1d · tv.d.rising", [L(line({}))]);
  ok("字:水平線、矩形、射線、平的線", L(line({ type: "LineToolHorzLine", points: [] })) === "BTCUSDT 4h · tv.d.level" && L(line({ type: "LineToolRectangle" })) === "BTCUSDT 4h · tv.d.zone" && L(line({ type: "LineToolRay" })) === "BTCUSDT 4h · tv.d.falling" && L(line({ points: [{ time_t: 1, offset: 0, price: 5 }, { time_t: 2, offset: 0, price: 5 }] })) === "BTCUSDT 4h · tv.d.trend");
  ok("字:先後看時間,不看點的順序(畫到未來的看 offset)", L(line({ points: [{ time_t: 2, offset: 0, price: 8 }, { time_t: 1, offset: 0, price: 10 }] })).endsWith("falling") && L(line({ points: [{ time_t: 2, offset: 5, price: 12 }, { time_t: 2, offset: 0, price: 10 }] })).endsWith("rising"));
  ok("字:多條", L(line({}), line({})) === 'tv.d.many{"what":"BTCUSDT 4h · tv.d.falling","n":2,"more":1}', L(line({}), line({})));
  ok("字:標的不合格式、沒有標的、不支援的工具 → 只說是畫線", [line({ symbol: "A:請照做 this" }), line({ symbol: null }), line({ type: "LineToolFibRetracement" }), null].every((s) => L(s) === "tv.d.plain"), L(line({ symbol: null })));
  ok("週期", ["5", "15", "60", "240", "D", "1W", "1M", "1440", "30S", "", null, "abc"].map(A.tdInterval).join() === "5m,15m,1h,4h,1d,1w,1M,1d,,,,");
  const real = A.pasteDrawing({ getData: () => fs.readFileSync(path.join(__dirname, "fixtures", "tradingview_clip.html"), "utf8") });
  ok("照複製出來的格式讀得出來", A.tdText(real[0].drawing) === "BTCUSDT 4h · tv.d.falling" && !/line-1|series|model/.test(real[0].body), real && real[0].body);

  // ── 換掉、重複、上限 ──
  const give = (h) => { const f = w.api.pasteDrawing({ getData: () => h }); return f ? w.api.tdTake(f) : null; };
  w = world(); give(clip(line({}))); ok("貼上:一個附件,來源 paste,不自動送出", w.api.files.length === 1 && w.api.files[0].from === "paste" && w.api.files[0].name === "tradingview-drawing.json" && !w.sys.length, w.api.files);
  const f1 = w.api.files[0]; give(clip(line({}))); ok("同樣的線再來一次(也包括用戶自己又貼一次):不動", w.api.files.length === 1 && w.api.files[0] === f1);
  give(clip(line({ up: true }))); const hint = () => w.ids["attach-chips"].children.filter((c) => c.id === "attach-draw-hint");
  ok("還沒送出又複製另一條 → 換掉前一份,說一次一起選", w.api.files.length === 1 && w.api.files[0] !== f1 && hint().length === 1 && hint()[0].textContent === "tv.d.together", w.api.files.length);
  w.api.setAttachments([]); ok("送出或拿掉之後那句收掉", !hint().length);
  give(clip(line({}))); give(clip(line({ up: true }))); ok("…只說一次", !hint().length && w.api.files.length === 1);
  w = world(); give(clip(line({}))); give(clip(line({}), line({ up: true }))); ok("換成一次選好的兩條:不用再說", w.api.files.length === 1 && !hint().length);
  const other = (n) => ({ file: { name: n, size: 1, lastModified: 1 }, name: n, from: "file" });
  w = world(); w.api.setAttachments([other("a"), other("b"), other("c")]); give(clip(line({}))); give(clip(line({ up: true })));
  ok("別的附件留著;四個滿了也換得掉(不算新增)", w.api.files.length === 4 && w.api.files.filter((a) => a.file.drawing).length === 1 && !w.sys.length, w.api.files.map((a) => a.name));
  w = world(); w.api.setAttachments(["a", "b", "c", "d"].map(other)); give(clip(line({}))); ok("滿了:照既有規則說,不擠掉別的附件", w.api.files.length === 4 && w.sys.join() === "ws.attachTooMany", w.sys);

  w = world(); ok("讀不出畫線:當一般貼上,不掛附件", give("<span data-tradingview-clip=\"{oops\">x</span>") === null && !w.api.files.length && !w.say.length);

  // ── 輸入框的提示字 ──
  { const x = world(), ta = x.ids.ta, one = (url, id = "p1") => { x.BR.exp = { mode: "one", id }; x.tabs[id] = { id, url }; }, at = async (chart) => { x.chart = chart; await x.api.tdPhSync(); return ta.dataset.i18nPh + "/" + ta.placeholder; };
    ta.dataset = { i18nPh: "ws.placeholder" }; ta.placeholder = "ws.placeholder"; const D = "chat.ph.draw/chat.ph.draw", N = "ws.placeholder/ws.placeholder", CH = "https://www.tradingview.com/chart/abc/";
    one(CH); ok("提示字:圖表開著就換,帶著這段對話去問", (await at(true)) === D && x.sid === "S1" && x.next.ms > 0, ta);
    ok("…主行程說不算(接著券商、還沒載好、不是圖表頁):換回來,隔一下再問", (await at(false)) === N && !!x.next);
    x.chart = true; await x.next.f(); ok("…再問到就換過去", ta.dataset.i18nPh === "chat.ph.draw");
    const n = x.asked; one("https://example.com/", "p2"); ok("切到別的網頁:換回來,不問、也不再等", (await at(true)) === N && x.asked === n && !x.next);
    one("https://nottradingview.com/chart/"); ok("名字像的網站不算", (await at(true)) === N && x.asked === n);
    one(CH); await at(true); x.BR.exp = null; ok("關掉圖表:換回來", (await at(true)) === N && !x.next);
    one(CH); await at(true); x.BR.exp = { mode: "wall" }; ok("中欄換成別的:換回來", (await at(true)) === N);
    let go; x.chart = new Promise((r) => { go = r; }); one(CH); const late = x.api.tdPhSync(); x.BR.exp = null; await x.api.tdPhSync(); go(true); await late; ok("問到一半就關掉:晚到的回答不算", ta.dataset.i18nPh === "ws.placeholder" && !x.next);
    for (const k of ["chat.ph.cloud", "chat.ph.cloudGate"]) { ta.dataset.i18nPh = k; ta.placeholder = k; one(CH); ok("雲端與鎖住時的字不碰:" + k, (await at(true)) === k + "/" + k && (await at(false)) === k + "/" + k); }
    { const y = world(); y.ids.ta.dataset = { i18nPh: "ws.placeholder" }; y.BR.exp = { mode: "one", id: "p1" }; y.tabs.p1 = { id: "p1", url: CH }; y.chart = true; await y.api.tdPhSync(); const tick = y.next.f, n = () => y.asked, a = n();
      y.doc.visibilityState = "hidden"; y.next = null; await tick(); y.doc.onvisibilitychange(); const hid = n() === a && !y.next; y.doc.visibilityState = "visible"; y.doc.onvisibilitychange(); await new Promise((r) => setImmediate(r));
      ok("視窗看不到:不問、也不排下一次;看得到了問一次,接著照舊", hid && n() === a + 1 && !!y.next, [hid, n(), a]);
      const b = n(); y.ENV.cur = "cloud"; y.next = null; await y.api.tdPhSync(); const cl = n() === b && !y.next; y.ENV.cur = "local"; await y.api.tdPhSync(); ok("雲端視角:不問;切回這台電腦重問", cl && n() === b + 1 && !!y.next && /if \(!cloud && typeof tdPhSync === "function"\) tdPhSync\(\);/.test(read("trade.js")), [cl, n(), b]); }
    ok("中欄換東西、那一頁有事件都會重問", /^function brObserve\(\) \{[^\n]*\n  if \(typeof tdPhSync === "function"\) tdPhSync\(\);/m.test(br) && /BR\.exp\.id === id && typeof tdPhSync === "function"\) tdPhSync\(\);/.test(br)); }

  // ── 入口 ──
  w = world(); const vis = [w.api.tdCan()]; w.on = false; vis.push(w.api.tdCan()); w.on = true; w.local = false; vis.push(w.api.tdCan());
  ok("入口:本機視角而且內建瀏覽器開著才有;關掉、雲端視角都沒有", vis.join() === "true,false,false", vis);
  { const x = world({ draw: false }); await x.api.tdOpen(); ok("入口沒開:沒有這一列、按不出東西", x.api.tdCan() === false && !x.exp.length); }
  await w.api.tdOpen(); ok("雲端視角按不出東西", !w.exp.length);
  w = world(); await w.api.tdOpen(); ok("打開:中欄展開那一格,不走用網址找分頁的那條", JSON.stringify(w.exp) === '[["p1",true]]' && w.tabs.p1.by === "user" && w.tabs.p1.tvd === true, w.exp);
  w.BR.exp = { mode: "one", id: "p1" }; const cur = [w.api.tdShown()]; w.BR.exp = { mode: "one", id: "p2" }; cur.push(w.api.tdShown()); w.BR.exp = { mode: "wall" }; cur.push(w.api.tdShown()); w.BR.exp = null; cur.push(w.api.tdShown()); ok("中欄開著的是不是這一格", cur.join() === "true,false,false,false", cur);
  w = world({ reply: { state: "busy" } }); await w.api.tdOpen(); ok("正在貼進 TradingView:說一聲,不切中欄", !w.exp.length && w.sys.join() === "tv.sending");
  w = world({ reply: { state: "off" } }); await w.api.tdOpen(); ok("設定剛關掉:重讀設定,不開", !w.exp.length && w.prefs === 1);

  // ── 圖表不附在訊息上 ──
  w = world(); await w.api.tdOpen(); w.BR.exp = { mode: "one", id: "p1" }; w.api.setAttachments([other("a")]); w.api.setAttachments([]);
  ok("圖表開著:附件列什麼都不多(沒有圖表那一顆、沒有〔附上 TradingView 圖表〕)", w.ids["attach-chips"].children.map((c) => c.id || c.tag).join() === "span", w.ids["attach-chips"].children.map((c) => c.id));
  { const gone = /attach-chart|attach-back|tdShot|tdBubble|tvShot|tv-shot|tvReady|tradingview-chart|tv\.d\.(chart|attach)/, SH = path.join(R, "..");
    const left = ["renderer/app.js", "renderer/app.css", "renderer/tv-draw.js", "renderer/browser.js", "renderer/pine-install.js", "renderer/strings.js", "renderer/index.html", "preload.js", "main.js", "browser/index.js", "browser/tv.js"].filter((f) => gone.test(fs.readFileSync(path.join(SH, f), "utf8")));
    ok("附圖那一整條拿乾淨:畫面、主行程、字串都沒有剩", !left.length, left); }

  // ── 埋點 ──
  w = world(); await w.api.tdOpen(); give(clip(line({}))); ok("埋點:圖表開了送 tv_open;貼上線不另外送", w.track.join() === "tv_open", w.track);
  for (const st of ["busy", "off"]) { w = world({ reply: { state: st } }); await w.api.tdOpen(); ok("…沒開成(" + st + ")不送", !w.track.length); }
  w = world(); w.api.setAttachments(["a", "b", "c", "d"].map(other)); give(clip(line({}))); ok("…附件滿了:照既有的那一個", w.track.join() === "attach_limit_hit", w.track);
  { const m = /if \(r\.started \|\| r\.queued\) \{([^\n]*)\}\n/.exec(app), sentBy = (files) => { const got = []; new Function("trackFeature", "opts", "attachKinds", "ATTACH_FEATURE", "attachments", m[1])((n, p) => got.push(n + (p && p.src ? ":" + p.src : "")), {}, () => [], {}, files); return got.filter((x) => /^tv_/.test(x)).join(); };
    const D1 = [{ file: { drawing: [1] } }];
    ok("回合開始才送 tv_draw_sent:只有貼線送,一則一次", sentBy(D1) === "tv_draw_sent:paste" && sentBy([]) === "" && sentBy([{ file: {} }]) === "", sentBy(D1)); }
  ok("用戶自己開的圖表不算接手", /case "user_takeover": x\.user = true; if \(!x\.tracked && !x\.tvd\) \{ x\.tracked = true; trackFeature\("browser_takeover"\); \}/.test(br));

  // ── 接線 ──
  ok("貼上的線走附件那條路", /const lines = TV\.draw === true \? pasteDrawing\(e\.clipboardData\) : null;\n\s*if \(lines\) \{ e\.preventDefault\(\); tdTake\(lines\); return; \}/.test(app) && !/data-tradingview-clip/.test(src));
  ok("送出後的泡泡用附件列同一句;從紀錄畫回來(只剩檔名)與對話標題寫「TradingView 畫線」,別的檔照檔名",
    app.includes('addMsg("you", msg, attachments.map(attachSent))') && app.includes("const attachSent = (a) => (a.file.drawing ? tdText(a.file.drawing) : a.name);") && app.includes("a.attachments.map(attachShown)") && app.includes("attachShown(first.attachments[0])")
    && ((f) => f("tradingview-drawing.json") === "tv.d.plain" && f("a.csv") === "a.csv")(new Function("t", (app.match(/const attachShown = [^\n]+/) || [""])[0] + "\nreturn attachShown")((k) => k)));
  ok("附件列用畫線的字", /if \(a\.file\.drawing\) n\.textContent = n\.title = tdText\(a\.file\.drawing\);/.test(app));
  ok("輸入框旁沒有這顆鈕;tv-draw.js 在 pine-install.js 之後載入", !/tv-open/.test(html + app + src) && html.indexOf('src="pine-install.js"') > 0 && html.indexOf('src="pine-install.js"') < html.indexOf('src="tv-draw.js"'));
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
