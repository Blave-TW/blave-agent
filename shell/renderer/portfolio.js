/* 策略組合頁(0.1.24;照網頁 web-portfolio-0124 的 #mg_panel 兩個分頁):配置(金額表 + 各商品的總訊號部位,畫在 trade.js 的 poPaintCfg)
   與優化(這支檔:自己的策略清單、方法、跑優化、權重分配、部位大小、套用金額、移動窗格回測)。也放兩頁共用的台指期合約下拉與霧化空狀態。
   跟自動下單頁同一袋狀態(trade.js 的 TR / TR_BAGS):TR.view === "po" 時這一頁看得見,輪詢照 trPaint 走。
   優化的三個指令(manage_optimize / manage_backtest / manage_cancel)兩個視角都送:這台電腦走 daemon、雲端走 api 的指令佇列。
   用到 trade.js 的 $ / t / TR / TR_BAGS / ENV / trEl / trSec / trTipLabel / trHead / trFmt / trReport / trZone* / trCt* / trCfOpen…、
   app.js 的 trackFeature / srSay / autosize / paneSt / paneToggle、stratflags.js 的 sfApplyOrder / SF——都在呼叫時才取。 */

/* ── 純邏輯(tests/check_shell_portfolio.js 從原文切出來跑;這一段不准碰 DOM)────────────── */
const MG_EQUAL = "equal", MG_SLOPE = "slope", MG_SHARPE = "sharpe";
const MG_LOOKBACK_DEFAULT = 365;      // = manager.py LOOKBACK
const MG_RANDOM_N = 1000;             // = management_backtest.py --random-n 預設,不傳
const MG_REFRESH_BATCH = 50;          // = stats_refresh 一次最多幾支(runtime STATS_REFRESH_MAX_NAMES)
const MG_REFRESH_MAX_MS = 20 * 60000; // 跑優化前更新績效最多等多久(沒上線的成員是整支重跑回測,一支最多 15 分鐘);逾時用現有數字跑
const MG_BT_SENT_MAX_MS = 120000;
const MG_OPT_REPORT_MS = 30000;      // 優化 ack 成功後等下一份報告帶回權重的上限,過了算失敗(同網頁)
const MG_REFRESH_POLL_MS = { fast: 3000, slow: 15000, fastFor: 60000 };   // 等更新績效時多久問一次:前 1 分鐘每 3 秒(上線中的成員幾秒就更新完),之後放寬到 15 秒     // 回測送出後報告一直沒看到 running 就放開鈕(機器端沒起來)
const MPS_METHODS = ["vol", "mdd", "lev"];
const MPS_MDD_WARN = 30;              // 預覽的最大回撤超過這個 % 字變紅
const MPS_SOLVE_LEV_MAX = 100;        // 目標回撤反推槓桿的上限
const MG_ALLOC_RE = /^[A-Za-z0-9_-]{1,64}$/;
const MG_SHORT_RE = /insufficient history:\s*(\d+)\s*days?\s*<=\s*lookback\s*(\d+)/i;
// PARAMS 值型別照 contract(int/float/bool/str);lookback / target_vol 合法範圍同 listener
function mgParamOk(v) { return (typeof v === "number" && isFinite(v)) || typeof v === "boolean" || (typeof v === "string" && v.length <= 200); }
function mgParamInRange(k, v) {
  if (k === "lookback") return Number.isInteger(v) && v >= 10 && v <= 5000;
  if (k === "target_vol") return v >= 0.01 && v <= 5;
  return true;
}
// 一個方法的參數就是它自己宣告的 PARAMS(target_vol 永遠排除:那是呼叫端的旗標)。宣告值只用來認 key 與型別,不當值:沒有值的格是 null,要用戶填(Wei 11-01)
function mgDeclaredParams(method) {
  const p = {}, src = method && method.params && typeof method.params === "object" ? method.params : {};
  Object.keys(src).forEach((k) => { if (k !== "target_vol" && mgParamOk(src[k])) p[k] = src[k]; });
  return p;
}
function mgFitParams(method, cur) {
  const c = cur && typeof cur === "object" ? cur : {}, d = mgDeclaredParams(method), p = {};
  // 回看天數沒填過就帶 365(Wei 11-17,= manager.py LOOKBACK);其他參數沒值照舊留空
  Object.keys(d).forEach((k) => { p[k] = k in c && typeof c[k] === typeof d[k] && mgParamOk(c[k]) && mgParamInRange(k, c[k]) ? c[k] : k === "lookback" ? MG_LOOKBACK_DEFAULT : null; });
  return p;
}
// 存檔 {alloc, params: {方法名: {key: 值}}}:每個方法各記各的,換走再換回來還是用戶填的。形狀不對 = null
function mgOptClean(v) {
  if (!v || typeof v !== "object" || typeof v.alloc !== "string" || !MG_ALLOC_RE.test(v.alloc)) return null;
  const params = {}, src = v.params && typeof v.params === "object" ? v.params : {};
  Object.keys(src).slice(0, 64).forEach((a) => {
    if (!MG_ALLOC_RE.test(a) || !src[a] || typeof src[a] !== "object") return;
    const o = {}; Object.keys(src[a]).slice(0, 32).forEach((k) => { if (mgParamOk(src[a][k])) o[k] = src[a][k]; }); params[a] = o;
  });
  return { alloc: v.alloc, params };
}
/* 第一次進來主機現有的方法(不算代選):回測 job、提案、config;config 沒寫 allocator 但已上線 = 舊 manager 套的 slope(同 manager.py default_allocator)。都沒有 = null */
function mgHostAlloc(src, cfg) {
  if (src) return mgNormAlloc(src.allocator);
  const c = cfg && typeof cfg === "object" ? cfg : {};
  if (typeof c.allocator === "string" && c.allocator) return c.allocator;
  return c.weights && typeof c.weights === "object" && Object.keys(c.weights).length ? MG_SLOPE : null;
}
// 舊腳本(與舊 proposal/config)寫的 allocator=null 指的是當年唯一的內建方法 slope
function mgNormAlloc(v) { return typeof v === "string" && v ? v : MG_SLOPE; }
/* 提案 / 回測 job 是否對應目前的選擇(同網頁 mgSameSel):成員集合、方法、參數逐項;走查窗只在雙方都釘住時才比 */
function mgSameSel(o, members, alloc, params) {
  if (!o || typeof o !== "object" || !Array.isArray(o.members)) return false;
  const a = o.members.map(String).sort(), b = members.slice().sort();
  if (a.length !== b.length || a.some((x, i) => x !== b[i])) return false;
  if (mgNormAlloc(o.allocator) !== alloc) return false;
  const p = o.params && typeof o.params === "object" ? o.params : {};
  const mine = params.lookback, theirs = typeof p.lookback === "number" ? p.lookback : typeof o.lookback === "number" ? o.lookback : null;
  if (typeof mine === "number" && theirs !== null && mine !== theirs) return false;
  return Object.keys(params).every((k) => {
    if (k === "lookback") return true;
    const x = params[k], y = p[k];
    return typeof x === "number" ? typeof y !== "boolean" && Math.abs(Number(y) - x) < 1e-9 : y === x;
  });
}
// 回測腳本的資料不足(log 尾,可能混 stdout;不 anchor 行首)→ 歷史天數 N;認不得 null
function mgShortDaysOf(err) { const m = MG_SHORT_RE.exec(String(err || "")); return m ? parseInt(m[1], 10) : null; }
function mgErrLine(e) { const s = String(e == null ? "" : e).split("\n").filter((x) => x.trim()); return (s[s.length - 1] || "").slice(0, 300); }
// 配置 %:整數就整數,非整數留 1 位
function mgWeightPct(w) {
  if (typeof w !== "number" || !isFinite(w)) return null;
  const p = w * 100;
  return Math.abs(p - Math.round(p)) < 0.05 ? String(Math.round(p)) : p.toFixed(1);
}
/* 部位大小只放用戶填的值(Wei 11-01):沒填就是 null(method 也是),不用算出來的數字代填;填過之後成員、報告、幣別怎麼變都原樣。
   fundCcy = 本金填下去時的幣別,之後一律照這個幣別顯示,算各區金額才換匯。沒記幣別的舊數字當成沒填:猜成顯示幣別的話,換個顯示幣建議金額就差約 32 倍。
   fundAsk = 這份存檔有過沒記幣別的本金:表上兩種幣以上時不替他選單位(mgFundAskCcy)。只有這種人才有這一欄,重填後也留著 */
