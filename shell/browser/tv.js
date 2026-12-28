/* 〔TradingView〕:用戶自己開的那一格圖表(spec tv-embedded-drawing-2026-12-24):開哪一頁、登入前後帶他去哪、複製權限。
   agent 看這一頁、在上面動手是 index.js(pageNo、doAct)與 tvgate.js 的事,這裡不碰頁面內容、不讀剪貼簿。
   不 require electron:要用的都由 index.js 給(tests/check_shell_browser_tv.js)。 */
"use strict";
const { onTv, TV_CHART } = require("./pine");

const TV_SIGNIN = "https://www.tradingview.com/accounts/signin/?next=/chart/";
const PERM = "clipboard-sanitized-write";   // 網頁要得到的唯一一項:把用戶按下複製的東西寫進剪貼簿。讀取權限永遠不給
const BACK_AFTER_MS = 4000;                 // 登入成功後等那一頁自己轉回圖表,過了還在登入頁才替他轉

const permOk = (perm, mine, d) => perm === PERM && mine === true && !!d && d.isMainFrame === true && onTv(d.requestingUrl || "");
const pathOf = (url) => { try { return new URL(String(url)).pathname; } catch (_) { return ""; } };
const isChart = (url) => onTv(url) && /^\/chart(\/|$)/.test(pathOf(url));
const isSignin = (url) => onTv(url) && /^\/accounts\/signin(\/|$)/.test(pathOf(url));

/** d: { open(url), go(tab, view, url), tab(id), view(id), url(tab, view), busy(), enabled(), signed() → 有沒有登入(Promise<boolean>), touched(view) → 用戶動過這一頁沒有, emit, sleep, log? } */
function createTv(d) {
  let id = null, opening = null, bounced = false;
  const note = (o) => { if (d.log) try { d.log(Object.assign({ ts: new Date().toISOString() }, o)); } catch (_) { /* 寫不進去就算了 */ } };
  const live = () => { const t = id ? d.tab(id) : null, v = t ? d.view(t.id) : null; return t && v && (t.status === "loading" || t.status === "ready") ? { t, v } : null; };
  const owns = (tabId) => !!tabId && tabId === id;
  const at = (x) => { const u = d.url(x.t, x.v); return isChart(u) ? "chart" : isSignin(u) ? "signin" : onTv(u) ? "site" : "off"; };
  // 問不到就當有登入:不能因為這一問壞掉就把人擋在外面
  const signed = async () => { try { return (await d.signed()) === true; } catch (_) { return true; } };

  async function openNow() {
    const inn = await signed(), home = inn ? TV_CHART : TV_SIGNIN;
    if (!d.enabled()) return { state: "off" };
    if (d.busy()) return { state: "busy" };   // 「送進 TradingView」正在貼:切走中欄會讓它失敗
    const x = live(), q = id ? d.tab(id) : null;
    if (x) {
      const p = at(x);
      // 登入中途失效、圖表又不在畫面上:先把那一頁帶回來,上面可能有還沒存的線;已經在畫面上還按,才去登入
      const go = p === "off" || (inn ? p === "signin" : p !== "signin" && (p !== "chart" || x.t.visible === true || !d.touched(x.v)));
      note({ ev: "open", signed: inn, page: p, go });
      if (go) { bounced = false; d.go(x.t, x.v, home); }
      return { id, existing: true, url: go ? home : d.url(x.t, x.v) };
    }
    if (q && q.status === "queued") return { id, existing: true, url: q.url || home };
    note({ ev: "open", signed: inn, page: "new" });
    d.emit("pine_open", {});   // 下一個 user 分頁不進 agent 的瀏覽卡(同 pine.js);只有真的開新分頁才送
    const r = d.open(home);
    if (!r || !r.tab || r.blocked || r.error) return { state: "fail" };
    id = r.tab.id; bounced = false;
    return { id, existing: false, url: home };
  }
  function open() { return opening || (opening = openNow().finally(() => { opening = null; })); }   // 連按兩下只開一格

  /* 換了一份文件。沒登入的人停在圖表頁只會被註冊牆擋住:帶他去登入頁,一次;他自己又回到圖表就不再帶 */
  async function navigated(tabId) {
    if (!owns(tabId)) return;
    const x = live(); if (x && at(x) === "chart" && !bounced && !(await signed()) && owns(tabId)) {
      const y = live(); if (y && at(y) === "chart") { bounced = true; note({ ev: "signin" }); d.go(y.t, y.v, TV_SIGNIN); }
    }
  }
  /* 登入狀態變了(只收有沒有,不收值)。登入頁沒有自己轉回圖表就替他轉 */
  async function cookie(there) {
    note({ ev: "login", there: there === true });
    if (there) {
      const x = live(); if (x && at(x) === "signin") { await d.sleep(BACK_AFTER_MS); const y = live(); if (y && at(y) === "signin" && (await signed())) { note({ ev: "back" }); d.go(y.t, y.v, TV_CHART); } }
    }
  }

  return {
    open, owns, navigated, cookie,
    adopt(from, to) { if (owns(from) && to) id = to; },
    /** session 的兩支權限 handler 共用。wcTabId = 要權限的那個 webContents 是哪一格(不是分頁就 null) */
    allow(via, wcTabId, perm, details) {
      const mine = owns(wcTabId), ok = permOk(perm, mine, details);
      if (mine) note({ ev: "permission", via, name: String(perm).slice(0, 40), main: !!(details && details.isMainFrame), ok });
      return ok;
    },
    /** 這一格裡「在新分頁開」的 tradingview.com 連結:留在同一格 */
    sameTab: (tabId, url, disposition) => owns(tabId) && disposition !== "new-window" && onTv(url),
  };
}

module.exports = { createTv, permOk, isChart, isSignin, PERM, TV_SIGNIN, BACK_AFTER_MS };
