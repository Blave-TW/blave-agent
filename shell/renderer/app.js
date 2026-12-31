/* v1 骨架:偵測 → 三態渲染 → 連結 → 進工作頁。引擎接線是第 4 步。 */
const $ = (id) => document.getElementById(id);

function row({ name, st, stClass, action, cur, kind, sub }) {
  const div = document.createElement("div");
  if (kind) div.dataset.kind = kind;
  div.className = "cn-row" + (stClass === "" ? " off" : "") + (cur ? " is-cur" : "");
  // 列尾只放一樣:有「登入」鈕的列不再並排「尚未登入」(同一件事講兩次)——那種列不給 st,這一格就不畫
  const stSpan = !st ? "" : stClass === "on"
    ? `<span class="cn-st on"><span class="dot"></span>${st}</span>`
    : `<span class="cn-st${stClass ? " " + stClass : ""}">${st}</span>`;
  div.innerHTML = `<span class="n">${name}</span>${stSpan}`;
  // 名字底下那一行(連結畫面登入的等待／失敗句):DOM 組,錯誤句裡有 <code>
  if (sub) { const s = document.createElement("small"); s.className = "msg"; s.append(sub); div.firstChild.appendChild(s); }
  // 目前用的那一列:純加粗 + aria-current(canon › Interaction states › Active,
  // 沿用 Dropdown menu Selected 的先例)。原本掛一顆有框的灰徽章,既不是 canon
  // 的 status badge 也不是 mini tag,而且佔在兄弟列按鈕的同一個槽,讀起來像一顆
  // 壞掉的按鈕。
  if (cur) {
    div.setAttribute("aria-current", "true");
    // 按鈕那一格放一行純文字(不是徽章、沒有框):不然「目前用哪個」只剩名字加粗,看不出來
    const c = document.createElement("span"); c.className = "cn-cur"; c.textContent = t("cn.current");
    div.appendChild(c);
  }
  if (action) div.appendChild(action);
  return div;
}
function btn(cls, text, onClick) {
  const b = document.createElement("button");
  b.className = cls; b.type = "button"; b.textContent = text;
  b.addEventListener("click", onClick);
  return b;
}

/* 焦點跟著「當下真的能用的那條」走,不是固定給 Blave。
   偵測到已登入的本機 agent 時,填色鈕給它、Blave 退成描邊:那條已經可用、零成本、
   而且我們不收 AI 費用;Blave 那條要 OAuth 還要綁卡。把填色永遠釘在 Blave 上,
   讀起來就是「在推自己的付費線」,跟「兩條產品線並行」的定位相反。
   什麼都沒偵測到時 Blave 拿回填色 —— 那時它是唯一走得通的路。 */
let localReady = false;

/* 偵測中的佔位:畫**同樣的兩列**,只把狀態換成「偵測中…」。
   原本是把整個列表換成一行字,卡片會先縮成一行再彈回來——按「重新偵測」時那個
   高度彈跳很吵,而且第一次開啟也會閃一下。列數固定,就沒有 reflow。 */
function detectingRows() {
  const rows = $("agent-rows"); rows.innerHTML = "";
  [["claude", "Claude Code"], ["codex", "Codex"]].forEach(([kind, name]) => {
    rows.appendChild(row({ name, kind, st: t("cn.detecting"), stClass: "" }));
  });
  // API 金鑰那一列不偵測(「重新偵測」只管兩個 CLI):照上一次知道的畫
  const ak = typeof akConnRow === "function" ? akConnRow() : null; if (ak) rows.appendChild(ak);
  MDL.busy = true; mdlPaint();
}

let lastDetect = null;   // 換語言重畫列用,不重跑偵測
// Codex 引擎隨包(main.js codexPkg):snap = 主行程那份快照(還沒拉到是 null);redetect = 下載完成那一刻正在偵測或等登入,下一次重畫時補偵測;auto／done = 按下載的那個表面、下載完成等接登入(codexAutoLogin)
const PKG = { snap: null, redetect: false, auto: null, done: false };
let detectAt = 0;        // 回到前景重偵測的限頻用
const ROWMSG = { claude: null, codex: null };   // 連結畫面各列名字底下那一句:null | "opened" | "failed"(rowMsg)
/* quiet = 回前景那一次:列照上一次的畫、鈕留著,結果回來才重畫。先清列的話,把視窗叫回前景的那一下會點在「偵測中…」上
   (0.1.41 Windows〔再試一次〕點三下才動、Mac 第一下〔連結〕被吃);途中按下去的〔連結〕／〔再試一次〕照常走,
   主行程那邊同時進來的偵測共用同一輪(main.js detectAgents)。
   detectP = 在飛的那一次:這時要「某件事之後」的結果(引擎裝好、登入完)不能直接叫 detect(),會共用到那件事之前起跑的一輪,
   要嘛記 PKG.redetect 等收尾補,要嘛 detectFresh() 等它跑完再起新的 */
let detectP = null;
function detect(quiet) {
  const p = detectRun(quiet === true).finally(() => {   // 〔重新偵測〕直接掛在 click 上,收到的是 Event
    if (detectP !== p) return;
    detectP = null;
    // Codex 引擎在偵測途中或登入途中裝好了:那一次的結果是裝好之前的,補偵測一次。放在這裡不放 paintRows:
    // 偵測途中換語言、主行程推快照也會重畫列,在那裡用掉旗標會補到還在飛的舊那一輪
    if (PKG.redetect && !loginPending) { PKG.redetect = false; detect(); }
  });
  detectP = p;
  return p;
}
async function detectFresh() {
  while (detectP) await detectP;
  return detect();
}
async function detectRun(quiet) {
  detectAt = Date.now();
  if (!quiet && !$("view-connect").hidden) trackFeature("cn_shown");   // 連結畫面的曝光:帶出這個畫面的四處都緊接著 detect();外殼每日去重
  if (!quiet) { detectingRows(); if (!oauthPending) setHint(null); }   // 等 Blave 登入中:「已在瀏覽器開啟」那句還在講現在的事
  let d = null;
  try { d = await window.blave.detectAgents(); } catch (_) { d = null; }
  // 回前景那一次:提示句等結果回來才清(一回前景就抹掉,新的答案卻還沒到);途中又開始等登入就留著那一句
  if (quiet && !loginPending && !oauthPending) setHint(null);
  // 整份列重建會把鍵盤焦點清掉:記下焦點在哪一列的鈕、畫完還回去(同 codexPkgOnState)
  const box = $("agent-rows"), a = document.activeElement, fk = quiet && box && a && box.contains(a) ? (a.closest("[data-kind]") || {}).dataset : null;
  if (d) {
    lastDetect = d;
    if (typeof akSetInfo === "function") akSetInfo(lastDetect.apikey);   // 存了哪一家 + 上架清單(主行程從不給金鑰值)
  } else {
    // IPC 本身 reject(主行程的總上限之外):照主行程超時那份形狀畫「沒有回應」,不然列永遠是「偵測中…」、鈕全鎖。
    // apikey 照上一次知道的帶著:paintRows 靠它算 localReady,缺了會把存了金鑰的人畫成沒有本機可用
    const hung = { installed: true, loggedIn: false, path: null, authOutside: false };
    lastDetect = { claude: { ...hung, why: "claude_timeout", authMethod: null, email: null, how: null }, codex: { ...hung, why: "codex_timeout", via: null },
      apikey: (typeof AK === "object" && AK.info) || null };
  }
  paintRows(lastDetect);
  if (fk && fk.kind) { const b = box.querySelector('[data-kind="' + fk.kind + '"] button'); if (b && !b.disabled) b.focus(); }
  if (PKG.auto) codexAutoLogin();
  // 連結畫面上本機兩個都不能用:是狀態不是失敗,但「沒連上任何 AI 的安裝」只有這裡答得出為什麼
  if (!$("view-connect").hidden && !localReady) trackEvent("connect_failed", { kind: "no_local" });
  // 同一個畫面:每個不能用的 CLI 各一則「為什麼」(值由主行程 detectWhy 判;外殼每日同值只送一次)
  // cantrun 還不在 api 的白名單(送了會整則被丟):先照 canon 舊語意記成 nonzero(「非 0 結束含執行失敗」),api 收了再拆
  // codex_none 是隨包還沒抓,正常狀態:每個還沒連 Codex 的人每次開這個畫面都會有,只留機器不支援隨包的那些
  if (!$("view-connect").hidden) ["claude", "codex"].forEach((k) => { if (lastDetect[k] && lastDetect[k].why && (lastDetect[k].why !== "codex_none" || (PKG.snap && PKG.snap.unsupported))) trackEvent("detect_fail", { why: lastDetect[k].why.replace(/_cantrun$/, "_nonzero") }); });
}
/* 從瀏覽器、終端機或 ChatGPT app 登入完切回來,不必再按「重新偵測」。連結畫面或設定 › 模型接入開著、而且本機有一個
   不能用的時候;或工作頁有一張現在這條的登入失效卡(卡上的退路句寫「回到這裡」)。一次偵測要開到四個子行程,15 秒內不重來;
   等登入中不碰(那一列由 localLogin 收尾)。失效卡不看 mdlNeedsRedetect:回合結束那次偵測不寫 lastDetect,它可能還說已登入 */
const REDETECT_GAP_MS = 15000;
function focusRedetect() {
  if (loginPending || MDL.busy || Date.now() - detectAt < REDETECT_GAP_MS) return false;
  if (PKG.snap && PKG.snap.phase !== "idle") return false;   // Codex 引擎下載中:裝好那一刻自己會重偵測

  const onModel = !$("set-scrim").hidden && !$("set-model").hidden;
  const shown = !$("view-connect").hidden || onModel || laiOn();   // laiOn:額度用完卡片開的 modal:裝完回來不用按重新偵測
  const onRows = shown && !!lastDetect && ["claude", "codex"].some((k) => { const x = lastDetect[k] || {}; return !(x.installed && x.loggedIn); });
  if (!onRows && !localFaultsLive().length) return false;
  Promise.resolve(detect(true)).then(localFaultsRecheck); return true;
}
// 工作頁的本機登入失效卡(localLoginFlow 登記、登入好了就除名):只算還在畫面上、而且講的是現在這條的
const LOCAL_FAULTS = [];
function localFaultsLive() {
  for (let i = LOCAL_FAULTS.length - 1; i >= 0; i--) if (!LOCAL_FAULTS[i].card.el.isConnected) LOCAL_FAULTS.splice(i, 1);
  return LOCAL_FAULTS.filter((f) => f.kind === cur);
}
function localFaultsRecheck() {
  if (loginPending) return;   // 偵測途中他按了卡上的〔登入〕:那一輪由 localLoginFlow 收尾
  localFaultsLive().forEach((f) => { const x = (lastDetect && lastDetect[f.kind]) || {}; if (x.installed && x.loggedIn) f.done(); });
}
window.addEventListener("focus", focusRedetect);
/* Codex 引擎隨包:〔連結〕／〔再試一次〕不等回傳,進度與完成都看推過來的快照。裝好那一刻(非 idle → idle、沒有 fail)重偵測;
   正在偵測或等登入時先記著,paintRows 收尾時補(不讓旗標孤兒化)。完成判定不靠 codexPkgEnsure 的回傳:背景補抓也走這條 */
function codexPkgGo(reinstall, from) {
  PKG.auto = from || null; PKG.done = false;
  window.blave.codexPkgEnsure(reinstall ? { reinstall: true } : null).then((r) => { if (r && r.ok === false) { PKG.auto = null; if (typeof mktBack === "function") mktBack(); } }, () => { PKG.auto = null; if (typeof mktBack === "function") mktBack(); });
  if (from === "agent-rows" && typeof mktStart === "function") mktStart();   // 主要市場第二步:下載中可以先答(renderer/market.js)
}
/* 按〔連結〕或〔再試一次〕抓完 Codex 引擎,接著開登入,不用再按一次。from = 按的那個表面;背景補抓(codexKick)沒有 from,不接。
   只接偵測確定裝好、確定沒登入的:已登入、查不出來、跑不起來、表面已經關了,都停在列上,一次機會,不重試 */
function codexAutoLogin() {
  const x = lastDetect && lastDetect.codex;
  if (!PKG.done || !x || !x.installed) { if (PKG.done && PKG.auto === "agent-rows" && typeof mktBack === "function") mktBack(); return; }   // 裝好之前開跑的那次偵測:還不算(裝好了卻偵測不到:第二步回第一步)
  const box = $(PKG.auto);
  const open = PKG.auto === "agent-rows" ? !$("view-connect").hidden : PKG.auto === "lai-rows" ? laiOn() : !$("set-scrim").hidden && !$("set-model").hidden;
  PKG.auto = null; PKG.done = false;
  if (!open || loginPending || oauthPending || x.loggedIn || whyState(x)) { if (box && box.id === "agent-rows" && typeof mktBack === "function") mktBack(); return; }
  const b = box.querySelector('[data-kind="codex"] button');
  if (b && !b.disabled) localLogin("codex", b);
  else if (box && box.id === "agent-rows" && typeof mktBack === "function") mktBack();
}
function codexPkgOnState(snap) {
  const prev = PKG.snap;
  PKG.snap = snap && typeof snap === "object" ? snap : null;
  if (prev && prev.phase !== "idle" && PKG.snap && PKG.snap.phase === "idle" && !PKG.snap.fail) {
    PKG.done = !!PKG.auto;
    if (loginPending || MDL.busy || detectP) PKG.redetect = true; else detect();
    return;
  }
  if (PKG.snap && PKG.snap.fail) { if (PKG.auto === "agent-rows" && typeof mktBack === "function") mktBack(); PKG.auto = null; }
  if (!lastDetect || MDL.busy) return;
  // 進度一直推(主行程節流 250 ms):整份列重建會把鍵盤焦點清掉,記下焦點在哪一列的鈕、畫完還回去
  const box = $("agent-rows"), a = document.activeElement, fk = box && a && box.contains(a) ? (a.closest("[data-kind]") || {}).dataset : null;
  paintRows(lastDetect);
  if (fk && fk.kind) { const b = box.querySelector('[data-kind="' + fk.kind + '"] button'); if (b && !b.disabled) b.focus(); }
}
window.blave.onCodexPkgState(codexPkgOnState);
Promise.resolve().then(() => window.blave.codexPkgState()).then(codexPkgOnState, () => {});
// 不能用的原因(main.js detectWhy):跑不起來、沒有回應各是一種狀態,不是「沒登入」——按「連結」只會再撞一次,所以那一列不給鈕
const whyState = (x) => /_cantrun$/.test((x && x.why) || "") ? "st.cantRun" : /_timeout$/.test((x && x.why) || "") ? "st.noResp" : null;
// 登入狀態查不出來(登入檢查逾時):不是沒登入,也不擋路,真正的答案等第一則訊息。整次偵測超時沒有 path,連不上,仍是「沒有回應」
const authUnknown = (x) => !!x && !!x.installed && !x.loggedIn && !!x.path && /_timeout$/.test(x.why || "");
/* 換引擎途中(saveConnection 可能要再偵測)三個表面的鈕全鎖,按的那一列鈕內轉圈、字不換。狀態在 MDL 不在節點:下載進度每 250 ms 重畫,
   寫在節點上會被吃掉;只鎖一顆的話,按別的鈕換了引擎,等這邊回來又靜默換回去。data-cn-lock 存原字,還原用 */
function connectLock(kind) {
  MDL.connecting = kind;
  if (kind) return connectLockPaint();
  document.querySelectorAll("[data-cn-lock]").forEach((b) => { b.textContent = b.dataset.cnLock; delete b.dataset.cnLock; b.disabled = false; });
  document.querySelectorAll("[data-cn-lock-r]").forEach((r) => { delete r.dataset.cnLockR; r.disabled = false; });
  document.querySelectorAll("[data-cn-spin]").forEach((s) => s.remove());
}
function connectLockPaint() {
  [$("view-connect"), $("set-model"), $("lai-rows")].forEach((box) => {
    const a = document.activeElement;
    box.querySelectorAll("button:not(:disabled)").forEach((b) => { b.dataset.cnLock = b.textContent; b.disabled = true; });
    // 設定 › 模型接入的單選列:切換中整組鎖住(也擋住方向鍵連續切換);只鎖原本按得動的,解鎖時不會把停用的列打開
    box.querySelectorAll('input[type="radio"]:not(:disabled)').forEach((r) => { r.dataset.cnLockR = "1"; r.disabled = true; });
    // 單選列沒有「使用」鈕,右欄那顆是〔修改〕等另一件事:轉圈畫在要換過去那一列的名稱後面,不掛在任何鈕上
    if (box.id === "set-model") {
      const n = box.querySelector('.mdl-row[data-kind="' + MDL.connecting + '"] .n');
      if (n && !n.querySelector(".spin16")) { const sp = document.createElement("span"); sp.className = "spin16"; sp.dataset.cnSpin = "1"; sp.setAttribute("aria-hidden", "true"); n.appendChild(sp); }
    } else {
      const on = box.querySelector('[data-kind="' + MDL.connecting + '"] button[data-cn-lock]');
      if (on && !on.querySelector(".spin16")) { const sp = document.createElement("span"); sp.className = "spin16"; on.prepend(sp, " "); }
    }
    if (a && a.disabled && box.contains(a)) { box.tabIndex = -1; box.focus(); }   // 焦點掉到 body 的話 Esc 關不掉設定
  });
}
function paintRows(d) {
  const rows = $("agent-rows"); rows.innerHTML = "";
  // 存過一把驗過的金鑰也算「現在就走得通」(mockup A1′):Blave 那顆退成描邊
  localReady = !!((d.claude.installed && d.claude.loggedIn) || (d.codex.installed && d.codex.loggedIn) || (d.apikey && d.apikey.saved));
  // 本機兩顆「連結」一律描邊:填色只給其中一顆,兩顆讀起來像不一樣的東西(Wei 兩次點名)。
  // 唯一的填色留給「登入 Blave」——而且只在沒有任何本機 agent 可用時(paintBlaveBtn)。
  const localBtnCls = () => "btn-out";
  paintBlaveBtn();

  // 每一列:已登入 / 裝了沒登入(〔連結〕= 先登入、成功直接連上;方案 B)/ 跑不起來 / 沒有回應 / 沒裝
  [["claude", "Claude Code"], ["codex", "Codex"]].forEach(([kind, name]) => {
    const x = d[kind] || {};
    const pk = kind === "codex" ? codexPkgRow(PKG.snap, x) : null;
    if (pk) {
      rows.appendChild(row({ name, kind, st: pk.st ? t(pk.st.key, pk.st.vars) : null, stClass: pk.off ? "" : undefined, sub: pk.desc ? t(pk.desc.key, pk.desc.vars) : null,
        action: pk.act ? btn("btn-out", t(pk.act), () => codexPkgGo(pk.reinstall, "agent-rows")) : null }));
    } else if (x.installed && x.loggedIn) {
      ROWMSG[kind] = null;
      rows.appendChild(row({ name, kind, st: t("st.signedIn"), stClass: "on", cur: cur === kind,
        action: cur === kind ? null : btn(localBtnCls(), t("cn.connect"), () => connect(kind, x)) }));
    } else if (authUnknown(x)) {
      rows.appendChild(row({ name, kind, sub: cur === kind ? null : t("row.authUnknown"), cur: cur === kind,
        action: cur === kind ? null : btn(localBtnCls(), t("cn.connect"), () => connect(kind, x)) }));
    } else if (x.installed && whyState(x)) {
      // 跑不起來:剛才指他去跑的就是這一顆,「怎麼修」要寫在列上;沒有回應是暫態,重新偵測就是下一步
      rows.appendChild(row({ name, kind, st: t(whyState(x)), stClass: "", sub: kind === "claude" && whyState(x) === "st.cantRun" ? t("row.reinstall", { name }) : null }));
    } else if (x.installed) {
      const waiting = loginPending === kind, msg = ROWMSG[kind];
      const label = waiting ? "login.cancel" : msg === "failed" ? "login.retry" : "cn.connect";
      rows.appendChild(row({ name, kind, sub: msg ? rowMsg(kind, msg) : x.authOutside ? t("row.keyOff", rowVars(kind, name)) : null,
        action: btn("btn-out", t(label), waiting ? () => window.blave.cancelAgentLogin() : (e) => localLogin(kind, e.currentTarget)) }));
    } else {
      // 沒裝:狀態字旁一顆〔安裝〕外開安裝頁(mockup 01)。Codex 是隨包下載、沒有外部安裝頁(codexPkgRow 接手),只有 LAI_INSTALL 有頁的才給
      const url = LAI_INSTALL[kind];
      rows.appendChild(row({ name, kind, st: t("st.notFound"), stClass: "", action: url ? btn("btn-quiet", t("cn.install"), () => { trackFeature("cn_install"); window.blave.openExternal(url); }) : null }));
    }
  });
  const ak = typeof akConnRow === "function" ? akConnRow() : null; if (ak) rows.appendChild(ak);
  // 等登入中:只有「取消等待」那一顆能按
  if (loginPending) rows.querySelectorAll("button").forEach((x) => { if (!x.closest('[data-kind="' + loginPending + '"]')) x.disabled = true; });
  MDL.busy = false; mdlPaint();
  if (MDL.connecting) connectLockPaint();
  if (typeof mktPaint === "function") mktPaint();   // 第二步卡頂那一行跟著列上的狀態(等登入、下載進度)
}
/* 連結畫面那一列名字底下的訊息(方案 B,原本在卡底的 #cn-hint):等瀏覽器 / 登入沒完成。失敗的退路看是哪一家——
   claude 寫出終端機指令;Codex 只跑隨包那顆,不在 PATH 上,`codex login` 是死路,只講〔登入〕會開瀏覽器 */
function rowMsg(kind, msg) {
  const f = document.createDocumentFragment();
  if (msg === "opened") { f.append(t("row.opened")); return f; }
  const e = document.createElement("span"); e.className = "e"; e.textContent = t("row.failed");
  f.append(e, LANG === "zh" ? "" : " ", cmdLine(kind)); return f;
}
const rowMsgText = (kind, msg) => rowMsg(kind, msg).textContent;
// 列內那一句的佔位:{name} 是那一列,{acct} 是那家 CLI 登入用的帳號
const rowVars = (kind, name) => ({ name, acct: kind === "codex" ? "ChatGPT" : "Claude" });
// 失敗的退路,三個表面(連結畫面那一列、設定 › 模型接入、工作頁失效卡)同一句;{cmd} 包成 <code>,用 DOM 組(不用 innerHTML)
function cmdLine(kind) {
  const f = document.createDocumentFragment();
  if (kind === "codex") { f.append(t("row.orBrowser")); return f; }
  const parts = t("row.orCmd", { cmd: "\u0000" }).split("\u0000");
  const c = document.createElement("code"); c.textContent = LOGIN_CMD[kind];
  f.append(parts[0] || "", c, parts[1] || ""); return f;
}

/* 連結畫面的 #cn-hint 與設定 › 模型接入 是兩個地方、同一句話:狀態記在這裡,兩邊各畫各的。
   h = null 或 { text, cmd?(kind:失敗時附上終端機指令) }。 */
let HINT = null;
/* 所有登入都走這裡:換 token 前手機對話是開著的(main.js startOAuth 照登出關掉了),登入完成那一刻講一句,不然他拿起手機才發現連不上。
   那一刻還不知道新帳號有沒有方案(登入前讀到的是上一個帳號的),所以只講開關在哪,不叫人去打開:沒方案的人打不開 */
async function oauthStart(lang, intent) {
  oauthFrom = cur;
  const r = await window.blave.startOAuth(lang, intent);
  if (typeof frAuthNew === "function") frAuthNew();   // 換了 token:首開的付款意圖作廢(可能換了帳號;renderer/firstrun.js)
  if (r && r.phoneOff) { r.phoneOff = "ph.offRelogin"; setHint({ text: t(r.phoneOff) }); }
  return r;
}
function setHint(h) {
  HINT = h || null;
  const n = $("cn-hint"); n.textContent = ""; n.hidden = !HINT;
  hintFill(n);
  // 另外兩個表面各自重畫(兩支都會自己判斷那一塊在不在);帳號與方案那一格(#acct-hint)只由 planPaint 寫,不讓兩個人碰同一個節點
  mdlPaint();
  acctPaintAcct();
  if (HINT) srSay(HINT.text);
}
// 共用那一則填進節點(三個表面同一套接字):退路那一句前面英文補一個空格,中文句尾是全形標點、不補
function hintFill(n) {
  if (!HINT) return;
  n.append(HINT.text + (HINT.cmd && LANG !== "zh" ? " " : ""));
  if (HINT.cmd) n.append(cmdLine(HINT.cmd));
}

/* 替用戶跑 CLI 的登入指令(開瀏覽器),跑完重新偵測。兩個入口:
   - 連結畫面那一列的〔連結〕(方案 B):等待與失敗句寫在那一列,登入成功直接連上、進工作頁;
   - 設定 › 模型接入的〔登入〕:照舊寫共用訊息格(setHint),成功停在那一頁。
   失敗的退路(rowMsg / cmdLine):claude 寫出終端機指令;Codex 只講〔登入〕會開瀏覽器。 */
const LOGIN_CMD = { claude: "claude auth login" };
// 「已在瀏覽器開啟」要等子行程活過 1 秒才講:跑不起來(127、ENOENT)的會在那之前就結束,不能說一件沒發生的事。
// 1 秒從主行程 spawn 那一刻(agent-login-spawned)起算:spawn 前要先跑一兩秒偵測,從按下去算會提早講
const LOGIN_OPENED_MS = 1000;
let loginSpawned = null;
window.blave.onAgentLoginSpawned(() => { if (loginSpawned) loginSpawned(); });
async function agentLoginRun(kind, onOpened) {
  const spawned = new Promise((res) => { loginSpawned = res; });
  const p = window.blave.agentLogin(kind);
  const opened = spawned.then(() => new Promise((res) => setTimeout(res, LOGIN_OPENED_MS, null)));
  const early = await Promise.race([p, opened]);
  loginSpawned = null;
  if (early === null && loginPending === kind) onOpened();
  return p;
}
async function localLogin(kind, b) {
  if (loginPending) return;   // 等 Blave 登入時照樣能按:那次登入不取消,回來時由 blaveMoved 決定換不換
  const from = cur;
  const name = kind === "codex" ? "Codex" : "Claude Code";
  // 從哪一個表面按的(連結畫面 / 設定 › 模型接入 / 額度用完卡片開的 modal):鎖鈕與事後放焦點都回同一個表面。
  // modal 那一列跟連結畫面一樣:字寫在列上(LAI.msg)、成功直接換過去
  const inLai = !!b.closest("#lai-rows"), inRow = !inLai && !b.closest("#set-model");
  const host = () => $(inLai ? "lai-rows" : inRow ? "agent-rows" : "set-model");
  loginPending = kind;
  if (inRow) { ROWMSG[kind] = null; if (!oauthPending) setHint(null); paintRows(lastDetect); if (typeof mktStart === "function") mktStart(); }
  else if (inLai) { LAI.msg[kind] = null; LAI.login = kind; laiPaint(); }
  else {
    // 等的那一顆變「取消等待」(不是變灰),其他登入鈕鎖住
    b.textContent = t("login.cancel");
    const cancel = () => window.blave.cancelAgentLogin();
    b.addEventListener("click", cancel);
    const box = host();
    if (box) box.querySelectorAll("button").forEach((x) => { if (x !== b) x.disabled = true; });
  }
  let r;
  try {
    r = await agentLoginRun(kind, () => {
      if (inLai) { LAI.msg[kind] = "opened"; laiPaint(); return srSay(t("row.opened")); }
      if (!inRow) return setHint({ text: t("login.opened", { name }) });
      ROWMSG[kind] = "opened"; paintRows(lastDetect); srSay(t("row.opened"));
    });
  } catch (_) {
    // 主行程 agentLogin 遇例外是 rethrow:當成沒登入成功,照常走下面的收尾(detect() 重畫三個表面、鈕放開)
    r = { ok: false, cancelled: false, busy: false, cantRun: false };
  }
  loginPending = null;
  if (!r.ok && !r.cancelled && !r.busy) trackEvent("connect_failed", { kind: kind === "codex" ? "codex_login" : "claude_login" });
  if (inRow) ROWMSG[kind] = null;
  if (inLai) { LAI.msg[kind] = null; LAI.login = null; }
  await detectFresh();   // 登入前起跑的那一輪(回前景)還在飛的話,不拿它的結果
  const x = (lastDetect && lastDetect[kind]) || {};
  if (r.ok && x.loggedIn) trackFeature(kind === "codex" ? "codex_login_ok" : "claude_login_ok");   // 登入指令回 0 但偵測仍沒登入:畫面講的是失敗,不記成功
  if ((inRow || inLai) && cur !== from) return;   // 等瀏覽器的期間已經連上別的(例如 Blave 那邊先登入好):只留登入,不換過去
  if ((inRow || inLai) && r.ok && x.installed && x.loggedIn) {
    if (inLai && !laiOn()) LAI.late = kind;   // 登入完成的同一刻按了 ✕:照樣換過去,也照樣算從這個框換的(laiDone)
    return connect(kind, x);
  }
  // 登入指令本身跑不起來(127、126、ENOENT),偵測卻沒看出來(login status 跑得動):兩個表面都改畫「無法啟動」,不叫他重登
  if (r.cantRun && x.installed && !x.loggedIn && !whyState(x)) { x.why = kind + "_cantrun"; paintRows(lastDetect); srSay(kind === "claude" ? t("st.cantRun") + (LANG === "zh" ? "。" : ". ") + t("row.reinstall", { name }) : t("cn.pkgBad")); }
  if (!r.cancelled && !r.busy && !(x.installed && x.loggedIn) && !whyState(x)) {
    if (inLai) { LAI.msg[kind] = "failed"; laiPaint(); srSay(rowMsgText(kind, "failed")); }
    else if (!inRow) setHint({ text: t("login.failed", { name }), cmd: kind });
    else { ROWMSG[kind] = "failed"; paintRows(lastDetect); srSay(rowMsgText(kind, "failed")); }
  }
  if (inRow && typeof mktBack === "function") mktBack();
  // detect() 把整列重畫了,焦點會掉回 body:放回這一列的鈕(成功=「連結」,失敗=「再試一次」/「登入」)
  // 那一列變「無法啟動」沒有鈕了:退到同一個表面的「重新偵測」(焦點掉到 body 的話 Esc 關不掉設定)。
  // 連結畫面那一顆在 .cn-head(#btn-redetect),不在 #agent-rows 裡
  const box = host(), again = box && (box.querySelector('[data-kind="' + kind + '"] button') || (inLai ? $("lai-close") : inRow ? $("btn-redetect") : box.querySelector('[data-kind="redetect"] button')));
  if (again) again.focus();
}

// 目前連的是哪一種(連結畫面用來標「目前使用」、決定 Blave 那顆鈕的字)。
let cur = null;

function connect(kind, info) {
  if (busyOn()) { busyCut(null, () => connectNow(kind, info)); return; }
  return connectNow(kind, info);
}
// 真的換:回合中由 busyCut 停好那條之後才叫,不再過守門(過守門會在停不下來時自己又跳一次確認框)
async function connectNow(kind, info) {
  // 主行程用它當下偵測到的路徑存;偵測不到了(CLI 剛被移掉)回 false:留在連結頁重新偵測,不進一個送不出訊息的工作頁
  connectLock(kind);
  let saved = false;
  try { saved = await window.blave.saveConnection({ kind, path: info.path, email: info.email || null }); }
  catch (e) { if (typeof mktBack === "function") mktBack(); throw e; }
  finally { connectLock(null); }
  if (saved === false) {
    if (typeof mktBack === "function") mktBack();
    if (kind === "apikey") { detect(); return; }   // 金鑰檔不見了:重偵測,那一列會變回「設定」
    trackEvent("connect_failed", { kind: kind === "codex" ? "codex_gone" : "claude_gone" });
    detect(); return;
  }
  cur = kind;
  enterWorkspace(kind, info);
}

let hasToken = false;

/* Blave 那顆鈕:字(登入 / 切換)與階層(填色 / 描邊)都在這裡決定。
   已經有 token 就不必再跑一次 OAuth——切回去是一個選擇,不是重新授權。 */
function paintBlaveBtn() {
  const b = $("btn-blave");
  const sec = document.querySelector(".cn-blave");
  b.hidden = cur === "blave";
  acctPaintAcct();                           // 設定 › 帳號與方案 最上面那一列(登入 / 登出是帳號的事,不是某一種 AI 的事)
  $("cn-blave-cur").hidden = cur !== "blave";
  $("cn-blave-cur").textContent = t("cn.current");
  sec.classList.toggle("is-cur", cur === "blave");
  if (cur === "blave") { sec.setAttribute("aria-current", "true"); }
  else { sec.removeAttribute("aria-current"); }
  // 鈕講結果不講動作(mockup 01 B 版):本機沒有能用的 CLI → 「用 Blave AI 先試」;本機已登入自己的 CLI → 「用 Blave AI」。按下去都是 OAuth
  b.dataset.mode = hasToken && cur !== "blave" ? "switch" : cnFreeMode() ? "try" : "use";   // click 只在 try 記 cn_try(切換、OAuth 等待中的「取消」不算)
  b.textContent = t({ switch: "cn.blave.switch", try: "cn.blave.try", use: "cn.blave.use" }[b.dataset.mode]);
  // 等待中被重畫(從瀏覽器切回來會重偵測):這顆這時按下去是取消,字要跟著
  if (oauthPending && !$("view-connect").hidden) { b.dataset.mode = "cancel"; b.textContent = t("oauth.cancel"); }
  b.className = localReady ? "btn-out" : "btn-fill";
  mdlPaint();                                // 設定 › 模型接入 是另一份 DOM(那張卡不再搬家),同一份狀態各畫各的
  cnFreePaint();
}
/* 連結畫面的大標與 Blave 那一列的副標(mockup 01 B 版,uiux-mockups-agent-2026-11-04):本機沒有能用的 CLI(沒裝、裝了沒登入、還在偵測)
   就是「先用 Blave AI 開始」——沒裝 CLI 的人下載後第一眼看到的不能是死路;只有本機已經登入自己的 CLI 才退回「Blave 不內建 AI。」,
   那群人不被推去花 credit。不再看有沒有登入、公開價目有沒有額度:額度數字(api public_tiers.free_ai_credit)只決定副標帶不帶數字,
   拿不到就退成「登入就能用，用完才綁卡」。applyStatic 的 data-i18n 會把字寫回原句,所以換語言之後要再畫一次 */
const cnFreeQ = () => (pub && Number(pub.free_ai_credit) > 0 ? Number(pub.free_ai_credit).toLocaleString("en-US") : "");
function cnFreeMode() { return !localReady; }
function cnFreePaint() {
  const h = document.querySelector("#view-connect h4"), ttl = document.querySelector(".cn-blave .cn-ttl"), meta = document.querySelector(".cn-blave .cn-meta");
  if (!h || !ttl || !meta) return;
  const free = cnFreeMode(), q = cnFreeQ();
  h.textContent = t(free ? "cn.h.free" : "cn.h");
  ttl.textContent = t("cn.blave.name");
  // 有登入贈額(api 給了數字)才講「送 AI 額度」,但不寫數字(Wei 11-20:對外不寫 AI 額度的 TWD)
  meta.textContent = free ? (q ? t("cn.blave.descFree") : t("cn.blave.descFreeNoNum")) : t("cn.blave.desc");
}

/* ── 設定 › 模型接入 ───────────────────────────────────────
   這一頁 = 三個選項選一個(Blave AI / Claude Code / Codex),不是連結畫面那張卡。
   **那張卡不再搬進設定**:連結畫面是第一次要做決定的地方(動詞句、填色鈕),設定頁是回來換的地方(三列平權、
   「使用中」用灰填 + 加粗標出來)。兩邊共用的是底下的邏輯(detect / connect / localLogin / blaveGo),不是 DOM。
   mdlOptions 是純邏輯(tests/check_shell_settings.js 從原文切出來跑),不碰 DOM。 */
const MDL = { busy: false };
/* pend = { login:"claude"|"codex"|null, oauth:bool }:等待中的那一列,鈕變「取消等待」而不是變灰——
   這一頁每次重畫都是新節點(setHint 會觸發),等待狀態要在資料裡,不能只靠改那顆鈕的字(改完就被重畫吃掉)。 */
/* 就緒是預設,不講:能用的列 st = null。列尾只放一樣:有鈕(或「使用中」)的列也不講——「尚未登入」+〔登入〕是同一件事講兩次,
   所以只有沒鈕可按的列才有狀態字(偵測中… / 未偵測到)。
   「改成用這個」三列同一個字「使用」(cn.use)——Blave 走 blaveGo、本機走 connect,對用戶是同一個動作 */
/* Codex 那一列改畫隨包下載的狀態(spec codex-bundled-engine §4.3;連結畫面、設定 › 模型接入、額度用完 modal 共用這一支)。
   pkg = 主行程 codex-pkg-state 快照;回 null = 照舊畫。只在隨包那顆還沒裝好或跑不起來時接手;st／desc = { key, vars } */
function codexPkgRow(pkg, x) {
  const c = x || {};
  if (!pkg) return null;
  if (pkg.unsupported === "arch") return { st: null, desc: { key: "cn.pkgArch" }, act: null, off: true, busy: false };
  const mb = (n) => (Math.max(0, Number(n) || 0) / 1e6).toFixed(1);
  const busy = pkg.phase && pkg.phase !== "idle" ? { st: pkg.phase === "download" ? { key: "cn.pkgDl", vars: { a: mb(pkg.bytes), b: mb(pkg.total) } } : { key: "cn.pkgInstall" }, desc: null, act: null, off: false, busy: true } : null;
  // 隨包那顆跑不起來:「重新安裝 Codex」對他做不到,給〔再試一次〕= 刪掉重抓
  if (c.installed && /_cantrun$/.test(c.why || "")) return busy || { st: null, desc: { key: "cn.pkgBad" }, act: "cn.retry", reinstall: true, off: false, busy: false };
  if (c.installed) return null;
  if (pkg.unsupported === "tar") return { st: null, desc: { key: "cn.pkgTar" }, act: null, off: true, busy: false };
  if (busy) return busy;
  if (pkg.fail) return { st: null, desc: { key: pkg.fail.kind === "net" ? "cn.pkgNet" : pkg.fail.kind === "disk" ? "cn.pkgDisk" : "cn.pkgFail" }, act: "cn.retry", off: false, busy: false };
  // setLabel:設定 › 模型接入同一顆鈕的字。連結畫面的〔連結〕登入完會換過去;設定裡抓完引擎、開登入就停在列上(localLogin 的 inRow／inLai),而且同頁就有「連結」分頁
  return { st: null, desc: { key: "cn.pkgSize", vars: { size: String(pkg.size || "") } }, act: "cn.connect", setLabel: "cn.signIn", off: false, busy: false };
}
function mdlOptions(d, curKind, tok, pend, ak, pkg) {
  const p = pend || {};
  const out = [{ kind: "blave", nameKey: "cn.blave.name", desc: tok ? "cn.blave.descSetNoNum" : "cn.blave.descSet",   // 沒登入講登入就送額度(有沒有贈額看 api public_tiers.free_ai_credit,字不寫數字;拿不到就退成扣款那句),登入後只講怎麼收錢
    st: null,
    // 已經有 token 就不必再跑一次 OAuth:切回去是一個選擇,不是重新授權
    act: p.oauth ? "oauth.cancel" : curKind === "blave" ? null : tok ? "cn.use" : curKind ? "cn.blave.signinSwitch" : "cn.blave.btn",
    isCur: curKind === "blave" }];
  [["claude", "Claude Code"], ["codex", "Codex"]].forEach(([kind, name]) => {
    const x = (d && d[kind]) || {}, ready = !!(x.installed && x.loggedIn);
    // 第 6 參數缺席(pkg == null)= 跟以前一樣;偵測中(d === null)照舊畫「偵測中…」
    const pk = kind === "codex" && pkg != null && d !== null ? codexPkgRow(pkg, x) : null;
    if (pk) {
      out.push({ kind, name, desc: pk.desc ? pk.desc.key : null, descVars: pk.desc ? pk.desc.vars : undefined, st: pk.st, act: pk.act, setLabel: pk.setLabel, pkg: true, reinstall: !!pk.reinstall, busy: pk.busy, isCur: false, off: pk.off });
      return;
    }
    // 查不出登入狀態:可以用,跟就緒那一列同一個動作,結果等第一則訊息(authUnknown)
    if (d !== null && authUnknown(x) && p.login !== kind) { out.push({ kind, name, desc: curKind === kind ? null : "row.authUnknown", st: null, act: curKind === kind ? null : "cn.use", isCur: curKind === kind, off: false }); return; }
    // 跑不起來 / 沒有回應:同連結畫面,是狀態不是「沒登入」——列變灰、不給〔登入〕(按了只會再撞一次)
    const why = d !== null && x.installed && !ready ? whyState(x) : null;
    // 同連結畫面那一列:跑不起來寫怎麼修;金鑰設在 agent 回合讀不到的地方(authOutside)講出路
    out.push({ kind, name, desc: kind === "claude" && why === "st.cantRun" ? "row.reinstall" : d !== null && x.installed && !ready && !why && x.authOutside ? "row.keyOff" : null,
      // d 是 null = 還在偵測:狀態寫「偵測中…」、不給動作(列數不變,不 reflow)
      st: d === null ? { key: "cn.detecting" } : why ? { key: why } : x.installed ? null : { key: "st.notFound" },
      act: p.login === kind ? "login.cancel" : d === null || !ready ? (d !== null && x.installed && !why ? "cn.signIn" : null) : curKind === kind ? null : "cn.use",
      isCur: ready && curKind === kind, off: !!why });
  });
  // API 金鑰(0.1.16):同一組第三列。沒有上架的供應商就不出(不做 fake door);存過 = 名字換成那一家、多一顆「修改」
  const presets = ak && Array.isArray(ak.presets) ? ak.presets : [];
  if (presets.length) {
    const s = ak.saved ? presets.find((x) => x.id === ak.saved) : null;
    out.push({ kind: "apikey", name: s ? s.name : null, nameKey: s ? null : "ak.row", desc: s ? "ak.yours" : null, names: s ? null : presets.map((x) => x.name),
      st: null, act: s ? (curKind === "apikey" ? null : "cn.use") : "ak.setup", isCur: !!s && curKind === "apikey", edit: !!s });
  }
  out.forEach((o) => { if (o.act || o.isCur) o.st = null; });   // 列尾只放一樣(偵測中又在等登入的那一列:只留「取消等待」)
  return out;
}
// 「重新偵測」只在本機有一個不能用的時候出:兩個都就緒時再偵測也不會有不同的結果。d = 上一次偵測的結果(偵測中照上一次的畫,鈕停用)
function mdlNeedsRedetect(d) { return !!d && ["claude", "codex"].some((k) => { const x = d[k] || {}; return !(x.installed && x.loggedIn); }); }
/* ── 設定 › 模型接入 的純邏輯到此 ─────────────────────────── */
function mdlAct(o, b) {
  // 等待中的那一顆是「取消」(不是變灰):瀏覽器分頁被關掉之後不會有人按「允許」,沒有取消就卡到逾時
  if (o.act === "login.cancel") return window.blave.cancelAgentLogin();
  if (o.act === "oauth.cancel") return window.blave.cancelOAuth();
  if (o.kind === "blave") return blaveGo(b);
  if (o.kind === "apikey") return o.act === "ak.setup" ? akOpen("set") : connect("apikey", {});
  if (o.act === "cn.signIn") return localLogin(o.kind, b);
  if (o.pkg) return codexPkgGo(o.reinstall, "set-model");
  return connect(o.kind, (lastDetect && lastDetect[o.kind]) || {});
}
function mdlPaint() {
  laiPaint();   // 額度用完卡片開的 modal 吃同一份偵測與等待狀態(沒開就直接 return)
  const box = $("set-model"); if (!box) return;
  if (typeof akSetForm === "function" && akSetForm(box)) return;   // API 金鑰子頁開著(renderer/apikey.js):同一個節點,不重畫
  const el = (tag, cls, txt) => { const n = document.createElement(tag); if (cls) n.className = cls; if (txt != null) n.textContent = txt; return n; };
  const focusKind = box.contains(document.activeElement) ? (document.activeElement.closest("[data-kind]") || {}).dataset : null;
  box.textContent = "";
  const pend = { login: loginPending, oauth: oauthPending };
  const opts = mdlOptions(MDL.busy ? null : lastDetect, cur, hasToken, pend, typeof AK === "object" ? AK.info : null, PKG.snap);
  const waiting = !!pend.login;   // 等 Blave 登入時不鎖:等半小時的期間照樣能換 AI(Blave 那一列自己是〔取消等待〕)
  /* 單選列(spec settings-model-access-2026-11-09 B 案):整頁一張 grid(radio | 名稱說明 | 右欄槽),每一列 subgrid 吃同一組欄線,
     右欄才是同一條對齊線。radio = 現在用哪個;能直接換過去(act 是 cn.use)或正在用的列才按得動,整列是 label。
     要先登入／設定／等待的列 radio 停用,右欄放那一步的鈕或短狀態字。「使用」「使用中」兩種字這一頁不出 */
  const list = el("div", "mdl-list"); list.setAttribute("role", "radiogroup"); list.setAttribute("aria-label", t("set.cat.model"));
  // 小標與後面那句同為 12px --ink-3,只隔 8px 會連起來讀成一句:中間放一個「·」分開
  const head = (headKey, descKey) => {
    const h = el("div", "cn-grp-h mdl-grp-h"); h.appendChild(el("span", null, t(headKey)));
    if (descKey) { const sep = el("span", "sep", "·"); sep.setAttribute("aria-hidden", "true"); h.append(sep, el("span", "m", t(descKey))); }
    list.appendChild(h); return h;
  };
  const put = (o) => {
    const usable = o.act === "cn.use" || o.isCur;
    const r = el("div", "mdl-row" + (usable ? " usable" : "") + (o.off ? " off" : "")); r.dataset.kind = o.kind;
    const lab = el(usable ? "label" : "div", "mdl-lab"), rd = el("input", "mdl-rd");
    rd.type = "radio"; rd.name = "mdl-pick"; rd.value = o.kind; rd.checked = !!o.isCur; rd.disabled = !usable || waiting;
    // 換過去的那一下 = 現行 mdlAct(cn.use 那條);checked 的真值仍由 cur 重畫決定(切換失敗會畫回原本那顆)
    // 回合中會先跳「中斷回覆」確認框:按取消時沒有任何重畫,radio 要立刻畫回 cur(按確定那條由 enterWorkspace → detect 重畫)
    rd.addEventListener("change", () => { if (!rd.checked || o.isCur) return; mdlAct(o, rd); if (typeof busyOn === "function" && busyOn()) mdlPaint(); });
    const tc = el("div", "t"); tc.appendChild(el("p", "n", o.nameKey ? t(o.nameKey) : o.name));
    // 登入那刻發的綁卡前額度(agent_free_credit.FREE_AI_CREDIT,走 public-pricing 的 free_ai_credit;跟連結畫面同一個來源 cnFreeQ),不寫死;
    // 不是綁卡試用那池(planVars().q = trial_ai_credit)。拿不到數字就退成怎麼收錢那句。
    // Codex 隨包那列的下載大小這一頁不講(Wei 11-09);下載進度太長放不進右欄,改畫在說明那一行、右欄空著(資料仍是 st,連結畫面與額度用完 modal 照舊讀)
    const dl = o.st && o.st.key === "cn.pkgDl", desc = o.pkg && o.desc === "cn.pkgSize" ? null : o.desc;
    if (dl) tc.appendChild(el("p", "m", t(o.st.key, o.st.vars)));
    else if (desc) { const q = desc === "cn.blave.descSet" ? cnFreeQ() : ""; tc.appendChild(el("p", "m", desc === "cn.blave.descSet" ? (q ? t(desc) : t("cn.blave.descSetNoNum")) : o.descVars ? t(desc, o.descVars) : t(desc, /^row\./.test(desc) ? rowVars(o.kind, o.name) : undefined))); }
    else if (o.names) tc.appendChild(el("p", "m", o.names.join(t("ak.sep"))));
    lab.append(rd, tc); r.appendChild(lab);
    // label 是 display:contents,欄距與列內距點下去打到的是列本身:轉給 radio。label 裡面的點擊(含它合成的那一下)與右欄的鈕不轉
    if (usable) r.addEventListener("click", (e) => { if (!e.target.closest("button, label") && !rd.disabled && !rd.checked) rd.click(); });
    // 右欄槽:〔修改〕放在 label 外面(點它不會被當成選這一列);其餘只放「還要先做的那一步」或短狀態字
    if (o.edit) { const e = el("button", "pf-act mdl-slot", t("ak.edit")); e.type = "button"; e.disabled = waiting; e.addEventListener("click", () => akOpen("set")); r.appendChild(e); }
    // 等待中:只有那一顆能按(取消),其餘鎖住
    else if (o.act && o.act !== "cn.use") { const b = el("button", "pf-act mdl-slot", t(o.setLabel || o.act)); b.type = "button"; b.disabled = waiting && o.act !== "login.cancel" && o.act !== "oauth.cancel"; b.addEventListener("click", () => mdlAct(o, b)); r.appendChild(b); }
    else if (o.st && !dl) r.appendChild(el("span", "mdl-slot mdl-st", t(o.st.key, o.st.vars)));
    list.appendChild(r);
  };
  // 第一列(Blave AI)不給小標:那一列就叫 Blave AI
  put(opts[0]);
  head("cn.local.label", "cn.local.desc");
  opts.slice(1).forEach(put);   // Claude Code、Codex、API 金鑰(有上架的供應商才有)
  // 本機那一組最後一列底下的安靜文字鈕(不佔組標題)
  if (mdlNeedsRedetect(lastDetect)) {
    const m = el("p", "cn-more mdl-more"), b = el("button", "btn-quiet", t("cn.redetect")); m.dataset.kind = "redetect";
    b.type = "button"; b.disabled = MDL.busy || waiting; b.addEventListener("click", detect); m.appendChild(b); list.appendChild(m);
  }
  box.appendChild(list);
  if (HINT) { const p = el("p", "cn-hint"); hintFill(p); box.appendChild(p); }
  // 重畫前焦點在這一頁:還給同一列的鈕或 radio(沒有的話退到左側的分類鈕——掉到 BODY 的話 Esc 關不掉設定)
  if (focusKind) { const again = box.querySelector('[data-kind="' + focusKind.kind + '"] button, [data-kind="' + focusKind.kind + '"] input'); if (again && !again.disabled) again.focus(); }
  if (MDL.connecting) connectLockPaint();
  setFocusGuard();
}

/* app_quit(0.1.52):結束那一刻在哪個畫面。主行程在 before-quit／關窗時用 executeJavaScript 問(main.js quitScreenRead)。
   選引擎與連結那頁優先;設定是蓋在上面的框;策略庫是工作頁中欄的一個視圖 */
function quitScreen() {
  const on = (id) => { const x = document.getElementById(id); return !!x && !x.hidden; };
  return on("view-connect") ? "connect" : on("set-scrim") ? "settings" : on("lib") ? "library" : on("view-ws") ? "workspace" : "other";
}
let csReady = false;
function enterWorkspace(kind, info) {
  if (typeof mktHold === "function" && mktHold(kind, info)) return;   // 主要市場第二步還沒答:停在連結畫面,答了才進(renderer/market.js)
  $("view-connect").hidden = true;
  $("view-ws").hidden = false;
  cur = kind;
  mpInit(kind);
  stratRefresh(false);
  if (typeof wcArm === "function") wcArm();   // 歡迎頁的 3 秒保底從這裡起算(renderer/welcome.js)
  if (!csReady) {
    csReady = true;
    const boot = csInit().catch(() => {}).then(() => { CS_BOOTED = true; upSayLines(TR_BAGS.cloud.st); });
    if (typeof CS !== "undefined") CS.boot = boot;   // 分頁接回之前就送出的那句等它(submitMessage),不然沒有 CS.loaded 可落
  }
  if (typeof abFirstFire === "function") abFirstFire();   // 首開 B2:第二步選的市場就是第一句(renderer/market.js);要排在 CS.boot 之後
  if (typeof frStart === "function") frStart();   // 首開第一支官方策略:問開關與本機狀態,定案前 B 組那句與第一次對話框等它(renderer/firstrun.js)
  acctPrecheck();   // 換 agent 不換對話:只在第一次進工作頁接回
  trInit();         // 自動下單(trade.js):開始輪詢本機交易狀態;重複呼叫只會起一次
  if (typeof engSync === "function") engSync();   // 開 app 就在背景裝引擎:這一頁進來時可能已經裝到一半(engine.js)
  if (typeof libIdeaSync === "function") libIdeaSync();   // 換了引擎:〔找靈感〕跟著(Blave AI 要帳號能跑)
  // 從設定 modal 裡換的:留在 modal、重畫模型接入那一頁(「使用中」換列),焦點不搶去輸入框
  if (!$("set-scrim").hidden) { paintBlaveBtn(); detect(); return; }
  autosize();          // 進工作頁先把輸入框高度對齊一行
  if (laiDone(kind)) return;   // 從額度用完卡片開的 modal 換過去:收框、焦點給卡上的〔再送一次〕(預檢卡回輸入框)
  $("ta").focus();
}

$("btn-redetect").addEventListener("click", detect);
/* 登出 Blave:刪掉這台電腦上的 token。主行程會先請伺服器撤銷這顆 token 再刪本機那份(main.js signOutBlave);
   撤銷沒成功時提醒用戶到 blave.org 設定 › 裝置 補撤。登出不碰雲端主機:主機照跑、主機費照扣(api 的 /oauth/desktop/revoke
   只撤 token、這顆 token 帶出去的資料 key 與接入碼)。
   正在用 Blave 的話,登出之後這個工作頁就沒有 agent 可用(沒有 token 時引擎會退回本機模式、
   改吃用戶自己的訂閱——那不是他選的),所以連線設定一起清、回連結畫面重選。
   登出鈕住在「帳號與方案」最上面那一列(planPaint 每次重畫時建)。「登出會怎樣」那幾句不常駐,按了才在確認框裡出
   (Wei 2026-09-28:登出要過確認框)。 */
function acctOutAsk(opener) {
  if (!hasToken) return;
  // 手機那一句只在開關開著(而且平台已開放)時出:登出也會刪平台上這台的快照。MV 在打開「帳號與方案」時就讀好了
  const mvOn = typeof mvShown === "function" && mvShown() && MV.on === true;
  // 第 1 句只在用 Blave AI 時出(登出後會被送回選 AI 的畫面);主機那一句只在帳號有主機時出
  const hasMachine = !!acct && ["starting", "running", "stopped"].includes(planState());
  // 分「會停止／不變」兩組(spec signout-dialog A 案);主機費那句放「不變」第一句、升主墨
  const stop = (busyOn() ? [t("acct.out.busy")] : []).concat(cur === "blave" ? [t("acct.out.3")] : [], [t("acct.out.1")], mvOn ? [t("acct.out.5")] : [], phShown() && PH.signedIn && PH.on ? [t("acct.out.6")] : []);
  const keep = (hasMachine ? [{ text: t("acct.out.4"), ink: true }] : []).concat([t("acct.out.2")]);
  // 回合中登出:token 撤掉後那條回覆的下一個請求會失敗、斷在半路,所以先停再登出(busyStopThen)
  confirmBox({ title: t("acct.cf.title"), lines: [], sections: [{ label: t("acct.out.gStop"), lines: stop }, { label: t("acct.out.gKeep"), lines: keep }], ok: t("acct.cf.ok"), opener, onOk: () => { trackFeature("acct_out"); busyStopThen(acctSignOut); } });
}
let acctOutBusy = false;   // 撤銷在路上:第二下不再撤一次
async function acctSignOut() {
  if (!hasToken || acctOutBusy) return;   // 登入在等也能登出:主行程 signOutBlave 先取消它
  acctOutBusy = true;
  const r = await window.blave.signOutBlave().finally(() => { acctOutBusy = false; });
  hasToken = false; acct = null; balLast = null; planErr = null;
  if (typeof wdPaint === "function") wdPaint(); if (typeof udGatePaint === "function") udGatePaint();   // 歡迎頁的資料清單退回沒登入那一版;資料頁 Blave 那一列換回〔登入 Blave〕
  MP.freeOnly = false; if (mpFreeSync()) mpPaint();   // 綁卡前額度的鎖跟著帳號走:登出才清(讀不到狀態不清)
  RPC_CACHE.clear();   // 上一個帳號的雲端報告不能在下一個帳號點同名策略時先畫出來
  if (typeof libInvalidate === "function") libInvalidate(); if (typeof teamReset === "function") teamReset();   // 策略庫的 purchased / 閘門是這個帳號的
  if (typeof rptInvalidate === "function") rptInvalidate();   // 雲端報告也是
  // 伺服器那顆沒撤到(離線、逾時):本機已經登出,但要講清楚還差一步、去哪裡補
  const warn = () => { if (!r.revoked) setHint({ text: t("cn.blave.signOutLocalOnly") }); };
  acctPaintAcct();
  // 用自己的 CLI 的人:AI 不受影響,留在原地;這一頁重畫成未登入那一格(登出鈕不在了),焦點回左欄的分類鈕
  if (cur !== "blave") {
    paintBlaveBtn(); planWatchIdle(); srSay(t("acct.outDone"));
    const c = document.querySelector('.set-cat[data-set-cat="plan"]'); if (c) c.focus();
    await detect(); warn(); return;
  }
  await window.blave.clearConnection();
  cur = null;
  setClose();
  $("view-ws").hidden = true; $("view-connect").hidden = false;
  paintBlaveBtn(); await detect(); warn();
}
// 取消、逾時、在同意頁按拒絕:人沒走完,不是 OAuth 壞掉(策略庫不把它畫成登入失敗)
const oauthGaveUp = (code) => code === "OAUTH_CANCELLED" || code === "OAUTH_TIMEOUT" || code === "OAUTH_DENIED";
const oauthCode = (e) => (((e && e.message) || "").match(/\b[A-Z][A-Z_]{3,}\b/) || [])[0] || null;   // IPC 包過的錯裡抽出主行程的代號
const oauthFailKind = (code) => ({ OAUTH_TIMEOUT: "blave_timeout", OAUTH_DENIED: "blave_denied", OAUTH_CANCELLED: "blave_cancel" })[code] || "blave_oauth";   // connect_failed 的 kind,四條登入路共用
// 等待期間這顆鈕變成「取消」而不是變灰:用戶把瀏覽器分頁關掉之後不會有人按
// 「允許」,沒有取消的話這裡就卡到逾時(半小時)為止。
let oauthPending = false;
let oauthFrom = null;   // 按登入那一刻連著哪個 AI(一次只有一個登入在等)
// 等待中把同一個授權頁再開一次:不重來、不延長逾時;那一頁過期了主行程自己換一次新的登入,這邊照等(main.js reopenOAuth)。false = 主行程說沒在等(剛好完成或逾時)
async function oauthAgain() {
  try { return (await window.blave.reopenOAuth()) === true; } catch (_) { return false; }
}
async function cnAgain() { if (await oauthAgain()) trackFeature("login_cn_again"); }
// 連結畫面與策略詳情的〔重開授權頁〕跟著等待旗標出現、收起(acctPaintAcct 叫;waitChanged 會經過它)
function againPaint() {
  const b = $("btn-blave-again"), had = document.activeElement === b;
  b.hidden = !oauthPending || cur === "blave";
  if (had && b.hidden) $("btn-blave").focus();
  if (typeof libAgainSync === "function") libAgainSync();
  if (typeof frSync === "function") frSync();   // 首開卡:別處的登入完成後照新的登入狀態換鈕(renderer/firstrun.js)
}
$("btn-blave-again").addEventListener("click", cnAgain);
$("btn-blave").addEventListener("click", () => { if ($("btn-blave").dataset.mode === "try") trackFeature("cn_try"); blaveGo($("btn-blave")); });
function blaveGo(b) {
  if (oauthPending) { if (b.textContent === t("oauth.cancel")) window.blave.cancelOAuth(); else oauthAgain(); return; }
  if (busyOn()) { busyCut(b, () => blaveGoNow(b)); return; }
  return blaveGoNow(b);
}
/* 瀏覽器那邊按了〔允許〕回來時,還要不要換成 Blave AI:等的期間換過 AI(正在換也算:連結別的、API 金鑰驗證中)、或有回合在跑,就只留登入。
   按登入時就連著 Claude 的不算換過:他按的是〔用 Blave AI〕,照樣換過去 */
function blaveMoved() {
  return cur !== oauthFrom || !!MDL.connecting || (typeof AK === "object" && !!AK.form && AK.form.busy && AK.form.where === "cn") || busyOn();
}
async function blaveGoNow(b) {
  /* 第一個 await 之前就鎖整組(同 connectNow):設定頁用方向鍵切到 Blave AI,不鎖的話再按一下就跟 connect() 同時跑兩個 saveConnection。
     沒 token 要走 OAuth 時先解鎖:那條要把這顆鈕換成「取消」、讀它的原字 */
  const fa = document.activeElement;
  connectLock("blave");
  let tok = false;
  try {
    tok = await window.blave.hasBlaveToken();
    // 手上已經有 token:直接切過去,不再開一次瀏覽器。
    if (tok) {
      // 從別的引擎切回來時 hasToken 本來就是 true:只有真的翻轉(登出後再按)才作廢策略庫/報告快取
      if (!hasToken) { hasToken = true; if (typeof libInvalidate === "function") libInvalidate(); if (typeof teamReset === "function") teamReset(); if (typeof rptInvalidate === "function") rptInvalidate(); }
      await window.blave.saveConnection({ kind: "blave" });
    }
  } finally { connectLock(null); }
  if (tok) { enterWorkspace("blave", {}); return; }
  if (fa && fa.isConnected && !fa.disabled) fa.focus();   // 上鎖時焦點被移到外框:還給剛按的那顆(下面它變成「取消」)
  const was = b.textContent, wasMode = b.dataset.mode;
  oauthPending = true;
  b.textContent = t("oauth.cancel"); b.dataset.mode = "cancel";
  setHint({ text: t("oauth.opened") });   // setHint 會重畫兩個表面
  waitChanged();
  if (typeof mktStart === "function") mktStart();
  trackFeature("login_click");
  try {
    // 同意頁的 <lang> 收 en/zh/cn/…,跟我們的語系代號同一組,直接送。"blave" = 為了用 Blave AI 登入:還不能跑就不搶前景(main.js loginFocus)
    const lr = await oauthStart(LANG, "blave");
    hasToken = true; acct = null; if (typeof libInvalidate === "function") libInvalidate(); if (typeof teamReset === "function") teamReset(); if (typeof rptInvalidate === "function") rptInvalidate(); sideCvPaint();
    if (blaveMoved()) { if (!(lr && lr.phoneOff)) setHint(null); acctPaintAcct(); acctCheck(); balLoad(); return; }
    await window.blave.saveConnection({ kind: "blave" });
    if (!(lr && lr.phoneOff)) setHint(null);   // oauthPending 到 finally 才放,進門那次偵測不會替它清;phoneOff 那句(手機對話已關)要留
    enterWorkspace("blave", {});
  } catch (e) {
    const m = (e && e.message) || "";
    // IPC 會把訊息包成「Error invoking remote method …: Error: X」,所以比對記號
    // 而不是整串相等;主行程丟的是穩定代號,在這裡才變成當下語系的句子。
    const code = (m.match(/\b[A-Z][A-Z_]{3,}\b/) || [])[0];
    trackEvent("connect_failed", { kind: oauthFailKind(code) });
    // 從第二步取消等待:回第一步、不出字(spec market-pref §4);第一步上按取消照舊講一句。等的期間連上別的 AI:第二步是那個 AI 的,不退
    if (cur === oauthFrom && typeof mktBack === "function" && mktBack() && code === "OAUTH_CANCELLED") setHint(null);
    else setHint({ text: code && t(code) !== code ? t(code) : (m || t("oauth.failed")) });
  } finally {
    oauthPending = false;
    // 連結畫面那顆照現況重畫:等待中可能換了語言、或本機剛登入好變成可用,還原開始那一刻的字會是錯的
    if (b === $("btn-blave")) paintBlaveBtn(); else { b.textContent = was; b.dataset.mode = wasMode; }
    waitChanged();                           // 等待結束:兩個表面都要把「取消」換回來
  }
}

/* ── 設定 modal ───────────────────────────────
   左下角的設定鈕直接開(雲端是「更多」選單裡的一項;桌面版只有這一項,不展開)。
   跑到一半整顆 disabled——引擎的環境變數是開子行程那一刻決定的,中途換 agent
   等於在活著的子行程底下抽掉設定。
   「模型接入」自己畫一份(mdlPaint):連結畫面那張卡不搬家——那裡是第一次做決定的地方,這裡是回來換的地方。
   共用的是底下的邏輯(detect / connect / localLogin / blaveGo),不是 DOM。 */
/* 設定裡任何一塊重畫之後的保險:焦點掉到 BODY(或掉出 modal)就放回 modal 內一個合理的落點。
   Esc 與 Tab 都綁在 #set-scrim 上,焦點在 BODY 時事件冒泡不到它——那時設定關不掉、Tab 也不再圈在框裡。
   不靠個別欄位名猜得對不對:重畫完一律過這一關。 */
/* 等待瀏覽器那邊按「允許」是**一件事**,可是「模型接入」與「帳號與方案」是兩份 DOM:
   只要 oauthPending / planLoginBusy 變了,兩邊都得重畫,否則一邊還留著「取消」、另一邊的鈕按了沒反應。
   規矩:凡是改這兩個旗標的地方,收尾一律叫這一支(tests/check_shell_settings.js 會列舉檢查)。 */
function waitChanged() { mdlPaint(); acctPaintAcct(); if (typeof mktPaint === "function") mktPaint(); }
function setFocusGuard() {
  // 確認框 / 圖片放大開著時不管:那兩個是更上層的框,焦點歸它們(現在靠 view-ws 的 inert 讓 focus() 變 no-op 撐著,寫成明文)
  if (!$("del-scrim").hidden || !$("lb-scrim").hidden) return;
  if ($("set-scrim").hidden) return;
  const a = document.activeElement;
  if (a && a !== document.body && $("set-modal").contains(a)) return;
  const back = document.querySelector('.set-cat[aria-current="true"]') || $("set-close");
  if (back) back.focus();
}
// 焦點圈在 modal 裡(aria-modal 只管讀屏,不管 Tab)。設定與刪除確認共用。
function trapTab(e, box) {
  if (e.key !== "Tab") return;
  const f = [...box.querySelectorAll("button, select, input, textarea")].filter((x) => !x.disabled && x.offsetParent);   // 表單 modal(新增策略 / 新增報告)的欄位也在圈裡
  if (!f.length) return;
  const first = f[0], last = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}
let SHL_SCROLL = false;   // 這次開「帳號與方案」是為了公開連結:清單那一區段畫好就捲過去、焦點給區段標題(report-sharelist.js shlReveal)
function setCat(cat) {
  if (cat === "acct") cat = "plan";   // 「帳號」併進「帳號與方案」:舊的分類 id 照樣開得到,漏改的呼叫點不會開到空白頁
  if (cat === "shares") { cat = "plan"; SHL_SCROLL = true; }   // 「公開連結」併進「帳號與方案」成為一個區段,同上
  $("set-cats").querySelectorAll(".set-cat").forEach((b) => {
    if (b.dataset.setCat === cat) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  });
  $("set-modal").querySelectorAll(".set-pane").forEach((p) => { p.hidden = p.dataset.setCat !== cat; });
  // 換類或重開都從頂端看起:捲動框是共用的,不歸零會停在上一頁捲到的位置(QA 0159 #13「外觀」被捲掉)
  const scr = $("set-modal").querySelector(".set-content"); if (scr) scr.scrollTop = 0;
  // 開到這一類就拿最新的狀態;沒登入的人要的是公開數字
  if (cat !== "model" && typeof akClear === "function") akClear();   // API 金鑰子頁:離開這一類就把沒存的金鑰從輸入框清掉
  if (cat === "model") mdlPaint();
  if (cat === "src") srcLoad();   // 資料來源:只在總開關關著(資料頁不存在)時出現,畫的是資料頁那一區金鑰(renderer/datasrc.js);不送 settings_datasrc(停送,見 telemetry.js)
  if (cat === "rules") rulesOpen(); else rulesClear();   // Agent 規則(renderer/rules.js):離開這一類就丟掉沒存的編輯
  if (cat === "display") aboutIdLoad();
  if (cat === "display" && typeof upDotSeen === "function") upDotSeen();   // 左下「雲端主機有新版」的點:真的畫出一般才算看過
  if (cat === "display" && typeof awakeLoad === "function") { themeLoad(); awakeLoad(); rnLoad(); asLoad(); }   // 設定 › 一般的外觀與防睡開關
  if (cat === "priv") privLoad();
  if (cat === "team" && typeof teamOpen === "function") teamOpen();   // 團隊(renderer/team.js;開關 TEAM_ON 關著時這一類的鈕不出)
  if (cat === "connect") { connectPaint(); Promise.all([mvLoad(), phLoad()]).then(() => { connectCatSync(); if (!$("set-connect").hidden) connectPaint(); }); }
  if (cat === "plan" && typeof mvLoad === "function") mvLoad();   // 登出確認框要知道手機查看開著沒
  if (cat === "plan") shlOpen();   // 公開連結區段(renderer/report-sharelist.js):每次切到這一類重抓
  if (cat === "plan") { planPaint(); trackFeature("settings_plan"); if (hasToken) { acctCheck(); balLoad(); if (!pub) pubLoad().then(() => { if (!$("set-plan").hidden) planPaint(); }); } else pubLoad().then(() => { if (!$("set-plan").hidden) planPaint(); }); }
  if (cat === "plan" && SHL_SCROLL) { SHL_SCROLL = false; shlReveal(); }
}
let SET_OPENING = false;   // setOpen 還沒回來(之後呼叫端可能再切別的分類):upDotSeen 等它
async function setOpen() {
  await Promise.all([mvLoad(), phStateLoad()]); connectCatSync(); SET_OPENING = true;   // 「連結」那一顆出不出要在框打開之前定好,不在眼前長出來(主行程同步回,讀不到 = 不出)
  try {
    if (typeof upRefresh === "function") upRefresh();   // 下載完當下在下單、之後暫停了:主行程不會再推事件,打開設定時自己重讀(稽核 M3)
    $("set-lang").value = LANG;
    setCat("display");
    const sc = $("set-scrim");
    sc.hidden = false;
    requestAnimationFrame(() => sc.classList.add("open"));   // hidden→顯示的同一幀加 class 不會跑 transition
    $("set-close").focus();
    hasToken = await window.blave.hasBlaveToken();
    paintBlaveBtn();
    detect();
  } finally { SET_OPENING = false; }
}
function setClose() {
  const sc = $("set-scrim");
  if (sc.hidden) return;
  // 等待中的 Blave 登入不取消:人可能還在瀏覽器註冊,取消了他按〔允許〕會看到「無法連線」(spec desktop-login-timeout §2.1)
  if (typeof akClear === "function") akClear();   // API 金鑰子頁:沒存的金鑰不留
  rulesClear();   // Agent 規則:沒存的編輯 / 確認 / 「其他」的草稿不留
  sc.classList.remove("open");
  sc.hidden = true;
  if (typeof libRefresh === "function") libRefresh();   // 在設定裡綁了卡 / 儲了值 / 登入了:策略庫的閘門要跟上
  sidePaint();   // 在設定裡開通或恢復了方案:左下角帳號那一格跟著換
  (document.documentElement.classList.contains("ws-sc") ? $("rail-set") : $("ws-conn")).focus();   // 側欄收合時列整塊藏著:焦點回細軌的齒輪
}
// 選項是各語言自己的名字(不翻譯、不進 .po);中文那個用跳脫碼寫,字串閘門不准
// 程式行出現中文字面。\u7e41\u9ad4\u4e2d\u6587 = 「繁體中文」
const LANGS = [["en", "English"], ["zh", "\u7e41\u9ad4\u4e2d\u6587"]];
LANGS.forEach(([v, name]) => {
  const o = document.createElement("option"); o.value = v; o.textContent = name;
  $("set-lang").appendChild(o);
  // 連結畫面右上的同一組選項,做成 segment(設計師:看得到自己語言那個字,不用開選單)
  const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio");
  b.lang = v === "zh" ? "zh-TW" : v; b.textContent = name; b.dataset.lang = v;
  b.addEventListener("click", () => applyLangChoice(v));
  $("cn-lang").appendChild(b);
});
// 語言:當場換,不重載(重載會丟掉對話)。agent 的回覆和用戶自己打的話維持原文,Blave 自己畫的字跟著語言換
// (卡、系統行、固定觸發句的摘要;見 applyStatic)。agent 列用上次偵測結果重畫,不重跑偵測。設定 modal 的 select 與連結畫面的 segment 兩邊同步。
function applyLangChoice(v) {
  // 存不了就只換這一次
  try { localStorage.setItem("ws_lang", v); } catch (_) { /* noop */ }
  setLang(v);
  // 餘額字照語言格式化(外語面是外幣):用上一次讀到的原值重排,不等下一次 balLoad
  if (balLast !== null && typeof P3 !== "undefined" && P3.bal && typeof P3.bal.balance === "number") balLast = balNum(P3.bal.balance);
  syncLangControls();
  applyStatic();
  mpPaint(); csRenderHead(); if (!$("cs-list").hidden) csRenderList();
  if (typeof tabsPaint === "function") tabsPaint();   // 分頁名是建元素時寫的:空白分頁的「新對話」要跟著換語言
  paintBlaveBtn();
  if (lastDetect) paintRows(lastDetect); else detectingRows();
  stratRefresh(false).then(() => { if (RP.name) stratSelect(RP.name, true); });
  trRepaint();   // 自動下單頁、狀態帶、設定 › 連線(trade.js)
  if (typeof rpPaintLogic === "function" && !$("rp").hidden) rpPaintLogic();   // 策略庫那支的策略邏輯照新語言重抓(雲端視角不走 stratSelect)
  if (typeof udNavPaint === "function") udNavPaint();   // 側欄「資料收集」有事時的說明字
  if (typeof udPaint === "function" && UD.open && !$("ud").hidden) udPaint();   // 資料頁、腳本詳情的字是畫的時候寫的(視覺稽核 0171 P8)
}
// radiogroup 的鍵盤慣例:左右鍵換格並套用(只有兩格,不繞圈也夠)
$("cn-lang").addEventListener("keydown", (e) => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  e.preventDefault();
  const i = LANGS.findIndex(([v]) => v === LANG) + (e.key === "ArrowRight" ? 1 : -1);
  if (i < 0 || i >= LANGS.length) return;
  applyLangChoice(LANGS[i][0]); $("cn-lang").children[i].focus();
});
function syncLangControls() {
  $("set-lang").value = LANG;
  $("cn-lang").querySelectorAll("button").forEach((b) => {
    const on = b.dataset.lang === LANG;
    b.setAttribute("aria-checked", on ? "true" : "false"); b.tabIndex = on ? 0 : -1;
  });
}
$("set-close").addEventListener("click", setClose);
$("set-scrim").addEventListener("mousedown", (e) => { if (e.target === $("set-scrim")) setClose(); });
$("set-cats").addEventListener("click", (e) => {
  const b = e.target.closest(".set-cat"); if (b && b.dataset.setCat) setCat(b.dataset.setCat);   // 只有帶 data-set-cat 的才是分類鈕
});
$("set-scrim").addEventListener("keydown", (e) => trapTab(e, $("set-modal")));   // Esc 在下面那一支 document 層的 escTop
$("set-lang").addEventListener("change", () => applyLangChoice($("set-lang").value));

/* ── 版本與更新(設定 › 一般 › 關於)──────────────────────────────────
   主行程的 updater.js 管下載;這裡只畫狀態。新版在背景下載,永遠不自己重啟:已暫存好 → 「重新啟動以完成更新」;
   自動下單執行中那顆不出(暫停之後,或正常結束 Blave 時才裝)。 */
var UP = null;   // var:applyStatic 可能在這一行之前就被叫到(let 的 TDZ 會連 typeof 都丟例外)
/* 設定 › 隱私:使用資料。一顆即時生效的開關(沒有儲存鈕)、一行為什麼收、會收 / 不收兩份短清單、一行保留多久。
   app 裡不做首次告知(Wei);關掉之後清單留著——看得到自己關掉的是什麼。全段不寫「匿名」:登入後安裝編號會跟帳號對上。
   開關的真值在主行程(telemetry.js 的狀態檔);這裡每次打開這一類就重讀,切換後以主行程回的為準。 */
let PRIV = null;   // null = 還沒讀到(開關先鎖著,免得先畫成開、再跳成關)
// 會收:組 → 組內幾句(0.1.39 設計稽核 §C)。key = priv.c.<組>.h 與 priv.c.<組>.<n>;組數與句數改了,tests/check_shell_settings.js 逐字對
const PRIV_COLLECT = [["step", 8], ["strat", 5], ["feat", 31], ["stuck", 17], ["auth", 5], ["meta", 5], ["acct", 2]].map(([g, n]) => ["priv.c." + g + ".h", Array.from({ length: n }, (_, i) => "priv.c." + g + "." + (i + 1))]);
/* 功能被使用(每個名字的語意在 api/openclaw/desktop_telemetry_registry.json):交白名單裡的名字給主行程,不帶內容、不計次(api 每安裝每 name 每日一列)。
   props 只有 chat_sent 帶 { src }(這句從哪送出,shell/telemetry.js FEATURE_EXTRA 驗;每個 src 各一列),其他名字不帶。
   送出點放在「功能被使用」那一層(分頁切換、主要動作的 handler),不放 render;名字的字面在 tests/check_shell_telemetry.js 對兩端白名單掃 */
function trackFeature(name, props) { try { window.blave.trackFeature(name, props); } catch (_) { } }   // 追蹤永遠不擋功能
// 卡在哪一步(同一份登記表,0.1.9):事件名 + 一格列舉值,主行程對 FROM_RENDERER 與列舉再驗;不帶內容
function trackEvent(ev, props) { try { window.blave.trackEvent(ev, props); } catch (_) { } }
const PRIV_NEVER = ["priv.never.1", "priv.never.2", "priv.never.3", "priv.never.4", "priv.never.5", "priv.never.6"];
async function privLoad() {
  try { PRIV = (await window.blave.telemetryGet()) === true; } catch (_) { PRIV = null; }
  privPaint();
}
/* 設定 › 連結:在手機 App 上查看這台電腦的部位。真值在主行程(mobileview.js);
   平台還沒開放(visible false)時連「連結」這一類都不出(connectCatSync)。MV = {visible, on, pending, signedIn, name},null = 讀不到 = 不出 */
let MV = null, MV_BUSY = false;
async function mvLoad() { try { MV = await window.blave.mobileViewState(); } catch (_) { MV = null; } return MV; }
const mvShown = () => !!(MV && MV.visible === true);
async function mvToggle() {
  if (!mvShown() || !MV.signedIn || MV_BUSY) return;
  MV_BUSY = true;
  // 沒切成:畫面維持原狀
  try { MV = await window.blave.mobileViewSet(!MV.on); } catch (_) { /* noop */ } finally { MV_BUSY = false; }
  connectPaint(); const sw = $("mv-sw"); if (sw) sw.focus();
  const lead = document.querySelector(".mv .priv-lead"); if (lead) srSay(lead.textContent);
}
function mvBlock(mk) {
  if (!mvShown()) return null;
  const wrap = mk("div", "mv"), row = mk("div", "sw-row"), lbl = mk("label", "sw-l");   // 不掛 for:點字只開 tooltip,關掉會停止上傳、刪掉伺服器上這台的即時部位,誤觸不能切
  const tl = mk("span", "set-tipl", t("mv.switch")); tl.id = "mv-l";
  const tip = mk("span", "tip", t("mv.tip")); tip.id = "mv-tip"; tip.setAttribute("role", "tooltip");   // 同 phBlock:上傳頻率與關掉的後果放 tooltip,開著時開關下不再有說明句
  tip.append(mk("span", "tip-p2", t("mv.tip2")));   // 第二段:關掉只停止上傳、已算好的每日績效留著(Wei 12-17 Q3)
  lbl.append(tl, tip); row.append(lbl);
  const out = !MV.signedIn, on = !out && MV.on === true;
  const sw = mk("button", "sw" + (on ? "" : " off")); sw.type = "button"; sw.id = "mv-sw";
  sw.setAttribute("role", "switch"); sw.setAttribute("aria-checked", on ? "true" : "false"); sw.setAttribute("aria-labelledby", "mv-l"); sw.setAttribute("aria-describedby", "mv-tip");
  sw.disabled = out; sw.addEventListener("click", mvToggle);
  row.append(sw); wrap.append(row);
  if (out) return wrap;   // 沒登入那一句在兩個開關上面,只出一次(connectPaint)
  const lead = mk("p", "priv-lead");
  if (!on) {
    if (!MV.pending) return wrap;   // 關著沒有說明;只有伺服器上的資料還沒刪成時要講
    lead.textContent = t("mv.leadPending");
  } else { wrap.append(mvQr(mk)); return wrap; }
  wrap.append(lead);
  return wrap;
}
/* 設定 › 連結「允許手機對話」(主行程 relay.js;spec mobile-agent-chat-mvp §2.6、§4.2;畫面 mockup-web-only-pairing-2026-11-02 §8、§9、§9b)。
   總開關不開時整組不出(PH.visible)。打開、關掉都先問;開著才有「帳號下的手機」那一組,唯讀,配對與撤銷都在 App／網站。
   PH = 主行程 relayStateOut,null = 讀不到 = 不出。兩個容器各一個訊息槽:開關下面的 #ph-status,手機那一組的 #ph-msg */
// lucide smartphone(線寬由 CSS 給 1.75):分頁上的手機記號、+N 選單列、「來自手機」標籤共用這一顆
const PHONE_IC = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect width="14" height="20" x="5" y="2" rx="2"/><path d="M12 18h.01"/></svg>';
let PH = null, PH_BUSY = false, PH_WAIT = null, PH_ERR = "", PH_PHONES = null, PH_QUIET = false, PH_ASKED = "";
const phNoPlan = () => !!PH && PH.signedIn === true && PH.plan === false;   // 只有方案閘開著、這個帳號沒有方案時才會是 true;閘關著 api 一律回有
async function phStateLoad() { try { PH = await window.blave.relayState(); } catch (_) { PH = null; } return PH; }
async function phLoad() {
  await phStateLoad();
  if (phShown() && PH.signedIn && PH.on) { try { PH_PHONES = await window.blave.relayPhones(); } catch (_) { PH_PHONES = { ok: false }; } }
  return PH;
}
const phShown = () => !!(PH && PH.visible === true);
const phWebUrl = () => "https://blave.org/landing/" + LANG + "/setting?tab=phones&from=desktop";   // 網站 設定 › 已配對的手機
// canon › Numbers:MM/DD HH:mm(24 小時),不是今年的加年份;toLocaleString 會跟著系統語言換格式
function phDate(iso, nowMs) {
  const d = iso ? new Date(iso) : null; if (!d || isNaN(d)) return "—";
  const p = (n) => (n < 10 ? "0" + n : String(n)), md = p(d.getMonth() + 1) + "/" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
  return d.getFullYear() === new Date(nowMs == null ? Date.now() : nowMs).getFullYear() ? md : d.getFullYear() + "/" + md;
}
const phName = (p) => p.label || t(p.platform === "android" ? "ph.android" : "ph.iphone");
// 「最近使用 {used}」這類句子:佔位換成 mono 的值,其餘照字
function phFill(el, s, vals) {
  s.split(/(\{[a-z]+\})/).forEach((part) => {
    const k = /^\{([a-z]+)\}$/.exec(part);
    if (k && k[1] in vals) { const m = document.createElement("span"); m.className = "mono"; m.textContent = vals[k[1]]; el.append(m); } else if (part) el.append(part);
  });
  return el;
}
function phRepaint() { if ($("set-connect") && !$("set-connect").hidden) connectPaint(); }
async function phPhonesReload() { try { PH_PHONES = await window.blave.relayPhones(); } catch (_) { PH_PHONES = { ok: false }; } phRepaint(); }
// 「讀不到…。〔重試〕」這類句子:句子後面接一顆文字鈕
function phRetryInto(el, text, onRetry, id) {
  const b = document.createElement("button"); b.className = "btn-quiet"; b.type = "button"; b.textContent = t("ph.retry"); if (id) b.id = id;
  b.addEventListener("click", onRetry); el.append(text, b); return el;
}
// 唯讀一列:機型、最近使用。配對日期、最近操作、撤銷都在網站
function phRow(mk, p) {
  const li = mk("li", "ph-row");
  li.append(mk("div", "ph-name", phName(p)));
  li.append(p.last_used_at ? phFill(mk("div", "ph-meta"), t("ph.meta"), { used: phDate(p.last_used_at) }) : mk("div", "ph-meta", t("ph.metaNever")));
  return li;
}
function phGroup(mk) {
  const g = mk("div", "ph-grp"); g.setAttribute("role", "group"); g.setAttribute("aria-labelledby", "ph-gl");
  const list = PH_PHONES && PH_PHONES.ok ? PH_PHONES.phones : null;
  const head = mk("div", "ph-gh"), lbl = mk("span", "lbl", t("ph.list")); lbl.id = "ph-gl";
  head.append(lbl);
  // 沒有手機時不出:出口在 App,不在網站
  if (list && list.length) {
    const web = mk("button", "btn-quiet ph-web", t("ph.webRevoke")); web.type = "button"; web.id = "ph-web"; web.setAttribute("aria-label", t("ph.webRevoke.aria"));
    web.append(libExtIcon()); web.addEventListener("click", () => { trackFeature("phone_web_revoke"); window.blave.openExternal(phWebUrl()); }); head.append(web);
  }
  g.append(head);
  const msg = mk("p", "ph-msg"); msg.id = "ph-msg"; msg.setAttribute("role", "status");
  if (PH_PHONES && !PH_PHONES.ok) phRetryInto(msg, t("ph.phonesFail"), phPhonesReload, "ph-list-retry");
  else if (list && !list.length) msg.textContent = t("ph.none");
  msg.hidden = !msg.textContent;
  g.append(msg);
  if (list && list.length) { const ul = mk("ul", "ph-list"); list.forEach((p) => ul.append(phRow(mk, p))); g.append(ul); }
  return g;
}
/* 沒有 Agent 方案(PH.plan === false;沒帶 = 舊主行程 = 當有)時佔著開關下面那一槽的一句(spec phone-chat-plan-gate-2026-12-21 §4.1):
   排在沒登入後面、其他狀態前面。PLAN_REQUIRED 是手機閘的 403;策略庫那個同名的 409 走 library.js,不共用句子 */
function phPlanLead(mk) {
  const p = mk("p", "priv-lead", t("ph.plan")), go = mk("button", "btn-quiet", t("pbn.btn.view")); p.id = "ph-status"; p.setAttribute("role", "status");
  go.type = "button"; go.id = "ph-plan-go"; go.addEventListener("click", () => { trackFeature("phone_plan_go"); go.blur(); setCat("plan"); setFocusGuard(); });   // 這顆鈕跟著這一類收起來:焦點先放掉,由 guard 給分類鈕
  p.append(go); return p;
}
// 那一句真的看得到才記,每天一次(跨重開)
const PH_PLAN_SEEN_KEY = "ph_plan_seen_day";
function phPlanTrack() {
  const go = $("ph-plan-go"), day = new Date().toDateString();
  if (!go || !phHere() || document.visibilityState !== "visible" || go.offsetParent === null || lsGet(PH_PLAN_SEEN_KEY) === day) return;
  lsSet(PH_PLAN_SEEN_KEY, day); trackFeature("phone_plan_shown");
}
// 開關下面那一個槽,同一時間一句:沒登入 ＞ 沒方案(這兩種由 phBlock 換掉整槽)＞ 開啟失敗 ＞ 待刪 ＞ 同步失敗 ＞ 同步中 ＞ 空。同步數字變的那幾次不念(PH_QUIET),開始、完成、失敗才念
function phStatus(mk) {
  const p = mk("p", "ph-status"); p.id = "ph-status"; p.setAttribute("role", "status");
  const s = PH.sync || {};
  if (PH_ERR) p.textContent = PH_ERR;
  else if (PH.pending) p.textContent = t("ph.pending");
  else if (PH.on && s.error) phRetryInto(p, s.total ? t("ph.syncFail", { n: s.done || 0, m: s.total }) : t("ph.syncFail0"), phRetry, "ph-retry");
  else if (PH.on && s.running && s.total) { p.textContent = t("ph.syncing", { n: s.done || 0, m: s.total }); if (PH_QUIET) p.setAttribute("aria-live", "off"); }
  p.hidden = !p.textContent;
  return p;
}
const phLive = () => (PH.mobileTurns || 0) + (PH.queued || 0) > 0;
const phHere = () => !!$("set-scrim") && !$("set-scrim").hidden && !!$("set-connect") && !$("set-connect").hidden;
function phFocus() { const sw = $("ph-sw"), f = sw && sw.disabled ? $("ph-plan-go") : sw; if (f) f.focus(); }   // 沒方案時關著的開關是停用的,焦點給〔看方案〕
/* 〔開啟〕〔打開〕留在框裡等、主鈕轉圈;等待中取消 = 放棄這次回應(PH_WAIT 換掉),不改畫面 */
function phCfDrop() { PH_WAIT = null; phRepaint(); phFocus(); }
async function phSet(on, o) {
  if (PH_BUSY) return false;
  const boxed = on && !!delCtx, keep = !!(o && o.keep), w = {};   // boxed:從框裡按的,關掉沒有框;keep:配對確認框,沒開成時框留著
  PH_WAIT = w; PH_BUSY = true; PH_ERR = "";
  if (boxed) delOkBusy(true);
  let r = null;
  try { r = await window.blave.relaySet(on); } catch (_) { r = null; } finally { PH_BUSY = false; }
  if (r && r.state) PH = r.state;
  const ok = !!(r && r.ok);
  if (w !== PH_WAIT) { phRepaint(); return false; }   // 等待中取消:這次回應丟掉
  PH_WAIT = null;
  const planless = !!(r && r.code === "PLAN_REQUIRED");
  const err = ok ? "" : t(planless ? "ph.plan" : r && r.code === "SIGNED_OUT" ? "mv.leadOut" : "ph.err");
  // 配對確認框:這次配對已經記成問過,框一關就不會再問。框留著、框內講、〔打開〕可以再按
  if (!ok && boxed && keep && delCtx) { delOkBusy(false); phBoxErr(err); return false; }
  PH_ERR = planless ? "" : err;   // 設定裡那一句由 PH.plan 畫
  if (boxed && delCtx) { delCtx.acted = true; delClose(false); }
  if (ok && on) await phPhonesReload(); else phRepaint();
  if (phHere()) phFocus();   // 設定沒開(配對確認框):焦點由 delClose 還給跳框前那一個
  return ok;
}
function phBoxErr(text) {
  let p = $("ph-box-err");
  if (!p) { p = document.createElement("p"); p.id = "ph-box-err"; p.className = "cf-block"; p.setAttribute("role", "status"); $("del-body").appendChild(p); }
  p.textContent = text;
}
// 開啟框與配對確認框共用的三段內文,第一段當 lede(主墨):權限範圍、上傳、不上傳
function phCfLead() { const lead = document.createElement("p"); lead.className = "cf-lede"; lead.textContent = t("ph.cf.1"); return lead; }
function phToggle(e) {
  if (!phShown() || !PH.signedIn || PH_BUSY) return;
  const opener = e && e.currentTarget;
  if (!PH.on) {
    confirmBox({ title: t("ph.cf.title"), lead: phCfLead(), lines: [t("ph.cf.2"), t("ph.cf.3")], ok: t("ph.cf.ok"), stay: true, opener, onOk: () => phSet(true), onCancel: phCfDrop });
    return;
  }
  confirmBox({ title: t("ph.off.title"), lines: phLive() ? [t("ph.off.live"), t("ph.off.del")] : [t("ph.off.del")], ok: t("ph.off.ok"), opener, onOk: () => phSet(false) });
}
/* 9b:帳號下有手機剛配對、這台關著(主行程 PH.ask,一次配對只給一次)→ 主視窗跳同意框。焦點預設〔不用〕(confirmBox 給取消鈕):
   這顆給下單權限,Enter 不該直接通過。配對時間距今久(電腦當時沒開或睡著,ask.late)標題帶配對時間,標題可換行、時間整塊掉下一行。
   任何框開著、視窗不在前面、正在開關時先不跳;狀態推來、別的確認框關掉、視窗回到前面時再試。框一出來就跟主行程說,之後不再問 */
let PH_ASK_BOX = null;   // 開著的配對確認框:{ id, drop }(drop = 換帳號、開關被別處打開時收框,不算〔不用〕)
function phAskMaybe() {
  const a = PH && PH.ask;
  if (!a || a.id === PH_ASKED || PH_BUSY || !phShown() || !PH.signedIn || PH.on) return;   // PH_ASKED:主行程收掉之前又推來的同一次
  if (document.visibilityState !== "visible" || [...document.querySelectorAll(".scrim")].some((x) => !x.hidden)) return;
  PH_ASKED = a.id;
  window.blave.relayAskShown(a.id).catch(() => {});   // 記不成:下次啟動可能再問一次
  trackFeature("phone_ask_shown");
  const box = { id: a.id, drop: false };
  let answered = false;
  const opener = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
  confirmBox({ title: t("ph.ask.title", { name: phName(a) }), lead: phCfLead(), lines: [t("ph.cf.2"), t("ph.cf.3")], cancel: t("ph.ask.no"), ok: t("ph.ask.ok"), stay: true, opener,
    onOk: async () => { if (answered) return; if (await phSet(true, { keep: true })) { answered = true; trackFeature("phone_ask_on"); } },
    onCancel: () => { PH_WAIT = null; if (PH_ASK_BOX === box) PH_ASK_BOX = null; if (answered || box.drop) return; answered = true; trackFeature("phone_ask_no"); window.blave.relayAskNo(a.id).catch(() => {}); } });
  PH_ASK_BOX = box;
  const tt = $("del-title"); tt.classList.add("cf-wrap");
  if (a.late && a.at) { const m = document.createElement("span"); m.className = "cf-when"; m.textContent = phDate(a.at); tt.append(" ", m); }
}
// 框開著時換了帳號、開關被打開、總開關關了:框收掉,不算〔不用〕(那支手機是上一個狀態的)
function phAskDrop(st) {
  if (!PH_ASK_BOX || (st.signedIn && !st.on && st.visible)) return;
  PH_ASK_BOX.drop = true; PH_ASK_BOX = null;
  if (delCtx) delClose(false);
}
/* 開關開著、帳號下剛配對了手機(主行程 PH.notice;spec account-session-revoke §3.3、設計 account-security-mails §7.3):
   輸入框上方一列,不自動消失;✕ 或〔到網站撤銷〕才收(主行程記掉、之後不再出同一批)。第一次畫出來跟主行程說,它打 prompt/seen。
   只在 id／支數／語言變了才重寫字:狀態每次推來都重寫的話,role="status" 會一直念。
   prompt/seen 一出現就送(spec §3.3);phone_new_shown 要等真的看得到(視窗在前面、聊天欄展開、那一列有畫出來)才記,每一批記一次 */
let PH_NOTICE_KEY = "", PH_NOTICE_CLOSED = "";   // CLOSED:剛按掉的那一批,主行程還沒推新狀態前又推來舊的也不重畫
const PH_NOTICE_SEEN_KEY = "ph_notice_counted";
function phNoticeVisible() {
  const box = $("ph-notice");
  return !!box && !box.hidden && document.visibilityState === "visible" && document.hasFocus() && !(typeof paneSt !== "undefined" && paneSt.chat.off) && box.offsetParent !== null;
}
function phNoticeTrack() {
  const n = PH && PH.notice;
  if (!n || PH_NOTICE_KEY.split("|")[0] !== n.id || lsGet(PH_NOTICE_SEEN_KEY) === n.id || !phNoticeVisible()) return;
  lsSet(PH_NOTICE_SEEN_KEY, n.id); trackFeature("phone_new_shown");
}
function phNoticePaint() {
  const box = $("ph-notice"); if (!box) return;
  let n = phShown() && PH.signedIn && PH.on ? PH.notice : null;
  if (n && n.id === PH_NOTICE_CLOSED) n = null;
  if (!n) {
    if (!box.hidden && box.contains(document.activeElement)) $("ta").focus();   // 那一列收掉了:焦點不能掉到 BODY
    box.hidden = true; PH_NOTICE_KEY = ""; return;
  }
  const key = n.id + "|" + n.more + "|" + LANG;
  if (key === PH_NOTICE_KEY && !box.hidden) return;
  const first = !PH_NOTICE_KEY.startsWith(n.id + "|");
  PH_NOTICE_KEY = key;
  const body = $("ph-notice-t"); body.textContent = "";
  box.hidden = false;   // 先讓 status 進可及樹再填字,出現時才會念一次
  requestAnimationFrame(() => {
    if (PH_NOTICE_KEY !== key) return;
    body.textContent = "";
    body.append(t(n.more > 0 ? "ph.newPhones" : "ph.newPhone", { name: phName(n), more: String(n.more) }));
    const web = document.createElement("button"); web.type = "button"; web.className = "btn-quiet ph-web"; web.textContent = t("ph.webRevoke");
    web.setAttribute("aria-label", t("ph.webRevoke.aria")); web.append(libExtIcon());
    web.addEventListener("click", () => { trackFeature("phone_new_revoke"); window.blave.openExternal(phWebUrl()); phNoticeClose(n.id); });
    body.append(" ", web);
    phNoticeTrack();
  });
  if (first) window.blave.relayNoticeShown(n.id).catch(() => {});
}
function phNoticeClose(id) {
  const box = $("ph-notice"), had = box.contains(document.activeElement);
  box.hidden = true; PH_NOTICE_KEY = ""; PH_NOTICE_CLOSED = id;
  if (had) $("ta").focus();
  window.blave.relayNoticeClose(id).catch(() => {});
}
$("ph-notice-x").addEventListener("click", () => { const n = PH && PH.notice; if (!n) return; trackFeature("phone_new_close"); phNoticeClose(n.id); });
document.addEventListener("visibilitychange", phAskMaybe);
window.addEventListener("focus", phAskMaybe);
document.addEventListener("visibilitychange", phNoticeTrack);
window.addEventListener("focus", phNoticeTrack);
document.addEventListener("visibilitychange", phPlanTrack);
async function phRetry() { if (PH_BUSY) return; PH_BUSY = true; try { PH = (await window.blave.relayRetry()) || PH; } catch (_) { /* noop */ } finally { PH_BUSY = false; } phRepaint(); }
function phBlock(mk) {
  if (!phShown()) return null;
  const wrap = mk("div", "ph"), row = mk("div", "sw-row ph-top"), lbl = mk("label", "sw-l");   // 同 mvBlock:不掛 for,點字不切開關
  const tl = mk("span", "set-tipl", t("ph.switch")); tl.id = "ph-l";
  const tip = mk("span", "tip", t("ph.tip")); tip.id = "ph-tip"; tip.setAttribute("role", "tooltip");   // 限制條件放 tooltip,不跟著開關狀態換字
  lbl.append(tl, tip); row.append(lbl);
  const out = !PH.signedIn, on = !out && PH.on === true, planless = !out && PH.plan === false;
  const sw = mk("button", "sw" + (on ? "" : " off")); sw.type = "button"; sw.id = "ph-sw";
  sw.setAttribute("role", "switch"); sw.setAttribute("aria-checked", on ? "true" : "false"); sw.setAttribute("aria-labelledby", "ph-l"); sw.setAttribute("aria-describedby", "ph-tip");
  sw.disabled = out || (planless && !on); sw.addEventListener("click", phToggle);
  row.append(sw); wrap.append(row);
  if (out) return wrap;   // 同 mvBlock:沒登入那一句在 connectPaint
  wrap.append(planless ? phPlanLead(mk) : phStatus(mk));
  // 主開關關著時整組不出。沒方案時有手機(或清單讀不到、要給重試)才出:配對不了,不叫人去配對
  if (on && (!planless || (PH_PHONES && (!PH_PHONES.ok || PH_PHONES.phones.length)))) wrap.append(phGroup(mk));
  return wrap;
}
if (typeof window.blave.onRelayState === "function") window.blave.onRelayState((st) => {
  if (!st) return;
  const was = PH; PH = st;
  if (typeof slotPaint === "function") slotPaint();
  if (JSON.stringify((was && was.phoneSids) || {}) !== JSON.stringify(st.phoneSids || {}) && typeof tabsPaint === "function") tabsPaint();
  const ws = (was && was.sync) || {}, s = st.sync || {};
  PH_QUIET = !!(ws.running && s.running);
  if (ws.running && !s.running && !s.error && s.synced) srSay(t("ph.syncedSay"));   // 同步完成:槽變空,只念一次
  if (!was || JSON.stringify(was) !== JSON.stringify(st)) phRepaint();
  phAskDrop(st);
  phAskMaybe();
  phNoticePaint();
});
phStateLoad().then(() => { phAskMaybe(); phNoticePaint(); });   // 開機時已經有一次沒問過的配對(電腦當時沒開):主視窗起來就問
/* 開著之後的下一步是拿手機開 App:兩個商店 QR(圖是 web footer 那兩張,靜態檔、不在 runtime 產生)。
   圖是透明底黑碼,暗色也固定白底才掃得到;商店名稱是給不能掃的人的替代路徑,所以圖 alt="" */
const MV_APP_IOS = "https://apps.apple.com/tw/app/blave/id6747014559";
const MV_APP_ANDROID = "https://play.google.com/store/apps/details?id=org.wuchi.blave.android";
function mvQr(mk) {
  const box = mk("div", "mv-qr");
  for (const ios of [true, false]) {
    const fig = mk("figure"), plate = mk("div", "qr-plate"), img = mk("img");
    img.src = ios ? "img/qr_ios.png" : "img/qr_android.png"; img.alt = ""; img.width = img.height = 112;
    plate.append(img);
    const go = mk("button", "btn-quiet", t(ios ? "mv.appIos" : "mv.appAndroid")); go.type = "button";
    go.addEventListener("click", () => { trackFeature(ios ? "app_link_ios" : "app_link_android"); window.blave.openExternal(ios ? MV_APP_IOS : MV_APP_ANDROID); });
    fig.append(plate, go); box.append(fig);
  }
  return box;
}
// 連點:前一次還沒回來就不再送(不用 disabled:按鈕一停用焦點就掉到 body)
let PRIV_BUSY = false;
async function privToggle() {
  if (PRIV == null || PRIV_BUSY) return;
  const want = !PRIV;
  PRIV_BUSY = true;
  try { PRIV = (await window.blave.telemetrySet(want)) === true; } catch (_) { /* noop */ } finally { PRIV_BUSY = false; }   // 沒切成:畫面維持原狀
  privPaint(); $("priv-sw").focus();
  srSay(PRIV ? t("priv.lead") : t("priv.kept"));
}
function privPaint() {
  const box = $("set-priv"); if (!box) return;
  const mk = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const had = box.contains(document.activeElement);
  box.textContent = "";
  const row = mk("div", "sw-row"), lbl = mk("label", "sw-l", t("priv.switch")); lbl.htmlFor = "priv-sw"; row.append(lbl);
  const sw = mk("button", "sw" + (PRIV ? "" : " off")); sw.type = "button"; sw.id = "priv-sw";
  sw.setAttribute("role", "switch"); sw.setAttribute("aria-checked", PRIV ? "true" : "false");
  sw.disabled = PRIV == null; sw.addEventListener("click", privToggle);
  row.append(sw); box.append(row);
  const off = PRIV === false;
  if (!off) box.append(mk("p", "priv-lead", t("priv.lead")));
  const two = mk("div", "priv-two");
  { const col = mk("div"), ul = mk("ul"); col.append(mk("h6", "", t("priv.never.h")));
    PRIV_NEVER.forEach((k) => ul.append(mk("li", "", t(k)))); col.append(ul); two.append(col); }
  { const col = mk("div"); col.append(mk("h6", "", off ? t("priv.collect.hOff") : t("priv.collect.h")));
    PRIV_COLLECT.forEach(([gh, keys]) => {
      const g = mk("div", "priv-g"), ul = mk("ul"); g.append(mk("p", "priv-gh", t(gh)));
      keys.filter((k) => (k !== "priv.c.feat.17" || (typeof udOn === "function" && udOn())) && (k !== "priv.c.feat.20" || (typeof teamOn === "function" && teamOn())) && (!["priv.c.feat.28", "priv.c.feat.29", "priv.c.feat.30"].includes(k) || (typeof TV !== "undefined" && TV.draw === true))).forEach((k) => ul.append(mk("li", "", t(k)))); g.append(ul); col.append(g);   // 第 17 條是資料頁、第 20 條是團隊、第 28、29、30 條是 TradingView 圖表與開著的網頁:各自的總開關關著不列
    });
    two.append(col); }
  box.append(two, mk("p", "priv-fine", off ? t("priv.kept") : t("priv.fine")));
  if (typeof errPrivBlock === "function") box.append(errPrivBlock(mk));   // 錯誤回報另一塊(renderer/errreport.js),不歸上面的開關管
  /* 隱私權政策的入口(法遵稽核):政策 §9.1 叫人到這一頁關遙測(安裝識別碼在 設定 › 一般 › 關於),這一頁要能連回那份政策 */
  const legal = mk("p", "set-legal"), pl = mk("button", "btn-quiet", t("legal.privacy")); pl.type = "button"; pl.id = "priv-legal";
  pl.addEventListener("click", () => window.blave.openExternal(legalUrl("privacy_policy")));
  legal.append(pl); box.append(legal);
  if (had) sw.focus();
  setFocusGuard();
}
/* 設定 › 連結(手機 App 查看)。分類鈕跟著平台旗標出不出:旗標是發佈層級的,同一版本裡固定,不隨用戶狀態增減(canon › modal 內分類欄) */
function connectCatSync() {
  const b = document.querySelector('.set-cat[data-set-cat="connect"]'); if (!b) return;
  b.hidden = !mvShown() && !phShown();   // 手機查看與手機對話各有自己的旗標,有一個開就要這一類
  if (b.hidden && b.getAttribute("aria-current") === "true") setCat("display");
}
function connectOutLead(mk) {
  const lead = mk("p", "priv-lead", t("mv.leadOut")), go = mk("button", "btn-quiet", t("mv.goLogin")); go.type = "button";
  go.addEventListener("click", () => setCat("plan")); lead.append(go); return lead;
}
function connectPaint() {
  const box = $("set-connect"); if (!box) return;
  const mk = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const had = box.contains(document.activeElement), fid = had && document.activeElement.id;   // 整塊重畫:焦點照 id 還回去(開關、配對、各列的鈕都有 id)
  box.textContent = "";
  const mv = mvBlock(mk), ph = phBlock(mk);
  if ((mv && !MV.signedIn) || (ph && !PH.signedIn)) box.append(connectOutLead(mk));   // 沒登入:兩個開關都停用,原因在上面講一次
  if (mv) box.append(mv);
  if (ph) box.append(ph);   // 手機查看在上、手機對話在下;組間 32 不畫線
  if (had) { const f = [fid && $(fid), $("ph-sw"), $("ph-plan-go"), $("mv-sw")].find((x) => x && !x.disabled); if (f) f.focus(); }
  phPlanTrack();
  setFocusGuard();
}
/* 「一般」頁最下面的「關於」一行 + 聊天輸入列右上那一格 + 選單列那一行(proposal-desktop-update-flow-v4 §2–§4)。
   全 app 只有三個可見狀態:(a) 沒有東西 (b)「重新啟動以完成更新」= app 新版已暫存好(updater.js ready;下單中是 blocked,鈕不出、
   只在關於列寫「結束 Blave 時安裝」)(c)「更新中…」= 雲端主機正在換檔(報告的 workspace_update.state = applying)。
   雲端那半仍由本機 agent 經 MCP 去做(Wei 09-22:app 不得觸發雲端 agent 回合)。關於分兩行(0.1.15,10-04 一按「檢查更新」就把
   真錢下單中的雲端主機更新並重啟):第一行只管電腦版,「檢查更新」= app 重查 + 雲端唯讀刷新,永遠不送訊息;第二行是雲端主機,
   「更新雲端主機」才在本機聊天送那一句固定的話(up.c.msg),自動下單可能在跑時先問。報告還沒有 workspace_update 欄位之前,
   (c) 由那一回合推得(送出的那一回合在跑、或之後碰過雲端的回合在跑),事後那一行由版號追上推得(只有 from → to)。
   決策全在 upPlan / upDoneLine(純函式,tests/check_shell_settings.js 直接跑);upPaint 只照它畫。 */
/* 0.1.60(spec cloud-workspace-update-command-0160 §4):報告帶 can_ws_update 的主機,「更新雲端主機」改送機器直接指令 workspace_update,
   不開任何回合(session.direct)。這一次的結果用狀態轉移認(M8):按下當下報告裡那一份的 ts = prevTs,之後第一份 ts 不同的終態就是這次的,
   不拿機器時鐘(秒)跟電腦時鐘(毫秒)比。認到了記 wuResult = 那份的 ts,失敗那一行只對它講。舊 runtime 照舊走本機回合那條 */
var UPD = { cloudSid: null, turnCloud: false, session: null, lagCv: null, done: null, wuResult: null, sayTo: null };   // cloudSid = 送「更新雲端主機」那一條(別條先結束不收它的);sayTo = 結果行只寫進的那一條對話(按下當下的分頁)
const UP_SESSION_IDLE_MS = 30 * 60000;   // 更新期間 30 分鐘沒有回合就結束(兜底)
const UP_DIRECT_MAX_MS = 60 * 60000;   // 直接指令那條的兜底:機器端最長約 57 分鐘(F 兩輪＋P＋A＋A2),比它長才收
/* 更新期間裡最後一個回合結束滿 3 分鐘(> 雲端 2 分鐘一次的回報,成功的更新這時一定已經回報),再按「更新雲端主機」而雲端仍落後 = 上一次沒成功:
   允許重送。不然讀不到最新版號(lv null)時更新期間只能等 30 分鐘閒置才結束,這段時間按了沒有任何反應(設計複稽核 R4) */
const UP_RETRY_MS = 3 * 60000;
/* 每次畫之前看一眼雲端:更新期間什麼時候結束、版號追上時記一筆給事後那一行的退路。純函式(只改 mem)。
   cloud = snapshot 的 cloud 那一塊;stale = 報告說重開後沒能確認停住(版號一樣也算落後) */
function upObserve(mem, cloud, stale, cloudTurn, now, wu) {
  const c = cloud || {}, cv = c.config_version || null, lv = c.latest_config_version || null;
  const lag = !!(cv && lv && cv !== lv) || !!stale, caughtUp = !!(cv && lv && cv === lv) && !stale;
  const endSession = () => { mem.session = null; mem.cloudSid = null; };
  // 這一次等不到結果就收掉(出了新一版、兜底逾時):結果行要寫進的那一條也放掉,之後別處發起的更新不寫進它(稽核 release-0160-e P2)
  const giveUp = () => { endSession(); mem.sayTo = null; };
  const s = mem.session;
  if (s && s.direct && wu && wu.ts != null && wu.ts !== s.prevTs) {
    if (wu.state === "applying") s.sawApplying = true;
    // 終態而且不是按下當下那一份:這次的結果(漏掉 applying 的快速失敗也算)
    else { mem.wuResult = wu.ts; endSession(); }
  }
  if (mem.session && cloudTurn && !mem.session.direct) mem.session.lastTurnAt = now;
  if (lag) { mem.done = null; if (cv) mem.lagCv = mem.lagCv || cv; }
  if (caughtUp) {
    if (mem.session || (mem.lagCv && mem.lagCv !== cv)) mem.done = { from: (mem.session && mem.session.fromCv) || mem.lagCv || null, to: lv };
    if (mem.session) endSession();
    mem.lagCv = null;
  }
  if (mem.session && lv && mem.session.nv && lv !== mem.session.nv) giveUp();   // 出了更新一版:這一次的結果不拿來判下一版
  // 兜底:舊路 30 分鐘沒有回合;直接指令那條沒有回合、不看 cloudTurn,60 分鐘(比機器端最長的一輪長)
  if (mem.session && mem.session.direct ? now - mem.session.startAt > UP_DIRECT_MAX_MS
    : mem.session && !cloudTurn && now - (mem.session.lastTurnAt || mem.session.startAt) > UP_SESSION_IDLE_MS) giveUp();
  return mem;
}
/* 雲端是「沒有主機」或「啟動中」= 舊主機已經不在了:之前記的落後、追上、更新期間都是那台的事,清掉——
   不清的話新開的主機一跑起來就被當成「已更新到」。停機(同一台)與讀不到不清。 */
function upMachineGone(mem, kind) {
  if (kind === "none" || kind === "starting") Object.assign(mem, { lagCv: null, done: null, session: null, cloudSid: null, sayTo: null });
  return mem;
}
const UP_WU_STATES = ["applying", "done", "failed"], UP_WU_OUTCOMES = ["updated", "up_to_date", "restart_failed", "restart_deferred", "stopped", "error", "partial"];
/* 報告的 workspace_update(manager/update_workspace.py apply 寫 state/workspace_update.json,runtime/portfolio_reporter.py 一天內原樣轉出;§5-3):
   { state: applying|done|failed, outcome, from, to, restarted, reason, replaced_changed: [paths], backup_dir, restart_stopped, ts }。
   done = 檔已在磁碟上(含 restart_failed / restart_deferred:restarted false + reason);failed = stopped / error / partial(帶 reason)。
   雲端那台機器上的策略碼寫得進去的東西 = 不可信輸入:只取認得的形狀、字串截長;畫面一律 textContent。
   backup_dir 會被「查看」原樣塞進送給本機 agent 的訊息,所以只認腳本產出的形狀 .official-backup/<VERSION_RE>-<UTC 時間>(不合就當沒有,那一行就不出「查看」);
   reason 只認一個值:kucoin_self_wired(他自己接的 KuCoin 會被換掉,再按也一樣;manager/update_workspace.py),其他不讀 */
const UP_WU_DIR_RE = /^\.official-backup\/[A-Za-z0-9._-]{1,40}-\d{8}T\d{6}Z\/?$/;
function upWu(report) {
  const w = report && report.workspace_update;
  if (!w || typeof w !== "object" || UP_WU_STATES.indexOf(w.state) < 0) return null;
  const str = (v, n) => (typeof v === "string" && v ? v.slice(0, n) : null);
  return { state: w.state, outcome: UP_WU_OUTCOMES.indexOf(w.outcome) >= 0 ? w.outcome : null, to: str(w.to, 40), restarted: w.restarted === true,
    replaced: Array.isArray(w.replaced_changed) ? w.replaced_changed.length : 0, dir: typeof w.backup_dir === "string" && UP_WU_DIR_RE.test(w.backup_dir) ? w.backup_dir : null,
    restartStopped: w.restart_stopped === true, kucoinSelf: w.reason === "kucoin_self_wired", ts: typeof w.ts === "number" ? w.ts : str(w.ts, 40) };
}
/* o:{ up(updater 狀態), cloud(雲端 snapshot 的 cloud 那一塊), kind(envCloudKind), localTurn(只管第一行:更新會重開 app), cloudTurn(只管第二行), mem(UPD), now, cloudStale, wu(upWu), checking(按了檢查更新、還沒回來),
   exec(upExec(雲端), cloudBusy(按了更新雲端主機、還在刷新) }
   回 { slot, row: { segs, status }, link, spin, cloudLag, cloud }。字一律回 [key, vars]。
   slot = null | { kind: "restart" | "applying", disabled, ask? };link = { kind: "check" | "restart", disabled, ask? }(ask = 下單中,按了先問,字尾「…」)
   cloud = null(沒有第二行)| { segs, status, link: null | { kind: "cloud", disabled, spin, ask } } */
function upPlan(o) {
  const st = o.up || {}, ph = st.phase, mem = o.mem || {}, c = o.cloud || {}, wu = o.wu || null, turn = !!o.localTurn, cloudTurn = !!o.cloudTurn;
  const cv = o.kind === "running" ? c.config_version || null : null, lv = c.latest_config_version || null;
  // config_supports_wf === false 也算落後:api 讀不到最新版號(lv null)時,樣本外驗證的落後態〔去更新〕→「檢查更新」才有出口(稽核 P2-5)
  const cloudLag = o.kind === "running" && (!!(cv && lv && cv !== lv) || !!o.cloudStale || c.config_supports_wf === false);
  // (c):報告說正在換檔;沒有那個欄位時由本機那一回合推得(檢查更新送出的那一回合在跑、或更新期間內碰過雲端的回合在跑)
  const direct = !!(mem.session && mem.session.direct);
  const applying = !!(wu && wu.state === "applying") || (direct && (o.now || 0) - mem.session.startAt < UP_RETRY_MS)
    || (!direct && cloudTurn && !!mem.session && (!!mem.cloudSid || !!mem.turnCloud));
  // (b):Squirrel 已暫存好(updater 的 publicState 每次都重看 isTrading:下單中是 blocked)。回合在跑時不能重開(會把它斷掉)。
  // 下單中也照出(0.1.10):ask = 按了主行程會先問、確認後收工再裝,字尾接「…」
  const ready = ph === "ready" || ph === "blocked", ask = ph === "blocked";
  // 已按了確認、主行程正在收工 / 安裝(st.restarting):那一格與關於列的連結都換「重新啟動中…」、停用
  const restarting = !!st.restarting;
  const slot = restarting ? { kind: "restarting", disabled: true } : applying ? { kind: "applying", disabled: false } : ready ? { kind: "restart", disabled: turn, ask } : null;
  // 第一行只講電腦版:雲端落後、換檔中都不影響它
  const segs = [];
  if (st.current) segs.push(["up.row.app", { av: st.current }]);
  let status = null;
  if (ready) status = ["up.row.ready"];
  else if (ph === "error" && st.error === "INSTALL_FAILED") status = [o.win ? "up.installFailed.win" : "up.installFailed", { nv: st.version || "" }];
  // 在唯讀位置暫存失敗(updater stuck):這一輪不再查,連結換成「移到應用程式」
  else if (ph === "error" && st.error === "MOVE_NEEDED") status = ["up.moveNeeded", { nv: st.version || "" }];
  /* 「已是最新版」只在查過之後才接上:啟動後 30 秒(updater FIRST_CHECK_MS)才第一次查,checkedAt 只有 update-not-available 會寫;
     檢查中沿用上一次的結論(圓環在連結上);上一次是失敗(st.failed)就先不講結論 */
  else if ((ph === "idle" || (ph === "checking" && !st.failed)) && st.checkedAt > 0) status = ["up.row.latest"];
  else if (ph === "downloading" || ph === "staging") status = ["up.row.downloading"];   // 這時按檢查更新不會查(updater check 回 false),不講就是沒反應
  else if (ph === "error") status = ["up.row.checkFail"];
  const spin = !!(o.checking || ph === "checking");
  const move = ph === "error" && st.error === "MOVE_NEEDED";
  // move:搬移會重開 app,回合在跑時同「重新啟動」是鎖(點了講原因)
  const link = restarting ? { kind: "restarting", disabled: true } : ready ? { kind: "restart", disabled: turn, ask } : move ? { kind: "move", disabled: turn } : { kind: "check", disabled: spin };
  /* 第二行(雲端主機):只在主機在跑或停機時出現。版號讀不到(舊機器 / api 快取 null)不印「雲端主機 null」;
     重開沒能確認停住而版號一樣(cloudStale)不寫有新版,連結照出。
     ask:自動下單在跑、重開沒能確認停住(含模擬)、或讀不到下單狀態 → 按了先問;已暫停 / 停了 / 沒連帳戶才直接送。
     停用一定講原因(canon Disabled):對著雲端的回合在跑(cloudTurn)→ aria-disabled,點了講原因(busy.js);刷新中 → 16/2 圓環;送出後前 3 分鐘(UP_RETRY_MS,上一次還沒回報)
     不出連結、寫「更新中…」,滿 3 分鐘還落後才把連結放回來(重送) */
  let cloud = null;
  if (o.kind === "stopped") cloud = { segs: [["up.row.cloudOff"]], status: null, link: null };
  else if (o.kind === "running" && (cv || cloudLag)) {
    const csegs = [cv ? ["up.row.cloud", { cv }] : ["up.row.cloudName"]];
    if (applying) cloud = { segs: csegs, status: ["up.row.applying"], link: null };
    else if (!cloudLag) cloud = { segs: csegs, status: ["up.row.latest"], link: null };
    else if (!direct && !cloudTurn && !!mem.session && (o.now || 0) - (mem.session.lastTurnAt || mem.session.startAt) < UP_RETRY_MS) cloud = { segs: csegs, status: ["up.row.applying"], link: null };
    else {
      // 直接指令那條(o.direct = 報告 can_ws_update)不開回合,對著雲端的回合在跑也不鎖;舊路照舊鎖
      cloud = { segs: csegs, status: cv && lv && cv !== lv ? ["up.row.cloudNew", { lv }] : !lv && c.config_supports_wf === false ? ["up.row.cloudNewBare"] : null,
        link: { kind: "cloud", disabled: (!o.direct && cloudTurn) || !!o.cloudBusy, spin: !!o.cloudBusy, ask: ["halted", "dead", "noaccount"].indexOf(o.exec) < 0 } };
    }
  }
  return { slot, row: { segs, status }, link, spin, cloudLag, cloud };
}
/* 側欄左下的更新膠囊(spec desktop-update-pill §3):只看 updater 自己的 phase,不讀 upPlan 的 slot(雲端更新中時 slot 會蓋掉它)。
   o:{ up(updater 狀態,含 restarting), localTurn(本機回合在跑) }。回 { show, kind, ask, disabled },裝不上的位置多一個 move:
   kind = ready(可按,開 §4.1)| trading(下單中:字尾「…」,按了由主行程開 §4.2)| move(裝不上的位置,只認 MOVE_NEEDED:走搬移那條路)|
   busy(回合中:aria-disabled,點了講原因)| restarting(停用)
   ask = 下單中(blocked;move 看 st.trading);disabled = busy 或 restarting */
function upPillPlan(o) {
  const st = (o && o.up) || {}, ph = st.phase;
  if (st.restarting) return { show: true, kind: "restarting", ask: false, disabled: true };
  if (ph === "error" && st.error === "MOVE_NEEDED") return { show: true, kind: o.localTurn ? "busy" : "move", ask: st.trading === true, disabled: !!o.localTurn, move: true };
  if (ph !== "ready" && ph !== "blocked") return { show: false, kind: null, ask: false, disabled: false };
  const ask = ph === "blocked";
  if (o.localTurn) return { show: true, kind: "busy", ask, disabled: true };
  return { show: true, kind: ask ? "trading" : "ready", ask, disabled: false };
}
/* 事後那一行(§3):做完那一刻在聊天講一次,不進關於列。回 { key(講過就不再講), head, tail, view: null | "local" | "cloud", dir } 或 null。
   報告有 workspace_update:done 依 outcome 講——updated + 主機暫停中(restart_stopped;gated 重啟時 restarted 也會是 true,暫停那句優先——用戶得知道仍沒在下單)
   / 重啟了 / 只換了檔;restart_deferred = 等這筆單完成後
   再說一次「更新」就會重啟(還沒有機器端的 timer,不能講「主機會自己再試」);restart_failed = 重啟沒成;up_to_date 不講;換掉了改過的官方檔就接一句(帶「查看」)。
   failed(stopped / error / partial)沒有 §3 的句子:不講(P3,agent 那一回合已經講過)。沒有那個欄位:只剩版號追上推得的「已更新到 {cv}」。 */
function upDoneLine(wu, mem) {
  if (wu && wu.state === "done" && wu.outcome && wu.outcome !== "up_to_date") {
    const key = "wu:" + (wu.ts != null ? wu.ts : wu.to || wu.outcome);
    const head = wu.outcome === "restart_deferred" ? ["up.done.restartDeferred"] : wu.outcome === "restart_failed" ? ["up.done.restartFailed"]
      : !wu.to ? null : wu.restartStopped ? ["up.done.paused", { cv: wu.to }] : wu.restarted ? ["up.done.cloudRestarted", { cv: wu.to }] : ["up.done.cloud", { cv: wu.to }];
    if (!head) return null;   // updated 卻沒帶版號:不印「更新到 null」
    const tail = wu.replaced > 0 && wu.dir ? ["up.done.replaced", { n: wu.replaced, dir: wu.dir }] : null;
    return { key, head, tail, view: tail ? "cloud" : null, dir: wu.dir };
  }
  // 失敗只對這次按的那一次講(直接指令那條認到的結果,M3):stopped = 什麼都沒動;partial / error / 沒有 outcome = 可能動了一部分。
  // 開 app 時報告裡就有的舊 failed、舊路(agent 在聊天講過了)都不講
  if (wu && wu.state === "failed" && mem && mem.wuResult != null && wu.ts === mem.wuResult)
    return { key: "wu:" + wu.ts, head: [wu.outcome !== "stopped" ? "up.done.failedPartial" : wu.kucoinSelf ? "up.done.kucoinSelf" : "up.done.failedNone"], tail: null, view: null, dir: null };
  if (!wu && mem && mem.done && mem.done.to) return { key: "v:" + mem.done.to, head: ["up.done.cloud", { cv: mem.done.to }], tail: null, view: null, dir: null };
  return null;
}
/* 左下第一格的「雲端主機有新版」點(設計師 spec cloud-update-dot-0160 §1):關於列第二行有〔更新雲端主機〕、狀態字寫著有新版,
   而且這一版還沒看過。key = 最新版號;讀不到就 "bare:"+現版號。鈕被鎖照亮;換檔中、送出後 3 分鐘內、cloudStale(版號一樣)不亮 */
function upDotPlan(p, seen) {
  const c = p && p.cloud, st = c && c.status;
  if (!c || !c.link || !st || (st[0] !== "up.row.cloudNew" && st[0] !== "up.row.cloudNewBare")) return { on: false, key: null };
  const seg = (c.segs || []).find((x) => x[0] === "up.row.cloud"), cv = seg && seg[1] && seg[1].cv ? seg[1].cv : "";
  const key = st[0] === "up.row.cloudNew" && st[1] && st[1].lv ? st[1].lv : "bare:" + cv;
  return { on: seen !== key, key };
}
const UP_DOT_SEEN_KEY = "cloud_upd_dot_seen";   // 看過的那一版(照裝置存,同 ws_upd_said)
function upDotNow() { try { return upDotPlan(upNow(), lsGet(UP_DOT_SEEN_KEY)); } catch (_) { return { on: false, key: null }; } }   // 開機第一次畫時 trade.js 還沒載入
/* 看過 = 設定 › 一般真的畫出來那一幀,點也還亮著。設定還在開(setOpen 還沒回來)就等它回來:planOpen 會在那之後切走,
   路過一般不算看過 */
function upDotSeen() {
  const check = (n) => {
    if (SET_OPENING && n < 100) { setTimeout(() => check(n + 1), 30); return; }
    const pane = document.querySelector('.set-pane[data-set-cat="display"]'), d = upDotNow();
    if (!d.on || !pane || pane.hidden || $("set-scrim").hidden || pane.offsetParent === null) return;
    lsSet(UP_DOT_SEEN_KEY, d.key);
    amFirstPaint(); if (amIsOpen()) amPaint();
  };
  requestAnimationFrame(() => setTimeout(() => check(0), 0));
}
/* app 換版後第一次啟動、蓋過改動(主行程 syncOfficialOnUpdate 只在那時給):同 §3 的格式,「開啟資料夾」開 Finder */
function upBackupLine(st) {
  const bk = st && st.backup;
  if (!(bk && Number.isInteger(bk.n) && bk.n > 0 && typeof bk.dir === "string")) return null;
  return { key: "bk:" + bk.dir, head: ["up.backup", { av: st.current || "", n: bk.n, dir: bk.dir }], tail: null, view: "local", dir: bk.dir };
}
/* 把一句話畫進節點:vars 裡列在 mono 的值包成 .mono(版號、路徑),{view} 的位置放鈕。值先換成記號、最後才放值——
   雲端來的字串(路徑)裡就算長得像 {cv} 也不會被再替換一次 */
function upRich(host, key, vars, opt) {
  const o = opt || {}, mono = o.mono || [], v = { view: "\uE002" };   // 記號用私用區字元:不會出現在正常文字裡
  mono.forEach((k, i) => { if (vars && k in vars) v[k] = "\uE000" + i + "\uE001"; });
  Object.keys(vars || {}).forEach((k) => { if (!(k in v)) v[k] = vars[k]; });
  t(key, v).split(/(\uE000\d+\uE001|\uE002)/).forEach((piece) => {
    if (piece === "\uE002") { if (o.view) host.append(o.view); }
    else if (piece.charCodeAt(0) === 0xE000) { const sp = document.createElement("span"); sp.className = "mono"; sp.textContent = String((vars || {})[mono[+piece.slice(1, -1)]]); host.append(sp); }
    else if (piece) host.append(piece);
  });
}
var CS_BOOTED = false;   // 對話接回之後才講事後那一行,不然 csOpen 清聊天時會一起清掉
const UP_SAID_KEY = "ws_upd_said";   // 講過的記號(localStorage:報告的 done 會停留到下一次更新,重開 app 不重講)
function upSayLines(cst) {
  if (!CS_BOOTED) return;
  let said = []; try { said = JSON.parse(lsGet(UP_SAID_KEY) || "[]"); } catch (_) { said = []; }
  if (!Array.isArray(said)) said = [];
  const lines = [upBackupLine(UP), cst && envCloudKind(cst) === "running" ? upDoneLine(upWu(cst.report), UPD) : null];
  lines.forEach((L, i) => {
    if (!L || said.indexOf(L.key) >= 0) return;
    said.push(L.key); lsSet(UP_SAID_KEY, JSON.stringify(said.slice(-20)));
    if (i === 0) { upSayLine(L, null); return; }
    /* 雲端更新的結果行只寫進按〔更新雲端主機〕當下那一條對話(Wei 11-23):別的分頁不出;那一條已關掉、或這台電腦沒記到是哪一條
       (別台電腦／網頁發起、重開 app 前發起的)就不寫——不改寫到別的分頁。寫過就放掉,之後別處發起的更新不再寫進它 */
    const T = upSayTab(UPD.sayTo); UPD.sayTo = null;
    if (T) upSayLine(L, T);
  });
}
function upSayTab(sid) {
  if (!sid || typeof CS === "undefined") return null;
  const T = CS.tabs.get(sid);
  return T && !T.dead && !T.closed && CS.order.includes(sid) ? T : null;
}
/* 那一行記著 key 與參數(不是畫好的字):切語言時 applyStatic → upRelang 照現在的語言重畫(0.1.11 Windows 真機:切 en 後還是中文) */
const UP_LINE_OF = new WeakMap();
function upPaintLine(el, L) {
  el.textContent = "";
  let view = null;
  if (L.view) { view = document.createElement("button"); view.type = "button"; view.className = "btn-quiet"; view.textContent = t(L.view === "local" ? "up.backup.open" : "up.done.view"); view.addEventListener("click", () => upView(L)); }
  upRich(el, L.head[0], L.head[1], { mono: ["cv", "av", "n", "dir"], view });
  if (L.tail) { if (LANG !== "zh") el.append(" "); upRich(el, L.tail[0], L.tail[1], { mono: ["n", "dir"], view }); }
}
// T = 寫進哪一條對話(null = 眼前這條);不是眼前那條就只放進它的節點,不唸、不捲眼前的聊天
function upSayLine(L, T) {
  const el = document.createElement("div"); el.className = "msg sys";
  UP_LINE_OF.set(el, L);
  upPaintLine(el, L);
  if (T && T !== CS.cur) { T.el.appendChild(el); return; }
  srSay(el.textContent);
  (T ? T.el : chatEl()).appendChild(el); busyPin(); scrollChat();
}
function upRelang() { document.querySelectorAll("#chat-scroll .msg.sys").forEach((el) => { const L = UP_LINE_OF.get(el); if (L) upPaintLine(el, L); }); }
/* 「查看」:本機備份 → 主行程開 Finder(路徑由主行程算,畫面不交路徑);雲端備份 → 在本機聊天送一句固定的話請這台電腦的 agent 列出
   (本機回合,不碰雲端 agent);從別處送一句話(csSendAway):眼前這條在跑就開新分頁送 */
function upView(L) {
  if (L.view === "local") { window.blave.updateShowBackup(); return; }
  csSendAway(t("up.done.viewMsg", { dir: L.dir || "" }), { viewing: { env: "cloud" }, src: "button" });
}
function upLocalTurn() { try { return typeof csAnyTurn === "function" ? csAnyTurn() : running === true; } catch (_) { return false; } }   // 任何分頁有回合:更新會重開 app(機器層級)。app.js 還沒跑到 `let running` 那一行時讀它會丟 TDZ
function upCloudTurn() { try { return typeof csCloudTurn === "function" ? csCloudTurn() : null; } catch (_) { return null; } }   // 開機第一次畫時 chattabs.js 還沒載入(同 upLocalTurn)
var UP_CHECKING = false;   // 按了「檢查更新」、兩邊都還沒回來:連結上是圓環
var UP_CLOUD_BUSY = false;   // 按了「更新雲端主機」、刷新還沒回來:那顆停用,不重複送
/* 更新會重啟每個帳戶的下單:雲端有好幾個帳戶時,有一個在下單(或正在等它起來)就算在跑,每個都停著或暫停才不算。
   雲端回報沒有每個帳戶的對帳器,trExecState 只看得到原本那個帳戶的;整台暫停、重開停住、讀不到照它 */
function upExec(cst) {
  const s = trExecState(cst), r = cst && cst.report;
  if ((s !== "running" && s !== "dead") || !Array.isArray(r.trade_accounts) || r.trade_accounts.length < 2) return s;
  if (trAcctList(r).some((a) => (trAcctUp(r, a) || trAcctStartKind(r, a)) && !(a.halt && a.halt.halted))) return "running";
  return s === "running" ? "halted" : s;
}
function upNow() {
  const cst = TR_BAGS.cloud.st, kind = cst ? envCloudKind(cst) : "loading";
  // 主機在跑、但回報不新鮮(連不上 / 429 / 睡醒太久沒同步:cloud.js 留著舊畫面、alive=false):裡面的「已暫停」「對帳器沒在跑」
  // 都不能信(用戶可能已在 web / TG 恢復下單),一律當讀不到 → 更新雲端主機先問
  const exec = !cst ? "loading" : kind === "running" && !cst.alive ? "unknown" : upExec(cst);
  return upPlan({ up: UP, cloud: (cst && cst.cloud) || null, kind, localTurn: upLocalTurn(), cloudTurn: !!upCloudTurn(), mem: UPD, now: Date.now(),
    cloudStale: !!(cst && trRestartUnconfirmed(cst.report)), wu: kind === "running" ? upWu(cst.report) : null, checking: UP_CHECKING,
    exec, cloudBusy: UP_CLOUD_BUSY, direct: upDirect(cst), win: window.blave.platform === "win32" });
}
// 主機的 runtime 收得下 workspace_update(報告 can_ws_update;舊 runtime 沒有這一欄 → 照舊走本機回合那條)
function upDirect(cst) { return !!(cst && cst.report && cst.report.can_ws_update === true); }
/* 一回合結束了(turn-end 叫;回合出錯 / 沒回覆 / 分類過的錯誤都算 fault)。只管更新期間內的回合。
   回合出錯、或整回合沒碰雲端主機:什麼都沒換,更新期間到此為止(之後無關的回合不再被畫成更新中);
   碰了雲端、正常結束:立刻強制問一次雲端(主機已回報就不必等下一輪輪詢),期間留到版號追上 / 30 分鐘沒回合 */
function upTurnEnded(faulted) {
  if (!UPD.cloudSid && !UPD.session) return;
  if (UPD.session && UPD.session.direct) return;   // 直接指令那條沒有回合:別的回合結束不收它
  if (UPD.cloudSid && UPD.cloudSid !== sessionId) return;   // 結束的是別條:更新那一輪還在跑,不收它的(turnCloud 是那一條自己的)
  const touched = UPD.turnCloud;
  UPD.cloudSid = null; UPD.turnCloud = false;
  if (faulted || !touched) { UPD.session = null; return; }
  if (window.blave && typeof window.blave.cloudRefresh === "function") window.blave.cloudRefresh().catch(() => {}).then(() => { ENV.cloudDirty = true; if (typeof trPoll === "function") trPoll(); });
}
function upPaint() {
  const cst = TR_BAGS.cloud.st, kind = cst ? envCloudKind(cst) : "loading";
  if (cst) upMachineGone(UPD, kind);
  if (kind === "running") upObserve(UPD, cst.cloud, trRestartUnconfirmed(cst.report), !!upCloudTurn(), Date.now(), upWu(cst.report));
  const p = upNow();
  // 關於那一行:段與段之間半形「 · 」,版號 mono;狀態字不換色
  const line = $("set-up-line"); line.textContent = "";
  p.row.segs.concat(p.row.status ? [p.row.status] : []).forEach((s, i) => { if (i) line.append(" · "); upRich(line, s[0], s[1], { mono: ["av", "cv", "nv"] }); });
  // 右邊那個文字連結:檢查更新 / 重新啟動以完成更新;檢查中是 16/2 圓環(被按的控件自己的回饋),不寫「檢查中」
  const btn = $("set-up-btn"); btn.textContent = ""; btn.dataset.kind = p.link.kind;
  if (p.spin) { const sp = document.createElement("span"); sp.className = "spin16"; sp.setAttribute("aria-hidden", "true"); btn.append(sp); btn.setAttribute("aria-label", t("up.check")); }
  else { btn.append(p.link.kind === "restarting" ? t("up.restarting") : p.link.kind === "restart" ? t("up.restart") + (p.link.ask ? "…" : "") : p.link.kind === "move" ? t("tm.move.go") + "…" : t("up.check")); btn.removeAttribute("aria-label"); }
  // 回合在跑時的「重新啟動以完成更新」「移到應用程式」是鎖(busy.js):aria-disabled,點了講原因;重新啟動中那一格照舊 disabled
  const upBusy = (p.link.kind === "restart" || p.link.kind === "move") && !!p.link.disabled;
  btn.disabled = !!p.link.disabled && !upBusy; busyLock(btn, upBusy); btn.title = upBusy ? t("busy.update") : "";
  // 第二行:雲端主機(版號 · 狀態 + 「更新雲端主機」;會先問時字尾「…」)
  const crow = $("set-upc"), cline = $("set-upc-line"), cbtn = $("set-upc-btn");
  crow.hidden = !p.cloud; cline.textContent = "";
  if (p.cloud) p.cloud.segs.concat(p.cloud.status ? [p.cloud.status] : []).forEach((s, i) => { if (i) cline.append(" · "); upRich(cline, s[0], s[1], { mono: ["cv", "lv"] }); });
  const cl = p.cloud && p.cloud.link;
  cbtn.hidden = !cl; cbtn.textContent = "";
  if (cl && cl.spin) { const sp = document.createElement("span"); sp.className = "spin16"; sp.setAttribute("aria-hidden", "true"); cbtn.append(sp); cbtn.setAttribute("aria-label", t("up.cloud.go")); }
  else { if (cl) cbtn.append(t("up.cloud.go") + (cl.ask ? "…" : "")); cbtn.removeAttribute("aria-label"); }
  const cBusy = !!(cl && cl.disabled && !cl.spin);   // 更新雲端主機:對著雲端的回合在跑是鎖,點了講原因;刷新中(圓環)照舊 disabled
  cbtn.disabled = !!(cl && cl.disabled) && !cBusy; busyLock(cbtn, cBusy); cbtn.title = cBusy ? t("busy.cloudUpd") : "";
  upPillPaint();
  upSchedPaint();
  upSayLines(cst);
  if (typeof amFirstPaint === "function") amFirstPaint();   // 左下的「雲端主機有新版」點跟著關於列第二行
}
/* 「檢查更新」:app 重查一次 + 雲端唯讀刷新一次報告(第二行的版號跟著新)。永遠不送訊息——雲端更新只走「更新雲端主機」 */
async function upCheck() {
  if (UP_CHECKING) return;
  const btn = $("set-up-btn"), hadFocus = document.activeElement === btn;   // 檢查中鈕是真 disabled,焦點會掉
  UP_CHECKING = true; upPaint();
  try { await Promise.all([window.blave.updateCheck().then(upRefresh).catch(() => {}), upCloudRefresh()]); }
  finally { UP_CHECKING = false; upPaint(); if (hadFocus && !btn.disabled) btn.focus(); }
}
/* 回 false = 主行程沒回(這次不動雲端) */
async function upCloudRefresh() {
  if (typeof window.blave.cloudRefresh !== "function" || typeof trPoll !== "function") return false;
  try { await window.blave.cloudRefresh(); } catch (_) { return false; }
  // app.js 不自己讀交易狀態:標記要重讀、跑一輪輪詢(trade.js 那一份就是畫面用的);在途那一輪結束會立刻再跑一次,等它把記號清掉
  ENV.cloudDirty = true; await trPoll();
  for (let i = 0; i < 30 && ENV.cloudDirty; i++) await new Promise((r) => setTimeout(r, 100));
  return true;
}
/* 確認框鈕正上方那一行:雲端 · 真錢/模擬 · 交易所。讀雲端那一袋,跟現在看的是哪一邊無關。
   好幾個帳戶:有一個真錢就寫真錢,連著的交易所全列、同一家一次(有真錢時不列模擬) */
function upCloudWhere(cst) {
  const r = cst && cst.report, id = (r && trVenueIds(r)[0]) || null, money = envMoney(cst);
  const on = r ? trAcctList(r).filter((a) => a.bound !== false).map((a) => a.venue).filter((v, i, l) => l.indexOf(v) === i && (money !== "real" || v !== "paper")) : [];
  const ids = on.length > 1 || !id || (money === "real" && id === "paper") ? on : [id];
  return trWhereTidy(t("tr.cloud.footWhere", { where: t("env.cloud"), money: envMoneyText(money), venue: ids.map((v) => trVenueLabel(v, true)).join(LANG === "zh" ? "、" : ", ") }));
}
/* 「更新雲端主機」(關於第二行、投資組合被鎖那一行的雲端入口):先刷新一次,還落後才動;自動下單可能在跑就先問,
   已暫停 / 停了 / 沒連帳戶直接送。opener = 確認框關掉後焦點回去的鈕 */
/* 按的那顆鈕出環(spec loader-2026-12-11 §2.6):刷新(一次請求＋一輪輪詢＋最多 3 秒)期間 200ms 起出環,留到結果出來(框打開、更新接手、
   或收環講原因)。連接框、策略組合警示條、修復鈕那三顆會被輪詢重畫:記 data-fk,建鈕時照 upcRingOn 畫;沒有 data-fk 的(策略清單框那顆)直接套節點 */
const UPC = { fk: null, btn: null };
function upcRingOn(fk) { return !!fk && waitShown("upc") && UPC.fk === fk; }
function upcBtn() { return UPC.fk ? document.querySelector('[data-fk="' + UPC.fk + '"]') : UPC.btn && UPC.btn.isConnected ? UPC.btn : null; }
function upcRing(on) { const b = upcBtn(); if (b && b.classList.contains("is-busy") !== on) btnBusy(b, on); }
/* o.ring = 要出環的那顆(預設 opener);o.before = 刷新回來、分流之前先做的(策略清單框:框留著等,回來才關) */
async function upCloudUpdate(opener, o) {
  if (UP_CLOUD_BUSY || waitBusy("upc")) return;
  const r0 = (o && o.ring) || opener, ring = r0 && r0.id === "set-upc-btn" ? null : r0, before = (o && o.before) || null;   // 設定頁那顆照舊由 UP_CLOUD_BUSY 畫(upPaint)
  // 更新是另開一條分頁送一句話:本機回合不相干,只擋對著雲端的回合。在按的那顆鈕下講,〔停止〕只停擋路那一條(關於列、策略組合那一行、版本框都走這裡)
  const cloudSid = upDirect(TR_BAGS.cloud.st) ? null : upCloudTurn();   // 直接指令不開回合:對著雲端的回合在跑也照送
  if (cloudSid) { if (before) before(); busyTell(busySlot("upc-why", upCloudAnchor(opener)), "cloudUpd", cloudSid); return; }   // 原因句出在 opener 旁,框在前面會擋住:先關框
  upCloudSay(null, opener);
  trackFeature("cloud_upd_open");
  UPC.fk = ring && ring.dataset ? ring.dataset.fk || null : null; UPC.btn = ring || null;
  UP_CLOUD_BUSY = true; upPaint();
  waitBegin("upc", () => upcRing(true));
  let fresh = false;
  // 刷新那一輪的畫面函式丟例外(trPoll 只有 finally):照「刷新沒回」收,不讓 "upc" 留著把四個入口永遠鎖住
  try { fresh = await upCloudRefresh(); } catch (_) { fresh = false; } finally { UP_CLOUD_BUSY = false; upPaint(); }
  await waitEnd("upc");
  // 按的那顆被重畫掉了:原因句用 data-fk 找現在那一顆,找不到才退到 upCloudAnchor 的後備
  const at = opener && opener.isConnected ? opener : UPC.fk ? document.querySelector('[data-fk="' + UPC.fk + '"]') : null;
  const done = () => { upcRing(false); UPC.fk = null; UPC.btn = null; };
  if (before) before();
  if (!fresh) { done(); upCloudSay(t("pres.err.generic"), at); return; }
  const p = upNow(), cl = p.cloud && p.cloud.link;
  if (!cl || cl.disabled) { done(); return; }   // 已是最新:重畫後鈕本身就不在了,不另出字
  if (!cl.ask) { const go = upCloudSend(opener); done(); await go; return; }   // 更新接手(更新中那一行出來)才收環
  /* 狀態句三選一(設計師 D 版,同 web 的分支):在跑 → 改到下單程式才在空檔用新版重啟;重開沒確認停住 → 新版下單程式起來會先停住
     (有重開紀錄時,雲端的更新腳本只重啟會先停住的那一版);其餘(回報過期、loading、halted 但不新鮮…)都是讀不到 → 照在跑處理。
     回報不新鮮(alive=false)時裡面的狀態不能信(同 upNow),不走 unconfirmed 那句。lede 帶版號「從 cv 到 lv」,缺一就用不帶號那句。
     帶版號那句自己畫成 p 走 lead 槽:版號要 mono(D 版 §2),lines 只吃 textContent */
  const cst = TR_BAGS.cloud.st, ex = cst.alive ? upExec(cst) : "unknown", c = cst.cloud || {}, cv = c.config_version, lv = c.latest_config_version;
  const state = ex === "running" ? "up.cf.body1" : ex === "unconfirmed" ? "up.cf.body1Unconfirmed" : "up.cf.body1Unknown";
  let lead = null; const lines = [t(state)];
  if (cv && lv) { lead = document.createElement("p"); lead.className = "cf-lede"; upRich(lead, "up.cf.lede", { cv, lv }, { mono: ["cv", "lv"] }); }
  else lines.unshift(t("up.cf.ledeBare"));
  done();
  confirmBox(trOwned({ title: t("up.cf.title"), lead, lines,
    details: [{ items: ["up.cf.d1", "up.cf.d2", "up.cf.d3", "up.cf.d4", "up.cf.d5"].map((k) => t(k)) }], ok: t("up.cf.ok"),
    opener: opener || $("set-upc-btn"), env: "cloud", footWhere: upCloudWhere(cst), onOk: () => { upCloudSend(opener); }, onCancel: () => { trackFeature("cloud_upd_cancel"); } }));
}
function upCloudAnchor(opener) { return opener && opener.isConnected ? opener.closest(".set-up-row") || opener : $("set-upc"); }
// 按鈕下那一格(同回合擋路那一句的位置):text null = 收掉
function upCloudSay(text, opener) {
  const slot = busySlot("upc-why", upCloudAnchor(opener));
  slot.textContent = text || ""; slot.hidden = !text;
}
async function upCloudSend(opener) {
  const p = upNow();   // 確認框開著的期間可能已經換檔 / 有回合開跑:再看一次
  if (!(p.cloud && p.cloud.link && !p.cloud.link.disabled)) return;
  const cst = TR_BAGS.cloud.st, c = (cst && cst.cloud) || {}, now = Date.now();
  if (upDirect(cst)) { await upCloudDirect(c, cst, now, opener); return; }
  trackFeature("cloud_upd_legacy");   // 舊 runtime:照舊開本機回合經 MCP(看它歸零再拿掉這條)
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);   // 聊天欄收著就先展開:過程在那裡
  Object.assign(UPD, { done: null, cloudSid: null, session: { startAt: now, lastTurnAt: now, fromCv: c.config_version || null, nv: c.latest_config_version || null } });
  const sending = csSendAway(t("up.c.msg"), { viewing: { env: "cloud" }, src: "button" }), sid = CS.away.sid;
  UPD.cloudSid = sid; UPD.sayTo = sid;   // 舊路:結果行寫進送出那一句的那一條(眼前這條在跑就是新開的那條)
  const sentOk = await sending;
  // 沒送出去(版本被停用等)、或那一條在回來之前就結束了(同步拋錯):不進更新期間。只看送出的那一條,別條在跑不算
  const T = CS.tabs.get(sid), alive = T ? tabRun(T) : upLocalTurn();
  if (!sentOk || !alive) { if (UPD.cloudSid === sid) { UPD.cloudSid = null; UPD.session = null; UPD.sayTo = null; } }
}
/* 直接指令:ack ok = 機器收下、開始跑(不是更新完);結果從報告的 workspace_update 讀(upObserve 認)。
   UPDATE_RUNNING = 已經在更新(別台電腦、或對話那條):不出錯誤句,當成更新中畫 */
async function upCloudDirect(c, cst, now, opener) {
  const prev = upWu(cst && cst.report);
  Object.assign(UPD, { done: null, cloudSid: null, wuResult: null, sayTo: CS.cur ? CS.cur.sid : null,
    session: { startAt: now, fromCv: c.config_version || null, nv: c.latest_config_version || null, direct: true, prevTs: prev ? prev.ts : null, sawApplying: false } });
  upCloudSay(null, opener); upPaint();
  let res = null;
  try { res = await window.blave.cloudSend("workspace_update", {}, null, null, trOwnerKey(c)); } catch (_) { res = null; }
  const e = res && res.error ? String(res.error) : "";
  if (res && res.ok) trackFeature("cloud_upd_ok");
  else if (!/UPDATE_RUNNING/.test(e)) {
    // 送出了沒收到回條(unknown):機器可能已經在跑,更新期間留著(結果照樣從報告認),句子照講
    if (!(res && res.kind === "unknown") && UPD.session && UPD.session.direct && UPD.session.startAt === now) { UPD.session = null; UPD.sayTo = null; }
    upCloudSay(/NO_GIT/.test(e) ? t("up.err.noGit") : /START_FAILED/.test(e) ? t("up.done.failedNone") : trSendError(res, "update", "cloud"), opener);
  }
  upPaint();
}
async function upInstall(opts, opener) {
  if (upLocalTurn()) return;   // 主行程也擋一次(update-install):回合在跑不重開(重開會把它斷掉)
  const r = await window.blave.updateInstall(opts).catch(() => null);   // 主行程那邊拋例外:當成沒裝成,重讀狀態(稽核 P2-3)
  if (!r || !r.ok) upRefresh();
  if (r && UP_TRADE[r.error]) upTradeTell(opener, r.error);
}
/* 更新被還沒做完的交易擋下(主行程回 TRADE_BUSY,或平倉到一半背景程式掛掉的 TRADE_UNSURE):講一句,位置同「回覆中按更新」。opener = 按的那顆;沒有 = 選單列／系統匣,焦點不動 */
var UP_TRADE = { TRADE_BUSY: "updateTrade", TRADE_UNSURE: "updateUnsure" };
function upTradeTell(opener, code) {
  const kind = UP_TRADE[code]; if (!kind) return;
  if (opener && opener.id === "set-up-btn" && !$("set-scrim").hidden) { busyTell(busySlot("set-up-why", opener.parentNode), kind); return; }
  upPillBusy(paneOff("side") ? $("up-rail") : $("up-pill"), kind, !opener);   // 看現在的側欄,不看按的那一刻
}
// 再按一次更新:先收掉上一句
function upTradeQuiet() {
  busyQuiet($("up-pill-why")); busyQuiet($("set-up-why"));
  const rail = $("up-rail");
  if (rail.dataset.why) { delete rail.dataset.why; rail.removeAttribute("aria-describedby"); $("up-rail-why").textContent = ""; upPillPaint(); }
}
// 「移到應用程式」(關於列、更新圓鈕):問與擋下的原因都由主行程的原生框講;只有回合剛好在這一刻開跑(回 "turn")由畫面講
function upMove(turnTell) { return window.blave.updateMove().then((r) => { if (r === "turn") turnTell(); }).catch(() => {}); }
/* 三個入口(膠囊、關於列、選單列)同一套 modal(§4):沒在下單由畫面直接開 §4.1,按〔重新啟動〕帶 confirmed;
   下單中直接叫主行程,由它回頭叫畫面開 §4.2(它算交易所、雲端、草稿)。選單列入口全由主行程叫(upAskPull) */
function upRestartAsk(opener, ask) {
  if (upLocalTurn()) return;
  upTradeQuiet();
  if (ask) { upInstall(undefined, opener); return; }
  upModal("plain", { v: (UP && UP.version) || "" }, opener, (ok) => { if (ok) upInstall({ confirmed: true }, opener); });
}
/* 更新 modal 本體(一般確認框 440,焦點預設「取消」;主鈕中性實心、字一律 up.md.go)。kind:plain = §4.1、trading = §4.2。
   done(ok) 只會叫一次;Esc／✕／取消／框外記 upd_cf_cancel,程式收掉(update-ask-close、phase 變了)不記 */
var UP_BOX = null;   // { id, kind, onCancel, quiet }
function upModal(kind, data, opener, done, id) {
  const d = data || {}, box = { id: id || null, kind, quiet: false, said: false };
  const once = (ok) => { if (box.said) return; box.said = true; if (UP_BOX === box) UP_BOX = null; done(ok); };
  box.onCancel = () => { if (!box.quiet) trackFeature("upd_cf_cancel"); once(false); };
  if (UP_BOX) upBoxClose();
  const sc = $("del-scrim");
  if (!sc.hidden) { delClose(false); if (!sc.hidden) { once(false); return; } }   // 另一個框鎖著(策略庫扣款在路上):這次當取消
  UP_BOX = box;
  let title, lines = [], extra = null;
  let mark = null, markKind = null;
  if (kind === "trading") {
    title = t("tm.quitTitle");
    // 交易所名讀不到:換不帶名字的那句(不寫成「部位留在，」);中文裡的拉丁名前面補空格,後面緊接全形逗號不補
    const venue = typeof d.venue === "string" ? d.venue.trim() : "";
    lines = [venue ? t("tm.updateBody", { venue: typeof trPadLatin === "function" ? trPadLatin(venue).replace(/ $/, "") : venue }) : t("tm.updateBodyBare"), t("up.md.stay")];
    // 真錢／模擬記號(設計稽核 2026-10-28:同本機下單確認框);主行程讀不到交易所時不給 paper,這時不出記號
    if (typeof d.paper === "boolean") { mark = t(d.paper ? "tr.mode.paper" : "tr.mode.real"); markKind = d.paper ? "paper" : "real"; }
    if (d.cloud === true) lines.push(t("tm.quitCloudNote"));
    if (d.unsaved === true) lines.push(t("tm.unsavedNote"));
  } else {
    title = t("up.md.title", { v: typeof d.v === "string" ? d.v : "" });
    extra = document.createElement("div"); extra.className = "up-notes-slot"; extra.hidden = true;
    // 說明拿不到(測試軌沒有 GitHub Release、離線)也不能只剩標題和兩顆鈕
    lines = [t("up.md.lede")];
    if (typeof trUnsavedAny === "function" && trUnsavedAny()) lines.push(t("tm.unsavedNote"));
  }
  confirmBox({ title, lines, extra, mark, markKind, ok: t("up.md.go"), opener: opener || null, onOk: () => once(true), onCancel: box.onCancel });
  if (kind === "plain") upNotesFill(extra, box);
}
// 說明拿到再補上(框立刻開,不等):只用 textContent,不經 t() 或 upRich 的 {} 替換
async function upNotesFill(slot, box) {
  let r = null; try { r = await window.blave.updateNotes(); } catch (_) { r = null; }
  if (UP_BOX !== box || !slot.isConnected || !r) return;
  const items = Array.isArray(r[LANG === "zh" ? "zh" : "en"]) ? r[LANG === "zh" ? "zh" : "en"].filter((x) => typeof x === "string" && x).slice(0, 3) : [];
  if (!items.length) return;
  const ul = document.createElement("ul"); ul.className = "up-notes";
  items.forEach((x) => { const li = document.createElement("li"); li.textContent = x; ul.appendChild(li); });
  slot.appendChild(ul); slot.hidden = false;
  const body = $("del-body"); if (slot.parentNode === body) body.insertBefore(slot, body.firstChild);
}
// 程式把更新框收掉(主行程已當取消、或 phase 不再是已暫存):不記取消埋點
function upBoxClose() {
  const b = UP_BOX; if (!b) return;
  b.quiet = true;
  if (delCtx && delCtx.onCancel === b.onCancel) delClose(false);
  if (UP_BOX === b) b.onCancel();
}
async function upAskPull() {
  let a = null; try { a = await window.blave.updateAskGet(); } catch (_) { a = null; }
  if (!a || !a.id || (UP_BOX && UP_BOX.id === a.id)) return;
  // 答不出去(橋拋例外)也不拋:主行程那邊有長逾時保底
  const answer = (ok) => { try { window.blave.updateAskAnswer(a.id, ok).catch(() => {}); } catch (_) { return; } };
  // 開框途中拋例外(節點不在、t() 出錯):當場答取消,不讓主行程一直等(quitAsking 會擋住 Cmd+Q)
  try { upModal(a.kind === "trading" ? "trading" : "plain", a.data, null, answer, a.id); } catch (_) { answer(false); }
}
/* 更新圓鈕(spec sidebar-conversion §3.3):列裡一顆、細軌一顆,同一份 plan、同一個長相(.ws-foot 在細軌時整塊藏起來)。不寫字:版號只在 title 與 aria-label */
var UP_PILL_DAY_KEY = "ws_upd_pill_day", UP_MOVE_DAY_KEY = "ws_upd_move_day";   // var:upPaint 可能在這一行之前被叫到
function upPillNow() { return upPillPlan({ up: UP, localTurn: upLocalTurn() }); }
/* 提示與可及名稱:「重新啟動更新：{v}」,v = updater 暫存好、等著裝的那一版(UP.version)。拿不到或形狀不像版號就退回不帶版號那句,不出空冒號 */
const upPillVer = (v) => typeof v === "string" && /^\d+(\.\d+){1,3}([-+][0-9A-Za-z.-]{1,20})?$/.test(v);
function upPillLabel(p, v, tt) {
  if (p.kind === "restarting") return tt("up.restarting");
  const ok = upPillVer(v);
  const s = p.move ? (ok ? tt("up.pillMoveV", { v }) : tt("up.pillMove")) : ok ? tt("up.pillV", { v }) : tt("up.pill");
  return s + (p.ask ? "…" : "");
}
function upPillPaint() {
  const p = upPillNow(), pill = $("up-pill"), dot = $("up-rail");
  if (!pill || !dot) return;
  const label = upPillLabel(p, UP && UP.version, t);
  [pill, dot].forEach((b) => {
    b.hidden = !p.show;
    b.dataset.kind = p.kind || "";
    b.disabled = p.kind === "restarting";
    busyLock(b, p.kind === "busy");
    b.title = !p.show ? "" : p.kind === "busy" ? t("busy.update") : b.dataset.why || label;   // why:細軌展不開時的那句(upPillBusy)
    if (p.show) b.setAttribute("aria-label", label); else b.removeAttribute("aria-label");
  });
  if (!p.show) { const why = $("up-pill-why"); if (why) { why.hidden = true; why.textContent = ""; } }
  if (p.show && (pill.offsetParent !== null || dot.offsetParent !== null)) {
    const day = new Date().toDateString();
    // 裝不上的位置另記一個名字:upd_pill_shown = 新版已暫存好,混在一起那一欄就沒意思了
    if (p.move) { if (lsGet(UP_MOVE_DAY_KEY) !== day) { lsSet(UP_MOVE_DAY_KEY, day); trackFeature("upd_move_shown"); } }
    else if (lsGet(UP_PILL_DAY_KEY) !== day) { lsSet(UP_PILL_DAY_KEY, day); trackFeature("upd_pill_shown"); }
  }
}
function upPillClick(btn) {
  const p = upPillNow();
  if (!p.show || p.kind === "restarting") return;
  if (busyLocked(btn)) { upPillBusy(btn); return; }
  if (p.move) { trackFeature("upd_move_pill"); upMove(() => upPillBusy(btn)); return; }
  trackFeature("upd_go_pill");
  upRestartAsk(btn, p.ask);
}
// kind:"update" = 回合中是鎖(lock_update)、"updateTrade"／"updateUnsure" = 被還沒做完的交易擋下;still = 焦點不動。句子出在列的上方(插在列前面那個錨點後面,列本身不動)。細軌 44 寬寫不下一句:先把側欄展開,句子出在列上方
function upPillBusy(btn, kind = "update", still = false) {
  const anchor = $("foot-why");
  // 雲端沒主機、系統代收的細軌展不開:原因走細軌既有的 tooltip(title)＋ aria-describedby 指到同一句,不寫進藏著的列(複稽 b)
  if (btn.id === "up-rail" && typeof paneSideAuto !== "undefined" && paneSideAuto) {
    let d = $("up-rail-why"); if (!d) { d = document.createElement("span"); d.id = "up-rail-why"; d.className = "sr-only"; btn.after(d); }
    const why = t(BUSY[kind].key);
    if (kind !== "update") btn.dataset.why = why;   // 鈕沒鎖,重畫會把 title 換回版號:記著
    d.textContent = why; btn.title = why; btn.setAttribute("aria-describedby", "up-rail-why");
    srSay(why); busyHit(kind);
    return;
  }
  const opened = btn.id === "up-rail" && typeof paneSt !== "undefined" && paneSt.side.off;
  if (opened) paneToggle("side", false);
  if (typeof sfWhy === "function") sfWhy("");   // 同一個位置只留新的一句(stratflags.js)
  busyTell(busySlot("up-pill-why", anchor), kind);
  if (opened && !still) $("up-pill").focus();   // 圓鈕跟著細軌藏起來了:焦點接到列裡那顆,不掉到 BODY
}
/* 排程自動更新那一行:預設開(主行程 ui-prefs autoUpdate,缺 = 開);沒有更新來源(phase off,開發版)整行不出 */
var UP_AUTO = true;
async function upSchedLoad() { try { UP_AUTO = (await window.blave.updateAuto()) !== false; } catch (_) { UP_AUTO = true; } upSchedPaint(); }
function upSchedPaint() {
  const row = $("set-upsch"), sw = $("set-upsch-sw"); if (!row || !sw) return;
  if (window.blave.platform === "win32") { const tip = $("set-upsch-tip"); if (tip) { tip.dataset.i18n = "up.sch.lead.win"; tip.textContent = t("up.sch.lead.win"); } }   // 剛打開時也會裝只有 Windows
  row.hidden = !UP || !UP.phase || UP.phase === "off";
  sw.classList.toggle("off", !UP_AUTO); sw.setAttribute("aria-checked", UP_AUTO ? "true" : "false");
}
// 人正在打字:對話輸入框有字,或焦點在任何輸入欄。只讀不寫(handoff.js 拉回後要不要自動切視角問它)
function chatTyping() {
  const ta = $("ta"), ae = document.activeElement;
  return !!(ta && ta.value.trim()) || !!(ae && (ae.tagName === "TEXTAREA" || ae.tagName === "INPUT" || ae.isContentEditable));
}
/* 排程 06:00 那一刻主行程來問(executeJavaScript):輸入框空著、沒有任何框開著才回 true。
   電腦版的框是 .scrim[role="dialog"](不用 <dialog>);模型選單 #mp-panel 有 role="dialog" 但沒有 aria-modal,另判 */
function upIdleUi() {
  const ta = $("ta"); if (ta && ta.value.trim()) return false;
  const ch = $("attach-chips"); if (ch && !ch.hidden && Array.prototype.some.call(ch.children, (c) => c.id !== "attach-hint")) return false;
  if (document.querySelector('[aria-modal="true"]:not([hidden])')) return false;
  const mp = $("mp-panel"); if (mp && !mp.hidden) return false;
  return true;
}
/* 剛開 app 那一則「馬上更新」提示(Windows;設計 win-boot-update-2026-12-25 §1)。要不要裝、等多久都是主行程(main.js bootTell),這裡只畫、只送「取消」與「按住」。
   回 false = 提示會被擋住或畫不出來,這次不自動更新:內建瀏覽器開著(原生畫面蓋在上面)、首開對話置中(中欄沒畫) */
var UP_BOOT = null;   // 出著的那一則:{ held, over, mo }
const upBootHid = () => (typeof BR !== "undefined" && !!BR.exp) || document.documentElement.classList.contains("fr-solo");
function upBootShow(v) {
  if (upBootHid()) return false;
  upBootHide();
  const el = $("up-boot"), main = document.querySelector(".pane-main"), host = $("view-ws").hidden || !main ? document.body : main;   // 連接 AI 的畫面沒有中欄:放視窗底部
  if (el.parentNode !== host) host.appendChild(el);
  const me = UP_BOOT = { held: false, over: false };
  $("up-boot-say").textContent = ""; $("up-boot-later").hidden = false;
  el.classList.add("on");
  // 框搬好、畫過一格再寫句子:跟框同一格寫的話讀屏會漏念
  requestAnimationFrame(() => requestAnimationFrame(() => { if (UP_BOOT === me) $("up-boot-say").textContent = upPillVer(v) ? t("up.boot.say", { v }) : t("up.boot.sayBare"); }));
  // 開任何框、開始打字、開內建瀏覽器都算取消:屬性或節點一變就看一次
  UP_BOOT.mo = new MutationObserver(() => { if (UP_BOOT && !UP_BOOT.over && (!upIdleUi() || upBootHid())) upBootCancel(); });
  UP_BOOT.mo.observe(document.documentElement, { attributes: true, attributeFilter: ["hidden", "class", "aria-modal"], childList: true, subtree: true });
  return true;
}
// 句子等淡出完再清:先清的話框會縮成一小塊才消失
function upBootHide() {
  if (!UP_BOOT) return;
  UP_BOOT.mo.disconnect(); UP_BOOT = null;
  $("up-boot").classList.remove("on"); $("up-boot-later").hidden = true;
  setTimeout(() => { if (!UP_BOOT) $("up-boot-say").textContent = ""; }, 200);
}
function upBootCancel() { if (!UP_BOOT || UP_BOOT.over) return; window.blave.updateBootCancel(); upBootHide(); }
function upBootHold(on) { if (!UP_BOOT || UP_BOOT.over || UP_BOOT.held === on) return; UP_BOOT.held = on; window.blave.updateBootHold(on); }
// 開始收工了:〔稍後〕拿掉,句子留到視窗關掉;沒裝成由主行程叫 upBootHide
function upBootOver() { if (!UP_BOOT || UP_BOOT.over) return; UP_BOOT.over = true; $("up-boot-later").hidden = true; }
// 收工之後又不換版了(安裝程式沒起來,主行程隔一陣子才收回 restarting):句子不能留著
function upBootState(st) { if (st.restarting) upBootOver(); else if (UP_BOOT && UP_BOOT.over) upBootHide(); }
$("up-boot-later").addEventListener("click", upBootCancel);
// 任何鍵都是取消(單按修飾鍵不算):5 秒內用鍵盤的人找不到〔稍後〕
document.addEventListener("keydown", (e) => { if (["Shift", "Control", "Alt", "Meta"].indexOf(e.key) < 0) upBootCancel(); }, true);
// 游標「移到」提示上才按住:提示剛好出在游標底下、手沒動,不算(瀏覽器那時也會發 pointerenter)
$("up-boot").addEventListener("pointermove", (e) => { if (e.movementX || e.movementY) upBootHold(true); });
$("up-boot").addEventListener("pointerleave", () => upBootHold(false));
function upRefresh() { return window.blave.updateState().then((st) => { UP = st; upPaint(); }).catch(() => {}); }
// §9:框開著時 phase 不再是已暫存(出錯、重新啟動中):框收掉,關於列照現有顯示
window.blave.onUpdateState((st) => { UP = st; upBootState(st); if (UP_BOX && (st.restarting || (st.phase !== "ready" && st.phase !== "blocked"))) upBoxClose(); upPaint(); });
window.blave.onUpdateAsk(() => { upTradeQuiet(); upAskPull(); });
window.blave.onUpdateTradeBusy((code) => upTradeTell(null, code));
window.blave.onUpdateAskClose((id) => { if (UP_BOX && UP_BOX.id === id) upBoxClose(); });
upRefresh();
upSchedLoad();
upAskPull();   // 選單列按更新時視窗才剛建:頁一載好就來拿主行程等著的那一問
$("up-pill").addEventListener("click", () => upPillClick($("up-pill")));
$("up-rail").addEventListener("click", () => upPillClick($("up-rail")));
$("set-upsch-sw").addEventListener("click", async () => {
  let r = null;
  try { r = await window.blave.updateAutoSet(!UP_AUTO); } catch (_) { r = null; }
  if (typeof r !== "boolean") return;   // 沒切成:畫面維持原狀
  if (r !== UP_AUTO) trackFeature(r ? "upd_sched_on" : "upd_sched_off");
  UP_AUTO = r; upSchedPaint();
});
$("set-up-btn").addEventListener("click", () => { const b = $("set-up-btn"), k = b.dataset.kind; if ((k === "restart" || k === "move") && busyLocked(b)) { busyTell(busySlot("set-up-why", b.parentNode), "update"); return; } if (k === "restart") upRestartAsk(b, upNow().link.ask); else if (k === "move") { trackFeature("upd_move_link"); upMove(() => busyTell(busySlot("set-up-why", b.parentNode), "update")); } else if (k === "check") upCheck(); });   // restarting:什麼都不做
$("set-upc-btn").addEventListener("click", () => upCloudUpdate($("set-upc-btn")));
/* 安裝識別碼(設定 › 一般 › 關於,全 app 只這一處):只收 UUID 的形狀(它會被畫出來、放進剪貼簿);追蹤關掉也照出——
   要求刪除的是關掉之前送出去的那些。每次切到「一般」重讀 */
var INSTALL_ID = null, INSTALL_ID_T = 0;   // var:同 UP,這一行還沒跑到就被 setCat 叫到也不會撞 TDZ
async function aboutIdLoad() {
  try { const id = await window.blave.telemetryInstallId(); INSTALL_ID = typeof id === "string" && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id) ? id : null; } catch (_) { INSTALL_ID = null; }
  $("set-idv").textContent = INSTALL_ID || "";
  $("set-id").hidden = !INSTALL_ID;
}
$("set-id-copy").addEventListener("click", async () => {
  if (!INSTALL_ID) return;
  try { await navigator.clipboard.writeText(INSTALL_ID); } catch (_) { return; }
  const b = $("set-id-copy"); b.textContent = t("about.idCopied"); srSay(t("about.idCopied"));
  clearTimeout(INSTALL_ID_T); INSTALL_ID_T = setTimeout(() => { b.textContent = t("about.idCopy"); }, 2000);
});
/* 設定 › 一般:自動下單時不讓電腦睡。AWAKE 給啟動確認框同步讀(trAskStart → trStartNotes 的 awake);讀不到當開著,同主行程的預設 */
var AWAKE = true;
async function awakeLoad() { try { AWAKE = (await window.blave.keepAwake()) !== false; } catch (_) { AWAKE = true; } awakePaint(); }
function awakePaint() {
  const sw = $("set-awake-sw"); if (!sw) return;
  sw.classList.toggle("off", !AWAKE); sw.setAttribute("aria-checked", AWAKE ? "true" : "false");
  // 泡泡只講開著時會怎樣、不隨開關換(Switch recipe);Windows 限定接電源(Modern Standby 用電池時系統仍會收回)。
  // 關掉的後果是停單、跟錢有關,留在看得到的那句;Windows 多講統一期貨有部位那條不看這個開關(Wei 10-07 的規則照擋)
  const win = window.blave.platform === "win32", lead = $("set-awake-lead");
  $("set-awake-tip").textContent = t(win ? "set.awake.leadWin" : "set.awake.lead");
  lead.hidden = AWAKE;
  // 「統一、群益有部位時」那半句只給接了這兩家的(帳戶清單還沒讀到也講)
  const ids = typeof trVenueIds === "function" && typeof TR !== "undefined" && TR.env === "local" ? trVenueIds(TR.st && TR.st.report) : [];
  lead.textContent = AWAKE ? "" : t(win && (!ids.length || ids.some((id) => /^(president|capital)(__|$)/.test(id))) ? "set.awake.leadOffWin" : "set.awake.leadOff");
}
$("set-awake-sw").addEventListener("click", async () => {
  let r = null;
  try { r = await window.blave.keepAwakeSet(!AWAKE); } catch (_) { r = null; }
  if (typeof r !== "boolean") return;   // 沒切成:畫面維持原狀
  if (AWAKE && !r) trackFeature("awake_off");
  AWAKE = r; awakePaint(); srSay($(AWAKE ? "set-awake-tip" : "set-awake-lead").textContent);
});
/* 設定 › 一般:開機自動開啟 Blave。AS_ST 是系統實際狀態(在系統設定關掉的也畫成關);不支援整行不出。var:同 AWAKE,setCat 可能先叫到 */
var AS_ST = { supported: false, on: false };
async function asLoad() { try { const r = await window.blave.autostart(); AS_ST = { supported: !!(r && r.supported), on: !!(r && r.on) }; } catch (_) { AS_ST = { supported: false, on: false }; } asPaint(); }
function asPaint() {
  const row = $("set-as"), sw = $("set-as-sw"); if (!row || !sw) return;
  row.hidden = !AS_ST.supported;
  sw.classList.toggle("off", !AS_ST.on); sw.setAttribute("aria-checked", AS_ST.on ? "true" : "false");
}
$("set-as-sw").addEventListener("click", async () => {
  let r = null;
  try { r = await window.blave.autostartSet(!AS_ST.on); } catch (_) { r = null; }
  if (!r || typeof r.on !== "boolean") return;   // 沒切成:畫面維持原狀(埋點在主行程)
  AS_ST = { supported: !!r.supported, on: r.on }; asPaint();
});
/* 設定 › 一般:回覆好了通知我(主行程 ui-prefs replyNotify,缺 = 開)與提示音(replySound,缺 = 開,兩個各管各的)。
   osOff = 這次啟動後系統通知收到過 failed、之後還沒有一則成功出現 */
let RN = { on: true, osOff: false, sound: true };
async function rnLoad() { try { const r = await window.blave.replyNotify(); RN = { on: !(r && r.on === false), osOff: !!(r && r.osOff), sound: !(r && r.sound === false) }; } catch (_) { RN = { on: true, osOff: false, sound: true }; } rnPaint(); }
function rnPaint() {
  const sw = $("set-rn-sw"); if (!sw) return;
  sw.classList.toggle("off", !RN.on); sw.setAttribute("aria-checked", RN.on ? "true" : "false");
  const os = RN.on && RN.osOff; $("set-rn-os").hidden = !os;
  if (os) sw.setAttribute("aria-describedby", "set-rn-os"); else sw.removeAttribute("aria-describedby");
  const rs = $("set-rs-sw"); rs.classList.toggle("off", !RN.sound); rs.setAttribute("aria-checked", RN.sound ? "true" : "false");
}
$("set-rn-sw").addEventListener("click", async () => {
  let r = null;
  try { r = await window.blave.replyNotifySet(!RN.on); } catch (_) { r = null; }
  if (typeof r !== "boolean") return;   // 沒切成:畫面維持原狀
  RN.on = r; rnPaint();
});
$("set-rs-sw").addEventListener("click", async () => {
  let r = null;
  try { r = await window.blave.replySoundSet(!RN.sound); } catch (_) { r = null; }
  if (typeof r !== "boolean" || r === RN.sound) return;   // 沒切成(寫不進去回舊值):不記、不動
  RN.sound = r; rnPaint();
  trackFeature(r ? "reply_snd_on" : "reply_snd_off");
  if (r) rsArm();
  else if (rsCtx) { rsCtx.close().catch(() => {}); rsCtx = null; }   // 電腦版常整天開著:關掉就放掉音訊裝置
});
/* 回覆音 04 Rise(canon › Sound)。數字同網頁 reply_cue.js,tests/check_web_desktop_parity.js 逐值比對;改一邊另一邊就紅 */
const RISE = [
  { f: 523.25, start: 0, attack: 0.006, decay: 0.12 },
  { f: 783.99, start: 0.11, attack: 0.006, decay: 0.16 },
];
const RISE_GAIN = 0.0797;   // 48 kHz 離線算出相對峰值 0.9965 → 10^(−22/20)/0.9965,實際峰值 −22 dBFS
const SOUND_GAP_MS = 2000;
function playRise(ctx) {
  const t0 = ctx.currentTime + 0.02;
  const out = ctx.createGain();
  out.gain.value = RISE_GAIN;
  out.connect(ctx.destination);
  for (const v of RISE) {
    const st = t0 + v.start, pk = st + v.attack, end = pk + v.decay;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0, st);
    g.gain.linearRampToValueAtTime(1, pk);
    g.gain.exponentialRampToValueAtTime(0.0001, end);
    g.gain.setValueAtTime(0, end + 0.001);
    const o = ctx.createOscillator();
    o.type = "sine";
    o.frequency.setValueAtTime(v.f, st);
    o.connect(g); g.connect(out);
    o.start(st); o.stop(end + 0.01);
  }
}
// AudioContext 在送出或切開提示音時先建;提示音關著不建。Electron 預設 autoplayPolicy 免手勢(Electron 44 實測:沒有用戶動作
// 新建就是 running、suspended 也 resume 得回來),所以要響時沒建就建、不是 running 先 resume——漏掉的入口與睡醒後掛起都靠這步補
let rsCtx = null, rsLast = 0;
function rsArm() {
  if (!RN.sound) return;
  try {
    if (!rsCtx) rsCtx = new window.AudioContext();
    if (rsCtx.state !== "running") rsCtx.resume().catch(() => {});
  } catch (_) { rsCtx = null; }
}
// 主行程只在該響時叫(一輪一次);多條對話 2 秒內接連結束只響一聲。resume 之後仍不是 running 就不響
async function rsPlay(now) {
  if (now - rsLast < SOUND_GAP_MS) return false;
  rsLast = now;
  try {
    if (!rsCtx) rsCtx = new window.AudioContext();
    if (rsCtx.state !== "running") await rsCtx.resume();
  } catch (_) { }   // 建不起來或 resume 被拒:下面照 state 判
  let ok = false;
  if (rsCtx && rsCtx.state === "running") { try { playRise(rsCtx); ok = true; } catch (_) { ok = false; } }
  trackFeature(ok ? "reply_snd_play" : "reply_snd_block");
  return ok;
}
window.blave.onReplySound(() => { rsPlay(Date.now()); });
rnLoad();   // 提示音開關要在第一次送出前讀到(關著的人不建 AudioContext);設定頁打開時再讀一次
$("set-rn-os-go").addEventListener("click", () => { window.blave.replyNotifyOs().catch(() => {}); });
/* 點了回合結束的系統通知:主行程已叫出視窗,這裡打開那條對話。已經是那條、回合進行中、那條被刪了 → 不動(只叫出視窗) */
window.blave.onOpenSession(async (id) => {
  if (!id) return;
  if (CS.tabs.has(id)) { csOpen(id); return; }   // 開著(含關掉但還在跑的):切過去
  let list = []; try { list = await window.blave.listSessions(); } catch (_) { return; }
  if (Array.isArray(list) && list.some((m) => m && m.id === id)) csOpen(id);
});
/* 設定 › 一般 › 外觀:主行程存 ui-prefs、改 nativeTheme.themeSource;明暗本身由 theme-boot.js 跟著 prefers-color-scheme 換 */
const THEME_FEATURE = { system: "theme_system", light: "theme_light", dark: "theme_dark" };
var THEME = "system";
function themePaint() {
  $("set-theme").querySelectorAll("button").forEach((b) => {
    const on = b.dataset.themeV === THEME;
    b.setAttribute("aria-checked", on ? "true" : "false"); b.tabIndex = on ? 0 : -1;
  });
}
// 讀不到:當跟隨系統
async function themeLoad() { try { const v = await window.blave.theme(); if (THEME_FEATURE[v]) THEME = v; } catch (_) { THEME = "system"; } themePaint(); }
async function themePick(v) {
  if (!THEME_FEATURE[v] || v === THEME) return;
  let r = null;
  try { r = await window.blave.themeSet(v); } catch (_) { r = null; }
  if (r !== v) return;   // 沒存成:畫面維持原狀
  THEME = v; themePaint(); trackFeature(THEME_FEATURE[v]);
}
$("set-theme").addEventListener("click", (e) => { const b = e.target.closest("button[data-theme-v]"); if (b) themePick(b.dataset.themeV); });
$("set-theme").addEventListener("keydown", (e) => {   // radiogroup 的鍵盤慣例(同 #cn-lang):左右鍵換格並套用
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  e.preventDefault();
  const bs = [...$("set-theme").querySelectorAll("button")], i = bs.findIndex((b) => b.dataset.themeV === THEME) + (e.key === "ArrowRight" ? 1 : -1);
  if (i < 0 || i >= bs.length) return;
  themePick(bs[i].dataset.themeV).then(() => bs[i].focus());
});
// 實際顯示成淺色才送(預設跟隨系統,多數人不會去改設定);主行程每安裝每日只送一次
function themeShown() { if (document.documentElement.getAttribute("data-theme") === "light") trackFeature("theme_light_seen"); }
window.addEventListener("blave:theme", themeShown);
$("set-terms").addEventListener("click", () => window.blave.openExternal(legalUrl("terms_of_service")));   // 服務條款:跟版本資訊同一塊(設定 › 一般 › 關於)
$("set-privacy").addEventListener("click", () => window.blave.openExternal(legalUrl("privacy_policy")));
$("btn-send").addEventListener("click", () => (running ? stopTurn() : sendDraft("input")));
// 注音/日文選字時的 Enter 是「確定候選字」,不是送出。逐字照 web 工作頁
// (workspace.html:21913-21933)的三道守衛:Safari 會在這個 keydown 之前就發
// compositionend,所以 composing 已經是 false —— 那顆 Enter 帶 keyCode 229
// (真正的送出 Enter 是 13)。少任何一道,打注音的人每選一次字就誤送一次。
// composing 記組字的那一格:compositionend 不一定會來(組到一半被程式寫值,同 trade.js ENV_COMPOSING),卡住就 Enter 送不出去。
// 那一格不在畫面、不是焦點就不算;寫輸入框值的人叫 taImeReset
let composing = null;
$("ta").addEventListener("compositionstart", (e) => { composing = e.target; });
$("ta").addEventListener("compositionend", () => { composing = null; });
$("ta").addEventListener("blur", () => { composing = null; });
function taImeReset() { composing = null; }
function taComposing() {
  if (composing && (!composing.isConnected || composing !== document.activeElement)) composing = null;
  return !!composing;
}
$("ta").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !taComposing() && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault();
    if (running && $("ta").value.trim()) { busySendTell(); return; }   // 沒送出去要講:不然 Enter 按了像壞掉(#71)
    sendDraft("input");
  }
});

/* ── 聊天附件(照雲端工作頁 attach_btn / attach_chip / readAttachment:一則最多 4 個、單檔 5 MiB、合計 15 MiB,base64 隨這一句送)──
   chip 是輸入框的狀態:選了就掛著,再加是往後加(不取代),隨下一句送出(純附件也可以送);送出去了才清、沒送出去(busy / 版本閘 / 引擎起不來)留著。
   電腦版多兩個入口(原生能力):拖到輸入框、在輸入框貼上剪貼簿的圖。每個檔各記來源(埋點分 file / image / paste,不記檔名)。
   這裡拿到的只是 File 的位元組:路徑從頭到尾不經過畫面,主行程(shell/attach.js)落地到 workspace/tmp/inbound/ 再交給引擎。 */
const ATTACH_MAX_BYTES = 5 * 1024 * 1024;   // 同雲端 ATTACH_MAX_BYTES;以下三個主行程(shell/attach.js)再擋一次,數字要一致
const ATTACH_MAX_FILES = 4, ATTACH_TOTAL_BYTES = 15 * 1024 * 1024;
// [{ file, name, from }]:name = 落地時會用的檔名(`[ ]` 換成 `_`,同主行程消毒)再把同則重名改成 `x (2).png`——
// 主行程拒收消毒後重名的清單,這裡先改好;chip、泡泡、送出的 payload 都用它。陣列整個換掉不就地改:送出 / 停止靠同一份陣列判斷 chip 還是不是那一批
let attachedFiles = [];
function setAttachments(list) {
  attachedFiles = list && list.length ? list : [];
  const box = $("attach-chips"), hint = $("attach-hint");
  box.querySelectorAll(".attach-chip").forEach((x) => x.remove());
  attachedFiles.forEach((a) => box.insertBefore(attachChip(a), hint));
  box.hidden = !attachedFiles.length;
  if (typeof sugPaint === "function") sugPaint();   // 有附件時建議灰字先藏,清空後才畫
  attachHintPaint();
  if (typeof tdHintPaint === "function") tdHintPaint();
}
/* 一顆 chip:檔名(截尾時全名在 title)+ ✕(讀屏名稱帶檔名)。建 element,檔名走文字節點 */
function attachChip(a) {
  const c = document.createElement("span"); c.className = "attach-chip";
  const n = document.createElement("span"); n.className = "attach-name"; n.textContent = a.name; n.title = a.name;
  if (a.file.drawing) n.textContent = n.title = tdText(a.file.drawing);   // 畫線:寫標的與線的種類,不寫檔名
  const x = document.createElement("button"); x.type = "button"; x.className = "attach-clear"; x.textContent = "\u2715";
  x.setAttribute("aria-label", t("ws.attachRemoveName", { name: a.name }));
  x.addEventListener("click", () => attachRemove(a));
  c.append(n, x);
  return c;
}
/* 移除一顆:焦點落到下一顆的 ✕,沒有下一顆就回輸入框 */
function attachRemove(a) {
  const i = attachedFiles.indexOf(a);
  setAttachments(attachedFiles.filter((x) => x !== a));
  const next = $("attach-chips").querySelectorAll(".attach-clear")[i];
  (next || $("ta")).focus();
}
/* 選的模型不讀圖:api proxy 的 _proxy_deepseek 把 Anthropic 格式的 body(含 image block)原樣轉給 DeepSeek 的 Anthropic 相容端點、
   不檢查也不剝圖,而 DeepSeek 官方文件明列那條端點不支援 image block → 圖被靜默略過(runtime/model_prefs.py 在雲端的對策是該輪換 Claude;
   電腦版模型是畫面選的、自帶金鑰也沒有 Claude 可退)。Blave AI 的 deepseek/* 與自帶金鑰的 deepseek-* 都算;看 mime 不看來源(貼上的圖一樣不讀)。
   chip 上掛一句次要字(模型名進字),不擋送出;換模型跟著重畫(mpPaint)。純函式 attachNoImage,tests/check_shell_attach.js 從原文切出來跑 */
function attachNoImage(list, modelId) { return (list || []).some((a) => /^image\//.test((a && a.file && a.file.type) || "")) && /^deepseek(\/|-)/.test(modelId || ""); }
function attachHintPaint() {   // 清單裡只要有一張圖就出現一次,掛在最後一顆 chip 後面
  const h = $("attach-hint"), on = attachNoImage(attachedFiles, MP.model);
  h.hidden = !on;
  if (!on) { h.textContent = ""; h.removeAttribute("title"); h.removeAttribute("aria-label"); return; }
  const m = mpCur(), model = m ? m.name : MP.model;
  h.textContent = t("ws.attachNoImage", { model }); h.title = t("ws.attachNoImageLong", { model }); h.setAttribute("aria-label", h.title);
}
/* 同則重名改成 `x (2).png`、`x (3).png`(連貼幾張截圖,檔名常常一樣);先做跟主行程一樣的 `[ ]` → `_`,比對的是落地時的名字。純函式 */
function attachName(raw, taken) {
  const base = String(raw || "").replace(/[\[\]]/g, "_");
  if (taken.indexOf(base) < 0) return base;
  const dot = base.lastIndexOf("."), stem = dot > 0 ? base.slice(0, dot) : base, ext = dot > 0 ? base.slice(dot) : "";
  for (let n = 2; ; n++) { const c = stem + " (" + n + ")" + ext; if (taken.indexOf(c) < 0) return c; }
}
/* 選到 / 拖到 / 貼上一批檔:收得下的照收、收不下的不加入,整批最多講一行(第一個原因);from = file | paste。
   同一個檔(檔名 + 大小 + 修改時間)重加就略過、不講話。
   空檔、太大、檔名太長也在這裡擋:主行程(shell/attach.js validate)不收,而它回絕時 send-message 已經回 started——chip 清了、埋點送了才冒出一句英文錯誤 */
function takeAttachments(files, from) {
  const list = attachedFiles.slice(), nameMax = window.blave.attachNameMax;   // 檔名上限是主行程的那一個數字(preload 交過來),這裡不另外寫
  let total = list.reduce((sum, a) => sum + a.file.size, 0), say = null, limit = false, added = 0;
  const same = (f, g) => f === g || (f.name === g.name && f.size === g.size && f.lastModified === g.lastModified);
  for (const file of Array.prototype.slice.call(files || [])) {
    if (!file || list.some((a) => same(a.file, file))) continue;
    let why = file.size === 0 ? "ws.attachEmpty" : file.size > ATTACH_MAX_BYTES ? "ws.attachTooLarge"
      : list.length >= ATTACH_MAX_FILES ? "ws.attachTooMany" : total + file.size > ATTACH_TOTAL_BYTES ? "ws.attachTotalLarge" : null;
    const name = why ? "" : attachName(file.name, list.map((a) => a.name));
    if (!why && nameMax > 0 && name.length > nameMax) why = "ws.attachNameLong";
    if (why) { say = say || why; limit = limit || why === "ws.attachTooMany" || why === "ws.attachTotalLarge"; continue; }
    list.push({ file, name, from: from || "file" }); total += file.size; added++;
  }
  if (added) setAttachments(list);
  if (say) addMsg("sys", t(say)).dataset.i18n = say;
  if (limit) trackFeature("attach_limit_hit");
  return added > 0;
}
/* FileReader 的 data URL 去掉 "data:<mime>;base64," 前綴 → 跟雲端一樣的 payload */
function readAttachment(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => { const s = String(r.result); resolve(s.slice(s.indexOf(",") + 1)); };
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}
/* 埋點名(≤16 字;字面放在表裡——tests/check_shell_telemetry.js 只認字面、兩個字面的三元、或 XXX_FEATURE[…] 的表):
   paste = 從剪貼簿貼的(不分圖或檔);其餘看 mime 分圖 / 檔。純函式,tests/check_shell_attach.js 從原文切出來跑 */
const ATTACH_FEATURE = { file: "attach_file", image: "attach_image", paste: "attach_paste" };
function attachKind(file, from) { return from === "paste" ? "paste" : /^image\//.test((file && file.type) || "") ? "image" : "file"; }
function attachKinds(list) { return list.map((a) => attachKind(a.file, a.from)).filter((k, i, all) => all.indexOf(k) === i); }   // 一則裡出現哪幾種來源,各送一次
/* 重開 app 畫回逐字稿:主行程在使用者那句尾端補給引擎的那一行(shell/attach.js NOTE_OK / NOTE_FAIL,同 runtime/web_bridge.py)
   不是給人讀的——拆掉,改畫成跟送出當下一樣的「迴紋針 + 檔名」(雲端 /history 也是把檔名另存、前端補畫)。純函式,tests/check_shell_attach.js 從原文切出來跑。
   跳脫寫法:這行是資料格式不是畫面字 */
const ATTACH_NOTE_RE = /\n?\[\u7528\u6236\u50b3\u4e86\u6a94\u6848\uff1atmp\/inbound\/([^\n\]]+)\uff0c(?:\u8acb\u5148\u8b80\u53d6\u6a94\u6848\u5167\u5bb9\u518d\u56de\u61c9|\u8acb\u7528 python3 -m lib\.mc_import \u8b80\uff0c\u4e0d\u8981\u76f4\u63a5\u6253\u958b)\]\s*$/;
const ATTACH_FAIL_RE = /\n?\[\u7528\u6236\u9644\u4e86\u4e00\u500b\u6a94\u6848\u4f46\u63a5\u6536\u5931\u6557\uff0c\u8acb\u544a\u77e5\u7528\u6236\u91cd\u50b3\]\s*$/;
function splitAttachNote(content) {   // 多檔是一檔一行:從尾端連續拆到不是那兩種行為止;接收失敗那行不帶檔名、不進清單
  let s = typeof content === "string" ? content : "";
  const names = [];
  for (;;) {
    let m = ATTACH_NOTE_RE.exec(s);
    // 落地檔名撞名時 web_bridge 規則加了 `<10 位秒數>_` 前綴:畫回去要跟送出當下看到的一樣,剝掉(原檔名剛好長這樣的極少數會被多剝,只影響顯示)
    if (m) { names.unshift(m[1].replace(/^\d{10}_/, "")); s = s.slice(0, m.index); continue; }
    m = ATTACH_FAIL_RE.exec(s);
    if (m) { s = s.slice(0, m.index); continue; }
    return { text: s, attachments: names };
  }
}
$("attach-btn").addEventListener("click", () => $("attach-input").click());
$("attach-input").addEventListener("change", () => {
  const files = Array.prototype.slice.call($("attach-input").files || []);
  $("attach-input").value = "";   // 再選同一個檔也要再觸發 change
  takeAttachments(files, "file");
});
/* 拖放:檔案只認拖到輸入框上,視窗其他地方一律 preventDefault(不然 Chromium 會把檔案當頁面開;導覽守門擋得住,但畫面會閃)。
   拖的不是檔案(選取的文字)而且落在可打字的欄位上 → 不攔,讓它照常插進去;落在別處照舊攔(連結丟到頁面上會被當成導覽)。
   兩支純函式,tests/check_shell_attach.js 從原文切出來跑 */
function dragHasFiles(dt) { return !!dt && Array.prototype.indexOf.call(dt.types || [], "Files") >= 0; }
function dragIsText(e) {
  const el = e.target && (e.target.nodeType === 1 ? e.target : e.target.parentElement);
  return !dragHasFiles(e.dataTransfer) && !!el && !!el.closest("textarea, input, [contenteditable]");
}
const ciBox = document.querySelector(".chat-input");
["dragenter", "dragover"].forEach((ev) => document.addEventListener(ev, (e) => { if (dragIsText(e)) return; e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = dragHasFiles(e.dataTransfer) && ciBox.contains(e.target) ? "copy" : "none"; }));
document.addEventListener("drop", (e) => { if (dragIsText(e)) return; e.preventDefault(); ciBox.classList.remove("is-drag"); if (!ciBox.contains(e.target)) return; const files = e.dataTransfer && e.dataTransfer.files; if (files && files.length) takeAttachments(files, "file"); });
ciBox.addEventListener("dragover", (e) => { if (dragHasFiles(e.dataTransfer)) ciBox.classList.add("is-drag"); });
ciBox.addEventListener("dragleave", (e) => { if (!ciBox.contains(e.relatedTarget)) ciBox.classList.remove("is-drag"); });
/* 貼上要不要當附件:回要掛的 File 清單(剪貼簿有幾個收幾個),或 null = 讓文字照常貼(不 preventDefault)。
   剪貼簿同時有字與圖(從 Excel / Numbers / Word 複製儲存格:text/plain 加一張 PNG)→ 用戶要貼的是字,不攔;
   只有檔沒有字(截圖、複製的圖)→ 附件。從 Finder 複製的檔會連檔名(或路徑)一起以 text/plain 進來:字剛好就是那幾個檔名時仍算檔。
   純函式,tests/check_shell_attach.js 從原文切出來跑 */
function pasteFiles(cd) {
  const files = cd && cd.files && cd.files.length ? Array.prototype.slice.call(cd.files) : null;
  if (!files) return null;
  const text = String((cd.getData && cd.getData("text/plain")) || "").trim();
  if (!text) return files;
  const names = files.map((x) => x.name);
  return text.split(/[\r\n]+/).every((line) => names.indexOf(line.trim().split(/[\\/]/).pop()) >= 0) ? files : null;
}
/* 從 TradingView 複製的畫線(純文字只有 "Drawings",座標在 text/html 的 data-tradingview-clip)→ 當一個 .json 附件;不是就回 null。
   DOMParser 出來的文件不跑 script、不載資源。只留工具名、座標、標的、週期:圖上的註記可能是別人寫的字,不落地、不給 agent 讀。
   座標的檢查在 lib/drawings.py;guide = agent 照哪份文件做(AGENTS.md 不提這件事:雲端沒有這個入口)。純函式,tests/check_shell_attach.js 從原文切出來跑 */
function pasteDrawing(cd) {
  const h = String((cd && cd.getData && cd.getData("text/html")) || "");
  if (h.indexOf("data-tradingview-clip") < 0) return null;
  const el = new DOMParser().parseFromString(h, "text/html").querySelector("[data-tradingview-clip]");
  const clip = el && el.getAttribute("data-tradingview-clip");
  let sources;
  try { sources = JSON.parse(clip).sources; } catch (e) { return null; }
  if (!Array.isArray(sources)) return null;
  const word = (v) => (typeof v === "string" && /^\w{1,40}$/.test(v) ? v : null);
  const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);   // 壞值留 null,由 lib/drawings.py 整條丟掉,不變成 0
  const sym = (v) => {   // 圖上有自訂設定時是 ={"symbol":"NASDAQ:AAPL",…}:只取代號
    if (typeof v !== "string") return null;
    if (v[0] === "=") { try { v = JSON.parse(v.slice(1)).symbol; } catch (e) { return null; } }
    return typeof v === "string" && /^[A-Za-z0-9_.!:\-\/]{1,40}$/.test(v) ? v : null;
  };
  const kept = sources.slice(0, 200).map((s) => {
    const d = (s && (s.source || s)) || {}, st = d.state || {};
    const points = (Array.isArray(d.points) ? d.points : []).map((p) => ({ time_t: num(p && p.time_t), offset: num(p && p.offset) || 0, price: num(p && p.price) }));
    return { source: { type: word(d.type), state: { symbol: sym(st.symbol), interval: word(st.interval) }, points } };
  });
  const f = new File([JSON.stringify({ guide: "references/drawn-lines.md", sources: kept })], "tradingview-drawing.json", { type: "application/json" });
  f.drawing = kept;   // 附件列上的字與「換掉前一份」用(renderer/tv-draw.js)
  return [f];
}
$("ta").addEventListener("paste", (e) => {
  const lines = TV.draw === true ? pasteDrawing(e.clipboardData) : null;
  if (lines) { e.preventDefault(); tdTake(lines); return; }
  const files = pasteFiles(e.clipboardData);
  if (!files) return;
  e.preventDefault();
  takeAttachments(files, "paste");
});

/* ── 輸入框自動長高 ───────────────────────────────
   照 web 工作頁的 autosize()(workspace.html:21908):先歸零再量 scrollHeight、
   上限 120px(CSS 的 max-height 同值,約 6 行 13px·1.5)。超過就自己捲。 */
const TA_MAX = 120;
function autosize() {
  const ta = $("ta");
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, TA_MAX) + "px";
}
$("ta").addEventListener("input", autosize);


/* ── model / effort 選擇器 ─────────────────────────────
   一顆觸發鈕、一個面板:上半選 model、下半是 effort 的分段軌。軌的格數**直接由所選
   model 的支援清單長出來**,所以選不到不存在的組合(Cline 有過「換 model 後舊的
   thinking 設定殘留、打出 API error」的 bug;把 effort 烤進 model 名的做法則是被
   Cursor 的用戶罵到改掉的)。
   換 model 時 effort 能留就留,留不住就落回該 model 的預設——面板不自動關,軌的格數與
   選中格當場跟著變,看得到。
   選擇按引擎各記一組(model + 每個 model 各自的 effort),存本機、跨重啟保留。 */
const MP = { kind: null, models: [], prefs: {}, model: null, freeOnly: false, displaced: null, lockRow: null };

function mpLevel(lv) { const k = "lv." + lv; const v = t(k); return v === k ? lv.charAt(0).toUpperCase() + lv.slice(1) : v; }
function mpCur() { return MP.models.find((m) => m.id === MP.model) || null; }
function mpEffort() {
  const m = mpCur(); if (!m || !m.efforts.length) return null;
  const saved = ((MP.prefs[MP.kind] || {}).efforts || {})[m.id];
  return m.efforts.includes(saved) ? saved : (m.defaultEffort || m.efforts[0]);
}
function mpSave() {
  const slot = MP.prefs[MP.kind] || (MP.prefs[MP.kind] = { efforts: {} });
  slot.model = MP.displaced || MP.model; slot.efforts = slot.efforts || {};   // 被鎖暫換時存的還是用戶自己選的那個
  window.blave.saveModelPrefs(MP.prefs);
}

/* 這個帳號用不了的 model:記在該引擎的 prefs 裡,面板上標出來(不鎖——訂閱升級之後
   就能用了,鎖死的話用戶得去刪檔)。選擇換回預設,下一句話才不會再失敗一次。 */
function mpMarkUnavailable(id) {
  const slot = MP.prefs[MP.kind]; if (!slot) return;
  slot.unavailable = Array.isArray(slot.unavailable) ? slot.unavailable : [];
  if (!slot.unavailable.includes(id)) slot.unavailable.push(id);
  if (MP.model === id && MP.defaultModel && MP.defaultModel !== id) MP.model = MP.defaultModel;
  mpSave(); mpPaint();
}
/* 綁卡前的 30 TWD 只能用 free_credit 的型號(api account_status.free_only;spec desktop-free-credit-deepseek-only v3 S1–S2)。
   鎖住的列照列、不能選;被鎖的那個記在 MP.displaced,解鎖換回去。只認 free_credit === false:舊 api 沒這欄就不鎖,交給伺服器擋 */
const mpLocked = (id) => MP.kind === "blave" && MP.freeOnly && (MP.models.find((m) => m.id === id) || {}).free_credit === false;
/* 照手上的 acct 收斂,不記轉換:mpInit 與 acctSet 誰後到都一樣。回傳畫面要不要重畫。
   free_only 明確是 false 時順手清掉 free_credit === false 的 unavailable 標記——那是 0.1.32 撞到鎖的 404 留下的
   (Blave 這條線沒有別的 404 來源),含一開始就是 false、沒有 true→false 那一下的人(複審 P2) */
function mpFreeSync() {
  if (MP.kind !== "blave" || !MP.models.length) return false;
  const was = MP.freeOnly, before = MP.model;
  if (acct) MP.freeOnly = acct.free_only === true;   // 讀不到(null)不等於沒鎖:沿用上一次,登出才清(設計稽核 #4)
  if (mpLocked(MP.model) && MP.defaultModel && !mpLocked(MP.defaultModel)) {
    MP.displaced = MP.displaced || MP.model; MP.model = MP.defaultModel;
  } else if (!MP.freeOnly && MP.displaced) {
    if (MP.models.some((m) => m.id === MP.displaced)) MP.model = MP.displaced;
    MP.displaced = null;
  }
  const slot = MP.prefs.blave, na = slot && Array.isArray(slot.unavailable) ? slot.unavailable : null;
  const keep = acct && acct.free_only === false && na ? na.filter((id) => (MP.models.find((m) => m.id === id) || {}).free_credit !== false) : na;
  if (keep !== na && keep.length !== na.length) { slot.unavailable = keep; mpSave(); return true; }
  return was !== MP.freeOnly || before !== MP.model;
}
function acctSet(s) { acct = s; if (s) acctMiss = false; if (mpFreeSync()) mpPaint(); }

/* 用那個 model 成功跑完一輪 = 現在能用了(升級了方案),把標記拿掉。 */
function mpMarkWorks(id) {
  const slot = MP.prefs[MP.kind];
  if (!slot || !Array.isArray(slot.unavailable) || !slot.unavailable.includes(id)) return;
  slot.unavailable = slot.unavailable.filter((x) => x !== id);
  mpSave(); mpPaint();
}

/* 進工作頁 / 換引擎時呼叫。型錄拿不到(沒裝、沒 token、離線)就整顆不畫——
   那時 runTurn 不帶任何旗標,行為跟沒有這個功能之前一樣。 */
const isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);

async function mpInit(kind) {
  // 先同步清空:型錄最慢要 15 秒才回來(Blave AI 走網路),這期間按送出不能把**上一個
  // 引擎**的 model 送過去(Codex 的 gpt-5.5 送給 Blave 的 proxy → 該輪失敗)。
  MP.kind = kind; MP.models = []; MP.model = null; MP.defaultModel = null; MP.displaced = null;   // freeOnly 不重設:跟著帳號走,登出才清
  $("mp").hidden = true;
  const [opt, prefs] = await Promise.all([window.blave.modelOptions(kind), window.blave.loadModelPrefs()]);
  // 舊引擎的型錄晚到(快速切換)→ 丟掉,不然會蓋掉新引擎的、還被 mpSave 寫進錯的欄位
  if (MP.kind !== kind) return;
  MP.models = (opt && opt.models) || [];
  MP.defaultModel = (opt && opt.defaultModel) || null;
  MP.provider = (opt && opt.provider) || null;   // 自帶金鑰:選單底部計費句的那一家
  // model-prefs.json 是磁碟上的檔案:內容壞掉(`"x"`、`[]`、`{"codex":"abc"}`)時
  // 正規化成空的,而不是讓 effort 怎麼點都沒反應、要刪檔才會好。
  MP.prefs = isObj(prefs) ? prefs : {};
  if (!isObj(MP.prefs[kind])) MP.prefs[kind] = {};
  if (!isObj(MP.prefs[kind].efforts)) MP.prefs[kind].efforts = {};
  $("mp").hidden = MP.models.length === 0;
  if (!MP.models.length) { MP.model = null; return; }
  const slot = MP.prefs[kind];
  const next = ((opt && opt.successors) || {})[slot.model];
  if (next && MP.models.some((m) => m.id === next)) {
    if (slot.efforts[next] === undefined && slot.efforts[slot.model] !== undefined) slot.efforts[next] = slot.efforts[slot.model];
    slot.model = next;
  }
  const saved = slot.model;
  MP.model = MP.models.some((m) => m.id === saved) ? saved : (opt.defaultModel || MP.models[0].id);
  mpFreeSync();   // 帳號狀態可能比型錄先到
  mpPaint();
}

// Codex 的型錄檔(~/.codex/models_cache.json)要等第一次 codex exec 才寫出來:剛裝好的電腦進工作頁時讀到空的,
// 選擇器就一直藏著。每輪收尾(成功失敗都算,失敗那輪也可能已寫出)再讀一次,讀到就長出來。
function mpTurnEnd() { if (MP.kind === "codex" && !MP.models.length) mpInit("codex"); }

/* 鎖住型號的原因(綁卡前只能用 free_credit 的型號):不換型號的人不必看到,點了(或在鎖住的列按 Enter / Space、方向鍵越過它)
   才在**那一列右邊**出短句(同「預設」的小字):寫在清單下會把往上開的面板撐高、整排型號上移,游標下就換成別的型號。
   同時只有最後那一列帶;關掉選單清掉。螢幕閱讀器:#mp-lock-note(sr-only)一直有完整那句、鎖住列 aria-describedby 指它,點的當下再 srSay */
function mpLockRowPaint() {
  $("mp-models").querySelectorAll(".mp-lockrow").forEach((x) => x.remove());
  const b = MP.lockRow && [...$("mp-models").querySelectorAll('[role="radio"]')].find((r) => r.dataset.id === MP.lockRow);
  if (b) { const s = document.createElement("span"); s.className = "mp-def mp-lockrow"; s.textContent = t("mp.lockedRow"); b.appendChild(s); }
}
function mpLockSay(id) { const first = !MP.lockRow; MP.lockRow = id; mpLockRowPaint(); if (first) srSay(t("mp.locked")); }
function mpPaint() {
  const m = mpCur(); if (!m) return;
  const eff = mpEffort();
  $("mp-t-model").textContent = m.name;
  $("mp-t-effort").textContent = eff ? "· " + mpLevel(eff) : "";
  $("mp-trigger").setAttribute("aria-label",
    eff ? t("mp.aria", { model: m.name, effort: mpLevel(eff) }) : t("mp.ariaNoEffort", { model: m.name }));

  const box = $("mp-models"); box.textContent = "";
  box.setAttribute("aria-label", t("mp.model"));
  MP.models.forEach((x) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "mp-row"; b.setAttribute("role", "radio");
    const on = x.id === MP.model;
    b.setAttribute("aria-checked", on ? "true" : "false"); b.tabIndex = on ? 0 : -1;
    b.dataset.id = x.id;
    const nm = document.createElement("span"); nm.textContent = x.name; nm.title = x.name; b.appendChild(nm);
    const locked = mpLocked(x.id);
    if (locked) {
      // 列上平常只留名字;點過才在這一列右邊出短句(mpLockRowPaint)
      b.classList.add("is-locked"); b.setAttribute("aria-disabled", "true"); b.setAttribute("aria-describedby", "mp-lock-note");
    } else if (((MP.prefs[MP.kind] || {}).unavailable || []).includes(x.id)) {
      b.classList.add("is-na");
      const na = document.createElement("span"); na.className = "mp-def"; na.textContent = t("mp.na"); b.appendChild(na);
    }
    if (x.id === MP.defaultModel) { const d = document.createElement("span"); d.className = "mp-def"; d.textContent = t("mp.default"); b.appendChild(d); }
    // 鎖住的列:方向鍵跳過它,走到這裡的只有滑鼠點與停在它上面按 Enter / Space,都算一次點擊
    b.addEventListener("click", (e) => {
      if (locked) { trackFeature("mp_locked_click"); MP.lockRow = null; mpLockSay(x.id); return; }   // 點了一律念
      mpPickModel(x.id, e.detail > 0);   // detail > 0 = 真的滑鼠點;鍵盤的 Enter / Space 是 0
    });
    box.appendChild(b);
  });
  mpLockRowPaint();
  const anyLocked = MP.models.some((x) => mpLocked(x.id));
  $("mp-lock-note").textContent = anyLocked ? t("mp.locked") : "";

  const rail = $("mp-rail"); rail.textContent = "";
  rail.setAttribute("aria-label", t("mp.effort"));
  const has = m.efforts.length > 0;
  rail.hidden = !has; $("mp-effort-cap").hidden = !has;
  m.efforts.forEach((lv) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "mp-seg"; b.setAttribute("role", "radio");
    const on = lv === eff;
    b.setAttribute("aria-checked", on ? "true" : "false"); b.tabIndex = on ? 0 : -1;
    b.textContent = mpLevel(lv);
    b.addEventListener("click", () => mpPickEffort(lv));
    rail.appendChild(b);
  });

  // 說明句(這個 model 的預設是什麼、越高代表什麼)是在解釋術語 → 進 tooltip。
  // 面板上那一行只留給一種**狀態**:這個 model 根本沒有 effort。
  $("mp-tipbox").textContent = has
    ? t("mp.cap", { model: m.name, level: mpLevel(m.defaultEffort || m.efforts[0]) }) : "";
  const note = $("mp-note");
  note.textContent = has ? "" : t("mp.none");
  note.hidden = !note.textContent;
  mpBillPaint();
  attachHintPaint();   // 換模型:chip 上「不讀圖」那句跟著重算(mpPaint 只在進工作頁之後跑,attachedFiles 早已宣告)
}
/* 引擎是 Blave AI 時,選單底部常駐一句「按用量從 Blave 餘額扣款 · 餘額 N TWD」(e2e 0.1.8 #101:切過去之後沒有任何地方講會扣款)。
   花錢前最後一個停留點是輸入框,所以放這裡;讀不到餘額只出前半句——那半句是規則,永遠成立。別的引擎整句與分隔線都不出 */
function mpBillPaint() {
  // 自帶 API 金鑰:錢由供應商收,只出規則那一句(沒有 Blave 餘額)。audit §2 聊天列
  if (cur === "apikey" && MP.provider) {
    $("mp-bill-div").hidden = false; $("mp-bill").hidden = false;
    $("mp-bill-rule").textContent = t("ak.bill", { p: MP.provider });
    $("mp-bill-sep").hidden = true; $("mp-bill-bal").hidden = true; $("mp-bill-bal").textContent = "";
    return;
  }
  const on = cur === "blave", n = on ? balNow() : null;
  $("mp-bill-div").hidden = !on; $("mp-bill").hidden = !on;
  if (!on) return;
  // 團隊主機的成員:不從他的餘額扣,寫誰付費(同帳號與方案那一列),不出餘額
  if (typeof teamPayer === "function" && teamPayer()) { $("mp-bill-rule").textContent = teamPayerLine(); $("mp-bill-sep").hidden = true; $("mp-bill-bal").hidden = true; $("mp-bill-bal").textContent = ""; return; }
  $("mp-bill-rule").textContent = t("mp.bill");
  $("mp-bill-sep").hidden = !n; $("mp-bill-bal").hidden = !n;
  $("mp-bill-bal").textContent = n ? t("mp.billBal", { n }) : "";
}

function mpPickModel(id, viaMouse) {
  if (id === MP.model || mpLocked(id)) return;
  MP.displaced = null;   // 自己選了一個用得了的:不再換回被鎖的那個
  const before = mpEffort();
  MP.model = id;
  const m = mpCur();
  const slot = MP.prefs[MP.kind] || (MP.prefs[MP.kind] = { efforts: {} });
  slot.efforts = slot.efforts || {};
  // 這個 model 沒選過 effort:前一個 model 的值它也支援就沿用,不支援就由 mpEffort() 落回預設
  if (!slot.efforts[id] && before && m.efforts.includes(before)) slot.efforts[id] = before;
  mpSave(); mpPaint();
  // 滑鼠開的不把焦點丟到選中列:前一個焦點是輸入框(永遠算 focus-visible),程式轉移
  // 過去的焦點會繼承它,選中列就平白多一圈白框。鍵盤開的才需要焦點落在列上。
  const sel = $("mp-models").querySelector('[aria-checked="true"]'); if (sel && !viaMouse) sel.focus();   // 不叫 cur:那是外層「現在用哪個引擎」,同名的 const 會遮住它(宣告前讀到就丟 ReferenceError)
}
function mpPickEffort(lv) {
  const slot = MP.prefs[MP.kind] || (MP.prefs[MP.kind] = { efforts: {} });
  slot.efforts = slot.efforts || {}; slot.efforts[MP.model] = lv;
  mpSave(); mpPaint();
  const cur = $("mp-rail").querySelector('[aria-checked="true"]'); if (cur) cur.focus();
}

/* 選了立即生效,面板**不自動關**(要讓人看到軌變了)。關閉 = Esc / 點面板外 / 再按
   觸發鈕,焦點一律回觸發鈕。 */
function mpOpen(viaMouse) {
  MP.lockRow = null; mpLockRowPaint();   // 每次打開都從「不說原因」開始
  if (cur === "blave" && hasToken) balLoad();   // 打開選單時重讀餘額(主行程 10 秒內用上一次的答案)
  $("mp-panel").hidden = false; $("mp").classList.add("is-open");
  $("mp-trigger").setAttribute("aria-expanded", "true");
  // 滑鼠開的不把焦點丟到選中列:前一個焦點是輸入框(永遠算 focus-visible),程式轉移
  // 過去的焦點會繼承它,選中列就平白多一圈白框。鍵盤開的才需要焦點落在列上。
  const sel = $("mp-models").querySelector('[aria-checked="true"]'); if (sel && !viaMouse) sel.focus();   // 不叫 cur:那是外層「現在用哪個引擎」,同名的 const 會遮住它(宣告前讀到就丟 ReferenceError)
}
function mpClose(refocus) {
  if ($("mp-panel").hidden) return;
  $("mp-panel").hidden = true; $("mp").classList.remove("is-open");
  MP.lockRow = null; mpLockRowPaint();
  $("mp-trigger").setAttribute("aria-expanded", "false");
  if (refocus) $("mp-trigger").focus();
}
// detail 0 = 鍵盤(Enter/Space)觸發的 click
$("mp-trigger").addEventListener("click", (e) => ($("mp-panel").hidden ? mpOpen(e.detail > 0) : mpClose(true)));
$("mp-trigger").addEventListener("keydown", (e) => {
  if (e.key === "ArrowUp" && $("mp-panel").hidden) { e.preventDefault(); mpOpen(); }
});
document.addEventListener("mousedown", (e) => { if (!$("mp").contains(e.target)) mpClose(false); });
// APG radio group:方向鍵在組內移動**並選取**,Tab 在 model 組 ↔ effort 組之間切換
/* Esc 關最上面那一層,焦點在哪都一樣:點了框裡的字、從對話清單的 ✕ 開、視窗切回來,焦點會落在 body,
   掛在各框 scrim 上的 keydown 收不到(Wei 09-23 實機)。一次只關一層;由上往下照 DOM 疊的順序 */
function escTop() {
  return !$("del-scrim").hidden ? () => { if (!cfPopEsc()) delClose(false); } : !$("rpn-scrim").hidden ? rptNewClose : !$("ns-scrim").hidden ? nsClose : !$("idea-scrim").hidden ? ideaClose : !$("cx-scrim").hidden ? cxDismiss : !$("lai-scrim").hidden ? laiClose : !$("shr-scrim").hidden ? shrClose
    : !$("lb-scrim").hidden ? lbClose : !$("set-scrim").hidden ? (rulesEscFn() || setClose) : !$("intro-scrim").hidden ? () => introClose("close") : !$("mp-panel").hidden ? () => mpClose(true)
    : !$("cs-list").hidden ? () => { csShowList(false); $("cs-toggle").focus(); } : null;
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || e.isComposing || e.keyCode === 229) return;   // 輸入法組字中的 Esc 是取消選字(同 trade.js envWire)
  const close = escTop(); if (close) { e.preventDefault(); close(); }
});
$("mp-panel").addEventListener("keydown", (e) => {
  const group = e.target.closest('[role="radiogroup"]'); if (!group) return;
  const d = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key]; if (!d) return;
  e.preventDefault();
  const items = [...group.querySelectorAll('[role="radio"]')];
  let i = items.indexOf(e.target), skipped = null;
  for (let n = 0; n < items.length; n++) {   // 跳過鎖住的列(aria-disabled);讀屏照樣讀得到它們
    i = (i + d + items.length) % items.length;
    if (items[i].getAttribute("aria-disabled") !== "true") { items[i].click(); break; }
    if (!skipped) skipped = items[i].dataset.id;
  }
  // 鍵盤走不到鎖住的列:方向鍵越過它就等於想換過去,跟點它一樣在越過的第一列出原因(這次打開只念一次;不記 mp_locked_click,那是點擊)
  if (skipped && group.id === "mp-models") mpLockSay(skipped);
});


/* ── 策略:sidebar + 報告 ─────────────────────────────
   資料就在本機(~/Blave/workspace/strategies/),主行程直接讀資料夾,沒有 api 這一層。
   sidebar 每輪結束重讀;回合結束不換頁,這一輪建的或改的那支由結果卡帶過去(results.js)。
   報告三個分頁:回測 / 進出場 由各自的檔負責畫(window.BlaveReport),這裡只管
   選中、切分頁、程式碼分頁。 */
const RP = { list: [], name: null, data: null, tab: "bt", drawn: {} };
/* 雲端那一邊選中的那支(spec §1.3:選中的策略、報告分頁各邊一份)。#rp 是共用的 DOM,資料來自主行程的 cloudStrategy
   (api 的 /cloud/strategy = 同一份 stats.json + 程式碼),用跟本機同一套 renderBacktest / renderTrades 畫。
   雲端來的字串一律 textContent;這一袋不落地、不寫 localStorage(重開 app 一律回這台電腦)。 */
const RPC = { name: null, data: null, tab: "bt", drawn: {} };
const rpBag = () => (typeof ENV !== "undefined" && ENV.cur === "cloud" ? RPC : RP);
/* 送出當下畫面上開著什麼 → 給 agent 釐清「這支 / 這裡」用(跟雲端工作頁同一份契約)。
   `env` 永遠帶(A′:操作對象隨視角走——雲端視角送出的那一句要做在雲端主機上);雲端視角指的策略是雲端那一份(RPC)。 */
function chatViewing() {
  const cloud = typeof ENV !== "undefined" && ENV.cur === "cloud", env = cloud ? "cloud" : "local", B = cloud ? RPC : RP;
  if (typeof BR !== "undefined" && BR.exp) return { env };   // 瀏覽器蓋在上面:底下那一頁沒有 hidden,但用戶看不到它。正在看的是哪一頁由主行程帶(browser/index.js openPage)
  if (typeof TR_BAGS !== "undefined" && TR_BAGS[env].open && !$("tr").hidden) return { env, view: "portfolio" };
  if (!$("rp").hidden && B.name && B.data) return { env, strategy: B.name, tab: B.tab === "bt" ? "data" : B.tab === "code" ? "code" : null };
  return { env };
}

/* 側欄策略列的 tooltip:顯示名稱 + 資料夾代號(兩支都叫「BTC 4 小時…」時分得出來);名稱就是代號時只放一次 */
function stratTip(display, name) {
  const d = typeof display === "string" ? display.trim() : "";
  return d && d !== name ? t("side.rowTip", { name: d, id: name }) : String(name || "");
}
/* 側欄名字過長截尾時,只有結尾是**完整的辨識記號**才固定成尾段,其餘整串尾端截斷(設計稽核 0.1.8 第四批 §1,取代第三批「固定最後 6 個字」:
   照字數切會切在詞中間——「勢（SOL）」「0 均線交叉」)。依序,命中就停:
   ① 「（N）」/ " (N)"(撞名另存的那一支,e2e 0.1.8 #37);② 結尾 1–2 個記號、各帶一個分隔字元(空白 / _ / -),記號 = v＋1–3 位數,
   或 1–3 位數後可接 m／h／d／w(_4h、_4h_v2、" v3");③ 結尾是 v＋1–3 位數、前一個字元不是英數也不是分隔字元(「（SOL）v2」);④ 沒有尾段。
   尾段超過 8 個字元只留最後一個記號。沒有長度門檻:放得下時頭尾相連、看不出差別。前段尾端的空白歸尾段(尾段是 white-space: pre) */
function stratNameParts(text) {
  const s = String(text == null ? "" : text);
  let m = /^(.*\S)(\s?[（(]\d{1,3}[）)])$/.exec(s);
  if (m) return { head: m[1], tail: m[2] };
  m = /^(.*?[^\s_-])((?:[ _-](?:v\d{1,3}|\d{1,3}[mhdw]?)){1,2})$/i.exec(s) || /^(.*[^A-Za-z0-9\s_-])(v\d{1,3})$/i.exec(s);
  if (m && [...m[2]].length > 8) { const k = /^(.*[^\s_-])([ _-][^ _-]+)$/.exec(s); m = k ? [s, k[1], k[2]] : null; }
  return m ? { head: m[1], tail: m[2] } : { head: s, tail: "" };
}
function stratNameFill(nm, text) {
  const p = stratNameParts(text);
  nm.textContent = p.tail ? "" : p.head;
  nm.classList.toggle("has-tail", !!p.tail);
  if (!p.tail) return;
  const h = document.createElement("span"), tl = document.createElement("span");
  h.className = "sn-head"; h.textContent = p.head; tl.className = "sn-tail"; tl.textContent = p.tail;
  nm.append(h, tl);
}
/* 沒刪成的框內文(設計稽核 0.1.12):回合中、資料夾不在不是錯誤 → 一般字;組合裡／設定讀不到 → 紅字;
   其餘(垃圾桶不收、裸 false、IPC 被擋、沒見過的 code)→ 紅字講沒刪成 + 一般字講補救(同雲端 cdel.failed + failedHint) */
function stratDelBody(code, id) {
  const soft = { TURN_RUNNING: "strat.delBusy", NOT_FOUND: "strat.delGone" }[code];
  if (soft) return { lines: [t(soft)] };
  const p = document.createElement("p"); p.className = "cf-block";
  const block = { IN_PORTFOLIO: "strat.delInPf", CONFIG_UNREADABLE: "strat.delCfgUnread" }[code];
  if (block) { p.textContent = t(block); return { lines: [], extra: p }; }
  const win = window.blave.platform === "win32";
  p.textContent = t(win ? "strat.delFailed.win" : "strat.delFailed");
  return { lines: [], extra: cdelBoth(p, t(win ? "strat.delFailedHint.win" : "strat.delFailedHint", { id })) };
}
/* 這一列要沒了(刪掉／資料夾不在):重讀清單,回同一位置的列——原本在它下面那列,沒有就上一列,清單空了 = 新增鈕(同雲端 cdelRun)。
   列是重建的,焦點不接住就掉到 BODY */
async function stratRefreshAt(name) {
  // 照畫面上看得見的列找位置:有資料夾時顯示順序 ≠ RP.list,收合組的列是 hidden、焦點給它會掉到 body
  const vis = () => [...$("strat-list").querySelectorAll(".strat-wrap")].filter((w) => !w.hidden);
  const at = Math.max(0, vis().findIndex((w) => w.dataset.name === name));
  await stratRefresh(false);
  const rows = vis().map((w) => w.querySelectorAll(".strat-row")[0]).filter(Boolean);
  return rows[Math.min(at, rows.length - 1)] || $("strat-add");
}
// 回合中主行程不給刪(硬鎖,Wei 10-17):✕ 照畫、aria-disabled,點了不刪也不講原因(Wei 10-24)。列多半是回合開始前畫的,鎖要跟著 running 走(本機、雲端兩個清單都掃)
function stratDelSync() { ["strat-list", "strat-list-cloud"].forEach((id) => { const box = $(id); if (box) box.querySelectorAll(".cs-del").forEach((d) => busyLock(d, csAnyTurn())); }); }   // 機器層級:主行程分不出哪一輪碰了哪一支,任何回合都擋(技術方案 §1.1)
async function stratRefresh(turnEnd) {
  if (typeof sfBeforeRebuild === "function") await sfBeforeRebuild();   // 偏好讀好、拖拉中等拖完、旗標面板開著先收(renderer/stratflags.js)
  const before = new Map(RP.list.map((x) => [x.name, x]));
  RP.list = await window.blave.listStrategies();
  if (typeof sfApplyOrder === "function") RP.list = sfApplyOrder(RP.list, SF.order);   // 用戶拖過的順序先、其餘照主行程的「最近動過在上」
  const box = $("strat-list");
  box.querySelectorAll(".strat-wrap").forEach((n) => n.remove());   // 組標題由 sgLayout 自己清
  $("strat-empty").hidden = RP.list.length > 0;
  RP.list.forEach((x) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "strat-row";
    if (x.name === RP.name) b.setAttribute("aria-current", "true");
    b.dataset.name = x.name;
    const nm = document.createElement("span"); nm.className = "strat-name";
    stratNameFill(nm, x.displayName || x.name); nm.title = stratTip(x.displayName, x.name);
    b.append(nm);
    // 再點一次選中的那支 = 取消選取、回 welcome;展開層蓋著時先收展開層(trade.js sideReclick)。Enter / Space 在按鈕上就是 click;列不重建,焦點留在這一列
    b.addEventListener("click", () => {
      if (typeof SF !== "undefined" && SF.justDragged) return;   // 拖完放開那一下的 click 不是點選
      if (x.name === RP.name) sideReclick(() => stratSelect(null)); else { brYield(); stratSelect(x.name); }
    });
    // 列尾是刪除鈕,不是 Sharpe(Wei):數字在報告裡就有,清單上要的是能整理。
    // 按鈕不能包按鈕,所以外面多一層 wrap,刪除鈕絕對定位在列尾(同對話清單)。
    const wrap = document.createElement("div"); wrap.className = "strat-wrap cs-row"; wrap.dataset.name = x.name;
    const del = armedDelete(wrap, t(window.blave.platform === "win32" ? "strat.del.win" : "strat.del"), async () => {
      const r = await window.blave.deleteStrategy(x.name);
      if (r === true) { if (typeof sfForget === "function") sfForget(x.name); if (typeof sugCollapse === "function") sugCollapse(); (await stratRefreshAt(x.name)).focus(); return; }
      // 沒刪成一律開框講原因,包括裸 false / null(IPC 被擋)與沒見過的 code。資料夾不在 = 先重讀,關框後焦點回到同位置那一列
      const code = r && r.code;
      const opener = code === "NOT_FOUND" ? await stratRefreshAt(x.name) : b;
      const title = t("cdel.title", { name: (x.displayName || x.name).slice(0, 40) });
      confirmBox({ title, ...stratDelBody(code, x.name), ok: t("cdel.gotIt"), opener, single: true, onOk: () => {},
        alt: code === "IN_PORTFOLIO" ? { label: t("cdel.goPos"), onOk: () => { brYield(); poOpen("cfg"); } } : null });
    }, false, window.blave.platform === "win32" ? "strat.delConfirm.win" : "strat.delConfirm");
    busyLock(del, csAnyTurn()); del.onBusy = () => busyHit("del");
    wrap.append(b);
    if (typeof sfRowActions === "function") sfRowActions(wrap, b, x);   // 旗標鈕在名字與 ✕ 之間
    wrap.append(del);
    box.appendChild(wrap);
  });
  if (typeof sgLayout === "function") sgLayout(box, SF_LOCAL, RP.list);   // 資料夾:列照組重排、插組標題、收合的列 hidden(renderer/stratgroups.js)
  if (typeof envPaintLocalDots === "function") envPaintLocalDots();   // 列是重建的:呼吸點不等下一輪輪詢
  if (typeof libStratChanged === "function") libStratChanged();      // 策略庫列上的「已安裝」跟著本機清單走(renderer/library.js)
  RP.loaded = true; if (typeof wcSync === "function") wcSync();      // 歡迎頁等第一次清單讀完才出現,卡扣掉已裝的(renderer/welcome.js)
  // 回合結束不換頁(結果卡 spec §1:中欄只因用戶點擊換內容;這一輪做了什麼由 results.js 出卡)。
  // 看著的那支這一輪被動過 → 原地重讀重畫,分頁不動:不然人看著舊數字、卡上是新數字
  if (turnEnd && RP.name && typeof resStratSub === "function") {
    const was = before.get(RP.name), now = RP.list.find((x) => x.name === RP.name);
    // 只跑了樣本外驗證的那一輪:不出結果卡(web 也沒有),但開著的分頁要原地換成新結果
    if (was && now && (resStratSub(was, now) || (now.wfMtime || 0) !== (was.wfMtime || 0))) { await stratReload(RP.name); return; }
  }
  // 選中的那支被刪了 → 回 welcome
  if (RP.name && !RP.list.some((x) => x.name === RP.name)) stratSelect(null);
}

/* 選取換到別列、焦點還停在同一份清單的舊列上 → 焦點跟到選中那一列。否則框會留在沒被選中的那一列:滑鼠點過一列、
   之後按過任何鍵(Cmd+Tab 也算),那一列就是 :focus-visible,再由結果卡／拉回等程式換選取,框就留在原地(Wei 11-07 截圖)。
   用 focus() 搬:舊列沒有框(只用滑鼠)時新列也不會有。焦點不在清單的列上(輸入框、中欄)就不搶 */
function stratFocusFollow(listId, name) {
  const ae = document.activeElement, box = document.getElementById(listId);
  if (!name || !box || !ae || !ae.classList.contains("strat-row") || !box.contains(ae) || ae.dataset.name === name) return;
  const w = [...box.querySelectorAll(":scope > .strat-wrap")].find((x) => x.dataset.name === name && !x.hidden);
  const r = w && w.querySelector(".strat-row");
  if (r) r.focus({ preventScroll: true });
}
async function stratSelect(name, force) {
  if (name && typeof sgReveal === "function") sgReveal("local", name);   // 所在資料夾收合就展開、捲到看得見;在提早 return 之前,同一支收合後再按結果卡也會展開
  if (name === RP.name && !force) return;
  if (name) trLeave();   // 中欄一次只有一個視圖:選了策略就離開自動下單頁(trade.js)
  if (name && typeof libLeave === "function") libLeave("local");   // 策略庫也收(renderer/library.js)
  if (name && typeof rptLeave === "function") rptLeave("local");   // 報告也收(renderer/reports.js)
  const prev = RP.name;
  RP.name = name; RP.drawn = {};
  $("strat-list").querySelectorAll(".strat-row").forEach((b) => {
    if (b.dataset.name === name) b.setAttribute("aria-current", "true");
    else b.removeAttribute("aria-current");
  });
  if (name !== prev && typeof stratFocusFollow === "function") stratFocusFollow("strat-list", name);   // force 重選同一支(回合結束重抓)不搬
  // 中欄誰該出現由 envShowMain 決定(trade.js):雲端視角時這台電腦的三個視圖都收著,選中的那支照記、切回來才出現
  if (!name) { RP.data = null; envShowMain(); return; }
  RP.data = await window.blave.loadStrategy(name);
  if (RP.name !== name) return;                 // 等資料的時候用戶又點了別支
  if (!RP.data) { stratSelect(null); return; }
  envShowMain();
  // 在看雲端時本機這邊被 agent 動了(每輪結束的 stratRefresh):只記下,切回來 rpRepaint 再畫——那時 #rp 開著的是雲端那支,不可以拿本機的頁首去蓋它
  if (rpBag() === RP && !$("rp").hidden) { rpPaintHead(RP); rpShowTab(rpTab(RP)); }
}
// 選中那支換了資料、人還在原地(stratRefresh 回合結束):同 stratSelect 的後半,但不離開別的視圖、不換分頁
async function stratReload(name) {
  const d = await window.blave.loadStrategy(name);
  if (RP.name !== name) return;
  if (!d) { stratSelect(null); return; }
  RP.data = d; RP.drawn = {};
  if (rpBag() === RP && !$("rp").hidden) { rpPaintHead(RP); rpShowTab(rpTab(RP)); }
}
/* 報告頁首(名字、說明、程式碼分頁)換成這一袋的。「送上雲端」只有這台電腦的策略才畫(雲端那份本來就在雲端);「拉回」在側欄列尾,不在這裡 */
function rpPaintHead(B) {
  $("rp-name").textContent = B.data.displayName || B.name;
  // 只放說明,不附資料夾代號(Wei):代號滑過 sidebar 那一列的 title 看得到
  $("rp-desc").textContent = B.data.description || "";
  $("rp-name").title = $("rp-name").textContent; $("rp-desc").title = B.data.description || "";   // 單行截斷,全文放 title
  hoPaint();   // 頁首右側:這台電腦那支 =「送上雲端」,雲端那支 =「拉回這台電腦」(renderer/handoff.js)
  $("rp-code-pre").textContent = B.data.code || "";
  if (typeof xpPaint === "function") xpPaint();   // 分頁列右端「轉出程式碼」+ 程式碼分頁的檔案切換(renderer/export.js)
  if (typeof verPaint === "function") verPaint(B);   // 第二行的版本觸發器 + 時光機橫幅(renderer/versions.js)
  if (typeof rpPaintLogic === "function") rpPaintLogic();   // 在 verPaint 之後:看舊版時說明收起,邏輯跟著收
  if (typeof udPaintRp === "function") udPaintRp(B === RP ? B.name : null);   // 這支用到、過期的手動資料那一句(renderer/userdata.js;雲端那支沒有)
}
/* 策略邏輯(mockup 方案 A):說明行尾「策略邏輯」,點開在頁首第二行下面展開,五個分頁都看得到。內容是策略檔寫的字
   (本機 main.js stratLogic、雲端 cloud.js logicOf),一律 textContent。展開狀態全站一個(不分策略、不分視角),喜歡常開的人開一次就好。
   沒有邏輯(舊策略、舊快取)或看舊版(versions.js 把 #rp-desc 收起:說明與邏輯寫的都是目前版)時那顆字不出,頁首跟今天一樣 */
const RP_LOGIC_KEY = "ws_logic_open";
const RP_LOGIC_LABEL = { entry: "rp.logic.entry", exit: "rp.logic.exit", stop: "rp.logic.stop" };
/* 策略庫裝的那支:依介面語言換成上架時寫的說明(spec strategy-logic-i18n-0159 §7.4)。只有安裝檔解出的邏輯跟上架碼解出的一模一樣時才換——
   用戶或 agent 改過策略就繼續顯示自己的字。api 沒部署、沒譯文、讀不到都照舊讀碼。結果依 (id, 語言) 收在 RP_LOGIC_I18N,拿到就重畫 */
const RP_LOGIC_I18N = new Map();   // `${id}:${LANG}` → { logic, logicCode } | null(問過、沒有)
function rpSameLogic(a, b) {
  if (!a || !b) return !a && !b;
  if (typeof a.text === "string" || typeof b.text === "string") return a.text === b.text;
  const same = (x, y) => (x || []).length === (y || []).length && (x || []).every((r, i) => r === y[i]);
  return same(a.entry, b.entry) && same(a.exit, b.exit) && same(a.stop, b.stop);
}
function rpLogicOf(d) {
  if (!Number.isInteger(d.sourceId) || d.sourceId <= 0) return d.logic;
  const k = d.sourceId + ":" + LANG;
  if (!RP_LOGIC_I18N.has(k)) {
    RP_LOGIC_I18N.set(k, null);
    Promise.resolve(window.blave.strategyLogicI18n(d.sourceId, LANG)).then((v) => { RP_LOGIC_I18N.set(k, v || null); if (v && v.logic) rpPaintLogic(); }, () => {});
    return d.logic;
  }
  const v = RP_LOGIC_I18N.get(k);
  return v && v.logic && rpSameLogic(d.logic, v.logicCode) ? v.logic : d.logic;
}
function rpPaintLogic() {
  const B = rpBag(), d = (B && B.data) || {}, lg = rpLogicOf(d), tog = $("rp-logic-tog"), body = $("rp-logic");
  const show = !!lg && !$("rp-desc").hidden, open = show && lsGet(RP_LOGIC_KEY) === "1";
  tog.hidden = !show; tog.setAttribute("aria-expanded", String(open));
  $("rp").classList.toggle("is-logic-open", open);
  $("rp-desc").title = open ? "" : d.description || "";   // 展開時說明完整換行,tooltip 多餘
  body.hidden = !open; body.textContent = "";
  if (!open) return;
  if (typeof lg.text === "string") { const p = document.createElement("p"); p.className = "lg-free"; p.textContent = lg.text; body.appendChild(p); return; }
  const dl = document.createElement("dl"); dl.className = "lg";   // 同網頁 .mh-logic-grid:dt 組名、dd 規則清單
  for (const k of Object.keys(RP_LOGIC_LABEL)) {
    if (!Array.isArray(lg[k]) || !lg[k].length) continue;
    const dt = document.createElement("dt"); dt.dataset.i18n = RP_LOGIC_LABEL[k]; dt.textContent = t(RP_LOGIC_LABEL[k]);
    const dd = document.createElement("dd"), ul = document.createElement("ul");
    for (const r of lg[k]) { const li = document.createElement("li"); li.textContent = r; ul.appendChild(li); }
    dd.appendChild(ul); dl.append(dt, dd);
  }
  body.appendChild(dl);
}
$("rp-logic-tog").addEventListener("click", () => {
  const open = $("rp-logic-tog").getAttribute("aria-expanded") !== "true";
  lsSet(RP_LOGIC_KEY, open ? "1" : "0"); rpPaintLogic();
  if (open) trackFeature("strategy_logic");
});
// 切視角之後:#rp 是共用的 DOM,頁首與圖都要換成這一邊選中的那支;圖若是在另一邊時畫的(容器藏著、量不到寬)也重畫
function rpRepaint() {
  const B = rpBag();
  if ($("rp").hidden || !B.data) return;
  B.drawn = {}; rpPaintHead(B); rpBodyPaint(B);
}
/* 報告本體:雲端那一份還在路上(pending: "loading")或讀不到("error")時,分頁列與三個分頁收起來,
   只放一行等待(沿用 .cx-wait + .spin16,同自動下單頁等回報那一句)或讀不到 +〔重新查看〕 */
/* 等待那一行的時機(canon › Loader › 時機;設計稽核 005 第 7 條):200ms 內拿到就不畫(網路快時不閃一下);畫了就至少撐 300ms。
   rpWaitShownAt = 這一次的等待真的出現在畫面上的時間(0 = 還沒出現) */
const RP_WAIT_DELAY_MS = 200, RP_WAIT_MIN_MS = 300;
let rpWaitShownAt = 0;
// 拿到報告時還要再等多久才換掉等待那一行:沒出現過 → 0;出現了 → 補滿 300ms。純函式
function rpWaitHold(shownAt, now) { return shownAt ? Math.max(0, RP_WAIT_MIN_MS - (now - shownAt)) : 0; }
/* ── 鈕內等待(spec loader-2026-12-11 §一.2;tests/check_shell_wait.js 從原文切出來跑):同上一套時機,給「照狀態整塊重畫」的畫面用。
   只記狀態、不碰 DOM:按下記在途(擋重入);200ms 還沒回來標成已出環並叫 repaint();waitEnd 出環過就補滿 300ms 才清。
   各家建鈕時看 waitShown(key) 決定畫不畫環。waitDrop = 關框／換交易所時丟掉(還在路上的那支回來後自己看狀態物件換了沒) */
const WAIT_LIVE = new Map();
function waitBegin(key, repaint) {
  if (WAIT_LIVE.has(key)) return false;
  const w = { shownAt: 0, timer: null };
  w.timer = setTimeout(() => { w.timer = null; if (WAIT_LIVE.get(key) !== w) return; w.shownAt = Date.now(); if (repaint) repaint(); }, RP_WAIT_DELAY_MS);
  WAIT_LIVE.set(key, w);
  return true;
}
async function waitEnd(key, repaint) {
  const w = WAIT_LIVE.get(key); if (!w) return;
  if (w.timer) { clearTimeout(w.timer); w.timer = null; }
  const hold = rpWaitHold(w.shownAt, Date.now());
  if (hold) await new Promise((r) => setTimeout(r, hold));
  if (WAIT_LIVE.get(key) === w) WAIT_LIVE.delete(key);
  if (repaint) repaint();
}
function waitDrop(key) { const w = WAIT_LIVE.get(key); if (w && w.timer) clearTimeout(w.timer); WAIT_LIVE.delete(key); }
function waitBusy(key) { return WAIT_LIVE.has(key); }
function waitShown(key) { const w = WAIT_LIVE.get(key); return !!(w && w.shownAt); }
/* ── 鈕內等待到此 ── */
function rpBodyPaint(B) {
  const w = $("rp-wait"), pend = B.data && B.data.pending;
  if (!pend) { rpShowTab(rpTab(B)); return; }
  $("rp-tabs").hidden = true; $("rp-nobt").hidden = true;
  for (const k of ["bt", "tr", "rob", "wf", "xt", "code"]) $("rp-" + k).hidden = true;
  w.hidden = false; w.textContent = "";
  const line = document.createElement("p");
  if (pend === "loading") {
    line.className = "cx-wait"; const sp = document.createElement("span"); sp.className = "spin16"; sp.setAttribute("aria-hidden", "true");
    line.append(sp, t("tr.loading")); line.hidden = true; w.appendChild(line);
    rpWaitShownAt = 0;
    setTimeout(() => { if (line.isConnected && !w.hidden) { line.hidden = false; rpWaitShownAt = Date.now(); } }, RP_WAIT_DELAY_MS);   // 已經換成報告(w 收起)就不翻出來
    return;
  }
  // 讀不到:句子只講事實(旁邊就是〔重新查看〕,不再叫人「再點一次」);重試是資料 panel 的 Retry = 描邊鈕,放在句子下一行
  line.className = "plan-err"; const m = document.createElement("span"); m.className = "fault-mark"; m.setAttribute("aria-hidden", "true");
  const again = document.createElement("button"); again.type = "button"; again.className = "btn-out"; again.id = "rp-retry"; again.textContent = t("plan.recheck");
  again.addEventListener("click", () => rpCloudSelect(RPC.name, true));
  line.append(m, t("tr.cloud.reportUnreach")); w.append(line, again);
}
/* 雲端清單點一支(trade.js 的 envPaintSide):中欄畫雲端那一份的報告。null = 收掉、回雲端自動下單頁(#tr-nav)。
   讀不到 / 雲端現在沒有這一份 → 收掉選取、在回到的自動下單頁紅字槽講一句;不退回去讀這台電腦的同名那支。
   被刪、429、斷網都壓成 null,分不出來,所以同一句、不講要等幾秒。紅字槽被指令的失敗佔著時不蓋它(那句更要緊),只唸給報讀器。 */
/* 點過的雲端報告留一份:再點同一支先畫這份、背景再抓(同網頁工作頁「先有東西、抓到才換」);rpcSeq = 最後一次點的那一趟 */
const RPC_CACHE = new Map();
let rpcSeq = 0;
/* 雲端主機把新結果同步到平台比回合結束晚幾秒到幾十秒,回合結束那一次重抓常拿到舊的;從網頁發起的回合這裡也收不到結束。
   由清單輪詢接(rpCloudWatch):開著那支的內容指紋變了才補抓。基準在選中時記,選的那一下已經抓過;回合中只記欠著,結束時補 */
const RPC_SEEN = { name: null, sig: null };
let rpcOwed = false;
// api 逐檔的 sig;部署前寫入的舊快取沒有 sig 才看 updated_at。兩個都沒有 = null = 不追蹤(否則每輪都當成變了)
function rpCloudSig(x) { return !x ? null : x.sig != null ? x.sig : x.mtime != null ? x.mtime : null; }
// 還沒拿到報告時那一袋的 data:頁首先放清單上的名字,本體由 rpBodyPaint 畫等待 / 讀不到
function rpPending(name, state) {
  const x = envCloudList(TR_BAGS.cloud.st).find((y) => y.name === name);
  return { name, displayName: x ? x.displayName : name, description: "", code: "", stats: null, pending: state };
}
function rpCloudPaint() {
  trPaint();                                      // envShowMain 會把 #rp 掀開(仍在雲端視角時)
  if (!$("rp").hidden && ENV.cur === "cloud") { rpPaintHead(RPC); rpBodyPaint(RPC); }
}
async function rpCloudSelect(name, force) {
  if (name && typeof sgReveal === "function") sgReveal("cloud", name);
  if (name === RPC.name && !force) return;
  const seq = ++rpcSeq;
  const prev = RPC.name;
  RPC.name = name; RPC.drawn = {}; rpcOwed = false;
  if (name !== prev && typeof stratFocusFollow === "function") stratFocusFollow("strat-list-cloud", name);   // 先搬焦點再重建:重建照焦點所在的那一列接回(trade.js envPaintSide keep)
  if (RPC_SEEN.name !== name) { RPC_SEEN.name = name; RPC_SEEN.sig = name ? rpCloudSig(envCloudList(TR_BAGS.cloud.st).find((y) => y.name === name)) : null; }
  if (name && typeof libLeave === "function") libLeave("cloud");   // 雲端視角的策略庫也收(renderer/library.js)
  if (name && typeof rptLeave === "function") rptLeave("cloud");   // 雲端視角的報告也收(renderer/reports.js)
  if (name && typeof trLeave === "function") trLeave("cloud");   // 同這台電腦:選了策略就離開自動下單頁,取消選取落回雲端的歡迎頁
  ENV.sig.side = null;                            // 側欄的 aria-current 跟著換
  const C = TR_BAGS.cloud;
  if (!name) { RPC.data = null; trPaint(); return; }
  if (C.alertSrc === "report") trAlert("", null, C);   // 上一版讀不到時講在自動下單頁的那句:收掉
  // 先換頁,不等雲端:有快取就畫快取,沒有就畫「載入中…」
  const cached = RPC_CACHE.get(name) || null;
  RPC.data = cached || rpPending(name, "loading");
  rpCloudPaint();
  const d = await C.api.loadStrategy(name);
  if (seq !== rpcSeq || RPC.name !== name) return;   // 等的時候又點了別支 / 切走了:最後一次點的算,這一份不畫
  if (!cached) {                                  // 等待那一行出現過:撐滿 300ms 再換,不閃
    const hold = rpWaitHold(rpWaitShownAt, Date.now());
    if (hold) { await new Promise((r) => setTimeout(r, hold)); if (seq !== rpcSeq || RPC.name !== name) return; }
  }
  if (!d) {
    if (cached) return;                           // 背景重抓失敗:手上那份照留
    RPC.data = rpPending(name, "error"); rpCloudPaint();   // #rp-wait 是 role=status:換成讀不到那一句時就會唸,不再另外 srSay(會唸兩遍)
    return;
  }
  RPC_CACHE.set(name, d);
  if (cached && JSON.stringify(cached) === JSON.stringify(d)) return;   // 背景重抓沒變:不重畫(圖不閃)
  RPC.data = d; RPC.drawn = {};
  rpCloudPaint();
}
// 雲端清單每輪重讀:看著的那支不在了(被刪、換了帳號)→ 收掉
function rpCloudPrune(list) {
  for (const k of [...RPC_CACHE.keys()]) if (!list.some((x) => x.name === k)) RPC_CACHE.delete(k);   // 不在清單上的報告不留
  if (RPC.name && !list.some((x) => x.name === RPC.name)) rpCloudSelect(null);
}
// 清單輪詢每輪叫:只在雲端視角比(本機視角不動基準,切回來那一輪 trPoll 立刻再跑,照樣比得出來)
function rpCloudWatch(list) {
  if (ENV.cur !== "cloud" || !RPC.name || RPC_SEEN.name !== RPC.name) return;
  const sig = rpCloudSig(list.find((x) => x.name === RPC.name));
  if (sig == null || sig === RPC_SEEN.sig) return;
  RPC_SEEN.sig = sig;
  if (csAnyTurn()) { rpcOwed = true; return; }   // 任何回合在跑:結束再補(回合可能正在改這一支)
  rpCloudRefetch(RPC.name);
}
/* 報告會畫出來的「有新結果」:live 策略每根 K 重寫 stats(K 線尾、進出場、績效都會動),那些不算——只看明確回測的時戳、碼、掃描、
   樣本外、版本、名字說明。舊 stats 沒有 Generated At 才退回整份比 */
function rpCloudShownSig(d) {
  if (!d) return "";
  const s = d.stats || null, ga = s ? (s["Generated At"] != null ? s["Generated At"] : JSON.stringify(s)) : null;
  return JSON.stringify([d.pending || null, d.displayName, d.description, d.code, ga, d.scan || null, d.wf || null, d.versions || null]);
}
/* 輪詢接到的補抓:同 rpWfRefetch 只在背景抓、不先畫。有新結果 → 整片重畫;只是 live 的每根 K 變動 → 只換資料,眼前這一頁不拆(K 線縮放、
   焦點不被每根 K 重設),別的分頁切過去再畫 */
function rpCloudRefetch(name) {
  rpcOwed = false;
  const seq = rpcSeq;
  Promise.resolve(TR_BAGS.cloud.api.loadStrategy(name)).then((d) => {
    if (!d || seq !== rpcSeq || RPC.name !== name) return;
    if (csAnyTurn()) { rpcOwed = true; return; }   // 抓的期間回合開跑了:同一道守門,結束再補
    const was = RPC.data;
    RPC_CACHE.set(name, d); RPC.data = d;
    if (rpCloudShownSig(was) !== rpCloudShownSig(d)) { RPC.drawn = {}; rpCloudPaint(); }
    else RPC.drawn = RPC.tab && RPC.drawn[RPC.tab] ? { [RPC.tab]: true } : {};
  }).catch(() => {});
}

/* 重新畫報告時停在哪個分頁:沒有回測 → 程式碼。還原後重跑中 / 沒完成(stats.json 已移開)不算沒有回測:
   回測分頁由 versions.js 畫那一版存的結果,人不該被每次輪詢拉到程式碼(spec-strategy-versions-restore-in-place §13) */
function rpTab(B) { return B.data && (B.data.stats || (typeof verHolds === "function" && verHolds(B))) ? B.tab : "code"; }
/* 分頁第一次被看到才畫(進出場那張 K 線圖不便宜);同一支策略切回來不重畫。畫的是現在這一邊那一袋(RP / RPC)。 */
function rpShowTab(tab) {
  if (typeof verShowTab === "function" && verShowTab(tab)) return;   // 正在看舊版:四個分頁由 versions.js 畫
  const B = rpBag();
  B.tab = tab;
  const has = !!(B.data && B.data.stats);
  // 回測沒有逐筆紀錄(組合策略 Type C 調的是一籃子權重;0 筆的也算):不出進出場分頁,同網頁(has_trades)
  const noTr = has && !(Array.isArray(B.data.stats.trades) && B.data.stats.trades.length);
  if (noTr && tab === "tr") B.tab = tab = "bt";
  $("rp-wait").hidden = true; $("rp-tabs").hidden = false;   // 等待 / 讀不到那一行(rpBodyPaint)收起
  $("rp-tabs").querySelectorAll(".rp-tab").forEach((b) => {
    const on = b.dataset.tab === tab;
    b.setAttribute("aria-selected", on ? "true" : "false");
    b.disabled = !has && b.dataset.tab !== "code";
    if (b.dataset.tab === "tr") b.hidden = noTr;
  });
  if (typeof rpTabRevealSelected === "function") rpTabRevealSelected();   // 測試會單獨切出 rpShowTab 來跑,守一下
  rpNobtPaint(B, has);
  for (const k of ["bt", "tr", "rob", "wf", "xt", "code"]) $("rp-" + k).hidden = k !== tab;
  if (!has || B.drawn[tab]) return;
  B.drawn[tab] = true;
  const R = window.BlaveReport || {};
  if (tab === "bt" && R.renderBacktest) R.renderBacktest($("rp-bt"), B.data.stats);
  if (tab === "bt" && typeof perfPaint === "function") perfPaint(B);   // 上線中策略的「更新績效」掛在 meta 列尾(renderer/perf.js)
  if (tab === "tr" && R.renderTrades) R.renderTrades($("rp-tr"), B.data.stats, { chart: rpChartSource(B) });
  // 參數掃描(report-robust.js 不碰桌面版全域:i18n、掃描鈕的送出、回合狀態、meta 那一行都從這裡交進去)
  if (tab === "rob" && R.renderRobust) R.renderRobust($("rp-rob"), { stats: B.data.stats, scan: B.data.scan || null, code: B.data.code, name: B.name }, rpRobOpts());
  // 樣本外驗證(report-wf.js 同樣不碰桌面版全域;閘門、送出、回合狀態都從這裡交進去)
  if (tab === "wf" && R.renderWf) R.renderWf($("rp-wf"), rpWfData(B.data, B.name), rpWfOpts());
  // 成交測試(report-xt.js 同樣不碰桌面版全域);霧上的〔更新績效〕要 perfPaint 接上疊層與輪詢(renderer/perf.js)
  if (tab === "xt" && R.renderXt) {
    const o = rpXtOpts(B); $("rp-xt").dataset.behind = String(o.behind);
    R.renderXt($("rp-xt"), rpXtData(B), o); if (typeof perfPaint === "function") perfPaint(B);
  }
}
/* 進出場分頁往左補的分塊來源:這台電腦讀 strategies/<name>/chart/,雲端打 /cloud/chart_data(都在主行程,renderer 只給名字與塊號) */
function rpChartSource(B) {
  const name = B.name, cloud = B === RPC;
  if (!name || !window.blave || !(cloud ? window.blave.cloudChart : window.blave.loadChart)) return null;
  return {
    manifest: () => (cloud ? window.blave.cloudChart({ name, part: "manifest" }) : window.blave.loadChart({ name, part: "manifest" })),
    chunk: (cid, hash) => (cloud ? window.blave.cloudChart({ name, part: "chunk", cid }) : window.blave.loadChart({ name, part: "chunk", cid, hash })),
  };
}
/* 分頁列正下方那一格(#rp-nobt),三態互斥:缺金鑰 > Type B 沒有回測 > 沒有回測。
   缺金鑰只在這台電腦的視角講(missingSources 是主行程拿這台的資料來源清單比出來的),有沒有回測都講:舊數字還在,但下一次跑不起來。
   Type B 本來就沒有回測,不叫人去跑(e2e 0.1.8 #67)。一般兩態的 key 放在 data-i18n 上,切語言時 applyStatic 照 key 重譯;
   缺金鑰那態有鈕,拿掉 data-i18n(不然 applyStatic 的 textContent 會把鈕洗掉),由 applyStatic 叫這支重畫 */
function rpMissKey(miss, typeB) {
  const k = (typeB ? "rp.missKeyB" : "rp.missKey") + (miss.length === 1 ? ".one" : miss.length === 2 ? ".two" : ".many");
  return t(k, { a: miss[0], b: miss[1] || "", n: miss.length, k: miss.length - 2 });
}
function rpNobtPaint(B, has) {
  const nb = $("rp-nobt"), typeB = typeof xpIsTypeB === "function" && xpIsTypeB(B.data);
  const miss = B === RP && !(typeof ENV !== "undefined" && ENV.cur === "cloud") && B.data && Array.isArray(B.data.missingSources) ? B.data.missingSources.filter((x) => typeof x === "string" && x) : [];
  if (!miss.length) {
    // 拉回來、這台電腦正在跑第一次回測:搬家那一行已經在講,不再叫人請 agent 跑(renderer/handoff.js)
    nb.classList.remove("is-miss"); nb.hidden = has || (B === RP && typeof hoPullRunning === "function" && hoPullRunning(B.name));
    nb.dataset.i18n = typeof xpIsTypeB === "function" && xpIsTypeB(B.data) ? "rp.noBtB" : "rp.noBt"; nb.textContent = t(nb.dataset.i18n);
    return;
  }
  delete nb.dataset.i18n; nb.textContent = ""; nb.classList.add("is-miss"); nb.hidden = false;
  const txt = document.createElement("span"); txt.className = "t"; txt.textContent = rpMissKey(miss, typeB);
  const go = document.createElement("button"); go.type = "button"; go.className = "btn-out"; go.textContent = t("rp.missKey.go");
  go.setAttribute("aria-haspopup", "dialog"); go.addEventListener("click", (e) => rpGoDataSrc(e.currentTarget));
  nb.append(txt, go);
}
// 交給 report-robust.js 的環境:送出的那一輪還在不在跑(live)與這一袋是哪一邊(scope:本機 / 雲端同名策略的「已送出」不互相污染)
function rpRobOpts() {
  const R = window.BlaveReport || {};
  return { t, live: (s) => csTurnLive(s.sid, s.turn), scope: rpBag() === RPC ? "cloud" : "local", onScan: rpRobAsk, buildMeta: R.buildMeta, resync: rpRobSync, refocus: rpRobRefocus };
}
/* 〔加金鑰〕:就地開加金鑰框(renderer/datasrc.js),缺幾把就幾格、一次存完;存好那一格消失(rpSrcChanged),焦點回策略頁標題。
   names 不給 = 策略頁那一格缺的;送上雲端那一行帶它自己的(renderer/handoff.js)。missing_key_go = 開框 */
function rpGoDataSrc(opener, names, from) {
  trackFeature("missing_key_go");
  const miss = names || (RP.data && Array.isArray(RP.data.missingSources) ? RP.data.missingSources : []);
  srcFillOpen(miss, from || "strat", opener, () => $("rp-name"));
}
// 資料來源存好 / 刪掉之後:看著的那支重讀,缺金鑰那一格跟著變(stratReload 自己守「現在畫的是不是這台電腦那袋」)
function rpSrcChanged() { if (RP.name) return stratReload(RP.name); }   // 回 promise:加金鑰框存好後等那一格換掉,才判開框的鈕還在不在、焦點交給誰
/* 「開始掃描 / 重新掃描」:確認框 → 固定訊息進對話(同雲端工作頁 robAskScan)。不覆寫 viewing:rpBag()===RPC ⇔ ENV.cur==="cloud" ⇔ chatViewing 本來就回 env:cloud,
   而且還帶著 strategy 欄位(覆寫成 { env } 會把它丟掉)。回 Promise<CS.away|false> = 跑起來的那一輪(哪一條、第幾輪);取消的話不會 resolve(模組不等它,沒有東西掛在上面)。
   info(report-robust.js scanInfo):這次會用的期間 / 手續費(現在的回測)列在框裡;重新掃描另列上次的兩軸,訊息寫明範圍(spec-0.1.12-scan-stale §4) */
function rpRobAsk(name, opener, begin, info) {
  const now = (info && info.now) || {}, grid = info && info.rescan ? info.grid : null, D = "—";
  const mk = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  // kv 的 dd 是 font:inherit:數字自己包 .mono(數字與漢字不共用字體)
  const monoTpl = (tpl, vars) => { const s = mk("span"); String(tpl).split(/(\{\w+\})/).forEach((p) => { const m = /^\{(\w+)\}$/.exec(p); if (m && m[1] in vars) s.appendChild(mk("span", "mono", vars[m[1]])); else if (p) s.appendChild(document.createTextNode(p)); }); return s; };
  const extra = document.createDocumentFragment(), dl = mk("dl", "cf-rows kv");
  const row = (k, v) => { const r = mk("div", "cf-row"), dd = mk("dd"); dd.appendChild(v); r.append(mk("dt", "", k), dd); dl.appendChild(r); };
  if (now.start && now.end) row(t("rob.cfPeriod"), mk("span", "mono", now.start + " → " + now.end));
  if (now.fee) row(t("rob.cfFee"), mk("span", "mono", now.fee + "%"));
  // 單參數(grid.single):「網格」列換成「範圍」、lead 與訊息換 *1 版;二維那句一個 byte 不動(agent 端拿原句當觸發句)
  if (grid) row(t(grid.single ? "rob.cfRange" : "rob.cfGrid"), monoTpl(t(grid.single ? "rob.cfRangeVal" : "rob.cfGridVal"), grid));
  if (dl.firstChild) extra.appendChild(dl);
  extra.appendChild(mk("p", "cf-note", t(grid ? "rob.cfNote" : "rob.cfNoteFirst")));   // 首掃:標題就是鈕字,不另寫引導句;要等多久在這裡講
  // 訊息裡的兩軸用原值(grid.raw:ASCII 負號、不補位數),框裡的顯示才用 pv 格式
  // 策略寫成「顯示名」(代號),同 ver.msgFork:agent 回覆用顯示名稱呼,代號是它找資料夾用的
  const display_name = fixedName(name);
  const msg = grid ? t(grid.single ? "rob.msgRescan1" : "rob.msgRescan", { display_name, name, start: now.start || D, end: now.end || D, fee: now.fee || D, ...grid.raw }) : t("rob.msgScan", { display_name, name });
  return new Promise((resolve) => confirmBox({ title: t(grid ? "rob.btnRescan" : "rob.btnScan"), lines: grid ? [t(grid.single ? "rob.cfLead1" : "rob.cfLead")] : [], extra, ok: t("rob.cfOk"), opener, env: rpBag() === RPC ? "cloud" : undefined,
    // begin():同樣本外驗證,送出前先記「這一支正在送」(暖機那段不顯示「agent 正在回覆上一則訊息」,稽核 P2-1)
    onOk: () => { if (typeof begin === "function") begin(); const p = csSendAway(msg, { src: "button" }), at = CS.away; p.then((ok) => { if (ok) trackFeature("scan_requested"); resolve(ok ? at : false); }, () => resolve(false)); } }));
}
/* 回合開始 / 結束:參數掃描分頁的「已送出」跟著換態。就地改鈕;結果頁的「已送出」翻面時模組自己整片重畫(焦點交給分頁鈕) */
function rpRobSync() {
  const B = rpBag(), R = window.BlaveReport || {};
  if (B.drawn.rob && R.robSync) R.robSync($("rp-rob"), rpRobOpts());
}
/* 樣本外驗證的環境(report-wf.js)。gate = 主機的 lib 帶不帶 walk_forward:這台電腦的 lib 跟 app 同包,永遠 true;
   雲端讀 /cloud/state 的 config_supports_wf(api 同 web 的三態,false 才擋;null = 不知道,照送、確認框多一句) */
function rpWfCloud() { const st = TR_BAGS.cloud.st; return (st && st.cloud) || {}; }
function rpWfOpts() {
  const R = window.BlaveReport || {}, cloud = rpBag() === RPC, c = cloud ? rpWfCloud() : null;
  const gate = !cloud ? true : typeof c.config_supports_wf === "boolean" ? c.config_supports_wf : null;
  return { t, live: (s) => csTurnLive(s.sid, s.turn), scope: cloud ? "cloud" : "local", gate, onRun: rpWfAsk, onUpdate: rpWfUpdate, buildMeta: R.buildMeta,
    resync: rpWfSync, refocus: rpWfRefocus, refetch: rpWfRefetch };
}
/* 雲端結果比回合晚到:留著「已送出」的期間 report-wf.js 每 30 秒叫一次(失敗退回後也補抓一次),name = 送出的那一支(複驗 P2-R2)。
   只在背景抓、抓到不同才換(P2-R1):不清 drawn、不先畫——rpCloudSelect(force) 會先用快取整片重畫一次,人在別的分頁時
   K 線縮放、選取、焦點每 30 秒被重設。人在樣本外驗證分頁:照新資料重畫(已送出收掉、換成新結果);在別的分頁:只換資料,
   眼前那一頁不拆,切過去時再畫。回 false = 人已經不在那一支(換視角 / 點了別支 / 關掉報告),計時由 report-wf.js 收掉 */
function rpWfRefetch(name) {
  if (!name || ENV.cur !== "cloud" || RPC.name !== name) return false;
  Promise.resolve(TR_BAGS.cloud.api.loadStrategy(name)).then((d) => {
    if (!d || ENV.cur !== "cloud" || RPC.name !== name) return;
    const cached = RPC_CACHE.get(name);
    if (cached && JSON.stringify(cached) === JSON.stringify(d)) return;
    // live 策略每根 K 重寫績效:樣本外驗證看的三樣(wf / 碼 / 明確回測)沒變就只換資料,眼前這一頁不重畫(0.1.11 code 稽核 P2-2)
    const sig = (window.BlaveReport || {}).wfSig, same = !!(sig && RPC.data && sig(rpWfData(RPC.data, name)) === sig(rpWfData(d, name)));
    RPC_CACHE.set(name, d); RPC.data = d;
    if (RPC.tab === "wf" && !same) { RPC.drawn = {}; rpCloudPaint(); }
    else RPC.drawn = RPC.tab && RPC.drawn[RPC.tab] ? { [RPC.tab]: true } : {};
  }).catch(() => {});
  return true;
}
// 交給 report-wf.js 的那一份:畫(rpShowTab)、判斷要不要補抓(rpWfAutoRefetch)、比有沒有變(rpWfRefetch)用同一份,簽章才不會因組法不同而錯開
function rpWfData(data, name) { return { stats: data.stats, wf: data.wf || null, code: data.code, name }; }
/* 切回樣本外驗證分頁、視窗回前景:看著的那一支雲端策略還在等結果(已送出 / 結果傳回中 / 滿上限退回)就在背景補抓一次,
   取代「重新點選策略可再抓一次」(設計精簡稽核 B10)。不掛計時器;名字只用眼前這一支,判斷交給 report-wf.js。
   退避加上限(0.1.11 code 稽核 P2-3):api 跟 LLM 共用每分鐘 30 次的桶,滿上限退回那一態會一直成立,結果永遠不回來時不能一直打。
   同一支第 k 次之後要隔 10 秒 × 2^(k-1)(最多 10 分鐘),一段等待最多 8 次(約 21 分鐘內);不在等了(新結果到了 / 重新送出)就歸零 */
const RP_WF_AUTO_GAP_MS = 10000, RP_WF_AUTO_GAP_MAX_MS = 10 * 60 * 1000, RP_WF_AUTO_MAX = 8;
const rpWfAuto = new Map();   // name → { n: 這段等待抓了幾次, at: 上一次 }
function rpWfAutoRefetch(now) {
  const R = window.BlaveReport || {}, at = now == null ? Date.now() : now;
  if (ENV.cur !== "cloud" || !RPC.name || !RPC.data || typeof R.wfAwaiting !== "function") return false;
  if (!R.wfAwaiting(rpWfData(RPC.data, RPC.name), rpWfOpts())) { rpWfAuto.delete(RPC.name); return false; }
  const h = rpWfAuto.get(RPC.name) || { n: 0, at: 0 };
  if (h.n >= RP_WF_AUTO_MAX || (h.n && at - h.at < Math.min(RP_WF_AUTO_GAP_MS * 2 ** (h.n - 1), RP_WF_AUTO_GAP_MAX_MS))) return false;
  rpWfAuto.set(RPC.name, { n: h.n + 1, at });
  return rpWfRefetch(RPC.name);
}
if (window.blave.onWindowActive) window.blave.onWindowActive((on) => { if (on) rpWfAutoRefetch(); });
/* 成交測試的環境(report-xt.js;spec lag-test-tab §3.5)。按〔開始測試〕／〔重新測試〕才算:鈕與 perf 狀態由 perf.js 給(perfXtSlot / perfXtInfo)。
   這台電腦的 lib 跟 app 同包,永遠算得出;雲端讀 /cloud/state 的 config_supports_exec_test,不是 true 就是落後(只換鈕那一格:先更新那句 + 更新雲端主機,結果照畫;同樣本外驗證) */
function rpXtOpts(B) {
  const R = window.BlaveReport || {}, cloud = B === RPC;
  return { t, buildMeta: R.buildMeta, behind: cloud && rpWfCloud().config_supports_exec_test !== true, onUpdate: rpWfUpdate,
    onMetric: () => { trackFeature("xt_metric"); },
    ui: () => (typeof perfXtInfo === "function" ? perfXtInfo(B) : null),
    rerun: (kind) => (typeof perfXtSlot === "function" ? perfXtSlot(B, kind) : null) };
}
// 雲端狀態輪詢叫(同 rpWfSync):主機的 config_supports_exec_test 翻面了才重畫(落後態 ↔ 開始測試)
function rpXtSync() {
  const B = rpBag();
  if (!B.drawn.xt || !B.data || !B.data.stats || $("rp-xt").dataset.behind === String(rpXtOpts(B).behind)) return;
  B.drawn.xt = false;
  if (B.tab === "xt" && !$("rp").hidden) rpShowTab("xt");
}
// 「1 根＝1 天／1 個交易日」要市場:同金額表 trSrcMarket(雲端讀清單的 srcMarket、本機讀回報的 strategy_kinds);讀不到 = null,只看標的
function rpXtData(B) {
  const market = typeof trSrcMarket === "function" && typeof trReport === "function" ? trSrcMarket(trReport(), B.name) : null;
  return { stats: B.data.stats, name: B.name, market };
}
// 掃描鈕被停用時(暖機 / 送不出去)焦點交給參數掃描那顆分頁鈕(設計複稽核 R2)
function rpRobRefocus() { const b = $("rp-tabs-scroll").querySelector('.rp-tab[data-tab="rob"]'); if (b && !b.disabled) b.focus(); }
// 整片重畫拿掉了焦點所在的鈕(送出後變「已送出」、回合結束舊結果回來):焦點交給樣本外驗證那顆分頁鈕,不掉到 <body>(設計稽核 S2)
function rpWfRefocus() { const b = $("rp-tabs-scroll").querySelector('.rp-tab[data-tab="wf"]'); if (b && !b.disabled) b.focus(); }
/* 「開始驗證 / 重新驗證」:確認框 → 固定訊息進對話(同雲端工作頁 wfAsk;msgRun 一字不改,references/lib.md 拿它當觸發句)。
   name 傳資料夾名(同 rpRobAsk)。回 Promise<turn|false>;取消不 resolve */
function rpWfAsk(name, lookback, step, rerun, opener, begin) {
  const cloud = rpBag() === RPC, c = cloud ? rpWfCloud() : null;
  // 「主機可能是舊版」只在閘門未知、且關於那一行也說雲端落後、而且沒在更新時多一段(同 web 的 updAvailable && !updSent;
  // 判準用 upNow() 那一份,不另起一套):true 代表確定帶著 walk_forward,那時這句是錯的
  const up = cloud ? upNow() : null;
  const behindMaybe = cloud && typeof c.config_supports_wf !== "boolean" && up.cloudLag && !(up.slot && up.slot.kind === "applying") && !UPD.session;
  return new Promise((resolve) => confirmBox({ title: t(rerun ? "wf.btnRerun" : "wf.btnRun"),
    lines: (behindMaybe ? [t("wf.needUpdate")] : []).concat([t("wf.emptyBoundary"), t("wf.confirmBody")]), ok: t("rob.cfOk"), opener, env: cloud ? "cloud" : undefined,
    // begin():送出前先記「這一支正在送」,暖機那段(running 已 true、還沒回來)畫成已送出而不是「agent 正在回覆上一則訊息」(稽核 P2-1)
    // 新的一次送出:補抓的次數重新起算(不然上一段抓滿 8 次、中間沒切過視窗的話,這一段一次都不抓;0.1.11 code 複驗 R-P2-1)
    onOk: () => { if (typeof begin === "function") begin(); rpWfAuto.delete(name); const p = csSendAway(t("wf.msgRun", { name, lookback: String(lookback), step: String(step) }), { src: "button" }), at = CS.away; p.then((ok) => { if (ok) trackFeature("wf_requested"); resolve(ok ? at : false); }, () => resolve(false)); } }));
}
// 雲端主機太舊:去設定 › 一般、焦點在「更新雲端主機」(同 versions.js verNeedUpdate)——電腦版更新雲端一律開本機回合走 MCP,不觸發雲端回合
function rpWfUpdate() { setOpen().then(() => { setCat("display"); const b = $("set-upc-btn"); if (b && !b.hidden) b.focus(); }); }
// 回合開始 / 結束、雲端版本旗標翻面:已送出態翻了整片重畫(舊結果回來或換新的),否則就地換鈕態
function rpWfSync() {
  const B = rpBag(), R = window.BlaveReport || {};
  if (B.drawn.wf && R.wfSync) R.wfSync($("rp-wf"), rpWfOpts());
}
const RP_TAB_FEATURE = { bt: "report_backtest", tr: "report_trades", rob: "report_scan", wf: "report_wf", xt: "report_xt", code: "report_code" };
$("rp-tabs").addEventListener("click", (e) => {   // 只有人點的才算用過:程式自動選預設分頁(stratSelect / rpCloudSelect)不記
  const b = e.target.closest(".rp-tab"); if (!b || b.disabled) return;
  rpShowTab(b.dataset.tab); trackFeature(RP_TAB_FEATURE[b.dataset.tab]);
  if (b.dataset.tab === "wf") rpWfAutoRefetch();   // rpShowTab 之後:畫的時候才會把滿上限的那筆記成 timedOut
});
/* 分頁段放不下時(1024 寬、聊天欄開著):選中的那顆 / 拿到焦點的那顆捲進可視範圍,列的左右內距是留給 focus 框的,分頁停在內距之內(同 web tabReveal) */
function rpTabReveal(b) {
  const box = b && b.parentNode;
  if (!box || box.scrollWidth <= box.clientWidth) return;
  const pad = parseFloat(getComputedStyle(box).paddingLeft) || 0, r = b.getBoundingClientRect(), c = box.getBoundingClientRect();
  if (r.left < c.left + pad) box.scrollLeft -= c.left + pad - r.left;
  else if (r.right > c.right - pad) box.scrollLeft += r.right - (c.right - pad);
}
function rpTabRevealSelected() { rpTabReveal($("rp-tabs-scroll").querySelector('.rp-tab[aria-selected="true"]')); }
/* 捲動捷徑:有溢出才出現;還能往右捲就朝右(捲一個可視寬、留 48 當接續),到底就朝左(捲回 0)。溢出會隨視窗、語系、分頁寬度而變,
   所以觀察捲動段與每顆分頁的尺寸,不靠各處呼叫(同 web tabsMoreSync)。報告分頁與自動下單分頁(#tr-tabs)同一套 */
function tabsMoreWire(box, more, tabSel) {
  box.querySelectorAll(tabSel).forEach((b) => b.addEventListener("focus", () => rpTabReveal(b)));
  const sync = () => {
    // 捷徑自己佔的寬(本身 + 一個 gap)要算回去:用它在的時候的 clientWidth 判斷,拖寬聊天欄再拖回就收不回來
    const g = parseFloat(getComputedStyle(box.parentNode).columnGap) || 0;
    const room = box.clientWidth + (more.hidden ? 0 : more.offsetWidth + g);
    const over = box.scrollWidth > room + 1, was = more.hidden;
    more.hidden = !over;
    // 捷徑一冒出來分頁段就少它的寬:開報告時先捲好的那顆會被切一半,要照新寬度再捲一次
    if (was !== more.hidden) rpTabReveal(box.querySelector(tabSel + '[aria-selected="true"]'));
    if (over) more.classList.toggle("is-back", box.scrollLeft >= box.scrollWidth - box.clientWidth - 1);
    // 右緣淡出(canon navigation › 放不下時的右緣):切一半的分頁名會被讀成另一個字。可捲寬度不到 24 不出、捲到底收掉;淡出貼在捷徑左邊
    const span = box.scrollWidth - box.clientWidth;
    box.classList.toggle("is-fade", span >= 24 && box.scrollLeft < span - 1);
  };
  more.addEventListener("click", () => {
    const back = more.classList.contains("is-back");
    box.scrollTo({ left: back ? 0 : box.scrollLeft + box.clientWidth - 48, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  });
  box.addEventListener("scroll", sync);
  if (typeof ResizeObserver === "function") { const ro = new ResizeObserver(sync); ro.observe(box); box.querySelectorAll(tabSel).forEach((b) => ro.observe(b)); }
  else window.addEventListener("resize", sync);
}
tabsMoreWire($("rp-tabs-scroll"), $("rp-tabs-more"), ".rp-tab");
tabsMoreWire($("tr-tabs-scroll"), $("tr-tabs-more"), ".main-tab");

/* ── 第 4 步:真的接線 ───────────────────────────── */
/* ── 對話(session)───────────────────────────────
   照雲端工作頁的對話列:清單 / 標題 / 新對話。逐字稿與長對話的摘要壓縮都是 runtime 的事
   (state/session.db),這裡只管三件:id 不再每次載入重抽(原本重開就換一條,舊對話還在
   db 裡但沒人讀)、把舊對話畫回來、列清單切換與刪除。
   0.1.37 起每條開著的對話是一個分頁(chattabs.js):各跑各的回合、切換與新對話不再被回合擋;只有「刪回覆中那條」照鎖。
   sessionId / csTitle 是「目前載入那個分頁」的別名(chattabs.js TAB_KEYS)。 */
const csNewId = () => "desktop-" + Math.random().toString(36).slice(2, 10).padEnd(8, "0");
let sessionId = csNewId();
let csTitle = "";          // 目前這條的標題(第一句話);空 = 還沒講過話的新對話
let csItems = [];

function csRenderHead() {
  const shown = csTitle ? fixedLabel(csTitle, "title") || csTitle : "";   // 固定觸發句開頭的對話:標題用「名稱 · 功能」(B5);csTitle 本身保持原文
  $("cs-title").textContent = shown || t("cs.new");
  $("cs-title").title = shown;
}
function csRemember() {
  // 記不住就是下次開新對話,不擋
  try { localStorage.setItem("ws_session", sessionId); } catch (_) { /* noop */ }
}
function csLock(on) { if (on) csShowList(false); }   // 送出那一刻收清單:看得到這一句的回覆;回合中要再打開照開
const csWhy = () => busySlot("cs-why", $("cs-head"));
function csNewClick() { const n = CS.tabs.size; csStartNew(); if (CS.tabs.size > n) trackFeature("tab_new"); }   // 已經有空著又閒著的分頁:切過去用它,不疊空分頁、不記
/* 只清眼前這個分頁的聊天內容(重畫舊對話之前);內建瀏覽器的分頁是全 app 一份,不清 */
function csClearChat() {
  if (typeof BR !== "undefined") { BR.blocks = []; BR.cur = null; }
  chatEl().textContent = "";
  liveBubble = null; busy = null; swLine = null; swHeld = null; chatStick = true; chatTop = 0;
  acctCard = null; creditCards = []; dataCard = null;   // 卡片跟著聊天欄一起清掉
  if (typeof engReattach === "function") engReattach();   // 安裝進度卡不屬於哪一條對話:清完補回來(engine.js)
}
/* 新分頁(＋、⌘T、送一句話要另開時)。眼前那條還沒講過話也沒在跑:就用它,不疊空分頁 */
function csStartNew(o) {
  const C = CS.cur;
  if (C && !csTitle && !running && !(o && o.force)) { csShowList(false); if (!(o && o.quiet)) $("ta").focus(); return C; }
  // 別的分頁還空著又閒著(0.1.39 Mac 實測:兩個「新對話」並排):切過去,不再開一個
  const idle = !(o && o.force) && CS.order.map((s) => CS.tabs.get(s)).find((x) => x && x !== C && !x.closed && !x.dead && !x.title && !tabRun(x));
  if (idle) { tabShow(idle); csShowList(false); if (!(o && o.quiet)) $("ta").focus(); return idle; }
  const T = tabMake(csNewId());
  tabsAdd(T); tabShow(T); csShowList(false);
  if (!(o && o.quiet)) $("ta").focus();
  return T;
}
/* 被停止 / 中途出錯的回合,runtime 在逐字稿那一輪回覆的尾端附一行給**下一輪 agent** 看的收據
   (runtime/agent_turn.py `_fault_receipt_suffix`:「\n[中斷前已執行:Bash strategies/、Read lib/x.py、…另有 N 步]」)。
   那行不是給人讀的:畫回去時拆掉,改畫成跟即時回合結束時一樣的「思考過程」收據(收起,點開看步驟)。
   splitReceipt 是純函式,tests/check_shell_history_receipt.js 從原文切出來跑,並釘住 runtime 那邊的格式。 */
/* 固定觸發句(樣本外驗證 wf.msgRun、參數掃描 rob.msgScan、重新掃描 rob.msgRescan)在對話裡只顯示一行摘要(設計精簡稽核 B5;規劃 b5-fixed-prompt-display-plan.md)。
   只在顯示端換:送出與存進 session.db 的都是原句,一個 byte 不動(references/lib.md 拿原句當觸發句)。
   比對:用模板字串本身組出前後錨定的 regex(不另抄一份模板),{name} = 最短的任意字串、{lookback}/{step} = 數字,整則吻合才算;
   zh / en 兩種模板都試(舊對話、送出後換了介面語言都認得),摘要照現在的語言。用戶自己逐字打出同一整句也會顯示摘要——
   那句要 agent 做的就是這件事,可以接受。fixedMatch 是純函式(tests/check_shell_wf.js 從原文切出來跑) */
const FIXED_PROMPTS = [["wf.msgRun", "wf.msgRunLabel", "wf.msgRunTitle"], ["rob.msgScan", "rob.msgScanLabel", "rob.msgScanTitle"], ["rob.msgRescan", "rob.msgRescanLabel", "rob.msgScanTitle"], ["rob.msgRescan1", "rob.msgRescanLabel", "rob.msgScanTitle"], ["lib.msgLocal", "lib.msgTitle", "lib.msgTitle"], ["lib.msg", "lib.msgTitle", "lib.msgTitle"], ["lib.msgPaid", "lib.msgTitle", "lib.msgTitle"], ["xp.msg.xq", "xp.msgLabel.xq", "xp.msgLabel.xq"], ["xp.msg.mc", "xp.msgLabel.mc", "xp.msgLabel.mc"], ["xp.msg.pine", "xp.msgLabel.pine", "xp.msgLabel.pine"], ["ud.msgCheck", "ud.msgCheckLabel", "ud.msgCheckTitle"]];   // 策略庫的安裝句:對話名與泡泡走「{名稱} · 安裝並回測」
function fixedMatch(text, strings) {
  if (typeof text !== "string" || !text) return null;
  // 11-23 以前的重新掃描句(scan_grid 流程、「延伸一次」):舊對話裡的原句照樣認得
  const before1123 = (tpl) => tpl.replace("scan_until_interior", "scan_grid → find_plateau").replace("\u5ef6\u4f38\u91cd\u6383\uff0c\u76f4\u5230\u4e0d\u5728\u908a\u4e0a\u3002", "\u5ef6\u4f38\u4e00\u6b21\u3002")   // 「延伸重掃,直到不在邊上。」→「延伸一次。」,跳脫寫法:比對用的資料不是畫面字
    .replace("extend and rescan per the lib rule until it is off the edge.", "extend once per the lib rule.");
  for (const [src, label, title] of FIXED_PROMPTS) for (const l of ["zh", "en"]) for (const era of [false, true]) for (const legacy of [false, true]) {
    let tpl = strings && strings[l] && strings[l][src];
    if (typeof tpl !== "string" || !tpl) continue;
    if (era) { const old = before1123(tpl); if (old === tpl) continue; tpl = old; }
    // 0.1.45 以前的掃描句只寫代號:舊對話裡的原句照樣認得
    if (legacy) { const old = tpl.replace("「{display_name}」({name})", " {name}").replace("{display_name} ({name})", "{name}"); if (old === tpl) continue; tpl = old; }
    const keys = [];
    // {lookback} / {step} / {id} = 數字;其餘({name}、{title}、重新掃描的期間 / 費率 / 兩軸)= 最短的任意字串
    const body = tpl.split(/(\{\w+\})/).map((p) => {
      const m = /^\{(\w+)\}$/.exec(p);
      if (m) { keys.push(m[1]); return m[1] === "lookback" || m[1] === "step" || m[1] === "id" ? "(\\d+)" : "(.+?)"; }
      return p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }).join("");
    const hit = new RegExp("^" + body + "$").exec(text);
    if (!hit) continue;
    const vars = {};
    keys.forEach((k, i) => { vars[k] = hit[i + 1]; });
    return { label, title, vars };
  }
  return null;
}
// {name} 是資料夾代號:先在這台電腦與雲端的策略清單裡查給人看的名字,查不到才退回代號
function fixedName(code) {
  const lists = [typeof RP !== "undefined" ? RP.list : null, typeof envCloudList === "function" && typeof TR_BAGS !== "undefined" ? envCloudList(TR_BAGS.cloud.st) : null];
  for (const l of lists) { const x = Array.isArray(l) ? l.find((y) => y && y.name === code) : null; if (x && x.displayName) return x.displayName; }
  return code;
}
// which:"label" = 泡泡、"title" = 對話標題。不是固定觸發句 → null(呼叫端照原文畫)
function fixedLabel(text, which) {
  const f = fixedMatch(text, typeof STRINGS !== "undefined" ? STRINGS : null);
  return f ? t(which === "title" ? f.title : f.label, { ...f.vars, name: fixedName(f.vars.name) }) : null;
}
const RECEIPT_RE = /\n?\[\u4e2d\u65b7\u524d\u5df2\u57f7\u884c:([^\n]*)\]\s*$/;   // 「[中斷前已執行:…]」,跳脫寫法:這行是資料格式不是畫面字
function splitReceipt(content) {
  const m = RECEIPT_RE.exec(content || "");
  if (!m) return { text: content, steps: null };
  const steps = m[1].split("\u3001").filter(Boolean).map((x) => {
    if (x.charAt(0) === "…") return { more: x };
    const i = x.indexOf(" ");
    return i < 0 ? { tool: x, summary: "" } : { tool: x.slice(0, i), summary: x.slice(i + 1) };
  });
  return { text: content.slice(0, m.index), steps };
}
function receiptFold(steps) {
  const el = document.createElement("div"); el.className = "think-indicator is-done";
  const head = document.createElement("button"); head.type = "button"; head.className = "think-head";
  const verb = document.createElement("span"); verb.className = "think-verb"; verb.dataset.i18n = "turn.process"; verb.textContent = t("turn.process");
  const chev = document.createElement("span"); chev.className = "think-chev cv7"; chev.setAttribute("aria-hidden", "true");
  head.append(verb, chev);
  // 階段:同一支 phasesFrom。收據只有工具名(Bash 全 unknown)、沒有開始時間——多半長不出清單,長出來也不畫時長(canon 9:不推算)
  const phases = document.createElement("ol"); phases.className = "think-phases";
  const recs = [], sides = new Set();
  steps.forEach((st) => {
    if (st.more) return;
    const c = { tool: st.tool, summary: st.summary };
    if (!stepLabel(c, true)) return;   // 逐字稿那行只有工具名:照名稱分類,不把名稱畫出來
    recs.push({ c, kind: actKindOf({ tool: st.tool }).kind, error: false, ms: null });
    sides.add(stepWhere({ tool: st.tool }));
  });
  const rows = phasesFrom(recs.map((r) => ({ kind: r.kind, obj: "", start: null })), null);
  phaseIdxOf(recs.map((r) => r.kind)).forEach((n, i) => { recs[i].phase = n; });
  phases.hidden = rows.length < 1;
  if (!phases.hidden) phasesPaint(phases, rows, 0, false);
  const wrap = document.createElement("div"); wrap.className = "think-reason-wrap";
  wrap.id = "think-fold-" + (++thinkFoldSeq); head.setAttribute("aria-controls", wrap.id);
  const fold = document.createElement("div"); fold.className = "think-fold";
  el.classList.toggle("has-both", sides.size > 1);
  fold.append(phases); wrap.appendChild(fold); el.append(head, wrap);
  // runtime 只留前 12 步(「…另有 N 步」):被截過時清單最後幾列不是真正的最後幾步,只畫階段(spec §2 回放)
  const cut = steps.some((st) => st.more);
  const drew = faultPaint(phases, rows.length, cut ? [] : recs, false) || rows.length > 0;
  if (!drew) return el;   // 沒東西可攤:只留「思考過程」那一行,不給 ⌄、不掛 aria-expanded(沒有可開合的東西)
  head.classList.add("has-reason");
  // 回放的收據都來自停止／出錯的回合:預設攤開(Wei 10-16,跟網頁一致——錯誤通知寫「上面是已經執行的步驟」)
  el.classList.add("is-open"); head.setAttribute("aria-expanded", "true");
  head.addEventListener("click", () => { const open = el.classList.toggle("is-open"); head.setAttribute("aria-expanded", open ? "true" : "false"); });
  return el;
}
/* 舊回合的使用者那句:尾端給引擎的附件行拆掉、畫回「迴紋針 + 檔名」(同送出當下) */
function addHistoryYou(content, origin) {
  const a = splitAttachNote(content), el = addMsg("you", a.text, a.attachments.map(attachShown));
  // 「來自手機」:泡泡正下方靠右(.msg.you 改直排),圖示跟分頁上的手機記號同一顆;可見字接在泡泡後面念,圖示不念
  if (origin === "mobile") { el.classList.add("from-phone"); const f = document.createElement("span"); f.className = "msg-from"; f.innerHTML = PHONE_IC; const w = document.createElement("span"); w.dataset.i18n = "chat.fromPhone"; w.textContent = t("chat.fromPhone"); f.append(w); el.appendChild(f); }
  return el;
}
function addHistoryAi(content) {
  const r = splitReceipt(content);
  if (r.steps && r.steps.length) fitSteps(chatEl().appendChild(receiptFold(r.steps)));   // 進了 DOM 才量得到欄寬
  if (!r.steps || r.text.trim()) addMsg("ai", r.text);
}
/* 舊的瀏覽器紀錄用的是回合開始的時間,比 runtime 寫進逐字稿的那句用戶訊息早幾秒:區塊不能排在那句上面。
   區塊後面緊接著用戶訊息、而且只早 30 秒以內 = 同一輪 → 區塊挪到那句後面。純函式(tests/check_shell_turn_status.js) */
function histFixOrder(out, x) {
  const prev = out[out.length - 1];
  if (x.turn && x.turn.role === "user" && prev && prev.br && prev.br.kind === "block" && x.ts - prev.ts >= 0 && x.ts - prev.ts < 30) {
    out.splice(out.length - 1, 0, x); return out;
  }
  out.push(x); return out;
}
/* 打開一條對話:開著就切過去,沒開就加在分頁列最後並選中(spec §4)。o.focus === false = 背景開(手機來的),不切 */
async function csOpen(id, o) {
  const had = CS.tabs.get(id);
  if (had) { if (had.closed) tabsAdd(had); if (!(o && o.focus === false)) tabShow(had); if (!had.drawn) await csDraw(had, o && o.since); return had; }
  const T = tabMake(id, { title: (csItems.find((m) => m && m.id === id) || {}).title || "" });
  // 主行程那邊這一條已經在跑(手機來的、重載前就開跑的):先記成回合中,再畫歷史(即時那一段接在歷史後面)
  const ph = CS.main.get(id);
  if (ph) withTab(T, () => { running = true; turnSeq++; turnSeqMine = turnSeq; turnViewCloud = true; turnUiSync(); turnSeen = ph === "queued"; if (ph !== "queued") busyStart(); });   // 排隊中還沒開跑就接上:之後的 chunk 都看得到;已經在跑才接上的沒看到開頭(turnSeen 維持假)
  if (ph === "queued") tabsQueued(T, true);
  tabsAdd(T);
  if (!(o && o.focus === false)) tabShow(T);
  await csDraw(T, o && o.since);
  return T;
}
/* 把 session.db 裡那條畫進分頁 T 的容器(重開 app 時只畫選中那一條,其餘點到才畫:§12 第 12 條)。
   since = 手機那一輪開跑的時間(tab-open 帶來):runtime 搶先寫進的那句手機的話照「來自手機」畫,T.echoDrawn 告訴 tab-open 別再補一次 */
async function csDraw(T, since) {
  T.drawn = true;
  const id = T.sid;
  const turns = await window.blave.loadSession(id);
  const echo = since ? turns.find((x) => x.role === "user" && x.ts >= since) : null;
  if (echo) { echo.origin = "mobile"; T.echoDrawn = true; }
  if (!turns.length) { withTab(T, () => csRenderHead()); return; }
  const imgs = await window.blave.loadSessionImages(id);
  const brs = typeof brHistoryItems === "function" ? await brHistoryItems(id) : [];   // 內建瀏覽器每一輪的摘要列
  const xps = typeof xpHistoryItems === "function" ? await xpHistoryItems(id) : [];    // 轉出卡(renderer/export.js):排在那一輪回覆之後
  const ress = typeof resHistoryItems === "function" ? await resHistoryItems(id) : [];   // 聊天結果卡(renderer/results.js):ts = 回合結束,排在那一輪回覆之後
  if (T.dead) return;
  withTab(T, () => csPaintHistory(T, turns, imgs, brs, xps, ress));
  if (typeof errReattach === "function") errReattach();   // 錯誤回報詢問卡被這次重畫清掉:補回眼前那條(renderer/errreport.js)
}
function csPaintHistory(T, turns, imgs, brs, xps, ress) {
  const live = running ? [...chatEl().childNodes] : [];   // 背景開的那條已經在跑(手機來的):即時那一段接在歷史後面
  // 那一輪的狀態列、串流泡泡、瀏覽器區塊跟著即時那一段留下(清掉的話每秒的計時器成了孤兒,狀態列永遠停在思考中)
  const keep = running ? { busy, liveBubble, blocks: typeof BR !== "undefined" ? BR.blocks : null, cur: typeof BR !== "undefined" ? BR.cur : null } : null;
  csClearChat();
  if (keep) { busy = keep.busy; liveBubble = keep.liveBubble; if (typeof BR !== "undefined") { BR.blocks = keep.blocks || []; BR.cur = keep.cur; } }
  csTitle = csTitleOf((turns.find((x) => x.role === "user") || {}).content);
  // 舊回合只有文字(工具收據與思考過程沒有存),照角色畫回去;圖另外存在
  // state/chat-images/,照時間插回去——它落在那一輪的提問與回覆之間,跟當時看到的順序一樣
  turns.map((x) => ({ ts: x.ts, turn: x })).concat(imgs.map((x) => ({ ts: x.ts, img: x })), brs, xps, ress)
    .sort((a, b) => a.ts - b.ts)
    .reduce(histFixOrder, [])
    .forEach((x) => (x.xp ? xpRestore(x.xp) : x.res ? resRestore(x.res) : x.br ? brRestore(x.br) : x.img ? addImage(x.img.src, x.img.caption) : x.turn.role === "user" ? addHistoryYou(x.turn.content, x.turn.origin) : addHistoryAi(x.turn.content)));
  live.forEach((n) => chatEl().appendChild(n));
  if (typeof engReattach === "function") engReattach();   // 舊回合畫回去之後,安裝進度卡移到最下面(csClearChat 補回來時在最上面)
  T.title = csTitle; csRenderHead(); scrollChat(true);
  if (typeof tabsPaint === "function") tabsPaint();
}
// 用 trade.js 那顆 trStamp(MM/DD HH:mm,24 小時制):toLocaleString 會跟著語系給 12 小時制與不補零的月日
function csTime(sec) { return trStamp(sec); }
/* 列尾的兩段式刪除鈕(對話清單與策略清單共用):✕ → 同一格變成武裝字,再按一次才
   執行;滑開或失焦就復原。不用原生 confirm——它會把整個視窗卡住,樣式也不是我們的。
   armedKey = 武裝後那個字的 key:可復原的動作要講去向(刪策略 =「移到垃圾桶？」,e2e 0.1.8 #73);沒給就是「刪除？」。
   武裝鈕的實寬寫在列上(--armed-w),列的右內距照它讓位(app.css)——字的寬度隨語言與平台不同,寫死會蓋到名字 */
function armedDelete(row, label, onConfirm, direct, armedKey) {
  const del = document.createElement("button");
  del.type = "button"; del.className = "cs-del"; del.setAttribute("aria-label", label);
  const X = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
  del.innerHTML = X;
  const disarm = () => { del.classList.remove("is-armed"); del.innerHTML = X; row.style.removeProperty("--armed-w"); };
  del.addEventListener("click", async () => {
    if (busyLocked(del)) { if (del.onBusy) del.onBusy(); return; }   // 回合中的鎖(busy.js):不武裝;講不講原因看 onBusy
    if (direct) { onConfirm(del); return; }     // 確認交給 modal,列內不武裝
    if (!del.classList.contains("is-armed")) {
      del.classList.add("is-armed"); del.textContent = t(armedKey || "cs.delConfirm");
      row.style.setProperty("--armed-w", Math.ceil(del.getBoundingClientRect().width) + "px");
      return;
    }
    disarm(); await onConfirm();
  });
  row.addEventListener("mouseleave", disarm);
  del.addEventListener("blur", disarm);
  return del;
}
function csRow(m) {
  const row = document.createElement("div"); row.className = "cs-row"; row.dataset.sid = m.id;
  const item = document.createElement("button");
  item.type = "button"; item.className = "cs-item";
  if (m.id === sessionId) item.setAttribute("aria-current", "true");
  const name = document.createElement("span"); name.className = "cs-name";
  // 固定觸發句開頭的對話:標題「名稱 · 功能」整串給,不截——截的話會先吃掉策略名,而能分辨對話的是名稱(B5);名稱本身有上限、
  // 放不下時 CSS 從尾巴省略,先省掉的是後綴的功能字。其他對話照舊取第一句的前 120 字
  const fixedTitle = m.title ? fixedLabel(m.title, "title") : null;
  name.textContent = fixedTitle || (m.title || "").slice(0, 120) || t("cs.new");
  // 狀態字(優先序同 canon:回覆中 ＞ 等你回覆 ＞ 排隊中 ＞ 沒做完 ＞ 做完，還沒看);沒有狀態寫時間
  const meta = document.createElement("span"); meta.className = "cs-meta";
  const st = csListState(m);
  if (st) {
    meta.textContent = st.word; meta.classList.add("st-" + st.kind);
    // 等你回覆／沒做完／做完還沒看接「· 時間」(canon › 對話狀態字):靠時間分辨是哪一輪;回覆中自帶時長、排隊中不接
    if (st.kind !== "run" && st.kind !== "queued") { item.classList.add("is-attn"); const at = document.createElement("span"); at.className = "mono"; at.textContent = csTime(m.last); meta.append(" · ", at); }
  }
  else meta.textContent = csTime(m.last);
  item.append(name, meta);
  item.addEventListener("click", () => { csShowList(false); if (m.id !== sessionId) { const was = CS.tabs.has(m.id) && !CS.tabs.get(m.id).closed; csOpen(m.id); trackFeature(was ? "tab_switch" : "hist_resume"); } });
  // 刪對話救不回來(直接從 session.db 刪)→ 跳確認框;刪策略是進垃圾桶,維持列內兩段式
  // (設計師:分界只有一個——可不可逆)
  const del = armedDelete(row, t("cs.del"), (btn) => delConfirm(m, btn), true);
  busyLock(del, csTabRunning(m.id)); del.onBusy = () => busyTell(csWhy(), "chatDel", m.id);
  row.append(item, del);
  return row;
}
/* 刪對話的確認框。開啟時焦點在「取消」——不可逆動作的 Enter 不能直接刪;
   Esc / 點框外 / 右上 ✕ 都等於取消。 */
let delCtx = null;
function delConfirm(m, opener) {
  const cur = m.id === sessionId;
  const name = (m.title || t("cs.new")).slice(0, 40) + ((m.title || "").length > 40 ? "…" : "");
  $("del-title").textContent = cur ? t("del.titleCur") : t("del.title", { title: name }); $("del-title").removeAttribute("title");
  $("del-body").className = "del-body";
  $("del-body").textContent = t(cur ? "del.bodyCur" : "del.body");
  $("del-ok").textContent = t("del.ok");
  delCtx = { m, opener };
  $("view-ws").inert = true;
  const sc = $("del-scrim"); sc.hidden = false;
  requestAnimationFrame(() => { if (!sc.hidden) sc.classList.add("open"); });
  $("del-cancel").focus();
}
/* 同一個確認框,第二個用途:花錢的動作(啟動雲端方案)。不養第二份 DOM——標題、幾段字、主鈕的字
   與要做的事由呼叫端給;其餘(焦點預設在「取消」、Esc / 點框外 / ✕ = 取消、Tab 圈在框內)完全沿用。
   設定 modal 留在底下不關,確認框蓋在上面;取消後焦點回到開它的那顆鈕。 */
/* 第三個用途:自動下單的啟動/暫停/儲存金額(trade.js)。多三個選用參數,不給就跟原本一模一樣:
   alt = { label, onOk, danger } 第二動作鈕(排在取消與主要鈕之間;danger = 紅字,同雲端 .cf-alt);
   mark = 標題左邊的帳戶記號文字(「模擬」);extra = 接在段落後面的一個 DOM 節點(呼叫端自己用 textContent 建);
   okDisabled = 主要鈕真的 disabled(內容說明為什麼不能按,例:超過上限)。框內排版有一組通用的 .cf-*(app.css):
   .cf-rows > .cf-row(dt 說明 / dd 數字靠右;.total 大一階、.lev 小一階、.over 紅)、.cf-removed、.cf-block(紅,擋下的原因)、.cf-note(最淡的警語)。 */
/* env / footWhere(規格 spec-desktop-local-and-cloud §1.2):寫進雲端的確認框要標明目的地——標題列灰底 +「雲端」記號,
   鈕正上方再一行 {哪一台} · {真錢/模擬} · {交易所}。markKind = 錢記號的顏色(real / paper),lead = 放在所有句子最上面的那一塊
   (今天只有「兩邊都真錢」那個灰記號)。**都不給就跟以前一模一樣**。 */
/* cancel = 取消鈕的字(不給 = 「取消」):主鈕本身就叫「取消分享」時,「取消」並排讀不出哪顆是留著(report-share.js) */
/* 下單確認框(Wei 0928 第 3 點 A 案;啟動下單用):先選再按。都不給就跟以前一模一樣。
   choices = [{ id, title, desc, warn, disabled, why, ok, onOk, checked }]:一組 radio,預設**沒有選項**、沒選之前主鈕停用(字是 ok);某列 checked = 預選它
     (主鈕一開就是它的字、能按;方案制確認框預選年繳,對齊網站);選了之後主鈕的字換成
     那個選項的 ok、按下去做它的 onOk。warn = 掛在那個選項裡的情境句;disabled + why = 這個選項現在不能選,說明換成原因句(aria-describedby 指它)。
     choicesLabel = 這一組的名字(只給讀屏)。這時 lines 是最上面的狀態句(主墨)。
   keep = 常駐的安全句(每次都要看的);details = [{ label, text | items }] 收在「細節」裡(看懂一次就好的),detailsOpen = 預設展開 */
/* 新框蓋掉還開著的舊框:舊框沒按主鈕,照 delClose 的契約叫它的 onCancel(更新框靠它回答主行程,不叫的話
   主行程一直等、quitAsking 卡在 true,Cmd+Q 與選單列「結束」都失效;稽核 v036 P1-1) */
function cfSupersede() {
  const c = delCtx;
  if (!c || !c.onCancel || c.acted) return;
  delCtx = null; c.acted = true;
  // 舊框的收尾出錯不擋新框
  try { c.onCancel(); } catch (_) { return; }
}
/* focus = 開框後焦點給哪個 id(預設取消;有輸入格的存金額框給輸入格並全選,canon › 確認 modal 的輸入格變體)。
   link = { label, onClick }:框腳最左邊的文字鈕(策略頁金額框的「到策略組合」);按了先關框(算取消)再做 */
// stay:按主鈕不關框(驗證碼那一步:送出後留在框裡等結果,由 onOk 自己收)
/* 主鈕等待中:圓環＋字不換,寫法照 #cx-go。aria-disabled 不用 disabled:焦點留在鈕上 */
function delOkBusy(on) {
  btnBusy($("del-ok"), on);
  if (on) $("del-modal").setAttribute("aria-busy", "true"); else $("del-modal").removeAttribute("aria-busy");
}
// armMs 那段時間主鈕先畫成停用,點了沒反應才看得懂;不動 disabled(那是「能不能送」,開框的人自己在改)
function delOkArm(on) { const b = $("del-ok"); b.classList.toggle("is-lock", on); if (on) b.setAttribute("aria-disabled", "true"); else if (!b.classList.contains("is-busy")) b.removeAttribute("aria-disabled"); }
// 任一顆文字鈕的等待中(btn-fill／btn-quiet／btn-out 的 .is-busy 長相在 trade.css):環在字前、字不換、aria-disabled
function btnBusy(b, on) {
  const label = b.textContent.trim();
  b.textContent = "";
  if (on) { const sp = document.createElement("span"); sp.className = "spin16"; sp.setAttribute("aria-hidden", "true"); b.append(sp, " "); }
  b.append(label);
  b.classList.toggle("is-busy", on);
  if (on) b.setAttribute("aria-disabled", "true"); else b.removeAttribute("aria-disabled");
}
// note:常駐說明縮成一行＋〔細節〕點開的小卡(mockup 03 A 版),小卡只放 details 裡帶 items 的那幾條;帶 text 的那一組(哪些部位算 Blave 的)
// 留在收合的 <details>、summary 用它的 label(跟網頁同一份);沒有 note 才把全部塞進 <details>。
// 小卡用點的不用 hover(裡面有連結);攤在那一行下面,流內、不用浮層 token;Esc 先收小卡再收框(escTop)
// opener.armMs:不是人按鈕開的框(點系統通知開的啟動框,trade.js trBootCheck),呼叫端沒給 armMs 就用它、只用一次
function confirmBox({ title, lines, ok, onOk, opener, alt, mark, markKind, extra, okDisabled, okWhy, env, footWhere, lead, single, cancel, choices, choicesLabel, keep, details, detailsOpen, onCancel, focus, link, stay, note, wrapTitle, sections, tail, armMs, dblGuard, owned }) {
  cfSupersede();
  delOkBusy(false);
  if (opener && opener.armMs) { armMs = armMs || opener.armMs; opener.armMs = 0; }
  const mk = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  // wrapTitle:標題是要回答的問題(解除綁定框),長的換行不截成「…」(同配對確認框)
  // title 屬性是呼叫端開框後自己設的全文 tooltip:共用框先清掉,不留上一個框的(QA 0158 P2-3)
  $("del-title").textContent = title; $("del-title").removeAttribute("title"); $("del-title").classList.toggle("cf-wrap", !!wrapTitle);
  $("del-cancel").textContent = cancel || t("del.cancel");
  const body = $("del-body"); body.className = "del-body lines" + (choices ? " has-choices" : ""); body.textContent = "";
  if (lead) body.appendChild(lead);
  lines.forEach((x) => { const p = document.createElement("p"); if (typeof x === "string") p.textContent = x; else p.appendChild(x); if (okDisabled && okWhy && x === okWhy) p.id = "del-ok-why"; body.appendChild(p); });
  // sections = [{ label, lines: [字串 | { text, ink }] }]:內文分組、每組一個小標(登出框);ink = 這句升主墨,要讀到的那句(主機費照扣)不被當成好消息略過
  (sections || []).forEach((g) => { const box = mk("div", "cf-grp"); box.appendChild(mk("span", "gl", g.label)); g.lines.forEach((x) => box.appendChild(mk("p", x.ink ? "cf-ink" : "", typeof x === "string" ? x : x.text))); body.appendChild(box); });
  if (choices) {
    const fs = mk("fieldset", "cf-opts"); fs.appendChild(mk("legend", "", choicesLabel || ""));
    choices.forEach((c) => {
      const row = mk("label", "cf-opt" + (c.disabled ? " off" : "")), r = mk("input");
      r.type = "radio"; r.name = "cf-choice"; r.value = c.id; r.disabled = !!c.disabled; r.checked = !!c.checked && !c.disabled;
      // why 可以是節點(啟動框等訊號那一句帶轉圈或〔重新整理〕):呼叫端自己用 textContent 建
      const dv = c.disabled && c.why ? c.why : c.desc, d = mk("span", "cf-opt-d", typeof dv === "string" ? dv : null);
      if (dv && typeof dv !== "string") d.appendChild(dv);
      if (c.disabled && c.why) { d.id = "cf-why-" + c.id; r.setAttribute("aria-describedby", d.id); }
      row.append(r, mk("span", "cf-opt-t", c.title), d);
      if (c.list && !c.disabled) row.appendChild(typeof c.list === "string" ? mk("span", "cf-opt-l", c.list) : c.list);   // 這一條會下的單:另起一行、主墨,按下前唯一要核對的東西(啟動下單框的補齊;多帳戶整機是帶帳戶名的節點)
      if (c.warn && !c.disabled) row.appendChild(mk("span", "cf-opt-w", c.warn));
      r.addEventListener("change", () => { if (!r.checked || !delCtx) return; delCtx.onOk = c.onOk; $("del-ok").textContent = c.ok; $("del-ok").disabled = false; });
      fs.appendChild(row);
    });
    body.appendChild(fs);
  }
  if (extra) body.appendChild(extra);
  if (keep && keep.length) { const ul = mk("ul", "cf-keep"); keep.forEach((x) => ul.appendChild(mk("li", "", x))); body.appendChild(ul); }
  // tail:框底(說明一行之前)一句主墨的話——啟動下單框按下時單變了「看過再按一次」。焦點停在取消、節點是帶著字插進去的:role=alert 才保證念得到(同網頁 cf-changed,稽核 0158 R4)
  if (tail) { const p = mk("p", "cf-tail", tail); p.setAttribute("role", "alert"); p.setAttribute("aria-live", "assertive"); p.setAttribute("aria-atomic", "true"); body.appendChild(p); }
  const groups = (host, list) => list.forEach((g) => {
    const box = mk("div"); if (g.label) box.appendChild(mk("span", "lbl", g.label));
    if (g.items) { const ul = mk("ul"); g.items.forEach((x) => { const li = mk("li", "", typeof x === "string" ? x : null); if (typeof x !== "string") li.appendChild(x); ul.appendChild(li); }); box.appendChild(ul); } else box.appendChild(mk("p", "", g.text));
    host.appendChild(box);
  });
  const more = (list, label) => {
    const d = mk("details", "cf-more"), sm = mk("summary", "", label), cv = mk("span", "cv7"), inner = mk("div", "cf-more-in");
    cv.setAttribute("aria-hidden", "true"); sm.appendChild(cv); d.open = !!detailsOpen;
    groups(inner, list);
    d.append(sm, inner); body.appendChild(d);
  };
  if (note) {
    const texty = (details || []).filter((g) => !g.items);
    texty.forEach((g) => more([{ text: g.text }], g.label || t("cf.more")));
    const line = mk("div", "cf-stop"), tb = mk("button", "btn-quiet", t("cf.more")), pop = mk("div", "cf-pop");
    tb.type = "button"; pop.id = "cf-pop"; pop.hidden = true; tb.setAttribute("aria-expanded", "false"); tb.setAttribute("aria-controls", pop.id);
    groups(pop, (details || []).filter((g) => g.items));
    tb.addEventListener("click", () => cfPopToggle(tb, pop, pop.hidden));
    line.append(mk("span", "t", note), tb, pop); body.appendChild(line);
  } else if (details && details.length) more(details, t("cf.more"));
  const pre = choices && choices.find((c) => c.checked && !c.disabled);
  $("del-ok").textContent = pre ? pre.ok : ok; $("del-ok").disabled = !!okDisabled || !!(choices && !pre);
  // okWhy = 停用的主鈕為什麼按不了(lines 裡的那一句):讀屏停在鈕上時唸得到
  if (okDisabled && okWhy && $("del-ok-why")) $("del-ok").setAttribute("aria-describedby", "del-ok-why"); else $("del-ok").removeAttribute("aria-describedby");
  $("del-modal").querySelector(".modal-head").classList.toggle("cloud", env === "cloud");
  $("del-env").hidden = env !== "cloud"; $("del-env").textContent = env === "cloud" ? t("env.cloud") : "";
  $("del-where").hidden = !footWhere; $("del-where").textContent = footWhere || "";
  $("del-mark").className = "mode " + (markKind || "paper");
  $("del-mark").hidden = !mark; $("del-mark").textContent = mark || "";
  $("del-alt").hidden = !alt; $("del-alt").textContent = alt ? alt.label : "";
  $("del-link").hidden = !link; $("del-link").textContent = link ? link.label : "";
  $("del-alt").classList.toggle("cf-alt-danger", !!(alt && alt.danger));
  // alt.disabled + alt.why(lines 裡那個節點的 id):停用的次鈕講得出為什麼按不了(解除綁定框:有未確認的單不給重新平倉)
  $("del-alt").disabled = !!(alt && alt.disabled);
  if (alt && alt.disabled && alt.why) $("del-alt").setAttribute("aria-describedby", alt.why); else $("del-alt").removeAttribute("aria-describedby");
  $("del-modal").classList.toggle("has-alt", !!alt);
  $("del-modal").classList.toggle("has-choices", !!choices);
  // armMs:開框(重畫)後這麼久內主鈕、次鈕的點擊不算;dblGuard:雙擊的第二下(e.detail > 1)一律不算——啟動下單框「單變了」重畫用(稽核 0158 M1,同網頁 armAt)
  delCtx = { custom: true, armAt: armMs ? Date.now() + armMs : 0, dblGuard: !!dblGuard, stay, onOk: choices ? (pre ? pre.onOk : null) : onOk, onAlt: alt && alt.onOk, altStay: !!(alt && alt.stay), onLink: link && link.onClick, linkStay: !!(link && link.stay), opener, onCancel, owned };   // owned:這個框是誰的哪一台雲端主機(trade.js trOwned)
  delOkArm(!!armMs); if (armMs) { const c = delCtx; setTimeout(() => { if (delCtx === c) delOkArm(false); }, armMs); }
  $("view-ws").inert = true; $("set-scrim").inert = true; $("lai-scrim").inert = true;   // 疊在「用你自己的 AI」上面時(回合中按〔使用〕):底下那層也鎖
  // single:只有一顆鈕(「知道了」那種:沒有要取消的事)。焦點給它;Esc / 框外 / ✕ 照舊關
  $("del-cancel").hidden = !!single;
  const sc = $("del-scrim"); sc.hidden = false;
  requestAnimationFrame(() => { if (!sc.hidden) sc.classList.add("open"); });   // 背景視窗的 rAF 會被節流到關框之後才跑:關掉的框不再掛 open(QA 0158 P2-3)
  const fx = focus && $(focus);
  if (fx) { fx.focus(); if (typeof fx.select === "function") fx.select(); }
  else if (single) $("del-ok").focus(); else $("del-cancel").focus();
}
function cfPopToggle(tb, pop, on) { pop.hidden = !on; tb.setAttribute("aria-expanded", on ? "true" : "false"); }
// Esc 一次只收一層(canon Tooltip):確認框裡的小卡開著就只收小卡、焦點回〔細節〕;收了回 true
function cfPopEsc() {
  const pop = $("del-body").querySelector(".cf-pop"); if (!pop || pop.hidden) return false;
  cfPopToggle(pop.previousElementSibling, pop, false); pop.previousElementSibling.focus(); return true;
}
function delClose(deleted) {
  const sc = $("del-scrim"); if (sc.hidden || sc.dataset.lock) return;   // lock:策略庫購買扣款在路上(library.js libPurchase),Esc / ✕ / 框外都不關
  sc.classList.remove("open"); sc.hidden = true;
  delOkBusy(false); delOkArm(false);
  $("set-scrim").inert = false; $("lai-scrim").inert = false;
  $("view-ws").inert = laiOn();   // 確認框疊在「用你自己的 AI」上面:關掉確認框,工作頁仍歸那個框鎖著
  const c = delCtx; delCtx = null;
  if (c && c.onCancel && !c.acted) c.onCancel();   // 取消 / ✕ / Esc / 框外 / 被程式收掉都算沒按主鈕
  // 下一個用這個框的人(刪對話)不該看到上一個的第二顆鈕、也不該看到上一個的「雲端」記號
  $("del-alt").hidden = true; $("del-alt").disabled = false; $("del-alt").removeAttribute("aria-describedby"); $("del-link").hidden = true; $("del-mark").hidden = true; $("del-modal").classList.remove("has-alt", "has-choices"); $("del-ok").disabled = false; $("del-ok").removeAttribute("aria-describedby");
  $("del-title").removeAttribute("title"); $("del-env").hidden = true; $("del-where").hidden = true; $("del-modal").querySelector(".modal-head").classList.remove("cloud"); $("del-cancel").hidden = false; $("del-cancel").textContent = t("del.cancel");
  if (deleted) $("cs-search").focus();
  else if (c && c.opener && c.opener.isConnected) c.opener.focus();
  if (typeof phAskMaybe === "function") setTimeout(phAskMaybe, 0);   // 等著的配對確認框:這個框關了才跳
}
$("del-cancel").addEventListener("click", () => delClose(false));
$("del-close").addEventListener("click", () => delClose(false));
$("del-scrim").addEventListener("mousedown", (e) => { if (e.target === $("del-scrim")) delClose(false); });
$("del-scrim").addEventListener("keydown", (e) => trapTab(e, $("del-modal")));
// 主鈕與次鈕同一條:剛換內容那 armMs 之內、或連點的第二下(dblGuard)都不算,見 confirmBox 的 delCtx
function delCtxEarly(e) { return !!delCtx && ((delCtx.dblGuard && !!e && e.detail > 1) || (!!delCtx.armAt && Date.now() < delCtx.armAt)); }
// alt.stay:按次鈕不關框,由 onOk 原地換內容(解除綁定框 ②→④,不閃)
$("del-alt").addEventListener("click", (e) => {
  if (delCtxEarly(e)) return;
  const go = delCtx && delCtx.onAlt;
  if (delCtx && delCtx.altStay) { if (go) go(); return; }
  if (delCtx) delCtx.acted = true; delClose(false); if (go) go();
});
// link.stay:按了不關框(改價 v3 方案框框腳的〔用錢包付〕要留在框裡鎖住扣款,同 alt.stay)
$("del-link").addEventListener("click", () => { const go = delCtx && delCtx.onLink; if (delCtx && delCtx.linkStay) { if (go) go(); return; } delClose(false); if (go) go(); });
$("del-ok").addEventListener("click", async (e) => {
  if ($("del-ok").disabled) return;   // 停用中的鈕(啟動框單變了那一態)程式觸發的 click 也不算
  if (delCtxEarly(e)) return;
  if (delCtx && delCtx.custom) { const go = delCtx.onOk; if (!go) return; if (delCtx.stay) { go(); return; } delCtx.acted = true; delClose(false); go(); return; }   // 沒選選項(choices):鈕本來就停用,這裡再守一次
  const m = delCtx && delCtx.m; if (!m) return;
  if (!(await window.blave.deleteSession(m.id))) { delClose(false); const w = csWhy(); w.textContent = t("cs.delFail"); w.hidden = false; return; }   // 沒刪成(回覆中那條 / 寫不進):不能無聲關框
  { const T = CS.tabs.get(m.id); if (T) tabsClose(T, { deleted: true }); }
  await csRenderList();
  delClose(true);
});
// 標題沒有存檔,每次從那條的第一句算:不帶給引擎看的附件那行;純附件開頭的只留檔名(標題是純文字,不放圖示)
function csTitleOf(content) { const a = splitAttachNote(content); return a.text || (a.attachments[0] ? attachShown(a.attachments[0]) : ""); }
async function csFetchItems() { csItems = (await window.blave.listSessions()).map((m) => ({ ...m, title: csTitleOf(m.title) })); }
async function csRenderList() {
  await csFetchItems();
  csFilter();
}
/* 今天／昨天／更早分組(同 web),組內照最後活動時間新的在上;狀態不改排序,列不跳組 */
const CS_GROUP_KEY = { today: "tabs.group.today", yesterday: "tabs.group.yesterday", earlier: "tabs.group.earlier" };
function csGroupOf(sec) {
  const d = new Date(sec * 1000), now = new Date(), day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  return diff <= 0 ? "today" : diff === 1 ? "yesterday" : "earlier";
}
function csFilter() {
  const q = ($("cs-search").value || "").trim().toLowerCase();
  const box = $("cs-rows"); box.innerHTML = "";
  let last = null;
  csItems.filter((m) => !q || String((m.title && (fixedLabel(m.title, "title") || m.title)) || "").toLowerCase().includes(q)).forEach((m) => {
    const g = csGroupOf(m.last || 0);
    if (g !== last) { last = g; const h = document.createElement("div"); h.className = "cs-group"; h.textContent = t(CS_GROUP_KEY[g]); box.appendChild(h); }
    box.appendChild(csRow(m));
  });
}
function csShowList(on) {
  const w = $("cs-why"); if (w) { w.hidden = true; w.textContent = ""; delete w.dataset.busy; }   // 原因句講的是清單或標題列上剛按的那一下:換層就收
  $("cs-list").hidden = !on;
  $("cs-head").classList.toggle("is-list", on);
  $("cs-toggle").setAttribute("aria-expanded", on ? "true" : "false");
  $("cs-toggle").setAttribute("aria-label", t(on ? "cs.back" : "cs.all"));
  // 被清單蓋住的聊天本體退出 Tab 順序與輔具樹
  $("chat-scroll").inert = on; document.querySelector(".chat-input-wrap").inert = on;
  if (on) { $("cs-search").value = ""; csSearched = false; csRenderList(); requestAnimationFrame(() => { if (!$("cs-list").hidden) $("cs-search").focus(); }); }
}
$("cs-toggle").addEventListener("click", () => { const open = $("cs-list").hidden; csShowList(open); if (open) trackFeature("hist_open"); });
$("cs-new").addEventListener("click", csNewClick);
// 歷史搜尋:只比對標題(第一句),即時篩;沒有符合時清單是空的,不印提示(spec §4)
$("cs-search").addEventListener("input", () => { csFilter(); if (!csSearched) { csSearched = true; trackFeature("hist_search"); } });
let csSearched = false;
/* 開場:接回上次那條。db 裡找不到(被刪了、或還沒講過話)就是一條新的 */
async function csInit() { await tabsRestore(); }
let running = false;
let turnViewCloud = false;   // 這一條的回合送出時是對著雲端主機(更新雲端主機只擋這種,見 chattabs.js csCloudTurn)
let turnSeqMine = 0;   // 這一個分頁正在跑的那一輪是第幾輪(turnSeq 是全 app 的流水號;每個分頁各記自己那一輪,見 chattabs.js TAB_KEYS)
let turnSeq = 0;   // 回合序號:每跑起來一輪 +1。參數掃描分頁的「已送出」只認送出那一輪(掃描回合沒產出,下一輪無關的回合不可以又鎖回「已送出」)
let liveBubble = null;

/* 黏底:用戶一往上捲就放開,捲回底部(或往下捲到離底 CHAT_STICK_PX 內)、送出新訊息(scrollChat(true))才再黏上。
   放開的判準:scrollTop 比上一次記下的位置小。chatTop 在程式自己捲完也要同步(稽核 M1):不然串流中「chunk 捲到底＋用戶同一個 frame
   往上捲 50px」比的是舊位置,判不出往上;晚到的事件看到的又是程式剛捲到的值,不會誤放開。內容變短被瀏覽器夾回底部(離底 ≤1)照舊黏著。
   滾輪往上、往上捲的按鍵先一步放開(同 suggest.js 的用戶意圖偵測):觸控板慢慢捲時,每次 chunk 之間累積不到 40px 也不會被拉回去。
   force 要 === true:img load 會把 Event 傳進來 */
const CHAT_STICK_PX = 40;
let chatStick = true, chatTop = 0;
$("chat-scroll").addEventListener("scroll", () => {
  const box = $("chat-scroll"), dist = box.scrollHeight - box.scrollTop - box.clientHeight;
  if (dist <= 1) chatStick = true;
  else if (box.scrollTop < chatTop) chatStick = false;
  else if (dist <= CHAT_STICK_PX) chatStick = true;
  chatTop = box.scrollTop;
});
// 還不能捲(scrollTop 0)時不放開:那時不會有 scroll 事件把它黏回去,回覆長過一屏也不會跟著捲(稽核 r2 S1)
$("chat-scroll").addEventListener("wheel", (e) => { if (e.deltaY < 0 && $("chat-scroll").scrollTop > 0) chatStick = false; }, { passive: true });
$("chat-scroll").addEventListener("keydown", (e) => { if ((e.key === "ArrowUp" || e.key === "PageUp" || e.key === "Home") && $("chat-scroll").scrollTop > 0) chatStick = false; });
function scrollChat(force) {
  if (force === true) chatStick = true;
  // chattabs.js 在 app.js 之後才載,ResizeObserver 可能先觸發(QA 0158 P2-1);那時只有一條、不是背景
  if (typeof tabBg === "function" && tabBg()) return;   // 背景分頁的事件:捲動容器是眼前那條的
  if (chatStick) { const box = $("chat-scroll"); box.scrollTop = box.scrollHeight; chatTop = box.scrollTop; }
}
// 內容晚長高(結果卡的圖載完)、欄被壓矮(建議托盤長出來)都沒有 scroll 事件:黏著就補捲到底。停在 scrollTop 0 時
// Chromium 的 scroll anchoring 不作用,不補就整段結論留在畫面外(0.1.57 驗收 S2)。往上捲著的 chatStick 是 false,不拉。
// 每個分頁的 .chat-thread 由 chattabs.js 建好時掛上
const chatRO = typeof ResizeObserver === "function" ? new ResizeObserver(() => scrollChat()) : null;
if (chatRO) chatRO.observe($("chat-scroll"));

/* ── agent 回覆的顯示 ─────────────────────────────────
   原文留在 el._raw(串流是一段一段接上來的),畫面由 paintAi 重畫。做兩件事:
   1. 拿掉給外殼看的標記(`<blave-card:…/>`,runtime 要 agent 在「拿不到 Blave 資料」時附上;
      串流到一半的半截標記也先藏起來),有標記就記在 el._cards。
   2. markdown 照網頁工作頁(marked,gfm + breaks)的規則排:標題、清單(含巢狀)、表格、``` 圍欄、引言、分隔線,
      行內粗體 / 斜體 / 刪除線(只認 ~~,單一個 ~ 是「0.1~2.38」的範圍符號)/ 程式碼 / 連結 / 換行。
      網頁是 marked 產 HTML 再過 DOMPurify;這裡不解讀 HTML:只產結構,DOM 由 mdPaint 一個節點一個節點組,
      字串一律走 textContent。agent 寫的 `<img onerror=…>`、`<b>` 原樣當文字顯示。 */
const CARD_TAG = /<blave-card:([a-z-]+)\/>/g;
/* 建議下一步的 <suggest> 區塊:runtime 在 finalize 剝掉、另送 suggestions chunk(renderer/suggest.js 畫)。
   runtime 沒走到 finalize 的回合(出錯、被殺)草稿會原樣升格——這裡再剝一次,同 runtime _SUGGEST_BLOCK_RE / _SUGGEST_OPEN_TAIL_RE */
const SUG_BLOCK = /[ \t]*<suggest>[\s\S]*?<\/suggest>[ \t]*/g;
const SUG_OPEN_TAIL = /[ \t]*<suggest>(?:(?!<\/suggest>)[\s\S])*$/;
/* 工具呼叫樣式的建議句(`<invoke name="suggest">…</invoke>`):runtime extract_suggestions 修好之前存下的歷史裡還有原文
   (0.1.57 驗收 S4)。同 runtime _SUGGEST_INVOKE_RE / _SUGGEST_INVOKE_TAIL_RE:先收成 <suggest> 空區塊再走上面那條剝;
   沒閉合的只在真的是尾段時剝,後面還有正文就整段不動。只在定稿(live=false)做,串流中不動 */
const SUG_INVOKE = /(?:<function_calls>\s*)?<invoke\s+name=["']?suggest["']?\s*>(?:(?!<invoke\b|<\/invoke>)[\s\S])*<\/invoke>(?:\s*<\/function_calls>)?/g;
const SUG_INVOKE_TAIL = /(?:<function_calls>\s*)?<invoke\s+name=["']?suggest["']?\s*>(?:\s*<parameter\b[^>]*>[^<\n]*<\/parameter>)*\s*(?:<parameter\b[^>]*>[^<\n]*)?(?:<\/?\w*)?\s*$/;
/* 「等你回覆」標記 <await/>(references/turn-events.md,三種寫法):runtime finalize 剝掉、done 帶 awaiting(主行程存);
   串流中的 delta 與沒走到 finalize 的回合在這裡再剝一次,半截的(`<awa`)比照 `<sug` 先藏 */
const AWAIT_TAG = /[ \t]*<await\s*\/?>(?:<\/await>)?[ \t]*/g;
const LIVE_TAIL_TAGS = ["<suggest>", "<await/>", "<await />", "</await>", "<form", "<first-run-none/>", "<answers"];
/* 答案鈕 <answers> 區塊(renderer/answers.js):runtime finalize 剝掉、另送 answers chunk;沒走到 finalize 的回合在這裡再剝。
   同 runtime _ANSWERS_BLOCK_RE / _ANSWERS_OPEN_TAIL_RE(tests/check_web_desktop_parity.js 比網頁那份) */
const ANS_BLOCK = /[ \t]*<answers(?:\s+default="\d")?\s*>[\s\S]*?<\/answers>[ \t]*/g;
const ANS_OPEN_TAIL = /[ \t]*<answers\b(?:(?!<\/answers>)[\s\S])*$/;
/* 設定表單標記(renderer/form.js;runtime/form_ask.py):runtime finalize 剝掉、另送 form chunk。定稿時只剝標記、內容留著(沒走到 finalize 的回合,
   同 runtime strip_tags);串流中獨立成行的 <form> 到 </form>(還沒關就到尾)整塊先藏(formLiveMask),題目不會一行行閃出來。
   開、關、行內、舊式 <form id=…/> 都吃;帶屬性的長半截超過 LIVE_TAIL_TAGS 那條的前綴判斷,另用 FORM_OPEN_TAIL 藏 */
const FORM_TAG = /[ \t]*<\/?form\b[^<>]*>[ \t]*/g;
const FORM_OPEN_TAIL = /[ \t]*<form\b[^<>]*$/;
function formLiveMask(text) {
  const out = [];
  let inside = false;
  for (const line of text.split("\n")) {
    const s = line.trim();
    if (inside) { if (s === "</form>") inside = false; continue; }
    if (s === "<form>") { inside = true; continue; }
    out.push(line);
  }
  return out.join("\n");
}
/* 純函式(tests/check_shell_paint.js 直接測它):原文 → { cards, blocks }。``` 圍欄裡的東西一個字都不動——
   `f(**a, **b)`、`2**3` 被當成粗體吃掉星號的話,用戶照畫面抄策略碼會抄錯。`live` = 還在串流:尾端半截的標記
   先藏起來;回合結束後用 live=false 重畫一次,真的以 `<` 結尾的回覆才不會被永久吃掉。 */
function aiParts(raw, live) {
  const cards = [];
  let text = String(raw).replace(CARD_TAG, (_m, name) => { cards.push(name); return ""; });
  if (!live && text.indexOf("<invoke") >= 0) text = text.replace(SUG_INVOKE, "<suggest>\n</suggest>").replace(SUG_INVOKE_TAIL, "<suggest>\n</suggest>");
  if (text.indexOf("<suggest>") >= 0) text = text.replace(SUG_BLOCK, "").replace(SUG_OPEN_TAIL, "").replace(/\s+$/, "");
  if (text.indexOf("<answers") >= 0) text = text.replace(ANS_BLOCK, "").replace(ANS_OPEN_TAIL, "").replace(/\s+$/, "");
  if (text.indexOf("<await") >= 0) text = text.replace(AWAIT_TAG, "").replace(/\s+$/, "");
  if (text.indexOf("<first-run-none/>") >= 0) text = text.split("<first-run-none/>").join("").replace(/\s+$/, "");   // 首開・上網找沒點子的記號(runtime 收尾才剝,串流中先藏)
  if (live && text.indexOf("<form>") >= 0) text = formLiveMask(text);
  if (text.indexOf("<form") >= 0 || text.indexOf("</form") >= 0) text = text.replace(FORM_TAG, "").replace(/\s+$/, "");
  if (live) {
    text = text.replace(FORM_OPEN_TAIL, "");
    const lt = text.lastIndexOf("<"), tail = lt >= 0 ? text.slice(lt) : "";
    // <suggest> / <await/> 還沒湊齊(`<sug`、`<awa`)也先藏:湊齊後才剝得到,中間那一兩拍會閃出字面
    if (lt >= 0 && tail.length <= 40 && !tail.includes(">") && ("<blave-card:".startsWith(tail.slice(0, 12)) || LIVE_TAIL_TAGS.some((x) => x.startsWith(tail)))) text = text.slice(0, lt);
  }
  if (cards.length) text = text.replace(/\s+$/, "");
  return { cards, blocks: mdBlocks(text, 0) };
}
function paintAi(el, raw, live) {
  el._raw = raw;
  const r = aiParts(raw, live !== false);
  el._cards = r.cards;
  el.textContent = "";
  mdPaint(el, r.blocks);
  chatUrls(el);
}
/* 聊天裡的連結(spec chat-long-url-2026-10-30):title 一律換成解碼後的完整網址;連結字就是網址本身才縮短(md.js urlLabel)。
   描述字像網址、網域卻跟 href 不同時,改顯示 href 算出來的字(防釣魚);沒有斜線的 AGENTS.md、v0.1.37 是檔名與版號,不算像網址。
   比對前兩邊都過 new URL:吸收結尾斜線、大小寫、CJK 轉碼的差異(網頁 marked 會 encodeURI href)。縮過的掛 data-url-short,複製時換回 href */
const urlHost = (s) => { try { return new URL(/^https?:\/\//i.test(s) ? s : "https://" + s).hostname.replace(/^www\./, ""); } catch (_) { return null; } };
function chatUrls(el) {
  el.querySelectorAll("a[href]").forEach((a) => {
    const href = a.getAttribute("href"), text = a.textContent.trim();
    a.title = urlTitle(href);
    let bare = false;
    try { bare = new URL(text).href === new URL(href).href; } catch (_) { bare = false; }   // 字不是網址
    if (!bare && !(URL_LIKE.test(text) && urlHost(text) !== urlHost(href))) return;
    const label = urlLabel(href);
    if (!label || label === text) return;
    a.textContent = label; a.dataset.urlShort = "";
  });
}
/* 回合結束系統通知的摘錄(spec agent-reply-notifications-0130 §3.3;網頁工作頁有同一支、同一組測資):原文 → 前 60 字純文字,有截斷接「…」。
   剝完是空的回 "",空摘錄的字由主行程依型別補。純函式(tests/check_shell_reply_snippet.js) */
const RS_MAX = 60;
function replySnippet(raw) {
  let s = String(raw == null ? "" : raw).replace(/\r\n?/g, "\n").replace(CARD_TAG, "").replace(SUG_BLOCK, " ").replace(SUG_OPEN_TAIL, "").replace(ANS_BLOCK, " ").replace(ANS_OPEN_TAIL, "").replace(AWAIT_TAG, " ").replace(FORM_TAG, " ");
  const keep = [];
  let fence = null;
  for (const line of s.split("\n")) {
    const f = /^\s*(`{3,}|~{3,})/.exec(line);
    if (fence) { if (f && f[1][0] === fence[0] && f[1].length >= fence.length && !line.trim().slice(f[1].length).trim()) fence = null; continue; }
    if (f) { fence = f[1]; continue; }                     // 圍欄程式碼整段刪(沒收尾的也刪到底)
    if (/^\s*\|/.test(line)) continue;                       // 表格(含 |---| 分隔列)
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) continue;   // 水平線
    keep.push(line.replace(/^\s{0,3}#{1,6}\s+/, "").replace(/^\s*(>\s?)+/, "").replace(/^\s*(?:[-*+]|\d+[.)])\s+/, ""));
  }
  const code = [];
  s = keep.join("\n")
    .replace(/`+([^`\n]+?)`+/g, (_m, x) => { code.push(x); return "\u0000" + (code.length - 1) + "\u0000"; })   // 行內程式碼留字,不讓下面的粗斜體吃掉裡面的記號
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/<\/?[A-Za-z][^<>]*>/g, "")
    .replace(/\b(?:https?:\/\/|www\.)\S+/g, "")
    .replace(/(\*\*|__|~~)(?=\S)([\s\S]*?\S)\1/g, "$2")
    .replace(/(^|[^\w*])\*(?=\S)([^*\n]*?\S)\*(?![\w*])/g, "$1$2")
    .replace(/(^|[^\w])_(?=\S)([^_\n]*?\S)_(?!\w)/g, "$1$2")   // snake_case 的底線不動
    .replace(/\u0000(\d+)\u0000/g, (_m, i) => code[Number(i)])
    .replace(/\s+/g, " ").trim();
  if (!s) return "";
  let g; try { g = [...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(s)].map((x) => x.segment); } catch (_) { g = Array.from(s); }
  return g.length > RS_MAX ? g.slice(0, RS_MAX).join("").trimEnd() + "…" : s;
}
/* 送出後泡泡末行的附件:迴紋針(複製輸入框那顆 .icon-attach,不另畫一個)+ 檔名。建 element,檔名走文字節點(不拼 HTML 字串) */
/* 從檔名畫回來時,畫線那個檔寫「TradingView 畫線」:紀錄裡只有檔名,標的與種類只有送出當下知道 */
const attachShown = (name) => (name === "tradingview-drawing.json" ? t("tv.d.plain") : name);
const attachSent = (a) => (a.file.drawing ? tdText(a.file.drawing) : a.name);   // 剛送出的:同附件列那句
function attachLine(name) {
  const s = document.createElement("span"); s.className = "msg-attach";
  s.append($("attach-btn").querySelector(".icon-attach").cloneNode(true), document.createTextNode(name));
  return s;
}
function addMsg(cls, text, attachments) {   // attachments:這句帶的檔名清單(只有 cls === "you"),原句之後一個檔一行「迴紋針 + 檔名」(同雲端;無縮圖)
  const el = document.createElement("div");
  el.className = "msg " + cls;
  if (cls === "you") {
    // 泡泡樣式掛在子元素上(app.css `.msg.you .bubble`);.msg.you 自己只負責靠右
    const b = document.createElement("div");
    const lab = fixedLabel(text);
    b.className = "bubble"; b.textContent = lab || text;   // 固定觸發句只顯示摘要(B5);重送 / 存檔用的仍是原文
    if (lab) b._fixed = text;   // 摘要是照當下語言組的:切語言時 youRelang 用原句重組
    (attachments || []).forEach((name, i) => { if (text || i) b.appendChild(document.createTextNode("\n")); b.appendChild(attachLine(name)); });   // 泡泡是 pre-wrap:換行後自成一行
    el.appendChild(b);
  } else if (cls === "ai") {
    paintAi(el, text, false);
  } else {
    el.textContent = text;
    if (cls === "sys") srSay(text);
  }
  chatEl().appendChild(el);
  busyPin();            // 等待指示器永遠留在最後一列
  scrollChat();
  return el;
}
function youRelang() { $("chat-scroll").querySelectorAll(".msg.you .bubble").forEach((b) => { if (b._fixed) b.textContent = fixedLabel(b._fixed) || b._fixed; }); }
/* 對話裡的連結(agent 回覆的 markdown、新聞 Sources)交給系統瀏覽器,不在 app 視窗內導覽。要 preventDefault:
   不然 <a target=_blank> 會走主行程的導覽守門(只放行 blave.org),新聞網站點了沒反應(0.1.1 用戶回報)。
   mdHref 已經只收 http(s),這裡再看一次是因為 href 是從 DOM 拿的 */
const chatLink = (e) => {
  if (e.type === "auxclick" && e.button !== 1) return;   // 中鍵才算;右鍵留給系統選單
  const a = e.target.closest("a[href]"); if (!a) return;
  e.preventDefault();
  if (/^https?:\/\//i.test(a.href)) { if (typeof insLink === "function") insLink(a.href); else window.blave.openExternal(a.href); }   // 找靈感找到的來源在 app 裡開,其餘走系統瀏覽器(renderer/inspiration.js)
};
// Cmd/Ctrl+click 是帶 metaKey/ctrlKey 的 click,同一條;中鍵是 auxclick,不攔會走 window.open → 白名單
["click", "auxclick"].forEach((ev) => $("chat-scroll").addEventListener(ev, chatLink));
/* 選取複製碰到縮過的連結:text/plain 與 text/html 裡那條換成完整網址(spec chat-long-url §3)。只選到一部分也整條換:
   在複本範圍上擴到整個連結,不動用戶的反白(按 Cmd+C 時反白不跳)。沒碰到縮過的連結就完全不攔。
   純文字走離屏 div 的 innerText:detached fragment 的 textContent 會吃掉段落之間的換行 */
function chatCopy(e) {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount || !e.clipboardData) return;
  const r = sel.getRangeAt(0).cloneRange();
  const short = (n) => { const x = n && (n.nodeType === 1 ? n : n.parentElement); return x ? x.closest("a[data-url-short]") : null; };
  const a0 = short(r.startContainer), a1 = short(r.endContainer);
  if (a0) r.setStartBefore(a0);
  if (a1) r.setEndAfter(a1);
  const frag = r.cloneContents(), hits = frag.querySelectorAll("a[data-url-short]");
  if (!hits.length) return;
  hits.forEach((a) => { a.textContent = a.getAttribute("href"); });
  const box = document.createElement("div");
  box.style.cssText = "position:fixed;left:-99999px;top:0;white-space:pre-wrap";
  box.appendChild(frag); document.body.appendChild(box);
  const text = box.innerText, html = box.innerHTML;
  box.remove();
  e.clipboardData.setData("text/plain", text); e.clipboardData.setData("text/html", html);
  e.preventDefault();
}
$("chat-scroll").addEventListener("copy", chatCopy);

/* 圖片放大(lightbox):點圖開、點任何地方 / Esc / ✕ 關。焦點關掉後回到原本那張圖。 */
/* 放大檢視(canon chat-shell › agent 貼的圖;spec chat-image-strip-0160 §5):序列是這條對話畫面上所有 agent 圖,打開時照 DOM 順序收,不另存;
   ← → 與兩顆鈕切換、走到頭停用不循環;Tab 只在關閉／上一張／下一張之間轉;關掉後焦點回到當下看的那張 */
const LB = { list: [], i: 0 };
function lbItems() { return [...chatEl().querySelectorAll(".msg.img .img-zoom, .img-strip .img-zoom")]; }
function lbOpen(opener) {
  LB.list = lbItems(); LB.i = Math.max(0, LB.list.indexOf(opener));
  if (!LB.list.length) LB.list = [opener];
  lbShow();
  $("view-ws").inert = true;
  const sc = $("lb-scrim"); sc.hidden = false;
  requestAnimationFrame(() => sc.classList.add("open"));
  $("lb-close").focus();
  trackFeature("chat_img_zoom");
}
function lbShow() {
  const b = LB.list[LB.i], im = b.querySelector("img"), n = LB.list.length, cap = b.dataset.cap || "";
  $("lb-img").src = im.src; $("lb-img").alt = im.alt;
  $("lb-n").hidden = n < 2; $("lb-n").textContent = LB.i + 1 + " / " + n;
  $("lb-prev").hidden = $("lb-next").hidden = n < 2;
  $("lb-prev").disabled = LB.i === 0; $("lb-next").disabled = LB.i === n - 1;
  $("lb-cap").hidden = !cap; $("lb-cap").textContent = cap;
}
function lbStep(d) {
  const j = LB.i + d; if (j < 0 || j >= LB.list.length) return;
  LB.i = j; lbShow();
  const a = document.activeElement;   // 走到頭那顆鈕停用了:焦點移到另一顆,沒有就回關閉,不掉到 BODY
  if (a && a.disabled) { const o = $(a.id === "lb-prev" ? "lb-next" : "lb-prev"); (o.hidden || o.disabled ? $("lb-close") : o).focus(); }
}
function lbClose() {
  const sc = $("lb-scrim"); if (sc.hidden) return;
  sc.classList.remove("open"); sc.hidden = true; $("lb-img").removeAttribute("src");
  $("view-ws").inert = false;
  const cur = LB.list[LB.i];
  if (cur && cur.isConnected) { cur.focus(); cur.scrollIntoView({ block: "nearest", inline: "nearest" }); }
  LB.list = [];
}
$("lb-scrim").addEventListener("click", lbClose);
["lb-img", "lb-cap", "lb-n"].forEach((id) => $(id).addEventListener("click", (e) => e.stopPropagation()));   // 點圖以外的地方才關
$("lb-prev").addEventListener("click", (e) => { e.stopPropagation(); lbStep(-1); });
$("lb-next").addEventListener("click", (e) => { e.stopPropagation(); lbStep(1); });
$("lb-scrim").addEventListener("keydown", (e) => {
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); lbStep(e.key === "ArrowLeft" ? -1 : 1); return; }
  if (e.key !== "Tab") return;
  e.preventDefault();
  const ring = ["lb-close", "lb-prev", "lb-next"].map($).filter((b) => !b.hidden && !b.disabled);
  const k = ring.indexOf(document.activeElement);
  ring[(k + (e.shiftKey ? -1 : 1) + ring.length) % ring.length].focus();
});

/* agent 送來的圖(回測權益圖、熱圖、它自己畫的)。src 一律是主行程給的 data: URL。
   一張:限高 280。相鄰(中間沒有文字)兩張以上:併成一條橫向膠捲,第二張進來時第一張就地換成膠捲的一格、不動畫;
   重載照同一套(canon chat-shell › agent 貼的圖;spec chat-image-strip-0160)。說明字只進 alt 與放大檢視。
   捲到最新那張(spec clarify-form-v2 A6.1):單張變膠捲時、或加圖前就停在最右時,直接跳到最右(chatImgToEnd),新圖載入後再對一次;
   用戶在這一排有過手勢(chatImgHand)就不再跟,焦點框在這一排時也不捲。chat_img_scroll 只算手勢帶出的捲動(chatImgQuiet) */
function chatImgPrev() { let n = chatEl().lastElementChild; while (n && busy && n === busy.el) n = n.previousElementSibling; return n; }
function chatImgBtn(src, caption) {
  const zb = document.createElement("button"), im = document.createElement("img");
  zb.type = "button"; zb.className = "img-zoom"; zb.setAttribute("aria-haspopup", "dialog"); zb.dataset.cap = caption || "";
  im.src = src; im.alt = caption || t("chat.imageAlt"); im.draggable = false;
  im.addEventListener("load", () => { scrollChat(); const st = zb.closest(".img-strip"); if (st && st.blaveSync) { chatImgQuiet(st); st.blaveSync(); if (st.blaveFollow) chatImgToEnd(st); } });   // 解碼完才知道高度與寬
  zb.appendChild(im);
  zb.addEventListener("click", () => { if (zb.closest(".img-strip") && zb.closest(".img-strip").blaveDragged) return; lbOpen(zb); });
  return zb;
}
const IMG_DRAG_PX = 8;
const IMG_STRIP_KEYS = ["ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"];
/* chat_img_scroll 只算用戶自己捲的(稽核 clarify-a P2-1):手勢與焦點走進來亮 blaveGesture,scroll 只在它亮著時記。
   不是用戶帶出的捲動——程式捲到最右、加圖與圖載入後 scroll-snap 自己對位、版面變寬時瀏覽器夾位——發生前一律先熄掉 */
function chatImgQuiet(el) { el.blaveGesture = false; }
function chatImgHand(el) { el.blaveFollow = false; el.blaveGesture = true; }
function chatImgAtEnd(sc) { return sc.scrollLeft >= sc.scrollWidth - sc.clientWidth - 2; }   // 留 2px:snap 與小數寬
// 焦點框看得到(鍵盤走到某張)就不捲,不然晚到的圖把它推出畫面(designer clarify-a-chart-font §3;WCAG 2.4.11)。滑鼠點過的不畫框,照跟
function chatImgFocusShown(el) { try { return !!el.querySelector(":focus-visible"); } catch (_) { return false; } }
// 只動這一排的 scrollLeft、不用 scrollIntoView(會連整個聊天一起捲)、不搶焦點;直接跳,不吃 CSS 的平滑捲動
function chatImgToEnd(el) {
  if (chatImgFocusShown(el)) return;
  const sc = el.querySelector(".img-strip-sc"), max = sc.scrollWidth - sc.clientWidth;
  if (max <= 0 || sc.scrollLeft >= max) return;   // 呼叫端(加圖、load、ResizeObserver)都已先 chatImgQuiet
  sc.scrollTo({ left: max, behavior: "instant" });
}
function chatImgStrip() {
  const el = document.createElement("div"), sc = document.createElement("div"), fade = document.createElement("div");
  el.className = "msg img-strip"; el.setAttribute("role", "group");
  sc.className = "img-strip-sc"; fade.className = "img-strip-fade"; fade.setAttribute("aria-hidden", "true"); fade.hidden = true;
  el.append(sc, fade);
  let told = false;
  const sync = () => { const span = sc.scrollWidth - sc.clientWidth; fade.hidden = span < 24 || sc.scrollLeft >= span - 1; };
  el.blaveSync = sync;
  sc.addEventListener("scroll", () => { sync(); if (!told && el.blaveGesture) { told = true; trackFeature("chat_img_scroll"); } }, { passive: true });
  // Tab 走到露一半的那張:整張捲進來(扣掉右緣淡出),框不落在淡出底下。用戶在看那張,這次捲動照記
  sc.addEventListener("focusin", (e) => { const b = e.target.closest(".img-zoom"); if (b) { el.blaveGesture = true; b.scrollIntoView({ block: "nearest", inline: "nearest" }); } });
  // 滑鼠按住拖(Scroll row):超過 8px 才算拖,拖曳中暫停 snap,放開後那一下不開放大
  const hand = () => chatImgHand(el);
  let drag = null;
  sc.addEventListener("pointerdown", (e) => { hand(); if (e.pointerType !== "mouse" || e.button !== 0) return; drag = { x: e.clientX, left: sc.scrollLeft, on: false }; el.blaveDragged = false; });
  sc.addEventListener("pointermove", (e) => {
    if (!drag) return;
    if (!drag.on && Math.abs(e.clientX - drag.x) > IMG_DRAG_PX) { drag.on = true; sc.style.scrollSnapType = "none"; try { sc.setPointerCapture(e.pointerId); } catch (_) { } }
    if (drag.on) sc.scrollLeft = drag.left - (e.clientX - drag.x);
  });
  const end = () => { if (!drag) return; if (drag.on) { el.blaveDragged = true; sc.style.scrollSnapType = ""; setTimeout(() => { el.blaveDragged = false; }, 0); } drag = null; };
  sc.addEventListener("pointerup", end); sc.addEventListener("pointercancel", end);
  sc.addEventListener("wheel", hand, { passive: true });
  sc.addEventListener("touchstart", hand, { passive: true });
  sc.addEventListener("keydown", (e) => { if (IMG_STRIP_KEYS.includes(e.key)) hand(); });
  // 寬度晚到(載入歷史時聊天欄還沒顯示、視窗縮放):還在跟就再對一次
  if (typeof ResizeObserver === "function") new ResizeObserver(() => { chatImgQuiet(el); sync(); if (el.blaveFollow) chatImgToEnd(el); }).observe(sc);
  return el;
}
function chatImgRelabel(strip) {
  const bs = [...strip.querySelectorAll(".img-zoom")];
  bs.forEach((b, i) => { if (!b.dataset.cap) b.querySelector("img").alt = t("chat.imageN", { n: i + 1 }); });
  strip.setAttribute("aria-label", t("chat.imageCount", { n: bs.length }));
}
function addImage(src, caption) {
  const prev = chatImgPrev(), zb = chatImgBtn(src, caption);
  let el;
  if (prev && prev.classList.contains("img-strip")) {
    el = prev; const sc = el.querySelector(".img-strip-sc");
    if (sc.clientWidth > 0) el.blaveFollow = chatImgAtEnd(sc);   // 量在加圖之前:用戶往回看舊圖時不動他;聊天欄收起量不到,沿用原值
    chatImgQuiet(el); sc.appendChild(zb);
  } else if (prev && prev.classList.contains("img") && prev.tagName === "FIGURE") {
    el = chatImgStrip(); el.blaveFollow = true;
    const first = prev.querySelector(".img-zoom"), had = document.activeElement === first;
    el.querySelector(".img-strip-sc").append(first, zb); prev.replaceWith(el);
    if (had) first.focus({ preventScroll: true });
    chatImgQuiet(el);   // 上一行的 focusin 不是用戶的手勢
  } else {
    el = document.createElement("figure"); el.className = "msg img"; el.appendChild(zb);
    chatEl().appendChild(el);
  }
  if (el.classList.contains("img-strip")) { chatImgRelabel(el); el.blaveSync(); }   // 跟到最右等新圖 load(寬度那時才準)
  busyPin(); scrollChat();
  return el;
}

/* ── 等待指示器(送出 → 回合結束) ──────────────────
   搬 web 工作頁思考列的 v1 子集:tick 條 + 動詞 + 秒數。行為對齊
   workspace.html 的 showActivity / addTick / endTurn:
   ・送出就長出來(不等 started,把引擎暖機那段也蓋住,同 web 遮 VM round-trip)
   ・工具開跑 → 動詞換「執行中 · 第 N 步」
   ・回覆開始串流 → 隱藏(web 對「沒有可展開內容」的思考列就是隱藏)
   ・下一個 thinking / tool 事件 → 原地復活
   ・回合結束 → **留下來**當可展開的「思考過程」標記(同 web 的 P2)。展開面板裡
     上面是工具收據(一次呼叫一列:記號 + 動詞 + 受詞 + 耗時),下面是思考文字。
     沒有任何工具也沒有思考的回合才整塊移除。
   原本每次工具呼叫都往聊天欄塞一行「● Bash」,一輪跑十幾個工具就把回覆淹掉。 */
const TICK_WINDOW = 8;   // 窗口內看得到的格數
const TICK_PITCH = 6;    // 每格 px(2px 條 + 4px 間距),與 CSS 同值
let busy = null;
let thinkFoldSeq = 0;   // aria-controls:每個回合的展開區各一個 id

function motionBaseMs() {
  const v = getComputedStyle(document.documentElement)
    .getPropertyValue("--motion-base").trim();
  if (v.endsWith("ms")) return parseFloat(v) || 180;
  if (v.endsWith("s")) return (parseFloat(v) || 0.18) * 1000;
  return 180;
}
function reducedMotion() {
  return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
function busyPin() {
  if (busy && busy.el.parentNode) chatEl().appendChild(busy.el);
}
function busyTick() {
  const strip = busy && busy.ticksIn;
  if (!strip) return;
  strip.appendChild(document.createElement("i"));
  requestAnimationFrame(() => {
    if (!busy || busy.ticksIn !== strip) return;
    const kids = strip.children;
    for (let i = 0; i < kids.length; i++) {
      const age = kids.length - 1 - i;
      kids[i].style.opacity = age === 0 ? "1" : age <= 2 ? "0.55" : age <= 6 ? "0.26" : "0.12";
    }
    const overflow = kids.length - TICK_WINDOW;
    if (overflow > 0) strip.style.transform = `translateX(${-(overflow * TICK_PITCH)}px)`;
  });
}
/* ── 回合狀態列(canon › Components › 回合狀態列;spec-turn-status-summary 行為規則)──────────
   runtime 在每個 tool chunk 帶 kind／kind_obj(／kind_tab),這裡照 kind 查 act.* 字串:「正在讀 investing.com」。
   1 有工具在跑 → 最晚開始、還在跑的那個;2 silent 不進集合;3 沒工具在跑:同一段文字寫了 ≥1.5 秒且 1.5 秒內還有字 →
   「正在寫回覆」,否則「正在思考」;4 字至少停 1.2 秒(期間只留最新的,到時直接換上);5 瀏覽器有頁在等用戶 →「等你操作」;
   6 在等別的對話用完瀏覽器(ACT.brWait)→ 那一句留到輪到為止,同一輪的工具通知蓋不掉它。
   actWant 是純函式,tests/check_shell_turn_status.js 從原文切出來跑。 */
const ACT_HOLD_MS = 1200, ACT_REPLY_MS = 1500;
let ACT = { running: new Map(), seq: 0, shown: null, shownAt: 0, textStart: 0, lastDelta: 0, timer: null, prep: null, lastWant: null };
const ACT_WRITE_TOOLS = ["Write", "Edit", "MultiEdit", "NotebookEdit"];
const ACT_SILENT = ["TodoWrite", "ToolSearch", "BashOutput", "KillShell", "KillBash", "ExitPlanMode"];
/* 舊 runtime(chunk 沒有 kind)的退路:只看工具名,不從 summary 猜 Bash 在幹嘛 */
function actKindOf(c) {
  if (c.kind) return { kind: String(c.kind), obj: c.kind_obj ? String(c.kind_obj) : "", tab: c.kind_tab ? String(c.kind_tab) : "" };
  const tool = String(c.tool || ""), sum = String(c.summary || "");
  if (tool === "Read") return sum.indexOf("references/") === 0 ? { kind: "docs", obj: "" } : { kind: "file_read", obj: sum.split("/").pop() };
  if (tool === "Write" || tool === "Edit") return { kind: "file_write", obj: "" };
  if (tool === "Grep" || tool === "Glob") return { kind: "files", obj: "" };
  if (tool === "WebSearch") return { kind: "search", obj: "" };
  if (tool.indexOf("mcp__blave_browser__") === 0) return { kind: "web_read", obj: "" };
  if (tool === "Agent" || tool === "Task") return { kind: "delegate", obj: "" };   // TaskOutput 是等背景指令的輸出,不是委派:落到 unknown(「正在處理」)
  if (ACT_SILENT.includes(tool)) return { kind: "silent", obj: "" };
  return { kind: "unknown", obj: "" };
}
function actWant(st, now, needUser) {   // needUser:有頁在等用戶;"submit"／"action" = 知道等的是哪一種(browser.js brNeedWhat)
  if (st.brWait) return { kind: "br_wait", obj: "" };
  if (needUser) return { kind: "need_user" + (typeof needUser === "string" ? "_" + needUser : ""), obj: "" };
  let top = null;
  st.running.forEach((r) => { if (!top || r.seq > top.seq) top = r; });
  if (top) return { kind: top.kind, obj: top.kind === "unknown" ? "" : top.obj || "" };
  // 模型在生工具參數(tool_prep,還沒等到那個 tool):runtime 邊生邊分類(組報告的 heredoc → report、
  // Bash／Write／Edit 還沒命中 → code_prep);舊 runtime 的 prep 沒有 kind:寫檔的算「正在寫程式」,其他維持前一個字
  if (st.prep) {
    if (st.prep.kind && st.prep.kind !== "silent") return { kind: st.prep.kind, obj: st.prep.kind === "unknown" ? "" : st.prep.obj || "" };
    return ACT_WRITE_TOOLS.includes(st.prep.tool) ? { kind: "code_prep", obj: "" } : st.lastWant || { kind: "thinking", obj: "" };
  }
  if (st.textStart && now - st.textStart >= ACT_REPLY_MS && now - st.lastDelta <= ACT_REPLY_MS) return { kind: "reply", obj: "" };
  return { kind: "thinking", obj: "" };
}
/* done = 做完的步驟(展開的清單):動詞換完成式 step.<kind>(「讀」/ Read);沒有那個 key 就退回 act.*(「正在讀」) */
function actLabel(w, done) {
  if (w.kind === "br_wait") return t("tabs.brWait");
  const key = (done && STRINGS.en["step." + w.kind] ? "step." : "act.") + w.kind;
  return w.kind === "web_read_many" ? t(key + (String(w.obj) === "1" ? "_one" : ""), { n: w.obj || "" }) : t(key);
}
/* runtime 比外殼新、送來外殼不認得的 kind:當成 unknown(「正在處理」),而且不帶受詞(稽核 P2-7) */
const actKnown = (w) => (w.kind === "web_read_many" || w.kind === "br_wait" || STRINGS.en["act." + w.kind] ? w : { kind: "unknown", obj: "" });
/* 展開的步驟清單(即時與重開畫回)跟狀態列用同一套 kind → act.* 的字,不另做對照表;工具名(ToolSearch、mcp__…)是內部名稱,
   不上畫面(0.1.8 e2e #88)。受詞照舊是 runtime 給的 summary(檔名／搜尋字／網域),沒有才退到 kind 的受詞;
   silent → null = 這一步不列(狀態列也不顯示它);認不出的 → 「正在處理」。純函式,tests/check_shell_turn_status.js
   failed = 出錯的那一步:不留進行式(「正在抓資料」配紅色記號讀起來像還在跑),也不用完成式(英文過去式會被讀成做成了)——
   講「沒成功:抓資料」/ "Failed: fetching data"(step.fail 一個模板,中文接完成式、英文接進行式)。
   查說明文件、找檔案(agent 讀自己的文件與原始碼):受詞是指令內容(def fetch_…、grep references/…),不上畫面,只留動詞 */
const STEP_NO_OBJ = ["docs", "files", "web_read_many"];
function stepLabel(c, done, failed) {
  const k = actKindOf(c || {});
  if (k.kind === "silent") return null;
  // 有些動詞自己帶冒號接受詞(「搜尋：」/ "Searching:"):套進 step.fail 會變成兩個冒號連在一起,填之前拿掉結尾那一個
  const w = actKnown(k), low = (s) => s.charAt(0).toLowerCase() + s.slice(1), bare = (s) => s.replace(/\s*[:：]\s*$/, "");
  return { verb: failed ? t("step.fail", { did: bare(actLabel(w, true)), doing: bare(low(actLabel(w))) }) : actLabel(w, done),
    obj: STEP_NO_OBJ.includes(w.kind) ? "" : String((c && c.summary) || (w.kind === "unknown" ? "" : w.obj || actTabHost(k.tab)) || "") };
}
function actReset() { ACT.running.clear(); ACT.shown = null; ACT.shownAt = 0; ACT.textStart = 0; ACT.lastDelta = 0; ACT.prep = null; ACT.lastWant = null; ACT.brWait = false; clearTimeout(ACT.timer); }
function actToolPrep(c) { ACT.prep = { tool: String(c.tool || ""), kind: c.kind ? String(c.kind) : "", obj: c.kind_obj ? String(c.kind_obj) : "" }; ACT.textStart = 0; actApply(); }
function actTabHost(tab) {
  if (!tab || typeof BR === "undefined") return "";
  for (const x of BR.tabs.values()) if (x.alias === tab && x.url) return brReg(brHost(x.url));
  return "";
}
function actToolStart(c) {
  const k = actKindOf(c);
  ACT.prep = null;
  if (k.kind === "silent") return;
  ACT.textStart = 0;   // 一段文字接了工具 = 那段是旁白,不是回覆
  ACT.running.set(c.id || "_" + (++ACT.seq), { kind: k.kind, obj: k.obj || actTabHost(k.tab), seq: ++ACT.seq });
  actApply();
}
function actToolDone(c) { if (c.id && ACT.running.delete(c.id)) actApply(); }
function actApply(force) {
  if (!busy) return;
  const now = Date.now();
  const w = actKnown(actWant(ACT, now, typeof brNeedsUser === "function" && brNeedsUser() && (brNeedWhat() || true)));
  const key = w.kind + "|" + w.obj;
  if (ACT.shown === key) return;
  const wait = ACT_HOLD_MS - (now - ACT.shownAt);
  if (!force && ACT.shown && wait > 0) {   // 最短停留:到時再看一次(那時最新的那個)
    clearTimeout(ACT.timer); ACT.timer = setTimeout(tabBound(() => actApply()), wait); return;   // 捕這一條:到時可能載入的是別的分頁
  }
  ACT.shown = key; ACT.shownAt = now; if (w.kind !== "br_wait") ACT.lastWant = w;   // 舊 runtime 的 tool_prep 維持前一個字:不能把等完的那句帶回來
  busySet(actLabel(w), STEP_NO_OBJ.includes(w.kind) ? "" : w.obj, w.kind);   // 幾個網頁已經在 label 裡;查文件 / 找檔案不帶受詞
}

/* ── 階段清單(canon › 回合狀態列 9;spec-design-uplift-2026-10-08 F5)──
   連續同一階段的工具併成一列;讀取類(PHASE_NONE)不開新階段,時間算進當下那一階段。
   兩張表跟網頁 workspace.html 同一份(tests/check_web_desktop_parity.js 釘);runtime 會送的每個 kind 都要在其中一張、只在一張
   (tests/check_shell_turn_status.js 列舉)。live_tick 是自己的階段「跑策略」:下單設定裡的策略跑起來是實盤,不是回測 */
const PHASE_OF = {
  data: "data",
  strategy_write: "write",
  file_write: "write",
  code_prep: "write",
  check: "write",
  backtest: "backtest",
  live_tick: "run",
  scan: "scan",
  validate: "validate",
  search: "research",
  web_read: "research",
  web_read_many: "research",
  web_act: "research",
  delegate: "research",
  report: "report",
  order: "order",
  schedule: "schedule",
  cloud: "schedule",
  install: "schedule",
};
const PHASE_NONE = new Set([
  "docs", "files", "file_read", "strategy_read", "account", "status", "reply", "thinking",
  "unknown", "silent",
]);
// steps = [{kind, obj, start}](start 毫秒;重開畫回的收據沒有時間 → null)。
// 回 [{phase, kind, obj, start, end}];end 是下一階段第一步的開始,最後一列是 `end`
// (回合還在跑 = null)。回合開頭的讀取步不開列,等第一個會開階段的 kind
function phasesFrom(steps, end) {
  const rows = [];
  (steps || []).forEach(function (st) {
    const phase = st && PHASE_OF[st.kind];
    if (!phase) return;
    const obj = st.kind === "web_read_many" ? "" : st.obj || "";
    const last = rows[rows.length - 1];
    if (last && last.phase === phase) {
      if (obj) {
        last.obj = obj;
        last.kind = st.kind;
      }
      return;
    }
    if (last) last.end = typeof st.start === "number" ? st.start : null;
    rows.push({ phase: phase, kind: st.kind, obj: obj, start: typeof st.start === "number" ? st.start : null, end: null });
  });
  if (rows.length) rows[rows.length - 1].end = typeof end === "number" ? end : null;
  return rows;
}

/* 時長(canon › Copy › Numbers):<60 秒 47s;<60 分 4m 57s(秒補兩位);≥60 分 1h 02m。各語言同一寫法 */
function fmtDur(sec) {
  sec = Math.max(0, Math.floor(Number(sec) || 0));
  if (sec < 60) return sec + "s";
  if (sec < 3600) return Math.floor(sec / 60) + "m " + String(sec % 60).padStart(2, "0") + "s";
  return Math.floor(sec / 3600) + "h " + String(Math.floor(sec / 60) % 60).padStart(2, "0") + "m";
}
function busyElapsed() {
  if (!busy) return;
  busy.elapsed.textContent = fmtDur((Date.now() - busy.start) / 1000);
}
/* 狀態列只換字:label 進讀屏(只在字變了才更新,live region 才不會一直念),受詞 aria-hidden */
function busySet(label, obj, objKind) {
  if (!busy) return;
  if (busy.verb.textContent !== label) busy.verb.textContent = label;
  busy.obj.textContent = obj || ""; busy.obj.hidden = !obj;
  busy.obj.classList.toggle("mono", !!obj && objKind !== "search");   // 搜尋字是句子(無襯線),其餘受詞是網域／檔名／代號(mono)
  busy.el.hidden = false;
  busyPin(); scrollChat();
}
function busyStart() {
  if (busy) { actReset(); actApply(true); return; }
  const el = document.createElement("div");
  el.className = "think-indicator";
  // 送出到第一個字之間唯一的回饋,所以要讓輔助科技讀到;polite 不打斷回覆。
  // live region 只包狀態列那一行(spec-turn-phases-one-layer §6):展開區在外面,長出新階段、換當下動作都不會被念。
  // 包一層 div 而不是掛在 <button> 上(status 跟 button 是兩種 role);這層不設 position,熱區 ::before 照舊錨在 .think-indicator
  const live = document.createElement("div");
  live.className = "think-live";
  live.setAttribute("role", "status");
  live.setAttribute("aria-live", "polite");
  // 整輪只有這一顆 <button>(不在思考 ↔ 工具之間換節點,換了會 reflow)
  const head = document.createElement("button");
  head.type = "button";
  head.className = "think-head no-toggle";
  head.setAttribute("aria-expanded", "false");
  const ticks = document.createElement("span");
  ticks.className = "think-ticks"; ticks.setAttribute("aria-hidden", "true");
  const ticksIn = document.createElement("span");
  ticksIn.className = "think-ticks-in";
  ticks.appendChild(ticksIn);
  // 摘要 = label(讀屏念這個)+ 受詞(網域／搜尋字／策略名…,可截斷;aria-hidden)。秒數與 chevron 不讓位
  const sum = document.createElement("span"); sum.className = "think-sum";
  const verb = document.createElement("span");
  verb.className = "think-verb think-label";
  const obj = document.createElement("span");
  obj.className = "think-obj"; obj.hidden = true; obj.setAttribute("aria-hidden", "true");
  sum.append(verb, obj);
  const elapsed = document.createElement("span");
  // 每秒變的數字在 live region 裡會被逐秒念出來;狀態由動詞承載,秒數只給眼睛
  elapsed.className = "think-elapsed"; elapsed.setAttribute("aria-hidden", "true");
  const chev = document.createElement("span");
  chev.className = "think-chev cv7"; chev.setAttribute("aria-hidden", "true");
  head.append(ticks, sum, elapsed, chev);
  // 折疊面板:grid-rows 0fr↔1fr(動到真實高度,不用猜 max-height)
  const wrap = document.createElement("div");
  wrap.className = "think-reason-wrap";
  const fold = document.createElement("div");
  fold.className = "think-fold";
  const reason = document.createElement("div");
  reason.className = "think-reason";
  // 展開區只有一層:階段清單,後面接思考文字(spec-turn-phases-one-layer)。一顆 ⌄ 管全部,進行中也預設收著。換階段的播報只走 role=status 的 label
  const phases = document.createElement("ol");
  phases.className = "think-phases"; phases.hidden = true;
  fold.append(phases, reason);
  wrap.appendChild(fold);
  wrap.id = "think-fold-" + (++thinkFoldSeq); head.setAttribute("aria-controls", wrap.id);
  live.appendChild(head);
  el.append(live, wrap);
  head.addEventListener("click", () => {
    if (head.classList.contains("no-toggle")) return;
    const open = el.classList.toggle("is-open");
    head.setAttribute("aria-expanded", open ? "true" : "false");
  });
  chatEl().appendChild(el);
  busy = { el, live, head, ticksIn, verb, obj, elapsed, reason, stepRows: {}, recs: [], sides: new Set(),
           start: Date.now(), steps: 0, timer: null, phasesEl: phases, phaseSteps: [], phaseEnd: 0,
           sub: null, subRec: null, subPhase: -1, subAt: 0, subTimer: null };
  actReset(); actApply(true);
  busyElapsed(); busyTick();          // 第 0 秒:條子不會是空的
  busy.timer = setInterval(tabBound(() => { busyElapsed(); busyTick(); phasesSync(busy); actApply(); }), 1000);   // 進行中那一階段的累計時長同一個 timer 走
}
/* 階段清單:一個階段就畫(spec-turn-phases-one-layer §3:當下動作要有地方掛,⌄ 才點得出東西)。
   當下動作那一行(busy.sub)跟著進行中那一列走:換階段時 phasesPaint 重建了列,把同一個 <ul> 搬進新的最後一列,不新建 */
function phasesSync(b) {
  if (!b || !b.phasesEl) return [];
  const rows = phasesFrom(b.phaseSteps, b.phaseEnd || null);
  if (rows.length < 1) { b.phasesEl.hidden = true; return rows; }
  phasesPaint(b.phasesEl, rows, Date.now(), !b.phaseEnd);
  b.phasesEl.hidden = false;
  if (b === busy) busyHasFold();
  const last = b.phasesEl.children[b.phasesEl.children.length - 1];
  if (b.sub && last && b.sub.parentNode !== last) { last.appendChild(b.sub); fitSteps(b.sub); }
  return rows;
}
// 每一步落在第幾列階段(同 phasesFrom 的併列:跟上一列同一種不開新列、讀取類不開列);第一個會開階段的步驟之前是 -1。純函式
function phaseIdxOf(kinds) {
  let n = -1, last = null;
  return (kinds || []).map((k) => { const p = PHASE_OF[k]; if (p && p !== last) { n++; last = p; } return n; });
}
/* 即時與重開畫回共用;動詞掛 data-i18n 讓切語言的那一輪掃得到,受詞是 runtime 給的 kind_obj(textContent) */
// 進行中每秒都叫:列沒變就只改秒數(秒數 aria-hidden)。整份重建會讓當下動作那一行每秒被拔掉重掛
function phasesPaint(ol, rows, now, running) {
  const key = JSON.stringify([running, rows.map((r) => [r.phase, r.obj, r.start, r.end])]);
  if (ol.__phaseKey === key && ol.__phaseTimes) {
    const i = rows.length - 1, r = rows[i], tm = ol.__phaseTimes[i];
    if (tm && running && r.start !== null && r.end === null) tm.textContent = fmtDur((now - r.start) / 1000);
    return;
  }
  ol.__phaseKey = key; ol.__phaseTimes = [];
  ol.textContent = "";
  rows.forEach((r, i) => {
    const li = document.createElement("li");
    li.className = "think-phase" + (running && i === rows.length - 1 ? " is-run" : "");
    const mark = document.createElement("span"); mark.className = "think-step-mark";
    const verb = document.createElement("span"); verb.className = "think-phase-verb";
    const key = "phase." + r.phase; verb.dataset.i18n = key; verb.textContent = t(key);
    // 受詞欄一律放(空的也放):列是 grid(8px auto minmax(0,1fr) auto),少一格時長就會落進受詞那一欄。搜尋字是句子,其餘受詞 mono(同 busySet)
    const obj = document.createElement("span"); obj.className = "think-phase-obj" + (r.kind === "search" ? "" : " mono"); obj.textContent = r.obj || "";
    li.append(mark, verb, obj);
    let tm = null;
    if (r.start !== null) {
      const stop = r.end !== null ? r.end : running && i === rows.length - 1 ? now : null;
      if (stop !== null) { tm = document.createElement("span"); tm.className = "think-phase-time"; tm.setAttribute("aria-hidden", "true"); tm.textContent = fmtDur((stop - r.start) / 1000); li.appendChild(tm); }
    }
    ol.__phaseTimes.push(tm);
    ol.appendChild(li);
  });
}
// 可展開 = 至少一個階段,或有思考文字(spec-turn-phases-one-layer §3);只讀檔的短回合沒有東西可攤,不給 ⌄
function busyHasFoldOf(b) { if (b) b.head.classList.remove("no-toggle"), b.head.classList.add("has-reason"); }
function busyHasFold() { busyHasFoldOf(busy); }
/* 工具開跑:記一步(不畫逐步清單,spec-turn-phases-one-layer §4)。步驟留在記憶體,給當下動作與出錯時的最後 3 步用 */
function busyStep(c) {
  if (!busy) return;
  actToolStart(c);
  const lab = stepLabel(c);
  if (!lab) return;
  busy.steps += 1;
  { const k = actKindOf(c); busy.phaseSteps.push({ kind: k.kind, obj: k.obj || actTabHost(k.tab), start: Date.now() }); }   // 階段清單的原料:受詞只拿 kind_obj,不拿 summary(指令全文)
  const rec = { c, kind: busy.phaseSteps[busy.phaseSteps.length - 1].kind, error: false, ms: null, phase: -1 };
  rec.phase = phasesFrom(busy.phaseSteps, null).length - 1;
  busy.recs.push(rec);
  if (c.id) busy.stepRows[c.id] = rec;
  // 位置記號只在這一輪兩邊都做過事時才畫(.has-both,app.css):整輪都在同一邊,每列都掛同一個字只是佔寬度
  busy.sides.add(stepWhere(c)); busy.el.classList.toggle("has-both", busy.sides.size > 1);
  phasesSync(busy); subApply();
}
/* `done` 只是回頭補那一步的耗時 / 錯誤態,不是新步驟。 */
function busyStepDone(c) {
  actToolDone(c);
  const rec = busy && c.id && busy.stepRows[c.id];
  if (!rec) return;
  rec.error = !!c.error;
  rec.ms = Number(c.ms) || 0;
}
/* 當下動作(spec-turn-phases-one-layer §1):進行中那一階段底下一行,寫最晚開始的那次工具呼叫(進行式動詞＋受詞,同狀態列 act.*)。
   兩個工具之間留著上一步(間隔常只有幾十毫秒,清空會閃)。字至少停 ACT_HOLD_MS(同摘要 label),期間只留最新一個待換;
   換階段那一刻直接換成新階段的這一步、重新計時——新階段底下不顯示上一階段的步驟。換字不做動畫。
   自己一組狀態,不共用 ACT(兩者換字的觸發條件不同)。aria-hidden:摘要 label 已經用「正在＋動詞」播報過 */
function subApply() {
  const b = busy;
  if (!b) return;
  const rec = b.recs[b.recs.length - 1];
  if (!rec || rec.phase < 0 || b.subRec === rec) return;   // 還沒有階段:沒有列可掛
  const now = Date.now(), moved = rec.phase !== b.subPhase, wait = ACT_HOLD_MS - (now - b.subAt);
  clearTimeout(b.subTimer);
  if (!moved && b.subRec && wait > 0) { b.subTimer = setTimeout(tabBound(subApply), wait); return; }
  b.subRec = rec; b.subPhase = rec.phase; b.subAt = now;
  if (!b.sub) {
    b.sub = document.createElement("ul"); b.sub.className = "think-sub"; b.sub.setAttribute("aria-hidden", "true");
    b.sub.appendChild(document.createElement("li"));
  }
  subRow(b.sub.children[0], rec.c, stepLabel(rec.c));   // 進行式:這一行寫的是還在跑的步驟,英文過去式會說成做完了
  phasesSync(b); fitSteps(b.sub);
}
const fmtStepMs = (ms) => (ms > 0 ? (ms >= 1000 ? (ms / 1000).toFixed(1) + "s" : ms + "ms") : "");
/* 子列(當下動作、出錯的最後幾步共用):位置記號＋動詞＋受詞(＋耗時)。受詞全文放 data-full,fitSteps 依欄寬截頭保尾。
   位置記號照收據規則:這一輪兩邊都做過事(.has-both)才看得到。time === undefined = 不要耗時那一欄 */
function subRow(li, c, lab, time) {
  li.className = "think-sub-row"; li.textContent = "";
  const v = document.createElement("span"); v.className = "think-step-verb"; v.textContent = lab.verb;
  li.append(whereTag(stepWhere(c)), v);
  if (lab.obj) {
    const obj = document.createElement("span"); obj.className = "think-step-obj" + (actKindOf(c).kind === "search" ? "" : " mono");
    obj.dataset.full = lab.obj; obj.textContent = lab.obj; li.appendChild(obj);
  }
  if (time !== undefined) { const tm = document.createElement("span"); tm.className = "think-step-time"; tm.textContent = time; li.appendChild(tm); }
  return li;
}
/* 出錯／中斷的回合要列哪幾步(spec-turn-phases-one-layer §2)。recs = [{phase, error}](照開始順序),rows = 階段列數。
   掛在含最後一個出錯步驟的那一階段;沒有出錯的步驟(中斷、逾時、引擎掛掉)掛最後一階段。只取那一階段裡的步驟、最後 FAULT_TAIL 步,
   不跨回上一階段。第一個階段開之前的讀取步算進第一階段(它們沒有自己的列)。rows = 0 → row -1:最後幾步直接當清單本身。
   回 { row, idx(recs 的索引), err(那一階段有沒有出錯的步驟) }。純函式,tests/check_shell_turn_phases.js */
const FAULT_TAIL = 3;
function faultTail(recs, rows) {
  const norm = (p) => (rows > 0 ? Math.max(p, 0) : -1);
  let row = rows > 0 ? rows - 1 : -1;
  for (let i = recs.length - 1; i >= 0; i--) if (recs[i].error) { row = norm(recs[i].phase); break; }
  const idx = [];
  recs.forEach((r, i) => { if (norm(r.phase) === row) idx.push(i); });
  return { row, idx: idx.slice(-FAULT_TAIL), err: recs.some((r) => r.error && norm(r.phase) === row) };
}
/* 把最後幾步畫進階段清單(即時收尾與回放共用)。紅只上階段記號,子列的字不上紅(darkCard 上過不了 AA)。
   timed:即時回合才有耗時欄(被中斷、沒等到 done 的那一步留空);回放的步驟沒有耗時。不加 aria-hidden:這是定案的內容。回傳畫了沒 */
function faultPaint(ol, rows, recs, timed) {
  const tail = faultTail(recs, rows);
  if (!tail.idx.length) return false;
  const ul = document.createElement("ul"); ul.className = "think-sub" + (tail.row < 0 ? " is-top" : "");
  tail.idx.forEach((i, n) => {
    const r = recs[i];
    const li = subRow(document.createElement("li"), r.c, stepLabel(r.c, true, !!r.error), timed ? fmtStepMs(r.ms) : undefined);
    if (n === tail.idx.length - 1) li.classList.add("is-last");
    ul.appendChild(li);
  });
  if (tail.row < 0) ol.parentNode.insertBefore(ul, ol.nextSibling);
  else { const li = ol.children[tail.row]; li.appendChild(ul); if (tail.err) li.classList.add("is-err"); }
  fitSteps(ul);
  return true;
}
/* 受詞截頭保尾(spec-turn-phases-one-layer §1;照搬網頁 workspace.html fitStepObj):檔名才是識別,目錄前綴不是——從斜線起截,
   「…/top5/strategy.py」。自己截字串、不靠 direction:rtl(WebKit 上會靜默退化成砍尾巴)。字寬量一次(canvas,不進 DOM 不 reflow) */
let stepCharW = 0;
function stepCharWidth(el) {
  if (stepCharW) return stepCharW;
  const cv = document.createElement("canvas"), ctx = cv.getContext ? cv.getContext("2d") : null;
  if (!ctx || typeof getComputedStyle !== "function") return 0;
  const cs = getComputedStyle(el);
  ctx.font = cs.fontSize + " " + cs.fontFamily;
  stepCharW = ctx.measureText("0000000000").width / 10;
  return stepCharW;
}
function fitStepObj(obj, avail, charW) {
  const full = obj.dataset.full || "";
  const max = Math.floor(avail / charW);
  // 量不到寬度(還沒進 DOM / 整塊 display:none)→ 先放全文,之後 ResizeObserver 拿到真寬度再截一次
  if (max < 2 || full.length <= max) { obj.textContent = full; return; }
  let tail = full.slice(-(max - 1));
  const cut = tail.indexOf("/");   // 不露出半個目錄名,一律從斜線起算
  if (cut > 0) tail = tail.slice(cut);
  obj.textContent = "…" + tail;
}
// 讀一輪再寫一輪:每列都「量→改」會逐列觸發 reflow。只截 mono 的受詞(路徑、指令):字寬只有一個,量一次就對。
// 搜尋字是句子(12px 無襯線)不截頭,交給 CSS 從尾巴截——混著量會把字寬記錯,截過頭再被 CSS 補第二個「…」(稽核 2026-10-16 必修 1)
function fitSteps(root) {
  const scope = root || $("chat-scroll");
  const objs = scope && scope.querySelectorAll ? scope.querySelectorAll(".think-step-obj.mono") : [];
  if (!objs.length) return;
  const charW = stepCharWidth(objs[0]);
  if (!charW) return;
  const plan = [];
  objs.forEach((obj) => {
    const li = obj.parentNode, kids = li.children;
    const gap = parseFloat(getComputedStyle(li).columnGap) || 0;
    let avail = li.clientWidth, shown = 0;
    // 位置記號整輪同一邊時是 display:none(寬 0):不佔 gap
    for (let i = 0; i < kids.length; i++) { const w = kids[i] === obj ? 1 : kids[i].getBoundingClientRect().width; if (!w) continue; shown++; if (kids[i] !== obj) avail -= w; }
    avail -= gap * (shown - 1);
    plan.push([obj, avail]);
  });
  plan.forEach((p) => fitStepObj(p[0], p[1], charW));
}
// 聊天欄寬度會變(拖分隔線、收合側欄、視窗縮放):一個 observer 全收,下一個 frame 重截一次
if (typeof window !== "undefined" && typeof ResizeObserver === "function" && typeof document !== "undefined" && document.getElementById) {
  const box = document.getElementById("chat-scroll");
  let fitRaf = false;
  if (box) new ResizeObserver(() => { if (fitRaf) return; fitRaf = true; requestAnimationFrame(() => { fitRaf = false; fitSteps(); }); }).observe(box);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { stepCharW = 0; fitSteps(); });   // 字型晚到:第一次量到的是 fallback 的字寬
}
/* 思考文字累積在同一個 log,段與段之間空一行。 */
function busyReason(text) {
  if (!busy || !text) return;
  busy.reason.textContent += (busy.reason.textContent ? "\n\n" : "") + text;
  busy.reason.scrollTop = busy.reason.scrollHeight;
  busyHasFold(); busyHoldReason(busy);
}
function busyHide() {
  if (busy) busy.el.hidden = true;    // 回覆在串流了,字本身就是「還在跑」
}
// faulted = 出錯的回合(列最後 3 步並自己攤開);stopped = 用戶按了停止(列最後 3 步,但照舊收著:停止不是失敗)
function busyEnd(faulted, stopped) {
  if (!busy) return;
  const b = busy; busy = null;
  clearInterval(b.timer); clearTimeout(ACT.timer); clearTimeout(b.subTimer);
  if (b.sub) { b.sub.remove(); b.sub = null; }   // 當下動作:回合結束就收掉;中斷的回合由最後 3 步取代,兩者不並存
  b.phaseEnd = Date.now(); const rows = phasesSync(b);   // 最後一階段的時長凍結在收尾那一刻
  const tail = (faulted || stopped) && faultPaint(b.phasesEl, rows.length, b.recs, true);
  // 只讀、沒思考的回合不留(Wei 10-16);出錯的例外:錯誤通知要指得到「上面是已經執行的步驟」。停止的只讀回合照規則不留
  const hasFold = rows.length > 0 || (faulted && tail) || b.reason.textContent.trim() !== "";
  if (hasFold) {
    // 留下來:移到這一輪回覆的**上面**(思考在前、結論在後),動詞改成「思考過程」,
    // 秒數凍結在總耗時,tick 條收掉——那個凍結的秒數已經說了花多久。
    b.el.hidden = false;
    b.el.classList.add("is-done");
    b.live.removeAttribute("role"); b.live.removeAttribute("aria-live");
    b.verb.dataset.i18n = "turn.process"; b.verb.textContent = t("turn.process"); b.obj.textContent = ""; b.obj.hidden = true;   // 掛 data-i18n:切語言時跟收據那顆一起重畫(QA 0159 R4-7)
    b.elapsed.textContent = fmtDur((Date.now() - b.start) / 1000);
    b.elapsed.removeAttribute("aria-hidden");   // 結束了不再每秒跳:按鈕名稱才會是「思考過程 4m 12s」
    busyHasFoldOf(b);
    if (b.anchor && b.anchor.parentNode) b.anchor.parentNode.insertBefore(b.el, b.anchor);
    // 結束一律收起(回覆出來了,焦點在回覆);出錯的回合例外,收據自己攤開
    b.el.classList.remove("is-open"); b.head.setAttribute("aria-expanded", "false");
    if (faulted && (rows.length || tail)) busyOpenReceipts(b);
    return;
  }
  if (b.el.hidden || reducedMotion()) { b.el.remove(); return; }
  b.el.classList.add("is-fading");
  setTimeout(() => b.el.remove(), motionBaseMs() + 30);
}

/* 思考文字每一輪都先收著(Wei 0928 第 2b 點):那是模型自己的獨白,多半是英文,等的人要看的是步驟。
   有思考文字才在階段清單後面留一顆「顯示思考內容」,按了才出;一輪只掛一次,按過之後後面來的字直接看得到 */
function busyHoldReason(b) {
  if (b.held || !b.reason.textContent.trim()) return;
  b.held = true; b.el.classList.add("reason-held");
  const show = document.createElement("button");
  show.type = "button"; show.className = "btn-quiet hit44 think-reason-show"; show.textContent = t("turn.showReason");
  show.addEventListener("click", () => { b.el.classList.remove("reason-held"); show.remove(); b.reason.setAttribute("tabindex", "-1"); b.reason.focus(); });   // 鈕消失,焦點接到剛出來的字
  b.reason.before(show);
}
/* 出錯的回合(設計稽核 005 第 12 條,Wei 同意):階段清單與最後 3 步自己攤開——「做到哪」不該還要多按一下;思考文字照樣收著 */
function busyOpenReceipts(b) {
  b.el.classList.add("is-open"); b.head.setAttribute("aria-expanded", "true");
  busyHoldReason(b);
}
/* 停止(照雲端工作頁 csSyncComposer / interruptTurn):回合進行中送出鈕換成停止鈕(同一顆中性鈕、箭頭換方塊);
   按下 = 請主行程寫停止旗標,鈕轉「停止中」(變淡、仍可按)等 turn-end,**不先樂觀地切回送出**。
   停下來之後用戶那句放回輸入框(雲端「取消排隊」的做法:接在用戶已打的字前面,不覆寫)——只放回用戶自己打的
   (sendDraft 帶 typed;答案鈕、澄清表單主鈕也帶);策略庫、新增策略、報告、掃描、轉出這些畫面代組的句子不放回(送上雲端／拉回不經對話)。 */
let turnStopping = false, turnStopped = false, engineWait = false, lastUserTyped = false;
// 等引擎時按停止:engineAbort 收掉這一句(不送、放回輸入框);engineSeq 讓還在等的那一份 submitMessage 回來時知道自己已經被收掉了
let engineAbort = null, engineSeq = 0, turnStopSeq = 0;   // turnStopSeq:停止鈕按過幾次(全 app),澄清表單拿它分辨送不出去是不是用戶自己停的(renderer/form.js)
let lastUserFind = null;   // 同 lastUserNote:〔找靈感〕勾的渠道與市場(主行程對白名單)
let lastUserNote = null;   // 上一句帶的外殼指示(代號);重送同一句時沿用
/* 輸入框上方那一行:這條還在回覆,Enter 沒有送出(送出鍵就是停止,不另加連結)。回合結束(sendBtnSync 看到 running 是 false)就收 */
function taWaitShow(on) {
  const p = $("ta-wait");
  if (on) { p.dataset.i18n = "ws.waitTurn"; p.textContent = t("ws.waitTurn"); }
  else if (p.textContent && !(p.dataset.i18n === "kf.cloudGated" && p._tab === CS.cur && envCloudGated())) { delete p.dataset.i18n; p.textContent = ""; }
}
/* 卡上的鈕要送去雲端主機、那台現在不能接指令:同一行講一句(spec desktop-turn-failed §4.3)。那台能接了、換了分頁(taWaitShow)、這條送出下一句(submitMessage)才收 */
function cloudGateTell() { const p = $("ta-wait"); p.dataset.i18n = "kf.cloudGated"; p.textContent = t("kf.cloudGated"); p._tab = CS.cur; }
function cloudGateClear() { const p = $("ta-wait"); if (p.dataset.i18n === "kf.cloudGated") { delete p.dataset.i18n; p.textContent = ""; } }
function sendBtnSync() {
  if (tabBg()) { CS.dirtyUi = true; return; }   // 送出鈕是眼前分頁的:背景那條換回時重畫
  const b = $("btn-send");
  /* 雲端視角沒開好(輸入框停用)時不出本機回合的停止鈕:用戶看不出停的是哪一邊;送出鈕跟輸入框一起真 disabled(QA 0159 #7、0158 P2-5)。
     回合照跑,切回這台電腦就看得到、停得了 */
  const gated = !!$("ta").disabled, stop = running && !gated;
  b.classList.toggle("is-stop", stop);
  b.classList.toggle("is-stopping", stop && turnStopping);
  // 排隊中的停止 = 取消排隊(同 web sendBtnSync):句子撤回、放回輸入框;排隊行本身不放鈕
  const queued = stop && !!(CS.loaded && CS.loaded.queued);
  b.dataset.i18nAria = queued ? "tabs.queueCancel" : stop ? "ws.stop" : "ws.send";
  b.setAttribute("aria-label", t(b.dataset.i18nAria));
  if (queued) b.title = t("tabs.queueCancelTitle"); else b.removeAttribute("title");
  b.disabled = gated;
  if (!running) taWaitShow(false);
}
async function stopTurn() {
  if (!running || turnStopping) return;
  turnStopSeq++;
  // 還在等引擎裝好(還沒有回合可停):這一句不送、馬上放回輸入框;安裝照跑,進度卡跟著安裝走,不在這裡收
  if (engineWait && engineAbort) { const abort = engineAbort; engineSeq++; engineWait = false; engineAbort = null; trackFeature("chat_stop"); abort(); return; }
  const T = CS.loaded;
  turnStopping = true; turnStopped = true; sendBtnSync();
  if (!(T && T.queued)) trackFeature("chat_stop");   // 排隊中按 = 取消排隊:queue_cancel 由主行程 turnDequeue 記(只記一次)
  let ok = false;
  try { ok = await window.blave.stopTurn(sessionId); } catch (_) { ok = false; }
  withTab(T, () => { if (!ok && !engineWait && running) { turnStopping = false; turnStopped = false; sendBtnSync(); } });   // 沒送到:讓用戶再按一次
}
function stopRestore(text, attachments) {   // attachments:那一句帶的整份清單,跟句子一起放回 chip(chip 空著才放:用戶之後另外掛的不蓋)
  const has = !!(attachments && attachments.length);
  if (tabBg()) {   // 背景分頁:輸入框是眼前那條的,放回那個分頁自己收著的草稿,切回去才出現
    const C = CS.loaded.composer;
    if (has && !C.files.length) C.files = attachments;
    if (text) C.text = C.text.trim() ? text + "\n" + C.text : text;
    return;
  }
  if (has && !attachedFiles.length) setAttachments(attachments);
  if (!text && !has) return;
  const ta = $("ta");
  if (text) { ta.value = ta.value.trim() ? text + "\n" + ta.value : text; if (typeof envImeReset === "function") envImeReset(ta); taImeReset(); }
  autosize(); ta.focus();
}
const bootSendParked = () => typeof CS !== "undefined" && CS.bootSend === true;
/* 畫面把整句放進輸入框(建議填入、表單只填、各頁〔請 agent 查〕…)之後記下整框的字;送出時原樣沒改 = 那一句的 chat_sent 記 button,
   改過或自己打的記 input(比對同 suggest.js sugSettle 的 msg === filled.trim())。
   before = 接在框裡原本的字後面的那幾處,寫入前的整框:框是空的或正是上次預填的原樣才記,裡面有用戶的字就清掉記號(整句都算 input) */
let taPrefill = null;
function taMarkPrefill(before) { taPrefill = before === undefined || !before.trim() || before === taPrefill ? $("ta").value : null; }
// src:送出鈕與 Enter 是 input;建議托盤點了直接送(suggest.js sugSend)是 button
async function sendDraft(src) {
  if (typeof envInputGate === "function" && envInputGate()) return;
  // 前一句還停在 CS.boot 等分頁接回(還沒設 running):同回合中按 Enter,字留在輸入框。不然接回後這句在 submitMessage 撞 running、無聲不見
  if (bootSendParked() && ($("ta").value.trim() || attachedFiles.length)) { busySendTell(); return; }
  const msg = $("ta").value.trim();
  const attachments = attachedFiles;   // 純附件(沒打字)也可以送,同雲端
  if ((!msg && !attachments.length) || running) return;
  if (typeof sugSnap === "function") sugSnap(msg); if (typeof formSnap === "function") formSnap(msg); if (typeof ansSnap === "function") ansSnap(msg);   // 清空之前先記這句用沒用建議、澄清表單、答案鈕(renderer/suggest.js、form.js、answers.js;跑起來才結算)
  $("ta").value = ""; autosize();
  // chip 由 submitMessage 在送出去的那一刻清(安裝失敗後按「重試」送出的也走那裡);沒送出去的路(busy / 版本閘 / 引擎起不來)把句子還原到輸入框、檔也留著,不靜默消失
  const pre = taPrefill; taPrefill = null;
  await submitMessage(msg, { typed: true, attachments, src: src === "input" && pre !== null && msg === pre.trim() ? "button" : src });
}
/* 每輪狀態歸零。畫面送出的(submitMessage)與畫面外開跑的(手機那一輪,chattabs.js 的 started)都要經過:
   漏了的話 liveBubble 還指著上一輪的回覆泡泡——下一輪一碰工具就把它拔掉,沒碰工具就把新回覆接進那顆舊泡泡(0.1.42 手機實測) */
function turnFresh(bubble) {
  liveBubble = null; faultShown = false; turnLimit = false; turnChanged = false; pendingErr = []; turnAiBubbles = []; turnFaultEl = null;
  turnModel = MP.model; turnGotReply = false; turnErrored = false; turnFaulted = false; turnCap = false; turnCards = []; turnDataCode = null; turnBubble = bubble; turnHadTool = false;
  turnDone = false; turnRaw = ""; turnReason = null; turnDetail = ""; turnTimeUp = false; turnAsk = false; turnOwn = null; turnEnv = "local"; turnFromKf = null; turnRec = recNew(); turnSeen = true;
  if (!bubble && typeof ansSettle === "function") ansSettle(null);   // 畫面外開跑的一輪(手機、別的裝置):答案鈕收掉(renderer/answers.js)
  if (!bubble && typeof formDrop === "function") formDrop();   // 同上,澄清表單收掉、卡內自打的字搬進輸入框(renderer/form.js)
}
/* 真的送出一句話。回傳這一輪有沒有跑起來(「再送一次」要知道)。不碰輸入框的字;這一句帶的檔送出去了就把 chip 清掉。
   opts.handoff:目前沒有呼叫點帶(送上雲端／拉回 0.1.47 起改走直接指令,handoff.js 不經這裡);帶了這一輪就算動到雲端主機、失敗卡不給重送。
   opts.src:這句從哪送出,只給 chat_sent 埋點(值見 shell/telemetry.js FEATURE_EXTRA;沒帶記 other,tests/check_shell_telemetry.js 掃每個送出點都帶) */
async function submitMessage(msg, opts) {
  rsArm();   // 每個送出入口都經過這裡:回覆音的 AudioContext 先建好
  if (typeof upBootCancel === "function") upBootCancel();   // 剛開 app 那一則更新提示:送訊息就取消
  // 剛進工作頁、tabsRestore 還在讀分頁記憶:等它接回再送,這句才落在接回的那條分頁(沒有 CS.loaded 會在 tabsTrackParallel 炸成「引擎準備失敗」)。
  // csSendAway 的呼叫端裡會同步讀 CS.away 的(策略庫、報告、掃描、雲端更新)在分頁接回前沒有畫面可按,這裡不替它們回填
  if (typeof CS !== "undefined" && CS.boot && !CS.loaded && !CS_BOOTED) { CS.bootSend = true; return CS.boot.then(() => { CS.bootSend = false; return submitMessage(msg, opts); }); }
  // 重送、建議句等不經輸入框的入口同一道擋;呼叫端指定 viewing 的(更新雲端)自己知道要去哪
  if (!(opts && opts.viewing) && typeof envInputGate === "function" && envInputGate()) return false;
  // opts.attachments:這一句帶的清單 [{ file, name, from }](sendDraft,以及重送 / 安裝失敗後重試帶的同一份)。
  // 「再送一次」連檔一起重送(resendRec)——跟雲端不同:雲端的重送鈕出現時檔已經落在機器上,這裡 started 回來時主行程還沒落地,
  // 失敗的那一輪(Codex 不見、金鑰不見、形狀不對)可能根本沒存到檔;只重送句子的話檔就無聲不見,純附件那句更是無從重送
  const attachments = opts && Array.isArray(opts.attachments) ? opts.attachments : [];
  if ((!msg && !attachments.length) || running) return false;
  if (typeof sugCollapse === "function") sugCollapse();   // 任何入口送出,上一句建議都作廢(renderer/suggest.js)
  cloudGateClear();
  if (typeof introMarkSent === "function") introMarkSent();   // 這次開著送出過:第一次對話 modal 不再彈(renderer/intro.js)
  // 操作對象在送出當下定案:之後切視角不改這一輪。opts.viewing = 呼叫端指定(更新雲端那一句永遠帶 env:cloud)。先記 turnViewCloud,下面開跑那次重畫才讀得到
  const viewing = opts && opts.viewing && typeof opts.viewing === "object" ? opts.viewing : chatViewing();
  turnViewCloud = !!(viewing && viewing.env === "cloud") || !!(opts && opts.handoff);   // 送上雲端／拉回從本機視角送,一開跑就動那台
  UPD.turnCloud = false; turnSeq++;   // 這一回合碰過雲端沒有,從零開始記(tool chunk 的 where);回合序號 +1(參數掃描的「已送出」只認這一輪)
  running = true; turnSeqMine = turnSeq; turnUiSync(); csLock(true);   // 回合在跑:更新入口是鎖(更新會重開 app)
  chatStick = true;   // 送出新訊息:往上捲著也恢復跟著捲
  // 泡泡留住節點:沒送出去的路(busy / 版本閘 / 暖機中停止 / 引擎起不來)要收回泡泡+還原到輸入框,
  // 不然那句話看起來送了兩次——留著的 ghost 泡泡跟之後真的送出的那則長一模一樣(Wei 實測截圖)
  // opts.note:外殼給這一輪的指示(代號,例「新增報告」的 report_once);不進泡泡、不進訊息本文。重送同一句沿用那一輪存的,不從本文推回來
  lastUserFind = opts && opts.find ? opts.find : msg === lastUserText ? lastUserFind : null;
  lastUserNote = opts && typeof opts.note === "string" ? opts.note : msg === lastUserText ? lastUserNote : null;
  if (!(opts && opts.bubble) && typeof engDropHeld === "function") engDropHeld();   // 安裝失敗時留著等重試的那句:換送別句就不會再送了
  const bubble = opts && opts.bubble && opts.bubble.isConnected ? opts.bubble : addMsg("you", msg, attachments.map(attachSent)); lastUserTyped = (opts && opts.typed === true) || (msg === lastUserText && lastUserTyped); lastUserText = msg;   // 重送同一句沿用原句的來源
  lastUserAttachments = attachments;
  // 自動組的固定句(轉出/範例)不塞回輸入框,跟暖機停止同一條規矩。這一句帶的檔放不回 chip(重送時用戶已另外掛了別的檔)→ 泡泡不收,
  // 不然那個檔連同純附件那一句無聲消失(同 turn-end 的 attBack)
  // opts.held:句子還留在送出它的卡上(澄清表單),不再塞回輸入框
  const unsend = () => { if (!attachments.length || !attachedFiles.length || attachedFiles === attachments) bubble.remove(); if (lastUserTyped && !(opts && opts.held)) stopRestore(msg, attachments); };
  if (typeof engAfter === "function") engAfter(bubble);   // 安裝中送出:進度卡移到這句底下
  if (typeof rptTurnStart === "function") rptTurnStart(viewing);   // 這一輪寫出的報告,回合結束出結果卡(reports.js)
  if (typeof resTurnStart === "function") resTurnStart(viewing, !!(opts && opts.noBacktest === true));   // 這一輪動過的策略:回合開始的快照(results.js)
  if (typeof verBusy === "function") verBusy();   // 開跑那次重畫時這一輪的紀錄還沒建:還原鎖照看著的那支再判一次
  if (!csTitle) { csTitle = msg || attachShown(attachments[0].name); csRenderHead(); csRemember(); if (CS.loaded) CS.loaded.title = csTitle; tabsSave(); tabsPaint(); }   // 分頁記憶:送出第一句就記(馬上結束 app 重開也還在)   // 純附件開頭的對話:清單上用檔名當標題(純文字,不放圖示)
  liveBubble = null; faultShown = false; turnLimit = false; turnChanged = false; pendingErr = []; turnAiBubbles = []; turnFaultEl = null;
  const unlock = () => { if (typeof sugUnsend === "function") sugUnsend(); running = false; turnStopping = false; turnUiSync(); if (typeof formUnsend === "function") formUnsend(); if (typeof ansUnsend === "function") ansUnsend(); };
  // 送出那一刻的分頁:下面每一個 await 之後都換回它再動(用戶可能在等引擎、讀附件、等主行程回覆的時候切到別的分頁)
  const T = CS.loaded, inT = (fn) => withTab(T, fn);
  const fail = (e) => inT(() => {
    busyEnd();
    // 失敗卡而不是灰字:灰字排在「正在準備引擎…」下面,看起來像那一行還在跑(0.0.6 Intel 實測)
    faultCard().set(sysLz(() => ({ text: t("turn.engineFailed", { msg: (e && e.message) || e }) })));
    unsend(); unlock(); return false;
  });
  try {
    // 引擎還沒裝好時由安裝進度卡交代(engine.js),指示器不在這段亮——那段還沒開始思考,掛「思考中 58s」是假的
    engineWait = true;
    const mine = ++engineSeq;
    engineAbort = () => { unlock(); unsend(); };
    let engErr = null;
    try { await window.blave.ensureEngine(); } catch (e) { engErr = e; }
    const step1 = inT(() => {
      if (mine === engineSeq) { engineWait = false; engineAbort = null; }
      if (mine !== engineSeq) return "gone";   // 等的時候按了停止:stopTurn 已經收掉這一句
      return engErr ? "err" : "ok";
    });
    if (step1 === "gone") return false;
    if (step1 === "err") {
      // 失敗畫在安裝卡上(原因、錯誤訊息、重試鈕):泡泡留著,重試裝好就送出這一句。卡上沒畫(只修 venv 連結那種)才用失敗卡
      const es = await window.blave.engineState().catch(() => null);
      return inT(() => {
        if (es && typeof engOnState === "function") engOnState(es);
        if (es && es.phase === "fail" && es.show && typeof engHold === "function") { engHold(msg, opts, bubble); unlock(); return false; }
        faultCard().set(sysLz(() => ({ text: t("turn.engineFailed", { msg: (engErr && engErr.message) || engErr }) })));
        unsend(); unlock(); return false;
      });
    }
    const step2 = inT(() => {
      // 暖機期間按了停止:主行程還沒有回合可停,在這裡收掉,不送出
      if (turnStopped) { turnStopped = false; unlock(); unsend(); return false; }
      // 沒有型錄(選擇器沒畫)時 model / effort 都是 null,runTurn 就不帶旗標
      turnFresh(bubble);
      turnRec = { ...recNew(), mine: true, text: msg, attachments, note: lastUserNote, find: lastUserFind, typed: lastUserTyped, viewing, handoff: !!(opts && opts.handoff), firstChange: (opts && opts.firstChange) || null };
      turnEnv = viewing && viewing.env === "cloud" ? "cloud" : "local";
      turnFromKf = (opts && opts.fromKf) || null;
      // 主行程那邊這條對話有一輪還在跑、而這個分頁沒看到它開跑(重開視窗後建回來的分頁,畫面以為是閒的):這一句會被回 busy,
      // 原本那一輪結束時不能因為這次送出就被當成從頭看到
      if (CS.main && CS.main.get(sessionId)) turnSeen = false;
      return true;
    });
    if (!step2) return false;
    // 附件:送出那一刻才讀位元組(同雲端 readAttachment);選了之後檔被移走 / 刪掉會讀失敗——講一行、chip 留著,不靜默消失
    // 多檔:任何一個讀不到整句不送、所有 chip 留著
    let att;
    if (attachments.length) {
      try { att = await Promise.all(attachments.map(async (a) => ({ name: a.name, mime: a.file.type || "application/octet-stream", data: await readAttachment(a.file) }))); }
      catch (_) { return inT(() => { addMsg("sys", t("ws.attachReadFail")).dataset.i18n = "ws.attachReadFail"; unsend(); unlock(); return false; }); }
    }
    const payload = inT(() => ({ sessionId, suggestMode: typeof sugMode === "function" ? sugMode() : "normal", message: msg, handoff: opts && opts.handoff, note: lastUserNote, find: lastUserFind, model: MP.model, effort: mpEffort(), viewing, attachments: att, ...(opts && opts.firstChange ? { firstChange: opts.firstChange } : {}) }));
    if (typeof tabsTrackParallel === "function") tabsTrackParallel(T);
    const r = await window.blave.sendMessage(payload);
    return inT(() => {
      // main.js 的回覆:started / queued(對著雲端主機、那台的名額滿了)/ busy,以及最低版本閘擋下的 blocked(沒有 spawn、沒有花 AI)
      if ((r.started || r.queued) && typeof formSettle === "function") formSettle(msg);   // 澄清表單:真的送出去才整張收掉,送不出去留著(renderer/form.js)
      if ((r.started || r.queued) && typeof ansSettle === "function") ansSettle(msg);   // 答案鈕:同上,任何入口送出都收掉(renderer/answers.js)
      if ((r.started || r.queued) && typeof frSent === "function") frSent(opts && opts.firstChange);   // 首開卡:別的一句送出去了,卡上的鈕收掉(renderer/firstrun.js)
      if ((r.started || r.queued) && typeof sugSettle === "function") sugSettle(msg);   // 用了建議 / 沒用建議,回合真的送出去才算(renderer/suggest.js)
      // 送出去了才清 chip(還掛著同一個檔才清:送出途中換掛的不動)。放在這裡不放 sendDraft:安裝失敗後按「重試」送出的那句不經 sendDraft,chip 留著的話下一句會再帶一次同一個檔
      if ((r.started || r.queued) && attachments.length) { if (T === CS.cur && attachedFiles === attachments) setAttachments([]); else if (T.composer.files === attachments) T.composer.files = []; }
      if (r.started || r.queued) { trackFeature("chat_sent", { src: opts && typeof opts.src === "string" ? opts.src : "other" }); for (const k of attachKinds(attachments)) trackFeature(ATTACH_FEATURE[k]); if (attachments.length > 1) trackFeature("attach_multi"); if (attachments.some((a) => a.file.drawing)) trackFeature("tv_draw_sent", { src: "paste" }); }
      if (r.started) { busyStart(); return true; }
      if (r.queued) { tabsQueued(T, true); return true; }   // 排隊行＋〔取消排隊〕;輪到時主行程送 started 才亮指示器
      turnSeen = false;   // 這一句沒開跑(busy = 主行程說這條還有一輪在跑):那一輪這個畫面沒有從頭看到
      if (r.blocked === "UPDATE_REQUIRED") {
        // 不是「上一輪還在跑」:這個版本被停用了,要更新才能繼續。鈕帶去 設定 › 一般 最下面的「關於」(那裡有更新鈕)
        faultCard().set(sysLz(() => ({ text: t("minv.chat"), label: t("minv.btn"), out: true, on: () => setOpen().then(() => { setCat("display"); $("set-up-btn").hidden ? null : $("set-up-btn").focus(); }) })));
        unsend(); unlock(); return false;
      }
      unsend(); addMsg("sys", t("turn.busy")).dataset.i18n = "turn.busy"; unlock(); return false;
    });
  } catch (e) {
    return fail(e);
  }
}

/* ── A′ 的標示:哪一邊(spec-desktop-local-and-cloud §6)────────
   .wtag = 「這台電腦」/「雲端主機」小標,純標示、不可點;掛 data-i18n,換語言時 applyStatic 會重填。 */
function whereTag(env) {
  const s = document.createElement("span"); s.className = "wtag " + (env === "cloud" ? "cloud" : "local");
  s.dataset.i18n = env === "cloud" ? "chat.tgt.cloud" : "env.local"; s.textContent = t(s.dataset.i18n);
  return s;
}
/* 工具動作做在哪(④,事實):只看結構化的訊號。runtime 若在 tool chunk 帶了 `where`("cloud" | "local")就照它——Bash 經 ssh / scp
   做在雲端只有 runtime 看得出來(它手上有完整指令;summary 優先回路徑 token,`ssh host python lib/runner.py` 的 summary 是
   `lib/runner.py`,在這裡比對會標錯邊)。沒帶時只認工具**名稱**:`blave` MCP 的(mcp__blave__*)= 雲端,其餘一律這台電腦。
   不比對 summary 裡的字。純函式,tests/check_shell_envsw.js 從原文切出來跑。 */
function stepWhere(c) {
  if (c && (c.where === "cloud" || c.where === "local")) return c.where;
  const tool = c && typeof c.tool === "string" ? c.tool : "";
  return tool.indexOf("mcp__blave__") === 0 ? "cloud" : "local";
}
/* 切視角時的系統行(③):只在對話有內容時插;切到哪一邊都插一條當前方向的;連續切(上一條仍是最後一則)只留最新一條。
   只在記憶體(逐字稿是 runtime 存的,這一行不進 session.db):重開 app / 換對話就沒了。
   回合進行中切視角:先記著(swHeld),回合結束、回覆與卡都掛好之後才插(chatSwitchFlush)——當場插會落在同一輪的瀏覽卡與回覆中間,
   而那一行講的「之後的指示」本來就是下一輪的事。切出去又切回來 = 沒換,不插 */
let swLine = null, swHeld = null;
function chatSwitched(from, to) {
  if (swHeld) { from = swHeld.from; swHeld = null; }
  if (running === true) { swHeld = { from, to }; return; }
  if (from === to) return;
  const box = chatEl();
  if (swLine) {   // 舊行後面還沒有對話泡泡就換掉(忙碌列、建議列不算),來回切不累加
    let said = false;
    for (let n = swLine.nextElementSibling; n; n = n.nextElementSibling) if (n.classList.contains("msg")) { said = true; break; }
    if (swLine.parentNode === box && !said) swLine.remove();
    swLine = null;
  }
  if (!box.children.length || envCloudGated()) return;   // 雲端沒開好:兩個方向都不講(「之後的指示會在雲端執行」是假話,切回來也沒有換過)
  const el = document.createElement("div"); el.className = "sysline";
  el.dataset.i18n = to === "cloud" ? "chat.sw.cloud" : "chat.sw.local"; el.textContent = t(el.dataset.i18n);
  box.appendChild(el); busyPin(); scrollChat();
  swLine = el;
}

function chatSwitchFlush() { if (swHeld) chatSwitched(swHeld.from, swHeld.to); }

// 引擎把上游的錯誤原封不動當成回覆文字吐出來(實測:一次一整塊,不是逐字串流),
// 長這樣:`Failed to authenticate. API Error: 403 …`。401/403 = 這台電腦的授權沒了、
// 402 = 沒額度,兩種都不是重講一次就會好的事,要給出口而不是給英文。
// 402 已經是幾秒內失敗;401 會被 Claude Code CLI 重試兩分鐘以上,所以 api 那邊把
// 帳號 token 失效改回 403(見 proxy.py `_unauthorized`),401 留給機器那條。
/* 選的 model 這個帳號用不了(訂閱方案沒有、或名字不存在)。實測字串(把 --model 設成
   不存在的名字跑一輪):
     There's an issue with the selected model (X). It may not exist or you may not have access to it.
   「名字不存在」與「帳號沒有權限」是**同一句**:#68121 的用戶沒有 Fable 的權限,API 回
   404 not_found_error「Claude Fable 5 is not available…」,CLI 顯示的就是上面這句;
   #52569 的 Pro 用戶權限沒被認到,每個 model 都是這句。所以一個 regex 兩種都接得到。
   三秒內就失敗,不像 401 會轉圈。我們沒辦法事先知道哪個帳號有哪些 model——Claude 沒有
   可查的型錄,逐個試又會燒用戶的額度——所以做法是:讓它快速失敗、講人話、把選擇換回
   預設(下一句就能用),並在面板上把那個 model 標起來,免得再踩一次。 */
const NO_MODEL_RE = /^There's an issue with the selected model \(([^)]+)\)/;

/* 引擎的用量上限:用戶自己那份訂閱的額度用完了,不是我們的錯、也不是「做到一半斷掉」。
   一列 = 一種引擎訊息:re 錨在開頭(agent 的回覆裡提到 limit 不算),第 1 組是重置時間、第 2 組是引擎標的時區。
   實測字串(2026-09-28 13:38,Claude Code,five_hour):
     You've hit your session limit · resets 1:50pm (Asia/Taipei)
   Codex 的字出自 0.166.0 protocol/src/error.rs(沒打過真的上限):中間會夾升級或加購的說明,句尾是「try again later.」或「try again at …」,後面還可能接一句促銷。
   Codex 那句走 error chunk 的 detail(turnEventIn),不走回覆文字。認不出來的照舊走通用句。limitMatch / limitWhen / limitSwallow 是純函式,
   tests/check_shell_limit_fault.js 從原文切出來跑。 */
const LIMIT_RULES = [
  { engine: "claude", re: /^You[’']ve hit your (?:[a-z0-9-]+ ){0,3}limit\b[^\n]*?\bresets\s+([^()\n]+?)\s*(?:\(([^()\n]+)\))?\s*$/i },
  { engine: "codex", re: /^You[’']ve hit your usage limit\b[^\n]*?\btry again (?:later|at ([^\n]+?))\.(?=\s|$)/i },
];
function limitMatch(text, engine) {
  for (const r of LIMIT_RULES) {
    const m = r.engine === engine ? r.re.exec(String(text || "").trim()) : null;
    if (m) return { when: m[1] || "", zone: m[2] || "" };
  }
  return null;
}
/* 引擎給的重置時間(「1:50pm」「Oct 3, 9am」,引擎標的時區;Codex 跨日是「Dec 31st, 2026 3:04 PM」,沒標時區 = 這台電腦的)→ 用戶時區的寫法:24 小時制「13:50」,不是今天就帶日期「09/29 13:50」
   (canon 的時間寫法 MM/DD HH:mm,各語言同一套,所以 lang 不影響結果)。讀不懂、時區不認得 → ""(那一句就不寫時間,不猜)。
   userZone 不給 = 這台電腦的時區 */
const LIMIT_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
function limitWhen(when, zone, now, lang, userZone) {
  const m = /^(?:([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?(?:,|\s+at)?\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)$/i.exec(String(when || "").trim());
  if (!m) return "";
  const mon = m[1] ? LIMIT_MONTHS.indexOf(m[1].slice(0, 3).toLowerCase()) : -1;
  const hh = (Number(m[4]) % 12) + (/pm/i.test(m[6]) ? 12 : 0), mm = Number(m[5] || 0);
  if ((m[1] && mon < 0) || Number(m[4]) < 1 || Number(m[4]) > 12 || mm > 59) return "";
  try {
    const wall = (ms, tz) => { const p = {}; new Intl.DateTimeFormat("en-US", { timeZone: tz || undefined, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" })
      .formatToParts(new Date(ms)).forEach((x) => { p[x.type] = Number(x.value); }); return p; };
    const n = wall(now, zone);
    let y = m[3] ? Number(m[3]) : n.year, mo = mon >= 0 ? mon : n.month - 1, d = mon >= 0 ? Number(m[2]) : n.day;
    const at = (yy, mo2, dd) => { let ms = Date.UTC(yy, mo2, dd, hh, mm); for (let i = 0; i < 2; i++) { const w = wall(ms, zone); ms -= Date.UTC(w.year, w.month - 1, w.day, w.hour, w.minute) - Date.UTC(yy, mo2, dd, hh, mm); } return ms; };
    let ms = at(y, mo, d);
    if (ms <= now && m[3]) return "";   // 寫明年份又已經過了:不猜
    if (ms <= now) ms = mon >= 0 ? at(y + 1, mo, d) : at(y, mo, d + 1);   // 只給時刻:過了就是明天;給了月日:過了就是明年
    const a = wall(now, userZone), b = wall(ms, userZone), sameDay = a.year === b.year && a.month === b.month && a.day === b.day;
    const p2 = (n) => String(n).padStart(2, "0"), time = p2(b.hour) + ":" + p2(b.minute);
    return sameDay ? time : p2(b.month) + "/" + p2(b.day) + " " + time;
  } catch (_) { return ""; }
}
/* 上限卡畫過之後,引擎緊接著的那句通用錯誤要不要吞:沒跑起來的兩種一律吞;「中途斷了」只在這一輪沒有做過會改東西的步驟時吞
   (有的話那一句是事實,照出)。只讀的步驟 = 下面這張表,表外的(含認不出來的)都當成會改東西 */
const LIMIT_READONLY = ["silent", "search", "web_read", "web_read_many", "docs", "files", "file_read", "strategy_read", "data", "account", "status", "check", "validate"];
const limitSwallow = (code, changed) => code === "not_started" || code === "not_started_upstream" || (code === "partial" && !changed);

// o.again = 換語言重組字:只算字、不再碰模型選單;o.model = 當時那一輪的 model(turnModel 這時可能已是別輪)
function limitFault(lim, kind) {
  const when = limitWhen(lim.when, lim.zone, Date.now(), LANG), name = kind === "codex" ? "Codex" : "Claude Code";
  return { limit: true, text: when ? t("fault.limit", { name, when }) : t("fault.limitNoTime", { name }), label: t("fault.limitBtn"),
    act: () => setOpen().then(() => setCat("model")) };
}
function classifyFault(text, o) {
  const lim = limitMatch(text, cur);
  if (lim) return limitFault(lim, cur);
  const nm = NO_MODEL_RE.exec(text || "");
  if (nm) {
    // 括號裡的名字**不能拿來認人**:送出去的不一定是它報的那個字串——別名(`haiku`)CLI 會先解析成
    // 完整 id 才報錯(見 anthropics/claude-code#68121 的實際輸出),Blave 線還帶 `anthropic/` 前綴,兩個字串對
    // 不起來——拿它去標記會標到一個不存在的 id,選擇也不會換回預設。出事的一定是這一輪
    // 送出去的那個 model,所以用 turnModel;括號裡的字只在認不出來時拿來顯示。
    const id = (o && o.model) || turnModel || nm[1];
    const bad = MP.models.find((m) => m.id === id);
    const name = bad ? bad.name : nm[1];
    // 綁卡前額度撞到鎖(api 404 MODEL_NEEDS_PAYMENT):不標「方案沒有」,改暫換、畫成鎖住。
    // 這裡是同步的、等不了 acctCheck:手上的 acct 還沒說鎖就照舊標記,回合結束那次重讀(dataTurnEnd → acctSet)會清掉
    if (MP.freeOnly && bad && bad.free_credit === false) {
      if (!(o && o.again) && mpFreeSync()) mpPaint();
      const to = mpCur();
      if (to && to.id !== id) return { text: t("fault.freeLocked", { model: name, to: to.name }), label: t("acct.addCard"), act: () => bindGo("bind_model") };
    }
    if (!(o && o.again)) mpMarkUnavailable(id);
    const back = mpCur();
    return {
      text: back && back.id !== id
        ? t("fault.noModelSwitched", { model: name, to: back.name })
        : t("fault.noModel", { model: name }),
      label: t("fault.noModelBtn"),
      act: () => mpOpen(),
    };
  }
  // 錨在引擎故障訊息的開頭,不是「內文出現 API Error」就算:用戶問「我的交易所
  // 呼叫為什麼回 402」時,agent 的回覆裡也會有那串,不錨定就會把整句答案換成
  // 一顆儲值鈕。開頭這句是 Claude Code 的固定前綴(實測 403 那次逐字對過)。
  // Claude Code 沒登入時吐的是這句(實測,隔離設定目錄跑一輪):「Not logged in · Please run /login」。
  // /login 是 CLI 互動模式的指令,在我們這裡不存在——原樣顯示等於叫用戶去按一顆沒有的鈕。
  // 自帶 API 金鑰:401/403 不是 CLI 登入、402 不是 Blave 餘額(creditFlow 會去畫 Blave 帳號卡)——要排在下面兩條之前
  if (cur === "apikey" && typeof akFault === "function") { const f = akFault(text, turnCap); if (f) return f; }
  // 403 是 Claude 那邊拒絕(帳號、組織權限、地區都可能),不一定是沒登入;原文常帶「· Please run /login」尾巴,所以排在沒登入那條前面
  if (cur === "claude" && /^(?:Failed to authenticate\. )?API Error: 403\b/.test(text || "")) return localAuthFault("claude", 403);
  if (cur === "claude" && /^Not logged in\b|Please run \/login/.test(text || "")) return localAuthFault("claude");
  // 團隊主機的成員:api 查不到這一輪由誰付(503 PAYER_UNAVAILABLE,不退回扣成員)——講稍後再試,不給綁卡、儲值(renderer/team.js)
  if (cur === "blave" && typeof teamOn === "function" && teamOn() && /^API Error: 503\b/.test(text || "") && /PAYER_UNAVAILABLE/.test(text || "")) return { text: t("team.payerNa") };
  const m = /^(?:Failed to authenticate\. )?API Error: (40[123])\b/.exec(text || "");
  if (!m) return null;
  if (m[1] === "402") return { flow: "credit" };
  // 401/403 是誰的授權沒了,看現在連的是誰。原本一律當成 Blave 的:用自己 Claude Code 的人
  // 登入過期,會看到「Blave 授權已失效」,按下去還把 Blave 的 token 清掉。
  if (cur !== "blave") return localAuthFault(cur);
  return { flow: "blave" };
}

function localAuthFault(kind, status) { return { flow: "local", kind, ...(status ? { status } : {}) }; }

// 分類過的錯誤畫完之後,引擎緊接著那句「這輪沒跑起來」就是重複,吞掉。
let faultShown = false;

/* 讀屏出口:#chat-scroll 不是 live region,插進去的系統訊息讀屏不會念。常駐一個 polite 的
   容器(動態插入的 role=status 播報不可靠),系統訊息與錯誤卡每次換內文都寫進來。 */
function srSay(text) { if (tabBg()) return; $("sr-live").textContent = ""; requestAnimationFrame(() => { $("sr-live").textContent = text; }); }

/* ── 回合失敗卡(設計師 M1)───────────────────────────
   照雲端工作頁的 .chat-notice.is-fault:13px、ink-2、一條 8×2 的紅記號,不加容器、圖示、紅字;只有鈕、沒有句子那態(act-only)不放記號。
   **一張卡、一顆鈕,跨狀態沿用同一個節點**(只換字、class 與 handler):登入的進度 / 成功 / 失敗
   不再往下追加灰字,鍵盤焦點也不會因為節點被換掉而掉回 body。
   等待中不放 spinner:等的是用戶在瀏覽器裡的動作,不是系統在忙。 */
/* Blave 自己畫、留在聊天欄的系統行與卡:el → 照現在的語言重畫的函式。applyStatic → sysRelang 逐一重畫(分頁藏著的也算);
   agent 的回覆與用戶打的字不在這裡,維持原文。重畫時 SYS_QUIET:不念、不拉到底 */
const SYS_RELANG = new WeakMap();
let SYS_QUIET = false;
function sysRelang() {
  SYS_QUIET = true;
  try {
    const els = [...document.querySelectorAll("#chat-scroll .msg.sys, #chat-scroll .msg.fault")];
    if (typeof ENG !== "undefined") ENG.sys.forEach((x) => { if (!x.el.isConnected) els.push(x.el); });   // 還沒交給分頁的那一行
    els.forEach((el) => { const f = SYS_RELANG.get(el); if (f) f(); });
    if (typeof ENG !== "undefined" && ENG.card) engPaint();   // 安裝進度卡:失敗態沒有每秒重畫
  } finally { SYS_QUIET = false; }
}
// 卡的內容照 fn 算一次,並帶著 fn(不列舉):faultCard().set 收到就記下,換語言時重算
function sysLz(fn) { const o = fn(); Object.defineProperty(o, "__mk", { value: fn }); return o; }
// 系統行:fn 回傳那一行的字(每次換語言重算)
function sysLine(fn) { const el = addMsg("sys", fn()); SYS_RELANG.set(el, () => { el.textContent = fn(); }); return el; }
function faultCard() {
  const el = document.createElement("div"); el.className = "msg fault";
  const mark = document.createElement("span"); mark.className = "fault-mark"; mark.setAttribute("aria-hidden", "true");
  const body = document.createElement("div"); body.className = "fault-body";
  const text = document.createElement("div");
  const act = document.createElement("div"); act.className = "fault-act";
  const b1 = document.createElement("button"); b1.type = "button";
  const b2 = document.createElement("button"); b2.type = "button"; b2.className = "btn-out"; b2.hidden = true;
  const b3 = document.createElement("button"); b3.type = "button"; b3.className = "btn-quiet"; b3.hidden = true;
  const sub = document.createElement("div"); sub.className = "fault-sub"; sub.hidden = true;
  let h1 = null, h2 = null, h3 = null, shown = null;
  b1.addEventListener("click", () => h1 && h1());
  b2.addEventListener("click", () => h2 && h2());
  b3.addEventListener("click", () => h3 && h3());
  act.append(b1, b2, b3); body.append(text, act, sub); el.append(mark, body);
  chatEl().appendChild(el); busyPin(); scrollChat();
  return {
    el, b1, b2,
    // s = { calm, gray, text, label, out, quiet, disabled, on, sub(Node|string|null), second:{label,on,quiet}|null, third:{label,on}|null(文字鈕) },
    // 用 sysLz(() => s) 包起來的才記進 SYS_RELANG,換語言時照現在的語言重畫
    set(s) {
      if (s && s.__mk) SYS_RELANG.set(el, () => this.set(sysLz(s.__mk))); else SYS_RELANG.delete(el);
      // 回前景、每 5 秒重查會拿一模一樣的內容重畫(acctPaint):內容沒變就不再念、不再拉到底(同 dataCardSync 的 key;稽核 S1)
      const key = JSON.stringify([!!s.calm, !!s.gray, s.text, s.label || null, !!s.disabled, s.second ? s.second.label : null, s.third ? s.third.label : null, s.sub ? (typeof s.sub === "string" ? s.sub : s.sub.textContent) : null]);
      const changed = key !== shown; shown = key;
      el.classList.toggle("is-calm", !!s.calm);
      el.classList.toggle("is-gray", !!s.gray);   // 只換記號顏色:照樣拉到底、通知摘錄照用這一句(calm 兩樣都不做)
      // 只有鈕、沒有句子(資料卡的試用態:agent 那一輪已經講了拿不到什麼):不放記號,讀屏念鈕字
      el.classList.toggle("act-only", !s.text);
      el.classList.toggle("two-quiet", !!(s.second && s.second.quiet && (s.third || s.quiet)));   // 同一列兩顆文字鈕:拉開一階,兩條底線才不會黏成一條
      text.textContent = s.text || ""; text.hidden = !s.text;
      if (changed && !SYS_QUIET) srSay(s.text || [s.label, s.second && s.second.label].filter(Boolean).join(LANG === "zh" ? "，" : ", "));
      b1.hidden = !s.label;                     // 沒有鈕的狀態(例如「可以開始了。」)
      b1.textContent = s.label || ""; b1.className = s.quiet ? "btn-quiet" : s.out ? "btn-out" : "btn-fill";
      b1.disabled = !!s.disabled; h1 = s.on || null;
      b2.hidden = !s.second; if (s.second) { b2.textContent = s.second.label; b2.className = s.second.quiet ? "btn-quiet" : "btn-out"; b2.disabled = false; h2 = s.second.on; }
      b3.hidden = !s.third; if (s.third) { b3.textContent = s.third.label; h3 = s.third.on; }
      sub.hidden = !s.sub; sub.textContent = "";
      if (s.sub) sub.append(s.sub);
      if (changed && !SYS_QUIET) scrollChat(!s.calm);   // 出錯要讓人看到(同網頁):往上捲著也拉到底;calm 的(「可以開始了。」)照黏底規則
    },
  };
}

/* 「再送一次」(設計師 M3):不自動重送(那句話可能是下單,而且已經隔了好幾分鐘,最後一步留給人),
   也不要他重打(那一輪沒跑是我們知道的事)。不碰輸入框——他可能已經在打下一句。 */
let lastUserText = "", lastUserAttachments = [];   // 上一句的字與它帶的清單(各自記來源 file / paste;沒帶 = [])
const resendable = () => !!(lastUserText || lastUserAttachments.length);   // 純附件那句(字是空的)也能重送;手機那一輪清空 = 付完款不自動接續
function canResend() { return !running && resendable(); }
function resendLast() { return canResend() ? submitMessage(lastUserText, { attachments: lastUserAttachments, src: "auto" }) : Promise.resolve(false); }
/* 那一輪出了「中途斷了」或「步驟超限」(card.rec.kf)時,上面那張既有卡的「這一輪沒有跑」換成「沒有跑完」(fault.*Part;回合結束 kfShow 照記錄重畫)。
   卡上的〔再送一次〕送的是那張卡那一輪的記錄(card.rec),不讀分頁當下的 lastUserText:兩輪之後按舊卡,送出的仍是那一輪的句子、附件與操作對象。
   recNew = 不是這個畫面送出的那一輪(手機來的、重載後接上的):沒有可送的原句。kf = 那一輪出了「中途斷了」(part)或「步驟超限」(max),
   回合結束才填;同一輪所有卡都不給這顆鈕。changed = 那一輪做過會改東西的步驟(回合結束才填):資料卡不給這顆鈕(同付完款不自動接續的條件),其他卡不看它。帶 handoff 的那一輪也不給(重送不帶 handoff)。resendLast 只留給付完款的自動接續(planv3.js) */
const recNew = () => ({ mine: false, text: "", attachments: [], note: null, find: null, typed: false, viewing: null, handoff: false, kf: null, changed: false, cards: [], kfEl: null });
const recCan = (rec) => !!(rec && rec.mine && !rec.handoff && !rec.kf && (rec.text || rec.attachments.length));
// 記錄裡的對象是雲端主機、那台現在不能接指令:不送、講一句。對象是這台電腦不過這道擋(submitMessage 帶 viewing 時不看眼前的視角)
function recGated(viewing) {
  if (!(viewing && viewing.env === "cloud" && typeof envCloudGated === "function" && envCloudGated())) return false;
  cloudGateTell(); return true;
}
function resendRec(rec, fromKf) {
  if (running) { busySendTell(); return Promise.resolve(false); }
  if (!recCan(rec) || recGated(rec.viewing)) return Promise.resolve(false);
  return submitMessage(rec.text, { attachments: rec.attachments, typed: rec.typed, src: "resend", fromKf: fromKf || null, ...(typeof rec.note === "string" ? { note: rec.note } : {}), ...(rec.find ? { find: rec.find } : {}), ...(rec.viewing ? { viewing: rec.viewing } : {}), ...(rec.firstChange ? { firstChange: rec.firstChange } : {}) });
}
// okText:字或回傳字的函式(函式才跟著換語言,見 sysRelang)
function resendState(card, okText) {
  const ok = () => (typeof okText === "function" ? okText() : okText), rec = card.rec;
  if (!recCan(rec)) return { calm: true, text: ok() };
  return { calm: true, text: ok(), label: t("fault.resend"), on: async () => {
    if (running) { busySendTell(); return; }   // 卡上的鈕回合中照畫:原因寫在輸入框上方那一行
    if (await resendRec(rec)) {
      card.set(sysLz(() => ({ calm: true, text: ok(), label: t("fault.resendDone"), disabled: true })));
      $("ta").focus();
    }
  } };
}

/* 同時只能有一個登入行程(main.js 的 loginChild)。等待期間其他登入入口不觸發新流程——
   原本去按另一家的「登入」會立刻顯示「登入沒有完成」,說了一件沒發生的事。 */
let loginPending = null;

function localLoginFlow(card, kind, status) {
  const name = kind === "codex" ? "Codex" : "Claude Code", k = status === 403 ? "fault.local403" : "fault.localAuth";
  const me = { card, kind, done: () => {
    const i = LOCAL_FAULTS.indexOf(me); if (i >= 0) LOCAL_FAULTS.splice(i, 1);
    card.set(sysLz(() => (resendState(card, () => t("login.ok", { name })))));
  } };
  LOCAL_FAULTS.push(me);
  const fault = (failed) => card.set(sysLz(() => ({
    text: failed ? t("login.failed", { name }) : t(card.rec && card.rec.kf ? k + "Part" : k, { name }),
    label: failed ? t("login.retry") : t(k + "Btn", { name }),
    sub: failed ? cmdLine(kind) : null, on: start })));
  async function start() {
    if (loginPending) return;
    loginPending = kind;
    // 「已在瀏覽器開啟」同連結畫面:登入行程 spawn 起來活過 1 秒才講(agentLoginRun);在那之前原句不動、鈕先換成取消
    const cancel = () => window.blave.cancelAgentLogin();
    card.set(sysLz(() => ({ text: t(card.rec && card.rec.kf ? k + "Part" : k, { name }), label: t("login.cancel"), out: true, on: cancel })));
    let r;
    try { r = await agentLoginRun(kind, () => card.set(sysLz(() => ({ calm: true, text: t("login.opened", { name }), label: t("login.cancel"), out: true, on: cancel })))); }
    catch (_) { r = { ok: false, cancelled: false, busy: false, cantRun: false }; }   // 同 localLogin:例外不能讓鈕永遠是「取消等待」
    loginPending = null;
    if (!r.ok && !r.cancelled && !r.busy) trackEvent("connect_failed", { kind: kind === "codex" ? "codex_login" : "claude_login" });
    if (r.ok) { trackFeature(kind === "codex" ? "codex_login_ok" : "claude_login_ok"); me.done(); }
    else fault(!r.cancelled && !r.busy);      // 取消不是錯誤,回到原本那句
  }
  fault(false);
}

/* Blave 重新登入(設計師 M5):在卡片內原地 OAuth,不清任何東西、不 reload。原本先清 token 與
   連線設定再重載——對話與策略畫面瞬間消失,而且用戶在瀏覽器按了取消的話,連原本的連線設定也沒了。
   token 是每一輪開子行程時才讀的,OAuth 成功就直接覆寫,不必重啟任何東西。 */
function blaveLoginFlow(card) {
  const fault = (subText) => card.set(sysLz(() => ({ text: t(card.rec && card.rec.kf ? "fault.authInvalidPart" : "fault.authInvalid"), label: t("fault.authBtn"), sub: subText || null, on: start })));
  async function start() {
    if (oauthPending) { oauthAgain(); return; }   // 別處的登入在等:重開同一頁
    if (loginPending) return;
    oauthPending = true; waitChanged();
    card.set(sysLz(() => ({ calm: true, text: t("oauth.opened"), label: t("oauth.cancel"), out: true, on: () => window.blave.cancelOAuth() })));
    trackFeature("login_click");
    try {
      const lr = await oauthStart(LANG);
      oauthPending = false; waitChanged(); hasToken = true; acct = null; if (typeof libInvalidate === "function") libInvalidate(); if (typeof teamReset === "function") teamReset(); if (typeof rptInvalidate === "function") rptInvalidate(); sideCvPaint();
      if (cur === "blave") mpInit("blave");    // 失效期間型錄抓回來是空的;等的期間換成別的 AI 就不動
      // 手機對話被關掉那句:setHint 寫不到這張卡,人又正看著它,接在同一行(CJK 句號結尾直接接)
      const okText = () => { const a = t("fault.authOk"); return lr && lr.phoneOff ? a + (/[。！？]$/.test(a) ? "" : " ") + t(lr.phoneOff) : a; };
      card.set(sysLz(() => (resendState(card, okText))));
      acctPrecheck();
    } catch (e) {
      oauthPending = false; waitChanged();
      const m = (e && e.message) || "";
      const code = (m.match(/\b[A-Z][A-Z_]{3,}\b/) || [])[0];
      trackEvent("connect_failed", { kind: oauthFailKind(code) });
      fault(code === "OAUTH_CANCELLED" ? null : (code && t(code) !== code ? t(code) : (m || t("oauth.failed"))));
    }
  }
  fault(null);
}

/* ── Blave AI 能不能用:綁卡 / 儲值 ──────────────────────
   進工作頁(用 Blave AI)先問一次 api 的 account_status:不能跑就先放一張灰記號的預檢卡,
   不等他打完第一句才失敗;輸入框不鎖。402 的失敗卡也照同一份狀態換句子與鈕(沒卡 → 前往綁卡,
   有卡沒餘額 → 儲值);查不到就沿用舊的「沒額度 → 儲值」那組,不猜。
   數字(100 / 14 / 100 / 300)全部來自 api,這裡不寫死。
   視窗回到前景時自動重查(節流 10 秒;還是不能跑就 5 秒後再查,最多 3 次):綁完卡回來,卡片
   自己換成「可以開始了 / 額度到了」。不自動重送——那句話可能是下單。 */
let acct = null, acctCard = null, acctAt = 0, acctRetry = 0;
// 最近一次 acctCheck 沒問到(斷網、api 打不到):acct 留著上一次的,資料頁 Blave 那一列不拿它畫「正常」
let acctMiss = false;
/* Blave 餘額(設計師第五批 c;e2e 0.1.8 #100)。看得到它的地方(帳號與方案那一列、模型選單底部)都只經過這裡:
   balLoad() 讀、balNow() 給字。來源是電腦版自己的端點(主行程 window.blave.balance,帶 token + app_secret);帳號狀態不回餘額。
   整數、千分位、四捨五入——跟網頁同一個算法(Intl.NumberFormat 的預設),同一個人在兩邊要看到同一個數字。一律 TWD。
   回 "1,234" 或 null(讀不到:非 200、舊登入、api 還沒部署……一律畫「—」/ 只出規則那半句,不把讀不到畫成 0)。
   什麼時候讀:打開「帳號與方案」、打開模型選單(引擎是 Blave AI)、Blave AI 的回合結束、登入回來。不輪詢 */
let balLast = null, balSeq = 0;
// 外語面是錢包類金額(canon pricing §2.2「外語面幣別」):÷ 顯示匯率、1 位小數;zh 照舊整數 TWD
function balNum(v) { return typeof v === "number" && isFinite(v) ? (typeof fxOn === "function" && fxOn() ? fxWallet(v) : (Math.round(v) || 0).toLocaleString("en-US")) : null; }
// 還在讀沿用上一個數字,讀到才換;登入 / 登出 / 換帳號由呼叫端把 balLast 清掉
function balNow() { return hasToken ? balLast : null; }
async function balLoad() {
  if (!hasToken) { balLast = null; return; }
  const seq = ++balSeq;
  let r = null;
  try { r = await window.blave.balance(); } catch (_) { r = null; }
  if (!hasToken || seq !== balSeq) return;   // 在途時登出了,或後面又讀了一次:這一筆不算
  balLast = r ? balNum(r.balance) : null;
  if (typeof p3BalSet === "function") p3BalSet(r);
  if (typeof teamBalSet === "function") teamBalSet(r);
  if (typeof mpBillPaint === "function" && $("mp-bill")) mpBillPaint();
  if (!$("set-scrim").hidden && !$("set-plan").hidden) planPaint();
}
let creditCards = [];                     // 402 那張(可能不只一張:他連送了兩句)
const acctVars = (s) => ({ q: s.trial_ai_credit, t: s.trial_days, lo: s.auto_topup_min, a: s.auto_topup_amount, m: s.min_topup });
const acctUrl = () => "https://blave.org/agent/" + LANG + "/usage?from=desktop#topup";
/* 沒綁卡的另一條路:加密貨幣轉帳儲值。pay=crypto 讓網站儲值卡停在加密分頁;from=desktop 要留著——
   網站靠它記「從電腦版來」(回站入帳多接回電腦版那一行、GA from_desktop) */
const cryptoTopupUrl = () => "https://blave.org/agent/" + LANG + "/usage?from=desktop&pay=crypto#topup";
// 方案頁(web /agent/<lang>/usage#plan;api 通知連結也指這裡):重新付款、換卡、取消、升級、月繳↔年繳都在那邊
const planPayUrl = () => "https://blave.org/agent/" + LANG + "/usage?from=desktop#plan";
/* 用加密貨幣轉帳買方案:網頁的買方案頁(/agent/<lang>)帶 pay=crypto 一進來就是加密付款(launch.html payMethod,同網頁授權頁 data-dt-crypto="plan")。
   o.agent:只買 Agent 方案(888 那個框)要帶 plan=agent,不帶的話網頁 v3 會連雲端主機一起報價;加購主機那條不帶。cycle 是這一單的繳別。
   planPayUrl 那條帶 from=desktop 會被換成精簡綁卡頁,不能拿來開加密;儲值錢包用 cryptoTopupUrl */
const planCryptoUrl = (o) => "https://blave.org/agent/" + LANG + "?pay=crypto" + (o && o.agent ? "&plan=agent" : "") + "&cycle=" + (o && o.cycle === "annual" ? "annual" : "monthly");
const usageUrl = () => "https://blave.org/agent/" + LANG + "/usage?from=desktop";
// 網站定價頁的 API 卡(api ERR007 的 next_steps.api_plan 同一處):#api 讓手機直接落在 API 卡而不是排第二的 Pro;from=desktop 給定價頁事件分來源
const apiPlanUrl = () => "https://blave.org/landing/" + LANG + "/pricing?from=desktop#api";
// 網站 帳戶 › 方案與付款(方案狀態橫幅與〔重新付款〕同一頁):tail 是錨點,前面可帶參數(#agent-card 換卡、#agent-plan 方案卡)
const billWebUrl = (tail) => "https://blave.org/landing/" + LANG + "/setting?tab=billing&from=desktop" + tail;
// 〔重新付款〕(資料卡、設定、策略庫、雲端視角):落在方案卡,扣款失敗的出口(儲值補上、換卡、用 USDT 付清)都在那張卡上
function planRepay() { trackFeature("plan_repay"); if (typeof pbnAway === "function") pbnAway(); window.blave.openExternal(billWebUrl("#agent-plan")); }
// 停著的主機在雲端主機頁繼續或恢復方案(#box_instance 同 web 工作頁停機通知)。planPayUrl 對沒卡的人會換成綁卡頁,方案卡也沒有開機鈕
function planHostGo() { window.blave.openExternal(planWebUrl() + "?from=desktop#box_instance"); }
// 方案制要雲端主機:電腦版只開方案,主機到網站開(Wei:方案 = 權限,不一定要主機)
// 開通頁的「其他方案與月價」:外開定價頁;from=desktop 給定價頁事件分來源
function cloudPricingGo() { trackFeature("cloud_pricing"); window.blave.openExternal("https://blave.org/landing/" + LANG + "/pricing?from=desktop"); }
function cloudWebGo() { trackFeature("cloud_open_web"); if (typeof p3Live === "function" && p3Live()) { p3OpenAddon(null, undefined, undefined, "cloud"); return; } window.blave.openExternal("https://blave.org/agent/" + LANG + "?from=desktop"); }
function apiPlanGo() { trackFeature("api_plan_open"); window.blave.openExternal(apiPlanUrl()); }
/* 預檢卡 / 402 卡以外的綁卡／儲值入口:按下先記哪個入口(feature_used bind_*／topup_*,語意在 api 登記 JSON),再外開。
   直接叫 window.blave.trackFeature:tests/check_shell_telemetry.js 掃送出點只認字面名字,這裡的變數不算送出點,呼叫端那個字面才算 */
// 改價 v3:綁卡入口改開電腦版自己的付款框(renderer/planv3.js p3Route;儲值 topup_* 照舊外開)
function bindGo(name) { try { window.blave.trackFeature(name); } catch (_) { } if (typeof p3Route === "function" && p3Route(name)) return; window.blave.openExternal(acctUrl()); }
/* 資料狀態(同 main.js dataAccessOf):"included" 含在裡面、"billed" / "none" 切換前(按小時)付得起 / 付不出、
   "plan_required" 方案制沒有含資料的方案、"payment_failed" 方案扣款失敗;null = 舊 api 沒有 data_access(或值認不得)→
   照舊只看布林 data_included。included 與 billed 都算拿得到資料(billed 在 api 切換前還會出現,不能把那段時間的人當沒資料) */
function dataAccessOf(s) {
  if (!s) return null;
  return ["included", "billed", "none", "plan_required", "payment_failed"].includes(s.data_access) ? s.data_access : s.data_included === true ? "included" : null;
}
const hasData = (s) => { const a = dataAccessOf(s); return a === "included" || a === "billed"; };
/* 沒卡:新 api 看 has_card(有沒有 active 綁卡,跟 can_run 脫鉤);舊 api 沒這欄,退回 reason——它只在 can_run=false 時有值,
   所以舊 api 下手上還有綁卡前額度的新人會被當成有卡。main.js 有同語意的一份(dataAccessWhy) */
const acctNoCard = (s) => !!s && (s.has_card === false || (s.has_card == null && s.reason === "NO_CARD"));
const acctOffer = (s) => acctNoCard(s) && s.trial_eligible === true;
/* 方案制(api 的 MONTHLY_BILLING_FROM 到了):登入後看 account_status——plan.tier 或 data_paths 只在方案制才有;
   沒登入看公開價目的 plan.monthly_billing_active。外殼比 api 切換先出,切換前一律 false,方案頁照舊講時價(那時是真的) */
function planMo() {
  if (acct) return !!((acct.plan && typeof acct.plan.tier === "string") || (acct.data_paths && typeof acct.data_paths === "object"));
  return !!(pub && pub.plan && pub.plan.monthly_billing_active === true);
}
// 同一個 key 兩版字:方案制 → `.m`;切換前 → 本名(按有用到的整點小時收,那段時間是真話)
const pvK = (k) => (planMo() ? k + ".m" : k);
/* 綁卡那一格的扣款句:設定 › 方案頁與雲端開通頁共用,方案制／切換前／舊 api 的選字只有 pvK 這一處。
   數字拿不到就不出(t 會把空值接成「扣第一期  TWD」) */
function pvCardFoot(pv, v) {
  // v3:沒試用資格的人按〔綁卡〕走綁卡並付第一期(bind_pay),要講的是那一筆錢(讀報價;讀不到不寫),不是舊的「最少儲值」(稽核 B2)
  if (pv === "noTrial" && (typeof p3Live === "function" && p3Live())) return v.p ? t(v.pd ? "pv.f.noTrial.v3" : "pv.f.noTrial.v3NoNum", v) : "";
  // v3:驗證金、試用天數、到期扣的第一期 888 都讀報價;價讀不到整句不出(不退回舊價)
  if (pv !== "noTrial" && typeof p3Live === "function" && p3Live()) return v.vf && v.t && v.p ? t(v.pd ? "pv.f.offer.v3" : "pv.f.offer.v3NoNum", { ...v, v: v.vf }) : "";
  // v3 前的方案制、切換前的 noTrial:現行 api 走不到,不出句子
  if (pv === "noTrial" || planMo()) return "";
  return v.v && v.t ? t("pv.f.offer", v) : "";
}
/* 雲端開通頁試用中那一格的扣款句,日期在卡右上,「開機不另收」在上一行。切換前照舊「之後照上面的價格」。
   下一期金額 v.x(已排月↔年、內部帳號都算進去),沒有就退 Starter 月價 v.p;到期不會扣、或扣不到的人不講扣款 */
function planTrialLine(v) {
  if (!v.d) return "";
  // v3 代試用:旁邊那顆〔開雲端主機〕會結束試用、當天付第一期(trial_convert),不能講「到期才扣」(驗收 S1)
  if (typeof p3TrialV3 === "function" && p3TrialV3()) return p3TrialConvertLine();
  if (!planMo()) return t("plan.trialFree", v);
  const pl = (acct && acct.plan) || {}, off = planTrialCx(v) || pl.no_auto_payment || pl.next_charge_source === "free" || pl.next_charge_source === "none", amt = v.x || v.p;
  return !off && amt ? t("env.open.trial", { p: amt, fx: (v.x ? v.fxx : v.fx) || "" }) : "";
}
// 拿到資料之後那張卡的話
function dataReadyText() {
  return t("data.ready");
}
/* 服務條款 / 隱私權政策(法遵稽核:app 裡本來一個入口都沒有)。網址帶目前的介面語言,zh 的人不會落到英文頁
   (web 的路由是 /disclaimer/<lang>/…)。外開走既有的 openExternal(主行程的 externalUrl 已經認得 blave.org) */
const legalUrl = (page) => "https://blave.org/disclaimer/" + LANG + "/" + page;
/* 網站的資料文件頁(web 的路由是 /docs/<lang>/…);歡迎頁「看全部資料」外開用(renderer/welcome.js wdDocs) */
const docsUrl = (page) => "https://blave.org/docs/" + LANG + "/" + page;
// 不記 acct_card_click:那條漏斗量的是綁卡
function acctCrypto(s) { return s && s.reason === "NO_CARD" ? { label: t("acct.cryptoTopup"), on: () => { trackFeature("crypto_topup"); window.blave.openExternal(cryptoTopupUrl()); } } : null; }
function acctSub(s) { return s && s.trial_eligible ? t("acct.sub", acctVars(s)) : null; }
// 不能跑時的鈕與句子(預檢卡與 402 卡共用的那半);where = "pre"(預檢卡)| "turn"(402 卡),埋點分卡用
function acctAction(s, where) {
  // 查不到(s 為 null)不猜:沿用「儲值」
  const noCard = !!s && s.reason === "NO_CARD";
  // 綁卡走 v3 方案框(同一個預設年繳的框;v3 沒開或回 404 才照舊外開網站精簡綁卡頁,那頁一律月繳);儲值照舊外開
  return { label: t(noCard ? "acct.addCard" : "fault.noCreditBtn"), on: () => { acctClicked(where, s); if (noCard && typeof p3Route === "function" && p3Route("bind_acct")) return; window.blave.openExternal(acctUrl()); } };
}
/* 綁卡漏斗(acct_card_shown → acct_card_click → acct_card_back;語意在 api 登記 JSON,漏斗算法在 canon product-telemetry 規則)。
   卡的種類跟著句子走(同 acctPaint):預檢卡 NO_CREDIT 講儲值、其餘講綁卡;402 卡 NO_CARD 講綁卡、其餘講儲值。
   back:按過鈕、視窗回前景之後那次重查的結果;還會再重查(藍新回呼延遲)就先不下結論。記過「還不能跑」之後欠一則 ready:
   之後任何一次查到能跑(回合結束、方案頁、重查鈕)就補,不等視窗再回前景。三支是純函式,tests/check_shell_telemetry.js 切出來跑 */
function acctCardKind(where, s) {
  const free = !!s && s.reason === "NO_CARD" && s.free_ai_credit_used_up === true;   // 綁卡前的 30 TWD 用完、還沒綁卡:講「額度用完了」那組字(*_free)
  return where === "pre" ? (s && s.reason === "NO_CREDIT" ? "pre_credit" : free ? "pre_free" : "pre_card") : (s && s.reason === "NO_CARD" ? (free ? "turn_free" : "turn_card") : "turn_credit");
}
// 額度用完那組字:他剛用了好幾輪都沒綁卡,這時說「要先綁卡」跟他的經驗矛盾。不帶數字:那筆額度事先沒預告
function acctFreeUpText(where) { return t(where === "pre" ? "acct.freeUpNoNum" : "fault.freeUpNoNum"); }
// 額度用完的預檢卡先講他已經建了幾支(spec-starters §1.7);0 支不講。en 兩句之間要空格
function acctBuiltText(n) { return n > 0 ? t(n === 1 ? "acct.built1" : "acct.builtN", { n }) + (LANG === "zh" ? "" : " ") : ""; }
function acctBackState(s, again) { return !s ? null : s.can_run ? "ready" : again ? null : s.reason === "NO_CREDIT" ? "no_credit" : "no_card"; }
function acctBackNote(gone, s, again) { return !gone ? null : gone.back ? acctBackState(s, again) : gone.owe && s && s.can_run ? "ready" : null; }
let acctGone = null;   // 按了卡上的鈕去瀏覽器:{ back } = 回前景了沒;owe = 記過「還不能跑」,能跑時要補 ready
function acctBackTrack(again) {
  const back = acctBackNote(acctGone, acct, again);
  if (!back) return;
  trackEvent("acct_card_back", { state: back });
  acctGone = back === "ready" ? null : { back: false, owe: true };
}
function acctShown(card, where, s) { if (card._shown) return; card._shown = true; trackEvent("acct_card_shown", { card: acctCardKind(where, s) }); }
function acctClicked(where, s) { acctGone = { back: false }; trackEvent("acct_card_click", { card: acctCardKind(where, s) }); }
function acctPaint() {
  const s = acct;
  if (!s) return;                           // 這次查不到:畫面維持上一次的狀態,不亂翻
  // 欠的那則 ready 在這裡補:dataTurnEnd 直接換 acct 再畫,不經 acctCheck。回前景那次的判斷要等 acctCheck 算出 again
  if (acctGone && !acctGone.back) acctBackTrack(false);
  /* 這兩種卡講的是「Blave AI 能不能跑」:換成本機 AI 以後 can_run 還是 false,照帳號狀態重畫會把換好的卡畫回「額度用完」。
     額度用完那兩種(*_free)第二顆是〔改用 Claude Code 或 Codex〕;回合卡的〔再送一次〕讓位(還沒綁卡時按,只會再拿到一次 402) */
  if (acctCard && cur === "blave" && !(typeof teamPayer === "function" && teamPayer())) {
    const free = !s.can_run && acctCardKind("pre", s) === "pre_free"; acctCard._free = free;
    if (s.can_run) acctCard.set(sysLz(() => ({ calm: true, text: t("acct.ready") })));
    else if (free && typeof p3Live === "function" && p3Live()) p3FreeCardPaint(acctCard, "pre", s);   // 改價 v3:C 版下一步卡
    else acctCard.set(sysLz(() => ({ calm: true, text: free ? acctBuiltText(RP.list.length) + acctFreeUpText("pre") : t(s.reason === "NO_CREDIT" ? "acct.noCredit" : "acct.noCard"), sub: acctSub(s), ...acctAction(s, "pre"), second: free ? laiSecond(acctCard) : null, third: acctCrypto(s) })));
  }
  if (cur === "blave") creditCards.forEach((card) => {
    const free = !s.can_run && acctCardKind("turn", s) === "turn_free"; card._free = free;
    if (!s.can_run && typeof teamPayerEmptyCard === "function" && teamPayerEmptyCard(card, s)) return;   // 團隊主機的成員:額度用完(TEAM_PAYER_EMPTY)或別的原因,都沒有鈕、沒有帳單網址
    if (s.can_run) card.set(sysLz(() => (resendState(card, () => t("acct.creditIn")))));
    else if (free && typeof p3Live === "function" && p3Live()) p3FreeCardPaint(card, "turn", s);
    else if (s.reason === "NO_CARD") card.set(sysLz(() => ({ text: free ? acctFreeUpText("turn") : t(card.rec && card.rec.kf ? "fault.needCardPart" : "fault.needCard"), sub: acctSub(s), ...acctAction(s, "turn"), second: free ? laiSecond(card) : resendSecond(card), third: acctCrypto(s) })));
    else card.set(sysLz(() => ({ text: t(card.rec && card.rec.kf ? "fault.noCreditPart" : "fault.noCredit"), ...acctAction(s, "turn"), second: resendSecond(card) })));
    if (!s.can_run) acctShown(card, "turn", s);
  });
  dataCardSync(s);
  if (typeof libIdeaPaint === "function") libIdeaPaint();   // 帳號能不能跑變了:Blave AI 的〔找靈感〕跟著
  if (typeof wdPaint === "function") wdPaint(); if (typeof udGatePaint === "function") udGatePaint();   // 歡迎頁的資料清單:對比版 / 單一清單跟著 data_access 換(renderer/welcome.js);資料頁 Blave 那一列的出口跟著換
  if (typeof mpBillPaint === "function" && $("mp-bill")) mpBillPaint();
  planWatch(s);
  if (typeof p3AcctSync === "function") p3AcctSync(s);
  // 能跑了就不必再盯:清掉名單,視窗回前景不再打 account_status(它跟 LLM 共用每分鐘 30 次的桶,
  // 長任務跑到 25+ 次時多幾次預檢會把一筆 LLM 擠成 429——稽核抓的)
  if (s.can_run) creditCards.length = 0;
}
function resendSecond(card) { return recCan(card.rec) ? { label: t("fault.resend"), on: () => { resendRec(card.rec); } } : null; }
let acctPending = 0;
// 這次開 app 至少查完過一次(不論查到沒):歡迎頁的卡在這之前出骨架,之後查不到就當 unknown(離線時不能永遠停在骨架)
let acctSettled = false;
async function acctCheck(o) {
  if (!hasToken) { acct = null; planWatchIdle(); return; }   // 帳號狀態跟「有沒有登入」走,不看連的是誰
  acctAt = Date.now();
  acctPending++;
  const s = await window.blave.accountStatus().catch(() => null).finally(() => { acctPending--; acctSettled = true; });   // IPC 本身失敗 = 沒問到
  acctMiss = !s;
  if (!hasToken) return;                    // 在途時登出了:這筆是舊帳號的
  await authSync();
  if (AUTH.revoked) acct = null;            // 登入已失效:手上那份是失效前的,不拿它畫「已登入」的方案
  else if (s) acctSet(s);                   // 查不到就留著上一次的
  acctPaint();
  if (!acct) planWatchIdle();               // 查不到、手上也沒有:方案頁這時才換成「查不到」那一格
  // 問不到、手上也沒有狀態:中性句不能一直掛著,退回「沒額度 → 儲值」那組(不猜沒卡)
  if (!acct && cur === "blave") creditCards.forEach((card) => { card.set(sysLz(() => ({ text: t(card.rec && card.rec.kf ? "fault.noCreditPart" : "fault.noCredit"), ...acctAction(null, "turn"), second: resendSecond(card) }))); acctShown(card, "turn", null); });
  // 還是不能跑:再等 5 秒查一次,最多 3 次(藍新回呼到我們這邊有幾秒延遲)
  // 只在連的是 Blave AI、而且真的有卡片在等的時候重試:自帶 CLI 的登入者 can_run=false 是常態,
  // 照舊重試會把跟 LLM 共用的每分鐘 30 次的桶打滿
  // noRetry = 輸入框補的那次重查(acctFreeDue):他沒綁卡時一直點輸入框,不要每次都重開一輪 3 次重試
  const again = !!(!(o && o.noRetry) && cur === "blave" && acct && !acct.can_run && (acctCard || creditCards.length) && acctRetry < 3);
  if (again) { acctRetry++; setTimeout(acctCheck, 5000); }
  else if (!(o && o.noRetry)) acctRetry = 0;
  acctBackTrack(again);
}
/* ── 改用自己的 AI(0.1.36;spec free-credit-usedup-local-ai)──────────────────
   登入送的額度用完、還沒綁卡的兩張卡(pre_free／turn_free)第二顆開這個 modal:只列 Claude Code、Codex 兩列,每列一個動作
   (使用／登入／怎麼安裝)。它是 localLogin 的第三個表面:等待與失敗的字寫在列上(LAI.msg),登入成功直接 connect。
   卡片換字在 acctLocalSwap(enterWorkspace → acctPrecheck,從設定 › 模型接入換過去也走這條);這裡只收框、記埋點、放焦點。
   用自己的 .scrim、不借 set-scrim:enterWorkspace 看到 set-scrim 開著會走「留在設定、重畫模型接入」那條 */
const LAI_INSTALL = { claude: "https://code.claude.com/docs/en/setup" };
// login = 這個框自己起的那次登入(關框只取消它);late = 登入成功前一刻框被關掉、仍要換過去的那一家;focus = 列上還沒有鈕、焦點先放 ✕
const LAI = { card: null, turn: false, msg: { claude: null, codex: null }, login: null, late: null, focus: false };
// 函式宣告不是 const:mdlPaint 在開機時就會叫到 laiPaint,那時這一段的 const 還沒初始化
function laiOn() { const sc = $("lai-scrim"); return !!sc && !sc.hidden; }
function laiSecond(card) { return { label: t("acct.useLocal"), quiet: true, on: () => laiOpen(card) }; }
/* 純邏輯(tests/check_shell_local_ai_card.js 切出來跑):設定 › 模型接入那份列資料只取兩個 CLI;沒裝的補〔怎麼安裝〕,
   等瀏覽器／登入沒完成的字照連結畫面那一列。Codex 自己裝的不看,不給〔怎麼安裝〕。〔使用〕只有一列能用時實心,兩列都能用時都描邊(連結畫面「兩顆本機鈕一律描邊」) */
function laiRows(d, curKind, pendKind, msg, pkg) {
  const m = msg || {};
  const rows = mdlOptions(d, curKind, false, { login: pendKind }, null, pkg).filter((o) => o.kind === "claude" || o.kind === "codex").map((o) => {
    const x = (d && d[o.kind]) || {};
    const r = { kind: o.kind, name: o.name, act: o.act, st: o.st ? o.st.key : null, stVars: o.st ? o.st.vars : undefined, sub: o.desc, subVars: o.descVars, isCur: o.isCur,
      off: o.off || d === null || (!x.installed && !o.pkg), fill: false, pkg: !!o.pkg, reinstall: !!o.reinstall };
    // Codex 的下載列(o.pkg)不換成〔怎麼安裝〕:按〔連結〕就是裝
    if (d !== null && !x.installed && !o.pkg && o.kind === "claude") { r.act = "lai.install"; r.st = null; }
    else if (o.act === "login.cancel" && m[o.kind] === "opened") r.sub = "row.opened";
    else if (o.act === "cn.signIn" && m[o.kind] === "failed") { r.act = "login.retry"; r.sub = "row.failed"; }
    return r;
  });
  const use = rows.filter((r) => r.act === "cn.use");
  if (use.length === 1) use[0].fill = true;
  return rows;
}
function laiPaint() {
  if (!laiOn()) return;
  const box = $("lai-rows"), had = box.contains(document.activeElement) ? (document.activeElement.closest("[data-kind]") || {}).dataset : null;
  const waiting = !!loginPending;   // 等 Blave 登入不鎖(同 mdlPaint);取消在上面那一行 laiWaitPaint
  box.textContent = "";
  laiRows(MDL.busy ? null : lastDetect, cur, loginPending, LAI.msg, PKG.snap).forEach((r) => {
    const b = r.act ? btn(r.act === "lai.install" ? "btn-quiet" : r.fill ? "btn-fill" : "btn-out", t(r.act), (e) => laiAct(r, e.currentTarget)) : null;
    if (b && waiting && r.act !== "login.cancel") b.disabled = true;   // 等登入中:只有「取消等待」能按
    const sub = r.sub === "row.failed" ? rowMsg(r.kind, "failed") : r.sub ? t(r.sub, r.subVars || rowVars(r.kind, r.name)) : null;
    box.appendChild(row({ name: r.name, kind: r.kind, st: r.st ? t(r.st, r.stVars) : null, stClass: r.off ? "" : undefined, sub, action: b, cur: r.isCur }));
  });
  const freed = laiWaitPaint();
  $("lai-foot").hidden = !mdlNeedsRedetect(lastDetect);
  $("lai-redetect").disabled = MDL.busy || waiting;
  if (had) { const again = box.querySelector('[data-kind="' + had.kind + '"] button'); if (again && !again.disabled) again.focus(); }
  if (freed) laiFocusFirst();
  // 開框時列上還沒有鈕(自己或別處正在偵測):列畫出鈕之後,焦點還在 ✕ 就換到第一顆能按的
  if (LAI.focus && !MDL.busy) { LAI.focus = false; if (document.activeElement === $("lai-close")) laiFocusFirst(); }
}
/* 等 Blave 登入時列上面放一行「已在瀏覽器開啟 Blave 登入頁」＋〔取消等待〕(同連結畫面第二步那一行 .cn-wait)。字沒變就不重建
   (下載進度一直重畫)。回 true = 焦點原本在〔取消等待〕上、那一行收掉了 */
function laiWaitPaint() {
  const w = $("lai-wait"), key = oauthPending ? t("lai.wait") + "|" + t("oauth.cancel") : "";
  if ((w.dataset.k || "") === key) return false;
  const had = w.contains(document.activeElement);
  w.dataset.k = key; w.textContent = "";
  if (!key) return had;
  const sp = document.createElement("span"); sp.className = "spin16"; sp.setAttribute("aria-hidden", "true");
  const tx = document.createElement("span"); tx.textContent = t("lai.wait");
  const gap = document.createElement("span"); gap.className = "sp";
  const b = document.createElement("button"); b.type = "button"; b.className = "btn-quiet hit44"; b.textContent = t("oauth.cancel");
  b.addEventListener("click", () => window.blave.cancelOAuth());
  w.append(sp, tx, gap, b);
  if (had) b.focus();
  return false;
}
function laiFocusFirst() { const b = [...$("lai-rows").querySelectorAll("button")].find((x) => !x.disabled); (b || $("lai-close")).focus(); }
function laiAct(r, b) {
  if (r.act === "login.cancel") return window.blave.cancelAgentLogin();
  if (r.act === "lai.install") return window.blave.openExternal(LAI_INSTALL[r.kind]);
  if (r.act === "cn.signIn" || r.act === "login.retry") return localLogin(r.kind, b);
  if (r.pkg) return codexPkgGo(r.reinstall, "lai-rows");
  return connect(r.kind, (lastDetect && lastDetect[r.kind]) || {});
}
// 不送 acct_card_click、不設 acctGone:那條漏斗只算綁卡
function laiOpen(card) {
  const sc = $("lai-scrim"); if (!sc.hidden) return;
  trackFeature("acct_local_open");
  LAI.card = card; LAI.turn = creditCards.includes(card); LAI.msg = { claude: null, codex: null };
  $("view-ws").inert = true; $("set-scrim").inert = true;
  sc.hidden = false;
  requestAnimationFrame(() => sc.classList.add("open"));
  // 偵測結果用上一次的;超過 15 秒沒偵測過就重偵測(列先畫「偵測中…」,列數不變)
  // 焦點給第一顆能按的鈕;偵測中(自己剛起的或別處在跑的)列上還沒有鈕,先放 ✕,列畫好以後由 laiPaint 換過去
  LAI.focus = true; $("lai-close").focus();
  if (!loginPending && !MDL.busy && (!lastDetect || Date.now() - detectAt >= REDETECT_GAP_MS)) detect(); else laiPaint();
}
function laiHide() {
  const sc = $("lai-scrim"); sc.classList.remove("open"); sc.hidden = true;
  $("view-ws").inert = false; $("set-scrim").inert = false;
  LAI.msg = { claude: null, codex: null }; LAI.focus = false;
}
// ✕／Esc／點遮罩:卡不變,焦點回卡上的〔改用 Claude Code 或 Codex〕;這個框起的登入還在等瀏覽器的話一起取消(設定裡起的那次不碰)
function laiClose() {
  if (!laiOn()) return;
  if (loginPending && loginPending === LAI.login) window.blave.cancelAgentLogin();
  laiHide();
  const c = LAI.card; LAI.card = null;
  if (c && c.b2 && c.b2.isConnected && !c.b2.hidden) c.b2.focus();
}
// enterWorkspace 換好之後叫:modal 沒開(從別處換的)回 false,照原本把焦點給輸入框
function laiDone(kind) {
  const late = LAI.late === kind; LAI.late = null;
  if ((!laiOn() && !late) || (kind !== "claude" && kind !== "codex")) return false;
  trackFeature("acct_local_use");
  if (late) return false;   // 框已經關了:焦點照原本給輸入框
  laiHide();
  const c = LAI.card, turn = LAI.turn; LAI.card = null;
  if (turn && c && c.el.isConnected && c.b1 && !c.b1.hidden) c.b1.focus();
  else $("ta").focus();
  return true;
}
/* 換成不是 Blave AI 的那條時(acctPrecheck 第一件事):預檢卡換字留著,不無聲消失(對話最後一則是擋住他的卡);額度用完的回合卡換成
   〔再送一次〕。換完都不再歸 acctPaint 管。API 金鑰那條 {name} 是存的那家供應商(查不到就叫「API 金鑰」) */
function acctLocalName(kind) {
  if (kind === "claude") return "Claude Code";
  if (kind === "codex") return "Codex";
  const ak = typeof AK === "object" && AK.info, p = ak && ak.saved && (ak.presets || []).find((x) => x.id === ak.saved);
  return (p && p.name) || t("ak.row");
}
function acctLocalSwap(kind) {
  if (kind !== "claude" && kind !== "codex" && kind !== "apikey") return;
  const name = acctLocalName(kind);
  if (acctCard && acctCard.el.isConnected) { acctCard.set(sysLz(() => ({ calm: true, text: t("acct.localReady", { name }) }))); acctCard = null; }
  for (let i = creditCards.length - 1; i >= 0; i--) {
    const c = creditCards[i]; if (!c._free) continue;
    if (c.el.isConnected) c.set(sysLz(() => (resendState(c, () => t("acct.localResend", { name })))));
    creditCards.splice(i, 1);
  }
}
/* 〔再送一次〕讓位以後補的重查點:現在只有視窗回前景才重查,他在手機上綁好卡、電腦版一直在前景的話卡不會變。
   畫面上還有擋著的 *_free 卡時,輸入框拿到焦點、或焦點已在框裡的第一次按鍵,就查一次;距上次查不到 15 秒不查(每分鐘 30 次的桶) */
const ACCT_FREE_GAP_MS = 15000;
function acctFreeDue(now) {
  if (cur !== "blave" || !hasToken || acctPending || now - acctAt < ACCT_FREE_GAP_MS) return false;
  return !!(acctCard && acctCard._free && acctCard.el.isConnected) || creditCards.some((c) => c._free && c.el.isConnected);
}
let taKeyed = false;
$("ta").addEventListener("focus", () => { taKeyed = false; if (acctFreeDue(Date.now())) acctCheck({ noRetry: true }); });
$("ta").addEventListener("keydown", () => { if (taKeyed) return; taKeyed = true; if (acctFreeDue(Date.now())) acctCheck({ noRetry: true }); });
$("lai-close").addEventListener("click", laiClose);
$("lai-redetect").addEventListener("click", detect);
$("lai-scrim").addEventListener("mousedown", (e) => { if (e.target === $("lai-scrim")) laiClose(); });
$("lai-scrim").addEventListener("keydown", (e) => trapTab(e, $("lai-modal")));

/* ── 沒有 Blave 資料權限的情境卡(設計師定稿)──────────────────
   agent 因為這台沒有資料權限而拿不到 Blave 資料的那一輪,runtime 從工具輸出認出來、回合結束前送 `card` chunk(turnDataCode);
   舊 runtime 只有模型寫在回覆尾端的 `<blave-card:data-access/>`(paintAi 把它從畫面上拿掉、記在 turnCards)。**agent 只講事實,錢與動作由這張卡講**。
   - 這一小時付不出資料費(data_access = none):出口是儲值(沒綁卡是綁卡),不提主機。
   - 沒登入 / 查不到 / 舊 api:描邊鈕開「帳號與方案」那一頁。
   一段對話裡登入類(沒登入、登入失效)與方案類(其餘)各出一次:先出過登入卡、登入後又撞到沒方案是新的事(spec login-upgrade-buttons-0150 §1.1);
   不擋輸入、不搶焦點。同一輪有錢的阻擋卡(402 / 還沒解的預檢卡)就讓位,而且不算用掉那一次。
   視窗回前景重查到拿得到資料 → 換成 dataReadyText + 再送一次(不自動重送)。 */
const dataCardSessions = new Set();   // `<sessionId>:login` / `<sessionId>:plan`
const DATA_CARD_CODES = ["denied", "err005", "err007"];
let dataCard = null;
/* 拿不到 Blave 資料時的出口:資料卡與自動下單頁事件列(trade.js)讀同一張表,鈕字與去處只寫這一份。
   where = "card" | "event"(只分埋點);o.relogin = 這一輪 runtime 認到 err005(.env 那把資料 key 被撤,account_status 照樣 200);
   o.btn = 回那顆鈕的函式(登入等待中鈕字換「取消等待」);o.signedIn = 登入成功後要做的事。
   回 { kind: "login" | "plan", label, on, idle? }(idle = 登入那兩態不在等待中的鈕字),或 null = 拿得到資料、啟動中、查不到(不出鈕)。舊 api(沒有 data_access)也回 null,資料卡自己有退路 */
// where:card = 對話裡的資料卡、event = 自動下單頁事件列、page = 資料頁 Blave 那一列(0.1.70;設計 data-sources-batch1 gates.md §2)。
// 埋點名字跟著 where(_data／_event／_ud;送出點一律寫字面,check_shell_telemetry 掃得到);state 給資料頁的 ud_gate_shown 用
function dataGateAction(where, o) {
  o = o || {};
  const ev = where === "event", page = where === "page", v = planVars();
  const bind = () => (page ? bindGo("bind_ud") : bindGo(ev ? "bind_event" : "bind_data"));
  const signIn = (key, state) => ({ kind: "login", state, label: t(planLoginBusy ? "oauth.cancel" : key), idle: t(key), on: async () => {
    if (!planLoginBusy) { if (page) trackFeature("login_ud"); else trackFeature(ev ? "login_event" : "login_data"); }   // 等待中再按是取消,不記
    const res = await planSignIn(o.btn && o.btn());
    if (res && res.ok && o.signedIn) o.signedIn();
  } });
  if (!hasToken) return signIn("pv.signin", "out");
  if (o.relogin || authRevoked()) return signIn("fault.authBtn", "relogin");
  if (planState() === "starting" || !acct || hasData(acct)) return null;
  const da = dataAccessOf(acct);
  if (da === "plan_required" && acctOffer(acct)) return { kind: "plan", state: "trial", label: v.t ? t("lib.gate.trial", v) : t("plan.addCard"), on: bind };
  if (da === "plan_required") return { kind: "plan", state: "plan", label: t("data.seePlan"), on: () => {
    if (page) trackFeature("plan_ud"); else trackFeature(ev ? "plan_event" : "plan_data");
    if (typeof p3Live === "function" && p3Live()) p3OpenAgent(null, null, page ? "ud" : "data"); else planOpen();
  } };
  if (da === "payment_failed") return { kind: "plan", state: "repay", label: t("plan.repay"), on: () => planRepay() };
  if (da === "none" && acct.reason === "NO_CARD") return { kind: "plan", state: "card", label: t("acct.addCard"), on: bind };
  if (da === "none") return { kind: "plan", state: "topup", label: t("fault.noCreditBtn"), on: () => (page ? bindGo("topup_ud") : bindGo(ev ? "topup_event" : "topup_data")) };
  return null;
}
const gateBtn = (g) => (g ? { label: g.label, on: g.on } : {});
function dataCardState() {
  const v = planVars(), go = { label: t("pv.e.btn"), on: () => planOpen(), out: true, calm: true }, card = dataCard;
  const g = dataGateAction("card", { relogin: !!(card && card._relogin), btn: () => card && card.b1,
    signedIn: () => { if (dataCard === card) { card._relogin = false; dataCardSync(acct); } } });
  if (!hasToken) return { ...go, ...gateBtn(g), text: v.t ? t("pv.e.out", v) : t("pv.e.outNoNum", v), sub: v.t && pvPriced(pvK("pv.e.sub"), v) ? t(pvK("pv.e.sub"), v) : null };
  // 登入失效(token 被撤,或這一輪撞到 ERR005):不重講缺哪份資料(agent 那句講了),只有一顆鈕
  if (g && g.kind === "login") return { ...go, ...gateBtn(g), text: t("pv.e.relogin") };
  if (planState() === "starting") return { calm: true, text: t("data.starting") };   // 已經按過啟動:不再叫他去看方案
  if (!acct) return { ...go, text: t("pv.e.unknown") };                              // 狀態查不到:不斷言它在哪個方案裡
  const da = dataAccessOf(acct);
  /* 方案制、有試用資格又沒卡(含手上還有綁卡前額度、can_run=true 的新人):只放動作、不放句子——agent 那一輪已經講了拿不到什麼;
     缺資料不是錯誤,記號灰。主鈕直接開綁卡頁,收費講在那一頁(spec paywall-redesign-2026-10-21 §2.2) */
  if (da === "plan_required" && acctOffer(acct)) {
    return { calm: true, text: "", ...gateBtn(g), shown: "trial",
      second: { label: t("data.seePlan"), quiet: true, on: () => { trackFeature("plan_data"); if (typeof p3Live === "function" && p3Live()) p3OpenAgent(null, null, "data"); else planOpen(); } } };
  }
  // 方案制沒有含資料的方案:只給 Blave Agent 方案的出口(〔API 方案〕拿掉,spec login-upgrade-buttons-0150 §1.4)
  if (da === "plan_required") return { text: t("data.noPlan"), ...gateBtn(g), shown: "no_trial" };
  if (da === "payment_failed") return { text: t("data.payFail"), ...gateBtn(g) };
  /* 切換前付不出(data_access = none):出口是錢包,不是主機——沒綁卡 → 綁卡(有試用就講送幾天);有卡 → 儲值。
     account_status 刻意不回餘額,所以不講「餘額 N TWD」 */
  if (da === "none") {
    if (acct.reason === "NO_CARD") return { ...gateBtn(g), text: t("data.noCard"), sub: acct.trial_eligible && v.t ? t("data.noCardSub", v) : null };
    return { ...gateBtn(g), text: v.r ? t("data.noBalance", v) : t("data.noBalanceNoNum"), sub: t("data.noBalanceSub") };
  }
  // 以下切換前只有舊 api(沒有 data_access)走得到:那時資料真的只在試用 / 方案裡
  if (acctOffer(acct)) return { ...go, text: t(cur === "blave" ? "pv.e.card" : "pv.e.card.cli", v), sub: pvPriced(pvK("pv.e.sub"), v) ? t(pvK("pv.e.sub"), v) : null };
  return { ...go, text: t(planMo() ? "pv.e.noTrial.m" : "pv.e.noTrial") };
}
function lsGet(k) { try { return localStorage.getItem(k); } catch (_) { return null; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* noop */ } }
/* 回合結束:有登入就重讀一次 account_status(一次;試用剛到期、餘額剛用完都只有這裡看得到——之前只在進工作頁、
   重登、回前景時讀,「餘額夠了」會講在已經沒錢的時候,試用到期那一則也永遠出不來)。卡用這一份。
   這一輪要出資料卡而讀不到時,問一次登入狀態:401 那種要畫登入失效,不是「查不到」 */
async function dataTurnEnd() {
  if (hasToken) {
    const fresh = await window.blave.accountStatus().catch(() => null);
    if (fresh && hasToken) { acctSet(fresh); acctPaint(); }
    else if (hasToken && (turnDataCode || turnCards.includes("data-access"))) await authSync();
  }
  maybeDataCard();
  if (typeof p3TurnEnd === "function") p3TurnEnd();   // 改價 v3:額度快用完、改從錢包扣、已自動儲值
}
/* 那張卡的字跟著最新的帳號狀態走,拿到資料之後也不放手:餘額又用完了要換回儲值那一句,不能停在「餘額夠了」。
   按了〔再送一次〕才放手(那之後的事由下一輪自己講)。同一句不重設(role 會重唸)。
   ERR005 的卡(_relogin)重新登入成功前不換成〔再送一次〕:account_status 照樣說有資料,.env 那把 key 卻已經被撤 */
function dataCardSync(s) {
  if (!dataCard) return;
  const card = dataCard, ready = hasData(s) && !card._relogin;
  // 那一輪做過會改東西的步驟:資料補上了也只換字、不給〔再送一次〕(整句重跑會把那些步驟再做一次)
  const mk = () => { const st = ready ? (card.rec && card.rec.changed ? { calm: true, text: dataReadyText(s) } : resendState(card, () => dataReadyText(s))) : dataCardState();
    if (ready && st.on) { const go = st.on; st.on = async () => { if (running) { busySendTell(); return; } if (!recCan(card.rec)) return; if (dataCard === card) dataCard = null; await go(); }; }
    return st; };
  const now = mk(), key = JSON.stringify([now.text, now.sub || null, now.label || null]);
  if (dataCard._key === key) return;
  dataCard._key = key;
  dataCard.set(sysLz(mk));
  // 資料補上了、這張卡又沒有〔再送一次〕可按(做過會改東西的步驟、沒有原句):到這裡就放手。不放的話它一直算「這條分頁有資料卡」,
  // 之後別輪結束去付款會拿到自動接續的記號
  if (ready && !now.on) dataCard = null;
  // data_card_shown(0.1.52):那兩態真的畫上去才送,換語言重畫(mk 重跑)不經這裡;同日同值主行程去重
  if (now.shown) { const state = now.shown; trackEvent("data_card_shown", { state }); }
  // 登入那兩態的鈕可能在登入等待中才長出來(鈕字是取消等待):記原字,planLogin 收尾才換得回來(稽核 r2 S2)
  const b1 = card.b1;
  if (b1) { if (!ready && (!hasToken || card._relogin || authRevoked())) b1.dataset.signin = t(hasToken ? "fault.authBtn" : "pv.signin"); else delete b1.dataset.signin; }
}
/* 出卡:runtime 的 card chunk(turnDataCode)為主,模型寫的記號保底。err007 而重讀後拿得到資料 → 不出(比對錯了也不會叫拿得到資料的人去看方案);
   err005 一律出登入失效那態,不看重讀結果 */
function maybeDataCard() {
  const code = turnDataCode;
  if (!code && !turnCards.includes("data-access")) return;
  if (typeof frNoDataCard === "function" && frNoDataCard()) return;   // 首開・上網找那條對話:用戶選了不綁卡的路,不出綁卡卡片(spec first-run-one-answer §7 第 4 點)
  if (turnFaulted || creditCards.length || (acctCard && acct && !acct.can_run)) return;
  if (code === "err007" && hasData(acct)) return;
  const relogin = code === "err005", cls = !hasToken || relogin || authRevoked() ? "login" : "plan";
  if (dataCardSessions.has(sessionId + ":" + cls)) return;
  dataCardSessions.add(sessionId + ":" + cls);
  trackFeature(code ? "data_card_rt" : "data_card_tag");
  dataCard = faultCard();
  // 綁這一輪的記錄;這張卡回合結束後才問到帳號狀態、才畫:同一輪的回合失敗卡已經在畫面上就排到它前面(回合結束才畫的卡在上)
  dataCard.rec = turnRec;
  if (turnRec.kfEl && turnRec.kfEl.parentNode === dataCard.el.parentNode) turnRec.kfEl.before(dataCard.el);
  dataCard._relogin = relogin;
  dataCardSync(acct);   // 卡出來的那一刻帳號已經拿得到資料(剛儲值):直接是〔再送一次〕
}

/* ── 設定 › 雲端方案(設計師定稿)──────────────────────────
   一頁講完:狀態 → 「不啟動也能用」→ 內含三條 → 計費 → 底列常駐「存在就扣」+ 鈕。
   數字全部來自 account_status 與報價(trial_free_until、next_charge_twd、自動儲值門檻),這裡不寫死。
   開通走改價 v3 的付款框(planv3.js,動錢的 IPC 只有 plan3-*);停用 / 刪除主機是破壞性的,留在網頁,這裡只給連結。 */
const PLAN_POLL_MS = 20000, PLAN_SLOW_MS = 15 * 60 * 1000;
let planSlowSaid = false;
let planErr = null, planSince = 0, planTimer = null, planWas = null, planDoneSaid = false, planDonePending = false;
const planState = () => (acct && acct.plan && acct.plan.state) || "none";
const planWebUrl = () => "https://blave.org/agent/" + LANG;
/* 方案期限一律講台北時間(同網頁、通知信的數字):方案狀態橫幅的時刻(renderer/planbanner.js)與終止主機那一天(planVars 的 gu)用這一支。
   回 { year, month, day, hour, minute }(都補零);機器事件的時間戳照舊用本機時區 */
const TPE_FMT = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
function tpeParts(ms) { const o = {}; TPE_FMT.formatToParts(new Date(ms)).forEach((x) => { o[x.type] = x.value; }); return o; }
// tpe = 照台北時間取月日(方案期限);沒帶 = 本機時區。自己帶格式、不借 tpeParts:這一支被幾支測試單獨切出來跑
function planDate(iso, tpe) {
  const d = new Date(iso); if (isNaN(d)) return "";
  const z = tpe ? { timeZone: "Asia/Taipei" } : {}, part = (o) => new Intl.DateTimeFormat("en-US", Object.assign(o, z)).format(d);
  return LANG === "zh" ? part({ month: "numeric" }) + " \u6708 " + part({ day: "numeric" }) + " \u65e5" : part({ month: "short", day: "numeric" });
}
/* 沒登入時的數字(試用天數、AI 額度、驗證金、Starter 月價)來自 api 的公開價目端點;拿不到就用不帶
   數字的退化句,不寫死。登入後一律以 account_status 為準。 */
let pub = null, pubAt = 0;
async function pubLoad() {
  if (pub && Date.now() - pubAt < 3600000) return pub;
  try { const r = await window.blave.publicPricing(); if (r && r.trial) { pub = r; pubAt = Date.now(); if (typeof pbnPaint === "function") pbnPaint(); } }   // 方案狀態橫幅 en 的換算括號要手訂價表
  // 主行程還沒有這支、或離線:用退化句
  catch (_) { pub = null; }
  return pub;
}
// 方案制的價句是「每 {pd} 天 {p} TWD」:公開價目還沒回來時兩個值可能缺,缺一個整句不出(字面的 {pd} 不能上畫面)
function pvPriced(key, v) {
  return !!v.p && (!/\.m$/.test(key) || !!v.pd);
}
function planVars() {
  const s = acct || {}, pl = s.plan || {}, tr = (pub && pub.trial) || {}, pp = (pub && pub.plan) || {}, dp = s.data_paths || {};
  const raw = (v) => (Number.isInteger(Number(v)) && Number(v) > 0 ? Number(v) : null);
  const num = (v) => (Number(v) > 0 ? Number(v).toLocaleString("en-US") : "");
  const until = pl.trial_free_until ? new Date(pl.trial_free_until) : null;
  const left = until && !isNaN(until) ? Math.ceil((until - Date.now()) / 86400000) : 0;
  /* 開通價:電腦版的 /plan/start 固定開 Linux Starter,所以方案制讀 Starter 的價(data_paths、公開價目),不讀 plan.monthly
     (那是「目前階」的月費,主機刪了而方案是 Premium 的人會印錯);切換前照舊 plan.monthly 為先 */
  const mo = planMo();
  /* 改價 v3:登入者的價格一律讀 /plan/quote(p3Prices;沒有才退 public_tiers.plan.v3,都沒有就不寫價)。
     public_tiers 不分人、試辦期間照舊回舊價;data_paths／starter_monthly／plan.monthly 為了舊外殼維持 Linux 基本合計 1,440(契約 4.2),都不能拿來講 888 */
  const v3 = typeof p3Live === "function" && p3Live() ? p3Prices(typeof P3 !== "undefined" ? P3.q : null, pub && pub.plan ? pub.plan.v3 : null) : null;
  const pr = v3 ? v3.monthly : raw(mo ? dp.cloud_plan_monthly_from || (pub && pub.starter_monthly) || s.starter_monthly : pl.monthly || s.starter_monthly || (pub && pub.starter_monthly));
  const yr = v3 ? v3.annual : raw(dp.cloud_plan_annual_from || (pub && pub.starter_annual));
  // 運行列講的是下一期:已排月↔年切換時標籤跟著 next_cycle,金額是 next_charge_twd;內部帳號(free)不講金額
  const cy = ["monthly", "annual"].includes(pl.next_cycle || pl.cycle) ? pl.next_cycle || pl.cycle : "";   // 帳號已有的週期(試用中選過的);沒有就空
  const cyc = cy === "annual" ? "annual" : "monthly";
  // v3:下一期只認伺服器照 next_tier 算好的 next_charge_twd(plan.monthly／annual 是方案列舊階的價);讀不到不寫(下一期可能含主機,不能退回 888;稽核 B7)
  const x = pl.next_charge_source === "free" ? "" : v3 ? num(pl.next_charge_twd) : num(pl.next_charge_twd) || num(cyc === "annual" ? pl.annual : pl.monthly);
  /* 外語面幣別(canon pricing §2.2):{fx} 跟著 {p}、{fxx} 跟著 {x}、{fxv} 跟著驗證金,是刷卡那一筆的換算括號;{ph} {ccy} 是方案價(手訂外幣價,表上沒有照寫 TWD)。
     zh 的字串不帶這幾個佔位,畫面不變 */
  const xRaw = x ? Number(String(x).replace(/,/g, "")) : null, hand = typeof p3Hand === "function" ? p3Hand(pr) : null;
  const fx = (n) => (typeof p3FxHand === "function" ? p3FxHand(n) : "");
  const vRaw = raw(v3 ? v3.verify || s.verify_amount : s.verify_amount || tr.verify_amount);
  return { p: num(pr), fx: fx(pr), fxx: fx(xRaw), fxv: typeof fxParen === "function" ? fxParen(fxByRate(vRaw)) : "", ph: hand ? String(hand) : num(pr), ccy: hand ? t("lib.currency") : "TWD", h: num(pl.hourly || (pub && pub.starter_hourly)), m: num(pl.stop_below),
    a: num(s.auto_topup_min || tr.auto_topup_min), b: num(s.bind_min_topup || s.min_topup),
    v: num(s.verify_amount || tr.verify_amount), t: s.trial_days || tr.days || "", q: num(s.trial_ai_credit || tr.ai_credit),
    top: num(s.auto_topup_amount || tr.auto_topup_amount), r: num(s.data_hourly),
    d: left > 0 ? planDate(pl.trial_free_until, true) : "", n: left > 0 ? left : 0,
    pr, yr, y: num(yr), vf: v3 ? num(v3.verify) || num(s.verify_amount) : "", k: num(s.annual_pay_months || pp.annual_pay_months), yd: num(pp.annual_period_days), pd: num(pp.period_days), g: num(s.grace_days || pp.grace_days),
    c: t(cyc === "annual" ? "plan.cyc.annual" : "plan.cyc.monthly"), x, cy,
    u: pl.paid_until ? planDate(pl.paid_until, true) : "", gu: pl.grace_until ? planDate(pl.grace_until, true) : "",
    tier: planTierLabel(),
    name: cur === "codex" ? "Codex" : cur === "apikey" ? (MP.provider || t("ak.row")) : "Claude Code" };
}
/* 開通頁規格列在公開價目的那一筆;拿不到回 null,那一格不畫。own = 讀他自己那一階(扣款失敗、方案有效)。
   其餘一律 Starter,跟旁邊的開通價同一階:方案結束列還在,他的 tier 可能是 Premium,配 Starter 價就對不上 */
function planSpec(own) {
  const tier = (own && acct && acct.plan && acct.plan.tier) || "linux_starter", x = ((pub && pub.tiers) || []).find((r) => r.tier === tier);
  return x && x.vcpu && x.ram_gb ? { tier, label: x.label, vcpu: x.vcpu, ram: x.ram_gb } : null;
}
// 啟動鈕按不按得下去:方案制只要有月價(時價是 null);切換前照舊要月價與時價都有(確認框兩個都講)
// v3 的開通鈕開付款框、價在框裡讀報價,不必等這一格有數字
const planPriceOk = (v) => ((typeof p3Live === "function" && p3Live()) || (planMo() ? !!v.pr : !!(v.p && v.h)));
// 方案扣款失敗中(api plan.failing)。停機不一定是沒付款:用戶也能在網頁自己停機,那時不能講「未付款」、不給付款鈕
const planFailing = () => !!(acct && acct.plan && acct.plan.failing === true);
// 方案照常會自動續扣:沒在寬限、沒取消、不是團隊代付、沒有不扣款的原因。五欄都要有、都對才算,少一欄(舊 api)或讀不到帳號就不算
const planAutoRenew = () => { const p = acct && acct.plan; return !!p && p.active === true && p.failing === false && p.cancel_at_period_end === false && p.no_auto_payment === null && p.paid_by_team === null; };
// 方案列的到期日還沒過(paid_until 在未來):期內刪機、到期停機都看它
const planPaidAhead = () => { const u = acct && acct.plan && Date.parse(acct.plan.paid_until); return !!u && u > Date.now(); };
// 方案已取消、而且到期了:不會續約,寬限期滿刪機
const planEnded = () => !!(acct && acct.plan && acct.plan.cancel_at_period_end && acct.plan.paid_until && !planPaidAhead());
// 試用中(方案制、試用結束日在未來)/ 試用已取消:api 把 trial_cancel_at_end 與 plan.cancel_at_period_end 一起寫、一起清,兩個都看是為了舊 api
const planTrialOn = (v) => planMo() && v.n > 0;
const planTrialCx = (v) => planTrialOn(v) && !!(acct && (acct.trial_cancel_at_end === true || (acct.plan && acct.plan.cancel_at_period_end)));
// 方案階名:對外一律「Linux 基本」這組(pricing §2.2;p3.tier.*);認不得的 tier 才用 api 的 label(Linux Starter),再沒有就從 tier 拼(linux_starter → Linux Starter),不印空括號
const planTierLabel = () => { const pl = (acct && acct.plan) || {}; if (typeof P3_HOST !== "undefined" && P3_HOST.indexOf(pl.tier) >= 0) return p3Tier(pl.tier); return pl.label || String(pl.tier || "").split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" "); };
/* 停機的原因(方案頁與雲端下單頁同一套):fail 扣款失敗 / ended 取消後到期 / self 方案有效、用戶自己停的 /
   hourly 切換前、或切換後還沒建方案列的 legacy 機器(舊制:餘額低於門檻停機) */
function planStopKind() {
  if (!planMo() || !(acct && acct.plan && acct.plan.paid_until)) return "hourly";
  return planFailing() ? "fail" : planEnded() ? "ended" : "self";
}
function planOpen() { setOpen().then(() => setCat("plan")); }
// 主機運行中那格的主鈕:關設定、切到雲端視角(走切換器同一個守門入口 envSwitchGuarded,trade.js);不外開網頁
function planToCloud() { setClose(); envSwitchGuarded("cloud"); }
/* 這一頁現在是哪一格(設計師 v3 的狀態表)。登入是帳號的事、換 AI 是引擎的事:這裡只看有沒有登入與帳號
   狀態,不看 cur(cur 只決定試用說明第一句寫「AI 照用你的…」還是「另有 AI 額度」)。 */
/* 登入狀態(單一來源 = 主行程 authState;雲端狀態回 REVOKED／NO_APP_SECRET 也算):帳號與方案、公開連結、雲端分頁同一句「登入已失效，請重新登入。」+ 登入鈕 */
const AUTH = { revoked: false };
async function authSync() { let s = null; try { s = typeof window.blave.authState === "function" ? await window.blave.authState() : null; } catch (_) { s = null; } AUTH.revoked = s === "revoked"; return AUTH.revoked; }
function authRevoked() {
  const c = typeof TR_BAGS !== "undefined" && TR_BAGS.cloud.st ? TR_BAGS.cloud.st.cloud : null;
  return !!hasToken && (AUTH.revoked || !!(c && (c.code === "REVOKED" || c.code === "NO_APP_SECRET")));
}
function planView() {
  if (!hasToken) return "out";
  if (typeof authRevoked === "function" && authRevoked()) return "revoked";
  if (!acct) return "unknown";
  const st = planState();
  if (st !== "none") return st;                                   // starting / running / stopped
  const da = dataAccessOf(acct);
  if (planMo()) {
    // 方案制:試用中 → 試用;否則看資料:方案有效、API 方案含資料、扣款失敗、沒有方案
    if (planVars().n > 0) return "trial";
    // 方案有效、名下沒有主機(電腦版只開方案,或期內刪了主機):資料已含,要雲端主機到網站開
    const pl = acct.plan || {};
    if (pl.tier && planPaidAhead() && !planEnded()) return "planOn";
    if (da === "included") return "included";
    /* has_card 跟 can_run 脫鉤後,付了方案沒綁卡(加密貨幣付款)、Studio API 方案的人也是 has_card=false 又有試用資格:
       綁卡試用只給沒有方案的人,跟資料卡／策略庫／歡迎頁同一個守門 */
    if (da === "plan_required" && acctOffer(acct)) return "offer";
    return da === "payment_failed" ? "payFail" : "plan";
  }
  if (da === "billed") return "billed";                           // 沒綁卡但有餘額也付得起:不叫他去綁卡
  if (acctNoCard(acct)) return acct.trial_eligible ? "offer" : "noTrial";
  if (planVars().n > 0) return "trial";
  if (da === "none") return "none";
  return da === "included" ? "included" : "plan";                 // plan = 舊 api(沒有 data_access)且不含資料
}
/* 帳號與方案那一格的狀態列 [點的樣式, 字](設計師 v3 的狀態表);設定 › 帳號與方案的標頭與左下選單「帳號與方案」的列尾共用(spec first-strategy-sidebar §A4)。
   沒有狀態列的那幾格(out、revoked、unknown、offer、noTrial)回 null */
function planStateOf(view, v) {
  v = v || planVars();
  const tOn = planTrialOn(v), tCx = planTrialCx(v);
  if (view === "trial") return ["on", t(acct && acct.trial_cancel_at_end === true ? "pv.st.trialCancelled" : "pv.st.trial", v)];
  if (view === "plan") return ["", t(planMo() ? "pv.st.noPlan" : "pv.st.none")];
  if (view === "included" || view === "billed") return ["on", t("pv.st.ok")];
  if (view === "none") return ["bad", t("pv.st.noData")];
  if (view === "payFail") return ["bad", t("pv.st.payFail")];
  if (view === "planOn") return ["on", t("pv.st.planOn")];
  if (view === "starting") return ["busy", t("pv.st.starting")];
  if (view === "running") return ["on", tCx ? t("pv.st.trialCancelled", v) : tOn ? t("plan.st.runningTrial", v) : t("plan.st.running")];
  if (view === "stopped") {
    const k = planStopKind();
    return ["bad", k === "fail" ? t("plan.st.stoppedPlan") : k === "ended" ? t("plan.st.ended") : k === "self" ? (tOn && !tCx ? t("plan.st.stoppedTrial", v) : t("side.stopped"))
      : t("plan.st.stoppedNoAmt")];
  }
  return null;
}
// 選單列尾只要方案那一段;主機狀態在設定 › 帳號與方案看(en「Trial · 3 days left · machine running」在 76px 欄會截掉天數,設計稽核 0157 S3)
function planStateText() {
  if (!sideBooted) return "";
  const view = planView(), v = planVars();
  if (view === "running") return planTrialCx(v) ? t("pv.st.trialCancelled", v) : planTrialOn(v) ? t("pv.st.trial", v) : t("pv.st.planOn");
  const s = planStateOf(view, v); return s ? s[1] : "";
}
// 選單列尾的短字(spec sidebar-row-0160 §2.1):選單 240 寬放得下;完整那句(planStateText)進 title
function planStateShort() {
  if (!sideBooted) return "";
  const view = planView(), v = planVars();
  if (view === "trial") return t(acct && acct.trial_cancel_at_end === true ? "am.st.ends" : "side.trial", v);
  if (view === "running") return planTrialCx(v) ? t("am.st.ends", v) : planTrialOn(v) ? t("side.trial", v) : t("pv.st.planOn");
  if (view === "stopped") return t("side.stopped");
  return planStateText();
}
let planLoginBusy = false, planLastView = null;
function planPaint() {
  if (typeof envPlanChanged === "function") envPlanChanged();   // 開通頁跟著同一份狀態重畫(trade.js);放最前面:下面有提早 return
  const box = $("set-plan-main"); if (!box) return;   // 只畫帳號與方案那一區段;同頁的公開連結(#set-shares)是 shlPaint 的
  // 登入回來、狀態還在查:留著上一格,查完(或失敗)那次重畫才換——不閃「查不到」
  if (hasToken && !acct && acctPending && box.firstChild) return;
  const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };
  const btn = (cls, label, on, dis) => { const b = el("button", cls, label); b.type = "button"; b.disabled = !!dis; if (on) b.addEventListener("click", on); return b; };
  const focusId = document.activeElement && box.contains(document.activeElement) ? document.activeElement.dataset.k : null;
  box.textContent = "";
  const v = planVars(), view = planView(), hasNum = !!(v.t && v.p), mo = planMo(), trialCx = !!(acct && acct.trial_cancel_at_end === true);
  const sc = el("div", "plan-scroll"), foot = el("div", "plan-foot");
  /* 最上面一組(.plan-id,底下一條細線):帳號列(登入狀態;已登入才有「登出」文字鈕)→ 訊息格 → Blave 餘額列。
     主行程拿不到 Blave 帳號的 email(那裡的 email 是 Claude Code 的),值先寫「已登入」;之後 account_status 帶得回 email 再換。
     訊息格 #acct-hint 只有這裡寫,只放共用那一則(登出時伺服器那顆沒撤成);「瀏覽器已開啟…」在頁尾鈕的左邊,不放兩次。
     餘額列:沒登入整列不出(沒有帳號就沒有餘額);讀不到畫「—」 */
  { const id = el("div", "plan-id"), who = el("div", "plan-bal");
    const rv = typeof authRevoked === "function" && authRevoked();
    who.append(el("span", "l", t("acct.lbl")), el("span", "v" + (hasToken && !rv ? "" : " na"), t(!hasToken ? "acct.signedOut" : rv ? "acct.revoked" : "acct.signedIn")));
    if (hasToken) { const out = btn("btn-quiet", t("acct.out"), (e) => acctOutAsk(e.currentTarget)); out.id = "set-acct-btn"; out.dataset.k = "acct-out"; who.append(out); }
    const hint = el("p", "cn-hint"); hint.id = "acct-hint"; hint.hidden = !HINT;
    hintFill(hint);
    id.append(who, hint);
    const teamPay = typeof teamPayer === "function" && teamPayer();   // 團隊主機的成員:AI 與方案由團隊付,錢包這一列不出(renderer/team.js)
    if (hasToken && !teamPay) {
      const n = balNow(), row = el("div", "plan-bal"), val = el("span", "v" + (n ? "" : " na"), n ? n + " " + (typeof fxOn === "function" && fxOn() ? t("lib.currency") : "TWD") : "—");
      if (!n) { val.title = t("plan.balNa"); val.setAttribute("aria-label", t("plan.balNa")); }
      const v3 = typeof p3Live === "function" && p3Live();
      row.append(v3 ? p3BalLabel() : el("span", "l", t("plan.bal")), val);
      // 自動儲值的開關只在網站:有卡就給出口(關著的人也要回得去打開;spec auto-topup-reminder E4)
      if (v3 && acct && !acctNoCard(acct)) { const go = btn("btn-quiet hit44dn", t("p3.set.topupWeb"), () => { trackFeature("acct_topup_web"); window.blave.openExternal(billWebUrl("#agent-card")); }); go.dataset.k = "acct-topup-web"; row.append(go); }
      id.append(row);
    }
    // 餘額列正下方:自動儲值短句(錢包的事,餘額列是它最近的家;account_status 沒有自動儲值開關旗標,金額有就出)。沒卡的人不出:沒有卡可刷,綁卡那格的底列會講
    // 改價 v3:本期 AI 額度與超額;自動儲值收進餘額標籤的 tooltip(p3BalLabel)
    if (!teamPay && !(typeof p3PlanRows === "function" && p3PlanRows(id)) && hasToken && v.a && v.top && !acctNoCard(acct)) id.append(el("p", "plan-fine", t("plan.topupShort", typeof fxOn === "function" && fxOn() ? { a: fxWallet(Number(acct.auto_topup_min || ((pub && pub.trial) || {}).auto_topup_min)), b: v.top, fx: fxParen(fxByRate(Number(acct.auto_topup_amount || ((pub && pub.trial) || {}).auto_topup_amount))) } : { a: v.a, b: v.top })));
    sc.append(id); }
  // 團隊主機的成員(設計 team-mvp-d0 v2 §四):方案、Blave AI、雲端主機三列;錢包、儲值、綁卡、自動儲值、升級、年繳整頁拿掉
  if (typeof teamPlanRows === "function" && teamPlanRows(sc)) { box.append(sc); return; }
  const ext = (u) => () => window.blave.openExternal(u);
  const slow = view === "starting" && planSince && Date.now() - planSince > PLAN_SLOW_MS;
  if (slow && !planSlowSaid) { planSlowSaid = true; srSay(t("plan.err.slow")); }   // 錯誤列每次重畫都是新節點,讀屏靠這裡念一次
  if (!slow) planSlowSaid = false;
  const err = slow ? { key: "plan.err.slow", calm: true } : planErr;

  // 每一格:狀態點(有才出)/ 標題句 / 說明 / 鈕上方那行 / 鈕左小字 / 鈕
  const offerLead = () => (cur === "blave" ? t("pv.d.offer.blave", v) : t("pv.d.offer.cli", v));
  /* 方案制的未登入／綁卡那格(設計師 D 版):標題只講試用,說明句換成三條(資料、雲端主機、AI 額度;額度拿不到那條不出),
     「AI 照用你的」那個保證搬到未登入的鈕左小字(pv.w.out.cli)。切換前照舊:標題「送 {t} 天資料」+ 說明句 + 按小時那句 */
  const offerH = mo ? (v.t ? "pv.h.offer.m" : "pv.h.offerNoNum.m") : hasNum ? "pv.h.offer" : "pv.h.offerNoNum";
  const offerList = () => [t("pv.offer.li.data")].concat((typeof p3Live === "function" && p3Live()) ? [] : [t("pv.offer.li.server")]).concat(v.q ? [t("pv.offer.li.ai", v)] : []);
  const tOn = planTrialOn(v), tCx = planTrialCx(v), pl = (acct && acct.plan) || {};
  // 試用結束扣的是下一期的金額與週期(next_cycle / next_charge_twd):試用中改成年繳的人不能印 Starter 月價＋每 30 天
  const tv = { ...v, p: v.x || v.p, fx: (v.x ? v.fxx : v.fx) || "", pd: (pl.next_cycle || pl.cycle) === "annual" ? v.yd : v.pd };
  // 已取消的方案制試用不扣第一期:扣款那句不能出(QA 0158 P1-2);結束日在狀態列、不收第一期在鈕上方那行
  const trialLead = () => (mo ? (trialCx ? "" : t(tv.pd ? "pv.d.trial.m" : "pv.d.trial.mNoNum", tv)) : t(pvK("pv.d.trial"), v));
  /* 有主機的試用戶(spec desktop-trial-with-machine §3–4):主機格照舊是主機格,試用加在狀態列與鈕上方那行;鈕不增加,第一顆(安靜)換成
     取消／恢復試用(與〔前往網頁管理〕去同一頁)。到期不會扣的人(no_auto_payment、內部帳號)與沒卡又付不出的人(none)沒有「取消」可做 → null,維持原鈕 */
  const trialBtn = () => (tCx ? btn("btn-quiet", t("plan.trialResume"), () => { trackFeature("trial_resume_web"); window.blave.openExternal(planPayUrl()); })
    : pl.no_auto_payment || pl.next_charge_source === "free" || pl.next_charge_source === "none" ? null
    : btn("btn-quiet", t("plan.trialCancel"), () => { trackFeature("trial_cancel_web"); window.blave.openExternal(planPayUrl()); }));
  /* v3 試用格(spec host-card-relayout D1;Wei 11-20):頭是方案名＋試用徽章＋扣款那一列(p3TrialHead),鈕上方只一行「開雲端主機會結束試用」
     (Wei 11-23 Q1:續扣與今天付多少交給加購框,框裡 p3.h.next／p3.h.trialEnd 已經寫了),
     〔到網站取消／恢復試用〕緊接在倒數徽章後面,鈕列只剩〔開雲端主機〕。到期不會扣的人(trialBtn 為 null)沒有扣款列與續扣句 */
  const t3 = view === "trial" && typeof p3TrialV3 === "function" && p3TrialV3() ? trialBtn() : null;
  if (t3) t3.dataset.k = "trial:head";   // 重畫後焦點還得回來(planPaint 底下照 dataset.k 找)
  const t3Charge = !!t3 && !tCx;
  const V = {
    out:      { h: offerH, lead: mo ? "" : hasNum ? offerLead() : t(pvK("pv.d.noPrice")), list: mo ? offerList() : null, rule: hasNum && pvPriced(pvK("pv.f.out"), v) ? t(pvK("pv.f.out"), v) : "",
                wait: planLoginBusy ? t("pv.w.waiting") : t(mo && cur !== "blave" ? "pv.w.out.cli" : "pv.w.out"),
                acts: [planLoginBusy ? btn("btn-out", t("oauth.cancel"), planLogin) : btn("btn-fill", t("pv.signin"), planLogin)] },
    unknown:  { h: "pv.h.unknown", lead: t("pv.d.unknown"), acts: [btn("btn-out", t("plan.recheck"), () => acctCheck())] },
    // 登入已失效(token 被撤／過期):不是網路問題,也不是「已登入」——同一句 + 登入鈕
    // 帳號列已經寫「登入已失效」:卡片標題只講要做什麼、不再加說明句(設計最終稽核:同一畫面別講三次)
    revoked:  { h: "pv.h.revoked", lead: "", acts: [planLoginBusy ? btn("btn-out", t("oauth.cancel"), planLogin) : btn("btn-fill", t("fault.authBtn"), planLogin)] },
    offer:    { h: offerH, lead: mo ? "" : offerLead(), list: mo ? offerList() : null, rule: pvCardFoot("offer", v),
                acts: [btn("btn-fill", typeof p3Live === "function" && p3Live() ? (v.t ? p3T("p3.a.okTrial", { t: v.t }) : t("p3.a.okTrialNoNum")) : t("plan.addCard"), () => bindGo("bind_set"))] },
    noTrial:  { h: pvK("pv.h.billed") === "pv.h.billed" ? "pv.h.billed" : "pv.h.plan", lead: !mo || pvPriced("pv.d.noTrial.m", v) ? t(pvK("pv.d.noTrial"), v) : "", rule: pvCardFoot("noTrial", v), wait: (typeof p3Live === "function" && p3Live()) ? "" : t(pvK("pv.w.noTrial")), acts: [btn("btn-fill", t("plan.addCard"), () => bindGo("bind_set"))] },
    /* 試用中:取消／恢復試用在網站用量頁(電腦版沒有寫入端點,外開)。已取消(api trial_cancel_at_end):狀態講哪天結束;
       方案制講到期不收第一期,切換前講到期不轉成方案、之後照目前的計費——兩種時期各自是真話 */
    trial:    typeof p3TrialV3 === "function" && p3TrialV3() ? { head: p3TrialHead(v, tCx, t3Charge, t3), say: t("p3.a.title") + " · " + v.c,
                          rules: [t("p3.f.trialEnds")],
                          acts: [btn("btn-out", t("p3.h.title"), cloudWebGo)] }
            : trialCx ? { h: "pv.h.ready", lead: trialLead(), rule: t(mo ? "pv.f.trialCancelled.m" : "pv.f.trialCancelled", v),
                          acts: [btn("btn-quiet", t("plan.trialResume"), () => { trackFeature("trial_resume_web"); window.blave.openExternal(planPayUrl()); }), mo ? btn("btn-out", t((typeof p3Live === "function" && p3Live()) ? "p3.h.title" : "plan.cloudWeb"), cloudWebGo) : btn("btn-out", t("plan.start"), planAsk, !planPriceOk(v))] }
                      : { h: "pv.h.ready", lead: trialLead(), rule: t((typeof p3TrialV3 === "function" && p3TrialV3()) ? "p3.f.trial" : mo ? "pv.f.trial.m" : "pv.f.trial", v),
                          acts: [btn("btn-quiet", t("plan.trialCancel"), () => { trackFeature("trial_cancel_web"); window.blave.openExternal(planPayUrl()); }), mo ? btn("btn-out", t((typeof p3Live === "function" && p3Live()) ? "p3.h.title" : "plan.cloudWeb"), cloudWebGo) : btn("btn-out", t("plan.start"), planAsk, !planPriceOk(v))] },
    plan:     mo ? { h: "pv.h.plan.m", lead: pvPriced("pv.d.plan.m", v) ? t("pv.d.plan.m", v) : "", rule: t("pv.f.plan.m", v),
                     acts: [btn("btn-quiet", t("pv.apiPlan"), apiPlanGo), btn("btn-fill", t("plan.startM"), planAsk, !planPriceOk(v))] }
                 : { h: "pv.h.plan", lead: t("pv.d.plan", v), rule: t("pv.f.plan", v), acts: [btn("btn-fill", t("plan.start"), planAsk, !planPriceOk(v))] },
    // 方案制的 included 是 API 方案或 legacy 機器戶:資料已含,要雲端主機到網站開
    // v3(設計 v3-included-state-2026-11-19):資料已含的人只剩「要不要全天候跑」這個決定;有試用資格多一顆安靜的〔綁卡試用 14 天〕開 Agent 方案框
    included: mo && (typeof p3Live === "function" && p3Live()) ? { h: "pv.h.ready", lead: t("pv.d.included.v3"),
                     acts: [acctOffer(acct) ? btn("btn-quiet", acct.trial_days ? p3T("p3.a.okTrial", { t: acct.trial_days }) : t("p3.a.okTrialNoNum"), () => bindGo("bind_set")) : null, btn("btn-out", t("p3.h.title"), cloudWebGo)].filter(Boolean) }
            : mo ? { h: "pv.h.ready", lead: t("pv.d.included.m"), acts: [btn("btn-out", t("plan.cloudWeb"), cloudWebGo)] }
                 : { h: "pv.h.ready", lead: t("pv.d.included", v), rule: t("pv.f.plan", v), acts: [btn("btn-out", t("plan.start"), planAsk, !planPriceOk(v))] },
    // 切換前:沒有主機、按有用到的整點小時付資料:資料的事講在前面,主機退到「要全天候自動執行才需要」(spec-data-without-machine-flow §4 / §5)
    billed:   { h: "pv.h.billed", lead: v.r ? t("pv.d.billed", v) : t("pv.d.billedNoNum"), rule: v.h ? t("pv.f.billed", v) : "",
                acts: [btn("btn-quiet", t("pv.usage"), ext(usageUrl())), btn("btn-out", t("plan.start"), planAsk, !planPriceOk(v))] },
    // 切換前付不出這一小時:唯一的主鈕是儲值;主機降成安靜文字鈕——這一刻推銷一台更貴的東西是錯的
    none:     { h: "pv.h.none", lead: v.r ? t("pv.d.none", v) : t("pv.d.noneNoNum"),
                acts: [btn("btn-quiet", t("plan.start"), planAsk, !planPriceOk(v)), btn("btn-fill", t("fault.noCreditBtn"), () => bindGo("topup_set"))] },
    // 方案扣款失敗、名下沒有主機(例如主機刪了、方案還在):出口是網站方案頁重新付款。沒綁卡的人沒有卡可重刷,講每天看錢包
    payFail:  { h: "pv.h.payFail", lead: t(acctNoCard(acct) ? "pv.d.payFailNoCard" : "pv.d.payFail"), acts: [btn("btn-fill", t("plan.repay"), planRepay)] },
    // 方案有效、沒有雲端主機:資料已含(電腦版也能用);雲端主機到網站開(電腦版只開方案,不建主機)
    planOn:   { h: "pv.h.ready", lead: (typeof p3Live === "function" && p3Live()) ? t("p3.d.planOn") : t("pv.d.planOn", { tier: planTierLabel(), u: v.u }),
                // 這一格是電腦版唯一看得到方案狀態的地方:底列講下次扣款(或已取消／扣款失敗;名下沒主機,講資料停不講刪機),取消與換卡在〔前往網頁管理〕;沒有非做不可的事,兩顆都不實心
                rule: mo ? planRunRule(v, true) : "", acts: [btn("btn-quiet", t("plan.manageStopped"), () => { trackFeature("plan_manage_web"); window.blave.openExternal(planPayUrl()); }), btn("btn-out", t((typeof p3Live === "function" && p3Live()) ? "p3.h.title" : "plan.cloudWeb"), cloudWebGo)] },
    // 啟動中通常一分鐘內就變 running:試用的揭露只加那一行,鈕等進了 running 才有
    starting: { h: "pv.h.starting", lead: t("pv.d.starting"), rule: tOn ? planRunRule(v) : "",
                acts: [view === "starting" && !slow ? btn("btn-fill", t("plan.starting"), null, true) : btn("btn-out", t("plan.recheck"), () => { planSince = Date.now(); acctCheck(); planPaint(); })] },   // 字跟著主機真的在啟動中(狀態列那格搬到 planStateOf)
    running:  { h: "pv.h.running", lead: "", rule: mo ? planRunRule(v) : t("pv.f.running", v),
                acts: [mo ? (tOn && trialBtn()) || btn("btn-quiet", t("plan.manageStopped"), ext(planPayUrl())) : btn("btn-quiet", t("plan.manage"), ext(planWebUrl())), btn("btn-out", t("plan.switchCloud"), planToCloud)] },
    stopped:  planStopKind() === "fail" ? { h: typeof pbnRestarts === "function" && pbnRestarts() ? "pv.h.stopped.m" : "pv.h.stopped.mKeep", lead: v.gu ? t("pv.d.stopped.m", v) : t("pv.d.stopped.mNoNum"),
                     acts: [btn("btn-quiet", t("plan.manageStopped"), ext(planPayUrl())), btn("btn-fill", t("plan.repay"), planRepay)] }
                 // 取消後到期被停:不會續約,寬限期滿刪機——講結束與刪機日,出口是網站恢復(api resume 會當場付一期)
                 : planStopKind() === "ended" ? { h: "pv.h.ended", lead: v.gu ? t("pv.d.ended", v) : t("pv.d.endedNoNum"),
                     acts: [btn("btn-fill", t("plan.resumeWeb"), planHostGo)] }
                 // 試用中自己停機:「這一期已付、到期照常續約」對一毛都沒付的人是錯話,換成試用版的標題與說明;鈕上方那行照 planRunRule
                 : planStopKind() === "self" ? (tOn ? { h: "pv.h.stopped.mOkTrial", lead: t("pv.d.stopped.mOkTrial"), rule: planRunRule(v),
                                                        acts: [trialBtn(), btn("btn-out", t("plan.resumeHostWeb"), planHostGo)].filter(Boolean) }
                                                    : { h: "pv.h.stopped.mOk", lead: t("pv.d.stopped.mOk"), acts: [btn("btn-quiet", t("plan.manageStopped"), ext(planPayUrl())), btn("btn-out", t("plan.resumeHostWeb"), planHostGo)] })
                 : { h: "pv.h.stopped", lead: t("pv.d.stopped", v),
                     acts: [btn("btn-quiet", t("plan.manageStopped"), ext(planWebUrl())), btn("btn-fill", t("plan.addCredit"), () => bindGo("topup_set"))] },
  }[view];

  if (view !== planLastView) { if (planLastView && !$("set-plan").hidden) srSay(V.say || t(V.h, v)); planLastView = view; }
  const S = V.head ? null : planStateOf(view, v);   // 有自己的頭(v3 試用格)的,狀態在徽章裡
  if (S) { const stEl = el("span", "plan-st " + S[0]); stEl.append(el("span", "dot"), el("span", null, S[1])); sc.append(stEl); }
  if (V.head) sc.append(...V.head); else sc.append(el("h6", null, t(V.h, v)));   // modal 內的標題用 h6(canon Type › 標題用法):跟框標題同級、不超過它
  if (V.lead) sc.append(el("p", "plan-lead", V.lead));
  if (V.list) { const ul = el("ul", "plan-list"); V.list.forEach((x) => ul.append(el("li", null, x))); sc.append(ul); }
  // 底列:錯誤(有才出)→ 鈕上方那行(這顆鈕會帶來的錢)→ 鈕左小字 + 鈕
  if (err) { const e = el("p", "plan-err" + (err.calm ? " is-calm" : "")); e.setAttribute("role", "status"); e.append(el("span", "fault-mark"), el("span", null, t(err.key))); foot.append(e); }
  if (V.rule) foot.append(el("p", "plan-rule", V.rule));
  (V.rules || []).forEach((x) => foot.append(el("p", "plan-rule", x)));
  const act = el("div", "plan-act");
  if (V.wait) act.append(el("span", "wait", V.wait));
  V.acts.forEach((b, i) => { b.dataset.k = view + ":" + i; act.append(b); });
  foot.append(act); box.append(sc, foot);
  // 重畫前焦點在這一頁的鈕上 → 還給同一顆(或現在的主鈕);那顆是 disabled 就退到左側的分類鈕——焦點掉到
  // BODY 的話 Esc 關不掉設定
  if (focusId) {
    const again = [...box.querySelectorAll("button")].find((b) => b.dataset.k === focusId) || act.lastElementChild;
    if (again && !again.disabled) again.focus();
    else { const catBtn = document.querySelector('.set-cat[aria-current="true"]'); if (catBtn) catBtn.focus(); }
  }
  // 從「看公開連結」來、焦點還在區段標題上:方案這一區段重畫後變高(登入後查到狀態)會把它推出畫面,再捲一次
  const shlH = $("shl-h"); if (shlH && document.activeElement === shlH) shlH.scrollIntoView({ block: "start" });
}
/* 方案頁的「登入 Blave」:只拿 token,**不改連線**(AI 照用他現在那個)。等待瀏覽器期間同一顆鈕變「取消」。 */
async function planLogin() {
  if (planLoginBusy) { window.blave.cancelOAuth(); return; }
  if (oauthPending) { oauthAgain(); return; }   // 別處(模型接入、登入失效卡、重新登入)開始的登入在等:重開同一頁
  setHint(null);                             // 上一則(例如離線登出「還要去補撤」)講的是上一次的事,不該活過這次登入
  planLoginBusy = oauthPending = true; planErr = null; planPaint(); waitChanged();
  trackFeature("login_click");
  let res = { ok: true };
  try { await oauthStart(LANG); hasToken = true; }
  // 取消或失敗:留在原地,這裡不報錯;原因回給呼叫端(策略庫要分取消與失敗)。token 換到之後的查帳號失敗不算登入失敗,所以分兩段
  catch (e) { planErr = null; const code = oauthCode(e); trackEvent("connect_failed", { kind: oauthFailKind(code) }); res = { ok: false, code }; }
  if (res.ok) {
    try { acct = null; balLast = null; if (typeof libInvalidate === "function") libInvalidate(); if (typeof teamReset === "function") teamReset(); if (typeof rptInvalidate === "function") rptInvalidate(); acctPaintAcct(); await acctCheck(); balLoad(); }
    catch (_) { planErr = null; }
  }
  planLoginBusy = oauthPending = false; planPaint(); waitChanged();
  // 等待中被畫成「取消等待」的外面那幾顆(signInLabel)換回原字:登入成功時呼叫端自己會重畫,取消／失敗沒有人重畫
  document.querySelectorAll("button[data-signin]").forEach((x) => { if (x.textContent === t("oauth.cancel")) x.textContent = x.dataset.signin; });
  if (typeof mgWhySignSync === "function") mgWhySignSync();
  return res;
}
/* 設定以外的「登入 Blave」(策略庫、資料卡、歡迎頁、分享框、公開連結):直接走 planLogin,不先開設定 › 帳號與方案再要他按一次。
   planLogin 只重畫設定頁與開通頁,所以等待中這顆鈕自己換成「取消等待」,再按一次就是取消。字不是「取消等待」的(分享框、
   等待中被重畫過的鈕、別處開始的登入)按了不取消:他看到的是「登入」,把同一個授權頁再開一次。
   還原前先看字還是不是「取消等待」:登入成功時呼叫端的狀態重畫(資料卡換〔再送一次〕)可能已經換過這顆鈕 */
async function planSignIn(b) {
  if (planLoginBusy || oauthPending) { if (b && b.textContent === t("oauth.cancel")) window.blave.cancelOAuth(); else oauthAgain(); return; }
  const was = b ? b.dataset.signin || b.textContent : null, p = planLogin();
  if (b) { b.dataset.signin = was; b.textContent = t("oauth.cancel"); if (typeof mgWhySignSync === "function") mgWhySignSync(); }
  const res = await p;
  if (b && b.isConnected && b.textContent === t("oauth.cancel")) b.textContent = was;
  return res;
}
/* 建設定外面的「登入 Blave」鈕:等待中被重畫(回合開始、換語言、換一支詳情)就直接畫成「取消等待」,按了取消同一次
   (同 planPaint、trade.js 雲端開通頁的做法;稽核 S1)。原字記在 data-signin,planLogin 收尾換回來 */
function signInLabel(b, label) { b.dataset.signin = label; b.textContent = planLoginBusy ? t("oauth.cancel") : label; return b; }
/* 雲端開通頁(切換前)的價格那一行:月價 + 時價(那時真的是每小時從餘額扣) */
/* 運行中／方案有效那格鈕上方那行(方案制),由上往下命中就停(spec desktop-trial-with-machine §5–6):扣款失敗 → 待開通 → 已取消 →
   到期日已過、第一期還沒扣到的空窗 → 試用但不會自動扣 → 下次扣不到 → 內部帳號 → 試用中 → 下次扣款。日期拿不到就整行不印,不猜日期。
   noServer = 名下沒主機(planOn):後果是資料停、方案結束,不是停機刪機。no_auto_payment / cancel_reason 是 api 同版才補的欄位,舊 api 沒有就跳過 */
function planRunRule(v, noServer) {
  const pl = (acct && acct.plan) || {}, ns = noServer ? "NoServer" : "", tOn = planTrialOn(v), tv = { ...v, u: v.u || v.d };
  // 扣款失敗時 paid_until 一定已經過了(到點才扣):講刪機日 grace_until,不講那個過去的日期
  if (pl.failing) return v.gu ? t("pv.f.running.fail" + ns, v) : t("pv.st.payFail");
  // 待開通(api 設的 cancel_at_period_end,不是用戶按的):不能講「已取消」。沒主機的版本這次沒做,落到下一條
  if (pl.cancel_reason === "awaiting_activation" && !noServer) return v.gu ? t("pv.f.running.await", v) : "";
  if (pl.cancel_at_period_end) {
    if (tOn) return tv.u ? t(v.gu ? "pv.f.running.trialCancel" : "pv.f.running.trialCancelNoNum", tv) : "";
    return v.u ? t("pv.f.running.cancel" + ns, v) : "";
  }
  // 到期日已過、cron 還沒扣(最長幾小時):「下次扣款 {過去的日期}」是錯話。扣不到(none)或不會扣(no_auto_payment)的人不講「確認中」,整行不印
  if (pl.paid_until && !planPaidAhead()) {
    if (pl.next_charge_source === "none" || pl.no_auto_payment) return "";
    if (pl.next_charge_source === "free") return t("pv.f.running.free");
    return v.x ? t(pl.trial_free_until ? "pv.f.running.trialDue" : "pv.f.running.due", v) : "";
  }
  if (tOn && pl.no_auto_payment) return tv.u ? t("pv.f.running.trialNoAuto", tv) : "";
  // 下一期錢包不夠、也沒有綁卡(api next_charge_source = none):到期會扣不到,比「到期自動扣」重要,排在試用句前面
  if (pl.next_charge_source === "none") return v.u ? t("pv.f.running.noPay" + ns, v) : "";
  if (pl.next_charge_source === "free") return tOn ? (tv.u ? t("pv.f.running.trialFree", tv) : "") : t("pv.f.running.free");
  if (tOn) return tv.u && v.x ? t("pv.f.running.trial", tv) : "";
  return v.x && v.u ? t("pv.f.running.m", v) : "";
}
// 開通方案:開 888 階的付款框(框就是確認框,planv3.js)
function planAsk(e) {
  if (typeof p3Live === "function" && p3Live()) p3OpenAgent(e && e.currentTarget, null, "set");
}
/* 舊登入沒有 app_secret:重新登入一次(同一個 OAuth 流程)。回來停在這一類,**不自動送出**——
   要他自己再按一次「啟動方案」、再過一次確認框。 */
async function planRelogin() {
  if (oauthPending || planLoginBusy) { oauthAgain(); return; }
  oauthPending = true; waitChanged(); planPaint();   // 雲端開通頁那顆換成取消
  let got = false;
  // 可能換了帳號:上一個帳號的數字不能留到花錢確認框
  try { await oauthStart(LANG); got = true; planErr = null; hasToken = true; acct = null; balLast = null; if (typeof libInvalidate === "function") libInvalidate(); if (typeof teamReset === "function") teamReset(); if (typeof rptInvalidate === "function") rptInvalidate(); sideCvPaint(); await acctCheck(); balLoad(); }
  // 取消或失敗:那句話留著,鈕還在。登入成功之後查帳號失敗不算登入失敗
  catch (e) { if (!got) trackEvent("connect_failed", { kind: oauthFailKind(oauthCode(e)) }); }
  oauthPending = false; waitChanged();
  planPaint();
}
/* 每次拿到新的 account_status 都走這裡:啟動中 → 每 20 秒重查(不論設定有沒有開,完成的那句話靠它);
   這台 app 親眼看到 starting → running 才講「開好了」,而且只講一次。 */
function planWatch(s) {
  const st = (s.plan && s.plan.state) || "none";
  if (st === "starting") {
    if (!planSince) planSince = Date.now();
    if (!planTimer && Date.now() - planSince <= PLAN_SLOW_MS) planTimer = setTimeout(() => { planTimer = null; acctCheck(); }, PLAN_POLL_MS);
  } else planSince = 0;
  if (planWas === "starting" && st === "running" && !planDoneSaid) {
    planDoneSaid = true;
    if (running) planDonePending = sessionId; else planSayDone();     // 一輪串流進行中不插:記是眼前哪一條,那一條結束時才講(別條先結束不寫進別條)
  }
  // 啟動中掉回未啟動 = 那次建機沒成功(搶輸的一方先看到 starting、贏家失敗):要講,不能靜悄悄把鈕變回來
  if (planWas === "starting" && st === "none") { planErr = { key: "plan.err.server" }; srSay(t("plan.err.server")); }
  else if (st !== "none") planErr = null;
  planWas = st;
  if (!$("set-scrim").hidden && !$("set-plan").hidden) planPaint();
  sidePaint();
}
function planSayDone() { planDonePending = false; const c = faultCard(); c.set(sysLz(() => ({ calm: true, text: t("plan.done") }))); }
/* 「設定」右邊那行安靜的字:只在試用最後 3 天 / 啟動中 / 已停機出現。不是通知(不推播、不打斷)。 */
function planWatchIdle() { if (!$("set-scrim").hidden && !$("set-plan").hidden) planPaint(); sidePaint(); }
/* 帳號那一列(登入狀態、登出、訊息格)現在是「帳號與方案」頁的一部分,由 planPaint 畫。登入狀態、等待中的旗標、共用訊息(HINT)、
   語言變了的地方照舊叫這一支:那一頁開著就整頁重畫,沒開就什麼都不做(下次切到那一類 setCat 會畫) */
function acctPaintAcct() {
  if (!$("set-scrim").hidden && !$("set-plan").hidden) planPaint();
  if (typeof teamCatSync === "function") teamCatSync();
  againPaint();
  sideCvPaint();   // 登入剛換到 token、acct 清成 null 那一刻這一格先空(§6.3);登出、換語言也從這裡過
  if (typeof shlAuthSync === "function") shlAuthSync();   // 同頁的公開連結區段:沒登入整段不畫
  setFocusGuard();
}
function sidePaint() {
  if (typeof envPlanChanged === "function") envPlanChanged();   // 雲端視角的開通頁吃同一份帳號 / 方案狀態(trade.js)
  sideCvPaint();
}
/* 左下角一列的帳號那一格(spec sidebar-conversion §3.1):只照當下的 planView() 畫,一次一樣。
   值 → [膠囊字, 提示(空 = 不掛), 種類(埋點名與 click 分流)];不在表裡的值(unknown、starting、running、trial、planOn、included、payFail、billed)
   不出膠囊,其中 trial 在最後 3 天出一行灰字 */
const SIDE_CV = {
  out: ["side.cv.signin", "pv.signin", "login"], revoked: ["side.cv.signin", "fault.authBtn", "login"],
  stopped: ["side.stopped", "", "stopped"], offer: ["side.cv.trial", "wd.note.trial", "trial"],
  plan: ["side.cv.plan", "side.cv.planTip", "plan"], noTrial: ["side.cv.plan", "side.cv.planTip", "plan"], none: ["side.cv.plan", "side.cv.planTip", "plan"],
};
let sideCvGone = false;      // 按了「免費試用」去外面綁卡:回前景時要為它重查一次帳號(§6.2)
let sideBooted = false;      // 開機讀到 token 之前 hasToken 還是初值 false,planView 會誤判成沒登入:先不畫
const SIDE_CV_DAY = {};      // 膠囊畫出的埋點每種每天一次(主行程另有每日去重;這裡是不要每次重畫都過 IPC)
const SIDE_CV_FEATURE = { login: "side_cv_login", trial: "side_cv_trial", plan: "side_cv_plan", stopped: "side_cv_stopped" };
function sideCvPaint() {
  const cv = $("side-cv"), note = $("side-note"); if (!cv || !note) return;
  const view = sideBooted ? planView() : "unknown", v = planVars();
  // 團隊主機的成員:免費試用、升級、已停機都不出(錢是建立者的事);只有「登入」照出(設計 team-mvp-d0 v2 §四)
  const c = typeof teamPayer === "function" && teamPayer() && view !== "out" && view !== "revoked" ? null : SIDE_CV[view];
  const text = view === "trial" && v.n >= 1 && v.n <= 3 ? t("side.trial", v) : "";
  note.textContent = text; note.hidden = !text;
  cv.hidden = !c;
  if (c) {
    const tip = !c[1] ? "" : c[1] === "wd.note.trial" ? (v.t ? t(c[1], v) : "") : t(c[1]);
    const kind = c[2], day = new Date().toDateString();
    cv.textContent = t(c[0]); cv.dataset.kind = kind; cv.title = tip;
    if (tip) cv.setAttribute("aria-label", tip); else cv.removeAttribute("aria-label");
    // 曝光只算真的排出來的(工作頁看得到、側欄沒收合;同 upd_pill_shown 看 offsetParent)。還沒排出來時由 promptslot.js 的 ResizeObserver 在它有寬時再叫一次
    if (document.visibilityState === "visible" && cv.offsetParent !== null && SIDE_CV_DAY[kind] !== day) { SIDE_CV_DAY[kind] = day; trackFeature(SIDE_CV_FEATURE[kind]); }
  } else { cv.textContent = ""; cv.dataset.kind = ""; cv.title = ""; cv.removeAttribute("aria-label"); }
  AM.note = text; amFirstPaint();
  if (typeof slotPaint === "function") slotPaint();   // 這一格變寬變窄、登入狀態變了:手機圖示放不放得下、該不該出要重算
}
async function sideCvClick() {
  const k = $("side-cv").dataset.kind;
  if (k === "login") {
    // 等待中再按:同一個授權頁再開一次(§6.1),不取消、不重來;主行程說沒有在等(剛好逾時或完成)才照一般情形走
    if (planLoginBusy || oauthPending) {
      if (await oauthAgain()) { trackFeature("login_side_again"); return; }
    }
    if (planLoginBusy || oauthPending || $("side-cv").dataset.kind !== "login") return;   // 主行程說沒在等但結果還沒到、或這一格已經換掉
    trackFeature("login_side"); planSignIn();
  } else if (k === "trial") { sideCvGone = true; bindGo("bind_side"); }
  else if (k === "plan") { trackFeature("plan_side"); if (typeof p3Live === "function" && p3Live()) p3OpenAgent($("side-cv"), null, "side"); else planOpen(); }
  else if (k === "stopped") { trackFeature("stopped_side"); planOpen(); }
}
$("side-cv").addEventListener("click", sideCvClick);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") sideCvPaint(); });   // 看不到時畫出的不算曝光:回來補記

/* ── 左下第一格與它的選單(spec first-strategy-sidebar §A3–A6)──────────────
   第一格:沒登入(或登入失效、還沒讀到 token)是齒輪,已登入是帳號鈕(email 第一個字,讀不到 email 畫 user 圖示);按下去開選單。
   列裡那顆(#ws-conn)與細軌那顆(#rail-set)同一套,選單開在看得到的那顆後面(DOM 緊接第一格,Tab 順序＝畫面順序)。
   第一格的點(中性灰點,設計師 spec cloud-update-dot-0160):新報告(reports.js RPT.mark)或雲端主機有新版(upDotNow)任一成立就畫一顆,
   選單開著也留著;選單裡「報告」列只放點、「設定」列點＋「雲端主機有新版」 */
const AM = { note: "", gear: null, dotDay: "", cloudDotDay: "" };
const AM_USER = ["M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2", "M12 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"];   // lucide user
function amSignedIn() { if (!sideBooted || !hasToken) return false; const v = planView(); return v !== "out" && v !== "revoked"; }
function amAnchor() { return document.documentElement.classList.contains("ws-sc") ? $("rail-set") : $("ws-conn"); }
function amIsOpen() { return !$("side-menu").hidden; }
function amMark() { return typeof RPT !== "undefined" && !!RPT.mark; }
function docsHomeUrl() { return "https://blave.org/docs/" + LANG + "?from=desktop"; }   // web 的文件首頁是 /docs/<lang>(沒有結尾斜線);docsUrl("") 會多一個斜線
// 第一格的長相與名稱(aria-label＝title)。zh 用全形逗號接「有新報告」與灰字;細軌看不到灰字,不接
function amFirstPaint() {
  const inn = amSignedIn(), email = inn && acct && typeof acct.email === "string" ? acct.email.trim() : "";
  const ch = email ? Array.from(email)[0].toUpperCase() : "", sep = LANG === "zh" ? "，" : ", ";
  // 一格一顆中性點,原因幾件念幾件(新報告、雲端主機有新版);選單開著時點留著(canon Attention dot › 傳遞)
  const cloudDot = upDotNow().on, dot = amMark() || cloudDot;
  const base = t(inn ? "am.acct" : "am.menu") + (amMark() ? sep + t("rpt.newMark") : "") + (cloudDot ? sep + t("up.dot") : "");
  [["ws-conn", AM.note], ["rail-set", ""]].forEach(([id, note]) => {
    const b = $(id); if (!b) return;
    const name = note ? base + sep + note : base;
    b.title = name; b.setAttribute("aria-label", name);
    if (!AM.gear) AM.gear = b.querySelector("svg.ic").cloneNode(true);
    const key = (inn ? "a:" + ch : "g") + (dot ? ":d" : "");
    if (b.dataset.am === key) return;
    b.dataset.am = key; b.classList.toggle("av", inn);
    let face;
    if (!inn) face = AM.gear.cloneNode(true);
    else if (ch) { face = document.createElement("span"); face.textContent = ch; }
    else { const NS = "http://www.w3.org/2000/svg"; face = document.createElementNS(NS, "svg"); face.setAttribute("class", "ic"); face.setAttribute("viewBox", "0 0 24 24"); face.setAttribute("aria-hidden", "true");
      AM_USER.forEach((d) => { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); face.appendChild(p); }); }
    b.replaceChildren(face);
    if (dot) { const d = document.createElement("span"); d.className = "am-dot"; d.setAttribute("aria-hidden", "true"); b.appendChild(d); }
  });
  // 點真的被看見才算(視窗看得到、那顆排得出來);每天一次,同 SIDE_CV_DAY
  const day = new Date().toDateString();
  const seen = document.visibilityState === "visible" && amAnchor().offsetParent !== null;
  if (amMark() && seen && AM.dotDay !== day) { AM.dotDay = day; trackFeature("rpt_dot_shown"); }
  if (cloudDot && seen && AM.cloudDotDay !== day) { AM.cloudDotDay = day; trackFeature("cloud_upd_dot"); }   // 只看雲端那件事,不因為點同時代表新報告多記或少記
}
// 選單內容:每次打開重畫(登入狀態、方案字、報告頁開著沒、新報告的點)。字一律 textContent
function amPaint() {
  const m = $("side-menu"), inn = amSignedIn(), sep = LANG === "zh" ? "，" : ", ";
  const mk = (tag, cls, txt) => { const n = document.createElement(tag); if (cls) n.className = cls; if (txt != null) n.textContent = txt; return n; };
  const item = (key, on, tail) => {
    const b = mk("button", "am-i"); b.type = "button"; b.setAttribute("role", "menuitem"); b.tabIndex = -1;
    b.append(mk("span", "l", t(key))); if (tail) b.append(tail);
    b.addEventListener("click", () => { amClose(true); on(); });
    return b;
  };
  const gap = () => { const g = mk("div", "am-gap"); g.setAttribute("aria-hidden", "true"); return g; };
  const kids = [];
  if (inn && acct && typeof acct.email === "string" && acct.email.trim()) { const w = mk("p", "am-who", acct.email.trim()); w.title = acct.email.trim(); kids.push(w); }
  let dot = null;
  if (amMark()) { dot = mk("span", "nav-new"); dot.setAttribute("aria-hidden", "true"); }
  const rpt = item("rpt.nav", () => rptMenuGo(), dot);
  if (dot) rpt.setAttribute("aria-label", t("rpt.nav") + sep + t("rpt.newMark"));
  if (typeof rptBag === "function" && rptBag().open && !$("rpt").hidden) rpt.setAttribute("aria-current", "page");
  // 「設定」列:雲端主機有新版時點＋值(設計師 spec §3;列名講不出那件事,不能只放點),按了落在一般、焦點在〔更新雲端主機〕
  const cd = upDotNow().on;
  let sv = null;
  if (cd) { sv = mk("span", "v"); const d = mk("span", "nav-new"); d.setAttribute("aria-hidden", "true"); sv.append(d, t("up.dot")); sv.title = t("up.dot"); }
  const set = item("ws.settings", () => { trackFeature("side_menu_set"); if (cd) { trackFeature("cloud_upd_dot_go"); rpWfUpdate(); } else setOpen(); }, sv);
  if (cd) set.setAttribute("aria-label", t("ws.settings") + sep + t("up.dot"));
  kids.push(rpt, gap(), set);
  if (inn) {
    const st = planStateShort(), full = planStateText(); let v = null;
    if (st) { v = mk("span", "v", st); if (full && full !== st) v.title = full; }
    kids.push(item("set.cat.plan", () => { trackFeature("side_menu_plan"); planOpen(); }, v),
      item("pv.usage", () => { trackFeature("side_menu_usage"); window.blave.openExternal(usageUrl()); }, libExtIcon()));
  }
  kids.push(item("am.docs", () => { trackFeature("side_menu_docs"); window.blave.openExternal(docsHomeUrl()); }, libExtIcon()));
  if (inn) kids.push(gap(), item("acct.out", () => { trackFeature("side_menu_out"); acctOutAsk(amAnchor()); }));
  m.replaceChildren(...kids);
}
function amOpen() {
  if (amIsOpen()) return;
  if (typeof slotPopClose === "function") slotPopClose(false);   // 兩個浮層不同時在
  const a = amAnchor(), m = $("side-menu");
  if (m.previousElementSibling !== a) a.after(m);   // 細軌收合時列整塊 display: none,選單要跟著看得到的那顆
  amPaint();
  m.hidden = false;
  // 側欄 overflow:hidden、最窄 180 比選單窄:fixed 才不被裁;左緣對齊第一格、往上開、間距 8,右邊放不下夾回視窗(離邊最少 8)
  const r = a.getBoundingClientRect();
  m.style.left = Math.max(8, Math.min(r.left, window.innerWidth - m.offsetWidth - 8)) + "px";
  m.style.bottom = window.innerHeight - r.top + 8 + "px";
  a.setAttribute("aria-expanded", "true");
  amFirstPaint();
  trackFeature("side_menu_open");
  const f = m.querySelector(".am-i"); if (f) f.focus();
}
function amClose(refocus) {
  const m = $("side-menu"); if (!m || m.hidden) return;
  m.hidden = true;
  ["ws-conn", "rail-set"].forEach((id) => $(id).setAttribute("aria-expanded", "false"));
  amFirstPaint();
  if (refocus) amAnchor().focus();
}
["ws-conn", "rail-set"].forEach((id) => {
  $(id).addEventListener("click", () => (amIsOpen() ? amClose(true) : amOpen()));
  $(id).addEventListener("keydown", (e) => { if (e.key === "ArrowUp" && !amIsOpen()) { e.preventDefault(); amOpen(); } });
});
$("side-menu").addEventListener("keydown", (e) => {
  const items = [...$("side-menu").querySelectorAll(".am-i")], i = items.indexOf(document.activeElement);
  if (e.key === "Tab") { amClose(false); return; }   // 收起、照原順序往下走(不攔預設)
  const n = e.key === "ArrowDown" ? (i + 1) % items.length : e.key === "ArrowUp" ? (i - 1 + items.length) % items.length : e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : -1;
  if (n < 0 || !items.length) return;
  e.preventDefault(); items[n].focus();
});
// Esc 在 capture 階段攔下:不然同一下會再觸發 escTop 關掉別的東西(同 promptslot.js)
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && amIsOpen() && !e.isComposing) { e.stopPropagation(); e.preventDefault(); amClose(true); } }, true);
document.addEventListener("pointerdown", (e) => { if (amIsOpen() && !$("side-menu").contains(e.target) && !e.target.closest("#ws-conn, #rail-set")) amClose(false); }, true);
window.addEventListener("blur", () => amClose(false));
window.addEventListener("resize", () => amClose(false));
// 任何 scrim 打開、#view-ws 變 inert 或藏起來(離開工作頁)、切視角(<html data-env>)、側欄收合或展開(<html> 的 ws-sc,錨點在兩顆之間換):一律收
if (typeof MutationObserver === "function") {
  const html = document.documentElement, at = () => html.classList.contains("ws-sc") + "|" + html.dataset.env;
  let last = at();
  new MutationObserver(() => amClose(false)).observe($("view-ws"), { attributes: true, attributeFilter: ["inert", "hidden"] });
  document.querySelectorAll(".scrim").forEach((sc) => new MutationObserver(() => { if (!sc.hidden) amClose(false); }).observe(sc, { attributes: true, attributeFilter: ["hidden"] }));
  new MutationObserver(() => { const now = at(); if (now !== last) { last = now; amClose(false); } }).observe(html, { attributes: true, attributeFilter: ["class", "data-env"] });
}

/* 進工作頁(或切到 Blave)時的預檢:只有查到「不能跑」才放卡 */
async function acctPrecheck() {
  acctLocalSwap(cur);   // 換成本機 AI:卡換字留著,不拿掉(要在下面那行之前)
  if (acctCard && acctCard.el.isConnected) acctCard.el.remove();
  acctCard = null;
  if (!hasToken) { acct = null; planWatchIdle(); return; }
  acctSet(await window.blave.accountStatus()); acctAt = Date.now();
  acctSettled = true; if (acct) planWatch(acct);                  // 方案狀態(側欄那行字、啟動中的輪詢)不看能不能跑
  if (typeof wdPaint === "function") wdPaint(); if (typeof udGatePaint === "function") udGatePaint();   // 能跑的人不會走到下面的 acctPaint,歡迎頁的清單與資料頁 Blave 那一列在這裡換版
  if (cur !== "blave") return;                // 預檢卡講的是「Blave AI 能不能跑」,自帶 CLI 的人用不到
  if (!acct || acct.can_run) return;
  if (typeof teamPayer === "function" && teamPayer()) return;   // 團隊主機的成員:不出預檢卡、綁卡卡(錢是建立者的事;用完時那一輪由 402 卡講)
  if (typeof CS !== "undefined" && CS.boot && !CS_BOOTED) { await CS.boot; if (acctCard || cur !== "blave" || !acct || acct.can_run) return; }   // 卡要畫進接回的那條分頁,不是裸的 #chat-scroll
  acctCard = faultCard();
  acctPaint();
  acctShown(acctCard, "pre", acct);
}
function creditFlow(card) {
  creditCards.push(card);
  // 手上有「不能跑」的狀態就直接畫;沒有就先畫中性句、鈕先鎖著,等 account_status 回來再換——
  // 對從沒綁過卡的人先說「餘額用完了」是錯話,而且讀屏會念兩次(設計師 L3)
  if (acct && !acct.can_run) acctPaint();
  else if (typeof teamPayer === "function" && teamPayer()) card.set(sysLz(() => ({ calm: true, text: t("fault.checking") })));   // 團隊主機的成員:等狀態時不先畫儲值鈕
  else card.set(sysLz(() => ({ calm: true, text: t("fault.checking"), label: t("fault.noCreditBtn"), disabled: true })));
  // 先照手上(可能過期)的狀態畫,再去問一次最新的
  acctCheck();
}
window.addEventListener("focus", () => {
  if (acctGone) acctGone.back = true;   // 按過卡上的鈕、回到 app 了:下一次重查的結果記 acct_card_back
  // 設定 › 帳號與方案開著也要重查:那一頁的外開鈕(取消／恢復試用、重新付款、方案頁)按完回來,狀態才會跟上網站
  const planOpenNow = !$("set-scrim").hidden && !$("set-plan").hidden;
  if (!hasToken || !(acctCard || creditCards.length || dataCard || planState() === "starting" || envOpenVisible() || planOpenNow || sideCvGone)) return;
  if (Date.now() - acctAt < 10000) return;
  // 側欄「免費試用」的那次重查:查回來、畫完才清(沒綁完就回來也清,下次回前景不再為它查;再按一次膠囊會再設)
  const forSide = sideCvGone;
  acctCheck().then(() => { if (forSide) { sideCvGone = false; sidePaint(); } }).catch(() => {});
});

// mk:重算 f 的函式(換語言時照現在的語言重組卡上的字);沒給就照 f 原樣
function addFault(f, mk) {
  const card = faultCard();
  turnFaultEl = card.el;   // 回合沒做完時系統通知用這張卡的那一句(replyCueSend)
  card.rec = turnRec; turnRec.cards.push(card);
  turnOwn = f.cap ? "cap" : "card";   // 這一輪畫過既有專屬卡(faultPick 第 3 步;自帶金鑰的每輪上限卡另外記)
  if (f.flow === "local") return localLoginFlow(card, f.kind, f.status);
  if (f.flow === "blave") return blaveLoginFlow(card);
  if (f.flow === "credit") return creditFlow(card);
  // g.resend = 主鈕是〔再送一次〕(自帶金鑰那組):綁這張卡的記錄,那一輪沒有可送的就不出鈕
  card.set(sysLz(() => { const g = (mk && mk()) || f; return { text: g.text, label: g.resend ? (recCan(card.rec) ? t("fault.resend") : null) : g.label,
             on: g.resend ? () => { resendRec(card.rec); } : g.act, second: g.second || null }; }));
}

/* ── 回合失敗卡(spec desktop-turn-failed-2026-11-29;參照面 web 工作頁的 FAULT／FAULT_ACT)──────────
   回合結束時判一次(faultPick),一輪最多一張,畫在既有專屬卡下面。五張:up 模型服務沒回應、ns 沒跑起來、part 中途斷了、max 步驟超限、net 連不上。
   句子:這個畫面對著雲端主機送出的那一輪用 cloud 那份(逐字同 web),其餘用本機那份。act = 卡上那一顆鈕。
   KF／KF_CODE／KF_RAW_RE／faultPick／kfRawText 是純的,tests/check_shell_turn_fault.js 從原文切出來跑;句子與鈕字跟 web 的比對在 check_web_desktop_parity.js */
const KF = {
  up: { text: "kf.up", cloud: "kf.up.cloud", act: "resend" },
  ns: { text: "kf.ns", cloud: "kf.ns.cloud", act: "resend" },
  part: { text: "kf.part", act: "check" },
  max: { text: "kf.max", act: "narrow", gray: true },
  net: { text: "kf.net", act: "resend" },
};
const KF_CODE = { not_started_upstream: "up", not_started: "ns", partial: "part", max_turns: "max" };
// 引擎把上游錯誤當回覆吐出來的原文:只認整段開頭(同 turnFailOf 的錨),回覆內文中段提到 API Error 不算
const KF_RAW_RE = /^(?:Failed to authenticate\. )?API Error: (?:\d{3}\b|Connection error|Request timed out)/;
/* 出哪一張卡。由上往下命中就停(spec §2.2 的十一步);回 null = 不出,否則 { card, src }(src = fault_shown 記的來源)。
   i = { stopped, code(error chunk 的碼), errChunk, raw(引擎原文), own("cap" 自帶金鑰每輪上限卡 | "card" 其餘既有專屬卡 | null;資料卡不算),
         changed(做過會改東西的步驟), hadTool, done, gotReply, ask(收到表單／答案鈕／搬策略卡), exit, errTail, faulted(turnEndPost 的判準),
         reason(runtime 判好的原因,只有電腦版的 error chunk 帶:runtime/agent_turn.py _fault_reason),
         blind(這一輪不是從頭看到的:當成工具跑過、做過會改東西的步驟;只有收到 done、結束碼 0、沒有錯誤訊號時當正常結束,不出卡) }
   安全邊界:講「沒有跑」「什麼都沒動」的三張(up、ns、net)工具一定沒跑過——第 7 步先攔,第 9 步以後再擋一次 */
function faultPick(i) {
  if (i.stopped) return null;                                                                          // 1
  const raw = i.raw || "", signal = !!i.errChunk || !!raw, failed = !!i.faulted;
  const src = i.errChunk ? "chunk" : raw ? "text" : i.exit !== 0 ? "exit" : "none";
  const hadTool = !!i.hadTool || !!i.blind, changed = !!i.changed || !!i.blind;
  if (i.code === "max_turns") return { card: "max", src: "chunk" };                                    // 2
  if (i.own) return i.own !== "cap" && changed ? { card: "part", src } : null;                         // 3
  if (i.code === "partial") return { card: "part", src: "chunk" };                                     // 4
  if (!signal && i.done && i.gotReply) return null;                                                    // 5
  if (!signal && i.done && i.exit === 0 && i.blind) return null;                                       // 接上時回覆已經送完、只看到 done:正常結束
  if (!signal && i.exit === 0 && i.ask) return null;                                                   // 6
  if ((failed || signal) && hadTool) return { card: "part", src };                                     // 7
  if ((failed || signal) && i.gotReply && !i.done) return { card: "part", src: signal ? src : "exit" };   // 8 回到一半就斷
  if (hadTool) return null;
  if (/^API Error: Connection error/.test(raw) || i.reason === "network") return { card: "net", src: "text" };   // 9(reason 也是從引擎原文判的,來源同樣記 text)
  const last = String(i.errTail || "").split("\n").map((l) => l.trim()).filter(Boolean).pop() || "";
  if (failed && TURN_NET_RE.test(last)) return { card: "net", src: "exit" };
  if (i.code === "not_started_upstream") return { card: "up", src: "chunk" };                          // 10
  if (/^(?:Failed to authenticate\. )?API Error: (?:5\d\d|429)\b|^API Error: Request timed out/.test(raw)) return { card: "up", src: "text" };
  return failed || signal ? { card: "ns", src } : null;                                                // 11
}
/* 「錯誤訊息」摺疊的原文,順序固定:引擎原文 → 不認得的碼的 message → 非 0 結束的 exit N 加 stderr 最後 300 字;認得碼的那句不放(卡上已經講了)。
   行程被訊號收掉時結束碼是 null,寫 exit signal。前兩段各自截到 KF_RAW_MAX:主行程只收前 8192 字,太長會把最後的結束碼與 stderr 切掉。
   空字串 = 不出摺疊。這是遮蔽之前的字,只交給主行程遮,不直接上畫面 */
const KF_RAW_MAX = 3000, KF_DETAIL_MAX = 300;
function kfRawText(errs, raw, code, errTail) {
  const cap = (x) => (x.length > KF_RAW_MAX ? x.slice(0, KF_RAW_MAX) + "…" : x), parts = [];
  if (raw) parts.push(cap(raw));
  const msgs = errs.filter((e) => e.msg && !KF_CODE[e.code]).map((e) => e.msg).join("\n\n");
  if (msgs) parts.push(cap(msgs));
  if (code !== 0) parts.push("exit " + (code == null ? "signal" : code) + (errTail ? "\n" + String(errTail).slice(-300) : ""));
  return parts.join("\n\n");
}
/* 引擎原文(error chunk 的 detail)放在摺疊的最前面。先遮再截:截在一把金鑰中間,剩下的半截就認不出來要遮 */
const kfDetail = (safe) => (safe.length > KF_DETAIL_MAX ? safe.slice(0, KF_DETAIL_MAX) + "…" : safe);
// 額度用完、方案不含:再送一次也一樣。只管用戶自己的 Codex、Claude;Blave AI 的餘額卡與登入卡儲值或登入之後就能重送,照舊
const kfNoAgain = (reason, kind) => (reason === "credit" || reason === "plan") && (kind === "codex" || kind === "claude");
function kfShow(pick, rec, raw, detail) {
  const kind = pick.card, spec = KF[kind], cloud = turnEnv === "cloud", noAgain = kfNoAgain(turnReason, cur);
  const timeUp = kind === "part" && turnReason === "wall_clock";   // 滿 35 分鐘、一個字都沒回:是到上限不是出錯,灰記號、不出「錯誤訊息」
  // 短句:畫面上這一輪沒有步驟收據(零工具寫到一半就斷),或這一輪不是從頭看到的(接上之後就算看到幾步,斷掉前做過什麼也不只那幾步)
  const bare = kind === "part" && (!turnHadTool || !turnSeen);
  // 中途斷了、步驟超限:這一輪所有卡都不再給〔再送一次〕。回合中先畫的既有卡拿的是同一份記錄,照現在的記錄重畫一次(不念、不捲)
  if (kind === "part" || kind === "max") {
    rec.kf = kind;
    const was = SYS_QUIET; SYS_QUIET = true;
    try { rec.cards.forEach((c) => { const f = SYS_RELANG.get(c.el); if (f) f(); }); } finally { SYS_QUIET = was; }
  }
  const kc = faultCard();
  turnFaultEl = kc.el; kc.rec = rec; rec.kfEl = kc.el; kc.el.classList.add("is-kf");
  let sent = false, det = null;
  const mk = () => {
    if (det) det.firstChild.textContent = t("eng.details");
    const s = { text: timeUp ? t(bare ? "kf.timeBare" : "kf.time") : bare ? t("kf.partBare") : t(cloud && spec.cloud ? spec.cloud : spec.text), gray: !!spec.gray || timeUp, sub: det };
    if (sent) return { ...s, gray: false, calm: true, label: t(spec.act === "check" ? "kf.checkDone" : "fault.resendDone"), disabled: true };
    if (spec.act === "resend") return recCan(rec) && !noAgain ? { ...s, label: t("fault.resend"), on: send } : s;
    if (spec.act === "check") return { ...s, label: t("kf.check"), on: rec.viewing ? send : ask };
    return rec.mine && rec.text ? { ...s, label: t("kf.narrow"), on: narrow } : s;
  };
  const paint = (quiet) => { const was = SYS_QUIET; SYS_QUIET = quiet || was; try { kc.set(sysLz(mk)); } finally { SYS_QUIET = was; } };
  async function send() {
    trackEvent("fault_act", { on: spec.act === "check" ? "check" : kind + "_resend" });
    if (running) { busySendTell(); return; }
    // 〔確認做到哪〕送固定句,對象照那一輪的記錄
    const ok = spec.act === "check" ? !recGated(rec.viewing) && await submitMessage(t(cloud ? "kf.msgCheck.cloud" : "kf.msgCheck"), { viewing: rec.viewing, src: "button" }) : await resendRec(rec, kind);
    if (ok) { sent = true; paint(false); $("ta").focus(); }
  }
  // 放進輸入框、不送出;框裡已經有字就不蓋,只聚焦
  const prefill = (text) => { const ta = $("ta"); if (!ta.value.trim()) { ta.value = text; autosize(); if (typeof taMarkPrefill === "function") taMarkPrefill(); } ta.focus(); };
  // 〔縮小範圍再問〕:原句放回輸入框
  function narrow() { trackEvent("fault_act", { on: "narrow" }); prefill(rec.text); }
  // 那一輪的操作對象記不到(手機發起、重開視窗後接上)的〔確認做到哪〕:固定句只放進輸入框,送不送、送去哪一邊由他按(句子照眼前的視角挑)
  function ask() { trackEvent("fault_act", { on: "check" }); prefill(t(chatViewing().env === "cloud" ? "kf.msgCheck.cloud" : "kf.msgCheck")); }
  paint(false);
  trackEvent("fault_shown", { k: kind + "." + pick.src });
  if (turnFromKf) trackEvent("fault_again", { kind });
  tabKf = kind;
  // 原文先過主行程的遮蔽(shell/redact.js)才上畫面;遮不到(舊 preload、主行程出錯)就不出摺疊
  if (timeUp || (!raw && !detail) || typeof window.blave.redactText !== "function") return;
  const mask = (s) => (s ? Promise.resolve().then(() => window.blave.redactText(s)).then((x) => (typeof x === "string" ? x : "")) : "");
  Promise.all([mask(detail), mask(raw)]).then(([d, r]) => [d && kfDetail(d), r].filter(Boolean).join("\n\n")).then(tabBound((safe) => {
    if (!safe || !kc.el.isConnected) return;
    det = document.createElement("details"); det.className = "eng-err";
    const sm = document.createElement("summary"), pre = document.createElement("pre");
    pre.textContent = safe;
    det.append(sm, pre);
    det.addEventListener("toggle", () => { if (det.open) trackEvent("fault_act", { on: "details" }); });
    paint(true);
  }), () => {});
}

/* 回合進行中的文字先不進回覆區。串流當下還不知道這段後面有沒有工具呼叫:有的話它是過場旁白
   (「我來查一下…」、模型自言自語的英文半句),runtime 會在工具呼叫時把它改送成 thinking 進思考過程;
   沒有的話它才是回覆。以前是先畫進泡泡、碰到 tool 再收回,旁白會在回覆位置閃一下(2026-09-26 實測
   「First sentence must」單獨一行掛在回覆區)。現在:串流中的字只出現在等待指示器的草稿行(draftShow),
   runtime 收尾送 `done`(或回合結束、出錯、中途插圖)時才把手上這段升成回覆泡泡(draftPromote)。
   collectDraft 是純的狀態轉移,tests/check_shell_draft.js 從原文切出來跑。 */
let draft = "";
function collectDraft(state, c) {
  if (c.type === "text") return { draft: state.draft + (c.text || ""), promote: false };
  if (c.type === "text_replace") return { draft: c.text || "", promote: false };
  if (c.type === "tool" && c.status !== "done") return { draft: "", promote: false };   // 這段是旁白:runtime 已改送 thinking
  if (c.type === "done" || c.type === "image" || c.type === "error") return { draft: state.draft, promote: true };
  return { draft: state.draft, promote: false };
}
/* 有 text delta:只告訴狀態機(同一段寫了 ≥1.5 秒、還在寫 → 「正在寫回覆」);字不上畫面,定稿才進泡泡 */
function draftShow() {
  const now = Date.now();
  if (!ACT.textStart) ACT.textStart = now;
  ACT.lastDelta = now;
}
/* 回合失敗的原因類別(turn_failed,值的語意在 api 登記 JSON):402 / 403 跟著 classifyFault 的分類;429 它不分類(照舊出通用句),這裡另外認;
   其他 API Error 開頭的算 other;自帶 API 金鑰撞到我們自己的每輪上限(這一輪收過 llm_cap)算 cap,跟供應商的 429 分開。
   回 null = 這段不是錯誤(是真回覆)。純函式,tests/check_shell_telemetry.js 切出來跑 */
function turnFailOf(f, text) {
  if (f && f.cap) return "cap";
  if (f && f.flow === "credit") return "402";
  if (f && f.flow === "blave") return "403";
  if (f && f.flow === "local") return "auth";
  const m = /^(?:Failed to authenticate\. )?API Error: (\d{3})\b/.exec(text || "");
  return m ? (m[1] === "429" ? "429" : "other") : null;
}
let turnFail = null;   // 這一輪認到的失敗原因(回合結束時送 turn_failed 後清掉)
let turnFailSrc = null;   // turnFail 是 auth 時它從哪來(auth_fail 的來源段);跟 turnFail 一起指定、一起清
/* auth_fail(0.1.35)三個純函式,tests/check_shell_auth_fail.js 切出來跑。
   authFailSrc:classifyFault 判成本機沒登入的那段字是哪一種(同它的 regex);認不出來 null = 不送。
   turnReasonOf:turn_failed 最後送的 reason(找不到引擎優先)。
   authFailWhy:引擎_來源_狀態;d = 失敗當下那次 detectAgents 的結果,問不到(丟例外)給 null。
   狀態只看偵測:跑不起來／沒回應、或這個引擎不在結果裡 → unk;loggedIn 只看本機有沒有憑證、不去伺服器驗,所以過期的 token 會是 in */
function authFailSrc(text) {
  if (/^Not logged in\b|Please run \/login/.test(text || "")) return "nologin";
  const m = /^(?:Failed to authenticate\. )?API Error: (40[13])\b/.exec(text || "");
  return m ? m[1] : null;
}
/* turn_fail_why(0.1.52):turn_failed 記 other 的那一輪是哪一種失敗,只回 api 白名單那幾個值。判準同 turnEndPost 的 faulted,順序固定:
   runtime 判好的 reason(上限卡也算 limit)最先:不然卡一出就記成 err_card;
   errTail(runtime 非 0 結束時 stderr 的尾巴、或沒開跑時的例外字)的最後一行認得出連線問題 → network、逾時 → timeout
   (只看最後一行:traceback 前面的原始碼行會有 timeout=30 這種字);
   畫過分類過的錯誤卡 → err_card;收過 error chunk → err_chunk;非 0 結束 → exit_nonzero;其餘 = 沒有真的回覆
   (含 API Error 5xx 那種以回覆形式出來、turnFailOf 判成 other 的字)。純函式,tests/check_shell_telemetry_gaps.js 切出來跑 */
const TURN_NET_RE = /ECONNRESET|ECONNREFUSED|ENOTFOUND|EAI_AGAIN|ENETUNREACH|EHOSTUNREACH|ETIMEDOUT|socket hang up|fetch failed|Connection error|getaddrinfo/i;
const TURN_REASONS = ["limit", "credit", "plan", "model", "network", "http4xx", "wall_clock"];
function turnFailWhy(code, errTail, faulted, errored, reason) {
  if (TURN_REASONS.includes(reason)) return reason;
  const last = String(errTail || "").split("\n").map((l) => l.trim()).filter(Boolean).pop() || "";
  if (TURN_NET_RE.test(last)) return "network";
  if (/TimeoutError|timed out/i.test(last)) return "timeout";
  if (faulted) return "err_card";
  if (errored) return "err_chunk";
  return code !== 0 ? "exit_nonzero" : "no_reply";
}
function turnReasonOf(errTail, fail) { return /AGENT_BIN_(MISSING|DOWNLOADING|BROKEN)/.test(errTail || "") ? "engine_missing" : fail || "other"; }
function authFailWhy(kind, src, d) {
  if (!src || (kind !== "claude" && kind !== "codex")) return null;
  const x = d && d[kind];
  const st = !x || whyState(x) ? "unk" : x.loggedIn ? "in" : x.authOutside ? "out" : "no";
  return (kind === "codex" ? "x" : "c") + "_" + src + "_" + st;
}
function cliAuthSend(d) { if (d && d.claude) trackEvent("cli_auth", { how: d.claude.how }); }
/* classifyFault 那條:送出當下就把引擎與來源定下來(.then 回來時 turnFail 已清、用戶可能已換引擎)。補問不 await——
   最壞 20 秒,轉圈、通知、結果卡都不等它;結果只拿來記,不設 loggedOut、不畫卡(這條已經畫過登入卡) */
function authFailProbe(kind, src) {
  if (kind !== "claude") return;   // Codex 的 401／403 不在白名單(它的失敗只走 error chunk),不為送不出去的值開子行程
  const send = (d) => { const why = authFailWhy(kind, src, d); if (why) trackEvent("auth_fail", { why }); if (kind === "claude") cliAuthSend(d); };
  try { window.blave.detectAgents().then(send, () => send(null)); } catch (_) { send(null); }
}
/* 引擎自己合成的錯誤句(runtime LocalSink.note_engine_error 標的那段,字已經在草稿尾巴):前面真的回覆先定稿,只有這一段照錯誤處理。
   對不上尾巴(字被 runtime 改過)就不動,照原本的字樣判 */
function draftEngineErr(text) {
  const all = draft.replace(/\s+$/, ""), err = typeof text === "string" ? text.trim() : "";
  if (!err || !all.endsWith(err)) return;
  draft = all.slice(0, all.length - err.length);
  draftPromote();
  draft = err; draftPromote(true);
}
function draftPromote(engineErr) {
  const text = draft; draft = "";
  ACT.textStart = 0;
  if (!text.trim()) return;
  const f = classifyFault(text);
  const fail = turnFailOf(f, text); if (fail) { turnFail = fail; turnFailSrc = fail === "auth" ? authFailSrc(text) : null; }
  if (f) { faultShown = true; turnFaulted = true; turnLimit = !!f.limit; { const model = turnModel; addFault(f, () => classifyFault(text, { again: true, model })); } liveBubble = null; return; }
  // 引擎把上游的錯誤當回覆吐出來、上面沒有專屬卡的:不畫成回覆、不算回覆,原文留到回合結束收進失敗卡的「錯誤訊息」(內容模型寫得出來,不可信)
  if (engineErr || KF_RAW_RE.test(text)) { turnRaw = text; if (!fail) turnFail = "other"; liveBubble = null; return; }
  busyHide();   // 回覆定稿了:指示器收起(同以前「回覆在串流了,字本身就是還在跑」)
  if (!liveBubble) { liveBubble = addMsg("ai", ""); turnAiBubbles.push(liveBubble); }
  paintAi(liveBubble, (liveBubble._raw || "") + text); turnGotReply = true;
  if (!fail) trackEvent("first_reply_done", { kind: cur });   // 每安裝只送一次(telemetry.js ONCE);錯誤字串不算回覆
  if (!fail) { try { window.blave.slotFirstReply(); } catch (_) {} }   // 只存本機,追蹤關掉也記(側欄提示格);舊 preload 沒這支,提示格照舊讀 first_reply_done
  if (liveBubble._cards.length) turnCards = liveBubble._cards.slice();
  // 這一輪的第一個回覆泡泡 = 回合結束時「思考過程」標記要插在它上面的錨點
  if (busy && !busy.anchor) busy.anchor = liveBubble;
}
/* 回合事件(由 chattabs.js 照 c.sid 換進那個分頁之後叫;fn 是同步的) */
function turnEventIn(c) {
  // 別條對話的圖不畫進來(第一版一次只跑一條,這是保險)
  if (c.type === "image" && c.session_id !== sessionId) return;
  if (c.type === "engine_error") { draftEngineErr(c.text); return; }
  const d = collectDraft({ draft }, c);
  draft = d.draft;
  if (d.promote) draftPromote();
  if (c.type === "done" && c.stopped === "time") turnTimeUp = true;   // 滿 35 分鐘被收掉、但講過話:不算失敗,回合結束接一行(turnEndPost)
  if (c.type === "done") turnDone = true;   // runtime 收尾最後才送:有它才算講完(行程中途死掉時半段字也會被升成泡泡)
  if (c.type === "done" && c.form_bad && typeof formBad === "function") formBad(c);   // 這一輪的表單哪裡不合 → clarify_bad(renderer/form.js)
  if (c.type === "form" || c.type === "answers" || c.type === "handoff") turnAsk = true;   // 回覆只有互動卡的回合沒有泡泡,但是正常回合
  if (c.type === "image") {
    // 下一段文字另起一個泡泡,順序才會是 文字 → 圖 → 文字,不是圖被擠到整段回覆的後面
    addImage(c.src, c.caption); liveBubble = null;
  } else if (c.type === "text" || c.type === "text_replace") {
    draftShow();
  } else if (c.type === "tool") {
    turnHadTool = true;   // 有收據摺疊了:停止時「你的那則」要留著當收據的上下文
    if (c.status !== "done" && LIMIT_READONLY.indexOf(actKindOf(c).kind) < 0) turnChanged = true;
    // `done` 只是回頭補那一列的耗時 / 錯誤態,不是新步驟
    if (c.status === "done") { busyStepDone(c); scrollChat(); return; }
    // 這段文字後面接了工具呼叫 → 是過場旁白、不是回覆:從泡泡移除(同 web)。
    // 內容不會消失——引擎同步把它當 thinking chunk 送進思考 log。
    if (liveBubble && liveBubble.parentNode) {
      if (busy && busy.anchor === liveBubble) busy.anchor = null;
      liveBubble.remove();
    }
    liveBubble = null;
    // 這一回合第一次碰雲端主機:在收到 chunk 這一層記(busyStep 在 !busy 時直接 return),更新那一行當場換成 S3
    if (!UPD.turnCloud && stepWhere(c) === "cloud") { UPD.turnCloud = true; upPaint(); }
    busyStep(c);
    if (typeof rptTurnTool === "function") rptTurnTool(c);   // 雲端視角這一輪碰了雲端主機:回合結束去等雲端報告清單(reports.js)
    if (typeof resTurnTool === "function") resTurnTool(c);   // 這一輪碰過哪幾支策略(results.js;多條並行時結果卡只認它們)
  } else if (c.type === "export") {
    if (typeof xpChunk === "function") xpChunk(c);   // 轉出檔:先收著,回合結束掛到回覆下面(renderer/export.js)
  } else if (c.type === "suggestions") {
    if (typeof sugChunk === "function") sugChunk(c);   // 建議下一步:先收著,回合結束才長出(renderer/suggest.js)
  } else if (c.type === "form") {
    if (typeof formChunk === "function") formChunk(c);   // 澄清表單:先收著,回合結束才畫(renderer/form.js)
  } else if (c.type === "answers") {
    if (typeof ansChunk === "function") ansChunk(c);   // 答案鈕:先收著,回合結束才畫(renderer/answers.js)
  } else if (c.type === "handoff") {
    if (typeof hoChunk === "function") hoChunk(c);   // 搬策略動作卡:先收著,回合結束才畫(renderer/handoff.js)
  } else if (c.type === "tool_prep") {
    actToolPrep(c);
  } else if (c.type === "thinking") {
    busyReason(c.text || "");
  } else if (c.type === "llm_cap") {
    turnCap = true;
  } else if (c.type === "card") {
    if (c.id === "data-access" && DATA_CARD_CODES.includes(c.code)) turnDataCode = c.code;   // 回合結束才出卡(dataTurnEnd)
  } else if (c.type === "first_change" || c.type === "first_compare") {
    if (typeof frChangeChunk === "function") frChangeChunk(c);   // 首開第二段:回合結束畫改法鈕／兩版並排(renderer/firstrun.js)
  } else if (c.type === "first_run_none") {
    if (typeof frNoneChunk === "function") frNoneChunk();   // 首開・上網找一個點子都沒有:回合結束畫兩顆鈕(renderer/firstrun.js)
  } else if (c.type === "error") {
    turnErrored = true;
    if (typeof c.reason === "string") turnReason = c.reason;
    if (typeof c.detail === "string") turnDetail = c.detail;
    if (typeof sugCollapse === "function") sugCollapse();
    if (faultShown && (c.code === "not_started" || c.code === "no_credit")) { faultShown = false; return; }
    // runtime 認出 402(no_credit)而引擎那句沒以回覆的形式出來:畫同一張 402 卡;已經畫過就不重畫
    if (c.code === "no_credit" && cur === "blave") { if (!turnFaulted) { turnFaulted = true; turnFail = "402"; addFault({ flow: "credit" }); } return; }
    // Codex 回 401(runtime needs_login):直接登入卡。憑證檔在、token 失效時偵測看不出來,只有這裡知道
    if (c.code === "needs_login" && !turnFaulted) { turnFaulted = true; turnFail = "auth"; addFault(localAuthFault("codex")); return; }
    // Codex 的用量上限走 error chunk、不走回覆文字(Claude 那句 draftPromote 已經畫過卡)。原文裡讀不到重置時間也要出卡
    if (c.reason === "limit" && !turnFaulted && (cur === "codex" || cur === "claude")) {
      const kind = cur, lim = limitMatch(c.detail, kind) || { when: "", zone: "" }, mk = () => limitFault(lim, kind);
      turnFaulted = true; turnLimit = true; addFault(mk(), mk);
    }
    if (turnLimit && limitSwallow(c.code, turnChanged)) return;   // 用量到上限那張卡已經講完了
    // 不當場畫:碼與原文先記著,回合結束(結束碼、CLI 登入狀態都到齊)才決定出哪一張卡(faultPick)
    pendingErr.push({ code: typeof c.code === "string" ? c.code : null, msg: typeof c.message === "string" ? c.message : "" });
  }
  scrollChat();
}
// turnFaulted:這一輪已經畫過分類過的錯誤卡。不能用 faultShown 判——它在吞掉 not_started 那句時
// 就被歸零了,回合結束時再看會以為沒畫過,多畫一張登入卡。
let turnModel = null, turnGotReply = false, turnErrored = false, turnFaulted = false;
let turnLimit = false, turnChanged = false;   // 這一輪畫過用量上限卡 / 做過會改東西的步驟(limitSwallow)
let turnCap = false;   // 這一輪轉送口回報過每輪用量上限(自帶 API 金鑰;main.js 在 429 寫回之前送 llm_cap)
// 回合失敗卡要的每輪狀態(faultPick 的輸入):收到 done、引擎當回覆吐的錯誤原文、收到表單／答案鈕／搬策略卡、畫過哪種既有專屬卡("cap" | "card")
let turnTimeUp = false;   // done 帶 stopped:"time"
let turnReason = null, turnDetail = "";   // error chunk 帶的原因與引擎原文(runtime LocalSink.note_fault);原文沒遮過,只交給 kfShow 遮
let turnDone = false, turnRaw = "", turnAsk = false, turnOwn = null;
/* 這一輪是不是從頭看到的:只有 turnFresh(這個畫面送出、或收到 started)設成真,回合結束清掉。回合已經在跑才接上的分頁(重開視窗、畫面重載後
   tabsRestore 建回來的、csOpen 開成分頁的)沒有經過 turnFresh,是假:接上之前的工具沒看到,出卡時當成做過會改東西的步驟,不能講「什麼都沒動」 */
let turnSeen = false;
let turnEnv = "local";   // 這一輪的操作對象,挑本機或雲端那份句子用。不用 turnViewCloud:手機來的、重載後接上的回合它一律是 true
let turnRec = recNew();   // 這一輪的記錄:卡拿著它,重送照它送
let turnFromKf = null;   // 這一輪是從哪一張回合失敗卡的〔再送一次〕送出的(fault_again)
let tabKf = null;   // 這條分頁上一輪出的回合失敗卡(fault_recover);不隨 turnFresh 歸零
let turnBubble = null, turnHadTool = false;   // 這一輪「你的那則」與「有沒有工具收據」:停止收泡泡用(見 onTurnEnd)
// 這一輪的回覆帶了哪些卡片標記(paintAi 從文字裡拿出來的);回合結束才出卡,不插在串流中間
let turnCards = [];
let turnDataCode = null;   // runtime 的 card chunk(denied／err005／err007):不放進 turnCards,draftPromote 會整個換掉它
let pendingErr = [];   // 這一輪收到、還沒歸到專屬卡的 error chunk:{ code, msg }
let turnAiBubbles = [], turnFaultEl = null;   // 這一輪的回覆泡泡、最後一張錯誤卡:回合結束的系統通知摘錄用
/* 回合結束交給主行程判斷要不要發系統通知(spec agent-reply-notifications-0130 §4):kind = done|fail|stopped;「等你回覆」由主行程看 runtime 的 done 判。
   摘錄:回覆(還在畫面上的泡泡,依序接起來);沒做完又沒有回覆時用錯誤卡那一句(在地化的字,不是 errTail、不是錯誤代碼) */
// binMissing = errTail 裡的 AGENT_BIN_MISSING／AGENT_BIN_DOWNLOADING／AGENT_BIN_BROKEN(那一碼就是字串 key),沒有是 false
function replyCueSend(kind, binMissing, keyMissing) {
  if (typeof window.blave.replyCue !== "function") return;
  const reply = turnAiBubbles.filter((b) => b.parentNode && b._raw).map((b) => b._raw).join("\n\n");
  let snip = kind === "stopped" ? "" : replySnippet(reply);
  if (!snip && kind === "fail") {
    // calm 的卡是中性句(額度卡還在問 account_status 時的「確認中」、登入中),不是錯誤那一句:不拿來當摘錄
    const tx = turnFaultEl && turnFaultEl.parentNode && !turnFaultEl.classList.contains("is-calm") ? turnFaultEl.querySelector(".fault-body > div") : null;
    snip = replySnippet(tx && tx.textContent ? tx.textContent : binMissing ? t(binMissing) : keyMissing ? t("APIKEY_MISSING") : "");
  }
  // 通知標題 = 對話標題:固定觸發句開頭的對話用畫面上那個「名稱 · 功能」,不是原句(canon 回合結束提示 §1;設計稽核 M8)。
  // 補歷史的檢查那一輪不放 agent 的話,送空摘錄(主行程出「回覆好了。」):框裡重算的摘要才是真的會寫進去的版本
  const title = csTitle ? fixedLabel(csTitle, "title") : null;
  if (typeof CS_QUIET !== "undefined" && CS_QUIET.has(sessionId)) snip = "";
  window.blave.replyCue(kind, snip, sessionId, title);
}
/* 回合結束分兩段(中間要問 CLI 的登入狀態,那個 await 期間用戶可能切分頁):turnEndPre / turnEndPost 各自在那個分頁裡同步跑,
   由 chattabs.js 的 tabsOnEnd 串起來。pre 回傳後半段要用的東西 */
function turnEndPre(r) {
  draftPromote();   // runtime 沒送到 done 就結束(被殺、崩潰):手上那段仍是這一輪最後的字
  if (cur === "blave" && hasToken) balLoad();   // Blave AI 這一輪是從餘額扣的:回合結束重讀(模型選單底部與「帳號與方案」那一列)
  // 用戶按了停止:不是失敗——不問登入、不畫錯誤、不攤開收據;保險殺掉時的非 0 結束碼也不顯示
  const stopped = turnStopped; turnStopped = false;
  // 這一輪有真的回覆、沒有分類過的錯誤 → 那個 model 是能用的
  if (r.code === 0 && turnGotReply && !faultShown && !turnRaw && turnModel) mpMarkWorks(turnModel);
  const rt = typeof resTurnClose === "function" ? resTurnClose() : null;   // 這一輪的結果卡(results.js):策略清單與報告都重讀完、回覆定稿之後才出
  if (typeof sgEditCommit === "function") sgEditCommit(); if (typeof srnCommit === "function") srnCommit(true);   // 資料夾編輯列、策略改名列(stratrename.js)開著:焦點已離開才照失焦送出,用戶還在打字就讓下面的重畫與結果卡等他
  stratRefresh(true).catch(() => {}).then(tabBound(() => { if (typeof libTurnEnd === "function") libTurnEnd(); const rx = typeof rptTurnEnd === "function" ? rptTurnEnd(rt) : null; if (rt) resTurnParts(rt, rx); }));   // 策略庫的「用這支」:清單重讀完才知道有沒有多一支;重讀失敗也要收掉 pending
  // 連的是 Codex 但隨包那顆不能用:主行程刻意讓這一輪失敗(不會偷偷改跑 Claude)。講人話,不要丟代碼給用戶看
  // 其餘的非 0 結束不在這裡講:結束碼與 stderr 收進回合失敗卡的「錯誤訊息」(turnEndPost)
  const tail = r.errTail || "", code = r.code;
  const exitLine = code !== 0 && !stopped && /AGENT_BIN_(MISSING|DOWNLOADING|BROKEN)|APIKEY_MISSING/.test(tail)
    ? () => (/AGENT_BIN_BROKEN/.test(tail) ? t("AGENT_BIN_BROKEN") : /AGENT_BIN_DOWNLOADING/.test(tail) ? t("AGENT_BIN_DOWNLOADING") : /AGENT_BIN_MISSING/.test(tail) ? t("AGENT_BIN_MISSING") : t("APIKEY_MISSING"))
    : null;
  // 不靠錯誤字串認登入失效(兩家 CLI 的措辭會變):本機 agent 這一輪出錯或沒有任何回覆時,直接問
  // CLI 現在是不是登入狀態。沒登入 → 只出登入卡,那串給工程師看的錯誤丟掉;有登入 → 才畫通用訊息。
  // 等待指示器留到判斷完才收,中間不留空窗。問的那一段在 tabsOnEnd(跨 await),這裡只回要不要問
  const probe = !stopped && (cur === "claude" || cur === "codex") && (turnErrored || !turnGotReply) && !turnFaulted;
  return { stopped, rt, exitLine, probe };
}
/* d = 重問 CLI 的結果(沒問 / 問不到 = null);auth_fail 的 probe 那條要讀它的 authOutside */
function turnEndPost(r, pre, d) {
  const { stopped, rt, exitLine } = pre;
  const loggedOut = !!(d && d[cur] && d[cur].installed && !d[cur].loggedIn && !whyState(d[cur]));
  if (pre.probe && d && cur === "claude") cliAuthSend(d);
  if (liveBubble && liveBubble._raw != null) paintAi(liveBubble, liveBubble._raw, false);   // 定稿:不再藏半截標記
  if (typeof xpTurnEnd === "function") xpTurnEnd();   // 定稿之後才掛轉出卡:paintAi 會清空泡泡(連卡槽一起)
  // 上限的那句沒以回覆的形式出來(走 error chunk 或直接結束)時 turnFailOf 看不到:這一輪收過 llm_cap 就照樣記 cap
  if (!stopped && cur === "apikey" && turnCap) turnFail = "cap";
  if (loggedOut) turnFail = "auth";
  if (loggedOut) turnFailSrc = "probe";
  const faulted = !stopped && (r.code !== 0 || turnFaulted || turnErrored || !turnGotReply || loggedOut);   // 同 upTurnEnded 的判準
  busyEnd(faulted, stopped);
  const reason = !stopped && (faulted || turnFail) ? turnReasonOf(r.errTail, turnFail) : null;
  if (reason) trackEvent("turn_failed", { reason });
  if (reason === "other") { const why = turnFailWhy(r.code, r.errTail, turnFaulted, turnErrored, turnReason || (turnLimit ? "limit" : null)); trackEvent("turn_fail_why", { why }); }
  if (reason === "auth" && turnFailSrc === "probe") { const why = authFailWhy(cur, "probe", d); if (why) trackEvent("auth_fail", { why }); }
  else if (reason === "auth" && turnFailSrc) authFailProbe(cur, turnFailSrc);
  turnFail = null; turnFailSrc = null;
  if (turnTimeUp && !stopped) trackEvent("turn_fail_why", { why: "wall_clock" });   // 有回覆、不算失敗的那種:turn_failed 不送,只記到時間了
  if (!loggedOut && r.code === 0) dataTurnEnd();
  else if (cur === "blave" && typeof p3TurnEndLate === "function") p3TurnEndLate();   // 停止、失敗的回合照樣計費:補讀一次已自動儲值(renderer/planv3.js)
  if (planDonePending && planDonePending === sessionId) planSayDone();
  if (loggedOut) addFault(localAuthFault(cur));
  // 上限到了但引擎那句錯誤沒以回覆的形式出來(走 error chunk 或直接結束):照樣講「這一輪用量到上限」
  else if (!stopped && cur === "apikey" && turnCap && !turnFaulted && typeof akFault === "function") { turnFaulted = true; addFault(akFault("API Error: 429", true), () => akFault("API Error: 429", true)); }
  else if (exitLine) { sysLine(exitLine); scrollChat(true); }
  // 回合結束才畫的卡(登入、每輪上限)在上,回合失敗卡接在後面。這張卡不設 turnFaulted:turn_fail_why 上面已經算完,資料卡(dataTurnEnd)也還要看它
  const ec = pendingErr.find((e) => KF_CODE[e.code]) || pendingErr[0] || null;
  turnRec.changed = turnChanged;   // 資料卡(回合結束後才畫、之後還會跟著帳號狀態重畫)要看的是這一輪的,不是分頁當下的
  const pick = faultPick({ stopped, code: ec ? ec.code : null, errChunk: turnErrored, raw: turnRaw, own: turnOwn || (exitLine ? "card" : null), changed: turnChanged, hadTool: turnHadTool, blind: !turnSeen, reason: turnReason,
    done: turnDone, gotReply: turnGotReply, ask: turnAsk, exit: r.code, errTail: r.errTail, faulted });
  if (pick) kfShow(pick, turnRec, kfRawText(pendingErr, turnRaw, r.code, r.errTail), turnRaw.trim() === turnDetail.trim() ? "" : turnDetail);
  else if (!stopped) { if (!faulted && tabKf) trackEvent("fault_recover", { kind: tabKf }); tabKf = null; }
  turnSeen = false;
  pendingErr = [];
  replyCueSend(stopped ? "stopped" : faulted ? "fail" : "done", ((r.errTail || "").match(/AGENT_BIN_(MISSING|DOWNLOADING|BROKEN)/) || [])[0] || false, /APIKEY_MISSING/.test(r.errTail || ""));
  const cloudTurn = UPD.turnCloud;   // upTurnEnded 會把它歸零,先記下
  // 樣本外驗證:送出的那一回合結束了(失敗 / 被停止 → 雲端那支的「已送出」當場退回)。要在下面 running = false 那一行的 rpWfSync 之前
  if (window.BlaveReport && window.BlaveReport.wfTurnEnded) window.BlaveReport.wfTurnEnded(turnSeqMine, faulted || stopped, { refetch: rpWfRefetch });
  upTurnEnded(faulted);
  running = false; turnStopping = false; turnUiSync();
  if (stopped && lastUserTyped) {
    // 停止把句子放回輸入框時,聊天裡舊的那則一併收回——不然重送就同一句兩則(Wei 實測)。
    // 只在這一輪沒有回覆、也沒有工具收據時收(有收據要留上下文);session.db 照實留,只是畫面不重複
    // 那一句帶的檔跟句子一起放回 chip。用戶在回合中另外掛了別的檔(chip 被佔)就放不回去:這時泡泡不收,不然那個檔連同純附件那一句無聲消失
    const files = tabBg() ? CS.loaded.composer.files : attachedFiles;
    const attBack = !lastUserAttachments.length || !files.length || files === lastUserAttachments;
    if (attBack && !turnGotReply && !turnHadTool && turnBubble && turnBubble.parentNode) turnBubble.remove();
    if (typeof sugUndo === "function") sugUndo(lastUserText, !turnGotReply && !turnHadTool);   // 點托盤直接送出的那句被撤回(renderer/suggest.js)
    if (typeof formUndo === "function") formUndo(lastUserText, !turnGotReply && !turnHadTool);   // 表單主鈕直接送出的那句被撤回(renderer/form.js)
    if (typeof ansUndo === "function") ansUndo(lastUserText, !turnGotReply && !turnHadTool);   // 答案鈕送出的那句被撤回(renderer/answers.js)
    stopRestore(lastUserText, lastUserAttachments);
  }
  // 碰過雲端的回合:雲端那支的報告背景重抓(rpCloudSelect force = 先畫手上那份、抓到不同才換)——不然雲端掃完 scan 永遠不會出現在分頁上
  if (cloudTurn && RPC.name) rpCloudSelect(RPC.name, true);
  else if (rpcOwed && RPC.name) rpCloudRefetch(RPC.name);   // 回合中輪詢看到開著那支變了(例如網頁發起的雲端回合):這時才補
  mpTurnEnd();
  if (typeof sugTurnEnd === "function") sugTurnEnd(!stopped && !faulted);   // 建議灰字停一拍才畫,出錯與停止都不畫(renderer/suggest.js)
  if (typeof formTurnEnd === "function") formTurnEnd(!stopped && !faulted);   // 澄清表單畫在這一輪最後一則回覆下面,出錯與停止都不畫(renderer/form.js)
  if (typeof ansTurnEnd === "function") ansTurnEnd(!stopped && !faulted);   // 答案鈕,同表單的時機與落點(renderer/answers.js)
  if (typeof insTurnEnd === "function") insTurnEnd(!stopped && !faulted, r.ideas);   // 找靈感那一輪的結果鈕,同上(renderer/inspiration.js)
  if (typeof frTurnEnd === "function") frTurnEnd(!stopped && !faulted, rt);   // 首開・上網找沒有點子的兩顆鈕,同上(renderer/firstrun.js)
  if (typeof hoCardTurnEnd === "function") hoCardTurnEnd(!stopped && !faulted);   // 搬策略動作卡,同表單卡的時機(renderer/handoff.js)
  if (turnTimeUp && !stopped) { sysLine(() => t("kf.timeEnd")); scrollChat(true); }
  turnTimeUp = false;
  if (rt) resTurnEnd(rt, cloudTurn);   // 最後一步:回覆泡泡已定稿(paintAi 會清空泡泡)、轉出卡已掛,結果卡才決定掛在哪一則
  chatSwitchFlush();   // 回合中切過視角:那一行排在這一輪之後(結果卡的落點已經在上一行定了)
  return { faulted, stopped };
}

/* 側欄 / 聊天欄:拖拉調寬 + 收合(雲端工作頁那套移植,數字相同)。
   側欄 236(180–400)、聊天預設 clamp(452, 30vw, 620)(336–720)、中間保底 480 —— 上限是動態的。
   收合:hover 分隔線浮出把手點一下,或把欄拖過門檻(側欄 <110、聊天 <240);
   側欄收成 44px 細軌、聊天收成 24px 邊條。雙擊分隔線(或聚焦時按 Home)回預設(聊天欄回到跟著視窗走)。
   這是每台電腦自己的偏好,放 localStorage;讀寫失敗就用預設。
   want = 用戶自己拉的寬,w = 照視窗夾過、真的畫出來的寬:視窗縮小只夾 w,拉回來照 want 還原(0.1.39 Mac 實測縮到 1024 再拉回停在 364)。
   want 為 null = 沒拉過、照 auto 跟著視窗寬(designer desktop-widescreen-2026-11-24 A):上限 620 = 13px 的 44em 572 加左右內距 48。
   舊版存下的 want 452 分不出是預設還是剛好拖到 452,一律當沒拉過 */
const PANES = {
  side: { div: "div-side", prop: "--side-w", cls: "ws-sc", def: 236, min: 180, max: 400, snap: 110, off: 44, dir: 1 },
  chat: { div: "div-chat", prop: "--chat-w", cls: "ws-cc", def: 452, min: 336, max: 720, snap: 240, off: 24, dir: -1,
    auto: (vw) => Math.max(452, Math.min(0.3 * vw, 620)) },
};
const MAIN_MIN = 480;
const paneSt = { side: { w: PANES.side.def, want: PANES.side.def, off: false }, chat: { w: PANES.chat.def, want: null, off: false } };
function paneWant(key) { const p = PANES[key], v = paneSt[key].want; return v != null ? v : p.auto ? p.auto(window.innerWidth) : p.def; }
/* 兩欄夾寬跑兩輪:第一輪算側欄時用的是聊天欄舊的寬,視窗一次縮很多(離開全螢幕)時側欄會被多夾;第二輪照兩邊的新寬重夾,側欄拿回原寬 */
function panesFit(skip) { for (let i = 0; i < 2; i++) Object.keys(PANES).forEach((k) => { if (!skip(k)) paneSt[k].w = paneClamp(k, paneWant(k)); }); }
/* 系統代收側欄(設計師裁定 0.1.60 #7):雲端視角還沒放行(沒主機、或有一支等著送上來)時左欄沒有東西可列,收成細軌(齒輪、帳號留著)。
   不寫進用戶的收合偏好(paneSt.side.off 不動、不存);切回本機或放行之後就回到他原本的樣子 */
let paneSideAuto = false;
function paneOff(key) { return paneSt[key].off || (key === "side" && paneSideAuto); }
/* 狀態一換就照新的側欄寬把兩欄各夾一次:代收時視窗縮過,結束時側欄回原寬,中欄不能被擠到 480 以下(複稽 c) */
function paneSideForce(on) {
  if (paneSideAuto === !!on) return;
  paneSideAuto = !!on;
  panesFit(paneOff);
  panesRender(false);
}

function paneEdge(key) { return paneOff(key) ? PANES[key].off : paneSt[key].w; }
function paneClamp(key, w) {
  const p = PANES[key];
  const room = window.innerWidth - paneEdge(key === "side" ? "chat" : "side") - MAIN_MIN;
  return Math.round(Math.max(p.min, Math.min(w, p.max, room)));
}
function panesRender(save) {
  Object.keys(PANES).forEach((key) => {
    const p = PANES[key], st = paneSt[key], d = $(p.div), off = paneOff(key);
    document.documentElement.classList.toggle(p.cls, off);
    document.documentElement.style.setProperty(p.prop, st.w + "px");
    d.classList.toggle("pane-off", off);
    d.setAttribute("aria-valuenow", off ? 0 : st.w);
    // 系統代收時分隔線不可操作(拖、鍵盤、雙擊都不改用戶的寬度與收合偏好;複稽 a)
    const locked = key === "side" && paneSideAuto;
    d.tabIndex = locked ? -1 : 0; if (locked) d.setAttribute("aria-disabled", "true"); else d.removeAttribute("aria-disabled");
    d.setAttribute("aria-valuemin", p.min);
    d.setAttribute("aria-valuemax", p.max);
  });
  document.documentElement.classList.toggle("ws-sc-auto", paneSideAuto);   // 系統代收時細軌不給〔展開〕:展開了也沒東西
  if (save) { try { localStorage.setItem("ws_layout", JSON.stringify(paneSt)); } catch (_) {} }
}
function paneToggle(key, off) {
  if (key === "chat" && typeof frSolo === "function" && frSolo()) return;   // 首開置中:對話欄不收合、不寫 ws_layout(renderer/firstrun.js)
  paneSt[key].off = off;
  if (!off) paneSt[key].w = paneClamp(key, paneWant(key));
  panesRender(true);
  if (key === "chat" && !off && typeof phNoticeTrack === "function") phNoticeTrack();   // 聊天欄展開:輸入框上方那一列這時才看得到
  if (key === "chat" && !off && typeof pbnSeen === "function") pbnSeen();   // 方案狀態橫幅的曝光也是
}
function panesInit() {
  try {
    const saved = JSON.parse(localStorage.getItem("ws_layout")) || {};
    Object.keys(PANES).forEach((key) => {
      const s = saved[key];
      if (!s || typeof s !== "object") return;
      paneSt[key].off = !!s.off;
      // 0.1.60 以前收合一次就把預設 452 一起存成 want:等於預設的當作沒拉過
      let v = s.want === null ? null : Number(s.want) || Number(s.w) || null;
      if (PANES[key].auto && v === PANES[key].def) v = null;
      paneSt[key].want = v != null || PANES[key].auto ? v : PANES[key].def;
    });
  } catch (_) {}
  panesFit(() => false);
  panesRender(false);

  let handleAt = 0;   // 連點把手不算分隔線雙擊
  Object.keys(PANES).forEach((key) => {
    const p = PANES[key], st = paneSt[key], d = $(p.div);
    let down = false, dragging = false, moved = false, fromHandle = false, x0 = 0, w0 = 0;
    const begin = () => { dragging = true; d.classList.add("active"); document.body.classList.add("resizing"); };
    const locked = () => key === "side" && paneSideAuto;
    d.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || locked()) return;
      e.preventDefault();
      d.setPointerCapture(e.pointerId);
      down = true; dragging = false; moved = false;
      // 把手正好浮在游標處,用戶常從那裡起手拖:位移 >3px 才算拖,原地放開才算點。
      // 分隔線本體按下就亮(active),但一樣要位移 >3px 才改寬:觸控板按壓的零點幾 px 不該把跟著視窗走的寬釘成固定寬
      fromHandle = !!e.target.closest(".handle");
      x0 = e.clientX; w0 = paneEdge(key);
      if (!fromHandle) begin();
    });
    d.addEventListener("pointermove", (e) => {
      if (!down) return;
      const dx = e.clientX - x0;
      if (!moved) { if (Math.abs(dx) <= 3) return; moved = true; if (!dragging) begin(); }
      const raw = w0 + dx * p.dir;
      st.off = raw < p.snap;
      // 拖過門檻收合時,寬度留在起手前那個值 —— 不然再展開只剩最小寬
      st.w = st.off ? (w0 > p.off ? w0 : st.w) : paneClamp(key, raw);
      if (!st.off) st.want = st.w;
      panesRender(false);
    });
    const end = (e) => {
      if (!down) return;
      down = false;
      if (dragging) {
        d.classList.remove("active");
        document.body.classList.remove("resizing");
        panesRender(true);
      } else if (fromHandle && e.type === "pointerup") {
        // pointer capture 在分隔線上,原生 click 落不回把手,收合在這裡做
        handleAt = Date.now();
        paneToggle(key, true);
      }
      fromHandle = false;
    };
    d.addEventListener("pointerup", end);
    d.addEventListener("pointercancel", end);
    const reset = () => { st.off = false; st.want = p.auto ? null : p.def; st.w = paneClamp(key, paneWant(key)); panesRender(true); };
    d.addEventListener("dblclick", () => {
      if (Date.now() - handleAt < 500 || locked()) return;
      reset();
    });
    d.addEventListener("keydown", (e) => {
      if (locked()) return;
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); paneToggle(key, !st.off); return; }
      if (e.key === "Home") { e.preventDefault(); reset(); return; }   // 鍵盤版的雙擊
      const step = e.key === "ArrowRight" ? 16 : e.key === "ArrowLeft" ? -16 : 0;
      if (!step) return;
      e.preventDefault();
      const delta = step * p.dir;
      if (st.off) { if (delta > 0) { st.want = p.min; paneToggle(key, false); } return; }
      st.w = st.want = paneClamp(key, st.w + delta);
      panesRender(true);
    });
  });
  $("rail-open").addEventListener("click", () => paneToggle("side", false));
  $("chat-strip").addEventListener("click", () => paneToggle("chat", false));
  // 視窗縮小時重新夾一次,中間那欄才不會被擠到 480 以下;沒拉過的聊天欄照視窗寬重算。
  // 跟著視窗變的寬不吃緩動(只有收合、展開走 --motion-base),等畫完兩幀再把 transition 還回去
  let snapRaf = 0;
  window.addEventListener("resize", () => {
    document.documentElement.classList.add("ws-snap");
    panesFit((k) => paneSt[k].off);
    panesRender(false);
    cancelAnimationFrame(snapRaf);
    snapRaf = requestAnimationFrame(() => { snapRaf = requestAnimationFrame(() => document.documentElement.classList.remove("ws-snap")); });
  });
}
panesInit();


/* 把 index.html 的 data-i18n 填進去。三種:文字、placeholder、aria-label。
   一律走 textContent —— .po 裡不放標記,換行用 \n,靠 CSS 的 white-space: pre-line。
   在任何畫面顯示之前做完,不然會閃一下 key。 */
function applyStatic() {
  if (typeof trPushLabels === "function") trPushLabels();   // 主行程的選單列 / 結束攔截跟著換語言
  if (typeof upPaint === "function" && typeof UP !== "undefined") upPaint();
  if (typeof upRelang === "function") upRelang();   // 聊天裡那則更新 / 換官方檔的通知
  if (typeof phNoticePaint === "function" && typeof PH !== "undefined") phNoticePaint();   // 輸入框上方那一列「剛配對」(key 帶語言,換了才重寫)
  if (typeof pbnPaint === "function") pbnPaint();   // 對話欄頂的方案狀態橫幅(renderer/planbanner.js;同上,key 帶語言)
  if (typeof resRelang === "function") resRelang();   // 聊天結果卡(renderer/results.js)
  if (typeof akRelang === "function") akRelang();     // API 金鑰表單(renderer/apikey.js)
  if (typeof xpRelang === "function") xpRelang();     // 轉出卡(renderer/export.js)
  youRelang();                                        // 固定觸發句的摘要泡泡
  setAttachments(attachedFiles);                      // chip 的 ✕ 讀屏名稱與「不讀圖」那句都帶變數,不掛 data-i18n:重畫
  acctPaintAcct();   // 設定 › 帳號與方案(字跟著語言換)
  if (typeof mdlPaint === "function") mdlPaint();   // 設定 › 模型接入
  if (typeof privPaint === "function" && $("set-priv") && !$("set-priv").hidden) privPaint();
  if (typeof connectPaint === "function" && $("set-connect") && !$("set-connect").hidden) connectPaint();
  if (typeof rulesPaint === "function" && $("set-rules") && !$("set-rules").hidden && !rulesBusy()) rulesPaint();   // 設定 › Agent(含內建瀏覽器那一組);編輯中不重畫,免得洗掉打到一半的字
  if (typeof awakePaint === "function") awakePaint();   // 設定 › 一般的防睡開關底下那句
  if (typeof insRepaint === "function") insRepaint();   // 靈感捕捉的渠道格與歷史(renderer/inspiration.js)
  if (typeof libRepaint === "function") libRepaint();   // 策略庫的清單 / 詳情(renderer/library.js 用 t() 現組的字)
  if (typeof rptRepaint === "function") rptRepaint();   // 報告清單 / 閱讀頁 / 新增報告框(renderer/reports.js)
  if (typeof nsRepaint === "function") nsRepaint();     // 新增策略框的預覽句與閘門句(renderer/newstrategy.js)
  if (typeof brRepaint === "function") brRepaint();     // 內建瀏覽器的區塊與展開層(renderer/browser.js)
  if (typeof formRepaint === "function") formRepaint(); // 聊天裡的澄清表單:帶年份的那一格沒掛 data-i18n(renderer/form.js)
  if ($("rp-nobt").classList.contains("is-miss")) rpNobtPaint(rpBag(), true);   // 缺金鑰那一格沒有 data-i18n(裡面有鈕),自己重畫
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  sysRelang();   // 聊天欄裡 Blave 自己畫的系統行與卡(安裝完成那一行、錯誤卡、登入卡…)
  document.querySelectorAll("[data-i18n-ph]").forEach((el) => { el.placeholder = t(el.dataset.i18nPh); });
  document.querySelectorAll("[data-i18n-aria]").forEach((el) => { el.setAttribute("aria-label", t(el.dataset.i18nAria)); });
  if (typeof wdPaint === "function") wdPaint(); cnFreePaint(); if (typeof mktPaint === "function") mktPaint();   // 歡迎頁的資料清單(renderer/welcome.js 用 t() 現組的列)與連結畫面的大標／副標;放最後:都在 data-i18n 寫回原句之後才畫
}

(async () => {
  // 平台記號:app.css 只在 win32 換掉系統的粗捲軸(preload 給的 process.platform;沒有就不掛,mac 一律走預設)
  if (window.blave.platform) document.documentElement.dataset.platform = window.blave.platform;
  // 用戶在設定裡選過的語言優先,沒選過才跟系統
  let savedLang = null;
  try { savedLang = localStorage.getItem("ws_lang"); } catch (_) { /* noop */ }
  setLang(savedLang || pickLang(await window.blave.getLocale()));
  syncLangControls();
  applyStatic();
  hasToken = await window.blave.hasBlaveToken();
  sideBooted = true; sideCvPaint();   // 左下角帳號那一格:token 讀到之前不畫(不然登入的人開機先閃一下「登入」、也誤記 side_cv_login)
  awakeLoad();                     // 防睡開關:啟動確認框要同步讀到它
  themeLoad(); themeShown();
  hoInit();                        // 「送上雲端 / 拉回」的功能開關(renderer/handoff.js;預設關 = 兩顆鈕都不畫)
  pubLoad().then(() => { acctPaintAcct(); cnFreePaint(); });   // 連結畫面尾註那句要的天數、綁卡前額度的數字;拿不到就不出
  // 進工作頁會用到排在 app.js 後面的腳本(chattabs.js 的 csInit／chatEl 等):前面幾個 await 若在 parser 跑完前就回來,先等 DOMContentLoaded
  if (document.readyState === "loading") await new Promise((r) => document.addEventListener("DOMContentLoaded", r, { once: true }));
  if (typeof libOwnedTok === "function") libOwnedTok();   // 開 app 已登入:自動開到買了沒裝那支上膛(renderer/library.js)
  if (typeof mktLoad === "function") await mktLoad();   // 主要市場:進工作頁前要知道還問不問(enterWorkspace → mktHold)
  const prev = await window.blave.loadConnection();
  // kind 說「用 Blave AI」但 token 不在(被撤銷後清掉、Keychain 讀不到、換了
  // 電腦),進工作頁會在左下角寫「已連結:Blave AI」,實際上引擎沒有 token 就走
  // 本機模式 —— 帳算在用戶自己的 Claude Code 訂閱上。那個 footer 不能說謊。
  if (prev && prev.kind === "blave" && !(await window.blave.hasBlaveToken())) {
    await window.blave.clearConnection();
    hasToken = false;
    paintBlaveBtn();
    detect();
    setHint({ text: t("conn.expired") });
    return;
  }
  if (prev && prev.kind) { enterWorkspace(prev.kind, prev); return; }
  if (typeof abFirstLoad === "function") abFirstLoad();   // 首開 A/B:連結畫面出來這一刻定組(renderer/market.js)
  paintBlaveBtn();
  detect();
})();


/* 全選:焦點在輸入框 → 照系統(選框裡的字);游標或選取落在聊天、報告閱讀區、策略報告裡 → 只選那一區;其餘照系統 */
const SELECT_REGIONS = "#chat-scroll, #rpt-read, .rp-panel";
document.addEventListener("keydown", (e) => {
  if (String(e.key).toLowerCase() !== "a" || !(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey) return;
  const f = document.activeElement;
  if (f && (f.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(f.tagName))) return;
  const sel = window.getSelection(), at = sel.anchorNode || f;
  const el = at && (at.nodeType === 1 ? at : at.parentElement);   // 錨在 document 上(nodeType 9)時沒有 parentElement:照系統
  const region = el && el.closest(SELECT_REGIONS);
  if (!region || !region.getClientRects().length) return;
  e.preventDefault();
  sel.selectAllChildren(region);
});

// 泡泡是最上層的暫態層:window capture 比 escTop、versions.js 的 capture、各選單自己的 Esc 都先跑,收掉看得見的泡泡就不往下傳
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !e.isComposing && e.keyCode !== 229 && tipEsc()) { e.preventDefault(); e.stopPropagation(); }
}, true);

/* 泡泡由 CSS 的 :hover / :focus-visible + .tip 帶出來的那幾種(.mp-tip、.tr-tipb、.rules-tipb、瀏覽器的 .ibtn):Esc 要收得掉(canon › Tooltip),
   但 CSS 狀態收不掉——給觸發點掛 data-tip-off(CSS 帶 :not([data-tip-off])),滑出或失焦再拿掉 */
// 回傳這一下有沒有收掉一個看得見的泡泡:有的話 Esc 只收泡泡、不往下關框(上面那個 window capture 監聽先呼叫它、收掉就 stopPropagation,escTop 收不到這一下;一次只關一層)
function tipEsc() {
  let shut = false;
  for (const x of [document.activeElement, ...document.querySelectorAll(":hover")]) {
    // 設定頁的開關與〔複製〕跟泡泡不相鄰(泡泡在 label 裡),靠 aria-describedby 認
    const desc = x && x.getAttribute && x.getAttribute("aria-describedby"), dt = desc && document.getElementById(desc);
    const tip = x && x.nextElementSibling && x.nextElementSibling.classList.contains("tip") ? x.nextElementSibling : dt && dt.classList.contains("tip") ? dt : null;
    if (!tip || x.hasAttribute("data-tip-off")) continue;
    const cs = getComputedStyle(tip); if (cs.display !== "none" && cs.visibility !== "hidden") shut = true;   // 延遲出現的那種(.rp-icw)藏著時是 visibility:hidden
    x.setAttribute("data-tip-off", "");
    const on = () => { x.removeAttribute("data-tip-off"); x.removeEventListener("blur", on); x.removeEventListener("mouseleave", on); };
    x.addEventListener("blur", on); x.addEventListener("mouseleave", on);
  }
  return shut;
}
