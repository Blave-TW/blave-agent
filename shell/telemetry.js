// Blave 電腦版 — 使用追蹤(主行程用)。每個事件與屬性值的語意、送出點:api/openclaw/desktop_telemetry_registry.json
//
// 只回答一件事:「哪一步發生了(或卡在哪一步)、什麼時候、哪個版本」;啟動真錢下單另記接的是哪一家(live_venue);本機自動下單停下來時記原因類別、模擬或真錢、跑了多久的區間(trade_stopped)。三十個事件、每個事件的屬性都是列舉——
// 這個檔**沒有任何自由文字的入口**:對話、策略碼、策略名、標的、金額、部位、金鑰、路徑進不來,
// 不是靠呼叫端自律,是 track() 只認下面這張表(api 端還有同一張白名單再擋一次)。唯一的表外屬性是 strat_* 的 sid:
// 只收 16 hex、由 strategySteps 用本機秘密對資料夾名算出(sidOf),名字本身照樣不出門。
//
// 送不出去就丟:不重試、不排隊、不擋任何功能;用戶在設定 › 隱私 關掉 → 一則都不送(含 app_first_open、含關掉那一刻已經排進去還沒出門的)。
// app 裡不做首次告知(Wei 2026-09-21;告知落在隱私權政策與設定 › 隱私那一段):預設開就送、關掉就停。
// 舊版狀態檔裡的 noticed 欄位照讀不壞、但不再有作用;「曾經關掉」的人更新後仍是關的。
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const TT = require("./traytext");

// 策略三步的 kind = 「型別.市場」(0.1.18):型別 A／B／C 照策略檔頭 `# Type:`、市場照 runtime strategy_reporter.strategy_market,
// 都由 runtime/local_daemon.strategy_kinds 判好寫進狀態檔,這裡只把市場換成短碼(`C.tw_index_futures` 超過 16 字)。
// 判不出來 = unk。這張對照表是唯一的一份;api 的 STRATEGY_KINDS 逐值逐序同 STRAT_KINDS
const STRAT_MARKETS = { crypto: "crypto", tw_index_futures: "tw_idx_fut", tw_stock_futures: "tw_stk_fut", tw_stock: "tw_stock",
  us_stock: "us_stock", forex: "forex", global_futures: "global_fut", mixed: "mixed" };
const STRAT_KINDS = ["A.crypto", "A.tw_idx_fut", "A.tw_stk_fut", "A.tw_stock", "A.us_stock", "A.forex", "A.global_fut", "A.mixed", "A.unk",
  "B.crypto", "B.tw_idx_fut", "B.tw_stk_fut", "B.tw_stock", "B.us_stock", "B.forex", "B.global_fut", "B.mixed", "B.unk",
  "C.crypto", "C.tw_idx_fut", "C.tw_stk_fut", "C.tw_stock", "C.us_stock", "C.forex", "C.global_fut", "C.mixed", "C.unk",
  "unk.crypto", "unk.tw_idx_fut", "unk.tw_stk_fut", "unk.tw_stock", "unk.us_stock", "unk.forex", "unk.global_fut", "unk.mixed", "unk.unk"];

const PBN_PROPS = { kind: ["charge_failed", "first_grace", "stop_cancel", "await_act", "delete_soon", "renew_due", "trial_ending", "terminated", "plan_ended"],
  stage: ["ended", "grace", "final", "stopped", "7d", "3d", "1d", "d1", "d4", "d7", "d11", "other"], level: ["P1", "P2"],
  action: ["update_card", "pay_due_usdt", "pay_next_usdt", "resume", "activate", "view_plan"] };   // 方案狀態橫幅三個事件共用(見 EVENTS 的 pbn_*)
/* 自動下單的系統通知種類(main.js notifWatch 給的原名)→ 送出去的短名;prop 欄 16 字,最長 11 + "." + 分級 4。
   隱私頁寫不含交易所,所以只有一家會有的併進通用的那一類(停損紀錄、查詢用完、停損沒帶過來、抵銷後補不回、兩家的金鑰、API 錢包到期),存進金庫沒有同類、記 other。新加的型別也要先問這一題。
   併成一則的(p1Merge)記 more,被併掉的不算 */
