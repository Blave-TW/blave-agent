/* 金鑰(自帶資料來源,BYO Data):資料頁底下一區＋加金鑰框(設計 .claude/output/designer/data-keys-in-data-page-2026-12-04,
   字照 spec §6)。主行程那一半在 shell/datasrc.js。總開關(USER_DATA_ON)關著、資料頁不存在時,同一區畫在 設定 › 資料來源。
   - 清單只有名稱與欄位名:主行程從不把金鑰的值交回來,這裡也沒有地方顯示它。介面上看不到 DATA_X_Y。
   - 值只活在框的輸入框裡:按儲存時讀一次、經 IPC 送出,存好或框關掉就清掉,不進任何狀態、不印、不進 log。
   - 名稱來自 .env(agent 寫得到的檔)、策略檔與資料名:一律 textContent。
   - 框借資料頁的 480 殼(#udm;userdata.js 的 udModalShow／udModalClose／udModalHead／udFoot),五個入口同一個框:
     新增資料框〔金鑰〕、資料頁〔加金鑰〕〔修改〕、策略頁缺金鑰那一格、送上雲端缺金鑰那一行、收集腳本的卡／設定卡／詳情。
   用到 app.js 的 $ / t / LANG / confirmBox / srSay / trackEvent 與 userdata.js 的框——都在呼叫時才取,載入順序不拘。 */
const SRC = { items: [], missing: [], loaded: false, err: null, seq: 0 };
const SRC_NAME_MAX = 24, SRC_FIELD_MAX = 32, SRC_MAX_FIELDS = 8;
const SRC_ERR = { NAME_EMPTY: "src.errName", NAME_FORMAT: "src.errName", NAME_RESERVED: "src.errReserved", NAME_DUP: "src.errDup",
  FIELD_FORMAT: "src.errField", FIELD_RESERVED: "src.errFieldReserved", FIELD_DUP: "src.errFieldDup", BAD_VALUE: "src.errValue", BUSY: "src.errBusy" };
const srcMk = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const srcBtn = (cls, text, fn) => { const b = srcMk("button", cls, text); b.type = "button"; b.addEventListener("click", fn); return b; };
const srcUpper = (v, re, max) => String(v || "").toUpperCase().replace(re, "").slice(0, max);
const srcSep = () => (typeof LANG !== "undefined" && LANG === "zh" ? "、" : ", ");

/* ── 清單(資料頁金鑰區;總開關關著時畫在 #set-src)── */
async function srcLoad() {
  const seq = ++SRC.seq;
  let r = null; try { r = await window.blave.dataSrcList(); } catch (_) { r = null; }
  if (seq !== SRC.seq) return;
  SRC.items = r && r.ok && Array.isArray(r.sources) ? r.sources : []; SRC.missing = r && r.ok && Array.isArray(r.missing) ? r.missing : [];
  if (!(r && r.ok)) SRC.err = "src.errLoad"; else if (SRC.err === "src.errLoad") SRC.err = null;   // 讀不到 .env:區照出、帶一行錯誤句(不然整區藏起來,缺金鑰也看不到)
  SRC.loaded = true; srcPaint();
}
// 畫好的金鑰區原地換掉(資料頁那一區、設定那一頁);焦點原本在區裡的鈕上就交給同一列同一顆
function srcPaint() {
  // 總開關開著時設定那一類藏著:不往 #set-src 畫(畫了會有兩個 id="src-sec-t",資料頁那一區的 aria-labelledby 可能指到藏著的那個)
  const set = $("set-src"), inSet = !!set && !(typeof udOn === "function" && udOn());
  if (set && !inSet) set.querySelectorAll(".src-sec").forEach((x) => x.remove());
  document.querySelectorAll(".src-sec").forEach((old) => {
    const f = old.contains(document.activeElement) ? document.activeElement : null, key = f && f.dataset.k;
    const sec = srcSection(inSet && set.contains(old)); old.replaceWith(sec);
    if (key) { const b = [...sec.querySelectorAll("[data-k]")].find((x) => x.dataset.k === key); if (b) b.focus(); }
  });
  if (inSet && !set.querySelector(".src-sec")) set.appendChild(srcSection(true));
}
/* 區標題列「金鑰」(新增走新增資料框〔金鑰〕);列:缺金鑰的排最上面,其餘照名稱(主行程已排)。
   還沒讀完、或沒有金鑰也沒有缺的也沒有錯:沒有就整區藏起來(元素留著,srcPaint 才換得掉)。
   inSet = 設定 › 資料來源那一頁(總開關關著):那裡沒有〔新增資料〕,照舊畫〔新增金鑰〕、不藏 */
