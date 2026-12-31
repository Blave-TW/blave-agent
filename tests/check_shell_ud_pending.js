// 0.1.74 資料頁畫面批:待啟用列、設定卡〔刪除〕與時分下拉、詳情「新版本還沒確認」(設計 data-page-pending-draft-2026-12-06)、
// 三個詳情頁同一副骨架(設計 collect-detail-redesign-2026-12-07)。主行程那一半(collect.js)真的讀檔;畫面那一半從原文切出函式,
// 掛在極簡 DOM 上真的跑。不開 Electron、不起 python。跑法:node tests/check_shell_ud_pending.js
const fs = require("fs"), os = require("os"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const C = require("../shell/collect.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "  → " + String(info).slice(0, 600))); if (!c) red++; };
const cut = (src, name) => { const i = src.search(new RegExp("(?:^|\\n)(?:async )?function " + name + "\\(")); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const line = (src, re) => { const m = src.match(re); if (!m) throw new Error("no line " + re); return m[0]; };
const ud = fs.readFileSync(path.join(R, "userdata.js"), "utf8"), tcs = fs.readFileSync(path.join(R, "touchance.js"), "utf8");
const css = fs.readFileSync(path.join(R, "userdata.css"), "utf8"), mainSrc = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), pre = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8");

/* ── ① 主行程:哪些草稿出列、詳情的 pending(C1)── */
const WS = fs.mkdtempSync(path.join(os.tmpdir(), "shell-udpend-"));
const NOW = Date.parse("2026-12-07T10:00:00+08:00");
const draft = (cd, o) => {
  const d = path.join(WS, "tmp", "collect", cd); fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(d, "draft.json"), JSON.stringify({ v: 1, name: o.name || cd, sid: o.sid || "sid_a", fields: [{ key: "v", label: "值" }], schedule: { human: "每天 15:00" }, ...(o.replace ? { replace: o.replace } : {}) }));
  if (o.try) fs.writeFileSync(path.join(d, "try.json"), JSON.stringify(o.try));
  const tt = new Date(NOW - (o.tryAgo || 0)), bt = new Date(NOW - (o.bornAgo || 0));
  if (o.try) fs.utimesSync(path.join(d, "try.json"), tt, tt);
  fs.utimesSync(path.join(d, "draft.json"), bt, bt);
};
const DAY = 86400000;
draft("cd_okokokokok01", { name: "外資未平倉", try: { status: "ok" }, tryAgo: 3 * 3600000 });
draft("cd_okokokokok02", { name: "月營收", sid: "sid_phone", try: { status: "ok" }, tryAgo: 3600000 });   // 手機那一輪寫的(sid 不是這台的)
draft("cd_keyonly00001", { name: "只差金鑰", try: { status: "failed", key_only: true, missing_keys: ["DATA_FINMIND_KEY"] }, tryAgo: 2 * 3600000 });
draft("cd_failfail0001", { name: "試跑失敗", try: { status: "failed" } });
draft("cd_nottried0001", { name: "還沒試跑" });
draft("cd_expired00001", { name: "過期", try: { status: "ok" }, bornAgo: 8 * DAY });
draft("cd_replace00001", { name: "新版本", replace: "ud_script01", try: { status: "ok" }, tryAgo: 600000 });
draft("cd_replaceold01", { name: "新版本舊", replace: "ud_script01", try: { status: "ok" }, tryAgo: 5 * 3600000 });
draft("cd_replacexp001", { name: "過期新版本", replace: "ud_script02", try: { status: "ok" }, bornAgo: 8 * DAY });
draft("cd_enabled00001", { name: "啟用過的殘留", try: { status: "ok" } });
const JOB = { v: 1, schedule: { cron: "0 15 * * 1-5", human: "每個交易日 15:00" }, domains: ["www.taifex.com.tw"], keys: {}, enabled: true, what: "外資", script_sha256: "a".repeat(64) };
for (const [id, extra] of [["ud_script01", {}], ["ud_script02", {}], ["ud_script03", { draft: "cd_enabled00001" }]]) {
  const d = path.join(WS, "userdata", id); fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(d, "job.json"), JSON.stringify({ ...JOB, ...extra }));
  fs.writeFileSync(path.join(d, "runs.jsonl"), JSON.stringify({ started_at: 1, status: "ok" }) + "\n");
}
const col = C.createCollect({ ws: WS, python: "/nonexistent", now: () => NOW });
{ const L = col.draftList();
  ok("C1 出列:試跑成功的、只差金鑰的、別條對話(手機)寫的都出,新的在上(try.json 時間)", L.map((x) => x.draft).join() === "cd_okokokokok02,cd_keyonly00001,cd_okokokokok01", L.map((x) => x.draft).join());
  ok("C1 不出列:試跑失敗、沒試跑、draft.json 超過 7 天、replace 草稿、已經啟用過(job.json 的 draft)", !L.some((x) => ["cd_failfail0001", "cd_nottried0001", "cd_expired00001", "cd_replace00001", "cd_enabled00001"].includes(x.draft)));
  ok("C2 列上只有 id、名稱、時間(沒有任何會被當成事實的數字)", L.every((x) => JSON.stringify(Object.keys(x).sort()) === '["at","draft","name"]') && L[2].name === "外資未平倉"); }
ok("C6 詳情 pending:這筆資料最新那份試跑過的新版本;過期的不算;沒有回 null", col.pendingFor("ud_script01") === "cd_replace00001" && col.pendingFor("ud_script02") === null && col.pendingFor("ud_script03") === null);
{ // 稽核 S1:status(清單每支腳本各一次)不掃草稿,pending 只由 detail 問;S2:一次讀取只讀一輪 job.json(不是每份草稿各一輪)
  const reads = { draft: 0, job: 0 }, orig = fs.readFileSync;
  fs.readFileSync = function (p, ...a) { const s = String(p); if (s.endsWith("draft.json")) reads.draft++; if (s.endsWith("job.json")) reads.job++; return orig.call(this, p, ...a); };
  let st, L; try { st = col.status("ud_script01", false); const r0 = reads.draft; L = col.draftList(); reads.list = reads.draft - r0; } finally { fs.readFileSync = orig; }
  const jobs = fs.readdirSync(path.join(WS, "userdata")).filter((n) => fs.existsSync(path.join(WS, "userdata", n, "job.json"))).length;
  ok("稽核 S1 status 不帶 pending、不讀任何 draft.json;detail 那條才問 pendingFor", !("pending" in st) && reads.list > 0 && reads.draft === reads.list
    && /if \(sum\.sc && !sum\.sc\.broken && opts\.collect\.pendingFor\) sum\.sc\.pending = opts\.collect\.pendingFor\(id\);/.test(fs.readFileSync(path.join(SHELL, "userdata.js"), "utf8")), JSON.stringify(reads));
  ok("稽核 S2 draftList 一次只讀一輪 job.json(草稿 " + L.length + "+ 份,job " + jobs + " 支)", reads.job === jobs + 1, JSON.stringify(reads)); }
ok("對話卡照舊只出這條對話的(draftList 共用的掃描沒改到 draftCards)", col.draftCards("sid_phone").map((c) => c.draft).join() === "cd_okokokokok02" && col.draftCards("sid_a").length === 3);
fs.rmSync(WS, { recursive: true, force: true });

/* ── ①b 負向:tmp/collect 裡的符號連結與偽造檔不能讓草稿列被帶去別處、也不能帶進數字(稽核 0174 測試缺口)── */
{ const W2 = fs.mkdtempSync(path.join(os.tmpdir(), "shell-udpend-neg-")), OUT = fs.mkdtempSync(path.join(os.tmpdir(), "shell-udpend-out-"));
  const real = (cd, name, tr) => { const d = path.join(OUT, cd); fs.mkdirSync(d, { recursive: true }); fs.writeFileSync(path.join(d, "draft.json"), JSON.stringify({ v: 1, name, sid: "s" })); fs.writeFileSync(path.join(d, "try.json"), JSON.stringify(tr || { status: "ok" })); return d; };
  const c2 = () => C.createCollect({ ws: W2, python: "/nonexistent", now: () => Date.now() });
  // tmp/collect 本身是符號連結 → 一列都不出
  fs.mkdirSync(path.join(W2, "tmp"), { recursive: true });
  real("cd_outside00001", "外面的");
  fs.symlinkSync(OUT, path.join(W2, "tmp", "collect"));
  const a = c2().draftList();
  fs.unlinkSync(path.join(W2, "tmp", "collect")); fs.mkdirSync(path.join(W2, "tmp", "collect"));
  const base = path.join(W2, "tmp", "collect");
  // 草稿資料夾是符號連結
  fs.symlinkSync(real("cd_linkdir00001", "連進來的資料夾"), path.join(base, "cd_linkdir00001"));
  // try.json／draft.json 是符號連結(指到 tmp/collect 外面那份成功的試跑)
  const d3 = path.join(base, "cd_linktry00001"); fs.mkdirSync(d3); fs.writeFileSync(path.join(d3, "draft.json"), JSON.stringify({ v: 1, name: "連結的試跑", sid: "s" }));
  fs.symlinkSync(path.join(real("cd_src000000001", "x"), "try.json"), path.join(d3, "try.json"));
  const d4 = path.join(base, "cd_linkdrf00001"); fs.mkdirSync(d4); fs.writeFileSync(path.join(d4, "try.json"), JSON.stringify({ status: "ok" }));
  fs.symlinkSync(path.join(real("cd_src000000002", "x"), "draft.json"), path.join(d4, "draft.json"));
  // 名稱不合格的資料夾
  try { fs.mkdirSync(path.join(base, "not_a_draft")); fs.writeFileSync(path.join(base, "not_a_draft", "draft.json"), "{}"); } catch (_) { /* 平台不給就算了 */ }
  // 偽造的 try.json:塞數字、日期、網域、金鑰 → 列上只有 id、名稱、時間(逐欄比對,不在整串裡找數字:時間戳會剛好含同樣幾碼)
  const d6 = path.join(base, "cd_forged000001"); fs.mkdirSync(d6);
  fs.writeFileSync(path.join(d6, "draft.json"), JSON.stringify({ v: 1, name: "偽造", sid: "s", replace: "../../etc" }));
  fs.writeFileSync(path.join(d6, "try.json"), JSON.stringify({ status: "ok", rows: 999999, latest: { date: "2099-01-01", values: { v: 1e9 } }, domains: ["evil.example.com"], keys: { DATA_X_KEY: ["evil.example.com"] }, script_sha256: "f".repeat(64) }));
  // try.json 太大(超過上限)
  const d7 = path.join(base, "cd_huge00000001"); fs.mkdirSync(d7); fs.writeFileSync(path.join(d7, "draft.json"), JSON.stringify({ v: 1, name: "大檔", sid: "s" })); fs.writeFileSync(path.join(d7, "try.json"), JSON.stringify({ status: "ok", pad: "x".repeat(300 * 1024) }));
  const b = c2().draftList();
  ok("負向:tmp/collect 是符號連結 → 一列都不出", a.length === 0, JSON.stringify(a));
  ok("負向:草稿資料夾、try.json、draft.json 是符號連結,名稱不合格、try.json 超過上限 → 都不出", !b.some((x) => ["cd_linkdir00001", "cd_linktry00001", "cd_linkdrf00001", "cd_huge00000001"].includes(x.draft)) && b.every((x) => /^cd_[a-z0-9]{12}$/.test(x.draft)), JSON.stringify(b));
  const f = b.find((x) => x.draft === "cd_forged000001");
  ok("負向:偽造 try.json 的數字、日期、網域、金鑰都帶不進列(列只有 id、名稱、時間);replace 不合格當成一般草稿", b.length === 1 && !!f && JSON.stringify(Object.keys(f).sort()) === '["at","draft","name"]' && f.name === "偽造" && f.at === fs.lstatSync(path.join(d6, "try.json")).mtimeMs, JSON.stringify(b));
  fs.rmSync(W2, { recursive: true, force: true }); fs.rmSync(OUT, { recursive: true, force: true }); }