const NOTIF_KIND = {
  halt: "halt", halt_remind: "halt_again", unreach: "unreach", unreach_back: "back", order_error: "order_error", execution_interrupted: "exec_cut", execution_stuck: "exec_stuck",
  machine_restart_stopped: "restart", reconciler_hang_halted: "hang", accounts_runtime_missing: "acct_off", venue_stops_missing: "stops", protect_not_resized: "stops", close_order_cut: "stops",
  stop_records_unread: "rec_unread", stop_records_read: "back", order_unconfirmed: "unsure", order_unconfirmed_released: "late_fill", manual_close_required: "close_self",
  close_unconfirmed: "close_wait", close_quota_out: "close_wait", close_seen_filled: "close_seen", close_book_unclear: "close_book", position_left_open: "left_open", exit_leftover: "leftover",
  ledger_short: "book_short", ledger_short_unsure: "book_unsure", ledger_back: "book_back", netted_writeoff: "book_short", book_unplaced: "book_place", order_records_unread: "rec_unread",
  settings_unread_all: "rec_unread", hand_close_unread: "rec_unread", hand_close_broken: "hand_broken", clock_skew_hold: "clock_skew", tw_entry_hold: "entry_hold", tw_clock_unchecked: "clock_read", data_gap_exposed: "data_gap", strategy_failed: "data_gap",
  hl_vault_deposit: "other", broker_cert_expiring_live: "login", venue_login_blocked: "login", hl_key: "login", binance_key: "login", machine_woke: "woke", more: "more",
  boot: "boot", hidden: "hidden", paused: "paused", phone_halt: "phone_pause",
};
// 分級:[至少幾則, 名字],大的在前
const NOTIF_BUCKETS = [[21, "21"], [6, "6_20"], [2, "2_5"], [1, "1"]];
const NOTIF_DAYS = 7;   // 沒網路時最多留這麼多天還沒送的
const EVENTS = {
  app_first_open: null,
  app_open: null,            // 每次啟動送一則;api 以「每安裝每 UTC 日」去重(留存、版本觸及率靠它)
  connect_done: { kind: ["blave", "claude", "codex", "apikey"] },
  login_done: null,
  first_backtest_done: null,
  trade_started: { venue_kind: ["paper", "real"], mode: ["catch", "wait", "single"], pre: ["catch", "wait"] },   // mode / pre:0.1.58 啟動框(按下哪條、預選哪條)
  cloud_started: null,
  // 0.1.9 補「卡在哪一步」(研究 desktop-usage-2026-09-29 §5):屬性一律列舉,語意見 api 登記 JSON
  // *_free(0.1.22):綁卡前 30 TWD 額度用完、還沒綁卡時那組字(spec desktop-precard-credit §5.4);api 端同一份、同順序
  acct_card_shown: { card: ["pre_card", "pre_credit", "turn_card", "turn_credit", "pre_free", "turn_free"] },
  acct_card_click: { card: ["pre_card", "pre_credit", "turn_card", "turn_credit", "pre_free", "turn_free"] },
  acct_card_back: { state: ["ready", "no_card", "no_credit"] },
  turn_failed: { reason: ["402", "403", "429", "engine_missing", "other", "cap", "auth", "engine_old"] },   // cap = 自帶 API 金鑰撞到這一輪的用量上限(0.1.16);auth = 本機 CLI 沒登入(0.1.32);engine_old = 選的型號要更新的引擎(api 先收;0.2.8 還不會送)
  connect_failed: { kind: ["claude_login", "codex_login", "claude_gone", "codex_gone", "blave_oauth", "blave_cancel", "no_local",
    // 0.1.16 自帶 API 金鑰:「連結 / 儲存」驗不過(金鑰不認、餘額不足、連不到、其他);取消不算
    "apikey_key", "apikey_credit", "apikey_net", "apikey_other",
    // 0.2.14 從 blave_cancel 拆出來:等太久、在授權頁按拒絕;blave_cancel 只剩用戶自己取消
    "blave_timeout", "blave_denied"] },
  first_reply_done: { kind: ["blave", "claude", "codex", "apikey"] },
  // confirm = 方案制開通時 api 回 409 PLAN_CONFIRM_REQUIRED(畫面上的價跟現價對不上,重新問用戶);no_credit 也含方案扣款被拒
  plan_start_res: { result: ["ok", "no_card", "no_credit", "error", "confirm"] },
  update_failed: { stage: ["check", "download", "staging", "install", "other"] },
  // no_plan / plan_failed:方案制(api 切換之後)沒有含資料的方案、方案扣款失敗
  lib_blocked: { why: ["signed_out", "no_card", "no_balance", "unknown", "cloud_off", "ai_no_card", "ai_no_credit", "no_plan", "plan_failed", "agent_old"] },
  // 每日在線心跳:app 一直開著不重開的人沒有 app_open,靠它量到。事件本身就是「這台在線」;live = 本機對帳器在跑(含模擬)
  heartbeat: { live: ["on", "off", "retry", "halt"] },   // retry(0.2.3):對帳器在跑、讀不到帳戶滿 30 分重試中(沒有在下單);halt(0.2.5):掛著 HALT,不分誰按的
  // 引擎安裝(0.1.12;shell/enginesetup.js,主行程送):一輪真的有東西要裝的安裝跑完的結果(first / upd × done / net / other / timeout;
  // 只修 venv 連結的不送),以及選用的那組(美股資料)沒裝好(前綴是組別)。分兩個事件:同一輪會同時有 first_done 與美股失敗。
  // 0.1.39 起 Codex 引擎隨包(shell/codexpkg.js)沒裝好也記在這(codex_ 前綴;我們自己收掉的不送),成功記 feature_used codex_pkg_done
  // first_abort(0.1.52):第一次安裝裝到一半用戶結束 app,主行程 before-quit 送(main.js quitTelemetry,跟 app_quit 共用那段等待)
  engine_setup: { result: ["first_done", "first_net", "first_other", "first_timeout", "upd_done", "upd_net", "upd_other", "upd_timeout", "first_abort"] },
  engine_opt_fail: { result: ["us_net", "us_other", "us_timeout", "codex_net", "codex_disk", "codex_checksum", "codex_other", "codex_http",
    // 0.1.70 達錢行情的選用組(main.js OPTIONAL_DEPS tc = pyzmq;api 白名單要先上)
    "tc_net", "tc_other", "tc_timeout",
    // 0.2.12 MultiCharts 歷史資料的選用組(mc = pyppmd;api 白名單要先上)
    "mc_net", "mc_other", "mc_timeout"] },
  // 策略庫轉換(0.1.13;spec-0.1.13-library-conversion §8,renderer 送):本機「用這支」回合跑起來時那支的資料需求(未標 = unknown;雲端不送)、
  // 找點子框送出成功時從哪個入口來。匿名使用不加屬性:看 user_id 有無、同一 install_id 之後有沒有 login_done
  lib_pick: { data: ["none", "required", "unknown"] },
  idea_sent: { from: ["welcome", "lib_head", "lib_empty", "first_run", "ins", "ns"] },   // first_run(0.2.4):首開卡的次鈕〔上網找一支，不用綁卡〕送出(renderer/firstrun.js)。ins／ns(0.2.14):靈感捕捉頁、新增策略框的〔找靈感〕
  // 策略庫排序選單(0.1.49;spec library-sort-rows-2026-11-06 §7.2,renderer 送):選了不同的排序才送,by = 選中那項的 key(library.js LIB_SORTS 同一份)。
  // 不用裸的 feature_used:要知道大家選哪一種,才知道七項哪些該留。網頁 GA4 同名 lib_sort { by }
  lib_sort: { by: ["reco", "installs", "sample", "sharpe", "mdd", "annual", "newest"] },
  // 策略庫綁卡即購買(0.1.49;spec library-buy-with-bind §6、§9,renderer 送):start = 開了付款頁、ok = 買到、wallet = 刷了沒買成(錢在錢包)、
  // failed = 刷卡失敗。名字放不進 prop VARCHAR(16),所以一個事件帶 step;api desktop_telemetry 同一份,網頁 GA4 同名同值
  lib_bindbuy: { step: ["start", "ok", "wallet", "failed"] },
  // 策略庫一步開通(0.1.50;spec library-free-data-one-step §8,renderer 送;api desktop_telemetry 同一份,網頁 GA4 同名同值):
  // lib_bindplan = 沒卡沒試用的付款頁(框 ③;free／paid = 免費或付費策略,part = 方案成、策略沒成,wallet = 方案沒成、錢在錢包);
  // lib_cardplan = 有卡或錢包夠的框 ② 按 OK 之後的結果;lib_login_go = 訪客鈕登入後實際接到哪一步(cta = 回到主鈕、沒自動做;
  // pay = 開網站綁卡頁;pay_direct = 訪客 C 不出框直接開藍新付款頁)
  lib_bindplan: { step: ["start_free", "start_paid", "ok_free", "ok_paid", "part", "wallet", "failed"] },
  lib_cardplan: { step: ["ok_free", "ok_paid", "part", "failed"] },
  lib_login_go: { next: ["install", "pay", "pay_direct", "box", "cta"] },
  // 一鍵購買框按〔付 N〕之後的結果(0.1.53,renderer 送;api desktop_telemetry 同一份)。值同網頁 GA4 library_purchase_result,
  // already_purchased 放不進 prop VARCHAR(16) 改 already_owned;不帶 strategy_id／with_card(一個事件只有一格 prop)
  lib_buy_result: { result: ["success", "already_owned", "failed", "changed", "needs_topup", "no_card", "in_progress", "balance_negative"] },
  // 主要市場(0.1.54;spec market-pref-2026-11-09 §9,renderer 送;api desktop_telemetry 同一份、要先上):mkt_q = 連結畫面第二步
  // (shown 第一次畫出來、skip 按跳過、市場值 = 點了那一格),mkt_set = 設定 › 一般改了主要市場
  mkt_q: { act: ["shown", "skip", "crypto", "twstock", "txf", "usstock"] },
  mkt_set: { v: ["all", "crypto", "twstock", "txf", "usstock"] },
  // 改價 v3 付款框(0.1.57;renderer/planv3.js 送;api desktop_telemetry 白名單與登記 JSON 同一份、同順序,api 先上)
  acct_card_alt: { alt: ["paper", "running", "none"] },
  acct_card_alt_click: { card: ["pre_free", "turn_free"] },
  free_low_shown: null,
  ai_credit_line: { kind: ["low_trial", "low_period", "used_up", "topped"] },
  // plan_box 的 acct = 預檢卡／402 卡的〔綁卡〕(app.js acctAction 走 p3Route)
  plan_box: { from: ["data", "free", "low", "side", "welcome", "set", "cloud", "unlaunched", "retry", "model", "lib", "acct", "banner", "ud", "first_run"] },   // first_run(0.2.4)= 首開官方策略卡的綁卡試用／開通方案   // ud = 資料頁(Blave 那一列、補歷史擋下的框)開的
  // cycle = 這張單的週期(spec desktop-trial-annual §4;api 收在 EXTRA_PROPS、只進去重鍵);plan_cycle_toggle = 方案框或加購框切月繳／年繳,值真的變了才送,
  // box = 哪個框(spec desktop-addon-annual-0166 §4;0.1.65 不帶 = agent);addon_res 的 cycle = 加購框送出的週期
  plan_box_res: { step: ["trial_page", "pay_page", "paid_card", "paid_wallet", "repriced", "src_changed", "charge_fail", "busy", "net", "rate", "active"], cycle: ["monthly", "annual"] },
  plan_bind_res: { step: ["trial_ok", "plan_ok", "failed", "wallet", "trial_wallet", "refund", "unsettled", "dropped", "expired"], cycle: ["monthly", "annual"] },
  plan_cycle_toggle: { cycle: ["monthly", "annual"], box: ["agent", "addon"] },
  addon_res: { step: ["ok_full", "ok_prorated", "ok_free", "ok_convert", "bind_page", "repriced", "src_changed", "capped", "cap_down", "paid_no_srv", "charge_fail", "wallet_short", "net", "order_pending"], cycle: ["monthly", "annual"] },
  addon_pick: { tier: ["linux_starter", "linux_premium", "linux_max", "windows_starter", "windows_premium", "windows_max"] },
  auto_resume: { r: ["sent", "skip_new", "skip_state"] },
  // 0.1.59 海外(spec overseas-english-content §4;api desktop_telemetry 同一份、要先上):lib_mkt = 策略庫切到哪個市場分頁、lib_use_mkt = 從策略庫
  // 裝的策略是哪個市場(分不出來 unk)、wd_mkt = 「可以回測的資料」切到哪個市場分段(清單內部 tw／us 送出前換成 twstock／usstock)。
  // feature_used 的 lib_mkt_pick／library_use 照送;只有一格 prop,市場另開事件(同 lib_sort)。不送策略 id 或名稱
  lib_mkt: { v: ["all", "crypto", "txf", "twstock", "usstock"] },
  lib_use_mkt: { mkt: ["crypto", "txf", "twstock", "usstock", "unk"] },
  wd_mkt: { mk: ["crypto", "usstock", "twstock", "txf"] },
  // 0.1.59 聊天欄答案鈕(renderer/answers.js;spec chat-answer-buttons §9,api desktop_telemetry 同一份、要先上):畫出來(幾顆)、按鈕送出且回合
  // started／queued(第幾顆;一格 prop 放不下 n,分布看 answer_shown)、畫過但自己打字送出、按鈕送出那輪沒回覆沒收據就被停。不帶選項文字與問句
  answer_shown: { n: ["2", "3", "4"] },
  answer_sent: { pos: ["1", "2", "3", "4"] },
  answer_missed: { n: ["2", "3", "4"] },
  answer_undo: { n: ["2", "3", "4"] },
  // 0.1.59 自動迭代(spec agent-auto-iterate §8 與 11-18 裁定;主行程收 runtime 的 auto_iter chunk 後送,api 白名單同一份、要先上):
  // 一場跑完或中止記一則:auto_iter_done = 額度條.停止原因(good 夠好、cap 到輪數上限、time 30 分或牆鐘、steps 撞 100 步、credit 額度、
  // user 按停止、fault 故障、done 照流程收場);auto_iter_rounds = 改邏輯的輪數分桶。一格 prop 放不下兩維,拆兩個事件。不送績效數字
  auto_iter_done: { r: ["basic.good", "basic.cap", "basic.time", "basic.steps", "basic.credit", "basic.user", "basic.fault", "basic.done", "full.good", "full.cap", "full.time", "full.steps", "full.credit", "full.user", "full.fault", "full.done"] },
  auto_iter_rounds: { n: ["0", "1", "2_3", "4_6", "7_10"] },
  // 0.1.66 回測資料來源(spec agent-no-synthetic-klines §6;主行程收 runtime 的 bt_flagged chunk 後送,api 白名單同一份、要先上):
  // no_source = 回測沒有一筆成功且非空的公開 lib fetch;nomatch = 交易價有值不在這次抓到的同商品 lib 價格裡。只記不擋,不帶策略與標的
  bt_flagged: { why: ["no_source", "nomatch"] },
  // 0.2.12 搬 MultiCharts 策略(spec multicharts-import-2026-12-23 §5;主行程收 runtime 的同名 chunk 後送,api 白名單同一份、要先上):底稿與原始碼、
  // 歷史資料讀到什麼,一輪各最多一則。不帶策略名、商品、檔名、路徑
  mc_import: { r: ["read", "partial", "unread"] },
  mc_data: { r: ["ok", "none", "refused"] },
  /* 方案狀態橫幅(renderer/planbanner.js;設計 plan-notice-inapp-2026-12-01,api desktop_telemetry 同順序接在 bt_flagged 後、要先上):畫出來、按了鈕、按了關閉。
     同網頁 GA4 plan_banner_view／_click／_dismiss(名字放不進 16 字);kind 是 prop 那一格,三個值縮寫(first_period_grace、stopped_cancelled、
     awaiting_activation 超過 16 字),stage／level／action 在 api 是 EXTRA_PROPS(只進去重鍵)。不帶金額、時刻、期別 */
  pbn_shown: PBN_PROPS, pbn_click: PBN_PROPS, pbn_close: PBN_PROPS,
  // 0.1.15 偵測失敗(renderer 送,只在連結畫面偵測完時):本機那個 CLI 為什麼不能用。值由主行程 detectWhy 判,語意見 api 登記 JSON
  detect_fail: { why: ["claude_none", "claude_timeout", "claude_nonzero", "claude_badjson", "codex_none", "codex_shim", "codex_timeout", "codex_nonzero"] },
  // 本機策略的三步(0.1.18;主行程送,strategySteps):新建、第一次有回測、第一次配了錢(同雲端的 deployed;按下啟動下單另有 trade_started)。
  // 每支策略每步只送一次(本機記策略資料夾名的雜湊,名字不出門),升級那一刻已經在的只記不送。
  // 0.1.31 起另帶 sid(不在這張表,track() 另外加),api 據此每支一列
  strat_created: { kind: STRAT_KINDS },
  strat_backtested: { kind: STRAT_KINDS },
  strat_deployed: { kind: STRAT_KINDS },
  // 這台是筆電或桌機(0.1.28;主行程送,判法在 devicetype.js)。每天送:某次偵測失敗記成 unknown,隔天自己更正
  device_type: { kind: ["laptop", "desktop", "unknown"] },
  // 回合結束提示(0.1.30;主行程 main.js replyCue / replyNotifySet):該型系統通知真的出了(show)、點了、作業系統關了通知(failed)、
  // 設定 › 一般切開關。不帶對話標題、摘錄或對話 id
  reply_notif: { act: ["done", "await", "fail", "click", "os_off", "on", "off"] },
  // 0.1.35 本機 AI 登入失敗(renderer 送,turn_failed 記 auth 的那一輪):why = 引擎_來源_狀態,判法在 renderer/app.js authFailSrc／authFailWhy。
  // probe 判成已登入或問不到不算 auth,所以沒有 *_probe_in／_unk;Codex 的失敗只走 error chunk,只有 probe
  auth_fail: { why: ["c_nologin_in", "c_nologin_out", "c_nologin_no", "c_nologin_unk", "c_401_in", "c_401_out", "c_401_no", "c_401_unk",
    "c_403_in", "c_403_out", "c_403_no", "c_403_unk", "c_probe_out", "c_probe_no", "x_probe_out", "x_probe_no"] },
  // Claude 的登入方式(主行程 saveConnection／開 app、renderer 回合後問 CLI 時送):值由 cliAuthHow 從 authMethod 換來
  cli_auth: { how: ["claude_ai", "api_key", "api_key_helper", "oauth_token", "third_party", "none", "other"] },
  // 改金鑰驗證碼(0.1.37;renderer 送,trade.js kcNext):驗證碼那一格出現、碼過了關卡、錯太多次被鎖。不帶碼、不分交易所
  key_verify: { step: ["shown", "ok", "locked"] },
  // 0.1.52 新人流失調查(spec desktop-telemetry-gaps;api 先上,值逐序同 api):
  // data_card_shown = 資料卡真的畫出來(renderer/app.js dataCardSync;trial 綁卡免費試用、no_trial 沒有含資料的方案)
  data_card_shown: { state: ["trial", "no_trial"] },
  // app_quit = before-quit 時在哪個畫面(main.js quitTelemetry,畫面由 renderer/app.js quitScreen 判;問不到 = other)
  app_quit: { screen: ["connect", "workspace", "library", "settings", "other"] },
  // app_crash(main.js 的 crash 那一段,判法 createCrashWatch / sessionOpen):不帶錯誤原文、堆疊、路徑
  app_crash: { kind: ["rend_crash", "rend_oom", "rend_killed", "rend_launch", "gpu_gone", "main_exc", "main_rej", "unresp", "unclean_exit"] },
  // engine_fail = 引擎安裝失敗那一步的原因,跟 engine_setup 同送(enginesetup.js engineFailWhy)
  engine_fail: { why: ["pre", "ws_disk", "ws_perm", "ws_other", "venv_spawn", "venv_ensurepip", "venv_exit", "venv_timeout",
    "sdk_net", "sdk_nowheel", "sdk_resolve", "sdk_hash", "sdk_disk", "sdk_perm", "sdk_other", "sdk_timeout",
    "pkg_net", "pkg_nowheel", "pkg_resolve", "pkg_hash", "pkg_disk", "pkg_perm", "pkg_other", "pkg_timeout"] },
  // turn_fail_why = turn_failed 記 other 的那一輪另送細項(renderer/app.js turnFailWhy)。timeout 只在 errTail 認得出時才有。
  // wall_clock 不等於失敗:滿 35 分鐘、但講過話的那種也送(沒有 turn_failed)
  turn_fail_why: { why: ["no_reply", "exit_nonzero", "err_chunk", "err_card", "timeout", "network", "limit", "credit", "plan", "model", "http4xx", "wall_clock"] },
  // 回合失敗卡(renderer/app.js kfShow;spec desktop-turn-failed-2026-11-29 §7;api 先上,值逐序同 api)。
  // fault_shown 的 k = 卡.來源:up 模型服務沒回應、ns 沒跑起來、part 中途斷了、max 步驟超限、net 連不上;chunk／text 引擎原文／exit 非 0 結束／none
  fault_shown: { k: ["up.chunk", "up.text", "ns.chunk", "ns.text", "ns.exit", "ns.none", "part.chunk", "part.text", "part.exit", "part.none", "max.chunk", "net.text", "net.exit"] },
  // fault_act = 按了卡上的鈕或展開「錯誤訊息」;fault_again = 這張卡所在的那一輪是從失敗卡的〔再送一次〕送出的;fault_recover = 出過卡的那條分頁下一輪正常結束
  fault_act: { on: ["up_resend", "ns_resend", "net_resend", "check", "narrow", "details"] },
  fault_again: { kind: ["up", "ns", "part", "max", "net"] },
  fault_recover: { kind: ["up", "ns", "part", "max", "net"] },
  // 首開 A/B 分到哪一組(renderer/market.js abFirstLoad;mainmarket.js abPick 對半分那段才送;api 先上)。每安裝一次,當分母;
  // 第一個回覆、做出策略照舊看 first_reply_done／strat_created,用 install_id 接這一列分組
  ab_first_reply: { g: ["a", "b"] },
  // 用了哪個功能:名字是白名單(每個名字的說明在 api/openclaw/desktop_telemetry_registry.json;api 端 desktop_telemetry.EVENTS 同一份),
  // api 每安裝每 name 每 UTC 日去重(chat_sent、tv_draw_sent 另分 src、clarify_* 另分屬性,見 FEATURE_EXTRA)——回答「誰、哪天、用過哪些功能」,不做逐點擊計數。library_* 的送出點在 renderer/library.js(libTrack),
  // reports_* 在 renderer/reports.js、strategy_new 在 renderer/newstrategy.js(都經 libTrack)。
  // library_comm:0.1.6 起沒有送出點(社群段平鋪了),但 0.1.5 舊外殼還在送、api 端要繼續收,兩端順序又要一致——等 0.1.5 退場再拿掉
  // settings_datasrc:0.1.71 起停送(設定 › 資料來源那一類拿掉,金鑰搬進資料頁);0.1.70 以前的外殼還在送,同 library_comm 留著
  feature_used: { name: ["report_backtest", "report_trades", "report_scan", "report_code", "scan_requested",
    "trade_overview", "trade_positions", "trade_assets", "trade_history", "trade_settings", "strategy_picker",
    "handoff_cloud", "handoff_pull", "view_cloud", "chat_sent", "chat_stop", "settings_datasrc", "settings_plan", "library_open", "library_use", "library_comm",
    "reports_list", "reports_read", "reports_ask", "strategy_new",
    // 內建瀏覽器(0.1.7):browser_agent 由主行程送(回合內 agent 第一次呼叫瀏覽器工具),其餘在 renderer/browser.js
    "browser_agent", "browser_handoff", "browser_read", "browser_wall", "browser_back", "browser_sum", "browser_takeover", "browser_source", "browser_url",
    // 雲端群益開通(renderer/capital.js;spec-capital-connect-v2 §5):每開一次框每個名字最多一次,失敗不埋
    "cap_form_saved", "cap_setup_done", "cap_pfx_upload", "cap_sign_open", "cap_ready", "cap_rdp_open",
    // 報告區讀本機報告時從報告推(renderer/reports.js rptTrackKind):內建範本晨報、news block 的管道
    "morning_tw", "morning_crypto", "news_web", "news_licensed",
    // 報告公開分享(renderer/report-share.js;0.1.8):公開 / 更新成功、取消成功、按「複製連結」
    "share_publish", "share_revoke", "share_copy",
    // 策略轉出(renderer/export.js;0.1.8):確認框送出且回合跑起來(依平台)、程式碼分頁複製、下載…存好、在程式碼分頁看轉出檔
    "export_pine", "export_xq", "export_mc", "export_copy", "export_save", "export_view",
    // 策略版本(0.1.8;renderer/versions.js):開選單、進時光機、開比較框、還原送出、守門框送出分岔
    "version_menu", "version_view", "version_compare", "version_restore", "version_fork",
    // 聊天結果卡(renderer/results.js;0.1.8):按卡上的鈕(報告 / 策略),回合結束自己出卡不算;report_pdf = 報告「存成 PDF」
    "result_report", "result_strategy", "report_pdf",
    // 設定 › 公開連結(renderer/report-sharelist.js;0.1.8):切到那個分類、清單畫出來時
    "share_list_open",
    // 送進 TradingView(renderer/pine-install.js;0.1.8):按了送進、貼好交接、回傳結果送出、請 agent 修 / 貼送出、找不到編輯器、編譯沒過
    // tv_read / tv_fix / tv_fail_compile:0.1.8 流程改成停在交接之後沒有送出點(回傳結果、請 agent 修、檢查結果三個入口拿掉);
    // 名字留著——舊版外殼還在送、api 端照收,兩端逐字比對連順序都比
    "tv_send", "tv_pasted", "tv_read", "tv_fix", "tv_agent_paste", "tv_fail_editor", "tv_fail_compile",
    // 內建瀏覽器「用系統瀏覽器開」(renderer/browser.js;0.1.8):按了就記,不記網址
    "browser_open_ext",
    // 建議下一步(0.1.9;renderer/suggest.js):suggest_shown = 0.1.31 起是輸入框灰字第一次真的畫出來(同一句藏了再出現不重送)。不送句子本身。
    // suggest_clicked 0.1.31 起無送出點(點了就送的建議列拿掉、改成填入),0.1.9–0.1.30 的外殼還在送;等它們退場,外殼、api 白名單、登記 JSON 三處一起拿
    "suggest_shown", "suggest_clicked",
    // 設定 › Agent 規則(renderer/rules.js;0.1.9):切到那個分類、新增或編輯存成功、刪除成功、回覆語言改成功。背景同步不埋
    "settings_rules", "rules_save", "rules_delete", "reply_lang_set",
    // 樣本外驗證(0.1.10;renderer/app.js):點分頁(同 report_scan)、確認框送出且回合跑起來(同 scan_requested)
    "report_wf", "wf_requested",
    // 更新提示(0.1.10;main.js):「重新啟動以完成更新」真的走下去(直接裝、或下單中確認後)、搬到「應用程式」那一問按了「移」。主行程送
    "update_restart", "app_move",
    // 安裝進度卡(0.1.12;renderer/engine.js engRetry):按了卡上的「重試」(送下一句時自動再試的不算)
    "engine_retry",
    // pick_gate_lock:0.1.12 起無送出點(市場檢查出貨前整個拿掉);名字留著,api 白名單已登記、兩端逐字比對連順序都比
    "pick_gate_lock",
    // 策略庫成功筆記(0.1.12;renderer/library.js):閱讀頁內文第一次畫成功
    "library_note",
    // 內建瀏覽器的交還鈕(0.1.12;renderer/browser.js):聊天那一列那顆按了就記(不管有沒有 need;browser_handoff 照舊)。
    // browser_hb_head(標題列那顆)0.1.20 起無送出點——A 案把鈕搬進請求卡(browser_hb_card,表尾);名字留著,
    // 0.1.19 以前的外殼還在送、api 要繼續收、兩端順序要一致,等那些外殼退場再三處(外殼、api 白名單、登記 JSON)一起拿
    "browser_hb_head", "browser_hb_chat",
    // 部位表點策略名開那支的進出場紀錄(0.1.12;renderer/trade.js trStratOpen):真的換頁才送,點下去才發現不在的不送
    "trade_strat_open",
    // 策略庫轉換(0.1.13;renderer/library.js libTurnEnd / libCloudChanged):「用這支」那一輪結束、清單真的多了一支(或覆蓋同名那支);
    // 本機那一輪結束了但沒看到新策略
    "lib_installed", "library_no_new",
    // 下單 UX(0.1.13;renderer/trade.js,ux-order-1-4-5 §4):第 3 級槓桿勾了而且存成功、部位表「N 支策略」拆解被打開。不帶金額
    "trade_lev_ack", "trade_net_open",
    // 部位表拒單那一行的「請 agent 查原因」(0.1.13;order-copy #14 §4.4):填進聊天框才算(不送出)
    "trade_err_ask",
    // 建議下一步的關閉(× 或 Esc 收掉):0.1.31 起無送出點(× 拿掉、Esc 不再埋),0.1.30 以前的外殼還在送;退場同 suggest_clicked
    "suggest_closed",
    // 關於第二行「更新雲端主機」(0.1.15;renderer/app.js upCloudUpdate / upCloudSend):按下(含投資組合被鎖那一行的雲端入口)、
    // 確認或直接送出且回合真的跑起來、確認框沒按主鈕就收掉
    "cloud_upd_open", "cloud_upd_ok", "cloud_upd_cancel",
    // 缺資料來源金鑰(0.1.15;renderer/app.js rpGoDataSrc):按策略頁缺金鑰那一格(與送上雲端缺金鑰那一行)的鈕,不帶來源名。
    // 0.1.70 以前 = 開 設定 › 資料來源;0.1.71 起 = 就地開加金鑰框(跟 ud_key_saved from=strat|handoff 一除就是開框到存好)
    "missing_key_go",
    // 自帶 API 金鑰(0.1.16;renderer/apikey.js):按 API 金鑰那一列的「設定」(連結畫面或設定 › 模型接入)。測試成功 = connect_done kind=apikey
    "apikey_setup",
    // 綁卡／儲值入口(0.1.16;預檢卡與 402 卡另有 acct_card_click):bind_* 鈕字是綁卡、topup_* 是儲值／加值,後半是入口——
    // set = 設定 › 帳號與方案(含錯誤列的鈕)、data = 沒有資料權限卡、cloud = 雲端開通頁與雲端停機的加值鈕、lib = 策略庫閘門與買策略沒卡那一框。
    // 送出點 renderer/app.js bindGo(…)、renderer/library.js libTrack;策略庫 unknown(「帳號與方案」描邊鈕)不記
    "bind_set", "topup_set", "bind_data", "topup_data", "bind_cloud", "topup_cloud", "bind_lib", "topup_lib",
    // 歡迎頁的資料清單(0.1.17;renderer/welcome.js):點一列、那一句落進輸入框(不送出);按「看全部資料」(外開網站的資料文件頁)
    "welcome_data_row", "welcome_data_all",
    // 聊天附件(0.1.17;renderer/app.js submitMessage):帶附件的那一句回合真的跑起來才送,只分來源不記檔名——
    // attach_paste = 在輸入框貼上剪貼簿的(不分圖或檔)、attach_image = 選檔 / 拖放的圖(mime image/*)、attach_file = 選檔 / 拖放的其他檔
    "attach_file", "attach_image", "attach_paste",
    // 0.1.18 統一本機開通(renderer/president.js):每開一次框每個名字最多一次、失敗不埋;pres_first_start = 第一次真錢啟動的確認框按了繼續
    "pres_form_saved", "pres_tcem_open", "pres_cert_ok", "pres_probe_ok", "pres_ready", "pres_first_start",
    // 方案制(api 切換之後;renderer/app.js、library.js):開通成功時選的週期(月繳／年繳)、沒有資料權限卡與策略庫閘門的「看方案」、
    // 方案扣款失敗時的「重新付款」(外開網站方案頁)、「API 方案」(外開定價頁)
    "plan_monthly", "plan_annual", "plan_data", "plan_lib", "plan_repay", "api_plan_open",
    // 試用格的〔到網站取消試用〕/〔到網站恢復試用〕(renderer/app.js;外開網站用量頁,按下就記)
    "trial_cancel_web", "trial_resume_web",
    // 方案制要雲端主機時的〔到網站開雲端主機〕(renderer/app.js cloudWebGo;方案頁與雲端開通頁共用,按下就記)
    "cloud_open_web",
    // 方案有效、沒有主機那一格的〔前往網頁管理〕(renderer/app.js;外開網站方案頁,取消／換卡在那邊;按下就記)
    "plan_manage_web",
    // 側欄整理(0.1.20;renderer/stratflags.js):面板裡按了色塊或「移除旗標」且值真的變了、拖拉落點≠起點或 Alt+↑/↓ 真的移了一格。
    // 本機與雲端 tab 共用同兩個名字(雲端 tab 0.1.20 只讀,還沒有送出點)
    "strat_flag_set", "strat_reorder",
    // 內建瀏覽器請求卡上的「好了，交還 agent」(0.1.20 A 案;renderer/browser.js brAsk):接手中按了就記(驗證、登入、送出、上傳都同一顆)
    "browser_hb_card",
    // 更新績效(0.1.21;renderer/perf.js perfClick):上線中策略回測數據分頁 meta 列尾那顆,指令真的送出且機器排進佇列(ack started)才送;不帶策略名
    "perf_update",
    // 統一本機開通「找不到憑證」分兩條路(0.1.23;renderer/president.js):按「已經有憑證」就記(每開一次框一次;申請新憑證那條沿用 pres_tcem_open)
    "pres_have_cert",
    // 台指期換執行合約(0.1.24,同網頁 gaEvent contract_switch):策略組合 › 配置／優化的合約下拉選了另一個合約;不帶口數
    "contract_switch",
    // 策略組合頁(0.1.24;renderer/portfolio.js):打開這一頁、金額存成功(沒連交易所也算)、優化分頁跑優化／跑回測(ack 成功)、
    // 套用金額(開確認框那一下)、部位大小框開／確定(只記名字,不帶方法或數字)
    "portfolio_open", "portfolio_save", "mg_opt_run", "mg_bt_run", "mg_apply", "mg_sizing_open", "mg_sizing_set",
    // 配置存好、還沒在下單時按「到自動下單啟動」(post-connect-flow 第 10 列):看配置後多少人走到啟動
    "cfg_go_start",
    // 跑優化／回測前在等更新績效時按「先用目前數字跑」(Wei 10-14,同網頁)
    "mg_run_now",
    // 設定 › 顯示幣別改了帳號的 base_currency 偏好(Wei 10-14;只記名字,不帶幣別)
    "display_ccy_set",
    // 策略頁說明行尾「策略邏輯」點開(0.1.24;renderer/app.js);收起不記,不帶策略名
    "strategy_logic",
    // 多檔附件(0.1.25):attach_multi = 一則帶 2 個以上、回合真的跑起來才送;attach_limit_hit = 加檔時撞到檔數或合計上限(只記名字,不帶個數或大小)
    "attach_multi", "attach_limit_hit",
    // 自動下單 › 部位的霧卡(0.1.26;renderer/portfolio.js poFog):按〔選擇策略〕／〔新增策略〕就記(勾了沒存那張的〔設定金額〕也記 trade_fog_pick,同網頁);頁首同一件事的鈕不算(分開看卡有沒有人按)。
    // 網頁 GA4 同一件事叫 trade_pos_fog_pick／trade_pos_fog_new(這裡 name 上限 16 字)
    "trade_fog_pick", "trade_fog_new",
    // 下單方式(0.1.26,自動下單 › 設定):整個組合的下單方式改了、機器 ack 成功才送(不帶選了哪一種)
    "exec_set",
    // 策略組合 › 配置／優化區段標籤旁的問號外開教學(0.1.26;renderer/trade.js poHelpGroup):一顆一個名字,網頁 GA4 portfolio_help_open 另帶 tab
    "po_help_cfg", "po_help_opt",
    // 策略庫市場選單(0.1.26;renderer/library.js libMktPick):選了不同的市場才送,重選同一項不送;不帶選了哪個市場。網頁 GA4 同一件事是 library_filter_change(filter=market)
    "lib_mkt_pick",
    // 歡迎頁起手句(0.1.26–0.1.33):starter_* 六個本版起沒有送出點(0.1.34 換成①的策略卡 wcard_*),0.1.33 以前的外殼還在送,api 兩端逐字比對,留著;
    // wd_fold_open = 點開「可以回測的資料」(renderer/welcome.js,照舊有送出點)
    "starter_crypto", "starter_tw", "starter_txf", "starter_fill", "starter_new", "starter_no_new", "wd_fold_open",
    // 按下「登入 Blave」、瀏覽器打開之前(0.1.26;renderer/app.js blaveGo / blaveLoginFlow / planLogin):對 login_done 算 app 帶去網頁登入／註冊的完成率
    "login_click",
    // 進出場紀錄的交易地圖(0.1.27;renderer/report-trades.js):點清單一列跳到那段部位、點圖上箭頭、用交易地圖移範圍(拖、點、方向鍵)。取消選取不記
    "trades_row_pick", "trades_mark_pick", "trades_map_move",
    // 回合中的鎖(0.1.27;renderer/busy.js,設計 spec busy-lock-2026-10 §4):點了被鎖的更新／績效刷新或再跑一次／回覆中那條的刪除／切換或新對話／
    // 送一句話(Enter、送一句的鈕)／還原／刪策略各一個名字;lock_fix = 按了原因句的補救(停止／查看)。lock_switch 第二期(多對話並行)起不再送;
    // lock_send 仍在送:送一句被擋、寫在輸入框上方那一行(busy.js busySendTell)、回合中按新增報告(reports.js rptBusyTell)、
    // 更新雲端主機被那條回合擋下(busy.js BUSY_FEATURE 的 cloudUpd)
    "lock_update", "lock_perf", "lock_chat_del", "lock_switch", "lock_send", "lock_fix", "lock_restore", "lock_del",
    // 策略頁首「加到策略組合」(0.1.27;renderer/portfolio.js poAdd,spec tw-holdings-a1 §9):po_add = 按了填色那顆、po_add_go = 已在組合裡的描邊「到策略組合」;
    // po_add_saved = 從那顆進來的草稿存成功(trSaveAmounts);po_save_orders = 存金額框按的是「儲存並下單」且存成功。不帶策略名與金額
    "po_add", "po_add_go", "po_add_saved", "po_save_orders",
    // 防睡(spec desktop-keep-awake):awake_cloud_go = 啟動確認框細節裡「改用雲端主機」;awake_off = 設定 › 一般的防睡開關切成關
    "awake_cloud_go", "awake_off",
    // 群益本機開通的憑證那一段(0.1.28;renderer/capital_local.js,spec desktop-capital-new-cert §5;雲端視角的 cap_* 已用掉,本機一律 capl_):
    // capl_have_cert = 按「已經有憑證」;capl_wiz_open = 精靈真的打開了;capl_wiz_anyway = 系統地區不是繁中、按「還是要開」而且打開了;
    // capl_cert_new = 這次開框裡偵測到開精靈前沒有的那張、私鑰用得了。每開一次框每個名字最多一次、失敗不埋、不帶到期日或任何值
    "capl_have_cert", "capl_wiz_open", "capl_wiz_anyway", "capl_cert_new",
    // 群益本機帳密之後(同統一 pres_* 的對應):capl_form_saved = 帳密存好並綁上;capl_setup_done = 這次開框看到元件裝好;capl_probe_ok = 這次開框確認帳密過了;
    // capl_sign_open = 按「開啟簽署頁」;capl_ready = 完成那一態按「完成」
    "capl_form_saved", "capl_setup_done", "capl_probe_ok", "capl_sign_open", "capl_ready",
    // 外觀(0.1.28;renderer/app.js):theme_system / _light / _dark = 設定 › 一般改了外觀、值真的變了;
    // theme_light_seen = 畫面實際顯示成淺色(開 app 或當天切過去;每安裝每日一次,回答「多少人實際在用淺色」)
    "theme_system", "theme_light", "theme_dark", "theme_light_seen",
    // 沒綁卡的預檢卡與 402 卡上的「用加密貨幣轉帳儲值」(0.1.28;renderer/app.js acctCrypto):按下就記,不分哪張卡
    "crypto_topup",
    // 0.1.28 設定 › 隱私「在手機 App 上查看這台電腦的部位」開關切成開 / 關(主行程 mobile-view-set 送,真的切換了才送)
    "mobile_view_on", "mobile_view_off",
    // 歡迎頁入門步驟(0.1.28;renderer/welcome.js,spec agent-onboarding-e-f §5):onb_go_po = ③的鈕(0.1.29 起是到策略組合頁開選擇策略框);
    // onb_reopen = 點完成那一行重新展開;onb_replay = 設定 › 一般〔重看〕(0.1.30 拿掉,0.1.29 以前的外殼還在送);onb_done = 0.1.29 起當下做完③(三步、不分市場;既有用戶上線那天直接進完成後首頁的不送)。
    // onb_mkt_* / onb_go_paper / onb_go_trade / onb_done_trade / onb_done_tw:0.1.28 的市場題與④,0.1.29 起沒有送出點,0.1.28 還在送(tests/check_shell_telemetry.js LEGACY)。
    // onb_go_po / onb_reopen / onb_done 0.2.4 起也沒有送出點(spec first-run-one-answer §3),0.2.3 以前的外殼還在送;等它們退場再三處(這裡、api 白名單、check_shell_telemetry DROPPED)一起拿
    "onb_mkt_crypto", "onb_mkt_tw", "onb_mkt_txf", "onb_go_po", "onb_go_paper", "onb_go_trade", "onb_reopen", "onb_replay", "onb_done_trade", "onb_done_tw", "onb_done",
    // 連接框(0.1.28;renderer/trade.js):cx_open = 打開(不分從哪裡開);cx_paper_ok / cx_real_ok = 模擬／真實帳戶綁定成功(群益、統一走各自的 cap_* / pres_*)
    "cx_open", "cx_paper_ok", "cx_real_ok",
    // 歡迎頁右欄的試用文字鈕(0.1.28;renderer/welcome.js wdNote,方案制、有試用資格又沒卡):按下直接開瀏覽器綁卡頁(bindGo)
    "bind_welcome",
    // 啟動還沒生效時按「暫停下單」、確認框打開(0.1.29;renderer/trade.js trAskStop)。同網頁 GA4 trade_stop_while_starting(名字超過 16 字,電腦版縮寫)
    "trade_stop_start",
    // 雲端視角的歡迎頁(0.1.30;renderer/welcome.js):同 onb_go_po / onb_reopen / onb_done,看著雲端時才送;雲端的完成事件只在看著雲端時判到才送。0.2.4 起沒有送出點,退場條件同上
    "onb_go_po_cloud", "onb_reopen_cloud", "onb_done_cloud",
    // 建議下一步 v2(0.1.31;renderer/suggest.js):suggest_filled = 用 Tab 或 → 填入;回合真的跑起來時結算(app.js r.started)——
    // suggest_sent / suggest_sent_ed = 填入後原句／改過字送出,suggest_missed = 灰字出現過、自己打字送出,suggest_reduced = 連續 5 次沒用、只剩導航句的那一刻;
    // suggest_off / suggest_on = 設定 › 一般 › 建議下一步 關掉／打開。都不帶句子
    "suggest_filled", "suggest_sent", "suggest_sent_ed", "suggest_missed", "suggest_reduced", "suggest_off", "suggest_on",
    // 0.1.33 第一次對話 modal(renderer/intro.js):真的顯示出來(同一刻寫 introSeen)、主鈕送出且回合跑起來、✕／Esc 關掉、〔我有想法，自己打〕
    "intro_shown", "intro_send", "intro_close", "intro_type",
    // 0.1.33 綁卡前額度只能用 DeepSeek V4 Pro(renderer/app.js):點了鎖住的型號列、撞到鎖的錯誤卡上按綁卡
    "mp_locked_click", "bind_model",
    // 成交測試分頁:切到分頁(renderer/app.js 分頁列)、表頭換指標且值有變(report-xt.js 經 opts.onMetric)、
    // 霧卡〔更新績效〕ack 排進佇列(perf.js perfClick;回測數據分頁那顆照舊是 perf_update,web 同一顆是 perf_update_request placement exec_test)
    "report_xt", "xt_metric", "perf_update_xt",
    // 歡迎頁①策略卡(0.1.34;renderer/library.js libSend、welcome.js wcCard):從卡確認後回合真的跑起來、點策略名開詳情;雲端視角寫進名字。
    // 0.2.4 起沒有送出點,0.2.3 以前的外殼還在送;等它們退場再三處(這裡、api 白名單、check_shell_telemetry DROPPED)一起拿
    "wcard_use", "wcard_use_cloud", "wcard_open", "wcard_open_cloud",
    // 0.1.34 回覆音(renderer/app.js):設定 › 一般切「提示音」開／關;回合結束該響時真的響了／resume 後仍不是 running 沒響
    "reply_snd_on", "reply_snd_off", "reply_snd_play", "reply_snd_block",
    // 0.1.35 本機 AI 登入成功(renderer/app.js):連結畫面按登入後偵測確實已登入、聊天裡登入卡按登入回 ok
    "claude_login_ok", "codex_login_ok",
    // 0.1.36 更新膠囊與排程自動更新(renderer/app.js;upd_sched_run 是 main.js scheduledInstall):膠囊當天第一次畫出、按膠囊、
    // 更新 modal 按取消、設定開關切開／關、排程真的觸發重開(install 前)
    "upd_pill_shown", "upd_go_pill", "upd_cf_cancel", "upd_sched_on", "upd_sched_off", "upd_sched_run",
    // 0.1.36 登入額度用完卡片的〔改用 Claude Code 或 Codex〕(renderer/app.js):按了開連結本機 AI 的 modal、從那個 modal 換成功
    "acct_local_open", "acct_local_use",
    // 0.1.37 對話分頁與並行回合(同 api openclaw/desktop_telemetry.py 那 16 個、同順序;api 先上):分頁與歷史八個(renderer,下一段)、
    // 同時在跑的回合數當天第一次到 2／4／8、雲端名額滿進排隊／取消排隊、內建瀏覽器租約要等／等到逾時(main.js)、手機來的對話開成分頁(通道上線才送)
    "tab_new", "tab_close", "tab_close_busy", "tab_switch", "tab_overflow", "hist_open", "hist_search", "hist_resume",
    "chat_par2", "chat_par4", "chat_par8", "chat_queued", "queue_cancel", "br_wait", "br_busy", "tab_remote",
    // 0.1.37 設定 › 連結 QR 底下的商店名稱(renderer/app.js mvQr):按了、開系統瀏覽器之前送。掃 QR 在手機上發生、這裡看不到
    "app_link_ios", "app_link_android",
    // 0.1.38 側欄策略資料夾(renderer/stratgroups.js、stratflags.js):操作成功才送,不帶資料夾名、策略名或哪個 emoji;
    // spec 原名 strat_folder_* 超過 prop VARCHAR(16),縮成 sfolder_*。api 白名單同順序,接在 0.1.37 的 app_link_android 之後
    // sfolder_auto:0.1.45 起無送出點(拿掉建市場資料夾),0.1.44 以前的外殼還會送,留到它們退場
    "sfolder_create", "sfolder_auto", "sfolder_rename", "sfolder_emoji", "sfolder_reorder", "sfolder_delete", "sfolder_toggle", "sfolder_move",
    // 0.1.39 手機 App 跟這台電腦對話(spec mobile-agent-chat-mvp §7;主行程 relay.js 送):phone_chat_on／off = 從關打開成功／關掉;
    // phone_pair = 這台出的碼配對完成、phone_revoke = 在這台撤銷一支手機(兩個 0.1.43 起無送出點:配對與撤銷搬到 App／網站,等 0.1.42 退場再拿);phone_turn = 手機那一輪真的開跑;
    // phone_turn_q = 同一條在跑、排在後面;phone_turn_stop = 電腦前的人停掉手機那一輪;phone_sync_ok／fail = 開啟後第一次上傳完成／失敗要按重試
    "phone_chat_on", "phone_chat_off", "phone_pair", "phone_revoke", "phone_turn", "phone_turn_q", "phone_turn_stop", "phone_sync_ok", "phone_sync_fail",
    // 0.1.39 建議下一步點了直接送(同 api,api 先上):點托盤直接送出的那輪,還沒回覆、沒工具收據就被停止(renderer/suggest.js sugUndo)
    "suggest_undo",
    // 0.1.39 策略頁頭〔自動下單〕(spec strategy-page-autotrade §6,同 api 順序,api 先上;renderer/portfolio.js、handoff.js):
    // 按主鈕開了金額框／金額框存成功／從策略頁開連接框／從策略頁開啟動框／按雲朵 icon 鈕
    "sp_auto_open", "sp_amt_saved", "sp_cx_opened", "sp_start_opened", "sp_cloud_icon",
    // 0.1.39 Codex 引擎隨包(主行程 shell/codexpkg.js 送):套件下載、校驗、解壓、驗過、上架都成功。api 白名單同順序,api 先上
    "codex_pkg_done",
    // 0.1.41 聊天裡的澄清表單(renderer/form.js;同 api 順序,api 先上):畫出來、按「用這些設定」、填入的句子原樣／改過送出且回合
    // started／queued、按「我自己打」、畫過沒填自己打字送出。不帶選了哪個值
    "clarify_shown", "clarify_filled", "clarify_sent", "clarify_sent_ed", "clarify_self", "clarify_missed",
    // 策略頁「怎麼看」外連三個分頁(rp_help_*:0.1.47 送出點拿掉,api 要收舊版送的,等 0.1.46 退場再拿)、策略庫成功筆記外開(library.js)。api 白名單同順序,api 先上
    "rp_help_bt", "rp_help_rob", "rp_help_wf", "lib_note_web",
    // 優化分頁讀不到上次的設定:按〔重試〕／〔重新填〕(同網頁;只記名字)
    "mg_prefs_retry", "mg_prefs_reset",
    // 雲端開通頁(0.1.41;renderer/app.js cloudPricingGo、trade.js envPaintEmpty):「其他方案與月價」外開定價頁、讀不到雲端／查不到帳號時的〔重新查看〕
    "cloud_pricing", "cloud_recheck",
    // 雲端歡迎頁停機那一行的〔到自動下單〕(0.1.41;renderer/welcome.js wcAlert)
    "wc_stopped_go",
    // 0.1.42 打開手機對話的 email 驗證:關卡擋下、驗過、鎖住;設定 › 連結按〔重新驗證〕。0.1.43 驗證碼拿掉,無送出點,等 0.1.42 退場再拿
    "phone_vfy_shown", "phone_vfy_ok", "phone_vfy_locked", "phone_reverify",
    // 0.1.43 手機配對完、這台關著時主視窗跳的確認框(renderer/app.js phAskMaybe;同 api 順序,api 先上):跳出來、按〔打開〕、按〔不用〕或關掉框;
    // 設定 › 連結按〔到網站撤銷〕(phGroup)
    "phone_ask_shown", "phone_ask_on", "phone_ask_no", "phone_web_revoke",
    // 0.1.43 開關開著、帳號下剛配對了手機,輸入框上方那一列(renderer/app.js phNoticePaint;同 api 順序,api 先上):出現、按 ✕、按這一列的〔到網站撤銷〕
    "phone_new_shown", "phone_new_close", "phone_new_revoke",
    // 0.1.44 優化分頁〔套用金額〕停用原因、工具列缺方法那一句的補救連結(renderer/portfolio.js mgWhyGo;同 api 順序,api 先上)
    "mg_why_fix",
    // 0.1.44 沒有回測完成的策略時,策略組合 › 配置／優化霧上的〔新增策略〕(renderer/portfolio.js poFog;同 trade_fog_new);報告空清單霧上的〔新增報告〕(renderer/reports.js rptFog)。同 api 順序,api 先上
    "po_fog_new", "mg_fog_new", "rpt_fog_new",
    // 0.1.45 連結畫面(mockup 01):本機沒有能用的 CLI 時按〔用 Blave AI 先試〕、沒裝那一列按〔安裝〕(外開安裝頁)
    "cn_try", "cn_install",
    // 統一登入停了、狀態行旁的〔繼續〕(0.1.45)
    "pres_stop_cont",
    // 0.1.45 閒著自動裝(main.js scheduledInstall):手機對話開著、視窗收進背景,install 前送;成敗看 update_failed。同 api 順序,api 先上
    "upd_idle_run",
    // 側欄提示格(0.1.45;spec sidebar-prompt-slot §8):slot_up_* 更新膠囊畫出、按下(renderer/app.js);slot_ph_* 手機那則畫出、按下、按 ×(renderer/promptslot.js)。
    // 0.1.54 起提示格拿掉(spec sidebar-conversion §7):slot_up_show／slot_up_open／slot_ph_close 無送出點,api 照收舊版送的,等 0.1.53 以前退場再三處一起拿;
    // slot_ph_show／slot_ph_open 改記手機圖示畫出／按下
    "slot_up_show", "slot_up_open", "slot_ph_show", "slot_ph_open", "slot_ph_close",
    // 0.1.45 策略庫下載一律要登入(renderer/library.js libSignIn、welcome.js wcUse):策略庫觸發的登入(含重新登入)、沒登入時按歡迎頁卡的 CTA(wcard_signin 0.2.4 起沒有送出點,退場條件同 wcard_use)。同 api 順序,api 先上
    "login_lib", "wcard_signin",
    // 0.1.45 側欄「在手機上用」pop 裡的〔登入 Blave〕(renderer/promptslot.js slotPopPaint;spec slot-phone-steps §4)。同 api 順序,api 先上。
    // 0.1.54 起手機入口只對已登入的人出,無送出點,退場同上
    "slot_ph_login",
    // 0.1.45 解除綁定框(renderer/trade.js;spec unbind-positions §6):選了自己處理並解除／平倉並解除／在平倉失敗那一態重新平倉。同 api 順序,api 先上
    "unbind_keep", "unbind_close", "unbind_retry",
    // 0.1.47 側欄策略改名(renderer/stratrename.js;spec strategy-rename §8):機器說改成了才送,不帶名字。同 api 順序,api 先上
    "strat_rename",
    // 0.1.47 登出確認框按〔登出〕(renderer/app.js acctOutAsk);撤銷成不成功都算。同 api 順序,api 先上
    "acct_out",
    // 0.1.47 送上雲端／拉回改成 app 直接搬(renderer/handoff.js;同 api 順序,api 先上):從側欄策略列選單開框、從對話動作卡開框、展開並排比較
    "handoff_menu", "handoff_card", "handoff_compare",
    // 0.1.50 登入鈕與升級鈕(spec login-upgrade-buttons-0150 §2;同 api 順序,api 先上):資料卡由 runtime 的 card chunk／只靠模型記號觸發、
    // 資料卡上的〔登入 Blave〕〔重新登入 Blave〕、自動下單頁事件列那顆鈕的四種去處(renderer/app.js dataGateAction)
    "data_card_rt", "data_card_tag", "login_data", "login_event", "bind_event", "topup_event", "plan_event",
    // 0.1.52 連接框案一(renderer/trade.js;spec connect-account-plan1 §8,api 先上):cx_venue_pick = 點了一塊交易所磚;cx_key_page = 按了「到 X 建金鑰」。都不帶交易所名
    "cx_venue_pick", "cx_key_page",
    // 0.1.54 側欄左下那一列的帳號那一格(spec sidebar-conversion §8.1;renderer/app.js sideCvPaint／膠囊 click、bindGo("bind_side");同 api 順序,api 先上):
    // side_cv_* 膠囊當天畫出、後五個按了哪一顆(登入／等待中重開授權頁／免費試用／升級／已停機)
    "side_cv_login", "side_cv_trial", "side_cv_plan", "side_cv_stopped",
    "login_side", "login_side_again", "bind_side", "plan_side", "stopped_side",
    // 0.1.54 雲端策略頁頭「拉回這台電腦」改成 icon 鈕(renderer/handoff.js;對照送上雲端那顆 sp_cloud_icon,api 先上)
    "sp_pull_icon",
    // 0.1.57 左下選單與沒有策略時的導引(spec first-strategy-sidebar §10.1;同 api 順序,api 先上):選單打開、選單「報告」真的開了報告頁、選單其餘五項
    // (renderer/app.js amPaint、reports.js rptMenuGo)、第一格的新報告點被看見(amFirstPaint);自動下單清單空那張卡的〔新增策略〕／「連接帳戶」
    // (portfolio.js poFog("onb-new");trade_onb_cx 是 spec 的 trade_onb_connect,超過 prop 的 16 字)、新增策略框的範例籤(newstrategy.js)
    "side_menu_open", "side_menu_rpt", "side_menu_set", "side_menu_plan", "side_menu_usage",
    "side_menu_docs", "side_menu_out", "rpt_dot_shown", "trade_onb_new", "trade_onb_cx", "ns_example",
    // 0.1.58 啟動框:按下補齊時單已經變了(或進入重算),沒送、框換成新的單(renderer/trade.js trAskStart 的重畫那一支,每次重畫送一次;
    // spec 的 start_catch_changed 超過 16 字,同 api 順序,api 先上)
    "start_catch_chg",
    // 0.1.58 隨附、旗標關著(之後的小版翻閘)的永豐期貨連接框(renderer/sinopac.js;spec sinopac-connect-2026-11-17 §12,api 先上,順序同 api):本機打開憑證過了進清單、
    // 按〔到永豐簽署〕、模擬單送出、讀到已簽(審核通過或一開始就簽了)、下單程式起來、〔重新登入〕後確認登入過了。按〔到永豐建金鑰〕沿用 cx_key_page
    "sinf_form_saved", "sinf_sign_open", "sinf_sim_sent", "sinf_signed", "sinf_ready", "sinf_relogin",
    // 0.1.59 澄清表單主鈕直接送出(renderer/form.js;spec chat-answer-buttons §9,同 api 順序,api 先上):clarify_click = 主鈕送出且回合 started／queued
    // (spec chat-answer-buttons §9 的 clarify_sent method:click;一格 prop 放不下 method,fill 那條照舊是 clarify_sent／clarify_sent_ed);clarify_undo = 那輪沒回覆沒收據就被停。
    // clarify_self 起無送出點(「我自己打」拿掉),api 照收舊版送的
    "clarify_click", "clarify_undo",
    // 0.1.60 報告頁「這一輪沒有產出新報告。」後面的〔查看〕:切回框送出的那一條對話(renderer/reports.js;api 白名單要先上)
    "rpt_nonew_view",
    // 0.1.60 更新雲端主機改送 workspace_update 直接指令(spec cloud-workspace-update-command-0160 §7.1,同 api 順序,api 先上):cloud_upd_ok 從這版起＝指令 ack ok;
    // cloud_upd_legacy = 舊 runtime 退回本機回合那條(歸零再拿掉);cloud_upd_dot = 左下「雲端主機有新版」的點當天第一次被看見;cloud_upd_dot_go = 點亮著時按了選單「設定」
    "cloud_upd_legacy", "cloud_upd_dot", "cloud_upd_dot_go",
    // 0.1.60 聊天欄 agent 圖(renderer/app.js;spec chat-image-strip-0160,api 白名單要先上):chat_img_zoom = 打開放大檢視;
    // chat_img_scroll = 某條膠捲第一次被橫向捲動,每條每次載入一次
    "chat_img_zoom", "chat_img_scroll",
    // 0.1.60 送上雲端沒主機時開通卡的〔留在這台電腦〕(renderer/trade.js;spec p3-0160 R5-5):取消待送、切回本機
    "cloud_stay_local",
    // 0.1.60 Mac 連接框台灣期貨段的〔改用雲端主機〕(renderer/trade.js;QA 0158 P3-10):關連接框、開加購框預選 Windows
    "cx_mac_tw_cloud",
    // 0.1.60 策略頁金額框「加入並啟動下單」存完接著開出啟動框(renderer/portfolio.js spGoCheck;spec add-then-start-0160,api 白名單要先上)。
    // 這種開法不再記 sp_start_opened(那個只記按頁首鈕開的)
    "sp_start_chained",
    // 0.1.60 中欄頂列首頁鈕(renderer/trade.js envGoHome;spec home-button-0160 §5,api 白名單要先上):真的換了頁才送,已在歡迎頁按不送
    "top_home",
    // 0.1.62 啟動框開框時補齊因為部位未知停用(renderer/trade.js trAskStart;spec 0162 a-start-catch §6 的 start_pos_wait why:lag|err,
    // feature_used 沒有 prop 拆兩個名字;api 白名單要先上):lag = 送單後等交易所回報部位(永豐 SnapshotLag)、err = 讀帳失敗。重畫不送
    "start_pos_lag", "start_pos_err",
    // 0.1.65 比較框的導讀(renderer/versions.js vgPaint;spec version-guide-2026-11-26 題 8,api 白名單要先上):shown = 開框或換版後畫出導讀、
    // expand = 展開任一項的程式碼(「另有 N 處」那列預設展開,不算)、full = 按〔看全部程式碼〕(〔回到導讀〕不算)
    "vguide_shown", "vguide_expand", "vguide_full",
    // Mac 更新卡在唯讀位置(renderer/app.js;api 白名單要先上):按關於列〔移到應用程式…〕、按更新圓鈕、更新圓鈕因為這個當天第一次畫出。
    // 回合在跑時兩顆都是鎖,點了講原因,不算;這一態的圓鈕不記 upd_pill_shown／upd_go_pill
    "upd_move_link", "upd_move_pill", "upd_move_shown",
    // 0.1.67 登入這一段(spec desktop-activation-2026-11-30 W3、W4;api 白名單要先上;接在 0.1.66 的 upd_move_shown 後):cn_shown = 連結畫面畫出來(cn_try／login_click 的分母,
    // 本機狀態看 detect_fail 與 connect_done)、login_cn_again／login_lib_again = 連結畫面(含主要市場第二步)、策略詳情等待中重開授權頁成功
    "cn_shown", "login_cn_again", "login_lib_again",
    // 0.1.68 保證金不夠的槓桿提示(renderer/trade.js;spec leverage-hint-2026-12-02 §8;api 白名單要先上):部位頁合計列底下那一段、
    // 配置頁那一句真的進到視窗,每安裝每天一次。網頁 GA4 叫 trade_lev_hint_pos_shown／trade_lev_hint_cfg_shown(這裡 name 上限 16 字)
    "lev_pos_shown", "lev_cfg_shown",
    // 0.1.69 接資料批 1(spec agent-data-sources-2026-12-03 §13;api 白名單要先上,順序同 api):side_menu_data = 左下選單「資料」真的開了資料頁(同 side_menu_rpt);
    // ud_add_manual = 新增手動更新存成功、ud_fill_ok = 補歷史寫進去(含照樣補)、ud_fill_forced = 照樣補進去成功、ud_fill_reject = 重算的摘要判定拒收(這三個主行程送);
    // ud_chat_write = 回合結束時找到這一輪寫入的列、畫出結果卡;ud_stale_go = 舊資料句旁的〔看資料〕。不帶資料名、數值或日期
    "side_menu_data", "ud_add_manual", "ud_fill_ok", "ud_fill_forced", "ud_fill_reject", "ud_chat_write", "ud_stale_go",
    // 0.1.70 資料頁的登入／方案出口(設計 data-sources-batch1 gates.md §4):login_ud／bind_ud／plan_ud／topup_ud = Blave 那一列與補歷史擋下的框上按的;
    // ud_fill_gate = 按〔補歷史〕時 Blave AI 跑不動、開了確認框
    "login_ud", "bind_ud", "plan_ud", "topup_ud", "ud_fill_gate",
    // 0.1.70 收集腳本(spec data-sources-scripts-2026-12-03 §16;api 白名單要先上):ud_add_script = 確認框按啟用且 enable 成功、ud_sc_reconfirm = 重新確認成功、
    // ud_sc_pause／ud_sc_resume = 暫停／繼續成功(這四個主行程送);ud_sc_run_now = 按「現在跑一次」、ud_sc_err_view = 按「看錯誤」、ud_sc_fix = 「請 agent 修」送出觸發句(renderer)
    "ud_add_script", "ud_sc_reconfirm", "ud_sc_run_now", "ud_sc_pause", "ud_sc_resume", "ud_sc_err_view", "ud_sc_fix",
    // 0.1.70 達錢行情(renderer/touchance.js;spec touchance-live-tail §9.1;api 白名單要先上)。tc_check = 三項檢查真的開始跑(含重新檢查),
    // 是 tc_fail_*、tc_match_* 的分母——那幾個是「檢查結果」不是「用了功能」,放這裡是為了不動 connect_failed「連不上 AI」的定義;
    // tc_connected = 按了連接後 worker 第一次寫出 ok;tc_disconnect = 解除連接成功
    "tc_check", "tc_connected", "tc_disconnect", "tc_fail_absent", "tc_fail_refused", "tc_fail_noquote", "tc_fail_nolib",
    "tc_match_bad", "tc_match_skip",
    // 0.1.70 開機自動開啟(spec desktop-autostart-2026-12-03;主行程送,api 白名單先上):auto = 真錢啟動下單時替他打開且系統接受、
    // fail = 系統沒接受(Mac 要核准、找不到 app)、on／off = 設定 › 一般切了而且狀態真的變了、boot = 這次是開機自動啟動、
    // notif = 開機後提醒「自動下單還沒恢復」真的交給系統、nclick = 點了那則提醒
    "autostart_auto", "autostart_fail", "autostart_on", "autostart_off", "autostart_boot", "autostart_notif", "autostart_nclick",
    // 0.1.70 事件列「策略執行失敗」的〔請 agent 查原因〕(spec SPEC-0170-event-merge §3;renderer/trade.js 送,api 白名單先上):提示詞填進輸入框才算、不送出
    "ev_fail_ask",
    // 0.1.71 留存 P1(spec retention-p1-2026-12-04 埋點總表;api 白名單先上,順序同 api):start_sig_fail = 啟動框原因行換成策略報錯／權限句、start_fail_ask = 那顆〔請 agent 查原因〕;
    // bt_vs_lib = 回測數據分頁「比策略庫多算了上架後…」那句畫出來;pick_stale = 選擇策略開框時有要重跑回測的列、pick_stale_ask = 列尾〔請 agent 重跑〕;
    // save_stale = 存檔被 STALE_BACKTEST 擋下、save_stale_ask = 那句後面的〔請 agent 重跑〕;tray_open = 選單列或 Dock 選單打開(主行程送)。都只帶名字
    "start_sig_fail", "start_fail_ask", "bt_vs_lib", "pick_stale", "pick_stale_ask", "save_stale", "save_stale_ask", "tray_open",
    // 0.1.72 自動下單空清單〔新增策略〕卡在雲端視角也出(onb-new-cloud-spec;api 白名單先上):本機照舊 trade_onb_new／trade_onb_cx,雲端視角換這兩個名字
    "trade_onb_new_c", "trade_onb_cx_c",
    // 0.1.74 資料頁待啟用列(設計 data-page-pending-draft-2026-12-06 §9;api 白名單先上):ud_sc_draft_go = 點清單的待啟用列(renderer)、
    // ud_sc_discard = 設定卡〔刪除〕確認且草稿真的刪掉(主行程)
    "ud_sc_draft_go", "ud_sc_discard",
    // 頁首簡化(spec trade-header-simplify-2026-12-14 §10.4;renderer/trade.js;api 白名單先上):start_reroute = 解除連接後又連回來、先存金額再啟動,
    // 啟動 ack 成功(網頁 workspace_trade_start reroute:1)。amt_inline_start／amt_inline_setup 依 Wei 12-14／12-15 裁示 7、10 拿掉(框內不再改金額),外殼不送,api 白名單也只留 start_reroute
    "start_reroute",
    // 0.2.3 重複提醒三則真的發出去／被點(main.js remNotify;spec halt-silent-b §8):下單仍暫停中、讀不到重試中、讀到已接回
    "ntf_remind", "ntf_remind_clk", "ntf_unreach", "ntf_unreach_clk", "ntf_back", "ntf_back_clk",
    // 0.2.3 改過的策略自動重跑回測(spec auto-rebacktest-stale-2026-12-15 §5;renderer/trade.js 送,api 白名單先上,順序同 api):
    // pick_auto_wait = 選擇策略框裡有列寫「更新績效中」、pick_fix_ask = 被擋那列的〔請 agent 修正〕。都只帶名字
    "pick_auto_wait", "pick_fix_ask",
    // 0.2.3 配置頁連接後自動儲存(spec connect-autosave-2026-12-15 §7;renderer/trade.js 與 portfolio.js 送,api 白名單先上,順序同 api;接在 pick_fix_ask 之後):
    // cfg_cx_draft = 有草稿時儲存列的〔連接帳戶〕;cfg_as_* = 自動儲存的結果(ok 存好、refused 被拒、busy 對帳器在跑、skip 守門沒過沒送);
    // cfg_start_* = 待開啟動框的結果(open 開了、left 離開這頁、edit 存後又改表、stuck 連接失敗、nogo 頁首主鈕不是可按的〔啟動下單〕)
    "cfg_cx_draft", "cfg_as_ok", "cfg_as_refused", "cfg_as_busy", "cfg_as_skip",
    "cfg_start_open", "cfg_start_left", "cfg_start_edit", "cfg_start_stuck", "cfg_start_nogo",
    // lib_owned_open = 登入後自動開到買了、這台沒裝的那支(spec guest-paid-strategy-journey §3.1;每支每台一次,只帶名字、不帶策略 id;api 白名單先上)
    "lib_owned_open",
    // 0.2.4 首頁〔加到策略組合〕(spec first-run-one-answer-2026-12-16 §3;renderer/welcome.js,api 白名單先上):有回測過的策略、還沒加到策略組合時籤前那顆實心鈕,
    // 按下走 poPick(到策略組合頁開選擇策略框)。兩個視角同一個名字、只帶名字
    "wf_po_add",
    // 總覽改版(spec overview-perf-and-flows-2026-12-16 A-7、D-13;renderer/trade.js,api 白名單先上):展開「更多指標」(每趟第一次)、這台電腦未登入按〔登入看績效〕、
    // 上傳關著按〔去設定〕;手動調整出入金存成功的四種(標成出入金、不是出入金、新增、撤銷)、自己展開出入金表、在表上點一列去標出圖上的記號。只帶名字
    "ov_more_open", "ov_perf_login", "ov_perf_upload", "ov_flow_mark", "ov_flow_none", "ov_flow_add", "ov_flow_undo", "ov_flow_open", "ov_flow_pick",
    // 設定 › 帳號與方案「Blave 餘額」列〔管理自動儲值〕(spec auto-topup-reminder-2026-12-19 E4;renderer/app.js,api 白名單先上):開網站付款方式那一格。只帶名字
    "acct_topup_web",
    // 沒在下單的帳戶存金額,框裡選「儲存並啟動」(含等新訊號那個選項)
    "amt_start",
    // 手機對話的方案閘(spec phone-chat-plan-gate-2026-12-21 §5;renderer/app.js,api 白名單先上):設定 › 連接「手機對話要 Blave Agent 方案。」真的看得到(每安裝每天一次)、
    // 按那一句後面的〔看方案〕。只帶名字
    "phone_plan_shown", "phone_plan_go",
    // 連接框「沒有帳戶？」點了哪一家都是這一個(spec exchange-signup-links §3 A4;renderer/trade.js,api 白名單先上)。只帶名字
    "cx_signup",
    // Hyperliquid 的 Blave 費(0.2.9;api 白名單要先上,接在 cx_signup 後):總覽那條邀請出現、按連結、按 ✕;設定 › 帳戶的連結。同意那一步在簽章頁
    "hl_fee_shown", "hl_fee_open", "hl_fee_close", "hl_fee_set",
    // 0.2.12 點了開機提醒(autostart_nclick)之後,啟動確認框真的開了(spec live-order-errors-2026-12-22 §B2;renderer/trade.js trBootCheck,api 白名單先上)
    "autostart_nbox",
    // agent 自己出題的表單(spec clarify-form-v2 C9;接在 autostart_nbox 後,同 api 順序,api 先上):runtime done.form_bad 有值時送,原因在 FEATURE_EXTRA
    "clarify_bad",
    // 富邦期貨連接框(renderer/fubon.js,旗標關著;spec fubon-futures-venue-2026-12-23 §8.6,api 白名單先上):本機打開憑證過了進清單、確認登入過了／沒過
    // (沒過帶失敗類別 why,見 FEATURE_EXTRA)、下單程式起來、〔重新登入〕後確認登入過了。按〔到富邦建金鑰〕沿用 cx_key_page
    "fubf_form_saved", "fubf_probe_ok", "fubf_probe_fail", "fubf_ready", "fubf_relogin",
    // 用戶自己畫的線(spec tv-embedded-drawing-2026-12-24 §9-4;renderer/tv-draw.js、app.js,api 白名單先上):〔TradingView〕開了圖表、
    // 送出時帶著貼進來的線(src=paste)。不帶標的、週期、座標
    "tv_open", "tv_draw_sent",
    // 0.2.12 群益密碼被鎖時按〔到群益解鎖〕(外開群益官網):cap_ = 雲端視角、capl_ = 這台電腦;每開一次框最多一次。同 api 順序,api 先上
    "cap_unlock_open", "capl_unlock_open",
    // 0.2.12 總覽全部帳戶那一頁,按「組合績效」旁的鈕到有記錄的那個帳戶。每個帳戶各有自己的頁之後那顆鈕拿掉,沒有送出點,留給舊版
    "ov_perf_acct",
    // 0.2.12 首頁〔畫線回測〕按下(renderer/welcome.js,api 白名單先上);圖表真的打開另記 tv_open
    "wf_tv_open",
    // 0.2.13 雲端視角的自動下單頁首顯示「第一次接真實帳戶先暫停」(renderer/trade.js;api 白名單先上):每次開 app 一次,不帶帳戶、策略
    "hd_first_bind",
    // 0.2.13 選擇策略框裡的〔新增策略〕按下(renderer/trade.js,api 白名單先上):帳戶只能下台指期、手上的策略都不是台指期時才有這顆
    "pick_new",
    // 0.2.14 靈感捕捉(spec inspiration-page-2026-12-29 §9;renderer/inspiration.js,api 白名單先上):開那一頁、點格子(「網頁」那格 0.2.15 拿掉,ins_web 沒有送出點,留給舊版)、從歷史點來源、刪一筆。不帶網址、作者、點子
    "ins_open", "ins_lib", "ins_tv", "ins_web", "ins_src", "ins_del"] },
  // 用戶要的標的或週期 Blave 沒有資料(同一份 spec §6.2;lib/drawings.py 寫檔、datagaps.js 讀、主行程送,api 先上):只有分類,不帶標的代號。
  // market 要在第一格:api 的表只有一欄,其餘三格進去重鍵
  data_gap: { market: ["crypto", "us_stock", "tw_stock", "tw_futures", "hk_stock", "cn_stock", "jp_stock", "futures", "forex", "index", "other"],
    interval: ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "1d", "1w", "other"], why: ["no_market", "no_interval", "no_symbol"], src: ["drawing"] },
  // agent 對用戶開著的那一頁做了什麼(同一份 spec §9-4;browser/index.js outcome,主行程送,api 先上):看了、動了、用戶一碰就停手、那一下留給用戶、整頁不看。
  // site = 圖表網站或其他。不帶網址、標題、按鈕名稱
  user_tab: { act: ["read", "act", "stopped", "refused", "hidden"], site: ["tv", "other"] },
  // 開 app 時已經知道有新版等著裝:這次裝了沒、為什麼沒裝、上次怎麼關閉(spec win-update-after-shutdown-2026-12-25 B;主行程 bootupdate.js 判,api 先上)。
  // g_trading 含「有部位」與「狀態還讀不到」,分不出是哪一種;不帶版號、交易所、部位
  upd_boot: { r: ["mac", "off", "failed", "go", "later", "sig", "slow_net", "slow_dl", "g_trading", "g_halt", "g_report", "g_ui", "g_other"], was: ["os", "quit", "kill", "unk"] },
  // 自動下單的系統通知:跳了哪一種、那一天幾則(spec notification-balance-2026-12-27 §5 第 10 條;主行程送,api 先上):型別.分級。不帶內容、標的、帳戶、交易所;種類見 NOTIF_KIND
  sys_notif: { k: [...new Set(Object.values(NOTIF_KIND))].flatMap((k) => NOTIF_BUCKETS.map((b) => k + "." + b[1])) },
  // 0.2.14 找靈感(spec inspiration-page-2026-12-29 §9;api 先上):送出時勾的渠道(每個一筆,畫面送)、那一輪結束時存了幾個(重複的也算,主行程 turnFinish 送)、
  // 按了結果下面哪一種鈕(畫面送)。不帶點子、網址、作者、方向
  idea_ch: { ch: ["lib", "tv", "web"] },
  idea_done: { n: ["0", "1_2", "3", "4_7"] },
  idea_pick: { ch: ["web", "tv", "lib_free", "lib_paid"] },
  // 0.1.69 舊資料句真的進到視窗(策略頁 rpt、自動下單頁 trade;renderer 送,每安裝每值每 UTC 日一則;api 先上)。曝光事件獨立,不放 feature_used
  // 0.1.70 k = 手動 man／腳本 sc
  ud_stale_shown: { at: ["rpt", "trade"], k: ["man", "sc"] },
  // 0.1.70 收集腳本(spec data-sources-scripts §16):回合結束畫出「啟用」卡;詳情頁出事那一句真的畫出來;一次執行的結果(主行程掃 runs.jsonl,游標在外殼 state);
  // 送上雲端被用戶資料擋下、那一句畫出來
  ud_sc_card_shown: null,
  ud_sc_bad_shown: { why: ["fail", "empty", "blocked", "changed", "gate", "nokey"] },   // gate = 過不了新版檢查(設計定稿 M5,跟 changed 分開);nokey = 只因缺金鑰沒抓到(0.1.71)
  ud_sc_run: { st: ["ok", "empty", "failed", "timeout", "blocked", "changed", "gate"], t: ["sched", "catchup", "first", "now", "retry", "giveup"] },
  ud_xfer_blocked: null,
  // 加金鑰框存成功(主行程回 ok 之後 renderer 送;設計 data-keys-in-data-page-2026-12-04 §8;api 先上)。from = 從哪個入口:
  // page = 資料頁〔新增金鑰〕、miss = 金鑰區缺金鑰列、edit = 〔修改〕(含腳本詳情 kv)、script = 收集腳本的卡／設定卡／詳情缺金鑰句、
  // strat = 策略頁缺金鑰那一格、handoff = 送上雲端缺金鑰那一行。0.1.70 只有收集腳本那一個入口、送的是 miss(= 0.1.71 的 script)。
  // 不帶名稱、欄名、值、數量
  ud_key_saved: { from: ["page", "miss", "edit", "script", "strat", "handoff"] },
  // 0.1.69 agent 改這台電腦的側欄資料夾(spec agent-strat-folders-2026-12-03 §6;主行程 stratagent.js 送,api 白名單先上):寫成、資料夾滿了、
  // 歸類滿了、用戶同時動了資料夾而拒收。雲端分頁不送(api 那筆 strat_groups_agent via=desktop 已涵蓋)。不帶資料夾名、策略名
  sfolder_agent: { r: ["ok", "folders_full", "map_full", "conflict"] },
  // 資料頁 Blave 那一列畫出登入／方案鈕(頁面真的看得到才記;每安裝 × 每值 × 每天一列):plan_box from=ud 的分母
  ud_gate_shown: { state: ["out", "relogin", "trial", "plan", "repay", "card", "topup"] },
  // 0.2.0 團隊主機(spec team-shared-host-mvp-2026-12-08 §13a;renderer/team.js 送,寫入成功才送;不帶團隊名、人名、金額;api 白名單要先上)。
  // team_action 同網頁 pnl_action 的做法:團隊頁每個操作一個值。開關 TEAM_ON 關著時主行程不轉送(main.js teamTmName)
  team_action: { action: ["create", "rename", "invite_copy", "invite_reset", "leave", "dissolve", "approve", "reject",
    "host_on", "host_off", "audit", "lock_release", "cfg_reload"] },
  team_join_confirmed: { action: ["start", "schedule", "resume", "retry"] },   // 同意入隊或〔確認並開放〕付款確認成功;action = api 報價的動作
  team_member_removed: { evicted: ["y", "n"] },   // y = 團隊主機開著時移除(會斷線、換憑證);n = 只是每日損益的團隊
  team_ai_payer_empty: null,   // 成員看到 TEAM_PAYER_EMPTY 那張對話卡
  // 0.2.3 自動重跑回測(renderer/trade.js 送;api 白名單先上):選擇策略那一列為什麼不能勾、按了哪一種的〔再跑一次〕。
  // 值 = runtime auto_backtest.err 轉小寫(settle_mask = SETTLEMENT_MASK 縮寫)、no_record = 沒金額、改過超過 10 分鐘還沒有紀錄。不帶策略名
  pick_auto_block: { code: ["lookahead", "end_pinned", "settle_mask", "refused", "no_trades", "data_stop", "no_data", "exit", "timeout", "mint_failed", "no_record"] },
  pick_auto_retry: { code: ["data_stop", "exit", "timeout", "mint_failed", "no_record"] },
  // 0.2.3 真錢下單接哪一家(spec desktop-live-venue-telemetry-2026-12-15;主行程在〔啟動下單〕送出成功時送,清單由 liveVenues 判;api 白名單同一份)。被帳戶確認擋下(held)不送
  // 不帶帳戶、金額、策略
  live_venue: { v: ["binance", "okx", "bingx", "gateio", "bybit", "stockcoin", "bitget", "bitunix", "coinw", "kucoin", "hyperliquid", "capital", "president", "sinopac", "fubon", "other"] },
  // 0.2.3 本機自動下單為什麼停(spec strategy-stop-reason-telemetry-2026-12-16;主行程判,見 createTradeStop)。why 值與順序同 api EVENTS,
  // kind／dur 在 api 是 EXTRA_PROPS(只進去重鍵)。不帶策略、交易所、金額、HALT 原文、送過的指令
  trade_stopped: { why: ["update", "quit", "user_unbind", "user_close", "user_pause", "halt_recon", "halt_ledger", "halt_exec", "halt_hang", "halt_close", "halt_agent", "halt_other", "proc_died", "os_end", "killed", "other"],
    kind: ["paper", "real"], dur: ["lt1h", "1_24h", "1_7d", "7_30d", "gt30d"] },
  // 0.2.4 電腦版首開第一支固定官方策略(spec first-run-one-answer-2026-12-16 §12;api 白名單先上、值與順序同 api)。一個屬性、兩個值用 . 接。
  // fr_shown／fr_click／fr_resume／fr_dock 由 renderer/firstrun.js 送;fr_backtest 由主行程在看到第一份回測時送(main.js firstRunBacktest)。不帶策略 id、名稱、句子
  fr_shown: { k: ["crypto", "twstock", "usstock", "txf"].flatMap((m) => ["install", "login", "trial", "plan", "repay", "pending"].map((b) => m + "." + b)) },
  fr_click: { at: ["main", "web", "own"] },
  fr_resume: { r: ["login", "pay"].flatMap((k) => ["done", "cancel", "timeout", "fail", "held"].map((r) => k + "." + r)) },
  fr_backtest: { src: ["official", "web", "scratch"] },
  fr_dock: { via: ["open", "nav", "lib", "web"] },
  // 第二段(§8):按了第幾顆改法鈕;typed = 鈕還在時送了別的一句,問問題、道謝也算。兩版並排卡的判定。renderer/firstrun.js 送
  fr_change: { n: ["1", "2", "typed"] },
  fr_compare: { r: ["better", "worse", "same", "mixed"] },
  // 0.2.5 多帳戶(spec desktop-multi-account-2026-12-17 §7;值與順序 = api desktop_telemetry.py 那六列):視角 l_(本機)／c_(雲端視角)跟值合成一格。
  // 不帶帳戶名、id、金額、交易所名;renderer/trade.js 送
  macct_scope: { to: ["l_all", "l_one", "c_all", "c_one"] },
  macct_added: { kind: ["l_crypto", "l_txf", "c_crypto", "c_txf"] },
  macct_refused: { code: ["SAME_ACCOUNT", "ID_UNREADABLE", "SINGLE_ONLY", "ACCOUNT_LIMIT", "MULTI_UNAVAIL", "NO_ACCOUNT", "NOT_MULTI",
    "MACHINE_HALTED", "RESTART_STOPPED", "ONE_PER_MACHINE", "OS_UNSUPPORTED", "UNBIND_BUSY", "ACCOUNT_MISMATCH",
    "UPDATE_APP", "UPDATE_WORKSPACE", "BAD_NAME", "INCOMPLETE_PAIR", "LIB_BROKEN", "REJECTED", "UNKNOWN"] },
  macct_removed: { close: ["l_y", "l_n", "c_y", "c_n"] },
  macct_pause: { close: ["l_y", "l_n", "c_y", "c_n"] },
  macct_alloc: { env: ["l", "c"] },
  // 總覽帳戶表的列尾鈕(spec multi-account-manage §11);視角_動作,換金鑰／重新測試／繼續／重新登入都算 rekey
  macct_row: { act: ["l", "c"].flatMap((e) => ["start", "pause", "amt", "rekey", "confirm"].map((k) => e + "_" + k)) },
  // 0.2.12 連接交易所被金鑰檢查擋下(renderer/trade.js cxRefusedTrack;值與順序同 api,api 先上)。視角_碼;不帶交易所名與原因原文
  cx_refused: { code: ["l", "c"].flatMap((e) => ["IP_OR_KEY", "REJECTED", "NETWORK", "LIB_BROKEN", "PAIR", "KEY_FORMAT", "SECRET", "TRADING_OFF", "MODE", "CLOCK", "RATE", "NO_CHECK", "HOST", "UNKNOWN"].map((k) => e + "_" + k)) },
};
// macct_refused 的縮碼(= api desktop_telemetry.MACCT_REFUSED_SHORT;拒收碼超過 16 字的);表外的碼送 UNKNOWN(api 同一格也是本機金鑰閘讀不到淨值的碼)
const MACCT_REFUSED_SHORT = { ACCOUNT_ID_UNREADABLE: "ID_UNREADABLE", MULTI_ACCOUNT_UNAVAILABLE: "MULTI_UNAVAIL", NOT_MULTI_ACCOUNT: "NOT_MULTI" };
// `claude auth status` 的 authMethod 原值 → cli_auth 的 how(隨包 CLI 2.1.281 的 auth status 只會給這六個)。唯一的一份:
// 主行程 detectAgents 算好放進 out.claude.how,畫面與主行程都讀那一欄。null／缺 = none,表外 = other
const CLI_AUTH_HOW = { "claude.ai": "claude_ai", api_key: "api_key", api_key_helper: "api_key_helper", oauth_token: "oauth_token", third_party: "third_party", none: "none" };
const cliAuthHow = (m) => (m == null ? "none" : typeof m === "string" && Object.prototype.hasOwnProperty.call(CLI_AUTH_HOW, m) ? CLI_AUTH_HOW[m] : "other");
const ONCE = ["app_first_open", "first_backtest_done", "first_reply_done", "ab_first_reply", "fr_shown", "fr_backtest", "fr_dock"];   // 每個安裝只送一次:自己記,不靠 api 去重
// 每安裝每屬性值每 UTC 日只送一次(契約 §「外殼端同日同 name 也不重送」):送過的記在狀態檔、換日整組清掉。
// 放主行程而不是畫面:被攻破的 renderer 對 track-feature 灌合法名字也只會出門 20 次,搶不到 api 那顆全域熔斷
const DAILY = ["feature_used", "acct_card_shown", "acct_card_click", "acct_card_back", "turn_failed", "connect_failed",
  "plan_start_res", "update_failed", "lib_blocked", "heartbeat", "engine_setup", "engine_opt_fail", "lib_pick", "idea_sent", "detect_fail",
  "device_type", "reply_notif", "auth_fail", "cli_auth", "key_verify", "lib_sort", "lib_bindbuy", "lib_bindplan", "lib_cardplan", "lib_login_go",
  "data_card_shown", "app_quit", "app_crash", "engine_fail", "turn_fail_why", "lib_buy_result", "mkt_q", "mkt_set", "acct_card_alt", "acct_card_alt_click", "free_low_shown", "ai_credit_line", "plan_box", "plan_box_res", "plan_bind_res", "addon_res", "addon_pick", "auto_resume", "auto_iter_done", "auto_iter_rounds", "bt_flagged", "mc_import", "mc_data", "answer_shown", "answer_sent", "answer_missed", "answer_undo", "lib_mkt", "lib_use_mkt", "wd_mkt", "plan_cycle_toggle", "fault_shown", "fault_act", "fault_again", "fault_recover", "pbn_shown", "pbn_click", "pbn_close", "ud_stale_shown", "ud_gate_shown", "ud_sc_card_shown", "ud_sc_bad_shown", "ud_sc_run", "ud_xfer_blocked", "ud_key_saved", "pick_auto_block", "pick_auto_retry", "live_venue", "fr_click", "fr_resume", "fr_change", "fr_compare", "macct_scope", "macct_added", "macct_refused", "macct_removed", "macct_pause", "macct_alloc", "macct_row", "cx_refused", "sfolder_agent", "data_gap", "user_tab", "upd_boot", "sys_notif", "idea_ch", "idea_done", "idea_pick"];