function srcSection(inSet) {
  const sec = srcMk("section", "src-sec"), head = srcMk("div", "src-sec-h"), h = srcMk("h6", "", t("ud.keys"));
  h.id = "src-sec-t"; sec.setAttribute("aria-labelledby", h.id); head.append(h);
  if (inSet) { const add = srcBtn("btn-quiet", t("src.add"), (e) => keyBoxOpen({ mode: "new", from: "page" }, e.currentTarget)); add.dataset.k = "add"; add.setAttribute("aria-haspopup", "dialog"); head.append(add); }
  sec.appendChild(head);
  sec.hidden = !inSet && (!SRC.loaded || (!SRC.err && !SRC.missing.length && !SRC.items.length));
  if (!SRC.loaded) return sec;
  if (SRC.err) { const p = srcMk("p", "ud-err", t(SRC.err)); p.setAttribute("role", "alert"); sec.appendChild(p); }
  const rows = srcMk("div", "src-rows");
  SRC.missing.forEach((it) => rows.append(srcMissRow(it)));
  [...SRC.items].sort((a, b) => (a.name < b.name ? -1 : 1)).forEach((it) => {
    const row = srcMk("div", "src-row"), n = srcMk("div", "n"), used = it.usedBy && it.usedBy.length ? it.usedBy.join(srcSep()) : null;
    n.append(srcMk("b", "mono", it.name));
    const small = srcMk("small", "", used ? t("src.rowUsed", { names: used }) : t("src.rowNone")); small.title = small.textContent;
    n.append(small); row.append(n);
    const acts = srcMk("div", "acts"), ed = srcBtn("btn-quiet", t("src.edit"), (e) => keyBoxOpen({ mode: "edit", from: "edit", name: it.name, fields: it.fields }, e.currentTarget));
    const del = srcBtn("btn-quiet", t("src.del"), (e) => srcDelete(it, e.currentTarget));
    ed.dataset.k = "e:" + it.name; del.dataset.k = "d:" + it.name; ed.setAttribute("aria-label", t("src.edit") + " " + it.name); del.setAttribute("aria-label", t("src.del") + " " + it.name);
    acts.append(ed, del); row.append(acts); rows.append(row);
  });
  if (SRC.missing.length || SRC.items.length) sec.appendChild(rows);
  return sec;
}
/* 還沒有金鑰的那一列:小字「還沒有金鑰 · 用到它的：…」,狀態詞(第一個「 · 」之前)包 .st 升一階;動作只有〔加金鑰〕(名稱與欄名照程式鎖住) */
function srcMissRow(it) {
  const row = srcMk("div", "src-row"), n = srcMk("div", "n"); row.dataset.miss = it.name;
  n.append(srcMk("b", "mono", it.name));
  const text = t("src.rowMissing", { names: (it.usedBy || []).join(srcSep()) }), cut = text.indexOf(" · ");
  const small = srcMk("small"); small.title = text;
  if (cut > 0) small.append(srcMk("span", "st", text.slice(0, cut)), document.createTextNode(text.slice(cut))); else small.textContent = text;
  n.append(small); row.append(n);
  const acts = srcMk("div", "acts"), b = srcBtn("btn-quiet", t("src.addMissing"), (e) => keyBoxOpen({ mode: "fill", from: "miss", groups: [{ src: it.name, fields: srcFields(it.fields) }] }, e.currentTarget));
  b.dataset.k = "m:" + it.name; b.setAttribute("aria-label", t("src.addMissing") + " " + it.name);
  acts.append(b); row.append(acts);
  return row;
}
const srcFields = (f) => (Array.isArray(f) && f.length ? f.slice(0, SRC_MAX_FIELDS) : ["KEY"]);
// 存好／刪掉之後:清單重讀、策略頁那一格重讀、資料頁詳情(腳本的缺金鑰句)重讀
async function srcChanged() {
  SRC.err = null;
  await srcLoad();
  if (typeof rpSrcChanged === "function") await rpSrcChanged();
  if (typeof UD !== "undefined" && UD.open && UD.id && typeof udLoad === "function") { if (typeof udDirty === "function") udDirty(); await udLoad(); }
}

