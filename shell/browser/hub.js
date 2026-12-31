/* 靈感捕捉頁開的分頁(spec inspiration-page-2026-12-29 §2.3):TradingView 格、網頁格各一格,點來源的共用一格。
   用戶的分頁不會自動收、畫面上也不能單獨關,所以每種只留一格:不然點幾個來源就把 8 頁佔滿,agent 也開不了頁。
   〔畫線回測〕那一格不在這裡(tv.js):上面可能有還沒存的線,不能被換掉。不 require electron。 */
"use strict";

const HOME = { tv: "https://www.tradingview.com/scripts/?script_type=strategies", web: "https://www.google.com/" };

/** d: { open(url), go(tab, view, url), tab(id), view(id), url(tab, view), at(url) → 正開著這個網址的分頁 | null, busy(), enabled(), emit, allowed(url) } */
function createHub(d) {
  const ids = {};   // tv / web / src → 分頁 id
  const at = (key) => { const t = ids[key] ? d.tab(ids[key]) : null; return t && ["queued", "loading", "ready"].includes(t.status) ? { t, v: d.view(t.id) } : null; };
  const closed = () => (!d.enabled() ? { state: "off" } : d.busy() ? { state: "busy" } : null);
  function fresh(key, url) {
    d.emit("pine_open", {});   // 下一個 user 分頁不進 agent 的瀏覽卡(同 tv.js)
    const r = d.open(url);
    if (!r || !r.tab || r.blocked || r.error) return null;
    ids[key] = r.tab.id; return r.tab;
  }
  return {
    /** 還開著就切過去、停在他上次看的地方;沒有才開預設那頁 */
    home(key) {
      if (!Object.prototype.hasOwnProperty.call(HOME, key)) return { state: "fail" };
      const no = closed(); if (no) return no;
      const x = at(key); if (x) return { id: x.t.id, existing: true, url: x.v ? d.url(x.t, x.v) : x.t.url };
      const t = fresh(key, HOME[key]); return t ? { id: t.id, existing: false, url: HOME[key] } : { state: "fail" };
    },
    /** 開一個來源。http(code):那一頁真的回了什麼 */
    source(url, http) {
      const no = closed(); if (no) return no;
      if (!d.allowed(url)) return { state: "fail" };
      const s = d.at(url); if (s && !(s.v.http >= 400)) { http(s.v.http); return { id: s.t.id, existing: true, url: d.url(s.t, s.v) }; }
      const x = at("src");
      if (x && !x.t.userTyped) {   // 他在那一頁打過字就不換掉,另開一格
        x.t.onHttp = http;
        if (x.v) d.go(x.t, x.v, url); else x.t.url = url;   // 還在排隊的:輪到它時開新的這一個
        return { id: x.t.id, existing: true, url };
      }
      const t = fresh("src", url); if (!t) return { state: "fail" };
      t.onHttp = http; return { id: t.id, existing: false, url };
    },
    adopt(from, to) { for (const k of Object.keys(ids)) if (ids[k] === from && to) ids[k] = to; },
  };
}

module.exports = { createHub, HOME };