// 每日一則、不分屬性值:心跳一天只要一列(live 記當天第一次送出那一刻的),下單中途開關不多送
const DAILY_ONE = ["heartbeat"];
// live_venue 要送的值(spec desktop-live-venue-telemetry §2)。report = 狀態檔的 report,ready = main.js 的 venueReady(原本那個帳戶四格都在才算)。
// 後加的帳戶 <venue>__a<n> 在 venues 裡 order／account 永遠是 false,改看 trade_accounts[] 的 bound 與 venue;單帳戶的機器沒有 trade_accounts。
// ACCOUNT_RE 同 runtime/venue_traits.venue_of(測試逐字比),只用來認出後加帳戶;原本那個帳戶也會列在 trade_accounts,照 venues 判、不重看。模擬不送、表外的代號送 other,帳戶 id 不出門
const ACCOUNT_RE = /^([a-z0-9]{2,20})__a[0-9]{1,3}$/;
function liveVenues(report, ready) {
  const out = [], r = report && typeof report === "object" ? report : {}, vs = r.venues && typeof r.venues === "object" ? r.venues : {};
  const add = (v) => {
    if (typeof v !== "string" || v === "paper") return;
    const k = EVENTS.live_venue.v.indexOf(v) >= 0 ? v : "other";
    if (out.indexOf(k) < 0) out.push(k);
  };
  for (const k of Object.keys(vs)) if (ready(vs[k])) add(k);
  for (const a of Array.isArray(r.trade_accounts) ? r.trade_accounts : []) if (a && a.bound === true && typeof a.id === "string" && ACCOUNT_RE.test(a.id)) add(a.venue);
  return out;
}
/* 整台啟動送成功了,但沒有一個帳戶會起來(稽核 ma-ui-026 P3-5):本來就停著、這次也沒解掉(機器回條的 accounts=),或錢包壞了機器留著暫停(kept=)。
   單帳戶、回報沒帶帳戶清單 → false */