function mpsSizingClean(v) {
  const out = { fund: null, fundCcy: null, method: null, target: { vol: null, mdd: null, lev: null } };
  if (!v || typeof v !== "object") return out;
  const pos = (x) => (typeof x === "number" && isFinite(x) && x > 0 ? x : null);
  out.fund = pos(v.fund);
  if (out.fund !== null && typeof v.fundCcy === "string" && /^[A-Z]{2,8}$/.test(v.fundCcy)) out.fundCcy = v.fundCcy;
  if (MPS_METHODS.indexOf(v.method) >= 0) out.method = v.method;
  const tg = v.target && typeof v.target === "object" ? v.target : {};
  MPS_METHODS.forEach((m) => { out.target[m] = pos(tg[m]); });
  if ((out.fund !== null && !out.fundCcy) || v.fundAsk === true) out.fundAsk = true;
  if (!out.fundCcy) out.fund = null;
  return out;
}
// proposal.port_returns.r:按目前權重的組合日報酬(小數、沒乘槓桿);不完整 = null(最大回撤算不出來)
function mpsSeriesOf(prop) {
  const pr = prop && prop.port_returns, r = pr && typeof pr === "object" ? pr.r : null;
  if (!Array.isArray(r) || r.length < 2) return null;
  return r.every((x) => typeof x === "number" && isFinite(x)) ? r : null;
}
// 槓桿 L 下逐日複利的最大回撤(%):不用「1× 回撤 × L」線性估;某天淨值歸零以下 = 100(爆倉)
function mpsMddAt(L, series) {
  let eq = 1, pk = 1, dd = 0;
  for (let i = 0; i < series.length; i++) {
    eq *= 1 + L * series[i];
    if (eq <= 0) return 100;
    if (eq > pk) pk = eq; else if (1 - eq / pk > dd) dd = 1 - eq / pk;
  }
  return dd * 100;
}
// 反推:最大回撤 = target 的槓桿(二分;回撤隨槓桿單調變深)。到上限都達不到、或序列沒有回撤 → null
function mpsSolveLev(target, series) {
  if (!(target > 0) || !series || !(mpsMddAt(1, series) > 0)) return null;
  let hi = 1;
  while (mpsMddAt(hi, series) < target) { hi *= 2; if (hi > MPS_SOLVE_LEV_MAX) return null; }
  let lo = 0;
  for (let i = 0; i < 60; i++) { const mid = (lo + hi) / 2; if (mpsMddAt(mid, series) < target) lo = mid; else hi = mid; }
  return (lo + hi) / 2;
}
function mpsHistVolOf(prop) {
  const p = prop || {}, v = typeof p.ann_vol_pct === "number" ? p.ann_vol_pct : typeof p.ann_volatility_pct === "number" ? p.ann_volatility_pct : null;
  return typeof v === "number" && isFinite(v) && v > 0 ? v : null;
}
// 波動是 0 = 近 90 天(manager VOL_WINDOW)沒有波動資料;欄位不在是舊提案,不能講成這句
function mpsVolIsZero(prop) { const p = prop || {}; return p.ann_vol_pct === 0 || p.ann_volatility_pct === 0; }
// 部位大小的隱含槓桿:目標波動 = 目標 ÷ 歷史波動;最大回撤 = 反推;固定槓桿 = 本身。沒選方法、沒填目標、選的方法算不出來都是 null,不換別的方法代算
function mpsLevFor(s, prop) {
  const m = s.method, tg = m ? s.target[m] : null;
  if (tg === null) return null;
  if (m === "lev") return tg;
  if (m === "vol") { const h = mpsHistVolOf(prop); return h === null ? null : tg / h; }
  return mpsSolveLev(tg, mpsSeriesOf(prop));
}
// 部位大小算不出金額時缺什麼 → 字串 key;算得出來 = null。noSeriesKey = 最大回撤沒序列時的原因句(依主機新舊,由呼叫端判)
function mpsSizeGap(s, prop, noSeriesKey) {
  const m = s.method, tg = m ? s.target[m] : null;
  if (m === null || tg === null) return s.fund === null ? "mg.needSize" : m === null ? "mg.needMethod" : "mg.needTarget";
  if (mpsLevFor(s, prop) === null) return m !== "mdd" ? (mpsVolIsZero(prop) ? "sz.noVol" : "mg.sizeNoHist") : mpsSeriesOf(prop) ? "mg.sizeNoSolve" : noSeriesKey;
  return s.fund === null ? "mg.needFund" : null;
}
// random_benchmark → 各指標「贏過」的顯示字(取整);欄位不在(舊 workspace)= null、那格不畫
// 兩位小數、負號用 U+2212;先取整再判正負,-0.004 寫 0.00 不寫 −0.00
function mgSharpeText(x) {
  if (typeof x !== "number" || !isFinite(x)) return null;
  const v = Number(x.toFixed(2));
  return (v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(2);
}
// 報酬／回撤的百分比:同樣先取到兩位再判正負與上色,0.004 寫 0.00%、不帶 + / −、不上色。回 { s: 顯示字, v: 取整後的值 },壞值 null
function mgPctText(x) {
  if (typeof x !== "number" || !isFinite(x)) return null;
  const v = Number(x.toFixed(2));
  return { s: (v > 0 ? "+" : v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(2) + "%", v };
}
function mgBeatsOf(rb) {
  const f = (v) => (typeof v === "number" && isFinite(v) ? Math.round(v) + "%" : null);
  return { ret: f(rb && rb.managed_beats_pct_total_return), sharpe: f(rb && rb.managed_beats_pct_sharpe), mdd: f(rb && rb.managed_beats_pct_max_drawdown) };
}
/* 認 job 本身、不比時間(同網頁):finished_at 是主機的時鐘,連雲端主機時跟這台電腦差幾分鐘,主機快會把上一次的結果當成這次跑完、
   主機慢會把這次跑完的卡在跑中面板到逾時。started_at 是整數秒,同一秒起兩個 job 靠 pid 分;沒有 job = null */
function mgJobKey(j) { return j ? JSON.stringify([j.started_at === undefined ? null : j.started_at, j.pid === undefined ? null : j.pid]) : null; }
/* ── 純邏輯到此 ─────────────────────────────────────────────── */

/* ── 頁面殼:開／關、分頁、霧 ───────────────────────────────── */
const PO_TABS = ["cfg", "opt"];
async function poOpen(tab, focus) {
  const S = TR; if (!(S.open && S.view === "po")) trPoLeft(S);   // 從別頁回來:念過的那一句收掉
  if (S.env === "local") await stratSelect(null); else if (typeof rpCloudSelect === "function") await rpCloudSelect(null);
  if (typeof libLeave === "function") libLeave(S.env);
  if (typeof rptLeave === "function") rptLeave(S.env);
  S.open = true; S.view = "po";
  if (tab) S.poTab = tab;
  if (S !== TR_BAGS[ENV.cur]) return;   // 等的時候切走了:只記下這一邊是開著的
  S.sig = {};
  envShowMain();
  trackFeature("portfolio_open");
  if (S.poTab === "cfg") trSigAsk(S, trNames());
  trPaint();
  if (focus) $("po-h").focus();
  trPollSoon(0);
}
/* ── 策略頁頭的動作槽(spec strategy-page-autotrade-2026-10-31;handoff.js hoPaint 畫,狀態表 SP_HEAD／spHead 在 handoff.js 的純邏輯段)──
   一律以正在看的那一支判,不看 main_market。兩個視角同一套:這台電腦讀 RP + 本機那一袋,雲端讀 RPC + 雲端那一袋。
   寫入只有一條路(金額框 trCfOpen → amounts);連接框、啟動框都是現成的,這裡只決定什麼時候開 */
/* 這支的市場(鈕字與走法):crypto 加密(含 NVDAUSDT 那種股票永續)／txf 台指期(含個股期貨)／tw 台股／us 美股純代號／fx 外匯(只能回測)。
   先看策略本身的市場(本機 strategy_kinds、雲端清單 srcMarket),讀不到才看標的。不用 x.twd(混了加密也 true)、不用 trPaperTw(那是鎖) */
function spMarket(r, name, d) {
  const m = trSrcMarket(r, name), x = (Array.isArray(TR.list) ? TR.list : []).find((y) => y.name === name) || {};
  const sym = String(x.symbol || (d && d.symbol) || "").trim().toUpperCase();
  if (m === "us_stock") return trUsNoAuto(r, sym, [name]) ? "us" : "crypto";
  if (m === "forex") return "fx";
  if (m === "tw_stock") return "tw";
  if (m === "tw_index_futures" || m === "tw_stock_futures") return "txf";
  if (m) return "crypto";
  if (trTxfSpec(sym)) return "txf";
  if (sym) return TR_TWD_RE.test(sym) ? "tw" : "crypto";
  return trAllTwd(x.universe && x.universe.length ? x.universe : trUniverse(d && d.code)) ? "tw" : "crypto";
}
/* 「連接中」:連接框按下送出(cxModalClose(true))那一刻開始等,旗標自己帶 at——不掛計時器(trPollSoon 會清掉 TRP.timer),
   每一輪輪詢拿 TR_CX_SAVED_MS 判,超時靠時間戳自然失效 */
function spCxOn(S, now) { const w = S.spCx; return !!w && typeof w.at === "number" && now - w.at < TR_CX_SAVED_MS; }
// 綁的那家下不了(spec §15-1):原因用這一支在選擇策略框那一列會出的那句;這一支本身不鎖(別支的問題、綁兩家)才退回通用那句
function spOffNote(S, name, r) {
  const rows = trPickRows(Array.isArray(S.list) ? S.list : [], [], r.can_trade_portfolio === true, trPoVenue() === PAPER && !trPaperTwOk(), trTwBroker(trPoVenue()), {}, trTwdVenueLock(trPoVenue()), trTwStockSelf(trPoVenue()));
  const n = (rows.find((y) => y.name === name) || {}).note;
  if (n === "twStockSelf") return { key: "tr.pick.twStockSelf" };
  if (n === "txf") return { key: "tr.pick.txf", vars: { venue: trTwVenueName(trPoVenue()) } };
  if (n === "twdVenue") return { key: "tr.pick.twdVenue", vars: { venue: trVenueLabel(trPoVenue(), true) } };
  if (n === "twd") return { key: "tr.pick.twd" };
  if (n === "typeC") return { key: S.env === "cloud" ? "tr.typeCHost" : "tr.typeC" };
  return { key: "tr.startOffNoAmt" };
}
/* 這一刻頁頭該是哪一態:收集 spHead 要的值(都在 trWith 裡讀那一袋)。回 spHead 的結果 + { name, env, market, paper };沒有策略頁可畫回 null */
function spView(cloud) {
  const S = TR_BAGS[cloud ? "cloud" : "local"], B = cloud ? RPC : RP;
  if (!B || !B.name || !B.data || B.data.pending) return null;
  /* 多帳戶:頁頭講的是策略組合正在看的那個帳戶(trPoAcct),整份判斷都在它的視圖上算;鈕動的、金額存的也是它。
     能一個帳戶一個帳戶動時(trScopeLayer,要用整機回報判),鈕照帳戶表那一列的 headAct,跟自動下單頁選了那個帳戶時同一顆;
     整機層的事(整台暫停、重開停住、下單程式全沒在跑)照舊走整台。剛新增、回報還沒帶到的帳戶:讀不到 */
  return trWith(S, () => {
    if (S.st && S.st.whole) { const l = S.st; S.st = l.whole; try { return spView(cloud); } finally { S.st = l; } }   // 帳戶範圍的框裡叫到的:換回整機回報再算
    const r0 = trReport(), id = trPoAcct(r0);
    if (!id) return spViewAt(S, B, cloud, null);
    const a = trAcctList(r0).find((x) => x.id === id && !x.derived) || null;
    // 那一列還說「還在交易」(trAcctStill):原本要先修連線的照舊,其餘跟頁首一樣給〔暫停下單〕
    const rv = a && trScopeLayer(r0) && !trAcctPend(a.id) ? trAcctRowView(S.st, a) : null, exit = !!rv && !!rv.still && TR_ACCT_EXITS.indexOf(rv.act) >= 0;
    const act0 = exit ? rv.act : a && trScopeLayer(r0) ? trAcctActNow(a, true) : null, act = act0 === "start" && trUbGateAcct(a) ? "none" : act0;   // 正在平倉後解除的帳戶不給啟動(同帳戶表那顆); 進視圖之前算:視圖裡 trScopeLayer 一律 false
    const whole = act ? null : trGoView(envHeadState(S.st, Date.now()), r0, S.pending, Date.now());   // 走整台時,鈕字與鎖照整台那顆(trGoClick 看的是整機回報)
    const still = act ? !exit && !!rv && !!rv.still : trHeadStill(envHeadState(S.st, Date.now()));
    // 別的帳戶正在用這支下單(判準同「自動下單中」記號,換到那個帳戶的視圖裡算):選到的帳戶沒在跑時講,免得看起來沒在跑又加一次(designer sp-head-account §2)
    const list = trAcctList(r0, (v) => trVenueLabel(v, true)).filter((x) => !x.derived);
    const others = a ? list.filter((x) => x.id !== id && x.bound !== false && !trAcctIdle(S.st, x) && trLensRun({ id: x.id }, () => trCfFiring(TR.st, trPendHere(trReport())) && trHasAccount(trReport()) && Number((trStored() || {})[B.name]) > 0, () => false)).map((x) => x.name) : [];
    const nm = list.length > 1 ? (list.find((x) => x.id === id) || {}).name || null : null;
    return trLensRun({ id }, () => spViewAt(S, B, cloud, { id, a, act, whole, back: !!a && trWholeGo(r0)(a), dead: trAcctIdle(S.st, a), nm, others, still }), () => spViewAt(S, B, cloud, { id, a: null, act: null }));
  });
}
// 帳戶表那一列寫「沒有在下單」(讀持倉滿 30 分讀不到、心跳停了)
function trAcctIdle(st, a) {
  return !!a && trAcctRowView(st, a).word === "unreach";
}
const SP_ACCT_ON = ["add", "locked", "setup", "setupWait", "fail", "off", "running", "acct", "start", "unsaved", "route", "toAuto", "noTrade"];
const SP_ACCT_FAIL = ["retest", "rekey", "relogin"];   // 帳戶那一列要用戶到設定處理的(trAcctExit)
/* ax = null(單帳戶)或 { id, a 帳戶那一列(null = 讀不到), act 那一列頁首的鈕(null = 走整台), whole 走整台時那顆的 trGoView, back 整台啟動時這個帳戶會不會跟著起來(同整台啟動框的篩法),
   dead 帳戶表那一列寫「沒有在下單」:頁頭照寫,不寫「自動下單中」,原因與處理在自動下單頁,
   nm 帳戶名(兩個帳戶以上才有), others 正在用這支下單的別的帳戶 } */
function spViewAt(S, B, cloud, ax) {
  const name = B.name, d = B.data, r = trReport(), now = Date.now(), state = envHeadState(S.st, now), pend = trPendHere(r), act = ax && ax.act;
  const market = spMarket(r, name, d), base = trBase(), configured = !!base && Number(base[name]) > 0;
  const ids = trVenueIds(r), hasAcct = trHasAccount(r) || !!ax, gv = trGoView(state, r, pend, now);
  const fires = trCfFiring(S.st, pend) && hasAcct;   // 同策略組合頁那個「自動下單中」的判準(trPoFires)
  // 讀不到:不知道現況、設定讀不到、存檔在途、雲端存完等回報、雲端停機、啟動／暫停在途與過場鎖、綁兩家(UI 綁不到,runtime 存了路由也是空的)
  const unread = state === "loading" || state === "unknown" || (cloud && !(S.st && S.st.alive)) || trCfgUnread(r) || trStored() === null
    || S.save === "saving" || (cloud && S.save === "sent") || (cloud && envCloudKind(S.st) === "stopped") || gv.locked || !!(ax && ax.whole && ax.whole.locked) || ids.length > 1 || (!!ax && !ax.a);
  const still = ax ? !!ax.still : trHeadStill(state);   // 頁首還說「還在交易」:主鈕是〔暫停下單〕(designer topbar-running §20.2)
  // 停著、期貨商登入又停了(同自動下單頁的主鈕):不放可按的〔啟動下單〕。能在這裡重新登入的走 fail 態指到「設定」;只能到網站的(看雲端的統一、群益)指到自動下單頁,原因在頁首那句
  const held = ax ? null : trHaltHeld(state, r), web = held ? !held.btn : act === "none" && !fires && S.env === "cloud" && (ax.id === "president" || trTwLoginHeld(r, ax.id));
  const idle = configured && !fires && !still && (web || act === "none" || act === "pause" || (ax && ax.back && ax.whole && ax.whole.key === "tr.stop"));   // 那個帳戶沒在下單、也沒有〔啟動下單〕可按(等它自己接回;整台那顆是〔暫停下單〕時也不拿來用)
  const row = configured ? null : trPickRows(Array.isArray(S.list) ? S.list : [], trNames(), !!r && r.can_trade_portfolio === true, trPoVenue() === PAPER && !trPaperTwOk(), trTwBroker(trPoVenue()), {}, trTwdVenueLock(trPoVenue())).find((y) => y.name === name);
  const setup = state === "setup" || act === "cont", routeDirty = !ax && hasAcct && !setup && ids.length === 1 && trRouteDirty(r);   // 多帳戶的路由由機器從分欄推,沒有要用戶存的
  /* 串接失敗、下單程式沒在跑(trFailStopped:讀帳失敗或金鑰被拒,同自動下單頁那一句的判準):fail 態,主鈕停用、說明行講自動下單頁那句,
     「設定」做成連結(到自動下單 › 設定分頁)。金鑰被拒排在鎖住／沒配之前(同 web:不會自己過去,先處理);讀帳失敗排在連接中之後 */
  // 多帳戶:金鑰被解除的帳戶也算,讀帳失敗但還在下單的不算(照出記號);幣安金鑰檢查(trKeyBad)只算原本那個幣安帳戶的,不拖別家下水
  const keyBad = trKeyBad(S.env) && (!ax || ax.id === "binance");
  const prog = !!ax && trRecRunningAcct(S.st, ax.id);   // prog:下單程式還在跑(只是暫停),不能講「下單程式沒在跑」
  const failStop = hasAcct && (!ax ? trFailStopped(state, r) : !!ax.a && ax.a.bound === false ? true : act ? SP_ACCT_FAIL.includes(act) && !fires
    : !!ax.a && (keyBad || trFailedIds(r).length > 0) && (state === "dead" || (state === "halted" && !trRecRunning(TR.st))));
  const usable = state === "unknown" ? !!(S.st && S.st.alive) : cloud ? envCloudKind(S.st) === "running" : trChannelUp(S.st);
  const x = { noBt: !d.stats, typeB: typeof xpIsTypeB === "function" && xpIsTypeB(d), market, unread, idle, dead: web || (!!ax && ax.dead), locked: !!(row && row.locked), configured,
    setup, presContinue: act === "cont" || setup && S.env === "local" && (ids[0] === "president" || CAPL_LOCAL_ON), connecting: spCxOn(S, now), hasAcct, routeDirty,
    failKey: failStop && keyBad, failRead: failStop || (!!held && !web), failNote: failStop || held ? { key: prog || held ? "sp.fail" : "cx.failStopped", go: "set" } : null,
    unsaved: routeDirty && trUnsaved(), zvOff: !still && !!gv.zv.off, firing: fires, toAuto: !!ax && !act && !ax.back, goKey: still ? "tr.stop" : act ? (act === "confirm" ? "tr.acct.btn" : "tr.start") : ax && ax.whole ? ax.whole.key : gv.key, goOff: !usable || (cloud && trDeaf(S.st) && (act ? act === "start" : (ax && ax.whole ? ax.whole.key : gv.key) === "tr.start")),   // 雲端通道斷線:排著的啟動會在恢復後執行,同自動下單頁停用
    offNote: gv.zv.off ? spOffNote(S, name, r || {}) : null, goNote: !still && !gv.zv.off && gv.zv.reason ? { key: gv.zv.reason, vars: gv.zv.book ? { n: trBookQty(gv.zv.book) } : null } : null };
  const v = spHead(x);
  /* 金額框主鈕寫不寫「加入並啟動下單」(spec add-then-start-0160 A-1):假設這支已經配了,頁頭會落在可按的〔啟動下單〕、而且不是暫停中。
     同一張表判,不另寫一套;存完接不接啟動框只看這個(spAfterSave) */
  if (v.st === "add") { const h = spHead(Object.assign({}, x, { configured: true }));
    v.addStart = h.st === "start" && !!h.btn && !h.btn.off && h.btn.key === "tr.start" && (trExecState(S.st) !== "halted" || trHaltUnbound(r)); }
  if (v.st === "route" && S.spErr) {
    v.note = { text: S.spErr, err: true };   // 〔儲存〕直送失敗:沒有框可重開,原因換在這一行(錯誤色,同框裡那句)
    if (S.spRej && S.spRej.code === "LOTS_REFILL") v.btn = { key: "po.addGo", kind: "out", act: "refill" };   // 金額要改成口數:再按〔儲存〕還是同一句,主鈕換成帶去改
  }
  if (S.spSaved && S.spSaved.name === name && now - S.spSaved.at < SP_SAVED_MS) v.saved = true;   // spSavedPaint:另一段畫,不蓋掉說明句
  /* 這次從金額框加進來、還沒開始下單(A-3):頁頭在〔啟動下單〕那一態才講;原因句(goNote)優先、啟動框開著時不講(框關掉才是給錯過的人看的)。
     換到別支或開始下單就收(離開策略頁在 poAddSync 收) */
  const ad = S.spAdded;
  if (ad && (ad.name !== name || v.st === "running")) S.spAdded = null;
  else if (ad && ad.show && !v.note && v.st === "start" && !still && $("del-scrim").hidden) v.note = { key: trExecState(S.st) === "halted" ? "sp.addedHalted" : "sp.addedIdle", ink: true };
  /* 按了啟動、關掉框之後才失敗(designer topbar-running §20.4 第 3 件):自動下單頁頁首那一句,原句照搬。先看這個帳戶自己的,沒有才看會帶到它的整台那次;
     還在等結果的、框開著的(框裡已經講了)不出。讀的就是頁首那一份,再按一次、啟動成功就一起收掉。主機連不上時鈕讀不到,那句照寫 */
  const sf = still || !$("del-scrim").hidden || S.pending || (ax && trSlot(S, ax.id)) ? "" : spStartFail(S, ax, v.st);
  if (sf) v.note = { text: sf, err: true, plain: true };
  // 動作槽最左邊的帳戶名:鈕動的是整台時寫「全部帳戶」;不能下單、讀不到的不寫。說明下一行的另一句見 spView
  const whole = !act && !trStartOne(r) && (v.st === "start" || v.st === "acct"), oth = ax && ax.others && !["none", "us", "fx", "running"].includes(v.st) ? ax.others : [];
  v.acctName = ax && ax.nm && SP_ACCT_ON.includes(v.st) ? (whole ? t("macct.all") : ax.nm) : null;
  v.other = !oth.length ? null : oth.length === 1 ? t("sp.otherOne", { name: oth[0] }) : t("sp.otherMany", { n: oth.length });
  return Object.assign(v, { name, env: S.env, market, paper: v.mark ? trCfPaperOnly() : null }, ax ? { acct: ax.id, acctAct: act, halted: trExecState(S.st) === "halted" } : null);
}
function spStartFail(S, ax, st) {
  if (["start", "acct", "unread"].indexOf(st) < 0) return "";
  const a = ax ? trWholeAcct(S, ax.id) : null, e = ax ? trAcctSay(S, ax.id) : null, own = e && e.want === "running" ? trStopText(e, e.text, a) : "";
  const whole = S.alertSrc !== "cmd" || S.alertWant !== "running" ? "" : S.alertPress ? trStopText(S.alertPress, S.alertText, a) : S.alertText;   // 取字同頁首 trHeadAlert
  return own || (!ax || trWholeStartIn(ax.a) ? whole : "");   // 帳戶沒有自己的句子:整台那次啟動會帶到它才寫整台那句
}
// 說明下一行(#rp-ho-note,同送上雲端回報那一格):整句原因;句子裡的「策略組合」做成文字鈕(同自動下單頁的原因行)
function spPaintNote(note) {
  const n = $("rp-ho-note"); if (!n) return;
  n.textContent = ""; n.hidden = !note; n.classList.remove("err", "ink"); if (!note) return;
  n.classList.toggle("err", !!note.err); n.classList.toggle("ink", !!note.ink);
  // 句子裡的「策略組合」做成連結;sp.unsaved 不做(旁邊就是〔到策略組合〕,同一個地方不給兩個入口);剛加進去那句(ink)講現況,不給入口
  const text = note.text != null ? note.text : t(note.key, note.vars || undefined), word = t("po.nav"), at = note.text != null || note.key === "sp.unsaved" || note.ink ? -1 : text.toLowerCase().indexOf(word.toLowerCase());
  // fail 態:句子裡的「設定」做成連結,到自動下單 › 設定分頁(帳戶與金鑰在那裡)
  if (note.go === "set") { const w = t("tr.tab.set"), i = text.indexOf(w);
    const g = trEl("button", "btn-quiet", w); g.type = "button"; g.addEventListener("click", () => trOpen("set"));
    if (i >= 0) n.append(text.slice(0, i), g, text.slice(i + w.length)); else n.append(text, " ", g);
    return; }
  // 團隊主機的拒收(讀不到存檔版本、版本衝突):句子講「重新載入後再改」,旁邊就要有〔重新載入〕(同儲存列與確認框,renderer/team.js teamErrBtn)。
  // 這裡沒有框可重開,不給〔強制放開〕(again = null)
  if (note.err && !note.plain && note.text != null && typeof teamErrBtn === "function") {
    const rb = teamErrBtn(note.text, null, () => { TR_BAGS.cloud.spErr = null; trTeamReload(); if (typeof hoPaint === "function") hoPaint(); });
    if (rb) { n.append(text, " ", rb); return; }
  }
  if (at < 0) { n.textContent = text; return; }
  const a = trEl("button", "btn-quiet", text.slice(at, at + word.length)); a.type = "button"; a.addEventListener("click", () => poOpen("cfg", true));
  n.append(text.slice(0, at), a, text.slice(at + word.length));
}
// 接在原因句後面的另一句(別的帳戶正在用這支下單)
function spPaintOther(text) {
  const n = $("rp-ho-note"); if (!n || !text) return;
  n.append((n.hidden || LANG === "zh" ? "" : " ") + text); n.hidden = false;
}
// 放不下時先縮帳戶名(到 48),再縮策略名
function spAcctFit() {
  const x = document.querySelector("#rp-act .sp-acct"), n = $("rp-name"); if (!x || !n) return;
  x.style.maxWidth = ""; if (x.parentElement.getBoundingClientRect().top >= n.getBoundingClientRect().bottom) return;   // 動作槽自己一列:縮了也幫不到策略名
  const over = n.scrollWidth - n.clientWidth;
  if (over > 0) x.style.maxWidth = Math.max(48, Math.floor(x.getBoundingClientRect().width - over)) + "px";
}
if (typeof ResizeObserver === "function" && typeof document !== "undefined" && document.getElementById("rp-act")) new ResizeObserver(spAcctFit).observe(document.getElementById("rp-act").parentElement);
function spPaintSaved(on) { const n = $("rp-saved"); if (!n) return; n.hidden = !on; n.textContent = on ? t("tr.saved") : ""; }
// 狀態詞／記號／主鈕。主鈕節點沿用(keep):確認框、連接框關掉要把焦點還給它
function spPaintAct(act, v, keep) {
  if (v.acctName) { const a = trEl("span", "rp-status sp-acct", v.acctName); a.title = v.acctName; act.appendChild(a); }
  if (v.word) {
    const w = trEl("span", "rp-status", t(v.word));
    // 原因句:title 給滑鼠、aria-describedby 給讀屏(同一句),可聚焦才鍵盤看得到;不另在說明行放一句(canon strategy-report › 狀態詞)
    if (v.tip) { const d = trEl("span", "sr-only", t(v.tip)); d.id = "rp-status-why"; w.classList.add("has-tip"); w.tabIndex = 0; w.title = t(v.tip); w.setAttribute("aria-describedby", d.id); act.append(w, d); }
    else act.appendChild(w);
  }
  if (v.mark) act.appendChild(trEl("span", "mode " + (v.paper ? "paper" : "real"), t("po.live", { mode: t(v.paper ? "tr.mode.paper" : "tr.mode.real") })));
  if (!v.btn) return;
  const b = keep || trEl("button", "");
  if (!keep) { b.type = "button"; b.id = "rp-go"; b.addEventListener("click", () => spGo(b)); }
  b.className = v.btn.kind === "link" ? "btn-quiet hit44sq sp-idle" : v.btn.kind === "out" ? "btn-out" : "btn-fill"; trGoFace(b, t(v.btn.key), v.btn.key === "tr.start" && v.btn.kind !== "link" ? "start" : ""); b.disabled = !!v.btn.off;
  b.dataset.act = v.btn.act || ""; b.dataset.name = v.name;
  act.appendChild(b);
}
// 〔啟動下單〕／〔確認帳戶〕:頁頭講的是哪個帳戶就動哪個(spView);整台的照舊走 trGoClick。回 "start" = 開了啟動框那一條
function spStart(v, b) {
  if (!v.acctAct) return trGoClick(b);
  trAcctAct(v.acct, v.acctAct, b);
  return v.acctAct;
}
// 按主鈕:按下去那一刻再判一次(輪詢可能剛換了態),照新的那一態做
async function spGo(b) {
  const S = TR_BAGS[ENV.cur]; if (S !== TR || b.disabled) return;
  const v = spView(ENV.cur === "cloud"); if (!v || !v.btn || v.btn.off || v.name !== b.dataset.name) return;
  const act = v.btn.act;
  if (act === "amt") return spAmt(S, v, b);
  if (act === "pick") return trZGo("pick", b);   // 鎖住:不開金額框,到選擇策略框,原因在那一列(同 poAdd)
  if (act === "cx") return spCxOpen(S, b, v.name);
  if (act === "go") { if (spStart(v, b) === "start") trackFeature("sp_start_opened"); return; }
  if (act === "route") return spRoute(S, b);
  if (act === "refill") return trZGo("amt", b, S.spRej.names);
  if (act === "po") return poOpen("cfg", true);
  if (act === "tr") return trOpen();
  if (act === "pres") return cxModalOpen(b, v.acct ? trAcctVenue(v.acct) : trVenueIds(trReport())[0]);   // 同 #tr-pres-continue
}
/* 〔自動下單〕／〔加到策略組合〕:開有輸入格的金額框(trCfOpen o.input)。清單先重讀(剛裝好的那支才找得到;鎖不鎖、標的與幣別都看它),
   讀完再判一次鎖。框腳「到策略組合」= 關框、把已填的金額帶成草稿(poAdd);台股沒有這顆 */
async function spAmt(S, v, b) {
  if (S.env === "local") { try { await trLoadStrategies(S); S.listLoaded = true; } catch (_) { } }
  if (S !== TR_BAGS[ENV.cur] || S !== TR) return;
  const now = spView(S.env === "cloud"); if (!now || now.name !== v.name) return;
  if (now.st === "locked") return trZGo("pick", b);
  if (now.st !== "add") return;
  // 多帳戶:不開金額框,帶去策略組合(那裡一次一個帳戶、頁首寫著帳戶名),同網頁 spAmtBox 的 pfMulti 那條;策略頁不知道要存哪個帳戶
  if (trMulti(trReport())) return spToPo(S, v.name, null);
  trSigAsk(S, [v.name]);
  const name = v.name, tw = v.market === "tw", base = trBase() || {}, x = TR.list.find((y) => y.name === name) || {}, cloud = S.env === "cloud", head0 = spHeadSig(now);
  trCfOpen({ stored: base, opener: b, from: "sp", track: tw ? "po_add_saved" : "sp_amt_saved", oosFail: spOosFail(cloud ? RPC : RP, name),
    input: { name, initial: Number(base[name]) > 0 ? trFmt(Number(base[name])) : "", kind: trRowTxfNew(name) ? "lots" : "amount", oneLeg: !tw && !x.portfolio, tw, addStart: !!now.addStart },
    toPo: tw ? null : (amt, ct, raw) => spToPo(S, name, amt, ct, raw), onSaved: (_s, _st, chain) => { spAfterSave(S, name, v.market, chain); spSavedPaint(S, name, head0); } });
  if (TR_CF.cur && TR_CF.cur.ctx === delCtx && !$("del-scrim").hidden) trackFeature(tw ? "po_add" : "sp_auto_open");
}
// 頁首動作槽「看起來是哪一態」:存完跟存前一樣才需要另外講「已儲存」
function spHeadSig(v) { return v ? JSON.stringify([v.st, v.word, v.btn && v.btn.key, v.mark, v.paper, v.acctName]) : ""; }
/* 存完當場重畫頁首(暫停中變〔啟動下單〕、在跑換記號),重畫後的狀態本身就是回饋;頁首什麼都沒變(例如在跑時只改金額)才講「已儲存」4 秒
   (spec p3-0160 §4b;電腦版沒有 toast 元件。設計師裁定:接在說明句後面自成一段 role=status、--ink-2,不蓋掉說明句,收起不做動畫) */
function spSavedPaint(S, name, head0) {
  if (S !== TR_BAGS[ENV.cur] || typeof hoPaint !== "function" || $("rp").hidden) return;
  if (spHeadSig(spView(S.env === "cloud")) === head0) { S.spSaved = { name, at: Date.now() }; setTimeout(() => { if (S.spSaved && Date.now() - S.spSaved.at >= SP_SAVED_MS) { S.spSaved = null; if (!$("rp").hidden) hoPaint(); } }, SP_SAVED_MS); }
  hoPaint();
}
const SP_SAVED_MS = 4000;
/* 這支目前版的樣本外驗證有結果、而且落在門檻下(低於／遠低於);沒跑過、過時、無法判斷都不算(spec p3-0160 §4b) */
function spOosFail(B, name) {
  const W = (window.BlaveReport || {})._wf;
  if (!W || !B || B.name !== name || !B.data || !B.data.wf) return false;
  try { const w = W.sanitizeWf(B.data.wf, B.data.code); return !!w && !w.stale && ["far", "low"].indexOf(W.wfBand(w)) >= 0; } catch (_) { return false; }
}
/* 口數是照框裡那個合約填的,兩個一起帶過去、以框裡為準:ct = 框裡換的合約(null = 存著的那個,表上原本待換的那一筆也收掉)。
   換了合約但口數空著:跟在表上把那一格清空一樣(edits 0、raw ""),不留著舊的口數去配新合約。
   口數是看不懂的字(amt = null):原字帶過去、那一格標紅(poAdd 的 bad),改好之前存不了 */
async function spToPo(S, name, amt, ct, raw) {
  if (S !== TR_BAGS[ENV.cur]) return;
  const filled = amt != null && amt > 0;
  if (filled || ct) {
    S.edits[name] = filled ? amt : 0;
    if (filled) { if (S.raw) delete S.raw[name]; } else (S.raw = S.raw || {})[name] = amt == null ? raw : "";
    if (ct) S.ct.edits[name] = ct; else delete S.ct.edits[name];
    delete S.ct.basis[name];
  }
  await poAdd(S, name, false, !!ct && amt == null);
}
/* 存成功之後(spec §2、§4):統一開通中 → 自動下單頁(主鈕是「繼續」);沒綁帳戶 → 台股到策略組合看目標持股、其他接連接框
   (那一刻重讀 venue;連接中不再開一個要他再填一次金鑰)。chain = 按下去的主鈕寫的是「加入並啟動下單」(trCfOpen 回報,spec add-then-start-0160 A-2):
   模擬、真錢都接著開啟動框(spGoCheck 的守門照舊);鈕上沒講就不開 */
function spAfterSave(S, name, market, chain) {
  if (S !== TR_BAGS[ENV.cur]) return;
  S.spAdded = { name, show: !chain };
  trWith(S, () => {
    const r = trReport(), now = Date.now();
    if (envHeadState(S.st, now) === "setup") { trOpen(); return; }
    if (!trVenueIds(r).length) {
      if (market === "tw") { poOpen("cfg"); return; }
      if (!spCxOn(S, now)) spCxOpen(S, $("rp-go"), name);
      return;
    }
    if (chain && !trCfFiring(S.st, S.pending)) { S.spGo = { name, at: now, chain: true }; spGoCheck(S); }
    else S.spAdded.show = true;
  });
}
// 啟動框關掉(啟動框的 onCancel,trade.js):剛加進去那句要當場出,不等下一輪輪詢
function spStartClosed() { if (typeof hoPaint === "function" && !$("rp").hidden) hoPaint(); }
// 接連接框:只有這一刻沒綁任何帳戶才開(這條路不換綁,spec §7-1)。連接框送出那一下開始「連接中」,爆發輪詢縮短等待
function spCxOpen(S, b, name) {
  if (S !== TR_BAGS[ENV.cur] || trWith(S, () => trVenueIds(trReport()).length > 0)) return;
  cxModalOpen(b, undefined, () => { S.spCx = { name, at: Date.now() }; ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_BURST_MS, TR_BURST_MAX_MS); });
  if (!$("cx-scrim").hidden) trackFeature("sp_cx_opened");
}
/* ── 配置頁〔連接帳戶〕之後:自動存一次、再開啟動框(spec connect-autosave-2026-12-15 §2;Wei 12-16 裁示)──
   記號 S.cfgAuto = { phase, at, sent }:只有從配置頁有草稿時的〔連接帳戶〕開、而且連接框真的收下金鑰(cxModalClose(true))才排;
   不設時間上限,離開這頁、改了表、連接失敗就清掉。phase:save 等收下金鑰後的第一份回報 → saving 送出中 → start 等能開啟動框。
   cfgAutoNext 是純判斷(測試直接跑):x = 這一輪的事實;回 { act: wait|save|open|drop, ev: 要記的 feature 名或 null } */
const CFG_AUTO_FEATURE = { cfg_as_ok: "cfg_as_ok", cfg_as_refused: "cfg_as_refused", cfg_as_busy: "cfg_as_busy", cfg_as_skip: "cfg_as_skip",
  cfg_start_open: "cfg_start_open", cfg_start_left: "cfg_start_left", cfg_start_edit: "cfg_start_edit", cfg_start_stuck: "cfg_start_stuck", cfg_start_nogo: "cfg_start_nogo" };
function cfgAutoNext(w, x) {
  const wait = { act: "wait", ev: null }, drop = (ev) => ({ act: "drop", ev });
  if (!w || w.phase === "saving") return wait;
  if (w.phase === "save") {
    if (!x.here || x.multi) return drop("cfg_as_skip");
    if (!x.bound) return wait;                     // 回報的 save_routing.bound 還沒有這一家
    if (!x.draft) return drop(null);               // 那一刻草稿已經不在(自己存了、還原了):不送
    if (x.modal || x.typing) return wait;
    // 機器沒有 if_idle(舊 runtime)、對帳器活著或判不出、重開沒確認停住、草稿會平掉帳上可能還有的部位(啟動框不列那筆賣單)、
    // 草稿新增的策略是 Type B 或判不出型別(新選入就會被機器背景跑一次,spec R3):退回一般儲存
    if (!x.ifIdle || !x.fresh || x.recAlive || x.unconfirmed || x.closesHeld || x.addsTypeB) return drop("cfg_as_skip");
    return { act: "save", ev: null };
  }
  // 順序照 spec §11-3:離開 → 連接失敗 → 回報不是剛存的那份 → 改了表 → 頁首主鈕
  if (!x.here) return drop("cfg_start_left");
  if (x.failed) return drop("cfg_start_stuck");
  // 回報還沒帶回剛存的金額:存檔還在等回報(ack 之後還沒有新的一份)就等;等到了還不是那份(別處改了金額)就放掉(§11-2)
  if (!x.applied) return x.saving ? wait : drop("cfg_start_nogo");
  if (x.draft) return drop("cfg_start_edit");
  if (x.unconfirmed) return drop("cfg_start_nogo");   // 等的時候機器重開過、沒確認停住:頁首主鈕是暫停那一側,不自動開
  // 第一次讀帳回來、沒有過場與別的框、焦點不在金額格、對話框沒有正在打的字(§11-7),才判得出頁首主鈕
  if (x.modal || x.typing || x.chatting || x.pending || x.firstRead || x.settling) return wait;
  return x.goKey === "po.goIdle" || x.goKey === "po.goHalt" ? { act: "open", ev: null } : drop("cfg_start_nogo");
}
function cfgAutoArm(S, venue) {
  S.cfgAuto = { phase: "save", at: Date.now(), venue: typeof venue === "string" && venue ? venue : null, sent: null };
  ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_BURST_MS, TR_BURST_MAX_MS);
}
/* 券商(群益本機、統一、永豐)開通完成那一下本來會帶人到自動下單頁(trOpen):從配置頁有草稿時的〔連接帳戶〕連的就留在配置頁,
   自動儲存與開啟動框照同一條路接著走(Wei 12-16:券商這版也要自動存;留在原頁比「帶記號去交易頁再回來接續」少一次換頁、記號不必跨頁)。
   開通流程裡的確認(永豐模擬單、群益憑證、統一第一次真錢的 presFirstGate)都在這之前或在啟動框裡,照走 */
