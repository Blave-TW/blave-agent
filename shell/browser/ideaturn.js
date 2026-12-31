// 靈感捕捉在這一輪的兩件事(純函式;tests/check_shell_idea_turn.js):
//   1. 閘:〔找靈感〕沒勾的渠道,agent 用這個瀏覽器開不到(spec inspiration-page-2026-12-29 §3.1a)
//   2. idea_save:來源由這裡核,agent 不能自己編(§3.4)
// 紀錄照回合代號各存一份,不看誰拿著租約:只勾策略庫的那一輪從頭到尾不碰瀏覽器,也存得進去。
"use strict";
const tvg = require("./tvgate");
const { urlKey, place, line, LEN } = require("../ideas");

const TURN_MAX = 7, SOURCE_MAX = 2;
const NOT_PICKED = "not_picked";

/** 這一輪沒勾的渠道 → { reason, host };沒有 find、或勾了 → null */
function offList(find, url) {
  if (!find || find.ch.includes(tvg.page(url) ? "tv" : "web")) return null;
  let host = ""; try { host = new URL(String(url)).hostname; } catch (_) { /* 不是網址 */ }
  return { reason: NOT_PICKED, host };
}
/** 這支工具這一輪整支用不到(只勾策略庫 → 全部;沒勾網頁 → 搜尋) */
const toolOff = (find, name) => !!find && (!find.ch.some((c) => c !== "lib") || (name === "browser_search" && !find.ch.includes("web")));

/** save(row, mine) → { ok, id? }(shell/ideas.js add) */
function createTurns(save) {
  const turns = new Map();
  return {
    /** 回這一輪已存的點子(活的陣列:回合結束後主行程照樣拿得到) */
    begin(key, find, libIds) {
      const t = { find: find || null, lib: new Set(libIds || []), pages: new Map(), tabs: new Map(), ideas: [], mine: new Set(), said: new Set(), per: new Map() };
      turns.set(key, t); return t.ideas;
    },
    end(key) { turns.delete(key); },
    find: (key) => { const t = turns.get(key); return t ? t.find : null; },
    /** agent 讀完一頁(browser_read)。url = 他拿到的那個網址,keep = 要存的(拿掉像祕密的參數);他傳哪一個都認 */
    readPage(key, url, keep) { const t = turns.get(key); if (t) for (const k of [urlKey(url), urlKey(keep)]) if (k) t.pages.set(k, keep || url); },
    /** agent 看了用戶自己開著的那一頁:記讀到當下的網址,他之後換頁也不變 */
    readTab(key, alias, url) { const t = turns.get(key); if (t && urlKey(url)) t.tabs.set(alias, url); },
    /** 回 null = 存好了;否則錯誤代號 */
    save(key, args) {
      const t = turns.get(key); if (!t) return "browser_off";
      const a = args || {}, idea = line(a.idea, LEN.idea), name = line(a.name, LEN.name);
      const given = ["url", "library_id", "tab"].filter((k) => a[k] !== undefined && a[k] !== null && a[k] !== "");
      if (!idea || !name || given.length !== 1) return "invalid_args";
      let row;
      if (given[0] === "library_id") { if (!t.lib.has(a.library_id)) return "source_unread"; row = { ch: "lib", library_id: a.library_id }; }
      else {
        const url = given[0] === "tab" ? t.tabs.get(String(a.tab)) : t.pages.get(urlKey(a.url)), at = url && place(url);
        if (!at) return "source_unread";
        row = { ch: at.ch, url, author: a.author };
      }
      const from = row.ch === "lib" ? "lib:" + row.library_id : urlKey(row.url), same = JSON.stringify([from, idea, name]);
      if (t.said.has(same)) return null;   // 同一筆又叫一次(它沒等到回應就重試):已經存了
      if (t.ideas.length >= TURN_MAX || (t.per.get(from) || 0) >= SOURCE_MAX) return "idea_limit";
      const r = save(Object.assign(row, { idea, name }), t.mine);
      if (!r || !r.ok) return "save_failed";
      if (r.id) t.mine.add(r.id);
      t.said.add(same); t.per.set(from, (t.per.get(from) || 0) + 1);
      t.ideas.push(row.ch === "lib" ? { ch: "lib", name, lib: row.library_id } : { ch: row.ch, name });
      return null;
    },
  };
}

module.exports = { offList, toolOff, createTurns, NOT_PICKED, TURN_MAX, SOURCE_MAX };
