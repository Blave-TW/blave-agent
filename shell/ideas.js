/* 靈感捕捉的歷史(spec inspiration-page-2026-12-29 §3.4、§3.5):<BASE>/state/ideas.json,只存這台電腦,不上傳、不給 agent 讀。
   讀改寫全程同步、中間不讓出:兩條對話同時存也不會互蓋。
   讀的結果分三種:沒有檔 = 空的;讀失敗(被鎖住)= 這次不寫、不蓋;讀到了但不合法 = 改名留一份(BAD),從空的開始。
   agent 有指令權限、寫得到這個檔:每一筆讀進來都再驗一次,不合的不列,下次寫檔時丟掉。
   不 require electron(tests/check_shell_ideas.js)。 */
"use strict";
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const wsfile = require("./wsfile");
const tvg = require("./browser/tvgate");

const MAX = 1000, FILE_MAX = 4 * 1024 * 1024, URL_MAX = 2000;
const LEN = { idea: 40, name: 20, author: 40 };
const BAD_CHAR = /[\p{Cc}\p{Cf}\u2028\u2029]+/gu;   // 換行、控制字元、反向字元(同 renderer/answers.js ANS_BAD_CHAR)
const line = (v, max) => (typeof v === "string" ? [...v.replace(BAD_CHAR, " ").replace(/\s+/g, " ").trim()].slice(0, max).join("").trim() : "");
const TRACK = /^(utm_[a-z_]+|fbclid|gclid|igshid|mc_cid|mc_eid)$/i;
const parse = (raw) => { try { const u = new URL(String(raw || "")); return (u.protocol === "http:" || u.protocol === "https:") && !u.username && !u.password && u.href.length <= URL_MAX ? u : null; } catch (_) { return null; } };
/* 〔找靈感〕框送來的 find(§3.1):渠道與市場都對白名單,不認得的丟掉;渠道一個都不剩 → null(當沒帶)。
   加渠道要改的地方在 spec §8,四邊一致由 tests/check_shell_idea_main.js 比對 */
const CHANNELS = ["lib", "tv", "web"], MARKETS = ["crypto", "tw", "txf", "us", "any"];
function findOf(raw) {
  if (!raw || typeof raw !== "object" || !Array.isArray(raw.ch)) return null;
  const ch = CHANNELS.filter((c) => raw.ch.includes(c));
  return ch.length ? { ch, mkt: MARKETS.includes(raw.mkt) ? raw.mkt : "any" } : null;
}
/** 比對用的網址:去掉 # 後面、追蹤參數與結尾的斜線。不是 http(s) → null */
function urlKey(raw) {
  const u = parse(raw); if (!u) return null;
  u.hash = ""; for (const k of [...u.searchParams.keys()]) if (TRACK.test(k)) u.searchParams.delete(k);
  return u.host + u.pathname.replace(/\/+$/, "") + u.search;
}
/** 網址 → { ch, kind? };TradingView 的腳本列表頁不是一個點子的來源 → null */
function place(raw) {
  const u = parse(raw); if (!u) return null;
  const p = tvg.page(u.href);
  if (p === "chart") return { ch: "tv", kind: "chart" };
  if (p === "site") return /^\/scripts(\/|$)/.test(u.pathname) ? null : { ch: "tv" };
  return { ch: "web" };
}
/** 一筆的形狀;不合 → null。渠道與圖表由網址重算,不看檔裡寫的 */
function clean(r) {
  if (!r || typeof r !== "object" || Array.isArray(r)) return null;
  if (typeof r.id !== "string" || !/^[0-9a-f]{16}$/.test(r.id) || !Number.isFinite(r.date) || r.date <= 0) return null;
  const idea = line(r.idea, LEN.idea), name = line(r.name, LEN.name);
  if (!idea || !name) return null;
  const out = { id: r.id, date: r.date, idea, name };
  if (r.ch === "lib") {
    if (!Number.isInteger(r.library_id) || r.library_id <= 0) return null;
    Object.assign(out, { ch: "lib", library_id: r.library_id });
  } else {
    const at = place(r.url); if (!at || at.ch !== r.ch) return null;
    Object.assign(out, at, { url: parse(r.url).href });
    const author = at.ch === "tv" && !at.kind ? line(r.author, LEN.author) : ""; if (author) out.author = author;
  }
  if (r.gone === true) out.gone = true;
  return out;
}
const sourceOf = (r) => (r.ch === "lib" ? "lib:" + r.library_id : urlKey(r.url));

