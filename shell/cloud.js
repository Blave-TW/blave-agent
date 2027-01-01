// Blave 電腦版 — 雲端宿主(主行程用)。線 B 第一刀:讀用戶雲端主機的狀態,**唯讀**。
// 契約:blave-canon output/backend/2026-09-21-desktop-cloud-state-contract.md
//
// 為什麼長這樣:
//   - 雲端主機回報的那一包跟本機的 state/local_status.json 是同一支 build_report() 的輸出,所以 status() 回的形狀
//     刻意跟 daemon.js 的 status() 一樣({ alive, report, … }):renderer 的 trade.js 換一個來源就能畫,不必認得兩種資料。
//   - 兩顆憑證(帳號 token + app_secret)只在主行程:帳號 token 會進 agent 的環境,單獨拿它讀不到部位與權益——
//     這是硬要求。所以這個檔**不把憑證交給任何人**:不進 renderer、不進子行程的環境、不寫檔、不 log。
//   - 雲端來的字串是雲端那台機器上的策略碼寫得進去的東西:一律當成不可信輸入,這裡原樣往上交,renderer 只能用 textContent 畫。
//     回應也**不落地**(不寫 workspace、不寫 userData):agent 讀得到 workspace,落地就等於把部位交給它。
//   - 停機的主機會留著 24 小時的舊快取:alive 只在「主機運行中而且回報夠新」時為真,否則舊快取會被畫成下單中。
//
// 這個檔不 require electron;HTTP 由呼叫端注入(測試用假的)。
const whoOf = (c) => (c && c.token ? c.who || c.token : null);   // = tokenrotate.js 的 whoOf;抄一行是因為這個檔不 require 任何東西
const ENDPOINT = "/oauth/desktop/cloud/state";
// 帳號偏好(agent_user_prefs:側欄順序／旗標、資料夾、主要市場):電腦版的帳號 token 進不了網頁的 cookie 路由,走 desktop 這一支。不寫 base_currency
const PREFS_ENDPOINT = "/oauth/desktop/cloud/prefs";
const EVENTS_ENDPOINT = "/oauth/desktop/cloud/events";
const STRATEGY_ENDPOINT = "/oauth/desktop/cloud/strategy";
const OVERVIEW_ENDPOINT = "/oauth/desktop/cloud/overview";
const PERFORMANCE_ENDPOINT = "/oauth/desktop/cloud/performance";
// 「這台電腦」側的組合績效與兩側的手動調整出入金(spec overview-perf-and-flows A-4、B-7)
const LOCAL_PERFORMANCE_ENDPOINT = "/oauth/desktop/local/performance";
const FLOW_ENDPOINTS = { cloud: { mark: "/oauth/desktop/cloud/flow_mark", unmark: "/oauth/desktop/cloud/flow_unmark" },
  local: { mark: "/oauth/desktop/local/flow_mark", unmark: "/oauth/desktop/local/flow_unmark" } };
// 報告(spec-desktop-0.1.6 §1.1):清單與本體兩支新端點(形狀照 /cloud/strategy),圖片走既有的 strategy_image
const REPORTS_ENDPOINT = "/oauth/desktop/cloud/reports";
const REPORT_ENDPOINT = "/oauth/desktop/cloud/report";
const IMAGE_ENDPOINT = "/oauth/desktop/cloud/strategy_image";
const VERSION_ENDPOINT = "/oauth/desktop/cloud/version";
// 完整歷史的回測圖表(進出場分頁往左補):回應是網頁 /openclaw/agent/chart_data/<name>/… 的原樣,沒有 machine_state 外層
const CHART_ENDPOINT = "/oauth/desktop/cloud/chart_data";
const CHART_MAX_CHUNKS = 50;   // = api agent_chart_data.MAX_CHUNKS
const VERSION_NAME_RE = /^[A-Za-z0-9_-]{1,128}$/;   // canon strategy-versions §9b(api agent_strategy_versions._NAME_RE 同一條)
const EVENTS_MAX = 500;
const REPORTS_MAX = 200, REPORT_TITLE_MAX = 200, REPORT_TYPE_MAX = 32;
const REPORT_ID_RE = /^[A-Za-z0-9_-]{1,64}$/, IMAGE_HASH_RE = /^[0-9a-f]{64}$/;
const IMAGE_MIMES = ["image/png", "image/jpeg", "image/webp", "image/gif"];
const IMAGE_B64_MAX = Math.ceil((2 * 1024 * 1024) / 3) * 4;   // 單張 ≤ 2 MB(api 的 IMG_MAX_BYTES)的 base64 長度
const REPORTS_UNREACHABLE = () => ({ code: "UNREACH", reports: [] });
const REPORT_UNREACHABLE = () => ({ code: "UNREACH", report: null });
const IMAGE_UNREACHABLE = () => ({ code: "UNREACH", image: null });
const UNREACHABLE = () => ({ code: "UNREACH", events: [] });
const STRATEGY_UNREACHABLE = () => ({ code: "UNREACH", strategy: null });
const OVERVIEW_UNREACHABLE = () => ({ code: "UNREACH", curve: null });
const PERF_UNREACHABLE = () => ({ code: "UNREACH", perf: null });
const METRIC_KEYS = ["cumulative_return", "max_drawdown", "annual_return", "volatility", "sharpe", "trade_count",
  "current_drawdown", "longest_drawdown_days", "sortino", "calmar", "win_day_ratio", "best_day", "worst_day"];
// 指標格上畫面會讀的整數欄(excluded_anomalies = 累積報酬跳過的異動次數、days = 目前回撤離高點幾天／獲利日比例的分母、wins = 分子)
const METRIC_INTS = ["excluded_anomalies", "days", "wins"];
const VENUE_RE = /^[a-z0-9_]{1,32}$/;   // = api agent_overview._VENUE_RE
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/, CCY_RE = /^[A-Z]{2,8}$/, DEVICE_RE = /^[0-9a-f]{32}$/;
const FLOW_ID_RE = /^[a-z0-9_]{1,32}:\d{4}-\d{2}-\d{2}:\d{1,4}$/;
const FLOW_TYPES = ["in", "out", "not_flow", "venue_change", "unknown"], FLOW_SOURCES = ["exchange", "detected", "manual"];
const FLOW_REASONS = ["auto_flows", "paper", "venue_change", "out_of_range", "no_amount", "other_venue"];
const FLOWS_MAX = 1000, SERIES_MAX = 20000;
const FLOW_AMOUNT_MAX = 1e12;   // = api flow_marks.MAX_AMOUNT
const METRIC_STATUS = ["ok", "estimate", "accumulating"];
const EVENTS_MIN_GAP_MS = 5 * 1000;
const POLL_FOREGROUND_MS = 15 * 1000, POLL_BACKGROUND_MS = 60 * 1000, BACKOFF_MS = 60 * 1000, MIN_GAP_MS = 5 * 1000;
const MACHINE_STATES = ["none", "starting", "running", "stopped"];

/* 回應 → 畫面用的狀態(純函式)。code:
     OK | NO_LOGIN(沒登入 Blave)| NO_APP_SECRET(舊登入,要重新登入)| REVOKED(憑證被撤銷)| RATE_LIMITED | OFFLINE | BAD_RESPONSE */
// 側欄順序、旗標、資料夾歸屬各收幾筆:= api openclaw/agent_strategies.py `_STRAT_ORDER_MAX`(tests/check_web_desktop_parity.js 釘著)
const PREF_ROWS_MAX = 1000;
// 側欄偏好的清法(狀態信封讀進來、寫回後補進 snapshot 共用):名字非空字串、旗標 1–6 的整數、各 ≤PREF_ROWS_MAX
const prefOrder = (v) => (Array.isArray(v) ? v.filter((n) => typeof n === "string" && n).slice(0, PREF_ROWS_MAX) : []);
const prefFlags = (v) => (v && typeof v === "object" && !Array.isArray(v)
  ? Object.fromEntries(Object.entries(v).filter(([, x]) => Number.isInteger(x) && x >= 1 && x <= 6).slice(0, PREF_ROWS_MAX)) : {});
/* 側欄策略資料夾 strat_groups(spec strategy-sidebar-folders §3、§10):權威是 api,這裡只驗形狀——emoji 是 null 或 ≤8 個 UTF-16 單位,
   不比對 72 個的清單(api 放寬清單時舊版照收、原樣送回,不改壞別人的資料)。api 還沒回這個 key = 空結構 */
const PREF_GROUP_ID_RE = /^f[0-9a-z]{6,12}$/;
const prefEmoji = (e) => (typeof e === "string" && e && e.length <= 8 ? e : null);
function prefGroups(v) {
  const out = { v: 1, folders: [], map: {} };
  if (!v || typeof v !== "object" || Array.isArray(v)) return out;
  const ids = new Set();
  for (const f of Array.isArray(v.folders) ? v.folders : []) {
    if (out.folders.length >= 20) break;
    if (!f || typeof f !== "object" || typeof f.id !== "string" || !PREF_GROUP_ID_RE.test(f.id) || ids.has(f.id)) continue;
    if (typeof f.name !== "string" || !f.name.trim() || [...f.name].length > 20) continue;
    ids.add(f.id); out.folders.push({ id: f.id, name: f.name, emoji: prefEmoji(f.emoji) });
  }
  const m = v.map && typeof v.map === "object" && !Array.isArray(v.map) ? v.map : {};
  for (const [k, id] of Object.entries(m).filter(([k, id]) => k && k.length <= 200 && typeof id === "string" && ids.has(id)).slice(0, PREF_ROWS_MAX)) out.map[k] = id;
  return out;
}
// 寫回前的形狀檢查(sendStratPrefs):不清洗、只判送不送——送出的值必須跟 renderer 手上那份一模一樣
function groupsShapeOk(g) {
  if (!g || typeof g !== "object" || Array.isArray(g) || (g.v !== undefined && g.v !== 1)) return false;
  if (!Array.isArray(g.folders) || g.folders.length > 20) return false;
  if (!g.folders.every((f) => f && typeof f === "object" && typeof f.id === "string" && typeof f.name === "string" && (f.emoji === null || prefEmoji(f.emoji) === f.emoji))) return false;
  const m = g.map;
  return !!m && typeof m === "object" && !Array.isArray(m) && Object.keys(m).length <= PREF_ROWS_MAX && Object.entries(m).every(([k, id]) => k && k.length <= 200 && typeof id === "string");
}