function startsNone(report, result) {
  const l = (Array.isArray((report || {}).trade_accounts) ? report.trade_accounts : []).filter((a) => a && a.bound !== false);
  const ids = (k) => ((new RegExp("\\b" + k + "=([a-z0-9_,]+)").exec(String(result || "")) || [])[1] || "").split(","), up = ids("accounts"), kept = ids("kept");
  return l.length > 0 && !l.some((a) => up.indexOf(a.id) >= 0 || (kept.indexOf(a.id) < 0 && !(a.halt && a.halt.halted)));
}
/* 開機自動開啟:這次啟動是不是用真錢(第一次才算)。before／after = 送出指令前後的回報,args.accounts = 只啟動這幾個帳戶。
   原本接的就是真錢帳戶:照舊,由 autoPlan 記下決定過。真錢帳戶是加開的:以前的版本沒替這些人記過,所以另外看 Blave 有沒有在那裡下過單
   (close_state "nothing" = 從來沒有),下過就不是第一次;看不出來也不算 */
function startsReal(before, after, args, result) {
  const only = args && Array.isArray(args.accounts) ? args.accounts : null, added = (id) => ACCOUNT_RE.test(id), st = (before && before.close_state) || {};
  const ids = (k) => ((new RegExp("\\b" + k + "=([a-z0-9_,]+)").exec(String(result || "")) || [])[1] || "").split(","), up = ids("accounts"), kept = ids("kept");
  const off = (id) => ((after && Array.isArray(after.trade_accounts) ? after.trade_accounts : []).some((a) => a && a.id === id && a.halt && a.halt.halted));
  const on = TT.realAccts(after).filter((id) => (only ? only.includes(id) && up.includes(id) : !kept.includes(id) && (up.includes(id) || !off(id))));
  return on.some((id) => !added(id)) || (on.length > 0 && TT.realAccts(after).filter(added).every((id) => st[id] === "nothing"));
}
/* ── trade_stopped(spec strategy-stop-reason-telemetry-2026-12-16 §2–§3)──
   單位是整台電腦的自動下單。runState 的 live = main.js tradeLive(st) 的真假(不在這裡重算)。由上往下第一個符合 */
