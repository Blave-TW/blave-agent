// 送出一下真輸入的整條路:送出前最後判一次、認得哪一下是自己的、沒進到頁面不說做了、守門留多久、做完收尾。
// 不開視窗:真的 index.js 加真的 cdp.js,接一個假的頁面(按鈕的字、焦點、回話的快慢會在半路變)。
// 跑法:node tests/check_shell_browser_landing.js [只跑名稱含這段字的組]
// 時間是假的:這支驗的是先後,不真的等。
const path = require("path"), fs = require("fs"), os = require("os"), { EventEmitter } = require("events");
// 假時鐘:微任務與 setImmediate 都跑完了才跳到下一個計時器,一次只跑一個。要在載入 index.js、cdp.js 之前裝。
// 送進頁面的程式讀的 performance 也是這一個(見 js())。撥過頭、或沒有計時器了還沒跑完 = 有東西永遠等不到,當作失敗
const performance = (() => {
  const immediate = setImmediate, start = Date.now(), timers = new Map(); let now = start, id = 0, busy = 0, reads = 0, driving = false;
  const step = () => {
    if (busy) return immediate(step);
    let key = null; for (const [k, x] of timers) if (key === null || x.at < timers.get(key).at) key = k;
    if (key === null) { console.log("FAIL  沒有計時器了,還有東西等不到"); process.exit(1); }
    const x = timers.get(key); timers.delete(key); now = Math.max(now, x.at); reads = 0; if (x.every) timers.set(key, Object.assign(x, { at: now + x.every }));
    if (now - start > 6e5) { console.log("FAIL  假時鐘走了十分鐘還沒跑完"); process.exit(1); }
    immediate(step); x.f();
  };
  const add = (f, ms, every) => { timers.set(++id, { f, at: now + ms, every: every && ms }); if (!driving) { driving = true; immediate(step); } return id; }, len = (ms) => Math.max(1, Math.trunc(ms) || 1);
  Date.now = () => now; globalThis.setTimeout = (f, ms, ...a) => add(() => f(...a), len(ms)); globalThis.setInterval = (f, ms, ...a) => add(() => f(...a), len(ms), true);
  globalThis.clearTimeout = globalThis.clearInterval = (k) => { timers.delete(k); };
  globalThis.setImmediate = (f, ...a) => { busy++; return immediate(() => { busy--; f(...a); }); };
  return { now: () => now - start + ++reads / 1000 };   // 真的時鐘兩次讀到的一定不同,頁內靠這個分先後
})();
const BT = require("./_browser_turn"), B = path.join(__dirname, "..", "shell", "browser");
const IP = require(path.join(B, "inpage")), gate = require(path.join(B, "gate"));
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d === undefined ? null : d).slice(0, 700))); if (!c) red++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f, ms) => { for (const end = Date.now() + ms; Date.now() < end;) { if (f()) return true; await sleep(20); } return !!f(); };

