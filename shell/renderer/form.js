/* 聊天裡的澄清表單(spec agent-clarify-form-2026-10-31 §2):要做台指期回測、缺兩個以上設定時,runtime 把回覆尾端的
   <form id="…" …/> 剝成 {type:"form", id, questions};這裡先收著,回合結束(沒出錯、沒被停)才畫在這一輪最後一則回覆的正文之後。
   改選項什麼都不送;「用這些設定」把組好的句子直接送出(同輸入框那條路,草稿留著)。選「其他，自己描述」在卡裡打字,
   同一顆鈕把模板句接上自打的字送出(spec clarify-form-v2 B2)。回合真的送出去(started／queued)、或別台開了新回合,表單整張收掉;
   卡收掉時沒跟著送出去的自打文字搬進輸入框,接在草稿後面。
   題目、選項、預設、年份都由 runtime 的型錄決定,這裡只畫 chunk 帶來的、字串表查得到的。
   只在記憶體(重開 app 不還原:用戶可能已在別台回過);FORM 進 chattabs.js 的 TAB_KEYS,跟著分頁走。
   在 suggest.js 之後、chattabs.js 之前載入(TAB_KEYS 建表時 FORM 要已存在)。 */
let FORM = { pending: null, live: null, shown: false, inflight: null, shownAt: 0, undoable: null };
let formSeq = 0;
// 下面五個跟網頁工作頁同名同值(tests/check_web_desktop_parity.js 逐字比對原文)
const FORM_IDS = ["txf_backtest"];
const FORM_MAX_QUESTIONS = 5;
const FORM_MAX_OPTIONS = 7;
const FORM_MAX_SENTENCE_CHARS = 120;   // 只管模板句:zh 預設句 40、en 預設句 96、en 最長組合 97(Array.from 計),兩語共用
const FORM_OWN_MAX = 200;   // 卡內自打的字另計(清理後、Array.from 計);超過不截斷、不送
const FORM_NOTES = ["nodata", "nodata_signed_out"];

const formKey = (...parts) => ["form"].concat(parts).join(".");
const formHas = (k) => t(k) !== k;
const formRaw = (k) => (STRINGS[LANG] && STRINGS[LANG][k]) || STRINGS.en[k] || "";

/* 純函式(tests/check_shell_form.js 跑兩份測資:自己的與網頁 web/tests/form_vectors.json):chunk → 正規化的表單或 null。
   VM 送來的是不可信輸入:任何一項不合整張丟,不畫半張 */
function formPick(c) {
  if (!c || typeof c !== "object" || FORM_IDS.indexOf(c.id) < 0 || !Array.isArray(c.questions)) return null;
  if (c.questions.length < 1 || c.questions.length > FORM_MAX_QUESTIONS) return null;
  const out = [], seen = new Set();
  for (const q of c.questions) {
    if (!q || typeof q.key !== "string" || !/^[a-z_]{1,16}$/.test(q.key) || seen.has(q.key)) return null;
    seen.add(q.key);
    if (!formHas(formKey(c.id, "q", q.key))) return null;
    const o = q.options;
    if (!Array.isArray(o) || o.length < 1 || o.length > FORM_MAX_OPTIONS) return null;
    if (!o.every((x) => typeof x === "string" && formHas(formKey(c.id, q.key, x))) || o.indexOf(q.value) < 0) return null;
    const n = { key: q.key, options: o.slice(), value: q.value };
    if (q.note !== undefined) { if (FORM_NOTES.indexOf(q.note) < 0) return null; n.note = q.note; }
    if (q.years !== undefined) {
      if (!q.years || typeof q.years !== "object" || Array.isArray(q.years)) return null;
      n.years = {};
      for (const [k, y] of Object.entries(q.years)) { if (!Number.isInteger(y) || y < 1900 || y > 2100) return null; n.years[k] = y; }
    }
    out.push(n);
  }
  // 帶 {year} 的選項(全部可用資料)要每個商品都查得到年份,不然字會露出 {year}(同網頁 formPick)
  const prod = out.find((q) => q.key === "prod");
  for (const q of out) {
    if (!q.options.some((x) => formRaw(formKey(c.id, q.key, x)).indexOf("{year}") >= 0)) continue;
    if (!prod || !q.years || prod.options.some((p) => !q.years[p])) return null;
  }
  return { id: c.id, questions: out };
}
const formOptText = (id, key, opt, year) => t(formKey(id, key, opt), { year });
/* 純函式:state = { id, values: { prod, tf, per, st }, years } → 填進輸入框的那一句。代入字直接用選項字;
   en 把代入字首字母轉小寫(第一個字全大寫的 MA、TXF、1-min 不轉),策略類型前補冠詞(MA 開頭 an,其餘 a) */
