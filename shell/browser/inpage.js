// 在分頁的 isolated world 裡跑的函式(cdp.js 用 Runtime.callFunctionOn / evaluate 帶 contextId 呼叫)。
// isolated world:跟頁面共用 DOM、不共用 JS 全域——頁面改不到這裡看到的原型與函式,也拿不到這裡的變數。
// 每個函式必須自給自足(會被 toString() 送進頁面),回傳值一律 JSON 可序列化,而且**在頁內先截長**:
// 惡意頁可以塞 100 MB 的字串,等到主行程再截就來不及了。
"use strict";

/* 用戶在這份文件裡改過欄位的紀錄(稽核 P2-3)。cdp.js 在每份新文件一開始就裝進 isolated world(Page.addScriptToEvaluateOnNewDocument):
   主行程只看得到鍵盤(input-event),用滑鼠貼上、拖放、IME、自動填入都沒有 keyDown。
   - window.__blaveEdited:這份文件有人(不是 agent)改過欄位
   - 元素.__blaveTyped:那個欄位(與它的 contenteditable 宿主)被改過——expando 掛在 isolated world 的 wrapper 上,頁面看不到
   - window.__blaveAgentInput:agent 自己在打字的窗口(index.js agentInput 前後設),窗口內的事件不算 */
function watchEdits() {
  const mark = (n) => { for (let e = n, i = 0; e && i < 50; e = e.parentElement, i++) { if (e.nodeType !== 1) continue; if (!e.isContentEditable && e !== n) break; try { e.__blaveTyped = true; } catch (_) { /* 唯讀 wrapper */ } } };
  const on = (ev) => { if (window.__blaveAgentInput) return; window.__blaveEdited = true; const t = ev.target; if (t && t.nodeType === 1) mark(t); else if (t && t.parentElement) mark(t.parentElement); };
  for (const type of ["input", "change", "paste", "drop"]) window.addEventListener(type, on, true);
  return true;
}
function agentInput(on) { window.__blaveAgentInput = !!on; return true; }
/* 真的導到別頁的連結:http(s)、去掉 fragment 後跟目前網址不同、而且沒有 role=button。href="#" 的假連結不算。(d = describe 的結果;主行程與頁內共用) */
function realLink(d) {
  if (d.tag !== "a" || String(d.role || "").toLowerCase() === "button") return false;
  let h; try { h = new URL(String(d.href || "")); } catch (_) { return false; }
  if (h.protocol !== "http:" && h.protocol !== "https:") return false;
  h.hash = "";
  let cur = null; try { cur = new URL(String(d.pageUrl || "")); cur.hash = ""; } catch (_) { /* 不知道目前網址:當成不同 */ }
  return !cur || cur.href !== h.href;
}
/* 比名字用:一直在跳的數字不算變。拿掉數字之後不到三個字(字母或中日韓字)的,數字就是它的名字,連數字與正負號一起比 */
function bare(s) {
  const raw = String(s || "").replace(/\s+/g, " ").trim(), t = raw.replace(/[+\-−]?\p{N}[\p{N}.,:]*/gu, "").replace(/\s+/g, " ").trim();
  return (t.match(/\p{L}/gu) || []).length < 3 ? raw : t;
}
/* 認「是不是同一個東西」的字串。連結看去處;其餘看種類、上面的字(bare)、是不是送出。title 平常不比(滑鼠移上去時很多站會把它拿掉)。
   exact = 分級會看的全部:判過之後到真的按下去之間用;沒有別的名字的連 title 一起比 */