function cfgAutoStay() {
  const S = TR_BAGS.local, w = S.cfgAuto;
  return ENV.cur === "local" && !!w && w.phase === "save" && S.open && S.view === "po" && S.poTab === "cfg";
}
// 連接框收下金鑰、人留在配置頁:焦點落儲存列的主鈕(〔儲存〕或〔到自動下單啟動〕),重畫時 trPosFocusBack 照 data-fk 接回;沒有就回頁標題
function cfgAutoFocusBar() {
  const box = $("po-cfg"), b = box && box.querySelector('.pf-savebar [data-fk="save"], .pf-savebar [data-fk="go-start"]');
  (b && !b.disabled ? b : $("po-h")).focus();
}
// 這一輪的事實(trPoll 借 trWith 在本機那一袋跑)
function cfgAutoFacts(S, w) {
  const r = trReport() || {}, st = S.st, sr = trSaveRouting(r), stored = trStored() || {}, a = document.activeElement;
  const cur = trSendAmounts(S.env, trNames(), stored, S.edits, trListNames()), state = envHeadState(st, Date.now());
  const sent = w && w.sent, same = (x, y) => !!x && !!y && Object.keys(x).length === Object.keys(y).length && Object.keys(x).every((n) => Number(y[n]) === Number(x[n]));
  const sup = r.daemon && r.daemon.reconciler, hb = r.daemon && r.daemon.heartbeat_at;
  return {
    here: ENV.cur === "local" && S === TR_BAGS.local && S.open && S.view === "po" && S.poTab === "cfg",
    multi: trMulti(r),
    bound: !!sr && (w && w.venue ? sr.bound.indexOf(w.venue) >= 0 : sr.bound.length > 0),   // 收下的是哪一家,就等列出那一家的回報
    draft: trUnsaved(),
    modal: !!document.querySelector('[id$="-scrim"]:not([hidden])'),
    typing: !!a && !!a.classList && a.classList.contains("amt-in"),
    ifIdle: r.amounts_if_idle === true,
    fresh: !!(st && st.alive && st.report),
    recAlive: trRecRunning(st) || !!(r.reconciler && r.reconciler.alive) || !!(sup && sup.running === true),
    unconfirmed: trRestartUnconfirmed(r),
    // 換合約草稿會平舊合約:一律算(保守)
    closesHeld: trCtDirty(trNames()) || Object.keys(stored).some((n) => Number(stored[n]) > 0 && !(Number(cur[n]) > 0) && trStratHeld(n) !== false),
    // 新選入的策略:回報 strategy_kinds 說是 A／C 才算確定不是 Type B;讀不到型別一律當可能是
    addsTypeB: Object.keys(cur).some((n) => !(n in stored) && !["A", "C"].includes(((r.strategy_kinds || {})[n] || {}).type)),
    failed: trFailedIds(r).length > 0 || trKeyBad(S.env),
    pending: !!S.pending,
    firstRead: trFirstReadPending(r),
    applied: same(sent, stored),
    // 存檔還在等回報:ack 之後還沒有一份比它晚 1 秒以上才建的回報(daemon.heartbeat_at 是整數秒;本機 ack 後會立刻重建一份,之後每 15 秒)。
    // 舊狀態檔沒有這欄就等 30 秒
    saving: !!(w && w.ackAt) && (typeof hb === "number" ? hb * 1000 <= w.ackAt + 1000 : Date.now() - w.ackAt < 30000),
    // 對話框正在組字,或焦點在對話框裡而且有沒送出的字(§11-7):啟動框不搶焦點
    chatting: (typeof taComposing === "function" && taComposing()) || (!!a && a.id === "ta" && String(a.value || "").trim() !== ""),
    settling: ["loading", "unknown", "setup", "noaccount"].indexOf(state) >= 0,
    goKey: trCfgGoKey(trCfgUnread(r)),
  };
}
function cfgAutoCheck() {
  const S = TR, w = S.cfgAuto; if (!w) return;
  if (S.env !== "local") { S.cfgAuto = null; return; }
  let v;
  try { v = cfgAutoNext(w, cfgAutoFacts(S, w)); } catch (_) { S.cfgAuto = null; return; }   // 判斷出錯:放掉記號、退回一般儲存,不能卡住這一輪輪詢的重畫
  if (v.act === "drop") { S.cfgAuto = null; if (v.ev) trackFeature(CFG_AUTO_FEATURE[v.ev]); return; }
  if (v.act === "save") { cfgAutoSave(S, w); return; }
  if (v.act === "open") { S.cfgAuto = null; trackFeature(trGoClick(cfgAutoOpener(S)) === "start" ? "cfg_start_open" : "cfg_start_nogo"); }
}
/* 自動開的框沒有觸發控件:取消後焦點落在儲存列的〔到自動下單啟動〕(spec §11-6,canon buttons 取下一個能按的鈕)。
   「已儲存」那幾秒還沒有這顆:先收掉那一句、儲存列重畫,再放焦點;找不到才回頁標題。confirmBox 只叫 opener 的 isConnected 與 focus */
function cfgAutoOpener(S) {
  return { isConnected: true, focus() {
    if (S.save === "saved") { S.save = null; S.sig.cfg = null; if (TR === S) poPaintCfg(); }
    const box = $("po-cfg"), b = box && box.querySelector('[data-fk="go-start"]');
    // 焦點是程式帶過去的:掛 is-auto-focus 畫同全域 :focus-visible 的圈,失焦就拿掉(canon interaction.md;同 library.js libOwnedTry)
    if (b && !b.disabled) { b.classList.add("is-auto-focus"); b.addEventListener("blur", () => b.classList.remove("is-auto-focus"), { once: true }); b.focus({ focusVisible: true }); }
    else $("po-h").focus();
  } };
}
// 走 trCfOpen 同一條送出路徑(o.auto:不出框、帶 if_idle);先跑一次每一格的離開欄位驗證,有看不懂的就不存
function cfgAutoSave(S, w) {
  (S.cfgSettles || []).forEach((f) => f());
  if (Object.keys(S.bad).length) { S.cfgAuto = null; trackFeature("cfg_as_skip"); return; }
  w.phase = "saving";
  let ended = false;
  const end = (ev, next) => { if (ended) return; ended = true; if (S.cfgAuto === w) S.cfgAuto = next; trackFeature(CFG_AUTO_FEATURE[ev]); };
  const how = trCfOpen({ names: trNames(), stored: trBase(), auto: true,
    onSaved: (sending) => end("cfg_as_ok", { phase: "start", at: Date.now(), ackAt: Date.now(), sent: Object.assign({}, sending) }),
    onFail: () => end("cfg_as_refused", null), onBusy: () => end("cfg_as_busy", null), onSkip: () => end("cfg_as_skip", null) });
  if (how !== "sent") end("cfg_as_skip", null);
}
/* 「有帳戶、沒路由」的〔儲存〕:同策略組合儲存列 routeDirty 那條出口。清單先載入(trCfOpen 的第一道是靜默早退);
   策略組合有任何沒存的草稿時這一態根本不出這顆(spView → sp.unsaved)。沒變動、沒 notes 就直送,有 notes 照開框;payload 是整份已存的 */
async function spRoute(S, b) {
  if (S.env === "local") { try { await trLoadStrategies(S); S.listLoaded = true; } catch (_) { } }
  if (S !== TR_BAGS[ENV.cur] || S !== TR || trUnsaved()) { if (typeof hoPaint === "function") hoPaint(); return; }
  S.spErr = null;
  if (trMulti(trReport())) return poOpen("cfg");   // 多帳戶:路由在 allocations、存要選帳戶,直接開策略組合(= 網頁 spRouteSave)
  trCfOpen({ names: trNamesOf(null), stored: trBase(), opener: b, from: "sp",
    onFail: (e, rej) => { S.spErr = e || t("tr.cmdFailed"); S.spRej = rej || null; if (typeof hoPaint === "function") hoPaint(); }, onSaved: () => { S.spErr = null; } });
}
/* 每一輪輪詢(trade.js trPoll,兩袋各跑一次、借 trWith):「連接中」等到了沒——等的是報告裡出現了帳戶(venue),不是 ack。
   venue 一出現就收掉連接中:路由齊了 = 已連接;路由空的(重綁,10-14 拍板不補路由)直接落「有帳戶、沒路由」,不必乾等 180 秒上限
   (spec §2-2 照 0.1.39 開發版實跑改;首綁的 _route_first_bind 跟 bind 在同一份報告就帶出路由,首綁不受影響)。
   超時就收掉,頁頭照那一刻的報告落「還沒連接帳戶」。接上、路由齊、而且是模擬沒在跑:排一個「開啟動框」 */
function spCxCheck() {
  const S = TR, now = Date.now(), w = S.spCx;
  if (w) {
    const r = trReport();
    if (!spCxOn(S, now)) S.spCx = null;
    else if (r && trHasAccount(r)) { S.spCx = null; if (trUnrouted(r).length === 0 && trCfPaperOnly() && !trPoFires()) S.spGo = { name: w.name, at: now }; }
  }
  spGoCheck(S);
}
/* 排著的「開啟動框」:人還在那一支的策略頁、沒有別的框開著、頁頭真的是〔啟動下單〕(路由齊、這家下得了)才開,走 trGoClick 同一套守門;
   在跑了就不開(記號出來就好);等不到(同連接中的上限)就放掉 */
function spGoCheck(S) {
  const g = S.spGo; if (!g) return;
  // 放掉(等太久、在跑、暫停中)或開過了:從金額框接過來的那一支,說明行改講「還沒開始下單」(A-3)
  const drop = () => { S.spGo = null; if (g.chain && S.spAdded && S.spAdded.name === g.name) S.spAdded.show = true; };
  if (Date.now() - g.at >= TR_CX_SAVED_MS) { drop(); return; }
  if (S !== TR_BAGS[ENV.cur] || $("rp").hidden || !$("del-scrim").hidden || !$("cx-scrim").hidden) return;
  const v = spView(S.env === "cloud"); if (!v || v.name !== g.name) return;
  if (v.st === "running") { drop(); return; }
  // 暫停中(HALT)不自動開:暫停是用戶自己的決定,不替他再問一次要不要恢復;〔啟動下單〕就在原位(設計稽核 sp-autotrade §4-2,Wei 照建議)。
  // 模擬首綁不會觸發 HALT,照開。解除連接那筆、第一次接真實帳戶時已經有自己排程的策略那筆(first bind)是機器自己掛的,
  // 不算用戶的決定:照樣接(用戶還要在框裡選、再按一次)
  const unbound = trHaltUnbound((S.st || {}).report);
  if (!unbound && (v.acct ? v.halted : trWith(S, () => trExecState(S.st)) === "halted")) { drop(); return; }
  if (v.st !== "start" || !v.btn || v.btn.off || v.btn.key !== "tr.start") return;
  drop();
  // 從金額框接著開的另記 sp_start_chained;sp_start_opened 只記按頁首鈕開的(spec add-then-start-0160 埋點)
  if (trWith(S, () => spStart(v, $("rp-go"))) === "start") { trackFeature(g.chain ? "sp_start_chained" : "sp_start_opened"); }
}
/* 按「加到策略組合」:只建草稿(同選擇策略框按確定,psApply)——這支勾進表、金額空著、游標在金額格,**不送任何指令寫設定**;
   不存就離開 = 組合沒變。唯一副作用:這支沒有最新那一根的預覽就請機器背景重算(stats_refresh,F2;同碼不定版),儲存框要它換算股數。
   選擇策略框會鎖住的(模擬交易的台股、只下台指期的券商、機器 lib 太舊的投資組合)不偷渡:跳過去打開選擇策略框,原因在那一列。
   0.1.39 起頁頭的主鈕改開金額框(spAmt),這支留給金額框腳的「到策略組合」 */
// 策略頁開著時,頁頭跟著輪詢的狀態換(trPoll 每輪叫;只有 spView 的結果變了才重畫頁首那一排)。這台電腦的清單沒載入過就先讀一次(鎖不鎖看它)
let PO_ADD_SIG = null;
function poAddSync() {
  if ($("rp").hidden) { PO_ADD_SIG = null; TR_BAGS.local.spAdded = null; TR_BAGS.cloud.spAdded = null; return; }
  const cloud = ENV.cur === "cloud", S = TR_BAGS[cloud ? "cloud" : "local"], B = cloud ? RPC : RP;
  if (!cloud && !S.listLoaded && !S.spListing) { S.spListing = true; trLoadStrategies(S).then(() => { S.listLoaded = true; }, () => {}).finally(() => { S.spListing = false; }); }
  const sig = JSON.stringify([cloud, LANG, B && B.name, spView(cloud)]);
  if (sig === PO_ADD_SIG) return;
  const first = PO_ADD_SIG === null; PO_ADD_SIG = sig;
  if (!first && typeof hoPaint === "function") hoPaint();
}
async function poAdd(S, name, inPo, bad) {
  if (S !== TR_BAGS[ENV.cur]) return;
  trackFeature(inPo ? "po_add_go" : "po_add");
  // 這台電腦的清單只在策略組合／自動下單頁開著時才跟著輪詢重讀:建草稿前一律重讀(剛裝好的那支才找得到;鎖不鎖、標的與幣別都看它)
  if (S.env === "local") { try { await trLoadStrategies(S); S.listLoaded = true; } catch (_) { } }
  if (S !== TR_BAGS[ENV.cur]) return;
  let locked = false;
  if (!inPo) trWith(S, () => {
    if (trPickOff()) return;
    const r = trReport() || {}, id = trPoAcct(r);
    // 草稿是加進策略組合那個帳戶的表:多帳戶時整機的設定只列得到原本那個帳戶的,少列的會被當成要移出
    // 照策略組合頁列的那一份算(trBase 看 view),鎖當成還沒在表裡判(= 網頁 pfAdd):這個帳戶跑不了、存著 0 的表上不列,當成在表裡的話按了什麼都不會發生
    const cur = () => { const names = trNames();
      return { names, base: trNamesOf(null), row: trPickRows(S.list, id ? [] : names, r.can_trade_portfolio === true, trPoVenue() === PAPER && !trPaperTwOk(), trTwBroker(trPoVenue()), {}, trTwdVenueLock(trPoVenue())).find((y) => y.name === name) }; };
    const view = S.view; if (id) S.view = "po";
    let c; try { c = cur(); } finally { S.view = view; }
    if (!c.row || c.row.locked) { locked = true; return; }
    const sel = new Set(c.names); sel.add(name);
    S.picked = trSetEq(sel, c.base) ? null : sel;
    if (S.save === "saved") { clearTimeout(S.saveTimer); S.save = null; }
    (S.a1 = S.a1 || new Set()).add(name);   // 存成功時記 po_add_saved
    if (S.raw && S.edits[name] == null) S.raw[name] = "";   // 金額空著(§1-2):等用戶填,存成 0 也照框走
    if (bad) S.bad[name] = true;   // 帶過來的原字看不懂:重畫時重驗、標紅(trAmountTable)
    if (S.flash) S.flash[name] = Date.now();
    const pv = trPvOf(r, name);
    if (trPvHost(r) && !(pv && pv.latest)) trPvRequest(S, name);
    trSigAsk(S, [name]);
  });
  await poOpen("cfg");
  if (TR !== S || S.view !== "po") return;
  S.sig.cfg = null; poPaintCfg();
  if (locked) { const pk = $("tr-pick"); if (pk && !pk.disabled) { psOpen(pk, null, S.env === "local"); return; } }   // 上面剛重讀過
  const inp = [...$("po-cfg").querySelectorAll(".amt-in")].find((y) => y.dataset.amt === name);
  if (inp && !inp.disabled && inp.offsetParent) inp.focus(); else $("po-h").focus();
}
// 歡迎頁③(welcome.js):到這一邊的策略組合頁、直接打開選擇策略框,不替用戶勾任何一支;焦點回來時落在頁上的〔選擇策略〕。
// amt = 已經勾了沒存或存了 0:不開框,焦點落在第一個金額格(同頁首〔設定金額〕trZGo)
async function poPick(amt) {
  const S = TR_BAGS[ENV.cur];
  await poOpen("cfg");
  if (TR !== S || S.view !== "po") return;
  if (amt) { trFocusFirstAmt(); return; }
  const pk = $("tr-pick");
  await psOpen(pk && pk.isConnected ? pk : null);
}
function poSetTab(tab, focus) {
  if (PO_TABS.indexOf(tab) < 0) return;
  TR.poTab = tab; TR.sig.cfg = null; TR.sig.opt = null;
  if (tab === "cfg") trSigAsk(TR, trNames());
  if (typeof ctMenuClose === "function") ctMenuClose(false);
  poPaint();
  if (focus) $("po-tab-" + tab).focus();
}
function poWire() {
  $("po-idle").addEventListener("click", () => trOpen());
  $("po-tabs").addEventListener("click", (e) => { const b = e.target.closest(".main-tab"); if (b) poSetTab(b.dataset.tab); });
  $("po-tabs").addEventListener("keydown", (e) => {
    const i = PO_TABS.indexOf(TR.poTab), j = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? PO_TABS.length - 1 : -1;
    if (j < 0 || j >= PO_TABS.length || j === i) return;
    e.preventDefault(); poSetTab(PO_TABS[j], true);
  });
  mgWire();
  const mgRedraw = () => { const m = TR.mg; if (m && TR.view === "po" && TR.poTab === "opt") { m.chartSig = null; mgDrawChart(); } };
  window.addEventListener("resize", mgRedraw);
  window.addEventListener("blave:theme", mgRedraw);
}
// 這一頁看的帳戶沒有金額、帳上也沒有 Blave 的部位:沒有在下單,頁首的記號只寫「真錢」／「模擬」(這時存金額就會送單,所以不收掉)
function trPoIdleAmt(id) {
  const r = trReport(); if (!id) return trNoAmounts(r) && !trAcctHeld(r);
  const a = trAcctList(r).find((x) => x.id === id); return !!a && trAcctRowView(TR.st, a).word === "noamt";
}
// trade.js trPaint 在 TR.view === "po" 時叫:分頁列等報告到了才出(載入態沒有分頁可看);兩個分頁各自畫
function poPaint() {
  if (!PO.wired) { PO.wired = true; poWire(); }
  // 頁首常駐「自動下單中・模擬／真錢」:看的那個帳戶存金額會送單的時候(trPoFires,同存金額框的判準;spec F4)。只綁模擬才寫模擬(trCfPaperOnly,同策略頁頭的記號)
  // 帳戶表寫「沒有在下單」的帳戶照寫,不出記號,按了到自動下單頁。存金額框照舊看 trPoFires(存了照樣可能送單)
  const lv = $("po-live"), pid = trPoAcctHere(), dead = !!pid && trAcctIdle(TR.st, trAcctList(trReport()).find((x) => x.id === pid)), fire = trPoFires() && !dead;
  $("po-idle").hidden = !dead;
  lv.hidden = !fire;
  if (fire) { const paper = trCfPaperOnly(); lv.className = "mode " + (paper ? "paper" : "real"); const mode = t(paper ? "tr.mode.paper" : "tr.mode.real"); lv.textContent = trPoIdleAmt(pid) ? mode : t("po.live", { mode }); }
  if (!TR.poTab) TR.poTab = "cfg";
  const loaded = !!trReport() && TR.listLoaded;
  $("po-tabs").hidden = !loaded;
  $("po-tabs").querySelectorAll(".main-tab").forEach((b) => {
    const on = b.dataset.tab === TR.poTab; b.setAttribute("aria-selected", on ? "true" : "false"); b.tabIndex = on ? 0 : -1;
  });
  const opt = loaded && TR.poTab === "opt";
  $("po-cfg").hidden = opt; $("po-opt").hidden = !opt;
  if (opt) mgPaint(); else poPaintCfg();
}
const PO = { wired: false };

/* Setup fog(canon › Components › Setup fog):示意底用真元件、固定泛稱資料(不讀用戶的任何東西),模糊後蓋遮罩,上面一張 CTA 卡。
   kind:"pick"(有回測完成的策略、一支都沒選)/"po-new"／"mg-new"(配置／優化:連一支回測完成的都沒有,鈕開新增策略框,策略庫的出口在框裡)/"connect"(自動下單沒連帳戶)/
   "pos-pick"／"pos-new"／"pos-draft"(自動下單 › 部位還沒選策略／沒有能勾的／勾了還沒存;spec-autotrade-empty §2、§4)。卡上那句的 id 是停用的啟動下單的 aria-describedby。
   "onb-new"(自動下單沒連帳戶、這台電腦清單是空的;spec first-strategy-sidebar §B3):主鈕〔新增策略〕,〔連接帳戶〕退成旁邊的文字連結(保留 #tr-connect)。
   why = trZCase:pos-new 在 noVenue(有回測完成的策略、這家帳戶都下不了)時句子換成 tr.startOffNoVenueStrat(§B4) */