function formSentence(s, lang) {
  const tl = (k, v) => { let x = (STRINGS[lang] && STRINGS[lang][k]) || STRINGS.en[k] || k; for (const n in v || {}) x = x.split("{" + n + "}").join(v[n]); return x; };
  const v = s.values, year = s.years ? s.years[v.prod] : "";
  const word = (key) => {
    const w = tl(formKey(s.id, key, v[key]), { year });
    if (lang !== "en") return w;
    const first = w.split(" ")[0];
    return first === first.toUpperCase() ? w : w.charAt(0).toLowerCase() + w.slice(1);
  };
  const st = word("st");
  return tl(formKey(s.id, v.st === "other" ? "sentence_other" : "sentence"), {
    code: String(v.prod).toUpperCase(), tf: word("tf"), per: word("per"),
    st: lang === "en" ? (st.startsWith("MA") ? "an " : "a ") + st : st,
  });
}

/* 純函式:卡內自打的字(不可信,權限同輸入框)。拿掉 Unicode Cc、Cf,只留換行;連續空行併成一行;頭尾空白去掉 */
const formClean = (x) => String(x == null ? "" : x).replace(/\r\n?/g, "\n").replace(/[\p{Cc}\p{Cf}]/gu, (c) => (c === "\n" ? c : "")).replace(/\n\s*\n/g, "\n").trim();
/* 純函式:模板句(sentence_other,句尾是冒號)接上自打的字。半形冒號後空一格(en),全形不空(zh) */
const formJoinOwn = (base, own) => (own ? base + (/:$/.test(base) ? " " : "") + own : base);

function formChunk(c) {
  if (c && c.session_id && c.session_id !== sessionId) return;
  FORM.pending = formPick(c);
}
/* app.js turnEndPost 叫(已在那個分頁的 withTab 裡、最後一次 paintAi 之後):ok 才畫。
   落點是這一輪最後一則還在 DOM 的回覆(旁白泡泡被拿掉後還留在 turnAiBubbles 裡),不是 chat-scroll——背景分頁回合結束時那是別條的 */