function interpret(res) {
  if (!res || !res.status) return { code: "OFFLINE" };
  if (res.status === 401) return { code: res.body && res.body.error_code === "APP_SECRET_REQUIRED" ? "NO_APP_SECRET" : "REVOKED" };
  if (res.status === 429) return { code: "RATE_LIMITED" };
  const b = res.body;
  if (res.status !== 200 || !b || typeof b !== "object" || !b.machine || typeof b.machine !== "object") return { code: res.status >= 500 ? "OFFLINE" : "BAD_RESPONSE" };
  const state = MACHINE_STATES.indexOf(b.machine.state) >= 0 ? b.machine.state : "none";
  const stale = b.portfolio_stale !== false;   // 缺席或不是 false 一律當舊的:寧可說「不是現況」,不可把舊快取畫成下單中
  const report = b.portfolio && typeof b.portfolio === "object" ? b.portfolio : null;
  return {
    code: "OK",
    machine: { state, os_type: typeof b.machine.os_type === "string" ? b.machine.os_type : null,
      public_ip: state === "running" && typeof b.machine.public_ip === "string" && /^[0-9a-fA-F.:]{3,45}$/.test(b.machine.public_ip) ? b.machine.public_ip : null },   // 停機的主機沒有固定 IP,舊 IP 可能已屬於別人:只在運行中才往上交
    alive: state === "running" && !stale && !!report,
    stale, report,
    // 雲端視角的〔新增帳戶〕(= 網頁 GET /portfolio 的 multi_account,api accounts.gate(new=True)):沒帶或形狀不對 = 不出
    multi_account: b.multi_account && typeof b.multi_account === "object" && !Array.isArray(b.multi_account)
      ? { can_add: b.multi_account.can_add === true, max: Number.isInteger(b.multi_account.max) && b.multi_account.max > 0 ? b.multi_account.max : null, reason: typeof b.multi_account.reason === "string" ? b.multi_account.reason : null } : null,
    reported_at: typeof b.portfolio_reported_at === "number" ? b.portfolio_reported_at : null,
    server_time: typeof b.server_time === "number" ? b.server_time : null,
    fx_rates: b.fx_rates && typeof b.fx_rates === "object" ? b.fx_rates : null,
    currency: typeof b.currency === "string" ? b.currency : null,   // 帳號的顯示幣別;只進 trFxView().base,算下單金額的不讀它
    strategies: Array.isArray(b.strategies_summary) ? b.strategies_summary.filter((s) => s && typeof s === "object" && typeof s.name === "string") : [],
    /* 「讀到空的清單」跟「這一份沒帶清單」是兩件事(spec-desktop-cloud-s4 §1.1 ②):金額是整份覆蓋,
       把缺席當成空清單,存檔會把整個組合移出。畫面只在這個旗標為真時才算清單已載入。 */
    /* summary 是 array|null(null = 索引讀不回)。只擋 null:strategies_partial === true(有名字缺 summary,大策略可能長期如此)
       照樣放行畫金額表(Wei 拍板)——雲端永遠不從「不在清單上」推論移出(trade.js trSendAmounts),缺的那幾支金額原樣帶著送,
       表下另講「有 N 支暫時讀不到」。Redis 淘汰時 api 仍可能回 [](分不出),由 trCloudListOk 擋「空清單卻有金額」 */
    strategies_ok: Array.isArray(b.strategies_summary),
    strategies_partial: b.strategies_partial === true,
    config_version: typeof b.config_version === "string" ? b.config_version : null,
    latest_config_version: typeof b.latest_config_version === "string" ? b.latest_config_version : null,
    // 主機的 lib 有沒有 walk_forward(api 同 web 的三態):false = 確定太舊,樣本外驗證擋下送出;null = 不知道(舊 api / 沒回報),不擋
    config_supports_wf: typeof b.config_supports_wf === "boolean" ? b.config_supports_wf : null,
    // 主機的 lib 會不會算成交測試(exec_test):成交測試分頁只認 true,其餘(false、api 還沒回這欄的 null)講先更新主機程式
    config_supports_exec_test: typeof b.config_supports_exec_test === "boolean" ? b.config_supports_exec_test : null,
    // 主機的 lib 有沒有開閘的 Bitget／Bitunix／CoinW／Hyperliquid(api 同 web 的兩態):連接框只認 true,其餘(false、舊 api 沒這欄)講先更新主機程式
    config_supports_bitget: b.config_supports_bitget === true,
    config_supports_bitunix: b.config_supports_bitunix === true,
    config_supports_coinw: b.config_supports_coinw === true,
    config_supports_hyperliquid: b.config_supports_hyperliquid === true,
    // KuCoin 在雲端主機開放了沒(條款與主機所在地,不是主機版本):只認 true,其餘雲端視角不列這塊磚(renderer cxCloudOpen)
    kucoin_open: b.kucoin_open === true,
    config_supports_kucoin: b.config_supports_kucoin === true,
    hyperliquid_open: typeof b.hyperliquid_open === "boolean" ? b.hyperliquid_open : null,   // 對這個人開放了沒;null = 舊 api
    // 主機的 runtime 收不收 stats_refresh 的 exec_test:true 才帶參數送(成交測試鈕);其餘送不帶參數的,舊 runtime／舊 lib 照算
    can_exec_test: b.can_exec_test === true,
    data_sources: Array.isArray(b.data_sources) ? b.data_sources.filter((n) => typeof n === "string") : [],
    // 側欄偏好(web 工作頁設的順序與旗標,agent_user_prefs 同一份):api 還沒回這兩個 key 時 = 空,行為零變化。寫回走 setStratPrefs
    strat_order: prefOrder(b.strat_order),
    strat_flags: prefFlags(b.strat_flags),
    strat_groups: prefGroups(b.strat_groups),
    // 那台主機同時能跑幾輪(api turn_limits,同雲端 web_bridge 的名額):電腦版對著雲端的回合照它排隊。舊 api 沒帶 = null,main.js 當 1
    max_turns: maxTurnsOf(b.turn_limits),
    // 團隊主機(spec team-shared-host-mvp §8;api desktop_team.cloud_state_fields,只在團隊主機上帶):單人主機兩欄都是 null
    team_host: teamHostOf(b.team_host),
    team_host_unread: b.team_host != null && !teamHostOf(b.team_host),   // 帶了卻看不懂:不可以當成他自己那台(hostClaimOf 不帶、畫面用分不出是哪一種的句子)
    deploy_lock: deployLockOf(b.deploy_lock),
  };
}
// 名字是別人填的字:截 20 字(spec §3.6 S11),畫面 textContent
const teamName = (v) => (typeof v === "string" && v.trim() ? v.trim().slice(0, 20) : null);
// 團隊的存檔版本 = 機器設定內容的雜湊(runtime team_host.config_hash,16 位 hex;api 的 deploy_lock.config_version_ok 收 1–64 位)。
// 不是整數、不能比大小:原樣帶著,存檔時送回去。讀不到 = null(畫面不送存檔,講讀不到並給〔重新載入〕)
const TEAM_CV_RE = /^[0-9a-f]{1,64}$/;
/* 畫面上這一份是誰的哪一台:同一次登入 = epoch;操作別人的團隊主機時再加那台的擁有者(加入、離開團隊會換主機,epoch 不變)。
   送指令時畫面帶著它、主行程拿現在的比(isOwner)。renderer/trade.js trOwnerKey 是同一條算式(tests/check_shell_owner_check.js 比對) */
const ownerKeyOf = (c) => (c.team_host && c.team_host.role === "member" ? c.epoch + "|u" + (c.team_host.owner_uid || "") : c.epoch);
/* 寫入時隨 body 帶的 host_owner:畫面以為在操作哪一台(api desktop_auth._host_moved 比,不是現在這台就回 409 HOST_CHANGED)。
   信封要到下一輪輪詢才換,人在伺服器那邊換了團隊的那一段只有 api 知道。說不準(還沒有信封、擁有者讀不到)= null、不帶,api 照舊放行:不能因為說不準就讓暫停送不出去。
   "self" 另有一個作用:失去團隊主機存取的人只有帶著它才停得了自己那台,所以說不準時一定不能講 "self" */