function runState(st, live) {
  if (live) return "live";
  const r = st && st.report && typeof st.report === "object" ? st.report : null;
  if (TT.paused(r)) return "off:halt";
  const rc = r && r.daemon && r.daemon.reconciler;
  if (st && (st.running === false || (rc && rc.running === false))) return "off:proc";
  return "unknown";
}
// 停的那一份暫停:整台的;每個帳戶各自停著時拿最後停的那個帳戶的(停下來是那一下造成的)
function stopHalt(st) {
  return TT.pausedHalts(st && st.report).reduce((a, h) => (!a || String(h.at || "") > String(a.at || "") ? h : a), null);   // at 是 ISO 字串
}
// heartbeat 的 live:HALT 掛著先講(整台的,或每個帳戶都各自暫停);maybeLive = main.js tradeMaybeLive 的真假,readFailing = TT.localLine 是 readFailing
function heartbeatLive(st, maybeLive, readFailing) {
  const r = st && st.report && typeof st.report === "object" ? st.report : null;
  if (TT.pausedHalts(r).some((h) => h.halted === true)) return "halt";
  return !maybeLive ? "off" : readFailing ? "retry" : "on";
}
// HALT 的 source 是自動來源:照 source、不看指令(換綁後帳戶守門自己掛的 reconciler HALT 不是用戶解綁)。
// agent／desktop-agent = agent 自己按的急停(AGENTS.md、references/cloud-handoff.md;Wei 12-16 裁另分 halt_agent,不混進 halt_other)
const STOP_HALT_SRC = { reconciler: "halt_recon", portfolio: "halt_ledger", execute: "halt_exec", hang_watch: "halt_hang", close_symbol: "halt_close", agent: "halt_agent", "desktop-agent": "halt_agent" };
// 外殼最近真的寫出去的指令(daemon.js lastCmd)→ 用戶三類;只在 source 是 web／flatten／user 或缺值時看
const STOP_USER_CMD = { close_then_unbind: "user_unbind", credentials_remove: "user_unbind", credentials: "user_unbind", close_all: "user_close", halt: "user_pause" };
const STOP_CMD_MS = 60 * 1000;
// first = 第一次看到 off 的那一輪鎖住的大類;halt = 狀態檔的 report.halt;lastCmd = { cmd, at }
function stopWhy({ halt, lastCmd, nowMs, first }) {
  if (first === "off:proc") return "proc_died";
  if (first !== "off:halt") return "other";
  const h = halt && typeof halt === "object" ? halt : {}, src = typeof h.source === "string" ? h.source : null;
  if (src && Object.prototype.hasOwnProperty.call(STOP_HALT_SRC, src)) return STOP_HALT_SRC[src];
  if (src !== null && src !== "web" && src !== "flatten" && src !== "user") return "halt_other";
  const age = lastCmd && typeof lastCmd.at === "number" ? nowMs - lastCmd.at : -1;
  if (age >= 0 && age <= STOP_CMD_MS && Object.prototype.hasOwnProperty.call(STOP_USER_CMD, lastCmd.cmd)) return STOP_USER_CMD[lastCmd.cmd];
  if (h.closing === true || src === "flatten") return "user_close";
  if (src === "web" || src === "user") return "user_pause";
  return "halt_other";
}
const HOUR_MS = 60 * 60 * 1000;
function durBucket(ms) {
  if (!(ms >= HOUR_MS)) return "lt1h";   // 負的(時鐘往回跳)與 NaN 夾到最小桶
  if (ms < 24 * HOUR_MS) return "1_24h";
  if (ms < 7 * 24 * HOUR_MS) return "1_7d";
  if (ms < 30 * 24 * HOUR_MS) return "7_30d";
  return "gt30d";
}
const STOP_PROC_MS = 120 * 1000;   // off:proc 連續這麼久沒回到 live 才算停
const STOP_SEEN_MS = 10 * 60 * 1000;   // 在跑記號的 seenAt 多久寫一次檔
const STOP_BOOT_MS = 10 * 60 * 1000;   // 上一場沒收尾的那則,啟動後多久送(開機當下網路多半還沒好)
const RUN_KINDS = ["paper", "real"];
// 在跑記號 ui-prefs.tradeRun = { kind, startedAt, seenAt, boot? }。boot = 上一場判好、等時機送出的 why(killed／os_end)
function runMarkOf(x) {
  if (!x || typeof x !== "object" || RUN_KINDS.indexOf(x.kind) < 0 || !Number.isFinite(x.startedAt) || !Number.isFinite(x.seenAt)) return null;
  const m = { kind: x.kind, startedAt: x.startedAt, seenAt: x.seenAt };
  if (x.boot !== undefined) { if (x.boot !== "killed" && x.boot !== "os_end") return null; m.boot = x.boot; }
  return m;
}
/* o:{ now(), read() → ui-prefs 的 tradeRun, write(mark|null), track(props, done) → bool, lastCmd() → {cmd, at}|null, ready(venue) }
   判類與清記號不看使用資料開關;送不送只由 track() 決定(關著時發生的,打開後也不補)。只送一次:送出(或交給 track)那一刻就清記號 */
