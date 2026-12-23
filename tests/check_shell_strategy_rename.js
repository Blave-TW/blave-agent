// 側欄策略改名的外殼這一半(spec strategy-rename-2026-11-05;lib：tests/check_strategy_rename.py、runtime：tests/check_rename_command.py)。
// 真碼從原文切出來跑,不開 Electron:
//  ① main.js 的 codeHash 跟 lib 同一個定義(tests/fixtures/code_hash_name.json),舊的整檔 hash 也認;〔改名〕的能力看 lib 的 STRATEGY_RENAME
//  ② rename_strategy:daemon 只收 {name, display_name}、雲端兩份白名單都有、埋點白名單有 strat_rename
//  ③ 名稱規則三常數 = lib.strategy(NAME_MAX、不收的字、包在 [ ] 裡);同名比對 NFKC + 小寫、不比自己;打到 60 字是提示不是錯
//  ④ 錯誤碼對應的 key 兩語都在;選單:〔改名〕在第一條線下第一項、移到資料夾上面不再有線、旗標鈕開的不出送上雲端與移到資料夾;編輯列擋重建、回合結束照失焦收
// 跑法:node tests/check_shell_strategy_rename.js
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const ROOT = path.join(__dirname, ".."), SH = path.join(ROOT, "shell"), R = path.join(SH, "renderer");
const read = (p) => fs.readFileSync(p, "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + JSON.stringify(d).slice(0, 300))); if (!c) red++; };
const lineOf = (src, re) => { const m = re.exec(src); return m ? m[0] + "\n" : ""; };
function fnOf(src, name) {
  let a = src.indexOf("function " + name + "("); if (a < 0) return "";
  let i = src.indexOf("{", src.indexOf(")", a)), d = 0;
  for (; i < src.length; i++) { if (src[i] === "{") d++; else if (src[i] === "}" && --d === 0) break; }
  return src.slice(a, i + 1);
}

// ① hash
const main = read(path.join(SH, "main.js"));
const hashSrc = ["HASH_NAME_LINE_RE", "sha16", "codeHash", "codeHashMatches"].map((k) => lineOf(main, new RegExp("^const " + k + " = [^\\n]*", "m"))).join("");
const H = new Function("crypto", hashSrc + "return { codeHash, codeHashMatches, sha16 };")(crypto);
const fx = JSON.parse(read(path.join(__dirname, "fixtures", "code_hash_name.json")));
for (const c of fx.cases) {
  const want = crypto.createHash("sha256").update(Buffer.from(c.norm, "utf8")).digest("hex").slice(0, 16);
  ok("① codeHash fixture: " + c.why, H.codeHash(Buffer.from(c.src, "utf8")) === want, H.codeHash(Buffer.from(c.src, "utf8")));
}
{ const b = Buffer.from('A = 1\nDISPLAY_NAME = "x"\n', "utf8");
  ok("① codeHashMatches 認舊的整檔 hash,不認 null", H.codeHashMatches(b, H.sha16(b)) && H.codeHashMatches(b, H.codeHash(b)) && !H.codeHashMatches(b, null)); }
ok("① 掃描／樣本外的過時判斷改用 codeHashMatches(改名不算改碼)", /!codeHashMatches\(codeBuf, r\.code_hash\)/.test(main) && !/digest\("hex"\)\.slice\(0, 16\); for \(const r of \[scan, wf\]\)/.test(main));
ok("① 本機〔改名〕的能力 = lib 的 STRATEGY_RENAME 那一行,listStrategies 每支帶 renamable",
  /function libRenames\(ws\)[\s\S]{0,400}\/\^STRATEGY_RENAME\\s\*=\\s\*1\\b\/m\.test/.test(main) && /version: stratVersionNow\(dir\), renamable, jobRunning \}/.test(main));
ok("① lib/strategy.py 有那一行", /^STRATEGY_RENAME\s*=\s*1\b/m.test(read(path.join(ROOT, "lib", "strategy.py"))));