const hostClaimOf = (s) => (!s || s.code !== "OK" || s.team_host_unread ? null : s.team_host && s.team_host.role === "member" ? s.team_host.owner_uid : "self");
function teamHostOf(v) {
  if (!v || typeof v !== "object" || Array.isArray(v) || ["owner", "member"].indexOf(v.role) < 0) return null;
  return { role: v.role, owner_name: teamName(v.owner_name), owner_uid: Number.isInteger(v.owner_uid) && v.owner_uid > 0 ? v.owner_uid : null,
    team_config_version: typeof v.team_config_version === "string" && TEAM_CV_RE.test(v.team_config_version) ? v.team_config_version : null };
}
function deployLockOf(v) {
  if (!v || typeof v !== "object" || Array.isArray(v) || !Number.isInteger(v.remaining_s) || v.remaining_s < 0) return null;
  return { holder_name: teamName(v.holder_name), remaining_s: Math.min(v.remaining_s, 3600), mine: v.mine === true };
}
const MAX_TURNS_CAP = 64;
function maxTurnsOf(v) {
  const n = v && typeof v === "object" && !Array.isArray(v) ? v.max_turns : null;
  return Number.isInteger(n) && n >= 1 ? Math.min(n, MAX_TURNS_CAP) : null;
}

/* 事件清單的回應 → { code, events }(純函式)。**「讀不到」與「真的沒有事件」是兩件事**:
   401 / 429 / 5xx / 形狀不對 / 連不上一律 UNREACH,畫面得說自己讀不到,不可以畫成「這段期間沒有事件」
   (同權益曲線的先例:讀不到就不畫,不斷言)。只有真的拿到 200 + events 陣列才是 OK——空陣列就是真的沒有。
   最新在前(api 的順序),所以取前面 EVENTS_MAX 筆。 */
function interpretEvents(res) {
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || !Array.isArray(b.events)) return { code: "UNREACH", events: [] };
  return { code: "OK", events: b.events
    .filter((e) => e && typeof e === "object" && typeof e.ts === "number" && typeof e.type === "string")
    .slice(0, EVENTS_MAX)
    .map(eventRow) };
}
// api events_view 列上算好的名稱(同名已補代號)、合併次數、級別:renderer 讀 ev.strategy_label / ev.count / ev.level,
// 少了這幾欄雲端視角就退回自己查清單,同名兩支又變成兩列一樣的字
const LABEL_MAX = 120;
const labelOf = (x) => (typeof x === "string" && x ? x.slice(0, LABEL_MAX) : null);
function eventRow(e) {
  const row = { ts: e.ts, type: e.type, data: e.data && typeof e.data === "object" ? e.data : {} };
  const one = labelOf(e.strategy_label);
  if (one) row.strategy_label = one;
  if (Array.isArray(e.strategy_labels)) row.strategy_labels = e.strategy_labels.slice(0, 50).map((x) => labelOf(x) || "");
  if (Number.isInteger(e.count) && e.count >= 1) row.count = e.count;
  if (typeof e.level === "string" && /^P[123]$/.test(e.level)) row.level = e.level;
  return row;
}

/* 單支策略的回應 → { code, strategy }(純函式)。同事件清單:讀不到與「沒有這支」是兩件事——
   200 + `strategy: null` 才是「雲端現在沒有這一份」(api 的契約:沒這個名字 / 物件被逐出 / 沒主機都是這個);
   其餘一律 UNREACH。物件是雲端那台機器上的策略碼寫得進去的東西:欄位逐個驗型別,只留報告要畫的那幾欄
   (形狀對齊主行程 loadStrategy:{ name, displayName, description, stats, scan, wf, code }),renderer 一律 textContent。
   scan = 參數掃描(機器端 scan.json 經 api 併進來):只驗到「是物件」,逐欄的型別檢查在 report-robust.js 的 sanitizeScan(本機那份同一套)。
   wf = 樣本外驗證(wf.json,api 已經過 _clean_wf):同 scan,逐欄檢查在 report-wf.js 的 sanitizeWf。
   perf = 績效新鮮度(strategy_reporter._read_perf 的 { at, refresh? }):同 scan 只驗到「是物件」,逐欄在 renderer/perf.js 的 perfOf。 */
function interpretStrategy(res, name) {
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || !("strategy" in b)) return STRATEGY_UNREACHABLE();
  const s = b.strategy;
  if (s === null) return { code: "OK", strategy: null };
  if (!s || typeof s !== "object" || s.name !== name) return STRATEGY_UNREACHABLE();
  const str = (v) => (typeof v === "string" ? v : "");
  const obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : null);
  return { code: "OK", strategy: { name, displayName: str(s.display_name) || name, description: str(s.description), stats: obj(s.backtest), scan: obj(s.scan), wf: obj(s.wf), code: str(s.code), sourceId: Number.isInteger(s.source_marketplace_id) && s.source_marketplace_id > 0 ? s.source_marketplace_id : null, versions: obj(s.versions), perf: obj(s.perf), logic: logicOf(s.logic), transfer: obj(s.transfer) } };
}
/* 績效輪詢用的輕量版(body `lite: 1`,api 只回 name/display_name/status/sig/updated_at/perf):只取 perf。
   api 還沒有 lite 時會忽略這個欄位、回整份,這裡一樣只挑 perf,兩種回應結果相同。回 { code: "OK", strategy: { name, perf } | null } / UNREACH;
   形狀刻意不是報告那一份(沒有 stats / code),不能拿去畫報告或蓋掉手上的整份 */
function interpretStrategyLite(res, name) {
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || !("strategy" in b)) return STRATEGY_UNREACHABLE();
  const s = b.strategy;
  if (s === null) return { code: "OK", strategy: null };
  if (!s || typeof s !== "object" || s.name !== name) return STRATEGY_UNREACHABLE();
  const p = s.perf;
  return { code: "OK", strategy: { name, perf: p && typeof p === "object" && !Array.isArray(p) ? p : null } };
}
/* 策略邏輯(runtime strategy_reporter.strategy_logic 的輸出;api 原樣存):{ entry, exit, stop } 或 { text },其餘 null。
   舊快取沒有這欄 = null(頁首跟沒有邏輯一樣)。上限同機器端,這裡再切一次:api 不驗這欄 */
function logicOf(v) {   // 判法與順序同網頁 workspace.html mhLogicNorm
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const rules = (a) => (Array.isArray(a) ? a.filter((x) => typeof x === "string" && x.trim()).slice(0, 12).map((x) => x.trim().slice(0, 300)) : []);
  const g = { entry: rules(v.entry), exit: rules(v.exit), stop: rules(v.stop) };
  if (g.entry.length || g.exit.length || g.stop.length) return g;
  return typeof v.text === "string" && v.text.trim() ? { text: v.text.trim().slice(0, 2000) } : null;
}

/* 策略版本(/cloud/version = 網頁 /openclaw/agent/version/… 原樣,canon strategy-versions §9)。
   404 不是錯誤:摘要清單先到、blob 晚幾秒落地(上傳落差),畫面講「還在同步」→ SYNCING;比較那支帶 missing。
   其餘(401 / 429 / 5xx / 形狀不對 / 連不上)一律 UNREACH。blob 是雲端那台機器上的 agent 寫的:只驗到「是物件」,renderer 逐欄驗型別、一律 textContent */
function interpretVersion(res) {
  if (res && res.status === 404) return { code: "SYNCING" };
  const b = res && res.status === 200 ? res.body : null;
  return b && typeof b === "object" && !Array.isArray(b) ? { code: "OK", blob: b } : { code: "UNREACH" };
}
/* 圖表分塊:manifest 404 = 這支沒有上傳分塊(舊策略、Type B)→ OK + null,畫面就不往左補;chunk 只驗到「是物件」,
   逐欄在 report-trades.js 的 sanitizer(同 stats.json 那一套)。其餘一律 UNREACH */
function interpretChart(res, part) {
  if (part === "manifest" && res && res.status === 404) return { code: "OK", manifest: null };
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || Array.isArray(b)) return { code: "UNREACH" };
  return part === "manifest" ? { code: "OK", manifest: b } : { code: "OK", data: b };
}
function interpretVersionCompare(res) {
  if (res && res.status === 404) {
    const m = res.body && Array.isArray(res.body.missing) ? res.body.missing.filter((n) => Number.isInteger(n) && n > 0).slice(0, 2) : [];
    return { code: "SYNCING", missing: m };
  }
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || !b.a || typeof b.a !== "object" || !b.b || typeof b.b !== "object" || !Array.isArray(b.hunks)) return { code: "UNREACH" };
  // guide(canon §9,api 0.1.65 起):null 或物件,逐欄在 renderer/versions.js vgModel 驗;舊 api 沒有這個 key = null
  const g = b.guide && typeof b.guide === "object" && !Array.isArray(b.guide) ? b.guide : null;
  return { code: "OK", data: { a: b.a, b: b.b, hunks: b.hunks, truncated: b.truncated === true, guide: g } };
}

/* 權益曲線的回應 → { code, curve }(純函式)。同事件清單:讀不到與「還沒有紀錄」是兩件事——只有 200 + `overview.curve`
   是陣列才是 OK,空陣列就是真的還沒有點;其餘一律 UNREACH。
   形狀對齊這台電腦那一份(daemon.js equity()):{ curve: [{ ts, equity, basis }], currency, baseline_ts, today, unrealized },
   trade.js 換一個來源就能畫。api 的 `equity_usdt` 是舊欄名,值已折成回應頂層 `currency`;`today.pnl` 跨過資金異動時 api 回 null。
   basis:這台電腦用它標「口徑換過」(曲線在那裡斷開);雲端沒有口徑,一律 "equity"。api 的 `anomalies` 不轉:
   資金異動記號讀組合績效那一份(spec overview-perf-and-flows C-7.1)。
   unrealized:數字照傳、null 照傳(有帳戶讀不到,畫「—」);沒有這一欄或不是數字就不帶,畫面不畫那一格。
   `currency` = 畫面釘住的計價幣(帳戶回報的幣別):api 折不出那一幣(fx 表沒有)會退回別的幣、如實寫在回應裡,
   那份數字跟畫面上的單位對不起來 → 當讀不到,不畫錯單位的數字。 */