function poFog(kind, why) {
  const fog = trEl("div", "fog"), under = trEl("div", "fog-under pf"), pos = kind === "pos-pick" || kind === "pos-new" || kind === "pos-draft";
  under.setAttribute("aria-hidden", "true"); under.inert = true;
  const opt = kind === "mg-new";
  if (opt) fog.classList.add("mg-fog");
  if (kind === "connect" || kind === "onb-new") under.appendChild(poFogOver()); else if (pos) under.appendChild(poFogPos()); else if (opt) under.appendChild(poFogOpt()); else under.appendChild(poFogCfg());
  const card = trEl("div", "fog-card");
  const mk = kind === "pick" ? "po.fogPick" : kind === "po-new" ? "po.fogNew" : kind === "mg-new" ? "mg.fogNew" : kind === "pos-pick" ? "tr.fogPosPick" : kind === "pos-new" ? (why === "noVenue" ? "tr.startOffNoVenueStrat" : "tr.fogPosNew") : kind === "pos-draft" ? "tr.startOffDraft" : kind === "onb-new" ? "tr.fogOnbNew" : TR.env === "cloud" ? "tr.cloud.fogConnect" : "tr.fogConnect";
  const msg = card.appendChild(trEl("p", "", t(mk, typeof trZVars === "function" ? trZVars(mk) : null)));
  if (pos) msg.id = "tr-pos-fog-msg";
  const b = trEl("button", "btn-fill", t(kind === "pick" || kind === "pos-pick" ? "tr.pick" : kind === "pos-new" || kind === "po-new" || kind === "mg-new" || kind === "onb-new" ? "ns.chip" : kind === "pos-draft" ? "po.goAmounts" : "cx.title")); b.type = "button";
  if (kind === "pick") { b.id = "tr-pick"; b.dataset.fk = "pick"; b.disabled = trPickOff(); b.addEventListener("click", () => psOpen(b)); }
  // 部位霧只在選擇策略框開得了時才出(trZNow 的 wait 含 trPickOff),停用在這裡只是保險,不會有停用而沒有原因的卡
  else if (kind === "pos-pick") { b.id = "tr-pos-pick"; b.dataset.fk = "pos-pick"; b.disabled = trPickOff(); b.addEventListener("click", () => { trackFeature("trade_fog_pick"); trZGo("pick", b); }); }
  else if (kind === "pos-new") { b.id = "tr-pos-new"; b.dataset.fk = "pos-new"; b.addEventListener("click", () => { trackFeature("trade_fog_new"); trZGo("noStrat", b); }); }
  else if (kind === "po-new") { b.id = "tr-po-new"; b.dataset.fk = "po-new"; b.addEventListener("click", () => { trackFeature("po_fog_new"); trZGo("noStrat", b); }); }
  else if (kind === "mg-new") { b.id = "mg-fog-new"; b.dataset.fk = "mg-fog-new"; b.addEventListener("click", () => { trackFeature("mg_fog_new"); trZGo("noStrat", b); }); }
  else if (kind === "pos-draft") { b.id = "tr-pos-draft"; b.dataset.fk = "pos-draft"; b.addEventListener("click", () => { trackFeature("trade_fog_pick"); trZGo("draft", b); }); }
  else if (kind === "onb-new") { b.id = "tr-onb-new"; b.dataset.fk = "onb-new"; b.addEventListener("click", () => { trackFeature(TR.env === "cloud" ? "trade_onb_new_c" : "trade_onb_new"); trZGo("noStrat", b); }); }
  else { b.id = "tr-connect"; b.addEventListener("click", () => cxModalOpen(b)); }
  if (kind === "onb-new") {   // 想先連券商的人永遠按得到:同現行那顆實心鈕的動作
    const acts = trEl("div", "fog-acts"), ln = trEl("button", "fog-ln", t("cx.title")); ln.type = "button"; ln.id = "tr-connect";
    ln.addEventListener("click", () => { trackFeature(TR.env === "cloud" ? "trade_onb_cx_c" : "trade_onb_cx"); cxModalOpen(ln); });   // 雲端視角另一個名字:feature_used 不帶視角
    acts.append(b, ln); card.appendChild(acts);
  } else card.appendChild(b);
  fog.append(under, card);
  return fog;
}
// 示意底(策略組合):策略 A／B／C 的金額表與部位表,數字取整、寫死
function poFogCfg() {
  const f = document.createDocumentFragment();
  f.appendChild(trSec(trEl("span", "label", t("po.secAmounts"))));
  const tbl = trEl("table", "pf-tbl zoned");
  tbl.appendChild(trHead([[t("tr.col.strategy"), ""], [t("tr.col.symbol"), "c-sym"], [t("tr.col.amount"), "n", "USDT"], [t("tr.col.pos"), "n", "USDT"]]));
  const tb = document.createElement("tbody");
  [["A", "BTCUSDT", 10000, 1], ["B", "ETHUSDT", 6000, -0.5], ["C", "SOLUSDT", 4000, 0]].forEach((x) => {
    const r = document.createElement("tr"), k = trEl("td", "key", t("po.fogStrat", { x: x[0] }));
    k.appendChild(trEl("span", "mkt-tag", t("tr.mkt.swap")));
    const a = trEl("td", "n"); a.appendChild(trEl("span", "amt-in fog-amt", trFmt(x[2])));
    const ps = trEl("td"); trPaintPosCell(ps, x[2], x[3], null, {});
    r.append(k, trEl("td", "sym c-sym", x[1]), a, ps); tb.appendChild(r);
  });
  tbl.appendChild(tb); f.appendChild(tbl);
  const tot = trEl("div", "pf-total"); tot.append(trEl("span", "", t("tr.total")), trEl("span", "n", "20,000")); f.appendChild(tot);
  f.appendChild(trSec(trEl("span", "label", t("po.sigTargets"))));
  const t2 = trEl("table", "pf-tbl zoned"); t2.appendChild(trHead([[t("tr.col.symbol"), ""], [t("tr.col.target"), "n", "USDT"]]));
  const tb2 = document.createElement("tbody");
  [["BTCUSDT", "+10,000", "buy"], ["ETHUSDT", "−3,000", "sell"], ["SOLUSDT", "0", "na"]].forEach((x) => { const r = document.createElement("tr"); r.append(trEl("td", "sym", x[0]), trEl("td", "n " + x[2], x[1])); tb2.appendChild(r); });
  t2.appendChild(tb2); f.appendChild(t2);
  return f;
}
// 示意底(策略組合 › 優化):權重表＋移動窗格回測的一條有回撤的線,數字寫死
function poFogOpt() {
  const f = document.createDocumentFragment();
  const tbl = trEl("table", "pf-tbl zoned mg-tbl");
  tbl.appendChild(trHead([[t("tr.col.strategy"), ""], [t("mg.colWeight"), "n"], [t("tr.col.amount"), "n", "USDT"]]));
  const tb = document.createElement("tbody");
  [["A", "50%", "10,000"], ["B", "30%", "6,000"], ["C", "20%", "4,000"]].forEach((x) => { const r = document.createElement("tr"); r.append(trEl("td", "key", t("po.fogStrat", { x: x[0] })), trEl("td", "n", x[1]), trEl("td", "n", x[2])); tb.appendChild(r); });
  tbl.appendChild(tb); f.appendChild(tbl);
  f.appendChild(trSec(trEl("span", "label", t("mg.secBt"))));
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), pl = document.createElementNS(NS, "polyline");
  svg.setAttribute("viewBox", "0 0 600 180"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("class", "fog-curve");
  pl.setAttribute("fill", "none"); pl.setAttribute("stroke", "currentColor"); pl.setAttribute("stroke-width", "2");
  pl.setAttribute("points", "0,120 30,112 60,124 90,100 120,96 150,118 180,132 210,126 240,104 270,110 300,92 330,98 360,120 390,102 420,88 450,96 480,84 510,100 540,90 570,78 600,86");
  svg.appendChild(pl); f.appendChild(svg);
  return f;
}
// 示意底(自動下單 › 部位):區段標題＋標的｜目標｜帳上｜差額＋合計,數字寫死、不上紅綠(示意底不放大塊亮色)
function poFogPos() {
  const f = document.createDocumentFragment();
  f.appendChild(trSec(trEl("span", "label", t("po.nav"))));
  const tbl = trEl("table", "pf-tbl zoned pf-sig");
  tbl.appendChild(trHead([[t("tr.col.symbol"), ""], [t("tr.col.target"), "n", "USDT"], [t("tr.col.held"), "n"], [t("tr.col.diff"), "n"]]));
  const tb = document.createElement("tbody");
  [["A", "BTCUSDT", "10,000", "+10,000", "0", "+10,000"], ["B", "ETHUSDT", "6,000", "−3,000", "−1,000", "−2,000"], ["C", "SOLUSDT", "4,000", "0", "0", "0"]].forEach((x) => {
    const r = document.createElement("tr"), k = trEl("td", "sym", x[1]);
    k.appendChild(trEl("span", "mkt-tag", t("po.fogStrat", { x: x[0] }) + " · " + x[2]));
    r.append(k, trEl("td", "n", x[3]), trEl("td", "n", x[4]), trEl("td", "n", x[5])); tb.appendChild(r);
  });
  tbl.appendChild(tb); f.appendChild(tbl);
  const tot = trEl("div", "pf-total"); tot.append(trEl("span", "", t("tr.total")), trEl("span", "n", "13,000")); f.appendChild(tot);
  return f;
}
// 示意底(自動下單 › 總覽):四格、一條有回撤的曲線、三列事件
function poFogOver() {
  const f = document.createDocumentFragment(), tabs = trEl("div", "fog-tabs");
  ["tr.tab.over", "tr.tab.pos", "tr.tab.assets", "tr.tab.hist", "tr.tab.set"].forEach((k, i) => tabs.appendChild(trEl("span", "fog-tab" + (i ? "" : " on"), t(k))));
  f.appendChild(tabs);
  const st = trEl("div", "fog-stats");
  [["20,000"], ["+120"], ["−340"], ["−6.2%"]].forEach((x) => { const c = trEl("div", "fog-stat"); c.append(trEl("span", "fog-bar"), trEl("span", "fog-num", x[0])); st.appendChild(c); });
  f.appendChild(st);
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), pl = document.createElementNS(NS, "polyline");
  svg.setAttribute("viewBox", "0 0 600 180"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("class", "fog-curve");
  pl.setAttribute("fill", "none"); pl.setAttribute("stroke", "currentColor"); pl.setAttribute("stroke-width", "2");
  pl.setAttribute("points", "0,110 30,104 60,118 90,96 120,108 150,128 180,120 210,136 240,116 270,102 300,112 330,90 360,100 390,84 420,104 450,94 480,80 510,92 540,76 570,86 600,72");
  svg.appendChild(pl); f.appendChild(svg);
  [["14:00", "BTCUSDT +0.02"], ["13:00", "ETHUSDT −0.4"], ["12:00", "×1.00"]].forEach((x) => { const r = trEl("div", "fog-ev"); r.append(trEl("span", "mono", x[0]), trEl("span", "", x[1])); f.appendChild(r); });
  return f;
}
// 把一句話填進本機聊天輸入框、展開聊天欄、焦點放進去;**不送出**(同 trErrAsk)
function poAskAgent(text) {
  const ta = $("ta");
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);
  const before = ta.value;
  ta.value = ta.value.trim() ? ta.value.replace(/\s+$/, "") + "\n" + text : text;
  autosize(); ta.focus(); if (typeof taMarkPrefill === "function") taMarkPrefill(before);
}

/* ── 台指期合約下拉(canon › Dropdown menu:安靜觸發器 + Panel + Trailing value;同網頁 ctTrigger / ctMenu)──
   面板單例掛 body、position:fixed:表在 .pf-scroll 裡,absolute 會被裁掉。tab = "cfg" | "opt";lotsFor(root) = 選單每一項後面寫的口數 */
const CT_ORDER = ["TXF", "MXF", "TMF"];
let ctMenu = null, ctOpen = null;
function ctTrigger(tab, n, root, onPick, lotsFor) {
  const sp = TR_TXF_SPECS[root], prod = t(sp.prod), b = trEl("button", "ct-trig");
  b.type = "button"; b.dataset.ctTab = tab; b.dataset.ct = n; b.dataset.fk = "ct:" + tab + ":" + n;
  b.setAttribute("aria-label", t("ct.aria", { prod })); b.setAttribute("aria-haspopup", "menu"); b.setAttribute("aria-expanded", "false");
  b.appendChild(trEl("span", "", prod));
  const cv = trEl("span", "ct-cv"); cv.setAttribute("aria-hidden", "true"); b.appendChild(cv);
  b._ct = { root, lotsFor, onPick };
  b.addEventListener("click", () => { if (ctOpen && ctOpen.trig === b) ctMenuClose(true); else ctMenuOpen(b); });
  // 輪詢重建整張表時選單開著:等新觸發器進了畫面再接上去
  if (ctOpen && ctOpen.tab === tab && ctOpen.name === n) requestAnimationFrame(ctReattach);
  return b;
}
function ctVisibleTrig(tab, n) { return [...document.querySelectorAll(".ct-trig")].find((x) => x.dataset.ctTab === tab && x.dataset.ct === n && !x.disabled && x.getClientRects().length > 0) || null; }
function ctFocus(tab, n) { const x = ctVisibleTrig(tab, n); if (x) x.focus(); }
function ctMenuBuild() {
  ctMenu = trEl("div", "ct-menu"); ctMenu.setAttribute("role", "menu"); ctMenu.hidden = true;
  ctMenu.addEventListener("keydown", (e) => {
    const items = [...ctMenu.querySelectorAll(".ct-mi")], i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); ctMenuClose(true); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus(); }
    else if (e.key === "Home" || e.key === "End") { e.preventDefault(); items[e.key === "Home" ? 0 : items.length - 1].focus(); }
    else if (e.key === "Tab") ctMenuClose(false);
  });
  document.addEventListener("pointerdown", (e) => { if (ctOpen && !ctMenu.contains(e.target) && !ctOpen.trig.contains(e.target)) ctMenuClose(false); }, true);
  // fixed 面板不跟著捲:任何捲動或改視窗大小就收
  document.addEventListener("scroll", (e) => { if (ctOpen && !ctMenu.contains(e.target)) ctMenuClose(false); }, true);
  window.addEventListener("resize", () => { if (ctOpen) ctMenuClose(false); });
  document.body.appendChild(ctMenu);
}
function ctMenuFill() {
  ctMenu.textContent = "";
  ctMenu.setAttribute("aria-label", t("ct.aria", { prod: t(TR_TXF_SPECS[ctOpen.cur].prod) }));
  CT_ORDER.forEach((root) => {
    const it = trEl("button", "ct-mi"); it.type = "button"; it.tabIndex = -1; it.setAttribute("role", "menuitemradio");
    it.setAttribute("aria-checked", root === ctOpen.cur ? "true" : "false");
    it.appendChild(trEl("span", "", t(TR_TXF_SPECS[root].prod)));
    const lots = ctOpen.lotsFor(root), v = trEl("span", "ct-mv");
    if (lots == null) v.textContent = "—"; else trLotsInto(v, lots, false);
    it.appendChild(v);
    it.addEventListener("click", () => { const o = ctOpen; ctMenuClose(false); if (o && root !== o.cur) o.onPick(root); else if (o) ctFocus(o.tab, o.name); });
    ctMenu.appendChild(it);
  });
}
function ctMenuPlace() {
  const r = ctOpen.trig.getBoundingClientRect(), gap = 8, pw = ctMenu.offsetWidth, ph = ctMenu.offsetHeight;
  let top = r.bottom + gap;
  if (top + ph > window.innerHeight - gap && r.top - gap - ph > gap) top = r.top - gap - ph;
  ctMenu.style.left = Math.round(Math.max(gap, Math.min(r.left, window.innerWidth - gap - pw))) + "px";
  ctMenu.style.top = Math.round(top) + "px";
}
function ctMenuOpen(trig) {
  if (!ctMenu) ctMenuBuild();
  if (ctOpen) ctMenuClose(false);
  ctOpen = { tab: trig.dataset.ctTab, name: trig.dataset.ct, trig, cur: trig._ct.root, lotsFor: trig._ct.lotsFor, onPick: trig._ct.onPick };
  trig.setAttribute("aria-expanded", "true");
  ctMenuFill(); ctMenu.hidden = false; ctMenuPlace();
  const on = ctMenu.querySelector('[aria-checked="true"]') || ctMenu.querySelector(".ct-mi"); if (on) on.focus();
}
function ctReattach() {
  if (!ctOpen || document.body.contains(ctOpen.trig)) return;
  const x = ctVisibleTrig(ctOpen.tab, ctOpen.name);
  if (!x || !x._ct) { ctMenuClose(false); return; }
  const keep = ctMenu.contains(document.activeElement);
  Object.assign(ctOpen, { trig: x, cur: x._ct.root, lotsFor: x._ct.lotsFor, onPick: x._ct.onPick });
  x.setAttribute("aria-expanded", "true"); ctMenuFill(); ctMenuPlace();
  if (keep) { const on = ctMenu.querySelector('[aria-checked="true"]'); if (on) on.focus(); }
}
function ctMenuClose(refocus) {
  if (!ctOpen) return;
  const o = ctOpen; ctOpen = null; ctMenu.hidden = true; o.trig.setAttribute("aria-expanded", "false");
  if (refocus) { if (document.body.contains(o.trig)) o.trig.focus(); else ctFocus(o.tab, o.name); }
}

/* ── 優化分頁 ─────────────────────────────────────────────
   一袋一份(TR.mg):成員清單、方法與參數、部位大小設定、在途旗標。成員清單、方法與參數、部位大小都是用戶設的,填過就一直用(Wei 11-01):
   這台電腦存 localStorage(重開還在、不寫機器設定、對帳器碰不到);雲端那一袋存 ui-prefs.json、綁這次登入(主行程比對 who,換人讀不到上一個人的)。
   G.prefs:loading = 還沒讀回、failed = 讀不到。這兩種時候不畫分頁內容、不存任何東西——讀不到不等於沒填過,不能讓人對著空白蓋掉 */
const MG_SEL_KEY = "ws_mg_members", MG_SIZE_KEY = "ws_mg_sizing", MG_OPT_KEY = "ws_mg_opt";
function mgBag(S) {
  const B = S || TR;
  if (!B.mg) {
    B.mg = { inited: false, alloc: null, params: null, err: null, shortDays: null, shortDismissed: false, optBusy: false,
      btSending: false, btSentAt: 0, btBaseJob: null, sel: null, dropped: null, sizing: mpsSizingClean(null), sizingSet: false, optSaved: null, optSet: false, selSet: false, prefs: "loading", ctEdits: {}, chartSig: null, refreshing: { opt: false, bt: false }, wait: { opt: null, bt: null },
      optErr: null, optTried: null, optDoneAt: 0, optFlash: false, optCells: {}, segWhy: null, sz: null, unitPick: null, fundDraft: null };
    mgPrefsLoad(B);
  }
  return B.mg;
}
function mgPrefsLoad(B) {
  if (B.env === "cloud") { mgSizingCloudLoad(B); return; }
  const G = B.mg;
  try {
    const v = JSON.parse(localStorage.getItem(MG_SEL_KEY) || "null");
    if (Array.isArray(v)) G.sel = v.filter((n) => typeof n === "string" && n);
    G.sizing = mpsSizingClean(JSON.parse(localStorage.getItem(MG_SIZE_KEY) || "null"));
    G.optSaved = mgOptClean(JSON.parse(localStorage.getItem(MG_OPT_KEY) || "null"));
    G.prefs = "ok";
  } catch (_) { G.prefs = "failed"; }
}
// 用戶已經在這一袋動過的不蓋(xxxSet);換人(trCloudOwnerCheck 清掉 C.mg)後回來的那份丟掉
function mgSizingCloudLoad(B) {
  const G = B.mg, api = typeof window !== "undefined" && window.blave && window.blave.mgSizingCloud;
  if (!api) { G.prefs = "ok"; return; }
  G.prefs = "loading";
  const done = (r) => {
    if (B.mg !== G) return;
    if (r && r.ok) {
      if (!G.sizingSet) G.sizing = mpsSizingClean(r.v);
      const o = r.opt && typeof r.opt === "object" ? r.opt : {};
      if (!G.selSet && Array.isArray(o.sel)) G.sel = o.sel.filter((n) => typeof n === "string" && n);
      if (!G.optSet) G.optSaved = mgOptClean(o);
      G.prefs = "ok";
    } else G.prefs = "failed";
    if (TR === B) { B.sig.opt = null; mgPaint(); }
  };
  Promise.resolve().then(() => api()).then(done, () => done(null));
}
// 用戶確認過的方法與參數:按確定、或拿它跑優化／回測。主機推出來、用戶沒碰過的不存
function mgOptPin(S, G) {
  if (!G.alloc) return;
  G.optSaved = mgOptClean({ alloc: G.alloc, params: Object.assign({}, G.optSaved && G.optSaved.params, { [G.alloc]: G.params }) });
  G.optSet = true; mgSave(S, MG_OPT_KEY, G.optSaved);
}
function mgSave(S, key, v) {
  const B = S || TR, api = typeof window !== "undefined" && window.blave;
  if (B.mg && B.mg.prefs !== "ok") return;
  if (B.env !== "local") {
    if (key === MG_SIZE_KEY) { if (api && api.mgSizingCloudSet) api.mgSizingCloudSet(v).catch(() => {}); }
    else if (api && api.mgOptCloudSet) api.mgOptCloudSet(Object.assign({ sel: B.mg.sel }, B.mg.optSaved)).catch(() => {});
    return;
  }
  try { localStorage.setItem(key, JSON.stringify(v)); } catch (_) { return; }   // 存不了就只記在這一頁
}
function mgManager() { const m = (trReport() || {}).manager; return m && typeof m === "object" ? m : null; }
// 機器 workspace 落後、跑不動策略管理(can_manage false;舊 runtime 連 manager 區塊都沒有)。沒回報內建方法的舊 runtime 要 target_vol 才跑,那格不是用戶填的,一樣先更新
function mgBlocked() { const m = mgManager(); return !m || m.can_manage === false || !mgReportedBuiltins(); }
function mgStrategies() { const m = mgManager(); return (m && Array.isArray(m.strategies) ? m.strategies : []).filter((s) => s && typeof s.name === "string" && s.name); }
function mgAllocators() { const m = mgManager(); return (m && Array.isArray(m.allocators) ? m.allocators : []).filter((a) => a && typeof a.name === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(a.name)); }
// 舊世界唯一的內建是 slope(吃 --lookback):機器沒回報內建方法時替它宣告那一格
function mgReportedBuiltins() {
  const m = mgManager(), list = m && Array.isArray(m.builtin_methods) ? m.builtin_methods.filter((b) => b && typeof b.name === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(b.name)) : null;
  return list && list.length ? list : null;
}
function mgBuiltins() { return mgReportedBuiltins() || [{ name: MG_SLOPE, params: { lookback: MG_LOOKBACK_DEFAULT } }]; }
function mgMethod(name) { return mgBuiltins().find((b) => b.name === name) || mgAllocators().find((a) => a.name === name) || null; }
function mgWireAlloc(name) { return name === MG_SLOPE && !mgReportedBuiltins() ? null : name; }   // 腳本還沒更新時,內建只能用「省略旗標」表達
function mgAllocLabel(name) {
  if (name === MG_EQUAL) return t("mg.equal");
  if (name === MG_SLOPE) return t("mg.slope");
  if (name === MG_SHARPE) return t("mg.sharpe");
  const a = mgMethod(name); return a && typeof a.display_name === "string" && a.display_name ? a.display_name : name;
}
/* 方法與參數的初值:用戶存過的 > 機器上留檔的回測 job > 提案 > 現行 config > 空。空著沒有代選,優化不送(mgOptBlockReason)。
   之後機器上換了別的方法,這裡不跟著換:那份不照畫,照這邊的方法重算(mgOptAuto) */
function mgInit(G) {
  const m = mgManager(), cfg = (trReport() || {}).config || {}, job = m.backtest_job && typeof m.backtest_job === "object" ? m.backtest_job : null;
  const src = job && (job.status === "running" || job.status === "done") ? job : m.proposal && typeof m.proposal === "object" ? m.proposal : null;
  G.inited = true;
  const saved = G.optSaved;
  G.alloc = saved ? saved.alloc : mgHostAlloc(src, cfg);
  const cur = saved ? saved.params[saved.alloc] : src && src.params, a = mgMethod(G.alloc);
  G.params = a ? mgFitParams(a, cur) : Object.assign({}, cur);   // 方法這一輪還沒回報:先留原值,回來時 mgPrune 才對形狀
}
// 方法不在了(自訂方法被刪、報告這一輪沒帶到):不換,優化不送並講原因;回來了還是用戶選的
function mgPrune(G) { const a = mgMethod(G.alloc); if (a) G.params = mgFitParams(a, G.params); }
// 優化與跑回測共同的前提:用戶還沒選方法、選的方法不在了、參數有空格 → 原因句;沒問題 = null
function mgOptBlockReason() {
  const G = mgBag();
  if (!G.alloc) return t("mg.needAlloc");
  if (!mgMethod(G.alloc)) return t("mg.allocGone", { method: mgAllocLabel(G.alloc) });
  return Object.keys(G.params || {}).some((k) => G.params[k] === null) ? t("mg.needParams", { method: mgAllocLabel(G.alloc) }) : null;
}
// 成員 = 優化分頁自己的清單(Wei 10-13:跟配置分頁不互相牽動);第一次進來照配置已存的那一組定下來
function mgMembers() {
  const G = mgBag();
  if (G.sel === null && G.prefs === "ok") { const st = trStored(); if (st && !trCfgUnread(trReport())) { G.sel = Object.keys(st); mgSave(TR, MG_SEL_KEY, G.sel); } }
  // 已經不存在的策略不算進來:不然「策略 N 檔」算到幽靈、跑優化回 member has no backtest stats(Windows e2e 10-14)。只濾畫面,存檔不動:清單一時少一支不會讓用戶勾的那組永久變小
  const all = (G.sel || Object.keys(trStored() || {})).slice().sort();
  if (!TR.listLoaded || !Array.isArray(TR.list)) return all;
  return all.filter((n) => TR.list.some((x) => x.name === n));
}
function mgSetMembers(S, names) {
  const G = mgBag(S); G.sel = names.slice(); G.selSet = true; mgSave(S, MG_SEL_KEY, G.sel);
  // 勾掉全部 = 回到還沒跑過優化的那一屏:那一刻機器上的提案與回測記下簽名,勾回同一組時不沿用,跑成功才解除
  const m = mgManager();
  if (m && !names.length) G.dropped = { prop: mgSig(m.proposal), job: mgSig(mgJobAny()) };
  G.err = null; G.shortDays = null; G.shortDismissed = false;
  if (S === TR) { mgPaint(); const b = $("po-opt").querySelector('[data-mg-open="strat"]'); if (b) b.focus(); }
}
function mgSig(o) { return o && typeof o === "object" ? JSON.stringify(o) : null; }
function mgNotDropped(kind, o) { const G = mgBag(); return !(G.dropped && G.dropped[kind] !== null && G.dropped[kind] === mgSig(o)); }
// 套用金額只在兩邊的策略是同一組時可以按:建議只算優化清單裡的,集合不同時套用會漏改或多改
function mgSameAsAmounts() { const a = mgMembers(), b = trNames().slice().sort(); return a.length === b.length && a.every((n, i) => n === b[i]); }
function mgArgs() { const G = mgBag(); return { members: mgMembers(), allocator: mgWireAlloc(G.alloc), params: Object.assign({}, G.params) }; }
function mgProposal() { const m = mgManager(), G = mgBag(); return m && mgSameSel(m.proposal, mgMembers(), G.alloc, G.params) && mgNotDropped("prop", m.proposal) ? m.proposal : null; }
function mgJobAny() { const m = mgManager(); return m && m.backtest_job && typeof m.backtest_job === "object" ? m.backtest_job : null; }
function mgJob() { const j = mgJobAny(), G = mgBag(); return j && mgSameSel(j, mgMembers(), G.alloc, G.params) && mgNotDropped("job", j) ? j : null; }
function mgRunning() { const j = mgJobAny(); return !!j && j.status === "running"; }   // 機器一次只跑一個:任何 running job 都佔住「跑回測」
function mgBacktest() { const m = mgManager(), j = mgJob(); return j && j.status === "done" && m.backtest && typeof m.backtest === "object" ? m.backtest : null; }
function mgParseDay(s) { if (typeof s !== "string" || !/^\d{4}-\d{2}-\d{2}/.test(s)) return null; const x = Date.parse(s.slice(0, 10) + "T00:00:00Z"); return isNaN(x) ? null : x; }
// 所選成員的日曆跨度上界(聯集歷史不會比它長)——前置檢查只擋確定不夠的
function mgSpanDays() {
  let lo = null, hi = null;
  for (const n of mgMembers()) {
    const s = mgStrategies().find((x) => x.name === n), a = s && mgParseDay(s.first_date), b = s && mgParseDay(s.last_date);
    if (a === null || b === null) return null;
    if (lo === null || a < lo) lo = a; if (hi === null || b > hi) hi = b;
  }
  return lo === null ? null : Math.round((hi - lo) / 86400000) + 1;
}
// 資料不足 = 歷史 ≤ lookback(機器要至少 lookback+1 天);機器裁定(job.error / 優化 ack)優先,再用日曆跨度估。方法沒宣告視窗(等權)不會 exit 3
function mgShort() {
  const G = mgBag(), l = G.params && G.params.lookback;
  if (typeof l !== "number") return null;
  const j = mgJob(), jn = j && j.status === "error" ? mgShortDaysOf(j.error) : null;
  if (jn !== null && jn <= l) return { n: jn, l };
  if (G.shortDays !== null && G.shortDays <= l) return { n: G.shortDays, l };
  const span = mgSpanDays();
  return span !== null && span <= l ? { n: span, l } : null;
}
function mgBtBlockReason() {
  const sh = mgShort();
  if (sh) return t("mg.shortTip", { n: sh.n, l: sh.l });
  const n = mgMembers().length;
  return !n ? t("mg.stratEmpty") : n === 1 ? t("mg.singleTip") : mgOptBlockReason();
}
// 機器裁定資料不足 → 轉成警示條(N 給「改跑」);只在警示條真的畫得出來時才吞掉錯誤(exit 3 永遠至少看得到一行)
function mgShortFromError(G, e) { const d = mgShortDaysOf(e); if (d === null) return false; G.shortDays = d; G.shortDismissed = false; return !!mgShort(); }
// 回測送出後:報表出現按下去之後才有的 job(跑中或已收尾——短回測從沒出現過 running)、看到 running、或等太久 → 送出中結束。等更新績效期間還沒送出,不會有這次的 job
function mgBtSendingSync(G) {
  if (!G.btSending) return;
  const k = mgJobKey(mgJobAny()), ours = !G.btWaiting && k !== null && k !== G.btBaseJob;
  if (ours || (G.btSentAt && (mgRunning() || Date.now() - G.btSentAt > MG_BT_SENT_MAX_MS))) { G.btSending = false; G.btSentAt = 0; }
}