// ② 指令與埋點白名單
const daemon = require(path.join(SH, "daemon.js")), tele = require(path.join(SH, "telemetry.js"));
ok("② daemon UI_COMMANDS 有 rename_strategy", daemon.UI_COMMANDS.has("rename_strategy"));
const good = { name: "abc_1", display_name: "均線 A" };
const shapes = [[good, true], [{ name: "abc", display_name: "" }, true], [{ name: "abc" }, false], [{ display_name: "x" }, false],
  [{ ...good, n: 1 }, false], [{ name: "a.b", display_name: "x" }, false], [{ name: "x".repeat(129), display_name: "x" }, false],
  [{ name: "abc", display_name: 5 }, false], [{ name: "abc", display_name: "x".repeat(401) }, false]];
for (const [a, want] of shapes) ok("② argsOk(rename_strategy, " + JSON.stringify(a).slice(0, 60) + ") = " + want, daemon.argsOk("rename_strategy", a) === want);
const shipped = JSON.parse(lineOf(main, /const CLOUD_SHIPPED = (\[[^\]]*\])/).replace(/^.*?= /, "").replace(/;\s*$/, ""));
const trade = read(path.join(R, "trade.js")), envCmds = JSON.parse(lineOf(trade, /^const ENV_CLOUD_CMDS = [^\n]*/m).replace(/^.*?= /, "").replace(/;\s*$/, ""));
ok("② 雲端兩份白名單(main.js CLOUD_SHIPPED、trade.js ENV_CLOUD_CMDS)都有 rename_strategy", shipped.includes("rename_strategy") && envCmds.includes("rename_strategy"));
const feat = tele.EVENTS.feature_used && tele.EVENTS.feature_used.name;
ok("② feature_used 白名單有 strat_rename(≤16 字)", Array.isArray(feat) && feat.includes("strat_rename") && "strat_rename".length <= 16);
ok("② 雲端清單帶 renamable(runtime 報告 = true 才算)", /renamable: x\.renamable === true/.test(trade));

// ③ 名稱規則
const rn = read(path.join(R, "stratrename.js")), lib = read(path.join(ROOT, "lib", "strategy.py"));
const consts = ["SRN_NAME_MAX", "SRN_NAME_BAD", "srnWrapped", "srnCp", "srnFold"].map((k) => lineOf(rn, new RegExp("^const " + k + " = [^\\n]*", "m"))).join("");
const P = (list) => new Function("RP", "TR_BAGS", "envCloudList", consts + fnOf(rn, "srnOthers") + fnOf(rn, "srnProblem") + "return { srnProblem, SRN_NAME_MAX, SRN_NAME_BAD };")({ list }, { cloud: {} }, () => []);
const L = P([{ name: "me", displayName: "我" }, { name: "other", displayName: "Ｔrend Ａ" }, { name: "plain_id", displayName: null }]);
ok("③ NAME_MAX = lib NAME_MAX = 60", L.SRN_NAME_MAX === 60 && /^NAME_MAX = 60$/m.test(lib));
ok("③ 不收的字跟 spec 同一組 `、;:；：「」\"\\`,lib 也都不收", [..."、;:；：「」\"\\"].every((c) => L.SRN_NAME_BAD.test("a" + c) && lib.includes(c === "\\" ? "\\\\\\\\" : c)));
const sp = (v) => { const p = L.srnProblem({ env: "local" }, "me", v); return p ? p.key + (p.hint ? "+hint" : "") + (p.c ? ":" + p.c : "") : null; };
const cases = [["趨勢 B", null], ["a;b", "strat.nameBad:;"], ["名「x」", "strat.nameBad:「"], ["[範本]", "strat.nameWrapped"], ["[測試] 均線", null],
  ["ETH（4h）", null], ["trend a", "strat.nameDup"], [" PLAIN_ID ", "strat.nameDup"], ["我", null], ["x".repeat(60), "strat.nameMax+hint"], ["x".repeat(59), null]];
for (const [v, want] of cases) ok("③ srnProblem(" + JSON.stringify(v.slice(0, 12)) + ") = " + want, sp(v) === want, sp(v));
ok("③ 字數按 code point(不是 UTF-16 單位)", /Array\.from\(v\)\.length/.test(rn) && /Array\.from\(ed\.input\.value\)\.slice\(0, SRN_NAME_MAX\)/.test(rn));

