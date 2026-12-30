// 一個分頁的 CDP 操作(webContents.debugger,行程內、逐分頁;**沒有** remote-debugging port)。
// 契約:.claude/output/specs/desktop-browser-agent-tools-2026-09-26.md §2.4。語意照 agent-browser(snapshot + ref)。
// 分級不在這裡判:這裡只負責「讀出節點描述」與「真的去做」,index.js 在兩者之間呼叫 gate.js。
"use strict";
const IP = require("./inpage");

/* 編輯器真貼上的剪貼簿紀律(稽核 A-P1-1 / A-P2-3):
   - 剪貼簿是全域的,工具呼叫沒有互斥——兩個 fill 並行會互踩(實證:用戶剪貼簿最後留的是策略碼)。
     module 層一條 promise chain 把「存 → 寫 → paste → 還原」整段序列化(只鎖編輯器分支)。
   - 只還純文字會把用戶剪貼簿裡的圖片清掉:存/還走完整格式(text / html / rtf / image)。 */
let pasteChain = Promise.resolve();
/* 這條 runtime 的 electron.clipboard 是**非同步 Web Clipboard 形狀**(實測:readText/writeText
   回 Promise、read() 給 ClipboardItem[]、write 只收 ClipboardItem[];readImage/readHTML/readRTF
   都不存在,而 write(read() 的 items) 會吊死——整包回寫不可行)。所以:
   - 一律 await(同步版 API 在別的版本照樣被 await 包住,兩種形狀都對)
   - 只有文字救得回;readText 得空(可能真的空,也可能是圖片)→ **不 clear、不還原**(A 案,
     Wei 溝通版):clear 會把 API 讀不到但還在的內容清掉,不動最保險;代價=剪貼簿留著剛貼的文字
   - classic 形狀(有 readImage 的版本)仍完整格式存/還,圖片救得回 */
async function clipboardSnapshot(clipboard) {
  const snap = {};
  try { snap.text = await clipboard.readText(); } catch (_) { /* 平台差異 */ }
  try { if (clipboard.readHTML) snap.html = await clipboard.readHTML(); } catch (_) { /* 同上 */ }
  try { if (clipboard.readRTF) snap.rtf = await clipboard.readRTF(); } catch (_) { /* 同上 */ }
  try { if (clipboard.readImage) { const im = await clipboard.readImage(); if (im && !im.isEmpty()) snap.image = im; } } catch (_) { /* 同上 */ }
  return snap;
}
async function clipboardRestore(clipboard, snap) {
  try {
    if (snap.image || snap.html || snap.rtf) { await clipboard.write({ text: snap.text || "", html: snap.html, rtf: snap.rtf, image: snap.image }); return; }
    if (typeof snap.text === "string" && snap.text) await clipboard.writeText(snap.text);
    // 讀到空:不 clear、不還原(見上)
  } catch (_) { /* 還原失敗只影響剪貼簿 */ }
}

const KEEP_ROLES = new Set([
  "link", "button", "textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "tab", "menuitem", "menuitemcheckbox",
  "menuitemradio", "option", "slider", "spinbutton", "listbox", "heading", "listitem", "img", "image", "navigation", "main",
  "search", "form", "dialog", "alertdialog", "tablist", "menu", "table", "row", "cell", "columnheader", "rowheader", "article",
  "PopUpButton", "DisclosureTriangle",
  // browser_capture 的目標:圖表常包在 <figure>(多半沒有名字)或是一張 <canvas>(AX role 就叫 Canvas)
  "figure", "Canvas",
]);
const INTERACTIVE = new Set(["link", "button", "textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "tab", "menuitem",
  "menuitemcheckbox", "menuitemradio", "option", "slider", "spinbutton", "listbox", "PopUpButton", "DisclosureTriangle"]);
const VALUE_ROLES = new Set(["textbox", "searchbox", "combobox", "spinbutton", "slider"]);
const MAX_NODES = 400, MAX_CHARS = 15000;
const WORLD = "blave";   // isolated world 的名字:run() 與新文件腳本(watchEdits)共用
const KEYS = {
  Enter: { key: "Enter", code: "Enter", vk: 13, text: "\r" }, Tab: { key: "Tab", code: "Tab", vk: 9 }, Escape: { key: "Escape", code: "Escape", vk: 27 },
  ArrowUp: { key: "ArrowUp", code: "ArrowUp", vk: 38 }, ArrowDown: { key: "ArrowDown", code: "ArrowDown", vk: 40 },
  ArrowLeft: { key: "ArrowLeft", code: "ArrowLeft", vk: 37 }, ArrowRight: { key: "ArrowRight", code: "ArrowRight", vk: 39 },
  PageUp: { key: "PageUp", code: "PageUp", vk: 33 }, PageDown: { key: "PageDown", code: "PageDown", vk: 34 },
  Home: { key: "Home", code: "Home", vk: 36 }, End: { key: "End", code: "End", vk: 35 },
};
const modsOk = (key, mods, platform) => (platform === "darwin" ? key === "ArrowUp" && mods === 4 : key === "Home" && mods === 2);
const q = (s) => JSON.stringify(String(s).replace(/\s+/g, " ").trim().slice(0, 100));

