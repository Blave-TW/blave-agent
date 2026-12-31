/* 電腦版首開第一支固定官方策略(spec .claude/output/specs/first-run-one-answer-2026-12-16):外殼那一半。
   - 主行程 shell/firstrun.js:開關驗證、ui-prefs 兩格、送出前清旗標、只帶給那條對話的本機回合
   - renderer/firstrun.js 的純邏輯:出現條件、鈕的對照表(§4 表與補的四種狀態)、曲線、回測起訖年
   - 接線:定案前 B 組那句與第一次對話框等它、版面判斷只在 envShowMain 與網頁層開收、付款接續掛在 planv3 的成功點、綁卡卡片在 web:* 擋
   - 埋點:五個 fr_* 與 api 逐序同、ONCE／DAILY、隱私清單;字串兩語齊、不出現 §15 的禁字
   跑法:node tests/check_shell_first_run.js(BLAVE_API_DIR 指到 api worktree 才比得到 api) */
const fs = require("fs");
const path = require("path");

const SH = path.join(__dirname, "..", "shell"), R = path.join(SH, "renderer");
const read = (p) => fs.readFileSync(p, "utf8");
let fails = 0;
const t = (name, cond, detail) => { console.log((cond ? "PASS  " : "FAIL  ") + name + (cond || detail === undefined ? "" : "  → " + JSON.stringify(detail))); if (!cond) fails++; };

/* ── 主行程:shell/firstrun.js ── */
const FRM = require(path.join(SH, "firstrun.js"));
const ids = { crypto: 102, twstock: 137, usstock: 154, txf: 125 };
const body = (fr) => ({ desktop: { min_version: null, first_run: fr } });
t("開關:完整的照收;web 只留 crypto／twstock／txf(順序照市場表)", JSON.stringify(FRM.confOf(body({ on: true, web: ["txf", "usstock", "x", "crypto"], ids }))) === JSON.stringify({ on: true, web: ["crypto", "txf"], ids }));
t("開關:on false 照收(畫面照三欄)", FRM.confOf(body({ on: false, web: [], ids })).on === false);
t("開關:沒設、舊 api、形狀不對 → null(當問不到)", [null, {}, { desktop: {} }, body(null), body({ on: "true", web: [], ids }), body({ on: true, ids }), body({ on: true, web: "crypto", ids }), body({ on: true, web: [] })].every((b) => FRM.confOf(b) === null));
t("開關:id 不是正整數的市場那格就是沒有", JSON.stringify(FRM.confOf(body({ on: true, web: [], ids: { crypto: 0, twstock: "137", usstock: 1.5, txf: 125 } })).ids) === JSON.stringify({ txf: 125 }));
const okVals = ["official:102", "web:crypto", "web:twstock", "web:txf", "scratch:crypto", "scratch:twstock", "scratch:txf"];
const badVals = ["", "official:0", "official:01", "official:-1", "web:usstock", "scratch:usstock", "web:", "starter:1", "official:102 ", "web:CRYPTO"];
t("旗標值:七種合法、其他都不收(同 runtime _FIRST_RUN_RE)", okVals.every((v) => FRM.VALUE_RE.test(v)) && badVals.every((v) => !FRM.VALUE_RE.test(v)));
const rtSrc = read(path.join(__dirname, "..", "runtime", "agent_turn.py"));
t("旗標值:runtime 的正規式跟這邊同一組", /_FIRST_RUN_RE = re\.compile\(r"official:\(\[1-9\]\[0-9\]\{0,8\}\)\|\(web\|scratch\):\(crypto\|twstock\|txf\)"\)/.test(rtSrc));
const now = 1_800_000_000_000;
t("寫入:只收一格、值驗過;firstRun 帶寫入時間", JSON.stringify(FRM.patchOf({ firstLayout: "solo" }, now)) === '{"firstLayout":"solo"}' && FRM.patchOf({ firstLayout: "center" }, now) === null
  && JSON.stringify(FRM.patchOf({ firstRun: { sid: "desktop-abcd1234", value: "web:txf" } }, now)) === JSON.stringify({ firstRun: { sid: "desktop-abcd1234", value: "web:txf", at: now } })
  && JSON.stringify(FRM.patchOf({ firstRun: null }, now)) === '{"firstRun":null}' && FRM.patchOf({ firstRun: { sid: "../x", value: "web:txf" } }, now) === null && FRM.patchOf({ firstRun: { sid: "desktop-abcd1234", value: "web:usstock" } }, now) === null && FRM.patchOf({}, now) === null);
t("讀:壞值當沒有", FRM.layoutOf({ firstLayout: "x" }) === null && FRM.layoutOf({ firstLayout: "docked" }) === "docked" && FRM.flagOf({ firstRun: { sid: "desktop-abcd1234", value: "web:txf" } }) === null && FRM.flagOf({ firstRun: { sid: "desktop-abcd1234", value: "web:txf", at: now } }).value === "web:txf");
const f = { sid: "desktop-abcd1234", value: "web:crypto", at: now }, base = { sid: f.sid, origin: "desktop", cloud: false, now: now + 1000, backtest: false, included: false };
t("帶不帶:那條對話、這台電腦按的、本機視角才帶", FRM.argFor(f, base) === "web:crypto" && FRM.argFor(f, { ...base, sid: "desktop-zzzz9999" }) === null
  && FRM.argFor(f, { ...base, origin: "mobile" }) === null && FRM.argFor(f, { ...base, cloud: true }) === null && FRM.argFor(null, base) === null);
t("清:本機有回測、web 而資料已含、超過一天;official 資料已含照帶", FRM.clearWhy(f, { ...base, backtest: true }) === "backtest" && FRM.clearWhy(f, { ...base, included: true }) === "data"
  && FRM.clearWhy(f, { ...base, now: now + FRM.TTL_MS }) === "ttl" && FRM.clearWhy({ ...f, value: "official:102" }, { ...base, included: true }) === null && FRM.argFor(f, { ...base, included: true }) === null);
t("fr_backtest 的值是旗標種類", FRM.kindOf("official:102") === "official" && FRM.kindOf("web:txf") === "web" && FRM.kindOf("scratch:crypto") === "scratch");

/* ── 主行程接線(main.js) ── */
const main = read(path.join(SH, "main.js"));
t("送出:runTurn 只在 firstRunArg 給值時帶 --first-run=<值>,判斷在 spawn 前", /const firstRun = firstChange \? null : firstRunArg\(rec, sessionId, viewing\);/.test(main) && /\.\.\.\(firstRun \? \["--first-run=" \+ firstRun\] : \[\]\),/.test(main)
  && main.indexOf("const firstRun = ") < main.indexOf('"--iter-tier", iterTier,'));
t("回測出現那一刻送 fr_backtest 再清(跟 first_backtest_done 同一處)", /tm\(\)\.track\("first_backtest_done"\);[^\n]*\n\s*firstRunBacktest\(\);/.test(main)
  && /tm\(\)\.track\("fr_backtest", \{ src: FR\.kindOf\(f\.value\) \}\);\s*try \{ uiPrefsPatch\(\{ firstRun: null \}\); \}/.test(main));
