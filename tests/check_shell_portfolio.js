// 策略組合頁(0.1.24;shell/renderer/portfolio.js + trade.js 的配置分頁、shell/daemon.js 的優化指令)。不起 Electron。
//   ① 優化與部位大小的純邏輯(選擇比對、資料不足、複利回撤、反推槓桿)
//   ② 台指期換合約:口數換算、兩步存檔、錯誤碼人話、總訊號部位的口數取整
//   ③ shell/daemon.js:manage_* 只在這台電腦開、形狀檢查、優化等 ack 的時間
//   ④ 設計 desktop-portfolio-spec §9.1 #15:沒連交易所存金額不開確認框;連 Binance 時台股列的實際是「—」;自動下單 › 部位沒有金額輸入框
//   ⑤ 部位大小(Wei 11-01):沒填不代填;填過就原樣,跑優化、換幣別、成員變動、沒序列都不變;重開(本機 localStorage、雲端 ui-prefs.json 綁 who)
// 跑法:node tests/check_shell_portfolio.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8"), psrc = fs.readFileSync(path.join(R, "portfolio.js"), "utf8"), html = fs.readFileSync(path.join(R, "index.html"), "utf8");
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || !info ? "" : "\n      " + info)); if (!c) red++; };
const J = JSON.stringify;
// 等被測程式走到那一步,不賭幾毫秒:機器忙時固定等待會比被測程式先結束,那支就假紅。等不到才走到逾時,紅留給後面的斷言
const until = async (cond, ms = 10000) => { const end = Date.now() + ms; while (!cond() && Date.now() < end) await new Promise((r) => setTimeout(r, 2)); };
const waiting = (ctx, w) => () => !!(ctx.TR.mg && ctx.TR.mg.wait && ctx.TR.mg.wait[w]);
const block = (s, a, b) => { const i = s.indexOf(a), j = s.indexOf(b); if (i < 0 || j < 0) throw new Error("找不到標記:" + a); return s.slice(i, j); };
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("no " + n); };

// ── ① 純邏輯 ──
const pp = block(psrc, "/* ── 純邏輯(", "/* ── 純邏輯到此");
ok("portfolio.js 的純邏輯區塊不碰 DOM", !/\bdocument\b|\$\(|window\./.test(pp.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "")));
const P = {}; vm.runInNewContext(pp.replace(/^const /gm, "var ") + "\nthis.out = { mgSameSel, mgShortDaysOf, mgFitParams, mgWeightPct, mpsSizingClean, mpsSeriesOf, mpsMddAt, mpsSolveLev, mpsLevFor, mgErrLine, mgBeatsOf, mpsSizeGap, mpsHistVolOf, mgSharpeText, mgPctText };", P);
const F = P.out;
// 0.1.30 文案:優化頁不出英文參數名與「Max DD」;暫停框開頭句不再叫人去選「暫停並關閉部位」(設計稽核 S3)
{ const raw = fs.readFileSync(path.join(R, "strings.js"), "utf8"), S = (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")");
  ok("優化頁:Sharpe／最大回撤用回測頁那組標籤(同網頁);方法框 lookback → 回看、錯誤句「回看天數」;資料不足句不出英文;自訂方法的參數名照舊 mono",
    S.zh["mg.paramLookback"] === "回看" && /^回看天數/.test(S.zh["mg.lookbackRange"]) && !("mg.maxDd" in S.zh)
    && ["mg.lookbackRange", "mg.short", "mg.shortTip"].every((k) => !/lookback/.test(S.zh[k]) && /回看/.test(S.zh[k]))
    && /k === "lookback" \? trEl\("label", "", t\("mg\.paramLookback"\)\) : trEl\("label", "mono", k\)/.test(cutF(psrc, "mgMethodFields")) && !/"Max DD"|stat\("Sharpe"/.test(psrc));
  ok("時光機原因句只留「轉出只做目前這一版。」(S2,同網頁):不重講橫幅已經寫的「正在看 vN」", S.zh["xp.why.tm"] === "轉出只做目前這一版。" && !/\{v\}/.test(S.en["xp.why.tm"]));
  ok("暫停框開頭句只講啟動可能已生效(S3):tr.stopAfterStartFlat 拿掉",
    !("tr.stopAfterStartFlat" in S.zh) && !("tr.stopAfterStartFlat" in S.en) && /function trStopAfterStartLead\(\) \{/.test(src) && !/stopAfterStartFlat/.test(src)); }
ok("移動窗格回測各指標的贏過:三個欄位各自取整;舊 workspace 只有 Sharpe 時另兩格不畫",
  J(F.mgBeatsOf({ managed_beats_pct_total_return: 61.4, managed_beats_pct_sharpe: 85.5, managed_beats_pct_max_drawdown: 12 })) === J({ ret: "61%", sharpe: "86%", mdd: "12%" })
  && J(F.mgBeatsOf({ managed_beats_pct_sharpe: 85 })) === J({ ret: null, sharpe: "85%", mdd: null }) && J(F.mgBeatsOf({})) === J({ ret: null, sharpe: null, mdd: null }));
ok("稽核 0127b1 P2-28／v027-integ2 P3-3:三格的 Sharpe 負值用 U+2212、先取整再判正負(-0.004 寫 0.00,不寫 −0.00);壞值 null",
  F.mgSharpeText(-0.5) === "\u22120.50" && F.mgSharpeText(-0.004) === "0.00" && F.mgSharpeText(-0.005) === "\u22120.01" && F.mgSharpeText(0) === "0.00" && F.mgSharpeText(1.234) === "1.23"
  && F.mgSharpeText(NaN) === null && F.mgSharpeText(null) === null && /stat\(t\("bt\.sharpe"\), mgSharpeText\(man\.sharpe\)/.test(psrc));
ok("報酬／Max DD 的百分比先取到兩位再判正負與上色:±0.004 寫 0.00%、v 0(不上色);壞值 null;三格都走 mgPctText",
  J([F.mgPctText(0.004), F.mgPctText(-0.004), F.mgPctText(-1.5), F.mgPctText(2), F.mgPctText(0.005)]) === J([{ s: "0.00%", v: 0 }, { s: "0.00%", v: 0 }, { s: "\u22121.50%", v: -1.5 }, { s: "+2.00%", v: 2 }, { s: "+0.01%", v: 0.01 }])
  && F.mgPctText(NaN) === null && F.mgPctText(undefined) === null
  && /stat\(t\("mg\.totalReturn"\), tr0 && tr0\.s, !tr0 \? "" : tr0\.v > 0 \? "buy" : tr0\.v < 0 \? "sell"/.test(psrc) && /stat\(t\("bt\.maxDrawdown"\), dd && dd\.s, dd && dd\.v < 0 \? "sell"/.test(psrc)
  && /mgPctText\(man\["total_return_%"\]\), dd = mgPctText\(man\["max_drawdown_%"\]\)/.test(psrc));
ok("內建方法「最佳化 Sharpe」有自己的介面字(不吃機器 display_name)", /name === MG_SHARPE\) return t\("mg\.sharpe"\)/.test(psrc) && /MG_SHARPE \? t\("mg\.sharpeDesc"\)/.test(psrc));
{ const prop = { members: ["b", "a"], allocator: null, params: { lookback: 180 } };
  ok("回看還沒填(null)時,同成員同方法的提案仍算這一組:權重是主機的現值,照畫;跑優化另外擋", F.mgSameSel({ members: ["a"], allocator: "slope", params: { lookback: 365 } }, ["a"], "slope", { lookback: null }));
  ok("選擇比對:成員順序不管、舊腳本的 allocator null = slope、走查窗雙方都釘住才比", F.mgSameSel(prop, ["a", "b"], "slope", { lookback: 180 }) && !F.mgSameSel(prop, ["a"], "slope", { lookback: 180 })
    && !F.mgSameSel(prop, ["a", "b"], "equal", {}) && !F.mgSameSel(prop, ["a", "b"], "slope", { lookback: 90 }) && F.mgSameSel({ members: ["a", "b"], allocator: "equal", lookback: 0 }, ["a", "b"], "equal", {})); }
ok("資料不足:從回測 log 尾抓歷史天數(不 anchor 行首);認不得 null", F.mgShortDaysOf("Traceback…\nValueError: insufficient history: 120 days <= lookback 365") === 120 && F.mgShortDaysOf("boom") === null);
ok("參數:只收方法宣告的 key、target_vol 永遠排除、現值在範圍內才沿用;回看天數沒值或不合法帶 365(Wei 11-17),其他參數 null、宣告值不當值代填", J(F.mgFitParams({ params: { lookback: 365, target_vol: 0.3, x: true } }, { lookback: 90, x: false, zz: 1 })) === J({ lookback: 90, x: false })
  && J(F.mgFitParams({ params: { lookback: 365 } }, { lookback: 5 })) === J({ lookback: 365 }) && J(F.mgFitParams({ params: { lookback: 365, s: "x" } }, null)) === J({ lookback: 365, s: null })
  && J(F.mgFitParams({ params: { lookback: 120 } }, {})) === J({ lookback: 365 }) && J(F.mgFitParams({ params: { s: "x" } }, {})) === J({ s: null }));
ok("權重 %:整數就整數、非整數留 1 位;壞值 null", F.mgWeightPct(0.25) === "25" && F.mgWeightPct(0.1234) === "12.3" && F.mgWeightPct(NaN) === null);
ok("部位大小設定清理:壞值回沒填(方法也是 null,不預選目標波動);投入資金沒記幣別或記壞了也是沒填,方法留著", J(F.mpsSizingClean({ fund: -1, method: "x", target: { vol: 12, mdd: "a" } })) === J({ fund: null, fundCcy: null, method: null, target: { vol: 12, mdd: null, lev: null } })
  && F.mpsSizingClean({ fund: 5, fundCcy: "TWD" }).fundCcy === "TWD" && J(["twd", "", 5, null, undefined].map((c) => { const s = F.mpsSizingClean({ fund: 5, fundCcy: c, method: "vol" }); return [s.fund, s.fundCcy, s.method, s.fundAsk]; })) === J([0, 0, 0, 0, 0].map(() => [null, null, "vol", true])) && !("fundAsk" in F.mpsSizingClean({ fund: 5, fundCcy: "TWD" })) && F.mpsSizingClean({ fund: 5, fundCcy: "TWD", fundAsk: true }).fundAsk === true && F.mpsSizingClean({ fundCcy: "TWD" }).fundCcy === null);
{ const r = [0.1, -0.2, 0.05, -0.1];
  ok("複利回撤:1× 序列 +10% −20% +5% −10% 的最深回撤 = 24.4%;淨值歸零以下 = 100", Math.abs(F.mpsMddAt(1, r) - 24.4) < 1e-9 && F.mpsMddAt(10, r) === 100);
  const L = F.mpsSolveLev(15, r);
  ok("反推槓桿:目標回撤 15% → 回撤真的落在 15%;到上限都達不到(或沒有回撤)回 null", L > 0 && Math.abs(F.mpsMddAt(L, r) - 15) < 1e-6 && F.mpsSolveLev(150, r) === null && F.mpsSolveLev(10, [0.01, 0.01]) === null);
  const prop = { ann_vol_pct: 20, port_returns: { r } };
  ok("隱含槓桿:目標波動 30% / 歷史 20% = 1.5×;固定槓桿照填;沒填 = null,不當 1×", F.mpsLevFor({ method: "vol", target: { vol: 30, mdd: null, lev: null } }, prop) === 1.5
    && F.mpsLevFor({ method: "lev", target: { vol: null, mdd: null, lev: 2 } }, prop) === 2 && F.mpsLevFor({ method: "vol", target: { vol: null, mdd: null, lev: null } }, prop) === null && F.mpsLevFor({ method: null, target: { vol: 30, mdd: null, lev: 2 } }, prop) === null);
  ok("主機沒有 port_returns(舊版)或序列有洞:最大回撤算不出來就是 null,不偷換成目標波動", F.mpsLevFor({ method: "mdd", target: { vol: 40, mdd: 15, lev: null } }, { ann_vol_pct: 20 }) === null && F.mpsSeriesOf({ port_returns: { r: [0.1, NaN] } }) === null); }
ok("部位大小攤在頁面上(spec portfolio-optimize-lite §2):設定鈕、它的摘要與部位大小框都拿掉(index.html 沒有 #mgs-scrim)",
  !/mpsChipParts|function mgSizeChip|function mgSizeOpen|mgsDraft|mg-size-btn/.test(psrc) && !/id="mgs-scrim"/.test(fs.readFileSync(path.join(R, "index.html"), "utf8")) && /function mgBuildPage\(box, blocked\)/.test(psrc));
{ const ctx = vm.createContext({}); vm.runInContext(cutF(src, "trHostOld") + "\nvar R = null; function trReport() { return R; }", ctx);
  const H = (r) => { ctx.R = r; return vm.runInContext("trHostOld()", ctx); };
  ok("主機版本較舊(同網頁 pfHostOld):訊號凍住、或 can_trade_portfolio 不是 true(缺席也算)才成立",
    H({ can_trade_portfolio: true }) === false && H({ can_trade_portfolio: true, signals_frozen: { since: 1, pending: [] } }) === true && H({}) === true && H({ can_trade_portfolio: false }) === true && H({ can_trade_portfolio: true, signals_frozen: null }) === false);
  ok("「還沒有訊號」與 Type C「下次執行後算出成分」在主機舊時改寫 po.hostOld;tr.noSignalYet 退場",
    /trHostOld\(\) \? t\("po\.hostOld"\) : t\("tr\.typecPending"\)/.test(src) && (src.match(/t\("po\.hostOld"\)/g) || []).length === 3 && !/tr\.noSignalYet/.test(src)); }
ok("錯誤只留最後一行、截 300 字", F.mgErrLine("a\nb\n\n") === "b" && F.mgErrLine("x".repeat(400)).length === 300);

// ── ② 台指期換合約(trade.js 純邏輯)──
const tp = block(src, "/* ── 純邏輯(", "/* ── 純邏輯到此");
const T = {}; vm.runInNewContext(tp.replace(/^const /gm, "var ") + "\nthis.out = { trCtConv, trCtConvStep, trCtSteps, trCtErrKey, trLotsTarget, trRoundLots };", T);
const C = T.out;
ok("換算:曝險不變、half-up(3 小台 → 1 大台;1 大台 → 4 小台 → 20 微台);不足一口就是 0、不補成 1(1 微台 → 0 大台);基準 0 就是 0", C.trCtConv(3 * 50, 200) === 1 && C.trCtConv(200, 50) === 4 && C.trCtConv(200, 10) === 20 && C.trCtConv(0, 200) === 0 && C.trCtConv(10, 200) === 0);
{ const ctStored = (n) => ({ a: "TXF", b: "TXF" })[n];
  const one = C.trCtSteps({ a: 4 }, { a: 1 }, { a: "MXF" }, ctStored), two = C.trCtSteps({ a: 6 }, { a: 1 }, { a: "MXF" }, ctStored);
  ok("兩步存檔:純換算的口數一步送(換合約 + 口數);改了口數就先送換算值、再送真正的口數(機器的曝險檢查)",
    J(one) === J([{ amounts: { a: 4 }, contracts: { a: "MXF" } }]) && J(two) === J([{ amounts: { a: 4 }, contracts: { a: "MXF" } }, { amounts: { a: 6 }, contracts: { a: "MXF" } }])
    && J(C.trCtSteps({ a: 3 }, { a: 1 }, null, ctStored)) === J([{ amounts: { a: 3 } }]) && J(C.trCtSteps({ a: 3 }, { a: 0 }, { a: "MXF" }, ctStored)) === J([{ amounts: { a: 3 }, contracts: { a: "MXF" } }])); }
ok("錯誤碼人話:需要更新(在跑 → 更新、沒在跑 → 先啟動)、曝險、等訊號、委託未回報、不是台指期;認不得 null",
  C.trCtErrKey("ValueError: CONTRACT_NEEDS_UPDATE: x", true) === "ct.errUpdate" && C.trCtErrKey("ValueError: CONTRACT_NEEDS_UPDATE: x", false) === "ct.errRun"
  && C.trCtErrKey("CONTRACT_EXPOSURE_MISMATCH") === "ct.errSplit" && C.trCtErrKey("ValueError: CONTRACT_GATED: y") === "ct.errGated" && C.trCtErrKey("CONTRACT_PARKED") === "ct.errParked"
  && C.trCtErrKey("ValueError: NOT_TXF_FAMILY: 「a」") === "ct.errNotTxf" && C.trCtErrKey("boom") === null);
ok("總訊號部位的口數目標先取整(同對帳器 half-up),跟原值不同才留原值", J(C.trLotsTarget(1.6)) === J({ lots: 2, raw: 1.6 }) && J(C.trLotsTarget(2)) === J({ lots: 2, raw: null }) && J(C.trLotsTarget(-0.5)) === J({ lots: -1, raw: -0.5 }) && C.trLotsTarget(0.4).lots === 0);
ok("下拉只看 can_switch_contract(下單停著也可能是 true,契約 §7);換倉中帶 halted、record_unreadable 那一列在表上講一句",
  /function trCtGate\(n\) \{ return !!trCtStored\(n\) && !trCtPend\(\) && \(trReport\(\) \|\| \{\}\)\.can_switch_contract === true; \}/.test(src) && /halted: "ct\.rollHalted"/.test(src) && /x\.state === "record_unreadable"/.test(src));

// ── ③ daemon.js ──
const { UI_COMMANDS, argsOk } = require(path.join(__dirname, "..", "shell", "daemon.js"));
const good = { members: ["a", "b"], allocator: null, params: { lookback: 180, x: true, s: "k" } };
ok("manage_* 兩個視角都開:在 UI_COMMANDS(= api 的雲端白名單 CLOUD_COMMANDS)", ["manage_optimize", "manage_backtest", "manage_cancel"].every((c) => UI_COMMANDS.has(c)));
ok("manage_optimize / manage_backtest 形狀:剛好三欄、成員 1–64 不重複不帶路徑字元、allocator null 或目錄名、params 有限值;manage_cancel 不收參數",
  argsOk("manage_optimize", good) && argsOk("manage_backtest", { ...good, allocator: "my_alloc" }) && argsOk("manage_cancel", {})
  && !argsOk("manage_optimize", { members: [], allocator: null, params: {} }) && !argsOk("manage_optimize", { members: ["a", "a"], allocator: null, params: {} })
  && !argsOk("manage_optimize", { members: ["../x"], allocator: null, params: {} }) && !argsOk("manage_optimize", { members: ["a b"], allocator: null, params: {} })
  && !argsOk("manage_optimize", { ...good, allocator: "bad name" }) && !argsOk("manage_optimize", { ...good, params: { lookback: Infinity } })
  && !argsOk("manage_optimize", { ...good, extra: 1 }) && !argsOk("manage_cancel", { x: 1 }));
ok("優化是 Deferred(腳本最長 120 秒才 ack):等 ack 給 150 秒,其餘照舊 20 秒", /const CMD_TIMEOUT_MS = \{ manage_optimize: 150000(?:, rename_strategy: 90000)? \};/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "daemon.js"), "utf8"))
  && /timeoutMs = CMD_TIMEOUT_MS\[cmd\] \|\| 20000/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "daemon.js"), "utf8")));
ok("雲端視角也送得出優化三個指令:沒有雲端停用鈕,ENV_CLOUD_CMDS 依序接上 manage_*", !/mgCloudOff|mg\.cloudOff/.test(psrc)
  && /ENV_CLOUD_CMDS = \[[^\]]*"stats_refresh", "signal_preview", "manage_optimize", "manage_backtest", "manage_cancel"(?:, "rename_strategy")?, "workspace_update"\]/.test(src));
ok("雲端的優化 ack 窗同本機那份 150 秒(其餘照舊 20 秒)", /ackWindowMs: require\("\.\/daemon"\)\.CMD_TIMEOUT_MS\[cmd\]/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"))
  && /now\(\) \+ \(\(sendOpts && sendOpts\.ackWindowMs\) \|\| ACK_WINDOW_MS\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "cloudcmd.js"), "utf8")));

// ── 接線 ──
ok("側欄:策略組合(chart-pie)在自動下單(zap)上面", html.indexOf('id="po-nav"') > 0 && html.indexOf('id="po-nav"') < html.indexOf('id="tr-nav"') && /id="tr-nav"[^\n]*M4 14a1 1 0 0 1-\.78-1\.63/.test(html));
ok("自動下單落點一律總覽(trNeedsSetup 退場);原因行的連結開策略組合", !/trNeedsSetup/.test(src) && /trSetTab\("over"\); return; \}/.test(src) && /poOpen\("cfg", true\)/.test(cutF(src, "trPaintNoAmt")));
ok("選擇策略框的名字前同一顆呼吸點、同一個判定(envRunDot)", /r\.live = dotsUp && envRunDot\(r\.name, S\.st, now, S\.just\);/.test(src));
ok("回測與手動重算權重之前先更新超過 6 小時的成員績效(stats_refresh 分批 50);自動重算與〔重試〕不等,直接送(spec mg-opt-refresh-first-2026-12-05)", /tradeSend\("stats_refresh", \{ names: names\.slice\(i, i \+ MG_REFRESH_BATCH\) \}\)/.test(psrc) && /const manual = via !== "auto" && via !== "retry";/.test(cutF(psrc, "mgRunOptimize")) && /if \(!manual\) \{ mgSendOptimize\(S, via\); return; \}/.test(cutF(psrc, "mgRunOptimize")) && /mgRefreshThen\(S, \(\) => \{[^\n]*mgSendOptimize\(S, via\); \}, gone, "opt"\);/.test(cutF(psrc, "mgRunOptimize")) && /mgRefreshThen\(S, \(\) => \{ if \(gone\(\)\) return; G\.btWaiting = false; mgSendBacktest\(S\); \}, gone, "bt"\);/.test(psrc) && /G\.refreshing\[w\] = true;/.test(psrc) && /refreshing: \{ opt: false, bt: false \}/.test(psrc));
// 0.1.27 Wei §7-3:套用金額跟配置的儲存同一個框、同一條規則(只列會變的;在跑時列要下的單),逐策略的套用表 poApplyTable 退場
ok("套用金額:策略集合跟配置不同就停用;走同一個存金額框(沒有另一張套用表、不分 fromOpt)", /!mgSameAsAmounts\(\)/.test(cutF(psrc, "mgApply")) && /if \(!anyChange && !blocked\) \{ box\.onOk\(\); return; \}/.test(src)
  && !/poApplyTable|fromOpt/.test(src + psrc));
// 設計稽核 review-desktop-portfolio 必改 3、6、8
ok("必改 3:存金額框的策略列用 trCloseTag / trCtCloseTag(「平倉」「{舊合約}平倉」);套用金額走同一個框,一起標", /const close = trCloseTag\(was, now, mayFire && !keepsPos\(n\), trStratHeld\(n\)\);/.test(src) && /const ctClose = trCtCloseTag\(n, sending, stored\);/.test(src)
  && !/const ctCloses = /.test(src));
{ const css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  const c700 = (css.match(/@container \(max-width: 700px\) \{([\s\S]*?)\n\}/) || [])[1] || "";
  { const fold = css.indexOf("@container (max-width: 400px) {\n  .mg-stats {"), body = fold < 0 ? "" : css.slice(fold, css.indexOf("\n}", fold));
    const bt = cutF(psrc, "mgBacktestSec");
    ok("移動窗格三格同一級字(16,沒有放大的主指標、沒有補高);中欄 ≤400 才折兩欄、排在 base 之後;雲端與本機同一支 render(不分模式)",
      /\.mg-stat \.sv \{[^}]*font: 600 16px\/1\.1 var\(--font-mono\)/.test(css) && !/\.mg-stat[^{]*:(first|nth|last)-child[^{]*\.sv|\.mg-stat[^{}]*\.sv \{[^}]*(font-size|min-height)/.test(css)
      && fold > css.indexOf(".mg-stat .sv {") && /\.mg-stats \{ grid-template-columns: repeat\(2, 1fr\); \}/.test(body) && !/span 2/.test(body)
      && !/ENV\.cur|TR_BAGS|\bRPC\b|\bRP\b|cloud/.test(bt)); }
  ok("移動窗格三格的漲跌色不被 .mg-stat .sv 的墨色蓋掉:.sv.buy／.sv.sell 用 greenText／redText,排在 base 之後",
    /\.mg-stat \.sv\.buy \{ color: var\(--color-greenText\); \}/.test(css) && /\.mg-stat \.sv\.sell \{ color: var\(--color-redText\); \}/.test(css)
    && css.indexOf(".mg-stat .sv.buy {") > css.indexOf(".mg-stat .sv {") && css.indexOf(".mg-stat .sv.sell {") > css.indexOf(".mg-stat .sv {"));
  { const f4 = css.indexOf("@container (max-width: 400px) {\n  .mg-stats {"), b4 = f4 < 0 ? "" : css.slice(f4, css.indexOf("\n}", f4));
    ok("中欄 ≤400 折成 2+1 後,Max DD(最後一格、落在左欄)的「贏過」氣泡改回 left 10／right auto,不往左溢出",
      /\.mg-stat:last-child \.tip \{ left: 10px; right: auto; \}/.test(b4) && f4 > css.indexOf(".mg-stat:last-child .tip { left: auto; right: 0; }")); }
  ok("0.1.26 複看 N1:中欄 ≤700 投資組合標的格可換行時用 text-wrap: pretty,不會只剩「檔」「more」一個字掉到第二行(1180–1300／聊天欄 452 實測)", /\.pf-tbl td\.c-sym \{ white-space: normal; \}\n\s*\.pf-tbl td\.c-sym \{ text-wrap: pretty; \}/.test(c700));
  ok("必改 6:.pf-total 靠右、間距 12(同網頁 units §9.7)", /\.pf-total \{[^}]*justify-content: flex-end;[^}]*gap: var\(--space-12\);/.test(css));
  ok("必改 8:窄欄的合約鈕跟策略名左緣對齊(-8,同觸發器左右 padding 8);優化表那顆接在名字後面維持 8", /\.ct-trig \{[^}]*padding: 0 var\(--space-8\); margin-left: calc\(-1 \* var\(--space-8\)\);/.test(css) && /\.sub-sym \.ct-trig \{ margin-left: calc\(-1 \* var\(--space-8\)\); \}/.test(css) && /\.mg-tbl \.ct-trig \{ margin-left: var\(--space-8\); \}/.test(css)); }

// ── ④ 設計 §9.1 #15:畫面行為(假 DOM) ──
{ const pure = tp + block(src, "/* ── 視角純邏輯(", "/* ── 視角純邏輯到此");
  const node = (tag) => { const n = { tag, id: "", className: "", kids: [], text: "", attrs: {}, hidden: false, disabled: false, value: "", parentNode: null, dataset: {}, title: "", on: {},
    classList: { toggle() {}, add(c) { n.className += " " + c; }, contains: () => false }, appendChild(c) { if (c && typeof c === "object") c.parentNode = n; n.kids.push(c); return c; },
    append(...c) { c.forEach((x) => n.appendChild(x)); }, insertAdjacentElement() {}, remove() {}, insertBefore(c) { n.kids.push(c); return c; },
    querySelector() { return { title: "" }; }, setAttribute(k, v) { n.attrs[k] = v; }, removeAttribute(k) { delete n.attrs[k]; }, addEventListener(e, f) { n.on[e] = f; },
    get nextSibling() { return null; }, get textContent() { return n.text + n.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { n.text = v; n.kids = []; } }; return n; };
  const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
  const ctx = vm.createContext({ document: { createElement: node, createElementNS: (_ns, tag) => node(tag), createDocumentFragment: () => node("#frag") }, Date, Math, JSON, Array, Object, Number, String, Set, isFinite, console,
    $: () => null, t: (k, o) => k + (o ? " " + JSON.stringify(o) : ""), LANG: "zh", PAPER: "paper", BINANCE: "binance", CX_VENUES: { binance: { label: "Binance" } }, srSay() {}, trIsPaper: () => false, trCfPaperOnly: () => false,
    confirmBox(o) { ctx.BOX = o; }, trCloudBox: (o) => o, trWith: () => { ctx.DIRECT = (ctx.DIRECT || 0) + 1; return true; }, TR_STALE_MS: 600000, ENV_JUST_MS: 300000, trackFeature() {} });
  // 帳戶幣照排第一的那家(同真的 trCcy:讀到的幣 → 那家的固定幣別),同綁兩家時分得出是哪一家的幣
  vm.runInContext("var TR_VENUE_CCY_OTHER = { paper: 'USDT', capital: 'TWD', president: 'TWD' };\nfunction trCcy() { const r = TR && TR.st && TR.st.report, ids = r ? trVenueIds(r) : [], e = ids.length ? trLiveEntry(r, ids[0]) : null; return (e && e.currency) || (ids.length ? trVenueCcy(ids[0]) : null) || 'USDT'; } function trUnit() { return trCcy(); } function trEquity() { return 10000; }", ctx);
  vm.runInContext("var delCtx = null;\n" + (src.match(/^const TR_CF = [^\n]*\n/m) || [""])[0].replace(/^const /, "var "), ctx);
  vm.runInContext(pure.replace(/^const /gm, "var ") + "\nvar trTipSeq = 0;\n" + src.slice(src.indexOf("/* 下單方式沒做完("), src.indexOf("// 交給主行程的字")).replace(/^const /gm, "var ") + "\n" + ["trEl", "trSec", "trTipLabel", "poHelpGroup", "poCfgSec", "trHead", "trAmtCol", "trFmt", "trFmt2", "trFmtPrice", "trMoneyInto", "trReport", "trContracts", "trStored", "trBase", "trPoAcctHere", "trPoCol", "trPoHolds", "trBaseMoved", "trAcctColHere", "trColHere", "trSentHere", "trNotAppliedHere", "trNamesOf", "trNames",
    "trListNames", "trDisplay", "trPickOff", "trPickBtn", "trVenueId", "trVenueLabel", "trVenueKind", "trTwBroker", "trStratName", "trTwNamesWant", "trTwName", "trTwNameEl", "trTwLotsText", "trTxfWant", "trRowTxf", "trRowTxfNew", "trCtPend", "trCtStored", "trCt", "trCtGate", "trCtDirty", "trCtRollTag",
    "trRowMoneyStored", "trCtPayload", "trRowIsLot", "trRowMoney", "trLotsFmt", "trLotsTgtFmt", "trLotsInto", "trQuoteMap", "trNoSignalYet", "trZoneOf", "trZoneLabel", "trZoneUnit", "trFxView", "trZoneSum", "trPaintSegs", "trOrderAmounts", "trWillOrder", "trNoAutoRow", "trNoneBound", "trRouteOf", "trTradesRow", "trNotTradedBy",
    "trTwHm", "trBookBaseline", "trOwnBeside", "trCloseCase", "trCloseLapsed", "trCloseSome", "trCloseWaitSay", "trCloseCaseSay", "trOverdueKey", "trCloseWaitsSay", "trCloseSoon", "trManualCloseKnown", "trHaltUnexplained", "trHaltPark", "trUnxRows", "trUnxMode", "trUnxOwn", "trUnxApart", "trUnxSay", "trCloseNotFilled", "trCloseFactSay", "trCloseShut", "trCloseRowAt", "trCloseSelf", "trHaltedNow", "trCloseRed", "trCloseRowText", "trStopCaseAsk", "trEntryStreak", "trCloseRowGone", "trPaintPosCell", "trAmountTable", "trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity", "trNoVenueYet", "trGoStartKey", "trCfgGoKey", "trGoAcctKey", "trWholeReport", "trWholeSt", "trCfgCxDraft", "trTradableFunded", "trUnrouted", "trRouteDirty", "trCloseTag", "trStratHeld", "trPaperTwOk", "trPaperTw", "trCtCloseTag", "trNotOwner", "trPoElsewhere", "trPoSameAcct", "trCfOpen", "trCfBookBad", "trCfStates", "trCfHolds", "trCfWaitReduce", "trCfWaitTarget", "trMarks", "trCfQty", "trCfRows", "trCfTick", "trPvRequest", "trLivePositions", "trBook", "trTwHeldKeys", "trTwClosedKeys", "trGatedKeys", "trRowUnrouted", "trWaitReduceKeys", "trAwaitKeys", "trHoldKeys", "poPartStates", "poSigTable", "trPosDetail", "trManualPart", "trPlanTotal", "trTxfPrice", "trNetRows", "trWithUnit", "trCatchPlan", "trCatchNoBook", "trBookReset", "trResetClean", "trLensRun", "trCatchWhole", "trWholeEach", "trWholeAmounts", "trSymVenues", "trSymTraded", "trSymCcy", "trVenueCcy", "trCatchSame", "trBookFresh", "trWaitStranded", "trGateSide", "trTradesSym", "trAppRestartQuiet", "trPaperCapOf", "trPaperAvailEl", "cxMonoNums"].map((n) => cutF(src, n)).join("\n"), ctx);
  // 部位頁合計列的槓桿提示與倍數泡(leverage-hint SPEC §3.3／§3.5):曝光、泡的狀態與接線那一段整塊切(不在純邏輯段;IntersectionObserver 在 vm 裡沒有 = 不送)
  vm.runInContext(src.slice(src.indexOf("/* 提醒曝光(feature_used"), src.indexOf("/* 啟動確認框最上面那一句")).replace(/^(const|let) /gm, "var "), ctx);
  vm.runInContext(src.slice(src.indexOf("const TR_SIG_OK_S"), src.indexOf("/* 補齊單裡有先算的訊號時,送 resume 前")).replace(/^const /gm, "var "), ctx);   // 補齊單用的訊號(行為在 check_shell_start_sig.js)
  const V = { credentials: true, pair: true, order: true, account: true };
  const bag = (venues, extra) => ({ env: "local", listLoaded: true, picked: null, sent: null, save: null, edits: { btc: 600 }, bad: {}, raw: {}, sig: {}, ct: { edits: {}, basis: {}, sent: null }, just: null,
    list: [{ name: "btc", displayName: "BTC", hasBacktest: true, symbol: "BTCUSDT" }, { name: "tw", displayName: "TW", hasBacktest: true, symbol: "2330" }],
    st: { alive: true, report: Object.assign({ venues, config: { amounts: { btc: 500, tw: 100000 } }, quote_ccy: { btc: "USDT", tw: "TWD" },
      states: { btc: { symbol: "BTCUSDT", position: 1 }, tw: { symbol: "2330", position: 1, market: "spot" } },
      account: { read_at: Math.floor(Date.now() / 1000), venues: Object.keys(venues).length ? { binance: { ok: true, equity: 10000, currency: "USDT", positions: { BTCUSDT: { side: "long", size: 400, entry_price: 60000, unrealized_pnl: 12.5, margin: 40 } } } } : {} } }, extra || {}) } });
  ctx.TR = bag({}); ctx.BOX = null; ctx.DIRECT = 0;
  const amt = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx));
  vm.runInContext("trCfOpen({ names: trNames(), stored: trBase(), opener: null })", ctx);
  // 0.1.27 Wei:存了有東西會變就一律出框(推翻 10-13「沒連交易所不跳框」);沒在下單 → 「儲存金額」
  ok("#15 沒連交易所:配置分頁畫金額表(有輸入框);按儲存開「儲存金額」框、沒有記號", amt.some((n) => /amt-in/.test(n.className)) && !!ctx.BOX && ctx.BOX.title === "tr.cf.title" && !ctx.BOX.mark && ctx.DIRECT === 0, J({ box: !!ctx.BOX, direct: ctx.DIRECT }));
  const sig0 = flat(vm.runInContext("poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'cfg')", ctx));
  ok("#15 沒連交易所:總訊號部位表只有「標的｜目標」兩欄、目標上色", J(sig0.filter((n) => n.tag === "th").map((n) => n.text)) === J(["tr.col.symbol", "tr.col.target"]) && sig0.some((n) => n.tag === "td" && /\bbuy\b/.test(n.className)));
  { // 0.1.27 台股張數(Wei 10-18 改:整股單＋零股單):主字「N 張 M 股」、小字原 TWD 目標;不足一張寫「M 股」、剛好整張「N 張」、不足一股才 0;整表只有台股時欄頭不掛（TWD）;沒有價格的列照舊寫 TWD
    const twRun = (amounts, st) => { vm.runInContext("TR.netOpen = TR.netOpen || new Set();", ctx); const f = flat(vm.runInContext(`poSigTable(TR.st.report, ${J(amounts)}, ${J(st)}, 'cfg')`, ctx));
      const tds = f.filter((n) => n.tag === "tr" && n.kids.length === 2 && n.kids[0].tag === "td").map((r) => r.kids[1]);
      return { th: f.filter((n) => n.tag === "th").map((n) => n.textContent), tw: tds.find((c) => /TWD|twLot/.test(c.textContent)), tds }; };
    const TWS = { symbol: "2330", position: 1, market: "spot", raw_closes: { 2330: 1000 }, raw_close_dates: { 2330: "2026-10-16" } };
    const two = twRun({ tw: 2105000 }, { tw: TWS }), zero = twRun({ tw: 999999 }, { tw: TWS }), sub1 = twRun({ tw: 500 }, { tw: TWS });
    const est = twRun({ tw: 2105000 }, { tw: Object.assign({}, TWS, { raw_closes_est: ["2330"] }) }), none = twRun({ tw: 2105000 }, { tw: { symbol: "2330", position: 1, market: "spot" } });
    const mix = twRun({ tw: 2105000, btc: 500 }, { tw: TWS, btc: { symbol: "BTCUSDT", position: 1 } });
    ok("台股列:2,105,000 TWD ÷ 1,000 = 2,105 股 → 主字「2 張 105 股」(整股單＋零股單)、小字 2,105,000 TWD、上色 buy;tooltip 寫 MM/DD 收盤價與整股／零股",
      two.tw && two.tw.text === 'po.twLots {"n":"2"} po.twShares {"n":"105"}' && two.tw.kids.some((k) => k.className === "sub" && k.text === "2,105,000 TWD") && /\bbuy\b/.test(two.tw.className)
      && two.tw.title === 'po.twLotsTip {"d":"10/16","px":"1,000","l":"2","s":"105"}', J(two.tw && [two.tw.textContent, two.tw.className, two.tw.title]));
    ok("不足一張(999,999 TWD ÷ 1,000 = 999 股):寫「999 股」、上色 buy,不出現 0 張、不掛原因小字", zero.tw && zero.tw.text === 'po.twShares {"n":"999"}' && /\bbuy\b/.test(zero.tw.className)
      && !zero.tw.kids.some((k) => k && /twSharesZero|twLotsZero/.test(k.text || "")), J(zero.tw && [zero.tw.textContent, zero.tw.className]));
    ok("舊 state 補的價格:tooltip 改寫估算那句", est.tw && /^po\.twLotsTipEst /.test(est.tw.title));
    ok("整表只有台股:欄頭「目標」不掛（TWD）;沒有價格的列照舊寫金額、單位寫進格子", J(two.th) === J(["tr.col.symbol", "tr.col.target"]) && none.tw && none.tw.text === "+2,105,000 TWD", J([two.th, none.tw && none.tw.textContent]));
    const one = twRun({ tw: 1000000 }, { tw: TWS });
    const half = twRun({ tw: 2105000, tw2: 1000000 }, { tw: TWS, tw2: { symbol: "2330", position: 1, market: "spot" } });
    const shortC = twRun({ tw: 1600000, pc: 2000000 }, { tw: Object.assign({}, TWS, { raw_closes: { 2330: 800 } }), pc: { market: "spot", weights: { 2330: -0.5 }, raw_closes: { 2330: 1000 }, raw_close_dates: { 2330: "2026-10-16" } } });
    ok("en 單數:剛好 1 張用 po.twLot", one.tw && one.tw.text === 'po.twLot {"n":"1"}', J(one.tw && one.tw.textContent));
    ok("兩支策略一支沒價格:整列照舊寫 TWD,不拿有價格的那支算張數", half.tw && half.tw.text === "+3,105,000 TWD", J(half.tds.map((c) => c.textContent)));
    ok("現貨 Type C 負權重當 0:只算做多那支(1,600,000 ÷ 800 = 2 張)", shortC.tw && shortC.tw.text === 'po.twLots {"n":"2"}' && shortC.tw.kids.some((k) => k.text === "1,600,000 TWD"), J(shortC.tds.map((c) => c.textContent)));
    ok("混加密:台股列照寫張數,加密列不動(+500)", mix.tw && mix.tw.text === 'po.twLots {"n":"2"} po.twShares {"n":"105"}' && mix.tds.some((c) => c.textContent === "+500"), J(mix.tds.map((c) => c.textContent)));
    const subs = (c) => (c ? c.kids.filter((k) => k && k.className === "sub").map((k) => k.text) : []);
    // 0.1.29 Mac 實測:組合權重乘出來的台幣目標帶小數(33,241.20 TWD);台幣金額跟其他地方一樣寫整數
    const frac = twRun({ tc: 100000 }, { tc: { market: "spot", weights: { 2330: 0.332412 }, raw_closes: { 2330: 1000 }, raw_close_dates: { 2330: "2026-10-16" } } });
    const fracNo = twRun({ tc: 100000 }, { tc: { market: "spot", weights: { 2330: 0.332412 } } });
    ok("台股目標金額取整:小字 33,241 TWD、沒價格的列 +33,241 TWD(不寫 .20)", subs(frac.tw)[0] === "33,241 TWD" && fracNo.tw && fracNo.tw.text === "+33,241 TWD", J([frac.tw && frac.tw.textContent, fracNo.tw && fracNo.tw.textContent]));
    ok("沒連交易所、不足一股(500 TWD ÷ 1,000):寫 0 股、灰字,原因寫在格子裡(小字 po.twSharesZero),不只 title", sub1.tw && sub1.tw.text === 'po.twShares {"n":"0"}' && /\bna\b/.test(sub1.tw.className)
      && subs(sub1.tw).some((x) => /^po\.twSharesZero /.test(x)), J(sub1.tw && [sub1.tw.textContent, subs(sub1.tw)]));
    ok("剛好整張不帶零股:1,000 股 → 只寫「1 張」;trTwLots 的 odd = 零股(同 runtime odd_shares)", one.tw && one.tw.text === 'po.twLot {"n":"1"}'
      && vm.runInContext("[trTwLotsText(2, 340), trTwLotsText(0, 340), trTwLotsText(2, 0), trTwLotsText(0, 0), trTwLotsText(0, 1), trTwLotsText(-1, -5)].join('|')", ctx)
        === ['po.twLots {"n":"2"} po.twShares {"n":"340"}', 'po.twShares {"n":"340"}', 'po.twLots {"n":"2"}', 'po.twShares {"n":"0"}', 'po.twShare {"n":"1"}', '-po.twLot {"n":"1"} po.twShares {"n":"5"}'].join("|"),
      J(one.tw && one.tw.textContent));
    // 0.1.27 稽核 P1-1／實跑 B1(Wei 10-18):連模擬交易時寫「N 股」(模擬盤整股成交,lib/order_paper);MARKET="swap" 的 Type A 也當現股併進 @spot、空頭壓 0
    const keepTR = ctx.TR; ctx.TR = bag({ paper: V }, { can_paper_twstock: true });
    const SW = { symbol: "2330", position: 1, market: "swap", raw_closes: { 2330: 1085 }, raw_close_dates: { 2330: "2026-10-16" } };
    const pap = twRun({ tw: 500000 }, { tw: SW }), pz = twRun({ tw: 1000 }, { tw: SW });
    const pmix = twRun({ tw: 2100000, tc: 1000000 }, { tw: Object.assign({}, SW, { raw_closes: { 2330: 2420 } }), tc: { market: "spot", weights: { 2330: 0.4 }, raw_closes: { 2330: 2420 }, raw_close_dates: { 2330: "2026-10-16" } } });
    const pneg = twRun({ tw: 3000000, tc: 1000000 }, { tw: Object.assign({}, SW, { position: -1, raw_closes: { 2330: 2420 } }), tc: { market: "spot", weights: { 2330: 0.4 }, raw_closes: { 2330: 2420 }, raw_close_dates: { 2330: "2026-10-16" } } });
    ok("模擬交易:500,000 TWD ÷ 1,085 = 460 股(整股捨去)、小字 TWD、上色 buy、tooltip 講整股", pap.tw && pap.tw.text === 'po.twShares {"n":"460"}' && subs(pap.tw)[0] === "500,000 TWD" && /\bbuy\b/.test(pap.tw.className) && /^po\.twSharesTip /.test(pap.tw.title), J(pap.tw && [pap.tw.textContent, pap.tw.className, pap.tw.title]));
    ok("模擬交易買不起一股:0 股＋小字講原因", pz.tw && pz.tw.text === 'po.twShares {"n":"0"}' && subs(pz.tw).some((x) => /^po\.twSharesZero /.test(x)), J(pz.tw && [pz.tw.textContent, subs(pz.tw)]));
    ok("模擬交易 swap 的 Type A 併進同一列:2,500,000 ÷ 2,420 = 1,033 股,只有一列", pmix.tds.length === 1 && pmix.tw && pmix.tw.text === 'po.twShares {"n":"1,033"}', J(pmix.tds.map((c) => c.textContent)));
    ok("模擬交易 swap 的 Type A 空頭壓 0,不抵掉別支的多單(400,000 ÷ 2,420 = 165 股)", pneg.tds.length === 1 && pneg.tw && pneg.tw.text === 'po.twShares {"n":"165"}', J(pneg.tds.map((c) => c.textContent)));
    // P1-2:還沒算出訊號的台股列(沒有 state)key 是 2330@spot,要對得上 notYet,寫「—」不寫 0
    const py = twRun({ tw: 500000 }, {}), pyc = py.tds.find((c) => c.textContent === "—");
    ok("模擬交易:還沒有 state 的台股列寫「—」(tr.sigNotYet),不是 0", py.tds.length === 1 && !!pyc && pyc.title === "tr.sigNotYet", J(py.tds.map((c) => c.textContent)));
    ctx.TR = keepTR;
  }
  ctx.TR = bag({ binance: V }); ctx.BOX = null; ctx.DIRECT = 0;
  vm.runInContext("TR = this.TR; trCfOpen({ names: trNames(), stored: trBase(), opener: null })", ctx);
  ok("#15 連上交易所、下單程式沒在跑:按下去不會送單 → 「儲存金額」", !!ctx.BOX && ctx.BOX.title === "tr.cf.title" && ctx.DIRECT === 0, J(ctx.BOX && ctx.BOX.title));
  { /* 連接後自動儲存(spec connect-autosave §2-1、§3):儲存列真的畫出來的鈕。沒連帳戶＋有草稿 =〔還原〕〔連接帳戶〕(沒有〔儲存〕);
       有壞格時停用;連上交易所 =〔儲存〕;沒有草稿 = 現行「還沒連接下單帳戶 ·〔連接帳戶〕」(go-connect);雲端視角不換 */
    const keepTR = ctx.TR, keepEHS = vm.runInContext("envHeadState", ctx);
    const btns = (b, hs, prep) => { ctx.TR = b; vm.runInContext(`envHeadState = () => ${J(hs)};`, ctx); if (prep) prep(b);
      return flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx)).filter((n) => n.tag === "button" && ["revert", "save", "cx-draft", "go-connect", "go-start"].indexOf(n.dataset.fk) >= 0).map((n) => n.dataset.fk + (n.disabled ? ":off" : "")); };
    const IDLE = { amounts_if_idle: true };
    const draft = btns(bag({}, IDLE), "noaccount"), bad = btns(bag({}, IDLE), "noaccount", (b) => { b.bad = { btc: "x" }; b.raw = { btc: "12abc" }; }), bound = btns(bag({ binance: V }, IDLE), "dead"),
      clean = btns(bag({}, IDLE), "noaccount", (b) => { b.edits = {}; }), cloud = btns(bag({}, IDLE), "noaccount", (b) => { b.env = "cloud"; }),
      multi = btns(bag({}, { trade_accounts: [{ id: "binance", venue: "binance" }], amounts_if_idle: true }), "noaccount"), oldRt = btns(bag({}), "noaccount");
    ok("連接後自動儲存:沒連帳戶＋草稿 → 〔還原〕〔連接帳戶〕、沒有〔儲存〕;壞格停用;已連帳戶 →〔儲存〕;沒草稿 → go-connect;雲端、多帳戶、舊 runtime(沒有 amounts_if_idle,§11-1)照舊〔儲存〕",
      J(draft) === J(["revert", "cx-draft"]) && J(bad) === J(["revert", "cx-draft:off"]) && J(bound) === J(["revert", "save"]) && J(clean) === J(["go-connect"]) && J(cloud) === J(["revert", "save"]) && J(multi) === J(["revert", "save"]) && J(oldRt) === J(["revert", "save"]),
      J({ draft, bad, bound, clean, cloud, multi, oldRt }));
    // cfgAutoFacts 真的跑(不是只比原文):第一次綁定、對帳器活著、舊 runtime 三份回報
    ["trAmountsEdited", "trUnsaved"].forEach((n) => { if (vm.runInContext("typeof " + n, ctx) === "undefined") vm.runInContext(cutF(src, n), ctx); });
    ctx.ENV = { cur: "local" }; vm.runInContext(cutF(psrc, "cfgAutoNext") + cutF(psrc, "cfgAutoFacts"), ctx);
    const keepDoc = ctx.document; ctx.document = Object.assign({}, keepDoc, { activeElement: null, querySelector: () => null });
    const facts = (extra, hs, o) => { const b = Object.assign(bag({ paper: V }, Object.assign({ save_routing: { bound: ["paper"], default: "paper", routes: {} }, amounts_if_idle: true, reconciler: { alive: false },
        strategy_kinds: { btc: { type: "A" }, tw: { type: "A" }, new1: { type: "A" } } }, extra)), { open: true, view: "po", poTab: "cfg" });
      const op = o || {}; if (op.prep) op.prep(b);
      ctx.TR = b; ctx.TR_BAGS = { local: b }; vm.runInContext(`envHeadState = () => ${J(hs || "dead")};`, ctx);
      ctx.document.activeElement = op.active || (op.typing ? { classList: { contains: (c) => c === "amt-in" } } : null);
      ctx.W = Object.assign({ phase: "save", venue: "paper" }, op.w || {});
      return vm.runInContext("TR = this.TR; cfgAutoNext(TR.cfgAuto = this.W, cfgAutoFacts(TR, TR.cfgAuto))", ctx); };
    const first = facts({}), alive = facts({ reconciler: { alive: true } }), old = facts({ amounts_if_idle: undefined }), other = facts({ save_routing: { bound: ["binance"], default: "binance", routes: {} } });
    ok("cfgAutoFacts 真的跑:第一次綁定 → 存;對帳器活著、舊 runtime → 不自動存(cfg_as_skip);回報列的不是剛連的那一家 → 等",
      first.act === "save" && alive.act === "drop" && alive.ev === "cfg_as_skip" && old.act === "drop" && old.ev === "cfg_as_skip" && other.act === "wait", J({ first, alive, old, other }));
    { // 稽核 connect-autosave-desktop 測試缺口:其餘欄位逐一真的跑(每一列只動那一欄)
      const RU = { stopped: { reason: "machine_restart", gated: false } };
      const unconf = facts({ reconciler: Object.assign({ alive: false }, RU) }), multi = facts({ trade_accounts: [{ id: "binance", venue: "binance" }] }), typing = facts({}, "dead", { typing: true });
      const newB = facts({}, "dead", { prep: (b) => { b.picked = new Set(["btc", "tw", "new1"]); b.edits = { btc: 600, new1: 50 }; b.list.push({ name: "new1", displayName: "NEW1", hasBacktest: true, symbol: "ETHUSDT" }); } });
      const newUnk = facts({ strategy_kinds: { btc: { type: "A" }, tw: { type: "A" } } }, "dead", { prep: (b) => { b.picked = new Set(["btc", "tw", "new1"]); b.edits = { btc: 600, new1: 50 }; b.list.push({ name: "new1", displayName: "NEW1", hasBacktest: true, symbol: "ETHUSDT" }); } });
      const newTB = facts({ strategy_kinds: { btc: { type: "A" }, tw: { type: "A" }, new1: { type: "B" } } }, "dead", { prep: (b) => { b.picked = new Set(["btc", "tw", "new1"]); b.edits = { btc: 600, new1: 50 }; b.list.push({ name: "new1", displayName: "NEW1", hasBacktest: true, symbol: "ETHUSDT" }); } });
      // 換合約草稿(台指期才有):判讀本身在 check_shell_trade 測過,這裡把 trCtDirty 換成「有」只看 cfgAutoFacts 有沒有接上
      const keepCt = ctx.trCtDirty; ctx.trCtDirty = () => true; let ctD; try { ctD = facts({}); } finally { ctx.trCtDirty = keepCt; }
      const deadHost = facts({}, "dead", { prep: (b) => { b.st.alive = false; } });
      ok("cfgAutoFacts 真的跑:下單機狀態讀不到(st.alive false)→ 不自動存", deadHost.act === "drop" && deadHost.ev === "cfg_as_skip", J(deadHost));
      ok("cfgAutoFacts 真的跑:有換合約草稿 → 不自動存(會平舊合約)", ctD.act === "drop" && ctD.ev === "cfg_as_skip", J(ctD));
      ok("cfgAutoFacts 真的跑:重開沒確認停住、多帳戶 → 不自動存;焦點在金額格 → 等;新選入的是 Type B 或判不出型別 → 不自動存,確定是 A → 存",
        unconf.act === "drop" && unconf.ev === "cfg_as_skip" && multi.act === "drop" && multi.ev === "cfg_as_skip" && typing.act === "wait"
        && newTB.act === "drop" && newTB.ev === "cfg_as_skip" && newUnk.act === "drop" && newUnk.ev === "cfg_as_skip" && newB.act === "save", J({ unconf, multi, typing, newB, newUnk, newTB }));
      const ST = { phase: "start", venue: "paper", sent: { btc: 500, tw: 100000 } }, clean = (b) => { b.edits = {}; b.st.report.last_reconcile = {}; b.st.report.account.venues = { paper: { ok: true, equity: 10000, currency: "USDT", positions: {} } }; };
      const now = Date.now(), lagW = (ackAt) => Object.assign({}, ST, { sent: { btc: 600, tw: 100000 }, ackAt });
      const stOk = facts({}, "dead", { w: ST, prep: clean }), stLag = facts({}, "dead", { w: lagW(now), prep: clean });
      // 存檔等回報那段(§11-2):ack 之後沒有更晚的回報 → 等;有了(heartbeat_at 晚 1 秒以上)、或舊狀態檔超過 30 秒 → 放掉
      const hbOld = facts({ daemon: { heartbeat_at: Math.floor(now / 1000) } }, "dead", { w: lagW(now), prep: clean }), hbNew = facts({ daemon: { heartbeat_at: Math.floor(now / 1000) + 5 } }, "dead", { w: lagW(now), prep: clean });
      const noHbStale = facts({}, "dead", { w: lagW(now - 60000), prep: clean });
      const ta = (v) => ({ id: "ta", value: v, classList: { contains: () => false } });
      const chatTyped = facts({}, "dead", { w: ST, prep: clean, active: ta("要不要") }), chatEmpty = facts({}, "dead", { w: ST, prep: clean, active: ta("  ") });
      ctx.taComposing = () => true; let chatIme; try { chatIme = facts({}, "dead", { w: ST, prep: clean }); } finally { delete ctx.taComposing; }
      ok("cfgAutoFacts 真的跑(§11-7):對話框組字中、或焦點在對話框而且有沒送出的字 → 等;對話框是空的照開", chatTyped.act === "wait" && chatIme.act === "wait" && chatEmpty.act === stOk.act && stOk.act === "open", J({ chatTyped, chatIme, chatEmpty, stOk }));
      const stFail = facts({}, "dead", { w: ST, prep: (b) => { clean(b); b.st.report.account.venues = { paper: { ok: false, error: "x" } }; } });
      const stUnconf = facts({ reconciler: Object.assign({ alive: false }, RU) }, "dead", { w: ST, prep: clean });
      ok("cfgAutoFacts 真的跑(開框那段):回報帶回剛存的金額才判(沒帶回、存檔還在等回報 → 等;等到了還不是那份 → cfg_start_nogo);連接失敗 → cfg_start_stuck;重開沒確認 → 不開(cfg_start_nogo)",
        stOk.act !== "wait" && stLag.act === "wait" && hbOld.act === "wait" && hbNew.act === "drop" && hbNew.ev === "cfg_start_nogo" && noHbStale.act === "drop" && noHbStale.ev === "cfg_start_nogo" && stFail.act === "drop" && stFail.ev === "cfg_start_stuck" && stUnconf.act === "drop" && stUnconf.ev === "cfg_start_nogo", J({ stOk, stLag, hbOld, hbNew, noHbStale, stFail, stUnconf }));
      ctx.document.activeElement = null; }
    ctx.document = keepDoc; ctx.TR = keepTR; ctx.envHeadState = keepEHS; delete ctx.TR_BAGS; vm.runInContext("TR = this.TR", ctx);
  }
  { /* 連接後自動儲存(spec connect-autosave-2026-12-15 §2-3):trCfOpen({ auto }) 守門照走、不出框、每一步帶 if_idle;
       RECONCILER_ALIVE 不出句子、草稿留著(onBusy);別的拒絕照一般失敗(onFail、草稿留著);成功 onSaved、焦點不動。onOk 是 async:結果在檔尾 Promise.all 收 */
    const keepTR = ctx.TR, keepWith = ctx.trWith, keep$ = ctx.$;
    const stubs = { trSentBeforeOf: () => null, trSentPrior: () => [], envJustMark() {}, envPaintLocalDots() {}, trPollSoon() {}, poPaintCfg() {}, trKindOf: () => "rejected", trCtErrKey: () => null,
      trSendError: (r) => String((r && r.error) || "x"), trErrText: (S, acct, r) => String((r && r.error) || "x"), trRejectCode: () => null, trExecState: () => "dead", clearTimeout, setTimeout };
    const added = Object.keys(stubs).filter((k) => { const has = vm.runInContext("typeof " + k, ctx) !== "undefined"; if (!has) ctx[k] = stubs[k]; return !has; });
    const run = (res, o, h) => { const sent = [], calls = [], bag0 = bag({ binance: V }), focus = [], hk = h || {};
      bag0.api = { tradeSend: async (cmd, a) => { sent.push([cmd, JSON.parse(J(a))]); if (hk.during) hk.during(bag0); return res; }, tradeStatus: async () => bag0.st };
      if (hk.before) hk.before(bag0);
      ctx.TR = bag0; ctx.BOX = null; if (!hk.realWith) ctx.trWith = (_S, f) => f(); ctx.$ = (id) => ({ focus: () => focus.push(id), hidden: true });
      const keepPaperTw = ctx.trPaperTw; if (hk.paperTw) ctx.trPaperTw = hk.paperTw;
      let how;
      try { how = vm.runInContext("TR = this.TR; trCfOpen", ctx)(Object.assign({ names: ["btc", "tw"], stored: { btc: 500, tw: 100000 }, auto: true,
        onSaved: () => calls.push("saved"), onFail: () => calls.push("fail"), onBusy: () => calls.push("busy"), onSkip: () => calls.push("skip") }, o || {})); }
      finally { ctx.trWith = keepWith; ctx.trPaperTw = keepPaperTw; }
      return { how, box: ctx.BOX, bag: bag0, wait: () => new Promise((r) => setTimeout(r, 20)).then(() => ({ sent, calls, focus, edits: bag0.edits, save: bag0.save, err: bag0.saveErr })) };
    };
    const okR = run({ ok: true, result: {} }), busyR = run({ ok: false, error: "ValueError: RECONCILER_ALIVE: reconciler is running" }), badR = run({ ok: false, error: "ValueError: amounts must be numbers" });
    const badCell = (() => { const r0 = bag({ binance: V }); r0.bad = { btc: "x" }; r0.api = { tradeSend: async () => ({ ok: true }) }; ctx.TR = r0; return vm.runInContext("TR = this.TR; trCfOpen", ctx)({ names: ["btc"], stored: { btc: 500 }, auto: true }); })();
    const manual = run({ ok: true, result: {} }, { auto: false });
    // 稽核缺口:存不進去(blocked:模擬交易台股往上加)不送;送出前設定變讀不到(onOk 第一道)叫 onSkip;送出到 ack 之間又打了字 → 草稿不清
    const blockedR = run({ ok: true, result: {} }, null, { paperTw: (n) => n === "btc" });
    const unreadR = run({ ok: true, result: {} }, null, { realWith: true });
    const typeBR = run({ ok: false, error: "ValueError: TYPE_B_NEW: 「new1」沒有合法的 INTERVAL(Type B)" });
    const typedR = run({ ok: true, result: {} }, null, { during: (b) => { b.edits = Object.assign({}, b.edits, { tw: 123 }); if (b.raw) b.raw.tw = "123"; } });
    /* 金額是還沒接台灣期貨商時存的(runtime LOTS_REFILL):自動儲存也照一般失敗——儲存列同一句、草稿留著、不出框。
       口數格重打過同一個數字 → 下一次存帶 lots_ok;沒重打、別的數字、還原過、雲端都不帶 */
    const refill = "ValueError: LOTS_REFILL: 「btc」、「tw」的金額要改成口數，再存一次。";
    const lotsR = run({ ok: false, error: refill });
    const again = (typed, edits, env) => run({ ok: true, result: {} }, null, { before: (b) => { b.env = env || "local"; b.lotsAsk = { btc: 600 }; b.edits = edits; typed.forEach((v) => ctx.trLotsTyped(b, "btc", v)); } });
    const same = again([6, 60, 600], { btc: 600 }), notTyped = again([], { btc: 600 }), other = again([600, 6000], { btc: 6000 }), undone = again([600], {});
    ctx.TR = keepTR; ctx.$ = keep$; vm.runInContext("TR = this.TR", ctx);
    global.__lotsRefillTest = Promise.all([lotsR.wait(), same.wait(), notTyped.wait(), other.wait(), undone.wait()]).then(([l, s, n, o, u]) => {
      ok("自動儲存遇 LOTS_REFILL:不出框、句子在儲存列、草稿留著、點名的都記下", !lotsR.box && J(l.calls) === J(["fail"]) && l.save === "failed" && /LOTS_REFILL/.test(l.err) && l.edits.btc === 600 && J(lotsR.bag.lotsAsk) === J({ btc: 600, tw: 100000 }), J([l, lotsR.bag.lotsAsk]));
      const { argsOk } = require(path.join(__dirname, "..", "shell", "daemon.js")), a = s.sent[0][1];
      ok("重打過同一個數字:帶 lots_ok,過得了 argsOk", J(a.lots_ok) === J(["btc"]) && a.amounts.btc === 600 && argsOk("amounts", a) === true, J(s.sent));
      ok("沒重打、改成別的數字、還原過:不帶 lots_ok", [n, o, u].every((x) => x.sent.length === 1 && !("lots_ok" in x.sent[0][1])), J([n.sent, o.sent, u.sent]));
      ok("argsOk lots_ok:空的、不在這次存的、不是名單、跟 allocations 一起都拒收", [[], ["x"], "btc", [1], null].every((x) => !argsOk("amounts", { amounts: { btc: 1 }, lots_ok: x }))
        && !argsOk("amounts", { allocations: { btc: { fubon: 1 } }, lots_ok: ["btc"] }));
      ok("雲端不帶 lots_ok(api 不收)", ctx.trLotsOk({ env: "cloud", lotsOk: { btc: 600 } }, { btc: 600 }, { btc: 600 }) === null && J(ctx.trLotsOk({ env: "local", lotsOk: { btc: 600 } }, { btc: 600 }, { btc: 600 })) === J(["btc"]));
    });
    ok("自動儲存:存不進去(blocked)不出框、不是 sent", blockedR.how !== "sent" && !blockedR.box, J([blockedR.how, !!blockedR.box]));
    ok("自動儲存:不出框、回 sent;有壞格回的不是 sent(不送);不帶 auto 照舊開框", okR.how === "sent" && !okR.box && badCell !== "sent" && !!manual.box && manual.how !== "sent", J([okR.how, !!okR.box, badCell, !!manual.box]));
    global.__cfgAutoTest = Promise.all([blockedR.wait(), unreadR.wait(), typedR.wait(), typeBR.wait()]).then(([bl, un, ty, tb]) => {
      ok("自動儲存被 TYPE_B_NEW 擋下(runtime 不讓自動儲存加 Type B):onSkip、不出句子、草稿留著", J(tb.calls) === J(["skip"]) && tb.save === null && tb.err === null && tb.edits.btc === 600, J(tb));
      ok("自動儲存遇 blocked:什麼都沒送、沒有回呼", bl.sent.length === 0 && bl.calls.length === 0, J(bl));
      ok("自動儲存送出前設定讀不到(onOk 那一道):不送、叫 onSkip(記號清得掉)", un.sent.length === 0 && J(un.calls) === J(["skip"]), J(un));
      ok("自動儲存送出到 ack 之間又打了字:存好(onSaved)但草稿不清(剛打的 tw 留著),之後由 cfgAutoCheck 判成改了表", J(ty.calls) === J(["saved"]) && ty.save === "saved" && ty.edits.tw === 123 && ty.edits.btc === 600, J(ty));
    }).then(() => Promise.all([okR.wait(), busyR.wait(), badR.wait(), (manual.box && manual.box.onOk ? (ctx.trWith = vm.runInContext("(S, f) => { const k = TR; TR = S; try { return f(); } finally { TR = k; } }", ctx), Promise.resolve(manual.box.onOk()).finally(() => { ctx.trWith = keepWith; })) : Promise.resolve()).then(manual.wait)]).then(([o, b, x, m]) => {
      ok("自動儲存:每一步帶 if_idle;成功 onSaved、草稿清掉、已儲存", o.sent.length === 1 && o.sent[0][0] === "amounts" && o.sent[0][1].if_idle === true && J(o.calls) === J(["saved"]) && J(o.edits) === "{}" && o.save === "saved", J(o));
      // 接線:trCfOpen 真的組出來的那一份,過主行程同一道 daemon.argsOk(假 tradeSend 不驗形狀,BAD_ARGS 在這裡才抓得到)
      { const { argsOk } = require(path.join(__dirname, "..", "shell", "daemon.js"));
        ok("自動儲存送出的那一份過得了主行程的 argsOk(本機 daemon.send／雲端 cloud-send 同一道);一般儲存那一份也過", o.sent.length === 1 && argsOk("amounts", o.sent[0][1]) === true && m.sent.length === 1 && argsOk("amounts", m.sent[0][1]) === true, J([o.sent, m.sent])); }
      ok("自動儲存被 RECONCILER_ALIVE 擋下:onBusy、不出句子(save／saveErr 都 null)、草稿留著", J(b.calls) === J(["busy"]) && b.save === null && b.err === null && b.edits.btc === 600, J(b));
      ok("自動儲存被別的原因拒絕:onFail、原因寫在儲存列(save failed)、草稿留著", J(x.calls) === J(["fail"]) && x.save === "failed" && !!x.err && x.edits.btc === 600, J(x));
      ok("一般儲存(沒帶 auto)送出的 amounts 不帶 if_idle", m.sent.length === 1 && !("if_idle" in m.sent[0][1]), J(m.sent));
      ok("自動儲存存完不搶焦點(重畫照做,只有 auto 跳過回頁標題那一下)", /if \(mine\(\)\) \{ poPaintCfg\(\); if \(!opt\.auto && !away\) \$\("po-h"\)\.focus\(\); \}/.test(cutF(src, "trCfOpen")));
    }));
  }
  // A 案(autotrade-bridge-mockup):自動下單 › 部位 = 唯讀配置對照帳上,同一個列函式 poSigTable(…, "trade")
  const sig = flat(vm.runInContext("poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx));
  const rows = sig.filter((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td").map((r) => r.kids.map((c) => c.textContent)), tw = rows.find((r) => r[0].startsWith("2330")), btcT = rows.find((r) => r[0].startsWith("BTCUSDT"));
  ok("A 案:自動下單 › 部位四欄「標的｜目標｜帳上｜差額」、沒有輸入框;台股列(交易所不交易)帳上與差額「—」;帳上欄頭 title 講帳戶",
    J(sig.filter((n) => n.tag === "th").map((n) => n.textContent)) === J(["tr.col.symbol", "tr.col.target", "tr.col.held", "tr.col.diff"]) && !sig.some((n) => n.tag === "input" || /amt-in/.test(n.className))
    && !!tw && tw[2] === "—" && tw[3] === "—" && sig.some((n) => /th-tip/.test(n.className) && /po\.actualTip/.test(n.title)), J(rows));
  ok("標的格只寫標的與市場小標:貢獻的策略與金額(「BTC · 500」)不列(Wei 10-15 拿掉,樣式一起清);右上「到策略組合修改」;帳上不是 0 的列底下一行持倉細節(均價、未實現)",
    !!btcT && /^BTCUSDT/.test(btcT[0]) && !/BTC · |500/.test(btcT[0]) && !sig.some((n) => /po-src/.test(n.className)) && !/po-src|srcLines/.test(src) && !/\.po-src/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8")) && sig.some((n) => /po-bridge/.test(n.className) && n.text === "po.bridgeEdit")
    && sig.some((n) => /po-det/.test(n.className) && /po\.dEntry/.test(n.textContent) && /po\.dUpnl/.test(n.textContent)), J([btcT, sig.filter((n) => /po-det/.test(n.className)).map((n) => n.textContent)]));
  ok("A 案:策略組合 › 配置的下表退回只有目標(沒有帳上、差額、拒單、合計列)", !sig0.some((n) => n.tag === "th" && /tr\.col\.(held|diff)/.test(n.text)) && !sig0.some((n) => /po-foot|pf-note err/.test(n.className)));
  { const diffCls = (hs, amounts) => { vm.runInContext(`envHeadState = () => ${J(hs)};`, ctx); if (amounts) ctx.TR.st.report.config.amounts = amounts;
      const f = flat(vm.runInContext("poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx));
      return { cls: f.filter((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td").map((r) => r.kids[3].className), link: f.some((n) => /po-bridge/.test(n.className)), idle: (() => { const th = f.filter((n) => n.tag === "th")[3]; return !th ? "no th" : flat(th).some((n) => /th-tip/.test(n.className) || n.title) ? "tip" : th.textContent; })() }; };
    const on = diffCls("running"), off = diffCls("dead"), halt = diffCls("halted");
    ok("A 案(同網頁 6ae71405):在跑 → 差額上 buy/sell;沒在跑 → 會下單的差額退 hold 灰;差額欄頭三種狀態都不掛 tooltip(Wei 10-15 拿掉未啟動／已暫停那兩句)",
      on.cls.some((c) => /\b(buy|sell)\b/.test(c)) && !off.cls.some((c) => /\b(buy|sell)\b/.test(c)) && off.cls.some((c) => /\bhold\b/.test(c))
      && [on, off, halt].every((x) => x.idle === "tr.col.diff"), J({ on, off, halt }));
    const zeroRun = diffCls("running", { btc: 0, tw: 0 }); ctx.TR.noAmtLink = true; const linked = diffCls("dead", { btc: 0, tw: 0 }); ctx.TR.noAmtLink = false;
    ctx.TR.zBridge = true; const bridged = diffCls("dead", { btc: 0, tw: 0 }); ctx.TR.zBridge = false;
    ok("設計稽核電腦版必改 3 + spec-autotrade-empty §5:「到策略組合修改」在頁首原因行實際畫出連結(TR.noAmtLink)或動作列有導引鈕(TR.zBridge)時藏;在跑但金額全空、兩者都沒有時照畫",
      on.link && zeroRun.link && !linked.link && !bridged.link && /TR\.noAmtLink = !!key && t\(key, vars\)\.toLowerCase\(\)\.indexOf\(t\("po\.nav"\)\.toLowerCase\(\)\) >= 0;/.test(src)
      && /envHeadState\(TR\.st, now\), TR\.startAt \|\| 0, !!TR\.noAmtLink, !!TR\.zBridge, fog, TR_TWN\.v\];/.test(src) && /TR\.zBridge = !!key;/.test(src), J({ zeroRun, linked, bridged }));
    ctx.TR = bag({ binance: V }); }
  // 手動部位(Wei 10-14):帳本模式下帳戶比帳本多的那份 = 手動。帳本 size 是成本、讀帳 size 是市值,金額列要比數量(帳本 qty 對 size ÷ mark_price)
  { const run = (pos, led, alone) => { ctx.TR = bag({ binance: V }); const rp = ctx.TR.st.report; rp.self_ledger = true; rp.account.read_at = Math.floor(Date.now() / 1000);
      rp.account.venues.binance.positions = { BTCUSDT: Object.assign({ side: "long", entry_price: 60000, unrealized_pnl: 12.5, margin: 40 }, pos), ...(alone ? {} : { ETHUSDT: { side: "long", size: 300, entry_price: 3000, unrealized_pnl: 7, margin: 10 } }) };   // 第二檔只是讓表底有合計:看 BTC 那一列有沒有算進去
      rp.last_reconcile = { ts: Math.floor(Date.now() / 1000) - 5, actual: {}, ledger: { BTCUSDT: Object.assign({ side: "long" }, led), ...(alone ? {} : { ETHUSDT: { side: "long", size: 300 } }) }, gates: {} };
      const m = flat(vm.runInContext("TR = this.TR; poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx));
      const row = m.filter((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td").map((r) => r.kids.map((c) => c.textContent)).find((r) => r[0].startsWith("BTCUSDT"));
      return { row, det: (m.find((n) => /po-det/.test(n.className)) || {}).textContent || "", man: m.find((n) => /po-manual/.test(n.className)) || null, foot: m.some((n) => /po-gate/.test(n.className)), sum: (m.find((n) => /po-gate/.test(n.className)) || {}).textContent || "", tot: m.some((n) => /po-tot/.test(n.className)) }; };
    const same = run({ size: 10300, mark_price: 103000 }, { size: 10000, qty: 0.1 });
    ok("成本 10,000、市值 10,300、數量相同:不出現手動那一行、不加「含手動」,這一列照常進表底合計", !same.man && !/manual|Manual/.test(same.det) && same.foot && same.row[2] === "+10,000", J(same.row) + same.det);
    { const one = run({ size: 10300, mark_price: 103000 }, { size: 10000, qty: 0.1 }, true);
      ok("只有一個部位:未實現與保證金只在那一列底下寫一次,表底只剩右邊的金額合計;兩個部位照出合計(12.5 + 7、40 + 10)",
        /po\.dUpnl/.test(one.det) && /po\.dMargin/.test(one.det) && !one.foot && one.tot && /po\.dUpnl \{"v":"\+20"\}/.test(same.sum) && /po\.dMargin \{"v":"50"\}/.test(same.sum) && same.tot, J([one, same])); }
    const more = run({ size: 15450, mark_price: 103000 }, { size: 10000, qty: 0.1 });
    ok("數量多出 0.05(× 現價 = 5,150):細節行「另有手動 +5,150」(tooltip 對帳不會動它)、行尾「含手動」;帳上仍是策略那份;這一列不進表底合計",
      !!more.man && /po\.manualPart \{"n":"\+5,150"\}/.test(more.man.textContent) && more.man.title === "tr.unmanagedTip" && /po\.detInclManual$/.test(more.det) && more.row[2] === "+10,000" && !more.foot, J(more.row) + more.det);
    /* 帳戶比帳本少(差額跟帳本反號、沒超過帳本;designer rebind-autohalt-ux 3.3):不是用戶加開,是帳本多記——改寫「帳戶實際 N」(帳戶市值)、
       tooltip 換 tr.acctActualTip、不註「含手動」,照舊不進合計。帳戶翻到另一邊(超過帳本)照舊算手動 */
    const fewer = run({ size: 5150, mark_price: 103000 }, { size: 10000, qty: 0.1 });
    ok("帳本 0.1、帳戶 0.05:細節行「帳戶實際 +5,150」(帳戶市值)、tooltip tr.acctActualTip、不加「含手動」、不進合計",
      !!fewer.man && /po\.acctActual \{"n":"\+5,150"\}/.test(fewer.man.textContent) && fewer.man.title === "tr.acctActualTip" && !/detInclManual/.test(fewer.det) && !fewer.foot, J(fewer.row) + fewer.det + (fewer.man && fewer.man.textContent));
    const flip = run({ side: "short", size: 5150, mark_price: 103000 }, { size: 10000, qty: 0.1 });
    ok("…帳戶翻成空 0.05(差額超過帳本):照舊「另有手動」+ tr.unmanagedTip", !!flip.man && /po\.manualPart/.test(flip.man.textContent) && flip.man.title === "tr.unmanagedTip", flip.man && flip.man.textContent);
    { const lot = (actual, mine) => { ctx.__a = [{ self_ledger: true }, { actual: { TMF: actual }, mine: { TMF: mine }, last: null }, {}];
        const d = vm.runInContext("trManualPart(__a[0], 'TMF', true, __a[1], __a[2])", ctx); return [d, ctx.__a[2].acct]; };
      ok("口數列:帳本 −1、帳戶 0 → 差 +1、帳戶實際 0;帳本 −2、帳戶 −1 → 帳戶實際 −1;帳本 −1、帳戶 +1(翻邊)與帳本 1、帳戶 3(加開)不標",
        J(lot(0, -1)) === J([1, 0]) && J(lot(-1, -2)) === J([1, -1]) && J(lot(1, -1)) === J([2, undefined]) && J(lot(3, 1)) === J([2, undefined])); }
    const noQty = run({ size: 15450, mark_price: 103000 }, { size: 10000, legacy: true }), noMark = run({ size: 15450 }, { size: 10000, qty: 0.1 });
    ok("拿不到數量(舊帳本)或現價:不畫手動那一行、不加「含手動」、照常進合計", !noQty.man && noQty.foot && !noMark.man && noMark.foot && !/detInclManual/.test(noQty.det + noMark.det));
    const tol = run({ size: 10340, mark_price: 103000 }, { size: 10000, qty: 0.1 });   // 數量差 0.39% < 0.5%
    ok("數量差在 0.5% 以內不算手動", !tol.man && tol.foot);
    { const T0 = Math.floor(Date.now() / 1000), P = (led, positions, extra, lastTs) => { const bk = { actual: {}, mine: {}, last: led === undefined ? { ts: T0 - 60 } : { ts: lastTs || T0 - 60, ledger: led } }; ctx.__a = [Object.assign({ self_ledger: true, venues: { binance: V }, account: { read_at: T0, venues: { binance: { ok: true, positions } } } }, extra || {}), bk];
        return vm.runInContext("trManualPart(__a[0], 'BTCUSDT', false, __a[1])", ctx); };
      ok("規則 3／4:帳本沒有這一檔、帳戶有 → 整份帳戶部位(讀帳 size);沒有 ledger / 帳本兩列 / 讀帳兩列 / 帳本有而讀帳沒有 → null(判不出來);兩邊都沒有 → 0;空單方向照 side",
        P({}, { BTCUSDT: { side: "long", size: 777 } }) === 777 && P(undefined, { BTCUSDT: { side: "long", size: 1 } }) === null
        && P({ BTCUSDT: { side: "long", qty: 1 }, "BTC/USDT": { side: "long", qty: 1 } }, {}) === null && P({ BTCUSDT: { side: "long", qty: 1 } }, {}) === null && P({}, {}) === 0
        && Math.round(P({ BTCUSDT: { side: "short", size: 100, qty: 0.001 } }, { BTCUSDT: { side: "short", size: 206, mark_price: 103000 } })) === -103);
      const L1 = { BTCUSDT: { side: "long", size: 100, qty: 0.001 } }, A2 = { BTCUSDT: { side: "long", size: 206, mark_price: 103000 } };
      ok("網頁 30ea6d23:對帳快照比讀帳新、或沒有讀帳結果 → 判不出來(null);讀帳較新才算;兩家持有同一標的不畫;台指期列不套時間這條",
        P(L1, A2, null, T0 + 30) === null && P(L1, A2, { account: null }) === null && Math.round(P(L1, A2)) === 103
        && P(L1, A2, { venues: { binance: V, okx: V }, account: { read_at: T0, venues: { binance: { ok: true, positions: A2 }, okx: { ok: true, positions: A2 } } } }) === null
        && (ctx.__a = [{ self_ledger: true }, { actual: { TXF: 3 }, mine: { TXF: 1 }, last: { ts: T0 + 999 } }], vm.runInContext("trManualPart(__a[0], 'TXF', true, __a[1])", ctx) === 2)); }
    ctx.TR.st.report.self_ledger = false;
    const m2 = flat(vm.runInContext("poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx));
    ok("不是帳本模式:沒有「另有手動」,表底照畫合計", !m2.some((n) => /po-manual/.test(n.className)) && m2.some((n) => /po-gate/.test(n.className)));
    ok("口數列直接比口數(帳戶口數 − 帳本口數)", /if \(lot\) \{ const a = bk\.actual\[sym\] \|\| 0, m = bk\.mine\[sym\] \|\| 0; if \(out && shrink\(a - m, m\)\) out\.acct = a; return a - m; \}/.test(src)); }
  // 「平倉」小標判不出來的三種(讀帳失敗、同標的多支策略、剛換合約舊合約還在)一律 null = 照舊標;投資組合也是
  ok("trStratHeld:任一家讀帳失敗 / 讀數過期(6 分鐘)/ 同標的還有別支 / 換合約中或帳上有別的台指期合約 / 投資組合 → null;確定帳上沒有才 false",
    /return !!e && e\.ok === false; \}\)\) return null;/.test(src) && /Date\.now\(\) - at > 6 \* 60 \* 1000\) return null;/.test(src) && /if \(Object\.keys\(stored\)\.some\(\(m\) => m !== n && keyOf\(m\) === key\)\) return null;/.test(src)
    && /if \(trTxfSpec\(key\) && \(trCtStored\(n\) !== trCt\(n\) \|\| Object\.keys\(TR_TXF_SPECS\)\.some\(\(k\) => k !== key && bk\.mine\[k\]\)\)\) return null;/.test(src) && /\(x && x\.portfolio === true\)\) return null;/.test(src));
  // 稽核 P2-1:trStratHeld 的行為(決定確認框標不標「平倉」)——帳上有 → true、確定沒有 → false、判不出來 → null
  { const held = (mut) => { ctx.TR = bag({ binance: V }); const rp = ctx.TR.st.report; rp.account.read_at = Math.floor(Date.now() / 1000); if (mut) mut(rp, ctx.TR); return vm.runInContext("TR = this.TR; trStratHeld('btc')", ctx); };
    ok("trStratHeld:帳上有這支的部位 → true;讀帳成功、帳上沒有 → false", held() === true && held((rp) => { rp.account.venues.binance.positions = {}; }) === false, J([held(), held((rp) => { rp.account.venues.binance.positions = {}; })]));
    ok("trStratHeld 判不出來 → null:讀帳失敗、讀數超過 6 分鐘、同標的另有策略、投資組合、沒連交易所",
      held((rp) => { rp.account.venues.binance = { ok: false, error: "x" }; }) === null && held((rp) => { rp.account.venues.binance.positions = {}; rp.account.read_at = Math.floor(Date.now() / 1000) - 400; }) === null
      && held((rp, T) => { rp.account.venues.binance.positions = {}; rp.config.amounts.btc2 = 5; rp.states.btc2 = { symbol: "BTCUSDT", position: -1 }; }) === null
      && held((rp, T) => { T.list[0].portfolio = true; }) === null && (ctx.TR = bag({}), vm.runInContext("TR = this.TR; trStratHeld('btc')", ctx)) === null); }
  // 稽核 v027-integ2 P2-1:模擬交易的台股(can_paper_twstock、路由 paper)、MARKET="swap" 的 2330 Type A——照目標分列的四處都要用 2330@spot 去對帳本
  { const pt = (o) => { const now = Math.floor(Date.now() / 1000); ctx.TR = bag({ paper: V }, { can_paper_twstock: true }); ctx.TR.edits = {};
      const rp = ctx.TR.st.report; rp.config.amounts = { btc: 0, tw: o.amt != null ? o.amt : 100000 }; rp.config.exchanges = { btc: "paper", tw: "paper" };
      rp.states = o.noState ? {} : { tw: { symbol: "2330", position: o.pos != null ? o.pos : 1, market: "swap" } };
      rp.account = { read_at: now, venues: { paper: { ok: true, equity: 10000, currency: "USDT", positions: {} } } };
      rp.last_reconcile = { ts: now, actual: o.held ? { "2330@spot": { side: "long", size: o.held } } : {}, gates: o.gates || {} };
      vm.runInContext("TR = this.TR;", ctx); return rp; };
    pt({ noState: true, held: 100000 });
    const cw = vm.runInContext("((trCatchPlan(TR.st.report) || {}).text || null)", ctx);
    ok("P2-1 (a) 還沒算出訊號的 swap 台股 Type A(沒有 state):補齊說明不講 2330(contribs 的 key 是 2330@spot,notYet 對得上)", !/2330/.test(cw || ""), J(cw));
    pt({ pos: 1, held: 100000 });
    const sh = vm.runInContext("trStratHeld('tw')", ctx);
    ctx.TR.edits = { tw: 0 }; ctx.BOX = null; const keepEx = vm.runInContext("trExecState", ctx);
    // 台股開盤中(不照牆上時鐘):休市時那一列標「休市中，開盤後下單」,見 check_shell_a1_save F15
    ctx.__keepTw = vm.runInContext("trTwSessionOpen", ctx);
    try { vm.runInContext('trExecState = () => "running"; trTwSessionOpen = () => true; trCfOpen({ names: trNames(), stored: trBase(), opener: null })', ctx); } finally { ctx.__keep = keepEx; vm.runInContext("trExecState = __keep; trTwSessionOpen = __keepTw;", ctx); }
    // 0.1.27 存金額框改列下一輪要送的單(A1):帳本那 2330@spot 要對得上,列「賣出 2330」整筆,取代「平倉」標記
    const cfRows = ctx.BOX && ctx.BOX.extra ? flat(ctx.BOX.extra).filter((n) => /^cf-row( |$)/.test(n.className)).map((n) => n.textContent) : [];
    ok("P2-1 (b) 帳本有 2330@spot、金額改 0:trStratHeld 是 true,存金額框列賣出 2330 帳上那 100,000", sh === true && J(cfRows) === J(["tr.cf.sell2330100,000 TWD"]), J([sh, cfRows]));
    pt({ pos: 0, held: 100000 });
    const wsN = vm.runInContext("trWaitStranded(TR.st.report)", ctx);
    ok("P2-1 (c) 訊號 0、帳本 2330@spot 100,000:「等新訊號會一直開著」算 1 檔", wsN === 1, J(wsN));
    pt({ pos: 1, amt: 100, gates: { "2330@spot": { entry_usd: 5000 } } });
    const made = [], ce = ctx.document.createElement; ctx.document.createElement = (tag) => { const n = ce(tag); made.push(n); return n; };
    try { vm.runInContext("trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx); } finally { ctx.document.createElement = ce; }
    ok("P2-1 (d) 最小進場額讀 gates[\"2330@spot\"]:金額表有這一列的門檻提示", made.some((n) => /^tr\.gateHint /.test(n.text)), J(made.filter((n) => /gate/i.test(n.text)).map((n) => n.text)));
    // Type C 含台股、MARKET="swap":每個台股成分照現股(@spot、負權重壓 0),加密成分照舊
    const tc = (ex) => { pt({}); const rp = ctx.TR.st.report; rp.config.amounts = { pc: 1000000 }; rp.config.exchanges = ex;
      rp.states = { pc: { market: "swap", weights: { 2330: 0.5, 2603: -0.2, BTCUSDT: 0.3 } } }; vm.runInContext("TR = this.TR;", ctx);
      return { t: vm.runInContext("trClientTargets(TR.st.report.config.amounts, TR.st.report.states, null)", ctx), c: Object.keys(vm.runInContext("trContribs(TR.st.report.config.amounts, TR.st.report.states, null)", ctx)).sort() }; };
    const tcP = tc({ pc: "paper" });
    ok("P2-1 Type C swap 含台股(模擬交易):2330 → 2330@spot、2603 負權重壓 0 不出列、BTCUSDT 照舊;目標與拆解同一組 key",
      J(tcP.t) === J({ "2330@spot": 500000, BTCUSDT: 300000 }) && J(tcP.c) === J(["2330@spot", "BTCUSDT"]), J(tcP));
    // P3-1:逐支看 config.exchanges[名],不看整台第一家——路由到別家(binance)的那支照它自己的 MARKET
    const mx = () => { pt({}); const rp = ctx.TR.st.report; rp.venues = { binance: V, paper: V };
      rp.config.amounts = { a: 500000, b: 300000, pc: 1000000 }; rp.config.exchanges = { a: "paper", b: "binance", pc: "binance" };
      rp.states = { a: { symbol: "2330", position: 1, market: "swap", raw_closes: { 2330: 1000 } }, b: { symbol: "2330", position: -1, market: "swap", raw_closes: { 2330: 1000 } },
        pc: { market: "swap", weights: { 2603: -0.2 } } }; vm.runInContext("TR = this.TR;", ctx); return rp; };
    const rpM = mx(), tgM = vm.runInContext("trClientTargets(TR.st.report.config.amounts, TR.st.report.states, null)", ctx), A = rpM.config.amounts, S = rpM.states;
    ctx.__m = [A, S]; const lots = (k) => vm.runInContext(`trTwLots(${J(k)}, __m[0], __m[1])`, ctx);
    ok("P3-1 多家混綁(第一家 binance):路由 paper 的 swap Type A 併進 2330@spot;路由 binance 的空頭與 Type C 負權重照留在 2330／2603(同 lib aggregate_portfolio)",
      J(tgM) === J({ "2330@spot": 500000, 2330: -300000, 2603: -200000 }), J(tgM));
    const l1 = lots("2330@spot"), l2 = lots("2330");
    ok("P3-1 多家混綁:trTwLots 2330@spot 寫 500 股(全是 paper)、2330 寫張數(binance,-300 股 → 0 張)",
      !!l1 && l1.unit === "shares" && l1.shares === 500 && !!l2 && l2.unit === "lots" && l2.shares === -300 && l2.lots === 0, J([l1, l2]));
    rpM.config.exchanges = { a: "paper", b: "", pc: "binance" };
    const l3 = lots("2330");
    ok("P3-1 路由空字串的策略(解綁後還沒存)不算進 trTwLots(同 reporter tw_lots、lib 跳過)", l3 === null && lots("2330@spot").shares === 500, J([l3, lots("2330@spot")]));
    const tgU = vm.runInContext("trClientTargets(TR.st.report.config.amounts, TR.st.report.states, null)", ctx), cU = vm.runInContext("trContribs(TR.st.report.config.amounts, TR.st.report.states, null)", ctx);
    ok("路由空字串的策略(解綁後還沒存)在目標與拆解都貢獻 0、那一列照出(同 lib aggregate_portfolio 的 unrouted 列、網頁 pfTargetParts)",
      J(tgU) === J({ "2330@spot": 500000, 2330: 0, 2603: -200000 }) && cU["2330"].length === 1 && cU["2330"][0].v === 0 && cU["2330"][0].x === -1, J([tgU, cU["2330"]]));
    const tgt = () => Object.keys(vm.runInContext("trClientTargets(TR.st.report.config.amounts, TR.st.report.states, null)", ctx)).sort();
    rpM.config.exchanges = { b: "binance", pc: "binance" };
    ok("P3-1 a 還沒有路由紀錄、同時綁多家(binance＋paper):不當模擬交易", J(tgt()) === J(["2330", "2603"]));
    rpM.venues = { paper: V, president: V };
    ok("a 沒有路由紀錄、同時綁多家而且第一家就是 paper(paper＋president):仍不當模擬交易(同網頁 pfPaperOf、runtime 只繼承唯一綁著那家)", J(tgt()) === J(["2330", "2603"]), J(tgt()));
    rpM.venues = { paper: V };
    ok("沒有路由紀錄、只綁模擬交易一家:a 當模擬交易併進 2330@spot(runtime 存檔時會繼承它),路由 binance 的 b 照留 2330", J(tgt()) === J(["2330", "2330@spot", "2603"]), J(tgt())); }
  // 回歸(v027-integ2 實機):一家交易所都沒綁(venues {})時 runtime 沒有可繼承的,每支路由都是 ""——那是「只看訊號」,
  // 目標、拆解、張數照訊號算(trRouteBlank 只在有綁交易所時才算沒路由);不是模擬交易,台股寫整張,0 張帶原因小字
  { const nv = (amounts, states) => { ctx.TR = bag({}, { can_paper_twstock: true }); ctx.TR.edits = {}; const rp = ctx.TR.st.report;
      rp.config.amounts = amounts; rp.config.exchanges = {}; Object.keys(amounts).forEach((n) => { rp.config.exchanges[n] = ""; });
      rp.states = states; rp.quote_ccy = {}; Object.keys(amounts).forEach((n) => { rp.quote_ccy[n] = "TWD"; }); rp.last_reconcile = null;
      vm.runInContext("TR = this.TR;", ctx); ctx.__m = [amounts, states];
      return { t: vm.runInContext("trClientTargets(__m[0], __m[1], null)", ctx), c: vm.runInContext("trContribs(__m[0], __m[1], null)", ctx),
        lots: (k) => vm.runInContext(`trTwLots(${J(k)}, __m[0], __m[1])`, ctx), paper: (n) => vm.runInContext(`trPaperOf(${J(n)})`, ctx),
        cells: () => flat(vm.runInContext("poSigTable(TR.st.report, __m[0], __m[1], 'cfg')", ctx)) }; };
    const C = nv({ c: 1000000 }, { c: { market: "spot", weights: { 2330: 0.5, 2603: 0.3 }, raw_closes: { 2330: 2420, 2603: 200 }, raw_close_dates: { 2330: "2026-10-16", 2603: "2026-10-16" } } });
    const c1 = C.lots("2330@spot"), c2 = C.lots("2603@spot"), cc = C.cells().map((n) => n.textContent || n.text || "");
    ok("沒綁交易所、台股 Type C 路由 \"\":目標與拆解照訊號(不是 0)、不是模擬交易、張＋零股(2603 1,500 股 → 1 張 500 股;2330 206 股 → 0 張 206 股)",
      J(C.t) === J({ "2330@spot": 500000, "2603@spot": 300000 }) && C.c["2330@spot"][0].v === 500000 && C.paper("c") === false
      && !!c1 && c1.unit === "lots" && c1.lots === 0 && c1.odd === 206 && c1.shares === 206 && !!c2 && c2.unit === "lots" && c2.lots === 1 && c2.odd === 500, J([C.t, c1, c2]));
    ok("沒綁交易所、台股 Type C:總訊號部位表寫「1 張 500 股」「206 股」,不寫 0 張、不寫 0 TWD",
      cc.some((x) => x === 'po.twLot {"n":"1"} po.twShares {"n":"500"}300,000 TWD') && cc.some((x) => x === 'po.twShares {"n":"206"}500,000 TWD') && !cc.some((x) => /twLotsZero|po\.twLots \{"n":"0"\}/.test(x)), J(cc.filter((x) => /^po\.tw/.test(x))));
    const A = nv({ a: 5000000 }, { a: { symbol: "2330", position: 1, market: "swap", raw_closes: { 2330: 2420 }, raw_close_dates: { 2330: "2026-10-16" } } });
    const a1 = A.lots("2330"), ac = A.cells().map((n) => n.textContent || n.text || "");
    ok("沒綁交易所、台股 Type A 路由 \"\":目標 5,000,000、2330 寫 2 張(swap 照自己的 MARKET,不併 @spot)",
      J(A.t) === J({ 2330: 5000000 }) && !!a1 && a1.unit === "lots" && a1.lots === 2 && ac.some((x) => /^po\.twLots /.test(x) && x.includes('"n":"2"')), J([A.t, a1, ac.filter((x) => /^po\.tw/.test(x))])); }
  // 0.1.28 Wei Mac 實測:沒綁交易所時存的台股組合(路由 "")、之後綁模擬交易、還沒重存——配置頁是存檔前的編輯面,照存檔後(runtime 繼承唯一綁著那家)畫股數,
  // 不是 0 TWD;自動下單 › 部位與對帳那條照對帳器現況(沒路由 = 0)
  { ctx.TR = bag({ paper: V }, { can_paper_twstock: true }); ctx.TR.edits = {}; const rp = ctx.TR.st.report;
    const am = { c: 1000000 }, sts = { c: { market: "swap", weights: { 2330: 0.5 }, raw_closes: { 2330: 1000 }, raw_close_dates: { 2330: "2026-10-21" } } };
    rp.config.amounts = am; rp.config.exchanges = { c: "" }; rp.states = sts; rp.quote_ccy = { c: "TWD" }; rp.last_reconcile = null;
    vm.runInContext("TR = this.TR;", ctx); ctx.__m = [am, sts];
    const cells = flat(vm.runInContext("poSigTable(TR.st.report, __m[0], __m[1], 'cfg')", ctx)).map((n) => n.textContent || n.text || "");
    const live = vm.runInContext("trClientTargets(__m[0], __m[1], null)", ctx);
    ok("綁模擬交易後、路由還是 \"\"(存檔前):配置頁台股寫 500 股＋小字 500,000 TWD,不是 0 TWD;對帳現況(trClientTargets)照舊 0、離開配置頁後不殘留存檔後的路由",
      cells.some((x) => x === 'po.twShares {"n":"500"}500,000 TWD') && !cells.some((x) => /^0 TWD$/.test(x)) && J(live) === J({ 2330: 0 })
      && vm.runInContext("trPaperOf('c') === false && trRouteBlank('c') === true", ctx), J([cells.filter((x) => /TWD|tw/.test(x)), live]));
    // 金額表「部位」欄同一個口徑:台股投資組合做空 2330(權重 −0.5),存檔後路由模擬交易 = 現股、空頭壓 0(lib aggregate_portfolio)→ 空手;照現況(沒路由)會畫成空 500,000
    sts.c.weights = { 2330: -0.5 }; ctx.TR.sig = {};
    const pos = flat(vm.runInContext("trAmountTable(['c'], __m[0], __m[1])", ctx)).filter((n) => n.tag === "td" && /\bpos\b/.test(n.className)).map((n) => n.textContent);
    ok("綁模擬交易後、路由還是 \"\"(存檔前):配置頁金額表的部位欄照存檔後算(台股現股空頭壓 0 → 空手＋副行 tr.paperTwNoShort),不畫成空單", pos.length === 1 && pos[0] === "tr.flattr.paperTwNoShort", J(pos));
    const tip = flat(vm.runInContext("trAmountTable(['c'], __m[0], __m[1])", ctx)).filter((n) => n.tag === "td" && /c-sym/.test(n.className)).map((n) => n.title);
    ok("…代號格 tooltip 不再寫「（目前空手）」(原因在部位格,設計稽核 M1)", tip.length === 1 && !/typecMembersFlat/.test(tip[0]) && /tr\.typecMembers /.test(tip[0]), J(tip));
    // 單一標的同一條(稽核 B-2):台股做空、存檔後路由模擬交易 → 空手＋副行;加密現貨的空頭會抵別支的多單,不壓
    const one = (sym, market) => { const am1 = { s: 100000 }, st1 = { s: { symbol: sym, position: -1, market } };
      rp.config.amounts = am1; rp.config.exchanges = { s: "" }; rp.states = st1; rp.quote_ccy = { s: "TWD" }; ctx.__m = [am1, st1];
      ctx.TR.list = [{ name: "s", displayName: "S", hasBacktest: true, symbol: sym, market }];
      return flat(vm.runInContext("trAmountTable(['s'], __m[0], __m[1])", ctx)).filter((n) => n.tag === "td" && /\bpos\b/.test(n.className)).map((n) => n.textContent); };
    const twA = one("2330", "swap"), btcSpot = one("BTCUSDT", "spot");
    ok("單一標的台股做空、存檔後路由模擬交易:部位欄空手＋「模擬盤不放空台股」;加密現貨做空照舊寫空", J(twA) === J(["tr.flattr.paperTwNoShort"]) && /^tr\.rel\.short /.test(btcSpot[0] || ""), J([twA, btcSpot]));
    // 設計稽核 r2 S4:投資組合寫 MARKET = "spot" 被壓成空手 → 副行「現貨不放空」;同時是模擬台股也寫現貨那句
    const tcPos = (weights, market) => { const am1 = { s: 100000 }, st1 = { s: { market, weights } };
      rp.config.amounts = am1; rp.config.exchanges = { s: "" }; rp.states = st1; ctx.__m = [am1, st1];
      ctx.TR.list = [{ name: "s", displayName: "S", hasBacktest: true, symbol: null, portfolio: true, market, universe: Object.keys(weights) }];
      return flat(vm.runInContext("trAmountTable(['s'], __m[0], __m[1])", ctx)).filter((n) => n.tag === "td" && /\bpos\b/.test(n.className)).map((n) => n.textContent); };
    const spotC = tcPos({ BTCUSDT: -0.5 }, "spot"), spotTw = tcPos({ 2330: -0.5 }, "spot"), swapTw = tcPos({ 2330: -0.5 }, "swap");
    ok("投資組合空頭被壓成空手:現貨 → tr.spotNoShort(加密、台股同時是模擬也一樣);合約台股路由模擬 → tr.paperTwNoShort",
      J(spotC) === J(["tr.flattr.spotNoShort"]) && J(spotTw) === J(["tr.flattr.spotNoShort"]) && J(swapTw) === J(["tr.flattr.paperTwNoShort"]), J([spotC, spotTw, swapTw])); }
  // post-connect-flow 第 7 列:回報的 states 裡還沒有這支(還沒跑出第一次 live tick)→ 部位「—」+ tooltip;有這支、position 0 → 空手
  { ctx.TR = bag({}); ctx.TR.st.report.states = { tw: { symbol: "2330", position: 1, market: "spot" } }; ctx.TR.edits = {};
    const am = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx));
    const pc = am.filter((n) => n.tag === "td" && /\bpos\b/.test(n.className)), tip = am.filter((n) => n.title === "tr.sigNotYet");
    ok("金額表:states 缺 btc → 部位「—」,tooltip tr.sigNotYet;tw 照常 多＋副行訊號 ×1.00;沒有獨立的訊號欄", pc.some((n) => n.textContent === "—" && n.title === "tr.sigNotYet")
      && pc.some((n) => /^tr\.rel\.long /.test(n.textContent) && n.textContent.includes('tr.sigLine {"x":"×1.00"}')) && tip.length === 1 && !am.some((n) => /\bsig\b/.test(n.className)), J(pc.map((n) => n.textContent)));
    const cfg = flat(vm.runInContext("poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'cfg')", ctx));
    ok("總訊號部位表:states 缺 btc → BTCUSDT 目標「—」(tooltip tr.sigNotYet),不是 0", cfg.some((n) => n.tag === "td" && n.textContent === "—" && n.title === "tr.sigNotYet"));
    ctx.TR.st.report.states.btc = { symbol: "BTCUSDT", position: 0 };
    const am0 = flat(vm.runInContext("trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx));
    ok("狀態裡有 btc、position 0 → 部位寫空手,沒有 tr.sigNotYet", am0.some((n) => n.tag === "td" && /\bpos\b/.test(n.className) && n.textContent === "tr.flat") && !am0.some((n) => n.title === "tr.sigNotYet")); }
  // post-connect-flow 第 4 列:配置頁「去啟動」那一列,envHeadState 每個值都列舉
  { ctx.TR = bag({ binance: V });
    const k = (st) => vm.runInContext("trGoStartKey(" + J(st) + ", TR.st.report)", ctx);
    const all = { running: null, unconfirmed: null, dead: "po.goIdle", halted: "po.goHalt", loading: null, unknown: null, setup: null, noaccount: null };
    ok("trGoStartKey:running／unconfirmed 不畫;dead 還沒開始下單;halted 下單已暫停;loading／unknown／setup／noaccount 不畫;不認得的狀態不畫",
      Object.keys(all).every((st) => k(st) === all[st]) && k("whatever") === null, J(Object.keys(all).map((st) => [st, k(st)])));
    // 列舉才算沒漏:trExecState／envHeadState 回的每一個字面都在表上
    const states = [...new Set([...cutF(src, "trExecState").matchAll(/return "([a-z]+)"/g), ...cutF(src, "envHeadState").matchAll(/"([a-z]+)"/g)].map((m) => m[1]))].filter((x) => x !== "running" || true);
    ok("trExecState／envHeadState 會回的每個狀態都在 trGoStartKey 的表上", states.filter((x) => ["running", "unconfirmed", "dead", "halted", "loading", "unknown", "setup", "noaccount"].indexOf(x) < 0 && !/^(stopped|cloud)$/.test(x)).length === 0, J(states));
    ctx.TR.st.report.config.amounts = { btc: 0, tw: 0 };
    ok("沒有這家能下的金額:dead 也不畫", k("dead") === null);
    ok("「去啟動」那一列:過場中(TR.pending)、要確認帳戶、金鑰被拒都不畫(自動下單頁的出口不是啟動鈕)",
      /const goKey = !dirty && !routeDirty \? trCfgGoKey\(cfgBad\) : null;/.test(src)
      && /function trCfgGoKey\(cfgBad\) \{\n(?:[^\n]*\n)?  if \(trMulti\(trWholeReport\(\)\)\) return TR\.save !== "failed" && !cfgBad \? trGoAcctKey\(\) : null;\n  return TR\.save !== "failed" && !cfgBad && !TR\.pending && !trAcctAsk\(trReport\(\)\) && !trKeyBad\(TR\.env\) \? trGoStartKey/.test(src));
    ctx.TR = bag({ binance: V }); ctx.TR.edits = {}; vm.runInContext('envHeadState = () => "dead";', ctx);
    const a = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx));
    vm.runInContext('envHeadState = () => "running";', ctx); const a2 = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx));
    ctx.TR = bag({ binance: V }); ctx.TR.edits = {}; ctx.TR.pending = { want: "running" }; vm.runInContext('envHeadState = () => "dead";', ctx);
    const a3 = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx));
    ctx.TR.pending = null; ctx.TR.st.report.halt = { halted: true }; ctx.TR.st.report.account_guard = { book_hold: { venue: "binance", ask: true } }; vm.runInContext('envHeadState = () => "halted";', ctx);
    const a4 = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx)); vm.runInContext('envHeadState = () => "running";', ctx);
    ok("沒改金額、沒在下單(dead):儲存列的位置是「還沒開始下單 ·〔到自動下單啟動〕」(btn-fill, fk go-start)", a.some((n) => n.text === "po.goIdle") && a.some((n) => n.dataset && n.dataset.fk === "go-start" && n.text === "po.goBtn") && !a2.some((n) => n.dataset && n.dataset.fk === "go-start")
      && !a3.some((n) => n.dataset && n.dataset.fk === "go-start") && !a4.some((n) => n.dataset && n.dataset.fk === "go-start")); }
  // 策略組合儲存列:一家都沒連時講「還沒連接交易所」＋〔連接交易所〕(同網頁 46c27902a);綁定中、失敗、開通中、沒金額不出
  { const k = (mut) => { ctx.TR = bag({}); ctx.TR.edits = {}; ctx.TR.st.report.config.amounts = { btc: 500 }; if (mut) mut(ctx.TR, ctx.TR.st.report); vm.runInContext("TR = this.TR", ctx); return vm.runInContext("trGoStartKey('noaccount', TR.st.report)", ctx); };
    ok("noaccount:一家都沒連、有金額 → tr.noAccount", k() === "tr.noAccount", k());
    ok("noaccount:沒金額不出", k((S, r) => { r.config.amounts = { btc: 0 }; }) === null);
    ok("noaccount:綁定中／失敗(回報帶金鑰、還沒成對)不出", k((S, r) => { r.venues = { binance: { credentials: true, pair: false } }; }) === null);
    ok("noaccount:券商開通中不出", k((S, r) => { r.president_connect = { worker: { status: "running" } }; }) === null && k((S, r) => { r.capital_local_connect = { worker: { status: "running" } }; }) === null);
    ok("noaccount:雲端剛送出連接、等回報不出", k((S) => { S.cxSaved = { venue: "binance", at: Date.now() }; }) === null);
    ctx.TR = bag({}); ctx.TR.edits = {}; ctx.TR.st.report.config.amounts = { btc: 500 }; vm.runInContext('envHeadState = () => "noaccount";', ctx);
    let opened = 0; ctx.cxModalOpen = () => { opened++; }; vm.runInContext("cxModalOpen = this.cxModalOpen", ctx);
    const a = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx)), go = a.find((n) => n.dataset && n.dataset.fk === "go-connect");
    vm.runInContext('envHeadState = () => "running";', ctx); if (go) go.on.click();
    ok("儲存列:「還沒連接下單帳戶」＋〔連接帳戶〕,按了開連接框", a.some((n) => n.text === "tr.noAccount") && !!go && go.text === "cx.connect" && opened === 1, J(a.map((n) => n.text).filter(Boolean)));
    const S0 = new Function(fs.readFileSync(path.join(R, "strings.js"), "utf8") + "\nreturn STRINGS;")();
    ok("字:zh「還沒連接下單帳戶」(模擬與期貨商也算,spec desktop-ui-fixes §5)「連接帳戶」", S0.zh["tr.noAccount"] === "還沒連接下單帳戶" && S0.zh["cx.connect"] === "連接帳戶"); }
  // 第 5′ 列:這家能下的金額——統一只算台指期、模擬交易不算台股(台指期算);標的不明不扣
  { const f = (vid, list, amounts, states) => { ctx.TR = { list, env: "local" }; return vm.runInContext("trTradableFunded(" + J({ venues: { [vid]: V }, config: { amounts }, states: states || {} }) + ")", ctx); };
    ok("trTradableFunded:統一 + 只有 BTC 有金額 → 0(Z,啟動下單停用);統一 + 台指期 → 1;模擬 + 台股 → 0、模擬 + 台指期 → 1;Binance 照算;標的不明 → 算",
      f("president", [{ name: "b", symbol: "BTCUSDT" }], { b: 5000 }) === 0 && f("president", [{ name: "x", symbol: "TXF" }, { name: "b", symbol: "BTCUSDT" }], { x: 1, b: 5000 }) === 1
      && f("paper", [{ name: "t", symbol: "2330", twd: true }], { t: 1000 }) === 0 && f("paper", [{ name: "x", symbol: "TXF", twd: true }], { x: 1 }) === 1
      && (ctx.TR = { list: [{ name: "t", symbol: "2330", twd: true }], env: "local" }, vm.runInContext("trTradableFunded(" + J({ venues: { paper: V }, config: { amounts: { t: 1000 } }, states: {}, can_paper_twstock: true }) + ")", ctx)) === 1
      && f("binance", [{ name: "b", symbol: "BTCUSDT" }], { b: 1 }) === 1 && f("president", [], { q: 1 }) === 1 && f("president", [], { q: 1 }, { q: { symbol: "BTCUSDT" } }) === 0
      // 同 runtime NOT_TXF:不去 R1(TXFR1 不算);投資組合在統一下算不能下(稽核第三輪 P1-A)
      && f("president", [{ name: "r", symbol: "TXFR1" }], { r: 1 }) === 0 && f("president", [{ name: "pf", portfolio: true }], { pf: 1 }) === 0
      && f("president", [], { w: 1 }, { w: { weights: { "2330": 1 } } }) === 0 && f("binance", [{ name: "pf", portfolio: true }], { pf: 1 }) === 1); }
  // 第 5 列:Blave 重開過(app)但沒有金額、帳本沒有部位、不是 ZH → 不講重開
  { const R = (extra) => Object.assign({ venues: { binance: V }, config: { amounts: {} }, states: {}, daemon: { reconciler: { running: false, wanted: false } }, reconciler: { heartbeat_at: 9 }, halt: { halted: false } }, extra || {});
    ctx.TR = { list: [], env: "local" }; const q = (r) => vm.runInContext("trAppRestartQuiet(" + J(r) + ")", ctx);
    // Wei 12-15 裁示 8:頁首不再出〔解除暫停〕、不看 selfOrdering——暫停中也照這條判
    ok("trAppRestartQuiet:沒金額、帳本空 → true(暫停中也一樣);有金額 / 帳本有部位 / 下單程式在跑 → false",
      q(R()) === true && q(R({ config: { amounts: { a: 1 } } })) === false && q(R({ last_reconcile: { ledger: { BTCUSDT: { side: "long", size: 5 } } } })) === false
      && q(R({ halt: { halted: true } })) === true && q(R({ daemon: { reconciler: { running: true } } })) === false);
    // 頁首簡化 §7:解除連接後又連回來(金額全是 0)不落這條,講「已暫停，停損也不執行 · 還沒有策略設定金額」
    ok("狀態行:halted 而且 trAppRestartQuiet → tr.notStarted(不講重開);解除連接後又連回來那一態除外", /if \(!ask && !done && trAppRestartQuiet\(r\) && !\(trHeadSimple\(r, TR\.acctDone\) && \/\^\(\?:exchange unbound\|venue rebind\|first bind\)\/\.test\(String\(\(r\.halt && r\.halt\.reason\) \|\| ""\)\)\)\) p = P\(t\("tr\.s\.off"\), t\("tr\.notStarted"\)\);/.test(src)); }
  // 第 8 列:補齊會送出的單(取自部位表的差額)
  { ctx.TR = bag({ binance: V }); ctx.TR.st.report.account.read_at = Math.floor(Date.now() / 1000);
    const w = vm.runInContext("TR = this.TR; ((trCatchPlan(TR.st.report) || {}).text || null)", ctx);
    ok("補齊說明:BTC 目標 500、帳上 400 → 「會買進 BTC 100 USDT」(標的不寫計價幣,同網頁);台股(交易所不交易)不列", /tr\.opt\.catchWill \{"side":"tr\.opt\.buy","sym":" BTC","n":"100 USDT"\}/.test(w) && !/2330/.test(w), w);
    ctx.TR.st.report.config.amounts.btc = 400;   // 目標 = 帳上:差額 0 → 不講會送什麼單(沒有單)
    ok("補齊說明:差額為 0(目標 400、帳上 400)→ 不出「會買進…」;有差額時才出", vm.runInContext("((trCatchPlan(TR.st.report) || {}).text || null)", ctx) === null);
    { const none = vm.runInContext("JSON.stringify(trCatchPlan(TR.st.report))", ctx); ctx.TR.st.report.config.amounts.btc = 500;
      const one = vm.runInContext("trCatchPlan(TR.st.report)", ctx); ctx.TR.st.report.config.amounts.btc = 400;
      const unknown = vm.runInContext("trCatchPlan(Object.assign({}, TR.st.report, { venues: {} }))", ctx);
      // spec 0158-catchup-intro §1.3:預選補齊要分得出「沒有單」和「不知道」
      ok("trCatchPlan:讀過帳沒有單 → { text: null, n: 0, key: \"\" };有一筆 → n = 1、key 是「方向標的 數量」(不含股名,同網頁);沒連交易所(不知道)→ null",
        none === '{"text":null,"n":0,"key":"","items":[],"used":[]}' && JSON.stringify(one.items) === '[{"k":"+BTCUSDT","q":100,"exact":false}]' && !!one && one.n === 1 && /tr\.opt\.catchWill/.test(one.text) && one.key === "+BTCUSDT 100 USDT" && unknown === null, [none, one, unknown]); }
    // 停損自己平掉的還記在帳本上(book_size):訊號沒變機器不補買,啟動框的「補齊」不講那一筆;金額加了,只講真的會買的
    { const rp = ctx.TR.st.report, sv = JSON.stringify([rp.self_ledger, rp.last_reconcile, rp.config.amounts]);
      rp.self_ledger = true; rp.last_reconcile = Object.assign({}, rp.last_reconcile, { ledger: { BTCUSDT: { side: "long", size: 0, qty: 0, book_size: 400 } } });
      const plan = (amt) => { rp.config.amounts.btc = amt; return vm.runInContext("JSON.stringify((trCatchPlan(TR.st.report) || {}).items)", ctx); }, a = plan(400), b = plan(500), c = plan(300);
      // 停損平掉一部分:門檻(進場 100／減倉 50)拿整本比,同機器(lib/portfolio 的對帳):整本 480、剩 120、目標 400 → 賣 80
      rp.last_reconcile = Object.assign({}, rp.last_reconcile, { gates: { BTCUSDT: { entry_usd: 100, reduce_usd: 50, close_usd: 10 } }, ledger: { BTCUSDT: { side: "long", size: 120, qty: 0.002, book_size: 480 } } });
      const part = plan(400), strand = vm.runInContext("trWaitStranded(TR.st.report)", ctx), under = plan(440), strand2 = vm.runInContext("trWaitStranded(TR.st.report)", ctx);
      // 機器先拿整本過門檻才截到剩下的:停損剩 5、目標 400 → 賣 5;剩 0 後翻向、新倉 10 低於進場門檻 → 沒有單
      const left = (size) => { rp.last_reconcile = Object.assign({}, rp.last_reconcile, { ledger: { BTCUSDT: { side: "long", size, qty: size / 60000, book_size: 480 } } }); }, st0 = rp.states.btc.position;
      left(5); const few = plan(400), few2 = vm.runInContext("trWaitStranded(TR.st.report)", ctx);
      left(0); rp.states.btc.position = -1; const flip = plan(10), flip2 = plan(200); rp.states.btc.position = st0;
      ok("trCatchPlan、trWaitStranded:停損剩 5 → 賣 5、算一檔;停損平光後翻向,新倉低於進場門檻 → 沒有單,過門檻 → 賣", few === '[{"k":"-BTCUSDT","q":5,"exact":false}]' && few2 === 1 && flip === "[]" && flip2 === '[{"k":"-BTCUSDT","q":200,"exact":false}]', [few, few2, flip, flip2]);
      // 同標的有一支沒連交易所(快照列 unrouted):機器整列不動,不講;連上了(路由有值)、快照過舊就照講
      const ex0 = rp.config.exchanges, unr = (route, ts) => { rp.config.exchanges = Object.assign({}, ex0, { other: route }); left(300);
        rp.last_reconcile = Object.assign({}, rp.last_reconcile, { ts, target: { BTCUSDT: { side: "long", size: 480, gated: true, unrouted: ["other"], contributors: [{ strategy: "btc", position: 1 }] } } }); return plan(240); }, iso = (ms) => new Date(ms).toISOString().slice(0, 19);
      const u = [unr("", iso(Date.now())), unr("binance", iso(Date.now())), unr("", iso(Date.now() - 864e5))]; rp.config.exchanges = ex0; if (ex0 === undefined) delete rp.config.exchanges;
      ok("trCatchPlan:同標的有一支沒連交易所 → 不講;連上了、快照過舊 → 照講", u[0] === "[]" && u.slice(1).every((x) => x === '[{"k":"-BTCUSDT","q":240,"exact":false}]'), u);
      [rp.self_ledger, rp.last_reconcile, rp.config.amounts] = JSON.parse(sv); if (rp.self_ledger == null) delete rp.self_ledger;
      ok("trCatchPlan、trWaitStranded:停損平掉一部分,門檻看整本 → 賣 80、算一檔;差 40 不到減倉門檻 → 沒有單、不算",
        part === '[{"k":"-BTCUSDT","q":80,"exact":false}]' && strand === 1 && under === "[]" && strand2 === 0, [part, strand, under, strand2]);
      ok("trCatchPlan:停損平光、訊號沒變 → 沒有單;金額 400→500 只買 100;400→300 沒有單", a === "[]" && b === '[{"k":"+BTCUSDT","q":100,"exact":false}]' && c === "[]", [a, b, c]); }
    /* 多帳戶 F M2／P1-4:真的 trAcctLens＋trCatchPlan＋trBook。兩個 Binance 帳戶,帳本與金額不同:帳戶框的單是那個帳戶的差額(不是原本那個帳戶的帳本),
       整機框兩個帳戶各一列、計畫句的金額是兩欄加總 */
    { const keep = ctx.TR; ctx.TR = bag({ binance: V, binance__a2: { credentials: true, pair: true, order: false, account: false } }); const rp = ctx.TR.st.report, now = Math.floor(Date.now() / 1000);
      rp.config.allocations = { btc: { binance: 500, binance__a2: 300 } }; rp.config.amounts = { btc: 500, tw: 0 };
      rp.last_reconcile = { ts: now, actual: { BTCUSDT: { side: "long", size: 400 } } }; rp.account.read_at = now - 100;
      rp.trade_accounts = [{ id: "binance", name: "主", bound: true, halt: {} },
        { id: "binance__a2", name: "副", bound: true, halt: {}, account: { ok: true, equity: 5000, currency: "USDT", positions: { BTCUSDT: { side: "long", size: 100 } }, read_at: now - 100 },
          last_reconcile: { ts: now, actual: { BTCUSDT: { side: "long", size: 100 } } } }];
      const a2 = vm.runInContext("TR = this.TR; trLensRun({ id: 'binance__a2', name: '副' }, () => trCatchPlan(trReport()))", ctx);
      const a1 = vm.runInContext("trLensRun({ id: 'binance', name: '主' }, () => trCatchPlan(trReport()))", ctx);
      const whole = vm.runInContext("trCatchWhole(TR.st.report)", ctx), amts = vm.runInContext("JSON.stringify(trWholeAmounts(TR.st.report))", ctx), back = vm.runInContext("TR.st.report === this.TR.st.report && !TR.st.report.__acct", ctx);
      ok("M2 帳戶框(真的 trAcctLens＋trCatchPlan):加開帳戶目標 300、它自己的帳本 100 → 買進 BTC 200 USDT;原本那個帳戶 500 − 400 → 100(各用各的帳本與那一欄)",
        !!a2 && /"sym":" BTC","n":"200 USDT"/.test(a2.text) && a2.n === 1 && !!a1 && /"sym":" BTC","n":"100 USDT"/.test(a1.text), [a2 && a2.text, a1 && a1.text]);
      ok("P1-4 整機框:兩個帳戶各一列(帳戶名在前)、計畫句金額是兩欄加總、跑完報告換回原本那份",
        !!whole && whole.who === true && whole.n === 2 && J(whole.rows.map((x) => x.who)) === J(["主", "副"]) && /100 USDT/.test(whole.rows[0].text) && /200 USDT/.test(whole.rows[1].text)
        && amts === J({ btc: 800, tw: 0 }) && back === true, [whole, amts]);
      delete rp.trade_accounts;
      ok("…多帳戶但清單還沒帶(只從 allocations 看得出):整機補齊單不知道(null),不只列原本那個帳戶", vm.runInContext("trCatchWhole(TR.st.report)", ctx) === null);
      ctx.TR = keep; vm.runInContext("TR = this.TR;", ctx); }
    // 開發版截圖 12-16(同綁 Binance＋群益):補齊那一行只看排第一的那家,路由到群益的台指期那一腿不列;每一腿都寫帳戶幣 USDT(SOLUSDC 應是 USDC)。
    // 改成照每檔貢獻策略的路由判這家交不交易、幣別照標的自己的計價(spec display-ccy §4.1、§4.2)
    { const keep = ctx.TR; ctx.TR = bag({ binance: V, capital: V }); const rp = ctx.TR.st.report;
      ctx.TR.list.push({ name: "sol", displayName: "SOL", hasBacktest: true, symbol: "SOLUSDC" }, { name: "txf", displayName: "TXF", hasBacktest: true, symbol: "TXF" });
      rp.config.amounts = { btc: 500, sol: 800, txf: 2, tw: 0 }; rp.config.exchanges = { btc: "binance", sol: "binance", txf: "capital", tw: "binance" };
      rp.quote_ccy = { btc: "USDT", sol: "USDC", tw: "TWD" }; Object.assign(rp.states, { sol: { symbol: "SOLUSDC", position: 1 }, txf: { symbol: "TXF", position: 1 } });
      rp.account.venues.capital = { ok: true, equity: 2000000, currency: "TWD", positions: {} };
      const two = vm.runInContext("TR = this.TR; trCatchPlan(TR.st.report)", ctx); ctx.TR = keep; vm.runInContext("TR = this.TR;", ctx);
      ok("補齊說明同綁 Binance＋群益:台指期那腿(路由到群益)照列 2 口;SOLUSDC 寫 USDC、BTCUSDT 寫 USDT,不一律寫帳戶幣",
        !!two && /"sym":" tr\.txfProd\.txf","n":"2 tr\.lotsUnit"/.test(two.text + two.bare) && /"sym":" SOL","n":"800 USDC"/.test(two.text) && /"sym":" BTC","n":"100 USDT"/.test(two.text) && two.n === 3, two && two.text); }
    /* 補齊會加在用戶自己那份上面(plan.held,designer ledger-short-copy §6):開倉方向的單、帳戶同方向有 Blave 沒記的部位才算 */
    { const keep = ctx.TR, now = Math.floor(Date.now() / 1000), h = (pos, book, o) => { ctx.TR = bag({ binance: V }); const rp = ctx.TR.st.report; rp.self_ledger = true; rp.config.amounts = { btc: 500, tw: 0 }; rp.states.btc.position = (o || {}).at === undefined ? 1 : o.at;
        rp.last_reconcile = { ts: now - 200, ledger: book ? { BTCUSDT: { side: "long", size: book * 50000, qty: book } } : {} }; rp.account.read_at = now - 100;
        rp.account.venues.binance.positions = pos ? { BTCUSDT: { side: pos > 0 ? "long" : "short", size: Math.abs(pos) * 50000, mark_price: 50000 } } : {}; Object.assign(rp, (o || {}).rep);
        const p = vm.runInContext("TR = this.TR; trCatchPlan(TR.st.report)", ctx); return p && p.n ? (p.held || []).map((x) => [x.sym, x.side, x.n].join("|")).join() + (p.over ? " over" : "") : "no plan"; };
      const at = (ts, ledger, act) => ({ rep: { last_reconcile: { ts, ledger, actual: act ? { BTCUSDT: { side: "long", size: act } } : {} } } }), L = (o) => ({ BTCUSDT: Object.assign({ side: "long", size: 250, qty: 0.005 }, o) });
      const got = [h(0.1, 0), h(0.105, 0.005), h(-0.1, 0), h(0.005, 0.005), h(0.1, 0.02), h(-0.1, 0, { at: -1 }), h(0.1, 0, { rep: { self_ledger: false } }), h(0.1, 0, { rep: { last_reconcile: { ts: now - 200, needs_baseline: { reason: "x" } } } }), h(0.1, 0.005, { rep: { last_reconcile: { ts: now, ledger: { BTCUSDT: { side: "long", size: 250, qty: 0.005 } } } } })];
      ctx.TR = keep; vm.runInContext("TR = this.TR;", ctx);
      ok("補齊那張是加倉、帳戶同方向另有部位:列出那份(數量同部位表「另有手動」);方向相反、帳戶跟紀錄一樣、補齊是減倉、不是只管自己那份、紀錄還沒建、讀帳比對帳舊都不出",
        J(got) === J(["BTC|tm.sideLong|5,000 USDT over", "BTC|tm.sideLong|5,000 USDT over", "", "", "", "BTC|tm.sideShort|5,000 USDT over", "", "no plan", ""]), got);
      const got2 = [h(0.1, 0, at(now, L(), 5000)), h(0, 0, at(now, L(), 0)), h(0.005, 0, at(now - 200, L({ legacy: true }))), h(0, 0.005), h(0.001, 0, { rep: { last_reconcile: null } }), h(0, 0, { rep: { last_reconcile: null } }), h(-0.1, 0, { rep: { last_reconcile: null } }),
        h(0.1, 0, at(now, L({ held: 0.1 }), 5000)), h(0.005, 0, at(now, L({ held: 0.005 }), 250)), h(0.1, 0, at(now, {}, 5000)), h(0.1, 0, at(now, L({ held: 0.1, legacy: true }), 5000))];
      ctx.TR = keep; vm.runInContext("TR = this.TR;", ctx);
      ok("預選等新訊號(plan.over):帳戶同方向有部位、又算不出是不是比紀錄多(對帳比讀帳新、紀錄沒有數量、帳本還沒建)也算;帳戶那邊沒有、比紀錄少、方向相反都不算。對帳比讀帳新(剛按完暫停)但快照帶同一刻的帳戶數量:照它算得出來",
        J(got2) === J([" over", "", " over", "", " over", "", "", "BTC|tm.sideLong|4,750 USDT over", "", "BTC|tm.sideLong|5,000 USDT over", " over"]), got2); }
    /* 沒有帳本可看、機器能只等新訊號(can_wait_start):帳戶上同方向有部位的標的機器可能照整份買,畫面不猜 → 整份不知道(null),原因是帳本、不是訊號。
       真的 trCatchPlan／trStartKind。單帳戶、多帳戶加開的那一欄、台指期、現貨 */
    { const keep = ctx.TR, now = Math.floor(Date.now() / 1000);
      ctx.trRecomputing = ctx.trRecomputing || (() => false);
      const see = (strats, pos, rep) => { const v = Object.values(strats).some((x) => x.symbol === "TXF") ? "capital" : "binance"; ctx.TR = bag({ [v]: V }); const rp = ctx.TR.st.report, ns = Object.keys(strats);
        ctx.TR.list = ns.map((n) => ({ name: n, displayName: n, hasBacktest: true, symbol: strats[n].symbol, market: strats[n].market }));
        rp.self_ledger = true; rp.can_wait_start = true; rp.states = strats; rp.config = { amounts: Object.fromEntries(ns.map((n) => [n, strats[n].amount])), exchanges: Object.fromEntries(ns.map((n) => [n, v])) };
        rp.quote_ccy = Object.fromEntries(ns.map((n) => [n, v === "capital" ? "TWD" : "USDT"]));
        rp.account = { read_at: now - 100, venues: { [v]: { ok: true, equity: 10000, currency: v === "capital" ? "TWD" : "USDT", positions: pos } } }; Object.assign(rp, rep);
        const p = vm.runInContext("TR = this.TR; trCatchPlan(TR.st.report)", ctx);
        return p ? p.items.map((x) => x.k + " " + x.q).join() || "none" : "off:" + vm.runInContext("trCatchNoBook(TR.st.report)", ctx); };
      const S = (symbol, position, amount, market) => Object.assign({ symbol, position, amount }, market ? { market } : {}), P = (n, px) => ({ side: n > 0 ? "long" : "short", size: Math.abs(n), mark_price: px || 50000 });
      const L = { a: S("BTCUSDT", 1, 500) }, SH = { a: S("BTCUSDT", -1, 500) }, TWO = { a: S("BTCUSDT", 1, 500), b: S("ETHUSDT", 1, 300) }, TX = { a: S("TXF", 1, 2) }, SP = { a: S("BTCUSDT", 1, 500, "spot") };
      const EMPTY = { last_reconcile: { ts: now - 50, ledger: {}, actual: {} } };
      const got3 = {
        long: [0, 300, 500, 900, -500].map((n) => see(L, n ? { BTCUSDT: P(n) } : {})), short: [-300, -500, 500].map((n) => see(SH, { BTCUSDT: P(n) })),
        two: [see(TWO, { BTCUSDT: P(500) }), see(TWO, {}), see(TWO, { ETHUSDT: P(-300, 4000) })], same: see({ a: S("BTCUSDT", 1, 500), b: S("BTCUSDT", 1, 300) }, { BTCUSDT: P(500) }),
        txf: [0, 1, 3, -1].map((n) => see(TX, n ? { TXF: P(n, 20000) } : {})), flat: see({ a: S("BTCUSDT", 0, 500) }, { BTCUSDT: P(500) }), other: see(L, { SOLUSDT: P(900) }), spot: see(SP, {}),
        built: [see(L, { BTCUSDT: P(500) }, EMPTY), see(TWO, { BTCUSDT: P(500) }, EMPTY)], claims: see(L, { BTCUSDT: P(300) }, { last_reconcile: { ts: now - 50, needs_baseline: { reason: "x" }, actual: { BTCUSDT: P(300) } } }),
        unconf: see(L, { BTCUSDT: P(300) }, { last_reconcile: { ts: now - 50, needs_baseline: { reason: "unconfigured" }, actual: { BTCUSDT: P(300) } } }),
        old: [see(L, { BTCUSDT: P(300) }, { can_wait_start: false }), see(L, { BTCUSDT: P(300) }, { self_ledger: false })] };
      ok("沒有帳本可看:要下單的標的、帳戶同方向有部位 → 整份不列(原因 book);帳戶是 0、反方向、訊號空手、不相干的標的 → 照列整份",
        J([got3.long, got3.short, got3.two, got3.same]) === J([["+BTCUSDT 500", "off:book", "off:book", "off:book", "+BTCUSDT 500"], ["off:book", "off:book", "-BTCUSDT 500"], ["off:book", "+BTCUSDT 500,+ETHUSDT 300", "+BTCUSDT 500,+ETHUSDT 300"], "off:book"])
        && J([got3.txf, got3.flat, got3.other, got3.spot]) === J([["+TXF 2", "off:book", "off:book", "+TXF 2"], "none", "+BTCUSDT 500", "+BTCUSDT@spot 500"]), got3);
      ok("…有帳本(空的)照帳本列整份;會收編帳戶部位的那種照舊扣掉;只有補齊一種啟動的舊主機照舊(停用就再也啟動不了)",
        J([got3.built, got3.claims, got3.unconf, got3.old]) === J([["+BTCUSDT 500", "+BTCUSDT 500,+ETHUSDT 300"], "+BTCUSDT 200", "off:book", ["+BTCUSDT 200", "+BTCUSDT 200"]]), got3);
      // 多帳戶:加開的帳戶還沒跑過一輪(沒有 last_reconcile);整機框有一個帳戶不知道就整份不知道
      ctx.TR = bag({ binance: V, binance__a2: { credentials: true, pair: true, order: false, account: false } }); const rp = ctx.TR.st.report;
      rp.self_ledger = true; rp.can_wait_start = true; rp.config.allocations = { btc: { binance: 500, binance__a2: 500 } }; rp.config.amounts = { btc: 1000, tw: 0 }; rp.account.read_at = now - 100;
      rp.last_reconcile = { ts: now - 50, actual: { BTCUSDT: P(400) }, ledger: { BTCUSDT: { side: "long", size: 400, qty: 0.008 } } };
      const a2 = (n) => { rp.trade_accounts = [{ id: "binance", name: "主", bound: true, halt: {} }, { id: "binance__a2", name: "副", bound: true, halt: {}, account: { ok: true, equity: 5000, currency: "USDT", positions: n ? { BTCUSDT: P(n) } : {}, read_at: now - 100 } }];
        return JSON.parse(vm.runInContext("TR = this.TR; JSON.stringify((() => { const f = (p) => (p ? p.items.map((x) => x.k + ' ' + x.q).join() : 'off'); return [trLensRun({ id: 'binance__a2', name: '副' }, () => f(trCatchPlan(trReport()))), trLensRun({ id: 'binance', name: '主' }, () => f(trCatchPlan(trReport()))), f(trCatchWhole(TR.st.report))]; })())", ctx)); };
      const m = [a2(300), a2(0)]; ctx.TR = keep; vm.runInContext("TR = this.TR;", ctx);
      ok("…多帳戶:加開的帳戶沒有帳本、同方向有 300 → 那個帳戶與整機框都不列;帳戶是 0 → 照列;原本那個帳戶不受影響", m[0][0] === "off" && m[0][2] === "off" && m[1][0] === "+BTCUSDT 500" && m[1][2] !== "off" && m[0][1] === m[1][1] && m[0][1] !== "off", m); }
    /* 解除連接時清過帳本、又接回來、還沒重新啟動(HALT 還是解除連接那一筆):要下的標的帳戶上都是 0,而且是解除之後用現在這組連線讀到的,才列補齊的單。
       真的 trResetClean／trCatchPlan;框的樣子在 check_shell_start_box.js */
    { const keep = ctx.TR, now = Math.floor(Date.now() / 1000), at = (s) => new Date((now + s) * 1000).toISOString().replace("Z", "000+00:00");   // lib/guard._now 的寫法
      const see = (pos, o) => { const x = o || {}, v = x.venue || "binance"; ctx.TR = bag({ [v]: V }); const rp = ctx.TR.st.report, st = x.strats || { a: { symbol: "BTCUSDT", position: 1, amount: 500 } }, ns = Object.keys(st);
        ctx.TR.list = ns.map((n) => ({ name: n, displayName: n, hasBacktest: true, symbol: st[n].symbol, market: st[n].market }));
        Object.assign(rp, { self_ledger: true, can_wait_start: true, unbind_clears_book: true, halt: { halted: true, reason: "exchange unbound (binance)", at: at(-300) }, reconciler: { alive: false }, states: st,
          config: { amounts: Object.fromEntries(ns.map((n) => [n, st[n].amount])), exchanges: Object.fromEntries(ns.map((n) => [n, v])) }, quote_ccy: Object.fromEntries(ns.map((n) => [n, v === "capital" ? "TWD" : "USDT"])),
          account: { read_at: now - 60, venues: { [v]: Object.assign({ ok: true, equity: 10000, currency: "USDT", positions: pos }, v === "capital" ? { positions_left_out: [] } : null, x.entry) } } }); delete rp.last_reconcile; Object.assign(rp, x.rep);
        const p = vm.runInContext("TR = this.TR; trCatchPlan(TR.st.report)", ctx), clean = vm.runInContext("trResetClean(TR.st.report)", ctx);
        return p ? (p.items.map((i) => i.k + " " + i.q).join() || "none") + (clean ? "" : " !") : "off" + (clean ? "?" : ""); };
      const B = (n, k, px) => ({ [k || "BTCUSDT"]: { side: n > 0 ? "long" : "short", size: Math.abs(n), mark_price: px || 50000 } }), OFF = (l) => l.every((x) => x === "off");
      const TWO = { a: { symbol: "BTCUSDT", position: 1, amount: 500 }, b: { symbol: "ETHUSDT", position: 1, amount: 300 } }, TX = { a: { symbol: "TXF", position: 1, amount: 2 } };
      const LAST = (s, x) => ({ rep: { last_reconcile: Object.assign({ ts: now + s, actual: {} }, x) } });
      const zero = [see({}), see(B(900, "SOLUSDT")), see({}, { strats: TWO }), see({}, { venue: "capital", strats: TX }), see({}, { strats: { a: { symbol: "BTCUSDT", position: -1, amount: 500 } } })];
      ok("清過帳本、接回來、帳戶上要下的標的都是 0:列整份(多單、空單、兩支、台指期;帳戶上只有不相干的標的也算 0)", J(zero) === J(["+BTCUSDT 500", "+BTCUSDT 500", "+BTCUSDT 500,+ETHUSDT 300", "+TXF 2", "-BTCUSDT 500"]), zero);
      const some = [300, 500, 900, -500].map((n) => see(B(n))).concat(see(B(300, "ETHUSDT", 4000), { strats: TWO }), see(B(1, "TX2608", 20000), { venue: "capital", strats: TX }), see(B(500), { strats: { a: { symbol: "BTCUSDT", position: 0, amount: 500 } } }));
      ok("…帳戶上有部位(同方向、反方向、兩支裡的一支、台指期別的寫法、訊號空手):不列", OFF(some), some);
      const stale = [see({}, { rep: { halt: { halted: true, reason: "exchange unbound (binance)", at: at(-30) } } }), see({}, { rep: { halt: { halted: true, reason: "exchange unbound (binance)", at: at(-60) } } }), see({}, { rep: { halt: { halted: true, reason: "exchange unbound (binance)" } } }),
        see({}, { entry: { ok: false, error: "x" } }), see(null), see({}, { entry: { positions_untrusted: true } }), see({}, { rep: { halt: { halted: true, reason: "exchange unbound (binance)", at: at(-3000) }, account: { read_at: now - 700, venues: { binance: { ok: true, equity: 1, currency: "USDT", positions: {} } } } } }), see({}, { rep: { account: { read_at: now - 60, venues: {} } } })];
      ok("…讀數早於解除(同一秒也算早)、沒有解除時間、讀取失敗、positions 是 null、不可信、超過 10 分鐘、還沒讀到這家:不列", OFF(stale), stale);
      const snaps = [see({}, LAST(-400, { ledger: {} })), see({}, LAST(-400, { ledger: B(500) })), see({}, LAST(-100, { needs_baseline: { reason: "unconfigured" } })), see({}, LAST(-100, { ledger: {} })), see(B(500), LAST(-100, { ledger: {}, actual: B(500) }))];
      ok("…對帳快照:解除前的、沒有帳本的不列;解除後而且帶空帳本的列整份,帳戶上有部位照樣不列", J(snaps) === J(["off", "off", "off", "+BTCUSDT 500", "off"]), snaps);
      const V2 = { credentials: true, pair: true, order: true, account: true };
      const book = [B(1000), B(800), B(-500), B(300, "ETHUSDT", 4000), { BTCUSDT: { side: "long", size: 0, book_size: 500 } }].map((l) => see({}, LAST(-100, { ledger: l })));
      ok("…解除之後的快照、帳本不是空的(多 1000、多 800、空 500、別的標的 300、寫 0 而帳本自己不是 0):不列", OFF(book), book);
      const half = [{ credentials: true, pair: false }, { credentials: true, pair: true, order: false, account: true }].map((k) => see({}, { rep: { venues: { binance: V2, okx: k } } })).concat(see({}, { rep: { venues: { binance: V2, okx: { credentials: false, order: true } } } }), see({}, { rep: { venues: { binance: { credentials: true, pair: true, order: false, account: true } } } }));
      ok("…第二家有金鑰就不列(金鑰不成對、下單程式不齊都算);第二家只有程式沒有金鑰照列;唯一那家下單程式不齊不列", J(half) === J(["off", "off", "+BTCUSDT 500", "off"]), half);
      const left = (l, pos, s) => see(pos || {}, { venue: "capital", strats: s || TX, entry: { positions_left_out: l } });
      const months = [left([]), left(["MXF"]), left(["TXF"]), left(["TX2611"]), left(["TXF"], B(1, "MTX2608", 20000)), left(null), left(undefined)];
      ok("…台灣期貨券商沒列出來的部位(別的月份、買賣口數相等):要下的標的在裡面就不列;別的標的照列;舊主機沒有這一欄、看不出來(null)不列", J(months) === J(["+TXF 2", "+TXF 2", "off", "off", "off", "off", "off"]), months);
      const rest = [see({}, { strats: { a: { symbol: "BTCUSDT", position: 1, amount: 500, market: "spot" } } }), see({}, { strats: { a: { symbol: "BTCUSDT", position: 1, amount: 500 }, b: { symbol: "ETHUSDT", position: 0, amount: 300, market: "spot" } } }),
        see({}, { rep: { venues: { binance: V2, capital: V2 } } }), see({}, { rep: { config: { amounts: { a: 500 }, exchanges: { a: "" } } } }), see({}, { rep: { states: {} } }), see({}, { rep: { self_ledger: false } }), see({}, { rep: { can_wait_start: false } })];
      ok("…有現貨策略、接了不只一家、路由空著、看不出下什麼標的、只有補齊一種啟動的舊主機:不列", OFF(rest), rest);
      const other = [see(B(-500), { rep: { halt: { halted: true, reason: "user request", at: at(-300) } } }), see({}, { rep: { unbind_clears_book: false } })];
      ok("…別的暫停、解除時不清帳本的舊主機:照舊不經這道", J(other) === J(["+BTCUSDT 500 !", "+BTCUSDT 500 !"]), other);
      ctx.TR = keep; vm.runInContext("TR = this.TR;", ctx); }
    /* 稽核 catch-plan-fix 12-16 P2-1／P2-2:逐檔看路由、只在帳上的看持有那家;幣別判不出就不寫單位(複稽 P3-7,同網頁;不是排第一的那家、也不是下到那家的帳戶幣) */
    { const keep = ctx.TR, V2 = V;
      const cp = (venues, acct, list, amounts, ex, states, qc) => { ctx.TR = bag(Object.fromEntries(venues.map((v) => [v, V2])));
        const rp = ctx.TR.st.report; ctx.TR.list = list; rp.config.amounts = amounts; rp.config.exchanges = ex; rp.states = states; rp.quote_ccy = qc || {};
        rp.account.venues = acct; const out = vm.runInContext("TR = this.TR; trCatchPlan(TR.st.report)", ctx); return out; };
      const ok1 = (pos) => ({ ok: true, equity: 10000, currency: "USDT", positions: pos || {} });
      // M3:台指期策略路由到 Binance(加密所不下台指期),同綁群益也不列——要照路由,不是「任一綁定的交易所會下就列」
      const m3 = cp(["binance", "capital"], { binance: ok1(), capital: { ok: true, equity: 1, currency: "TWD", positions: {} } }, [{ name: "txf", symbol: "TXF" }], { txf: 2 }, { txf: "binance" }, { txf: { symbol: "TXF", position: 1 } });
      ok("補齊:台指期策略路由到 Binance、同綁群益 → 不列(照路由判,不看任一綁定的那家)", !!m3 && !m3.items.some((x) => /TXF/.test(x.k)), m3 && m3.items);
      // M1:群益帳上有台指期 2 口、沒有台指期策略:沒有路由就看持有它的那家(群益),照列平倉
      const m1 = cp(["binance", "capital"], { binance: ok1(), capital: { ok: true, equity: 1, currency: "TWD", positions: { TX2701: { side: "long", size: 2 } } } }, [], {}, {}, {});
      ok("補齊:只在群益帳上的台指期 2 口(沒有策略)→ 列「賣出 TXF 2 口」(沒有路由看持有那家,不是排第一的 Binance)", !!m1 && m1.items.some((x) => x.k === "-TXF" && x.q === 2), m1 && m1.items);
      // M4:只綁 Binance,帳上另有 SOLUSDC 300、沒有策略:幣別照交易對尾碼 USDC,不寫帳戶幣 USDT
      const m4 = cp(["binance"], { binance: ok1({ SOLUSDC: { side: "long", size: 300 } }) }, [], {}, {}, {});
      ok("補齊:只在帳上的 SOLUSDC 300 → 寫 USDC(交易對尾碼),不寫帳戶幣", !!m4 && /-SOLUSDC 300 USDC/.test(m4.key), m4 && m4.key);
      // P2-1 與複稽 P3-7:同綁群益＋OKX(群益排第一、帳戶幣 TWD):判不出計價的加密腿不寫單位(同網頁 pfCatchWill),也不寫排第一那家的 TWD
      const okx = { ok: true, equity: 1000, currency: "USD", positions: { "ETH-USD-SWAP": { side: "long", size: 300 } } };
      const p1 = cp(["capital", "okx"], { capital: { ok: true, equity: 1, currency: "TWD", positions: {} }, okx }, [{ name: "bu", symbol: "BTCUSD" }], { bu: 500 }, { bu: "okx" }, { bu: { symbol: "BTCUSD", position: 1 } }, { bu: null });
      ok("補齊:同綁群益＋OKX,判不出計價的 BTCUSD(路由 OKX)與 OKX 帳上沒有策略的 ETH-USD-SWAP 都不寫單位;不寫排第一那家的 TWD",
        !!p1 && /\+BTCUSD 500(\||$)/.test(p1.key) && /-ETHUSDSWAP 300(\||$)/.test(p1.key) && !/TWD/.test(p1.key), p1 && p1.key);
      // 複稽 P3-7:只下到一家(只綁 Binance)的 BTCUSD,quote_ccy null、沒有白名單尾碼 → 不寫單位,不拿 Binance 的帳戶幣 USDT 補(同網頁)
      const one = cp(["binance"], { binance: ok1() }, [{ name: "bu", symbol: "BTCUSD" }], { bu: 500 }, { bu: "binance" }, { bu: { symbol: "BTCUSD", position: 1 } }, { bu: null });
      ok("補齊:只綁 Binance、判不出計價的 BTCUSD → 「BTCUSD 500」不寫單位(不寫帳戶幣 USDT)", !!one && /\+BTCUSD 500(\||$)/.test(one.key) && !/USDT/.test(one.key), one && one.key);
      // 下到不只一家、又判不出計價:不寫單位(不寫猜的幣)
      const two = cp(["binance", "okx"], { binance: ok1(), okx: { ok: true, equity: 1, currency: "USD", positions: {} } }, [{ name: "a", symbol: "BTCUSD" }, { name: "b", symbol: "BTCUSD" }], { a: 300, b: 200 }, { a: "binance", b: "okx" }, { a: { symbol: "BTCUSD", position: 1 }, b: { symbol: "BTCUSD", position: 1 } }, { a: null, b: null });
      ok("補齊:同一檔下到兩家、又判不出計價 → 不寫單位", !!two && /\+BTCUSD 500(\||$)/.test(two.key), two && two.key);
      // P3-1:「等新訊號」提醒同一套:同綁 Binance＋群益,台指期路由到群益、訊號已平、群益帳上還有 2 口 → 算一檔(不看排第一的 Binance)
      cp(["binance", "capital"], { binance: ok1(), capital: { ok: true, equity: 1, currency: "TWD", positions: { TX2701: { side: "long", size: 2 } } } }, [{ name: "txf", symbol: "TXF" }], { txf: 2 }, { txf: "capital" }, { txf: { symbol: "TXF", position: 0 } });
      ok("等新訊號提醒(trWaitStranded):路由到群益、已想平的台指期 2 口照算一檔", vm.runInContext("trWaitStranded(TR.st.report)", ctx) === 1);
      ctx.TR = keep; vm.runInContext("TR = this.TR;", ctx); }
    // 稽核 release-0160-e 必修 1:送單後等快照(SnapshotLag,trPosPending)時帳上讀不到——不能把帳上當 0 列整筆補齊單(同網頁 pfCatchUnread)
    { const rp = ctx.TR.st.report, keepV = rp.account.venues.binance; ctx.TR.st.report.config.amounts.btc = 500;
      const before = vm.runInContext("trCatchPlan(TR.st.report)", ctx);
      rp.account.venues.binance = { ok: false, error: { type: "SnapshotLag", stage: "get_positions" }, equity: 10000, currency: "USDT", positions: null };
      const lagPlan = vm.runInContext("trCatchPlan(TR.st.report)", ctx), lagWait = vm.runInContext("trWaitStranded(TR.st.report)", ctx), lagUnread = vm.runInContext("trPosUnread(TR.st.report)", ctx);
      rp.account.venues.binance = keepV; ctx.TR.st.report.config.amounts.btc = 400;
      ok("SnapshotLag:trPosUnread 為真;trCatchPlan → null(不知道,不列單)、trWaitStranded → 0;快照正常時照列(對照組)",
        !!before && before.n === 1 && lagUnread === true && lagPlan === null && lagWait === 0 && vm.runInContext("trPosUnread(TR.st.report)", ctx) === false, J([before && before.n, lagUnread, lagPlan, lagWait])); }
    { const S = vm.runInContext("trCatchSame", ctx), I = (...xs) => ({ items: xs.map(([k, q, exact]) => ({ k, q, exact: !!exact })) });
      // 稽核 0158 B3(收窄):只放過捨入雜訊,畫面上的數字(口數、股數、金額取整)不同就算變了
      ok("trCatchSame:兩邊不知道 = 同;一邊不知道 = 變;1,200.3 對 1,199.8(都寫 1,200)= 同;1,200 → 1,212(1%)、→ 1,248(4%)、→ 1,201 都算變;口數 2 → 3 變;多一筆、翻向、口數與金額混用都算變",
        S(null, null) && !S(null, I()) && !S(I(), null) && S(I(), I()) && S(I(["+BTCUSDT", 1200.3]), I(["+BTCUSDT", 1199.8]))
        && !S(I(["+BTCUSDT", 1200]), I(["+BTCUSDT", 1212])) && !S(I(["+BTCUSDT", 1200]), I(["+BTCUSDT", 1248])) && !S(I(["+BTCUSDT", 1200]), I(["+BTCUSDT", 1201]))
        && !S(I(["+TXF", 2, true]), I(["+TXF", 3, true])) && S(I(["+TXF", 2, true]), I(["+TXF", 2, true]))
        && !S(I(["+BTCUSDT", 1200]), I(["+BTCUSDT", 1200], ["-ETHUSDT", 300])) && !S(I(["+BTCUSDT", 1200]), I(["-BTCUSDT", 1200])) && !S(I(["+TXF", 2, true]), I(["+TXF", 2]))
        && S(I(["-ETHUSDT", 300], ["+BTCUSDT", 1200]), I(["+BTCUSDT", 1200], ["-ETHUSDT", 300]))); }
    { const F = (r, now) => vm.runInContext("trBookFresh", ctx)(r, now), n = Date.now(), s = (ms) => (n - ms) / 1000;
      ok("trBookFresh:對帳快照與帳戶讀取取較新的那個,不超過 10 分鐘才算新;都沒有 = 不新",
        F({ last_reconcile: { ts: s(60e3) } }, n) && F({ account: { read_at: s(9 * 60e3) } }, n) && !F({ account: { read_at: s(11 * 60e3) } }, n)
        && F({ last_reconcile: { ts: s(30 * 60e3) }, account: { read_at: s(60e3) } }, n) && !F({ last_reconcile: { ts: s(30 * 60e3) }, account: { read_at: s(20 * 60e3) } }, n)
        && !F({}, n) && !F({ last_reconcile: { ts: "壞" } }, n)); }
    // 0.1.27 模擬交易台股(can_paper_twstock):差額是台幣,照標的寫 TWD,BTC 那筆照舊帳戶幣
    { const PV = { paper: V }; ctx.TR = bag(PV, { can_paper_twstock: true });
      ctx.TR.st.report.account.venues = { paper: { ok: true, equity: 10000, currency: "USDT", positions: {} } };
      const pw = vm.runInContext("TR = this.TR; ((trCatchPlan(TR.st.report) || {}).text || null)", ctx) || "";
      ok("補齊說明(模擬交易台股):2330 寫「100,000 TWD」、BTC 寫 USDT,不把台股標成 USDT",
        /"sym":" 2330","n":"100,000 TWD"/.test(pw) && /"sym":" BTC","n":"500 USDT"/.test(pw) && !/"sym":" 2330","n":"[^"]*USDT"/.test(pw), pw); }
    // 實機 integ2 10-18:台股寫「代號 名字」、模擬盤照股數(同策略組合表那一格);休市時補一句「開盤後第一輪才成交」,開盤中不補;crypto 那筆不受影響
    { const PV = { paper: V }; ctx.TR = bag(PV, { can_paper_twstock: true }); const rp = ctx.TR.st.report;
      rp.account.venues = { paper: { ok: true, equity: 10000, currency: "USDT", positions: {} } }; rp.config.exchanges = { btc: "paper", tw: "paper" };
      rp.states.tw.raw_closes = { 2330: 1030 }; rp.states.tw.raw_close_dates = { 2330: "2026-10-16" };
      vm.runInContext("TR_TWN.names = { 2330: '台積電' };", ctx);
      const at = (ms) => { const real = Date.now; Date.now = () => ms; try { return vm.runInContext("TR = this.TR; ((trCatchPlan(TR.st.report) || {}).text || null)", ctx) || ""; } finally { Date.now = real; } };
      const sat = at(Date.UTC(2026, 9, 17, 3, 0)), mon = at(Date.UTC(2026, 9, 19, 2, 0)), monLate = at(Date.UTC(2026, 9, 19, 6, 0));
      vm.runInContext("TR_TWN.names = null;", ctx);
      ok("補齊說明(模擬交易台股):「買進 2330 台積電 97 股」(100,000 ÷ 1,030 捨去,同部位表);週六與 14:00 補休市句,週一 10:00 不補",
        sat.includes(J({ side: "tr.opt.buy", sym: " 2330 台積電", n: "po.twShares " + J({ n: "97" }) })) && /"sym":" BTC","n":"500 USDT"/.test(sat)
        && /tr\.opt\.catchTwClosed$/.test(sat) && /tr\.opt\.catchTwClosed$/.test(monLate) && !/catchTwClosed/.test(mon), J([sat, mon, monLate]));
      // 設計稽核 0158 S2／S3:「會」只寫第一筆(其餘 catchWillMore);zh 句號後接休市句不墊空格,en 才墊
      { const lang = vm.runInContext("LANG", ctx), parts = sat.split(lang === "zh" ? "、" : "; ");
        ok("補齊說明:第一筆 catchWill、其餘 catchWillMore;休市句前的分隔依語言(zh 不墊空格)", parts.length === 2 && /^tr\.opt\.catchWill /.test(parts[0]) && /^tr\.opt\.catchWillMore /.test(parts[1])
          && (lang === "zh" ? /。tr\.opt\.catchTwClosed$/.test(sat) : /\. tr\.opt\.catchTwClosed$/.test(sat)), [lang, sat]); }
      // F8:休市時前三筆先列現在就會成交的(BTCUSDT),等開盤的台股排最後;開盤中照代號排
      rp.states.tw = { type: "portfolio", market: "spot", weights: { 1101: 0.25, 2317: 0.25, 2330: 0.25, 2454: 0.25 },
        raw_closes: { 1101: 30, 2317: 200, 2330: 1030, 2454: 1200 }, raw_close_dates: { 1101: "2026-10-16", 2317: "2026-10-16", 2330: "2026-10-16", 2454: "2026-10-16" } };
      ctx.TR.list[1] = { name: "tw", displayName: "TW", hasBacktest: true, portfolio: true, universe: ["1101", "2317", "2330", "2454"] };
      const sat4 = at(Date.UTC(2026, 9, 17, 3, 0)), mon4 = at(Date.UTC(2026, 9, 19, 2, 0));
      const firstSym = (w) => (/"sym":"([^"]*)"/.exec(w) || [])[1];
      ok("F8 補齊說明:休市時 BTC(現在會成交)排第一、四檔台股在後(第四檔進「另外 N 檔」);開盤中照代號排,1101 第一",
        firstSym(sat4) === " BTC" && /tr\.opt\.catchMore \{"n":2\}/.test(sat4) && firstSym(mon4) === " 1101" && /BTC/.test(mon4) === false,
        J([sat4, mon4])); }
    ok("台股時段(台北):週一到週五 09:00–13:30;週末、08:59、13:30 都算休市", vm.runInContext("[trTwSessionOpen(Date.UTC(2026,9,19,1,0)), trTwSessionOpen(Date.UTC(2026,9,19,5,29)), trTwSessionOpen(Date.UTC(2026,9,19,5,30)), trTwSessionOpen(Date.UTC(2026,9,19,0,59)), trTwSessionOpen(Date.UTC(2026,9,17,2,0)), trTwSessionOpen(Date.UTC(2026,9,18,2,0))].join()", ctx) === "true,true,false,false,false,false");
    ok("台股時段:機器回報今天休市(tw_trading_day.trading false,國定假日)→ 休市;別天的、true、沒有這欄 → 照時鐘", vm.runInContext("[trTwSessionOpen(Date.UTC(2026,9,19,2,0), { date: '2026-10-19', trading: false }), trTwSessionOpen(Date.UTC(2026,9,19,2,0), { date: '2026-10-18', trading: false }), trTwSessionOpen(Date.UTC(2026,9,19,2,0), { date: '2026-10-19', trading: true }), trTwSessionOpen(Date.UTC(2026,9,19,2,0), null)].join()", ctx) === "false,true,true,true");
    ok("模擬盤台股股數:差額 ÷ 價格捨去到整股;不是整股成交(整張／舊 lib 沒價格)= null", vm.runInContext("[trCatchShares(100000, { unit: 'shares', price: 1030 }), trCatchShares(-500, { unit: 'shares', price: 1030 }), trCatchShares(100000, { unit: 'lots', price: 1030 }), trCatchShares(1, null)].join()", ctx) === "97,0,,");
    // 0.1.27 等新訊號的提醒(Wei 10-17):帳上有 Blave 的部位、目標比它小(平、減、翻)、差額過門檻,才算一筆
    const ws = (amt, pos, held, extra) => { ctx.TR = bag({ binance: V }); const r = ctx.TR.st.report; r.config.amounts.btc = amt; r.states.btc.position = pos;
      r.account.venues.binance.positions = held == null ? {} : { BTCUSDT: { side: held > 0 ? "long" : "short", size: Math.abs(held), entry_price: 60000 } }; Object.assign(r, extra || {});
      return vm.runInContext("TR = this.TR; trWaitStranded(TR.st.report)", ctx); };
    const wsC = { tw: 0 };
    ok("等新訊號提醒:訊號 0、帳上 400 → 1;目標 200、帳上 400(減碼)→ 1;翻空 → 1",
      ws(500, 0, 400) === 1 && ws(200, 1, 400) === 1 && ws(500, -1, 400) === 1, J([ws(500, 0, 400), ws(200, 1, 400), ws(500, -1, 400)]));
    ok("等新訊號提醒:要加碼(目標 500、帳上 400)、帳上沒部位、差額沒過門檻(目標 395)、策略沒金額 → 0",
      ws(500, 1, 400) === 0 && ws(500, 0, null) === 0 && ws(395, 1, 400) === 0 && ws(0, 0, 400) === 0, J([ws(500, 1, 400), ws(500, 0, null), ws(395, 1, 400), ws(0, 0, 400)]));
    // 0.1.28 美股純代號(trUsNoAuto,同網頁 pfWaitStranded／pfCatchWill):不會自動下單,不算會開著的部位、補齊說明不列
    { const W = "((r) => (trCatchPlan(r) || {}).text || null)", us = (mk, fn, pos, held) => { ctx.TR = bag({ binance: V }); const r = ctx.TR.st.report; r.config.amounts.btc = 500; r.states.btc = { symbol: "AMZN", position: pos };
        r.strategy_kinds = { btc: { type: "A", market: mk } }; r.account.venues.binance.positions = { AMZN: { side: "long", size: held, entry_price: 200 } };
        return vm.runInContext("TR = this.TR; " + fn + "(TR.st.report)", ctx); };
      ok("美股:等新訊號提醒不算(us_stock 0、mixed 1);補齊說明不列(us_stock null、mixed 有)",
        us("us_stock", "trWaitStranded", 0, 400) === 0 && us("mixed", "trWaitStranded", 0, 400) === 1
        && us("us_stock", W, 1, 100) === null && /AMZN/.test(us("mixed", W, 1, 100) || ""),
        J([us("us_stock", "trWaitStranded", 0, 400), us("mixed", "trWaitStranded", 0, 400), us("us_stock", W, 1, 100), us("mixed", W, 1, 100)])); }
    // 0.1.58 Wei 實機(模擬帳戶、第一次啟動前):對帳器從沒跑過(last_reconcile null)、模擬帳本空的、策略 state.json 已有 position 1。
    // 補齊的單只靠 states × 金額對讀到的帳算,不靠對帳快照:要列出「買進 BTCUSDT 1,000 USDT」。states 還沒有這支(報告在策略第一次寫 state.json 之前)才是 null
    { const b = bag({ paper: V }), r = b.st.report;
      b.list = [{ name: "btc_always_long_1m", displayName: "x", hasBacktest: true, symbol: "BTCUSDT" }]; b.edits = {};
      r.config = { self_ledger: true, amounts: { btc_always_long_1m: 1000 }, exchanges: { btc_always_long_1m: "paper" } }; r.self_ledger = true; r.last_reconcile = null;
      r.quote_ccy = { btc_always_long_1m: "USDT" }; r.states = { btc_always_long_1m: { symbol: "BTCUSDT", position: 1, market: "swap", updated_at: Math.floor(Date.now() / 1000) } };
      r.account = { read_at: Math.floor(Date.now() / 1000), venues: { paper: { ok: true, equity: 100000, currency: "USDT", positions: {} } } };
      ctx.TR = b;
      const p1 = vm.runInContext("TR = this.TR; trCatchPlan(TR.st.report)", ctx);
      ok("第一次啟動前(沒有對帳快照、模擬帳本空的、訊號 +1):補齊列得出「買進 BTCUSDT 1,000 USDT」,不靠對帳器", !!p1 && p1.n === 1 && JSON.stringify(p1.items) === '[{"k":"+BTCUSDT","q":1000,"exact":false}]', J(p1));
      delete r.states.btc_always_long_1m;
      const p0 = vm.runInContext("trCatchPlan(TR.st.report)", ctx);
      r.states.btc_always_long_1m = { symbol: "BTCUSDT", position: 1, market: "swap" };
      const p2 = vm.runInContext("trCatchPlan(TR.st.report)", ctx);
      ok("…報告的 states 還沒有這支(策略第一次寫 state.json 之前):null(框講「策略算完訊號後才能補齊」);states 一到就列得出單", p0 === null && !!p2 && p2.n === 1, J([p0, p2])); }
    // 稽核 0158 B1:唯一一支策略的訊號還沒算出來 → 不知道會下什麼(null),不是「沒有要補的單」
    ok("trCatchPlan:訊號還沒算出來(states 沒有這支)而且沒有別的單 → null(不講沒有要補的單)", (() => { ctx.TR = bag({ binance: V }); const r = ctx.TR.st.report; delete r.states.btc; delete r.states.tw;
      return vm.runInContext("TR = this.TR; trCatchPlan(TR.st.report)", ctx); })() === null);
    ok("等新訊號提醒:還沒算出訊號(states 沒有這支)→ 不算", (() => { ctx.TR = bag({ binance: V }); const r = ctx.TR.st.report; delete r.states.btc; return vm.runInContext("TR = this.TR; trWaitStranded(TR.st.report)", ctx); })() === 0);
    ok("等新訊號提醒掛在 wait 選項的 warn,只在 > 0 時", /warn: stranded \? t\("tr\.opt\.waitStranded", \{ n: stranded \}\) : null/.test(src) && /stranded = sw \? sw\.reduce\(\(a, b\) => a \+ \(b \|\| 0\), 0\) : trWaitStranded\(r\);/.test(src));
    // 0.1.58(spec 0158-catchup-intro §1.2):會下的單從說明句後面搬到選項的 list(另起一行),資料夠新才出;行為在 check_shell_start_box.js 跑
    // 稽核 0158 M2:資料舊也照列(同網頁),手動選補齊送出的就是畫面上那幾筆;新鮮度只管預選
    // Wei 12-15 簡化稽核 #3:要下的單寫進補齊選項底下那一句(「現在買進 …」),不另起一行;舊 lib 單一鈕那條照舊接在 lines 最後
    ok("補齊的單寫在 catch 選項底下那一句(tr.opt.catchNow,plan0.bare);舊 lib 單一鈕那條接在 lines 最後", /desc: plan0 && plan0\.n > 0 \? \(plan0\.who \? null : t\("tr\.opt\.catchNow", \{ orders: plan0\.bare \}\)\) : t\("tr\.opt\.catchNoneNow"\),\n\s*list: plan0 && plan0\.n > 0 && plan0\.who \? trCatchRowsNode\(plan0\) : null,/.test(src) && /\.concat\(\[t\("tr\.startWarn1"\)\]\)\.concat\(will \? \[will\] : \[\]\)/.test(src)); }
  // runtime 10-14:解除綁定保留成員與金額、只清路由。解除 → 重新綁定 → 頁面是 Z(路由空的)→ 存一次 → 可以啟動
  { const rep = (venues, ex) => ({ venues, can_wait_start: true, halt: { halted: true, reason: "exchange unbound (paper)", source: "web" }, config: { amounts: { btc: 500, tw: 0 }, exchanges: ex }, states: { btc: { symbol: "BTCUSDT", position: 1 } }, account: { read_at: Math.floor(Date.now() / 1000), venues: {} } });
    const P = { paper: V };
    const run = (r) => { ctx.TR = bag({}); ctx.TR.st.report = r; ctx.TR.edits = {}; return vm.runInContext("TR = this.TR; ({ z: trNoAmounts(TR.st.report), un: trUnrouted(TR.st.report), rd: trRouteDirty(TR.st.report), f: trTradableFunded(TR.st.report), rr: trReroute(TR.st.report), zero: trReroute(Object.assign({}, TR.st.report, { config: Object.assign({}, TR.st.report.config, { amounts: { btc: 0, tw: 0 } }) })) })", ctx); };
    const unbound = run(rep({}, { btc: "", tw: "" })), rebound = run(rep(P, { btc: "", tw: "" }));
    vm.runInContext('envHeadState = () => "dead";', ctx);
    const bar = flat(vm.runInContext("trAmountTable(trNames(), trBase(), TR.st.report.states)", ctx));
    const saved = run(rep(P, { btc: "paper", tw: "paper" }));
    vm.runInContext('envHeadState = () => "running";', ctx);
    // spec trade-header-simplify §3.1:金額還在 → 不是 Z、啟動下單能按(trReroute:啟動框先照原金額存一次再啟動);金額全是 0 才是 Z
    ok("解除 → 重新綁定:路由是空的、金額還在 → trReroute(不是 Z,啟動框先存再啟動);金額全是 0 不算;配置頁的存檔鈕出現(沒改金額也能存,講 tr.routeSave);存一次(runtime 繼承現在這家)→ 不是 Z、可以啟動",
      J(rebound.un) === J(["btc", "tw"]) && rebound.z === false && rebound.rr === true && rebound.zero === false && rebound.rd === true && rebound.f === 0 && saved.rr === false && unbound.rr === false
      && bar.some((n) => n.dataset && n.dataset.fk === "save") && bar.some((n) => n.text === "tr.routeSave")
      && saved.z === false && saved.un.length === 0 && saved.rd === false && saved.f === 1 && unbound.un.length === 0, J({ unbound, rebound, saved }));
    // 真錢(spec stale-route-guard §3):換帳戶時路由沒清掉,還指到沒有成對金鑰的那一家 → 也算缺路由,而且不自動沿用替那一家設的金額
    const okx = (ex, v) => run(rep({ okx: Object.assign({}, V, v) }, ex)), st = okx({ btc: "paper", tw: "okx" });
    ok("路由還指到沒連著的那一家 → 缺路由、落 Z,不是 trReroute(模擬的金額不會自動存給真的帳戶);存一次就解開",
      J(st.un) === J(["btc"]) && st.z === true && st.rr === false && st.rd === true && okx({ btc: "okx", tw: "okx" }).un.length === 0, J(st));
    ok("…大寫、前後空白的標籤照樣對得上;帳戶代號(okx__a2)不拆,算缺;不是字串的壞路由不算(存也會被拒)",
      okx({ btc: "OKX", tw: " okx " }).un.length === 0 && J(okx({ btc: "okx__a2", tw: "okx" }).un) === J(["btc"]) && okx({ btc: ["okx"], tw: "okx" }).un.length === 0);
    const two = run(rep({ okx: V, bybit: { credentials: true, pair: true, order: false, account: false } }, { btc: "okx", tw: "bybit" })), half = run(rep({ okx: V, bybit: { credentials: true, pair: false, order: true, account: true } }, { btc: "okx", tw: "bybit" }));
    ok("…有沒有連著只看金鑰成對(跟 runtime、網頁同一個判法):下單程式不齊的不算缺,金鑰只有一半的算缺", two.un.length === 0 && J(half.un) === J(["tw"]), J([two.un, half.un]));
    ok("舊 runtime(config 沒有 exchanges)不判;NEEDS_ROUTING 翻成句子;原因行的 Z 句在路由空的時候講「有策略還沒對應到現在的交易所。…」,跟啟動被拒不點名那句同字——第一次連接被拒時也會出,不寫「重新綁定」",
      run({ venues: P, config: { amounts: { btc: 500 } }, states: {} }).z === false && /if \(rc\.code === "NEEDS_ROUTING"\) return t\("tr\.needsRouting\.rejected", \{ name, more \}\);/.test(src)
      && fs.readFileSync(path.join(R, "strings.js"), "utf8").split('": "有策略還沒對應到現在的交易所。到策略組合確認金額，存一次再啟動下單。"').length === 3); }
  // 必改 2:綁了但第一次讀帳還沒回來(沒有對帳快照、帳戶也沒讀到)→ 實際與差額寫「—」,不畫 0、差額不上色
  ctx.TR = bag({ binance: V }); ctx.TR.st.report.account = { venues: {} }; ctx.TR.st.report.last_reconcile = null;
  const fr = flat(vm.runInContext("TR = this.TR; poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx));
  const frRows = fr.filter((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td").map((r) => r.kids.map((c) => c.textContent + "|" + c.className)), btcR = frRows.find((r) => r[0].startsWith("BTCUSDT"));
  ok("必改 2:第一次讀帳前,實際與差額是「—」(不是 0、不是綠字 +5,000)", !!btcR && btcR[2] === "—|n na" && btcR[3] === "—|n na", J(frRows));
  // 必改 1:兩檔同時被拒 → 兩列各掛一筆,列下的字不再重寫標的
  ctx.TR = bag({ binance: V }); const R2 = ctx.TR.st.report; R2.config.amounts = { btc: 500, eth: 500 }; R2.states.eth = { symbol: "ETHUSDT", position: 1 };
  R2.order_errors = [{ ts: new Date().toISOString().replace("Z", ""), symbol: "BTCUSDT", exchange: "binance", error: "boom-b" }, { ts: new Date().toISOString().replace("Z", ""), symbol: "ETHUSDT", exchange: "binance", error: "boom-e" }];
  ctx.TR.list.push({ name: "eth", displayName: "ETH", hasBacktest: true, symbol: "ETHUSDT" });
  const e2 = flat(vm.runInContext("TR = this.TR; poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx)).filter((n) => /pf-note (err|past)/.test(n.className)).map((n) => n.textContent);
  ok("必改 1:兩檔同時被拒,兩列各掛自己那一筆;字是「下單失敗/上次下單失敗:{err}」不帶標的", e2.length === 2 && e2.some((x) => /boom-b/.test(x)) && e2.some((x) => /boom-e/.test(x)) && e2.every((x) => /po\.orderFailed(Row|Last)/.test(x) && !/BTCUSDT|ETHUSDT/.test(x.replace(/"err":"[^"]*"/, ""))), J(e2));
  // 停放的是「停損有沒有觸發」:那一行問停損平了多少,不說「這筆單可能已成交」
  { const line = (o) => { ctx.TR = bag({ binance: V }); ctx.TR.st.report.config.amounts = { btc: 500 };
      ctx.TR.st.report.order_errors = [{ ts: new Date().toISOString().replace("Z", ""), symbol: "BTCUSDT", exchange: "binance", kind: "order_unconfirmed", error: "x", stop_case: "shrunk", stop_kind: "sl", side: "long", qty: "0.006 BTC", held: "0.005 BTC", ...o }];
      return flat(vm.runInContext("TR = this.TR; poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx)).filter((n) => /pf-note (err|past)/.test(n.className)).map((n) => n.textContent).join(); };
    const got = [line({}), line({ stop_case: "gone", stuck: true, stop_kind: "both", held: undefined }), line({ qty: "" })];
    ok("停損有沒有觸發:部位表那一行問停損平了多少;欄位不齊照舊", /evStopAskShrunk/.test(got[0]) && /"qty":"0\.006 BTC","held":"0\.005 BTC"/.test(got[0]) && /evStopAskGone.*evStopAskBoth.*"held":"0\.006 BTC"/.test(got[1]) && /tr\.err\.unconfirmed/.test(got[2]) && !/evStopAsk/.test(got[2]), J(got)); }
  // 保證金不夠的槓桿提示(designer leverage-hint-2026-12-02 SPEC §3.2／§3.3／§3.5,同網頁 check_pf_own_book／check_pf_lev_hint):跑真的 poSigTable("trade")
  { const prevHs = vm.runInContext("envHeadState", ctx), prevEq = vm.runInContext("trEquity", ctx);
    vm.runInContext(cutF(src, "trOrderErrText"), ctx);   // 沒有 leg 的舊列走句 1 全文
    const now = () => new Date().toISOString().replace("Z", "");
    const MARGIN = "[order_reject:insufficient_margin] Margin is insufficient.";
    // o: amounts、market(兩檔的 market)、venues、errs(每列附加欄位)、hs、eq
    const lev = (o) => {
      vm.runInContext(`envHeadState = () => ${J(o.hs || "running")};`, ctx);
      vm.runInContext(`trEquity = () => ${J(o.eq === undefined ? 10000 : o.eq)};`, ctx);
      ctx.TR = bag(o.venues || { binance: V }); const R3 = ctx.TR.st.report;
      R3.config.amounts = o.amounts || { btc: 85000, eth: 85000 };
      R3.states = { btc: { symbol: "BTCUSDT", position: 1, market: (o.market || [])[0] === undefined ? "swap" : o.market[0] }, eth: { symbol: "ETHUSDT", position: 1, market: (o.market || [])[1] === undefined ? "swap" : o.market[1] } };
      Object.keys(R3.states).forEach((n) => { if (R3.states[n].market === null) delete R3.states[n].market; });
      if (o.extraNoState) { R3.config.amounts.fresh = 1000; ctx.TR.list.push({ name: "fresh", displayName: "F", hasBacktest: true, symbol: "SOLUSDT" }); }
      ctx.TR.list.push({ name: "eth", displayName: "ETH", hasBacktest: true, symbol: "ETHUSDT" });
      R3.account.venues = Object.assign({}, R3.account.venues, Object.fromEntries(Object.keys(o.venues || {}).filter((v) => v !== "binance").map((v) => [v, { ok: true, equity: 1, currency: v === "capital" ? "TWD" : "USDT", positions: {} }])));
      R3.order_errors = (o.errs || [{ symbol: "ETHUSDT", leg: "entry" }]).map((e) => Object.assign({ ts: now(), exchange: "binance", error: MARGIN }, e));
      if (o.outside) { R3.self_ledger = true; R3.account.venues.binance.positions.SOLUSDT = { side: "long", size: 300, entry_price: 150 };
        R3.last_reconcile = { ts: Math.floor(Date.now() / 1000) - 5, actual: {}, ledger: { BTCUSDT: { side: "long", size: 400, qty: 0.0066 } }, gates: {} }; }
      const frag = vm.runInContext("TR = this.TR; poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, 'trade')", ctx), all = flat(frag);
      const top = frag.kids.filter((k) => k && k.tag), iTot = top.findIndex((k) => /pf-total po-foot/.test(k.className));
      const foot = top.filter((k) => /\bpf-foot lev\b/.test(k.className));
      const iOut = top.findIndex((k) => k.text === "tr.unmanagedTip");
      return { order: iTot >= 0 && foot.length && iOut >= 0 ? [iTot, top.indexOf(foot[0]), top.indexOf(foot[foot.length - 1]), iOut] : null, foot: foot.map((k) => k.textContent), cls: foot.map((k) => k.className), seen: foot.map((k) => k.dataset.lev || ""), after: iTot >= 0 && foot.length ? top.indexOf(foot[0]) === iTot + 1 : null,
        notes: all.filter((n) => /pf-note (err|past)/.test(n.className)).map((n) => n.textContent),
        mult: all.filter((n) => n.dataset && n.dataset.fk === "po-mult").map((n) => ({ tag: n.tag, cls: n.className, desc: n.attrs["aria-describedby"] }))[0] || null,
        tip: all.filter((n) => n.tag === "span" && n.className === "tip" && / ÷ /.test(n.text)).map((n) => ({ text: n.text, id: n.id }))[0] || null };
    };
    const FACT = (x) => 'tr.lev.fact {"x":"' + x + '","venue":"Binance"}', FIX = "tr.lev.fix";
    const a = lev({});
    ok("槓桿 1:乾淨、17 倍、紅 → 合計列正下方句 4＋句 5 兩行,整段 .err;列附註縮成 po.marginShort(請 agent 查原因照舊);曝光掛在第一行(pos)",
      J(a.foot) === J([FACT("17.00"), FIX]) && a.cls.every((c) => / err$/.test(c)) && a.after === true && a.notes.length === 1 && /^po\.marginShort /.test(a.notes[0]) && /tr\.err\.ask/.test(a.notes[0])
      && J(a.seen) === J(["pos", ""]), J(a));
    const b = lev({ amounts: { btc: 6000, eth: 6000 } });
    ok("槓桿 2:1.2 倍 → 只有句 5", J(b.foot) === J([FIX]), J(b));
    const two = lev({ amounts: { btc: 10000, eth: 10000 } }), under = lev({ amounts: { btc: 10000, eth: 9900 } });
    ok("槓桿 3:剛好 2.00 出句 4;1.99 只出句 5", J(two.foot) === J([FACT("2.00"), FIX]) && J(under.foot) === J([FIX]), J({ two: two.foot, under: under.foot }));
    ok("槓桿 4:有現貨列算進分子 → 只有句 5", J(lev({ market: ["spot"] }).foot) === J([FIX]));
    ok("槓桿 5:有列還沒有狀態(market 沒回報)→ 只有句 5", J(lev({ market: [null] }).foot) === J([FIX]) && J(lev({ extraNoState: true }).foot) === J([FIX]));
    ok("槓桿 6:綁兩家加密所 → 只有句 5", J(lev({ venues: { binance: V, okx: V } }).foot) === J([FIX]));
    ok("槓桿 7:綁群益＋Binance → 只有句 5", J(lev({ venues: { binance: V, capital: V } }).foot) === J([FIX]));
    ok("槓桿 8:綁模擬＋Binance → 只有句 5", J(lev({ venues: { binance: V, paper: V } }).foot) === J([FIX]));
    const noLeg = lev({ errs: [{ symbol: "ETHUSDT" }] }), reduce = lev({ errs: [{ symbol: "ETHUSDT", leg: "reduce" }] });
    ok("槓桿 9:列沒有 leg(舊 lib)、減碼腿 → 合計列底下不出,附註走句 1 全文(帶 Binance)",
      noLeg.foot.length === 0 && reduce.foot.length === 0 && /^tr\.err\.marginLev /i.test(noLeg.notes[0]) && /"venue":"Binance"/.test(noLeg.notes[0]) && /^tr\.err\.marginLev /i.test(reduce.notes[0]), J({ noLeg, reduce }));
    const out = lev({ outside: true });
    ok("槓桿 15:跟表底「策略外」說明並存時,這一段排在合計列正下方、說明前面", !!out.order && out.order[1] === out.order[0] + 1 && out.order[3] === out.order[2] + 1, J(out.order));
    const na = lev({ eq: null });
    ok("槓桿 10:倍數讀不到(淨值沒有)→ 只有句 5", J(na.foot) === J([FIX]), J(na));
    const gray = lev({ hs: "dead" });
    ok("槓桿 11:不是最近一輪(對帳器沒在跑)→ 附註 po.marginShortLast 灰字,合計列底下退 --ink-2(沒有 .err)",
      gray.notes.length === 1 && /po\.marginShortLast/.test(gray.notes[0]) && J(gray.foot) === J([FACT("17.00"), FIX]) && gray.cls.every((c) => !/ err$/.test(c)), J(gray));
    const spot = lev({ errs: [{ symbol: "ETHUSDT@spot", leg: "entry" }] });
    ok("槓桿 12:現貨列的保證金拒單不是保證金進場列 → 不出那一段", spot.foot.length === 0, J(spot));
    ok("槓桿 13:倍數是一顆鈕(data-fk po-mult,重畫後焦點找得回),泡裡只有算式「分子 ÷ 淨值 幣別」",
      !!a.mult && a.mult.tag === "button" && /\bmult\b/.test(a.mult.cls) && /tr-tipb/.test(a.mult.cls) && !!a.tip && a.tip.text === "170,000 ÷ 10,000 USDT" && !!a.tip.id && a.mult.desc === a.tip.id, J({ m: a.mult, tip: a.tip }));
    ok("槓桿 14:淨值讀不到時倍數不掛泡(只寫字,不是鈕)", !na.mult && !na.tip);
    // 泡的點一下／Esc／離開(§3.5,canon › Tooltip):另開一個 vm 跑真的 trMultEl／trMultTipSet／trMultTipWire,document 與 window 是記監聽的假物件
    { const L = { doc: {}, win: {} }, btns = [];
      const cl = (o) => ({ set: new Set(), toggle(c, on) { if (on) this.set.add(c); else this.set.delete(c); }, contains(c) { return this.set.has(c); }, add(c) { this.set.add(c); } });
      const el = (tag, cls, text) => { const n = { tag, className: cls || "", text: text || "", dataset: {}, attrs: {}, kids: [], on: {}, isConnected: true, hover: false, fv: false, classList: cl(),
        setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, hasAttribute(k) { return k in this.attrs; }, append(...c) { this.kids.push(...c); }, appendChild(c) { this.kids.push(c); return c; },
        addEventListener(e, f) { this.on[e] = f; }, getClientRects() { return [1]; }, matches() { return this.hover || this.fv; }, closest() { return this.tag === "button" ? this : null; } };
        if (tag === "button") btns.push(n); return n; };
      const T = vm.createContext({ document: { addEventListener: (e, f) => { L.doc[e] = f; }, querySelectorAll: () => btns.filter((b) => b.isConnected) }, window: { addEventListener: (e, f) => { L.win[e] = f; } },
        trEl: el, trFmt: (v) => v.toLocaleString("en-US"), trUnit: () => "USDT", trTipSeq: 0, Math, isFinite });
      vm.runInContext(src.slice(src.indexOf("/* 部位頁合計列的淨值倍數(SPEC §3.5"), src.indexOf("/* 啟動確認框最上面那一句")).replace(/^(const|let) /gm, "var "), T);
      const mk = () => vm.runInContext("trMultEl({ mult: '淨值 17.00×', x: 17, eq: 10000 }).kids[0]", T);
      const esc = () => { let stopped = false; L.win.keydown({ key: "Escape", isComposing: false, keyCode: 27, preventDefault() {}, stopPropagation() { stopped = true; } }); return stopped; };
      const b1 = mk(), wired = typeof L.doc.click === "function" && typeof L.win.keydown === "function";
      L.doc.click({ target: b1 }); const opened = b1.classList.contains("is-on") && vm.runInContext("TR_MULT_TIP.open", T);
      b1.isConnected = false; const b2 = mk(); const keptOpen = b2.classList.contains("is-on");   // 輪詢重畫:新節點照樣開著
      const escStopped = esc(), muted = vm.runInContext("TR_MULT_TIP.muted", T) && !b2.classList.contains("is-on") && b2.hasAttribute("data-tip-off");
      b2.isConnected = false; const b3 = mk(); const keptMuted = b3.hasAttribute("data-tip-off") && !b3.classList.contains("is-on");   // Esc 收掉的狀態也跨重畫
      b3.on.mouseleave(); const back = !vm.runInContext("TR_MULT_TIP.muted", T) && !b3.hasAttribute("data-tip-off");
      const escIdle = esc();   // 沒有看得到的泡:Esc 照給下面(關框)
      b3.hover = true; const escHover = esc() && b3.hasAttribute("data-tip-off");
      b3.on.blur(); L.doc.click({ target: b3 }); L.doc.click({ target: { closest: () => null } }); const outside = !b3.classList.contains("is-on");
      ok("倍數泡:點一下開、重畫後照開;Esc 只收泡(攔下、掛 data-tip-off)、收掉的狀態跨重畫;離開後恢復;沒泡時 Esc 照往下傳;滑過時 Esc 也收;點別處收",
        wired && opened && keptOpen && escStopped && muted && keptMuted && back && escIdle === false && escHover && outside, J({ wired, opened, keptOpen, escStopped, muted, keptMuted, back, escIdle, escHover, outside })); }
    vm.runInContext("envHeadState = this.__hs; trEquity = this.__eq;", Object.assign(ctx, { __hs: prevHs, __eq: prevEq }));
    // 配置頁那一句(§3.4):跑真的 trAmountTable;跟有沒有失敗無關,口徑與門檻同部位頁
    const cfg = (o) => { ctx.TR = bag(o.venues || { binance: V }); const R4 = ctx.TR.st.report; ctx.TR.edits = o.edits || {}; R4.config.amounts = o.amounts || { btc: 85000, eth: 85000 };
      ctx.TR.list.push({ name: "eth", displayName: "ETH", hasBacktest: true, symbol: "ETHUSDT" });
      const st = { btc: { symbol: "BTCUSDT", position: 1, market: "swap" }, eth: { symbol: "ETHUSDT", position: 1, market: o.ethMarket || "swap" } };
      const all = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), this.__st)", Object.assign(ctx, { __st: st })));
      const n = all.find((x) => /\bpf-foot lev\b/.test(x.className)); return n ? { text: n.textContent, hidden: n.hidden, seen: n.dataset.lev || "" } : null; };
    const c1 = cfg({}), c2 = cfg({ amounts: { btc: 5000, eth: 5000 } }), c3 = cfg({ ethMarket: "spot" }), c4 = cfg({ amounts: { btc: 5000, eth: 5000 }, edits: { btc: 200000 } });
    ok("配置頁:乾淨 17 倍 → 合計列底下句 4(曝光 cfg);1 倍、有現貨列 → 這一行藏著;正在改的金額跨過 2 倍就出(用 edits 算)",
      !!c1 && c1.text === FACT("17.00") && c1.hidden === false && c1.seen === "cfg" && !!c2 && c2.hidden === true && c2.text === "" && !!c3 && c3.hidden === true && !!c4 && c4.hidden === false && c4.text === FACT("20.50"), J({ c1, c2, c3, c4 }));
    ok("接線:配置頁打字時 paintTotal 重算那一句(trLevFactNow(am, states, zt.mult)),一句接在合計列後面、儲存列前面",
      /const fact = trLevFactNow\(am, states, zt\.mult\);/.test(cutF(src, "trAmountTable")) && /paintTotal\(\); frag\.appendChild\(total\); frag\.appendChild\(levCfg\);\n  paintBar\(\); frag\.appendChild\(bar\);/.test(cutF(src, "trAmountTable")));
    ok("接線:曝光只在節點進到視窗才送(IntersectionObserver),今天送過就不再 observe;名字走 TR_LEV_FEATURE 表(pos／cfg)",
      /TR_LEV_SEEN_IO = typeof IntersectionObserver === "function" \? new IntersectionObserver/.test(src) && /if \(!en\.isIntersecting\) return;/.test(src)
      && /const TR_LEV_FEATURE = \{ pos: "lev_pos_shown", cfg: "lev_cfg_shown" \};/.test(src) && /if \(trLevSentToday\(k\)\) return;\n  TR_LEV_SEEN_IO\.observe\(node\)/.test(src)); } }

// Wei 11-01:部位大小沒填不代填;填過就原樣,只有用戶手動改才變。這段跑真的 mpsRows／mgApply／mgFundText／mgFundFormat／mgSzFundCcy／mgBag,只 stub 周邊
{ let ccy = "USDT", prop = null, stored = { a: 280000, b: 120000 }; const fx = { USDT: 1, TWD: 32 }, store = {}, cfOpens = [], saves = [];
  const zone = { a: "USDT", b: "USDT", tw: "TWD" }; const G0 = () => vm.runInContext("mgBag()", ctx);
  const el = (tag, cls, txt) => { const e = { tag, cls, kids: [], dataset: {}, type: "", title: "", disabled: false, parentNode: null, get text() { return (txt == null ? "" : String(txt)) + this.kids.map((k) => k.text).join(" "); },
    appendChild(k) { this.kids.push(k); return k; }, append(...k) { k.forEach((x) => this.kids.push(x)); }, setAttribute() {}, addEventListener() {} }; return e; };
  const ctx = vm.createContext({ console, JSON, Promise, Math, Object, MG_SIZE_KEY: "ws_mg_sizing", MG_SEL_KEY: "ws_mg_members", MG_OPT_KEY: "ws_mg_opt", localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); saves.push(k); } },
    t: (k, o) => k + (o ? J(o) : ""), trEl: (c, n, x) => el(c, n, x), mpsProp: () => prop, trFxView: () => ({ base: ccy, fx }), mpsNoSeriesKey: () => "sz.shortMdd", mgMembers: () => (prop ? prop.members : []),
    TR_ZONE_LOTS: "lots", trVenueId: () => null, trUnit: () => null, trMultZone: () => null, trZoneOrder: (ks) => ["USDT", "USDC", "TWD", "lots", "?"].filter((z) => ks.indexOf(z) >= 0), mpsConv: (v, a, b) => (a === b ? v : fx[a] && fx[b] ? (v / fx[a]) * fx[b] : null),
    trZoneOf: (n) => zone[n], TR_ZONE_UNKNOWN: "?", TR_TXF_CCY: "TWD", trCtStored: () => null, trStored: () => stored, trBase: () => stored, trNames: () => Object.keys(prop.weights), trTxfPrice: () => null, trRoundLots: (x) => Math.round(x),
    mgSpec: () => null, mgCt: () => null, mgProposal: () => prop, mgSameAsAmounts: () => true, trCfgUnread: () => false, trReport: () => ({}), trPoGone: () => false, trackFeature: () => {}, trCfOpen: (o) => cfOpens.push(o), mgMethod: () => null, poSetTab: () => {}, mgPaint: () => {} });
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgSave", "mpsMembers", "mpsWeight", "mpsFundOf", "mpsLev", "mpsRows", "mpsAmountsPayload", "mgApply", "mgSizeNum", "mgTableCcys", "mgFundDefault", "mgFundAskCcy", "mgSzFundCcy", "mgUnitReread", "mpsConvAny", "mgFundText", "mgFundFormat"].map((n) => cutF(psrc, n)).join("\n") + "\n" + ["trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity"].map((n) => cutF(src, n)).join("\n"), ctx);
  ctx.TR = { env: "local", sig: {}, edits: {}, ct: { edits: {}, basis: {} } };
  const call = (s) => vm.runInContext(s, ctx), P1 = { members: ["a", "b"], weights: { a: 0.75, b: 0.25 }, ann_vol_pct: 20, port_returns: { r: [0.01, -0.02, 0.015, -0.01] } };
  // 頁面上投入資金那一格顯示的字(spec portfolio-optimize-lite §2:部位大小攤在頁面上,沒有設定鈕與框)
  const chip = () => { const z = G0().sizing; return z.fund === null ? "" : call("mgFundText")(z.fund) + " " + call("mgSzFundCcy()"); }, apply = () => { const n = cfOpens.length; call("mgApply({})"); return cfOpens.length - n; };
  prop = P1;
  { const d = call("mpsRows()");
    ok("沒填過:投入資金那格空著,表每列 null;已存 400,000、歷史波動 20% 都不會變成預設;〔套用〕不開確認框、沒有寫進主機的金額", chip() === "" && d.amount === null && d.lev === null && d.eff === null && d.rows.every((r) => r.money === null && r.native === null) && apply() === 0 && d.gap === "mg.needSize", J([chip(), d]));
    ok("沒填過:不釘任何值,存檔還是全空(頁面上只有用戶打字才存)", J(G0().sizing) === J(F.mpsSizingClean(null)) && !/mpsSizingPin|mgPinUsed/.test(psrc)); }
  { G0().sizing = F.mpsSizingClean({ fund: 11000, fundCcy: "USDT" }); const d = call("mpsRows()"), a = chip(), n = apply();
    G0().sizing = F.mpsSizingClean({ method: "vol", target: { vol: 26.4 } }); const e = call("mpsRows()"), b = chip(), n2 = apply();
    G0().sizing = F.mpsSizingClean({ fund: 11000, fundCcy: "USDT", method: "lev" }); const f = call("mpsRows()"), c = chip(), n3 = apply();
    ok("只填一半:只有投入資金／只有目標／選了方法沒填目標,都不出金額、不能套用,缺什麼講什麼", d.eff === null && e.eff === null && f.eff === null && n + n2 + n3 === 0 && [d.gap, e.gap, f.gap].join() === "mg.needMethod,mg.needFund,mg.needTarget" && a === "11,000 USDT" && b === "" && c === "11,000 USDT", J([a, b, c, d.gap, e.gap, f.gap])); }
  // 填過:11,000 USDT、目標波動 26.4%、歷史波動 20% → 1.32×
  const filled = { fund: 11000, fundCcy: "USDT", method: "vol", target: { vol: 26.4, mdd: null, lev: null } }, fp = J(F.mpsSizingClean(filled));
  G0().sizing = F.mpsSizingClean(filled); call("mgSave(TR, MG_SIZE_KEY, mgBag().sizing)");
  const rnd = () => J(call("mpsRows()").rows.map((r) => Math.round(r.native))), base = rnd(), n0 = saves.length;
  ok("填過:金額 = 11,000 × 1.32 × 權重,投入資金照填的寫", base === J([10890, 3630]) && chip() === "11,000 USDT", base + chip());
  { ctx.B = { env: "local", sig: {} }; const G = call("mgBag(B)"); ok("重開:新的一袋原樣讀回", J(G.sizing) === fp, J(G.sizing)); }
  ccy = "TWD";
  ok("存檔的幣在表上時信封的 currency 換了、成員換區:投入資金仍是 11,000 USDT,不換算;金額用的本金沒變;存檔沒動", chip() === "11,000 USDT" && call("mpsRows()").amount === 11000 && call("mpsRows()").ccy === "USDT" && J(G0().sizing) === fp && saves.length === n0, chip());
  { prop = { members: ["tw", "b"], weights: { tw: 0.5, b: 0.5 }, ann_vol_pct: 20 }; const d = call("mpsRows()");
    ok("成員變動:新成員在台幣區,本金還是 11,000 USDT,只有那一列換匯(14,520 × 0.5 × 32);鈕不變", Math.round(d.rows.find((r) => r.name === "tw").native) === 232320 && Math.round(d.rows.find((r) => r.name === "b").native) === 7260 && chip() === "11,000 USDT", J(d));
    delete fx.TWD; const e = call("mpsRows()"); fx.TWD = 32;
    ok("缺匯率:鈕與本金不變,那一列 null 標 fxMissing(套用講缺匯率,不是叫人重填)", chip() === "11,000 USDT" && e.rows.find((r) => r.name === "tw").native === null && e.rows.find((r) => r.name === "tw").fxMissing === true && e.gap === null, J(e)); }
  ccy = "USDT"; prop = Object.assign({}, P1, { ann_vol_pct: 14, port_returns: { r: [0.02, -0.03, 0.01] } }); stored = { a: 1, b: 2 };
  { const n1 = rnd();
    ok("報告更新／重跑優化:目標與本金不跟著新結果,只有槓桿照新波動重算;已存金額變了也不影響", n1 === J([15557, 5186]) && J(G0().sizing) === fp, n1); }
  G0().sizing = F.mpsSizingClean({ fund: 11000, fundCcy: "USDT", method: "mdd", target: { vol: 26.4, mdd: 15 } }); prop = { members: ["a", "b"], weights: { a: 0.5, b: 0.5 }, ann_vol_pct: 20, port_returns: null };
  { const d = call("mpsRows()"), before = J(G0().sizing);
    ok("選最大回撤但這份沒序列:照實講算不出來,不退回目標波動(即使目標波動有填、歷史波動也有);方法與目標不動;不能套用", d.lev === null && d.eff === null && d.gap === "sz.shortMdd" && chip() === "11,000 USDT" && apply() === 0 && J(G0().sizing) === before, J(d)); }
  { prop = Object.assign({}, P1, { ann_vol_pct: null }); G0().sizing = F.mpsSizingClean(filled); const a = call("mpsRows()").gap;
    prop = P1; G0().sizing = F.mpsSizingClean({ fund: 1, fundCcy: "USDT", method: "mdd", target: { mdd: 9999 } }); const b = call("mpsRows()").gap;
    ok("目標波動缺歷史波動、回撤目標反推不出來:各講各的原因", a === "mg.sizeNoHist" && b === "mg.sizeNoSolve", J([a, b])); }
  // 真錢防線:匯率失效時非台指期列 native 是 null,鈕還開著就按下去,不能送成 0(同 web mgApplySuggest,不只靠按鈕 disabled)
  { prop = P1; ccy = "USDT"; G0().sizing = F.mpsSizingClean(filled);
    vm.runInContext("var __mr = mpsRows; mpsRows = function () { var d = __mr(); d.rows.forEach(function (r) { if (!r.spec) r.native = null; }); return d; };", ctx);
    const rows = call("mpsRows()").rows, n = apply();
    vm.runInContext("mpsRows = __mr;", ctx);
    ok("套用金額:非台指期列 native 是 null → 不開確認框、不寫金額(web 同一道防線)", rows.some((r) => !r.spec) && n === 0, { n, rows: rows.length }); }
  { prop = P1; ccy = "USDT"; G0().sizing = F.mpsSizingClean(filled); const n = saves.length, opened = apply(), o = cfOpens[cfOpens.length - 1]; o.onSaved({}, {});
    ok("套用成功:部位大小設定一個字都不動,也不多存", opened === 1 && J(G0().sizing) === fp && saves.length === n, J(G0().sizing)); }
  { const fmt = (v, at) => { const inp = { value: v, selectionStart: at === undefined ? v.length : at, setSelectionRange(x) { this.caret = x; } }; const out = call("mgFundFormat")(inp); return [out, inp.caret]; };
    ok("投入資金:整數部分千分位、小數照打的留著;非數字字元與多的小數點拿掉;游標落回同一個數字後面", J(fmt("12345.67")) === J(["12,345.67", 9]) && fmt("0012a3")[0] === "123" && fmt("1.2.3")[0] === "1.23" && fmt("")[0] === "" && J(fmt("1234567", 4)) === J(["1,234,567", 5])
      && call("mgFundText")(12345.67) === "12,345.67" && call("mgFundText")(11000) === "11,000" && call("mgSizeNum")("12,345.67", /\s*[A-Za-z]+$/) === 12345.67); }
  { prop = P1; G0().sizing = F.mpsSizingClean({ fund: 11000, fundCcy: "USDT" }); ccy = "TWD"; const kept = call("mgSzFundCcy()"); G0().sizing = F.mpsSizingClean(null); const fresh = call("mgSzFundCcy()"); ccy = "USDT";
    const bp = cutF(psrc, "mgBuildPage");
    // display-ccy §5.1:顯示幣別不再是來源(表上只有 USDT 時預設就是 USDT);表上兩種幣以上才出單位下拉
    ok("幣別:存的幣在表上就照存的;沒填照表上的幣(不讀顯示幣別);清空 = 回到沒填、幣別也清;打字才存、方法只換方法、清空目標 = null;兩種幣以上才有單位下拉",
      kept === "USDT" && fresh === "USDT" && /if \(units\.length > 1\) \{/.test(bp) && /unitSel = uw\.appendChild\(trEl\("select"\)\)/.test(bp) && /save\(n === null \? \{ fund: null, fundCcy: null \} : \{ fund: n, fundCcy: mgSzFundCcy\(\) \}\)/.test(bp)
      && /if \(m !== G\.sizing\.method\) \{ save\(\{ method: m \}\); sized\(\); \}/.test(bp) && /save\(\{ target: Object\.assign\(\{\}, G\.sizing\.target, \{ \[m\]: mgSizeNum\(v, /.test(bp), J([kept, fresh])); }
  // 沒記幣別的舊存檔當成沒填(Wei 12-28):不猜成顯示幣別(猜的話顯示幣別一換就差約 32 倍),方法與目標留著,不寫檔
  { ccy = "TWD"; prop = { members: ["tw", "b"], weights: { tw: 0.5, b: 0.5 }, ann_vol_pct: 20 }; const n = saves.length; G0().sizing = F.mpsSizingClean({ fund: 5000, method: "vol", target: { vol: 20 } }); const d = call("mpsRows()"), box = apply(); ccy = "USDT"; const s = G0().sizing;
    ok("舊存檔沒幣別:當成沒填,每列沒有金額、套用不開框、不寫檔;方法與目標留著", s.fund === null && s.fundCcy === null && s.method === "vol" && s.target.vol === 20 && d.eff === null && d.rows.every((r) => r.native === null && r.lots === null) && box === 0 && saves.length === n, J([s, d.eff])); }
  ok("預覽只留槓桿、年化波動、最大回撤扣掉口徑那一項(總部位就是表底合計,spec §3);舊的預設本金、代填目標、退回方法全拿掉", !/amt|mpsFundCcy/.test(cutF(psrc, "mpsPreview")) && /\["lev", "vol", "mdd"\]\.filter/.test(cutF(psrc, "mpsPreview")) && !/mpsMethodOf|mpsTargetOf|mpsFundDefault|mpsFundAs|mpsFundFxMissing/.test(psrc));
}
// 缺匯率走 mgFxWhy;沒填與算不出來各走自己的原因
{ let expired = false, cloud = { code: "OK" };
  const ctx = vm.createContext({ mgSameAsAmounts: () => true, trCfgUnread: () => false, trReport: () => ({}), trStored: () => ({}), trFxView: () => ({ expired }), TR_BAGS: { cloud: { st: { get cloud() { return cloud; } } } } });
  vm.runInContext(["mgFxWhy", "mgApplyWhy"].map((n) => cutF(psrc, n)).join("\n"), ctx);
  const why = vm.runInContext("mgApplyWhy", ctx), fxd = { eff: 1, rows: [{ fxMissing: true }], gap: null }, w = [why(fxd, true, true)]; cloud = null; w.push(why(fxd, true, true)); expired = true; w.push(why(fxd, true, true)); expired = false; cloud = { code: "OK" };
  w.push(why({ eff: null, rows: [], gap: "mg.needFund" }, false, true), why({ eff: null, rows: [], gap: "sz.shortMdd" }, false, true));
  ok("套用停用原因只講實際缺的那格:缺匯率三句(登入正常／沒登入／匯率過期);缺投入資金就講投入資金;最大回撤沒序列講原因", J(w) === J(["mg.applyWhyFx", "mg.applyWhyLogin", "mg.applyWhyFxOld", "mg.needFund", "sz.shortMdd"]), J(w)); }
// 雲端:部位大小寫進主行程(ui-prefs.json),重開後新的一袋非同步讀回;讀回前用戶已經設過就不蓋;換人(C.mg 清掉)回來的那份丟掉
{ const cloudSet = []; const r1 = { sizing: F.mpsSizingClean({ fund: 86372, fundCcy: "USDT", method: "vol", target: { vol: 10.6 } }) }, store = {};
  const ctx = vm.createContext({ console, JSON, Promise, MG_SIZE_KEY: "ws_mg_sizing", MG_SEL_KEY: "ws_mg_members", MG_OPT_KEY: "ws_mg_opt", localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
    window: { blave: { mgSizingCloud: () => Promise.resolve({ ok: true, v: ctx.cloudFile, opt: null }), mgSizingCloudSet: (v) => { cloudSet.push(v); ctx.cloudFile = JSON.parse(JSON.stringify(v)); return Promise.resolve(true); } } }, mgPaint: () => { ctx.painted = (ctx.painted || 0) + 1; } });
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgSave"].map((n) => cutF(psrc, n)).join("\n"), ctx);
  const C = { env: "cloud", sig: {} }; ctx.C = C; ctx.TR = C; const Gc = vm.runInContext("mgBag(C)", ctx);
  const cloudTest = (async () => {
    await new Promise((r) => setTimeout(r, 5));
    Gc.sizing = r1.sizing; vm.runInContext("mgSave", ctx)(C, "ws_mg_sizing", Gc.sizing);
    const C2 = { env: "cloud", sig: {} }; ctx.C2 = C2; ctx.TR = C2; const before = J(vm.runInContext("mgBag(C2)", ctx).sizing);
    await new Promise((r) => setTimeout(r, 5));
    const after = C2.mg.sizing;
    const C3 = { env: "cloud", sig: {} }; ctx.C3 = C3; const G3 = vm.runInContext("mgBag(C3)", ctx); G3.sizingSet = true; G3.sizing = F.mpsSizingClean({ fund: 7, fundCcy: "USDT" });
    const C4 = { env: "cloud", sig: {} }; ctx.C4 = C4; vm.runInContext("mgBag(C4)", ctx); C4.mg = null;
    await new Promise((r) => setTimeout(r, 5));
    ok("重開(雲端):部位大小寫進主行程;新的一袋讀回同一份並重畫;讀回前已設過的不蓋;換人後回來的丟掉",
      cloudSet.length === 1 && before === J(F.mpsSizingClean(null)) && J(after) === J(r1.sizing) && ctx.painted >= 1 && G3.sizing.fund === 7 && C4.mg === null && !("ws_mg_sizing" in store && JSON.parse(store.ws_mg_sizing).fund === 7), J([cloudSet.length, before, after, ctx.painted, G3.sizing, C4.mg])); })();
  global.__sizingCloudTest = cloudTest; }
// Wei 11-01:成員、方法、參數同一條規則:填過就一直用,主機換了不跟著換;沒有值不代選。跑真的 mgBag／mgInit／mgPrune／mgMembers／mgMethodOk／mgRunOptimize／mgRunBacktest
const mgOptTest = (async () => {
  const store = {}, sets = [], sizingSets = []; let cloudRead = () => ({ ok: true, v: null, opt: null }), report = { manager: {}, config: {} }, stored = { a: 1, b: 2 };
  const fields = [], els = { "mgm-err": { hidden: true, textContent: "" }, "mgm-ok": { disabled: false }, "mgm-fields": { textContent: "", querySelectorAll: () => fields, appendChild() {} }, "po-opt": { querySelector: () => null }, "mgm-desc": {}, "mgm-params": {} };
  const ctx = vm.createContext({ console, JSON, Promise, Object, MG_SIZE_KEY: "ws_mg_sizing", MG_SEL_KEY: "ws_mg_members", MG_OPT_KEY: "ws_mg_opt", TR_ZONE_UNKNOWN: "?", localStorage: { getItem: (k) => { if (ctx.lsBroken) throw new Error("x"); return k in store ? store[k] : null; }, setItem: (k, v) => { store[k] = String(v); } },
    window: { blave: { mgSizingCloud: () => Promise.resolve().then(() => cloudRead()), mgSizingCloudSet: (v) => { sizingSets.push(v); return Promise.resolve(true); }, mgOptCloudSet: (v) => { sets.push(JSON.parse(J(v))); return Promise.resolve(true); } } },
    t: (k, o) => k + (o ? J(o) : ""), $: (id) => els[id], trReport: () => report, trStored: () => stored, trCfgUnread: () => false, mgPaint: () => { ctx.painted = (ctx.painted || 0) + 1; }, mgMethodClose: () => {}, mgRefreshThen: (S, go) => { ctx.ran = (ctx.ran || 0) + 1; }, mgSendOptimize: () => { ctx.ran = (ctx.ran || 0) + 1; }, mgMethodFields: () => {}, mgShort: () => null, trackFeature: () => {}, mgJobKey: () => null, mgRunning: () => false, mgJobAny: () => null, mgSig: () => null });
  const has = ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgSave", "mgManager", "mgBlocked", "mgReportedBuiltins", "mgBuiltins", "mgMethod", "mgAllocators", "mgAllocLabel", "mgInit", "mgPrune", "mgOptBlockReason", "mgMembers", "mgSetMembers", "mgProposal", "mgNotDropped", "mgMethodOk", "mgBtBlockReason", "mgOptSig", "mgRunOptimize", "mgRunBacktest", "mgArgs", "mgWireAlloc"];
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\n" + has.map((n) => cutF(psrc, n)).join("\n"), ctx);
  const call = (s) => vm.runInContext(s, ctx), wait = () => new Promise((r) => setTimeout(r, 5));
  const M = (extra) => Object.assign({ can_manage: true, builtin_methods: [{ name: "equal", params: {} }, { name: "slope", params: { lookback: 365 } }, { name: "sharpe", params: { lookback: 365 } }], default_method: "equal", allocators: [], strategies: [] }, extra);
  const bag = (env) => { ctx.TR = { env: env || "local", sig: {}, list: [{ name: "a" }, { name: "b" }, { name: "c" }], listLoaded: true, api: {} }; return call("mgBag()"); };
  const init = (rep, env) => { report = rep; const G = bag(env); if (G.prefs === "ok") { call("mgInit(mgBag())"); call("mgPrune(mgBag())"); } return G; };
  let G = init({ manager: M(), config: {} });
  ok("全新、主機什麼都沒有:方法空著,不套 default_method;跑優化與回測都不送,講要選方法", G.alloc === null && call("mgOptBlockReason()") === "mg.needAlloc" && call("mgBtBlockReason()") === "mg.needAlloc" && (call("mgRunOptimize()"), call("mgRunBacktest()"), !ctx.ran) && !("ws_mg_opt" in store), J(G.alloc));
  G = init({ manager: M(), config: { allocator: null, weights: {} } });
  ok("config 有 allocator:null 但沒上線:仍空著,不當 slope", G.alloc === null);
  G = init({ manager: M(), config: { weights: { a: 1 } } });
  ok("已上線的舊 config 沒寫 allocator = slope(同 manager.py);回看天數沒填帶 365(Wei 11-17),不再擋著要用戶填", G.alloc === "slope" && G.params.lookback === 365 && call("mgOptBlockReason()") === null, J([G.alloc, G.params, call("mgOptBlockReason()")]));
  G = init({ manager: M({ proposal: { members: ["a", "b"], allocator: "sharpe", params: { lookback: 120 } }, backtest_job: { status: "done", members: ["a", "b"], allocator: "slope", params: { lookback: 90 } } }), config: { allocator: "equal" } });
  const j = [G.alloc, G.params.lookback];
  G = init({ manager: M({ proposal: { members: ["a", "b"], allocator: "sharpe", params: { lookback: 120 } } }), config: { allocator: "equal" } }); const p = [G.alloc, G.params.lookback];
  G = init({ manager: M(), config: { allocator: "equal" } });
  ok("主機現值:回測 job > 提案 > config;這些推出來的值帶參數,但用戶沒碰過就不存", J(j) === J(["slope", 90]) && J(p) === J(["sharpe", 120]) && G.alloc === "equal" && !("ws_mg_opt" in store), J([j, p, G.alloc]));
  // 用戶在框裡選 slope、回看 90
  ctx.mgmPendSet = { alloc: "slope", params: { lookback: null } }; call("mgmPend = { G: mgBag(), alloc: 'slope', params: { lookback: null } }");
  fields.length = 0; fields.push({ dataset: { key: "lookback" }, value: "" }); call("mgMethodOk()");
  const emptyStopped = els["mgm-err"].hidden === false && els["mgm-err"].textContent === "mg.lookbackRange" && !("ws_mg_opt" in store); els["mgm-err"].hidden = true;
  fields[0].value = "90"; call("mgMethodOk()");
  ok("方法框:回看空著不能確定;填了按確定存下方法與參數", emptyStopped && J(JSON.parse(store.ws_mg_opt)) === J({ alloc: "slope", params: { slope: { lookback: 90 } } }), store.ws_mg_opt);
  const prop = { members: ["a", "b"], allocator: "sharpe", params: { lookback: 365 }, weights: { a: 0.5, b: 0.5 } };
  store.ws_mg_members = J(["a", "b"]);
  G = init({ manager: M({ proposal: prop, backtest_job: { status: "done", members: ["a", "b"], allocator: "sharpe", params: { lookback: 365 } } }), config: { allocator: "sharpe", amounts: {} } }); stored = { a: 1, b: 2 };
  ok("重開、機器上的提案是別的方法算的:用戶選的 slope／90 不換;提案不算這組的(照 slope 重算,spec portfolio-optimize-lite §4)", G.alloc === "slope" && G.params.lookback === 90 && call("mgProposal()") === null, J([G.alloc, G.params]));
  report = { manager: M({ builtin_methods: [{ name: "equal", params: {} }] }), config: {} }; call("mgPrune(mgBag())");
  const gone = [G.alloc, G.params.lookback, call("mgOptBlockReason()"), call("mgBtBlockReason()")]; const n0 = ctx.ran || 0; call("mgRunOptimize()"); call("mgRunBacktest()");
  report = { manager: M(), config: {} }; call("mgPrune(mgBag())");
  ok("方法暫時不在(報告這一輪沒帶到／自訂方法被刪):不換方法、不清參數,跑優化與回測都不送並講原因;回來了還是原值", J(gone) === J(["slope", 90, 'mg.allocGone{"method":"mg.slope"}', 'mg.allocGone{"method":"mg.slope"}']) && (ctx.ran || 0) === n0 && G.alloc === "slope" && G.params.lookback === 90 && !/mgDefaultAlloc|default_method/.test(psrc), J(gone));
  report = { manager: M({ allocators: [{ name: "mine", params: { a: 1, on: true } }] }), config: {} };
  store.ws_mg_opt = J({ alloc: "mine", params: { mine: { a: 2 } } }); G = init(report);
  ok("自訂方法多宣告一格:填過的留著,沒填過的 null,不用宣告值;不能跑", G.alloc === "mine" && G.params.a === 2 && G.params.on === null && call("mgOptBlockReason()") === 'mg.needParams{"method":"mine"}', J(G.params));
  { const before = store.ws_mg_opt; call("mgmPend = { G: mgBag(), alloc: 'mine', params: { a: 2, on: null } }"); fields.length = 0; fields.push({ dataset: { key: "a" }, value: "" }, { dataset: { key: "on" }, value: "true" }); els["mgm-err"].hidden = true; call("mgMethodOk()"); const blankNum = els["mgm-err"].hidden === false && store.ws_mg_opt === before && G.params.on === null;
    fields[0].value = "3"; fields[1].value = ""; els["mgm-err"].hidden = true; call("mgMethodOk()");
    ok("自訂參數:數字格與布林格空著都不能確定,空字串不會變成 0 或 false", blankNum && els["mgm-err"].hidden === false && store.ws_mg_opt === before, store.ws_mg_opt); els["mgm-err"].hidden = true; }
  { store.ws_mg_opt = J({ alloc: "slope", params: { slope: { lookback: 90 }, sharpe: { lookback: 120 } } }); G = init({ manager: M(), config: {} }); ctx.ran = 0; call("mgRunOptimize()");
    const a = JSON.parse(store.ws_mg_opt); G.alloc = "equal"; G.params = {}; G.optBusy = false; call("mgRunBacktest()"); const b = JSON.parse(store.ws_mg_opt);
    ok("拿主機推的值跑優化／回測也算用戶確認:存下來;各方法填過的參數各自留著", ctx.ran === 2 && a.params.sharpe.lookback === 120 && b.alloc === "equal" && b.params.slope.lookback === 90 && J(b.params.equal) === "{}", J([a, b])); }
  // 成員
  delete store.ws_mg_members; stored = { a: 1, b: 2 }; G = bag(); const seeded = J(call("mgMembers()"));
  ctx.mgSetMembersArg = ["a", "c"]; call("mgSetMembers(TR, ['a', 'c'])"); const picked = JSON.parse(store.ws_mg_members); stored = { b: 2 }; G = bag(); const again = J(call("mgMembers()"));
  ctx.TR.list = [{ name: "a" }]; const shrunk = J(call("mgMembers()")); const kept = store.ws_mg_members;
  ok("成員:第一次帶配置那組;勾過之後配置怎麼變都照勾的;清單一時少一支只影響畫面,存檔不變", seeded === J(["a", "b"]) && J(picked) === J(["a", "c"]) && again === J(["a", "c"]) && shrunk === J(["a"]) && kept === J(["a", "c"]), J([seeded, picked, again, shrunk, kept]));
  // 雲端
  sets.length = 0; cloudRead = () => ({ ok: true, v: { fund: 5, fundCcy: "USDT", method: "lev", target: { lev: 2 } }, opt: { sel: ["a", "c"], alloc: "slope", params: { slope: { lookback: 90 } } } });
  G = bag("cloud"); const load0 = [G.prefs, J(call("mgMembers()")), G.sel]; call("mgSave(TR, MG_SEL_KEY, ['x'])"); call("mgSave(TR, MG_SIZE_KEY, {})");
  await wait();
  ok("雲端讀回前:成員不從配置填也不存,任何 mgSave 都不寫;讀回後成員、方法、參數、部位大小都是存的那份", J(load0) === J(["loading", J(["b"]), null]) && sets.length === 0 && sizingSets.length === 0 && G.prefs === "ok" && J(G.sel) === J(["a", "c"]) && G.optSaved.alloc === "slope" && G.sizing.fund === 5 && J(call("mgMembers()")) === J(["a", "c"]), J([load0, sets, G.sel]));
  ctx.TR.list = [{ name: "a" }, { name: "b" }, { name: "c" }]; call("mgSetMembers(TR, ['a'])");
  ok("雲端勾成員:整份寫回(sel 帶方法與參數),沒有另一條路", sets.length === 1 && J(sets[0]) === J({ sel: ["a"], alloc: "slope", params: { slope: { lookback: 90 } } }), J(sets));
  cloudRead = () => ({ ok: true, v: { fund: 5, method: "lev" }, opt: { sel: ["z"], alloc: "sharpe", params: {} } }); G = bag("cloud"); G.sizingSet = true; G.selSet = true; G.optSet = true; G.sizing = F.mpsSizingClean({ fund: 7, fundCcy: "USDT" }); G.sel = ["q"]; await wait();
  ok("讀回前用戶已動過的不蓋", G.sizing.fund === 7 && J(G.sel) === J(["q"]) && G.optSaved === null);
  cloudRead = () => ({ ok: true, v: null, opt: null }); G = bag("cloud"); await wait(); stored = { a: 1 };
  ok("雲端第一次(真的沒存過):ok、照配置那組", G.prefs === "ok" && J(call("mgMembers()")) === J(["a"]));
  // 讀不到
  for (const [name, rd] of [["主行程回 ok:false", () => ({ ok: false })], ["IPC 拒絕(null)", () => null], ["IPC 丟例外", () => { throw new Error("x"); }]]) {
    sets.length = 0; sizingSets.length = 0; cloudRead = rd; G = bag("cloud"); await wait();
    const was = G.prefs; call("mgSave(TR, MG_SIZE_KEY, {})"); call("mgSave(TR, MG_OPT_KEY, {})"); const none = J(call("mgMembers()"));
    ok("讀不到(" + name + "):標 failed 不當沒填過;不存任何東西;成員不從配置定下來", was === "failed" && sets.length === 0 && sizingSets.length === 0 && G.sel === null && none === J(["a"]), J([was, none])); }
  cloudRead = () => ({ ok: true, v: { fund: 9, fundCcy: "USDT", method: "lev", target: { lev: 1 } }, opt: null }); ctx.TR.mg.prefs = "loading"; call("mgPrefsLoad(TR)"); await wait();
  ok("重試讀得到:回到存的那份", ctx.TR.mg.prefs === "ok" && ctx.TR.mg.sizing.fund === 9);
  store.ws_mg_sizing = "{bad"; G = bag(); const lf = G.prefs; delete store.ws_mg_sizing;
  ok("本機存檔壞掉同樣標 failed", lf === "failed");
  { const C = { env: "cloud", sig: {} }; ctx.C = C; ctx.TR = C; cloudRead = () => ({ ok: true, v: { fund: 3, fundCcy: "USDT", method: "lev" }, opt: null }); call("mgBag(C)"); const old = C.mg; C.mg = null; await wait();
    ok("換人後才回來的那份丟掉", old.sizing.fund === null); }
  { G = init({ manager: M(), config: { allocator: "equal" } }); call("mgmPend = { G: null, alloc: 'sharpe', params: {} }"); fields.length = 0; call("mgMethodOk()");
    ok("開著方法框時換了帳號:草稿不寫進新的人", G.alloc === "equal" && !G.optSet); }
  { report = { manager: M({ builtin_methods: null, default_method: null }), config: { allocator: "slope", target_vol_pct: 40 } }; const G = bag(); call("mgInit(mgBag())"); G.params = { lookback: 90 }; ctx.ran = 0; const was = call("mgBlocked()"); call("mgRunOptimize()"); call("mgRunBacktest()"); const args = call("mgArgs()");
    ok("舊 runtime(沒回報內建方法):走先更新,跑優化與回測都不送;mgArgs 不偷補 target_vol 也不補 lookback", was === true && ctx.ran === 0 && !("target_vol" in args.params) && J(args.params) === J({ lookback: 90 }) && !/MG_TARGET_VOL_DEFAULT|target_vol_pct/.test(psrc), J(args)); }
  ok("畫面接線:讀不到時 mgPaint 只畫讀不到那一框(有重試、重新填),不定初值,也不自動送優化;優化送不出時(沒選方法／方法不見／參數空／資料不足)原因寫在〔套用金額〕下",
    cutF(psrc, "mgPaint").indexOf('if (G.prefs !== "ok")') < cutF(psrc, "mgPaint").indexOf("mgInit(G)") && cutF(psrc, "mgPaint").indexOf('if (G.prefs !== "ok")') < cutF(psrc, "mgPaint").indexOf("mgOptAuto(S)") && /box\.appendChild\(mgPrefsBox\(\)\)/.test(cutF(psrc, "mgPaint")) && /t\("mg\.prefsRetry"\)/.test(cutF(psrc, "mgPrefsBox")) && /t\("mg\.prefsReset"\)/.test(cutF(psrc, "mgPrefsBox")) && /say\.setAttribute\("role", "status"\)/.test(cutF(psrc, "mgPrefsBox")) && /trackFeature\("mg_prefs_retry"\)/.test(cutF(psrc, "mgPrefsBox")) && /trackFeature\("mg_prefs_reset"\)/.test(cutF(psrc, "mgPrefsBox")) && /G\.alloc \? mgAllocLabel\(G\.alloc\) : t\("sz\.unset"\)/.test(cutF(psrc, "mgToolbar"))
    && /mgWhyFill\(E\.why, block, \{ link: "mg\.why\.tbMethod", go: "method" \}, "mg-why-fix"\)/.test(cutF(psrc, "mgSzPlaceholder")) && /mgWhyFill\(E\.why, t\("mg\.shortOpt"\), \{ link: "mg\.why\.tbMethod", go: "method" \}, "mg-why-fix"\)/.test(cutF(psrc, "mgSzPlaceholder")) && /t\("mg\.needStrat"\) : !G\.alloc \? t\("mg\.needAlloc"\) : t\("mg\.applyWhyWait"\)/.test(cutF(psrc, "mgSzPlaceholder")));
})();
// 主行程:雲端部位大小存 ui-prefs.json、綁 who(換人 / 重新登入讀不到上一份)、清洗後才落地、不動其他鍵
{ const os = require("os"), msrc = fs.readFileSync(path.join(R, "..", "main.js"), "utf8"), pre = fs.readFileSync(path.join(R, "..", "preload.js"), "utf8");
  const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "blave-mgs-")); let who = "A";
  const ctx = { fs, path, app: { getPath: () => TMP }, currentWho: () => who };
  vm.runInNewContext([/^const uiPrefsPath = .*$/m.exec(msrc)[0], cutF(msrc, "uiPrefsPatch"), cutF(msrc, "mgSizingClean"), cutF(msrc, "mgOptCloudClean"), cutF(msrc, "mgSizingCloudGet"), cutF(msrc, "mgSizingCloudSet"), cutF(msrc, "mgOptCloudSet")].join("\n") + "\nthis.get = mgSizingCloudGet; this.set = mgSizingCloudSet; this.setOpt = mgOptCloudSet;", ctx);
  fs.writeFileSync(path.join(TMP, "ui-prefs.json"), JSON.stringify({ pdfDir: "/x", stratOrder: ["a"] }));
  const a0 = ctx.get(), w = ctx.set({ fund: 86372, fundCcy: "USDT", method: "vol", target: { vol: 10.6, mdd: "x" }, evil: "<script>" }), wo = ctx.setOpt({ sel: ["a", 3], alloc: "slope", params: { slope: { lookback: 90, bad: null }, "../x": { a: 1 } }, evil: 1 }), back = ctx.get();
  who = "B"; const asB = ctx.get(); who = null; const none = ctx.get(), wNone = ctx.set({ fund: 1 }), wNone2 = ctx.setOpt({ alloc: "x" }); who = "A";
  const file = JSON.parse(fs.readFileSync(path.join(TMP, "ui-prefs.json"), "utf8"));
  const SZ = { fund: 86372, fundCcy: "USDT", method: "vol", target: { vol: 10.6, mdd: null, lev: null } }, OP = { sel: ["a"], alloc: "slope", params: { slope: { lookback: 90 } } };
  ok("主行程:沒存過 = ok、全空;存了讀回(清洗、丟多餘鍵);換人 = ok、全空;沒登入 = 讀不到(不是沒填過)也不寫;pdfDir 與側欄偏好不動;IPC 只收自家頁面,被拒回 ok:false",
    J(a0) === J({ ok: true, v: null, opt: null }) && w === true && wo === true && J(back) === J({ ok: true, v: SZ, opt: OP }) && J(asB) === J({ ok: true, v: null, opt: null }) && J(none) === J({ ok: false }) && wNone === false && wNone2 === false
    && file.pdfDir === "/x" && J(file.stratOrder) === J(["a"]) && file.mgSizingCloud.who === "A" && file.mgOptCloud.who === "A" && !fs.readdirSync(TMP).some((f) => /blave-tmp/.test(f))
    && /handle\("mg-sizing-cloud", \(\) => mgSizingCloudGet\(\), \{ ok: false \}\);/.test(msrc) && /handle\("mg-sizing-cloud-set", \(_e, v\) => mgSizingCloudSet\(v\), false\);/.test(msrc) && /handle\("mg-opt-cloud-set", \(_e, v\) => mgOptCloudSet\(v\), false\);/.test(msrc)
    && /mgSizingCloud: \(\) => ipcRenderer\.invoke\("mg-sizing-cloud"\)/.test(pre) && /mgSizingCloudSet: \(v\) => ipcRenderer\.invoke\("mg-sizing-cloud-set", v\)/.test(pre) && /mgOptCloudSet: \(v\) => ipcRenderer\.invoke\("mg-opt-cloud-set", v\)/.test(pre), J([a0, back, asB, none, file]));
  fs.writeFileSync(path.join(TMP, "ui-prefs.json"), "{壞掉"); const bad = ctx.get(); fs.rmSync(path.join(TMP, "ui-prefs.json")); const fresh = ctx.get();
  ok("主行程:ui-prefs.json 壞掉 = 讀不到;檔不存在 = 全新安裝,ok、全空", J(bad) === J({ ok: false }) && J(fresh) === J({ ok: true, v: null, opt: null }), J([bad, fresh]));
  fs.rmSync(TMP, { recursive: true, force: true }); }
// 第三台實測(cs-0124-w3)+ 設計稽核電腦版必改
{ const ctx = vm.createContext({ t: (k, o) => k + (o ? " " + JSON.stringify(o) : ""), TR: { list: [{ name: "txf", symbol: "TXF", twd: true }, { name: "tsmc", symbol: "2330", twd: true }, { name: "btc", symbol: "BTCUSDT" }] }, PAPER: "paper", TR_TWD_RE: /^(?:TXF|MXF|TMF|\d{4,6}[A-Z]?(?:\.TWO?)?)$/, CX_VENUES: { binance: {} } });
  vm.runInContext(["trCanonSym", "trTxfSpec", "trCapitalCanon", "trTwBroker", "trVenueKind", "trTradesSym", "trPaperTwOk", "trPaperTw", "trPoAcctHere", "trPoVenue"].map((n) => { try { return cutF(src, n); } catch (_) { return ""; } }).join("\n") + "\nvar TR_TXF_SPECS = " + J({ TXF: { cv: 200, prod: "x" }, MXF: { cv: 50, prod: "y" }, TMF: { cv: 10, prod: "z" } }) + ";", ctx);
  let vid = "paper"; ctx.trVenueId = () => vid; if (typeof ctx.trReport !== "function") ctx.trReport = () => null;   // trPaperTw 經 trPoVenue → trPoAcctHere 讀報告(單帳戶 = trVenueId)
  const run = (x) => vm.runInContext(x, ctx);
  ok("模擬交易照機器(lib/order_paper):台指期以口數成交 → 部位表對得上帳(不是「—」)、picker 不鎖;台股仍不支援;加密交易所不交易台指期",
    run('trVenueKind("paper")') === "paper" && run('trTradesSym("paper", "TXF")') && run('trTradesSym("paper", "TMF")') && !run('trTradesSym("paper", "2330")') && run('trTradesSym("paper", "BTCUSDT")')
    && !run('trTradesSym("crypto", "TXF")') && !run('trPaperTw("txf")') && run('trPaperTw("tsmc")') && !run('trPaperTw("btc")') && (vid = "binance", !run('trPaperTw("tsmc")')));
  // 0.1.27:機器的 lib 回報 can_paper_twstock 才解鎖台股;加密所照舊不交易台股
  vid = "paper"; ctx.trReport = () => ({ can_paper_twstock: true });
  ok("模擬交易台股:回報 can_paper_twstock 時部位表算它、金額不鎖;加密所照舊不交易台股;沒有這欄照舊鎖",
    run('trTradesSym("paper", "2330")') && run('trTradesSym("paper", "2330@spot")') && !run('trPaperTw("tsmc")') && !run('trTradesSym("crypto", "2330")')
    && (ctx.trReport = () => ({ can_paper_twstock: false }), !run('trTradesSym("paper", "2330")') && run('trPaperTw("tsmc")'))
    && (ctx.trReport = () => null, run('trPaperTw("tsmc")'))); }
ok("① 台指期報價兩個視角都問(統一、模擬交易在這台電腦也下台指期)", /if \(txf\) trTxfWant\(\);/.test(src) && !/if \(txf && cloud\) trTxfWant/.test(src));
ok("③ 套用金額走同一道:trCfOpen 擋模擬交易台股往上加(cf-block、okDisabled),配置分頁的輸入格也是 trPaperTw",
  /const paperTw = Object\.keys\(sending\)\.filter\(\(n\) => trPaperTw\(n\) && \(Number\(sending\[n\]\) \|\| 0\) > old\(n\)\);/.test(src) && /\n  blocked = badStored\.length > 0 \|\| paperTw\.length > 0;/.test(src) && /const twdRow = trPaperTw\(n\);/.test(src)
  && /mgApply[\s\S]*trCfOpen\(\{ names: trNames\(\), stored: trBase\(\), opener, source: "optimize"/.test(psrc));
{ const ctx = vm.createContext({ t: (k) => k }); vm.runInContext(cutF(src, "trCloseTag"), ctx);
  ok("確認框「平倉」:只有確定帳上有(trStratHeld true)才標;沒有(false)、讀不到(null)都不標(0.1.41);兩個確認框都帶",
    vm.runInContext("trCloseTag(5, 0, true, false)", ctx) === null && vm.runInContext("trCloseTag(5, 0, true, null)", ctx) === null && vm.runInContext("trCloseTag(5, 0, true, true)", ctx) === "tr.cfTagClose"
    && /mayFire && was > 0 && trStratHeld\(n\) === true/.test(src)); }
ok("口數列與台股列(模擬交易的台股以台幣回報)的未實現／保證金寫台幣(帳戶幣不是台幣時),表底不把台幣跟帳戶幣加在一起;拒單接在細節行底下、靠左",
  /rowCcy = lot \|\| zoneOfSym\[sym\] === TR_TXF_CCY \? TR_TXF_CCY : unit, ccy = rowCcy !== unit \? rowCcy : null/.test(src) && /const oneCcy = detRows\.every/.test(src) && /tb\.appendChild\(row\); rowOf\[sym\] = row;   \/\/ 拒單接在細節行底下/.test(src)
  && /\.pf-tbl td\.note\.po-err \{ text-align: left; \}/.test(fs.readFileSync(path.join(R, "trade.css"), "utf8")));
ok("設計稽核電腦版必改 1:合計算不出來 → 啟動框只寫「照策略組合 N 支策略下單。」、表底右邊整段不畫(含淨值)",
  /const first = t\(one \? "tr\.startPlanNOne" : "tr\.startPlanN", \{ n: String\(p\.n\) \}\);\n\s*if \(!p\.ok \|\| segs\.length < 2\) return \[first\];/.test(src) && /if \(pt && pt\.ok\) \{/.test(src) && /return \{ ok: !zt\.total\.missing,/.test(src));
{ const css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  ok("建議:「策略外」標籤同「合約」那一階(ink-3、一般字重);有說明的欄頭字畫虛線底線", /\.pf-tbl \.mkt-tag\.own-tag \{ color: var\(--ink-3\); font-weight: 400; \}/.test(css) && /\.pf-tbl th \.th-tip \{ cursor: help; text-decoration: underline dotted;/.test(css)); }
ok("1264 寬開著聊天欄(Windows 捲軸佔 17px):中欄 ≤ 600 時表頭可以折行,金額表收得進去不冒橫向捲軸",
  /@container \(max-width: 600px\) \{\n  \.pf-tbl th \{ white-space: normal; vertical-align: bottom; \}\n\}/.test(fs.readFileSync(path.join(R, "trade.css"), "utf8")));
// 備案 B(post-connect-flow):統一綁好頁主鈕「完成」、關框停在自動下單;Z 時原因行換描邊鈕「到策略組合」;統一一支台指期策略都沒有時選擇框給〔新增策略〕;埋點 cfg_go_start
{ const pres = fs.readFileSync(path.join(R, "president.js"), "utf8"), S = fs.readFileSync(path.join(R, "strings.js"), "utf8"), tel = fs.readFileSync(path.join(R, "..", "telemetry.js"), "utf8");
  ok("統一綁好頁:主鈕 pres.done.ok(完成／Done),pres.done.go 退場;按了關框、停在自動下單(從配置頁草稿連的留在配置頁接著自動儲存,Wei 12-16)", /view === "d-done" \? t\("pres\.done\.ok"\)/.test(pres) && /cxModalClose\(true\); if \(!\(TR\.open && TR\.view === "tr"\) && !\(typeof cfgAutoStay === "function" && cfgAutoStay\(\)\)\) trOpen\(\);/.test(pres)
    && S.includes('"pres.done.ok": "完成"') && S.includes('"pres.done.ok": "Done"') && !/"pres\.done\.go"/.test(S));
  ok("Z 時(設計稽核必改 1):「到策略組合」是動作列的描邊鈕,插在停用的「啟動下單」左邊;只在純 Z(沒有解除暫停、不是等回報)時出;原因行只留一句話",
    /u = trEl\("button", "btn-out", ""\); u\.type = "button"; u\.id = "tr-go-cfg"; u\.addEventListener\("click", \(\) => trZGo\(u\.dataset\.go, u\)\); \$\("tr-act"\)\.insertBefore\(u, \$\("tr-go"\)\);/.test(src)
    && /trPaintGoCfg\(zg\.btn, zg\.fill, zg\.zc\);/.test(src) && /if \(kind !== "pick" && kind !== "amt" && kind !== "draft"\) \{ poOpen\("cfg", true\); return; \}/.test(src) && !/tr-noamt-go/.test(src)
    && S.includes('"po.goCfg": "到策略組合"') && !/"tr\.startOffNoAmtShort"/.test(S));
  ok("Z 時(設計稽核必改 2):有金額、但這家都下不了 → 「還沒有{venue}能下的策略金額。」;完全沒有金額由 trZGuide 換成缺哪一步(spec-autotrade-empty),剩下的只有設定讀不到",
    /line\.append\(trUnrouted\(rr\)\.length \? t\("tr\.startOffNoRoute"\) : any \? t\("tr\.startOffNoVenueAmt", \{ venue: trVenueLabel\(vid, true\) \}\) : t\("tr\.cfgNull"\)\);/.test(src)
    && S.includes('"tr.startOffNoVenueAmt": "還沒有{venue}能下的策略金額。"') && S.includes('"tr.startOffNoVenueAmt": "No strategy has an amount {venue} can trade yet."'));
  ok("pres.s.worker* 改名:連上統一／連線中…／沒有讀到統一帳戶…(跟頁首的「下單程式」分開)", S.includes('"pres.s.worker": "連上統一"') && S.includes('"pres.s.workerRun": "連線中…"') && S.includes('"pres.s.workerFail": "沒有讀到統一帳戶。再試一次，還是不行就看設定 › 帳戶的狀態。"'));
  ok("選擇策略框:每一列都被「只下台指期」鎖住 → 清單底下 tr.pick.noTxf +〔新增策略〕(先存開框的鈕、關框、開新增策略框),這一段不導去策略庫", (() => { const i = src.indexOf('if (!mg && rows.length && rows.every((r) => r.note === "txf")) {'), seg = i < 0 ? "" : src.slice(i, src.indexOf("\n  }\n", i));
      return /t\("tr\.pick\.noTxf"\)[^\n]*t\("ns\.chip"\)/.test(seg) && /const o = psOpener; psClose\(\); if \(typeof nsOpen === "function"\) nsOpen\(o\);/.test(seg) && !/libOpen|lib\.nav/.test(seg); })() && S.includes('"tr.pick.noTxf": "還沒有台指期策略。"'));
  ok("埋點:cfg_go_start 在白名單、按「到自動下單啟動」時送;post_connect_to_cfg 不加", /"cfg_go_start",/.test(tel) && /"mg_run_now",/.test(tel) && /trackFeature\("cfg_go_start"\)/.test(src) && !/post_connect_to_cfg/.test(tel + src)); }
// 設計師:句中的 venue 用各語言自己的名字(zh 統一期貨／en President Futures,不混中英);「5 口」接「的部位」不留空白
{ const S = fs.readFileSync(path.join(R, "strings.js"), "utf8");
  ok("「還沒有{venue}能下的策略金額」的 venue 走 trVenueLabel → pres.venue(zh 統一期貨、en President Futures,不是中英並列的選單標籤);tr.startOnBook 的 {n} 後面沒有空白",
    S.includes('"pres.venue": "統一期貨"') && S.includes('"pres.venue": "President Futures"') && /if \(id === "president"\) return t\("pres\.venue"\);/.test(src)
    && /t\("tr\.startOffNoVenueAmt", \{ venue: trVenueLabel\(vid, true\) \}\)/.test(src) && S.includes('"tr.startOnBook": "帳本上還有 {n}的部位。')); }
{ const S = fs.readFileSync(path.join(R, "strings.js"), "utf8"), gone = ["tr.unsaved", "tr.exchPositions", "tr.noPositions", "tr.net.foot", "tr.unmanaged", "tr.threshold", "tr.cloud.saveIdle", "tr.cloud.saveLag",
    "tr.cloud.saveIdleUnconfirmed", "tr.cloud.saveLive.h", "tr.cloud.saveLive.b", "tr.amountFoot", "tr.pick.hint", "tr.orderFailedLast", "tr.orderFailedLastWhy", "tr.strategies", "tr.onboard"];
  // tr.onboard(「再按上方解除暫停」)跟著 B0 的〔解除暫停〕一起退場(設計簡化複看 §1:B0 走沒連接交易所的霧)
  ok("退場的 key 兩語都刪了(設計稽核偏離 #8、簡化複看 §1);還在用的 tr.pick.noneChosen / tr.noStrategies 留著", gone.every((k) => S.indexOf('"' + k + '":') < 0) && ["tr.pick.noneChosen", "tr.noStrategies"].every((k) => S.indexOf('"' + k + '":') >= 0)); }
// Wei 10-14:「載入中」只留一個;第一次安裝引擎時講在等什麼(engine.js 的 ENG.snap = enginesetup 快照)
{ const ctx = vm.createContext({ t: (k) => k }); vm.runInContext(cutF(src, "trLoadingText"), ctx);
  const L = (env, snap) => { ctx.TR = { env }; ctx.ENG = { snap }; return vm.runInContext("trLoadingText()", ctx); };
  ok("載入中的字:第一次安裝引擎 → tr.loadingEngine;更新引擎 → tr.loadingEngineUpd;裝完 / 沒有快照 / 雲端 → tr.loading",
    L("local", { phase: "run", kind: "first" }) === "tr.loadingEngine" && L("local", { phase: "run", kind: "update" }) === "tr.loadingEngineUpd"
    && L("local", { phase: "done", kind: "first" }) === "tr.loading" && L("local", null) === "tr.loading" && L("cloud", { phase: "run", kind: "first" }) === "tr.loading");
  ok("只留一個:自動下單頁頁首那一行講(trStateParts),內容區不再畫第二個「載入中…」;策略組合頁沒有頁首狀態行,寫在內容區那一處",
    /if \(state === "loading"\) return P\(null, null, TR\.env === "cloud" \? t\("tr\.cloud\.hdFetching"\) : trLoadingText\(\)\);/.test(src) && /if \(state === "loading"\) return;/.test(cutF(src, "trPaintOnboard"))
    && !/t\("tr\.loading"\)/.test(cutF(src, "trPaintOnboard")) && /trEl\("div", "pf-state", trLoadingText\(\)\)/.test(cutF(src, "poPaintCfg"))); }
// 程式稽核 audit-desktop-portfolio-2026-10-14
ok("P1-1 trRoundLots 補 1e-9(同機器 lib/portfolio、網頁 pfRoundLots):0.01 + 3×0.83 = 2.4999… → 3;負的同樣往外", C.trRoundLots(0.01 + 3 * 0.83) === 3 && C.trRoundLots(-(0.01 + 3 * 0.83)) === -3 && C.trRoundLots(2.4) === 2 && C.trLotsTarget(0.01 + 3 * 0.83).lots === 3);
{ // P0-1:雲端存完、報告還沒對上——合約與口數出自同一份快照;待對上期間下拉與換合約的存檔都鎖住
  const ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, isFinite, t: (k) => k, trackFeature() {}, poPaintCfg() {}, ctFocus() {} });
  vm.runInContext(tp.replace(/^const /gm, "var ") + "\n" + ["trReport", "trContracts", "trStored", "trBase", "trPoAcctHere", "trPoCol", "trPoHolds", "trBaseMoved", "trAcctColHere", "trColHere", "trSentHere", "trNotAppliedHere", "trCtPend", "trCtStored", "trCt", "trCtGate", "trCtPayload", "trCtPick", "trRowTxf"].map((n) => cutF(src, n)).join("\n"), ctx);
  const bag = () => ({ env: "cloud", list: [{ name: "a", symbol: "TXF" }, { name: "b", symbol: "BTCUSDT" }], edits: { b: 200 }, bad: {}, raw: {}, sig: {}, reqIds: {}, save: "sent",
    st: { alive: true, report: { config: { amounts: { a: 1, b: 100 }, contracts: {} }, can_switch_contract: true, states: {} } },
    sent: { a: 20, b: 100 }, ct: { edits: {}, basis: {}, sent: { a: "TMF" } } });   // 1 大台 → 20 微台存了、主機還沒回報
  ctx.TR = bag();
  const sending = vm.runInContext("Object.assign({}, trBase(), TR.edits)", ctx);
  const ctAll = vm.runInContext("trCtPayload(" + J(Object.keys(sending)) + ")", ctx);
  const steps = vm.runInContext("trCtSteps(" + J(sending) + ", trBase(), " + J(ctAll) + ", trCtStored)", ctx);
  ok("P0-1 1 大台換 20 微台、待對上時再改別支金額存檔:存著的合約讀送出的那一份(微台),不帶 contracts、一步送,微台那支照 20 口(不是 400)",
    vm.runInContext("trCtStored('a')", ctx) === "TMF" && ctAll === null && steps.length === 1 && steps[0].amounts.a === 20 && !steps[0].contracts && vm.runInContext("trRowTxf('a').cv", ctx) === 10, J({ ctAll, steps }));
  // 補稽核 P1-2:待對上時啟動框／表底合計／預設本金的口數配 ct.sent 的那一份(S.sent),跟已對上時同一個數
  { const need = ["trRowMoneyStored", "trZoneOf", "trZoneSum", "trPaintSegs", "trOrderAmounts", "trWillOrder", "trNoAutoRow", "trNoneBound", "trRouteOf", "trTradesRow", "trNotTradedBy", "trFxView", "trQuoteMap", "trPlanTotal", "trVenueId", "trVenueIds", "trTxfPrice", "trMultFmt", "trSymZone", "trEffSym", "trFmt", "trPaperTwOk"];
    vm.runInContext(need.map((n) => { try { return cutF(src, n); } catch (_) { return ""; } }).join("\n") + "\nvar TR_TXF = { price: 20000 }; function trEquity() { return null; } function trUnit() { return 'TWD'; }", ctx);
    const tot = (T) => { ctx.TR = T; return vm.runInContext("(function () { const p = trPlanTotal(trStored()); return p.total.segs.map((x) => (x.approx ? '≈ ' : '') + trFmt(Math.round(x.v)) + ' ' + x.ccy).join(' + ') + (p.ok ? '' : ' missing'); })()", ctx); };
    const only = (T) => { delete T.st.report.config.amounts.b; if (T.sent) delete T.sent.b; T.list = [T.list[0]]; return T; };
    const pend = only(bag()), done = only(bag()); done.sent = null; done.ct.sent = null; done.save = null; done.st.report.config = { amounts: { a: 20 }, contracts: { a: "TMF" } };
    const before = only(bag()); before.sent = null; before.ct.sent = null; before.save = null;
    const tp1 = tot(pend), td1 = tot(done), tb1 = tot(before);
    ok("P1-2 1 大台 → 20 微台待對上:合計 = 已對上時的值(4,000,000),不是 1 微台的 200,000", tp1 === td1 && tb1 === td1 && /4,000,000/.test(tp1)
      && /if \(trCtPend\(\)\) stored = trBase\(\) \|\| stored;/.test(src), J([tp1, td1, tb1])); }
    // 實機 integ2 10-18:綁了交易所、淨值還沒讀到 → 倍數那一段寫「淨值 —」;沒綁整段不出
    { const only = (T) => { delete T.st.report.config.amounts.b; if (T.sent) delete T.sent.b; T.list = [T.list[0]]; return T; }, bound = only(bag()); bound.st.report.venues = { president: { credentials: true, pair: true, order: true, account: true } };
      ctx.TR = bound; const na = vm.runInContext("trZoneSum(trStored(), null, trRowMoneyStored).multText", ctx); ctx.TR = only(bag()); const none = vm.runInContext("trZoneSum(trStored(), null, trRowMoneyStored).multText", ctx);
      ok("淨值讀不到:綁了交易所 → tr.equityMultNa(不是 0.00×、也不是空白);沒綁 → 空字串", na === "tr.equityMultNa" && none === "", J([na, none])); }
  // Windows e2e 10-14:微台 1 口 → 大台 → 微台,口數要回到 1(換算基準 = 原本的名目,存檔後也留著;不足一口不補成 1)
  { const L = { env: "local", list: [{ name: "a", symbol: "TXF" }], edits: {}, bad: {}, raw: {}, sig: {}, reqIds: {}, save: null, sent: null,
      st: { alive: true, report: { config: { amounts: { a: 1 }, contracts: { a: "TMF" } }, can_switch_contract: true, states: {} } }, ct: { edits: {}, basis: {}, sent: null } };
    ctx.TR = L; vm.runInContext("trCtPick('a', 'TXF')", ctx);
    const big = L.edits.a;
    L.st.report.config = { amounts: { a: 0 }, contracts: { a: "TXF" } }; L.edits = {}; L.ct.edits = {};   // 存檔成功:stored 換成大台 0 口,換算基準留著
    vm.runInContext("trCtPick('a', 'TMF')", ctx);
    ok("微台 1 口 → 大台:0 口(不足一口,不補成 1);存檔後再換回微台:1 口(照原本的名目,不累積誤差、不放大 20 倍)", big === 0 && L.edits.a === 1, J({ big, back: L.edits.a })); }
  ok("分兩步存檔的第一步照舊最少 1 口(runtime 曝險檢查允許;送 0 口可能讓對帳器在兩步之間先平倉)", C.trCtConvStep(10, 200) === 1 && C.trCtConvStep(0, 200) === 0 && /const conv = trCtConvStep\(old \* TR_TXF_SPECS\[from\]\.cv/.test(src));
  ctx.TR = bag(); vm.runInContext("trCtPick('a', 'TXF')", ctx);
  ok("P0-1 待對上期間選回大台:下拉不畫(純文字)、選了也不動(edits 與合約都不變),存不出「1 微台」",
    vm.runInContext("trCtGate('a')", ctx) === false && J(ctx.TR.ct.edits) === "{}" && ctx.TR.edits.a === undefined && vm.runInContext("trCt('a')", ctx) === "TMF");
  ctx.TR = bag(); ctx.TR.sent = null; ctx.TR.save = null; ctx.TR.ct.sent = null; ctx.TR.st.report.config.contracts = { a: "TMF" }; ctx.TR.st.report.config.amounts.a = 20;
  ok("P0-1 對上之後:讀報告的合約,下拉照常可用", vm.runInContext("trCtStored('a')", ctx) === "TMF" && vm.runInContext("trCtGate('a')", ctx) === true);
  ok("P0-1 第二道:存檔時合約有變、雲端又在待對上 → 不送,講 ct.waitReport", /if \(ctAll && trWith\(S, trCtPend\)\) \{ S\.save = "failed"; S\.saveErr = t\("ct\.waitReport"\);/.test(src)); }
ok("P2-4 TXFR1 不認成口數列(同網頁 pfCtStored;runtime 沒覆寫時 TXFR1 也不是口數)", !/toUpperCase\(\)\.replace\(\/R1\$\/, ""\)/.test(cutF(src, "trCtStored")));
// P1-2:更新績效等待期間按取消,真的取消——等完不送 manage_backtest、也不送 manage_cancel(機器上還沒有 job)
const btCancelTest = (async () => {
  const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
    mgMembers: () => ["a"], mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null, mgArgs: () => ({ members: ["a"], allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 15, slow: 15, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunBacktest", "mgSendBacktest", "mgCancelBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
  let done = false;
  ctx.TR = { env: "cloud", mg: null, sig: {}, api: { tradeSend: async (cmd, a) => { sent.push(cmd); return cmd === "stats_refresh" ? { ok: true, result: { started: a.names, skipped: {} } } : { ok: true, result: {} }; },
    loadStrategy: async () => ({ perf: done ? { at: 1 } : { at: 1, refresh: { status: "running" } } }) } };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  vm.runInContext("mgRunBacktest()", ctx); await until(waiting(ctx, "bt")); vm.runInContext("mgCancelBacktest()", ctx); await wait(80); done = true; await wait(60);
  const G1 = ctx.TR.mg, sent1 = sent.slice();
  ok("P1-2 等更新績效時按取消:等完不送 manage_backtest、不送 manage_cancel;鈕放開(btSending false)", sent1.indexOf("manage_backtest") < 0 && sent1.indexOf("manage_cancel") < 0 && G1.btSending === false, J(sent1));
  sent.length = 0; done = false; ctx.TR.mg = null;
  vm.runInContext("mgRunBacktest()", ctx); await until(waiting(ctx, "bt")); done = true; await until(() => sent.indexOf("manage_backtest") >= 0);
  ok("P1-2 對照:沒按取消,更新完就照常送 manage_backtest", sent.indexOf("manage_backtest") >= 0, J(sent));
})();
// Wei 10-14(同網頁 951af7ac):跑前只更新 6 小時沒更新過(或拿不到時間)的成員;全部都新就不送、不等,直接跑
const freshTest = (async () => {
  const NOW = Math.floor(Date.now() / 1000), H = 3600;
  const runOnce = async (members, perfAt, ranAt) => {
    const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
      mgMembers: () => members, mgStrategies: () => Object.keys(ranAt).map((n) => ({ name: n, ran_at: ranAt[n] })), mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null,
      mgArgs: () => ({ members, allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
    vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 5, slow: 5, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunBacktest", "mgSendBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
    let loads = 0; const redone = new Set();
    ctx.TR = { env: "cloud", mg: null, sig: {}, api: { tradeSend: async (cmd, a) => { sent.push([cmd, a && a.names ? a.names.slice() : null]); if (cmd === "stats_refresh") a.names.forEach((n) => redone.add(n)); return cmd === "stats_refresh" ? { ok: true, result: { started: a.names, skipped: {} } } : { ok: true, result: {} }; },
      tradeStatus: async () => ({}), loadStrategy: async (n) => { loads++; return redone.has(n) ? { perf: { at: NOW } } : n in perfAt ? { perf: { at: perfAt[n] } } : {}; } } };
    vm.runInContext("mgRunBacktest()", ctx); await until(() => sent.some((x) => x[0] === "manage_backtest"));
    return sent;
  };
  const allFresh = await runOnce(["a", "b"], { a: NOW - H, b: NOW - 6 * H + 5 }, {});
  ok("全部都在 6 小時內:不送 stats_refresh、不等,直接送 manage_backtest", allFresh.length === 1 && allFresh[0][0] === "manage_backtest", J(allFresh));
  const some = await runOnce(["a", "b", "c"], { a: NOW - H, b: NOW - 7 * H, c: NOW - 6 * H - 5 }, { a: NOW - 9 * H });
  ok("一部分舊:只送超過 6 小時的那幾支(b、c);perf.at 優先於 ran_at(a 的 ran_at 雖舊,perf.at 是新的 → 不送)", some.length === 2 && some[0][0] === "stats_refresh" && J(some[0][1]) === J(["b", "c"]) && some[1][0] === "manage_backtest", J(some));
  const unknown = await runOnce(["a", "b", "c"], { a: NOW - H }, { b: NOW - 2 * H });
  ok("拿不到時間:perf.at 與 ran_at 都沒有的那支(c)要更新;只有 ran_at 而且新的(b)不送", unknown.length === 2 && J(unknown[0][1]) === J(["c"]) && unknown[1][0] === "manage_backtest", J(unknown));
})();
// 輪詢:每一輪當場抓新的 detail 再判斷——更新一完成,下一輪就放行(不多等一輪);前 1 分鐘每 3 秒、之後 15 秒
const pollTest = (async () => {
  const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
    mgMembers: () => ["a"], mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null, mgArgs: () => ({ members: ["a"], allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 40, slow: 2000, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunBacktest", "mgSendBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
  let refreshed = false, t0 = 0, tRun = 0;
  ctx.TR = { env: "cloud", mg: null, sig: {}, api: { tradeSend: async (cmd) => { sent.push(cmd); if (cmd === "stats_refresh") { t0 = Date.now(); setTimeout(() => { refreshed = true; }, 10); return { ok: true, result: { started: ["a"], skipped: {} } }; } tRun = Date.now(); return { ok: true, result: {} }; },
    tradeStatus: async () => ({}), loadStrategy: async () => ({ perf: refreshed ? { at: Math.floor(Date.now() / 1000) } : { at: 1, refresh: { status: "running" } } }) } };
  vm.runInContext("mgRunBacktest()", ctx); await until(() => tRun);
  ok("輪詢:更新 10ms 就完成 → 第一輪(40ms)抓完當場判斷就放行,不多等一輪;間隔前 1 分鐘 3 秒、之後 15 秒、上限 20 分鐘",
    sent.indexOf("manage_backtest") > 0 && tRun - t0 < 150 && /const MG_REFRESH_POLL_MS = \{ fast: 3000, slow: 15000, fastFor: 60000 \};/.test(psrc) && /const MG_REFRESH_MAX_MS = 20 \* 60000;/.test(psrc), J({ sent, dt: tRun - t0 }));
})();
// runtime 1.1.136 回條先到、「更新中」晚到;舊 runtime 先推後回條。兩種順序都要等到這一次真的結束才跑
const orderTest = (async () => {
  const go = async ({ base, timeline }) => {
    const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
      mgMembers: () => ["a"], mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null, mgArgs: () => ({ members: ["a"], allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
    vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 10, slow: 10, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunBacktest", "mgSendBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
    let t0 = 0, runAt = null;
    ctx.TR = { env: "cloud", mg: null, sig: {}, api: {
      tradeSend: async (cmd, a) => { sent.push(cmd); if (cmd === "stats_refresh") { t0 = Date.now(); return { ok: true, result: { started: a.names, skipped: {} } }; } runAt = Date.now() - t0; return { ok: true, result: {} }; },
      tradeStatus: async () => ({}), loadStrategy: async () => ({ perf: t0 ? timeline(Date.now() - t0) : base }) } };
    vm.runInContext("mgRunBacktest()", ctx); await until(() => runAt !== null);
    return { sent, runAt };
  };
  const OLD = 1700000000, RUN = { status: "running", at: OLD + 50 };
  // 1.1.136:前 60ms 機器還沒推(detail 跟送出前一樣)→ 60–100ms 更新中 → 之後 at 換新
  const late = await go({ base: { at: OLD }, timeline: (ms) => ms < 60 ? { at: OLD } : ms < 100 ? { at: OLD, refresh: RUN } : { at: OLD + 99 } });
  ok("回條先到、推送晚到:detail 還跟送出前一樣時繼續等,更新完(at 換新)才送 manage_backtest", late.runAt !== null && late.runAt >= 95, J(late));
  // 舊 runtime:回條時已經是更新中
  const early = await go({ base: { at: OLD }, timeline: (ms) => ms < 60 ? { at: OLD, refresh: RUN } : { at: OLD + 99 } });
  ok("先推後回條(舊 runtime):更新中 → at 換新就送,不多等", early.runAt !== null && early.runAt >= 55 && early.runAt < 120, J(early));
  // 上一次留下的 failed:沒回報前不算這一次的結果;這一次失敗(新的 refresh.at)才放行
  const prevFail = { status: "failed", at: OLD + 5, err: "DATA" };
  const failed = await go({ base: { at: OLD, refresh: prevFail }, timeline: (ms) => ms < 60 ? { at: OLD, refresh: prevFail } : { at: OLD, refresh: { status: "failed", at: OLD + 60, err: "DATA" } } });
  ok("送出前就掛著上一次的 failed:推送前不放行,這一次的 failed 回來才送", failed.runAt !== null && failed.runAt >= 55, J(failed));
  // 送出前 detail 沒有 perf(拿不到基準):照舊只看 running,不卡滿 20 分鐘
  const nobase = await go({ base: null, timeline: () => null });
  ok("送出前拿不到 perf.at:不等推送,照舊沒看到更新中就跑", nobase.runAt !== null && nobase.runAt < 60, J(nobase));
})();
// 稽核 web-mgrefresh P1-2:雲端輪詢走 loadStrategyLite(只拿 perf);讀不到(429／斷線)= 繼續等,不是結束;不在了(null)= 結束
const liteTest = (async () => {
  const go = async (lite) => {
    const sent = [], full = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
      mgMembers: () => ["a"], mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null, mgArgs: () => ({ members: ["a"], allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
    vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 10, slow: 10, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunBacktest", "mgSendBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
    let t0 = 0, runAt = null;
    ctx.TR = { env: "cloud", mg: null, sig: {}, api: {
      tradeSend: async (cmd, a) => { sent.push(cmd); if (cmd === "stats_refresh") { t0 = Date.now(); return { ok: true, result: { started: a.names, skipped: {} } }; } runAt = Date.now() - t0; return { ok: true, result: {} }; },
      tradeStatus: async () => ({}), loadStrategy: async (n) => { full.push(n); return null; },
      loadStrategyLite: async (n) => lite(t0 ? Date.now() - t0 : -1, n) } };
    vm.runInContext("mgRunBacktest()", ctx); await until(() => runAt !== null);
    return { sent, full, runAt };
  };
  const OLD = 1700000000;
  const unreach = await go((ms, n) => { if (ms < 0) return { name: n, perf: { at: OLD } }; if (ms < 80) throw new Error("UNREACH"); return { name: n, perf: { at: OLD + 99 } }; });
  ok("雲端輪詢讀不到(429)那段繼續等,讀到 at 換新才送 manage_backtest;基準與輪詢都走 lite,不抓整份", unreach.runAt !== null && unreach.runAt >= 75 && unreach.full.length === 0, J(unreach));
  const gone = await go((ms, n) => (ms < 0 ? { name: n, perf: { at: OLD } } : null));
  ok("讀得到但這支已經不在了(null):當結束,直接跑", gone.runAt !== null && gone.runAt < 60, J(gone));
})();
// 稽核 audit-prerun-refresh:BUSY 要等、skip 不等、ack 失敗直接跑、超過 50 支分批且每批的 started 都收齊、剛好 6 小時不更新
const refreshEdgeTest = (async () => {
  const NOWMS = Date.parse("2026-10-14T06:00:00Z"), NOWS = NOWMS / 1000;
  class FixedDate extends Date { static now() { return NOWMS; } }
  const go = async ({ members, perfAt, ack, running }) => {
    const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date: FixedDate, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
      mgMembers: () => members, mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null,
      mgArgs: () => ({ members, allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
    vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 5, slow: 5, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunBacktest", "mgSendBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
    const T0 = Date.now(); let runAt = null; const asked = new Set();
    ctx.TR = { env: "cloud", mg: null, sig: {}, api: {
      tradeSend: async (cmd, a) => { sent.push([cmd, a && a.names ? a.names.length : null]); if (cmd !== "stats_refresh") { runAt = Date.now() - T0; return { ok: true, result: {} }; } a.names.forEach((n) => asked.add(n)); return ack(a.names); },
      tradeStatus: async () => ({}),
      loadStrategy: async (n) => { const on = running(n, Date.now() - T0); return { perf: Object.assign({ at: asked.has(n) && !on ? perfAt(n) + 100 : perfAt(n) }, on ? { refresh: { status: "running" } } : {}) }; } } };
    vm.runInContext("mgRunBacktest()", ctx); await until(() => runAt !== null);
    return { sent, runAt };
  };
  const OLD = () => NOWS - 7 * 3600;
  // BUSY:機器說已經在跑,也要等它結束(拿掉 BUSY 那條 → 一開始就送 manage_backtest)
  const busy = await go({ members: ["a"], perfAt: OLD, ack: () => ({ ok: true, result: { started: [], skipped: { a: "BUSY" } } }), running: (n, ms) => ms < 60 });
  ok("BUSY:等那支結束(60ms 後)才送 manage_backtest", busy.runAt !== null && busy.runAt >= 55 && busy.sent.filter((x) => x[0] === "manage_backtest").length === 1, J(busy));
  // skip(非 BUSY):不等——就算 detail 一直說在跑也直接送(改成「等全部送出的成員」→ 永遠不送)
  const skip = await go({ members: ["a"], perfAt: OLD, ack: () => ({ ok: true, result: { started: [], skipped: { a: "NO_STATS" } } }), running: () => true });
  ok("skip(不是 BUSY):不等,照舊數字直接送 manage_backtest", skip.runAt !== null && skip.runAt < 40, J(skip));
  // ack 失敗(ok:false／null):不等,直接跑
  const fail = await go({ members: ["a"], perfAt: OLD, ack: () => ({ ok: false, error: "TIMEOUT" }), running: () => true });
  ok("ack 失敗:不等,直接送 manage_backtest", fail.runAt !== null && fail.runAt < 40, J(fail));
  // 120 支:分 50／50／20 三批;第一批裡的 m0 還在跑要等(只收最後一批的 started → 不等 m0、太早送);只送一次 manage_backtest
  const many = Array.from({ length: 120 }, (_, i) => "m" + i);
  const bat = await go({ members: many, perfAt: OLD, ack: (names) => ({ ok: true, result: { started: names, skipped: {} } }), running: (n, ms) => n === "m0" && ms < 60 });
  ok("120 支分三批(50／50／20),三批的 started 都收齊:第一批的 m0 跑完才送,manage_backtest 只送一次",
    J(bat.sent.filter((x) => x[0] === "stats_refresh").map((x) => x[1])) === J([50, 50, 20]) && bat.runAt !== null && bat.runAt >= 55 && bat.sent.filter((x) => x[0] === "manage_backtest").length === 1, J({ runAt: bat.runAt, n: bat.sent.length }));
  // 剛好 6 小時不更新(`>=` → 會送 stats_refresh);6 小時又 1 秒要更新
  const edge = await go({ members: ["a"], perfAt: () => NOWS - 6 * 3600, ack: (names) => ({ ok: true, result: { started: names, skipped: {} } }), running: () => false });
  const over = await go({ members: ["a"], perfAt: () => NOWS - 6 * 3600 - 1, ack: (names) => ({ ok: true, result: { started: names, skipped: {} } }), running: () => false });
  ok("剛好 6 小時:不送 stats_refresh、直接跑;6 小時又 1 秒:要更新", edge.sent.length === 1 && edge.sent[0][0] === "manage_backtest" && over.sent[0][0] === "stats_refresh", J([edge.sent, over.sent]));
})();
// 網頁 042538da 抓到的兩種:取消後馬上重按,舊的那一輪不能也送;已送出、ack 還沒回時按取消要送 manage_cancel
const cancelGenTest = (async () => {
  const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
    mgMembers: () => ["a"], mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null, mgArgs: () => ({ members: ["a"], allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 10, slow: 10, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunBacktest", "mgSendBacktest", "mgCancelBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  let done = false, ackDelay = 0, runs = 0;
  ctx.TR = { env: "cloud", mg: null, sig: {}, api: {
    tradeSend: async (cmd, a) => { sent.push(cmd); if (cmd === "stats_refresh") { runs++; return { ok: true, result: { started: a.names, skipped: {} } }; } if (cmd === "manage_backtest" && ackDelay) await wait(ackDelay); return { ok: true, result: {} }; },
    tradeStatus: async () => ({}), loadStrategy: async () => ({ perf: done ? { at: 1 + runs } : { at: 1, refresh: { status: "running" } } }) } };
  // 1. 等更新中按取消、馬上重按:更新結束後只送一次 manage_backtest(新的那一輪),舊的那一輪不送;取消不送 manage_cancel
  vm.runInContext("mgRunBacktest()", ctx); await until(waiting(ctx, "bt")); vm.runInContext("mgCancelBacktest()", ctx); vm.runInContext("mgRunBacktest()", ctx); await until(waiting(ctx, "bt")); done = true; await until(() => sent.indexOf("manage_backtest") >= 0); await wait(40);
  ok("取消等待中的那一次後馬上重按:更新完只送一次 manage_backtest(舊那一輪換了號碼不送),也不送 manage_cancel",
    sent.filter((c) => c === "manage_backtest").length === 1 && sent.indexOf("manage_cancel") < 0, J(sent));
  // 2. 已經送出 manage_backtest、ack 還沒回時按取消:是真的有 job → 送 manage_cancel
  sent.length = 0; ctx.TR.mg = null; done = true; ackDelay = 80;
  vm.runInContext("mgRunBacktest()", ctx); await until(() => sent.indexOf("manage_backtest") >= 0);
  const inFlight = sent.indexOf("manage_backtest") >= 0;
  vm.runInContext("mgCancelBacktest()", ctx); await until(() => sent.indexOf("manage_cancel") >= 0);
  ok("回測已送出、ack 還沒回時按取消:送 manage_cancel(不是當成還在等更新而作廢)", inFlight && sent.indexOf("manage_cancel") >= 0, J(sent));
})();
// Wei 10-14:等更新績效時鈕下方一行「等「X」更新績效…」+「先用目前數字跑」——按了停止等待、立刻送一次;正在跑的更新不取消
const runNowTest = (async () => {
  const mk = () => { const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature(n) { sent.push("feature:" + n); }, mgPaint() {}, trPollSoon() {}, mgProposal: () => null,
      mgMembers: () => ["a", "b", "c"], mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null, mgArgs: () => ({ members: ["a", "b", "c"], allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
    vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 2000, slow: 2000, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunNow", "mgOptSig", "mgOptReportDue", "mgOptDrop", "mgOptWaiting", "mgOptErrNow", "mpsProp", "mgRunOptimize", "mgSendOptimize", "mgRunBacktest", "mgSendBacktest", "mgCancelBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
    ctx.TR = { env: "cloud", mg: null, sig: {}, api: { tradeSend: async (cmd, a) => { sent.push(cmd); return cmd === "stats_refresh" ? { ok: true, result: { started: a.names, skipped: {} } } : { ok: true, result: {} }; },
      tradeStatus: async () => ({}), loadStrategy: async () => ({ perf: { at: 1, refresh: { status: "running" } } }) } };
    return { sent, ctx }; };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  { const { sent, ctx } = mk(); vm.runInContext("mgRunOptimize('auto')", ctx); await until(() => sent.indexOf("manage_optimize") >= 0); await wait(40);
    const G = vm.runInContext("TR.mg", ctx);
    ok("自動重算不等更新績效(spec mg-opt-refresh-first-2026-12-05 §2):不送 stats_refresh、沒有等待那一行,直接送一次 manage_optimize;ack 成功開始等權重(optDoneAt),自動重算不存方法",
      sent.indexOf("stats_refresh") < 0 && sent.filter((c) => c === "manage_optimize").length === 1 && G.wait.opt === null && G.optBusy === false && G.optDoneAt > 0 && G.optTried === J({ members: ["a", "b", "c"], allocator: null, params: {} }) && G.optSet !== true, J(sent));
    ok("埋點 mg_opt_run:自動重算不送(0156 稽核 T-1:不然被自動重算灌大,跟舊版比不了)", sent.indexOf("feature:mg_opt_run") < 0, J(sent));
    vm.runInContext("mgRunOptimize('retry')", ctx); await until(() => sent.filter((c) => c === "manage_optimize").length === 2); await wait(40);
    ok("埋點 mg_opt_run:〔重試〕與手動入口照送一次", sent.filter((c) => c === "feature:mg_opt_run").length === 1, J(sent));
    ok("〔重試〕也不等更新績效:不送 stats_refresh、沒有等待那一行", sent.indexOf("stats_refresh") < 0 && G.wait.opt === null, J(sent)); }
  // spec mg-opt-refresh-first-2026-12-05:手動〔重算權重〕／「改跑 N 天」先更新績效再算
  { const { sent, ctx } = mk(); vm.runInContext("mgRunOptimize()", ctx); await until(waiting(ctx, "opt")); await wait(40);
    const G = vm.runInContext("TR.mg", ctx);
    ok("手動重算:先送 stats_refresh、出現等待那一行(G.wait.opt),更新完之前不送 manage_optimize;等待中鈕停用(optBusy)",
      sent.indexOf("stats_refresh") >= 0 && sent.indexOf("manage_optimize") < 0 && G.wait.opt.left.length === 3 && G.optBusy === true && G.refreshing.opt === true, J(sent));
    const P = { weights: { a: 0.5 } }; ctx.mgProposal = () => P;
    ok("等更新績效時還沒在算:mpsProp 照給目前這一組的權重(表與預覽不換骨架);計算中鈕停用照舊(mgOptWaiting)(設計審查 mg-opt-wait-row §2)",
      vm.runInContext("mpsProp()", ctx) === P && vm.runInContext("mgOptWaiting()", ctx) === true && G.optWaiting === true);
    ctx.mgProposal = () => null;
    vm.runInContext("mgRunNow('opt')", ctx); await until(() => sent.indexOf("manage_optimize") >= 0); await wait(40);
    ok("手動重算等待中按「先用目前數字跑」:馬上送一次 manage_optimize,那一行收掉、埋點 mg_opt_run 一次",
      sent.filter((c) => c === "manage_optimize").length === 1 && G.wait.opt === null && G.refreshing.opt === false && G.optBusy === false && sent.filter((c) => c === "feature:mg_opt_run").length === 1, J(sent));
    ok("送出前清掉 optWaiting:算完〔套用金額〕不會一直停用", G.optWaiting === false); }
  { const { sent, ctx } = mk(); vm.runInContext("mgRunOptimize()", ctx); await until(waiting(ctx, "opt"));
    ctx.mgArgs = () => ({ members: ["a", "b"], allocator: null, params: {} });
    vm.runInContext("mgRunNow('opt')", ctx); await wait(60);
    const G = vm.runInContext("TR.mg", ctx);
    ok("手動重算等待中換了成員:舊那一組作廢、不送 manage_optimize,鈕放開(之後照新那一組自動重算)",
      sent.indexOf("manage_optimize") < 0 && G.optBusy === false && G.wait.opt === null && G.refreshing.opt === false, J(sent)); }
  // 稽核 P3-N1:手動那條先立 optWaiting 再畫(按下去那一刻照畫權重、不閃骨架);auto／retry 不立
  { const seen = {}; for (const via of [undefined, "auto", "retry"]) { const { ctx } = mk(); ctx.mgPaint = () => { if (!(String(via) in seen)) seen[String(via)] = !!ctx.TR.mg.optWaiting; };
      vm.runInContext("mgRunOptimize(" + (via ? J(via) : "") + ")", ctx); await wait(30); }
    ok("手動重算按下去第一次重畫時 optWaiting 已是 true;auto／retry 不立", seen.undefined === true && seen.auto === false && seen.retry === false, J(seen)); }
  // 稽核 P3-B2:作廢的那一輪卡在 stats_refresh 的 ack,新那一輪已經在等——舊那一輪回來不能蓋掉／清掉新那一輪的等待行
  { const { sent, ctx } = mk(); let hold = null; const send0 = ctx.TR.api.tradeSend;
    ctx.TR.api.tradeSend = (cmd, a) => (cmd === "stats_refresh" && !hold ? (sent.push(cmd), new Promise((r) => { hold = () => r({ ok: true, result: { started: a.names, skipped: {} } }); })) : send0(cmd, a));
    vm.runInContext("mgRunOptimize()", ctx); await until(() => hold);
    ctx.mgArgs = () => ({ members: ["a", "b"], allocator: null, params: {} }); vm.runInContext("mgOptDrop(TR, TR.mg); mgRunOptimize()", ctx); await until(waiting(ctx, "opt"));
    const G = vm.runInContext("TR.mg", ctx), W2 = G.wait.opt; hold(); await wait(60);
    ok("作廢的那一輪晚回來:新那一輪的等待行與 refreshing.opt 原封不動,還沒送 manage_optimize", G.wait.opt === W2 && G.refreshing.opt === true && sent.indexOf("manage_optimize") < 0, J(sent));
    vm.runInContext("mgRunNow('opt')", ctx); await until(() => sent.indexOf("manage_optimize") >= 0); await wait(40);
    ok("…新那一輪按「先用目前數字跑」只送一次", sent.filter((c) => c === "manage_optimize").length === 1, J(sent)); }
  // 稽核 P2-T1:作廢的那一輪晚到時,不能把新那一趟(auto 還在途)的計算中放開——拿掉 run 裡的 gen 檢查、或作廢不換號都要紅
  { const { sent, ctx } = mk(); let hang = null; const send0 = ctx.TR.api.tradeSend;
    ctx.TR.api.tradeSend = (cmd, a) => (cmd === "manage_optimize" ? (sent.push(cmd), new Promise((r) => { hang = r; })) : send0(cmd, a));
    vm.runInContext("mgRunOptimize()", ctx); await until(waiting(ctx, "opt")); const old = vm.runInContext("TR.mg.wait.opt", ctx);
    ctx.mgArgs = () => ({ members: ["a", "b"], allocator: null, params: {} });
    vm.runInContext("mgOptDrop(TR, TR.mg); mgRunOptimize('auto')", ctx);   // 同 mgPaint:作廢舊那組、照新那組自動重算(在途掛住)
    await until(() => sent.indexOf("manage_optimize") >= 0); old.now = true; if (old.wake) old.wake(); await wait(60);
    const G = vm.runInContext("TR.mg", ctx); vm.runInContext("mgRunOptimize()", ctx); await wait(20);
    ok("作廢的那一輪晚到:新那一趟還在途時 optBusy 仍是 true,〔重算權重〕再按也不送第二趟",
      G.optBusy === true && sent.filter((c) => c === "manage_optimize").length === 1 && sent.filter((c) => c === "stats_refresh").length === 1, J(sent));
    if (hang) hang({ ok: true, result: {} }); }
  // 稽核 P3-B1:問更新時間的途中就作廢 → 不送 stats_refresh(同網頁)
  { const { sent, ctx } = mk(); const held = [], load0 = ctx.TR.api.loadStrategy;
    ctx.TR.api.loadStrategy = () => new Promise((r) => { held.push(() => r(load0())); });
    vm.runInContext("mgRunOptimize()", ctx); await until(() => held.length === 3); ctx.mgArgs = () => ({ members: ["a", "b"], allocator: null, params: {} }); vm.runInContext("mgOptDrop(TR, TR.mg)", ctx);
    ctx.TR.api.loadStrategy = load0; held.forEach((f) => f()); await wait(60);
    ok("問更新時間時就作廢:不送 stats_refresh、不送 manage_optimize、不留等待那一行", sent.indexOf("stats_refresh") < 0 && sent.indexOf("manage_optimize") < 0 && vm.runInContext("TR.mg.wait.opt", ctx) === null, J(sent)); }
  { const { sent, ctx } = mk(); ctx.TR.api.loadStrategy = async () => ({ perf: { at: Math.floor(Date.now() / 1000) - 60 } });
    vm.runInContext("mgRunOptimize()", ctx); await until(() => sent.indexOf("manage_optimize") >= 0); await wait(40);
    ok("手動重算:成員都在 6 小時內 → 不送 stats_refresh、不等,直接算", sent.indexOf("stats_refresh") < 0 && sent.filter((c) => c === "manage_optimize").length === 1 && vm.runInContext("TR.mg.wait.opt", ctx) === null, J(sent)); }
  { const { sent, ctx } = mk(); vm.runInContext("mgRunBacktest()", ctx); await until(waiting(ctx, "bt")); vm.runInContext("mgRunNow('bt')", ctx); await until(() => sent.indexOf("manage_backtest") >= 0); await wait(40);
    ok("跑回測等更新時「先用目前數字跑」→ 馬上送一次 manage_backtest(世代號照舊)", sent.filter((c) => c === "manage_backtest").length === 1, J(sent)); }
  { const { sent, ctx } = mk(); vm.runInContext("mgRunBacktest()", ctx); await until(waiting(ctx, "bt")); vm.runInContext("mgCancelBacktest()", ctx); const gone = vm.runInContext("TR.mg.wait.bt", ctx);
    vm.runInContext("mgRunNow('bt')", ctx); await wait(40);
    ok("等更新時按「取消」照舊:那一行當場收掉;之後再按舊的「先用目前數字跑」也不送;不送 manage_backtest、不送 manage_cancel", gone === null && vm.runInContext("TR.mg.wait.bt", ctx) === null
      && sent.indexOf("manage_backtest") < 0 && sent.indexOf("manage_cancel") < 0 && sent.indexOf("feature:mg_run_now") < 0, J(sent)); }
  ok("重畫時先作廢(等更新績效時換了這一組),再忘掉舊那組、照新那組自動重算(稽核 P3-T2)",
    /if \(G\.optWaiting && G\.optTried !== mgOptSig\(\)\) mgOptDrop\(S, G\);[^\n]*\n  mgOptForget\(G\);\n  if \(mgOptAuto\(S\)\) return;/.test(cutF(psrc, "mgPaint")));
  ok("回測區標題列下那一行:只在 G.wait.bt 有在等的成員時畫;一支 mg.waitOne、多支 mg.waitMany(第一支 + 總數);文字鈕 mg.runNow",
    /const W = G\.wait\.bt;\n  if \(W && W\.left\.length\) \{/.test(cutF(psrc, "mgBuildPage")) && /n === 1 \? t\("mg\.waitOne", \{ name: trDisplay\(W\.left\[0\]\) \}\) : t\("mg\.waitMany", \{ name: trDisplay\(W\.left\[0\]\), n, more: n - 1 \}\)/.test(psrc)
    && /G\.refreshing\.opt, G\.wait\.opt && G\.wait\.opt\.left, G\.refreshing\.bt, G\.wait\.bt && G\.wait\.bt\.left,/.test(psrc));
})();
// 稽核第三輪:取消後馬上重按——舊那一輪結束時不能把新那一輪的轉圈旗標(G.refreshing.bt)清掉
const refreshFlagTest = (async () => {
  const sent = [], ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, Promise, setTimeout, isFinite, t: (k) => k, trackFeature() {}, mgPaint() {}, trPollSoon() {},
    mgMembers: () => ["a"], mgStrategies: () => [], mgJobAny: () => null, mgRunning: () => false, mgBlocked: () => false, mgBtBlockReason: () => null, mgArgs: () => ({ members: ["a"], allocator: null, params: {} }), trWith: (S, f) => f(), trRejectText: (x) => x, mgShortFromError: () => false, mgErrLine: (x) => x });
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\nfunction mgOptBlockReason() { return null; }\nMG_REFRESH_POLL_MS = { fast: 10, slow: 10, fastFor: 60000 };\n" + ["mgBag", "mgPrefsLoad", "mgSizingCloudLoad", "mgOptPin", "mgPerfAt", "mgRefreshThen", "mgRunNow", "mgRunBacktest", "mgSendBacktest", "mgCancelBacktest"].map((n) => (/^async /.test(psrc.slice(psrc.indexOf("function " + n + "(") - 6, psrc.indexOf("function " + n + "("))) ? "async " : "") + cutF(psrc, n)).join("\n"), ctx);
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  ctx.TR = { env: "cloud", mg: null, sig: {}, api: { tradeSend: async (cmd, a) => { sent.push(cmd); return cmd === "stats_refresh" ? { ok: true, result: { started: a.names, skipped: {} } } : { ok: true, result: {} }; },
    tradeStatus: async () => ({}), loadStrategy: async () => { if (slow) { stuck++; await wait(80); left++; } return { perf: { at: 1, refresh: { status: "running" } } }; } } };
  // 讓舊那一輪卡在「抓 detail」(80ms):取消、重按之後,新那一輪先把旗標立起來,舊那一輪才結束——結束時不能清掉新那一輪的
  let slow = false, stuck = 0, left = 0;
  vm.runInContext("mgRunBacktest()", ctx); await until(waiting(ctx, "bt")); slow = true; await until(() => stuck);
  vm.runInContext("mgCancelBacktest()", ctx); slow = false; vm.runInContext("mgRunBacktest()", ctx); await until(() => left === stuck && waiting(ctx, "bt")()); await wait(40);
  const G = ctx.TR.mg;
  ok("取消後馬上重按:舊那一輪結束後,新那一輪仍在等——G.refreshing.bt 還是 true、G.wait.bt 是新那一輪的、沒送 manage_backtest",
    G.refreshing.bt === true && !!G.wait.bt && G.wait.bt.left.length === 1 && sent.indexOf("manage_backtest") < 0, J({ refreshing: G.refreshing, sent }));
  vm.runInContext("mgRunNow('bt')", ctx); await until(() => sent.indexOf("manage_backtest") >= 0); await wait(10);
  ok("…新那一輪按「先用目前數字跑」才送一次 manage_backtest,轉圈旗標才收", sent.filter((c) => c === "manage_backtest").length === 1 && G.refreshing.bt === false, J(sent));
})();
// 對齊網頁:優化權重換成台指期不到一口 → 列上「0 口（不足一口）」、表底講少投多少;等待那一行加「重算權重：」「回測：」;剛選進還沒回報的不猜「合約」
ok("優化表:台指期取整成 0 口而有錢 → mg.lotsUnder、累計少投 → 表底 mg.lotsUnderFoot(換成投入資金幣別;換不了寫 TWD)",
  /else if \(r\.spec && nx === 0 && r\.moneyTwd > 0\) \{ cell\.textContent = t\("mg\.lotsUnder"\); underTwd \+= r\.moneyTwd; \}/.test(psrc) && /t\("mg\.lotsUnderFoot", \{ amt \}\)/.test(psrc)
  && fs.readFileSync(path.join(R, "strings.js"), "utf8").includes('"mg.lotsUnder": "0 口（不足一口）"'));
ok("優化表不再講台指期進位超配(0.1.44 拿掉):程式、門檻常數、字串、.po 都不留;少投那句照舊",
  !/[lL]otsOver|LOTS_OVER/.test(psrc) && !/lotsOverFoot/.test(fs.readFileSync(path.join(R, "strings.js"), "utf8") + fs.readFileSync(path.join(R, "..", "i18n", "zh.po"), "utf8") + fs.readFileSync(path.join(R, "..", "i18n", "en.po"), "utf8"))
  && /t\("mg\.lotsUnderFoot", \{ amt \}\)/.test(psrc));
ok("等待那一行:回測寫「回測：」在回測區標題列下;手動重算寫「重算權重：」在工具列裡、文字鈕叫 mgRunNow(\"opt\")(spec mg-opt-refresh-first-2026-12-05 §3)", /t\("mg\.waitPrefixBt"\) \+ \(n === 1/.test(cutF(psrc, "mgBuildPage")) && /const W = G\.wait\.opt;\n  if \(W && W\.left\.length\) \{/.test(cutF(psrc, "mgToolbar")) && /t\("mg\.waitPrefixOpt"\) \+ \(n === 1/.test(cutF(psrc, "mgToolbar")) && /mgRunNow\("opt"\)/.test(cutF(psrc, "mgToolbar"))
  && fs.readFileSync(path.join(R, "strings.js"), "utf8").includes('"mg.waitPrefixOpt": "重算權重："') && fs.readFileSync(path.join(R, "strings.js"), "utf8").includes('"mg.waitPrefixOpt": "Recalculate weights: "'));
ok("投資組合還沒算出成分(沒有權重):金額表部位寫「—」(tooltip tr.sigNotYet),不是空手", /const cNotYet = isC && !tc && !noSig;/.test(src) && /trPaintPosCell\(tgt, a, pos, tc, \{ noSig, notYet: notYet \|\| cNotYet, txf, sentOn, clamped: paperShort \? "paper" : \(tc && tc\.clamped\) \|\| null, unread: trPoUnread\(TR, trReport\(\)\) \}\);/.test(src));
ok("剛選進、還沒回報、清單沒寫市場:金額表與部位表都不先標「合約」", /if \(isC \|\| market\) \{ if \(!isC && \(usNo \|\| ntb\)\) noAutoTag\(\); else first\.appendChild\(trEl\("span", "mkt-tag"/.test(src) && /if \(!guess\) c\.appendChild\(trEl\("span", "mkt-tag"/.test(src));
// runtime NEEDS_ROUTING 閘門改成任何沒路由的成員都擋(金額 0 也算):只有金額 0 的成員沒路由也落 Z
{ const ctx = vm.createContext({ TR: { list: [] } }); const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此"));
  vm.runInContext(pure.replace(/^const /gm, "var "), ctx);
  const V2 = { paper: { credentials: true, pair: true, order: true, account: true } };
  const z = (amounts, ex, halt) => vm.runInContext("trNoAmounts(" + J({ venues: V2, can_wait_start: true, halt: halt || { halted: true, reason: "exchange unbound (paper)", source: "web" }, config: { amounts, exchanges: ex }, states: {} }) + ")", ctx);
  // 有能沿用的金額(trReroute)時不落 Z:啟動框那一次存檔把沒路由的成員(金額 0 也算)一起路由好
  ok("有交易所綁著、成員沒路由:有能沿用的金額 → 不是 Z(先存再啟動);金額都是 0 → 落 Z;都路由好了 → 照金額判",
    z({ a: 100, b: 0 }, { a: "paper", b: "" }) === false && z({ a: 0, b: 0 }, { a: "paper", b: "" }) === true && z({ a: 100, b: 0 }, { a: "paper", b: "paper" }) === false
    && z({ a: 0, b: 0 }, { a: "paper", b: "paper" }) === true
    // Wei 12-14 裁示 7:不是解除連接造成的缺路由(換交易所、模擬被擠掉)不沿用金額 → 照舊 Z,頁首〔到策略組合設定〕
    && z({ a: 100, b: 0 }, { a: "paper", b: "" }, { halted: true, reason: "venue rebind (paper evicted)", source: "web" }) === true); }
// 網頁 8fb666c2:回測等更新績效、還沒送出時卡片寫「等更新績效…」,不畫進度條;最大回撤不支援時方法鈕真的停用、原因常駐
ok("回測卡:btWaiting 時只寫 mg.btWaitPerf + 取消(不畫進度條、不寫回測進行中);主機給不出的口徑是灰的(aria-disabled)、點了原因寫進鈕下(spec §8-3)",
  /if \(G\.btWaiting\) \{[\s\S]{0,400}t\("mg\.btWaitPerf"\)[\s\S]{0,400}return frag;\n    \}/.test(psrc) && /if \(prop && !mgSzMethodOk\(b\.dataset\.m\)\) b\.setAttribute\("aria-disabled", "true"\)/.test(cutF(psrc, "mgSzRecalc"))
  && /if \(mpsProp\(\) && !mgSzMethodOk\(m\)\) \{ G\.segWhy = m === "vol" \? mpsNoVolKey\(\) : mpsNoSeriesKey\(\); mgSzRecalc\(\); return; \}/.test(cutF(psrc, "mgBuildPage")));
// 設計最終稽核三條小建議:登入失效卡不重講三次;最大回撤停用的原因點名最大回撤;投入資金空著時表上方先講要去哪裡填
{ const app = fs.readFileSync(path.join(R, "app.js"), "utf8"), S = fs.readFileSync(path.join(R, "strings.js"), "utf8");
  ok("登入失效那張卡:帳號列寫「登入已失效」一次;卡片標題「請重新登入」、不再加說明句", /revoked:  \{ h: "pv\.h\.revoked", lead: "", acts:/.test(app) && S.includes('"pv.h.revoked": "請重新登入"') && S.includes('"acct.revoked": "登入已失效"'));
  ok("最大回撤不能選:原因點名最大回撤(雲端主機版本較舊／更新前算的／共同資料不到 90 天)", /"port_returns" in p \? "sz\.shortMdd" : mpsNoReturnsKey\(\)/.test(psrc) && /mpsNoSeriesKey\(\)/.test(cutF(psrc, "mgBuildPage")) && S.includes('"sz.oldMdd": "雲端主機較舊，不能用最大回撤，更新雲端主機"') && S.includes('"sz.staleMdd": "重算權重才能用最大回撤"') && S.includes('"sz.staleMdd": "Recalculate weights to use Drawdown"') && S.includes('"sz.shortMdd": "共同資料不到 90 天，不能用最大回撤"'));
{ const ctx = vm.createContext({}); vm.runInContext(["mpsCvKey", "mpsCvBefore", "mpsNoReturnsKey"].map((n) => cutF(psrc, n)).join("\n") + "\nvar MPS_RETURNS_CV = " + J(/const MPS_RETURNS_CV = "([^"]+)"/.exec(psrc)[1]) + "; var TR = null;", ctx);
  const K = (env, cv) => { ctx.TR = { env, st: { cloud: cv === undefined ? undefined : { config_version: cv } } }; return vm.runInContext("mpsNoReturnsKey()", ctx); };
  ok("提案沒 port_returns 的原因分兩句:雲端 workspace 早於 2026-10-13-l(或讀不到版號)= 主機舊要先更新;已夠新 = 更新前算的、重跑就好;本機一律後者",
    K("cloud", "2026-10-13-k") === "sz.oldMdd" && K("cloud", "2026-10-12-z") === "sz.oldMdd" && K("cloud", null) === "sz.oldMdd" && K("cloud", undefined) === "sz.oldMdd"
    && K("cloud", "2026-10-13-l") === "sz.staleMdd" && K("cloud", "2026-10-13-aa") === "sz.staleMdd" && K("cloud", "2026-10-15-d") === "sz.staleMdd"
    && K("local", "2026-10-01") === "sz.staleMdd" && K("local", undefined) === "sz.staleMdd"
    && /"sz\.staleMdd": "重算權重才能用最大回撤/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "zh.po"), "utf8").replace(/msgid "sz\.staleMdd"\nmsgstr /, '"sz.staleMdd": ')), K("cloud", "2026-10-13-k")); }

  ok("部位大小還沒填:原因只有〔套用金額〕旁一句,表上不再講一次;字已定稿;工具列那句與部位大小框的樣式拿掉",
    !/mg-need-fund/.test(cutF(psrc, "mgSuggestTable")) && !/mg\.noFx/.test(psrc)
    && S.includes('"mg.needFund": "先填投入資金"') && !/"mg\.applyWhySize"|"mg\.noFx"/.test(S) && S.includes('"mg.applyWhyFx": "缺匯率，金額換算不出來"') && !/"mg\.applyWhy(Fx|Login|FxOld)": "[^"]*(台指期|TAIEX|台幣|TWD)/.test(S) && !/mg-unitw|mg-need-fund|mg-size-pv|mg-size-btn/.test(fs.readFileSync(path.join(R, "trade.css"), "utf8") + psrc) && /"mg\.prefsReset": "Start Over"/.test(S)); }
// Wei 回報:沒有可選的策略時霧上的 CTA 是「Ask the agent」→ 兩種霧都是「選擇策略」、開同一個選擇框;框裡一支都沒有時出路寫在框內(tr.pick.empty,同網頁 pfPickEmpty)
{ const El = class { constructor(tag, cls, text) { this.tag = tag; this.className = cls || ""; this.textContent = text || ""; this.kids = []; this.dataset = {}; this.on = {}; }
    setAttribute() {} appendChild(c) { this.kids.push(c); return c; } append(...c) { this.kids.push(...c); } addEventListener(e, f) { this.on[e] = f; } };
  const fx = { opened: [], asked: [] }, fctx = vm.createContext({ TR: { env: "local" }, t: (k) => k, trEl: (tag, cls, text) => new El(tag, cls, text), trPickOff: () => false,
    psOpen: (b) => fx.opened.push(b), cxModalOpen: () => {}, poAskAgent: (x) => fx.asked.push(x), poFogCfg: () => new El("div"), poFogOver: () => new El("div") });
  vm.runInContext(cutF(psrc, "poFog"), fctx);
  const fog = vm.runInContext("poFog('pick')", fctx), card = fog.kids[1], btn = card.kids[1];
  btn.on.click();
  ok("霧:CTA 是「選擇策略」(tr.pick),按下開選擇框、不丟聊天框;卡片字 po.fogPick", btn.textContent === "tr.pick" && card.kids[0].textContent === "po.fogPick" && fx.opened.length === 1 && !fx.asked.length, J([btn.textContent, fx]));
  // 0.1.44 推翻「兩種霧都是選擇策略」(spec desktop-ui-fixes §1):沒有回測完成的策略走 po-new,鈕開新增策略框;選擇框只當保險
  const call = src.match(/box\.appendChild\(poFog\((.*)\)\);\n  \} else \{\n    box\.appendChild\(trAmountTable/);
  ok("沒選策略:有回測完成的上 pick 霧,一支都沒有上 po-new 霧;沒有 none 那條、不叫 agent", !!call && call[1] === 'TR.list.some((x) => x.hasBacktest) ? "pick" : "po-new"' && !/kind === "none"|fog-ask/.test(psrc), call && call[1]);
  const S = fs.readFileSync(path.join(R, "strings.js"), "utf8");
  ok("po.fogNone / po.fogNoneBtn / po.fogNoneAsk 兩語都刪了;框內空狀態一句接〔策略庫〕",
    !/po\.fogNone/.test(S) && S.includes('"tr.pick.empty": "還沒有回測完成的策略。"') && S.includes('"tr.pick.empty": "No backtested strategies yet."')
    && /const p = trEl\("p", "ps-next", t\("tr\.pick\.empty"\) \+ " "\)/.test(src));
}
// 網頁 01b51a54(設計師必改):細節行未實現取整到元、帶正負號;啟動框合計包成 .plan-tot(≈ 前面補間距)
{ const det = /seg\(t\("po\.dUpnl", \{ v: money\(trFmt\(Math\.round\(x\.unrealized_pnl\) \|\| 0, true\)\) \}\)\)/.test(src) && /t\("po\.dUpnl", \{ v: trFmt\(Math\.round\(su\) \|\| 0, true\) \}\)/.test(src);
  const css = fs.readFileSync(path.join(R, "trade.css"), "utf8"), app = fs.readFileSync(path.join(R, "app.js"), "utf8");
  ok("細節行與表底的未實現取整到元、帶正負號;啟動框合計是 .plan-tot、≈ 的才在左邊補 --space-4(不是 ≈ 就不補,免得「合計」後面兩格寬),confirmBox 收得下節點",
    det && /trEl\("span", "plan-tot" \+ \(x\.approx \? " approx" : ""\), txt\)/.test(src) && /\.del-body \.plan-tot\.approx \{ margin-left: var\(--space-4\); \}/.test(css) && /if \(typeof x === "string"\) p\.textContent = x; else p\.appendChild\(x\);/.test(app)); }
// A 案字串逐字同網頁 6ae71405(web messages.po;網頁的 {t}/{p}/{u}/{m} 在這裡是 {total}/{v})
{ const S = fs.readFileSync(path.join(R, "strings.js"), "utf8"), has = (v) => S.includes(JSON.stringify(v));
  const want = ["{venue} 帳戶裡策略開的部位", "What your strategies hold in your {venue} account", "策略外", "Off-strategy", "這個部位不是 Blave 下單建立的，對帳不會動它。", "均價 {v}", "Entry {v}", "未實現 {v}", "Unrealized {v}", "保證金 {v}", "Margin {v}", "（{x}×）", " ({x}×)",
    "這輪不下單：", "Skipped this round: ", "到策略組合修改", "Edit in Portfolio", "照策略組合 {n} 支策略，合計 {total} 下單。", "Orders follow {n} strategies in Portfolio, total {total}.", "Orders follow {n} strategy in Portfolio, total {total}.",
    "照策略組合 {n} 支策略下單。", "Orders follow {n} strategies in Portfolio.", "Orders follow {n} strategy in Portfolio.", "另有手動 {n}", "Plus manual {n}", "（含手動）", " (incl. manual)",
    "還沒有策略設定金額，先到策略組合設定。", "No strategy has an amount yet. Set one under Portfolio.", "帳上", "Held"];
  const miss = want.filter((v) => !has(v));
  ok("A 案字串兩語逐字同網頁(帳上、策略外、細節三段、門檻前導、到策略組合修改、啟動那句、原因行縮短版)", !miss.length, J(miss)); }
// spec portfolio-optimize-lite §2/§4(同網頁 mgOptAuto):沒有〔跑優化〕、也沒有優化的霧;成員、方法或參數變了或主機上沒有這一組的權重就自己送,
// 同一組只送一次(在等或失敗了不重送,失敗靠「重試」);只送看得到的那一袋、雲端主機要活著;資料不足、沒選方法、0 檔不送;1 檔照算(§8-1、§8-2)
// 權重後來被別的計算換掉也不重送(同網頁 0156 web 稽核 M3:網頁＋電腦版或兩個視窗各選各的方法時會一輪一輪互相蓋掉);離開過這一組再回來才算新的一次(mgOptForget)
{ const st = { blocked: false, members: ["a", "b"], prop: null, block: null, short: null, args: "A" }, sent = [];
  const ctx = vm.createContext({ JSON, mgBlocked: () => st.blocked, mgMembers: () => st.members, mgProposal: () => st.prop, mgOptBlockReason: () => st.block, mgShort: () => st.short,
    mgArgs: () => st.args, mgRunOptimize: (via) => sent.push(via) });
  vm.runInContext(["mgBag", "mgOptSig", "mgOptErrNow", "mgOptWaiting", "mgOptForget", "mgOptAuto"].map((n) => cutF(psrc, n)).join("\n") + "\nvar TR = null; function mpsSizingClean() { return {}; } function mgPrefsLoad() {}", ctx);
  const S = () => ({ env: "local", view: "po", poTab: "opt", listLoaded: true, sig: {}, mg: { optBusy: false, optErr: null, optTried: null, optDoneAt: 0 } });
  const auto = (o, bag, g) => { const keep = Object.assign({}, st); Object.assign(st, o || {}); const B = Object.assign(S(), bag || {}); Object.assign(B.mg, g || {}); ctx.TR = B; ctx.B = B; const n = sent.length;
    try { return vm.runInContext("mgOptAuto(B)", ctx) && sent.length === n + 1 && sent[n] === "auto"; } finally { Object.assign(st, keep); } };
  ok("自動重算:沒權重就送(via auto);1 檔也送;有權重、0 檔、沒選方法／參數空、資料不足、機器落後、送出中不送",
    auto() === true && auto({ members: ["a"] }) === true && auto({ prop: {} }) === false && auto({ members: [] }) === false && auto({ block: "mg.needAlloc" }) === false
    && auto({ short: { n: 10, l: 60 } }) === false && auto({ blocked: true }) === false && auto({}, {}, { optBusy: true }) === false);
  ok("…只送看得到的那一袋:別的分頁、別的視角、清單沒到、雲端主機沒活著都不送",
    auto({}, { poTab: "cfg" }) === false && auto({}, { view: "tr" }) === false && auto({}, { listLoaded: false }) === false && auto({}, { env: "cloud", st: { alive: false } }) === false && auto({}, { env: "cloud", st: { alive: true } }) === true);
  ok("…同一組送過:還在等(ack 成功、權重還沒回來)或失敗了不重送;換了一組(名單／方法／參數)就送;舊的失敗句不留給新的一組",
    auto({}, {}, { optTried: J("A"), optDoneAt: 1 }) === false && auto({}, {}, { optTried: J("A"), optErr: "x" }) === false && auto({ args: "B" }, {}, { optTried: J("A"), optErr: "x" }) === true
    && auto({}, {}, { optTried: J("A"), optDoneAt: 0, optErr: null }) === false
    && (() => { ctx.TR = S(); ctx.TR.mg.optErr = "x"; ctx.TR.mg.optTried = J("A"); st.args = "B"; const r = vm.runInContext("mgOptErrNow()", ctx); st.args = "A"; return r === null; })());
  { const B = Object.assign(S(), {}), G = B.mg; G.optTried = J("A"); ctx.TR = B; ctx.B = B; const n = sent.length;
    const replaced = vm.runInContext("mgOptAuto(B)", ctx) === false && sent.length === n;
    st.args = "B"; vm.runInContext("mgOptForget(B.mg)", ctx); const left = G.optTried === null; st.args = "A";
    const back = vm.runInContext("mgOptAuto(B)", ctx) === true && sent[sent.length - 1] === "auto";
    G.optTried = J("A"); G.optBusy = true; st.args = "B"; vm.runInContext("mgOptForget(B.mg)", ctx); const keptBusy = G.optTried === J("A"); st.args = "A";
    ok("…權重被換掉(送過成功、主機上這一組沒權重了)不自動重送;離開這一組(不在途)就忘掉,回來再自動送一次;在途的那趟不忘", replaced && left && back && keptBusy, J([replaced, left, back, keptBusy])); }
  ok("沒有〔跑優化〕與優化的霧:工具列是策略、方法、〔重算權重〕那行與問號;〔跑回測〕在回測區標題列;mg.optRun／mg.fogOpt 兩語都拿掉",
    !/mg\.optRun|mg-fog-opt|kind === "opt"|function mgFogOn|function mgPrimary|tb-run/.test(psrc) && /poHelpGroup\(document\.createTextNode\(""\), "optimize", "po-help-opt"\)/.test(cutF(psrc, "mgToolbar"))
    && /trSec\(trEl\("span", "label", t\("mg\.secBt"\)\), bt\)/.test(cutF(psrc, "mgBuildPage"))
    && (() => { const raw = fs.readFileSync(path.join(R, "strings.js"), "utf8"); return !/"mg\.(optRun|optRunning|optTip|fogOpt|secAmounts)"/.test(raw); })()); }
// 稽核 P2-T3:手動重算等更新績效時表照畫目前權重,但〔套用金額〕一定停用、鈕下不寫原因(原因在等待那一行);等完照常可按
{ const E = () => ({ kids: [], title: "", colSpan: 0, disabled: false, appendChild(k) { this.kids.push(k); return k; }, append(...k) { this.kids.push(...k); } });
  const G = { optWaiting: false, sizing: { method: "vol" } }, whys = [];
  const ctx = vm.createContext({ JSON, Math, Date, Object, String, document: { createElement: E }, trEl: () => E(), trHead: () => E(), t: (k) => k, mgBag: () => G,
    mpsRows: () => ({ rows: [{ name: "a", w: 1, native: 100, money: 100, unit: "USDT" }], eff: 100, ccy: "USDT" }), trStored: () => ({ a: 50 }),
    TR_ZONE_LOTS: "lots", TR_ZONE_UNKNOWN: "?", trZoneOrder: (z) => [...new Set(z)], trVenueId: () => "x", trMultZone: () => null, trUnit: () => "USDT", trZoneUnit: () => "USDT",
    trStratName: () => E(), trDisplay: (n) => n, mgWeightPct: () => "100", trFmt: String, mpsFootTotal: () => null, mpsAmountsPayload: () => ({}),
    TR: { save: null, listLoaded: true, env: "local", st: {} }, trCfgUnread: () => false, trReport: () => ({}), mgSameAsAmounts: () => true,
    mgApplyWhy: () => "mg.applyWhySame", MG_WHY_FIX: {}, mgWhyFill: (w, txt) => whys.push(txt), mgWhyHost: () => ({}), trFxView: () => ({}), mpsConvAny: () => false, mgUnitReread: () => null });
  vm.runInContext(cutF(psrc, "mgSuggestTable") + "\n" + ["trAmtCol", "trPoAcctHere", "trPoVenue", "trPoUnit"].map((n) => cutF(src, n)).join("\n"), ctx);
  const run = (waiting) => { G.optWaiting = waiting; whys.length = 0; const ap = E(); vm.runInContext("mgSuggestTable", ctx)(E(), ap, E()); return { off: ap.disabled, why: whys.length }; };
  const on = run(false), wait = run(true);
  ok("等更新績效時〔套用金額〕停用、鈕下不寫原因;同一份資料不在等時可按(對照組)", on.off === false && wait.off === true && wait.why === 0, J({ on, wait })); }
// 〔重算權重〕常駐(Wei 11-20,同網頁 mgBuildToolbar):工具列右側一行「上次計算 月/日 時:分」＋文字鈕;按了照目前這一組手動送(不帶 auto,權重簽名沒變也送);
// 計算中、送不出去、雲端主機沒活著、清單沒到停用;主機上那份不是這一組不講時間;機器落後、0 檔、沒選方法不畫;不帶回大顆〔跑優化〕
{ const STR = fs.readFileSync(path.join(R, "strings.js"), "utf8"), box = {}; vm.runInNewContext(STR.replace(/^const /gm, "var ") + "\nthis.out = STRINGS;", box);
  const CAT = box.out, st = { prop: null, can: true, waiting: false }, sent = [], strat = { focused: 0 };
  const el = (tag, cls, text) => ({ tag, className: cls || "", textContent: text == null ? "" : text, kids: [], dataset: {}, attrs: {}, on: {}, disabled: false, id: "",
    appendChild(k) { this.kids.push(k); return k; }, setAttribute(a, v) { this.attrs[a] = v; }, addEventListener(n, f) { this.on[n] = f; } });
  const ctx = vm.createContext({ JSON, trEl: el, t: (k, a) => { const v = CAT.zh[k]; return a ? v.replace(/\{(\w+)\}/g, (_, n) => a[n]) : v; }, mgProposal: () => st.prop,
    mgWhyCan: (f) => f.go === "run" && st.can, mgOptWaiting: () => st.waiting, mgRunOptimize: (...a) => sent.push(a), TR: { env: "local", listLoaded: true, st: { alive: true } },
    $: () => ({ querySelector: (q) => (q === '[data-fk="mg-strat"]' ? { focus() { strat.focused++; } } : null) }) });
  vm.runInContext(["trMs", "trErrStamp"].map((n) => cutF(src, n)).join("\n") + "\n" + ["mgRerunCan", "mgRerunLine"].map((n) => cutF(psrc, n)).join("\n"), ctx);
  const line = (o, tr) => { const keep = Object.assign({}, st), kt = ctx.TR; Object.assign(st, o || {}); if (tr) ctx.TR = Object.assign({}, kt, tr); try { return vm.runInContext("mgRerunLine({})", ctx); } finally { Object.assign(st, keep); ctx.TR = kt; } };
  const at = new Date(2026, 0, 5, 16, 29).getTime() / 1000, on = line({ prop: { computed_at: at } }), btn = (l) => l.kids[l.kids.length - 1];
  const fresh = new Date(Date.now() - 60000), hm = String(fresh.getHours()).padStart(2, "0") + ":" + String(fresh.getMinutes()).padStart(2, "0"), today = line({ prop: { computed_at: fresh.getTime() / 1000 } });
  ok("重算權重:有這一組的權重 → 「上次計算 01/05 16:29」(trErrStamp:同一天只寫 HH:mm)在前、文字鈕在後(aria-describedby 指到時間);沒有這一組的權重只畫鈕",
    on.className === "mg-rerun" && on.kids.length === 2 && on.kids[0].textContent === "上次計算 01/05 16:29" && today.kids[0].textContent === "上次計算 " + hm && on.kids[0].id === "mg-last-run" && btn(on).textContent === "重算權重"
    && btn(on).className === "btn-quiet" && btn(on).attrs["aria-describedby"] === "mg-last-run" && !btn(on).disabled && ((l) => l.kids.length === 1 && !("aria-describedby" in btn(l).attrs))(line()), J(on.kids.map((k) => k.textContent)));
  { const st = (a, b) => vm.runInContext("trErrStamp(" + a.getTime() / 1000 + ", " + b.getTime() + ")", ctx);
    const y = st(new Date(2026, 10, 21, 21, 40), new Date(2026, 10, 22, 9, 0)), same = st(new Date(2026, 10, 22, 0, 5), new Date(2026, 10, 22, 23, 50));
    ok("QA 0159 #2 跨日看日曆日:昨晚 21:40 在今早 09:00 看寫「11/21 21:40」(不到 24 小時也帶日期);同一天只寫時間", y === "11/21 21:40" && same === "00:05", [y, same]); }
  const n0 = sent.length; btn(on).on.click();
  ok("重算權重:按了 = mgRunOptimize() 手動入口(不帶 auto／retry → 先更新績效再算,權重簽名沒變也照送;mgRunOptimize 本身不看簽名),焦點留在同一列的〔策略〕",
    sent.length === n0 + 1 && sent[n0].length === 0 && strat.focused === 1 && !/optTried|mgOptSig/.test(cutF(psrc, "mgRunOptimize").split("\n").slice(0, 3).join("\n")), J(sent));
  ok("重算權重:計算中、機器落後或送不出去(mgWhyCan run 含 mgBlocked)、清單沒到、雲端主機沒活著 → 停用;雲端活著照常",
    btn(line({ waiting: true })).disabled && btn(line({ can: false })).disabled && btn(line({}, { listLoaded: false })).disabled && btn(line({}, { env: "cloud", st: { alive: false } })).disabled && !btn(line({}, { env: "cloud", st: { alive: true } })).disabled);
  const tb = cutF(psrc, "mgToolbar"), css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  ok("重算權重:0 檔、沒選方法不畫(機器落後照畫、停用);跟說明問號同一組靠右(.mg-tb-end,換行一起走);停用條件進重畫簽名;CSS 只用 token;兩語字串在、同網頁 workspace_mg_last_calc;埋點照手動重算的 mg_opt_run",
    /const end = trEl\("div", "mg-tb-end"\);\n  if \(mgMembers\(\)\.length && G\.alloc\) end\.appendChild\(mgRerunLine\(G\)\);\n  const help = poHelpGroup[^\n]*\n  end\.appendChild\(help\); tb\.appendChild\(end\);/.test(tb) && /mgBlocked\(\)/.test(cutF(psrc, "mgWhyCan")) && /if \(via !== "auto"\) trackFeature\("mg_opt_run"\)/.test(cutF(psrc, "mgSendOptimize")) && /mgRerunCan\(G\)\]\);/.test(cutF(psrc, "mgPaint"))
    && /\.mg-tb-end \{ margin-left: auto; display: flex; align-items: center; gap: var\(--space-12\); \}/.test(css) && /\.mg-rerun \{ display: flex; align-items: baseline; gap: var\(--space-8\); font-size: 12px; color: var\(--ink-3\);/.test(css) && !/\.mg-toolbar > \.mg-(help|rerun)/.test(css)
    && CAT.zh["mg.lastRun"] === "上次計算 {t}" && CAT.en["mg.lastRun"] === "Last calculated {t}" && CAT.en["mg.why.rerun"] === "Recalculate weights" && !/"mg\.optRun"/.test(STR)); }
// 回測「送出中」何時結束(同網頁 check_mg_bt_sending):認 job 的 started_at＋pid,不拿主機的 finished_at 比這台電腦的時鐘。
// 主機快 300 秒＋畫面上有舊結果:舊 job 不能當成這次跑完;主機慢 60 秒＋短回測直接 done:當場結束,不卡 120 秒
{ const T = 1800000000000, S0 = T / 1000, env = { now: T, job: null };
  const ctx = vm.createContext({ JSON, Object, Date: { now: () => env.now }, mgManager: () => ({ backtest_job: env.job }) });
  vm.runInContext(pp.replace(/^const /gm, "var ") + "\n" + ["mgJobAny", "mgRunning", "mgBtSendingSync"].map((n) => cutF(psrc, n)).join("\n"), ctx);
  const run = (o) => { env.now = T; env.job = o.before || null;
    const G = { btSending: true, btSentAt: o.acked === false ? 0 : T, btBaseJob: vm.runInContext("mgJobKey(mgJobAny())", ctx), btWaiting: !!o.waiting };
    env.job = o.job || null; env.now = T + (o.later || 5000); ctx.G = G; vm.runInContext("mgBtSendingSync(G)", ctx); return G.btSending; };
  const OLD = { status: "done", pid: 41, started_at: S0 - 60, finished_at: S0 - 50 }, FAST_OLD = { status: "done", pid: 41, started_at: S0 + 240, finished_at: S0 + 250 };
  const job = (skew, status) => ({ status, pid: 77, started_at: S0 + 1 + skew, finished_at: status === "running" ? null : S0 + 3 + skew });
  ok("送出中:主機時鐘快＋舊結果 → 報表還是舊 job 時仍算送出中(跑中面板出現、鈕鎖住);這次的 running／done 一出現就結束",
    run({ before: FAST_OLD, job: FAST_OLD }) === true && run({ before: FAST_OLD, job: FAST_OLD, acked: false }) === true && run({ before: FAST_OLD, job: job(300, "running") }) === false && run({ before: FAST_OLD, job: job(300, "done") }) === false);
  ok("送出中:主機時鐘慢＋短回測直接收尾 → 當場結束(含 ack 還沒回、原本沒 job、失敗收尾)",
    run({ before: OLD, job: job(-60, "done") }) === false && run({ before: null, job: job(-60, "done"), acked: false }) === false && run({ before: OLD, job: job(-60, "error") }) === false);
  ok("送出中:同一秒起的新 job 靠 pid 分;舊 job 原樣回來、沒有 job、還在等更新績效 → 仍算送出中;沒 started_at/pid 的舊 runtime 照舊等 running;120 秒逾時(ack 後才起算)",
    run({ before: OLD, job: Object.assign({}, OLD, { pid: 42 }) }) === false && run({ before: OLD, job: Object.assign({}, OLD) }) === true && run({ before: null, job: null }) === true
    && run({ before: OLD, job: job(0, "done"), acked: false, waiting: true }) === true && run({ before: { status: "done" }, job: { status: "done" } }) === true && run({ before: { status: "done" }, job: { status: "running" } }) === false
    && run({ before: OLD, job: OLD, later: 120001 }) === false && run({ before: OLD, job: OLD, later: 120001, acked: false }) === true);
  ok("…按下去就記住當下的 job(等更新績效之前),不再拿 finished_at 比",
    /G\.btSending = true; G\.btSentAt = 0; G\.btBaseJob = mgJobKey\(mgJobAny\(\)\);[\s\S]*G\.btWaiting = true;/.test(cutF(psrc, "mgRunBacktest")) && !/finished_at/.test(cutF(psrc, "mgBtSendingSync"))); }
// spec portfolio-optimize-lite §4(取代 0.1.29 的 C 案):主機上同一組成員、別的方法算的那份不照畫,直接重算(mgOptAuto 只認 mgProposal);
// 計算中或失敗時也不拿主機那份(表畫骨架或「—」);套用本身只認 mgProposal
ok("別的方法算的那份:不照畫、不講「是別的方法算的」(mgPropOtherAlloc／mg.propOtherAlloc 拿掉);計算中(手動重算等更新績效那段不算)或失敗時 mpsProp 是 null;套用只認 mgProposal",
  !/mgPropOtherAlloc|mgOtherProp|mg\.propOtherAlloc/.test(psrc) && /function mpsProp\(\) \{ const G = mgBag\(\); return \(mgOptWaiting\(G\) && !G\.optWaiting\) \|\| mgOptErrNow\(G\) \? null : mgProposal\(\); \}/.test(psrc)
  && /if \(!mgProposal\(\) \|\|/.test(cutF(psrc, "mgApply")) && /ap\.setAttribute\("aria-describedby", "mg-apply-why"\)/.test(cutF(psrc, "mgBuildPage")) && /why\.setAttribute\("role", "status"\)/.test(cutF(psrc, "mgBuildPage")));
let psPromise = null, psNoTxf = null;
// ── 0.1.44 〔套用金額〕停用原因可點(mockup apply-why-links B 版)、策略名可點、目標波動算不出停用 ──
{ const STR = fs.readFileSync(path.join(R, "strings.js"), "utf8"), box = { }; vm.runInNewContext(STR.replace(/^const /gm, "var ") + "\nthis.out = typeof STRINGS !== 'undefined' ? STRINGS : null;", box);
  const CAT = box.out, WHY = psrc.slice(psrc.indexOf("const MG_WHY_FIX"), psrc.indexOf("function mgWhyParts")), cut = (...ns) => ns.map((n) => cutF(psrc, n)).join("\n");
  const mkEl = (tag, cls, text) => { const e = { tag, className: cls || "", textContent: text == null ? "" : text, kids: [], dataset: {}, attrs: {}, on: {}, isConnected: true, offsetParent: {}, disabled: false, hidden: false, focusCalls: 0, selected: 0,
      appendChild(k) { this.kids.push(k); k.parentElement = this; return k; }, get children() { return this.kids; }, append(...ks) { ks.forEach((k) => { this.kids.push(k); k.parentElement = this; }); }, setAttribute(a, v) { this.attrs[a] = v; }, addEventListener(n, f) { this.on[n] = f; }, focus() { this.focusCalls++; FOCUS.at = this; }, select() { this.selected++; }, querySelector: () => null, querySelectorAll: () => [] }; return e; };
  const FOCUS = { at: null }, flatText = (e) => e.kids.map((k) => k.textContent).join("");
  const whyCtx = (o) => { const log = [], c = vm.createContext(Object.assign({ log, TR: { env: "local", st: { alive: true } }, trEl: (g, cl, x) => mkEl(g, cl, x), t: (k, a) => { const v = CAT[(o && o.lang) || "zh"][k]; return a ? v.replace(/\{(\w+)\}/g, (_, n) => a[n]) : v; },
      mgBag: () => ({ params: {}, optBusy: false }), trPickOff: () => false, mpsProp: () => ({}), mgBlocked: () => false, mgOptBlockReason: () => null, mgMembers: () => ["a", "b"], trackFeature: (n) => log.push("track:" + n),
      psOpen: (b, m, f, op) => log.push("psOpen:" + m + ":" + J(op)), mgMethodOpen: () => log.push("method"), upCloudUpdate: () => log.push("update"), upcRingOn: () => false, btnBusy: () => {}, mgRunOptimize: () => log.push("run"), $: () => mkEl("div"), planSignIn: (x) => log.push(x), signInLabel: (x, l) => { x.dataset.signin = l; x.textContent = l; return x; } }, o || {}));
    vm.runInContext(WHY + "\n" + cut("mgWhyParts", "mgWhyCan", "mgWhyFill", "mgWhyWait", "mgWhySignSync", "mgWhyGo"), c); return c; };
  // 列舉:表上每一條、兩語,連結字都在句子裡(不在 = 接句尾那兩條);中文 ≤25 字;字串都在
  { const c = whyCtx(), FIX = vm.runInContext("MG_WHY_FIX", c), bad = [], APPEND = ["mg.applyDiffSet"];
    Object.keys(FIX).forEach((k) => { const f = FIX[k], sk = f.text || k; ["zh", "en"].forEach((L) => { const sent = CAT[L][sk], link = f.link ? CAT[L][f.link] : sent;
      if (!sent || !link) bad.push(L + " 缺 " + sk); else if (APPEND.indexOf(k) < 0 && sent.indexOf(link) < 0) bad.push(L + " " + k + " 句中沒有連結字「" + link + "」"); });
      if (CAT.zh[sk] && CAT.zh[sk].replace(/\s/g, "").replace(/[A-Za-z]+|\d+|\{\w+\}/g, "N").length > 25) bad.push("zh 超過 25 字 " + sk); });
    ok("原因連結表 " + Object.keys(FIX).length + " 條(部位大小那三格就在鈕左邊,缺哪一格直接講、不出連結;spec portfolio-optimize-lite §2),兩語連結字都在句中、中文句 ≤25 字",
      Object.keys(FIX).length === 5 && !Object.keys(FIX).some((k) => FIX[k].go === "size") && !bad.length, bad.join(";")); }
  ok("Wei 定字:sz.noVol 兩語;接「換一個方法」連結的那幾句(mg.why.noVol／shortMdd／method／changeMethod／changeTarget)拿掉", CAT.zh["sz.noVol"] === "近 90 天沒有波動資料，不能用目標波動" && CAT.en["sz.noVol"] === "No volatility data for the last 90 days"
    && ["mg.why.noVol", "mg.why.shortMdd", "mg.why.method", "mg.why.changeMethod", "mg.why.changeTarget"].every((k) => !(k in CAT.zh) && !(k in CAT.en)));
  ["mg.applyWhyUnread", "sz.noVol", "mg.why.pickTitle"].forEach((k) => { if (!CAT.zh[k] || !CAT.en[k] || CAT.zh[k].length > 25) ok("字串 " + k, false); });
  ok("方法不見／缺參數兩句兩語都含〔方法〕連結字(鈕下那句連到方法框);沒選方法那句只講「先選方法」(spec §4)", ["mg.allocGone", "mg.needParams"].every((k) => ["zh", "en"].every((L) => CAT[L][k].indexOf(CAT[L]["mg.why.tbMethod"]) >= 0))
    && CAT.zh["mg.needAlloc"] === "先選方法" && CAT.en["mg.needAlloc"] === "Pick a method first");
  // 每一條帶去哪:點了走對的函式、送 mg_why_fix;整句是連結時沒有前段
  { const go = (k, o) => { const c = whyCtx(o); c.el = mkEl("div"); c.text = c.t((vm.runInContext("MG_WHY_FIX", c)[k].text) || k, { a: 2, b: 3, method: "x" }); vm.runInContext("mgWhyFill(el, text, MG_WHY_FIX[" + J(k) + "], 'mg-why-fix')", c); const b = c.el.kids.find((x) => x.tag === "button"); if (!b) return { b: null, el: c.el }; b.on.click(); return { b, el: c.el, log: c.log }; };
    const want = { "mg.applyDiffSet": 'psOpen:amounts:{"check":["a","b"]}' };
    const bad = Object.keys(want).filter((k) => { const r = go(k); return !r.b || J(r.log) !== J(["track:mg_why_fix", want[k]]) || r.b.dataset.fk !== "mg-why-fix"; });
    ok("原因 → 去處逐條(含埋點 mg_why_fix、data-fk=mg-why-fix)", !bad.length, bad.join());
    const old = go("sz.oldMdd", { TR: { env: "cloud", st: { alive: true } }, upNow: () => ({ cloud: { link: {} } }) });
    ok("主機較舊:雲端走 upCloudUpdate;本機不出連結", J(old.log) === J(["track:mg_why_fix", "update"]) && go("sz.oldMdd").b === null);
    const mid = go("mg.applyWhyLogin"), lead = go("sz.staleMdd"), c3 = whyCtx(), plainFund = mkEl("div"); c3.plainFund = plainFund; vm.runInContext("mgWhyFill(plainFund, '先填投入資金', MG_WHY_FIX['mg.needFund'], 'mg-why-fix')", c3);
    ok("底線畫在原字上:〔登入 Blave〕+ 後段;go:run 的句子(sz.staleMdd、mg.why.replaced)只出字、不連(〔重算權重〕只住工具列,designer 11-21);缺投入資金只講不連(那格就在鈕左邊)", mid.el.kids.map((k) => k.textContent).join("|") === "登入 Blave| 才拿得到匯率"
      && lead.b === null && lead.el.kids.length === 1 && lead.el.kids[0].tag === "span" && lead.el.kids[0].textContent === "重算權重才能用最大回撤"
      && ((c) => { c.rp = mkEl("div"); vm.runInContext("mgWhyFill(rp, t('mg.why.replaced'), { link: 'mg.why.rerun', go: 'run' }, 'mg-why-fix')", c); return c.rp.kids.length === 1 && c.rp.kids[0].tag === "span" && c.log.length === 0; })(whyCtx())
      && /if \(!fix \|\| fix\.go === "run" \|\| !mgWhyCan\(fix\)\)/.test(cutF(psrc, "mgWhyFill")) && plainFund.kids.length === 1 && plainFund.kids[0].tag === "span" && plainFund.kids[0].textContent === "先填投入資金");
    ok("開框的連結帶 aria-haspopup,直接做事的(主機更新)不帶", go("mg.applyDiffSet").b.attrs["aria-haspopup"] === "dialog" && !go("sz.oldMdd", { TR: { env: "cloud", st: { alive: true } }, upNow: () => ({ cloud: { link: {} } }) }).b.attrs["aria-haspopup"]);
    ok("按不動就不出連結:選擇策略開不了／優化在跑;句子照出", go("mg.applyDiffSet", { trPickOff: () => true }).b === null && go("sz.staleMdd", { mgBag: () => ({ params: {}, optBusy: true }) }).b === null
      && flatText(go("mg.applyDiffSet", { trPickOff: () => true }).el) === "這組策略跟配置不同，把配置改成這組");
    const c2 = whyCtx(), plain = mkEl("div"); c2.plain = plain; vm.runInContext("mgWhyFill(plain, '建議金額跟目前一樣', MG_WHY_FIX['mg.applyWhySame'], 'mg-why-fix')", c2);
    ok("等一下就好／好狀態不連:表上沒有這幾個原因", plain.kids.length === 1 && plain.kids[0].tag === "span" && ["mg.applyWhySame", "mg.applyWhyQuote", "mg.applyWhyFx", "mg.applyWhyWait", "mg.applyWhyUnread", "tr.saving", "tr.ccyMixed"].every((k) => !(k in vm.runInContext("MG_WHY_FIX", c2)))); }
  // 登入:原地開瀏覽器登入(planSignIn 帶這顆鈕),不繞去設定;等待中被輪詢重畫,鈕字由 signInLabel 接手
  { const c = whyCtx(), host = mkEl("div"); c.host = host; vm.runInContext("mgWhyFill(host, '登入 Blave 才拿得到匯率', MG_WHY_FIX['mg.applyWhyLogin'], 'mg-why-fix')", c);
    const b = host.kids.find((k) => k.tag === "button"); c.b = b; c.log.length = 0; vm.runInContext("mgWhyGo(MG_WHY_FIX['mg.applyWhyLogin'], b)", c);
    ok("登入連結:直接 planSignIn(帶這顆鈕)、鈕經 signInLabel、不開設定", c.log[0] === "track:mg_why_fix" && c.log[1] === b && c.log.length === 2 && b.dataset.signin === "登入 Blave" && !b.attrs["aria-haspopup"]
      && !/setOpen|setCat/.test(cutF(psrc, "mgWhyGo")));
    // 等待登入:連結字換「取消等待」時句子前後段不留,收尾後回來;按下當下、收尾都由 app.js 叫 mgWhySignSync(不重畫),輪詢重畫走 mgWhyFill
    const CANCEL = "取消等待"; c.t0 = c.t; c.document = { querySelectorAll: () => [b] };
    vm.runInContext(`var __t = t; t = (k, a) => (k === "oauth.cancel" ? ${JSON.stringify(CANCEL)} : __t(k, a));`, c);
    const seen = () => host.kids.filter((k) => !k.hidden).map((k) => k.textContent).join("|");
    const idle = seen(); b.textContent = CANCEL; vm.runInContext("mgWhySignSync()", c); const waiting = seen(); b.textContent = "登入 Blave"; vm.runInContext("mgWhySignSync()", c); const back = seen();
    ok("登入等待中整行只留〔取消等待〕,句子前後段不畫;結束後整句回來", idle === "登入 Blave| 才拿得到匯率" && waiting === CANCEL && back === idle, J([idle, waiting, back]));
    c.signInLabel = (x, l) => { x.dataset.signin = l; x.textContent = CANCEL; return x; }; const h2 = mkEl("div"); c.h2 = h2; vm.runInContext("mgWhyFill(h2, '上次存的匯率已超過 30 天，登入 Blave 更新', MG_WHY_FIX['mg.applyWhyFxOld'], 'mg-why-fix')", c);
    ok("等待中被輪詢重畫:也只留〔取消等待〕", h2.kids.filter((k) => !k.hidden).map((k) => k.textContent).join("|") === CANCEL, J(h2.kids.map((k) => [k.textContent, k.hidden])));
    const asrc = fs.readFileSync(path.join(R, "app.js"), "utf8"), fnA = (n) => { const i = asrc.indexOf("function " + n + "("); return asrc.slice(i, asrc.indexOf("\n}", i)); };
    ok("planSignIn 換字、planLogin 收尾都叫 mgWhySignSync", /mgWhySignSync\(\)/.test(fnA("planSignIn")) && /mgWhySignSync\(\)/.test(fnA("planLogin"))); }
  // 原因順序:讀不到設定排第一(trNames 空,不能講配置 0 檔);幣別未定講幣別不講報價
  { const c = vm.createContext({ TR: { save: null, env: "local", listLoaded: true, st: { alive: true } }, TR_BAGS: { cloud: { st: { cloud: { code: "OK" } } } }, trFxView: () => ({}), unread: true, mgSameAsAmounts: () => false, trReport: () => ({ states: {} }), trStored: () => ({}), trUnknownWhyKey: (ns) => "unk:" + ns.join() });
    c.trCfgUnread = () => c.unread; vm.runInContext(cut("mgApplyWhy", "mgFxWhy"), c); const why = (d, q) => { c.d = d; c.q = q; return vm.runInContext("mgApplyWhy(d, q, true)", c); };
    const a = why({ eff: 1, rows: [] }, false); c.unread = false; c.mgSameAsAmounts = () => true;
    const u = why({ eff: 1, rows: [{ name: "x", spec: null, money: 5, native: null, fxMissing: false }] }, true), q2 = why({ eff: 1, rows: [{ name: "t", spec: {}, money: 5, native: null, fxMissing: false }] }, true);
    ok("讀不到設定優先於成員不同;幣別未定 → 幣別句;台指期缺報價 → 報價句", a === "mg.applyWhyUnread" && u === "unk:x" && q2 === "mg.applyWhyQuote", J([a, u, q2])); }
  // 成員不同的句子(spec p3-0160 §3):一條句子講「兩邊不同、怎麼補」,不講檔數;連結字寫方向、放句尾,框標題講改的是配置
  ok("成員不同:mg.applyDiffSet 一句、連結字 mg.why.alloc 在句尾、舊的檔數句 mg.applyDiffSetN 拿掉;框標題 mg.why.pickTitle", !("mg.applyDiffSetN" in CAT.zh) && !("mg.applyDiffSetN" in CAT.en) && !/mgDiffText|applyDiffSetN/.test(psrc)
    && ["zh", "en"].every((L) => CAT[L]["mg.applyDiffSet"].endsWith(CAT[L]["mg.why.alloc"])) && CAT.zh["mg.applyDiffSet"] === "這組策略跟配置不同，把配置改成這組" && CAT.zh["mg.why.pickTitle"] === "改配置的策略"
    && CAT.en["mg.why.alloc"] === "Use These in Allocation" && CAT.en["mg.why.pickTitle"] === "Change Allocation Strategies");
  // 真錢:〔改配置〕的預勾不能繞過下單鎖
  { const els = {}, E = (id) => els[id] || (els[id] = Object.assign(mkEl("div", id), { classList: { toggle() {}, add() {}, remove() {} }, querySelector: (q) => (id === "ps-modal" ? E("head") : null) })); E("ps-scrim").hidden = true;
    const rowsSeen = []; const list = ["a", "b", "tx", "kept"].map((name) => ({ name, symbol: name.toUpperCase() + "USDT", hasBacktest: true }));
    const TR0 = { env: "local", list, open: true, view: "po", listLoaded: true };
    const c = vm.createContext({ TR: TR0, TR_BAGS: { local: TR0 }, ENV: { cur: "local" }, $: E, t: (k) => k, trEl: (g, cl, x) => mkEl(g, cl, x), psLoading: false, psMode: null, psOpener: null, psFromWhy: false, psToAmt: false, requestAnimationFrame: () => {},
      trLoadStrategies: async () => {}, trPickOff: () => false, mgMembers: () => ["a"], trNames: () => ["kept", "tx"], trackFeature: () => {}, trPickPrefs: () => ({ flags: {}, order: [] }), trReport: () => ({ can_trade_portfolio: true }), trVenueId: () => "okx", PAPER: "paper", trPaperTwOk: () => true, trTwBroker: () => false, trTwdVenueLock: () => (n) => n === "b" || n === "tx", trTwStockSelf: () => null,
      envDotsUp: () => false, envRunDot: () => false, psRow: (r) => { rowsSeen.push(r); return mkEl("label"); }, trTxfSpec: () => null, trTwNameEl: () => null });
    vm.runInContext(cutF(src, "trPickRows") + "\n" + cutF(src, "trStaleBacktest") + "\n" + cutF(src, "psAmountRows") + "\n" + ["trPoAcctHere", "trPoVenue"].map((n) => cutF(src, n)).join("\n") + "\nvar trAutoFor = () => null, psAutoTrack = () => {};\nasync " + cutF(src, "psOpen") + "\nthis.run = psOpen;", c);
    const mem = (ns) => { c.mgMembers = () => ns; }; mem(["a", "b"]);
    psPromise = c.run(mkEl("button"), "amounts", true, { check: ["a", "b"] }).then(() => {
      const by = {}; rowsSeen.forEach((r) => { by[r.name] = r; });
      ok("〔改配置〕預勾優化這組:可勾的勾上;被下單鎖鎖住的新標的(優化裡有)勾不上;配置已有的存量沒在優化裡 = 不勾、不鎖(確認框講移出);鎖照配置算", by.a.checked === true && by.a.locked === false && by.b.checked === false && by.b.locked === true && by.kept.checked === false && by.kept.locked === false && by.tx.checked === false && by.tx.locked === false, J(by));
      ok("框頭講改的是配置;沒帶 check 的路徑不動標題", E("ps-title").textContent === "mg.why.pickTitle" && /if \(psFromWhy\) \{ rows\.forEach/.test(cutF(src, "psOpen")));
    }); }
  // 只下台指期、手上都不是台指期策略:真的按〔新增策略〕;空清單那顆到靈感捕捉
  { const run = async (rows, fk) => { const els = {}, log = [], E = (id) => els[id] || (els[id] = Object.assign(mkEl("div", id), { classList: { toggle() {}, add() {}, remove() {} }, querySelector: () => E("head") })); E("ps-scrim").hidden = true;
      const S0 = { env: "local", list: [], open: true, view: "po" }, opener = Object.assign(mkEl("button"), { id: "tr-pick" });
      const c = vm.createContext({ TR: S0, TR_BAGS: { local: S0 }, ENV: { cur: "local" }, $: E, t: (k) => k, trEl: (g, cl, x) => mkEl(g, cl, x), psLoading: false, psMode: null, psOpener: null, psFromWhy: false, psToAmt: false, requestAnimationFrame: () => {}, trLoadStrategies: async () => {}, trPickOff: () => false,
        mgMembers: () => [], trNames: () => [], trReport: () => ({}), trFor: () => null, trPickRows: () => rows, psAmountRows: () => rows, psAutoTrack: () => {}, trackFeature: (n) => log.push(n), envDotsUp: () => false, envRunDot: () => false, psRow: () => mkEl("label"), psRefocus: () => log.push("refocus"),
        trPickPrefs: () => ({ flags: {}, order: [] }), trVenueId: () => "president", insOpen: () => log.push("ins"), nsOpen: (o) => log.push("ns:" + (o === opener) + ":" + E("ps-scrim").hidden) });
      vm.runInContext("var trTwdVenueLock = () => null, trTwStockSelf = () => null, trStaleBacktest = () => null, trPoVenue = () => 'president', trAutoFor = () => null;\nasync " + cutF(src, "psOpen") + "\n" + cutF(src, "psClose") + "\nthis.run = psOpen;", c);
      await c.run(opener); const all = E("ps-list").kids.reduce((a, k) => a.concat(k.kids || []), []), b = all.find((x) => x.dataset && x.dataset.fk === fk); log.length = 0; if (b) b.on.click(); return [b && b.textContent, log.join(), all.filter((x) => x.dataset && x.dataset.fk).length]; };
    const txf = { name: "a", note: "txf", locked: true };
    psNoTxf = Promise.all([run([txf, { ...txf, name: "b" }], "pick-notxf"), run([], "pick-empty"), run([txf, { name: "c", note: null }], "pick-notxf")]).then(([no, em, mix]) => {
      ok("選擇策略框按〔新增策略〕:記 pick_new、選擇框先關、新增策略框拿到開框的那顆鈕;有一列不是台指期鎖就不出;一支都沒有就到靈感捕捉",
        J(no) === J(["ns.chip", "pick_new,ns:true:true", 1]) && J(em) === J(["ins.nav", "ins", 1]) && mix[2] === 0, J([no, em, mix])); }); }
  { const ap = cutF(src, "psApply"), cl = cutF(src, "psClose");
    ok("確定後留在優化分頁、焦點落〔套用金額〕,不搬去配置金額格;取消回連結,連結被重畫換掉就憑 data-fk 找", ap.indexOf("if (fromWhy) {") > ap.indexOf("poPaintCfg();") && ap.indexOf("if (fromWhy) {") < ap.indexOf('querySelectorAll(".amt-in")') && /const ap = \$\("mg-apply"\); if \(ap && !ap\.disabled\) ap\.focus\(\);/.test(ap)
      && /else if \(!\(fromWhy && mgWhyFocus\(\)\)\) psRefocus\(\);/.test(cl) && /\$\("ps-title"\)\.textContent = t\("tr\.pick\.title"\);/.test(cl)); }
  // spec portfolio-optimize-lite §3:原因句跟預覽同一列、靠右、可用整列寬(不放最右一欄,長句會撐寬鈕);高度固定、空著也佔位。
  // 0.1.61(designer desktop-widescreen-2026-11-24 §2.4):鈕直接接在目標值後面,不再隔一條 1fr,多的寬度留在列尾
  { const css = fs.readFileSync(path.join(R, "trade.css"), "utf8"), bp = cutF(psrc, "mgBuildPage");
    ok("部位大小那一列:投入資金、三選一、目標、〔套用金額〕一列;預覽與原因句一列(原因句 role=status、鈕 aria-describedby 指到它);窄欄折三列量主欄寬(container),≤340 三選一自己一列(同網頁)",
      /sz\.append\(fund\.wrap, seg, tf\.wrap, ap, msg\)/.test(bp) && /grid-template-areas: "fund seg t go" "msg msg msg msg";[^}]*justify-content: start;/.test(css) && /\.mg-szw \{ container: mg-sz \/ inline-size;/.test(css)
      && /@container mg-sz \(max-width: 620px\)/.test(css) && /@container mg-sz \(max-width: 340px\) \{\s*\.mg-sz \{ grid-template-areas: "fund fund" "seg seg" "t t" "pv go" "why why"; \}/.test(css) && /\.mg-apply-why \{ grid-area: why; flex: 1; min-width: 0; min-height: 18px;[^}]*text-align: right;/.test(css));
    ok("〔套用金額〕與「計算中…」疊在同一格(鈕寬不跳);計算中鈕裡轉圈＋字", /ap\.appendChild\(trEl\("span", "lbl", t\("mg\.apply"\)\)\)/.test(bp) && /busy\.append\(sp, t\("mg\.busy"\)\)/.test(bp) && /\.mg-apply > \.lbl, \.mg-apply > \.lbl-busy \{ grid-area: 1 \/ 1; \}/.test(css) && /E\.ap\.classList\.toggle\("is-busy", busy\)/.test(cutF(psrc, "mgSzRecalc")));
    ok("三選一一組一個 Tab 停點、方向鍵換選項(spec §8-4);「方法 未設定」灰字一般字重(§8-6)", /b\.tabIndex = on \|\| \(!m && i === 0\) \? 0 : -1;/.test(cutF(psrc, "mgSzRecalc")) && /e\.key === "ArrowRight" \|\| e\.key === "ArrowDown" \? 1/.test(bp) && /\.tb-fld \.v\.unset \{ color: var\(--ink-3\); font-weight: 400; \}/.test(css) && /"v unset"/.test(cutF(psrc, "mgToolbar")));
    ok("mgPaint 簽章帶 trPickOff:選擇策略開得了／開不了時連結跟著換;部位大小那三格不進簽名(打字不整區重建,焦點留在輸入框)", /trPickOff\(\), mgWhyCan/.test(cutF(psrc, "mgPaint")) && !/G\.sizing/.test(/const sig = [^;]*;/.exec(cutF(psrc, "mgPaint"))[0]) && /mgFocusBack\(keepIn\)/.test(cutF(psrc, "mgPaint")));
    // 策略名:優化表、部位拆解、等算出的組合都走 trStratName(同配置表;不在清單是純文字)
    ok("策略名可點:優化表、部位表拆解列、等算出的投資組合都走 trStratName;優化表的合約下拉蓋在熱區上", /nm = trStratName\(n\);/.test(cutF(psrc, "mgSuggestTable")) && !/key-name/.test(psrc) && /nm\.appendChild\(trStratName\(c\.name\)\)/.test(src) && /nc\.append\(trStratName\(it\.wait\)/.test(src) && /\.mg-tbl \.ct-trig \{ position: relative; z-index: 1; \}/.test(css) && /\.pf-tbl td\.sname:has\(> \.pf-strat\) \{ position: relative; \}/.test(css) && /\.net-line \.nm:has\(> \.pf-strat\) \{ position: relative;/.test(css)); }
  // 口徑算不出(spec §8-3):那顆灰(aria-disabled)、點了原因寫進鈕下,不代換方法、已選的不動
  { const ctx = vm.createContext({ mpsProp: () => ctx.p, mpsSeriesOf: (p) => p.s || null, mpsHistVolOf: (p) => (typeof p.ann_vol_pct === "number" && p.ann_vol_pct > 0 ? p.ann_vol_pct : null) });
    vm.runInContext(cutF(psrc, "mgSzMethodOk"), ctx); const okm = (p) => { ctx.p = p; return ["vol", "mdd", "lev"].map((m) => vm.runInContext("mgSzMethodOk", ctx)(m)).join(); };
    ok("給不出的口徑:沒波動資料 → 目標波動不能選;沒序列 → 最大回撤不能選;固定槓桿永遠可以", okm({ ann_vol_pct: 0, s: [1] }) === "false,true,true" && okm({ ann_vol_pct: 12, s: [1] }) === "true,true,true" && okm({}) === "false,false,true");
    ok("點不能選的那顆不換方法,原因(sz.noVol／mg.sizeNoHist／最大回撤那組)寫進鈕下;點能選的才存", /if \(mpsProp\(\) && !mgSzMethodOk\(m\)\) \{ G\.segWhy = m === "vol" \? mpsNoVolKey\(\) : mpsNoSeriesKey\(\); mgSzRecalc\(\); return; \}/.test(cutF(psrc, "mgBuildPage"))
      && /if \(G\.segWhy\) mgWhySet\(E\.why, \[trEl\("span", "", t\(G\.segWhy\)\)\], false\);/.test(cutF(psrc, "mgSzRecalc")));
    ok("真錢:算不出時金額仍是 null、不退回別的方法;mpsSizeGap 只換原因 key", F.mpsLevFor({ method: "vol", target: { vol: 30, mdd: null, lev: 2 } }, { ann_vol_pct: 0 }) === null && F.mpsSizeGap({ fund: 100, method: "vol", target: { vol: 30, mdd: null, lev: 2 } }, { ann_vol_pct: 0 }, "x") === "sz.noVol");
    const gapV = (p) => F.mpsSizeGap({ fund: 100, method: "vol", target: { vol: 30, mdd: null, lev: 2 } }, p, "x");
    ok("沒波動資料時鈕下與三選一同一個原因:波動 0 → sz.noVol,舊提案沒欄位 → mg.sizeNoHist", gapV({ ann_volatility_pct: 0 }) === "sz.noVol" && gapV({}) === "mg.sizeNoHist"); }

  // 設計師／稽核回修:停用外觀、下拉留白、拆解列熱區不撐高列、描述念整句、更新連結不當死鈕
  { const css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
    ok("選不了的口徑:aria-disabled(還點得到、點了講原因;canon › 點了要說明的不可選)灰字、not-allowed、hover 不變", /\.mg-size-seg > button\[aria-disabled="true"\], \.mg-size-seg > button\[aria-disabled="true"\]:hover \{ color: var\(--ink-disabled\); cursor: not-allowed; \}/.test(css) && !/\.mg-size-seg button:disabled/.test(css));
    ok("選中又選不了的口徑:不填色、1px --ink-disabled 框,深色下字才讀得到(--ink-disabled 與 --surface-segment-on 同值)", /\.mg-size-seg > button\[aria-disabled="true"\]\[aria-checked="true"\] \{ background: transparent; box-shadow: inset 0 0 0 1px var\(--ink-disabled\); \}/.test(css));
    ok("優化表合約下拉上下各留 8px(24 高撐到 40、不越列界);配置表窄欄那顆不動", /\.mg-tbl \.ct-trig::before \{ inset: -8px 0; \}/.test(css) && !/\.sub-sym \.ct-trig::before/.test(css));
    ok("拆解列策略名熱區:列距不動;中間列貼滿 22、首列往框內距擴、末列往合計上距擴,不跨鄰列", /\.net-line \{ display: flex; align-items: baseline; gap: var\(--space-12\); padding: var\(--space-2\) 0; \}/.test(css) && /\.net-line \.pf-strat::before \{ inset: -2px 0; \}/.test(css) && /\.net-line:first-child \.pf-strat::before \{ top: -10px; \}/.test(css) && /\.net-line:has\(\+ \.net-sum\) \.pf-strat::before \{ bottom: -6px; \}/.test(css)); }
  { const c = vm.createContext({}); vm.runInContext(cutF(psrc, "mgWhyHost"), c); const K = (tagName, next) => ({ tagName, nextElementSibling: next || null }), row = (first) => ({ firstElementChild: first }), host = (r) => vm.runInContext("mgWhyHost", c)(r);
    const lead = row(K("BUTTON", K("SPAN"))), whole = row(K("BUTTON")), pre = row(K("SPAN", K("BUTTON")));
    ok("鈕的描述念整句:連結打頭帶後段 → 整行;只有連結 → 連結;有前段 → 前段", host(lead) === lead && host(whole) === whole.firstElementChild && host(pre) === pre.firstElementChild && /mgWhyHost\(why\)\.id = "mg-apply-why";/.test(cutF(psrc, "mgSuggestTable"))); }
  { const can = (env, plan) => { const c = whyCtx({ TR: { env, st: { alive: true } }, upNow: () => plan }); return vm.runInContext("mgWhyCan({ go: 'update' })", c); };
    ok("〔更新雲端主機〕:換檔中／已停(upPlan 回 link null)不出連結;回合中(disabled)留著由 upCloudUpdate 講原因;本機不出", can("cloud", { cloud: { link: null } }) === false && can("cloud", { cloud: null }) === false && can("cloud", { cloud: { link: { disabled: true } } }) === true && can("cloud", { cloud: { link: {} } }) === true && can("local", { cloud: { link: {} } }) === false);
    ok("mgPaint 簽章帶更新連結能不能按:換檔開始或結束連結跟著變", /mgWhyCan\(\{ go: "update" \}\)/.test(cutF(psrc, "mgPaint"))); }
}
// spec portfolio-optimize-lite §4 狀態表:還沒有權重時鈕下那一句與表(真的 mgSzPlaceholder／mgWhySet,DOM 用假的)
{ const mk = (tag, cls, text) => ({ tag, className: cls || "", textContent: text == null ? "" : String(text), kids: [], attrs: {}, dataset: {}, on: {}, classList: { on: {}, toggle(c, v) { this.on[c] = !!v; } },
    appendChild(k) { this.kids.push(k); return k; }, append(...ks) { ks.forEach((k) => this.kids.push(k)); }, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(e, f) { this.on[e] = f; } });
  const flat = (e) => (e.kids.length ? e.kids.map(flat).join("") : e.textContent), find = (e, f) => (f(e) ? e : e.kids.reduce((r, k) => r || find(k, f), null));
  const run = (o) => { const st = Object.assign({ members: ["a", "b"], alloc: "slope", err: null, block: null, short: null, blocked: false, busy: false, sizing: { fund: 100, method: "lev", target: { vol: null, mdd: null, lev: 2 } } }, o);
    const E = { wrap: mk("div"), why: mk("div"), ap: mk("button") }; E.why.classList = { toggle: (c, v) => { E.why.err = !!v; } }; E.why.textContent = "";
    const G = { sz: E, sizing: st.sizing, alloc: st.alloc, optErr: st.err, optBusy: false, optTried: st.tried || null }, log = [];
    const ctx = vm.createContext({ J, mgBag: () => G, mgOptSig: () => "SIG", mgMembers: () => st.members, mgOptErrNow: () => st.err, mgBlocked: () => st.blocked, mgOptBlockReason: () => st.block, mgShort: () => st.short, t: (k, v) => k + (v ? J(v) : ""),
      trEl: mk, document: { createElement: (g) => mk(g) }, trCtStored: () => null, trZoneOf: () => "USDT", trZoneUnit: (z) => z, TR_ZONE_LOTS: "lots", TR_ZONE_UNKNOWN: "?", TR_TXF_CCY: "TWD", mgSzFundCcy: () => "USDT", trHead: () => mk("thead"), trStratName: (n) => mk("span", "", n), trDisplay: (n) => n,
      mgRunOptimize: (v) => log.push("run:" + v), mgPaint: () => log.push("paint"), TR: Object.assign({ sig: {}, env: "local", listLoaded: true }, st.tr), mgWhyFill: (el, text, fix) => { log.push("fix:" + J(fix)); el.kids = [mk("span", "", text), mk("button", "", "link:" + fix.go)]; return el; }, mgWhyHost: (el) => el.kids[0] });
    vm.runInContext(["mgWhySet", "mgSzPlaceholder"].map((n) => cutF(psrc, n)).join("\n") + "\n" + cutF(src, "trAmtCol"), ctx); vm.runInContext("mgSzPlaceholder", ctx)(st.busy);
    return { why: flat(E.why), err: !!E.why.err, table: E.wrap.kids.length, sk: !!find(E.wrap, (e) => /mg-sk/.test(e.className)), dash: !!find(E.wrap, (e) => e.textContent === "—"), ap: E.ap.disabled, retry: find(E.why, (e) => e.tag === "button" && e.dataset.fk === "mg-retry"), log, busyAttr: E.wrap.kids[0] && E.wrap.kids[0].attrs["aria-busy"] }; };
  const r0 = run({ members: [] }), r1 = run({ alloc: null }), rb = run({ busy: true }), re = run({ err: "mg.optError{e}" }), rs = run({ short: { n: 30, l: 60 } }), rg = run({ block: "mg.allocGone" }), rw = run({});
  ok("§4:0 檔不畫表、講「先選策略」;沒選方法照畫表、數字「—」、講「先選方法」;套用一律停用", r0.table === 0 && r0.why === "mg.needStrat" && r1.table === 1 && r1.dash && r1.why === "mg.needAlloc" && [r0, r1, rb, re, rs, rg, rw].every((r) => r.ap === true), J([r0.why, r1.why]));
  ok("§4:計算中表換骨架(aria-busy)、鈕下那句空著;資料不足連到方法框;方法不見連到方法框;都不是(送不出去)也有原因", rb.sk && rb.busyAttr === "true" && rb.why === "" && rs.why === "mg.shortOptlink:method" && rg.why === "mg.allocGonelink:method" && rw.why === "mg.applyWhyWait", J([rb.why, rs.why, rg.why, rw.why]));
  { const rr = run({ tried: "SIG" }), ro = run({ tried: "OTHER" }), rn = run({ tried: "SIG", alloc: null }), rc = run({ tried: "SIG", tr: { env: "cloud", st: { alive: true } } });
    const rd = run({ tried: "SIG", tr: { env: "cloud", st: { alive: false } } }), rl = run({ tried: "SIG", tr: { listLoaded: false } });
    ok("…雲端主機沒連上、清單還沒到:不講「被換掉」(重算也送不出去),照講 mg.applyWhyWait;雲端活著照講被換掉", rc.why === "mg.why.replacedlink:run" && rd.why === "mg.applyWhyWait" && rl.why === "mg.applyWhyWait", J([rc.why, rd.why, rl.why]));
    ok("go run 的句子不帶連結字、mgWhyGo 沒有 run 那支(〔重算權重〕只住工具列;稽核 0.1.59 C-1)", !/link: "mg\.why\.rerun"/.test(psrc) && !/"run"/.test(cutF(psrc, "mgWhyGo")) && /"sz\.staleMdd": \{ go: "run" \}/.test(psrc));
    ok("權重被另一次計算換掉(這一組送過、現在沒有權重):不自動重送,鈕下講 mg.why.replaced(go run 只出字,同網頁 workspace_mg_why_replaced);別的一組、還沒選方法照舊",
      rr.why === "mg.why.replacedlink:run" && rr.log.includes('fix:{"go":"run"}') && !rr.err && ro.why === "mg.applyWhyWait" && rn.why === "mg.needAlloc", J([rr.why, rr.log, ro.why, rn.why])); }
  ok("§4:優化失敗紅字＋〔重試〕(via retry)", re.err && re.why === "mg.optError{e}lib.retry" && !!re.retry && (re.retry.on.click(), re.log[0] === "run:retry"), J(re)); }
Promise.all([btCancelTest, freshTest, pollTest, orderTest, liteTest, refreshEdgeTest, cancelGenTest, runNowTest, refreshFlagTest, global.__sizingCloudTest, global.__cfgAutoTest, global.__lotsRefillTest, mgOptTest, psPromise, psNoTxf]).then(() => { console.log(red ? `\n${red} 項沒過` : "\nALL PASS"); process.exit(red ? 1 : 0); });
