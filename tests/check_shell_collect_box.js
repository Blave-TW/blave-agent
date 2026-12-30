// 啟用收集腳本:兩個框併成一個之後的按鈕規則(spec data-collect-sentiment-2026-12-29 §2;shell/renderer/userdata.js「啟用框的規則」那一段原文切出來跑)。
// 每條先過,再把那一行規則拿掉,要紅。框怎麼畫在 check_shell_ud_pending.js,主行程那一半在 check_shell_collect.js。跑法:node tests/check_shell_collect_box.js
const fs = require("fs"), path = require("path");
const ud = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "userdata.js"), "utf8");
const a = ud.indexOf("/* ── 啟用框的規則"), z = ud.indexOf("/* ── 規則到此 ── */");
if (a < 0 || z < a) { console.log("FAIL  找不到規則那一段"); process.exit(1); }
const SRC = ud.match(/^const scSrc = [^\n]+$/m)[0] + "\n" + ud.slice(a, z);
const load = (s) => new Function(s + "\nreturn { scWhyNot, scEnable, scRows, scList, scLocked, scCanDelete, scDelete };")();
const OLD = { name: "外資", domains: ["a.tw"], keys: [{ name: "DATA_FM_TOKEN", hosts: ["a.tw"] }] };
const base = (o = {}) => ({ step: "ready", name: "外資", res: { status: "ok", keys: { DATA_FM_TOKEN: ["a.tw"] } }, show: { schedule: { human: "每天 08:00" }, domains: ["a.tw", "b.tw"] }, ...o });
let red = 0;
async function T(name, fn, from, to) {
  if (!SRC.includes(from)) { red++; console.log("FAIL  " + name + "  → 原文沒有:" + from); return; }
  let ok, off;
  try { ok = await fn(load(SRC)); } catch (e) { ok = false; }
  try { off = !(await fn(load(SRC.replace(from, to)))); } catch (e) { off = true; }
  console.log((ok && off ? "PASS  " : "FAIL  ") + name + (ok ? off ? "" : "  → 拿掉規則沒有紅" : "  → 規則沒過")); if (!(ok && off)) red++;
}
const no = (B, o, why) => B.scWhyNot(base(o)) === why;
const later = (r) => () => new Promise((f) => setTimeout(() => f(r), 5)), P = () => {};
(async () => {
  await T("名稱空白按不下去(重新確認沒有名稱欄,不受影響)", (B) => no(B, { name: "  " }, "name") && no(B, { name: "", replace: "ud_a" }, null), 'return "name"', "return null");
  await T("缺金鑰按不下去", (B) => no(B, { res: { status: "ok", missing_keys: ["DATA_X"] } }, "key"), 'return "key"', "return null");
  await T("缺發布時間按不下去;選了「當天」(0)可以按", (B) => { const res = { status: "ok", needs_publish: true, older: 3 }; return no(B, { res }, "publish") && no(B, { res, pub: "0" }, null); }, 'return "publish"', "return null");
  await T("試跑沒過按不下去", (B) => no(B, { res: { status: "failed" } }, "try") && no(B, { step: "trying" }, "try"), 'return "try"', "return null");
  await T("腳本又被改過、新版本欄位不同:按不下去", (B) => no(B, { stale: "changed" }, "changed") && no(B, { stale: "fields", replace: "ud_a" }, "fields"), "if (m.stale) return m.stale;", "");
  await T("啟用失敗:框還在、有原因、填過的不清", async (B) => { const m = base({ name: "我改的", pub: "7" }); let p = 0; const id = await B.scEnable(m, async () => ({ ok: false, error: "sc.err.many" }), () => p++);
    return id === null && m.err === "sc.err.many" && m.name === "我改的" && m.pub === "7" && !m.busy && p === 2; }, 'm.err = (r && r.error) || "sc.err.generic"; paint(); return null;', "return null;");
  await T("送出時程式丟例外,也留在框裡", async (B) => { const m = base(); await B.scEnable(m, async () => { throw new Error("x"); }, P); return m.err === "sc.err.generic" && !m.busy; }, "try { r = await send(); } catch (_) { r = null; }\n  if (!r || !r.ok) { m.busy", "r = await send();\n  if (!r || !r.ok) { m.busy");
  await T("連按兩次只送一次", async (B) => { const m = base(); let c = 0; const send = () => { c++; return later({ ok: true, id: "ud_a" })(); }; const r = await Promise.all([B.scEnable(m, send, P), B.scEnable(m, send, P)]); return c === 1 && r[0] === "ud_a"; }, 'if (m.busy) return "busy";', "");
  await T("重新確認:上次沒有的網站標新增;啟用不標", (B) => B.scRows(base({ replace: "ud_a", old: OLD })).filter((x) => x[0] === "site").map((x) => x[2]).join() === "false,true"
    && B.scRows(base()).every((x) => !x[2]), "!old.domains.includes(d)", "false");
  await T("重新確認:同一把金鑰多送到一個網站,那一列標新增", (B) => { const k = (hosts) => B.scRows(base({ replace: "ud_a", old: OLD, res: { status: "ok", keys: { DATA_FM_TOKEN: hosts } } })).find((x) => x[0] === "key")[2]; return k(["a.tw"]) === false && k(["a.tw", "b.tw"]) === true; }, " || hosts.some((h) => !was.hosts.includes(h))", "");
  await T("重新確認:多出來的金鑰標新增", (B) => { const r = B.scRows(base({ replace: "ud_a", old: OLD, res: { status: "ok", keys: { DATA_FM_TOKEN: ["a.tw"], DATA_NEW_KEY: [] } } })).filter((x) => x[0] === "key"); return r.map((x) => x[1] + x[2]).join() === "FMfalse,NEWtrue"; }, "!was || ", "was && ");
  await T("重新確認讀不到舊清單的內容時全部標新增,不當成沒有新的", (B) => B.scRows(base({ replace: "ud_a", old: null })).filter((x) => x[0] !== "closed").every((x) => x[2] === true), "m.old || { domains: [], keys: [] }", "m.old");
  const KEY1 = { DATA_FM_TOKEN: ["a.tw"] }, news = (B, base0, domains, keys) => B.scRows(base({ base: base0 && B.scList(base({ show: { domains: base0 } })), show: { domains }, res: { status: "ok", keys: keys || KEY1 } })).filter((x) => x[2] === true).map((x) => x[0] + ":" + x[1]).join();
  await T("第一次啟用:重新試跑後多一個網站,那一列標新增;第一次畫、沒有多都不標", (B) => news(B, ["a.tw"], ["a.tw", "b.tw"]) === "site:b.tw" && news(B, null, ["a.tw", "b.tw"]) === "" && news(B, ["a.tw", "b.tw"], ["a.tw", "b.tw"]) === "" && news(B, ["a.tw", "b.tw"], ["a.tw"]) === "", ": m.base || null", ": null");
  await T("第一次啟用:多出來的金鑰、同一把多送一個網站也標", (B) => news(B, ["a.tw"], ["a.tw"], { ...KEY1, DATA_NEW_KEY: ["a.tw"] }) === "key:NEW" && news(B, ["a.tw"], ["a.tw"], { DATA_FM_TOKEN: ["a.tw", "b.tw"] }) === "key:FM", "if (old && (!was || hosts.some((h) => !was.hosts.includes(h)))) g.isNew = true;", "");
  await T("重新確認照舊跟 job.json 比,不看這個框第一次畫出來的清單", (B) => B.scRows(base({ replace: "ud_a", old: OLD, base: B.scList(base()) })).filter((x) => x[2] === true).map((x) => x[1]).join() === "b.tw", "m.replace ? m.old ||", "m.replace ? m.base || m.old ||");
  await T("同一個來源兩把金鑰併成一列,網站合在一起", (B) => { const r = B.scRows(base({ res: { status: "ok", keys: { DATA_A_KEY: ["a.tw"], DATA_A_SECRET: ["b.tw"] } } })).filter((x) => x[0] === "key"); return r.length === 1 && r[0][1] === "A" && r[0][3].join() === "a.tw,b.tw"; }, "by.get(src) ||", "");
  await T("列的順序:網站、金鑰、關著時(視窗矮時先捲掉的不能是網站和金鑰)", (B) => B.scRows(base()).map((x) => x[0]).join() === "site,site,key,closed", '["closed"]];', "];");
  await T("少了網站那幾列就紅", (B) => B.scRows(base()).filter((x) => x[0] === "site").length === 2, "...m.show.domains.map(", "...[].map(");
  await T("少了金鑰送到哪就紅", (B) => B.scRows(base()).some((x) => x[0] === "key" && x[3][0] === "a.tw"), "...[...by].map(", "...[].map(");
  await T("送出期間按〔刪除〕沒反應,沒有送出刪除", async (B) => { const m = base(); let d = 0; const e = B.scEnable(m, later({ ok: true, id: "ud_a" }), P); const x = await B.scDelete(m, async () => { d++; return { ok: true }; }, P); return x === false && d === 0 && !m.discarding && await e === "ud_a"; }, "if (!scCanDelete(m)) return false;", "");
  await T("送出期間 ✕、取消、Esc 關不掉;失敗後關得掉", async (B) => { const m = base(); const e = B.scEnable(m, later({ ok: false }), P); const mid = B.scLocked(m); await e; return mid === true && B.scLocked(m) === false; }, "m.busy || m.done || m.discarding", "m.done || m.discarding");
  await T("刪除送出期間 ✕、取消、Esc 關不掉;失敗後關得掉", async (B) => { const m = base(); const e = B.scDelete(m, later({ ok: false }), P); const mid = B.scLocked(m); await e; return mid === true && B.scLocked(m) === false; }, "m.busy || m.done || m.discarding", "m.busy || m.done");
  await T("成功後、關框前:再按〔啟用〕不會送第二次,也刪不掉、關不掉;程式自己關得掉", async (B) => { const m = base(); let c = 0; const send = async () => { c++; return { ok: true, id: "ud_a" }; }; await B.scEnable(m, send, P); await B.scEnable(m, send, P);
    return c === 1 && B.scLocked(m) && !B.scCanDelete(m) && B.scWhyNot(m) === "done" && !B.scLocked({ ...m, closing: true }); }, "m.done = true; m.busy = false;", "m.busy = false;");
  await T("成功那一刻重畫時,〔啟用〕已經是按不下去的", async (B) => { const m = base(), seen = []; await B.scEnable(m, async () => ({ ok: true, id: "ud_a" }), () => seen.push(B.scWhyNot(m))); return seen.join() === "busy,done"; }, 'if (m.done) return "done";', "");
  await T("刪除送出中〔啟用〕按不下去;刪除失敗後兩顆都能再按", async (B) => { const m = base(); let c = 0; const d = B.scDelete(m, later({ ok: false }), P); await B.scEnable(m, async () => { c++; return { ok: true, id: "a" }; }, P); await d;
    return c === 0 && m.err === "sc.err.discard" && B.scWhyNot(m) === null && B.scCanDelete(m); }, 'if (m.discarding) return "deleting";', "");
  await T("刪除連按兩次只送一次", async (B) => { const m = base(); let c = 0; const s = () => { c++; return later({ ok: true })(); }; await Promise.all([B.scDelete(m, s, P), B.scDelete(m, s, P)]); return c === 1; }, "if (!scCanDelete(m)) return false;", "");
  await T("開著刪除小框時按〔啟用〕,小框收掉", async (B) => { const m = base({ delAsk: true }); await B.scEnable(m, async () => ({ ok: true, id: "a" }), P); return m.delAsk === false; }, "m.delAsk = false;", "");
  { // 送出中的名稱欄(唯讀、焦點留得住)長相同停用的下拉;出環前不變;捲進來的句子離框腳 16
    const read = (f) => fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", f), "utf8"), css = read("userdata.css");
    const rule = (s, sel) => { const i = s.indexOf("\n" + sel + " {"); return i < 0 ? [] : s.slice(s.indexOf("{", i) + 1, s.indexOf("}", i)).split(";").map((x) => x.trim()).filter(Boolean); };
    const off = rule(read("trade.css"), ".f-input:disabled").filter((x) => !x.startsWith("opacity")), busy = rule(css, '.sc-setup[aria-busy="true"] .f-input[readonly]');
    const good = off.length === 4 && off.join() === busy.join() && rule(css, ".sc-setup .f-input[readonly]").join() === "color: var(--ink)" && rule(css, ".sc-setup").join() === "scroll-padding-bottom: var(--space-16)" && /body\.setAttribute\("aria-busy", String\(off\)\)/.test(ud);
    console.log((good ? "PASS  " : "FAIL  ") + "送出中的名稱欄:出環前不變,之後跟停用的下拉同一套值;捲動離框腳 16"); if (!good) red++; }
  console.log(red ? `\n${red} FAILED` : "\nall ok"); process.exit(red ? 1 : 0);
})();
