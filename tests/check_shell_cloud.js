// shell/cloud.js:讀雲端主機狀態(唯讀)。不打真的 api(post 是假的)。
// 跑法:node tests/check_shell_cloud.js
const fs = require("fs"), path = require("path");
const { createCloudHost, interpret, interpretStrategy, interpretStrategyLite, interpretVersion, interpretVersionCompare, VERSION_ENDPOINT, interpretOverview, interpretPerformance, interpretFlowWrite, flowBody, LOCAL_PERFORMANCE_ENDPOINT, FLOW_ENDPOINTS, ENDPOINT, EVENTS_ENDPOINT, STRATEGY_ENDPOINT, OVERVIEW_ENDPOINT, PERFORMANCE_ENDPOINT, EVENTS_MIN_GAP_MS, MIN_GAP_MS, POLL_BACKGROUND_MS, POLL_FOREGROUND_MS, BACKOFF_MS } = require("../shell/cloud.js");
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const body = (o = {}) => ({ machine: { state: "running", os_type: "linux", public_ip: "1.2.3.4" }, portfolio: { reported_at: 100, halt: { halted: false }, reconciler: { alive: true }, venues: {} },
  portfolio_reported_at: 100, portfolio_stale: false, server_time: 130, fx_rates: { USD: 1 }, currency: "USDT",
  strategies_summary: [{ name: "a", status: "ok" }, null, { nope: 1 }], config_version: "2026-09-21", latest_config_version: "2026-09-21-c", data_sources: ["polygon", 7], ...o });
