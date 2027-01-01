// 電腦版「這台電腦｜雲端」(shell/renderer/trade.js 的「視角純邏輯」+ 原文列舉)。
//   1. 雲端的寫入只走 cloudSend 這一條:白名單外的指令(含 credentials)送不出去,而且不會退回去碰這台電腦的東西
//   2. 列舉:trade.js / app.js 裡每一個送指令的地方都經過 envApi
//   3. 雲端那一邊是哪一種、切換器每格畫什麼、側欄列尾的狀態字
// 跑法:node tests/check_shell_envsw.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8");
const cut = (a, b) => { const i = src.indexOf(a), j = src.indexOf(b); if (i < 0 || j < 0) throw new Error("找不到標記:" + a); return src.slice(i, j); };
const noComments = (x) => x.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
const pure = cut("/* ── 純邏輯(", "/* ── 純邏輯到此"), env = cut("/* ── 視角純邏輯(", "/* ── 視角純邏輯到此");
if (/\bdocument\b|\$\(|window\./.test(noComments(env))) throw new Error("視角純邏輯區塊碰了 DOM / window");
eval((pure + env).replace(/^const /gm, "var "));
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };
// 稽核 Q1:從開通頁按「綁卡」外開瀏覽器,回來要重查帳號狀態(不然畫面一直停在「綁卡」,人會以為沒綁成)
{ const appSrc = fs.readFileSync(path.join(R, "app.js"), "utf8");
  ok("Q1 回到 app 時,開通頁看得見就重查帳號狀態", /planState\(\) === "starting" \|\| envOpenVisible\(\) \|\| planOpenNow \|\| sideCvGone\)\) return;/.test(appSrc)
    && /function envOpenVisible\(\) \{ return ENV\.cur === "cloud" && !\$\("cv-empty"\)\.hidden; \}/.test(src)); }
process.on("beforeExit", () => { console.log("FAIL  非同步測試沒有跑到結尾"); process.exit(1); });

const V = { binance: { credentials: true, pair: true, order: true, account: true } }, P = { paper: V.binance };
const rep = (o = {}) => ({ venues: V, halt: {}, reconciler: { alive: true }, account: { venues: { binance: { ok: true, equity: 1000 } } }, config: { amounts: { a: 100, b: 0 } }, ...o });
const cloudSt = (c, report, alive = true) => ({ alive, running: true, report: report === undefined ? rep() : report, lastExit: null, restarts: 0, cloud: c });
const okc = (state, extra = {}) => ({ code: "OK", machine: { state }, strategies: [], ...extra });

