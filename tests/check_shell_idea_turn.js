// 靈感捕捉在一輪裡的兩件事(shell/browser/ideaturn.js、index.js、mcp.js;spec inspiration-page-2026-12-29 §3.1a、§3.4)與共用分頁(hub.js §2.3)。
// 不開視窗:電子物件是假的,走真的本機 MCP HTTP(每一輪自己的 token)。真頁面(登入、機器人驗證、實際轉址)沒有測。
// 跑法:node tests/check_shell_idea_turn.js
const path = require("path"), fs = require("fs"), os = require("os"), http = require("http"), { EventEmitter } = require("events");
const B = path.join(__dirname, "..", "shell", "browser");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  " + JSON.stringify(d).slice(0, 500))); if (!c) red++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const IT = require(path.join(B, "ideaturn")), I = require("../shell/ideas"), HUB = require(path.join(B, "hub"));
const F = (...ch) => ({ ch, mkt: "any" }), TV = "https://www.tradingview.com/script/AbC-x/", WEB = "https://example.com/a";

// ── 閘:哪些網址 ──
ok("沒勾 TradingView:它與子網域一律不行,其他照舊", ["https://www.tradingview.com/", "https://tw.tradingview.com/scripts/", "https://tradingview.com/chart/"].every((u) => (IT.offList(F("lib", "web"), u) || {}).reason === "not_picked") && !IT.offList(F("lib", "web"), WEB) && !IT.offList(F("web"), "https://nottradingview.com/"));
ok("沒勾網頁:只開得到 TradingView,搜尋整支不行", !IT.offList(F("tv"), TV) && IT.offList(F("lib", "tv"), WEB).host === "example.com" && IT.toolOff(F("tv"), "browser_search") && !IT.toolOff(F("tv"), "browser_open"));
ok("只勾策略庫:每一支都不行;三個都勾、沒有 find:都不擋", IT.toolOff(F("lib"), "browser_open") && IT.toolOff(F("lib"), "browser_tabs") && !IT.offList(F("lib", "tv", "web"), TV) && !IT.offList(null, WEB) && !IT.toolOff(null, "browser_search"));

// ── idea_save 的核對 ──
const mk = (fail) => { const rows = [], T = IT.createTurns((r, mine) => { if (fail) return { ok: false }; const dup = rows.some((x) => (x.url || x.library_id) === (r.url || r.library_id) && !mine.has(x.id)); if (dup) return { ok: true }; const id = "r" + rows.length; rows.push(Object.assign({ id }, r)); return { ok: true, id }; }); return { T, rows }; };
{ const { T, rows } = mk(), ideas = T.begin(1, F("lib", "tv", "web"), [168]), save = (a) => T.save(1, Object.assign({ idea: "點子", name: "短名" }, a));
  ok("沒讀過的網址、列表頁、清單外的策略、沒看過的分頁 → source_unread", save({ url: TV }) === "source_unread" && (T.readPage(1, "https://www.tradingview.com/scripts/?script_type=strategies"), save({ url: "https://www.tradingview.com/scripts/?script_type=strategies" })) === "source_unread" && save({ library_id: 7 }) === "source_unread" && save({ library_id: "168" }) === "source_unread" && save({ tab: "t1" }) === "source_unread" && !rows.length);
  T.readPage(1, TV + "?token=abc", TV);
  ok("來源給零個、兩個、名字清完是空的 → invalid_args", save({}) === "invalid_args" && save({ url: TV, tab: "t1" }) === "invalid_args" && T.save(1, { idea: "x", name: "​", url: TV }) === "invalid_args");
  ok("讀過的頁存得進去;存的是拿掉祕密參數的網址", save({ url: TV + "?token=abc#x", author: "a" }) === null && rows[0].url === TV && rows[0].ch === "tv" && rows[0].author === "a");
  { const K = mk(); K.T.begin(1, null); K.T.readPage(1, TV + "?token=abc", TV); ok("只傳拿掉祕密參數的那個網址也認", K.T.save(1, { idea: "a", name: "a", url: TV }) === null && K.rows[0].url === TV); }
  ok("同一筆又叫一次(沒等到回應重試):算成功、不多一顆鈕", save({ url: TV + "?token=abc", author: "a" }) === null && ideas.length === 1);
  T.readTab(1, "t4", "https://www.tradingview.com/chart/"); T.readTab(1, "t4", "https://www.tradingview.com/chart/xyz/");
  ok("用戶的頁:存最後一次讀到的網址", save({ tab: "t4" }) === null && rows[1].url.endsWith("/chart/xyz/"));
  ok("策略庫:回的那筆帶編號", save({ library_id: 168 }) === null && JSON.stringify(ideas[2]) === '{"ch":"lib","name":"短名","lib":168}');
  ok("同一來源第 3 筆 → idea_limit", T.save(1, { idea: "二", name: "二", library_id: 168 }) === null && T.save(1, { idea: "三", name: "三", library_id: 168 }) === "idea_limit");
  for (let i = 0; i < 4; i++) T.readPage(1, WEB + i);
  ok("一輪第 8 筆 → idea_limit", [0, 1, 2].every((i) => save({ url: WEB + i }) === null) && ideas.length === 7 && save({ url: WEB + 3 }) === "idea_limit" && rows.length === 7);
  T.end(1); ok("回合結束:存不進去;已存的那份主行程還拿得到", save({ url: WEB + "0" }) === "browser_off" && ideas.length === 7); }
{ const { T, rows } = mk(); T.begin(1, null); T.readPage(1, WEB); T.save(1, { idea: "a", name: "a", url: WEB }); const again = T.begin(2, null); T.readPage(2, WEB);
  ok("歷史早就有的:算成功、有鈕、歷史不多一列;別一輪讀過的不算這一輪讀過", T.save(2, { idea: "b", name: "b", url: WEB }) === null && again.length === 1 && rows.length === 1 && (T.begin(3, null), T.save(3, { idea: "c", name: "c", url: WEB })) === "source_unread"); }
{ const { T } = mk(true), l = T.begin(1, null); T.readPage(1, WEB); ok("寫不進檔案 → save_failed、不出鈕", T.save(1, { idea: "a", name: "a", url: WEB }) === "save_failed" && !l.length); }