t("第二段:改法鈕那一輪帶 --first-change=<驗過的值>,跟 --first-run 不同時帶;並排走 first-compare",
  /const firstChange = require\("\.\/firstrun"\)\.changeArg\(rawChange, \{ origin: rec\.origin, cloud: !!viewing && viewing\.env === "cloud" \}\);/.test(main)
  && /\.\.\.\(firstChange \? \["--first-change=" \+ firstChange\] : \[\]\),/.test(main) && main.includes('handle("first-compare"'));
{ const o = { origin: "desktop", cloud: false }, ca = FRM.changeArg;
  t("changeArg:合法值照帶;怪值、手機來的、雲端視角不帶", ca("official:102:1", o) === "official:102:1" && ca("web:2", o) === "web:2"
    && [null, undefined, 1, "", "web", "web:0", "web:3", "web:1\n", "official:102", "official:0:1", "official:102:3", "scratch:crypto:1", "web:1 --x"].every((v) => ca(v, o) === null)
    && ca("web:1", { ...o, origin: "mobile" }) === null && ca("web:1", { ...o, cloud: true }) === null);
  const V = (r0, m0, r1, m1) => FRM.verdictOf({ ret: r0, mdd: m0 }, { ret: r1, mdd: m1 }), J = JSON.stringify;
  t("判定表九格(spec §8;差不到 1 個百分點 = 持平)", J([V(10, -20, 10.9, -20.9), V(10, -20, 12, -15), V(10, -20, 12, -20.5), V(10, -20, 10.5, -15), V(10, -20, 12, -25), V(10, -20, 5, -15), V(10, -20, 5, -20.5), V(10, -20, 10.5, -25), V(10, -20, 5, -25)])
    === J([["same", "same"], ["hs", "better"], ["hf", "better"], ["fs", "better"], ["hd", "mixed"], ["ls", "mixed"], ["lf", "worse"], ["fd", "worse"], ["ld", "worse"]]));
  t("判定:正好差 1 個百分點不算持平;有一個數字算不出來 = 不判", V(10, -20, 11, -20)[0] === "hf" && V(null, -20, 5, -20) === null && V(10, NaN, 5, -20) === null);
  // 每日報酬固定的假版本:n 天、每天 r
  let vary = 0;   // 每份的程式碼都不同:一樣的兩份本來就不出卡(下面另驗)
  const blob = (start, n, r, x) => { const t0 = Date.parse(start), f = typeof r === "function" ? r : () => r; return { daily_dates: Array.from({ length: n }, (_, i) => new Date(t0 + i * 86400000).toISOString().slice(0, 10)), daily_returns: Array.from({ length: n }, (_, i) => f(i)),
    code: 'SYMBOL = "SOLUSDT"\nINTERVAL = "1d"\nK = ' + ++vary + "\n", ret: 50, mdd: -20, ...x }; };
  const near = (a, b) => Math.abs(a - b) < 1e-6;
  { const d = FRM.compareOf(blob("2022-01-01", 800, 0.001), blob("2022-01-01", 800, 0.002, { ret: 80, mdd: 30 }));
    t("同一段、同週期:用回測自己的總報酬與最大回撤(跟結果卡同一個數字)", near(d.orig.mdd, -20) && near(d.mine.mdd, -30) && near(d.mine.ret, (Math.pow(1.8, 365.25 / 799) - 1) * 100) && d.key === "hd" && d.r === "mixed" && !d.short, d); }
  { const d = FRM.compareOf(blob("2020-01-01", 1500, 0.001), blob("2022-01-01", 1200, 0.002, { ret: -99, mdd: -99 }));
    t("只比重疊那一段:起訖取交集、數字從每日報酬算,不拿整段的來比", d.from === "2022-01-01" && d.to === "2024-02-08" && near(d.orig.mdd, 0) && d.mine.ret > d.orig.ret && d.orig.ret > 0 && d.key === "hf", { from: d.from, to: d.to, o: d.orig.ret, m: d.mine.ret }); }
  { const w = (i) => (i === 10 ? -0.5 : 0.001), d = FRM.compareOf(blob("2022-01-01", 500, 0.001, { code: 'INTERVAL = "1h"' }), blob("2022-01-01", 500, w, { mdd: -1 }));
    t("週期不同:兩邊都從每日報酬算最大回撤,口徑一致", near(d.mine.mdd, -50) && near(d.orig.mdd, 0), d.mine); }
  { const d = FRM.compareOf(blob("2024-01-01", 200, 0.001, { ret: 10 }), blob("2024-01-01", 200, 0.001, { ret: 20 }));
    t("重疊不到一年:比總報酬、不年化", d.short === true && d.orig.ret === 10 && d.mine.ret === 20, d.orig); }
  t("沒有重疊、讀不出每日報酬、日期不遞增 → null(不出卡)", FRM.compareOf(blob("2020-01-01", 100, 0.001), blob("2023-01-01", 100, 0.001)) === null
    && [null, {}, { daily_dates: ["2024-01-01"], daily_returns: [0] }, blob("2024-01-01", 5, NaN), { daily_dates: ["2024-01-02", "2024-01-01"], daily_returns: [0, 0] }].every((x) => FRM.compareOf(x, blob("2024-01-01", 400, 0.001)) === null));
  { const d = FRM.compareOf(blob("2022-01-01", 500, 0.001), blob("2022-01-01", 500, 0)); t("改的那版那段沒有交易 → flat = mine、不判", d.flat === "mine" && d.key === null && d.r === null);
    const o = FRM.compareOf(blob("2022-01-01", 500, 0), blob("2022-01-01", 500, 0.001)), two = FRM.compareOf(blob("2022-01-01", 500, 0), blob("2022-01-01", 500, 0));
    t("原版沒有交易 → flat = orig;兩版都沒有 → mine;都有 → false", o.flat === "orig" && o.r === null && two.flat === "mine" && FRM.compareOf(blob("2022-01-01", 500, 0.001), blob("2022-01-01", 500, 0.001)).flat === false); }
  { const d = FRM.compareOf(blob("2022-01-01", 500, -0.001, { ret: -30 }), blob("2022-01-01", 500, -0.002, { ret: -50, code: 'SYMBOL = "BTCUSDT"\nINTERVAL = "1d"' })); t("兩版都虧、標的不同都標得出來", d.loss && d.sym && d.r === "worse"); }
  { const cmp = (a, b) => FRM.compareOf(blob("2022-01-01", 500, 0.001, { code: a }), blob("2022-01-01", 500, 0.001, { code: b }));
    const o = '# Strategy: a\n"""doc\nx"""\nSTRATEGY_NAME = "a"\nDISPLAY_NAME  = \'A\'  # hi\nDESCRIPTION = ("x (1)"\n  "y")\nK = 3  # n\n\ndef f(): return "DISPLAY_NAME"\n';
    const c = '"""other"""\r\nSTRATEGY_NAME = "b_btc"\r\nDISPLAY_NAME = "我的版本：x"\r\nDESCRIPTION = "z"\r\nK = 3  # n\r\ndef f(): return "DISPLAY_NAME"\r\n';
    t("兩份程式碼只差名稱、說明、註解 → null(沒改到的複本不出「兩版差不多」);改了一個值就照出", cmp(o, c) === null && cmp(o, c.replace("K = 3", "K = 4")) !== null && cmp(o, c.replace("def f(): return", "def f(): return 1 or")) !== null && cmp(null, null) !== null);
    const w = (note, logic, k) => o.replace("K = 3", 'VERSION_NOTE  = "' + note + '"   # one line\nLOGIC = """\n' + logic + '\n"""\nK = ' + k);
    t("版本說明與規則說明(多行)不同、規則沒變 → null;說明不同又改了值 → 照出", cmp(w("a", "- one\n# K = 1", 3), w("b (x)", "- two\n\n- K = 9", 3)) === null && cmp(o, w("a", "- one", 3)) === null
      && cmp(w("a", "- one", 3), w("b", "- two", 4)) !== null); }
  { const d = FRM.compareOf(blob("2016-01-01", 3000, 0.001), blob("2016-01-01", 3000, 0.001)); t("曲線抽樣:點數有上限,頭尾都在", d.mine.line.length <= 162 && d.mine.line[0][0] === 0 && d.mine.line[d.mine.line.length - 1][0] === 1, d.mine.line.length); }
}
t("IPC 三支、開發版可用 BLAVE_FIRST_RUN 蓋開關(發佈版不看)", ['handle("first-run-info"', 'handle("first-run-conf"', 'handle("first-run-set"'].every((x) => main.includes(x))
  && /const dev = app\.isPackaged && require\("\.\/package\.json"\)\.blaveRelease \? null : process\.env\.BLAVE_FIRST_RUN;/.test(main));
t("打包清單有 firstrun.js(不然打包版 require 不到)", /"firstrun\.js"/.test(read(path.join(SH, "electron-builder.config.js"))));
t("清單帶 min_agent_version(出卡前比 workspace VERSION)", /min_agent_version: typeof s\.min_agent_version === "string" && LIB_VER_RE\.test/.test(main));

/* ── renderer 純邏輯 ── */
const rsrc = read(path.join(R, "firstrun.js"));
const a = rsrc.indexOf("/* ── 純邏輯"), b = rsrc.indexOf("/* ── 純邏輯到此 ── */");
const P = new Function(rsrc.slice(a, b) + "\nreturn { frLocal, frVerOk, frEligible, frBtn, frYears, frPlot, frHoldName, frLayoutOf, frDecide, frInstallMsg, frChangeOf, frCmpKeys, frCmpLine, frCmpBad, frPlot2, FR_MKTS, FR_TTL_MS, FR_ASK_MS };")();
const info = { fresh: true, turn: false };
const L = (o) => P.frLocal({ env: "local", info, mkt: "crypto", rpLoaded: true, rpN: 0, ...o });
t("出現條件:新裝、沒送過、本機沒有策略、選了四個市場之一、本機視角 → ok", L({}) === "ok" && ["twstock", "usstock", "txf"].every((m) => L({ mkt: m }) === "ok"));
t("自己打(主要市場 all)→ own:置中、不出卡", L({ mkt: "all" }) === "own");
t("不出:雲端視角、讀不到、不是新裝、送過一句、本機有策略", L({ env: "cloud" }) === "no" && L({ info: null }) === "no" && L({ info: { fresh: false, turn: false } }) === "no" && L({ info: { fresh: true, turn: true } }) === "no" && L({ rpN: 1 }) === "no");
t("等:還在問、主要市場還沒值、清單還沒讀到", L({ info: undefined }) === "wait" && L({ mkt: null }) === "wait" && L({ rpLoaded: false }) === "wait");
const S = { id: 137, price: 0, is_official: true, is_owner: false, min_agent_version: "2026-12-01" }, C = { contract: true, ver: "2026-12-17" };
t("資格:官方、免費、不是自己的、版本夠、新契約", P.frEligible(S, C) && !P.frEligible({ ...S, price: 990 }, C) && !P.frEligible({ ...S, is_official: false }, C) && !P.frEligible({ ...S, is_owner: true }, C)
  && !P.frEligible({ ...S, min_agent_version: "2027-01-01" }, C) && !P.frEligible(S, { ...C, contract: false }) && !P.frEligible(null, C) && P.frEligible({ ...S, min_agent_version: null }, { ...C, ver: "" }));
