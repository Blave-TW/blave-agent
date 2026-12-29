/* 聊天裡的設定表單(spec clarify-form-v2-2026-12-16 C3、C5;B2 的文字欄與狀態照舊):agent 自己出題,runtime 把回覆裡的 <form> 區塊
   剝成 {type:"form", id:"ask", questions:[{q, options}]};這裡先收著,回合結束(沒出錯、沒被停)才畫在這一輪最後一則回覆的正文之後。
   題目與選項是模型寫的不可信字:只用 textContent 畫、不掛 data-i18n;每題第一個選項預選(agent 的建議),最後外殼自己補「其他，自己描述」,
   選了就在那題底下打字。改選項什麼都不送;「用這些設定」把「題目：答案」一題一行直接送出(同輸入框那條路,草稿留著)。
   回合真的送出去(started／queued)、或別台開了新回合,表單整張收掉;卡收掉時沒跟著送出去的自打文字搬進輸入框,接在草稿後面。
   只在記憶體(重開 app 不還原:歷史裡是文字版);FORM 進 chattabs.js 的 TAB_KEYS,跟著分頁走。
   在 suggest.js 之後、chattabs.js 之前載入(TAB_KEYS 建表時 FORM 要已存在)。 */
let FORM = { pending: null, live: null, shown: false, inflight: null, shownAt: 0, undoable: null };
let formSeq = 0;
const FORM_ID = "ask";
// 下面六個跟網頁工作頁同名同值(tests/check_web_desktop_parity.js 比原文);題數、選項數、字數同 runtime/form_ask.py(tests/check_shell_form.js 比)
const FORM_MAX_QUESTIONS = 5;
const FORM_MAX_OPTIONS = 7;   // 含「其他，自己描述」;agent 的選項是 FORM_MIN_OPTIONS 到 FORM_MAX_OPTIONS - 1
const FORM_MIN_OPTIONS = 2;
const FORM_Q_CHARS = 40;
const FORM_OPT_CHARS = 32;
const FORM_OWN_MAX = 200;   // 卡內自打的字,每題另計(清理後、Array.from 計);超過不截斷、不送
// done.form_bad 的值(references/turn-events.md),外殼照送 clarify_bad;api EXTRA_PROPS 同一份
const FORM_BAD = ["count", "len", "char", "dup", "shape", "act", "gone", "again"];

const formLen = (s) => Array.from(s).length;
const formKey = (s) => s.replace(/\ufe0f/g, "").normalize("NFKC").toLowerCase().replace(/\s+/g, " ").trim();
// 看不見的字(Cc、Cf、預設不顯示的字、U+2800):跟 runtime form_ask.HIDDEN 同一張表(tests/form_ask_vectors.json 的 hidden)。
// emoji 帶的 U+FE0F 不在表裡:照樣顯示,只在比對前拿掉(formKey)
const FORM_HIDDEN = /[\u0000-\u001f\u007f-\u009f\u00ad\u034f\u0600-\u0605\u061c\u06dd\u070f\u0890-\u0891\u08e2\u115f-\u1160\u17b4-\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164\ufe00-\ufe0e\ufeff\uffa0\ufff0-\ufffb\u{110bd}\u{110cd}\u{13430}-\u{1343f}\u{1bca0}-\u{1bca3}\u{1d173}-\u{1d17a}\u{e0000}-\u{e0fff}]/u;
const FORM_HIDDEN_ALL = new RegExp(FORM_HIDDEN.source, "gu");
const FORM_CJK = /[\u3400-\u9fff]/;   // 同 runtime form_ask._CJK_RE

/* 純函式(tests/check_shell_form.js 跑 tests/form_ask_vectors.json):chunk → { id, questions } 或 null。
   VM 送來的是不可信輸入:規則同 runtime form_ask.parse 的上限,任何一項不合整張丟,不畫半張 */