// ── 共用分頁 ──
{ const all = [], views = new Map(), went = []; let seq = 0, off = false, busy = false; const emitted = [];
  const d = { open: (url) => { const t = { id: "p" + ++seq, url, status: "ready", by: "user" }; all.push(t); views.set(t.id, { http: 200, url }); return { tab: t }; }, go: (t, v, url) => { went.push(url); t.url = v.url = url; t.userTyped = false; }, tab: (id) => all.find((t) => t.id === id), view: (id) => views.get(id) || null,
    url: (t, v) => v.url, at: (url) => { const t = all.find((x) => x.url === url && views.has(x.id)); return t ? { t, v: views.get(t.id) } : null; }, busy: () => busy, enabled: () => !off, emit: (x) => emitted.push(x), allowed: (u) => !/127\.0\.0\.1/.test(u) };
  const H = HUB.createHub(d), a = H.home("tv"), w = H.home("web");
  ok("兩格各開一格、預設網址在主行程;開新分頁前先說不是 agent 的", a.existing === false && a.url === "https://www.tradingview.com/scripts/?script_type=strategies" && w.id !== a.id && w.url === "https://www.google.com/" && emitted.join() === "pine_open,pine_open");
  views.get(a.id).url = "https://www.tradingview.com/script/seen/";
  ok("還開著:切過去、停在他上次看的地方", JSON.stringify(H.home("tv")) === JSON.stringify({ id: a.id, existing: true, url: "https://www.tradingview.com/script/seen/" }) && all.length === 2);
  const codes = []; for (let i = 0; i < 10; i++) H.source(WEB + i, (c) => codes.push(c));
  ok("連點 10 個來源:只多一格,後面的都換在同一格", all.length === 3 && went.length === 9 && all[2].url === WEB + 9);
  ok("同一個網址已經開著:切過去、不重開;回報它真的開得到", H.source(WEB + 9, (c) => codes.push(c)).existing === true && went.length === 9 && codes.join() === "200");
  views.get(all[2].id).http = 404; H.source(WEB + 9, () => {}); ok("…但那一頁是 404:重開一次", went.length === 10);
  all[2].userTyped = true; const n = H.source(WEB + "new", () => {}); ok("他在那一頁打過字:不換掉、另開一格,之後用新的那格", n.existing === false && all.length === 4 && all[2].url === WEB + 9 && H.source(WEB + "z", () => {}).id === n.id);
  all[3].status = "closed"; ok("關掉了:重開一格", H.source(WEB + "y", () => {}).existing === false);
  ok("進不去的網址(內網)、不認得的格子 → fail", H.source("http://127.0.0.1/x", () => {}).state === "fail" && H.home("src").state === "fail" && H.home("__proto__").state === "fail");
  busy = true; ok("正在送進 TradingView → busy", H.home("tv").state === "busy" && H.source(WEB, () => {}).state === "busy"); off = true; ok("瀏覽器關著 → off", H.home("web").state === "off"); }

