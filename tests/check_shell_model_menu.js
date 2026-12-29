// 模型選單打得開(0.1.8 開發版 P0:點了鈕有反白、面板不出現,所有引擎都一樣)。
// 根因是 mpOpen 裡的區域 `const cur` 遮住外層的 `cur`,第一行就丟 ReferenceError;只比對原文的測試看不出來,所以這支**真的呼叫** mpOpen。
//   1. 引擎是 Blave AI / 不是 Blave AI:呼叫 mpOpen() 不丟例外、面板 hidden === false、鈕的 aria-expanded = true
//   2. Blave AI + 已登入:開選單時重讀餘額(主行程 10 秒內用上一次的答案);沒登入、別的引擎不讀
//   3. 鍵盤開的焦點落在選中那一列,滑鼠開的不動焦點;回合進行中不開;mpPickModel 同一個寫法也跑一次
//   4. mpInit:存著舊世代 id 的人對到同家族在清單上的 id,不退回預設(新型號還藏著、放出來、收回去三種型錄);
//      Claude 線存著舊別名(opus)→ 明確 id、effort 不變;清單不得有別名;手機那一輪(relayTurnArgs)換到同一個
// 跑法:node tests/check_shell_model_menu.js
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const fn = (name) => { const i = src.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 " + name); let d = 0; for (let k = src.indexOf("{", src.indexOf(")", i)); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("切不出 " + name); };

function world(o) {
  const els = {}, focused = [], checks = [];
  const row = { focus() { focused.push("row"); } };
  const $ = (id) => els[id] || (els[id] = { id, hidden: id === "mp-panel", attrs: {}, cls: new Set(), classList: { add: (c) => els[id].cls.add(c), remove: (c) => els[id].cls.delete(c) },
    setAttribute(k, v) { this.attrs[k] = v; }, focus() { focused.push(id); }, querySelector: () => (o.noRow ? null : row), querySelectorAll: () => [] });
  // 外層的 cur / running 等照 app.js 是 let:包在同一層宣告,函式照原文放進來——遮蔽與 TDZ 才會跟真的一樣
  const M = new Function("$", "balLoad", "o", `let cur = o.cur, running = !!o.running, hasToken = !!o.hasToken;
    const MP = { model: "a", kind: "claude", prefs: {}, models: [] }; const mpEffort = () => "high", mpCur = () => ({ efforts: ["high"] }), mpSave = () => {}, mpPaint = () => {}, mpLocked = () => false, t = (k) => k;
    ${fn("mpLockRowPaint")}\n${fn("mpOpen")}\n${fn("mpClose")}\n${fn("mpPickModel")}\n return { mpOpen, mpClose, mpPickModel };`)($, () => checks.push(1), o);
  return { M, $, focused, checks };
}
const open = (o, viaMouse) => { const w = world(o); let err = null; try { w.M.mpOpen(viaMouse); } catch (e) { err = String(e); } return Object.assign(w, { err }); };

for (const cur of ["blave", "claude", "codex", null]) {
  const w = open({ cur, hasToken: true, acctAt: Date.now() }, true);
  ok(`引擎 ${cur}:mpOpen() 不丟例外、面板打開、aria-expanded = true`, w.err === null && w.$("mp-panel").hidden === false && w.$("mp").cls.has("is-open") && w.$("mp-trigger").attrs["aria-expanded"] === "true", w.err);
}
ok("Blave AI + 已登入:開選單時重讀餘額一次", open({ cur: "blave", hasToken: true }, true).checks.length === 1);
ok("沒登入 / 別的引擎:不讀", [{ cur: "blave", hasToken: false }, { cur: "claude", hasToken: true }, { cur: "codex", hasToken: true }].every((o) => open(o, true).checks.length === 0));
ok("鍵盤開的:焦點落在選中那一列;滑鼠開的不動焦點;沒有選中列也不炸", open({ cur: "claude" }, false).focused.join() === "row" && open({ cur: "claude" }, true).focused.length === 0 && open({ cur: "claude", noRow: true }, false).err === null);
{ const w = open({ cur: "blave", running: true, hasToken: true, acctAt: 0 }, true);
  ok("回合進行中:照開(模型開跑才讀,只影響下一輪;busy-lock spec §2.3)", w.err === null && w.$("mp-panel").hidden === false && w.checks.length === 1); }
{ const w = world({ cur: "blave" }); let err = null; try { w.M.mpPickModel("b", false); } catch (e) { err = String(e); }
  ok("mpPickModel() 同樣不丟例外(鍵盤選的焦點跟到選中列)", err === null && w.focused.join() === "row", err); }
{ const w = open({ cur: "claude" }, true); w.M.mpClose(true);
  ok("mpClose():面板收起、焦點回到鈕上", w.$("mp-panel").hidden === true && w.$("mp-trigger").attrs["aria-expanded"] === "false" && w.focused.join() === "mp-trigger"); }
// 4. mpInit:型錄、對照表、successorMap、blaveModels 都用 main.js 原文,不另抄一份
const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
const cut = (a, b) => { const i = mainSrc.indexOf(a), j = mainSrc.indexOf(b, i); if (i < 0 || j < 0) throw new Error("main.js 找不到 " + a); return mainSrc.slice(i, j); };
const mainFn = (name) => { const i = mainSrc.indexOf("function " + name + "("); const at = mainSrc.slice(i - 6, i) === "async " ? i - 6 : i; const j = mainSrc.indexOf("\n}\n", i); return mainSrc.slice(at, j + 2); };
const X = new Function("getJSON", "loadToken", "loadConnection", "loadModelPrefs", `const API_BASE = "x";
  ${cut("const CLAUDE_EFFORTS = ", "\n")}\n${cut("const CLAUDE_MODELS = [", "// Codex 自己維護一份型錄")}\n${cut("const DEEPSEEK_EFFORTS = ", "/* 帳號能不能用 Blave AI")}
  ${cut("let blaveIds = []", "async function blaveModels")}\n${mainFn("blaveModels")}\n${mainFn("modelOptions")}\n${mainFn("relayTurnArgs")}
  return { modelOptions, relayTurnArgs, successorMap, CLAUDE_MODELS, CLAUDE_DEFAULT };`);
let served = [], phone = {};
const MAIN = X(async () => ({ status: 200, body: { data: served } }), () => "t", () => ({ kind: phone.kind }), () => phone.prefs);
const A = (x) => "anthropic/claude-" + x, PRO = "deepseek/deepseek-v4-pro";
const OLD = ["haiku-4-5-20251001", "sonnet-5-5", "opus-5-5", "fable-5-1"], NEW = ["haiku-5-5", "sonnet-5-6", "opus-5-6", "fable-5-2"], ANCIENT = ["sonnet-5", "opus-4-8", "fable-5"];
const cat = (on, legacy) => [...legacy.map((x) => ({ id: A(x), legacy: true })), ...on.map((x) => ({ id: A(x) })), { id: PRO }];
const CATALOGS = { "新型號還藏著": cat(OLD, ANCIENT), "新型號放出來、上一代標 legacy": cat(NEW, [...ANCIENT, ...OLD]) };
async function init(savedModel, efforts, kind, opt) {
  const prefs = { [kind]: { model: savedModel, efforts } };
  const els = {}; const $ = (id) => els[id] || (els[id] = { hidden: false });
  const window = { blave: { modelOptions: async () => opt, loadModelPrefs: async () => prefs } };
  const MP = {};
  await new Function("$", "window", "MP", "isObj", "mpPaint", `const mpFreeSync = () => false;\n async ${fn("mpInit")}\n return mpInit;`)($, window, MP, (v) => !!v && typeof v === "object" && !Array.isArray(v), () => {})(kind);
  return MP;
}
(async () => {
  for (const [name, data] of Object.entries(CATALOGS)) {
    served = data;
    const opt = await MAIN.modelOptions("blave"), listed = opt.models.map((m) => m.id), fam = (id) => /haiku|sonnet|opus|fable/.exec(id)[0];
    ok(name + ":預設是 DeepSeek V4 Pro、legacy 不列、每個都有名字", opt.defaultModel === PRO && listed.length === 5 && opt.models.every((m) => m.name !== m.id), opt.models);
    ok(name + ":Haiku 4.5 沒有思考深度,其他 Claude 都有五級", opt.models.filter((m) => /claude/.test(m.id)).every((m) => m.efforts.length === (/haiku-4-5/.test(m.id) ? 0 : 5)), opt.models);
    for (const x of [...ANCIENT, ...OLD, ...NEW]) {
      const m = await init(A(x), { [A(x)]: "max" }, "blave", opt);
      ok(`${name}:存著 ${x} → 同家族在清單上的那一個、思考深度帶過去,不落到 DeepSeek`, listed.includes(m.model) && m.model !== PRO && fam(m.model) === fam(x) && m.prefs.blave.efforts[m.model] === "max", m.model);
      phone = { kind: "blave", prefs: { blave: { model: A(x), efforts: { [A(x)]: "max" } } } };
      const r = MAIN.relayTurnArgs(); ok(`${name}:手機那一輪換到同一個`, r.model === m.model && r.effort === (/haiku-4-5/.test(m.model) ? undefined : "max"), r);   // Haiku 4.5 沒有深度,存過也不送(同選單)
    }
  }
  const cl = await MAIN.modelOptions("claude");
  ok("Claude 線:清單全是明確 id(沒有別名)、四個都有思考深度、預設 Sonnet 5.6 在清單上", cl.models.length === 4 && cl.models.every((m) => /^claude-[a-z]+-\d+(-\d+)?$/.test(m.id) && m.efforts.length === 5)
    && cl.defaultModel === "claude-sonnet-5-6" && cl.models.some((m) => m.id === cl.defaultModel), cl.models);
  for (const [from, to] of [["opus", "claude-opus-5-6"], ["sonnet", "claude-sonnet-5-6"], ["fable", "claude-fable-5-2"], ["haiku", "claude-haiku-5-5"],
    ["claude-sonnet-5-5", "claude-sonnet-5-6"], ["claude-opus-5-5", "claude-opus-5-6"], ["claude-fable-5-1", "claude-fable-5-2"]]) {
    const m = await init(from, { [from]: "xhigh" }, "claude", cl);
    ok(`Claude 線:存著 ${from} → ${to}、思考深度不變`, m.model === to && m.prefs.claude.efforts[to] === "xhigh", [m.model, m.prefs.claude]);
    phone = { kind: "claude", prefs: { claude: { model: from, efforts: { [from]: "xhigh" } } } };
    const r = MAIN.relayTurnArgs(); ok(`Claude 線:手機那一輪 ${from} 也送 ${to}`, r.model === to && r.effort === "xhigh", r);
  }
  let m = await init("claude-opus-5-6", { "claude-opus-5-6": "low" }, "claude", cl);
  ok("已是清單上的 id → 不動", m.model === "claude-opus-5-6" && m.prefs.claude.efforts["claude-opus-5-6"] === "low", m.model);
  m = await init(A("nobody-1"), {}, "blave", await MAIN.modelOptions("blave"));
  ok("對照表上沒有的 → 退預設", m.model === PRO, m.model);
  ok("對照表繞圈也停得下來", JSON.stringify(MAIN.successorMap({ a: "b", b: "a" }, ["z"])) === "{}");
  const fresh = X(async () => ({ status: 500 }), () => "t", () => ({ kind: "blave" }), () => ({ blave: { model: A("opus-5-5"), efforts: {} } }));
  ok("手機那一輪:型錄還沒回來 → 照存的送", fresh.relayTurnArgs().model === A("opus-5-5"), fresh.relayTurnArgs());
  phone = { kind: "codex", prefs: { codex: { model: "gpt-x", efforts: { "gpt-x": "high" } } } };
  ok("手機那一輪:Codex、沒存過的照舊", JSON.stringify(MAIN.relayTurnArgs()) === '{"model":"gpt-x","effort":"high"}' && (phone = { kind: "claude", prefs: {} }, JSON.stringify(MAIN.relayTurnArgs()) === '{"effort":"high"}'));
  // 沒點過深度:手機那輪送選單上顯示的那一級
  for (const [kind, slot, want] of [["claude", { model: "claude-opus-5-6" }, "high"], ["claude", { model: "claude-sonnet-5-6", efforts: { "claude-sonnet-5-6": "nope" } }, "high"],
    ["blave", { model: A("opus-5-6"), efforts: {} }, "high"], ["blave", undefined, "high"], ["blave", { model: A("haiku-4-5-20251001"), efforts: {} }, undefined], ["apikey", undefined, "high"],
    ["codex", { model: "gpt-x", efforts: {} }, undefined], ["codex", undefined, undefined]]) {
    phone = { kind, prefs: slot ? { [kind]: slot } : {} };
    const w = kind === "blave" ? X(async () => ({ status: 500 }), () => "t", () => ({ kind }), () => phone.prefs) : MAIN;
    ok(`手機那一輪沒存深度:${kind} ${slot ? slot.model : "沒存型號"} → ${want || "不帶"}`, w.relayTurnArgs().effort === want, w.relayTurnArgs());
  }
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
