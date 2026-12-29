// 聊天裡的設定表單(shell/renderer/form.js + app.js／main.js 的接線;spec clarify-form-v2-2026-12-16 C3、C5、C9,B2 的文字欄照舊),不開 Electron:
//   1. aiParts:串流中獨立成行的 <form> 區塊整塊藏(還沒關的尾段也藏);定稿只剝標記、內容留著;行內與舊式標記只剝標記
//   2. formPick:不可信的 chunk 照 runtime form_ask 的上限收;tests/form_ask_vectors.json 每一張卡都收得下,改壞一項就整張丟
//   3. formSentence:跑同一份測資的 sentence(「題目：答案」一題一行)
//   4. 分派鏈:type "form" 進 formChunk、done.form_bad 進 formBad;不認得的型別不丟錯
//   5. 回合結束畫在這一輪最後一則還在 DOM 的回覆裡;題目與選項只用 textContent;每題補「其他，自己描述」、在卡裡打字;主鈕直接送出;
//      多題空白焦點到第一個錯的欄;卡比聊天欄高時停在 agent 那句;送出結算記 clarify_click(own／n／chg)、撤回、clarify_bad
//   6. 接線、字串、token、樣式、埋點白名單、手機中轉不轉 form
// 跑法:node tests/check_shell_form.js(api 那棵用 BLAVE_API_DIR 指定)
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const app = read("app.js"), html = read("index.html");
const formSrc = fs.existsSync(path.join(R, "form.js")) ? read("form.js") : "";
const formCss = fs.existsSync(path.join(R, "form.css")) ? read("form.css") : "";
const VEC = JSON.parse(fs.readFileSync(path.join(__dirname, "form_ask_vectors.json"), "utf8"));
const formPy = fs.readFileSync(path.join(__dirname, "..", "runtime", "form_ask.py"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const cut = (src, a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i); if (i < 0 || j < 0) throw new Error("找不到原文:" + a); return src.slice(i, j); };
const J = (x) => JSON.stringify(x);

// ── 1. aiParts ──
const md = read("md.js");
eval((md.slice(0, md.indexOf("const mdEl")) + cut(app, "const CARD_TAG", "function paintAi")).replace(/^const /gm, "var "));
const textOf = (r) => { let o = ""; const walk = (x) => { if (Array.isArray(x)) return x.forEach(walk); if (x && typeof x === "object") { if (typeof x.text === "string") o += x.text; if (typeof x.code === "string") o += x.code; Object.values(x).forEach(walk); } }; walk(r.blocks); return o; };
const BLOCK = "可以，先選標的和進出場。\n<form>\n? 標的\n- QQQ\n- SPY\n? 怎麼進出場\n- 站上長期均線才持有\n- 跌深了才買\n</form>\n<await/>";
ok("串流中:完整區塊整塊藏,只剩正文", textOf(aiParts(BLOCK, true)) === "可以，先選標的和進出場。", textOf(aiParts(BLOCK, true)));
{ const half = "可以，先選標的。\n<form>\n? 標的\n- QQ";
  ok("串流中:還沒關的區塊從 <form> 那行藏到尾(題目不會一行行閃出來)", textOf(aiParts(half, true)) === "可以，先選標的。", textOf(aiParts(half, true)));
  ok("定稿(沒走到 finalize 的回合):沒關的區塊只剝標記、內容留著(同 runtime strip_tags)", /\? 標的/.test(textOf(aiParts(half, false))) && /QQ/.test(textOf(aiParts(half, false))) && !/<form/.test(textOf(aiParts(half, false)))); }
ok("串流中:區塊後面接著的正文照常顯示", textOf(aiParts("前段\n<form>\n? 標的\n- A\n- B\n</form>\n後段", true)) === "前段後段");
ok("串流中:縮排、tab 包著的標記行也算(同 runtime 去頭尾空白)", textOf(aiParts("先選。\n  <form>  \n? 標的\n- QQQ\n\t</form>\n", true)) === "先選。");
for (const v of VEC.replies.filter((r) => r.card)) {
  const s = textOf(aiParts(v.text, true)), leak = v.card.flatMap((q) => [q.q].concat(q.options)).filter((x) => s.indexOf(x) >= 0 && v.text.split("<form>")[0].indexOf(x) < 0);   // 正文本來就提到的字不算
  ok("共用測資 " + v.name + ":串流中題目與選項一個字都不露", leak.length === 0 && !/<\/?form/.test(s), leak);
}
for (const name of ["inline_tag_not_a_block", "inline_marker_line_text"]) {
  const v = VEC.replies.find((r) => r.name === name);
  for (const live of [true, false]) { const s = textOf(aiParts(v.text, live)); ok("共用測資 " + name + "(" + (live ? "串流" : "定稿") + "):行內的標記只剝標記,不算區塊、前後的字都在", !/<\/?form/.test(s) && /就好|不會觸發/.test(s), s); }
}
for (const live of [true, false]) {
  const s = textOf(aiParts("可以。\n<form id=\"txf_backtest\" prod=\"mxf\"/>\n", live));
  ok("舊式自閉標記(" + (live ? "串流" : "定稿") + ")照剝", s === "可以。", s);
}
ok("串流中長半截 <form id=\"x\" a=\"m 先藏(LIVE_TAIL_TAGS 的 40 字前綴藏不住它)", textOf(aiParts("可以做。\n<form id=\"txf_backtest\" prod=\"m", true)) === "可以做。");
ok("串流中短半截 <、<f、<fo、<form、<form> 先藏", ["<", "<f", "<fo", "<form", "<form>"].every((h) => textOf(aiParts("可以做。\n" + h, true)) === "可以做。"));
ok("沒有標記的回覆一字不動(談到 form 這個字、<formula> 不算)", textOf(aiParts("form 一下 <formula>", false)) === "form 一下 <formula>" && textOf(aiParts("回測 <format", true)).endsWith("<format"));
ok("回覆摘錄(replySnippet)也剝 form 標記(同網頁 reply_cue.js)", /\.replace\(AWAIT_TAG, " "\)\.replace\(FORM_TAG, " "\);/.test(app));

// ── 2–5. form.js:假 DOM 跑真的原文 ──
const STR = new Function(read("strings.js") + "\nreturn STRINGS;")();
let focused = null;
const node = (tag) => { const e = { tagName: String(tag).toUpperCase(), children: [], parentNode: null, className: "", dataset: {}, attrs: {}, listeners: {}, _text: "", id: "", type: "", name: "", value: "", checked: false, hidden: false, style: {}, scrollHeight: 40,
  get textContent() { return e._text + e.children.map((c) => c.textContent).join(""); }, set textContent(v) { e._text = String(v); e.children.forEach((c) => { c.parentNode = null; }); e.children = []; },
  appendChild(c) { if (c.parentNode) c.remove(); c.parentNode = e; e.children.push(c); return c; }, append(...cs) { cs.forEach((c) => e.appendChild(c)); },
  remove() { if (e.parentNode) { const p = e.parentNode; p.children = p.children.filter((c) => c !== e); e.parentNode = null; } },
  setAttribute(k, v) { e.attrs[k] = String(v); }, getAttribute(k) { return k in e.attrs ? e.attrs[k] : null }, removeAttribute(k) { delete e.attrs[k]; },
  addEventListener(k, f) { (e.listeners[k] = e.listeners[k] || []).push(f); }, fire(k, ev) { (e.listeners[k] || []).forEach((f) => f(Object.assign({ type: k, target: e }, ev))); },
  setSelectionRange(a, b) { e.sel = [a, b]; }, focus() { focused = e.id || e; } }; return e; };
const all = (root) => [root].concat(...root.children.map(all));
const ta = node("textarea"); ta.id = "ta";
const box = node("div"); box.id = "chat-scroll";
const ctx = { $: (id) => (id === "ta" ? ta : id === "chat-scroll" ? box : null), document: { createElement: node, querySelectorAll: (sel) => (sel === ".cform" && ctx.getForm && ctx.getForm().live ? [ctx.getForm().live] : []) }, LANG: "zh", STRINGS: STR, sessionId: "desktop-aaaa1111", turnAiBubbles: [],
  tracked: [], said: [], trackFeature: (n, p) => ctx.tracked.push(p === undefined ? n : [n, p]), srSay: (s) => ctx.said.push(s), autosize: () => {},
  now: 10000, performance: { now: () => ctx.now }, motionBaseMs: () => 180, sent: [], sendOk: true, running: false, later: null, onSend: null,
  setTimeout: (f) => f(), tabBg: () => false, CS: { loaded: { composer: { text: "" } } }, turnStopSeq: 0, gated: false, envInputGate: () => ctx.gated,
  chatStick: true, chatTop: 0,
  imeReset: [], envImeReset: (x) => ctx.imeReset.push("env"), taImeReset: () => ctx.imeReset.push("ta"), sugPaints: 0, sugPaint: () => { ctx.sugPaints++; },
  // later:先不回(送出中);onSend:送出途中畫面多出的東西(忙碌那一行、失敗卡)
  submitMessage: (m, o) => { ctx.sent.push([m, o]); if (ctx.onSend) ctx.onSend(); return { then: (f, r) => { if (ctx.sendThrow) r(new Error("x")); else if (ctx.later) ctx.later.push(() => f(ctx.sendOk)); else f(ctx.sendOk); } }; } };
ctx.t = (k, v) => { let s = (STR[ctx.LANG] && STR[ctx.LANG][k]) || STR.en[k] || k; if (v) for (const n in v) s = s.split("{" + n + "}").join(v[n]); return s; };
let loaded = false;
try {
  new Function("ctx", "with (ctx) { " + formSrc.replace(/^let FORM = /m, "var FORM = ") +
    "\n Object.assign(ctx, { FORM_HIDDEN, formPick, formSentence, formClean, formChunk, formBad, formTurnEnd, formSnap, formSettle, formUnsend, formUndo, formDrop, formRepaint, getForm: () => FORM, setForm: (v) => { FORM = v; } }); }")(ctx);
  loaded = typeof ctx.formPick === "function";
} catch (e) { console.log("      " + e.message); }
ok("renderer/form.js 載得起來(formPick／formSentence／formChunk／formBad／formTurnEnd／formSnap／formSettle／formUnsend／formRepaint)", loaded);
const F = () => (loaded ? ctx.getForm() : {});
const OTHER = STR.zh["form.other"];

// 2. formPick:共用測資的每一張卡都收得下、原樣回(不帶 type／session_id);改壞一項整張丟
const CHUNK = { type: "form", session_id: "desktop-aaaa1111", id: "ask", questions: [{ q: "標的", options: ["QQQ", "SPY"] }, { q: "怎麼進出場", options: ["站上長期均線才持有", "跌深了才買"] }] };
const cards = VEC.replies.filter((r) => r.card);
ok("共用測資有卡的 " + cards.length + " 例:formPick 全收、原樣回", loaded && cards.length >= 10 && cards.every((v) => J(ctx.formPick({ id: "ask", questions: v.card })) === J({ id: "ask", questions: v.card })), loaded && cards.filter((v) => J(ctx.formPick({ id: "ask", questions: v.card })) !== J({ id: "ask", questions: v.card })).map((v) => v.name));
const withQ = (i, patch) => Object.assign({}, CHUNK, { questions: CHUNK.questions.map((q, j) => (j === i ? Object.assign({}, q, patch) : q)) });
const opts = (n) => Array.from({ length: n }, (_, i) => "選項" + i);
for (const [name, chunk] of [
  ["id 不是 ask(舊的 txf_backtest 也不收)", Object.assign({}, CHUNK, { id: "txf_backtest" })],
  ["舊形狀(key／value)", { id: "ask", questions: [{ key: "prod", options: ["txf", "mxf"], value: "txf" }] }],
  ["0 題", Object.assign({}, CHUNK, { questions: [] })],
  ["6 題", Object.assign({}, CHUNK, { questions: Array.from({ length: 6 }, (_, i) => ({ q: "題" + i, options: ["A", "B"] })) })],
  ["1 個選項", withQ(0, { options: ["QQQ"] })],
  ["7 個選項(加「其他」就 8 個)", withQ(0, { options: opts(7) })],
  ["題目 41 字", withQ(0, { q: "題".repeat(41) })],
  ["選項 33 字", withQ(0, { options: ["選".repeat(33), "B"] })],
  ["題目空字串", withQ(0, { q: "" })],
  ["選項不是字串", withQ(0, { options: ["QQQ", 3] })],
  ["U+202E(Cf)", withQ(0, { options: ["QQQ\u202e", "SPY"] })],
  ["零寬字(Cf)", withQ(0, { q: "標\u200b的" })],
  ["控制字元(Cc)", withQ(1, { options: ["跌深\u0007了才買", "B"] })],
  ["題目重複(NFKC＋大小寫)", Object.assign({}, CHUNK, { questions: [{ q: "Ｓymbol", options: ["A", "B"] }, { q: "symbol", options: ["C", "D"] }] })],
  ["同題選項重複(空白併起來)", withQ(0, { options: ["Q  QQ", "Q QQ"] })],
  ["questions 不是陣列", Object.assign({}, CHUNK, { questions: "x" })],
  ["題目不是物件", Object.assign({}, CHUNK, { questions: [null] })],
]) ok("formPick 整張丟:" + name, loaded && ctx.formPick(chunk) === null, loaded && ctx.formPick(chunk));
{ const at = (c) => String.fromCodePoint(c), ends = VEC.hidden.flat(), inside = (c) => VEC.hidden.some(([x, y]) => c >= x && c <= y);
  const drawn = ends.filter((c) => !loaded || ctx.formPick(withQ(0, { options: ["Q" + at(c) + "Q", "SPY"] })) !== null);
  ok("formPick:夾著看不見的字(共用測資 hidden)整張丟", drawn.length === 0, drawn);
  const re = loaded && ctx.FORM_HIDDEN, off = [];
  for (let c = 0; re && c <= 0x10ffff && off.length < 5; c++) if (!(c >= 0xd800 && c <= 0xdfff) && re.test(at(c)) !== inside(c)) off.push(c);
  ok("看不見的字那張表跟 runtime 同一份,多一個少一個都不行", !!re && off.length === 0, off);
  const kept = ends.filter((c) => c !== 10 && c !== 13 && loaded && ctx.formClean("a" + at(c) + "b") !== "ab");
  const vs = (o) => loaded && ctx.formPick(withQ(0, { options: o })), kv = vs(["⚠\ufe0f 只做空", "SPY"]);
  ok("emoji 帶的 U+FE0F 照收照顯示;只有它的選項、去掉它之後重複的整張丟", !!kv && kv.questions[0].options[0] === "⚠\ufe0f 只做空"
    && vs(["\ufe0f", "SPY"]) === null && vs(["⚠", "⚠\ufe0f"]) === null && ctx.formClean("⚠\ufe0f a") === "⚠\ufe0f a", kv);
  ok("自打的字:同一張表的字都拿掉", loaded && kept.length === 0, kept); }
ok("formPick:邊界照收(1 題、2 個選項、題目 40 字、選項 32 字、6 個選項、5 題)", loaded && !!ctx.formPick(withQ(0, { q: "題".repeat(40), options: ["選".repeat(32), "B", "C", "D", "E", "F"] }))
  && !!ctx.formPick(Object.assign({}, CHUNK, { questions: Array.from({ length: 5 }, (_, i) => ({ q: "題" + i, options: ["A", "B"] })) })) && !!ctx.formPick(Object.assign({}, CHUNK, { questions: [CHUNK.questions[0]] })));
ok("formPick:chunk 不是物件 → null", loaded && ctx.formPick(null) === null && ctx.formPick("x") === null);
{ const py = (n) => { const m = new RegExp("^" + n + " = (\\d+)", "m").exec(formPy); return m ? Number(m[1]) : null; }, js = (n) => { const m = new RegExp("^const " + n + " = (\\d+);", "m").exec(formSrc); return m ? Number(m[1]) : null; };
  ok("上限同 runtime/form_ask.py:Q_MAX／OPT_MAX＋1(其他)／OPT_MIN／Q_CHARS／OPT_CHARS", py("Q_MAX") === js("FORM_MAX_QUESTIONS") && py("OPT_MAX") + 1 === js("FORM_MAX_OPTIONS") && py("OPT_MIN") === js("FORM_MIN_OPTIONS") && /o\.length < FORM_MIN_OPTIONS \|\| o\.length > FORM_MAX_OPTIONS - 1/.test(formSrc)
    && py("Q_CHARS") === js("FORM_Q_CHARS") && py("OPT_CHARS") === js("FORM_OPT_CHARS"), { py: [py("Q_MAX"), py("OPT_MAX"), py("Q_CHARS"), py("OPT_CHARS")], js: [js("FORM_MAX_QUESTIONS"), js("FORM_MAX_OPTIONS"), js("FORM_Q_CHARS"), js("FORM_OPT_CHARS")] }); }

// 3. formSentence:同一份測資的 sentence(runtime form_ask.sentence 也跑它)
for (const v of VEC.sentence) { const s = loaded ? ctx.formSentence(v.questions, v.answers) : null; ok("共用測資 sentence:" + J(v.questions), s === v.out, s); }
ok("formSentence:英文題目有換行時半形冒號後照 runtime 留一格再換行", loaded && ctx.formSentence(["Entry"], ["a\nb"]) === "Entry: \na\nb");
{ const bad = VEC.answers_form.filter((v) => v.out && v.questions.length && v.message.trim() === (loaded ? ctx.formSentence(v.questions.slice(0, 1), ["x"]) : "")); ok("送出的句子以「題目＋冒號」開頭,runtime answers_form 認得(共用測資 answers_form 有正例)", VEC.answers_form.some((v) => v.out) && bad.length === 0); }

// 4. 分派鏈
{ const body = cut(app, "function turnEventIn(c) {", "// turnFaulted:");
  const called = [];
  const stub = { collectDraft: (s) => ({ draft: s.draft, promote: false }), draft: "", draftPromote() {}, draftShow() {}, scrollChat() {}, sessionId: "desktop-aaaa1111",
    formChunk: (c) => called.push(c.type), formBad: (c) => called.push("bad:" + c.form_bad), sugChunk() {}, xpChunk() {}, turnDone: false, turnAsk: false };
  const run = new Function("ctx", "with (ctx) { " + body + "\n return turnEventIn; }")(stub);
  let threw = null; try { run({ type: "form", id: "ask" }); run({ type: "done", awaiting: false }); run({ type: "done", form_bad: "count" }); run({ type: "something_new" }); } catch (e) { threw = e.message; }
  ok("分派:type form 進 formChunk;done 帶 form_bad 才進 formBad;不認得的型別靜默忽略", !threw && J(called) === '["form","bad:count"]', threw || called);
  ok("…form 那條在 suggestions 旁邊", /\} else if \(c\.type === "suggestions"\) \{[^\n]*\n[^\n]*\n  \} else if \(c\.type === "form"\) \{\n    if \(typeof formChunk === "function"\) formChunk\(c\);/.test(app)); }

(() => {
  if (!loaded) { ok("form.js 沒載起來,畫面段跳過", false); return; }
  const thread = (sid) => { const t = node("div"); t.className = "chat-thread"; t.sid = sid; return t; };
  const bubble = (th) => { const b = node("div"); b.className = "msg ai"; th.appendChild(b); return b; };
  const A = thread("desktop-aaaa1111"), b1 = bubble(A), b2 = bubble(A);
  ctx.turnAiBubbles = [b1, b2]; b2.remove(); ctx.turnAiBubbles.push(b2);   // 旁白泡泡被 liveBubble.remove() 之後還留在陣列裡
  const b3 = bubble(A); ctx.turnAiBubbles = [b1, b3, b2];
  ctx.formChunk(Object.assign({}, CHUNK, { session_id: "desktop-zzzz9999" }));
  ok("別條對話的 chunk 不收", F().pending === null);
  ctx.formChunk(CHUNK);
  ok("收到 chunk 先收著,回合還沒結束不畫", !!F().pending && !all(A).some((n) => /\bcform\b/.test(n.className)));
  ctx.formTurnEnd(true);
  const live = F().live;
  ok("回合結束:畫在這一輪最後一則還在 DOM 的回覆裡(正文之後),不是被拿掉的旁白泡泡", !!live && live.parentNode === b3 && b3.children[b3.children.length - 1] === live && F().shown === true && F().pending === null);
  ok("畫出來記 clarify_shown(n = 題數字串)、讀屏念 form.say", J(ctx.tracked) === J([["clarify_shown", { n: "2" }]]) && J(ctx.said) === J([STR.zh["form.say"]]) && STR.zh["form.say"] === "有幾個設定要選，表單在回覆下面");
  const radios = all(live).filter((n) => n.tagName === "INPUT"), fsets = all(live).filter((n) => n.tagName === "FIELDSET"), legs = all(live).filter((n) => n.tagName === "LEGEND");
  ok("兩題各一個 fieldset＋legend,legend 是 agent 的題目字(textContent、不掛 data-i18n,換語言不會被 applyStatic 蓋掉)", fsets.length === 2 && fsets.every((f) => f.children[0].tagName === "LEGEND") && J(legs.map((l) => l.textContent)) === '["標的","怎麼進出場"]' && legs.every((l) => !l.dataset.i18n));
  const labOf = (r) => r.parentNode.children[1];
  ok("每題最後補「其他，自己描述」(掛 data-i18n form.other);agent 的選項不掛 data-i18n", fsets.every((f) => { const rs = all(f).filter((n) => n.tagName === "INPUT"); const last = labOf(rs[rs.length - 1]); return last.textContent === OTHER && last.dataset.i18n === "form.other" && rs.slice(0, -1).every((r) => !labOf(r).dataset.i18n); }));
  ok("radio 是真的 input、每題一組名字;值是序號與 other(選項字不當值,agent 寫了「other」也不撞)", radios.length === 6 && radios.every((r) => r.type === "radio") && new Set(radios.map((r) => r.name)).size === 2 && J(radios.map((r) => r.value)) === '["0","1","other","0","1","other"]');
  ok("每題預選第一個(agent 的建議)", J(radios.filter((r) => r.checked).map((r) => labOf(r).textContent)) === '["QQQ","站上長期均線才持有"]');
  const owns = all(live).filter((n) => n.tagName === "TEXTAREA");
  ok("每題一個文字欄、在那題選項下面、沒選「其他」時收著;不放 placeholder", owns.length === 2 && owns.every((o, i) => o.parentNode === fsets[i] && o.hidden === true && !o.placeholder && !o.dataset.i18nPh && !("placeholder" in o.attrs)));
  ok("文字欄的名字 = 那題的「其他」選項字＋題目(aria-labelledby 兩個 id)", owns.every((o, i) => { const ids = (o.attrs["aria-labelledby"] || "").split(" "); const other = all(fsets[i]).find((n) => n.id === ids[0]); return ids.length === 2 && !!other && other.textContent === OTHER && legs[i].id === ids[1] && !!ids[1]; }));
  const btns = all(live).filter((n) => n.tagName === "BUTTON"), useOf = (root) => all(root).find((n) => n.tagName === "BUTTON" && /\bbtn-fill\b/.test(n.className));
  ok("動作列只有一顆 .btn-fill「用這些設定」", btns.length === 1 && useOf(live).textContent === "用這些設定");
  ctx.tracked = [];
  const radiosOf = (root) => all(root).filter((n) => n.tagName === "INPUT");
  const pickIn = (root, qi, v) => { const rs = radiosOf(root).filter((r) => r.name === radiosOf(root).filter((x, i, a) => a.findIndex((y) => y.name === x.name) === i)[qi].name), r0 = rs.find((x) => x.value === v); rs.forEach((r) => { r.checked = r === r0; }); r0.fire("change"); };
  ctx.now = F().shownAt + 100; ctx.sent = [];
  useOf(live).fire("click");
  ok("畫出來 --motion-base(180ms)內按主鈕不算", ctx.sent.length === 0 && ctx.tracked.length === 0);
  ctx.now = F().shownAt + 200; ta.value = "我的草稿";
  useOf(live).fire("click");
  const def = "標的：QQQ\n怎麼進出場：站上長期均線才持有";
  ok("主鈕照建議:一題一行「題目：答案」直接送出(跟輸入框同一條路、typed)、草稿留著、還沒記", J(ctx.sent) === J([[def, { typed: true, src: "button", held: true }]]) && ta.value === "我的草稿" && ctx.tracked.length === 0 && !!F().live);
  ctx.formSettle(def);
  ok("回合真的送出去:表單整張收掉、記 clarify_click { own: no, n: 2, chg: kept }", !F().live && !all(A).some((n) => /\bcform\b/.test(n.className)) && J(ctx.tracked) === J([["clarify_click", { own: "no", n: "2", chg: "kept" }]]));
  ctx.tracked = [];
  ctx.formUndo(def, true);
  ok("主鈕送出的那輪沒回覆沒收據就被停 → clarify_undo(只記一次)", J(ctx.tracked) === '["clarify_undo"]' && (ctx.formUndo(def, true), ctx.tracked.length === 1));
  const again = (chunk) => { ctx.formChunk(chunk || CHUNK); ctx.formTurnEnd(true); ctx.tracked = []; ctx.now = F().shownAt + 200; return F().live; };
  let el = again(); ta.value = ""; ctx.sent = [];
  pickIn(el, 1, "1"); useOf(el).fire("click");
  ok("換了選項:句子跟著換;改選項本身什麼都不送", J(ctx.sent.map((x) => x[0])) === J(["標的：QQQ\n怎麼進出場：跌深了才買"]));
  ctx.formSettle(ctx.sent[0][0]);
  ok("…記 chg: changed", J(ctx.tracked) === J([["clarify_click", { own: "no", n: "2", chg: "changed" }]]));
  el = again(); ctx.sent = []; ctx.sendOk = false;
  useOf(el).fire("click");
  ok("送不出去(busy／引擎起不來):表單留著、inflight 清掉、不記", !!F().live && F().inflight === null && ctx.tracked.length === 0);
  ctx.sendOk = true;
  // 「其他，自己描述」:在卡裡打字,同一顆鈕送出(B2 的狀態照舊,只是每題都有)
  const ownOf = (root, qi) => all(root).filter((n) => n.tagName === "TEXTAREA")[qi], errOf = (root, qi) => all(root).filter((n) => /\bcform-err\b/.test(n.className))[qi];
  const slotOf = (root) => all(root).find((n) => /\bcform-slot\b/.test(n.className));
  const otherRow = (qi) => radiosOf(el).filter((r) => r.value === "other")[qi].parentNode;
  pickIn(el, 1, "other");
  let own = ownOf(el, 1), err = errOf(el, 1);
  ok("第二題選「其他」:那題的文字欄出現、第一題的照樣收著;主鈕字不變", own.hidden === false && ownOf(el, 0).hidden === true && useOf(el).textContent === "用這些設定" && useOf(el).dataset.i18n === "form.use");
  focused = null; otherRow(1).fire("click", { detail: 0 });
  ok("方向鍵經過(click detail 0):焦點不進欄", focused === null);
  otherRow(1).fire("click", { detail: 1 });
  ok("滑鼠點那一列(detail ≥ 1):焦點直接進那題的欄", focused === own);
  ctx.sent = []; focused = null; own.value = "  \n "; useOf(el).fire("click");
  ok("空白就按:不送;欄下「寫一句，或改選上面的。」;aria-invalid＋aria-describedby;焦點進欄",
    ctx.sent.length === 0 && err.hidden === false && err.textContent === "寫一句，或改選上面的。" && own.attrs["aria-invalid"] === "true" && own.attrs["aria-describedby"] === err.id && !!err.id && focused === own);
  pickIn(el, 0, "other"); focused = null; useOf(el).fire("click");
  ok("兩題都選「其他」都空白:兩題都畫錯、焦點到第一個錯的欄(第一題)", ctx.sent.length === 0 && errOf(el, 0).hidden === false && errOf(el, 1).hidden === false && focused === ownOf(el, 0));
  pickIn(el, 0, "0");
  ok("第一題換回選項:那題的錯誤清掉、第二題的錯誤還在", errOf(el, 0).hidden === true && errOf(el, 1).hidden === false);
  own.value = "突破"; own.fire("input");
  ok("打字之後錯誤收回", err.hidden === true && !("aria-invalid" in own.attrs) && !("aria-describedby" in own.attrs));
  own.value = "字".repeat(201); useOf(el).fire("click");
  ok("201 字:不截斷、不送;「最多 200 字，現在 201 字。…」", ctx.sent.length === 0 && err.textContent === "最多 200 字，現在 201 字。更長的貼到下面的輸入框。" && own.value.length === 201);
  ctx.LANG = "en"; ctx.formRepaint();
  ok("換語言:帶字數的錯誤句由 formRepaint 重畫;題目字不變", err.textContent === "200 characters at most, 201 now. Paste longer text in the box below." && all(el).filter((n) => n.tagName === "LEGEND")[0].textContent === "標的");
  ctx.LANG = "zh"; ctx.formRepaint();
  own.value = "字".repeat(200); useOf(el).fire("click");
  ok("200 字:送出;那題的答案是自打的字", ctx.sent.length === 1 && ctx.sent[0][0] === "標的：QQQ\n怎麼進出場：" + "字".repeat(200) && J(ctx.sent[0][1]) === J({ typed: true, src: "button", held: true }) && ta.value === "");
  ctx.formSettle(ctx.sent[0][0]);
  ok("回合送出去:表單收掉、記 clarify_click { own: yes, chg: changed }(自打的字與長度不進任何事件)、自打的字不搬進輸入框", !F().live && J(ctx.tracked) === J([["clarify_click", { own: "yes", n: "2", chg: "changed" }]]) && ta.value === "");
  el = again(); pickIn(el, 1, "other"); own = ownOf(el, 1); own.value = "突破 20 日高點買\n跌破 10 日低點賣"; ctx.sent = []; useOf(el).fire("click");
  ok("自打的字有換行:從下一行開始(同 runtime form_ask.sentence)", ctx.sent.length === 1 && ctx.sent[0][0] === "標的：QQQ\n怎麼進出場：\n突破 20 日高點買\n跌破 10 日低點賣", ctx.sent[0] && ctx.sent[0][0]);
  ctx.formSettle(ctx.sent[0][0]);
  // Enter／Shift+Enter／組字
  const key = (o, ev) => o.fire("keydown", Object.assign({ key: "Enter", shiftKey: false, isComposing: false, keyCode: 13, preventDefault() { this.prevented = true; } }, ev));
  el = again(); pickIn(el, 1, "other"); own = ownOf(el, 1); own.value = "跌破 10 日低點賣出"; ctx.sent = [];
  key(own, { shiftKey: true }); key(own, { keyCode: 229 }); key(own, { isComposing: true });
  own.fire("compositionstart"); key(own); own.fire("compositionend");
  ok("Shift+Enter、keyCode 229、isComposing、組字中的 Enter 都不送", ctx.sent.length === 0);
  key(own);
  ok("Enter 送出", ctx.sent.length === 1 && ctx.sent[0][0] === "標的：QQQ\n怎麼進出場：跌破 10 日低點賣出");
  ctx.formSettle(ctx.sent[0][0]);
  // 不可信的字:Cc／Cf 拿掉,只留換行,連續空行併成一行
  el = again(); pickIn(el, 1, "other"); own = ownOf(el, 1); own.value = "\u202e突破\t20 日\r\n\n \n\u0007跌破賣出  "; ctx.sent = []; useOf(el).fire("click");
  ok("自打的字:Cc、Cf 拿掉、只留換行、連續空行併成一行、頭尾空白去掉", ctx.sent.length === 1 && ctx.sent[0][0] === "標的：QQQ\n怎麼進出場：\n突破20 日\n跌破賣出", ctx.sent[0] && ctx.sent[0][0]);
  ctx.formSettle(ctx.sent[0][0]);
  // agent 的字只當字畫
  el = again(Object.assign({}, CHUNK, { questions: [{ q: "<img src=x onerror=1>", options: ["<b>粗</b>", "[連結](https://x.y)"] }] }));
  ok("題目與選項只用 textContent:HTML、markdown 原樣當字,不長出子節點", all(el).filter((n) => n.tagName === "LEGEND")[0].textContent === "<img src=x onerror=1>" && all(el).filter((n) => n.tagName === "LEGEND")[0].children.length === 0
    && radiosOf(el).slice(0, 2).map((r) => labOf(r)).every((s) => s.children.length === 0) && labOf(radiosOf(el)[0]).textContent === "<b>粗</b>");
  ctx.formSettle("x");
  // 送出中:連按只送一次;送不出去鈕字換回、講「沒有送出去」
  el = again(); pickIn(el, 1, "other"); own = ownOf(el, 1); own.value = "均線"; ctx.sent = []; ctx.later = [];
  useOf(el).fire("click"); useOf(el).fire("click");
  ok("送出中:鈕字「送出中…」、aria-disabled;連按只送一次", ctx.sent.length === 1 && useOf(el).textContent === "送出中…" && useOf(el).attrs["aria-disabled"] === "true");
  ctx.sendOk = false; ctx.formUnsend(); ctx.later.splice(0).forEach((f) => f()); ctx.later = null;
  ok("送不出去、畫面沒有別的說明:卡、選項、字都留著;鈕字換回;鈕右邊「沒有送出去，再按一次。」;輸入框不動",
    F().live === el && own.value === "均線" && radiosOf(el).filter((r) => r.value === "other")[1].checked && useOf(el).textContent === "用這些設定" && !("aria-disabled" in useOf(el).attrs)
    && slotOf(el).textContent === "沒有送出去，再按一次。" && slotOf(el).attrs.role === "status" && ta.value === "" && ctx.tracked.length === 0);
  const th = (() => { let n = el; while (n && n.className !== "chat-thread") n = n.parentNode; return n; })();
  ctx.onSend = () => { const m = node("div"); m.className = "msg sys"; th.appendChild(m); }; ctx.sent = [];
  useOf(el).fire("click");
  ok("送不出去、但畫面已經有專屬說明(忙碌那一行、失敗卡):不再講「沒有送出去」", ctx.sent.length === 1 && slotOf(el).textContent === "");
  ctx.onSend = null; ctx.sendOk = true; th.children.filter((n) => n.className === "msg sys").forEach((n) => n.remove());
  ctx.sendThrow = true; ctx.sent = []; slotOf(el).textContent = "";
  useOf(el).fire("click");
  ok("送出途中丟例外:鈕不卡在「送出中…」,講「沒有送出去」、下一次按得動", ctx.sent.length === 1 && useOf(el).textContent === "用這些設定" && slotOf(el).textContent === "沒有送出去，再按一次。" && F().inflight === null);
  ctx.sendThrow = false;
  ctx.running = true; ctx.sent = [];
  useOf(el).fire("click");
  ok("這條對話還在跑:不送;鈕右邊「這條對話還在跑，跑完再按。」", ctx.sent.length === 0 && slotOf(el).textContent === "這條對話還在跑，跑完再按。");
  ctx.running = false;
  ctx.gated = true; ta.dataset.i18nPh = "chat.ph.cloudGate"; ctx.sent = [];
  useOf(el).fire("click");
  ok("雲端視角被閘住:不送;鈕右邊講輸入框那句原因,不講「沒有送出去」", ctx.sent.length === 0 && slotOf(el).textContent === STR.zh["chat.ph.cloudGate"]);
  ctx.gated = false; delete ta.dataset.i18nPh;
  ctx.sendOk = false; ctx.onSend = () => { ctx.turnStopSeq++; }; ctx.sent = []; slotOf(el).textContent = "";
  useOf(el).fire("click");
  ok("暖機中自己按了停止(送不出去):不講「沒有送出去」", ctx.sent.length === 1 && slotOf(el).textContent === "" && useOf(el).textContent === "用這些設定");
  ctx.sendOk = true; ctx.onSend = null;
  ctx.running = true; useOf(el).fire("click"); ctx.running = false;
  ctx.LANG = "en"; ctx.formRepaint();
  ok("換語言:狀態句由 formRepaint 重畫", slotOf(el).textContent === "This chat is still running. Try again when it finishes.");
  ctx.LANG = "zh";
  // 卡收掉時,沒跟著送出去的自打文字搬進輸入框、接在草稿後面
  pickIn(el, 1, "0"); ctx.sent = []; ta.value = "草稿";
  ok("換走「其他」:文字欄收起、字留著、錯誤清掉", own.hidden === true && own.value === "均線" && errOf(el, 1).hidden === true);
  useOf(el).fire("click");
  ok("選回選項送出:句子不帶自打的字", ctx.sent.length === 1 && ctx.sent[0][0] === def);
  ctx.formSettle(ctx.sent[0][0]);
  ok("…卡收掉時自打的字搬進輸入框,接在草稿後面", !F().live && ta.value === "草稿\n均線");
  el = again(); ta.value = ""; pickIn(el, 0, "other"); ownOf(el, 0).value = "第一題的字"; pickIn(el, 1, "other"); ownOf(el, 1).value = "第二題的字"; pickIn(el, 0, "0");
  ctx.sent = []; useOf(el).fire("click"); ctx.formSettle(ctx.sent[0][0]);
  ok("多題:跟著送出去的那題不搬,沒送出去的那題搬進輸入框", ctx.sent[0][0] === "標的：QQQ\n怎麼進出場：第二題的字" && ta.value === "第一題的字", [ctx.sent[0][0], ta.value]);
  // 安裝失敗後重試(engHold):第一次送出被 unlock 清掉 inflight,重試那句真的開跑時照樣認得是卡上那一句;屬性照卡上現在的算
  el = again(); ta.value = ""; pickIn(el, 1, "other"); own = ownOf(el, 1); own.value = "重試"; ctx.sent = []; ctx.sendOk = false;
  useOf(el).fire("click"); ctx.formUnsend(); ctx.sendOk = true; ctx.tracked = [];
  ctx.formSettle("標的：QQQ\n怎麼進出場：重試");
  ok("安裝失敗後重試開跑:記 clarify_click(own yes)、卡收掉、自打的字不重複搬進輸入框", !F().live && J(ctx.tracked) === J([["clarify_click", { own: "yes", n: "2", chg: "changed" }]]) && ta.value === "");
  // 送出中改了字、換了選項:回合開跑時仍認得是卡上送的那句,屬性照送出那一刻,自打的字不再搬進輸入框
  el = again(); pickIn(el, 1, "other"); own = ownOf(el, 1); own.value = "原本的字"; ta.value = ""; ctx.sent = []; ctx.later = [];
  useOf(el).fire("click"); own.value = "送出後才改"; pickIn(el, 1, "0"); ctx.tracked = [];
  ctx.formSettle("標的：QQQ\n怎麼進出場：原本的字"); ctx.later = null;
  ok("送出中改字、換選項:開跑時照送出那一刻記(own yes)、自打的字不搬進輸入框", !F().live && J(ctx.tracked) === J([["clarify_click", { own: "yes", n: "2", chg: "changed" }]]) && ta.value === "");
  el = again(); pickIn(el, 1, "other"); ownOf(el, 1).value = "抄底"; ta.value = "我自己打的";
  ctx.formSnap("我自己打的"); ta.value = ""; ctx.formSettle("我自己打的");
  ok("打字跳過(從輸入框送別句):clarify_missed;卡內的字搬進清空後的輸入框", !F().live && ta.value === "抄底" && J(ctx.tracked) === '["clarify_missed"]');
  ok("…搬字同 stopRestore:組字狀態歸零(envImeReset、taImeReset)、建議托盤重畫", ctx.imeReset.includes("env") && ctx.imeReset.includes("ta") && ctx.sugPaints > 0);
  el = again(); pickIn(el, 1, "other"); ownOf(el, 1).value = "第一張的字"; ta.value = "";
  ctx.formChunk(CHUNK); ctx.formTurnEnd(true);
  ok("新表單取代舊的:舊卡的字搬進輸入框", F().live !== el && !el.parentNode && ta.value === "第一張的字");
  el = F().live; pickIn(el, 1, "other"); ownOf(el, 1).value = "別台"; ta.value = ""; ctx.tracked = [];
  ctx.formDrop();
  ok("別台開了新回合(formDrop):表單收掉、字搬進輸入框、不記", !F().live && !el.parentNode && ta.value === "別台" && ctx.tracked.length === 0);
  el = again(); pickIn(el, 1, "other"); ownOf(el, 1).value = "背景"; ta.value = ""; ctx.tabBg = () => true; ctx.CS.loaded.composer.text = "那條的草稿 ";
  ctx.formDrop(); ctx.tabBg = () => false;
  ok("背景分頁:字放進那個分頁自己收著的草稿,不碰眼前的輸入框", ctx.CS.loaded.composer.text === "那條的草稿\n背景" && ta.value === "");
  ta.value = "";
  const send = (msg, started) => { ctx.formSnap(msg); ta.value = ""; if (started) ctx.formSettle(msg); else ctx.formUnsend(); };
  again(); send("我自己想做 RSI", true);
  ok("畫過、沒按、自己打字送出 → clarify_missed,表單也收掉", !F().live && J(ctx.tracked) === '["clarify_missed"]');
  again(); ctx.formSettle("卡片送的那句");
  ok("沒經過 sendDraft 的入口(重送、卡片)送出:表單收掉、不記", !F().live && ctx.tracked.length === 0);
  ctx.formChunk(CHUNK); ctx.formTurnEnd(false);
  ok("回合出錯／被停:不畫、pending 作廢", !F().live && F().pending === null && ctx.tracked.length === 0);
  ctx.formChunk(withQ(0, { options: ["QQQ"] })); ctx.formTurnEnd(true);
  ok("chunk 不合:不畫半張", !F().live && ctx.tracked.length === 0);
  const C = thread("desktop-cccc3333"); ctx.turnAiBubbles = [];
  ctx.formChunk(CHUNK); ctx.formTurnEnd(true);
  ok("這一輪沒有回覆泡泡:不畫", !F().live && all(C).length === 1);
  // clarify_bad:done.form_bad 的值照送,不認得的值與別條對話的不送
  ctx.tracked = [];
  ["count", "len", "char", "dup", "shape", "act", "gone", "again"].forEach((w) => ctx.formBad({ type: "done", session_id: "desktop-aaaa1111", form_bad: w }));
  ctx.formBad({ type: "done", session_id: "desktop-aaaa1111", form_bad: "weird" }); ctx.formBad({ type: "done", session_id: "desktop-zzzz9999", form_bad: "count" }); ctx.formBad({ type: "done" });
  ok("done.form_bad → clarify_bad { why }:八個值各送一次;怪值、別條對話、沒帶都不送", J(ctx.tracked) === J(["count", "len", "char", "dup", "shape", "act", "gone", "again"].map((w) => ["clarify_bad", { why: w }])), ctx.tracked);
  // 卡比聊天欄高:停在 agent 那句、從第一題看起,不捲到底(spec C5)
  const rect = (o, top, h) => { o.offsetHeight = h; o.getBoundingClientRect = () => ({ top: top - box.scrollTop }); };
  const D = thread("desktop-aaaa1111"), host = bubble(D); ctx.turnAiBubbles = [host];
  box.clientHeight = 600; box.scrollTop = 0; box.getBoundingClientRect = () => ({ top: 100 });
  const tall = (cardH, hostTop, cardTop) => { const mk0 = node; ctx.document.createElement = (tag) => { const e = mk0(tag); if (/^div$/i.test(tag)) rect(e, 100 + cardTop, cardH); return e; }; rect(host, 100 + hostTop, 0); ctx.chatStick = true; ctx.chatTop = 0; box.scrollTop = 0; ctx.formChunk(CHUNK); ctx.formTurnEnd(true); ctx.document.createElement = mk0; };
  tall(900, 2000, 2040);
  ok("卡比聊天欄高:放開黏著底部、停在 agent 那句(回覆泡泡頂)", ctx.chatStick === false && box.scrollTop === 2000 && ctx.chatTop === 2000, [ctx.chatStick, box.scrollTop]);
  tall(900, 2000, 2700);
  ok("…正文很長時改從第一題往上三分之一欄高的地方看起(第一題一定在畫面裡)", box.scrollTop === 2700 - 200, box.scrollTop);
  tall(300, 2000, 2040);
  ok("卡比聊天欄矮:不動,照舊黏著底部", ctx.chatStick === true && box.scrollTop === 0);
  ctx.tabBg = () => true; tall(900, 2000, 2040); ctx.tabBg = () => false;
  ok("背景分頁:不動眼前那條的捲動", ctx.chatStick === true && box.scrollTop === 0);
  { const mk0 = ctx.document.createElement; ctx.document.createElement = (tag) => { const e = mk0(tag); if (/^div$/i.test(tag)) rect(e, 2140, 900); return e; }; rect(host, 2100, 0);
    ctx.chatStick = false; box.scrollTop = 500; ctx.formChunk(CHUNK); ctx.formTurnEnd(true); ctx.document.createElement = mk0;
    ok("用戶自己往上捲著(沒黏底):不動他的位置", ctx.chatStick === false && box.scrollTop === 500, box.scrollTop); }
  // 背景分頁:回合結束時 turnAiBubbles 是那條自己的(TAB_KEYS 換進來),畫在它的 .chat-thread 裡,眼前那條不多東西
  const B = thread("desktop-bbbb2222"), bb = bubble(B);
  const saved = F(); ctx.setForm({ pending: null, live: null, shown: false, inflight: null, shownAt: 0, undoable: null });
  ctx.sessionId = "desktop-bbbb2222"; ctx.turnAiBubbles = [bb];
  ctx.formChunk(Object.assign({}, CHUNK, { session_id: "desktop-bbbb2222" })); ctx.formTurnEnd(true);
  const bgLive = F().live; ctx.setForm(saved); ctx.sessionId = "desktop-aaaa1111";
  ok("背景分頁收到 form chunk:畫在它自己那條的泡泡裡,眼前那條(A)沒多東西", !!bgLive && bgLive.parentNode === bb && !all(A).some((n) => /\bcform\b/.test(n.className)));
})();

// ── 6. 接線、字串、token、樣式 ──
ok("app.js:FORM_TAG 同 runtime _TAG_RE 的 </?;FORM_OPEN_TAIL 藏長半截;LIVE_TAIL_TAGS 有 <form", app.includes('const FORM_TAG = /[ \\t]*<\\/?form\\b[^<>]*>[ \\t]*/g;') && app.includes("const FORM_OPEN_TAIL = /[ \\t]*<form\\b[^<>]*$/;") && /const LIVE_TAIL_TAGS = \[[^\]]*"<form"[,\]]/.test(app)
  && /if \(text\.indexOf\("<form"\) >= 0 \|\| text\.indexOf\("<\/form"\) >= 0\) text = text\.replace\(FORM_TAG, ""\)\.replace\(\/\\s\+\$\/, ""\);/.test(app) && /if \(live\) \{\n    text = text\.replace\(FORM_OPEN_TAIL, ""\);/.test(app));
ok("app.js:整塊藏只在串流中(live),而且在剝標記之前(剝了就認不出哪一行是區塊)", /  if \(live && text\.indexOf\("<form>"\) >= 0\) text = formLiveMask\(text\);\n  if \(text\.indexOf\("<form"\)/.test(app));
ok("app.js 接線:sendDraft 清空前 formSnap;沒送出去的 unlock 叫 formUnsend;started／queued 才 formSettle;回合結束 formTurnEnd(!stopped && !faulted);換語言 applyStatic 叫 formRepaint;done 帶 form_bad 叫 formBad",
  /if \(typeof sugSnap === "function"\) sugSnap\(msg\); if \(typeof formSnap === "function"\) formSnap\(msg\);[^\n]*\n  \$\("ta"\)\.value = "";/.test(app)
  && /const unlock = \(\) => \{ if \(typeof sugUnsend === "function"\) sugUnsend\(\); running = false; turnStopping = false; turnUiSync\(\); if \(typeof formUnsend === "function"\) formUnsend\(\);[^\n]*\};/.test(app)
  && /if \(typeof sugUndo === "function"\) sugUndo\(lastUserText, !turnGotReply && !turnHadTool\);[^\n]*\n    if \(typeof formUndo === "function"\) formUndo\(lastUserText, !turnGotReply && !turnHadTool\);/.test(app)
  && /if \(\(r\.started \|\| r\.queued\) && typeof formSettle === "function"\) formSettle\(msg\);/.test(app)
  && /if \(typeof sugTurnEnd === "function"\) sugTurnEnd\(!stopped && !faulted\);[^\n]*\n  if \(typeof formTurnEnd === "function"\) formTurnEnd\(!stopped && !faulted\);/.test(app)
  && /if \(typeof formRepaint === "function"\) formRepaint\(\);/.test(cut(app, "function applyStatic(", "\n}\n"))
  && /if \(c\.type === "done" && c\.form_bad && typeof formBad === "function"\) formBad\(c\);/.test(cut(app, "function turnEventIn(c) {", "// turnFaulted:")));
ok("app.js 接線:held 的那句送不出去不塞回輸入框(字還在卡上);畫面外開跑的一輪 turnFresh(null) 叫 formDrop",
  /if \(lastUserTyped && !\(opts && opts\.held\)\) stopRestore\(msg, attachments\);/.test(cut(app, "async function submitMessage(", "\n}\n"))
  && /if \(!bubble && typeof formDrop === "function"\) formDrop\(\);/.test(cut(app, "function turnFresh(", "\n}\n")));
{ const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
  ok("main.js:runTurn 帶 --form-ask、手機來的回合不帶;舊的 --clarify-form 不再帶", /\n    \.\.\.\(rec\.origin === "mobile" \? \[\] : \["--form-ask"\]\),\n/.test(main) && !/"--clarify-form"/.test(main));
  ok("main.js:track-feature 把畫面給的屬性交給 telemetry.track(只收 FEATURE_EXTRA 點名的鍵與值),name 用 IPC 那一格、不被屬性蓋掉",
    /ipcMain\.on\("track-feature", \(e, name, props\) => \{ if \(fromOurPage\(e\) && \(USER_DATA_ON \|\| !udTmName\(name\)\)\) tm\(\)\.track\("feature_used", Object\.assign\(\{\}, props && typeof props === "object" \? props : \{\}, \{ name \}\)\); \}\);/.test(main)); }
ok("chattabs.js:FORM 的分頁預設值跟 form.js 同形", /\["FORM", \(\) => FORM, \(v\) => \{ FORM = v; \}, \(\) => \(\{ pending: null, live: null, shown: false, inflight: null, shownAt: 0, undoable: null \}\)\]/.test(fs.readFileSync(path.join(R, "chattabs.js"), "utf8")));
{ const si = html.indexOf('<script src="suggest.js">'), fi = html.indexOf('<script src="form.js">'), ci = html.indexOf('<script src="chattabs.js">');
  ok("index.html:form.js 在 suggest.js 之後、chattabs.js 之前;form.css 有載", si > 0 && fi > si && ci > fi && /<link rel="stylesheet" href="form\.css">/.test(html)); }
ok("form.js:六個網頁共用常數(parity 比原文)、只收 id ask、狀態只在記憶體", /^const FORM_MAX_QUESTIONS = 5;$/m.test(formSrc) && /^const FORM_MAX_OPTIONS = 7;/m.test(formSrc) && /^const FORM_MIN_OPTIONS = 2;$/m.test(formSrc) && /^const FORM_Q_CHARS = 40;$/m.test(formSrc) && /^const FORM_OPT_CHARS = 32;$/m.test(formSrc)
  && /^const FORM_OWN_MAX = 200;/m.test(formSrc) && /^const FORM_ID = "ask";$/m.test(formSrc)
  && /^let FORM = \{ pending: null, live: null, shown: false, inflight: null, shownAt: 0, undoable: null \};$/m.test(formSrc) && !/localStorage|lsSet|saveSession|chat-results/.test(formSrc));
{ const code = formSrc.replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, "");
  // 回合結束在 turnEndPost 裡同步跑(已在那個分頁的 withTab 裡):畫卡的路不讀有沒有回合。唯一讀 running 的是主鈕「這條對話還在跑」那一道(spec clarify-form-v2 B2)
  ok("form.js 只在主鈕那一道讀 running(formChunk／formTurnEnd／formBuild 不讀)、不用 busyOn／csAnyTurn", !!formSrc && !/busyOn\(|csAnyTurn\(/.test(code)
    && (code.match(/\brunning\b/g) || []).length === 1 && /if \(running\) \{ formSlot\(el, "form\.busy"\); return; \}/.test(cut(code, "function formUse(", "\n}\n")));
  ok("form.js:舊的台指期型錄畫法整個拿掉(txf_backtest、years、note、placeholder、模板句)", !/txf_backtest|FORM_IDS|FORM_NOTES|formYearPaint|form\.note|form\.ph|sentence_other|FORM_MAX_SENTENCE_CHARS|placeholder/.test(code));
  // 埋點只准這幾種:事件名、clarify_shown 的 n、clarify_click 的 own／n／chg、clarify_bad 的 why。自打的字、題目、選項與長度不進事件
  const calls = [...code.matchAll(/trackFeature\(([^;]*?)\);/g)].map((m) => m[1].trim());
  const ALLOW = ['"clarify_shown", { n: String(p.questions.length) }', '"clarify_bad", { why: c.form_bad }', '"clarify_click", sent ? inf.props : formProps(now, live._form.qs.length)', '"clarify_missed"', '"clarify_undo"'];
  ok("form.js:埋點呼叫只有白名單這五條(不帶題目、選項、自打的字或長度)", calls.length === ALLOW.length && calls.every((c) => ALLOW.indexOf(c) >= 0), calls);
  ok("form.js:formProps 只組 own／n／chg 三格、值都是字串", /const formProps = \(a, n\) => \(\{ own: a\.own \? "yes" : "no", n: String\(n\), chg: a\.chg \? "changed" : "kept" \}\);/.test(code));
  ok("form.js:agent 的字與自打的字只用 textContent／value 畫,不拼 HTML", !/innerHTML|insertAdjacentHTML|outerHTML/.test(code));
  ok("form.js:FORM_OWN_MAX 每題另計", /n > FORM_OWN_MAX/.test(code)); }
{ const po = (lang) => { const s = fs.readFileSync(path.join(SHELL, "i18n", lang + ".po"), "utf8"), o = {}; for (const m of s.matchAll(/^msgid "([^"]+)"\nmsgstr "((?:[^"\\]|\\.)*)"/gm)) o[m[1]] = m[2]; return o; };
  const zh = po("zh"), en = po("en");
  const WANT = {
    "form.other": ["其他，自己描述", "Other, I'll describe"],
    "form.use": ["用這些設定", "Use these settings"], "form.say": ["有幾個設定要選，表單在回覆下面", "A few settings to pick; the form is under the reply"],
    "form.sending": ["送出中…", "Sending…"],
    "form.empty": ["寫一句，或改選上面的。", "Write a line, or pick one above."], "form.long": ["最多 {max} 字，現在 {n} 字。更長的貼到下面的輸入框。", "{max} characters at most, {n} now. Paste longer text in the box below."],
    "form.busy": ["這條對話還在跑，跑完再按。", "This chat is still running. Try again when it finishes."], "form.fail": ["沒有送出去，再按一次。", "Not sent. Press again."],
  };
  const bad = Object.keys(WANT).filter((k) => zh[k] !== WANT[k][0] || en[k] !== WANT[k][1]);
  const extra = Object.keys(zh).concat(Object.keys(en)).filter((k) => k.startsWith("form.") && !(k in WANT));
  ok("8 條 form.* 字串 zh／en 逐字(.po;台指期型錄、資料那一句、placeholder 都拿掉),沒有多的", Object.keys(WANT).length === 8 && bad.length === 0 && extra.length === 0, bad.map((k) => k + ": " + zh[k] + " / " + en[k]).concat(extra));
  ok("strings.js 也有(po2js 重跑過)", Object.keys(WANT).every((k) => STR.zh[k] === WANT[k][0] && STR.en[k] === WANT[k][1]) && !Object.keys(STR.zh).some((k) => /^form\.(txf_backtest|note)\./.test(k)));
  ok("隱私清單新增 priv.c.feat.25(表單的 n／own／chg／why;不含題目、選項、自打的字),app.js 的功能那一群 1–30 連號", !!zh["priv.c.feat.25"] && !!en["priv.c.feat.25"] && /\["feat", 30\]/.test(app) && zh["priv.c.feat.25"] === "填答表單：記題數、有沒有改建議或自己打、出錯的類別，不含題目與答案"); }
{ const tok = read("tokens.css"), root = tok.slice(0, tok.indexOf('[data-theme="dark"] {')), dark = tok.slice(tok.indexOf('[data-theme="dark"] {'));
  ok("tokens.css light:卡殼 bg-body 無框;radio off 欄位底＋greyLight 框、on 填 control-fill＋白點", /--cf-bg: var\(--bg-body\); --cf-border: transparent;/.test(root) && /--check-bg: var\(--surface-field\);/.test(root) && /--check-border: var\(--color-greyLight\);/.test(root)
    && /--check-on-bg: var\(--control-fill\);/.test(root) && root.includes("--check-on-radio: url(\"data:image/svg+xml,%3csvg xmlns='http://www.w3.org/2000/svg' viewBox='-4 -4 8 8'%3e%3ccircle r='2' fill='%23ffffff'/%3e%3c/svg%3e\");"));
  ok("tokens.css dark:卡殼 outlined(Wei 拍 A);checkbox／radio off 框 greyMedium(Wei 拍 B),off 底透明、點是 darkBody", /--cf-bg: transparent; --cf-border: var\(--border-frame\);/.test(dark) && /--check-bg: transparent;/.test(dark) && /--check-border: var\(--color-greyMedium\);/.test(dark) && !/--check-border: var\(--color-greyDark\)/.test(tok)
    && /--check-on-bg: var\(--control-fill\);/.test(dark) && dark.includes("--check-on-radio: url(\"data:image/svg+xml,%3csvg xmlns='http://www.w3.org/2000/svg' viewBox='-4 -4 8 8'%3e%3ccircle r='2' fill='%230f161a'/%3e%3c/svg%3e\");")); }
{ const css = formCss.replace(/\/\*[\s\S]*?\*\//g, "");
  const hovers = [...css.matchAll(/:hover/g)].length, inHover = (css.match(/@media \(hover: hover\) \{[\s\S]*?\n\}/g) || []).join("").split(":hover").length - 1;
  ok("form.css:不寫 hex、不另造 keyframes(進場用 results.css 的 res-in);class 用 cform-(確認框已經用掉 .cf-opt)", !!css && !/#[0-9a-fA-F]{3,8}\b/.test(css) && !/@keyframes/.test(css) && /animation: res-in var\(--motion-base\) var\(--ease-standard\) backwards;/.test(css) && !/\.cf-|\.cf\b/.test(css));
  ok("form.css:殼(內距 12−1、md 角、--cf-bg／--cf-border)、選項橫排 flex-wrap 欄距 16 每列 44、radio 18 走 --check-*", /\.msg\.ai \.cform \{[^}]*padding: calc\(var\(--space-12\) - 1px\);[^}]*border-radius: var\(--radius-md\);[^}]*background: var\(--cf-bg\);[^}]*border: 1px solid var\(--cf-border\);/.test(css)
    && /\.cform-opts \{[^}]*flex-wrap: wrap;[^}]*column-gap: var\(--space-16\);/.test(css) && /\.cform-opt \{[^}]*min-height: 44px;/.test(css) && /\.cform-opt input \{[^}]*width: 18px; height: 18px;[^}]*border-radius: var\(--radius-pill\);[^}]*var\(--check-bg\)[^}]*border: 1px solid var\(--check-border\);/.test(css)
    && /\.cform-opt input:checked \{[^}]*background-color: var\(--check-on-bg\);[^}]*border-color: var\(--check-on-bg\);[^}]*background-image: var\(--check-on-radio\);/.test(css) && /\.cform-opt input:focus-visible \{ outline: 2px solid var\(--focus-ring\); outline-offset: 2px; \}/.test(css));
  ok("form.css:選項列上緣對齊(spec C5):align-items flex-start、border-box 44 高、上下內距 (44 − 一行字高)/2;選項字可折行", /\.cform-opt \{[^}]*align-items: flex-start;[^}]*box-sizing: border-box; min-height: 44px; padding: calc\(\(44px - 1\.4em\) \/ 2\) 0;[^}]*line-height: 1\.4;/.test(css)
    && !/\.cform-opt \{[^}]*align-items: center/.test(css) && /\.cform-opt span \{ min-width: 0; overflow-wrap: anywhere; \}/.test(css));
  { const appCss = read("app.css"), p = appCss.indexOf(".msg.ai p {");
    ok("app.css:卡內錯誤句、狀態句壓過 .msg.ai p 的段落邊距(0,3,0;設計稽核 clarify-c 必修 1:錯誤句離欄 8、狀態句不偏)",
      p >= 0 && appCss.indexOf(".msg.ai .cform .cform-err { margin: var(--space-8) 0 0; }") > p
      && appCss.indexOf(".msg.ai .cform .cform-slot { margin: 0; }") > p); }
  ok("form.css:題與題之間 24(設計稽核:組內列距約 26,組間要比它大)", /\.cform fieldset \+ fieldset \{ margin-top: var\(--space-24\); \}/.test(css));
  ok("form.css:資料那一句與 placeholder 的規則拿掉", !/cform-note|::placeholder/.test(css));
  ok("form.css:新寫的 :hover 都包在 @media (hover: hover)", !!css && hovers === inHover, { hovers, inHover });
  ok("form.css:文字欄 --surface-field／--border-field、md 角、內距 12、最低 68 最高 148 自己捲;≤768 與觸控 16px;錯誤 --color-redText 12px 欄下 8",
    /\.cform-own \{[^}]*min-height: 68px; max-height: 148px;[^}]*padding: var\(--space-12\);[^}]*overflow-y: auto; border: 1px solid var\(--border-field\); border-radius: var\(--radius-md\); background: var\(--surface-field\);/.test(css)
    && /@media \(max-width: 768px\), \(pointer: coarse\) \{ \.cform-own \{ font-size: 16px; \} \}/.test(css)
    && /\.cform-own\[aria-invalid="true"\][^{]*\{ border-color: var\(--color-redText\); \}/.test(css) && /\.cform-err \{ margin: var\(--space-8\) 0 0; font-size: 12px;[^}]*color: var\(--color-redText\); \}/.test(css));
  ok("form.css:暗面錯誤字與紅框改 --color-redBlack(darkCard 上 redText 只有 3.97:1;canon interaction › Error)",
    /\[data-theme="dark"\] \.cform-err \{ color: var\(--color-redBlack\); \}/.test(css)
    && /\[data-theme="dark"\] \.cform-own\[aria-invalid="true"\], \[data-theme="dark"\] \.cform-own\[aria-invalid="true"\]:focus \{ border-color: var\(--color-redBlack\); \}/.test(css));
  ok("form.css:狀態句(role=status)平常不藏——沒有任何規則讓 .cform-slot display:none／visibility:hidden",
    !/\.cform-slot[^{]*\{[^}]*(?:display: none|visibility: hidden)/.test(css)); }
