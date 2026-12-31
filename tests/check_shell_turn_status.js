// 回合狀態列摘要(shell/renderer/app.js actKindOf / actWant / actApply / fmtDur;spec-turn-status-summary ②、行為規則)
//   1. 顯示誰:有工具在跑 → 最晚開始、還在跑的那個;它 done 了換剩下最晚的;silent 不進集合;unknown 不帶受詞
//   2. 沒工具在跑:同一段文字寫了 ≥1.5 秒、1.5 秒內還有字 → 正在寫回覆;否則正在思考;瀏覽器有頁在等 → 等你操作
//   3. 最短停留 1.2 秒:期間只留最新的一個,到時直接換上;同 kind 同受詞不算換
//   4. 舊 runtime(沒有 kind)退路只看工具名、不猜 Bash
//   5. 時長 47s / 4m 57s / 1h 02m;步數字串拿掉;act.* 兩語齊、每個 runtime kind 都有字
//   7. 展開的步驟清單(Wei 0928 第 2b 點):做完的步驟用完成式 step.*(缺 key 退回 act.*、出錯的不換)、正在跑的那一步有自己的秒數、
//      位置記號只在一輪跨兩邊時才畫、思考文字每一輪都先收著、chevron 7px、熱區整列 × 32、記號欄固定 8 寬
//   8. 階段清單:runtime 每個 kind 都在 PHASE_OF / PHASE_NONE 之一(列舉)、phasesFrom 併列 / 讀取步 / 回放無時長、接線與 CSS
//   6. 瀏覽卡:進行中一行(圖示疊只放讀到內容的頁＋已讀 d/n＋「看網頁」,不給展開);搜尋結果頁不進清單;中繼頁不算已讀;沒讀到的排最下面
// 跑法:node tests/check_shell_turn_status.js
const fs = require("fs"), path = require("path"), cp = require("child_process");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "app.js"), "utf8"), css = fs.readFileSync(path.join(R, "app.css"), "utf8");
const brSrc = fs.readFileSync(path.join(R, "browser.js"), "utf8"), brCss = fs.readFileSync(path.join(R, "browser.css"), "utf8");
const strings = fs.readFileSync(path.join(R, "strings.js"), "utf8");
const cut = (s, a, b) => { const i = s.indexOf(a), j = s.indexOf(b, i); if (i < 0 || j < 0) throw new Error("找不到標記:" + a); return s.slice(i, j); };
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };

// ── 狀態機(切原文,DOM / 時鐘 / 計時器都換成假的) ──
const block = cut(src, "const ACT_HOLD_MS", "/* 時長(canon");
const dur = cut(src, "function fmtDur(", "function busyElapsed(");
const env = { now: 0, shown: [], timers: [], need: false };
const STRINGS = { en: {} };
for (const m of cut(strings, "\n  en: {", "\n  zh: {").matchAll(/"((?:act|step)\.[a-z_]+)": "([^"]*)"/g)) STRINGS.en[m[1]] = m[2];
const t = (k, v) => (STRINGS.en[k] || k).replace(/\{(\w+)\}/g, (m, n) => (v && v[n] != null ? v[n] : m));
const M = new Function("t", "STRINGS", "env", `
  const tabBound = (f) => f;   // 對話分頁:單分頁
  const Date = { now: () => env.now };
  const setTimeout = (f, ms) => { env.timers.push({ at: env.now + ms, f }); return env.timers.length; };
  const clearTimeout = () => { env.timers.length = 0; };
  let busy = { el: {} };
  const BR = { tabs: new Map([["p1", { alias: "t2", url: "https://www.theblock.co/post/1" }]]) };
  const brHost = (u) => { try { return new URL(u).hostname; } catch (_) { return ""; } };
  const brReg = (h) => h.replace(/^www\\./, "");
  const brNeedsUser = () => env.need, brNeedWhat = () => env.what;
  function busySet(label, obj, kind) { env.shown.push([label, obj || "", kind]); }
  ${block.replace(/^const ACT = /m, "var ACT = ")}
  ${dur}
  return { ACT, actKindOf, actWant, actToolStart, actToolDone, actApply, actReset, actToolPrep, fmtDur, stepLabel, PHASE_OF, PHASE_NONE, phasesFrom };`)(t, STRINGS, env);
const tick = (ms) => { env.now += ms; const due = env.timers.filter((x) => x.at <= env.now); env.timers = env.timers.filter((x) => x.at > env.now); due.forEach((x) => x.f()); };
const last = () => env.shown[env.shown.length - 1];
M.actReset(); M.actApply(true);
ok("回合一開始:正在思考", last()[0] === "Thinking");
tick(2000); M.actToolStart({ id: "a", kind: "web_read", kind_obj: "investing.com" });
ok("有工具開跑:正在讀＋網域(受詞分開給,mono)", last()[0] === "Reading" && last()[1] === "investing.com" && last()[2] === "web_read");
tick(300); M.actToolStart({ id: "b", kind: "search", kind_obj: "ETH ETF" });
ok("1.2 秒內又來一個:先不換", last()[1] === "investing.com");
tick(1000);
ok("停留時間到:直接換上最新那個(最晚開始、還在跑)", last()[0] === "Searching:" && last()[1] === "ETH ETF");
tick(1500); M.actToolDone({ id: "b" });
ok("它 done 了:換成剩下最晚開始的那個", last()[1] === "investing.com");
tick(1500); M.actToolStart({ id: "c", kind: "silent" });
ok("silent 工具不改字", last()[1] === "investing.com");
tick(1500); M.actToolStart({ id: "z", kind: "brand_new_kind", kind_obj: "leak" });
ok("外殼不認得的 kind:正在處理、不帶受詞", last()[0] === "Working" && last()[1] === "");
M.actToolDone({ id: "z" });
tick(1500); M.actToolStart({ id: "d", kind: "unknown", kind_obj: "should-not-show" }); tick(1300);
ok("認不出的工具:正在處理、不帶受詞", last()[0] === "Working" && last()[1] === "");
tick(1500); M.actToolDone({ id: "d" }); M.actToolDone({ id: "a" }); tick(1300);
ok("沒工具在跑、沒在寫字:正在思考", last()[0] === "Thinking");
const W = (st, now, need) => M.actWant(Object.assign({ running: new Map(), textStart: 0, lastDelta: 0 }, st), now, need);
ok("同一段字寫了 ≥1.5 秒、還在寫:正在寫回覆", W({ textStart: 1000, lastDelta: 2400 }, 2600).kind === "reply");
ok("…才寫 1 秒(旁白通常接著就是工具):還是正在思考", W({ textStart: 1000, lastDelta: 1900 }, 2000).kind === "thinking");
ok("…停筆超過 1.5 秒:回到正在思考", W({ textStart: 1000, lastDelta: 2000 }, 3600).kind === "thinking");
ok("tool_prep 帶 kind(runtime 邊生參數邊分類):組報告的 heredoc → 正在組報告;還沒命中 → 正在寫程式",
  W({ prep: { tool: "Bash", kind: "report" } }, 0).kind === "report" && W({ prep: { tool: "Bash", kind: "code_prep" } }, 0).kind === "code_prep");