/* ── ② 主行程接線、埋點(C8)── */
ok("IPC ud-sc-drafts 走 udHandle(總開關關著回 []);preload scDrafts", /udHandle\("ud-sc-drafts", \(\) => collect\.draftList\(\), \[\]\);/.test(mainSrc) && /scDrafts: \(\) => ipcRenderer\.invoke\("ud-sc-drafts"\),/.test(pre));
ok("ud_sc_discard 主行程送:discard 成功而且真的刪掉(removed true)才記;已經不在的不記", /const r = await collect\.discard\(cd\);\n\s*if \(r\.ok && r\.removed === true\) tmSafe\(\(\) => tm\(\)\.track\("feature_used", \{ name: "ud_sc_discard" \}\)\);/.test(mainSrc));
{ const tm = require("../shell/telemetry.js"), F = tm.EVENTS.feature_used.name;
  ok("兩個新名字在外殼白名單、都是 ud_ 開頭(被資料頁總開關濾掉)、≤ 16 字", ["ud_sc_draft_go", "ud_sc_discard"].every((n) => F.includes(n) && n.startsWith("ud_") && n.length <= 16)); }
ok("ud_sc_draft_go renderer 送:點待啟用列", /trackFeature\("ud_sc_draft_go"\); scSetupOpen\(d\.draft, go, null, d\.name\);/.test(ud));