function interpretOverview(res, currency) {
  const b = res && res.status === 200 ? res.body : null;
  const o = b && typeof b === "object" && b.overview && typeof b.overview === "object" ? b.overview : null;
  if (!o || !Array.isArray(o.curve)) return OVERVIEW_UNREACHABLE();
  const ccy = typeof o.currency === "string" && o.currency ? o.currency.toUpperCase() : null;
  if (currency && ccy !== String(currency).toUpperCase()) return OVERVIEW_UNREACHABLE();
  const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  // 權益畫整段(spec overview-perf-and-flows C-7.1):資金異動不再換 basis 切段,跳變照實畫、記號由組合績效那一份標
  const curve = o.curve.filter((p) => p && typeof p === "object" && num(p.ts) != null && num(p.equity_usdt) != null)
    .map((p) => ({ ts: p.ts, equity: p.equity_usdt, basis: "equity" }));
  const td = o.today && typeof o.today === "object" ? o.today : null;
  const today = td && num(td.pnl) != null && num(td.start_equity) != null ? { pnl: td.pnl, start_equity: td.start_equity, ...(td.excl_paper === true ? { excl_paper: true } : {}) } : null;   // excl_paper:有模擬帳戶、這個數沒算它;舊 api 沒帶
  // total(起算點之後的總筆數)、now(現在的權益):舊 api 沒有 total 就不帶這一欄,畫面照舊畫;不可以補 0,會讓整塊績效消失
  const nw = o.now && typeof o.now === "object" && num(o.now.ts) != null && num(o.now.equity_usdt) != null ? { ts: o.now.ts, equity: o.now.equity_usdt, basis: "equity" } : null;
  return { code: "OK", curve: { curve, currency: ccy || "USDT", baseline_ts: num(o.baseline_ts), today, now: nw,
    ...(o.unrealized_usdt === null || num(o.unrealized_usdt) != null ? { unrealized: o.unrealized_usdt } : {}),
    ...(Number.isInteger(o.total) && o.total >= 0 ? { total: o.total } : {}) } };
}

/* 組合績效的回應 → { code, perf }(純函式;雲端與「這台電腦」兩側共用這一份白名單)。只有 200 + `performance.metrics` 物件
   + `pnl_curve` 陣列才是 OK;計價幣跟畫面釘住的對不上 → 讀不到。每格逐格驗型別(status 不認得就當 accumulating、value 不是
   有限數就 null),只留畫面會讀的欄位;陣列逐列驗、壞列整列丟。`flows` 是出入金表(spec overview-perf-and-flows B-5.1):
   api 沒給(舊 api)= null,畫面退回讀 `anomalies` 畫唯讀記號。網頁工作頁 GET /openclaw/agent/performance 的同一份。 */
function interpretPerformance(res, currency) {
  const b = res && res.status === 200 ? res.body : null;
  const o = b && typeof b === "object" && b.performance && typeof b.performance === "object" ? b.performance : null;
  if (!o || !o.metrics || typeof o.metrics !== "object" || !Array.isArray(o.pnl_curve)) return PERF_UNREACHABLE();
  const ccy = typeof o.currency === "string" && o.currency ? o.currency.toUpperCase() : null;
  if (currency && ccy !== String(currency).toUpperCase()) return PERF_UNREACHABLE();
  const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  const int0 = (v) => (Number.isInteger(v) && v >= 0 && v <= 1e7 ? v : null);
  const str = (v, re) => (typeof v === "string" && re.test(v) ? v : null);
  const arr = (v) => (Array.isArray(v) ? v.slice(0, SERIES_MAX).filter((x) => x && typeof x === "object") : []);
  const metrics = {};
  METRIC_KEYS.forEach((k) => {
    const m = o.metrics[k] && typeof o.metrics[k] === "object" ? o.metrics[k] : {};
    const out = { value: num(m.value), status: METRIC_STATUS.indexOf(m.status) >= 0 ? m.status : "accumulating" };
    if (typeof m.reason === "string" && m.reason) out.reason = m.reason.slice(0, 40);
    if (num(m.window_days) != null) out.window_days = m.window_days;
    if (num(m.sample_hours) != null) out.sample_hours = m.sample_hours;
    METRIC_INTS.forEach((f) => { if (int0(m[f]) != null) out[f] = m[f]; });
    metrics[k] = out;
  });
  const pnl_curve = arr(o.pnl_curve).filter((p) => num(p.ts) != null)
    .map((p) => ({ ts: p.ts, pnl: num(p.pnl_usdt) })).sort((x, y) => x.ts - y.ts);
  const drawdown_curve = arr(o.drawdown_curve).filter((p) => num(p.ts) != null && num(p.drawdown) != null)
    .map((p) => ({ ts: p.ts, drawdown: Math.min(1, Math.max(0, p.drawdown)) })).sort((x, y) => x.ts - y.ts);
  const year = (v) => (Number.isInteger(v) && v >= 1970 && v <= 2200 ? v : null);
  const monthly_returns = arr(o.monthly_returns).filter((m) => year(m.year) != null && Number.isInteger(m.month) && m.month >= 1 && m.month <= 12 && num(m.value) != null)
    .map((m) => ({ year: m.year, month: m.month, value: m.value }));
  const yearly_returns = arr(o.yearly_returns).filter((y) => year(y.year) != null && num(y.value) != null).map((y) => ({ year: y.year, value: y.value }));
  const anomalies = arr(o.anomalies).filter((a) => num(a.ts) != null).map((a) => ({ ts: a.ts, day: str(a.day, DAY_RE), venue: str(a.venue, VENUE_RE),
    amount: num(a.amount), currency: str(a.currency, CCY_RE), detected_as: a.detected_as === "venue_change" ? "venue_change" : "flow_detected" })).sort((x, y) => x.ts - y.ts);
  const out = { metrics, pnl_curve, drawdown_curve, monthly_returns, yearly_returns, anomalies, currency: ccy || "USDT", baseline_ts: num(o.baseline_ts), flows: null };
  if (Array.isArray(o.flows)) {
    const pick = (v, list) => (list.indexOf(v) >= 0 ? v : null);
    out.flows = o.flows.slice(0, FLOWS_MAX).filter((r) => r && typeof r === "object" && str(r.id, FLOW_ID_RE) && str(r.day, DAY_RE) && num(r.ts) != null
      && str(r.venue, VENUE_RE) && pick(r.type, FLOW_TYPES) && pick(r.source, FLOW_SOURCES))
      .map((r) => ({ id: r.id, day: r.day, ts: r.ts, venue: r.venue, currency: str(r.currency, CCY_RE), type: r.type, source: r.source,
        amount: num(r.amount), mark_amount: num(r.mark_amount), mark_direction: pick(r.mark_direction, ["in", "out"]),
        adjusted: pick(r.adjusted, ["flow", "not_flow"]) || "none", pending: r.pending === true, markable: r.markable === true,
        unmarkable_reason: pick(r.unmarkable_reason, FLOW_REASONS), blocked_by: str(r.blocked_by, VENUE_RE),
        effective: r.effective === true, undoable: r.undoable === true, stale_reason: r.stale_reason === "changed" ? "changed" : null }));
    out.since = str(o.since, DAY_RE); out.markable_from = str(o.markable_from, DAY_RE); out.markable_to = str(o.markable_to, DAY_RE);
    out.markable_venues = (Array.isArray(o.markable_venues) ? o.markable_venues : []).filter((v) => str(v, VENUE_RE)).slice(0, 32);
  }
  return { code: "OK", perf: out };
}

/* 手動調整出入金的寫入回應 → { ok } | { ok: false, code, blocked_by? }(純函式)。錯誤碼照 api 原樣交給畫面查句子
   (認不得的碼由畫面講「現在存不了」);429 = RATE_LIMITED、連不上 = OFFLINE、其餘沒有碼的 = FAIL */
function interpretFlowWrite(res) {
  if (!res) return { ok: false, code: "OFFLINE" };
  const b = res.body && typeof res.body === "object" ? res.body : {};
  if (res.status === 200 && b.ok === true) return { ok: true };
  if (res.status === 429) return { ok: false, code: "RATE_LIMITED" };
  if (res.status === 409 && b.error_code === "HOST_CHANGED") return { ok: false, code: "OWNER_CHANGED", moved: true };   // 同 cloudcmd.interpret
  const code = typeof b.error_code === "string" && /^[A-Z0-9_]{1,40}$/.test(b.error_code) ? b.error_code : "FAIL";
  const out = { ok: false, code };
  if (typeof b.blocked_by === "string" && VENUE_RE.test(b.blocked_by)) out.blocked_by = b.blocked_by;
  return out;
}
/* 寫入的 body 在主行程再驗一次(renderer 給的不可信):op = mark | unmark;local 另帶 since(本機權益的 baseline_ts,秒)。
   回送出去的那一份或 null(不送) */
function flowBody(side, op, q) {
  // side／op 只認白名單(hasOwnProperty):原型上的鍵(constructor、__proto__)不能拼出別的網址(稽核 S-P3-1)
  if ((side !== "cloud" && side !== "local") || (op !== "mark" && op !== "unmark") || !q || typeof q !== "object") return null;
  if (typeof q.venue !== "string" || !VENUE_RE.test(q.venue) || typeof q.day !== "string" || !DAY_RE.test(q.day)) return null;
  const out = { venue: q.venue, day: q.day };
  if (op === "mark") {
    if (q.kind !== "flow" && q.kind !== "not_flow") return null;
    out.kind = q.kind;
    if (q.kind === "flow") {
      if ((q.direction !== "in" && q.direction !== "out") || typeof q.amount !== "number" || !isFinite(q.amount) || q.amount <= 0 || q.amount >= FLOW_AMOUNT_MAX) return null;
      out.direction = q.direction; out.amount = q.amount;
    }
  }
  if (side === "local") {
    if (q.since != null && (typeof q.since !== "number" || !isFinite(q.since) || q.since < 0)) return null;
    if (q.since != null) out.since = q.since;
  }
  return out;
}