const B = (o) => P.frBtn({ needs: true, signedIn: true, relogin: false, starting: false, data: false, repay: false, offer: false, installing: false, web: true, ...o });
const shape = (x) => [x.k, x.main, x.alt, x.note, x.off].join("|");
const table = [
  [{ needs: false, signedIn: true }, "install|lib.use|false||false", "不用資料(美股)、已登入"],
  [{ needs: false, signedIn: false }, "login|fr.goIn|false||false", "不用資料、沒登入"],
  [{ data: true }, "install|lib.use|false||false", "要資料、有權限"],
  [{ offer: true }, "trial|fr.trial|true|fr.need|false", "要資料、有試用資格"],
  [{}, "plan|fr.plan|true|fr.need|false", "要資料、沒試用資格"],
  [{ repay: true }, "repay|plan.repay|true|fr.need|false", "要資料、扣款失敗"],
  [{ repay: true, offer: true }, "repay|plan.repay|true|fr.need|false", "扣款失敗優先於試用資格"],
  [{ data: true, starting: true, repay: true }, "install|lib.use|false||false", "資料已含優先於開通中、扣款失敗"],
  [{ signedIn: false }, "login|fr.goIn|true|fr.needOut|false", "要資料、沒登入(旁邊講新帳號可綁卡試用)"],
  [{ relogin: true }, "login|fault.authBtn|true|fr.need|false", "登入失效 → 重新登入"],
  [{ starting: true }, "pending|fr.pending|true|fr.need|true", "方案開通中 → 主鈕停用"],
  [{ data: true, installing: true }, "install|lib.use|false||true", "這支已在安裝 → 主鈕停用"],
  [{ offer: true, web: false }, "trial|fr.trial|false||false", "那個市場不出次鈕(開關 web 沒列)"],
];
table.forEach(([o, want, label]) => t("鈕:" + label, shape(B(o)) === want, shape(B(o))));
t("鈕:狀態值都在 fr_shown 的列舉裡", table.every(([o]) => ["install", "login", "trial", "plan", "repay", "pending"].includes(B(o).k)));
t("起訖年用 equity_from／equity_to(不用 backtest_start)", JSON.stringify(P.frYears({ equity_from: "2020-10-14", equity_to: "2026-07-01", backtest_start: "2020-01-01" })) === '["2020","2026"]' && P.frYears({}) === null);
const pl = P.frPlot([1, 2, 4, 0.5], 2, 300, 96);
t("曲線:對數縱軸、首尾 x 在兩端、1 倍那條在範圍內、分界在第 2 點", !!pl && pl.points.split(" ").length === 4 && pl.points.startsWith("0,") && pl.points.split(" ")[3].startsWith("300,") && pl.one > 4 && pl.one < 92 && pl.cut === 200);
t("曲線:分界在最後一點不畫、點不夠或有非正值 → null", P.frPlot([1, 2, 3], 2, 300, 96).cut === null && P.frPlot([1], null, 300, 96) === null && P.frPlot([1, 0, 2], null, 300, 96) === null && P.frPlot(null, null, 300, 96) === null);
t("同期持有的名字:SOLUSDT → SOL、0050.TW → 0050、QQQ 照原樣", P.frHoldName("SOLUSDT") === "SOL" && P.frHoldName("0050.TW") === "0050" && P.frHoldName("QQQ") === "QQQ");
t("TTL 跟主行程同值", P.FR_TTL_MS === FRM.TTL_MS);
/* 定案(spec §2、§4.3):照表逐列 */
const DC = (o) => P.frDecide({ local: "ok", conf: { on: true }, askAge: 0, typed: false, id: 102, engineReady: true, late: false, list: true, repWait: false, booted: true, eligible: true, ...o });
[[{}, "show", "條件都成立、資料齊 → 出卡"],
  [{ conf: null }, "none", "開關問不到 → 照現行、不置中"], [{ conf: { on: false } }, "none", "開關明確關 → 照現行"], [{ local: "no" }, "none", "不是新裝 → 照現行"],
  [{ conf: undefined }, "wait", "開關還在問 → 等"], [{ conf: undefined, askAge: P.FR_ASK_MS }, "none", "問了 20 秒還沒回 → 照現行(對話框與 B 組那句不被卡)"],
  [{ local: "wait", askAge: P.FR_ASK_MS - 1 }, "wait", "本機狀態還在讀、未滿 20 秒 → 等"],
  [{ local: "own" }, "own", "選了自己打 → 置中、不出卡"], [{ typed: true }, "quiet", "已經打字或送出 → 不出卡也不送 B 組那句"],
  [{ id: null }, "none", "那個市場沒設 id → 當關:照現行、不置中(§9)"], [{ id: null, typed: true }, "none", "沒設 id 又打了字 → 仍當關(不走 quiet 寫置中)"],
  [{ id: 0 }, "none", "id 不是正整數 → 當關"], [{ id: "102" }, "none", "id 是字串 → 當關"], [{ local: "own", id: null }, "own", "選了自己打本來就沒有 id → own"], [{ engineReady: false, late: true }, "pend", "引擎還在裝 → 不起算、不畫"],
  [{ list: false }, "pend", "清單還沒回、5 秒沒到 → 等"], [{ repWait: true }, "pend", "報告還沒回、5 秒沒到 → 等"],
  [{ list: false, late: true, eligible: false }, "fallback", "5 秒到了清單還沒有 → 照現行"], [{ repWait: true, late: true }, "show", "5 秒到了報告沒回 → 照樣出卡(不畫曲線)"],
  [{ eligible: false }, "fallback", "下架、版本、契約不合 → 照現行"], [{ booted: false, late: true }, "fallback", "5 秒到了分頁還沒接回 → 照現行"],
].forEach(([o, want, label]) => t("定案:" + label, DC(o) === want, DC(o)));
t("定案接線:quiet 不送 B 組那句、fallback 照送;solo 在 none／wait 之後才寫", /if \(d === "quiet"\) frNone\(true\);/.test(rsrc) && /else if \(d === "fallback"\) frNone\(\);/.test(rsrc)
  && rsrc.indexOf('if (d === "wait") return;\n  frLayoutSet("solo");') > 0 && /if \(FR\.phase === "none"\) \{ if \(!FR\.noFire\) fire\(\); return; \}/.test(rsrc));
t("官方或上網找那一輪失敗或被停、本機還沒回測:鈕放回來", /if \(!ok && FR\.phase === "sent" && sessionId === FR\.sid && FR\.el && FR\.el\.isConnected && !RP\.list\.some\(\(x\) => x\.hasBacktest\)\) \{ FR\.phase = "shown";/.test(rsrc) && /acts\.hidden = true; slot\.hidden = true;/.test(rsrc));
t("付款頁過期記 pay.timeout、卡上〔不付了〕才記 pay.cancel", /frResume\(FR\.pay\.dropping \? "pay\.cancel" : "pay\.timeout"\)/.test(rsrc) && /if \(FR\.pay\) FR\.pay\.dropping = true; p3WaitDrop\(\);/.test(rsrc));
/* 版面狀態機(spec §3 的表逐列) */
const LO = (o) => { const x = P.frLayoutOf({ layout: "solo", local: true, confOff: false, busy: false, strat: false, ...o }); return (x.solo ? "solo" : "three") + (x.docked ? "+docked" : ""); };
[[{}, "solo", "solo、中央沒有東西 → 置中"],
  [{ busy: true }, "three", "第一次打開中央的東西 → 搬到右欄(不寫 docked)"],
  [{ busy: false, strat: false }, "solo", "在右欄、本機還沒有策略,把中央關掉 → 回到置中"],
  [{ busy: true, strat: true }, "three+docked", "在右欄、本機已有策略、中央開著 → 寫 docked"],
  [{ busy: false, strat: true }, "solo", "回測跑完(有策略、中央沒開)→ 不自動搬"],
  [{ layout: "docked" }, "three", "docked 之後永遠三欄"],
  [{ layout: null }, "three", "沒有這格的老用戶 → 三欄"],
  [{ local: false }, "three", "雲端視角一律三欄、不改存的值"],
  [{ local: false, busy: true, strat: true }, "three", "雲端視角不寫 docked"],
  [{ confOff: true }, "three", "開關明確 on:false → 三欄、不改存的值"],
].forEach(([o, want, label]) => t("版面:" + label, LO(o) === want, LO(o)));

/* ── 畫面接線 ── */
const app = read(path.join(R, "app.js")), market = read(path.join(R, "market.js")), intro = read(path.join(R, "intro.js")), trade = read(path.join(R, "trade.js")), br = read(path.join(R, "browser.js")), p3 = read(path.join(R, "planv3.js"));
t("B 組那句交給 frGate:定案前不送,不出卡才照現行送", /const fire = \(\) => \{ if \(a\) Promise\.resolve\(MKT\.abQ\)\.then\(\(\) => \{ if \(MKT\.ab === "b"\) abFire\(a\); \}\); \};\s*\n[^\n]*\n\s*if \(typeof frGate === "function"\) frGate\(fire\); else fire\(\);/.test(market));
t("第一次對話框:等卡定案時不彈(introDecide first_run)", /if \(o\.frHold\) return "first_run";/.test(intro) && /frHold: typeof FR !== "undefined" && FR\.hold/.test(intro));
{ const dec = new Function(intro.slice(intro.indexOf("function introDecide"), intro.indexOf("/* ── 純邏輯到此")) + "\nreturn introDecide;")();
  const ok = { done: false, b2: false, frHold: false, conn: true, engine: "ok", acctKnown: true, fill: false, sent: false, running: false, modal: false, settled: true, visible: true, check: { show: true } };
  t("introDecide:frHold 擋、放掉照現行彈", dec({ ...ok, frHold: true }) === "first_run" && dec(ok) === ""); }
const rpts = read(path.join(R, "reports.js"));
t("版面判斷只在一處:envShowMain 兩個分支都以 rptShowMain 收尾、它最後叫 frLayout;網頁層開(先排版)與收都叫", /rptPaint\(\); if \(was\) rptLoad\(libEnv\(\), false\); \}[^\n]*\n  if \(typeof frLayout === "function"\) frLayout\(\);[^\n]*\n\}/.test(rpts) && !/frLayout/.test(trade)
  && ["async function brExpand(id, reopened) {\n  if (typeof frLayout === \"function\") frLayout(true);", "function brWall(b, auto) {\n  if (typeof frLayout === \"function\") frLayout(true);", "async function brSnap(s, block) {\n  if (typeof frLayout === \"function\") frLayout(true);"].every((x) => br.includes(x))
  && /tvRepaintSlots\(\);\n  if \(!keepLayout && typeof frLayout === "function"\) frLayout\(\);[^\n]*\n\}\n\/\* Esc = 收回展開層/.test(br) && (rsrc.match(/document\.documentElement\.classList\.toggle\("fr-solo"/g) || []).length === 1);