function formTurnEnd(ok) {
  const p = FORM.pending;
  FORM.pending = null;
  if (!ok || !p) return;
  const host = turnAiBubbles.filter((b) => b.parentNode).pop();
  if (!host) return;
  if (FORM.live) { formRescue(FORM.live, false); FORM.live.remove(); }
  const el = formBuild(p);
  host.appendChild(el);
  Object.assign(FORM, { live: el, shown: true, shownAt: performance.now() });   // 防誤觸從畫出來那一刻算,不掛動畫
  trackFeature("clarify_shown");
  srSay(t("form.say"));
}
function formBuild(p) {
  const n = ++formSeq;
  const mk = (tag, cls, key) => { const e = document.createElement(tag); if (cls) e.className = cls; if (key) { e.textContent = t(key); e.dataset.i18n = key; } return e; };
  const el = mk("div", "cform");
  el._form = { id: p.id, inputs: {}, years: null, yearEl: null, own: null, ownKey: null, err: null, errN: 0, errEl: null, slot: null };
  for (const q of p.questions) {
    const fs = mk("fieldset"), opts = mk("div", "cform-opts");
    fs.appendChild(mk("legend", "", formKey(p.id, "q", q.key)));
    const noteId = q.note ? "cform-" + n + "-" + q.key + "-note" : null;
    el._form.inputs[q.key] = [];
    if (q.years) el._form.years = q.years;
    for (const o of q.options) {
      const row = mk("label", "cform-opt"), r = mk("input"), k = formKey(p.id, q.key, o);
      r.type = "radio"; r.name = "cform-" + n + "-" + q.key; r.value = o; r.checked = o === q.value;
      if (noteId && /^m\d/.test(o)) r.setAttribute("aria-describedby", noteId);   // 只有分 K 要 Blave 資料
      const tx = formRaw(k).indexOf("{year}") >= 0 ? mk("span") : mk("span", "", k);
      if (!tx.dataset.i18n) el._form.yearEl = tx;
      r.addEventListener("change", () => { formYearPaint(el); formOwnPaint(el); });
      if (o === "other") {
        tx.id = "cform-" + n + "-" + q.key + "-other";
        // 滑鼠或觸控點這一列才直接進欄;方向鍵經過時焦點留在圓鈕(鍵盤選取的 click 事件 detail 是 0),Tab 才進欄
        row.addEventListener("click", (e) => { if (e && e.detail > 0) setTimeout(() => { if (!el._form.own.hidden) el._form.own.focus(); }, 0); });
      }
      row.append(r, tx); opts.appendChild(row);
      el._form.inputs[q.key].push(r);
    }
    fs.appendChild(opts);
    if (q.options.indexOf("other") >= 0) formOwnBuild(el, fs, n, q.key, mk);
    if (noteId) { const nt = mk("p", "cform-note", formKey("note", q.note)); nt.id = noteId; fs.appendChild(nt); }
    el.appendChild(fs);
  }
  const acts = mk("div", "cform-acts"), use = mk("button", "btn-fill cform-use", "form.use"), slot = mk("p", "cform-slot");
  use.type = "button"; el._form.use = use;
  use.addEventListener("click", () => formUse(el));
  slot.setAttribute("role", "status"); el._form.slot = slot;
  acts.append(use, slot); el.appendChild(acts);
  formYearPaint(el); formOwnPaint(el);
  return el;
}
/* 「其他，自己描述」底下的文字欄與錯誤行。只用 textContent／value,不拼 HTML */
function formOwnBuild(el, fs, n, key, mk) {
  const f = el._form, own = mk("textarea", "cform-own"), err = mk("p", "cform-err");
  own.rows = 2; own.hidden = true; own.dataset.i18nPh = "form.ph"; own.placeholder = t("form.ph");
  own.setAttribute("aria-labelledby", "cform-" + n + "-" + key + "-other");
  err.id = "cform-" + n + "-" + key + "-err"; err.hidden = true;
  let composing = false;   // 同輸入框的三道守衛(app.js #ta keydown):組字中、組字剛結束(Safari 先發 compositionend,那顆 Enter 帶 229)都不送
  own.addEventListener("compositionstart", () => { composing = true; });
  own.addEventListener("compositionend", () => { composing = false; });
  own.addEventListener("blur", () => { composing = false; });
  own.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !composing && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); formUse(el); }
  });
  own.addEventListener("input", () => { formOwnFit(own); if (f.err) formOwnCheck(el, false); });
  Object.assign(f, { own, ownKey: key, errEl: err });
  fs.append(own, err);
}
function formOwnFit(own) { own.style.height = "auto"; own.style.height = Math.min(148, own.scrollHeight + 2) + "px"; }
const formOwnOn = (el) => !!el._form.own && formVals(el)[el._form.ownKey] === "other";
// 選到「其他」才出現;換走時欄位收起、字留著(卡收掉時再搬進輸入框),錯誤一起清
function formOwnPaint(el) {
  const f = el._form;
  if (!f.own) return;
  f.own.hidden = !formOwnOn(el);
  if (f.own.hidden) formErr(el, null);
}
// strict:按了送出才算「空白」;打字途中只收回已經出現的錯誤
function formOwnCheck(el, strict) {
  if (!formOwnOn(el)) { formErr(el, null); return ""; }
  const own = formClean(el._form.own.value), n = Array.from(own).length;
  if (!n && strict) { formErr(el, "form.empty"); return null; }
  if (n > FORM_OWN_MAX) { formErr(el, "form.long", n); return null; }
  formErr(el, null);
  return own;
}
function formErr(el, key, n) {
  const f = el._form;
  if (!f.errEl) return;
  f.err = key || null; f.errN = n || 0;
  f.errEl.textContent = key ? t(key, { n: String(n || 0), max: String(FORM_OWN_MAX) }) : "";
  f.errEl.hidden = !key;
  if (key) { f.own.setAttribute("aria-invalid", "true"); f.own.setAttribute("aria-describedby", f.errEl.id); }
  else { f.own.removeAttribute("aria-invalid"); f.own.removeAttribute("aria-describedby"); }
}
function formSlot(el, key) { const s = el._form.slot; if (!s) return; s.textContent = key ? t(key) : ""; el._form.slotKey = key || null; }
function formVals(el) {
  const v = {};
  for (const [k, rs] of Object.entries(el._form.inputs)) { const r = rs.find((x) => x.checked); v[k] = r ? r.value : null; }
  return v;
}
// 「全部可用資料（{year} 起）」:年份跟著選中的商品換。換語言時 formRepaint 也走這裡(這一格不掛 data-i18n)
function formYearPaint(el) {
  const f = el._form;
  if (f.yearEl) f.yearEl.textContent = formOptText(f.id, "per", "all", f.years ? f.years[formVals(el).prod] : "");
}
// 換語言:帶年份的那一格、帶字數的錯誤句、狀態句重畫(其餘掛 data-i18n／data-i18n-ph 由 applyStatic 換)
function formRepaint() {
  document.querySelectorAll(".cform").forEach((el) => {
    if (!el._form) return;
    formYearPaint(el);
    if (el._form.err) formErr(el, el._form.err, el._form.errN);
    if (el._form.slotKey) formSlot(el, el._form.slotKey);
  });
}
const formText = (el) => formSentence({ id: el._form.id, values: formVals(el), years: el._form.years }, LANG);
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
  const base = formText(el);
  if (!base || Array.from(base).length > FORM_MAX_SENTENCE_CHARS) return;
  const own = formOwnCheck(el, true);
  if (own === null) { el._form.own.focus(); return; }
  if (running) { formSlot(el, "form.busy"); return; }   // 這條對話還在跑:不送,鈕旁邊講一句
  // 雲端視角被閘住(主機還沒開好、連不上):不送,講輸入框那句原因,不講「沒有送出去」(再按也一樣)
  if (typeof envInputGate === "function" && envInputGate()) { const k = $("ta").dataset.i18nPh; formSlot(el, k === "chat.ph.cloudGate" || k === "chat.ph.cloudUnreach" ? k : null); return; }
  const text = formJoinOwn(base, own), th = formThread(el), before = formLastIn(th), stops = typeof turnStopSeq === "number" ? turnStopSeq : 0;
  // 不經 sendDraft:輸入框的草稿不清、不合併。held:送不出去時句子不塞回輸入框(卡、選項、字都還在卡上)。
  // 結算(收掉、記 clarify_click)在回合真的送出去那一刻(formSettle)
  FORM.inflight = { msg: text, shown: FORM.shown, direct: true, own: !!own };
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
// 卡上現在會送出的那一句(自打的字空白或超長時仍照原字接,只拿來比對)
const formCardText = (el) => formJoinOwn(formText(el), formOwnOn(el) ? formClean(el._form.own.value) : "");
// 卡收掉時,沒跟著送出去的自打文字搬進輸入框、接在草稿後面(背景分頁放進那個分頁自己收著的草稿,同 stopRestore)
function formRescue(el, sentOwn) {
  const f = el._form;
  if (!f || !f.own || sentOwn) return;
  const own = formClean(f.own.value);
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
// 畫面外開跑的一輪(別台、手機):表單收掉,自打的字搬進輸入框。不記埋點(app.js turnFresh 叫)
function formDrop() {
  if (FORM.live) { formRescue(FORM.live, false); FORM.live.remove(); }
  Object.assign(FORM, { live: null, shown: false, inflight: null, undoable: null });
}

/* 送出的結算(同 suggest 的三段式):sendDraft 清空輸入框之前記快照(不動 DOM),回合真的送出去(app.js r.started／r.queued)才收掉並記。
   沒經過 sendDraft 的入口(重送、卡片)沒有快照:表單照收,不記。主鈕送出一律 clarify_click,自己描述也是;自打的字與長度不進任何事件 */
function formSnap(msg) { FORM.inflight = { msg, shown: FORM.shown }; }
// 是不是卡上那一句:先比送出當下記的(送出中改了字或選項也認得),比不到再比卡上現在組得出的句子
// (安裝失敗後重試那條,inflight 已被 unlock 清掉)。第二個參數 = 自打的字已經跟著送出去,不再搬進輸入框
function formSettle(msg) {
  const inf = FORM.inflight, live = FORM.live, shown = FORM.shown, sent = !!(inf && inf.direct && inf.msg === msg);
  const mine = !!live && (sent || formCardText(live) === msg);
  FORM.inflight = null;
  if (live) { formRescue(live, sent ? inf.own : mine && formOwnOn(live)); live.remove(); }
  Object.assign(FORM, { live: null, shown: false, undoable: mine ? msg : null });
  if (mine && shown) trackFeature("clarify_click");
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