/* 報告清單的回應 → { code, reports }(純函式)。同事件清單:讀不到與「真的沒有報告」是兩件事——只有 200 + reports 陣列才是 OK。
   每筆只留清單要畫的信封(id / title / type / created_at / stored_at);id 不合契約字元集、標題空的整筆丟;
   標題是機器上的 agent 寫的字:控制字元拿掉、截 200,renderer 一律 textContent。順序照 api(stored_at 新到舊),取前 REPORTS_MAX */
function interpretReports(res) {
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || !Array.isArray(b.reports)) return REPORTS_UNREACHABLE();
  const out = [];
  for (const r of b.reports) {
    if (!r || typeof r !== "object" || typeof r.id !== "string" || !REPORT_ID_RE.test(r.id)) continue;
    const title = typeof r.title === "string" ? r.title.replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, REPORT_TITLE_MAX) : "";
    if (!title) continue;
    const int = (v) => (Number.isInteger(v) && v >= 946684800 && v <= 4102444800 ? v : null);   // 只認 2000–2100 年的 unix 秒(renderer 對 null 印 —,對 1e13 會畫出 NaN)
    out.push({ id: r.id, title, type: typeof r.type === "string" ? r.type.slice(0, REPORT_TYPE_MAX) : null, created_at: int(r.created_at), stored_at: int(r.stored_at) });
    if (out.length >= REPORTS_MAX) break;
  }
  return { code: "OK", reports: out };
}
/* 單份報告的回應 → { code, report }(純函式)。200 + `report: null` = 平台現在沒有這一份(同 /cloud/strategy 的「讀不到不是錯誤」);
   其餘一律 UNREACH。本體是 api 驗過(validate_report)才存的文件,這裡只確認信封形狀(id 對得上、blocks 是陣列),
   block 內容由渲染器逐欄讀、不認得就跳過;字串一律 textContent */
function interpretReport(res, id) {
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || !("report" in b)) return REPORT_UNREACHABLE();
  const r = b.report;
  if (r === null) return { code: "OK", report: null };
  if (!r || typeof r !== "object" || Array.isArray(r) || r.id !== id || !Array.isArray(r.blocks)) return REPORT_UNREACHABLE();
  return { code: "OK", report: r };
}
/* 一張圖的回應 → { code, image }(純函式)。api 回 { image: { mime, b64 } | null }:null = 沒這張圖(配額清掉、hash 對不上)。
   mime 只認白名單、b64 只認 base64 字元且不超過 2 MB 的長度——renderer 拿到的只能組成 data: URL,沒有任何網址可載 */
function interpretImage(res) {
  const b = res && res.status === 200 ? res.body : null;
  if (!b || typeof b !== "object" || !("image" in b)) return IMAGE_UNREACHABLE();
  const im = b.image;
  if (im === null) return { code: "OK", image: null };
  if (!im || typeof im !== "object" || IMAGE_MIMES.indexOf(im.mime) < 0 || typeof im.b64 !== "string" || !im.b64 || im.b64.length > IMAGE_B64_MAX || !/^[A-Za-z0-9+/]+={0,2}$/.test(im.b64)) return IMAGE_UNREACHABLE();
  return { code: "OK", image: { mime: im.mime, b64: im.b64 } };
}

/* opts:{ apiBase, getCreds() → { token, appSecret } | null, post(url, body) → Promise<{status, body}>, onChange?(snapshot), now?, setTimer?, clearTimer? }
   onChange 在狀態的「摘要」變了才叫(切換器上的另一邊狀態靠它),不是每次輪詢都叫。

   **這份 snapshot 是誰的**(稽核 M1、M2):手上的東西綁著「拿到它的那次登入」(getCreds 的 who;token 會輪替,不拿它比)(只在這個閉包的記憶體裡比對,不往外交)。
     - 這一輪要用的 token 跟手上那份的 owner 不同 = 換了人(登出、重新登入成別的帳號):先整包丟掉並通知畫面,才去打。
     - 每次 reset / 換人世代 +1;在途的請求回來時世代對不上就整包丟——登出的那一刻還在路上的回應,不會把上一個人的部位寫回來。
     - 連不上時「留著上一份」只限同一個 owner。
   所以呼叫端就算漏叫 reset(),也不會把 A 的部位畫給 B 看。 */