ok("舊 runtime 的 tool_prep 沒有 kind:寫檔 → 正在寫程式;其他工具維持前一個字", W({ prep: { tool: "Write" } }, 0).kind === "code_prep"
  && W({ prep: { tool: "Bash" }, lastWant: { kind: "web_read", obj: "x.com" } }, 0).obj === "x.com");
ok("接線:tool_prep chunk 整個交給狀態機;tool 開跑時清掉 prep", /c\.type === "tool_prep"\) \{\n\s*actToolPrep\(c\);/.test(src) && /ACT\.prep = null;\n\s*if \(k\.kind === "silent"\) return;/.test(src));
ok("瀏覽器有頁在等用戶:等你操作(蓋過一切)", W({ running: new Map([["a", { kind: "web_read", obj: "x", seq: 1 }]]) }, 0, true).kind === "need_user");
{ const say = (need) => { env.need = !!need; env.what = need === true ? "" : need || ""; M.actApply(true); return last().slice(0, 2).join("|"); }, got = ["submit", "action", true, ""].map(say);
  ok("要按送出／要按一下:寫是哪一種,不帶受詞;其他的照舊", got.join() === "Waiting for you to submit|,Waiting for your click|,Waiting for you|,Thinking|", got); env.need = false; }
M.actReset(); M.actApply(true); tick(1500);
M.actToolStart({ id: "e", kind: "web_read", kind_tab: "t2" });
ok("kind_tab:用分頁 alias 查到網域當受詞", last()[1] === "theblock.co");
tick(1500); M.actToolStart({ id: "f", kind: "web_read_many", kind_obj: "3" });
ok("讀多頁:數字在 label 裡,不再重複當受詞", last()[0] === "Reading {n} pages".replace("{n}", "3") && last()[1] === "");
ok("只讀一頁:英文用單數,做完的步驟也是", M.stepLabel({ kind: "web_read_many", kind_obj: "1" }).verb === "Reading 1 page" && M.stepLabel({ kind: "web_read_many", kind_obj: "1" }, true).verb === "Read 1 page" && M.stepLabel({ kind: "web_read_many", kind_obj: "1" }, true).obj === "");
// 退路
const K = (c) => { const r = M.actKindOf(c); return r.kind + "|" + (r.obj || ""); };
ok("舊 runtime 退路:只看工具名,Bash 一律「正在處理」",
  K({ tool: "Read", summary: "references/reports.md" }) === "docs|" && K({ tool: "Read", summary: "tmp/a.json" }) === "file_read|a.json"
  && K({ tool: "Edit" }) === "file_write|" && K({ tool: "Grep" }) === "files|" && K({ tool: "WebSearch", summary: "x" }) === "search|"
  && K({ tool: "mcp__blave_browser__browser_read" }) === "web_read|" && K({ tool: "Task" }) === "delegate|" && K({ tool: "TodoWrite" }) === "silent|"
  && K({ tool: "Bash", summary: "lib/runner.py strategies/a/strategy.py" }) === "unknown|");
// 展開的步驟清單(#88):跟狀態列同一套字,工具名不上畫面
const SL = (c) => M.stepLabel(c);
const TOOLS = ["ToolSearch", "mcp__blave_browser__browser_search", "mcp__blave_browser__browser_open_many", "mcp__blave_browser__browser_wait",
  "mcp__blave__get_ssh_access", "mcp__someone_else__thing", "Bash", "Read", "ToolFromTheFuture"];
const rows = [].concat(...TOOLS.map((tool) => [SL({ tool, kind: "brand_new_kind", kind_obj: "leak" }), SL({ tool, kind: "unknown" }), SL({ tool, summary: "x" })])).filter(Boolean);
ok("步驟清單:任何工具、任何 kind 都不露工具名(沒有 mcp__、沒有底線代號)", rows.length > 20 && rows.every((r) => !/mcp__|_|ToolSearch|ToolFromTheFuture/.test(r.verb)) && rows.every((r) => STRINGS.en["act.unknown"] === r.verb || Object.values(STRINGS.en).includes(r.verb)), rows);
ok("步驟清單:kind 對得到 → 狀態列那個字＋runtime 的 summary", SL({ tool: "mcp__blave_browser__browser_search", kind: "search", kind_obj: "q", summary: "ETH staking" }).verb === "Searching:"
  && SL({ tool: "mcp__blave_browser__browser_search", kind: "search", summary: "ETH staking" }).obj === "ETH staking"
  && SL({ tool: "Bash", kind: "backtest", kind_obj: "btc_sma", summary: "" }).obj === "btc_sma");
ok("步驟清單:對不到 → 中性的「正在處理」、不帶 kind 的受詞;silent(ToolSearch)不列", SL({ tool: "mcp__x__y", kind: "brand_new_kind", kind_obj: "leak" }).verb === "Working"
  && SL({ tool: "mcp__x__y", kind: "brand_new_kind", kind_obj: "leak" }).obj === "" && SL({ tool: "ToolSearch", kind: "silent" }) === null && SL({ tool: "ToolSearch" }) === null);