// 新增資料框第四格「金鑰」:框已經開著,UD.opener 仍是頁首〔新增資料〕(不走 keyBoxOpen,它會把 opener 換成框裡這顆)
function srcKeyNew() {
  const K = keyBoxInit({ mode: "new", from: "page", back: true });
  UD.m = { kind: "key", K }; keyBoxPaint($("udm"), K);
}

/* ── 入口:策略頁缺金鑰那一格、送上雲端缺金鑰那一行(names = 來源名)。欄名照程式碼(主行程 list 的 missing);
   開框的這一刻已經有了的來源不再要(別人剛加好,merge 也不該蓋掉它) ── */
async function srcFillOpen(names, from, opener, refocus) {
  let r = null; try { r = await window.blave.dataSrcList(); } catch (_) { r = null; }
  const have = r && r.ok && Array.isArray(r.sources) ? r.sources.map((s) => s.name) : [], miss = r && r.ok && Array.isArray(r.missing) ? r.missing : [];
  const groups = (names || []).filter((n) => typeof n === "string" && n && !have.includes(n)).slice(0, SRC_MAX_FIELDS)
    .map((n) => { const m = miss.find((x) => x.name === n); return { src: n, fields: srcFields(m && m.fields) }; });
  if (!groups.length) { srcChanged(); return; }
  keyBoxOpen({ mode: "fill", from, groups, refocus }, opener);
}
// 收集腳本詳情 kv「金鑰」那一列的〔修改〕:清單上有就是修改;不在了(被刪了)就照 job.json 的欄名補
async function srcEditOpen(src, fields, hosts, opener) {
  let r = null; try { r = await window.blave.dataSrcList(); } catch (_) { r = null; }
  const it = r && r.ok && Array.isArray(r.sources) ? r.sources.find((s) => s.name === src) : null;
  if (it) keyBoxOpen({ mode: "edit", from: "edit", name: it.name, fields: it.fields, hosts }, opener);
  else keyBoxOpen({ mode: "fill", from: "script", groups: [{ src, fields: srcFields(fields) }], hosts }, opener);
}

/* ── 加金鑰框(一個元件、五個入口;spec §3)──
   K = { mode: fill|new|edit, from(ud_key_saved 的 from), back?(從新增資料框進來,標題列有返回), groups?: [{ src, fields }](fill), name?, fields?(edit), hosts?: [host],
         saveKey?: 主鈕字(腳本模式「儲存並試跑」), onSaved?(): 存好之後接手(腳本模式在框裡再試跑,不關框), refocus?(): 開框的鈕不在了交給誰 }
   fill:名稱與欄名照程式鎖住、不顯示輸入框,只貼值。new:名稱＋一格金鑰,〔加一欄〕之後每列「欄名｜值｜✕」。edit:每欄「已儲存〔取代〕」。 */