function face(d, exact) {
  if (!d) return "";
  const names = [d.ariaLabel, d.text, d.value, d.label, d.alt].map(bare), path = d.path || [];
  const f = realLink(d) ? ["link", d.href] : [d.tag, d.role, d.type, names, d.href, !!d.isSubmit, path[0]];
  if (exact && !names.some(Boolean)) f.push(bare(d.title));
  if (exact) {
    f.push(path, String(d.pageUrl || "").replace(/[?#].*$/, ""), d.role, d.formMethod, d.formHints, d.placeholder, d.fieldName, d.labelledBy, d.consent, d.enterBy);
    f.push([d.formText, d.opens, d.inForm, d.isSubmit, d.hasOnclick, d.editable, d.formIsSearch, d.withinSearchLandmark, d.formHasPassword, d.formHasFile, d.isFileInput, d.labelForFile].map(Boolean));
  }
  return JSON.stringify(f);
}
/* 頁面不在畫面上時對目標元素按一下(this = 目標)。順序照真的一次點擊:有些鈕認的是 pointerdown／mousedown,只有 click 它不理。
   a: { id, same(剛判過的 face), until(epoch ms) }。按之前在這裡再比一次,按到一半變了就停。
   回 true | false 停用的 | "changed" 沒按 | "cut" 按到一半停了 */
function pressDirect(a) {
  const say = (exact) => face(describe.call(this), exact), mine = (st) => { input("direct", { id: a.id, st }); return st === "done" ? true : st; };
  if (Date.now() > a.until || !this.isConnected || (a.same && say(true) !== a.same)) return mine("changed");
  if (this.matches && this.matches(":disabled")) return false;
  window.__blaveHit = this;
  const b = this.getBoundingClientRect(), o = { bubbles: true, cancelable: true, composed: true, view: window, button: 0, clientX: b.x + b.width / 2, clientY: b.y + b.height / 2 };
  const p = Object.assign({ pointerId: 1, pointerType: "mouse", isPrimary: true }, o), down = { buttons: 1, detail: 1 }, up = { detail: 1 }, was = say();
  this.dispatchEvent(new PointerEvent("pointerdown", Object.assign({}, p, down))); this.dispatchEvent(new MouseEvent("mousedown", Object.assign({}, o, down)));
  if (!this.isConnected || say() !== was) return mine("cut");
  this.dispatchEvent(new PointerEvent("pointerup", Object.assign({}, p, up))); this.dispatchEvent(new MouseEvent("mouseup", Object.assign({}, o, up)));
  if (this.isConnected) { if (say() !== was) return mine("cut"); this.click(); }
  return mine("done");
}
/* 頁面不在畫面上時按一個鍵(this = 判過的那個有焦點的元素;a.body = 沒有焦點)。a: { id, key, vk, same, until }。
   Enter 在按鈕 / 連結上 = 點它(跟畫面上按 Enter 一樣);只有文字欄位才是送出表單 */
function pressKeyDirect(a) {
  const at = input("focus"), el = a.body ? document.body : this, mine = (st) => { input("direct", { id: a.id, st }); return st === "done" ? true : st; };
  if (Date.now() > a.until || at !== (a.body ? null : el) || (a.same && face(describe.call(el), true) !== a.same)) return mine("changed");
  mine("done");
  if (a.key === "Enter" && !a.body) {
    const tag = (el.tagName || "").toLowerCase(), type = String(el.type || "").toLowerCase(), role = el.getAttribute && el.getAttribute("role");
    if (tag === "button" || tag === "a" || tag === "summary" || role === "button" || role === "link" || (tag === "input" && ["submit", "button", "image", "reset"].includes(type))) { el.click(); return true; }
    if (el.form) { el.form.requestSubmit(); return true; }
  }
  const h = window.innerHeight * 0.9;
  if (a.key === "PageDown") window.scrollBy(0, h);
  else if (a.key === "PageUp") window.scrollBy(0, -h);
  else if (a.key === "Home") window.scrollTo(0, 0);
  else if (a.key === "End") window.scrollTo(0, document.documentElement.scrollHeight);
  else for (const type of ["keydown", "keyup"]) el.dispatchEvent(new KeyboardEvent(type, { key: a.key, code: a.key, keyCode: a.vk, which: a.vk, bubbles: true, cancelable: true }));
  return true;
}
/* agent 送出的那一下真輸入,在頁面這一側認。文件一開始就裝(跟 watchEdits 一起登記),排在頁面自己的監聽前面;只裝在最上層,內嵌框架不裝。
   到的時候按之前判過的那個東西再比一次:不符、過期 → 整組(按下、放開、click)都不給頁面。一次只放一下:外殼問到結果之前,同一鍵或同一位置的第二下不給頁面。
   留的只有 agent 自己那一下的狀態,與「等它的期間有沒有別人的輸入」這一個是非;別人按了什麼、點在哪、幾次都不留。
   op:watch 開始等(判之前)| arm 要送了(this = 目標)| state | off 不送了 | void 送了但作廢 | direct 直接按的結果 | focus 有焦點的元素
   st:out 還沒到、down 按下到了、done 整下到了、cut 按下之後變了、eaten 整下沒給頁面 */
function input(op, a) {
  if (window.top !== window) return null;
  const now = () => performance.now(), frame = (e) => !!e && /^i?frame$/i.test(e.tagName || "");
  const focus = () => { let e = document.activeElement; for (let i = 0; i < 20 && e && e.shadowRoot && e.shadowRoot.activeElement; i++) e = e.shadowRoot.activeElement; return !e || e === document.body || e === document.documentElement ? null : e; };
  if (op === "focus") return focus();
  let s = window.__blaveSeen;
  if (!s) {
    s = window.__blaveSeen = { doc: String(Math.random()).slice(2), want: null, old: [], till: 0, other: false, run: null };
    const say = (e, exact) => { try { return face(describe.call(e), exact); } catch (_) { return null; } };   // 讀不出來 = 不是同一個
    // 這個事件是不是落在目標上:目標、它的子孫、對應的 label;目標在封閉的 shadow root 裡時認它的宿主
    const on = (e, ev) => {
      let n = e; for (let r; (r = n.getRootNode && n.getRootNode()) && r.mode === "closed" && r.host;) n = r.host;
      const path = ev.composedPath(), h = path[0], l = h && h.closest && h.closest("label");
      return path.includes(n) || (!!h && (h.control === e || (!!e.control && e.control === h) || (!!l && l.control === e)));
    };
    s.hear = (ev) => {
      if (!ev.isTrusted) return;
      const key = /^key/.test(ev.type), stop = () => { ev.preventDefault(); ev.stopImmediatePropagation(); };
      if (ev.type === "pointerdown" || ev.type === "keydown") {
        const r0 = s.run && s.run.key === key ? s.run : null; s.run = null;
        const like = (w) => (key ? w.key === ev.key : !!w.at && w.at.some((p) => Math.abs(ev.clientX - p.x) <= 2 && Math.abs(ev.clientY - p.y) <= 2)), sent = (w) => ev.timeStamp >= w.from - 5 && ev.timeStamp <= w.until;
        const late = s.old.find((w) => like(w) && sent(w));
        if (late) { s.old = s.old.filter((w) => w !== late); s.run = { key, no: true }; stop(); return; }
        const w = s.want;
        // 已經有一下算進去了:第二下不給頁面。前一下還沒放開的,讓它照原本的走完,多出來的那一組放開另外擋
        if (w && w.st !== "out" && like(w) && sent(w) && ev.timeStamp <= (w.got || w.until)) {
          s.other = true; s.run = r0 && !key ? r0 : { key, no: true }; if (r0) s.run.more = true;
          if (s.run === r0 && !r0.no) ev.stopImmediatePropagation(); else stop();   // 前一下還按著:只攔這個事件;取消預設的話瀏覽器連前一下的 mouseup 都不送
          return;
        }
        if (!w || w.st !== "out" || !like(w) || !(now() <= w.until || sent(w))) { if (now() <= s.till) s.other = true; return; }
        const el = w.el, bad = now() > w.until ? "late" : key ? (focus() !== el ? "changed" : null) : !el.isConnected ? "changed" : !on(el, ev) ? "covered" : null;
        const why = bad || (el && w.same && say(el, true) !== w.same ? "changed" : null);
        if (why) { w.st = "eaten"; w.why = why; s.till = 0; s.run = { key, no: true }; stop(); return; }
        w.st = key ? "done" : "down"; if (key) s.till = 0; s.run = { key, w, was: el ? say(el) : "" }; return;
      }
      const r = s.run; if (!r || r.key !== key) return;
      const over = () => { if (s.run === r) s.run = r.more ? { key, no: true } : null; };
      if (ev.type === "mousedown") { if (r.md) { r.more = true; stop(); return; } r.md = true; }
      if (ev.type === "mouseup") setTimeout(over, 0);   // click 緊接在 mouseup 之後同一個工作裡;沒有 click 就到這裡為止
      if (ev.type === "keyup" || ev.type === "click") over();
      if (r.no) { stop(); return; }
      if (ev.type === "keyup") return;
      const w = r.w, e = w.el;
      if (ev.type === "pointerup" && e.isConnected) r.cap = ev.composedPath().find((n) => n.hasPointerCapture && n.hasPointerCapture(ev.pointerId) && n.contains(e) && e.contains(document.elementFromPoint(ev.clientX, ev.clientY)));
      const same = now() <= w.until && (key ? focus() === e : e.isConnected && (on(e, ev) || (!!r.cap && ev.composedPath().includes(r.cap)))) && (!e || (r.was !== null && say(e) === r.was));
      if (same) { if (ev.type === "mouseup") { w.st = "done"; s.till = 0; } return; }
      r.no = true; stop(); s.till = 0;
      if (!key && !(ev.type === "click" && !e.isConnected)) w.st = "cut";   // 按鍵、或放開時頁面自己把那顆收掉:前半已經有結果,只是後半不給焦點換到的別的東西
    };
  }
  // 每次都登記:同一個函式重複登記不會變兩份,頁面整份重寫過(document.open)也補得回來
  for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click", "auxclick", "keydown", "keypress", "keyup"]) window.addEventListener(type, s.hear, true);
  // 換下一件事之前,送過的那一下記著:還沒到的,之後才到照樣不給頁面;到了的,外殼問到結果之前送出的第二下也是
  if (/^(watch|direct)$/.test(op) && s.want && s.want.from !== undefined) { const w = s.want; s.old = s.old.concat({ at: w.at, key: w.key, from: w.from, until: /^(out|down)$/.test(w.st) ? w.until : Math.min(w.until, w.got || now()) }).slice(-20); }
  if (op === "watch") {
    s.want = null; s.other = false; s.till = now() + 15000;
  } else if (op === "void") { if (s.want) s.want.until = Math.min(s.want.until || 0, now()); s.till = 0; } else if (op === "off") { s.want = null; s.other = false; s.till = 0; } else if (op === "direct") { s.want = { id: a.id, st: a.st }; s.till = 0; } else if (op === "arm") {
    if (s.other) return { no: "moved" };
    const el = a.body ? null : this;
    if (a.key ? focus() !== el : !el.isConnected) return { no: "changed" };
    if (el && a.same && face(describe.call(el), true) !== a.same) return { no: "changed" };
    if (!a.key) window.__blaveHit = el;
    if (a.key ? frame(el) : frame(el) || frame(document.elementFromPoint(a.at[0].x, a.at[0].y))) return { frame: true };   // 事件進了內嵌框架,這裡聽不到
    const z = window.visualViewport, at = a.at && z && z.scale !== 1 ? a.at.concat({ x: a.at[0].x / z.scale + z.offsetLeft, y: a.at[0].y / z.scale + z.offsetTop }) : a.at;
    s.want = { id: a.id, st: "out", el, same: a.same, at, key: a.key, from: now(), until: now() + a.ttl }; s.till = s.want.until;
    return { ok: true };
  }
  const w = s.want;
  if (op === "state" && w && w.from !== undefined && !w.got && !/^(out|down)$/.test(w.st)) w.got = now();
  // 一直沒到、那個位置(或焦點)後來變成內嵌框架:可能進了框架,這裡聽不到
  const into = !!w && w.st === "out" && (w.at ? w.at.some((p) => frame(document.elementFromPoint(p.x, p.y))) : frame(focus()));
  return { doc: s.doc, id: w ? w.id : null, st: w ? w.st : null, why: (w && w.why) || null, other: s.other, into };
}
/* 點下去真正會按到誰(this = 目標)。目標旁邊的另一顆,不是目標自己;沒有回 null。
   inner:(x,y) 上、目標裡面最近一層可按的東西(內嵌框架也算)。真滑鼠按到的是它
   submit:在這張表單裡按 Enter 等於按哪一顆——第一顆送出鈕;沒有送出鈕、整張表單只有一顆鈕時就是那顆(describe 的 enterBy 用同一條規則)
   outer:目標自己不是可按的東西時,往外最近一層可按的——點擊會往外傳到那裡 */
function near(which, x, y) {
  if (which === "submit") {
    const form = this.form || (this.closest && this.closest("form")) || null; if (!form) return null;
    const all = Array.from(form.querySelectorAll("button,[role=button]"));
    return Array.from(form.getRootNode().querySelectorAll("button,input")).find((e) => e.form === form && /^(submit|image)$/.test(e.type)) || (all.length === 1 ? all[0] : null);
  }
  const PRESS = "a[href],button,input:not([type=hidden]),select,summary,label,[onclick],[tabindex]:not([tabindex='-1']),"
    + "button link menuitem menuitemcheckbox menuitemradio switch checkbox radio option tab treeitem".split(" ").map((r) => "[role=" + r + "]").join(",");
  const up = (n) => n.parentElement || (n.getRootNode && n.getRootNode().host) || null;
  const hand = (n) => !!n && getComputedStyle(n).cursor === "pointer";
  const can = (n) => (n.matches && n.matches(PRESS)) || (hand(n) && !hand(up(n)));   // 沒寫角色、只靠游標看得出來的:認最外面那一層
  if (which === "outer") {
    if (can(this)) return null;
    for (let n = up(this), i = 0; n && n !== document.body && n !== document.documentElement && i < 40; n = up(n), i++) if (can(n)) return n;
    return null;
  }
  let h = document.elementFromPoint(x, y);
  for (let i = 0; i < 20 && h && h.shadowRoot; i++) { const k = h.shadowRoot.elementFromPoint(x, y); if (!k || k === h) break; h = k; }
  const path = []; for (let n = h; n; n = up(n)) { if (n === this) break; path.push(n); if (!up(n)) return null; }
  if (!h || h === this) return null;
  return path.find((n) => /^(iframe|frame|object|embed)$/i.test(n.tagName) || can(n)) || null;
}
/* 用到上面幾個的,一起送進頁面 */
const whole = (fn) => ({ toString: () => "function(){" + [realLink, bare, face, describe, input].map(String).join("\n") + "\nreturn (" + fn.toString() + ").apply(this,arguments)}" });
/* agent 按完、選單或搜尋框關掉之後,焦點會回到它剛按的那顆鈕上,留一圈鍵盤焦點框。放掉它:只有 blur,不送任何鍵。
   只放 agent 自己按過的那一顆;打字的欄位、選單、對話框裡的不動(放掉會把它們關掉) */
function dropFocus() {
  let e = document.activeElement; const hit = window.__blaveHit;
  for (let i = 0; i < 20 && e && e.shadowRoot && e.shadowRoot.activeElement; i++) e = e.shadowRoot.activeElement;
  if (!e || !hit || e === document.body || e === document.documentElement || /^(iframe|frame|input|textarea|select)$/i.test(e.tagName) || e.isContentEditable) return false;
  if (!(e === hit || hit.contains(e) || (e.contains(hit) && e.matches('button,a,[role="button"]')))) return false;
  if (e.getAttribute("aria-expanded") === "true" || e.closest('[role="menu"],[role="listbox"],[role="dialog"],[role="tree"],[role="grid"],[role="textbox"],[role="searchbox"],[role="combobox"],dialog')) return false;
  e.blur(); return true;
}
/* 節點描述(給 gate.js 分級)。this = 目標元素。
   dirty:欄位留著跟載入時不一樣的內容或被用戶改過——input / textarea 比 defaultValue、select 比 defaultSelected、
   contenteditable 只認 watchEdits 的紀錄(沒有載入時的基準可比);agent 自己填的(cdp.fill 記 __blaveAgentFilled、用戶沒再動過)與空欄位不算。dirtyFields 用同一條規則(兩份都要自給自足) */
function describe() {
  const el = this, T = (s, n) => String(s == null ? "" : s).replace(/\s+/g, " ").trim().slice(0, n || 200);
  const tag = (el.tagName || "").toLowerCase();
  const fieldDirty = (e) => { const g = (e.tagName || "").toLowerCase(); if (e.__blaveTyped) return true; if (e.__blaveAgentFilled) return false; if (g === "select") return Array.from(e.options || []).some((o) => o.selected !== o.defaultSelected); if (g === "input" || g === "textarea") return !!e.value && e.value !== e.defaultValue; if (e.isContentEditable && e.querySelectorAll) { for (const x of e.querySelectorAll("*")) if (x.__blaveTyped) return true; } return false; };
  const form = el.form || (el.closest && el.closest("form")) || null, at = (e, k) => String((e.getAttribute && e.getAttribute(k)) || "");
  // 表單裡寫給別人看的多行欄位:看不見的不算(驗證元件藏的那種);整張表單唯一的一個、而且它自己就是搜尋框的不算
  const seen = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
  const fields = !form ? [] : [...new Set(Array.from(form.elements).concat(Array.from(form.querySelectorAll("[contenteditable]"))))];
  const longs = fields.filter((e) => (/^textarea$/i.test(e.tagName) || e.isContentEditable) && seen(e));
  const seeks = (e) => /^searchbox$/i.test(at(e, "role")) || /^(q|s|k|kw|query|search|keywords?|term)$/i.test(at(e, "name"))
    || /^\s*(search|搜尋|搜索|検索|검색|tìm kiếm|buscar|pesquisar)/i.test(at(e, "aria-label") || at(e, "placeholder"));
  // 在這張表單裡按 Enter 等於按哪一顆(near 的 submit 同一條規則)
  const enterBy = !form || !form.getRootNode ? null : (() => {
    const all = Array.from(form.querySelectorAll("button,[role=button]"));
    return Array.from(form.getRootNode().querySelectorAll("button,input")).find((e) => e.form === form && /^(submit|image)$/.test(e.type)) || (all.length === 1 ? all[0] : null);
  })();
  // 同意橫幅。box:外面有一層 id 或 class 寫著 cookie / consent、字不多、裡面沒有正文或選單、真的在講 cookie(包住整頁的那一層不算);
  // talk:只是對話框裡有 cookie 這個字——那可能是別人取的名字
  const consent = (() => {
    const says = (n) => /cookie/i.test(String(n.textContent || ""));
    const box = el.closest && el.closest("[role=dialog],[role=alertdialog],dialog");
    if (box && !says(box)) return "";   // 自己這個對話框沒提到 cookie:外面那層怎麼寫都不算
    const PAGE = "main,article,nav,[role=main],[role=article],[role=navigation],[role=feed]";
    for (let n = el.parentElement, i = 0; n && n !== document.body && n !== document.documentElement && i < 30; n = n.parentElement, i++) {
      if (!/cookie|consent/i.test(at(n, "id") + " " + at(n, "class"))) continue;
      if (String(n.textContent || "").length <= 3000 && says(n) && !n.querySelector(PAGE)) return "box";
      break;
    }
    return box ? "talk" : "";
  })();
  let label = "";
  try { if (el.labels && el.labels.length) label = el.labels[0].innerText; } catch (_) { /* 不是可標籤元素 */ }
  const lab = el.closest && el.closest("label");
  const labelFor = tag === "label" ? (el.control || null) : null;
  const inputType = (el.getAttribute && (el.getAttribute("type") || "")).toLowerCase();
  const role = (el.getAttribute && el.getAttribute("role")) || "";
  const isSubmit = (tag === "button" && (!inputType || inputType === "submit") && !!form) || (tag === "input" && (inputType === "submit" || inputType === "image"));
  const formMethod = form ? String(form.getAttribute("method") || "get").toLowerCase() : null;
  // 欄位長什麼樣(gate.js sensitiveField 用;describe 與 fieldCandidates 各放一份,兩份要一樣)。codeBoxes = 一格一碼:旁邊至少四格都只收一個字
  const hint = (e) => {
    const A = (x, k) => String((x.getAttribute && x.getAttribute(k)) || ""), one = (x) => A(x, "maxlength") === "1";
    let codeBoxes = false;
    if ((e.tagName || "").toLowerCase() === "input") for (let p = e.parentNode, i = 0; p && p.querySelectorAll && i < 6; p = p.parentNode, i++) {
      const all = Array.from(p.querySelectorAll("input")).filter((x) => !/^(hidden|checkbox|radio|button|submit|image|reset|file|range|color)$/i.test(A(x, "type"))), n = all.filter(one).length;
      if (n < 4) continue;
      codeBoxes = one(e) || (n >= all.length - 1 && (Number(A(e, "maxlength")) > 0 || /^numeric$/i.test(A(e, "inputmode"))));   // 第一格常放寬,讓人整組貼上
      break;
    }
    const by = A(e, "aria-labelledby").split(/\s+/).filter(Boolean).slice(0, 4).map((x) => { const n = document.getElementById(x); return n ? String(n.textContent || "").slice(0, 200) : ""; }).join(" ");
    return { inputMode: A(e, "inputmode").slice(0, 20), maxLength: Number(A(e, "maxlength")) || 0, codeBoxes, labelledBy: by.replace(/\s+/g, " ").trim().slice(0, 120) };
  };
  return {
    ...hint(el),
    tag, role, type: tag === "input" ? (inputType || "text") : inputType,
    // 名稱絕不拿 value:欄位的 value 是用戶打的字(密碼欄預填的值就曾經從這裡漏出來);按鈕型 input 的字另放 value
    name: T(el.getAttribute && (el.getAttribute("aria-label") || el.getAttribute("title")) || el.innerText, 120),
    text: T(el.innerText || el.textContent, 120), title: T(el.getAttribute && el.getAttribute("title"), 120),
    hasOnclick: !!(el.getAttribute && el.getAttribute("onclick")), alt: T(el.getAttribute && el.getAttribute("alt"), 120), pageUrl: String(location.href).slice(0, 2000),
    fieldName: T(el.getAttribute && el.getAttribute("name"), 80), id: T(el.id, 80),
    label: T(label || (lab && lab.innerText), 120), placeholder: T(el.getAttribute && el.getAttribute("placeholder"), 120),
    ariaLabel: T(el.getAttribute && el.getAttribute("aria-label"), 120), autocomplete: T(el.getAttribute && el.getAttribute("autocomplete"), 80),
    value: tag === "input" && (inputType === "submit" || inputType === "button") ? T(el.value, 80) : "",
    href: tag === "a" ? String(el.href || "").slice(0, 2000) : "",
    inForm: !!form, formMethod, isSubmit, opens: !!(el.hasAttribute && (el.hasAttribute("aria-expanded") || el.hasAttribute("aria-controls"))),
    formText: longs.length > 0 && !(longs.length === 1 && seeks(longs[0])),
    formHints: fields.filter((e) => e.tagName === "INPUT" && /^(|text)$/i.test(at(e, "type"))).slice(0, 8)
      .map((e) => [at(e, "aria-label"), at(e, "placeholder"), at(e, "name")].join(" ")).join(" | ").slice(0, 300),
    consent, enterBy: enterBy ? T(at(enterBy, "aria-label") || enterBy.innerText || enterBy.value, 120) : "",
    formIsSearch: !!form && (form.getAttribute("role") === "search" || !!form.querySelector("input[type=search],[role=searchbox]")),
    formHasPassword: !!form && !!form.querySelector("input[type=password]"),
    formHasFile: !!form && !!form.querySelector("input[type=file]"),
    withinSearchLandmark: !!(el.closest && el.closest("[role=search],search")),
    isFileInput: tag === "input" && inputType === "file",
    labelForFile: !!(labelFor && labelFor.type === "file") || !!(lab && lab.querySelector("input[type=file]")),
    isSelect: tag === "select", editable: !!el.isContentEditable,
    options: tag === "select" ? Array.from(el.options).slice(0, 100).map((o) => T(o.text, 80)) : [],
    dirty: fieldDirty(el), pageEdited: !!window.__blaveEdited,
    // 自己與外面每一層的代號(tvgate.js 認元件用)
    path: (() => { const out = []; for (let n = el, i = 0; n && n.getAttribute && i < 60; n = n.parentElement, i++) { const ids = []; for (const [k, a] of [["n:", "data-name"], ["q:", "data-qa-id"], ["i:", "id"], ["r:", "role"]]) { const x = n.getAttribute(a); if (x) for (const w of (a === "data-qa-id" ? String(x).split(/\s+/).filter(Boolean).slice(0, 8) : [String(x)])) ids.push(k + w.slice(0, 80)); } if (ids.length || !i) out.push(ids); } return out; })(),
  };
}

/* 這些函式以 toString() 送進頁面跑,選擇器只能寫死在函式體內(拿不到模組層變數)。
   code 編輯器容器(Monaco / CodeMirror):打字入口是容器裡的隱藏 textarea,
   value / selection 只是小緩衝區,動它動不到文件本體——清空與焦點都要另外走。 */
/* 清空欄位(fill 之前)。this = 目標元素。回 true = 是可填的欄位;
   false = 編輯器一類,呼叫端改送真鍵盤全選(Cmd/Ctrl+A),接下來的 insertText 蓋掉選取。 */
function clearField() {
  const el = this;
  if (el.closest && el.closest(".monaco-editor, .cm-editor, .CodeMirror")) return false;
  if (el.isContentEditable) { el.focus(); document.getSelection().selectAllChildren(el); return true; }
  if (!("value" in el)) return false;
  el.focus(); try { el.select(); } catch (_) { /* 不支援選取的型別 */ }
  return true;
}

/* fill 之前把焦點對到目標(Input.insertText 打進「有焦點的元素」,不走座標)。this = 目標。
   DOM.focus 對編輯面(view-lines 一類不可聚焦的 div)是 no-op;Monaco / CodeMirror 會把焦點
   轉給編輯器裡的隱藏 textarea——焦點落在同一個編輯器容器裡就算對到。都對不到回 false,
   不然 insertText 會打進頁面上別的欄位。 */
function focusTarget() {
  const el = this, sel = ".monaco-editor, .cm-editor, .CodeMirror";
  const box = (n) => (n && n.closest ? n.closest(sel) : null);
  const ok = () => {
    const f = document.activeElement;
    if (!f || f === document.body || f === document.documentElement) return false;
    if (f === el || el.contains(f) || f.contains(el)) return true;
    const eb = box(el); return !!(eb && box(f) === eb);
  };
  if (ok()) return true;
  if (el.focus) try { el.focus(); } catch (_) { /* 不可聚焦 */ }
  if (ok()) return true;
  const host = box(el);
  if (host) {
    const inp = host.querySelector('textarea, [contenteditable="true"]');
    if (inp) try { inp.focus(); } catch (_) { /* 收不了焦點 */ }
  }
  return ok();
}

/* <select> 以選項文字選。this = select。回選中的文字或 null。 */
function selectOption(text) {
  const el = this, want = String(text).trim().toLowerCase();
  const opts = Array.from(el.options || []);
  const o = opts.find((x) => x.text.trim().toLowerCase() === want) || opts.find((x) => x.text.trim().toLowerCase().includes(want));
  if (!o) return null;
  el.value = o.value;
  el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true }));
  return o.text;
}