// ── 假的頁面 ── 7 = 按鈕、8 = 另一顆、5 = 輸入框、1 = body、9 = 蓋在上面的東西。送進頁面的程式照樣真的跑,事件照瀏覽器的順序走監聽
class Page {
  constructor(wc) { this.wc = wc; this.reset(); this.fetch = false; }
  reset() {
    this.label = { 7: "More", 8: "Other", 9: "Banner" }; this.focus = 1; this.vis = "visible"; this.visMs = 0; this.slowMs = 0; this.swallow = false; this.lost = false; this.lateMs = 0; this.frameAt = false; this.covered = false; this.gone = {}; this.disabled = false; this.href = ""; this.title = ""; this.hidden = false; this.rows = 0; this.pressedNow = null; this.eye = false;
    this.midMs = 0; this.moveMs = 0; this.mute = null; this.atArm = null; this.atSend = null; this.atDown = null;   // 按下、移動的回應多久才回;送出那一刻、按下那一刻頁面做的事
    this.got = []; this.downs = 0; this.ups = 0; this.noMouse = false;   // noMouse:按下被取消預設之後,瀏覽器不再送 mousedown、mouseup
     this.ran = []; this.load(true);
  }
  /** 新的一份文件 */
  load(top) {
    const P = this, ls = []; this.els = {}; this.ls = ls;
    this.win = { innerHeight: 700, addEventListener: (t, f) => { if (!ls.some((x) => x.t === t && x.f === f)) ls.push({ t, f }); }, scrollBy() {}, scrollTo() {} }; this.win.window = this.win; this.win.top = top ? this.win : {};
    this.doc = { body: this.el(1), documentElement: {}, get activeElement() { return P.el(P.focus); }, elementFromPoint: () => (P.frameAt ? { tagName: "IFRAME" } : P.el(P.covered ? 9 : 7)) };
  }
  el(b) {
    const P = this;
    return this.els[b] = this.els[b] || { b, tagName: b === 5 ? "INPUT" : b === 1 ? "BODY" : "BUTTON", type: b === 5 ? "search" : "button", get isConnected() { return !P.gone[b]; }, matches: (q) => q === ":disabled" && P.disabled, getAttribute: () => null, closest: () => null, contains: (x) => !!x && x.b === b, getRootNode: () => ({}),
      getBoundingClientRect: () => ({ x: 0, y: 0, width: 100, height: 20 }), desc: () => P.desc(b, true), dispatchEvent: (e) => { if (e.type === "keydown") P.arrive("key"); else if (e.type === "pointerdown") P.downs++; else if (e.type === "mousedown") P.pressed(); return true; }, click: () => P.arrive(b === P.focus && b !== 7 ? "key" : "direct", b) };
  }
  desc(b, inPage) {   // 拿掉的元素:外面問不到,頁內照樣讀得到
    if ((this.gone[b] && !inPage) || this.broken) throw new Error("no node");
    const f = b === 5, base = { tag: f ? "input" : b === 3 ? "iframe" : this.href ? "a" : "button", role: "", type: f ? "search" : this.href ? "" : "button", name: f ? "" : this.label[b], text: f ? "" : this.label[b], title: f ? "" : this.title, fieldName: "", id: "", label: "", placeholder: "", ariaLabel: f ? "Search" : "", autocomplete: "", value: "", href: f ? "" : this.href, pageUrl: "https://example.com/a", inForm: false, formMethod: null, isSubmit: false, options: [], dirty: false, pageEdited: false, path: [[]] };
    return base;
  }
  /** 念出來的那一份:3 是內嵌框架、100 起是很長的一串列 */
  ax(b) { return { nodeId: "b" + b, backendDOMNodeId: b, ignored: this.hidden, role: { value: this.href ? "link" : "button" }, name: { value: b >= 100 ? `Row ${b} ${"long ".repeat(18)}` : this.label[b] || this.title }, properties: [...(this.href ? [{ name: "url", value: { value: this.href } }] : []), ...(this.pressedNow === null ? [] : [{ name: "pressed", value: { value: String(this.pressedNow) } }])] }; }
  pressed() { if (this.atDown) this.atDown(); }
  arrive(what, b) { this.got.push({ what, on: b ? this.label[b] : this.focus === 1 ? "body" : this.focus === 5 ? "field" : this.label[this.focus], guard: this.fetch, t: Date.now() }); }
  /** 一個真的事件走過監聽。回 true = 頁面自己也收到 */
  hear(type, on, a) {
    if (this.noMouse && /^mouse(down|up)$/.test(type)) { if (type === "mouseup") this.noMouse = false; return false; }
    const P = this; let pass = true; const ev = Object.assign({ type, isTrusted: true, target: this.el(on), composedPath: () => [this.el(on), this.el(1)], preventDefault() { if (type === "pointerdown") P.noMouse = true; }, stopImmediatePropagation() { pass = false; }, timeStamp: performance.now() }, a);
    for (const l of this.ls) if (l.t === type && pass) l.f(ev);
    return pass;
  }
  down(on, a) { if (this.hear("pointerdown", on, a)) this.downs++; if (this.hear("mousedown", on, a)) this.pressed(); }
  up(on, a, name) { this.hear("pointerup", on, a); if (this.hear("mouseup", on, a)) this.ups++; if (this.hear("click", on, a)) this.arrive(name, on); }
  key(a) { if (this.hear("keydown", this.focus, a)) { this.arrive("key"); if (this.atKey) this.atKey(); this.hear("keypress", this.focus, a); } this.hear("keyup", this.focus, a); }
  /** 用戶自己動手:瀏覽器那邊先有事件,頁面再收到 */
  user(k, a) {
    this.wc.emit("input-event", {}, { type: k === "down" ? "mouseDown" : k === "move" ? "mouseMove" : "rawKeyDown" });
    if (k === "key") { this.hear("keydown", this.focus, { key: a || "x" }); return; }
    const at = { clientX: a.x, clientY: a.y }; if (k === "move") { this.hear("pointermove", 0, at); return; }
    for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) this.hear(t, 0, at);
  }
  /** 在頁內跑一段送進來的程式(讀元素那一支換成假頁面的) */
  js(x) { const Ev = class { constructor(t, o) { Object.assign(this, o); this.type = t; } }; return new Function("window", "document", "performance", "PointerEvent", "MouseEvent", "KeyboardEvent", "return " + x.split(IP.describe.toString()).join("function describe(){return this.desc()}"))(this.win, this.doc, performance, Ev, Ev, Ev); }
  async evaluate(x) {
    const val = (value) => ({ result: { value } });
    if (x.includes(IP.treeEyes.toString())) return { result: { objectId: "list" } };
    if (/visibilityState/.test(x)) { if (this.visMs) await sleep(this.visMs); return val(this.vis); }
    if (this.mute && x.endsWith(`["${this.mute}"])`)) { await sleep(9000); return val(null); }
    if (/__blaveSeen/.test(x) || /KeyboardEvent/.test(x)) { if (/KeyboardEvent/.test(x) && this.atSend && !/"(watch|state|off)"/.test(x)) this.atSend(); if (this.slowMs) await sleep(this.slowMs); return val(JSON.parse(JSON.stringify(this.js(x) ?? null))); }
    if (/activeElement; for/.test(x) && !/__blaveHit/.test(x)) return { result: { objectId: "o" + this.focus } };
    for (const n of ["dropFocus", "mark"]) if (x.includes(IP[n].toString())) this.ran.push(n + (n === "mark" ? ":" + (/apply\(null, \["(\w+)"/.exec(x) || [])[1] : ""));
    return val(x.includes(IP.dirtyFields.toString()) ? { n: 0, edited: false } : x.includes(IP.fieldCandidates.toString()) ? [] : null);
  }
  async cdp(m, a) {
    const val = (value) => ({ result: { value } }), id = Number(String(a.objectId || "").slice(1));
    switch (m) {
      case "Page.getFrameTree": return { frameTree: { frame: { id: "f" } } };
      case "Page.createIsolatedWorld": return { executionContextId: 1 };
      case "Page.addScriptToEvaluateOnNewDocument": this.boot = a.source; return {};
      case "Fetch.enable": this.fetch = true; return {};
      case "Fetch.disable": this.fetch = false; return {};
      case "Runtime.evaluate": return this.evaluate(a.expression);
      case "Accessibility.getFullAXTree": { const all = [7, 8, ...Array.from({ length: this.rows }, (_, i) => 100 + i)]; return { nodes: [{ nodeId: "r", role: { value: "main" }, childIds: all.map((b) => "b" + b) }, ...all.map((b) => this.ax(b))] }; }
      case "Accessibility.getPartialAXTree": return { nodes: [this.ax(a.backendNodeId)] };
      case "DOM.resolveNode": if (this.gone[a.backendNodeId]) throw new Error("no node"); return { object: { objectId: "o" + a.backendNodeId } };
      case "Runtime.getProperties": return { result: [{ name: "0", value: { objectId: "o7" } }] };
      case "DOM.describeNode": return { node: { backendNodeId: id, nodeName: id === 1 ? "BODY" : "BUTTON" } };
      case "DOM.getContentQuads": return { quads: [[0, 0, 100, 0, 100, 20, 0, 20]] };
      case "DOM.getNodeForLocation": return { backendNodeId: this.covered ? 9 : 7 };
      case "Runtime.callFunctionOn": {
        const f = a.functionDeclaration;
        if (f === IP.treeEye.toString()) return val(JSON.stringify(this.label[id]) + (this.eye ? " hidden" : " shown"));
        if (f === IP.describe.toString()) return val(this.desc(id));
        if (/pointerdown|__blaveHit|KeyboardEvent/.test(f)) {
          const v = (a.arguments || []).map((x) => x.value); if (v[0] !== "arm" && /"pointerdown", Object/.test(f) && this.atSend) this.atSend(); if (/KeyboardEvent/.test(f) && this.atSend) this.atSend();
          if (v[0] === "arm" && this.mute === "arm") { await sleep(9000); return val(null); }
          if (v[0] === "arm" && this.atArm) this.atArm();
          return val(this.js("(" + f + ")").apply(this.el(id), v));
        }
        return val(false);
      }
      case "Input.dispatchMouseEvent": case "Input.dispatchKeyEvent": {
        if (a.type === "mouseMoved") { if (a.x < 0) this.ran.push("away"); else { if (this.moveMs) await sleep(this.moveMs); this.hear("pointermove", 7, { clientX: a.x, clientY: a.y }); } return {}; }
        const down = a.type === "mousePressed", at = { clientX: a.x, clientY: a.y, key: a.key, timeStamp: performance.now() };
        if (a.type === "keyUp" || this.lost) return {};   // lost:連外殼自己都沒看到這一下
        const go = (f) => { if (this.lateMs) setTimeout(f, this.lateMs); else if (!this.swallow) f(); };
        if (a.type === "mouseReleased") { go(() => this.up(this.under(), at, "mouse")); return {}; }
        this.sent = (this.sent || 0) + 1; if (this.atSend) this.atSend();
        this.wc.emit("input-event", {}, { type: down ? "mouseDown" : "rawKeyDown" });
        go(() => (down ? this.down(this.under(), at) : this.key(at))); if (this.midMs) await sleep(this.midMs);
        return {};
      }
      default: return {};
    }
  }
  under() { return this.covered ? 9 : 7; }
}
let seq = 0; const pages = [];
class View {
  constructor() {
    const wc = new EventEmitter(), dbg = new EventEmitter(); let url = "", on = false; const page = new Page(wc); pages.push(page);
    Object.assign(dbg, { isAttached: () => on, attach: () => { on = true; }, detach: () => { on = false; }, sendCommand: (m, a) => page.cdp(m, a || {}) });
    Object.assign(wc, { id: ++seq, debugger: dbg, setAudioMuted() {}, setWindowOpenHandler(f) { wc.ask = (u) => f({ url: u, disposition: "new-window" }).action; }, getURL: () => url, getTitle: () => "t", isDestroyed: () => false, isLoading: () => false, focus() {}, setBackgroundThrottling() {}, getZoomFactor: () => 1,
      loadURL: async (u) => { url = u; if (/^http/.test(u)) setTimeout(() => { wc.emit("did-navigate", {}, u, 200); wc.emit("did-stop-loading"); }, 5); }, close() {}, stop() {}, navigationHistory: { canGoBack: () => false, canGoForward: () => false } });
    this.webContents = wc; this.b = { x: 0, y: 0, width: 1000, height: 700 };
  }
  getBounds() { return this.b; } setBounds(b) { this.b = b; } setVisible() {} setBorderRadius() {}
}

(async () => {
  const only = process.argv[2];
  try {
    const ses = { setPermissionRequestHandler() {}, setPermissionCheckHandler() {}, setDevicePermissionHandler() {}, on() {}, cookies: { on() {}, get: async () => [] }, webRequest: { onBeforeRequest() {}, onResponseStarted() {}, onBeforeSendHeaders() {}, onHeadersReceived() {} } };
    const win = { isDestroyed: () => false, isVisible: () => true, isMinimized: () => false, isFocused: () => true, contentView: { addChildView() {}, removeChildView() {} }, webContents: { send() {}, getZoomFactor: () => 1, focus() {} } };
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-landing-")); process.on("exit", () => fs.rmSync(tmp, { recursive: true, force: true }));
    const Br = require(path.join(B, "index.js")).createBrowser({ electron: { WebContentsView: View, session: { fromPartition: () => ses }, nativeImage: { createFromBuffer: () => ({ isEmpty: () => true, getSize: () => ({ width: 1, height: 1 }) }) }, net: {} },
      stateDir: tmp, getWin: () => win, uiLang: () => "en", track() {}, version: "test", tvDraw: true, reducedMotion: () => true, userPresent: () => true });
    const call = async (n, a) => JSON.parse((await Br._call(n, a, { live: () => true })).content[0].text);
    const live = Br.showLive("https://example.com/a"), P = pages[0], BOX = { x: 0, y: 0, width: 1000, height: 700 };
    await until(() => Br._tabs.get(live.id).status === "ready", 3000); Br.expand(live.id, BOX);
    let T, ref, r;
    // 新的一輪,頁面回到原樣。quiet:等上一組留下來的時間窗過去
    const turn = async (quiet) => { BT.end(Br); await sleep(quiet === false ? 0 : 60); if (quiet !== false) P.reset(); T = (await BT.begin(Br, win, "desktop-landing1", { userSent: true })).page.tab; const s = await call("browser_snapshot", { tab: T }); ref = /\[(@e\d+)\]/.exec(s.untrusted_content)[1]; };
    const look = async () => { ref = /\[(@e\d+)\]/.exec((await call("browser_snapshot", { tab: T })).untrusted_content)[1]; };
    const AT = { clientX: 50, clientY: 10 }, first = (f) => () => { P.atSend = null; P.wc.emit("input-event", {}, { type: "mouseDown" }); f(); };   // 送出的同一刻,用戶那一下先到
    const click = () => call("browser_click", { tab: T, ref }), enter = () => call("browser_press", { tab: T, key: "Enter" });
    const group = async (n, f) => { if (!only || n.includes(only)) { await turn(); await f(); await sleep(50); } };
    const on = () => P.got.map((g) => g.what + ":" + g.on).join();

    await group("對照", async () => {
      r = await click(); ok("對照:照平常 → 按到一次、回成功", r.ok === true && on() === "mouse:More" && P.downs === 1, [r, on()]);
      P.vis = "no_frame"; r = await click(); ok("對照:不出畫面 → 直接按那一顆", r.ok === true && on() === "mouse:More,direct:More", [r, on()]);
      P.focus = 5; r = await enter(); ok("對照:搜尋框裡的 Enter", r.ok === true && P.got.length === 3, [r, on()]);
      P.vis = "visible"; P.label[7] = "Buy"; await look(); r = await click(); ok("對照:一開始就不該按的 → 不按", r.ok === false && P.got.length === 3, [r, on()]);
    });

    // ── 頁面要開新視窗:用戶剛按的那一下才算(別的網站的 iframe 裡按的只有 before-mouse-event;真的滑鼠在 check_shell_browser_signin_press.js)
    await group("開新視窗", async () => {
      const real = Date.now; let skew = 0; Date.now = () => real() + skew;   // 時間用撥的,不真的等
      const IDP = "https://accounts.google.com/x", press = () => P.wc.emit("before-mouse-event", {}, { type: "mouseDown" }), later = (ms) => { skew += ms; };
      try {
        later(9000); ok("沒有人按 → 不開", P.wc.ask(IDP) === "deny");
        press(); ok("對照:用戶按一下 → 開;同一下的第二個不開", P.wc.ask(IDP) === "allow" && P.wc.ask(IDP) === "deny");
        press(); later(4900); const near = P.wc.ask(IDP); press(); later(5100); ok("按過 5 秒就不算", near === "allow" && P.wc.ask(IDP) === "deny", near);
        press(); P.wc.emit("did-navigate", {}, "https://example.com/a", 200); ok("按完頁面換了一頁 → 那一下不算", P.wc.ask(IDP) === "deny");
        press(); Br.collapse(); const away = P.wc.ask(IDP); later(5100); press(); Br.expand(live.id, BOX); ok("那一頁沒有顯示:開不了,這時的按下也不算", away === "deny" && P.wc.ask(IDP) === "deny", away);
        const tabs = () => Br._tabs.all().length, was = tabs(); press(); const link = [P.wc.ask("https://docs.example.org/a"), P.wc.ask("https://docs.example.org/b")]; await sleep(50);
        const more = Br._tabs.all().filter((t) => /docs\.example\.org/.test(t.url)); ok("一般連結:按一下只多一個分頁,算用戶的", link.join() === "deny,deny" && tabs() === was + 1 && more.length === 1 && more[0].by === "user", [link, more.map((t) => [t.url, t.by])]);
        for (const t of more) Br._tabs.close(t.id); Br.expand(live.id, BOX);
        await turn(); later(9000); press(); r = await click(); const during = P.wc.ask(IDP); P.wc.ask("https://docs.example.org/c"); await sleep(50);
        ok("用戶的分頁,agent 剛動手:頁面要開的不開,也不多分頁", r.ok === true && during === "deny" && tabs() === was, [r, during, tabs(), was]);
        later(3100); ok("…agent 動手之前用戶按的那一下已經作廢,時間窗過了也不開", P.wc.ask(IDP) === "deny");
        await turn(); later(9000); P.atSend = press; r = await click(); P.atSend = null; press(); later(3100); const own1 = P.wc.ask(IDP); press(); ok("agent 自己按下的、剛按完的,都不算用戶按的;之後用戶真的按 → 開", r.ok === true && own1 === "deny" && P.wc.ask(IDP) === "allow", [r, own1]);
      } finally { Date.now = real; }
    });

    // ── 送出前最後判一次 ──
    for (const [n, set] of [["不出畫面", () => { P.vis = "no_frame"; P.visMs = 500; }], ["頁面回話慢", () => { P.slowMs = 700; }]]) {
      await group("最後一次:" + n, async () => {
        set(); setTimeout(() => { P.label[7] = "Buy"; }, 250); r = await click(); ok(n + ",頁面變了(分級不過)→ 不按,照原本的規矩回", r.ok === false && P.got.length === 0 && ["not_allowed", "needs_user"].includes(r.error), [r, on()]);
        ok("…守門收掉", await until(() => !P.fetch, 500));
        await turn(); set(); setTimeout(() => { P.label[7] = "Details"; }, 250); r = await click(); ok(n + ",頁面變了(不是同一個東西)→ 不按,叫它重看", r.error === "changed" && P.got.length === 0, [r, on()]);
        await turn(); set(); setTimeout(() => { P.gone[7] = true; }, 250); r = await click(); ok(n + ",那顆不見了 → 不按", r.ok === false && P.got.length === 0, [r, on()]);
        await turn(); set(); P.focus = 5; setTimeout(() => { P.focus = 7; P.label[7] = "Buy"; }, 250); r = await enter(); ok(n + ",焦點變了(分級不過)→ Enter 不送", r.ok === false && P.got.length === 0, [r, on()]);
        await turn(); set(); P.focus = 5; setTimeout(() => { P.focus = 8; }, 250); r = await enter(); ok(n + ",焦點變了(不是同一個東西)→ Enter 不送", r.error === "changed" && P.got.length === 0, [r, on()]);
        await turn(); set(); P.focus = 8; setTimeout(() => { P.label[8] = "Details"; }, 250); r = await enter(); ok(n + ",焦點沒動、字變了 → Enter 不送", r.error === "changed" && P.got.length === 0, [r, on()]);
        await turn(); set(); P.focus = 7; P.label[8] = "More"; setTimeout(() => { P.focus = 8; }, 250); r = await enter(); ok(n + ",換到長得一樣的另一顆 → Enter 不送", r.error === "changed" && P.got.length === 0, [r, on()]);
      });
    }
    await group("最後一次:蓋住", async () => { P.slowMs = 400; setTimeout(() => { P.covered = true; }, 200); r = await click(); ok("等的時候被別的東西蓋住 → 不按", r.error === "obscured" && P.got.length === 0, [r, on()]); });
    await group("最後一次:停用", async () => { P.vis = "no_frame"; P.disabled = true; r = await click(); ok("停用的鈕 → 不說做了", r.error === "not_landed" && P.got.length === 0, r); });

    await group("頁面問不到", async () => {
      for (const [n, m] of [["第一次問就不回", "watch"], ["要送之前不回", "arm"]]) {
        await turn(); P.sent = 0; P.mute = m; let t0 = Date.now(); r = await click(); ok(n + ":約 2 秒就回,不等到頁面回話", Date.now() - t0 < 4000, Date.now() - t0); ok(n + " → 不按", r.error === "not_landed" && P.sent === 0 && P.got.length === 0, [r, P.sent]); ok("…守門收掉,沒有東西會晚到", await until(() => !P.fetch, 500)); P.mute = null; r = await click(); ok("…頁面回神之後按得到", r.ok === true && P.got.length === 1, [r, on()]);
        await turn(); P.sent = 0; P.mute = m; P.focus = 5; t0 = Date.now(); r = await enter(); ok(n + ":Enter 也是約 2 秒就回", Date.now() - t0 < 4000, Date.now() - t0); ok(n + " → Enter 不送", r.error === "not_landed" && P.sent === 0 && P.got.length === 0, [r, P.sent]);
      }
    });
    await group("按完換了一份文件", async () => {
      P.atDown = () => P.load(true); r = await click(); ok("按下去就換頁 → 算收到", r.ok === true && P.sent > 0, r); P.atDown = null; r = await click(); ok("…新的一頁照常按", r.ok === true, r);
      await turn(); P.focus = 5; P.atKey = () => P.load(true); r = await enter(); P.atKey = null; ok("Enter 一樣", r.ok === true, r);
    });

    // ── 用戶同時在動手 ──
    for (const [n, k, a] of [["點", "down", { x: 400, y: 300 }], ["打字", "key", ""]]) {
      await group("用戶先動手:" + n, async () => {
        P.slowMs = 500; setTimeout(() => P.user(k, a), 200); r = await click(); ok("還沒送出,用戶先" + n + " → 不按,停手", r.error === "user_moved" && P.got.length === 0, [r, on()]);
        P.slowMs = 0; r = await click(); ok("…這一輪後面也不按", r.error === "user_moved" && P.got.length === 0, [r, on()]);
        await turn(); await click(); P.got = []; P.slowMs = 500; P.focus = 5; setTimeout(() => P.user(k, a), 200); r = await enter(); ok("agent 動過之後同樣(Enter)", r.error === "user_moved" && P.got.length === 0, [r, on()]);
      });
    }
    await group("用戶先動手:最後一刻", async () => { P.sent = 0; P.atArm = () => P.wc.emit("input-event", {}, { type: "mouseDown" }); r = await click(); ok("判完之後、送出之前用戶點了 → 不送,停手", r.error === "user_moved" && P.sent === 0, [r, P.sent]); });
    await group("用戶先動手:最早", async () => { P.vis = "no_frame"; P.visMs = 500; setTimeout(() => P.user("down", { x: 400, y: 300 }), 200); r = await click(); ok("這一輪第一個動作、還在量位置時用戶點了 → 不按,停手", r.error === "user_moved" && P.got.length === 0, [r, on()]); });
    await group("用戶後動手", async () => {
      P.lost = true; setTimeout(() => P.user("down", { x: 400, y: 300 }), 700); r = await click(); ok("agent 那一下完全沒進去、用戶點了別處 → 不算成 agent 按到了", r.error === "user_moved", r);
      r = await click(); ok("…這一輪不再按", r.error === "user_moved" && P.got.length === 0, r);
      await turn(); P.lost = true; P.focus = 5; setTimeout(() => P.user("key", ""), 700); r = await enter(); ok("Enter 完全沒進去、用戶打了字 → 一樣", r.error === "user_moved", r);
      await turn(); P.swallow = true; setTimeout(() => P.user("down", { x: 400, y: 300 }), 700); r = await click(); ok("agent 那一下沒進去、用戶點了別處 → 不說做了,停手", r.error === "user_moved", r);
      await turn(); P.swallow = true; P.focus = 5; setTimeout(() => P.user("key", ""), 700); r = await enter(); ok("Enter 沒進去、用戶打了字 → 一樣", r.error === "user_moved", r);
      await turn(); setTimeout(() => P.user("down", { x: 400, y: 300 }), 0); await sleep(30); r = await click(); ok("對照:agent 動手前用戶點過 → 照做", r.ok === true, r);
    });

    // ── 晚到 ──
    await group("晚到", async () => {
      P.sent = 0; P.lateMs = 4000; r = await click(); const t0 = Date.now(); ok("沒到 → 回沒按到", r.error === "not_landed" && P.sent === 1, r);
      r = await click(); ok("可能還在路上 → 先不按第二下", r.error === "not_landed" && P.sent === 1, [r, P.sent]);
      await until(() => P.got.length === 1, 4000); ok("晚到的那一下落在守門還開著的時候", P.got[0].guard === true, [P.got, Date.now() - t0]);
      r = await click(); ok("到了 → 說剛才那下到了,不按第二下", r.error === "landed_late" && P.sent === 1, [r, P.sent]);
      P.lateMs = 0; r = await click(); ok("…看過之後照常", r.ok === true, r);
      await turn(); P.swallow = true; await click(); P.swallow = false; await sleep(2600); P.got = []; r = await click(); ok("過了時間還是沒到 → 可以再按", r.ok === true && P.got.length === 1, r);
      await turn(); P.swallow = true; await click(); P.user("down", { x: 400, y: 300 }); ok("沒按到之後用戶自己點:停手,守門留著", P.fetch === true); await sleep(100); r = await click(); ok("…這一輪不再按", r.error === "user_moved", r);
      ok("…時間到守門自己收", await until(() => !P.fetch, 4000));
    });

    await group("太晚才到", async () => {
      P.sent = 0; P.lateMs = 9000; r = await click(); const x = Date.now(); ok("一直沒到 → 回沒按到", r.error === "not_landed", r);
      await until(() => Date.now() - x > 3300, 5000); P.lateMs = 0; r = await click(); ok("過了時間再按一次 → 按得到", r.ok === true && P.got.length === 1 && P.sent === 2, [r, on()]);
      await sleep(9000 - (Date.now() - x)); ok("第一下這時才到 → 頁面收不到,前後只按一次", P.got.length === 1 && P.downs === 1, [on(), P.downs]);
      await turn(); P.sent = 0; P.lateMs = 9000; P.focus = 5; r = await enter(); ok("Enter 一樣:沒到", r.error === "not_landed", r); const y = Date.now(); await sleep(3300); P.lateMs = 0; r = await enter(); await sleep(9000 - (Date.now() - y)); ok("…第一下太晚才到 → 只送一次", r.ok === true && P.got.length === 1 && P.sent === 2, [r, on()]);
      await turn(); P.sent = 0; P.lateMs = 9000; await click(); const z = Date.now(); await sleep(3300); P.vis = "no_frame"; r = await click(); await sleep(9000 - (Date.now() - z)); ok("第二次改成不出畫面直接按 → 第一下太晚才到一樣收不到", r.ok === true && on() === "direct:More" && P.downs === 1, [r.error, on(), P.downs]);
      await turn(); P.lateMs = 2500; setTimeout(() => P.user("down", { x: 400, y: 300 }), 500); r = await click(); await sleep(2700); ok("還在路上時用戶動手了 → 那一下作廢,頁面收不到", r.error === "user_moved" && P.got.length === 0 && P.downs === 0, [r.error, on(), P.downs]);
      await turn(); P.lateMs = 6000; await click(); await sleep(5000); ok("沒有再按,太晚才到 → 頁面一樣收不到", P.got.length === 0 && P.downs === 0, [on(), P.downs]);
      P.down(7, { clientX: 50, clientY: 10 }); P.up(7, { clientX: 50, clientY: 10 }, "user"); ok("用戶之後點同一個地方:照常", on() === "user:More", on());
    });

    // ── 判完到按下去之間 ──
    const buy = () => { P.label[7] = "Buy"; };
    await group("按下去那一刻", async () => {
      P.atSend = buy; r = await click(); ok("送出時換掉了 → 頁面什麼都沒收到", r.error === "changed" && P.got.length === 0 && P.downs === 0, [r, on(), P.downs]); ok("…守門收掉", await until(() => !P.fetch, 500));
      await turn(); P.atSend = () => { P.covered = true; }; r = await click(); ok("送出時被蓋住 → 一樣,說被蓋住", r.error === "obscured" && P.got.length === 0 && P.downs === 0, [r, on(), P.downs]);
      await turn(); P.vis = "no_frame"; P.atSend = buy; r = await click(); ok("不出畫面,送出時換掉了 → 不按", r.error === "changed" && P.got.length === 0 && P.downs === 0, [r, on(), P.downs]);
      await turn(); P.focus = 5; P.atSend = () => { P.focus = 7; buy(); }; r = await enter(); ok("Enter 送出時焦點換了 → 頁面沒收到", r.error === "changed" && P.got.length === 0, [r, on()]);
      await turn(); P.focus = 8; P.atSend = () => { P.label[8] = "Buy"; }; r = await enter(); ok("Enter 送出時字換了 → 一樣", r.error === "changed" && P.got.length === 0, [r, on()]);
      await turn(); P.focus = 5; P.vis = "no_frame"; P.atSend = () => { P.focus = 7; buy(); }; r = await enter(); ok("不出畫面的 Enter,送出時焦點換了 → 不按", r.error === "changed" && P.got.length === 0, [r, on()]);
      await turn(); P.focus = 8; P.vis = "no_frame"; P.atSend = () => { P.label[8] = "Buy"; }; r = await enter(); ok("不出畫面的 Enter,送出時字換了 → 不按", r.error === "changed" && P.got.length === 0, [r, on()]);
      await turn(); r = await click(); ok("對照:沒變 → 照按", r.ok === true && on() === "mouse:More", [r, on()]);
    });
    await group("按下與放開之間", async () => {
      P.midMs = 1500; setTimeout(buy, 700); r = await click(); ok("按下的回應很慢 → 放開不等它,整下落在原來那顆", on() === "mouse:More", [r, on()]);
      await turn(); P.atDown = buy; r = await click(); ok("按下之後頁面自己換了字 → 後半不給,不說做了", r.error === "cut" && P.got.length === 0 && /do not say it was done/.test(r.message), [r, on()]);
      await turn(); P.atDown = () => { P.gone[7] = true; }; r = await click(); ok("按下之後那顆不見了 → 一樣", r.error === "cut" && P.got.length === 0, [r, on()]);
      await turn(); P.vis = "no_frame"; P.atDown = buy; r = await click(); ok("不出畫面:按下之後換了字 → 一樣", r.error === "cut" && P.got.length === 0, [r, on()]);
    });

    // ── 上面的字一直在變 ──
    await group("讀不到那顆", async () => { P.atSend = () => { P.broken = true; }; r = await click(); const n = P.downs; P.broken = false; ok("按下去那一刻讀不出那顆是什麼 → 頁面什麼都沒收到", r.error === "changed" && P.got.length === 0 && n === 0, [r, on(), n]); });
    await group("會跳的數字", async () => {
      P.label[7] = "BTC 64,231.5 +0.52%"; const s = await call("browser_snapshot", { tab: T }); ref = /\[(@e\d+)\]/.exec(s.untrusted_content)[1];
      P.slowMs = 300; let n = 0; const tick = setInterval(() => { P.label[7] = `BTC ${64000 + ++n * 7}.${n % 10} ${n % 2 ? "-" : "+"}0.${n}%`; }, 40); r = await click(); clearInterval(tick); ok("只有數字在跳 → 照按", r.ok === true && P.got.length === 1, [r, on()]);
      await turn(); P.label[7] = "Load 20 more"; await look(); P.slowMs = 300; setTimeout(() => { P.label[7] = "Buy 20 more"; }, 200); r = await click(); ok("數字以外的字變了 → 分級照樣重跑,不按", r.ok === false && P.got.length === 0, [r, on()]);
      await turn(); P.label[7] = "Load 20 more"; await look(); P.atSend = () => { P.label[7] = "Buy 20 more"; }; r = await click(); ok("…按下去那一刻也一樣", r.error === "changed" && P.got.length === 0, [r, on()]);
    });

    await group("名字只有數字", async () => {
      for (const [a, b] of [["2h", "4h"], ["+5%", "-5%"], ["25%", "100%"]]) { await turn(); P.label[7] = a; await look(); P.atSend = () => { P.label[7] = b; }; r = await click(); ok(`按下去那一刻 ${a} 變 ${b} → 不按`, r.error === "changed" && P.got.length === 0 && P.downs === 0, [r, on()]); }
      await turn(); P.label[7] = "2h"; await look(); r = await click(); ok("對照:沒變 → 照按", r.ok === true && P.got.length === 1, [r, on()]);
    });
    await group("名字只在提示裡", async () => {
      P.label[7] = ""; P.title = "Settings"; await look(); P.atSend = () => { P.title = "Details"; }; r = await click(); ok("按下去那一刻提示的字變了 → 不按", r.error === "changed" && P.got.length === 0 && P.downs === 0, [r, on()]);
      await turn(); P.label[7] = ""; P.title = "Settings"; await look(); r = await click(); ok("對照:沒變 → 照按", r.ok === true && P.got.length === 1, [r, on()]);
      await turn(); P.title = "Settings"; P.atSend = () => { P.title = ""; }; r = await click(); ok("有別的名字的,提示被拿掉不算變", r.ok === true && P.got.length === 1, [r, on()]);
    });

    // ── 跟 agent 看到的那份快照比 ──
    await group("看過之後", async () => {
      P.label[7] = "Details"; r = await click(); ok("看過之後字換了 → 不按,叫它重看", r.error === "changed" && P.got.length === 0, [r, on()]);
      r = await call("browser_fill", { tab: T, ref, text: "x" }); ok("…填字一樣", r.error === "changed", r);
      await look(); r = await click(); ok("…重看之後按得到", r.ok === true && P.got.length === 1, [r, on()]);
      await turn(); P.label[7] = "Load 20 more"; await look(); P.label[7] = "Load 35 more"; r = await click(); ok("只有數字變了 → 照按", r.ok === true && P.got.length === 1, [r, on()]);
      await turn(); P.swallow = true; P.atSend = () => { P.atSend = null; P.label[7] = "Details"; }; r = await click(); const first1 = r.error; P.swallow = false; await sleep(3300); r = await click(); ok("沒按到的回答裡沒有新的內容 → 換了字一樣要重看", first1 === "not_landed" && r.error === "changed" && P.got.length === 0, [first1, r, on()]);
      await turn(); P.hidden = true; r = await click(); ok("現在念不出名字 → 不按", r.error === "changed" && P.got.length === 0, [r, on()]);
      await turn(); P.hidden = true; P.slowMs = 400; setTimeout(() => { P.hidden = false; }, 200); r = await click(); ok("…要送之前念得出來、名字一樣 → 照按", r.ok === true && P.got.length === 1, [r, on()]);
      await turn(); P.rows = 80; r = await click(); ok("對照:很長的頁照按", r.ok === true, r); const far = () => call("browser_click", { tab: T, ref: "@e70" });
      r = await far(); ok("回答裡被截掉、沒給它看過的編號 → 叫它重看", r.error === "stale_ref", r); await look(); r = await far(); ok("…看過之後就認得", r.ok === false && r.error !== "stale_ref" && r.error !== "changed", r);
    });

    await group("開關狀態", async () => {
      P.pressedNow = true; await look(); P.pressedNow = false; r = await click(); ok("看過之後用戶自己關掉了 → 不按,叫它重看", r.error === "changed" && P.got.length === 0, [r, on()]);
      await look(); P.atDown = () => { P.pressedNow = !P.pressedNow; }; r = await click(); ok("…重看之後按得到", r.ok === true && P.got.length === 1 && P.pressedNow === true, [r, on()]);
      r = await click(); ok("agent 自己剛按過的,接著再按一次照做", r.ok === true && P.got.length === 2 && P.pressedNow === false, [r, on()]);
      await turn(); P.pressedNow = false; await look(); P.pressedNow = null; r = await click(); ok("沒按著跟沒有這個狀態是同一回事", r.ok === true, r);
    });
    if (!only || "物件樹的眼睛".includes(only)) {
      const wc = new View().webContents, Q = pages[pages.length - 1], page = require(path.join(B, "cdp")).createPage(wc); await page.attach(); Q.label[7] = "Trend Line 1";
      const tell = async () => { const seen = []; await page.named("(" + IP.treeEyes.toString() + ")()", IP.treeEye, seen); page.tell(seen); }, now = async () => page.since(7, await page.describe(7)), press = async () => page.click(7, await page.center(7, true), 0);
      await tell(); ok("眼睛:沒動過 → 一樣", (await now()) === "same"); Q.eye = true; ok("眼睛:用戶自己關掉了 → 變了", (await now()) === "changed"); await tell(); ok("…重看之後一樣", (await now()) === "same");
      Q.atDown = () => { Q.eye = !Q.eye; }; let c = await press(); ok("眼睛:agent 自己按過 → 認得", !c.error && Q.eye === false && (await now()) === "same", c); c = await press(); ok("…再按一次也認得", !c.error && Q.eye === true && (await now()) === "same", c);
      Q.eye = false; ok("…之後用戶自己又打開 → 變了", (await now()) === "changed"); await tell(); Q.atDown = null; await press(); ok("按了沒反應 → 要重看", (await now()) === "changed");
      await tell(); Q.vis = "no_frame"; Q.atDown = () => { Q.eye = !Q.eye; }; c = await page.click(7, await page.center(7, false), 0); ok("不出畫面直接按的一樣認得", !c.error && Q.eye === true && (await now()) === "same", c);
      Q.label[7] = "Trend Line 1b"; ok("眼睛:那一列換了別的線 → 變了", (await now()) === "changed");
    }

    // ── 用戶剛好按同一個 ──
    await group("一次一下", async () => {
      P.atSend = first(() => { P.down(7, AT); P.up(7, AT, "user"); P.label[7] = "Details"; }); r = await click(); ok("滑鼠:用戶先、agent 後 → 頁面只收到一下", on() === "user:More" && P.downs === 1 && r.error === "user_moved", [r, on(), P.downs]);
      await turn(); P.focus = 5; P.atSend = first(() => { P.key({ key: "Enter" }); P.focus = 7; }); r = await enter(); ok("Enter:用戶先、agent 後 → 頁面只收到一下", on() === "key:field" && r.error === "user_moved", [r, on()]);
      await turn(); let md = 0; P.atDown = () => { md++; }; P.atSend = first(() => P.down(7, AT)); r = await click(); P.atDown = null; ok("滑鼠:兩下疊在一起 → 只收到一下按下", P.downs === 1 && md === 1 && P.ups === 1 && on() === "mouse:More", [r, on(), P.downs]);
      P.label[7] = "Details"; P.up(7, AT, "user"); ok("…多出來的那一組放開也不給", on() === "mouse:More", on());
      await sleep(20); P.down(7, AT); P.up(7, AT, "user"); ok("…用戶之後點同一個地方:照常", on() === "mouse:More,user:Details", on());
      await turn(); P.atSend = () => { P.atSend = null; P.down(7, AT); P.up(7, AT, "user"); }; r = await click(); ok("外殼沒看到用戶那一下,頁面看到兩下 → 一樣停手", r.error === "user_moved" && P.got.length === 1, [r, on()]);
      for (const n of ["還沒做下一件事", "做了下一件事"]) {
        await turn(); let at; P.atSend = () => { P.atSend = null; at = performance.now(); }; await click(); if (n === "做了下一件事") await click(); const c = P.got.length, old = Object.assign({ timeStamp: at }, AT);
        P.down(7, old); P.up(7, old, "user"); ok(n + ":同一刻送出、慢到的第二下 → 不給頁面", P.got.length === c && P.downs === c, [on(), P.downs]);
        await sleep(20); P.down(7, AT); P.up(7, AT, "user"); ok("…之後點的照常", P.got.length === c + 1, on());
      }
    });

    // ── 守門的時間 ──
    await group("守門", async () => {
      await sleep(1600); await click(); await sleep(1600); P.user("down", { x: 400, y: 300 }); ok("用戶接手 → 守門收掉", await until(() => !P.fetch, 300));
      await turn(false); r = await click(); const t0 = Date.now(); ok("下一句馬上再按 → 守門開著", r.ok === true && P.fetch === true, r);
      let min = 9e9; while (Date.now() - t0 < 2000) { if (!P.fetch) { min = Date.now() - t0; break; } await sleep(20); } ok("…整段時間都開著", min === 9e9, min);
      await turn(); P.moveMs = 3500; r = await click(); ok("滑過去就超過 3 秒 → 按下去那一刻守門還開著", r.ok === true && P.got.length === 1 && P.got[0].guard === true, [r, P.got]);
    });

    // ── 收尾 ──
    await group("收尾", async () => {
      await click(); P.ran = []; await turn(false); await sleep(60); ok("回合結束:焦點放掉、滑鼠移開", P.ran.includes("dropFocus") && P.ran.includes("away"), P.ran);
      await turn(); await click(); P.label[7] = "Delete"; await look(); r = await click(); ok("請他自己按", r.error === "needs_user", r); P.ran = []; P.user("down", { x: 50, y: 10 }); await turn(false); await sleep(60); ok("…他動手了,回合結束:不碰他的焦點與滑鼠", !P.ran.includes("dropFocus") && !P.ran.includes("away"), P.ran);
      await turn(); await click(); await sleep(700); P.user("move", { x: 600, y: 500 }); P.ran = []; await turn(false); await sleep(60); ok("用戶自己移過滑鼠 → 滑鼠不動", !P.ran.includes("away"), P.ran);
      await turn(); P.focus = 5; P.ran = []; r = await call("browser_press", { tab: T, key: "ArrowDown" }); ok("按方向鍵:框收掉,焦點不放(還要接著按)", r.ok === true && P.ran.includes("mark:unframe") && !P.ran.includes("dropFocus"), [r, P.ran]);
    });
    await group("等的時候留什麼", async () => {
      P.swallow = true; await click(); P.user("down", { x: 313, y: 277 }); P.user("key", "7"); P.user("key", "Enter"); const k2 = JSON.stringify(P.win.__blaveSeen, (k, v) => (["el", "doc", "id", "from", "until", "till"].includes(k) ? undefined : v));
      ok("等自己那一下的期間:只記「有別人的輸入」,沒有位置、鍵名、次數", /"other":true/.test(k2) && !/313|277|"7"|Enter|"n":/.test(k2), k2);
    });
    await group("後來變成框架", async () => {
      P.atSend = () => { P.frameAt = true; P.swallow = true; }; r = await click(); ok("沒收到、那個位置後來是內嵌框架 → 說可能按到別的東西", r.error === "not_landed" && /inside that frame/.test(r.message), r);
      await turn(); P.focus = 5; P.els[3] = { b: 3, tagName: "IFRAME" }; P.atSend = () => { P.focus = 3; P.swallow = true; }; r = await enter(); ok("Enter 一樣(游標進了框架)", r.error === "not_landed" && /inside that frame/.test(r.message), r);
      await turn(); P.swallow = true; r = await click(); ok("對照:沒有框架 → 平常那一句", r.error === "not_landed" && !/frame/.test(r.message), r);
    });
    await group("內嵌框架", async () => { P.frameAt = true; P.swallow = true; r = await click(); ok("那個位置是內嵌框架:外層聽不到,照舊", r.ok === true, r); });

    // ── agent 自己開的分頁 ──
    if (!only || "agent 分頁".includes(only)) {
      await turn(); const o = await call("browser_open", { url: "https://docs.example.org/a" }), t = Br._tabs.byAlias(o.tab), Q = pages[pages.length - 1]; await until(() => t.status === "ready", 3000); Br.expand(t.id, BOX);
      const rf = /\[(@e\d+)\]/.exec((await call("browser_snapshot", { tab: o.tab })).untrusted_content)[1], go = () => call("browser_click", { tab: o.tab, ref: rf }), lookQ = () => call("browser_snapshot", { tab: o.tab });
      r = await go(); ok("agent 分頁:照平常按得到", r.ok === true && Q.got.length === 1, r);
      Q.href = "https://docs.example.org/b"; Q.slowMs = 400; setTimeout(() => { Q.label[7] = "Details"; }, 200); r = await go(); ok("agent 分頁:連結的字變了、去處沒變 → 照按", r.ok === true && Q.got.length === 2, r);
      Q.slowMs = 0; Q.label[7] = "Newest"; r = await go(); ok("agent 分頁:看過之後連結的字變了、去處沒變 → 照按", r.ok === true && Q.got.length === 3, r); Q.got.length = 2; Q.slowMs = 400;
      setTimeout(() => { Q.href = "https://docs.example.org/c"; }, 200); r = await go(); ok("…去處變了 → 不按", r.error === "changed" && Q.got.length === 2, r);
      Q.atSend = () => { Q.href = "https://docs.example.org/d"; }; r = await go(); ok("…按下去那一刻去處變了 → 不按", r.error === "changed" && Q.got.length === 2, r); Q.atSend = null; Q.href = ""; Q.got.length = 1; Q.label[7] = "More"; await lookQ();
      Q.slowMs = 500; setTimeout(() => { Q.label[7] = "Buy"; }, 200); r = await go(); ok("agent 分頁:頁面變了 → 不按", r.ok === false && Q.got.length === 1, r);
      Q.label[7] = "More"; t.userTyped = false; setTimeout(() => Q.user("key", ""), 200); r = await go(); ok("agent 分頁:等的時候用戶打了字 → 不按,記得他打過字", r.error === "user_in_control" && t.userTyped === true && Q.got.length === 1, [r, t.userTyped]); await turn(); Br.expand(t.id, BOX); Br.handback(t.id);
      setTimeout(() => Q.user("down", { x: 400, y: 300 }), 200); r = await go(); ok("agent 分頁:等的時候用戶點了 → 算他接手,不按", r.error === "user_in_control" && Q.got.length === 1, r);
      await turn(); Br.expand(t.id, BOX); Br.handback(t.id); Q.slowMs = 0; Q.wc.navigationHistory = { canGoBack: () => true, goBack() {} }; r = await call("browser_back", { tab: o.tab }); ok("agent 分頁:回上一頁 → 守門開著", r.ok === true && Q.fetch === true, r); ok("…時間到守門自己收", await until(() => !Q.fetch, 4000));
    }
    BT.end(Br);

    // ── 送進頁面的那幾個函式 ──
    if (!only || "頁面函式".includes(only)) {
      const el = (o) => { const e = Object.assign({ tagName: "BUTTON", isConnected: true, blurred: 0, sent: [], isContentEditable: false, attrs: {}, matches: (s) => (s === ":disabled" ? !!e.off : /button/.test(s)), contains: (x) => x === e || (e.kids || []).includes(x), closest: (s) => (e.inside && s.includes(e.inside) ? {} : null), getAttribute: (k) => e.attrs[k] || null, getBoundingClientRect: () => ({ x: 0, y: 0, width: 10, height: 10 }), blur() { e.blurred++; }, dispatchEvent(v) { e.sent.push(v.type); if (e.onev) e.onev(v.type); }, click() { e.sent.push("click"); } }, o); return e; };
      const page = (fn, me, w, active, a) => { class Ev { constructor(t) { this.type = t; } } w.top = w.window = w; w.addEventListener = () => {}; return new Function("window", "document", "PointerEvent", "MouseEvent", "me", "args", "return (" + fn.toString().split(IP.describe.toString()).join("function describe(){return { tag: 'button', text: this.text || '' }}") + ").apply(me, args)")(w, { activeElement: active, body: {}, documentElement: {} }, Ev, Ev, me, [a]); };
      const A1 = { id: "1", until: Date.now() + 9e5 }; let e = el(); page(IP.pressDirect, e, {}, null, A1); ok("直接按:一次完整的點擊", e.sent.join() === "pointerdown,mousedown,pointerup,mouseup,click", e.sent);
      e = el({ onev: (t) => { if (t === "mousedown") e.isConnected = false; } }); ok("按下的瞬間被換掉 → 不再送 click", page(IP.pressDirect, e, {}, null, A1) === "cut" && e.sent.join() === "pointerdown,mousedown", e.sent);
      e = el({ text: "More", onev: (t) => { if (t === "mousedown") e.text = "Buy"; } }); ok("按下之後換了字 → 放開與 click 都不送", page(IP.pressDirect, e, {}, null, A1) === "cut" && e.sent.join() === "pointerdown,mousedown", e.sent);
      e = el({ onev: (t) => { if (t === "mouseup") e.isConnected = false; } }); page(IP.pressDirect, e, {}, null, A1); ok("放開的瞬間被換掉 → 一樣不送 click", !e.sent.includes("click") && e.sent.length === 4, e.sent);
      e = el({ off: true }); ok("停用的(含整組停用)→ 什麼都不送", page(IP.pressDirect, e, {}, null, A1) === false && e.sent.length === 0, e.sent);
      e = el(); ok("過期才輪到 → 什麼都不送", page(IP.pressDirect, e, {}, null, { id: "1", until: Date.now() - 1 }) === "changed" && e.sent.length === 0, e.sent);
      const drop = (hit, act) => { page(IP.dropFocus, null, { __blaveHit: hit }, act); return act.blurred; };
      e = el(); ok("放焦點:agent 剛按的那顆", drop(e, e) === 1);
      ok("放焦點:別的元素不動", drop(el(), el()) === 0 && drop(null, el()) === 0);
      e = el({ tagName: "DIV", inside: '[role="textbox"]' }); ok("放焦點:自製的輸入框、選單裡的不動", drop(e, e) === 0 && (e = el({ inside: '[role="menu"]' }), drop(e, e) === 0));
      const kid = el(); ok("放焦點:大容器有焦點、agent 按的是裡面某一顆 → 不動", drop(kid, el({ tagName: "DIV", kids: [kid], matches: () => false })) === 0);
      const A = { tag: "button", text: "More", path: [["n:a"]] }, T2 = (t, k) => ({ tag: "button", [k || "text"]: t, path: [["n:a"]] });
      ok("數字就是名字的(不到三個字)→ 連數字與正負號一起比", [["2h", "4h"], ["1M", "3M"], ["+5%", "-5%"], ["+1", "-1"], ["5x", "10x"], ["第1頁", "第2頁"]].every(([a, b]) => !gate.sameFace(T2(a), T2(b)) && gate.sameFace(T2(a), T2(a))));
      ok("只有提示的字時,要按之前那次連它一起比", IP.face(T2("a", "title"), true) !== IP.face(T2("b", "title"), true) && IP.face(Object.assign({ title: "a" }, A), true) === IP.face(A, true)); ok("是不是同一個:字、去處、種類變了都算換;title 不算", gate.sameFace(A, Object.assign({ title: "x" }, A)) && !gate.sameFace(A, Object.assign({}, A, { text: "Next" })) && !gate.sameFace(A, Object.assign({}, A, { href: "/x" })) && !gate.sameFace(A, Object.assign({}, A, { isSubmit: true })) && !gate.sameFace(A, null));
      ok("…數字在跳不算換;多了一段字算", gate.sameFace(Object.assign({}, A, { text: "BTC 1,234.5" }), Object.assign({}, A, { text: "BTC -987" })) && !gate.sameFace(Object.assign({}, A, { text: "20" }), Object.assign({}, A, { text: "Buy 20" })));
      ok("…換了唸的名字、字沒換也算", !gate.sameFace(Object.assign({ ariaLabel: "a" }, A), Object.assign({ ariaLabel: "b" }, A)) && !gate.sameFace(Object.assign({ ariaLabel: "a" }, A), Object.assign({ ariaLabel: "a" }, A, { text: "Next" })));
      // 頁面那一側留什麼
      const F = new Page(new EventEmitter()), kept = () => JSON.stringify(F.win.__blaveSeen || null, (k, v) => (k === "from" || k === "until" || k === "till" ? 0 : v)); F.boot = P.boot;
      const boot = () => { const b = F.boot.replace(IP.watchEdits.toString(), "function(){}"); F.js("(function(){" + b + "})()"); };
      F.load(false); boot(); ok("內嵌框架裡不裝", F.ls.length === 0 && !F.win.__blaveSeen, F.ls.length);
      F.load(true); boot(); const was = kept(); for (const k of ["p", "1", "Backspace", "Enter"]) F.user("key", k); for (const x of [111, 222, 333]) F.user("down", { x, y: 77 }); F.user("move", { x: 444, y: 88 });
      ok("平常用戶按鍵、點、移滑鼠:什麼都不留", F.ls.length > 0 && kept() === was, kept());
    }
  } catch (e) { ok("沒有例外", false, String((e && e.stack) || e)); }
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