// ── 真的 MCP ──
const INP = require(path.join(B, "inpage"));
const cdpFile = require.resolve(path.join(B, "cdp")), views = [];
require.cache[cdpFile] = { id: cdpFile, filename: cdpFile, loaded: true, exports: { createPage: () => ({ attach: async () => {}, detach: () => {}, guarded: () => false, guard: async () => {}, guardFor: () => {}, disarm: async () => {}, quiet: async () => {}, run: async (f) => (f === INP.fieldCandidates ? [] : 0), runMain: async () => "free", focused: async () => ({ desc: { tag: "body" } }), screenshot: async () => "cG5n", extract: async () => ({ markdown: "strategy rules ".repeat(40), meta: { title: "page" }, headings: [], links: [], blocks: [], view: null }) }) } };
let before = null;
class FakeView { constructor() { const wc = new EventEmitter(); wc.setMaxListeners(0); let at = ""; Object.assign(wc, { id: 100 + views.length, setAudioMuted() {}, setWindowOpenHandler() {}, capturePage: async () => ({ isEmpty: () => false, toPNG: () => Buffer.from("png") }), getURL: () => at, getTitle: () => "t", isDestroyed: () => false, isLoading: () => false, close() {}, stop() {}, enableDeviceEmulation() {}, disableDeviceEmulation() {},
  // 像真的那樣:每一次轉址都先問 onBeforeRequest;被取消 → did-fail-load -20
  loadURL: async (url) => { if (url === "about:blank") return; const hops = [url].concat(HOPS[url] || []); wc.emit("did-start-navigation", { url, isMainFrame: true, isSameDocument: false });
    for (const u of hops) { const r = await new Promise((go) => before({ url: u, resourceType: "mainFrame", webContentsId: wc.id, method: "GET" }, go)); if (r.cancel) { wc.emit("did-fail-load", {}, -20, "", u, true); return; } at = u; }
    wc.emit("did-navigate", {}, at, 200); wc.emit("did-stop-loading"); } }); this.webContents = wc; views.push(this); } setBounds() {} getBounds() { return { x: 0, y: 0, width: 900, height: 700 }; } }
