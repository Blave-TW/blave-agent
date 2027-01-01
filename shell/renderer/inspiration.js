/* 靈感捕捉(spec inspiration-page-2026-12-29;主行程那半在 shell/ideas.js,介面 inspiration-contract-2026-12-30):側欄第一項。
   渠道格＋歷史、找靈感那一輪結束後的鈕、從對話鈕走進策略庫後的失敗句、分頁牆自動開合。〔找靈感〕框在 newstrategy.js。
   中欄互斥跟策略庫同一組:libLeave 一併收這一頁,打開時收策略庫與報告;誰該出現由 trade.js 的 envShowMain 問 insShowMain。
   接在 library.js 之後載入;用到的 app.js / trade.js / browser.js / answers.js 都在呼叫時才取。 */

/* ── 純邏輯(tests/check_shell_inspiration.js 從原文切出來跑;這一段不准碰 DOM / i18n)── */
// 渠道表(agent 去哪裡找):找靈感框、送出的句子都只讀這一張。acct = 會帶著用戶在內建瀏覽器登入的帳號(第一次要提醒)
const INS_CH = [
  { id: "lib", name: "lib.nav" },
  { id: "tv", name: "tv.d.open", acct: true },
  { id: "web", name: "ins.web" },
];
const INS_N = 3;     // 一次找幾個
const INS_MAX = 7;   // 一輪最多存幾個(主行程同一個數):鈕最多這麼多顆
// 策略庫那格要不要寫「沒方案」;有方案、查不到、沒登入、雲端都不寫。g = libGrouping 的回傳
function insNoPlan(g, env) { return env !== "cloud" && (g === "no_plan" || g === "no_card" || g === "no_balance"); }
// 記住的勾選 → 這次的勾選:沒記過 = 全勾;不認得的丟掉;記的是空的就照空的
function insPicked(raw) {
  let v = null;
  try { v = JSON.parse(raw); } catch (_) { v = null; }
  const all = INS_CH.map((c) => c.id);
  return Array.isArray(v) ? all.filter((id) => v.includes(id)) : all;
}
/* 送出的那句。s = { msg, topicTpl, ch(渠道名,已串好), mkt }。方向:控制字元換空白 → 連續空白合併 → 去頭尾 → 截 40;空的就不帶那段。
   四個佔位各只准出現一次,範本壞掉回 null(寧可不送);一次替換,方向裡打了「{mkt}」也不會再被換掉 */
function insMsg(topic, s) {
  const once = (tpl, k) => typeof tpl === "string" && tpl.split("{" + k + "}").length === 2;
  if (!s || !["ch", "n", "mkt", "topic"].every((k) => once(s.msg, k)) || !once(s.topicTpl, "t") || !s.ch || typeof s.mkt !== "string") return null;
  const tp = String(topic == null ? "" : topic).replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, 40);
  const sub = { ch: s.ch, n: String(INS_N), mkt: s.mkt, topic: tp ? s.topicTpl.split("{t}").join(tp) : "" };
  return s.msg.replace(/\{(ch|n|mkt|topic)\}/g, (_m, k) => sub[k]);
}
// 中文字跟拉丁字之間才留空白(「安裝並回測 BTC 通道突破」「安裝並回測均線突破」)
function insJoin(a, b, zh) { return zh && /[\u3400-\u9fff\u3001-\u301f\uff00-\uffef]$/.test(a) && /^[\u3400-\u9fff\u3001-\u301f\uff00-\uffef]/.test(b) ? a + b : a + " " + b; }
// 歷史要畫的列:清單(新的在前)+ 這次開頁期間刪掉、還能復原的。order = 上次畫的 id 順序:刪掉的留在原位(同一輪存的幾筆時間一樣,不能靠日期),沒畫過的在最前面
function insRows(items, del, order) {
  const have = new Set(items.map((x) => x.id)), at = (x) => order.indexOf(x.id);
  return [...items, ...[...del.values()].filter((x) => !have.has(x.id)).map((x) => ({ ...x, deleted: true }))].sort((a, b) => at(a) - at(b));
}
// 這一輪找靈感會不會開網頁:只勾策略庫不開分頁牆
function insFindWeb(find) { return !!(find && Array.isArray(find.ch) && find.ch.some((c) => c !== "lib")); }
/* ── 純邏輯到此 ── */

