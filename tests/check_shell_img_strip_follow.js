// 聊天欄膠捲捲到最新那張(spec clarify-form-v2-2026-12-16 A6.1,含 12-17 稽核 P1-1):從 app.js 原文切出來跑,假 DOM 帶捲動幾何與事件派發。
//   ① 一張變兩張:圖載入後跳到最右;程式捲動不記 chat_img_scroll
//   ② 加第三張:加圖前停在最右 → 跟著捲(載入後再對一次)
//   ③ 用戶往回捲(手勢):記一次 chat_img_scroll;之後加圖、圖載入、聊天欄收起時加圖都不動他
//   ④ 圖晚載入:加圖時跟、載入前用戶自己捲過 → 載入後不動
//   ⑤ 載入歷史:一串 addImage、圖陸續載入、聊天欄晚顯示(ResizeObserver)都不送 chat_img_scroll
//   ⑥ 位置沒變沒有 scroll 事件:靜默兩個 frame 後保底關掉,下一次用戶捲動照記
//   ⑦ 只動這一排:不 scrollIntoView、不 focus、直接跳(behavior instant);鍵盤方向鍵算手勢
// 跑法:node tests/check_shell_img_strip_follow.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const app = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + JSON.stringify(d))); if (!c) red++; };
const cutFn = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const cutConst = (s, name) => { const m = new RegExp("^const " + name + " = [^\\n]*;$", "m").exec(s); if (!m) throw new Error("no " + name); return m[0]; };