/* 讀頁:主文 markdown + 標題大綱(帶在 markdown 裡的位置)+ 連結 + meta。上限 200k 字元。 */
function extract() {
  const MAX = 200000;
  const T = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim();
  const abs = (h) => { try { const u = new URL(h, location.href); return /^https?:$/.test(u.protocol) ? u.href : ""; } catch (_) { return ""; } };
  const SKIP = new Set(["script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed", "button", "input", "select", "textarea", "form", "nav", "footer", "aside", "dialog"]);
  const hidden = (el) => { try { const cs = getComputedStyle(el); return cs.display === "none" || cs.visibility === "hidden" || el.hidden || el.getAttribute("aria-hidden") === "true"; } catch (_) { return false; } };

  // 找主文:唯一的 <article> → <main>/[role=main] → 段落文字最多的區塊 → body
  function mainNode() {
    const arts = document.querySelectorAll("article");
    if (arts.length === 1 && T(arts[0].innerText).length > 200) return arts[0];
    const m = document.querySelector("main,[role=main]");
    if (m && T(m.innerText).length > 200) return m;
    let best = null, score = 0; const acc = new Map();
    for (const p of document.querySelectorAll("p")) {
      const par = p.parentElement; if (!par) continue;
      const v = (acc.get(par) || 0) + T(p.innerText).length; acc.set(par, v);
      if (v > score) { score = v; best = par; }
    }
    return best && score > 400 ? best : document.body;
  }
  const root = mainNode();
  let out = "", total = 0;
  const heads = [], links = [], seen = new Set();
  const push = (s) => { if (total >= MAX) return; const t = s.slice(0, MAX - total); out += t; total += t.length; };
  // 每個區塊記下字元起訖與它在文件裡的位置:主行程據此知道「這次讀了哪幾塊」,頁面上的讀取帶畫在真實位置
  const blocks = [], sx0 = window.scrollX, sy0 = window.scrollY;
  const rectOf = (n) => { try { const r = n.getBoundingClientRect(); return { top: Math.round(r.top + sy0), h: Math.round(r.height), left: Math.round(r.left + sx0), w: Math.round(r.width) }; } catch (_) { return null; } };
  const blk = (n, s) => { const at = total; push(s); if (blocks.length < 600 && total > at) { const r = rectOf(n); if (r && r.h > 0) blocks.push(Object.assign({ at, end: total }, r)); } };
  const linkRects = [];
  function inline(el) {
    let s = "";
    for (const n of el.childNodes) {
      if (s.length > 4000) break;
      if (n.nodeType === 3) s += n.nodeValue;
      else if (n.nodeType === 1) {
        const tg = n.tagName.toLowerCase();
        if (SKIP.has(tg) || hidden(n)) continue;
        if (tg === "a") { const h = abs(n.getAttribute("href")); const tx = T(inline(n)); s += h && tx ? "[" + tx + "](" + h + ")" : tx; if (h && tx && !seen.has(h) && links.length < 200) { seen.add(h); links.push({ text: tx.slice(0, 200), url: h.slice(0, 2000) }); if (linkRects.length < 40) { const r = rectOf(n); if (r && r.h > 0 && r.top - sy0 < window.innerHeight && r.top + r.h - sy0 > 0) linkRects.push(r); } } }
        else if (tg === "br") s += "\n";
        else if (tg === "code") s += "`" + T(n.innerText) + "`";
        else if (tg === "strong" || tg === "b") s += "**" + T(inline(n)) + "**";
        else if (tg === "em" || tg === "i") s += "_" + T(inline(n)) + "_";
        else s += inline(n);
      }
    }
    return s;
  }
  // 程式碼區塊每行一個區塊元素(行號對得上的那種檢視器)時逐行讀:innerText 會把空的行元素整個吃掉、
  // 只放一個 <br> 的行又多算一行,讀的人數行號就跟畫面差一行。不是這種結構的照舊用 innerText。
  // 程式碼截長一律在 fence 裡留記號(讀的人要知道後半沒讀到);cap 含記號本身
  const cut = (s, cap) => { if (s.length <= cap) return s; const mk = (n) => "\n… [truncated: " + n + " of " + s.length + " characters]"; const keep = Math.max(0, cap - mk(cap).length); return s.slice(0, keep) + mk(keep); };
  // fence 比內容裡最長的一串反引號多一個:程式碼裡的 ``` 不會提早收尾
  const fenceOf = (s) => { let m = 0; for (const x of s.match(/`+/g) || []) if (x.length > m) m = x.length; return "`".repeat(Math.max(3, m + 1)); };
  // 程式碼區塊不走 push() 的 200k 截法:那會連記號帶收尾的 fence 一起靜默切掉。先把內容截到放得下,
  // 放不下時只剩記號,整份最多超出 200k 一個記號加兩道 fence 的長度
  function codeBlk(n, s, cap) {
    let body = cut(s, Math.max(0, Math.min(cap, MAX - total - 8))), f = fenceOf(body);
    const fit = Math.max(0, MAX - total - 2 * f.length - 4);
    if (body.length > fit) { body = cut(s, fit); f = fenceOf(body); }
    const at = total, all = f + "\n" + body + "\n" + f + "\n\n";
    out += all; total += all.length;
    if (blocks.length < 600) { const r = rectOf(n); if (r && r.h > 0) blocks.push(Object.assign({ at, end: total }, r)); }
  }
  function preText(pre) {
    const texts = (b, any) => Array.from(b.childNodes).some((n) => n.nodeType === 3 && (any ? n.nodeValue : T(n.nodeValue)));
    let box = pre;
    while (box.children.length === 1 && !texts(box)) box = box.children[0];   // <pre><code>…
    const rows = Array.from(box.children), rowish = /^(block|list-item|flex|grid|table-row)$/;
    // 行與行之間夾著文字節點(在 pre 裡連換行都會畫出來)就不是這種結構
    if (rows.length < 2 || rows.length > 5000 || texts(box, true) || !rows.every((r) => hidden(r) || rowish.test(getComputedStyle(r).display))) return String(pre.innerText);
    const ls = [];
    for (const r of rows) if (!hidden(r)) ls.push(String(r.innerText).replace(/\n+$/, ""));
    return ls.join("\n");
  }
  // 不是 <pre> 的程式碼檢視器:white-space: pre 的區塊元素,裡面只有行內元素(上色用的 span、換行的 br,
  // 註解裡的網址與強調:a、b、i、em、strong、code)。一般遞迴會把每個記號拆成一段、吃掉換行與縮排;
  // 這裡整塊用 innerText 照行讀。不套 <pre> 的 2 萬:agent 靠讀回來的總字數決定要不要讀完,
  // 截在 2 萬會把大腳本報小。不是程式碼檢視器回 null
  const PHRASING = new Set(["span", "br", "a", "b", "i", "em", "strong", "code"]);
  function codeView(el) {
    let cs; try { cs = getComputedStyle(el); } catch (_) { return null; }
    if (cs.whiteSpace !== "pre" || /^(inline|contents|none)/.test(cs.display)) return null;
    let n = 0;
    for (const d of el.getElementsByTagName("*")) { if (!PHRASING.has(d.tagName.toLowerCase())) return null; n++; }
    if (!n) return null;
    const s = String(el.innerText).replace(/\n+$/, "");
    return s.includes("\n") ? s : null;
  }
  // 程式碼檢視器的行號欄:整塊只有兩個以上連續遞增的整數,而且跟附近(往上三層內)一個程式碼區塊並排——
  // 上下重疊、左右分開。文章裡的編號段落是上下疊的,不會被當成行號欄
  function gutter(el) {
    if (!/^[\s\d]+$/.test(el.textContent || "")) return false;
    const ns = T(el.innerText).split(" ");
    if (ns.length < 2 || !ns.every((x, i) => /^\d+$/.test(x) && (!i || Number(x) === Number(ns[i - 1]) + 1))) return false;
    const g = el.getBoundingClientRect();
    if (!g.height) return false;
    for (let p = el.parentElement, up = 0; p && up < 3; p = p.parentElement, up++) {
      for (const d of p.getElementsByTagName("*")) {
        if (el.contains(d) || (d.tagName.toLowerCase() !== "pre" && codeView(d) === null)) continue;
        const c = d.getBoundingClientRect();
        if (Math.min(g.bottom, c.bottom) - Math.max(g.top, c.top) > Math.min(g.height, c.height) / 2 && (g.right <= c.left + 1 || g.left >= c.right - 1)) return true;
      }
      if (p === root) break;
    }
    return false;
  }
  function block(el, depth) {
    if (total >= MAX || depth > 40) return;
    for (const n of el.childNodes) {
      if (total >= MAX) return;
      if (n.nodeType === 3) { const tx = T(n.nodeValue); if (tx) blk(el, tx + "\n\n"); continue; }
      if (n.nodeType !== 1) continue;
      const tg = n.tagName.toLowerCase();
      if (SKIP.has(tg) || hidden(n) || gutter(n)) continue;
      if (tg === "header" && n !== root && depth > 0 && !n.querySelector("h1,h2")) continue;
      const hm = /^h([1-6])$/.exec(tg);
      if (hm) { const tx = T(n.innerText); if (tx) { heads.push({ id: "h" + (heads.length + 1), level: Number(hm[1]), text: tx.slice(0, 300), at: total, r: rectOf(n) }); blk(n, "#".repeat(Number(hm[1])) + " " + tx + "\n\n"); } continue; }
      if (tg === "p" || tg === "figcaption" || tg === "dd" || tg === "dt") { const tx = T(inline(n)); if (tx) blk(n, tx + "\n\n"); continue; }
      if (tg === "li") { const tx = T(inline(n)); if (tx) blk(n, "- " + tx + "\n"); continue; }
      if (tg === "ul" || tg === "ol") { block(n, depth + 1); push("\n"); continue; }
      if (tg === "pre") { codeBlk(n, preText(n), 20000); continue; }
      if (tg === "blockquote") { const tx = T(inline(n)); if (tx) blk(n, "> " + tx + "\n\n"); continue; }
      if (tg === "table") {
        const rows = Array.from(n.querySelectorAll("tr")).slice(0, 200).map((r) => Array.from(r.children).slice(0, 20).map((c) => T(c.innerText).replace(/\|/g, "/").slice(0, 200)));
        if (rows.length) { const w = Math.max(...rows.map((r) => r.length)); blk(n, rows.map((r, i) => "| " + r.concat(Array(w - r.length).fill("")).join(" | ") + " |" + (i === 0 ? "\n|" + " --- |".repeat(w) : "")).join("\n") + "\n\n"); }
        continue;
      }
      if (tg === "img") { const alt = T(n.getAttribute("alt")); if (alt) blk(n, "[image: " + alt.slice(0, 200) + "]\n\n"); continue; }
      const cv = codeView(n);
      if (cv !== null) { codeBlk(n, cv, MAX); continue; }
      block(n, depth + 1);
    }
  }
  block(root, 0);
  // 主文區連結太少(列表頁的導覽在主文外)→ 整頁補(扣掉 nav/footer)
  if (links.length < 5) {
    for (const a of document.querySelectorAll("a[href]")) {
      if (links.length >= 200) break;
      if (a.closest("nav,footer") || hidden(a)) continue;
      const h = abs(a.getAttribute("href")), tx = T(a.innerText);
      if (h && tx.length >= 2 && !seen.has(h)) { seen.add(h); links.push({ text: tx.slice(0, 200), url: h.slice(0, 2000) }); }
    }
  }
  // meta:JSON-LD → og/article meta → <time datetime>
  const meta = { title: T(document.title).slice(0, 300), canonical: null, published: null, modified: null, author: null, site: null, description: null, lang: T(document.documentElement.lang).slice(0, 20) || null };
  const mc = (sel) => { const e = document.querySelector(sel); return e ? T(e.getAttribute("content")).slice(0, 500) || null : null; };
  try { const c = document.querySelector("link[rel=canonical]"); if (c) meta.canonical = abs(c.getAttribute("href")) || null; } catch (_) { /* 壞網址 */ }
  for (const s of Array.from(document.querySelectorAll("script[type='application/ld+json']")).slice(0, 10)) {
    try {
      const walk = (o, d) => {
        if (!o || typeof o !== "object" || d > 4) return;
        if (Array.isArray(o)) return o.forEach((x) => walk(x, d + 1));
        if (!meta.published && typeof o.datePublished === "string") meta.published = o.datePublished.slice(0, 40);
        if (!meta.modified && typeof o.dateModified === "string") meta.modified = o.dateModified.slice(0, 40);
        if (!meta.author && o.author) { const a = Array.isArray(o.author) ? o.author[0] : o.author; meta.author = T(typeof a === "string" ? a : a && a.name).slice(0, 200) || null; }
        if (o["@graph"]) walk(o["@graph"], d + 1);
      };
      walk(JSON.parse(String(s.textContent).slice(0, 200000)), 0);
    } catch (_) { /* 壞 JSON-LD */ }
  }
  meta.published = meta.published || mc("meta[property='article:published_time']") || mc("meta[name='pubdate']") || mc("meta[itemprop=datePublished]") || (document.querySelector("time[datetime]") ? T(document.querySelector("time[datetime]").getAttribute("datetime")).slice(0, 40) : null);
  meta.modified = meta.modified || mc("meta[property='article:modified_time']");
  meta.author = meta.author || mc("meta[name=author]");
  meta.site = mc("meta[property='og:site_name']");
  meta.description = mc("meta[name=description]") || mc("meta[property='og:description']");
  // doc:這份文件是不是還會走(content.js isRelay 用):主文件載完了沒、有沒有 meta refresh 等著轉走
  const refresh = !!document.querySelector("meta[http-equiv='refresh' i]");
  return { markdown: out, truncated: total >= MAX, headings: heads.slice(0, 200), links, meta, blocks, linkRects,
    view: { sy: Math.round(sy0), vh: window.innerHeight, vw: window.innerWidth, docH: document.documentElement.scrollHeight },
    doc: { complete: document.readyState === "complete", refresh } };
}

/* 搜尋結果頁:Google / DuckDuckGo html 版。不靠 Google 的 class 名(混淆、常換):主結果區裡「含 h3 的連結」就是一筆。
   vf = 這個引擎的驗證頁標記(verify.js 的表):只讀——看網址、找標記、比字,不點不填。認出是驗證頁就到此為止,不往下讀結果 */
function serp(engine, vf) {
  const T = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim();
  const text = T(document.body ? document.body.innerText : "").slice(0, 5000).toLowerCase();
  const out = { items: [], captcha: false, consent: false, url: location.href };
  if (vf) {
    const result = !!(vf.unless && document.querySelector(vf.unless));
    out.captcha = new RegExp(vf.path).test(location.pathname) || (!result && (!!document.querySelector(vf.marks) || new RegExp(vf.text).test(text)));
    if (out.captcha) return out;
  }
  if (engine === "google") {
    out.consent = /(^|\.)consent\.google\./.test(location.hostname) || !!document.querySelector("form[action*='consent.google']");
    const area = document.querySelector("#rso") || document.querySelector("#search") || document.querySelector("[role=main]") || document.body;
    for (const a of area.querySelectorAll("a[href]")) {
      const h3 = a.querySelector("h3"); if (!h3) continue;
      let snip = "", p = a;
      for (let i = 0; i < 7 && p && p !== area; i++) { p = p.parentElement; const tx = T(p && p.innerText); if (tx.length > T(a.innerText).length + 40) { snip = tx.replace(T(a.innerText), "").slice(0, 400); break; } }
      const ad = !!a.closest("#tads,#tadsb,#bottomads,[data-text-ad]");
      out.items.push({ href: a.href, title: T(h3.innerText).slice(0, 300), snippet: snip, ad });
      if (out.items.length >= 30) break;
    }
  } else {
    for (const a of document.querySelectorAll("a.result__a")) {
      const box = a.closest(".result");
      const s = box && box.querySelector(".result__snippet");
      out.items.push({ href: a.href, title: T(a.innerText).slice(0, 300), snippet: T(s && s.innerText).slice(0, 400), ad: !!(box && box.classList.contains("result--ad")) });
      if (out.items.length >= 30) break;
    }
  }
  return out;
}

/* 讀得到了沒(主文件解析完、而且有一段像樣的正文):回正文字數。只數 40 字以上的段落——導覽列、按鈕、頁尾的短字不算。
   廣告多的新聞站永遠等不到 load,但正文早就在了(index.js early) */
function readable() {
  if (document.readyState === "loading" || !document.body) return 0;
  let n = 0;
  for (const p of document.querySelectorAll("p, li, blockquote, pre, td, dd")) { const s = String(p.innerText || "").trim().length; if (s >= 40) n += s; if (n > 100000) break; }
  return n;
}

/* 頁面上找字(browser_wait until=text)。 */
function hasText(s) { return String(document.body ? document.body.innerText : "").slice(0, 2000000).includes(String(s)); }

/* 捲動。回捲完後的位置。 */
/* smoothMs > 0:展開在看的那一頁有過程地捲(rAF),捲完才回;否則瞬間。 */
function scrollPage(dir, amount, smoothMs) {
  const h = window.innerHeight * (amount === "half" ? 0.5 : 0.9);
  const done = () => ({ y: Math.round(window.scrollY), max: Math.round(document.documentElement.scrollHeight - window.innerHeight) });
  if (!smoothMs) { window.scrollBy(0, dir === "up" ? -h : h); return done(); }
  const y0 = window.scrollY, dy = dir === "up" ? -h : h, t0 = performance.now();
  return new Promise((res) => {
    const step = (now) => { const k = Math.min(1, (now - t0) / smoothMs), e = 1 - Math.pow(1 - k, 3); window.scrollTo(0, y0 + dy * e); if (k < 1) requestAnimationFrame(step); else res(done()); };
    requestAnimationFrame(step);
  });
}

/* 讀取進度(畫面的「讀取中 n/N」):主文段落數,與目前可視區在第幾段。 */
function progress() {
  const ps = document.querySelectorAll("article p, main p, p");
  const n = ps.length; let at = 0;
  for (let i = 0; i < n; i++) { const r = ps[i].getBoundingClientRect(); if (r.top > window.innerHeight * 0.4) break; at = i + 1; }
  return { n: Math.min(at, n), total: n };
}

/* 暫停自動播放的影音、靜音(省資源)。 */
function quiet() { for (const m of document.querySelectorAll("video,audio")) { try { m.pause(); m.muted = true; m.autoplay = false; } catch (_) { /* 不是媒體 */ } } return true; }

/* 頁面上的 agent 動作標記(canon 電腦版內建瀏覽器 第 4、9 條;定案 A「跟著走」,.claude/output/designer/mockup-desktop-browser-agent-cursor-2026-09-26.html)。
   WebContentsView 是原生層,畫在 app 的 DOM 上會被頁面蓋住,所以畫進頁面裡:一個 closed shadow root(頁面的 CSS 進不來),
   pointer-events:none(不擋用戶點)。顏色寫死墨/白:第三方頁面裡沒有我們的 CSS 變數;每樣都有 1px 白描邊,暗色網站也看得見。
   座標一律文件座標(可視區座標 + 捲動量),跟著頁面捲。只畫真的發生的事:沒點就不畫點擊環。
   kind:
     "ref"  { box, label }            目標框 + ref 小標
     "need" { box, label }            「由你按」框;小標靠左對齊那個元素,不超出畫面
     "move" { x, y, ms }              agent 游標從上次位置滑到 (x,y)(可視區座標),ms = 滑行時間;閒置 1.2 秒淡出
     "click"{ x, y }                  到點的點擊環(reduced 時不畫)
     "read" { rects, per, follow }    讀取帶依文件順序掃過這次讀進來的區塊(每塊 per ms),讀完留已讀線與捲軸軌標記;follow = 跟著捲
     "frames" { rects, stagger, hold } 看大綱 / 讀連結:被抽到的元素依序框一下
     "unframe"                         收掉目標框與小標(擷取落地)
     "clear"
     "settle"                          密集判定(pace.js)切到瞬間模式:正在播的標記全部跳終態
   click 帶 instant = 靜止單幀環(22px 2px 墨環,不放大不淡出;canon 第 9 條瞬間模式)。
   新的 read / frames 進來時,正在播的那一段直接跳終態。 */
function mark(kind, data, reduced) {
  const ID = "__blave_agent_marks";
  let host = document.getElementById(ID), root = host && host.__r;
  if (host && !root) { host.remove(); host = null; }   // 別的 world 建的(拿不到它的 shadow root):重建
  if (kind === "clear") { if (host) host.remove(); return true; }
  if (kind === "unframe" && !host) return true;
  if (!host) {
    host = document.createElement("div"); host.id = ID;
    host.style.cssText = "position:absolute!important;left:0!important;top:0!important;width:0!important;height:0!important;z-index:2147483647!important;pointer-events:none!important;";
    root = host.attachShadow({ mode: "closed" }); host.__r = root; host.__g = 0;
    const st = document.createElement("style");
    st.textContent = ".o{position:absolute;outline:1.5px solid #111;outline-offset:2px;border-radius:2px;box-shadow:0 0 0 1px #fff}.o.need{outline:2px solid #111;box-shadow:0 0 0 2px #fff}"
      + ".t{position:absolute;font:600 11px/14px ui-monospace,Menlo,monospace;background:#111;color:#fff;padding:0 4px;border-radius:2px;white-space:nowrap;transform:translateY(-100%);box-shadow:0 0 0 1px #fff}"
      + ".r{position:absolute;width:22px;height:22px;margin:-11px 0 0 -11px;border:2px solid #111;border-radius:50%;box-shadow:0 0 0 1px #fff,inset 0 0 0 1px #fff;animation:k .45s cubic-bezier(.23,1,.32,1) forwards}"
      + "@keyframes k{from{transform:scale(.6);opacity:1}to{transform:scale(1.6);opacity:0}}"
      + ".r.s{animation:none;transform:scale(1);opacity:1}"
      + ".c{position:absolute;left:0;top:0;display:flex;align-items:flex-start;opacity:0;transition:opacity .18s cubic-bezier(.23,1,.32,1);will-change:transform}.c.on{opacity:1}"
      + ".c svg{display:block}.c span{margin:10px 0 0 2px;padding:0 4px;border-radius:2px;background:#111;color:#fff;box-shadow:0 0 0 1px #fff;font:600 11px/14px ui-monospace,Menlo,monospace}"
      + ".b{position:absolute;background:rgba(128,128,128,.16);border-left:2px solid #111;box-shadow:-1px 0 0 #fff;opacity:0;transition:opacity .18s cubic-bezier(.23,1,.32,1),top .26s cubic-bezier(.23,1,.32,1),height .26s cubic-bezier(.23,1,.32,1)}.b.on{opacity:1}"
      + ".l{position:absolute;width:2px;background:#111;box-shadow:0 0 0 1px #fff}"
      + ".k{position:fixed;right:1px;width:5px;background:#111;box-shadow:0 0 0 1px #fff;border-radius:1px}"
      + ".f{position:absolute;outline:1.5px solid #111;outline-offset:2px;box-shadow:0 0 0 2px #fff;border-radius:2px;transition:opacity .18s cubic-bezier(.23,1,.32,1)}";
    root.appendChild(st);
    (document.body || document.documentElement).appendChild(host);
  }
  const sx = window.scrollX, sy = window.scrollY;
  const el = (cls, css, text) => { const e = document.createElement("div"); e.className = cls; e.style.cssText = css; if (text) e.textContent = text; root.appendChild(e); return e; };
  const px = (r) => "left:" + r.left + "px;top:" + r.top + "px;width:" + r.w + "px;height:" + r.h + "px";
  const cursor = () => {
    let c = root.querySelector(".c");
    if (!c) { c = el("c", ""); c.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16"><path d="M2 1l11 7-5 1-2 5z" fill="#111" stroke="#fff" stroke-width="1"/></svg><span>agent</span>'; c.__x = sx + window.innerWidth / 2; c.__y = sy + window.innerHeight / 2; c.style.transform = "translate(" + c.__x + "px," + c.__y + "px)"; }
    return c;
  };
  const idle = (c) => { clearTimeout(c.__idle); c.__idle = setTimeout(() => c.classList.remove("on"), 1200); };
  if (kind === "settle") {
    // 密集觸發:前一動作還在播的標記跳終態(讀取帶 → 已讀線+捲軌;環/框收掉;游標跳到目標)
    host.__g++;
    if (host.__fin) { const f = host.__fin; host.__fin = null; f(); }
    for (const n of Array.from(root.querySelectorAll(".b,.f,.r"))) n.remove();
    const c0 = root.querySelector(".c");
    if (c0) { c0.style.transition = "opacity .18s cubic-bezier(.23,1,.32,1)"; c0.style.transform = "translate(" + c0.__x + "px," + c0.__y + "px)"; }
    return true;
  }
  if (kind === "ref" || kind === "need") {
    for (const n of Array.from(root.querySelectorAll(".o,.t"))) n.remove();
    const b = data.box;
    el(kind === "need" ? "o need" : "o", "left:" + (b.x + sx) + "px;top:" + (b.y + sy) + "px;width:" + b.w + "px;height:" + b.h + "px");
    // canon 第 4 條裁定:@eN 小標對用戶不顯示,只留目標 outline;開發旗標(data.tag)開才畫。
    // 「由你按」(need)照舊——那是給用戶的指示,不是內部定位代號
    if (kind === "need" || data.tag) {
      // 元素貼在可視區頂端、上方放不下 16px 的小標 → 改貼在元素下方
      const above = b.y >= 18;
      // 翻到下方時貼元素左下(游標的「agent」小標在元素中心偏右下,不疊在一起)
      const tag = el("t", "left:" + (above ? b.x + b.w + sx - 2 : b.x + sx) + "px;top:" + (above ? b.y + sy - 2 : b.y + b.h + sy + 2) + "px", String(data.label || "").slice(0, 40));
      if (kind === "need") tag.style.left = Math.max(2, Math.min(b.x, window.innerWidth - tag.offsetWidth - 2)) + sx + "px";
      if (!above) tag.style.transform = "none";
    }
    return true;
  }
  if (kind === "move") {
    const c = cursor(), x = data.x + sx, y = data.y + sy, ms = reduced ? 0 : Math.max(0, data.ms || 0);
    c.style.transition = "opacity .18s cubic-bezier(.23,1,.32,1),transform " + ms + "ms cubic-bezier(.23,1,.32,1)";
    c.classList.add("on"); void c.offsetWidth;
    c.style.transform = "translate(" + x + "px," + y + "px)"; c.__x = x; c.__y = y;
    idle(c); return true;
  }
  if (kind === "unframe") { for (const n of Array.from(root.querySelectorAll(".o,.t"))) n.remove(); return true; }   // 擷取落地:收框
  if (kind === "click") {
    for (const n of Array.from(root.querySelectorAll(".o,.t"))) n.remove();   // 點擊落地:收框
    const c = root.querySelector(".c"); if (c) idle(c);
    if (reduced) return true;   // 減少動態優先:連靜止單幀環都不出
    const r = el(data.instant ? "r s" : "r", "left:" + (data.x + sx) + "px;top:" + (data.y + sy) + "px");
    setTimeout(() => r.remove(), 600);
    return true;
  }
  const g = ++host.__g;
  host.__fin = null;   // 舊讀取帶的落定收尾跟著作廢(新的 read / frames 接手畫面)
  for (const n of Array.from(root.querySelectorAll(".b,.f"))) n.remove();
  if (kind === "read") {
    const rects = (data.rects || []).slice(0, 400);
    if (!rects.length) return true;
    const top = Math.min(...rects.map((r) => r.top)), bot = Math.max(...rects.map((r) => r.top + r.h)), left = Math.min(...rects.map((r) => r.left));
    const finish = (force) => {
      if (!force && host.__g !== g) return;
      host.__fin = null;
      const b = root.querySelector(".b"); if (b) b.remove();
      el("l", "left:" + (left - 12) + "px;top:" + top + "px;height:" + (bot - top) + "px");   // 已讀線:跟讀取帶的左線同一個 x
      const dh = Math.max(document.documentElement.scrollHeight, 1), vh = window.innerHeight;   // 捲軸軌上標已讀範圍
      el("k", "top:" + Math.round(top / dh * vh) + "px;height:" + Math.max(3, Math.round((bot - top) / dh * vh)) + "px");
    };
    if (reduced || !data.per) { finish(); return true; }
    host.__fin = () => finish(true);   // settle(密集切換)把這一段帶落定
    const band = el("b", ""); let i = 0;
    const scrollTo = (y) => {   // 跟著捲:--motion-travel 近似的 rAF 平滑捲
      const y0 = window.scrollY, dy = y - y0, t0 = performance.now();
      const step = (now) => { if (host.__g !== g) return; const k = Math.min(1, (now - t0) / 260), e = 1 - Math.pow(1 - k, 3); window.scrollTo(window.scrollX, y0 + dy * e); if (k < 1) requestAnimationFrame(step); };
      requestAnimationFrame(step);
    };
    const next = () => {
      if (host.__g !== g) return;
      if (i >= rects.length) return finish();
      const r = rects[i++];
      band.style.cssText = "left:" + (left - 12) + "px;top:" + r.top + "px;width:" + (r.left + r.w + 12 - (left - 12)) + "px;height:" + r.h + "px";
      band.classList.add("on");
      if (data.follow && (r.top < window.scrollY + 40 || r.top + r.h > window.scrollY + window.innerHeight - 40)) scrollTo(Math.max(0, r.top - window.innerHeight * 0.35));
      setTimeout(next, data.per);
    };
    next();
    return true;
  }
  if (kind === "frames") {
    const rects = (data.rects || []).slice(0, 40), hold = reduced ? 600 : (data.hold || 600), stagger = reduced ? 0 : (data.stagger || 0);
    rects.forEach((r, j) => setTimeout(() => {
      if (host.__g !== g) return;
      const f = el("f", px(r));
      setTimeout(() => { if (reduced) f.remove(); else { f.style.opacity = "0"; setTimeout(() => f.remove(), 200); } }, hold);
    }, j * stagger));
    return true;
  }
  return true;
}

/* 截圖前遮敏感欄位(稽核 S2):列出「有值」的輸入欄位給主行程用 gate.sensitiveField 判,再把判中的蓋掉。
   欄位描述只含判斷要的那幾項,不含值本身。 */
function fieldCandidates() {
  const T = (x, n) => String(x == null ? "" : x).replace(/\s+/g, " ").trim().slice(0, n || 120);
  // 欄位長什麼樣(gate.js sensitiveField 用;describe 與 fieldCandidates 各放一份,兩份要一樣)。codeBoxes = 一格一碼:旁邊至少四格都只收一個字
  const hint = (e) => {
    const A = (x, k) => String((x.getAttribute && x.getAttribute(k)) || ""), one = (x) => A(x, "maxlength") === "1";
    let codeBoxes = false;
    if ((e.tagName || "").toLowerCase() === "input") for (let p = e.parentNode, i = 0; p && p.querySelectorAll && i < 6; p = p.parentNode, i++) {
      const all = Array.from(p.querySelectorAll("input")).filter((x) => !/^(hidden|checkbox|radio|button|submit|image|reset|file|range|color)$/i.test(A(x, "type"))), n = all.filter(one).length;
      if (n < 4) continue;
      codeBoxes = one(e) || (n >= all.length - 1 && (Number(A(e, "maxlength")) > 0 || /^numeric$/i.test(A(e, "inputmode"))));   // 第一格常放寬,讓人整組貼上
      break;
    }
    const by = A(e, "aria-labelledby").split(/\s+/).filter(Boolean).slice(0, 4).map((x) => { const n = document.getElementById(x); return n ? String(n.textContent || "").slice(0, 200) : ""; }).join(" ");
    return { inputMode: A(e, "inputmode").slice(0, 20), maxLength: Number(A(e, "maxlength")) || 0, codeBoxes, labelledBy: by.replace(/\s+/g, " ").trim().slice(0, 120) };
  };
  const out = [];
  const els = Array.from(document.querySelectorAll("input, textarea, [contenteditable=''], [contenteditable=true]"));
  for (let i = 0; i < els.length && out.length < 400; i++) {
    const el = els[i];
    const val = el.isContentEditable ? el.textContent : el.value;
    if (!val) continue;
    let label = ""; try { if (el.labels && el.labels.length) label = el.labels[0].innerText; } catch (_) { /* 不是可標籤元素 */ }
    out.push({ ...hint(el), i, editable: !!el.isContentEditable, title: T(el.getAttribute("title")), tag: el.tagName.toLowerCase(), type: T(el.getAttribute("type"), 40).toLowerCase(), autocomplete: T(el.getAttribute("autocomplete"), 80),
      fieldName: T(el.getAttribute("name"), 80), id: T(el.id, 80), label: T(label), placeholder: T(el.getAttribute("placeholder")), ariaLabel: T(el.getAttribute("aria-label")) });
  }
  return out;
}
/* 蓋掉第 idx 個欄位(fieldCandidates 的編號)與金流商的 iframe(卡號欄常在第三方 iframe 裡,我們看不進去)。
   回實際蓋掉幾個欄位;主行程比對數量,對不上就不拍。 */
function maskFields(idx, payHostRe) {
  const ID = "__blave_mask";
  const old = document.getElementById(ID); if (old) old.remove();
  const host = document.createElement("div"); host.id = ID;
  host.style.cssText = "position:absolute!important;left:0!important;top:0!important;width:0!important;height:0!important;z-index:2147483647!important;pointer-events:none!important;";
  const root = host.attachShadow({ mode: "closed" });
  const els = Array.from(document.querySelectorAll("input, textarea, [contenteditable=''], [contenteditable=true]"));
  const sx = window.scrollX, sy = window.scrollY, re = new RegExp(payHostRe, "i");
  const box = (r) => { const b = document.createElement("div"); b.style.cssText = "position:absolute;left:" + (r.left + sx - 2) + "px;top:" + (r.top + sy - 2) + "px;width:" + (r.width + 4) + "px;height:" + (r.height + 4) + "px;background:#111;border:1px solid #fff"; root.appendChild(b); };
  let n = 0;
  for (const i of idx) { const el = els[i]; if (!el) continue; box(el.getBoundingClientRect()); n++; }
  for (const f of Array.from(document.querySelectorAll("iframe"))) {
    let h = ""; try { h = new URL(f.src, location.href).hostname; } catch (_) { /* 沒有 src */ }
    if (h && re.test(h)) box(f.getBoundingClientRect());
  }
  (document.body || document.documentElement).appendChild(host);
  return n;
}
/* { n, edited }:n = 有幾個欄位留著跟載入時不一樣的內容(用戶填到一半的表單;規則同 describe 的 dirty),只回數量不回值;
   edited = 這份文件有人改過欄位(watchEdits)。搜尋框、勾選框、按鈕、隱藏欄位不算;唯讀與停用的不算 */
function dirtyFields() {
  const SKIP = ["hidden", "checkbox", "radio", "button", "submit", "image", "reset", "file", "range", "color", "search"];
  const fieldDirty = (e) => { const g = (e.tagName || "").toLowerCase(); if (e.__blaveTyped) return true; if (e.__blaveAgentFilled) return false; if (g === "select") return Array.from(e.options || []).some((o) => o.selected !== o.defaultSelected); if (g === "input" || g === "textarea") return !!e.value && e.value !== e.defaultValue; if (e.isContentEditable && e.querySelectorAll) { for (const x of e.querySelectorAll("*")) if (x.__blaveTyped) return true; } return false; };
  const els = document.querySelectorAll("input, textarea, select, [contenteditable]");
  let n = 0;
  for (let i = 0; i < els.length && i < 2000; i++) {
    const el = els[i];
    if (el.disabled || el.readOnly) continue;
    if (el.tagName === "INPUT" && SKIP.indexOf(String(el.type || "text").toLowerCase()) >= 0) continue;
    if (el.hasAttribute && el.hasAttribute("contenteditable") && !el.isContentEditable) continue;
    if (fieldDirty(el)) n++;
  }
  return { n, edited: !!window.__blaveEdited };
}
function unmaskFields() { const h = document.getElementById("__blave_mask"); if (h) h.remove(); return true; }

/* 拍縮圖 / 來源快照 / 截圖前把頁面裡的 agent 標記藏起來(縮圖上的標記只由 app 那一層畫,不然會出現兩個游標) */
/* 元素(this)自己或裡面還沒載完的圖有幾張(擷取用)。loading="lazy" 的圖捲進畫面才開始抓,PNG 由上往下解:
   沒載完就拍,拿到的是上半張圖、下半是頁面底色。沒有來源的、看不見的(追蹤像素)不算;載失敗的(complete 但沒有尺寸)不會再來,也不算。
   還沒載完的 lazy 圖順手改成 eager:lazy 要等頁面出畫面才判「進了可視區」,停在視窗外的分頁不出畫面,等再久也不會開始抓(實測) */
function pendingPictures() {
  const el = this, list = [];
  if (el.tagName === "IMG") list.push(el);
  if (el.querySelectorAll) for (const im of el.querySelectorAll("img")) { list.push(im); if (list.length >= 200) break; }
  let n = 0;
  for (const im of list) {
    if (im.complete || !(im.currentSrc || im.getAttribute("src") || im.getAttribute("srcset"))) continue;
    const r = im.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    if (im.loading === "lazy") im.loading = "eager";
    n++;
  }
  return n;
}
/* 圖表物件樹裡每一列的眼睛(那顆鈕沒有念得出來的名字):元素與那一列的字、現在看得到還是收著 */
function treeEyes() { return Array.from(document.querySelectorAll('[data-name="tree"] [data-name="hide"]')).slice(0, 80); }
function treeEye() {
  let row = this; for (let i = 0; i < 6 && row && !row.querySelector('[data-type="data-source"]'); i++) row = row.parentElement;
  const n = row && row.querySelector('[data-type="data-source"]'), name = String(n ? n.textContent : "").replace(/\s+/g, " ").trim().slice(0, 80);
  return JSON.stringify(name) + (this.getAttribute("data-active") === "true" ? " hidden" : " shown");
}
function marksVisible(on) { const h = document.getElementById("__blave_agent_marks"); if (h) h.style.setProperty("visibility", on ? "visible" : "hidden", "important"); return true; }

module.exports = { near, mark, marksVisible, treeEyes, treeEye, pendingPictures, describe, fieldCandidates, dirtyFields, watchEdits, agentInput, realLink, bare, face, input: whole(input), pressDirect: whole(pressDirect), pressKeyDirect: whole(pressKeyDirect), dropFocus, maskFields, unmaskFields, clearField, focusTarget, selectOption, extract, serp, hasText, readable, scrollPage, progress, quiet };