// 格子 = 用戶自己動手的地方(跟渠道表分開:請 agent 找的那顆在右上)。名稱是動作,不是渠道名
const INS_TILES = [
  { id: "lib", name: "ins.t.lib", icon: null },
  { id: "tv", name: "ins.t.tv", icon: ["M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z", "M14 2v6h6", "m10 12-2 2.5 2 2.5", "m14 12 2 2.5-2 2.5"] },
  { id: "draw", name: "wf.draw", icon: ["M12 20h9", "M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"] },   // 畫線入口關著就不出這格
];
const INS_MARK = "M0 108.973 A90 90 0 0 1 76.668 108.182 A20 20 0 0 0 105 90 A45 45 0 0 1 180 56.459 L180 180 L0 180 Z";   // Blave 記號(同首頁淡化那顆)
const INS_FEATURE = { lib: "ins_lib", tv: "ins_tv" };
const INS_MON = ["M4 3h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z", "M8 21h8", "M12 17v4"];
const INS = { bags: { local: { open: false }, cloud: { open: false } }, sig: null, items: null, failed: false, err: null, del: new Map(), seen: null, seq: 0, run: new Map() };
const insBag = (env) => INS.bags[(env || libEnv()) === "cloud" ? "cloud" : "local"];
const insShown = () => !document.getElementById("ins").hidden;   // 開機時可能比 app.js 早問到
const insSep = () => (LANG === "zh" ? "，" : ", ");
function insSvg(paths, cls, box) {
  const NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg");
  s.setAttribute("class", cls); s.setAttribute("viewBox", box || "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  paths.forEach((d) => { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.appendChild(p); });
  return s;
}

/* ── 開 / 關 / 中欄互斥 ── */
async function insOpen(o) {
  const B = insBag();
  if (typeof trLeave === "function") trLeave(libEnv());
  libLeave();
  if (typeof rptLeave === "function") rptLeave();
  if (libEnv() === "local") await stratSelect(null); else if (typeof rpCloudSelect === "function") await rpCloudSelect(null);
  B.open = true;
  if (B !== insBag()) return;   // 等的時候切走了:只記下這一邊是開著的
  envShowMain();
  libIdeaSync(); libLoad(false);   // 〔找靈感〕能不能用、策略庫那格有沒有方案
  const h = $("ins-h"); if (h.offsetParent) h.focus({ preventScroll: true });
  if (!(o && o.silent)) libTrack("ins_open");
}
function insLeave(env) {
  const B = insBag(env);
  if (!B.open) return;
  B.open = false;
  if (B === insBag()) { $("ins").hidden = true; $("ins-nav").removeAttribute("aria-current"); insUndoClear(); }
}
// envShowMain 排在 libShowMain 之後。側欄這一項在策略庫開著時也是選中(策略庫從這一頁進去)
function insShowMain(gate) {
  const on = !gate && insBag().open, was = insShown();
  if (on) { ["rp", "tr", "po", "main-empty"].forEach((id) => { $(id).hidden = true; }); ["tr-nav", "po-nav"].forEach((id) => $(id).removeAttribute("aria-current")); }
  $("ins").hidden = !on;
  if (on || (!gate && libBag().open)) $("ins-nav").setAttribute("aria-current", "page"); else $("ins-nav").removeAttribute("aria-current");
  if (on) { insSync(); if (!was || INS.env !== libEnv()) { INS.env = libEnv(); INS.err = null; insHistPaint(); if (libEnv() === "local") insHistLoad(); } }
  else if (was) insUndoClear();
}
function insNavGo() {
  if (libBag().open && !$("lib").hidden) { sideReclick(null, () => insOpen()); return; }
  if (insBag().open && insShown()) { sideReclick(null); return; }
  brYield(); insOpen();
}
function insRepaint() { INS.sig = null; if (insShown()) { insSync(); insHistPaint(); } insFailSync(); }

/* ── 格子 ── */
// 指紋沒變就不碰 DOM(焦點與 hover 留著);變了整排重建,焦點還給同一顆
function insSync() {
  if (!insShown()) return;
  const env = libEnv(), c = libCtx(), no = insNoPlan(libGrouping(c), env), draw = typeof TV !== "undefined" && TV.draw === true;
  const key = JSON.stringify([LANG, env, no, draw, libFindOn()]);
  if (key === INS.sig) return;
  INS.sig = key;
  $("ins-find").hidden = !libFindOn();
  const g = $("ins-chs"), a = document.activeElement, back = g.contains(a) ? a.dataset.f : null;
  g.replaceChildren(...INS_TILES.filter((x) => x.id !== "draw" || draw).map((x) => insCell(x, env, no)));
  if (back) { const n = g.querySelector('[data-f="' + back + '"]'); if (n) n.focus({ preventScroll: true }); }
}
function insCell(ch, env, no) {
  const row = libEl("div", "hub-r"), b = libEl("button", "hub-i"), mark = libEl("span", "mark"), tt = libEl("span", "tt", t(ch.name));
  b.type = "button"; b.dataset.f = "ch-" + ch.id;
  mark.setAttribute("aria-hidden", "true");
  mark.append(ch.icon ? insSvg(ch.icon, "ic") : insSvg([INS_MARK], "logo", "0 0 180 180"));
  b.append(mark, tt); row.append(b);
  b.addEventListener("click", () => (ch.id === "draw" ? insDraw() : insGo(ch.id)));
  if (ch.id === "lib") {   // 〔看方案〕在策略庫裡
    if (no) tt.append(libEl("small", "", t("ins.noPlan")));
    return row;
  }
  if (env === "cloud") {   // 其餘幾格在這台電腦上開
    const m = libEl("span", "mon"); m.title = t("env.local"); m.append(insSvg(INS_MON, "ic")); row.append(m);
    b.setAttribute("aria-label", t(ch.name) + insSep() + t("env.local"));
  }
  return row;
}
function insGo(id) {
  libTrack(INS_FEATURE[id]);
  if (id === "lib") { libOpen(); return; }
  insPage(() => window.blave.hubOpen(id));
}
// 〔畫線回測〕:用戶自己的圖表,走現有那一格;雲端先切回來、瀏覽器關著先停在開關
async function insDraw() {
  if (!(await insReady())) return;
  if (!tdCan()) await tvPrefs();   // 剛在設定打開:TV 的開關是快取
  tdOpen();
}
// 雲端視角:先切回這台電腦,停在這一頁(瀏覽器疊在它上面,按 ✕ 回到這裡)
async function insLocal() {
  if (libEnv() === "local") return true;
  if (!envSwitchGuarded("local")) return false;
  await insOpen({ silent: true });
  return libEnv() === "local";
}
async function insReady() {
  if (!(await insLocal())) return false;
  await libIdeaSync();
  if (LIB.brOn === true) return true;
  insBrOff(); return false;
}
async function insPage(ask) { if (await insReady()) await insShow(await insAsk(ask)); }
async function insAsk(ask) { try { return await ask(); } catch (_) { return null; } }
/* 主行程開頁的回傳(hubOpen / ideaOpen / ideaOpenLink 同一套);開不了就留在原頁 */
async function insShow(r) {
  if (!r) return;
  if (r.lib) { await insLib(r.lib, false, r.gone === true); return; }
  if (r.state === "off") { insBrOff(); return; }
  if (r.state === "busy") { addMsg("sys", t("tv.sending")).dataset.i18n = "tv.sending"; srSay(t("tv.sending")); return; }
  if (r.state === "missing") { insHistLoad(); return; }
  if (!r.id || (libEnv() === "cloud" && !envSwitchGuarded("local"))) return;
  const x = brTab(r.id);
  if (!r.existing) { x.url = r.url; x.ph = "load"; }
  x.by = "user"; if (r.tvd) x.tvd = true;
  await brExpand(r.id, true);
}
// 內建瀏覽器關著:開設定,停在那個開關(那一顆是讀完偏好才長出來的,等它)
async function insBrOff() {
  await setOpen(); setCat("rules");
  for (let i = 0; i < 40 && !$("set-scrim").hidden; i++) {
    const sw = $("br-sw");
    if (sw) { sw.scrollIntoView({ block: "center" }); sw.focus(); return; }
    await new Promise((res) => setTimeout(res, 50));
  }
}
/* 對話裡的連結(app.js chatLink):歷史裡有的點子來源在 app 裡開,其餘照舊走系統瀏覽器 */
async function insLink(url) {
  const r = typeof window.blave.ideaOpenLink === "function" ? await insAsk(() => window.blave.ideaOpenLink(url)) : null;
  if (!r || r.state === "none") { window.blave.openExternal(url); return; }
  await insShow(r);
}

/* ── 歷史(只在這台電腦)── */
// err = 剛才那一下刪除／復原沒成:{ key, id };重讀之後那一列還在才留著,整份讀不到就不講
async function insHistLoad(err) {
  const seq = ++INS.seq;
  if (err !== undefined) INS.err = null;
  const r = await insAsk(() => window.blave.ideaList());
  if (seq !== INS.seq) return;
  INS.failed = !(r && r.ok === true && Array.isArray(r.items));
  if (!INS.failed) {
    INS.items = r.items;
    r.items.forEach((x) => INS.del.delete(x.id));
  }
  if (err && insShown()) INS.err = err;
  if (INS.err && (INS.failed || !(INS.err.key === "cs.delFail" ? INS.items.some((x) => x.id === INS.err.id) : INS.del.has(INS.err.id)))) INS.err = null;
  insHistPaint();
}
// 〔重試〕:整塊重畫,那顆鈕會換掉。還是讀不到就念一次、焦點回到鈕;讀到了鈕就沒了,焦點交給這一頁的標題
async function insRetry() {
  await insHistLoad();
  if (!insShown()) return;
  if (INS.failed) srSay(t("ins.histErr"));
  const a = document.activeElement;
  if (!a || a === document.body) { if (INS.failed) insHistFocus("retry"); else $("ins-h").focus({ preventScroll: true }); }
}
function insHistPaint() {
  const box = $("ins-hist"), local = libEnv() === "local", rows = local && !INS.failed && INS.items ? insRows(INS.items, INS.del, [...(INS.seen || [])]) : [];
  const a = document.activeElement, back = box.contains(a) ? a.dataset.f : null;
  box.hidden = !(local && (INS.failed || rows.length));
  box.replaceChildren();
  if (box.hidden) return;
  box.append(libEl("h6", "", t("ud.sec.hist")));
  if (INS.failed) {
    const re = libEl("button", "btn-out", t("lib.retry")); re.type = "button"; re.dataset.f = "retry"; re.addEventListener("click", insRetry);
    box.append(libEl("p", "hist-err", t("ins.histErr")), re); return;
  }
  if (INS.err) { const p = libEl("p", "hist-err", t(INS.err.key)); p.setAttribute("role", "status"); box.append(p); }
  const tbl = libEl("table", "pf-tbl ud-tbl"), head = libEl("thead", "sr-only"), hr = libEl("tr"), body = libEl("tbody");
  tbl.setAttribute("aria-label", t("ud.sec.hist"));
  ["ins.h.idea", "ins.h.src", "ins.h.date"].forEach((k) => { const h = libEl("th", "", t(k)); h.scope = "col"; hr.append(h); });
  hr.append(libEl("td")); head.append(hr);
  let n = 0;
  rows.forEach((x) => { const tr = insRow(x); if (INS.seen && !INS.seen.has(x.id)) { tr.className = "fresh"; tr.style.animationDelay = Math.min(n++, 7) * 70 + "ms"; } body.append(tr); });
  INS.seen = new Set(rows.map((x) => x.id));
  tbl.append(head, body); box.append(tbl);
  if (back) { const f = [...box.querySelectorAll("[data-f]")].find((e) => e.dataset.f === back); if (f) f.focus({ preventScroll: true }); }
}
function insRow(x) {
  const tr = libEl("tr"), idea = libEl("td"), src = libEl("td", "src"), date = libEl("td", "mono end"), del = libEl("td", "del");
  if (x.deleted) {
    idea.className = "u"; idea.colSpan = 2; idea.textContent = t("ins.deleted");
    const u = libEl("button", "btn-quiet hit44", t("ins.undo")); u.type = "button"; u.dataset.f = "undo-" + x.id;
    u.addEventListener("click", () => insUndo(x.id));
    date.className = "end"; date.append(u); tr.append(idea, date, del);
    return tr;
  }
  idea.textContent = x.idea; idea.title = x.idea;
  const s = libEl("button", "src-a s1"), who = x.ch === "tv" && x.author ? x.author : "", name = x.ch === "web" ? x.host || t("ins.web") : t(x.ch === "lib" ? "lib.nav" : "tv.d.open");
  s.type = "button"; s.dataset.f = "src-" + x.id;
  s.append(libEl("span", "sa", name + (who ? " " : ""))); if (who) s.append(libEl("span", "sn", who));
  s.title = name + (who ? " " + who : "");
  s.addEventListener("click", () => insSrc(x));
  src.append(s); if (x.gone === true) src.append(libEl("small", "", t("ins.gone")));
  const d = new Date(x.date); date.textContent = String(d.getMonth() + 1).padStart(2, "0") + "/" + String(d.getDate()).padStart(2, "0");
  const b = libEl("button", "hx", "✕"); b.type = "button"; b.dataset.f = "del-" + x.id; b.title = t("ud.del"); b.setAttribute("aria-label", t("ins.pair", { a: t("ud.del"), b: x.idea }));
  b.addEventListener("click", () => insDel(x)); del.append(b);
  tr.append(idea, src, date, del);
  return tr;
}
function insSrc(x) {
  libTrack("ins_src");
  const ask = () => window.blave.ideaOpen(x.id);
  if (x.ch === "lib") insAsk(ask).then(insShow); else insPage(ask);   // 策略庫不用瀏覽器
}
async function insDel(x) {
  const r = await insAsk(() => window.blave.ideaDelete(x.id));
  if (!r || r.ok !== true) { await insHistLoad({ key: "cs.delFail", id: x.id }); return; }
  libTrack("ins_del"); INS.err = null;
  INS.del.set(x.id, x); INS.items = (INS.items || []).filter((k) => k.id !== x.id);
  insHistPaint(); insHistFocus("undo-" + x.id);
}
async function insUndo(id) {
  const r = await insAsk(() => window.blave.ideaUndo(id));
  const ok = !!r && r.ok === true;
  if (ok) INS.del.delete(id);
  await insHistLoad(ok ? null : { key: "ud.err.save", id }); insHistFocus("src-" + id);
}
function insHistFocus(k) { const n = [...$("ins-hist").querySelectorAll("[data-f]")].find((e) => e.dataset.f === k); if (n) n.focus({ preventScroll: true }); }
// 離開這一頁:〔復原〕跟主行程記憶體裡那幾筆一起沒了
function insUndoClear() { INS.err = null; if (!INS.del.size) return; INS.del.clear(); try { window.blave.ideaUndoClear(); } catch (_) { } }

/* ── 找靈感那一輪的分頁牆:開第一頁時自動打開一次、找完收起;用戶正在看某一頁就不開也不收 ── */
function insWallOpen(b) {
  if (b.insWall || typeof turnRec === "undefined" || !insFindWeb(turnRec.find) || tabBg() || libEnv() !== "local") return;
  b.insWall = true;
  if (!BR.exp) brWall(b, true);
}
function insWallClose(b) { if (BR.exp && BR.exp.auto && BR.exp.block === b) brCollapse(false); }

/* ── 結果下面的鈕(只有找靈感那一輪;ideas = 主行程存下來的點子)── */
async function insTurnEnd(ok, ideas) {
  if (!ok || !Array.isArray(ideas) || !ideas.length) return;
  const host = turnAiBubbles.filter((b) => b.parentNode).pop(), list = ideas.slice(0, INS_MAX);
  if (!host) return;
  if (!LIB.data && list.some((x) => x.ch === "lib")) {   // 這次開 app 還沒進過策略庫:先有清單才知道標題、價格、能不能買
    await libLoad(false);
    for (let i = 0; i < 50 && !LIB.data && LIB.loading; i++) await new Promise((res) => setTimeout(res, 100));
  }
  for (let n = host.nextElementSibling; n; n = n.nextElementSibling) if (n.classList.contains("you")) return;   // 等清單的時候又送了一句
  const picks = list.map((x) => (x.ch === "lib" ? insPickLib(x.lib) : { label: t("ins.bt", { name: x.name }), ch: x.ch })).filter(Boolean);
  if (!host.parentNode || !picks.length) return;
  const at = performance.now();   // 防誤觸同答案鈕
  const el = ansBuild(picks.map((p) => p.label), 0, (i) => { if (performance.now() - at >= motionBaseMs()) insPick(picks[i], host); });
  el.classList.add("ins-ans");
  const f = host.querySelector(".ins-fail"); if (f) f.before(el); else host.appendChild(el);
  ansLayout(el);
  srSay(t("ans.say", { s: picks.map((p) => p.label).join(LANG === "en" ? "; " : "；") }));
}
function insPickLib(id) {
  const s = libFind(id), st = s ? libCtaOf(s, "local").state : null;
  if (st === "free" || st === "owned") return { label: insJoin(t("lib.use"), s.title, LANG === "zh"), id, ch: "lib_free", title: s.title };
  if (st === "paid") return { label: t("lib.buy", { price: insJoin(s.title, libPriceText(s) || "—", false) }), id, ch: "lib_paid", title: s.title };
  return null;
}
function insPick(p, host) {
  try { window.blave.trackEvent("idea_pick", { ch: p.ch }); } catch (_) { }
  if (!p.id) { submitMessage(p.label, { src: "button" }).then((ok) => { if (ok && !tabBg()) $("ta").focus(); }); return; }
  const old = INS.run.get(p.id); if (old && old.el) old.el.remove();
  INS.run.set(p.id, { host, title: p.title, dl: null, el: null });
  insLib(p.id, true);
}
// 送出下一句(任何入口):上一輪的鈕收掉;失敗那句留著
function insSettle() { const c = chatEl(); if (c && c.querySelectorAll) c.querySelectorAll(".ins-ans").forEach((el) => { if (el._ro) el._ro.disconnect(); el.remove(); }); }

// 找不到一支的時候是哪一種:"gone" 只在清單跟「已下架」都真的讀到、還是沒有;其餘都是不知道(unread)
async function insLibRead(id) {
  let off, seq;
  await libLoad(false);
  do {   // 等的時候清單又重抓了(回前景、登入、買了):上面那次作廢,等新的那一次的結果
    while (LIB.loading) await new Promise((r) => setTimeout(r, 50));
    seq = LIB.seq; off = await LIB.offRead;
  } while (seq !== LIB.seq);
  return libFind(id) ? "found" : LIB.data && !LIB.loading && !LIB.failed && off === true ? "gone" : "unread";
}
/* 開那支策略的詳情;run = 接著走主鈕那一條(現有的確認框 / 購買框)。沒卡錢包又不夠的停在主鈕:那顆有時會直接開付款頁,鈕下的說明他還沒看到 */
async function insLib(id, run, gone) {
  if (libEnv() === "cloud" && !envSwitchGuarded("local")) return;
  await libLoad(false);
  if (libEnv() !== "local") return;
  brYield();
  const here = !gone && !!libFind(id);
  libBag().detail = here ? id : null;   // 開出來就是這一支,不先閃上次看的那支
  await libOpen({ silent: true });
  const st = here ? "found" : gone ? "gone" : await insLibRead(id);
  if (libEnv() !== "local" || $("lib").hidden || (!here && libBag().detail)) return;   // 等的時候離開了,或自己點開了別支
  if (st !== "found") { LIB.gone = st === "gone" ? true : LIB.data ? "unread" : false; libPaint(); return; }   // 一份都沒有時,清單那格自己會寫讀不到
  libShowDetail(id, true);
  if (!run) return;
  await libBalLoad();
  const s = libFind(id);
  if (!s || libEnv() !== "local" || $("lib").hidden || libBag().detail !== id || !envCanSwitch()) return;
  const c = libCtaOf(s), m = libCtaMain();
  if (c.state === "free" || c.state === "owned") libAsk(s, m);
  else if (c.state === "paid" && !c.short) libBuyBox(s, "confirm", m, {});
  else if (m) m.focus();
}
/* 沒裝成、刷了沒買成:詳情開著由主鈕下面那一格講;用戶離開了就畫在那排鈕的下面,回到詳情再收掉。
   LIB.dlFail 離開詳情會清掉,這裡自己留一份(r.dl);libSync / libPaint / libShowMain 都會叫 */
function insFailSync() {
  INS.run.forEach((r, id) => {
    if (LIB.dlFail && LIB.dlFail.id === id) r.dl = LIB.dlFail.kind; else if (LIB.pending.has(id)) r.dl = null;
    const bb = libBbLines(LIB.bbRes.get(id)), B = LIB.bags.local;
    const here = !$("lib").hidden && libEnv() === "local" && (B.detail === id || (!B.detail && (LIB.gone === true || LIB.bbTop)));
    const txt = here ? "" : bb.length ? bb.map(libBbText).join(LANG === "zh" ? "" : " ") : r.dl ? t(libDlKey(r.dl)) : "";
    if ((r.el ? r.el.dataset.txt : "") === txt) return;
    if (r.el) { r.el.remove(); r.el = null; }
    if (!txt) return;
    const p = libEl("p", "ins-fail"), m = libEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); p.setAttribute("role", "status"); p.dataset.txt = txt;
    p.append(m, libEl("span", "", t("ins.pair", { a: r.title, b: txt }))); r.host.appendChild(p); r.el = p;
  });
}

/* ── 接線(app.js 之前載入:只用 getElementById)── */
(function insWire() {
  const g = (id) => document.getElementById(id);
  g("ins-nav").addEventListener("click", insNavGo);
  g("ins-find").addEventListener("click", (e) => ideaGo(e.currentTarget, "ins"));
  g("lib-hub").addEventListener("click", () => insOpen());
  if (window.blave && typeof window.blave.onIdeasChanged === "function") window.blave.onIdeasChanged(() => { if (insShown() && libEnv() === "local") insHistLoad(); });
})();