/* 部位大小(Wei 10-13 A 版):權重(怎麼分)是工具列的「方法」;這裡只管總量(放多大)。設定只改頁面上的金額,寫進主機一律走「套用金額」 */
// 計算中或失敗時不拿主機上那份權重:表畫骨架或「—」(spec portfolio-optimize-lite §4)
// 手動重算在等更新績效(optWaiting)時還沒在算:照畫目前這一組的權重,不算計算中(設計審查 mg-opt-wait-row §2)
function mpsProp() { const G = mgBag(); return (mgOptWaiting(G) && !G.optWaiting) || mgOptErrNow(G) ? null : mgProposal(); }
function mpsMembers() { const p = mpsProp() || {}; return Array.isArray(p.members) ? p.members.map(String) : []; }
function mpsWeight(n) { const w = ((mpsProp() || {}).weights || {})[n]; return typeof w === "number" && isFinite(w) && w > 0 ? w : 0; }
function mpsConv(v, from, to) { if (v === 0 || from === to) return v; const fx = trFxView().fx, a = trFxRate(fx, from), b = trFxRate(fx, to); return a === null || b === null ? null : (v / a) * b; }
function mpsFundOf(s) { return s.fund; }
function mpsLev(s) { return mpsLevFor(s, mpsProp()); }
function mgCt(n) { const s = trCtStored(n), G = mgBag(); return s && G.ctEdits[n] ? G.ctEdits[n] : s; }
function mgSpec(n) { const c = mgCt(n); return c ? TR_TXF_SPECS[c] : trRowTxf(n); }
// 一次算完整張表:每列金額 = 投入資金 × 隱含槓桿 × 權重;台指期列折口數(現價 × 每點價值,half-up 同對帳器)
function mpsRows() {
  const G = mgBag(), amount = mpsFundOf(G.sizing), lev = mpsLev(G.sizing), eff = amount !== null && lev !== null ? amount * lev : null, ccyF = mgSzFundCcy();
  const order = typeof sfApplyOrder === "function" ? sfApplyOrder(TR.list, trPickPrefs(TR, typeof SF !== "undefined" ? SF : null).order).map((x) => x.name) : [];
  const rank = (n) => { const i = order.indexOf(n); return i < 0 ? 1e9 : i; };
  const rows = mpsMembers().slice().sort((a, b) => rank(a) - rank(b) || (a < b ? -1 : 1)).map((n) => {
    const w = mpsWeight(n), money = eff === null ? null : eff * w, spec = trCtStored(n) ? mgSpec(n) : null, px = spec ? trTxfPrice() : null;
    const perLot = spec && px ? px * spec.cv : null, unit = spec ? null : trZoneOf(n);
    const r = { name: n, w, spec, money, perLot, unit, native: spec || money === null ? null : money === 0 ? 0 : unit && unit !== TR_ZONE_UNKNOWN ? mpsConv(money, ccyF, unit) : null, moneyTwd: null, lots: null, fxMissing: false };
    if (!spec && money !== null && r.native === null && unit && unit !== TR_ZONE_UNKNOWN) r.fxMissing = true;
    if (spec && money !== null) {
      if (money === 0) r.lots = 0;
      else if (perLot) { r.moneyTwd = mpsConv(money, ccyF, TR_TXF_CCY); if (r.moneyTwd === null) r.fxMissing = true; else r.lots = trRoundLots(r.moneyTwd / perLot); }
    }
    return r;
  });
  return { amount, lev, eff, rows, ccy: ccyF, gap: mgFundAskCcy() && G.fundDraft !== null ? "mg.needFundCcy" : mpsSizeGap(G.sizing, mpsProp(), mpsNoSeriesKey()) };   // 數字打了、單位還空著:講單位,不講「先填投入資金」
}
// canonical 同金額表:台指期 = 整數口數、其他 = 這一列自己計價的金額(取整)
function mpsAmountsPayload(d) { const out = {}; d.rows.forEach((r) => { out[r.name] = r.spec ? (r.lots || 0) : Math.round(r.native || 0); }); return out; }
/* 優化表底合計(spec display-ccy §5.4,同網頁 mpsFootTotal):套用後各列(payload 同 mpsAmountsPayload)加回投入資金的幣,加全部列、
   不看會不會下單。同幣不查匯率(mpsConv);任一列換不回來回 null。有口數列或兩區以上是約數 */
function mpsFootTotal(d, payload, multi) {
  let v = 0, lots = false;
  for (const r of d.rows) {
    const a = payload[r.name] || 0; if (r.spec) lots = true;
    const m = r.spec ? (a ? trTxfRefMoney(r.spec, a, trTxfPrice()) : 0) : a;
    const x = m == null ? null : mpsConv(m, r.spec ? TR_TXF_CCY : r.unit, d.ccy);
    if (x === null) return null;
    v += x;
  }
  return { v, approx: lots || !!multi };
}
// 預覽:槓桿、年化波動、最大回撤扣掉口徑本身那一項(沒序列再扣回撤)。總部位就是表底合計,不重列(spec portfolio-optimize-lite §3,同網頁)
function mpsPreview(s) {
  const prop = mpsProp(), series = mpsSeriesOf(prop), m = s.method, L = mpsLevFor(s, prop), h = mpsHistVolOf(prop);
  const cells = { lev: { v: L === null ? null : L.toFixed(2) + "×" }, vol: { v: L === null || h === null ? null : (h * L).toFixed(1) + "%" }, mdd: { v: null, warn: false } };
  if (L !== null && series) { const d = mpsMddAt(L, series); cells.mdd = { v: "−" + d.toFixed(1) + "%", warn: d > MPS_MDD_WARN }; }
  return ["lev", "vol", "mdd"].filter((k) => k !== m && !(k === "mdd" && !series)).map((k) => Object.assign({ k, warn: false }, cells[k]));
}

function mgPaint() {
  const box = $("po-opt"); if (!box || box.hidden) return;
  const S = TR, G = mgBag(S), m = mgManager();
  if (TR.listLoaded && !TR.list.some((x) => x.hasBacktest)) {
    if (box.dataset.fog !== LANG) { box.textContent = ""; box.appendChild(poFog("mg-new")); box.dataset.fog = LANG; S.sig.opt = null; }
    return;
  }
  if (box.dataset.fog) { delete box.dataset.fog; S.sig.opt = null; }
  if (G.prefs !== "ok") {   // 讀回來之前不畫、不定初值;讀不到照實講,不畫成沒填過
    const sg = "prefs:" + G.prefs + LANG; if (S.sig.opt === sg) return;
    S.sig.opt = sg; box.textContent = ""; if (G.prefs === "failed") box.appendChild(mgPrefsBox());
    return;
  }
  mgBtSendingSync(G);
  if (m) { if (!G.inited || G.alloc === null) mgInit(G); mgPrune(G); }
  if (mgBlocked()) G.err = null;
  if (G.optDoneAt && G.optTried === mgOptSig() && mgProposal()) G.optDoneAt = 0;   // 權重到了,等待結束
  if (G.optWaiting && G.optTried !== mgOptSig()) mgOptDrop(S, G);   // 等更新績效時換了這一組:舊那一組不送,下面照新那一組自動重算
  mgOptForget(G);
  if (mgOptAuto(S)) return;   // 送出優化時已經重畫過
  const sigM = m && m.backtest ? Object.assign({}, m, { backtest: Object.assign({}, m.backtest, { weights_history: m.backtest.weights_history ? Object.keys(m.backtest.weights_history).sort() : null }) }) : m;
  // 部位大小那三格不進簽名:改了只走 mgSzRecalc,不整區重建(焦點留在輸入框)
  const sig = JSON.stringify([LANG, S.env, sigM, (trReport() || {}).config || null, mgMembers(), G.alloc, G.params, G.err, G.shortDays, G.shortDismissed, G.optBusy, !!G.optWaiting, G.btSending, !!G.btWaiting, G.refreshing.opt, G.wait.opt && G.wait.opt.left, G.refreshing.bt, G.wait.bt && G.wait.bt.left,
    mgOptErrNow(G), mgOptWaiting(G), G.ctEdits, trFxView(), mgTableCcys(), trNames(), S.save, TR.list.map((x) => [x.name, x.displayName]), trCfgUnread(trReport()), (trReport() || {}).can_switch_contract, trPickOff(), mgWhyCan({ go: "update" }), mgRerunCan(G)]);
  /* 台指期報價與算金額的幣(mgSzFundCcy)不進簽名:兩者一動只把單位那一格設成現在的幣、重算部位大小那一塊(表、套用鈕、原因句;mgSzRecalc),
     不整區重建——整區重建會換掉投入資金的單位下拉,展開中的原生下拉會被收起來。表上有哪幾種幣(下拉的選項)變了才重建。
     表裡的合約觸發器被換掉,焦點照 data-fk 還回去 */
  const px = trTxfPrice(), cc = mgSzFundCcy();
  if (S.sig.opt === sig && box.childElementCount) {
    if (G.szPx !== px || G.szCcy !== cc) { G.szPx = px; G.szCcy = cc; const k = trPosFocusOf(box); mgSzUnitSync(); mgSzRecalc(); trPosFocusBack(box, k, null); }
    mgDrawChart(); return;
  }
  G.szPx = px; G.szCcy = cc;
  const keep = trPosFocusOf(box), keepIn = mgFocusKeep(box);
  S.sig.opt = sig; G.chartSig = null; G.sz = null; box.textContent = "";
  const blocked = mgBlocked();
  if (blocked) box.appendChild(mgOutdatedBox());   // 因在前、果在後:先讀到為什麼不能按,再看到被關掉的控制項
  box.appendChild(mgToolbar(blocked));
  if (m) mgBuildPage(box, blocked);
  trPosFocusBack(box, keep, $("po-h"));
  mgFocusBack(keepIn);
  mgDrawChart();
}
// 讀不到上次的設定:重試;確定讀不回來(檔壞了)才由用戶自己選重填
function mgPrefsBox() {
  const box = trEl("div", "mg-warn"), acts = trEl("div", "mg-warn-acts"), S = TR, G = mgBag(S);
  const say = box.appendChild(trEl("p", "", t("mg.prefsFail"))); say.setAttribute("role", "status");
  const go = trEl("button", "btn-out", t("mg.prefsRetry")); go.type = "button"; go.dataset.fk = "mg-prefs-retry";
  go.addEventListener("click", () => { trackFeature("mg_prefs_retry"); G.prefs = "loading"; mgPrefsLoad(S); S.sig.opt = null; mgPaint(); });
  const no = trEl("button", "btn-quiet", t("mg.prefsReset")); no.type = "button"; no.dataset.fk = "mg-prefs-reset";
  no.addEventListener("click", () => { trackFeature("mg_prefs_reset"); G.prefs = "ok"; S.sig.opt = null; mgPaint(); });
  acts.append(go, no); box.appendChild(acts);
  return box;
}
// 機器落後:同頁警示條;出口是設定 › 一般的「檢查更新」(雲端 = 更新雲端主機)
function mgOutdatedBox() {
  const box = trEl("div", "mg-warn"), cloud = TR.env === "cloud";
  box.appendChild(trEl("p", "", t("mg.outdated")));
  const b = trEl("button", "btn-quiet", cloud ? t("up.cloud.go") : t("minv.btn")); b.type = "button"; b.dataset.fk = "mg-upd";
  b.addEventListener("click", () => { if (cloud) upCloudUpdate(b); else setOpen().then(() => { setCat("display"); const u = $("set-up-btn"); if (u && !u.hidden) u.focus(); }); });
  if (cloud && upcRingOn("mg-upd")) btnBusy(b, true);   // 刷新那一輪會重畫:環照記號畫回來
  box.appendChild(b);
  return box;
}
/* 單一工具列:左設定組(策略 N 檔、方法),右端說明問號。〔跑回測〕在回測區的標題列、〔套用金額〕在部位大小那一列
   (spec portfolio-optimize-lite §3,同網頁 mgBuildToolbar)。全頁只有〔套用金額〕一顆實心 */
function mgToolbar(outdated) {
  const G = mgBag(), tb = trEl("div", "mg-toolbar"), set = trEl("div", "tb-set");
  const bs = trEl("button", "tb-fld"); bs.type = "button"; bs.dataset.mgOpen = "strat"; bs.dataset.fk = "mg-strat"; bs.title = t("tr.pick");
  bs.append(trEl("span", "", t("mg.tbStrat")), trEl("span", "v", t("mg.tbStratN", { n: mgMembers().length })));
  bs.disabled = !TR.listLoaded;
  bs.addEventListener("click", () => psOpen(bs, "mg"));
  const bm = trEl("button", "tb-fld"); bm.type = "button"; bm.dataset.mgOpen = "method"; bm.dataset.fk = "mg-method"; bm.title = t("mg.tbMethodTip");
  // 沒選方法:「未設定」退成灰字一般字重,不像已填的值(spec §8-6)
  bm.append(trEl("span", "", t("mg.tbMethod")), trEl("span", outdated || G.alloc ? "v" : "v unset", outdated ? "—" : G.alloc ? mgAllocLabel(G.alloc) : t("sz.unset")));
  bm.disabled = outdated || !G.params;
  bm.addEventListener("click", () => mgMethodOpen(bm));
  set.append(bs, bm); tb.appendChild(set);
  // 右端一組:〔重算權重〕那行＋說明問號,換行時一起掉下去、仍靠右(designer 11-21)
  const end = trEl("div", "mg-tb-end");
  if (mgMembers().length && G.alloc) end.appendChild(mgRerunLine(G));
  const help = poHelpGroup(document.createTextNode(""), "optimize", "po-help-opt"); help.classList.add("mg-help");
  end.appendChild(help); tb.appendChild(end);
  // 手動重算在等更新績效(spec mg-opt-refresh-first-2026-12-05 §3):工具列下一列講在等哪一支,後面「先用目前數字跑」
  const W = G.wait.opt;
  if (W && W.left.length) {
    const line = trEl("div", "mg-wait"), n = W.left.length; line.id = "mg-opt-wait";   // 等待中〔套用金額〕的 aria-describedby
    line.appendChild(trEl("span", "", t("mg.waitPrefixOpt") + (n === 1 ? t("mg.waitOne", { name: trDisplay(W.left[0]) }) : t("mg.waitMany", { name: trDisplay(W.left[0]), n, more: n - 1 }))));
    const b = trEl("button", "btn-quiet", t("mg.runNow")); b.type = "button"; b.dataset.fk = "mg-run-now-opt"; b.addEventListener("click", () => mgRunNow("opt"));
    line.appendChild(b); tb.appendChild(line);
  }
  return tb;
}
/* 工具列右側常駐的〔重算權重〕(Wei 11-20,同網頁 mgBuildToolbar):照目前這一組手動送一次,權重簽名沒變也送;前面講這一組的權重上次哪時算的
   (時間同 trErrStamp:今天 HH:mm、其他 MM/DD HH:mm;主機上那份不是這一組就只畫鈕)。計算中、機器落後、送不出去(同 mgWhyCan run,另加清單／雲端主機要在)停用;
   0 檔、沒選方法不畫。埋點照手動重算那一個(mgSendOptimize 的 mg_opt_run) */
function mgRerunCan(G) { return mgWhyCan({ go: "run" }) && !mgOptWaiting(G) && TR.listLoaded && (TR.env !== "cloud" || !!(TR.st && TR.st.alive)); }
function mgRerunLine(G) {
  const line = trEl("div", "mg-rerun"), p = mgProposal(), at = p ? trErrStamp(p.computed_at, Date.now()) : null;
  const b = trEl("button", "btn-quiet", t("mg.why.rerun")); b.type = "button"; b.dataset.fk = "mg-rerun";
  if (at !== null) { const when = line.appendChild(trEl("span", "", t("mg.lastRun", { t: at }))); when.id = "mg-last-run"; b.setAttribute("aria-describedby", "mg-last-run"); }
  b.disabled = !mgRerunCan(G);
  b.addEventListener("click", () => { mgRunOptimize(); const o = $("po-opt").querySelector('[data-fk="mg-strat"]'); if (o) o.focus(); });   // 重畫後這顆停用,焦點留在同一列
  line.appendChild(b);
  return line;
}
// 警示條(資料不足／僅 1 檔)。機器落後時連同它們的動作都收起來(「改跑 N 天」按下去就是優化,落後時跑不動)
function mgWarns() {
  const frag = document.createDocumentFragment(), G = mgBag(), sh = mgBlocked() ? null : mgShort();
  if (sh && !G.shortDismissed) {
    const box = trEl("div", "mg-warn"); box.appendChild(trEl("p", "", t("mg.short", { n: sh.n, l: sh.l, d: sh.l - sh.n + 1 })));
    const acts = trEl("div", "mg-warn-acts");
    if ("lookback" in G.params && sh.n - 1 >= 10) {
      const go = trEl("button", "btn-out", t("mg.shortRun", { n: sh.n - 1 })); go.type = "button";
      go.addEventListener("click", () => { G.params.lookback = sh.n - 1; G.shortDismissed = false; G.err = null; mgRunOptimize(); });   // 改窗即重算
      acts.appendChild(go);
    }
    const no = trEl("button", "btn-quiet", t("mg.shortDismiss")); no.type = "button";
    no.addEventListener("click", () => { G.shortDismissed = true; mgPaint(); });
    acts.appendChild(no); box.appendChild(acts); frag.appendChild(box);
  }
  if (mgMembers().length === 1 && !mgBlocked()) { const box = trEl("div", "mg-warn"); box.appendChild(trEl("p", "", t("mg.single"))); frag.appendChild(box); }
  return frag;
}
function mgOptSig() { return JSON.stringify(mgArgs()); }
// 失敗句只對送出的那一組算:名單或方法換了,舊的那句不留
function mgOptErrNow(G) { G = G || mgBag(); return G.optErr && G.optTried === mgOptSig() ? G.optErr : null; }
// 計算中:指令在途,或 ack 成功了、這一組的權重還沒經報告回來(最多 MG_OPT_REPORT_MS,由 mgOptReportDue 收尾)
function mgOptWaiting(G) { G = G || mgBag(); return G.optBusy || (!!G.optDoneAt && G.optTried === mgOptSig() && !mgProposal()); }
/* 沒有〔跑優化〕(spec portfolio-optimize-lite §2,同網頁 mgOptAuto):成員、方法或參數變了,或進分頁時主機上沒有對應這一組的權重,自己送優化。
   只送看得到的那一袋(雲端主機要活著);主機上同一組成員、別的方法算的那份不照畫,一樣重算。資料不足由警示條接手,不自動送。
   同一組只自動送一次(同網頁):權重後來被別的計算換掉(網頁或另一台電腦用別的方法算)也不重送,不然兩邊一輪一輪互相蓋掉;
   那時鈕下講 mg.why.replaced、給「重算權重」(mgSzPlaceholder)。失敗靠「重試」。離開過這一組再回來算新的一次(mgOptForget) */
function mgOptAuto(S) {
  const G = mgBag(S);
  if (TR !== S || S.view !== "po" || S.poTab !== "opt" || G.optBusy || mgBlocked() || !S.listLoaded) return false;
  if (S.env === "cloud" && !(S.st && S.st.alive)) return false;
  if (mgOptBlockReason() || !mgMembers().length || mgShort() || mgProposal()) return false;
  if (mgOptSig() === G.optTried) return false;
  mgRunOptimize("auto");
  return true;
}
// 名單／方法／參數離開了上一次送的那一組(在途的那趟不算,晚到的 ack 自己會作廢):那一組忘掉(同網頁 mgOptForget)
function mgOptForget(G) {
  if (G.optTried === null || G.optBusy || G.optTried === mgOptSig()) return;
  G.optTried = null; G.optErr = null; G.optDoneAt = 0;
}
function mgOptReportDue(S, at) {
  const G = mgBag(S);
  if (G.optDoneAt !== at || trWith(S, () => G.optTried !== mgOptSig() || !!mgProposal())) return;
  G.optDoneAt = 0; G.optErr = t("mg.optError", { e: t("mg.timeout") });
  S.sig.opt = null; if (TR === S && S.view === "po" && S.poTab === "opt") mgPaint();
}
/* ── 投入資金的單位(spec display-ccy-consistency §5.1、§5.3;同網頁 mgTableCcys／mgSzFundCcy)──
   表上的幣:有提案看提案成員、沒有看優化清單成員,各列的區的幣照區的順序(trZoneOrder)去重(台指期區 = TWD),不含幣別未定 */
function mgTableCcys() {
  const zs = (mpsProp() ? mpsMembers() : mgMembers()).map((n) => trZoneOf(n)), vid = trPoVenue(), out = [];
  trZoneOrder(zs, vid, trMultZone(vid, trPoUnit(), zs)).forEach((z) => { const c = z === TR_ZONE_LOTS ? TR_TXF_CCY : z === TR_ZONE_UNKNOWN ? null : z; if (c && out.indexOf(c) < 0) out.push(c); });
  return out;
}
/* 預設:表上跟綁定帳戶同區的幣(trMultZone:期貨商 = 台指期區 = TWD;OKX 帳戶幣 USD 對到表上的 USDT),沒有就表上第一區;
   零種(成員全是幣別未定)用帳戶幣,沒綁用 USDT */
function mgFundDefault(cs) {
  if (!cs.length) return trPoUnit() || "USDT";
  const g = trMultZone(trPoVenue(), trPoUnit(), cs), a = g === TR_ZONE_LOTS ? TR_TXF_CCY : g;
  return cs.indexOf(a) >= 0 ? a : cs[0];
}
/* 要他自己選單位(Wei 12-28):存檔有過沒記幣別的本金、表上兩種幣以上、還沒選過。選之前單位空著,打的數字只記在 G.fundDraft,
   不進 sizing 也不存,所以算不出金額、套用不了;選了才連同單位一起存 */
function mgFundAskCcy() {
  const G = mgBag(), cs = mgTableCcys();
  return !!G.sizing.fundAsk && G.sizing.fund === null && cs.length > 1 && cs.indexOf(G.unitPick) < 0;
}
/* 畫面上的單位與 mpsRows 算金額用的幣是同一支(稽核 M5):存檔的幣或還沒填數字時先選的單位(G.unitPick,
   只記在這一袋、撐過輪詢重畫)在表上就用它,否則是預設(改讀;不等值時 mgUnitReread 擋套用)。null = 等他自己選(mgFundAskCcy) */
function mgSzFundCcy() {
  if (mgFundAskCcy()) return null;
  const G = mgBag(), s = G.sizing, cs = mgTableCcys(), want = s.fund !== null ? s.fundCcy : G.unitPick;
  return want && cs.indexOf(want) >= 0 ? want : mgFundDefault(cs);
}
/* 存檔的幣不在表上、改讀成不等值的幣:回 { a: 存的, b: 讀成的 },〔套用金額〕停用到用戶動過數字或單位(那一下就把新的幣存進去)。
   USD、USDT、USDC 之間不算。每次畫的時候算,存檔不先改寫 */