(async () => {
  // ── 1. 傳輸層 ──
  const touched = [];
  const evCalls = [], sendCalls = [];
  const stCalls = []; let stReply = { code: "OK", strategy: { name: "a", displayName: "Alpha", description: "", stats: { Trades: 3 }, code: "x = 1" } };
  const host = { cloudStatus: async () => cloudSt(okc("running", { strategies: [{ name: "a", display_name: "Alpha", has_backtest: true, symbol: "BTCUSDT", updated_at: 5 }, { name: "" }, null, { nope: 1 }] })),
    cloudEvents: async (q) => { evCalls.push(q); return evReply; },
    cloudOverview: async (q) => { ovCalls.push(q); return ovReply; },
    cloudPerformance: async (q) => { pfCalls.push(q); return pfReply; },
    cloudStrategy: async (n) => { stCalls.push(n); return stReply; },
    cloudSend: async (...a) => { sendCalls.push(a); return { ok: true, result: {}, requestId: "rid" + "0".repeat(13) }; } };
  let evReply = { code: "OK", events: [{ ts: 1, type: "halt", data: {} }] };
  const pfCalls = []; let pfReply = { code: "OK", perf: { metrics: { trade_count: { value: 3, status: "ok" } }, pnl_curve: [{ ts: 1, pnl: 0 }], currency: "USDT", baseline_ts: null } };
  const ovCalls = []; let ovReply = { code: "OK", curve: { curve: [{ ts: 1, equity: 10, basis: "flow0" }], currency: "USDT", baseline_ts: 1, today: { pnl: 1, start_equity: 9 }, unrealized: null, anomalies: [] } };
  ENV_API.forEach((k) => { host[k] = (...a) => { touched.push(k); return Promise.resolve({ ok: true, from: "local", a }); }; });
  const C = envApi("cloud", host);
  /* 雲端的寫入:只有**這一批真的有 UI 在用**的四個走得出去,其餘一律 NOT_ALLOWED 且完全不碰 host。
     `credentials` 永遠不在裡面(金鑰不經過這條通用路,cloudcmd.js 檔頭契約 ①);
     `credentials_remove` / `retest_accounts`(S5)出貨時再加回來——
     沒有 UI 在用的指令不該是「renderer 被攻破就打得通」的面(稽核 S-2)。 */
  const CMDS = ["halt", "close_all", "resume", "resume_wait", "amounts", "delete_strategy", "credentials_remove", "retest_accounts"];
  const sent = []; for (const c of CMDS) sent.push(await C.tradeSend(c, { reason: "x" }));
  ok("雲端:白名單內的指令都經過主行程的 cloudSend(帶 cmd / args / requestId,第四個是團隊主機的存檔版本:開關關著、單人主機都是 null;第五個是誰的哪一台),回傳原樣往上交",
    sent.every((r) => r && r.ok === true) && sendCalls.length === CMDS.length
    && sendCalls.map((a) => a[0]).join() === CMDS.join() && sendCalls.every((a) => a.length === 5 && JSON.stringify(a[1]) === '{"reason":"x"}' && a[2] === null && a[3] === null) && touched.length === 0);
  const bad = []; for (const c of ["credentials", "", "halt2", null, "strategy_delete", "update", "restart_reconciler"]) bad.push(await C.tradeSend(c, {}));
  ok("雲端:白名單外的指令(含 credentials:金鑰只走 cloud-connect)回 NOT_ALLOWED / undelivered,而且一次都沒碰到 cloudSend",
    bad.every((r) => r && r.ok === false && r.error === "NOT_ALLOWED" && trKindOf(r) === "undelivered")
    && sendCalls.length === CMDS.length && trErrorKind("NOT_ALLOWED") === "undelivered");
  { const c2 = envApi("cloud", host); await c2.tradeSend("halt", {}, "rid" + "0".repeat(13));
    ok("雲端:重試時呼叫端帶著上一趟那顆 request_id,這一層原樣往下傳(冪等靠它)", sendCalls[sendCalls.length - 1][2] === "rid" + "0".repeat(13)); }
  const st = await C.tradeStatus(), list = await C.listStrategies(), one = await C.loadStrategy("a"), eq = await C.tradeEquity({ days: 30, currency: "USDT" }), ev = await C.tradeEvents({ days: 30 });
  ok("雲端:讀的那幾支也沒有碰到這台電腦的 api(不把本機的數字畫在雲端那一頁)", touched.length === 0);
  ok("雲端:狀態讀 cloudStatus;清單來自同一份狀態,壞的列濾掉、形狀同本機 listStrategies", st.cloud.code === "OK" && list.length === 1 && list[0].name === "a" && list[0].displayName === "Alpha" && list[0].hasBacktest === true && list[0].symbol === "BTCUSDT" && list[0].remote === true && list[0].mtime === 5);
  ok("雲端:單支策略走主行程的 cloudStrategy(帶名字),OK 就原樣往上交(形狀同本機 loadStrategy)", JSON.stringify(stCalls) === '["a"]' && one === stReply.strategy && one.stats.Trades === 3);
  ok("雲端:權益曲線打主行程的 cloudOverview(帶著 days 與釘住的計價幣),OK 就攤成 { code, curve, today, … }(形狀同這台電腦那一份)",
    JSON.stringify(ovCalls) === '[{"days":30,"currency":"USDT"}]' && eq.code === "OK" && JSON.stringify(eq.curve) === JSON.stringify(ovReply.curve.curve) && eq.today.pnl === 1 && eq.baseline_ts === 1 && Array.isArray(eq.anomalies));
  // 讀不到 ≠ 還沒有紀錄:壞回應、主行程拒絕、拿到的不是陣列,一律 UNREACH(畫面照這個 code 說自己讀不到,不畫「還沒有權益紀錄」)
  { const bads = [null, undefined, { code: "UNREACH", curve: null }, { code: "OK", curve: null }, { code: "OK", curve: { curve: "nope" } }, { curve: { curve: [] } }, []];
    const got = []; for (const b of bads) { ovReply = b; got.push(await C.tradeEquity({ days: 30 })); }
    ok("雲端:權益曲線讀不到 → { code: UNREACH, curve: [] },不炸、也不畫成「還沒有紀錄」", got.every((r) => r.code === "UNREACH" && Array.isArray(r.curve) && r.curve.length === 0)); }
  ovReply = { code: "OK", curve: { curve: [], currency: "USDT", baseline_ts: null, today: null, unrealized: null, anomalies: [] } };
  ok("雲端:真的還沒有點 = OK + 空陣列(跟讀不到分得出來)", (await C.tradeEquity({ days: 30 })).code === "OK");
  { const pf = await C.tradePerformance({ days: 7, currency: "USDT" });
    ok("雲端:組合績效打主行程的 cloudPerformance(帶著 days 與計價幣),OK 就攤成 { code, metrics, pnl_curve, … }", JSON.stringify(pfCalls) === '[{"days":7,"currency":"USDT"}]' && pf.code === "OK" && pf.metrics.trade_count.value === 3 && pf.pnl_curve.length === 1);
    const bads = [null, undefined, { code: "UNREACH", perf: null }, { code: "OK", perf: null }, { code: "OK", perf: {} }, { perf: { metrics: {} } }];
    const got = []; for (const b of bads) { pfReply = b; got.push(await C.tradePerformance({ days: 7 })); }
    ok("雲端:組合績效讀不到 → { code: UNREACH }(畫面畫成讀不到,不退回本機推算冒充)", got.every((r) => r && r.code === "UNREACH" && !r.metrics));
    // spec overview-perf-and-flows A-4:這台電腦的組合績效讀平台那一份(主行程 localPerformance);要不要打由畫面判
    { const lpCalls = []; let lpReply = { code: "OK", perf: { metrics: { current_drawdown: { value: 0.1, status: "ok" } }, pnl_curve: [], currency: "TWD", baseline_ts: 5 } };
      const lh = { localPerformance: async (q) => { lpCalls.push(q); return lpReply; } };
      const lp = await envApi("local", lh).tradePerformance({ days: "all", currency: "TWD", venue: "president", since: 5 });
      ok("這台電腦:組合績效打主行程的 localPerformance(days／計價幣／venue／since 原樣帶),OK 攤成 { code, metrics, … }", JSON.stringify(lpCalls) === '[{"days":"all","currency":"TWD","venue":"president","since":5}]' && lp.code === "OK" && lp.metrics.current_drawdown.value === 0.1 && lp.baseline_ts === 5);
      const got = []; for (const b of [null, { code: "UNREACH", perf: null }, { code: "OK", perf: {} }]) { lpReply = b; got.push(await envApi("local", lh).tradePerformance({ days: 7 })); }
      ok("這台電腦:組合績效讀不到 → { code: UNREACH }(不是 null、不退回本機推算)", got.every((r) => r && r.code === "UNREACH" && !r.metrics) && touched.length === 0); }
    { const fw = []; const fh = { flowWrite: async (...a) => { fw.push(a); return { ok: true }; } };
      await envApi("local", fh).flowSend("mark", { venue: "president" }); await envApi("cloud", fh).flowSend("unmark", { venue: "president" }, "1|u5");
      ok("手動調整出入金:兩個視角都直送主行程的 flowWrite(local／cloud 由視角定,不經 tradeSend)", JSON.stringify(fw) === '[["local","mark",{"venue":"president"}],["cloud","unmark",{"venue":"president"},"1|u5"]]' && sendCalls.length === CMDS.length + 1); }
    { const n = ovCalls.length; await C.tradeEquity({ days: "all", currency: "USDT" });
      ok("雲端:「全部」的權益曲線送 90(曲線端點不認 all)", JSON.stringify(ovCalls[n]) === '{"days":90,"currency":"USDT"}'); } }
  { const lq = await envApi("local", { tradeEquity: async () => null }).tradeEquity({ days: 30 });
    const lq2 = await envApi("local", { tradeEquity: async () => ({ curve: [{ ts: 1, equity: 5, basis: "wallets" }], today: { pnl: 2, start_equity: 3 } }) }).tradeEquity({ days: 30 });
    ok("這台電腦:權益曲線也是 { code, curve } 同一個形狀,而且永遠 OK(本機檔案沒有讀不到這一態);宿主的欄位原樣攤進來", lq.code === "OK" && lq.curve.length === 0 && lq2.code === "OK" && lq2.curve.length === 1 && lq2.today.pnl === 2);
    let rejected = false;
    try { await envApi("local", { tradeEquity: async () => { throw new Error("EACCES"); } }).tradeEquity({ days: 30 }); } catch (_) { rejected = true; }
    ok("這台電腦:宿主拋出來的讀取錯誤原樣往上拋(讓畫面畫成讀不到),不在這一層吞掉", rejected); }
  { const bads = [null, undefined, { code: "UNREACH", strategy: null }, { code: "OK", strategy: null }, { code: "OK" }, {}];
    const got = []; for (const b of bads) { stReply = b; got.push(await C.loadStrategy("a")); }
    ok("雲端:單支策略讀不到 / 雲端沒有這一份 → null(報告頁沒有「讀不到」這一態,呼叫端收掉選取),不炸", got.every((r) => r === null)); }
  ok("雲端:事件清單打主行程的 cloudEvents(帶著 days),原樣往上交", JSON.stringify(evCalls) === '[{"days":30}]' && ev.code === "OK" && JSON.stringify(ev.events) === JSON.stringify(evReply.events));
  // 讀不到 ≠ 沒有事件:壞回應、主行程拒絕、拿到的不是陣列,一律 UNREACH(畫面照這個 code 說自己讀不到)
  { const bads = [null, undefined, { code: "UNREACH", events: [] }, { code: "OK", events: "nope" }, { events: [{ ts: 1, type: "halt" }] }, []];
    const got = []; for (const b of bads) { evReply = b; got.push(await C.tradeEvents({ days: 30 })); }
    ok("雲端:事件讀不到 → { code: UNREACH, events: [] },不炸、也不畫成「沒有事件」", got.every((r) => r.code === "UNREACH" && Array.isArray(r.events) && r.events.length === 0)); }
  evReply = { code: "OK", events: [] };
  ok("雲端:真的沒有事件 = OK + 空陣列(跟讀不到分得出來)", (await C.tradeEvents({ days: 30 })).code === "OK");
  // 這台電腦同一個形狀:本機是檔案,檔不在就是真的沒發生過事,永遠 OK
  { const ls = await envApi("local", { tradeEvents: async () => null }).tradeEvents({ days: 30 });
    const ls2 = await envApi("local", { tradeEvents: async () => [{ ts: 1, type: "halt" }] }).tradeEvents({ days: 30 });
    ok("這台電腦:事件也是 { code, events } 同一個形狀,而且永遠 OK(本機檔案沒有讀不到這一態)", ls.code === "OK" && ls.events.length === 0 && ls2.code === "OK" && ls2.events.length === 1);
    // 宿主讀不到那個檔(EACCES / 檔壞了)會往上拋:這一層**不可以**吞掉,吞了就變成「這段期間沒有事件」
    let rejected = false;
    try { await envApi("local", { tradeEvents: async () => { throw new Error("EACCES"); } }).tradeEvents({ days: 30 }); } catch (_) { rejected = true; }
    ok("這台電腦:宿主拋出來的讀取錯誤原樣往上拋(讓畫面畫成讀不到),不在這一層吞掉", rejected); }
  evReply = { code: "OK", events: [{ ts: 1, type: "halt", data: {} }] };
  const cloudHalf = noComments(env).slice(noComments(env).indexOf("let last = null;"), noComments(env).indexOf("function envCloudList("));
  // 雲端那份 api 碰得到的主行程 api 就這幾支。多一支就是多一條雲端視角碰得到的路。
  // cloudAck 只問一張已送出的指令回來了沒,不送指令、不寫東西(主行程擋掉形狀不對的 id,登出之後回來的不算:check_shell_cloud_cmd)
  ok("雲端那份 api 的原文裡,host 只被拿來叫 cloudStatus / cloudStrategy / cloudStrategyLite / cloudOverview / cloudPerformance / cloudAck / flowWrite / cloudEvents / cloudSend", cloudHalf.length > 50 && (cloudHalf.match(/host\s*[.\[]\s*\w*/g) || []).join() === "host.cloudStatus,host.cloudStrategy,host.cloudStrategyLite,host.cloudOverview,host.cloudPerformance,host.cloudAck,host.flowWrite,host.cloudEvents,host.cloudSend");
  const L = envApi("local", host); await L.tradeSend("halt", {}); await L.tradeStatus();
  ok("這台電腦:原樣轉給主行程", touched.join() === "tradeSend,tradeStatus" && L.env === "local" && C.env === "cloud");
  ok("兩份 api 介面相同(自動下單頁換一個來源就能畫;tradePerformance／flowSend 不在 ENV_API 裡——兩個視角各自打主行程的另一支)", ENV_API.concat(["tradePerformance", "flowSend"]).every((k) => typeof C[k] === "function" && typeof L[k] === "function"));

  // ── 2. 原文列舉 ──
  const code = noComments(src), app = noComments(fs.readFileSync(path.join(R, "app.js"), "utf8"));
  ok("trade.js 不直接叫主行程的那六支(一律經過 envApi)", !new RegExp("window\\.blave\\.(" + ENV_API.join("|") + ")\\b").test(code));
  ok("app.js 不送交易指令、不讀交易狀態", !/\btrade(Send|Status|Equity|Events)\b/.test(app));
  const sends = code.match(/[\w.]*\btradeSend\(/g) || [];
  ok("每一個送指令的地方都是「自己那一份狀態的 api」(S.api / L.api),共 " + sends.length + " 處", sends.length >= 5 && sends.every((x) => x === "S.api.tradeSend(" || x === "L.api.tradeSend("));
  // L = TR_BAGS.local(設定 › 連線這一刀永遠是這台電腦的);S = 進來那一刻的 TR
  const fn = (name) => { const i = code.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 " + name); const j = code.indexOf("\nfunction ", i + 1), k = code.indexOf("\nasync function ", i + 1); return code.slice(i, Math.min(j < 0 ? 1e9 : j, k < 0 ? 1e9 : k)); };
  // 0.1.30 雲端歡迎頁:只有從沒下過單的才落歡迎頁;在下單、已暫停、帳上有部位、對帳器跑過、有下單紀錄都落自動下單頁;狀態還沒讀到先開自動下單頁,讀到後用戶沒動過才改判;只判一次
  { const land = (states, o) => { o = o || {}; const C = Object.assign({ open: false, view: null, st: { report: o.rep || {} } }, o.bag), V = { s: null };
      const f = new Function("trExecState", "trStartPending", "RPC", "trVenueIds", "trLiveEntry", "return " + fn("trCloudLand").trim())(() => V.s, (p) => !!(p && p.want === "running"), { name: o.rpc || null },
        (r) => Object.keys((r.account && r.account.venues) || {}), (r, id) => r.account.venues[id]);
      const out = []; states.forEach((x) => { V.s = x; f(C); out.push(C.open ? C.view || "tr" : "welcome"); }); return out.join(","); };
    const pos = { account: { venues: { binance: { ok: true, positions: { BTCUSDT: { size: 1 } } } } } }, flat = { account: { venues: { binance: { ok: true, positions: {} } } } };
    const r = [land(["noaccount"]), land(["dead"]) === "tr" && land(["running"]) === "tr" && land(["unconfirmed"]) === "tr" ? "tr" : "x", land(["halted"]), land(["noaccount"], { bag: { pending: { want: "running" } } }),
      land(["idle"], { rep: flat }), land(["idle"], { rep: pos }), land(["idle"], { rep: { last_reconcile: { ts: "x" } } }), land(["idle"], { rep: { orders: [{ id: 1 }] } }),
      land(["loading", "noaccount"]), land(["loading", "halted"]), land(["loading", "noaccount"], { rpc: "a" }), land(["noaccount", "running"])];
    ok("雲端落點:從沒下過單 → 歡迎頁;在下單／重開沒停住／對帳器停了／已暫停／剛按啟動／帳上有部位／對帳器跑過／有下單紀錄 → 自動下單頁;還沒讀到先開自動下單頁、讀到從沒下過單改歡迎頁(已選策略不動);只判一次",
      r.join("|") === "welcome|tr|tr|tr|welcome|tr|tr|tr|tr,welcome|tr,tr|tr,tr|welcome,welcome", r.join("|")); }
  // cxRetest:本機那半直送(雲端那半走 trSend);cdelRun:雲端刪除,request_id 以名字為單位沿用(CDEL.ids),審過
  // psApply 不在這裡:0.1.26 起 picker 的勾選是草稿,儲存才走 trCfOpen 送出;trExecSend:下單方式(0.1.26)
  // trPvRequest:存金額框請機器重算草稿的預覽(stats_refresh,0.1.27;同 perf.js 不帶 request_id,重送 = 機器回 BUSY)
  // trUbKeep / trUbClose(解除綁定,0.1.45):雲端都走 trSend(沿用 request_id);本機的 tradeSend 不看 request_id
  // trSaveStart(頁首簡化,先存金額再啟動):本機那步 amounts 直送(同 trCfOpen),雲端走 trSend、request_id 照 reqFor.amounts 換;啟動那步一律 trSend
  // psRetryBtn(0.2.3 選擇策略〔再跑一次〕):stats_refresh {retry} 同 trPvRequest 直送——不改執行狀態,重送只是再排一次、runtime 照 _PERF_PENDING 去重
  // trSaveAcctStart(多帳戶存金額順便啟動):同 trSaveStart,本機那步 amounts 直送、雲端走 trSend
  // trSigAsk(開框先算訊號 signal_preview):同 stats_refresh 直送——只算不存,重送只是再算一次
  const entries = ["trSend", "trSigAsk", "trSaveAcctStart", "trSaveStart", "trCfOpen", "trPvRequest", "trExecSend", "trUbKeep", "trUbClose", "cxRetest", "psRetryBtn", "cdelRun"];
  const users = code.split(/\n(?:async )?function /).filter((b) => /S\.api\.tradeSend\(/.test(b)).map((b) => b.slice(0, b.indexOf("(")));
  ok("用 S.api 送指令的函式就是這幾個(多一個就要有人看過它的 request_id 有沒有沿用):" + users.join(), users.length === entries.length && users.every((n) => entries.indexOf(n) >= 0));
  // 會改變執行狀態的那三個指令一律經過 trSend(冪等:重試沿用同一顆 request_id);直接叫 S.api.tradeSend 會繞過它
  // 啟動那一側 0.1.75 起走 trSaveStart(框裡等 ack,頁首簡化 §3.4):resume / resume_wait 與 restart_reconciler 都在那裡經 trSend
  ok("啟動 / 暫停 / 全部平倉都經過 trSend", ["halt", "close_all", "resume", "restart_reconciler"].every((c) => new RegExp('trSend\\(S, (cmd|o\\.cmd|"' + c + '")').test(fn("trAskStop") + fn("trAskStart") + fn("trSaveStart")))
    && !/S\.api\.tradeSend\(/.test(fn("trAskStop") + fn("trAskStart") + fn("trRun")));
  // R2-1:每一次 trRun 都要把 cmd 記進意圖(平倉那趟的結果永遠要講,靠的就是這個標記);漏標的話 close_all 的失敗會被 B-4 的守衛吞掉
  ok("trRun 的呼叫點都帶 cmd:halt / close_all 字面;啟動那邊(trSaveStart)的意圖帶 o.cmd",
    /\], "halt"\)/.test(fn("trAskStop")) && /\], "close_all"\)/.test(fn("trAskStop")) && /const mine = \{ want: "running", cmd: o\.cmd,[^\n]*trSlotSet\(S, acct, mine\);/.test(fn("trSaveStart"))
    && /if \(mine\.cmd === "close_all" && !\(res && res\.ok\)\) \{ trAlert\(trKindOf\(res\) === "unknown" \? trUnsureText\(mine, S\.env === "cloud"\) : trSendError\(res, "stop", S\.env\), "halted", S, "", mine\); \}/.test(fn("trRun")) && /S\.alertPress = press \|\| null;/.test(fn("trAlert")));
  // R2-5:兩層白名單是刻意的雙層防守(主行程一層、renderer 一層),但兩份要逐項相等——漂移了得有人紅
  { const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    const shipped = JSON.parse((mainSrc.match(/const CLOUD_SHIPPED = (\[[^\]]*\]);/) || [])[1] || "null");
    ok("renderer 的 ENV_CLOUD_CMDS 與主行程的 CLOUD_SHIPPED 逐項相等", Array.isArray(shipped) && JSON.stringify(ENV_CLOUD_CMDS) === JSON.stringify(shipped)); }
  /* 冪等(契約 §4):沒排進佇列的失敗與 ack 逾時之後再按 = 同一個意圖 → 沿用上一趟那顆 request_id;
     被接受 / 被主機拒絕 = 這一顆用完了,下一次換新的。不沿用的話,「429 其實前一次已經進去了」會變成 close_all 跑兩次。 */
  { eval(fn("trStopMark")); eval(fn("trStartSeq")); eval(fn("trStopIdSpent")); eval("async " + fn("trSend"));
    const rids = [], bag = { reqIds: {}, sending: {}, api: { tradeSend: async (cmd, args, rid) => { rids.push(rid); return reply; } } };
    let reply = { ok: false, error: "RATE_LIMITED", kind: "undelivered", requestId: "R1" };
    await trSend(bag, "close_all", {}); await trSend(bag, "close_all", {});
    reply = { ok: false, error: "UNKNOWN_RESULT", kind: "unknown", requestId: "R1" };
    await trSend(bag, "close_all", {});
    ok("重試沿用同一顆 request_id(沒送到、結果不明都沿用);別的指令各有各的", rids.join() === ",R1,R1" && bag.reqIds.close_all === "R1" && bag.reqIds.halt === undefined);
    reply = { ok: true, result: {}, requestId: "R1" };
    await trSend(bag, "close_all", {});
    ok("機器收下了 → 這一顆用完(下一次是新的意圖,不可再沿用:15 分鐘內同一顆會被當重送、整個不執行)", bag.reqIds.close_all === undefined);
    bag.reqIds.halt = "R2"; reply = { ok: false, error: "boom", kind: "rejected", requestId: "R2" };
    await trSend(bag, "halt", {});
    ok("機器明白拒絕 → 也是用完(它已經執行過判斷了)", bag.reqIds.halt === undefined); }
  ok("用 L.api 送指令的函式:L 一定是這台電腦那一份", code.split(/\n(?:async )?function /).filter((b) => /L\.api\.tradeSend\(/.test(b)).every((b) => /const L = TR_BAGS\.local[,;]/.test(b)));
  ok("trade.js 沒有 innerHTML / insertAdjacentHTML(雲端來的字串一律 textContent)", !/innerHTML|insertAdjacentHTML|outerHTML/.test(code));
  ok("重開一律回這台電腦:現在看哪一邊不寫進 localStorage / sessionStorage", !/(local|session)Storage[^\n]*ws_env/.test(code) && /const ENV = \{ cur: "local"/.test(code));
  const html = fs.readFileSync(path.join(R, "index.html"), "utf8");
  ok("index.html:切換器是兩顆 aria-pressed 的鈕、開場在這台電腦;舊的狀態帶鈕已退場", /id="env-local" data-env="local" aria-pressed="true"/.test(html) && /id="env-cloud" data-env="cloud" aria-pressed="false"/.test(html) && !/tr-tb-btn/.test(html + code));

  // ── 2b. 雲端的寫入:接線、失敗的話、過場 ──
  { const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), pre = fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8");
    const h = (mainSrc.match(/\n\s*(ipcMain\.)?handle\("cloud-send"[\s\S]*?\n  \}, cloudDenied\);/) || [""])[0];
    // 用 handle() 包裝(它自己就先過 fromOurPage);拒絕時回的是完整形狀,不是 null——畫面要看得懂那是「沒送到」
    ok("main.js:cloud-send 走 handle(),拒絕時回 { ok:false, error:NOT_ALLOWED, kind:undelivered }",
      /\n  handle\("cloud-send"/.test(mainSrc) && /const cloudDenied = \{ ok: false, error: "NOT_ALLOWED", kind: "undelivered" \};/.test(mainSrc) && h.length > 100);
    // 白名單不另抄一份:來源仍是 daemon.js 的 UI_COMMANDS(= api 的 CLOUD_COMMANDS),再交集這一批出貨的四個
    ok("main.js:cloud-send 的白名單沿用 daemon 的 UI_COMMANDS(+ 雲端專屬的 update)、明文排除 credentials,再交集這一批出貨的",
      /cmd === "credentials" \|\| !\(require\("\.\/daemon"\)\.UI_COMMANDS\.has\(cmd\) \|\| CLOUD_ONLY\.indexOf\(cmd\) >= 0\) \|\| CLOUD_SHIPPED\.indexOf\(cmd\) < 0/.test(h)
      && /const CLOUD_ONLY = require\("\.\/cloudcmd"\)\.CLOUD_ONLY_COMMANDS;/.test(mainSrc)
      && JSON.stringify(require("../shell/cloudcmd").CLOUD_ONLY_COMMANDS) === '["delete_strategy","workspace_update"]'
      && !require("../shell/daemon").UI_COMMANDS.has("delete_strategy") && !require("../shell/daemon").UI_COMMANDS.has("workspace_update")
      && /const CLOUD_SHIPPED = \["halt", "close_all", "resume", "resume_wait", "amounts", "execution", "delete_strategy", "credentials_remove", "close_then_unbind", "retest_accounts", "book_account_confirm", "version_restore", "stats_refresh", "signal_preview", "manage_optimize", "manage_backtest", "manage_cancel", "rename_strategy", "workspace_update"\];/.test(mainSrc));
    // api 的測試釘住 update 不在 daemon.js 的 UI_COMMANDS(本機 daemon 不收);這裡也釘一次,免得有人為了過白名單把它塞進去
    ok("update 不在 daemon.js 的 UI_COMMANDS", !require("../shell/daemon").UI_COMMANDS.has("update"));
    ok("用本機 app 不觸發雲端 agent 回合:cloud-send 的白名單沒有 update / restart_reconciler", !/"update"|"restart_reconciler"/.test((mainSrc.match(/const CLOUD_SHIPPED = \[[^\]]*\]/) || [""])[0]));
    ok("#3 main.js:非雲端專屬的指令先過 daemon 的 argsOk(形狀不對 = BAD_ARGS / undelivered,不打 api)",
      /if \(CLOUD_ONLY\.indexOf\(cmd\) >= 0 \? !require\("\.\/cloudcmd"\)\.cloudArgsOk\(cmd, argsSafe\) : !require\("\.\/daemon"\)\.argsOk\(cmd, argsSafe\)\) return \{ ok: false, error: "BAD_ARGS", kind: "undelivered" \};/.test(h)
      && require("../shell/daemon").argsOk("amounts", { amounts: { a: -1 } }) === false && require("../shell/daemon").argsOk("halt", { reason: "x" }) === true);
    { const m = mainSrc.match(/backupChangedOfficial\(`\$\{ws \|\| "none"\}-\$\{new Date\(\)\.toISOString\(\)\}`\.replace\((\/[^\n]*?\/g), "_"\)\)/);
      const re = m ? eval(m[1]) : null;
      ok("#6 備份資料夾名:VERSION 是 agent 寫得到的字串,只留檔名安全字元(../ 寫不出 workspace)",
        !!re && ("../../etc/x" + "-2026-09-22T01:02:03.000Z").replace(re, "_").indexOf("/") < 0 && "1.1.80-2026".replace(re, "_") === "1.1.80-2026"); }
    // 契約 ①:cloudcmd.js 不是 secrets 的信任邊界,閘門在這裡——第三個參數永遠是 null,renderer 塞不進金鑰
    ok("main.js:cloud-send 拒收 secrets(送進 cloudcmd 的第三個參數寫死 null)",
      /await ownedSend\(owner\)\(cmd, Object\.assign\(\{\}, argsSafe, cv\), null, \{ requestId: rid, ackWindowMs: require\("\.\/daemon"\)\.CMD_TIMEOUT_MS\[cmd\] \}\);/.test(h)
      && /cloudCmd\(\)\.send\(cmd, args, secrets, Object\.assign\(\{\}, o, \{ guard: \(\) => cloudHost\(\)\.isOwner\(owner\), host: \(\) => cloudHost\(\)\.hostClaim\(\) \}\)\)/.test(mainSrc) && !/secret/i.test(h.replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "")));
    ok("main.js:機器收下了才叫一次 refresh(true);preload 只多暴露 cloudSend 一支(第四個參數 configVersion 只是一個數字,主行程只在 amounts／execution 收;第五個是誰的哪一台)",
      /if \(r && r\.ok\) \{ cloudHost\(\)\.start\(\); cloudHost\(\)\.refresh\(true\)\.catch\(\(\) => \{\}\); \}/.test(h)
      && /cloudSend: \(cmd, args, requestId, configVersion, owner\) => ipcRenderer\.invoke\("cloud-send", cmd, args, requestId, configVersion, owner\)/.test(pre)); }
  /* 失敗的五種話。409 是**真的沒送出**(api 不排隊、不記稽核):不可沿用本機 daemon 沒跑時 halt 那個「已排隊」,
     也不可沿用本機那組寫死「這台電腦」的句子。已停機不出紅字——整頁會被下一份 state 換成停機態。 */
  { globalThis.t = (k) => k; eval(fn("trSendError"));
    // 雲端的回應一定帶 kind(cloudcmd.js 判的三桶):它知道失敗發生在指令階段還是 ack 階段,本機的代號表看不出來
    const e = (err, kind, extra) => trSendError({ ok: false, error: err, kind: "undelivered", ...extra }, kind, "cloud");
    ok("409 三態各一句:沒有主機 / 還在啟動 / 已停機(不出紅字);machine_state 缺席時不臆測",
      e("MACHINE_NOT_RUNNING", "stop", { machineState: "none" }) === "tr.cloud.noMachine"
      && e("MACHINE_NOT_RUNNING", "stop", { machineState: "starting" }) === "tr.cloud.startingNow"
      && e("MACHINE_NOT_RUNNING", "stop", { machineState: "stopped" }) === ""
      && e("MACHINE_NOT_RUNNING", "stop", { machineState: null }) === "tr.cloud.cmdNotDelivered");
    ok("429 暫停類自己一句(前一次可能已經生效);503 稽核;結果不明 / 被拒 / 其餘各自的雲端版",
      e("RATE_LIMITED", "stop") === "tr.cloud.tooSoonStop" && e("RATE_LIMITED", "start") === "tr.cloud.tooSoon"
      && e("AUDIT_UNAVAILABLE", "start") === "tr.cloud.notSent" && e("UNKNOWN_RESULT", "start", { kind: "unknown" }) === "tr.cloud.cmdUnknown"
      && e("boom", "start", { kind: "rejected" }) === "tr.cloud.cmdRejected" && e("OFFLINE", "start") === "tr.cloud.cmdFailed" && e("OFFLINE", "stop") === "tr.cloud.cmdNotDelivered");
    ok("這台電腦那組一個字都沒變(句子裡寫死「這台電腦」,雲端不可沿用)",
      trSendError({ ok: false, error: "TIMEOUT" }, "stop", "local") === "tr.cmdNotDelivered" && trSendError({ ok: false, error: "UNKNOWN_RESULT" }, "start", "local") === "tr.cmdUnknown"
      && trSendError({ ok: false, error: "UPDATE_REQUIRED" }, "start", "cloud") === "minv.trade");
    delete globalThis.t; }
  /* 稽核 B-1:指令的失敗(§1.4 那五種話)與「讀不到雲端」共用全頁唯一的紅字槽,而 trPaintHead 每一輪都重畫。
     送完指令那一步緊接著就 trPaint(),所以**重畫不可以無條件清空那一格**——清了的話,畫面上一句話都不會出現過
     (只有 srSay 播一次:讀屏聽得到、看得見的人什麼都沒有)。反過來,「讀不到雲端」那一則仍然要自己收。
     這一段真的把 trAlert / trAlertShow 與 trPaintHead 裡那一段原文跑起來,不是看 regex。 */
  { const node = { hidden: true, textContent: "", dataset: {} }, desc = { cls: new Set(), classList: { toggle: (k, on) => (on ? desc.cls.add(k) : desc.cls.delete(k)) } };
    var ENV = { cur: "cloud" }, srSay = () => {}, $ = (id) => (id === "tr-desc" ? desc : node);
    var TR = { alertText: "", alertWant: null, alertSrc: null }, TR_BAGS = { cloud: TR, local: {} };
    globalThis.t = (k) => k;
    eval(fn("trAlert") + "\n" + fn("trAlertShow") + "\n" + fn("trHeadAlert") + "\n" + fn("trWholeMoved") + "\n" + fn("trWholeIn") + "\n" + fn("trWholeSt") + "\n" + fn("trWholeInSay") + "\n" + fn("trWholeInParts") + "\n" + fn("trDescSegs"));
    const head = fn("trPaintHead"), i0 = head.indexOf("if (ro) {");
    const seg = head.slice(i0, head.indexOf("\n  }", i0) + 4);
    const repaint = (c) => new Function("ro", "c", "TR", "trAlert", "envUnreachAlert", "t", "trStamp", seg)(true, c, TR, trAlert, envUnreachAlert, t, () => "x");
    const okNow = { transient: null, last_ok_at: Date.now() }, lost = { transient: "OFFLINE", last_ok_at: Date.now() - 10 * 60 * 1000 };
    if (i0 < 0 || seg.indexOf("envUnreachAlert") < 0) throw new Error("找不到 trPaintHead 裡的紅字槽那一段");
    trAlert("tr.cloud.tooSoonStop", "halted", TR, "cmd");
    repaint(okNow);
    /* 頁首簡化(設計實作審查必改 1):指令的失敗畫在狀態句的原因那一段——trPaintHead 拿 trHeadAlert 的字、照 trDescSegs 的段落畫進 #tr-desc。
       這裡真的跑那兩支:重畫之後失敗句還在、是 danger 那一段,狀態詞與後果(第一段)照留;#tr-alert 那一行不出 */
    const segs = trDescSegs("已暫停，停損也不執行 · 原因", trHeadAlert(TR));
    ok("B-1 送完指令寫的那一則錯誤,下一次重畫還在、畫在狀態句的原因那一段(紅字),狀態詞與後果照留",
      TR.alertText === "tr.cloud.tooSoonStop" && JSON.stringify(segs) === JSON.stringify([{ t: "已暫停，停損也不執行" }, { t: " · " }, { t: "tr.cloud.tooSoonStop", c: "danger" }])
      && /const alc = trHeadAlert\(TR_BAGS\[ENV\.cur\]\);/.test((fn("trPaintHeadText") + fn("trPaintHead"))) && /trDescSegs\(vis, alc, stale\)\.forEach/.test((fn("trPaintHeadText") + fn("trPaintHead"))));
    ok("指令的失敗不另開 #tr-alert 那一行", node.hidden === true);
    repaint(lost); repaint(okNow);
    ok("B-1 讀不到雲端、又連回來:指令那一則照留,不蓋掉也不洗掉(稽核 ma-ui-026 八-3)", TR.alertText === "tr.cloud.tooSoonStop" && TR.alertSrc === "cmd" && TR.alertWant === "halted");
    trAlert("", null, TR); repaint(lost);
    ok("B-1 讀不到雲端時照樣寫自己那一則、自己一行(#tr-alert;不畫進狀態句)", TR.alertText === "tr.cloud.unreach" && TR.alertSrc === "unreach" && node.hidden === false && trHeadAlert(TR) === "");
    repaint(okNow);
    ok("B-1 讀得到了,自己寫的那一則自己收掉", TR.alertText === "" && node.hidden === true);
    /* 稽核 B-2:逾時 = 這個意圖到此為止(Wei 拍板),`reqIds` 要一起清。不清的話下一次按會沿用同一顆,
       而 api 的佔位還在(900 秒)→ 回 duplicate、不再排一次 → 畫面說「結果不明」,機器繼續用真錢跑。 */
    TR = { env: "cloud", st: cloudSt(okc("running")), pending: { want: "halted", until: Date.now() - 1 }, reqIds: { halt: "R1" }, alertText: "", alertWant: null, alertSrc: null };
    TR_BAGS.cloud = TR;
    eval(fn("trPendState")); eval(fn("trPauseProven")); eval(fn("trPressMs")); eval(fn("trWholeSt")); eval(fn("trWholeReport")); eval(fn("trRepAfter")); eval(fn("trPauseSeen")); eval(fn("trWholeDone")); eval(fn("trWholeAllStopped")); eval(fn("trWholeClear")); eval(fn("trCloseSaid")); eval(fn("trUnsureText")); eval(fn("trAcctSay")); eval(fn("trDropStopIds")); eval(fn("trAcctPendCheck")); eval(fn("trOwnPausedCheck")); eval(fn("trStopUnx")); eval(fn("trHaltNot")); eval(fn("trPendingCheck"));
    trPendingCheck();
    ok("B-2 逾時:pending 與 reqIds 一起清,而且只說「結果不明」(按的是暫停、沒收到回條:主機收到才會停;收到回條的照舊那句)",
      TR.pending === null && Object.keys(TR.reqIds).length === 0 && TR.alertText === "tr.cloud.haltWaiting");
    ok("暫停、平倉、啟動 × 收到回條沒有 × 雲端與這台電腦:只有雲端、按的是暫停、沒收到回條才換句", JSON.stringify([["halted", "halt"], ["halted", "close_all"], ["running", "resume"]].map(([want, cmd]) => [[0, 1], [1, 1], [0, 0]].map(([acked, c]) => trUnsureText({ want, cmd, acked: !!acked }, !!c).slice(3))))
      === JSON.stringify([["cloud.haltWaiting", "cloud.cmdUnknown", "cmdUnknown"], ["cloud.closeWaiting", "cloud.cmdUnknown", "cmdUnknown"], ["cloud.cmdUnknown", "cloud.cmdUnknown", "cmdUnknown"]]));
    // 平台送滿 6 次放棄(ack 回 gave_up):不能再講「主機收到才會停」,改看按下之後的回報;等待收掉、下一次按暫停換 id(designer topbar-running §15.3)
    { for (const n of ["trPressStopped", "trCloseNot", "trTradingAfter", "trCloseOk", "trCloseHeld", "trFlatSince", "trCloseGot", "trCloseBusy", "trStopText", "trStopSay", "trStopAsk", "trStopTold", "trSureIs", "trStartOpen"]) eval(fn(n)); eval((/^const TR_STILL_UNX = .*;$/m.exec(src)[0]).replace(/const /g, "var "));
      const TR_ASK_MS = 10000, TR_ASK_GONE_MS = 60000, keep = globalThis.trPaint; let paints = 0; eval("var trPaint = () => { paints++; }, trPollSoon = () => {};");
      const go = async (halted, late, res, cmd) => {
        const at = Date.now() - 200000, st = cloudSt(okc("running"), rep({ halt: { halted } })); Object.assign(st.cloud, { reported_at: (late ? Date.now() : at - 60000) / 1000 });
        const p = { want: "halted", cmd: cmd || "halt", at, until: Date.now() + 40000, maybe: true, id: "Q1", was: false, over: [] }, asked = [];
        TR = { env: "cloud", st, api: { tradeAck: async (id) => { asked.push(id); return res; } }, pending: p, pendBy: {}, acctErrs: {}, reqIds: { halt: "R1", close_all: "R2" }, sig: {}, alertText: "tr.cloud.haltWaiting", alertWant: "halted", alertSrc: "cmd", alertPress: p };
        trStopAsk(); trStopAsk(); await new Promise((r) => setImmediate(r));
        return [asked.length, TR.pending === null, Object.keys(TR.reqIds).join(), trStopText(p, TR.alertText, null)]; };
      const GONE = { state: "gave_up" }, J2 = JSON.stringify;
      const got = [await go(false, true, GONE), await go(false, false, GONE), await go(true, true, GONE), await go(false, true, { state: "pending" }), await go(false, true, null), await go(false, true, { state: "done", ok: true, result: "x" })];
      ok("平台放棄了:還在下單寫沒送到、沒有新回報寫不明、停了不寫;還在等與問不到照舊那句;放棄之後回條到了照回條。同一個 id 10 秒內只問一次",
        J2(got) === J2([[1, true, "close_all", "tr.cloud.cmdNotDelivered"], [1, true, "close_all", "tr.cloud.cmdUnknown"], [1, true, "close_all", ""], [1, false, "halt,close_all", "tr.cloud.haltWaiting"], [1, false, "halt,close_all", "tr.cloud.haltWaiting"], [1, false, "halt,close_all", "tr.cloud.cmdUnknown"]]), J2(got)); }
    TR = { env: "cloud", st: cloudSt(okc("running"), rep({ halt: { halted: true, source: "web" } })), pending: { want: "halted", until: Date.now() + 1e6 }, reqIds: { halt: "R1" }, alertText: "", alertWant: null, alertSrc: null };
    TR_BAGS.cloud = TR; trPendingCheck();
    ok("B-2 收斂:同樣清掉(下一次按是新的意圖)", TR.pending === null && Object.keys(TR.reqIds).length === 0 && TR.alertText === "");
    /* 29026(09-23):雲端啟動收過 ok 回條、對帳器從沒起來(dead)——結果是知道的,逾時那一句不可以說「還沒回報」。
       但只信回條**之後**存的回報(稽核 B):伺服器時鐘刻意比這台電腦快一小時,不換算時鐘的比法會把回條前的舊回報當成新的 */
    const deadRep = rep({ reconciler: { alive: false } }), NOW = Date.now(), SKEW = 3600 * 1000, ACK = NOW - 250 * 1000;
    const ackSt = (repAfterAckMs, report, alive = true) => cloudSt(okc("running", {
      reported_at: (ACK + SKEW + repAfterAckMs) / 1000, server_time: (NOW + SKEW) / 1000, fetched_at: NOW }), report, alive);
    const timedOut = (st, pend) => { TR = { env: "cloud", st, pending: { want: "running", until: NOW - 1, ...pend }, reqIds: { resume_wait: "R2" }, alertText: "", alertWant: null, alertSrc: null };
      TR_BAGS.cloud = TR; trPendingCheck(); return TR.alertText; };
    ok("啟動收過 ok 回條、回條 60 秒後存的回報說下單程式沒起來:逾時說「收下了但沒在跑」,不說「還沒回報」",
      timedOut(ackSt(60000, deadRep), { acked: true, ackedAt: ACK }) === "tr.cloud.startedNotRunning" && TR.pending === null && TR.alertWant === "running");
    ok("…手上那份回報比回條早(60 秒前存的):照舊「結果不明」", timedOut(ackSt(-60000, deadRep), { acked: true, ackedAt: ACK }) === "tr.cloud.cmdUnknown");
    ok("…回報只比回條晚 5 秒(可能是回條前就在送的舊回報,20 秒的邊):照舊「結果不明」", timedOut(ackSt(5000, deadRep), { acked: true, ackedAt: ACK }) === "tr.cloud.cmdUnknown");
    ok("…沒有回條時間 / 沒有伺服器時間:不能證明回報比較新,照舊「結果不明」",
      timedOut(ackSt(60000, deadRep), { acked: true }) === "tr.cloud.cmdUnknown"
      && timedOut(cloudSt(okc("running", { reported_at: (ACK + SKEW + 60000) / 1000, fetched_at: NOW }), deadRep), { acked: true, ackedAt: ACK }) === "tr.cloud.cmdUnknown");
    ok("…沒收到回條(結果不明)的啟動逾時:照舊「結果不明」", timedOut(ackSt(60000, deadRep), { unknown: true }) === "tr.cloud.cmdUnknown");
    ok("…收過回條、但狀態不是 dead(例:還是已暫停):照舊「結果不明」",
      timedOut(ackSt(60000, rep({ reconciler: { alive: false }, halt: { halted: true, source: "web" } })), { acked: true, ackedAt: ACK }) === "tr.cloud.cmdUnknown");
    ok("…收過回條、但雲端狀態讀不到新的(alive:false):不斷言沒在跑,照舊「結果不明」",
      timedOut(ackSt(60000, deadRep, false), { acked: true, ackedAt: ACK }) === "tr.cloud.cmdUnknown");
    /* 啟動之後機器隨即自動暫停(接回後讀帳是空的,designer rebind-autohalt-ux 3.1):當場收掉過場、不出「沒有送到」,原因交給頁首。
       按下之前就掛著的暫停、用戶自己按的暫停都不算。雲端的暫停時間是機器時鐘,換成伺服器時鐘比(這裡伺服器快一小時) */
    const PRESS = NOW - 3000, iso = (ms) => new Date(ms).toISOString();
    const startPend = (env, report, extra) => { TR = { env, st: env === "cloud" ? cloudSt(okc("running", { server_time: (NOW + SKEW) / 1000, fetched_at: NOW }), report) : { alive: true, report },
      pending: { want: "running", at: PRESS, until: NOW + 1e6, ...extra }, reqIds: { resume: "R3" }, alertText: "", alertWant: null, alertSrc: null };
      TR_BAGS[env] = TR; trPendingCheck(); return TR; };
    const autoH = (atMs, source = "reconciler") => rep({ halt: { halted: true, source, at: iso(atMs), reason: "positions read back empty while strategies still hold targets" } });
    { const a = startPend("local", autoH(PRESS + 1000));
      ok("本機:按啟動 1 秒後對帳器自動暫停 → 過場當場收掉、request_id 清掉、不出紅字", a.pending === null && Object.keys(a.reqIds).length === 0 && a.alertText === ""); }
    { const a = startPend("local", autoH(PRESS - 60000));
      ok("…暫停是按下之前就掛著的:不收(等收斂或逾時)", a.pending !== null && a.alertText === ""); }
    { const a = startPend("local", autoH(PRESS + 1000, "web"));
      ok("…是用戶自己按的暫停(source web):不收", a.pending !== null); }
    { const a = startPend("local", autoH(PRESS + 1000), { at: undefined });
      ok("…過場沒有按下時間(舊的掛法):不收", a.pending !== null); }
    { const a = startPend("cloud", autoH(PRESS + SKEW + 1000));
      ok("雲端:機器時鐘比這台快一小時、暫停在按下 1 秒後 → 收掉", a.pending === null && a.alertText === ""); }
    { const a = startPend("cloud", autoH(PRESS + 1000));
      ok("…同一個時間戳不換時鐘看是「按下之後」,換成伺服器時鐘其實早了一小時 → 不收", a.pending !== null); }
    delete globalThis.t; }
  // 在途的指令:切換器那一格出呼吸點(切走也看得到)。詞不可沿用 side.starting——那是主機在開機,不是指令在路上
  { const c1 = envCell("cloud", cloudSt(okc("running")), true), c2 = envCell("cloud", cloudSt(okc("running"), rep({ halt: { halted: true, source: "reconciler", at: "t1" } })), true);
    const lp = (want) => envCell("local", { alive: true, report: rep() }, { want });
    ok("在途指令 → 兩邊都是 busy、頂列不寫;雲端說 env.st.sending,這台電腦說暫停中／啟動中;紅短劃仍然優先",
      c1.dot === "busy" && c1.word === "env.st.sending" && c1.run === false && c2.dot === "bad" && c2.word === "env.st.autoPaused"
      && c1.top === null && lp("halted").dot === "busy" && lp("halted").word === "tr.stopping" && lp("running").word === "tr.starting" && !lp("halted").run && lp("halted").top === null); }
  // 兩袋各自收斂、兩袋任一有過場就把輪詢調快(本機原本只看自己那袋)
  ok("trPoll:兩邊的過場都檢查、任一邊有過場就每 2.5 秒一輪、雲端有過場時每輪都重讀狀態",
    /trWith\(L, trPendingCheck\); trWith\(C, trPendingCheck\);/.test(fn("trPoll")) && /trPendAny\(L\) \|\| trPendAny\(C\) \|\| trBurstOn\(ENV\.burst, Date\.now\(\)\) \|\| tcWait \? TR_POLL_PENDING/.test(fn("trPoll"))
    && /ENV\.cloudDirty \|\| trPendAny\(C\) \|\|/.test(fn("trPoll")) && /local: trWith\(TR_BAGS\.local, \(\) => envCell\("local", TR_BAGS\.local\.st, TR_BAGS\.local\.pending\)\), cloud: trWith\(C, \(\) => envCell\("cloud", C\.st, !!C\.pending \|\| C\.save === "saving"\)\)/.test(fn("envPaint")));
  // 等的過程中主機停機:人要看到的是「它停了」,不是「我按的那個不知道怎樣」
  ok("trPendingCheck:雲端停機 → 直接清過場、不出「結果不明」;收斂了就把 request_id 一起清掉",
    /if \(cloud && envCloudKind\(TR\.st\) === "stopped"\) \{ TR\.pending = null; trClearRunIds\(TR\.reqIds\); trAlert\(""\); return; \}/.test(fn("trPendingCheck"))
    && /if \(pst === p\.want \|\| acctDone \|\| autoHalted \|\| noneUp\) \{ TR\.pending = null; trClearRunIds\(TR\.reqIds\); if \(p\.want === "halted" && TR\.alertPress && TR\.alertPress\.cmd === "close_all"\) trWholeClear\(\); else trAlert\(""\); \}/.test(fn("trPendingCheck")));
  /* 逾時還沒收斂:雲端的 ack 只代表機器收下了,沒收斂多半是那份回報還沒送出來。
     這一條**只准**出「結果不明」——說「沒送到」就是叫一個暫停其實已經生效的人去交易所撤 key(規格 §1.3)。 */
  { const timeout = fn("trPendingCheck").slice(fn("trPendingCheck").indexOf("else if (Date.now() > p.until)"));
    const cloudArm = timeout.slice(0, timeout.indexOf("\n      : p.unknown"));
    ok("雲端逾時只說「結果不明」(或收過回條的啟動:「收下了但沒在跑」),不說「沒送到」、不說「失敗」;這台電腦那兩句原封不動",
      /cloud \? \(p\.acked && p\.want === "running" && state === "dead" && TR\.st\.alive && repAfterAck \? t\("tr\.cloud\.startedNotRunning"\) : trUnsureText\(p, true\)\)/.test(cloudArm) && !/cmdNotDelivered|cmdFailed/.test(cloudArm)
      && !/tr\.cloud\.cmdNotDelivered|tr\.cloud\.cmdFailed/.test(timeout)
      && /p\.unknown \? t\("tr\.cmdUnknown"\) : p\.want === "halted" \? t\("tr\.cmdNotDelivered"\) : t\("tr\.cmdFailed"\)/.test(timeout)); }
  /* 雲端啟動**不順帶送 restart_reconciler**(規格 §4.2-2):那份報告可能是一分鐘前的,照它判等於瞎猜——
     多吃一格速率桶、多一筆稽核。本機那條不動。 */
  ok("啟動(trSaveStart):雲端只送 resume / resume_wait;這台電腦照舊視 trRecAll(單帳戶 = trRecRunning;多帳戶 = 每一支都在跑)補 restart_reconciler(alone 的由機器自己起,不補;主機換成一次啟動一個帳戶也不補)",
    /const w0 = \(trWholeSt\(S\) \|\| \{\}\)\.report, args = acct \? Object\.assign\(\{ accounts: \[acct\] \}, trStartOne\(w0\) && trAllDown\(w0\) \? \{ alone: true \} : \{\}\) : \{\};/.test(fn("trSaveStart")) && /\n\s*res = cloud \? await trSend\(S, o\.cmd, args, null, undefined, owner\) : await trSend\(S, o\.cmd, args, o\.how, stops\);/.test(fn("trSaveStart"))
    && /if \(!cloud && !args\.alone && !trWholeBarred\(S, acct\) && res && res\.ok && !trHeldVenue\(res\) && !trHeldAccts\(res\) && slot\(\) === mine && !\(o\.acct \? trRecRunningAcct\(S\.st, o\.acct\) : trRecAll\(S\.st\)\)\) res = await trSend\(S, "restart_reconciler", trRestartArgs\(S\.st, o\.acct\)\);/.test(fn("trSaveStart")));
  /* 緊急停止不可以被自己的過場態鎖住(規格 §1.3,Wei 拍板):前一個指令還在路上不是「不能停」的理由。
     重複送 halt 是安全的(api 有自己的速率桶、本機 daemon 沒跑時照樣排隊 daemon.js:149,而且重試沿用同一顆 request_id)。
     啟動方向照舊鎖住——那個重複送就是真的多開一次倉。 */
  ok("過場中:暫停那一側照樣按得下去;啟動那一側鎖住;沒有過場時兩側都不鎖",
    trBtnLocked({ want: "running" }, true) === false && trBtnLocked({ want: "halted" }, true) === false
    && trBtnLocked({ want: "halted" }, false) === true && trBtnLocked({ want: "running" }, false) === true
    && trBtnLocked(null, false) === false && trBtnLocked(null, true) === false);
  /* spec-desktop-start-pending-stop(Wei 拍 B 版):按下啟動、還沒生效那一段(ack 之前也一樣)暫停要按得到——
     有任何過場就算暫停側;主鈕在啟動在途時仍鎖著講實話(trStartPending),暫停的出口是旁邊的 #tr-go-stop。 */
  ok("啟動在途(ack 之前)就算暫停側;暫停在途也是;沒有過場時照狀態",
    trStopSideNow("halted", { want: "running" }) === true && trStopSideNow("halted", { want: "halted" }) === true
    && trBtnLocked({ want: "running" }, trStopSideNow("halted", { want: "running" })) === false
    && trStopSideNow("running", null) === true && trStopSideNow("halted", null) === false
    && trStartPending({ want: "running" }) === true && trStartPending({ want: "halted" }) === false && trStartPending(null) === false);
  // 三個入口(鈕的可按性、click、真的送出去那一層)只認同一條規則:哪一個漏掉,停止鈕就會在某條路上被鎖住
  ok("鈕 / click / trRun 三處都走 trBtnLocked(鈕與 click 的那一側由 trStopSideNow 判),沒有人再直接用 TR.pending 或 S.pending 擋",
    /const locked = ask \? pendingAcct : trBtnLocked\(pending, trStopSideNow\(state, pending\) \|\| trRestartUnconfirmed\(r\)\) \|\| trStartPending\(pending\) \|\| flying;/.test(fn("trGoView"))
    && /const gv = trGoView\(state, trReport\(\), TR\.pending, Date\.now\(\)\)/.test((fn("trPaintHeadText") + fn("trPaintHead"))) && /flying = gv\.flying, locked = gv\.locked;/.test((fn("trPaintHeadText") + fn("trPaintHead")))
    && /aria-disabled", locked \? "true" : "false"/.test((fn("trPaintHeadText") + fn("trPaintHead"))) && /b\.addEventListener\("click", \(\) => trGoClick\(b\)\);/.test((fn("trPaintHeadText") + fn("trPaintHead")))
    && /const state = \(b && b\.id === "tr-go" && trDeafAll\(\)\) \|\| envHeadState\(TR\.st, Date\.now\(\)\);/.test(fn("trGoClick")) && /const stopSide = trStopSideNow\(state, TR\.pending\) \|\| trRestartUnconfirmed\(trReport\(\)\);[^\n]*\n\s*if \(trBtnLocked\(TR\.pending, stopSide\)\) return null;/.test(fn("trGoClick"))
    && /if \(trStartPending\(TR\.pending\) \|\| trHaltInFlight\(TR\.pending, Date\.now\(\)\)\) return null;/.test(fn("trGoClick"))
    && /for \(const step of steps\) \{ if \(S\.pending !== mine\) break;/.test(fn("trRun"))
    && /if \(trBtnLocked\(S\.pending, want === "halted"\)\) return;/.test(fn("trRun"))
    && !/if \(TR\.pending\) return;|if \(S\.pending\) return;/.test((fn("trPaintHeadText") + fn("trPaintHead")) + fn("trRun")));
  // 主鈕:雲端不再是唯讀的擺設(停機那一態仍然是「加值」);整頁級的「只能看」退場
  ok("trPaintHead:雲端的主鈕可按(只有停機那一態換成加值鈕),整頁唯讀說明不再畫",
    /if \(ro && stopped\) \{/.test((fn("trPaintHeadText") + fn("trPaintHead"))) && /trPaintRoNote\(null\);/.test(code) && !/"tr\.ro\.note"/.test(code)
    && /const up = ro \? envCloudKind\(TR\.st\) === "running" : trChannelUp\(TR\.st\);/.test((fn("trPaintHeadText") + fn("trPaintHead"))));
  // 寫進雲端的確認框要標明目的地(規格 §5:刻意講三次);本機不給那兩個參數,框逐位元組不變
  { const app2 = fs.readFileSync(path.join(R, "app.js"), "utf8"), html2 = fs.readFileSync(path.join(R, "index.html"), "utf8");
    ok("confirmBox 有 env / footWhere / lead 三個選用參數,DOM 兩個槽在,關框時一起收掉",
      /function confirmBox\(\{ title, lines, ok, onOk, opener, alt, mark, markKind, extra, okDisabled, okWhy, env, footWhere, lead, single, cancel, choices, choicesLabel, keep, details, detailsOpen, onCancel, focus, link, stay, note, wrapTitle, sections, tail, armMs, dblGuard, owned \}\)/.test(app2)
      && /<span class="envm" id="del-env" hidden><\/span>/.test(html2) && /<span class="del-where" id="del-where" hidden><\/span>/.test(html2)
      && /\$\("del-env"\)\.hidden = true; \$\("del-where"\)\.hidden = true; \$\("del-modal"\)\.querySelector\("\.modal-head"\)\.classList\.remove\("cloud"\); \$\("del-cancel"\)\.hidden = false;/.test(app2.slice(app2.indexOf("function delClose"))));
    ok("雲端的框:灰標題列 + 「雲端」記號 + 錢記號 + 鈕上方的目的地那一行;暫停與啟動都經過同一支",
      /o\.env = "cloud"; o\.mark = envMoneyText\(money\) \|\| null; o\.markKind = money \|\| null;/.test(fn("trCloudBox"))
      && /t\("tr\.cloud\.footWhere", \{ where: t\("env\.cloud"\), money: envMoneyText\(money\), venue: ven \}\)/.test(fn("trCloudBox")) && /const ven = trMulti\(r\) && !r\.__acct && trAcctList\(r\)\.length \? \(o\.ven != null \? o\.ven : trWholeVenueText\(r\)\) : trVenueLabel\(id, true\);/.test(fn("trCloudBox"))
      && /confirmBox\(trCloudBox\(\{/.test(fn("trAskStop")) && /confirmBox\(trCloudBox\(Object\.assign\(\{/.test(fn("trAskStart"))
      && /if \(TR\.env !== "cloud"\) return o;/.test(fn("trCloudBox"))); }
  { // QA 0158 P2-3:共用確認框的 title(呼叫端開框後設的全文 tooltip)開框、關框都清掉;rAF 晚到(背景視窗節流)不替已關的框掛 open
    const app3 = fs.readFileSync(path.join(R, "app.js"), "utf8"), ns3 = fs.readFileSync(path.join(R, "newstrategy.js"), "utf8");
    const body = (src, name) => { const i = src.indexOf("function " + name + "("), j = src.indexOf("\n}\n", i); return i < 0 ? "" : src.slice(i, j); };
    const line = body(app3, "confirmBox").split("\n").find((l) => /\$\("del-title"\)\.textContent = title;/.test(l)) || "";
    const tt = { attrs: { title: "安裝「Supertrend」？" }, textContent: "", classList: { toggle() {} }, removeAttribute(k) { delete this.attrs[k]; } };
    new Function("$", "title", "wrapTitle", line)(() => tt, "暫停下單", false);
    ok("confirmBox 換標題時清掉上一個框的 title 屬性", tt.textContent === "暫停下單" && !("title" in tt.attrs), JSON.stringify(tt.attrs));
    const clr = /\$\("del-title"\)\.removeAttribute\("title"\)/, guard = /requestAnimationFrame\(\(\) => \{ if \(!sc\.hidden\) sc\.classList\.add\("open"\); \}\)/;
    ok("刪對話框開框、delClose 關框也清 title;del／ns 兩個 scrim 的 rAF 先看還開著才加 open",
      clr.test(body(app3, "delConfirm")) && clr.test(body(app3, "delClose")) && guard.test(body(app3, "delConfirm")) && guard.test(body(app3, "confirmBox")) && guard.test(body(ns3, "nsOpen"))); }

  // ── 3. 雲端那一邊是哪一種 ──
  ok("還沒問到 = loading", envCloudKind(null) === "loading" && envCloudKind({ cloud: {} }) === "loading");
  ok("沒登入 / 舊登入 / 被撤銷 = signedOut", ["NO_LOGIN", "NO_APP_SECRET", "REVOKED"].every((c) => envCloudKind(cloudSt({ code: c }, null)) === "signedOut"));
  ok("還沒成功讀到過 = unreach", ["OFFLINE", "RATE_LIMITED", "BAD_RESPONSE"].every((c) => envCloudKind(cloudSt({ code: c }, null)) === "unreach"));
  ok("主機四態;不認得的當 none", ["none", "starting", "stopped", "running"].every((s) => envCloudKind(cloudSt(okc(s))) === s) && envCloudKind(cloudSt(okc("weird"))) === "none");

  // ── 切換器每格 ──
  const cell = (e, s, p) => { const c = envCell(e, s, p); return [c.money, c.run, c.dot, c.word].join(); };
  ok("還沒有狀態(開機第一輪 st = null):不丟例外、不算統一停止", (() => { try { return envCell("local", null, false).word !== "tr.s.presStopped"; } catch (_) { return false; } })());
  ok("這台電腦:沒連帳戶 = 只有字;模擬 / 真錢記號;下單中才有綠點", cell("local", { alive: true, report: rep({ venues: {} }) }) === ",false,," && cell("local", { alive: true, report: rep({ venues: P, account: null }) }) === "paper,true,," && cell("local", { alive: true, report: rep() }) === "real,true,,");
  ok("過場中 / 讀帳失敗 / 常駐程式不在:沒有綠點,各自說得出是哪一種", cell("local", { alive: true, report: rep() }, { want: "halted" }) === "real,false,busy,tr.stopping" && cell("local", { alive: true, report: rep({ account: { venues: { binance: { ok: false } } } }) }) === "real,false,,cx.failShort" && cell("local", { alive: false, report: rep() }) === "real,false,,tr.notStarted");
  // Binance 金鑰重查出事:單可能送不出去 → 這台電腦那格不亮綠點(原本 trKeyBad 沒有任何測試:變異成恆 false 這裡會紅)
  { const live = { alive: true, report: rep() }, withV = (reason, fn) => { globalThis.CXF = { bn: { verdict: reason ? { reason } : null } }; try { return fn(); } finally { delete globalThis.CXF; } };
    ok("金鑰出事(IP 換了 / 交易權限沒了 / 被拒)→ 這台電腦那格不亮綠點;雲端那格不受影響", ["IP_CHANGED", "TRADING_LOST", "KEY_REJECTED", "REJECTED"].every((r) => withV(r, () => cell("local", live) === "real,false,,cx.failShort" && envCell("local", live).top === "cx.failShort" && envCell("cloud", cloudSt(okc("running"))).run === true && trKeyBad("local") === true && trKeyBad("cloud") === false)));
    ok("沒有 verdict / CXF 還沒載入 → 不算出事", withV(null, () => trKeyBad("local") === false) && trKeyBad("local") === false && cell("local", live) === "real,true,,");
    // 對外 IP 換了也只寫短詞:句子、新 IP 與複製鈕在 設定 分頁那一列下面(設定分頁複看 §9.2,同一頁不講兩次)
    ok("狀態行與頂列都只寫短詞 cx.failShort,不帶 IP", /if \(bad\) \{ p\.fail = t\("cx\.failShort"\); p\.bad = true; \}/.test(fn("trStateParts")) && !/cx\.failIp|cxFailWord/.test(src)); }
  // 設計 v4 §7:下單停了而且不是人按的(監督者被叫去跑、卻沒在跑)= 出事,沿用 env.st.autoPaused(「已暫停」)那一套;你還沒按啟動 = 沒有記號
  { const dead = (wanted, hb) => ({ alive: true, report: rep({ reconciler: { alive: false, heartbeat_at: hb }, daemon: { reconciler: { wanted, running: false } } }) });
    ok("異常停止 → 紅短劃 + tr.s.died,頂列寫沒有在下單;過場中不算", cell("local", dead(true, 1700000000)) === "real,false,bad,tr.s.died" && envCell("local", dead(true, 1700000000)).top === "tr.s.notTrading" && cell("local", dead(true, 1), { want: "running" }) === "real,false,busy,tr.starting");
    ok("關 app 重開、還沒按啟動、有金額 → 紅短劃,頂列不寫字;自己按暫停後才重開、從沒啟動過 → 沒有記號", [false, undefined].every((w) => cell("local", dead(w, 1700000000)) === "real,false,bad,tr.halted" && envCell("local", dead(w, 1700000000)).top === null)
      && cell("local", { alive: true, report: rep({ ...dead(false, 1700000000).report, halt: { halted: true, source: "user" } }) }) === "real,false,,tr.halted" && cell("local", dead(false, null)) === "real,false,,tr.notStarted"); }
  ok("人按的暫停不叫人;不是人按的(對帳器 / 健檢)才出紅記號", cell("local", { alive: true, report: rep({ halt: { halted: true, source: "web", at: "t1" } }) }) === "real,false,,tr.halted" && cell("local", { alive: true, report: rep({ halt: { halted: true, source: "reconciler", at: "t1" } }) }) === "real,false,bad,env.st.autoPaused");
  ok("紅短劃不記「看過」:envCell 沒有 sig、ENV 沒有 seen;解除了才消", !("sig" in envCell("cloud", cloudSt(okc("running"), rep({ halt: { halted: true, source: "reconciler", at: "t1" } })))) && !/seenSig|ENV\.seen|\bout\.sig\b/.test(code) && envCell("cloud", cloudSt(okc("running"))).dot === null);
  ok("雲端:未登入 / 未啟動只有字(格子照樣可按);啟動中 = busy;已停機 = 錢記號 + 紅記號", cell("cloud", cloudSt({ code: "NO_LOGIN" }, null)) === ",false,,env.st.signedOut" && cell("cloud", cloudSt(okc("none"), null)) === ",false,,env.st.none" && cell("cloud", cloudSt(okc("starting"), null)) === ",false,busy,side.starting" && cell("cloud", cloudSt(okc("stopped"), rep(), false)) === "real,false,bad,side.stopped");
  ok("雲端:停機主機的舊快取(alive=false)不可以亮綠點,講讀不到狀態;一次都沒讀到 / 還沒問到什麼都不講", cell("cloud", cloudSt(okc("running"), rep(), false)) === "real,false,,tm.stUnknown" && cell("cloud", cloudSt({ code: "OFFLINE" }, null)) === ",false,," && cell("cloud", null) === ",false,,");
  ok("雲端:運行中 + 回報夠新才是下單中", cell("cloud", cloudSt(okc("running"))) === "real,true,,");

  // ── 切換器 A 案:格內只留一個記號;錢記號與狀態詞進 title / aria-label ──
  const halted = envCell("cloud", cloudSt(okc("running"), rep({ halt: { halted: true, source: "reconciler", at: "t1" } })));
  ok("A 記號優先序:出事 = 紅短劃(同一件事每一輪都是) > 在途 > 下單中", envCellMark(halted) === "bad" && envCellMark.length === 1 && envCellMark({ dot: "busy", run: true }) === "busy" && envCellMark({ dot: null, run: true }) === "run" && envCellMark({ dot: null, run: false }) === null);
  ok("A 啟動中 = 呼吸點;下單中 = 綠點;平常 / 未登入 / 未啟動 = 什麼都沒有", envCellMark(envCell("cloud", cloudSt(okc("starting"), null))) === "busy" && envCellMark(envCell("cloud", cloudSt(okc("running")))) === "run"
    && [cloudSt(okc("none"), null), cloudSt({ code: "NO_LOGIN" }, null), cloudSt(okc("running"), rep({ halt: { halted: true, source: "web" } }))].every((x) => envCellMark(envCell("cloud", x)) === null));
  const W = (x) => { const w = envCellWords(x); return w.money + "|" + w.state; };
  ok("A 另一邊的詞進得了 title / aria-label:真錢 + 已暫停(env.st.autoPaused);下單中;未登入;自己按的暫停也說得出來(頂列不寫)", W(halted) === "tr.mode.real|env.st.autoPaused" && W(envCell("cloud", cloudSt(okc("running")))) === "tr.mode.real|tr.autoOn"
    && W(envCell("cloud", cloudSt({ code: "NO_LOGIN" }, null))) === "null|env.st.signedOut" && W(envCell("local", { alive: true, report: rep({ venues: P, account: null, halt: { halted: true, source: "web" } }) })) === "tr.mode.paper|tr.halted");
  ok("trPaintHead 裡沒有未宣告的 st(踩過:雲端正常讀得到時整頁丟 ReferenceError、標題停在上一邊的字)", !/(^|[^.\w])st\b/.test((fn("trPaintHeadText") + fn("trPaintHead"))));
  // 設計師 R2-1:同一份狀態下,切換器那一格的詞(tooltip)= 標題描述。envHeadWord 只管不是人按的那幾種,自己按的暫停標題寫 tr.halted
  const same = (st) => { const h = envHeadState(st, 1e12); return envCell(st.cloud ? "cloud" : "local", st, false).word === (envHeadWord(h, st) || (h === "halted" ? "tr.halted" : null)); };
  const autoH = { halt: { halted: true, source: "reconciler", at: "t1" } }, userH = { halt: { halted: true, source: "web", at: "t1" } };
  ok("R2-1 兩處同一個詞:自動暫停(雲端 / 這台電腦)、已停機、自己按的暫停;下單中沒有詞", [cloudSt(okc("running"), rep(autoH)), { alive: true, report: rep(autoH) }, cloudSt(okc("stopped", { stale: true }), rep(), false), cloudSt(okc("running"), rep(userH)), cloudSt(okc("running")), { alive: true, report: rep() }].every(same)
    && envHeadWord("halted", cloudSt(okc("running"), rep(autoH))) === "env.st.autoPaused" && envHeadWord("halted", cloudSt(okc("running"), rep(userH))) === null && envHeadWord("dead", cloudSt(okc("stopped"), rep(), false)) === "side.stopped");
  const agentH = { halt: { halted: true, source: "agent", at: "t1" } };
  ok("agent 自己按的急停:兩處同寫 env.st.agentPaused(同事件列「已暫停下單」),紅記號照舊、頂列不寫;對帳器仍是 env.st.autoPaused",
    cell("local", { alive: true, report: rep(agentH) }) === "real,false,bad,env.st.agentPaused" && envCell("cloud", cloudSt(okc("running"), rep(agentH))).top === null
    && [cloudSt(okc("running"), rep(agentH)), { alive: true, report: rep(agentH) }].every(same) && envHeadWord("halted", cloudSt(okc("running"), rep(agentH))) === "env.st.agentPaused"
    && envHeadWord("halted", cloudSt(okc("running"), rep(autoH))) === "env.st.autoPaused");
  const dAgentH = { halt: { halted: true, source: "desktop-agent", at: "t2" } };
  ok("電腦版 agent 在雲端主機按的急停(desktop-agent)同 agent:兩處 env.st.agentPaused,紅記號照舊、頂列不寫",
    cell("cloud", cloudSt(okc("running"), rep(dAgentH))) === "real,false,bad,env.st.agentPaused" && envCell("cloud", cloudSt(okc("running"), rep(dAgentH))).top === null
    && [cloudSt(okc("running"), rep(dAgentH)), { alive: true, report: rep(dAgentH) }].every(same) && envHeadWord("halted", cloudSt(okc("running"), rep(dAgentH))) === "env.st.agentPaused");
  ok("R2-1 寫法:trStateParts 的暫停與停機兩句都出自 envHeadWord 那兩個 key", /const hw = envHeadWord\(state, TR\.st\), w = ask \? t\("env\.st\.autoPaused"\) : done \|\| rk \|\| \(hw !== "env\.st\.autoPaused" && hw !== "env\.st\.agentPaused"\) \? t\("tr\.halted"\) : t\(hw\);\n[^\n]*\n\s*const sc = r\.__acct \? null : trScopeAcct\(r\), hs = trHeadSimple\(r, TR\.acctDone, sc\), why = hs \? "" : trHaltReasonText\(r, TR\.acctDone, \(\) => trHeadBtn\(state\)\.key\);\n(?:[^\n]*\n){4}\s*p = hs \? P\(w, null, trHeadLeft\(hs\.text, sc \? trAcctLens\(r, sc\.id\) : r\)\) : rd \? P\(w, null, [^\n]*\) : P\(w, w, why\);/.test(fn("trStateParts")) && /=== "stopped"\) return P\(t\("side\.stopped"\), t\("side\.stopped"\)\)/.test(fn("trStateParts")));
  ok("側欄頂不再寫「雲端 / 這台電腦」(Wei):DOM、CSS、程式、字串都沒有 envhead 與「主機運行中」", !/envhead/.test(html + code + fs.readFileSync(path.join(R, "trade.css"), "utf8")) && !/side\.cloud\.(running|headAria|stopped)/.test(code + fs.readFileSync(path.join(R, "strings.js"), "utf8")));
  const cellSrc = fn("envPaintCell");
  ok("A 格內不再放錢記號與狀態詞(只 append 圖示與一個記號);詞進 title 與 aria-label", (cellSrc.match(/b\.appendChild\(/g) || []).length === 2 && !/"mode |"w"|"w /.test(cellSrc) && /b\.title = \(rec \? tip \+ " · " \+ rec : tip\) \+/.test(cellSrc) && /setAttribute\("aria-label", tip\)/.test(cellSrc) && /aria-keyshortcuts/.test(cellSrc));
  /* 說明用原本的詞、頂列只寫四個詞之一,兩個都從 envCell 出(畫出來的節點、播報、上次對帳在 check_shell_topbar.js 逐態驗)。
     稽核 B1:雲端主機在跑、但連不上(alive false / transient)或回報過舊(stale)→ 說明與頂列都是「讀不到狀態」、不亮綠點,不因為上一份回報說在跑就講執行中;
     稽核 B3:上一份回報是「可能仍在下單」時危險詞不降級 */
  { const at = Date.now() - 60000, tw = (alive, c0, r0) => { const c = envCell("cloud", cloudSt(okc("running", { last_ok_at: at, ...c0 }), rep(r0), alive), false); return [c.run, c.word, c.top].join(); };
    const lost = [[false, { transient: true }], [false, {}], [true, { stale: true }]], un = { reconciler: { alive: false, stopped: { reason: "machine_restart", at: 42, gated: false } } };
    ok("B1 連不上／回報過舊:說明與頂列都是讀不到狀態、不亮綠點;連得上才是綠點", lost.every(([a, c]) => tw(a, c) === "false,tm.stUnknown,tm.stUnknown") && tw(true, {}) === "true,,");
    ok("B3 上一份是「可能仍在下單」:連不上、過舊都照講,不換成讀不到狀態", lost.every(([a, c]) => tw(a, c, un) === "false,tr.cloud.mayTrade,tr.cloud.mayTrade"));
    ok("S1 切換器的說明照 envCell 的詞,不拿頂列那四個詞", W(halted) === "tr.mode.real|env.st.autoPaused" && halted.top === null && !/\bc\.top\b/.test(cellSrc)); }
  const css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  ok("A 選中格不反白(不用 --control-fill)、格寬固定 36(chat-tabs §13.13.2)", !/\.envsw[^{]*\{[^}]*--control-fill/.test(css) && /\.envsw button \{[^}]*width: 36px/.test(css) && /\.envsw button\[aria-pressed="true"\] \{[^}]*--surface-segment-on/.test(css));
  { const appCss = fs.readFileSync(path.join(R, "app.css"), "utf8");
    ok("雲端沒主機:兩份 .strat-list 都藏起來時「設定」仍釘底(.ws-foot 自己 margin-top:auto,不靠清單的 flex:1 撐)", /\.ws-foot \{[^}]*margin-top: auto;/.test(appCss)
      && /\$\("strat-list"\)\.hidden = cloud; \$\("strat-list-cloud"\)\.hidden = !cloud \|\| gate;/.test(fn("envPaint"))); }
  ok("A 看得見的這一邊:錢記號在切換器右邊那一句的最前面", /<\/div>\s*<span class="tb-say" id="tr-tb-say"><span class="mode" id="tr-tb-mode"[^>]*><\/span><span class="tb-txt" id="tr-tb-txt"><\/span><\/span>/.test(html) && !/tb-sep/.test(html + code + css));

  // ── 稽核 N1:雲端讀不到新狀態時,文字不可以斷言「沒在跑」;綠點照樣不亮 ──
  const NOW = 1e12, MIN = 60000;
  const tr0 = okc("running", { transient: "OFFLINE", stale: true, last_ok_at: NOW - 40000 });
  ok("N1 連不上 + 上一份說在下單:文字用的狀態是 running(不是 dead → 不寫「對帳沒有在跑」、鈕字不變「啟動下單」)", envHeadState(cloudSt(tr0, rep(), false), NOW) === "running" && trExecState(cloudSt(tr0, rep(), false)) === "dead");
  ok("N1 同一份:切換器的綠點、側欄列尾仍然保守(不亮、不講)", envCell("cloud", cloudSt(tr0, rep(), false)).run === false && envStratWord("a", cloudSt(tr0, rep(), false)) === null);
  ok("N1 回報過舊(不是連不上)、主機仍運行:同樣用回報自己說的", envHeadState(cloudSt(okc("running", { stale: true, last_ok_at: NOW - 40000 }), rep(), false), NOW) === "running");
  ok("R2 睡眠醒來的空窗(alive 已被壓成 false,但 transient / stale 都還沒立):仍用回報自己說的,不寫「對帳沒有在跑」", envHeadState(cloudSt(okc("running", { last_ok_at: NOW - 4 * MIN }), rep(), false), NOW) === "running" && envCell("cloud", cloudSt(okc("running"), rep(), false)).run === false);
  ok("N1 上一份說已暫停 → halted", envHeadState(cloudSt(tr0, rep({ halt: { halted: true, source: "web" } }), false), NOW) === "halted");
  ok("N1 停機不變(舊快取不被扶正);讀得到時 = trExecState;這台電腦不受影響", envHeadState(cloudSt(okc("stopped", { stale: true }), rep(), false), NOW) === "dead" && envCloudKind(cloudSt(okc("stopped", { stale: true }), rep(), false)) === "stopped"
    && envHeadState(cloudSt(okc("running")), NOW) === "running" && envHeadState({ alive: false, report: rep() }, NOW) === "dead");
  // Wei:上一份回報說的話最多信 1 小時
  const aged = (ms) => cloudSt(okc("running", { transient: "OFFLINE", stale: true, last_ok_at: NOW - ms }), rep(), false);
  ok("信任上限:59 分鐘仍 running;61 分鐘退成 unknown(不說在下單、也不說停了);剛好 1 小時仍信", envHeadState(aged(59 * MIN), NOW) === "running" && envHeadState(aged(61 * MIN), NOW) === "unknown" && envHeadState(aged(ENV_TRUST_MS), NOW) === "running" && ENV_TRUST_MS === 3600000);
  ok("信任上限:last_ok_at 為 0 / 缺席 / 在未來(時鐘被調)= 沒有可以信的東西 → unknown;沒給 now 也不會被當成可信", envHeadState(aged(NOW), NOW) === "unknown" && envHeadState(cloudSt(okc("running", { stale: true }), rep(), false), NOW) === "unknown"
    && envHeadState(aged(-5 * MIN), NOW) === "unknown" && envHeadState(aged(59 * MIN)) === "unknown");
  ok("信任上限:過了之後綠點照樣不亮、停機與讀得到的情況不受影響", envCell("cloud", aged(61 * MIN)).run === false && envHeadState(cloudSt(okc("running")), NOW) === "running" && envHeadState(cloudSt(okc("stopped", { stale: true, last_ok_at: 1 }), rep(), false), NOW) === "dead");
  // 稽核 R3:連得上、但主機上的回報器停了——last_ok_at 每輪都是新的,要看回報本身多舊(用伺服器的兩個時間相減)
  const repAged = (h, extra = {}) => cloudSt(okc("running", { stale: true, last_ok_at: NOW - 1000, fetched_at: NOW - 1000, reported_at: (NOW - h * 3600e3) / 1000, server_time: NOW / 1000, ...extra }), rep(), false);
  ok("R3 回報 2 小時前 → unknown;30 分鐘前 → 照信;時鐘差不影響(這台電腦快 3 小時、伺服器的兩個時間照舊)", envHeadState(repAged(2), NOW) === "unknown" && envHeadState(repAged(0.5), NOW) === "running"
    && envHeadState(repAged(0.5, { last_ok_at: NOW + 3 * 3600e3 - 1000, fetched_at: NOW + 3 * 3600e3 - 1000 }), NOW + 3 * 3600e3) === "running");
  ok("R3 拿到之後又擱了很久也算進去(50 分鐘前的回報 + 擱了 20 分鐘);沒有 server_time 就只看連線那一條", envHeadState(repAged(50 / 60, { last_ok_at: NOW - 20 * MIN, fetched_at: NOW - 20 * MIN, server_time: (NOW - 20 * MIN) / 1000, reported_at: (NOW - 70 * MIN) / 1000 }), NOW) === "unknown"
    && envHeadState(repAged(2, { server_time: null }), NOW) === "running");
  ok("雲端不知道現況:標題用中性那句,主鈕照放(〔暫停下單〕,check_shell_topbar.js 逐格跑)", /state === "loading" \|\| \(ro && state === "unknown" && trExecState\(\{ \.\.\.TR\.st, alive: true \}\) === "noaccount"\)\)\) \{ if \(b\) \{ if \(document\.activeElement === b\) \$\("tr-h"\)\.focus\(\); b\.remove\(\); \} trPaintGoStop\(false\); trPaintNoAmt\(pend\); return; \}/.test((fn("trPaintHeadText") + fn("trPaintHead"))) && /state === "unknown"\) return P\(null, null, t\("tr\.cloud\.unknown"\)\)/.test(fn("trStateParts")));
  // ── 稽核 N2:紅字看「多久沒成功」,不是畫面讀了幾次 ──
  const T = 1e12, snap = { transient: "OFFLINE", last_ok_at: T };
  ok("N2 同一份 snapshot 讀三次(一次網路抖動)不出紅字;超過三個週期才出;讀得到就收", [0, 16000, 32000].every((d) => envUnreachAlert(snap, T + d) === false) && envUnreachAlert(snap, T + ENV_UNREACH_MS + 1) === true
    && envUnreachAlert({ last_ok_at: T }, T + 1e9) === false && envUnreachAlert(null, T) === false && envUnreachAlert({ transient: "OFFLINE", last_ok_at: 0 }, T) === false);

  // ── 稽核 N8:兩袋不串(原文列舉;這些東西不起 DOM 測不到行為,只守住寫法)──
  const kd = code.slice(code.indexOf('document.addEventListener("keydown"', code.indexOf("function envWire(")), code.indexOf("onCloudState", code.indexOf("function envWire(")));
  // 切視角的入口列舉:切換器的 click、⌘⇧1/⌘⇧2、app 選單的 IPC——全部走 envSwitchGuarded;守門規則只有 envCanSwitch 一份
  const wire = fn("envWire"), direct = (code.match(/[^\w]envSwitch\(/g) || []).length;
  ok("N8 守門只有一份:確認框 / 連接交易所的框 / 圖片放大開著、還沒進工作頁都不切;組字中不生效", ["view-ws", "del-scrim", "cx-scrim", "lb-scrim"].every((id) => fn("envCanSwitch").includes(id)) && /!envCanSwitch\(\)\) return false;/.test(fn("envSwitchGuarded")) && /isComposing/.test(kd));
  ok("三個入口都走 envSwitchGuarded(click / keydown / onEnvSwitch),envWire 裡沒有人直接叫 envSwitch", (wire.match(/envSwitchGuarded\(/g) || []).length === 3 && !/[^\w]envSwitch\(/.test(wire) && /onEnvSwitch\(\(env\) => \{ envSwitchGuarded\(env\); \}\)/.test(wire));
  // 「沒有別的後門」要掃整個 renderer(以前只看 trade.js + app.js,handoff.js 從來不在視野裡:稽核 F1)。
  // 今天的三處:trade.js 的宣告與守門、handoff.js「回這台電腦」那顆鈕(它前面有同一支 envCanSwitch)
  { const all = fs.readdirSync(R).filter((f) => f.endsWith(".js")).map((f) => [f, noComments(fs.readFileSync(path.join(R, f), "utf8"))]);
    const hits = all.flatMap(([f, s]) => (s.match(/[^\w]envSwitch\(/g) || []).map(() => f));
    ok("直接叫 envSwitch 的全 renderer 只有三處:宣告本身、守門那一支、handoff.js 的「回這台電腦」(新檔直呼會紅):" + hits.join(),
      hits.length === 3 && direct === 2 && hits.filter((f) => f === "handoff.js").length === 1 && !/[^\w]envSwitch\(/.test(app)); }
  // 連接交易所的框只連這台電腦:狀態固定用本機那一袋;雲端視角開不起來(硬擋,不只靠那顆鈕的 aria-disabled)
  // S5:連接框兩個視角共用,狀態袋跟著開框當下的視角走(cxBag),不再寫死這台電腦那一袋
  ok("S5 連接交易所的框吃開框當下那一袋;雲端只在主機 running 時開得起來", /const L = cxBag\(\)/.test(fn("cxModalOpen")) && /const L = cxBag\(\)/.test(fn("cxModalPaint"))
    && /if \(env === "cloud" && envCloudKind\(TR_BAGS\.cloud\.st\) !== "running"\) return;/.test(fn("cxModalOpen")) && /CXF\.env = env;/.test(fn("cxModalOpen")));
  ok("S5 雲端連接走主行程的 cloudConnect,不叫本機的 binanceConnect / binanceIp", /window\.blave\.cloudConnect\(/.test(fn("cxConnectCloud")) && !/binanceConnect|binanceIp|binanceRecheck/.test(fn("cxConnectCloud"))
    && /if \(CXF\.env === "cloud"\) return;/.test(fn("cxIpLookup")));
  ok("S5 雲端的「重新測試」「解除綁定」按得動,走雲端指令、失敗文案帶 S.env", !/is-ro/.test(fn("trPaintSet")) && /rt\.addEventListener\("click", cxRetest\)/.test(fn("trPaintSet"))
    && /cloud \? await trSend\(S, "retest_accounts", \{\}\)/.test(fn("cxRetest")) && /trErrText\(S, multi && id, res, "unbind"\)/.test(fn("trUbKeep")) && /cloud \? await trSend\(S, "close_then_unbind", args, null, undefined, own\)/.test(fn("trUbClose")) && /t\(cloud \? "tr\.ub\.x0Cloud" : "tr\.ub\.x0"\)/.test(fn("trUnbind")));
  { const ob = fn("trPaintOnboard"), S = fs.readFileSync(path.join(R, "strings.js"), "utf8");
    ok("S5 雲端 noaccount:主鈕換回「連接交易所」(同一顆 #tr-connect);送出之後換成「已存到、等回報」那一態、沒有鈕",
      !/plan\.openWs/.test(ob) && /b\.id = "tr-connect"/.test(ob) && /const saved = TR\.env === "cloud" \? TR\.cxSaved : null, savedStale = trCxSavedStale\(saved, Date\.now\(\)\);/.test(ob) && /tr\.cloud\.cxSavedBn/.test(ob));
    // 批次 ② §6 / §8.4:那一句只講「還沒接交易所」+「這台電腦連的不會帶過來」,出口是下面那顆「前往工作頁」;不再寫「只能看」(啟動 / 暫停按得動了)
    // 這台電腦的 B0 改走霧(設計簡化複看 §1),pf-onboard 只剩雲端用:不再有 tr.onboard 那一支
    ok("雲端 noaccount:說明換成雲端專屬那兩句(這台電腦走霧);不再講「只能看」",
      /ob\.appendChild\(trEl\("p", "", t\("tr\.onboard\.cloud"\) \+ \(LANG === "zh" \? "" : " "\) \+ t\("tr\.cloud\.onboardExtra"\)\)\);/.test(ob) && /if \(!saved\) \{/.test(ob)
      && /"tr\.onboard\.cloud": "下單金額是從交易所的淨值算出來的，這台雲端主機還沒接交易所。"/.test(S) && /"tr\.onboard\.cloud": "Order sizes are derived from your exchange equity, and this cloud machine has no exchange connected yet\."/.test(S)
      && /"tr\.cloud\.onboardExtra": "[^"]*不會帶過來/.test(S) && /"tr\.cloud\.onboardExtra": "[^"]*doesn’t carry over/.test(S) && !/"tr\.onboard\.cloud": "[^"]*(只能看|can only view)/.test(S));
    ok("這台電腦 noaccount 不變:填色的「選擇下單帳戶」(cx.title,同連接框標題)直接開連接框;B0 也一樣(不再有解除暫停,設計簡化複看 §1)", /else \{\s*const b = trEl\("button", "btn-fill", t\("cx\.title"\)\); b\.type = "button"; b\.id = "tr-connect"; b\.addEventListener\("click", \(\) => cxModalOpen\(b\)\); ob\.appendChild\(b\); \}/.test(ob));
    // 批次 ②:整頁級的「只能看」退場(啟動 / 暫停按得動之後那一句就是假話);#tr-ro-note 這個槽留著給停機態的 .verdict 用
    ok("整頁級的唯讀說明不再畫;tr.ro.note / tr.ro.noteEmpty 都沒有人叫",
      /trPaintRoNote\(null\);/.test(src) && !/"tr\.ro\.note"|tr\.ro\.noteEmpty/.test(src)); }
  ok("設定 › 連線分類清乾淨:DOM、程式、字串都沒有", !/set-conn(?!ect)|data-set-cat="conn"/.test(html) && !/cxPaint\(|cxOpen\(|set-conn(?!ect)|"conn"/.test(code + app) && !/"(set\.cat\.conn|cx\.unbindHint|cx\.unbindLink|cx\.acct\.title)"/.test(fs.readFileSync(path.join(R, "strings.js"), "utf8")));
  // 0.1.52 案一:存放說明從「金鑰存在哪?」展開列改成提示泡(觸發點=「金鑰只存在這台電腦。」)——仍然只在選了一家交易所時出現,誠實揭露那句原文要在
  ok("金鑰存放說明(cx.lead)在金鑰欄下那句的提示泡裡,只在選了一家交易所時出現;展開列拿掉", (() => { const i = src.indexOf("  else if (picked) {\n    const ks = cxKeySteps("), j = src.indexOf("  const slot = trEl(", i), body = src.slice(i, j);
    return i > 0 && j > i && /tip = trEl\("span", "tip", t\(cloud \? "cx\.leadCloud" : "cx\.lead"\)\)/.test(body) && /tip\.setAttribute\("role", "tooltip"\); tg\.setAttribute\("aria-describedby", tip\.id\);/.test(body)
      && (src.match(/"cx\.lead"/g) || []).length === 1 && !/cx\.store\.q|storeOpen/.test(src); })());
  { const S = fs.readFileSync(path.join(R, "strings.js"), "utf8");
    ok("誠實揭露原文保留(zh / en):agent 和策略程式讀得到金鑰;沒有「永遠不經過 agent」這類說法", /"cx\.lead": "[^"]*agent 和你的策略程式讀得到/.test(S) && /"cx\.lead": "[^"]*The agent and your strategy code can read them/.test(S) && !/不經過 agent|不會經過 agent|never (reach|pass through|go through) the agent/i.test(S));
    ok("規格刪掉的 key 兩語都刪了;錯誤句保留「通常是」不寫成斷言", !/"cx\.(whitelist|ip\.local|ip\.localNoIp|ip\.copy)"/.test(S) && /"cx\.chk\.trading": "[^"]*通常是/.test(S) && /"cx\.chk\.trading": "[^"]*Usually/.test(S));
    ok("複製元件:icon 鈕有可及名稱、成功才換勾並在 status 槽講「已複製」2 秒;「IP 換了」句子不再夾 {ip}", /b\.setAttribute\("aria-label", t\("cx\.ip\.copyThis"\)\)/.test(src) && /said\.setAttribute\("role", "status"\)/.test(src)
      && /await navigator\.clipboard\.writeText\(ip\); \} catch \(_\) \{ return; \}\s*b\.classList\.add\("is-done"\); said\.textContent = t\("cx\.ip\.copied"\);\s*setTimeout\([^\n]*2000\)/.test(src) && !/"cx\.re\.ipChanged": "[^"]*\{ip\}/.test(S) && /t\("cx\.re\.ipChanged"\)\s*:/.test(src)); }
  const afterAwait = ["trPoll", "trOpen", "trRun", "trSend", "trCfOpen", "trUbKeep", "trUbClose", "trLoadCurve", "cxConnectPaper", "cxRetest"].map((n) => { const b = fn(n), i = b.indexOf("await "); return [n, i < 0 ? "" : b.slice(i).replace(/TR === S|TR_BAGS|TR_[A-Z_]+/g, "")]; });
  const leaks = afterAwait.filter((x) => /\bTR\b/.test(x[1])).map((x) => x[0]);
  ok("N8 跨 await 的流程在第一個 await 之後不碰裸的 TR(只准 TR === S 與 TR_BAGS):" + (leaks.join() || "無"), afterAwait.every((x) => x[1].length > 0) && leaks.length === 0);
  ok("N3/N4/N7 寫法:設定開著不搬焦點、切視角前放掉輸入框焦點、排下一輪在 finally", /if \(!\$\("set-scrim"\)\.hidden\) \{[^}]*\}\s*else if \(via === "link"\)/.test(fn("envSwitch")) && /\.blur\(\)/.test(fn("envSwitch")) && /finally \{[\s\S]*TRP\.timer = setTimeout\(trPoll/.test(fn("trPoll")));
  ok("N5 雲端清單每次拿到狀態就跟著換(不管看哪一邊)", /C\.st = await C\.api\.tradeStatus\(\);[\s\S]{0,300}await trLoadStrategies\(C\)/.test(fn("trPoll")));

  // ── 雲端視角的開通頁(規格 §3 對照表)──
  const OV = (k, tok, pv) => envOpenView(k, tok, pv);
  ok("開通頁:未登入 / 舊登入要重登 / 沒綁卡(兩種)/ 可以啟動(三種)", OV("signedOut", false, "out") === "out" && OV("signedOut", true, "plan") === "relogin" && OV("none", true, "offer") === "card" && OV("none", true, "noTrial") === "card"
    && ["trial", "plan", "included"].every((pv) => OV("none", true, pv) === "start"));
  ok("開通頁:任一邊說啟動中就是啟動中(剛按下啟動、cloud.js 還說沒主機);沒登入的人不會被帳號那邊的殘值帶成啟動中", OV("starting", true, "plan") === "starting" && OV("none", true, "starting") === "starting" && OV("none", false, "starting") === "out");
  ok("開通頁:讀不到 / 還沒問到不畫開通內容;帳號狀態還沒到或兩邊對不上 = unknown(給重查,不給啟動)", OV("unreach", true, "plan") === "unreach" && OV("loading", false, "out") === "loading" && ["unknown", "out", "running", "stopped"].every((pv) => OV("none", true, pv) === "unknown"));
  const ep = fn("envPaintEmpty");
  ok("開通頁重用已上線的流程:登入 planLogin、重登 planRelogin、啟動 planAsk(花錢的確認框);這裡不直接碰 planStart / startOAuth / confirmBox", /planLogin/.test(ep) && /planRelogin/.test(ep) && /t\("plan\.start"\), planAsk,/.test(ep) && !/planStart|startOAuth|confirmBox\(|planGo/.test(ep + fn("envPlanChanged")));
  ok("價格不寫死:右上只放日期標籤(不擺價格,v3 的價在付款框);拿不到月價啟動鈕 disabled", /const c = envOpenCard\(view, pv, v, planMo\(\), err\)/.test(ep) && /if \(c\.tag\) right\.appendChild/.test(ep) && /main\.disabled = !planPriceOk\(v\);/.test(ep) && !/[0-9]{2,}\s*(TWD|USD)/.test(ep + fn("envOpenCard")));
  ok("查帳號 / 公開價目有間隔(查不到時不空轉)", /Date\.now\(\) - \(ENV\.askedAt \|\| 0\) > 30000/.test(ep));
  ok("側欄每一態都不寫字,含「準備好了」(Wei 09-23 刪 emptyGate;spec empty-no-sentences §4 第 10 條);舊空態兩個 key 照舊不在",
    !/side-gate/.test(html + code)
    && !/emptyGate|emptyReady/.test(fs.readFileSync(path.join(R, "strings.js"), "utf8") + code + html)
    && !/"env\.empty\.(p1|plan)"/.test(fs.readFileSync(path.join(R, "strings.js"), "utf8") + code));

  // ── 最低版本閘 / 交給主行程的字 ──
  ok("UPDATE_REQUIRED:確定沒執行(不留過場)、講更新那一句,不叫人重按;頁首不出解除暫停,沒有 minv.release 那句", trErrorKind("UPDATE_REQUIRED") === "undelivered" && /if \(e === "UPDATE_REQUIRED"\) return t\("minv\.trade"\);/.test(fn("trSendError")) && !/minv\.release/.test(fn("trSendError")));
  ok("聊天被擋:不再誤畫成「上一輪還在跑」", /if \(r\.blocked === "UPDATE_REQUIRED"\) \{[\s\S]{0,400}t\("minv\.chat"\)[\s\S]{0,300}unlock\(\); return false;\s*\}\s*unsend\(\); addMsg\("sys", t\("turn\.busy"\)\)/.test(app));
  const labels = fn("trPushLabels");
  const trSrcAll = fs.readFileSync(path.join(R, "trade.js"), "utf8");   // app 選單的字改成整份 TR_MENU_KEYS 交(spec-desktop-005 §1)
  ok("tradeLabels 多交的 15 個 key 都在(換語言時 applyStatic 會重叫 trPushLabels)", ["lang: LANG", "stLocal", "stCloud", "stOn", "stPaused", "stUnknown", "moneyPaper", "moneyReal", "pauseLocal", "quitCloudNote", "notifPrefixLocal", "notifPrefixCloud"].every((k) => labels.includes(k))
    && /\.\.\.Object\.fromEntries\(TR_MENU_KEYS\.map/.test(labels) && ["local", "cloud", "site", "view"].every((k) => new RegExp('"menu\\.' + k + '"').test(/const TR_MENU_KEYS = \[[\s\S]*?\];/.exec(trSrcAll)[0])) && /trPushLabels\(\)/.test(fn.call(null, "trInit") + app));

  // ── 側欄列尾 ──
  ok("列尾狀態字:有投入金額的才講,只講出事的(已停);正常下單不寫字(呼吸點就好);主機沒在下單就不講", envStratWord("a", cloudSt(okc("running"))) === null && envStratWord("b", cloudSt(okc("running"))) === null && envStratWord("zz", cloudSt(okc("running"))) === null
    && envStratWord("a", cloudSt(okc("running"), rep({ halt: { halted: true } }))) === "side.cloud.st.halted" && envStratWord("a", cloudSt(okc("stopped"), rep(), false)) === null && envStratWord("a", null) === null);

  /* ── A′:同一個 agent,操作對象隨視角走(spec-desktop-local-and-cloud §6;inventory-desktop-agent-on-cloud §4)──
     輸入框上方的「操作對象」列與你每則話下的 .wtag 已依 Wei 實機意見拿掉;留下 ③ 切視角的 .sysline 與 ④ 動作列每列的 .wtag(事實)。 */
  ok("① 輸入框上方「操作對象」那列整列拿掉(DOM / 程式 / 樣式 / 只給它的 key);雲端視角 placeholder 仍換成 chat.ph.cloud",
    !/chat-tgt|envTgtKey/.test(html + code + fs.readFileSync(path.join(R, "trade.css"), "utf8"))
    && !/chat\.tgt\.(label|cloudNone|cloudSignedOut|cloudStarting|cloudStopped|cut1)\b/.test(html + code + app + fs.readFileSync(path.join(R, "strings.js"), "utf8"))
    && /const phKey = !cloud \? \(typeof frChangeShown === "function" && frChangeShown\(\) \? "fr\.ph" : "ws\.placeholder"\) : !inGate \|\| kind === "loading" \? "chat\.ph\.cloud" :/.test(fn("envPaint"))
    && /\$\("ta"\)\.dataset\.i18nPh = phKey; \$\("ta"\)\.placeholder = t\(phKey\);/.test(fn("envPaint")));
  { const appFn = (name) => { const i = app.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 app.js 的 " + name); let d = 0, j = app.indexOf("{", i); for (let k = j; k < app.length; k++) { if (app[k] === "{") d++; else if (app[k] === "}" && --d === 0) return app.slice(i, k + 1); } throw new Error("no " + name); };
    eval(appFn("stepWhere"));
    // ④ 事實只認結構化訊號:runtime 帶的 where 優先;沒帶就只看工具名稱是不是 `blave` MCP 的;Bash 經 ssh 由 runtime 判(summary 優先回路徑 token,這裡比對會標錯邊)
    ok("④ stepWhere:where 優先;mcp__blave__* = 雲端;其餘(含 Bash 的 ssh 受詞、summary 裡的字)一律這台電腦、不比對 summary",
      stepWhere({ tool: "Bash", where: "cloud" }) === "cloud" && stepWhere({ tool: "mcp__blave__get_ssh_access", where: "local" }) === "local"
      && stepWhere({ tool: "mcp__blave__get_ssh_access" }) === "cloud" && stepWhere({ tool: "mcp__blave__list_strategies", summary: "" }) === "cloud"
      && stepWhere({ tool: "Bash", summary: "ssh blaveagent@1.2.3.4" }) === "local" && stepWhere({ tool: "Bash", summary: "lib/runner.py" }) === "local"
      && stepWhere({ tool: "Read", summary: "雲端主機 cloud" }) === "local" && stepWhere({ tool: "mcp__other__x" }) === "local" && stepWhere({ where: "x" }) === "local" && stepWhere(null) === "local" && !/summary/.test(appFn("stepWhere").replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "")));
    ok("④ 動作列(子列:當下動作、出錯的最後幾步;即時與重開畫回共用 subRow)在動詞前插 .wtag;你的那則下面不再掛 .wtag(.to 整個拿掉);.wtag 走 data-i18n",
      /li\.append\(whereTag\(stepWhere\(c\)\), v\);/.test(appFn("subRow")) && (app.match(/whereTag\(/g) || []).length === 2
      && /sides\.add\(stepWhere\(\{ tool: st\.tool \}\)\);/.test(appFn("receiptFold"))   // 重開 app 畫回的收據(receiptFold)照樣算這一輪做在哪幾邊
      && !/className = "to"|\.msg\.you \.to\b/.test(app + fs.readFileSync(path.join(R, "app.css"), "utf8"))
      && /s\.dataset\.i18n = env === "cloud" \? "chat\.tgt\.cloud" : "env\.local"; s\.textContent = t\(s\.dataset\.i18n\);/.test(appFn("whereTag")));
    // 雲端來的字串會進這幾支(報告頁首、雲端清單點一支、分頁、.wtag):函式體內一律 textContent。app.js 別處有合法的 innerHTML,所以逐支切出來查
    ["rpPaintHead", "rpCloudSelect", "rpRepaint", "rpShowTab", "whereTag", "stepWhere"].forEach((n) => ok(`${n} 函式體內沒有 innerHTML / insertAdjacentHTML / outerHTML`, !/innerHTML|insertAdjacentHTML|outerHTML/.test(appFn(n))));
    // Wei 09-23:點下去就換頁;讀不到在那一頁原地講(讀不到 +〔重新查看〕,rpBodyPaint),不再跳回自動下單頁的紅字槽。行為測試在 check_shell_strat_delete.js
    ok("rpCloudSelect 讀不到:講報告那句(tr.cloud.reportUnreach,不是下單狀態的 tr.cloud.unreach),在報告頁原地講;讀屏由 #rp-wait 的 role=status 唸一次(不另外 srSay);上一版留在紅字槽的那句先收掉",
      !/srSay\(t\("tr\.cloud\.reportUnreach"\)\)/.test(appFn("rpCloudSelect")) && /id="rp-wait" role="status"/.test(fs.readFileSync(path.join(R, "index.html"), "utf8")) && /t\("tr\.cloud\.reportUnreach"\)/.test(appFn("rpBodyPaint")) && !/tr\.cloud\.unreach/.test(appFn("rpCloudSelect") + appFn("rpBodyPaint"))
      && /if \(C\.alertSrc === "report"\) trAlert\("", null, C\);/.test(appFn("rpCloudSelect")));
    // ③ 系統行:只在對話有內容時插;切到哪一邊都插當前方向那條;連續切(上一條仍是最後一則)只留最新一條。真的把 chatSwitched 跑起來
    { const kids = [], box = { get children() { return kids; }, appendChild(el) { kids.push(el); el.parentNode = box; }, get lastElementChild() { return kids[kids.length - 1]; } };
      const msgK = (v) => ({ msg: v, classList: { contains: (c) => c === "msg" }, get nextElementSibling() { return kids[kids.indexOf(this) + 1] || null; } });
      const doc = { createElement: () => ({ dataset: {}, classList: { contains: () => false }, get nextElementSibling() { return kids[kids.indexOf(this) + 1] || null; }, remove() { const i = kids.indexOf(this); if (i >= 0) kids.splice(i, 1); this.parentNode = null; } }) };
      const ctx = { $: () => box, chatEl: () => box, document: doc, t: (k) => k, busyPin: () => {}, scrollChat: () => {}, swLine: null, swHeld: null, running: false, envCloudGated: () => false };
      const held = (s) => s.replace(/swLine/g, "ctx.swLine").replace(/swHeld/g, "ctx.swHeld").replace(/\brunning\b/g, "ctx.running");
      const [run, flush] = new Function("ctx", "with (ctx) { " + held(appFn("chatSwitched")) + held(appFn("chatSwitchFlush")) + " return [chatSwitched, chatSwitchFlush]; }")(ctx);
      const sys = () => kids.filter((k) => k.className === "sysline").map((k) => k.dataset.i18n);
      run("local", "cloud"); ok("③ 對話沒有內容:不插", kids.length === 0);
      kids.push(msgK(1)); run("local", "cloud"); ok("③ 有內容:切到雲端插一條 chat.sw.cloud", kids.length === 2 && kids[1].dataset.i18n === "chat.sw.cloud" && kids[1].className === "sysline");
      run("cloud", "local"); ok("③ 切回這台電腦、中間沒有新訊息:上一條換成 chat.sw.local(一定插,只留一條)", kids.length === 2 && kids[0].msg === 1 && kids[1].dataset.i18n === "chat.sw.local" && kids[1].className === "sysline");
      run("local", "cloud"); run("cloud", "local"); ok("③ 連續切多次只留最新方向那一條", kids.length === 2 && kids[1].dataset.i18n === "chat.sw.local");
      kids.push(msgK(2)); run("local", "cloud"); ok("③ 中間有新訊息:舊的留著、新的一條 chat.sw.cloud", kids.length === 4 && kids[1].dataset.i18n === "chat.sw.local" && kids[2].msg === 2 && kids[3].dataset.i18n === "chat.sw.cloud");
      run("cloud", "cloud"); ok("③ 同一邊(沒換)不動", kids.length === 4 && sys().join() === "chat.sw.local,chat.sw.cloud");
      // e2e #23:回合進行中切視角,那一行不能插在同一輪的瀏覽卡與回覆中間——先記著,回合結束(回覆與卡都掛好)才插
      kids.push(msgK("you"), msgK("瀏覽卡")); ctx.running = true; run("cloud", "local");
      ok("③ 回合進行中切視角:當場不插(同一輪不被切開)", kids.length === 6 && kids[5].msg === "瀏覽卡" && !!ctx.swHeld);
      kids.push(msgK("回覆")); ctx.running = false; flush();
      ok("③ 回合結束才插,排在這一輪的回覆之後", kids.length === 8 && kids[6].msg === "回覆" && kids[7].dataset.i18n === "chat.sw.local" && ctx.swHeld === null, JSON.stringify(sys()));
      kids.push(msgK("you2")); ctx.running = true; run("local", "cloud"); run("cloud", "local"); kids.push(msgK("回覆2")); ctx.running = false; flush();
      ok("③ 回合中切出去又切回來 = 沒換:回合結束不插任何一條(e2e 那次插了兩條)", kids.length === 10 && kids[9].msg === "回覆2" && ctx.swHeld === null, JSON.stringify(sys()));
      ctx.running = true; run("local", "cloud"); ctx.running = false; run("cloud", "local");
      ok("③ 記著的那一筆沒等到回合結束(起不來的回合)、人又切回去:併成一次、不留到下一輪才冒出來", kids.length === 10 && ctx.swHeld === null);
      flush(); ok("③ 沒有記著的東西時 flush 不動", kids.length === 10); }
    ok("③ envSwitch 記下切之前那一邊、切完叫 chatSwitched;換對話時 swLine 歸零", /const prev = ENV\.cur;/.test(fn("envSwitch")) && /chatSwitched\(prev, env\);/.test(fn("envSwitch")) && /liveBubble = null; busy = null; swLine = null; swHeld = null;/.test(app)
      && /if \(rt\) resTurnEnd\(rt, cloudTurn\);[^\n]*\n\s*chatSwitchFlush\(\);[^\n]*\n\s*return \{ faulted, stopped \};\n\}/.test(app));
    // 雲端中欄畫雲端那支的報告:#rp 共用、資料分兩袋;雲端列是鈕;「送上雲端」在雲端不畫;送出當下 viewing 指的是雲端那一份
    ok("雲端報告:envShowMain 雲端分支依 RPC 掀 #rp、收 #tr(沒主機可看時全收);雲端那一袋沒開(open false)出歡迎頁 #main-empty(0.1.30);這台電腦那一半一個字沒變",
      /const gate = !\$\("cv-empty"\)\.hidden, rp = !gate && typeof RPC !== "undefined" && !!\(RPC\.name && RPC\.data\);/.test(fn("envShowMain")) && /\$\("rp"\)\.hidden = !rp; \$\("main-empty"\)\.hidden = gate \|\| rp \|\| open; \$\("tr"\)\.hidden = gate \|\| rp \|\| !open \|\| po; \$\("po"\)\.hidden = gate \|\| rp \|\| !open \|\| !po;/.test(fn("envShowMain"))
      && /const L = TR_BAGS\.local, rp = !L\.open && !!\(RP\.name && RP\.data\);/.test(fn("envShowMain")) && !/envShowLocalMain/.test(code + app));
    ok("雲端報告:側欄雲端列是 button.strat-row(點了 rpCloudSelect;再點選中那支經 sideReclick 收掉,見 check_shell_side_reclick)、選中的帶 aria-current;is-static 退場;#tr-nav 在雲端收掉雲端那支",
      /const wrap = trEl\("div", "strat-wrap cs-row"\), row = trEl\("button", "strat-row"\); row\.type = "button"; row\.dataset\.name = x\.name;/.test(fn("envPaintSide")) && /if \(x\.name === sel\) row\.setAttribute\("aria-current", "true"\);/.test(fn("envPaintSide"))
      && /if \(x\.name === RPC\.name\) sideReclick\(\(\) => rpCloudSelect\(null\)\); else \{ brYield\(\); rpCloudSelect\(x\.name\); \}/.test(fn("envPaintSide")) && !/is-static/.test(code + html + css + fs.readFileSync(path.join(R, "app.css"), "utf8"))
      && /else if \(typeof rpCloudSelect === "function"\) await rpCloudSelect\(null\);/.test(fn("trOpen")) && /rpCloudPrune\(C\.list\)/.test(fn("trPoll")));
    ok("雲端報告:rpCloudSelect 讀的是雲端那袋的 api、讀不到就在原地講(有快取就留著那份)、不退回去讀這台電腦的;rpShowTab / rpRepaint 畫現在這一邊那一袋;本機每輪的 stratRefresh 不拿 RP 蓋雲端報告的頁首",
      /const C = TR_BAGS\.cloud;/.test(appFn("rpCloudSelect")) && /const d = await C\.api\.loadStrategy\(name\);/.test(appFn("rpCloudSelect")) && /if \(!d\) \{\s*if \(cached\) return;/.test(appFn("rpCloudSelect")) && !/window\.blave\.loadStrategy/.test(appFn("rpCloudSelect"))
      && /const B = rpBag\(\);\s*B\.tab = tab;/.test(appFn("rpShowTab")) && /if \(rpBag\(\) === RP && !\$\("rp"\)\.hidden\) \{ rpPaintHead\(RP\);/.test(appFn("stratSelect")) && /rpRepaint\(\);/.test(fn("envSwitch")));
    const ho = fs.readFileSync(path.join(R, "handoff.js"), "utf8");
    ok("報告頁首右側:這台電腦那支 = 送上雲端(up),雲端那支 = 拉回這台電腦(down);同一顆 #rp-ho,依視角選袋(hoPaint 自己守)",
      /const B = cloud \? RPC : RP, dir = cloud \? "down" : "up";/.test(ho) && /hoPaint\(\);/.test(appFn("rpPaintHead")) && !/hoPaintUp/.test(ho + appFn("rpPaintHead"))); }

  { // audit-trading-ux 1-6:C(可能仍在下單)與 B(重開停著)時,人在這台電腦也看得到雲端的錢
    const stp = (o) => ({ reconciler: { alive: false, stopped: { reason: "machine_restart", at: 42, ...o } } });
    const cC = envCell("cloud", cloudSt(okc("running"), rep(stp({ gated: false })))), cB = envCell("cloud", cloudSt(okc("running"), rep(stp({ gated: true }))));
    const cCH = envCell("cloud", cloudSt(okc("running"), rep({ ...stp({ gated: false }), halt: { halted: true, source: "web", at: 9 } })));
    ok("1-6 切換器:C = 紅短劃 + 可能仍在下單(頂列照寫);B = 紅短劃 + 已暫停(頂列不寫);自己又按了暫停就不是紅短劃;都不亮綠點",
      cC.dot === "bad" && cC.word === "tr.cloud.mayTrade" && cC.top === "tr.cloud.mayTrade" && !cC.run
      && cB.dot === "bad" && cB.word === "tr.halted" && cB.top === null && !cB.run
      && cCH.dot === null && cCH.word === "tr.halted" && cCH.word !== "tr.cloud.mayTrade");
    ok("1-6 側欄列尾:有金額的列在 C 講「可能仍在下單」,B 講已暫停;沒金額不講",
      envStratWord("a", cloudSt(okc("running"), rep(stp({ gated: false })))) === "tr.cloud.mayTrade" && envStratWord("a", cloudSt(okc("running"), rep(stp({})))) === "side.cloud.st.halted"
      && envStratWord("b", cloudSt(okc("running"), rep(stp({ gated: false })))) === null); }

  { // 側欄策略列的呼吸點(Wei 09-22;照網頁 workspace.html stratRunState)
    const N = 1.8e12, S0 = N / 1000;
    const rp = (o = {}) => ({ alive: true, report: { venues: V, config: { amounts: { a: 100, z: 0 } }, scheduled: ["a", "z"], states: { a: { updated_at: S0 - 60 }, z: { updated_at: S0 - 60 } }, halt: {}, reconciler: { alive: true }, ...o } });
    // 0.1.24(Wei 10-14,web 9c1d768c):亮 = 在組合裡且主機有排程(金額 0 也算,Wei 10-14 晚改);不看訊號多久前更新、不看有沒有綁交易所;signals_frozen 時整個配置不亮
    // Wei 10-14 改規則:在策略組合裡就亮——amounts 有這個 key(金額 0 也算)而且主機有排程;runtime 本來就排程金額 0 的成員(_deployed_names)
    ok("呼吸點:在組合裡(amounts 有 key,金額 0 也算)而且在排程上就亮;不在 amounts 裡、amounts 壞掉都不亮", envRunDot("a", rp(), N) === true && envRunDot("z", rp(), N) === true && envRunDot("q", rp(), N) === false
      && envRunDot("a", rp({ config: { amounts: "x" } }), N) === false && envRunDot("z", rp({ scheduled: ["a"] }), N) === false);
    ok("呼吸點:金額 0 的成員在 signals_frozen 時也不亮", envRunDot("z", rp({ signals_frozen: { since: 1, pending: [] } }), N) === false);
    const J = (p, r) => ({ picked: p || {}, removed: r || {} });
    ok("呼吸點 5 分鐘樂觀窗(同網頁 pfJustPicked / pfJustRemoved):剛存進先亮、剛移出先熄;過了 5 分鐘交回真實判定",
      envRunDot("q", rp(), N, J({ q: N - 299999 })) === true && envRunDot("q", rp(), N, J({ q: N - 300000 })) === false
      && envRunDot("a", rp(), N, J(null, { a: N - 1000 })) === false && envRunDot("a", rp(), N, J(null, { a: N - 300000 })) === true && envRunDot("a", rp(), N, J()) === true);
    const jm = envJustMark(J(null, { b: 1 }), { a: 100, c: 50 }, { a: 100, b: 20 }, 7);
    ok("存金額後記樂觀窗:新進的 = picked(並撤銷它的 removed),移出的 = removed(並撤銷 picked),原本就在的不動", jm.picked.b === 7 && !("b" in jm.removed) && jm.removed.c === 7 && !("a" in jm.picked) && !("a" in jm.removed));
    ok("呼吸點前提:這台電腦常駐程式活著 / 雲端主機 running;不然整份不亮(樂觀窗也不算)", envDotsUp("local", { alive: true }) === true && envDotsUp("local", { alive: false }) === false && envDotsUp("local", null) === false
      && envDotsUp("cloud", cloudSt(okc("running"))) === true && ["stopped", "starting", "none"].every((k) => envDotsUp("cloud", cloudSt(okc(k))) === false) && envDotsUp("cloud", cloudSt({ code: "OFFLINE" })) === false);
    ok("呼吸點:不看訊號多久前更新(日線 20 小時、9 天前、沒有 updated_at 都亮);排程讀不到(null)不擋、讀得到但不在上面熄",
      envRunDot("a", rp({ states: { a: { updated_at: S0 - 20 * 3600 } } }), N) === true && envRunDot("a", rp({ states: { a: { updated_at: S0 - 9 * 86400 } } }), N) === true && envRunDot("a", rp({ states: { a: {} } }), N) === true
      && envRunDot("a", rp({ scheduled: null }), N) === true && envRunDot("a", rp({ scheduled: ["b"] }), N) === false);
    ok("呼吸點:沒綁交易所也亮(0.1.24 起訊號照跑);沒有回報 / 回報壞了熄", envRunDot("a", rp({ venues: {} }), N) === true && envRunDot("a", null, N) === false && envRunDot("a", { report: null }, N) === false && envRunDot("a", { report: "x" }, N) === false);
    ok("呼吸點:主機凍結訊號(signals_frozen 是物件)整個配置不亮;null 或舊版沒這欄照常亮",
      envRunDot("a", rp({ signals_frozen: { since: 1, pending: [] } }), N) === false && envRunDot("a", rp({ signals_frozen: null }), N) === true && envRunDot("a", rp(), N) === true);
    const stp = (g) => ({ reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1, gated: g } } });
    ok("呼吸點照網頁:已暫停(HALT)、重開停止、可能仍在下單都不另外判",
      envRunDot("a", rp({ halt: { halted: true, source: "web" } }), N) === true && envRunDot("a", rp(stp(true)), N) === true && envRunDot("a", rp(stp(false)), N) === true);
    const appSrc = fs.readFileSync(path.join(R, "app.js"), "utf8"), css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
    ok("呼吸點接線:本機列(輪詢每輪 + 清單重建後)與雲端列(簽章帶著亮不亮)都走 envRunDot → envDotInto;點放在名字 span 最前面、讀屏不唸",
      /trPaint\(\);\n\s*envPaintLocalDots\(\);/.test(src) && /if \(typeof envPaintLocalDots === "function"\) envPaintLocalDots\(\);/.test(appSrc)
      && /envStratWord\(x\.name, st\), dotsUp && envRunDot\(x\.name, st, Date\.now\(\), TR_BAGS\.cloud\.just\)\]\)/.test(src) && /if \(dotsUp && envRunDot\(x\.name, st, Date\.now\(\), TR_BAGS\.cloud\.just\)\) envDotInto\(nm, true\);/.test(src)
      && /dotsUp = envDotsUp\("cloud", st\);/.test(src) && /const L = TR_BAGS\.local, up = envDotsUp\("local", st\);/.test(src)
      && /marked = \(\) => \{ if \(!S\.just\) S\.just = \{ picked: \{\}, removed: \{\} \}; envJustMark\(S\.just, stored, sending, Date\.now\(\)\);/.test(src) && /if \(res && res\.ok\) marked\(\);/.test(src)
      && /d = trEl\("span", "run-dot live"\); d\.setAttribute\("aria-hidden", "true"\); nm\.insertBefore\(d, nm\.firstChild\);/.test(src)
      && /envDotInto\(nm, up && envRunDot\(b\.dataset\.name, st, now, L\.just\)\)/.test(src));
    ok("呼吸點樣式沿用 .run-dot.live:--color-green、--motion-blink ×3、reduced-motion 停格", /\.run-dot\.live \{ background: var\(--color-green\); animation: trRunPulse calc\(var\(--motion-blink\) \* 3\)/.test(css)
      && /@media \(prefers-reduced-motion: reduce\) \{\n\s*\.run-dot\.live \{ animation: none; \}/.test(css)); }

  // 0.1.12 市場檢查出貨前整個拿掉:舊開發版機器的報告就算還帶 market_gate.holds,切換器、呼吸點、雲端列尾、側欄都不理它
  { const J = JSON.stringify, H = (holds, extra = {}) => rep({ market_gate: { verdicts: {}, holds }, states: { a: { updated_at: Date.now() / 1000 } },
      config: { amounts: { a: 100 } }, scheduled: ["a"], ...extra });
    const held = H({ a: { venue: "binance", reason: "src" } }), none = H({});
    const e1 = envCell("local", { alive: true, report: held }), e0 = envCell("local", { alive: true, report: none });
    const ch = envCell("cloud", cloudSt(okc("running"), held), true);
    ok("報告帶舊的 market_gate.holds:切換器、雲端在途、呼吸點、雲端列尾都跟沒帶一樣(沒有停單這回事)",
      J(e1) === J(e0) && e1.dot !== "bad" && ch.dot === "busy" && ch.word === "env.st.sending"
      && envRunDot("a", { report: held }, Date.now(), null) === true && envStratWord("a", { report: held, alive: true }) === null, J([e1, e0, ch]));
    ok("原文:沒有停單那一套(trHoldOf / trHoldWhole / trHeldNames、hold-mk、env.st.held、market_gate)", !/trHold(Of|Whole|R5|SymText)\b|trHeldNames|hold-mk|env\.st\.held|market_gate/.test(src)); }

  // ── 分頁列(底線、tabindex)與面板:兩個視角共用一份,看到的一律是這一邊記住的那個分頁 ──
  { const vm = require("vm"), fn = (n) => { const m = new RegExp("\\n(async )?function " + n + "\\(").exec(src), i = m.index + 1; return src.slice(i, src.indexOf("\n}\n", i) + 2); };
    const TABS = ["over", "pos", "assets", "hist", "set"], el = () => ({ hidden: false, scrollTop: 0, focus() {}, contains: () => false, removeAttribute() {}, setAttribute() {}, classList: { add() {}, remove() {} } }), ids = { "del-scrim": { hidden: true }, "set-scrim": { hidden: true } };
    const btns = TABS.map((k) => ({ dataset: { tab: k }, sel: null, tabIndex: null, setAttribute(a, v) { if (a === "aria-selected") this.sel = v; }, focus() {} }));
    const $ = (id) => ids[id] || (ids[id] = Object.assign(el(), id === "tr-tabs" ? { querySelectorAll: () => btns } : {})), bag = (env) => ({ env, open: false, view: "tr", tab: null, landed: false, st: "running", sig: {}, ov: {} });
    const ctx = { $, TR_TABS: TABS, TR_TAB_FEATURE: {}, TR_BAGS: { local: bag("local"), cloud: bag("cloud") }, ENV: { cur: "local", sig: {} }, console, trExecState: (x) => x, envPaint: () => true, srSay() {}, envName: (e) => e,
      document: { activeElement: null, documentElement: { dataset: {} }, querySelectorAll: () => [] } };
    ["brYield", "trackFeature", "trFlPopOpen", "trPoLeft", "trUbTick", "trStartReadRefresh", "trStopBoxCut", "trPaintHead", "trPaintTab", "trPaintOnboard", "trAlertShow", "rpRepaint", "chatSwitched", "trPollSoon", "envNavMark", "envShowMain", "stratSelect", "rpCloudSelect", "trOnbReset"].forEach((k) => { ctx[k] = () => {}; });
    vm.createContext(ctx); vm.runInContext("var TR = TR_BAGS.local;" + ["trOpen", "trLeave", "trTabMark", "trSetTab", "trPaint", "envSwitch"].map(fn).join("\n"), ctx);
    const seen = () => [btns.filter((b) => b.sel === "true").map((b) => b.dataset.tab).join(), btns.filter((b) => b.tabIndex === 0).map((b) => b.dataset.tab).join(), TABS.filter((k) => !$("tr-" + k).hidden).join()].join("|");
    const bad = []; let n = 0;
    const look = (want, how) => { n++; if (seen() !== [want, want, want].join("|")) bad.push([how, "要 " + want, "看到 " + seen()]); };
    for (const [a, b] of [["local", "cloud"], ["cloud", "local"]]) for (const x of TABS) for (const y of TABS) for (const way of ["兩頁都開著", "中間去了別頁", "另一邊的狀態晚到"]) {
      const how = [a + "→" + b + "→" + a, x, y, way].join(" "), T = ctx.TR_BAGS, away = way === "中間去了別頁";
      Object.assign(T, { local: bag("local"), cloud: bag("cloud") }); ctx.ENV.cur = a; ctx.TR = T[a];
      await ctx.trOpen(); look("over", how + ":第一次進來"); ctx.trSetTab(x); look(x, how + ":點分頁");
      if (away) ctx.trLeave(a);
      if (way === "另一邊的狀態晚到") T[b].st = "loading";
      ctx.envSwitch(b); await ctx.trOpen(); if (T[b].st === "loading") { T[b].st = "running"; ctx.trPaint(); }
      look("over", how + ":另一邊第一次進來"); ctx.trSetTab(y); look(y, how + ":另一邊點分頁");
      if (away) ctx.trLeave(b);
      ctx.envSwitch(a); if (away) await ctx.trOpen(); look(x, how + ":切回來");
      if (away) ctx.trLeave(a);
      if (way === "另一邊的狀態晚到") T[b].st = "loading";
      ctx.envSwitch(b); if (away) await ctx.trOpen(); if (T[b].st === "loading") { T[b].st = "running"; ctx.trPaint(); } look(y, how + ":再過去"); }
    ok("雲端與這台電腦來回切:底線、tabindex、面板都是那一邊記住的分頁(兩個方向、五個分頁兩兩一組、三種走法)", n === 2 * 25 * 3 * 6 && !bad.length, [n, bad.length, bad.slice(0, 3)]); }
  process.removeAllListeners("beforeExit");
  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