function keyBoxOpen(K, opener) {
  keyBoxInit(K);
  UD.m = { kind: "key", K };
  udModalShow(opener);
  keyBoxPaint($("udm"), K);
}
function keyBoxInit(K) {
  K.err = null; K.busy = false; K.hosts = Array.isArray(K.hosts) ? K.hosts : [];
  if (K.mode === "new") { K.rows = [{ name: "KEY", stored: false }]; K.wide = false; K.nameV = ""; }
  if (K.mode === "edit") { K.orig = srcFields(K.fields); K.rows = K.orig.map((f) => ({ name: f, stored: true })); K.wide = K.rows.length > 1; }
  return K;
}
function keyBoxTitle(K) {
  if (K.mode === "new") return t("src.tNew");
  if (K.mode === "edit") return t("src.tEdit", { src: K.name });
  return K.groups.length > 1 ? t("src.tFillMany") : t("src.tFill", { src: K.groups[0] ? K.groups[0].src : "" });
}
function keyBoxPaint(box, K) {
  box.textContent = ""; K.box = box;
  box.appendChild(udModalHead(keyBoxTitle(K), K.back ? () => { if (K.busy) return; box.querySelectorAll(".src-value").forEach((v) => { v.value = ""; }); UD.m = { kind: "src" }; scSrcPaint(); } : null));
  const body = srcMk("div", "modal-body ud-mbody src-box");
  if (K.mode === "fill") {
    const many = K.groups.length > 1;
    K.groups.forEach((g) => {
      const grp = srcMk("div", "src-grp");   // 同一個來源的欄一組:組內 8、組間 16(視覺稽核 0171 P2)
      g.fields.forEach((f) => {
        // 標籤:只缺一把＝「金鑰」;多個來源＝來源名;一個來源要兩欄以上＝程式裡的欄名(唯一露出欄名的地方)
        const label = g.fields.length > 1 ? (many ? g.src + " " + f : f) : many ? g.src : t("src.keyL");
        const l = srcMk("label", "fld"); l.append(srcMk("span", "fld-l" + (label === t("src.keyL") ? "" : " mono"), label), srcValue(K, { src: g.src, name: f }));
        grp.appendChild(l);
      });
      body.appendChild(grp);
    });
  } else {
    if (K.mode === "new") {
      const l = srcMk("label", "fld"), name = srcMk("input", "f-input mono"); name.id = "src-name"; name.type = "text"; name.maxLength = SRC_NAME_MAX;
      name.autocomplete = "off"; name.spellcheck = false; name.placeholder = t("src.namePh"); name.value = K.nameV;
      name.addEventListener("input", () => { const v = srcUpper(name.value, /[^A-Z0-9]/g, SRC_NAME_MAX); if (v !== name.value) name.value = v; K.nameV = v; if (K.err && !K.err.gate) keyBoxErr(K, null); keyBoxGate(K); });
      l.append(srcMk("span", "fld-l", t("src.name")), name); body.appendChild(l);
    }
    const grp = srcMk("div", "fld src-keys"); grp.append(srcMk("span", "fld-l", t("src.keyL")));
    K.rows.forEach((r, i) => grp.appendChild(K.wide ? srcFieldRow(K, r, i) : srcValue(K, r)));
    body.appendChild(grp);
    if (K.rows.length < SRC_MAX_FIELDS) {
      const more = srcMk("div", "src-more");
      more.appendChild(srcBtn("btn-quiet", t("src.addField"), () => { srcKeep(K, () => { K.wide = true; K.rows.push({ name: "", stored: false }); }); const fs = box.querySelectorAll(".src-fname"); if (fs.length) fs[fs.length - 1].focus(); }));
      body.appendChild(more);
    }
  }
  const hint = srcMk("p", "src-hint", K.hosts.length ? t("src.sendTo", { host: K.hosts.join(srcSep()) }) : t("src.where")); hint.id = "src-hint";
  body.appendChild(hint);
  const err = srcMk("p", "ud-err"); err.id = "udm-errs"; err.setAttribute("role", "alert"); body.appendChild(err);
  box.appendChild(body);
  const save = srcBtn("btn-fill", t(K.saveKey || "src.save"), () => keyBoxSave(K, save)); save.id = "udm-save";
  box.appendChild(udFoot([srcBtn("btn-out", t("del.cancel"), udModalClose), save]));
  if (K.err) keyBoxErr(K, K.err);
  keyBoxGate(K);
  if (K.onPaint) K.onPaint(box);   // 呼叫端補框裡的東西(設定卡加金鑰那一步的〔刪除〕);每次重畫都會叫
  setTimeout(() => { const f = box.querySelector("#src-name, .src-value, .src-val .btn-quiet"); if (f && f.isConnected && !box.contains(document.activeElement)) f.focus(); }, 60);
}
// 值的輸入框(type=password、mono、右側〔顯示〕／〔隱藏〕);已儲存、沒按取代的欄位畫「已儲存〔取代〕」
function srcValue(K, r) {
  const wrap = srcMk("div", "src-val");
  if (r.stored && !r.replacing) {
    wrap.append(srcMk("span", "src-saved", t("src.saved")), srcBtn("btn-quiet", t("src.replace"), () => {
      srcKeep(K, () => { r.replacing = true; }); const i = K.rows.indexOf(r), el = K.box.querySelectorAll(".src-kv")[i]; const inp = el && el.querySelector(".src-value"); if (inp) inp.focus(); }));
  } else {
    const val = srcMk("input", "f-input mono src-value"); val.type = "password"; val.autocomplete = "off"; val.spellcheck = false; val.placeholder = t("src.value"); val.maxLength = 600;
    val.setAttribute("aria-describedby", "src-hint"); val._r = r;
    val.addEventListener("input", () => { if (K.err && !K.err.gate) keyBoxErr(K, null); keyBoxGate(K); });
    const tog = srcBtn("btn-quiet src-tog", t("src.show"), () => { const show = val.type === "password"; val.type = show ? "text" : "password"; tog.textContent = t(show ? "src.hide" : "src.show"); });
    wrap.append(val, tog);
  }
  wrap.classList.add("src-kv");
  return wrap;
}
// 〔加一欄〕之後的一列:欄名｜值｜✕(欄名只當 aria-label;只有一欄時不出 ✕)。已儲存的欄名改不了,畫成字不畫唯讀輸入框(視覺稽核 0171 P1)
function srcFieldRow(K, r, i) {
  const row = srcMk("div", "src-f2 src-kv");
  const fname = r.stored ? srcMk("span", "mono src-fname-t", r.name) : srcMk("input", "f-input mono src-fname");
  if (r.stored) fname.title = r.name;
  else {
    fname.type = "text"; fname.maxLength = SRC_FIELD_MAX; fname.autocomplete = "off"; fname.spellcheck = false;
    fname.value = r.name; fname.placeholder = t("src.fieldPh"); fname.setAttribute("aria-label", t("src.fieldName"));
    fname.addEventListener("input", () => { const v = srcUpper(fname.value, /[^A-Z0-9_]/g, SRC_FIELD_MAX); if (v !== fname.value) fname.value = v; r.name = v; if (K.err && !K.err.gate) keyBoxErr(K, null); keyBoxGate(K); });
  }
  const val = srcValue(K, r); val.classList.remove("src-kv");
  row.append(fname, val);
  if (K.rows.length > 1) { const rm = srcBtn("btn-quiet src-rm", "✕", () => srcKeep(K, () => { K.rows.splice(i, 1); })); rm.setAttribute("aria-label", t("src.rmField")); row.append(rm); }
  else row.append(srcMk("span"));
  return row;
}
/* 加一欄／拿掉一欄／按取代會重畫框:輸入框裡還沒送出的值原地搬過去(只在這個函式的區域變數裡待一下,不進 K) */
function srcKeep(K, change) {
  const keep = new Map(); K.box.querySelectorAll(".src-value").forEach((v) => { if (v.value && v._r) keep.set(v._r, v.value); v.value = ""; });
  change(); keyBoxPaint(K.box, K);
  K.box.querySelectorAll(".src-value").forEach((v) => { if (keep.has(v._r)) v.value = keep.get(v._r); });
  keep.clear(); keyBoxGate(K);
}
// e = { key, vars } 或 { text }(主鈕 title 那句,已經是字);gate = keyBoxGate 寫的,條件解除時由它收回
function keyBoxErr(K, e) {
  K.err = e; const p = K.box && K.box.querySelector("#udm-errs"); if (!p) return;
  p.textContent = ""; p.removeAttribute("title");
  if (!e) return;
  const msg = e.text || t(e.key, e.vars);
  p.textContent = msg;
  if (e.key === "src.errValue") p.title = t("src.errValueTip");
  srSay(msg);
}
function srcNameErr(v) {
  if (!v) return { key: "src.errName" };
  if (v.startsWith("DATA")) return { key: "src.errReserved" };
  if (SRC.items.some((x) => x.name === v)) return { key: "src.errDup", vars: { name: v } };
  return null;
}
// 值都填了才可按(aria-disabled ＋ title 講缺什麼);名稱與欄名不合法也不給按
function keyBoxGate(K) {
  const save = K.box && K.box.querySelector("#udm-save"); if (!save) return;
  const vals = [...K.box.querySelectorAll(".src-value")], fn = K.wide ? K.rows.map((r) => r.name) : [];   // 欄名格只在〔加一欄〕之後出;已儲存的畫成字,名字一樣從 rows 拿
  const nameE = K.mode === "new" ? srcNameErr(K.nameV) : null;
  const fieldsOk = fn.every((f) => /^[A-Z][A-Z0-9_]{0,31}$/.test(f)) && new Set(fn).size === fn.length;
  // 名稱撞名／DATA 開頭、欄名打錯或重複:原因寫進訊息槽(只看 title 看不到);還沒打字的空格子本身看得出來,不寫
  const typed = fn.filter(Boolean), fieldE = typed.some((f) => !/^[A-Z][A-Z0-9_]{0,31}$/.test(f)) || new Set(typed).size !== typed.length ? { key: "src.errField" } : null;
  const shown = K.busy ? null : (K.nameV && nameE) || fieldE;
  if (shown && (!K.err || K.err.gate)) { if (!K.err || K.err.key !== shown.key || JSON.stringify(K.err.vars) !== JSON.stringify(shown.vars)) keyBoxErr(K, { ...shown, gate: true }); }
  else if (!shown && K.err && K.err.gate) keyBoxErr(K, null);
  const why = K.busy ? t("src.saving") : nameE ? t(nameE.key, nameE.vars) : !fieldsOk ? t("src.errField") : vals.some((v) => !v.value.trim()) || (K.mode === "edit" && !vals.length && K.rows.every((r) => r.stored)) ? t("sc.err.keys") : "";
  if (why) { save.setAttribute("aria-disabled", "true"); save.title = why; } else { save.removeAttribute("aria-disabled"); save.removeAttribute("title"); }
}
// 送給主行程的形狀:fill = 每個來源一筆 merge(已存的其他欄位照留);new = 新建;edit = 照列(值 null = 留著已存的)＋drop = 框裡按 ✕ 拿掉的已存欄位(框開著時別處加的照留)
function keyBoxInputs(K) {
  const vals = [...K.box.querySelectorAll(".src-value")];
  if (K.mode === "fill") return K.groups.map((g) => ({ name: g.src, merge: true, fields: vals.filter((v) => v._r.src === g.src).map((v) => ({ name: v._r.name, value: v.value.trim() })) }));
  const valOf = (r) => { const v = vals.find((x) => x._r === r); return v ? v.value.trim() : null; };
  const one = { name: K.mode === "new" ? K.nameV : K.name, isNew: K.mode === "new", fields: K.rows.map((r) => ({ name: r.name, value: valOf(r) })) };
  if (K.mode === "edit") one.drop = (K.orig || []).filter((f) => !K.rows.some((r) => r.name === f));
  return [one];
}
async function keyBoxSave(K, btn) {
  if (K.busy) return;
  if (btn.getAttribute("aria-disabled") === "true") { if (btn.title) keyBoxErr(K, { text: btn.title, gate: true }); return; }   // 失效鈕按下去要講原因(States › Disabled ②)
  K.busy = true;   // 這顆鈕的在途旗標:按了、還在存,鈕才寫「儲存中…」
  btn.textContent = t("src.saving"); keyBoxGate(K);
  const inputs = keyBoxInputs(K);
  let r = null;
  try { r = inputs.length > 1 ? await window.blave.dataSrcSaveMany(inputs) : await window.blave.dataSrcSave(inputs[0]); } catch (_) { r = null; }
  inputs.forEach((x) => x.fields.forEach((f) => { f.value = null; }));
  K.busy = false;
  // 等的時候框關掉或換成別的了(✕ 後重開):不關現在這個框、不寫它的錯誤槽與主鈕;存好了照記、清單照重讀
  if (!(UD.m && UD.m.K === K)) { if (r && r.ok) { trackEvent("ud_key_saved", { from: K.from }); srcChanged(); } return; }
  if (!r || !r.ok) {
    if (btn.isConnected) btn.textContent = t(K.saveKey || "src.save");
    const code = r && r.error;
    keyBoxErr(K, { key: SRC_ERR[code] || "src.errSave", vars: { name: (r && r.name) || inputs[0].name, field: (r && (r.field || r.name)) || "" } });
    keyBoxGate(K);
    return;
  }
  K.box.querySelectorAll(".src-value").forEach((v) => { v.value = ""; });   // 值不留在畫面上
  trackEvent("ud_key_saved", { from: K.from });
  srSay(t("src.saved"));
  if (K.onSaved) { K.onSaved(); return; }   // 腳本模式:不關框,框裡再試跑
  const opener = UD.opener;
  udModalClose();
  await srcChanged();
  // 焦點回開框的那顆鈕;那顆鈕不在了(缺金鑰列變回一般列、策略頁那格消失)就交給該頁標題
  if (!(opener && opener.isConnected && opener.offsetParent)) { const h = K.refocus ? K.refocus() : document.querySelector("#ud .main-head-name") || $("set-title"); if (h && h.offsetParent) h.focus(); }
}