function createTradeStop(o) {
  let mark, booted = false, pending = null;
  const now = () => o.now();
  const get = () => { if (mark === undefined) { try { mark = runMarkOf(o.read()); } catch (_) { mark = null; } } return mark; };
  const put = (m) => { mark = m; try { o.write(m); } catch (_) { /* 記不住:最壞是下次啟動少一則補報 */ } };
  const kindOf = (st) => (liveVenues(st && st.report, o.ready).length ? "real" : "paper");
  // 報告是這一場的:常駐程式的 started_at(秒、捨去)不早於外殼這次起它的時間(毫秒)。不能把左邊乘 1000 去比
  const ours = (st) => { const d = st && st.report && st.report.daemon; return !!d && typeof d.started_at === "number" && typeof st.startedAt === "number" && st.startedAt > 0 && d.started_at >= Math.floor(st.startedAt / 1000); };
  function send(why, m, durMs) {
    const props = { why, kind: m.kind, dur: durBucket(durMs) };
    return new Promise((r) => { let out = false; try { out = o.track(props, () => r(why)); } catch (_) { out = false; } if (!out) r(why); });
  }
  function finish(why) {
    const m = get();
    pending = null; put(null);
    return send(why, m, now() - m.startedAt);
  }
  function flushBoot() {
    const m = get();
    if (!m || !m.boot) return null;
    put(null);
    return send(m.boot, m, m.seenAt - m.startedAt);
  }
  return {
    // 啟動時(sessionBoot)叫一次,unclean = 那一次 sessionOpen() 的回傳值。回 true = 有補報要排 STOP_BOOT_MS 之後送
    boot(unclean) {
      booted = true;
      const m = get();
      if (!m) return false;
      if (!m.boot) put(Object.assign({}, m, { boot: unclean === true ? "killed" : "os_end" }));
      return true;
    },
    bootDue: () => flushBoot(),
    /* 每輪 traySync。busy = 結束或更新收工途中(quitting／quitConfirmed／restarting):那幾條自己判,這裡不判。回送出的那則(Promise)或 null */
    tick(st, live, busy) {
      if (!booted || busy) return null;
      const s = runState(st, live), m = get();
      if (s === "live") {
        pending = null;
        if (m && !m.boot) {
          const k = kindOf(st);
          if (k !== m.kind || now() - m.seenAt >= STOP_SEEN_MS) put(Object.assign({}, m, { kind: k, seenAt: now() }));
          return null;
        }
        if (!ours(st)) return null;   // 上一場的舊報告:app 被殺後馬上重開,新的常駐程式還沒寫檔
        const old = m && m.boot ? flushBoot() : null;
        put({ kind: kindOf(st), startedAt: now(), seenAt: now() });
        return old;
      }
      if (!m || m.boot || s === "unknown") return null;
      if (!pending) { pending = { first: s, at: now(), halt: s === "off:halt" ? stopHalt(st) : null }; return null; }
      // HALT 多等一輪(closing 與指令的 ack 落地);off:proc 滿 120 秒。大類照第一輪鎖住的
      if (pending.first === "off:halt" || now() - pending.at >= STOP_PROC_MS) {
        const h = s === "off:halt" ? stopHalt(st) : pending.halt;
        return finish(stopWhy({ halt: h, lastCmd: o.lastCmd(), nowMs: now(), first: pending.first }));
      }
      return null;
    },
    /* 結束 app／更新重開放行那一刻(同步、不看開關)。confirmed = 走過下單中的確認:"quit"／"update";沒有就 null。
       帶 boot 的記號不判、原樣留著(下次啟動照舊補報)。回送出的那則(Promise)或 null */
    quit(st, live, confirmed) {
      const m = get();
      if (!m || m.boot) return null;
      let why;
      if (confirmed === "quit" || confirmed === "update") why = confirmed;
      else if (pending) why = stopWhy({ halt: pending.first === "off:halt" ? (runState(st, live) === "off:halt" ? stopHalt(st) : pending.halt) : null, lastCmd: o.lastCmd(), nowMs: now(), first: pending.first });
      else if (runState(st, live) === "off:halt") why = stopWhy({ halt: stopHalt(st), lastCmd: o.lastCmd(), nowMs: now(), first: "off:halt" });
      else why = "other";
      return finish(why);
    },
  };
}
const HEARTBEAT_MS = 10 * 60 * 1000;   // 啟動後 10 分鐘起每 10 分鐘看一次;當天送過就不出門(啟動當天另有 app_open)
// 策略三步:每分鐘看一次狀態檔(daemon 每 15 秒寫);步驟 → 事件。已送過的雜湊每步最多留這麼多個(超過丟最舊的)
const STRAT_MS = 60 * 1000;
const STRAT_STEPS = { created: "strat_created", backtested: "strat_backtested", deployed: "strat_deployed" };
const STRAT_KEEP = 5000;
// 429／5xx 的重送:每次失敗後等 1、2、4、8 分鐘,第 5 次還是失敗就記成送過(只在記憶體,重開 app 歸零)
const STRAT_RETRY_MAX = 5, STRAT_RETRY_BASE_MS = 60 * 1000;
// 一次冒出很多支(從雲端拉回、策略庫連裝、換 workspace)時每輪最多出門這麼多則,其餘下一輪再撿:
// api 每 IP 每分鐘 30 則,撞到 429 會連同一分鐘的 feature_used／app_open 一起掉
const STRAT_BATCH_MAX = 10;
// sid:同一支策略三步共用、只代表「這台安裝上的同一支」。api 的 SID_ON／_SID_RE 同一份(tests 比對)
const SID_ON = ["strat_created", "strat_backtested", "strat_deployed"];
/* update_failed 的 loc／err(Mac 更新卡在唯讀位置的根因;值的意思在 updater.js appLocation／updateErrKind)。api 收在 EXTRA_PROPS,值同一份(tests 比對)。
   選填:整組都對才帶,一個不對整組不帶、事件照送。不進每日去重鍵:一天同一個 stage 仍只送第一則,列數口徑跟以前一樣 */