/* 首開置中、圖表蓋著時從側欄開東西(browser.js brYield):收圖到新頁出來之間不准先跳回置中再跳開。真的 brYield／brCollapse／frLayout,只記 fr-solo 換了幾次 */
let laidRan = 0;
{ const fnIn = (s, n) => { const i = s.indexOf("function " + n + "("); let d = 0, k = s.indexOf("{", i); for (; k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) break; } return s.slice(i, k + 1); };
  const run = async (strat, open) => {
    const S = { solo: false, flips: [], empty: false, FR: { layout: "solo", conf: { on: true }, docked: true }, BR: { exp: { mode: "one" }, blocks: [], tabs: new Map(), bw: null }, RP: { list: strat ? [1] : [] } };
    const document = { documentElement: { classList: { contains: () => S.solo, toggle: (_, on) => { S.solo = on; S.flips.push(on); } } }, querySelectorAll: () => [] };
    const y = new Function("S", "document", "window", `const { FR, BR, RP } = S; let brLastBounds = ""; const $ = () => ({ hidden: S.empty }), frEnvLocal = () => true, frChatX = () => 0, frSlide = () => {}, frVia = () => "", trackEvent = () => {}, trackFeature = () => {}, brPaintHead = () => {}, brPaintTile = () => {}, brObserve = () => {};
      ${rsrc.match(/const frMainBusy = [^\n]*/)[0]}\n${["frLayoutOf", "frSolo", "frLayout"].map((n) => fnIn(rsrc, n)).join("\n")}\n${["brYield", "brCollapse"].map((n) => fnIn(br, n)).join("\n")}\n return brYield;`)(S, document, { blave: { browserCollapse() {}, firstRunSet: async () => {} } });
    S.lay = () => new Function("S", "document", "window", `const { FR, BR, RP } = S; const $ = () => ({ hidden: S.empty }), frEnvLocal = () => true, frChatX = () => 0, frSlide = () => {}, frVia = () => "", trackEvent = () => {};
      ${rsrc.match(/const frMainBusy = [^\n]*/)[0]}\n${["frLayoutOf", "frSolo", "frLayout"].map((n) => fnIn(rsrc, n)).join("\n")}\n frLayout();`)(S, document, { blave: { firstRunSet: async () => {} } });
    y(); await open(S); await new Promise((r) => setTimeout(r, 40)); return { flips: S.flips.join(), layout: S.FR.layout, over: !!S.BR.exp }; };
  const page = async (S) => { await null; await null; S.empty = true; S.lay(); }, load = async (S) => { await new Promise((r) => setTimeout(r, 15)); S.empty = true; S.lay(); };
  Promise.all([run(false, page), run(true, load), run(false, async () => {})]).then((r) => { laidRan = 1;
    t("首開置中、圖表蓋著時開別頁:版面不先跳回置中(策略庫這種馬上開的、第一支策略要等讀檔的都是)", r[0].flips === "" && !r[0].over && r[1].flips === "" && r[1].layout === "docked", r);
    t("…頁沒開成、中央是空的:才回置中,只換一次", r[2].flips === "true" && r[2].layout === "solo", r[2]); }); }
t("置中時對話欄不收合、不寫 ws_layout", /function paneToggle\(key, off\) \{\n  if \(key === "chat" && typeof frSolo === "function" && frSolo\(\)\) return;/.test(app));
t("付款接續:成功的兩個點都通知、付款頁開與收、結果出來都接(不另帶 cu,框照一般畫)", (p3.match(/if \(typeof frPlanPaid === "function"\) frPlanPaid\(\);/g) || []).length === 2
  && /p3WaitCard\(card\);\n  if \(typeof frPayWait === "function"\) frPayWait\(card\);/.test(p3) && /if \(typeof frPayDrop === "function"\) frPayDrop\(\); \}/.test(p3)
  && /P3\.wait = null;\n  if \(typeof frPayResult === "function"\) frPayResult\(res\);/.test(p3) && /p3OpenAgent\(b, null, "first_run"\)/.test(rsrc) && !/onPaid/.test(rsrc));
t("付款後自動裝先過 libTurnFree(Wei 11-09;§17-1 預設不例外),登入接續不查", /if \(!libTurnFree\(eng, b, thr, LIB_TURN_EST\)\) \{ frPaintActs\(\); return false; \}\s*\n\s*return frInstall\(true\);/.test(rsrc)
  && !/libTurnFree/.test(rsrc.slice(rsrc.indexOf("async function frLogin"), rsrc.indexOf("function frLoginCancel"))));
t("方案框收掉時叫 frPayBoxClosed;不再看主鈕點擊(只認非 stay 的框腳那一下)", /onCancel: \(\) => \{ if \(P3\.cuBox === cu\) P3\.cuBox = null; if \(typeof frPayBoxClosed === "function"\) frPayBoxClosed\(\); \} \}\);/.test(p3)
  && !/#del-ok/.test(rsrc) && !/\.ok = true/.test(rsrc) && /closest\("#del-link"\)\) \{ it\.link = true; setTimeout\(\(\) => \{ it\.link = false; \}, 0\); \}/.test(rsrc));