// 全 app 的 checkbox／radio(appearance: none 的 18px 控件)off 框都讀 --check-border:dark 值換 greyMedium(Wei 拍 B)一處改全站。列舉,多一顆沒跟就紅
{ const hits = [];
  for (const f of fs.readdirSync(R).filter((n) => n.endsWith(".css")).sort()) {
    const css = read(f).replace(/\/\*[\s\S]*?\*\//g, "");
    for (const m of css.matchAll(/([^{}]+)\{([^}]*)\}/g)) if (/appearance: none/.test(m[2]) && /width: 18px; height: 18px/.test(m[2])) hits.push({ f, sel: m[1].trim(), ok: /border: 1px solid var\(--check-border\)/.test(m[2]) });
  }
  ok("checkbox／radio off 框都讀 --check-border(" + hits.map((h) => h.sel).join("、") + ")", hits.length >= 4 && hits.every((h) => h.ok) && ["cform-opt input", "cf-opt input", "shr-rad input", "ps-cb"].every((x) => hits.some((h) => h.sel.endsWith(x))), hits.filter((h) => !h.ok)); }
// 手機中轉:api relay.py 的 TURN_TYPES 沒有 form,外殼送給手機時跳過(relay.js 的 TURN_TYPES 同一份)
{ const RL = require(path.join(SHELL, "relay.js"));
  const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "relay.py");
  const m = fs.existsSync(apiPy) && /^TURN_TYPES = \(([^)]*)\)/m.exec(fs.readFileSync(apiPy, "utf8"));
  const apiT = m ? [...m[1].matchAll(/"(\w+)"/g)].map((x) => x[1]) : null;
  ok("手機中轉不轉 form chunk:relay.js TURN_TYPES 沒有 form", !RL.TURN_TYPES.includes("form"), RL.TURN_TYPES);
  // 旁邊沒有 api 樹(CI)才 SKIP;樹在、常數讀不到照紅
  if (!fs.existsSync(path.dirname(path.dirname(apiPy)))) console.log("SKIP  relay.js TURN_TYPES 與 api relay.py 比對(需要 BLAVE_API_DIR 或 monorepo 版面)");
  else ok("relay.js TURN_TYPES 與 api relay.py 同一份(設 BLAVE_API_DIR)", !!apiT && J(apiT) === J(RL.TURN_TYPES), { shell: RL.TURN_TYPES, api: apiT }); }