const EXTRA = { update_failed: { loc: ["apps", "volume", "translocated", "other_writable", "other_ro", "na"], err: ["readonly", "signature", "permission", "other", "none"] },
  // 只有 gpu_gone 與 rend_* 帶(crashExtra)。why = Electron 給的 reason;code = 結束代碼;lock = 這一份有沒有拿到單一實例鎖;hw = 這次啟動有沒有關著硬體加速
  app_crash: { why: ["abnormal", "killed", "crashed", "oom", "launch", "integrity", "evict", "other"],
    code: ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "34", "c0000005", "c0000409", "80000003", "c000001d", "c0000017", "c0000135", "c0000142", "c000013a", "c0000022", "c0000374", "c0000602", "e0000008", "c06d007e", "40010004", "other"],
    lock: ["yes", "no"], hw: ["on", "off"] } };
/* feature_used 單一 name 的第二格。api 收在 EXTRA_PROPS["feature_used:<name>"],值同一份(tests 比對)。選填:不對就不帶、事件照送。
   跟 EXTRA 不同,這格進每日去重鍵:chat_sent 每個 src 每天各送一則,不然當天先代送了,之後自己打字就量不到。
   src 的值由 renderer 各送出點給(submitMessage opts.src),意思見 api 登記 JSON 的 chat_sent */
const FEATURE_EXTRA = { chat_sent: { src: ["input", "button", "form", "resend", "auto", "other"] },
  // agent 出題的表單(spec clarify-form-v2 C9):n 題數;own 有沒有送自打的字;chg 有沒有改建議;why = runtime done.form_bad。clarify_click 三格全對才帶
  clarify_shown: { n: ["1", "2", "3", "4", "5"] },
  clarify_click: { own: ["yes", "no"], n: ["1", "2", "3", "4", "5"], chg: ["kept", "changed"] },
  clarify_bad: { why: ["count", "len", "char", "dup", "shape", "act", "gone", "again"] },
  fubf_probe_fail: { why: ["no_futures", "multi_account", "not_signed", "no_key", "tested", "sdk_log", "version", "timeout", "read", "unknown"] },   // = runtime fubon_connect.LOGIN_STATES 的值;不帶券商訊息
  tv_draw_sent: { src: ["paste"] } };
const SID_RE = /^[0-9a-f]{16}$/;
const SID_KEY_RE = /^[0-9a-f]{64}$/;
// 畫面(track-event)只准送這幾個;里程碑(app_first_open、login_done…)與主行程自己判的(plan_start_res、update_failed)不收
const FROM_RENDERER = ["acct_card_shown", "acct_card_click", "acct_card_back", "turn_failed", "connect_failed", "first_reply_done", "lib_blocked", "lib_pick", "idea_sent", "detect_fail", "auth_fail", "cli_auth", "key_verify", "lib_sort", "lib_bindbuy", "lib_bindplan", "lib_cardplan", "lib_login_go", "data_card_shown", "turn_fail_why", "lib_buy_result", "mkt_q", "mkt_set", "acct_card_alt", "acct_card_alt_click", "free_low_shown", "ai_credit_line", "plan_box", "plan_box_res", "plan_bind_res", "addon_res", "addon_pick", "auto_resume", "answer_shown", "answer_sent", "answer_missed", "answer_undo", "lib_mkt", "lib_use_mkt", "wd_mkt", "plan_cycle_toggle", "fault_shown", "fault_act", "fault_again", "fault_recover", "ab_first_reply", "pbn_shown", "pbn_click", "pbn_close", "ud_stale_shown", "ud_gate_shown", "ud_sc_card_shown", "ud_sc_bad_shown", "ud_xfer_blocked", "ud_key_saved", "team_action", "team_join_confirmed", "team_member_removed", "team_ai_payer_empty", "pick_auto_block", "pick_auto_retry", "fr_shown", "fr_click", "fr_resume", "fr_dock", "fr_change", "fr_compare", "macct_scope", "macct_added", "macct_refused", "macct_removed", "macct_pause", "macct_alloc", "macct_row", "cx_refused", "idea_ch", "idea_pick"];
const DAY_RE = /^[0-9]{8}$/;
const DEFAULT_ON = true;   // Wei 2026-09-21:預設開、照實告知、可關
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
// 三個 meta 欄位過跟 api 同一組形狀(api/openclaw/desktop_telemetry.py):不符就整則不送——
// api 反正會 400,但更重要的是不讓形狀不對的字串離開電腦
// os_version 的段長 5:Windows 的 process.getSystemVersion() 是 10.0.20348 這種五位 build 號(api 同樣是 {1,5});
// 0.1.3 真機一則都沒送出去就是這裡 {1,4} 把整則丟掉、而且不留痕
const META = {
  app_version: /^[0-9]{1,4}(\.[0-9]{1,4}){1,3}(-(alpha|beta|rc)\.[0-9]{1,3})?$/,
  os_version: /^[0-9]{1,5}(\.[0-9]{1,5}){0,3}$/,
  lang: /^[a-z]{2,3}(-(Hans|Hant|Latn|Cyrl))?(-([A-Z]{2}|[0-9]{3}))?$/,
};

// api 的 OS_NAMES 只收這三個;別的平台(freebsd…)整則不送——api 反正會 400
const OS = { darwin: "macos", win32: "windows", linux: "linux" }[process.platform] || null;

/* opts:{ dir, endpoint, appVersion, osVersion, lang, getToken?, post, now?, heartbeat?, heartbeatMs?, deviceType? }   now() 只給測試換日用
   heartbeat() → 心跳的屬性({ live });給了才排心跳。heartbeatMs 只給測試用
   deviceType() → 啟動時偵測好的 laptop／desktop／unknown,還沒好是 null;心跳那一輪拿它補跨日那一則(不重新偵測)
   post(url, body) → Promise;由 main.js 傳它自己的 postJSON(帶逾時)。 */