t("首開送出全在原對話(不經 csAway,不然有標題時另開新對話、旗標對不上);沒點子那兩顆也走 frSend", !/csSendAway|csAway\(/.test(rsrc) && /ok = await \(auto \? submitMessage\(msg, \{ viewing: \{ env: "local" \}, src: "auto" \}\) : submitMessage\(msg, \{ viewing: \{ env: "local" \}, src: "button" \}\)\);/.test(rsrc)
  && /FR\.sid = sid;\n  return frSend\(msg, value, false\);/.test(rsrc) && /await frSendHere\(sid, msg, value\)/.test(rsrc));
t("上網找進門就同步鎖、鈕的指紋含鎖", /if \(FR\.busy \|\| FR\.sending \|\| FR\.web \|\| FR\.phase !== "shown"\) return;[\s\S]{0,200}FR\.web = true; frPaintActs\(\);/.test(rsrc) && /FR\.busy, FR\.sending, FR\.web\]\);/.test(rsrc));
t("上網找先重問瀏覽器開關再判", /await libIdeaSync\(\);[^\n]*\n\s*if \(!LIB\.brOn\)/.test(rsrc));
t("fr_shown 等帳號狀態回來才送", /if \(FR\.shownSent \|\| FR\.phase === "idle" \|\| FR\.phase === "wait" \|\| !FR\.btnK \|\| \(hasToken && acct === null\)\) return;/.test(rsrc));
t("開關問 public_tiers 最多等 AB_WAIT_MS(同首開 A/B)", /return FR\.confOf\(await Promise\.race\(\[publicTiers\(false\), new Promise\(\(r\) => \{ const t = setTimeout\(\(\) => r\(null\), AB_WAIT_MS\);/.test(main));
t("<first-run-none/> 串流中先藏、收尾剝掉", /"<first-run-none\/>", "<answers"\];/.test(app) && /text\.split\("<first-run-none\/>"\)\.join\(""\)/.test(app));
t("開關開著:第二步不分 A／B 用 B 組題目與次鈕,尾註換 fr.foot", /const MKT_FR_COPY = \{ "cn-mkt-q": "abfr\.q", "cn-mkt-foot": "fr\.foot", "cn-mkt-skip": "abfr\.type" \};/.test(market));
t("重新打開付款頁叫 p3Reopen、不付了叫 p3WaitDrop,不重開框", /p3Reopen\(e\.currentTarget\)/.test(rsrc) && /p3WaitDrop\(\)/.test(rsrc) && (rsrc.match(/p3OpenAgent\(/g) || []).length === 1);
t("web:* 對話不出綁卡卡片(外殼那道;runtime 另擋兩個來源)", /if \(typeof frNoDataCard === "function" && frNoDataCard\(\)\) return;/.test(app) && app.indexOf("frNoDataCard()") > app.indexOf("function maybeDataCard"));
t("first_run_none chunk:先收著,回合結束畫兩顆", /c\.type === "first_run_none"[\s\S]{0,80}frNoneChunk\(\)/.test(app) && /if \(typeof frTurnEnd === "function"\) frTurnEnd\(!stopped && !faulted, rt\);/.test(app));
t("送出的那一句是泡泡全文;官方帶 official:<id> 與退回句(lib.msgLocal 只在這裡)、上網找帶 web:<市場> 不帶退回句", /frSend\(t\("fr\.me", \{ name: s\.title \}\), "official:" \+ id, resumed, plain\)/.test(rsrc)
  && /const plain = libMsg\(s, t\("lib\.msgLocal"\)\);/.test(rsrc) && (rsrc.match(/lib\.msgLocal/g) || []).length === 1 && /frSend\(t\("fr\.webMsg\." \+ mkt\), "web:" \+ mkt, false\)/.test(rsrc));
t("旗標先寫再送;送不出去就清", /if \(!plain\) \{ if \(\(await frFlagSet\(value\)\) !== true\) \{ await frFlagSet\(null\); return false; \} \}\n  else \{[\s\S]{0,300}\n  \}\n  FR\.sending = true;[\s\S]{0,200}submitMessage[\s\S]{0,200}if \(!ok\) \{ await frFlagSet\(null\);/.test(rsrc));
[[{ hasBacktest: false, flagOk: true }, "first_run", "本機沒回測、旗標寫進去 → 首開那句帶旗標"],
  [{ hasBacktest: true, flagOk: true }, "plain", "本機已有回測(別條對話做的)→ 一般策略庫安裝句"],
  [{ hasBacktest: false, flagOk: false }, "plain", "旗標寫不進去 → 一般策略庫安裝句"],
  [{ hasBacktest: false, flagOk: undefined }, "plain", "寫入回的不是 true → 一般策略庫安裝句"],
].forEach(([o, want, label]) => t("安裝句:" + label, P.frInstallMsg(o) === want, P.frInstallMsg(o)));

/* ── 付款接續、送出:從原文切出函式,假的 FR／P3／計時器實跑(行為,不比字面) ── */
const fnOf = (name) => {
  let i = rsrc.indexOf("function " + name + "(");
  if (i < 0) throw new Error("no " + name);
  if (rsrc.slice(i - 6, i) === "async ") i -= 6;
  let j = rsrc.indexOf("{", rsrc.indexOf(")", i)), d = 0;
  for (let k = j; k < rsrc.length; k++) { if (rsrc[k] === "{") d++; else if (rsrc[k] === "}" && --d === 0) return rsrc.slice(i, k + 1); }
  throw new Error("unbalanced " + name);
};
const lineOf = (re) => { const m = rsrc.match(re); if (!m) throw new Error("no " + re); return m[0]; };
const PAY_FNS = ["frPayShow", "frPayClear", "frPayBoxClosed", "frPayWait", "frPayDrop", "frPayResult", "frSent", "frChangeSent", "frChangeShown", "frPhSync", "frAuthTick", "frAuthNew", "frSend", "frPlanPaid", "frWebGo", "frRepaint"];
const payKit = () => new Function("frInstallMsg", `
  let FR, P3, sessionId, hasToken, RP, CS, scrimOpen = false, flagOk = true, running = false, csTitle = "";
  let trk = []; const trackEvent = (e, p) => trk.push([e, p]);
  const ev = [], flags = [], sent = [], sids = [], flagSids = [], told = [], timers = [];
  const FR_INTENT_MS = 30 * 60000, FR_PAY_POLL_MS = 5000, FR_PAY_WAIT_MS = 60000;
  const window = { blave: { accountStatus: () => new Promise(() => {}), trackEvent: () => {} } }, hasData = () => false, acctSet = () => {};
  const cur = "apikey", acct = null, LIB = { brOn: true }, t = (k) => k, LANG = "zh";
  const frPaintActs = () => {}, frNone = () => {}, frResume = (r) => ev.push(r), tabShow = (T) => { CS.cur = T; }, busySendTell = () => told.push(1);
  const $ = (id) => (id === "del-scrim" ? { hidden: !scrimOpen } : null);
  const setTimeout = (fn) => { timers.push(fn); return timers.length; }, clearTimeout = () => {};
  const frFlagSet = async (v) => { flags.push(v); flagSids.push(FR.sid); return v === null ? true : flagOk; };
  const submitMessage = async (msg) => { sent.push(msg); sids.push(CS.cur && CS.cur.sid); return true; };
  // 同 chattabs.js csSendAway:先 csAway,那條有標題就另開新對話(這裡只為了突變成舊寫法時會紅)
  const csSendAway = async (msg) => { if (csTitle) CS.cur = { sid: "new" }; return submitMessage(msg); };
  ${lineOf(/const frPayLive = [^\n]*/)}
  ${PAY_FNS.map(fnOf).join("\n")}
  const step = () => timers.splice(0).forEach((f) => f()), run = () => { for (let i = 0; i < 20 && timers.length; i++) step(); };
  return { ev, flags, sent, sids, flagSids, told, run, step,
    init(o) { FR = o.FR; P3 = o.P3; sessionId = o.sid || null; hasToken = o.tok !== false; RP = o.RP || { list: [] }; CS = o.CS || null; scrimOpen = !!o.scrim; flagOk = o.flagOk !== false; trk = o.track || []; },
    set(k, v) { if (k === "running") running = v; if (k === "title") csTitle = v; if (k === "scrim") scrimOpen = v; if (k === "tok") hasToken = v; if (k === "sid") sessionId = v; },
    get FR() { return FR; }, ${PAY_FNS.join(", ")} };`)(P.frInstallMsg);
const frSt = (o) => ({ phase: "shown", sid: "s1", gen: 0, tok: true, sending: false, login: null, flag: null, payT: 0, pay: { id: 102, sid: "s1", gen: 0, at: Date.now(), wait: false }, ...o });
const card = () => ({ el: { hidden: false } });
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: { tier: "agent" } }, sid: "s1" });
  const took = K.frPayWait(c), hid = c.el.hidden;
  K.frSent(); K.frPayResult({ status: "fail" });
  t("P1-1:等待中途在那條對話送一句 → 等待行放回來、意圖清掉,之後的付款結果看得到", took && hid && !c.el.hidden && K.FR.pay === null && K.FR.phase === "gone", { took, hid, now: c.el.hidden }); }
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: { tier: "agent" } } });
  K.frPayWait(c); K.set("tok", false); K.frAuthTick();
  t("P1-1:等待中途登出 → 等待行放回來、換一代", !c.el.hidden && K.FR.pay === null && K.FR.gen === 1); }
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: { tier: "agent" } } });
  K.frPayWait(c); K.frAuthTick(); const kept = K.FR.pay !== null; K.frAuthNew();
  t("P2-4:登入布林沒翻也算換人 —— 登入成功(oauthStart)就換一代、意圖作廢、等待行放回來", kept && !c.el.hidden && K.FR.pay === null && K.FR.gen === 1); }