// 埋點屬性:外殼 FEATURE_EXTRA 的 clarify_* 三組跟 api EXTRA_PROPS["feature_used:clarify_*"] 同鍵同值同順序
{ const { FEATURE_EXTRA } = require(path.join(SHELL, "telemetry.js"));
  const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
  const WANT = { clarify_shown: { n: ["1", "2", "3", "4", "5"] }, clarify_click: { own: ["yes", "no"], n: ["1", "2", "3", "4", "5"], chg: ["kept", "changed"] },
    clarify_bad: { why: ["count", "len", "char", "dup", "shape", "act", "gone", "again"] } };
  ok("telemetry.js FEATURE_EXTRA:clarify_shown n、clarify_click own／n／chg、clarify_bad why(值同 form.js FORM_BAD)", Object.keys(WANT).every((k) => J(FEATURE_EXTRA[k]) === J(WANT[k])) && /^const FORM_BAD = \["count", "len", "char", "dup", "shape", "act", "gone", "again"\];$/m.test(formSrc));
  if (!fs.existsSync(path.dirname(path.dirname(apiPy)))) console.log("SKIP  FEATURE_EXTRA 與 api EXTRA_PROPS 比對(需要 BLAVE_API_DIR 或 monorepo 版面)");
  else { const src = fs.readFileSync(apiPy, "utf8"), off = Object.keys(WANT).filter((k) => {
      const m = new RegExp('"feature_used:' + k + '": \\{([^}]*)\\}').exec(src); if (!m) return true;
      const got = {}; for (const x of m[1].matchAll(/"(\w+)": \(([^)]*)\)/g)) got[x[1]] = [...x[2].matchAll(/"([^"]*)"/g)].map((y) => y[1]);
      return J(got) !== J(WANT[k]); });
    ok("FEATURE_EXTRA clarify_* 與 api EXTRA_PROPS 同鍵同值同順序(設 BLAVE_API_DIR)", off.length === 0, off); } }

console.log(red ? `\n${red} 紅` : "\nALL PASS");
process.exit(red ? 1 : 0);