function createTelemetry(opts) {
  const file = path.join(opts.dir, "telemetry.json");
  let st = null;
  const inflight = new Set();   // 只送一次 / 每日一次的事件:送出中不重送(記帳在 2xx 之後,中間那段靠它;同一秒連點兩下就是這裡擋)
  const nowMs = () => (typeof opts.now === "function" ? opts.now() : Date.now());
  const today = () => new Date(nowMs()).toISOString().slice(0, 10).replace(/-/g, "");
  // 還沒送的通知則數:[{ day, at: 那天最後一則的時間, n: { 短名: 幾則 } }];讀不懂的丟掉
  const notifOf = (raw) => (Array.isArray(raw) ? raw : []).filter((d) => d && typeof d === "object" && DAY_RE.test(d.day) && Number.isSafeInteger(d.at) && d.n && typeof d.n === "object" && !Array.isArray(d.n))
    .map((d) => ({ day: d.day, at: d.at, n: Object.fromEntries(Object.entries(d.n).filter(([, v]) => Number.isSafeInteger(v) && v > 0)) })).slice(-NOTIF_DAYS);
  // 狀態檔裡的 daily 讀不出形狀(舊版沒有、被改壞)= 當今天什麼都還沒送:最壞是多送一則,api 會去重
  const dailyOf = (raw) => raw && typeof raw === "object" && DAY_RE.test(raw.day) && Array.isArray(raw.keys)
    ? { day: raw.day, keys: raw.keys.filter((k) => typeof k === "string") } : { day: today(), keys: [] };
  const dailyKeys = () => { if (st.daily.day !== today()) st.daily = { day: today(), keys: [] }; return st.daily.keys; };   // 換日清掉
  // 策略三步「送過了」的雜湊:{created, backtested, deployed} 各一串。沒有 / 形狀不對 = null = 還沒 seed(見 strategySteps)
  const stratOf = (raw) => raw && typeof raw === "object" && Object.keys(STRAT_STEPS).every((k) => Array.isArray(raw[k]))
    ? Object.fromEntries(Object.keys(STRAT_STEPS).map((k) => [k, raw[k].filter((h) => typeof h === "string")])) : null;
  function load() {
    if (st) return st;
    let raw = null, exists = false;
    try { const txt = fs.readFileSync(file, "utf8"); exists = true; raw = JSON.parse(txt); } catch (_) { /* 沒檔 = 新安裝;有檔但壞了 = 見下 */ }
    const ok = raw && typeof raw === "object" && UUID.test(raw.install_id);
    // 檔案在、但讀不出來:不知道用戶關過沒有 → 當成關(「關掉」這個決定不能因為壞檔就靜默變回開)
    // 沒檔 = 真新安裝、不可能有存量:策略三步從空的開始,不 seed——seed 只給升級(有檔沒 strat),
    // 否則引擎一裝好 agent 就寫出的第一支會在第一次 tick 被當成存量吞掉
    st = ok ? { install_id: raw.install_id, enabled: raw.enabled !== false && (raw.enabled === true || DEFAULT_ON),
        sent: Array.isArray(raw.sent) ? raw.sent.filter((e) => ONCE.indexOf(e) >= 0) : [], daily: dailyOf(raw.daily), strat: stratOf(raw.strat), notif: notifOf(raw.notif),
        strat_hold: Number.isSafeInteger(raw.strat_hold) ? raw.strat_hold : null,
        sid_key: typeof raw.sid_key === "string" && SID_KEY_RE.test(raw.sid_key) ? raw.sid_key : null }
      : { install_id: crypto.randomUUID(), enabled: exists ? false : DEFAULT_ON, sent: [], daily: dailyOf(null), notif: [],
        strat: exists ? null : { created: [], backtested: [], deployed: [] }, sid_key: null };
    if (!ok) save();
    return st;
  }
  function save() {
    try {   // tmp + rename:寫到一半當機不會留下壞檔
      const tmp = file + ".tmp";
      fs.writeFileSync(tmp, JSON.stringify({ install_id: st.install_id, enabled: st.enabled, sent: st.sent, daily: st.daily, strat: st.strat, strat_hold: st.strat_hold, notif: st.notif, sid_key: st.sid_key }), { mode: 0o600 });
      fs.renameSync(tmp, file);
    } catch (_) { /* 記不住=下次多送一則,api 會去重 */ }
  }
  function body(event, props) {
    const spec = EVENTS[event];
    if (spec === undefined) return null;
    const clean = {};
    if (spec) for (const k of Object.keys(spec)) { if (!props || spec[k].indexOf(props[k]) < 0) return null; clean[k] = props[k]; }
    if (!OS) return null;
    const b = { install_id: load().install_id, event, props: clean, app_version: String(opts.appVersion), os: OS,
      os_version: String(opts.osVersion), lang: String(opts.lang), client_ts: nowMs() };
    for (const k of Object.keys(META)) if (!META[k].test(b[k])) return null;
    const tok = typeof opts.getToken === "function" ? opts.getToken() : null;
    if (typeof tok === "string" && tok) b.token = tok;
    return b;
  }
  // done(r):只有真的排出門的那則才會叫,r = post 的回應(送不出去是 null)。給 strategySteps、notifFlush 記帳用;at = 事情發生的時間,沒給就是現在
  function track(event, props, done, at) {
    try {
      const s = load();
      if (!s.enabled) return false;
      const once = ONCE.indexOf(event) >= 0;
      if (once && (s.sent.indexOf(event) >= 0 || inflight.has(event))) return false;
      const b = body(event, props);
      if (!b) return false;
      if (at) b.client_ts = at;
      const fx = event === "feature_used" ? FEATURE_EXTRA[b.props.name] : null;
      if (fx && props && Object.keys(fx).every((k) => typeof props[k] === "string" && fx[k].indexOf(props[k]) >= 0)) for (const k of Object.keys(fx)) b.props[k] = props[k];
      // 每日一次的事件:鍵 = 事件 + 那一格屬性值(白名單驗過的那個,不是呼叫端給的原字);今天送過 / 送出中都不再出門
      const daily = DAILY.indexOf(event) >= 0, key = daily && DAILY_ONE.indexOf(event) < 0 ? event + ":" + Object.values(b.props).join(":") : event;
      if (daily && (dailyKeys().indexOf(key) >= 0 || inflight.has(key))) return false;
      // fire-and-forget。只送一次 / 每日一次的在 2xx 之後才記帳:離線的第一次啟動不該讓 app_first_open 永遠消失(api 會去重)
      if (once || daily) inflight.add(key);
      // sid 在每日 key 組好之後才加:哪天 strat_* 又進 DAILY,key 也不會變成每支一個。typeof 不能省(RegExp.test 會把陣列轉成字串)
      if (SID_ON.indexOf(event) >= 0 && props && typeof props.sid === "string" && SID_RE.test(props.sid)) b.props.sid = props.sid;
      const ex = EXTRA[event];
      if (ex && props && Object.keys(ex).every((k) => typeof props[k] === "string" && ex[k].indexOf(props[k]) >= 0)) for (const k of Object.keys(ex)) b.props[k] = props[k];
      // 出門前再看一次開關:排進去之後、真的送出之前被關掉的,也不送(「關掉就立刻停止傳送」是寫給用戶看的承諾)
      let resp = null;
      Promise.resolve().then(() => (s.enabled ? opts.post(opts.endpoint, b) : null)).then((r) => {
        resp = r || null;
        const okR = r && r.status >= 200 && r.status < 300;
        if (once && okR && s.sent.indexOf(event) < 0) { s.sent.push(event); save(); }
        if (daily && okR && dailyKeys().indexOf(key) < 0) { dailyKeys().push(key); save(); }
      }).catch(() => {}).then(() => { inflight.delete(key); if (typeof done === "function") { try { done(resp); } catch (_) { /* 追蹤永遠不能炸 */ } } });
      return true;
    } catch (_) { return false; }   // 追蹤永遠不能炸掉呼叫端
  }
  /* 策略三步(0.1.18)。kinds = runtime/local_daemon.strategy_kinds 寫進狀態檔的 {資料夾名: {type, market, market_hint, bt, funded}}(null = 這輪不知道,整輪跳過);at = 那份清單開始讀的時間。
     資料夾名只在這裡變成雜湊、不出門:本機記帳用 sha256 前 16 hex(stratHash);出門的是 kind 與 sid
     (sidOf = 以本機秘密 sid_key 做 HMAC-SHA256 取前 16 hex;沒加鹽的雜湊對常見策略名可以用字典反推)。
     - 升級後第一次拿到 kinds(狀態檔在、沒有 strat):每支策略已經到的步驟全記成送過、一則都不送——不然升級那一刻每台把存量灌一輪(同 api 第一份回報只 seed)。
     - 之後新到的步驟才送,一支一則、每輪最多 STRAT_BATCH_MAX 則(沒輪到的不記,下一輪再撿)。
     - 關掉那一刻與關著的時候,已經到的步驟直接記成送過。關著時不一定讀得到清單(自動下單沒在跑,狀態檔是舊的),所以重新打開也記一個時間 strat_hold:
       在那之後才讀的第一份清單整份只記不送,更早讀的、時間比現在還晚的都不算數;存在狀態檔,重開 app 也還在。
     - 2xx 與 429 以外的 4xx 才記(4xx = api 不收這個值,重送也不會收);429／5xx 退避重送、STRAT_RETRY_MAX 次為止;
       送不出去(離線)每輪再試、不計次——沒打到 api 就沒有負擔。 */
  const stratHash = (name) => crypto.createHash("sha256").update(name).digest("hex").slice(0, 16);
  // sid_key 沒有或壞了才補一把;只動這一欄,install_id／enabled／strat 照舊(壞檔的 enabled:false 不能因此變回開)
  function sidOf(name) {
    if (!st.sid_key) { st.sid_key = crypto.randomBytes(32).toString("hex"); save(); }
    return crypto.createHmac("sha256", Buffer.from(st.sid_key, "hex")).update(name).digest("hex").slice(0, 16);
  }
  // market 判不出才用 market_hint(0.1.35;只給埋點的推斷,runtime strategy_reporter.strategy_market_hint)
  const stratMkt = (v) => (typeof v === "string" && Object.prototype.hasOwnProperty.call(STRAT_MARKETS, v) ? STRAT_MARKETS[v] : null);
  const stratKind = (k) => (["A", "B", "C"].indexOf(k.type) >= 0 ? k.type : "unk") + "."
    + (stratMkt(k.market) || stratMkt(k.market_hint) || "unk");
  const stratDue = (k, step) => step === "created" || (step === "backtested" ? k.bt === true : k.funded === true);
  function stratNote(step, h) {
    const a = st.strat[step];
    if (a.indexOf(h) < 0) { a.push(h); if (a.length > STRAT_KEEP) a.splice(0, a.length - STRAT_KEEP); }
  }
  const stratRetry = new Map();   // ik → { n: 已失敗次數, next: 下次可以再送的時間 }
  function stratDone(step, h, ik, resp) {
    const code = resp && resp.status;
    if (!code) return;
    if (code === 429 || code >= 500) {
      const n = ((stratRetry.get(ik) || {}).n || 0) + 1;
      if (n < STRAT_RETRY_MAX) { stratRetry.set(ik, { n, next: nowMs() + STRAT_RETRY_BASE_MS * 2 ** (n - 1) }); return; }
    }
    stratRetry.delete(ik); stratNote(step, h); save();
  }
  function strategySteps(kinds, at) {
    try {
      if (!kinds || typeof kinds !== "object" || Array.isArray(kinds)) return 0;
      const s = load();
      const rows = Object.keys(kinds).filter((n) => kinds[n] && typeof kinds[n] === "object").map((n) => ({ h: stratHash(n), sid: sidOf(n), k: kinds[n] }));
      if (!s.strat) {
        s.strat = { created: [], backtested: [], deployed: [] };
        for (const r of rows) for (const step of Object.keys(STRAT_STEPS)) if (stratDue(r.k, step)) stratNote(step, r.h);
        save();
        return 0;
      }
      let went = 0, dirty = false; const now = nowMs();
      if (s.strat_hold > now) { s.strat_hold = now; dirty = true; }   // 記下時電腦的時鐘快了、後來校正回來:不等到那個時間
      const mute = !s.enabled || !!s.strat_hold;
      for (const r of rows) {
        for (const step of Object.keys(STRAT_STEPS)) {
          if (!stratDue(r.k, step) || s.strat[step].indexOf(r.h) >= 0) continue;
          if (mute) { stratNote(step, r.h); dirty = true; continue; }   // 排在退避與送出中之前:正在等重送的也算關掉前的
          const ev = STRAT_STEPS[step], kind = stratKind(r.k), ik = ev + "#" + r.h;
          if (inflight.has(ik) || nowMs() < ((stratRetry.get(ik) || {}).next || 0)) continue;
          if (went >= STRAT_BATCH_MAX) continue;
          inflight.add(ik);
          const out = track(ev, { kind, sid: r.sid }, (resp) => { inflight.delete(ik); stratDone(step, r.h, ik, resp); });
          if (out) went++; else inflight.delete(ik);
        }
      }
      if (s.enabled && s.strat_hold && at >= s.strat_hold && at <= now) { s.strat_hold = null; dirty = true; }
      if (dirty) save();
      return went;
    } catch (_) { return 0; }   // 追蹤永遠不能炸
  }
  /* 系統通知跳了幾則:當天只在本機數,過了那一天(UTC)每種送一列。關著的時候不數。送到了(2xx,或 api 不收的 4xx)才從本機拿掉;
     今天已經送過同一種同一級的(補前幾天的時候會撞到),留到明天——api 一天一列,同一天送第二列會不見 */
  function notif(type) {
    try {
      const s = load();
      if (!s.enabled || !type) return;   // 沒給 type 的不是自動下單的(回覆好了、瀏覽器要驗證、手機對話),不數
      const k = Object.prototype.hasOwnProperty.call(NOTIF_KIND, type) ? NOTIF_KIND[type] : "other", day = today();
      let d = s.notif.find((x) => x.day === day);
      if (!d) { d = { day, at: 0, n: {} }; s.notif = s.notif.concat(d).slice(-NOTIF_DAYS); }
      d.n[k] = (d.n[k] || 0) + 1; d.at = nowMs();
      save(); notifFlush();
    } catch (_) { /* 追蹤永遠不能炸 */ }
  }
  function notifFlush() {
    for (const d of load().notif.filter((x) => x.day !== today())) {
      for (const k of Object.keys(d.n)) {
        track("sys_notif", { k: k + "." + (NOTIF_BUCKETS.find((b) => d.n[k] >= b[0]) || [])[1] }, (r) => {
          if (!r || !r.status || r.status === 429 || r.status >= 500) return;
          delete d.n[k]; if (!Object.keys(d.n).length) st.notif = st.notif.filter((x) => x !== d);
          save();
        }, d.at);
      }
    }
  }
  let stratTimer = null;
  function stratStart() {
    if (stratTimer || typeof opts.strategies !== "function") return;
    // 時間先讀、清單後讀:中間狀態檔換了新的,只會多等一輪
    stratTimer = setInterval(() => { try { const at = load().strat_hold && typeof opts.strategiesAt === "function" ? opts.strategiesAt() : 0; strategySteps(opts.strategies(), at); } catch (_) { /* 追蹤永遠不能炸 */ } }, opts.strategiesMs || STRAT_MS);
    if (stratTimer.unref) stratTimer.unref();
  }
  let beat = null;
  function beatStart() {
    if (beat || typeof opts.heartbeat !== "function") return;
    // 先看關了沒、今天送過沒:heartbeat() 要同步讀下單狀態檔,一天 144 輪只有一輪會出門
    beat = setInterval(() => {
      try { if (load().enabled && dailyKeys().indexOf("heartbeat") < 0 && !inflight.has("heartbeat")) track("heartbeat", opts.heartbeat()); } catch (_) { /* 追蹤永遠不能炸 */ }
      try { notifFlush(); } catch (_) { /* 追蹤永遠不能炸 */ }
      try { const k = typeof opts.deviceType === "function" ? opts.deviceType() : null; if (k) track("device_type", { kind: k }); } catch (_) { /* 追蹤永遠不能炸 */ }
    }, opts.heartbeatMs || HEARTBEAT_MS);
    if (beat.unref) beat.unref();
  }
  return {
    track, notif,
    sentOnce: (ev) => ONCE.indexOf(ev) >= 0 && load().sent.indexOf(ev) >= 0,
    start() { track("app_first_open"); track("app_open"); try { notifFlush(); } catch (_) { /* 追蹤永遠不能炸 */ } beatStart(); stratStart(); },   // 關掉 / 已送過:track 自己會擋;心跳與策略三步的計時器各只排一次
    strategySteps,
    isEnabled: () => load().enabled,
    // 重新打開立即恢復:這次啟動的那兩則補送(app_open 由 api 每日去重;app_first_open 送過就不會再送)
    setEnabled(on) {
      const was = load().enabled; st.enabled = !!on;
      if (!st.enabled) st.notif = [];
      if (st.enabled && !was) st.strat_hold = nowMs();
      save();
      if (!st.enabled && typeof opts.strategies === "function") { try { strategySteps(opts.strategies()); } catch (_) { /* 追蹤永遠不能炸 */ } }
      if (st.enabled && !was) this.start();
    },
    installId: () => load().install_id,
    // 這個每日事件今天(任一值)送過或正在送:主行程拿來決定要不要為了它開子行程(cli_auth 開 app 那一則)
    sentToday(event) {
      try { load(); const p = event + ":"; return dailyKeys().some((k) => k.startsWith(p)) || [...inflight].some((k) => k.startsWith(p)); } catch (_) { return false; }
    },
  };
}

/* app 的現況,隨每一次 account_status 帶給 api(0.1.10 起;api 端 openclaw/desktop_telemetry.state_from_headers)。
   是設定值,不是使用事件:「使用事件」開關、現在連的是哪個 AI、本機有沒有跑過回測(只有 bt / none)。api 的提醒信
   看到 off 就不寄(隱私權政策 §9.1),連的 AI 與回測過沒有也以這份為準。關掉時只送 off,其他都不送;
   沒登入時 account_status 本來就不打。 */
const ENGINES = ["blave", "claude", "codex", "apikey"];
function statusHeaders(enabled, kind, backtested) {
  if (enabled !== true) return { "X-Blave-Telemetry": "off" };
  return { "X-Blave-Telemetry": "on", "X-Blave-Engine": ENGINES.indexOf(kind) >= 0 ? kind : "none",
    "X-Blave-Progress": backtested === true ? "bt" : "none" };
}
// 本機有沒有任何一支策略跑過回測:strategies/<name>/stats.json 存在就算,找到一支就停。讀不到目錄 = 沒有
function anyBacktest(stratDir) {
  try {
    for (const d of fs.readdirSync(stratDir, { withFileTypes: true })) {
      if (d.isDirectory() && fs.existsSync(path.join(stratDir, d.name, "stats.json"))) return true;
    }
  } catch (_) { /* 還沒有 workspace */ }
  return false;
}

/* app_crash 的判法(0.1.52;main.js 接 Electron 事件)。render-process-gone 的 reason → kind:clean-exit 不算;
   沒列到的(abnormal-exit、integrity-failure、之後 Electron 新加的)都算 rend_crash。
   主視窗的 renderer 掛掉時自動重新載入,整次啟動只一次(Wei 核准):第二次就停在那裡,不讓一個每次都會炸的頁面無限重載 */
const REND_GONE = { oom: "rend_oom", "memory-eviction": "rend_oom", killed: "rend_killed", "launch-failed": "rend_launch" };
const rendGoneKind = (reason) => (reason === "clean-exit" ? null : REND_GONE[reason] || "rend_crash");
/* gpu_gone、rend_* 的第二格。結束代碼只送表內的(0–15 與 34(GPU 行程失去繪圖環境)原樣、Windows 的 NTSTATUS 轉八位十六進位),表外記 other;原始數字留在本機 main.log。
   o:{ reason, code, lock, hwOff } */
const WHY = { "abnormal-exit": "abnormal", killed: "killed", crashed: "crashed", oom: "oom", "launch-failed": "launch", "integrity-failure": "integrity", "memory-eviction": "evict" };
function crashExtra(o) {
  // 十六進位只認八位的:18 轉出來是 "12",會跟十進位的 12 混在一起
  const n = Number.isInteger(o.code) ? o.code : -1, hex = (n >>> 0).toString(16), code = (n >= 0 && n <= 15) || n === 34 ? String(n) : hex.length === 8 ? hex : "";
  return { why: Object.prototype.hasOwnProperty.call(WHY, o.reason) ? WHY[o.reason] : "other", code: EXTRA.app_crash.code.indexOf(code) >= 0 ? code : "other", lock: o.lock ? "yes" : "no", hw: o.hwOff ? "off" : "on" };
}
// o:{ track(kind, { reason, code }), reload(target) }。rendGone 回 true = 這次重新載入了
function createCrashWatch(o) {
  let reloaded = false;
  return {
    rendGone(reason, target, code) {
      const kind = rendGoneKind(reason);
      if (!kind) return false;
      try { o.track(kind, { reason, code }); } catch (_) { /* 追蹤永遠不能炸 */ }
      if (reloaded) return false;
      reloaded = true;
      try { o.reload(target); } catch (_) { return false; }
      return true;
    },
    childGone(type, reason, code) { if (type === "GPU" && reason !== "clean-exit") { try { o.track("gpu_gone", { reason, code }); } catch (_) { /* 同上 */ } } },
  };
}
/* unclean_exit:啟動時把 session 檔寫成 clean:false、正常結束(will-quit)寫回 true。下次開 app 讀到 false = 上次沒正常結束
   (主行程原生當掉、被強制結束;只有這個方法抓得到)。沒有檔、讀不出來 = 當成正常(新安裝、舊版升上來不誤報) */
function sessionMark(file, clean, how) {
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const tmp = file + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify(how ? { clean, how } : { clean }));
    fs.renameSync(tmp, file);
  } catch (_) { /* 記不了 = 下次少報或多報一則 */ }
}
function sessionOpen(file) {
  let unclean = false;
  try { unclean = JSON.parse(fs.readFileSync(file, "utf8")).clean === false; } catch (_) { /* 沒有檔 = 正常 */ }
  sessionMark(file, false);
  return unclean;
}
// 上次怎麼結束(upd_boot 的 was):os 關機或登出、quit 正常關閉、kill 沒正常結束、unk 分不出來(沒有檔、舊版寫的沒有 how)
function sessionEnd(file) {
  try { const o = JSON.parse(fs.readFileSync(file, "utf8")); return o.clean === false ? "kill" : o.clean === true && (o.how === "os" || o.how === "quit") ? o.how : "unk"; } catch (_) { return "unk"; }
}
// 關機時 session-end 之後 will-quit 可能也跑到:先記的 os 留著
const sessionClose = (file, how) => sessionMark(file, true, how && sessionEnd(file) === "os" ? "os" : how);

/* unclean_exit 先存再送(剛開機常常沒網路,送不出去就掉了,而 session 檔已經被這一次蓋掉)。做法同 bootupdate.js 的 createBootLog:
   離線、429、5xx 留著,每 RESEND_MS 與下次開 app 再送;2xx 與其他 4xx 才清。使用資料關著就不存。
   at = 開 app 發現的時間、v = 那時的版號;送出的事件帶的是送的那一刻的版號。
   o:{ version, now?, read() → 陣列, write(list), enabled(), track(done, at) → bool } */
const UNCLEAN_MAX = 3;
function createUncleanLog(o) {
  let list = null, sending = false;
  const load = () => list || (list = [].concat(o.read() || []).filter((x) => x && Number.isSafeInteger(x.at) && typeof x.v === "string").slice(0, UNCLEAN_MAX));
  const save = () => { try { o.write(list); } catch (_) { /* 記不下:這次啟動照樣送 */ } };
  const drop = (x) => { list = list.filter((y) => y !== x); save(); };
  function flush() {
    const x = load()[0];
    if (sending || !x) return;
    sending = true;
    const out = o.track((resp) => {
      sending = false;
      const code = resp && resp.status;
      if (!code || code === 429 || code >= 500) return;
      drop(x); flush();
    }, x.at);
    if (!out) { sending = false; drop(x); flush(); }   // 開關關著、今天送過
  }
  return { add() { if (!o.enabled() || load().length >= UNCLEAN_MAX) return; list.push({ at: (o.now || Date.now)(), v: o.version }); save(); }, flush,
    clear() { if (load().length) { list = []; save(); } } };   // 關掉使用資料:沒送的一起清,不能關了又開還送出去
}

module.exports = { createTelemetry, EVENTS, EXTRA, MACCT_REFUSED_SHORT, FEATURE_EXTRA, FROM_RENDERER, STRAT_KINDS, STRAT_MARKETS, statusHeaders, anyBacktest, cliAuthHow,
  liveVenues, startsNone, startsReal, runState, heartbeatLive, stopWhy, durBucket, createTradeStop, STOP_BOOT_MS, rendGoneKind, crashExtra, createCrashWatch, createUncleanLog, sessionOpen, sessionClose, sessionEnd };