// ④ 錯誤碼、字、選單、生命週期
const errKeys = JSON.parse(lineOf(rn, /^const SRN_ERR_KEYS = [\s\S]*?\};/m).replace(/^.*?= /, "").replace(/;\s*$/, "").replace(/(\w+):/g, '"$1":'));
ok("④ 錯誤碼表涵蓋 lib／runtime 的每個拒絕碼", ["BAD_NAME", "DUPLICATE", "TURN_RUNNING", "JOB_RUNNING", "NOT_LITERAL", "NOT_FOUND"].every((k) => k in errKeys));
const S = new Function(read(path.join(R, "strings.js")) + "; return STRINGS;")();
const keys = ["strat.rename", "strat.menu", "strat.nameAria", "strat.nameMax", "strat.nameBad", "strat.nameWrapped", "strat.nameDup", "strat.renameGone", "strat.renameNoLiteral", "strat.renameFail", "strat.renameJob", "strat.renamed"]
  .concat(Object.values(errKeys).filter(Boolean));
ok("④ 用到的 key 兩語都有", keys.every((k) => S.en[k] && S.zh[k]), keys.filter((k) => !S.en[k] || !S.zh[k]));
ok("④ {c}／{name} 佔位在兩語都在", S.zh["strat.nameBad"].includes("{c}") && S.en["strat.nameBad"].includes("{c}") && S.en["strat.menu"].includes("{name}") && S.zh["strat.renamed"].includes("{name}"));
const flags = read(path.join(R, "stratflags.js")), build = fnOf(flags, "sfPopBuild");
ok("④ 選單順序:旗標 — 改名、移除旗標、送上雲端／拉回、移到資料夾 — 移到垃圾桶(最多兩條線:搬家與移到資料夾上面都沒有線)", /sfPop\.append\(d1, rn, rm, ho, moves, d2, del, why\)/.test(build) && !/const dm = sep\(\)/.test(build) && !/const dh = sep\(\)/.test(build) && /hidden = !\(canRn \|\| cur \|\| hoDir \|\| mv\)/.test(fnOf(flags, "sfPopOpen")));
// 旗標鈕開的只有色塊與「移除旗標」;改名、送上雲端／拉回、移到資料夾只在右鍵。真的 sfPopBuild + sfPopOpen 跑在假 DOM 上,照畫面順序列出看得到的項
{ const mk = (tag) => { const e = { tagName: tag, cls: new Set(), dataset: {}, attrs: {}, hidden: false, children: [], style: {}, id: "",
    get className() { return [...this.cls].join(" "); }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)); },
    get textContent() { return this._t || ""; }, set textContent(v) { this._t = v; this.children = []; },
    classList: null, setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }, removeAttribute(k) { delete this.attrs[k]; },
    append(...n) { this.children.push(...n); }, appendChild(n) { this.children.push(n); return n; }, addEventListener() {}, focus() {}, contains: () => false,
    getBoundingClientRect: () => ({ left: 0, right: 24, top: 0, bottom: 24 }), offsetWidth: 120, offsetHeight: 100 };
    e.classList = { add: (c) => e.cls.add(c), remove: (c) => e.cls.delete(c), toggle: (c, on) => (on ? e.cls.add(c) : e.cls.delete(c)), contains: (c) => e.cls.has(c) };
    return e; };
  const all = (e) => e.children.flatMap((c) => [c, ...all(c)]);
  const match = (e, sel) => { const m = /^([a-z]*)((?:\.[\w-]+)*)((?:\[[\w-]+\])*)$/.exec(sel);
    return (!m[1] || e.tagName === m[1]) && m[2].split(".").filter(Boolean).every((c) => e.cls.has(c)) && (m[3].match(/[\w-]+/g) || []).every((a) => a.slice(5) in e.dataset); };
  const deco = (e) => { e.querySelectorAll = (sel) => all(e).filter((n) => match(n, sel)); e.querySelector = (sel) => e.querySelectorAll(sel)[0] || null; return e; };
  const body = deco(mk("body"));
  const env = { document: { createElement: (t) => deco(mk(t)), body, activeElement: null }, window: { innerWidth: 1280, innerHeight: 800 }, requestAnimationFrame: () => 0, t: (k) => k,
    $: (id) => all(body).find((n) => n.id === id), srnAvailable: () => true, srnLockKey: () => null, hoMenuDir: (cloud) => (cloud ? "down" : "up"),
    sgMoveFill: (box) => { box.textContent = ""; const b = deco(mk("button")); b.cls.add("item"); b.textContent = "sg.moveTo"; box.appendChild(b); return true; } };
  const src = ["SF", "SF_COLORS"].map((k) => lineOf(flags, new RegExp("^const " + k + " = [^\\n]*", "m"))).join("").replace(/^const SF = .*\n/m, "const SF = {};\n")
    + "let sfPop = null; const SF_LOCAL = {}, SF_CLOUD = {};\n" + ["sfFlagId", "sfPopPlace", "sfPopBuild", "sfPopText", "sfPopOpen", "sfPopClose"].map((k) => fnOf(flags, k)).join("\n")
    + "\nreturn { open: sfPopOpen, pop: () => sfPop, SF_LOCAL, SF_CLOUD };";
  const P = new Function(...Object.keys(env), src)(...Object.values(env));
  const shown = (pop) => { const out = []; const walk = (e) => { for (const c of e.children) { if (c.hidden) continue;
      if (c.cls.has("swcell")) out.push("swatch"); else if (c.cls.has("divider")) out.push("—"); else if (c.cls.has("sr-only")) continue; else if (c.tagName === "button") out.push(c.textContent); else walk(c); } };
    walk(pop); return out; };
  const buttons = () => all(P.pop()).filter((b) => b.tagName === "button");
  const local = Object.assign(P.SF_LOCAL, { flags: () => ({ f: 2 }), delLabel: () => "del" });
  const wrap = deco(mk("div")), cs = deco(mk("button")); cs.cls.add("cs-del"); wrap.appendChild(cs);
  P.open(wrap, mk("button"), { name: "f" }, true, local);
  const ctxItems = shown(P.pop()), ctxLabel = P.pop().getAttribute("aria-label");
  P.open(wrap, mk("button"), { name: "f" }, false, local);
  const flagItems = shown(P.pop()), stale = buttons().filter((b) => !b.hidden && !b.cls.has("swcell") && !["side.flagRemove"].includes(b.textContent));
  ok("④ 旗標鈕開的:只有三個色塊、一條線、「移除旗標」", JSON.stringify(flagItems) === JSON.stringify(["swatch", "swatch", "swatch", "—", "side.flagRemove"]), flagItems);
  ok("④ 面板的名字:旗標鈕開的叫「設定旗標」,右鍵開的叫「… 的選項」", P.pop().getAttribute("aria-label") === "side.flagSet" && ctxLabel === "strat.menu", [P.pop().getAttribute("aria-label"), ctxLabel]);
  ok("④ 旗標鈕開的:上次右鍵填的「移到…」清掉了,方向鍵(不看父層 hidden)走不到它們", stale.length === 0, stale.map((b) => b.textContent));
  ok("④ 右鍵照舊:送上雲端、移到資料夾、移到垃圾桶都在", JSON.stringify(ctxItems) === JSON.stringify(["swatch", "swatch", "swatch", "—", "strat.rename", "side.flagRemove", "ho.up.btn", "sg.moveTo", "—", "del"]), ctxItems);
  env.srnAvailable = () => false; local.flags = () => ({});
  const P2 = new Function(...Object.keys(env), src)(...Object.values(env)); Object.assign(P2.SF_LOCAL, local);
  P2.open(wrap, mk("button"), { name: "f" }, false, P2.SF_LOCAL);
  const bare = shown(P2.pop());
  ok("④ 旗標鈕開的、沒旗標:只剩色塊,線一起收", JSON.stringify(bare) === JSON.stringify(["swatch", "swatch", "swatch"]), bare);
  P2.open(wrap, mk("button"), { name: "f" }, true, P2.SF_LOCAL);
  const ctxBare = shown(P2.pop());
  ok("④ 右鍵開的、沒旗標又不能改名:底下還有送上雲端與移到資料夾,第一條線照出", JSON.stringify(ctxBare) === JSON.stringify(["swatch", "swatch", "swatch", "—", "ho.up.btn", "sg.moveTo", "—", "del"]), ctxBare);
  env.hoMenuDir = () => null;
  const P3 = new Function(...Object.keys(env), src)(...Object.values(env)); Object.assign(P3.SF_LOCAL, local);
  P3.open(wrap, mk("button"), { name: "f" }, true, P3.SF_LOCAL);
  const mvOnly = shown(P3.pop());
  ok("④ 右鍵開的、底下只有移到資料夾:第一條線照出", JSON.stringify(mvOnly) === JSON.stringify(["swatch", "swatch", "swatch", "—", "sg.moveTo", "—", "del"]), mvOnly);
  env.hoMenuDir = () => "up"; env.sgMoveFill = (box) => { box.textContent = ""; return false; };
  const P4 = new Function(...Object.keys(env), src)(...Object.values(env)); Object.assign(P4.SF_LOCAL, local);
  P4.open(wrap, mk("button"), { name: "f" }, true, P4.SF_LOCAL);
  const hoOnly = shown(P4.pop());
  ok("④ 右鍵開的、底下只有送上雲端:第一條線照出", JSON.stringify(hoOnly) === JSON.stringify(["swatch", "swatch", "swatch", "—", "ho.up.btn", "—", "del"]), hoOnly); }