function formPick(c) {
  if (!c || typeof c !== "object" || c.id !== FORM_ID || !Array.isArray(c.questions)) return null;
  const qs = c.questions;
  if (qs.length < 1 || qs.length > FORM_MAX_QUESTIONS) return null;
  const ok = (s, max) => typeof s === "string" && formLen(s) >= 1 && formLen(s) <= max && !FORM_HIDDEN.test(s) && formKey(s) !== "";
  const out = [], seenQ = new Set();
  for (const q of qs) {
    if (!q || typeof q !== "object" || !ok(q.q, FORM_Q_CHARS) || seenQ.has(formKey(q.q))) return null;
    seenQ.add(formKey(q.q));
    const o = q.options;
    if (!Array.isArray(o) || o.length < FORM_MIN_OPTIONS || o.length > FORM_MAX_OPTIONS - 1 || !o.every((x) => ok(x, FORM_OPT_CHARS))) return null;
    if (new Set(o.map(formKey)).size !== o.length) return null;
    out.push({ q: q.q, options: o.slice() });
  }
  return { id: FORM_ID, questions: out };
}
/* 純函式:一題一行「題目：答案」(spec C3)。題目有中文用全形冒號,其餘半形加空格;答案有換行時從下一行開始。同 runtime form_ask.sentence */
const formSentence = (questions, answers) => questions.map((q, i) => q + (FORM_CJK.test(q) ? "：" : ": ") + (answers[i].indexOf("\n") >= 0 ? "\n" + answers[i] : answers[i])).join("\n");
/* 純函式:卡內自打的字(不可信,權限同輸入框)。拿掉看不見的字,只留換行;連續空行併成一行;頭尾空白去掉 */
const formClean = (x) => String(x == null ? "" : x).replace(/\r\n?/g, "\n").replace(FORM_HIDDEN_ALL, (c) => (c === "\n" ? c : "")).replace(/\n\s*\n/g, "\n").trim();

function formChunk(c) {
  if (c && c.session_id && c.session_id !== sessionId) return;
  FORM.pending = formPick(c);
}
/* app.js turnEventIn 收到 done 叫:runtime 判這一輪的表單哪裡不合(spec C9),原因照送。只送原因,不送題目 */
function formBad(c) {
  if (!c || (c.session_id && c.session_id !== sessionId) || FORM_BAD.indexOf(c.form_bad) < 0) return;
  trackFeature("clarify_bad", { why: c.form_bad });
}
/* app.js turnEndPost 叫(已在那個分頁的 withTab 裡、最後一次 paintAi 之後):ok 才畫。
   落點是這一輪最後一則還在 DOM 的回覆(旁白泡泡被拿掉後還留在 turnAiBubbles 裡),不是 chat-scroll——背景分頁回合結束時那是別條的 */
function formTurnEnd(ok) {
  const p = FORM.pending;
  FORM.pending = null;
  if (!ok || !p) return;
  const host = turnAiBubbles.filter((b) => b.parentNode).pop();
  if (!host) return;
  if (FORM.live) { formRescue(FORM.live, null); FORM.live.remove(); }
  const el = formBuild(p);
  host.appendChild(el);
  Object.assign(FORM, { live: el, shown: true, shownAt: performance.now() });   // 防誤觸從畫出來那一刻算,不掛動畫
  formScroll(host, el);
  trackFeature("clarify_shown", { n: String(p.questions.length) });
  srSay(t("form.say"));
}
/* 卡比聊天欄高(spec C5):停在 agent 那句、從第一題看起,不捲到底。黏著底部時 chatRO 會在卡長出來時拉到底,所以先放開黏著。
   用戶自己往上捲著(沒黏底)、背景分頁(捲動容器是眼前那條的)都不動 */