ok("步驟清單:重開畫回的收據只有工具名,照名稱分類", SL({ tool: "mcp__blave_browser__browser_read", summary: "" }).verb === "Reading" && SL({ tool: "Bash", summary: "lib/runner.py" }).verb === "Working"
  && SL({ tool: "Bash", summary: "lib/runner.py" }).obj === "lib/runner.py");
ok("接線:子列(當下動作、最後幾步;即時與重開畫回共用 subRow)走 stepLabel,不再畫 c.tool / st.tool", /v\.textContent = lab\.verb;/.test(cut(src, "function subRow(", "/* 出錯／中斷的回合要列哪幾步"))
  && /subRow\(b\.sub\.children\[0\], rec\.c, stepLabel\(rec\.c\)\);/.test(src) && /subRow\(document\.createElement\("li"\), r\.c, stepLabel\(r\.c, true, !!r\.error\)/.test(src)
  && !/textContent = c\.tool/.test(src) && !/textContent = st\.tool/.test(src));
// 做完的步驟用完成式;正在跑的照舊
ok("步驟清單:做完的步驟換完成式(step.*),正在跑的照舊(act.*);讀多頁的數字照樣在字裡、受詞不變", SL({ kind: "web_read", summary: "coindesk.com" }).verb === "Reading"
  && M.stepLabel({ kind: "web_read", summary: "coindesk.com" }, true).verb === "Read" && M.stepLabel({ kind: "web_read", summary: "coindesk.com" }, true).obj === "coindesk.com"
  && M.stepLabel({ kind: "web_read_many", kind_obj: "3" }, true).verb === "Read 3 pages" && M.stepLabel({ tool: "Bash", kind: "brand_new_kind" }, true).verb === STRINGS.en["step.unknown"]
  && M.stepLabel({ tool: "ToolSearch" }, true) === null);
{ const keep = STRINGS.en["step.backtest"]; delete STRINGS.en["step.backtest"];
  ok("步驟清單:沒有 step.<kind> 的 kind 退回 act.*(不吐 key)", M.stepLabel({ kind: "backtest" }, true).verb === "Backtesting"); STRINGS.en["step.backtest"] = keep; }
ok("時長格式", M.fmtDur(47) === "47s" && M.fmtDur(297) === "4m 57s" && M.fmtDur(60) === "1m 00s" && M.fmtDur(3720) === "1h 02m" && M.fmtDur(-3) === "0s");

// ── 字串 ──
const py = `import sys, types, os, tempfile, json, re
sys.path.insert(0, ${JSON.stringify(path.join(__dirname, "..", "runtime"))})
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(tempfile.mkdtemp(), "s.db"))
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn
src = open(agent_turn.__file__, encoding="utf-8").read()
print(json.dumps(sorted(set(re.findall(r'return "([a-z_]+)"', src[src.index("def _bash_kind("):src.index("def _tool_kind(") + 6000])) | {k for k, _ in agent_turn._KIND_SCAN})))`;
const kinds = JSON.parse(cp.execFileSync("python3", ["-c", py], { encoding: "utf8" }));
const zh = cut(strings, "\n  zh: {", "\n};");
const need = kinds.filter((k) => k !== "silent").concat(["thinking", "reply", "code_prep", "need_user", "need_user_submit", "need_user_action"]);
const missing = need.filter((k) => !STRINGS.en["act." + k] || !zh.includes(`"act.${k}":`));
ok("每個 runtime 會送的 kind(加 thinking／reply／code_prep／need_user)兩語都有 act.* 字", kinds.length > 20 && !missing.length, missing);
{ const stepKinds = [...new Set(kinds.concat(Object.keys(STRINGS.en).filter((k) => k.indexOf("act.") === 0).map((k) => k.slice(4))))].filter((k) => !["silent", "thinking", "reply", "code_prep", "need_user", "need_user_submit", "need_user_action"].includes(k));
  const gone = stepKinds.filter((k) => !STRINGS.en["step." + k] || !zh.includes(`"step.${k}":`));
  const zhOf = (k) => (zh.match(new RegExp('"' + k.replace(".", "\\.") + '": "([^"]*)"')) || [])[1] || "";
  ok("每個會列成步驟的 kind 兩語都有 step.* 字;中文的完成式不帶「正在」", stepKinds.length >= 25 && !gone.length && stepKinds.every((k) => zhOf("step." + k) && zhOf("step." + k).indexOf("正在") < 0), gone); }
ok("步數字串拿掉(「執行中 · 第 N 步」)、不再用 turn.running", !/turn\.running/.test(strings) && !/turn\.running/.test(src));
ok("讀屏:受詞與秒數 aria-hidden;label 只在字變了才寫", /obj\.className = "think-obj"; obj\.hidden = true; obj\.setAttribute\("aria-hidden", "true"\);/.test(src)
  && /if \(busy\.verb\.textContent !== label\) busy\.verb\.textContent = label;/.test(src));
ok("版面:摘要 inline-flex、受詞可截、字級 12", /\.think-sum \{ display: inline-flex; align-items: baseline; gap: 6px; min-width: 0; \}/.test(css)
  && /\.think-obj \{ min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px;/.test(css) && /\.think-verb \{ flex: none; font-size: 12px;/.test(css));

// ── 展開的步驟清單與狀態列的樣子(Wei 0928 第 2b 點)──
{ const stepSrc = cut(src, "function busyStep(", "/* 當下動作(spec-turn-phases-one-layer"), doneSrc = cut(src, "function busyStepDone(", "/* 當下動作(spec-turn-phases-one-layer");
  ok("逐步清單拿掉(spec-turn-phases-one-layer §4):不再建 .think-steps、沒有逐步秒數與自動捲動;步驟留在記憶體(recs / stepRows)", !/think-steps|stepsEl|busyStepTick|scrollTop = ul\.scrollHeight/.test(src)
    && /busy\.recs\.push\(rec\);/.test(stepSrc) && /if \(c\.id\) busy\.stepRows\[c\.id\] = rec;/.test(stepSrc) && /phasesSync\(busy\); actApply\(\); \}\), 1000\);/.test(src));
  ok("做完只補那一步的耗時 / 錯誤態;出錯的那一步在最後幾步裡換成失敗的說法(#165:不留「正在抓資料」;也不用完成式——英文過去式配失敗的步驟會被讀成做成了)", /rec\.error = !!c\.error;\s*rec\.ms = Number\(c\.ms\) \|\| 0;/.test(doneSrc)
    && /stepLabel\(r\.c, true, !!r\.error\)/.test(cut(src, "function faultPaint(", "/* 受詞截頭保尾")));
  const ZH_ALL = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")().zh;
  { const f = M.stepLabel({ kind: "data", summary: "fetch_kline BTCUSDT" }, true, true), o = M.stepLabel({ kind: "order" }, true, true), ZH = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")().zh, zh = (k, v) => ZH[k].replace(/\{(\w+)\}/g, (m, n) => v[n]);
    ok("失敗的步驟:英文「Failed: fetching data」(接進行式,不是 Fetched / Placed),受詞照留;中文「沒成功：抓資料」(沒有「正在」)", f.verb === "Failed: fetching data" && f.obj === "fetch_kline BTCUSDT" && o.verb === "Failed: running an order command"
      && zh("step.fail", { did: ZH["step.data"], doing: ZH["act.data"] }) === "沒成功：抓資料" && !/正在/.test(zh("step.fail", { did: ZH["step.data"], doing: "x" })), [f, o]); }
  { const all = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
    const kindsOf = Object.keys(all.en).filter((k) => k.indexOf("act.") === 0).map((k) => k.slice(4)), fill = (tpl, v) => tpl.replace(/\{(\w+)\}/g, (m, n) => v[n]);
    const bare = (s) => s.replace(/\s*[:：]\s*$/, ""), twice = /[:：]\s*\S*\s*[:：]/;
    const s = M.stepLabel({ kind: "search", summary: "BTC funding rate" }, true, true);
    ok("失敗的步驟不會兩個冒號連在一起:帶冒號的動詞(搜尋：/ Searching:)填進模板前拿掉結尾的冒號,受詞照留;沒失敗的照舊帶冒號",
      s.verb === "Failed: searching" && s.obj === "BTC funding rate" && M.stepLabel({ kind: "search", summary: "x" }, true).verb === "Searched:" && M.stepLabel({ kind: "search", summary: "x" }).verb === "Searching:"
      && fill(all.zh["step.fail"], { did: bare(all.zh["step.search"]), doing: "" }) === "沒成功：搜尋", s);
    const bad = kindsOf.filter((k) => k !== "web_read_many" && (twice.test(M.stepLabel({ kind: k }, true, true).verb) || twice.test(fill(all.zh["step.fail"], { did: bare(all.zh["step." + k] || all.zh["act." + k]), doing: "" }))));
    ok("列舉每一種 kind:失敗的那一句兩語都只有模板自己那一個冒號(通用做法,不特判 search)", kindsOf.length > 20 && !bad.length && /bare = \(s\) => s\.replace\(\/\\s\*\[:：\]\\s\*\$\/, ""\)/.test(src), bad); }
  // 這一種涵蓋下單、撤單、TWAP、平倉、改槓桿、對帳:「下單 / Placed an order」會把撤單講成下了單,而且指令跑完不等於成交(設計師定稿)
  ok("下單那一種的字:「執行下單指令」/ Ran an order command(進行式成對),不寫「下單 / Placed an order」", M.stepLabel({ kind: "order" }, true).verb === "Ran an order command" && M.stepLabel({ kind: "order" }).verb === "Running an order command"
    && ZH_ALL["step.order"] === "執行下單指令" && ZH_ALL["act.order"] === "正在執行下單指令");
  ok("#166 查說明文件 / 找檔案(agent 讀自己的文件與原始碼):受詞是指令內容,不上畫面——步驟清單與狀態列都只留動詞", M.stepLabel({ kind: "docs", summary: "def fetch_funding_rate" }, true).obj === "" && M.stepLabel({ kind: "docs", summary: "def fetch_funding_rate" }, true).verb === "Checked the docs"
    && M.stepLabel({ kind: "files", summary: "grep references/lib.md" }).obj === "" && M.stepLabel({ tool: "Grep", summary: "fetch_funding" }).obj === "" && M.stepLabel({ tool: "Read", summary: "references/lib.md" }).obj === ""
    && M.stepLabel({ kind: "file_read", summary: "strategy.py" }).obj === "strategy.py" && /busySet\(actLabel\(w\), STEP_NO_OBJ\.includes\(w\.kind\) \? "" : w\.obj, w\.kind\);/.test(src));
  ok("重開畫回的收據:步驟都是做完的 → 完成式(最後幾步走 faultPaint 的 stepLabel(…, true, …))", /if \(!stepLabel\(c, true\)\) return;/.test(cut(src, "function receiptFold(", "function addHistoryAi("))
    && /stepLabel\(r\.c, true, !!r\.error\)/.test(cut(src, "function faultPaint(", "/* 受詞截頭保尾")));
  ok("位置記號只在這一輪兩邊都做過事時才畫:即時與重開畫回都算,靠 .has-both 開關;逐步清單拿掉後掛在子列上", /busy\.sides\.add\(stepWhere\(c\)\); busy\.el\.classList\.toggle\("has-both", busy\.sides\.size > 1\);/.test(stepSrc)
    && /sides\.add\(stepWhere\(\{ tool: st\.tool \}\)\);/.test(src) && /el\.classList\.toggle\("has-both", sides\.size > 1\);/.test(src)
    && /li\.append\(whereTag\(stepWhere\(c\)\), v\);/.test(src)
    && css.includes(".think-sub-row .wtag { flex: none; display: none; }") && css.includes(".think-indicator.has-both .think-sub-row .wtag { display: inline-flex; }"));
  ok("思考文字每一輪都先收著:第一段字來就掛「顯示思考內容」,一輪只掛一次;出錯回合照舊自己攤開收據", /busyHasFold\(\); busyHoldReason\(busy\);/.test(src)
    && /function busyHoldReason\(b\) \{\n  if \(b\.held \|\| !b\.reason\.textContent\.trim\(\)\) return;\n  b\.held = true; b\.el\.classList\.add\("reason-held"\);/.test(src)
    && /function busyOpenReceipts\(b\) \{\n  b\.el\.classList\.add\("is-open"\); b\.head\.setAttribute\("aria-expanded", "true"\);\n  busyHoldReason\(b\);\n\}/.test(src));
  ok("chevron 是 .cv7(7px 盒、1.6px),即時與重開畫回同一顆;還沒有步驟時隱藏", (src.match(/className = "think-chev cv7"/g) || []).length === 2 && css.includes(".think-chev { color: var(--ink-3); visibility: hidden; }")
    && css.includes(".think-head.has-reason .think-chev { visibility: visible; }") && !/\.think-chev \{[^}]*width: 5px/.test(css));
  ok("熱區:整列寬 × 44(上下各擴 9;錨在 .think-indicator),沒東西可展開就沒有;hover 字與 chevron 提亮到 --ink", /\.think-indicator \{\n  position: relative;/.test(css)
    && css.includes('.think-head.has-reason::before { content: ""; position: absolute; left: calc(-1 * var(--space-8)); right: calc(-1 * var(--space-8)); top: -9px; height: 44px; }')
    && css.includes(".think-head.has-reason:hover .think-verb, .think-head.has-reason:hover .think-chev { color: var(--ink); }") && !/\.think-head \{[^}]*position:/.test(css));
  ok("記號欄固定 8 寬:進行中那一階段記號 4＋右邊補 4;那一列用主墨", css.includes(".think-phase.is-run .think-step-mark { width: 4px; margin-right: var(--space-4); background: var(--ink); }")
    && css.includes(".think-phase.is-run .think-phase-verb, .think-phase.is-run .think-phase-time { color: var(--ink); }")); }

// ── 瀏覽卡 ──
ok("卡頭不放狀態字:進行中的卡走 brLine(圖示疊＋已讀 d/n),不走 brStat", /\n  h\.append\(brLine\(b\)\);/.test(brSrc) && !/br\.browsing|br\.compiling/.test(cut(brSrc, "function brLine(", "function brOrder(")));
ok("疊圖只放真的讀到內容的頁(讀過、不是搜尋頁、不是中繼頁)", /const brIsRead = \(x\) => !!x && x\.readEver && !x\.search && !x\.relay;/.test(brSrc)
  && /\.filter\(brIsRead\)\.slice\(0, 4\)/.test(brSrc) && /read\.slice\(0, 4\)/.test(brSrc));
ok("搜尋結果頁開頁當下就認(Google / DDG 的網址),不先閃一格 0/1", /if \(BR_SERP\.test\(String\(ev\.url \|\| ""\)\)\) \{[^\n]*x\.search = true;[^\n]*return; \}/.test(brSrc));
ok("搜尋結果頁從清單拿掉", /case "search": if \(x\) \{[\s\S]{0,300}b\.ids\.splice\(i, 1\)/.test(brSrc));
ok("中繼頁:page_done 帶 relay 就不算讀過,訊息槽寫原因", /if \(ev\.relay\) x\.relay = true; if \(ev\.read && !ev\.relay\) x\.readEver = true;/.test(brSrc) && /if \(x\.relay\) return t\("br\.relay"\);/.test(brSrc));
ok("進行中只露出要你操作的頁;讀不了的排最下面、有細線與小標(第七批:小標改「讀不了」,未讀另有標記——check_shell_browser_unread.js)", /\.bblk:not\(\.sum\) \.wall > \.pt:not\(\[data-ph="wait"\]\)/.test(brCss) && /\.bsep \{ grid-column: 1 \/ -1;/.test(brCss)
  && /const want = ok\.concat\(sep \? \[sep\] : \[\], ng\);/.test(brSrc) && /sep = brEl\("div", "bsep", t\("br\.cantRead"\)\);/.test(brSrc));
ok("聊天列不掛「由你按」(只留中欄)", !/brEl\("span", "tag-you"/.test(cut(brSrc, "function brStatusNode(", "function brPh(")));
// 重開對話的順序:舊紀錄的區塊時間是回合開始(早於逐字稿那句用戶訊息幾秒)→ 挪到那句後面
const fix = new Function(cut(src, "function histFixOrder(", "async function csOpen(") + "; return histFixOrder;")();
const seq = [{ ts: 100, br: { kind: "block" } }, { ts: 102, turn: { role: "user" } }, { ts: 140, turn: { role: "assistant" } },
  { ts: 200, turn: { role: "user" } }, { ts: 205, br: { kind: "block" } }, { ts: 230, turn: { role: "assistant" } }].reduce(fix, []);
ok("重開對話:瀏覽區塊不排在同一輪的用戶訊息上面(舊紀錄);新紀錄本來就對的不動",
  seq.map((x) => x.br ? "B" : x.turn.role[0]).join("") === "uBauBa", seq.map((x) => x.br ? "B" : x.turn.role[0]).join(""));
ok("新紀錄的區塊時間 = agent 第一次用瀏覽器(不是回合開始)", /ts: \(c\.usedAt \|\| c\.turnKey\) \/ 1000/.test(fs.readFileSync(path.join(R, "..", "browser", "index.js"), "utf8")));
const head = cut(brSrc, "function brPaintHead(b) {", "/* 回合狀態列(app.js actApply)問");
ok("卡頭一列一個控件:中欄沒有這一輪的頁 →「看網頁」,已在中欄就不放(收回靠中欄 ✕);沒有「全部展開」",
  /if \(!mine && b\.ids\.length\) \{[^\n]*t\("br\.openPanel"\)/.test(head) && !/closePanel/.test(brSrc) && !/expandAll|br\.expand"/.test(brSrc + strings));
// 進行中不給展開(Wei 0928 第 2a 點 A 案):卡頭沒有 chevron、點卡頭沒有反應、沒有開合狀態;回合結束的摘要列才有,而且跟狀態列同一顆
ok("進行中的卡沒有開合:不放 chevron、卡頭不掛 click、沒有 b.open / is-open;br.listShow / br.listHide 兩語都刪了",
  !/br-toggle|brToggleList|b\.open\b|is-open|addEventListener\("click", \(\) =>/.test(head) && !/br-toggle|brToggleList|b\.open\b/.test(brSrc) && !/br-toggle|\.bblk\.is-open|cursor: pointer/.test(cut(brCss, "/* 進行中是一行", "/* 一輪結束"))
  && !/br\.list(Show|Hide)/.test(strings + brSrc));
ok("摘要列的 chevron 是 CSS 那一顆(.cv7:7px 盒、1.6px),不是 14px 圖示;整列(40 高)都是熱區", /const chev = brEl\("span", "cv7"\); chev\.setAttribute\("aria-hidden", "true"\);/.test(cut(brSrc, "function brPaintSum(", "function brObserve("))
  && !/brIcon\("chev"\)|chev: '<svg/.test(brSrc) && /\.cv7 \{\s*flex: none; display: inline-block; width: 7px; height: 7px;\s*border-right: 1\.6px solid currentColor; border-bottom: 1\.6px solid currentColor;/.test(css)
  && /\.bblk\.sum summary \.cv7 \{ margin-left: auto;/.test(brCss) && /\.bblk\.sum summary \{[^}]*min-height: 40px/.test(brCss));
ok("重開 app 畫回的歷史走同一條:brRestore → brFinish → 摘要列(沒有另一套畫法)", /brTakeSources\(b, r\.tabs, srcs\);\n\s*chatEl\(\)\.appendChild\(b\.el\);\n\s*brFinish\(b\);/.test(brSrc)
  && /b\.el\.replaceWith\(d\); b\.el = d; b\.sum = s; brPaintHead\(b\);/.test(cut(brSrc, "function brFinish(", "function brPaintSum(")));
// 「看網頁」(Wei 0928 第 1 點 A 案):安靜鈕——圖示＋字、無底線;視覺高 28、熱區 32(上下各外擴 2),卡高不變
{ const rule = (brCss.match(/\.br-open \{[^}]*\}/) || [""])[0];
  ok("「看網頁」是安靜鈕:瀏覽器視窗圖示＋字(字串不變)、無底線、視覺 28／熱區 32、hover 填色", /brEl\("button", "br-open"\);[^\n]*all\.append\(brIcon\("win"\), t\("br\.openPanel"\)\)/.test(head)
    && /win: '<svg class="ic"/.test(brSrc) && /height: 28px/.test(rule) && /font-size: 12px/.test(rule) && /gap: var\(--space-6\)/.test(rule) && !/text-decoration|border:/.test(rule)
    && brCss.includes('.br-open::before { content: ""; position: absolute; inset: -2px 0; }') && brCss.includes(".br-open:hover { background: var(--surface-muted); color: var(--ink); }")
    && !/btn-quiet/.test(head)); }
// 中欄即時頁(設計稽核 A2):背景分頁固定 1280×800 排版,中欄大小只在顯示時套;擷取 / 顯示後清掉 viewport 覆寫
const bIdx = fs.readFileSync(path.join(R, "..", "browser", "index.js"), "utf8");
ok("中欄即時頁:背景分頁固定 1280×800、bounds() 不再改 parkSize;擷取與 setBounds 之後清 viewport 覆寫;容器底色 surface-muted",
  /const parkSize = \{ width: 1280, height: 800 \};/.test(bIdx) && !/parkSize = \{ width: Math\.round/.test(bIdx)
  && /Emulation\.clearDeviceMetricsOverride/.test(bIdx) && /v\.view\.setBounds\(nb\); unEmulate\(v\);/.test(bIdx)
  && /\.bv-page \{[^}]*background: var\(--surface-muted\)/.test(brCss));
// 擷取成功、逾時、拋錯三種情況都要清掉 viewport 覆寫(複審 P2-6):把真的 captureSnapshotImage 切出來跑
{
  const fnCut = (name) => { const a = bIdx.indexOf("  async function " + name + "(") >= 0 ? bIdx.indexOf("  async function " + name + "(") : bIdx.indexOf("  function " + name + "("); return bIdx.slice(a, bIdx.indexOf("\n  }\n", a) + 4); };
  const mk = (behave) => { const sent = []; return { sent, v: { wc: { debugger: { sendCommand: (m) => { sent.push(m); if (m === "Page.captureScreenshot") return behave(sent.filter((x) => x === m).length); if (m === "Page.getLayoutMetrics") return Promise.resolve({ cssContentSize: { width: 1280, height: 3000 } }); return Promise.resolve({}); } } } } }; };
  const run = new Function("within", fnCut("unEmulate") + fnCut("fullClip") + fnCut("captureSnapshotImage") + "; return captureSnapshotImage;")((p) => p);
  const cases = { ok: () => Promise.resolve({ data: "AA==" }), throws: (n) => n === 1 ? Promise.reject(new Error("timeout")) : Promise.resolve({ data: "AA==" }), bothFail: () => Promise.reject(new Error("x")) };
  Promise.all(Object.entries(cases).map(async ([k, f]) => { const m = mk(f); await run(m.v, true); return [k, m.sent.includes("Emulation.clearDeviceMetricsOverride")]; })).then(async (rs) => {
    ok("整頁擷取成功 / 逾時 / 兩種都失敗:都清掉 viewport 覆寫", rs.every(([, c]) => c), rs);
    // 操作中的視口版(!full,防閃爍那批):從頭到尾不碰 viewport——沒有 beyond-viewport、也沒東西要清
    const m2 = mk(() => Promise.resolve({ data: "AA==" })); await run(m2.v);
    ok("視口版擷取不動 viewport(無 getLayoutMetrics、無 clearDeviceMetricsOverride)", m2.sent.join() === "Page.captureScreenshot", m2.sent);
    // ── 8. 階段清單(canon › 回合狀態列 9;spec-design-uplift-2026-10-08 F5)──
{
  const PO = M.PHASE_OF, PN = M.PHASE_NONE, pf = M.phasesFrom, ALL = new Function(strings + "; return STRINGS;")();
  // 列舉:runtime 會送的每個 kind(分類器的 return + backtest / live_tick 由 mode 決定)+ 外殼自己會生的 thinking / reply / code_prep,
  // 每個都在兩表之一、只在一邊;表裡沒有 runtime 送不出來的 kind。need_user 不是工具步驟(瀏覽器等人,actWant 才生),不進表
  const allKinds = [...new Set(kinds.concat(["backtest", "live_tick", "thinking", "reply", "code_prep"]))];
  const both = allKinds.filter((k) => PO[k] && PN.has(k)), neither = allKinds.filter((k) => !PO[k] && !PN.has(k));
  const extra = Object.keys(PO).concat([...PN]).filter((k) => !allKinds.includes(k));
  ok("階段表列舉:每個 kind 都在 PHASE_OF 或 PHASE_NONE、只在一邊;表裡沒有 runtime 送不出來的 kind(拿掉任一個就紅)", allKinds.length > 25 && !both.length && !neither.length && !extra.length, { both, neither, extra });
  ok("live_tick 是自己的階段「跑策略」(run),不併進 backtest", PO.live_tick === "run" && PO.backtest === "backtest" && !PN.has("live_tick"));
  const phases = [...new Set(Object.values(PO))];
  ok("每個階段兩語都有 phase.* 字(含 run);中文是完成式、不帶「正在」", phases.length >= 9 && phases.every((p) => ALL.en["phase." + p] && ALL.zh["phase." + p] && ALL.zh["phase." + p].indexOf("正在") < 0) && ALL.zh["phase.run"] === "跑策略", phases.filter((p) => !ALL.en["phase." + p] || !ALL.zh["phase." + p]));
  const S = (kind, start, obj) => ({ kind, obj: obj || "", start });
  const r1 = pf([S("docs", 0), S("file_read", 500), S("data", 1000, "BTCUSDT"), S("file_read", 1500), S("data", 2000, "ETHUSDT"), S("strategy_write", 3000, "btc_ma"), S("backtest", 4000, "btc_ma"), S("live_tick", 5000, "btc_ma")], 9000);
  ok("併列:開頭的讀取步不開列;同階段併成一列、受詞取最後非空;讀取步的時間算進當下階段(end = 下一階段第一步的 start);最後一列 end = 收起時間",
    r1.map((r) => r.phase).join() === "data,write,backtest,run" && r1[0].obj === "ETHUSDT" && r1[0].start === 1000 && r1[0].end === 3000 && r1[2].end === 5000 && r1[3].end === 9000, r1);
  ok("web_read_many 的數字不當受詞、也不蓋掉前一個受詞", (() => { const r = pf([S("web_read", 0, "coindesk.com"), S("web_read_many", 10, "3")], null); return r.length === 1 && r[0].obj === "coindesk.com" && r[0].kind === "web_read"; })());
  ok("短回合(只讀檔)零列;只有一種階段一列(phasesSync 一列就畫);回合還在跑最後一列 end = null", pf([S("docs", 0), S("file_read", 1)], 5).length === 0 && pf([S("data", 0), S("data", 1)], null).length === 1 && pf([S("data", 0), S("backtest", 1)], null)[1].end === null);
  ok("重開畫回(start 全 null):列照出、start / end 都 null → 不畫時長、不推算", (() => { const r = pf([S("data", null), S("backtest", null)], null); return r.length === 2 && r.every((x) => x.start === null && x.end === null); })());
  const startSrc = cut(src, "function busyStart(", "/* 階段清單:一個階段就畫"), stepSrc = cut(src, "function busyStep(", "/* `done` 只是回頭補"), tickSrc = cut(src, "function phasesSync(", "// 每一步落在第幾列階段"),
    endSrc = cut(src, "function busyEnd(", "/* 思考文字每一輪"), foldSrc = cut(src, "function receiptFold(", "function addHistoryAi("), paintSrc = cut(src, "function phasesPaint(", "function busyHasFold(");
  const pushAt = stepSrc.indexOf("phaseSteps.push");
  ok("接線:busyStart 把 <ol class=think-phases hidden> 放進 .think-fold、排在思考文字前(一塊展開區,不掛 aria-hidden),head 包在 role=status 那層、展開區在外面,head 的 aria-controls 指向那塊;busyStep push {kind, obj = kind_obj, start}(不拿 summary);每秒的 timer 叫 phasesSync;busyEnd 記 phaseEnd 再 phasesSync;receiptFold 走同一支 phasesFrom、start 全 null",
    /fold\.append\(phases, reason\);/.test(startSrc) && /live\.appendChild\(head\);\s*el\.append\(live, wrap\);/.test(startSrc) && /phases\.className = "think-phases"; phases\.hidden = true;/.test(startSrc) && !/aria-hidden", "true"\); phases/.test(startSrc + foldSrc)
    && /wrap\.id = "think-fold-" \+ \(\+\+thinkFoldSeq\); head\.setAttribute\("aria-controls", wrap\.id\);/.test(startSrc) && /wrap\.id = "think-fold-" \+ \(\+\+thinkFoldSeq\); head\.setAttribute\("aria-controls", wrap\.id\);/.test(foldSrc) && /phaseSteps: \[\], phaseEnd: 0/.test(startSrc)
    && /busy\.phaseSteps\.push\(\{ kind: k\.kind, obj: k\.obj \|\| actTabHost\(k\.tab\), start: Date\.now\(\) \}\)/.test(stepSrc) && pushAt > 0 && !/summary/.test(stepSrc.slice(pushAt, pushAt + 100))
    && /phasesPaint\(b\.phasesEl, rows, Date\.now\(\), !b\.phaseEnd\);/.test(tickSrc) && /phasesSync\(busy\); actApply\(\); \}\), 1000\);/.test(src) && /b\.phaseEnd = Date\.now\(\); const rows = phasesSync\(b\);/.test(endSrc)
    && /kind: actKindOf\(\{ tool: st\.tool \}\)\.kind/.test(foldSrc) && /phasesFrom\(recs\.map\(\(r\) => \(\{ kind: r\.kind, obj: "", start: null \}\)\), null\)/.test(foldSrc) && /fold\.append\(phases\); wrap\.appendChild\(fold\); el\.append\(head, wrap\);/.test(foldSrc));
  ok("畫列:記號沿用 .think-step-mark、動詞 phase.*(data-i18n 給切語言掃)、受詞 mono(搜尋字除外)、時長 fmtDur、進行中那列 is-run;不埋點",
    /mark\.className = "think-step-mark"/.test(paintSrc) && /const key = "phase\." \+ r\.phase; verb\.dataset\.i18n = key; verb\.textContent = t\(key\);/.test(paintSrc) && /r\.kind === "search" \? "" : " mono"/.test(paintSrc)
    && /fmtDur\(\(stop - r\.start\) \/ 1000\)/.test(paintSrc) && /running && i === rows\.length - 1 \? " is-run" : ""/.test(paintSrc) && !/trackFeature|feature_used/.test(paintSrc + tickSrc));
  ok("CSS:清單左縮 15、列 grid(記號 8、動詞、受詞、時長;12px、上下 3)、沒有另外的顯示規則(跟著 .think-fold 開合)、chevron 翻轉只綁 aria-expanded、進行中記號半截主墨",
    /\.think-phases \{[^}]*margin: 0 0 var\(--space-4\) 15px;/.test(css) && !/\.think-phases[^{]*\{[^}]*display: none/.test(css)
    && css.includes('.think-head[aria-expanded="true"] .think-chev { transform: translateY(2px) rotate(-135deg); }') && !/\.is-open \.think-chev/.test(css)
    && /\.think-phase \{ display: grid; grid-template-columns: 8px auto minmax\(0, 1fr\) auto; column-gap: var\(--space-8\);[^}]*padding: 3px 0; font-size: 12px;/.test(css) && /\.think-phase\.is-run \.think-step-mark \{ width: 4px; margin-right: var\(--space-4\); background: var\(--ink\); \}/.test(css)
    && /\.think-phase-time \{[^}]*tabular-nums/.test(css));
}

console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
  });
}
ok("中欄狀態句講這一頁(不再重複已讀 d/n)", /if \(x\) \{ const n = brStatusNode\(x\);[^\n]*brFoot\(x\)/.test(brSrc));
ok("來源卡已拿掉(0.1.8):browser.css 沒有 .src / .srcs 規則", !/(^|[\s,])\.srcs?\b/m.test(brCss));
// 中繼頁判定(主行程)
const C = require(path.join(__dirname, "..", "shell", "browser", "content.js"));
const body = "x ".repeat(150);
ok("中繼頁判定:正文 <200 字,或整個標題就是 Loading／Redirect／Just a moment", C.isRelay({ markdown: "short" }, "NewsNow: Loading story…")
  && C.isRelay({ markdown: body }, "Just a moment...") && C.isRelay({ markdown: body }, "Redirecting…")
  && !C.isRelay({ markdown: body }, "Ethereum ETF flows hit record") && !C.isRelay({ markdown: body }, "Bitcoin loading up for breakout"));
ok("擋廣告攔截的擋牆頁不算已讀(稽核 B1);正文長的文章提到 ad blocker 照算", C.isRelay({ markdown: "We noticed your ad blocker is on. Please support our site by disabling it. " + "x ".repeat(120) }, "Benzinga")
  && !C.isRelay({ markdown: "An essay on why ad blockers matter. " + "word ".repeat(600) }, "Ad blockers"));
// 回合中按 Enter(e2e 0.1.8 #71、設計稽核第四批 W6):草稿非空 → 不送、輸入框上方出一行;回合結束即收
{ const el = { dataset: {}, textContent: "" }, $ = () => el, t = (k) => "<" + k + ">";
  const taWaitShow = new Function("$", "t", cut(src, "function taWaitShow(", "\n}\n") + "\n}\nreturn taWaitShow;")($, t);
  taWaitShow(true); const on = el.textContent === "<ws.waitTurn>" && el.dataset.i18n === "ws.waitTurn";
  taWaitShow(false);
  ok("Enter 提示行:出現時帶字與 data-i18n(換語言跟著換),收掉時兩個都清", on && el.textContent === "" && !("i18n" in el.dataset));
  ok("接線:回合中且草稿非空才出、不送(busySendTell = taWaitShow(true) + 記 lock_send);沒在跑照舊送;回合結束(sendBtnSync)收掉", /e\.preventDefault\(\);\n\s*if \(running && \$\("ta"\)\.value\.trim\(\)\) \{ busySendTell\(\); return; \}[^\n]*\n\s*sendDraft\("input"\);/.test(src)
    && /if \(!running\) taWaitShow\(false\);/.test(cut(src, "function sendBtnSync(", "async function stopTurn(")) && /function busySendTell\(\) \{\n[^\n]*paneToggle\("chat", false\);[^\n]*\n\s*taWaitShow\(true\); busyHit\("send"\);\n\}/.test(fs.readFileSync(path.join(R, "busy.js"), "utf8")));
  const html = fs.readFileSync(path.join(R, "index.html"), "utf8");
  ok("那一行在輸入框上方(中間只隔待送附件 chip,0.1.17 設計稽核把它貼到輸入框)、role=status;12px --ink-2、空的時候不佔位", /<p class="ta-wait" id="ta-wait" role="status"><\/p>\s*(<!--[\s\S]*?-->\s*)?<div class="attach-chips" id="attach-chips" hidden>[\s\S]*?<\/div>\s*<div class="chat-input">/.test(html)
    && /\.ta-wait \{ margin: 0 0 var\(--space-6\); font-size: 12px; line-height: 1\.5; color: var\(--ink-2\); \}\n\.ta-wait:empty \{ display: none; \}/.test(css)); }
// (結果在上面的非同步檢查裡印)
