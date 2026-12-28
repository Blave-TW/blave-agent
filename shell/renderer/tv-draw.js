/* 〔TradingView〕:用戶自己的圖表開在中欄(agent 自己看得到那一頁:shell/browser/index.js openPage);把線複製貼進輸入框也收(spec tv-embedded-drawing-2026-12-24;主行程 shell/browser/tv.js)。
   入口在左下角選單(app.js amPaint)。用到 app.js 的 $ / t / takeAttachments / setAttachments / attachedFiles / trackFeature / addMsg / srSay、
   browser.js 的 BR / brTab / brEl / brExpand、pine-install.js 的 TV / tvPrefs、export.js 的 xpLocal——都在呼叫時才取。 */
const TD = { together: false, told: false };

/* ── 純邏輯(tests/check_shell_tv_draw.js 從原文切出來跑;這一段不准碰 DOM)── */
/* TradingView 的週期("240"、"1D")→ 畫面上寫的("4h"、"1d");秒線與認不得的回 "" */
function tdInterval(v) {
  const m = /^(\d{0,4})([DWMH]?)$/.exec(String(v == null ? "" : v).toUpperCase()), n = m ? Number(m[1] || 1) : 0;
  if (!m || !(m[1] || m[2]) || !n) return "";
  if (m[2]) return n + (m[2] === "M" ? "M" : m[2].toLowerCase());
  return n % 1440 === 0 ? n / 1440 + "d" : n % 60 === 0 ? n / 60 + "h" : n + "m";
}
const TD_LINES = ["LineToolTrendLine", "LineToolRay", "LineToolExtended", "LineToolInfoLine", "LineToolTrendAngle"];   // 同 lib/drawings.py TOOLS
const TD_LEVELS = ["LineToolHorzLine", "LineToolHorzRay"];
function tdKind(s) {
  if (TD_LEVELS.indexOf(s.type) >= 0) return "tv.d.level";
  if (s.type === "LineToolRectangle") return "tv.d.zone";
  if (TD_LINES.indexOf(s.type) < 0) return null;
  const p = (s.points || []).filter((x) => typeof x.time_t === "number" && typeof x.price === "number").sort((a, b) => a.time_t - b.time_t || a.offset - b.offset);
  return p.length < 2 || p[0].price === p[p.length - 1].price ? "tv.d.trend" : p[p.length - 1].price < p[0].price ? "tv.d.falling" : "tv.d.rising";
}
/* 附件列上的字:{ key, name, n }。標的、週期或種類讀不出來就只說這是一份畫線(name 是 null) */
function tdLabel(list) {
  const s = (list && list[0] && list[0].source) || {}, st = s.state || {}, sym = typeof st.symbol === "string" ? st.symbol.split(":").pop() : "";
  const kind = tdKind(s), iv = tdInterval(st.interval), ok = /^[A-Za-z0-9_.!\-\/]{1,40}$/.test(sym);
  return { kind: ok && kind ? kind : null, name: ok && kind ? sym + (iv ? " " + iv : "") : null, n: (list || []).length };
}
/* ── 純邏輯到此 ── */

function tdText(list) {
  const l = tdLabel(list), one = l.name ? l.name + " · " + t(l.kind) : t("tv.d.plain");
  return l.n > 1 ? t("tv.d.many", { what: one, n: l.n, more: l.n - 1 }) : one;
}
const tdCan = () => TV.draw === true && TV.on === true && xpLocal();   // 入口沒開、設定裡關掉內建瀏覽器、切到雲端視角:選單沒有這一列(同「送進 TradingView」)

const tdShown = () => !!(BR.exp && BR.exp.mode === "one" && brTab(BR.exp.id).tvd);

/* 把一份畫線掛上輸入框。還沒送出的畫線只留一份:新的換掉舊的;內容一樣就不動 */
function tdTake(files) {
  const f = files[0], before = attachedFiles, old = before.find((a) => a.file.drawing);
  if (old && JSON.stringify(old.file.drawing) === JSON.stringify(f.drawing)) return true;
  if (old) setAttachments(before.filter((a) => a !== old));
  if (!takeAttachments(files, "paste")) { if (old) setAttachments(before); return false; }
  if (old && f.drawing.length === 1 && !TD.told) { TD.told = TD.together = true; srSay(t("tv.d.together")); }
  tdHintPaint();
  return true;
}
/* 「一起測的線請一起選」只說一次;畫線送出或拿掉就收 */
function tdHintPaint() {
  if (!attachedFiles.some((a) => a.file.drawing)) TD.together = false;
  let h = $("attach-draw-hint");
  if (!TD.together) { if (h) h.remove(); return; }
  if (!h) { h = brEl("span", "attach-hint"); h.id = "attach-draw-hint"; h.setAttribute("role", "note"); $("attach-chips").append(h); }
  h.textContent = t("tv.d.together");
}

async function tdOpen() {
  if (!tdCan()) return;
  let r = null; try { r = await window.blave.tvOpen(); } catch (_) { r = null; }
  if (r && r.state === "off") { tvPrefs(); return; }
  if (r && r.state === "busy") { addMsg("sys", t("tv.sending")).dataset.i18n = "tv.sending"; srSay(t("tv.sending")); return; }
  if (!r || !r.id) return;
  trackFeature("tv_open");
  const x = brTab(r.id);
  if (!r.existing) { x.url = r.url; x.ph = "load"; }
  x.by = "user"; x.tvd = true;
  brExpand(r.id, true);
}

/* 中欄是圖表時,輸入框的提示字換成「畫條線,叫我測…」。圖表是不是 agent 看得了的由主行程說(browser/index.js chartOpen);
   接上券商、圖表載好都沒有事件,停在 TradingView 上時隔一下再問;視窗看不到、在雲端視角時不問,回來再問一次。只換這台電腦平常那一句,雲端與鎖住時的字不碰 */
const TD_PH_MS = 2000;
let tdPhSeq = 0, tdPhTimer = null;
function tdPhPaint(on) {
  const ta = $("ta"), from = on ? "ws.placeholder" : "chat.ph.draw", to = on ? "chat.ph.draw" : "ws.placeholder";
  if (ta.dataset.i18nPh === from) { ta.dataset.i18nPh = to; ta.placeholder = t(to); }
}
async function tdPhSync() {
  const seq = ++tdPhSeq, one = BR.exp && BR.exp.mode === "one" ? brTab(BR.exp.id) : null;
  clearTimeout(tdPhTimer);
  if (!one || !/^https:\/\/([\w-]+\.)*tradingview\.com\//i.test(String(one.url || ""))) { tdPhPaint(false); return; }
  if (document.visibilityState !== "visible" || (typeof ENV !== "undefined" && ENV.cur === "cloud")) return;
  let on = false; try { on = (await window.blave.browserChartOpen(sessionId)) === true; } catch (_) { on = false; }
  if (seq !== tdPhSeq) return;
  tdPhPaint(on);
  tdPhTimer = setTimeout(tdPhSync, TD_PH_MS);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") tdPhSync(); });