/* ── 極簡 DOM ── */
function el(tag) {
  const e = { tagName: tag.toUpperCase(), children: [], parent: null, className: "", id: "", dataset: {}, attrs: {}, listeners: {}, hidden: false, disabled: false, value: "", _text: "",
    classList: { add: (c) => { const s = new Set(e.className.split(/\s+/).filter(Boolean)); s.add(c); e.className = [...s].join(" "); }, remove: (c) => { e.className = e.className.split(/\s+/).filter((x) => x && x !== c).join(" "); },
      contains: (c) => e.className.split(/\s+/).includes(c), toggle: (c, on) => { if (on) e.classList.add(c); else e.classList.remove(c); } },
    scrollIntoView() { e.scrolled = (e.scrolled || 0) + 1; },
    append(...ns) { for (const n of ns) { const x = typeof n === "string" ? { text: n, children: [] } : n; if (x.parent && x.parent.children) x.parent.children = x.parent.children.filter((c) => c !== x); x.parent = e; e.children.push(x); } },
    appendChild(n) { e.append(n); return n; }, insertBefore(n, ref) { e.append(n); e.children.pop(); const i = ref ? e.children.indexOf(ref) : -1; if (i < 0) e.children.push(n); else e.children.splice(i, 0, n); return n; },
    get firstChild() { return e.children[0] || null; },
    get textContent() { return e._text + e.children.map((c) => (c.text != null ? c.text : c.textContent)).join(""); },
    set textContent(v) { e.children.forEach((c) => { c.parent = null; }); e.children = []; e._text = String(v); },
    setAttribute(k, v) { e.attrs[k] = String(v); }, getAttribute(k) { return k in e.attrs ? e.attrs[k] : null; }, removeAttribute(k) { delete e.attrs[k]; },
    addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); }, dispatchEvent(ev) { (e.listeners[ev.type] || []).forEach((f) => f(ev)); },
    click() { if (!e.disabled) (e.listeners.click || []).forEach((f) => f({ currentTarget: e })); }, focus() { doc.activeElement = e; },
    querySelectorAll(sel) { return all(e).filter((x) => x !== e && one(x, sel)); }, querySelector(sel) { return e.querySelectorAll(sel)[0] || null; },
    closest(sel) { for (let p = e; p && p.tagName; p = p.parent) if (one(p, sel)) return p; return null; },
    remove() { if (e.parent) e.parent.children = e.parent.children.filter((c) => c !== e); e.parent = null; },
    contains(x) { for (let p = x; p; p = p.parent) if (p === e) return true; return false; }, get isConnected() { return true; }, get offsetParent() { return {}; } };
  return e;
}
const all = (e) => [e, ...e.children.filter((c) => c.tagName).flatMap(all)];
// 選擇器只認這支測試用得到的:tag、#id、.class、[data-x]、[data-x="v"]、後代(空白)、逗號
const simple = (x, s) => { const m = /^([a-z0-9]*)((?:[#.][\w-]+)*)((?:\[[\w-]+(?:="[^"]*")?\])*)$/.exec(s); if (!m) throw new Error("selector " + s);
  if (!x.tagName || (m[1] && x.tagName !== m[1].toUpperCase())) return false;
  if (!(m[2].match(/[#.][\w-]+/g) || []).every((p) => (p[0] === "#" ? x.id === p.slice(1) : x.classList.contains(p.slice(1))))) return false;
  return (m[3].match(/\[[^\]]+\]/g) || []).every((a) => { const [, k, v] = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(a), d = k.startsWith("data-") ? x.dataset[k.slice(5)] : x.attrs[k];
    return v === undefined ? d !== undefined : d === v; }); };
const one = (x, sel) => sel.split(",").some((alt) => { const parts = alt.trim().split(/\s+/); if (!simple(x, parts[parts.length - 1])) return false;
  let rest = parts.slice(0, -1); for (let p = x.parent; rest.length && p; p = p.parent) if (simple(p, rest[rest.length - 1])) rest = rest.slice(0, -1); return !rest.length; });
const doc = { activeElement: null, createElement: el };
const txt = (n) => (n ? n.textContent : null);
const T = (k, o) => k + (o ? JSON.stringify(o) : "");
const kvRows = (root) => { const dl = root.querySelector(".ud-kv"); return dl ? dl.children.map((w) => [w.children[0].textContent, w.children[1]]) : []; };

/* ── ③ 詳情三頁同一副骨架(C6、設計 collect-detail-redesign §1、§3–§5)── */
const SHARED = [line(ud, /^const udEl = [^\n]+$/m), line(ud, /^const udBtn = [^\n]+$/m), line(ud, /^const udSec = [^\n]+$/m), line(ud, /^const udUsers = [^\n]+$/m),
  line(ud, /^const scSrc = [^\n]+$/m), line(ud, /^const scField = [^\n]+$/m), line(ud, /^const scKeyHosts = [^\n]+$/m), line(ud, /^const scFirstRun = [^\n]+$/m),
  ...["udFull", "udDay", "udStamp", "udStatusCell", "udSpinSt", "udKv", "udHistVal", "udFillBtn", "udActs", "udBackRow", "scBadKey", "scKeyGroups", "scPaintDetail", "scRunLabel", "udPaintDetail", "udMissing"].map((n) => cut(ud, n))].join("\n");
function detailCtx() {
  const calls = { setup: [], watch: [], fill: 0, del: 0 };
  const ctx = { document: doc, t: T, LANG: "zh", UD: { detail: null, id: null, loading: false, shown: 10 }, udToday: () => "2026-12-07", udBackToList: () => {},
    udTable: () => el("div"), udRestoreFocus: () => {}, scRunWatch: (id) => calls.watch.push(id), scBadSeen: () => {}, scSetupOpen: (...a) => calls.setup.push(a),
    udFillOpen: () => { calls.fill++; }, udDelAsk: () => { calls.del++; }, scRunNow: () => {}, scToggle: () => {}, keyBoxOpen: () => {}, srcEditOpen: () => {}, scFix: () => {}, scErrView: () => {},
    udVals: () => "", udStamp: null, UD_MORE: 30 };
  const names = Object.keys(ctx).filter((k) => k !== "udStamp");
  const F = new Function(...names, SHARED + "\nreturn { udPaintDetail, scPaintDetail, udStatusCell, udKv };")(...names.map((k) => ctx[k]));
  return { F, ctx, calls };
}
const SC0 = { state: "ok", enabled: true, human: "每個交易日 15:30", what: "加權指數開高低收", keys: [], recent: ["ok", "ok", "bad"], lastOk: 1764833460, next: 1765092600000, running: false, pending: null };
const D0 = { id: "ud_script01", kind: "script", name: "加權指數日K", stale: false, n: 0, earliest: "2026-11-20", spans: [], usedBy: [{ label: "台指期 均線突破" }], rows: [{}], revisions: [] };
function paintSc(S, Dx) {
  const { F, ctx, calls } = detailCtx(), root = el("div"), D = { ...D0, ...(Dx || {}), sc: { ...SC0, ...S } };
  ctx.UD.detail = D; ctx.UD.id = D.id;
  F.udPaintDetail(root);
  const btns = root.querySelector(".acts") ? root.querySelector(".acts").children : [];
  return { root, calls, D, kv: kvRows(root), labels: kvRows(root).map((r) => r[0]), acts: btns.map((b) => b.textContent), actEls: btns, note: root.querySelector(".note"), sub: root.querySelector(".sub") };
}
{ const p = paintSc({});
  ok("§3 正常:kv 五列照順序(抓什麼、多久跑一次、最近 7 次、歷史、用它的策略);拿掉上次成功、下次兩列", p.labels.join() === "sc.kv.what,sc.kv.freq,sc.kv.recent,sc.kv.hist,ud.sec.users", p.labels.join());
  const freq = p.kv[1][1], recent = p.kv[2][1];
  ok("§3「下次」併進多久跑一次、「上次成功」併進最近 7 次,都是第二段(.sec)", freq.querySelector(".sec") && /^sc\.kv\.nextIn/.test(freq.querySelector(".sec").textContent)
    && recent.querySelector(".sec") && /^sc\.kv\.lastOkIn/.test(recent.querySelector(".sec").textContent) && recent.querySelectorAll(".dot").length === 3);
  ok("§1 kv 不印「—」「沒有」、值不掛 mono;歷史不帶句號", !p.kv.some(([, dd]) => /—|ud\.none|沒有/.test(dd.textContent) || dd.classList.contains("mono")) && p.kv[3][1].textContent === 'ud.kv.histFrom{"date":"2026/11/20"}');
  ok("§1 動作列:現在跑一次、暫停、補歷史,〔刪除〕是同列最右的文字鈕;頁首第一列只剩返回", p.acts.join() === "sc.runNow,sc.pause,ud.fill,ud.del" && p.actEls[3].className === "btn-quiet hit44sq ud-del" && p.actEls[2].id === "ud-fill"
    && p.root.querySelector(".ud-rhead").children.length === 1 && !p.root.querySelector(".ud-rhead .r"));
  ok("§3 動作列在資料表之前、kv 之後", p.root.children[2].children.map((c) => c.className || c.tagName).join() === "ud-kv,acts,DIV"); }
{ const p = paintSc({ running: true, recent: [], lastOk: null, state: "ok" }, { earliest: null, usedBy: [], rows: [] });
  ok("§3 剛啟用、第一次在跑:狀態詞是圓環＋正在跑第一次(不寫正常)、沒有〔現在跑一次〕、沒有值的列整列不出", txt(p.sub).endsWith("sc.st.first") && !!p.sub.querySelector(".spin16")
    && !p.acts.some((x) => /sc\.runNow|sc\.running/.test(x)) && p.labels.join() === "sc.kv.what,sc.kv.freq", JSON.stringify([txt(p.sub), p.acts, p.labels]));
  ok("第一次在跑:排一個背景重讀,跑完圓環換回狀態", p.calls.watch.join() === "ud_script01"); }
{ const p = paintSc({ running: true });
  const run = p.actEls[0];
  ok("§3 正常、這次正在跑:鈕是真 disabled,鈕內圓環＋正在跑…;狀態詞維持正常", run.disabled === true && !!run.querySelector(".spin16") && run.textContent === "sc.running" && txt(p.sub).endsWith("ud.st.ok")); }
{ const p = paintSc({ enabled: false, state: "paused", next: null });
  ok("§3 暫停:多久跑一次沒有第二段;〔暫停〕原地換〔繼續〕", !p.kv[1][1].querySelector(".sec") && p.acts[1] === "sc.resume"); }
{ const p = paintSc({ state: "fail", why: "fail", pending: "cd_replace00001" });
  ok("C6 有新版本:訊息槽「新版本還沒確認。」〔重新確認〕取代失敗句,沒有〔請 agent 修〕;狀態詞照實寫失敗", /^sc\.re\.pending/.test(txt(p.note)) && !/sc\.fix|sc\.bad/.test(txt(p.note)) && txt(p.sub).endsWith("ud.st.fail"), txt(p.note));
  p.note.querySelector("button").click();
  ok("C6〔重新確認〕開設定卡:新版本草稿、那顆鈕當 opener、replace = 這筆 id", p.calls.setup.length === 1 && p.calls.setup[0][0] === "cd_replace00001" && p.calls.setup[0][1] === p.note.querySelector("button") && p.calls.setup[0][2] === "ud_script01"); }
{ const p = paintSc({ state: "ok", pending: "cd_replace00001" });
  ok("C6 正常時有新版本也講同一句", /^sc\.re\.pending/.test(txt(p.note))); }
{ const p = paintSc({ state: "fail", why: "nokey", missing: ["DATA_MYAPI_KEY"], pending: "cd_replace00001", keys: [{ name: "DATA_MYAPI_KEY", hosts: ["api.x.com"] }] });
  ok("C6 例外:缺金鑰照講缺金鑰＋〔加金鑰〕(新版本也會缺同一把)", /^sc\.bad\.nokey/.test(txt(p.note)) && /sc\.f\.addKey/.test(txt(p.note)) && !/sc\.re\.pending/.test(txt(p.note)));
  const keys = p.kv.find((r) => r[0] === "sc.kv.keys")[1];
  ok("§3 缺金鑰:kv 金鑰列只寫來源名(mono)、不放〔修改〕", !!keys.querySelector(".mono") && keys.querySelector(".mono").textContent === "MYAPI" && !keys.querySelector("button")); }
{ const p = paintSc({ state: "fail", why: "fail" });
  ok("沒有新版本時失敗句照舊:〔看錯誤〕〔請 agent 修〕", /^sc\.bad\.fail/.test(txt(p.note)) && /sc\.viewErr/.test(txt(p.note)) && /sc\.fix/.test(txt(p.note))); }
// 手動資料
function paintMan(Dx) {
  const { F, ctx, calls } = detailCtx(), root = el("div"), D = { id: "ud_manual01", kind: "manual", name: "我的景氣分數", freq: "tdays", stale: false, earliest: "2010-01-04", spans: [], usedBy: [{ label: "台指期 均線突破" }], rows: [{}], revisions: [], fields: [], ...Dx };
  ctx.UD.detail = D; ctx.UD.id = D.id; F.udPaintDetail(root);
  return { root, calls, kv: kvRows(root), acts: root.querySelector(".acts").children };
}
{ const p = paintMan({});
  ok("§4 手動資料:歷史、用它的策略改成 kv;〔補歷史〕從右上角搬進動作列、〔刪除〕是最右的文字鈕;順序 kv → 動作列 → 表", p.kv.map((r) => r[0]).join() === "ud.sec.hist,ud.sec.users"
    && p.acts.map((b) => b.textContent).join() === "ud.fill,ud.del" && p.acts[1].classList.contains("btn-quiet") && !p.root.querySelector(".pf-sec") && p.root.children[2].children[0].className === "ud-kv");
  p.acts[1].click(); p.acts[0].click();
  ok("§4 兩顆鈕接到原本的刪除與補歷史流程", p.calls.del === 1 && p.calls.fill === 1); }
{ const p = paintMan({ usedBy: [], spans: [["2010-01-04", "2016-09-30"]] });
  ok("§4 沒有策略用它:整列不出(不寫「沒有」);照補的區段是歷史的第二段、不帶句號", p.kv.map((r) => r[0]).join() === "ud.sec.hist"
    && p.kv[0][1].querySelector(".sec").textContent === 'ud.kv.histForced{"start":"2010/01/04","end":"2016/09/30"}'); }
{ const p = paintMan({ usedBy: [], earliest: null });
  ok("§1 kv 一列都不剩:整個 dl 不出,動作列直接接頁首", !p.root.querySelector(".ud-kv") && p.root.children[2].children[0].className === "acts"); }
// 達錢
function paintTc(conn, users) {
  const ctx = { document: doc, t: T, LANG: "zh", trReport: () => ({ touchance_connect: conn }), trStored: () => (users ? { a: 1 } : {}), trRowIsLot: () => true, tcPoll: () => {}, udBackToList: () => {}, udPaint: () => {}, waitShown: () => false, btnBusy: () => {},
    TC_FAIL: { TC_NOT_RUNNING: "absent", TC_DOWN: "absent" } };
  const names = Object.keys(ctx);
  const code = SHARED + "\n" + [line(tcs, /^const TC_FAIL_KEY = [^\n]+$/m), line(tcs, /^const tcConn = [^\n]+$/m), line(tcs, /^const tcReport = [^\n]+$/m), line(tcs, /^const tcPrice = [^\n]+$/m),
    line(tcs, /^const tcShown = [^\n]+$/m), line(tcs, /^const TC_CHECK_MAX_S = [^\n]+$/m), cut(tcs, "tcSentAt"), ...["tcModal", "tcBtnWait", "tcDetail", "tcTime", "tcMatchArgs", "tcMatchEl", "tcStatusCell", "tcUsers", "tcPaintDetail", "tcOpen", "tcCheck"].map((n) => cut(tcs, n))].join("\n");
  const F = new Function(...names, "const TC = { sent: new Set(), sentAt: null, act: null, msg: null };\n" + code + "\nreturn { tcPaintDetail };")(...names.map((k) => ctx[k]));
  const root = el("div"); F.tcPaintDetail(root);
  return { root, kv: kvRows(root), sub: root.querySelector(".sub"), acts: root.querySelector(".acts").children };
}
const AT = Date.parse("2026-12-04T20:59:00+08:00") / 1000;
{ const p = paintTc({ wanted: true, check: { at: AT, alive: "ok", quote: "ok", match: "ok", match_n: 1200 }, worker: { status: "ok", last_at: AT, last_close: 22845 } }, true);
  ok("§5 正常:最新一根「台指期 22,845」＋第二段時間(一般字、不 mono);K 線比對＋第二段「{time} 檢查」＋〔重新檢查〕;用它的策略", p.kv.map((r) => r[0]).join() === "tc.d.last,tc.d.use,tc.ck.match,tc.d.users"
    && p.kv[0][1].children[0].text === 'tc.d.lastV{"price":"22,845"}' && p.kv[0][1].querySelector(".sec").textContent === "12/04 20:59" && !p.kv[0][1].classList.contains("mono")
    && /^tc\.d\.matchAt/.test(p.kv[2][1].querySelector(".sec").textContent) && p.kv[2][1].querySelector("button").textContent === "tc.recheck", JSON.stringify(p.kv.map((r) => [r[0], r[1].textContent])));
  ok("§5 動作列只有〔解除連接〕(描邊、可以再連回來)", p.acts.map((b) => b.textContent + "|" + b.className).join() === "tc.disconnect|btn-out"); }
{ const p = paintTc({ wanted: true, check: { at: AT, alive: "ok", quote: "ok" }, worker: { status: "ok", last_at: AT, last_close: 22845 } }, false);
  ok("§5 還沒比對過:值只剩〔重新檢查〕;沒有策略用它:整列不出", p.kv[2][1].children.length === 1 && p.kv[2][1].children[0].textContent === "tc.recheck" && p.kv.length === 3); }
{ const p = paintTc({ wanted: true, worker: { status: "running" } }, false);
  ok("§5 連接中:圓環＋「連接中」;最新一根、K 線比對兩列不出", !!p.sub.querySelector(".spin16") && txt(p.sub).endsWith("tc.st.starting") && p.kv.map((r) => r[0]).join() === "tc.d.use"); }

/* ── ④ 清單:待啟用列(C1、C3、§2.2–2.4)── */
{ const calls = { setup: [], feat: [] };
  const ctx = { document: doc, t: T, LANG: "zh", $: (id) => ROOT[id], UD: { id: null, list: [{ id: "ud_aaaaaaaa", name: "我的", stale: false, kind: "manual" }, { id: "ud_bbbbbbbb", name: "剛啟用", kind: "script", sc: { state: "ok", running: true, recent: [] } }],
      drafts: [{ draft: "cd_new000000001", name: "期交所外資未平倉" }, { draft: "cd_old000000001", name: "<b>月營收</b>" }], failed: false },
    TC_ID: "__touchance__", tcListRow: () => { const r = el("tr"); r.dataset.tc = "1"; return r; }, udGateFill: () => null, udGateSeen: () => {}, srcSection: () => el("section"), udAddOpen: () => {},
    udOpenDetail: () => {}, udLocalDay: () => "2026-12-07", trackFeature: (n) => calls.feat.push(n), scSetupOpen: (...a) => calls.setup.push(a), tcPaintDetail: () => {}, udPaintDetail: () => {} };
  const ROOT = { ud: el("div") };
  const names = Object.keys(ctx);
  const F = new Function(...names, [line(ud, /^const udEl = [^\n]+$/m), line(ud, /^const udBtn = [^\n]+$/m), line(ud, /^const scFirstRun = [^\n]+$/m), cut(ud, "udDay"), cut(ud, "udStatusCell"), cut(ud, "udSpinSt"), cut(ud, "scListState"), cut(ud, "udPaint")].join("\n") + "\nreturn { udPaint };")(...names.map((k) => ctx[k]));
  F.udPaint();
  const rows = ROOT.ud.querySelector("tbody").children;
  const kind = rows.map((r) => (r.className === "ud-builtin" ? "blave" : r.dataset.tc ? "tc" : r.dataset.draft ? "draft:" + r.dataset.draft : "set:" + r.dataset.go));
  ok("C1／§2.3 排序:Blave → 達錢 → 待啟用(照主行程給的順序,新的在上)→ 用戶資料", kind.join() === "blave,tc,draft:cd_new000000001,draft:cd_old000000001,set:ud_aaaaaaaa,set:ud_bbbbbbbb", kind.join());
  const dr = rows[2], st = dr.children[2].querySelector(".ud-st");
  ok("§2.2 待啟用列:名稱是按鈕(同其他列)、最新一筆「—」、狀態 .ud-st.pend 空心圈＋待啟用(圈 aria-hidden)", dr.children[0].querySelector("button").className === "ud-go" && dr.children[1].textContent === "—"
    && st.className === "ud-st pend" && st.textContent === "ud.st.pending" && st.children[0].attrs["aria-hidden"] === "true");
  ok("C2 名稱含 HTML 原樣當字(textContent)", rows[3].children[0].querySelector("button").textContent === "<b>月營收</b>" && rows[3].children[0].querySelector("button").children.length === 0);
  dr.children[0].querySelector("button").click();
  ok("§2.4 點列:記 ud_sc_draft_go,開同一張設定卡(草稿 id、那顆名稱鈕當 opener、不是 replace、帶名稱)", calls.feat.join() === "ud_sc_draft_go" && calls.setup[0][0] === "cd_new000000001"
    && calls.setup[0][1] === dr.children[0].querySelector("button") && calls.setup[0][2] === null && calls.setup[0][3] === "期交所外資未平倉");
  const first = rows[5].children[2].querySelector(".ud-st");
  ok("§3 清單:收集腳本第一次在跑寫圓環＋「正在跑」,不寫正常", !!first.querySelector(".spin16") && first.textContent === "ud.st.running"); }
ok("CSS:待啟用 --ink-3、hover 一起升 --ink-2;不新增 token", /\.ud-st\.pend \{ color: var\(--ink-3\); \}/.test(css) && /\.ud-st\.pend i \{ background: transparent; box-shadow: inset 0 0 0 1\.5px var\(--ink-3\); \}/.test(css)
  && /tr\.ud-row:hover \.ud-st\.pend \{ color: var\(--ink-2\); \}/.test(css) && /tr\.ud-row:hover \.ud-st\.pend i \{ box-shadow: inset 0 0 0 1\.5px var\(--ink-2\); \}/.test(css));

/* ── ⑤ udLoad 一起讀、背景重讀(C5)── */
(async () => {
  { const paints = [], seen = {};
    const ctx = { UD: { seq: 0, id: null, open: true, list: null, drafts: [] }, $: () => ({ hidden: false }), TC_ID: "__touchance__", srcLoad: () => {}, udCountSet: () => {}, udPaint: () => paints.push(JSON.stringify(ctx.UD.drafts)), udFocusBack: () => {},
      window: { blave: { udList: async () => { seen.list = true; return { ok: true, sets: [] }; }, scDrafts: async () => { seen.drafts = true; return [{ draft: "cd_x", name: "x" }]; } } } };
    const names = Object.keys(ctx);
    const F = new Function(...names, cut(ud, "udLoad") + "\nreturn { udLoad };")(...names.map((k) => ctx[k]));
    await F.udLoad();
    ok("§2.5 清單跟待啟用草稿一起讀、只畫一次(不先閃沒有草稿的清單)", seen.list && seen.drafts && paints.length === 1 && paints[0] === '[{"draft":"cd_x","name":"x"}]', JSON.stringify(paints));
    ctx.window.blave.scDrafts = async () => { throw new Error("x"); }; await F.udLoad();
    ok("草稿讀不到不擋清單(當成沒有草稿)", paints.length === 2 && paints[1] === "[]"); }
  { const S = { loads: 0 };
    const mk = (UDx, scrimHidden) => { const ctx = { udOn: () => true, UD: { open: true, m: null, id: null, detail: null, ...UDx }, $: (id) => (id === "udm-scrim" ? { hidden: scrimHidden !== false } : { hidden: false }), delCtx: null,
      TC_ID: "__touchance__", udFocusKey: () => null, udLoad: () => { S.loads++; } };
      const names = Object.keys(ctx); return new Function(...names, cut(ud, "udBgReload") + "\nreturn udBgReload;")(...names.map((k) => ctx[k])); };
    const r = [mk({})(), mk({ m: { kind: "sc" } })(), mk({}, false)(), mk({ id: "ud_manual01", detail: { kind: "manual" } })(), mk({ id: "__touchance__" })(), mk({ id: "ud_script01", detail: { kind: "script" } })(), mk({ open: false })()];
    ok("C5 背景重讀:清單、腳本詳情才讀;開著框、手動資料詳情(輸入列)、達錢、資料頁沒開都不讀", JSON.stringify(r) === "[true,false,false,false,false,true,false]" && S.loads === 2, JSON.stringify(r)); }
  ok("C5 回合結束(scResItems,不管有沒有出卡)與視窗回前景都背景重讀", /if \(typeof udBgReload === "function"\) udBgReload\(\);/.test(cut(ud, "scResItems")) && /window\.addEventListener\("focus", \(\) => \{ udCount\(\); udBgReload\(\); \}\);/.test(ud));
  { const root = el("div"), tb = el("tbody"), tr = el("tr"), b = el("button"), h = el("h5"); h.className = "main-head-name"; tr.dataset.draft = "cd_aaaaaaaaaaaa"; b.className = "ud-go"; tr.appendChild(b); tb.appendChild(tr); root.append(h, tb);
    let headed = 0;
    const F = new Function("$", "document", "udFocusHead", cut(ud, "udFocusKey") + "\n" + cut(ud, "udFocusBack") + "\nreturn { udFocusKey, udFocusBack };")(() => root, doc, () => { headed++; });
    b.focus(); const k = F.udFocusKey();
    const b2 = el("button"); b2.className = "ud-go"; tr.children = []; tr.appendChild(b2); doc.activeElement = null; F.udFocusBack(k);
    const kept = doc.activeElement === b2;
    tr.remove(); F.udFocusBack(k);
    ok("重讀保留焦點:同一列的名稱鈕重畫後焦點回到新的那顆;那一列不在了交給標題", kept && headed === 1);
    // 同字的兩顆〔修改〕(每個金鑰來源一顆):焦點在第二顆,重畫後要回第二顆,不是第一顆(稽核 0174 B1)
    const mk = () => { const dd = el("dd"); ["FINMIND", "ALPACA"].forEach((src) => { const e = el("button"); e.textContent = "src.edit"; e.setAttribute("aria-label", "src.edit " + src); dd.appendChild(e); }); return dd; };
    root.children = []; root.append(h); let dd = mk(); root.appendChild(dd);
    dd.children[1].focus(); const k2 = F.udFocusKey();
    root.children = []; root.append(h); dd = mk(); root.appendChild(dd); doc.activeElement = null; F.udFocusBack(k2);
    const byAria = doc.activeElement === dd.children[1];
    // 沒有 id、data-k、aria-label 的同字鈕:照同種元素裡的第幾個
    const plain = () => { const w = el("div"); for (let i = 0; i < 3; i++) { const e = el("button"); e.textContent = "ud.edit"; w.appendChild(e); } return w; };
    root.children = []; root.append(h); let w = plain(); root.appendChild(w); w.children[2].focus(); const k3 = F.udFocusKey();
    root.children = []; root.append(h); w = plain(); root.appendChild(w); doc.activeElement = null; F.udFocusBack(k3);
    const byIdx = doc.activeElement === w.children[2];
    // 有 id 的(補歷史 #ud-fill)照 id 找
    const fb = el("button"); fb.id = "ud-fill"; fb.textContent = "ud.fill"; root.children = []; root.append(h, fb); fb.focus(); const k4 = F.udFocusKey();
    const fb2 = el("button"); fb2.id = "ud-fill"; fb2.textContent = "ud.fill"; const other = el("button"); other.textContent = "ud.fill"; root.children = []; root.append(h, other, fb2); doc.activeElement = null; F.udFocusBack(k4);
    ok("重讀保留焦點(稽核 B1):同字的鈕照 aria-label 找回原本那顆;沒有標記的照第幾個;有 id 的照 id,不用「標籤加字」比對", byAria && byIdx && doc.activeElement === fb2, JSON.stringify([byAria, byIdx]));
    // 稽核 N1:動作列第一顆〔暫停〕(沒有標記),重讀後前面多出〔請 agent 修〕:同一個 idx 指到它,字不同 → 不給它焦點、交給標題
    const bar = (labels) => labels.map((x) => { const e = el("button"); e.textContent = x; return e; });
    let bs = bar(["sc.pause", "ud.del"]); root.children = []; root.append(h, ...bs); bs[0].focus(); const k5 = F.udFocusKey(); const h0 = headed;
    bs = bar(["sc.fix", "sc.pause", "ud.del"]); root.children = []; root.append(h, ...bs); doc.activeElement = null; F.udFocusBack(k5);
    ok("稽核 N1 用第幾個找回焦點時字也要相同:鈕數變了(多出〔請 agent 修〕)就不落在別顆、交給標題", doc.activeElement !== bs[0] && headed === h0 + 1 && k5.txt === "sc.pause", JSON.stringify(k5)); }
  { // 稽核 B5:詳情的資料不在了(NOT_FOUND)回清單,焦點原本在資料頁就交給標題;在別處(對話框)不搶
    const run = async (active) => { const S = { head: 0, calls: 0 }, udRoot = { hidden: false, contains: (x) => x === "in-ud" };
      const ctx = { UD: { seq: 0, id: "ud_gone", open: true, list: null, drafts: [] }, $: () => udRoot, TC_ID: "__touchance__", srcLoad: () => {}, udCountSet: () => {}, udPaint: () => {}, udFocusBack: () => {}, udFocusHead: () => { S.head++; },
        document: { activeElement: active, body: "body" },
        window: { blave: { udDetail: async () => ({ ok: false, error: "NOT_FOUND" }), udList: async () => { S.calls++; return { ok: true, sets: [] }; }, scDrafts: async () => [] } } };
      const names = Object.keys(ctx); await new Function(...names, cut(ud, "udLoad") + "\nreturn udLoad;")(...names.map((k) => ctx[k]))(); return [S.head, S.calls, ctx.UD.id]; };
    const a = await run("in-ud"), b = await run("body"), c = await run("chat");
    ok("稽核 B5 NOT_FOUND 回清單:焦點在資料頁或已落到 body → 交給標題;在別處 → 不搶", JSON.stringify([a, b, c]) === '[[1,1,null],[1,1,null],[0,1,null]]', JSON.stringify([a, b, c])); }
  { const S = { top: null }, ud0 = { hidden: false, set scrollTop(v) { S.top = v; }, get scrollTop() { return 0; } };
    const ctx = { UD: { seq: 4, id: null, open: true, list: null, drafts: [], keep: { seq: 5, k: null, top: 640 } }, $: () => ud0, TC_ID: "__touchance__", srcLoad: () => {}, udCountSet: () => {}, udPaint: () => { S.painted = S.top; }, udFocusBack: () => {},
      window: { blave: { udList: async () => ({ ok: true, sets: [] }), scDrafts: async () => [] } } };
    const names = Object.keys(ctx);
    const F = new Function(...names, cut(ud, "udLoad") + "\nreturn { udLoad };")(...names.map((k) => ctx[k]));
    await F.udLoad();
    const after = S.top; S.top = null; ctx.UD.keep = { seq: 99, k: null, top: 640 }; await F.udLoad();
    ok("重讀保留捲軸(稽核 B2):背景重讀整頁重建後捲軸照原位;被別的讀取蓋掉的那份不動捲軸", after === 640 && S.painted === null && S.top === null && /UD\.keep = \{ seq: UD\.seq \+ 1, k: udFocusKey\(\), top: \$\("ud"\)\.scrollTop \};/.test(ud)); }

  /* ── ⑥ 設定卡:時分下拉、〔刪除〕小確認框(C4、C7)── */
  // 規則、送出、等待(app.js 的鈕內等待與 btnBusy)都用原文;時間用假時鐘,Date.now 跟著走
  const between = (src, a, b) => { const x = src.indexOf(a), y = src.indexOf(b, x); if (x < 0 || y < 0) throw new Error("no block " + a); return src.slice(x, y); };
  const appSrc = fs.readFileSync(path.join(R, "app.js"), "utf8");
  const SETUP = [line(ud, /^const udEl = [^\n]+$/m), line(ud, /^const udBtn = [^\n]+$/m), line(ud, /^const SC_DOW = [^\n]+$/m), line(ud, /^const SC_KINDS = [^\n]+$/m), line(ud, /^const scSrc = [^\n]+$/m), line(ud, /^const SC_WHY = [^\n]+$/m),
    between(ud, "/* ── 啟用框的規則", "/* ── 規則到此 ── */"), between(appSrc, "const RP_WAIT_DELAY_MS", "/* ── 鈕內等待到此 ── */"), cut(appSrc, "btnBusy"),
    ...["udSelw", "udFoot", "udKv", "udModalHead", "scMinutes", "scSetupPaint", "scSetupSync", "scErrSlot", "scRetryBtn", "scSend", "scGo", "scEnabled", "scOpenNew", "scTryLoad", "scFocus", "scCronKind", "scErrKey", "scChoice", "scHuman", "scHm", "scDelSlot", "scDelAsk", "scDelClose", "scDiscardGo", "udFull", "udGroup", "udPubSelect", "udPubField"].map((n) => cut(ud, n))].join("\n");
  const flush = async () => { for (let k = 0; k < 20; k++) await new Promise((r) => setImmediate(r)); };
  function setup(m) {
    const ROOT = el("div"), box = el("div"); box.id = "udm"; ROOT.appendChild(box);
    const S = { closed: 0, loads: 0, head: 0, said: [], discard: [], sent: [], tries: 0, opened: [], done: [], res: { ok: true, draft: m.cd, removed: true }, send: { ok: true, id: "ud_newnew01" }, tryRes: null };
    const clock = { now: 1000, q: [] };
    clock.go = async (ms) => { const end = clock.now + ms; await flush(); for (;;) { const n = clock.q.filter((x) => x.at <= end).sort((a, b) => a.at - b.at)[0]; if (!n) break; clock.q.splice(clock.q.indexOf(n), 1); clock.now = n.at; n.f(); await flush(); } clock.now = end; await flush(); };
    const go = (what) => (...a) => { S.sent.push([what, ...a]); return typeof S.send === "function" ? S.send() : Promise.resolve(S.send); };
    const ctx = { document: doc, t: T, LANG: "zh", UD: { m }, $: (id) => ROOT.querySelector("#" + id), udModalClose: () => { if (ctx.UD.m && F.scLocked(ctx.UD.m)) return; S.closed++; const was = ctx.UD.m; ctx.UD.m = null; if (was && was.after) was.after(); }, udLoad: async () => { S.loads++; }, udFocusHead: () => { S.head++; },
      srSay: (x) => S.said.push(x), scKeyPaint: () => {}, udFieldVals: () => "", udDay: (x) => x, scCardDone: (cd) => S.done.push(cd), udDirty: () => {}, udOpenDetail: async (id) => { S.opened.push(id); },
      setTimeout: (f, ms) => { const x = { at: clock.now + ms, f }; clock.q.push(x); return x; }, clearTimeout: (x) => { clock.q = clock.q.filter((y) => y !== x); }, Date: { now: () => clock.now },
      window: { blave: { scDiscard: async (cd) => { S.discard.push(cd); return typeof S.res === "function" ? S.res() : S.res; }, scEnable: go("enable"), scReconfirm: go("reconfirm"), scTry: async () => { S.tries++; return S.tryRes; } } } };
    const names = Object.keys(ctx);
    const F = new Function(...names, SETUP + "\nreturn { scSetupPaint, scMinutes, scDelClose, scLocked, scWhyNot, scTryLoad };")(...names.map((k) => ctx[k]));
    F.scSetupPaint();
    return { F, box, S, ctx, clock };
  }
  const SHOW = { name: "外資未平倉", schedule: { cron: "7 15 * * 1-5", human: "每個交易日 15:07" }, domains: ["www.taifex.com.tw"] };
  const RES = { status: "ok", fields: [{ label: "值" }], older: 0, missing_keys: [] };
  const ready = (o) => ({ kind: "sc", cd: "cd_aaaaaaaaaaaa", replace: null, step: "ready", show: SHOW, res: RES, name: "外資未平倉", pub: "", label: "", agentKind: { kind: "tdays", hh: 15, mm: 7, dow: 1 }, choice: { kind: "tdays", hh: 15, mm: 7, dow: 1 }, ...o });
  { const { F, box, ctx } = setup(ready());
    ok("C7 分鐘:每 5 分一格;agent 寫的 07 插在 05 與 10 之間;在格上的不重複", F.scMinutes(7).join() === "0,5,7,10,15,20,25,30,35,40,45,50,55" && F.scMinutes(15).length === 12 && F.scMinutes(99).length === 12);
    const row = box.querySelector(".sc-sched"), sels = row.querySelectorAll("select");
    const hs = sels[2], ms = sels[3], selOf = (s) => s.children.find((o) => o.selected);
    ok("C7 同一列:頻率｜星期｜時 : 分;時 00–23(24 格)、預選 15,分預選 07;不再有時間輸入框", sels.length === 4 && hs.children.length === 24 && hs.children[0].textContent === "00" && hs.children[23].textContent === "23"
      && selOf(hs).textContent === "15" && selOf(ms).textContent === "07" && !box.querySelectorAll("input").some((i) => i.type === "time"));
    const hm = row.querySelector(".sc-hm");
    ok("§7.2 語意:整列 group 用「多久跑一次」當名稱;時分一組 aria-label 時間,兩顆 aria-label 時、分;冒號 aria-hidden", row.attrs.role === "group" && row.attrs["aria-labelledby"] === "udm-sched-l"
      && hm.attrs.role === "group" && hm.attrs["aria-label"] === "sc.f.time" && hs.attrs["aria-label"] === "sc.f.hour" && ms.attrs["aria-label"] === "sc.f.min" && hm.querySelector(".colon").attrs["aria-hidden"] === "true");
    hs.value = "9"; hs.dispatchEvent({ type: "change" }); ms.value = "45"; ms.dispatchEvent({ type: "change" });
    ok("C7 改時間:change 直接取數字(不 split 字串)", ctx.UD.m.choice.hh === 9 && ctx.UD.m.choice.mm === 45);
    const ss = sels[0], dsw = row.querySelector(".sc-dow");
    const vis = () => [hm.hidden, dsw.hidden];
    const a = vis(); ss.value = "weekly"; ss.dispatchEvent({ type: "change" }); const b = vis(); ss.value = "hourly"; ss.dispatchEvent({ type: "change" }); const c = vis();
    ok("每小時整組時間藏起來;星期只在每週出", JSON.stringify([a, b, c]) === "[[false,true],[false,false],[true,true]]", JSON.stringify([a, b, c])); }
  { const { box, S, ctx } = setup(ready());
    const foot = box.querySelector(".modal-foot"), w = foot.children[0], del = w && w.children[0];
    ok("C4〔刪除〕:腳的左邊、文字鈕、帶 aria-haspopup／aria-expanded", w.className === "sc-delw" && del.className === "btn-quiet hit44sq" && del.textContent === "ud.del" && del.attrs["aria-haspopup"] === "dialog" && del.attrs["aria-expanded"] === "false");
    box.querySelector("#udm-name").value = "改過的名字"; ctx.UD.m.name = "改過的名字";
    del.click();
    const pop = box.querySelector(".sc-pop");
    ok("C4 小確認框:問句用輸入框目前的值;焦點在〔取消〕;role dialog;aria-expanded true", !!pop && pop.children[0].textContent === 'ud.del.q{"name":"改過的名字"}' && doc.activeElement === pop.querySelectorAll("button")[0]
      && pop.querySelectorAll("button")[0].textContent === "del.cancel" && pop.attrs.role === "dialog" && del.attrs["aria-expanded"] === "true" && ctx.UD.m.delAsk === true);
    pop.querySelectorAll("button")[0].click();
    ok("C4〔取消〕:小框關掉、焦點回〔刪除〕", !box.querySelector(".sc-pop") && doc.activeElement === del && del.attrs["aria-expanded"] === "false" && ctx.UD.m.delAsk === false);
    del.click(); box.querySelector(".sc-pop").querySelectorAll("button")[1].click();
    await flush();
    ok("C4 確認刪除:discard 這份草稿 → 關設定卡、重讀清單、焦點交給標題、念「已刪除」", S.discard.join() === "cd_aaaaaaaaaaaa" && S.closed === 1 && S.loads === 1 && S.head === 1 && S.said.join() === "ud.deleted"); }
  { const { box, S } = setup(ready()); S.res = { ok: false, error: "TIMEOUT" };
    box.querySelector(".sc-delw button").click(); box.querySelector(".sc-pop").querySelectorAll("button")[1].click();
    await flush();
    const err = box.querySelector("#udm-errs");
    ok("discard 失敗(不是已經不在):框留著、錯誤句寫在框裡(role alert)、小框收起焦點回〔刪除〕;不重讀、不念「已刪除」(稽核 B3)", S.closed === 0 && S.loads === 0 && S.said.length === 0
      && !!err && err.textContent === "sc.err.discard" && err.attrs.role === "alert" && !box.querySelector(".sc-pop") && doc.activeElement === box.querySelector("#udm-del")); }
  { const { box, S } = setup(ready()); S.res = { ok: false };
    box.querySelector(".modal-body").remove(); const foot = box.querySelector(".modal-foot");
    box.querySelector(".sc-delw button").click(); box.querySelector(".sc-pop").querySelectorAll("button")[1].click();
    await flush();
    const p = box.querySelector("#udm-errs");
    ok("稽核 N2 刪除失敗、框裡連 body 都沒有:錯誤句照樣出(放在框腳前面、role alert),不靜默消失", !!p && p.textContent === "sc.err.discard" && p.attrs.role === "alert" && box.children.indexOf(p) === box.children.indexOf(foot) - 1 && S.closed === 0); }
  { const { box, S } = setup(ready({ step: "fail", err: "sc.err.try" })); S.res = null;
    box.querySelector(".sc-delw button").click(); box.querySelector(".sc-pop").querySelectorAll("button")[1].click();
    await flush();
    const errs = box.querySelectorAll(".ud-err").map((x) => x.textContent);
    ok("試跑失敗那一步刪除失敗:框裡沒有錯誤槽也會補一句", S.closed === 0 && errs.includes("sc.err.discard"), JSON.stringify(errs)); }
  { const { box, S } = setup(ready()); S.res = { ok: true, draft: "cd_aaaaaaaaaaaa", removed: false };
    box.querySelector(".sc-delw button").click(); box.querySelector(".sc-pop").querySelectorAll("button")[1].click();
    await flush();
    ok("已經不在(lib 回 ok、removed false = NO_DRAFT)照成功處理:關框、重讀", S.closed === 1 && S.loads === 1); }
  { const { box } = setup(ready({ replace: "ud_script01" }));
    box.querySelector(".sc-delw button").click();
    ok("§3.2 重新確認時問「刪除這個新版本？」", box.querySelector(".sc-pop").children[0].textContent === "sc.discard.re"); }
  { const step = (o) => !!setup(ready(o)).box.querySelector(".sc-delw");
    ok("§3.2 哪些狀態有〔刪除〕:試跑中沒有、已經清掉沒有;試跑失敗、DRAFT_CHANGED 有", !step({ step: "trying" }) && !step({ step: "fail", err: "sc.err.expired" }) && step({ step: "fail", err: "sc.err.try" }) && step({ step: "fail", err: "sc.err.changed" })); }
  { const { box } = setup(ready({ step: "fail", err: "sc.err.try", name: null, show: undefined, label: "期交所外資未平倉" }));
    box.querySelector(".sc-delw button").click();
    ok("試跑失敗拿不到草稿名:問句用入口上的名字", box.querySelector(".sc-pop").children[0].textContent === 'ud.del.q{"name":"期交所外資未平倉"}'); }
  /* 兩框併一框(spec data-collect-sentiment-2026-12-29 §2;設計 setup-box-copy-final) */
  const FULL = { ...SHOW, domains: ["www.taifex.com.tw", "api.example.com"] }, KEYS = { DATA_EX_KEY: ["api.example.com"] };
  const wait = () => { let fin; const p = new Promise((r) => { fin = r; }); return { f: () => p, fin }; };
  const btns = (box) => ({ go: box.querySelector("#udm-save"), del: box.querySelector("#udm-del"), no: box.querySelector(".modal-btns").children[0], x: box.querySelector(".modal-close"), nm: box.querySelector("#udm-name"), sel: box.querySelectorAll("select") });
  const rowsOf = (box) => box.querySelectorAll("dl").flatMap((dl) => dl.children.map((w) => [w.children[0].textContent, w.children[1].textContent]));
  { const { box } = setup(ready({ show: FULL, res: { ...RES, keys: KEYS } })), kids = box.querySelector(".modal-body").children, r = rowsOf(box);
    ok("一個框就看得到:只連到哪些網站(一個一行)、金鑰只送到哪、關著時怎樣;順序在「多久跑一次」後面、錯誤槽在最後", r.map((x) => x[0]).join() === "sc.f.gotK,sc.f.sitesK,sc.kv.keys,sc.f.closedK"
      && box.querySelectorAll("dl")[1].children[0].children[1].children.map((d) => d.textContent).join() === "www.taifex.com.tw,api.example.com" && r[2][1] === 'sc.f.keyTo{"src":"EX","host":"api.example.com"}' && r[3][1] === "sc.f.closed"
      && kids.map((k) => k.className || k.tagName).join() === "fld,ud-kv,fld,ud-kv,ud-err,sr-only" && !box.querySelector(".sc-new"), JSON.stringify([r, kids.map((k) => k.className)])); }
  { const { box } = setup(ready({ replace: "ud_script01", show: FULL, res: { ...RES, keys: KEYS }, old: { name: "用戶取的名字", domains: ["www.taifex.com.tw"], keys: [] } })), r = rowsOf(box);
    ok("重新確認:名稱是清單第一列、只讀,用資料現在的名稱;多出來的網站與金鑰標「新增」,舊的不標", !box.querySelector("#udm-name") && r[0].join() === "ud.f.name,用戶取的名字"
      && r.find((x) => x[0] === "sc.f.sitesK")[1] === "www.taifex.com.twapi.example.com sc.f.new" && r.find((x) => x[0] === "sc.kv.keys")[1].endsWith(" sc.f.new") && box.querySelectorAll(".sc-new").length === 2, JSON.stringify(r)); }
  { const { box, S, ctx, clock } = setup(ready()), w = wait(), b = btns(box); S.send = w.f; b.go.focus(); b.go.click(); b.go.click();
    await clock.go(150);
    const body = box.querySelector(".modal-body"), early = !b.go.classList.contains("is-busy") && !("aria-disabled" in b.go.attrs) && !b.no.disabled && body.inert === true;
    b.del.click(); b.no.click(); b.x.click();
    ok("送出 200ms 內:畫面不變,但已經鎖住——再按啟用、〔刪除〕、取消、✕ 都沒反應,欄位點不到", early && S.sent.length === 1 && !box.querySelector(".sc-pop") && S.closed === 0 && S.discard.length === 0);
    await clock.go(100);
    ok("200ms 還沒回來:主鈕出圓環、aria-disabled、焦點留著、不寫原因;其他真停用,名稱唯讀", b.go.classList.contains("is-busy") && !!b.go.querySelector(".spin16") && b.go.textContent.trim() === "sc.enable" && b.go.attrs["aria-disabled"] === "true" && !b.go.disabled && !("title" in b.go.attrs)
      && [b.del, b.no, b.x, ...b.sel].every((x) => x.disabled) && b.nm.readOnly === true && !b.nm.disabled && body.inert === false && doc.activeElement === b.go);
    b.go.click(); w.fin({ ok: true, id: "ud_newnew01" }); await clock.go(100);
    ok("成功了但圓環還沒滿 300ms:框還在、環還在轉,再按不送第二次", S.closed === 0 && b.go.classList.contains("is-busy") && S.sent.length === 1);
    await clock.go(300);
    ok("成功:關框、換卡上的鈕、開那筆的詳情、焦點到標題;送出去的只有草稿 id 與用戶的選擇", S.closed === 1 && ctx.UD.m === null && S.done.join() === "cd_aaaaaaaaaaaa" && S.opened.join() === "ud_newnew01" && S.head === 1
      && JSON.stringify(S.sent) === JSON.stringify([["enable", "cd_aaaaaaaaaaaa", { name: "外資未平倉", schedule: { kind: "tdays", hh: 15, mm: 7, dow: 1 }, human: 'sc.s.tdays{"hm":"15:07"}' }]]), JSON.stringify(S.sent)); }
  { const { box, S, ctx, clock } = setup(ready({ pub: "30", res: { ...RES, older: 240, needs_publish: true } })), b = btns(box);
    b.nm.value = "我改的"; b.nm.dispatchEvent({ type: "input" }); const before = box.querySelector(".modal-body");
    S.send = { ok: false, error: "TIMEOUT" }; b.go.focus(); b.go.click(); await clock.go(0);
    const err = box.querySelector("#udm-errs"), t1 = err.textContent;
    ok("啟用失敗:框留著、同一批元素沒重畫、原因捲到看得見;填過的都在、公布時間沒有跳回「請選擇」,焦點在主鈕", S.closed === 0 && t1 === "sc.err.generic" && err.scrolled === 1 && box.querySelector(".modal-body") === before && b.nm.value === "我改的" && ctx.UD.m.pub === "30"
      && box.querySelector(".ud-pub select").value === "30" && doc.activeElement === b.go && !("aria-disabled" in b.go.attrs) && !b.no.disabled && before.inert === false, t1);
    S.send = { ok: true, id: "ud_newnew01" }; b.go.click(); await clock.go(0);
    ok("失敗後直接再按就啟用得了,送的公布時間是選過的那個", S.closed === 1 && S.opened.join() === "ud_newnew01" && S.sent[1][2].publish === 30 && S.sent[1][2].name === "我改的"); }
  { const { box, S, clock } = setup(ready({ replace: "ud_script01", old: { name: "x", domains: SHOW.domains, keys: [] } })), b = btns(box);
    S.send = { ok: false, error: "X" }; b.go.click(); await clock.go(0); const g = box.querySelector("#udm-errs").textContent;
    S.send = { ok: false, error: "FIELDS_CHANGED" }; b.go.click(); await clock.go(0); const n = S.sent.length; b.go.click(); await clock.go(0);
    ok("重新確認失敗用自己的句子;新版本欄位不同 → 說要另做一筆,主鈕變灰、再按不送", g === "sc.err.genericRe" && box.querySelector("#udm-errs").textContent === "sc.err.fields" && b.go.attrs["aria-disabled"] === "true" && S.sent.length === n && S.sent[0][0] === "reconfirm" && S.sent[0][1] === "ud_script01"); }
  { const { box, S, ctx, clock } = setup(ready({ pub: "7", res: { ...RES, older: 3, needs_publish: true } })), b = btns(box);
    ctx.UD.m.name = "我改的"; ctx.UD.m.choice.hh = 9; S.send = { ok: false, error: "DRAFT_CHANGED" }; b.go.click(); await clock.go(0);
    const err = box.querySelector("#udm-errs"), re = err.querySelector("button");
    ok("腳本又被改過:那句後面有〔重新試跑〕,主鈕變灰、按了不送", err.textContent === "sc.err.changed sc.retry" && b.go.attrs["aria-disabled"] === "true" && (b.go.click(), S.sent.length === 1));
    S.tryRes = { ok: true, show: { ...SHOW, replace: null }, old: null, result: { ...RES, older: 3, needs_publish: true }, need: [], keyOnly: false };
    re.click(); const mid = box.querySelector(".ud-say"); await clock.go(0); const b2 = btns(box);
    ok("重新試跑:先出圓環與「試跑中…」,回到同一個框;名稱、時間、公布時間都在,焦點在主鈕、自己再按", !!mid && !!mid.querySelector(".spin16") && S.tries === 1 && b2.nm.value === "我改的" && ctx.UD.m.choice.hh === 9 && box.querySelector(".ud-pub select").value === "7"
      && doc.activeElement === b2.go && !("aria-disabled" in b2.go.attrs) && S.sent.length === 1); }
  { const { box, S, clock } = setup(ready()); S.send = { ok: false, error: "NO_DRAFT" }; btns(box).go.click(); await clock.go(0);
    ok("草稿不在了:換成只有錯誤句的短框,一顆〔知道了〕、拿到焦點", box.querySelector(".ud-err").textContent === "sc.err.expired" && !box.querySelector("#udm-save") && !box.querySelector(".sc-delw") && doc.activeElement === box.querySelector("#udm-ok")); }
  { const { box, S, ctx, clock } = setup(ready({ name: "" })), b = btns(box), err = () => box.querySelector("#udm-errs").textContent, quiet = err();
    const tip = b.go.attrs.title === "ud.needName" && b.go.attrs["aria-describedby"] === "udm-why" && box.querySelector("#udm-why").textContent === "ud.needName";
    b.go.click(); const said = err(); b.nm.value = "a"; b.nm.dispatchEvent({ type: "input" });
    ok("名稱空白:先不出字、主鈕有 tooltip 與讀屏說明;按了才寫「先填名稱」;補上就收掉", quiet === "" && tip && said === "ud.needName" && err() === "" && !("aria-disabled" in b.go.attrs) && !("title" in b.go.attrs) && S.sent.length === 0); }
  { const { box, S } = setup(ready({ res: { ...RES, older: 2, needs_publish: true } })), b = btns(box), sel = box.querySelector(".ud-pub select"), err = () => box.querySelector("#udm-errs").textContent;
    b.go.click(); const said = err(); sel.value = "0"; sel.dispatchEvent({ type: "change" });
    ok("缺公布時間:按了寫「先選公布時間」,選了(當天也算)就收掉、可以按", said === "ud.pub.why" && err() === "" && !("aria-disabled" in b.go.attrs) && S.sent.length === 0); }
  { const { box, S } = setup(ready({ res: { ...RES, missing_keys: ["DATA_EX_KEY", "DATA_EX_SECRET"] } })), b = btns(box); b.go.click();
    ok("缺金鑰:同一個來源只出一句、主鈕灰、tooltip「先加金鑰」,按了不多寫一句", box.querySelectorAll(".sc-miss").length === 1 && b.go.attrs.title === "sc.err.keys" && box.querySelector("#udm-errs").textContent === "" && S.sent.length === 0); }
  { const { F, box, S, clock } = setup(ready()), w = wait(), b = btns(box); S.res = w.f; b.del.click();
    const [no2, yes] = box.querySelector(".sc-pop").querySelectorAll("button"); yes.focus(); yes.click(); yes.click(); b.go.click(); no2.click(); F.scDelClose(true); await clock.go(250);
    ok("刪除送出中:只送一次;啟用、小框的取消、Esc、✕ 都不動,圓環在小框的〔刪除〕上", S.discard.length === 1 && S.sent.length === 0 && !!box.querySelector(".sc-pop") && yes.classList.contains("is-busy") && !yes.disabled && [no2, b.no, b.x, b.del, b.nm].every((x) => x.disabled) && b.go.attrs["aria-disabled"] === "true" && S.closed === 0);
    w.fin({ ok: false }); await clock.go(300);
    ok("刪除失敗:全部恢復、寫原因、焦點回〔刪除〕", !box.querySelector(".sc-pop") && [b.no, b.x, b.del, b.nm].every((x) => !x.disabled) && !("aria-disabled" in b.go.attrs) && box.querySelector("#udm-errs").textContent === "sc.err.discard" && doc.activeElement === b.del); }
  { const { box, S, clock } = setup(ready()); S.res = { ok: false, error: "ENABLED", id: "ud_landed01" }; box.querySelector("#udm-del").click(); box.querySelector(".sc-pop").querySelectorAll("button")[1].click(); await clock.go(0);
    ok("按刪除才發現剛才那次其實啟用成功:不說「已刪除」,開那筆的詳情", S.said.length === 0 && S.opened.join() === "ud_landed01" && S.closed === 1); }
  /* 重新試跑之後的標記與焦點(設計 setup-box-copy-final §7) */
  { const site = (box) => box.querySelectorAll("dl")[1].children[0].children[1].children, news = (box) => site(box).filter((d) => d.querySelector(".sc-new")).map((d) => d.children[0] && d.textContent.split(" ")[0]);
    const res = (domains, o) => ({ ok: true, show: { ...SHOW, replace: null, domains, ...(o || {}) }, old: null, result: RES, need: [], keyOnly: false });
    const again = async (x, r) => { x.S.send = { ok: false, error: "DRAFT_CHANGED" }; btns(x.box).go.focus(); btns(x.box).go.click(); await x.clock.go(0); x.S.tryRes = r; x.box.querySelector("#udm-errs").querySelector("button").click(); await x.clock.go(0); };
    const x = setup(ready()), A = "www.taifex.com.tw", first = news(x.box).length;
    await again(x, res([A]));
    ok("重新試跑沒有多:不標、焦點在主鈕", first === 0 && news(x.box).length === 0 && doc.activeElement === btns(x.box).go);
    await again(x, res([A, "b.example.com"])); const row = site(x.box)[1], n = x.S.sent.length;
    ok("重新試跑多一個網站:標「新增」,焦點在那一行、捲到看得見,不在主鈕(按 Enter 沒作用)", news(x.box).join() === "b.example.com" && doc.activeElement === row && row.id === "udm-new" && row.attrs.tabindex === "-1" && row.scrolled === 1 && !(row.listeners.click || []).length && !(row.listeners.keydown || []).length);
    await again(x, res([A, "b.example.com", "c.example.com"]));
    ok("連改兩次:兩個都還標著,焦點在第一個;tabindex 只給那一行", news(x.box).join() === "b.example.com,c.example.com" && doc.activeElement === site(x.box)[1] && !("tabindex" in site(x.box)[2].attrs) && x.S.sent.length === n + 1); }
  { const short = async (replace) => { const x = setup(ready({ step: "fail", err: "sc.err.changed", stale: "changed", show: undefined, res: undefined, name: null, choice: null, replace }));
      x.S.tryRes = { ok: true, show: { ...SHOW, replace }, old: replace ? { name: "x", domains: [], keys: [] } : null, result: RES, need: [], keyOnly: false };
      x.box.querySelector(".ud-err").querySelector("button").click(); await x.clock.go(0); return [doc.activeElement.id, x.box.querySelectorAll(".sc-new").length]; };
    const a = await short(null), b = await short("ud_script01");
    ok("清單還沒畫過、從短框按〔重新試跑〕:焦點跟第一次開一樣(啟用放名稱,重新確認放「多久跑一次」),不在主鈕;啟用不標新增", JSON.stringify([a, b]) === '[["udm-name",0],["udm-sched",1]]', JSON.stringify([a, b])); }
  { const land = async () => { const x = setup(ready({ replace: "ud_script01", old: { name: "x", domains: SHOW.domains, keys: [] } })); x.S.res = { ok: false, error: "ENABLED", id: "ud_script01", again: true };
      btns(x.box).del.click(); x.box.querySelector(".sc-pop").querySelectorAll("button")[1].click(); await x.clock.go(0); return x; };
    const x = await land(), ok1 = x.box.querySelector("#udm-ok"), p = x.box.querySelector(".ud-err");
    ok("重新確認按刪除、新版本其實已經在用:換成短框,一句＋〔知道了〕(拿到焦點),沒有〔刪除〕,還不開詳情、不說「已刪除」", p.textContent === "sc.err.enabled" && p.attrs.role === "alert" && x.box.querySelectorAll(".modal-foot button").length === 1 && doc.activeElement === ok1 && x.S.opened.length === 0 && x.S.closed === 0 && x.S.said.length === 0);
    ok1.click(); await x.clock.go(0); const y = await land(); y.box.querySelector(".modal-close").click(); await y.clock.go(0);
    ok("按〔知道了〕或 ✕:關掉才開那筆的詳情,換卡上的鈕、焦點到標題,只開一次", [x, y].every((z) => z.S.closed === 1 && z.S.opened.join() === "ud_script01" && z.S.done.length === 1 && z.S.head === 1)
      && /if \(o && o\.isConnected && o\.offsetParent\) o\.focus\(\);\n\s*if \(m && m\.after\) m\.after\(\);/.test(cut(ud, "udModalClose"))); }
  ok("關框的鎖在 udModalClose 開頭,✕、取消、Esc 都走它", /if \(UD\.m && UD\.m\.kind === "sc" && scLocked\(UD\.m\)\) return;/.test(cut(ud, "udModalClose")) && cut(ud, "udModalClose").indexOf("scLocked") < cut(ud, "udModalClose").indexOf("UD.m = null"));
  ok("C4 Esc 先關小框(焦點回〔刪除〕),再按一次才關設定卡;點框外關小框", /if \(UD\.m && UD\.m\.delAsk\) scDelClose\(true\); else udModalClose\(\);/.test(line(ud, /^  sc\.addEventListener\("keydown", .*$/m))
    && /if \(!\(UD\.m && UD\.m\.delAsk\) \|\| e\.target\.closest\("\.sc-delw"\)\) return;\n\s*scDelClose\(false\);\n\s*if \(!e\.target\.closest\("button, input, select, textarea, a\[href\], \[tabindex\]"\)\) setTimeout\(\(\) => \{ const b = \$\("udm-del"\); if \(b && UD\.m\) b\.focus\(\); \}, 0\);/.test(ud));
  { // 視覺稽核 0174:點小框外的空白處 → 焦點回〔刪除〕;點到別的控件 → 不搶
    const wire = ud.slice(ud.indexOf('$("udm-scrim").addEventListener("pointerdown"'), ud.indexOf("});", ud.indexOf('$("udm-scrim").addEventListener("pointerdown"')) + 3);
    const run = (target) => { const S = { closed: null, focused: 0 }, del = { focus: () => { S.focused++; } }, lis = {};
      const scrim = { addEventListener: (ty, f) => { lis[ty] = f; } };
      new Function("$", "UD", "scDelClose", "setTimeout", wire)((id) => (id === "udm-scrim" ? scrim : id === "udm-del" ? del : null), { m: { delAsk: true } }, (r) => { S.closed = r; }, (f) => f());
      lis.pointerdown({ target: { closest: (sel) => (sel === ".sc-delw" ? null : target === "ctl" ? {} : null) } }); return S; };
    const blank = run("blank"), ctl = run("ctl");
    ok("S1 點小框外:空白處 → 小框關、焦點回〔刪除〕;點到別的控件 → 小框關、不搶焦點", blank.closed === false && blank.focused === 1 && ctl.closed === false && ctl.focused === 0); }
  ok("M3 兩顆〔刪除〕文字鈕都掛 hit44sq(熱區 44×44)", /udBtn\("btn-quiet hit44sq", t\("ud\.del"\), \(\) => scDelAsk\(m, b, w\)\)/.test(ud) && /udBtn\("btn-quiet hit44sq ud-del", t\("ud\.del"\)/.test(ud));
  ok("M1 試跑失敗的短卡 body 撐到 140(小框不被外框切、不蓋標題)", /\.ud-modal \.modal-body\.sc-fail \{ min-height: 140px; \}/.test(css));
  { const failBody = (err) => setup(ready({ step: "fail", err })).box.querySelector(".modal-body");
    ok("複查 P3-2 只有畫出〔刪除〕的失敗卡才撐高:試跑失敗有 sc-fail、已經清掉沒有", failBody("sc.err.try").classList.contains("sc-fail") && !failBody("sc.err.expired").classList.contains("sc-fail")); }
  ok("複查 P2 圓環照 canon 16/2:狀態詞與鈕內都是 16/2、清單不再縮成 8;清單的點左右各 4 補到 16 寬(狀態字左緣對齊)", /\.ud-st \.spin16 \{ width: 16px; height: 16px; border-width: 2px;/.test(css)
    && /\.ud-body > \.acts \.btn-out \.spin16 \{ width: 16px; height: 16px; border-width: 2px;/.test(css) && !/\.ud-tbl \.ud-st \.spin16/.test(css) && !/1\.5px; color: var\(--ink-2\)|width: 14px/.test(css)
    && /\.ud-tbl \.ud-st i \{ margin: 0 4px; \}/.test(css));
  { const app = fs.readFileSync(path.join(R, "app.css"), "utf8"), SQ = "{ inset: auto; left: 50%; top: 50%; width: max(44px, calc(100% + 8px)); height: 44px; transform: translate(-50%, -50%); }";
    const rules = [...(app + "\n" + css).matchAll(/[^\n{}]*\{ inset: auto; left: 50%; top: 50%; width: max\(44px, calc\(100% \+ 8px\)\); height: 44px;[^}]*\}/g)].map((m) => m[0]);
    ok("稽核精簡:app.css＋userdata.css 的 44×44 熱區只有一條規則(.hit44sq 與三組既有容器共用),兩顆〔刪除〕不再掛沒作用的 hit44", rules.length === 1 && app.includes(".btn-quiet.hit44sq::before, .rp-ho-acts .btn-quiet::before, .ph-links .btn-quiet::before, .busy-fix::before " + SQ)
      && !/#udm-del::before|\.ud-del::before/.test(css) && !/"btn-quiet hit44[ "].*ud\.del/.test(ud), JSON.stringify(rules)); }
  { const STRz = (() => { const raw = fs.readFileSync(path.join(R, "strings.js"), "utf8"); return (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")"); })();
    ok("確認框拿掉了:兩語沒有 sc.cf.*,renderer 沒有第二個確認框", !["zh", "en"].some((l) => Object.keys(STRz[l]).some((k) => k.startsWith("sc.cf."))) && !/sc\.cf\.|scConfirm|scMidCase/.test(ud)); }
  { const hum = (lang, c) => { const S = { zh: { "sc.s.weekly": "每週{d} {hm}", "sc.dow.3": "三", "sc.dowL.3": "三" }, en: { "sc.s.weekly": "Every {d} at {hm}", "sc.dow.3": "Wed", "sc.dowL.3": "Wednesday" } }[lang];
      const tt = (k, v) => { let x = S[k] || k; for (const n in v || {}) x = x.split("{" + n + "}").join(v[n]); return x; };
      return new Function("t", cut(ud, "scHm") + "\n" + cut(ud, "scHuman") + "\nreturn scHuman;")(tt)(c, ""); };
    const STRd = (() => { const raw = fs.readFileSync(path.join(R, "strings.js"), "utf8"); return (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")"); })();
    const full = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"], abbr = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
    ok("複查二 P3-1 排程句用 sc.dowL 全名(詳情頁「多久跑一次」);下拉仍用 sc.dow 縮寫;zh 兩組同字", hum("en", { kind: "weekly", dow: 3, hh: 9, mm: 30 }) === "Every Wednesday at 09:30" && hum("zh", { kind: "weekly", dow: 3, hh: 9, mm: 30 }) === "每週三 09:30"
      && full.every((d, i) => STRd.en["sc.dowL." + i] === d && STRd.en["sc.dow." + i] === abbr[i] && STRd.zh["sc.dowL." + i] === STRd.zh["sc.dow." + i])
      && /SC_DOW\.forEach\(\(d\) => \{ const o = udEl\("option", "", t\("sc\.dow\." \+ d\)\)/.test(cut(ud, "scSetupPaint"))); }
  { // 稽核 B4:〔刪除〕由加金鑰框每次重畫時的 onPaint 插回去(srcKeep 自己重畫也在),重畫時 delAsk 歸零
    const ds = fs.readFileSync(path.join(R, "datasrc.js"), "utf8"), kp = cut(ud, "scKeyPaint");
    const onPaint = new Function("scDelSlot", "m", "return " + kp.slice(kp.indexOf("onPaint: ") + 9, kp.indexOf("} });") + 1));
    const S = { slot: 0 }, m = { delAsk: true }, box = el("div"), foot = el("div"); foot.className = "modal-foot"; box.appendChild(foot);
    onPaint((f, mm) => { S.slot++; S.f = f; S.m = mm; }, m)(box); onPaint((f) => { S.slot++; }, m)(box);
    ok("稽核 B4 只差金鑰那一步:每次畫框都把〔刪除〕插回框腳、小框旗標歸零;keyBoxPaint 每次都叫 onPaint", S.slot === 2 && S.f === foot && S.m === m && m.delAsk === false
      && /if \(m\.step === "needkey"\) \{ box\.textContent = ""; scKeyPaint\(box\); return; \}/.test(ud) && /keyBoxGate\(K\);\n  if \(K\.onPaint\) K\.onPaint\(box\);/.test(cut(ds, "keyBoxPaint"))); }
  { const sh = fs.readdirSync(R).filter((f) => /\.(js|html)$/.test(f)).concat(["../main.js", "../collect.js"]).map((f) => fs.readFileSync(path.join(R, f), "utf8")).join("\n");
    ok("C7 type=\"time\" 在 shell 不再出現", !/type\s*=\s*"time"|\.type = "time"/.test(sh)); }

  { const ref = fs.readFileSync(path.join(__dirname, "..", "references", "collect-scripts.md"), "utf8");
    ok("§11 手機那一輪:agent 用用戶寫的語言叫他到電腦上的 Blave 打開「資料收集」按那一列(待啟用列是唯一的出口);不寫死中文原句、舊的「press 啟用」那句拿掉(稽核 X1)",
      ref.includes("on a phone: tell them, in the language they are writing in, to open the Data Collection page in Blave on their computer and press that row there; it is in the sidebar, called 資料收集 in the Chinese app") && !ref.includes("say it as 「") && !ref.includes('"press 啟用 in Blave on your computer"')); }

  /* ── ⑦ 字(設計稿字表;zh 為基準)── */
  const STR = (() => { const raw = fs.readFileSync(path.join(R, "strings.js"), "utf8"); return (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")"); })();
  const WANT = { "ud.st.pending": ["待啟用", "Not Enabled"], "sc.re.pending": ["新版本還沒確認。", "A new version isn't confirmed yet."], "sc.discard.re": ["刪除這個新版本？", "Delete this new version?"],
    "sc.f.hour": ["時", "Hour"], "sc.err.discard": ["沒有刪除成功，再試一次。", "Couldn't delete. Try again."], "sc.f.min": ["分", "Minute"], "ud.deleted": ["已刪除", "Deleted"], "sc.st.first": ["正在跑第一次", "First Run"], "sc.dow.3": ["三", "Wed"], "sc.dow.4": ["四", "Thu"], "lib.sort.installs": ["安裝最多", "Most Installed"], "sc.kv.nextIn": ["下次 {t}", "Next {t}"],
    "sc.kv.lastOkIn": ["上次成功 {t}", "Last success {t}"], "ud.kv.histFrom": ["{date} 起", "Since {date}"], "ud.kv.histForced": ["{start}–{end} 沒對上，你選擇照補", "{start}–{end} didn't match; filled anyway"],
    "tc.st.starting": ["連接中", "Connecting"], "tc.d.matchAt": ["{time} 檢查", "checked {time}"], "ud.sec.users": ["用它的策略", "Strategies Using It"],
    "sc.f.sitesK": ["只連到", "Connects Only To"], "sc.f.keyTo": ["{src} 只送到 {host}", "{src} goes only to {host}"], "sc.f.closedK": ["Blave 關著時", "Blave Closed"], "sc.f.closed": ["不抓，下次打開先補抓一次", "Skips, then catches up once when opened"],
    "sc.f.new": ["新增", "New"], "sc.retry": ["重新試跑", "Try Again"], "sc.err.genericRe": ["沒有換成新版本，再試一次。", "The new version wasn't applied. Try again."], "sc.err.generic": ["沒有啟用，再試一次。", "It wasn't enabled. Try again."],
    "sc.err.fields": ["新版本的欄位不一樣，請 agent 另做一筆新資料。", "The new version has different fields. Ask the agent to make it a new data set."],
    "sc.err.changed": ["試跑後腳本又被改過。", "The script changed after the try."], "sc.err.try": ["試跑沒成功，請 agent 修好。", "The try didn't work. Ask the agent to fix it."] };
  const off = Object.keys(WANT).filter((k) => STR.zh[k] !== WANT[k][0] || STR.en[k] !== WANT[k][1]);
  ok("設計稿字表兩語逐字", off.length === 0, off.join());
  const GONE = ["sc.kv.users", "sc.kv.lastOk", "sc.kv.next", "ud.histSince", "ud.histForced", "ud.none"];
  const rsrc = fs.readdirSync(R).filter((f) => f.endsWith(".js") && f !== "strings.js").map((f) => fs.readFileSync(path.join(R, f), "utf8")).join("\n");
  ok("拿掉的字:兩語與 renderer 都不在(三頁同一個「用它的策略」;kv 不印「沒有」)", GONE.every((k) => !(k in STR.zh) && !(k in STR.en) && rsrc.indexOf('"' + k + '"') < 0), GONE.filter((k) => k in STR.zh || rsrc.indexOf('"' + k + '"') >= 0).join());

  console.log(red ? `\n${red} FAILED` : "\nall ok");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  跑不起來:" + (e && e.stack)); process.exit(1); });
