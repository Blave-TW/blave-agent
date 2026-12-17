// 聊天欄膠捲捲到最新那張(spec clarify-form-v2-2026-12-16 A6.1;稽核 clarify-a-2026-12-17 P2-1;設計師 clarify-a-chart-font §3):
// 從 app.js 原文切出來跑,假 DOM 帶捲動幾何、瀏覽器夾位、scroll-snap 自己對位與 frame 派發。
//   ① 一張變兩張:圖載入後跳到最右;程式捲動不記 chat_img_scroll
//   ② 加第三張:加圖前停在最右 → 跟著捲(載入後再對一次)
//   ③ 用戶往回捲(手勢):記一次 chat_img_scroll;之後加圖、圖載入、聊天欄收起時加圖都不動他
//   ④ 圖晚載入:加圖時跟、載入前用戶自己捲過 → 載入後不動
//   ⑤ 載入歷史:一串 addImage、圖陸續載入、聊天欄晚顯示(ResizeObserver)都不送 chat_img_scroll
//   ⑥ chat_img_scroll 只認手勢:聊天欄變寬的夾位、加圖與圖載入後 snap 自己對位、收起再顯示都不送,
//      點過圖(手勢沒帶出捲動)之後的夾位也不送;方向鍵、Tab 走進來帶出的捲動照送
//   ⑦ 焦點框看得到時不捲(加圖、晚到的 load);焦點離開後照規則跟;滑鼠點過、關掉放大檢視(沒有焦點框)照跟
//   ⑧ 只動這一排:不 focus、直接跳(behavior instant)
// 跑法:node tests/check_shell_img_strip_follow.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const app = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + JSON.stringify(d))); if (!c) red++; };
const cutFn = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const cutConst = (s, name) => { const m = new RegExp("^const " + name + " = [^\\n]*;$", "m").exec(s); if (!m) throw new Error("no " + name); return m[0]; };

