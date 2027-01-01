// 電腦版與網頁兩個表面要同一份的常數(稽核 audit-0.1.13-web C3;成交測試的純邏輯與字串見檔尾):階段表 PHASE_OF / PHASE_NONE、設定 modal 的分類名與順序(方案 B)、
// 回測 Type C 的買進持有基準字串、回覆通知的摘錄測資／標記 regex／前綴字串,以及讀帳失敗時的帳戶幣別對照表(十個帳戶,統一期貨 president 與 Bitget 在網頁是 hidden 條目、仍要帶 ccy)。一邊改了、另一邊沒跟就紅。
// (倍數提醒門檻 LEV_T* 已隨電腦版安全檢查拿掉,Wei 10-13;不再比對)
//   電腦版:shell/renderer/trade.js 的 CX_VENUES[].ccy + TR_VENUE_CCY_OTHER
//   網頁:web/app/main/templates/agent/workspace.html 的 CX_VENUES[].ccy
// 網頁那棵用 BLAVE_WEB_DIR 指定(預設 monorepo 的 ../web);找不到就 fail,不 SKIP——不比對等於沒有這支測試。
// 側欄策略資料夾(spec strategy-sidebar-folders §10、§17)另比 api:72 個 emoji 清單與上限以 api openclaw/agent_strategies.py 為唯一來源,
// api 那棵用 BLAVE_API_DIR 指定(預設 monorepo 的 ../api),同樣找不到就 fail。
// 跑法:BLAVE_WEB_DIR=/path/to/web BLAVE_API_DIR=/path/to/api node tests/check_web_desktop_parity.js
const fs = require("fs"), path = require("path");
let red = 0; const ok = (n, c, why) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || !why ? "" : "  " + why)); if (!c) red++; };
const webDir = process.env.BLAVE_WEB_DIR || path.join(__dirname, "..", "..", "web");
const wsPath = path.join(webDir, "app", "main", "templates", "agent", "workspace.html");
if (!fs.existsSync(wsPath)) { console.log("FAIL  找不到 " + wsPath + "(設 BLAVE_WEB_DIR 指到 web)"); process.exit(1); }
const web = fs.readFileSync(wsPath, "utf8"), desk = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
// 電腦版:CX_VENUES 的 ccy + 另外兩個帳戶
// TR_VENUE_CCY_OTHER 兩種寫法:{…},或 Object.assign({…}, FLAG ? {…} : {})——旗標那段只在 trade.js 的 `const FLAG = true;` 時算進表
const cx = /const CX_VENUES = \{([\s\S]*?)\};/.exec(desk), other = /const TR_VENUE_CCY_OTHER = (?:\{([^}]*)\}|Object\.assign\(\{([^}]*)\}, ([A-Z_]+) \? \{([^}]*)\} : \{\}\));/.exec(desk);
const dt = {};
if (cx) for (const m of cx[1].matchAll(/(\w+): \{([^}]*)\}/g)) { const c = /ccy: "(\w+)"/.exec(m[2]); if (c) dt[m[1]] = c[1]; }
// Hyperliquid 的列在閘門打開時才加進 CX_VENUES(HL_ON):幣別照那一行
{ const h = /CX_VENUES\[HYPERLIQUID\] = \{[^}]*?ccy: "(\w+)"/.exec(desk); if (h) dt.hyperliquid = h[1]; }
const otherFlag = other && other[3] ? new RegExp("^const " + other[3] + " = (true|false);", "m").exec(desk) : null;
const otherSrc = !other ? "" : other[1] !== undefined ? other[1] : other[2] + (otherFlag && otherFlag[1] === "true" ? "," + other[4] : "");
for (const m of otherSrc.matchAll(/(\w+): "(\w+)"/g)) dt[m[1]] = m[2];
// 另起一行的寫法:if (FLAG) TR_VENUE_CCY_OTHER.x = "…";(富邦)。旗標關著也算:網頁先登記幣別,不看電腦版開了沒
const late = [...desk.matchAll(/^if \(([A-Z_]+)\) TR_VENUE_CCY_OTHER\.(\w+) = "(\w+)";/gm)];
for (const m of late) dt[m[2]] = m[3];
ok("電腦版另起一行的那幾家讀得到,旗標也在", late.map((m) => m[2]).join() === "fubon" && late.every((m) => new RegExp("^const " + m[1] + " = (true|false);", "m").test(desk)), JSON.stringify(late.map((m) => m[0])));
ok("電腦版 TR_VENUE_CCY_OTHER 讀得到(旗標寫法的旗標也讀得到)", !!other && (other[1] !== undefined || !!otherFlag));
// 網頁:CX_VENUES 陣列裡每個 { id: "…", … ccy: "…" }
const wa = web.indexOf("const CX_VENUES = ["), wb = web.indexOf("\n        ];\n", wa), wt = {};
if (wa >= 0 && wb > wa) for (const m of web.slice(wa, wb).matchAll(/\{\s*id: "(\w+)"[^{}]*?ccy: "(\w+)"/g)) wt[m[1]] = m[2];
const sorted = (o) => JSON.stringify(Object.keys(o).sort().map((k) => [k, o[k]]));
ok("幣別對照表兩邊同一份(十六個帳戶)", Object.keys(dt).length === 16 && sorted(dt) === sorted(wt), sorted(dt) + " vs " + sorted(wt));
// 連接框案一(spec connect-account-plan1 §3、§2-1):「到 X 建金鑰」的網址(keyUrl)兩邊同值、沒有的那家兩邊都沒有;交易所磚的順序兩邊一樣
{ const dk = {}, wk = {}, dOrd = JSON.parse((/^const CX_TILE_ORDER = (\[[^\]]*\]);/m.exec(desk) || [0, "[]"])[1]);
  if (cx) for (const m of cx[1].matchAll(/(\w+): \{([^}]*)\}/g)) { const u = /keyUrl: "([^"]+)"/.exec(m[2]); dk[m[1]] = u ? u[1] : null; }
  const wItems = wa >= 0 && wb > wa ? [...web.slice(wa, wb).matchAll(/\{\s*id: "(\w+)"([^{}]*)\}/g)] : [];
  for (const m of wItems) if (Object.prototype.hasOwnProperty.call(dk, m[1])) { const u = /keyUrl: "([^"]+)"/.exec(m[2]); wk[m[1]] = u ? u[1] : null; }
  const wOrd = wItems.map((m) => m[1]).filter((id) => dOrd.includes(id));
  ok("連接框 keyUrl 兩邊同一份(電腦版 CX_VENUES 每一家;沒有的那幾家兩邊都沒有)", Object.keys(dk).length === 10 && Object.values(dk).filter(Boolean).length >= 6 && sorted(dk) === sorted(wk), sorted(dk) + " vs " + sorted(wk));
  ok("連接框交易所磚順序兩邊一樣(含 Hyperliquid)", dOrd.length === 11 && JSON.stringify(dOrd) === JSON.stringify(wOrd), JSON.stringify(dOrd) + " vs " + JSON.stringify(wOrd)); }
// 階段表(canon › 回合狀態列 9):電腦版 app.js 與網頁 workspace.html 的 PHASE_OF / PHASE_NONE 同一份——網頁稽核改了表,這裡就紅
const appSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
const phaseOf = (src) => { const m = /const PHASE_OF = \{([\s\S]*?)\};/.exec(src); const o = {}; if (m) for (const x of m[1].matchAll(/(\w+): "(\w+)"/g)) o[x[1]] = x[2]; return o; };
const phaseNone = (src) => { const m = /const PHASE_NONE = new Set\(\[([\s\S]*?)\]\);/.exec(src); return m ? [...m[1].matchAll(/"(\w+)"/g)].map((x) => x[1]).sort() : null; };
const dpo = phaseOf(appSrc), wpo = phaseOf(web), dpn = phaseNone(appSrc), wpn = phaseNone(web);
ok("階段表 PHASE_OF 兩邊同一份", Object.keys(dpo).length > 10 && sorted(dpo) === sorted(wpo), sorted(dpo) + " vs " + sorted(wpo));
ok("PHASE_NONE 兩邊同一份", !!dpn && !!wpn && JSON.stringify(dpn) === JSON.stringify(wpn), JSON.stringify(dpn) + " vs " + JSON.stringify(wpn));
// 事件列文案:電腦版 trEventText 與網頁 ovEventRow 講同一件事,zh / en 逐字一致(designer events-list-audit-2026-10-20 起全部事件)
const poMap = (file) => { const o = {}; if (fs.existsSync(file)) for (const m of fs.readFileSync(file, "utf8").matchAll(/^msgid "([^"]+)"\nmsgstr ("(?:[^"\\]|\\.)*")$/gm)) o[m[1]] = JSON.parse(m[2]); return o; };
// evRestartStopFailedNote 不比:句子裡引的是各表面自己的更新鈕(電腦版「更新雲端主機」、網頁「立即更新到最新版本」)
const EV_PAIRS = {
  evExUnreachNote: "exchange_unreachable_note",
  evExUnreachTip: "exchange_unreachable_tip",
  evTargetStale: "target_stale",
  evTargetStaleNote: "target_stale_note",
  evTargetStaleMin: "target_stale_min",
  evTargetStaleHour: "target_stale_hour",
  evTargetStaleDay: "target_stale_day",
  evDataGap: "data_gap",
  evDataGapNote: "data_gap_note",
  evFeedFallback: "feed_fallback",
  evFeedFallbackNote: "feed_fallback_note",
  evDeadMembers: "dead_members",
  evDeadMembersNote: "dead_members_note",
  evDeadMore: "dead_more",
  evExecOverdue: "exec_overdue",
  evExecAbandoned: "exec_abandoned",
  evExecAbandonedNote: "exec_abandoned_note",
  evRecDead: "rec_dead",
  evRecBack: "rec_back",
  evVenueUnbound: "venue_unbound",
  evVenueUnboundNote: "venue_unbound_note",
  evUiOverride: "ui_override",
  evUiOverrideNote: "ui_override_note",
  evMachineSilent: "machine_silent",
  evMachineSilentNote: "machine_silent_note",
  evMachineBack: "machine_back",
  evDiskFull: "disk_full",
  evDiskFullNote: "disk_full_note",
  evMemLow: "mem_low",
  evMemLowNote: "mem_low_note",
  // Hyperliquid API 錢包到期、存進金庫、平倉途中按了啟動下單(designer close-rows-review-2026-12-23 §9)
  evCertSoon: "cert_soon", evCertSoonNote: "cert_soon_note", evCertExpired: "cert_expired", evCertExpiredNote: "cert_expired_note",
  // 主機離線超過 15 分鐘,指令沒有執行(designer 028-money-strings-2026-12-23 §1)
  evExpClose: "exp_close", evExpUnbindNote: "exp_unbind_note", evExpUnbindPausedNote: "exp_unbind_paused_note", evExpPausedNote: "exp_paused_note", evExpAlso: "exp_also", evExpWhy: "exp_why",
  evExpOp: "exp_op", evExpOpNote: "exp_op_note", evExpOpNoteBare: "exp_op_note_bare", evExpExec: "exp_exec",
  evHlVault: "hl_vault", evHlVaultNote: "hl_vault_note", evHlVaultNoteNoAmt: "hl_vault_note_no_amt", evHlVaultTip: "hl_vault_tip", evResumedMidwayNote: "resumed_midway_note",
  evTeamLeft: "team_left", evTeamLeftNote: "team_left_note",   // 成員離開團隊(designer team-leave-copy §2)
  evReportRejected: "report_rejected",
  evReportRejectedNote: "report_rejected_note",
  evReportDegraded: "report_degraded",
  evReportDegradedNote: "report_degraded_note",
  evReportDegradedNoteNoCount: "report_degraded_note_nocount",
  evMarketHold: "market_hold",
  evMarketHoldNote: "market_hold_note",
  evSettingsUnsafe: "settings_unsafe",
  evSettingsUnsafeNote: "settings_unsafe_note",
  evSettingsRollbackFailed: "settings_rollback_failed",
  evSettingsRollbackFailedNote: "settings_rollback_failed_note",
  evMarketCheckOff: "market_check_off",
  evMarketCheckOffNote: "market_check_off_note",
  evBarStale: "bar_stale",
  evBarStaleNote: "bar_stale_note",
  evBarStaleNoteHour: "bar_stale_note_hour",   // 0.1.56 盤中滿 120 分鐘改寫小時(designer copy-0156 §3)
  evExUnreach: "exchange_unreachable",
  evExBack: "exchange_back",
  evExecFallback: "exec_fallback",
  evExecFallbackNote: "exec_fallback_note",
  evExecInterrupted: "exec_interrupted",
  evExecInterruptedNote: "exec_interrupted_note",
  evExecStuck: "exec_stuck",
  evExecStuckNote: "exec_stuck_note",
  evSchedErr: "sched_err",
  evSchedErrNote: "sched_err_note",
  evStrategyFailed: "strategy_failed",
  evStrategyFailedNote: "strategy_failed_note",
  // evHistoryShort*(期貨三大法人資料不足)不配對:丟這個錯的免費來源只在電腦版本機跑(lib/data.tw_market_public_allowed),雲端主機不會送,網頁沒有這幾句
  evRestartStopped: "restart_stopped",
  // evRestartStoppedNote 不配對:事件列拿掉「什麼單都不送」後只剩電腦版 P1 通知內文在用,網頁沒有這一面(msgid 已刪)
  evRestartStopFailed: "restart_stop_failed",
  evManualClose: "manual_close",
  evManualCloseNote: "manual_close_note",
  evHalt: "halt",
  evHaltAuto: "halt_auto",
  evHaltNote: "halt_note",
  evResume: "resume",
  evStart: "start",
  evConnected: "venue_connected",
  evDisconnected: "venue_disconnected",
  evErr: "err",
  // 0.1.58 下單程式卡住自救、睡醒(copy-0158)
  evExecHang: "exec_hang",
  evExecHangAcctNote: "exec_hang_acct_note",
  evExecHangAcctNoteNosym: "exec_hang_acct_note_nosym",
  evHangRestarted: "hang_restarted",
  evHangHalted: "hang_halted",
  evHaltHangNote: "halt_hang_note",
  evWoke: "woke",
  evWokeNote: "woke_note",
  evWokeNoteHeld: "woke_note_held",
  // 停損停利沒跟上部位數量(protect_not_resized,P2;設計 protect-not-resized-copy 定稿):failed 照 change 選、change 讀不到那句、partial
  evProtectNotResized: "protect_not_resized",
  evProtectFailedUp: "protect_failed_up",
  evProtectFailedDown: "protect_failed_down",
  evProtectFailedRetry: "protect_failed_retry",
  evProtectPartial: "protect_partial",
  // 補掛上了(restored)只有標題
  evProtectRestored: "protect_restored",
  // StockCoin 觸發被拒、鎖住(設計 stockcoin-protect-copy-v2 §9)
  evProtectRejected: "protect_rejected", evProtectRejectedNote: "protect_rejected_note", evProtectRejectedPastNote: "protect_rejected_past_note",
  evProtectRejectedReplacedNote: "protect_rejected_replaced_note", evProtectLockedFull: "protect_locked_full", evProtectLockedFullNote: "protect_locked_full_note",
  evProtectLocked: "protect_locked", evProtectLockedNote: "protect_locked_note",
  evProtectGaveUp: "protect_gave_up", evProtectGaveUpNote: "protect_gave_up_note",
  // 讀不到帳戶滿 30 分(P1,每一家;spec halt-silent-b、網頁 feat/ws-read-outage):分鐘／滿 120 分寫小時、出口(群益是檢查連線)、tooltip;模擬帳戶那組(P2)
  evExUnreachP1: "exchange_unreachable_p1", evExUnreachP1Hour: "exchange_unreachable_p1_hour", evExUnreachP1Note: "exchange_unreachable_p1_note",
  evExUnreachP1NoteCap: "exchange_unreachable_p1_note_capital", evExUnreachP1Tip: "exchange_unreachable_p1_tip",
  evPaperUnreadable: "paper_unreadable", evPaperUnreadableHour: "paper_unreadable_hour", evPaperUnreadableNote: "paper_unreadable_note",
  // 接回:過了帳戶守門(gated)那一列講「已接回下單」,同本機 N4(設計 halt-silent-b 真畫面複看第 2 條)
  evExBackGated: "exchange_back_gated" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const diff = Object.entries(EV_PAIRS).filter(([d, w]) => !dp["tr.ov." + d] || dp["tr.ov." + d] !== wp["workspace_ov_ev_" + w]).map(([d]) => d);
  ok(`事件文案 ${lang} 兩邊逐字一致(${Object.keys(EV_PAIRS).length} 句)`, diff.length === 0, diff.join(", "));
  // data_gap_exposed 沒帶 minutes 時的附註,電腦版放在 tm. 底下
  ok(`資料斷線沒帶分鐘的附註 ${lang} 兩邊逐字一致(tm.evDataGapNote ↔ workspace_ov_ev_data_gap_note_nomin)`,
    typeof dp["tm.evDataGapNote"] === "string" && dp["tm.evDataGapNote"] === wp.workspace_ov_ev_data_gap_note_nomin,
    "tm.evDataGapNote「" + dp["tm.evDataGapNote"] + "」 vs workspace_ov_ev_data_gap_note_nomin「" + wp.workspace_ov_ev_data_gap_note_nomin + "」");
}
// 頁首讀不到帳戶(spec halt-silent-b §3):重試中、讀帳類舊暫停兩句與狀態詞,兩邊逐字一致;「…，停損也不執行」網頁是 {paused} 樣板代狀態詞,電腦版寫成整句
{ const HEAD_PAIRS = { "tr.head.readRetry": "workspace_pf_read_retry", "tr.head.readRetryNoVenue": "workspace_pf_read_retry_novenue", "tr.head.readDown": "workspace_pf_read_down",
    "tr.head.readUp": "workspace_pf_read_up", "tr.s.notTrading": "workspace_pf_not_trading" };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(HEAD_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || dp[d] !== wp[w]);
    const stop = (word) => (wp.workspace_pf_halted_stop || "\u0000").split("{paused}").join(word);
    ok(`頁首讀不到帳戶 ${lang} 兩邊一致(重試中、讀帳類舊暫停、沒有在下單)`, bad.length === 0 && dp["tr.head.notTradingAll"] === stop(wp.workspace_pf_not_trading)
      && dp["tr.head.pausedAll"] === stop(wp.workspace_pf_halted), bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";") + " / " + dp["tr.head.notTradingAll"] + " vs " + stop(wp.workspace_pf_not_trading));
  }
  const dMin = /^const TR_EX_UNREACH_P1_MIN = (\d+);/m.exec(desk), wMin = /const UNREACHABLE_P1_MIN = (\d+);/.exec(web);
  ok("讀不到升 P1 的門檻兩邊同值(TR_EX_UNREACH_P1_MIN ↔ 網頁 exUnreachLong 的 UNREACHABLE_P1_MIN)", !!dMin && !!wMin && dMin[1] === wMin[1], (dMin && dMin[1]) + " vs " + (wMin && wMin[1])); }
// 全部平倉快照落後(manual_close_required reason snapshot_lag;api 1aed82a8 起群益、統一都走這個型別):整句與券商短名兩邊逐字同。
// 網頁這幾個 key 還沒上(同步改中):網頁沒有就只記一筆 NOTE,有了就必須逐字一致
const LAG_PAIRS = { "tr.ov.evManualCloseLag": "workspace_ov_ev_manual_close_lag", "tr.ov.brokerCapital": "workspace_ov_broker_capital",
  "tr.ov.brokerPresident": "workspace_ov_broker_president", "tr.ov.brokerSinopac": "workspace_ov_broker_sinopac", "tr.ov.brokerOther": "workspace_ov_broker_other" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const absent = Object.values(LAG_PAIRS).filter((w) => typeof wp[w] !== "string");
  if (absent.length) console.log(`NOTE  全部平倉快照落後 ${lang}:網頁還沒有 ${absent.join(", ")}(同步改中;上了之後這裡會逐字比)`);
  const bad = Object.entries(LAG_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || (typeof wp[w] === "string" && dp[d].replace("{broker}", "%(broker)s") !== wp[w] && dp[d] !== wp[w]));
  ok(`全部平倉快照落後 ${lang}:電腦版有這幾句,網頁有的那幾句逐字一致(${Object.keys(LAG_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 停損不見(protect_not_resized reason missing)、停放的停損停利單觸發了(stop_fired):同上,網頁上了就逐字比
{ const MISS = { evUnconfirmedReleasedStop: "unconfirmed_released_stop", evUnconfirmedReleasedStopOpen: "unconfirmed_released_stop_open", evProtectMissing: "protect_missing", evProtectMissingNote: "protect_missing_note", evProtectMissingPausedNote: "protect_missing_paused_note", evProtectMissingUnsure: "protect_missing_unsure",
    evProtectMissingUnsureNote: "protect_missing_unsure_note", evProtectMissingUnsurePausedNote: "protect_missing_unsure_paused_note", evProtectResizeUnseenNote: "protect_resize_unseen_note",
    evProtectLeftSize: "protect_left_size", evProtectLeftClosed: "protect_left_closed", evProtectLeftSizeNote: "protect_left_size_note", evProtectLeftSizeWasNote: "protect_left_size_was_note", evProtectLeftSizeSameNote: "protect_left_size_same_note",
    evProtectLeftClosedNote: "protect_left_closed_note", evProtectLeftClosedMaybeNote: "protect_left_closed_maybe_note",
    evProtectTook: "protect_took", evProtectTookNote: "protect_took_note", evProtectTookAllNote: "protect_took_all_note",
    evProtectStuck: "protect_stuck", evProtectStuckClosedNote: "protect_stuck_closed_note", evProtectStuckMovedNote: "protect_stuck_moved_note", evProtectStuckMovedPausedNote: "protect_stuck_moved_paused_note",
    evProtectStuckBothNote: "protect_stuck_both_note", evProtectUnread: "protect_unread", evProtectUnreadNote: "protect_unread_note",
    evProtectShort: "protect_short", evProtectShortSetNote: "protect_short_set_note", evProtectOldPrice: "protect_old_price", evProtectOldPriceNote: "protect_old_price_note", evProtectOverUnreadNote: "protect_over_unread_note",
    evProtectAlike: "protect_alike", evProtectAlikeNote: "protect_alike_note", evProtectNotDone: "protect_not_done", evProtectNotDoneNote: "protect_not_done_note", evProtectMaybeClosed: "protect_maybe_closed", evProtectMaybeClosedNote: "protect_maybe_closed_note",
    evProtectMaybeClosedManyNote: "protect_maybe_closed_many_note", evProtectMaybeSize: "protect_maybe_size", evProtectMaybeSizeNote: "protect_maybe_size_note", evProtectMaybeSizeTwoNote: "protect_maybe_size_two_note", evProtectMaybeSizeManyNote: "protect_maybe_size_many_note", evProtectMaybeGoneNote: "protect_maybe_gone_note", evProtectMaybeSizeWasNote: "protect_maybe_size_was_note",
    evProtectUserOffNote: "protect_user_off_note", evProtectUserResizedNote: "protect_user_resized_note", evProtectPutBack: "protect_put_back", evProtectPutBackNote: "protect_put_back_note", evProtectPutBackBareNote: "protect_put_back_bare_note", "tm.evProtectEnlargedTitle": "protect_larger", evProtectEnlargedNote: "protect_larger_note", "tm.evProtectLargerPausedTitle": "protect_larger_paused", evProtectLargerPausedNote: "protect_larger_paused_note", evProtectOneNote: "protect_one_note", evProtectOneWasNote: "protect_one_was_note", evProtectManyNote: "protect_many_note", evProtectManyWasNote: "protect_many_was_note", "tm.evProtectNoTpTitle": "protect_no_tp", "tm.evProtectNoTp": "protect_no_tp_note", evProtectClosed: "protect_closed", evProtectClosedNote: "protect_closed_note", evProtectNotPlaced: "protect_not_placed", evProtectNotPlacedNote: "protect_not_placed_note", evProtectShortFiredNote: "protect_short_fired_note",
    evProtectUnfilledNote: "protect_unfilled_note", "tm.evProtectUnfilledLeft": "protect_unfilled_left", "tm.evProtectUnfilledFix": "protect_unfilled_fix" };
  const dk = (d) => (d.startsWith("tm.") ? d : "tr.ov." + d);
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const absent = Object.values(MISS).filter((w) => typeof wp["workspace_ov_ev_" + w] !== "string");
    if (absent.length) console.log(`NOTE  停損不見、停損觸發 ${lang}:網頁還沒有 ${absent.join(", ")}(上了之後這裡會逐字比)`);
    const bad = Object.entries(MISS).filter(([d, w]) => !dp[dk(d)] || (typeof wp["workspace_ov_ev_" + w] === "string" && dp[dk(d)] !== wp["workspace_ov_ev_" + w].replace(/%\((\w+)\)s/g, "{$1}"))).map(([d]) => d);
    ok(`停損不見、停損觸發 ${lang}:電腦版有這幾句,網頁有的逐字一致(${Object.keys(MISS).length} 句)`, bad.length === 0, bad.join(", "));
  } }
// 永豐的事件短名與台指期判斷(App 同批):電腦版對照表有 sinopac,網頁兩處券商名與全部平倉延後的台指期判斷也認 sinopac
ok("永豐:電腦版 TR_BROKER_KEY 與 trCloseDeferred 認 sinopac,網頁 manual_close／tw_feed_fallback 的券商名與 close_all_deferred 也認",
  /const TR_BROKER_KEY = \{[^}]*\bsinopac: "tr\.ov\.brokerSinopac"/.test(desk) && /const fut = [^;]*e\.exchange === "sinopac"/.test(desk)
  && /\bex === "sinopac" \? I18N\.ovBrokerSinopac/.test(web) && /data\.venue === "sinopac" \? I18N\.ovBrokerSinopac/.test(web)
  && /const fut = [^;]*data\.exchange === "sinopac"/.test(web));
// 永豐登入停了(venue_login_blocked venue=sinopac):網頁照類別接原因句的那幾類 = 電腦版 TR_SP_REASON(UNKNOWN 是兩邊的退路);
// 停放單 park_id 的 sinopac: 前綴兩邊都拆(不當統一)
{ const dk = Object.keys(Function("return " + ((desk.match(/const TR_SP_REASON = (\{[^}]*\})/) || [])[1] || "{}"))()).filter((k) => k !== "UNKNOWN").sort();
  const wb = (web.match(/venue_login_blocked" && data\.venue === "sinopac"[\s\S]*?const why = (\{[\s\S]*?\});/) || [])[1] || "";
  const wk = (wb.match(/\b[A-Z_]+(?=:)/g) || []).sort();
  ok("永豐登入停了:網頁認的原因類別與電腦版 TR_SP_REASON 同一組", dk.length > 0 && JSON.stringify(dk) === JSON.stringify(wk), JSON.stringify([dk, wk]));
  ok("永豐、富邦停放單:電腦版 trUnxVenue／trUnxSym 與網頁 ovParkParts 都拆 sinopac:、fubon: 前綴",
    /\^\(capital\|sinopac\|fubon\):/.test(desk) && /\^\(\?:capital\|sinopac\|fubon\):/.test(desk) && /\^\(capital\|sinopac\|fubon\):/.test(web)); }
// 富邦(只有電腦版能連):網頁收到它的列時寫的名字、連不上未滿 30 分、登入停了與恢復,zh／en 直接逐字比;登入停了網頁是一種原因一整句,跟 trFbStopNote 組出來的比。
// 刻意不同的只有去哪裡按「重新登入」:網頁沒有富邦的這顆鈕,指到電腦版(同 api notify._LOGIN_BLOCK_EXIT);把電腦版那一段換成網頁的,其餘逐字同
{ const FB_PAIRS = { "tr.ov.brokerFubon": "workspace_ov_broker_fubon", "fb.venue": "workspace_venue_fubon", "fb.ev.stopped": "workspace_ov_ev_fb_stopped", "fb.ev.recovered": "workspace_ov_ev_fb_recovered",
    "fb.ev.unreachMin": "workspace_fubon_ev_unreach_min", "fb.ev.unreachNote": "workspace_fubon_ev_unreach_note" };
  const WHERE = { zh: ["到自動下單按「重新登入」。", "到電腦版按「重新登入」。"], en: ["Press Sign In Again on the auto-trading page.", "Press Sign In Again in the desktop app."] };
  const src = (/const TR_FB_REASON = [\s\S]*?\nfunction trFbStopNote\(reason\) \{.*\}/.exec(desk) || [])[0] || "", branch = (/venue_login_blocked" && data\.venue === "fubon"[\s\S]*?const say = (\{[\s\S]*?\});[\s\S]*?: I18N\.(\w+)\);/.exec(web) || []);
  const names = Object.fromEntries([...(branch[1] || "").matchAll(/([A-Z_]+): I18N\.(\w+)/g)].map((m) => [m[1], m[2]])), id = (k) => (new RegExp("\\b" + k + ": \\{\\{ _\\('(\\w+)'\\)").exec(web) || [])[1];
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(FB_PAIRS).filter(([d, w]) => !dp[d] || dp[d] !== wp[w]);
    ok(`富邦的名字與事件 ${lang} 兩邊逐字一致(${Object.keys(FB_PAIRS).length} 句)`, !bad.length, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
    const D = src && new Function("t", src + "\nreturn { note: trFbStopNote, reasons: Object.keys(TR_FB_REASON) };")((k, v) => Object.entries(v || {}).reduce((x, [a, b]) => x.split("{" + a + "}").join(b), dp[k] || "沒有 " + k));
    const rs = D ? D.reasons.concat("沒看過的") : [], [here, there] = WHERE[lang], say = (r) => { const s = D.note(r); return s.endsWith(here) ? s.slice(0, -here.length) + there : "電腦版不是用「" + here + "」收尾:" + s; },
      off = rs.filter((r) => say(r) !== wp[id(names[r] || branch[2])]);
    ok(`富邦登入停了 ${lang}:原因同一組、每一種整句只差去哪裡按「重新登入」(${rs.length} 種)`, rs.length > 7 && !off.length && JSON.stringify(Object.keys(names).concat("UNKNOWN").sort()) === JSON.stringify([...D.reasons].sort()),
      off.map((r) => r + "「" + say(r) + "」 vs 「" + wp[id(names[r] || branch[2])] + "」").join(";")); } }
// 全部平倉沒替群益送單、上一筆平倉還在等回報(manager/flatten reason queued;有沒有 until 同一句),與整家沒平成那幾句的後半:兩邊逐字同;
// 網頁少了也算紅(上線同批,不是同步中)
const QUEUED_PAIRS = { "tr.ov.evManualCloseQueued": "workspace_ov_ev_manual_close_queued", "tr.ov.evCloseAllFail": "workspace_ov_ev_close_all_fail", "tr.ov.evCloseAllFailAny": "workspace_ov_ev_close_all_fail_any",
  "tr.ov.evCloseAllFailDo": "workspace_ov_ev_close_all_fail_do", "tr.ov.evCloseAllFailDoAny": "workspace_ov_ev_close_all_fail_do_any", "tr.ov.evCloseAllFailDoPaper": "workspace_ov_ev_close_all_fail_do_paper",
  "tr.ov.evUnconfirmedCloseAllNote": "workspace_ov_ev_unconfirmed_close_all_note", "tr.head.leftOpen": "workspace_pf_left_open" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(QUEUED_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`全部平倉群益上一筆還在等回報、整家沒平成 ${lang}:兩邊逐字一致(${Object.keys(QUEUED_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// Hyperliquid 三型的值:到期日(台灣那天)兩邊算出同一個字;金額的門檻與寫法網頁、電腦版(事件列、系統通知)、api 四處同一套;標題同 api;到期的級別、原因 resumed 的級別同 api
{ const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), apiF = (f) => fs.readFileSync(path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", f), "utf8");
  const wDay = (lang) => new Function("document", web.slice(web.indexOf("        function ovTwDay("), web.indexOf("\n        }\n", web.indexOf("        function ovTwDay(")) + 11) + "return ovTwDay;")({ documentElement: { lang } });
  const dDay = (lang) => new Function("t", desk.slice(desk.indexOf("function trTwDay("), desk.indexOf("\n}\n", desk.indexOf("function trTwDay(")) + 2) + "return trTwDay;")((k, v) => Object.entries(v).reduce((s, [n, x]) => s.split("{" + n + "}").join(x), poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po"))[k]));
  const at = [Date.UTC(2027, 0, 19, 15, 59), Date.UTC(2027, 0, 19, 16, 0), Date.UTC(2026, 11, 31, 16, 0), null, "x", 0, 1e20], show = (f) => JSON.stringify(at.map((x) => f(x)));
  ok("到期日兩邊同字(台灣午夜前後、跨年、讀不出來)", ["zh", "en"].every((l) => show(wDay(l)) === show(dDay(l))) && show(dDay("zh")) === JSON.stringify(["1 月 19 日", "1 月 20 日", "1 月 1 日", null, null, null, null]) && show(dDay("en")) === JSON.stringify(["Jan 19", "Jan 20", "Jan 1", null, null, null, null]), show(wDay("en")) + show(dDay("en")));
  const fmt = 'toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace(/\\.00$/, "")', nfy = apiF("notify.py"), evs = apiF("agent_events.py");
  ok("金庫金額:四處同一個門檻(0.01)與寫法", web.includes("usdc >= 0.01") && web.includes("usdc." + fmt) && [mainSrc, desk].every((s) => s.includes("v >= 0.01 ? v." + fmt)) && nfy.includes('f"{usdc:,.2f}".removesuffix(".00")') && nfy.includes("usdc >= 0.01"));
  const dz = poMap(path.join(__dirname, "..", "shell", "i18n", "zh.po")), de = poMap(path.join(__dirname, "..", "shell", "i18n", "en.po"));
  ok("標題、通知內文同 api", nfy.includes('"hl_vault_deposit": ("' + dz["tr.ov.evHlVault"] + '", "') && nfy.includes('"' + de["tr.ov.evHlVault"] + '")') && nfy.includes(dz["tm.evHlVaultNoteNoAmt"]) && nfy.replace(/"\n\s*"/g, "").includes(de["tm.evHlVaultNoteNoAmt"])
    && ["evCertSoon", "evCertExpired"].every((k) => nfy.includes('"' + dz["tr.ov." + k] + '"') && nfy.includes('"' + de["tr.ov." + k] + '"'))
    && [dz, de].every((d) => d["tm.evHlVaultNote"].endsWith(d["tm.evHlVaultNoteNoAmt"]) && d["tm.evHlVaultNote"].slice(0, -1) === d["tr.ov.evHlVaultNote"]));
  ok("主行程的英文退路同 en.po", mainSrc.includes('ev_hl_vault_deposit: "' + de["tr.ov.evHlVault"] + '", ev_hl_vault_deposit_n: "' + de["tm.evHlVaultNote"] + '"') && mainSrc.includes('ev_hl_vault_deposit_no_amt_n: "' + de["tm.evHlVaultNoteNoAmt"] + '"'));
  ok("…API 錢包到期那四句與日期也同 en.po", ['ev_broker_cert_expiring_live: "' + de["tr.ov.evCertSoon"] + '"', 'ev_broker_cert_expiring_live_n: "' + de["tr.ov.evCertSoonNote"] + '"', 'ev_broker_cert_expiring_live_expired: "' + de["tr.ov.evCertExpired"] + '"',
    'ev_broker_cert_expiring_live_expired_n: "' + de["tr.ov.evCertExpiredNote"] + '"', 'tw_day: "' + de["tr.ov.twDay"] + '"'].every((x) => mainSrc.includes(x)));
  // 指令過期:兩邊點名同一組指令,鈕名同字(網頁用自己的 key)
  const names = (src, re, end) => { const i = src.search(re); return (src.slice(i, src.indexOf(end, i)).match(/\b[a-z_]+(?=: (?:"tr|I18N))/g) || []).sort().join(); };
  const dn = names(desk, /const TR_EXP_CMD = \{/, "};"), wn = names(web, /const CMD = \{ resume:/, "};"), wz = poMap(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po")), we = poMap(path.join(webDir, "app", "translations", "en", "LC_MESSAGES", "messages.po"));
  ok("指令過期:兩邊點名同一組指令,鈕名同字", dn.split(",").length === 11 && dn === wn && [[dz, wz], [de, we]].every(([d, w]) => [["tr.start", "workspace_pf_start"], ["tr.cf.title", "workspace_cf_title"], ["tr.unbind", "workspace_pf_unbind"], ["tr.acct.btn", "workspace_pf_book_confirm"], ["tr.stopFlat", "workspace_pf_stop_flat"], ["tr.ub.closeGo", "workspace_pf_ub_close_go"], ["tr.ov.evExpConnect", "symp_connect"]].every(([a, b]) => d[a] && d[a] === w[b])), dn + " / " + wn);
  // 兩種平倉一起過期:哪一種先按都用同一句,而且跟 api 同一個(_expired_close 照 _COMMAND_EXPIRED_CLOSE 的先後挑)
  { const fn = (s, head, end) => { const i = s.indexOf(head); return i < 0 ? "" : s.slice(i, s.indexOf(end, i) + end.length); }, dict = nfy.slice(nfy.indexOf("_COMMAND_EXPIRED_CLOSE = {"), nfy.indexOf("\n}\n", nfy.indexOf("_COMMAND_EXPIRED_CLOSE = {")));
    const want = (dict.match(/^    "([a-z_]+)": \(/gm) || []).map((x) => x.match(/"(.+)"/)[1]), any = "new Proxy({}, { get: () => 'x' })";
    const dx = new Function("t", "LANG", "trAcctNameClean", fn(desk, "const TR_EXP_CMD = {", "};") + "\n" + fn(desk, "const trExpiredAccts", "\n") + fn(desk, "function trExpired(", "\n}\n") + "return trExpired;")(() => "x", "zh", (x) => x);
    const wx = new Function("I18N", "IS_CJK", ["ovExpired", "ovExpiredAccts", "pfAcctNameClean", "pfUnitParen"].map((n) => fn(web, "function " + n + "(", "\n        }\n")).join("") + "return ovExpired;")(new Function("return " + any)(), true), both = [want, want.slice().reverse()];
    ok("兩種平倉一起過期,兩種順序:電腦版、網頁都跟 api 用同一個", want.length === 2 && /next\(\(c for c in _COMMAND_EXPIRED_CLOSE if c in/.test(nfy) && both.every((c) => dx({ commands: c }).close === want[0] && wx({ commands: c }).close === want[0]), JSON.stringify([want, both.map((c) => [dx({ commands: c }).close, wx({ commands: c }).close])]));
    const two = { commands: ["close_all", "close_then_unbind", "resume"], command_accounts: [{ cmd: "close_then_unbind", account: "okx__a2", name: "短線" }] };
    ok("一起過期的別的操作寫是哪個帳戶,兩邊同字", JSON.stringify(dx(two).what) === '["x（短線）","x"]' && JSON.stringify(wx(two).what) === JSON.stringify(dx(two).what), JSON.stringify([dx(two).what, wx(two).what]));
    const flat = dict.replace(/"\n\s*"/g, "");
    ok("暫停並關閉部位過期:出口那半句電腦版同 api", [dz, de].every((d) => flat.includes(d["tr.ov.evExpPausedNote"].split(d === dz ? "Blave 不會平。" : "won’t close them. ")[1])), dz["tr.ov.evExpPausedNote"]); }
  const lvOf = (ty) => (new RegExp('"' + ty + '": \\{"level": (P\\d)').exec(evs) || [])[1], inList = (s, name, ty) => s.slice(s.indexOf("const " + name + " = ["), s.indexOf("];", s.indexOf("const " + name + " = ["))).includes('"' + ty + '"');
  ok("級別同 api:金庫、有配錢的到期 P1,其他到期 P2,中途按了啟動下單 P3", lvOf("hl_vault_deposit") === "P1" && lvOf("broker_cert_expiring_live") === "P1" && lvOf("broker_cert_expiring") === "P2"
    && inList(desk, "TR_EV_P1", "hl_vault_deposit") && inList(desk, "TR_EV_P1", "broker_cert_expiring_live") && inList(desk, "TR_EV_P2", "broker_cert_expiring") && /if event_type == "order_error" and \(data or \{\}\)\.get\("reason"\) == "resumed":\n\s*return P3/.test(evs)
    && desk.includes('if (type === "order_error" && trCloseResumed(d)) return 3;') && web.includes('if (type === "order_error" && pfCloseResumed(d)) return 3;'));
  const LEFT = 'if (type === "team_member_left") return d.keys === false ? 2 : 1;';
  ok("成員離開團隊的級別三邊一樣:keys 是 false 才 P2,沒帶照 P1", lvOf("team_member_left") === "P1" && /if event_type == "team_member_left":\n\s*(?:#.*\n\s*)*return P2 if \(data or \{\}\)\.get\("keys"\) is False else P1/.test(evs) && desk.includes(LEFT) && web.includes(LEFT)); }
// …而且 api 的 TG／信件那句(openclaw/notify.py _MANUAL_CLOSE_QUEUED,有沒有 until 同一句)代入同一組值,
// 跟電腦版／網頁逐字同。從原始碼取 tuple 與欄位值,不 import api(那邊要 config 與資料庫)
{ const apiNotify = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py");
  const src = fs.existsSync(apiNotify) ? fs.readFileSync(apiNotify, "utf8") : "";
  const block = (src.match(/_MANUAL_CLOSE_QUEUED = \(([\s\S]*?)\n\)/) || [])[1] || "";
  const parts = [], lit = /"((?:[^"\\]|\\.)*)"\s*(,?)/g;
  let cur = "", m;
  while ((m = lit.exec(block))) { cur += m[1]; if (m[2]) { parts.push(cur); cur = ""; } }
  if (cur) parts.push(cur);
  const BROKER = { zh: "群益", en: "Capital" };
  for (const [i, lang] of [[0, "en"], [1, "zh"]]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    // {app_zh} 的值自己帶後面那個空格(notify 的說明)
    const a = parts[i] && parts[i].replace(/^🚨 /, "").split("{broker_" + lang + "}").join(BROKER[lang]).split("{firm_en}").join("Capital").split("{app_zh}").join("群益 app ");
    const ui = (tpl) => typeof tpl === "string" ? tpl.split("{broker}").join(BROKER[lang]) : null, d = ui(dp["tr.ov.evManualCloseQueued"]), w = ui(wp["workspace_ov_ev_manual_close_queued"]);
    ok(`全部平倉群益上一筆還在等回報 ${lang}:api(TG／信)、電腦版、網頁三邊逐字一致`, !!a && !/[{}]/.test(a) && a === d && a === w, `api「${a}」 電腦版「${d}」 網頁「${w}」`);
  } }
// …整家沒平成(symbol "*")那三句也比 api(_CLOSE_ALL_FAILED、_ANY、_PAPER);模擬那句 api 多講是模擬帳戶,只比後半
{ const apiNotify = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py");
  const src = fs.existsSync(apiNotify) ? fs.readFileSync(apiNotify, "utf8") : "";
  const tuple = (name) => { const body = (new RegExp("^" + name + " = \\(([\\s\\S]*?)\\n\\)", "m").exec(src) || [])[1] || "", out = [], lit = /"((?:[^"\\]|\\.)*)"[ \t]*(,?)/g; let cur = "", m;
    while ((m = lit.exec(body))) { cur += m[1]; if (m[2]) { out.push(cur); cur = ""; } } if (cur) out.push(cur); return out; };
  const V = { firm_en: "Binance", close_en: "Binance", head_zh: "Binance ", app_zh: " Binance app " };
  for (const [i, lang] of [[0, "en"], [1, "zh"]]) { const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), J = lang === "en" ? " " : "";
    const api = (name) => (tuple(name)[i] || "").replace(/^\{mark\} /, "").replace(/\{(\w+)\}/g, (x, k) => (k in V ? V[k] : x)), ui = (a, b) => (dp[a] + J + dp[b]).split("{venue}").join("Binance");
    const one = api("_CLOSE_ALL_FAILED"), any = api("_CLOSE_ALL_FAILED_ANY"), paper = api("_CLOSE_ALL_FAILED_PAPER");
    ok("整家沒平成 " + lang + ":api(TG／信)跟電腦版逐字一致(網頁在上面比過)", one === ui("tr.ov.evCloseAllFail", "tr.ov.evCloseAllFailDo") && any === ui("tr.ov.evCloseAllFailAny", "tr.ov.evCloseAllFailDoAny") && !!paper && paper.endsWith(dp["tr.ov.evCloseAllFailDoPaper"]), [one, any, paper].join(" | "));
    ok("整家沒平成 " + lang + ":電腦版系統通知的內文是同一句", any === dp["tr.ov.evCloseAllFailAny"] + J + dp["tr.ov.evCloseAllFailDoAny"] && any.endsWith(dp["tm.evCloseAllFailNote"]), dp["tm.evCloseAllFailNote"]);
  }
  const en = poMap(path.join(__dirname, "..", "shell", "i18n", "en.po")), mainJs = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  ok("整家沒平成:main.js 的英文備援同字串表", mainJs.includes('ev_order_error_star_n: ' + JSON.stringify(en["tm.evCloseAllFailNote"])), en["tm.evCloseAllFailNote"]); }
// 總覽的未實現那一格(雲端):名稱與說明兩邊同一句
for (const lang of ["zh", "en"]) { const d = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), w = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok("總覽未實現 " + lang + ":名稱與說明逐字同", !!d["tr.ov.unreal"] && d["tr.ov.unreal"] === w.workspace_ov_unreal && d["tr.ov.unrealTip"] === w.workspace_ov_unreal_spot_note, d["tr.ov.unreal"] + " / " + w.workspace_ov_unreal); }
// 台指期三家的平倉沒做成(manager/flatten;0.2.8):哪一種、級別、整句、哪兩則算同一件,電腦版畫面、電腦版系統通知、網頁、api 四份同一套。
// 每一格的列在 tests/_close_rows.js。api 的函式用 ast 從原始碼切出來跑,不 import(那邊要 config 與資料庫);找不到就 fail
{ const CR = require("./_close_rows.js"), cp = require("child_process"), apiDir = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw");
  const mainJs = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const cutFn = (src, name) => { const i = src.indexOf("\nfunction " + name + "("); if (i < 0) throw new Error("找不到 " + name); return src.slice(i, src.indexOf("\n}\n", i) + 3); };
  const cutWeb = (name) => { const i = web.indexOf("        function " + name + "("); if (i < 0) throw new Error("網頁找不到 " + name); return web.slice(i, web.indexOf("\n        }\n", i) + 11); };
  const twHm = /^function trTwHm\(.*$/m.exec(desk)[0], table = desk.slice(desk.indexOf("const TR_CLOSE_CASE = {"), desk.indexOf("};", desk.indexOf("const TR_CLOSE_CASE = {")) + 2);
  const D = new Function(table + twHm + cutFn(desk, "trCloseCase") + cutFn(desk, "trManualCloseKnown") + cutFn(desk, "trManualCloseSame")
    + "const trEvPayload = (ev) => ev.data, trMs = (x) => Date.parse(x + 'Z'); return { trCloseCase, trManualCloseKnown, trManualCloseSame, T: TR_CLOSE_CASE };")();
  const M = new Function(/^const p1TwAt = .*$/m.exec(mainJs)[0] + cutFn(mainJs, "p1CloseCase") + "return p1CloseCase;")();
  const W = new Function(["pfCloseDef", "pfTwHm", "pfCloseCase"].map(cutWeb).join("") + "return { pfCloseCase, pfCloseDef };")();
  const PY = `import ast, json, sys, types
from datetime import datetime, timedelta, timezone
P1, P2, P3 = 1, 2, 3
def cut(name, want, ns):
    tree = ast.parse(open(sys.argv[1] + "/" + name, encoding="utf-8").read())
    body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in want) or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in want)]
    assert len(body) == len(want), (name, [getattr(n, "name", None) or n.targets[0].id for n in body])
    exec(compile(ast.Module(body=body, type_ignores=[]), name, "exec"), ns); return ns
N = cut("notify.py", ["_tw_hm", "_TW_BROKERS", "close_case", "_join", "_NO_REPORT", "_NO_REPORT_PART", "_CHECK_ORDERS", "_WAIT_RESULT", "_WAIT_OPEN", "_CLOSE_CASE_COPY", "_MANUAL_CLOSE_SNAPSHOT_LAG"], dict(datetime=datetime, timedelta=timedelta, timezone=timezone))
E = cut("agent_events.py", ["close_session", "_CLOSE_CASE_LEVEL"], dict(notify=types.SimpleNamespace(close_case=N["close_case"]), P1=P1, P2=P2, P3=P3))
O = cut("agent_overview.py", ["_close_known_before", "_close_queued_tw"], {})
rows = json.load(sys.stdin)
print(json.dumps(dict(cases=[N["close_case"](r["kind"], r) for r in rows], known=[r["kind"] == "manual_close_required" and (O["_close_known_before"](r) or O["_close_queued_tw"](r)) for r in rows],
  keys=[[r["kind"], r["exchange"], E["close_session"](r["kind"], r) or [None if r.get("reason") == "identity" else r.get("reason"), "day"]] for r in rows],
  level=E["_CLOSE_CASE_LEVEL"], copy=N["_CLOSE_CASE_COPY"], lag=N["_MANUAL_CLOSE_SNAPSHOT_LAG"])))`;
  const run = cp.spawnSync("python3", ["-I", "-c", PY, apiDir], { input: JSON.stringify(CR.ROWS.map((r) => r.row)), encoding: "utf8", env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
  let A = null; try { A = JSON.parse(run.stdout); } catch (_) { /* 下面記成紅 */ }
  for (const f of ["_close_unx.js", "_close_act.js", "fixtures/close_rows_mismatch.json"]) { const body = (d) => { try { return fs.readFileSync(path.join(d, "tests", f), "utf8"); } catch (_) { return null; } };
    ok("帳戶對不上:兩個 repo 的 tests/" + f + " 是同一份", body(path.join(__dirname, "..")) !== null && body(path.join(__dirname, "..")) === body(webDir), ""); }
  ok("平倉沒做成:讀得到 api 的 close_case、級別表與文案(設 BLAVE_API_DIR 指到有這幾種的 api)", !!A, String(run.stderr || run.error || "").trim().split("\n").slice(-1)[0]);
  // 加密交易所的快照落後(api notify._MANUAL_CLOSE_LAG_CRYPTO):中文整句同電腦版兩句接起來。{symbols_zh}、{app_zh} 自己帶空格
  { const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), a = /_MANUAL_CLOSE_LAG_CRYPTO = \([\s\S]*?"🚨 ([^"]+)",\n\)/.exec(fs.existsSync(path.join(apiDir, "notify.py")) ? fs.readFileSync(path.join(apiDir, "notify.py"), "utf8") : "");
    const en = /_MANUAL_CLOSE_LAG_CRYPTO = \(\s*"🚨 ([^"]+)"\s*"([^"]+)"/.exec(fs.existsSync(path.join(apiDir, "notify.py")) ? fs.readFileSync(path.join(apiDir, "notify.py"), "utf8") : "");
    ok("…英文也是", !!en && (en[1] + en[2]).replace("{symbols_en}", "{symbol}").replace("{firm_en}", "{venue}") === S.en["tr.ov.evLagCrypto"] + " " + S.en["tr.ov.evLagCryptoDo"], en && en[1] + en[2]);
    ok("加密交易所還沒讀到最新的部位:api 與電腦版逐字同", !!a && a[1].replace("{symbols_zh}", "{symbol} ").replace("{app_zh}", " {venue} app ") === S.zh["tr.ov.evLagCrypto"] + S.zh["tr.ov.evLagCryptoDo"], a && a[1]); }
  if (A) {
    const bad = CR.ROWS.filter((r, i) => [A.cases[i], D.trCloseCase(r.row.kind, r.row), M(r.row.kind, r.row), W.pfCloseCase(r.row.kind, r.row)].some((x) => x !== r.kase));
    ok(`平倉沒做成是哪一種:四份逐格同(${CR.ROWS.length} 格)`, bad.length === 0, bad.map((r) => r.id).join(", "));
    const fb = CR.FUBON.filter((r) => D.trCloseCase(r.row.kind, r.row) !== r.kase || W.pfCloseCase(r.row.kind, r.row) !== r.kase);
    ok(`…富邦的列兩邊逐格同(${CR.FUBON.length} 格)`, CR.FUBON.length > 0 && !fb.length, fb.map((r) => r.id).join(", "));
    const kb = CR.ROWS.filter((r, i) => D.trManualCloseKnown(r.row) !== (!!A.cases[i] || A.known[i] === true) || (!!r.before) !== (A.known[i] === true && !A.cases[i]));
    ok("…本來就認得的那幾種也同 api _close_known_before、_close_queued_tw", kb.length === 0, kb.map((r) => r.id).join(", "));
    // 同一種「沒回報」的三句變體(已成交幾口、約 2 分鐘內查得到)級別照 no_report,字在下面逐句比
    const MORE = { no_report_part: ["evCloseNoReportPart"], no_report_short: ["evUnxNoReport", "evCloseWaitTrade"], no_report_part_short: ["evUnxNoReportPart", "evCloseWaitTrade"] };
    const lv = Object.keys(D.T).filter((c) => { const l = A.level[c] || 1; return !D.T[c] || D.T[c][0] !== l || !W.pfCloseDef(c) || W.pfCloseDef(c)[0] !== l; });
    ok("…級別三份同(api _CLOSE_CASE_LEVEL,不在表裡的是 P1)", JSON.stringify(Object.keys(A.copy).sort()) === JSON.stringify(Object.keys(D.T).concat(Object.keys(MORE)).sort()) && Object.keys(D.T).length === 8 && lv.length === 0, lv.join(", "));
    // 去重:同一刻的兩列,api 的鍵相同 ⇔ 電腦版把它們當同一件
    const known = CR.ROWS.map((r, i) => ({ r, k: JSON.stringify(A.keys[i]) })).filter((x) => D.trManualCloseKnown(x.r.row)), ts = Date.parse(CR.PRESSED + "Z") / 1000, diff = [];
    for (const x of known) for (const y of known) if (D.trManualCloseSame({ type: x.r.row.kind, ts, data: x.r.row }, y.r.row) !== (x.k === y.k)) diff.push(x.r.id + " / " + y.r.id);
    ok(`…哪兩則算同一件:電腦版 trManualCloseSame 同 api 的去重鍵(${known.length} × ${known.length})`, diff.length === 0, diff.slice(0, 6).join("; "));
    for (const [i, lang] of [[0, "en"], [1, "zh"]]) {
      const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
      const api = (s) => s.replace(/^\S+ /, "").split("{broker_" + lang + "}").join("{broker}").split("{firm_en}").join("{broker}").split("{app_zh}").join("{broker} app "), first = (s) => String(s).split(lang === "zh" ? "。" : ". ")[0];
      const wKey = (c) => (new RegExp("\\b" + W.pfCloseDef(c)[1] + ": \\{\\{ _\\('([^']+)'\\)").exec(web) || [])[1];
      const rows = Object.keys(D.T).map((c) => ({ c, d: dp[D.T[c][1]], w: wp[wKey(c)], a: api(A.copy[c][i]) }));
      const msg = (k) => (new RegExp("\\bov" + k[0].toUpperCase() + k.slice(1) + ": \\{\\{ _\\('([^']+)'\\)").exec(web) || [])[1], two = (m, ks) => ks.map((k) => m(k) || "沒有 " + k).join(lang === "zh" ? "" : " ");
      for (const [c, ks] of Object.entries(MORE)) rows.push({ c, d: two((k) => dp["tr.ov." + k], ks), w: two((k) => wp[msg(k)], ks), a: api(A.copy[c][i]) });
      rows.push({ c: "snapshot_lag", d: dp["tr.ov.evManualCloseLag"], w: wp.workspace_ov_ev_manual_close_lag, a: api(A.lag[i]) });
      // 開盤前第一次按那兩種:推播比畫面長(離開畫面的人看不到部位表),只比第一句
      const off = rows.filter((x) => !x.d || x.d !== x.w || (/^wait_open/.test(x.c) ? first(x.d) !== first(x.a) : x.d !== x.a));
      ok(`平倉沒做成 ${lang}:電腦版、網頁、api 逐字同(${rows.length} 句)`, rows.length === 12 && off.length === 0, off.map((x) => JSON.stringify(x)).join("; "));
      // 帳戶對不上時換的那 14 句。整句逐格比設計師的表在 check_shell_close_row_mismatch.js、網頁 check_pf_close_row_mismatch.js,兩支用的表要是同一份
      const uk = Object.keys(dp).filter((k) => /^tr\.ov\.evUnx/.test(k)), ub = uk.filter((k) => dp[k] !== wp["workspace_ov_ev_unx" + k.slice(11).replace(/[A-Z]/g, (c) => "_" + c.toLowerCase())]);
      ok(`帳戶對不上時的平倉列 ${lang}:電腦版、網頁逐字同(${uk.length} 句)`, uk.length === 14 && ub.length === 0, ub.join(", "));
    }
  } }
// 啟動下單框(mockup 03 A 版,2026-11-04;web 同框同字):標題、選項字、兩句說明、補齊怎麼下的四句、常駐句、兩顆主鈕字、「細節」兩邊逐字同(zh / en)。模擬／真錢同字,兩邊都收成一個 key
// 電腦版那一行說明(tr.stopLine)與小卡五條是本機環境的話(電腦睡眠就停…),網頁在雲端講的是主機停機,內容依環境、不比
const START_PAIRS = { "tr.start": "workspace_pf_start", "tr.opt.legend": "workspace_pf_start_group", "tr.opt.catch": "workspace_pf_opt_catch", "tr.opt.wait": "workspace_pf_opt_wait",
  "tr.opt.catchDesc": "workspace_pf_opt_catch_paper", "tr.opt.waitDesc": "workspace_pf_opt_wait_paper",
  "macct.catchDescMix": "workspace_acct_catch_desc_mix",   // 設計稽核 r3 §3:整機框混了台灣期貨券商、下單方式不是市價(網頁同輪加同一句,msgid 照這個)
  "tr.opt.catchHow.market": "workspace_pf_catch_how_market", "tr.opt.catchHow.twap": "workspace_pf_catch_how_twap", "tr.opt.catchHow.chase": "workspace_pf_catch_how_chase", "tr.opt.catchHow.custom": "workspace_pf_catch_how_custom",
  "tr.keep.own": "workspace_pf_keep_own", "tr.keep.ownFirst": "workspace_pf_keep_own_first", "tr.keep.ownBuilt": "workspace_pf_keep_own_built", "tr.startWait": "workspace_pf_start_wait", "tr.startCatchUp": "workspace_pf_start_catch_up", "cf.more": "workspace_pf_more",
  "tr.deferTxfCancel": "workspace_pf_defer_txf_cancel",   // 稽核 0153 Y2:延後的台指期平倉會被啟動取消(zh 是 Wei 核准原文)
  "tr.closeAllWarn2Z": "workspace_pf_close_all_warn2_z",   // 停止框後果句沒有策略設金額那一版(稽核 release-0154 S1)
  // 0.1.58 補齊排第一(spec 0158-catchup-intro §1.6):讀過帳沒有單、按下時單變了
  "tr.opt.catchNoneNow": "workspace_pf_opt_catch_none", "tr.opt.catchChanged": "workspace_pf_opt_catch_changed",
  // 單那一行「會」只寫第一筆(設計稽核 0158 S3)
  "tr.opt.catchWill": "workspace_pf_catch_will", "tr.opt.catchWillMore": "workspace_pf_catch_will_more",
  // 讀到帳之前補齊停用的原因(Wei 裁定稽核 0158 R1)
  "tr.opt.catchNeedRead": "workspace_pf_opt_catch_need_read",
  "tr.wait.at": "workspace_pf_wait_at", "tr.wait.open": "workspace_pf_wait_open", "pres.head.retry": "workspace_pres_head_retry",   // 等開盤那一行、統一重試登入那句
  // 0.1.60 等第一個訊號(spec add-then-start-0160 補記):取代 catchNeedSignal——正在算、1 分鐘逾時、〔重新整理〕
  "tr.opt.catchComputing": "workspace_pf_opt_catch_computing", "tr.opt.catchLate": "workspace_pf_opt_catch_late", "tr.opt.catchRetry": "workspace_pf_opt_catch_retry",
  // 0.1.60 加入並啟動下單(spec add-then-start-0160 A-1、A-3;表面表要求字串配對):金額框主鈕、取消啟動框後說明行兩句
  "sp.cf.addStart": "workspace_sp_cf_add_start", "sp.addedIdle": "workspace_sp_added_idle", "sp.addedHalted": "workspace_sp_added_halted",
  // 0.1.62 啟動框部位未知(spec 0162 a-start-catch §4):等交易所回報部位 1 分鐘逾時、讀帳失敗
  "tr.opt.catchPosLate": "workspace_pf_opt_catch_pos_late", "tr.opt.catchReadErr": "workspace_pf_opt_catch_read_err",
  "tr.cloud.restartStopped": "workspace_pf_paused_restart", "tr.cloud.restartStoppedFlat": "workspace_pf_paused_restart_flat" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(START_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || dp[d] !== wp[w]);
  // 送單後等快照(SnapshotLag):電腦版帶券商名,網頁只會有永豐、句子寫死它
  const wait = dp["tr.posPending"] || "", web = wp.workspace_pf_sp_pos_pending;
  ok(`送單後等回報 ${lang}:網頁那句就是電腦版的句子(帶券商名,或填了永豐)`, wait.includes("{venue}") && [wait, wait.replace("{venue}", lang === "zh" ? "永豐" : "SinoPac")].includes(web), wait + " vs " + web);
  ok(`啟動下單框 ${lang} 兩邊逐字一致(${Object.keys(START_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// Blave AI 402 卡(spec login-upgrade-buttons-0150 §1.5、§5 第 13 條):沒卡、有卡兩態的句子與四顆鈕字,zh / en 逐字一致。任一邊沒有這個 key 也算紅
const CREDIT_FAULT_PAIRS = { "fault.noCredit": "workspace_fault_no_credit", "fault.needCard": "workspace_fault_need_card", "fault.noCreditBtn": "workspace_fault_act_topup",
  "acct.addCard": "workspace_fault_act_card", "acct.cryptoTopup": "workspace_fault_act_crypto", "fault.resend": "workspace_fault_act_resend" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(CREDIT_FAULT_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || dp[d] !== wp[w]);
  ok(`Blave AI 402 卡 ${lang} 兩邊逐字一致(${Object.keys(CREDIT_FAULT_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 回合失敗卡(spec desktop-turn-failed-2026-11-29 §9;參照面 = 網頁工作頁的 FAULT／FAULT_ACT):四個碼的句子(電腦版雲端那份)、三顆鈕字、兩個完成態、
// 〔確認做到哪〕送的固定句(雲端那份),zh / en 逐字一致。電腦版多的那幾句進豁免表並寫理由;兩邊任何一句沒配對也沒豁免就紅(列舉,不靠這張手寫表)
const KF_PAIRS = { "kf.up.cloud": "workspace_fault_not_started_upstream", "kf.ns.cloud": "workspace_fault_not_started", "kf.part": "workspace_fault_partial", "kf.max": "workspace_fault_max_turns",
  "fault.resend": "workspace_fault_act_resend", "kf.check": "workspace_fault_act_check", "kf.narrow": "workspace_fault_act_narrow",
  "fault.resendDone": "workspace_fault_act_resend_done", "kf.checkDone": "workspace_fault_act_check_done", "kf.msgCheck.cloud": "workspace_fault_ask_sent" };
const KF_EXEMPT = {
  "kf.up": "本機那份:這個畫面對著這台電腦送出的回合,「主機」寫成「電腦」(雙視角;網頁只有雲端主機)",
  "kf.ns": "同上",
  "kf.msgCheck": "同上(送給 agent 的固定句)",
  "kf.net": "連不上:本機網路是用戶修得了的;雲端主機的網路不是,網頁沒有這一張",
  "kf.timeEnd": "滿 35 分鐘講明:這次只做電腦版(spec desktop-turn-fault-reason §6);雲端同為 35 分鐘,要做另開一份",
  "kf.time": "同 kf.timeEnd",
  "kf.timeBare": "同 kf.timeEnd",
  "kf.cloudGated": "卡上對象是雲端、雲端主機不能接指令:網頁單主機,主機不能接指令時輸入框本身就停用",
  "kf.partBare": "中途斷了的短句:畫面上這一輪沒有步驟收據可指(接上的回合、零工具寫到一半就斷)。網頁收到 chunk 當下出卡、沒有接上去的回合",
  "fault.noCreditPart": "既有卡與「中途斷了」／「步驟超限」並存時把「沒有跑」換成「沒有跑完」:網頁的 402 卡與失敗卡是同一個 chunk 二選一,不會並存",
  "fault.needCardPart": "同上",
  "fault.authInvalidPart": "同上(網頁沒有本機登入失效這張卡)",
  "fault.localAuthPart": "同上(網頁沒有本機 AI 登入這張卡)",
  "fault.local403Part": "同上(網頁沒有本機 Claude 403 這張卡)",
};
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(KF_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`回合失敗卡 ${lang} 兩邊逐字一致(${Object.keys(KF_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  const loose = Object.keys(dp).filter((k) => /^kf\.|^fault\..*Part$/.test(k) && !(k in KF_PAIRS) && !(k in KF_EXEMPT));   // fault.*Part = 既有卡與失敗卡並存時的句子
  const webLoose = Object.keys(wp).filter((k) => /^workspace_fault_/.test(k) && !Object.values(KF_PAIRS).includes(k) && !Object.values(CREDIT_FAULT_PAIRS).includes(k));
  ok(`回合失敗卡 ${lang}:電腦版每個 kf.* 與 fault.*Part 不是配對就是豁免;網頁每個 workspace_fault_* 都有配對`, loose.length === 0 && webLoose.length === 0 && Object.keys(KF_EXEMPT).every((k) => typeof dp[k] === "string"), JSON.stringify({ loose, webLoose }));
}
{ // 碼 → 哪一張卡、哪一顆鈕:電腦版 app.js 的 KF／KF_CODE 對網頁的 FAULT(no_credit 是 402 卡,電腦版走另一張既有卡,上面 CREDIT_FAULT_PAIRS 比)
  const appSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8"), i = appSrc.indexOf("const KF = {"), j = appSrc.indexOf("const KF_RAW_RE", i);
  const D = i >= 0 && j > i ? new Function(appSrc.slice(i, j) + "\nreturn { KF, KF_CODE };")() : null;
  const wsSrc = fs.readFileSync(wsPath, "utf8"), wi = wsSrc.indexOf("const FAULT = {"), W = {};
  if (wi >= 0) for (const m of wsSrc.slice(wi, wsSrc.indexOf("};", wi)).matchAll(/^\s*(\w+): \{ msg: "\w+", act: "(\w+)"(, limit: true)? \},/gm)) W[m[1]] = { act: m[2], limit: !!m[3] };
  const codes = Object.keys(W).filter((c) => c !== "no_credit");
  ok("回合失敗卡:同一個錯誤碼兩邊出同一顆鈕(再送一次／確認做到哪／縮小範圍再問),步驟超限兩邊都是灰的;碼的集合一致",
    !!D && codes.length === 4 && JSON.stringify(Object.keys(D.KF_CODE).sort()) === JSON.stringify(codes.slice().sort())
    && codes.every((c) => { const k = D.KF[D.KF_CODE[c]]; return !!k && k.act === W[c].act && !!k.gray === W[c].limit; }), JSON.stringify({ D: D && D.KF_CODE, W }));
  ok("回合失敗卡:帶碼的四張用的句子就是上面配對的那四句(雲端那份;沒有雲端份的兩邊共用一句)",
    !!D && JSON.stringify(Object.keys(D.KF_CODE).map((c) => { const k = D.KF[D.KF_CODE[c]]; return KF_PAIRS[k.cloud || k.text]; }).sort()) === JSON.stringify(codes.map((c) => "workspace_fault_" + c).sort()));
}
// 台指期休市全部平倉照送、拒了是失敗(spec txf-close-or-fail;designer txf-close-or-fail-copy-2026-11-16):統一回休市那一列、
// 拒單 token market_closed 的白話句(網頁不帶標的:去掉開頭 {sym} 、首字大寫後比),兩邊同批上線,任一邊沒有也算紅。
// 停止框／啟動框的台指期句兩邊都拿掉了(字串刪了才拿掉配對)
const TXF_FAIL_PAIRS = { "tr.ov.evBrokerShut": "workspace_ov_ev_broker_session_closed", "tr.err.marketClosed": "workspace_pf_err_market_closed",
  "tr.err.marketClosedRun": "workspace_pf_err_market_closed_run", "tr.err.marketClosedThen": "workspace_pf_err_market_closed_then" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const norm = (v) => typeof v === "string" ? v.trim().replace(/%\((\w+)\)s/g, "{$1}").replace(/^\{sym\} /, "").replace(/^[a-z]/, (c) => c.toUpperCase()) : v;
  const bad = Object.entries(TXF_FAIL_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || norm(dp[d]) !== norm(wp[w]));
  ok(`台指期休市平不了 ${lang}:${Object.keys(TXF_FAIL_PAIRS).length} 句兩邊逐字一致`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
ok("停止框／啟動框的台指期休市句兩邊都不在", ["tr.stopTxfClosed", "tr.stopTxfClosedN", "tr.stopTxfClosedOld", "tr.stopTxfClosedOldN", "tr.means.txfClose", "tr.means.txfCloseOld"]
  .every((k) => !new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"').test(fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "zh.po"), "utf8")))
  && !/workspace_pf_stop_txf_closed|workspace_pf_more_txf_close/.test(fs.readFileSync(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po"), "utf8")));
// 雲端視角的時鐘句(只剩 0.1.53 雲端 lib 寫的延後列):電腦版雲端那組 = 網頁(網頁只有主機一個視角)
const CLOUD_CLOCK_PAIRS = { "tr.cloud.ov.evDeferClockNote": "workspace_ov_ev_defer_clock_note", "tr.cloud.ov.evDeferClockFarNote": "workspace_ov_ev_defer_clock_far_note" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(CLOUD_CLOCK_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`雲端視角時鐘句 ${lang}:${Object.keys(CLOUD_CLOCK_PAIRS).length} 句兩邊逐字一致`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 模擬帳戶總權益氣泡接的第二句:兩邊逐字同;網頁 en 把接句的空白放在字串開頭(電腦版接的時候才加),所以先 trim。任一邊沒有這個 key 也算紅
const PAPER_TIP_PAIRS = { "cx.perfNote": "workspace_ov_equity_tip_paper" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(PAPER_TIP_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d].trim() !== wp[w].trim());
  ok(`模擬總權益氣泡第二句 ${lang} 兩邊逐字一致`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
/* 連接框案一(spec connect-account-plan1 §7):兩邊同一句的那幾個,zh / en 逐字一致,任一邊找不到也算紅。web 只有雲端主機,
   IP 那句與金鑰去向那句對的是電腦版雲端視角的字(cx.ip.lineCloud／cx.fact.keyCloud)。雲端每一家步驟 1 都常駐 IP,被拒不再補一次,
   所以「設了白名單的話」那句(web workspace_cx_ip_add)兩邊都拿掉了 */
const CX_PLAN1_PAIRS = { "cx.title": "workspace_cx_title", "cx.paperFoot": "workspace_cx_paper_foot", "cx.change": "workspace_cx_change", "cx.keyPage": "workspace_cx_key_page",
  "cx.perm.futures": "workspace_cx_perm_futures", "cx.perm": "workspace_cx_perm", "cx.ip.lineCloud": "workspace_cx_ip_line", "cx.ip.copiedOpen": "workspace_cx_ip_copied_open",
  "cx.replacePaper": "workspace_cx_replace_paper", "cx.fact.keyCloud": "workspace_cx_fact_key" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(CX_PLAN1_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d].trim() !== wp[w].trim());
  ok(`連接框案一的字 ${lang} 兩邊逐字一致(${Object.keys(CX_PLAN1_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 永豐期貨開通精靈(web 工作頁雲端開通,spec sinopac-web-connect §9 表面表第二列;參照面電腦版 renderer/sinopac.js 雲端視角):
// 兩邊都列舉:web 每一個 workspace_sino_*、電腦版 renderer/sinopac.js 每一個 sp.*,要嘛在 SINO_PAIRS 跟電腦版逐字同(zh / en,佔位兩邊都是 {x}),要嘛在 SINO_WEB_ONLY／SINO_DESKTOP_ONLY 附理由,否則紅
const SINO_PAIRS = { "sp.title": "workspace_sino_title", "sp.keyPage": "workspace_sino_key_page", "sp.permCloud": "workspace_sino_perm_cloud",
  "sp.pfx": "workspace_sino_pfx", "sp.pfxPick": "workspace_sino_pfx_pick", "sp.pfxHint": "workspace_sino_pfx_hint", "sp.pfxPicked": "workspace_sino_pfx_picked",
  "sp.pfxOther": "workspace_sino_pfx_other", "sp.id": "workspace_sino_id", "sp.idHint": "workspace_sino_id_hint", "sp.pwOther": "workspace_sino_pw_other",
  "sp.caPw": "workspace_sino_ca_pw", "sp.caPwHint": "workspace_sino_ca_pw_hint", "sp.storeCloud": "workspace_sino_store_cloud", "sp.storeTipCloud": "workspace_sino_store_tip_cloud",
  "cx.chk.keyFormatV": "workspace_sino_err_key_fmt", "sp.err.idFmt": "workspace_sino_err_id_fmt", "sp.err.pfxFile": "workspace_sino_err_pfx_file",
  "sp.err.pfxOpen": "workspace_sino_err_pfx_open", "sp.err.caPw": "workspace_sino_err_ca_pw", "sp.err.pfxExp": "workspace_sino_err_pfx_exp",
  "sp.s.setup": "workspace_sino_s_setup", "sp.s.setupFail": "workspace_sino_setup_fail", "sp.s.login": "workspace_sino_s_login", "sp.s.loginRun": "workspace_sino_s_login_run",
  "sp.s.loginDone": "workspace_sino_s_login_done", "sp.s.sim": "workspace_sino_s_sim", "sp.s.simRun": "workspace_sino_s_sim_run", "sp.s.simWait": "workspace_sino_s_sim_wait",
  "sp.s.simDone": "workspace_sino_s_sim_done", "sp.s.worker": "workspace_sino_s_worker", "sp.s.workerRun": "workspace_sino_s_worker_run", "sp.s.workerFail": "workspace_sino_s_worker_fail",
  "sp.confirm": "workspace_sino_confirm", "sp.err.key": "workspace_sino_err_key", "sp.err.noFut": "workspace_sino_err_no_fut", "sp.err.cert": "workspace_sino_err_cert",
  "sp.fixCert": "workspace_sino_fix_cert", "sp.err.full": "workspace_sino_err_full", "sp.err.fullHint": "workspace_sino_err_full_hint", "sp.err.net": "workspace_sino_err_net",
  "sp.err.unknown": "workspace_sino_err_unknown", "sp.err.version": "workspace_sino_err_version", "sp.err.notOpen": "workspace_sino_err_not_open",
  "sp.err.workerOn": "workspace_sino_err_worker_on", "sp.err.notBound": "workspace_sino_err_not_bound", "sp.err.sendAgain": "workspace_sino_err_send_again",
  "sp.sim.do": "workspace_sino_sim_do", "sp.sim.hint": "workspace_sino_sim_hint", "sp.signPage": "workspace_sino_sign_page", "sp.sim.go": "workspace_sino_sim_go",
  "sp.sim.closedCloud": "workspace_sino_sim_closed_cloud", "sp.sim.wait": "workspace_sino_sim_wait", "sp.sim.notYet": "workspace_sino_sim_not_yet",
  "sp.sim.notYetHint": "workspace_sino_sim_not_yet_hint", "sp.sim.rej": "workspace_sino_sim_rej", "sp.sim.again": "workspace_sino_sim_again", "sp.done.lead": "workspace_sino_done_lead",
  "sp.ub.x0": "workspace_sino_ub_x0", "sp.head.stopped": "workspace_sino_head_stopped", "sp.err.notSigned": "workspace_sino_err_not_signed",
  "sp.ev.unreachMin": "workspace_sino_ev_unreach_min", "sp.ev.unreachHour": "workspace_sino_ev_unreach_hour", "sp.ev.unreachNote": "workspace_sino_ev_unreach_note",
  "sp.ev.unreachNoteLong": "workspace_sino_ev_unreach_note_long", "sp.acct.readFail": "workspace_sino_acct_read_fail",
  // 網頁用通用 key 的那幾句
  "sp.fixKey": "workspace_pf_change_key", "sp.s.setupRun": "workspace_cap_s_setup_run", "sp.venue": "trust_venue_sinopac" };
const SINO_WEB_ONLY = {
  workspace_sino_err_host_old: "引的是各表面自己的更新鈕(網頁「立即更新」、電腦版 sp.err.hostOld「更新雲端主機」),同 evRestartStopFailedNote",
  workspace_sino_key_retry: "網頁主機金鑰過期自動重送前的那一句;電腦版 0.1.65 由 cloud_sinopac 帶碼重試、撞到用掉的碼改走驗證碼重寄(cx.kc.resent),字待裁" };
// 電腦版那一邊:renderer/sinopac.js 用到的每一個 sp.* 要嘛在 SINO_PAIRS,要嘛在這裡附理由
const SINO_DESKTOP_ONLY = {
  "sp.err.hostOld": "引的是各表面自己的更新鈕(同 SINO_WEB_ONLY.workspace_sino_err_host_old)",
  "sp.s.workerRetry": "網頁失敗列只看 worker.status,可以直接重按",
  "sp.perm": "本機視角:權限句寫「不設 IP」;雲端是 sp.permCloud", "sp.store": "本機視角的存放句;雲端是 sp.storeCloud", "sp.storeTip": "本機視角;雲端是 sp.storeTipCloud",
  "sp.sim.closed": "本機視角 08:00–20:00;雲端是 sp.sim.closedCloud", "sp.sim.twIp": "本機才有 s-twip(18:00 後只收台灣網路),網頁單主機沒有",
  "sp.sim.cut": "本機視角:審核查到一半 Blave 被關掉;雲端照舊只有 INTERRUPTED",
  "sp.err.clock": "「這台電腦的時間」只在本機;雲端落 r-unknown", "sp.err.clockHint": "同 sp.err.clock",
  "sp.err.noSeal": "這台電腦的加密儲存(本機 safeStorage)", "sp.err.rebound": "這台電腦存的那組對不上(本機 sinopac_local)",
  "sp.rekeyNote": "設定列〔換金鑰〕只在本機視角", "sp.done.n1": "完成頁「關機就不下單」只在本機(雲端 done 沒有 n1)", "sp.acct.down": "本機:講重開 Blave",
  "sp.acct.downCloud": "電腦版雲端視角帳戶列的永豐專用句;網頁用通用的 {name} 句(tr.acct.twDownCloud ↔ workspace_pf_tw_worker_down,下面逐字比)" };
// 雲端主機上的台股下單程式沒回應(帳戶列):電腦版通用句 tr.acct.twDownCloud 與網頁 workspace_pf_tw_worker_down 逐字同(spec web-desktop-catchup §6 C-3)
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok(`雲端台股下單程式沒回應 ${lang} 兩邊逐字一致(tr.acct.twDownCloud ↔ workspace_pf_tw_worker_down)`, typeof dp["tr.acct.twDownCloud"] === "string" && dp["tr.acct.twDownCloud"] === wp.workspace_pf_tw_worker_down,
    dp["tr.acct.twDownCloud"] + " vs " + wp.workspace_pf_tw_worker_down);
}
{ const rsrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "sinopac.js"), "utf8");
  const used = [...new Set([...rsrc.matchAll(/"(sp\.[A-Za-z0-9_.]+)"/g)].map((m) => m[1]))];
  const loose = used.filter((k) => !SINO_PAIRS[k] && !SINO_DESKTOP_ONLY[k]), gone = Object.keys(SINO_DESKTOP_ONLY).filter((k) => used.indexOf(k) < 0);
  ok(`永豐開通精靈:電腦版 renderer/sinopac.js 每一個 sp.* 都在配對表或豁免表(${used.length} 個),豁免表沒有電腦版已拿掉的`, used.length >= 70 && loose.length === 0 && gone.length === 0,
    "沒配對:" + loose.join(", ") + (gone.length ? ";豁免表多出:" + gone.join(", ") : "")); }
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(SINO_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`永豐開通精靈 ${lang} 兩邊逐字一致(${Object.keys(SINO_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  const paired = new Set(Object.values(SINO_PAIRS)), webKeys = Object.keys(wp).filter((k) => k.indexOf("workspace_sino_") === 0);
  const loose = webKeys.filter((k) => !paired.has(k) && !SINO_WEB_ONLY[k]), gone = Object.keys(SINO_WEB_ONLY).filter((k) => typeof wp[k] !== "string");
  ok(`永豐開通精靈 ${lang}:網頁每一個 workspace_sino_* 都在配對表或豁免表(${webKeys.length} 個),豁免表沒有網頁已拿掉的`, webKeys.length >= 67 && loose.length === 0 && gone.length === 0,
    "沒配對:" + loose.join(", ") + (gone.length ? ";豁免表多出:" + gone.join(", ") : ""));
}
// 團隊主機的拒收句(spec team-shared-host-mvp §8 S7;設計 team-mvp-d0 v2 §五):電腦版 key ↔ web msgid,zh / en 逐字一致,佔位兩邊同名({name}、{m})。
// 讀不到名字的版本兩邊都有(team.chg0 ↔ workspace_pf_cfg_changed_anon)。CONFIRM_ON_DESKTOP 只在網站(TEAM_WEB_ONLY):網站的〔同意〕與〔替他付款〕
// 在團隊主機開著時改到電腦版確認,電腦版本身就是那個出口、收不到這個碼;登記在 canon cross-surface-parity「團隊主機」那一列
const TEAM_PAIRS = { "tr.cloud.tokenRotating": "workspace_cx_token_rotating", "team.lock": "workspace_pf_lock", "team.lock1": "workspace_pf_lock_soon",
  "team.lockAnon": "workspace_pf_lock_anon", "team.lock1Anon": "workspace_pf_lock_soon_anon",
  "team.chg": "workspace_pf_cfg_changed", "team.chg0": "workspace_pf_cfg_changed_anon",
  // 〔重新載入〕鈕字、讀不到存檔版本那句(網站帶鈕的版本)、解散框換金鑰那句(網站團隊主機開著時)
  "team.chg.reload": "workspace_pf_team_reload", "team.cfgUnread": "workspace_pf_team_ver_unread_reload", "team.cl.key": "pnl_cf_dissolve_host_key" };
const TEAM_WEB_ONLY = { pnl_err_on_desk: "CONFIRM_ON_DESKTOP:叫人到電腦版同意,電腦版就是同意的地方",
  workspace_pf_lock_short: "讀不到分鐘數時用;電腦版的兩個來源(api 409 的 retry_after_min、機器拒收句的「約 N 分鐘」)都一定帶分鐘",
  workspace_pf_lock_anon_short: "同上,沒有名字的版本",
  workspace_pf_update_app: "刻意不同:網站的 UPDATE_APP 是這一頁的 JS 舊了、要重新整理;電腦版的是 app 版本舊了、要更新(team.err.update)",
  workspace_pf_team_ver_unread: "網站沒有〔重新載入〕鈕的那幾處(策略組合唯讀說明、套用按不了的原因)叫人重新整理頁面;帶鈕的那句是 workspace_pf_team_ver_unread_reload,跟電腦版 team.cfgUnread 逐字比(TEAM_PAIRS)" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(TEAM_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`團隊主機拒收句 ${lang} 兩邊逐字一致(${Object.keys(TEAM_PAIRS).length} 句:憑證換新中、部署鎖四句(有名字／有人 × 約 N 分鐘／1 分鐘內)、版本衝突兩句、〔重新載入〕、讀不到存檔版本、解散換金鑰)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  const gone = Object.keys(TEAM_WEB_ONLY).filter((k) => typeof wp[k] !== "string" || !wp[k]);
  ok(`團隊主機 ${lang}:只在網站的句子(${Object.keys(TEAM_WEB_ONLY).join(", ")})網站還在、電腦版沒有同義的 key`, gone.length === 0 && !Object.values(dp).some((v) => v === wp.pnl_err_on_desk || v === wp.workspace_pf_update_app || v === wp.workspace_pf_team_ver_unread), "網站找不到:" + gone.join(", "));
}
// Bitget 換帳戶類型:對不上的暫停句與清單(halt.mismatch)、事件列兩型(venue_mode_switched／venue_stops_missing)——zh / en 逐字一致,
// 任一邊找不到這個 key 也算紅(稽核 v033-integ 第二輪 R2-P3-3)
const BITGET_PAIRS = {
  "tr.haltBitgetMismatchUta": "workspace_pf_halt_bitget_mm_uta", "tr.haltBitgetMismatchClassic": "workspace_pf_halt_bitget_mm_classic",
  "tr.mm.colSym": "workspace_pf_mm_col_sym", "tr.mm.colBefore": "workspace_pf_mm_col_before", "tr.mm.colNow": "workspace_pf_mm_col_now",
  "tr.mm.none": "workspace_pf_mm_none", "tr.mm.foot": "workspace_pf_mm_foot",
  "tr.ov.evBitgetUta": "workspace_ov_ev_bitget_uta", "tr.ov.evBitgetClassic": "workspace_ov_ev_bitget_classic",
  "tr.ov.evBitgetNoStopUta": "workspace_ov_ev_bitget_nostop_uta", "tr.ov.evBitgetNoStopClassic": "workspace_ov_ev_bitget_nostop_classic",
  "tr.ov.evBitgetStopsUnreadUta": "workspace_ov_ev_bitget_stops_unread_uta", "tr.ov.evBitgetStopsUnreadClassic": "workspace_ov_ev_bitget_stops_unread_classic",
  "tr.ov.evBitgetNoStopNote": "workspace_ov_ev_bitget_nostop_note", "tr.ov.evBitgetStopsUnknown": "workspace_ov_ev_bitget_stops_unknown",
  // 連接框被拒存時的 Bitget 跟單／帶單帳戶金鑰(40731;web a516e865c)
  "cx.err.bitgetCopyKey": "workspace_cx_err_bitget_copy_key" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(BITGET_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`Bitget 換帳戶類型的暫停句／清單／事件列 ${lang} 兩邊逐字一致(${Object.keys(BITGET_PAIRS).length} 句)`, bad.length === 0,
    bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// Hyperliquid:停單原因、API 錢包列、續期／重新連接、簽章頁也會出現的錯誤句(specs/hl-web-design-review-2026-12-22.md §3;spec hyperliquid-trading §12)
const HL_PAIRS = { "tr.hl.haltGone": "workspace_hl_halt_gone", "tr.hl.haltMainKey": "workspace_hl_halt_main_key", "tr.hl.haltForeign": "workspace_hl_halt_foreign", "tr.hl.haltPlain": "workspace_hl_halt_plain",
  "tr.hl.wallet": "workspace_hl_wallet", "tr.hl.untilUnknown": "workspace_hl_unknown", "tr.hl.gone": "workspace_hl_gone", "tr.hl.goneTip": "workspace_hl_gone_tip",
  "tr.hl.mainKey": "workspace_hl_st_main_key", "tr.hl.foreign": "workspace_hl_st_foreign", "tr.hl.plain": "workspace_hl_st_plain",
  "cx.hl.change": "workspace_hl_change", "cx.hl.changeTitle": "workspace_hl_change_title", "cx.hl.changeNoteCloud": "workspace_hl_change_note", "cx.hl.change1": "workspace_hl_change_s1", "cx.hl.change2": "workspace_hl_change_s2", "cx.hl.change3": "workspace_hl_change_s3",
  "cx.hl.renew": "workspace_hl_renew", "cx.hl.reconnect": "workspace_hl_reconnect", "cx.hl.wait": "workspace_hl_wait", "cx.hl.reopen": "workspace_hl_reopen", "cx.replacePaperHl": "workspace_hl_replace_paper", "cx.hl.paperStays": "workspace_hl_paper_stays",
  "cx.hl.renewGo": "hlc_cta_renew", "cx.hl.updCloud": "hlc_keygen_update_ws", "cx.hl.updLocal": "hlc_keygen_update_local", "cx.hl.noKey": "hlc_keygen_unknown", "cx.hl.closed": "hlc_err_modes_closed", "cx.hl.noEmail": "workspace_cx_hl_no_email",
  "cx.hl.notMain": "hlc_refused_not_main", "cx.hl.mode": "hlc_err_mode_std", "cx.hl.mainChanged": "hlc_refused_main_changed", "cx.hl.wallet": "hlc_refused_wallet", "cx.hl.unknown": "hlc_refused_unknown", "cx.hl.noAccount": "hlc_err_no_account" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(HL_PAIRS).filter(([d, w]) => !dp[d] || !wp[w] || dp[d] !== wp[w].replace(/'/g, "’"));   // 撇號兩邊各照自己的字串檔慣例
  ok(`Hyperliquid 兩邊同一句 ${lang} 逐字一致(${Object.keys(HL_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// Hyperliquid 沒掛停損單那兩句、限價追價改市價那一行、CoinW 出場一律市價那一行(網頁在 fix/hl-open-followups):網頁還沒有就只記 NOTE,有了就必須逐字一致
const HL_STOP_PAIRS = { "tr.head.stopTipHl": "workspace_pf_no_stop_hl", "tr.head.stopTipHlMix": "workspace_pf_no_stop_hl_mix", "tr.exec.chaseHl": "workspace_pf_exec_chase_hl", "tr.exec.chaseCoinw": "workspace_pf_exec_chase_coinw" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const absent = Object.values(HL_STOP_PAIRS).filter((w) => typeof wp[w] !== "string");
  if (absent.length) console.log(`NOTE  Hyperliquid 停損單與限價追價 ${lang}:網頁還沒有 ${absent.join(", ")}(上了之後這裡會逐字比)`);
  const bad = Object.entries(HL_STOP_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || (typeof wp[w] === "string" && dp[d] !== wp[w]));
  ok(`Hyperliquid 停損單與限價追價 ${lang}:電腦版有,網頁有的那幾句逐字一致(${Object.keys(HL_STOP_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 已暫停時帳戶對不上(halt.unexplained;designer halt-unexplained-copy-review-2026-11-07 §一):頁首兩句與事件列兩句 zh / en 逐字一致,任一邊沒有就紅
const UNX_PAIRS = { "tr.haltUnexplained": "workspace_pf_halt_unx", "tr.haltUnexplainedNosym": "workspace_pf_halt_unx_nosym",
  "tr.haltUnexplainedDo": "workspace_pf_halt_unx_do", "tr.ov.evHaltUnexplained": "workspace_ov_ev_halt_unx", "tr.ov.evHaltUnexplainedNote": "workspace_ov_ev_halt_unx_note" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(UNX_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`帳戶對不上的頁首句與事件列 ${lang} 兩邊逐字一致(${Object.keys(UNX_PAIRS).length} 句)`, bad.length === 0,
    bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 0.1.58:睡了多久的三種寫法、一小時內第 3 次卡住的頁首句(copy-0158 §1.4、§2),兩邊逐字一致;任一邊沒有就紅
const HANG_PAIRS = { "tr.ov.durMin": "workspace_ov_dur_min", "tr.ov.durHour": "workspace_ov_dur_hour", "tr.ov.durHourMin": "workspace_ov_dur_hour_min",
  "tr.haltHangWatch": "workspace_pf_halt_hang_watch" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(HANG_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`卡住暫停頁首句／睡多久 ${lang} 兩邊逐字一致(${Object.keys(HANG_PAIRS).length} 句)`, bad.length === 0,
    bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 接回後讀帳是空的而自動暫停、帳戶比帳本少(designer rebind-autohalt-ux-2026-11-05 3.2／3.3):頁首專屬句、「帳戶實際 N」與它的 tooltip 逐字一致;
// 兩邊都用 /^positions read back empty/ 認這一型,而那串字要真的是機器端 manager/reconciler.py 寫的原因開頭。任一邊沒有就紅
const EMPTY_READ_PAIRS = { "tr.haltEmptyRead": "workspace_pf_halt_empty_read", "po.acctActual": "workspace_pf_acct_actual", "tr.acctActualTip": "workspace_pf_acct_actual_tip" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(EMPTY_READ_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`讀帳是空的自動暫停／帳戶實際 ${lang} 兩邊逐字一致(${Object.keys(EMPTY_READ_PAIRS).length} 句)`, bad.length === 0,
    bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
{ const rec = fs.readFileSync(path.join(__dirname, "..", "manager", "reconciler.py"), "utf8"), re = "/^positions read back empty/";
  ok("讀帳是空的那一型:機器的原因以 positions read back empty 開頭,電腦版與網頁都用同一條比對", rec.includes('reason = ("positions read back empty while') && desk.includes(re) && web.includes(re)); }
// 下單結果不明(canon notifications §3 order_unconfirmed)與兩型事件的策略段:zh / en 逐字一致,任一邊找不到也算紅
const UNCONFIRMED_PAIRS = {
  "tr.err.unconfirmedEntryWaits": "workspace_ov_ev_unconfirmed_entry_waits",
  "tr.err.closeMayFilled": "workspace_pf_close_may_filled", "tr.err.closePartFilled": "workspace_pf_close_part_filled",
  "tr.err.closeWaitShort": "workspace_pf_close_wait_short", "tr.err.closeWaitShortPart": "workspace_pf_close_wait_short_part", "tr.err.closeWaitShortHalted": "workspace_pf_close_wait_short_halted",
  "tr.err.closeWaitLong": "workspace_pf_close_wait_long", "tr.err.closeWaitLongHalted": "workspace_pf_close_wait_long_halted", "tr.err.closeWaitNone": "workspace_pf_close_wait_plain",
  "tr.err.unconfirmed": "workspace_pf_err_unconfirmed", "tr.ov.evUnconfirmed": "workspace_ov_ev_unconfirmed",
  "tr.ov.evUnconfirmedStuck": "workspace_ov_ev_unconfirmed_stuck", "tr.ov.evUnconfirmedNote": "workspace_ov_ev_unconfirmed_note",
  "tr.ov.evUnconfirmedStuckNote": "workspace_ov_ev_unconfirmed_stuck_note",
  "tr.ov.evStratOne": "workspace_ov_ev_strat_one", "tr.ov.evStratTwo": "workspace_ov_ev_strat_two", "tr.ov.evStratMany": "workspace_ov_ev_strat_many",
  "tr.ov.evStratName": "workspace_ov_ev_strat_name",
  // 停車解除後(released／filled)與追蹤不了而整台暫停([order_unconfirmed_unparked])
  "tr.ov.evUnconfirmedReleased": "workspace_ov_ev_unconfirmed_released",
  "tr.ov.evUnconfirmedReleasedFilled": "workspace_ov_ev_unconfirmed_released_filled",
  "tr.ov.evUnconfirmedReleasedNone": "workspace_ov_ev_unconfirmed_released_none",
  "tr.ov.evUnconfirmedReleasedNoneRest": "workspace_ov_ev_unconfirmed_released_none_rest", "tr.ov.evUnconfirmedReleasedNoneRestHalted": "workspace_ov_ev_unconfirmed_released_none_rest_halted",
  "tr.ov.evUnconfirmedReleasedCloseApart": "workspace_ov_ev_unconfirmed_released_close_apart",
  "tr.ov.evCloseQuotaOut": "workspace_ov_ev_close_quota_out", "tr.ov.evCloseQuotaOutNote": "workspace_ov_ev_close_quota_out_note", "tr.ov.evCloseQuotaOutNoteOff": "workspace_ov_ev_close_quota_out_note_halted",
  "tr.ov.evHaltUnconfirmedNote": "workspace_ov_ev_halt_unconfirmed_note", "tr.haltUnconfirmed": "workspace_pf_halt_unconfirmed",
  // designer v034 UX 定稿:沒有標的的退路、全部平倉沒平到那一型與它的收尾、manual 停車部位表那句
  "tr.ov.evHaltUnconfirmedNoteNosym": "workspace_ov_ev_halt_unconfirmed_note_nosym",
  "tr.ov.evUnconfirmedCloseAll": "workspace_ov_ev_unconfirmed_close_all",
  "tr.ov.evUnconfirmedCloseAllNote": "workspace_ov_ev_unconfirmed_close_all_note",
  "tr.ov.evUnconfirmedReleasedCloseAllFilled": "workspace_ov_ev_unconfirmed_released_close_all_filled",
  "tr.ov.evUnconfirmedReleasedCloseAllFilledOnly": "workspace_ov_ev_unconfirmed_released_close_all_filled_only",
  "tr.ov.evUnconfirmedReleasedCloseAllNone": "workspace_ov_ev_unconfirmed_released_close_all_none",
  "tr.ov.evUnconfirmedReleasedCloseAllOpen": "workspace_ov_ev_unconfirmed_released_close_all_none_open",
  "tr.ov.evUnconfirmedReleasedCloseAllRestOpen": "workspace_ov_ev_unconfirmed_released_close_all_none_rest_open",
  // 啟動框先算訊號、改用帳戶內的帳那句、團隊主機只有擁有者能操作(0.2.8)
  "tr.opt.catchAfter": "workspace_pf_opt_catch_after", "tr.opt.catchNoBook": "workspace_pf_opt_catch_no_book", "tr.start.heldWait": "workspace_pf_start_held_wait", "tr.start.bookChange": "workspace_pf_book_change", "tr.start.bookChangeUp": "workspace_pf_book_change_up", "team.ownerOnly": "hlc_err_owner",
  "tr.ov.evUnconfirmedInterruptedNote": "workspace_ov_ev_unconfirmed_interrupted_note",
  "tr.err.unconfirmedManual": "workspace_pf_err_unconfirmed_manual",
  "tr.err.stopsUnread": "workspace_pf_err_stops_unread",
  "tr.haltUnconfirmedNosym": "workspace_pf_halt_unconfirmed_nosym" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(UNCONFIRMED_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`下單結果不明與策略段 ${lang} 兩邊逐字一致(${Object.keys(UNCONFIRMED_PAIRS).length} 句)`, bad.length === 0,
    bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 查到結果的單(released)選哪一句:兩邊各抽自己那串判斷,每一種組合都要選到同一條(平倉成交了幾口、同標的新倉還在等是 closed_apart 加 part_filled)
{ const d = /\n\s+: (left \? "tr\.ov\.evUnconfirmedReleasedCloseAllFilled" : [\s\S]*?"tr\.ov\.evUnconfirmedReleasedNone")\)\);/.exec(desk), w = /\n\s+: (left \? I18N\.ovEvUnconfirmedReleasedCloseAllFilled\s[\s\S]*?I18N\.ovEvUnconfirmedReleasedNone)\);/.exec(web), bad = [];
  const D = d && new Function("e", "left", "off", "return " + d[1] + ";"), W = w && new Function("data", "left", "off", "I18N", "return " + w[1] + ";");
  const names = new Proxy({}, { get: (_, n) => (new RegExp("\\b" + String(n) + ": \\{\\{ _\\('(\\w+)'\\)").exec(web) || [])[1] || "沒有 " + String(n) });
  let n = 0;
  if (D && W) for (let i = 0; i < 32; i++) { const [left, off, filled, closed_apart, part_filled] = [16, 8, 4, 2, 1].map((b) => !!(i & b)), e = { filled, closed_apart, part_filled }, a = UNCONFIRMED_PAIRS[D(e, left, off)], b = W(e, left, off, names); n++;
    if (!a || a !== b) bad.push(JSON.stringify({ left, off, ...e }) + ":" + D(e, left, off) + " vs " + b); }
  ok("查到結果的單選哪一句:每一種組合兩邊同一條", n === 32 && !bad.length, bad.join(";") || "找不到那串判斷");
}
// 平倉查到沒成交、部位還在(still_open):沒有對不上帳／別家對不上／這一家對不上,事件列與部位表各跑兩邊真的函式,整句要一樣
{ const { world, T0 } = require("./_macct_world.js"), T1 = T0 / 1000 - 600, iso = (s) => new Date((T1 + s) * 1000).toISOString().replace("Z", ""), bad = []; let n = 0;
  const cutW = (name) => { const i = web.indexOf("        function " + name + "("); if (i < 0) throw new Error("網頁找不到 " + name); return web.slice(i, web.indexOf("\n        }\n", i) + 11); };
  const told = /\? \((data\.filled === true \? \(unx[\s\S]*?I18N\.ovEvUnconfirmedReleasedCloseAllNone)\)\n/.exec(web);
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const I18N = new Proxy({}, { get: (_, k) => wp[(new RegExp("\\b" + String(k) + ": \"?\\{\\{ _\\('(\\w+)'\\)").exec(web) || [])[1]] || "網頁沒有 " + String(k) });
    const W = new Function("I18N", "CJK", "let pfRaw, GONE; const HAS_ZH_COPY = CJK, pfCjk = () => CJK, pfCloseActGone = () => GONE, stampMs = (x) => Date.parse(x + 'Z'), cxSpec = (id) => ({ id }), pfAcctVenue = (x) => String(x || '').replace(/__a\\d+$/, '');"
      + ["pfUnxOf", "pfHaltPark", "pfUnxRows", "pfUnxMode", "pfUnxOwn", "pfUnxSay", "cxVenueTpl", "cxVenueFill", "pfStillOpenAsk", "pfCloseNotFilled", "pfCloseRow", "pfCloseCase", "pfCloseDef", "pfTwHm", "pfCloseBroker", "pfCloseCaseSay", "pfCloseFactSay", "pfSentJoin", "pfCloseSome", "pfCloseWaitSay"].map(cutW).join("")
      // 這一家對不上時平台不發查到的那則(api agent_overview._to_close),網頁留著的是原本沒回報那一列
      + "return (raw, gone, e, now) => { pfRaw = raw; GONE = gone; const unx = pfUnxMode(e), done = gone, data = { ...e, close_all: true, filled: false }, row = pfCloseRow(e, now, unx === 'here' ? 'here' : null);"
      + "return { line: row.text, red: row.red, ev: unx === 'here' ? pfUnxSay(e.kind, e, unx)[0] : " + (told ? told[1] : "'找不到那串判斷'") + " }; };")(I18N, lang === "zh");
    const say = (k, v) => Object.entries(v || {}).reduce((x, [a, b]) => x.split("{" + a + "}").join(b == null ? "" : b), dp[k] || "電腦版沒有 " + k);
    for (const v of ["capital", "president", "sinopac", "fubon"]) for (const x of [...new Set([null, v === "capital" ? "president" : "capital", "fubon", v])]) for (const part of [undefined, true]) for (const gone of [false, true]) { n++;
      const halt = { halted: true, source: "web", at: iso(gone ? 200 : -60), ...(x ? { unexplained: [{ park_id: "p", venue: x, symbol: "TMF", at: T1 }] } : {}) };
      const e = { ts: iso(0.4), symbol: "TMF", symbols: "TMF", exchange: v, kind: "close_unconfirmed", reason: "no_report", error: "x", still_open: true, still_open_at: (T1 + 100) * 1000, part_filled: part };
      const d = world({ report: { halt, trade_accounts: undefined, order_errors: [e] } }), cls = (y, c) => y.all().filter((z) => z.cls.has(c)); d.S.ov.ui = gone ? [{ type: "resume", ts: T1 + 150 }] : []; d.S.ov.uiAt = 1;
      d.run("(x, y) => { LANG = x; t = y; }")(lang, say); const r = d.run("trReport")(), p = d.run("trCloseRowText")(e, T0, d.run("trUnxMode")(r, e));
      const b = cls(d.run("trOvEvents")(r, false), "ev-row").map((y) => cls(y, "body")[0]).filter((y) => y.textContent.includes(v === "fubon" ? dp["fb.prod.tmf"] : "TMF") && !y.textContent.startsWith(dp["tr.ov.evHaltUnexplained"])), dim = b[0] && cls(b[0], "dim")[0];
      const got = { line: p.line, red: p.red, ev: b.length === 1 ? (dim ? dim.textContent.replace(/^— /, "") : b[0].kids[0].textContent) : b.length + " 列" }, want = W({ halt }, gone, e, T0);
      if (JSON.stringify(got) !== JSON.stringify(want)) bad.push([lang, v, x, part, gone, JSON.stringify(got), JSON.stringify(want)].join(" ")); } }
  ok(`平倉查到沒成交、部位還在:對不上的是沒有、別家、富邦、這一家,事件列與部位表兩邊逐字同(${n} 格)`, n === 120 && !bad.length, bad.slice(0, 4).join("\n")); }
// 平倉結果不明(designer sinopac-entry-wait-copy §13):約 2 分鐘內查得到、最多等 16 分鐘、下一筆不等它,成交了幾口、停著、卡住都算進去,跑兩邊真的函式,整句要一樣
{ const cutW = (name) => { const i = web.indexOf("        function " + name + "("); if (i < 0) throw new Error("網頁找不到 " + name); return web.slice(i, web.indexOf("\n        }\n", i) + 11); }, bad = []; let n = 0;
  const { world } = require("./_macct_world.js"), pick = (o, i) => Object.fromEntries(Object.entries(o).filter((_, k) => i & (1 << k)));
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const I18N = new Proxy({}, { get: (_, k) => wp[(new RegExp("\\b" + String(k) + ": \"?\\{\\{ _\\('(\\w+)'\\)").exec(web) || [])[1]] || "網頁沒有 " + String(k) });
    const W = new Function("I18N", "CJK", /^\s*const TW_FUT_VENUES = [\s\S]*?;\n/m.exec(web)[0] + "let HALT; const HAS_ZH_COPY = CJK, pfCjk = () => CJK, pfHaltedNow = () => HALT, pfAcctVenue = (x) => String(x || '').replace(/__a\\d+$/, '');"
      + ["twFutVenue", "cxVenueTpl", "cxVenueFill", "pfTwHm", "pfCloseCase", "pfCloseDef", "pfCloseBroker", "pfSentJoin", "pfCloseSome", "pfCloseWaitsSay", "pfWaitsNote", "pfCloseWaitSay", "pfCloseCaseSay"].map(cutW).join("")
      + "return (e, halt) => { HALT = halt; return e.kind === 'close_unconfirmed' ? pfCloseWaitSay(e.kind, e) || pfCloseCaseSay(e.kind, e) : pfWaitsNote(e); };")(I18N, lang === "zh");
    const d = world({ report: {} }), say = (k, v) => Object.entries(v || {}).reduce((x, [a, b]) => x.split("{" + a + "}").join(b == null ? "" : b), dp[k] || "電腦版沒有 " + k);
    d.run("(x, y) => { LANG = x; t = y; }")(lang, say);
    const D1 = d.run("(r, e) => e.kind === 'close_unconfirmed' ? trEventText(e.kind, e, 1)[0] : (e.stuck !== true && trCloseWaitsSay(r, e)) || (trEntryStreak(e) ? '連續' : null) || (e.entry_waits === true ? t('tr.err.unconfirmedEntryWaits') : null)");
    // 連續幾張那句只比選不選它(電腦版的券商名帶「期貨」,網頁沒有)
    const cut = (x) => (/次平倉沒有確認收單|closes in a row/.test(x) ? "連續平倉" + (/還會再送|keep sending/.test(x) ? "" : "停著") : x);
    const go = (e, halt) => { n++; const w = cut(W(e, halt)), got = cut(D1({ halt: { halted: halt } }, e)), want = /連續 3 次沒有確認收單|3 orders in a row/.test(w) ? "連續" : w; if (got !== want) bad.push([lang, JSON.stringify(e), halt, "電腦版「" + got + "」 網頁「" + want + "」"].join(" ")); };
    for (const x of ["capital", "president", "sinopac", "fubon", "okx"]) for (const halt of [false, true]) {
      if (x !== "okx") for (let i = 0; i < 16; i++) go({ kind: "close_unconfirmed", reason: "no_report", exchange: x, symbol: "TMF", ts: "2027-01-14T01:00:00", ...pick({ close_waits_short: true, part_filled: true, unsure: true, still_open: true }, i) }, halt);
      for (let i = 0; i < 64; i++) { const e = { kind: "order_unconfirmed", exchange: x, symbol: "TMF", ...pick({ close_waits: true, close_waits_short: true, part_filled: true, reduce_only: true, entry_waits: true, streak: 3 }, i) }; go(e, halt); if (e.streak) { go({ ...e, streak: 2 }, halt); go({ ...e, silent: true }, halt); } if (!e.close_waits) go({ ...e, stuck: true }, halt); } } }
  ok(`平倉結果不明的句子:每一種組合兩邊真的函式同一句(${n} 格)`, n > 1500 && !bad.length, bad.slice(0, 4).join("\n")); }
// 交易歷史的成交狀態(runtime fill_state;designer order-history-fill-state-2026-10-28 §2):電腦版 trPaintHist 與網頁 buildOrderLogSection
const FILL_PAIRS = { "tr.fillUnconfirmed": "workspace_pf_fill_unconfirmed", "tr.fillUnconfirmedTip": "workspace_pf_fill_unconfirmed_tip",
  "tr.fillNone": "workspace_pf_fill_none", "tr.pxUnreported": "workspace_pf_px_unreported" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(FILL_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`交易歷史成交狀態 ${lang} 兩邊逐字一致(${Object.keys(FILL_PAIRS).length} 句)`, bad.length === 0,
    bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 手機對話(mchat-phone-surfaces-2026-10-31 §5):手機送的那句下面的「來自手機」,電腦版 addHistoryYou 與網頁工作頁同一句
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok(`「來自手機」${lang} 兩邊逐字一致(chat.fromPhone ↔ workspace_cs_from_phone)`, typeof dp["chat.fromPhone"] === "string" && dp["chat.fromPhone"] === wp.workspace_cs_from_phone,
    "chat.fromPhone「" + dp["chat.fromPhone"] + "」 vs workspace_cs_from_phone「" + wp.workspace_cs_from_phone + "」");
}
// 側欄提示格(spec sidebar-prompt-slot-2026-11-03 §2、§5):手機入口同一句;pop 的兩步(spec phone-pair-popover-2026-11-17 §6)也同一句。
// 頂端價值句不對:web 主詞是雲端主機。workspace_slot_phone_hint 留給 /app 的 h1,不再對
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  for (const [d, w] of [["ph.slot", "workspace_slot_phone"], ["ph.stepGet", "workspace_slot_ph_step_get"], ["ph.stepChat", "workspace_slot_ph_step_chat"]])
    ok(`提示格 ${lang} 兩邊逐字一致(${d} ↔ ${w})`, typeof dp[d] === "string" && dp[d] === wp[w], d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」");
}
// 手機對話的方案閘(spec phone-chat-plan-gate-2026-12-21 §4.7):電腦版 設定 › 連接 與網頁 設定 › 已配對的手機 同一句
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok(`手機對話沒方案那一句 ${lang} 兩邊逐字一致(ph.plan ↔ dt_ph_plan_need)`, typeof dp["ph.plan"] === "string" && dp["ph.plan"] === wp.dt_ph_plan_need, "ph.plan「" + dp["ph.plan"] + "」 vs dt_ph_plan_need「" + wp.dt_ph_plan_need + "」");
}
/* 側欄底列(電腦版 0.1.54／0.1.57;web 跟上:設計 web-catchup-b-2026-12-04,Wei 12-05 裁):兩邊同一列,換回兩邊比對。
   web 的差異(沒有沒登入那一態、第一格紅點只給報告失敗、更新是雲端主機更新、登出不跳框)是單主機／硬限制,不比 */
{ const dSlot = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "promptslot.js"), "utf8"), COOL = /SLOT_PH|COOL_DAYS|MAX_CLOSES|SEEN_DAYS/;
  ok("側欄底列:兩邊都沒有提示格的冷卻／關閉常數(手機收成圖示鈕,拿掉 ×、冷卻與不畫表)", !COOL.test(dSlot) && !COOL.test(web), [COOL.test(dSlot), COOL.test(web)]);
  const SIDE_PAIRS = { "am.acct": "workspace_side_acct", "set.cat.plan": "workspace_side_plan", "pv.usage": "workspace_side_usage", "am.docs": "workspace_side_docs",
    "acct.out": "workspace_side_out", "side.cv.trial": "workspace_side_cv_trial", "wd.note.trial": "workspace_side_cv_trial_tip", "side.cv.plan": "workspace_side_cv_plan",
    "side.cv.planTip": "workspace_side_cv_plan_tip", "side.stopped": "workspace_side_stopped", "side.trial": "workspace_side_trial_left",
    "ns.ex": "workspace_ns_ex", "ns.ex.1.name": "workspace_ns_ex_1_name", "ns.ex.1.logic": "workspace_ns_ex_1_logic", "ns.ex.2.name": "workspace_ns_ex_2_name",
    "ns.ex.2.logic": "workspace_ns_ex_2_logic", "ns.ex.3.name": "workspace_ns_ex_3_name", "ns.ex.3.logic": "workspace_ns_ex_3_logic" };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(SIDE_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
    ok(`側欄底列與新增策略框範例列 ${lang} 兩邊逐字一致(${Object.keys(SIDE_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  } }
/* 報告入口搬進左下選單、自動下單沒連帳戶且清單空時先出〔新增策略〕(spec first-strategy-sidebar §11;onb-new-cloud-spec):兩邊比對 */
{ const dHtml = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8"), dPo = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "portfolio.js"), "utf8");
  ok("報告入口:兩邊側欄都沒有報告列、左下第一格開選單(電腦版 #side-menu、web #side_menu,role=menu)",
    !/id="rpt-nav/.test(dHtml) && /id="side-menu" role="menu"/.test(dHtml) && !/id="rp_nav"/.test(web) && /id="side_menu" role="menu"/.test(web));
  ok("自動下單清單空的卡:兩邊都有 onb-new(電腦版 poFog、web pfBuildFog)", /kind === "onb-new"/.test(dPo) && /kind === "onb-new"/.test(web));
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    ok(`清單空的卡那句 ${lang} 兩邊逐字一致(tr.fogOnbNew ↔ workspace_pf_fog_onb_new)`, typeof dp["tr.fogOnbNew"] === "string" && dp["tr.fogOnbNew"] === wp.workspace_pf_fog_onb_new, dp["tr.fogOnbNew"] + " vs " + wp.workspace_pf_fog_onb_new);
  }
  const dW = (/const TR_ONB_WAIT_MS = (\d+);/.exec(desk) || [])[1], wW = (/const PF_ONB_WAIT_MS = (\d+);/.exec(web) || [])[1];
  ok("清單空的卡等清單的上限兩邊同一個值(TR_ONB_WAIT_MS ↔ PF_ONB_WAIT_MS)", !!dW && dW === wW, dW + " vs " + wW);
  // 電腦版雲端視角也要出(Wei 12-04 裁;onb-new-cloud-spec「電腦版要改的只有 trOnbPick 的 TR.env !== "local"」)
  ok("清單空的卡:電腦版 trOnbPick 不再限本機視角(雲端視角同 web)", !/state !== "noaccount" \|\| TR\.env !== "local"/.test(desk)); }
// 對話分頁(0.1.37;技術方案 §1.4、§4):對著雲端主機、名額滿了的排隊行與〔取消排隊〕,電腦版 chattabs.js tabsQueued 與網頁 csShowQueued 同一句;
// 歷史清單的狀態字(回覆中／排隊中／做完，還沒看)與分組(今天／昨天／更早)也跟網頁 workspace_cs_* 同一組
// 兩邊各自拿同一份 fixture 測畫出來的列(「策略外」:check_shell_own_positions.js、web check_pf_own_book.js)。
// web 的 tests/fixtures/ 每一份這邊都要有、逐字相同:只併了網頁那半就紅。只有網頁用的測資不放那個資料夾
{ const dir = path.join("tests", "fixtures"), wd = path.join(webDir, dir), list = fs.existsSync(wd) ? fs.readdirSync(wd).filter((f) => /\.json$/.test(f)) : [];
  const body = (f) => { try { return fs.readFileSync(f, "utf8"); } catch (_) { return null; } };
  for (const f of new Set(["outside_lots_view.json", ...list])) { const w = body(path.join(wd, f)), d = body(path.join(__dirname, "..", dir, f));
    ok("共用的 fixture 兩個 repo 逐字相同(" + f + ")", !!w && w === d, (w ? "" : "網頁沒有這份 ") + (d ? "" : "電腦版沒有這份")); } }
// 聊天結果卡第二行(一句話:分隔字、報告句、卡專用類型與落點字,設計師 0.1.48 標點複查):兩邊逐字一致。en 的分隔字電腦版是「,」、空格由 CSS 間距補,web 寫進字串,所以分隔字與策略卡的括號只比去掉空白後的字
{ const RES_PAIRS = { "res.sep": "workspace_res_sep", "res.sepList": "workspace_res_sep_list", "res.bh": "workspace_res_bh", "res.report": "workspace_res_report",
    "res.type.research": "workspace_res_type_research", "res.type.morning": "workspace_res_type_morning", "res.type.performance": "workspace_res_type_performance",
    "res.pos.peak": "workspace_res_pos_peak", "res.pos.inside": "workspace_res_pos_inside", "res.pos.outside": "workspace_res_pos_outside",
    "res.pos.outscan": "workspace_res_pos_outscan", "res.pos.atPlateau": "workspace_res_pos_atplateau",
    "res.kind.new": "workspace_res_kind_new", "res.kind.newV": "workspace_res_kind_new_v", "res.kind.bt": "workspace_res_kind_bt", "res.kind.btUpd": "workspace_res_kind_bt_upd", "res.kind.scan": "workspace_res_kind_scan",
    "res.kind.code": "workspace_res_kind_code", "res.noBt": "workspace_res_no_bt", "res.notRerun": "workspace_res_not_rerun", "res.later": "workspace_res_later" };
  const SEP = new Set(["res.sep", "res.sepList", "res.bh"]);
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(RES_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || (SEP.has(d) ? dp[d].trim() !== wp[w].trim() : dp[d] !== wp[w]));
    ok(`聊天結果卡第二行的字 ${lang} 兩邊逐字一致(${Object.keys(RES_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  } }
const TAB_PAIRS = { "tabs.queue": "workspace_cs_queue_line", "tabs.queueCancel": "workspace_cs_cancel_queued", "tabs.queueCancelTitle": "workspace_cs_cancel_queued_title", "tabs.st.queued": "workspace_cs_queued",
  "tabs.st.unseen": "workspace_cs_unread", "tabs.group.today": "workspace_cs_today", "tabs.group.yesterday": "workspace_cs_yesterday", "tabs.group.earlier": "workspace_cs_earlier",
  "tabs.search": "workspace_cs_search_ph" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(TAB_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`對話分頁的排隊行與狀態字 ${lang} 兩邊逐字一致(${Object.keys(TAB_PAIRS).length} 句)`, bad.length === 0,
    bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
{ const ctS = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "chattabs.js"), "utf8"), appS = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
  ok("排隊行同 web csShowQueued:一行 tabs.queue、行內不放鈕;取消靠送出鍵(排隊時 aria-label tabs.queueCancel、title tabs.queueCancelTitle,同 web sendBtnSync)",
    /q\.textContent = t\("tabs\.queue"\);/.test(ctS) && !/tabs\.queueCancel/.test(ctS.slice(ctS.indexOf("function tabsQueued("), ctS.indexOf("function tabsTrackParallel(")))
    && /b\.dataset\.i18nAria = queued \? "tabs\.queueCancel" : stop \? "ws\.stop" : "ws\.send";/.test(appS) && /if \(queued\) b\.title = t\("tabs\.queueCancelTitle"\); else b\.removeAttribute\("title"\);/.test(appS)); }
// 交易歷史口數單的合約月份與口數(0.1.45):電腦版 trOrderContract／trOrderLotsQty 與網頁 pfOrderContract／pfOrderLotsQty 跑同一組測資
// CoinW 停損那幾則是哪一句、是不是 P1:每一種組合兩邊真的跑一遍
{ const cut = (src, pad, n) => { const i = src.indexOf(pad + "function " + n + "("); return i < 0 ? "" : src.slice(i, src.indexOf("\n" + pad + "}", i) + pad.length + 2); }, P = "        ", venue = (v) => v.replace(/__a\d+$/, ""), V = { price: "1", stop_qty: "2", qty: "3" };
  let D = null, W = null, err = "", n = 0; const off = [], seen = new Set();
  try { D = new Function("trAcctVenue", (/^const TR_PROTECT_REASONS = .*$/m.exec(desk) || [""])[0] + "\n" + cut(desk, "", "trProtectCase") + "\n" + cut(desk, "", "trProtectP1") + "\nreturn (d) => [trProtectCase(d), trProtectP1(d)];")(venue);
    W = new Function("pfAcctVenue", (/^ +const PF_STOP_REASONS = .*$/m.exec(web) || [""])[0] + "\n" + cut(web, P, "pfStopCase") + "\n" + cut(web, P, "pfStopP1") + "\nreturn (d) => [pfStopCase(d), pfStopP1(d)];")(venue); } catch (e) { err = e.message; }
  if (D && W) for (const reason of [undefined, "failed", "left_to_user", "stop_stuck", "stop_short", "stops_alike", "took_yours", "missing", "partial", "no_stop_by_user", "price_put_back", ...["larger_by_user", "larger_paused", "larger_many", "no_take_profit", "closed_by_blave"].filter((r) => web.includes(r)), "oops"]) for (const change of [undefined, "up", "down", "closed", "price", "stuck", "fired", "cancelled", "resized"]) for (const why of [undefined, "price", "unread", ...["unread_many"].filter((r) => web.includes(r)), "tp_short"])
    for (const f of [{}, { maybe_yours: true }, { unsure: true }, { maybe_yours: true, unsure: true }, { gave_up: true }]) for (const gap of [{}, { count: 2 }, { price: "" }, { stop_qty: null }, { stop_qty: "3" }, { stop_qty: "3", count: 3 }]) for (const v of ["coinw__a2", "stockcoin"]) { const d = { ...V, reason, change, why, ...f, ...gap, venue: v }, a = JSON.stringify(D(d)), b = JSON.stringify(W(d)); n++; seen.add(JSON.parse(a)[0]); if (a !== b) off.push(JSON.stringify(d) + a + b); }
  ok("CoinW 停損那幾則:哪一句、是不是 P1,兩邊相同(" + n + " 種組合)", n > 10000 && !off.length && ["maybe_gone", "maybe_unread", "user_off", "user_resized", "put_back"].every((k) => seen.has(k)), err + off.slice(0, 3).join(" | ")); }
// 永豐查滿、平倉 0 點前不會再送(close_quota_out):部位表那一列什麼時候在、取代哪一筆,兩邊真的跑一遍
{ const cutQ = (src, pad, names) => names.map((n) => { const i = src.indexOf(pad + "function " + n + "("), one = src.indexOf("\n", i); if (i < 0) return ""; return /\}\s*$/.test(src.slice(i, one)) ? src.slice(i, one) : src.slice(i, src.indexOf("\n" + pad + "}", i) + pad.length + 2); }).join("\n");
  const MID = Date.UTC(2027, 0, 14, 16), Q = (o) => ({ kind: "close_quota_out", exchange: "sinopac", symbol: "TMF", lots: 2, park_id: "p", ts: new Date(MID - 3600e3).toISOString().replace("Z", ""), ...o }), U = (o) => ({ kind: "order_unconfirmed", exchange: "sinopac", symbol: "TMF", park_id: "p", ...o });
  let D = null, W = null, err = ""; const got = [];
  try { D = new Function("Date", (/^const trTaipeiDay = .*$/m.exec(desk) || [""])[0] + "\n" + cutQ(desk, "", ["trMs", "trQuotaRow", "trSamePark", "trQuotaOut"]) + "\nreturn (e, errs, now) => [trQuotaOut(e, errs, now), errs.map((x) => trSamePark(e, x))];")(Date);
    W = new Function("Date", "stampMs", cutQ(web, "        ", ["pfQuotaRow", "pfSamePark", "pfQuotaOut"]) + "\nreturn (e, errs) => [pfQuotaOut(e, errs), errs.map((x) => pfSamePark(e, x))];"); } catch (e) { err = e.message; }
  if (D && W) for (const e of [Q(), Q({ released: true }), Q({ account: "sinopac__a2" }), Q({ park_id: undefined }), Q({ ts: "x" })]) for (const u of [{}, { released: true }, { still_open: true }, { released: true, park_id: "q" }, { released: true, account: "sinopac" }, { still_open: true, account: "sinopac__a2" }]) for (const now of [MID - 1, MID, MID + 86400e3])
    got.push([D(e, [e, U(u)], now), W({ now: () => now }, (ts) => Date.parse(ts + "Z") || 0)(e, [e, U(u)])].map((x) => JSON.stringify(x)));
  ok("永豐查滿那一列:在不在、認不認成同一筆,兩邊相同(" + got.length + " 格)", got.length === 90 && got.every(([a, b]) => a === b) && got.some(([a]) => /^\[true/.test(a)), err + JSON.stringify(got.filter(([a, b]) => a !== b).slice(0, 3))); }
{ const cutD = (n) => { const i = desk.indexOf("function " + n + "("); let d = 0, k = desk.indexOf("{", desk.indexOf(")", i)); for (; i >= 0 && k < desk.length; k++) { if (desk[k] === "{") d++; else if (desk[k] === "}" && --d === 0) break; } return i < 0 ? "" : desk.slice(i, k + 1); };
  const cutW = (n) => { const i = web.indexOf("        function " + n + "("); return i < 0 ? "" : web.slice(i, web.indexOf("\n        }\n", i) + 10); };
  const D = new Function(cutD("trOrderContract") + cutD("trOrderLotsQty") + "\nreturn [trOrderContract, trOrderLotsQty];")();
  const W = cutW("pfOrderContract") && cutW("pfOrderLotsQty") ? new Function(cutW("pfOrderContract") + cutW("pfOrderLotsQty") + "\nreturn [pfOrderContract, pfOrderLotsQty];")() : null;
  const V = [{ symbol: "TMF", signed_diff: -6, legs: [{ sent_symbol: "TMF202612", sent_qty: 1 }] },
    { symbol: "TMF", signed_diff: 3, legs: [{ resolved_symbol: "TMF202611", sent_symbol: "TMF202612", sent_qty: 2, executed_qty: 2 }] },
    { symbol: "TXF", signed_diff: 4, legs: [{ sent_qty: 2, executed_qty: 1 }, { sent_qty: 3 }] },
    { symbol: "MXF", signed_diff: -5, legs: [{ executed_qty: 2 }, { sent_qty: 3 }] },
    { symbol: "TMF", signed_diff: 2, legs: [] }, { symbol: "TMF", legs: null }, { signed_diff: 1, legs: [{ sent_qty: 0, executed_qty: 1 }] }];
  const out = (f) => f ? JSON.stringify(V.map((o) => [f[0](o), f[1](o)])) : null;
  ok("交易歷史口數單:合約月份與口數兩邊同一份(" + V.length + " 組)", !!W && out(D) === out(W), out(D) + " vs " + out(W)); }
// 事件型別集合(cross-surface-parity 規則三:列舉,不只靠上面手寫的配對表):電腦版 trEventText ∪ trOvEvents 認得的型別,
// 跟網頁 ovEventRow 認得的同一組。order_error / order_unconfirmed 在電腦版從 order_errors[] 那列畫(trOvEvents 讀 e.kind),
// 不走 `type ===`;只在電腦版的三個是這台電腦自己的指令回音與舊型別(halt_close／resume_wait 是本機指令、downtime_paused 已被
// machine_restart_stopped 取代,網頁從沒畫過)。新型別只出現在一邊就紅。
{ const seg = (src, a, b) => { const i = src.indexOf(a); return i < 0 ? "" : src.slice(i, src.indexOf(b, i + 1)); };
  const types = (src) => new Set([...src.matchAll(/type === "([a-z_]+)"/g)].map((m) => m[1]));
  const dSet = new Set([...types(seg(desk, "function trEventText(", "\nfunction ")), ...types(seg(desk, "function trOvEvents(", "\nfunction "))]);
  const rows = seg(desk, "function trOvEvents(", "\nfunction ");
  if (/r\.order_errors/.test(rows)) dSet.add("order_error");
  if (/e\.kind === "order_unconfirmed"/.test(rows)) dSet.add("order_unconfirmed");
  if (/e\.released === true/.test(rows)) dSet.add("order_unconfirmed_released");
  if (/e\.kind === "broker_session_closed"/.test(rows)) dSet.add("broker_session_closed");   // 統一回休市:電腦版從 order_errors 列畫,api 分流成 broker_session_closed(P3)
  if (/trCloseDeferred\(e[,)]/.test(rows)) dSet.add("close_all_deferred");   // 全部平倉延到開盤／取消延後:api 分流成 close_all_deferred(P3)   // 同一列 released 時畫成灰字;網頁畫平台的 P3 事件
  // 台指期那幾種 kind(TR_TW_NOTICE)也從 order_errors[] 那列畫;api 分流成自己事件型別的(agent_overview._error_events)網頁才會畫
  const API_EVENT_KINDS = ["clock_skew_hold", "tw_entry_hold", "tw_clock_unchecked"], twm = /const TR_TW_NOTICE = \{([^}]*)\}/.exec(desk);
  for (const m of (twm ? twm[1] : "").matchAll(/([a-z_]+):/g)) if (API_EVENT_KINDS.includes(m[1]) && /TR_TW_NOTICE\[e\.kind\]/.test(rows)) dSet.add(m[1]);
  // 帳戶少了、出場後還有剩那三型:電腦版查表(TR_SHORT_HEAD)
  if (/e\.kind in TR_SHORT_HEAD/.test(rows)) for (const m of (/const TR_SHORT_HEAD = \{([^}]*)\}/.exec(desk) || ["", ""])[1].matchAll(/([a-z_]+): "/g)) dSet.add(m[1]);
  const wSet = types(seg(web, "function ovEventRow(", "\n        function "));
  // 帳本與設定那十種:兩邊都查表,不寫 `type ===`。級別、部位表的句子與紅不紅、事件列怎麼拆,逐種比
  { let D = null, W = null, err = ""; const K = ["order_records_unread", "settings_unread", "settings_unread_all", "signal_gate_unread", "hand_close_broken", "close_book_unclear", "position_left_open", "close_seen_filled", "hand_close_unread", "book_unplaced"];
    const wf = (n) => seg(web, "        function " + n + "(", "\n        }\n") + "\n        }\n", df = (n) => { const i = desk.indexOf("function " + n + "("), nl = desk.indexOf("\n", i), one = desk.slice(i, nl); return /\}\s*$/.test(one) ? one : desk.slice(i, desk.indexOf("\n}", i) + 2); };
    try { D = new Function((/^const TR_ACCT_SCOPED_RE = .*$/m.exec(desk) || [""])[0] + "\n" + (/^const TR_BOOK_KIND = .*$/m.exec(desk) || [""])[0] + "\n" + (/^const TR_BOOK_SELF = .*$/m.exec(desk) || [""])[0] + "\n" + (/^const trSpotCoin = .*$/m.exec(desk) || [""])[0] + "\n" + ["trAcctVenue", "trBookKind", "trBookLevel", "trBookRow"].map(df).join("\n") + "\nreturn { keys: Object.keys(TR_BOOK_KIND), of: (e, live) => { const r = trBookRow(e, live); return [trBookLevel(e.kind, e), r.line, r.red, r.head, r.note || '', r.code === null]; } };")();
      W = new Function("I18N", "stampMs", (/^        const PF_ACCT_SCOPED_RE = .*$/m.exec(web) || [""])[0] + "\n" + ["pfAcctVenue", "pfCloseAllBody", "pfBookKind", "pfBookSelf", ...(web.includes("function pfSpotCoin(") ? ["pfSpotCoin"] : []), "pfBookLevel", "pfBookSay", "pfBookSplit", "pfQuotaRow"].map(wf).join("\n") + "const pfOrderErrLine = (function () { const pfCloseDeferred = function () { return null; };\n" + wf("pfOrderErrLine").replace(/^\s*function pfOrderErrLine/, "return function") + "})();\nreturn { has: (k) => !!pfBookKind(k), of: (e, live) => { const s = pfBookSplit(pfBookSay(e.error)), l = pfOrderErrLine(e, live); return [pfBookLevel(e.kind, e), l.text, /err/.test(l.cls), s.head, s.note, pfBookSelf(e.kind)]; } };")({}, (ts) => Date.parse(ts + "Z") || 0);
    } catch (e) { err = e.message; }
    const SAY = ["讀不到下單紀錄，什麼單都先不送。要平倉，到券商 app 再平。", "close-all: This symbol wasn't closed. In your app, close 2330.TW.", "一句而已。", "no stop", "部分標的先不送：讀不到。再平。", "Some exits on hold: can't tell. If not, at 13:45 close."], off = [];
    if (D && W) for (const kind of K) for (const exchange of ["binance", "okx__a2", "paper", "paper__a2"]) for (const live of [false, true]) for (const error of SAY) for (const symbols of kind === "hand_close_unread" ? [["TMF"], "TMF", [], "", undefined] : [undefined]) { const e = { kind, exchange, symbol: "BTCUSDT", error, symbols }, a = JSON.stringify(D.of(e, live)), b = JSON.stringify(W.of(e, live)); if (a !== b) off.push(kind + " " + exchange + " " + live + ":" + a + " vs " + b); }
    ok("帳本與設定那十種(order_errors 的 kind):級別、部位表那句與紅不紅、事件列的標題與說明兩邊一致", !!D && !!W && JSON.stringify(D.keys) === JSON.stringify(K) && K.every(W.has) && !off.length, err + off.slice(0, 4).join(" | "));
    if (/trBookRow\(e\)/.test(rows)) K.forEach((k) => dSet.add(k)); if (/pfBookKind\(type\)/.test(seg(web, "function ovEventRow(", "\n        function "))) K.forEach((k) => wSet.add(k)); }
  const DESK_ONLY = new Set(["halt_close", "resume_wait", "downtime_paused", "accounts_runtime_missing"]);   // accounts_runtime_missing:電腦版 F 第二刀先畫,網頁 ovEventRow 由主 session 另案補(補上後這一項拿掉)
  const onlyD = [...dSet].filter((x) => !wSet.has(x) && !DESK_ONLY.has(x)), onlyW = [...wSet].filter((x) => !dSet.has(x));
  ok(`事件型別集合兩邊一致(電腦版 ${dSet.size}、網頁 ${wSet.size})`, wSet.size > 20 && !onlyD.length && !onlyW.length,
    "只在電腦版:" + onlyD.join(",") + " 只在網頁:" + onlyW.join(",")); }
// Type C 的買進持有基準(0050／BTC／SPY,{sym} 由各表面代入):統計列標籤／圖例、三句 tooltip、圖的 aria——zh / en 兩邊逐字同一份
const poRaw = (file) => { const o = {}; if (fs.existsSync(file)) for (const m of fs.readFileSync(file, "utf8").matchAll(/^msgid "([^"]+)"\nmsgstr "((?:[^"\\]|\\.)*)"$/gm)) o[m[1]] = m[2]; return o; };
const BH_KEYS = { workspace_bt_benchmark_bh: "bt.benchmarkBh", workspace_bt_benchmark_bh_tip_adj: "bt.tip.benchmarkBhAdj",
  workspace_bt_benchmark_bh_tip_raw: "bt.tip.benchmarkBhRaw", workspace_bt_benchmark_bh_na: "bt.tip.benchmarkBhNa",
  workspace_bt_chart_aria_bh: "bt.chartAriaBh" };
for (const lang of ["zh", "en"]) {
  const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
  const off = Object.keys(BH_KEYS).filter((k) => !w[k] || w[k] !== d[BH_KEYS[k]]);
  ok("買進持有基準五個字串兩邊同一份(" + lang + ")", off.length === 0, off.map((k) => k + ": " + w[k] + " vs " + d[BH_KEYS[k]]).join(";"));
}
// 回覆通知(spec agent-reply-notifications-0130):摘錄測資、四條標記 regex 與長度上限、前綴／空摘錄五句、回合中轉出鈕的原因句
//   電腦版:tests/check_shell_reply_snippet.js 的 CASES、renderer/app.js、shell/i18n/*.po
//   網頁:tests/reply_cue_vectors.json 的 snippet_desktop、app/static/js/agent/reply_cue.js、messages.po
{ const vecPath = path.join(webDir, "tests", "reply_cue_vectors.json"), rcPath = path.join(webDir, "app", "static", "js", "agent", "reply_cue.js");
  const snipSrc = fs.readFileSync(path.join(__dirname, "check_shell_reply_snippet.js"), "utf8");
  const zDef = (snipSrc.match(/^const Z = .*;$/m) || [""])[0], casesDef = (snipSrc.match(/^const CASES = \[[\s\S]*?^\];$/m) || [""])[0];
  const cases = zDef && casesDef ? new Function(zDef + "\n" + casesDef + "\nreturn CASES;")() : [];
  const vec = fs.existsSync(vecPath) ? JSON.parse(fs.readFileSync(vecPath, "utf8")).snippet_desktop || [] : [];
  const norm = (a) => JSON.stringify(a.map((c) => Array.isArray(c) ? [c[0], c[1] == null ? null : c[1], c[2]] : [c.name, c.in == null ? null : c.in, c.expect]));
  ok("回覆摘錄測資:電腦版 CASES 與網頁 snippet_desktop 逐項相同", cases.length > 20 && norm(cases) === norm(vec), cases.length + " vs " + vec.length);
  const rc = fs.existsSync(rcPath) ? fs.readFileSync(rcPath, "utf8") : "";
  // 電腦版 CARD_TAG 多包一層捕獲組(卡片名另有用途),網頁沒有:比對前拆掉後面不接量詞的捕獲組——比的是「吃掉哪些字」
  const re = (src, kw, name) => { const m = src.match(new RegExp("^\\s*" + kw + " " + name + " = (/.*/[a-z]*);\\s*(?://.*)?$", "m")); return m ? m[1].replace(/(^|[^\\])\(([^()?][^()]*)\)(?![*+?{])/g, "$1$2") : null; };
  const tags = ["CARD_TAG", "SUG_BLOCK", "SUG_OPEN_TAIL", "AWAIT_TAG", "FORM_TAG"], off = tags.filter((n) => !re(appSrc, "const", n) || re(appSrc, "const", n) !== re(rc, "var", n));
  ok("回覆摘錄的五條標記 regex 兩邊同一份(FORM_TAG 是 0.1.41 澄清表單)", off.length === 0, off.map((n) => n + ": " + re(appSrc, "const", n) + " vs " + re(rc, "var", n)).join(";"));
  // 轉給手機前拿掉記號的那份(shell/relay.js;主行程讀不到 renderer 的常數):跟電腦版 app.js 逐字同(spec login-upgrade-buttons-0150 §1.8)
  const relaySrc = fs.readFileSync(path.join(__dirname, "..", "shell", "relay.js"), "utf8"), tagOf = (src) => (src.match(/^const CARD_TAG = (\/.*\/[a-z]*);/m) || [])[1];
  ok("CARD_TAG:shell/relay.js 與 renderer/app.js 逐字同一份", !!tagOf(appSrc) && tagOf(appSrc) === tagOf(relaySrc), tagOf(appSrc) + " vs " + tagOf(relaySrc));
  // 回覆音 04 Rise(canon › Sound):兩音表、主增益、2 秒窗,兩邊逐值一致。網頁 var、電腦版 const,各自 eval 成值再比
  const num = (src, kw, n) => { const m = src.match(new RegExp("^\\s*" + kw + " " + n + " = ([\\s\\S]*?);", "m")); try { return m ? JSON.stringify(new Function("return " + m[1])()) : null; } catch (_) { return null; } };
  const rise = ["RISE", "RISE_GAIN", "SOUND_GAP_MS"].filter((n) => num(appSrc, "const", n) === null || num(appSrc, "const", n) !== num(rc, "var", n));
  ok("回覆音 RISE／RISE_GAIN／SOUND_GAP_MS 兩邊同一份", rise.length === 0 && JSON.parse(num(appSrc, "const", "RISE") || "[]").length === 2, rise.map((n) => n + ": " + num(appSrc, "const", n) + " vs " + num(rc, "var", n)).join(";"));
  const dMax = (appSrc.match(/^const RS_MAX = (\d+);$/m) || [])[1], wMax = (rc.match(/^\s*var MAX = (\d+);$/m) || [])[1];
  ok("回覆摘錄長度上限兩邊同一份", !!dMax && dMax === wMax, dMax + " vs " + wMax);
  const RC_KEYS = { workspace_rn_pre_await: "rc.await", workspace_rn_pre_fail: "rc.fail", workspace_rn_empty_done: "rc.doneEmpty",
    workspace_rn_empty_await: "rc.awaitEmpty", workspace_rn_empty_fail: "rc.failEmpty" };
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const bad = Object.keys(RC_KEYS).filter((k) => !w[k] || w[k] !== d[RC_KEYS[k]]);
    ok("通知前綴／空摘錄五句兩邊同一份(" + lang + ")", bad.length === 0, bad.map((k) => k + ": " + w[k] + " vs " + d[RC_KEYS[k]]).join(";"));
  } }
// 優化分頁精簡(spec portfolio-optimize-lite §2、§4):〔跑優化〕、部位大小框、「是別的方法算的」、接「換一個方法」連結的那幾句兩邊都拿掉
{ const GONE = { "mg.optRun": "workspace_mg_opt_run", "mg.optRunning": "workspace_mg_opt_running", "mg.optTip": "workspace_mg_opt_tip", "mg.secAmounts": "workspace_mg_sec_amounts", "mg.fogOpt": "workspace_mg_fog_opt",
    "sz.pv.amt": "workspace_sz_pv_amt", "mg.needSize": "workspace_mg_need_size", "mg.propOtherAlloc": "workspace_mg_prop_other_alloc", "mg.why.noVol": "workspace_mg_why_no_vol",
    "mg.why.shortMdd": "workspace_mg_why_short_mdd", "mg.why.method": "workspace_mg_why_method", "mg.why.changeMethod": "workspace_mg_why_change_method", "mg.why.changeTarget": "workspace_mg_why_change_target" };
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const left = Object.keys(GONE).filter((k) => k in d || GONE[k] in w);
    ok("優化分頁拿掉的字兩邊都不在(" + lang + "," + Object.keys(GONE).length + " 對)", left.length === 0, left.map((k) => k + "／" + GONE[k]).join(";"));
  } }
// 手動重算權重先等更新績效(spec mg-opt-refresh-first-2026-12-05 §3):等待那一行的「重算權重：」兩邊加回來、逐字一致
for (const lang of ["zh", "en"]) {
  const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
  ok("手動重算等待那一行的開頭兩邊同一份(" + lang + ")", !!w.workspace_mg_wait_opt && w.workspace_mg_wait_opt === d["mg.waitPrefixOpt"], w.workspace_mg_wait_opt + " vs " + d["mg.waitPrefixOpt"]);
}
// 串接失敗講怎麼改的句子(OKX 帳戶模式):兩邊逐字一致。Bitget 統一帳戶已開放,web 拿掉了「還不支援」那幾句,不再比
{ const CX_KEYS = { workspace_pf_err_okx_mode: "cx.err.okxMode" };
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const bad = Object.keys(CX_KEYS).filter((k) => !w[k] || w[k] !== d[CX_KEYS[k]]);
    ok("串接失敗講怎麼改的句子兩邊同一份(" + lang + ")", bad.length === 0, bad.map((k) => k + ": " + w[k] + " vs " + d[CX_KEYS[k]]).join(";"));
  } }
// 建議下一步的設定開關 label／tooltip、托盤讀屏句與 × 可及名稱:zh / en 兩邊逐字一致(設計稽核 v031 M1;spec suggest-tray §2.4)
{ const SUG_KEYS = { workspace_sug_pref: "set.sug", workspace_sug_pref_tip: "set.sug.tip", workspace_sug_live: "ws.sugSay", workspace_sug_dismiss: "ws.sugDismiss" };
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const bad = Object.keys(SUG_KEYS).filter((k) => !w[k] || w[k] !== d[SUG_KEYS[k]]);
    ok("建議下一步設定開關與托盤的字兩邊同一份(" + lang + ")", bad.length === 0, bad.map((k) => k + ": " + w[k] + " vs " + d[SUG_KEYS[k]]).join(";"));
  } }
// 建議下一步 v2(spec suggest-next-step-v2 §0;托盤版 suggest-tray-2026-10-26 拿掉鍵帽與 ws_sug_tab):取句長度上限、減少門檻、導航句首、兩個 localStorage 鍵,兩邊同名同值。
// 比原文(去空白、單引號當雙引號),同網頁 tests/check_suggest_v2.js §9;任一邊找不到就紅
{ const SUG_CONSTS = ["SUG_MAX_CHARS", "SUG_MISS_LIMIT", "SUG_NAV_PREFIXES", "SUG_KEY_ON", "SUG_KEY_MISS"];
  const sugSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "suggest.js"), "utf8");
  const val = (src, n) => { const m = src.match(new RegExp("^\\s*const " + n + " = (.+?);\\s*(//.*)?$", "m")); return m ? m[1].replace(/'/g, '"').replace(/\s+/g, "") : null; };
  const bad = SUG_CONSTS.filter((n) => val(sugSrc, n) === null || val(sugSrc, n) !== val(web, n));
  ok("建議下一步五個常數兩邊同一份(" + SUG_CONSTS.join(", ") + ")", bad.length === 0, bad.map((n) => n + ": " + val(sugSrc, n) + " vs " + val(web, n)).join(";")); }
// 聊天裡的設定表單(spec clarify-form-v2-2026-12-16 C3、C5;舊的 agent-clarify-form-2026-10-31 §2.4、§6):題數、選項數、字數、自打上限六個常數兩邊同名同值(比原文,同上),
// 電腦版的 form.* 字串 zh / en 跟網頁逐字一致(網頁 msgid = "workspace_" + 電腦版 key 把 . 換成 _,同 workspace_sug_live 那組的慣例)。
// 電腦版的 runtime 隨包,只畫 agent 出題(id ask);網頁要等機隊全換完才拿掉台指期型錄(spec C7 版本搭配),所以 FORM_IDS、模板句上限與 form.txf_backtest.*、form.ph 只在網頁、不比
{ const FORM_CONSTS = ["FORM_MAX_QUESTIONS", "FORM_MAX_OPTIONS", "FORM_MIN_OPTIONS", "FORM_Q_CHARS", "FORM_OPT_CHARS", "FORM_OWN_MAX"];
  const fp = path.join(__dirname, "..", "shell", "renderer", "form.js"), formSrc = fs.existsSync(fp) ? fs.readFileSync(fp, "utf8") : "";
  const val = (src, n) => { const m = src.match(new RegExp("^\\s*const " + n + " = (.+?);\\s*(//.*)?$", "m")); return m ? m[1].replace(/'/g, '"').replace(/\s+/g, "") : null; };
  const bad = FORM_CONSTS.filter((n) => val(formSrc, n) === null || val(formSrc, n) !== val(web, n));
  ok("設定表單六個常數兩邊同一份(" + FORM_CONSTS.join(", ") + ")", bad.length === 0, bad.map((n) => n + ": " + val(formSrc, n) + " vs " + val(web, n)).join(";"));
  { const did = (/^const FORM_ID = "([a-z_]+)";$/m.exec(formSrc) || [])[1], wids = (() => { try { return JSON.parse(val(web, "FORM_IDS")); } catch (_) { return null; } })();
    ok("網頁 FORM_IDS 收得下電腦版畫的那一種(" + did + ";網頁另留 txf_backtest 給舊 runtime)", !!did && Array.isArray(wids) && wids.includes(did), did + " vs " + JSON.stringify(wids)); }
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const keys = Object.keys(d).filter((k) => k.startsWith("form.")), wk = (k) => "workspace_" + k.replace(/\./g, "_");
    const off = keys.filter((k) => w[wk(k)] !== d[k]);
    ok("設定表單 form.* 字串兩邊逐字一致(" + lang + "," + keys.length + " 句)", keys.length === 8 && off.length === 0, off.map((k) => k + "「" + d[k] + "」 vs " + wk(k) + "「" + w[wk(k)] + "」").join(";"));
  } }
// 回測年化報酬(QA 0158 P2-2;稽核 0.1.59 B-5):daily_dates[0] 起算、365.25,兩邊真的跑同一組案例
{ const rb = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "report-backtest.js"), "utf8"), grab = (re) => (re.exec(rb) || [""])[0];
  const cutW = (n) => { const i = web.indexOf("        function " + n + "("); return i < 0 ? "" : web.slice(i, web.indexOf("\n        }\n", i) + 10); };
  let D = null, W = null, err = "";
  try { D = new Function("const isNum = (v) => typeof v === \"number\" && isFinite(v);\n" + grab(/function parseDay\(s\) \{[\s\S]*?\n  \}/) + grab(/function annualReturn\(stats\) \{[\s\S]*?\n  \}/) + "\nreturn annualReturn;")(); } catch (e) { err += " 電腦版:" + e.message; }
  try { W = new Function(cutW("parseISODateOnly") + cutW("annualReturn") + "\nreturn annualReturn;")(); } catch (e) { err += " 網頁:" + e.message; }
  const CASES = [{ "Total Return [%]": 50, start: "2020-01-01", end: "2023-10-14", daily_dates: ["2020-10-14", "2020-10-15"] }, { "Total Return [%]": 10, start: "2020-01-01", end: "2021-01-01" },
    { "Total Return [%]": 10, daily_dates: ["x", "y", "z"] }, { "Total Return [%]": -35.5, start: "2019-05-05", end: "2024-02-29", daily_dates: ["2019-05-07"] },
    { "Total Return [%]": 3, start: "2024-01-02", end: "2024-01-01", daily_dates: ["2024-01-03", "2024-01-04"] }, { "Total Return [%]": -100, start: "2020-01-01", end: "2021-01-01" }, { "Total Return [%]": 5 }];
  const same = (a, b) => a === b || (a !== null && b !== null && Math.abs(a - b) < 1e-9);
  const off = D && W ? CASES.filter((c) => !same(D(c), W(c))) : CASES;
  ok("回測年化報酬兩邊同公式(daily_dates[0] 起算、365.25;" + CASES.length + " 案)", !!D && !!W && Math.abs(D(CASES[0]) - (Math.pow(1.5, 365.25 / 1095) - 1) * 100) < 1e-9 && off.length === 0, err + off.map((c) => JSON.stringify(c) + " 電腦版=" + (D && D(c)) + " 網頁=" + (W && W(c))).join(";")); }
// 聊天欄答案鈕(spec chat-answer-buttons-2026-11-16 §10.8):ANS_MAX_ITEMS／ANS_MAX_CHARS、擋字元的 ANS_BAD_CHAR(稽核 0.1.59 S-2)與剝標記的兩條 regex(ANS_BLOCK／ANS_OPEN_TAIL)
// 兩邊同名同值(比原文,同上);runtime 那份的上限與 regex 也要是同一組。ans.* 字串 zh / en 逐字一致(網頁 msgid 慣例同 form.*)
{ const ANS_CONSTS = ["ANS_MAX_ITEMS", "ANS_MAX_CHARS", "ANS_BAD_CHAR"], ANS_RES = ["ANS_BLOCK", "ANS_OPEN_TAIL"];
  const ap = path.join(__dirname, "..", "shell", "renderer", "answers.js"), ansSrc = fs.existsSync(ap) ? fs.readFileSync(ap, "utf8") : "";
  const appSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
  const val = (src, n) => { const m = src.match(new RegExp("^\\s*const " + n + " = (.+?);\\s*(//.*)?$", "m")); return m ? m[1].replace(/'/g, '"').replace(/\s+/g, "") : null; };
  const bad = ANS_CONSTS.filter((n) => val(ansSrc, n) === null || val(ansSrc, n) !== val(web, n)).concat(ANS_RES.filter((n) => val(appSrc, n) === null || val(appSrc, n) !== val(web, n)));
  ok("答案鈕兩個常數與兩條 regex 兩邊同一份(" + ANS_CONSTS.concat(ANS_RES).join(", ") + ")", bad.length === 0, bad.map((n) => n + ": " + (val(ansSrc, n) || val(appSrc, n)) + " vs " + val(web, n)).join(";"));
  const rt = fs.readFileSync(path.join(__dirname, "..", "runtime", "agent_turn.py"), "utf8");
  const py = (n) => { const m = rt.match(new RegExp("^" + n + " = (.+)$", "m")); return m ? m[1].trim() : null; };
  const pyRe = (n) => { const m = rt.match(new RegExp("^" + n + ' = re\\.compile\\(r"(.+?)"(, re\\.S)?\\)$', "m")); return m ? m[1] : null; };
  const jsRe = (n) => { const m = appSrc.match(new RegExp("^const " + n + " = /(.+)/g?;", "m")); return m ? m[1].replace(/\\\//g, "/").replace(/\[\\s\\S\]/g, ".") : null; };
  ok("答案鈕上限 runtime 與電腦版同值", py("ANS_MAX_ITEMS") === val(ansSrc, "ANS_MAX_ITEMS") && py("ANS_MAX_CHARS") === val(ansSrc, "ANS_MAX_CHARS"),
    py("ANS_MAX_ITEMS") + "/" + py("ANS_MAX_CHARS") + " vs " + val(ansSrc, "ANS_MAX_ITEMS") + "/" + val(ansSrc, "ANS_MAX_CHARS"));
  // JS 的 [\s\S] 對 Python re.S 的 .;Python 那條多兩組擷取括號(取選項、取 default 用),r"" 裡的 \" 是字面的 "
  const pyBlock = (pyRe("_ANSWERS_BLOCK_RE") || "").replace("(.*?)", ".*?").replace('\\"(\\d)\\"', '"\\d"');
  // runtime 用 unicodedata 類別;電腦版是 /[\p{..}\p{..}]/u:兩邊的類別清單要一樣
  const pyCats = (py("ANS_BAD_CATS") || "").match(/"(\w+)"/g), jsCats = (val(ansSrc, "ANS_BAD_CHAR") || "").match(/\\p\{(\w+)\}/g);
  ok("答案鈕擋的字元類別 runtime 與電腦版同一組", !!pyCats && !!jsCats && JSON.stringify(pyCats.map((c) => c.slice(1, -1))) === JSON.stringify(jsCats.map((c) => c.slice(3, -1))) && /^\/\[(\\p\{\w+\})+\]\/u$/.test(val(ansSrc, "ANS_BAD_CHAR")),
    py("ANS_BAD_CATS") + " vs " + val(ansSrc, "ANS_BAD_CHAR"));
  ok("答案鈕剝標記 regex runtime 與電腦版同一組", !!pyBlock && pyBlock === jsRe("ANS_BLOCK"), pyBlock + " vs " + jsRe("ANS_BLOCK"));
  ok("答案鈕未閉合尾段 regex runtime 與電腦版同一組", pyRe("_ANSWERS_OPEN_TAIL_RE") === jsRe("ANS_OPEN_TAIL"), pyRe("_ANSWERS_OPEN_TAIL_RE") + " vs " + jsRe("ANS_OPEN_TAIL"));
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const ANS_KEYS = ["ans.def", "ans.defMark", "ans.group", "ans.say"];
    const keys = Object.keys(d).filter((k) => k.startsWith("ans.")).sort(), wk = (k) => "workspace_" + k.replace(/\./g, "_");
    const off = keys.filter((k) => w[wk(k)] !== d[k]);
    ok("答案鈕 ans.* 字串兩邊逐字一致(" + lang + "," + keys.length + " 句)", JSON.stringify(keys) === JSON.stringify(ANS_KEYS) && off.length === 0,
      "電腦版 ans.* 鍵 " + JSON.stringify(keys) + " 應為 " + JSON.stringify(ANS_KEYS) + ";" + off.map((k) => k + "「" + d[k] + "」 vs " + wk(k) + "「" + w[wk(k)] + "」").join(";"));
  } }
// 設定 modal 方案 B(spec settings-modal-b-2026-10-24 §4.2):web 的「一般／Agent／連結」三類是電腦版的子集合——分類名與這三類裡的字 zh / en 逐字一致,
// web #set_cats 的分類順序是電腦版 #set-cats 順序的子序列(相對順序相同)。
// 「雲端顯示幣別」不比:電腦版拿掉、web 這輪留著(Wei 12-11 裁 12;cross-surface-parity.md「金額的幣別」那一列登記)
{ const SETTINGS_PAIRS = { "set.cat.display": "workspace_set_cat_display", "set.cat.rules": "workspace_set_cat_rules", "set.cat.connect": "workspace_set_cat_connect",
    "set.theme": "workspace_set_theme", "set.lang": "workspace_set_lang", "set.rn": "workspace_rn_notify", "set.rs": "workspace_rn_sound",
    "rlang.label": "workspace_reply_lang", "rules.head": "workspace_rules_head", "rules.add": "workspace_rules_add",
    "rules.emptyLead": "workspace_rules_empty_lead" };
  for (const lang of ["zh", "en"]) {
    const d = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), w = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(SETTINGS_PAIRS).filter(([dk, wk]) => !d[dk] || d[dk] !== w[wk]);
    ok("設定 modal 分類名與一般／Agent／連結裡的字兩邊逐字一致(" + lang + "," + Object.keys(SETTINGS_PAIRS).length + " 組)", bad.length === 0, bad.map(([dk, wk]) => dk + "「" + d[dk] + "」 vs " + wk + "「" + w[wk] + "」").join(";"));
    ok("規則空狀態的「在對話裡說…」兩邊都刪了(rules.emptyHow / workspace_rules_empty_how," + lang + ")", !("rules.emptyHow" in d) && !("workspace_rules_empty_how" in w));
  }
  const html = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8");
  const catsOf = (src, id) => { const a = src.indexOf('id="' + id + '"'), b = src.indexOf("</nav>", a); return a < 0 || b < 0 ? [] : [...src.slice(a, b).matchAll(/<button[^>]*\bdata-set-cat="([a-z]+)"/g)].map((m) => m[1]); };
  const dc = catsOf(html, "set-cats"), wc = catsOf(web, "set_cats");
  let i = 0; for (const c of dc) if (c === wc[i]) i++;
  ok("web 設定分類(" + wc.join(",") + ")是電腦版(" + dc.join(",") + ")的子序列(0.2.0 起電腦版八類,團隊那一顆開關關著時 hidden)", dc.length === 8 && wc.length > 0 && i === wc.length); }
// 成交測試分頁(spec lag-test-tab-2026-10-26 §4、§6):挑數字的純邏輯(門檻常數 XT_TH、k 與成本檔位、判讀選句、y 軸範圍、歸零位置)兩邊逐字同一份——
// 切兩邊「成交測試純邏輯(」那一行到「成交測試純邏輯 end」之間,去掉行首縮排比;分頁名、判讀模板、交易太少句、成本段標題列等全部 xt 字串 zh / en 逐字一致
// (web 的 %% 是 Jinja 轉義,畫面上是 %,比之前還原);分頁位置兩邊都是 樣本外驗證 → 成交測試 → 程式碼
{ const xtSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "report-xt.js"), "utf8");
  const pure = (src) => { const a = src.search(/^[ \t]*\/\/ ---- 成交測試純邏輯\(/m), b = src.search(/^[ \t]*\/\/ ---- 成交測試純邏輯 end ----/m);
    if (a < 0 || b < a) return null; const body = src.slice(src.indexOf("\n", a) + 1, b); return body.split("\n").map((l) => l.trim()).filter(Boolean).join("\n"); };
  const dp = pure(xtSrc), wpu = pure(web);
  ok("成交測試純邏輯兩邊逐字同一份(門檻、檔位、選句、y 軸、歸零位置)", !!dp && dp.length > 2000 && dp === wpu, dp && wpu ? "第一個不同的行:" + (dp.split("\n").find((l, i) => l !== wpu.split("\n")[i]) || "(長度不同)") : "找不到標記行");
  const XT_PAIRS = { "rp.tab.xt": "workspace_tab_xt", "xt.verdict": "workspace_xt_verdict", "xt.lagFlat": "workspace_xt_lag_flat", "xt.lagOne": "workspace_xt_lag_one",
    "xt.lagOneFive": "workspace_xt_lag_one_five", "xt.lagMixed": "workspace_xt_lag_mixed", "xt.lagLow": "workspace_xt_lag_low", "xt.up": "workspace_xt_up", "xt.down": "workspace_xt_down",
    "xt.costDown": "workspace_xt_cost_down", "xt.costTo": "workspace_xt_cost_to", "xt.few": "workspace_xt_few", "xt.lagH": "workspace_xt_lag_h", "xt.lagSub": "workspace_xt_lag_sub",
    "xt.unit.m": "workspace_xt_unit_min", "xt.unit.h": "workspace_xt_unit_hour", "xt.unit.d": "workspace_xt_unit_day", "xt.unit.td": "workspace_xt_unit_tday", "xt.unit.w": "workspace_xt_unit_week",
    "xt.lagLbl": "workspace_xt_lag_lbl", "xt.colLag": "workspace_xt_col_lag", "xt.cur": "workspace_xt_cur", "xt.m.sharpe": "workspace_xt_m_sharpe", "xt.m.ann": "workspace_xt_m_ann",
    "xt.m.mdd": "workspace_xt_m_mdd", "xt.closeAte": "workspace_xt_close_ate", "xt.closeGain": "workspace_xt_close_gain", "xt.lagHow": "workspace_xt_lag_how", "xt.costH": "workspace_xt_cost_h",
    "xt.costSub": "workspace_xt_cost_sub", "xt.costLbl": "workspace_xt_cost_lbl", "xt.colCost": "workspace_xt_col_cost", "xt.free": "workspace_xt_free", "xt.freeAx": "workspace_xt_free_ax",
    "xt.perSide": "workspace_xt_per_side", "xt.beK": "workspace_xt_be_k", "xt.beLine": "workspace_xt_be_line", "xt.beOut": "workspace_xt_be_out", "xt.clip": "workspace_xt_clip",
    "xt.costHow": "workspace_xt_cost_how", "xt.fogOld": "workspace_xt_fog_old", "xt.behind": "workspace_xt_behind", "xt.updFail": "workspace_xt_upd_fail",
    // 按了才算(spec §3.6,10-27):鈕、過時句、BUSY 那行;還原後重跑中那句是掃描／驗證／成交測試共用的
    "xt.btnRun": "workspace_xt_btn_run", "xt.btnRerun": "workspace_xt_btn_rerun", "xt.btnBusy": "workspace_xt_btn_busy", "xt.btnTip": "workspace_xt_btn_tip",
    "xt.verdictStale": "workspace_xt_verdict_stale", "xt.busyRefresh": "workspace_xt_busy_refresh",
    "ver.frozenRerun": "workspace_ver_frozen_rerun",
    // 轉出鈕跟成交測試分頁在同一列、同一次為 1280 放得下改字(desktop-tabs-1280 §5),一起比
    "xp.btn": "workspace_xp_btn" };
  for (const lang of ["zh", "en"]) {
    const d = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), w = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(XT_PAIRS).filter(([dk, wk]) => typeof d[dk] !== "string" || typeof w[wk] !== "string" || d[dk] !== w[wk].replace(/%%/g, "%"));
    ok("成交測試的字兩邊逐字一致(" + lang + "," + Object.keys(XT_PAIRS).length + " 句)", bad.length === 0, bad.map(([dk, wk]) => dk + "「" + d[dk] + "」 vs " + wk + "「" + w[wk] + "」").join(";"));
  }
  const html = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8");
  const order = (src, re) => [...src.matchAll(re)].map((m) => m[1]).filter((k) => k === "wf" || k === "xt" || k === "code").join(",");
  // 畫面狀態(§3.5 兩層):xtPageOf(整頁)／xtCellOf(鈕那一格)在上面的純邏輯段裡逐字比過;這裡另把兩邊各自切出來的那段跑同一組情境,結果要一樣
  const stateFns = (src) => { try { const p = pure(src); return p ? new Function(p + "\nreturn { page: xtPageOf, cell: xtCellOf };")() : null; } catch (e) { return null; } };
  const dS = stateFns(xtSrc), wS = stateFns(web);
  const X0 = { lag: { "0": [1.2, 10, -10] } };
  const CASES = [["page", { verActive: true, x: X0 }, 1], ["page", { restoring: true }, 2], ["page", { x: null }, 4], ["page", { x: X0, sharpe: 1.2 }, 6], ["page", { x: X0, sharpe: 1.21 }, 7],
    ["page", { cfg: false, perf: "running", mine: "run", x: X0, sharpe: 1.2 }, 6],
    ["cell", { cfg: false, perf: "running" }, 3], ["cell", { cfg: null }, 3], ["cell", { cfg: true, perf: "running", mine: "run" }, 5], ["cell", { cfg: true, perf: "running", mine: "busy" }, 5],
    ["cell", { cfg: true, perf: "failed", mine: "fail" }, 8], ["cell", { cfg: true, perf: "failed", mine: "busy" }, 0], ["cell", { cfg: true, perf: "failed", mine: null }, 0],
    ["cell", { cfg: true }, 0]];
  const badS = CASES.filter(([k, i, want]) => !dS || !wS || dS[k](i) !== want || wS[k](i) !== want).map(([k, i, want]) => k + JSON.stringify(i) + "→" + want + " 電腦版 " + (dS && dS[k](i)) + " web " + (wS && wS[k](i)));
  ok("成交測試畫面狀態兩邊同一組情境同一個答案(" + CASES.length + " 組)", badS.length === 0, badS.join(";"));
  ok("成交測試分頁位置兩邊同一處(樣本外驗證 → 成交測試 → 程式碼)", order(html, /class="rp-tab"[^>]*data-tab="(\w+)"/g) === "wf,xt,code" && order(web, /class="main-tab"[\s\S]*?data-tab="(\w+)"/g) === "wf,xt,code"); }
// 歡迎頁入門步驟與①策略卡(wcReco 挑三張):電腦版本機、雲端視角與網頁工作頁都拿掉(spec first-run-one-answer-2026-12-16 §3);
// 首頁籤前的〔加到策略組合〕兩邊同一個埋點名 wf_po_add。哪一邊留一份挑法或步驟清單就紅
{ const lib = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "library.js"), "utf8"), wel = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "welcome.js"), "utf8");
  ok("歡迎頁策略卡與入門步驟:兩邊都沒有(電腦版 wcReco／wcCard／wcSince、網頁 wcReco／wcCard／#wel_zero)",
    !/function wcReco\(/.test(lib) && !/function wcCard\(|function wcSince\(/.test(wel) && !/function wcReco\(|function wcCard\(|id="wel_zero"|id="onb_steps"/.test(web));
  ok("首頁〔加到策略組合〕兩邊同一個埋點名(電腦版 trackFeature、網頁 gaEvent 不帶參數)", /trackFeature\("wf_po_add"\)/.test(wel) && /gaEvent\("wf_po_add"\);/.test(web)); }
// 策略庫排序(spec library-sort-rows-2026-11-06 §7.3;電腦版與 web 同一批出):key 集合與順序列舉兩邊(電腦版 LIB_SORTS、網頁公開頁 #mp_sort_panel
// 與工作頁的 data-sort),排序結果拿 11-06 那 17 支各跑一次(公開頁 valueSort、工作頁 listSort),字樣逐字比。任一邊少一項或答案不同一律紅,不留「還沒做」的出口。
// 推薦順序:Wei 11-07 定三邊同一份「已驗證 → 官方 → 樣本長 → 新」(設計稽核 library-sort-review 第二節第 1 題),電腦版本來就是——公開頁 recoSort 與工作頁都要等於電腦版,不留 NOTE。
// 沉底組標籤(同稿第 3 題):電腦版 lib.sinkHead 與工作頁 workspace_lib_sink_head 逐字一致
{ const lib = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "library.js"), "utf8");
  const dfn = (n) => { const a = lib.indexOf("\nfunction " + n + "(") + 1; if (a < 1) return null; let i = lib.indexOf("{", a), d = 0; for (; i < lib.length; i++) { if (lib[i] === "{") d++; else if (lib[i] === "}" && --d === 0) break; } return lib.slice(a, i + 1) + "\n"; };
  const dconst = (n) => { const m = new RegExp("^const " + n + " = [^\\n]*;$", "m").exec(lib); return m ? m[0] + "\n" : null; };
  const parts = ["LIB_DAY", "LIB_MARKETS", "LIB_CATEGORY_MARKET", "LIB_SORTS", "LIB_SINK_SORTS", "LIB_FLOOR_YEARS"].map(dconst)
    .concat(["libMarket", "libSampleYears", "libCreated", "libCompare", "libRecoCmp", "libUnderYear", "libSinks", "libNum", "libMddOf", "libSortVal", "libVisible"].map(dfn));
  const D = parts.includes(null) ? null : new Function(parts.join("") + "return { LIB_SORTS, libVisible };")();
  const mp = fs.readFileSync(path.join(webDir, "app", "main", "templates", "agent", "marketplace.html"), "utf8");
  const keysIn = (src, a) => { const i = src.indexOf(a); return i < 0 ? null : [...src.slice(i, src.indexOf("</div>", i)).matchAll(/data-sort="(\w+)"/g)].map((m) => m[1]); };
  const mpKeys = keysIn(mp, 'id="mp_sort_panel"'), wsKeys = web.includes("data-sort=") ? [...web.matchAll(/data-sort="(\w+)"/g)].map((m) => m[1]) : null;
  const want = D ? JSON.stringify([...D.LIB_SORTS]) : null;
  ok("排序:電腦版切得出 LIB_SORTS 與 libVisible 那一串", !!D);
  ok("排序 key 與順序:網頁公開頁 #mp_sort_panel = 電腦版 LIB_SORTS", !!mpKeys && JSON.stringify(mpKeys) === want, JSON.stringify(mpKeys) + " vs " + want);
  ok("排序 key 與順序:網頁工作頁的 data-sort = 電腦版 LIB_SORTS", !!wsKeys && JSON.stringify(wsKeys) === want, JSON.stringify(wsKeys) + " vs " + want);
  const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "library_sort_2026-11-06.json"), "utf8")).strategies;
  let BL = null; try { globalThis.window = globalThis; const rp = path.join(webDir, "app", "static", "js", "library_rules.js"); delete require.cache[require.resolve(rp)]; require(rp); BL = globalThis.BlaveLibrary; } catch (_) { BL = null; }
  ok("排序:網頁 library_rules.js 載得起來", !!BL && typeof BL.valueSort === "function" && typeof BL.recoSort === "function");
  if (D && BL) {
    const ids = (l) => l.map((s) => s.id).join();
    // 工作頁的推薦:清單走 library_rules(listSort 還在就用它,web 併進 recoCompare 後刪掉 listSort 就退回 recoSort)。字面只確認工作頁真的呼叫 library_rules 排清單(否則下面比的結果跟工作頁無關),順序本身比跑出來的結果
    const wsSort = typeof BL.listSort === "function" ? BL.listSort : (l, by) => (by === "reco" ? BL.recoSort(l) : BL.valueSort(l, by));
    const wsReco = /LIB\.(listSort|recoSort|valueSort)\(base\b/.test(web);
    // 17 支分不出「官方」那個主鍵(#86 官方未驗證本來就排在 #117 社群未驗證前面):補兩支,官方未驗證樣本短、社群未驗證樣本長
    const pair = [{ id: 901, is_official: false, verified: false, created_at: "2026-01-01 00:00:00", report: { equity_from: "2015-01-01", equity_to: "2026-01-01" } },
      { id: 902, is_official: true, verified: false, created_at: "2026-01-01 00:00:00", report: { equity_from: "2025-01-01", equity_to: "2026-01-01" } }];
    const dOrder = ids(D.libVisible(fx, "all")) + "|" + ids(D.libVisible(pair, "all"));
    const wsOrder = wsReco ? ids(wsSort(fx, "reco")) + "|" + ids(wsSort(pair, "reco")) : null, mpOrder = ids(BL.recoSort(fx)) + "|" + ids(BL.recoSort(pair));
    ok("推薦順序:電腦版 = 網頁工作頁(已驗證 → 官方 → 樣本長;17 支加官方主鍵那兩支)", wsReco && dOrder === wsOrder, dOrder + " vs " + wsOrder + (wsReco ? "" : "(工作頁沒有用 library_rules 排清單)"));
    ok("推薦順序:電腦版 = 網頁公開頁 recoSort(同上兩組;公開頁、合集、首頁畫廊與 valueSort 決勝共用它)", dOrder === mpOrder, dOrder + " vs " + mpOrder);
    for (const by of D.LIB_SORTS.filter((k) => k !== "reco")) {
      const d = ids(D.libVisible(fx, "all", by)), w = ids(BL.valueSort(fx, by)), l = ids(wsSort(fx, by));
      ok("排序 " + by + ":電腦版 libVisible = 網頁公開頁 valueSort = 工作頁 listSort(17 支)", w === d && l === d, d + " vs valueSort " + w + " / listSort " + l);
    }
  }
  // 選單字樣逐字同公開頁(§6):Sharpe 在網頁是寫死字面;任一邊缺 key 就紅
  const SORT_PAIRS = { "lib.sort.aria": "bc_mp_sort_label", "lib.sort.reco": "bc_mp_sort_reco", "lib.sort.sample": "bc_mp_sort_sample", "lib.sort.mdd": "bc_mp_sort_mdd", "lib.sort.annual": "bc_mp_report_annual", "lib.sort.newest": "bc_mp_sort_newest", "lib.sort.installs": "bc_mp_sort_installs" };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(SORT_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
    ok(`排序選單字樣 ${lang} 兩邊逐字一致(${Object.keys(SORT_PAIRS).length} 句;Sharpe 兩邊都是字面)`, bad.length === 0 && dp["lib.sort.sharpe"] === "Sharpe" && /data-sort="sharpe">Sharpe</.test(mp),
      bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
    ok(`沉底組標籤 ${lang}:電腦版 lib.sinkHead = 網頁 workspace_lib_sink_head`, typeof dp["lib.sinkHead"] === "string" && dp["lib.sinkHead"] === wp["workspace_lib_sink_head"], "電腦版「" + dp["lib.sinkHead"] + "」 vs 網頁「" + wp["workspace_lib_sink_head"] + "」");
  } }
// 策略庫詳情跟基準比(spec library-benchmark-2026-10-27 B;電腦版 library.js libBench* + main.js libBenchSanitize、網頁 workspace.html libBench / libCmpTable):
// 圖例「權益」、as_of 那句、表頭的「回測」「{n} 年」、總報酬／年化報酬／最大回撤逐字比(歡迎卡同 key)(tip_adj / tip_raw 已在上面 BH_KEYS);欄名「策略」是這次新增——網頁沒有那個 msgid 就紅(不 SKIP),有了就逐字比。
// 判斷:同一組 /report 形狀(api _benchmark_payload 會給的),兩邊要嘛都畫基準、要嘛都不畫,畫的話代號同一個(BTCUSDT 寫 BTC)
{ const PAIRS = { workspace_bt_legend_equity: "bt.equity", workspace_bt_benchmark_bh_as_of: "bt.tip.benchmarkBhAsOf", bc_mp_report_total: "lib.cmp.total", workspace_lib_kv_bt: "lib.kv.bt", bc_mp_years: "lib.sampleYrs", bc_mp_report_annual: "lib.kv.ann", bc_mp_sort_mdd_short: "lib.kv.mdd" }, NEW = { workspace_lib_cmp_strategy: "lib.cmp.strategy" };
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const off = Object.keys(PAIRS).filter((k) => !w[k] || w[k] !== d[PAIRS[k]]);
    ok("策略庫基準:圖例「權益」、as_of 那句、表頭「回測 · N 年」、總報酬／年化報酬／最大回撤兩邊同一份(" + lang + ")", off.length === 0, off.map((k) => k + ": " + w[k] + " vs " + d[PAIRS[k]]).join(";"));
    for (const k of Object.keys(NEW)) {
      if (!d[NEW[k]]) ok("策略庫基準:電腦版有 " + NEW[k] + "(" + lang + ")", false);
      else if (!(k in w)) ok("策略庫基準欄名 " + k + " 兩邊同一份(" + lang + ";網頁 messages.po 沒有這個 msgid:改名或誤刪就紅,不 SKIP)", false);
      else ok("策略庫基準:欄名 " + k + " = " + NEW[k] + "(" + lang + ")", w[k] === d[NEW[k]], w[k] + " vs " + d[NEW[k]]);
    }
  }
  const wa = web.indexOf("        function libBench("), wb = wa < 0 ? -1 : web.indexOf("\n        }\n", wa);
  if (wa < 0) ok("策略庫基準畫不畫兩邊同一個判斷(網頁沒有 libBench:改名或誤刪就紅,不 SKIP)", false);
  else {
    const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), libSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "library.js"), "utf8");
    const cut = (src, n) => { const a = src.indexOf("\nfunction " + n + "(") + 1; if (a < 1) return null; let i = src.indexOf("{", a), dd = 0; for (; i < src.length; i++) { if (src[i] === "{") dd++; else if (src[i] === "}" && --dd === 0) break; } return src.slice(a, i + 1) + "\n"; };
    const cst = (src, n) => { const m = new RegExp("^const " + n + " = [^\\n]*;$", "m").exec(src); return m ? m[0] + "\n" : null; };
    const dParts = [cst(mainSrc, "LIB_EQUITY_MAX"), cst(mainSrc, "libFin"), cst(mainSrc, "LIB_DAY_RE"), cst(mainSrc, "libDay"), cst(mainSrc, "libCurveOk"), cst(mainSrc, "LIB_BENCH_SYM_RE"), cut(mainSrc, "libBenchSanitize"), cut(libSrc, "libBenchSym")];
    let dF = null, wF = null, err = "";
    // LIB_EQUITY_MAX 跟別的常數同一行宣告:整行拿進來
    if (dParts[0] === null) { const m = /^const LIB_TITLE_MAX = [^\n]*LIB_EQUITY_MAX = [^\n]*;$/m.exec(mainSrc); dParts[0] = m ? m[0] + "\n" : null; }
    try { dF = new Function(dParts.join("") + "return (rep) => { const b = libBenchSanitize(rep.benchmark, libCurveOk(rep.equity, LIB_EQUITY_MAX)); return b ? libBenchSym(b) : null; };")(); } catch (e) { err += " 電腦版:" + e.message; }
    try { wF = new Function("env", "with (env) {" + web.slice(wa, wb + 10) + "return (rep) => { env.libReports.set(1, rep); const b = libBench(1); return b ? b.sym : null; }; }")({ libReports: new Map() }); } catch (e) { err += " 網頁:" + e.message; }
    const EQ = Array.from({ length: 400 }, (_, i) => 1 + i / 400), B = (o) => Object.assign({ symbol: "0050", adjusted: true, total_return: 794, annual_return: 20.6, max_drawdown: -34, sharpe: 1.05, equity: EQ.map((v) => v * 0.9 + 0.1), as_of: null }, o);
    const CASES = [["台股 0050", { equity: EQ, benchmark: B({}) }], ["加密 BTCUSDT → BTC", { equity: EQ, benchmark: B({ symbol: "BTCUSDT", adjusted: false }) }], ["美股 SPY、as_of", { equity: EQ, benchmark: B({ symbol: "SPY", as_of: "2026-10-20" }) }],
      ["沒有基準", { equity: EQ, benchmark: null }], ["舊 api 沒有這欄", { equity: EQ }], ["曲線不同長", { equity: EQ, benchmark: B({ equity: EQ.slice(1) }) }], ["沒有總報酬", { equity: EQ, benchmark: B({ total_return: null }) }],
      ["Sharpe／年化缺(lib 還沒補)", { equity: EQ, benchmark: B({ sharpe: null, annual_return: null }) }], ["策略曲線沒有", { equity: null, benchmark: B({}) }]];
    const call = (f, rep) => { try { return f(JSON.parse(JSON.stringify(rep))); } catch (e) { return "例外 " + e.message; } };
    const bad = dF && wF ? CASES.filter(([, rep]) => call(dF, rep) !== call(wF, rep)).map(([n, rep]) => n + ":電腦版 " + call(dF, rep) + " / 網頁 " + call(wF, rep)) : ["切不出函式" + err];
    ok("策略庫基準畫不畫、代號寫什麼兩邊同一個答案(" + CASES.length + " 組)", !dParts.includes(null) && bad.length === 0, bad.join(";"));
  } }
// 策略庫「上架以來」(library-oos SPEC-v3 §4.4、§5;參照面 web 策略庫詳情):提示兩句、「上架以來」標籤與其餘幾句 zh / en 逐字同網頁 bc_mp_since_*;
// 判斷(畫不畫、天數、報酬、回撤、分界、今天上架、曲線停在上架日之前)電腦版 libSince 與網頁 library_rules.since 跑同一組案例要同一個答案。網頁沒有 msgid / since 就紅(不 SKIP)
{ const SINCE_PAIRS = { "lib.since.title": "bc_mp_since_title", "lib.since.tip": "bc_mp_since_tip", "lib.since.days": "bc_mp_since_days", "lib.since.line": "bc_mp_since_line",
    "lib.since.today": "bc_mp_since_today", "lib.since.return": "bc_mp_since_return", "lib.since.zone": "bc_mp_since_zone" };
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const missD = Object.keys(SINCE_PAIRS).filter((k) => !d[k]);
    ok("上架以來:電腦版字串齊(" + lang + ")", missD.length === 0, missD.join(","));
    for (const [dk, wk] of Object.entries(SINCE_PAIRS)) {
      if (!(wk in w)) ok("上架以來 " + dk + " ↔ " + wk + "(" + lang + ";網頁 messages.po 沒有這個 msgid:改名或誤刪就紅,不 SKIP)", false);
      else ok("上架以來:" + dk + " = " + wk + "(" + lang + ")", w[wk] === d[dk], "電腦版「" + d[dk] + "」 vs 網頁「" + w[wk] + "」");
    }
  }
  const lib = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "library.js"), "utf8");
  const dfn = (n) => { const a = lib.indexOf("\nfunction " + n + "(") + 1; if (a < 1) return null; let i = lib.indexOf("{", a), dd = 0; for (; i < lib.length; i++) { if (lib[i] === "{") dd++; else if (lib[i] === "}" && --dd === 0) break; } return lib.slice(a, i + 1) + "\n"; };
  const dc = (n) => { const m = new RegExp("^const " + n + " = [^\\n]*;$", "m").exec(lib); return m ? m[0] + "\n" : null; };
  let BL = null; try { globalThis.window = globalThis; const rp = path.join(webDir, "app", "static", "js", "library_rules.js"); delete require.cache[require.resolve(rp)]; require(rp); BL = globalThis.BlaveLibrary; } catch (_) { BL = null; }
  if (!BL || typeof BL.since !== "function") ok("上架以來判斷兩邊同一個答案(網頁 library_rules.js 還沒有 since:改名或誤刪就紅,不 SKIP)", false);
  else {
    const parts = [dc("LIB_DAY"), dc("LIB_SINCE_RE"), dfn("libNum"), dfn("libTaipeiDate"), dfn("libSince"), dfn("libCurveEnd")];
    let D = null, err = "";
    try { D = new Function(parts.join("") + "return { since: libSince, end: libCurveEnd };")(); } catch (e) { err = e.message; }
    // 案例:網頁 tests/library_since_fixture.json(網頁 since 與 ssr._since 共用的那份),外加兩組 /report(rep 頂層、equity_split)
    const fxPath = path.join(webDir, "tests", "library_since_fixture.json"), fx = fs.existsSync(fxPath) ? JSON.parse(fs.readFileSync(fxPath, "utf8")) : null;
    const NOW = fx ? Date.parse(fx.now) : 0, REPS = [["/report 頂層", { updated_to: "2026-11-25", listed_at: "2026-07-13", equity_split: 390, since_listing: { days: 135, return: 6.21, max_drawdown: -8.4 } }], ["/report 沒有新欄位", { equity: [1, 2] }]];
    const CASES = fx ? fx.strategies.map((x) => ["fixture #" + x.id, x, null, fx.expect[String(x.id)], fx.curve_end[String(x.id)]]).concat(REPS.map(([n, rep]) => [n, fx.strategies[0], rep, undefined, undefined])) : [];
    const call = (f, s, rep) => { try { return JSON.stringify(f(JSON.parse(JSON.stringify(s)), rep ? JSON.parse(JSON.stringify(rep)) : rep, NOW)); } catch (e) { return "例外 " + e.message; } };
    const bad = !fx ? ["找不到 " + fxPath] : !D ? ["切不出函式 " + err] : CASES.filter(([, s, rep, exp, end]) => call(D.since, s, rep) !== call(BL.since, s, rep) || call(D.end, s, rep) !== call(BL.curveEnd, s, rep)
        || (exp !== undefined && call(D.since, s, rep) !== JSON.stringify(exp)) || (end !== undefined && call(D.end, s, rep) !== JSON.stringify(end)))
      .map(([n, s, rep, exp]) => n + ":電腦版 " + call(D.since, s, rep) + " / 網頁 " + call(BL.since, s, rep) + " / fixture " + JSON.stringify(exp));
    ok("上架以來判斷兩邊同一個答案(網頁 fixture " + CASES.length + " 組含兩組 /report;libSince ↔ since、libCurveEnd ↔ curveEnd,也對 fixture 的 expect)", !parts.includes(null) && CASES.length > 2 && bad.length === 0, bad.join(";"));
  } }
// 精選卡「上架以來 N 天＋報酬」那一行(SPEC-v3 §5 表面表那格;參照面 web marketplace 精選卡 sinceLine):web 精選卡畫它;
// 兩邊的歡迎頁卡都已拿掉(spec first-run-one-answer-2026-12-16 §3),策略庫詳情那一行在 check_shell_library;字串逐字比在上面那段
{ const mp = path.join(webDir, "app", "main", "templates", "agent", "marketplace.html");
  const cut = (txt, n) => { const a = txt.indexOf("function " + n + "("); if (a < 0) return ""; let i = txt.indexOf("{", a), d = 0; for (; i < txt.length; i++) { if (txt[i] === "{") d++; else if (txt[i] === "}" && --d === 0) break; } return txt.slice(a, i + 1); };
  if (!fs.existsSync(mp)) ok("精選卡上架以來那一行(旁邊沒有 web 的 marketplace.html:找不到就紅,不 SKIP;設 BLAVE_WEB_DIR)", false);
  else {
    const w = fs.readFileSync(mp, "utf8"), wl = cut(w, "sinceLine"), wf = cut(w, "buildFeatured");
    const webShape = /if \(sn\.days !== null\)[\s\S]*T\.sinceLine[\s\S]*\} else if \(sn\.today\)[^\n]*T\.sinceToday[\s\S]*else \{[\s\S]*T\.sinceTitle[\s\S]*"—"/.test(wl) && /const sn = L\.since\(s\);\s*if \(sn\) card\.appendChild\(sinceLine\(sn\)\);/.test(wf);
    ok("精選卡上架以來那一行:web 精選卡(sinceLine)三態(N 天＋報酬／今天上架／上架以來 —)、沒有上架以來就不畫", webShape, JSON.stringify({ webShape }));
  } }
// ── 側欄策略資料夾(spec strategy-sidebar-folders §10 信任邊界:清單的每一份副本——api、main.js、renderer、web——同一份,改動同 commit)──
{
  const apiDir = process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), apiPy = path.join(apiDir, "openclaw", "agent_strategies.py");
  const R = path.join(__dirname, "..", "shell", "renderer"), rd = (f) => fs.readFileSync(f, "utf8");
  const sgMain = rd(path.join(__dirname, "..", "shell", "main.js")), sgR = rd(path.join(R, "stratgroups.js")), sfR = rd(path.join(R, "stratflags.js")), saJs = rd(path.join(__dirname, "..", "shell", "stratagent.js")), cloudJs = rd(path.join(__dirname, "..", "shell", "cloud.js"));
  // 括號裡的字串常值接起來(Python 的隱式串接、JS 的 + 串接都吃)
  const strBlock = (src, head) => { const i = src.indexOf(head); if (i < 0) return null; const j = src.indexOf(")", i + head.length); return [...src.slice(i + head.length, j).matchAll(/"([^"]*)"/g)].map((m) => m[1]).join(""); };
  const EMO_SPEC = "⭐🔥💡🎯🧪🚀💎🏆📌🔖📦🧩📈📉📊💹💰💵💴💶💷🏦🌐🌏⏰⏳🔁🔄🔀🔍🧭🔭🌊🎲🧠🔬🐂🐻🐳🦈🦅🦊🦉🐢🐇🐝🐙🦄🌱🌲🌵🍀🌸🌙⛅🌈🌋🌞☔🍁⚓🔑🔧🔨🧰🧲📚📝📎🎁🎨🎈";
  if (!fs.existsSync(apiPy)) ok("資料夾:找得到 api 那棵(" + apiPy + ";設 BLAVE_API_DIR)", false);
  else {
    const api = rd(apiPy), aE = strBlock(api, "_STRAT_GROUP_EMOJI = (");
    const dE = strBlock(sgMain, "const SG_EMOJI = ("), rE = strBlock(sgR, "const SG_EMOJI = (");
    ok("資料夾 emoji:api _STRAT_GROUP_EMOJI 是 72 個單一碼點、順序同 spec §10", !!aE && aE === EMO_SPEC && [...aE].length === 72, aE);
    ok("資料夾 emoji:main.js SG_EMOJI 與 api 逐字同一份(含順序)", dE === aE, dE);
    ok("資料夾 emoji:renderer stratgroups.js SG_EMOJI 與 api 逐字同一份(含順序)", rE === aE, rE);
    const num = (src, re) => { const m = re.exec(src); return m ? Number(m[1]) : null; };
    const aLim = [num(api, /^_STRAT_GROUP_FOLDERS_MAX = (\d+)/m), num(api, /^_STRAT_GROUP_NAME_MAX_LEN = (\d+)/m), num(api, /^_STRAT_ORDER_MAX = (\d+)/m)];
    const dLim = [num(sgMain, /SG_FOLDERS_MAX = (\d+)/), num(sgMain, /SG_NAME_MAX = (\d+)/), num(sgMain, /^const STRAT_PREFS_MAX = (\d+)/m)];
    const rLim = [num(sgR, /SG_MAX = (\d+)/), num(sgR, /SG_NAME_MAX = (\d+)/), num(sfR, /^const SF_ROWS_MAX = (\d+)/m)], rows = [num(cloudJs, /^const PREF_ROWS_MAX = (\d+)/m), num(saJs, /MAP_MAX = (\d+)/)];
    ok("資料夾上限:資料夾 20、名稱 20 個碼點、歸屬 1000 筆各份同值(api / main.js / renderer / cloud.js / stratagent.js)", JSON.stringify(aLim) === "[20,20,1000]" && rows.every((n) => n === aLim[2]) && JSON.stringify(dLim) === JSON.stringify(aLim) && JSON.stringify(rLim) === JSON.stringify(aLim), JSON.stringify([aLim, dLim, rLim, rows]));
    const aId = (/^_STRAT_GROUP_ID_RE = re\.compile\(r"([^"]+)"\)/m.exec(api) || [])[1], dId = (/SG_ID_RE = \/\^([^$]+)\$\//.exec(sgMain) || [])[1], cId = (/PREF_GROUP_ID_RE = \/\^([^$]+)\$\//.exec(cloudJs) || [])[1];
    ok("資料夾 id 形狀:api / main.js / cloud.js 同一條(f + 6–12 個 [0-9a-z])", aId === "f[0-9a-z]{6,12}" && dId === aId && cId === aId, JSON.stringify([aId, dId, cId]));
  }
  // 建市場資料夾 0.1.45 拿掉(Wei);網頁同批(strat_folders.js 的 MARKETS／AUTO_MIN／marketPlan)
  ok("資料夾:電腦版沒有建市場資料夾", !/SG_MARKETS|SG_AUTO_MIN|sgAuto/.test(sgR));
  // 網頁的純函式層(參照面):app/static/js/agent/strat_folders.js(node 可 require),共用測資 tests/strat_folders_vectors.json 也在網頁那棵
  const wMod = path.join(webDir, "app", "static", "js", "agent", "strat_folders.js"), wVec = path.join(webDir, "tests", "strat_folders_vectors.json");
  const W = fs.existsSync(wMod) ? require(wMod) : null;
  ok("資料夾:找得到網頁的 strat_folders.js 與共用測資 strat_folders_vectors.json", !!W && fs.existsSync(wVec), wMod);
  if (W) {
    ok("資料夾 emoji:網頁 strat_folders.js SG_EMOJI 與 api / 電腦版逐字同一份", W.SG_EMOJI === EMO_SPEC, W.SG_EMOJI);
    ok("資料夾:網頁也沒有建市場資料夾(等 web 同批拿掉)", !W.MARKETS && !W.marketPlan, Object.keys(W.MARKETS || {}).join());
    const mMax = Number((/^const STRAT_PREFS_MAX = (\d+)/m.exec(sgMain) || [])[1]);   // 電腦版這個數上面已跟 api 比過
    ok("資料夾上限:網頁資料夾 20、名稱 20、歸屬筆數與 id 形狀同電腦版", W.FOLDERS_MAX === 20 && W.NAME_MAX === 20 && mMax > 0 && W.MAP_MAX === mMax && String(W.ID_RE) === "/^f[0-9a-z]{6,12}$/", JSON.stringify([W.FOLDERS_MAX, W.NAME_MAX, W.MAP_MAX, mMax, String(W.ID_RE)]));
  }
  // 同一份測資跑兩邊的 sgBuild(want = 每組 [資料夾 id 或 null(未分類), 名字…])
  if (fs.existsSync(wVec)) {
    const VEC = JSON.parse(rd(wVec)).build;
    const i = sfR.indexOf("function sgBuild("); let d = 0, k = sfR.indexOf("{", i); for (; i >= 0 && k < sfR.length; k++) { if (sfR[k] === "{") d++; else if (sfR[k] === "}" && --d === 0) break; }
    const dBuild = i >= 0 ? new Function(sfR.slice(i, k + 1) + "\nreturn sgBuild;")() : null;
    const dOut = (c) => dBuild(c.list.map((name) => ({ name })), c.groups).map((g) => [g.id === "_u" ? null : g.id, ...g.items.map((x) => x.name)]);
    const wOut = (c) => W.sgBuild(c.list.map((name) => ({ name })), c.groups).map((g) => [g.id, ...g.names]);
    const dBad = !dBuild ? ["切不出 sgBuild"] : VEC.filter((c) => JSON.stringify(dOut(c)) !== JSON.stringify(c.want)).map((c) => c.case + ":" + JSON.stringify(dOut(c)));
    const wBad = !W ? ["沒有網頁模組"] : VEC.filter((c) => JSON.stringify(wOut(c)) !== JSON.stringify(c.want)).map((c) => c.case);
    ok("資料夾 sgBuild:電腦版 stratflags.js 跑共用測資(" + VEC.length + " 組:未分類、失效 id、失效策略名、空資料夾)", VEC.length >= 4 && dBad.length === 0, dBad.join(";"));
    ok("資料夾 sgBuild:網頁跑同一份共用測資", wBad.length === 0, wBad.join(";"));
  }
  const fontOf = (src) => { const m = /--font-emoji: ([^;]+);/.exec(src); return m ? m[1] : null; };
  const wCss = path.join(webDir, "app", "static", "css", "main.css"), dFont = fontOf(rd(path.join(R, "tokens.css"))), wFont = fs.existsSync(wCss) ? fontOf(rd(wCss)) : null;
  ok("--font-emoji:電腦版 tokens.css 照 spec 字串", dFont === '"Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji", sans-serif', dFont);
  ok("--font-emoji:網頁 main.css 與電腦版同字串", !!wFont && wFont === dFont, wFont);
  const wPo = path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po"), dPo = poMap(path.join(__dirname, "..", "shell", "i18n", "zh.po"));
  const wStr = fs.existsSync(wPo) ? new Set([...rd(wPo).matchAll(/^msgstr ("(?:[^"\\]|\\.)*")$/gm)].map((m) => JSON.parse(m[1]))) : new Set();
  const missing = Object.keys(dPo).filter((k) => /^sg\./.test(k)).filter((k) => !wStr.has(dPo[k])).map((k) => k + "=" + dPo[k]);
  ok("資料夾文案:電腦版 sg.* 的 zh 字(含 72 個 emoji 名)網頁 zh .po 都有同一句", missing.length === 0, missing.slice(0, 12).join(";") + (missing.length > 12 ? " …共 " + missing.length + " 句" : ""));
}
// 聊天長網址縮短(spec designer/chat-long-url-2026-10-30 §6):18 條測資逐項相同、上限與兩條 regex 逐值相同
//   電腦版:tests/check_shell_url_label.js 的 CASES、renderer/md.js 的 URL_LABEL_MAX / URL_WIDE / URL_UNSAFE / URL_LIKE
//   網頁:tests/url_label_vectors.json 的 url_label([輸入, 期望] 或 {in, expect})、app/static/js/agent/url_label.js
{ const vecPath = path.join(webDir, "tests", "url_label_vectors.json"), ulPath = path.join(webDir, "app", "static", "js", "agent", "url_label.js");
  const casesDef = (fs.readFileSync(path.join(__dirname, "check_shell_url_label.js"), "utf8").match(/^const CASES = \[[\s\S]*?^\];$/m) || [""])[0];
  const cases = casesDef ? new Function(casesDef + "\nreturn CASES;")() : [];
  let vec = [];
  try { vec = fs.existsSync(vecPath) ? JSON.parse(fs.readFileSync(vecPath, "utf8")).url_label || [] : []; } catch (e) { console.log("FAIL  " + vecPath + " 不是合法 JSON:" + e.message); red++; }
  const norm = (a) => JSON.stringify(a.map((c) => (Array.isArray(c) ? [c[0], c[1]] : [c.in, c.expect])));
  ok("長網址測資:電腦版 CASES 與網頁 url_label 逐項相同(18 條)", cases.length === 18 && norm(cases) === norm(vec), fs.existsSync(vecPath) ? cases.length + " vs " + vec.length : "找不到 " + vecPath);
  const mdSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "md.js"), "utf8"), ul = fs.existsSync(ulPath) ? fs.readFileSync(ulPath, "utf8") : "";
  // regex 比「吃哪些字」不比原文:寫字或寫 \u 跳脫都行;逐一跑過全部碼位,原文看起來一樣、被 NFC 換掉的字(U+F900 → U+8C48)也抓得到
  const cv = (src, n) => { const m = src.match(new RegExp("^\\s*(?:const|var|let) " + n + " = (.+);$", "m")); try { return m ? new Function("return " + m[1])() : null; } catch (_) { return null; } };
  const diffAt = (x, y) => { for (let c = 0; c <= 0x10FFFF; c++) { const ch = c >= 0xD800 && c <= 0xDFFF ? String.fromCharCode(c) : String.fromCodePoint(c); if (x.test(ch) !== y.test(ch)) return "U+" + c.toString(16).toUpperCase(); } return null; };
  const why = [];
  const dMax = cv(mdSrc, "URL_LABEL_MAX"), wMax = cv(ul, "URL_LABEL_MAX");
  if (dMax !== 40 || dMax !== wMax) why.push("URL_LABEL_MAX: " + dMax + " vs " + wMax);
  for (const n of ["URL_WIDE", "URL_UNSAFE"]) {
    const x = cv(mdSrc, n), y = cv(ul, n);
    if (!(x instanceof RegExp) || !(y instanceof RegExp)) { why.push(n + " 切不出來"); continue; }
    const at = x.flags !== y.flags ? "flags " + x.flags + " vs " + y.flags : diffAt(x, y);
    if (at) why.push(n + " 在 " + at + " 不同");
  }
  // URL_LIKE 不是單一字元集合,逐碼位比不出差異(單一字元兩邊都不配):比 source 與 flags,再跑一組探針字串
  const dl = cv(mdSrc, "URL_LIKE"), wl = cv(ul, "URL_LIKE");
  if (!(dl instanceof RegExp) || !(wl instanceof RegExp)) why.push("URL_LIKE 切不出來");
  else {
    if (dl.source !== wl.source || dl.flags !== wl.flags) why.push("URL_LIKE: " + dl + " vs " + wl);
    const PROBE = ["https://x.com", "http://a", "www.blave.org", "WWW.x", "github.com/x", "my_host.example.com/p", "a-b.c/d", "AGENTS.md", "v0.1.37", "blave.org", "官網", "x.y", "ftp://a.b/c", " https://x"];
    const off = PROBE.filter((x) => dl.test(x) !== wl.test(x));
    if (off.length) why.push("URL_LIKE 判斷不同:" + off.join("、"));
  }
  ok("長網址上限 URL_LABEL_MAX、URL_WIDE / URL_UNSAFE(逐碼位比)與 URL_LIKE(原文＋flags＋探針)兩邊同一份", why.length === 0, ul ? why.join(";") : "找不到 " + ulPath); }
// MCPT p 值(spec pvalue-unit-2026-10-30 §4):回測分頁那一列的 tooltip(講次數、門檻寫小數)、分佈圖標題、列名兩邊逐字同一份;
// 格式規則只有一份(strategy_versions.js fmt / fillP / mcptBeat),兩邊那支各自跑 §4.2 同一組測資。_zero / _non 是這次新增——網頁沒有就紅(不 SKIP)
{ const PAIRS = { "bt.mcptTipSig": "workspace_bt_mcpt_tip_sig", "bt.mcptTipNs": "workspace_bt_mcpt_tip_ns", "bt.mcptDistTitle": "workspace_bt_mcpt_dist_title", "bt.mcpt": "workspace_bt_mcpt" },
    NEW = { "bt.mcptTipZero": "workspace_bt_mcpt_tip_zero", "ver.mcptTipSigNoN": "workspace_bt_mcpt_tip_sig_non", "ver.mcptTipNsNoN": "workspace_bt_mcpt_tip_ns_non" },
    TIPS = ["bt.mcptTipSig", "bt.mcptTipNs", "bt.mcptTipZero", "ver.mcptTipSigNoN", "ver.mcptTipNsNoN"];
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const off = Object.keys(PAIRS).filter((k) => !d[k] || w[PAIRS[k]] !== d[k]);
    ok("MCPT:tooltip 兩句、分佈圖標題、列名兩邊同一份(" + lang + ")", off.length === 0, off.map((k) => k + ": " + d[k] + " vs " + w[PAIRS[k]]).join(";"));
    for (const k of Object.keys(NEW)) {
      if (!d[k]) ok("MCPT:電腦版有 " + k + "(" + lang + ")", false);
      else if (!(NEW[k] in w)) ok("MCPT " + NEW[k] + " 兩邊同一份(" + lang + ";網頁 messages.po 沒有這個 msgid:改名或誤刪就紅,不 SKIP)", false);
      else ok("MCPT:" + k + " = " + NEW[k] + "(" + lang + ")", w[NEW[k]] === d[k], d[k] + " vs " + w[NEW[k]]);
    }
    // 擋回頭路:p 換成百分比、跟同句的小數門檻對不起來,就是這次要修的病
    const pctBack = TIPS.map((k) => ["電腦版 " + k, d[k]]).concat(TIPS.map((k) => ["網頁 " + (PAIRS[k] || NEW[k]), w[PAIRS[k] || NEW[k]]])).filter(([, v]) => typeof v === "string" && /\{pct\}|%/.test(v));
    ok("MCPT:兩邊 tooltip 都不含 {pct} 也不含 %(" + lang + ")", pctBack.length === 0, pctBack.map(([n, v]) => n + ": " + v).join(";"));
  }
  const load = (f) => { if (!fs.existsSync(f)) return null; const g = {}; new Function("window", fs.readFileSync(f, "utf8")).call(g, g); return g.blaveVersions || null; };
  const ROWS = [[0, "<0.001", "p < 0.001", 0], [0.0004, "<0.001", "p < 0.001", 1], [0.0005, "<0.001", "p < 0.001", 1], [0.0012, "0.001", "p = 0.001", 2],
    [0.0495, "0.0495", "p = 0.0495", 99], [0.05, "0.050", "p = 0.050", 100], [0.106, "0.106", "p = 0.106", 212], [null, "—", "p = {p}", null]];
  for (const [side, f] of [["電腦版", path.join(__dirname, "..", "shell", "renderer", "strategy_versions.js")], ["網頁", path.join(webDir, "app", "static", "js", "agent", "strategy_versions.js")]]) {
    const V = load(f), bad = !V || typeof V.fillP !== "function" || typeof V.mcptBeat !== "function" ? ["沒有 fmt / fillP / mcptBeat"]
      : ROWS.filter(([p, a, b, k]) => V.fmt("mcpt_p", p) !== a || V.fillP("p = {p}", p) !== b || V.mcptBeat(p, 2000) !== k).map((r) => JSON.stringify(r)).concat(V.mcptBeat(0.016, 20000) === null ? [] : ["n=20000 應不講次數"]);
    ok("MCPT p 值共用測資(§4.2,9 組)在" + side + "那支全對", bad.length === 0, bad.join(";"));
  } }
// 改金鑰驗證碼(表面表 keyverify-surfaces-2026-10-30 §2、§3;網頁 js/key_verify.js + kc_*、電腦版 trade.js kcView + cx.kc.*):
// api 關卡代號對到哪一句兩邊同一份(sent:false 的 reason 對照),14 句 zh／en 逐字一致;寄不出那句鎖在定稿
{ const kvPath = path.join(webDir, "app", "static", "js", "key_verify.js");
  const kv = fs.existsSync(kvPath) ? fs.readFileSync(kvPath, "utf8") : "";
  const obj = (src, re) => { const m = re.exec(src), o = {}; if (m) for (const x of m[1].matchAll(/(\w+): "(\w+)"/g)) o[x[1]] = x[2]; return o; };
  const wr = obj(kv, /var REASON = \{([^}]*)\}/), dr = obj(desk, /const KC_REASON = \{([^}]*)\}/);
  ok("改金鑰驗證碼:sent:false 的 reason → 句子兩邊同一份對照(冷卻／達上限／寄不出;沒有 reason = 沒有 email)", Object.keys(dr).length === 3 && sorted(dr) === sorted(wr), sorted(dr) + " vs " + sorted(wr));
  ok("改金鑰驗證碼:沒有 reason 的 sent:false 兩邊都是 noemail、其他不認得的 reason 都是 failed",
    /REASON\[st\.reason\] \|\| \(st\.reason \? "failed" : "noemail"\)/.test(kv) && /KC_REASON\[d\.reason\] \|\| \(d\.reason \? "failed" : "noemail"\)/.test(desk));
  const KC = ["title", "dead_title", "ok", "sent", "resent", "cooldown", "spent", "limited", "failed", "noemail", "invalid", "expired", "locked", "until"];
  for (const lang of ["zh", "en"]) {
    const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const off = KC.filter((k) => !w["kc_" + k] || w["kc_" + k] !== d["cx.kc." + k]);
    ok("改金鑰驗證碼:kc_* 與 cx.kc.* 14 句兩邊同一份(" + lang + ")", off.length === 0, off.map((k) => k + ": " + w["kc_" + k] + " vs " + d["cx.kc." + k]).join(";"));
    if (lang === "zh") ok("改金鑰驗證碼:寄不出那句是定稿(zh)", d["cx.kc.failed"] === "驗證碼沒寄出去，請稍後再試。", d["cx.kc.failed"]);
  } }

/* 策略頁頭「狀態 → 鈕態」表(spec strategy-page-autotrade §4;cross-surface-parity 規則三):
   電腦版 shell/renderer/handoff.js 的 SP_HEAD 與網頁 workspace.html 的 SP_HEAD 逐態比——態的名字、有沒有主鈕、填色／描邊、停用、
   有沒有動作、記號,以及鈕字／狀態詞／原因句的 zh 原文(電腦版走 shell/i18n,網頁走 I18N 名 → msgid → messages.po)。
   動態那幾格(看市場的基本字、#tr-go 同一個鈕字、這一支在選擇策略框那一列的原因)照槽位比,不比字。
   兩邊對不上又是刻意的,寫進 SP_EXEMPT、附一句原因,而且每一條都驗它還成立(過時的豁免也紅) */
{ const hoSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "handoff.js"), "utf8");
  const lit = (src, where) => { const m = /const SP_HEAD = (\{[\s\S]*?\n\s*\});/.exec(src); if (!m) return null; try { return (0, eval)("(" + m[1] + ")"); } catch (e) { console.log("FAIL  " + where + " 的 SP_HEAD 讀不出來:" + e.message); red++; return null; } };
  const D = lit(hoSrc, "電腦版 handoff.js"), W = lit(web, "網頁 workspace.html");
  ok("策略頁頭:兩邊都有 SP_HEAD 鈕態表", !!D && !!W);
  if (D && W) {
    const dzh = poMap(path.join(__dirname, "..", "shell", "i18n", "zh.po")), wzh = poMap(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po"));
    const wid = {}; for (const m of web.matchAll(/^\s+(\w+): (?:\{\{ _\('([^']+)'\) \| tojson \}\}|"\{\{ _\('([^']+)'\) \}\}"),?$/gm)) wid[m[1]] = m[2] || m[3];
    const dT = (k) => dzh[k], wT = (n) => wzh[wid[n]];
    // 只有一邊有的態(附原因);其餘的態兩邊要一一對上
    const ONLY_DESK = { setupWait: "豁免 3:開通中,網頁的群益與統一都給〔繼續〕(網頁的開通清單兩家都在框裡);電腦版策略頁頭只在這台電腦視角給〔繼續〕(統一、群益本機),雲端視角的群益開通中在頁頭只留狀態詞,〔繼續〕在自動下單頁那一列" };
    const ONLY_WEB = {};
    // 態一樣但有一格刻意不同(附原因)
    const CELL_EXEMPT = { "fail.note": "fail 的原因句兩邊各用自己自動下單頁那一句、出口不同:電腦版「串接失敗，下單程式沒在跑。到「設定」處理。」(帳戶與金鑰在自動下單 › 設定分頁),網頁「串接失敗，到策略組合處理」(網頁的帳戶在策略組合頁);開頭的「串接失敗」另外逐字比" };
    const dk = Object.keys(D), wk = Object.keys(W);
    ok("策略頁頭:態的集合兩邊一樣(只有一邊有的都在豁免表)", dk.filter((k) => !(k in W) && !ONLY_DESK[k]).length === 0 && wk.filter((k) => !(k in D) && !ONLY_WEB[k]).length === 0,
      "只在電腦版:" + dk.filter((k) => !(k in W) && !ONLY_DESK[k]).join(",") + " 只在網頁:" + wk.filter((k) => !(k in D) && !ONLY_WEB[k]).join(","));
    Object.keys(ONLY_DESK).forEach((k) => ok("策略頁頭豁免還成立:" + k + " 只在電腦版", (k in D) && !(k in W), ONLY_DESK[k]));
    // 動態槽:電腦版 "$base" ＝ 網頁 "base";"$go"(#tr-go 同一個鈕字)＝ 網頁 pfStart;"$off"(選擇策略框那一列的原因)＝ 網頁 "lock";
    // fail 態的原因句 "$fail" ＝ 網頁 "fail"(各自自動下單頁那一句,開頭「串接失敗」逐字比,出口見 CELL_EXEMPT);
    // start 態的原因句 "$go"(帳本上還有 Blave 部位時的 tr.startOnBook)＝ 網頁 "onBook"(pfStartOnBook),兩句逐字比
    const btnText = (d, w) => d.key === "$base" ? (w === "base" && dT("sp.btn") === wT("spAuto") && dT("po.add") === wT("poAdd"))
      : d.key === "$go" ? (w === "pfStart" && dT("tr.start") === wT("pfStart")) : !!dT(d.key) && dT(d.key) === wT(w);
    const noteOk = (d, w) => d === "$fail" ? w === "fail" && !!dT("cx.failShort") && dT("cx.failShort") === wT("pfConnectFailedShort") && dT("cx.failStopped").indexOf(dT("cx.failShort")) === 0 && dT("cx.failStopped") === wT("pfConnectFailedShort") + "，" + wT("pfVenueGoFix")
      : d === "$off" ? w === "lock" : d === "$go" ? w === "onBook" && !!dT("tr.startOnBook") && dT("tr.startOnBook") === wT("pfStartOnBook") : !!d && !!w && dT(d) === wT(w);
    const bad = [];
    dk.filter((k) => k in W).forEach((k) => {
      const d = D[k], w = W[k], db = d.btn;
      const cells = {
        btn: !!db === !!w.btn && (!db || btnText(db, w.btn)),
        out: !db || (db.kind === "out") === !!w.out,
        link: !db || (db.kind === "link") === !!w.link,
        off: !db || !!db.off === !!w.off,
        act: !db || (!!db.act) === (!!w.act),
        mark: !!d.mark === !!w.mark,
        word: !d.word === !w.word && (!d.word || dT(d.word) === wT(w.word)),
        note: (!d.note && !w.note) || noteOk(d.note, w.note),
      };
      Object.keys(cells).forEach((c) => { if (!cells[c] && !CELL_EXEMPT[k + "." + c]) bad.push(k + "." + c + " 電腦版 " + JSON.stringify(d) + " 網頁 " + JSON.stringify(w)); });
    });
    ok("策略頁頭:每一態的主鈕(有無／填色描邊／停用／動作)、記號、狀態詞、原因句兩邊同一份(zh 原文逐字)", bad.length === 0, bad.join(";"));
    ok("策略頁頭:start 態帳本上還有部位的原因句兩邊同一句(電腦版 tr.startOnBook、網頁 pfStartOnBook,zh 逐字)", D.start && D.start.note === "$go" && W.start && W.start.note === "onBook"
      && !!dT("tr.startOnBook") && dT("tr.startOnBook") === wT("pfStartOnBook"), dT("tr.startOnBook") + " vs " + wT("pfStartOnBook"));
    ok("策略頁頭:記號同一句(電腦版 po.live、網頁 poLive)", !!dT("po.live") && dT("po.live") === wT("poLive"), dT("po.live") + " vs " + wT("poLive"));
    // 判準層的豁免(表上看不到,驗兩邊的原文還是那樣)
    const spv = (() => { const i = hoSrc.length ? fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "portfolio.js"), "utf8") : ""; const a = i.indexOf("function spView("); return a < 0 ? "" : i.slice(a, i.indexOf("\n// 說明下一行", a + 1)); })();
    ok("策略頁頭豁免 1 還成立:串接失敗兩邊都落 fail,但判準不同——網頁是 pfKeyRejected 或「綁著、pfExecState 說 noaccount」(下單程式在不在跑都算);電腦版是 trFailStopped(讀帳失敗或金鑰被拒,而且下單程式沒在跑)。下單程式還在跑時電腦版留在原本那一態(在跑照出記號),策略頁不另外講,串接失敗由中欄頂列講——對帳器還在下單時把頁首換成停用的鈕,等於藏起它在跑",
      /if \(!ax && pfKeyRejected\(\)\) return "fail";/.test(web) && /: pfVenueIds\(\)\.length > 0 && pfExecState\(\) === "noaccount"\) return "fail";/.test(web) && /const failStop = hasAcct && \(!ax \? trFailStopped\(state, r\) :/.test(spv) && /act \? SP_ACCT_FAIL\.includes\(act\) && !fires/.test(spv) && !/cxFailWord|go: "tr"/.test(spv));
    // 多帳戶:兩邊都講策略組合選到的那個帳戶、鈕也只動它;帳戶那一列要到設定處理的是同一組
    { const L = (s) => (/const SP_ACCT_FAIL = (\[[^\]]*\]);/.exec(s) || [])[1], poSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "portfolio.js"), "utf8");
      ok("策略頁頭多帳戶:兩邊都用策略組合那個帳戶,要到設定處理的那組一樣", !!L(web) && L(web) === L(poSrc) && /const id = pfPoAcctId\(\);/.test(web) && /id = trPoAcct\(r0\);/.test(spv), L(web) + " vs " + L(poSrc)); }
    ok("策略頁頭豁免還成立:fail.note 兩邊出口不同(電腦版到「設定」、網頁到策略組合),開頭「連接失敗」同字", D.fail && D.fail.note === "$fail" && W.fail && W.fail.note === "fail" && dT("cx.failShort") === wT("pfConnectFailedShort")
      && dT("cx.failStopped") !== wT("pfConnectFailedShort") + "，" + wT("pfVenueGoFix"), CELL_EXEMPT["fail.note"]);
    ok("策略頁頭豁免 2 還成立:網頁的連接中多認「串接中且沒卡住」(真實交易所要 agent 現場建 order_／account_,常超過 3 分鐘);電腦版只認自己的旗標",
      /return pfWaitingVenues\(\)\.some\(function \(id\) \{ return !pfWaitStuck\(id, now\); \}\);/.test(web) && /connecting: spCxOn\(S, now\)/.test(spv));
    ok("策略頁頭豁免 4 還成立:網頁沒有雲朵 icon 鈕(單主機,沒有送上雲端);電腦版那顆不在 SP_HEAD 裡、埋點 sp_cloud_icon 只有電腦版送",
      !/sp_cloud_icon/.test(web) && /trackFeature\("sp_cloud_icon"\)/.test(hoSrc) && !/sp_cloud_icon/.test(JSON.stringify(D)));
    ok("策略頁頭豁免 5 還成立:存金額的事件網頁是 trade_amounts_saved 帶 source,電腦版是 portfolio_save／sp_amt_saved 不帶屬性(埋點事件名與屬性不比,規則三)",
      /gaEvent\("trade_amounts_saved", \{ source: /.test(web));
  } }
/* 三個驗證分頁的鈕態表(canon › 驗證分頁重跑鈕;cross-surface-parity 規則三):
   電腦版 report-robust.js 的 VAL_BTN／VAL_BTN_ORDER,網頁 workspace.html 同名常數;「怎麼看」0.1.47 兩邊都拿掉,只驗兩邊都沒有。逐列比 kind、disabled、labelKey 與優先序。
   鈕字 key 不同名,比各分頁開始／重跑的 zh／en 原文。網頁沒有常數就紅(不 SKIP) */
{ const robSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "report-robust.js"), "utf8");
  const lit = (src, re, where) => { const m = re.exec(src); if (!m) return null; try { return (0, eval)("(" + m[1] + ")"); } catch (e) { ok(where + " 讀得出來", false, e.message); return null; } };
  const TBL = /const VAL_BTN = (\{[\s\S]*?\n\s*\});/, ORD = /const VAL_BTN_ORDER = (\[[^\]]*\]);/, HLP = /const RP_HELP_SLUG = (\{[^}]*\});/;
  const D = lit(robSrc, TBL, "電腦版 VAL_BTN"), DO = lit(robSrc, ORD, "電腦版 VAL_BTN_ORDER");
  const W = lit(web, TBL, "網頁 VAL_BTN"), WO = lit(web, ORD, "網頁 VAL_BTN_ORDER");
  const SPEC = { behind: ["out", false, "update"], sent: ["out", true, "sent"], empty: ["out", false, "start"], stale: ["out", false, "rerun"], fresh: ["quiet", false, "rerun"] };
  ok("驗證鈕:電腦版 VAL_BTN 五態照 canon(不實心)、優先序 主機太舊 > 已送出 > 還沒跑 > 過時 > 沒過時", !!D && !!DO && JSON.stringify(DO) === JSON.stringify(["behind", "sent", "empty", "stale", "fresh"])
    && Object.keys(SPEC).every((k) => D[k] && JSON.stringify([D[k].kind, D[k].disabled, D[k].labelKey]) === JSON.stringify(SPEC[k])) && Object.keys(D).length === 5, JSON.stringify(D));
  if (!W || !WO) ok("驗證鈕 VAL_BTN／VAL_BTN_ORDER 兩邊同一份(網頁 workspace.html 還沒有這個常數:改名或誤刪就紅,不 SKIP)", false);
  else ok("驗證鈕:VAL_BTN 逐列、優先序兩邊同一份", JSON.stringify(W) === JSON.stringify(D) && JSON.stringify(WO) === JSON.stringify(DO), JSON.stringify(W) + " vs " + JSON.stringify(D));
  ok("怎麼看已拿掉:電腦版 app.js 與網頁 workspace.html 都沒有 RP_HELP_SLUG", !HLP.test(appSrc) && !HLP.test(web), "app.js " + HLP.test(appSrc) + " / workspace.html " + HLP.test(web));
  const LABELS = { "rob.btnScan": "workspace_rob_btn_scan", "rob.btnRescan": "workspace_rob_btn_rescan", "wf.btnRun": "workspace_wf_btn_run", "wf.btnRerun": "workspace_wf_btn_rerun", "xt.btnRun": "workspace_xt_btn_run", "xt.btnRerun": "workspace_xt_btn_rerun",
    "rob.btnBusy": "workspace_rob_btn_busy", "wf.btnSent": "workspace_wf_btn_sent", "xt.btnBusy": "workspace_xt_btn_busy", "rp.btnUpdate": "workspace_upd_go",
    "rob.fog": "workspace_rob_fog", "rob.cfNoteFirst": "workspace_rob_cf_note_first" };   // 參數掃描霧上那句、首掃確認框的等待句(spec param-scan-empty-2026-11-09 §6)
  for (const lang of ["zh", "en"]) {
    const d = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), w = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const off = Object.keys(LABELS).filter((k) => !d[k] || d[k] !== w[LABELS[k]]);
    ok("驗證鈕:三個分頁開始／重跑／已送出、主機太舊的鈕字(含參數掃描霧上那句、首掃等待句)兩邊同一份(" + lang + ")", off.length === 0, off.map((k) => k + ": " + d[k] + " vs " + w[LABELS[k]]).join(";"));
  } }
/* 〔套用金額〕停用原因(0.1.44):補救連結對照表、原因優先序、字樣,以及回合鎖「碰過哪一支」的判準。兩邊同一份,不同的只有下面具名的兩處:
   登入那兩條只有電腦版(web 沒有未登入這個狀態);en 的功能名 web 是 Title Case(同 web check_mg_sizing_parity)。 */
{ const pfSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "portfolio.js"), "utf8"), resSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "results.js"), "utf8");
  const WHY_KEY = { "mg.applyDiffSet": "mgApplyDiffSet", "mg.needFund": "mgNeedFund", "mg.needMethod": "mgNeedMethod", "mg.needTarget": "mgNeedTarget",
    "mg.sizeNoHist": "mgSizeNoHist", "mg.sizeNoSolve": "mgSizeNoSolve", "sz.shortMdd": "szShortMdd", "sz.noVol": "szNoVol", "sz.staleMdd": "szStaleMdd", "sz.oldMdd": "szOldMdd",
    "mg.why.alloc": "mgWhyAlloc", "mg.why.rerun": "mgWhyRerun", "mg.why.updCloud": "mgWhyUpdCloud", "mg.applyWhyUnread": "mgApplyWhyUnread", "mg.applyWhyFx": "mgApplyWhyFx", "mg.applyWhyQuote": "mgApplyWhyQuote", "mg.applyWhySame": "mgApplyWhySame", "tr.saving": "pfSaving", "mg.unitReread": "mpsUnitReread" };
  const WHY_DESK_ONLY = ["mg.applyWhyLogin", "mg.applyWhyFxOld"];
  const cutLit = (src, re) => { const m = re.exec(src); return m ? m[0] : null; };
  // 部位大小那三格在頁面上,缺哪一格直接講、不出連結(spec portfolio-optimize-lite §2):兩邊都沒有 size 那一類
  const dTbl = cutLit(pfSrc, /const MG_WHY_FIX = \{[\s\S]*?\n\};/), wTbl = cutLit(web, /const MG_WHY_FIX = \{[\s\S]*?\n\s*\};/);
  const evalFix = (tbl) => { try { return tbl && new Function(tbl + "\nreturn MG_WHY_FIX;")(); } catch (_) { return null; } };   // 還是舊表(帶 mgWhySize)的樹:記一條 FAIL,不讓整支停在這裡
  const dFix = evalFix(dTbl), wFix = evalFix(wTbl);
  ok("MG_WHY_FIX 兩邊都切得出來", !!dFix && !!wFix);
  if (dFix && wFix) { const mapK = (k) => (k === undefined ? undefined : WHY_KEY[k] || "未對照:" + k);
    const mapped = Object.keys(dFix).filter((k) => !WHY_DESK_ONLY.includes(k)).map((k) => [mapK(k), { go: dFix[k].go, focusOn: dFix[k].focusOn, link: mapK(dFix[k].link), text: dFix[k].text && mapK(dFix[k].text) }]);
    const view = (o) => JSON.stringify([o.go, o.focusOn, o.link, o.text]);
    const off = mapped.filter(([wk, v]) => !wFix[wk] || view(wFix[wk]) !== view(v)).map(([wk]) => wk).concat(Object.keys(wFix).filter((wk) => !mapped.some(([k]) => k === wk)));
    ok("MG_WHY_FIX 兩邊同一份:每條原因去哪、聚焦哪格、連結字與換句(電腦版另有登入兩條)", off.length === 0 && mapped.length === 3 && !mapped.some(([, v]) => v.go === "size") && WHY_DESK_ONLY.every((k) => dFix[k] && dFix[k].go === "login"), off.join()); }
  const dWhy = cutLit(pfSrc, /function mgApplyWhy\(d, quoteMissing, changed, reread\) \{[\s\S]*?\n\}/), wWhy = cutLit(web, /function mgApplyWhyKey\(f\) \{[\s\S]*?\n\s*\}/);
  ok("原因優先序兩邊都切得出來", !!dWhy && !!wWhy);
  const dHere = cutLit(desk, /^function trSaveHere\(S\) \{.*\}$/m);   // 用真的那支;這裡只有一個帳戶,不會問到 trPoElsewhere
  ok("電腦版 trSaveHere 切得出來", !!dHere);
  if (dWhy && wWhy && dHere) { const wF = new Function(wWhy + "\nreturn mgApplyWhyKey;")(), bad = [];
    const dF = (f) => new Function("trCfgUnread", "trReport", "trStored", "mgSameAsAmounts", "mgFxWhy", "trUnknownWhyKey", "TR", "trPoElsewhere", dHere + "\n" + dWhy + "\nreturn mgApplyWhy;")(() => f.cfgUnread, () => ({}), () => ({}), () => !f.diffSet, () => "mg.applyWhyFx", () => "UNK", { save: f.saving ? "saving" : null, listLoaded: true, env: "local" }, () => false)(
      { eff: f.noSize ? null : 1, gap: f.gap, rows: f.quoteMissing ? (f.fxMissing ? [{ fxMissing: true }] : f.unitUnknown ? [{ money: 1, native: null, name: "x" }] : []) : [] }, f.quoteMissing, !f.same, f.reread ? { a: "TWD", b: "USDT" } : null);
    // reread(display-ccy §5.3,存檔的幣被改讀):排在現有原因之後,鈕本來會亮(建議金額跟目前不同)時才輪到它;沒改讀時那一格是「跟目前一樣」
    const FLAGS = ["cfgUnread", "diffSet", "quoteMissing", "fxMissing", "unitUnknown", "noSize", "saving", "reread"];
    for (let i = 0; i < 1 << FLAGS.length; i++) for (const gap of [null, "mgNeedFund"]) { const f = {}; FLAGS.forEach((k, b) => { f[k] = !!(i & (1 << b)); }); f.gap = gap; f.same = !f.reread;
      const w = wF(f), dk = dF({ ...f, gap: gap && "mg.needFund" }), d = dk === "UNK" ? "pfUnknownWhy" : dk === "mg.needFund" ? "mgNeedFund" : WHY_KEY[dk] || dk;
      if (w !== d) bad.push(JSON.stringify(f) + " web=" + w + " 電腦版=" + dk); }
    ok("〔套用金額〕原因優先序兩邊同一份(8 個條件全組合 × 有無 gap,含改讀)", bad.length === 0, bad.slice(0, 3).join(";")); }
  const WHY_STR = { "mg.applyDiffSet": "workspace_mg_apply_diff_set", "mg.applyWhyUnread": "workspace_mg_apply_why_unread", "mg.applyWhyQuote": "workspace_mg_apply_why_quote", "mg.applyWhyFx": "workspace_mg_apply_why_fx", "mg.applyWhySame": "workspace_mg_apply_why_same",
    "mg.needFund": "workspace_mg_need_fund", "mg.needStrat": "workspace_mg_need_strat", "mg.busy": "workspace_mg_busy", "mg.shortOpt": "workspace_mg_short_opt", "mg.optDoneToast": "workspace_mg_opt_done_toast", "mg.needMethod": "workspace_mg_need_method", "mg.needTarget": "workspace_mg_need_target", "mg.sizeNoHist": "workspace_mg_size_no_hist", "mg.sizeNoSolve": "workspace_mg_size_no_solve",
    "sz.shortMdd": "workspace_sz_short_mdd", "sz.staleMdd": "workspace_sz_stale_mdd", "sz.oldMdd": "workspace_sz_old_mdd", "sz.noVol": "workspace_sz_no_vol",
    "mg.why.alloc": "workspace_mg_why_alloc", "mg.why.tbMethod": "workspace_mg_why_tb_method", "mg.why.rerun": "workspace_mg_why_rerun", "mg.why.replaced": "workspace_mg_why_replaced", "mg.why.updCloud": "workspace_mg_why_upd_cloud", "mg.why.pickTitle": "workspace_mg_why_pick_title",
    "tr.noAccount": "workspace_pf_no_account", "tr.fogConnect": "workspace_pf_fog_connect", "po.fogNew": "workspace_pf_fog_new", "po.fogPick": "workspace_pf_fog_pick", "mg.fogNew": "workspace_mg_no_strategies", "tr.fogPosNew": "workspace_pf_fog_pos_new", "rpt.fogNew": "workspace_rp_fog_new" };
  // en 兩條字樣小差,對齊前不比:sz.shortMdd 電腦版 Under、web Less than;mg.applyWhyQuote web 用直引號,其餘都是 ’
  const EN_OPEN = new Set(["sz.shortMdd", "mg.applyWhyQuote"]), norm = (s) => s.toLowerCase();
  for (const lang of ["zh", "en"]) { const d = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), w = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const same = (a, b) => (lang === "zh" ? a === b.replace(/%%/g, "%") : norm(a) === norm(b.replace(/%%/g, "%")));
    const off = Object.entries(WHY_STR).filter(([dk, wk]) => !(lang === "en" && EN_OPEN.has(dk)) && (typeof d[dk] !== "string" || typeof w[wk] !== "string" || !same(d[dk], w[wk])));
    ok("原因句、補救連結、空狀態新字樣兩邊同一份(" + lang + "," + Object.keys(WHY_STR).length + " 句)", off.length === 0, off.map(([dk, wk]) => dk + "「" + d[dk] + "」 vs " + wk + "「" + w[wk] + "」").join(";")); }
  const dPath = /const RES_STRAT_PATH = (\/.*\/g);/.exec(resSrc), wPath = /const CS_STRAT_PATH = (\/.*\/g);/.exec(web);
  ok("回合碰過哪支:路徑 regex 兩邊同一份", !!dPath && !!wPath && dPath[1] === wPath[1], (dPath && dPath[1]) + " vs " + (wPath && wPath[1]));
  const listOf = (src, re) => { const m = re.exec(src); return m ? JSON.stringify(JSON.parse(m[1]).sort()) : null; };
  const dK = listOf(resSrc, /const RES_KIND_STRAT = new Set\((\[[^\]]*\])\)/), wK = listOf(web, /const CS_STRAT_KINDS = (\[[^\]]*\])/), dS = listOf(resSrc, /const RES_KIND_SAFE = new Set\((\[[^\]]*\])\)/), wS = listOf(web, /const CS_STRAT_SAFE = (\[[^\]]*\])/);
  ok("回合碰過哪支:策略類 kind、確定不碰的 kind 兩邊同一份", !!dK && dK === wK && !!dS && dS === wS, dK + " vs " + wK + ";" + dS + " vs " + wS); }
// 解除綁定框(designer unbind-positions-2026-11-05 §4、web 稽核 M8):tr.ub.* 與網頁 workspace_pf_ub_* 逐字同(zh／en)。
// 網頁 zh 在 {venue}／{app} 兩側留空格給 cxVenueFill 依名稱收(電腦版是 trPadLatin 補),比之前先把那兩個空格拿掉。
// x0 比雲端那句(網頁只有主機視角);電腦版 tr.ub.close 對網頁共用的 workspace_ns_close、appPres/appCap 對 workspace_ov_broker_*。
// 埋點(product-telemetry):三個事件名兩邊都要有送出點
{ const UNBIND_PAIRS = { "tr.ub.x0Cloud": "x0", "tr.ub.x0Pres": "x0_pres", "tr.unbindWarnPaper": "-workspace_pf_unbind_warn_paper",
    "tr.ub.askTitle": "ask_title", "tr.ub.askTitle1": "ask_title_1", "tr.ub.askTitleN": "ask_title_n", "tr.ub.unreadN": "unread_n",
    "tr.ub.closeSelf": "close_self", "tr.ub.closeAll": "close_all", "tr.ub.keep": "keep", "tr.ub.keepOld": "keep_old", "tr.ub.keepRejoin": "keep_rejoin", "tr.ub.keepAskOld": "keep_ask_old", "tr.ub.keepGo": "keep_go", "tr.ub.closeGo": "close_go",
    "tr.ub.closedTitle": "closed_title", "tr.ub.closedTitle1": "closed_title_1", "tr.ub.closedTitleN": "closed_title_n",
    "tr.ub.closedWhen": "closed_when", "tr.ub.closedWhenN": "closed_when_n", "tr.ub.closedLater": "closed_later", "tr.ub.cantClose": "cant_close",
    "tr.ub.runTitle": "run_title", "tr.ub.runLine": "run_line", "tr.ub.running": "running", "tr.ub.runningBtn": "running_btn",
    "tr.ub.failTitle": "fail_title", "tr.ub.failTitle1": "fail_title_1", "tr.ub.failTitleN": "fail_title_n", "tr.ub.failReply": "fail_reply",
    "tr.ub.failState": "fail_state", "tr.ub.failStateRun": "fail_state_run", "tr.ub.unconfirmed": "unconfirmed", "tr.ov.evUnconfirmedUnsureNote": "-workspace_ov_ev_unconfirmed_unsure_note", "tr.err.unconfirmedEntryStreak": "-workspace_ov_ev_unconfirmed_entry_streak", "tr.err.closeStreak": "-workspace_ov_ev_unconfirmed_close_streak", "tr.err.closeStreakDo": "-workspace_ov_ev_unconfirmed_close_streak_do", "tr.err.closeStreakHalted": "-workspace_ov_ev_unconfirmed_close_streak_halted", "tr.ub.retryGo": "retry_go",
    "tr.ub.stDone": "st_done", "tr.ub.stNoFill": "st_nofill", "tr.ub.stUnconf": "st_unconf", "tr.ub.stManual": "st_manual", "tr.ub.busy": "busy",
    "tr.ub.close": "-workspace_ns_close", "tr.ub.appPres": "-workspace_ov_broker_president", "tr.ub.appCap": "-workspace_ov_broker_capital",
    "cx.cancelSetup": "-workspace_cx_cancel_setup" };
  const wk = (w) => w.charAt(0) === "-" ? w.slice(1) : "workspace_pf_ub_" + w;
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const norm = (x) => lang === "zh" ? String(x).replace(/ (\{(?:venue|app)\})/g, "$1").replace(/(\{venue\}) /g, "$1") : x;
    const bad = Object.entries(UNBIND_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[wk(w)] !== "string" || dp[d] !== norm(wp[wk(w)]));
    ok(`解除綁定框 ${lang} 兩邊逐字一致(${Object.keys(UNBIND_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + wk(w) + "「" + wp[wk(w)] + "」").join(";"));
  }
  const tradeSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const EVS = ["unbind_keep", "unbind_close", "unbind_retry"];
  const miss = EVS.filter((e) => tradeSrc.indexOf('"' + e + '"') === -1 || web.indexOf('"' + e + '"') === -1);
  ok("解除綁定埋點事件名兩邊同一組(" + EVS.join("／") + ")", miss.length === 0 && web.indexOf("unbind_close_retry") === -1, miss.join(", "));
  // ④ 期間(平倉後解除還在跑)兩邊頁首都停用〔啟動下單〕,原因同一句 runLine(close-then-unbind 第五輪 S2);
  // 頁首不出〔解除暫停〕(Wei 12-15 裁示 8):兩邊都沒有那顆鈕,也就沒有它要停用
  const dGate = /if \(ubRun\) b\.disabled = true;/.test(tradeSrc) && /b\.title = zv\.off \? "" : ubRun \? t\("tr\.ub\.runLine"\)/.test(tradeSrc);
  const dNoRel = !/tr-go-rel|trPaintGoRel|trAskRelease/.test(tradeSrc) && !/"tr\.release"/.test(tradeSrc);
  const wFn = /function pfUbGateExec\(node\) \{[\s\S]*?\n        \}/.exec(web);
  const wFnNow = /function pfUbGateNow\(\) \{[\s\S]*?\n        \}/.exec(web);
  const wGate = !!wFn && /if \(b\.textContent !== I18N\.pfStart\) return;/.test(wFn[0]) && /b\.disabled = true;\s*b\.title = I18N\.ubRunLine;/.test(wFn[0]) &&
    /if \(ctrl && !hostOff && pfUbGateNow\(\)\) pfUbGateExec\(ctrl\);/.test(web) && /if \(hostOff\) return "offline";/.test(web);   // 主機停著時頁首那顆是到雲端主機頁,沒有〔啟動下單〕可擋
  // 多帳戶看著一個帳戶(程式稽核 r3 R1;網頁 G3):只擋正在解除的那一個——這邊送的、或它自己的 unbind_after_close 沒停住;全部帳戶與單帳戶照整機
  const wAcct = !!wFnNow && /if \(!id\) return pfUbClosing\(\);/.test(wFnNow[0]) && /return \(!!ubReq && pfUbAcctId === id\) \|\| \(!!u && u\.held !== true\);/.test(wFnNow[0]);
  const dAcct = /TR\.ub\.state === "run" && TR\.ub\.id === a\.id\) \|\| trUbLive\(a\)\);/.test(tradeSrc) && /function trUbLive\(x\) \{ const u = x && x\.unbind_after_close; return !!u && typeof u === "object" && u\.held !== true; \}/.test(tradeSrc)
    && (tradeSrc.match(/\(act === "start" \|\| act === "rekey"\) && trUbGateAcct\(a\)/g) || []).length === 2;   // 帳戶表與頁首那顆;換金鑰也擋
  ok("平倉後解除進行中、看著一個帳戶:兩邊都只擋正在解除的那一個帳戶的〔啟動下單〕(網頁 pfUbGateNow ↔ 電腦版 trUbGateAcct)", wAcct && dAcct, "網頁 " + wAcct + " / 電腦版 " + dAcct);
  const wNoRel = !/I18N\.pfRelease\b/.test(web);
  ok("平倉後解除進行中:兩邊頁首〔啟動下單〕都停用、原因 runLine;兩邊都沒有〔解除暫停〕", dGate && wGate && dNoRel && wNoRel,
    "電腦版停用 " + dGate + "、沒有解除暫停 " + dNoRel + " / 網頁停用 " + wGate + "、沒有解除暫停 " + wNoRel);
  // 關框之後才停住(設計稽核 S3):兩邊在〔解除綁定〕下方都有一行 failTitleN,點了開回平倉失敗那一態
  ok("解除綁定停住時,頁面在〔解除綁定〕下方有「平倉沒有完成」那一行、點了開回 ⑤(兩邊都有)",
    /trEl\("p", "pf-note ub-held"\)[^\n]*t\("tr\.ub\.failTitleN"\)[\s\S]{0,200}addEventListener\("click", \(\) => trUnbind\(a, ubAcct \|\| undefined\)\)/.test(tradeSrc)
    && /el\("p", "ub-held pfs-note"\);\s*const held = el\("button", "pf-link", I18N\.ubFailTitleN\);[\s\S]{0,200}held\.addEventListener\("click", unbindAccount\)/.test(web));
}
// 策略名稱規則(canon notifications §3.1):電腦版 trStratLabel 跑 api tests/check_strategy_names.py 的同一張 CASES,
// TLD 表與 40 字上限跟 api openclaw/strategy_names.py 同一份。api 那棵找不到就 fail
{ const apiDir = process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api");
  const apiTest = path.join(apiDir, "tests", "check_strategy_names.py"), apiRule = path.join(apiDir, "openclaw", "strategy_names.py");
  if (!fs.existsSync(apiTest) || !fs.existsSync(apiRule)) ok("策略名稱:找得到 api 那棵的規則與測資(" + apiTest + ";設 BLAVE_API_DIR)", false);
  else {
    const m = /# CASES_BEGIN\nCASES = json\.loads\(r'''([\s\S]*?)'''\)\n# CASES_END/.exec(fs.readFileSync(apiTest, "utf8")), cases = m ? JSON.parse(m[1]) : [];
    const rule = fs.readFileSync(apiRule, "utf8"), pyTld = /URL_TLDS = \(([\s\S]*?)\)/.exec(rule), pyMax = /^LABEL_MAX = (\d+)$/m.exec(rule);
    const block = desk.slice(desk.indexOf("/* 事件列上的策略名稱"), desk.indexOf("\nfunction trEvStrat("));
    const L = new Function(block.replace(/^const /gm, "var ") + "\nreturn { trStratLabel, TR_LABEL_TLDS, TR_LABEL_MAX };")();
    const bad = cases.filter(([n, c, want]) => (L.trStratLabel(n, c) || "") !== want);
    ok(`策略名稱:電腦版跑 api 的 ${cases.length} 筆測資結果一致`, cases.length > 20 && !bad.length, JSON.stringify(bad.map(([n, c, w]) => [n, w, L.trStratLabel(n, c)])));
    const ms = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), mi = ms.indexOf("function stratLabelClean("), mj = ms.indexOf("\n// 本機 P1 系統通知講到策略", mi);
    const mainClean = mi >= 0 && mj > mi ? new Function(ms.slice(mi, mj) + "\nreturn stratLabelClean;")() : () => "<missing>";
    const badMain = cases.filter(([n, c, want]) => (mainClean(n, c) || "") !== want);
    ok(`策略名稱:主行程(系統通知)跑 api 的 ${cases.length} 筆測資結果一致`, cases.length > 20 && !badMain.length, JSON.stringify(badMain.map(([n, c, w]) => [n, w, mainClean(n, c)])));
    ok("策略名稱:TLD 表與上限跟 api 同一份", !!pyTld && !!pyMax && JSON.stringify([...pyTld[1].matchAll(/"([a-z]+)"/g)].map((x) => x[1])) === JSON.stringify(L.TR_LABEL_TLDS) && Number(pyMax[1]) === L.TR_LABEL_MAX);
  } }
// 側欄策略改名(spec strategy-rename-2026-11-05 §3、§5、§7;參照面 = 電腦版):名稱規則三常數、錯誤碼集合、框下那一行與錯誤碼對應句 zh / en 逐字同。
// 網頁 workspace.html 照電腦版 renderer/stratrename.js 寫成同名常數;網頁還沒落地就紅(不 SKIP)。帶 {c}／{name} 的三句佔位寫法兩邊不同,不比
{ const dSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "stratrename.js"), "utf8");
  for (const re of [/const SRN_NAME_MAX = (\d+);/, /const SRN_NAME_BAD = (\/[^\n]*\/);/]) {
    const d = re.exec(dSrc), w = re.exec(web);
    ok("策略改名 " + re.source.slice(6, 18) + " 兩邊同一份", !!d && !!w && d[1] === w[1], (d && d[1]) + " vs " + (w && w[1]));
  }
  const codes = (src) => { const m = /const SRN_ERR_KEYS = \{([\s\S]*?)\};/.exec(src); return m ? [...m[1].matchAll(/(\w+):/g)].map((x) => x[1]).sort().join(",") : null; };
  ok("策略改名錯誤碼集合兩邊同一份(SRN_ERR_KEYS 的 key)", !!codes(dSrc) && codes(dSrc) === codes(web), codes(dSrc) + " vs " + codes(web));
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    for (const [d, w] of [["strat.rename", "workspace_strat_rename"], ["strat.nameMax", "workspace_strat_name_max"], ["strat.nameWrapped", "workspace_strat_name_wrapped"],
      ["strat.nameDup", "workspace_strat_name_dup"], ["strat.renameGone", "workspace_strat_rename_gone"], ["strat.renameNoLiteral", "workspace_strat_rename_no_literal"],
      ["strat.renameFail", "workspace_strat_rename_fail"], ["strat.renameJob", "workspace_strat_rename_job"]])
      ok(`策略改名 ${lang} 兩邊逐字一致(${d} ↔ ${w})`, typeof dp[d] === "string" && dp[d] === wp[w], d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」");
  }
}
// KOL 推薦碼試用(spec kol-referral-trial-2026-11-23 §8.5):天數旁那顆小標兩邊同一句(zh／en);報價列那句由下面 BB_PAIRS 的 trialRowBoost 比
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok(`KOL 試用小標 ${lang} 兩邊逐字一致(trial.kol.tag ↔ bc_trial_promo_tag)`, typeof dp["trial.kol.tag"] === "string" && dp["trial.kol.tag"] === wp["bc_trial_promo_tag"], dp["trial.kol.tag"] + " vs " + wp["bc_trial_promo_tag"]);
}
// 策略庫綁卡即購買(spec library-buy-with-bind-2026-11-06;設計複審 ⑧、程式稽核 B2):lib.bb.* 與網頁 bc_bindbuy_* 逐字同(zh／en)。
// 網頁 {p} 後面自帶「 TWD」,電腦版 {p} 已含 TWD,比之前把網頁的「{p} TWD」收成「{p}」。列舉:兩邊任一個新鍵沒進配對表或豁免表就紅。
// 「上一筆付款頁還開著」網頁有自己的 bc_bindbuy_open 就比它,還沒有就比共用的 bc_bind_plan_pending(兩條流程講同一個事實)
{ const BB_PAIRS = { ok: "ok", planBtn: "plan_btn", today: "today", trialRow: "trial", after: "after", trialNote: "trial_note", plain: "plain",
    needPlan: "need_plan", due: "due", renew: "renew", gone: "gone", owned: "owned", wallet: "wallet", walletNoAmt: "wallet_noamt", trialOn: "trial_on", failed: "failed", open: "open", rate: "rate",   // 自動儲值那句兩邊都刪了(spec auto-topup-reminder F7、E1,Wei 12-21:策略庫不提自動儲值),配對跟著拿掉
    // 0.1.50 一步開通(spec library-free-data-one-step;設計稽核 review-web-one-step-0150):框 ③-D 的列與末句、結果句、名下有主機;訪客鈕;恢復方案;方案扣款還在確認
    planToday: "plan_today", planRenew: "plan_renew", planTail: "plan_tail", planOk: "plan_ok", planPart: "plan_part", planPartNoAmt: "plan_part_noamt", planFail: "plan_fail",
    planFailNoAmt: "plan_fail_noamt", planActive: "plan_active", hasServer: "has_server", loginBuy: "-bc_mp_login_buy", loginUse: "-bc_mp_login_use",
    // 直接開付款頁的鈕下一行(mockup-23-like-others,Wei 11-09):續扣、試用後續扣
    renewNote: "renew_short", trialRenewNote: "trial_short",
    // KOL 推薦碼試用(spec kol-referral-trial §8.5):加碼那列整句
    trialRowBoost: "trial_boost",
    // 鎖了試用卻沒開成(卡用過／帳號沒資格,web 12381b36f):付第一期框按了先不要之後的結果句,網頁是 bc_cu_lib_need
    cuNeedPlan: "-bc_cu_lib_need",
    // 訪客付費買策略(spec guest-paid-strategy-journey §5.2):〔重新打開付款頁〕、前往付款頁、等付款結果停下那句兩邊同字
    reopen: "reopen", going: "going", expired: "no_result" };
  // 刻意不配對(設計稽核 review-desktop-one-step-0150):〔恢復方案〕電腦版用設定頁的 plan.resumeWeb〔到網站恢復方案〕(離開 app 要講「到網站」),不設 lib.bb.resume
  // 刻意不同(設計複審 ⑧):電腦版付款頁還開著才有的三句與逾時句;網頁回程才有的「確認扣款中…」。
  // KOL 推薦碼試用的讀屏整句(spec kol-referral-trial §8.5):兩邊都是新值在前、「原本 N 天」後綴(設計複審 11-24);電腦版把看得到的整段 aria-hidden、另念一整句,網頁只在原值旁補 bc_trial_promo_was_sr,key 切法不同不逐字比
  // 0.1.50 只有電腦版的情境(spec §7 表面表:web 沒有擋免費要資料策略的牆、沒有框 ②):B 型開通鈕、框 ② 的列、來源句與付款中、訪客安裝鈕與試用句、partial 沒扣那句、
  // 錢包變了那句;扣款還在確認(unsettled:電腦版沒有「重新整理這頁」,寫「稍後再回來看」)。web 第二批補框 ②-D 時,planD、pay、paying、src*、partNoCharge、srcChanged 從這裡移回配對表
  const BB_DESK_ONLY = ["waiting", "waitNote", "planB", "planD", "planTitle", "todayCard", "todayPay", "pay", "paying", "srcCard", "srcCardAny", "srcWallet",
    "srcMixWc", "srcMixWcAny", "srcMixCw", "srcMixCwAny", "partNoCharge", "srcChanged", "loginInstall", "unsettled",
    // B 型直接開付款頁的鈕下「可隨時取消。」:web 沒有 B 型開通(同 planB)
    "cancelNote", "trialRowSr", "trialRowBoostSr"], BB_WEB_ONLY = ["confirming", "desktop_title", "desktop_lede",   // desktop_*:電腦版的單回到網頁時那一頁(稽核 W3),電腦版沒有這一頁
    // 網頁 0.1.51 直接付的鈕與付完結果句:plan_buy 跟電腦版 planD 同義,但鈕字格式各照自己表面(電腦版 en「Start Plan & Buy · {p}」帶中點,網頁不帶),不逐字比;
    // paid(「已付款，這支策略已加到你的帳號。」)電腦版付完直接自動安裝,主鈕換成安裝中,沒有這句
    "plan_buy", "paid",
    // 團隊代付(web 已上):team_t「方案由團隊付款」、team_b 開方案被擋的那句(contact_owner、TEAM_PAID)。電腦版移到 0.1.74 做
    // (Wei 2026-12-07 裁);電腦版做的時候這兩個從這裡拿掉、改進 BB_PAIRS 逐字比
    "team_t", "team_b",
    // wait_long「扣款還在確認…」:網頁整頁回程時多半已付,電腦版等的時候還沒付(用 lib.bb.waitNote),常駐不配對(spec guest-paid §0.5、§5.2)
    "wait_long"];
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const wkey = (w) => (w.charAt(0) === "-" ? w.slice(1) : w === "open" && !("bc_bindbuy_open" in wp) ? "bc_bind_plan_pending" : "bc_bindbuy_" + w);
    const norm = (x) => String(x).replace(/\{p\}(?: | )TWD/g, "{p}");
    const bad = Object.entries(BB_PAIRS).filter(([d, w]) => typeof dp["lib.bb." + d] !== "string" || typeof wp[wkey(w)] !== "string" || dp["lib.bb." + d] !== norm(wp[wkey(w)]));
    // 購買確認框只講錢(canon copy #4 例外):導語兩邊同一句
    ok(`購買確認框導語 ${lang} 兩邊逐字一致(lib.buy.lead ↔ workspace_lib_buy_lead)`, typeof dp["lib.buy.lead"] === "string" && dp["lib.buy.lead"] === wp["workspace_lib_buy_lead"], dp["lib.buy.lead"] + " vs " + wp["workspace_lib_buy_lead"]);
    ok(`綁卡即購買 ${lang} 兩邊逐字一致(${Object.keys(BB_PAIRS).length} 句,含「免費」)`, bad.length === 0 && dp["lib.free"] === wp["bc_mp_free"],
      bad.map(([d, w]) => "lib.bb." + d + "「" + dp["lib.bb." + d] + "」 vs " + wkey(w) + "「" + wp[wkey(w)] + "」").join(";"));
    const dStray = Object.keys(dp).filter((k) => k.startsWith("lib.bb.")).map((k) => k.slice(7)).filter((k) => !(k in BB_PAIRS) && !BB_DESK_ONLY.includes(k));
    const wVals = Object.values(BB_PAIRS), wStray = Object.keys(wp).filter((k) => k.startsWith("bc_bindbuy_")).map((k) => k.slice(11)).filter((k) => !wVals.includes(k) && !BB_WEB_ONLY.includes(k));
    ok(`綁卡即購買 ${lang} 列舉:兩邊每個鍵都在配對表或豁免表`, !dStray.length && !wStray.length, "電腦版多 " + dStray.join(",") + " / 網頁多 " + wStray.join(","));
    // 規格列「Blave 資料」(spec guest-paid §3.3 C、§5.2):標籤、值、說明三句兩邊同字
    const META = { "lib.meta.data": "bc_mp_meta_data", "lib.meta.dataNeed": "bc_mp_meta_data_need", "lib.gloss.data": "bc_mp_gloss_data" };
    const mBad = Object.entries(META).filter(([d, w]) => typeof dp[d] !== "string" || dp[d] !== wp[w]);
    ok(`規格列 Blave 資料 ${lang} 兩邊逐字一致(3 句)`, !mBad.length, mBad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  }
}
// 一鍵購買框(designer purchase-confirm-2026-11-10 A 案;設計稽核 purchase-box-audit-2026-11-10;程式稽核 X1):電腦版 lib.pb.* 與網頁 workspace_lib_buy_* 逐字同(zh／en),
// 網頁少了就紅。佔位符兩邊寫法不同、比之前收成電腦版那種:網頁卡號 {n} → {l};網頁「{p} TWD」→「{p}」(電腦版 {p} 已含 TWD,同綁卡即購買那段)。
// 標題、價格、付款失敗網頁重用策略頁的 bc_mp_*;付款鈕與付款中電腦版重用 lib.bb.pay／paying。
// 刻意不配對:處理中(電腦版 lib.buy.inProgress「稍後再看一次結果」會自己重拉清單;網頁要用戶重新整理,設計稽核第 1 條登記的偏離)。
// 列舉:電腦版每個 lib.pb.* 都要在配對表;網頁 workspace_lib_buy_* 不在配對表的只能是舊兩段框的 cf_title／lead(導語上面另比)
{ const PB_PAIRS = { "lib.pb.title": "bc_mp_confirm_purchase", "lib.pb.price": "bc_mp_price_label", "lib.pb.pay": "workspace_lib_buy_pay_with",
    "lib.pb.wallet": "workspace_lib_buy_wallet", "lib.pb.card": "workspace_lib_buy_card", "lib.pb.cardAny": "workspace_lib_buy_card_any",
    "lib.pb.once": "workspace_lib_buy_once", "lib.pb.changed": "workspace_lib_buy_changed", "lib.pb.doneWallet": "workspace_lib_buy_paid_wallet",
    "lib.pb.doneCard": "workspace_lib_buy_paid_card", "lib.bb.pay": "workspace_lib_buy_ok", "lib.bb.paying": "workspace_lib_buy_paying",
    "lib.buy.failed": "bc_mp_purchase_failed", "lib.pb.negative": "workspace_lib_buy_negative" };
  const PB_WEB_OLD = ["cf_title", "lead"];
  const norm = (w, x) => { let v = String(x).replace(/\{p\}(?: | )TWD/g, "{p}"); if (w === "workspace_lib_buy_card") v = v.replace("{n}", "{l}"); return v; };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(PB_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== norm(w, wp[w]));
    ok(`一鍵購買框 ${lang} 兩邊逐字一致(${Object.keys(PB_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
    const wv = Object.values(PB_PAIRS);
    const dStray = Object.keys(dp).filter((k) => k.startsWith("lib.pb.") && !(k in PB_PAIRS));
    const wStray = Object.keys(wp).filter((k) => k.startsWith("workspace_lib_buy_") && !wv.includes(k) && !PB_WEB_OLD.includes(k.slice(18)));
    ok(`一鍵購買框 ${lang} 列舉:兩邊每個鍵都在配對表或豁免表`, !dStray.length && !wStray.length, "電腦版多 " + dStray.join(",") + " / 網頁多 " + wStray.join(","));
  }
}
// 設定框分類欄熱區(canon navigation.md › modal 內分類欄 › 熱區):視覺 34、鈕距 10、::before 上下各補 5,節距 44;熱區不疊放
// (.set-cats 不寫 isolation、::before 不寫 z-index)、放不下時分類欄自己捲。讀兩邊 CSS 原文:電腦版 app.css 頂層,
// 網頁 workspace.css 頂層＋@media (min-width: 769px);≤768 的分頁列每顆本身就是 44,不比
{ const cssRules = (src) => {
    const s = src.replace(/\/\*[\s\S]*?\*\//g, ""), out = [], stack = []; let start = 0;
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (c === "{") { stack.push(s.slice(start, i).trim()); start = i + 1; }
      else if (c === "}") { const pre = stack.pop(); if (pre && !pre.startsWith("@")) out.push({ at: stack.slice(), sels: pre.split(",").map((x) => x.trim()), body: s.slice(start, i) }); start = i + 1; }
      else if (c === ";" && (!stack.length || stack[stack.length - 1].startsWith("@"))) start = i + 1;
    }
    return out; };
  const declsOf = (rules, sel) => { const o = {};
    for (const r of rules) if (r.sels.includes(sel) && r.at.every((a) => /^@media\s*\(min-width:\s*769px\)$/.test(a)))
      for (const d of r.body.split(";")) { const k = d.indexOf(":"); if (k > 0) o[d.slice(0, k).trim()] = d.slice(k + 1).trim(); }
    return o; };
  // --space-N 兩邊 tokens 都是 Npx
  const px = (v) => { const m = /^var\(--space-(\d+)\)$/.exec(v || "") || /^(-?\d+(?:\.\d+)?)px$/.exec(v || "") || /^(0)$/.exec(v || ""); return m ? +m[1] : NaN; };
  const vert = (v) => { const t = String(v || "").split(/\s+/); return [px(t[0]), px(t.length > 2 ? t[2] : t[0])]; };
  const hit = (src) => { const R = cssRules(src), cats = declsOf(R, ".set-cats"), cat = declsOf(R, ".set-cat"), be = declsOf(R, ".set-cat::before");
    const [pt, pb] = vert(cat.padding), [it, ib] = vert(be.inset), vh = pt + pb + px(cat["line-height"]), gap = px(cats.gap);
    return { vh, gap, padTop: -it, padBottom: -ib, pitch: vh + gap, hitH: vh - it - ib, overflowY: cats["overflow-y"] || null,
      isolation: cats.isolation || null, zIndex: be["z-index"] || null }; };
  const WANT = { vh: 34, gap: 10, padTop: 5, padBottom: 5, pitch: 44, hitH: 44, overflowY: "auto", isolation: null, zIndex: null };
  const dHit = hit(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.css"), "utf8"));
  const wCssPath = path.join(webDir, "app", "static", "css", "agent", "workspace.css"), wHit = fs.existsSync(wCssPath) ? hit(fs.readFileSync(wCssPath, "utf8")) : null;
  ok("設定框分類欄熱區:電腦版 app.css 鈕距 10、::before 上下補 5、節距 44", JSON.stringify(dHit) === JSON.stringify(WANT), JSON.stringify(dHit));
  ok("設定框分類欄熱區:網頁 workspace.css(≥769)與電腦版同值", !!wHit && JSON.stringify(wHit) === JSON.stringify(dHit), wHit ? JSON.stringify(wHit) : "找不到 " + wCssPath); }
/* 模擬帳戶台股現金不夠(spec paper-tw-cash-short §1–§4):失敗句、可用額度、存檔提醒三句、真帳戶台股鎖住那列——zh / en 逐字一致,任一邊找不到也算紅(失敗句比的是去掉開頭 {sym} 、首字大寫之後)。
   tr.paperAvailOver(讀屏「超過」)spec 表上沒有,網頁 key 暫定 workspace_pf_paper_avail_over。
   判斷式兩邊同一條(token insufficient_margin + exchange paper + 現貨、不是台指期／合約;不單靠英文原文):電腦版 trPaperTwCashRow,測資 tests/check_shell_paper_tw_cash_text.js;
   可用額度算法測資 tests/fixtures/paper_cash_cap.json(網頁 pfPaperCap 吃同一份) */
const PAPER_CASH_PAIRS = { "tr.err.paperCash": "workspace_pf_err_paper_cash", "tr.err.paperSell": "workspace_pf_err_paper_sell", "tr.paperAvail": "workspace_pf_paper_avail", "tr.paperAvailTip": "workspace_pf_paper_avail_tip",
  "tr.paperAvailOver": "workspace_pf_paper_avail_over", "tr.cfPaperCashOver": "workspace_pf_cf_paper_cash_over", "tr.cfPaperCashLeft": "workspace_pf_cf_paper_cash_left",
  "tr.cfPaperCashNone": "workspace_pf_cf_paper_cash_none", "tr.pick.twStockSelf": "workspace_pf_pick_tw_stock_self" };
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  // 網頁的 Babel 佔位可能是 %(x)s:換成 {x} 再比。網頁拒單句那一族不帶標的(workspace_pf_err_margin「沒有下單：…」,標的在列上),
  // 電腦版句子自己帶「{sym} 」:失敗句去掉開頭的 {sym} 、首字大寫後比其餘逐字
  const norm = (v) => typeof v === "string" ? v.trim().replace(/%\((\w+)\)s/g, "{$1}").replace(/^\{sym\} /, "").replace(/^[a-z]/, (c) => c.toUpperCase()) : v;
  const bad = Object.entries(PAPER_CASH_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || norm(dp[d]) !== norm(wp[w]));
  ok(`模擬帳戶台股現金不夠的字 ${lang} 兩邊逐字一致(${Object.keys(PAPER_CASH_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 回測「總手續費」標籤(spec uiux-batch1 第 10 項):兩邊逐字同一份。網頁的 .po 走 python-format,字面的 % 寫成 %%,比之前還原;
// 網頁那一格沒有 tooltip,bt.tip.totalFees 不比。第 11 項「模擬怎麼成交？」電腦版在 0.1.53 連接框案一已拿掉、沒有家,不比
{ const PAIRS = { workspace_bt_total_fees: "bt.totalFees" };
  for (const lang of ["zh", "en"]) {
    const w = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    const off = Object.keys(PAIRS).filter((k) => typeof d[PAIRS[k]] !== "string" || !d[PAIRS[k]] || typeof w[k] !== "string" || w[k].replace(/%%/g, "%") !== d[PAIRS[k]]);
    ok("總手續費標籤兩邊同一份(" + lang + ")", off.length === 0, off.map((k) => k + "「" + w[k] + "」 vs " + PAIRS[k] + "「" + d[PAIRS[k]] + "」").join(";"));
  }
  ok("網頁不再有舊的一整句 workspace_cx_paper_how_p(拆成清單後留著就是兩套字)", !/workspace_cx_paper_how_p/.test(web));
}
// 0.1.59 小項(Wei 11-20):優化工具列〔重算權重〕與上次計算時間、存金額被拒 VENUE_SYMBOL 那一句(標的分隔同一份)——zh / en 逐字一致,任一邊找不到也算紅
// 0.1.66 存金額被拒 STALE_BACKTEST 那一句(spec agent-no-synthetic-klines §4.3):zh / en 逐字一致,任一邊找不到也算紅;兩邊都一碼一句、名字換顯示名。
// 0.2.3 機器會自己重跑回測(can_auto_backtest;設計 auto-rebacktest-2026-12-16 §行為 6)時分「還在更新」「被擋下」兩句:三句都對字,
// 兩邊的分法釘成同一條(更新績效中／資料重試中 → running;其餘有狀態、不是有金額 → blocked;沒有判斷函式、不 stale、有金額 → rejected)
{ const SB_PAIRS = { "tr.staleBacktest.rejected": "workspace_pf_rej_stale_backtest", "tr.staleBacktest.running": "workspace_pf_rej_stale_running",
    "tr.staleBacktest.blocked": "workspace_pf_rej_stale_blocked" };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(SB_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || dp[d] !== wp[w]);
    ok(`STALE_BACKTEST 的字 ${lang} 兩邊逐字一致(${Object.keys(SB_PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  }
  ok("STALE_BACKTEST 兩邊都接上:網頁 PF_REJECT_RE 收這個碼、pfRejectText 與電腦版 trRejectSentence 照同一條分三句",
    /PF_REJECT_RE = [^\n]*\|STALE_BACKTEST\)/.test(web)
    && /if \(m\[1\] === "STALE_BACKTEST"\) \{ const af = pfAutoFor\(Date\.now\(\)\), a = af \? af\(m\[2\]\) : null;\s*return tplText\(a && \(a\.k === "wait" \|\| a\.k === "data"\) \? I18N\.pfRejStaleRunning : a && a\.k !== "fund" \? I18N\.pfRejStaleBlocked : I18N\.pfRejStaleBacktest, \{ name: name \}\); \}/.test(web)
    && /if \(rc\.code === "STALE_BACKTEST"\) \{ const af = typeof trAutoFor === "function" \? trAutoFor\(TR, Date\.now\(\)\) : null, a = af && rc\.name \? af\(rc\.name\) : null;\s*return t\(a && \(a\.k === "wait" \|\| a\.k === "data"\) \? "tr\.staleBacktest\.running" : a && a\.k !== "fund" \? "tr\.staleBacktest\.blocked" : "tr\.staleBacktest\.rejected", \{ name \}\); \}/.test(desk));
  ok("存檔被 STALE_BACKTEST 擋:句尾〔請 agent 重跑〕兩邊都只在機器不會自己重跑時接",
    /if \(pfSaveStale && !pfAutoFor\(Date\.now\(\)\)\) \{/.test(web) && /if \(TR\.saveStale && !trAutoFor\(TR, Date\.now\(\)\)\) tx\.append\(/.test(desk)); }
{ const PAIRS = { "mg.why.rerun": "workspace_mg_why_rerun", "mg.lastRun": "workspace_mg_last_calc", "tr.venueSymbol.rejected": "workspace_pf_rej_venue_symbol",
    "tr.venueSymbol.rejectedSpot": "workspace_pf_rej_venue_symbol_spot", "tr.venueSymbol.more": "workspace_pf_rej_venue_symbol_more", "wf.listSep": "workspace_pf_rej_sym_sep" };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
    ok(`0.1.59 重算權重／VENUE_SYMBOL 的字 ${lang} 兩邊逐字一致(${Object.keys(PAIRS).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  }
  ok("VENUE_SYMBOL 兩邊都照原句分合約／現貨、超過五檔接「等 N 檔」那段,不接「…」", /合約\|現貨|\\u5408\\u7d04\|\\u73fe\\u8ca8/.test(web) && /workspace_pf_rej_venue_symbol_more/.test(web) && !/v\[2\] \? "…"/.test(web)
    && /\\u5408\\u7d04\|\\u73fe\\u8ca8/.test(desk) && /t\("tr\.venueSymbol\.more"/.test(desk) && !/venueSymbol[^\n]*\\u2026/.test(desk)); }
// 設定 › 帳號與方案「Blave 餘額」tooltip 第一句(spec host-card-relayout D1 §3.4):跟網頁錢包餘額的 tooltip 逐字同(zh／en),任一邊找不到也算紅
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok(`餘額 tooltip p3.set.balTip ${lang} 跟網頁 bc_plan_wallet_fact 逐字一致`, typeof dp["p3.set.balTip"] === "string" && dp["p3.set.balTip"] === wp["bc_plan_wallet_fact"], dp["p3.set.balTip"] + " vs " + wp["bc_plan_wallet_fact"]);
}
// 綁卡前的自動儲值句(spec auto-topup-reminder-2026-12-19 F11、E5;parity 規則三):電腦版方案框 p3.topupLine 跟網頁綁卡主鈕上方 bc_risk_note 逐字同(zh／en),任一邊找不到也算紅
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok(`綁卡前自動儲值句 p3.topupLine ${lang} 跟網頁 bc_risk_note 逐字一致`, typeof dp["p3.topupLine"] === "string" && dp["p3.topupLine"] === wp["bc_risk_note"], dp["p3.topupLine"] + " vs " + wp["bc_risk_note"]);
}
// 扣款後那一行(spec auto-topup-reminder-2026-12-19 F12、E6;parity 規則三):電腦版 p3.topped／p3.toppedNoCard 跟網頁 AI 額度用完那列的已自動儲值句逐字同(zh／en),任一邊找不到也算紅
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const TOPPED = { "p3.topped": "workspace_ai_topped", "p3.toppedNoCard": "workspace_ai_topped_nocard" };
  const bad = Object.entries(TOPPED).filter(([d, w]) => typeof dp[d] !== "string" || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`扣款後已自動儲值句 ${lang} 兩邊逐字一致(${Object.keys(TOPPED).length} 句)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 0.1.60(稽核 web-0160 列的逐字對照):更新雲端主機直接指令、美股訊號列、現金列、轉出句泡泡、美股狀態詞原因句、已配置徽章、重掃句。
// mg.applyDiffSet、mg.why.alloc、mg.why.pickTitle 上面的設定與合句段已比過。兩處不是逐字:美股拒絕句電腦版多一個 {more}(網頁一次只拒一支),
// 拿掉再比;重掃句網頁走 python-format,字面的 % 寫成 %%,比之前還原。任一邊沒有這個 key 也算紅
const P0160_PAIRS = { "tr.cloud.updRunning": "workspace_pf_rej_upd_running", "up.row.applying": "workspace_upd_applying",
  "up.done.cloud": "workspace_upd_done_cloud", "up.done.cloudRestarted": "workspace_upd_done_restarted", "up.done.paused": "workspace_upd_done_paused",
  "up.done.restartFailed": "workspace_upd_done_restart_failed", "up.done.restartDeferred": "workspace_upd_done_restart_deferred",
  "up.done.failedNone": "workspace_upd_done_failed_none", "up.done.failedPartial": "workspace_upd_done_failed_partial",
  "up.err.noGit": "workspace_upd_err_no_git", "up.done.kucoinSelf": "workspace_upd_done_kucoin_self", "cx.note.kucoinCloud": "workspace_cx_note_kucoin", "tr.ov.evCloseCut": "workspace_ov_ev_close_cut", "tr.ov.evCloseCutNote": "workspace_ov_ev_close_cut_note", "up.cf.ledeBare": "workspace_upd_cf_lede_bare", "up.cf.d3": "workspace_upd_cf_d3",
  "tr.usLockNew": "workspace_pf_us_lock_new", "tr.usLockStored": "workspace_pf_us_lock_stored",
  "tr.usSymbol.rejected": "workspace_pf_rej_us_symbol", "tr.usVenue.rejected": "workspace_pf_rej_us_venue", "tr.acct.cash": "workspace_pf_acct_cash",
  "xp.msgLabel.xq": "workspace_xp_msg_label_xq", "xp.msgLabel.mc": "workspace_xp_msg_label_mc", "xp.msgLabel.pine": "workspace_xp_msg_label_pine",
  "sp.usWhy": "workspace_sp_us_why", "ver.live": "workspace_ver_live", "ver.drift": "workspace_ver_drift",
  "rob.msgRescan": "workspace_rob_msg_rescan", "rob.msgRescan1": "workspace_rob_msg_rescan1" };
const P0160_MORE = ["tr.usSymbol.rejected", "tr.usVenue.rejected"];
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const dv = (k) => (P0160_MORE.includes(k) && typeof dp[k] === "string" && dp[k].split("{more}").length === 2 ? dp[k].replace("{more}", "") : dp[k]);
  const bad = Object.entries(P0160_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || typeof wp[w] !== "string" || dv(d) !== wp[w].replace(/%%/g, "%"));
  ok(`0.1.60 批 ${lang}:${Object.keys(P0160_PAIRS).length} 句兩邊逐字一致(美股拒絕句電腦版恰好一個 {more})`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 試用綁卡沒開成(卡用過／帳號沒資格;web 12381b36f 的付第一期框,mockup card-used-modal-2026-11-24):電腦版聊天那一行講原因＋〔開通方案〕開 888 方案框;策略庫綁卡即購買那條開同一個框、標題講原因。
// 原因句與鈕字跟網頁同一句;名下有主機的人(只開 888 階會被 HAS_SERVER 拒)兩邊都叫人到網站雲端主機頁繼續主機。
// p3.a.hasServer 只比 zh:網頁 en 引的是網頁鈕名「Resume Server」,電腦版 en 用語表機器一律叫 cloud machine(check_shell_plan_v3 M7／M8),不引鈕名
const CU_PAIRS = { "p3.w.trialCardUsed": "bc_trial_card_used", "p3.w.trialNoElig": "bc_trial_no_elig", "p3.w.cuPlan": "bc_plan_activate_btn", "p3.a.goCloud": "bc_plan_go_start", "p3.a.hasServer": "bc_ps_has_server",
  // 策略庫綁卡即購買試用沒開成:框標題兩態、框頂那句、按了先不要之後的結果句
  "p3.cu.tCard": "bc_cu_t_card", "p3.cu.tAcct": "bc_cu_t_acct", "p3.cu.lib": "bc_cu_lib" };
const CU_ZH_ONLY = ["p3.a.hasServer"];
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const bad = Object.entries(CU_PAIRS).filter(([d]) => lang === "zh" || !CU_ZH_ONLY.includes(d)).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || typeof wp[w] !== "string" || dp[d] !== wp[w]);
  ok(`試用沒開成那一行與繼續主機 ${lang} 兩邊逐字一致`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
}
// 金額的幣別(spec display-ccy-consistency §9):優化分頁投入資金的單位控件讀屏名稱、存檔的幣被改讀時〔套用金額〕停用的原因句,zh／en 逐字一致
{ const DCCY_PAIRS = { "mg.fundUnit": "workspace_mps_fund_unit", "mg.unitReread": "workspace_mps_unit_reread" };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const bad = Object.entries(DCCY_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || typeof wp[w] !== "string" || dp[d] !== wp[w]);
    ok(`金額的幣別兩句 ${lang} 兩邊逐字一致(單位控件名稱、改讀停用原因)`, bad.length === 0, bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  } }
// 外匯策略「只能回測」的原因句(電腦版 sp.fxWhy ↔ 網頁 workspace_sp_fx_why):zh／en 逐字一致
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  ok(`外匯原因句 ${lang} 兩邊逐字一致(sp.fxWhy ↔ workspace_sp_fx_why)`, !!dp["sp.fxWhy"] && dp["sp.fxWhy"] === wp["workspace_sp_fx_why"],
    "電腦版「" + dp["sp.fxWhy"] + "」 vs 網頁「" + wp["workspace_sp_fx_why"] + "」");
}
// 策略的外幣售價(Wei 11-30):電腦版 libWalletPrice(列表、鈕、錢包付的框、付完那句共用)跟網頁 library_rules.js amount(…, true) 同一個數。
// 兩邊各自照自己的匯率設定(電腦版 lib.fxRate／lib.currency、網頁 bc_currency_rate／bc_currency)跑同一組 TWD 售價
{ let BLm = null; try { globalThis.window = globalThis; const rp = path.join(webDir, "app", "static", "js", "library_rules.js"); delete require.cache[require.resolve(rp)]; require(rp); BLm = globalThis.BlaveLibrary; } catch (_) { BLm = null; }
  const vmm = require("vm"), R2 = path.join(__dirname, "..", "shell", "renderer"), libSrc = fs.readFileSync(path.join(R2, "library.js"), "utf8");
  const cutF = (src, n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } return ""; };
  const C = { document: { documentElement: {} } }; vmm.createContext(C);
  vmm.runInContext(fs.readFileSync(path.join(R2, "strings.js"), "utf8").replace(/^const /gm, "var ") + "\n" + fs.readFileSync(path.join(R2, "i18n.js"), "utf8").replace(/^let /gm, "var ") + "\n" + cutF(libSrc, "libWalletPrice") + "\nsetLang('en');", C);
  const wpEn = poMap(path.join(webDir, "app", "translations", "en", "LC_MESSAGES", "messages.po")), wRate = Number(wpEn.bc_currency_rate), wCcy = wpEn.bc_currency;
  const N = [100, 300, 500, 150.5], rows = N.map((n) => [n, vmm.runInContext("libWalletPrice(" + n + ")", C), BLm ? BLm.amount(n, wRate, "en", true) + " " + wCcy : null]);
  ok("策略外幣售價 en 兩邊同一個數(100／300／500／150.5 TWD;網頁 library_rules amount 進位版 vs 電腦版 libWalletPrice)", !!BLm && typeof BLm.amount === "function" && wRate > 0 && rows.every(([, d, w]) => d === w),
    rows.map(([n, d, w]) => n + ": " + d + " vs " + w).join(";")); }
// 保證金不夠的槓桿提示(designer leverage-hint-2026-12-02;網頁 c7e07b5f5／b9c500b87):五句字串、門檻常數、加密所範圍、句 4 的判斷兩邊一樣。
// 句 1 電腦版多一個「{sym} 」前綴(en 去掉後首字大寫);其餘四句逐字一致
{ const LEV_PAIRS = { "tr.err.marginLev": "workspace_pf_err_margin_lev", "po.marginShort": "workspace_pf_err_margin_short", "po.marginShortLast": "workspace_pf_err_margin_short_last",
    "tr.lev.fact": "workspace_pf_lev_fact", "tr.lev.fix": "workspace_pf_lev_fix" };
  for (const lang of ["zh", "en"]) {
    const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
    const norm = (d, v) => (d === "tr.err.marginLev" && typeof v === "string" && v.indexOf("{sym} ") === 0 ? v.slice(6).replace(/^[a-z]/, (c) => c.toUpperCase()) : v);
    const bad = Object.entries(LEV_PAIRS).filter(([d, w]) => typeof dp[d] !== "string" || !dp[d] || norm(d, dp[d]) !== wp[w]);
    ok(`槓桿提示五句 ${lang} 兩邊一致(句 1 電腦版多 {sym} 前綴)`, bad.length === 0 && /^\{sym\} /.test(dp["tr.err.marginLev"] || ""),
      bad.map(([d, w]) => d + "「" + dp[d] + "」 vs " + w + "「" + wp[w] + "」").join(";"));
  }
  const dMin = /^const TR_LEV_HINT_MIN = (\d+(?:\.\d+)?);/m.exec(desk), wMin = /const LEV_HINT_MIN = (\d+(?:\.\d+)?);/.exec(web);
  ok("槓桿提示門檻兩邊同值(TR_LEV_HINT_MIN ↔ LEV_HINT_MIN)", !!dMin && !!wMin && dMin[1] === wMin[1], (dMin && dMin[1]) + " vs " + (wMin && wMin[1]));
  /* 加密所範圍:電腦版 trVenueKind === "crypto" = CX_VENUES 的鍵;網頁 pfLevCrypto = group crypto 且不是自訂(含 hidden 條目)。
     hidden 那幾家(kraken 等)沒有 lib/order_*.py、下不了單,不會有保證金拒單——比「下得了單的加密所」兩邊同一份,且含 bitunix */
  const dIds = cx ? [...cx[1].matchAll(/(\w+): \{([^}]*)\}/g)].map((m) => m[1]) : [];
  /* Hyperliquid 在閘門打開時才加進 CX_VENUES(HL_ON),照幣別那條算進來。預期是「兩邊都有」:lib/order_hyperliquid.py(int/026-hl)與
     網頁那條(feat/026-hl-web)都進整合之後才綠;lib 不在這棵樹上時兩邊都不算它 */
  if (/^if \(HL_ON\) \{ CX_VENUES\[HYPERLIQUID\] = /m.test(desk) && fs.existsSync(path.join(__dirname, "..", "lib", "order_hyperliquid.py"))) dIds.push("hyperliquid");
  dIds.sort();
  const wCrypto = wa >= 0 && wb > wa ? [...web.slice(wa, wb).matchAll(/\{\s*id: "(\w+)", group: "crypto"([^{}]*)\}/g)].filter((m) => !/custom: true/.test(m[2])).map((m) => m[1]) : [];
  // lib 進了樹但閘門還關著的下不了單,兩邊都不算;開的那一天兩邊都要有
  const shut = (id) => { const m = require("../shell/cloudcmd.js")[id.toUpperCase() + "_VERIFIED_MODES"]; return Array.isArray(m) && !m.length; };
  const orderable = (id) => fs.existsSync(path.join(__dirname, "..", "lib", "order_" + id + ".py")) && !shut(id);
  const wTradable = wCrypto.filter(orderable).sort();
  ok("槓桿提示的加密所範圍兩邊同一份(下得了單的那幾家,含 bitunix、coinw、kucoin)", dIds.length >= 8 && dIds.includes("bitunix") && dIds.includes("coinw") && dIds.includes("kucoin") && JSON.stringify(dIds) === JSON.stringify(wTradable) && dIds.every(orderable),
    JSON.stringify(dIds) + " vs " + JSON.stringify(wTradable));
  // 句 4 的判斷:兩邊的真函式各自跑同一組案例(交易所認法與顯示名各給同一份樁),結果要一樣;門檻比畫出來的兩位小數(1.996 出、1.994 不出)
  const vmm = require("vm"), cutW = (src, n) => { const i = src.indexOf("function " + n + "("); if (i < 0) return ""; let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } return ""; };
  const CRYPTO = ["okx", "binance", "bitunix"], label = (id) => id.toUpperCase();
  const W = { venueLabel: label, pfLevCrypto: (id) => CRYPTO.includes(id), isFinite, Math, String }, D = { trVenueLabel: label, trVenueKind: (id) => (CRYPTO.includes(id) ? "crypto" : id === "paper" ? "paper" : "tw"), Array, isFinite, Math, String };
  vmm.createContext(W); vmm.createContext(D);
  const wSrc = cutW(web, "pfLevFact"), dSrc = cutW(desk, "trLevFact");
  vmm.runInContext("var LEV_HINT_MIN = " + (wMin ? wMin[1] : "NaN") + ";\n" + wSrc, W);
  vmm.runInContext("var TR_LEV_HINT_MIN = " + (dMin ? dMin[1] : "NaN") + ";\n" + dSrc, D);
  const sw = [{ market: "swap", sym: "BTCUSDT" }, { market: "swap", sym: "ETHUSDT" }];
  const CASES = [["乾淨 17 倍", ["okx"], sw, 17], ["1.2 倍", ["okx"], sw, 1.2], ["剛好 2.00", ["okx"], sw, 2], ["1.996(畫 2.00)", ["okx"], sw, 1.996], ["1.994(畫 1.99)", ["okx"], sw, 1.994],
    ["Bitunix 乾淨 3 倍", ["bitunix"], sw, 3], ["有現貨列", ["okx"], [sw[0], { market: "spot", sym: "BTCUSDT" }], 17], ["列帶 @spot", ["okx"], [{ market: "swap", sym: "BTCUSDT@spot" }], 17],
    ["有列還沒狀態", ["okx"], [sw[0], { market: null, sym: "X" }], 17], ["綁兩家加密所", ["binance", "okx"], sw, 17], ["群益＋OKX", ["capital", "okx"], sw, 17], ["模擬＋OKX", ["okx", "paper"], sw, 17],
    ["只綁模擬", ["paper"], sw, 17], ["倍數讀不到", ["okx"], sw, null], ["沒有列", ["okx"], [], 17]];
  const res = CASES.map(([n, ids, rows, x]) => [n, JSON.stringify(vmm.runInContext("pfLevFact(" + JSON.stringify(ids) + ", " + JSON.stringify(ids[0]) + ", " + JSON.stringify(rows) + ", " + JSON.stringify(x) + ")", W)),
    JSON.stringify(vmm.runInContext("trLevFact(" + JSON.stringify(ids) + ", " + JSON.stringify(rows) + ", " + JSON.stringify(x) + ")", D))]);
  const hit = Object.fromEntries(res.map(([n, , d]) => [n, d !== "null"]));
  ok("句 4 的判斷兩邊真函式同一組結果(" + CASES.length + " 案)", !!wSrc && !!dSrc && res.every(([, w, d]) => w === d), res.filter(([, w, d]) => w !== d).map(([n, w, d]) => n + ": " + w + " vs " + d).join(";"));
  ok("句 4 案例本身:乾淨 17 倍、剛好 2、1.996、Bitunix 出;1.2、1.994、現貨、沒狀態、兩家、混券商、混模擬、讀不到都不出",
    hit["乾淨 17 倍"] && hit["剛好 2.00"] && hit["1.996(畫 2.00)"] && hit["Bitunix 乾淨 3 倍"] && !hit["1.2 倍"] && !hit["1.994(畫 1.99)"] && !hit["有現貨列"] && !hit["列帶 @spot"]
      && !hit["有列還沒狀態"] && !hit["綁兩家加密所"] && !hit["群益＋OKX"] && !hit["模擬＋OKX"] && !hit["只綁模擬"] && !hit["倍數讀不到"] && !hit["沒有列"]);
  // 合約列的判斷兩邊同一條(句 1 的標的那一半)
  const SYMS = ["BTCUSDT", "BTCUSDT@spot", "btc-usdt", "2330", "6488.TWO", "TXF", "MXFL6", "TMF", "", null, "AAPLUSDT", "ETH-USDT-SWAP"];
  vmm.runInContext(cutW(web, "pfLevContractSym"), W); vmm.runInContext(cutW(desk, "trLevContractSym"), D);
  const symBad = SYMS.filter((x) => vmm.runInContext("pfLevContractSym(" + JSON.stringify(x) + ")", W) !== vmm.runInContext("trLevContractSym(" + JSON.stringify(x) + ")", D));
  ok("合約列的判斷兩邊同一條(" + SYMS.length + " 個標的)", symBad.length === 0 && vmm.runInContext('trLevContractSym("BTCUSDT") && !trLevContractSym("2330") && !trLevContractSym("TXF") && !trLevContractSym("ETHUSDT@spot")', D), JSON.stringify(symBad)); }
{ // 等待的時機(spec loader-2026-12-11 §七;canon › Loading › 時機):電腦版 app.js RP_WAIT_DELAY_MS／RP_WAIT_MIN_MS(waitBegin 等沿用)對網頁 static/js/wait.js
  const waitJs = path.join(webDir, "app", "static", "js", "wait.js"), wSrc = fs.existsSync(waitJs) ? fs.readFileSync(waitJs, "utf8") : "";
  const dm = /^const RP_WAIT_DELAY_MS = (\d+), RP_WAIT_MIN_MS = (\d+);$/m.exec(appSrc), wd = /^var BLAVE_WAIT_DELAY = (\d+);/m.exec(wSrc), wm = /^var BLAVE_WAIT_MIN_HOLD = (\d+);/m.exec(wSrc);
  ok("等待時機兩邊同一份:200ms 才出、出了留 300ms(電腦版 RP_WAIT_* ＝ 網頁 BLAVE_WAIT_DELAY／BLAVE_WAIT_MIN_HOLD)", !!dm && !!wd && !!wm && dm[1] === wd[1] && dm[2] === wm[1] && dm[1] === "200" && dm[2] === "300",
    JSON.stringify([dm && dm.slice(1), wd && wd[1], wm && wm[1]])); }
// 總覽手動調整出入金(spec overview-perf-and-flows-2026-12-16 D-7 末段、B-10;P1-3):兩邊同一份的三張表——錯誤碼對句、unmarkable_reason 對句、
// flows[].type／source 對字——電腦版先寫在 trade.js 純邏輯段(TR_FLOW_ERR／TR_FLOW_ERR_ADD／TR_FLOW_ERR_LOCAL／TR_FLOW_WHY／TR_FLOW_TYPE／TR_FLOW_SRC)。
// 這裡先比 api openclaw/flow_marks.py 有沒有漏碼:寫入端會回的每個 422 碼都要有句子、會給的每個 unmarkable_reason 都要有原因句(api 還沒上就紅,出貨順序 api 先)。
// web 工作頁那一半落地後,在這一段補「兩邊逐列相同」的比對
{ const apiFm = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "flow_marks.py");
  if (!fs.existsSync(apiFm)) ok("出入金:找得到 api openclaw/flow_marks.py(" + apiFm + ";設 BLAVE_API_DIR)", false);
  else {
    const fm = fs.readFileSync(apiFm, "utf8"), table = (name) => { const m = new RegExp("^const " + name + " = \\{([^}]*)\\};", "m").exec(desk); return m ? [...m[1].matchAll(/(\w+): "([^"]+)"/g)].map((x) => x[1]) : null; };
    const st = /^STATUS = \{([\s\S]*?)\n\}/m.exec(fm), codes422 = st ? [...st[1].matchAll(/"([A-Z_]+)": 422/g)].map((x) => x[1]) : [];
    const rc = /^_REASON_CODE = \{([\s\S]*?)\}/m.exec(fm), reasons = rc ? [...rc[1].matchAll(/"([a-z_]+)":/g)].map((x) => x[1]).concat(/"other_venue"/.test(fm) ? ["other_venue"] : []) : [];
    const err = table("TR_FLOW_ERR"), why = table("TR_FLOW_WHY"), typ = table("TR_FLOW_TYPE"), src = table("TR_FLOW_SRC");
    ok("出入金:api 寫入端會回的每個 422 碼,電腦版錯誤碼表都有句子(" + codes422.length + " 個)", codes422.length >= 10 && !!err && codes422.every((c) => err.includes(c)), JSON.stringify([codes422, err]));
    ok("出入金:api 會給的每個 unmarkable_reason(六種),電腦版原因表都有、沒有多的", reasons.length === 6 && !!why && JSON.stringify(reasons.slice().sort()) === JSON.stringify(why.slice().sort()), JSON.stringify([reasons, why]));
    ok("出入金:type 四個(另有 api 的 unknown 畫成「資金異動」)、source 三個都在 api 的回應裡", !!typ && !!src && typ.every((x) => fm.includes('"' + x + '"')) && src.every((x) => fm.includes('"' + x + '"')) && /"unknown"/.test(fm)); } }
/* 總覽改版兩邊同一份的字(spec overview-perf-and-flows C-10、D-7;P1-3):電腦版 trade.js 的 TR_FLOW_* 常數表 ↔ 網頁 workspace.html 的 OV_FL_*,
   逐鍵對到 zh／en 逐字相同(網頁的值是 I18N 鍵 → msgid → .po;電腦版是 strings 的 key → shell/i18n .po);A 部共用字(六格、更多指標、回撤、月報酬)
   與出入金的其餘字樣照下面兩張配對表逐一比(單複數兩句都比:「已 N 天」「N 天」)。不比的:版面、埋點名(canon cross-surface-parity 規則三) */
{ const poAll = (file) => { const o = {}; if (!fs.existsSync(file)) return o; const src = fs.readFileSync(file, "utf8");
    for (const m of src.matchAll(/^msgid "((?:[^"\\]|\\.)+)"\nmsgstr ((?:"(?:[^"\\]|\\.)*"(?:\n|$))+)/gm)) o[JSON.parse('"' + m[1] + '"')] = m[2].trim().split("\n").map((x) => JSON.parse(x)).join("");
    return o; };
  const DP = { zh: poAll(path.join(__dirname, "..", "shell", "i18n", "zh.po")), en: poAll(path.join(__dirname, "..", "shell", "i18n", "en.po")) };
  const WP = { zh: poAll(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po")), en: poAll(path.join(webDir, "app", "translations", "en", "LC_MESSAGES", "messages.po")) };
  // 網頁 I18N:鍵 → msgid(兩種寫法:"{{ _('id') }}" 與 {{ _('id') | tojson }});ovPerfReason／ovPerfVolEstReason 是巢狀表,另外收
  const wI18N = {}; for (const m of web.matchAll(/^\s+(\w+): (?:"\{\{ _\('([^']+)'\) \}\}"|\{\{ _\('([^']+)'\) \| tojson \}\}),?$/gm)) if (!(m[1] in wI18N)) wI18N[m[1]] = m[2] || m[3];
  const nested = (name) => { const a = web.indexOf("          " + name + ": {"); if (a < 0) return null; const b = web.indexOf("\n          },", a); const o = {};
    for (const m of web.slice(a, b).matchAll(/(\w+):\s*(?:"\{\{ _\('([^']+)'\) \}\}"|\{\{ _\('([^']+)'\) \| tojson \}\})/g)) o[m[1]] = m[2] || m[3]; return o; };
  const deskTbl = (name) => { const m = new RegExp("^const " + name + " = (\\{[^}]*\\}|\"[^\"]+\");", "m").exec(desk); if (!m) return null; return m[1][0] === '"' ? JSON.parse(m[1]) : Object.fromEntries([...m[1].matchAll(/(\w+): "([^"]+)"/g)].map((x) => [x[1], x[2]])); };
  const webTbl = (name) => { const m = new RegExp("const " + name + " = (\\{[^}]*\\}|\"[^\"]+\");").exec(web); if (!m) return null; return m[1][0] === '"' ? JSON.parse(m[1]) : Object.fromEntries([...m[1].matchAll(/(\w+): "([^"]+)"/g)].map((x) => [x[1], x[2]])); };
  const same = (dk, wid) => ["zh", "en"].map((l) => (DP[l][dk] != null && WP[l][wid] != null && DP[l][dk] === WP[l][wid] ? null : l + " " + dk + "=" + JSON.stringify(DP[l][dk]) + " vs " + wid + "=" + JSON.stringify(WP[l][wid]))).filter(Boolean);
  const pairTbl = (dn, wn, extra) => {
    const d = deskTbl(dn), w = webTbl(wn); if (!d || !w) return ["找不到 " + (d ? wn : dn)];
    const bad = []; if (typeof d !== typeof w || (typeof d === "object" && JSON.stringify(Object.keys(d).sort()) !== JSON.stringify(Object.keys(w).sort()))) bad.push("鍵不同 " + JSON.stringify([d, w]));
    const rows = typeof d === "string" ? [[d, w]] : Object.keys(d).filter((k) => k in w).map((k) => [d[k], w[k]]);
    for (const [dk, wk] of rows.concat(extra || [])) bad.push(...(wI18N[wk] ? same(dk, wI18N[wk]) : ["網頁 I18N 沒有 " + wk]));
    return bad; };
  [["TR_FLOW_ERR", "OV_FL_ERR"], ["TR_FLOW_ERR_ADD", "OV_FL_ERR_ADD"], ["TR_FLOW_ERR_LOCAL", "OV_FL_ERR_LOCAL"], ["TR_FLOW_ERR_FAIL", "OV_FL_ERR_FAIL"], ["TR_FLOW_WHY", "OV_FL_WHY"], ["TR_FLOW_SRC", "OV_FL_SRC"]]
    .forEach(([dn, wn]) => { const bad = pairTbl(dn, wn); ok("出入金:" + dn + " ↔ " + wn + " 逐鍵 zh／en 逐字相同", !bad.length, bad.join(" | ")); });
  { const bad = pairTbl("TR_FLOW_TYPE", "OV_FL_TYPE", [["tr.fl.mk.jump", "ovFlMove"]]);
    ok("出入金:TR_FLOW_TYPE ↔ OV_FL_TYPE 逐鍵相同;表外的 type(api 的 unknown)兩邊都退成「資金異動」(tr.fl.mk.jump ↔ ovFlMove)", !bad.length && /"tr\.fl\.mk\.jump"/.test(desk) && /: "ovFlMove"/.test(web), bad.join(" | ")); }
  [["TR_PERF_REASON", "ovPerfReason"], ["TR_PERF_VOL_EST", "ovPerfVolEstReason"]].forEach(([dn, wn]) => {
    const m = new RegExp("^const " + dn + " = \\{([\\s\\S]*?)\\};", "m").exec(desk), d = m ? Object.fromEntries([...m[1].matchAll(/(\w+): "([^"]+)"/g)].map((x) => [x[1], x[2]])) : null, w = nested(wn);
    const bad = !d || !w ? ["找不到"] : JSON.stringify(Object.keys(d).sort()) !== JSON.stringify(Object.keys(w).sort()) ? ["鍵不同 " + JSON.stringify([Object.keys(d), Object.keys(w)])] : Object.keys(d).flatMap((k) => same(d[k], w[k]));
    ok("組合績效:" + dn + " ↔ " + wn + " 逐鍵 zh／en 逐字相同(含 0.2.4 新的三個原因碼)", !bad.length, bad.join(" | ")); });
  const A = { "tr.ov.perf.label": "ovPerfLabel", "tr.ov.perf.gating": "ovPerfGating", "tr.ov.perf.cum": "ovPerfCum", "tr.ov.perf.cumTip": "ovPerfCumTip", "tr.ov.perf.excluded": "ovPerfCumExcl",
    "tr.ov.perf.dd": "ovPerfDd", "tr.ov.perf.ddTipOk": "ovPerfDdTipOk", "tr.ov.perf.ddTipGating": "ovPerfDdTipGating", "tr.ov.perf.curDd": "ovPerfCurDd", "tr.ov.perf.curDdTip": "ovPerfCurDdTip", "tr.ov.perf.ddSince": "ovPerfDaysAgo", "tr.ov.perf.ddSinceOne": "ovPerfDaysAgoOne", "tr.ov.perf.days": "ovPerfDays", "tr.ov.perf.daysOne": "ovPerfDaysOne",
    "tr.ov.perf.ann": "ovPerfAnn", "tr.ov.perf.annTipOk": "ovPerfAnnTipOk", "tr.ov.perf.annTipGating": "ovPerfAnnTipGating", "tr.ov.perf.window": "ovPerfWindow",
    "tr.ov.perf.vol": "ovPerfVol", "tr.ov.perf.volTipOk": "ovPerfVolTipOk", "tr.ov.perf.volTipGating": "ovPerfVolTipGating", "tr.ov.perf.volTipEstHours": "ovPerfVolTipEstHours", "tr.ov.perf.volTipEstDays": "ovPerfVolTipEstDays",
    "tr.ov.perf.sharpe": "ovPerfSharpe", "tr.ov.perf.sharpeTipOk": "ovPerfSharpeTipOk", "tr.ov.perf.sharpeTipGating": "ovPerfSharpeTipGating", "tr.ov.perf.trades": "ovPerfTrades", "tr.ov.perf.tradesTip": "ovPerfTradesTip",
    "tr.ov.perf.win": "ovPerfWin", "tr.ov.perf.winTip": "ovPerfWinTip", "tr.ov.perf.winSub": "ovPerfWinSub", "tr.ov.perf.more": "ovPerfMore", "tr.ov.perf.sortino": "ovPerfSortino", "tr.ov.perf.sortinoTip": "ovPerfSortinoTip",
    "tr.ov.perf.calmar": "ovPerfCalmar", "tr.ov.perf.calmarTip": "ovPerfCalmarTip", "tr.ov.perf.longest": "ovPerfLongest", "tr.ov.perf.longestTip": "ovPerfLongestTip", "tr.ov.perf.best": "ovPerfBest", "tr.ov.perf.worst": "ovPerfWorst",
    "tr.ov.perf.dayTip": "ovPerfDayTip", "tr.ov.perf.need7": "ovPerfTip7d", "tr.ov.perf.accum": "ovPerfTipWait", "tr.ov.perf.noPnlDay": "ovPerfDayNone",
    "tr.ov.dd": "ovDdName", "tr.ov.ddRow": "ovDdRow", "tr.ov.ddAria": "ovDdAria", "tr.ov.mon": "ovMonLabel", "tr.ov.monTip": "ovMonTip", "tr.ov.monYear": "ovMonYear", "tr.ov.monAria": "ovMonAria", "tr.ov.monAriaYear": "ovMonAriaYear",
    "tr.ov.now": "ovNow", "tr.ov.emptyBaseline": "ovEmptyBaseline", "tr.ov.recTipCloud": "ovEmptyGuide" };
  const MG = { "mg.single": "mgSingle", "mg.beatsNone": "mgBeatsNone" };
  const FL = { "tr.fl.title": "ovFlTitle", "tr.fl.count": "ovFlCount", "tr.fl.countOne": "ovFlCountOne", "tr.fl.net": "ovFlNet", "tr.fl.col.day": "ovFlHDate", "tr.fl.dayTip": "ovFlHDateTip", "tr.fl.col.acct": "ovFlHAcct",
    "tr.fl.col.type": "ovFlHType", "tr.fl.col.amt": "ovFlHAmt", "tr.fl.col.src": "ovFlHSrc", "tr.fl.edit": "ovFlEdit", "tr.fl.editAria": "ovFlEditAria", "tr.fl.dayPick": "ovFlPickAria", "tr.fl.total": "ovFlTotal",
    "tr.fl.add": "ovFlAdd", "tr.fl.addAria": "ovFlAddAria", "tr.fl.notFlowBtn": "ovFlNotBtn", "tr.fl.doneNot": "ovFlDoneNot", "tr.fl.factIn": "ovFlFactIn", "tr.fl.factOut": "ovFlFactOut", "tr.fl.factJump": "ovFlFactMove",
    "tr.fl.pendingNote": "ovFlWhyPending", "tr.fl.changed": "ovFlWhyChanged", "tr.fl.amtTip": "ovFlAmtTip", "tr.fl.dateTip": "ovFlDateTip", "tr.fl.jump": "ovFlFactJump", "tr.fl.hoverJump": "ovFlJump",
    "tr.fl.amtIn": "ovFlAmtIn", "tr.fl.amtOut": "ovFlAmtOut", "tr.fl.pv": "ovFlPv", "tr.fl.doIn": "ovFlDoIn", "tr.fl.doOut": "ovFlDoOut", "tr.fl.doneIn": "ovFlDoneIn", "tr.fl.doneOut": "ovFlDoneOut",
    "tr.fl.undo": "ovFlUndo", "tr.fl.cancel": "ovFlCancel", "tr.fl.close": "ovFlClose", "tr.fl.pending": "ovFlPending", "tr.fl.noEffect": "ovFlVoid", "tr.fl.src.manual": "ovFlManual" };
  [["組合績效(A 部共用字:workspace_ov_perf_*／_dd_*／_mon_*)", A], ["出入金(其餘字樣)", FL], ["組合優化:選兩支以上、沒有隨機對比(spec empty-no-sentences §4)", MG]].forEach(([name, map]) => {
    const bad = Object.entries(map).flatMap(([dk, wk]) => (wI18N[wk] ? same(dk, wI18N[wk]) : ["網頁 I18N 沒有 " + wk]));
    ok(name + " " + Object.keys(map).length + " 對 zh／en 逐字相同", !bad.length, bad.join(" | ")); });
  // 紀錄還不到兩筆時怎麼畫(spec empty-no-sentences §1–§2):trOvPlan ↔ ovPlan 每一種輸入都要同一個結論
  const plan = (code, name) => { const i = code.indexOf("function " + name + "("); if (i < 0) return null;
    let d = 0, k = code.indexOf("{", i); do { if (code[k] === "{") d++; else if (code[k] === "}") d--; k++; } while (d); return new Function("return (" + code.slice(i, k) + ")")(); };
  const dp = plan(desk, "trOvPlan"), wp = plan(web, "ovPlan"), diff = []; let seen = 0;
  if (dp && wp) for (const total of [null, 0, 1, 2, 9]) for (const n of [0, 1, 2]) for (let b = 0; b < 32; b++) {
    const q = { total, n, now: !!(b & 1), loaded: !!(b & 2), err: !!(b & 4), z: !!(b & 8), other: !!(b & 16) }; seen++;
    const x = dp(q), y = wp(q); if (!!x.hide !== !!y.hide || x.few !== y.few || x.draw !== y.draw) diff.push(JSON.stringify([q, x, y])); }
  ok("組合績效照紀錄筆數怎麼畫:trOvPlan ↔ ovPlan 每一種輸入同一個結論", seen === 480 && !diff.length, dp && wp ? diff.slice(0, 3).join(" | ") : "找不到 " + (dp ? "ovPlan" : "trOvPlan")); }

/* 多帳戶 F 批(spec desktop-multi-account-2026-12-17 §2.1、§9 MACCT_PAIRS):參照面是網頁工作頁。
   函式輸入對照:trMulti ↔ pfMultiRaw、trAcctState ↔ pfAcctState、trAcctWholeLifts ↔ pfAcctWholeLifts,兩邊各餵同一組回報比結果(比照 annualReturn)。
   永豐兩條(開通中、登入停了)各用自己表面的開通狀態,電腦版的永豐驗證過才開(spec §1),不進對照輸入。
   狀態詞:TR_ACCT_WORD_KEY 每一個詞 ↔ 網頁 PF_ACCT_WORD 的 I18N 鍵,zh／en 逐字相同。
   spec multi-account-manage §0(H1 整機啟動留著誰、H3 新增到第一次心跳、H4 加開帳戶看自己的心跳;稽核 N-1):兩邊各自從原文切出來,
   餵同一份輸入(HF 表),各自跟預期比——一邊沒跟上只紅那一邊。網頁那半照名字往下收它呼叫到的 pf*／PF_* (closure),新 helper 不用在這裡登記 */
{ const cutD = (n) => { const i = desk.indexOf("function " + n + "("); if (i < 0) return ""; let d = 0; for (let k = desk.indexOf("{", desk.indexOf(")", i)); k < desk.length; k++) { if (desk[k] === "{") d++; else if (desk[k] === "}" && --d === 0) return desk.slice(i, k + 1); } return ""; };
  const cutW = (n) => { const i = web.indexOf("        function " + n + "("); return i < 0 ? "" : web.slice(i, web.indexOf("\n        }\n", i) + 10); };
  const constD = (n) => (new RegExp("^const " + n + " = [^\\n]*;", "m").exec(desk) || [""])[0], constW = (n) => ((new RegExp("const " + n + " = [^\\n]*;").exec(web) || [""])[0]).replace(/\s*\/\/.*$/, "");
  // 電腦版:整段純邏輯區(trAcctState 與它叫到的 helper 都在裡面)＋純邏輯區外的 trGoStartKey(running 之類不看 trNoVenueYet／trTradableFunded)
  const pa = desk.indexOf("/* ── 純邏輯("), pb = desk.indexOf("/* ── 純邏輯到此");
  // 網頁:從根函式往下收它們呼叫到的 pf*／PF_*(函式照 cutW、常數照 constWAll);收不到的當 let 狀態(pfRaw、pfData、pfPending…),由 set 設值。畫面類依賴給樁
  const constWAll = (n) => { const m = new RegExp("^        const " + n + " = ", "m").exec(web); if (!m) return "";
    let d = 0; for (let k = m.index + m[0].length; k < web.length; k++) { const c = web[k]; if ("([{".includes(c)) d++; else if (")]}".includes(c)) d--; else if (c === ";" && d === 0) return web.slice(m.index, k + 1).trim(); } return ""; };
  // pfBound 照原文跑(讀帳未回那一案靠它判連著)。pfGoStartKey 前面那串畫面狀態(存檔中、草稿、讀不到設定、要確認帳戶…)與資金判斷給樁(同網頁 tests/check_multi_acct_hotfix.js):
  // 這裡只比狀態那一段;電腦版對應的 trCfgGoKey 守門也不在 trGoStartKey 裡
  const WEB_FN_STUB = { pfCfgUnread: false, pfDirty: false, pfAnyBad: false, pfRouteStaleAny: false, pfBookAsking: null, pfKeyRejected: false, pfNoVenueYet: false, pfTradableFunded: true };
  const webWorld = (roots, WEB_FN_STUB, given0) => { const given = Object.assign({ stratDisplay: {} }, given0), WEB_STUB = Object.keys(WEB_FN_STUB).concat(Object.keys(given)); const seen = new Set(), fns = [], lets = []; const q = roots.slice();
    while (q.length) { const n = q.shift(); if (seen.has(n) || WEB_STUB.includes(n)) continue; seen.add(n);
      const f = cutW(n), c = f ? "" : constWAll(n), body = f || c; if (!body) { lets.push(n); continue; } fns.push(body);
      for (const m of body.matchAll(/\b(pf[A-Z]\w*|PF_[A-Z0-9_]+|hl[A-Z]\w*|ovHangKeys|isManualVenue|venuePaired|stampMs|sinoPc|presPc|capCc|sinoMode|SINO_STOP_WHY|PRES_LOGIN_MSG|PRES_TEL)\b/g)) q.push(m[1]); }
    return new Function(...Object.keys(given), "let hostOff = \"\", pfPendBy = {}, pfFailBy = {};\n" + lets.filter((n) => ["hostOff", "pfPendBy", "pfFailBy"].indexOf(n) < 0).map((n) => "let " + n + " = null;").join("\n") + "\n" + Object.keys(WEB_FN_STUB).map((n) => "function " + n + "() { return " + JSON.stringify(WEB_FN_STUB[n]) + "; }").join("\n") + "\n" + fns.join("\n")
      + "\nreturn { " + roots.join(", ") + ", set: (k, v) => { eval(k + ' = v'); } };")(...Object.values(given)); };
  const WEB_GIVEN = { blaveSinopac: { inFlow: () => false, opening: () => false }, cxSpec: () => ({}), venueLabel: (v) => v, cxVenueName: (v) => v, I18N: new Proxy({}, { get: (o, k) => String(k) }) };
  let D = null, W = null, err = "";
  try { D = new Function("t", "LANG", desk.slice(pa, pb) + "\nfunction trNoVenueYet() { return false; }\n" + cutD("trGoStartKey") + "\nreturn { multi: trMulti, lifts: trAcctWholeLifts, state: (r, a) => trAcctState(r, a), here: trAcctStateHere, lens: trAcctLens, exec: trExecState, mayFire: trMayFire, go: trGoStartKey };")((k) => k, "zh"); } catch (e) { err += " 電腦版:" + e.message; }
  try { const w = webWorld(["pfMultiRaw", "pfAcctWholeLifts", "pfAcctState", "pfLens", "pfExecState", "pfMayFire", "pfGoStartKey"], WEB_FN_STUB, WEB_GIVEN);
    W = { multi: w.pfMultiRaw, lifts: w.pfAcctWholeLifts, state: (r, a) => { w.set("pfRaw", r); return w.pfAcctState(a); },
      view: (r, id) => { w.set("pfRaw", r); w.set("pfPending", null); const v = w.pfLens(r, id); w.set("pfData", v); const ex = w.pfExecState(); return { ex, fire: w.pfMayFire(), go: w.pfGoStartKey(), recAlive: v.reconciler && v.reconciler.alive }; } }; } catch (e) { err += " 網頁:" + e.message; }
  const R = [{}, { trade_accounts: [] }, { trade_accounts: [{ id: "binance" }] }, { config: { allocations: { s: { okx__a2: 1 } } } }, { config: { allocations: {} } }, { trade_accounts: "x" }, null];
  const A = (o) => Object.assign({ id: "okx__a2", venue: "okx", bound: true, halt: {} }, o);
  const ACC = [A({}), A({ derived: true }), A({ account_guard: { book_hold: { venue: "okx" } } }), A({ halt: { halted: true, source: "account_added" } }), A({ halt: { halted: true, source: "web" } }),
    A({ halt: { halted: true, source: "reconciler" } }), A({ halt: { halted: true, source: "reconciler", user: true } }), A({ halt: { halted: true, source: "reconciler", user_paused: true } }),
    A({ halt: { halted: true } }), A({ halt: { halted: true, at: 5 } }), A({ halt: { halted: true, source: "agent" } }), A({ halt: { halted: true, source: "desktop-agent" } }),
    A({ halt: { halted: true, source: "hang_watch" }, unbind_after_close: { at: 1 } }), A({ halt: { halted: true, source: "reconciler" }, account_guard: { book_hold: null } }),
    A({ bound: false }), A({ outage: { long: true } }), A({ outage: { long: false }, account: { ok: false } }), A({ account: { ok: true } }), A({ outage: { long: true }, account: { ok: false } }),
    A({ id: "binance", venue: "binance", halt: { halted: true, source: "reconciler" } }), undefined];
  const offM = D && W ? R.filter((r) => D.multi(r) !== W.multi(r)) : R;
  const offS = D && W ? ACC.filter((a) => D.state({}, a) !== W.state({}, a) || (a && D.lifts(a) !== W.lifts(a))) : ACC;
  ok("多帳戶:trMulti ↔ pfMultiRaw 同一組回報同結果(" + R.length + " 案)", !!D && !!W && offM.length === 0 && D.multi(R[2]) === true && D.multi(R[1]) === false, err + offM.map((r) => JSON.stringify(r)).join(";"));
  ok("多帳戶:trAcctState ↔ pfAcctState、trAcctWholeLifts ↔ pfAcctWholeLifts 同一組帳戶同結果(" + ACC.length + " 案,永豐除外)", !!D && !!W && offS.length === 0 && D.state({}, ACC[5]) === "auto",
    err + offS.map((a) => JSON.stringify(a) + " 電腦版=" + (D && D.state({}, a)) + " 網頁=" + (W && W.state({}, a))).join(";"));
  ok("多帳戶:帳戶 id 規則與保留暫停來源兩邊同一份(TR_ACCT_* ↔ PF_ACCT_*)",
    ["SCOPED_RE", "ID_RE", "KEPT_SRC"].every((x) => constD("TR_ACCT_" + x).replace(/^const TR_ACCT_\w+ = /, "").replace(/\s*\/\/.*$/, "") === constW("PF_ACCT_" + x).replace(/^const PF_ACCT_\w+ = /, "")));
  // 狀態詞:詞碼 → 兩邊的鍵(TR_ACCT_WORD_KEY ↔ PF_ACCT_WORD),表裡沒有的兩邊都寫「—」
  const mapOf = (src2, n) => (0, eval)("(" + (new RegExp("const " + n + " = (\\{[^\\n]*\\});").exec(src2) || [, "{}"])[1] + ")"), dMap = mapOf(desk, "TR_ACCT_WORD_KEY"), wMap = mapOf(web, "PF_ACCT_WORD");
  const poAll2 = (file) => { const o = {}; if (!fs.existsSync(file)) return o; for (const m of fs.readFileSync(file, "utf8").matchAll(/^msgid "((?:[^"\\]|\\.)+)"\nmsgstr ((?:"(?:[^"\\]|\\.)*"(?:\n|$))+)/gm)) o[JSON.parse('"' + m[1] + '"')] = m[2].trim().split("\n").map((x) => JSON.parse(x)).join(""); return o; };
  const DP2 = { zh: poAll2(path.join(__dirname, "..", "shell", "i18n", "zh.po")), en: poAll2(path.join(__dirname, "..", "shell", "i18n", "en.po")) };
  const WP2 = { zh: poAll2(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po")), en: poAll2(path.join(webDir, "app", "translations", "en", "LC_MESSAGES", "messages.po")) };
  const wI = {}; for (const m of web.matchAll(/^\s+(\w+): (?:"\{\{ _\('([^']+)'\) \}\}"|\{\{ _\('([^']+)'\) \| tojson \}\}),?$/gm)) if (!(m[1] in wI)) wI[m[1]] = m[2] || m[3];
  const states = Object.keys(dMap), bad = [];
  if (JSON.stringify(states.slice().sort()) !== JSON.stringify(Object.keys(wMap).sort())) bad.push("態不同 " + JSON.stringify([states, Object.keys(wMap)]));
  for (const s of states) for (const l of ["zh", "en"]) { const d = DP2[l][dMap[s]], w = wI[wMap[s]] && WP2[l][wI[wMap[s]]]; if (!d || d !== w) bad.push(l + " " + s + " " + dMap[s] + "=" + JSON.stringify(d) + " vs " + wMap[s] + "=" + JSON.stringify(w)); }
  ok("多帳戶:帳戶狀態詞每一態 zh／en 逐字同網頁(" + states.length + " 個詞;表裡沒有的兩邊都「—」)", states.length === 13 && !bad.length && /: "—"/.test(cutW("pfAcctWordText")) && /: "—"/.test(cutD("trAcctWord")), bad.join(" | "));
  /* spec multi-account-manage §0 的對照表(H1-a～d、H3-a～h、H4-a～b,加稽核 N-1)。輸入照 runtime 1.1.200 portfolio_reporter 的形狀:
     trade_accounts[] 帶 heartbeat_at(從沒跑過是 null)、alive、starting;本機另帶 daemon.reconcilers。desk 列只在電腦版本機有(網頁沒有 reconcilers)。
     預期:lifts = *WholeLifts;state = 帳戶狀態(電腦版用 trAcctStateHere,含本機 down);view／fire／go = 這個帳戶的視圖上 *ExecState、*MayFire、去啟動那一格。
     view 兩邊不同時寫 { web, desk }:電腦版沒有 stale 這個值,回報停了是 st.alive false(deskAlive)→ dead */
  const now = Math.floor(Date.now() / 1000), OK4 = { credentials: true, pair: true, order: true, account: true };
  const LEG = { id: "binance", bound: true, halt: {}, alive: true, heartbeat_at: now - 30, starting: false };
  const ADD = (o) => Object.assign({ id: "okx__a2", bound: true, halt: {}, alive: true, heartbeat_at: now - 30, starting: false }, o);
  const NEW = (o) => ADD(Object.assign({ alive: false, heartbeat_at: null, starting: true }, o));
  const REP = (acct, o) => Object.assign({ reported_at: now - 10, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: now - 30 }, venues: { binance: OK4 },
    account: { read_at: now, venues: { binance: { ok: true, equity: 100 }, okx__a2: { ok: true, equity: 50 } } }, config: { amounts: { s1: 5 }, allocations: { s1: { binance: 5, okx__a2: 3 } } },
    trade_accounts: [LEG, acct] }, o || {});
  const RECS = (run2) => ({ daemon: { reconcilers: { binance: { running: true, wanted: true }, okx__a2: { running: run2, wanted: true } } } });
  const STOP = { reason: "machine_restart", gated: true }, UNREAD = { account: { read_at: now, venues: { binance: { ok: true, equity: 100 } } } };
  const HF = [
    ["H1-a", ADD({ halt: { halted: true, source: "account_added", user: true } }), null, { lifts: false }],
    ["H1-b", ADD({ halt: { halted: true, source: "account_added", user: false, user_paused: false } }), null, { lifts: true }],
    ["H1-c", ADD({ halt: { halted: true, source: "account_added" } }), null, { lifts: false }],
    ["H1-d", ADD({ halt: { halted: true, source: "web", user: false } }), null, { lifts: false }],
    ["H3-a", NEW(), null, { state: "starting", view: "running", fire: true, go: null }],
    ["H3-b", (() => { const a = NEW(); delete a.starting; return a; })(), null, { state: "starting", view: "running", fire: true, go: null }],
    ["H3-c", NEW({ starting: false }), null, { state: "nobeat", view: "running", fire: true, go: null }],
    ["H3-d", NEW(), { reconciler: { alive: false, heartbeat_at: now - 30, stopped: STOP } }, { state: "paused" }],
    ["H3-e", NEW(), { reported_at: now - 16 * 60 }, { state: "unknown", view: { web: "stale", desk: "dead" }, deskAlive: false }],
    ["H3-f", NEW({ halt: { halted: true, source: "web" } }), null, { state: "paused" }],
    ["H3-g", (() => { const a = NEW(); delete a.starting; return a; })(), RECS(true), { state: "starting", view: "running", fire: true, go: null, desk: true }],
    ["H3-h", (() => { const a = NEW(); delete a.starting; return a; })(), RECS(false), { state: "down", view: "dead", fire: false, desk: true }],
    ["N-1", NEW(), RECS(false), { state: "starting", view: "running", fire: true, go: null, desk: true }],
    // 本機整台沒被要求跑(重開後等人按啟動):每一支 running:false、wanted:false,新增的那支不會被 spawn,不算窗口——照現行「還沒開始下單」(dead,去啟動那一格在)
    ["N-1 整台停著", NEW({ starting: false }), { daemon: { reconcilers: { binance: { running: false, wanted: false }, okx__a2: { running: false, wanted: false } } } }, { state: "paused", view: "dead", fire: false, desk: true }],
    ["N-1 整台停著、runtime 仍說 starting", NEW(), { daemon: { reconcilers: { binance: { running: false, wanted: false }, okx__a2: { running: false, wanted: false } } } }, { state: "paused", view: "dead", fire: false, desk: true }],
    // 本機自己在跑、runtime 已把 starting 拿掉(300 秒上限到了還沒心跳):照 runtime 寫沒有在下單,照會下單算
    ["H3-g 超時", NEW({ starting: false }), RECS(true), { state: "nobeat", view: "running", fire: true, go: null, desk: true }],
    // S:新帳戶第一次讀帳回來之前(帳戶列 account null、讀帳結果沒有這一格)。只有 runtime 明說 starting === true 才當連著、會下單;沒帶或 false 照現行 noaccount(主 session 12-21 裁示)
    ["S-a", NEW({ account: null }), UNREAD, { state: "starting", view: "running", fire: true, go: null }],
    ["S-b", (() => { const a = NEW({ account: null }); delete a.starting; return a; })(), UNREAD, { view: "noaccount", fire: false }],
    ["S-c", NEW({ account: null, starting: false }), UNREAD, { view: "noaccount", fire: false }],
    ["S-d", NEW({ account: { ok: true, equity: 5 } }), UNREAD, { state: "starting", view: "running", fire: true, go: null }],
    // 對帳器已經有心跳(starting 因此是 false)、讀帳還沒回來:照會下單(稽核 ma-hotfix-web-shell P2-1,主 session 12-21 裁示)
    ["S-e", ADD({ account: null, alive: true, heartbeat_at: now - 20, starting: false }), UNREAD, { state: "run", view: "running", fire: true, go: null }],
    // 本機整台停著:running 的判斷排在 S-a 放行前面,照現行 noaccount
    ["S-a 整台停著", NEW({ account: null }), Object.assign({ daemon: { reconcilers: { binance: { running: false, wanted: false }, okx__a2: { running: false, wanted: false } } } }, UNREAD), { view: "noaccount", fire: false, desk: true }],
    // G:去啟動那一格。多帳戶的啟停在總覽帳戶表,一律不導過去(spec multi-account-manage §5)
    ["G-a", ADD({ alive: false, heartbeat_at: now - 3600 }), null, { view: "dead", go: null }],
    ["G-b", ADD({ alive: false, heartbeat_at: now - 3600, halt: { halted: true, source: "web" } }), null, { view: "halted", go: null }],
    ["G-c", ADD(), { reconciler: { alive: false, heartbeat_at: now - 3600 } }, { view: "dead", go: null, whole: true }],
    ["H4-a", ADD(), { reconciler: { alive: false, heartbeat_at: now - 900 } }, { view: "running", fire: true }],
    ["H4-b", ADD(), { reconciler: { alive: false, heartbeat_at: now - 900, stopped: STOP } }, { notView: "running", recAlive: false }],   // 視圖的 reconciler.alive 也要是 false(稽核存活突變 1:exec 那條會被重開停單蓋過)
  ];
  const side = (S, nm, row) => { const [, a, o, x] = row, r = REP(a, o), out = {}, bad = [];
    if ("lifts" in x) { out.lifts = S.lifts(a); if (out.lifts !== x.lifts) bad.push("lifts=" + out.lifts); }
    if ("state" in x) { out.state = nm === "desk" ? S.here(r, a) : S.state(r, a); if (out.state !== x.state) bad.push("state=" + out.state); }
    if ("view" in x || "notView" in x || "fire" in x || "go" in x || "recAlive" in x) {
      let v; if (nm === "desk") { const st = { alive: x.deskAlive !== false, report: x.whole ? r : S.lens(r, a.id) }, ex = S.exec(st); v = { ex, fire: S.mayFire(st, null), go: S.go(ex, st.report), recAlive: st.report.reconciler && st.report.reconciler.alive }; } else v = S.view(r, x.whole ? null : a.id);
      if ("recAlive" in x && v.recAlive !== x.recAlive) bad.push("reconciler.alive=" + v.recAlive);
      const want = x.view && typeof x.view === "object" ? x.view[nm] : x.view;
      if ("view" in x && v.ex !== want) bad.push("view=" + v.ex); if ("notView" in x && v.ex === x.notView) bad.push("view=" + v.ex);
      if ("fire" in x && v.fire !== x.fire) bad.push("fire=" + v.fire); if ("go" in x && v.go !== (x.go && typeof x.go === "object" ? x.go[nm] : x.go)) bad.push("go=" + v.go); }
    return bad; };
  for (const [nm, S, label] of [["desk", D, "電腦版"], ["web", W, "網頁"]]) {
    const rows = HF.filter((row) => nm === "desk" || !row[3].desk), bad = [];
    if (S) for (const row of rows) { try { const b = side(S, nm, row); if (b.length) bad.push(row[0] + " " + b.join(",")); } catch (e) { bad.push(row[0] + " " + e.message); } }
    ok("多帳戶 §0 hotfix(" + label + "):H1 整機啟動留著誰、H3 新增到第一次心跳、H4 加開帳戶看自己的心跳、N-1 starting 排在 down 前面 = spec 預期(" + rows.length + " 案)", !!S && !bad.length, (S ? "" : err) + bad.join(" | ")); }
  /* 總覽帳戶表的一列(spec multi-account-manage §6):pfAcctRowView ↔ trAcctRowView 各吃同一組 fixture,各自跟 expect 比、也互比。
     時間寫 "now±秒",對著固定的 NOW 換算;desk_only 是只有這台電腦才有的 daemon.reconcilers。暫停、重試、等開盤這些只看回報,不碰畫面 */
  { const NOW = 1800000000000, FX = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "macct_row_states.json"), "utf8"), (k, v) => { const m = typeof v === "string" && /^now([+-]\d+)$/.exec(v); return m ? NOW / 1000 + Number(m[1]) : v; });
    const FakeDate = class extends Date { static now() { return NOW; } };
    const conn = (n) => { const f = path.join(webDir, "app", "static", "js", "agent", n + "_connect.js"); return fs.existsSync(f) ? require(f) : {}; };
    const tw = (id) => ["sinopac", "president", "capital"].includes(String(id));
    // 第二行的字:fixture 帶 expect.why 的才比,寫代號(兩邊的字逐字相同由下面的 SAME 比)
    const WHY = { "macct.why.hlGone": "gone", "tr.hl.mainKey": "main_key", "macct.why.hlForeign": "foreign", "tr.hl.plain": "plain", "tr.hl.lost": "lost", "macct.why.unread": "unread", "macct.why.hlCheck": "check" };
    let d2 = null, w2 = null, dWhole = null, wWhole = null, e2 = "";
    const FakeEl = (tag, cls, text) => ({ tag, cls, text: text == null ? "" : String(text), kids: [], appendChild(k) { this.kids.push(k); return k; }, append(...k) { this.kids.push(...k); } });
    try { const w = webWorld(["pfAcctRowView", "pfAcctListOf", "pfAcctWhy", "pfAlsoResumes", "pfWholeStartAccts", "pfAcctAmountsOf", "pfStartNone"], { pfAcctBtnScope: null, pfCmdTarget: null, pfRouteStaleAny: false, pfRerouteStart: false, pfBookAsking: null, pfWaitStuck: false, pfRestartUnconfirmed: false },
        { Date: FakeDate, blaveSinopac: conn("sinopac"), blavePresident: conn("president"), blaveCapital: conn("capital"), cxSpec: (id) => ({ manual: tw(id) }), venueLabel: (v) => v, cxVenueName: (v) => v, signed: (x) => (x.side === "short" ? -1 : 1) * (x.size || 0), pfOsType: "windows", stratSymbol: { s1: "BTCUSDT", s2: "TXF" }, stratPortfolio: new Set(), TXF_SPECS: { TXF: {}, MXF: {}, TMF: {} }, configSupportsHl: true, blaveHl: (() => { const f = path.join(webDir, "app", "static", "js", "agent", "hl_ws.js"); return fs.existsSync(f) ? require(f) : {}; })(),
          el: FakeEl, tplText: (s) => String(s),
          I18N: new Proxy({}, { get: (o, k) => (k === "pfAcctWhyHl" ? new Proxy({}, { get: (p, x) => String(x) }) : { pfAcctWhyUnread: "unread", pfAcctWhyHlCheck: "check" }[k] || String(k)) }) });
      wWhole = (r) => { w.set("pfRaw", r); w.set("pfData", r); const l = w.pfWholeStartAccts() || []; return { boxes: w.pfAlsoResumes(), plan: w.pfAcctAmountsOf(l), starts: l.map((a) => a.id), none: w.pfStartNone() }; };
      w2 = (r, id) => { w.set("pfRaw", r); const a = w.pfAcctListOf(r).find((x) => x.id === id), v = w.pfAcctRowView(r, a); return { ...v, get why() { return w.pfAcctWhy(a, v.word); } }; }; } catch (e) { e2 += " 網頁:" + e.message; }
    // 電腦版:從 trAcctRowView 往下收 trade.js 的函式與常數;收不到的(TR、別檔的東西)給樁
    const constDAll = (n) => { const m = new RegExp("^const (?:[^\\n]*, )?" + n + " = ", "m").exec(desk); if (!m) return "";
      const at = m.index + m[0].length; let d = 0; for (let k = at; k < desk.length; k++) { const c = desk[k]; if ("([{".includes(c)) d++; else if (")]}".includes(c)) d--; else if ((c === ";" || c === ",") && d === 0) return "const " + n + " = " + desk.slice(at, k) + ";"; } return ""; };
    const D_GIVEN = { Date: FakeDate, TR: { env: "local", list: [{ name: "s1", symbol: "BTCUSDT" }, { name: "s2", symbol: "TXF" }], view: "tr", ct: { edits: {}, basis: {} }, edits: {} }, TR_BAGS: { local: { st: {} } }, SINOPAC_LOCAL_ON: true, CAPL_LOCAL_ON: true, t: (k) => k, LANG: "zh", envCloudKind: () => "running", trVenueLabel: (v) => v, trEl: FakeEl, document: { createDocumentFragment: () => FakeEl("#f") }, trStored: () => ({}),
      ...(() => { const sp = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "sinopac.js"), "utf8"), N = ["spWip", "spLoginStopped", "spRetryAt"];   // 永豐開通中、登入停了、重試中:真的那幾支
        return new Function('const SINOPAC = "sinopac";' + /const spSec = [^\n]*\n/.exec(sp)[0] + N.map((n) => { const i = sp.indexOf("function " + n + "("); if (i < 0) throw new Error("找不到 " + n); let d = 0; for (let k = sp.indexOf("{", sp.indexOf(")", i)); k < sp.length; k++) { if (sp[k] === "{") d++; else if (sp[k] === "}" && --d === 0) return sp.slice(i, k + 1); } }).join("\n") + "; return { spWip, spLoginStopped, spRetryAt };")(); })() };
    try { const seen = new Set(), fns = [], cs = [], q = ["trAcctRowView", "trAcctList", "trAcctWhy", "trAlsoNode", "trWholeEach", "trWholeAmounts", "trWholeNone"];
      while (q.length) { const n = q.shift(); if (seen.has(n) || n in D_GIVEN) continue; seen.add(n);
        const f = cutD(n), c = f ? "" : constDAll(n); if (!f && !c) continue; (f ? fns : cs).push([desk.search(new RegExp("\\b" + n + " = ")), f || c]);
        for (const m of (f || c).matchAll(/\b(tr[A-Z]\w*|TR_[A-Z0-9_]+)\b/g)) q.push(m[1]); }
      const w = new Function(...Object.keys(D_GIVEN), cs.sort((a, b) => a[0] - b[0]).concat(fns).map((x) => x[1]).join("\n") + "\nreturn { trAcctRowView, trAcctList, trAcctWhy, trAlsoNode, trWholeEach, trWholeAmounts, trWholeNone };")(...Object.values(D_GIVEN));
      dWhole = (r) => { D_GIVEN.TR.env = "local"; D_GIVEN.TR.st = { alive: true, report: r }; const n = w.trAlsoNode(r); return { boxes: n ? (n.tag === "#f" ? n.kids : [n]) : [], plan: w.trWholeAmounts(r), starts: w.trWholeEach(r, (x) => x.__acct), none: w.trWholeNone(r) }; };
      d2 = (r, id, env) => { D_GIVEN.TR.env = env; const st = { alive: true, report: r }; D_GIVEN.TR.st = st; const a = w.trAcctList(r).find((x) => x.id === id), v = w.trAcctRowView(st, a); return { ...v, get why() { const y = w.trAcctWhy(a, v.word); return y in WHY ? WHY[y] : y; } }; }; } catch (e) { e2 += " 電腦版:" + e.message; }
    /* 整台啟動框(ma-manage-design-review R7.6):fixtures/macct_whole_start.json。also／not = 「也會恢復」「不會恢復」各列哪些帳戶(id、原因代號,照帳戶順序)、
       plan = 計畫句算的金額(支數 = 幾個鍵)、starts = 補齊單會算到的帳戶 */
    { const WFX = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "macct_whole_start.json"), "utf8"), (k, v) => { const m = typeof v === "string" && /^now([+-]\d+)$/.exec(v); return m ? NOW / 1000 + Number(m[1]) : v; });
      const CODE = Object.assign({ "macct.why.unconf": "unconf", pfAcctWhyUnconf: "unconf", "macct.st.auto": "auto", pfAcctStAuto: "auto", "macct.alsoUser": "user", pfAcctAlsoUser: "user" }, WHY), LAB = { "macct.also": "also", pfAcctAlso: "also", "macct.alsoNot": "not", pfAcctAlsoNot: "not" };
      const got = (f, c) => { try { const r = JSON.parse(JSON.stringify(c.report)), x = f(r), o = { also: [], not: [] }, idOf = {}; r.trade_accounts.forEach((a) => { idOf[a.name] = a.id; });
        x.boxes.forEach((b) => { o[LAB[b.kids[0].text]] = b.kids[1].kids.map((li) => { const y = (li.kids[1] || {}).text || ""; return [idOf[li.kids[0].text], CODE[y] || y]; }); });
        const plan = Object.keys(x.plan).filter((n) => x.plan[n] > 0).sort().reduce((p, n) => Object.assign(p, { [n]: x.plan[n] }), {}); return JSON.stringify([o.also, o.not, plan, x.starts, x.none, x.boxes.length]); } catch (e) { return "丟錯 " + e.message; } };
      const want = (c) => JSON.stringify([c.expect.also, c.expect.not, Object.keys(c.expect.plan).sort().reduce((p, n) => Object.assign(p, { [n]: c.expect.plan[n] }), {}), c.expect.starts, !c.expect.starts.length, (c.expect.also.length ? 1 : 0) + (c.expect.not.length ? 1 : 0)]);
      for (const [f, label] of [[dWhole, "電腦版 trAlsoNode、trWholeEach"], [wWhole, "網頁 pfAlsoResumes、pfWholeStartAccts"]]) {
        const bad = f ? WFX.filter((c) => got(f, c) !== want(c)).map((c) => c.name + ":" + got(f, c) + " ≠ " + want(c)) : ["跑不起來"];
        ok("整台啟動框:列在「也會恢復」還是「不會恢復」、原因、計畫句的支數與金額、補齊單算哪些帳戶(" + label + ",fixture " + WFX.length + " 筆)", !bad.length, e2 + bad.join(" | ")); } }
    /* 「全部帳戶」的頁首寫不寫「連接失敗」(ma-manage-design-review R7.9):fixtures/macct_head_fail.json,每一個連著的帳戶都失敗才寫 */
    { const HFX = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "macct_head_fail.json"), "utf8"), (k, v) => { const m = typeof v === "string" && /^now([+-]\d+)$/.exec(v); return m ? NOW / 1000 + Number(m[1]) : v; });
      let hd = null, hw = null, e5 = "";
      try { hd = new Function("t", "LANG", "Date", "SINOPAC_LOCAL_ON", "TR", "trKeyBad", desk.slice(pa, pb) + "\n" + cutD("trFailStopped") + "\nreturn Object.assign((r) => { const f = trHeadFailed(r, false, null); return f === trFailStopped(\"dead\", r) ? f : \"停了那句不同條件\"; }, { raw: trHeadFailed });")((k) => k, "zh", FakeDate, true, { env: "local", scope: null }, () => false); } catch (e) { e5 += " 電腦版:" + e.message; }
      try { const w = webWorld(["pfHeadBits"], { pfAcctBtnScope: null, pfScopeAcct: null, pfScopeView: null, pfRouteStaleAny: false, pfBookAsking: null, pfIsPaper: false }, { Date: FakeDate, blaveSinopac: conn("sinopac"), blavePresident: conn("president"), blaveCapital: conn("capital"), cxSpec: (id) => ({ manual: tw(id) }), venueLabel: (v) => v, cxVenueName: (v) => v, tplText: (s) => String(s), pfOsType: "windows", stratSymbol: { s1: "BTCUSDT" }, stratPortfolio: new Set(), TXF_SPECS: {}, configSupportsHl: true, sinoPc: () => null, presPc: () => null, capCc: () => null, capOnboarding: () => false, presOnboarding: () => false, sinoOnboarding: () => false, blaveHl: require(path.join(webDir, "app", "static", "js", "agent", "hl_ws.js")), I18N: new Proxy({}, { get: (o, k) => String(k) }) });
        hw = (r) => { w.set("pfRaw", r); w.set("pfData", r); w.set("pfPending", null); return w.pfHeadBits().some((b) => b.text === "pfConnectFailedShort"); }; } catch (e) { e5 += " 網頁:" + e.message; }
      ok("全部帳戶的頁首:看著一個帳戶、只有單帳戶時照舊,有一家讀不到或金鑰被拒就寫(電腦版 trHeadFailed)", !!hd && [[{}, false, "okx"], [{ __acct: "okx" }, false, null], [{ trade_accounts: null, config: {} }, false, null]].every(([o, k, sc]) => hd.raw(Object.assign({}, HFX[0].report, o), k, sc) === true)
        && hd.raw(HFX[0].report, true, null) === false && hd.raw({ venues: {} }, true, null) === true && hd.raw({ venues: {} }, false, null) === false, e5);
      for (const [f, label] of [[hd, "電腦版 trHeadFailed"], [hw, "網頁 pfHeadBits"]]) { const off = f ? HFX.filter((c) => { try { return f(JSON.parse(JSON.stringify(c.report))) !== c.expect.fail; } catch (e) { e5 += " " + e.message; return true; } }).map((c) => c.name) : ["跑不起來"];
        ok("全部帳戶的頁首寫不寫「連接失敗」:每一個連著的帳戶都失敗才寫,有一個讀得到或在等就不寫(" + label + ",fixture " + HFX.length + " 筆)", !off.length, off.join(" | ") + e5); } }
    /* 整台已暫停時頁首整句(ma-manage-design-review R7.11 到 R7.13):同一份 fixture 帶 expect.line 的那幾筆。沒有一個帳戶讀得到就不寫「平倉停損照常」,主機沒帶 halt.freeze 也一樣 */
    { const raw = fs.readFileSync(path.join(__dirname, "fixtures", "macct_head_fail.json"), "utf8"), at = (now) => JSON.parse(raw, (k, v) => { const m = typeof v === "string" && /^now([+-]\d+)$/.exec(v); return m ? now / 1000 + Number(m[1]) : v; }).filter((c) => c.expect.line);
      const zh = (f) => poMap(f), dz = zh(path.join(__dirname, "..", "shell", "i18n", "zh.po")), wz = zh(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po")), fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (m, k) => (v && k in v ? v[k] : m));
      const lines = { "電腦版 trStateParts": (c) => { const mw = require("./_macct_world.js").world({ env: "local", report: c.report }); mw.run("(f) => { t = f; }")((k, v) => fill(dz.get ? dz.get(k) : dz[k], v)); return mw.run("trStateJoin(trStateParts(trExecState(TR.st)))"); } };
      let e7 = ""; try { const WS = fs.readFileSync(path.join(webDir, "app", "main", "templates", "agent", "workspace.html"), "utf8"); const I = new Proxy({}, { get: (o, k) => { const m = new RegExp("\\b" + String(k) + ": \"?\\{\\{ _\\('([^']+)'\\)").exec(WS); return m ? (wz.get ? wz.get(m[1]) : wz[m[1]]) : String(k); } });
        const w = webWorld(["pfHeadBits"], { pfAcctBtnScope: null, pfScopeAcct: null, pfScopeView: null, pfRouteStaleAny: false, pfBookAsking: null, pfIsPaper: false }, { Date: FakeDate, blaveSinopac: conn("sinopac"), blavePresident: conn("president"), blaveCapital: conn("capital"), cxSpec: (id) => ({ manual: tw(id) }), venueLabel: (v) => v, cxVenueName: (v) => v, tplText: fill, pfOsType: "windows", stratSymbol: { s1: "BTCUSDT" }, stratPortfolio: new Set(), TXF_SPECS: {}, configSupportsHl: true, sinoPc: () => null, presPc: () => null, capCc: () => null, capOnboarding: () => false, presOnboarding: () => false, sinoOnboarding: () => false, blaveHl: require(path.join(webDir, "app", "static", "js", "agent", "hl_ws.js")), I18N: I });
        lines["網頁 pfHeadBits"] = (c) => { w.set("pfRaw", c.report); w.set("pfData", c.report); w.set("pfPending", null); return w.pfHeadBits().map((b) => b.text).join(" · "); }; } catch (e) { e7 = e.message; lines["網頁 pfHeadBits"] = null; }
      for (const label of Object.keys(lines)) { const wantOf = (c) => (label[0] === "電" && c.expect.line_desk) || c.expect.line;   // line_desk:電腦版本來就寫得不一樣的那句
        const cs = at(label[0] === "電" ? require("./_macct_world.js").T0 : NOW), off = lines[label] ? cs.map((c) => { let got; try { got = lines[label](c); } catch (e) { got = "丟錯 " + e.message; } return got === wantOf(c) ? "" : c.name + ":" + got; }).filter(Boolean) : ["跑不起來"];
        ok("全部帳戶、整台已暫停:頁首整句(" + label + "," + cs.length + " 筆)", cs.length === 26 && !off.length, off.join(" | ") + e7); } }
    /* 整台啟動框的標題寫出範圍;平倉沒收到回條、已經停著時那句不講要不要重按(定稿 topbar §13.3) */
    { const M = (l) => [poMap(path.join(__dirname, "..", "shell", "i18n", l + ".po")), poMap(path.join(webDir, "app", "translations", l, "LC_MESSAGES", "messages.po"))], [dz, wz] = M("zh"), [de, we] = M("en"), WS = fs.readFileSync(path.join(webDir, "app", "main", "templates", "agent", "workspace.html"), "utf8");
      ok("整台啟動框、整台暫停框的標題「· 全部帳戶」兩邊同字(zh／en)", [[dz, wz], [de, we]].every(([d, w]) => d["macct.startAllTitle"] === w["workspace_pf_start"] + " · " + w["workspace_acct_all"] && d["macct.stopAllTitle"] === w["workspace_pf_stop"] + " · " + w["workspace_acct_all"]) && ["Start", "Stop"].every((x) => new RegExp("gt === null \\? I18N\\.pf" + x + " \\+ \" · \" \\+ I18N\\.pfAcctAll", "i").test(WS)), JSON.stringify([dz["macct.startAllTitle"], dz["macct.stopAllTitle"], wz["workspace_pf_start"], wz["workspace_pf_stop"], wz["workspace_acct_all"]]));
      ok("「可能已執行」、頁面上沒有〔暫停並關閉部位〕時:兩邊都不寫要不要重按,前面照各自那句", [[dz, wz, /重按/], [de, we, /again/]].every(([d, w, x]) => [[d["tr.cloud.cmdUnknown"], d["tr.cloud.closeUnknown"]], [d["tr.cmdUnknown"], d["tr.closeUnknown"]], [w["workspace_pf_cmd_unknown"], w["workspace_pf_cmd_unknown_seen"]]].every(([a, b]) => !!a && !!b && x.test(a) && !x.test(b) && a.slice(0, 20) === b.slice(0, 20)))
        && dz["tr.cloud.closeUnknown"].replace("雲端主機", "主機") === wz["workspace_pf_cmd_unknown_seen"], JSON.stringify([dz["tr.cloud.closeUnknown"], wz["workspace_pf_cmd_unknown_seen"]])); }
    /* 下單失敗之後同一個標的成交了,那筆失敗收不收(稽核 ma-ui-026 P3-3、P3-4):fixtures/order_err_fills.json。認不出是哪個帳戶就留著,留著的要有辦法消(差額補上、部位沒了、重新啟動) */
    { const OF = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "order_err_fills.json"), "utf8"));
      let od = null, ow = null, dLens = null, wLens = null, e6 = "";
      try { od = new Function("t", "LANG", desk.slice(pa, pb) + "\nreturn (r, p, o, run) => [...trLiveOrderErrs(r.order_errors, new Set(p), { open: new Set(o), twOpen: false, running: run, orders: r.orders, report: r }).keys()];")((k) => k, "zh"); dLens = (r, id) => require("./_macct_world.js").world({ env: "local", report: r }).run("(id) => trAcctLens(trReport(), id)")(id); } catch (e) { e6 += " 電腦版:" + e.message; }
      try { const w = webWorld(["pfLiveOrderErrs", "pfCloseCtx", "pfVenueIds", "pfLens"], {}, { Date: FakeDate, blaveSinopac: conn("sinopac"), venueLabel: (v) => v, cxVenueName: (v) => v, TXF_SPECS: {}, I18N: new Proxy({}, { get: (o, k) => String(k) }), canonSym: (s) => String(s || "").replace(/-/g, "").toUpperCase(), twFutVenue: () => false, twFutCanon: (v, s) => s, cxSpec: () => ({}) });
        wLens = (r, id) => w.pfLens(r, id);
        // 頁面只在一個帳戶的視圖裡畫部位表;整機那份直接問這支時,連著哪幾家照連著的帳戶給
        ow = (r, p, o, run) => { w.set("pfRaw", r); w.set("pfData", r); const on = r.trade_accounts && !r.__acct ? r.trade_accounts.filter((a) => a.bound !== false).map((a) => a.id) : w.pfVenueIds(); return [...w.pfLiveOrderErrs(r.order_errors, new Set(p), w.pfCloseCtx(o, Object.fromEntries(o.map((k) => [k, 1])), run, r.orders, on)).keys()]; }; } catch (e) { e6 += " 網頁:" + e.message; }
      { const c = OF.find((x) => x.expect_by_acct); ok("…同一家的兩個帳戶,整機那份一起看也照帳戶分(電腦版 trRowAcct 先看 account)", !!od && JSON.stringify(od(JSON.parse(JSON.stringify(c.report)), c.pending, c.open, c.running)) === JSON.stringify(c.pending)); }
      for (const [f, lens, label] of [[od, dLens, "電腦版 trLiveOrderErrs"], [ow, wLens, "網頁 pfLiveOrderErrs"]]) { const off = f ? OF.filter((c) => { try { const rep = () => JSON.parse(JSON.stringify(c.report)), run = (r) => JSON.stringify(f(r, c.pending, c.open, c.running)); return c.expect_by_acct ? Object.keys(c.expect_by_acct).some((id) => run(lens(rep(), id)) !== JSON.stringify(c.expect_by_acct[id])) : run(rep()) !== JSON.stringify(c.expect); } catch (e) { e6 += " " + e.message; return true; } }).map((c) => c.name) : ["跑不起來"];
        ok("下單失敗什麼時候收(" + label + ",fixture " + OF.length + " 筆):同一個帳戶之後成交才收,認不出就留著;差額補上、部位沒了、重新啟動都會消", !off.length, off.join(" | ") + e6); } }
    const key = (v, y) => v && [v.word, v.dot, v.act, v.headAct].concat(y ? "第二行 " + v.why : []).join("／"), offs = { web: [], cloud: [], both: [] }; let nones = 0;
    FX.forEach((c) => { const y = "why" in c.expect, want = key(c.expect, y), run = (f, ...x) => { try { return key(f(JSON.parse(JSON.stringify(c.report)), c.account_id, ...x), y); } catch (e) { return "丟錯 " + e.message; } };
      // 雲端的統一:網頁按〔重新登入〕開得出確認登入,電腦版看雲端沒有那個框 → 不放鈕;同一列換成這台電腦照 fixture
      const none = !c.desk_only && c.account_id === "president" && c.expect.act === "relogin", wantD = none ? key({ ...c.expect, act: "none", headAct: c.expect.headAct === "relogin" ? "none" : c.expect.headAct }, y) : want;
      const d0 = d2 ? run(d2, c.desk_only ? "local" : "cloud") : null, d = d0 === wantD ? want : d0, w = c.desk_only ? want : w2 ? run(w2) : null;
      if (d !== want) offs.cloud.push(c.name + ":" + d + " ≠ " + wantD); if (none) { nones++; if (run(d2, "local") !== want) offs.cloud.push(c.name + "(這台電腦):" + run(d2, "local") + " ≠ " + want); } if (w !== want) offs.web.push(c.name + ":" + w + " ≠ " + want); if (!c.desk_only && d !== w) offs.both.push(c.name + ":電腦版 " + d + "、網頁 " + w); });
    ok("帳戶表一列(電腦版 trAcctRowView)= fixture(" + FX.length + " 筆;看雲端的統一不放〔重新登入〕)", !!d2 && nones > 0 && !offs.cloud.length, e2 + offs.cloud.join(" | "));
    ok("帳戶表一列(網頁 pfAcctRowView)= fixture(" + FX.filter((c) => !c.desk_only).length + " 筆)", !!w2 && !offs.web.length, e2 + offs.web.join(" | "));
    ok("帳戶表一列:兩邊逐筆相同", !!d2 && !!w2 && !offs.both.length, offs.both.join(" | "));
    // 雲端的群益登入停了(回報的 capital_connect.login_stop):算不算停、那一列的詞與記號兩邊相同。電腦版看雲端不放〔重新登入〕(到網站)
    { let W3 = null, e3 = ""; const bad = []; let n = 0, hit = 0;
      try { const w = webWorld(["pfCapStop"], { pfAcctBtnScope: null, pfCmdTarget: null }, { Date: FakeDate, blaveCapital: conn("capital"), blavePresident: conn("president"), pfOsType: "windows", venueLabel: (v) => v, I18N: new Proxy({}, { get: (o, k) => String(k) }) });
        W3 = (r) => { w.set("pfCapStopLast", null); w.set("pfRaw", r); w.set("pfData", r); return !!w.pfCapStop(); }; } catch (e) { e3 = e.message; }
      const { world } = require("./_macct_world.js"), d = world({ env: "cloud" }), held = d.run("(r) => trCapLoginHeld(r, 'capital')"), row = d.run("(st, id) => trAcctRowView(st, trAcctList(st.report, (v) => v).find((x) => x.id === id))");
      for (const stop of [undefined, null, { reason: "LOCKED", at: 1 }, { reason: "PASSWORD", at: null }, { reason: "UNKNOWN", at: null }, { reason: "UNKNOWN", at: 1 }]) for (const probe of ["ok", "pw_locked", undefined]) for (const wk of ["ok", "failed", "idle"]) for (const acct of [{ ok: true }, { ok: false, error: "x" }, { ok: false, ever_ok: true, error: "x" }, undefined]) { n++;
        const r = { reported_at: NOW / 1000, venues: { capital: { credentials: true } }, reconciler: { alive: true }, halt: {}, account: { venues: { capital: acct } }, capital_connect: { probe: { state: probe }, worker: { status: wk }, ...(stop === undefined ? {} : { login_stop: stop }) } };
        const a = held(r), b = W3 && W3(r); if (a) hit++; if (a !== b) bad.push(JSON.stringify([stop, probe, wk, acct, a, b])); }
      ok("雲端群益登入停了:電腦版 trCapLoginHeld ↔ 網頁 pfCapStop(" + n + " 種回報)", !!W3 && hit > 0 && !bad.length, e3 + bad.slice(0, 4).join(" | "));
      const base = FX.find((c) => c.name.indexOf("統一登入停了、上一次讀到的帳還是好的") === 0), off4 = [];
      for (const [nm, set] of [["在跑", {}], ["讀帳失敗", { ok: false }]]) { const r = JSON.parse(JSON.stringify(base.report).replace(/president/g, "capital")); r.capital_connect = { probe: { state: "ok" }, worker: { status: "ok" }, login_stop: { reason: "LOCKED", at: 1 } };
        const id = base.account_id.replace("president", "capital"); if ("ok" in set) { [r.trade_accounts.find((x) => x.id === id).account = { ok: false, ever_ok: true, error: "x" }].forEach((x) => { r.account.venues[id] = x; }); }
        const x = d2(JSON.parse(JSON.stringify(r)), id, "cloud"), y = w2(JSON.parse(JSON.stringify(r)), id);
        if (x.word !== "fail" || x.dot !== "red" || x.act !== "none" || y.act !== "relogin" || [x.word, x.dot].join() !== [y.word, y.dot].join()) off4.push(nm + " 電腦版 " + key(x) + " 網頁 " + key(y)); }
      // 停著又登入停了:網頁 pfLoginHaltBits 換掉「不開新倉」那句的時候,電腦版頁首也講登入停了;看全部帳戶時,兩邊都把這個帳戶算進「連平倉停損也停」
      { let H = null, e5 = ""; const off5 = []; try { const w = webWorld(["pfLoginHaltBits", "pfAcctStopsAll", "pfLens", "pfCapTells"], { pfAcctBtnScope: null, pfCmdTarget: null }, { Date: FakeDate, blaveCapital: conn("capital"), blavePresident: conn("president"), blaveSinopac: conn("sinopac"), pfOsType: "windows", configSupportsHl: true, blaveHl: require(path.join(webDir, "app", "static", "js", "agent", "hl_ws.js")), stratSymbol: { a: "TXF" }, stratPortfolio: new Set(), cxSpec: () => ({ manual: true }), TXF_SPECS: { TXF: {} }, venueLabel: (v) => v, cxVenueName: (v) => v, I18N: new Proxy({}, { get: (o, k) => String(k) }) });
          H = (r) => { w.set("pfCapStopLast", null); w.set("pfRaw", r); w.set("pfData", r); return { bits: (w.pfLoginHaltBits() || []).map((x) => x.text).join(), tells: w.pfCapTells(), all: w.pfAcctStopsAll().map((x) => x.id).join() }; }; } catch (e) { e5 = e.message; }
        for (const stop of [undefined, null, { reason: "LOCKED", at: 1 }, { reason: "UNKNOWN", at: null }]) for (const amt of [5, 0]) { const cc = { probe: { state: "ok" }, worker: { status: "ok" }, ...(stop === undefined ? {} : { login_stop: stop }) }, halt = { halted: true, source: "web" };
          const V = { credentials: true, pair: true, order: true, account: true }, one = { reported_at: NOW / 1000, venues: { capital: V }, reconciler: { alive: true }, halt, account: { ok: true, venues: { capital: { ok: true } } }, config: { amounts: { a: amt }, exchanges: { a: "capital" } }, capital_connect: cc };
          const acc = (id) => ({ id, venue: id, name: id, bound: true, halt: {}, account: { ok: true } }), many = { ...one, venues: { capital: V, okx: V }, trade_accounts: [acc("okx"), acc("capital")], config: { amounts: { a: amt }, exchanges: { a: "capital" }, allocations: { a: { capital: amt, okx: 5 } } } };
          const x = world({ env: "cloud" }); x.st.report = one; const say = JSON.stringify(x.run("trStateParts")("halted")), dAll = x.run("(r) => trAcctList(r, (v) => v).filter((a) => trAcctStuck(r, a)).map((a) => a.id).join()")(many), h = H && H(one), wAll = H && H(many).all;
          const ev = x.run("trEventText")("venue_login_blocked", { venue: "capital", reason: "LOCKED" })[1];
          if (!h || h.tells !== (stop !== undefined) || ev !== "tr.ov.evCapLockedNote" + (h.tells ? "Cloud" : "Old")) off5.push("事件列 " + JSON.stringify([stop, ev, h]));
          x.st.report = many; const whole = JSON.stringify(x.run("trStateParts")("halted")); x.st.report = x.run("trAcctLens")(many, "capital"); const lens = JSON.stringify(x.run("trStateParts")("halted"));
          if (/capStopped/.test(whole) || (H && /capHeadStopped/.test(H(many).bits)) || /pausedSome/.test(whole) !== !!(stop && amt) || /capStoppedCloud/.test(lens) !== !!stop) off5.push("範圍 " + JSON.stringify([stop, amt, whole, lens]));
          if (!h || /capStoppedCloud/.test(say) !== (h.bits === "pfHalted,capHeadStopped") || /capStoppedCloud/.test(say) !== !!stop || dAll !== wAll || dAll !== (stop && amt ? "capital" : "")) off5.push(JSON.stringify([stop, amt, h, say, dAll, wAll])); }
        ok("雲端群益登入停了又停著:頁首講停了、全部帳戶那句點名它,兩邊相同(沒設金額也沒部位的不算;主機沒回報的照原本)", !!H && !off5.length, e5 + off5.slice(0, 3).join(" | "));
        const S5 = [["tr.ov.evCapRecovered", "workspace_ov_ev_cap_recovered"], ["cap.unlockOpen", "workspace_cap_unlock_open"], ["cap.unlocked", "workspace_cap_unlocked"], ["capl.stepFail", "workspace_cap_err_generic"]].flatMap(([k, v]) => ["zh", "en"].filter((l) => !DP2[l][k] || DP2[l][k] !== WP2[l][v]).map((l) => l + " " + k)).concat(DP2.zh["tr.capStopped"] === WP2.zh.workspace_cap_head_stopped && DP2.zh["tr.ov.evCapLockedNote"] === WP2.zh.workspace_ov_ev_cap_locked_note ? [] : ["zh 停了／被鎖那句"]);
        ok("群益登入那幾句兩邊同字", !S5.length, S5.join("、")); }
      ok("雲端群益登入停了:帳戶那一列兩邊都是紅的「連接失敗」,〔重新登入〕只有網頁有", !off4.length, off4.join(" | ")); }
    ok("帳戶表 fixture:每個詞、每顆鈕都有案例", Object.keys(dMap).concat("unknown").every((x) => FX.some((c) => c.expect.word === x)) && ["pause", "start", "amt", "rekey", "retest", "cont", "relogin", "confirm", "none"].every((x) => FX.some((c) => c.expect.act === x)));
    const SAME = { "macct.col.state": "workspace_acct_col_state", "macct.col.amt": "workspace_acct_col_amt", "macct.col.eq": "workspace_acct_col_eq", "macct.amtShort": "workspace_acct_amt_short", "macct.why.unconf": "workspace_acct_why_unconf", "macct.why.unconfNosym": "workspace_acct_why_unconf_nosym", "macct.why.hang": "workspace_acct_why_hang", "macct.why.key": "workspace_pf_key_rejected_short", "macct.why.unread": "workspace_acct_why_unread", "macct.why.hlGone": "workspace_acct_why_hl_gone", "macct.why.hlForeign": "workspace_acct_why_hl_foreign", "macct.why.hlCheck": "workspace_acct_why_hl_check", "macct.eqExcl": "workspace_acct_eq_excl", "macct.eqExclN": "workspace_acct_eq_excl_n", "macct.rowAria": "workspace_acct_row_aria",
      "macct.noSignal": "workspace_acct_no_signal_yet", "macct.warm": "workspace_acct_warm", "macct.warmLeft": "workspace_acct_warm_left", "macct.catchClears": "workspace_acct_catch_clears", "macct.also": "workspace_acct_also", "macct.alsoNot": "workspace_acct_also_not", "macct.alsoUser": "workspace_acct_also_user" };
    const off3 = Object.keys(SAME).flatMap((k) => ["zh", "en"].filter((l) => !DP2[l][k] || DP2[l][k] !== WP2[l][SAME[k]]).map((l) => l + " " + k + "=" + JSON.stringify([DP2[l][k], WP2[l][SAME[k]]])));
    ok("帳戶表與存金額＋啟動框的字 zh／en 逐字同網頁(" + Object.keys(SAME).length + " 句)", !off3.length, off3.join(" | ")); }
  // 重開停住、確定沒有部位才換「現在不下單」那句(設計稽核 §3.8):任何一項不知道就照舊
  { const S = (o) => Object.assign({ self_ledger: true, last_reconcile: { ledger: {} }, order_errors: [], halt: {} }, o || {}), UN = { kind: "order_unconfirmed", park_id: "p1" };
    const row = (id, o) => Object.assign({ id, bound: true, last_reconcile: { ledger: {} }, order_unconfirmed: [] }, o || {}), M = (...rows) => S({ trade_accounts: rows });
    const CASES = [["帳本是空的", S(), true], ["帳本留著 0", S({ last_reconcile: { ledger: { TXF: { size: 0, side: "long" } } } }), true], ["有部位", S({ last_reconcile: { ledger: { BTCUSDT: { size: 0.1, side: "long" } } } }), false],
      ["帳本那一格看不懂", S({ last_reconcile: { ledger: { BTCUSDT: { side: "long" } } } }), false], ["沒讀到帳本", S({ last_reconcile: null }), false], ["帳本欄是 null", S({ last_reconcile: { ledger: null } }), false],
      ["不是只看自己帳本的主機", S({ self_ledger: null }), false], ["有結果不明的單", S({ order_errors: [UN] }), false], ["結果不明已解除", S({ order_errors: [UN, { ...UN, released: true }] }), true], ["下單錯誤沒讀到", S({ order_errors: null }), false],
      ["暫停原因是結果不明", S({ halt: { halted: true, reason: "[order_unconfirmed_unparked] BTCUSDT: x" } }), false],
      ["多帳戶每個都沒部位", M(row("okx"), row("okx__a2")), true], ["多帳戶、看著沒部位的那個,別的帳戶有部位", Object.assign(M(row("okx"), row("okx__a2", { last_reconcile: { ledger: { BTCUSDT: { size: 1, side: "short" } } } })), { __acct: "okx", last_reconcile: { ledger: {} }, order_unconfirmed: [] }), false],
      ["多帳戶有一個有部位", M(row("okx"), row("okx__a2", { last_reconcile: { ledger: { BTCUSDT: { size: 1, side: "short" } } } })), false],
      ["多帳戶有一個沒讀到帳本", M(row("okx"), row("okx__a2", { last_reconcile: null })), false], ["多帳戶有一個有結果不明的單", M(row("okx"), row("okx__a2", { order_unconfirmed: [{ park_id: "x" }] })), false], ["多帳戶有一個沒帶結果不明那格", M(row("okx"), row("okx__a2", { order_unconfirmed: undefined })), false]];
    const run = (f) => CASES.filter(([, r, want]) => f(r) !== want).map((c) => c[0]);
    let d = null, w = null, e4 = "";
    try { d = run(new Function("trMulti", ["trHaltUnconfirmedSym", "trLedgerFlat", "trMs", "trParkAcct", "trParkEnds", "trNoUnconfirmed", "trRestartFlat"].map(cutD).join("\n") + "\nreturn trRestartFlat;")((r) => !!r.trade_accounts)); } catch (e) { e4 += " 電腦版:" + e.message; }
    try { w = run(new Function("pfMultiRaw", ["pfHaltUnconfirmedSym", "pfHaltFillSym", "ovHangKeys", "stampMs", "pfParkAcct", "pfNoUnconfirmed", "pfRestartFlat"].map(cutW).join("\n") + "\nreturn pfRestartFlat;")((r) => !!r.trade_accounts)); } catch (e) { e4 += " 網頁:" + e.message; }
    ok("重開停住、沒有部位的判斷(" + CASES.length + " 案例)兩邊都對", !!d && !!w && !d.length && !w.length, e4 + JSON.stringify([d, w]));
    ok("接線:三句都只在沒有部位時換(看著全部帳戶、鈕在每一列的那組也是)", /trRestartFlat\(r\) \? \(rows \? "tr\.cloud\.restartStoppedFlatRows" : "tr\.cloud\.restartStoppedFlat"\) : rows \? "tr\.cloud\.restartStoppedRows" : "tr\.cloud\.restartStopped"/.test(desk) && /trRestartFlat\(r\) \? \(rows \? "tr\.restartStoppedLocalFlatRows" : "tr\.restartStoppedLocalFlat"\) : rows \? "tr\.restartStoppedLocalRows" : "tr\.restartStoppedLocal"/.test(desk) && /flat \? I18N\.pfPausedRestartFlatRows : I18N\.pfPausedRestartRows\) : flat \? I18N\.pfPausedRestartFlat : I18N\.pfPausedRestart\b/.test(web)); }
  // 出入金的帳戶名(圖上記號、hover、表、小框、blocked_by 都走 trFlVenue／ovFlVenue):帳戶清單的名字;沒取名的在清單那一層就補好(交易所名、接序號,跳過別人取走的);已經解除的寫「（已解除）」、不接序號;不露內部 id
  { const ta = (...a) => a.map(([id, name]) => ({ id, bound: true, ...(name ? { name } : {}) })), CASES = [
      ["加開帳戶有名字", { trade_accounts: ta(["sinopac"], ["sinopac__a5", "小台"]) }, ["sinopac", "sinopac__a5"], ["V-sinopac", "小台"]],
      ["原本那個帳戶也有名字", { trade_accounts: ta(["okx", "主帳"], ["okx__a2", "副帳"]) }, ["okx", "okx__a2"], ["主帳", "副帳"]],
      ["同一家兩個都沒取名", { trade_accounts: ta(["okx"], ["okx__a2"], ["bybit"]) }, ["okx", "okx__a2", "bybit"], ["V-okx", "V-okx 2", "V-bybit"]],
      ["回報把沒取名的都寫成交易所名", { trade_accounts: ta(["okx", "V-okx"], ["okx__a2", "V-okx"], ["okx__a3"]) }, ["okx", "okx__a2", "okx__a3"], ["V-okx", "V-okx 2", "V-okx 3"]],
      ["名字被別人取走就跳過(不分大小寫)", { trade_accounts: ta(["okx"], ["okx__a2", "v-OKX 2"], ["okx__a3"], ["okx__a4", "V-okx"]) }, ["okx", "okx__a2", "okx__a3", "okx__a4"], ["V-okx 3", "v-OKX 2", "V-okx 4", "V-okx"]],
      ["已解除的加開帳戶", { trade_accounts: ta(["okx"]) }, ["okx", "sinopac__a5"], ["V-okx", "V-sinopac（已解除）"]],
      ["已解除的跟還在的同一家", { trade_accounts: ta(["okx"], ["okx__a3"]) }, ["okx", "okx__a2", "okx__a3", "okx__a4"], ["V-okx", "V-okx（已解除）", "V-okx 2", "V-okx（已解除）"]],
      ["回報不是多帳戶", { venues: {} }, ["okx", "okx__a2"], ["V-okx", "V-okx（已解除）"]],
      ["模擬帳戶", { trade_accounts: ta(["okx"], ["paper__a2"]) }, ["okx", "paper__a2"], ["V-okx", "V-paper"]]];
    let dF = null, wF = null, e3 = "";
    try { const G = { TR: { ov: {} }, trReport: () => G.rep, rep: null, PAPER: "paper", SINOPAC_LOCAL_ON: true, CX_VENUES: { okx: { label: "V-okx" }, bybit: { label: "V-bybit" } }, t: (k, v) => ({ "cx.paperShort": "V-paper", "sp.venue": "V-sinopac" })[k] || (k === "macct.gone" ? DP2.zh[k].replace("{name}", v.name) : k) };
      const names = ["TR_ACCT_SCOPED_RE", "TR_ACCT_ID_RE"].map((n) => new RegExp("^const " + n + " = [^\n]*", "m").exec(desk)[0]).concat(["trMulti", "trAcctVenue", "trAcctSeq", "trAcctNameClean", "trAcctFillNames", "trAcctList", "trAcctName", "trVenueLabel", "trFlRows", "trFlVenue"].map((n) => cutD(n) || new RegExp("^const " + n + " = [^\n]*", "m").exec(desk)[0]));
      const f = new Function(...Object.keys(G), names.join("\n") + "\nreturn { fl: trFlVenue, label: trVenueLabel };")(...Object.values(G));
      dF = (rep, vs) => { G.rep = rep; G.TR.ov.perf = { flows: vs.map((venue) => ({ venue })), markable_venues: [] }; return vs.map(f.fl); }; dF.label = (rep, id) => { G.rep = rep; return f.label(id, true); }; } catch (e) { e3 += " 電腦版:" + e.message; }
    try { const G = { OV: { perf: {} }, cxSpec: (id) => (/__a/.test(id) ? {} : { label: "V-" + id }), pfVenueShort: null, rows: [], I18N: { ovFlPaper: "V-paper", pfAcctGone: WP2.zh.workspace_acct_gone }, tplText: (s, o) => s.replace("{name}", o.name) }, S = { rep: null };
      G.ovFlowRows = () => G.OV.perf.data.flows; delete G.rows; G.S = S;
      const cs = ["PF_ACCT_SCOPED_RE", "PF_ACCT_ID_RE"].map((n) => new RegExp("const " + n + " = [^\n]*").exec(web)[0]);
      G.pfVenueShort = undefined; delete G.pfVenueShort;
      const f = new Function(...Object.keys(G), cs.concat(["pfMultiRaw", "pfAcctVenue", "pfAcctSeq", "pfAcctNameClean", "venueLabel", "pfAcctFillNames", "pfAcctListOf", "ovFlVenue"].map(cutW)).join("\n").replace(/\bpfRaw\b/g, "S.rep")
        + "\nfunction pfAccts() { return pfMultiRaw(S.rep) ? pfAcctListOf(S.rep) : []; } function pfMulti() { return pfMultiRaw(S.rep); } function pfAcctById(id) { return pfAccts().filter((a) => a.id === id)[0] || null; } function pfVenueShort(id) { return venueLabel(id); } function cxVenueName(id) { return venueLabel(id); }\nreturn { fl: ovFlVenue, label: venueLabel };")(...Object.values(G));
      wF = (rep, vs) => { S.rep = rep; G.OV.perf.data = { flows: vs.map((venue) => ({ venue })), markable_venues: [] }; return vs.map(f.fl); }; wF.label = (rep, id) => { S.rep = rep; return f.label(id); }; } catch (e) { e3 += " 網頁:" + e.message; }
    const off = (f) => CASES.flatMap(([n, rep, vs, want]) => { const got = f(rep, vs); return JSON.stringify(got) === JSON.stringify(want) ? [] : [n + ":" + JSON.stringify(got)]; });
    ok("出入金的帳戶名(電腦版 trFlVenue)= 案例表", !!dF && !off(dF).length, e3 + (dF ? off(dF).join(" | ") : ""));
    ok("出入金的帳戶名(網頁 ovFlVenue)= 案例表", !!wF && !off(wF).length, e3 + (wF ? off(wF).join(" | ") : ""));
    const L = [[{ trade_accounts: ta(["okx"], ["okx__a2", "副帳"]) }, "okx__a2", "副帳"], [{ trade_accounts: ta(["okx"]) }, "okx__a2", "V-okx"], [null, "okx__a2", "V-okx"], [null, "okx", "V-okx"]];
    ok("交易所名那一支收到加開帳戶的 id:清單的名字,沒有就交易所名(兩邊)", !!dF && !!wF && L.every(([rep, id, want]) => dF.label(rep, id) === want && wF.label(rep, id) === want), !dF || !wF ? e3 : JSON.stringify(L.map(([rep, id]) => [dF.label(rep, id), wF.label(rep, id)]))); }
  // H1 新字串:整機啟動框「也會恢復」裡舊版留下的剛新增帳戶寫「新增後沒啟動過」(macct.alsoAdded ↔ workspace_acct_also_added)
  { const bad = ["zh", "en"].filter((l) => !DP2[l]["macct.alsoAdded"] || DP2[l]["macct.alsoAdded"] !== WP2[l]["workspace_acct_also_added"]).map((l) => l + " " + JSON.stringify([DP2[l]["macct.alsoAdded"], WP2[l]["workspace_acct_also_added"]]));
    ok("多帳戶 §0 H1:macct.alsoAdded ↔ workspace_acct_also_added zh／en 逐字相同", !bad.length, bad.join(" | ")); } }

/* 多帳戶 F(設計稽核 M9;程式稽核 r2 N5):帳戶類拒收句一碼一句進 parity。兩個視角各一張表:
   本機 TR_ACCT_REFUSE_KEY、雲端 TR_ACCT_REFUSE_KEY_C(設計稽核 r2 §4.3 A 案)每一碼 ↔ 網頁 pfAcctRefuse 那一碼的 I18N 鍵;另比同名(dupName／dupNameC)與解除框 ubX0。
   zh／en 逐字同網頁,唯一的全域放行是 en 撇號 ’ 與 '。其餘差異一句一筆登記在 ACCT_REFUSE_SUB:〔網頁片段 → 電腦版片段〕＋理由,
   網頁句要真的含那個片段、套完要等於電腦版句;不准用整批換主詞的規則(雲端視角不是「這台電腦」)。只有電腦版的碼登記在 *_DESK_ONLY */
{ const ACCT_REFUSE_PAIRS = { SAME_ACCOUNT: ["macct.rej.same", "pfAcctSame"], ACCOUNT_ID_UNREADABLE: ["macct.rej.idUnreadable", "pfAcctIdUnreadable"], SINGLE_ONLY: ["macct.rej.unavailable", "pfAcctUnavailable"],
    MULTI_ACCOUNT_UNAVAILABLE: ["macct.rej.unavailable", "pfAcctUnavailable"], ACCOUNT_LIMIT: ["macct.rej.limit", "pfAcctLimit"], NO_ACCOUNT: ["macct.rej.gone", "pfAcctRejGone"], NOT_MULTI_ACCOUNT: ["macct.rej.notMulti", "pfAcctRejNotMulti"],
    MACHINE_HALTED: ["macct.rej.halted", "pfAcctRejHalted"], RESTART_STOPPED: ["macct.rej.restart", "pfAcctRejRestart"], ONE_PER_MACHINE: ["macct.rej.one", "pfAcctRejOne"], OS_UNSUPPORTED: ["macct.rej.os", "pfAcctRejOs"],
    UNBIND_BUSY: ["macct.rej.unbindBusy", "pfAcctUnbindBusy"], CLOSING: ["tr.ub.busy", "ubBusy"], ACCOUNT_SETUP: ["cap.pending", "spSetup"], WALLET_DEAD: ["tr.hl.haltGone", "hlHaltGone"],
    NO_RECONCILER: ["tr.startRefused", "pfRejNotStarted"], ACCOUNTS_NOT_RUN: ["tr.startRefused", "pfRejNotStarted"], START_ONE_UNSUPPORTED: ["macct.changed", "pfAcctChanged"], ACCOUNT_MISMATCH: ["macct.rej.mismatch", "pfAcctRejMismatch"], UPDATE_APP: ["macct.rej.updateApp", "pfAcctRejUpdateApp"], BAD_NAME: ["macct.rej.badName", "pfAcctRejBadName"] };
  const ACCT_REFUSE_PAIRS_C = { SINGLE_ONLY: ["macct.rej.unavailableC", "pfAcctUnavailable"], MULTI_ACCOUNT_UNAVAILABLE: ["macct.rej.unavailableC", "pfAcctUnavailable"], ACCOUNT_LIMIT: ["macct.rej.limitC", "pfAcctLimit"],
    NO_ACCOUNT: ["macct.rej.goneC", "pfAcctRejGone"], NOT_MULTI_ACCOUNT: ["macct.rej.notMultiC", "pfAcctRejNotMulti"], MACHINE_HALTED: ["macct.rej.haltedC", "pfAcctRejHalted"], RESTART_STOPPED: ["macct.rej.restartC", "pfAcctRejRestart"],
    ONE_PER_MACHINE: ["macct.rej.oneC", "pfAcctRejOne"], OS_UNSUPPORTED: ["macct.rej.osC", "pfAcctRejOs"] };
  const ACCT_REFUSE_EXTRA = [["macct.rej.sameNoName", "pfAcctSameNoName"], ["macct.rej.unbindBusyAny", "pfAcctUnbindBusyAny"],   // 沒點名帳戶的那一句
    ["macct.rej.oldC", "pfAcctUpdateFirst"],   // 新增帳戶被拒、雲端主機的程式太舊
    ["macct.changed", "pfAcctChanged"], ["macct.dupName", "pfAcctDupName"], ["macct.dupNameC", "pfAcctDupName"], ["macct.ubX0", "pfAcctUbX0"]];                   // 改名撞名(兩個視角各一句)、解除框(兩個視角共用一句)
  const ACCT_REFUSE_DESK_ONLY = ["UPDATE_WORKSPACE", "INCOMPLETE_PAIR", "LIB_BROKEN", "REJECTED"];   // 本機金鑰閘與舊 workspace lib(網頁的新增走雲端連接框,不經這張表)
  const ACCT_REFUSE_DESK_ONLY_C = ["UPDATE_WORKSPACE"];   // 雲端主機的程式太舊 → 更新雲端主機(網頁的 _rej_update_app 講頁面太舊,沒有對應句)
  const PC = "本機視角:機器就是這台電腦", CL = "雲端視角 A 案:電腦版的「這台」會被讀成這台電腦,寫「雲端主機」", POLL = "電腦版自己輪詢,沒有頁面可重新整理";   // ubX0 兩邊已同一句(網頁 025 輪),不登記
  const ACCT_REFUSE_SUB = {
    "zh:macct.rej.unavailable": [["這台主機", "這台電腦", PC]],
    "zh:macct.rej.limit": [["這台", "這台電腦", PC]],
    "zh:macct.rej.gone": [["這台主機", "這台電腦", PC], ["，重新整理頁面。", "。", POLL]],
    "zh:macct.rej.notMulti": [["這台主機", "這台電腦", PC], ["，重新整理頁面。", "。", POLL]],
    "zh:macct.rej.halted": [["整台主機", "整台電腦", PC]],
    "zh:macct.rej.restart": [["主機重開", "Blave 重開", "本機視角:重開的是 Blave(電腦版)"]],
    "zh:macct.rej.one": [["這台主機", "這台電腦", PC]],
    "zh:macct.rej.os": [["這台主機", "這台電腦", PC]],
    "zh:macct.rej.mismatch": [["重新整理頁面再試", "過幾秒再試", POLL]],
    "zh:macct.rej.updateApp": [["頁面版本太舊，重新整理後再試。", "這一版 Blave 太舊，更新後再試。", "要更新的是 Blave app,網頁是重新整理頁面"]],
    "zh:macct.dupName": [["這台", "這台電腦", PC]],
    "en:macct.rej.unavailable": [["This machine", "This computer", PC]],
    "en:macct.rej.limit": [["This machine", "This computer", PC]],
    "en:macct.rej.gone": [["this machine", "this computer", PC], [" Refresh the page.", "", POLL]],
    "en:macct.rej.notMulti": [["This machine", "This computer", PC], [" Refresh the page.", "", POLL]],
    "en:macct.rej.halted": [["The whole machine", "This whole computer", PC]],
    "en:macct.rej.restart": [["The machine", "Blave", "本機視角:重開的是 Blave(電腦版)"]],
    "en:macct.rej.one": [["This machine already has a {venue} account", "This computer already has an account on {venue}", PC + ";en 冠詞(設計稽核 r3 R3,「a OKX」;網頁同句是舊帳)"]],
    "en:macct.rej.os": [["this machine's", "this computer's", PC]],
    "en:macct.rej.mismatch": [["Refresh the page and try again", "Try again in a few seconds", POLL]],
    "en:macct.rej.updateApp": [["This page is out of date. Refresh and try again.", "This version of Blave is out of date. Update and try again.", "要更新的是 Blave app,網頁是重新整理頁面"]],
    "zh:macct.rej.unavailableC": [["這台主機", "雲端主機", CL]],
    "zh:macct.rej.limitC": [["這台", "雲端主機", CL]],
    "zh:macct.rej.goneC": [["這台主機", "雲端主機", CL], ["，重新整理頁面。", "。", POLL]],
    "zh:macct.rej.notMultiC": [["這台主機", "雲端主機", CL], ["，重新整理頁面。", "。", POLL]],
    "zh:macct.rej.haltedC": [["整台主機", "整台雲端主機", CL]],
    "zh:macct.rej.restartC": [["主機重開", "雲端主機重開", CL]],
    "zh:macct.rej.oneC": [["這台主機", "雲端主機", CL]],
    "zh:macct.rej.osC": [["這台主機", "雲端主機", CL]],
    "zh:macct.dupNameC": [["這台", "雲端主機", CL]],
    "en:macct.rej.unavailableC": [["This machine", "The cloud machine", CL]],
    "en:macct.rej.limitC": [["This machine", "The cloud machine", CL]],
    "en:macct.rej.goneC": [["this machine", "the cloud machine", CL], [" Refresh the page.", "", POLL]],
    "en:macct.rej.notMultiC": [["This machine", "The cloud machine", CL], [" Refresh the page.", "", POLL]],
    "en:macct.rej.haltedC": [["The whole machine", "The whole cloud machine", CL]],
    "en:macct.rej.restartC": [["The machine", "The cloud machine", CL]],
    "en:macct.rej.oneC": [["This machine already has a {venue} account", "The cloud machine already has an account on {venue}", CL + ";en 冠詞(設計稽核 r3 R3)"]],
    "en:macct.rej.osC": [["this machine's", "the cloud machine's", CL]],
  };
  const deskSrc = desk, keyMapOf = (name) => (0, eval)("(" + ((new RegExp("const " + name + " = (\\{[\\s\\S]*?\\});").exec(deskSrc) || [, "{}"])[1]) + ")");
  const dKeyMap = keyMapOf("TR_ACCT_REFUSE_KEY"), dKeyMapC = keyMapOf("TR_ACCT_REFUSE_KEY_C");
  const poAll3 = (file) => { const o = {}; if (!fs.existsSync(file)) return o; for (const m of fs.readFileSync(file, "utf8").matchAll(/^msgid "((?:[^"\\]|\\.)+)"\nmsgstr ((?:"(?:[^"\\]|\\.)*"(?:\n|$))+)/gm)) o[JSON.parse('"' + m[1] + '"')] = m[2].trim().split("\n").map((x) => JSON.parse(x)).join(""); return o; };
  const DP = { zh: poAll3(path.join(__dirname, "..", "shell", "i18n", "zh.po")), en: poAll3(path.join(__dirname, "..", "shell", "i18n", "en.po")) };
  const WP = { zh: poAll3(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po")), en: poAll3(path.join(webDir, "app", "translations", "en", "LC_MESSAGES", "messages.po")) };
  const wI = {}; for (const m of web.matchAll(/^\s+(\w+): (?:"\{\{ _\('([^']+)'\) \}\}"|\{\{ _\('([^']+)'\) \| tojson \}\}),?$/gm)) if (!(m[1] in wI)) wI[m[1]] = m[2] || m[3];
  const ap = (x) => String(x || "").replace(/[’]/g, "'");
  const wRef = (() => { const i = web.indexOf("        function pfAcctRefuse("); return i < 0 ? "" : web.slice(i, web.indexOf("\n        }\n", i)); })();
  const bad = [], used = new Set();
  const codesOf = (map, pairs, only, tag) => Object.keys(map).forEach((c) => {
    if (only.includes(c)) return;
    const pr = pairs[c];
    if (!pr) { bad.push(tag + " 沒配對 " + c); return; }
    if (map[c] !== pr[0]) bad.push(tag + " " + c + " 電腦版鍵 " + map[c] + " ≠ 表上 " + pr[0]);
    if (wRef.indexOf(pr[1]) < 0) bad.push(tag + " " + c + " 網頁 pfAcctRefuse 沒用 " + pr[1]);
  });
  codesOf(dKeyMap, ACCT_REFUSE_PAIRS, ACCT_REFUSE_DESK_ONLY, "本機");
  codesOf(dKeyMapC, ACCT_REFUSE_PAIRS_C, ACCT_REFUSE_DESK_ONLY_C, "雲端");
  const pairsAll = Object.values(ACCT_REFUSE_PAIRS).concat(Object.values(ACCT_REFUSE_PAIRS_C), ACCT_REFUSE_EXTRA).filter((p, i, a) => a.findIndex((q) => q[0] === p[0]) === i);
  pairsAll.forEach(([d, w]) => ["zh", "en"].forEach((l) => {
    const dv = DP[l][d], wv = wI[w] && WP[l][wI[w]], k = l + ":" + d, subs = ACCT_REFUSE_SUB[k];
    if (!dv || !wv) { bad.push(l + " 缺字 " + d + "/" + w); return; }
    if (subs) used.add(k);
    if (subs && ap(dv) === ap(wv)) { bad.push(k + " 已經一樣了,從 ACCT_REFUSE_SUB 拿掉"); return; }
    let x = ap(wv);
    for (const [from, to, why] of subs || []) {
      if (!why) bad.push(k + " 登記沒寫理由");
      if (x.indexOf(ap(from)) < 0) { bad.push(k + " 網頁句沒有「" + from + "」(網頁改字了?)"); return; }
      x = x.replace(ap(from), ap(to));
    }
    if (x !== ap(dv)) bad.push(k + "=" + JSON.stringify(dv) + " vs " + w + "=" + JSON.stringify(wv) + (subs ? "(套登記後 " + JSON.stringify(x) + ")" : ""));
  }));
  Object.keys(ACCT_REFUSE_SUB).forEach((k) => { if (!used.has(k)) bad.push(k + " 登記了卻沒有配對(拿掉)"); });
  // 雲端視角走得到、又沒換成雲端句的碼(落回本機那張表):句子裡不准有這台電腦／Blave 重開(N5)
  const cloudFallback = Object.keys(dKeyMap).filter((c) => !Object.prototype.hasOwnProperty.call(dKeyMapC, c) && !["INCOMPLETE_PAIR", "LIB_BROKEN", "REJECTED"].includes(c));
  cloudFallback.forEach((c) => ["zh", "en"].forEach((l) => { const v = DP[l][dKeyMap[c]] || ""; if (/電腦|computer|Blave 重開|Blave restarted/i.test(v)) bad.push("雲端落回本機句 " + c + " " + l + " 講這台電腦:" + v); }));
  ["zh", "en"].forEach((l) => Object.values(dKeyMapC).concat(["macct.dupNameC", "macct.ubX0"], Object.values(keyMapOf("TR_AMR_NOTE_C"))).forEach((d) => { if (/電腦|computer/i.test(DP[l][d] || "")) bad.push("雲端句 " + l + " " + d + " 講這台電腦"); }));
  if (!/TR\.env === "cloud" \? "macct\.dupNameC" : "macct\.dupName"/.test(deskSrc)) bad.push("改名撞名沒照視角挑 dupNameC／dupName");
  // 帳戶事件說明句(accounts_runtime_missing;程式稽核 r3 P3):雲端那一組每個 reason 都有、照視角挑
  const amr = keyMapOf("TR_AMR_NOTE"), amrC = keyMapOf("TR_AMR_NOTE_C");
  if (JSON.stringify(Object.keys(amr).sort()) !== JSON.stringify(Object.keys(amrC).sort()) || !Object.keys(amrC).length) bad.push("TR_AMR_NOTE_C 跟 TR_AMR_NOTE 的 reason 不同:" + JSON.stringify([Object.keys(amr), Object.keys(amrC)]));
  if (!/const M = TR\.env === "cloud" \? TR_AMR_NOTE_C : TR_AMR_NOTE;/.test(deskSrc)) bad.push("帳戶事件說明句沒照視角挑 TR_AMR_NOTE_C");
  // 繞過兩張表、直接寫本機句的地方(雲端視角也會走到):一律照視角挑(例:帳戶不在了那句 macct.rej.gone／goneC)
  const direct = deskSrc.match(/t\("macct\.rej\.(?:unavailable|gone|notMulti|halted|restart|one|os)"/g); if (direct) bad.push("直接寫本機句、沒照視角挑:" + direct.join(","));
  if (!/TR\.env === "cloud" && Object\.prototype\.hasOwnProperty\.call\(TR_ACCT_REFUSE_KEY_C, rf\.code\) \? TR_ACCT_REFUSE_KEY_C\[rf\.code\] : TR_ACCT_REFUSE_KEY\[rf\.code\]/.test(deskSrc)) bad.push("拒收句沒照視角挑 TR_ACCT_REFUSE_KEY_C");
  /* MULTI_ACCOUNT_UNAVAILABLE 兩個意思:新增帳戶 = 現在不能新增;其他帳戶指令 = 帳戶狀態剛變了。兩邊的函式各跑一次新增／不是新增 */
  { const wFn = (() => { const i = web.indexOf("        const PF_ACCT_REFUSE_RE ="); return web.slice(i, web.indexOf("\n        }\n", i) + 11); })(), I18N = new Proxy({}, { get: (_, k) => k });
    const wOf = (os, ver) => new Function("I18N", "pfAcctById", "tplText", "pfAcctMax", "cxVenueFill", "cxVenueName", "pfAcctVenue", "pfOsType", "pfRaw", wFn + "; return pfAcctRefuse;")(I18N, () => null, (x) => x, () => 5, (x) => x, (x) => x, (x) => x, os, { workspace_version: ver }), wRun = wOf("linux");
    const cutD = (n) => deskSrc.slice(deskSrc.indexOf("function " + n + "("), deskSrc.indexOf("\n}\n", deskSrc.indexOf("function " + n + "(")) + 3), reD = /^const TR_ACCT_REFUSE_RE = [^\n]*/m.exec(deskSrc)[0];
    const dRun = (env, os, ver) => new Function("TR", "t", "TR_ACCT_REFUSE_KEY", "TR_ACCT_REFUSE_KEY_C", "trReport", "trAcctList", "trTidyZh", "TR_ACCT_MAX", "trSendError", "TR_ACCT_ID_RE", reD + /^function trAcctRefuse\([^\n]*/m.exec(deskSrc)[0] + cutD("trAcctRefuseText") + "; return trAcctRefuseText;")({ env, st: { cloud: { machine: { os_type: os } } } }, (k) => k, dKeyMap, dKeyMapC, () => ({ workspace_version: ver }), () => [], (x) => x, 5, () => "GENERIC", /^x$/);
    const E = "MULTI_ACCOUNT_UNAVAILABLE", w = [wRun(E, null, true).text, wRun(E, null).text, wRun(E, { id: "okx__a2" }, false).text], d = ["local", "cloud"].map((e) => ["add", "save", "start", "stop"].map((k) => dRun(e)({ ok: false, error: E }, k)));
    if (JSON.stringify(w) !== JSON.stringify(["pfAcctUnavailable", "pfAcctChanged", "pfAcctChanged"]) || JSON.stringify(d) !== JSON.stringify([["macct.rej.unavailable", "macct.changed", "macct.changed", "macct.changed"], ["macct.rej.unavailableC", "macct.changed", "macct.changed", "macct.changed"]]))
      bad.push(E + " 沒照是不是新增帳戶分兩句:" + JSON.stringify([w, d]));
    // 新增帳戶、雲端主機的程式真的太舊:兩邊同一組案例,同時講先更新或同時不講
    const OLD = "2026-12-09", SO = "SINGLE_ONLY: this machine keeps one exchange account in this version", cases = [[E, "linux", OLD, 1], [E, "linux", "2026-12-30", 1], [E, "linux", "2026-12-30-b", 0], [E, "linux", "2027-01-05", 0],
      [E, "linux", undefined, 0], [E, "linux", "dev", 0], [E, "windows", OLD, 0], [E, null, OLD, 0], [SO, "linux", OLD, 0], ["SINGLE_ONLY: cannot be added here until blave agent is updated", "linux", OLD, 1], ["UPDATE_WORKSPACE", "linux", undefined, 1]];
    cases.forEach(([err, os, ver, first]) => { const a = [wOf(os, ver)(err, null, true).text, dRun("cloud", os, ver)({ ok: false, error: err }, "add")], want = first ? ["pfAcctUpdateFirst", "macct.rej.oldC"] : ["pfAcctUnavailable", "macct.rej.unavailableC"];
      if (JSON.stringify(a) !== JSON.stringify(want)) bad.push("主機太舊那句兩邊不同:" + JSON.stringify([err, os, ver, a])); }); }
  const codes = Object.keys(dKeyMap);
  ok("多帳戶(設計稽核 M9／程式稽核 r2 N5):帳戶類拒收句兩個視角一碼一句同網頁 pfAcctRefuse(zh／en;只放過撇號,其餘 " + Object.keys(ACCT_REFUSE_SUB).length + " 句逐句登記;雲端句不講這台電腦;電腦版獨有本機 "
    + ACCT_REFUSE_DESK_ONLY.length + "／雲端 " + ACCT_REFUSE_DESK_ONLY_C.length + " 碼)",
    codes.length === 25 && Object.keys(dKeyMapC).length === 10 && !bad.length && Object.keys(ACCT_REFUSE_PAIRS).every((c) => codes.includes(c)) && Object.keys(ACCT_REFUSE_PAIRS_C).every((c) => c in dKeyMapC), bad.join(" | ")); }

/* 啟動前就被主機退回、什麼都沒改變的那幾碼:兩邊寫同一句,碼要一樣(UPDATE_RUNNING 是電腦版另一句) */
{ const set = (x) => (x ? x[1].split("|").filter((c) => c !== "UPDATE_RUNNING").sort().join() : ""), d = set(/^const TR_UPDATE_RUNNING_RE = \/[^(]*\(\?:[^)]*\)\?\(([A-Z_|]+)\)/m.exec(desk)), w = set(/\(\?:(PAUSE_NOT_WRITTEN[A-Z_|]*)\)\\b\/\.test\([^\n]*return I18N\.pfRejNotStarted;/.exec(web)), one = /if \((\[[^\]]+\])\.indexOf\(rc\.code\) >= 0\) return t\("tr\.startRefused"\);/.exec(desk);
  ok("啟動被主機退回、什麼都沒改變的代碼:兩邊同一組、同一句", !!d && d === w && !!one && JSON.parse(one[1]).sort().join() === d, [d, w, one && one[1]]); }

/* 設計稽核 r3 R1:整機暫停、部分帳戶 holds_all 時頁首那句——電腦版 macct.head.pausedSome／N 是一整句,網頁拆成狀態詞 workspace_pf_halted ＋「 · 」＋後半句,zh／en 逐字同 */
{ const poR = (file) => { const o = {}; if (!fs.existsSync(file)) return o; for (const m of fs.readFileSync(file, "utf8").matchAll(/^msgid "((?:[^"\\]|\\.)+)"\nmsgstr ((?:"(?:[^"\\]|\\.)*"(?:\n|$))+)/gm)) o[JSON.parse('"' + m[1] + '"')] = m[2].trim().split("\n").map((x) => JSON.parse(x)).join(""); return o; };
  const bad = [];
  ["zh", "en"].forEach((l) => { const D = poR(path.join(__dirname, "..", "shell", "i18n", l + ".po")), W = poR(path.join(webDir, "app", "translations", l, "LC_MESSAGES", "messages.po"));
    [["macct.head.pausedSome", "workspace_acct_head_paused_some"], ["macct.head.pausedSomeN", "workspace_acct_head_paused_some_n"]].forEach(([d, w]) => {
      const want = W.workspace_pf_halted && W[w] ? W.workspace_pf_halted + " · " + W[w] : null;
      if (!D[d] || D[d] !== want) bad.push(l + " " + d + "=" + JSON.stringify(D[d]) + " vs " + JSON.stringify(want)); }); });
  ok("整機暫停、部分帳戶連平倉停損也停:電腦版 pausedSome／N = 網頁 workspace_pf_halted · workspace_acct_head_paused_some／_n(zh／en)", !bad.length, bad.join(" | "));
  // 第四輪稽核 P3:每個連著的帳戶都連平倉停損也停 → 兩邊都寫全停那句(電腦版 tr.head.pausedAll、網頁 pfStopBit),不寫帳戶數。網頁照這個形狀寫在 pfPausedBits 全部帳戶那段之前
  const dAll = /if \(held\.length === list\.filter\(\(a\) => a\.bound !== false\)\.length\) return t\("tr\.head\.pausedAll"\);/.test(desk);
  const wPb = (() => { const i = web.indexOf("function pfPausedBits("); return i < 0 ? "" : web.slice(i, web.indexOf("\n        }\n", i)); })();
  const wAll = /if \(!lens && some\.length && some\.length === [^\n]*\) return \[pfStopBit\(\)\];/.test(wPb) && wPb.search(/if \(!lens && some\.length && some\.length ===/) < wPb.search(/if \(!lens && some\.length\) \{/);
  ok("每個連著的帳戶都連平倉停損也停:兩邊都寫全停那句、不寫帳戶數(電腦版 trPausedSomeText ↔ 網頁 pfPausedBits)", dAll && wAll, "電腦版 " + dAll + " / 網頁 " + wAll); }

/* 多帳戶暫停框的字(canon confirm-modal › 暫停框(多帳戶主機)):帳戶範圍拆兩段＋整機「所有帳戶的部位」那句,zh 逐字同網頁。
   en:macct.stopNamed、macct.stopAllSelf2 照電腦版 tr.stopChoice／tr.stopChoiceSelf 的句型(電腦版整機那組的 en 本來就跟網頁不同),登記成 en 偏離 */
{ const poP = (file) => { const o = {}; if (!fs.existsSync(file)) return o; for (const m of fs.readFileSync(file, "utf8").matchAll(/^msgid "((?:[^"\\]|\\.)+)"\nmsgstr ((?:"(?:[^"\\]|\\.)*"(?:\n|$))+)/gm)) o[JSON.parse('"' + m[1] + '"')] = m[2].trim().split("\n").map((x) => JSON.parse(x)).join(""); return o; };
  const D = { zh: poP(path.join(__dirname, "..", "shell", "i18n", "zh.po")), en: poP(path.join(__dirname, "..", "shell", "i18n", "en.po")) };
  const W = { zh: poP(path.join(webDir, "app", "translations", "zh", "LC_MESSAGES", "messages.po")), en: poP(path.join(webDir, "app", "translations", "en", "LC_MESSAGES", "messages.po")) };
  const PAIRS = [["macct.stopLead", "workspace_acct_stop_all_self", true], ["macct.stopNamed", "workspace_acct_stop_choice_named", false], ["macct.stopAllSelf2", "workspace_acct_stop_all_self_freeze_2", false]];
  const bad = [];
  PAIRS.forEach(([d, w, en]) => (en ? ["zh", "en"] : ["zh"]).forEach((l) => { const dv = l === "zh" ? D.zh[d] : D.en[d], wv = W[l][w]; if (!dv || !wv || dv.replace(/[’]/g, "'") !== wv.replace(/[’]/g, "'")) bad.push(l + " " + d + "=" + JSON.stringify(dv) + " vs " + w + "=" + JSON.stringify(wv)); }));
  PAIRS.filter((x) => !x[2]).forEach(([d]) => { if (!D.en[d]) bad.push("en 缺 " + d); });
  ok("多帳戶暫停框:帳戶範圍兩段與整機「所有帳戶」那句 zh 逐字同網頁(en 偏離 2 句已登記)", !bad.length, bad.join(" | ")); }

// CoinW 讀不到停損紀錄、先不下單(stop_records_unread／read):事件列與部位表的字逐字同,用戶自己有多少的判斷同一個答案
{ const M = { hold: "tr.ov.evStopsHeld", hold_back: "tr.ov.evStopsBack", hold_note: "tr.ov.evStopsHeldNote", hold_out: "tr.ov.evStopsHeldStay", hold_own: "tr.ov.evStopsExitOwn", hold_own_one: "tr.ov.evStopsExitOwnOne", hold_none: "tr.ov.evStopsExitNone", hold_unk: "tr.ov.evStopsExitUnknown", hold_row: "tr.err.stopsHeld", hold_long: "tm.sideLong", hold_short: "tm.sideShort", hold_pos: "tr.ov.evStopsAnySide" }, bad = [];
  for (const lang of ["zh", "en"]) { const w = poRaw(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), d = poRaw(path.join(__dirname, "..", "shell", "i18n", lang + ".po"));
    for (const [k, v] of Object.entries(M)) { const a = (w["workspace_ov_ev_stops_" + k] || "").replace("{app}", "{venue}").replace("{own_qty}", "{qty}").replace("{own_contracts}", "{n}"); if (!a || a !== d[v]) bad.push(lang + " " + k + ": " + a + " vs " + d[v]); } }
  ok("CoinW 先不下單:事件列、部位表的字兩邊逐字同(zh、en)", !bad.length, bad.slice(0, 3).join(" | "));
  let W = null, D = null, err = ""; try { W = new Function(web.slice(web.indexOf("function pfOwnShare("), web.indexOf("\n        }\n", web.indexOf("function pfOwnShare(")) + 10) + " return pfOwnShare;")(); D = new Function(desk.slice(desk.indexOf("function trOwnShare("), desk.indexOf("\n}\n", desk.indexOf("function trOwnShare(")) + 2) + " return trOwnShare;")(); } catch (e) { err = e.message; }
  const grid = [undefined, "", "0 BTC", "0.0 BTC", "0.0004 BTC", "0.005 BTC", "nan BTC", 0, ["0 BTC"]].flatMap((own_qty) => [undefined, null, 0, 1, 5, -1, 1.5, "0", true].map((own_contracts) => ({ own_qty, own_contracts })));
  const off = W && D ? grid.filter((d) => { const a = W(d), b = D(d); return JSON.stringify(a && [a.n ? a.qty : null, a.n]) !== JSON.stringify(b); }) : null;
  ok("…用戶自己有多少的判斷兩邊同一個答案(" + grid.length + " 格)", !!off && !off.length && grid.some(D), err || JSON.stringify(off && off.slice(0, 3))); }

// 下單方式沒做完、平倉沒成功而部位還在(電腦版 xw.*、網頁 workspace_xw_*):兩邊同字。只有電腦版系統通知用的八句網頁沒有。
// 該有哪幾句照 trade.js 真的用到的算:少一句(兩邊一起少也算)、多一句沒人用的都紅
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")), only = ["xw.out", "xw.noneN", "xw.noneNOff", "xw.customMore", "xw.wcSymbolOut", "xw.regionOut", "xw.regionOutAll", "xw.regionAgain"];
  const key = (k) => "workspace_xw_" + k.slice(3).replace(/[A-Z]/g, (c) => "_" + c.toLowerCase()), all = Object.keys(dp).filter((k) => k.startsWith("xw.")).sort(), used = [...new Set([...desk.matchAll(/"(xw\.[A-Za-z0-9]+)"/g)].map((m) => m[1]))].sort(), ks = all.filter((k) => !only.includes(k));
  const bad = ks.filter((k) => !dp[k] || dp[k] !== wp[key(k)]).map((k) => [k, dp[k], wp[key(k)]]), extra = Object.keys(wp).filter((k) => k.startsWith("workspace_xw_") && !ks.some((x) => key(x) === k));
  const odd = [...used.filter((k) => !all.includes(k)), ...all.filter((k) => !used.includes(k)), ...only.filter((k) => !all.includes(k))];
  ok("沒做完、平倉沒成功的字兩邊同字(" + lang + "," + ks.length + " 句)", used.length > only.length && !odd.length && !bad.length && !extra.length, JSON.stringify([odd, bad, extra])); }
// Blave 自己先不送的單(電腦版 rh.*、網頁 workspace_rh_*):兩邊同字,一句不多一句不少。選句在 check_shell_route_held.js 與網頁 check_ws_route_held.js,各自跟同一份 api 比。
// 該有哪幾句照 trade.js 畫面真的用到的算(交給主行程的那張清單不算用到):少一句(兩邊一起少也算)、多一句沒人用的都紅
for (const lang of ["zh", "en"]) {
  const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po"));
  const key = (k) => "workspace_rh_" + k.slice(3).replace(/[A-Z]/g, (c) => "_" + c.toLowerCase()), ks = Object.keys(dp).filter((k) => k.startsWith("rh.")).sort();
  const at = desk.indexOf("const TR_WORD_KEYS = ["), end = desk.indexOf("];", at), rh = (x) => [...new Set([...x.matchAll(/"(rh\.[A-Za-z0-9]+)"/g)].map((m) => m[1]))].sort(), used = rh(desk.slice(0, at) + desk.slice(end)), told = rh(desk.slice(at, end));
  const bad = ks.filter((k) => !dp[k] || dp[k] !== wp[key(k)]).map((k) => [k, dp[k], wp[key(k)]]), extra = Object.keys(wp).filter((k) => k.startsWith("workspace_rh_") && !ks.some((x) => key(x) === k));
  const odd = [...used.filter((k) => !ks.includes(k)), ...ks.filter((k) => !used.includes(k)), ...told.filter((k) => !used.includes(k))];
  ok("先不送的單兩邊同字(" + lang + "," + ks.length + " 句)", at > 0 && end > at && told.length > 0 && !odd.length && !bad.length && !extra.length, JSON.stringify([odd, bad, extra])); }
// 現貨少賣、現貨紀錄沒有數量:兩邊同字,認同一種列。電腦版系統通知講得出是哪一家的兩句(tm.*)網頁沒有
{ const KS = { "tr.ov.evSpotLess": "workspace_ov_ev_spot_less", "tr.ov.evSpotLessNote": "workspace_ov_ev_spot_less_note", "tr.ov.evSpotUnsold": "workspace_ov_ev_spot_unsold", "tr.ov.evSpotUnsoldNote": "workspace_ov_ev_spot_unsold_note" };
  const bad = ["zh", "en"].flatMap((lang) => { const dp = poMap(path.join(__dirname, "..", "shell", "i18n", lang + ".po")), wp = poMap(path.join(webDir, "app", "translations", lang, "LC_MESSAGES", "messages.po")); return Object.entries(KS).filter(([d, w]) => !dp[d] || dp[d] !== wp[w]).map(([d, w]) => [lang, d, wp[w]]); });
  ok("現貨沒有全賣、沒有賣掉的字兩邊同字(zh、en)", !bad.length, JSON.stringify(bad));
  let W = null, D = null, err = ""; try { const i = web.indexOf("function pfSpotCoin("); W = new Function(web.slice(i, web.indexOf("\n        }\n", i) + 10) + " return (e) => pfSpotCoin(e.kind, e);")(); D = new Function(/^const trSpotCoin = .*$/m.exec(desk)[0] + " return trSpotCoin;")(); } catch (e) { err = e.message; }
  const grid = ["ledger_short", "ledger_back", "close_book_unclear", "order_error"].flatMap((kind) => ["ETHUSDT@spot", "ETHUSDT@SPOT", "ETHUSDT", "", undefined].flatMap((symbol) => ["no_quantity", "none", undefined].flatMap((reason) => ["ETH", " ETH ", " ", "", 7, undefined, "A".repeat(30)].map((coin) => ({ kind, symbol, reason, coin })))));
  const off = W && D ? grid.filter((e) => W(e) !== D(e)) : null;
  ok("…哪些列算,兩邊同一個答案(" + grid.length + " 格)", !!off && !off.length && grid.some(D), err || JSON.stringify(off && off.slice(0, 3))); }

console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