function formScroll(host, el) {
  if (!chatStick || (typeof tabBg === "function" && tabBg())) return;
  const box = $("chat-scroll");
  if (!box || !el.getBoundingClientRect || el.offsetHeight <= box.clientHeight) return;
  const top0 = box.getBoundingClientRect().top - box.scrollTop;
  const hostTop = host.getBoundingClientRect().top - top0, cardTop = el.getBoundingClientRect().top - top0;
  chatStick = false;
  box.scrollTop = Math.max(hostTop, cardTop - Math.round(box.clientHeight / 3));
  chatTop = box.scrollTop;
}
function formBuild(p) {
  const n = ++formSeq;
  const mk = (tag, cls, key) => { const e = document.createElement(tag); if (cls) e.className = cls; if (key) { e.textContent = t(key); e.dataset.i18n = key; } return e; };
  const el = mk("div", "cform");
  el._form = { qs: [], slot: null, slotKey: null };
  p.questions.forEach((q, qi) => {
    const fs = mk("fieldset"), opts = mk("div", "cform-opts"), lg = mk("legend"), base = "cform-" + n + "-" + qi;
    lg.textContent = q.q; lg.id = base + "-q";
    fs.appendChild(lg);
    const st = { q: q.q, options: q.options, inputs: [], own: null, err: null, errN: 0, errEl: null };
    q.options.concat([null]).forEach((o, i) => {
      const row = mk("label", "cform-opt"), r = mk("input"), tx = o === null ? mk("span", "", "form.other") : mk("span");
      if (o !== null) tx.textContent = o;
      r.type = "radio"; r.name = base; r.value = o === null ? "other" : String(i); r.checked = i === 0;
      r.addEventListener("change", () => formOwnPaint(st));
      if (o === null) {
        tx.id = base + "-other";
        // 滑鼠或觸控點這一列才直接進欄;方向鍵經過時焦點留在圓鈕(鍵盤選取的 click 事件 detail 是 0),Tab 才進欄
        row.addEventListener("click", (e) => { if (e && e.detail > 0) setTimeout(() => { if (!st.own.hidden) st.own.focus(); }, 0); });
      }
      row.append(r, tx); opts.appendChild(row);
      st.inputs.push(r);
    });
    fs.appendChild(opts);
    formOwnBuild(el, st, fs, base, mk);
    el._form.qs.push(st);
    el.appendChild(fs);
  });
  const acts = mk("div", "cform-acts"), use = mk("button", "btn-fill cform-use", "form.use"), slot = mk("p", "cform-slot");
  use.type = "button"; el._form.use = use;
  use.addEventListener("click", () => formUse(el));
  slot.setAttribute("role", "status"); el._form.slot = slot;
  acts.append(use, slot); el.appendChild(acts);
  return el;
}
/* 「其他，自己描述」底下的文字欄與錯誤行。名字 = 那個選項字＋該題題目(每題都有一個「其他」,光選項字分不出是哪題)。
   不放 placeholder:題目不固定,例子會對不上。只用 textContent／value,不拼 HTML */
function formOwnBuild(el, st, fs, base, mk) {
  const own = mk("textarea", "cform-own"), err = mk("p", "cform-err");
  own.rows = 2; own.hidden = true;
  own.setAttribute("aria-labelledby", base + "-other " + base + "-q");
  err.id = base + "-err"; err.hidden = true;
  let composing = false;   // 同輸入框的三道守衛(app.js #ta keydown):組字中、組字剛結束(Safari 先發 compositionend,那顆 Enter 帶 229)都不送
  own.addEventListener("compositionstart", () => { composing = true; });
  own.addEventListener("compositionend", () => { composing = false; });
  own.addEventListener("blur", () => { composing = false; });
  own.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !composing && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); formUse(el); }
  });
  own.addEventListener("input", () => { formOwnFit(own); if (st.err) formOwnCheck(st, false); });
  Object.assign(st, { own, errEl: err });
  fs.append(own, err);
}
function formOwnFit(own) { own.style.height = "auto"; own.style.height = Math.min(148, own.scrollHeight + 2) + "px"; }
const formPicked = (st) => { const r = st.inputs.find((x) => x.checked); return r ? r.value : null; };
const formOwnOn = (st) => formPicked(st) === "other";
// 選到「其他」才出現;換走時欄位收起、字留著(卡收掉時再搬進輸入框),錯誤一起清
function formOwnPaint(st) {
  st.own.hidden = !formOwnOn(st);
  if (st.own.hidden) formErr(st, null);
}
// strict:按了送出才算「空白」;打字途中只收回已經出現的錯誤。回傳清理後的字、沒選「其他」回 "",不合回 null
function formOwnCheck(st, strict) {
  if (!formOwnOn(st)) { formErr(st, null); return ""; }
  const own = formClean(st.own.value), n = formLen(own);
  if (!n && strict) { formErr(st, "form.empty"); return null; }
  if (n > FORM_OWN_MAX) { formErr(st, "form.long", n); return null; }
  formErr(st, null);
  return own;
}
function formErr(st, key, n) {
  st.err = key || null; st.errN = n || 0;
  st.errEl.textContent = key ? t(key, { n: String(n || 0), max: String(FORM_OWN_MAX) }) : "";
  st.errEl.hidden = !key;
  if (key) { st.own.setAttribute("aria-invalid", "true"); st.own.setAttribute("aria-describedby", st.errEl.id); }
  else { st.own.removeAttribute("aria-invalid"); st.own.removeAttribute("aria-describedby"); }
}
function formSlot(el, key) { const s = el._form.slot; if (!s) return; s.textContent = key ? t(key) : ""; el._form.slotKey = key || null; }
// 換語言:帶字數的錯誤句、狀態句重畫(「其他，自己描述」與主鈕掛 data-i18n 由 applyStatic 換;題目與選項是 agent 的字,不換)
function formRepaint() {
  document.querySelectorAll(".cform").forEach((el) => {
    if (!el._form) return;
    el._form.qs.forEach((st) => { if (st.err) formErr(st, st.err, st.errN); });
    if (el._form.slotKey) formSlot(el, el._form.slotKey);
  });
}
/* 卡上現在的答案 → { text, own, ownQs, chg }。own = 有一題送的是自打的字(ownQs 是哪幾題);chg = 有一題不是建議(第一個選項)。
   strict 時自打的字不合就回 null(錯誤已畫、焦點給第一個錯的欄);不 strict 只拿來比對,空白或超長照原字接 */