const IMG_W = 300, GAP = 8;
let VIEW = 400, scrollQ = [], rafQ = [], focused = 0, behaviors = [];
class N {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null; this.className = ""; this.dataset = {}; this.attrs = {}; this.style = {}; this.on = {}; this.hidden = false; this.textContent = ""; this._left = 0; this.loaded = false; this.focusVisible = false; }
  get classList() { const n = this; return { contains: (c) => n.className.split(/\s+/).includes(c), add: (c) => { n.className = (n.className + " " + c).trim(); } }; }
  appendChild(c) { if (c.parentNode) c.parentNode.children.splice(c.parentNode.children.indexOf(c), 1); c.parentNode = this; this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  replaceWith(n) { const p = this.parentNode, i = p.children.indexOf(this); if (n.parentNode) n.parentNode.children.splice(n.parentNode.children.indexOf(n), 1); p.children[i] = n; n.parentNode = p; this.parentNode = null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get previousElementSibling() { const p = this.parentNode; return p ? p.children[p.children.indexOf(this) - 1] || null : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k]; }
  addEventListener(e, f) { (this.on[e] = this.on[e] || []).push(f); }
  fire(e, ev) { (this.on[e] || []).forEach((f) => f(ev || {})); }
  focus() { focused++; let n = this.parentNode; while (n) { n.fire("focusin", { target: this }); n = n.parentNode; } }   // focusin 會冒泡
  // 真的 scrollIntoView:把這一格捲進膠捲的可視範圍(這裡簡化成捲到它的左緣)
  scrollIntoView() { const sc = this.parentNode; if (sc) sc.scrollLeft = sc.children.indexOf(this) * (IMG_W + GAP); }
  matches(sel) { if (sel === ":focus-visible") return this.focusVisible; return sel.split(",").some((s) => { const last = s.trim().split(/\s+/).pop(), [tag, ...cls] = last.split("."); return (!tag || this.tagName === tag.toUpperCase()) && cls.every((c) => this.classList.contains(c)); }); }
  closest(sel) { let n = this; while (n) { if (n.matches && n.matches(sel)) return n; n = n.parentNode; } return null; }
  all() { return [this].concat(...this.children.map((c) => c.all())); }
  querySelectorAll(sel) { if (sel === ":focus-visible") return this.all().slice(1).filter((n) => n.focusVisible); return this.all().slice(1).filter((n) => sel.split(",").some((s) => { const parts = s.trim().split(/\s+/); return n.matches(parts[parts.length - 1]) && (parts.length < 2 || !!(n.parentNode && n.parentNode.closest(parts[0]))); })); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  // 捲動幾何:只有 .img-strip-sc 用得到。圖載入前寬 0(同真的 img 解碼前)
  get clientWidth() { return this.shown === false ? 0 : VIEW; }
  get scrollWidth() { if (this.shown === false) return 0; const ws = this.children.map((b) => (b.children[0] && b.children[0].loaded ? IMG_W : 0)); return Math.max(this.clientWidth, ws.reduce((a, b) => a + b, 0) + GAP * Math.max(0, ws.length - 1)); }
  get scrollLeft() { return this._left; }
  set scrollLeft(v) { const nv = Math.max(0, Math.min(v, this.scrollWidth - this.clientWidth)); if (nv !== this._left) { this._left = nv; if (!scrollQ.includes(this)) scrollQ.push(this); } }
  scrollTo(o) { behaviors.push(o.behavior); this.scrollLeft = o.left; }
  // 版面變了(變寬、收起、加圖):瀏覽器夾位,scroll-snap 再對到最近一格(不在最右時往一格的左緣對);都排一個 scroll 事件
  relayout() { this.scrollLeft = this._left; const g = IMG_W + GAP, snapped = Math.round(this._left / g) * g; if (this._left < this.scrollWidth - this.clientWidth && snapped !== this._left) this.scrollLeft = snapped; }
}
// 一個 frame:排著的 scroll 事件先派發,再跑 rAF。版面變動(夾位、snap)與 ResizeObserver 在它之前(resize())
const ROs = [];
const frame = () => { const s = scrollQ; scrollQ = []; s.forEach((n) => n.fire("scroll")); const r = rafQ; rafQ = []; r.forEach((f) => f()); };
const frames = (k) => { for (let i = 0; i < k; i++) frame(); };
const resize = (sc, fn) => { fn(); sc.relayout(); ROs.filter((r) => r.n === sc).forEach((r) => r.f()); };
const chat = new N("div"), busyEl = new N("div"), tracked = [];
const ctx = { document: { createElement: (t) => new N(t), activeElement: null }, chatEl: () => chat, busy: { el: busyEl }, busyPin: () => chat.appendChild(busyEl), scrollChat: () => {},
  t: (k, v) => k + (v ? JSON.stringify(v) : ""), trackFeature: (n) => tracked.push(n), requestAnimationFrame: (f) => rafQ.push(f),
  ResizeObserver: class { constructor(f) { this.f = f; ROs.push(this); } observe(n) { this.n = n; } }, lbOpen: () => {}, setTimeout: (f) => f() };
vm.runInNewContext([cutConst(app, "IMG_DRAG_PX"), cutConst(app, "IMG_STRIP_KEYS")].join("\n") + "\n"
  + ["chatImgQuiet", "chatImgHand", "chatImgAtEnd", "chatImgFocusShown", "chatImgToEnd", "chatImgPrev", "chatImgBtn", "chatImgStrip", "chatImgRelabel", "addImage"].map((n) => cutFn(app, n)).join("\n")
  + "\nthis.add = addImage;", ctx);
const imgs = (strip) => strip.querySelectorAll(".img-zoom").map((b) => b.children[0]);
const btns = (strip) => strip.querySelectorAll(".img-zoom");
// 圖載入:load 事件先跑(task),之後的版面 snap 才帶出 scroll
const load = (im) => { im.loaded = true; im.fire("load"); const sc = im.parentNode && im.parentNode.parentNode; if (sc && sc.classList.contains("img-strip-sc")) sc.relayout(); };
const scOf = (strip) => strip.querySelector(".img-strip-sc");
const maxOf = (sc) => sc.scrollWidth - sc.clientWidth;
const scrolls = () => tracked.filter((n) => n === "chat_img_scroll").length;
const newStrip = (names) => { const t = new N("div"); t.className = "msg ai"; chat.appendChild(t); names.forEach((x) => ctx.add(x + ".png", "")); return chat.children.filter((n) => n.classList.contains("img-strip")).pop(); };
const addTo = (strip, name) => { ctx.add(name + ".png", ""); scOf(strip).relayout(); };

// ①
ctx.add("a.png", ""); load(chat.children[0].querySelector("img")); frames(3);
ctx.add("b.png", ""); frames(3);
const strip = chat.children[0], sc = scOf(strip);
load(imgs(strip)[0]); load(imgs(strip)[1]); frames(3);
ok("① 一張變兩張:圖載入後跳到最右", sc.scrollLeft === maxOf(sc) && maxOf(sc) > 0, [sc.scrollLeft, maxOf(sc)]);
ok("① 自動捲到最右不送 chat_img_scroll", scrolls() === 0, tracked);

// ②
addTo(strip, "c"); frames(3);
const beforeLoad = sc.scrollLeft;
load(imgs(strip)[2]); frames(3);
ok("② 加第三張(加圖前停在最右):新圖載入後對到新的最右", sc.scrollLeft === maxOf(sc) && sc.scrollLeft > beforeLoad, [beforeLoad, sc.scrollLeft, maxOf(sc)]);
ok("② 仍然沒有 chat_img_scroll", scrolls() === 0, tracked);

// ③
sc.fire("wheel"); sc.scrollLeft = 0; frames(1);
ok("③ 用戶手勢捲動照送一次 chat_img_scroll", scrolls() === 1, tracked);
sc.fire("wheel"); sc.scrollLeft = 50; frames(1);
ok("③ 同一條再捲不重送", scrolls() === 1, tracked);
sc.fire("wheel"); sc.scrollLeft = 0; frames(1);
addTo(strip, "d"); frames(3); load(imgs(strip)[3]); frames(3);
ok("③ 用戶往回看舊圖時加圖:不動他(載入後也不動)", sc.scrollLeft === 0 && maxOf(sc) > 0, sc.scrollLeft);
sc.shown = false; ctx.add("d2.png", ""); sc.shown = true; frames(3); load(imgs(strip)[4]); ROs.find((r) => r.n === sc).f(); frames(3);
ok("③ 聊天欄收起時加圖(寬 0 量不到):沿用「不跟」,顯示後也不動他", sc.scrollLeft === 0 && strip.blaveFollow === false, [sc.scrollLeft, strip.blaveFollow]);

// ④
const s2 = newStrip(["e", "f"]), sc2 = scOf(s2);
load(imgs(s2)[0]); load(imgs(s2)[1]); frames(3);
const n0 = scrolls();
addTo(s2, "g"); frames(3);
sc2.fire("touchstart"); sc2.scrollLeft = 10; frames(1);
load(imgs(s2)[2]); frames(3);
ok("④ 圖晚載入:這段期間用戶自己捲過 → 載入後不跳到最右", sc2.scrollLeft < maxOf(sc2), [sc2.scrollLeft, maxOf(sc2)]);
ok("④ 那次手勢捲動照送一次", scrolls() === n0 + 1, tracked);

// ⑤
const n1 = scrolls();
const s3 = newStrip(["h", "i", "j", "k"]), sc3 = scOf(s3);
sc3.shown = false;
imgs(s3).forEach(load); frames(3);
ok("⑤ 聊天欄還沒顯示時:沒地方捲、不出錯", sc3.scrollLeft === 0);
resize(sc3, () => { sc3.shown = true; }); frames(3);
ok("⑤ 聊天欄顯示(ResizeObserver):跳到最右", sc3.scrollLeft === maxOf(sc3) && maxOf(sc3) > 0, [sc3.scrollLeft, maxOf(sc3)]);
ok("⑤ 載入歷史不送 chat_img_scroll", scrolls() === n1, tracked);

// ⑥ 只認手勢
{ const s = newStrip(["l", "m", "n"]), c = scOf(s); imgs(s).forEach(load); frames(3);
  const n = scrolls(), atEnd = c.scrollLeft === maxOf(c) && maxOf(c) > 0;
  resize(c, () => { VIEW = 560; }); frames(3);
  ok("⑥ 停在最右時聊天欄變寬:瀏覽器夾位帶出的 scroll 不送", atEnd && scrolls() === n, [atEnd, scrolls() - n]);
  resize(c, () => { VIEW = 400; }); frames(3);
  ok("⑥ 再變窄:照跟到新的最右,也不送", c.scrollLeft === maxOf(c) && scrolls() === n, [c.scrollLeft, maxOf(c)]);
  c.fire("pointerdown", { pointerType: "touch" }); frames(1);   // 點了一下圖,沒有捲動
  s.blaveFollow = true;
  resize(c, () => { VIEW = 700; }); frames(3);
  ok("⑥ 點過圖(手勢沒帶出捲動)之後變寬夾位:不送", scrolls() === n, scrolls() - n);
  resize(c, () => { c.shown = false; }); frames(2); resize(c, () => { c.shown = true; VIEW = 400; }); frames(3);
  ok("⑥ 收起再顯示:不送", scrolls() === n, scrolls() - n);
  addTo(s, "o"); frames(3); load(imgs(s)[3]); frames(3);
  ok("⑥ 加圖、圖載入時 snap 自己對位:不送", scrolls() === n, scrolls() - n);
  c.fire("keydown", { key: "a" });
  ok("⑥ 其他按鍵不算手勢", s.blaveFollow === true && !s.blaveGesture, [s.blaveFollow, s.blaveGesture]);
  c.fire("keydown", { key: "ArrowLeft" }); c.scrollLeft = 0; frames(1);
  ok("⑥ 方向鍵帶出的捲動照送一次(方向鍵算手勢、從此不跟)", scrolls() === n + 1 && s.blaveFollow === false, [scrolls() - n, s.blaveFollow]); }
// 手勢旗標殘留(點了圖、沒捲)時,加圖與圖載入後 snap 自己對位也不送
{ const s = newStrip(["z1", "z2"]), c = scOf(s); imgs(s).forEach(load); frames(3);
  const n = scrolls();
  c.fire("pointerdown", { pointerType: "touch" }); frames(1);
  addTo(s, "z3"); frames(3);
  ok("⑥ 點過圖之後加圖:snap 對位帶出的 scroll 不送", scrolls() === n, scrolls() - n);
  c.fire("pointerdown", { pointerType: "touch" }); frames(1);
  load(imgs(s)[2]); frames(3);
  ok("⑥ 點過圖之後圖載入:snap 對位帶出的 scroll 不送", scrolls() === n, scrolls() - n); }
{ const s = newStrip(["p", "q", "r"]), c = scOf(s); imgs(s).forEach(load); frames(3);
  const n = scrolls();
  btns(s)[0].focusVisible = true; c.fire("focusin", { target: btns(s)[0] }); frames(1);
  ok("⑥ Tab 走到第一張:scrollIntoView 帶出的捲動照送(用戶在看那張)", scrolls() === n + 1 && c.scrollLeft === 0, [scrolls() - n, c.scrollLeft]);

  // ⑦ 焦點框
  addTo(s, "s"); frames(3); load(imgs(s)[3]); frames(3);
  ok("⑦1 焦點框在第一張時加圖:scrollLeft 不變", c.scrollLeft === 0, c.scrollLeft);
  btns(s)[0].focusVisible = false; c.fire("wheel"); c.scrollLeft = maxOf(c); frames(1);
  btns(s)[3].focusVisible = true; addTo(s, "t"); frames(3); load(imgs(s)[4]); frames(3);
  ok("⑦2 焦點框在一張圖上時,晚到的 load:不捲(焦點那張不被推出去)", c.scrollLeft < maxOf(c), [c.scrollLeft, maxOf(c)]);
  btns(s)[3].focusVisible = false; c.fire("wheel"); c.scrollLeft = maxOf(c); frames(1);
  addTo(s, "u"); frames(3); load(imgs(s)[5]); frames(3);
  ok("⑦3 焦點移到輸入框後加圖(原本停在最右):捲到最右", c.scrollLeft === maxOf(c), [c.scrollLeft, maxOf(c)]); }
{ const s = newStrip(["v", "w"]), c = scOf(s); imgs(s).forEach(load); frames(3);
  ctx.document.activeElement = btns(s)[0];   // 滑鼠點開放大檢視、關掉:焦點回到那張,但沒有焦點框
  addTo(s, "x"); frames(3); load(imgs(s)[2]); frames(3);
  ok("⑦4 滑鼠點開放大檢視再關掉(焦點在圖上、沒有焦點框)之後加圖:照常捲到最右", c.scrollLeft === maxOf(c) && maxOf(c) > 0, [c.scrollLeft, maxOf(c)]);
  c.fire("pointerdown", { pointerType: "mouse", button: 0 }); c.scrollLeft = 0; frames(1); c.scrollLeft = maxOf(c); frames(1);
  addTo(s, "y"); frames(3); load(imgs(s)[3]); frames(3);
  ok("⑦5 拖回最右後(焦點留在點過的那張、沒有焦點框)加圖:照常捲到最右", c.scrollLeft === maxOf(c), [c.scrollLeft, maxOf(c)]);
  ctx.document.activeElement = null; }

{ const t = new N("div"); t.className = "msg ai"; chat.appendChild(t); ctx.add("f1.png", "");
  const fig = chat.lastElementChild === busyEl ? busyEl.previousElementSibling : chat.lastElementChild, first = fig.querySelector(".img-zoom");
  ctx.document.activeElement = first; const f0 = focused;
  ctx.add("f2.png", ""); ctx.document.activeElement = null;
  const s = chat.children.filter((n) => n.classList.contains("img-strip")).pop();
  ok("⑦6 有焦點的那張併成膠捲:焦點還給它,但這次 focusin 不算用戶手勢", focused === f0 + 1 && s.blaveGesture === false, [focused - f0, s.blaveGesture]);
  focused = f0; }
ok("⑧ 只動這一排:程式捲動不 focus;一律 behavior instant", focused === 0 && behaviors.length > 0 && behaviors.every((b) => b === "instant"), [focused, behaviors]);
const stripSrc = cutFn(app, "chatImgStrip");
ok("⑧ 手勢清單:wheel、touchstart、pointerdown、方向鍵/Home/End/PageUp/PageDown;focusin 只亮埋點旗標、不關跟隨", /sc\.addEventListener\("wheel", hand/.test(stripSrc) && /sc\.addEventListener\("touchstart", hand/.test(stripSrc)
  && /sc\.addEventListener\("pointerdown", \(e\) => \{ hand\(\);/.test(stripSrc) && cutConst(app, "IMG_STRIP_KEYS").includes('"ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"')
  && /if \(b\) \{ el\.blaveGesture = true; b\.scrollIntoView/.test(stripSrc));
ok("⑧ 焦點框用 :focus-visible 判(不用 activeElement)", /el\.querySelector\(":focus-visible"\)/.test(cutFn(app, "chatImgFocusShown")) && !/activeElement/.test(cutFn(app, "chatImgToEnd")));

console.log(red ? `\n${red} FAILED` : "\nALL PASS");
process.exit(red ? 1 : 0);