(async () => {
  let r = interpret({ status: 200, body: body() });
  t("正常:OK、alive、壞的策略列被濾掉、資料來源只留字串", r.code === "OK" && r.alive === true && r.strategies.length === 1 && r.data_sources.join() === "polygon" && r.machine.public_ip === "1.2.3.4");
  t("停機主機的舊快取:不算 alive(不能畫成下單中),報告照留", (() => { const x = interpret({ status: 200, body: body({ machine: { state: "stopped", os_type: "linux", public_ip: "1.2.3.4" }, portfolio_stale: true }) }); return x.alive === false && x.stale === true && !!x.report; })());
  t("停機的主機不往上交 IP(沒有固定 IP,舊 IP 可能已屬於別人)", interpret({ status: 200, body: body({ machine: { state: "stopped", public_ip: "1.2.3.4" }, portfolio_stale: true }) }).machine.public_ip === null);
  t("portfolio_stale 缺席或不是 false → 一律當舊的", interpret({ status: 200, body: (() => { const b = body(); delete b.portfolio_stale; return b; })() }).alive === false && interpret({ status: 200, body: body({ portfolio_stale: "false" }) }).alive === false);
  t("運行中但沒有回報(portfolio null)→ 不 alive", interpret({ status: 200, body: body({ portfolio: null }) }).alive === false);
  t("沒有主機不是錯誤:OK + state none", (() => { const x = interpret({ status: 200, body: body({ machine: { state: "none", os_type: null, public_ip: null }, portfolio: null, portfolio_stale: true }) }); return x.code === "OK" && x.machine.state === "none" && !x.alive; })());
  t("不認得的 machine.state 當 none", interpret({ status: 200, body: body({ machine: { state: "weird" } }) }).machine.state === "none");
  t("401 兩種、429、5xx、連不上、形狀不對", interpret({ status: 401, body: { error_code: "INVALID_CREDENTIALS" } }).code === "REVOKED" && interpret({ status: 401, body: { error_code: "APP_SECRET_REQUIRED" } }).code === "NO_APP_SECRET"
    && interpret({ status: 429, body: {} }).code === "RATE_LIMITED" && interpret({ status: 502, body: "x" }).code === "OFFLINE" && interpret(null).code === "OFFLINE" && interpret({ status: 200, body: {} }).code === "BAD_RESPONSE");
  // S4 §1.1 ②:清單缺席 ≠ 空清單(把缺席當空的,存金額會把整個組合移出)
  t("strategies_summary 缺席 → strategies_ok false;空陣列 → true", (() => { const b = body(); delete b.strategies_summary;
    return interpret({ status: 200, body: b }).strategies_ok === false && interpret({ status: 200, body: body({ strategies_summary: [] }) }).strategies_ok === true
      && interpret({ status: 200, body: body({ strategies_summary: "x" }) }).strategies_ok === false; })());
  t("M1(Wei 拍板):只擋 summary null;partial true 照樣放行(雲端不從缺席推論移出),並把 partial 往上交給表下那句",
    interpret({ status: 200, body: body({ strategies_summary: null, strategies_partial: false }) }).strategies_ok === false
    && interpret({ status: 200, body: body({ strategies_partial: true }) }).strategies_ok === true
    && interpret({ status: 200, body: body({ strategies_partial: true }) }).strategies_partial === true
    && interpret({ status: 200, body: body({ strategies_partial: null }) }).strategies_partial === false
    && interpret({ status: 200, body: body({ strategies_partial: false }) }).strategies_ok === true
    && interpret({ status: 200, body: body() }).strategies_ok === true);
  t("雲端「從 app 按更新」的讀數(turn_active / update)不再往上交:這個 app 不送 update(用本機 app 不觸發雲端 agent 回合)",
    !("update" in interpret({ status: 200, body: body({ update: { state: "done", result: "updated" } }) })) && !("turn_active" in interpret({ status: 200, body: body({ turn_active: true }) })));

  // up_at:只記看著它從停機、開機中變成運行的那一刻;開頁就在運行、換了主機、換了人都不算(手上那份回報是停機前的,畫面拿它放行剛開機的〔啟動下單〕)
  { let at = 1e6, m = "running", net = true, th = null, who = "u"; const up = (state, x) => body({ machine: { state, os_type: "linux", public_ip: "1.2.3.4" }, team_host: th, ...(x || {}) });
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: who, appSecret: "s" }), post: async () => { if (!net) throw new Error("offline"); return { status: 200, body: up(m) }; }, now: () => at, setTimer: () => 0, clearTimer: () => {} });
    const go = async (state, o) => { m = state; net = !(o && o.off); at += 60000; await h.refresh(true); return h.status().cloud.up_at; };
    const a = await go("running"), b = await go("stopped"), c = await go("starting"), d = await go("running"), t0 = at, e = await go("running"), f = await go("running", { off: true }), g = await go("running"), s = await go("stopped");
    await go("running"); who = "v"; const v = await go("running"); await go("stopped"); th = { role: "member", owner_uid: 77, owner_name: "x" }; const x = await go("running");
    t("up_at:開頁就在運行是 0;停機或開機中 → 運行記那一刻,之後不動、斷線不丟;停機、換人、換主機歸零", a === 0 && b === 0 && c === 0 && d === t0 && e === t0 && f === t0 && g === t0 && s === 0 && v === 0 && x === 0 && h.snapshot().team_host !== null); }

  // 宿主(時鐘是假的:refresh 有最小間隔,每一步自己把時間往前推)
  const calls = []; let clock = 1e6, creds = { token: "acct-T", appSecret: "appsec-S" }, reply = { status: 200, body: body() }, changes = [];
  const tick = (ms) => { clock += ms === undefined ? MIN_GAP_MS : ms; };
  const mk = (post) => createCloudHost({ apiBase: "https://x", getCreds: () => creds, post, onChange: (s) => { changes.push(s); }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
  const host = mk(async (u, b) => { calls.push({ u, b }); if (reply instanceof Error) throw reply; return reply; });
  await host.refresh();
  t("請求:POST 到契約的路徑、兩顆憑證只在 body", calls.length === 1 && calls[0].u === "https://x" + ENDPOINT && JSON.stringify(Object.keys(calls[0].b).sort()) === '["app_secret","settings_unread","token"]' && calls[0].b.settings_unread === 1);
  const st = host.status();
  t("status() 跟本機宿主同形狀({alive, running, report}),trade.js 直接吃;策略清單在 cloud.strategies", st.alive === true && st.running === true && st.report.reconciler.alive === true && "lastExit" in st && "restarts" in st && st.cloud.strategies.length === 1 && !("report" in st.cloud));
  t("憑證不出現在任何往上交的東西裡", !JSON.stringify(host.snapshot()).includes("acct-T") && !JSON.stringify(st).includes("appsec-S") && !JSON.stringify(changes).includes("acct-T") && !JSON.stringify(changes).includes("appsec-S"));
  tick(); await host.refresh(); t("狀態摘要沒變不重複通知", changes.length === 1);
  let n = calls.length; tick(MIN_GAP_MS - 1); await host.refresh(); await host.refresh();
  t("renderer 連打 refresh:最小間隔內不發請求(打不爆帳號的速率桶)", calls.length === n);
  tick(1); await host.refresh(); t("過了最小間隔才再打", calls.length === n + 1);
  tick(); reply = { status: 200, body: body({ portfolio: { halt: { halted: true }, reconciler: { alive: true } } }) }; await host.refresh();
  t("另一邊出事(HALT)→ 通知一次(切換器上的狀態靠它)", changes.length === 2);
  tick(); reply = new Error("offline"); await host.refresh();
  t("連不上:留著上一份畫面但標成不是現況,不清空", host.snapshot().code === "OK" && host.status().alive === false && host.snapshot().transient === "OFFLINE" && !!host.status().report);
  tick(); reply = { status: 200, body: body() }; await host.refresh(); tick(3 * POLL_BACKGROUND_MS + 1);
  t("睡眠醒來:太久沒成功同步就不算 alive,不管手上那份怎麼寫", host.snapshot().alive === true && host.status().alive === false && host.status().cloud.alive === false);
  creds = { token: "acct-T", appSecret: null }; n = calls.length; await host.refresh();
  t("沒有 app_secret(舊登入):不發請求,回 NO_APP_SECRET", calls.length === n && host.snapshot().code === "NO_APP_SECRET");
  tick(); creds = null; await host.refresh(); t("沒登入:不發請求,回 NO_LOGIN", calls.length === n && host.snapshot().code === "NO_LOGIN");
  tick(); creds = { token: "acct-T", appSecret: "appsec-S" }; reply = { status: 200, body: body() }; await host.refresh();
  const before = changes.length; host.reset();
  t("reset():登出後不留上一個人的部位,而且通知畫面清掉", host.status().report === null && host.snapshot().code === "NO_LOGIN" && changes.length === before + 1 && changes[changes.length - 1].code === "NO_LOGIN");
  tick(); n = calls.length; const p1 = host.refresh(), p2 = host.refresh(); await Promise.all([p1, p2]);
  t("同時兩個 refresh 只打一次", calls.length === n + 1);

  // 稽核 M1:登出的那一刻還在路上的回應,不可以把上一個人的部位寫回來
  { let release; const gate = new Promise((r) => { release = r; }); changes = []; creds = { token: "acct-A", appSecret: "sa" };
    const h = mk(async () => { await gate; return { status: 200, body: body() }; });
    const p = h.refresh(); await Promise.resolve(); creds = null; h.reset(); release(); await p;
    t("M1 在途登出:回應回來後整包丟,部位不寫回、也不推給畫面", h.snapshot().code === "NO_LOGIN" && h.status().report === null && changes.every((c) => c.code !== "OK")); }
  // 稽核 M2:換帳號(呼叫端沒叫 reset)+ 換完剛好連不上 → 不可以留著上一個人的畫面
  { let who = "A", down = false; changes = []; creds = { token: "acct-A", appSecret: "sa" };
    const h = mk(async (u, b) => { if (down) throw new Error("offline"); return { status: 200, body: body({ currency: b.token === "acct-A" ? "A-ONLY" : "B-ONLY" }) }; });
    await h.refresh(); tick(); creds = { token: "acct-B", appSecret: "sb" }; down = true; await h.refresh();
    t("M2 換帳號後離線:不留 A 的部位給 B 看", h.snapshot().code === "OFFLINE" && h.status().report === null && h.snapshot().currency !== "A-ONLY");
    t("M2 換帳號當下就通知畫面清掉(不等請求回來)", changes.some((c) => c.code === "NO_LOGIN"));
    tick(); down = false; await h.refresh(); t("M2 連上後拿到的是 B 的", h.snapshot().currency === "B-ONLY"); void who; }
  // 同一個人離線才留畫面
  { let down = false; creds = { token: "acct-A", appSecret: "sa" }; const h = mk(async () => { if (down) throw new Error("x"); return { status: 200, body: body() }; });
    await h.refresh(); tick(); down = true; await h.refresh(); t("同一顆 token 離線:畫面留著", h.snapshot().code === "OK" && h.snapshot().transient === "OFFLINE"); }
  // 稽核 N1:A 的輪詢在途 → B 登入完成(呼叫端只叫 refresh(true)、沒叫 reset)→ A 的回應不可落地,而且要馬上替 B 打一次
  { let release; const gate = new Promise((r) => { release = r; }); let first = true; changes = []; creds = { token: "acct-A", appSecret: "sa" };
    const h = mk(async (u, b) => { if (first) { first = false; await gate; } return { status: 200, body: body({ currency: b.token === "acct-A" ? "A-ONLY" : "B-ONLY" }) }; });
    const pa = h.refresh(); await Promise.resolve(); creds = { token: "acct-B", appSecret: "sb" }; const pb = h.refresh(true); release(); await pa; await pb;
    t("N1 在途換帳號:A 的回應不落地、不推給畫面", changes.every((c) => c.currency !== "A-ONLY"));
    t("N1 登入那次 refresh(true) 不被在途請求吞掉:回來時手上是 B 的", h.snapshot().currency === "B-ONLY"); }
  // 稽核 N2:輪詢在途時切前景,不可以多疊一條輪詢
  { let release; let gate = new Promise((r) => { release = r; }); const timers = []; creds = { token: "acct-A", appSecret: "sa" };
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => creds, post: async () => { await gate; return { status: 200, body: body() }; }, now: () => clock,
      setTimer: (fn, ms) => { timers.push({ fn, ms, live: true }); return timers.length; }, clearTimer: (id) => { if (timers[id - 1]) timers[id - 1].live = false; } });
    h.start(); await Promise.resolve(); tick();   /* 過了最小間隔:擋住重入的只剩「在途就不重入」那一條 */ h.setForeground(false); h.setForeground(true); h.setForeground(false); h.setForeground(true);
    release(); await new Promise((r) => setImmediate(r));
    t("N2 在途時切前景三次:一輪結束後只排了 1 個 timer", timers.filter((x) => x.live).length === 1 && timers.length === 1);
    h.setForeground(false); h.setForeground(true); await new Promise((r) => setImmediate(r));   // 離上次夠久:回前景真的重打一次
    const sent = timers.length; h.setForeground(false); h.setForeground(true); await new Promise((r) => setImmediate(r));
    t("N2 剛打過就切回前景:不重打(快速切視窗)", timers.filter((x) => x.live).length === 1 && timers.length === sent);
    h.stop(); t("stop() 之後沒有活著的 timer", timers.filter((x) => x.live).length === 0); }
  // 輪詢間隔四個數字釘住
  { const at = async (rep, fg) => { creds = { token: "acct-A", appSecret: "sa" }; const h = mk(async () => rep); await h.refresh(); h.setForeground(fg); return h._delay(); };
    t("間隔:前景 15 秒、背景 60 秒", await at({ status: 200, body: body() }, true) === POLL_FOREGROUND_MS && await at({ status: 200, body: body() }, false) === POLL_BACKGROUND_MS);
    t("間隔:429 退讓、401 不狂打、沒有主機走慢速", await at({ status: 429, body: {} }, true) === BACKOFF_MS && await at({ status: 401, body: {} }, true) === POLL_BACKGROUND_MS
      && await at({ status: 200, body: body({ machine: { state: "none" }, portfolio: null }) }, true) === POLL_BACKGROUND_MS); }
  t("IP 欄不是 IP 長相的不往上交", interpret({ status: 200, body: body({ machine: { state: "running", public_ip: "<img src=x>" } }) }).machine.public_ip === null && interpret({ status: 200, body: body({ machine: { state: "running", public_ip: "2001:db8::1" } }) }).machine.public_ip === "2001:db8::1");
  { creds = { token: "acct-A", appSecret: "sa" }; let c = 0; const h = mk(async () => { c++; return { status: 200, body: body() }; });
    t("懶啟動:建立宿主不發請求,start() 才開始,第二次 start() 不重複", c === 0 && h.isRunning() === false && h.start() === true && h.start() === false); await h.refresh(); h.stop(); t("start() 後只打了一次", c === 1); }

  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "cloud.js"), "utf8").replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
  t("這個檔不寫檔、不 log、不 require electron / fs(回應不落地:agent 讀得到 workspace)", !/require\(/.test(src) && !/console\.|writeFile|appendFile/.test(src));
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  // 列舉:main.js 裡每一支 cloud-* IPC 都要先過 fromOurPage(新增一支忘了加就紅)
  // (handle() 這個包裝自己就先過 fromOurPage;直接用 ipcMain.handle 的要自己寫那一行)
  const cloudIpc = mainSrc.match(/(ipcMain\.)?handle\("cloud-[a-z-]+",[^\n]*/g) || [];
  t("main.js:每一支 cloud IPC 都只收自家頁面(回的是部位與權益)", cloudIpc.length >= 3
    && cloudIpc.every((l) => (l.startsWith("ipcMain.") ? /\(e\) => \{ if \(!fromOurPage\(e\)\) return null;/.test(l) : /^handle\("/.test(l))));
  t("main.js:雲端狀態只推給自家頁面的視窗", /isOurPageUrl\(w\.webContents\.getURL\(\)\)\) w\.webContents\.send\("cloud-state"/.test(mainSrc));
  t("main.js:不在啟動時就開始輪詢(懶啟動)", !/^\s*cloudHost\(\)\.start\(\);/m.test(mainSrc));
  // 列舉:app_secret 讀出來的地方就這幾個(多一個就要有人看過它交給了誰)
  // loadAppSecret( 七處 = 定義、blaveCreds()、策略庫購買 libraryPurchase、綁卡即購買 libraryBindBuy / libraryBindResult、
  //   0.1.50 一步開通 libraryCheckoutQuote / libraryCardCheckout(都只打 /oauth/desktop/marketplace/*,tests/check_shell_library_bindbuy.js)
  // loadSecret: loadAppSecret 一處 = rotator() 交給 tokenrotate.js,只拿去打 /oauth/desktop/rotate(tests/check_shell_token_rotate.js)
  // blaveCreds 只交給六個 getCreds:cloudHost / cloudCmd(tests/check_shell_cloud_cmd.js)/ balanceHost(tests/check_shell_balance.js)/
  //   shareClient(tests/check_shell_report_share.js)/ mcpCode(tests/check_shell_mcp_code.js)/ mobileView(tests/check_shell_mobileview.js)/ relay(手機對話,tests/check_shell_relay.js)/
  //   mainMkt(主要市場寫帳號,tests/check_shell_main_market.js)/ planV3(0.1.57 改價 v3 付款框,只打 /oauth/desktop/plan/*,tests/check_shell_plan_v3.js)/
  //   planBannerHost(方案狀態橫幅,只打 /oauth/desktop/plan/banner,tests/check_shell_plan_banner.js)/ teamHost(0.2.0 團隊頁,只打 /oauth/desktop/team*,tests/check_shell_team.js);
  //   另外兩處:currentWho(只回 who,不帶憑證)、hyperliquid_local(creds;只打 /oauth/desktop/hyperliquid/connect、/pending 與 /fee)
  t("main.js:app_secret 的去向沒有變多(loadAppSecret 七處、交給輪替一處、blaveCreds 只進十一個 getCreds 與 currentWho(+planBannerHost 方案狀態橫幅,只打 /oauth/desktop/plan/banner,tests/check_shell_plan_banner.js;+teamHost 團隊頁,只打 /oauth/desktop/team*)、hyperliquid_local 一處(只打它那三支);舊 planStart 已刪)",
    (mainSrc.match(/loadAppSecret\(/g) || []).length === 7 && (mainSrc.match(/\bloadAppSecret\b/g) || []).length === 8 && (mainSrc.match(/loadSecret: loadAppSecret,/g) || []).length === 1
    && (mainSrc.match(/\bblaveCreds\b/g) || []).length === 14 && (mainSrc.match(/creds: blaveCreds\b/g) || []).length === 1
    && (() => { const hl = fs.readFileSync(path.join(__dirname, "..", "shell", "hyperliquid_local.js"), "utf8"); return (hl.match(/\bpost\(/g) || []).length === 1 && (hl.match(/(?<!function )\bapi\((?!LOCAL_ENDPOINT|CLOUD_ENDPOINT|FEE_ENDPOINT)/g) || []).length === 0; })() && (mainSrc.match(/getCreds: blaveCreds\b/g) || []).length === 11
    && /createHyperliquid\(\{[\s\S]{0,400}?\n    host: \(\) => _tradeHost, apiBase: API_BASE, post: \(u, b\) => postJSON\(u, b\), creds: blaveCreds,\n/.test(mainSrc)
    && /createTeam\(\{ apiBase: API_BASE, post: \(u, b\) => postJSON\(u, b\), getCreds: blaveCreds, appVersion: app\.getVersion\(\) \}\)/.test(mainSrc)
    && /createMobileView\(\{\n    dir: app\.getPath\("userData"\), apiBase: API_BASE, post: \(u, b\) => postJSON\(u, b\), get: \(u\) => getJSON\(u\),\n    getCreds: blaveCreds,/.test(mainSrc)
    && /const currentWho = \(\) => \{ const c = blaveCreds\(\); return c \? c\.who : null; \};/.test(mainSrc)
    && /createShareClient\(\{\n    apiBase: API_BASE, post: \(u, b\) => postJSON\(u, b, [^\n]*\{ timeout: SHARE_UPLOAD_TIMEOUT_MS \} : undefined\), readLocal: reportForShare,\n    logError: rptLogError, log: \(m\) => console\.error\("\[share\] " \+ m\), store: RS\.createShareStore\(path\.join\(BASE, "state", "report-shares\.json"\)\),\n    getCreds: blaveCreds,\n  \}\);/.test(mainSrc)
    && /createMcpCode\(\{ apiBase: API_BASE, post: \(u, b\) => postJSON\(u, b\),\s*getCreds: blaveCreds \}\);/.test(mainSrc));
  t("main.js:登出時清掉雲端宿主手上的東西(讀、寫兩支都要:在途的指令回來時是上一個人的)",
    /if \(_cloud\) _cloud\.reset\(\);/.test(mainSrc) && /if \(_cloudCmd\) _cloudCmd\.reset\(\);/.test(mainSrc));
  t("main.js:app_secret 不出現在任何 webContents.send / env 裡", !/webContents\.send\([^)]*appSecret/.test(mainSrc) && !/env:[^}]*loadAppSecret/.test(mainSrc));

  /* ── 事件清單(點擊驅動的第二支端點)────────────────────────────── */
  const evBody = (o = {}) => ({ machine_state: "running", server_time: 130, events: [
    { ts: 120, type: "desktop_action", data: { action: "halt", device: "Wei 的 MacBook" } },
    { ts: 110, type: "halt", data: { source: "reconciler", reason: "MARKER-REASON" } },
    { ts: "x", type: "halt", data: {} }, { ts: 100, type: 7 }, null, "nope",
    { ts: 90, type: "resume" },
  ], ...o });
  { const evCalls = []; let evCreds = { token: "acct-E", appSecret: "appsec-E" }, evReply = { status: 200, body: evBody() };
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => evCreds, post: async (u, b) => { evCalls.push({ u, b }); if (evReply instanceof Error) throw evReply; return evReply; },
      now: () => clock, setTimer: () => 0, clearTimer: () => {} });
    // 事件那一支有自己的最小間隔(它不共用狀態輪詢那組):每次問之前先把假時鐘推過那個間隔
    const ask = (d) => { tick(EVENTS_MIN_GAP_MS); return h.events(d); };
    const res0 = await h.events(30), out = res0.events;
    t("事件:POST 到契約的路徑,body 只有兩顆憑證 + days + close_rows、stop_notices(認得平倉沒做成的新型別、停損的新 reason)", evCalls.length === 1 && evCalls[0].u === "https://x" + EVENTS_ENDPOINT
      && JSON.stringify(Object.keys(evCalls[0].b).sort()) === '["app_secret","close_rows","days","stop_notices","token"]' && evCalls[0].b.days === 30 && evCalls[0].b.close_rows === 1 && evCalls[0].b.stop_notices === 1);
    // ts 的單位是**秒**(api 的 agent_overview._epoch;畫面 ev.ts * 1000):這裡原樣往上交,不縮放
    t("事件:讀到了就是 OK;壞的列濾掉,欄位整成 { ts, type, data },ts 原樣是秒", res0.code === "OK" && out.length === 3 && out[0].ts === 120 && out[0].type === "desktop_action" && out[0].data.action === "halt" && out[2].type === "resume" && JSON.stringify(out[2].data) === "{}");
    // 「真的沒有事件」是 OK + 空陣列,跟「讀不到」不是同一件事(畫面各講各的話)
    { evReply = { status: 200, body: evBody({ events: [] }) }; const r = await ask(30);
      t("事件:真的沒有事件 = OK + 空陣列(不是讀不到)", r.code === "OK" && r.events.length === 0); evReply = { status: 200, body: evBody() }; }
    t("事件:days 夾在 1–90(下界也夾:0<days<1 不可以送 0),沒給走預設 30", await ask(999).then(() => evCalls[evCalls.length - 1].b.days) === 90
      && await ask(0).then(() => evCalls[evCalls.length - 1].b.days) === 30 && await ask(1.9).then(() => evCalls[evCalls.length - 1].b.days) === 1
      && await ask(0.5).then(() => evCalls[evCalls.length - 1].b.days) === 1);
    // 不落地:主行程手上那一份(snapshot / status)不可以留著事件的任何字
    t("事件:回應不進主行程手上那一份(snapshot / status 都沒有它的字)", !JSON.stringify(h.snapshot()).includes("MARKER-REASON") && !JSON.stringify(h.status()).includes("MARKER-REASON"));
    t("事件:憑證不出現在回上去的東西裡", !JSON.stringify(res0).includes("acct-E") && !JSON.stringify(res0).includes("appsec-E"));
    // 七種壞回應各自釘成「讀不到」——不是「這段期間沒有事件」(畫面會照 code 說自己讀不到)
    for (const bad of [{ status: 401, body: {} }, { status: 429, body: {} }, { status: 500, body: {} }, { status: 200, body: {} }, { status: 200, body: { events: "nope" } }, { status: 200, body: null }, new Error("offline")]) {
      evReply = bad; const r = await ask(30);
      t("事件:讀不到 → UNREACH(不是空清單),不拋(" + (bad instanceof Error ? "連不上" : bad.status + "/" + JSON.stringify(bad.body)) + ")", r.code === "UNREACH" && Array.isArray(r.events) && r.events.length === 0);
    }
    evReply = { status: 200, body: evBody() };
    let n = evCalls.length; evCreds = { token: "acct-E", appSecret: null };
    t("事件:沒有 app_secret / 沒登入:不發請求,也算讀不到", (await ask(30)).code === "UNREACH" && (evCreds = null, (await ask(30)).code === "UNREACH") && evCalls.length === n);
    /* 自己的最小間隔:renderer 寫壞的迴圈不可以把 detail 桶打到 429(429 會讓畫面長期停在「讀不到」)。
       擋下來的那一次回 UNREACH——這一輪確實沒讀到,但不是「沒有事件」。 */
    { evCreds = { token: "acct-E", appSecret: "appsec-E" }; evReply = { status: 200, body: evBody() };
      tick(EVENTS_MIN_GAP_MS); await h.events(30); const m = evCalls.length;
      tick(EVENTS_MIN_GAP_MS - 1); const spam = [await h.events(30), await h.events(30), await h.events(30)];
      t("事件:最小間隔內連打不發請求,而且回 UNREACH(不是空清單)", evCalls.length === m && spam.every((r) => r.code === "UNREACH" && r.events.length === 0));
      tick(1); t("事件:過了最小間隔才再打", (await h.events(30)).code === "OK" && evCalls.length === m + 1); }
    // 在途時共用同一個請求(兩處同時重畫只打一次)
    { evCreds = { token: "acct-A", appSecret: "sa" }; let release; const gate = new Promise((r) => { release = r; }); let c2 = 0;
      const h4 = createCloudHost({ apiBase: "https://x", getCreds: () => evCreds, post: async () => { c2++; await gate; return { status: 200, body: evBody() }; }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
      const a = h4.events(30), b2 = h4.events(30); release(); const [ra, rb] = [await a, await b2];
      t("事件:在途時共用同一個請求(只打一次,兩邊拿到同一份)", c2 === 1 && ra === rb && ra.code === "OK");
      tick(EVENTS_MIN_GAP_MS); t("事件:在途那一份結束後,下一次問得動(inflight 有清掉)", (await h4.events(30)).code === "OK" && c2 === 2); }
    // 在途換人:這一份是上一個人的,整包丟
    { evCreds = { token: "acct-A", appSecret: "sa" }; let release; const gate = new Promise((r) => { release = r; });
      const h2 = createCloudHost({ apiBase: "https://x", getCreds: () => evCreds, post: async () => { await gate; return { status: 200, body: evBody() }; }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
      const p = h2.events(30); await Promise.resolve(); evCreds = null; release();
      t("事件:請求在路上時登出 / 換帳號 → 這份不交給畫面(算讀不到)", (await p).code === "UNREACH" && (await p).events.length === 0); }
    // gen 不可以被事件那一支動到:動了的話在途的狀態輪詢回來會把自己丟掉(畫面永遠停在上一份)
    { evCreds = { token: "acct-A", appSecret: "sa" }; let release; const gate = new Promise((r) => { release = r; });
      const h3 = createCloudHost({ apiBase: "https://x", getCreds: () => evCreds,
        post: async (u) => { if (u.endsWith(ENDPOINT)) { await gate; return { status: 200, body: body({ currency: "LANDED" }) }; } return { status: 200, body: evBody() }; },
        now: () => clock, setTimer: () => 0, clearTimer: () => {} });
      const pr = h3.refresh(); await Promise.resolve(); await h3.events(30); release(); await pr;
      t("事件:讀事件不動世代——在途的狀態輪詢照樣落地", h3.snapshot().currency === "LANDED"); } }

  /* ── 單支策略的報告(第三支點擊驅動的端點:雲端視角側欄點一支 → 中欄畫報告)────────────
     同事件清單:不留在主行程、不落地、不動世代;OK + null = 雲端現在沒有這一份(不是錯誤);其餘壞回應一律 UNREACH。
     物件是雲端那台機器上的策略碼寫得進去的東西:逐欄驗型別、只留報告要畫的那幾欄(形狀對齊主行程 loadStrategy)。 */
  const stBody = (o = {}) => ({ machine_state: "running", server_time: 130, strategy: { name: "momo", display_name: "Momentum", description: "MARKER-DESC", status: "draft", code: "MODE = 'backtest'", backtest: { "Sharpe Ratio": 1.2, candles: [[1, 2, 3, 4, 5, 6]] }, images: [{ hash: "x" }] }, ...o });
  { const r = interpretStrategy({ status: 200, body: stBody() }, "momo");
    t("策略:OK,只留 name / displayName / description / stats(= 整份 backtest)/ scan / wf / code / sourceId(策略庫哪一支,策略邏輯多語用;0.1.60)/ versions / perf / logic / transfer(搬家背景跑的狀態,0.1.47);images 與 status 不往上交", r.code === "OK" && JSON.stringify(Object.keys(r.strategy)) === '["name","displayName","description","stats","scan","wf","code","sourceId","versions","perf","logic","transfer"]'
      && r.strategy.displayName === "Momentum" && r.strategy.stats["Sharpe Ratio"] === 1.2 && r.strategy.stats.candles.length === 1 && r.strategy.code === "MODE = 'backtest'");
    t("策略:sourceId = source_marketplace_id,正整數才收(0、負數、小數、字串 → null)", r.strategy.sourceId === null
      && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", source_marketplace_id: 73 } }) }, "momo").strategy.sourceId === 73
      && [0, -1, 1.5, "73"].every((v) => interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", source_marketplace_id: v } }) }, "momo").strategy.sourceId === null));
    t("策略:scan(參數掃描)是物件才原樣往上交,缺 / 陣列 / 字串 → null(逐欄檢查在 report-robust.js 的 sanitizeScan)", r.strategy.scan === null
      && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", scan: { row_param: "A", grid: [[1]] } } }) }, "momo").strategy.scan.row_param === "A"
      && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", scan: [1] } }) }, "momo").strategy.scan === null
      && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", scan: "x" } }) }, "momo").strategy.scan === null);
    t("策略:wf(樣本外驗證)同 scan:是物件才原樣往上交,缺 / 陣列 / 字串 → null(逐欄檢查在 report-wf.js 的 sanitizeWf)", r.strategy.wf === null
      && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", wf: { lookback_days: 365, step_days: 30 } } }) }, "momo").strategy.wf.lookback_days === 365
      && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", wf: [1] } }) }, "momo").strategy.wf === null
      && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", wf: "x" } }) }, "momo").strategy.wf === null);
    t("策略:雲端沒有這一份 = OK + null(api 的契約:沒這個名字 / 被逐出 / 沒主機都是 200 + null)", JSON.stringify(interpretStrategy({ status: 200, body: stBody({ strategy: null }) }, "momo")) === '{"code":"OK","strategy":null}');
    const bad = (s) => interpretStrategy({ status: 200, body: stBody({ strategy: s }) }, "momo");
    t("策略:display_name / description / code 不是字串 → 退回 name / 空字串;backtest 不是物件 → stats null(還沒回測過:只有程式碼可看)",
      bad({ name: "momo", display_name: 7, description: null, code: ["x"], backtest: "nope" }).strategy.displayName === "momo" && bad({ name: "momo", backtest: [1] }).strategy.stats === null && bad({ name: "momo" }).strategy.code === "" && bad({ name: "momo", display_name: "" }).strategy.displayName === "momo");
    t("策略:物件的 name 對不上要的名字(key 是截短雜湊,撞到就是別支)→ 讀不到,不畫成那支", bad({ name: "other", code: "x" }).code === "UNREACH" && bad("momo").code === "UNREACH" && bad(7).code === "UNREACH");
    for (const b of [{ status: 401, body: {} }, { status: 429, body: {} }, { status: 500, body: {} }, { status: 200, body: {} }, { status: 200, body: null }, { status: 200, body: "x" }, null])
      t("策略:壞回應 → UNREACH + strategy null(" + (b ? b.status + "/" + JSON.stringify(b.body) : "連不上") + ")", (() => { const r = interpretStrategy(b, "momo"); return r.code === "UNREACH" && r.strategy === null; })()); }
  /* ── 策略版本(/cloud/version;canon strategy-versions §9):404 = 還在同步(上傳落差,不是錯誤);名字過 §9b 閘門、版號只收正整數才打 ── */
  { const vs = { counter: 3, current: 3, items: [{ n: 2 }, { n: 3 }], drift: false };
    t("版本:摘要清單是物件才原樣往上交,缺 / 陣列 → null", interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", versions: vs } }) }, "momo").strategy.versions.current === 3
      && interpretStrategy({ status: 200, body: stBody() }, "momo").strategy.versions === null && interpretStrategy({ status: 200, body: stBody({ strategy: { name: "momo", versions: [1] } }) }, "momo").strategy.versions === null);
    t("版本:單版 200 物件 = OK;404 = SYNCING;其餘(401 / 429 / 500 / 壞形狀 / 連不上)= UNREACH",
      interpretVersion({ status: 200, body: { v: 1, n: 2, code: "x" } }).blob.n === 2 && interpretVersion({ status: 404, body: {} }).code === "SYNCING"
      && [{ status: 401, body: {} }, { status: 429, body: {} }, { status: 500, body: {} }, { status: 200, body: [1] }, { status: 200, body: null }, null].every((b) => interpretVersion(b).code === "UNREACH"));
    t("版本:比較 404 帶 missing = SYNCING(只留正整數);200 缺 a / b / hunks = UNREACH",
      JSON.stringify(interpretVersionCompare({ status: 404, body: { missing: [3, "x", -1] } })) === '{"code":"SYNCING","missing":[3]}'
      && interpretVersionCompare({ status: 200, body: { a: {}, b: {}, hunks: [], truncated: true } }).data.truncated === true
      && interpretVersionCompare({ status: 200, body: { a: {}, hunks: [] } }).code === "UNREACH");
    t("版本:比較的 guide(api 0.1.65 起)物件原樣帶給 renderer;舊 api 沒有這個 key、或不是物件 → null",
      interpretVersionCompare({ status: 200, body: { a: {}, b: {}, hunks: [], guide: { to: 2, groups: [] } } }).data.guide.to === 2
      && [undefined, null, [], "x"].every((g) => interpretVersionCompare({ status: 200, body: { a: {}, b: {}, hunks: [], guide: g } }).data.guide === null));
    const vCalls = [], hv = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "acct-V", appSecret: "appsec-V" }), post: async (u, b) => { vCalls.push({ u, b }); return { status: 404, body: { missing: [2] } }; }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
    const bad = [{ name: "bad name", op: "get", n: 1 }, { name: "a".repeat(129), op: "get", n: 1 }, { name: "momo", op: "get", n: 0 }, { name: "momo", op: "get", n: "2" }, { name: "momo", op: "compare", a: 1 }, { name: "momo", op: "list" }, null];
    const outs = []; for (const q of bad) outs.push((await hv.version(q)).code);
    t("版本:名字過不了閘門 / 版號不是正整數 / op 不認得 → 不發請求、UNREACH", outs.every((c) => c === "UNREACH") && vCalls.length === 0);
    const rc = await hv.version({ name: "momo", op: "compare", a: 1, b: 2 });
    t("版本:比較 POST 到契約的路徑,body = 兩顆憑證 + name / op / a / b", vCalls.length === 1 && vCalls[0].u === "https://x" + VERSION_ENDPOINT && JSON.stringify(Object.keys(vCalls[0].b).sort()) === '["a","app_secret","b","name","op","token"]' && rc.code === "SYNCING" && rc.missing[0] === 2); }
  /* 輕量版(lite: 1,等更新績效的輪詢):只往上交 { name, perf };api 還沒上 lite 回整份也是同一個結果 */
  { const perf = { at: 5, refresh: { status: "running", at: 6 } };
    const liteBody = { strategy: { name: "momo", display_name: "M", status: "draft", sig: null, updated_at: null, perf } };
    const fullBody = stBody({ strategy: Object.assign({}, stBody().strategy, { perf }) });
    const a = interpretStrategyLite({ status: 200, body: liteBody }, "momo"), b = interpretStrategyLite({ status: 200, body: fullBody }, "momo");
    t("lite:只交 { name, perf };api 忽略 lite 回整份時結果一模一樣(不帶 stats / code)", JSON.stringify(a) === JSON.stringify(b) && JSON.stringify(a) === JSON.stringify({ code: "OK", strategy: { name: "momo", perf } }));
    t("lite:200 + null = OK + null;名字不對 / 429 / 500 / 連不上 = UNREACH;perf 是陣列 → null",
      JSON.stringify(interpretStrategyLite({ status: 200, body: { strategy: null } }, "momo")) === '{"code":"OK","strategy":null}'
      && [{ status: 200, body: { strategy: { name: "x" } } }, { status: 429, body: {} }, { status: 500, body: {} }, { status: 200, body: {} }, null].every((r) => interpretStrategyLite(r, "momo").code === "UNREACH")
      && interpretStrategyLite({ status: 200, body: { strategy: { name: "momo", perf: [1] } } }, "momo").strategy.perf === null);
    const calls = []; let gate = null;
    const hl = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "acct-L", appSecret: "appsec-L" }), post: async (u, bd) => { calls.push({ u, b: bd }); if (gate) await gate; return { status: 200, body: liteBody }; }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
    let open; gate = new Promise((r) => { open = r; });
    const p1 = hl.strategyLite("momo"), p2 = hl.strategyLite("momo"), p3 = hl.strategyLite("other"); open(); const [r1, r2] = await Promise.all([p1, p2, p3]);
    t("lite:POST 同一條路徑、body 帶 lite: 1(數字,api 只認 1);同一支在途共用、不同支各打一次", calls.length === 2 && calls[0].u === "https://x" + STRATEGY_ENDPOINT && calls[0].b.lite === 1 && calls[0].b.name === "momo" && r1 === r2 && r1.strategy.perf.at === 5);
    t("lite:名字不合法不打 api、UNREACH", (await hl.strategyLite("")).code === "UNREACH" && calls.length === 2); }
  { const stCalls = []; let stCreds = { token: "acct-S", appSecret: "appsec-S" }, stReply = { status: 200, body: stBody() };
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => stCreds, post: async (u, b) => { stCalls.push({ u, b }); if (stReply instanceof Error) throw stReply; return stReply; }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
    const r0 = await h.strategy("momo");
    t("策略:POST 到契約的路徑,body 只有兩顆憑證 + name(原樣,api 只當比對 key)", stCalls.length === 1 && stCalls[0].u === "https://x" + STRATEGY_ENDPOINT && JSON.stringify(Object.keys(stCalls[0].b).sort()) === '["app_secret","name","token"]' && stCalls[0].b.name === "momo" && r0.code === "OK");
    t("策略:回應不進主行程手上那一份(snapshot / status 都沒有它的字);憑證不出現在回上去的東西裡", !JSON.stringify(h.snapshot()).includes("MARKER-DESC") && !JSON.stringify(h.status()).includes("MARKER-DESC") && !JSON.stringify(r0).includes("acct-S") && !JSON.stringify(r0).includes("appsec-S"));
    t("策略:壞名字(空 / 非字串 / 超長)不發請求", (await h.strategy("")).code === "UNREACH" && (await h.strategy(null)).code === "UNREACH" && (await h.strategy("x".repeat(201))).code === "UNREACH" && stCalls.length === 1);
    // 連點兩支不可以被節流成「讀不到」:沒有最小間隔,重複打只靠「同一支在途共用」擋
    stReply = { status: 200, body: stBody({ strategy: { name: "other", code: "y" } }) };
    t("策略:緊接著點另一支照樣打(不節流;讀不到會被畫成收掉選取)", (await h.strategy("other")).code === "OK" && stCalls.length === 2);
    { let release; const gate = new Promise((r) => { release = r; }); let c2 = 0;
      const h2 = createCloudHost({ apiBase: "https://x", getCreds: () => stCreds, post: async () => { c2++; await gate; return { status: 200, body: stBody() }; }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
      const a = h2.strategy("momo"), b2 = h2.strategy("momo"); release(); const [ra, rb] = [await a, await b2];
      t("策略:同一支在途時共用同一個請求(只打一次)", c2 === 1 && ra === rb && ra.code === "OK");
      t("策略:在途那一份結束後,下一次問得動", (await h2.strategy("momo")).code === "OK" && c2 === 2); }
    { let release; const gate = new Promise((r) => { release = r; }); let who = { token: "acct-A", appSecret: "sa" };
      const h3 = createCloudHost({ apiBase: "https://x", getCreds: () => who, post: async () => { await gate; return { status: 200, body: stBody() }; }, now: () => clock, setTimer: () => 0, clearTimer: () => {} });
      const p = h3.strategy("momo"); await Promise.resolve(); who = null; release();
      t("策略:請求在路上時登出 / 換帳號 → 這份不交給畫面(算讀不到)", (await p).code === "UNREACH"); }
    let n = stCalls.length; stCreds = { token: "acct-S", appSecret: null };
    t("策略:沒有 app_secret / 沒登入:不發請求,也算讀不到", (await h.strategy("momo")).code === "UNREACH" && (stCreds = null, (await h.strategy("momo")).code === "UNREACH") && stCalls.length === n);
    stCreds = { token: "acct-A", appSecret: "sa" }; stReply = new Error("offline");
    t("策略:連不上 → UNREACH,不拋", (await h.strategy("momo")).code === "UNREACH"); }
  t("main.js:cloud-strategy 走 handle()(只收自家頁面),拒絕時回 { code: UNREACH, strategy: null };preload 只多暴露 cloudStrategy 一支",
    /\n  handle\("cloud-strategy", \(_e, q\) => cloudHost\(\)\.strategy\(q && q\.name\), \{ code: "UNREACH", strategy: null \}\);/.test(mainSrc)
    && /cloudStrategy: \(name\) => ipcRenderer\.invoke\("cloud-strategy", \{ name \}\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8")));
  t("main.js:cloud-strategy-lite 同樣走 handle()、拒絕時回 UNREACH;preload 暴露 cloudStrategyLite",
    /\n  handle\("cloud-strategy-lite", \(_e, q\) => cloudHost\(\)\.strategyLite\(q && q\.name\), \{ code: "UNREACH", strategy: null \}\);/.test(mainSrc)
    && /cloudStrategyLite: \(name\) => ipcRenderer\.invoke\("cloud-strategy-lite", \{ name \}\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8")));

  /* ── 權益曲線與當日損益(總覽分頁的第三支端點)────────────────────────
     api 回的是網頁 GET /openclaw/agent/overview 那一份(包在 overview 底下);這裡對成這台電腦那一份的形狀,trade.js 換來源就能畫 */
  const ovBody = (o = {}) => ({ machine_state: "running", server_time: 130, overview: {
    curve: [{ ts: 100, equity_usdt: 1000 }, { ts: 3700, equity_usdt: 1010 }, { ts: 7300, equity_usdt: 2010 }, { ts: 10900, equity_usdt: 2030 }, { ts: "x", equity_usdt: 1 }, { ts: 5, equity_usdt: null }, null, "nope"],
    period: { start_ts: 100, end_ts: 10900, start_equity: 1000, end_equity: 2030, net_flows: 1000, pnl: null },
    today: { start_ts: 100, start_equity: 1000, net_flows: 0, pnl: 12.5 },
    currency: "USDT", anomalies: [{ ts: 7300, note: "flow_detected" }, { ts: "x", note: "flow_detected" }, null], baseline_ts: 100, unrealized_usdt: null, ...o } });
  { const r = interpretOverview({ status: 200, body: ovBody() }, "USDT");
    t("曲線:形狀對成這台電腦那一份(equity_usdt → equity、壞點濾掉、today 只留 pnl / start_equity、baseline_ts)",
      r.code === "OK" && r.curve.curve.length === 4 && r.curve.curve[0].equity === 1000 && r.curve.curve[0].ts === 100 && r.curve.currency === "USDT" && r.curve.baseline_ts === 100
      && JSON.stringify(r.curve.today) === '{"pnl":12.5,"start_equity":1000}' && !("anomalies" in r.curve));
    { const td = (x) => JSON.stringify(interpretOverview({ status: 200, body: ovBody({ today: { start_ts: 100, start_equity: 1000, net_flows: 0, pnl: 12.5, ...x } }) }, "USDT").curve.today);
      t("曲線:當日損益沒算模擬帳戶(excl_paper true)照傳;舊 api 沒帶、false、不是布林 → 跟以前一樣只有兩欄", td({ excl_paper: true }) === '{"pnl":12.5,"start_equity":1000,"excl_paper":true}' && [{}, { excl_paper: false }, { excl_paper: null }, { excl_paper: 1 }, { excl_paper: "true" }].every((x) => td(x) === '{"pnl":12.5,"start_equity":1000}'), td({ excl_paper: true })); }
    { const un = (v) => interpretOverview({ status: 200, body: ovBody({ unrealized_usdt: v }) }, "USDT").curve;   // undefined = 沒有這個欄位
      t("曲線:未實現 數字(含 0)照傳、null 照傳(畫「—」)、沒有這一欄或不是數字就不帶(不畫)", un(-3.5).unrealized === -3.5 && un(0).unrealized === 0 && "unrealized" in un(null) && un(null).unrealized === null && [undefined, "3", {}, true].every((v) => !("unrealized" in un(v)))); }
    // spec empty-no-sentences §3:now／total 照收;舊 api 沒帶、或形狀不對就不帶 total(不可以變成 0,整塊績效會消失)
    { const ov = (o) => interpretOverview({ status: 200, body: ovBody(o) }, "USDT").curve, n = ov({ total: 1, now: { ts: 11000, equity_usdt: 2040 } });
      t("曲線:now／total 照收(equity_usdt → equity);舊 api 或形狀不對 → 沒有 total 這一欄、now null", n.total === 1 && JSON.stringify(n.now) === '{"ts":11000,"equity":2040,"basis":"equity"}' && ov({ total: 0, now: null }).total === 0
        && [{}, { total: null }, { total: "2" }, { total: -1 }, { total: 1.5 }].every((o) => !("total" in ov(o))) && [{}, { now: null }, { now: { ts: 11000, equity_usdt: null } }, { now: { ts: "x", equity_usdt: 1 } }, { now: 5 }].every((o) => ov(o).now === null), JSON.stringify(n)); }
    // spec overview-perf-and-flows C-7.1(Wei 裁權益畫整段):資金異動不再換 basis 切段,記號改由組合績效那一份標
    t("曲線:權益畫整段,資金異動不換 basis(一律 equity;api 的異動清單不轉,記號讀組合績效那一份)", r.curve.curve.map((p) => p.basis).join() === "equity,equity,equity,equity");
    t("曲線:今天的損益跨過資金異動時 api 回 null → today null(畫「—」,不是 0)", interpretOverview({ status: 200, body: ovBody({ today: { start_ts: 100, start_equity: 1000, net_flows: 0, pnl: null } }) }, "USDT").curve.today === null
      && interpretOverview({ status: 200, body: ovBody({ today: null }) }, "USDT").curve.today === null);
    t("曲線:真的還沒有點 = OK + 空陣列(不是讀不到);沒有異動 = 全部同一段", (() => { const x = interpretOverview({ status: 200, body: ovBody({ curve: [], anomalies: [] }) }, "USDT"); return x.code === "OK" && x.curve.curve.length === 0; })()
      && interpretOverview({ status: 200, body: ovBody({ anomalies: [] }) }, "USDT").curve.curve.every((p) => p.basis === "equity"));
    t("曲線:計價幣跟畫面釘住的對不上(api 折不出那一幣退回別的)→ 當讀不到,不畫錯單位的數字;沒釘就照收", interpretOverview({ status: 200, body: ovBody({ currency: "TWD" }) }, "USDT").code === "UNREACH"
      && interpretOverview({ status: 200, body: ovBody({ currency: "usdt" }) }, "USDT").code === "OK" && interpretOverview({ status: 200, body: ovBody({ currency: "TWD" }) }, null).curve.currency === "TWD");
    for (const b of [{ status: 401, body: {} }, { status: 429, body: {} }, { status: 500, body: {} }, { status: 200, body: {} }, { status: 200, body: { overview: null } }, { status: 200, body: { overview: { curve: "nope" } } }, { status: 200, body: null }, null])
      t("曲線:壞回應 → UNREACH + curve null(" + (b ? b.status + "/" + JSON.stringify(b.body) : "連不上") + ")", (() => { const x = interpretOverview(b, "USDT"); return x.code === "UNREACH" && x.curve === null; })()); }
  { const ovCalls = []; let ovCreds = { token: "acct-O", appSecret: "appsec-O" }, ovReply = { status: 200, body: ovBody() };
    // 曲線那一支會等最小間隔(不是回讀不到):假的 timer 把時鐘推過去、馬上叫
    const slept = []; const ovTimer = (fn, ms) => { slept.push(ms); clock += ms; fn(); return 0; };
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => ovCreds, post: async (u, b) => { ovCalls.push({ u, b }); if (ovReply instanceof Error) throw ovReply; return ovReply; }, now: () => clock, setTimer: ovTimer, clearTimer: () => {} });
    const ask = (d, c) => { tick(EVENTS_MIN_GAP_MS); return h.overview(d, c); };
    const r0 = await h.overview(30, "USDT");
    t("曲線:POST 到契約的路徑,body 只有兩顆憑證 + days + 釘住的計價幣", ovCalls.length === 1 && ovCalls[0].u === "https://x" + OVERVIEW_ENDPOINT && JSON.stringify(Object.keys(ovCalls[0].b).sort()) === '["app_secret","currency","days","token"]'
      && ovCalls[0].b.days === 30 && ovCalls[0].b.currency === "USDT" && r0.code === "OK" && r0.curve.curve.length === 4);
    t("曲線:回應不進主行程手上那一份(snapshot / status 都沒有它);憑證不出現在回上去的東西裡", !JSON.stringify(h.snapshot()).includes("2030") && !JSON.stringify(h.status()).includes("2030") && !JSON.stringify(r0).includes("acct-O") && !JSON.stringify(r0).includes("appsec-O"));
    await ask(0); await ask(500); await ask("x"); await ask(7, "usdt"); await ask(7, "not a currency"); await ask(7, 5);
    const ds = ovCalls.slice(1).map((c) => c.b.days), cs = ovCalls.slice(1).map((c) => ("currency" in c.b ? c.b.currency : "-"));
    t("曲線:days 夾在 1–90(0 / 壞值 → 30);計價幣大寫、不像幣別代碼的不帶", ds.join() === "30,90,30,7,7,7" && cs.join() === "-,-,-,USDT,-,-");
    { const n = ovCalls.length; tick(EVENTS_MIN_GAP_MS - 1000); slept.length = 0; const r = await h.overview(30);
      t("曲線:最小間隔內再問不是回讀不到(切區間就是會 5 秒內連問兩次),而是等滿間隔再打一次", r.code === "OK" && ovCalls.length === n + 1 && slept.join() === "1000");
      slept.length = 0; tick(EVENTS_MIN_GAP_MS); await h.overview(30); t("曲線:過了最小間隔就直接打、不等", slept.length === 0 && ovCalls.length === n + 2); }
    for (const bad of [{ status: 401, body: {} }, { status: 429, body: {} }, { status: 500, body: {} }, { status: 200, body: {} }, new Error("offline")]) {
      ovReply = bad; const r = await ask(30);
      t("曲線:讀不到 → UNREACH(不是空曲線),不拋(" + (bad instanceof Error ? "連不上" : bad.status + "/" + JSON.stringify(bad.body)) + ")", r.code === "UNREACH" && r.curve === null); }
    ovReply = { status: 200, body: ovBody() };
    { let release; const gate = new Promise((r) => { release = r; }); let c2 = 0;
      const days2 = [];
      const h2 = createCloudHost({ apiBase: "https://x", getCreds: () => ovCreds, post: async (_u, b) => { c2++; days2.push(b.days); await gate; return { status: 200, body: ovBody() }; }, now: () => clock, setTimer: ovTimer, clearTimer: () => {} });
      const a = h2.overview(30), b2 = h2.overview(30), c3 = h2.overview(7); const oneSoFar = c2 === 1;   // 三個呼叫只有一個出門(第三個在排隊)
      release(); const [ra, rb] = [await a, await b2];
      t("曲線:同一個區間在途時共用同一個請求(只打一次)", oneSoFar && ra === rb && ra.code === "OK");
      const rc = await c3;
      t("曲線:不同區間排在在途那份後面、自己打自己的(每一份都是自己那個區間的)", rc.code === "OK" && rc !== ra && c2 === 2 && days2.join() === "30,7");
      tick(EVENTS_MIN_GAP_MS); t("曲線:在途那一份結束後,下一次問得動(inflight 有清掉)", (await h2.overview(30)).code === "OK" && c2 === 3); }
    { let release; const gate = new Promise((r) => { release = r; }); let who = { token: "acct-A", appSecret: "sa" };
      const h3 = createCloudHost({ apiBase: "https://x", getCreds: () => who, post: async () => { await gate; return { status: 200, body: ovBody() }; }, now: () => clock, setTimer: ovTimer, clearTimer: () => {} });
      const p = h3.overview(30); await Promise.resolve(); who = null; release();
      t("曲線:請求在路上時登出 / 換帳號 → 這份不交給畫面(算讀不到)", (await p).code === "UNREACH" && (await p).curve === null); }
    { const n = ovCalls.length; ovCreds = { token: "acct-O", appSecret: null }; tick(EVENTS_MIN_GAP_MS);
      const a = await h.overview(30); ovCreds = null; tick(EVENTS_MIN_GAP_MS); const b2 = await h.overview(30);
      t("曲線:沒有 app_secret / 沒登入:不發請求,也算讀不到", a.code === "UNREACH" && b2.code === "UNREACH" && ovCalls.length === n); }
    // 事件與曲線各自的節流桶:曲線剛打過不擋事件(總覽一次載入要兩支一起問)
    { ovCreds = { token: "acct-O", appSecret: "appsec-O" }; tick(EVENTS_MIN_GAP_MS); const n = ovCalls.length;
      const a = await h.overview(30); ovReply = { status: 200, body: evBody() }; const e = await h.events(30);
      t("曲線與事件各自節流,一起問不互相擋", a.code === "OK" && e.code === "OK" && ovCalls.length === n + 2); } }
  /* ── 組合績效(總覽分頁的第四支端點)── 網頁 GET /openclaw/agent/performance 那一份包在 performance 底下 */
  const pfBody = (o = {}) => ({ machine_state: "running", server_time: 130, performance: {
    metrics: { cumulative_return: { value: 0.12, status: "ok" }, max_drawdown: { value: 0.06, status: "ok", window_days: 12 }, annual_return: { value: null, status: "accumulating", reason: "insufficient_time" },
      volatility: { value: 0.4, status: "estimate", reason: "insufficient_time", sample_hours: 30.7 }, sharpe: { value: "x", status: "weird", reason: 7 }, trade_count: { value: 5, status: "ok" } },
    pnl_curve: [{ ts: 200, pnl_usdt: 10 }, { ts: 100, pnl_usdt: 0 }, { ts: 150, pnl_usdt: null }, { ts: "x", pnl_usdt: 1 }, null], currency: "USDT", baseline_ts: 100, ...o } });
  { const r = interpretPerformance({ status: 200, body: pfBody() }, "USDT");
    t("績效:六格逐格驗型別(value 非有限數 → null、status 不認得 → accumulating、reason 只留字串、window_days / sample_hours 帶著)、pnl_curve 排序且 null 點照留",
      r.code === "OK" && r.perf.metrics.cumulative_return.value === 0.12 && r.perf.metrics.max_drawdown.window_days === 12 && r.perf.metrics.annual_return.value === null && r.perf.metrics.annual_return.reason === "insufficient_time"
      && r.perf.metrics.volatility.status === "estimate" && r.perf.metrics.volatility.sample_hours === 30.7 && r.perf.metrics.sharpe.status === "accumulating" && r.perf.metrics.sharpe.value === null && !("reason" in r.perf.metrics.sharpe)
      && r.perf.metrics.trade_count.value === 5 && JSON.stringify(r.perf.pnl_curve) === '[{"ts":100,"pnl":0},{"ts":150,"pnl":null},{"ts":200,"pnl":10}]' && r.perf.currency === "USDT" && r.perf.baseline_ts === 100);
    t("績效:缺一格也給空格(accumulating、value null),畫面照畫六格", (() => { const b = pfBody(); delete b.performance.metrics.sharpe; const x = interpretPerformance({ status: 200, body: b }, "USDT"); return x.code === "OK" && x.perf.metrics.sharpe.status === "accumulating" && x.perf.metrics.sharpe.value === null; })());
    t("績效:計價幣對不上 → 讀不到;沒釘就照收", interpretPerformance({ status: 200, body: pfBody({ currency: "TWD" }) }, "USDT").code === "UNREACH" && interpretPerformance({ status: 200, body: pfBody({ currency: "TWD" }) }, null).perf.currency === "TWD");
    for (const b of [{ status: 401, body: {} }, { status: 429, body: {} }, { status: 500, body: {} }, { status: 200, body: {} }, { status: 200, body: { performance: null } }, { status: 200, body: { performance: { metrics: {} } } }, { status: 200, body: { performance: { metrics: "x", pnl_curve: [] } } }, null])
      t("績效:壞回應 → UNREACH + perf null(" + (b ? b.status + "/" + JSON.stringify(b.body) : "連不上") + ")", (() => { const x = interpretPerformance(b, "USDT"); return x.code === "UNREACH" && x.perf === null; })()); }
  /* ── 0.2.4 總覽改版(spec overview-perf-and-flows A-3、B-5.1):新指標、回撤圖、月／年報酬、異動清單、出入金表都過同一份白名單 ── */
  const FLOW_ROW = (o = {}) => ({ id: "president:2026-12-10:0", day: "2026-12-10", ts: 1765360800, venue: "president", currency: "TWD", type: "out", source: "detected",
    amount: -2801313, mark_amount: null, mark_direction: null, adjusted: "none", pending: false, markable: true, unmarkable_reason: null, blocked_by: null,
    effective: false, undoable: false, stale_reason: null, ...o });
  const pfNew = (o = {}) => pfBody({ metrics: { ...pfBody().performance.metrics,
      cumulative_return: { value: 0.12, status: "ok", excluded_anomalies: 2 }, current_drawdown: { value: 0.03, status: "ok", days: 4 },
      longest_drawdown_days: { value: 18, status: "ok" }, sortino: { value: null, status: "accumulating", reason: "zero_downside", window_days: 40 },
      calmar: { value: 1.5, status: "ok", window_days: 40 }, win_day_ratio: { value: 0.55, status: "ok", wins: 11, days: 20 },
      best_day: { value: 0.04, status: "ok", day: "2026-12-01" }, worst_day: { value: -0.03, status: "ok", day: "2026-12-02" } },
    drawdown_curve: [{ ts: 300, drawdown: 0.02 }, { ts: 100, drawdown: 0 }, { ts: 200, drawdown: 1.5 }, { ts: "x", drawdown: 0.1 }, { ts: 400, drawdown: null }],
    monthly_returns: [{ year: 2026, month: 11, value: 0.01 }, { year: 2026, month: 13, value: 0.1 }, { year: 1800, month: 1, value: 0.1 }, { year: 2026, month: 12, value: "x" }],
    yearly_returns: [{ year: 2026, value: 0.02 }, { year: "2025", value: 0.1 }],
    anomalies: [{ ts: 300, day: "2026-12-10", venue: "president", amount: -5, currency: "TWD", detected_as: "flow_detected" }, { ts: 200, day: "bad", venue: "BAD!", amount: null, currency: "twd", detected_as: "venue_change" }],
    flows: [FLOW_ROW(), FLOW_ROW({ id: "binance:2026-12-09:1", venue: "binance", source: "exchange", type: "in", amount: 100, currency: "USDT", markable: false, unmarkable_reason: "auto_flows" }),
      FLOW_ROW({ id: "x", venue: "president" }), FLOW_ROW({ type: "weird" }), FLOW_ROW({ source: "nope" }), FLOW_ROW({ venue: "<b>" }), null,
      FLOW_ROW({ id: "president:2026-12-11:0", day: "2026-12-11", type: "unknown", amount: null, adjusted: "bogus", unmarkable_reason: "nope", blocked_by: "A B", stale_reason: "x", pending: "yes" })],
    since: "2026-09-06", markable_from: "2026-09-12", markable_to: "2026-12-17", markable_venues: ["president", "BAD", 3], ...o });
  { const r = interpretPerformance({ status: 200, body: pfNew() }, "USDT"), m = r.perf.metrics;
    t("績效(0.2.4):七個新指標也逐格驗型別;excluded_anomalies／days／wins 只收非負整數",
      r.code === "OK" && m.cumulative_return.excluded_anomalies === 2 && m.current_drawdown.days === 4 && m.longest_drawdown_days.value === 18 && m.sortino.reason === "zero_downside" && m.sortino.window_days === 40
      && m.calmar.value === 1.5 && m.win_day_ratio.wins === 11 && m.win_day_ratio.days === 20 && m.best_day.value === 0.04 && m.worst_day.value === -0.03 && !("day" in m.best_day));
    t("績效(0.2.4):回撤曲線排序、壞點丟、值夾在 0–1;月報酬月份 1–12、年份合理;年報酬年份要整數",
      JSON.stringify(r.perf.drawdown_curve) === '[{"ts":100,"drawdown":0},{"ts":200,"drawdown":1},{"ts":300,"drawdown":0.02}]'
      && JSON.stringify(r.perf.monthly_returns) === '[{"year":2026,"month":11,"value":0.01}]' && JSON.stringify(r.perf.yearly_returns) === '[{"year":2026,"value":0.02}]');
    t("績效(0.2.4):異動清單排序;day／venue／currency 不合字元集給 null(不丟整列,記號照畫)",
      r.perf.anomalies.length === 2 && r.perf.anomalies[0].ts === 200 && r.perf.anomalies[0].venue === null && r.perf.anomalies[0].day === null && r.perf.anomalies[0].currency === null && r.perf.anomalies[0].detected_as === "venue_change"
      && r.perf.anomalies[1].venue === "president" && r.perf.anomalies[1].currency === "TWD");
    const f = r.perf.flows;
    t("出入金表:id／day／venue／type／source 不合的整列丟;認得的 type 含 api 的 unknown;旗標只收 true、原因只收那六個、stale_reason 只收 changed",
      f.length === 3 && f[0].id === "president:2026-12-10:0" && f[1].source === "exchange" && f[2].type === "unknown" && f[2].amount === null && f[2].adjusted === "none" && f[2].unmarkable_reason === null
      && f[2].blocked_by === null && f[2].stale_reason === null && f[2].pending === false && f[0].markable === true && f[1].unmarkable_reason === "auto_flows");
    t("出入金表:頂層 since／可調範圍只收日期、markable_venues 只留合字元集的", r.perf.since === "2026-09-06" && r.perf.markable_from === "2026-09-12" && r.perf.markable_to === "2026-12-17" && JSON.stringify(r.perf.markable_venues) === '["president"]');
    t("出入金表:舊 api 沒給 flows → null(畫面退回讀 anomalies 畫唯讀記號,不是空表)", interpretPerformance({ status: 200, body: pfBody() }, "USDT").perf.flows === null); }
  t("寫入回應:200 ok → ok;錯誤碼原樣、blocked_by 只收所代號;429 → RATE_LIMITED;連不上 → OFFLINE;怪碼 → FAIL",
    interpretFlowWrite({ status: 200, body: { ok: true, venue: "president" } }).ok === true
    && JSON.stringify(interpretFlowWrite({ status: 422, body: { error_code: "OTHER_VENUE_LOCKED", blocked_by: "paper" } })) === '{"ok":false,"code":"OTHER_VENUE_LOCKED","blocked_by":"paper"}'
    && interpretFlowWrite({ status: 422, body: { error_code: "AMOUNT_TOO_LARGE", blocked_by: "<x>" } }).blocked_by === undefined
    && interpretFlowWrite({ status: 429, body: {} }).code === "RATE_LIMITED" && interpretFlowWrite(null).code === "OFFLINE" && interpretFlowWrite({ status: 500, body: { error_code: "bad code!" } }).code === "FAIL"
    && interpretFlowWrite({ status: 200, body: { ok: "yes" } }).ok === false);
  t("寫入 body:主行程再驗一次(所、日、kind、方向、金額;not_flow 不帶金額;unmark 只有所與日;local 的 since 非負有限數)",
    JSON.stringify(flowBody("cloud", "mark", { venue: "president", day: "2026-12-10", kind: "flow", direction: "out", amount: 3e6, junk: 1 })) === '{"venue":"president","day":"2026-12-10","kind":"flow","direction":"out","amount":3000000}'
    && JSON.stringify(flowBody("cloud", "mark", { venue: "president", day: "2026-12-10", kind: "not_flow", direction: "out", amount: 5 })) === '{"venue":"president","day":"2026-12-10","kind":"not_flow"}'
    && JSON.stringify(flowBody("local", "unmark", { venue: "president", day: "2026-12-10", since: 1700000000, kind: "flow" })) === '{"venue":"president","day":"2026-12-10","since":1700000000}'
    && [{ venue: "Pres", day: "2026-12-10", kind: "not_flow" }, { venue: "president", day: "12/10", kind: "not_flow" }, { venue: "president", day: "2026-12-10", kind: "other" },
      { venue: "president", day: "2026-12-10", kind: "flow", direction: "out", amount: 0 }, { venue: "president", day: "2026-12-10", kind: "flow", direction: "out", amount: 1e12 },
      { venue: "president", day: "2026-12-10", kind: "flow", direction: "x", amount: 5 }, { venue: "president", day: "2026-12-10", kind: "flow", direction: "in", amount: NaN }].every((q) => flowBody("cloud", "mark", q) === null)
    && flowBody("local", "mark", { venue: "president", day: "2026-12-10", kind: "not_flow", since: -1 }) === null && flowBody("cloud", "delete", { venue: "president", day: "2026-12-10" }) === null && flowBody("team", "mark", {}) === null
    // 稽核 S-P3-1:原型上的鍵不能拼出別的網址
    && [["constructor", "name"], ["__proto__", "mark"], ["cloud", "constructor"], ["local", "hasOwnProperty"]].every(([a, b]) => flowBody(a, b, { venue: "president", day: "2026-12-10", kind: "not_flow" }) === null));
  { const calls = []; let creds = { token: "acct-L", appSecret: "appsec-L" }, reply = { status: 200, body: pfNew() }, dev = "0123456789abcdef0123456789abcdef";
    const lt = (fn, ms) => { clock += ms; fn(); return 0; };
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => creds, device: () => dev, post: async (u, b) => { calls.push({ u, b }); if (reply instanceof Error) throw reply; return reply; }, now: () => clock, setTimer: lt, clearTimer: () => {} });
    tick(EVENTS_MIN_GAP_MS); const r0 = await h.localPerformance({ days: "all", currency: "twd", venue: "president", since: 1700000000.5, device: "ffffffffffffffffffffffffffffffff" });
    t("這台電腦的績效:POST /local/performance;device 用主行程算的(不收 renderer 給的)、venue／since／\"all\"／計價幣照帶",
      calls.length === 1 && calls[0].u === "https://x" + LOCAL_PERFORMANCE_ENDPOINT && calls[0].b.device === dev && calls[0].b.venue === "president" && calls[0].b.since === 1700000000.5
      && calls[0].b.days === "all" && calls[0].b.currency === "TWD" && JSON.stringify(Object.keys(calls[0].b).sort()) === '["app_secret","currency","days","device","since","token","venue"]' && r0.code === "UNREACH");
    reply = { status: 200, body: pfNew({ currency: "TWD" }) }; tick(EVENTS_MIN_GAP_MS);
    t("這台電腦的績效:計價幣對得上 → OK", (await h.localPerformance({ days: 30, currency: "TWD", venue: "president" })).code === "OK" && !("since" in calls[1].b) && calls[1].b.days === 30);
    const n = calls.length;
    const bad = [await h.localPerformance({ days: 30, venue: "president" }), await h.localPerformance({ days: 30, currency: "TWD", venue: "Pres!" }), await h.localPerformance(null)];
    dev = null; const noDev = await h.localPerformance({ days: 30, currency: "TWD", venue: "president" }); dev = "0123456789abcdef0123456789abcdef";
    t("這台電腦的績效:缺計價幣(api 會 400)、venue 不合、沒有裝置代號 → 不打、算讀不到", bad.concat([noDev]).every((x) => x.code === "UNREACH") && calls.length === n);
    tick(EVENTS_MIN_GAP_MS); await h.performance("all", "USDT"); await h.overview("all", "USDT");
    t("「全部」:績效端點送字串 all;曲線端點不認 all,照舊夾(壞值 → 30)", calls[n].b.days === "all" && calls[n + 1].b.days === 30);
    reply = { status: 200, body: { machine: { state: "running" }, portfolio: { config: {} }, portfolio_stale: false, strategies_summary: [] } }; tick(MIN_GAP_MS); await h.refresh(true);   // 畫面手上有一份:自己的主機
    calls.length = 0; reply = { status: 422, body: { error_code: "OTHER_VENUE_LOCKED", blocked_by: "paper" } };
    const w1 = await h.flowWrite("local", "mark", { venue: "president", day: "2026-12-10", kind: "flow", direction: "out", amount: 5, since: 1700000000, device: "evil" });
    t("寫入:local 打 /local/flow_mark、帶主行程的 device 與 since;錯誤碼回給畫面", calls.length === 1 && calls[0].u === "https://x" + FLOW_ENDPOINTS.local.mark && calls[0].b.device === dev && calls[0].b.since === 1700000000
      && w1.code === "OTHER_VENUE_LOCKED" && w1.blocked_by === "paper");
    reply = { status: 200, body: { ok: true } };
    const w2 = await h.flowWrite("cloud", "unmark", { venue: "president", day: "2026-12-10" });
    t("寫入:cloud 撤銷打 /cloud/flow_unmark,不帶 device", calls[1].u === "https://x" + FLOW_ENDPOINTS.cloud.unmark && !("device" in calls[1].b) && w2.ok === true);
    t("寫入:cloud 帶畫面以為的那台(host_owner),這台電腦那一側不帶", calls[1].b.host_owner === "self" && !("host_owner" in calls[0].b));
    const w3 = await h.flowWrite("cloud", "mark", { venue: "president", day: "bad" }); creds = null; const w4 = await h.flowWrite("cloud", "unmark", { venue: "president", day: "2026-12-10" });
    t("寫入:body 不合 → BAD_REQUEST、沒登入 → NO_LOGIN,都不打", w3.code === "BAD_REQUEST" && w4.code === "NO_LOGIN" && calls.length === 2); }
  t("main.js:local-performance／flow-write 走 handle();cloud host 的 device 用 mobileview 的裝置代號;preload 暴露兩支",
    /\n  handle\("local-performance", \(_e, q\) => cloudHost\(\)\.localPerformance\(q && typeof q === "object" \? q : \{\}\), \{ code: "UNREACH", perf: null \}\);/.test(mainSrc)
    && /\n  handle\("flow-write", \(_e, side, op, q, owner\) => \(side === "cloud" && !cloudHost\(\)\.isOwner\(owner\) \? lostOwner\(\{ ok: false, code: "OWNER_CHANGED" \}\) : cloudHost\(\)\.flowWrite\(side, op, q\)\.then\(\(r\) => \(r\.code === "OWNER_CHANGED" \? lostOwner\(r\) : r\)\)\), \{ ok: false, code: "FAIL" \}\);/.test(mainSrc)
    && /device: \(\) => require\("\.\/mobileview"\)\.deviceOf\(tm\(\)\.installId\(\)\),/.test(mainSrc)
    && /localPerformance: \(q\) => ipcRenderer\.invoke\("local-performance", q\),/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8"))
    && /flowWrite: \(side, op, q, owner\) => ipcRenderer\.invoke\("flow-write", side, op, q, owner\),/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8")));
  { const pfCalls = []; let pfCreds = { token: "acct-P", appSecret: "appsec-P" }, pfReply = { status: 200, body: pfBody() };
    const slept = []; const pfTimer = (fn, ms) => { slept.push(ms); clock += ms; fn(); return 0; };
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => pfCreds, post: async (u, b) => { pfCalls.push({ u, b }); if (pfReply instanceof Error) throw pfReply; return pfReply; }, now: () => clock, setTimer: pfTimer, clearTimer: () => {} });
    tick(EVENTS_MIN_GAP_MS); const r0 = await h.performance(7, "USDT");
    t("績效:POST 到契約的路徑,body 只有兩顆憑證 + days + 釘住的計價幣", pfCalls.length === 1 && pfCalls[0].u === "https://x" + PERFORMANCE_ENDPOINT && JSON.stringify(Object.keys(pfCalls[0].b).sort()) === '["app_secret","currency","days","token"]' && pfCalls[0].b.days === 7 && r0.code === "OK");
    t("績效:回應不進主行程手上那一份;憑證不出現在回上去的東西裡", !JSON.stringify(h.snapshot()).includes("0.12") && !JSON.stringify(h.status()).includes("0.12") && !JSON.stringify(r0).includes("acct-P") && !JSON.stringify(r0).includes("appsec-P"));
    // 跟權益曲線各自一份在途 / 節流(同一個 readDetail 做法):曲線剛打過不擋績效,績效自己的最小間隔照等
    { const n = pfCalls.length; pfReply = { status: 200, body: ovBody() }; const o = await h.overview(7, "USDT"); pfReply = { status: 200, body: pfBody() }; slept.length = 0; const p = await h.performance(7, "USDT");
      t("績效與曲線各自節流:曲線剛打過,績效不被擋、但自己等滿間隔", o.code === "OK" && p.code === "OK" && pfCalls.length === n + 2 && slept.join() === String(EVENTS_MIN_GAP_MS)); }
    // 換帳號那一刻上一個人的請求還沒回來:新的人自己打一趟,不共用上一個人那一支(共用的話主行程會因為換了人回讀不到,要等 60 秒)
    { let who = { token: "acct-A", appSecret: "a" }, go = []; const sent = [];
      const x = createCloudHost({ apiBase: "https://x", getCreds: () => who, post: (u, b) => { sent.push(b.token); return b.token === "acct-A" ? new Promise((r) => go.push(r)) : Promise.resolve({ status: 200, body: ovBody() }); }, now: () => clock, setTimer: pfTimer, clearTimer: () => {} });
      tick(EVENTS_MIN_GAP_MS); const a1 = x.overview(7, "USDT"), a2 = x.overview(7, "USDT"); who = { token: "acct-B", appSecret: "b" }; x.reset(); const b1 = x.overview(7, "USDT");
      await new Promise((r) => setImmediate(r)); go.forEach((f) => f({ status: 200, body: ovBody() })); const [ra, , rb] = await Promise.all([a1, a2, b1]);
      t("換帳號:上一個人還在途時,新的人自己打一趟、讀得到;上一個人那一支照舊回讀不到、同一個人才共用", sent.join() === "acct-A,acct-B" && rb.code === "OK" && ra.code === "UNREACH", JSON.stringify([sent, ra.code, rb.code])); }
    for (const bad of [{ status: 401, body: {} }, { status: 500, body: {} }, new Error("offline")]) { pfReply = bad; tick(EVENTS_MIN_GAP_MS); const r = await h.performance(7, "USDT");
      t("績效:讀不到 → UNREACH(不是空的六格),不拋(" + (bad instanceof Error ? "連不上" : bad.status) + ")", r.code === "UNREACH" && r.perf === null); }
    pfReply = { status: 200, body: pfBody() };
    { const n = pfCalls.length; pfCreds = null; tick(EVENTS_MIN_GAP_MS); t("績效:沒登入不發請求,也算讀不到", (await h.performance(7)).code === "UNREACH" && pfCalls.length === n); } }
  t("main.js:cloud-performance 走 handle()(只收自家頁面),拒絕時回 { code: UNREACH, perf: null };preload 多暴露 cloudPerformance 一支",
    /\n  handle\("cloud-performance", \(_e, q\) => cloudHost\(\)\.performance\(q && q\.days, q && q\.currency\), \{ code: "UNREACH", perf: null \}\);/.test(mainSrc)
    && /cloudPerformance: \(q\) => ipcRenderer\.invoke\("cloud-performance", q\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8")));
  t("main.js:cloud-overview 走 handle()(只收自家頁面),拒絕時回 { code: UNREACH, curve: null };preload 多暴露 cloudOverview 一支",
    /\n  handle\("cloud-overview", \(_e, q\) => cloudHost\(\)\.overview\(q && q\.days, q && q\.currency\), \{ code: "UNREACH", curve: null \}\);/.test(mainSrc)
    && /cloudOverview: \(q\) => ipcRenderer\.invoke\("cloud-overview", q\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8")));

  { // 版本變了要推給畫面(關於那一行要跟上主機回報的版本)
    let rep = { status: 200, body: body({ config_version: "1.1.80" }) }, seen = [], ck = 5e6;
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "u", appSecret: "s" }), post: async () => rep,
      onChange: (s) => seen.push(s.config_version), now: () => ck, setTimer: () => 0, clearTimer: () => {} });
    await h.refresh(true); ck += MIN_GAP_MS;
    rep = { status: 200, body: body({ config_version: "1.1.83" }) };
    await h.refresh(true);
    t("config_version 變了就推(不等 60 秒那一輪)", seen.join(",") === "1.1.80,1.1.83", seen.join(",")); }

  { // config_supports_wf:api 同 web 的三態,只收布林(其餘 → null = 不知道、不擋);翻面也要推(樣本外驗證分頁的落後態跟著換)
    let rep = { status: 200, body: body({}) }, seen = [], ck = 5e6;
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "u", appSecret: "s" }), post: async () => rep,
      onChange: (s) => seen.push(s.config_supports_wf), now: () => ck, setTimer: () => 0, clearTimer: () => {} });
    await h.refresh(true); ck += MIN_GAP_MS;
    rep = { status: 200, body: body({ config_supports_wf: false }) };
    await h.refresh(true); ck += MIN_GAP_MS;
    rep = { status: 200, body: body({ config_supports_wf: "yes" }) };
    await h.refresh(true);
    t("config_supports_wf:缺 → null、false 照交、不是布林 → null;每次翻面都推", JSON.stringify(seen) === "[null,false,null]", JSON.stringify(seen)); }
  { // Hyperliquid 的兩欄:主機夠不夠新只認 true;對這個人開放了沒是三態。更新完、開放了都要馬上推,連接框才會跟著換
    let rep = { status: 200, body: body({}) }, seen = [], ck = 5e6;
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "u", appSecret: "s" }), post: async () => rep,
      onChange: (s) => seen.push([s.config_supports_hyperliquid, s.hyperliquid_open]), now: () => ck, setTimer: () => 0, clearTimer: () => {} });
    for (const f of [{}, { config_supports_hyperliquid: false, hyperliquid_open: false }, { config_supports_hyperliquid: false, hyperliquid_open: true }, { config_supports_hyperliquid: true, hyperliquid_open: true }, { config_supports_hyperliquid: "yes", hyperliquid_open: "yes" }]) {
      rep = { status: 200, body: body(f) }; await h.refresh(true); ck += MIN_GAP_MS; }
    t("Hyperliquid 主機夠新、開放了沒:形狀不對不算,每次翻面都推", JSON.stringify(seen) === "[[false,null],[false,false],[false,true],[true,true],[false,null]]", JSON.stringify(seen)); }

  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