function createPage(wc) {
  const dbg = wc.debugger;
  // ref 在同一份文件裡是穩定的:同一個節點每次 snapshot 都拿同一個 @eN,新節點才發新號。這樣動作回傳的新 snapshot
  // 不會讓 agent 手上的舊 ref 默默指到別的元素(那是最危險的錯:以為點「下一頁」,點到的是「送出」)。
  // 節點被移除 → describe 失敗 → stale_ref;主 frame 導覽 → 全部作廢、從 @e1 重來。
  let refs = new Map();           // "@eN" → backendDOMNodeId
  let idOf = new Map();           // backendDOMNodeId → "@eN"
  let told = new Map();           // backendDOMNodeId → 交給 agent 的那份快照上,它叫什麼
  // 每個 CDP 指令都有逾時:頁面卡住(無限迴圈、導覽停在半路)時,工具要回錯誤,不能讓 agent 的呼叫永遠掛著
  const send = (m, p, ms) => new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("cdp timeout: " + m)), ms || 10000);
    dbg.sendCommand(m, p || {}).then((r) => { clearTimeout(timer); resolve(r); }, (e) => { clearTimeout(timer); reject(e); });
  });

  async function attach() {
    if (wc.isDestroyed()) throw new Error("page closed");   // 銷毀途中 dbg.attach 會 CHECK 失敗(SIGTRAP),不是丟例外
    if (!dbg.isAttached()) dbg.attach("1.3");
    await send("DOM.enable"); await send("Page.enable"); await send("Runtime.enable"); await send("Accessibility.enable");
    // 用戶改過欄位的紀錄(inpage.watchEdits)要從文件一開始就聽:裝在同名的 isolated world(worldName 同 world() 的,
    // 同一個 frame 同名就是同一個 world),之後 run() / describe 讀得到它留的記號
    try { await send("Page.addScriptToEvaluateOnNewDocument", { source: "(" + IP.watchEdits.toString() + ")();(" + IP.input.toString() + ")()", worldName: WORLD }); } catch (_) { /* 舊版沒有:退回只認鍵盤 */ }
    try { mainFrameId = (await send("Page.getFrameTree")).frameTree.frame.id; } catch (_) { /* 等 frameNavigated */ }
  }
  function detach() { if (guardTimer) clearTimeout(guardTimer); guardTimer = null; decide = null; guardOn = false; try { if (dbg.isAttached()) dbg.detach(); } catch (_) { /* 已經分離 */ } }
  function invalidate() { refs = new Map(); idOf = new Map(); told = new Map(); }

  // isolated world 的 context 快取到主 frame 導覽為止(每次都 createIsolatedWorld 會一直長新的 world)
  let ctxCache = null;
  // 導覽守門(spec §3.2 第 6 條的主力):agent 動作後的窗口內,文件請求先停在 Fetch 這一關,decide() 說不行就以 Aborted 取消。
  // 不用 webRequest 取消:那會變成 ERR_BLOCKED_BY_CLIENT 並提交一張錯誤頁,原本那一頁(用戶填到一半的表單)就沒了;
  // Aborted 的導覽不提交任何東西,頁面原封不動。
  let guardOn = false, guardTimer = null, decide = null, mainFrameId = null;
  async function disarm() {
    if (guardTimer) clearTimeout(guardTimer);
    guardTimer = null; decide = null;
    if (guardOn) { guardOn = false; try { await send("Fetch.disable"); } catch (_) { /* 已分離 */ } }
  }
  async function guard(ms, fn) {
    decide = fn;
    if (guardTimer) clearTimeout(guardTimer);
    guardTimer = setTimeout(() => { disarm(); }, ms);
    if (!guardOn) { guardOn = true; await send("Fetch.enable", { patterns: [{ urlPattern: "*", resourceType: "Document", requestStage: "Request" }] }); }
  }
  /** 守門還開著就把窗口從現在重算(動作本身可能就花掉好幾秒:游標滑過去、逐字打);已經收掉的不重開 */
  function guardFor(ms) { if (!decide || !guardTimer) return; clearTimeout(guardTimer); guardTimer = setTimeout(() => { disarm(); }, ms); }
  async function onPaused(p) {
    let ok = true;
    try {
      if (decide) {
        // 不在這裡問 Page.getFrameTree:導覽停在 Fetch 時它會卡住,守門窗口過了請求就被放行(實測)
        const main = !mainFrameId || mainFrameId === p.frameId;
        ok = decide({ url: p.request.url, method: p.request.method, main, hasPostData: !!p.request.hasPostData });
      }
    } catch (_) { ok = false; }
    try {
      if (ok) await send("Fetch.continueRequest", { requestId: p.requestId });
      else await send("Fetch.failRequest", { requestId: p.requestId, errorReason: "Aborted" });
    } catch (_) { /* 請求已經不在了 */ }
  }
  dbg.on("message", (_e, method, params) => {
    if (method === "Fetch.requestPaused") { onPaused(params); return; }
    if (method === "Page.frameNavigated" && params && params.frame && !params.frame.parentId) { ctxCache = null; invalidate(); mainFrameId = params.frame.id; }
    else if (method === "Runtime.executionContextsCleared") ctxCache = null;
  });
  async function world() {
    if (ctxCache) return ctxCache;
    const tree = await send("Page.getFrameTree");
    const w = await send("Page.createIsolatedWorld", { frameId: tree.frameTree.frame.id, worldName: WORLD, grantUniveralAccess: false });
    ctxCache = w.executionContextId;
    return ctxCache;
  }
  /** 在 isolated world 跑一個 inpage 函式(以值回傳)。 */
  async function run(fn, args) {
    const ctx = await world();
    const expr = "(" + fn.toString() + ").apply(null, " + JSON.stringify(args || []) + ")";
    let r;
    try { r = await send("Runtime.evaluate", { expression: expr, contextId: ctx, returnByValue: true, awaitPromise: true, timeout: 8000 }); }
    catch (e) { ctxCache = null; r = await send("Runtime.evaluate", { expression: expr, contextId: await world(), returnByValue: true, awaitPromise: true, timeout: 8000 }); }
    if (r.exceptionDetails) throw new Error("page script failed");
    return r.result.value;
  }
  /** 在頁面自己的世界跑一段(只有 tvgate.js BROKER 用:它問的狀態只在那一邊有)。拿回來的只當狀態字用 */
  async function runMain(expression) {
    const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true, timeout: 3000 }, 4000);
    if (r.exceptionDetails) throw new Error("page script failed");
    return r.result.value;
  }
  /** 讀樹讀不到名字的元件補上代號:items = 在 isolated world 跑、回元素陣列的運算式;label(this) 回那一行的字;seen = 同一份快照的名字清單,接在後面 */
  async function named(items, label, seen) {
    const r = await send("Runtime.evaluate", { expression: items, contextId: await world() });
    if (!r.result || !r.result.objectId) return [];
    const out = [];
    try {
      const { result } = await send("Runtime.getProperties", { objectId: r.result.objectId, ownProperties: true });
      for (const p of result) {
        if (!/^\d+$/.test(p.name) || !p.value || !p.value.objectId || out.length >= 80) continue;
        const b = (await send("DOM.describeNode", { objectId: p.value.objectId })).node.backendNodeId;
        const name = await callOn(b, label);
        out.push("- " + name + " [" + refOf(b) + "]"); if (seen) seen.push({ b, name, label, end: 0 });
      }
    } finally { send("Runtime.releaseObject", { objectId: r.result.objectId }).catch(() => {}); }
    return out;
  }
  const refOf = (b) => { let r = idOf.get(b); if (!r) { r = "@e" + (refs.size + 1); refs.set(r, b); idOf.set(b, r); } return r; };
  async function objectFor(backendNodeId) {
    const ctx = await world();
    const r = await send("DOM.resolveNode", { backendNodeId, executionContextId: ctx });
    return r.object.objectId;
  }
  async function callOn(backendNodeId, fn, args) {
    const objectId = await objectFor(backendNodeId);
    try {
      const r = await send("Runtime.callFunctionOn", { functionDeclaration: fn.toString(), objectId, arguments: (args || []).map((v) => ({ value: v })), returnByValue: true });
      if (r.exceptionDetails) throw new Error("page script failed");
      return r.result.value;
    } finally { send("Runtime.releaseObject", { objectId }).catch(() => {}); }
  }
  const node = (ref) => { const b = refs.get(String(ref || "")); return b === undefined ? null : b; };
  const describe = (b) => callOn(b, IP.describe);
  /** describe 加上快照用的那個名字(ax),分級用這一個:圖片的 alt、aria-labelledby、::before 的字頁內讀不到。
      at = 要點下去的位置(cdp.js center 回的):連會一起按到的那兩顆也帶回來(inner、outer) */
  async function judged(b, at) {
    const d = await describe(b);
    const r = await send("Accessibility.getPartialAXTree", { backendNodeId: b, fetchRelatives: false });
    const n = ((r && r.nodes) || []).find((x) => x.backendDOMNodeId === b);
    d.ax = n && !n.ignored && n.name ? String(n.name.value || "").replace(/\s+/g, " ").trim().slice(0, 120) : "";
    if (at) {
      d.inner = at.direct ? null : await near(b, "inner", at.x, at.y);   // 不送滑鼠、直接對那顆觸發的,按不到裡面那顆
      d.outer = await near(b, "outer", 0, 0);
    }
    return d;
  }
  /** 點下去會一起按到、或其實按到的那一顆(inpage.js near)。沒有回 null */
  async function near(b, which, x, y) {
    const objectId = await objectFor(b); let hit = null;
    try {
      const r = await send("Runtime.callFunctionOn", {
        functionDeclaration: IP.near.toString(), objectId, arguments: [{ value: which }, { value: x }, { value: y }],
      });
      if (r.exceptionDetails) throw new Error("page script failed");
      hit = r.result && r.result.objectId; if (!hit) return null;
      return await judged((await send("DOM.describeNode", { objectId: hit })).node.backendNodeId);
    } finally { for (const x of [objectId, hit]) if (x) send("Runtime.releaseObject", { objectId: x }).catch(() => {}); }
  }
  /** 這份快照(前 max 個字)交給 agent 了:記下每個編號當時的名字。樹裡沒名字的,留著 named 給過的那一個 */
  const tell = (seen, max) => { for (const e of seen || []) if ((max === undefined || e.end <= max) && (e.name || !(told.get(e.b) || {}).label)) told.set(e.b, e); };
  /** 勾著、按著的狀態(都沒有 = "") */
  const onOf = (n) => (n.properties || []).filter((p) => /^(checked|pressed)$/.test(p.name)).map((p) => [p.name, String(p.value && p.value.value)]).filter((x) => x[1] !== "false").join();
  /** agent 自己按過那顆眼睛:照它看到的反過來記(動作後的回答裡沒有這一列,不記的話下一次會擋到它自己) */
  const turned = (b) => { const w = told.get(b); if (w && w.label) told.set(b, Object.assign({}, w, { name: String(w.name).replace(/ (hidden|shown)$/, (x) => (x === " shown" ? " hidden" : " shown")) })); };
  /** agent 看到的名字與開關狀態跟現在一不一樣(d = 剛讀的 describe)。"same" | "changed" | "hidden" 現在念不出來 | null 沒給它看過。去處沒變的連結不比字 */
  async function since(b, d) {
    const w = told.get(b); if (!w) return null;
    if (w.label) { const nm = (s) => { const m = /^(.*?)( hidden| shown)?$/s.exec(String(s)); return IP.bare(m[1]) + (m[2] || ""); }; return nm(await callOn(b, w.label)) === nm(w.name) ? "same" : "changed"; }
    if (w.url && IP.realLink(d) && d.href === w.url) return "same";
    const n = ((await send("Accessibility.getPartialAXTree", { backendNodeId: b, fetchRelatives: false })).nodes || []).find((x) => x.backendDOMNodeId === b);
    if (!n) return null;
    if (n.ignored) return "hidden";
    return IP.bare(n.name && n.name.value) === IP.bare(w.name) && onOf(n) === w.on ? "same" : "changed";
  }

  /** 無障礙樹 → 縮排文字 + ref。seen = 每個編號的名字與它在 text 裡寫到第幾個字(交給 agent 之後由 tell 記下)。sensitive(d) 判定為敏感的欄位,value 顯示為空。 */
  async function snapshot(opts, sensitive) {
    const { nodes } = await send("Accessibility.getFullAXTree");
    const byId = new Map(nodes.map((n) => [n.nodeId, n]));
    let rootId = nodes.length ? nodes[0].nodeId : null;
    if (opts.scope) {
      const b = node(opts.scope); if (b === null) return { error: "stale_ref" };
      const n = nodes.find((x) => x.backendDOMNodeId === b); if (!n) return { error: "stale_ref" };
      rootId = n.nodeId;
    }
    let shown = 0;
    const lines = [], seen = []; let chars = 0, count = 0, truncated = false, valueChecks = 0;
    async function walk(id, depth) {
      if (truncated) return;
      const n = byId.get(id); if (!n) return;
      const role = n.role && n.role.value, name = (n.name && n.name.value) || "";
      let d = depth;
      const keep = !n.ignored && KEEP_ROLES.has(role) && (!opts.interactive_only || INTERACTIVE.has(role)) && (role !== "listitem" || name) && (role !== "img" && role !== "image" || name);
      if (keep && n.backendDOMNodeId !== undefined) {
        if (count >= MAX_NODES || chars >= MAX_CHARS) { truncated = true; return; }
        const r = refOf(n.backendDOMNodeId);
        shown++;
        let line = "  ".repeat(depth) + "- " + role + (name ? " " + q(name) : "") + " [" + r + "]";
        const props = {}; for (const p of n.properties || []) props[p.name] = p.value && p.value.value;
        if (role === "heading" && props.level) line += " level=" + props.level;
        if (props.checked !== undefined && props.checked !== "false" && props.checked !== false) line += " checked";
        if (props.pressed !== undefined && props.pressed !== "false" && props.pressed !== false) line += " pressed";
        if (props.expanded !== undefined) line += props.expanded ? " expanded" : " collapsed";
        if (props.disabled) line += " disabled";
        if (VALUE_ROLES.has(role)) {
          let v = n.value && n.value.value !== undefined ? String(n.value.value) : "";
          if (v && valueChecks < 60) { valueChecks++; try { if (sensitive(await describe(n.backendDOMNodeId))) v = ""; } catch (_) { v = ""; } }
          else if (v) v = "";
          line += " value=" + q(v);
        }
        if (role === "link" && props.url) line += " url=" + q(String(props.url).slice(0, 200));
        seen.push({ b: n.backendDOMNodeId, name, on: onOf(n), url: role === "link" && props.url ? String(props.url).slice(0, 2000) : "", end: chars + line.length });
        lines.push(line); chars += line.length + 1; count++; d = depth + 1;
      }
      for (const c of n.childIds || []) await walk(c, d);
    }
    if (rootId !== null) await walk(rootId, 0);
    return { text: lines.join("\n"), refs: shown, truncated, seen };
  }

  /** 元素中心點 + 命中檢查(落點必須是目標或其子孫——擋透明覆蓋層把點擊導到別的鈕)。
      onScreen = false(分頁停在視窗外):Chromium 對視窗外的 view 不做命中測試、也不收滑鼠事件(實測 Electron 44),
      所以改成直接對目標元素 click()——點的就是 agent 指定的那個元素,覆蓋層導不走它,命中檢查在這條路上沒有意義。 */
  /** 命中檢查:(x,y) 上最上層的元素是目標本身、它的子孫,或對應的 label。 */
  async function hitOk(b, x, y) {
    const hit = await send("DOM.getNodeForLocation", { x, y, includeUserAgentShadowDOM: false, ignorePointerEventsNone: false }).catch(() => null);
    if (!hit) return false;
    if (hit.backendNodeId === b) return true;
    let hitObj, tgtObj;
    try {
      hitObj = await objectFor(hit.backendNodeId); tgtObj = await objectFor(b);
      const r = await send("Runtime.callFunctionOn", { functionDeclaration: "function(h){return this===h||this.contains(h)||this.control===h||h.control===this||(!!h.closest&&h.closest('label')!==null&&h.closest('label').control===this)}", objectId: tgtObj, arguments: [{ objectId: hitObj }], returnByValue: true });
      if (r.result.value) return true;
      // 命中的是 ::before 這類偽元素時,contains 比不出來:換頁面自己的命中測試(它回的是偽元素所屬的那個元素)
      const nd = await send("DOM.describeNode", { objectId: hitObj });
      if (!nd.node.pseudoType) return false;
      return !!(await callOn(b, function (x, y) { const h = document.elementFromPoint(x, y); return !!h && (this === h || this.contains(h)); }, [x, y]));
    } catch (_) { return false; } finally {
      if (hitObj) send("Runtime.releaseObject", { objectId: hitObj }).catch(() => {}); if (tgtObj) send("Runtime.releaseObject", { objectId: tgtObj }).catch(() => {});
    }
  }
  async function center(b, onScreen) {
    await send("DOM.scrollIntoViewIfNeeded", { backendNodeId: b }).catch(() => {});
    const { quads } = await send("DOM.getContentQuads", { backendNodeId: b });
    if (!quads || !quads.length) return { error: "not_visible" };
    const qd = quads[0];
    const x = Math.round((qd[0] + qd[2] + qd[4] + qd[6]) / 4), y = Math.round((qd[1] + qd[3] + qd[5] + qd[7]) / 4);
    if (!onScreen) {
      const xs0 = [qd[0], qd[2], qd[4], qd[6]], ys0 = [qd[1], qd[3], qd[5], qd[7]];
      return { x, y, direct: true, box: { x: Math.min(...xs0), y: Math.min(...ys0), w: Math.max(...xs0) - Math.min(...xs0), h: Math.max(...ys0) - Math.min(...ys0) } };
    }
    if (!(await hitOk(b, x, y))) return { error: "obscured" };
    const xs = [qd[0], qd[2], qd[4], qd[6]], ys = [qd[1], qd[3], qd[5], qd[7]];
    return { x, y, direct: !onScreen, box: { x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) } };
  }
  /** 滑鼠移到那一列才出現的鈕(物件樹、圖例的眼睛):先把滑鼠移到它所在、看得到的那一層,再量一次 */
  async function reveal(b) {
    await callOn(b, function () { const p = this.parentElement; if (p && p.scrollIntoView) p.scrollIntoView({ block: "nearest" }); return true; }).catch(() => {});
    const at = await callOn(b, function () { for (let n = this.parentElement, i = 0; n && i < 6; n = n.parentElement, i++) { const r = n.getBoundingClientRect(); if (r.width > 0 && r.height > 0) return r.height <= 80 ? [r.x + r.width / 2, r.y + r.height / 2] : null; } return null; }).catch(() => null);
    if (!at) return { error: "not_visible" };
    await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: Math.round(at[0]), y: Math.round(at[1]) }); lastPos = { x: Math.round(at[0]), y: Math.round(at[1]) };
    let last = { error: "not_visible" };
    for (let i = 0; i < 8; i++) { await sleep(120); const c = await center(b, true).catch(() => ({ error: "not_visible" })); if (!c.error) return c; last = c; }
    return last;
  }
  /** 那個元素現在在哪(不捲動頁面)。{ box } | "gone" = 已經從頁面拿掉 | null = 還在、但現在沒有位置(收起來、滑過才出現) */
  async function whereIs(b) {
    const q = await send("DOM.getContentQuads", { backendNodeId: b }).then((r) => r.quads && r.quads[0], () => null);
    if (q) { const xs = [q[0], q[2], q[4], q[6]], ys = [q[1], q[3], q[5], q[7]]; return { box: { x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) } }; }
    return (await callOn(b, function () { return this.isConnected; }).catch(() => false)) ? null : "gone";
  }
  let lastPos = null;   // 上一次滑鼠停在哪(可視區座標):下一次點擊從這裡滑過去
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  /* 真輸入送出去不等於頁面收到(機器忙時會無聲掉),頁面收到的也不一定是 agent 送的(用戶同時在點),到的時候上面也可能已經換了東西。
     送之前把「按哪一個、判過的樣子、什麼時候過期」放進頁面(inpage.js input),到的時候由它在頁面之前比:不符或過期就不給頁面。
     等滿 LAND_MS 沒到、或問不出來 = 沒按到,附 miss 給呼叫端之後再查。不自己補按——晚到的那一下加上補的那一下會變成按兩次。
     TTL_MS 之後才到的一律不給頁面:要比 index.js 留守門的時間(LAND_MS + AGENT_WINDOW_MS)短 */
  const LAND_MS = 2000, TTL_MS = 4500;
  const quick = (p, ms) => { let tm; return Promise.race([p, new Promise((_r, no) => { tm = setTimeout(() => no(new Error("slow")), ms); })]).finally(() => clearTimeout(tm)); };
  const seat = (op) => quick(run(IP.input, [op]), LAND_MS).catch(() => null);
  /* 在判過的那個元素上跑(b = null:沒有焦點元素) */
  const onto = (b, fn, args) => quick(b === null ? run(fn, args) : callOn(b, fn, args), LAND_MS);
  const newId = () => Math.random().toString(36).slice(2);
  /* 送一下真輸入。go = 送出前判過的 { b, face, fire };what = { at } | { key }。回 { hit, other } | { error, other?, miss? } */
  async function put(go, doc, what, deliver) {
    const id = newId(), a = await onto(go.b, IP.input, ["arm", Object.assign({ id, same: go.face, body: go.b === null, ttl: TTL_MS }, what)]).catch(() => null);
    if (!a || a.no) { seat("off"); return a ? { error: a.no } : { error: "not_landed" }; }
    let no = "held"; try { no = go.fire(); } finally { if (no) seat("off"); } if (no) return { error: no };
    await deliver();
    for (const end = Date.now() + LAND_MS; ;) {
      const s = await seat("state");
      if (s && s.doc !== doc) return { hit: true, other: false };
      if (s && a.frame) { seat("off"); return { hit: true, other: s.other }; }
      const st = s && s.id === id ? s.st : null, other = !!(s && s.other);
      if (st === "done") return { hit: true, other };
      if (st === "cut") return { error: "cut", other };
      if (st === "eaten") return { error: s.why === "covered" ? "obscured" : "changed", other };
      if (other) seat("void");   // 用戶動手了:還在路上的那一下作廢
      if (other || Date.now() >= end) return { error: "not_landed", other, into: !!(s && s.id === id && s.into), miss: { doc, id } };
      await sleep(80);
    }
  }
  /* 不送真輸入,在頁內按(頁面不在畫面上)。比對與按是同一次呼叫 */
  async function direct(go, fn, a) {
    const no = go.fire(); if (no) return { error: no };
    const id = newId(), r = await onto(go.b, fn, [Object.assign({ id, same: go.face, body: go.b === null, until: Date.now() + TTL_MS }, a)]).catch(() => null);
    return r === true ? { hit: true } : typeof r === "string" ? { error: r } : r === false ? { error: "not_landed" } : { error: "not_landed", miss: { id } };
  }
  /** 沒按到的那一下後來怎麼了。{ hit, other } 到了 | { gone } 換了文件,或到了但沒給頁面 | { other } 還沒到 | null 問不出來 */
  async function arrived(m) {
    const s = await seat("state"); if (!s) return null;
    if ((m.doc && s.doc !== m.doc) || (s.id === m.id && /^(eaten|changed)$/.test(s.st))) return { gone: true, other: s.doc === m.doc && s.other };
    return { hit: s.id === m.id && /^(done|cut)$/.test(s.st), other: s.other };
  }
  const plain = (b) => ({ b, face: null, fire: () => null });
  /** 可見分頁:真的送一串 mouseMoved 沿路徑滑到目標(glideMs 內),到點停 40ms 再按下放開。glideMs = 0 就直接到。
      ready(hit, kind):所有等待都做完、真的要送出之前問的最後一次(hit = 現在這個位置還是不是目標);回 { b, face, fire } 才送——b、face = 剛判過的是哪一個、什麼樣子(按下去那一刻頁內照它再比),
      fire() = 送出前一刻再問一次(同步);回字串就不送、當 error 回去。
      回 { …, other } = 按到了(other:同時有別人的輸入)| { error, miss? }:changed、obscured = 沒給頁面;cut = 按下之後變了,後半沒給;miss 有值 = 送出去了但沒等到,可能晚到(into:那個位置後來是內嵌框架,可能按進去了) */
  async function click(b, pos, glideMs, ready) {
    const p = pos || await center(b, false);
    if (p.error) return p;
    const ask = ready || (async (hit) => ((await hit()) ? plain(b) : "obscured"));
    if (p.direct) {
      // check = 用戶看得到的那一頁(只是現在不出畫面):被蓋住的一樣不按
      const go = await ask(async () => !p.check || hitOk(b, p.x, p.y)); if (typeof go === "string") return { error: go, pressed: false };
      const r = await direct(Object.assign({}, go, { b }), IP.pressDirect); if (r.hit) turned(b); return r.hit ? p : r;
    }
    if (glideMs > 0) {
      const from = lastPos || { x: p.x - 120, y: p.y - 80 }, steps = Math.max(4, Math.round(glideMs / 30));
      for (let i = 1; i <= steps; i++) {
        const k = i / steps, e = 1 - Math.pow(1 - k, 3);
        await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: Math.round(from.x + (p.x - from.x) * e), y: Math.round(from.y + (p.y - from.y) * e) });
        await sleep(glideMs / steps);
      }
      await sleep(40);
    }
    lastPos = { x: p.x, y: p.y };
    await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: p.x, y: p.y });
    const s = await seat("watch"); if (!s) return { error: "not_landed" };   // 頁面連問都不回:不按
    // 稽核 R2:滑行途中 hover 選單展開、版面位移都可能蓋住目標——按下前在同一個座標重做命中檢查,不符就不按
    const go = await ask(() => hitOk(b, p.x, p.y), "down"); if (typeof go === "string") { seat("off"); return { error: go, pressed: false }; }
    // 頁面收到的座標跟送出去的可能差一個縮放(用戶放大了頁面)
    let f = 1; try { f = (wc.getZoomFactor && wc.getZoomFactor()) || 1; } catch (_) { /* 用 1 */ }
    const r = await put(Object.assign({}, go, { b }), s.doc, { at: [{ x: p.x, y: p.y }, { x: p.x / f, y: p.y / f }] }, () => deliver("Input.dispatchMouseEvent", ["mousePressed", "mouseReleased"], { x: p.x, y: p.y, button: "left", clickCount: 1 }));
    if (r.hit) turned(b);
    return r.hit ? Object.assign({}, p, { other: r.other }) : r;
  }
  /* 按下、放開連著送,中間不等回應(等的時候頁面會變),再一起等。頁面太忙沒回應也不丟例外:有沒有到由 put 問頁面 */
  const deliver = (method, types, a, text) => Promise.all(types.map((type) => send(method, Object.assign({ type }, a, type === "keyDown" ? { text } : null), 4000).catch(() => {})));
  /** agent 的滑鼠移出頁面:不然停在最後按的那顆上,提示泡泡與 hover 框一直蓋著。只有移動,不按(用戶自己移過滑鼠的由 index.js 擋) */
  async function away() { if (!lastPos) return; lastPos = null; await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: -1, y: -1 }); }
  /** opt: { clear(fill 先清空;type 接在後面), perChar(逐字送), delay(每字毫秒) } */
  async function fill(b, text, d, opt) {
    // 填完記在元素上(isolated world 的 expando):agent 自己填的值不算「用戶改過」(inpage.describe dirty),
    // 用戶之後在裡面打字 watchEdits 會蓋過這個記號
    const mine = () => callOn(b, function () { this.__blaveAgentFilled = true; return true; }).catch(() => {});
    if (d.isSelect) { const got = await callOn(b, IP.selectOption, [text]); if (got !== null) await mine(); return got === null ? { error: "invalid_args", message: "no option matches; options: " + d.options.slice(0, 20).join(" | ") } : {}; }
    await send("DOM.focus", { backendNodeId: b }).catch(() => {});
    // Input.insertText 打進「有焦點的元素」:DOM.focus 對編輯面(Monaco 的 view-lines 一類)是
    // no-op,焦點沒對到就會打進頁面上別的欄位。focusTarget 補 element.focus() 並認可編輯器把
    // 焦點轉給自己的隱藏 textarea(同一個編輯器容器就算對到);對不到 → 報錯,不亂打。
    const focused = await callOn(b, IP.focusTarget);
    if (!focused) return { error: "obscured", message: "could not focus the field; click it first, or pick the editor's textbox from the snapshot" };
    const editor = await callOn(b, function () { return !!(this.closest && this.closest(".monaco-editor, .cm-editor, .CodeMirror")); });
    if (opt.clear && !(await callOn(b, IP.clearField))) {
      // Monaco / CodeMirror:value/selection 只是緩衝區,清不到文件本體——送真鍵盤全選
      // (頁面眼中等於真人按 Cmd/Ctrl+A,Monaco 的 keybinding 收得到),接下來的輸入蓋掉選取
      const mod = process.platform === "darwin" ? 4 : 2;   // CDP modifiers: Meta=4 / Ctrl=2
      await send("Input.dispatchKeyEvent", { type: "keyDown", key: "a", code: "KeyA", modifiers: mod, windowsVirtualKeyCode: 65 });
      await send("Input.dispatchKeyEvent", { type: "keyUp", key: "a", code: "KeyA", modifiers: mod, windowsVirtualKeyCode: 65 });
    }
    if (editor) {
      // 編輯器走真貼上:insertText 會被 Monaco 當「打字」逐行 auto-indent,Pine 一類
      // 縮排敏感的 code 會整段跑版(實測 TradingView);貼上不重排。剪貼簿先存後還,
      // 完整格式+全域序列化(見檔頭 pasteChain;editor 目標才走這條,一般欄位不動剪貼簿)
      const { clipboard } = require("electron");
      const job = pasteChain.then(async () => {
        const saved = await clipboardSnapshot(clipboard);
        await clipboard.writeText(String(text));
        try { wc.paste(); await sleep(200); }
        finally { await clipboardRestore(clipboard, saved); }
      });
      pasteChain = job.catch(() => {});   // 一個失敗不卡死後面的
      await job;
      await mine(); return {};
    }
    // 單行欄位收到換行就當成 Enter、把表單送出:先拿掉。多行欄位與可編輯區的換行只是換行
    if (d.tag !== "textarea" && !d.editable) text = String(text).replace(/[\r\n\u2028\u2029]+$/, "").replace(/[\r\n\u2028\u2029]+/g, " ");
    if (!opt.perChar) { await send("Input.insertText", { text: String(text) }); await mine(); return {}; }
    for (const ch of String(text)) { await send("Input.insertText", { text: ch }); await sleep(opt.delay || 35); }
    await mine(); return {};
  }
  /** 目前有焦點的元素 → { backendNodeId, desc } 或 null(頁面沒有 activeElement、或問不到)。
      desc.opaque = true:焦點停在一個 closed shadow root 的宿主上——頁內腳本走不進去,真正有焦點的可能是裡面的密碼欄;
      呼叫端把它跟 iframe 一樣當「看不進去」。 */
  /* full = 要拿去判能不能按(browser_press):連快照用的名字一起讀。只問游標停在哪一欄的不用 */
  async function focused(full) {
    const ctx = await world();
    // 焦點在開放的 shadow root 裡時,document.activeElement 只給到宿主:往裡面走到真正有焦點的那個元素
    const r = await send("Runtime.evaluate", { expression: "(function () { let e = document.activeElement; for (let i = 0; i < 20 && e && e.shadowRoot && e.shadowRoot.activeElement; i++) e = e.shadowRoot.activeElement; return e; })()", contextId: ctx });
    if (!r.result || !r.result.objectId) return null;
    try {
      // closed shadow root 頁內看不到(e.shadowRoot 是 null),CDP 看得到:pierce 之後宿主節點帶 shadowRoots
      const dn = await send("DOM.describeNode", { objectId: r.result.objectId, pierce: true });
      const b = dn.node.backendNodeId;
      if (dn.node.nodeName === "BODY" || dn.node.nodeName === "HTML") return { backendNodeId: b, desc: { tag: "body", inForm: false } };
      const desc = await (full ? judged : describe)(b);
      if (full && desc.inForm) desc.enter = await near(b, "submit").catch(() => ({ tag: "iframe", path: [[]] }));   // 問不到是哪一顆:當成看不見的,交給用戶
      if ((dn.node.shadowRoots || []).some((s) => s.shadowRootType === "closed")) desc.opaque = true;
      return { backendNodeId: b, desc };
    } finally { send("Runtime.releaseObject", { objectId: r.result.objectId }).catch(() => {}); }
  }
  /** onScreen = false:視窗外的 view 收不到 CDP 的鍵盤事件(同滑鼠,實測),改在頁內做同一件事——
      Enter 在 form 裡 = requestSubmit()(會跑 submit 事件與表單驗證,跟按 Enter 一樣;送出分級在呼叫端已判過),
      翻頁鍵 = 捲動,其餘送一個 KeyboardEvent 給有焦點的元素。 */
  async function press(key, onScreen, mods, ready) {
    const k = KEYS[key]; if (!k) return { error: "invalid_args" };
    // mods(CDP modifiers:Ctrl=2 / Meta=4):只有外殼自己的流程會帶(pine.js 把游標移到文件開頭),不經 agent 工具。
    // 寫死只收「到文件開頭」那一組——帶修飾鍵的真鍵盤能觸發頁面與瀏覽器的快捷鍵,不開放任意組合
    if (mods !== undefined && mods !== null && mods !== 0) {
      if (!onScreen || !modsOk(key, mods, process.platform)) return { error: "invalid_args" };
      await send("Input.dispatchKeyEvent", { type: "keyDown", key: k.key, code: k.code, windowsVirtualKeyCode: k.vk, modifiers: mods });
      await send("Input.dispatchKeyEvent", { type: "keyUp", key: k.key, code: k.code, windowsVirtualKeyCode: k.vk, modifiers: mods });
      return {};
    }
    const ask = async (kind) => (ready ? ready(async () => true, kind) : plain(await focused().then((f) => (f && f.desc.tag !== "body" ? f.backendNodeId : null))));   // 同 click 的 ready;b = null:沒有焦點元素
    if (!onScreen) { const go = await ask(); return typeof go === "string" ? { error: go } : direct(go, IP.pressKeyDirect, { key, vk: k.vk }); }
    const s = await seat("watch"); if (!s) return { error: "not_landed" };
    const go = await ask("key"); if (typeof go === "string") { seat("off"); return { error: go }; }
    return put(go, s.doc, { key: k.key }, () => deliver("Input.dispatchKeyEvent", ["keyDown", "keyUp"], { key: k.key, code: k.code, windowsVirtualKeyCode: k.vk }, k.text));
  }
  async function screenshot(annotate) {
    let cleanup = null;
    if (annotate && refs.size) {
      const marks = [];
      for (const [r, b] of [...refs].slice(0, 80)) {
        try { const { quads } = await send("DOM.getContentQuads", { backendNodeId: b }); if (quads && quads.length) marks.push({ r, x: quads[0][0], y: quads[0][1] }); } catch (_) { /* 看不到 */ }
      }
      await run(function (ms) {
        const host = document.createElement("div"); host.id = "__blave_marks"; host.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647";
        for (const m of ms) { const s = document.createElement("span"); s.textContent = m.r; s.style.cssText = "position:fixed;left:" + m.x + "px;top:" + m.y + "px;font:600 11px monospace;background:#111;color:#fff;padding:0 2px"; host.appendChild(s); }
        document.documentElement.appendChild(host); return true;
      }, [marks]);
      cleanup = () => run(function () { const h = document.getElementById("__blave_marks"); if (h) h.remove(); return true; }).catch(() => {});
    }
    try {
      const r = await send("Page.captureScreenshot", { format: "png" }, 8000);
      return r.data;
    } catch (_) { return null; } finally { if (cleanup) await cleanup(); }
  }
  /** 元素捲進畫面後的外框(可視區 CSS px;多個 quad 取聯集)+ 可視區大小與捲動量。 */
  async function clipOf(b) {
    await send("DOM.scrollIntoViewIfNeeded", { backendNodeId: b }).catch(() => {});
    const { quads } = await send("DOM.getContentQuads", { backendNodeId: b });
    if (!quads || !quads.length) return { error: "not_visible" };
    const xs = [], ys = [];
    for (const qd of quads) { xs.push(qd[0], qd[2], qd[4], qd[6]); ys.push(qd[1], qd[3], qd[5], qd[7]); }
    const x = Math.min(...xs), y = Math.min(...ys);
    const m = await send("Page.getLayoutMetrics");
    const vp = m.cssLayoutViewport || m.layoutViewport;
    return { box: { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y }, view: { w: vp.clientWidth, h: vp.clientHeight, px: vp.pageX || 0, py: vp.pageY || 0 } };
  }
  /** 每一點上面是不是別的元素蓋著(擷取用,稽核 B4):true = 被蓋、false = 是目標或它的子孫(同源 iframe 裡的也算)、null = 查不出來。 */
  async function covered(b, pts) {
    const out = [];
    for (const p of pts) {
      let hitObj, tgtObj;
      try {
        const hit = await send("DOM.getNodeForLocation", { x: p.x, y: p.y, includeUserAgentShadowDOM: false, ignorePointerEventsNone: false });
        if (hit.backendNodeId === b) { out.push(false); continue; }
        hitObj = await objectFor(hit.backendNodeId); tgtObj = await objectFor(b);
        const r = await send("Runtime.callFunctionOn", { functionDeclaration: "function(h){for(var n=h;n;){if(this===n||this.contains(n))return true;var w=n.ownerDocument&&n.ownerDocument.defaultView;try{n=w&&w!==window?w.frameElement:null}catch(e){n=null}}return false}", objectId: tgtObj, arguments: [{ objectId: hitObj }], returnByValue: true });
        out.push(r.exceptionDetails ? null : !r.result.value);
      } catch (_) { out.push(null); } finally {
        if (hitObj) send("Runtime.releaseObject", { objectId: hitObj }).catch(() => {}); if (tgtObj) send("Runtime.releaseObject", { objectId: tgtObj }).catch(() => {});
      }
    }
    return out;
  }
  /** 只拍 box 那一塊(clip 是文件座標:可視區座標 + 捲動量)。回 base64 PNG 或 null。 */
  async function captureClip(box, view, scale) {
    try {
      const r = await send("Page.captureScreenshot", { format: "png", clip: { x: box.x + view.px, y: box.y + view.py, width: box.w, height: box.h, scale } }, 8000);
      return r.data || null;
    } catch (_) { return null; }
  }
  return {
    attach, detach, invalidate, guard, guardFor, guarded: () => guardOn, disarm, run, runMain, named, callOn, describe: judged, snapshot, tell, since, center, reveal, whereIs, click, away, arrived, fill, focused, press, screenshot, node, clipOf, captureClip, covered,
    refCount: () => refs.size,
    extract: () => run(IP.extract), serp: (engine, vf) => run(IP.serp, [engine, vf]), hasText: (s) => run(IP.hasText, [s]),
    scroll: (dir, amount, smoothMs) => run(IP.scrollPage, [dir, amount, smoothMs || 0]), lastPos: () => lastPos, progress: () => run(IP.progress), quiet: () => run(IP.quiet),
  };
}

module.exports = { createPage, KEYS, modsOk };