/** o: { file, onChange?(), now?(), io?({ read, replace }) } */
function createIdeas(o) {
  const io = o.io || wsfile, file = o.file, bad = file + ".bad", now = o.now || Date.now;
  let dropped = null;   // 剛刪掉的那幾筆(只在記憶體,離開那一頁就清):id → { row, at }
  const changed = () => { if (o.onChange) try { o.onChange(); } catch (_) { /* 畫面不在 */ } };
  /** 回一串(新的在後);null = 這次讀不到 */
  function load() {
    let buf;
    try { buf = io.read(file, FILE_MAX); } catch (e) { return e && e.code === "ENOENT" ? [] : null; }
    let v = null;
    if (buf) try { v = JSON.parse(buf.toString("utf8")); } catch (_) { v = null; }
    if (Array.isArray(v)) { const seen = new Set(); return v.map(clean).filter((r) => r && !seen.has(r.id) && seen.add(r.id)); }
    try { fs.renameSync(file, bad); } catch (_) { return null; }   // 搬不走就別寫:會把那份蓋掉
    return [];
  }
  function save(rows) {
    try { fs.mkdirSync(path.dirname(file), { recursive: true }); io.replace(file, JSON.stringify(rows.slice(-MAX))); return true; } catch (_) { return false; }
  }
  return {
    /** 新的在前;null = 這次讀不到 */
    list() { const rows = load(); return rows && rows.slice().reverse(); },
    get(id) { const rows = load(); return rows ? rows.find((r) => r.id === id) || null : null; },
    byUrl(url) { const k = urlKey(url), rows = k && load(); return rows ? rows.slice().reverse().find((r) => r.url && urlKey(r.url) === k) || null : null; },
    /** 存一筆。mine = 這一輪自己存過的編號(同一輪同一頁可以有兩個點子)。
        回 { ok, id? };id = 真的多了一列;歷史早就有同一個來源 → { ok: true },不多一列 */
    add(r, mine) {
      const row = clean(Object.assign({}, r, { id: crypto.randomBytes(8).toString("hex"), date: now() })); if (!row) return { ok: false };
      const rows = load(); if (!rows) return { ok: false };
      const k = sourceOf(row);
      if (row.kind !== "chart" && rows.some((x) => sourceOf(x) === k && !(mine && mine.has(x.id)))) return { ok: true };
      if (!save(rows.concat(row))) return { ok: false };
      changed(); return { ok: true, id: row.id };
    },
    /** 整筆連作者名從檔案拿掉;壞檔那一份先刪,刪不掉就當沒刪成 */
    remove(id) {
      const rows = load(), at = rows ? rows.findIndex((r) => r.id === id) : -1; if (at < 0) return false;
      try { fs.rmSync(bad, { force: true }); } catch (_) { return false; }
      const row = rows.splice(at, 1)[0]; if (!save(rows)) return false;
      (dropped = dropped || new Map()).set(id, row); changed(); return true;
    },
    undo(id) {
      const row = dropped && dropped.get(id), rows = row && load(); if (!rows) return false;
      if (!rows.some((r) => r.id === id)) { const at = rows.findIndex((r) => r.date > row.date); rows.splice(at < 0 ? rows.length : at, 0, row); if (!save(rows)) return false; }
      dropped.delete(id); changed(); return true;
    },
    undoClear() { dropped = null; },
    /** 原文在不在:只有變了才寫 */
    gone(id, on) {
      const rows = load(), r = rows && rows.find((x) => x.id === id); if (!r || !!r.gone === !!on) return;
      if (on) r.gone = true; else delete r.gone;
      if (save(rows)) changed();
    },
  };
}

module.exports = { createIdeas, findOf, urlKey, place, line, CHANNELS, MARKETS, LEN, MAX };