/* ── 刪除(收集腳本用到它不擋;只有正在下單、有金額的策略擋)── */
async function srcDelete(it, opener) {
  let by = []; try { by = await window.blave.dataSrcBlockers(it.name); } catch (_) { by = []; }
  if (Array.isArray(by) && by.length) return srcBlocked(it, by, opener);
  const lines = [t("src.delBody1", { source: it.name })];
  if (it.usedBy && it.usedBy.length) lines.push(t("src.delBody2", { names: it.usedBy.join(srcSep()) }));
  confirmBox({ title: t("src.delTitle", { source: it.name }), lines, ok: t("src.del"), opener, onOk: async () => {
    let r = null; try { r = await window.blave.dataSrcRemove(it.name); } catch (_) { r = null; }
    if (r && !r.ok && r.error === "IN_USE") { srcBlocked(it, r.names || [], opener); return; }   // 按下去之前的那一刻開始下單了
    if (r && !r.ok && r.error === "CONFIG_UNREADABLE") { srcBlockedText(it, t("src.delCfgUnread"), opener); return; }   // 下單中但讀不到金額設定:分不出有沒有在用
    if (r && r.ok) { await srcChanged(); srcFocusAfterDel(); return; }
    SRC.err = r && r.error === "BUSY" ? "src.errBusy" : "src.errSave"; srcPaint();
  } });
}
// 刪掉之後焦點:區裡第一顆鈕(設定那頁就是〔新增金鑰〕)→ 頁首〔新增資料〕→ 頁首標題(最後一把刪掉、整區藏起來時)
function srcFocusAfterDel() {
  const f = [".src-sec [data-k]", "#ud .main-head .act .btn-out", "#ud .main-head-name"].map((s) => document.querySelector(s)).find((x) => x && x.offsetParent);
  if (f) f.focus();
}
// 正在下單的策略用到它:同一個框,只有一顆「知道了」。第一句粗體由程式包(字串裡不放標籤)
function srcBlocked(it, names, opener) { srcBlockedText(it, t("src.delBlocked", { name: names.join(srcSep()), source: it.name }), opener); }
function srcBlockedText(it, text, opener) {
  const cut = text.search(/[。.]/) + 1;
  const v = srcMk("div", "verdict"), body = srcMk("div");
  body.append(srcMk("b", "", cut > 0 ? text.slice(0, cut) : ""), document.createTextNode(cut > 0 ? text.slice(cut) : text));
  v.append(srcMk("span", "fault-mark"), body);
  confirmBox({ title: t("src.delTitle", { source: it.name }), lines: [], extra: v, ok: t("src.gotIt"), opener, onOk: () => {} });
  $("del-cancel").hidden = true; $("del-ok").focus();
  srcRestoreBox(() => { $("del-cancel").hidden = false; });
}
// 確認框是共用的:我們動過的地方在它關掉時還原(Esc / ✕ / 點框外都不經過 onOk,所以看 hidden 屬性)
function srcRestoreBox(undo) {
  const sc = $("del-scrim"), mo = new MutationObserver(() => { if (sc.hidden) { mo.disconnect(); undo(); } });
  mo.observe(sc, { attributes: true, attributeFilter: ["hidden"] });
}