const MG_USDISH = ["USD", "USDT", "USDC"];
function mgUnitReread() {
  const s = mgBag().sizing; if (s.fund === null) return null;
  const a = s.fundCcy, b = mgSzFundCcy();
  return a === b || (MG_USDISH.indexOf(a) >= 0 && MG_USDISH.indexOf(b) >= 0) ? null : { a, b };
}
// 這份建議有沒有真的經過匯率(spec display-ccy §5.6):有一列金額不是 0、那一列的幣不等於投入資金的幣
function mpsConvAny(d, any) {
  return d.rows.some((r) => { const c = r.spec ? TR_TXF_CCY : r.unit && r.unit !== TR_ZONE_UNKNOWN ? r.unit : null; return (any || !!r.money) && !!c && c !== d.ccy; });
}
// 投入資金:整數部分千分位,小數照存的(12345.67 → 12,345.67)
function mgFundText(v) { const [i, d] = String(v).split("."); return Number(i).toLocaleString("en-US") + (d ? "." + d : ""); }
// 打字時整數部分加千分位、小數照打的留著;游標落回同一個數字後面(同網頁 mgFundFormat)
function mgFundFormat(inp) {
  const raw = inp.value, caret = inp.selectionStart === null ? raw.length : inp.selectionStart, before = raw.slice(0, caret).replace(/[^\d.]/g, "").length;
  let v = raw.replace(/[^\d.]/g, "");
  const dot = v.indexOf("."), int = (dot < 0 ? v : v.slice(0, dot)).replace(/^0+(?=\d)/, "").slice(0, 15);
  v = (int ? Number(int).toLocaleString("en-US") : "") + (dot < 0 ? "" : "." + v.slice(dot + 1).replace(/\./g, ""));
  inp.value = v;
  let n = 0, at = 0;
  while (at < v.length && n < before) { if (/[\d.]/.test(v[at])) n++; at++; }
  try { inp.setSelectionRange(at, at); } catch (_) { }
  return v;
}
function mgSzTargetText(s, m) { const v = s.target[m]; return v === null ? "" : String(Number(v.toFixed(2))); }
// 主機給得出的口徑:最大回撤要權重序列、目標波動要歷史波動;固定槓桿永遠可以
function mgSzMethodOk(m) { const p = mpsProp(); return m === "mdd" ? !!mpsSeriesOf(p) : m === "vol" ? mpsHistVolOf(p) !== null : true; }
function mgSzField(cls, id, mode, label, unit) {
  const l = trEl("label", "mg-szf " + cls); if (label) l.appendChild(trEl("span", "", label));
  const inp = trEl("input"); inp.type = "text"; inp.id = id; inp.inputMode = mode; inp.autocomplete = "off"; inp.spellcheck = false; l.appendChild(inp);
  const u = l.appendChild(trEl("span", "ccy", unit));
  return { wrap: l, input: inp, unit: u };
}
// 投入資金那一格的單位設成算金額的幣(下拉設值、純文字改字;值一樣就不動,展開中的下拉不受影響)
function mgSzUnitSync() {
  const E = mgBag().sz, c = mgSzFundCcy() || ""; if (!E || !E.fu) return;
  if (E.fu.tagName === "SELECT") { if (E.fu.value !== c) E.fu.value = c; } else if (E.fu.textContent !== c) E.fu.textContent = c;
}
// 輪詢重畫會換掉輸入框:記下焦點與游標,畫完放回去
function mgFocusKeep(box) {
  const a = document.activeElement;
  return a && box.contains(a) && (a.id === "mg-fund" || a.id === "mg-t" || a.id === "mg-fund-unit") ? { id: a.id, value: a.value, start: a.selectionStart, end: a.selectionEnd } : null;
}
/* 單位下拉不寫回重畫前的值:重畫後表上的幣可能變了,寫回舊值會讓畫面單位≠算金額的幣(網頁稽核 12-12 必改 1),設成 mgSzFundCcy() */
function mgFocusBack(k) {
  const b = k ? $(k.id) : null; if (!b || !b.getClientRects().length) return;
  if (b.tagName === "SELECT") { b.value = mgSzFundCcy() || ""; b.focus({ preventScroll: true }); return; }
  b.value = k.value; b.focus({ preventScroll: true }); try { b.setSelectionRange(k.start, k.end); } catch (_) { }
}
/* 部位大小攤在頁面上(spec portfolio-optimize-lite §3,同網頁 mgBuildPage):投入資金、口徑三選一、目標值、〔套用金額〕一列,預覽與原因句一列,
   下面是策略／權重／金額表與移動窗格回測。改投入資金、口徑、目標只走 mgSzRecalc,不整區重建 */
function mgBuildPage(box, blocked) {
  const S = TR, G = mgBag(S);
  if (G.err && !blocked) box.appendChild(trEl("p", "mg-err", G.err));
  box.appendChild(mgWarns());
  const szw = trEl("div", "mg-szw"), sz = trEl("div", "mg-sz");
  const fund = mgSzField("mg-fund", "mg-fund", "decimal", t("mg.fund"), mgSzFundCcy() || "");
  const shown = mgFundAskCcy() ? G.fundDraft : G.sizing.fund;
  fund.input.value = shown === null ? "" : mgFundText(shown);
  const save = (patch) => { G.sizing = Object.assign({}, G.sizing, patch); G.sizingSet = true; mgSave(S, MG_SIZE_KEY, G.sizing); G.segWhy = null; };
  const sized = () => trackFeature("mg_sizing_set");   // 填完一格(change)或換了單位才送;沒有框可開了,mg_sizing_open 不再送
  /* 表上兩種幣以上(台幣與加密混做)單位可選;一種就是純文字(不是停用的下拉,spec display-ccy §5.1／§5.2)。改單位時數字不換算;
     還沒填數字時選的單位記在 G.unitPick,填下數字那一刻連同單位一起存 */
  const units = mgTableCcys(); let unitSel = null;
  if (units.length > 1) {
    const uw = trEl("span", "mg-unit"); unitSel = uw.appendChild(trEl("select")); unitSel.id = "mg-fund-unit"; unitSel.dataset.fk = "mg-fund-unit"; unitSel.setAttribute("aria-label", t("mg.fundUnit"));
    units.forEach((c) => { const o = unitSel.appendChild(trEl("option", "", c)); o.value = c; });
    let ask = null;   // 不代選:「選幣別」只在還沒選時有,選了就拿掉(select 的寬照最寬的選項,留著會一直佔數字的位子)
    if (mgFundAskCcy()) { ask = trEl("option", "", t("mg.pickCcy")); ask.value = ""; ask.disabled = true; ask.hidden = true; unitSel.insertBefore(ask, unitSel.firstChild); sz.classList.add("mg-pick-ccy"); }
    unitSel.value = mgSzFundCcy() || "";
    unitSel.addEventListener("change", () => {
      if (ask) { ask.remove(); ask = null; sz.classList.remove("mg-pick-ccy"); }
      if (mgFundAskCcy() && G.fundDraft !== null) { save({ fund: G.fundDraft, fundCcy: unitSel.value }); G.fundDraft = null; }
      else if (G.sizing.fund === null) G.unitPick = unitSel.value; else save({ fundCcy: unitSel.value });
      G.segWhy = null; G.szCcy = mgSzFundCcy(); mgSzRecalc(); sized();
    });
    fund.wrap.replaceChild(uw, fund.unit);
  }
  fund.input.addEventListener("input", () => {
    const n = mgSizeNum(mgFundFormat(fund.input), /\s*[A-Za-z]+$/);
    if (mgFundAskCcy()) { G.fundDraft = n; G.segWhy = null; mgSzRecalc(); return; }
    // 清空:回到沒填,單位回到預設;自己選過單位的那種人留著他選的(不然刪掉重打就跳回預設的幣)
    if (n === null) G.unitPick = G.sizing.fundAsk && units.length > 1 ? mgSzFundCcy() : null;
    save(n === null ? { fund: null, fundCcy: null } : { fund: n, fundCcy: mgSzFundCcy() });   // 沒填就是 null,不代填;幣別在填下去那一刻定(改讀的那一下就存成讀成的幣)
    G.szCcy = mgSzFundCcy(); mgSzUnitSync(); mgSzRecalc();
  });
  fund.input.addEventListener("change", sized);
  // 三選一不掛標籤(免得跟工具列的〔方法〕撞名);一組一個 Tab 停點,方向鍵換選項(spec §8-4)
  const seg = trEl("div", "mg-size-seg mg-seg"); seg.setAttribute("role", "radiogroup"); seg.setAttribute("aria-label", t("sz.title"));
  const tf = mgSzField("mg-t", "mg-t", "decimal", "", "%");
  // 主機給不出的口徑是灰的:點了把原因寫進鈕下那一句,不選它(spec §8-3)
  const pick = (m, byKey) => {
    if (mpsProp() && !mgSzMethodOk(m)) { G.segWhy = m === "vol" ? mpsNoVolKey() : mpsNoSeriesKey(); mgSzRecalc(); return; }
    G.segWhy = null;
    if (m !== G.sizing.method) { save({ method: m }); sized(); }
    mgSzRecalc(); if (!byKey) tf.input.focus();
  };
  MPS_METHODS.forEach((m) => {
    const b = trEl("button", "", t({ vol: "sz.m.vol", mdd: "sz.m.mdd", lev: "sz.m.lev" }[m])); b.type = "button"; b.setAttribute("role", "radio"); b.dataset.m = m; b.dataset.fk = "mg-seg-" + m;
    b.addEventListener("click", () => pick(m, false));
    seg.appendChild(b);
  });
  seg.addEventListener("keydown", (e) => {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const bs = [...seg.children], i = bs.indexOf(document.activeElement), b = bs[(Math.max(i, 0) + step + bs.length) % bs.length];
    b.focus(); pick(b.dataset.m, true);
  });
  tf.input.addEventListener("input", () => {
    const m = G.sizing.method; if (!m) return;
    const v = (tf.input.value = tf.input.value.replace(/[^\d.]/g, ""));
    save({ target: Object.assign({}, G.sizing.target, { [m]: mgSizeNum(v, /\s*[%×xX]$/) }) }); mgSzRecalc();
  });
  tf.input.addEventListener("change", sized);
  // 「套用金額」與「計算中…」疊在同一格、只顯示一種:鈕寬取較寬的那個,切換時不位移
  const ap = trEl("button", "btn-fill mg-apply"); ap.type = "button"; ap.dataset.fk = "mg-apply"; ap.id = "mg-apply"; ap.setAttribute("aria-describedby", "mg-apply-why");
  ap.appendChild(trEl("span", "lbl", t("mg.apply")));
  const busy = ap.appendChild(trEl("span", "lbl-busy")), sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); busy.append(sp, t("mg.busy"));
  ap.addEventListener("click", () => mgApply(ap));
  // 預覽與原因句:寬的時候同一列(左預覽、右原因);窄的時候這層攤平,各回自己的格
  const msg = trEl("div", "mg-msg"), pv = msg.appendChild(trEl("div", "mg-pv")), why = msg.appendChild(trEl("div", "mg-apply-why")); why.setAttribute("role", "status");
  sz.append(fund.wrap, seg, tf.wrap, ap, msg); szw.appendChild(sz); box.appendChild(szw);
  const wrap = box.appendChild(trEl("div", "pf-scroll"));
  G.sz = { sz, seg, tWrap: tf.wrap, t: tf.input, unit: tf.unit, fu: unitSel || fund.unit, pv, why, ap, wrap, tFor: null };
  mgSzRecalc();
  // 〔跑回測〕在自己的區標題列右側;停用條件與流程照舊
  const bt = trEl("button", "btn-out mg-bt-run", t("mg.btRun")); bt.type = "button"; bt.dataset.fk = "mg-bt";
  const reason = blocked ? null : mgBtBlockReason();
  bt.disabled = blocked || !!reason || mgRunning() || G.btSending;
  bt.title = reason || t("mg.btTip");
  bt.addEventListener("click", mgRunBacktest);
  const head = box.appendChild(trSec(trEl("span", "label", t("mg.secBt")), bt)); head.classList.add("mg-bt-head");
  // 跑回測前在等更新績效(Wei 10-14,同網頁):標題列下一行講在等哪一支,後面「先用目前數字跑」。手動重算的那一行在工具列(mgToolbar)
  const W = G.wait.bt;
  if (W && W.left.length) {
    const line = trEl("div", "mg-wait"), n = W.left.length;
    line.appendChild(trEl("span", "", t("mg.waitPrefixBt") + (n === 1 ? t("mg.waitOne", { name: trDisplay(W.left[0]) }) : t("mg.waitMany", { name: trDisplay(W.left[0]), n, more: n - 1 }))));
    const b = trEl("button", "btn-quiet", t("mg.runNow")); b.type = "button"; b.dataset.fk = "mg-run-now-bt"; b.addEventListener("click", () => mgRunNow("bt"));
    line.appendChild(b); box.appendChild(line);
  }
  box.appendChild(mgBacktestSec());
}
function mgWhySet(why, nodes, isErr) {
  why.textContent = ""; why.classList.toggle("err", !!isErr);
  nodes.forEach((x) => why.appendChild(x));
  if (nodes.length) nodes[0].id = "mg-apply-why";
}
// 部位大小那一列、預覽、表、套用鈕與鈕下那一句:填了就只重算這幾塊(同網頁 mgSzRecalc)
function mgSzRecalc() {
  const G = mgBag(), E = G.sz; if (!E || !E.ap.isConnected) return;
  const s = G.sizing, m = s.method, busy = mgOptWaiting(G) && !G.optWaiting, prop = mpsProp();
  [...E.seg.children].forEach((b, i) => {
    const on = b.dataset.m === m; b.setAttribute("aria-checked", on ? "true" : "false"); b.tabIndex = on || (!m && i === 0) ? 0 : -1;
    if (prop && !mgSzMethodOk(b.dataset.m)) b.setAttribute("aria-disabled", "true"); else b.removeAttribute("aria-disabled");
  });
  E.tWrap.hidden = !m; E.sz.classList.toggle("no-t", !m);
  if (m && E.tFor !== m) { E.tFor = m; E.t.value = mgSzTargetText(s, m); E.t.setAttribute("aria-label", t({ vol: "sz.t.vol", mdd: "sz.t.mdd", lev: "sz.lev" }[m])); E.unit.textContent = m === "lev" ? "×" : "%"; }
  // 預覽兩個數(槓桿、年化波動、最大回撤扣掉口徑本身那一項);算不出來的不印
  E.pv.textContent = "";
  if (prop) {
    const days = [prop.vol_window_days, prop.history_days].filter((v) => typeof v === "number" && isFinite(v) && v > 0)[0];
    mpsPreview(s).forEach((c) => {
      if (c.v === null) return;
      const it = trEl("span", ""), k = it.appendChild(trEl("span", "", t({ lev: "sz.lev", vol: "sz.pv.vol", mdd: "sz.pv.mdd" }[c.k])));
      if (c.k === "vol" && days) k.title = t("sz.pv.volTip", { n: String(Math.round(days)) });
      if (c.k === "mdd") k.title = t("sz.pv.mddTip");
      it.appendChild(trEl("b", c.warn ? "warn" : "", c.v)); E.pv.appendChild(it);
    });
  }
  E.ap.classList.toggle("is-busy", busy);   // 計算中:轉圈與字在鈕裡,鈕下那一句空著
  E.ap.setAttribute("aria-describedby", G.optWaiting && G.wait.opt && G.wait.opt.left.length ? "mg-opt-wait" : "mg-apply-why");   // 等更新績效:原因由等待那一行講
  E.wrap.textContent = ""; mgWhySet(E.why, [], false);
  if (prop) {
    mgSuggestTable(E.wrap, E.ap, E.why);
    // 算完:變了的數字閃一次中性底,只閃數字那一小塊(合計也閃);減少動態時 CSS 不閃
    const cells = {};
    E.wrap.querySelectorAll("tbody tr").forEach((tr) => {
      const nm = tr.querySelector(".key [title]"), td = [...tr.querySelectorAll("td.n")], key = nm ? "n:" + nm.title : tr.classList.contains("total") ? "total" : null;
      if (!key || !td.length) return;
      const now = td.map((x) => x.textContent), was = G.optCells[key] || [];
      cells[key] = now;
      if (G.optFlash) now.forEach((text, i) => { if (was[i] !== text && text && text !== "—") { const f = trEl("span", "mg-flash"); while (td[i].firstChild) f.appendChild(td[i].firstChild); td[i].appendChild(f); } });
    });
    G.optCells = cells; if (!G.optWaiting) G.optFlash = false;   // 等更新績效時表照舊,閃留給算完那一次
  } else mgSzPlaceholder(busy);
  if (G.segWhy) mgWhySet(E.why, [trEl("span", "", t(G.segWhy))], false);
}
// 還沒有權重(沒選方法、計算中、算不出來):表照畫,數字「—」或骨架;0 檔不畫表(spec §8-5)。套用停用,鈕下講原因
function mgSzPlaceholder(busy) {
  const G = mgBag(), E = G.sz, s = G.sizing, sized = s.fund !== null && !!s.method && s.target[s.method] !== null, names = mgMembers();
  E.ap.disabled = true;
  if (names.length) {
    const tbl = trEl("table", "pf-tbl zoned mg-tbl"), zs = [...new Set(names.map((n) => (trCtStored(n) ? TR_ZONE_LOTS : trZoneOf(n))))], hu = zs.length === 1 ? trZoneUnit(zs[0]) : null;
    if (busy) tbl.setAttribute("aria-busy", "true");
    tbl.appendChild(trHead([[t("tr.col.strategy"), ""], [t("mg.colWeight"), "n"], [...trAmtCol(hu), t("mg.propTip") + (zs.some((z) => z !== TR_ZONE_UNKNOWN && (z === TR_ZONE_LOTS ? TR_TXF_CCY : z) !== mgSzFundCcy()) ? t("mg.propTipConv") : "") + (zs.indexOf(TR_ZONE_LOTS) >= 0 ? t("mg.propTipLots") : "")]]));
    const num = (wait, cls) => { const td = trEl("td", wait ? "n" : "n na", wait ? "" : "—"); if (wait) td.appendChild(trEl("span", "sk mg-sk" + (cls ? " " + cls : ""))); return td; };
    const tb = document.createElement("tbody");
    names.forEach((n) => { const r = document.createElement("tr"), key = trEl("td", "key"), nm = trStratName(n); nm.title = trDisplay(n); key.appendChild(nm); r.append(key, num(busy, ""), num(busy && sized, "amt")); tb.appendChild(r); });
    const tbT = document.createElement("tbody"), rT = trEl("tr", "total"), l = trEl("td", "", t("tr.total")); l.colSpan = 2;
    rT.append(l, busy && sized ? num(true, "amt") : trEl("td", "n", "")); tbT.appendChild(rT);
    tbl.append(tb, tbT); E.wrap.appendChild(tbl);
  }
  const err = mgOptErrNow(G);
  if (err) {
    const retry = trEl("button", "btn-quiet busy-fix", t("lib.retry")); retry.type = "button"; retry.dataset.fk = "mg-retry";
    retry.addEventListener("click", () => { G.optErr = null; mgRunOptimize("retry"); if (!G.optBusy) { TR.sig.opt = null; mgPaint(); } });   // 這時跑不了(方法被拿掉等):照現況重畫,講新的原因
    mgWhySet(E.why, [trEl("span", "", err), retry], true);
    return;
  }
  if (busy || G.optWaiting || mgBlocked()) return;   // 計算中鈕裡有字;等更新績效由等待那一行講;機器落後由頁頂的警示條講
  const block = names.length && G.alloc ? mgOptBlockReason() : null, sh = mgShort();
  if (block) { mgWhyFill(E.why, block, { link: "mg.why.tbMethod", go: "method" }, "mg-why-fix"); mgWhyHost(E.why).id = "mg-apply-why"; return; }   // 選的方法不在了、參數有空格:連到〔方法〕
  if (names.length && G.alloc && sh) { mgWhyFill(E.why, t("mg.shortOpt"), { link: "mg.why.tbMethod", go: "method" }, "mg-why-fix"); mgWhyHost(E.why).id = "mg-apply-why"; return; }   // 資料不足:警示條收掉後只剩這句,自己帶〔方法〕連結(同網頁)
  // 這一組送過、權重後來被別的計算換掉:不自己重送(mgOptAuto),給手動重算(同網頁 workspace_mg_why_replaced)。
  // 雲端主機沒連上、清單還沒到時重算也送不出去,照下面講 mg.applyWhyWait
  const live = TR.listLoaded && (TR.env !== "cloud" || !!(TR.st && TR.st.alive));
  if (names.length && G.alloc && live && G.optTried === mgOptSig()) { mgWhyFill(E.why, t("mg.why.replaced"), { go: "run" }, "mg-why-fix"); mgWhyHost(E.why).id = "mg-apply-why"; return; }
  const needs = !names.length ? t("mg.needStrat") : !G.alloc ? t("mg.needAlloc") : t("mg.applyWhyWait");   // 都不是 = 送不出去(雲端主機沒連上、清單還沒到):停用也要有原因
  mgWhySet(E.why, [trEl("span", "", needs)], false);
}
// 權重分配表「策略｜權重｜金額」(Wei 10-13);分區同金額表,單位只寫在區標題;金額 = 套用時寫進主機的數
function mgSuggestTable(wrap, ap, why) {
  const d = mpsRows(), stored = trStored() || {}, byName = {}; d.rows.forEach((r) => { byName[r.name] = r; });
  const zoneOf = (n) => (byName[n].spec ? TR_ZONE_LOTS : byName[n].unit || TR_ZONE_UNKNOWN);
  const names = d.rows.map((r) => r.name), zones = trZoneOrder(names.map(zoneOf), trPoVenue(), trMultZone(trPoVenue(), trPoUnit(), names.map(zoneOf)));
  const multi = zones.length > 1, hu = multi ? null : trZoneUnit(zones[0]);
  const hasLots = zones.indexOf(TR_ZONE_LOTS) >= 0, tbl = trEl("table", "pf-tbl zoned mg-tbl");
  // 換算方式只寫這一處(金額欄頭的 title);「換成該區單位」只在有一區的幣跟投入資金不同(真的經過匯率)時寫(spec display-ccy §5.6)
  tbl.appendChild(trHead([[t("tr.col.strategy"), ""], [t("mg.colWeight"), "n"], [...trAmtCol(hu), t("mg.propTip") + (mpsConvAny(d, true) ? t("mg.propTipConv") : "") + (hasLots ? t("mg.propTipLots") : "")]]));
  const next = {}; let quoteMissing = false, changed = false, underTwd = 0;
  d.rows.forEach((r) => {
    next[r.name] = r.spec ? (r.money === null ? null : r.lots) : r.native === null ? null : Math.round(r.native);
    if (r.money !== null && next[r.name] === null) quoteMissing = true;
    if (next[r.name] !== null && next[r.name] !== (stored[r.name] || 0)) changed = true;
    if (r.spec && mgCt(r.name) !== trCtStored(r.name)) changed = true;
  });
  zones.forEach((z) => {
    const tb = document.createElement("tbody");
    if (multi) {
      const g = trEl("tr", "grp"), c = trEl("td", "grp-l" + (z === TR_ZONE_LOTS || z === TR_ZONE_UNKNOWN ? " cjk" : ""), trZoneLabel(z)), ns = names.filter((n) => zoneOf(n) === z);
      const money = z !== TR_ZONE_LOTS && z !== TR_ZONE_UNKNOWN && ns.length >= 2;
      c.colSpan = money ? 2 : 3; g.appendChild(c);
      if (money) g.appendChild(trEl("td", "n", ns.some((n) => next[n] === null) ? "" : trFmt(ns.reduce((a, n) => a + next[n], 0))));
      tb.appendChild(g);
    }
    names.filter((n) => zoneOf(n) === z).forEach((n) => {
      const r = byName[n], row = document.createElement("tr"), key = trEl("td", "key"), nm = trStratName(n);
      nm.title = trDisplay(n); key.appendChild(nm);
      // 台指期列:同配置分頁的合約下拉,選單口數照這張表的金額換算;在這裡改不動配置,按「套用金額」才連合約一起寫進主機
      if (r.spec && trCtGate(n)) key.appendChild(ctTrigger("opt", n, mgCt(n), (root) => {
        const G = mgBag(); if (root === trCtStored(n)) delete G.ctEdits[n]; else G.ctEdits[n] = root;
        trackFeature("contract_switch"); TR.sig.opt = null; mgPaint(); ctFocus("opt", n);
      }, (root) => { if (r.money === null) return null; if (r.money === 0) return 0; const px = trTxfPrice(); return r.moneyTwd != null && px ? trRoundLots(r.moneyTwd / (px * TR_TXF_SPECS[root].cv)) : null; }));
      const nx = next[n], cell = trEl("td", "n");
      if (nx === null) cell.textContent = "—";
      // 權重換成台指期不到一口(取整成 0):列上直接講,表底講少投多少(同網頁)
      else if (r.spec && nx === 0 && r.moneyTwd > 0) { cell.textContent = t("mg.lotsUnder"); underTwd += r.moneyTwd; }
      else if (r.spec) { cell.textContent = trLotsFmt(nx, false); const m = nx ? trTxfRefMoney(r.spec, nx, trTxfPrice()) : null; if (m != null) cell.title = t("tr.lotsNotionalTip", { amt: trFmt(Math.round(m)) }); }
      else cell.textContent = trFmt(nx);
      row.append(key, trEl("td", "n", (mgWeightPct(r.w) || "0") + "%"), cell);
      tb.appendChild(row);
    });
    tbl.appendChild(tb);
  });
  /* 表底合計:套用後的合計(= 確認框「目標」那一欄的合計)加回投入資金的幣(mpsFootTotal;它對的是上面那筆投入資金,同一張表上下兩個單位會被直接拿來比,QA R3-15)。
     兩區以上「≈ 數字」、代碼寫在數字後;只有一區時單位在欄頭(口數區的合計是名目,單位跟著數字寫)。任一列換不回來畫「—」 */
  const tbT = document.createElement("tbody"), rT = trEl("tr", "total"), l = trEl("td", "", t("tr.total")); l.colSpan = 2;
  const tot = d.eff === null || quoteMissing ? null : mpsFootTotal(d, mpsAmountsPayload(d), multi);
  const tc = trEl("td", "n", tot ? (tot.approx ? "≈ " + trFmt(Math.round(tot.v)) : trFmt(tot.v)) : "—"); if (tot && (multi || hu === t("tr.lotsUnit"))) tc.appendChild(trEl("span", "ccy", d.ccy));
  rT.append(l, tc); tbT.appendChild(rT); tbl.appendChild(tbT);
  wrap.appendChild(tbl);
  if (underTwd > 0) { const conv = mpsConv(underTwd, TR_TXF_CCY, d.ccy), amt = conv === null ? trFmt(Math.round(underTwd)) + " " + TR_TXF_CCY : trFmt(Math.round(conv)) + " " + d.ccy;
    wrap.appendChild(trEl("p", "pf-note", t("mg.lotsUnderFoot", { amt }))); }
  if (d.rows.some((r) => r.spec)) trTxfWant();
  // 套用:算不出來、算出來跟目前全等、儲存生命週期中、讀不到設定、兩邊策略不是同一組都停用
  const G = mgBag();
  // 存檔的幣被改讀成不等值的幣(spec display-ccy §5.3):動過數字或單位才能套用
  const reread = mgUnitReread();
  ap.disabled = !!G.optWaiting || d.eff === null || quoteMissing || !changed || !!TR.save && TR.save !== "failed" || trCfgUnread(trReport()) || trStored() === null || !mgSameAsAmounts() || !TR.listLoaded || (TR.env === "cloud" && !(TR.st && TR.st.alive)) || !!reread;
  const wk = ap.disabled && !G.optWaiting ? mgApplyWhy(d, quoteMissing, changed, reread) : null;   // 等更新績效:鈕下空著,原因在等待那一行
  if (why && wk) {
    const txt = wk === "mg.needTarget" ? t(wk, { t: t({ vol: "sz.t.vol", mdd: "sz.t.mdd", lev: "sz.lev" }[mgBag().sizing.method]) }) : wk === "mg.unitReread" ? t(wk, reread) : t(wk);
    mgWhyFill(why, txt, MG_WHY_FIX[wk], "mg-why-fix"); mgWhyHost(why).id = "mg-apply-why";
  }
  // 用的是上次存下來的匯率(登入失效／雲端讀不到),而且這次真的有換算(spec display-ccy §5.6):表下講是哪一天的,數字是 ≈
  const fv = trFxView(); if (fv.cached && mpsConvAny(d)) wrap.appendChild(trEl("p", "pf-note", t("mg.fxCached", { d: new Date(fv.cached).toISOString().slice(0, 10) })));
}
/* 「套用金額」停用的原因(依序取第一個成立的;每一條停用條件都有字)。讀不到設定排第一:那時 trNames() 是空的,不能講成「配置 0 檔」。
   缺匯率時分開講:沒登入／登入失效 → 叫人登入;登入正常 → 缺台幣匯率;幣別未定的列講幣別;都不是才是等台指期報價。
   存檔的幣被改讀(reread)排在現有原因之後:那些都不成立、鈕本來會亮時才輪到它(spec display-ccy §5.3) */