t("P2-4:oauthStart 成功後叫 frAuthNew(所有登入都走那裡)", /const r = await window\.blave\.startOAuth\(lang, intent\);\n  if \(typeof frAuthNew === "function"\) frAuthNew\(\);/.test(app));
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: { tier: "agent" } } });
  K.frPayWait(c); K.frPayResult({ status: "fail" });
  t("付款結果出來:等待行露出、意圖留著、記 pay.fail", !c.el.hidden && K.FR.pay !== null && K.FR.pay.wait === false && K.ev.join() === "pay.fail"); }
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: { tier: "pro" } } });
  const took = K.frPayWait(c); K.frPayDrop();
  t("P2-2:加購主機、補差額的等待行不接(判準同 p3CuBoxPaid 那處);那張收掉也不動首開意圖", !took && !c.el.hidden && K.FR.pay !== null && K.ev.length === 0); }
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: {} } });
  t("P2-2:舊記號沒有 tier 的算 Blave AI 方案,照接", K.frPayWait(c) && c.el.hidden); }
{ const K = payKit(), c1 = card(), c2 = card(), P3 = { wait: { tier: "agent" } }; K.init({ FR: frSt(), P3 });
  K.frPayWait(c1); P3.wait = { tier: "pro" }; const took = K.frPayWait(c2);
  t("P2-2:加購那張換掉我們接的等待行 → 卡上兩顆收掉(不再操作到加購單)", !took && K.FR.pay.wait === false && !c1.el.hidden && !c2.el.hidden); }
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: { tier: "agent" } } });
  K.frPayWait(c); K.frPayDrop();
  t("付款頁過期:我們接的那張 → 記 pay.timeout、清意圖", K.ev.join() === "pay.timeout" && K.FR.pay === null && !c.el.hidden); }
{ const K = payKit(); K.init({ FR: frSt(), P3: { wait: null, busy: false } });
  K.frPayBoxClosed(); K.run();
  t("P2-3:沒按主鈕就關框 → 清意圖", K.FR.pay === null); }
{ const K = payKit(), P3 = { wait: null, busy: true }; K.init({ FR: frSt(), P3 });
  K.frPayBoxClosed(); K.step(); const busyKept = K.FR.pay !== null;
  P3.busy = false; K.set("scrim", true); K.step(); const boxKept = K.FR.pay !== null;
  K.set("scrim", false); K.step();
  t("P2-3:按了主鈕(付款中)、之後報價失敗或重問的框按✕ → 框都收了才清意圖(不再因按過主鈕就永久留著)", busyKept && boxKept && K.FR.pay === null); }
{ const K = payKit(), c = card(), P3 = { wait: null, busy: false }; K.init({ FR: frSt(), P3 });
  K.frPayBoxClosed(); P3.wait = { tier: "agent" }; K.frPayWait(c); K.run();
  t("P2-3:按主鈕開了付款頁(關框後接著 p3WaitStart)→ 意圖留著", K.FR.pay !== null && K.FR.pay.wait === true); }
{ const K = payKit(); K.init({ FR: frSt(), P3: { wait: null, busy: false } });
  K.frPlanPaid(); K.frPayBoxClosed(); K.step(); K.step();
  t("P2-3:框內付成功或已有方案(重查先開始、正在等帳號狀態)後關框 → 意圖留著", K.FR.pay !== null); }
{ const K = payKit(); K.init({ FR: frSt(), P3: { wait: null, busy: false } });
  K.FR.pay.link = true; K.frPayBoxClosed(); K.run();
  t("P2-3:框腳〔用加密貨幣轉帳〕那一下的關框不算放棄", K.FR.pay !== null); }
let asyncRan = 0;
const T1 = { sid: "s1", closed: false, dead: false }, CS1 = { tabs: new Map([["s1", T1]]), cur: T1 };
[[{ list: [] }, true, "fr.me", ["official:102"], "本機沒回測、旗標寫進去 → 送首開那句、帶旗標"],
  [{ list: [{ hasBacktest: true }] }, true, "plain", [null], "本機已有回測 → 不寫旗標(寫 null)、送一般安裝句"],
  [{ list: [] }, false, "plain", ["official:102", null], "旗標寫不進去 → 清掉、送一般安裝句"],
].forEach(([RP, flagOk, want, flags, label]) => {
  const K = payKit(); K.init({ FR: frSt(), P3: {}, RP, CS: CS1, flagOk });
  K.frSend("fr.me", "official:102", false, "plain").then((ok) => { asyncRan++; t("P2-5:" + label, ok && K.sent.join() === want && JSON.stringify(K.flags) === JSON.stringify(flags), { sent: K.sent, flags: K.flags }); });
});
{ const K = payKit(); K.init({ FR: frSt(), P3: {}, RP: { list: [{ hasBacktest: true }] }, CS: CS1 });
  K.frSend("web", "web:crypto", false).then(() => { asyncRan++; t("上網找那條不帶退回句:照寫旗標照送", K.sent.join() === "web" && JSON.stringify(K.flags) === '["web:crypto"]'); }); }
{ const T0 = { sid: "s0" }, K = payKit(); K.init({ FR: frSt(), P3: {}, CS: { tabs: new Map([["s1", T1]]), cur: T0 } }); K.set("title", "已有標題");
  K.frSend("fr.me", "official:102", false, "plain").then((ok) => { asyncRan++; t("R-1:失敗後重按、那條已有標題 → 在卡那條送,送出的 sid 等於旗標的 sid(不另開新對話)", ok && K.sids.join() === "s1" && K.flagSids[0] === "s1" && K.flags[0] === "official:102", { sids: K.sids, flagSids: K.flagSids }); }); }
{ const K = payKit(); K.init({ FR: frSt(), P3: {}, CS: { tabs: new Map([["s1", T1]]), cur: T1 } }); K.set("running", true);
  K.frSend("fr.me", "official:102", false, "plain").then((ok) => { asyncRan++; t("R-1:那條還在跑 → 講原因、不送、不寫旗標", !ok && K.told.length === 1 && K.sent.length === 0 && K.flags.length === 0); }); }
{ const K = payKit(); K.init({ FR: frSt(), P3: {}, CS: CS1, flagOk: false });
  K.frSend("web", "web:crypto", false).then((ok) => { asyncRan++; t("上網找旗標寫不進去 → 清掉、不送(送出去只是一般回合)", !ok && K.sent.length === 0 && JSON.stringify(K.flags) === '["web:crypto",null]'); }); }
{ const K = payKit(), c = card(); K.init({ FR: frSt(), P3: { wait: { tier: "agent" } }, CS: CS1 });
  K.frPayWait(c); K.FR.sending = false;
  K.frWebGo(null, "crypto").then(() => { asyncRan++; t("P1-1:付款頁開著時按次鈕送出上網找 → 等待行放回來、意圖清掉(新的一句)", K.sent.join() === "fr.webMsg.crypto" && !c.el.hidden && K.FR.pay === null && K.FR.phase === "sent", { sent: K.sent, hid: c.el.hidden }); }); }
{ const K = payKit(), c = card(); K.init({ FR: frSt({ el: {} }), P3: { wait: { tier: "agent" } }, CS: { tabs: new Map(), cur: null } });
  K.frPayWait(c); K.frRepaint();
  t("P1-1:卡那條對話關掉 → 等待行放回來、意圖清掉", !c.el.hidden && K.FR.pay === null && K.FR.phase === "gone"); }
t("P1-1:官方那句送出成功也收意圖(卡上兩顆跟著收)", /FR\.phase = "sent"; frPayClear\(\);/.test(rsrc.slice(rsrc.indexOf("async function frInstall"), rsrc.indexOf("/* ── 登入接續"))));
t("清意圖只有 frPayClear 一處(先放回等待行)", (rsrc.match(/FR\.pay = null/g) || []).length === 1 && /function frPayClear\(\) \{ frPayShow\(\); FR\.pay = null; \}/.test(rsrc));