function formAnswers(el, strict) {
  const qs = el._form.qs, ans = [], ownQs = [];
  let chg = false, first = null;
  for (const st of qs) {
    const v = formPicked(st);
    if (v === "other") {
      const w = strict ? formOwnCheck(st, true) : formClean(st.own.value);
      if (w === null) { first = first || st; continue; }
      ownQs.push(st); chg = true; ans.push(w);
    } else { if (v !== "0") chg = true; ans.push(st.options[Number(v)]); }
  }
  if (first) { first.own.focus(); return null; }
  return { text: formSentence(qs.map((st) => st.q), ans), own: ownQs.length > 0, ownQs, chg };
}
const formProps = (a, n) => ({ own: a.own ? "yes" : "no", n: String(n), chg: a.chg ? "changed" : "kept" });
// 卡所在的那條 .chat-thread(背景分頁也是它自己那條)
function formThread(el) { let n = el; while (n && !/\bchat-thread\b/.test(n.className || "")) n = n.parentNode; return n; }
const formLastIn = (th) => (th && th.children && th.children.length ? th.children[th.children.length - 1] : null);
// 送出中按鈕的樣子:字換「送出中…」、aria-disabled(不用 disabled,焦點留在鈕上)
function formSending(el, on) {
  const b = el._form.use, k = on ? "form.sending" : "form.use";
  b.textContent = t(k); b.dataset.i18n = k;
  if (on) b.setAttribute("aria-disabled", "true"); else b.removeAttribute("aria-disabled");
}