function createCloudHost(opts) {
  const now = opts.now || (() => Date.now());
  const setT = opts.setTimer || ((fn, ms) => { const t = setTimeout(fn, ms); if (t.unref) t.unref(); return t; });
  const clearT = opts.clearTimer || clearTimeout;
  const EMPTY = () => ({ code: "NO_LOGIN" });
  let snap = EMPTY(), owner = null, gen = 0, stratPrefsOff = null, groupsPrefsOff = null, fetchedAt = 0, lastOkAt = 0, upAt = 0, lastTryAt = 0, timer = null, foreground = true, running = false, inflight = null, lastKey = "";
  let epoch = 0;   // 換人 / 登出一次 +1:畫面拿它判斷「手上那些雲端的在途狀態是不是上一個人的」
  let evInflight = null, evLastTryAt = 0;   // 事件那一支自己的節流(它不共用上面那組:兩支走不同的速率桶)
  /* 總覽那兩支(權益曲線、組合績效)共用的讀法,各自一份在途 / 節流狀態。
     同一個區間在途就共用;不同區間排在它後面(切區間切得快,每一份都要是自己那個區間的——畫面靠 days 對號)。
     最小間隔不像事件那樣直接回讀不到:切區間就是會在 5 秒內連問兩次,回讀不到會讓曲線掛一分鐘的「讀不到」——
     改成等到間隔滿了再打(等的期間仍算在途,後到的共用 / 排隊),請求數不會比原本多。 */
  /* allowAll:績效端點另收字串 "all"(全歷史,spec overview-perf-and-flows A-3.4);overview 照舊夾 1–90。
     extra:這一份請求另帶的 body(「這台電腦」側的 device／venue／since),在途共用的 key 連它一起算 */
  function readDetail(endpoint, interpretFn, unreachable, allowAll) {
    let inflight = null, key = null, lastTryAt = 0;
    return async function (days, currency, extra) {
      const d = allowAll && days === "all" ? "all" : Math.max(1, Math.min(Math.floor(Number(days) > 0 ? Number(days) : 30), 90));
      const ccy = typeof currency === "string" && /^[A-Za-z]{2,8}$/.test(currency) ? currency.toUpperCase() : null;
      const more = extra && typeof extra === "object" ? extra : {};
      const mine = epoch + "|" + d + "|" + (ccy || "") + "|" + JSON.stringify(more);   // 換了人就是另一支:不共用上一個人還在途的那一趟
      while (inflight) { if (key === mine) return inflight; await inflight.catch(() => {}); }
      key = mine;
      inflight = (async () => {
        const wait = EVENTS_MIN_GAP_MS - (now() - lastTryAt);
        if (wait > 0) await new Promise((r) => setT(r, wait));
        lastTryAt = now();
        let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
        const tok = c && c.token ? c.token : null;
        if (!tok || !c.appSecret) return unreachable();                 // 沒登入 / 舊登入也是「讀不到」,不是「還沒有紀錄」
        let res = null;
        try { res = await opts.post(opts.apiBase + endpoint, { token: tok, app_secret: c.appSecret, days: d, ...(ccy ? { currency: ccy } : {}), ...more }); } catch (_) { /* 連不上 */ }
        let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
        if (whoOf(cur) !== whoOf(c)) return unreachable();
        return interpretFn(res, ccy);
      })().finally(() => { inflight = null; key = null; });
      return inflight;
    };
  }
  let stInflight = null, stName = null;   // 單支策略:同一支在途共用。不另設最小間隔——那會把「連點兩支」畫成讀不到;重複打由在途共用擋,速率由 api 的明細桶擋
  /* 報告那三支(清單 / 本體 / 圖)共用的讀法:同 strategy()——不留在這個閉包、不進 snapshot()、不落地;不碰 gen / owner;
     換人只用本地的 who 比對;同一個 key 在途就共用。快取在 main.js(5 分鐘、登出清掉),不在這裡 */
  const rptInflight = new Map();   // key → Promise
  function readOnce(endpoint, key, extra, interpretFn, unreachable) {
    const k = endpoint + "|" + key;
    if (rptInflight.has(k)) return rptInflight.get(k);
    let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
    const tok = c && c.token ? c.token : null;
    if (!tok || !c.appSecret) return Promise.resolve(unreachable());
    const p = (async () => {
      let res = null;
      try { res = await opts.post(opts.apiBase + endpoint, { token: tok, app_secret: c.appSecret, ...extra }); } catch (_) { /* 連不上 */ }
      let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
      if (whoOf(cur) !== whoOf(c)) return unreachable();
      return interpretFn(res);
    })().finally(() => { rptInflight.delete(k); });
    rptInflight.set(k, p);
    return p;
  }

  const readOverview = readDetail(OVERVIEW_ENDPOINT, interpretOverview, OVERVIEW_UNREACHABLE); let shownCcy = { ep: -1, v: null };
  const localPerf = readDetail(LOCAL_PERFORMANCE_ENDPOINT, interpretPerformance, PERF_UNREACHABLE, true);

  let prefsChain = Promise.resolve();
  const claim = () => { const h = hostClaimOf(snap); return h == null ? {} : { host_owner: h }; };
  const hostMoved = (res) => !!res && res.status === 409 && !!res.body && res.body.error_code === "HOST_CHANGED";
  async function sendStratPrefs(p) {
    const body = {};
    if (p && Array.isArray(p.strat_order) && p.strat_order.length <= PREF_ROWS_MAX && p.strat_order.every((n) => typeof n === "string" && n && n.length <= 200)) body.strat_order = p.strat_order;
    const f = p && p.strat_flags;
    if (f && typeof f === "object" && !Array.isArray(f) && Object.keys(f).length <= PREF_ROWS_MAX
      && Object.entries(f).every(([k, v]) => k && k.length <= 200 && Number.isInteger(v) && v >= 1 && v <= 6)) body.strat_flags = f;
    if (p && groupsShapeOk(p.strat_groups)) body.strat_groups = p.strat_groups;
    if (!Object.keys(body).length) return { ok: false, code: "BAD" };
    let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
    const tok = c && c.token ? c.token : null;
    if (!tok || !c.appSecret) return { ok: false, code: "NO_LOGIN" };
    if (p.epoch !== epoch || (p.owner != null && p.owner !== ownerKeyOf({ epoch, team_host: snap.team_host })) || (owner !== null && owner !== whoOf(c))) return { ok: false, code: "NO_LOGIN" };
    if (stratPrefsOff === whoOf(c)) return { ok: false, code: "UNSUPPORTED" };
    // 這個帳號的 api 還不收資料夾:只拿掉 groups,順序與旗標照寫;資料夾留在畫面的記憶體到換帳號
    if (groupsPrefsOff === whoOf(c)) { delete body.strat_groups; if (!Object.keys(body).length) return { ok: false, code: "UNSUPPORTED" }; }
    let res = null;
    // strat_prefs_max:跟 api 說這一版讀得到這麼多筆。沒帶的(舊版只讀 200 筆),api 會把它沒看到的補回去,刪掉的也會跑回來
    try { res = await opts.post(opts.apiBase + PREFS_ENDPOINT, { token: tok, app_secret: c.appSecret, ...body, strat_prefs_max: PREF_ROWS_MAX, ...claim() }); } catch (_) { /* 連不上 */ }
    let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
    if (whoOf(cur) !== whoOf(c)) return { ok: false, code: "NO_LOGIN" };
    if (hostMoved(res)) refresh(true).catch(() => {});   // 不是這台了、沒寫:現在就換信封,畫面丟掉上一台的覆蓋
    // 太多、api 沒存的欄:別欄照存時 200 帶 rejected 與那一欄現在存著的值;只送這一欄時 400 帶 rejected。畫面照它退回、講一聲
    const no = res && res.body && Array.isArray(res.body.rejected) ? res.body.rejected.filter((k) => k in body) : [], rejected = no.length ? { rejected: no } : {};
    /* 舊 api 兩種反應(spec §3 舊 api):只帶 groups → 400 BAD_CURRENCY(它看不到任何認得的欄);帶了順序或旗標 → 200、靜默丟掉 groups、回應沒有 strat_groups。
       兩種都只關資料夾寫回、不必重送。順序或旗標也被 BAD_CURRENCY 擋 = 更舊、連那兩欄都不收的 api,照舊整個關掉 */
    if (res && res.status === 400 && res.body && res.body.error_code === "BAD_CURRENCY") {
      if ("strat_groups" in body) groupsPrefsOff = whoOf(c);
      if (body.strat_order || body.strat_flags) stratPrefsOff = whoOf(c);
      return { ok: false, code: "UNSUPPORTED" };
    }
    // 其餘 4xx(壞結構 BAD_STRAT_GROUPS 之類)是內容被拒,補送同一包也一樣:REJECTED 不補;429 與 5xx / 連不上才補(同網頁寫回)
    if (!res || res.status !== 200) return { ok: false, code: res && res.status === 429 ? "RATE_LIMITED" : res && res.status >= 400 && res.status < 500 ? "REJECTED" : "FAIL", ...rejected };
    const got = res.body && typeof res.body === "object" ? res.body : {};
    const groupsOff = "strat_groups" in body && !("strat_groups" in got);
    if (groupsOff) groupsPrefsOff = whoOf(c);
    gen++;   // 在途的狀態請求帶的是寫之前的偏好:回來時對不上世代、整份丟掉
    if (snap && snap.code === "OK") {
      snap = { ...snap };
      if (body.strat_order) snap.strat_order = prefOrder(Array.isArray(got.strat_order) ? got.strat_order : body.strat_order);
      if (body.strat_flags) snap.strat_flags = prefFlags(got.strat_flags && typeof got.strat_flags === "object" ? got.strat_flags : body.strat_flags);
      if (body.strat_groups && !groupsOff) snap.strat_groups = prefGroups(got.strat_groups);
      emit();
    }
    return { ok: true, code: "OK", ...(groupsOff ? { groupsOff: true } : {}), ...rejected };
  }

  /* agent 分資料夾(spec agent-strat-folders §4.3 雲端視角):動作交給 api 套用(_apply_strat_group_ops,跟機器端點同一把鎖)。
     body 只帶憑證與兩個動作欄:夾了認得的欄位,舊 api 會回 200、悄悄丟掉動作。回應沒有 strat_groups、或舊 api 的 BAD_CURRENCY 都是 API_TOO_OLD,
     而且不設 groupsPrefsOff——那會連用戶手動拖資料夾都關到換帳號。deadline 過了就不送(主行程的總時限),送出時把剩下的時間當逾時 */
  async function sendGroupOps(ops, known, deadline) {
    let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
    const tok = c && c.token ? c.token : null;
    if (!tok || !c.appSecret || (owner !== null && owner !== whoOf(c))) return { ok: false, code: "NO_LOGIN" };
    if (groupsPrefsOff === whoOf(c) || stratPrefsOff === whoOf(c)) return { ok: false, code: "API_TOO_OLD" };
    const ms = typeof deadline === "number" ? deadline - now() : 20000;
    if (ms <= 0) return { ok: false, code: "TIMEOUT" };
    let res = null;
    try { res = await opts.post(opts.apiBase + PREFS_ENDPOINT, { token: tok, app_secret: c.appSecret, strat_groups_ops: ops, ...(known ? { strat_groups_known: known } : {}), ...claim() }, { timeout: ms }); } catch (_) { /* 連不上 */ }
    let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
    if (whoOf(cur) !== whoOf(c)) return { ok: false, code: "NO_LOGIN" };
    if (!res) return { ok: false, code: "FAIL" };
    const got = res.body && typeof res.body === "object" ? res.body : {};
    if (res.status === 400 && got.error_code === "BAD_CURRENCY") return { ok: false, code: "API_TOO_OLD" };
    if (res.status !== 200) return { ok: false, status: res.status, error_code: typeof got.error_code === "string" ? got.error_code : null };
    if (!got.strat_groups || typeof got.strat_groups !== "object" || Array.isArray(got.strat_groups)) return { ok: false, code: "API_TOO_OLD" };
    const groups = prefGroups(got.strat_groups);
    gen++;   // 在途的狀態請求帶的是寫之前的資料夾
    if (snap && snap.code === "OK") { snap = { ...snap, strat_groups: groups }; emit(); }
    return { ok: true, strat_groups: groups };
  }

  const summaryKey = (s) => [s.code, s.transient, s.machine && s.machine.state, s.alive, s.stale,
    s.report && s.report.halt && s.report.halt.halted, s.report && s.report.reconciler && s.report.reconciler.alive, (s.strategies || []).length,
    // 版本也要推:看這台電腦時畫面 60 秒才問一次,「關於」那一行要跟上主機回報的版本
    s.config_version, s.latest_config_version, s.config_supports_wf, s.config_supports_exec_test, s.can_exec_test, s.config_supports_bitget, s.config_supports_bitunix, s.config_supports_coinw, s.config_supports_hyperliquid, s.hyperliquid_open, s.kucoin_open, s.config_supports_kucoin,
    // 側欄偏好改了(在網頁拖過 / 掛了旗標)也要推,不然要等別的欄位變
    // 換了主機要馬上推:畫面拿它收掉上一台的草稿與確認框
    s.team_host && s.team_host.role === "member" ? s.team_host.owner_uid || "?" : null,
    JSON.stringify(s.strat_order || null), JSON.stringify(s.strat_flags || null), JSON.stringify(s.strat_groups || null),
    // 信封的 currency 換了(網頁設定改了偏好)也推
    s.currency].join("|");
  // up_at:看到這台主機從停機、開機中變成運行的時刻(0 = 沒看到)。剛開機時手上那份回報還是停機前的,不能拿它說主機沒回應
  // 哪一次登入(重開 App 不變,epoch 每次開都從頭數):畫面拿它分開存「選了哪個帳戶」。只有 getCreds 給的雜湊才給,取前 12 碼
  const loginKey = (who) => (typeof who === "string" && /^[0-9a-f]{32}$/.test(who) ? who.slice(0, 12) : null);
  const publicSnapshot = () => ({ ...snap, fetched_at: fetchedAt, last_ok_at: lastOkAt, up_at: upAt, epoch, login_key: loginKey(owner) });
  function emit() { const key = summaryKey(snap); if (key === lastKey) return; lastKey = key; if (opts.onChange) try { opts.onChange(publicSnapshot()); } catch (_) { /* 畫面壞掉不影響輪詢 */ } }
  function drop(next) { gen++; epoch++; stratPrefsOff = null; groupsPrefsOff = null; owner = null; snap = next || EMPTY(); fetchedAt = now(); lastOkAt = 0; upAt = 0; emit(); }

  async function refresh(force) {
    // 在途時又被要求「現在就要」(登入成功那一刻):等在途那份回來;它若因為換了人被丟掉(owner 被清空),馬上替現在這個人再打一次
    if (inflight) return force ? inflight.then(() => (owner === null && !inflight ? refresh(true) : snap)) : inflight;
    // renderer 寫壞的迴圈不能繞過退讓把帳號的速率桶打爆:兩次真的請求之間至少隔 MIN_GAP_MS(輪詢自己不受影響——它的間隔本來就比這個長)
    if (!force && now() - lastTryAt < MIN_GAP_MS) return snap;
    inflight = (async () => {
      let creds = null; try { creds = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
      const tok = creds && creds.token ? creds.token : null;
      const me = whoOf(creds);
      if (me !== owner && owner !== null) drop();            // 換了人:先丟掉上一個人的東西
      if (!tok) { if (snap.code !== "NO_LOGIN") drop(); return snap; }
      if (!creds.appSecret) { gen++; owner = me; snap = { code: "NO_APP_SECRET" }; fetchedAt = now(); emit(); return snap; }
      const mine = ++gen; owner = me; lastTryAt = now();
      let res = null;
      try { res = await opts.post(opts.apiBase + ENDPOINT, { token: tok, app_secret: creds.appSecret, settings_unread: 1, ...(opts.appVersion ? { app_version: opts.appVersion } : {}) }); } catch (_) { /* 連不上 */ }
      if (mine !== gen) return snap;                           // 這段期間登出 / 換人了:這份回應不是現在這個人的,整包丟
      // 沒有人叫 reset() 也一樣(稽核 N1):回應回來時再看一次現在是誰——請求在路上的時候換了帳號,這份就是上一個人的
      let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
      if (whoOf(cur) !== me) { drop(); return snap; }
      let next = interpret(res);
      // 連不上 / 被限速 / 非預期的 4xx·5xx:留著**同一個人**的上一份畫面(標成不是現況),不要把畫面清空。401 不留——憑證被撤銷了
      const soft = next.code === "OFFLINE" || next.code === "RATE_LIMITED" || next.code === "BAD_RESPONSE";
      if (soft && snap.code === "OK") next = { ...snap, alive: false, stale: true, transient: next.code };
      if (next.code === "OK" && !next.transient) {
        lastOkAt = now();
        const same = snap.code === "OK" && ownerKeyOf({ epoch, team_host: snap.team_host }) === ownerKeyOf({ epoch, team_host: next.team_host });
        if (next.machine.state !== "running" || !same) upAt = 0; else if (snap.machine.state !== "running") upAt = now();
      }
      snap = next; fetchedAt = now(); emit();
      return snap;
    })().finally(() => { inflight = null; });
    return inflight;
  }
  function delay() {
    if (snap.transient === "RATE_LIMITED" || snap.code === "RATE_LIMITED") return BACKOFF_MS;
    // 401 / 沒登入:不狂打。下一次是給「用戶剛重新登入」用的(登入路徑會直接叫 refresh,不必等這個)
    if (snap.code !== "OK" || snap.transient) return POLL_BACKGROUND_MS;
    if (snap.machine.state === "none") return POLL_BACKGROUND_MS;   // 沒有雲端主機的人不必 15 秒問一次
    return foreground ? POLL_FOREGROUND_MS : POLL_BACKGROUND_MS;
  }
  // 全程只准有一條輪詢(稽核 N2):排下一次之前先清掉手上那個 timer——多出來的迴圈 stop() 清不到,會一直打到 app 結束
  function schedule() { if (timer) clearT(timer); timer = setT(() => { timer = null; loop(); }, delay()); }
  function loop() { if (!running) return; refresh(true).catch(() => {}).then(() => { if (running) schedule(); }); }
  // 電腦睡眠醒來:timer 沒跑、手上那份其實很舊了。太久沒成功同步就不算 alive,不管 snap 上怎麼寫
  const fresh = () => lastOkAt > 0 && now() - lastOkAt <= 3 * POLL_BACKGROUND_MS;

  return {
    // 懶啟動:第一次有人要雲端狀態才開始輪詢(還沒打開雲端視角的人不該每分鐘打 4 次 api)
    start() { if (running) return false; running = true; loop(); return true; },
    stop() { running = false; if (timer) clearT(timer); timer = null; },
    isRunning: () => running,
    // 回前景立刻要一份新的——但在途的那份本來就是新的(不重入)、剛打過不再打(快速切視窗)、被限速時乖乖等完退讓
    setForeground(on) { const was = foreground; foreground = !!on;
      if (!running || !foreground || was || inflight || now() - lastTryAt < MIN_GAP_MS || snap.code === "RATE_LIMITED" || snap.transient === "RATE_LIMITED") return;
      if (timer) clearT(timer); timer = null; loop(); },
    refresh: (force) => refresh(force === true),
    // 跟 daemon.js 的 status() 同形狀:trade.js 直接吃(report 只放這一份,不在 cloud 裡再複製一次)
    status() { const s = publicSnapshot(), report = s.report || null; delete s.report; const alive = !!snap.alive && fresh();
      return { alive, running: snap.code === "OK" && snap.machine.state === "running", report, lastExit: null, restarts: 0, cloud: { ...s, alive } }; },
    snapshot: publicSnapshot,
    // 寫入前問:key(畫面那時的 ownerKeyOf)是不是現在這個人、這台主機。鑰匙圈已換人但信封還沒換也算不是(同 sendStratPrefs);讀不到鑰匙圈不算換人
    isOwner(key) {
      let c = null; try { c = opts.getCreds(); } catch (_) { /* 讀不到 */ }
      return key === ownerKeyOf({ epoch, team_host: snap.team_host }) && (owner === null || whoOf(c) === null || owner === whoOf(c));
    },
    hostClaim: () => hostClaimOf(snap),
    /* 事件清單(點擊驅動:畫面問一次打一次)。跟狀態輪詢是兩個速率桶,所以不共用上面那組 inflight / 退讓。
       手上不留一份:不寫進這個閉包、不進 snapshot()、當然也不落地——直接回給呼叫端(同檔頭第 10 行)。
       **不碰 gen / owner**:動了的話,在途的那一輪狀態輪詢回來會對不上世代、把自己丟掉。
       換人只用本地的 who 比對(請求在路上時登出 / 換帳號 → 這份是上一個人的,丟掉)。
       自己的節流(同 refresh 的 MIN_GAP_MS,只是另一個桶):在途時共用同一個請求、兩次真的請求之間至少隔
       EVENTS_MIN_GAP_MS——renderer 寫壞的迴圈不能把 detail 桶打到 429(那會讓畫面長期停在「讀不到」)。
       擋下來的那一次回 UNREACH:這一輪確實沒讀到,但**不是**「沒有事件」。唯一的呼叫點自己就有 60 秒的閘,平常碰不到這裡。 */
    async events(days) {
      if (evInflight) return evInflight;
      let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
      const tok = c && c.token ? c.token : null;
      if (!tok || !c.appSecret) return UNREACHABLE();                 // 沒登入 / 舊登入也是「讀不到」,不是「沒有事件」
      if (now() - evLastTryAt < EVENTS_MIN_GAP_MS) return UNREACHABLE();
      evLastTryAt = now();
      const d = Math.max(1, Math.min(Math.floor(Number(days) > 0 ? Number(days) : 30), 90));
      evInflight = (async () => {
        let res = null;
        try { res = await opts.post(opts.apiBase + EVENTS_ENDPOINT, { token: tok, app_secret: c.appSecret, days: d, close_rows: 1, stop_notices: 1 }); } catch (_) { /* 連不上 */ }
        let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
        if (whoOf(cur) !== whoOf(c)) return UNREACHABLE();
        return interpretEvents(res);
      })().finally(() => { evInflight = null; });
      return evInflight;
    },
    /* 權益曲線與當日損益、組合績效(總覽分頁開著時 60 秒各問一次、切區間再問一次)。做法同事件清單:不留在這個閉包、
       不進 snapshot()、不落地;不碰 gen / owner;換人只用本地的 who 比對;各自的最小間隔 + 在途共用(readDetail)。
       回 { code: "OK" | "UNREACH", curve } / { code, perf }。 */
    overview: (days, currency, tray) => { const ep = epoch; return readOverview(days, currency).then((r) => { if (currency && !tray && r && r.code === "OK" && ep === epoch) shownCcy = { ep, v: currency }; return r; }); },
    // 總覽上一次讀到的計價幣(選單列的當日損益用同一個);還沒開過總覽、換人 = null
    overviewCurrency: () => (shownCcy.ep === epoch ? shownCcy.v : null),
    performance: readDetail(PERFORMANCE_ENDPOINT, interpretPerformance, PERF_UNREACHABLE, true),
    /* 「這台電腦」側的組合績效(spec overview-perf-and-flows A-4):q = { days, currency, venue, since }。device 由主行程從安裝 id 算
       (同 mobileview.js 上傳那一台),不收 renderer 給的。currency 必帶(api 缺了回 400)、venue 照 api 的字元集,不合就不打 */
    localPerformance(q) {
      const dev = opts.device ? opts.device() : null, venue = q && q.venue, since = q && q.since;
      if (typeof dev !== "string" || !DEVICE_RE.test(dev) || typeof venue !== "string" || !VENUE_RE.test(venue)) return Promise.resolve(PERF_UNREACHABLE());
      if (!(typeof q.currency === "string" && /^[A-Za-z]{2,8}$/.test(q.currency))) return Promise.resolve(PERF_UNREACHABLE());
      const extra = { device: dev, venue };
      if (typeof since === "number" && isFinite(since) && since >= 0) extra.since = since;
      return localPerf(q.days, q.currency, extra);
    },
    /* 手動調整出入金的寫入(spec overview-perf-and-flows B-7):side = cloud | local、op = mark | unmark。點擊驅動、不共用在途
       (每一次都是用戶按的;速率由 api 每帳號一桶擋)。local 另帶 device(主行程算)與 since。回 interpretFlowWrite 的形狀 */
    async flowWrite(side, op, q) {
      const body = flowBody(side, op, q);
      if (!body) return { ok: false, code: "BAD_REQUEST" };
      if (side === "local") { const dev = opts.device ? opts.device() : null; if (typeof dev !== "string" || !DEVICE_RE.test(dev)) return { ok: false, code: "BAD_REQUEST" }; body.device = dev; }
      let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
      if (!c || !c.token || !c.appSecret) return { ok: false, code: "NO_LOGIN" };
      let res = null;
      try { res = await opts.post(opts.apiBase + FLOW_ENDPOINTS[side][op], { token: c.token, app_secret: c.appSecret, ...body, ...(side === "cloud" ? claim() : {}) }); } catch (_) { /* 連不上 */ }
      let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
      if (whoOf(cur) !== whoOf(c)) return { ok: false, code: "NO_LOGIN" };
      return interpretFlowWrite(res);
    },
    /* 單支策略的報告(點擊驅動:側欄點一支打一次)。跟事件清單同一種做法:不留在這個閉包、不進 snapshot()、不落地,
       直接回給呼叫端;不碰 gen / owner;換人只用本地的 who 比對。名字是 renderer 給的雲端字串,原樣進 body(api 只當比對 key)。 */
    async strategy(name) {
      if (typeof name !== "string" || !name || name.length > 200) return STRATEGY_UNREACHABLE();
      if (stInflight && stName === name) return stInflight;
      let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到:當成沒登入 */ }
      const tok = c && c.token ? c.token : null;
      if (!tok || !c.appSecret) return STRATEGY_UNREACHABLE();
      stName = name;
      stInflight = (async () => {
        let res = null;
        try { res = await opts.post(opts.apiBase + STRATEGY_ENDPOINT, { token: tok, app_secret: c.appSecret, name }); } catch (_) { /* 連不上 */ }
        let cur = null; try { cur = opts.getCreds(); } catch (_) { /* 讀不到 = 沒登入 */ }
        if (whoOf(cur) !== whoOf(c)) return STRATEGY_UNREACHABLE();
        return interpretStrategy(res, name);
      })().finally(() => { stInflight = null; stName = null; });
      return stInflight;
    },
    // 只要 perf 的那一份(優化／回測前等更新績效的輪詢):每支各自在途共用,不跟 strategy() 那一格搶
    strategyLite(name) {
      if (typeof name !== "string" || !name || name.length > 200) return Promise.resolve(STRATEGY_UNREACHABLE());
      return readOnce(STRATEGY_ENDPOINT, "lite|" + name, { name, lite: 1 }, (res) => interpretStrategyLite(res, name), STRATEGY_UNREACHABLE);
    },
    /* 策略版本:q = { name, op: "get", n } | { name, op: "compare", a, b }。名字過 canon §9b 的閘門、版號只收正整數,
       其餘直接回讀不到(不打 api)。list 不開:摘要清單已經跟著 /cloud/strategy 的 versions 來了 */
    version(q) {
      const name = q && q.name, op = q && q.op, int = (v) => (Number.isInteger(v) && v > 0 && v <= 1000000 ? v : null);
      if (typeof name !== "string" || !VERSION_NAME_RE.test(name)) return Promise.resolve({ code: "UNREACH" });
      if (op === "get" && int(q.n)) return readOnce(VERSION_ENDPOINT, "get|" + name + "|" + q.n, { name, op, n: q.n }, interpretVersion, () => ({ code: "UNREACH" }));
      if (op === "compare" && int(q.a) && int(q.b)) return readOnce(VERSION_ENDPOINT, "cmp|" + name + "|" + q.a + "|" + q.b, { name, op, a: q.a, b: q.b }, interpretVersionCompare, () => ({ code: "UNREACH" }));
      return Promise.resolve({ code: "UNREACH" });
    },
    // 圖表分塊:q = { name, part: "manifest" } | { name, part: "chunk", cid }。名字同版本的閘門、cid 只收 0..49,其餘不打 api
    chart(q) {
      const name = q && q.name, part = q && q.part, cid = q && q.cid;
      if (typeof name !== "string" || !VERSION_NAME_RE.test(name)) return Promise.resolve({ code: "UNREACH" });
      if (part === "manifest") return readOnce(CHART_ENDPOINT, "m|" + name, { name, part }, (res) => interpretChart(res, part), () => ({ code: "UNREACH" }));
      if (part === "chunk" && Number.isInteger(cid) && cid >= 0 && cid < CHART_MAX_CHUNKS)
        return readOnce(CHART_ENDPOINT, "c|" + name + "|" + cid, { name, part, cid }, (res) => interpretChart(res, part), () => ({ code: "UNREACH" }));
      return Promise.resolve({ code: "UNREACH" });
    },
    // 報告(renderer/reports.js;spec-desktop-0.1.6 §1.1):清單 / 本體 / 圖各一支,回 { code: "OK" | "UNREACH", … }
    reports() { return readOnce(REPORTS_ENDPOINT, "", {}, interpretReports, REPORTS_UNREACHABLE); },
    report(id) {
      if (typeof id !== "string" || !REPORT_ID_RE.test(id)) return Promise.resolve(REPORT_UNREACHABLE());
      return readOnce(REPORT_ENDPOINT, id, { id }, (res) => interpretReport(res, id), REPORT_UNREACHABLE);
    },
    image(hash) {
      if (typeof hash !== "string" || !IMAGE_HASH_RE.test(hash)) return Promise.resolve(IMAGE_UNREACHABLE());
      return readOnce(IMAGE_ENDPOINT, hash, { hash }, interpretImage, IMAGE_UNREACHABLE);
    },
    /* 雲端 tab 側欄的順序 / 旗標(帳號上的 strat_order / strat_flags,同網頁工作頁拖過、掛過的那一份)。
       p 只帶有改的那一鍵、整份送,外加 renderer 手上那份信封的 epoch;形狀同 interpret 的清法(名字不套本機資料夾規則:雲端的名字是機器回報的)。
       一次只送一包(prefsChain):兩包是獨立的 POST,後送的先落地會讓伺服器留下舊的那包。
       epoch 對不上(renderer 的值是上一個人的)、或鑰匙圈已換人但信封還沒換(輪詢還沒 drop)→ NO_LOGIN,不把 A 的順序寫進 B。
       成功:作廢在途的狀態請求(它帶的是舊偏好)、把 api 回的清過值補進 snapshot 並推一次,畫面不必等下一輪輪詢。
       舊 api(還沒部署收這兩欄的版本)只收 base_currency,回 400 BAD_CURRENCY:記住、這個帳號之後不再送
       (舊 api 的這支跟 /cloud/command 共用限速桶,不白燒;新 api 已分開)。資料夾 strat_groups 另有一套舊 api 判斷(見 sendStratPrefs)。
       回 { ok, code: "OK" | "BAD" | "NO_LOGIN" | "UNSUPPORTED" | "RATE_LIMITED" | "REJECTED" | "FAIL", groupsOff? }——groupsOff = 寫入成功但 api 丟掉了資料夾,不可標資料夾已同步 */
    setStratPrefs(p) {
      const run = prefsChain.then(() => sendStratPrefs(p));
      prefsChain = run.catch(() => {});
      return run;
    },
    // agent 分資料夾(sendGroupOps):跟 setStratPrefs 排同一條,不跟畫面那包同時在路上
    applyGroupOps(ops, known, deadline) {
      const run = prefsChain.then(() => sendGroupOps(ops, known, deadline));
      prefsChain = run.catch(() => {});
      return run;
    },
    // 登出:立刻把手上的東西丟掉、通知畫面清掉,而且作廢還在路上的請求
    reset() { drop(); },
    _delay: delay,
  };
}

module.exports = { TEAM_CV_RE, ownerKeyOf, hostClaimOf, PREFS_ENDPOINT, createCloudHost, interpret, interpretEvents, interpretStrategy, interpretStrategyLite, interpretOverview, interpretPerformance, interpretFlowWrite, flowBody, LOCAL_PERFORMANCE_ENDPOINT, FLOW_ENDPOINTS, interpretReports, interpretReport, interpretImage,
  interpretVersion, interpretVersionCompare, VERSION_ENDPOINT, interpretChart, CHART_ENDPOINT, logicOf,
  ENDPOINT, EVENTS_ENDPOINT, STRATEGY_ENDPOINT, OVERVIEW_ENDPOINT, PERFORMANCE_ENDPOINT, REPORTS_ENDPOINT, REPORT_ENDPOINT, IMAGE_ENDPOINT, REPORTS_MAX, EVENTS_MAX, EVENTS_MIN_GAP_MS, POLL_FOREGROUND_MS, POLL_BACKGROUND_MS, BACKOFF_MS, MIN_GAP_MS };