ok("④ 右鍵選單 aria-label 用 strat.menu", /t\("strat\.menu", \{ name: x\.displayName \|\| x\.name \}\)/.test(fnOf(flags, "sfPopText")));
// 鍵盤打開右鍵選單:macOS 的 Shift+F10 不發 contextmenu。真的 sfRowActions 掛在假的列上,看開的是不是完整選單
{ const on = {}, calls = [];
  const el = () => ({ dataset: {}, setAttribute() {}, appendChild() {}, addEventListener() {} });
  const wrap = Object.assign(el(), { addEventListener: (t, f) => { on[t] = f; } }), SF = { dragActive: false };
  new Function("SF", "SF_LOCAL", "document", "t", "sfFlagMeta", "stratTip", "sfIcon", "sfPopOpen", fnOf(flags, "sfRowActions") + "\nreturn sfRowActions;")(SF, { flags: () => ({}) }, { createElement: el }, (k) => k, () => {}, () => "", el, (w, fb, x, ctx) => calls.push(ctx))(wrap, el(), { name: "f" });
  const key = (o) => { let p = false; on.keydown(Object.assign({ preventDefault: () => { p = true; } }, o)); return p; };
  const hit = [key({ key: "F10", shiftKey: true }), key({ key: "ContextMenu" })], miss = [key({ key: "F10" }), key({ key: "Enter" })];
  ok("④ 列上 Shift+F10、選單鍵開右鍵那張;別的鍵不管", JSON.stringify([hit, miss, calls]) === JSON.stringify([[true, true], [false, false], [true, true]]), [hit, miss, calls]);
  SF.dragActive = true; key({ key: "ContextMenu" });
  ok("④ 拖拉中不開", calls.length === 2, calls); }