function mgApplyWhy(d, quoteMissing, changed, reread) {
  if (trCfgUnread(trReport()) || trStored() === null) return "mg.applyWhyUnread";
  if (!mgSameAsAmounts()) return "mg.applyDiffSet";
  if (quoteMissing) {
    if (d.rows.some((r) => r.fxMissing)) return mgFxWhy();
    const unk = d.rows.filter((r) => !r.spec && r.money && r.native === null).map((r) => r.name);
    return unk.length ? trUnknownWhyKey(unk, (trReport() || {}).states) : "mg.applyWhyQuote";
  }
  if (d.eff === null) return !d.gap || d.gap === "mg.needSize" ? "mg.needFund" : d.gap;   // 照頁面上那三格的順序講缺哪一格:投入資金 → 口徑 → 目標值
  if (TR.save && TR.save !== "failed") return trSaveHere(TR) ? "tr.saving" : "mg.applyWhyWait";
  if (!TR.listLoaded || (TR.env === "cloud" && !(TR.st && TR.st.alive))) return "mg.applyWhyWait";
  if (!changed) return "mg.applyWhySame";
  if (reread) return "mg.unitReread";
  return "mg.applyWhyWait";
}
/* 原因句的補救連結(mockup apply-why-links):有事能做才連,等一下就好的不在表上。link 是句中要畫底線的字,不在句中就接在句尾;沒寫 link = 整句都是連結。go: run 只出字、不連(〔重算權重〕只住工具列)。
   部位大小那三格就在鈕左邊,缺哪一格直接講、不出連結(spec portfolio-optimize-lite §2,同網頁)。
   優化清單沒有下單鎖,所以 pick 開的是配置的選擇策略框、預勾優化這組,鎖照配置的算,不一鍵寫 picked */
const MG_WHY_FIX = {
  "mg.applyDiffSet": { go: "pick", link: "mg.why.alloc" },
  "sz.staleMdd": { go: "run" },
  "sz.oldMdd": { go: "update", link: "mg.why.updCloud" },
  "mg.applyWhyLogin": { go: "login", link: "mg.why.signin" }, "mg.applyWhyFxOld": { go: "login", link: "mg.why.signinUpd" },
};
// 鈕的描述掛哪:只含原因字的那段;連結打頭時後段是半句(「才拿得到匯率」),掛整行才念得完整
function mgWhyHost(why) { const first = why.firstElementChild; return first.tagName === "BUTTON" && first.nextElementSibling ? why : first; }
function mgWhyParts(text, link) {
  if (link === text) return { pre: "", link, post: "" };
  const i = text.indexOf(link);
  return i < 0 ? { pre: text + "\u00a0\u00a0", link, post: "" } : { pre: text.slice(0, i), link, post: text.slice(i + link.length) };
}
// 現在按得動才出連結:開框的函式碰到不能開時是靜默不開的,畫了等於一顆死鈕
function mgWhyCan(fix) {
  const G = mgBag();
  if (fix.go === "pick") return !trPickOff();
  if (fix.go === "method") return !!G.params;
  if (fix.go === "run") return !mgBlocked() && !mgOptBlockReason() && !G.optBusy && mgMembers().length > 0;
  if (fix.go === "update") { if (TR.env !== "cloud") return false; const c = upNow().cloud; return !!(c && c.link); }   // 換檔中／已停:upCloudUpdate 靜默不動;回合中(disabled)它自己講原因,留著
  return true;
}
// go:"run" 一律只出字:〔重算權重〕只住工具列那一顆(mgRerunLine;designer 11-21,同網頁 mgWhyFill)
function mgWhyFill(el, text, fix, fk) {
  el.textContent = "";
  if (!fix || fix.go === "run" || !mgWhyCan(fix)) { el.appendChild(trEl("span", "", text)); return el; }
  const p = mgWhyParts(text, fix.link ? t(fix.link) : text), b = trEl("button", "btn-quiet busy-fix", p.link);
  b.type = "button"; b.dataset.fk = fk;
  if (fix.go === "login") signInLabel(b, p.link);   // 輪詢重畫:等待中這顆要還是「取消等待」,按了才有反應
  if (fix.go === "pick" || fix.go === "method") b.setAttribute("aria-haspopup", "dialog");
  b.addEventListener("click", () => mgWhyGo(fix, b));
  if (fix.go === "update" && upcRingOn(fk)) btnBusy(b, true);   // 更新雲端主機刷新中:輪詢重畫時環照記號畫回來
  if (p.pre) el.appendChild(trEl("span", "", p.pre));
  el.appendChild(b);
  if (p.post) el.appendChild(trEl("span", "", p.post));
  if (fix.go === "login") mgWhyWait(b);
  return el;
}
/* 等待登入時連結字是「取消等待」,接原因句的前後段會變錯話:只留這顆。planSignIn／planLogin 只換鈕字不重畫,由 mgWhySignSync 跟上 */
function mgWhyWait(b) { const wait = b.textContent === t("oauth.cancel"); [...b.parentElement.children].forEach((x) => { if (x !== b) x.hidden = wait; }); }
function mgWhySignSync() { document.querySelectorAll("button.busy-fix[data-signin]").forEach(mgWhyWait); }
function mgWhyGo(fix, b) {
  trackFeature("mg_why_fix");
  if (fix.go === "pick") psOpen(b, "amounts", false, { check: mgMembers() });
  else if (fix.go === "method") mgMethodOpen(b);
  else if (fix.go === "update") upCloudUpdate(b);
  else planSignIn(b);
}
// 輪詢重畫會換掉連結本身:框關掉時憑 data-fk 找現在那一顆;已經沒有了回 false
function mgWhyFocus() { const b = $("po-opt").querySelector('[data-fk="mg-why-fix"]'); if (b && b.offsetParent) { b.focus(); return true; } return false; }
function mgFxWhy() {
  const c = typeof TR_BAGS !== "undefined" && TR_BAGS.cloud.st ? TR_BAGS.cloud.st.cloud : null;
  if (trFxView().expired) return "mg.applyWhyFxOld";   // 上次存下的匯率超過 30 天:不再拿來換算
  return !c || c.code === "NO_LOGIN" || c.code === "REVOKED" || c.code === "NO_APP_SECRET" ? "mg.applyWhyLogin" : "mg.applyWhyFx";
}
// 套用金額:建議寫進配置分頁的未儲存值,走同一個確認框與 amounts(trCfOpen);取消就把未儲存值還原
function mgApply(opener) {
  trPoGone();   // 草稿是已解除的帳戶的就先丟掉,不併進這次套用
  const S = TR, G = mgBag(S);
  if (!mgProposal() || (S.save && S.save !== "failed") || trCfgUnread(trReport()) || !mgSameAsAmounts() || mgUnitReread()) return;   // 改讀成不等值的幣:鈕已停用,這裡是第二道
  const d = mpsRows();
  if (d.eff === null || d.rows.some((r) => (r.spec ? r.lots === null : r.native === null))) return;   // 缺報價時台期列 lots、匯率失效時其他列 native 是 null,不能把「未知」送成 0;防線不只靠按鈕 disabled
  const payload = mpsAmountsPayload(d), names = Object.keys(payload);
  if (!names.length) return;   // 零成員的 payload 是 {} = 清空整個組合,不送
  const stored = trBase() || {}, before = Object.assign({}, S.edits), beforeCt = Object.assign({}, S.ct.edits), beforeBasis = Object.assign({}, S.ct.basis);
  names.forEach((n) => {
    if (payload[n] !== (stored[n] || 0)) S.edits[n] = payload[n]; else delete S.edits[n];
    if (!trCtStored(n)) return;
    if (mgCt(n) !== trCtStored(n)) S.ct.edits[n] = mgCt(n); else delete S.ct.edits[n];
    delete S.ct.basis[n];
  });
  trackFeature("mg_apply");
  trCfOpen({ names: trNames(), stored: trBase(), opener, source: "optimize", fxConv: mpsConvAny(d), acct: trPoAcctHere(),
    onCancel: () => { S.edits = before; S.ct.edits = beforeCt; S.ct.basis = beforeBasis; S.sig.cfg = null; },
    // 存成功就回配置分頁,剛改的金額格閃一下;優化自己換的合約交回配置(存著的就是它了)
    onSaved: (sending, was) => { Object.keys(sending).forEach((n) => { if (sending[n] !== (was[n] || 0)) S.flash[n] = Date.now(); }); G.ctEdits = {}; if (TR === S && S.view === "po") poSetTab("cfg"); } });
}
// 移動窗格回測:跑中 / 結果 / 失敗;沒跑過、沒在跑、也沒錯:整段不出現(Wei 10-13)
function mgBacktestSec() {
  const frag = document.createDocumentFragment(), G = mgBag(), jobAny = mgJobAny(), running = (jobAny && jobAny.status === "running") || G.btSending;
  const job = mgJob();
  if (!running && !mgBacktest() && !(job && job.status === "error")) return frag;   // 只剩標題列與〔跑回測〕(mgBuildPage 畫)
  if (running) {
    const panel = trEl("div", "run-panel"), row = trEl("div", "run-row"), sp = trEl("span", "spin16");
    /* 還在等更新績效、回測還沒送出:寫「等更新績效…」,不畫進度條、不寫「回測進行中」;取消照留(同網頁 8fb666c2) */
    if (G.btWaiting) {
      sp.setAttribute("role", "status"); sp.setAttribute("aria-label", t("mg.btWaitPerf")); row.append(sp, trEl("span", "st", t("mg.btWaitPerf")));
      const c0 = trEl("button", "pf-act", t("mg.btCancel")); c0.type = "button"; c0.title = t("mg.btCancelTip"); c0.dataset.fk = "mg-cancel"; c0.addEventListener("click", mgCancelBacktest);
      row.appendChild(c0); panel.appendChild(row); frag.appendChild(panel); return frag;
    }
    sp.setAttribute("role", "status"); sp.setAttribute("aria-label", t("mg.btRunningAria")); row.appendChild(sp);
    const pg = jobAny && jobAny.status === "running" && jobAny.progress && typeof jobAny.progress === "object" ? jobAny.progress : null;
    const day = pg && typeof pg.day === "number" ? pg.day : null, total = pg && typeof pg.total === "number" && pg.total > 0 ? pg.total : null;
    row.appendChild(trEl("span", "st", day !== null && total !== null ? t("mg.btRunningAt", { d: day, t: total }) : t("mg.btRunningAria")));
    const cancel = trEl("button", "pf-act", t("mg.btCancel")); cancel.type = "button"; cancel.title = t("mg.btCancelTip"); cancel.dataset.fk = "mg-cancel";
    cancel.addEventListener("click", mgCancelBacktest);
    row.appendChild(cancel); panel.appendChild(row);
    const pct = day !== null && total !== null ? Math.max(0, Math.min(100, Math.round((day / total) * 100))) : 0;
    const prog = trEl("div", "prog"); prog.setAttribute("role", "progressbar"); prog.setAttribute("aria-valuemin", "0"); prog.setAttribute("aria-valuemax", "100"); prog.setAttribute("aria-valuenow", String(pct));
    const bar = trEl("i"); bar.style.width = pct + "%"; prog.appendChild(bar); panel.appendChild(prog);
    panel.appendChild(trEl("div", "run-meta", pct + "% · " + t("mg.btRandom", { n: MG_RANDOM_N.toLocaleString("en-US") })));
    frag.appendChild(panel);
    return frag;
  }
  // 資料不足已轉成權重分配區的警示條時不重複當錯誤顯示
  if (job && job.status === "error" && !(mgShortDaysOf(job.error) !== null && mgShort())) frag.appendChild(trEl("p", "mg-err", t("mg.btError", { e: mgErrLine(job.error) || t("tr.cmdFailed") })));
  const bt = mgBacktest(); if (!bt) return frag;
  const man = bt.managed && typeof bt.managed === "object" ? bt.managed : {}, rb = bt.random_benchmark && typeof bt.random_benchmark === "object" ? bt.random_benchmark : {};
  // 每個指標各自的「贏過 X% 隨機」(Wei 10-15),附期間注記的參考值、不是判決;舊 workspace 只有 Sharpe 那一個
  const beats = mgBeatsOf(rb), ov = bt.overlap && typeof bt.overlap === "object" ? bt.overlap : null;
  const win = ov && typeof ov.start === "string" && typeof ov.eval_days === "number" ? (LANG === "zh" ? "" : " ") + t("mg.beatsNote", { s: ov.start, n: ov.eval_days }) : "";
  const none = !beats.ret && !beats.sharpe && !beats.mdd && !!ov;   // 三個「贏過」都算不出來:原因在總報酬那一格的提示,不另出一段
  const grid = trEl("div", "mg-stats");
  const stat = (label, v, cls, k) => {
    const c = trEl("div", "mg-stat"), sl = trEl("div", "sl", none && k === "ret" ? "" : label);
    if (none && k === "ret") sl.appendChild(trTipLabel("", label, t("mg.beatsNone")));
    c.append(sl, trEl("div", "sv" + (v === null ? " na" : cls ? " " + cls : ""), v === null ? "—" : v));
    if (beats[k]) {
      const b = trEl("div", "mg-stat-beat"), lab = trTipLabel("mg-beats", t("mg.beats", { p: beats[k] }), t({ ret: "mg.beatsTip.ret", sharpe: "mg.beatsTip.sharpe", mdd: "mg.beatsTip.mdd" }[k]) + win);
      lab.firstChild.dataset.fk = "tip:mg-beat-" + k;   // 三格可能同字(都贏過 85%):重畫後焦點要回到同一格
      b.appendChild(lab); c.appendChild(b);
    }
    return c;
  };
  const tr0 = mgPctText(man["total_return_%"]), dd = mgPctText(man["max_drawdown_%"]);
  grid.append(stat(t("mg.totalReturn"), tr0 && tr0.s, !tr0 ? "" : tr0.v > 0 ? "buy" : tr0.v < 0 ? "sell" : "", "ret"), stat(t("bt.sharpe"), mgSharpeText(man.sharpe), "", "sharpe"),
    stat(t("bt.maxDrawdown"), dd && dd.s, dd && dd.v < 0 ? "sell" : "", "mdd"));
  frag.appendChild(grid);
  const frame = trEl("div", "mg-frame"); frame.appendChild(trEl("div", "chart-cap", t("mg.chartCap")));
  const series = mgWeightSeries(bt), canvas = document.createElement("canvas");
  canvas.className = "mg-canvas" + (series ? " has-weights" : ""); canvas.id = "mg-canvas"; canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", series ? t("mg.chartAriaW") : t("mg.chartAria"));
  frame.appendChild(canvas);
  const legend = trEl("div", "mg-legend");
  [["lg-managed", "mg.legendManaged"], ["lg-band", "mg.legendBand"], ["lg-median", "mg.legendMedian"]].forEach((it) => { const s = trEl("span"); s.append(trEl("i", it[0]), t(it[1])); legend.appendChild(s); });
  frame.appendChild(legend);
  if (series) {
    const wl = trEl("div", "mg-legend lg-weights"); wl.appendChild(trEl("span", "lg-cap", t("mg.legendWeights")));
    series.forEach((sr) => { const s = trEl("span"), sw = trEl("i"); sw.style.background = "var(" + sr.colorVar + ")"; const nm = trEl("span", "lg-name", sr.label); nm.title = sr.label; s.append(sw, nm); wl.appendChild(s); });
    frame.appendChild(wl);
  }
  frag.appendChild(frame);
  return frag;
}
// 逐日權重 → 要畫的堆疊序列(全有或全無);期間平均權重前 3 大配 data-2/3/4,其餘併成「其他 N 支」
function mgWeightSeries(bt) {
  const wh = bt && bt.weights_history, dates = Array.isArray(bt && bt.daily_dates) ? bt.daily_dates : null;
  if (!wh || typeof wh !== "object" || Array.isArray(wh) || !dates || dates.length < 2) return null;
  const names = Object.keys(wh).sort(), n = dates.length;
  if (!names.length || names.some((k) => !Array.isArray(wh[k]) || wh[k].length !== n || wh[k].some((v) => typeof v !== "number" || !isFinite(v)))) return null;
  const mean = new Map(names.map((k) => [k, wh[k].reduce((a, v) => a + v, 0) / n]));
  const top = names.slice().sort((a, b) => mean.get(b) - mean.get(a)).slice(0, 3), rest = names.filter((k) => top.indexOf(k) < 0);
  const out = names.filter((k) => top.indexOf(k) >= 0).map((k, i) => ({ label: trDisplay(k), colorVar: "--color-data-" + (i + 2), values: wh[k] }));
  if (rest.length) out.push({ label: t("mg.legendRest", { n: rest.length }), colorVar: "--chart-rest", values: Array.from({ length: n }, (_, i) => rest.reduce((a, k) => a + wh[k][i], 0)) });
  return out;
}
function mgRgba(name, a) { const h = trToken(name), m = /^#([0-9a-f]{6})$/i.exec(h); if (!m) return h; const v = parseInt(m[1], 16); return "rgba(" + (v >> 16) + "," + ((v >> 8) & 255) + "," + (v & 255) + "," + a + ")"; }
// 累積報酬(%)vs 隨機 p5–p95 帶 + 中位數虛線;下方權重佔比堆疊(y 固定 0–100%)。顏色全讀 token
function mgDrawChart() {
  const canvas = $("mg-canvas"), G = TR.mg;
  if (!canvas || !G || TR.view !== "po" || TR.poTab !== "opt") return;
  const bt = mgBacktest(); if (!bt) return;
  const W = canvas.clientWidth, H = canvas.clientHeight; if (!W || !H) return;
  const sig = String(bt.computed_at) + "|" + W + "x" + H; if (sig === G.chartSig) return; G.chartSig = sig;
  const num = (arr) => (Array.isArray(arr) && arr.every((v) => typeof v === "number" && isFinite(v)) ? arr : null);
  const dates = Array.isArray(bt.daily_dates) ? bt.daily_dates : null, managed = num(bt.managed_cum);
  const rbo = bt.random_benchmark && typeof bt.random_benchmark === "object" ? bt.random_benchmark : {}, band = rbo.band && typeof rbo.band === "object" ? rbo.band : {};
  let p5 = num(band.p5), p95 = num(band.p95), p50 = num(band.p50);
  const dpr = window.devicePixelRatio || 1; canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr); ctx.clearRect(0, 0, W, H); ctx.font = "11px " + trToken("--font-mono");
  if (!dates || !managed || managed.length < 2 || dates.length !== managed.length) return;
  const n = managed.length;
  let bandOff = 0;
  if (!p5 || !p95 || p5.length !== p95.length || p5.length < 2) p5 = p95 = p50 = null;
  else if (p5.length !== n) { bandOff = typeof rbo.band_start === "string" ? dates.indexOf(rbo.band_start) : -1; if (bandOff < 0 || bandOff + p5.length > n) p5 = p95 = p50 = null; }
  if (p50 && (!p5 || p50.length !== p5.length)) p50 = null;
  const series = mgWeightSeries(bt), padL = 8, padR = 56, padT = 12, padB = 22, gap = series ? 24 : 0, h2 = series ? 90 : 0;
  const iw = W - padL - padR, ih = H - padT - padB - gap - h2; if (ih <= 0) return;
  let min = 0, max = 0; managed.concat(p5 || [], p95 || [], p50 || []).forEach((v) => { if (v < min) min = v; if (v > max) max = v; });
  const span = max - min || 1; min -= span * 0.06; max += span * 0.06;
  const X = (i) => padL + (iw * i) / (n - 1), Y = (v) => padT + (1 - (v - min) / (max - min)) * ih;
  ctx.lineWidth = 1; ctx.textBaseline = "middle"; ctx.textAlign = "left";
  const step = (max - min) / 3, dec = step >= 10 ? 0 : step >= 1 ? 1 : 2;
  for (let g = 0; g <= 3; g++) {
    const gv = min + ((max - min) * g) / 3, gy = Math.round(Y(gv)) + 0.5;
    ctx.strokeStyle = trToken("--border-hairline"); ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(padL + iw, gy); ctx.stroke();
    ctx.fillStyle = trToken("--color-greyMedium"); ctx.fillText((gv < 0 ? "−" : gv > 0 ? "+" : "") + Math.abs(gv).toFixed(dec) + "%", padL + iw + 6, gy);
  }
  if (p5 && p95) {
    ctx.fillStyle = mgRgba("--chart-band", 0.55); ctx.beginPath();
    for (let i = 0; i < p5.length; i++) ctx.lineTo(X(bandOff + i), Y(p95[i]));
    for (let i = p5.length - 1; i >= 0; i--) ctx.lineTo(X(bandOff + i), Y(p5[i]));
    ctx.closePath(); ctx.fill();
    if (bandOff > 0) { const bx = Math.round(X(bandOff)) + 0.5; ctx.save(); ctx.setLineDash([2, 3]); ctx.strokeStyle = trToken("--border-frame"); ctx.beginPath(); ctx.moveTo(bx, padT); ctx.lineTo(bx, padT + ih); ctx.stroke(); ctx.restore(); }
  }
  const zy = Math.round(Y(0)) + 0.5; ctx.strokeStyle = trToken("--border-frame"); ctx.beginPath(); ctx.moveTo(padL, zy); ctx.lineTo(padL + iw, zy); ctx.stroke();
  if (p50) { ctx.save(); ctx.setLineDash([4, 4]); ctx.strokeStyle = trToken("--color-greyMedium"); ctx.lineWidth = 1.2; ctx.beginPath(); for (let i = 0; i < p50.length; i++) ctx.lineTo(X(bandOff + i), Y(p50[i])); ctx.stroke(); ctx.restore(); }
  ctx.strokeStyle = trToken("--color-data-1"); ctx.lineWidth = 1.8; ctx.lineJoin = "round"; ctx.beginPath(); for (let i = 0; i < n; i++) ctx.lineTo(X(i), Y(managed[i])); ctx.stroke();
  if (series) {
    const wTop = padT + ih + gap, WY = (v) => wTop + (1 - Math.max(0, Math.min(1, v))) * h2;
    ctx.lineWidth = 1;
    [0, 0.5, 1].forEach((g) => { const gy = Math.round(WY(g)) + 0.5; ctx.strokeStyle = trToken(g === 0 ? "--border-frame" : "--border-hairline"); ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(padL + iw, gy); ctx.stroke();
      ctx.fillStyle = trToken("--color-greyMedium"); ctx.fillText(Math.round(g * 100) + "%", padL + iw + 6, gy); });
    const base = new Array(n).fill(0);
    ctx.save(); ctx.globalAlpha = 0.85;
    series.forEach((sr) => { ctx.fillStyle = trToken(sr.colorVar); ctx.beginPath(); for (let i = 0; i < n; i++) ctx.lineTo(X(i), WY(base[i] + sr.values[i])); for (let i = n - 1; i >= 0; i--) ctx.lineTo(X(i), WY(base[i])); ctx.closePath(); ctx.fill(); for (let i = 0; i < n; i++) base[i] += sr.values[i]; });
    ctx.restore();
  }
  ctx.fillStyle = trToken("--color-greyMedium"); ctx.textBaseline = "alphabetic";
  [[0, "left", padL], [Math.floor((n - 1) / 2), "center", padL + iw / 2], [n - 1, "right", padL + iw]].forEach((x) => { const dd = dates[x[0]]; if (typeof dd !== "string" || !/^\d{4}-\d{2}-\d{2}/.test(dd)) return; ctx.textAlign = x[1]; ctx.fillText(dd.slice(0, 10), x[2], H - 6); });
}