function formUse(el) {
  if (FORM.live !== el || performance.now() - FORM.shownAt < motionBaseMs()) return;
  if (FORM.inflight && FORM.inflight.direct) return;   // 送出中:連按只送一次
  formSlot(el, null);
  const a = formAnswers(el, true);
  if (!a) return;
  if (running) { formSlot(el, "form.busy"); return; }   // 這條對話還在跑:不送,鈕旁邊講一句
  // 雲端視角被閘住(主機還沒開好、連不上):不送,講輸入框那句原因,不講「沒有送出去」(再按也一樣)
  if (typeof envInputGate === "function" && envInputGate()) { const k = $("ta").dataset.i18nPh; formSlot(el, k === "chat.ph.cloudGate" || k === "chat.ph.cloudUnreach" ? k : null); return; }
  const text = a.text, th = formThread(el), before = formLastIn(th), stops = typeof turnStopSeq === "number" ? turnStopSeq : 0;
  // 不經 sendDraft:輸入框的草稿不清、不合併。held:送不出去時句子不塞回輸入框(卡、選項、字都還在卡上)。
  // 結算(收掉、記 clarify_click)在回合真的送出去那一刻(formSettle);埋點屬性在送出這一刻記下,送出中改了選項也照送出的那句算
  FORM.inflight = { msg: text, shown: FORM.shown, direct: true, ownQs: a.ownQs, props: formProps(a, el._form.qs.length) };
  formSending(el, true);
  const back = (ok) => {
    if (ok) return;
    // 提早回 false 的路(輸入閘、還在跑)不經 unlock:這裡也清,不然鈕永遠停在「送出中…」
    if (FORM.inflight && FORM.inflight.direct && FORM.inflight.msg === text) FORM.inflight = null;
    if (!el.parentNode) return;
    formSending(el, false);
    // 已有專屬的說明(忙碌那一行、失敗卡、安裝卡留著那句)、或是用戶自己按了停止,就不再講;什麼都沒多出來才講「沒有送出去」
    if (formLastIn(th) === before && (typeof turnStopSeq !== "number" || turnStopSeq === stops)) formSlot(el, "form.fail");
  };
  submitMessage(text, { typed: true, src: "button", held: true }).then(back, () => back(false));
}
// 卡收掉時,沒跟著送出去的自打文字搬進輸入框、接在草稿後面(背景分頁放進那個分頁自己收著的草稿,同 stopRestore)。
// sent = 跟著送出去的那幾題(null = 都沒送);多題各一行
function formRescue(el, sent) {
  const f = el._form;
  if (!f) return;
  const own = f.qs.filter((st) => !(sent && sent.has(st))).map((st) => formClean(st.own.value)).filter(Boolean).join("\n");
  if (!own) return;
  if (typeof tabBg === "function" && tabBg()) { const C = CS.loaded.composer; C.text = C.text.trim() ? C.text.replace(/\s+$/, "") + "\n" + own : own; return; }
  const ta = $("ta");
  ta.value = ta.value.trim() ? ta.value.replace(/\s+$/, "") + "\n" + own : own;
  // 同 stopRestore:程式寫值後組字狀態歸零;輸入框有字了,建議托盤收起
  if (typeof envImeReset === "function") envImeReset(ta);
  if (typeof taImeReset === "function") taImeReset();
  autosize();
  if (typeof sugPaint === "function") sugPaint();
}
// 送出去的那句帶了哪幾題的自打文字:送出當下選的是「其他」的題(送出中又換走的也算,字已經在那句裡)
const formSentOwn = (el, inf) => new Set(el._form.qs.filter((st) => (inf ? inf.ownQs.indexOf(st) >= 0 : formOwnOn(st))));
// 畫面外開跑的一輪(別台、手機):表單收掉,自打的字搬進輸入框。不記埋點(app.js turnFresh 叫)
function formDrop() {
  if (FORM.live) { formRescue(FORM.live, null); FORM.live.remove(); }
  Object.assign(FORM, { live: null, shown: false, inflight: null, undoable: null });
}

/* 送出的結算(同 suggest 的三段式):sendDraft 清空輸入框之前記快照(不動 DOM),回合真的送出去(app.js r.started／r.queued)才收掉並記。
   沒經過 sendDraft 的入口(重送、卡片)沒有快照:表單照收,不記。主鈕送出一律 clarify_click(帶 own／n／chg),自己描述也是;自打的字與長度不進任何事件 */
function formSnap(msg) { FORM.inflight = { msg, shown: FORM.shown }; }
// 是不是卡上那一句:先比送出當下記的(送出中改了字或選項也認得),比不到再比卡上現在組得出的句子
// (安裝失敗後重試那條,inflight 已被 unlock 清掉;屬性照卡上現在的算)
function formSettle(msg) {
  const inf = FORM.inflight, live = FORM.live, shown = FORM.shown, sent = !!(inf && inf.direct && inf.msg === msg);
  const now = live && !sent ? formAnswers(live, false) : null;
  const mine = !!live && (sent || (!!now && now.text === msg));
  FORM.inflight = null;
  if (live) { formRescue(live, mine ? formSentOwn(live, sent ? inf : null) : null); live.remove(); }
  Object.assign(FORM, { live: null, shown: false, undoable: mine ? msg : null });
  if (mine && shown) trackFeature("clarify_click", sent ? inf.props : formProps(now, live._form.qs.length));
  else if (inf && !inf.direct && inf.msg === msg && inf.shown) trackFeature("clarify_missed");
}
// 沒送出去(busy、版本閘、暖機中停止、引擎起不來):表單本來就沒拆;鈕字與「沒有送出去」由 formUse 的 then 處理
function formUnsend() { FORM.inflight = null; }
// 主鈕直接送出的那輪,還沒回覆、沒工具收據就被停止(句子回到輸入框):同 sugUndo。app.js 回合結束停止那一支呼叫
function formUndo(msg, clean) {
  const d = FORM.undoable;
  FORM.undoable = null;
  if (d && d === msg && clean) trackFeature("clarify_undo");
}