ok("④ 停用 = aria-disabled、按了只念原因不開編輯列;機器不會改名就不出", /rn\.getAttribute\("aria-disabled"\) === "true"\) \{ if \(why\.textContent && typeof srSay === "function"\) srSay\(why\.textContent\); return; \}/.test(build) && /rn\.hidden = !canRn/.test(fnOf(flags, "sfPopOpen")));
// 停用一定講原因(Wei 11-06:回合中別支的〔改名〕也灰,滑過去沒說為什麼):srnLockKey 回哪一句,選單項 title 與 sr-only #sf-rn-why 就寫那一句
{ const K = new Function("busyOn", "RP", "RPC", fnOf(rn, "srnLockKey") + "return srnLockKey;");
  const idle = () => false, busy = () => true, x = { name: "zec" }, other = { name: "btc" };
  const rpRerun = { name: "zec", data: { versions: { rerun: { status: "running" } } } }, rpNone = { name: "zec", data: {} };
  ok("④ srnLockKey:任何回合 → renameLockTurn(別支也鎖:機器 rename_strategy 任何回合都回 TURN_RUNNING)",
    K(busy, rpNone, null)({ env: "local" }, other) === "strat.renameLockTurn" && /raise ValueError\("TURN_RUNNING/.test(read(path.join(ROOT, "runtime", "command_listener.py"))));
  ok("④ srnLockKey:這支背景重跑(jobRunning／開著那支的 rerun)→ renameLockJob;別支、閒著 → null",
    K(idle, rpNone, null)({ env: "local" }, { name: "zec", jobRunning: true }) === "strat.renameLockJob" && K(idle, rpRerun, null)({ env: "local" }, x) === "strat.renameLockJob"
    && K(idle, rpRerun, null)({ env: "local" }, other) === null && K(idle, rpNone, null)({ env: "local" }, x) === null);
  const open = fnOf(flags, "sfPopOpen");
  ok("④ 選單項停用時 title 與 aria-describedby(#sf-rn-why)寫同一句,可用時兩個都拿掉", /const rnWhy = canRn && typeof srnLockKey === "function" \? srnLockKey\(sc, x\) : null;/.test(open)
    && /rn\.title = t\(rnWhy\); rn\.setAttribute\("aria-describedby", "sf-rn-why"\);/.test(open) && /rn\.removeAttribute\("title"\); rn\.removeAttribute\("aria-describedby"\);/.test(open)
    && /\$\("sf-rn-why"\)\.textContent = rnWhy \? t\(rnWhy\) : "";/.test(open) && /why\.id = "sf-rn-why"; why\.className = "sr-only";/.test(build));
  ok("④ 兩句原因兩語都有、zh ≤ 40 字", ["strat.renameLockTurn", "strat.renameLockJob"].every((k) => S.en[k] && S.zh[k] && Array.from(S.zh[k]).length <= 40)); }
ok("④ 改名列開著時擋住清單重建(sgEditing 看 SRN.edit)", /SRN\.edit/.test(lineOf(flags, /^const sgEditing = [^\n]*/m)));
ok("④ 回合結束(srnCommit(true):焦點還在框裡就不收,tests/check_shell_strat_agent_edit.js ⑤)與開資料夾編輯列(一律收)都照失焦收", /srnCommit\(true\)/.test(read(path.join(R, "app.js"))) && /srnCommit\(\)/.test(fnOf(read(path.join(R, "stratgroups.js")), "sgEditOpen")));
ok("④ 輸入法組字中的 Enter／Esc 不算", /e\.isComposing \|\| e\.keyCode === 229\) return/.test(rn));
const html = read(path.join(R, "index.html"));
ok("④ index.html 在 stratgroups.js 之後載入 stratrename.js", html.indexOf('src="stratrename.js"') > html.indexOf('src="stratgroups.js"') && html.indexOf('src="stratgroups.js"') > 0);

// ⑤ 設計稽核(strategy-rename-desktop-audit-2026-11-05)
const daemonSrc = read(path.join(SH, "daemon.js"));
ok("⑤ 主行程等 ack 90 秒 > runtime 給改名的 60 秒(冷啟動第一次也等得到)", daemon.CMD_TIMEOUT_MS.rename_strategy === 90000
  && /_RENAME_TIMEOUT_S = 60\b/.test(read(path.join(ROOT, "runtime", "command_listener.py"))));
{ const ack = new Function(fnOf(rn, "srnAck") + "return srnAck;")();
  ok("⑤ 結果不明(UNKNOWN_RESULT／雲端 unknown／沒回)不算失敗;TIMEOUT 是確定沒執行", ack({ ok: false, error: "UNKNOWN_RESULT" }).unknown && ack({ ok: false, kind: "unknown", error: "x" }).unknown
    && ack(null).unknown && !ack({ ok: false, error: "TIMEOUT" }).unknown && ack({ ok: false, error: "ValueError: DUPLICATE: x" }).code === "DUPLICATE"); }
{ const save = fnOf(rn, "srnSave");
  ok("⑤ 結果不明時先重讀名字(srnLanded),已經是新名字就照成功處理、送埋點", /const landed = a\.unknown && await srnLanded\(/.test(save) && /if \(a\.ok \|\| landed\) \{ await srnDone\(/.test(save)
    && /trackFeature\("strat_rename"\)/.test(fnOf(rn, "srnDone")) && !/if \(changed\)/.test(fnOf(rn, "srnDone")));
  const L2 = new Function("window", "TR_BAGS", "envCloudList", "async " + fnOf(rn, "srnLanded") + "return srnLanded;");
  const landed = L2({ blave: { listStrategies: async () => [{ name: "a", displayName: "新名" }] } }, {}, () => []);
  landed({ env: "local" }, "a", "新名").then((y) => landed({ env: "local" }, "a", "別的").then((n) => ok("⑤ srnLanded 照清單裡顯示的名字判", y === true && n === false))); }
{ const paint = fnOf(rn, "srnPaintErr");
  ok("⑤ 機器回的錯只寫一行字,框不變紅(紅框只給名稱規則)", /const err = ed\.err, bad = !!p && !p\.hint && !p\.machine;/.test(paint) && /machine: true \}/.test(fnOf(rn, "srnSave"))); }
ok("⑤ JOB_RUNNING 講正在重跑,不叫人按 Enter 再試", errKeys.JOB_RUNNING === "strat.renameJob" && S.zh["strat.renameJob"] && !/Enter/.test(S.en["strat.renameJob"]));
ok("⑤ 兩句錯誤字照 recheck 縮成 web 窄側欄也一行放得下", S.zh["strat.renameNoLiteral"] === "在對話裡請 agent 改。" && S.zh["strat.renameJob"] === "正在重跑回測，跑完再改。");
ok("⑤ 背景重跑時停用:本機清單每支帶 jobRunning,srnLockKey 先看它", /if \(x\.jobRunning === true\) return "strat\.renameLockJob";/.test(fnOf(rn, "srnLockKey")) && /renamable, jobRunning \}/.test(main));
const css = read(path.join(R, "app.css"));
ok("⑤ 框貼齊列的 hover 底、框裡的字對齊列字(11 + 1px 框 = 12)、轉圈在框內、框下那行對齊框裡的字",
  /\.srn-edit \{[^}]*padding: 0 0 0 var\(--space-12\);/.test(css) && /\.srn-input \{[^}]*padding: 0 var\(--space-6\) 0 11px;/.test(css)
  && /\.srn-ring \{[^}]*right: var\(--space-6\);/.test(css) && /\.srn-err \{ margin: var\(--space-2\) var\(--space-12\) var\(--space-6\) calc\(var\(--space-12\) \+ var\(--space-12\)\);/.test(css));
ok("⑤ 不收的字放在 --surface-muted 小底塊裡", /\.srn-err \.srn-ch \{[^}]*background: var\(--surface-muted\);/.test(css) && /\.srn-err \.srn-ch \{[^}]*border-radius: var\(--radius-xs\);/.test(css));

{ const done = fnOf(rn, "srnDone");
  ok("⑦ 存好後只在焦點原本在編輯列或 body 時交還那一列(點到別處就不搶;recheck §3)",
    /const ae = document\.activeElement, back = ed\.node\.contains\(ae\) \|\| ae === document\.body/.test(done) && done.indexOf("back =") < done.indexOf("srnEnd(true)") && /if \(b && back\) b\.focus\(\);/.test(done)); }
// ⑥ 改名後留在原位(Wei 11-05):lib 還原 mtime,主行程照 mtime 排、快取 key 帶 ctime 才讀得到新名字
{ const os = require("os"), dir = fs.mkdtempSync(path.join(os.tmpdir(), "srn-order-"));
  for (const [n, t] of [["a", 3], ["b", 2], ["c", 1]]) { fs.mkdirSync(path.join(dir, n)); const f = path.join(dir, n, "strategy.py"); fs.writeFileSync(f, `DISPLAY_NAME = "${n}"\n`); fs.utimesSync(f, t * 1000, t * 1000); }
  const pick = (k) => lineOf(main, new RegExp("^const " + k + " = [^\\n]*", "m"));
  const env = { fs, path, STRAT_DIR: () => dir, stratNames: () => ["a", "b", "c"], stratCache: new Map(), num: (v) => v, stratVersionNow: () => null,
    stratPerf: () => null, stratRerun: () => null, libRenames: () => true, tm: () => ({ track() {} }), stratAnnReturn: () => null };
  const L3 = new Function(...Object.keys(env), pick("stratTouchedAt") + pick("stratOrder") + fnOf(main, "stratMeta") + fnOf(main, "stratLogic") + fnOf(main, "listStrategies") + "return listStrategies;")(...Object.values(env));
  const first = L3().map((x) => x.name).join();
  const f = path.join(dir, "c", "strategy.py"), st = fs.statSync(f);
  fs.writeFileSync(f + ".tmp", 'DISPLAY_NAME = "改過"\n'); fs.renameSync(f + ".tmp", f); fs.utimesSync(f, st.atime, st.mtime);   // = lib.strategy.rename
  const after = L3();
  ok("⑥ 改名(檔換掉、mtime 還原)後順序不變、顯示名換新", first === "a,b,c" && after.map((x) => x.name).join() === "a,b,c" && after[2].displayName === "改過", [first, after.map((x) => x.name + ":" + x.displayName)]);
  fs.rmSync(dir, { recursive: true, force: true }); }

console.log(red ? `\nFAIL: ${red}` : "\nOK");
process.exit(red ? 1 : 0);