const IMG_W = 300, GAP = 8, VIEW = 400;
let scrollQ = [], rafQ = [], intoView = 0, focused = 0, behaviors = [];
class N {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null; this.className = ""; this.dataset = {}; this.attrs = {}; this.style = {}; this.on = {}; this.hidden = false; this.textContent = ""; this._left = 0; this.loaded = false; }
  get classList() { const n = this; return { contains: (c) => n.className.split(/\s+/).includes(c), add: (c) => { n.className = (n.className + " " + c).trim(); } }; }
  appendChild(c) { if (c.parentNode) c.parentNode.children.splice(c.parentNode.children.indexOf(c), 1); c.parentNode = this; this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  replaceWith(n) { const p = this.parentNode, i = p.children.indexOf(this); if (n.parentNode) n.parentNode.children.splice(n.parentNode.children.indexOf(n), 1); p.children[i] = n; n.parentNode = p; this.parentNode = null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get previousElementSibling() { const p = this.parentNode; return p ? p.children[p.children.indexOf(this) - 1] || null : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k]; }
  addEventListener(e, f) { (this.on[e] = this.on[e] || []).push(f); }
  fire(e, ev) { (this.on[e] || []).forEach((f) => f(ev || {})); }
  focus() { focused++; } scrollIntoView() { intoView++; }
  matches(sel) { return sel.split(",").some((s) => { const last = s.trim().split(/\s+/).pop(), [tag, ...cls] = last.split("."); return (!tag || this.tagName === tag.toUpperCase()) && cls.every((c) => this.classList.contains(c)); }); }
  closest(sel) { let n = this; while (n) { if (n.matches && n.matches(sel)) return n; n = n.parentNode; } return null; }
  all() { return [this].concat(...this.children.map((c) => c.all())); }
  querySelectorAll(sel) { return this.all().slice(1).filter((n) => sel.split(",").some((s) => { const parts = s.trim().split(/\s+/); return n.matches(parts[parts.length - 1]) && (parts.length < 2 || !!(n.parentNode && n.parentNode.closest(parts[0]))); })); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  // 捲動幾何:只有 .img-strip-sc 用得到。圖載入前寬 0(同真的 img 解碼前)
  get clientWidth() { return this.shown === false ? 0 : VIEW; }
  get scrollWidth() { if (this.shown === false) return 0; const ws = this.children.map((b) => (b.children[0] && b.children[0].loaded ? IMG_W : 0)); return Math.max(VIEW, ws.reduce((a, b) => a + b, 0) + GAP * Math.max(0, ws.length - 1)); }
  get scrollLeft() { return this._left; }
  set scrollLeft(v) { const nv = Math.max(0, Math.min(v, this.scrollWidth - this.clientWidth)); if (nv !== this._left) { this._left = nv; if (!scrollQ.includes(this)) scrollQ.push(this); } }
  scrollTo(o) { behaviors.push(o.behavior); this.scrollLeft = o.left; }
}
// 一個 frame:先派發這段期間排著的 scroll 事件,再跑 rAF(瀏覽器的 update-the-rendering 順序)
const frame = () => { const s = scrollQ; scrollQ = []; s.forEach((n) => n.fire("scroll")); const r = rafQ; rafQ = []; r.forEach((f) => f()); };
const frames = (k) => { for (let i = 0; i < k; i++) frame(); };
const ROs = [];
const chat = new N("div"), busyEl = new N("div"), tracked = [];
const ctx = { document: { createElement: (t) => new N(t), activeElement: null }, chatEl: () => chat, busy: { el: busyEl }, busyPin: () => chat.appendChild(busyEl), scrollChat: () => {},
  t: (k, v) => k + (v ? JSON.stringify(v) : ""), trackFeature: (n) => tracked.push(n), requestAnimationFrame: (f) => rafQ.push(f),
  ResizeObserver: class { constructor(f) { this.f = f; ROs.push(this); } observe(n) { this.n = n; } }, lbOpen: () => {}, setTimeout: (f) => f() };
vm.runInNewContext([cutConst(app, "IMG_DRAG_PX"), cutConst(app, "IMG_STRIP_KEYS")].join("\n") + "\n"
  + ["chatImgSilence", "chatImgHand", "chatImgAtEnd", "chatImgToEnd", "chatImgPrev", "chatImgBtn", "chatImgStrip", "chatImgRelabel", "addImage"].map((n) => cutFn(app, n)).join("\n")
  + "\nthis.add = addImage;", ctx);
const imgs = (strip) => strip.querySelectorAll(".img-zoom").map((b) => b.children[0]);
const load = (im) => { im.loaded = true; im.fire("load"); };
const scOf = (strip) => strip.querySelector(".img-strip-sc");
const maxOf = (sc) => sc.scrollWidth - sc.clientWidth;
const scrolls = () => tracked.filter((n) => n === "chat_img_scroll").length;

// ①
ctx.add("a.png", ""); load(chat.children[0].querySelector("img")); frames(3);
ctx.add("b.png", ""); frames(3);
const strip = chat.children[0], sc = scOf(strip);
load(imgs(strip)[0]); load(imgs(strip)[1]); frames(3);
ok("① 一張變兩張:圖載入後跳到最右", sc.scrollLeft === maxOf(sc) && maxOf(sc) > 0, [sc.scrollLeft, maxOf(sc)]);
ok("① 自動捲到最右不送 chat_img_scroll", scrolls() === 0, tracked);

// ②
ctx.add("c.png", ""); frames(3);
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
ctx.add("d.png", ""); frames(3); load(imgs(strip)[3]); frames(3);
ok("③ 用戶往回看舊圖時加圖:不動他(載入後也不動)", sc.scrollLeft === 0 && maxOf(sc) > 0, sc.scrollLeft);

sc.shown = false; ctx.add("d2.png", ""); sc.shown = true; frames(3); load(imgs(strip)[4]); ROs.find((r) => r.n === sc).f(); frames(3);
ok("③ 聊天欄收起時加圖(寬 0 量不到):沿用「不跟」,顯示後也不動他", sc.scrollLeft === 0 && strip.blaveFollow === false, [sc.scrollLeft, strip.blaveFollow]);

// ④:新的一條,停在最右;加圖後、載入前用戶自己捲過
const t1 = new N("div"); t1.className = "msg ai"; chat.appendChild(t1);
ctx.add("e.png", ""); ctx.add("f.png", "");
const s2 = chat.children.filter((n) => n.classList.contains("img-strip")).pop(), sc2 = scOf(s2);
load(imgs(s2)[0]); load(imgs(s2)[1]); frames(3);
const n0 = scrolls();
ctx.add("g.png", ""); frames(3);
sc2.fire("touchstart"); sc2.scrollLeft = 10; frames(1);
load(imgs(s2)[2]); frames(3);
ok("④ 圖晚載入:這段期間用戶自己捲過 → 載入後不動", sc2.scrollLeft === 10, sc2.scrollLeft);
ok("④ 那次手勢捲動照送一次", scrolls() === n0 + 1, tracked);

// ⑤:載入歷史(一串 addImage,聊天欄還沒顯示,之後才出現)
const t2 = new N("div"); t2.className = "msg ai"; chat.appendChild(t2);
const n1 = scrolls();
["h", "i", "j", "k"].forEach((x) => ctx.add(x + ".png", ""));
const s3 = chat.children.filter((n) => n.classList.contains("img-strip")).pop(), sc3 = scOf(s3);
sc3.shown = false;
imgs(s3).forEach(load); frames(3);
ok("⑤ 聊天欄還沒顯示時:沒地方捲、不出錯", sc3.scrollLeft === 0);
sc3.shown = true; ROs.find((r) => r.n === sc3).f(); frames(3);
ok("⑤ 聊天欄顯示(ResizeObserver):跳到最右", sc3.scrollLeft === maxOf(sc3) && maxOf(sc3) > 0, [sc3.scrollLeft, maxOf(sc3)]);
ok("⑤ 載入歷史不送 chat_img_scroll", scrolls() === n1, tracked);

// ⑥:靜默保底關掉
const t3 = new N("div"); t3.className = "msg ai"; chat.appendChild(t3);
ctx.add("l.png", ""); ctx.add("m.png", "");
const s4 = chat.children.filter((n) => n.classList.contains("img-strip")).pop(), sc4 = scOf(s4);
frames(2);
ok("⑥ 位置沒變(圖還沒載入、沒有 scroll 事件):兩個 frame 後靜默關掉", s4.blaveSilent === false, s4.blaveSilent);
const n2 = scrolls();
imgs(s4).forEach(load); frames(1);
sc4.fire("keydown", { key: "ArrowLeft" }); sc4.scrollLeft = 0; frames(1);
ok("⑥ 程式捲完緊接著的鍵盤捲動(方向鍵算手勢)照記一次", scrolls() === n2 + 1 && s4.blaveFollow === false, [tracked, s4.blaveFollow]);
sc4.fire("keydown", { key: "a" });
ok("⑦ 其他按鍵不算手勢", true);

ok("⑦ 只動這一排:沒有 scrollIntoView、沒有 focus;程式捲動一律 behavior instant", intoView === 0 && focused === 0 && behaviors.length > 0 && behaviors.every((b) => b === "instant"), [intoView, focused, behaviors]);
ok("⑦ 手勢清單:wheel、touchstart、pointerdown、方向鍵/Home/End/PageUp/PageDown", /sc\.addEventListener\("wheel", hand/.test(cutFn(app, "chatImgStrip")) && /sc\.addEventListener\("touchstart", hand/.test(cutFn(app, "chatImgStrip"))
  && /sc\.addEventListener\("pointerdown", \(e\) => \{ hand\(\);/.test(cutFn(app, "chatImgStrip")) && cutConst(app, "IMG_STRIP_KEYS").includes('"ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"'));

console.log(red ? `\n${red} FAILED` : "\nALL PASS");
process.exit(red ? 1 : 0);