/* ── 指令 ──
   手動重算權重／移動窗格回測前,只把上次更新超過 6 小時(或拿不到時間)的成員送 stats_refresh(Wei 10-14,同網頁 951af7ac);全部都新就不送、不等,直接跑。
   送了的等每一支結束——完成、失敗、被 skip 都算——再跑;被 skip 或失敗的照舊數字跑,不擋、不提示。一次最多 50 支,超過分批;等待有上限,逾時用現有數字跑 */
// 成員的「上次更新」:detail 的 perf.at,沒有就用機器回報的 ran_at(同一個 stats.json mtime,epoch 秒);都沒有 = null
async function mgPerfAt(S, n, load, base) {
  let d = null; try { d = await load(n); } catch (_) { d = null; }
  const p = d && d.perf; if (p && typeof p.at === "number" && isFinite(p.at)) { if (base) base[n] = JSON.stringify([p.at, p.refresh || null]); return p.at; }
  const m = mgStrategies().find((x) => x.name === n);
  return m && typeof m.ran_at === "number" && isFinite(m.ran_at) ? m.ran_at : null;
}
async function mgRefreshThen(S, run, cancelled, which) {   // which:"opt"／"bt"——兩條各自一個在等旗標,一條等完不能把另一條的清掉(稽核)
  // 20 分鐘與「前 1 分鐘每 3 秒」都從按下那一刻起算(同網頁:含問更新時間、等 ack)
  const t0 = Date.now(), until = t0 + MG_REFRESH_MAX_MS, nowSec = Math.floor(t0 / 1000);
  const load = S.env === "cloud" ? (S.api.loadStrategyLite ? (n) => S.api.loadStrategyLite(n) : (n) => S.api.loadStrategy(n)) : (n) => window.blave.loadStrategy(n);   // 雲端只拿 perf,不抓 2.4MB 的整份
  const base = {}, members = mgMembers(), ats = await Promise.all(members.map((n) => mgPerfAt(S, n, load, base)));   // 並行抓(稽核 P2:雲端每支一次 detail,串行會多等好幾秒)
  const names = members.filter((n, i) => ats[i] === null || nowSec - ats[i] > 6 * 3600);   // 剛好 6 小時不算舊(整數秒比)
  if (!names.length || (cancelled && cancelled())) { run(); return; }   // 已作廢:不送 stats_refresh(同網頁)
  const G = mgBag(S), w = which === "bt" ? "bt" : "opt"; G.refreshing[w] = true;
  const started = [];
  for (let i = 0; i < names.length; i += MG_REFRESH_BATCH) {
    if (cancelled && cancelled()) break;
    let r = null;
    try { r = await S.api.tradeSend("stats_refresh", { names: names.slice(i, i + MG_REFRESH_BATCH) }); } catch (_) { r = null; }
    const res = r && r.ok && r.result && typeof r.result === "object" ? r.result : null;
    if (res && Array.isArray(res.started)) started.push(...res.started);
    if (res && res.skipped) Object.keys(res.skipped).forEach((n) => { if (res.skipped[n] === "BUSY") started.push(n); });   // 已經在跑的那支也等它
  }
  /* 讀不到(雲端 429／斷線)= 還在等,不是結束:等待有 20 分鐘上限與「先用目前數字跑」可以退出(同網頁沿用快取)。
     讀得到但這支已經不在了(null)= 結束 */
  /* runtime 1.1.136 起回條先到、「更新中」晚幾秒才推上來:perf(at 與 refresh)跟送出前一模一樣 = 機器還沒回報,繼續等——
     成功一定換 at(stats.json 重寫)、失敗寫新的 refresh(at 不同),上一次留下的 failed 不算這一次的結果。
     送出前沒拿到 perf.at 的照舊只看 running,不然 perf 不出現就要卡滿 20 分鐘 */
  const busy = async (n) => {
    let d = null; try { d = await load(n); } catch (_) { return true; }
    if (!d) return false;
    const p = d.perf, x = p && p.refresh;
    if (x && x.status === "running") return true;
    return !!p && base[n] !== undefined && JSON.stringify([p.at, p.refresh || null]) === base[n];   // 同 mgPerfAt 記的那份
  };
  // 送的途中作廢:不寫 G.wait[w],不然會蓋掉已經開始等的新那一輪的那一行
  if (cancelled && cancelled()) { if (G.wait[w] === null) G.refreshing[w] = false; run(); return; }
  // G.wait[w]:鈕下方那一行(在等哪幾支)與「先用目前數字跑」(mgRunNow 設 now、叫醒等待);正在跑的更新不取消,照樣跑完
  const W = G.wait[w] = { left: started.slice(), now: false, wake: null }, repaint = () => { S.sig.opt = null; if (TR === S && S.view === "po" && S.poTab === "opt") mgPaint(); };
  if (W.left.length) repaint();
  while (W.left.length && !W.now && Date.now() < until && !(cancelled && cancelled())) {
    await new Promise((res) => { W.wake = res; setTimeout(res, Date.now() - t0 < MG_REFRESH_POLL_MS.fastFor ? MG_REFRESH_POLL_MS.fast : MG_REFRESH_POLL_MS.slow); });
    W.wake = null;
    if (W.now || (cancelled && cancelled())) break;
    // 每一輪當場抓新的 detail 再判斷(不拿上一輪抓回來的舊資料判,不然更新完還要多等一輪;網頁同一個 bug)。並行抓;跑完的從那一行拿掉
    const bs = await Promise.all(W.left.map(busy));
    W.left = W.left.filter((n, k) => bs[k]); repaint();
  }
  if (G.wait[w] === W || G.wait[w] === null) { G.wait[w] = null; G.refreshing[w] = false; }   // 取消後又重按:新那一輪的旗標不清
  repaint();
  run();
}
// 「先用目前數字跑」:停止等待、立刻用現有數字送出(只送一次:等待迴圈結束才 run 一次;回測另有世代號)。正在跑的更新照樣跑完
function mgRunNow(w) {
  const G = mgBag(), W = G.wait[w]; if (!W || W.now) return;
  W.now = true; trackFeature("mg_run_now");
  if (W.wake) W.wake();
}
/* via:"auto" = 自己重算、"retry" = 失敗後按「重試」,這兩條不等更新績效、直接用目前數字算;其他入口(「改跑 N 天」「重算權重」)算手動,
   先更新績效再算(spec mg-opt-refresh-first-2026-12-05,同回測 mgRefreshThen;等待中鈕維持計算中)。click handler 直接掛時參數是事件。
   等待中這一組換了就作廢(換號,同回測 gen/gone)。失敗寫進套用鈕下那一句(optErr)。自動重算不算用戶確認過方法,不存(mgOptPin) */
function mgRunOptimize(via) {
  const S = TR, G = mgBag(S);
  if (G.optBusy || mgBlocked() || !mgMembers().length || mgOptBlockReason()) return;
  if (via !== "auto") mgOptPin(S, G);
  G.optBusy = true; G.err = null; G.optErr = null; G.segWhy = null; G.optDoneAt = 0; G.optFlash = true; G.optTried = mgOptSig();
  const manual = via !== "auto" && via !== "retry";
  if (manual) G.optWaiting = true;   // 先立旗標再畫:按下去那一刻照畫目前權重,不閃骨架
  mgPaint();
  if (!manual) { mgSendOptimize(S, via); return; }
  const gen = G.optGen = (G.optGen || 0) + 1, tried = G.optTried, gone = () => gen !== G.optGen || trWith(S, mgOptSig) !== tried;
  mgRefreshThen(S, () => { if (gen !== G.optGen) return; if (gone()) { mgOptDrop(S, G); if (TR === S && S.view === "po" && S.poTab === "opt") mgPaint(); return; } G.optWaiting = false; S.sig.opt = null; if (TR === S && S.view === "po" && S.poTab === "opt") mgPaint(); mgSendOptimize(S, via); }, gone, "opt");   // 送出才進計算中(骨架)
}
// 作廢在等更新績效的那一次:換號、那一行收掉、鈕放開;正在跑的更新照樣跑完
function mgOptDrop(S, G) {
  const W = G.wait.opt; G.wait.opt = null; if (W && W.wake) W.wake();
  G.optGen = (G.optGen || 0) + 1; G.optWaiting = false; G.optBusy = false; S.sig.opt = null;
}
async function mgSendOptimize(S, via) {
  const G = mgBag(S), args = trWith(S, mgArgs), sig = JSON.stringify(args);
  let r = null;
  try { r = await S.api.tradeSend("manage_optimize", args); } catch (_) { r = null; }
  G.optBusy = false;
  // 晚到的 ack:名單/方法已換,結果不落地;重畫時照新的那組再送(計算中一直留著,結果落在最後選的那組)
  const late = sig !== trWith(S, mgOptSig);
  if (r && r.ok) {
    if (via !== "auto") trackFeature("mg_opt_run");   // 自動重算不算:它會把這個數灌大(0156 稽核 T-1)
    if (G.dropped) G.dropped.prop = null;
    if (!late) { const at = G.optDoneAt = Date.now(); setTimeout(() => mgOptReportDue(S, at), MG_OPT_REPORT_MS + 50); }   // 權重經下一份報告回來
  } else if (!late) { const e = r && r.error ? r.error : ""; if (!trWith(S, () => mgShortFromError(G, e))) G.optErr = e === "TIMEOUT" || e === "UNKNOWN_RESULT" ? t("mg.optError", { e: t("mg.timeout") }) : /no backtest stats/i.test(e) ? t("mg.errNoStats") : e === "APP_UPDATING" ? t("tr.updating") : t("mg.optError", { e: mgErrLine(trRejectText(e)) || t("tr.cmdFailed") }); }
  S.sig.opt = null;
  try { S.st = await S.api.tradeStatus(); } catch (_) { }
  if (TR === S && S.view === "po") { if (S.poTab === "opt") mgPaint(); else if (r && r.ok) srSay(t("mg.optDoneToast")); }   // 人已經切去配置分頁:講一聲結果在哪
  trPollSoon(500);
}
function mgRunBacktest() {
  const S = TR, G = mgBag(S);
  if (G.btSending || mgRunning() || mgBlocked() || mgBtBlockReason()) return;
  mgOptPin(S, G);
  G.btSending = true; G.btSentAt = 0; G.btBaseJob = mgJobKey(mgJobAny()); G.err = null;
  /* 每按一次換一個號碼(同網頁 042538da):取消等待中的那一次也換號——舊的那一輪等完看到號碼不是自己的就不送。
     只用一個布林會錯兩種:取消後馬上重按(重設成 false,舊那一輪也送出);已送出、ack 還沒回時按取消(誤當成還在等、不送 manage_cancel) */
  const gen = G.btGen = (G.btGen || 0) + 1, gone = () => gen !== G.btGen;
  G.btWaiting = true; mgPaint();
  mgRefreshThen(S, () => { if (gone()) return; G.btWaiting = false; mgSendBacktest(S); }, gone, "bt");
}
async function mgSendBacktest(S) {
  const G = mgBag(S), args = trWith(S, mgArgs), sig = JSON.stringify(args);
  let r = null;
  try { r = await S.api.tradeSend("manage_backtest", args); } catch (_) { r = null; }
  const late = sig !== trWith(S, () => JSON.stringify(mgArgs()));
  // ack 回來只代表機器收到:成功就維持「送出中」直到報表看到 running(mgBtSendingSync),不然第二下會撞 backtest already running
  if (r && r.ok) { G.btSentAt = Date.now(); if (G.dropped) G.dropped.job = null; trackFeature("mg_bt_run"); }
  else { G.btSending = false; G.btSentAt = 0; if (!late) { const e = r && r.error ? r.error : ""; if (!trWith(S, () => mgShortFromError(G, e))) G.err = /no backtest stats/i.test(e) ? t("mg.errNoStats") : t("mg.btError", { e: mgErrLine(trRejectText(e)) || t("tr.cmdFailed") }); } }
  S.sig.opt = null;
  try { S.st = await S.api.tradeStatus(); } catch (_) { }
  if (TR === S && S.view === "po" && S.poTab === "opt") mgPaint();
  trPollSoon(500);
}
async function mgCancelBacktest() {
  const S = TR, G = mgBag(S); G.err = null;
  // 還在等更新績效、回測還沒送出(btWaiting):機器上沒有 job 可取消——作廢這一次(換號,等待迴圈提早結束、不送 manage_backtest),鈕放開;
  // 已經送出(ack 還沒回也算)就照常送 manage_cancel
  if (G.btSending && G.btWaiting) { const W = G.wait.bt; G.wait.bt = null; if (W && W.wake) W.wake();   // 等待那一行收掉、迴圈馬上醒來看到換號
    G.btGen = (G.btGen || 0) + 1; G.btWaiting = false; G.btSending = false; G.btSentAt = 0; S.sig.opt = null; if (TR === S) mgPaint(); return; }
  let r = null; try { r = await S.api.tradeSend("manage_cancel", {}); } catch (_) { r = null; }
  if (!(r && r.ok)) G.err = t("tr.cmdFailed");
  S.sig.opt = null; if (TR === S) mgPaint(); trPollSoon(500);
}

/* ── 方法框(殼同 #ps-scrim;Esc 與 Tab 圈在這裡自己接)── */
let mgmPend = null, mgmOpener = null;
function mgWire() {
  [["mgm", mgMethodClose, mgMethodOk]].forEach(([p, close, ok]) => {
    $(p + "-cancel").addEventListener("click", () => close()); $(p + "-close").addEventListener("click", () => close());
    $(p + "-ok").addEventListener("click", ok);
    $(p + "-scrim").addEventListener("mousedown", (e) => { if (e.target === $(p + "-scrim")) close(); });
    $(p + "-scrim").addEventListener("keydown", (e) => {
      if (e.key !== "Tab") return;
      const f = [...$(p + "-modal").querySelectorAll("button, input, select")].filter((x) => !x.disabled && x.offsetParent);
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.isComposing || e.keyCode === 229 || e.defaultPrevented) return;
    if (!$("mgm-scrim").hidden) { e.preventDefault(); mgMethodClose(); }
  });
  $("mgm-sel").addEventListener("change", () => {
    const G = mgBag(), alloc = $("mgm-sel").value;
    // 切回生效中的方法帶回它現在的參數;換到別的方法帶回用戶給那個方法填過的值,沒填過的格留空,兩邊都有的 key 沿用用戶調過的值
    mgmPend = { G, alloc, params: alloc === G.alloc ? Object.assign({}, G.params) : mgFitParams(mgMethod(alloc), Object.assign({}, mgmPend.params, G.optSaved && G.optSaved.params[alloc])) };
    mgMethodFields();
  });
  $("mgm-ask").addEventListener("click", () => { mgMethodClose(); poAskAgent(t("mg.askAgentMsg")); });   // 內建之外的方法跟 agent 討論:丟進輸入框、不送出
}
function mgScrimOpen(id, focusEl) { $("view-ws").inert = true; const sc = $(id); sc.hidden = false; requestAnimationFrame(() => sc.classList.add("open")); if (focusEl) focusEl.focus(); }
function mgScrimClose(id, opener) { const sc = $(id); if (sc.hidden) return; sc.classList.remove("open"); sc.hidden = true; $("view-ws").inert = false; if (opener && opener.isConnected) opener.focus(); else if (!(opener && opener.dataset && opener.dataset.fk === "mg-why-fix" && mgWhyFocus())) { const b = $("po-opt").querySelector('[data-fk="mg-method"]'); if (b) b.focus(); else $("po-h").focus(); } }
function mgMethodOpen(opener) {
  const G = mgBag(); if (!G.params || !$("mgm-scrim").hidden) return;
  mgmOpener = opener; mgmPend = mgMethod(G.alloc) ? { G, alloc: G.alloc, params: Object.assign({}, G.params) } : { G, alloc: "", params: {} };
  const sel = $("mgm-sel"); sel.textContent = "";
  if (!mgmPend.alloc) { const o = trEl("option", "", "—"); o.value = ""; o.disabled = true; o.hidden = true; sel.appendChild(o); }   // 沒選過或選的方法不在了:下拉不代選
  const g1 = document.createElement("optgroup"); g1.label = t("mg.groupBuiltin");
  mgBuiltins().forEach((b) => { const o = trEl("option", "", mgAllocLabel(b.name)); o.value = b.name; g1.appendChild(o); });
  sel.appendChild(g1);
  const cs = mgAllocators();
  if (cs.length) { const g2 = document.createElement("optgroup"); g2.label = t("mg.groupCustom"); cs.forEach((a) => { const o = trEl("option", "", mgAllocLabel(a.name)); o.value = a.name; g2.appendChild(o); }); sel.appendChild(g2); }
  sel.value = mgmPend.alloc; mgMethodFields();
  mgScrimOpen("mgm-scrim", sel);
}
function mgMethodClose(focusEl) { mgScrimClose("mgm-scrim", focusEl || mgmOpener); mgmOpener = null; }
function mgMethodFields() {
  const alloc = mgmPend.alloc, a = mgMethod(alloc);
  $("mgm-desc").textContent = alloc === MG_EQUAL ? t("mg.equalDesc") : alloc === MG_SLOPE ? t("mg.slopeDesc") : alloc === MG_SHARPE ? t("mg.sharpeDesc") : a && typeof a.description === "string" ? a.description : "";
  const box = $("mgm-fields"); box.textContent = ""; $("mgm-err").hidden = true; $("mgm-ok").disabled = !alloc;
  const decl = mgDeclaredParams(a);
  const keys = Object.keys(mgmPend.params); $("mgm-params").hidden = !keys.length;   // 方法沒宣告參數(等權)整格不出現
  keys.forEach((k, i) => {
    // 內建參數有介面字;自訂方法的參數名照程式裡的寫(mono)
    const v = mgmPend.params[k], row = trEl("div", "mg-pfld"), lab = k === "lookback" ? trEl("label", "", t("mg.paramLookback")) : trEl("label", "mono", k); lab.htmlFor = "mgm-p-" + i; row.appendChild(lab);
    let inp;
    if (typeof decl[k] === "boolean") { inp = trEl("select", "mg-sel"); (v === null ? ["", "true", "false"] : ["true", "false"]).forEach((x) => { const o = trEl("option", "", x || "—"); o.value = x; inp.appendChild(o); }); inp.value = v === null ? "" : String(v); }
    else { inp = trEl("input", "amt-in"); inp.type = "text"; if (typeof decl[k] === "number") inp.inputMode = "decimal"; inp.value = v === null ? "" : String(v); inp.spellcheck = false; inp.required = true; }
    inp.id = "mgm-p-" + i; inp.dataset.key = k; row.appendChild(inp);
    row.appendChild(trEl("span", "u", k === "lookback" ? t("mg.unitDays") : ""));
    box.appendChild(row);
  });
}
function mgMethodOk() {
  const G = mgBag(); if (mgmPend.G !== G) { mgMethodClose(); return; }   // 開著框時換了帳號:這份草稿是上一個人的
  const out = Object.assign({}, mgmPend.params), decl = mgDeclaredParams(mgMethod(mgmPend.alloc));
  for (const f of $("mgm-fields").querySelectorAll("[data-key]")) {
    const k = f.dataset.key, cur = decl[k], raw = String(f.value).trim(), err = (key, o) => { $("mgm-err").textContent = t(key, o); $("mgm-err").hidden = false; };
    if (raw === "" && cur !== "") return k === "lookback" ? err("mg.lookbackRange") : err("mg.paramInvalid", { k });
    if (typeof cur === "boolean") out[k] = raw === "true";
    else if (typeof cur === "number") {
      const num = Number(raw);
      if (!isFinite(num)) return err("mg.paramInvalid", { k });
      if (k === "lookback" && !mgParamInRange(k, num)) return err("mg.lookbackRange");
      out[k] = num;
    } else out[k] = raw.slice(0, 200);
  }
  const changed = mgmPend.alloc !== G.alloc || Object.keys(out).some((k) => out[k] !== G.params[k]) || Object.keys(G.params).length !== Object.keys(out).length;
  if (changed) { G.alloc = mgmPend.alloc; G.params = out; G.shortDismissed = false; G.err = null; }
  mgOptPin(TR, G);
  mgMethodClose(); TR.sig.opt = null; mgPaint();
  const b = $("po-opt").querySelector('[data-fk="mg-method"]'); if (b) b.focus();
}
// 投入資金／目標值的輸入:去掉單位與千分位,只收正數;看不懂 = null
function mgSizeNum(s, unitRe) { const x = String(s == null ? "" : s).trim().replace(unitRe, "").replace(/,/g, "").trim(); if (!/^(\d+\.?\d*|\.\d+)$/.test(x)) return null; const v = parseFloat(x); return isFinite(v) && v > 0 ? v : null; }
// 提案沒有 port_returns:雲端 workspace 早於 2026-10-13-l 就是主機舊、要先更新;夠新代表這份是更新前算的,重跑就有。
// 本機 workspace 跟著 app 一起換,不會是主機舊
const MPS_RETURNS_CV = "2026-10-13-l";
function mpsCvKey(v) { const m = /^(\d{4}-\d{2}-\d{2})(?:-([a-z]+))?$/.exec(typeof v === "string" ? v : ""); return m ? [m[1], (m[2] || "").length, m[2] || ""] : null; }
function mpsCvBefore(v, min) { const a = mpsCvKey(v), b = mpsCvKey(min); if (!a || !b) return true; for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] < b[i]; return false; }
function mpsNoReturnsKey() {
  if (TR.env !== "cloud") return "sz.staleMdd";
  return mpsCvBefore(((TR.st && TR.st.cloud) || {}).config_version, MPS_RETURNS_CV) ? "sz.oldMdd" : "sz.staleMdd";
}
function mpsNoVolKey() { return mpsVolIsZero(mpsProp()) ? "sz.noVol" : "mg.sizeNoHist"; }
// 最大回撤用不了的原因:欄位在但是 null = 共同資料太短;欄位不在 = 這份提案比主機的版本舊
function mpsNoSeriesKey() { const p = mpsProp(); return p && "port_returns" in p ? "sz.shortMdd" : mpsNoReturnsKey(); }
