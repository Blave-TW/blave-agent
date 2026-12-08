// 缺資料來源金鑰(0.1.15):策略頁 #rp-nobt 的缺金鑰態 + 金鑰區的「還沒有金鑰」列;0.1.71 起金鑰在資料頁,三個入口就地開加金鑰框。
// 守的東西:missingSources 只比來源不比欄位、不交值;兩頁口徑一致(helper 檔也算);#rp-nobt 三態互斥、雲端視角不出;
// list().missing 的內容;從缺金鑰列新增 = 名稱預填且唯讀、欄位預填、焦點在貼金鑰框。不開視窗。跑法:node tests/check_shell_missing_key.js
const fs = require("fs"), os = require("os"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const D = require("../shell/datasrc.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || !info ? "" : "  → " + info)); if (!c) red++; };
const cut = (src, name) => { const i = src.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + name); };

// ---- 極簡 DOM(只夠這兩頁的畫法用) ----
function el(tag) {
  const e = { tagName: tag.toUpperCase(), children: [], parent: null, className: "", dataset: {}, attrs: {}, listeners: {}, hidden: false, readOnly: false, value: "", _text: "",
    classList: { add: (c) => { const s = new Set(e.className.split(/\s+/).filter(Boolean)); s.add(c); e.className = [...s].join(" "); }, remove: (c) => { e.className = e.className.split(/\s+/).filter((x) => x && x !== c).join(" "); },
      contains: (c) => e.className.split(/\s+/).includes(c), toggle: (c, on) => (on ? e.classList.add(c) : e.classList.remove(c)) },
    append(...ns) { for (const n of ns) { const x = typeof n === "string" ? { text: n, children: [] } : n; x.parent = e; e.children.push(x); } }, appendChild(n) { e.append(n); return n; },
    get textContent() { return e._text + e.children.map((c) => (c.text != null ? c.text : c.textContent)).join(""); },
    set textContent(v) { e.children.forEach((c) => { c.parent = null; }); e.children = []; e._text = String(v); },
    setAttribute(k, v) { e.attrs[k] = String(v); }, getAttribute(k) { return k in e.attrs ? e.attrs[k] : null }, removeAttribute(k) { delete e.attrs[k]; },
    addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); }, dispatchEvent(ev) { (e.listeners[ev.type] || []).forEach((f) => f(ev)); },
    click() { (e.listeners.click || []).forEach((f) => f({ currentTarget: e })); }, focus() { doc.activeElement = e; },
    querySelectorAll(sel) { return all(e).filter((x) => x !== e && sel.split(",").some((s) => match(x, s.trim().split(/\s+/), e))); },
    querySelector(sel) { return e.querySelectorAll(sel)[0] || null; },
    remove() { if (e.parent) e.parent.children = e.parent.children.filter((c) => c !== e); e.parent = null; },
    replaceWith(n) { const p = e.parent; if (!p) return; p.children[p.children.indexOf(e)] = n; n.parent = p; e.parent = null; },
    contains(x) { for (let p = x; p; p = p.parent) if (p === e) return true; return false; },
    get isConnected() { return true; } };
  return e;
}
const all = (e) => [e, ...e.children.filter((c) => c.tagName).flatMap(all)];
function one(x, s) {
  const m = /^([a-z0-9]*)((?:[#.][\w-]+)*)((?:\[[\w-]+\])*)(:not\(\[(\w+)\]\))?$/.exec(s); if (!m) throw new Error("selector " + s);
  if (m[1] && x.tagName !== m[1].toUpperCase()) return false;
  for (const p of m[2].match(/[#.][\w-]+/g) || []) { if (p[0] === "#" ? x.id !== p.slice(1) : !x.classList.contains(p.slice(1))) return false; }
  for (const a of m[3].match(/\[[\w-]+\]/g) || []) { const k = a.slice(1, -1); if (k.startsWith("data-") ? !(k.slice(5) in x.dataset) : !(k in x.attrs)) return false; }
  if (m[5] && x[m[5] === "readonly" ? "readOnly" : m[5]]) return false;
  return true;
}
function match(x, parts, root) {
  if (!one(x, parts[parts.length - 1])) return false;
  let rest = parts.slice(0, -1), p = x.parent;
  while (rest.length && p && p !== root.parent) { if (one(p, rest[rest.length - 1])) rest = rest.slice(0, -1); if (p === root) break; p = p.parent; }
  return !rest.length;
}
const doc = { activeElement: null, createElement: el, createTextNode: (s) => ({ text: s, children: [] }) };

(async () => {
  // ================= 主行程:datasrc.js =================
  const WS = fs.mkdtempSync(path.join(os.tmpdir(), "blave-miss-")), ENVF = path.join(WS, ".env");
  const mk = (name, files) => { const d = path.join(WS, "strategies", name); fs.mkdirSync(d, { recursive: true }); for (const [f, c] of Object.entries(files)) fs.writeFileSync(path.join(d, f), c); return { name, displayName: name.toUpperCase(), file: path.join(d, "strategy.py"), dir: d }; };
  const SECRET = "sk_live_should_never_leave_9f3";
  const S = [
    mk("a", { "strategy.py": 'K = os.environ["DATA_FINMIND_TOKEN"]\nF = os.environ["DATA_FRED_KEY"]\n' }),
    mk("b", { "strategy.py": "from helper import x\n", "helper.py": 'T = os.environ["DATA_FINMIND_USER"]\nP = os.environ["DATA_POLYGON_KEY"]\n', "notes.txt": "DATA_TXTONLY_KEY\n" }),
    mk("c", { "strategy.py": 'X = os.environ["DATA_API_KEY"]\nY = os.environ["DATA_GHOST_KEY"]\n' }),
  ];
  fs.writeFileSync(ENVF, `${D.BEGIN}\n# source FRED added=1\nDATA_FRED_SECRET='${SECRET}'\n# source GHOST added=2\n${D.END}\n`);
  const ds = D.createDataSrc({ envFile: ENVF, lock: () => Promise.resolve(() => {}), strategies: () => S, trading: () => ({ live: false }) });
  const l = ds.list(), miss = Object.fromEntries((l.missing || []).map((m) => [m.name, m]));
  ok("list().missing:清單裡沒有的來源都列(含只在 helper.py 用到的 POLYGON);清單有的 FRED 不列", l.ok && JSON.stringify(Object.keys(miss)) === JSON.stringify(["FINMIND", "GHOST", "POLYGON"]), JSON.stringify(l.missing));
  ok("只有一行 `# source` 註解、零欄位的來源 = 沒有,算缺(GHOST)", !!miss.GHOST && !l.sources.some((s) => s.name === "GHOST"));
  ok("只比來源不比欄位:清單 FRED 只有 SECRET、程式碼用 DATA_FRED_KEY,不算缺", !miss.FRED && l.sources.some((s) => s.name === "FRED"));
  ok("fields = 程式碼裡寫到的欄位名(跨策略、跨檔合併、排序);usedBy = 用到它的策略顯示名", miss.FINMIND && JSON.stringify(miss.FINMIND.fields) === '["TOKEN","USER"]' && JSON.stringify(miss.FINMIND.usedBy) === '["A","B"]');
  ok("交易所形狀(DATA_API_KEY)與非 .py 檔不算", !miss.API && !miss.TXTONLY);
  ok("list() 整份輸出不含任何值", !JSON.stringify(l).includes(SECRET));
  ok("names():清單上的來源名,零欄位的不算,不含值", JSON.stringify(ds.names()) === '["FRED"]');
  ok("missingOf:用到 − 清單(只比名稱)", JSON.stringify(D.missingOf(["FINMIND", "FRED", "POLYGON"], ["FRED"])) === '["FINMIND","POLYGON"]' && JSON.stringify(D.missingOf(null, [])) === "[]");
  const many = Array.from({ length: D.MAX_SOURCES + 5 }, (_, i) => "S" + i);
  const big = mk("big", { "strategy.py": many.map((n) => `os.environ["DATA_${n}_KEY"]`).join("\n") });
  const ds2 = D.createDataSrc({ envFile: path.join(WS, "none.env"), lock: () => Promise.resolve(() => {}), strategies: () => [big] });
  ok("missing 上限沿用 MAX_SOURCES", ds2.list().missing.length === D.MAX_SOURCES);
  fs.rmSync(WS, { recursive: true, force: true });

  // ================= 主行程:main.js 接線 =================
  const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
  { const smiss = new Function("dataSrc", "require", "stratDataSources", "return (" + cut(main, "stratMissingSources") + ")");
    const req = (m) => require(path.join(SHELL, m)), used = () => ["FINMIND", "FRED"];
    ok("stratMissingSources:拿 stratDataSources(dir)(掃全部 .py)跟 dataSrc.names() 比;清單讀不到(null)或還沒建好 = 不講缺",
      JSON.stringify(smiss({ names: () => ["FRED"] }, req, used)("/d")) === '["FINMIND"]' && JSON.stringify(smiss({ names: () => null }, req, used)("/d")) === "[]" && JSON.stringify(smiss(null, req, used)("/d")) === "[]"
      && /missingOf\(stratDataSources\(dir\), have\)/.test(cut(main, "stratMissingSources"))); }
  ok("loadStrategy 回 missingSources", /missingSources: stratMissingSources\(dir\)/.test(cut(main, "loadStrategy")));
  ok("資料來源頁也掃整個資料夾:strategies() 注入 dir", /strategies: \(\) => listStrategies\(\)\.map\(\(s\) => \(\{[^\n]*dir: path\.join\(STRAT_DIR\(\), s\.name\)/.test(main));

  // ================= renderer:策略頁 #rp-nobt =================
  const app = fs.readFileSync(path.join(R, "app.js"), "utf8");
  const STR = {}; new Function("window", fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const STRINGS\b/m, "window.STRINGS"))(STR);
  const ZH = STR.STRINGS.zh, EN = STR.STRINGS.en;
  const tt = (k, v) => { let s = ZH[k] || k; if (v) for (const x in v) s = s.split("{" + x + "}").join(v[x]); return s; };
  const nb = el("p"); nb.id = "rp-nobt"; nb.dataset.i18n = "rp.noBt"; nb.hidden = true;
  const env = { cur: "local" }, RP = { name: "a" }, RPC = { name: "a" };
  const turn = { running: false };
  const [paint] = new Function("$", "t", "document", "ENV", "RP", "xpIsTypeB", "rpGoDataSrc", "turn", "with (turn) { " + cut(app, "rpMissKey") + cut(app, "rpNobtPaint") + "return [rpNobtPaint]; }")(
    () => nb, tt, doc, env, RP, (d) => !!d.typeB, () => {}, turn);
  const state = () => ({ hidden: nb.hidden, miss: nb.classList.contains("is-miss"), i18n: nb.dataset.i18n, text: nb.textContent, btn: nb.children.filter((c) => c.tagName === "BUTTON").length });
  RP.data = { missingSources: ["FINMIND"] }; paint(RP, false);
  let s1 = state();
  ok("缺一把、沒回測:缺金鑰態(.is-miss、拿掉 data-i18n、文字＋一顆鈕)", !s1.hidden && s1.miss && s1.i18n === undefined && s1.btn === 1 && s1.text.startsWith("缺 FINMIND 的金鑰，回測跑不起來。") && s1.text.endsWith("加金鑰"), JSON.stringify(s1));
  paint(RP, true); ok("有回測也出", !nb.hidden && nb.classList.contains("is-miss"));
  { const btn = () => nb.children.find((c) => c.tagName === "BUTTON");
    turn.running = true; RP.data = { missingSources: ["FINMIND"] }; paint(RP, false); const a = btn().disabled !== true;
    ok("回合進行中〔加金鑰〕照常可按(就地開框;busy-lock spec §2.3);rpMissSync 退場", a && !/rpMissSync/.test(app), JSON.stringify({ a })); }
  RP.data = { missingSources: ["FINMIND"], typeB: true }; paint(RP, false);
  ok("缺金鑰 > Type B:Type B 句尾換「這支跑不起來」,不出 rp.noBtB", state().miss && state().text.startsWith("缺 FINMIND 的金鑰，這支跑不起來。") && !state().text.includes(ZH["rp.noBtB"]));
  RP.data = { missingSources: ["FINMIND", "FRED"] }; paint(RP, false);
  ok("缺兩把", state().text.startsWith("缺 FINMIND、FRED 的金鑰，回測跑不起來。"));
  RP.data = { missingSources: ["FINMIND", "FRED", "POLYGON", "X"] }; paint(RP, false);
  ok("缺三把以上:列前兩個＋總數", state().text.startsWith("缺 FINMIND、FRED 等 4 個來源的金鑰，回測跑不起來。"));
  ok("英文 many 用 {k} = 剩幾個", EN["rp.missKey.many"].includes("{k} more") && /k: miss\.length - 2/.test(cut(app, "rpMissKey")));
  RP.data = { missingSources: [], typeB: true }; paint(RP, false);
  let s2 = state();
  ok("不缺、Type B、沒回測 → rp.noBtB,class 與鈕都清掉", !s2.hidden && !s2.miss && s2.i18n === "rp.noBtB" && s2.btn === 0 && s2.text === ZH["rp.noBtB"], JSON.stringify(s2));
  RP.data = { missingSources: [] }; paint(RP, false);
  ok("不缺、沒回測 → rp.noBt", state().i18n === "rp.noBt" && !state().miss && !state().hidden);
  paint(RP, true); ok("不缺、有回測 → 收起", nb.hidden && !state().miss);
  RPC.data = { missingSources: ["FINMIND"] }; env.cur = "cloud"; paint(RPC, false);
  ok("雲端視角(雲端那袋)不出缺金鑰", !state().miss && state().i18n === "rp.noBt");
  RP.data = { missingSources: ["FINMIND"] }; paint(RP, false);
  ok("雲端視角時就算拿到本機那袋也不出", !state().miss);
  env.cur = "local";
  ok("rpShowTab 交給 rpNobtPaint;applyStatic 重畫缺金鑰那格(它沒有 data-i18n)", /rpNobtPaint\(B, has\);/.test(cut(app, "rpShowTab")) && /if \(\$\("rp-nobt"\)\.classList\.contains\("is-miss"\)\) rpNobtPaint\(rpBag\(\), true\);/.test(cut(app, "applyStatic")));
  ok("時光機那態把 .is-miss 拿掉", /nobt\.classList\.remove\("is-miss"\); nobt\.dataset\.i18n = why;/.test(fs.readFileSync(path.join(R, "versions.js"), "utf8")));
  const css = fs.readFileSync(path.join(R, "app.css"), "utf8");
  ok("CSS:.is-miss 的 flex 不蓋過 [hidden](:not([hidden]))、文字 ink-2、不寫死 hex", /\.rp-nobt\.is-miss:not\(\[hidden\]\) \{ display: flex; align-items: center; gap: var\(--space-12\); flex-wrap: wrap; color: var\(--ink-2\); \}/.test(css) && /\.rp-nobt\.is-miss \.t \{ flex: 1 1 220px; min-width: 0; \}/.test(css));
  ok("〔加金鑰〕(0.1.71):就地開加金鑰框,缺幾把就幾格;存好焦點交給策略頁標題;不再開設定", /srcFillOpen\(miss, from \|\| "strat", opener, \(\) => \$\("rp-name"\)\);/.test(cut(app, "rpGoDataSrc")) && !/setCat\("src"\)|setOpen\(/.test(cut(app, "rpGoDataSrc")));
  ok("〔加金鑰〕按下就送 feature_used missing_key_go(字面、不帶來源名;0.1.71 起 = 開框),名字在白名單上、後面緊接 0.1.16 的 apikey_setup", /^function rpGoDataSrc\(opener, names, from\) \{\n  trackFeature\("missing_key_go"\);/.test(cut(app, "rpGoDataSrc"))
    && (() => { const N = require("../shell/telemetry.js").EVENTS.feature_used.name; const i = N.indexOf("missing_key_go"); return i >= 0 && N[i + 1] === "apikey_setup" && "missing_key_go".length <= 16; })());
  ok("送上雲端缺金鑰那一行:同一個框,帶那一行自己的來源名,from=handoff", /rpGoDataSrc\(b, j\.missing, "handoff"\)/.test(fs.readFileSync(path.join(R, "handoff.js"), "utf8")));

  // ================= renderer:資料頁金鑰區＋加金鑰框(0.1.71) =================
  const rsrc = fs.readFileSync(path.join(R, "datasrc.js"), "utf8");
  const udm = el("div"); udm.id = "udm";
  const ids = (root) => Object.fromEntries(all(root).filter((x) => x.id).map((x) => [x.id, x]));
  const setSrc = el("div"); setSrc.id = "set-src"; let udOnV = true;
  const $ = (id) => (id === "udm" ? udm : id === "set-src" ? setSrc : ids(udm)[id] || null);
  const calls = { save: [], many: [], ev: [], closed: 0, changed: 0 }; let saveRes = { ok: true }, listRes = { ok: true, sources: [], missing: [] }, rpHook = null;
  const UD = { m: null, opener: null };
  doc.querySelectorAll = () => []; doc.querySelector = () => null;
  [el("x")].forEach(() => {});
  const ctx = { $, t: tt, udOn: () => udOnV, LANG: "zh", document: doc, setTimeout: () => {}, srSay: () => {}, confirmBox: () => {}, UD, rpSrcChanged: () => { calls.changed++; return rpHook ? rpHook() : undefined; },
    trackEvent: (e, p) => calls.ev.push(e + ":" + p.from),
    udModalShow: (o) => { UD.opener = o; }, udModalClose: () => { calls.closed++; UD.m = null; },
    udModalHead: (title) => { const h = el("div"); h.className = "modal-head"; const h6 = el("h6"); h6.textContent = title; h.appendChild(h6); return h; },
    udFoot: (btns) => { const f = el("div"); f.className = "modal-foot"; btns.forEach((b) => f.appendChild(b)); return f; },
    window: { blave: { dataSrcList: async () => { if (listRes === "throw") throw new Error("ipc"); return listRes; },
      dataSrcSave: async (x) => { calls.save.push(JSON.parse(JSON.stringify(x))); return saveRes; }, dataSrcSaveMany: async (x) => { calls.many.push(JSON.parse(JSON.stringify(x))); return saveRes; } } } };
  const api = new Function(...Object.keys(ctx), rsrc + "\nreturn { SRC, srcSection, keyBoxOpen, srcFillOpen, srcPaint, srcKeyNew, srcLoad };")(...Object.values(ctx));
  const { SRC } = api;
  const visible = (root) => all(root).map((x) => (x.tagName ? x._text : "") + " " + (x.placeholder || "") + " " + (x.title || "")).join(" ") + root.textContent;
  SRC.loaded = true; SRC.items = [{ name: "FRED", fields: ["KEY"], usedBy: [] }, { name: "ALPACA", fields: ["KEY", "SECRET"], usedBy: ["FinMind 外資買賣超"] }];
  SRC.missing = [{ name: "FINMIND", usedBy: ["融資反轉（2）", "外資連買警示"], fields: ["TOKEN"] }];
  let sec = api.srcSection(), rows = sec.querySelectorAll(".src-row");
  ok("金鑰區(資料頁):區標題列只有「金鑰」,不畫〔新增金鑰〕(入口在新增資料框〔金鑰〕);有列就出", sec.querySelector("h6").textContent === "金鑰" && sec.querySelector(".src-sec-h").children.length === 1 && !sec.querySelector(".src-sec-h .btn-quiet") && !sec.querySelector(".btn-out") && sec.hidden === false);
  ok("列:缺金鑰排最上面,其餘照名稱", rows.map((r) => r.querySelector("b").textContent).join() === "FINMIND,ALPACA,FRED" && rows[0].dataset.miss === "FINMIND");
  const small = rows[0].querySelector("small"), st = small.querySelector(".st");
  ok("缺金鑰列小字:「還沒有金鑰」包 .st,其後「 · 用到它的：…」(含收集腳本,不再寫「策略」);title 是全文", st && st.textContent === "還沒有金鑰" && small.textContent === "還沒有金鑰 · 用到它的：融資反轉（2）、外資連買警示" && small.title === small.textContent);
  ok("一般列:「用到它的：…」/「還沒有東西用到」,不寫欄位數", rows[1].querySelector("small").textContent === "用到它的：FinMind 外資買賣超" && rows[2].querySelector("small").textContent === "還沒有東西用到" && !/欄位/.test(sec.textContent));
  ok("缺金鑰列一顆〔加金鑰〕;一般列〔修改〕〔刪除〕", rows[0].querySelectorAll(".acts .btn-quiet").map((b) => b.textContent).join() === "加金鑰" && rows[1].querySelectorAll(".acts .btn-quiet").map((b) => b.textContent).join() === "修改,刪除");
  ok("兩語的 src.rowMissing 都有第一個「 · 」可切", ZH["src.rowMissing"].indexOf(" · ") > 0 && EN["src.rowMissing"].indexOf(" · ") > 0);
  SRC.items = []; SRC.missing = [];
  ok("空(沒有金鑰、沒有缺的、沒有錯):整區藏起來(元素留著給 srcPaint 換),不印空狀態句", (() => { const e = api.srcSection(); return e.hidden === true && e.classList.contains("src-sec") && !e.querySelector(".src-rows") && !e.querySelector("p"); })());
  ok("還沒讀完:整區藏起來(讀取那一下標題不閃)", (() => { SRC.loaded = false; const e = api.srcSection(); SRC.loaded = true; return e.hidden === true; })());
  ok("空但有錯(SRC.err):整區照出、錯誤句在", (() => { SRC.err = "src.errSave"; const e = api.srcSection(); SRC.err = null; return e.hidden === false && !!e.querySelector("p"); })());
  ok("只有缺的那一列:整區出現", (() => { SRC.missing = [{ name: "FINMIND", usedBy: ["A"], fields: ["TOKEN"] }]; const e = api.srcSection(); SRC.missing = []; return e.hidden === false && e.querySelectorAll(".src-row").length === 1; })());
  { // 稽核 P3-2:讀不到清單(READ_FAILED／IPC 丟例外)要進 SRC.err,整區出現並帶一行錯誤句;下次讀到了就收回
    const shown = () => { const e = api.srcSection(); const p = e.querySelector("p"); return !e.hidden && !!p && p.textContent === ZH["src.errLoad"] && p.getAttribute("role") === "alert"; };
    listRes = { ok: false, error: "READ_FAILED", sources: [], missing: [] }; await api.srcLoad(); const a = shown();
    SRC.err = null; listRes = "throw"; await api.srcLoad(); const b = shown();
    listRes = { ok: true, sources: [], missing: [] }; await api.srcLoad(); const c = SRC.err === null && api.srcSection().hidden === true;
    SRC.err = "src.errBusy"; await api.srcLoad(); const d = SRC.err === "src.errBusy"; SRC.err = null;
    ok("讀清單失敗(!ok 或例外):SRC.err = src.errLoad,區不藏、一行錯誤句;讀到了收回(別的錯誤不被它清掉)", a && b && c && d, JSON.stringify({ a, b, c, d }));
    ok("src.errLoad 兩語都有,zh ≤25 字", !!ZH["src.errLoad"] && !!EN["src.errLoad"] && [...ZH["src.errLoad"]].length <= 25, ZH["src.errLoad"]); }
  ok("設定 › 資料來源 fallback(srcSection(true)):空的也不藏,照舊畫〔新增金鑰〕(data-k=add、開框)", (() => { const e = api.srcSection(true); const b = e.querySelector(".src-sec-h .btn-quiet"); return e.hidden === false && !!b && b.textContent === "新增金鑰" && b.dataset.k === "add" && b.getAttribute("aria-haspopup") === "dialog"; })());

  // 缺金鑰列〔加金鑰〕→ fill(一把):名稱與欄名鎖住、不顯示輸入框,只貼值
  SRC.items = [{ name: "FRED", fields: ["KEY"], usedBy: [] }]; SRC.missing = [{ name: "FINMIND", usedBy: ["A"], fields: ["TOKEN"] }];
  sec = api.srcSection(); sec.querySelectorAll(".src-row")[0].querySelector(".btn-quiet").click();
  const title = () => udm.querySelector(".modal-head h6").textContent, saveBtn = () => $("udm-save"), vals = () => udm.querySelectorAll(".src-value");
  ok("fill(一把):標題「加 FINMIND 金鑰」、一格標籤「金鑰」、沒有名稱欄與欄名欄、下面一句「存在這台電腦，儲存後不再顯示。」",
    title() === "加 FINMIND 金鑰" && vals().length === 1 && udm.querySelector(".fld-l").textContent === "金鑰" && !$("src-name") && !udm.querySelector(".src-fname") && $("src-hint").textContent === "存在這台電腦，儲存後不再顯示。");
  ok("值的輸入框:password、placeholder「貼上金鑰」、右側〔顯示〕;沒貼之前主鈕 aria-disabled、title 講缺什麼", vals()[0].type === "password" && vals()[0].placeholder === "貼上金鑰" && udm.querySelector(".src-tog").textContent === "顯示"
    && saveBtn().getAttribute("aria-disabled") === "true" && saveBtn().title === "先加金鑰" && saveBtn().textContent === "儲存");
  vals()[0].value = "  fm-token-0001 "; vals()[0].dispatchEvent({ type: "input" });
  ok("貼了值:主鈕可按", saveBtn().getAttribute("aria-disabled") === null);
  await new Promise((r) => { saveBtn().click(); setImmediate(r); }); await new Promise((r) => setImmediate(r));
  ok("存:merge 存那一把(值去掉頭尾空白)、存好才記 ud_key_saved from=miss、畫面上的值清掉、關框、策略頁重讀",
    JSON.stringify(calls.save) === JSON.stringify([{ name: "FINMIND", merge: true, fields: [{ name: "TOKEN", value: "fm-token-0001" }] }]) && calls.ev.join() === "ud_key_saved:miss"
    && vals()[0].value === "" && calls.closed === 1 && calls.changed === 1);
  // 存失敗:不記、錯誤句在主鈕上方、值不合法時字元清單進 title
  calls.ev.length = 0; saveRes = { ok: false, error: "BAD_VALUE", field: "TOKEN" };
  api.keyBoxOpen({ mode: "fill", from: "miss", groups: [{ src: "FINMIND", fields: ["TOKEN"] }] }, null);
  vals()[0].value = "a b"; vals()[0].dispatchEvent({ type: "input" });
  await new Promise((r) => { saveBtn().click(); setImmediate(r); }); await new Promise((r) => setImmediate(r));
  ok("存失敗:不記、錯誤句「TOKEN 有不能用的字元。…」、title 是字元清單、主鈕回到「儲存」可再按", calls.ev.length === 0 && $("udm-errs").textContent === "TOKEN 有不能用的字元。確認貼上的是金鑰本身。"
    && $("udm-errs").title === ZH["src.errValueTip"] && saveBtn().textContent === "儲存");
  saveRes = { ok: true };
  // fill(多把):一個框、每個來源一格,同一次存
  calls.many.length = 0;
  api.keyBoxOpen({ mode: "fill", from: "strat", groups: [{ src: "POLYGON", fields: ["KEY"] }, { src: "FRED", fields: ["KEY"] }] }, null);
  ok("fill(多把):標題「加金鑰」、標籤是來源名(mono)", title() === "加金鑰" && udm.querySelectorAll(".fld-l").map((x) => x.textContent).join() === "POLYGON,FRED" && udm.querySelector(".fld-l").classList.contains("mono"));
  vals().forEach((v, i) => { v.value = "k-000" + i; });  vals()[0].dispatchEvent({ type: "input" });
  await new Promise((r) => { saveBtn().click(); setImmediate(r); }); await new Promise((r) => setImmediate(r));
  ok("fill(多把):saveMany 一次存兩把(全部成功或全部不寫),from=strat", JSON.stringify(calls.many) === JSON.stringify([[{ name: "POLYGON", merge: true, fields: [{ name: "KEY", value: "k-0000" }] }, { name: "FRED", merge: true, fields: [{ name: "KEY", value: "k-0001" }] }]]) && calls.ev.pop() === "ud_key_saved:strat");
  api.keyBoxOpen({ mode: "fill", from: "script", groups: [{ src: "ALPACA", fields: ["KEY", "SECRET"] }], hosts: ["api.alpaca.markets"] }, null);
  ok("fill(一個來源兩欄):標籤用程式裡的欄名;有 host 時下面那句換「只會送到 {host}。」", udm.querySelectorAll(".fld-l").map((x) => x.textContent).join() === "KEY,SECRET" && $("src-hint").textContent === "只會送到 api.alpaca.markets。");
  api.keyBoxOpen({ mode: "fill", from: "strat", groups: [{ src: "ALPACA", fields: ["KEY", "SECRET"] }, { src: "POLYGON", fields: ["KEY"] }] }, null);
  ok("fill(多來源):同一個來源的欄包成一組 .src-grp(組內 8、組間 16;視覺稽核 0171 P2)", udm.querySelectorAll(".src-grp").map((g) => g.querySelectorAll(".src-value").length).join() === "2,1"
    && /\.src-grp \{ display: flex; flex-direction: column; gap: var\(--space-8\); \}/.test(fs.readFileSync(path.join(R, "datasrc.css"), "utf8")) && /\.src-grp \+ \.src-grp \{ margin-top: var\(--space-4\); \}/.test(fs.readFileSync(path.join(R, "datasrc.css"), "utf8")));
  // new:名稱＋一格金鑰;〔加一欄〕之後欄名才露出來
  SRC.items = [{ name: "FRED", fields: ["KEY"], usedBy: [] }];   // 上面幾次存檔後重讀了清單(假的 list 回空的)
  UD.opener = null; api.srcKeyNew();
  ok("new:標題「新增金鑰」、名稱 placeholder「例：FINMIND」、一格金鑰、不出欄名", title() === "新增金鑰" && $("src-name").placeholder === "例：FINMIND" && vals().length === 1 && !udm.querySelector(".src-fname"));
  $("src-name").value = "fred"; $("src-name").dispatchEvent({ type: "input" });
  ok("new:名稱輸入時轉大寫;已經有的名稱 → 主鈕停用,title「已經有 FRED。要換金鑰，按它的「修改」。」", $("src-name").value === "FRED" && saveBtn().getAttribute("aria-disabled") === "true" && saveBtn().title === "已經有 FRED。要換金鑰，按它的「修改」。");
  $("src-name").value = "DATAX"; $("src-name").dispatchEvent({ type: "input" });
  ok("new:DATA 開頭 → 「名稱不能用 DATA 開頭，換一個。」", saveBtn().title === "名稱不能用 DATA 開頭，換一個。");
  ok("new:名稱有問題時原因寫進訊息槽(不只在 title)", $("udm-errs").textContent === "名稱不能用 DATA 開頭，換一個。");
  $("src-name").value = "fred"; $("src-name").dispatchEvent({ type: "input" });
  ok("new:撞名的原因也進訊息槽", $("udm-errs").textContent === "已經有 FRED。要換金鑰，按它的「修改」。");
  $("src-name").value = "fredy"; $("src-name").dispatchEvent({ type: "input" });
  ok("new:名稱改好,訊息槽收掉", $("udm-errs").textContent === "");
  const sent0 = calls.save.length + calls.many.length;
  await new Promise((r) => { saveBtn().click(); setImmediate(r); });
  ok("new:值還沒填就按失效的〔儲存〕:title 那句寫進訊息槽,不送", $("udm-errs").textContent === "先加金鑰" && calls.save.length + calls.many.length === sent0, $("udm-errs").textContent);
  $("src-name").value = "alpaca2"; $("src-name").dispatchEvent({ type: "input" }); vals()[0].value = "kv-0001";
  udm.querySelectorAll(".src-more .btn-quiet")[0].click();
  const fns = udm.querySelectorAll(".src-fname");
  ok("〔加一欄〕:每列變成「欄名｜值｜✕」,第一列欄名帶 KEY、新列空白 placeholder「例：SECRET」;已填的值原地搬過去", fns.length === 2 && fns[0].value === "KEY" && fns[1].value === "" && fns[1].placeholder === "例：SECRET"
    && vals()[0].value === "kv-0001" && udm.querySelectorAll(".src-rm").length === 2);
  fns[1].value = "secret"; fns[1].dispatchEvent({ type: "input" }); vals()[1].value = "sv-0001"; vals()[1].dispatchEvent({ type: "input" });
  calls.save.length = 0;
  await new Promise((r) => { saveBtn().click(); setImmediate(r); }); await new Promise((r) => setImmediate(r));
  ok("new:存 isNew、兩欄,from=page", JSON.stringify(calls.save) === JSON.stringify([{ name: "ALPACA2", isNew: true, fields: [{ name: "KEY", value: "kv-0001" }, { name: "SECRET", value: "sv-0001" }] }]) && calls.ev.pop() === "ud_key_saved:page");
  // edit:每欄「已儲存〔取代〕」,按取代才有輸入框;不能改名稱
  SRC.items = [{ name: "FRED", fields: ["KEY"], usedBy: [] }]; sec = api.srcSection(); sec.querySelectorAll(".src-row")[0].querySelectorAll(".btn-quiet")[0].click();
  ok("edit:標題「修改 FRED 金鑰」、「已儲存〔取代〕」、沒有名稱欄、只有一欄時不出 ✕、還沒取代主鈕停用", title() === "修改 FRED 金鑰" && udm.querySelector(".src-saved").textContent === "已儲存" && !$("src-name") && !udm.querySelector(".src-rm") && vals().length === 0 && saveBtn().getAttribute("aria-disabled") === "true");
  udm.querySelector(".src-val .btn-quiet").click();
  vals()[0].value = "fred-new-0001"; vals()[0].dispatchEvent({ type: "input" }); calls.save.length = 0;
  await new Promise((r) => { saveBtn().click(); setImmediate(r); }); await new Promise((r) => setImmediate(r));
  ok("edit:按〔取代〕才有輸入框;存的是修改(isNew false),from=edit", JSON.stringify(calls.save) === JSON.stringify([{ name: "FRED", isNew: false, fields: [{ name: "KEY", value: "fred-new-0001" }], drop: [] }]) && calls.ev.pop() === "ud_key_saved:edit");
  { // edit 兩欄:已儲存的欄名畫成字(不是唯讀輸入框;視覺稽核 0171 P1);新加的那欄才是輸入框,跟已儲存的撞名一樣擋
    SRC.items = [{ name: "ALPACA", fields: ["KEY", "SECRET"], usedBy: [] }]; sec = api.srcSection(); sec.querySelectorAll(".src-row")[0].querySelectorAll(".btn-quiet")[0].click();
    const txt = udm.querySelectorAll(".src-fname-t").map((x) => x.textContent).join();
    const before = udm.querySelectorAll(".src-fname").length;
    udm.querySelectorAll(".src-more .btn-quiet")[0].click();
    const nf = udm.querySelectorAll(".src-fname");
    nf[0].value = "secret"; nf[0].dispatchEvent({ type: "input" });
    const dup = $("udm-errs").textContent;
    nf[0].value = "token"; nf[0].dispatchEvent({ type: "input" });
    ok("edit 兩欄:已儲存的 KEY、SECRET 是字、沒有輸入框;〔加一欄〕的新欄是輸入框;新欄撞到已儲存的 SECRET → 欄名錯誤進訊息槽,改好收掉",
      txt === "KEY,SECRET" && before === 0 && nf.length === 1 && dup !== "" && $("udm-errs").textContent === "", { txt, before, n: nf.length, dup }); }
  { // 設定 › 資料來源那一頁(#set-src):總開關開著不畫(免得兩個 src-sec-t);關著才畫;關→開時把畫過的那份拿掉
    udOnV = true; api.srcPaint(); const onEmpty = !setSrc.querySelector(".src-sec");
    udOnV = false; api.srcPaint(); const offDrawn = !!setSrc.querySelector(".src-sec") && setSrc.querySelector("#src-sec-t") !== null;
    udOnV = true; api.srcPaint(); const cleared = !setSrc.querySelector(".src-sec");
    ok("總開關開著:金鑰區不畫進藏著的 #set-src;關著才畫;再打開就拿掉", onEmpty && offDrawn && cleared, { onEmpty, offDrawn, cleared });
    udOnV = false; SRC.items = []; SRC.missing = []; api.srcPaint(); const fb = setSrc.querySelector(".src-sec"), fbAdd = fb && fb.querySelector(".src-sec-h .btn-quiet");
    ok("總開關關著、沒有任何金鑰:#set-src 那一區不藏,〔新增金鑰〕還在(不能變成加不了金鑰的死路)", !!fb && fb.hidden === false && !!fbAdd && fbAdd.textContent === "新增金鑰" && fbAdd.dataset.k === "add");
    udOnV = true; api.srcPaint(); }
  // 策略頁存好:等策略頁那一格重讀完才判開框的鈕還在不在;鈕跟著那一格消失 → 焦點交給策略頁標題(refocus)
  { const opener = el("button"); let gone = false, refocused = 0;
    Object.defineProperty(opener, "isConnected", { get: () => !gone }); opener.offsetParent = {};
    rpHook = () => new Promise((r) => setImmediate(() => { gone = true; r(); }));
    UD.opener = opener; api.keyBoxOpen({ mode: "fill", from: "strat", groups: [{ src: "ZZ", fields: ["KEY"] }], refocus: () => { refocused++; return null; } }, opener);
    vals()[0].value = "zz-0001"; vals()[0].dispatchEvent({ type: "input" });
    await new Promise((r) => { saveBtn().click(); setImmediate(r); }); for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
    rpHook = null;
    ok("策略頁存好:等 rpSrcChanged 的重讀做完,開框的鈕不在了 → 交給 refocus(策略頁標題)", gone && refocused === 1, { gone, refocused });
    ok("app.js rpSrcChanged 回 stratReload 的 promise", /^function rpSrcChanged\(\) \{ if \(RP\.name\) return stratReload\(RP\.name\); \}/m.test(app)); }
  // 策略頁／送上雲端的〔加金鑰〕:開框這一刻已經有了的來源不再要(別處剛存好,merge 也不該拿這格的空值去蓋)
  listRes = { ok: true, sources: [{ name: "POLYGON", fields: ["KEY"], usedBy: [] }], missing: [{ name: "FRED", usedBy: ["A"], fields: ["TOKEN"] }] };
  UD.m = null; await api.srcFillOpen(["POLYGON", "FRED"], "strat", null);
  ok("srcFillOpen:已經有的 POLYGON 不出格,只要 FRED(欄名照清單的 missing)", UD.m && UD.m.K.groups.map((g) => g.src + ":" + g.fields.join("+")).join() === "FRED:TOKEN" && title() === "加 FRED 金鑰");
  UD.m = null; const ch0 = calls.changed; await api.srcFillOpen(["POLYGON"], "strat", null); await new Promise((r) => setImmediate(r));
  ok("srcFillOpen:全都有了 → 不開框,直接重讀", UD.m === null && calls.changed === ch0 + 1);
  listRes = { ok: true, sources: [], missing: [] };
  // edit 拿掉一欄:送 drop(只拿掉這欄;框開著時 agent 加的欄位由主行程照留,見 check_shell_datasrc.js)
  api.keyBoxOpen({ mode: "edit", from: "edit", name: "ALPACA", fields: ["KEY", "SECRET"] }, null);
  udm.querySelectorAll(".src-rm")[1].click(); udm.querySelector(".src-val .btn-quiet").click();
  vals()[0].value = "alp-new-0001"; vals()[0].dispatchEvent({ type: "input" }); calls.save.length = 0;
  await new Promise((r) => { saveBtn().click(); setImmediate(r); }); await new Promise((r) => setImmediate(r));
  ok("edit 按 ✕ 拿掉 SECRET:送 drop [SECRET],不是整份照列", JSON.stringify(calls.save) === JSON.stringify([{ name: "ALPACA", isNew: false, fields: [{ name: "KEY", value: "alp-new-0001" }], drop: ["SECRET"] }]), calls.save);
  ok("介面上看不到 DATA_X_Y(區、框的字、placeholder、title)", !/DATA_/.test(visible(sec) + visible(udm)) && !/DATA_/.test(Object.keys(ZH).filter((k) => /^src\./.test(k)).map((k) => ZH[k] + EN[k]).join()));
  ok("刪掉的字:名稱規則句、常用欄名、DATA_ 那句、返回、雲端名單", ["src.howto", "src.common", "src.back", "src.nameLocked", "src.fields", "src.empty1", "src.cloudLead", "src.cloudEmpty", "src.rowLocal.one", "src.rowLocalNone.one"].every((k) => !(k in ZH) && !(k in EN)));
  { const dcss = fs.readFileSync(path.join(R, "datasrc.css"), "utf8"), ucss = fs.readFileSync(path.join(R, "userdata.css"), "utf8");
    ok("視覺稽核 M1:暗面框裡的錯誤字走 redBlack", /^\[data-theme="dark"\] \.ud-modal \.ud-err \{ color: var\(--color-redBlack\); \}/m.test(ucss));
    ok("視覺稽核 M4:金鑰列的鈕熱區 44 高、區標題鈕 36 高(只剩設定 fallback 有這顆,範圍縮到 #set-src)且區標題下距 8", /^\.src-row \.acts \.btn-quiet::before \{ inset: calc\(50% - 22px\) -8px; \}/m.test(dcss)
      && /^#set-src \.src-sec-h \.btn-quiet::before \{ inset: calc\(50% - 18px\) -8px; \}/m.test(dcss) && !/^\.src-sec-h \.btn-quiet::before/m.test(dcss) && /^\.src-sec-h \{[^}]*margin-bottom: var\(--space-8\);/m.test(dcss)); }
  ok("視覺稽核 P5／P6:英文區標題鈕與新增框是 New Key、列上的鈕是 Add Key;0.1.74 起三個詳情頁同一個說法「用它的策略」(collect-detail-redesign §2,sc.kv.users 拿掉)",
    EN["src.add"] === "New Key" && EN["src.tNew"] === "New Key" && EN["src.addMissing"] === "Add Key" && !("sc.kv.users" in ZH) && !("sc.kv.users" in EN) && ZH["ud.sec.users"] === "用它的策略" && EN["ud.sec.users"] === "Strategies Using It"
    && /\[t\("ud\.sec\.users"\), udUsers\(D\)\]/.test(fs.readFileSync(path.join(R, "userdata.js"), "utf8")));
  // ================= renderer:新增資料框第四格〔金鑰〕(設計 key-in-add-data-2026-12-05) =================
  // userdata.js 的框(udModalShow／udModalClose／udModalHead／scSrcPaint／Esc 那一行)真的切出來跑,頁面掛在 ROOT 底下,
  // isConnected／offsetParent 照祖先算(藏起來或拔掉就是 null)
  { const ud = fs.readFileSync(path.join(R, "userdata.js"), "utf8");
    const ROOT = el("body");
    const el2 = (tag) => { const e = el(tag);
      Object.defineProperty(e, "isConnected", { get: () => { for (let p = e; p; p = p.parent) if (p === ROOT) return true; return false; } });
      Object.defineProperty(e, "offsetParent", { get: () => { for (let p = e; p; p = p.parent) { if (p.hidden) return null; if (p === ROOT) return ROOT; } return null; } });
      e.focus = () => { doc2.activeElement = e; };
      return e; };
    const doc2 = { activeElement: null, createElement: el2, createTextNode: (s) => ({ text: s, children: [] }), querySelector: (s) => ROOT.querySelector(s), querySelectorAll: (s) => ROOT.querySelectorAll(s) };
    const mkIn = (parent, tag, cls, id) => { const e = el2(tag); if (cls) e.className = cls; if (id) e.id = id; parent.appendChild(e); return e; };
    const page = mkIn(ROOT, "div", "", "ud"), head = mkIn(page, "header", "main-head ud-head"), hName = mkIn(head, "h5", "main-head-name"), act = mkIn(head, "div", "act");
    const addBtn = mkIn(act, "button", "btn-out"); addBtn.textContent = "新增資料";
    const body = mkIn(page, "div", "ud-body");
    mkIn(ROOT, "div", "", "view-ws"); mkIn(ROOT, "div", "", "set-scrim");
    const scrim = mkIn(ROOT, "div", "", "udm-scrim"); scrim.hidden = true; const box = mkIn(scrim, "div", "", "udm");
    const $2 = (id) => all(ROOT).find((x) => x.id === id) || null;
    const UD2 = { m: null, opener: null }, S2 = { ev: [], save: [], list: { ok: true, sources: [], missing: [] }, removed: [], shown: 0 };
    const ctx2 = { $: $2, t: tt, LANG: "zh", document: doc2, setTimeout: (f) => f(), requestAnimationFrame: () => {}, srSay: () => {}, UD: UD2, trapTab: () => {},
      udOn: () => true, trackEvent: (e, p) => S2.ev.push(e + ":" + p.from), rpSrcChanged: () => {}, tcPoll: () => {}, udFillAbort: () => {},
      tcRtOpen: () => { UD2.m = { kind: "tc" }; }, scDescPaint: () => { UD2.m = { kind: "scdesc" }; }, udAddManual: () => { UD2.m = { kind: "add" }; },
      confirmBox: (o) => o.onOk(),
      window: { blave: { dataSrcList: async () => S2.list, dataSrcSave: async (x) => { S2.save.push(JSON.parse(JSON.stringify(x))); return S2.hold ? S2.hold : { ok: true }; },
        dataSrcBlockers: async () => [], dataSrcRemove: async (n) => { S2.removed.push(n); return { ok: true }; } } } };
    const udPart = ud.match(/^const udEl = .*$/m)[0] + "\n" + ud.match(/^const udBtn = .*$/m)[0] + "\n" + ["udModalShow", "udModalClose", "udModalHead", "udFoot", "udAddOpen", "scSrcPaint"].map((n) => cut(ud, n)).join("\n");
    const escLine = ud.match(/^  sc\.addEventListener\("keydown", .*$/m)[0];
    const wrapShow = "const __show = udModalShow; udModalShow = function (o) { __counts.shown++; return __show(o); };";
    const K2 = new Function(...Object.keys(ctx2), "__counts", rsrc + "\n" + udPart.replace("function udModalShow(", "var udModalShow = function udModalShow(") + "\n" + wrapShow
      + "\n{ const sc = $(\"udm-scrim\");\n" + escLine + "\n}\nreturn { SRC, srcSection, srcPaint, udAddOpen, udModalClose };")(...Object.values(ctx2), S2);
    const sec0 = K2.srcSection(); body.appendChild(sec0); K2.SRC.loaded = true;
    const opts = () => box.querySelectorAll(".ud-srcopt"), title2 = () => box.querySelector(".modal-head h6").textContent;
    const tick = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };

    addBtn.focus(); K2.udAddOpen(addBtn);
    const o = opts();
    ok("新增資料框四格,順序:收集腳本、手動更新、即時行情、金鑰(走查 0174 A3);焦點落在第一格收集腳本", o.map((b) => b.dataset.src).join() === "script,manual,rt,key"
      && o.map((b) => b.querySelector(".n").textContent).join() === "收集腳本,手動更新,即時行情,金鑰" && doc2.activeElement === o[0], o.map((b) => b.dataset.src).join());
    ok("第四格描述:「存資料商的金鑰，給腳本和策略用。」(en: Store a data provider’s key for scripts and strategies.)",
      o[3].querySelector(".m").textContent === "存資料商的金鑰，給腳本和策略用。" && EN["ud.src.key"] === "Key" && EN["ud.src.keyD"] === "Store a data provider’s key for scripts and strategies.");
    o[3].click();
    ok("按〔金鑰〕:同一個框原地換頁(不再開一次框、UD.opener 仍是頁首〔新增資料〕)、標題「新增金鑰」、有返回鈕、焦點在名稱欄、from=page",
      title2() === "新增金鑰" && S2.shown === 1 && UD2.opener === addBtn && !!box.querySelector(".ud-back") && doc2.activeElement === $2("src-name") && UD2.m && UD2.m.kind === "key" && UD2.m.K.from === "page" && UD2.m.K.mode === "new",
      JSON.stringify({ t: title2(), shown: S2.shown, opener: UD2.opener === addBtn, back: !!box.querySelector(".ud-back") }));
    { const nm = $2("src-name"), v = box.querySelector(".src-value"); nm.value = "fmx"; nm.dispatchEvent({ type: "input" }); v.value = "pasted-0001"; v.dispatchEvent({ type: "input" });
      box.querySelector(".ud-back").click();
      const back4 = opts().length === 4 && UD2.m.kind === "src";
      opts()[3].click();
      ok("返回:回到四格;剛貼的值清掉(舊輸入框也清空),再進來名稱與金鑰都是空的", back4 && v.value === "" && $2("src-name").value === "" && box.querySelector(".src-value").value === "", JSON.stringify({ back4, old: v.value })); }
    box.querySelector(".modal-close").click();
    ok("從金鑰那一步按 ✕:框關掉、焦點回頁首〔新增資料〕", scrim.hidden && doc2.activeElement === addBtn);
    K2.udAddOpen(addBtn); opts()[3].click(); $2("src-name").focus();
    scrim.dispatchEvent({ type: "keydown", key: "Escape", isComposing: false, preventDefault() {}, stopPropagation() {} });
    ok("從金鑰那一步按 Esc:框關掉、焦點回頁首〔新增資料〕", scrim.hidden && doc2.activeElement === addBtn);
    K2.udAddOpen(addBtn); opts()[3].click();
    $2("src-name").value = "fmx"; $2("src-name").dispatchEvent({ type: "input" }); box.querySelector(".src-value").value = "fm-0001"; box.querySelector(".src-value").dispatchEvent({ type: "input" });
    S2.list = { ok: true, sources: [{ name: "FMX", fields: ["KEY"], usedBy: [] }], missing: [] };
    $2("udm-save").click(); await tick();
    const secNow = ROOT.querySelector(".src-sec");
    ok("從金鑰那一步儲存:存 isNew、ud_key_saved from=page、關框、焦點回頁首〔新增資料〕、金鑰區出現並有新的那一列",
      JSON.stringify(S2.save) === JSON.stringify([{ name: "FMX", isNew: true, fields: [{ name: "KEY", value: "fm-0001" }] }]) && S2.ev.join() === "ud_key_saved:page"
      && scrim.hidden && doc2.activeElement === addBtn && secNow && secNow.hidden === false && secNow.querySelectorAll(".src-row").map((r) => r.querySelector("b").textContent).join() === "FMX",
      JSON.stringify({ ev: S2.ev, focus: doc2.activeElement && doc2.activeElement.textContent, hidden: secNow && secNow.hidden }));

    { // 稽核 P3-1:儲存還在等主行程時按返回不動作;等回來時框已經換成別的(✕ 後重開)就退場,不關框、不寫錯誤槽、不動主鈕
      const pend = () => { let res; S2.hold = new Promise((r) => { res = r; }); return (v) => { S2.hold = null; res(v); }; };
      const fill = () => { $2("src-name").value = "zzz"; $2("src-name").dispatchEvent({ type: "input" }); box.querySelector(".src-value").value = "zz-0001"; box.querySelector(".src-value").dispatchEvent({ type: "input" }); };
      K2.udAddOpen(addBtn); opts()[3].click(); fill();
      let done = pend(); $2("udm-save").click(); await tick(2);
      const K0 = UD2.m && UD2.m.K; box.querySelector(".ud-back").click();
      const stayed = title2() === "新增金鑰" && UD2.m && UD2.m.K === K0 && box.querySelector(".src-value").value === "zz-0001";
      done({ ok: false, error: "BUSY" }); await tick();
      ok("儲存中按返回:不動作(還在新增金鑰、值還在);失敗回來錯誤寫進自己這一步", stayed && $2("udm-errs").textContent === ZH["src.errBusy"], JSON.stringify({ stayed, err: $2("udm-errs") && $2("udm-errs").textContent }));
      for (const res of [{ ok: false, error: "BUSY" }, { ok: true }]) {
        $2("udm-errs").textContent = ""; fill(); done = pend(); $2("udm-save").click(); await tick(2);
        box.querySelector(".modal-close").click();
        K2.udAddOpen(addBtn); opts()[3].click(); const K1 = UD2.m.K, saveB = $2("udm-save"), gate0 = saveB.getAttribute("aria-disabled"), txt0 = saveB.textContent;
        done(res); await tick();
        ok("儲存中按 ✕ 再重開金鑰那一步,舊的儲存回來(" + (res.ok ? "成功" : "失敗") + "):不關新框、不寫錯誤槽、主鈕不動",
          !scrim.hidden && UD2.m && UD2.m.K === K1 && $2("udm-errs").textContent === "" && saveB.getAttribute("aria-disabled") === gate0 && saveB.textContent === txt0,
          JSON.stringify({ open: !scrim.hidden, same: UD2.m && UD2.m.K === K1, err: $2("udm-errs").textContent, gate: saveB.getAttribute("aria-disabled"), txt: saveB.textContent }));
      }
      box.querySelector(".modal-close").click(); S2.save.length = 0; S2.ev.length = 0;
    }
    // 刪除後焦點:區裡第一個 [data-k] → 頁首〔新增資料〕→ 頁首標題
    S2.list = { ok: true, sources: [{ name: "AAA", fields: ["KEY"], usedBy: [] }, { name: "FMX", fields: ["KEY"], usedBy: [] }], missing: [] }; K2.SRC.items = S2.list.sources; K2.srcPaint();
    S2.list = { ok: true, sources: [{ name: "AAA", fields: ["KEY"], usedBy: [] }], missing: [] };
    ROOT.querySelectorAll(".src-sec [data-k]").find((b) => b.dataset.k === "d:FMX").click(); await tick();
    ok("刪掉一把、區裡還有:焦點落在區裡第一個 [data-k](AAA 的〔修改〕)", doc2.activeElement && doc2.activeElement.dataset.k === "e:AAA", doc2.activeElement && JSON.stringify(doc2.activeElement.dataset));
    S2.list = { ok: true, sources: [], missing: [] };
    ROOT.querySelectorAll(".src-sec [data-k]").find((b) => b.dataset.k === "d:AAA").click(); await tick();
    ok("刪掉最後一把:整區藏起來、焦點落在頁首〔新增資料〕", ROOT.querySelector(".src-sec").hidden === true && doc2.activeElement === addBtn && S2.removed.join() === "FMX,AAA");
    S2.list = { ok: true, sources: [{ name: "BBB", fields: ["KEY"], usedBy: [] }], missing: [] }; K2.SRC.items = S2.list.sources; K2.srcPaint();
    S2.list = { ok: true, sources: [], missing: [] }; addBtn.hidden = true;
    ROOT.querySelectorAll(".src-sec [data-k]").find((b) => b.dataset.k === "d:BBB").click(); await tick();
    ok("刪掉最後一把、〔新增資料〕也不在:焦點交給頁首標題", doc2.activeElement === hName);
    addBtn.hidden = false;

    // 設定 › 資料來源(總開關關著):原地換掉的那一份也照舊有〔新增金鑰〕,空的不藏
    body.textContent = ""; const setEl = mkIn(ROOT, "div", "", "set-src"); page.hidden = true;
    const K3 = new Function(...Object.keys(ctx2), rsrc + "\nreturn { SRC, srcPaint };")(...Object.values({ ...ctx2, udOn: () => false }));
    K3.SRC.loaded = true; K3.srcPaint(); K3.srcPaint();
    const fs3 = setEl.querySelectorAll(".src-sec");
    ok("設定 fallback 重畫(replaceWith 那條路):仍是一區、不藏、有〔新增金鑰〕", fs3.length === 1 && fs3[0].hidden === false && !!fs3[0].querySelector('.src-sec-h .btn-quiet') && fs3[0].querySelector(".src-sec-h .btn-quiet").dataset.k === "add");
    S2.list = { ok: true, sources: [], missing: [] };
    const K4 = new Function(...Object.keys(ctx2), rsrc + "\nreturn { SRC, srcPaint };")(...Object.values({ ...ctx2, udOn: () => false }));
    K4.SRC.loaded = true; K4.SRC.items = [{ name: "CCC", fields: ["KEY"], usedBy: [] }]; setEl.textContent = ""; K4.srcPaint();
    setEl.querySelectorAll("[data-k]").find((b) => b.dataset.k === "d:CCC").click(); await tick();
    ok("設定 fallback 刪掉最後一把:焦點落在〔新增金鑰〕(區裡第一個 [data-k])", doc2.activeElement && doc2.activeElement.dataset.k === "add");
  }
  ok("renderer 那一半仍不用 innerHTML", !/innerHTML|insertAdjacentHTML|outerHTML/.test(rsrc + cut(app, "rpNobtPaint")));

  console.log(red ? `\n${red} 條紅` : "\n全綠");
  process.exit(red ? 1 : 0);
})();