t("index.html 載入 firstrun.css 與 firstrun.js(接在 answers.js 之後;userdata.js → welcome.js 與最後四支的順序不動)", /<link rel="stylesheet" href="firstrun\.css">/.test(read(path.join(R, "index.html"))) && /<script src="answers\.js"><\/script>\n<script src="firstrun\.js"><\/script>/.test(read(path.join(R, "index.html"))));
const css = read(path.join(R, "firstrun.css"));
t("置中 CSS:中央欄只留頂列(首頁鈕與視角切換器還按得到)、分隔線與細軌不畫,內容 640 置中;只用 token", /html\.fr-solo \.pane-main > :not\(\.tb\), html\.fr-solo #div-chat, html\.fr-solo #chat-strip \{ display: none; \}/.test(css) && !/html\.fr-solo \.pane-main[, ][^{]*\{ display: none/.test(css.replace("html.fr-solo .pane-main > :not(.tb)", "")) && /max-width: 640px/.test(css) && !/#[0-9a-fA-F]{3,6}\b/.test(css) && !/\d+ms\b/.test(css));
t("滑動用 --motion-travel、減少動態直接到位", /transform var\(--motion-travel\) var\(--ease-standard\)/.test(rsrc) && /if \(!pane \|\| reducedMotion\(\)\) return;/.test(rsrc));

/* ── 埋點 ── */
const TM = require(path.join(SH, "telemetry.js")), tmSrc = read(path.join(SH, "telemetry.js"));
const FRE = { fr_shown: ["k", ["crypto", "twstock", "usstock", "txf"].flatMap((m) => ["install", "login", "trial", "plan", "repay", "pending"].map((x) => m + "." + x))],
  fr_click: ["at", ["main", "web", "own"]], fr_resume: ["r", ["login", "pay"].flatMap((k) => ["done", "cancel", "timeout", "fail", "held"].map((x) => k + "." + x))],
  fr_backtest: ["src", ["official", "web", "scratch"]], fr_dock: ["via", ["open", "nav", "lib", "web"]],
  fr_change: ["n", ["1", "2", "typed"]], fr_compare: ["r", ["better", "worse", "same", "mixed"]] };
t("七個 fr_*:一個屬性、值逐序照 spec §12、16 字以內、不用 :", Object.keys(FRE).every((e) => JSON.stringify(TM.EVENTS[e]) === JSON.stringify({ [FRE[e][0]]: FRE[e][1] }) && FRE[e][1].every((v) => v.length <= 16 && !v.includes(":"))));
t("ONCE:fr_shown／fr_backtest／fr_dock;DAILY:fr_click／fr_resume／fr_change／fr_compare", ["fr_shown", "fr_backtest", "fr_dock"].every((e) => new RegExp('const ONCE = \\[[^\\]]*"' + e + '"').test(tmSrc)) && ["fr_click", "fr_resume", "fr_change", "fr_compare"].every((e) => new RegExp('const DAILY = \\[[^\\]]*"' + e + '"').test(tmSrc)));
t("畫面送六個、fr_backtest 只有主行程送", ["fr_shown", "fr_click", "fr_resume", "fr_dock", "fr_change", "fr_compare"].every((e) => TM.FROM_RENDERER.includes(e)) && !TM.FROM_RENDERER.includes("fr_backtest") && !/trackEvent\("fr_backtest"/.test(rsrc));
t("idea_sent 加 first_run、plan_box 加 first_run", TM.EVENTS.idea_sent.from.includes("first_run") && TM.EVENTS.plan_box.from.includes("first_run"));
{ const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
  if (!fs.existsSync(apiPy)) console.log("SKIP  api 端 fr_* 比對(BLAVE_API_DIR 沒指到 api)");
  else { const api = read(apiPy);
    const vals = (ev) => { const i = api.indexOf('"' + ev + '": {"props"'); return i < 0 ? null : api.slice(i, api.indexOf("\n", i)); };
    t("api 的 fr_click／fr_backtest／fr_dock／fr_change／fr_compare 值逐序同外殼、once 對", ["fr_click", "fr_backtest", "fr_dock", "fr_change", "fr_compare"].every((e) => { const l = vals(e); return !!l && l.includes("(" + FRE[e][1].map((v) => '"' + v + '"').join(", ") + ")") && l.includes('"once": ' + (["fr_backtest", "fr_dock"].includes(e) ? "True" : "False")); }));
    t("api 的 fr_shown／fr_resume 用同一組市場×狀態、接續×結果展開", /"fr_shown": \{"props": \{"k": tuple\(f"\{m\}\.\{b\}" for m in \("crypto", "twstock", "usstock", "txf"\)\s*for b in \("install", "login", "trial", "plan", "repay", "pending"\)\)\}, "once": True\}/.test(api)
      && /"fr_resume": \{"props": \{"r": tuple\(f"\{k\}\.\{r\}" for k in \("login", "pay"\) for r in \("done", "cancel", "timeout", "fail", "held"\)\)\}, "once": False\}/.test(api)); } }

/* ── 字串 ── */
const po = (lang) => { const m = new Map(); const s = read(path.join(SH, "i18n", lang + ".po")); for (const x of s.matchAll(/^msgid "([^"]+)"\nmsgstr "((?:[^"\\]|\\.)*)"/gm)) m.set(x[1], x[2]); return m; };
const zh = po("zh"), en = po("en"), used = [...new Set([...rsrc.matchAll(/t\("(fr\.[a-zA-Z.]+)"/g)].map((m) => m[1]))];
const CMP_KEYS = ["same", "hs", "hf", "fs", "hd", "ls", "lf", "fd", "ld", "xlf", "xfd", "xld", "flat", "loss", "sym"].map((k) => "fr.cmp." + k).concat("fr.ph");
const dyn = ["fr.webMsg.crypto", "fr.webMsg.twstock", "fr.webMsg.txf", "fr.scratchMsg.crypto", "fr.scratchMsg.twstock", "fr.scratchMsg.txf", "fr.needOutNoNum", "fr.trialNoNum", "fr.trial", "fr.needOut", "fr.need", "fr.goIn", "fr.plan", "fr.pending", "fr.foot", "fr.ask", "fr.ask2", "fr.ask3", ...CMP_KEYS];
const all = [...new Set(used.concat(dyn))].filter((k) => !k.endsWith("."));
t("fr.* 兩語都有(含組出來的 key)", all.every((k) => zh.has(k) && en.has(k)), all.filter((k) => !zh.has(k) || !en.has(k)));
const BANNED = ["好策略", "推薦你用", "精選", "已驗證", "保證", "免費", "馬上", "幾秒", "改得更好", "AI 幫你挑", "下單不經 AI", "Supertrend", "FinMind", "TradingView"];
t("fr.* 不出現 §15 的禁字", [...zh].filter(([k]) => k.startsWith("fr.")).every(([, v]) => BANNED.every((w) => !v.includes(w))));
t("上網找的三句逐字照 spec §6 表", zh.get("fr.webMsg.crypto") === "我想做加密貨幣策略，上網幫我找 3 個只看 K 線的點子。" && en.get("fr.webMsg.txf") === "I want a TAIEX futures strategy. Find me 3 ideas online using daily bars only, no day trading.");
{ const say = (d, v, a) => P.frCmpKeys(d).map((k) => zh.get(k).split("{v}").join(v).split("{a}").join(a)).join(""), Y = zh.get("fr.cmp.you");
  t("並排那句逐字照 spec §8:持平、較好、互有高低、改差了", say({ key: "same", r: "same" }, Y, "年化") === "兩版差不多。" && say({ key: "hs", r: "better" }, Y, "年化") === "你的版本年化較高，最大回撤也較淺。"
    && say({ key: "ls", r: "mixed" }, Y, "年化") === "你的版本最大回撤較淺，但年化較低。" && say({ key: "ld", r: "worse" }, Y, "年化") === "這次改差了：年化較低，最大回撤也較深。");
  t("並排那句:不到一年寫報酬、兩版都虧補一句、沒有交易另一句、算不出來不寫句子", say({ key: "lf", r: "worse", loss: true }, Y, "報酬") === "這次改差了：報酬較低，最大回撤差不多。兩版都是虧的。"
    && say({ key: null, r: null }, Y, "年化") === "");
  const T2 = (m) => (k, vars) => Object.entries(vars || {}).reduce((x, [n, v]) => x.split("{" + n + "}").join(v), m.get(k)), V21 = { v: "v2", v0: "v1" };
  t("沒有交易:點名是哪一版(改的那版／原版／同一支的 v2、v1),中英都對", P.frCmpLine({ flat: "mine", sym: true }, null, T2(zh), "") === "你的版本這段期間沒有交易，沒辦法比。" && P.frCmpLine({ flat: "orig" }, null, T2(zh), "") === "原版這段期間沒有交易，沒辦法比。"
    && P.frCmpLine({ flat: "mine" }, V21, T2(zh), "") === "v2 這段期間沒有交易，沒辦法比。" && P.frCmpLine({ flat: "orig" }, V21, T2(zh), "") === "v1 這段期間沒有交易，沒辦法比。"
    && P.frCmpLine({ flat: "orig" }, null, T2(en), " ") === "The original made no trades in this period, so there's nothing to compare.");
  t("換個改法？與文字鈕:改差了、或改的那版沒交易;原版沒交易不算", P.frCmpBad({ r: "worse", flat: false }) && P.frCmpBad({ r: null, flat: "mine" }) && !P.frCmpBad({ r: null, flat: "orig" }) && !P.frCmpBad({ r: "mixed", flat: false }));
  t("標的不同的英文(designer 定稿)", en.get("fr.cmp.sym") === "Different symbols, so this is only a rough comparison.");
  t("換了標的:不寫「改差了」、補「標的不同，只能參考。」", ["lf", "fd", "ld"].every((k) => { const s = say({ key: k, r: "worse", sym: true }, Y, "年化"); return !s.includes("改差") && s.startsWith("你的版本") && s.endsWith("標的不同，只能參考。"); })
    && ["lf", "fd", "ld"].every((k) => !/worse/.test(en.get("fr.cmp.x" + k))));
  t("並排的字不說進步、更好的策略", [...zh].filter(([k]) => k.startsWith("fr.cmp.")).every(([, v]) => !/進步|更好/.test(v)) && [...en].filter(([k]) => k.startsWith("fr.cmp.")).every(([, v]) => !/improve|better/i.test(v))); }
{ const c = { src: "official:102", strategy: "sol", version: 1 }, it2 = ["換成 BTC", "只做多，不做空"];
  t("改法鈕的 chunk:剛好兩句、來源與版號合法才收", !!P.frChangeOf(c, it2, "s1") && P.frChangeOf(c, null, "s1") === null && P.frChangeOf(c, ["a"], "s1") === null && P.frChangeOf({ ...c, src: "x" }, it2, "s1") === null
    && P.frChangeOf({ ...c, version: "1" }, it2, "s1") === null && P.frChangeOf({ ...c, strategy: 1 }, it2, "s1") === null);
  { const take = (conf) => { const FR = { conf, chP: undefined, cmpP: undefined };
      new Function("FR", "c", "it2", `const sessionId = "s1", ansPick = () => it2, frChangeOf = () => "kept"; ${fnOf("frChangeChunk")}\n frChangeChunk({ ...c, type: "first_change" });`)(FR, c, it2); return FR.chP; };
    t("開關關掉之後:還帶著首開旗標的人也不畫改法鈕;開著、問不到照畫", take({ on: false }) === null && take({ on: true }) === "kept" && take(null) === "kept" && take(undefined) === "kept"); }
  const p2 = P.frPlot2([[0, 1], [1, 2]], [[0, 1], [0.5, 4], [1, 0.5]], 300, 96);
  t("兩條曲線共用縱軸、橫軸照日期;有非正值 → null", p2.pts[0].split(" ").length === 2 && p2.pts[1].split(" ")[2] === "300,92" && p2.pts[0].split(" ")[0] === "0," + p2.one && p2.pts[1].split(" ")[1] === "150,4" && P.frPlot2([[0, 1], [1, 0]], [[0, 1], [1, 1]], 300, 96) === null, p2); }
{ const K = payKit(), ev = [], c = { sid: "s1", src: "official:102", n: 0, el: { hidden: false, gone: false, remove() { this.gone = true; } } };
  K.init({ FR: frSt({ phase: "sent", ch: c }), P3: {}, sid: "s1", track: ev });
  K.frSent("official:102:2");
  t("按改法鈕:記第幾顆、鈕先藏著", c.n === 2 && c.el.hidden && !c.el.gone && K.FR.ch === c && JSON.stringify(ev) === '[["fr_change",{"n":"2"}]]', ev);
  c.n = 0; K.set("sid", "s2"); K.frSent(); t("別條對話送出:不動", K.FR.ch === c && ev.length === 1);
  K.set("sid", "s1"); K.frSent(); t("送了別的一句:記 typed、整組收掉", K.FR.ch === null && c.el.gone && JSON.stringify(ev[1]) === '["fr_change",{"n":"typed"}]', ev); }
{ const app2 = read(path.join(R, "app.js"));
  t("app.js:旗標只跟著那顆鈕(與它的〔再送一次〕)走,兩個 chunk 都接", /\.\.\.\(opts && opts\.firstChange \? \{ firstChange: opts\.firstChange \} : \{\}\)/.test(app2) && /frSent\(opts && opts\.firstChange\)/.test(app2)
    && /rec\.firstChange \? \{ firstChange: rec\.firstChange \} : \{\}/.test(app2) && /c\.type === "first_change" \|\| c\.type === "first_compare"/.test(app2)); }
/* 改版那一輪只留並排卡:真的 resTurnParts／resAdd 切出來跑,DOM 換成記錄 */
{ const rs = read(path.join(R, "results.js")), cut = (n) => { let i = rs.indexOf("function " + n + "("); if (rs.slice(i - 6, i) === "async ") i -= 6; return rs.slice(i, rs.indexOf("\n}", i) + 2); };
  const kit = (items) => new Function("items", `const saved = [], painted = [], RP = { list: [] }, host = {}, window = { blave: { saveTurnResults: (sid, x) => { saved.push(...x.items.map((i) => i.ref)); return Promise.resolve(); } } };
    const resStratItems = () => items, resScanFacts = async () => {}, resHostFor = () => host, resPaint = (h, l) => painted.push(l.map((i) => i.ref));
    ${rs.match(/const resHidden = [^\n]*/)[0]}\n${rs.match(/const resSame = [^\n]*/)[0]}\n${cut("resOrder")}\n${cut("resAdd")}\n${cut("resTurnParts")}
    return { saved, painted, resTurnParts };`)(items);
  const it = (ref, kind) => ({ kind: kind || "strategy", env: "local", ref, at: 1 }), rtOf = (cmp) => ({ sid: "s1", ts: 1, items: [], snapP: null, snap: new Map(), ready: null, cmp });
  const run = (name, list, cmp, painted, saved) => { const K = kit(list); K.resTurnParts(rtOf(cmp), Promise.resolve([it("rep", "report")].slice(0, list.length > 1 ? 1 : 0))).then(() => { asyncRan++; t(name, JSON.stringify(K.painted) === JSON.stringify(painted) && K.saved.join() === saved, { p: K.painted, s: K.saved }); }); };
  run("並排卡畫出來:那一支的結果卡不畫、別支與報告照畫、紀錄照存", [it("mine"), it("other")], Promise.resolve("mine"), [["other", "rep"]], "mine,other,rep");
  run("並排卡畫出來、這一輪只有那一支:一張都不畫、紀錄照存", [it("mine")], Promise.resolve("mine"), [], "mine");
  run("並排卡沒畫出來:結果卡照出", [it("mine")], Promise.resolve(null), [["mine"]], "mine");
  run("沒有並排卡的回合(第一張回測、一般回合):結果卡照舊", [it("mine")], undefined, [["mine"]], "mine"); }
/* frChangeEnd 交給結果卡的那個答案、「打開 v2」選到卡上那一版 */
{ const kit = (d, throws) => { const log = [], host = { isConnected: true, parentNode: {}, appendChild: (x) => log.push(x) };
    const K = new Function("log", "host", "d", "throws", `const FR = { chP: null, cmpP: { sid: "s1", strategy: "mine", version: 1 }, ch: { sid: "s1", src: "official:102", n: 1, used: [], el: null, base: { strategy: "o", version: 1 } } };
      const sessionId = "s1", turnAiBubbles = [host], window = { blave: { firstCompare: async () => d } }, trackEvent = () => {}, scrollChat = () => {}, frPhSync = () => {};
      const frCmpBad = ${rsrc.match(/const frCmpBad = ([^\n]*);/)[1]}; const frCmpCard = () => { if (throws) throw new Error("x"); return "card"; }, frChangePut = (h, k) => log.push(k);
      ${fnOf("frChangeEnd")}\n return { frChangeEnd };`)(log, host, d, throws), rt = {}; K.frChangeEnd(true, rt); return { log, rt }; };
  const run = (name, d, throws, want, log) => { const K = kit(d, throws); K.rt.cmp.then((x) => { asyncRan++; t(name, x === want && K.log.join() === log, { x, log: K.log }); }); };
  run("改完:並排卡畫出來 → 告訴結果卡是哪一支;改差了問「換個改法？」", { r: "worse", flat: false }, false, "mine", "card,fr.ask3");
  run("比不出來(null)→ 結果卡照出、照樣問還想改哪裡", null, false, null, "fr.ask2");
  run("並排卡畫的時候出錯 → 結果卡照出", { r: "better", flat: false }, true, null, "fr.ask2");
  const open = (n, S, opened) => { const picks = []; return new Function("picks", "S", "opened", `const brYield = () => {}, VS = { local: S }, frEnvLocal = () => true, resOpenStrat = async () => opened, verEntry = (s, n) => s.items.includes(n), verPick = (n) => picks.push(n);
      ${fnOf("frCmpOpen")}\n return frCmpOpen;`)(picks, S, opened)("web_st", n).then((r) => ({ r, picks })); };
  const S3 = { name: "web_st", data: { current: 3 }, items: [1, 2, 3] };
  Promise.all([open(2, S3, true), open(3, S3, true), open(null, S3, true), open(2, { ...S3, items: [3] }, true), open(2, S3, false)]).then((x) => { asyncRan++;
    t("〔打開 v2〕:目前是 v3 就選到 v2;就是目前版、官方另存的、那版已清掉、策略不在了都不選", JSON.stringify(x.map((y) => y.picks)) === "[[2],[],[],[],[]]" && x[4].r === false, x); }); }
{ const K = payKit(), c = { sid: "s1", el: { hidden: false, isConnected: true } }; K.init({ FR: frSt({ ch: c }), P3: {}, sid: "s1", CS: { cur: { sid: "s1" } } });
  const on = K.frChangeShown(); c.el.hidden = true; const hid = K.frChangeShown(); c.el.hidden = false; c.sid = "s2"; const other = K.frChangeShown(); K.FR.ch = null;
  t("提示字:眼前這條的改法鈕看得到才換;按下去、別條對話、收掉了都不換", on && !hid && !other && !K.frChangeShown());
  t("提示字只在 trade.js 的 phKey 決定,firstrun.js 不自己寫 placeholder;切對話時重算", /const phKey = !cloud \? \(typeof frChangeShown === "function" && frChangeShown\(\) \? "fr\.ph" : "ws\.placeholder"\) :/.test(read(path.join(R, "trade.js")))
    && !/\.placeholder/.test(rsrc) && /FR\.ch\) frPhSync\(\);/.test(read(path.join(R, "chattabs.js")))); }
t("隱私清單:首開兩句 step.7(卡片)、step.8(改法鈕與兩版比較)", /\["step", 8\]/.test(app) && ["priv.c.step.7", "priv.c.step.8"].every((k) => zh.has(k) && en.has(k)));

setTimeout(() => {
  t("非同步那幾條都有跑到(promise 卡住不會靜默略過)", asyncRan === 16 && laidRan === 1, [asyncRan, laidRan]);
  if (fails) { console.log(`\n${fails} FAILED`); process.exit(1); }
  console.log("\nall ok");
}, 200);