const HOPS = { "https://short.example/tv": [TV], "https://short.example/ok": [WEB] };
const ses = { setPermissionRequestHandler() {}, setPermissionCheckHandler() {}, setDevicePermissionHandler() {}, on() {}, cookies: { on() {}, get: async () => { if (ses.boom) throw new Error("x"); return ses.jar || []; } }, webRequest: { onBeforeRequest(f) { before = f; }, onResponseStarted() {} } };
const fakeE = { WebContentsView: FakeView, session: { fromPartition: () => ses }, nativeImage: { createFromBuffer: () => ({ getSize: () => ({ width: 1, height: 1 }) }) }, net: {} };
const events = [], win = { isDestroyed: () => false, isVisible: () => true, isMinimized: () => false, contentView: { addChildView() {}, removeChildView() {} }, webContents: { send: (_c, e) => events.push(e), getZoomFactor: () => 1 } };
function rpc(mount, name, args) {
  const u = new URL(mount.url), body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args || {} } }));
  return new Promise((resolve) => { const r = http.request({ host: u.hostname, port: u.port, path: u.pathname, method: "POST", headers: { "content-type": "application/json", "content-length": body.length, authorization: "Bearer " + mount.token } }, (res) => { const b = []; res.on("data", (c) => b.push(c)); res.on("end", () => { let j = null; try { j = JSON.parse(Buffer.concat(b).toString()); } catch (_) { /* 401 */ } resolve(j && j.result ? JSON.parse(j.result.content[0].text) : { status: res.statusCode }); }); }); r.on("error", () => resolve({})); r.end(body); });
}
(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-it-")), ideas = I.createIdeas({ file: path.join(tmp, "ideas.json") }), tracked = [];
  const Br = require(path.join(B, "index.js")).createBrowser({ electron: fakeE, stateDir: path.join(tmp, "snaps"), getWin: () => win, uiLang: () => "en", track: () => {}, trackUserTab: (...a) => tracked.push(a.join()), tvDraw: true, version: "t", reducedMotion: () => true, userPresent: () => true, leaseWaitMs: 400, ideas });
  const A = "desktop-aaaa1111", L = "desktop-bbbb2222";
  const ma = await Br.beginTurn(win, A, { userSent: true }); await rpc(ma, "browser_tabs");
  events.length = 0;
  const ml = await Br.beginTurn(win, L, { userSent: true, find: F("lib"), libIds: [168] }), t0 = Date.now();
  const s = await rpc(ml, "idea_save", { idea: "DOGE 突破", name: "DOGE", library_id: 168 }), o = await rpc(ml, "browser_open", { url: WEB }), l = await rpc(ml, "browser_tabs");
  ok("只勾策略庫、別條正占著瀏覽器:存得進去、不等", s.ok === true && Date.now() - t0 < 300 && ideas.list().length === 1 && Br._cur().sessionId === A, [s, Date.now() - t0]);
  ok("…其他工具當場拒絕(blocked_policy、not_picked),也不等;不長出瀏覽卡、不開分頁", o.error === "blocked_policy" && o.reason === "not_picked" && /did not pick/.test(o.message) && l.error === "blocked_policy" && !events.length && Br._tabs.all().length === 0, [o, l, events]);
  ok("這一輪存了什麼:beginTurn 回的那一份就是", JSON.stringify(ml.ideas) === '[{"ch":"lib","name":"DOGE","lib":168}]'); Br.endTurn(ml.key); Br.endTurn(ma.key);
  ok("回合結束後同一顆 token 不能再存", (await rpc(ml, "idea_save", { idea: "a", name: "a", library_id: 168 })).status === 401);

  const run = async (find, sid) => { events.length = 0; return Br.beginTurn(win, sid || A, { userSent: true, find }); };
  const seen = () => events.filter((e) => /^page_(open|blocked)$/.test(e.type)).map((e) => e.type).join();
  let m = await run(F("lib", "web")), r = await rpc(m, "browser_open", { url: TV });
  ok("沒勾 TradingView:開它 → 擋;沒有分頁格、沒有「打不開」", r.error === "blocked_policy" && r.reason === "not_picked" && !r.tab && seen() === "" && !Br._tabs.all().length, [r, seen()]);
  r = await rpc(m, "browser_open_many", { urls: [TV, WEB] }); ok("…一次開好幾個:只有它被擋", r.tabs[0].error === "blocked_policy" && r.tabs[0].reason === "not_picked" && r.tabs[1].tab && Br._tabs.all().length === 1, r); await sleep(120);
  { const t = r.tabs[1].tab, x = await rpc(m, "browser_open", { url: TV, tab: t }); ok("…在開著的分頁換過去也擋,原頁不動", x.error === "blocked_policy" && Br._tabs.byAlias(t).url === WEB, x); }
  r = await rpc(m, "browser_open", { url: "https://short.example/ok" }); await sleep(120); ok("對照:短網址轉到一般網頁照常", Br._tabs.byAlias(r.tab).url === WEB && Br._tabs.byAlias(r.tab).status === "ready");
  events.length = 0; r = await rpc(m, "browser_open", { url: "https://short.example/tv" }); await sleep(200);
  { const id = events.find((e) => e.type === "page_open").id, x = await rpc(m, "browser_read", { tab: r.tab }), w = await rpc(m, "browser_wait", { tabs: [r.tab], timeout_s: 1 });
    ok("頁面自己轉到 TradingView:不去、那一格收掉、不變成「打不開」;agent 知道是沒勾", events.some((e) => e.type === "page_closed" && e.id === id) && !events.some((e) => e.type === "page_blocked") && x.error === "blocked_policy" && x.reason === "not_picked" && !views.some((v) => v.webContents.getURL() === TV), [x, w, events.map((e) => e.type)]); }
  Br.endTurn(m.key);
  { const last = events.filter((e) => e.type === "turn_sources").pop(); ok("回合紀錄裡也沒有那一格", !!last && !last.tabs.some((x) => /short\.example\/tv/.test(x.url)), last); }
  m = await run(null); r = await rpc(m, "browser_open", { url: TV }); await sleep(120); ok("回合結束就解除:下一輪沒有 find,TradingView 開得了", !!r.tab && Br._tabs.byAlias(r.tab).status === "ready", r); const tvTab = r.tab; Br.endTurn(m.key);
  m = await run(F("lib", "web")); r = await rpc(m, "browser_read", { tab: tvTab }); ok("前一輪留下的 TradingView 分頁,沒勾的這一輪也讀不到", r.error === "blocked_policy" && r.reason === "not_picked", r); Br.endTurn(m.key);
  m = await run(F("tv")); const sr = await rpc(m, "browser_search", { query: "x" }), op = await rpc(m, "browser_open", { url: WEB }), tv = await rpc(m, "browser_open", { url: TV });
  ok("只勾 TradingView:搜尋、其他站都擋,它自己開得到", sr.reason === "not_picked" && op.reason === "not_picked" && !!tv.tab, [sr, op, tv]); Br.endTurn(m.key);

  // ── 用戶自己開著的頁 ──
  const u = Br.sourceOpen(TV + "mine/", () => {});   // agent 已經開著同一個網址時會切到那一格(同 showLive),這裡要一格用戶自己的
  await sleep(120); Br.expand(u.id, { x: 0, y: 0, width: 900, height: 700 });
  m = await run(F("web")); ok("用戶開著的 TradingView 頁:沒勾也照常給 agent", m.page && m.page.host === "www.tradingview.com", m.page); Br.endTurn(m.key);
  m = await run(F("lib")); ok("只勾策略庫:那一輪連用戶開著的頁也不給", m.page === null, m.page); Br.endTurn(m.key);
  { const b = await run(F("lib", "tv"), L); await rpc(b, "browser_tabs"); Br.expand(u.id, { x: 0, y: 0, width: 900, height: 700 }); const p = (await Br.beginTurn(win, A, { userSent: true })); ok("別條對話的勾選不影響這一條看得到哪一頁", p.page && p.page.host === "www.tradingview.com", p.page); Br.endTurn(p.key); Br.endTurn(b.key); }
  // agent 自己開的頁:讀了才存得進去;傳讀到的那個網址、或拿掉祕密參數的,都認
  { m = await run(null); const at = WEB + "?token=abcdef123456&p=1", o1 = await rpc(m, "browser_open", { url: at }); await sleep(120); const no = await rpc(m, "idea_save", { idea: "讀過的", name: "讀", url: at }), rd = await rpc(m, "browser_read", { tab: o1.tab }), yes = await rpc(m, "idea_save", { idea: "讀過的", name: "讀", url: rd.source_url }), two = await rpc(m, "idea_save", { idea: "讀過的二", name: "讀二", url: WEB + "?p=1" });
    ok("agent 開的頁:開了沒讀 → 退回;讀完傳 source_url 存得進去,歷史裡沒有那個祕密參數", no.error === "source_unread" && rd.ok === true && yes.ok === true && two.ok === true && ideas.list()[0].url === WEB + "?p=1" && !/abcdef123456/.test(fs.readFileSync(path.join(tmp, "ideas.json"), "utf8")), [o1, no, rd, yes, two, ideas.list()[0]]); Br.endTurn(m.key); }
  // 測他開著的圖表頁:agent 是用截圖看的;跑回測的幾分鐘裡他換了頁,存的還是看的那一頁
  { const c = Br.sourceOpen("https://www.tradingview.com/chart/aaa/", () => {}); await sleep(120); Br.expand(c.id, { x: 0, y: 0, width: 900, height: 700 });
    m = await run(null); const tab = m.page && m.page.tab, no = await rpc(m, "idea_save", { idea: "畫線", name: "線", tab }), shot = await rpc(m, "browser_screenshot", { tab });
    await views.find((v) => v.webContents.getURL().endsWith("/chart/aaa/")).webContents.loadURL("https://www.tradingview.com/chart/bbb/"); const n = ideas.list().length, yes = await rpc(m, "idea_save", { idea: "畫線", name: "線", tab, author: "x" }), row = ideas.list()[0];
    ok("用戶開著的圖表:沒看過 → 退回;截過圖就存得進去,換頁後存的還是看的那一頁、記成畫線、不收作者", no.error === "source_unread" && shot.ok === true && yes.ok === true && ideas.list().length === n + 1 && row.kind === "chart" && row.url === "https://www.tradingview.com/chart/aaa/" && !row.author, [m.page, no, shot, yes, row]);
    Br.endTurn(m.key); }
  // 中欄展開的是 agent 開的頁:指示一樣叫它傳 tab(runtime _PAGE_ON、_PAGE_CHART),照做要存得進去;圖表用截圖看就算,其他 agent 分頁不能這樣傳
  { m = await run(null); const o1 = await rpc(m, "browser_open", { url: "https://www.tradingview.com/chart/ag/" }), o2 = await rpc(m, "browser_open", { url: WEB + "10?token=abcdef123456&p=1" }), other = (await rpc(m, "browser_open", { url: WEB + "11" })).tab; await sleep(120); Br.endTurn(m.key);
    const turn = async (alias) => { Br.expand(Br._tabs.byAlias(alias).id, { x: 0, y: 0, width: 900, height: 700 }); return run(null); }, put = (tab, x) => rpc(m, "idea_save", { idea: "開著的" + x, name: x, tab });
    m = await turn(o1.tab); const no = await put(o1.tab, "圖"), shot = await rpc(m, "browser_screenshot", { tab: o1.tab }), yes = await put(o1.tab, "圖"), row = ideas.list()[0], ot = await rpc(m, "browser_screenshot", { tab: other }), otNo = await put(other, "別格");
    ok("開著的是 agent 開的圖表:給的代號就是它;沒看過 → 退回,截過圖存得進去", m.page && m.page.tab === o1.tab && no.error === "source_unread" && shot.ok === true && yes.ok === true && row.kind === "chart" && row.url === "https://www.tradingview.com/chart/ag/", [m.page, no, shot, yes, row]);
    ok("…別的 agent 分頁看過也不能用 tab 存;退回的理由講得出要改傳什麼", ot.ok === true && otNo.error === "source_unread" && /tab: only the page the user has open/.test(otNo.message) && /any other page: browser_read it, then pass its source_url as url/.test(otNo.message), [ot, otNo]); Br.endTurn(m.key);
    m = await turn(o2.tab); const rd = await rpc(m, "browser_read", { tab: o2.tab }), y2 = await put(o2.tab, "網頁");
    ok("…一般網頁讀完也一樣,存的網址拿掉祕密參數", rd.ok === true && y2.ok === true && ideas.list()[0].url === WEB + "10?p=1", [m.page, rd, y2, ideas.list()[0]]); Br.endTurn(m.key);
    m = await turn(o1.tab); const old = await put(o1.tab, "上一輪"); ok("…上一輪看過的不算這一輪看過", old.error === "source_unread", old); Br.endTurn(m.key); }
  let code = null; Br.sourceOpen(WEB + "9", (c) => { code = c; }); await sleep(60); ok("點來源:開完回報那一頁真的回了什麼", code === 200, code);
  { const got = [], k = Br.sourceOpen(WEB + "8", (c) => got.push(c)), wc = views[views.length - 1].webContents; await sleep(60); got.length = 0; Br.sourceOpen(WEB + "7", (c) => got.push(c)); wc.emit("did-fail-load", {}, -106, "", WEB + "7", true); wc.emit("did-navigate", {}, WEB + "other", 404); ok("…沒連上:之後他自己在那一格走到 404,不算那個來源的", got.filter((c) => c === 404).length === 0 && !!k.id, got); }

  ok("登入過沒有:有那顆 cookie → true;沒有 → false;問不到 → true", (await Br.tvSigned()) === false && (ses.jar = [{}], await Br.tvSigned()) === true && (ses.boom = true, await Br.tvSigned()) === true);
  ok("用戶的頁只記到截圖那一次「看」;存點子不另外記", tracked.join("|") === "read,tv", tracked);
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
