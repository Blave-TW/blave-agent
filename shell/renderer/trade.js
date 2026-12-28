/* 自動下單頁、連接交易所的框、頂列切換器與狀態句(模擬交易版)。
   基準是雲端工作頁的自動下單頁(web/app/main/templates/agent/workspace.html 的 renderPfHead /
   buildExecControl / buildAmountTable / buildPositionsSection / buildOrderLogSection / renderOverTab),
   字串逐字取自雲端翻譯檔(只把「主機」換成「這台電腦」、「停止」統一成「暫停」)。
   資料與指令一律經過 envApi()(下面「視角純邏輯」):這台電腦那份轉給主行程的 tradeStatus / listStrategies / loadStrategy / tradeSend…,
   雲端那份讀主行程的 cloudStatus()、而且寫不出去。這個檔裡不直接叫 window.blave 的那幾支(tests/check_shell_envsw.js 會列舉)。
   這個檔跟 app.js 同一個全域 scope:直接用 $ / t / srSay / confirmBox /
   setOpen / setCat / stratSelect / RP,不另外包一層。
   安全:狀態檔、策略名、handler 的錯誤字串都是不可信輸入——一律 DOM 節點 + textContent,沒有 innerHTML。 */

/* ── 純邏輯(tests/check_shell_trade.js 從原文切出來跑;這一段不准碰 DOM)────────────── */
/* tradeSend 的 error → 三種說法。宿主保證:TIMEOUT / DAEMON_DOWN = 指令檔已收回,**確定沒執行**;
   UNKNOWN_RESULT = 常駐程式已經收走、20 秒內沒回,**可能已執行**(不能說「沒送到」);其餘大寫代碼 = 沒出得了主行程;
   SUPERSEDED = 送出前又按了暫停,啟動沒送(後按的贏;設計 ma-manage R7.10):不是「沒送到」,自己一種;
   不是代碼的 = handler 自己的拒絕原因(中英混雜的 runtime 字串,畫面包一層本地化前導,不頂替整句)。 */
const TR_UNDELIVERED = ["NOT_ALLOWED", "DAEMON_DOWN", "TIMEOUT", "TOO_LARGE", "WRITE_FAILED", "BAD_ARGS", "UPDATE_REQUIRED"];   // UPDATE_REQUIRED = 最低版本閘在主行程就擋下,沒出得了門
function trErrorKind(error) {
  const e = error ? String(error) : "";
  if (e === "UNKNOWN_RESULT") return "unknown";
  if (e === "SUPERSEDED") return "superseded";
  return !e || TR_UNDELIVERED.indexOf(e) >= 0 ? "undelivered" : "rejected";
}
/* 過場中還能不能按 / 還能不能送(規格 §1.3)。**暫停方向永遠放行**:緊急停止不可以被自己的過場態鎖住——
   前一個指令還在路上不是「不能停」的理由。重複送是安全的:`halt` 在 api 有自己的速率桶(不會被別的指令餓死),
   在本機 daemon 沒跑時照樣排隊(daemon.js:149),而同一次動作的重試沿用同一顆 request_id,不會變成兩顆。
   啟動方向照舊鎖住:那個重複送就是真的多開一次倉。 */
function trBtnLocked(pending, stopSide) { return !!pending && !stopSide; }
// 這個狀態下鈕是「暫停」那一側嗎。狀態不明時給暫停:不知道有沒有在跑,就給安全方向的那顆(稽核 S5)
function trStopSide(state) { return state === "running" || state === "unknown" || state === "unconfirmed"; }
/* 「暫停」現在送不送得出去。狀態說在跑 = 是;**有任何過場也算**(spec-desktop-start-pending-stop):
   按下啟動、還沒生效那一段(ack 之前也一樣)機器可能已經在下單,暫停要按得到;暫停在途、報告還沒收斂時也要能再按
   (送的是同一顆 halt,trSend 單飛)。暫停排在啟動後面執行(cloudcmd.js 的 POST 排隊 + 兩邊佇列先進先出),最後一定停在暫停。
   啟動在途時主鈕仍鎖著講實話(「啟動中…」),暫停的出口是旁邊那顆文字鈕(trPaintHead 的 #tr-go-stop)。 */
function trStopSideNow(state, pending) { return trStopSide(state) || !!pending; }
// 按下啟動、還沒收斂:主鈕鎖著寫「啟動中…」,旁邊多一顆「暫停下單」(B 版)
function trStartPending(pending) { return !!pending && pending.want === "running"; }
/* 暫停(或暫停並平倉)還在過場:主鈕「暫停中…」**整段真的停用**(Wei 09-22 選 B,spec-desktop-pausing §1 被取代)——
   ack 之後、結果不明也一樣;收斂或過了收斂上限(trPendingCheck 清掉 pending)才放開,那之後再按是新的一次暫停 */
function trHaltInFlight(pending, nowMs) { return !!pending && pending.want === "halted" && nowMs < pending.until; }
/* 回應落在哪一桶。雲端那條路的 kind 由 cloudcmd.js 判(它知道失敗發生在指令階段還是 ack 階段,那是這裡看不出來的:
   同一個代號在兩個階段的意思不同),有就用它;本機沒有這個欄位,照代號查表。 */
// 雲端這幾種的 kind 是 undelivered,但請求可能已經到 api、排進去了(shell/cloudcmd.js:連線斷了、5xx 都是 OFFLINE):不能當「確定沒送到」
const TR_MAYBE_SENT = ["OFFLINE", "BAD_RESPONSE", "ACCOUNT_CHANGED"];
function trKindOf(res) {
  const k = res && res.kind;
  return k === "undelivered" || k === "unknown" || k === "rejected" ? k : trErrorKind(res && res.error);
}
// 主行程(或 trSend)發現已經不是同一個人、同一台雲端主機:沒送出
function trNotOwner(res) { return !!res && res.error === "OWNER_CHANGED"; }
const TR_AMOUNT_MAX = 1e9;            // 同主行程 argsOk 的上限
const TR_HOST_RETRY_MS = 90 * 1000;   // 宿主退避重啟 2+4+8+16+30 秒 = 60 秒內會試完;超過還沒起來就是起不來
const TR_STALE_MS = 10 * 60 * 1000;   // 對帳快照超過這個年紀就不拿來當「實際」(同雲端 REPORT_STALE_MS 的用途)

// 已綁定的交易所 id:金鑰成對、下單與讀帳兩支 lib 都在(同雲端 pfHasAccount 的 venues 分支)。
// 宿主 daemon.js 的 liveAccount 判準比這寬(不看 pair / order)——它只決定「權益記在哪一家名下」;畫面以這裡為準。
// 連上的帳戶:金鑰成對(pair)、lib 在、讀得到帳戶。main.js / traytext.js 同一條
function trVenueIds(r) {
  const v = (r && r.venues) || {};
  return Object.keys(v).filter((id) => v[id] && v[id].credentials && v[id].pair && v[id].order && v[id].account).sort();
}
// 帳戶讀取器對這家的最新結果;還沒讀過 = null(剛連上的那幾秒)
function trLiveEntry(r, id) {
  const a = r && r.account && r.account.venues;
  return (a && a[id]) || null;
}
/* 永豐送單後 ORDER_SETTLE_S 內 lib 拒讀部位(SnapshotLag;references/sinopac-broker.md lesson 16:部位未知、不是平的):
   帳戶讀取器已讀到權益、positions 留 null、ok 照舊 false。這不算串接失敗、權益照畫;ok 不改——部位一律照讀不到處理,不能當 0 */
function trPosPending(e) { return !!e && e.ok === false && !!e.error && typeof e.error === "object" && e.error.type === "SnapshotLag" && e.error.stage === "get_positions" && typeof e.equity === "number" && isFinite(e.equity); }
function trEqOk(e) { return !!e && (e.ok === true || trPosPending(e)); }
/* 畫面上的淨值 = 整個帳戶:accounts(各錢包)加總,沒有才退回 equity(同雲端 pfLiveTotal、平台 agent_equity_snapshot)。
   equity 只是下單那個錢包(Binance = U 本位合約的保證金餘額),錢放在現貨 / 資金 / 理財時單看它就像錢不見了 */
function trLiveTotal(e) {
  if (!e || typeof e !== "object") return null;
  const a = e.accounts;
  if (a && typeof a === "object" && !Array.isArray(a)) {
    const vs = Object.keys(a).map((k) => a[k]);
    if (vs.length && vs.every((v) => typeof v === "number" && isFinite(v))) return vs.reduce((s, v) => s + v, 0);
  }
  return typeof e.equity === "number" && isFinite(e.equity) ? e.equity : null;
}
// 錢包分佈:只有一個錢包就不列(同雲端);金額大到小,同額按名稱,重繪不跳動
function trWalletRows(e) {
  const a = e && e.accounts;
  if (!a || typeof a !== "object" || Array.isArray(a)) return [];
  const ks = Object.keys(a).filter((k) => typeof a[k] === "number" && isFinite(a[k]));
  if (ks.length < 2) return [];
  return ks.sort((x, y) => (a[y] - a[x]) || (x < y ? -1 : x > y ? 1 : 0)).map((k) => ({ key: k, amount: a[k] }));
}
/* 保證金列(台灣期貨帳戶;同雲端 buildAccountBlock):帳戶讀取器只在 lib 有給時才塞 key——
   key 存在但 null = 那列畫「—」;key 不存在 = 整列不畫;三個都不存在 = 整塊不畫(加密所畫面不變)。
   風險指標 = 權益數 ÷ 原始保證金(券商 app 的口徑,用戶拿來對);門檻只看維持保證金:權益數低於它才是事實句。
   更新時間:margin_updated_at(統一 worker 解析 update_date/time)→ 退回帳戶讀取器那輪的 read_at */
const TR_MARGIN_KEYS = ["available", "initial_margin", "maintenance_margin"];
function trMarginModel(e, readAt) {
  if (!e || typeof e !== "object" || !trEqOk(e)) return null;
  const has = (k) => Object.prototype.hasOwnProperty.call(e, k), num = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  if (!TR_MARGIN_KEYS.some(has)) return null;
  const rows = TR_MARGIN_KEYS.filter(has).map((k) => ({ key: k, value: num(e[k]) }));
  // 分子是期貨帳的權益數 accounts.futures(保證金四個 key 都對應它;群益之後證券估值進 accounts 時總額會蓋掉保證金缺口),沒有才退 equity
  const fut = e.accounts && typeof e.accounts === "object" ? num(e.accounts.futures) : null, eq = fut != null ? fut : num(e.equity);
  const im = num(e.initial_margin), mm = num(e.maintenance_margin);
  const risk = has("initial_margin") ? { ratio: eq != null && im != null && im > 0 ? eq / im * 100 : null, below: eq != null && mm != null && mm > 0 && eq < mm } : null;
  const at = num(e.margin_updated_at) > 0 ? e.margin_updated_at : num(readAt) > 0 ? readAt : null;
  return { rows, risk, at };
}
// TWD 金額:整數、千分位、負值 U+2212(同網頁 fmtAmount);不是數字回 null
function trTwd(v) { if (typeof v !== "number" || !isFinite(v)) return null; return (v < 0 ? "−" : "") + Math.round(Math.abs(v)).toLocaleString("en-US"); }
// 持幣(現貨 / 資金錢包裡的幣,帳戶讀取器 get_holdings):部位是「倉」、這是「幣」,分表。多家時列上掛交易所
function trHoldingRows(r, ids) {
  const out = [];
  ids.forEach((id) => {
    const e = trLiveEntry(r, id);
    if (!e || !e.ok || !Array.isArray(e.holdings)) return;
    e.holdings.forEach((h) => { if (h && typeof h === "object" && h.asset) out.push({ venue: ids.length > 1 ? id : null, asset: String(h.asset), amount: h.amount, usdt_value: h.usdt_value, wallet: h.wallet }); });
  });
  // 價值大到小(錢最多的在最上面,設計稽核 005 第 9 條);估不出價值的(畫「—」)排最後,彼此照交易所給的順序
  const val = (h) => { const x = Number(h.usdt_value); return h.usdt_value != null && h.usdt_value !== "" && isFinite(x) ? x : null; };
  return out.sort((a, b) => { const x = val(a), y = val(b); return x == null ? (y == null ? 0 : 1) : y == null ? -1 : y - x; });
}
// 讀過而且失敗的 = 串接失敗;還沒讀過的不算失敗
// 群益在雲端開通中(主機回報有 capital_connect、下單程式還沒起來):帳密一存就算綁定,但讀帳要等下單程式寫出第一份快照——
// 那段期間的讀帳失敗是預期的,不算串接失敗(設定 › 帳戶 那一列講「開通中」,標頭不能同時講「串接失敗」)
function trCapWip(r, id) {
  const c = id === "capital" && r && r.capital_connect;
  if (c && typeof c === "object") return !(c.worker && c.worker.status === "ok");
  // 群益在這台電腦開通中(runtime capital_local 的狀態檔;ok_at = 開通過,同統一 trPresWip)
  const l = id === "capital" && r && r.capital_local_connect;
  return !!l && typeof l === "object" && !(l.worker && (l.worker.status === "ok" || l.worker.ok_at));
}
// 群益本機開通過、之後下單程式停掉(登入被拒 / 沒寫出快照):設定 › 帳戶 那一列給「繼續」回框(同 trPresStopped)
// 群益在這台電腦開通中:只看本機那份(capital_local_connect);trSetupOnly 用它——雲端的 capital_connect 不是這台電腦的開通
function trCaplWip(r, id) { const l = id === "capital" && r && r.capital_local_connect; return !!l && typeof l === "object" && !(l.worker && (l.worker.status === "ok" || l.worker.ok_at)); }
function trCaplStopped(r, id) { const l = id === "capital" && r && r.capital_local_connect; return !!l && typeof l === "object" && !!l.worker && l.worker.status === "failed" && !trCapWip(r, id); }
// 停掉的那一種是登入被拒(runtime capital_local 寫 worker.error = LOGIN_FAILED:<類別>;WORKER_FAILED／SNAPSHOT_* 是起不來):只有這種才講「登入已停止」,
// 其他失敗講成登入會讓用戶去重輸交易密碼、白用掉群益一次機會(同 trPresLoginStopped)
function trCaplLoginStopped(r, id) { return trCaplStopped(r, id) && String(r.capital_local_connect.worker.error || "").indexOf("LOGIN_FAILED") === 0; }
/* 統一在這台電腦開通中(狀態檔有 president_connect、worker 從來沒 ok 過;同 president.js presWip、traytext.localLine):讀帳失敗同樣是預期的。
   worker.ok_at = 開通過(runtime 在 worker 第一次 ok 寫、之後登入失敗不清):開通過又停掉的(機器重開落在維護時段、改了密碼)
   只看 status 會被當成開通中,暫停鈕與「部位沒人管」的紅字整個被吞(稽核 integ-0118 B-1) */
function trPresWip(r, id) { const c = id === "president" && r && r.president_connect; return !!c && typeof c === "object" && !(c.worker && (c.worker.status === "ok" || c.worker.ok_at)); }
// 開通過、之後 worker 失敗停掉(登入失敗 / 沒寫出快照):不是開通中,但「確認登入」只在開通框裡——設定 › 帳戶 那一列仍要給「繼續」進框,不然沒有出口
function trPresStopped(r, id) { const c = id === "president" && r && r.president_connect; return !!c && typeof c === "object" && !!c.worker && c.worker.status === "failed" && !trPresWip(r, id); }
// 停掉的那一種是登入失敗(runtime 寫 worker.error = LOGIN_FAILED:<類別>;其他失敗是沒寫出快照那類):設定 › 帳戶 那一列講「登入已停止」而不是讀帳原文
function trPresLoginStopped(r, id) { return trPresStopped(r, id) && String(r.president_connect.worker.error || "").indexOf("LOGIN_FAILED") === 0; }
/* 登入停了 = 什麼單都送不出去(tests/check_president_stop_orders.py 跑真對帳器驗過)。本機看 worker 的登入失敗;
   雲端的 worker 由 NSSM 管、狀態段不會變 failed,看回報帶的 login_stop(portfolio_reporter,STOP 檔)。開通中不算 */
function trPresLoginHeld(r, id) { const c = id === "president" && r && r.president_connect; return !!c && typeof c === "object" && !trPresWip(r, id) && (trPresLoginStopped(r, id) || (!!c.login_stop && typeof c.login_stop === "object")); }
// 對帳程式還活著、看起來在跑,其實統一的單全被擋:這一態不准寫「執行中」(標題下那一行、頂列、切換器同一個判準)
/* 台指期那幾種不是交易所拒單的 P1(manager/reconciler KIND_*):照 kind 換標題,不掛「下單失敗」;原文是 Blave 自己寫的句子,照原句(同 api agent_overview) */
/* 帳本那七種(lib/portfolio._ACCOUNT_SAY、_tell_left_open、tell_close_seen_filled,manager/flatten._say_unclear):機器自己寫整句,不是下單失敗。
   前三種與最後一種 symbol 是 "*"(整個帳戶)。值 = [真錢, 模擬] 的級別,同 api agent_events.SPECS、_PAPER_LEVEL、網頁 pfBookKind。
   hand_close_unread 看 symbols 有沒有標的分兩級(同 api hand_unread_names):有 = 那幾個連平倉與停損都不送;沒有 = 只停新倉,同 signal_gate_unread */
const TR_BOOK_KIND = { order_records_unread: [1, 2], signal_gate_unread: [2, 2], hand_close_broken: [1, 3], close_book_unclear: [1, 3], position_left_open: [1, 3], close_seen_filled: [1, 3], hand_close_unread: [1, 2] };
// 那一句自己帶標的的兩種:後面不再接代號;看帳戶上還有沒有部位,不看差額
const TR_BOOK_SELF = ["position_left_open", "close_seen_filled"];
function trBookKind(kind, d) {
  if (typeof kind !== "string" || !Object.prototype.hasOwnProperty.call(TR_BOOK_KIND, kind)) return null;
  return TR_BOOK_KIND[kind === "hand_close_unread" && !/[^\s,]/.test(String((d && d.symbols) || "")) ? "signal_gate_unread" : kind];
}
function trBookLevel(kind, d) { const k = trBookKind(kind, d); return k ? k[trAcctVenue(String((d && d.exchange) || "")) === "paper" ? 1 : 0] : null; }
// book_unclear = 帳本分不清楚、先不開新倉(lib/portfolio,只在部位表與事件列)。這幾種都照原句印、前面不加字(同網頁 pfOrderErrLine)
const TR_OWN_WORDS = ["book_unclear", ...Object.keys(TR_BOOK_KIND)];
/* 部位表用 line／red,事件列用 head／note／code(標題切在第一個句號或冒號、其餘當說明,同網頁 pfBookSplit;標點寫成 \u 跳脫,renderer 不放中文字面);別的列、沒帶原句回 null。
   前面的「close-all: 」是給畫面認平倉用的,不印。code = 標的:整個帳戶的("*")沒有,TR_BOOK_SELF 那兩種的句子自己帶。
   red = 真錢 P1:要用戶自己去看、去平的那三種停著也紅,其他的只在下單中才會出事(同網頁 pfOrderErrLine) */
function trBookRow(e, live) {
  const lv = e && typeof e === "object" ? trBookLevel(e.kind, e) : null, line = lv === null ? "" : String(e.error || "").replace(/^close-all:\s*/, "").trim().slice(0, 300);
  if (!line) return null;
  const m = /^(.+?)(?:[\u3002\uff1a]|[.:](?=\s))\s*(.+)$/.exec(line), self = TR_BOOK_SELF.includes(e.kind);
  return { head: m ? m[1] : line, note: m ? m[2] : null, code: self || !e.symbol || e.symbol === "*" ? null : String(e.symbol).replace(/@spot$/, ""), tip: null, line, red: lv === 1 && (!!live || self || e.kind === "close_book_unclear") };
}
const TR_TW_NOTICE = { clock_skew_hold: "tr.ov.evClockHold", tw_entry_hold: "tr.ov.evTwHold", tw_clock_unchecked: "tr.ov.evClockUnchecked" };
/* 收盤後按的全部平倉延到開盤(kind market_closed_deferred)、開盤前按啟動下單取消延後(沒帶 kind,認整句開頭):用戶自己按的,
   不是下單失敗(P3,同 api agent_overview._close_deferred、main.js p1CloseDeferred;regex 寫成 \u 跳脫,renderer 不放中文字面)。回 null = 別的列;fut = 台指期(券商或代號) */
const TR_DEFER_CANCEL_RE = /^close-all: (?:\u958b\u76e4\u524d\u5df2\u6309\u555f\u52d5\u4e0b\u55ae|\u6a5f\u5668\u91cd\u958b\u5f8c\u6309\u4e86\u555f\u52d5\u4e0b\u55ae).*?\u5ef6\u5f8c\u7684(?:\u53f0\u80a1|\u53f0\u6307\u671f)\u5e73\u5009(?:\u4e00\u4f75)?\u53d6\u6d88/;
/* 0.1.54 起不再延後(休市平不了是一般拒單列,照機器原句);這兩種列只剩還沒更新的 0.1.53 雲端 lib 會寫。
   cloud = 雲端視角:時鐘那兩句看的是主機的鐘,換 tr.cloud.ov.* 那組(同網頁「主機」);本機講「這台電腦」 */
function trCloseDeferred(e, cloud) {
  if (!e || typeof e !== "object") return null;
  const cancel = e.kind === "close_deferred_cancelled" || (e.kind == null && TR_DEFER_CANCEL_RE.test(String(e.error || "")));
  if (!cancel && e.kind !== "market_closed_deferred") return null;
  const fut = e.exchange === "capital" || e.exchange === "president" || e.exchange === "sinopac" || TR_TWFUT_RE.test(trCanonSym(String(e.symbol || "").split(",")[0]));
  const note = cancel ? "tr.ov.evDeferCancelNote" : e.clock === "unmeasured" ? (cloud ? "tr.cloud.ov.evDeferClockNote" : "tr.ov.evDeferClockNote")
    : e.clock === "far" ? (cloud ? "tr.cloud.ov.evDeferClockFarNote" : "tr.ov.evDeferClockFarNote") : "tr.ov.evDeferNote";
  return { cancel, title: cancel ? (fut ? "tr.ov.evDeferCancelFut" : "tr.ov.evDeferCancelStock") : (fut ? "tr.ov.evDeferFut" : "tr.ov.evDeferStock"), note, rowNote: note };
}
/* 永豐(這台電腦,renderer/sinopac.js):開通中、登入停了、自動重試中。旗標關一律 false/null */
function trSpWip(r, id) { return id === "sinopac" && SINOPAC_LOCAL_ON && typeof spWip === "function" && spWip(r); }
function trSpLoginHeld(r, id) { return id === "sinopac" && SINOPAC_LOCAL_ON && typeof spLoginStopped === "function" && spLoginStopped(r); }
function trSpRetryAt(r, id) { return id === "sinopac" && SINOPAC_LOCAL_ON && typeof spRetryAt === "function" ? spRetryAt(r) : null; }
function trSpHeldRun(state, r) { return state === "running" && trVenueIds(r).indexOf("sinopac") >= 0 && (typeof trSpLoginHeld === "function" && trSpLoginHeld(r, "sinopac")); }
/* 永豐下單程式剛起來(重開 app、worker 的第一份快照還沒寫出來):帳戶讀到的是上次留下的舊快照,不是串接失敗
   (Wei 11-23 截圖:重開那幾秒寫「串接失敗」＋工程英文)。起點 = 這支 worker 起來的時間(runtime sinopac_local.local_info
   worker_started_at),還沒起就從畫面載入算;超過 TR_SP_BOOT_MS 照舊講失敗(最壞:合約清單 60 秒＋登入後確認部位 30 秒＋兩次讀取各 10 秒＋帳戶讀取器下一輪最多 60 秒＝170 秒,另留登入本身 15 秒以上;tests/check_sinopac_futures.py 核)。只有這台電腦的回報帶 sinopac_local */
const TR_SP_BOOT_MS = 195000, TR_SP_T0 = Date.now();
function trSpBooting(r, id, nowMs) {
  const sl = id === "sinopac" && SINOPAC_LOCAL_ON && r ? r.sinopac_local : null, e = sl && typeof sl === "object" ? trLiveEntry(r, id) : null;
  if (!e || e.ok || trSpWip(r, id) || trSpLoginHeld(r, id) || trSpRetryAt(r, id) !== null) return false;
  const since = sl.worker_running === true && typeof sl.worker_started_at === "number" ? sl.worker_started_at * 1000 : TR_SP_T0;
  return nowMs - since < TR_SP_BOOT_MS;
}
/* 永豐開通剛做完、帳戶還沒重讀(= 網頁 blaveSinopac.opening,逐條同):下單程式 ok 之後、這個帳戶沒讀成功過或那次讀取早於 ok,
   算連接中;從 ok 起最多 TR_SP_BOOT_MS,過了照講連接失敗。entry = 讀帳那一格,readAt = 那次讀取的時間(秒) */
function trSpOpening(sc, entry, readAt, now) {
  const w = sc && typeof sc === "object" && sc.worker && typeof sc.worker === "object" ? sc.worker : {};
  if (!entry || entry.ok !== false || w.status !== "ok" || typeof w.at !== "number") return false;
  if (sc.login_stop && typeof sc.login_stop === "object") return false;
  const age = now - w.at * 1000;
  return age >= -60000 && age < TR_SP_BOOT_MS && (entry.ever_ok !== true || (typeof readAt === "number" && readAt < w.at));
}
/* 台灣券商讀帳還沒有、但不是壞掉的三種(= 網頁 pfAcctWait,同一組 tests/fixtures/macct_row_states.json):connecting 開通走完(或重開 app)到第一次讀到、
   retry 自動重試登入中、wait 等開盤。回報給的是 waiting;永豐的 login 是登入中、統一的 login 是維護時段,不能共用一張表。沒帶的照舊判。
   id = venue 或 <venue>__aN(帳戶視圖裡是 venue)、e = 那一筆讀帳 */
const TR_ACCT_WAIT = ["connecting", "retry", "wait"], TR_WAIT_OPEN = { sinopac: ["closed"], president: ["closed", "login", "account"] };
// 起點 = 下單程式第一次就緒(ok_at;沒帶就用 worker 轉成 ok 的時間 at,都沒有 = 不知道,照讀不到講)。網頁 pfTwFirstRead 同一套
const TR_TW_FIRST_S = 900;
function trTwFirstRead(r, v, e, now) {
  if ((v !== "president" && v !== "capital") || e.ever_ok) return false;
  const w = ((r || {})[v + "_connect"] || {}).worker || {}, at = typeof w.ok_at === "number" ? w.ok_at : w.at;
  return w.status === "ok" && typeof at === "number" && now / 1000 - at < TR_TW_FIRST_S;
}
// 下單程式停了(最後一步失敗、登入停了):留下的快照還帶 waiting,但沒有人會自己連上 → 不講等開盤、不講重試登入中(spec president-start-closed-window 附)
function trTwStopped(r, v) { const c = (r || {})[v + "_connect"] || {}; return (c.worker || {}).status === "failed" || (!!c.login_stop && typeof c.login_stop === "object"); }
function trAcctWait(r, id, e) {
  const v = trAcctVenue(id);
  if (!e || e.ok !== false) return null;
  const lr = v === "sinopac" ? ((r || {}).sinopac_connect || {}).login_retry : null;
  const live = !!TR_WAIT_OPEN[v] && !trTwStopped(r, v) && !trPresWip(r, v) && !trSpWip(r, v);
  if (live && (e.waiting === "login_retry" || (lr && typeof lr === "object"))) return "retry";
  if (live && TR_WAIT_OPEN[v].indexOf(e.waiting) >= 0) return "wait";
  const now = Date.now();
  if (v === "sinopac" && trSpOpening((r || {}).sinopac_connect, e, ((r || {}).account || {}).read_at, now)) return "connecting";
  // 雲端的統一、群益:開通走完 15 分鐘內第一次還沒讀到是連接中(設計稽核 §3.11);下面重開 Blave 的寬限只講這台電腦
  if (typeof TR !== "undefined" && TR.env === "cloud") return trTwFirstRead(r, v, e, now) ? "connecting" : null;
  return (id === "president" && trPresBooting(r, now)) || (id === "capital" && trCaplBooting(r, now)) || (id === "sinopac" && trSpBooting(r, id, now)) ? "connecting" : null;
}
const trVenueWait = (r, id) => trAcctWait(r, id, trLiveEntry(r, id));
// 下一次登入的時刻(讀數的 retry_at,epoch 秒);沒帶 = null
function trWaitAt(r, id) { const e = trLiveEntry(r, id); return e && typeof e.retry_at === "number" && isFinite(e.retry_at) ? e.retry_at : null; }
// 等開盤那一行:「08:30 自動連上」,不同天帶日期;沒有時刻(或已過、還沒讀到)用不帶時刻那句。不是等開盤回 null
function trWaitLine(r, id) {
  if (trVenueWait(r, id) !== "wait") return null;
  const now = Date.now(), day = (ms) => Math.floor((ms + 8 * 3600000) / 86400000), s = trWaitAt(r, id), at = s === null ? 0 : s * 1000;
  return at > now ? t("tr.wait.at", { when: day(at) === day(now) ? spHm(s) : spWhen(at) }) : t("tr.wait.open");
}
/* 對帳器在跑、讀持倉連續失敗滿 30 分(狀態檔 reconciler.outage.long,runtime portfolio_reporter.read_outage):一直重試、
   讀到自動接回、接回後先過帳戶守門,這段時間什麼單都沒送——不准講執行中(Wei 12-15,spec desktop-halt-silent §4-1)。不是已暫停:沒有東西要按。
   字照 spec halt-silent-b §3:「沒有在下單，停損也不執行 · 讀不到{V}帳戶，重試中」。同 main 行程 traytext.readFailing */
function trReadFailRun(state, r) { const o = state === "running" && r && r.reconciler && r.reconciler.outage; return !!o && typeof o === "object" && o.long === true; }
// 句子裡的交易所名(spec 的 {V}):台灣期貨商與模擬寫短名(統一、群益、永豐、模擬),其他照 trVenueLabel;加開帳戶的 id(<交易所>__aN)寫交易所名。同網頁 pfReadVenue
function trReadVenue(id) {
  const v = String(id || "").replace(/__a\d{1,3}$/, "");
  return v === "president" ? t("tr.ov.brokerPresident") : v === "capital" ? t("tr.ov.brokerCapital") : v === "sinopac" ? t("tr.ov.brokerSinopac") : v === "paper" ? t("tr.mode.paper") : trVenueLabel(v);
}
// zh 句子在 {venue} 前後留給拉丁名(Binance)的半形空格;名字是漢字(統一)時拿掉它跟漢字之間那一格。同網頁 cxVenueTpl、主行程 traytext.venueTpl
function trVenueTpl(tpl, name) {
  const s = String(tpl), v = name == null ? "" : String(name);
  if (LANG !== "zh" || !v) return s;
  const cjk = /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]/, latin = /[\x20-\x7e]/, padL = latin.test(v.charAt(0)), padR = latin.test(v.charAt(v.length - 1)), parts = s.split("{venue}");
  return parts.map((seg, i) => {
    if (i > 0 && !padR && seg.charAt(0) === " " && cjk.test(seg.charAt(1))) seg = seg.slice(1);
    if (i < parts.length - 1 && !padL && seg.slice(-1) === " " && cjk.test(seg.charAt(seg.length - 2))) seg = seg.slice(0, -1);
    return seg;
  }).join("{venue}");
}
function trVenueFill(tpl, name) { return trVenueTpl(tpl, name).split("{venue}").join(name == null ? "" : String(name)); }
// 重試中那一句:「沒有在下單，停損也不執行 · 讀不到{V}帳戶，重試中」;回報沒帶交易所時不寫名字
function trReadFailText(r) {
  const v = r && r.reconciler && r.reconciler.outage && r.reconciler.outage.venue;
  return t("tr.head.notTradingAll") + " · " + (typeof v === "string" && v ? trVenueFill(t("tr.head.readRetry"), trReadVenue(v)) : t("tr.head.readRetryNoVenue"));
}
/* 0.2.3 以前「未分類讀持倉錯誤連 3 次」掛的暫停(回報 halt.kind "read"、halt.venue):回 { venue, up }(up = 現在讀得到)。
   讀不讀得到不確定(帳戶讀數沒這家、讀數超過 5 分鐘)、主機重開停住、Z(沒有金額)時回 null,退回一般暫停那句(spec halt-silent-b §2;同網頁 pfHaltRead、主行程 traytext.haltRead) */
const TR_READ_FRESH_MS = 5 * 60 * 1000;
function trHaltRead(r, nowMs) {
  const h = r && r.halt;
  if (!h || !h.halted || h.kind !== "read" || typeof h.venue !== "string" || !h.venue) return null;
  if (trRestartKind(r) === "machine" || trRestartUnconfirmed(r) || trNoAmounts(r)) return null;
  const a = r.account && typeof r.account === "object" ? r.account : null, e = a && a.venues && typeof a.venues === "object" ? a.venues[h.venue] : null, at = trMs(a && a.read_at);
  if (!e || typeof e !== "object" || typeof e.ok !== "boolean" || at == null || (nowMs == null ? Date.now() : nowMs) - at > TR_READ_FRESH_MS) return null;
  return { venue: h.venue, up: e.ok === true };
}
const trHaltReadText = (hr) => trVenueFill(t(hr.up ? "tr.head.readUp" : "tr.head.readDown"), trReadVenue(hr.venue));
function trPresHeldRun(state, r) { return state === "running" && trVenueIds(r).indexOf("president") >= 0 && trPresLoginHeld(r, "president"); }
/* 統一下單程式剛起來(worker ok、或 wanted 著還在 running)、帳戶讀取器還沒讀到它之後的那一輪(account.read_at 早於那一刻、或還沒有 account):
   這時掛著的是上一輪的舊失敗,不是串接失敗(10-13 乾淨機模擬 發現 2:開通成功回到頁面頭幾秒紅字「串接失敗」)。
   超過 TR_PRES_BOOT_MS 還沒讀到就照舊講失敗;worker 明確失敗(status failed)不走這裡。
   重開之後(電腦或 Blave):ok_at 是當初開通那一刻,不動;改看 trTwRestarting。
   TR_PRES_BOOT_MS = 主行程補交憑證 5 ＋ 登入鎖 LOGIN_LOCK_WAIT_S 75(對帳器可能同時在登入)＋ 登入 LOGIN_TIMEOUT_S 30
   ＋ 讀帳 45(= runtime PROBE_TIMEOUT_S 150 一次登入加讀帳的上限,扣掉前兩項)＋ local_tick 1 ＋ 帳戶讀取 kick 2 = 158 秒。
   BUSY、限流各少寫一圈,都不多留:鎖的持有者最久 2×LOGIN_TIMEOUT_S,比 75 短;快照過舊要 300 秒,重開前那一支的每分鐘限流早就過了 */
const TR_PRES_BOOT_MS = 158000;
function trPresBooting(r, nowMs) {
  const c = r && r.president_connect, w = c && typeof c === "object" ? c.worker : null;
  if (!w || typeof w !== "object") return false;
  if (!trPresLoginHeld(r, "president") && trTwRestarting(r, "president", w, r.president_local, nowMs, TR_PRES_BOOT_MS)) return true;
  const since = w.status === "ok" ? w.ok_at : w.status === "running" && w.wanted === true ? w.at : null;
  if (typeof since !== "number" || nowMs - since * 1000 > TR_PRES_BOOT_MS) return false;
  const readAt = r.account && typeof r.account.read_at === "number" ? r.account.read_at : 0;
  return readAt < since;
}
/* 群益只有重開這一種:開通中那段是 trCaplWip。
   TR_CAPL_BOOT_MS = 主行程補交 5 ＋ worker 寫出第一份快照 START_TIMEOUT_S 150(runtime capital_local;登入沒有自己的上限)＋ local_tick 1 ＋ kick 2 = 158 秒 */
const TR_CAPL_BOOT_MS = 158000;
function trCaplBooting(r, nowMs) {
  const l = r && r.capital_local_connect, w = l && typeof l === "object" ? l.worker : null;
  return !!w && typeof w === "object" && trTwRestarting(r, "capital", w, r.capital_local, nowMs, TR_CAPL_BOOT_MS);
}
/* 統一、群益重開之後、worker 還沒寫出新快照:帳戶讀到的是上次留下的舊快照(同 trSpBooting)。起點 = 這支 worker 起來的時間(runtime
   local_info 的 worker_started_at),還沒起或舊 runtime 不帶就從畫面載入(TR_SP_T0)算。只認舊快照那一種原文:worker 自己寫出的失敗
   要照講。沒寫過好快照就連續重生的,起點由 runtime 留在第一次。只有這台電腦的回報帶 *_local */
const TR_TW_DOWN_RE = /^(?:president|capital) snapshot (?:stale|missing)/;
function trTwRestarting(r, id, w, loc, nowMs, bootMs) {
  const e = loc && typeof loc === "object" && w.status === "ok" && w.wanted === true ? trLiveEntry(r, id) : null;
  if (!e || e.ok || !TR_TW_DOWN_RE.test(trAcctErr(e.error).msg)) return false;
  const since = loc.worker_running === true && typeof loc.worker_started_at === "number" ? loc.worker_started_at * 1000 : TR_SP_T0;
  return nowMs - since < bootMs;
}
/* 台指期實盤行情來源那一句(設計 spec desktop-live-source-line;lib/data 在每次 live tick 寫 state/twfutures_live_source.json,reporter 原樣帶出)。
   統一、群益同一句,券商名照綁的那家(broker = 這台綁的台灣期貨券商)。
   四個條件同時成立才出:這台電腦且綁統一或群益、回報有那一欄(還沒 tick 過就沒有,不出佔位句)、至少一個台指期口數列 > 0(`lots`;
   全 0 時沒有 live tick,檔案是舊的)、狀態在跑 / 已暫停 / 沒停住(過場中、死掉、開通中都不出)。
   `paused`(市場沒開、worker 在時段外重蓋快照)不是退路,照正常句;退路時先看是不是真的登入失敗(統一 trPresLoginHeld、群益 trCaplLoginStopped:
   後端沒有獨立代碼,worker 沒登入只是不寫檔,落 stale / no_file),其他 worker 狀態(剛啟動、沒寫出快照)照 reason 講;
   群益的換月保護(結算日、近月代碼對不上)與行情連線數滿各有一句;`empty` 併進 noFile。fallback = 退路句(顏色升一階,trPaintQuote)。
   0.1.70 達錢(spec touchance-live-tail §7.5):Windows 本機連了達錢時 lib/data 先試達錢(回報 tc: true),出現條件多一條「或 tc」。
   tc 時:用達錢或休市 → 「實盤行情：達錢」;達錢沒用上、券商接上 → liveWhy「實盤行情：{券商}({達錢的原因})」,退路色(來源不是用戶選的那家);
   落到 Blave → 沿用 tr.quote.blave,{why} 講達錢的原因。券商的登入停止判斷只在券商是第一家(沒有 tc)時用。
   回傳的 broker = {broker} 那個名字;tc 時另帶 b = {why} 裡 {b} 那家(沒有 tc 時就是 broker,回傳形狀照舊);label_mismatch(重疊段對不上)三家共用 */
// gap(lib/data._feed_hole:券商留下的列中間缺一段,跨停機留下的)照 no_overlap 那句:K 線還接不上
const TR_QUOTE_WHY = { stale: "tr.quote.why.stale", lag: "tr.quote.why.stale", not_enabled: "tr.quote.why.notEnabled", no_overlap: "tr.quote.why.noOverlap", gap: "tr.quote.why.noOverlap",
  "not_ok:QUOTE_ROLL_GUARD": "tr.quote.why.roll", "not_ok:QUOTE_CONN_LIMIT": "tr.quote.why.connLimit", price_mismatch: "tr.quote.why.notOk",
  label_mismatch: "tr.quote.why.labelMismatch", "not_ok:TC_NOT_RUNNING": "tr.quote.why.tcClosed", "not_ok:TC_LOGIN_REFUSED": "tr.quote.why.tcRefused",
  "not_ok:TC_NO_QUOTE": "tr.quote.why.tcNoPlan" };
const TR_QUOTE_STATES = ["running", "halted", "unconfirmed"];
const TR_QUOTE_BROKERS = ["president", "capital", "sinopac"];
const trQuoteWhy = (reason) => { const why = String(reason || ""); return TR_QUOTE_WHY[why] || (why.indexOf("not_ok") === 0 ? "tr.quote.why.notOk" : "tr.quote.why.noFile"); };
function trQuoteLine(r, env, id, state, lots) {
  const ids = r ? trVenueIds(r) : [], broker = TR_QUOTE_BROKERS.find((b) => id === b || ids.indexOf(b) >= 0);
  const q = env === "local" && lots && TR_QUOTE_STATES.indexOf(state) >= 0 && r && r.twfutures_live_source;
  if (!q || typeof q !== "object") return null;
  const tc = q.tc === true;
  if (!broker && !tc) return null;
  if (tc) {
    if (q.source === "touchance" || q.reason === "paused") return { key: "tr.quote.live", why: null, fallback: false, broker: "touchance", b: "touchance", tc };
    if (TR_QUOTE_BROKERS.indexOf(q.source) >= 0) return { key: "tr.quote.liveWhy", why: trQuoteWhy(q.reason), fallback: true, broker: q.source, b: "touchance", tc };
    return { key: "tr.quote.blave", why: trQuoteWhy(q.reason), fallback: true, broker: "touchance", b: "touchance", tc };
  }
  // paused = 市場沒開(worker 在時段外重蓋快照):不是退路,照正常句
  if (q.source === broker || q.reason === "paused") return { key: "tr.quote.live", why: null, fallback: false, broker };
  const held = broker === "president" ? trPresLoginHeld(r, broker) : broker === "sinopac" ? trSpLoginHeld(r, broker) : trCaplLoginStopped(r, broker);
  return { key: "tr.quote.blave", why: held ? "tr.quote.why.noLogin" : trQuoteWhy(q.reason), fallback: true, broker };
}
// 讀帳失敗的原因:多數 lib 回「stage: msg」字串;統一的是物件 {stage, type, msg}(10-08 e2e 畫成 [object Object])
function trAcctErr(err) {
  if (err && typeof err === "object") return { stage: String(err.stage || "—"), msg: String(err.msg || err.message || "") };
  const m = /^([a-z_]+):\s*(.*)$/i.exec(String(err || ""));
  return m ? { stage: m[1], msg: m[2] } : { stage: "—", msg: String(err || "") };
}
function trFailedIds(r) { return trVenueIds(r).filter((id) => { const e = trLiveEntry(r, id); return !!e && !e.ok && !trPosPending(e) && !trCapWip(r, id) && !trPresWip(r, id) && !(typeof trSpWip === "function" && trSpWip(r, id)) && !(typeof trSpRetryAt === "function" && trSpRetryAt(r, id) !== null) && !(id === "president" && trPresBooting(r, Date.now())) && !(id === "capital" && trCaplBooting(r, Date.now())) && !(typeof trSpBooting === "function" && trSpBooting(r, id, Date.now())) && !(typeof trVenueWait === "function" && trVenueWait(r, id)); }); }
/* 綁著的只有開通中的統一、對帳器也沒在跑 = 開通還沒做完(0.1.18 Wei 實測:存了帳密、憑證 ok、probe 還在跑,頁面就講
   「串接失敗 · 已暫停 · Blave 重開過」)。對帳器在跑的不算:開通過、之後 worker 才失敗的那種照一般狀態機走,暫停鈕要在。
   機器重開相關的兩態(停著 / 沒停住)一律優先於 setup:那是真錢警示,開通中也不能藏。
   只有這台電腦視角(st.cloud = 雲端那份):雲端主機的回報也帶 president_connect,但「繼續」開的框只接這台電腦的統一
   (cxModalOpen 在雲端退成模擬),雲端照一般狀態機、開通交給網頁(稽核 integ-0118 B-2) */
function trSetupOnly(st) { const r = st && st.report, ids = trVenueIds(r); return ids.length > 0 && !(st && st.cloud) && ids.every((id) => trPresWip(r, id) || trCaplWip(r, id) || (typeof trSpWip === "function" && trSpWip(r, id))) && !trRecRunning(st) && !trRestartStopped(r) && !trRestartUnconfirmed(r); }
// 有沒有帳戶 = 有沒有綁定,不看這一輪讀帳成不成功(稽核 S5):交易所讀帳 API 暫時失敗時對帳器可能還在下單,
// 這時把整頁換成 onboard、把「暫停下單」拿掉,等於在最需要出口的時候拿走出口。讀帳失敗另外標在狀態行上。
/* 只剩加開帳戶(原本那個帳戶解除了)時 venues 裡沒有四格都在的(加開帳戶沒有 lib/order_<id>.py):照 trade_accounts 的 bound 算,
   不落 noaccount(程式稽核 P1-3) */
// 帳戶視圖(trAcctLens,r.__acct)只看這個帳戶自己那一格(= 網頁 pfLens 上的 pfBound),不看別的帳戶綁不綁
function trHasAccount(r) { if (r && r.__acct) return trVenueIds(r).length > 0; return trVenueIds(r).length > 0 || (trMulti(r) && Array.isArray(r.trade_accounts) && r.trade_accounts.some((a) => a && a.bound === true)); }
// 多帳戶每個綁著的帳戶都各自暫停了(程式稽核 P2-7;同網頁頁首):對帳器照跑,但沒有一個帳戶在下單
function trAllAcctsPaused(r) { const ta = trMulti(r) && Array.isArray(r.trade_accounts) ? r.trade_accounts.filter((a) => a && a.bound !== false) : []; return ta.length > 0 && ta.every((a) => a.halt && a.halt.halted === true); }

/* 狀態字判定(雲端 pfExecState 的移植)。順序有意義:沒帳戶最先——對帳器本來就不該在跑,說它「死了」是假話。
   電腦版多三件事:狀態檔還沒寫出來 = loading;狀態檔這一輪 build 失敗(只有 error、沒有 venues)= unknown——
   不是「沒帳戶」,不能畫 onboard;常駐程式不在(st.alive 為 false)時狀態檔是舊的,裡面的「對帳器活著」不能信。 */
// 報告的 reconciler.stopped = { reason: "machine_restart", at } | null(機器端記的「為什麼停」)
/* 雲端連交易所「已存到、等回報」那一態等多久(Wei 09-22):過了就換成「主機沒回報」並把鈕還回來。
   畫面上不倒數(S5 §4.1)——這只是上限。3 分鐘 = 回報週期 120–180 秒的上緣 */
const TR_CX_SAVED_MS = 180000;
function trCxSavedStale(saved, nowMs) { return !!saved && typeof saved.at === "number" && nowMs - saved.at >= TR_CX_SAVED_MS; }
/* 模擬帳戶送出去之後直接當成已連接(spec v2 §5 末、稽核 S-1):模擬沒有「金鑰對不對」要等主機驗,等待態只會讓人以為沒接上。
   這段時間畫下單設定的骨架,等主機那份回報把真資料填進來;超過上限(同真實交易所)才退回 onboard 講「主機沒回報」。
   真實交易所不走這裡:權限檢查的結果要等主機確認,照舊走「連接中…」 */
function trCxAssumed(saved, nowMs) { return !!saved && saved.venue === "paper" && !trCxSavedStale(saved, nowMs); }
function trRestartStopped(r) { const x = r && r.reconciler && r.reconciler.stopped; return !!(x && typeof x === "object" && x.reason === "machine_restart"); }
/* 「重開過、什麼單都不下」是哪一種(eval-downtime-behavior-unified;Wei:電腦版結束再打開也算):
   "machine" = 雲端主機重開後對帳器停著;"app" = 這台電腦上次在下單中、Blave 被結束再打開
   (監督者說沒在跑、也沒人要它跑,但對帳器留過心跳 = 以前跑過;從來沒跑過的才叫「尚未啟動下單」);其餘 null */
/* 主機重開、但沒能確認停住(spec-restart-gated-false-display):舊對帳器沒有重開閘門、停止之後又有心跳 = 它在跑、什麼都不擋。
   **嚴格 === false**:缺欄位(舊 runtime)或 true 照現行(已暫停 + B)。只有雲端會有 */
function trRestartUnconfirmed(r) { const x = r && r.reconciler && r.reconciler.stopped; return !!(x && typeof x === "object" && x.reason === "machine_restart" && x.gated === false); }
/* 已暫停的 HALT 是不是「什麼單都不下」(A′,audit-trading-ux 1-2;規則同 api agent_event_copy):
   portfolio / web / user / flatten / desktop 與缺欄位 = A(不開新倉、平倉停損照走);其他自動來源(reconciler、日後新增的)= A′。
   預設保守:不認得的來源寧可講「什麼單都不下」 */
const TR_HALT_KEEP_EXITS = ["portfolio", "web", "user", "flatten", "desktop"];
/* 新 runtime 在 halt 裡帶 holds_all(halt.halted 時一定有):true = 那家交易所什麼單都不下(平倉停損也不跑),false = 單純 HALT。
   有它就只看它——換金鑰後答完「同一個帳戶」,HALT 的 source 還是 reconciler,照來源名單會講成「什麼單都不下」,那時是假話。
   欄位不在(舊 runtime)才退回來源名單 */
/* 0.1.27 起的 lib:HALT = 完全凍結(runtime 帶 halt.freeze,沒暫停時也帶,給暫停框用)。true = 暫停期間什麼單都不送,
   平倉、減碼、停損停利都算;缺欄位(舊 runtime)或 false(機器上的 lib 還沒更新)= 舊講法(不開新倉、平倉停損照走) */
function trHaltFreeze(r) { return !!(r && r.halt && r.halt.freeze === true); }
/* 用戶自己按的暫停(含沒有 source 的手動 HALT):凍結時講「什麼單都不送」,不講「問題處理好之後」那句(那是自動暫停的) */
const TR_HALT_USER = ["web", "user", "flatten", "desktop"];
function trHaltByUser(h) { const src = h && h.source; return !src || TR_HALT_USER.indexOf(src) >= 0; }
// 手機送來的暫停(main.js haltFromPhone 帶 reason "phone",runtime _cmd_halt 記 source web):daemon 沒在跑時事件列沒有那一筆,狀態列照這個換字
function trHaltByPhone(h) { return !!h && h.source === "web" && h.reason === "phone"; }
// agent 自己按的急停:機器上的 agent(agent)與電腦版 agent 經 MCP 在雲端主機按的(desktop-agent;references/lib.md)
function trAgentHalt(h) { return !!h && (h.source === "agent" || h.source === "desktop-agent"); }
/* 多帳戶整機暫停時,有帳戶自己的 HALT 連平倉停損都停(holds_all):整機那句不能講「平倉停損照常」(設計稽核 r2 S7)——寧可講全停(停損敘述只能往保守說) */
function trAcctStopsAll(r) {
  if (!r || r.__acct || !(r.halt && r.halt.halted) || typeof trMulti !== "function" || !trMulti(r)) return false;
  return (r.trade_accounts || []).some(trAcctHoldsAll);
}
// 這個帳戶自己的 HALT 連平倉停損都停:剛新增、從沒啟動過的(account_added)不算——沒有部位要平(設計稽核 r4 S1)
function trAcctHoldsAll(a) { return !!a && a.bound !== false && !!a.halt && a.halt.halted === true && a.halt.source !== "account_added" && trHaltStopsAll(a.halt); }
function trHaltStopsAll(h) {
  if (h && typeof h.holds_all === "boolean") return h.holds_all;
  const src = h && h.source; return !!(h && typeof src === "string" && src && TR_HALT_KEEP_EXITS.indexOf(src) < 0);
}
/* 換金鑰後讀不到帳戶 id、Blave 在那家還有部位(spec-account-confirm + 機器端契約):report.account_guard.book_hold =
   { venue, reason(英文 runtime 敘述,**不顯示、不解析**), since }——reporter 只在要問用戶時送這一塊,不帶 ask / halted
   (網路類錯誤的暫扣不送,機器自己重試)。所以「這一塊在」就是要問;萬一日後帶了 ask:false,照「不問、只講狀態行」處理 */
function trBookHold(r) {
  const g = r && r.account_guard, h = g && typeof g === "object" ? g.book_hold : null;
  return h && typeof h === "object" && typeof h.venue === "string" && /^[a-z0-9]{2,20}$/.test(h.venue) ? h : null;
}
function trAcctAsk(r) { const h = trBookHold(r); return !!h && h.ask !== false; }
/* 帳戶沒確認時送的 resume / resume_wait:機器回 ok、結果是 "held: <venue> awaits book_account_confirm",HALT 照舊。
   回那一家的 id(給畫面講「還沒確認所以沒恢復」);不是這一種回 null */
function trHeldVenue(res) {
  const m = res && res.ok && typeof res.result === "string" ? /^held: ([a-z0-9]{2,20}) awaits/.exec(res.result) : null;
  return m ? m[1] : null;
}
/* 沒有交易所、但主機重開後停著(audit 2-1):紀錄檔只有「啟動下單」清得掉,連用戶自己策略程式下的單也被擋。
   不能掉進 onboard 沒有出口——狀態行照講、標頭照給「啟動下單」。沒確認停住(gated:false)那一種不在這裡 */
function trNoAccountStopped(r) { return !!r && !!r.venues && !trHasAccount(r) && trRestartStopped(r) && !trRestartUnconfirmed(r); }
/* 重開停著、策略還沒用開機後的資料算完第一輪(runtime 的 stopped.recomputed === false;空集合算 true):
   「補齊部位」會照重開前的訊號下單,先鎖住;「等新訊號」照給。欄位不在(舊 runtime)= 照舊不鎖 */
function trRecomputing(r) { const x = r && r.reconciler && r.reconciler.stopped; return !!(x && typeof x === "object" && x.recomputed === false); }
/* 已暫停那一行的原因句(狀態行與標頭的正文墨色切段共用同一個,不各寫一份):重開過 = B(主機 / Blave 各一句,優先);
   HALT 自動來源 = A′(C 裡沒有啟動鈕,換成指向更新那一句);其他 HALT = A */
/* 沒有策略設金額(Z,v2 §9-1)時不叫人按「啟動下單」(那顆停用了):句子前半照講,尾巴跟著畫面上實際有的鈕——
   先到策略組合設定金額再啟動。C 不算 Z(照現行) */
/* done = 這一頁剛答完帳戶確認的結果({ venue, outcome: "kept" | "reset" }),只在記憶體、HALT 還在時用(spec §3.2):
   答完之後的暫停句講清楚「同一個」與「從零開始」各自的後果;重新載入就退回一般那句 */
/* Bitget 換帳戶類型後倉位對不上而自動暫停(lib/account_bitget 寫進 HALT、runtime halt_state 帶出 halt.mismatch):
   { kind, venue, mode, legs: [{ symbol, side, before, now }] },before / now 是數量,null = 那一邊沒有這一腿。
   英文 reason 不顯示;清單由 trPaintMismatch 畫在狀態句下面。形狀不對就當沒有 */
function trHaltMismatch(r) {
  const h = r && r.halt, m = h && h.halted ? h.mismatch : null;
  return m && typeof m === "object" && m.kind === "bitget_mode_mismatch" && Array.isArray(m.legs) && m.legs.length ? m : null;
}
/* 下單結果不明、Blave 追蹤不了而整台暫停(lib/portfolio.UNPARKED_TAG 開頭的 HALT reason):回那個標的,不是就 null。
   英文 reason 不顯示,換成 tr.haltUnconfirmed / tr.ov.evHaltUnconfirmedNote */
// execution_interrupted 的 keys 是記號名(「BTCUSDT#market(market), …」):用戶看標的
function trHangKeys(keys) {
  const out = [];
  for (const k of String(keys || "").split(/,\s*/)) { const s = k.replace(/\(.*$/, "").split("#")[0].replace(/@spot$/, "").trim(); if (s && out.indexOf(s) < 0) out.push(s); }
  return out.join(", ");
}
/* 送單執行到一半中斷(lib/execute.py reap_dead_inflight、TWAP 當掉,source execute)與成交沒寫進帳本(lib/portfolio.py)是同一類:可能已成交。
   source portfolio 不能整個算:Hyperliquid 錢包失效也用它,那種沒有漏成交 */
function trHaltUnconfirmedSym(h) {
  const reason = String((h && h.reason) || ""), src = h && h.source;
  if (src === "execute") { const x = /died mid-flight \((.*)\) — /.exec(reason) || /^TWAP crashed mid-run for (\S+) — /.exec(reason); return x ? trHangKeys(x[1]) : ""; }
  if (src === "portfolio" && /^orders\.jsonl write failed/.test(reason)) return "";
  if (!/^\[order_unconfirmed_unparked\]/.test(reason)) return null;
  const m = /^\[order_unconfirmed_unparked\] (\S+?):/.exec(reason);
  return m ? m[1].replace(/@spot$/, "") : "";   // "" = tagged, symbol unreadable → the nosym sentence
}
/* 事件列「已自動暫停下單 — 」後面那句:帶標的;讀不到標的用沒有標的的那句。acct:只停了那一個帳戶,跟送單時卡住同一句 */
function trHaltUnconfirmedNote(h, acct) {
  const sym = trHaltUnconfirmedSym(h);
  if (acct) return sym ? t("tr.ov.evExecHangAcctNote", { sym }) : t("tr.ov.evExecHangAcctNoteNosym");
  return sym ? t("tr.ov.evHaltUnconfirmedNote", { sym }) : t("tr.ov.evHaltUnconfirmedNoteNosym");
}
/* 已暫停時(多半是用戶自己按的)停放單帳戶讀 3 次對不上:對帳器不改 HALT 的原因,記進 halt.unexplained(lib/guard.annotate_halt,
   runtime halt_state 帶出)[{park_id, venue, symbol, at, reason}]。雲端的 halt 事件帶 data.unexplained、park_id,沒有 venue */
function trHaltUnexplained(h) {
  const own = trHaltPark(h);
  return (h && h.halted && Array.isArray(h.unexplained) ? h.unexplained : []).filter((u) => u && typeof u.park_id === "string" && u.park_id).concat(own ? [own] : []);
}
/* 還在下單時發現對不上、機器自己掛的暫停:哪一家、哪個標的在 halt.park_mismatch(不是陣列),時間與原因句就是這個暫停的。跟 unexplained 同一種處理,兩個可能同時有 */
function trHaltPark(h) {
  const m = h && h.halted ? h.park_mismatch : null;
  return m && typeof m === "object" && typeof m.venue === "string" && m.venue ? { park_id: m.park_id, venue: m.venue, symbol: m.symbol, at: h.at, reason: h.reason } : null;
}
// 群益的 park_id 是 "capital:TMF@…"、永豐 "sinopac:TXF@…",統一的是合約 "TMFK6@…"(manager/reconciler._park_id);雲端事件沒有 venue／symbol,從 park_id 拆
function trUnxVenue(u) {
  const m = /^(capital|sinopac):/.exec(String((u && u.park_id) || ""));
  const v = u && typeof u.venue === "string" && u.venue ? u.venue : m ? m[1] : "president";
  return trVenueLabel(v, true);
}
function trUnxSym(u) {
  if (u && typeof u.symbol === "string" && u.symbol) return u.symbol;
  return String((u && u.park_id) || "").replace(/^(?:capital|sinopac):/, "").split("@")[0];
}
/* 暫停原因行:HALT 檔有 unexplained 時,帳戶對不上那兩句放最前面(哪家、哪個標的、先核對、差額歸你),原本的底句照留在後面。
   兩家都列、標的去重;zh 句間不空格(designer halt-unexplained-copy-review §一 組裝規則,同網頁)。主機重開停住也接:HALT 檔與
   unexplained 跨重開都在(重開停住是另一個檔),同網頁 pfHaltUnxBits。{btn} 是頁首實際出的那顆鈕:btn() 回它的 key(trHeadBtn,跟 trPaintHead 同一份判斷;
   同網頁 pfHaltUnxBtn),只在真的要講時才算;沒給 = 啟動下單 */
function trHaltReasonText(r, done, btn) {
  const base = trHaltReasonBase(r, done), unx = trHaltUnexplained(r && r.halt);
  if (!unx.length) return base;
  const zh = LANG === "zh", list = (a) => a.filter((x, i) => x && a.indexOf(x) === i).join(zh ? "、" : ", ");
  const venue = list(unx.map(trUnxVenue)), symbols = list(unx.map(trUnxSym));
  const head = symbols ? t("tr.haltUnexplained", { venue, symbols }) : t("tr.haltUnexplainedNosym", { venue });
  const unxBtn = t(typeof btn === "function" ? btn() : "tr.start");
  return [head, t("tr.haltUnexplainedDo", { btn: unxBtn }), trHlVague(r, r.halt.reason) ? t("tr.haltReasonFreeze") : base].join(zh ? "" : " ");
}
function trHaltReasonBase(r, done) {
  const rk = trRestartKind(r), z = trNoAmounts(r) && !trRestartUnconfirmed(r), H = !!(r && r.halt && r.halt.halted);
  const vl = (v) => (typeof trVenueLabel === "function" ? trVenueLabel(v, true) : v), bh = trBookHold(r);
  if (H && bh && bh.ask !== false) return t("tr.acct.reason", { v: vl(bh.venue) });   // 要回答的那一題優先:它的出口是「確認帳戶」,不是啟動下單
  if (H && !bh && done && (done.outcome === "kept" || done.outcome === "reset")) return t(done.outcome === "kept" ? (trHaltFreeze(r) ? "tr.acct.doneSameFreeze" : "tr.acct.doneSame") : "tr.acct.doneDiff", { v: vl(done.venue) });
  // 主機重開停住(machine)仍優先:那時什麼單都不下的原因是重開,清單照樣畫
  const mm = rk !== "machine" ? trHaltMismatch(r) : null;
  const us = H && (rk !== "machine" || trWholeFailed(r)) ? trHaltUnconfirmedSym(r.halt) : null;   // 全部連接失敗:按啟動也起不來,不講重開,「不要手動補單」要留著(ma-manage R7.13)
  const usA = r && r.__acct && !r.__mhalt ? "Acct" : "";   // 帳戶自己的暫停:只有這個帳戶不送單
  if (us) return t("tr.haltUnconfirmed" + usA, { sym: us });
  if (us === "") return t("tr.haltUnconfirmed" + usA + "Nosym");   // 讀不到標的:大寫開頭、留「不要手動補單」的那句(designer 複查 P3)
  if (mm) return t(mm.mode === "classic" ? "tr.haltBitgetMismatchClassic" : "tr.haltBitgetMismatchUta", { n: mm.legs.length });
  // Bitget 40731 的 CREDENTIAL HALT:通用那句叫人「修金鑰」,同一種金鑰重綁也沒用,講要換哪一種
  if (H && rk !== "machine" && /\[bitget_copy_trading_key\]/.test(String((r.halt && r.halt.reason) || ""))) return t("tr.haltBitgetCopyKey");
  const hk = H && rk !== "machine" ? trHlHaltKey(r, r.halt.reason) : null;
  if (hk) return t(hk);
  // 照 HALT 的實際原因講(Mac e2e 10-14:解綁造成的暫停被講成「Blave 重開過」)。主機重開停住(machine)那一種最根本,照舊優先;
  // 解綁那一種再分下單程式在不在跑:沒在跑就什麼單都不下,在跑照 A 的規則(不開新倉、平倉照常)
  // 「平倉與停損停利照常執行」只有對帳器真的活著才成立(從沒啟動過、自己掛了、解綁時被停掉都不成立;稽核 r4 P1-2)
  // 讀帳是空的、策略還記著部位(manager/reconciler.py account_guard_decide):通用句的「處理好後」沒有對象,講是什麼、怎麼放行。
  // 比對機器的英文原因(還沒有 tag);Z 時啟動鈕停用,不叫人按它,退回通用的 Z 句
  if (H && rk !== "machine" && !z && /^positions read back empty/.test(String((r.halt && r.halt.reason) || ""))) return t("tr.haltEmptyRead");
  // 一小時內第 3 次卡住、監看掛的暫停(source hang_watch):英文 reason 不顯示。Z 時啟動鈕停用,不叫人按它,同讀帳是空的那句退回通用的 Z 句
  if (H && rk !== "machine" && !z && r.halt && r.halt.source === "hang_watch") return t("tr.haltHangWatch");
  // 舊規則留下的讀帳暫停(spec halt-silent-b §3):現在讀得到講「一度讀不到，現在正常」,還讀不到講「讀不到」;出口是旁邊的〔啟動下單〕
  const hr = H ? trHaltRead(r) : null;
  if (hr) return trHaltReadText(hr);
  if (H && !trAcctStopsAll(r) && rk !== "machine" && /^exchange unbound/.test(String((r.halt && r.halt.reason) || ""))) {
    const sup = r.daemon && r.daemon.reconciler, alive = !!(r.reconciler && r.reconciler.alive) && !(sup && sup.running === false);
    // 解除連接之後又連回來了(報告裡有連好的交易所):講過去式,不然讀起來像現在還斷著(spec retention-p1 §6.2;鈕就在頁首,不寫動作)
    const back = trHasAccount(r) ? "Back" : "";
    return t(alive ? (trHaltFreeze(r) ? "tr.haltUnbound" + back + "Freeze" : "tr.haltUnbound" + back) : "tr.haltUnbound" + back + "Off");
  }
  // 換帳戶(綁新的一家把舊的擠掉,command_listener 寫 venue rebind)也是機器自己掛的:落到通用句會像用戶自己按了暫停(designer replace-paper A 案)
  if (H && !trAcctStopsAll(r) && rk !== "machine" && /^venue rebind/.test(String((r.halt && r.halt.reason) || ""))) {
    const sup = r.daemon && r.daemon.reconciler, alive = !!(r.reconciler && r.reconciler.alive) && !(sup && sup.running === false);
    return t(alive ? (trHaltFreeze(r) ? "tr.haltRebindFreeze" : "tr.haltRebind") : "tr.haltRebindOff");
  }
  // ZH(「新倉也被擋著——包含你自己的策略程式下的單」)只在真的有自己下單的策略時講;沒有就退回 Z 那一句
  return rk === "machine" ? t(z ? "tr.cloud.restartStoppedZ" : trRestartFlat(r) ? "tr.cloud.restartStoppedFlat" : "tr.cloud.restartStopped")
    : rk === "app" ? t(z ? "tr.restartStoppedLocalZ" : trRestartFlat(r) ? "tr.restartStoppedLocalFlat" : "tr.restartStoppedLocal")
    : trHaltFreeze(r) && trHaltByUser(r.halt) && !trRestartUnconfirmed(r) ? t("tr.haltReasonFreeze")
    : trHaltStopsAll(r && r.halt) || trAcctStopsAll(r) ? (trRestartUnconfirmed(r) ? t("tr.cloud.haltReasonUnconfirmed") : t(z ? "tr.haltReasonAllZ" : r && r.__acct ? "macct.haltReasonAll" : "tr.haltReasonAll"))
    // 對帳器沒在跑(報告有 reconciler 欄、trRecAlive 不成立)時平倉停損也不走,不講「照常執行」(int-023 r2 P3-6):人按的寫「什麼單都不送」,
    // 其他寫全停那句不叫人按啟動的版本(對帳器停著時出口不一定是啟動下單:雲端重開要先更新主機,B1)
    : r && r.reconciler && (!trRecAlive(r) || trWholeUnread(r)) ? t(trHaltByUser(r.halt) ? "tr.haltReasonFreeze" : "tr.haltReasonAllZ") : t("tr.haltReason");
}
/* 頁首一行(spec trade-header-simplify §2、§7):下面這幾態的狀態句寫成「狀態詞(含後果)· 原因」一整行,鈕旁不另起原因行。
   回 { text, tip }(tip = 掛在狀態句上的 tooltip,不改決定的說明;模擬帳戶沒有交易所端停損單,不出),其餘各態回 null、照 trHaltReasonText。
   判斷順序照 trHaltReasonBase:前面那幾種專屬原因(結果不明、Bitget、換帳戶、讀帳是空的、卡住三次、重開)一律 null;帳戶對不上(unexplained)要先做的那兩句也不併 */
/* 暫停中平倉與停損還會不會跑:對帳器真的活著、HALT 不是凍結、也不是全停的那一種(holds_all,同網頁 pfHaltHoldsAll)。
   頁首一行與事件列那句「平倉與停損停利照常執行」共用(稽核 M-3、B6) */
/* 對帳器真的在跑:心跳新鮮,而且 supervisor 沒說它停了(剛死、心跳還沒過 300 秒那段;稽核 M-3、B6) */
function trRecAlive(r) {
  const sup = r && r.daemon && r.daemon.reconciler, infos = trRecInfos(r);
  if (infos) return infos.some((i) => i.running === true);   // 多帳戶:任一支在跑(同 trExecState)
  return !!(r && r.reconciler && r.reconciler.alive) && !(sup && sup.running === false);
}
// 多帳戶整機暫停時有帳戶自己 holds_all(trAcctStopsAll):不算照常(設計稽核 r3 R1;頁首由 trHeadSimple 點名那幾個帳戶,事件列不講照常)
function trExitsRun(r) {
  return trRecAlive(r) && !trHaltFreeze(r) && !trHaltStopsAll(r && r.halt) && !trAcctStopsAll(r) && !trWholeUnread(r);
}
/* 整機暫停、有帳戶 holds_all 時取代「平倉停損照常」的那句(設計稽核 r3 R1):點名一個、兩個以上寫數,全部都是就寫全停那句。不是這種情況回 null */
function trPausedSomeText(r) {
  if (!trAcctStopsAll(r) || !trRecAlive(r) || trHaltFreeze(r) || trHaltStopsAll(r.halt) || trWholeUnread(r)) return null;
  const list = trAcctList(r, typeof trVenueLabel === "function" ? (v) => trVenueLabel(v, true) : undefined), held = list.filter(trAcctHoldsAll);
  // 每個連著的帳戶都連平倉停損也停:不點名、不寫數,整句就是「已暫停，停損也不執行」(第四輪稽核 P3;網頁同判斷)
  if (held.length === list.filter((a) => a.bound !== false).length) return t("tr.head.pausedAll");
  return held.length === 1 ? t("macct.head.pausedSome", { name: held[0].name }) : t("macct.head.pausedSomeN", { n: held.length });
}
/* 暫停時停損單那句(= 網頁 pfExStopSay;頁首提示、暫停框、啟動框、系統通知都照這個分類):模擬、台灣期貨沒有交易所端停損單,
   Blave 也不在 Hyperliquid 掛停損單。"hl" 只有 Hyperliquid、"hlMix" 還接了別家、"ex" 只有別家、null 不出。一家都沒連照通用那句 */
function trStopKind(vids) {
  const real = vids.filter((v) => v !== "paper" && !trTwFutVenue(v)), hl = real.indexOf("hyperliquid") >= 0, other = real.some((v) => v !== "hyperliquid");
  return hl ? (other ? "hlMix" : "hl") : other || !vids.length ? "ex" : null;
}
// 範圍裡的交易所:看著一個帳戶(scope = 清單那一列,或帳戶視圖)只算那一個;整機層算每個連著的帳戶;單帳戶主機算綁著的每一家
function trStopVens(r, scope) {
  const one = scope ? scope.id : r && r.__acct, l = !one && trMulti(r) ? trAcctList(r) : [];
  return one ? [trAcctVenue(one)] : l.length ? l.filter((a) => a.bound !== false).map((a) => a.venue) : trVenueIds(r);
}
function trExStopSay(r, scope) {
  const k = trStopKind(trStopVens(r, scope));
  return k ? t(k === "hl" ? "tr.head.stopTipHl" : k === "hlMix" ? "tr.head.stopTipHlMix" : "tr.head.stopTip") : null;
}
function trHeadSimple(r, done, scope) {
  const h = r && r.halt; if (!h || !h.halted || trRestartUnconfirmed(r) || trHaltUnexplained(h).length) return null;
  const tip = trExStopSay(r, scope), reason = String(h.reason || ""), z = trNoAmounts(r), sz = trSetupZ(r), rk = trRestartKind(r);
  const bh = trBookHold(r);
  if (bh && bh.ask !== false) return { text: t("tr.head.acct"), tip };
  if (!bh && done && (done.outcome === "kept" || done.outcome === "reset")) return null;
  if (rk === "machine" && trWholeFailed(r) && trHaltUnconfirmedSym(h) === null) return { text: t("tr.head.pausedAll"), tip };   // 全部連接失敗又重開:不講重開(R7.13)
  if (rk === "machine" || trHaltUnconfirmedSym(h) !== null || trHaltMismatch(r) || /\[bitget_copy_trading_key\]/.test(reason)) return null;
  if (trHlVague(r, reason, scope)) return { text: t("tr.head.pausedAll"), tip };
  if (trHlHaltKey(r, reason)) return null;
  /* 整機暫停中頂列選了一個帳戶(scope = 清單那一列;頁首仍是整機層):這個帳戶自己 holds_all → 對它講停損也不執行(設計稽核 r3 R1) */
  if (scope && !r.__acct && scope.halt && scope.halt.halted === true && trHaltStopsAll(scope.halt)) return { text: t("tr.head.pausedAll"), tip };
  // some = 部分帳戶 holds_all:原本寫「平倉停損照常」的地方改點名那幾個帳戶;all 照整機那一份(其他帳戶照常)
  const some = trPausedSomeText(r), all = some ? false : !trExitsRun(r);   // 停損也不執行:凍結、全停的暫停、或下單程式沒在跑
  const keep = () => (some === t("tr.head.pausedAll") ? { text: some, tip } : { text: some || t("tr.head.pausedKeep"), tip: null });   // 全部帳戶都全停:同全停那句,帶停損提示
  /* 要先設定金額(Wei 12-15 簡化稽核 #1):選了策略金額全是 0,或缺路由又不是「解除連接後金額還在」(換帳戶、模擬被擠掉、其他)——
     三種原因出路都是同一顆〔到策略組合設定〕,併成一句。多帳戶主機不在這裡判 */
  const needAmt = !trMulti(r) && trHasAccount(r) && (sz || (trUnrouted(r).length > 0 && !trReroute(r)));
  if (needAmt) return { text: t(all ? "tr.head.pausedAll" : "tr.halted") + " · " + t("tr.head.needAmt"), tip: all ? tip : null };
  // 換帳戶(綁新的一家把舊的擠掉)同重新連接那一態(設計實作審查對照表 #1);下單程式還在跑、沒凍結時停損照走,不講「停損也不執行」
  if (/^venue rebind/.test(reason)) return all ? { text: t("tr.head.pausedAll"), tip } : keep();
  // 解除連接那一種跟 trHaltReasonBase 一樣排在 Blave 重開(app)之前:解除時對帳器被停掉,報告看起來就像重開過
  if (/^exchange unbound/.test(reason)) {
    if (!trHasAccount(r)) return null;
    return trReroute(r) ? (all ? { text: t("tr.head.pausedAll"), tip } : keep()) : null;
  }
  if (rk) return null;   // Blave 重開過:照舊那組句子(重開的事要講)
  if (!z && (/^positions read back empty/.test(reason) || h.source === "hang_watch")) return null;
  // 讀帳類暫停(kind read)有新鮮讀數(trHaltRead)就講原因句、不落 pausedKeep(spec halt-silent-b 檔尾補註,int/023 稽核 P2-1);讀數過期或沒帳戶照一般那套,同網頁 pfHaltRead(r2 P3-1)。排在要先設定金額與重開之後
  if (h.kind === "read" && trHaltRead(r)) return null;
  // 全部連接失敗:不分誰按的、有沒有設金額都寫短句(頁首的鈕是〔重新測試〕,ma-manage R7.12)
  if (trWholeFailed(r)) return { text: t("tr.head.pausedAll"), tip };
  // 一個都讀不到、不是全部失敗:人按的寫短句,機器自動暫停的留原因句
  if ((trHaltFreeze(r) && trHaltByUser(h)) || (trWholeUnread(r) && !trHaltStopsAll(h))) return z ? null : { text: t("tr.head.pausedAll"), tip };
  if ((some || trExitsRun(r)) && !z) return keep();
  return null;
}
/* ── 沒有策略設金額(spec-desktop-update-experience-v2 §8,Wei 09-23)──
   Z = 沒有任何一條策略的金額 > 0。讀不到設定檔(config: null)不算 Z:不知道有沒有金額,照現行、不猜。
   Z 時「啟動下單」停用(沒有東西可以啟動) */
function trNoAmounts(r) {
  if (!r || typeof r !== "object" || r.config === null || trReroute(r)) return false;
  return trTradableFunded(r, false, true) === 0 || trUnrouted(r).length > 0;   // 多帳戶看所有連著的帳戶(自己暫停的有金額也不是「沒有金額」);沒路由、又沒有能沿用的金額:runtime 啟動時拒絕(NEEDS_ROUTING)
}
/* 解除連接後又連回來、路由空著、金額還在(spec trade-header-simplify §3.1):〔啟動下單〕照樣能按,啟動框先照原金額送一次 amounts
   (runtime 存檔時繼承唯一連著的那家,路由就補上),成功再送 resume。多帳戶主機(路由在 allocations)不算 */
function trReroute(r) {
  /* 對帳器還活著時不算(spec R1 的前提;舊 lib 在 HALT 下仍會送減倉腿,amounts 一落地就可能先成交,稽核 B12)。
     舊 lib(沒有等新訊號)只有補齊一種啟動,存好金額前補齊又列不出單:照舊停用、到策略組合存一次(同網頁) */
  const live = !!(r && r.reconciler && r.reconciler.alive);
  // 沿用金額只在解除連接後又連回來(Wei 12-14 裁示 5、7):換交易所、模擬被擠掉、其他缺路由一律到策略組合重新設定
  const unbound = /^exchange unbound/.test(String((r && r.halt && r.halt.reason) || ""));
  // 有一支還指到別家:金額是替那一家設的,不自動沿用到現在這家(沒清乾淨的模擬金額會變成真單)
  const un = trUnrouted(r);
  return !!r && unbound && !live && r.can_wait_start === true && !trMulti(r) && un.length > 0 && !un.some((n) => r.config.exchanges[n]) && trTradableFunded(r, true) > 0;
}
/* 解除連接時清過帳本、還沒重新啟動(HALT 還是解除連接那一筆):runtime 那本帳已經空了,對帳快照的 ledger 還是解除前那份(credentials_remove 不動
   last_reconcile.json),拿它算的補齊會少列。這段期間補齊停用、講存好金額後再列(§3.1、§9)。舊 lib(沒有 reset_venue_book)不清帳本,不算 */
function trBookReset(r) {
  const h = r && r.halt;
  return !!h && !!h.halted && /^exchange unbound/.test(String(h.reason || "")) && r.unbind_clears_book === true && !trMulti(r);
}
/* 選了策略、金額全是 0(含路由空著的):頁首〔設定金額〕在本頁開框,存了直接啟動(§3.2)。讀不到設定、一支都沒選不算 */
function trSetupZ(r) {
  const a = r && r.config && r.config.amounts;
  if (!a || typeof a !== "object" || trMulti(r) || trCfgUnread(r)) return false;
  const ns = Object.keys(a); return ns.length > 0 && !ns.some((n) => Number(a[n]) > 0);
}
/* 解除綁定後重新綁定(runtime 10-14 起解綁保留成員與金額、只清路由):有交易所綁著、金額 > 0 的成員路由是空的 → 還沒有對應的交易所,
   要先到策略組合存一次下單設定(runtime 存的時候繼承唯一綁著的那家)。舊 runtime 沒有 config.exchanges = 不判。回那幾支的名字。
   金額 0 的成員也算(runtime 的 NEEDS_ROUTING 閘門任何沒路由的成員都擋)。
   路由還指到沒有成對金鑰的那一家(換帳戶時路由沒清掉)也算:只看金鑰成對、整串比,跟 runtime _routing_block、網頁 pfBoundVenues 同一個判法;
   不用 trVenueIds(那支還要求下單程式齊全)。不是字串的壞路由不算:存也會被拒,由 runtime 的 BAD_ROUTE 講 */
/* 多帳戶的整機層(程式稽核 r2 N6):「綁哪家」不能只看原本那個帳戶(加開帳戶 order:false 進不了 trVenueIds,原本帳戶是永豐、
   金額只在 binance__a3 時整機被判成沒金額、〔啟動下單〕停用)。整機啟動會起來的帳戶(trWholeStartIn)各自在帳戶視圖上算再合併,
   同 trWholeAmounts／網頁 pfWholeStartAccts。不是多帳戶、已經是帳戶視圖 → null(照單帳戶算) */
// all = 所有連著的帳戶(「有沒有金額」:Z、暫停框的後果句;程式稽核 r3 R2,= 網頁 pfNoAmounts 看整份);不給 = 整機啟動會起來的那幾個(計畫句、補齊)
function trWholeLenses(r, all) {
  if (!r || r.__acct || !trMulti(r)) return null;
  const ta = (r.trade_accounts || []).filter((a) => a && TR_ACCT_ID_RE.test(String(a.id || "")) && (all ? a.bound !== false : trWholeStartIn(a)));
  return (r.trade_accounts || []).length ? ta.map((a) => trAcctLens(r, a.id)).filter(Boolean) : null;
}
// 整機層會起來的帳戶的交易所(去重,照清單順序)與給人看的那一串(框腳、啟動框的「{venue}上的部位」)
// go = 整台啟動框:不算「不會恢復」的帳戶(trWholeGo)
function trWholeVenues(r, go) { const ls = (trWholeLenses(r) || []).filter((x) => !go || !trHlDead(r, { id: x.__acct })); return ls.map((x) => trAcctVenue(x.__acct)).filter((v, i, a) => v && a.indexOf(v) === i); }
// prose = 句子裡(en 兩家用 and、三家以上逗號＋and;設計稽核 r3 R2);不給 = 框腳那種「·」標籤列,逗號。only = 只列這幾家(例:台灣期貨券商)
function trWholeVenueText(r, prose, only, go) {
  const ns = trWholeVenues(r, go).filter((v) => !only || only(v)).map((v) => trVenueLabel(v, true)), en = typeof LANG !== "undefined" && LANG === "en";
  if (!en) return ns.join("、");
  if (!prose || ns.length < 2) return ns.join(", ");
  return ns.length === 2 ? ns.join(" and ") : ns.slice(0, -1).join(", ") + ", and " + ns[ns.length - 1];
}
function trUnrouted(r) {
  const ls = trWholeLenses(r); if (ls) return [].concat(...ls.map(trUnrouted));
  const c = r && r.config, a = c && c.amounts, ex = c && c.exchanges;
  if (!a || typeof a !== "object" || !ex || typeof ex !== "object" || !trVenueIds(r).length) return [];
  const v = r.venues, bound = Object.keys(v).filter((id) => v[id] && v[id].credentials && v[id].pair).map((id) => id.toLowerCase());
  return Object.keys(a).filter((n) => !ex[n] || (typeof ex[n] === "string" && bound.indexOf(ex[n].trim().toLowerCase()) < 0));
}
// 配置的路由跟現在綁的那家不同(含空的):存檔鈕要能按,存一次讓 runtime 改走現在這家(它存的時候自己繼承,不必另帶)
function trRouteDirty(r) {
  if (trWholeLenses(r)) return false;   // 多帳戶:路由由 allocations 推(機器 _allocations_save),用戶沒有路由要存
  const c = r && r.config, a = c && c.amounts, ex = c && c.exchanges, vid = trVenueIds(r || {})[0] || null;
  if (!vid || !a || typeof a !== "object" || !ex || typeof ex !== "object") return false;
  return Object.keys(a).some((n) => ex[n] !== vid);
}
/* 這家能下的金額(post-connect-flow 第 1／5′ 列):金額 > 0 的策略裡,扣掉 trPickRows 同一套規則會鎖的——統一的非台指期、
   模擬交易的台股(台指期照機器支援)。回幾支。加密策略有金額、改綁統一 = 0:Z,「啟動下單」停用,原因行叫人先去策略組合。
   規則跟 runtime 存金額時的 NOT_TXF 同一條(command_listener):標的看得出來、而且確定不是台指期才不算;看不出來(清單與回報都沒有)算能下 */
// 台灣期貨券商(群益、統一、永豐;同網頁 TW_FUT_VENUES):純邏輯區用這條,不看 SINOPAC_LOCAL_ON——永豐沒開時不會有 sinopac 的帳戶與下單紀錄
function trTwFutVenue(id) { return id === "capital" || id === "president" || id === "sinopac"; }
// anyRoute = 不看路由(trReroute:存一次就會路由到現在這家,只問這家下不下得了)
function trTradableFunded(r, anyRoute, all) {
  const ls = trWholeLenses(r, all); if (ls) return ls.reduce((n, x) => n + trTradableFunded(x, anyRoute), 0);
  const a = r && r.config && r.config.amounts; if (!a || typeof a !== "object") return 0;
  const vid = trVenueIds(r)[0] || null, list = typeof TR !== "undefined" && TR && Array.isArray(TR.list) ? TR.list : [], st = r.states || {};
  return Object.keys(a).filter((n) => {
    if (!(Number(a[n]) > 0)) return false;
    const exm = r.config && r.config.exchanges;
    if (!anyRoute && vid && exm && typeof exm === "object" && !exm[n]) return false;   // 有綁交易所、這支卻沒有路由(解綁後重新綁定、還沒存):這家下不了它
    const x = list.find((y) => y.name === n) || {}, sym = String(x.symbol || (st[n] && st[n].symbol) || "").trim().toUpperCase();
    if (trTwFutVenue(vid) && (x.portfolio === true || !!(st[n] && st[n].weights))) return false;   // 投資組合:成分台灣期貨券商下不了(同網頁 pfTxfOnly)
    if (!sym) return true;   // 標的看不出來:不判(同 runtime NOT_TXF 的 fail-open)
    if (trTwFutVenue(vid)) return !!trTxfSpec(sym);   // 群益同一條(runtime MARKET_VENUE)   // 不去 R1:runtime 存的時候 TXFR1 不算台指期
    if (vid === "paper" && r.can_paper_twstock !== true) return !(x.twd === true || /^(?:TXF|MXF|TMF|\d{4,6}[A-Z]?(?:\.TWO?)?)$/.test(sym)) || !!trTxfSpec(sym);   // 同 TR_TWD_RE
    return true;
  }).length;
}
/* 剛綁好的頁首(第 5 列):Blave 重開過(rk app)但沒有金額、帳本上也沒有 Blave 的部位、也不是 ZH(暫停中又有自己會下單的策略程式)——
   「重開過」不影響任何決定,狀態行寫「尚未啟動下單」 */
function trAppRestartQuiet(r) {
  const sup = r && r.daemon && r.daemon.reconciler, H = !!(r && r.halt && r.halt.halted);
  const app = !trRestartUnconfirmed(r) && !trRestartStopped(r) && !!sup && sup.running === false && sup.wanted !== true && !!(r.reconciler && r.reconciler.heartbeat_at);
  return app && trNoAmounts(r) && !trBookRows(r).length;
}
/* Z 時標頭鈕的樣子。off = 啟動下單停用;reason = Z 自己那一句原因;noStart = 不出啟動鈕(B0)。
   有金額 / 重開沒確認停住(C,照現行)/ 其他態 → 全 false。頁首不出〔解除暫停〕(Wei 12-15 裁示 8、設計簡化複看 §1)。
   **這裡只決定鈕**:等回報那一行不歸它管(它在 Z 以外也要出),條件在 trPaintHead 的 trPendKey 那一段。 */
function trZView(state, r) {
  const none = { off: false, reason: null };
  // 沒有交易所 + 重開停止(B0):一定是 Z(沒有交易所就沒有金額可下),不出啟動鈕;狀態句自己帶出口,不另畫原因行(v2 §9-1)。
  // 跟沒連接交易所同一個樣子,出口是〔連接交易所〕,連好後按啟動下單 resume 會清掉重開停住
  if (state === "noaccount" && trNoAccountStopped(r)) return { off: true, reason: null, noStart: true };
  if (!trNoAmounts(r) || trRestartUnconfirmed(r)) return none;
  const H = !!(r.halt && r.halt.halted), R = trRestartStopped(r);
  /* 帳本上還有機器人的部位(0.1.20,Wei 10-08):Z 不再等於「沒有東西可以啟動」——HALT 只擋新倉腿,對帳器活著第一輪就會
     照金額 0 把帳本上的倉平掉;死角是對帳器沒在跑(dead / 重開停著)。
     這時主鈕照常是可按的「啟動下單」(走既有 resume ＋ restart_reconciler),原因行換成講帳本上有多少、按下去會先平掉;
     book 給畫面算口數／數量 */
  // 沒有路由(解綁後重新綁定、還沒存):runtime 啟動時拒絕 NEEDS_ROUTING——帳本上有部位也一樣,鈕停用、講要先存(稽核 r4 P2)
  if (trUnrouted(r).length && (state === "dead" || state === "halted")) return { off: true, reason: "tr.startOffNoAmt" };
  const book = trBookRows(r);
  if (book.length && (state === "dead" || state === "halted")) return { off: false, reason: "tr.startOnBook", book };
  /* 剛存完金額的那一段:鈕**照舊停用**(它作用在機器實際持有的設定上,沒確認就啟動是拿真錢賭);
     畫面上的理由由等回報那一句蓋掉——「還沒有策略設定金額,先到部位設定」在剛設定完的那一刻是假的,
     而且它叫人再去做一次他剛做完的事(spec-desktop-waiting-states §2)。蓋的動作在 trPaintHead。 */
  if (state === "dead") return { off: true, reason: "tr.startOffNoAmt" };
  // 自己寫程式下單、要放行的人請 agent 處理(Wei 12-15 裁示 8)
  if (state === "halted") return { off: true, reason: "tr.startOffNoAmt" };
  return none;
}
/* 還沒選策略／還沒設金額時缺的是哪一步(spec-autotrade-empty v3 §2)。只在「沒有任何金額 > 0、沒有沒路由的成員、讀得到設定」時成立;
   有金額但這家下不了、重新綁定後沒路由的照 0.1.24(回 null)。rows = 選擇策略框會列的候選(trPickRows,鎖照套),null = 清單還沒載入。
   "pick" 有能勾的 /"noStrat" 沒有回測完成的 /"noVenue" 有、但這家全鎖住 /"amt" 選了、金額全是 0 /
   "draft" 已存一支都沒有、選擇策略框有還沒儲存的草稿(draft = trZDraft();已存有成員時草稿不改判斷,照 "amt") */
function trZCase(r, rows, draft) {
  if (!r || typeof r !== "object" || r.config === null || trCfgUnread(r)) return null;
  const c = r.config && typeof r.config === "object" ? r.config : {}, a = c.amounts && typeof c.amounts === "object" && !Array.isArray(c.amounts) ? c.amounts : {};
  if (trUnrouted(r).length || Object.keys(a).some((n) => Number(a[n]) > 0)) return null;
  if (Object.keys(a).length) return "amt";
  if (draft) return "draft";
  if (!rows) return "pick";
  return rows.some((x) => !x.locked) ? "pick" : rows.length ? "noVenue" : "noStrat";
}
const TR_ZCASE_LINE = { pick: "tr.startOffNoPick", noStrat: "tr.startOffNoStrat", noVenue: "tr.startOffNoVenueStrat", amt: "tr.startOffZeroAmt", draft: "tr.startOffDraft" };
const TR_ZCASE_BTN = { pick: "tr.pick", noStrat: "ns.chip", noVenue: "ns.chip", amt: "po.goAmounts", draft: "po.goAmounts" };
/* 頁首與部位分頁在這一格怎麼畫(spec §2–§4、§6-1:一個畫面一句導引、一顆實心鈕)。
   o.zc = trZCase;o.pure = 純 Z(trZView 回 tr.startOffNoAmt、有啟動鈕);o.dead = 狀態行原本是「尚未啟動下單」(不是異常停止);
   o.pend = 等回報那一句的 key;o.wait = 等待中(canon:等待中絕不出霧);o.tab = 自動下單頁目前的分頁。
   回 fog = 部位要上的霧("pick" / "noStrat" / "noVenue" / "draft",null 不上);fogOn = 霧正在眼前;btn / fill = 頁首鈕字與實心(null = 不畫);
   status = 取代狀態行的 key(""= 空著留高度,null = 照舊);reason = 原因行的 key(undefined = 照舊 zv.reason 那條);desc = 停用的啟動下單 aria-describedby */
function trZGuide(o) {
  const zc = o.zc || null, fog = !o.wait && (zc === "pick" || zc === "noStrat" || zc === "noVenue" || zc === "draft") ? zc : null, fogOn = !!fog && o.tab === "pos";
  const line = zc ? TR_ZCASE_LINE[zc] : null, moved = !!(o.pure && o.dead && zc), pend = o.pend || null;
  return {
    fog, fogOn,
    btn: o.pure && !pend && !fogOn ? (zc ? TR_ZCASE_BTN[zc] : "po.goCfg") : null,
    fill: !!zc,
    status: moved ? (fogOn || pend ? "" : line) : null,
    reason: o.pure && zc ? (pend || (fogOn || moved ? null : line)) : undefined,
    desc: o.pure && fogOn ? "tr-pos-fog-msg" : moved && !pend ? "tr-desc" : "tr-noamt",
  };
}
/* 部位(帳上讀到的或快照的 positions / actual)裡 size ≠ 0 的合約列,給解除綁定框列要平的部位(trUbPositions)。
   回 [{ sym, v, lots }](v 帶正負號;沒有方向時是正的 size;lots = 這一筆是口數)。只數合約(@spot 不算) */
function trReleaseRows(m) {
  return Object.keys(m).filter((k) => !/@spot$/i.test(k) && m[k] && typeof m[k] === "object" && Number(m[k].size || m[k].qty || 0) !== 0)
    .map((k) => ({ sym: trCanonSym(k), v: trSigned(m[k]) || Number(m[k].size || m[k].qty), lots: m[k].unit === "contracts" || !!trTxfSpec(trCapitalCanon(k)) }));
}
/* 帳本(last_reconcile.ledger,lib/portfolio.ledger_positions)上機器人還持有的部位:size ≠ 0 的每一列(現貨也算——
   對帳器平的是整本帳,不只合約)。沒有快照 / 沒有帳本 = 空。列的形狀同 trReleaseRows */
function trBookRows(r) {
  const last = r && typeof r.last_reconcile === "object" ? r.last_reconcile : null, led = last && last.ledger;
  if (!led || typeof led !== "object") return [];
  return Object.keys(led).filter((k) => led[k] && typeof led[k] === "object" && Number(led[k].size || led[k].qty || 0) !== 0)
    .map((k) => ({ sym: trCanonKey(k), v: trSigned(led[k]) || Number(led[k].size || led[k].qty), lots: led[k].unit === "contracts" || !!trTxfSpec(trCapitalCanon(k)) }));
}
/* 重開停住、確定沒有部位(設計稽核 §3.8;= 網頁 pfRestartFlat):不講「部位沒有人在管」。只看自己帳本的主機、帳本讀到而且沒有不為 0 的、
   沒有結果不明的單,全部成立才算;任何一項不知道都回 false。這句講的是整台:多帳戶看每一個帳戶列(看著一個帳戶時也一樣)。
   結果不明的單只有帳戶列帶 order_unconfirmed,單帳戶主機從 order_errors 看 */
function trRestartFlat(r) {
  if (!r || r.self_ledger !== true || trHaltUnconfirmedSym(r.halt) !== null) return false;
  if (!trMulti(r)) return trLedgerFlat(r.last_reconcile) && trNoUnconfirmed(r.order_errors);
  const ta = r.trade_accounts;
  return Array.isArray(ta) && ta.length > 0 && ta.every((a) => !!a && trLedgerFlat(a.last_reconcile) && !!a.order_unconfirmed && typeof a.order_unconfirmed === "object" && !Object.keys(a.order_unconfirmed).length && trHaltUnconfirmedSym(a.halt) === null);
}
function trLedgerFlat(last) { const led = (last || {}).ledger; return !!led && typeof led === "object" && Object.keys(led).every((k) => { const p = led[k] || {}; return (typeof p.size === "number" ? p.size : p.qty) === 0; }); }
function trNoUnconfirmed(errs) {
  if (!Array.isArray(errs)) return false;
  const rows = errs.filter((e) => e && e.kind === "order_unconfirmed"), id = (e) => e.park_id || e.inflight_id, done = rows.filter((e) => e.released === true).map(id);
  return rows.every((e) => e.released === true || (!!id(e) && done.indexOf(id(e)) >= 0));
}
function trRestartKind(r) {
  if (trRestartUnconfirmed(r)) return null;   // 不是「什麼單都不下」:B 的原因行、重開後的啟動框那一行都不能帶出來
  if (trRestartStopped(r)) return "machine";
  const sup = r && r.daemon && r.daemon.reconciler;
  return sup && sup.running === false && sup.wanted !== true && r.reconciler && r.reconciler.heartbeat_at ? "app" : null;
}
function trExecState(st) {
  const r = st && st.report;
  if (!r) return "loading";
  if (r.error || !r.venues || typeof r.venues !== "object") return "unknown";
  if (!trHasAccount(r)) return "noaccount";
  if (trSetupOnly(st)) return "setup";   // 統一開通中:不是已暫停、不是死了;鈕換「繼續」,切換器不出事
  if (r.halt && r.halt.halted) return "halted";   // 含「重開沒停住、已按暫停」:舊對帳器認 HALT,已暫停 + A 是真話
  // 重開沒停住、還沒按暫停:可能仍在下單(不是 dead、不是 halted、也不借 running——不能亮綠點)。stopped 期間 alive 一律 false,不看它
  if (trRestartUnconfirmed(r)) return "unconfirmed";
  // 多帳戶:任一支在跑就是在下單——要排在 trRestartKind 前面:原本那個帳戶被擋下沒起來時,它的心跳檔還在,會被判成 Blave 重開過(程式稽核 P1-2)
  const infos0 = trRecInfos(r);
  if (infos0 && st.alive && infos0.some((i) => i.running === true)) return trAllAcctsPaused(r) ? "halted" : "running";
  // 重開過、對帳器整個停著、等人按「啟動下單」(Wei 09-22:已暫停 / 已停止是同一件事,一律「已暫停」):不是「死了」。
  // 電腦版那一種要常駐程式在跑才信(監督者的欄位是它寫的)
  const rk = trRestartKind(r);
  if (rk === "machine" || (rk === "app" && st.alive)) return "halted";
  // 多帳戶(daemon.reconcilers,每個帳戶一支):任一支在跑就是在下單——原本那個帳戶被 hold、別的帳戶照常下單時不能講成停了(稽核 desktop-ma-r2 R-P3-b)
  const infos = trRecInfos(r);
  if (infos) return st.alive && infos.some((i) => i.running === true) ? "running" : "dead";
  // 帳戶視圖、新增後還沒心跳(__starting,trAcctLens):照會下單算,只取代「對帳器沒在跑」這兩條(spec multi-account-manage §0 H3;本機 running:false 是下一個 tick 才 spawn,稽核 N-1)
  if (!st.alive || !(r.reconciler && (r.reconciler.alive || r.__starting))) return "dead";
  // 心跳檔新鮮期 300 秒:app 重開後那 5 分鐘,上一次的心跳還算「活著」但對帳器沒起來——以常駐程式監督者為準(同 main.js tradeLive)
  if (!r.__starting && r.daemon && r.daemon.reconciler && r.daemon.reconciler.running === false) return "dead";
  return "running";
}
/* 存金額後機器可能真的下單嗎(確認框標「平倉」「移出 · 平倉」的依據;同網頁 pfMayFire):在跑、重開沒停住、剛按啟動;
   已暫停只有單純 HALT(平倉停損照走)算;trExecState 的 halted 也包含重開停止(對帳器整個停著,HALT 疊在上面也一樣),那一種不算 */
function trMayFire(st, pending) {
  const s = trExecState(st), r = st && st.report, h = r && r.halt;
  return s === "running" || s === "unconfirmed" || (s === "halted" && !trRestartKind(r) && !trHaltStopsAll(h)) || trStartPending(pending);
}
/* 對帳器現在真的在跑嗎(啟動下單要不要補一個 restart 靠它)。不能單獨信心跳:心跳檔新鮮期 300 秒,app 重開後那 5 分鐘
   舊心跳還算 alive,略過 restart 的話對帳器永遠起不來(稽核 M2)。監督者有講就聽監督者的,沒講(舊狀態檔)才退回心跳。 */
/* 多帳戶(daemon.reconcilers:每個帳戶一支,只在多帳戶時有):這裡是「任一支在跑」;要「每一支都在跑」用 trRecAll */
function trRecRunning(st) {
  const r = st && st.report;
  if (!st || !st.alive || !r) return false;
  const sup = r.daemon && r.daemon.reconciler, all = trRecInfos(r);
  if (all) return all.some((i) => i.running === true);
  return sup && typeof sup.running === "boolean" ? sup.running : !!(r.reconciler && r.reconciler.alive);
}
function trRecInfos(r) {
  const m = r && r.daemon && r.daemon.reconcilers;
  if (!m || typeof m !== "object" || Array.isArray(m)) return null;
  const v = Object.keys(m).map((k) => m[k]).filter((i) => i && typeof i === "object");
  return v.length ? v : null;
}
/* 啟動下單要不要補一個 restart_reconciler:多帳戶時有任何一支沒在跑就補(機器重起時留著活的不動,稽核 desktop-ma-r2 P2-1);單帳戶同 trRecRunning */
function trRecAll(st) {
  const r = st && st.report, all = trRecInfos(r);
  if (!all || !st || !st.alive) return trRecRunning(st);
  return all.every((i) => i.running === true);
}
/* 常駐程式不在跑(稽核 S1):宿主會退避重啟、最多 5 次;exit 2/3(環境不對 / 別的行程握著鎖)與 spawn 失敗不重啟。
   回 null(在跑,或從來沒起過=引擎還沒裝)/ "lock"(等上一個下單機放鎖,宿主自動重試中)/ "retry"(剛死,宿主還在試)/ "down"(試完了還是沒起來,只剩重開 Blave)。 */
function trHostDown(st, nowMs) {
  // "lock":上一個下單機還握著 workspace 的鎖(多半還在收工),宿主在等它放(daemon.js lockRetry,最多 4 次約 27 秒)。
  // 重試那支剛起來、還沒撐過 settle 時 running 是 true,所以要排在 running 之前看;重試用完 lockRetry 回 null,落到下面 code 3 = "down"
  if (st && st.lockRetry && typeof st.lockRetry === "object") return "lock";
  if (!st || st.running || !st.lastExit) return null;
  const x = st.lastExit;
  if (x.error || x.code === 2 || x.code === 3 || st.restarts >= 5) return "down";   // 宿主重試 5 次就不再試
  return nowMs - (x.at || 0) <= TR_HOST_RETRY_MS ? "retry" : "down";
}
// 指令通道有沒有在聽:沒在聽的鈕要 disabled,不能讓人以為自己暫停了
function trChannelUp(st) {
  const r = st && st.report;
  return !!(st && st.alive && r && !(r.command_listener && r.command_listener.alive === false));
}
/* 輸入框的字 → 金額(稽核 S11)。空字串 = 0(0 = 不下單);看不懂的回 null,呼叫端不准把 null 寫進 edits。
   只收三種寫法:純數字「1500」「1500.5」「.5」、千分位逗號「1,500.50」(逗號後一定要三位)。
   「1,5」(歐式小數)不能變 15、「1.000,50」不能變 1、「1e5」「12abc」不能靜默接受;超過宿主上限的也拒收。 */
function trParseAmount(s) {
  const x = String(s == null ? "" : s).trim().replace(/^\$\s*/, "");
  if (x === "") return 0;
  if (!/^(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?$/.test(x) || !/\d/.test(x)) return null;
  const v = Math.round(parseFloat(x.replace(/,/g, "")) * 100) / 100;
  return isFinite(v) && v >= 0 && v <= TR_AMOUNT_MAX ? v : null;
}
// 表上每一列現在的金額:改過的用改的,沒改的用已存的
function trCurrentAmounts(names, stored, edits) {
  const out = {};
  names.forEach((n) => { out[n] = edits[n] != null ? edits[n] : (stored[n] || 0); });
  return out;
}
/* 要送出去的 amounts。key 在不在 = 在不在組合裡(runtime 的 _cmd_amounts):表上的每一支都送(同網頁 currentAmounts)——
   表只列已存的 ∪ picker 勾的(trNames),在表上就是在組合裡,$0 也留著 key(0 = 收斂到空手,拿掉 key 反而會讓對帳器失去路由;
   勾了還沒存的草稿也靠這一份一起寫進去)。移出組合只剩「picker 取消勾選」一條路(spec-desktop-strategy-picker §12-5)——
   以前「回測過就進表、金額 > 0 才新加入」「清單載入後不在清單上 = 移出」兩條推論都退役,兩個視角同一套。
   keep = 表上沒列、但要原樣帶著的存量(雲端讀不到的那幾支,trHidden)。 */
function trAmountsToSend(names, stored, edits, keep) {
  const cur = trCurrentAmounts(names, stored, edits), out = {};
  names.forEach((n) => { out[n] = cur[n]; });
  (Array.isArray(keep) ? keep : []).forEach((n) => { if (!(n in out) && n in stored) out[n] = stored[n]; });
  return out;
}
/* 金額留空的新列不算加入(Wei 11-02):沒存過、格子是空的。打了 0 再清空也算空(input 把 "" 解析成 0,原字記在 raw);打了 0 留著照舊是加入 0 */
function trBlankNew(n, stored, edits, raw) {
  if (n in stored) return false;
  return edits[n] == null || (!(edits[n] > 0) && !!raw && raw[n] != null && !String(raw[n]).trim());
}
function trRemoved(stored, sending) { return Object.keys(stored).filter((n) => !(n in sending)); }
/* 雲端存量裡、表上沒列出來、**而且清單也找不到**的那幾支(api 讀不到 summary / 清單暫時缺):不是已刪除(稽核 #1,真錢——
   api 讀不到清單時也可能回空陣列),金額照原樣帶著送,表下與確認框講有幾支。清單找得到、只是被取消勾選的 = 移出,不算在這裡。 */
function trHidden(names, stored, list) { const l = Array.isArray(list) ? list : []; return Object.keys(stored || {}).filter((n) => names.indexOf(n) < 0 && l.indexOf(n) < 0); }
// 要送出去的 amounts,依視角:雲端把讀不到的那幾支原樣帶著;這台電腦的清單是本機檔案系統、可信,表上沒列的就是取消勾選的
function trSendAmounts(env, names, stored, edits, list) { return trAmountsToSend(names, stored, edits, env === "cloud" ? trHidden(names, stored, list) : []); }
/* 雲端的策略清單算不算載入:這一份要真的帶了清單,而且「清單是空的、組合卻有金額」不算——那多半是 api 讀不到清單
   (見上),不是策略全被刪了。這時不給存。 */
/* 報告看得出已經有組合(對帳跑過 / 有排程),config 卻沒有 amounts 物件 = 主機那一輪讀設定檔失敗(稽核 L1),不是新機。
   這時拿 {} 當底存,會把主機上的整份組合覆蓋掉:不給存。新機(兩個訊號都沒有)照樣可以第一次存 */
function trCfgUnread(r) {
  if (!r) return false;
  if (r.config === null) return true;   // 報告明寫讀不到設定檔(runtime 讀失敗時回 null,跟「沒有設定檔」的 {} 分開)
  const c = r.config, has = !!(c && c.amounts && typeof c.amounts === "object" && !Array.isArray(c.amounts));
  return !has && (r.last_reconcile != null || (Array.isArray(r.scheduled) && r.scheduled.length > 0));
}
// 主機設定檔裡本來就不合法的值(非數字 / 負數 / 超過上限):原樣帶出去一定被擋,要講明是哪幾支,不是每次存都「沒送到」
function trBadStored(m) { return Object.keys(m || {}).filter((k) => { const v = m[k]; return typeof v !== "number" || !isFinite(v) || v < 0 || v > TR_AMOUNT_MAX; }); }
function trCloudListOk(ok, list, stored) { return !!ok && !(Array.isArray(list) && list.length === 0 && Object.keys(stored || {}).length > 0); }
// request_id 綁內容(S4 §4):同一份內容重送沿用同一顆;內容一變就是新的意圖。key 與順序無關
function trAmountsKey(m) { return JSON.stringify(Object.keys(m || {}).sort().map((k) => [k, Math.round((Number(m[k]) || 0) * 100)])); }
// 多帳戶存金額(allocations)的沿用鍵:哪個帳戶＋整份 allocations(別的帳戶那一欄變了也是新內容;api 對重複 id 回 duplicate、不排)
function trAllocKey(acct, al) { return JSON.stringify([String(acct), Object.keys(al || {}).sort().map((n) => [n, JSON.parse(trAmountsKey(al[n]))])]); }
// 收斂 / 逾時 / 停機時換掉的 request_id:只限啟動 / 暫停那一組。金額、更新、重啟對帳器各有各的生命週期,不跟著過場走(稽核 #2)
const TR_RUN_CMDS = ["halt", "close_all", "resume", "resume_wait"];
// 帶帳戶 = 只清那個帳戶的;不帶 = 整台那幾顆。互不清對方的:別的帳戶結果不明的 close_all 重按要沿用同一顆,清掉會平兩次
function trClearRunIds(ids, acct) { TR_RUN_CMDS.forEach((c) => { delete ids[acct ? c + "|" + acct : c]; }); }
/* 暫停側的 id 收得更早(稽核 ma-ui-026 七-1):看到真的停了、或送了啟動,那一次暫停就結束了。留著的話下一次暫停會沿用同一顆,
   api 只回 duplicate、不排,畫面卻當成停了、接著開始交易。帳戶的啟動連整台的也清(整台平倉管得到它);整台的啟動每個帳戶都清 */
function trDropStopIds(ids, acct, started) {
  Object.keys(ids || {}).forEach((k) => { const [c, id] = k.split("|"); if ((c === "halt" || c === "close_all") && (started ? !acct || !id || id === acct : (id || null) === (acct || null))) delete ids[k]; });
}
/* 在途的指令每個範圍一格(= 網頁 pfPendBy):整台在 S.pending,帳戶在 S.pendBy[id]。別的帳戶在途不鎖這個帳戶 */
function trSlot(S, acct) { return (acct ? S.pendBy && S.pendBy[acct] : S.pending) || null; }
function trSlotSet(S, acct, p) {
  if (!acct) { S.pending = p; return; }
  const m = S.pendBy || (S.pendBy = {}); if (p) m[acct] = p; else delete m[acct];
}
// 這份回報(整台,或 trAcctLens 給的那個帳戶)在等的那一則;沒有回 null
function trPendHere(r) { return TR.pending || (r && r.__acct ? trSlot(TR, r.__acct) : null); }
function trPendAny(S) { return !!S.pending || Object.keys(S.pendBy || {}).length > 0; }
/* 暫停意圖的序號:每送一則暫停、平倉就加一。存金額＋啟動在送 resume 前比一次,中間按過暫停就不送(那則 resume 會把暫停清掉) */
function trStopMark(S, cmd, args) { if (cmd === "halt" || cmd === "close_all" || cmd === "close_then_unbind") { const m = S.stops || (S.stops = {}), k = (args && args.account) || ""; m[k] = (m[k] || 0) + 1; } }
function trStartSeq(S, acct) { const m = S.starts || {}; return (m[""] || 0) + (acct ? m[acct] || 0 : 0); }
function trStopSeq(S, acct) { const m = S.stops || {}; return (m[""] || 0) + (acct ? m[acct] || 0 : 0); }
/* trSend 的單飛與 request_id 鍵(程式稽核 r2 N2):帶帳戶的指令分帳戶——帳戶 A 的暫停在途時按整機暫停要真的送出,A 結果不明後暫停 B 不能沿用 A 的 id
   (api 對重複 id 只回 duplicate、不排,B 沒停畫面卻說成功)。不帶帳戶的照舊只用指令名(存金額另有 reqFor 管內容) */
const TR_ACCT_SCOPED_CMDS = ["halt", "close_all", "resume", "resume_wait", "book_account_confirm", "credentials_remove", "close_then_unbind", "account_rename", "restart_reconciler"];
function trSendKey(cmd, args) {
  const a = args && typeof args === "object" ? args : {}, id = typeof a.account === "string" ? a.account : Array.isArray(a.accounts) ? a.accounts.slice().sort().join(",") : "";
  return id && TR_ACCT_SCOPED_CMDS.indexOf(cmd) >= 0 ? cmd + "|" + id : cmd;
}
/* 雲端存完金額(ack ok = 已寫進主機的設定檔)之後,報告的 config.amounts 對上了沒(spec-desktop-cloud-s4 §3.2)。
   sent = 送出的整份;report = 報告裡的 config.amounts;ageMs = 從 ack 到現在多久。
   回 "same"(對上了:收斂)| "timeout"(30 秒(同網頁 PF_SAVE_PIN_MS)到了還不符:改顯示報告值、提示「主機還沒套用」)| "wait"。
   **不拿報告時間放行**(同網頁 2149bbe8):主機會在指令套用前先送一份快照——reported_at 跟按儲存同一秒、甚至在 ack 之後才到,
   金額卻還是舊的;以前「比 ack 當下那份新就算數」會在主機套用前放行,格子跳回舊值。
   兩邊都取到小數兩位(runtime _cmd_amounts 只做 round(f, 2))後要完全相等;key 集合不同也算不同(amounts 是整份覆蓋,少一個 key = 移出組合)。 */
function trSentSettled(sent, report, ageMs, before, ctOk) {
  const r2 = (v) => Math.round((Number(v) || 0) * 100);
  const eq = (a, b) => { const x = a && typeof a === "object" ? a : {}, y = b && typeof b === "object" ? b : {}, kx = Object.keys(x), ky = Object.keys(y);
    return kx.length === ky.length && kx.every((k) => k in y && r2(x[k]) === r2(y[k])); };
  // 金額對上、但送出的合約回報還沒換過來(只換合約、口數不變):還沒套用,繼續等(同網頁 987321f9)
  if (eq(sent, report)) return ctOk === false ? (typeof ageMs === "number" && ageMs >= 30000 ? "timeout" : "wait") : "same";
  /* 存之前的值(before,存檔那一刻手上那份):回報還是它 = 主機還沒套用,繼續等(30 秒到了 timeout);
     跟兩者都不同 = 有人從別處(網頁／聊天)改了 → 立刻放開、照主機上的值畫,不講「主機還沒套用」。before 不知道(null)= 只能等 */
  // before 可以是一串:存之前的值 + 分兩步存(換合約又改口數)時第一步送出的中間值——回報等於其中任何一個都還是「主機還沒套用完」
  const waits = (Array.isArray(before) ? before : [before]).filter((x) => x && typeof x === "object");
  if (waits.length && report && typeof report === "object" && !waits.some((w) => eq(w, report))) return "changed";
  return typeof ageMs === "number" && ageMs >= 30000 ? "timeout" : "wait";
}
/* 台指期口數列(同 runtime command_listener._TXF_ASSET_SPECS、網頁 TXF_SPECS):機器把這一格當**目標口數**下單,不是錢。
   跟網頁一樣看策略的標的、不看綁哪家:runtime 第一次撥款時只看 SYMBOL 就寫 futures_contracts */
/* 口數換出來的參考金額的幣別:點值 × 加權指數本來就是台幣,固定標 TWD、不跟帳戶幣——讀帳失敗時帳戶幣會退成 USDT,
   台幣數字標成 USDT 等於把曝險放大約 30 倍(設計稽核第二輪 R2-S2)。群益主機只接這一家,表上不會混別的幣別 */
const TR_TXF_CCY = "TWD";
const TR_TXF_SPECS = { TMF: { cv: 10, prod: "tr.txfProd.tmf" }, MXF: { cv: 50, prod: "tr.txfProd.mxf" }, TXF: { cv: 200, prod: "tr.txfProd.txf" } };
// 淨值倍數:千分位、兩位小數(4,494.68×;同網頁)
function trMultFmt(x) { return x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
/* 金額表「訊號」欄(units spec §3.3、§8.2,同網頁 pfSignalText):×1.00 / ×−1.00(U+2212);拿不到、沒部位都是 ×0。
   tc = trTypeC(state):投資組合的訊號是持有權重合計——只做空帶負號,多空混合寫 Σ|w'| 不帶號 */
function trSignalText(pos, tc) {
  const v = tc ? (tc.long && tc.short ? tc.long + tc.short : tc.long - tc.short) : pos;
  if (typeof v !== "number" || !isFinite(v) || v === 0) return "×0";
  return "×" + (v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(2);
}
/* 部位表「N 支策略」拆解(§2.2):跟 trClientTargets 同一套算法,但逐支留著,不只留加總。只算金額 > 0 的策略。
   回 { 標的 key: [{ name, amount, x, v, w }] }(x = 訊號或權重、v = 貢獻、w = 是不是投資組合的權重) */
function trContribs(amounts, states, contracts) {
  const out = {}, add = (k, row) => { (out[k] = out[k] || []).push(row); };
  Object.keys(amounts || {}).forEach((n) => {
    const a = Number(amounts[n]) || 0, s = (states || {})[n], paperTw = trPaperOf(n), off = trRouteBlank(n);
    if (!(a > 0) || !s) return;
    if (s.weights && typeof s.weights === "object") {
      Object.keys(s.weights).forEach((sym) => {
        let w = Number(s.weights[sym]); if (!isFinite(w)) w = 0;
        const spot = s.market === "spot" || trTwCash(sym, paperTw);
        if (spot && w < 0) w = 0;
        if (!w) return;   // 權重 0 的候選不是持有(units spec §8.3):上表「N 檔」與下表列數同一個篩選
        add(trCanonSym(sym) + (spot ? "@spot" : ""), { name: n, amount: a, x: w, v: off ? 0 : a * w, w: true });
      });
      return;
    }
    if (!s.symbol) return;
    const sym = trCanonSym(trEffSym(n, s.symbol, contracts)), cash = trTwCash(sym, paperTw);
    let pos = typeof s.position === "number" ? s.position : 0;
    if (cash && pos < 0) pos = 0;
    add(sym + (s.market === "spot" || cash ? "@spot" : ""), { name: n, amount: a, x: pos, v: off ? 0 : a * pos, w: false, notYet: s.notYet === true });
  });
  return out;
}
// 拆解框最後一句用哪一種(§2.3):同方向 = sum;有多有空、相加為 0 = sumOffZero;部分抵銷 = sumOff。l / s = 多、空各自加總(s 取絕對值)
function trNetSum(rows) {
  let l = 0, s = 0; rows.forEach((r) => { if (r.v > 0) l += r.v; else if (r.v < 0) s -= r.v; });
  const t = l - s, kind = !(l > 0 && s > 0) ? "sum" : Math.abs(t) < 1e-9 ? "sumOffZero" : "sumOff";
  return { kind, t, l, s, m: Math.min(l, s) };
}
function trTxfSpec(sym) { const k = typeof sym === "string" ? sym.trim().toUpperCase() : ""; return Object.prototype.hasOwnProperty.call(TR_TXF_SPECS, k) ? TR_TXF_SPECS[k] : null; }
/* 生效合約(契約 txf-contract-switch §2):主機回報 config.contracts[name] 是台指期家族代號、策略的 SYMBOL(去掉 R1)也是台指期家族才換,
   其餘照 SYMBOL。訊號仍跑 TXF K 線,換的是下哪個合約——每點價值、商品名、對帳快照的 key(target／gates)都跟著它 */
function trEffSym(n, sym, contracts) {
  const c = contracts && typeof contracts === "object" && Object.prototype.hasOwnProperty.call(contracts, n) ? contracts[n] : null;
  return typeof c === "string" && Object.prototype.hasOwnProperty.call(TR_TXF_SPECS, c) && trTxfSpec(String(sym || "").replace(/R1$/i, "")) ? c : sym;
}
/* 台指期報價(主行程 txfQuote,5 分鐘快取):沒問到 = null。trTxfWant 在背景補問,回來的值靠金額表簽章含報價、下一輪輪詢重畫 */
const TR_TXF = { price: null, at: 0, busy: false }, TR_TXF_MS = 300000, TR_TXF_RETRY_MS = 60000;
// 台股代號 → 名字的表(trTwNamesWant 填;v = 拿到第幾次,進重畫簽章)
const TR_TWN = { names: null, busy: false, at: 0, v: 0, wanted: false }, TR_TWN_RETRY_MS = 60000;
function trTxfPrice() { return TR_TXF.price; }
// 口數 → 參考金額(TWD;同網頁 txfRefMoney):0 口 = 0;沒有報價 = null,呼叫端畫「—」,不拿口數硬乘出一個像金額的數
function trTxfRefMoney(spec, lots, price) { if (!(lots > 0)) return 0; return typeof price === "number" && price > 0 ? lots * spec.cv * price : null; }
/* 下單紀錄這一筆是不是口數單(同網頁下單紀錄 / reconciler is_lot_based):asset_spec 是 futures_contracts、交易所是台灣期貨券商(trTwFutVenue),
   或標的本身是台指期(TXF／MXF／TMF:舊的平倉列沒有 asset_spec,看標的不看綁哪家)——這時 signed_diff 是口數,不是錢 */
function trOrderLots(o) {
  return !!o && ((!!o.asset_spec && o.asset_spec.type === "futures_contracts") || trTwFutVenue(o.exchange)
    || !!trTxfSpec(trCapitalCanon(o.symbol)));
}
/* 下單紀錄與總覽事件列的下單:只列目前連著的交易所那些——這台電腦綁了統一之後,之前模擬交易的單不混進同一張表。
   沒寫交易所的舊列照列;沒綁任何交易所時沒有「目前」可言,全列。全部帳戶:照單上的帳戶,清單上每個帳戶的都列(trVenueIds 不含加開帳戶) */
function trOrdersShown(r) {
  const orders = (Array.isArray(r && r.orders) ? r.orders : []).filter((o) => o && typeof o === "object"), ids = trVenueIds(r || {});
  if (trAllAccts(r)) { const on = trAcctList(r).map((a) => a.id); return orders.filter((o) => !(o.account || o.exchange) || on.includes(String(o.account || o.exchange))); }
  return ids.length ? orders.filter((o) => !o.exchange || ids.includes(String(o.exchange))) : orders;
}
// 群益解析後的代碼(MTX2608 / TX2608 / TM2608)→ 台指期代號,查點值用(同網頁 capitalCanon;MTX 要排在 TX 前面)
const TR_CAPITAL_PREFIX = [["MTX", "MXF"], ["TX", "TXF"], ["TM", "TMF"]];
function trCapitalCanon(sym) { const s = trCanonSym(String(sym || "").replace(/@spot$/i, "")), p = TR_CAPITAL_PREFIX.find((x) => s.indexOf(x[0]) === 0); return p ? p[1] : s; }
// 口數單的點值:單上的 asset_spec.contract_value 優先,舊列沒有就照代號查;查不到 = null(不掛名目市值)
function trOrderCv(o) { const v = o && o.asset_spec && o.asset_spec.contract_value; if (typeof v === "number" && v > 0) return v; const sp = trTxfSpec(trCapitalCanon(o && o.symbol)); return sp ? sp.cv : null; }
/* 口數輸入:只收整數(可帶千分位),空字串 = 0;小數、負數、看不懂的回 null。小數不再截成整數(spec-0.1.13 #2):
   「2.9」默默變 2 是在改曝險,請用戶自己決定幾口 */
const TR_LOTS_RE = /^(\d{1,3}(,\d{3})+|\d+)$/;
function trParseLots(s) {
  const x = String(s == null ? "" : s).trim();
  if (x === "") return 0;
  if (!TR_LOTS_RE.test(x)) return null;
  const v = Number(x.replace(/,/g, ""));
  return v <= TR_AMOUNT_MAX ? v : null;
}
// 口數看不懂的原因(同 trAmountError):null / "bad"(不是整數)/ "big"(超過 TR_AMOUNT_MAX)
function trLotsError(s) {
  if (trParseLots(s) != null) return null;
  return TR_LOTS_RE.test(String(s == null ? "" : s).trim()) ? "big" : "bad";
}
/* 留空的口數格(7-2):空字串存成 0、這支不會下單,確認框點名提醒(不擋)。raw = 表上留著的原字(settle 把留空記成 "");
   skip = 不用再講的那幾支(原本 > 0 改成 0 的已有「改成 0」那句) */
function trBlankLots(names, raw, isLot, skip) {
  const s = skip || [];
  return (names || []).filter((n) => isLot(n) && !!raw && raw[n] === "" && s.indexOf(n) < 0);
}
/* en 的單複數(spec-0.1.13 #4):畫面上那個數字的絕對值是 1 用單數,其餘(含 0、0.5)用複數——呼叫端傳的是取整後要顯示的數。
   zh 兩個 key 同一個字。兩個 key 都寫成字面值傳進來(字串漂移閘門只認字面值) */
function trLotsKey(n, many, one) { return typeof n === "number" && Math.abs(n) === 1 ? one : many; }
/* ── 依計價分區(designer 0124-review units spec §9;同網頁 pfRowUnit / pfSuffixUnit / pfRoundLots)──
   金額表、部位表、確認框一區一種計價,單位只寫在區標題;整表只有一區時不畫區標題、單位回欄頭。
   分區只看列自己的計價,帳戶幣不參與——它只決定哪幾區排前面 */
const TR_ZONE_LOTS = "lots", TR_ZONE_UNKNOWN = "?";
// 白名單精確尾碼,長的先比(FDUSD 不會被讀成 USD);單寫 USD 不推(BTCUSD 可能是幣本位,以 BTC 計)
const TR_QUOTE_SUFFIX = ["FDUSD", "BUSD", "TUSD", "USDT", "USDC"];
const TR_TWSTOCK_RE = /^\d{4,6}[A-Z]?(?:\.TWO?)?$/;
function trSuffixZone(sym) {
  const s = trCanonSym(String(sym || "").trim().replace(/@spot$/i, ""));
  if (TR_TWSTOCK_RE.test(s)) return TR_TXF_CCY;
  const q = TR_QUOTE_SUFFIX.find((x) => s.length > x.length && s.slice(-x.length) === x);
  return q || null;
}
/* 投資組合(Type C)的持有權重(§8.2):現貨負權重先壓 0、壞值當 0,「持有」= w' ≠ 0。n 只數持有的。
   n = 策略名:路由到模擬交易的台股(trPaperOf)不管 MARKET 一律現股,負權重同樣壓 0(同 trClientTargets、lib/portfolio.aggregate_portfolio、網頁 pfHeldWeight)。
   keys = 全部成分(推計價、列成分用):回報的 weights 丟掉 0 權重,runtime 另帶 st.universe(含 0);舊 runtime 沒這欄,
   空手時 keys 就是空的(照舊)。不是投資組合回 null */
function trTypeC(st, n) {
  const w = st && st.weights && typeof st.weights === "object" && !Array.isArray(st.weights) ? st.weights : null;
  if (!w) return null;
  const out = { n: 0, long: 0, short: 0, keys: Object.keys(w), held: [] }, paperTw = n != null && trPaperOf(n);
  (Array.isArray(st.universe) ? st.universe : []).forEach((k) => { if (typeof k === "string" && k && out.keys.indexOf(k) < 0) out.keys.push(k); });
  // clamped:空頭被壓成 0 的原因(部位格副行用)。現貨規則對每家都成立,兩個原因同時在時寫現貨
  out.keys.forEach((k) => { let x = Number(w[k]); if (x < 0 && st.market === "spot") out.clamped = "spot"; else if (x < 0 && out.clamped !== "spot" && paperTw && trTwCash(k, true)) out.clamped = "paper";
    if (!isFinite(x) || (x < 0 && (st.market === "spot" || (paperTw && trTwCash(k, true))))) x = 0;
    if (!x) return; out.n++; out.held.push(k); if (x > 0) out.long += x; else out.short -= x; });
  return out;
}
/* 金額表 Type C 列的標的格(Wei 10-16):3 檔以內直接列,超過寫「前 3 檔 等 N 檔」。
   數什麼(實機 10-18:同一支依序寫過 283／30／112 檔):有持股 = 持有的檔數(hover「持有：」列持有的);空手或還沒跑過 = 策略檔的 UNIVERSE
   (universe = 清單 trUniverse 解出來的全長),讀不到 UNIVERSE 才退回回報的成分(state 的 weights ∪ universe,那是策略那一輪輸出的候選,會隨每輪變)。
   台股寫名字(nameOf = trTwName,查不到退回代號),其餘去掉計價尾碼(同部位表 short)。hover 台股寫「名字（代號）」。
   keys 空(舊 runtime 的空手列)照舊寫「0 檔」。tf = t;nameOf 由呼叫端傳,這段純邏輯不碰名字表 */
function trShortSym(sym) { const s = String(sym || "").replace(/@spot$/i, ""); return s.replace(/(USDT|USDC|BUSD|FDUSD|USD)$/i, "") || s; }
function trTypeCLabel(tc, tf, nameOf, universe) {
  const held = tc.n > 0 && Array.isArray(tc.held) && tc.held.length ? tc.held : null;
  const keys = held || (Array.isArray(universe) && universe.length ? universe : tc.keys);
  if (!keys.length) return { text: tf("tr.nSyms", { n: tc.n }), tip: "" };
  const sep = tf("ak.sep"), codes = keys.map(trShortSym), names = keys.map((k) => (typeof nameOf === "function" && nameOf(k)) || "");
  const shown = codes.map((c, i) => names[i] || c), list = codes.map((c, i) => (names[i] ? tf("tr.twNameCode", { name: names[i], code: c }) : c)).join(sep);
  const text = shown.length <= 3 ? shown.join(sep) : tf("tr.typecSymsMore", { list: shown.slice(0, 3).join(sep), n: shown.length, k: shown.length - 3 });
  // 模擬盤把台股空頭壓成 0 的空手:原因寫在部位格,這裡不再說「目前空手」(設計稽核 M1)
  return { text, tip: held ? tf("tr.typecHeld", { list }) : tc.n || tc.clamped ? tf("tr.typecMembers", { list }) : tf("tr.typecMembersFlat", { list }) };
}
// 台指期目標口數取整 = 機器對帳器的規則 sign(x)·floor(|x|+0.5)(−0.5 → −1;Math.round(−0.5) 是 −0,會差一口)
function trRoundLots(x) { return (x < 0 ? -1 : 1) * Math.floor(Math.abs(x) + 0.5 + 1e-9); }   // 1e-9 = 機器 lib/portfolio 與網頁 pfRoundLots 同一個:浮點加總的 2.4999… 歸到 3
/* 金額表一列的區(§9.2)。sym = 單一標的(states 的 symbol,沒有就清單的);tc = trTypeC(state);portfolio = 清單說它是投資組合;
   qmap = 回報頂層 quote_ccy({策略: 幣別 | null},舊 runtime 沒這欄)。順序:台指期 → quote_ccy(有值就照用;null = runtime 判不出市場,
   往下推)→ 台股代號 TWD／白名單尾碼 → 投資組合成分全同一種已知幣別 → 未定 */
function trRowZone(n, sym, tc, portfolio, qmap) {
  const isC = !!tc || portfolio === true;
  if (!isC && trTxfSpec(sym)) return TR_ZONE_LOTS;
  if (qmap && typeof qmap === "object" && Object.prototype.hasOwnProperty.call(qmap, n)) {
    const q = qmap[n];
    if (typeof q === "string" && q.trim()) return q.trim().toUpperCase();
  }
  if (!isC) return trSuffixZone(sym) || TR_ZONE_UNKNOWN;
  // 還沒算出權重的投資組合退回清單的標的(可能是「2330,2454」一串),逐檔推
  const syms = tc && tc.keys.length ? tc.keys : String(sym || "").split(/[\s,;|/]+/).filter(Boolean);
  const zs = new Set(syms.map((x) => (trTxfSpec(trCanonSym(x)) ? null : trSuffixZone(x))));
  return zs.size === 1 && !zs.has(null) ? [...zs][0] : TR_ZONE_UNKNOWN;
}
/* 部位表一個標的的區:台指期 → 口數區;台股代號 → TWD;其餘看貢獻這一檔的策略的 quote_ccy(全部同一個才算),再退尾碼,
   最後退策略市場:貢獻策略全是 us_stock → USD(quote_ccy 是 null 的舊 runtime、或 runtime 判不出的,AMZN 沒有尾碼可推)。
   quotes = 貢獻策略各自的 quote_ccy 值(沒有就空陣列);markets = 各自的 trSrcMarket */
function trSymZone(sym, quotes, markets) {
  const s = trCanonSym(String(sym || "").replace(/@spot$/i, ""));
  if (trTxfSpec(s)) return TR_ZONE_LOTS;
  if (TR_TWSTOCK_RE.test(s)) return TR_TXF_CCY;
  const q = new Set((quotes || []).filter((x) => typeof x === "string" && x.trim()).map((x) => x.trim().toUpperCase()));
  if (q.size === 1) return [...q][0];
  const z = trSuffixZone(s);
  if (z) return z;
  return Array.isArray(markets) && markets.length && markets.every((m) => m === "us_stock") ? "USD" : TR_ZONE_UNKNOWN;
}
// 策略的市場:雲端讀清單的 srcMarket,本機讀回報 r 的 strategy_kinds(同 trZoneOf)
function trSrcMarket(r, n) {
  const list = typeof TR !== "undefined" && TR && Array.isArray(TR.list) ? TR.list : [], x = list.find((y) => y.name === n) || {};
  const k = r && r.strategy_kinds && typeof r.strategy_kinds === "object" ? r.strategy_kinds[n] : null;
  return x.srcMarket || (k && k.market) || null;
}
/* 美股純代號(AMZN):沒有交易所尾碼、不是台指期／台股,貢獻的策略全是 us_stock。不分交易所(模擬交易也是)都不會自動下單——
   lib/data._us_live_gate 擋掉實盤 tick、存檔時是 US_SYMBOL。sym 沒有(草稿還沒有標的)只看市場。標籤、帳上／差額、會送單共用這一條 */
function trUsNoAuto(r, sym, names) {
  if (!Array.isArray(names) || !names.length || !names.every((n) => trSrcMarket(r, n) === "us_stock")) return false;
  if (sym == null || sym === "") return true;
  const s = trCanonSym(String(sym).replace(/@spot$/i, ""));
  return !trTxfSpec(s) && !TR_TWSTOCK_RE.test(s) && !trSuffixZone(s);
}
/* 外匯策略(市場 forex)只能回測:lib/data.fetch_forex_price 擋掉每個實盤 tick,存檔時 runtime 一定拒(FX_NO_LIVE,不看金額、交易所,模擬交易也拒)。
   外匯當別的市場的濾網(mixed)外殼分不出,存檔照拒、出那句 */
function trFxOnly(r, n) { return trSrcMarket(r, n) === "forex"; }
/* 存檔時 runtime 一定拒(US_SYMBOL,_us_signal_refusal 不看金額、0 也拒)的美股訊號策略與外匯策略:投資組合、標的不是股票永續的單一標的。
   配置表上這種列鎖金額格;還沒存過的不送(同留空的新列),整次存檔不會因為它被拒、其他列照存 */
function trUsSaveRefused(r, n) {
  if (trFxOnly(r, n)) return true;
  if (trSrcMarket(r, n) !== "us_stock") return false;
  const list = typeof TR !== "undefined" && TR && Array.isArray(TR.list) ? TR.list : [], x = list.find((y) => y.name === n) || {};
  const k = r && r.strategy_kinds && typeof r.strategy_kinds === "object" ? r.strategy_kinds[n] : null, st = r && r.states && typeof r.states === "object" ? r.states[n] : null;
  // Type B 不在這裡判:runtime 看的是有沒有 INTERVAL,不是檔頭的 # Type,外殼判不準(誤鎖會擋掉能下單的列);真的 Type B 存檔時照拒、出白話句
  if (x.portfolio === true || (k && k.type === "C")) return true;
  return trUsNoAuto(r, (st && st.symbol) || x.symbol || null, [n]);
}
/* 股票永續(美股訊號下在加密所的 NVDAUSDT 之類):貢獻的策略全是 us_stock、標的是交易對。lib/data._us_live_gate 只放 SYMBOL 是 Binance 股票永續的
   us_stock 策略上線,所以這兩個條件就夠;加密市場的策略直接下股票永續(fetch_kline NVDAUSDT)外殼分不出,照「顆」 */
function trUsPerp(r, sym, names) {
  if (!Array.isArray(names) || !names.length || !names.every((n) => trSrcMarket(r, n) === "us_stock")) return false;
  return !!trSuffixZone(sym);
}
/* 帳戶幣那一區(§9.3 排序用):台灣期貨券商 → 口數區;加密所 → 帳戶幣那一區。
   OKX 回的帳戶幣是 USD(totalEq 以美元計)而交易對是 USDT:平台匯率表 USDT 與 USD 同為 1,USD 帳戶當 USDT 區。
   沒綁、帳戶幣未知 = null;加密帳戶的幣是 TWD(讀帳退路錯了)也 null——TWD 區是台股,不在這個帳戶上 */
function trMultZone(venueId, acct, keys) {
  if (!venueId) return null;
  if (trTwFutVenue(venueId)) return acct === TR_TXF_CCY ? TR_ZONE_LOTS : null;
  if (!acct || acct === TR_TXF_CCY) return null;
  return acct === "USD" && keys.indexOf("USDT") >= 0 ? "USDT" : acct;
}
/* 區的順序(§9.3):固定 USDT → USDC → 其他(字母序)→ TWD → 台指期(口)→ 幣別未定;綁定的交易所交易的區移到最前面,
   帳戶幣那一區第一。台灣期貨券商只交易口數區;加密所交易台幣以外的已知區 */
function trZoneOrder(keys, venueId, acctZone) {
  const tw = trTwFutVenue(venueId);
  const bound = (k) => !!venueId && (tw ? k === TR_ZONE_LOTS : k !== TR_TXF_CCY && k !== TR_ZONE_LOTS && k !== TR_ZONE_UNKNOWN && k !== "USD");
  const rank = (k) => (k === "USDT" ? 0 : k === "USDC" ? 1 : k === TR_TXF_CCY ? 3 : k === TR_ZONE_LOTS ? 4 : k === TR_ZONE_UNKNOWN ? 5 : 2);
  const head = (k) => (!bound(k) ? 2 : k === acctZone ? 0 : 1);
  return [...new Set(keys)].sort((a, b) => head(a) - head(b) || rank(a) - rank(b) || (a < b ? -1 : a > b ? 1 : 0));
}
/* 綁定的交易所交不交易這個標的(§9.1、§9.6;同網頁 pfRowCovered):只認「確定不交易」的兩種——台灣期貨券商(kind "tw")的非台指期、
   加密所與模擬交易(kind "crypto")的台指期與台股。認不得的交易所(kind null)一律當有交易:不能藏掉它的差額與拒單 */
function trTradesSym(kind, sym) {
  const s = trCanonSym(String(sym || "").replace(/@spot$/i, ""));
  // 模擬交易(lib/order_paper):台指期以口數成交、保證金對淨值檢查;台股要機器的 lib 會換匯(回報 can_paper_twstock),否則外殼鎖住(同 trPaperTw)
  return kind === "tw" ? !!trTxfSpec(s) : !((kind === "crypto" || kind === "paper") && TR_TWD_RE.test(s) && !(kind === "paper" && (trTxfSpec(s) || trPaperTwOk())));
}
// 1 USD 換多少該幣(api get_fx_rates;USD 本身 1);拿不到 = null
function trFxRate(fx, ccy) {
  if (ccy === "USD") return 1;
  const r = fx && typeof fx === "object" && Object.prototype.hasOwnProperty.call(fx, ccy) ? fx[ccy] : null;
  return typeof r === "number" && isFinite(r) && r > 0 ? r : null;
}
/* 每區小計與表底合計(§9.4;金額的幣別 spec §4.2,同網頁 pfTotal)。amounts {策略: 金額或口數};zoneOf(name) → 區;
   money(name, v) → 錢(口數列換名目 TWD,沒報價 = null);sort(區清單) → 區的順序(trZoneOrder;沒給照出現的順序)。回:
   - zones {區: { rows, sum, money }}:sum = 原單位加總(錢區的小計,含 0 元的列),money = 換成錢(口數區是名目 TWD;換不了 null)
   - total { segs: [{ ccy, v, approx }], missing }:要下單的錢一種幣一段、不讀匯率。台股與口數區併成一段 TWD(含口數就 ≈);
     只加 > 0 的列,加起來 0 的區不成段;幣別未定不成段(表上只有它時是一段沒有幣別的數);任一列缺台指期報價 missing = 整個合計算不出來 */
function trZoneTotals(amounts, zoneOf, money, sort) {
  const zones = {}, seen = [], am = amounts || {};
  Object.keys(am).forEach((n) => {
    const a = Number(am[n]) || 0, z = zoneOf(n);
    if (!Object.prototype.hasOwnProperty.call(zones, z)) { zones[z] = { rows: 0, sum: 0, money: 0 }; seen.push(z); }
    const Z = zones[z], m = money ? money(n, a) : a;
    Z.rows++; Z.sum += a; Z.money = Z.money == null || m == null ? null : Z.money + m;
  });
  const order = sort ? sort(seen) : seen, bare = order.length === 1 && order[0] === TR_ZONE_UNKNOWN, total = { segs: [], missing: false };
  order.forEach((z) => {
    if (z === TR_ZONE_UNKNOWN && !bare) return;
    let v = 0;
    Object.keys(am).forEach((n) => {
      const a = Number(am[n]) || 0; if (!(a > 0) || zoneOf(n) !== z) return;
      const m = money ? money(n, a) : a;
      if (m == null) total.missing = true; else v += m;
    });
    if (!(v > 0)) return;
    const ccy = z === TR_ZONE_LOTS ? TR_TXF_CCY : z === TR_ZONE_UNKNOWN ? null : z, lots = z === TR_ZONE_LOTS, sg = ccy === null ? null : total.segs.find((x) => x.ccy === ccy);
    if (sg) { sg.v += v; sg.approx = sg.approx || lots; } else total.segs.push({ ccy, v, approx: lots });
  });
  return { zones, order, total };
}
/* 淨值倍數(表底合計後面那一個):綁定的交易所會下單的列全部換成帳戶幣加總 ÷ 淨值。
   台灣期貨券商 = 口數列的名目 TWD ÷ TWD 淨值(缺報價 = null)。其他(加密所、模擬、認不得的交易所)= 台股與口數列以外的每一列,
   含幣別未定的(多算比漏算安全);換帳戶幣用平台匯率,缺任一邊匯率或幣別未定就當 1:1——穩定幣之間這就是實際值,丟掉那一列才會把倍數講小。
   模擬交易會下台股時(paperTw = 機器回報 can_paper_twstock)台股列也算:台幣換帳戶幣,缺匯率 = null。
   沒綁、帳戶幣未知、加密帳戶讀成 TWD、沒有淨值、一列都沒算進去 = null(不寫 0.00×)。
   out(選填):分子要換匯而匯率缺時設 out.fxMiss = true(模擬帳戶的台股列、有報價的口數列;部位表底寫「淨值 —」,spec display-ccy §4.5) */
function trEquityMult(amounts, zoneOf, money, venueId, acct, equity, fx, paperTw, out) {
  if (!venueId || !acct || !(typeof equity === "number" && isFinite(equity) && equity > 0)) return null;
  const tw = trTwBroker(venueId);
  if (tw !== (acct === TR_TXF_CCY)) return null;
  const rA = trFxRate(fx, acct);
  let v = 0, any = false;
  for (const n of Object.keys(amounts || {})) {
    const a = Number(amounts[n]) || 0, z = zoneOf(n);
    if (tw) {
      if (z !== TR_ZONE_LOTS) continue;
      const m = money ? money(n, a) : a;
      if (m == null) return null;
      v += m; any = true;
    } else {
      if (z === TR_TXF_CCY && venueId === "paper" && paperTw) { if (!a) continue; const rT = trFxRate(fx, TR_TXF_CCY); if (!rA || !rT) { if (out) out.fxMiss = true; return null; } v += (a * rA) / rT; any = true; continue; }
      // 模擬交易以口數成交台指期、保證金對淨值檢查:口數列的名目(TWD)也算進倍數(Windows e2e 10-14);缺報價或匯率 = 不知道
      if (z === TR_ZONE_LOTS && venueId === "paper") { const m = money ? money(n, a) : null; if (!a) continue; const rT = trFxRate(fx, TR_TXF_CCY); if (m == null || !rA || !rT) { if (out && m != null) out.fxMiss = true; return null; } v += (m * rA) / rT; any = true; continue; }
      if (z === TR_ZONE_LOTS || z === TR_TXF_CCY) continue;
      const rZ = z === TR_ZONE_UNKNOWN ? null : trFxRate(fx, z);
      v += rA && rZ ? (a * rA) / rZ : a; any = true;
    }
  }
  return any ? v / equity : null;
}
/* 模擬帳戶台股的可用額度(spec paper-tw-cash-short §2;同網頁 pfPaperCap,測資 tests/fixtures/paper_cash_cap.json 兩邊共用)。
   rows = 路由到模擬的列 [{ name, v, tw, spot }]:tw = 台股(台幣金額),spot = 加密現貨的幣別(吃現金;合約、台指期不鎖現金,不算)。
   cap = (現金 + 現貨持股市值 − 加密現貨列金額) 換台幣、千位捨去、最少 0。只用現金的話買滿就趨近 0,會誤報超過。
   不判斷回 null:讀數沒回來／失敗、沒有現金列、任一持股沒市值、缺匯率(不退 1:1)、沒有要買的台股 */
function trPaperCap(rows, entry, fx, acct) {
  const list = Array.isArray(rows) ? rows : [], tw = {};
  let d = 0;
  list.forEach((x) => { if (x && x.tw && Number(x.v) > 0) { tw[x.name] = Number(x.v); d += Number(x.v); } });
  if (!(d > 0) || !entry || entry.ok !== true || !Array.isArray(entry.holdings)) return null;
  const rA = trFxRate(fx, acct), rT = trFxRate(fx, TR_TXF_CCY);
  if (!rA || !rT) return null;
  const num = (v) => typeof v === "number" && isFinite(v);
  let b = 0, cash = false;
  for (const h of entry.holdings) {
    if (!h || typeof h !== "object") continue;
    if (h.wallet === "cash") { if (!num(h.amount)) return null; b += h.amount; cash = true; }
    else if (h.wallet === "spot") { if (!num(h.usdt_value)) return null; b += h.usdt_value; }
  }
  if (!cash) return null;
  let o = 0;
  for (const x of list) {
    if (!x || x.tw || !x.spot || !(Number(x.v) > 0)) continue;
    const rZ = trFxRate(fx, x.spot); if (!rZ) return null;
    o += (Number(x.v) * rA) / rZ;
  }
  const cap = Math.max(0, Math.floor((((b - o) * rT) / rA) / 1000) * 1000);
  return { cap, d, over: d > cap, tw };
}
/* 帶輸入格的那一支(策略頁〔加到策略組合〕)還能填多少:cap 扣掉其他台股列,千位捨去;這一支沒超過回 null */
function trPaperCapLeft(pc, name) {
  if (!pc) return null;
  const own = pc.tw[name] || 0, left = Math.floor((pc.cap - (pc.d - own)) / 1000) * 1000;
  return own > 0 && own > left ? left : null;
}
/* 累積損益的線段(照雲端 drawOvPnl):相鄰兩點都在 0 的同一側 → 一段,顏色跟著那一側(>= 0 算綠);
   跨過 0 → 在交越點(線性內插的時間)切成兩段,各取各的顏色。回 [{ t0, v0, t1, v1, pos, cut0?, cut1? }] */
function trPnlSegments(pts) {
  const out = [];
  for (let j = 1; j < pts.length; j++) {
    const a = pts[j - 1], b = pts[j];
    if ((a.v >= 0) === (b.v >= 0)) { out.push({ t0: a.t, v0: a.v, t1: b.t, v1: b.v, pos: b.v >= 0 }); continue; }
    const f = Math.abs(a.v) / (Math.abs(a.v) + Math.abs(b.v)), tm = a.t + (b.t - a.t) * f;
    out.push({ t0: a.t, v0: a.v, t1: tm, v1: 0, cut1: true, pos: a.v >= 0 }, { t0: tm, v0: 0, cut0: true, t1: b.t, v1: b.v, pos: b.v >= 0 });
  }
  return out;
}
/* ── 總覽組合績效與手動調整出入金的純邏輯(spec overview-perf-and-flows-2026-12-16;tests/check_shell_ov_perf.js 切出來跑)── */
/* 「這台電腦」側的績效區是哪一態(C-8.1 由上往下第一個成立的):login 未登入(不打端點、出〔登入看績效〕)、
   hidden 平台旗標關著或讀不到開關狀態(整塊不畫,不出〔去設定〕——設定頁沒有那個開關)、off 上傳開關關著(一句 +〔去設定〕)、
   on 打平台那一份。mv = 主行程 mobile-view-state 的 { visible, on, signedIn };還沒連交易所(沒有 venue／幣別)不打,同 hidden */
function trLocalPerfGate(mv, venue, ccy) {
  if (!mv || typeof mv !== "object") return "hidden";
  if (mv.signedIn !== true) return "login";
  if (mv.visible !== true) return "hidden";
  if (mv.on !== true) return "off";
  return venue && ccy ? "on" : "hidden";
}
/* 錯誤碼 → 句子 key(D-7;web 工作頁同一張,tests/check_web_desktop_parity.js 對 api flow_marks.STATUS 比漏碼)。
   ADD 是從「新增」送的那幾種換句;LOCAL 是前端自己先擋、不送出的兩種。認不得的碼(含 TRY_AGAIN、PNL_UNAVAILABLE、
   RATE_LIMITED、OFFLINE)一律 TR_FLOW_ERR_FAIL */
const TR_FLOW_ERR = { AMOUNT_TOO_LARGE: "tr.fl.err.big", DAY_OUT_OF_RANGE: "tr.fl.err.range", NO_RECORD: "tr.fl.err.noRecord", DIRECTION_MISMATCH: "tr.fl.err.dir",
  VENUE_HAS_FLOWS: "tr.fl.err.auto", PAPER_VENUE: "tr.fl.err.paper", NOT_ANOMALY: "tr.fl.err.notAnomaly", VENUE_CHANGE: "tr.fl.err.venueChange",
  NO_AMOUNT: "tr.fl.err.noAmount", OTHER_VENUE_LOCKED: "tr.fl.err.otherVenue" };
const TR_FLOW_ERR_ADD = { AMOUNT_TOO_LARGE: "tr.fl.err.bigAdd", OTHER_VENUE_LOCKED: "tr.fl.err.otherVenueAdd" };
const TR_FLOW_ERR_LOCAL = { future: "tr.fl.err.future", dup: "tr.fl.err.dup" };
const TR_FLOW_ERR_FAIL = "tr.fl.err.fail";
// unmarkable_reason → 唯讀那一句(D-5.4 六句);認不得的不出原因句
const TR_FLOW_WHY = { auto_flows: "tr.fl.why.auto", venue_change: "tr.fl.why.venueChange", paper: "tr.fl.why.paper", out_of_range: "tr.fl.why.range",
  no_amount: "tr.fl.why.noAmount", other_venue: "tr.fl.why.otherVenue" };
// flows[].type／source → 表上那個字(D-11);unknown(api:原幣換了、方向不知道)不在表上,畫成「資金異動」
const TR_FLOW_TYPE = { in: "tr.fl.type.in", out: "tr.fl.type.out", not_flow: "tr.fl.type.notFlow", venue_change: "tr.fl.type.venueChange" };
const TR_FLOW_SRC = { exchange: "tr.fl.src.auto", detected: "tr.fl.src.detected", manual: "tr.fl.src.manual" };
const trHas = (o, k) => typeof k === "string" && Object.prototype.hasOwnProperty.call(o, k);
function trFlowErrKey(code, add) {
  if (add && trHas(TR_FLOW_ERR_ADD, code)) return TR_FLOW_ERR_ADD[code];
  return trHas(TR_FLOW_ERR, code) ? TR_FLOW_ERR[code] : TR_FLOW_ERR_FAIL;
}
// 這一列現在要畫哪個字(類型欄與記號鈕):手動標成不是出入金的照標的;連接或解除連接、算不出金額的另外處理
function trFlowTypeKey(row) {
  if (row.adjusted === "not_flow") return TR_FLOW_TYPE.not_flow;
  return trHas(TR_FLOW_TYPE, row.type) ? TR_FLOW_TYPE[row.type] : "tr.fl.mk.jump";
}
// 記號鈕的字:沒標過的照跳變正負;連接或解除連接、金額是 null 的寫「資金異動」(D-3)
function trFlowMarkKey(row) {
  if (row.adjusted === "not_flow") return TR_FLOW_TYPE.not_flow;
  if (row.adjusted === "flow") return row.mark_direction === "in" ? TR_FLOW_TYPE.in : TR_FLOW_TYPE.out;
  if (row.type === "venue_change" || row.amount == null) return "tr.fl.mk.jump";
  return row.type === "in" ? TR_FLOW_TYPE.in : row.type === "out" ? TR_FLOW_TYPE.out : "tr.fl.mk.jump";
}
// 來源欄:標過的(改金額或新增)一律「手動」(D-6);接在後面的狀態詞 pending →「等另一筆」、標了沒生效 →「沒生效」(D-6.1)
function trFlowSrcKey(row) { return row.adjusted !== "none" ? TR_FLOW_SRC.manual : trHas(TR_FLOW_SRC, row.source) ? TR_FLOW_SRC[row.source] : TR_FLOW_SRC.detected; }
function trFlowStateKey(row) {
  if (row.adjusted === "none") return null;
  if (row.pending) return "tr.fl.pending";
  return row.effective ? null : "tr.fl.noEffect";
}
/* 這一列畫面上的金額(原幣、帶號)與要不要退一階:標成出入金的寫標記金額,標成不是出入金／連接或解除連接／方向不明的
   照寫那一下跳了多少、退一階(--ink-3)、不進合計。v = null 是算不出來 */
function trFlowAmt(row) {
  if (row.adjusted === "flow" && typeof row.mark_amount === "number") return { v: (row.mark_direction === "in" ? 1 : -1) * row.mark_amount, muted: false };
  const muted = row.adjusted === "not_flow" || row.type === "venue_change" || row.type === "unknown" || row.type === "not_flow";
  return { v: typeof row.amount === "number" && isFinite(row.amount) ? row.amount : null, muted };
}
// 合計(淨入金):一種幣別一列;不算出入金的兩種與算不出的不加。回 [{ ccy, v }](照幣別字母序)
function trFlowTotals(rows) {
  const by = {};
  rows.forEach((r) => { const a = trFlowAmt(r); if (a.muted || a.v == null || !r.currency) return; by[r.currency] = (by[r.currency] || 0) + a.v; });
  return Object.keys(by).sort().map((ccy) => ({ ccy, v: by[ccy] }));
}
/* 點開的框是哪一種(D-5):marked 已標過(撤銷看 undoable)、edit 偵測到可改、readonly 只能看。新增另外開 */
function trFlowPopKind(row) {
  if (row.adjusted !== "none") return "marked";
  return row.markable && row.source === "detected" && typeof row.amount === "number" ? "edit" : "readonly";
}
/* 記號鈕排列(D-3;設計稽核 overview-024 B1 補定優先序):選中的那一顆先排,其餘由新到舊(x 由右到左)——放不下時犧牲最舊的。
   每一顆先試線的右側 4px(超出畫布右緣就先試左側),撞到同一列已排好的(間距不到 4)換另一側,兩側都撞才降到第二列;
   兩列都放不下的不畫(row −1)。選中的一定畫(都撞就硬放第二列)。items = [{ id, x, w }] → [{ id, row, left }](照輸入順序) */
function trOvMarkLayout(items, W, selId) {
  const rows = [[], []], by = {};
  const order = items.slice().sort((a, b) => (a.id === selId ? -1 : b.id === selId ? 1 : b.x - a.x));
  order.forEach((it) => {
    const right = Math.max(0, Math.min(it.x + 4, W - it.w)), left = Math.max(0, it.x - 4 - it.w);
    const sides = it.x + 4 + it.w <= W ? [right, left] : [left, right];
    const free = (r, l) => rows[r].every((o) => l >= o.r + 4 || l + it.w + 4 <= o.l);
    let row = -1, at = sides[0];
    for (const r of [0, 1]) { const hit = sides.find((l) => free(r, l)); if (hit !== undefined) { row = r; at = hit; break; } }
    if (row < 0 && it.id === selId) row = 1;
    if (row >= 0) rows[row].push({ l: at, r: at + it.w });
    by[it.id] = { id: it.id, row, left: at };
  });
  return items.map((it) => by[it.id]);
}
// 輸入的金額:正的十進位數字才算(千分位逗號照收;0、負數、0x10、1e3 這種都不算)→ 數字或 null
function trFlNum(s) { const x = String(s == null ? "" : s).replace(/,/g, "").trim(); if (!/^\d+(\.\d+)?$/.test(x)) return null; const v = Number(x); return v > 0 ? v : null; }
/* 改一筆偵測到的異動要送的 body(D-5.1):方向由跳變正負決定、不給選;不是出入金不帶方向與金額。金額不合 → null(不送) */
function trFlMarkBody(row, kind, raw) {
  if (kind === "not_flow") return { venue: row.venue, day: row.day, kind: "not_flow" };
  const v = trFlNum(raw);
  if (!v || typeof row.amount !== "number" || !row.amount) return null;
  return { venue: row.venue, day: row.day, kind: "flow", direction: row.amount > 0 ? "in" : "out", amount: v };
}
/* 新增(D-5.3):前端先擋三種(日子還沒到、超過可調範圍、那一所那天已經有一筆)→ { err: future | range | dup } 或 { body };欄位沒填齊 → null */
function trFlAddBody(rows, P, venue, day, dir, raw) {
  const v = trFlNum(raw);
  if (!v || !day || !venue) return null;
  if (P.markable_to && day > P.markable_to) return { err: "future" };
  if (P.markable_from && day < P.markable_from) return { err: "range" };
  if ((rows || []).some((r) => r.venue === venue && r.day === day)) return { err: "dup" };
  return { body: { venue, day, kind: "flow", direction: dir === "out" ? "out" : "in", amount: v } };
}
/* 月報酬的色階(C-6):|月報酬| <0.5% 不上色;0.5–2、2–4、4–6、≥6 各一階。回 "" 或 "pos1".."neg4" */
function trOvMonCls(v) {
  const a = Math.abs(v * 100);
  if (!(a >= 0.5)) return "";
  return (v > 0 ? "pos" : "neg") + (a < 2 ? 1 : a < 4 ? 2 : a < 6 ? 3 : 4);
}
// 月報酬格的字:兩位小數帶號(U+2212);|值| ≥100% 放不下七個字,那一格只寫一位(C-6)
function trOvMonFmt(v) {
  const r = Math.round(v * 10000) / 100, a = Math.abs(r), dp = a >= 100 ? 1 : 2;
  const s = a.toFixed(dp) + "%";
  return Number(a.toFixed(dp)) === 0 ? (0).toFixed(2) + "%" : (r > 0 ? "+" : "−") + s;
}
/* 總覽「組合績效」那一塊照紀錄筆數怎麼畫(spec empty-no-sentences §1–§2;網頁 ovPlan 同一份,check_web_desktop_parity.js 逐格比)。
   圖看「這個區間有幾筆」n,控制項看「從頭到現在有幾筆」total:只看區間的話,按 1D 會把區間鈕一起藏掉、切不回去。
   total null = 還不知道,或舊 api 沒給:當成兩筆以上(整塊藏掉的是老用戶的圖),只有缺策略或金額(z)照區間筆數收。
   few = 不到兩筆:標題掛提示,區間鈕、模式鈕、登入鈕、六格、月報酬都不出。
   draw:loading | err | line(兩筆以上)| now(那一筆接到現在)| dot(讀不到現在,只畫那一點)| none(一句「這段期間沒有紀錄」) */
function trOvPlan(s) {
  const few = s.total != null && s.total < 2, n = s.n;
  const hide = few ? !s.err && (s.total === 0 || (s.loaded && (s.z || !n))) : s.total == null && s.z && s.loaded && !s.err && n < 2 && !s.other;
  return { few, hide, draw: !s.loaded ? "loading" : s.err ? "err" : n >= 2 ? "line" : !n ? "none" : s.now ? "now" : "dot" };
}
/* 月報酬表(C-6):列＝年(舊的在上、新的在下)、欄＝1–12 月。kind:val 有數字、gap 期間內沒資料(「—」)、blank 還沒開始或還沒到(留白)。
   dim[m] = 這一欄沒有任何一年有數字(表頭退成停用字)。monthly 空 → null(整塊不出)。now = { y, m } 今天所在的月(UTC 日切) */
function trOvMonthGrid(monthly, yearly, now) {
  const vals = (Array.isArray(monthly) ? monthly : []).filter((x) => x && typeof x.value === "number" && isFinite(x.value));
  if (!vals.length) return null;
  const key = (y, m) => y * 12 + (m - 1), have = new Map(vals.map((x) => [key(x.year, x.month), x.value]));
  const first = Math.min(...have.keys()), last = Math.max(key(now.y, now.m), ...have.keys());
  const yv = new Map((Array.isArray(yearly) ? yearly : []).filter((x) => x && typeof x.value === "number" && isFinite(x.value)).map((x) => [x.year, x.value]));
  const years = [], dim = Array.from({ length: 12 }, (_, i) => !vals.some((x) => x.month === i + 1));
  for (let y = Math.floor(first / 12); y <= Math.floor(last / 12); y++) {
    const cells = [];
    for (let m = 1; m <= 12; m++) {
      const k = key(y, m);
      cells.push(have.has(k) ? { m, kind: "val", v: have.get(k) } : k > first && k <= last ? { m, kind: "gap" } : { m, kind: "blank" });
    }
    years.push({ year: y, cells, total: yv.has(y) ? yv.get(y) : null });
  }
  return { years, dim };
}
/* 換合約的口數換算:曝險不變——基準(口數 × 每點價值)÷ 新合約每點價值,half-up;不足一口就是 0(不自動補成 1 口——
   微台 1 口 → 大台補 1 口 → 再換回微台變 20 口,曝險放大 20 倍;Windows e2e 10-14)。畫面講「0 口(不足一口)」、讓用戶自己決定 */
function trCtConv(basis, cv) { return basis > 0 ? Math.floor(basis / cv + 0.5) : 0; }
/* 分兩步存檔的第一步(換合約又改口數)照舊「最少 1 口」:runtime 的曝險檢查允許 1 口代表不到 1.5 口;第一步送 0 口的話,
   對帳器可能在兩步之間先平倉、再開回來(同網頁)。只用在 trCtSteps,畫面與用戶看得到的口數一律 trCtConv */
function trCtConvStep(basis, cv) { return basis > 0 ? Math.max(1, Math.floor(basis / cv + 0.5)) : 0; }
/* 機器有曝險檢查(CONTRACT_EXPOSURE_MISMATCH):同一次存檔換了合約、口數又不是單純換算的會被拒。這種拆兩步:
   先送「換合約 + 從存著的口數換算的口數」,ack 成功再送真正的口數(同網頁 pfCtSteps)。ctStored(n) = 存著的生效合約 */
function trCtSteps(amounts, storedNow, ct, ctStored) {
  if (!ct) return [{ amounts }];
  const first = Object.assign({}, amounts); let split = false;
  Object.keys(ct).forEach((n) => {
    const from = ctStored(n), old = storedNow[n] || 0, nx = amounts[n] || 0;
    if (!from || from === ct[n] || !(old > 0 && nx > 0)) return;
    const conv = trCtConvStep(old * TR_TXF_SPECS[from].cv, TR_TXF_SPECS[ct[n]].cv);
    if (conv !== nx) { first[n] = conv; split = true; }
  });
  const last = { amounts, contracts: ct };
  return split ? [{ amounts: first, contracts: ct }, last] : [last];
}
// 機器拒絕換合約的原因(ack error「ValueError: CODE: 中文」)→ 字串表的 key;認不得回 null(同網頁 pfCtErrText)
function trCtErrKey(err, running) {
  const m = /^(?:\w+Error: )?([A-Za-z_ ]+?)(?::|$)/.exec(String(err || "").trim()), code = m ? m[1] : "";
  if (code === "CONTRACT_NEEDS_UPDATE" || code === "CONTRACT_SWITCH_UNSUPPORTED") return running ? "ct.errUpdate" : "ct.errRun";
  return { CONTRACT_HALTED: "ct.errRun", CONTRACT_EXPOSURE_MISMATCH: "ct.errSplit", CONTRACT_GATED: "ct.errGated", CONTRACT_PARKED: "ct.errParked",
    NOT_TXF_FAMILY: "ct.errNotTxf", CONTRACT_TYPE: "ct.errNotTxf", BAD_CONTRACT: "ct.errBad", "bad contracts": "ct.errBad" }[code] || null;
}
// 總訊號部位表的口數目標(同網頁 pfLotsTarget):多支策略加總後取整(同對帳器 half-up);跟原值不同才留 raw(進 tooltip)
function trLotsTarget(raw) { const lots = trRoundLots(raw) || 0; return { lots, raw: lots === raw ? null : raw }; }
function trDirty(names, stored, edits) { return names.some((n) => edits[n] != null && edits[n] !== (stored[n] || 0)); }
/* ── 選擇策略 picker(spec-desktop-strategy-picker;照雲端工作頁 psOpen / psApply)──
   候選 = 有回測的 ∪ 目前在表裡的(names)。checked = 在表裡(不看金額,$0 也算);gone = 清單找不到(已存殘留,
   留在清單裡唯一用途是讓人取消勾選——雲端的 names 已把讀不到的濾掉,所以只有這台電腦會出);
   locked = Type C、不在表裡、機器端不支援(判的是「能不能加進來」,跟表列的 `stored[n] > 0` 是「能不能從 0 撥錢」不同;
   已在表裡的存量不鎖,不然存不回去)。順序 = 側欄的順序(0.1.23 Wei:呼叫端先把 list 過 sfApplyOrder,這裡照 list 序、不再照顯示名排;
   gone 的在最底)。flags = 側欄的旗標表 {內部名: 1–3}(這台電腦 SF.flags、雲端 strat_flags),列帶 flag(1–3,其餘 null,同 sfFlagId)。 */
/* twdVenue = 綁的是加密所時的判斷函式(名字 → 是不是台幣標的的策略,trTwdVenueLock),其餘 null:台股、台指期、個股期貨策略下不了加密所,
   runtime 存的時候也擋(MARKET_VENUE),新勾的鎖住 */
/* twStock = 綁的是真帳戶時的判斷函式(名字 → 策略市場是不是 tw_stock,trTwStockSelf),其餘 null:台股不自動下單,鎖住那一列換成講出路的那句(spec paper-tw-cash-short §4 A 案) */
/* stale = 名字 → 回測後改過程式碼(報告 stale_backtest,trStaleBacktest;spec retention-p1 §4),其餘 null:新勾的鎖住、已在表裡的照樣能取消勾選;
   別的鎖同時成立時只講那一條(重跑也沒用)。runtime 存金額時照樣擋(STALE_BACKTEST) */
/* auto = 名字 → 機器端自動重跑回測的狀態(trAutoOf,報告帶 can_auto_backtest 才有;spec auto-rebacktest-stale-2026-12-15、設計 auto-rebacktest-2026-12-16),
   其餘 null 走上面 stale 那條舊句。列多帶 auto(trAutoState 的形狀):fund = 有金額不自動跑,不寫字不放鈕、照常可取消;
   其餘(更新績效中、沒取到資料、被擋)新勾的鎖住,已在表裡(金額 0)的照樣能取消勾選 */
function trPickRows(list, names, canTrade, paper, txfOnly, flags, twdVenue, twStock, stale, auto) {
  const by = {}; list.forEach((x) => { by[x.name] = x; });
  const fl = flags && typeof flags === "object" && !Array.isArray(flags) ? flags : {};
  const seen = new Set(); list.forEach((x) => { if (x.hasBacktest || names.indexOf(x.name) >= 0) seen.add(x.name); }); names.forEach((n) => seen.add(n));
  return [...seen].map((n) => { const x = by[n], inCur = names.indexOf(n) >= 0, f = x ? fl[n] : null;
    // 模擬交易是 USDT 帳戶:台幣計價的標的(台指期、台股)進不來(e2e 0.1.8 #91:台指期那一列的金額其實是口數、畫面寫 USDT)。
    // 統一期貨只下台指期:標的不是 TXF / MXF / TMF 的(BTCUSDT、台股、組合)進不來——runtime _cmd_amounts 存的時候也擋(NOT_TXF)。
    // 已在表裡的存量不鎖(鎖住就取消不了),只帶原因;跟 Type C 同時成立時只講這一條——它是更根本的原因
    // 統一:跟 runtime NOT_TXF 同一條——標的看得出來、而且不是 TXF／MXF／TMF(不去 R1:TXFR1 runtime 存的時候也拒)才鎖;看不出來不判(fail-open)。
    // 投資組合例外(稽核第三輪 P1-A,同網頁 pfTxfOnly):成分不是台指期,統一下不了——鎖
    const twd = paper === true && !!x && x.twd === true && !trTxfSpec(x.symbol), txf = txfOnly === true && !!x && (x.portfolio === true || (!!x.symbol && !trTxfSpec(x.symbol))), typeC = !!x && !!x.portfolio && !inCur && !canTrade;
    const twv = typeof twdVenue === "function" && !!x && twdVenue(n) === true, tws = !inCur && (txf || twv) && typeof twStock === "function" && twStock(n) === true;
    const ab = !twd && !txf && !twv && !typeC && !!x && typeof auto === "function" ? auto(n) : null;
    const sb = !ab && !twd && !txf && !twv && !typeC && !!x && typeof auto !== "function" && typeof stale === "function" && stale(n) === true;
    const abLock = !!ab && ab.k !== "fund";
    // 已勾的(在表裡)一律不鎖:runtime 會擋「路由到統一／群益的 Type C」存任何金額,出路只有取消勾選——鎖了就卡死(稽核)。只擋新勾
    return { name: n, display: x && x.displayName ? x.displayName : n, checked: inCur, gone: !x, locked: !inCur && (typeC || twd || txf || twv || sb || abLock),
      note: twd ? (inCur ? "twdKeep" : "twd") : tws ? "twStockSelf" : txf ? (inCur ? "txfKeep" : "txf") : twv ? "twdVenue" : typeC ? "typeC" : sb ? (inCur ? "staleKeep" : "stale") : abLock ? "auto" : null,
      auto: ab, flag: Number.isInteger(f) && f >= 1 && f <= 3 ? f : null }; });
}
/* 一列的自動重跑回測狀態(設計 auto-rebacktest-2026-12-16 的 7 態與「7 態以外的碼」表),純函式:
   rec = 報告 auto_backtest[name](trAutoRec 驗過形狀)、stale = 在 stale_backtest 名單、funded = 已存的金額 > 0、
   seenMs = 這邊第一次看到它 stale 而沒有紀錄的時刻(trAutoSeen)。回 null(不 stale)或
   { k: "fund" } 有金額:runtime 不自動跑,框裡不寫字不放鈕(Wei 12-16 裁 3)/ { k: "wait", spin } 更新績效中,spin = 正在跑的那一支 /
   { k: "data" } 沒取到資料、還在自動重試 / { k: "fix", code } 被擋要 agent 修 / { k: "retry", code } 給〔再跑一次〕/ { k: "noData", why } 沒有 Blave 資料 */
const TR_AUTO_FIX = ["LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK", "REFUSED", "NO_TRADES"];
const TR_AUTO_RETRY = ["DATA_STOP", "EXIT", "TIMEOUT", "MINT_FAILED"];
const TR_AUTO_ERRS = TR_AUTO_FIX.concat(TR_AUTO_RETRY, ["DATA", "NO_DATA"]);   // = runtime AUTO_BT_ERRS
const TR_AUTO_NO_RECORD_MS = 10 * 60 * 1000;
function trAutoState(rec, stale, funded, seenMs, nowMs) {
  if (!stale) return null;
  if (funded) return { k: "fund" };
  if (!rec) return typeof seenMs === "number" && nowMs - seenMs >= TR_AUTO_NO_RECORD_MS ? { k: "retry", code: "NO_RECORD" } : { k: "wait", spin: false };
  if (rec.status !== "failed") return { k: "wait", spin: rec.status === "running" };
  if (rec.err === "DATA") return { k: "data" };
  if (rec.err === "NO_DATA") return { k: "noData", why: rec.why || null };
  if (TR_AUTO_FIX.indexOf(rec.err) >= 0) return { k: "fix", code: rec.err };
  return { k: "retry", code: TR_AUTO_RETRY.indexOf(rec.err) >= 0 ? rec.err : "EXIT" };
}
// 報告的 auto_backtest[name],逐欄驗型別(雲端那份是機器上的 reporter 寫的):壞形狀 = null(當作還沒有紀錄)
function trAutoRec(r, n) {
  const a = r && r.auto_backtest && typeof r.auto_backtest === "object" && !Array.isArray(r.auto_backtest) ? r.auto_backtest : null;
  const x = a && Object.prototype.hasOwnProperty.call(a, n) ? a[n] : null;
  if (!x || typeof x !== "object" || ["queued", "waiting", "running", "failed"].indexOf(x.status) < 0) return null;
  const out = { status: x.status };
  if (x.status === "failed") out.err = TR_AUTO_ERRS.indexOf(x.err) >= 0 ? x.err : "EXIT";
  if (out.err === "NO_DATA" && typeof x.why === "string") out.why = x.why;
  return out;
}
/* 已存的金額 > 0。正常形狀同 runtime _funded_names:原本那個帳戶的 amounts 加新增帳戶的 allocations 格;
   amounts 不是物件(8 月以前的舊設定,lib 照 account_value × leverage × weight 下單)時看 weights[n] > 0。
   設定壞掉時兩邊不同:runtime 整份回 None、這一輪誰都不跑;這裡逐列判(例:amounts 是陣列就退去看 weights,weights 有一格不是數字其他列照判)。
   後果只是那幾列先寫「更新績效中」,TR_AUTO_NO_RECORD_MS 之後落到〔再跑一次〕NO_RECORD,不會卡死(int-023 稽核 P3-4) */
function trFundedOf(r) {
  const c = (r && r.config) || {}, al = c.allocations && typeof c.allocations === "object" ? c.allocations : {};
  const num = (v) => { const f = Number(v); return isFinite(f) && f > 0 ? f : 0; };
  const own = (o, n) => !!o && typeof o === "object" && !Array.isArray(o) && Object.prototype.hasOwnProperty.call(o, n);
  if (!c.amounts || typeof c.amounts !== "object" || Array.isArray(c.amounts)) return (n) => own(c.weights, n) && num(c.weights[n]) > 0;
  const am = c.amounts;
  return (n) => (own(am, n) ? num(am[n]) : 0) + Object.values(own(al, n) && al[n] && typeof al[n] === "object" ? al[n] : {}).reduce((a, v) => a + num(v), 0) > 0;
}
/* trPickRows 的 auto:報告帶 can_auto_backtest(runtime 會自己重跑)才回判斷函式,舊 runtime = null(照舊 stale 那條)。seen = 這一袋的 trAutoSeen 表 */
function trAutoOf(r, seen, nowMs) {
  if (!r || r.can_auto_backtest !== true || !Array.isArray(r.stale_backtest)) return null;
  const st = r.stale_backtest, funded = trFundedOf(r);
  return (n) => st.indexOf(n) < 0 ? null : trAutoState(trAutoRec(r, n), true, funded(n), seen ? seen[n] : undefined, nowMs);
}
/* 「沒有紀錄超過 10 分鐘」的起點:每輪輪詢記下這一袋第一次看到「stale、沒金額、沒有紀錄」的時刻,有紀錄或不 stale 就刪(runtime 一分鐘內就會寫 queued,
   10 分鐘還沒有代表它沒在處理這一支) */
function trAutoSeen(S, nowMs) {
  const r = (S.st && S.st.report) || null, seen = (S.autoSeen = S.autoSeen || {});
  if (!r || r.can_auto_backtest !== true || !Array.isArray(r.stale_backtest)) { S.autoSeen = {}; return; }
  const funded = trFundedOf(r);
  Object.keys(seen).forEach((n) => { if (r.stale_backtest.indexOf(n) < 0 || trAutoRec(r, n)) delete seen[n]; });
  r.stale_backtest.forEach((n) => { if (typeof n === "string" && !funded(n) && !trAutoRec(r, n) && !(n in seen)) seen[n] = nowMs; });
}
// trPickRows 的 stale:報告帶 stale_backtest 名單才回判斷函式;舊 runtime 沒這欄 = null(不標,存檔時照舊擋)
function trStaleBacktest(r) { const a = r && Array.isArray(r.stale_backtest) ? r.stale_backtest : null; return a ? (n) => a.indexOf(n) >= 0 : null; }
/* 〔請 agent 重跑〕(spec retention-p1 §4):picker 裡那顆先收 picker(等同取消),提示詞填進輸入框、不送出(trAskFill);只有 agent 跑回測才會鑄新版,
   更新績效那條碰到改過的程式碼會回 CODE_CHANGED 不跑。inPicker = picker 列尾那顆(pick_stale_ask),否則是存檔被擋那句後面的(save_stale_ask) */
function trRerunAskBtn(name, inPicker) {
  const b = trEl("button", "btn-quiet ps-rerun", t("tr.pick.rerun")); b.type = "button"; b.dataset.fk = "rerun:" + name;
  b.addEventListener("click", (e) => {
    e.preventDefault(); e.stopPropagation();
    if (inPicker) { psClose(); trackFeature("pick_stale_ask"); } else trackFeature("save_stale_ask");
    trAskFill(t("tr.pick.rerunPrompt", { name: trDisplay(name) }));
  });
  return b;
}
// runtime _TW_MARKETS:這幾種市場的策略下不了加密所(MARKET_VENUE)
const TR_TW_MARKETS = ["tw_index_futures", "tw_stock_futures", "tw_stock"];
/* 這支是不是台幣標的的策略:看策略市場(trSrcMarket,同 runtime);市場讀不到才退回標的(單一標的或 UNIVERSE 全是台指期／台股代號) */
function trIsTwdStrat(n) {
  const m = trSrcMarket(trReport(), n); if (m) return TR_TW_MARKETS.indexOf(m) >= 0;
  const x = (Array.isArray(TR.list) ? TR.list : []).find((y) => y.name === n);
  return !!x && x.twdAll === true;
}
// trPickRows 的 twdVenue:綁的是加密所才回判斷函式
function trTwdVenueLock(vid = trVenueId()) { return trVenueKind(vid) === "crypto" ? trIsTwdStrat : null; }
// trPickRows 的 twStock:綁的是真帳戶(加密所、台灣期貨券商)才回判斷函式;市場讀不到不算(照舊那句)
function trTwStockSelf(vid = trVenueId()) { const k = trVenueKind(vid); return k === "crypto" || k === "tw" ? (n) => trSrcMarket(trReport(), n) === "tw_stock" : null; }
// picker 的側欄偏好:雲端 = api 回的 strat_order / strat_flags 疊上剛改、還沒同步回來的(同 envPaintSide 的 sfCloudPrefs);這台電腦 = stratflags.js 的 SF(還沒載入就沒有:原序、無旗標)
function trPickPrefs(S, sf) {
  const c = S && S.env === "cloud" ? (S.st && S.st.cloud) || {} : null;
  if (c && typeof sfCloudPrefs === "function") return sfCloudPrefs(c);
  const o = c ? c.strat_order : sf && sf.order, f = c ? c.strat_flags : sf && sf.flags;
  return { order: Array.isArray(o) ? o : [], flags: f && typeof f === "object" && !Array.isArray(f) ? f : {} };
}
/* 這支策略的標的是不是台幣計價:台指期(TXF / MXF / TMF,runtime command_listener._TXF_ASSET_SPECS 那三個)或台股代號
   (4–6 位數字,可帶一個英文字尾:2330、00878、00631L;帶 .TW / .TWO 也算)。syms = 單一標的與組合的標的清單;看不出來 = 不是(不擋) */
const TR_TWD_RE = /^(?:TXF|MXF|TMF|\d{4,6}[A-Z]?(?:\.TWO?)?)$/;
function trIsTwd(syms) { return (Array.isArray(syms) ? syms : [syms]).some((s) => typeof s === "string" && TR_TWD_RE.test(s.trim().toUpperCase())); }
// 每一檔都是台股(至少一檔):Type C 推不出區時退回幣別只認這個——「有一檔台股」(trIsTwd)混了加密也是 true
function trAllTwd(syms) { const v = (Array.isArray(syms) ? syms : [syms]).filter((s) => typeof s === "string" && s.trim()); return v.length > 0 && v.every((s) => TR_TWD_RE.test(s.trim().toUpperCase())); }
// 程式碼頂層的 UNIVERSE = [...](Type C 的標的清單;stats.json 不帶)。只收字面字串,動態組出來的讀不到 = 空陣列。
// 先去掉 # 註解(同一行引號裡的 # 不算),同 lib/portfolio _strip_py_comments:註解裡的代號或 ] 不能多算、也不能截斷
function trUniverse(code) {
  const strip = (line) => { let q = null, esc = false;
    for (let i = 0; i < line.length; i++) { const ch = line[i];
      if (esc) esc = false; else if (q) { if (ch === "\\") esc = true; else if (ch === q) q = null; }
      else if (ch === '"' || ch === "'") q = ch; else if (ch === "#") return line.slice(0, i); }
    return line; };
  const m = /^UNIVERSE\s*=\s*\[([^\]]*)\]/m.exec((typeof code === "string" ? code : "").split("\n").map(strip).join("\n"));
  return m ? (m[1].match(/["'][^"']{1,32}["']/g) || []).map((s) => s.slice(1, -1)) : [];
}
/* picker 的勾選是草稿(0.1.26 Wei):按「確定」只改表上列哪些,按「儲存」才連金額一起寫進 amounts(進排程、亮呼吸點、算訊號)。
   回草稿跟已存的差在哪:added = 勾了、不在 stored;removed = 在 stored、被取消勾選(金額多少都算)。picked 為 null = 跟著 stored 走,沒有差。
   keep = 雲端讀不到的存量(trPickKeep):框裡沒列、用戶沒看到,不算移出,儲存時原樣帶著送(同 trAmountsToSend 的 keep)。 */
function trPickDiff(picked, stored, keep) {
  const k = Array.isArray(keep) ? keep : [], st = stored || {};
  if (!picked) return { added: [], removed: [] };
  return { added: [...picked].filter((n) => !(n in st)), removed: Object.keys(st).filter((n) => !picked.has(n) && k.indexOf(n) < 0) };
}
function trPickDirty(picked, stored, keep) { const d = trPickDiff(picked, stored, keep); return d.added.length + d.removed.length > 0; }
// picker 兩支的 keep:雲端 = trHidden(picked 就是表上的名單:雲端的 names 已濾過清單,結果同);這台電腦的清單可信,沒有
function trPickKeep(env, picked, stored, list) { return env === "cloud" ? trHidden(picked ? [...picked] : [], stored, list) : []; }
function trSetEq(a, b) { const s = new Set(b); return a.size === s.size && [...a].every((n) => s.has(n)); }
function trCanonSym(s) { return String(s || "").replace(/-/g, "").toUpperCase(); }
function trCanonKey(k) { k = String(k || ""); const spot = /@spot$/i.test(k); return trCanonSym(k.replace(/@spot$/i, "")) + (spot ? "@spot" : ""); }
function trSigned(p) {
  const size = p && typeof p.size === "number" ? p.size : 0;
  if (p && (p.side === "long" || p.side === "buy")) return size;
  if (p && (p.side === "short" || p.side === "sell")) return -size;
  return 0;
}
// 模擬交易的台股(機器的 lib 回報 can_paper_twstock):現股帳戶——不管 MARKET 一律 @spot、每支策略自己的空頭壓 0 再加總,不抵掉別支的多單
// (同 lib/portfolio.aggregate_portfolio 的 _paper_tw_market 與空頭歸零;網頁 pfClientTargets 同一條)。照目標分列的地方都要用同一條,key 才對得上。
// 逐支看 config.exchanges[名](同 lib 與 runtime portfolio_reporter.tw_lots),不看整台第一家:多家同綁時路由到別家的那支不併進 @spot。
// 這支還沒有路由紀錄(剛加、還沒存;舊 runtime 沒有 exchanges)= runtime 存的時候繼承唯一綁著的那家:只綁模擬交易一家才算,
// 同時綁多家時 runtime 不知道要繼承誰,不當模擬交易(同網頁 pfPaperOf);空字串 = 沒路由,不算
function trPaperOf(n) {
  if (typeof PAPER === "undefined" || typeof trPaperTwOk !== "function" || !trPaperTwOk()) return false;
  const r = (typeof trReport === "function" && trReport()) || {}, ex = r.config && typeof r.config.exchanges === "object" ? r.config.exchanges : null;
  if (TR_AS_SAVED) return trSavedRoute(n, r) === PAPER;
  if (ex && Object.prototype.hasOwnProperty.call(ex, n)) return ex[n] === PAPER;
  const ids = trVenueIds(r);
  return ids.length === 1 && ids[0] === PAPER;
}
// 有交易所綁著、路由卻是 ""(解除綁定後還沒重存下單設定):對帳器不交易它(lib/portfolio 標 unrouted、原樣持有),目標與拆解都貢獻 0
// (同網頁 pfUnrouted、runtime tw_lots;整台那支 trUnrouted 回的是名單,閘門同一條)。一家都沒綁時 runtime 沒有可繼承的,每支都是 "":
// 那是「只看訊號」,照訊號算目標與張數,不當沒路由
function trRouteBlank(n) {
  const r = (typeof trReport === "function" && trReport()) || {}, c = r.config, ex = c && typeof c.exchanges === "object" ? c.exchanges : null;
  if (TR_AS_SAVED) { const sr = trSaveRouting(r); return (sr ? sr.bound.length : trVenueIds(r).length) > 0 && trSavedRoute(n, r) === ""; }
  return !!ex && Object.prototype.hasOwnProperty.call(ex, n) && ex[n] === "" && trVenueIds(r).length > 0;
}
/* 存檔後的路由(同 runtime command_listener._cmd_amounts):路由指著還綁著的那家就留;其餘(""、沒有紀錄、指著已解綁的)繼承 default——
   各成員還綁著的路由只有一家就是它,否則只綁一家就是那家,都不是 = ""(沒路由,對帳器不下)。 */
// 報告帶 save_routing(新 runtime;runtime save_routing.report:存檔真的用的那套 .env ∩ 綁定清單,不看 lib):{bound, default, routes}
function trSaveRouting(r) {
  const s = r && r.save_routing;
  return s && typeof s === "object" && Array.isArray(s.bound) && typeof s.default === "string" && s.routes && typeof s.routes === "object" && !Array.isArray(s.routes) ? s : null;
}
function trSavedRoute(n, r) {
  const sr = trSaveRouting(r);
  if (sr) return Object.prototype.hasOwnProperty.call(sr.routes, n) && typeof sr.routes[n] === "string" ? sr.routes[n] : sr.default;
  // 舊 runtime:照 _cmd_amounts 自己推(綁定集合用畫面那份,可能跟 runtime 差 manifest／lib)
  const ids = trVenueIds(r), ex = r && r.config && typeof r.config.exchanges === "object" && r.config.exchanges ? r.config.exchanges : {};
  const keep = (v) => typeof v === "string" && ids.indexOf(v) >= 0;
  if (Object.prototype.hasOwnProperty.call(ex, n) && keep(ex[n])) return ex[n];
  const used = Object.keys(ex).map((k) => ex[k]).filter(keep).filter((v, i, a) => a.indexOf(v) === i);
  return used.length === 1 ? used[0] : ids.length === 1 ? ids[0] : "";
}
/* 照存檔後的路由算(trSavedRoute)。
   策略組合 › 配置是存檔前的編輯面,畫的是按下儲存之後會下的:綁好交易所、還沒重存時沒路由的那支照草稿算,不畫成 0(0.1.28 Wei 實測 0 TWD)。
   金額表的部位欄、存檔框的「新」那側(列出的單、目標的新值)同一條:綁好之後按儲存,存了會買的台股那一列要列出來(Wei 10-22)。
   自動下單 › 部位、對帳、存檔框的「原」照對帳器現況(on = false) */
let TR_AS_SAVED = false;
function trAsSaved(fn, on = true) { const was = TR_AS_SAVED; TR_AS_SAVED = on; try { return fn(); } finally { TR_AS_SAVED = was; } }
/* 存檔後這幾支策略各自下到哪一家的 kind(trSavedRoute;同時綁兩家時路由不一定是畫面第一家):框裡「這家下不下得了這個標的」照它判。
   沒有策略(只在帳上的標的)或都沒路由:退回畫面第一家 */
function trSavedKinds(names, r) {
  const ks = (Array.isArray(names) ? names : []).map((n) => trSavedRoute(n, r)).filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).map(trVenueKind);
  return ks.length ? ks : [trVenueKind(typeof trPoVenue === "function" ? trPoVenue() : trVenueId())];   // 退路 = 策略組合看的那個帳戶(多帳戶;分類表 B)
}
function trTwCash(sym, paper) { return !!paper && TR_TWSTOCK_RE.test(trCanonSym(sym)); }
// 目標部位 = 已存金額 × 訊號,按標的加總(同機器端 aggregate;現貨不能做空,負的壓 0)
function trClientTargets(amounts, states, contracts) {
  const out = {};
  Object.keys(amounts || {}).forEach((n) => {
    const s = (states || {})[n], paperTw = trPaperOf(n), twCash = (sym) => trTwCash(sym, paperTw), a = trRouteBlank(n) ? 0 : amounts[n];
    // 投資組合(Type C,lib/runner.typec_live_state):每個資產 金額 × 權重,現貨的負權重壓 0(同 lib/portfolio.aggregate_portfolio)
    if (s && s.weights && typeof s.weights === "object") {
      Object.keys(s.weights).forEach((sym) => {
        let w = Number(s.weights[sym]); if (!isFinite(w)) w = 0;
        const spot = s.market === "spot" || twCash(sym);
        if (spot && w < 0) w = 0;
        if (!w) return;   // 0 權重的候選不開一列目標 0(§8.3);帳戶上還有部位時,那一列由「實際」帶出來
        const k = trCanonSym(sym) + (spot ? "@spot" : "");
        out[k] = (out[k] || 0) + a * w;
      });
      return;
    }
    if (!s || !s.symbol) return;
    let pos = typeof s.position === "number" ? s.position : 0;
    const sym = trCanonSym(trEffSym(n, s.symbol, contracts)), cash = twCash(sym);
    if (cash && pos < 0) pos = 0;
    const k = sym + (s.market === "spot" || cash ? "@spot" : "");
    out[k] = (out[k] || 0) + a * pos;
  });
  Object.keys(out).forEach((k) => { if (/@spot$/.test(k) && out[k] < 0) out[k] = 0; });
  return out;
}
/* 台股列的股數(0.1.27,= runtime portfolio_reporter.tw_lots,網頁同一條):每支策略自己的部分除以它 state 的 raw_closes[SYM]
   (目標最後變動那一輪的未還原收盤價,目標沒變不重算)再加總。券商(含沒綁交易所、照著去下單):整股單＋零股單,lots = 整張、odd = 零股(= runtime odd_shares);
   路由到模擬交易的策略(trPaperOf,逐支)照模擬盤的成交規則整股下單(lib/order_paper._tw_signed):不管 MARKET 都當現股(@spot、自己的空頭壓 0,同 trClientTargets);
   這一列每支貢獻策略都是模擬交易才寫 unit "shares"(捨去到整股),否則 "lots"。trRouteBlank 的策略(有綁交易所、路由空字串)不算:對帳器不交易沒路由的策略(lib 跳過)。
   有金額的貢獻策略只要一支沒有價格(舊 lib、那一輪抓價失敗)就回 null:那一列照舊寫 TWD */
const TW_LOT_SHARES = 1000;
function trTwLots(key, amounts, states) {
  const spotKey = /@spot$/.test(key), sym = key.replace(/@spot$/, "");
  if (!TR_TWSTOCK_RE.test(sym)) return null;
  let twd = 0, shares = 0, date = null, est = false, any = false, allPaper = true;
  for (const n of Object.keys(amounts || {})) {
    if (trRouteBlank(n)) continue;
    const s = (states || {})[n], a = Number(amounts[n]), paperTw = trPaperOf(n), spot = !!s && (s.market === "spot" || paperTw);
    if (!s || !a || !isFinite(a) || spot !== spotKey) continue;
    let w;
    if (s.weights && typeof s.weights === "object") {
      const k0 = Object.keys(s.weights).find((k) => trCanonSym(k) === sym);
      w = k0 === undefined ? 0 : Number(s.weights[k0]);
      if (spotKey && w < 0) w = 0;
    } else if (s.symbol && trCanonSym(s.symbol) === sym) {
      w = typeof s.position === "number" ? s.position : 0;
      if (paperTw && w < 0) w = 0;
    } else continue;
    if (!w || !isFinite(w)) continue;
    const px = s.raw_closes && typeof s.raw_closes === "object" ? Number(s.raw_closes[sym]) : NaN;
    if (!(px > 0) || !isFinite(px)) return null;
    any = true; allPaper = allPaper && paperTw; twd += a * w; shares += (a * w) / px;
    const d = s.raw_close_dates && s.raw_close_dates[sym];
    if (typeof d === "string" && (!date || d > date)) date = d;
    if (Array.isArray(s.raw_closes_est) && s.raw_closes_est.indexOf(sym) >= 0) est = true;
  }
  if (!any) return null;
  if (spotKey && twd < 0) twd = shares = 0;
  const sg = shares < 0 ? -1 : 1, whole = Math.floor(Math.abs(shares) + 1e-9), lots = Math.floor(Math.abs(shares) / TW_LOT_SHARES + 1e-9) * sg;
  return { lots, odd: (whole - Math.abs(lots) * TW_LOT_SHARES) * sg, shares: whole * sg, unit: allPaper ? "shares" : "lots", twd, price: shares ? Math.abs(twd) / Math.abs(shares) : null, date, est };
}
/* 啟動框「補齊部位」台股那一筆的股數:模擬盤整股成交(tw.unit "shares",trTwLots),差額 d(TWD)÷ 價格捨去到整股;
   帳上還沒有部位時就是部位表那一格的 tw.shares。不是 "shares"(真實券商、舊 lib 沒價格)= null,照舊寫 TWD */
function trCatchShares(d, tw) {
  if (!tw || tw.unit !== "shares" || !(tw.price > 0)) return null;
  return Math.floor(Math.abs(d) / tw.price + 1e-9);
}
/* 台股一般交易時段(台北 09:00–13:30、週一到週五;台灣沒有日光節約,直接 +8 小時)。
   跟 lib/paper_data.tw_session_open 同一個時段;假日表借機器已查到的今天那一筆(回報 tw_trading_day,
   lib 寫在 state/paper_tw_day.json)。沒有那一筆(還沒查過、查不到假日表)時只看星期,國定假日會講成開盤 */
function trTwSessionOpen(ms, day) {
  const d = new Date(ms + 8 * 3600000), wd = d.getUTCDay(), m = d.getUTCHours() * 60 + d.getUTCMinutes();
  if (day && day.date === d.toISOString().slice(0, 10) && day.trading === false) return false;
  return wd >= 1 && wd <= 5 && m >= 540 && m < 810;
}
/* 只管自己的部位(回報 self_ledger === true,lib/portfolio.own_positions_only):對帳器拿目標去比的是 Blave 的帳本,不是交易所整個帳戶。
   帳本在對帳快照的 ledger(size = 成本)。還沒有(新規則的第一輪還沒跑)就照機器端第一輪那條規則先算:
   有金額的策略在交易、同方向 → min(|帳戶|, |目標|),其餘是用戶的(lib/portfolio._auto_baseline)。
   回 { book, unmanaged }:unmanaged = 帳戶上有、帳本上這個標的完全沒有 → 中性的「不歸 Blave 管」列。
   帳本有一部分、帳戶多出來的那一份不另列:成本對市值換不出準確的手動量 */
function trOwnBook(last, account, target) {
  const book = {}, unmanaged = {}, led = last && last.ledger && typeof last.ledger === "object" ? last.ledger : null;
  if (led) Object.keys(led).forEach((k0) => { const v = trSigned(led[k0]); if (v) book[trCanonKey(k0)] = v; });
  else Object.keys(account).forEach((k) => {
    const a = account[k], t = target[k] || 0;
    if (a * t > 0) book[k] = Math.sign(a) * Math.min(Math.abs(a), Math.abs(t));
  });
  Object.keys(account).forEach((k) => { if (account[k] && !book[k]) unmanaged[k] = account[k]; });
  return { book, unmanaged };
}
// 這一列現在走哪一側的門檻(雲端 pfGateSide,兩邊同一條規則):減倉腿 = |實際| > |目標|
function trGateSide(g, tgt, act) {
  if (!g) return null;
  if (typeof g.entry_usd === "number" && typeof g.reduce_usd === "number") {
    const reduce = Math.abs(act) > Math.abs(tgt), side = reduce ? g.reduce_usd : g.entry_usd;
    // 全平或翻向只過平坦地板(lib/portfolio 的 applied = min(該側, close_usd)):拿半口去比,會把一筆真的會送出的平倉畫成「不會動」。
    // 舊 lib 的快照沒有 close_usd:缺席或不是有限正數就照舊用該側——不能讓 min 算出 NaN / 0 把每一列都畫成會成交
    const closes = act !== 0 && (tgt === 0 || tgt * act < 0), cu = g.close_usd;
    const useClose = closes && typeof cu === "number" && isFinite(cu) && cu > 0 && cu < side;
    // 同向且兩邊都有倉:漂移容忍帶是該側門檻之上的第二道地板(lib/portfolio 的 applied = max(該側, band_usd));
    // 帶內的差額只是 mark 在動、不是部位缺口,畫成綠「買/賣」會讓 trLiveOrderErr 把舊拒單當成仍欠著。
    // 與全平/翻向互斥(那邊不看帶);缺 band_usd 或不是有限正數 = 舊快照,照該側
    const bu = g.band_usd, useBand = act !== 0 && tgt * act > 0 && typeof bu === "number" && isFinite(bu) && bu > 0 && bu > side;
    return { usd: useClose ? cu : useBand ? bu : side, reduce, close: useClose, band: useBand };
  }
  if (Math.abs(act) > Math.abs(tgt)) return null;
  return typeof g.usd === "number" ? { usd: g.usd, reduce: false } : null;
}
// epoch 秒或 ISO 字串 → 毫秒;解不了回 null(orders.jsonl 與狀態檔兩種慣例都有)
function trMs(ts) {
  if (typeof ts === "number" && isFinite(ts)) return ts * 1000;
  if (typeof ts !== "string" || !ts) return null;
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : ts + "Z");
  return isNaN(d.getTime()) ? null : d.getTime();
}
/* 金額看不懂的原因(設計 v4 §1)。null = 看得懂;"bad" = 不是數字;"big" = 是數字但超過 TR_AMOUNT_MAX。不改 trParseAmount 的回傳(別處還在用) */
function trAmountError(s) {
  if (trParseAmount(s) != null) return null;
  const x = String(s == null ? "" : s).trim().replace(/^\$\s*/, "");
  return /^(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?$/.test(x) && /\d/.test(x) ? "big" : "bad";
}
/* 去向行「{where} · {money} · {venue}」:沒交易所(B0)時後兩段是空的,不留「雲端 ·  · 」(round-2 稽核 B2) */
function trWhereTidy(s) { return String(s || "").split("·").map((x) => x.trim()).filter(Boolean).join(" · "); }
/* 全部平倉沒做成的那列(manager/flatten 寫「close-all: …」):lib/portfolio._record_order_error 會把 [order_reject:<kind>] 搬到最前面,
   存進 order_errors.json 的是「[order_reject:market_closed] close-all: …」;token 在後(工作區沒有 lib/reject_token)也認 */
const TR_CLOSE_ALL_RE = /^(?:\[order_reject:[a-z_]+\]\s*)?close-all:/;
const TR_CLOSE_STAR_RE = /^(?:\[order_reject:[a-z_]+\]\s*)?close-all(?: spot)?:/;   // 整家沒平成("*")那列,現貨那半也算(= main.js P1_CLOSE_STAR_RE)
/* 平倉途中用戶按了「啟動下單」,剩下的沒平(manager/flatten reason resumed;designer close-rows-review §9.3):已經在下單了,不是平倉失敗——
   只進事件列(P3),部位表、頁首「還有部位沒平掉」、本機通知都不算它。同網頁 pfCloseResumed、main.js p1CloseResumed */
const trCloseResumed = (e) => !!e && e.kind == null && e.reason === "resumed";
function trIsCloseAll(err) { return TR_CLOSE_ALL_RE.test(String(err == null ? "" : err)); }
/* lib 的錯誤訊息帶的 token(lib/account_okx、order_okx 的 [okx_account_mode];order_gateio 的 [gateio_price_deviated])→ 那一種。
   訊息開頭本來就是給人看的中文,token 才是畫面認的東西:en 介面也要有一句,中文介面不出後面那串交易所原文。認不得回 null */
/* Hyperliquid 的 API 錢包不能用的四種(lib/hl_sign 的標記,停單原因、讀帳與拒單都帶)→ 自動暫停那一句;跟網頁頁首同一句
   (specs/hl-web-design-review-2026-12-22.md §3.2) */
const TR_HL_HALT = { hl_agent_gone: "tr.hl.haltGone", hl_main_key: "tr.hl.haltMainKey", hl_agent_foreign: "tr.hl.haltForeign", hl_key_plain: "tr.hl.haltPlain" };
function trHlTag(text) { const m = /\[(hl_agent_gone|hl_main_key|hl_agent_foreign|hl_key_plain)\]/.exec(String(text == null ? "" : text)); return m ? m[1] : null; }
/* 讀帳那一格的 api_wallet { agent_check, valid_until(ms) } → API 錢包列哪一態;null = 不出這一列(還沒讀過)。until 已過就是失效,不等機器下一次查 */
const TR_HL_DAY = 86400000, TR_HL_SOON_DAYS = 31;
// 帳戶視圖(trAcctLens)的讀帳改用交易所當鍵:照那個帳戶自己的那一格
function trHlEntry(r, id) { const vs = ((r && r.account) || {}).venues || {}; return vs[id] || (r && r.__acct === id ? vs[trAcctVenue(id)] : null) || null; }
/* 讀帳那支查到的答案;滿一天、時間在未來、沒帶時間 = 沒查到(門檻同機器 command_listener._hl_wallet_dead,整台啟動照它解不解暫停)。
   checked_at 是主機的時鐘:這台的時鐘比較慢時,不晚於回報自己的時間就不算在未來 */
function trHlAns(r, id, now) {
  const w = (trHlEntry(r, id) || {}).api_wallet; if (!w || typeof w !== "object") return null;
  const at = w.checked_at, none = { agent_check: "unknown", valid_until: null };
  if (typeof at !== "number" || !isFinite(at)) return none;
  const age = Math.max((now == null ? Date.now() : now) / 1000, Number((r || {}).reported_at) || 0) - at;
  return age >= 0 && age < 86400 ? w : none;
}
function trHlWallet(r, id, now) {
  const w = trHlAns(r, id, now); if (!w) return null;
  const c = w.agent_check, until = Number.isInteger(w.valid_until) && w.valid_until > 0 ? w.valid_until : null;
  if (c === "main_key" || c === "foreign" || c === "plain" || c === "gone") return { kind: c };
  if (c !== "ok" && c !== "unknown") return null;
  if (until === null) return { kind: "unknown" };
  if (until <= now) return { kind: "gone" };
  return { kind: until - now > TR_HL_SOON_DAYS * TR_HL_DAY ? "ok" : "soon", until, days: Math.ceil((until - now) / TR_HL_DAY) };
}
/* 那顆鈕叫〔重新連接〕還是〔續期〕:查到不是這個帳戶授權的、明文才是重新連接;還沒查到結果叫〔續期〕,不看停單標記(按下去是同一件事;同網頁 hlFixText) */
function trHlRe(r, id, now) { const w = trHlWallet(r, id, now); return !!w && ["foreign", "plain"].indexOf(w.kind) >= 0; }
/* 存的是主錢包私鑰:請用戶換錢包,不是重新連接(那只收原本那個主錢包;Wei 12-22)。查過的照帳戶讀數,還沒查到才看停單原因:
   換好錢包後,停單原因要等按〔啟動下單〕才清(同網頁 blaveHl.mainKey) */
function trHlMain(r, id, now) { return trHlNoSign(r, id, now) === "hl_main_key"; }
// Blave 不拿來簽單的私鑰(主錢包的、明文的;機器 can_close):哪一種,用停單原因的標記講;null = 簽得了或還不知道
function trHlNoSign(r, id, now) {
  if (trAcctVenue(id) !== "hyperliquid") return null;
  const w = trHlAns(r, id, now), c = w && w.agent_check;
  const tag = c && c !== "unknown" ? { main_key: "hl_main_key", plain: "hl_key_plain" }[c] : trHlHalt(r, id);
  return tag === "hl_main_key" || tag === "hl_key_plain" ? tag : null;
}
/* 這個帳戶的 API 錢包哪裡有事(第二行、頁首、頁首多出來的鈕、列尾鈕同一支;= 網頁 pfHlKind),由上往下第一條成立就停:
   查到壞了 gone|main_key|foreign|plain、這台電腦找不到私鑰 lost → 沒查到結果、停單標記是主錢包私鑰 main_key → 讀不到帳 unread
   → 沒查到結果、停單標記是另外三種 check → 查過是好的 null。停單標記要按〔啟動下單〕才清,查過就不看它 */
const TR_HL_KIND_TAG = { gone: "hl_agent_gone", main_key: "hl_main_key", foreign: "hl_agent_foreign", plain: "hl_key_plain" };
function trHlKind(r, id, tag, unread) {
  if (trAcctVenue(id) !== "hyperliquid") return null;
  const w = trHlRowState(r, id), c = (trHlAns(r, id) || {}).agent_check, h = c && c !== "unknown" ? null : tag;
  if (w && (w.kind === "lost" || TR_HL_KIND_TAG[w.kind])) return w.kind;
  return h === "hl_main_key" ? "main_key" : unread ? "unread" : h ? "check" : null;
}
// 這個帳戶的 API 錢包確定不能用:重新測試救不回來,出口是 trHlBtnKey 那顆(= 網頁 hlKeyBad)
function trHlDead(r, a) { const k = trHlKind(r, a.id, trHlHalt(r, a.id)); return !!k && k !== "check"; }
/* 停單原因帶錢包標記時頁首那一句的鍵;null = 沒有標記,或查過是好的(落回一般的暫停句)。找不到私鑰沒有自己的停單句,照標記;
   多帳戶又認不出是哪個帳戶:沒有讀數可對,照標記 */
function trHlHaltKey(r, reason) {
  const tag = trHlTag(reason), id = trHlHaltId(reason) || (r && r.__acct) || (trMulti(r) ? null : "hyperliquid"); if (!tag) return null;
  if (trAcctVenue(id) !== "hyperliquid") return TR_HL_HALT[tag];
  const a = r.__acct ? null : trAcctList(r).find((x) => x.id === id), e = trHlEntry(r, id);
  const k = trHlKind(r, id, tag, a ? trAcctState(r, trAcctUnhalted(a), true) === "fail" : !!e && !e.ok && !trPosPending(e));
  if (k === "lost" && tag === "hl_main_key" && !trHlMain(r, id)) return null;   // 換過錢包了,那句不再是事實
  return !k ? null : k === "unread" ? "macct.why.unread" : k === "check" ? "macct.why.hlCheck" : TR_HL_HALT[TR_HL_KIND_TAG[k] || tag];
}
// 整機的頁首在講「讀不到這個帳戶」「API 錢包確認中」、又不是選進那個帳戶:不知道是哪一個,不寫(帳戶表已經寫了)
function trHlVague(r, reason, scope) {
  return !!r && !r.__acct && trMulti(r) && !(scope && scope.id === trHlHaltId(reason)) && ["macct.why.unread", "macct.why.hlCheck"].indexOf(trHlHaltKey(r, reason)) >= 0;
}
const trHlBtnKey = (r, id, now) => (trHlMain(r, id, now) ? "cx.hl.change" : trHlRe(r, id, now) ? "cx.hl.reconnect" : "cx.hl.renew");
// 這個帳戶的 API 錢包把下單停住了 → 標記;整機的停單原因寫著是哪個帳戶「Hyperliquid (<id>): …」(runtime/account_reader)
function trHlHalt(r, id) {
  const a = trAcctList(r).find((x) => x.id === id), own = a && a.halt && a.halt.halted ? trHlTag(a.halt.reason) : null, h = (r && r.halt) || {};
  return own || (h.halted && trHlHaltId(h.reason) === id ? trHlTag(h.reason) : null);
}
function trHlHaltId(reason) { const m = /^Hyperliquid \((hyperliquid(?:__a\d+)?)\):/.exec(String(reason || "")); return m ? m[1] : null; }
function trErrToken(err) {
  const e = String(err == null ? "" : err);
  // Bitget 40092(地區／帳戶資格):lib 照樣標 symbol_unavailable(舊外殼走 tr.err.symbol),後面多一個固定標記——要先認,不然被通用那條吃掉
  if (/\[bitget_account_eligibility\]/.test(e)) return "bitget_account_eligibility";
  // Bitget 40731(跟單金鑰):lib 標 key_permission 加這個標記,同上要先認,不然講成「交易所拒絕這把金鑰」、不知道要換哪種金鑰
  if (/\[bitget_copy_trading_key\]/.test(e)) return "bitget_copy_trading_key";
  // Bitget 統一帳戶還沒開放:lib 標 key_permission,不先認會講成「交易所拒絕這把金鑰」(同 cloudcmd 的 MODE_UNVERIFIED 判法)
  if (/\[bitget_account_mode:uta\]/.test(e) && BITGET_VERIFIED_MODES.indexOf("uta") < 0) return "bitget_uta_unsupported";
  // lib/order_reject 的拒單分類(spec-0.1.13-order-copy #14):lib 放在最前面;舊 lib 沒有 → 照舊認下面那兩個或原文。market_closed = 全部平倉休市被拒(manager/flatten)
  const hl = trHlTag(e); if (hl) return hl;   // 同上要先認:lib 也標 key_permission
  const r = /^(?:close-all:\s*)?\[order_reject:(insufficient_margin|below_min_size|symbol_unavailable|key_permission|reduce_only_rejected|paper_margin|market_closed)\]/.exec(e);
  if (r) return r[1];
  const m = /\[(okx_account_mode|gateio_price_deviated)\]/.exec(e);
  return m ? m[1] : null;
}
// 拒單分類 → 那一句的 key(每句自己帶標的)
const TR_REJECT_TEXT = { insufficient_margin: "tr.err.margin", below_min_size: "tr.err.minSize", symbol_unavailable: "tr.err.symbol",
  key_permission: "tr.err.key", reduce_only_rejected: "tr.err.reduceOnly", paper_margin: "tr.err.paperMargin", market_closed: "tr.err.marketClosed",
  bitget_account_eligibility: "tr.err.bitgetEligibility", bitget_uta_unsupported: "tr.err.bitgetUta",
  ...TR_HL_HALT, bitget_copy_trading_key: "tr.err.bitgetCopyKey", paperCash: "tr.err.paperCash", paperSell: "tr.err.paperSell" };
/* 模擬帳戶現貨的現金不夠(lib/order_paper.py:台股與加密現貨都只能用現金買;spec paper-tw-cash-short §1,句子不提台股):要整列
   (order_errors[] 那一列)才判得出——token 是 insufficient_margin、路由 paper、標的是現貨(帶 @spot 或台股代號;台指期與合約不算,
   模擬台指期另有 paper_margin)。英文原文不單靠(雲端轉手可能被清掉);只有舊列沒有 exchange 欄位時,台股代號加原文才算(加密現貨照舊句) */
function trPaperTwCashRow(tok, err, row) {
  if (!row || typeof row !== "object" || tok !== "insufficient_margin") return false;
  const raw = String(row.symbol || ""), sym = raw.replace(/@spot$/i, "").replace(/-/g, "").toUpperCase();
  const tw = /^\d{4,6}[A-Z]?(?:\.TWO?)?$/.test(sym);   // 同 TR_TWSTOCK_RE
  if (/^(?:TXF|MXF|TMF)/.test(sym) || !(tw || /@spot$/i.test(raw))) return false;
  return row.exchange === "paper" || (row.exchange == null && tw && /insufficient paper cash/.test(String(err == null ? "" : err)));
}
/* 模擬帳戶賣的比持有的多(lib/order_paper.py「insufficient <base> to sell／to rest a sell」):0.1.53 起這句不帶 token,原文是唯一訊號,
   所以一定要路由 paper 才認;帶舊的 insufficient_margin token 也算(舊 lib) */
function trPaperSellRow(tok, err, row) {
  return !!row && typeof row === "object" && row.exchange === "paper" && (!tok || tok === "insufficient_margin") && /insufficient \S+ to (?:sell|rest a sell)/.test(String(err == null ? "" : err));
}
/* 拒單原文 → { kind, … }:lib 的 token 先認;lib/order_paper.py 比對英文原文是權宜(之後 order_errors[] 有 code 欄位就改認 code)。比不到回 null。
   row = 那一列(有的話):模擬帳戶台股現金不夠要看路由與標的(trPaperTwCashRow) */
function trOrderErrParse(err, row) {
  const tok = trErrToken(err), e = String(err == null ? "" : err);
  if (trPaperSellRow(tok, err, row)) return { kind: "paperSell" };   // 先認:舊 lib 的賣單也帶 insufficient_margin
  if (trPaperTwCashRow(tok, err, row)) return { kind: "paperCash" };
  if (tok) return { kind: tok };
  const m = /gross notional (\d+(?:\.\d+)?) exceeds (\d+(?:\.\d+)?)× paper equity (\d+(?:\.\d+)?)/.exec(e);
  if (m) return { kind: "paperLev", gross: +m[1], x: m[2], cap: +m[2] * +m[3] };
  return /paper account equity would be <= 0/.test(e) ? { kind: "paperBroke" } : null;
}
/* ── 保證金不夠的槓桿提示(designer leverage-hint-2026-12-02 SPEC §3;同網頁 pfLevMarginRow／pfLevFact／pfLevFoot)── */
// 句 4(金額合計是淨值 N 倍)的門檻:部位頁合計列底下與配置頁共用;網頁 LEV_HINT_MIN 同值(tests/check_web_desktop_parity.js)
const TR_LEV_HINT_MIN = 2;
// 合約列:不帶 @spot、不是台股代號、不是台指期。沒有標的分不出來,不算
function trLevContractSym(sym) {
  const raw = String(sym == null ? "" : sym).trim();
  if (!raw || /@spot$/i.test(raw)) return false;
  const s = raw.replace(/-/g, "").toUpperCase();
  return !/^\d{4,6}[A-Z]?(?:\.TWO?)?$/.test(s) && !/^(?:TXF|MXF|TMF)/.test(s);
}
// 句 1 的條件:保證金不夠、那一列的交易所是加密所(trVenueKind,含 Bitunix)、合約列。不看 leg、不看倍數(舊事件不因後來改金額換句)
function trLevMarginRow(p, row) {
  return !!p && p.kind === "insufficient_margin" && !!row && typeof row === "object" && trVenueKind(row.exchange) === "crypto" && trLevContractSym(row.symbol);
}
/* 句 4 出不出:口徑乾淨(只綁一家而且是加密所、算進分子的列都有狀態且全是合約)且倍數 ≥ 門檻。
   ids = trVenueIds、rows = 算進分子的列 [{ market, sym }](market 是機器回報的 swap|spot,沒有狀態是 null)、mult = 畫面上的倍數(null = 讀不到)。
   比的是畫出來的兩位小數:畫面寫 2.00 就出。回 { x, venue } 或 null */
function trLevFact(ids, rows, mult) {
  if (!Array.isArray(ids) || ids.length !== 1 || trVenueKind(ids[0]) !== "crypto" || !rows.length) return null;
  const swapOnly = rows.every((r) => typeof r.market === "string" && r.market !== "spot" && !/@spot$/i.test(String(r.sym || "")));
  if (!swapOnly || typeof mult !== "number" || !isFinite(mult) || Math.round(mult * 100) < TR_LEV_HINT_MIN * 100) return null;
  return { x: mult, venue: trVenueLabel(ids[0], true) };
}
// trLevFact 的現況版:分子的列照 trEquityMult 對加密所的取法(口數列、台幣列不算),states 照呼叫端那一頁
function trLevFactNow(amounts, states, mult) {
  const rows = Object.keys(amounts || {}).filter((n) => Number(amounts[n]) > 0 && trZoneOf(n) !== TR_ZONE_LOTS && trZoneOf(n) !== TR_TXF_CCY).map((n) => {
    const s = (states || {})[n], x = TR.list.find((y) => y.name === n) || {};
    return { market: s && typeof s.market === "string" ? s.market : null, sym: (s && s.symbol) || x.symbol || "" };
  });
  return trLevFact(trVenueIds(trReport()), rows, mult);
}
function trLevFactText(f) { return t("tr.lev.fact", { x: trMultFmt(f.x), venue: f.venue }); }
// 合計列底下那一段(§3.3):lines = 部位表掛著的拒單 [{ lev, loud }]。沒有保證金進場列 → null;有 → 句 4(fact 有值時)＋句 5,任一列紅整段紅
function trLevFoot(lines, fact) {
  const lev = lines.filter((l) => !!l && l.lev === true);
  if (!lev.length) return null;
  const texts = fact ? [trLevFactText(fact)] : [];
  texts.push(t("tr.lev.fix"));
  return { err: lev.some((l) => l.loud === true), texts };
}
/* trExecState 的 "dead" 分兩種(§7):監督者被叫去跑(wanted)卻沒在跑 = 異常("died");否則 = 你還沒按啟動("off")。
   舊狀態檔沒有 wanted、雲端沒有 daemon 區塊 → 都當成正常那一種(寧可少叫一次) */
function trDeadKind(report) {
  const sup = report && report.daemon && report.daemon.reconciler;
  return sup && sup.wanted === true ? "died" : "off";
}
/* 這個標的是不是按**口數**算的(群益 / futures_contracts)。判斷逐字照機器端 lib/portfolio.py:1080-1081:
   target 的 asset_spec.type === "futures_contracts",或 target / actual 任一邊的 exchange 是 capital。
   兩邊都吃是因為快照的 target 與 actual 各自帶 exchange(_write_reconcile_snapshot 寫的是 full_target)。
   **不可以拿「沒有 gate」當口數訊號**(稽核 B0 複查):lib/portfolio.py:1119 是「兩側門檻都等於 flat(預設 10)就不寫 gates」,
   而那是一般加密標的的**常態**——用 !gs 會把每一條加密列都當成口數列。 */
function trIsLot(last, sym) {
  const pick = (o) => { if (!o || typeof o !== "object") return null; const k = Object.keys(o).find((x) => trCanonKey(x) === sym); return k == null ? null : o[k]; };
  const t = pick(last && last.target), a = pick(last && last.actual);
  const spec = t && typeof t === "object" ? t.asset_spec : null;
  return (spec && typeof spec === "object" && spec.type === "futures_contracts")
    || (t && typeof t === "object" && t.exchange === "capital") || (a && typeof a === "object" && a.exchange === "capital");
}
/* 第一次讀帳還沒回來:沒有對帳快照、綁定的交易所也都還沒有任何讀帳結果(成功或失敗都算讀到)。這時「實際」是不知道,不是 0 */
function trFirstReadPending(r) { return !r.last_reconcile && !trVenueIds(r).some((id) => !!trLiveEntry(r, id)); }
/* 部位還沒讀到:第一次讀帳前,或有一家正在等送單後的快照(永豐 SnapshotLag,trPosPending;同部位表 posPend、網頁 pfCatchUnread)。
   那段時間 trLivePositions 跳過這家,帳上會被當成 0:補齊會列出整筆、預選補齊,機器送的卻是快照跟上後的差額(稽核 release-0160-e 必修 1) */
function trPosUnread(r) { return trFirstReadPending(r) || trVenueIds(r).some((id) => trPosPending(trLiveEntry(r, id))); }
/* 讀帳失敗(不是等快照)的那一家:帳本還在也算——讀部位失敗的那一輪對帳器不下單,列出來的單不會照樣送(spec 0162 a-start-catch §3)。
   不算的:對帳快照比這次讀帳新(對帳器剛讀成功才會寫);台灣期貨商等開盤、重試登入,而且帳本還在。只給啟動框用;部位表、差額照舊。沒有 = null */
function trPosErrId(r) {
  const last = r.last_reconcile, book = r.self_ledger === true && !!last && !!last.ledger && typeof last.ledger === "object";
  if (last && (trMs(last.ts) || 0) > (trMs(r.account && r.account.read_at) || 0)) return null;
  return trVenueIds(r).find((id) => { const e = trLiveEntry(r, id); return !!e && e.ok === false && !trPosPending(e) && !(book && trWaitOpenId(r, id)); }) || null;
}
function trWaitOpenId(r, id) { const w = trVenueWait(r, id); return w === "wait" || w === "retry"; }
// 啟動框的部位未知:還沒讀到、等快照、讀帳失敗。兩家都綁時有一家未知就整個不知道(補齊的 resume 整台一起動)
function trPosUnknown(r) { return trPosUnread(r) || !!trPosErrId(r); }
/* 拒單要掛哪幾筆:`order_errors` 是「最近 5 筆下單失敗」,機器端**從來不清**(lib/portfolio._record_order_error 只 append),
   照最新那一筆畫 = 把歷史當現況(Wei 在 Electron 44 實機看到 22:26 那句掛在已經改好的表下面)。規則:只掛標的現在**仍欠著一張會觸發下單的差額**的;
   改了金額或補成交 → 差額進門檻內 → 那筆是歷史(總覽事件照舊逐筆列) */
/* 台灣期貨那條腿的代號 → 列用的家族代號(群益平倉的 TM2610、統一的 TXFJ6 / MXFJ6)。"*" = 整台機器,原樣 */
function trTwFutCanon(sym) { const s = trCanonSym(String(sym || "")); if (s === "*") return s; const m = /^(TXF|MXF|TMF)/.exec(s); return m ? m[1] : trCapitalCanon(s); }
/* 市場小標:台指期 = 期貨、台股代號 = 現貨(券商現股沒有永續);其餘才看 @spot／market 分現貨與合約。
   runtime 對沒宣告 MARKET 的策略一律回 swap,台股、台指期也是——不能只看那一個值。fut = 呼叫端已知是口數列。
   合約代碼只認完整形狀:trCapitalCanon 的前綴比對會把 TX 開頭的加密幣也當台指期 */
const TR_TWFUT_RE = /^(?:(?:TXF|MXF|TMF)(?:[A-Z]\d)?(?:R1)?|(?:MTX|TX|TM)\d{4})$/;
function trMktKey(sym, spot, fut) {
  const s = trCanonSym(String(sym || "").trim().replace(/@spot$/i, ""));
  if (fut || TR_TWFUT_RE.test(s)) return "tr.mkt.fut";
  if (TR_TWSTOCK_RE.test(s)) return "tr.mkt.spot";
  return spot || /@spot$/i.test(String(sym || "")) ? "tr.mkt.spot" : "tr.mkt.swap";
}
/* 下單紀錄、失敗紀錄的一列是哪個帳戶的。帳戶視圖裡的都是它的;沒寫交易所、寫「*」(整台)的,只連著一個帳戶時就是它,兩個以上回 null */
function trRowAcct(r, o) {
  if (r && r.__acct) return r.__acct;
  const x = o.account || o.exchange; if (x && x !== "*") return String(x);
  const on = trMulti(r) ? trAcctList(r).filter((a) => a.bound !== false).map((a) => a.id) : trVenueIds(r);
  return on.length === 1 ? on[0] : null;
}
/* 每個還欠著單的標的各掛它最新的一筆(同網頁 pfLiveOrderErrs;兩檔同時被拒兩列都要看得到)。回 Map(列 key → 那一筆)。
   close-all(全部平倉沒做成,trIsCloseAll)例外:只在沒在跑時掛——按了啟動那口部位就歸對帳器管——而且該列實際不是 0;
   "*"(整台機器,呼叫端畫在表底)只認台灣期貨券商那筆、看還有沒有台指期部位。ctx = { open: Set(實際不是 0 的列), twOpen, running, orders, report };缺 = close-all 一律不掛 */
function trLiveOrderErrs(errs, pending, ctx) {
  const out = new Map();
  if (!Array.isArray(errs)) return out;
  const pendSet = pending || new Set();
  /* 之後同一個標的已經有成交的單:那一筆失敗已經過去了,不再掛(Windows e2e 10-14:成功下單、平倉之後還掛著「上次下單失敗」)。
     orders = 報告的下單紀錄;有任何一條腿 executed_qty > 0 才算成交。
     同一個帳戶的才算,有一邊認不出是誰(trRowAcct)就留著:寧可留著,不錯收;重複被拒時機器只更新 last_at,失敗的時間要看它 */
  const last = (e) => trMs(e.last_at || e.ts) || 0, who = (o) => trRowAcct(ctx && ctx.report, o);
  const okAt = {}, okTw = {};   // okTw:每家台灣期貨各商品最近一次成交——整家沒平成那筆("*")之後,還開著的每個商品都成交過,才是過去的事
  (ctx && Array.isArray(ctx.orders) ? ctx.orders : []).forEach((o) => {
    if (!o || typeof o !== "object" || !o.symbol || !(Array.isArray(o.legs) && o.legs.some((l) => l && Number(l.executed_qty) > 0))) return;
    const tw = trTwFutVenue(o.exchange), k = tw ? trTwFutCanon(o.symbol) : trCanonKey(o.symbol), at = trMs(o.ts) || 0;
    const a = who(o); if (a) okAt[a + "|" + k] = Math.max(okAt[a + "|" + k] || 0, at);
    if (tw) { const m = okTw[o.exchange] || (okTw[o.exchange] = {}); if (at > (m[k] || 0)) m[k] = at; }
  });
  const twDone = (id, ts) => { const left = [...ctx.open].map(trTwFutCanon).filter((k) => /^(?:TXF|MXF|TMF)$/.test(k)), m = okTw[id] || {}; return left.length > 0 && left.every((k) => (m[k] || 0) > ts); };
  const filled = (e, k) => { const a = who(e); return a ? okAt[a + "|" + k] || 0 : 0; };
  errs.forEach((e) => {
    if (!e || typeof e !== "object" || e.released === true || trCloseResumed(e)) return;   // 已解除的停車單(lib/portfolio.mark_park_released)不是現況
    const put = (key) => { const prev = out.get(key); if (!prev || last(e) >= last(prev)) out.set(key, e); };
    /* 整個帳戶的那幾種:每一種各一行、畫在表底,不佔 "*"(整家沒平成)那一格。讀回來機器會標 released;
       自己平掉的紀錄壞了沒有解除這回事:帳本裡還有部位才算數(出場才可能平錯) */
    if (e.symbol === "*" && trBookLevel(e.kind, e) !== null) { if (e.kind !== "hand_close_broken" || (ctx && ctx.open.size)) put("*" + e.kind + "|" + (e.account || e.exchange || "")); return; }
    // 帳本那三種看帳戶上還有沒有部位:帳本已經是 0,要用戶自己去平的是帳戶裡那一份
    const held = (key) => !!(ctx && ctx.held && ctx.held.has(key));
    const closeAll = trIsCloseAll(e.error), tw = trTwFutVenue(e.exchange);
    let k = tw && (closeAll || e.exchange !== "capital") ? trTwFutCanon(e.symbol) : trCanonKey(e.symbol);
    // 一列講好幾個商品(「MXF,TMF」):掛在第一個還開著的那一列
    if (closeAll && ctx && String(e.symbol).indexOf(",") > 0) { const ks = String(e.symbol).split(",").map(tw ? trTwFutCanon : trCanonKey); k = ks.find((x) => ctx.open.has(x)) || ks[0]; }
    // 全部平倉寫的那列前面也有 close-all:,一樣看帳戶。之後的成交不收:剩下幾口平掉不等於那一筆成交了,等機器標 released
    if (e.kind === "close_seen_filled") { if (held(k)) put(k); return; }
    if (closeAll) {
      if (!ctx || ctx.running) return;
      if (k === "*" ? !(tw && ctx.twOpen) : !ctx.open.has(k) && !(e.kind === "close_book_unclear" && held(k))) return;
    } else if (e.kind === "position_left_open" ? !held(k) : !pendSet.has(k)) return;
    if (k === "*" && closeAll ? twDone(e.exchange, last(e)) : filled(e, k) > last(e)) return;
    put(k);
  });
  return out;
}
/* 下單結果不明在事件列:同一張單(park_id,全部平倉那種 inflight_id)只畫一列(designer v034 UX P2-1)——
   解除了就畫那一列 P3(時間用 released_at),還沒解除畫最新那列;manual 停車沒解除前不畫(同一刻的 HALT 已講,
   只掛部位表那句)。沒有 id 的舊列、其他列照原樣。回 [{ e, ms }] */
function trUnconfirmedRows(errs) {
  const out = [], groups = new Map();
  (Array.isArray(errs) ? errs : []).forEach((e) => {
    if (!e || typeof e !== "object") return;
    const id = e.kind === "order_unconfirmed" ? (e.park_id || (e.inflight_id ? "i:" + e.inflight_id : null)) : null;
    if (!id) {
      out.push({ e, ms: trMs(e.ts) });
      return;
    }
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(e);
  });
  groups.forEach((list) => {
    const rel = list.filter((e) => e.released === true);
    if (rel.length) {
      const e = rel.reduce((a, b) => ((trMs(b.released_at) || 0) >= (trMs(a.released_at) || 0) ? b : a));
      // the close-all row says what to do next; prefer it over the plain one when both were released
      const pick = rel.find((x) => x.close_all === true) || e;
      out.push({ e: pick, ms: trMs(pick.released_at) || trMs(pick.ts) });
      return;
    }
    const e = list.reduce((a, b) => ((trMs(b.ts) || 0) >= (trMs(a.ts) || 0) ? b : a));
    if (e.manual === true && e.stuck !== true) return;
    out.push({ e, ms: trMs(e.ts) });
  });
  return out;
}
/* 列下面那一句(白話不帶標的:它就掛在那個標的的列下面;同網頁 pfOrderErrPlain / pfOrderErrRaw)。認得的原因 = 在地化句去掉開頭的標的;
   認不得 = 原文拿掉機器端的分類前綴、截 200 */
function trOrderErrRaw(err) { return String(err == null ? "" : err).replace(/^(?:\s*\[order_reject:[a-z_]+\]\s*|close-all: )+/, "").slice(0, 200); }
/* 掛出來的那一筆用紅字現在式、還是灰字「上次」(帶時間)。紅字要三件都成立(0.0.3 實機:兩天前那筆 110,000 一按啟動就變紅):
   ① 對帳器在跑(或重開沒停住);
   ② 它是**最近一輪對帳**的失敗——lib/portfolio 每一輪先寫 last_reconcile.json 再下單、持續失敗每輪都會再記一筆,
      所以這一輪的失敗 ts ≥ 快照 ts;比快照舊 = 之後又對帳過一輪、沒再失敗在它上面;
   ③ 不是在這個視角這次按「啟動下單」之前發生的(按下到第一輪對帳之間,上一段的失敗還是「最近一輪」那筆)。
   時間讀不出來(舊檔 / 壞欄位)就不降:失敗不能被講小 */
function trErrLoud(e, headState, startAt, lastRec) {
  if (headState !== "running" && headState !== "unconfirmed" || trBookRow(e)) return false;   // 帳本那幾種顏色看 trBookRow 的 red
  const em = trMs(e && e.ts), lm = trMs(lastRec && lastRec.ts);
  if (em == null) return true;
  if (lm != null && em < lm) return false;
  return !(startAt && em < startAt);
}
/* 「上次下單失敗」前面的時間(同雲端 pfErrStamp):HH:mm;逾 24 小時帶日期 MM/DD HH:mm——對帳器掛掉的失敗多半已經隔天,
   沒有日期的話 22:26 讀起來像今天。解不了回 null(那一行就不帶時間) */
function trErrStamp(ts, nowMs) {
  const ms = trMs(ts);
  if (ms == null) return null;
  // 跨日就帶日期(看日曆日,不是 24 小時):昨晚 21:40 在今早看只寫「21:40」會讀成今天(QA 0159 #2)
  const d = new Date(ms), p = (n) => String(n).padStart(2, "0"), hm = p(d.getHours()) + ":" + p(d.getMinutes());
  return d.toDateString() !== new Date(nowMs).toDateString() ? p(d.getMonth() + 1) + "/" + p(d.getDate()) + " " + hm : hm;
}
/* 機器拒絕的格式 `CODE: 「資料夾名」中文句`(runtime command_listener 的 TYPE_B;同綁定錯誤的代碼慣例)→ { code, name }。
   \u300c / \u300d = 「 」。認不得回 null */
const TR_REJECT_CODE_RE = /^(?:[A-Za-z]*Error:\s*)?([A-Z][A-Z0-9_]+): \u300c([A-Za-z0-9_-]{1,64})\u300d/;
// 不點名策略的拒絕:雲端主機正在更新(runtime ws_update.ERR_UPDATE_RUNNING;啟動下單／重啟對帳器都會收到)、整台啟動時錢包壞掉的帳戶暫停寫不進去(runtime _pause_dead_wallets)、讀不到 .env(runtime _routing_block)
const TR_UPDATE_RUNNING_RE = /^(?:[A-Za-z]*Error:\s*)?(UPDATE_RUNNING|PAUSE_NOT_WRITTEN|ENV_UNREADABLE):/;
function trRejectCode(err) {
  const s = String(err == null ? "" : err);
  const un = TR_UPDATE_RUNNING_RE.exec(s); if (un) return { code: un[1], name: null, names: [], market: null, crypto: false, venueSymbol: null };
  const m = TR_REJECT_CODE_RE.exec(s); if (!m) return null;
  // runtime 可能一次點名好幾支(NEEDS_ROUTING:「a」、「b」…):全部收進 names,句子最多列三支
  const names = [m[2]], rest = s.slice(m.index + m[0].length), re = /^\u3001\u300c([A-Za-z0-9_-]{1,64})\u300d/;
  let k = rest, x; while ((x = re.exec(k))) { names.push(x[1]); k = k.slice(x[0].length); }
  const mk = /\u662f(\u53f0\u6307\u671f|\u500b\u80a1\u671f\u8ca8|\u53f0\u80a1)\u7b56\u7565/.exec(rest);   // MARKET_VENUE 反方向:「是台指期／個股期貨／台股策略」
  // VENUE_SYMBOL:「的下單標的 A、B[ 等 7 檔] 在 OKX 沒有可下單的合約／現貨」(runtime _venue_symbol_refusal 最多列五檔;N 是全部幾檔)
  const vs = m[1] === "VENUE_SYMBOL" ? /^\u7684\u4e0b\u55ae\u6a19\u7684 (\S+?)(?: \u7b49 (\d+) \u6a94)? \u5728 (\S+) \u6c92\u6709\u53ef\u4e0b\u55ae\u7684(\u5408\u7d04|\u73fe\u8ca8)\u3002/.exec(rest) : null;
  return { code: m[1], name: m[2], names, market: mk ? mk[1] : null, crypto: /\u52a0\u5bc6\u8ca8\u5e63\u4ea4\u6613\u6240/.test(rest), sinopac: /\u6c38\u8c50\u671f\u8ca8\u53ea\u80fd\u4e0b\u53f0\u6307\u671f/.test(rest),   // NOT_TXF 原句寫「永豐期貨只能下台指期」就寫永豐
    venueSymbol: vs ? { syms: vs[1].split("\u3001"), total: vs[2] ? Number(vs[2]) : null, venue: vs[3], spot: vs[4] === "\u73fe\u8ca8" } : null };
}
// 其餘拒絕照原文放進「沒有接受這個指令(…)」:去掉 Python 的例外名與開頭的代碼(同 trAskAccount、網頁)
function trRejectText(err) {
  const s = String(err == null ? "" : err).replace(/^(?:[A-Za-z]*Error: )?(?:[A-Z][A-Z0-9_]+: )?/, "");
  // 檔案被鎖(Windows 防毒／備份／索引開著)那一類:講成人話,不把 WinError 與完整路徑丟給用戶(Windows e2e 10-14)
  if (/\[WinError (5|32|33)\]|Access is denied|PermissionError|EACCES|EBUSY|being used by another process/i.test(s)) return t("tr.err.fileLocked");
  // 路徑一律遮掉:引號包住的(Windows 磁碟機、絕對路徑、~/)、沒引號的 C:\…、~/…、/Users /home /opt /tmp /var /private /Library /Volumes /Applications 開頭的
  return s.replace(/'(?:[A-Za-z]:\\|\/|~\/)[^']*'/g, "…").replace(/"(?:[A-Za-z]:\\|\/|~\/)[^"]*"/g, "…")
    .replace(/(?:[A-Za-z]:\\[^\s,;)'"]+|~\/[^\s,;)'"]+|\/(?:Users|home|opt|tmp|var|private|Library|Volumes|Applications)\/[^\s,;)'"]+)/g, "…");
}
/* 部位表點策略名的落點(spec-0.1.12-pf-strategy-link §2):Type C 的進出場紀錄只有一句叫人去看回測數據,直接落那裡。
   沒有回測退程式碼、時光機退回測數據,由 rpTab / verShowTab 自己處理 */
function trStratTab(x) { return x && x.portfolio ? "bt" : "tr"; }
/* ── 存金額的確認框(canon design-system › Components「確認 modal(存金額與下單)」;spec tw-holdings-a1-save-preview §1-3、§7)──
   框上只判斷一件事:按下去會不會送單(trCfFiring)。會送 = 「儲存並下單」+ 模擬／真錢記號 + 下一輪要送的單;
   不送 = 「儲存金額」+ 目標有變的標的「原 → 新」。表只列會變的,時間只在表頭講一次。
   新策略(草稿)沒有 live 訊號:拿機器回報的回測最後一期(r.backtest_previews,runtime portfolio_reporter.backtest_previews)當它的訊號;
   已存的照 live(r.states),沒有 live 的也退回預覽。都沒有 = 算不出,這支不進表,表下一句講是哪一支、為什麼。 */
// 暫停中(HALT)一律走「儲存金額」框、不列單(§7-2):暫停語意改成完全凍結另案處理,上線前沿用 tr.saveWarnHalted 那句
// 剛按啟動(HALT 馬上要解除)算會送單:框寫「儲存並下單」,不照暫停中的「儲存金額」
/* 策略組合看的那個帳戶的狀態(標題旁的記號、存金額框、草稿列):多帳戶時換成帳戶視圖,別的帳戶在跑不算它在跑;
   單帳戶、回報還沒帶到這個帳戶(剛新增)照整機。pending 用 trPendHere(這一份的 report) */
function trPoSt(S) {
  const r = S.st && S.st.report, id = r && !r.__acct && typeof trPoAcct === "function" ? trPoAcct(r) : null, v = id ? trAcctLens(r, id) : null;
  return v ? Object.assign({}, S.st, { report: v }) : S.st;
}
function trCfFiring(st, pending) { return trMayFire(st, pending) && (trExecState(st) !== "halted" || trStartPending(pending)); }
// 一支策略撐的標的(部位表的 key):訊號／預覽的權重或 SYMBOL,沒有就退清單的 UNIVERSE／SYMBOL;判不出回 null
function trCfSymsOf(n, s, contracts) {
  // 模擬交易的台股不管 MARKET 一律現股(同 trClientTargets、lib/portfolio._paper_tw_market)
  const x = TR.list.find((y) => y.name === n) || {}, spot = ((s && s.market) || x.market) === "spot", paper = trPaperOf(n);
  const key = (k) => { const c = trCanonSym(k); return c + (spot || trTwCash(c, paper) ? "@spot" : ""); };
  if (s && s.weights && typeof s.weights === "object") return Object.keys(s.weights).map(key);
  const sym = (s && s.symbol) || (!x.portfolio && x.symbol);
  if (sym) return [key(trEffSym(n, sym, contracts))];
  return Array.isArray(x.universe) && x.universe.length ? x.universe.map(key) : null;
}
// 這一刻存金額會不會送單(看的那個帳戶)。標題旁的記號、草稿列與金額表的重畫簽章共用
function trPoFires() { const st = trPoSt(TR), r = st && st.report; return trCfFiring(st, trPendHere(r)) && trHasAccount(r || {}); }
/* 存了這支,下單程式會不會替它送單:在跑(不是暫停中)、有連交易所、它至少有一個標的這家下得了;標的判不出算會。
   草稿列「存了就會下單」與存金額框的標題(金額有變的那支會下單就寫「儲存並下單」)共用這一條 */
function trCfWillOrder(n, s, contracts) {
  if (!trPoFires()) return false;
  const syms = trCfSymsOf(n, s, contracts), r = trReport() || {}, vk = trSavedKinds(TR_AS_SAVED ? [n] : [], r)[0];
  if (!syms) return !trUsNoAuto(r, null, [n]);
  return syms.some((k) => trTradesSym(vk, k) && !trUsNoAuto(r, k, [n]));
}
/* ── 會下單的列(spec display-ccy-consistency §4.1;同網頁 pfOrderAmounts 單帳戶那一支)──
   合計與啟動框的支數只算會下單的列,每支照它自己的路由判、不看排第一的那家。順序寫死,命中就停:
   ① 外匯與不能自動下單的美股不算 ② 一家都沒綁 = 只看訊號,算 ③ 有綁、這支沒路由不算 ④ 路由那家交易它任一標的就算,標的判不出也算。
   路由:TR_AS_SAVED(配置表、會先存金額的啟動框)照存檔後的 trSavedRoute;否則照對帳器讀 config.exchanges[n],
   沒有這個 key 或值是空字串都算沒路由(lib/portfolio:exchanges.get(name) 空就不交易),整個沒有 exchanges(舊 runtime)才退回 trSavedRoute */
function trNoAutoRow(n, r) {
  if (trFxOnly(r, n)) return true;
  const st = ((r && r.states) || {})[n] || {}, x = TR.list.find((y) => y.name === n) || {}, tc = trTypeC(st, n);
  return tc || x.portfolio === true ? trUsNoAuto(r, null, [n]) && (!tc || tc.keys.every((k) => trUsNoAuto(r, k, [n]))) : trUsNoAuto(r, st.symbol || x.symbol || null, [n]);
}
function trNoneBound(r) { const sr = TR_AS_SAVED ? trSaveRouting(r) : null; return (sr ? sr.bound.length : trVenueIds(r).length) === 0; }
function trRouteOf(n, r) {
  const ex = r && r.config && r.config.exchanges;
  if (TR_AS_SAVED || !ex || typeof ex !== "object") return trSavedRoute(n, r);
  return Object.prototype.hasOwnProperty.call(ex, n) && typeof ex[n] === "string" ? ex[n] : "";
}
// 路由那家(venueId)交不交易這支的任一標的;標的判不出算交易
function trTradesRow(n, r, venueId) {
  const syms = trCfSymsOf(n, ((r && r.states) || {})[n] || {}, trContracts()), vk = trVenueKind(venueId);
  return !syms || syms.some((k) => trTradesSym(vk, k) && !trUsNoAuto(r, k, [n]));
}
function trWillOrder(n, r) {
  if (trNoAutoRow(n, r)) return false;
  if (trNoneBound(r)) return true;
  const v = trRouteOf(n, r);
  return !!v && trTradesRow(n, r, v);
}
// 回 amounts 同 key,不會下單的列歸 0
function trOrderAmounts(amounts) {
  const r = trReport() || {}, out = {};
  Object.keys(amounts || {}).forEach((n) => { const a = Number(amounts[n]) || 0; out[n] = a > 0 && trWillOrder(n, r) ? a : 0; });
  return out;
}
/* 配置表的「不能自動下單」小標(§4.4):第 ④ 條判成不交易時回路由那家的 id。沒綁、第 ① 條(另有自己的小標)、沒路由(啟動鈕已講要先存一次)都不掛 */
function trNotTradedBy(n) {
  const r = trReport() || {};
  if (trNoAutoRow(n, r) || trNoneBound(r)) return null;
  const v = trRouteOf(n, r);
  return v && !trTradesRow(n, r, v) ? v : null;
}
// 沿用金額那一框(trReuseTotals)算進合計與清單的列:照存檔後的路由(同網頁 pfFlowPlan)
function trReuseGoes(n, r) { return trAsSaved(() => trWillOrder(n, r)); }
// 這台主機會回報所有回測過的策略的預覽嗎(runtime 1.1.134 起帶 backtest_previews):沒有 = 舊主機,草稿永遠等不到,不等
function trPvHost(r) { return !!r && !!r.backtest_previews && typeof r.backtest_previews === "object" && !Array.isArray(r.backtest_previews); }
/* 一支策略的預覽 → 狀態形狀(trClientTargets 吃的那種)+ 換算股數用的收盤價。舊主機只有 r.previews(投資組合、已存、最新那根) */
function trPvOf(r, n) {
  const src = trPvHost(r) ? r.backtest_previews : r && r.previews && typeof r.previews === "object" ? r.previews : {};
  const p = Object.prototype.hasOwnProperty.call(src, n) ? src[n] : null;
  if (!p || typeof p !== "object") return null;
  const at = typeof p.bar_at === "number" && isFinite(p.bar_at) ? p.bar_at : null, base = { raw_closes: p.raw_closes && typeof p.raw_closes === "object" && !Array.isArray(p.raw_closes) ? p.raw_closes : null, market: p.market, bar_at: at, bar_date: typeof p.bar_date === "string" && /^\d{4}-\d\d-\d\d$/.test(p.bar_date) ? p.bar_date : null, daily_close: p.daily_tw === true || p.daily_us === true, latest: trPvHost(r) ? p.latest === true : true };   // 舊主機的 previews 本來就只送最新那根;新主機沒寫 latest = 判不出,當不是最新
  if (p.weights && typeof p.weights === "object" && !Array.isArray(p.weights)) {
    const closes = p.closes && typeof p.closes === "object" && !Array.isArray(p.closes) ? p.closes : {};
    return Object.assign(base, { type: "portfolio", weights: p.weights, closes });
  }
  if (typeof p.symbol === "string" && p.symbol && typeof p.position === "number" && isFinite(p.position))
    return Object.assign(base, { symbol: p.symbol, position: p.position, close: typeof p.close === "number" && isFinite(p.close) && p.close > 0 ? p.close : null });
  return null;
}
// 數量(加密顆數):千以上取整、1 以上最多 4 位小數、1 以下 4 位有效數字;尾端的 0 拿掉
function trQtyFmt(v) {
  const a = Math.abs(v);
  if (!(a > 0) || !isFinite(a)) return "0";
  if (a >= 1000) return Math.round(a).toLocaleString("en-US");
  const s = a >= 1 ? a.toFixed(4) : a.toPrecision(4);
  return s.indexOf(".") >= 0 ? s.replace(/0+$/, "").replace(/\.$/, "") : s;
}
// 異常停止那一句要加重的那一段:用 tr.diedLead 本身定位,不靠分隔字(句子改標點時分隔字會不見)
function trDiedCut(full, lead) { return lead && full.startsWith(lead) ? lead.length : -1; }
/* ── 一台多個交易所帳戶(spec desktop-multi-account-2026-12-17 F 批;參照面 = 網頁工作頁)──
   id 規則、清單、狀態詞照網頁 PF_ACCT_*／pfAcctListOf／pfAcctState 逐條搬;tests/check_web_desktop_parity.js 兩邊餵同一組回報比結果 */
const TR_ACCT_SCOPED_RE = /^([a-z0-9]{2,20})__a([0-9]{1,3})$/;
const TR_ACCT_ID_RE = /^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/;
const TR_ACCT_KEPT_SRC = ["web"];   // = 機器 _ACCOUNT_PAUSE_KEPT(runtime 1.1.200 起):整機啟動留著的帳戶暫停;account_added 另看 trAcctWholeLifts
const TR_ACCT_MAX = 5;                                // = runtime MAX_ACCOUNTS(機器自己再擋 ACCOUNT_LIMIT)
// 多帳戶 = 回報的 trade_accounts 是非空陣列,或設定有 allocations(回報晚到時不閃回單帳戶)。= 網頁 pfMultiRaw
function trMulti(r) {
  if (!r) return false;
  if (Array.isArray(r.trade_accounts) && r.trade_accounts.length) return true;
  const al = (r.config || {}).allocations;
  return !!al && typeof al === "object" && Object.keys(al).length > 0;
}
function trAcctVenue(id) { const m = TR_ACCT_SCOPED_RE.exec(String(id || "")); return m ? m[1] : id; }
function trAcctSeq(id) { const m = TR_ACCT_SCOPED_RE.exec(String(id || "")); return m ? Number(m[2]) : 0; }
// 名稱照 api accounts.clean_name:去控制、格式、代理、私用、行與段分隔字元,空白摺成一格,截 20 字,去頭尾(= 網頁 pfAcctNameClean)
function trAcctNameClean(raw) {
  if (typeof raw !== "string") return "";
  const kept = Array.from(raw).filter((c) => !/[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Zl}\p{Zp}]/u.test(c)).join("");
  return Array.from(kept.split(/\s+/).filter(Boolean).join(" ")).slice(0, 20).join("").trim();
}
/* 清單:回報的 trade_accounts;還沒帶(晚到)時從 allocations 的帳戶 id 推(derived,狀態不知道)。原本那個帳戶第一,其餘照序號。
   label(id) = 沒取名時的顯示名(交易所名);沒給就用 id。單帳戶回 [] */
function trAcctList(r, label) {
  if (!trMulti(r)) return [];
  const lab = typeof label === "function" ? label : (v) => v, ta = Array.isArray(r.trade_accounts) ? r.trade_accounts : null;
  let list;
  if (ta) list = ta.filter((a) => a && TR_ACCT_ID_RE.test(String(a.id || ""))).map((a) => Object.assign({}, a, { venue: trAcctVenue(a.id), name: trAcctNameClean(a.name) }));
  else {
    const al = (r.config || {}).allocations, ids = {};
    if (al && typeof al === "object") Object.keys(al).forEach((s) => Object.keys(al[s] || {}).forEach((id) => { if (TR_ACCT_ID_RE.test(id)) ids[id] = 1; }));
    list = Object.keys(ids).map((id) => ({ id, venue: trAcctVenue(id), name: "", derived: true }));
  }
  return trAcctFillNames(list.sort((a, b) => trAcctSeq(a.id) - trAcctSeq(b.id) || (a.id < b.id ? -1 : 1)), lab);
}
/* 沒取名的補預設名:交易所名;被取走了就用沒用掉的最小數字「OKX 2」(設計稽核 §3.7;= 網頁 pfAcctFillNames)。
   回報把沒取名的也寫成交易所名時,第一個留著、其餘照沒取名算 */
function trAcctFillNames(list, lab) {
  const low = (s) => String(s).toLowerCase(), used = new Set(), taken = new Set(list.map((a) => low(a.name)).filter(Boolean));
  list.forEach((a) => {
    const base = lab(a.venue), keep = a.name && !(low(a.name) === low(base) && used.has(low(base)));
    if (!keep) { let n = 1; while (taken.has(low(n > 1 ? base + " " + n : base))) n++; a.name = n > 1 ? base + " " + n : base; taken.add(low(a.name)); }
    used.add(low(a.name));
  });
  return list;
}
// 新增帳戶的預設名:同一條規則;單帳戶主機(清單是空的)照已綁的那幾家
function trAcctDefaultName(r, venue) {
  const lab = (v) => trVenueLabel(v, true), have = trMulti(r) ? trAcctList(r, lab) : trVenueIds(r || {}).map((v) => ({ venue: v, name: lab(v) }));
  return trAcctNameClean(trAcctFillNames(have.concat({ venue, name: "" }), lab).pop().name);
}
// 第二行、選單列尾的交易所名:名字已經是「交易所名」或「交易所名＋數字」就不重複。台灣期貨商的短名也算(舊版存的預設名是「群益」)
function trAcctVenShown(a) {
  const ven = trVenueLabel(a.venue, true) || "", n = String(a.name).toLowerCase();
  const same = [ven].concat(trTwFutVenue(a.venue) ? trReadVenue(a.venue) : []).some((x) => { const v = x.toLowerCase(); return n === v || (n.indexOf(v + " ") === 0 && /^\d+$/.test(n.slice(v.length + 1))); });
  return same ? "" : ven;
}
/* 「全部帳戶」的整機回報、要逐帳戶畫的(部位、資產分組,交易歷史)。清單還沒帶、只有原本那個帳戶、帳戶視圖都不是:照單帳戶的畫法 */
function trAllAccts(r) {
  const l = trMulti(r) && !r.__acct ? trAcctList(r).filter((a) => !a.derived) : [];
  return l.length > 1 || l.some((a) => TR_ACCT_SCOPED_RE.test(a.id));
}
// 帳戶的顯示名(句子裡的「{name}」):清單裡有就用它的,沒有用 label(交易所名)
function trAcctName(r, id, label) { const a = trAcctList(r, label).find((x) => x.id === id); return a ? a.name : (typeof label === "function" ? label(trAcctVenue(id)) : String(id)); }
/* 整機〔啟動下單〕會一起解掉的帳戶暫停(= 機器 _auto_paused;= 網頁 pfAcctWholeLifts):不是用戶按的、沒在問帳本、不是解除標記上的帳戶。
   暫停檔讀不到內容(source、at、reason 全空)機器不解,這裡也不算。
   舊版留下的 account_added(spec multi-account-manage §0 H1):1.1.200 起整機啟動照 USER_PAUSE 的 source 解掉;回報 user／user_paused 兩欄都沒帶 = 更舊的回報,照留著 */
function trAcctWholeLifts(a) {
  const h = (a && a.halt) || {};
  if (!h.halted || a.derived || (typeof h.source !== "string" && h.at == null && h.reason == null)) return false;
  if (h.user === true || h.user_paused === true || TR_ACCT_KEPT_SRC.indexOf(h.source) !== -1) return false;
  if (h.source === "account_added" && !("user" in h) && !("user_paused" in h)) return false;
  if (a.unbind_after_close) return false;
  return !(a.account_guard && a.account_guard.book_hold);
}
/* 新增帳戶到第一次心跳之間(spec multi-account-manage §0 H3;= 網頁 pfAcctState 的 starting／nobeat):綁著、自己沒暫停、整機沒 HALT、
   heartbeat_at 鍵在而值是 null。回 "starting"(開通中)/ "nobeat"(runtime 把 starting 拿掉了:沒有在下單)/ null(不是這個窗口)。
   回報帶 a.starting(1.1.200 起)照它;沒帶(舊回報,新增帳戶都先暫停、沒有這個窗口)當開通中。
   本機(daemon.reconcilers 有這一格)而這支沒在跑:只有 runtime 說 starting、監督者也要它起來(wanted,新增後下一個 tick 才 spawn,稽核 N-1)才算,
   排在 trAcctStateHere 的 down 前面;其餘照現行(別支在跑 = down;整台沒被要求跑 = 不在窗口裡,local_daemon._apply 不 start_soon) */
function trAcctStartKind(r, a) {
  if (!a || a.derived || a.bound === false || !("heartbeat_at" in a) || a.heartbeat_at !== null) return null;
  if ((a.halt && a.halt.halted) || (r && (r.__acct ? r.__mhalt === true : !!(r.halt && r.halt.halted)))) return null;
  const m = r && r.daemon && r.daemon.reconcilers, i = m && typeof m === "object" && !Array.isArray(m) ? m[a.id] : null;
  if (i && typeof i === "object" && i.running === false) return a.starting === true && i.wanted === true ? "starting" : null;
  if (a.starting === true) return "starting";
  return a.starting === false ? "nobeat" : "starting";
}
// 重開停單、回報停了超過 TR_SILENT_MS(= 網頁 PF_SILENT_MS):開通中的帳戶也不知道在不在下單,寫「—」
const TR_SILENT_MS = 15 * 60 * 1000;
function trAcctNoWord(r) {
  const at = r && r.reported_at;
  return !!(r && r.reconciler && r.reconciler.stopped) || (typeof at === "number" && at > 0 && Date.now() - at * 1000 > TR_SILENT_MS);
}
/* 帳戶狀態(由上往下第一條成立就停;= 網頁 pfAcctState):unknown(回報還沒帶)/ confirm(問帳本)/ fail / setup(永豐開通中)/
   idle(剛新增、尚未啟動)/ paused / auto / agent(會被整機啟動解掉的自動暫停,紅點)/ unreach(讀持倉滿 30 分讀不到)/
   starting(新增後還沒有過心跳,開通中)/ nobeat(同上但 runtime 不再等它,沒有在下單、紅點)/ run。starting、nobeat 在「是不是 run」的判斷一律當 run
   永豐兩條用這台電腦自己的開通狀態(sinopac.js;網頁是 blaveSinopac),電腦版的永豐在驗證過才開(spec §1),所以不進 parity 對照 */
function trAcctState(r, a, own) {
  if (!a) return "run";
  if (a.derived) return "unknown";
  const g = a.account_guard;
  if (g && g.book_hold) return "confirm";
  const h = a.halt || {};
  const sc = a.venue === "sinopac" ? (r || {}).sinopac_connect : null;
  if (sc && sc.login_stop && typeof sc.login_stop === "object") return "fail";
  if (a.venue === "sinopac" && typeof trSpWip === "function" && trSpWip(r, "sinopac")) return "setup";
  if (typeof trPresWip === "function" && (trPresWip(r, a.id) || trCapWip(r, a.id))) return "setup";
  if (h.halted && h.source === "account_added") return "idle";
  /* 整機暫停(state/HALT,例如解除連接時掛的):每個帳戶都沒在下單,本來在跑的一律已暫停;帳戶自己有事的(已自動暫停、連接失敗)照寫,
     按整台〔啟動下單〕前才看得到(設計稽核必修 10)。
     own = 只看帳戶自己的(讀帳失敗要不要給〔重新測試〕這類,= 網頁 pfAcctReadBad)。帳戶視圖(trAcctLens)的 halt 已換成帳戶的,整機那一格看 __mhalt */
  const whole = !own && !!r && (r.__acct ? r.__mhalt === true : !!(r.halt && r.halt.halted));
  if (h.halted) return !trAcctWholeLifts(a) ? "paused" : h.source === "agent" || h.source === "desktop-agent" ? "agent" : "auto";
  if (a.bound === false) return "fail";
  if (a.outage && a.outage.long === true) return whole ? "paused" : "unreach";
  // 讀帳還沒有、但不是壞掉(連接中、重試登入、等開盤):只換字和點,其他當運作中。送單後等快照(trPosPending)的照運作中
  const wid = r && r.__acct ? a.venue : a.id, wait = trAcctWait(r, wid, trLiveEntry(r, wid) || a.account);
  if (a.account && a.account.ok === false && !wait && !trPosPending(a.account)) return "fail";
  if (whole) return "paused";
  const sk = trAcctStartKind(r, a);
  if (wait && (own || sk !== "nobeat")) return trAcctNoWord(r) && !own ? "unknown" : wait;
  if (sk) return own ? "run" : trAcctNoWord(r) ? "unknown" : sk;   // own(讀帳出口那種):照網頁只看帳戶自己的,當運作中
  return "run";
}
/* 狀態詞:詞碼 → 字串 key(= 網頁 PF_ACCT_WORD;tests/check_web_desktop_parity.js 逐字比 zh／en);unknown 寫「—」。
   帳戶表、選單列尾、策略組合頂列、設定清單都讀 trAcctRowView 的詞 */
const TR_ACCT_WORD_KEY = { run: "macct.st.run", noamt: "macct.st.noamt", paused: "tr.halted", auto: "macct.st.auto", agent: "tr.ov.evHalt", unreach: "tr.s.notTrading", fail: "cx.failShort", setup: "cap.pending", connecting: "cx.connecting", retry: "sp.st.retry", wait: "tr.wait.st" };
function trAcctWord(w) { return Object.prototype.hasOwnProperty.call(TR_ACCT_WORD_KEY, w) ? t(TR_ACCT_WORD_KEY[w]) : "—"; }
// 帳戶在下單(或照理會下單):運作中,加上新增後還沒心跳的 starting／nobeat(spec multi-account-manage §0 H3 通則:只有字和點不同)
function trAcctRuns(s) { return s === "run" || s === "starting" || s === "nobeat" || TR_ACCT_WAIT.indexOf(s) >= 0; }
/* 本機〔新增帳戶〕出現的三個條件(spec §5.1):api 給這台電腦版 can_add_local === true、回報 caps.accounts >= 1(daemon 握手成立)、
   帳戶數 < TR_ACCT_MAX。apiOk 不是 true(沒欄位、請求失敗)一律不出 */
function trAcctCanAddLocal(r, apiOk) {
  if (apiOk !== true || !r) return false;
  const c = r.caps, n = c && typeof c === "object" && !Array.isArray(c) ? c.accounts : null;
  if (!(typeof n === "number" && Number.isInteger(n) && n >= 1)) return false;
  const count = trMulti(r) ? trAcctList(r).length : trVenueIds(r).length;
  return count < TR_ACCT_MAX;
}
/* 多帳戶整機啟動部分成功(runtime _restart_reconciler):「reconciler restarted; held: <id> <CODE>[; held: <id> <CODE>…]」。
   回 [{ id, code }];不是這一種回 null。CODE 機器只給大寫代碼或 START_FAILED(稽核 desktop-ma-r2 R-P3-a),這裡再篩一次 */
function trHeldPartial(res) {
  const s = res && res.ok && typeof res.result === "string" ? res.result : "";
  if (s.indexOf("reconciler restarted; held: ") !== 0) return null;
  const out = [];
  for (const part of s.slice("reconciler restarted; ".length).split("; ")) {
    const m = /^held: ([a-z0-9_]{2,26}) ([A-Z][A-Z0-9_]+)$/.exec(part);
    if (!m || !TR_ACCT_ID_RE.test(m[1])) return null;
    out.push({ id: m[1], code: m[2] });
  }
  return out.length ? out : null;
}
// 沒起來那個帳戶的句子 key:換合約要先更新(CONTRACT_NEEDS_UPDATE)一句,其他一律「沒有啟動、再按一次」
function trHeldCodeKey(code) { return code === "CONTRACT_NEEDS_UPDATE" || code === "CONTRACT_SWITCH_UNSUPPORTED" ? "macct.heldUpdate" : "macct.heldOther"; }
/* 設定 › 帳戶清單在這台電腦多看一件事(跟網頁不同,網頁沒有每個帳戶的對帳器狀態):daemon.reconcilers 裡這個帳戶的對帳器沒在跑、同一台卻有別的帳戶在跑
   (整機啟動時被 hold 的 CONTRACT_NEEDS_UPDATE、START_FAILED;被擋下的那支 wanted 是 false,不能拿 wanted 判,tests/check_local_accounts_add.py H 段量形狀),
   而 trAcctState 判成運作中 → "down"(沒有在下單,紅點)。整台都沒在跑由頁首講;沒有 reconcilers(雲端、單帳戶、舊 daemon)照 trAcctState */
function trAcctStateHere(r, a, own) {
  const s = trAcctState(r, a, own);
  if (!a || (s !== "run" && TR_ACCT_WAIT.indexOf(s) < 0)) return s;
  if (typeof trHlLost === "function" && trHlLost().indexOf(a.id) >= 0) return "fail";
  const m = r && r.daemon && r.daemon.reconcilers;
  if (!m || typeof m !== "object" || Array.isArray(m)) return s;
  const i = m[a.id], other = Object.keys(m).some((k) => k !== a.id && m[k] && m[k].running === true);
  return i && typeof i === "object" && i.running === false && other ? "down" : s;
}
/* 這個帳戶的對帳器停了(spec multi-account-manage §3.1 的 dead):這台電腦看監督者那一格(在等它起來的不算);
   沒有那一格(雲端)看心跳過期——要曾經有過心跳 */
function trAcctDead(r, a) {
  if (!a) return false;
  const m = r && r.daemon && r.daemon.reconcilers, i = m && typeof m === "object" && !Array.isArray(m) ? m[a.id] : null;
  if (i && typeof i === "object" && typeof i.running === "boolean") return !i.running && trAcctStartKind(r, a) !== "starting";
  return a.alive === false && !("heartbeat_at" in a && a.heartbeat_at === null);
}
/* 每個帳戶在不在下單都不知道:重開停住、回報停了;這台電腦另外兩種——常駐程式不在、整台沒在跑也沒人要它跑(Blave 重開過、還沒啟動過) */
function trAcctNoRow(st) {
  const r = st && st.report;
  if (trAcctNoWord(r)) return true;
  if (!r || !r.daemon || typeof r.daemon !== "object") return false;
  const all = trRecInfos(r);
  return !st.alive || (!!all && !all.some((i) => i.running === true || i.wanted === true));
}
/* 帳戶層(§1;= 網頁 pfAcctLayerOf):列尾有鈕、「全部帳戶」時右上角空。整機暫停、重開停住、指令通道掛了、重開沒確認、回報停了、雲端主機沒在跑都不是。
   頂層對帳器是原本那個帳戶的:它停了、別的帳戶沒停,仍是帳戶層 */
function trAcctLayerOf(st) {
  const r = st && st.report;
  if (!r || r.__acct || !trMulti(r) || !st.alive || trAcctNoRow(st)) return false;
  if ((r.halt && r.halt.halted) || (r.reconciler && r.reconciler.stopped) || (r.command_listener && r.command_listener.alive === false)) return false;
  if (TR.env === "cloud" && envCloudKind(st) !== "running") return false;
  const s = trExecState(st);
  return s === "running" || (s === "halted" && trAllAcctsPaused(r)) || ((s === "dead" || s === "halted") && !trAcctList(r).every((a) => trAcctDead(r, a)));
}
// 帳戶停著、而且沒停的話會寫連接失敗
function trAcctUnread(r, a) { return !!(a.halt && a.halt.halted) && trAcctState(r, trAcctUnhalted(a), true) === "fail"; }
function trAcctUnhalted(a) { return Object.assign({}, a, { halt: {} }); }
// 這個帳戶的讀數不能用(串接失敗,或讀不到、讀帳也失敗;= 網頁 pfAcctReadBad):看讀帳,不看狀態字
function trAcctReadBad(r, a) {
  const s = trAcctState(r, trAcctUnhalted(a), true);
  return s === "fail" || ((s === "unreach" || TR_ACCT_WAIT.indexOf(s) >= 0) && !!a.account && a.account.ok === false);
}
// 帳戶視圖:這個帳戶的帳本讀不到(讀帳失敗、或沒有對帳快照),帳上與差額寫「—」(= 網頁 pfAcctBookUnread)
function trAcctBookUnread(r) { const a = trAcctList(r).find((x) => x.id === r.__acct); return !!a && (trAcctReadBad(r, a) || r.last_reconcile == null); }
/* 頁首寫不寫「連接失敗」。全部帳戶:每一個連著的帳戶都讀不到、也不是在等(連接中、重試登入中、等開盤)才寫;有一個讀得到就由帳戶表那一列講(= 網頁 pfKeyRejected;ma-manage-design-review R7.9)。
   單帳戶、看著一個帳戶(scope):讀帳失敗或金鑰被拒(keyBad) */
function trHeadFailed(r, keyBad, scope) {
  if (scope || !r || r.__acct || !trMulti(r)) return trFailedIds(r).length > 0 || !!keyBad;
  const on = trAcctList(r).filter((a) => a.bound !== false);
  return on.length > 0 && on.every((a) => trAcctState(r, trAcctUnhalted(a), true) === "fail");
}
// 全部帳戶、每一個都連接失敗
function trWholeFailed(r) { return trMulti(r) && !r.__acct && trHeadFailed(r, false, null); }
// 全部帳戶、沒有一個讀得到(壞了、在等、還沒讀過帳):平倉停損送不出去,已暫停時不能講照常(= 網頁 pfWholeUnread;ma-manage-design-review R7.11)
function trWholeUnread(r) {
  const on = trMulti(r) && !r.__acct ? trAcctList(r).filter((a) => a.bound !== false) : [];
  return on.length > 0 && !on[0].derived && on.every((a) => { const e = trLiveEntry(r, a.id) || a.account, s = trAcctState(r, trAcctUnhalted(a), true);
    return !e || s === "fail" || (e.ok === false && (s === "unreach" || TR_ACCT_WAIT.indexOf(s) >= 0)); });
}
// 連接失敗、開通中的出口:帳戶表列尾、選進帳戶時的右上角、設定清單同一支(= 網頁 pfAcctExit)。r = 整機回報
function trAcctExit(r, a) {
  const s = trAcctState(r, trAcctUnhalted(a), true), legacy = !TR_ACCT_SCOPED_RE.test(a.id), tw = legacy && trTwFutVenue(a.venue);
  if (s === "setup") return "cont";
  if (s === "fail" && tw) return "relogin";
  // Hyperliquid 後加的帳戶也是:原因不一定是錢包,續期要再簽一把、簽完可能還是讀不到(hl-web 設計複審 §13.2)。別家後加的照舊換金鑰
  return s === "fail" && (legacy || a.venue === "hyperliquid") && a.bound !== false && !trHlDead(r, a) ? "retest" : "rekey";
}
// 帳本上還有策略部位,或有還沒結果的單:金額歸 0 之後正在平倉,照運作中給〔暫停下單〕。讀不到帳本當沒有(= 網頁 pfAcctHeld)
function trAcctHeld(v) {
  const led = ((v || {}).last_reconcile || {}).ledger, ou = (v || {}).order_unconfirmed;
  return (!!led && typeof led === "object" && Object.keys(led).some((k) => trSigned(led[k] || {}) !== 0)) || (!!ou && typeof ou === "object" && Object.keys(ou).length > 0);
}
/* 總覽帳戶表的一列(spec multi-account-manage §3.1,由上往下第一條成立就停):word 詞碼、dot 點、act 列尾鈕、headAct 選進這個帳戶時的右上角。
   = 網頁 pfAcctRowView,兩邊吃同一組 tests/fixtures/macct_row_states.json。st = 這一邊的狀態(report 是整機回報) */
function trAcctRowView(st, a) {
  const r = (st && st.report) || {}, layer = trAcctLayerOf(st), local = !!r.daemon && TR.env !== "cloud";
  const view = (word, dot, act, headAct) => ({ word, dot, act: layer ? act : "none", headAct: layer ? headAct || act : "none" });
  if (!a || a.derived || trAcctNoRow(st)) return view("unknown", "none", "none");
  const s = trAcctState(r, a), v = trAcctLens(r, a.id) || r;
  if (s === "unknown") return view("unknown", "none", "none");
  if (s === "fail") return view("fail", "red", trAcctExit(r, a));
  if (s === "setup") return view("setup", "none", trAcctExit(r, a));
  if (s === "starting") return view("setup", "none", "pause");
  // 讀不到、還沒有問題可問的(ask:false)不給〔確認帳戶〕
  if (s === "confirm") return view("paused", "grey", a.account_guard.book_hold.ask === false ? "none" : "confirm");
  const funded = !trNoAmounts(v), go = trAcctUnread(r, a) || trHlDead(r, a) ? trAcctExit(r, a) : funded ? "start" : "amt";   // 停著又讀不到帳、或 Hyperliquid 的 API 錢包不能用:先修連線,按啟動沒用(設計稽核 §3.12)
  if (s === "auto" || s === "agent") return view(s, "red", go);
  if (s === "unreach") return view("unreach", "red", "none", "pause");
  // 對帳器停了:這台電腦能只起那一支,給〔啟動下單〕;雲端交給主機自己接回。從沒心跳又不在等的(nobeat)不給鈕
  if (s === "nobeat") return view("unreach", "red", "none");
  const waits = TR_ACCT_WAIT.indexOf(s) >= 0;
  if ((s === "run" || waits) && trAcctDead(r, a)) return view("unreach", "red", local ? "start" : "none");
  const blank = !funded && !trAcctHeld(v);
  // 這台電腦找不到私鑰:在跑,但新單與停損都送不出去(同設定清單 trAcctStateHere)。列尾〔續期〕,〔暫停下單〕留在頁首
  if (!blank && (s === "run" || waits) && typeof trHlLost === "function" && trHlLost().indexOf(a.id) >= 0) return view("fail", "red", "rekey", "pause");
  if (waits) return view(s, "none", blank ? "amt" : "pause");
  if (blank && !(s !== "run" && trAcctUnread(r, a))) return view("noamt", "hollow", "amt");
  if (s === "paused" || s === "idle") return view("paused", "grey", go);
  return view("run", "run", "pause");
}
/* 策略組合一次一個帳戶(spec §3「策略組合一次一個帳戶」;同網頁 pfAllocCol／存檔送 allocations):
   這個帳戶那一欄 = allocations[策略][帳戶];沒有那一格時,原本那個帳戶照 amounts(機器存的就是它的份),其他帳戶 0 */
function trAcctLegacy(r) { const l = trAcctList(r).find((a) => !TR_ACCT_SCOPED_RE.test(a.id)); return l ? l.id : null; }
/* 帳戶還在不在這台主機上。確定不在才回 trAcctGone:多帳戶回報沒帶清單、或讀不到設定時不知道,不能當成解除了 */
function trAcctIn(r, id) { return trMulti(r) ? trAcctList(r).some((a) => a.id === id) : !!(r && r.venues && r.venues[id] && r.venues[id].credentials); }
function trAcctGone(r, id) { return !!r && !trCfgUnread(r) && !trAcctList(r).some((a) => a.derived) && !trAcctIn(r, id); }
/* 金額表畫的是哪個帳戶(was;單帳戶 = null)跟現在看的(now)是不是同一個。單帳戶、多帳戶之間切換時,原本那個帳戶兩邊都算同一個;
   加開的帳戶不能當成單帳戶(那個形狀的 amounts 是原本那個帳戶的) */
function trPoSameAcct(r, was, now) {
  if ((was || null) === (now || null)) return true;
  return was ? !now && !TR_ACCT_SCOPED_RE.test(was) && trAcctIn(r, was) : now === trAcctLegacy(r);
}
/* 雲端這一份是誰的哪一台(trOwnerKey;這台電腦 = null)。金額表、確認框記下畫的那一刻是誰,送出前比:兩個人的帳戶編號可以一樣,只比帳戶分不出來。
   S.st 換了、trCloudOwnerCheck 還沒跑的那一小段也不算同一個人(草稿還是上一個人的) */
function trOwnerEp(S) { return S.env === "cloud" && S.st ? trOwnerKey(S.st.cloud) : null; }
function trSameOwner(S, was) { const ep = trOwnerEp(S); return ep === was && (S.env !== "cloud" || S.epoch == null || S.epoch === ep); }
/* 回報沒帶帳戶清單、從已存的金額也推不出正在看的那個帳戶(poSeen):不知道它還在不在。畫面留在它(trPoAcct),金額照上一次看到的(poSeen.col),
   不給存。退到清單第一個的話,接著打的金額會記在這個帳戶名下(= 網頁 pfPoAcctId 回 null 那一態) */
function trPoUnread(S, r) {
  const w = S.poSeen; if (!w || w.id === S.poNew || w.ep !== trOwnerEp(S) || !trMulti(r)) return false;
  const list = trAcctList(r); return list.some((a) => a.derived) && !list.some((a) => a.id === w.id);
}
function trPoName(S, r, id) { const w = S.poSeen; return w && w.id === id && !trAcctIn(r, id) ? w.name : trAcctName(r, id, (v) => trVenueLabel(v, true)); }
function trAllocNames(cfg) {
  const a = cfg && cfg.amounts && typeof cfg.amounts === "object" ? cfg.amounts : {}, al = cfg && cfg.allocations && typeof cfg.allocations === "object" ? cfg.allocations : {};
  return Object.keys(a).concat(Object.keys(al).filter((n) => !(n in a)));
}
function trAllocCol(cfg, acct, legacy) {
  const a = (cfg && cfg.amounts) || {}, al = (cfg && cfg.allocations) || {}, out = {};
  trAllocNames(cfg).forEach((n) => {
    const per = al[n] && typeof al[n] === "object" ? al[n] : null;
    out[n] = per && acct in per ? Number(per[acct]) || 0 : acct === legacy && per === null ? Number(a[n]) || 0 : 0;
  });
  return out;
}
/* 存這個帳戶的那一欄:其他帳戶的格子照舊;這一欄沒列到的策略寫 0(留在組合裡、這個帳戶收斂到空手,同機器 _cmd_amounts) */
function trAllocWith(cfg, acct, legacy, col) {
  const a = (cfg && cfg.amounts) || {}, al = (cfg && cfg.allocations) || {}, out = {};
  trAllocNames(cfg).concat(Object.keys(col || {}).filter((n) => trAllocNames(cfg).indexOf(n) < 0)).forEach((n) => {
    const per = Object.assign({}, al[n] && typeof al[n] === "object" ? al[n] : {});
    if (!(al[n] && typeof al[n] === "object") && legacy && legacy !== acct && n in a) per[legacy] = Number(a[n]) || 0;
    per[acct] = col && n in col ? Number(col[n]) || 0 : 0;
    out[n] = per;
  });
  return out;
}
/* 帳戶視圖(= 網頁 pfLens):多帳戶回報換成「只有這個帳戶」的一份,單帳戶那套(trCatchPlan、trPlanLine、trStartKind、trWaitStranded…)照原樣跑在上面。
   帳戶自己的暫停、帳本確認、讀帳、對帳快照、對帳器、解除、未確認單、休市延後;金額 = 這個帳戶那一欄(trAllocCol),路由一律這家。
   整台暫停(頂層 halt)時照留整台的。加開帳戶沒帶 last_reconcile(舊機器)當讀不到,不拿原本那個帳戶的帳本講它。不是多帳戶回原報告;清單裡沒有這個帳戶回 null */
function trAcctLens(r, id) {
  if (!r || !trMulti(r)) return r;
  const ta = r.trade_accounts, a = (Array.isArray(ta) ? ta : []).find((x) => x && x.id === id);
  if (!a) return null;
  const ven = trAcctVenue(id), v = Object.assign({}, r), mh = r.halt || {};
  v.__acct = id; v.__mhalt = !!mh.halted;
  if (ven !== "sinopac") v.sinopac_connect = null;
  if (!mh.halted) v.halt = Object.assign({ freeze: mh.freeze }, a.halt || { halted: false });
  if (a.account_guard !== undefined) v.account_guard = a.account_guard;
  const accVen = (r.account && r.account.venues) || {}, ac = a.account;
  const live = accVen[id] || (ac ? { ok: ac.ok, equity: ac.equity, currency: ac.currency, positions: ac.positions, holdings: ac.holdings, error: ac.error, waiting: ac.waiting, retry_at: ac.retry_at, ever_ok: ac.ever_ok } : null);
  v.account = r.account || ac ? Object.assign({}, r.account || { read_at: ac && ac.read_at }, { venues: live ? { [ven]: live } : {} }) : r.account;
  const vs = r.venues || {}, cred = vs[id] || (a.bound !== false ? { credentials: true, pair: true } : null);
  /* 讀帳還沒回來(回報有 account.venues、卻沒有這個帳戶那一格,帳戶列也沒 account):照網頁 pfHasAccount 當還沒連上(noaccount);
     runtime 明說在起(a.starting === true,而且 trAcctStartKind 也判開通中:本機整台停著那種不放),或這個帳戶的對帳器已經有心跳(a.alive === true)才當連著、會下單;
     nobeat 照 noaccount(主 session 12-21 兩次裁示,稽核 ma-hotfix-web-shell P2-1;= 網頁 __startingRt) */
  const unread = !live && !!(r.account && r.account.venues), rt = (a.starting === true && trAcctStartKind(r, a) === "starting") || a.alive === true;
  // 加開的帳戶在回報裡是 <交易所>__aN、下單與讀帳模組是同一家的(機器收得下金鑰才有這個帳戶;程式稽核 P1-3)
  v.venues = cred && (!unread || rt) ? { [ven]: id === ven ? cred : Object.assign({}, cred, { order: true, account: true }) } : {};
  const cfg = r.config;
  if (cfg && typeof cfg === "object") {
    const col = trAllocCol(cfg, id, trAcctLegacy(r)), ex = {};
    Object.keys(col).forEach((n) => { ex[n] = ven; });
    v.config = Object.assign({}, cfg, { amounts: col, exchanges: ex });
    delete v.config.allocations;
  }
  // 心跳:runtime 每個帳戶都帶 heartbeat_at(從沒跑過是 null,portfolio_reporter trade_accounts);帶了就照它,不退回整機的(設計稽核 r2 S6)。舊回報沒這個鍵才退回
  // 活不活:帳戶列帶 alive 就只看它(頂層 reconciler 是原本那個帳戶的;spec multi-account-manage §0 H4),舊回報沒這個鍵才退回頂層。
  // 新增後還沒心跳的(trAcctStartKind)掛 __starting:trExecState 只拿它取代「對帳器沒在跑」那一條(H3)
  if (r.reconciler) v.reconciler = Object.assign({}, r.reconciler, { heartbeat_at: "heartbeat_at" in a ? a.heartbeat_at : r.reconciler.heartbeat_at,
    alive: "alive" in a ? a.alive === true && !r.reconciler.stopped : r.reconciler.alive, outage: "outage" in a ? a.outage : id === ven ? r.reconciler.outage : null });
  v.__starting = trAcctStartKind(r, a);
  const recs = r.daemon && r.daemon.reconcilers;
  /* 這個帳戶的對帳器;它沒在跑、同台卻有別支在跑(被 hold 的 down)不是 Blave 重開過:照 wanted 記,trRestartKind 才不判成 app(同程式稽核 P1-2) */
  if (recs && typeof recs === "object" && recs[id] && typeof recs[id] === "object") {
    const other = Object.keys(recs).some((k) => k !== id && recs[k] && recs[k].running === true);
    v.daemon = Object.assign({}, r.daemon, { reconciler: recs[id].running === false && other ? Object.assign({}, recs[id], { wanted: true }) : recs[id] });
    delete v.daemon.reconcilers;
  }
  if ("last_flatten" in a) v.last_flatten = a.last_flatten;
  ["last_reconcile", "unbind_after_close", "order_unconfirmed", "deferred_close", "signals_frozen"].forEach((f) => { if (f in a) v[f] = a[f]; });
  if (id !== ven && !("last_reconcile" in a)) v.last_reconcile = null;
  const mine = (o) => !!o && (o.account || o.exchange || o.venue) === id, strip = (o) => Object.assign({}, o, o.exchange === id ? { exchange: ven } : {});
  if (Array.isArray(r.orders)) v.orders = r.orders.filter(mine).map(strip);
  if (Array.isArray(r.order_errors)) v.order_errors = r.order_errors.filter(mine).map(strip);
  return v;
}
// 整機〔啟動下單〕會起來的帳戶(= 網頁 pfWholeStartIn):連著的,而且沒暫停、或暫停會被整機啟動一起解掉
function trWholeStartIn(a) { return !!a && a.bound !== false && (!(a.halt && a.halt.halted) || trAcctWholeLifts(a)); }
// 用戶自己按停的帳戶(整台啟動照留);剛新增的不是他按的(= 網頁 pfAcctUserPaused)
function trAcctUserPaused(a) {
  const h = (a && a.halt) || {};
  return a.bound !== false && !a.derived && h.halted === true && h.source !== "account_added" && (h.user === true || h.user_paused === true || TR_ACCT_KEPT_SRC.indexOf(h.source) !== -1);
}
/* 整台啟動框(ma-manage-design-review R7.6;= 網頁):API 錢包確定不能用的 Hyperliquid 帳戶(trHlDead)啟動後也下不了單,機器也不解它的自動暫停
   → 不算進計畫與補齊單,列在「不會恢復」。只管那個框;能不能按〔啟動下單〕照 trWholeStartIn */
function trWholeGo(r) { return (a) => trWholeStartIn(a) && !trHlDead(r, a); }
function trWholeStay(r) { return trMulti(r) && !r.__acct ? trAcctList(r, (v) => trVenueLabel(v, true)).filter((a) => trWholeStartIn(a) && trHlDead(r, a)) : []; }
function trWholeNone(r) { return trWholeStay(r).length > 0 && !trAcctList(r).some(trWholeGo(r)); }   // 啟動後一個帳戶都不會下單
// 存完有沒有兩個以上的帳戶分到金額(macct_alloc 的送出條件,同網頁 workspace_alloc_saved)
/* 上一筆存的帳戶那一欄還沒落地(等回報中;或「主機還沒套用」6 分鐘內)時,不准存另一個帳戶——底稿是回報,別的帳戶那幾欄取自回報,
   這時存 B 會把 A 寫回舊值(= 網頁 pfAllocLanded／workspace_acct_alloc_pending,6 分鐘同 PF 那條)。回卡住的帳戶 id 或 null */
const TR_ALLOC_PIN_MS = 6 * 60 * 1000;
function trAllocBusy(S, acct, now) {
  // 送出到 ack 之間、或結果不明(主機可能已經寫了)那一筆也算,6 分鐘內(程式稽核 r2 N3;= 網頁送出前就記的 pfAllocInflight)
  // 那個帳戶已經解除就不擋:底稿沒有它那一欄,晚到的那一筆機器也不收(NO_ACCOUNT)。還在途的照擋——這時存會併進那一趟(trSend 單飛)而沒送出
  const over = (id) => !(S.sending && S.sending.amounts) && trAcctGone(S.st && S.st.report, id);
  const f = trAllocRec(S);
  if (f && f.acct && f.acct !== acct && now - (f.at || 0) < TR_ALLOC_PIN_MS && !over(f.acct) && !trAllocLanded(S, f)) return f.acct;
  if (S.sent && S.sentAcct && S.sentAcct !== acct) return S.sentAcct;
  if (S.notApplied && S.notAppliedAcct && S.notAppliedAcct !== acct && !over(S.notAppliedAcct) && now - (S.sentAt || 0) < TR_ALLOC_PIN_MS) return S.notAppliedAcct;
  return null;
}
/* 最近存的那一筆(S.allocInflight,兩邊、單帳戶與多帳戶都記;單帳戶 acct = null)。回條比回報先到,而且回報會照順序走過中間的值
   (200 → 700 → 200:先看到 200,之後還會來一份 700),看到相符就放掉會拿路上那一份當底、把剛存的寫回去。所以有結果之後留著送出的那一份(col)
   與之前的值(before),每次用的時候重新比(trAllocLanded);要等到一份確定是存完之後才建的回報才丟掉(trAllocRec)。
   was = 上一筆:這一筆被拒要還回去。ok = 主機確定寫了(不是結果不明):才拿 col 當底稿(trAllocPin) */
const TR_ALLOC_SEEN_MS = 30000;   // 回報建好到送達、機器在兩次套用之間送的那一份,都在這段時間內
// 手上這份回報是什麼時候的(ms,換成這台電腦的鐘);不知道 = null
function trRepAt(S) {
  const st = S.st || {}, c = st.cloud || {}, n = (x) => typeof x === "number" && x > 0;
  if (S.env === "cloud") return n(c.last_ok_at) && n(c.server_time) && n(c.reported_at) ? c.last_ok_at - (c.server_time - c.reported_at) * 1000 : null;
  const hb = ((st.report || {}).daemon || {}).heartbeat_at; return n(hb) ? hb * 1000 : null;
}
function trAllocRec(S) {
  const f = S.allocInflight; if (!f || !f.ok) return f || null;
  const at = trRepAt(S); if (at !== null && at - f.at > TR_ALLOC_SEEN_MS) S.allocInflight = null;
  return S.allocInflight;
}
// 回報還沒走到剛存的那一份:底稿照剛存的(回 col);不是現在看的這一欄、已經對上、別處改過、已經在講「主機還沒套用」(照主機上的值畫)= null
function trAllocPin(S) {
  const f = trAllocRec(S); if (!f || !f.ok || trNotAppliedHere() || !trAcctColHere(f.acct)) return null;
  if (trRepAt(S) === null && Date.now() - f.at >= TR_ALLOC_PIN_MS) return null;
  return trAllocLanded(S, f) ? null : f.col;
}
function trAllocLanded(S, f) { return !!f.col && ["same", "changed"].indexOf(trSentSettled(f.col, trSentRepOf((S.st || {}).report, f.acct), 0, f.before)) >= 0; }
/* 送出前記:「存之前的值」是這一刻手上那份,加上上一筆送出的與它之前的(分兩步存、先存 0 再存真的金額,中間值都在裡面)。
   draft = 送的就是手上這份草稿(trDraftSig):換帳戶時不算沒存 */
function trAllocSend(S, acct, draft) {
  const a = acct || null, p = trAllocRec(S), was = p && p.acct === a && p.col ? p : null;
  return (S.allocInflight = { acct: a, at: Date.now(), was, draft: draft || null, before: [trSentBeforeOf(S, a)].concat(was ? [was.col].concat(was.before) : trSentPrior(S, a)) });
}
// f = 送出時 trAllocSend 回的那一筆。回條晚到、手上已經是別筆(換過主機、又存了一次)就不寫:寫了會拿上一台的金額當底稿
function trAllocAck(S, f, res, col) {
  const ok = !!(res && res.ok);
  if (!f || S.allocInflight !== f) return;
  S.allocInflight = ok || trKindOf(res) === "unknown" ? { acct: f.acct, at: Date.now(), ok, col, before: f.before } : f.was;
}
function trDraftSig(S) { return JSON.stringify([S.edits, S.raw || null, S.picked ? [...S.picked].sort() : null, S.ct.edits]); }
// 換帳戶要不要問「有沒存的改動」(= 網頁 pfDraftUnsaved):正在送的就是這份草稿、之後沒再改 = 不算沒存(按了丟掉照樣會存進去)
function trDraftUnsaved(S) {
  const f = S.allocInflight; if (f && !f.col && f.draft && f.acct === (trPoAcctHere() || null) && !Object.keys(S.bad || {}).length && f.draft === trDraftSig(S)) return false;
  return trUnsaved();
}
// 儲存中／已儲存／等回報的那一筆是不是策略組合現在看的這個帳戶(單帳戶一定是)
function trSaveHere(S) { const a = S.save === "sent" ? S.sentAcct : S.saveAcct; return !a || !trPoElsewhere(S, a); }
function trAllocMulti(al) { const ids = {}; Object.keys(al || {}).forEach((n) => Object.keys(al[n] || {}).forEach((id) => { if (Number(al[n][id]) > 0) ids[id] = 1; })); return Object.keys(ids).length >= 2; }
/* 帳戶類拒收(機器的 ValueError 原句,= 網頁 PF_ACCT_REFUSE_RE;另收本機金鑰閘的 INCOMPLETE_PAIR、LIB_BROKEN、REJECTED)→ { code, other }。認不得回 null */
const TR_ACCT_REFUSE_RE = /\b(SAME_ACCOUNT|ACCOUNT_ID_UNREADABLE|SINGLE_ONLY|ACCOUNT_LIMIT|MULTI_ACCOUNT_UNAVAILABLE|NO_ACCOUNT|NOT_MULTI_ACCOUNT|MACHINE_HALTED|RESTART_STOPPED|ONE_PER_MACHINE|OS_UNSUPPORTED|UNBIND_BUSY|ACCOUNT_MISMATCH|UPDATE_APP|UPDATE_WORKSPACE|BAD_NAME|INCOMPLETE_PAIR|LIB_BROKEN|REJECTED)\b(?:[:\s]+([a-z0-9_]+))?/;
function trAcctRefuse(text) { const m = TR_ACCT_REFUSE_RE.exec(String(text || "")); return m ? { code: m[1], other: m[2] && TR_ACCT_ID_RE.test(m[2]) ? m[2] : null } : null; }
// 拒收碼 → 句子 key(字照網頁 pfAcctRefuse,「主機」換成「這台電腦」;草稿待設計師定稿)
const TR_ACCT_REFUSE_KEY = { SAME_ACCOUNT: "macct.rej.same", ACCOUNT_ID_UNREADABLE: "macct.rej.idUnreadable", SINGLE_ONLY: "macct.rej.unavailable",
  MULTI_ACCOUNT_UNAVAILABLE: "macct.rej.unavailable", ACCOUNT_LIMIT: "macct.rej.limit", NO_ACCOUNT: "macct.rej.gone", NOT_MULTI_ACCOUNT: "macct.rej.notMulti",
  MACHINE_HALTED: "macct.rej.halted", RESTART_STOPPED: "macct.rej.restart", ONE_PER_MACHINE: "macct.rej.one", OS_UNSUPPORTED: "macct.rej.os",
  UNBIND_BUSY: "macct.rej.unbindBusy", ACCOUNT_MISMATCH: "macct.rej.mismatch", UPDATE_APP: "macct.rej.updateApp", UPDATE_WORKSPACE: "macct.rej.updateApp",
  BAD_NAME: "macct.rej.badName", INCOMPLETE_PAIR: "macct.rej.pair", LIB_BROKEN: "macct.rej.lib", REJECTED: "macct.rej.rejected" };
// macct_refused 的值:超過 16 字的拒收碼縮短(= shell/telemetry.js MACCT_REFUSED_SHORT = api desktop_telemetry.MACCT_REFUSED_SHORT),表外送 UNKNOWN(= api)
const TR_MACCT_SHORT = { ACCOUNT_ID_UNREADABLE: "ID_UNREADABLE", MULTI_ACCOUNT_UNAVAILABLE: "MULTI_UNAVAIL", NOT_MULTI_ACCOUNT: "NOT_MULTI" };
const TR_MACCT_CODES = ["SAME_ACCOUNT", "ID_UNREADABLE", "SINGLE_ONLY", "ACCOUNT_LIMIT", "MULTI_UNAVAIL", "NO_ACCOUNT", "NOT_MULTI", "MACHINE_HALTED", "RESTART_STOPPED", "ONE_PER_MACHINE",
  "OS_UNSUPPORTED", "UNBIND_BUSY", "ACCOUNT_MISMATCH", "UPDATE_APP", "UPDATE_WORKSPACE", "BAD_NAME", "INCOMPLETE_PAIR", "LIB_BROKEN", "REJECTED", "UNKNOWN"];
function trMacctShort(code) { const c = Object.prototype.hasOwnProperty.call(TR_MACCT_SHORT, code) ? TR_MACCT_SHORT[code] : code; return TR_MACCT_CODES.indexOf(c) >= 0 ? c : "UNKNOWN"; }
/* ── 純邏輯到此 ─────────────────────────────────────────────── */

/* ── 視角純邏輯(「這台電腦｜雲端」;tests/check_shell_envsw.js 從原文切出來跑,這一段不准碰 DOM / window)──────
   傳輸層:每個視角一份**同介面**的 api,自動下單頁換一個來源就能畫(雲端回的形狀跟本機 status() 相同)。
   雲端的寫入走主行程的 cloudSend(→ cloudcmd.js → api 的指令佇列),**永遠不碰 host.tradeSend**:那支是寫這台電腦的。
   白名單在這裡再擋一層(主行程也擋一次):`credentials` 不在裡面——金鑰不經過這條通用路,只走專用的連接 IPC。
   權益曲線走主行程的 cloudOverview(平台每小時的快照,/cloud/overview)、組合績效走 cloudPerformance(/cloud/performance);
   讀不到就說讀不到,**不可以**退回去打本機的(那會把這台電腦的數字畫在雲端那一頁)。這台電腦的組合績效讀平台那一份(localPerformance)。
   事件清單走 cloudEvents(平台的事件流);單支策略的報告走 cloudStrategy(點一支打一次、不落地)。 */
const ENV_API = ["tradeStatus", "listStrategies", "loadStrategy", "tradeEquity", "tradeEvents", "tradeSend"];
/* 雲端送得出去的指令:**只開真的有 UI 在用的**(稽核 S-2)。`amounts` = 雲端填金額(S4);`delete_strategy` = 雲端側欄的刪除;
   `credentials_remove` / `retest_accounts` = 雲端設定分頁(S5)。`credentials` 永遠不在這裡:金鑰只走主行程專用的 cloud-connect。
   沒有 `update` / `restart_reconciler`:用本機 app 不觸發雲端 agent 回合(Wei 09-22)。`workspace_update` = 更新雲端主機(0.1.60,
   app.js upCloudSend 直接叫 cloudSend,列在這裡是讓兩份白名單一致)。主行程還會再擋一次(CLOUD_SHIPPED,兩份逐項相等)。 */
const ENV_CLOUD_CMDS = ["halt", "close_all", "resume", "resume_wait", "amounts", "execution", "delete_strategy", "credentials_remove", "close_then_unbind", "retest_accounts", "book_account_confirm", "version_restore", "stats_refresh", "signal_preview", "manage_optimize", "manage_backtest", "manage_cancel", "rename_strategy", "workspace_update"];
function envApi(env, host) {
  if (env !== "cloud") { const o = { env: "local" }; ENV_API.forEach((k) => { o[k] = (...a) => host[k](...a); });
    /* 事件清單兩個視角同一個形狀 { code, events }。這台電腦永遠是 OK:那是本機檔案,檔不在就是真的沒發生過事
       (daemon.js events() 自己的定義),沒有「讀得到 / 讀不到」這個分別——網路那一邊才有。 */
    const raw = o.tradeEvents; o.tradeEvents = async (...a) => { const ev = await raw(...a); return { code: "OK", events: Array.isArray(ev) ? ev : [] }; };
    // 權益曲線同一個形狀 { code, curve, today, … }:這台電腦是宿主讀自己的檔,同樣永遠 OK(宿主拋出來的才是讀不到,原樣往上拋)
    const rawEq = o.tradeEquity; o.tradeEquity = async (...a) => { const cv = await rawEq(...a); return { code: "OK", ...(cv && typeof cv === "object" ? cv : { curve: [] }) }; };
    /* 這台電腦的組合績效讀平台那份(/local/performance,上傳到平台的那一台、那一所;spec overview-perf-and-flows A-4)。
       要不要打由畫面判(未登入、平台旗標關、上傳關著都不打);q = { days, currency, venue, since } */
    o.tradePerformance = async (q) => { const pf = await host.localPerformance(q);
      return pf && pf.code === "OK" && pf.perf && pf.perf.metrics ? { code: "OK", ...pf.perf } : { code: "UNREACH" }; };
    // 手動調整出入金(spec overview-perf-and-flows B-7):直接打 api,不走指令佇列;主行程再驗 body
    o.flowSend = (op, q) => host.flowWrite("local", op, q);
    o.mobileViewState = () => host.mobileViewState();   // 上傳開關與平台旗標(設定 › 連結那一個):績效區要不要打、畫哪一態
    return o; }
  let last = null;
  /* 團隊主機的存檔版本(spec team-shared-host-mvp §6.1):amounts／execution 帶畫面這一份雲端狀態的 team_host.team_config_version
     (機器設定的 16 位 hex 雜湊;cloud.js teamHostOf 驗過)。同一人連存兩次由機器容許(runtime team_host._check_version),這裡不另記。
     單人主機沒有 team_host = 不帶 */
  const teamCv = (cmd) => {
    if (typeof teamOn !== "function" || !teamOn() || ["amounts", "execution"].indexOf(cmd) < 0) return null;
    const th = last && last.cloud && last.cloud.team_host;
    return th && typeof th.team_config_version === "string" && th.team_config_version ? th.team_config_version : null;
  };
  const teamCvNeeded = (cmd) => typeof teamOn === "function" && teamOn() && ["amounts", "execution"].indexOf(cmd) >= 0 && typeof teamCloud === "function" && !!teamCloud(last);
  return {
    env: "cloud",
    tradeStatus: async () => { last = await host.cloudStatus(); return last; },
    listStrategies: async () => envCloudList(last),
    // 形狀同主行程 loadStrategy({ name, displayName, description, stats, code });讀不到 / 雲端沒有這一份都是 null——報告頁沒有「讀不到」這一態,由呼叫端收掉選取
    loadStrategy: async (name) => { const r = await host.cloudStrategy(name); return r && r.code === "OK" && r.strategy ? r.strategy : null; },
    // 只有 { name, perf }(雲端沒有這一份 = null);讀不到就拋出——等更新績效的輪詢要分得出「讀不到」與「不在了」。不能拿去畫報告
    loadStrategyLite: async (name) => { const r = await host.cloudStrategyLite(name); if (r && r.code === "OK") return r.strategy || null; throw new Error("UNREACH"); },
    // 讀不到(同下)就說讀不到,**不可以**當成「還沒有權益紀錄」;主行程已把 api 的形狀對成這台電腦那一份
    // 曲線端點不認 "all"(只有績效端點收):「全部」的主曲線最長 90 天,回撤圖裁到主圖範圍(spec overview-perf-and-flows C-7.2)
    tradeEquity: async (q) => { const cv = await host.cloudOverview(q && q.days === "all" ? { ...q, days: 90 } : q);
      return cv && cv.code === "OK" && cv.curve && Array.isArray(cv.curve.curve) ? { code: "OK", ...cv.curve } : { code: "UNREACH", curve: [] }; },
    // 組合績效六格 + 平台算好的累積損益曲線;讀不到就說讀不到(perfErr),不退回本機推算的數字冒充
    tradePerformance: async (q) => { const pf = await host.cloudPerformance(q);
      return pf && pf.code === "OK" && pf.perf && pf.perf.metrics ? { code: "OK", ...pf.perf } : { code: "UNREACH" }; },
    // 手動調整出入金:寫主機擁有者的標記(團隊成員也能寫,api 蓋操作者);不經 tradeSend(那是機器指令)
    flowSend: (op, q, owner) => host.flowWrite("cloud", op, q, owner),
    // 讀不到(401 / 429 / 5xx / 連不上 / 壞回應 / 主行程拒絕)就說讀不到,**不可以**當成「這段期間沒有事件」
    tradeEvents: async (q) => { const ev = await host.cloudEvents(q);
      return ev && ev.code === "OK" && Array.isArray(ev.events) ? { code: "OK", events: ev.events } : { code: "UNREACH", events: [] }; },
    /* requestId:重試時把上一趟回傳那顆原樣帶回來(冪等;不沿用的話 close_all 會跑兩次)。
       回傳形狀同本機的 { ok, error },另外多一個 kind(三桶)與 requestId / machineState——畫面當 optional 讀。 */
    // owner:這一則是看著誰的哪一台按的(確認框是開框那一刻,trSend 帶);沒帶 = 畫面手上這一份。主行程對不上就不送(OWNER_CHANGED)
    tradeSend: async (cmd, args, requestId, _intent, _stops, owner) => {
      if (ENV_CLOUD_CMDS.indexOf(cmd) < 0) return { ok: false, error: "NOT_ALLOWED", kind: "undelivered" };
      const cv = teamCv(cmd);
      // 團隊主機、這一份回報讀不到存檔版本(機器讀不到設定檔):不送,送了只會被機器回成「要先更新」;畫面講讀不到並給〔重新載入〕
      if (cv == null && teamCvNeeded(cmd)) return { ok: false, error: "TEAM_CFG_UNREAD", kind: "undelivered", team: { code: "CFG_UNREAD", name: null, owner: false } };
      return host.cloudSend(cmd, args && typeof args === "object" ? args : {}, requestId || null, cv, owner === undefined ? trOwnerKey(last && last.cloud) : owner);
    },
  };
}
/* = cloud.js ownerKeyOf:登入換了 epoch 會加一;同一個人換到別人的團隊主機(或換回來)epoch 不變,要看主機的擁有者。
   只有成員才加:擁有者自己開關團隊,主機還是同一台 */
function trOwnerKey(c) {
  if (!c || c.epoch == null) return null;
  const th = c.team_host;
  return th && th.role === "member" ? c.epoch + "|u" + (th.owner_uid || "") : c.epoch;
}
// 雲端策略清單(strategies_summary)→ 跟本機 listStrategies 同形狀;標的與是不是投資組合直接帶著(沒有 loadStrategy 可問)
function envCloudList(st) {
  const a = st && st.cloud && Array.isArray(st.cloud.strategies) ? st.cloud.strategies : [];
  return a.filter((x) => x && typeof x.name === "string" && x.name).map((x) => ({
    name: x.name, displayName: (typeof srnShown === "function" ? srnShown : (n, d) => d)(x.name, typeof x.display_name === "string" && x.display_name ? x.display_name : x.name),
    hasBacktest: x.has_backtest === true, mtime: x.updated_at == null ? null : x.updated_at, sig: typeof x.sig === "string" && x.sig ? x.sig : null, remote: true,
    symbol: typeof x.symbol === "string" && x.symbol ? x.symbol : null, portfolio: x.is_portfolio === true, srcMarket: typeof x.market === "string" ? x.market : null,
    renamable: x.renamable === true }));   // 主機的 lib 會改名(runtime 報告的 renamable;舊主機沒有 = 不出〔改名〕)
}
/* 雲端那一邊現在是哪一種(主行程 cloud.js 的 code + machine.state):
   loading(還沒問到)| signedOut(沒登入 / 舊登入沒有 app 專用密鑰 / 憑證被撤銷——都要登入才看得到)| unreach(還沒成功讀到過)|
   none | starting | stopped | running。「連不上但手上有上一份」不在這裡:那時 code 還是 OK,另外看 cloud.transient。 */
function envCloudKind(st) {
  const c = st && st.cloud;
  if (!c || !c.code) return "loading";
  if (c.code === "NO_LOGIN" || c.code === "NO_APP_SECRET" || c.code === "REVOKED") return "signedOut";
  if (c.code !== "OK" || !c.machine) return "unreach";
  return ["none", "starting", "stopped", "running"].indexOf(c.machine.state) >= 0 ? c.machine.state : "none";
}
/* 雲端視角沒有主機可下指示(沒登入、沒主機、啟動中、讀不到、還沒問到)。stopped 有主機、「準備好了」主機在跑,都不算。
   送出去只會花一輪 AI 額度換一句連不上,所以輸入框與送出鈕都停用 */
function envCloudGated() { const k = envCloudKind(TR_BAGS.cloud.st); return k !== "running" && k !== "stopped"; }
function envInputGate() { return ENV.cur === "cloud" && envCloudGated(); }
// 錢的記號:連了模擬帳戶 = paper,連了真的交易所 = real,沒連 = null
function envMoney(st) {
  const r = st && st.report, id = trVenueIds(r)[0] || null;
  // 多帳戶(分類表 C):有一個連著的帳戶不是模擬就是真錢(模擬只會是原本那個帳戶;只看它會把加開的真錢帳戶標成模擬、或原本帳戶沒連時標成沒連)
  if (trMulti(r) && !r.__acct) { const vs = trAcctList(r).filter((a) => a.bound !== false).map((a) => a.venue); if (vs.length) return vs.some((v) => v !== "paper") ? "real" : "paper"; }
  return !id ? null : id === "paper" ? "paper" : "real";
}
// 不是人按的暫停(對帳器 / 健檢 / 停機保護自己踩的):切換器上要出紅記號叫人
function envAutoHalt(st) {
  const h = st && st.report && st.report.halt;
  return !!(h && h.halted && typeof h.source === "string" && h.source && ["web", "user", "flatten", "close_then_unbind"].indexOf(h.source) < 0);   // 同 traytext／schedupdate 的 USER_HALT_SOURCES
}
// 不是人按的暫停在切換器、頂列、標題下用的詞:agent 自己按的急停寫「已暫停下單」(同事件列;Wei 12-16),其他寫 env.st.autoPaused「已暫停」
function envAutoWord(st) { return trAgentHalt(st.report.halt) ? "env.st.agentPaused" : "env.st.autoPaused"; }
/* 切換器一格的內容。回 { money, run, dot: null | "busy" | "bad", word: i18n key | null, sig }。
   sig = 這個「出事」是哪一件(看過才消:切過去就記下 sig,同一件事不再亮紅記號;換了一件才會再亮)。 */
/* Binance 金鑰重查出事了(主行程 binance_link 的 verdict;只有這台電腦有):真錢、單可能送不出去——標題列不可以還寫「自動下單執行中」、
   切換器不可以還亮綠點(設計師必改 6)。只是沒設白名單不算(那不是 verdict)。細節在設定分頁帳戶那一列。 */
function trKeyBad(env) { return env !== "cloud" && typeof CXF !== "undefined" && !!(CXF.bn && CXF.bn.verdict); }
function envCell(env, st, pending) {
  const kind = env === "cloud" ? envCloudKind(st) : "running";
  const out = { money: null, venue: null, run: false, dot: null, word: null, sig: null };
  if (kind === "loading" || kind === "unreach") return out;
  if (kind === "signedOut") { out.word = "env.st.signedOut"; return out; }
  if (kind === "none") { out.word = "env.st.none"; return out; }
  if (kind === "starting") { out.dot = "busy"; out.word = "side.starting"; return out; }
  out.money = envMoney(st); out.venue = trVenueIds(st && st.report)[0] || null;   // venue:視窗標題寫交易所名(Wei 0.0.6:不寫「真錢」)
  if (trMulti(st && st.report)) out.venue = null;   // 多帳戶:標題不寫交易所(「Blave · 這台電腦」;全部模擬才寫「模擬」,設計稽核 r3 §3)
  if (kind === "stopped") { out.dot = "bad"; out.word = "side.stopped"; out.sig = "stopped"; return out; }
  const state = trExecState(st);
  if (state === "setup") { out.word = "cap.pending"; return out; }   // 統一開通中:不是出事、不是在跑
  // 重開沒停住:錢可能正在外面跑,人在另一邊也要看得到(紅短劃 + 詞;看過一次就消,同其他出事)
  if (state === "unconfirmed") { out.dot = "bad"; out.word = "tr.cloud.mayTrade"; out.sig = "unconfirmed:" + String(st.report.reconciler.stopped.at || ""); return out; }
  // 重開停著(B):不是人按的、部位沒人管——同「下單停了,不是你按的」那一級
  if (state === "halted" && trRestartKind(st.report) === "machine") { out.dot = "bad"; out.word = "tr.halted"; out.sig = "restart:" + String(st.report.reconciler.stopped.at || ""); return out; }
  if (state === "halted" && envAutoHalt(st)) { out.dot = "bad"; out.word = envAutoWord(st); out.sig = "halt:" + String(st.report.halt.at || ""); return out; }
  if (state === "dead" && !pending && trDeadKind(st.report) === "died") { out.dot = "bad"; out.word = "tr.s.died"; out.sig = "died:" + String((st.report.reconciler || {}).heartbeat_at || ""); return out; }
  // 雲端有在途的指令:切走也看得到(規格 §1.3)。排在紅短劃後面——出事比「我按的還在路上」更該先講。
  // 詞不可沿用 side.starting(那是主機在開機,不是指令在路上)
  if (env === "cloud" && pending) { out.dot = "busy"; out.word = "env.st.sending"; return out; }
  // 統一登入停了:單全被擋、部位沒人管,同「下單停了」那一級。排在過場後面:按了暫停,過場先講
  if (!pending && st && trPresHeldRun(state, st.report)) { const pc = st.report.president_connect, stop = pc.login_stop; out.dot = "bad"; out.word = "tr.s.presStopped"; out.sig = "pres-stop:" + String((stop && stop.at) || (pc.worker && pc.worker.at) || ""); return out; }
  // 永豐登入停了:同一級(spec §6.1 p-stop)
  if (!pending && st && (typeof trSpHeldRun === "function" && trSpHeldRun(state, st.report))) { const ls = st.report.sinopac_connect.login_stop; out.dot = "bad"; out.word = "sp.st.stopped"; out.sig = "sp-stop:" + String(ls.at || ""); return out; }
  // 讀不到滿 30 分:詞照講「沒有在下單」、不亮綠點;紅記號只給真錢(模擬帳戶同系統匣、通知不叫,設計真畫面複看第 5 條)
  if (!pending && st && trReadFailRun(state, st.report)) { if (st.report.reconciler.outage.venue === "paper") { out.word = "tr.s.notTrading"; return out; } out.dot = "bad"; out.word = "tr.s.notTrading"; out.sig = "read-fail:" + String(st.report.reconciler.outage.since || ""); return out; }
  out.run = state === "running" && !pending && !trFailedIds(st.report).length && !trKeyBad(env);
  return out;
}
/* 標題列的狀態字與主鈕的字用哪個狀態(稽核 N1)。雲端的 alive=false 只代表「我不知道現在怎樣」(連不上、回報過舊),
   不是本機那種「常駐程式不在 = 真的沒在跑」:主機還在運行時,文字用上一份回報**自己說的**狀態(後面由畫面接「最後更新」),
   不可以翻成肯定句「對帳沒有在跑」、把鈕字換成「啟動下單」——用戶會以為雲端沒在下單。
   綠點、切換器的 run、側欄列尾一律不走這裡,維持保守判定(trExecState:不知道就不亮)。 */
const ENV_TRUST_MS = 60 * 60 * 1000;
function envHeadState(st, nowMs) {
  const c = st && st.cloud;
  // 看 !st.alive 而不是 transient/stale:睡眠醒來的那幾秒,主行程已經因為太久沒同步把 alive 壓成 false,但 snapshot 上兩個旗標都還沒立
  if (c && envCloudKind(st) === "running" && !st.alive) {
    // 上一份回報說的話最多信 1 小時(Wei):超過就不再用肯定句,退成「不知道」——數字照留、時間照標,但不說它在下單、也不說它停了。
    // 從來沒成功同步過(last_ok_at 為 0)= 沒有可以信的東西,同樣是不知道
    const link = c.last_ok_at > 0 ? nowMs - c.last_ok_at : Infinity;
    // 連得上、但主機上的回報器停了(stale、非連不上):last_ok_at 每一輪都是新的,量不到「那份回報本身多舊」(稽核 R3)。
    // 回報的年紀用伺服器自己的兩個時間相減(避開這台電腦與伺服器的時鐘差),再加上拿到之後過了多久;兩個年紀取較舊的
    const rep = c.stale && c.reported_at > 0 && c.server_time > 0 ? (c.server_time - c.reported_at) * 1000 + (c.fetched_at > 0 ? Math.max(0, nowMs - c.fetched_at) : 0) : 0;
    const age = link < 0 ? link : Math.max(link, rep);
    return age >= 0 && age <= ENV_TRUST_MS ? trExecState({ ...st, alive: true }) : "unknown";
  }
  return trExecState(st);
}
/* 「連續讀不到」的紅字要不要出(稽核 N2):看離上一次成功同步多久,不是數畫面讀了幾次——主行程失敗後 60 秒才重試,
   畫面每十幾秒讀的是同一份,數次數的話一次網路抖動就會出紅字。三個背景輪詢週期都沒成功才算。 */
const ENV_UNREACH_MS = 3 * 60 * 1000;
function envUnreachAlert(c, nowMs) { return !!(c && c.transient && c.last_ok_at > 0 && nowMs - c.last_ok_at > ENV_UNREACH_MS); }
/* 切換器 A 案(安靜分段):格內只留**一個**記號,掛在圖示右上角。優先序:還沒看過的出事 > 啟動中 > 下單中。
   seenSig = 這一格上次被看過的那件事;同一件事看過就不再亮紅短劃(只消記號,詞還在 title / aria-label 與那一邊的頁面上)。 */
function envCellMark(c, seenSig) {
  if (c.dot === "bad" && c.sig !== seenSig) return "bad";
  if (c.dot === "busy") return "busy";
  return c.run ? "run" : null;
}
// 錢記號與狀態詞不進格內:看得見的那一邊寫在切換器右邊那一句,另一邊的進 title 與 aria-label。回 i18n key(沒有就 null)
function envCellWords(c) { return { money: c.money === "real" ? "tr.mode.real" : c.money === "paper" ? "tr.mode.paper" : null, state: c.word || (c.run ? "tr.autoOn" : null) }; }
/* 標題描述與頂列右邊那一句用的狀態詞,要跟切換器那一格(envCell().word → tooltip / aria-label)是**同一個詞**(設計師 R2-1):
   自動暫停三處都寫同一個詞(envAutoWord)——只有 tooltip 這樣寫的話,紅短劃一消就看不出它不是人按的。回 i18n key;沒有特別的詞回 null(照原本的句子)。 */
function envHeadWord(state, st) {
  if (st && st.cloud && envCloudKind(st) === "stopped") return "side.stopped";
  return state === "halted" && envAutoHalt(st) ? envAutoWord(st) : null;
}
/* 雲端視角、沒有主機可看時的「開通頁」現在是哪一格(規格 §3 的對照表)。兩個來源:主行程 cloud.js 的那一邊(kind)
   與帳號狀態(方案頁的 planView)。剛按下啟動的那幾秒 cloud.js 還說「沒主機」、帳號那邊已經是 starting——任一邊說啟動中就算啟動中。
   回:loading | unreach | starting | out(未登入)| relogin(舊登入要重登)| card(沒綁卡)| start(可以啟動)| unknown(帳號狀態還沒到 / 兩邊對不上) */
function envOpenView(kind, hasTok, pv) {
  if (kind === "loading" || kind === "unreach") return kind;
  if (kind === "starting" || (hasTok && pv === "starting")) return "starting";
  if (!hasTok) return "out";
  if (kind === "signedOut" || pv === "revoked") return "relogin";   // 帳號那一支說登入失效(authState)也算:跟設定 › 帳號與方案同一個狀態
  if (pv === "offer" || pv === "noTrial") return "card";
  if (pv === "payFail") return "repay";
  if (pv === "planOn") return "web";
  return pv === "trial" || pv === "plan" || pv === "included" ? "start" : "unknown";
}
/* 開通頁卡裡每一格的內容(mockup-cloud-empty 方向 A)。err = 這一輪有錯誤句,訊息格讓給它、不再招攬。
   招攬態(沒登入、綁卡、沒方案)才有「其他方案與月價」和含什麼那句;試用與方案有效右上換成日期;扣款失敗換標題。
   右上不擺價格:v3 的價在付款框裡讀報價 */
function envOpenCard(view, pv, v, mo, err) {
  const trial = view === "start" && pv === "trial", pitch = !err && (view === "out" || view === "card" || (view === "start" && !trial));
  // v3 代試用:開主機就結束試用(訊息格那句講了),右上不再掛「試用到」
  const tag = trial && v.d && !(typeof p3TrialV3 === "function" && p3TrialV3()) ? t("env.open.tagTrial", v) : view === "web" && v.u ? t("env.open.tagPlan", v) : "";
  let msg = "";
  if (view === "out") msg = mo && v.t ? t("env.open.trialOffer", v) : "";
  else if (view === "card") msg = !mo || pv !== "offer" ? pvCardFoot(pv, v) : v.t ? t("env.open.offer", v) : "";
  else if (trial) msg = planTrialLine(v);
  // included 只看資料權限:方案到期等續扣那幾小時,沒 API 方案的人也在這格。renderer 拿不到 API 方案旗標,有方案列就不講
  else if (view === "start") msg = !mo ? "" : pv !== "included" ? t("pv.f.plan.m") : acct && acct.plan && acct.plan.tier ? "" : t("env.open.included");
  else if (view === "web") msg = (typeof p3Live === "function" && p3Live()) ? "" : t("env.open.planOn");   // v3:888 階不含主機
  else if (view === "repay") msg = t("env.open.repay" + (acctNoCard(acct) ? "NoCard" : "") + (v.gu ? "" : "NoNum"), v);
  return { head: view === "repay" ? "env.open.failH" : "env.open.h", tag, more: pitch, note: pitch ? t("env.open.lead") : trial && mo && !(typeof p3TrialV3 === "function" && p3TrialV3()) ? t("env.open.trialOff") : "", msg };   // v3:試用中開主機會結束試用、付第一期,不是「不另收」
}
/* 側欄策略列名字前的綠呼吸點——照網頁 stratRunState(Wei 10-14,web 9c1d768c):點 = 這支在配置裡、主機照 K 線週期在算它的訊號。
   ① 剛存進組合的 5 分鐘內先亮(排程 / 首跑 / 回報還在路上);剛移出的 5 分鐘內先熄(回報要下一輪才少掉這個名字)
   ② 在策略組合裡(amounts 有這個 key,金額 0 也算;Wei 10-14)且主機回報有排程(scheduled 讀不到 = 不擋,不把整台的點都熄掉)。不看訊號多久前更新:日線、4h 一天大半時間
      本來就不會動;沒綁交易所也照亮(0.1.24 起訊號照跑)。
   ③ 主機凍結訊號(signals_frozen)期間整個配置都不亮:訊號不會動,亮著就是說謊;舊版沒這欄 = 沒凍結。
   選擇策略框的名字前同一顆點、同一個判定。just = { picked: {name: ms}, removed: {name: ms} }(envJustMark 記) */
const ENV_JUST_MS = 300000;
function envRunDot(name, st, nowMs, just) {
  const g = just && just.picked && just.picked[name];
  if (g && nowMs - g < ENV_JUST_MS) return true;
  const x = just && just.removed && just.removed[name];
  if (x && nowMs - x < ENV_JUST_MS) return false;
  const r = st && st.report;
  if (!r || typeof r !== "object") return false;
  const a = r.config && r.config.amounts;
  // 在策略組合裡就亮(Wei 10-14):amounts 有這個 key 就算,金額 0 也算——runtime 本來就排程金額 0 的成員(_deployed_names「amount 0 included」)
  if (!a || typeof a !== "object" || !Object.prototype.hasOwnProperty.call(a, name)) return false;
  if (r.signals_frozen && typeof r.signals_frozen === "object") return false;
  return Array.isArray(r.scheduled) ? r.scheduled.indexOf(name) >= 0 : true;
}
/* 呼吸點整份的前提:那台機器在跑。這台電腦 = 常駐程式活著(st.alive);雲端 = 主機 running。
   都不成立時不看 ① 的樂觀窗——沒有東西在跑,訊號不會更新 */
function envDotsUp(env, st) { return env === "cloud" ? envCloudKind(st) === "running" : !!(st && st.alive); }
/* 存金額成功後記 ①(同網頁 pfJustPicked / pfJustRemoved):新進組合的名字 = picked(並撤銷它的 removed);移出的 = removed */
function envJustMark(just, stored, sending, nowMs) {
  Object.keys(sending || {}).forEach((n) => { if (!(n in (stored || {}))) just.picked[n] = nowMs; delete just.removed[n]; });
  Object.keys(stored || {}).forEach((n) => { if (!(n in (sending || {}))) { delete just.picked[n]; just.removed[n] = nowMs; } });
  return just;
}
/* 收回 envJustMark 那一次(雲端存檔 ack 回 ok、之後回報卻是 timeout(主機沒套用)或 changed(別處改過)):那一份沒有生效,
   剛加入的不能強制亮、剛移出的不能強制熄,改回照主機回報判(稽核 v026 M2)。before 讀不到(null)= 送出的都當剛加入 */
function envJustUndo(just, before, sent) {
  Object.keys(sent || {}).forEach((n) => { if (!before || !(n in before)) delete just.picked[n]; });
  Object.keys(before || {}).forEach((n) => { if (!(n in (sent || {}))) delete just.removed[n]; });
  return just;
}
// 側欄雲端清單列尾的狀態字:有投入金額的才講,而且只講出事的(已停 / 可能仍在下單);正常在下單由名字前的呼吸點表示,不再寫「下單中」(Wei 09-26,同網頁側欄只有點)
function envStratWord(name, st) {
  const r = st && st.report, a = r && r.config && r.config.amounts;
  if (!a || !(a[name] > 0)) return null;
  const state = trExecState(st);
  return state === "unconfirmed" ? "tr.cloud.mayTrade" : state === "halted" ? "side.cloud.st.halted" : null;
}
/* ── 視角純邏輯到此 ───────────────────────────────────────────── */

/* 每個視角各一份狀態(spec §1.3):分頁、權益曲線的區間與模式、打到一半的金額、過場…各記各的;TR 指向「現在看得見的那一份」。
   跨 await 的流程(送指令、儲存、連接)開頭先 `const S = TR` 抓住自己那一份——等回應的時候用戶可能已經切到另一邊,
   回來的結果不可以寫進另一邊的狀態。 */
function trNewBag(env) {
  return {
    env, api: null, st: null, open: false, tab: null, landed: false,
    view: "tr", poTab: null,       // open 時看得見的是自動下單頁(tr)還是策略組合頁(po;配置 cfg／優化 opt,portfolio.js)
    ct: { edits: {}, basis: {}, sent: null },   // 台指期換執行合約的待存值(trCtPick)/ 換算基準(口數 × 每點價值)/ 雲端送出、報告還沒對上的那一份
    flash: {},                     // 從優化套用金額後剛改過的格子(配置分頁閃一下)
    mg: null,                      // 優化分頁自己的狀態(portfolio.js mgBag)
    just: { picked: {}, removed: {} },   // 側欄呼吸點的 5 分鐘樂觀窗(envJustMark)
    pending: null,                 // { want, until }:按了啟動/暫停之後,等狀態檔自己說它變了(整台)
    pendBy: {}, stops: {},         // 多帳戶:同上,每個帳戶一格(trSlot);暫停意圖的序號(trStopMark)
    reqIds: {},                    // 雲端:cmd → 上一趟的 request_id(重試沿用同一顆;收斂 / 被接受 / 被拒絕就換新的)
    list: [], listLoaded: false, meta: new Map(),     // 回測過的策略與它們的 symbol / market / 是不是 Type C
    edits: {}, save: null, saveErr: null, saveStale: null, saveTimer: null,
    cfgAuto: null, cfgSettles: null,   // 配置頁〔連接帳戶〕之後的自動儲存與開啟動框(portfolio.js cfgAutoCheck,spec connect-autosave)／金額表每一格的離開欄位驗證(trAmountTable 那一份)
    spCx: null, spGo: null, spErr: null, spListing: false, spAdded: null,   // 策略頁頭(portfolio.js):「連接中」{ name, at }／排著的開啟動框 { name, at, chain }／〔儲存〕直送失敗的原因／清單讀取中／剛從金額框加進來的那支 { name, show }
    netOpen: new Set(),            // 部位表「N 支策略」展開的標的(trNetRows):重畫保留,切走分頁清掉
    picked: null,                  // picker 勾的集合(Set);null = 表跟著已存的走。儲存成功 / 還原 / 換帳號清掉

    sent: null, sentAt: 0, sentRep: null, saveUnknownAt: 0,   // 雲端:存完、報告還沒對上的那一份(只在記憶體)/ ack 當下那份報告的時間 / ack 逾時的時間
    reqFor: {}, epoch: null,       // 雲端:cmd → 那顆 request_id 綁的內容 / 上一次看到的帳號世代(cloud.js 的 epoch)
    cxSaved: null, cxPend: null,   // 雲端(S5):金鑰已存到主機、等回報的那一態 / 設定分頁按過重新測試或解除、等回報
    sig: {},                       // 各面板上次畫的資料指紋:沒變就不重畫(輸入框的焦點、捲動位置都留著)
    cx: { busy: false, err: null, retest: false }, unbinding: false,
    exec: { edit: null, err: null, raw: null },   // 下單方式:送出、報告還沒對上的那個值 / 一行錯誤 / TWAP 時長格裡看不懂的原字
    ov: { mode: "equity", days: 30, curve: null, curveErr: false, perf: null, perfErr: false, total: null, gate: null, more: false, flOpen: false, sel: null, ui: [], uiErr: false, uiAt: 0, uiTry: 0, uiSeq: 0, uiReq: null, geo: null, at: 0 },   // curve null = 還沒讀過;total = 起算點之後的總筆數,切區間、讀不到時留著上一次的,null = 不知道(見 trOvPlan);curveErr = 這一輪讀不到(不是「沒有紀錄」);perf null = 沒有這一份(這台電腦)或讀不到(看 perfErr)
    bad: {},                       // 金額輸入框裡看不懂的字(name → true):有任何一格就不給儲存
    raw: {},                       // 輸入框裡打到一半 / 打錯的原字(name → 字):報告重畫時放回去,不換回上一個看得懂的值(設計稽核 B7)
    alertText: "", alertWant: null, alertSrc: null, lastSaid: null, scroll: {},
    sending: {},                   // cmd → 還在飛的那一趟(第二次按不重複送:本機寫指令檔每次都鑄新 id、close_all 不冪等)
  };
}
let TR = trNewBag("local");
const TR_BAGS = { local: TR, cloud: trNewBag("cloud") };
const TRP = { started: false, timer: null, polling: false, again: false };
const ENV = { cur: "local", cloudAt: 0, cloudDirty: true, burst: null, seen: {}, cells: {}, said: {}, sig: {} };
const ENV_POLL_SEEN = 15000, ENV_POLL_OTHER = 60000;
/* 動作後的爆發輪詢窗(同網頁 workspace.html:10372)。雲端寫入的結果只會出現在**主機的下一份報告**裡,
   而那份報告機器端一套用就推上去了(web_bridge.on_command_applied → sync_portfolio,幾秒),
   慢的是這台電腦在讀:主行程每 15 秒去要一次 /cloud/state、畫面再 15 秒才撈到手上那一份 → 實測等 15–30 秒。
   窗期間每一輪都叫主行程重抓,等待縮到約 5 秒(主行程 cloud.js 的 MIN_GAP_MS 就是那個地板:
   cloud-refresh 沒帶 force,所以真正發出去的請求最密就是 5 秒一次,畫面催得再快也追不過它)。
   **窗是時間,不是條件**:報告永遠不來也會到期,到期就回到誠實的等待畫面(標頭那句 + spinner),不會一直轉。
   連續存檔只把到期時間往後推,但總長有上限(BURST_MAX_MS):一直改金額不會變成無限快輪詢。 */
const TR_BURST_MS = 30000, TR_BURST_MAX_MS = 90000;
function trBurstBump(burst, now, ms, maxMs) {
  const b = burst && burst.until > now ? burst : { start: now, until: 0 };   // 上一個窗過期了就是新的一次
  const cap = b.start + (maxMs || TR_BURST_MAX_MS);
  return { start: b.start, until: Math.min(Math.max(b.until, now + (ms || TR_BURST_MS)), cap) };
}
function trBurstOn(burst, now) { return !!burst && burst.until > now; }
// 字串表的漂移閘門(check_shell_strings.js)只認得寫成字面值的 key:會變的 key 走這兩支,每個 key 都以字面值出現一次
const envName = (env) => (env === "cloud" ? t("env.cloud") : t("env.local"));
const envMoneyText = (m) => (m === "real" ? t("tr.mode.real") : m === "paper" ? t("tr.mode.paper") : "");
// 頂列記號與視窗標題用的那個詞(Wei 0.0.6):模擬 = 「模擬」記號,真的交易所 = 交易所名(Binance / OKX…),不再寫「真錢」
const envVenueText = (money, venue) => (money === "paper" ? t("tr.mode.paper") : money === "real" ? trVenueLabel(venue, true) : "");
// 同步的畫面函式借另一邊的狀態跑一次(過場檢查永遠看本機那一份)
function trWith(bag, fn) { const prev = TR; TR = bag; try { return fn(); } finally { TR = prev; } }
const TR_POLL_OPEN = 4000, TR_POLL_IDLE = 15000, TR_POLL_PENDING = 2500, TR_CONFIRM_MS = 60000;
/* 雲端版的「等它自己說它變了」要多久才算沒到。本機是讀自己的狀態檔,秒級;雲端這條鏈是
   ack(最多 20 秒)→ 主機下一次回報 → app 這邊的狀態輪詢(前景 15 秒)。
   回報那一段的權威來源是 `api/blave_agent/systemd/blave-agent-portfolio.timer`:`OnUnitActiveSec=120`,
   而且**沒設 `AccuracySec`**(systemd 預設 1 分鐘)→ 實際落在 120–180 秒,再加那一班自己跑掉的時間。
   最壞鏈 ≈ 155–215 秒,所以 180 秒是落在區間**中間**,不是上緣。取 4 分鐘。
   **寧可久也不要早收**:早收的代價是對一個其實已經執行的暫停講假話,而且每一次逾時都會把 reqIds 清掉
   (見 trPendingCheck)、讓下一次重按變成真的再執行一次;晚收的代價只是鈕多轉一會兒。 */
const TR_CONFIRM_CLOUD_MS = 240000;
const TR_TABS = ["over", "pos", "assets", "hist", "set"];
const TR_TAB_FEATURE = { over: "trade_overview", pos: "trade_positions", assets: "trade_assets", hist: "trade_history", set: "trade_settings" };   // 使用追蹤的名字(feature_used)
const PAPER = "paper", BINANCE = "binance", CAPITAL = "capital";   // 群益:雲端視角走 renderer/capital.js,這台電腦走 renderer/capital_local.js
/* 連接框列得出來的真實交易所(env 名同 cloudcmd.CONNECT_VENUES、網頁 CX_VENUES;群益在 Mac 上跑不起來,不列)。
   pass = 多一格 <ENV>_PASSPHRASE。CX_LOCAL_REAL = 這台電腦綁得了的(runtime local_daemon 放行的那幾家;Binance 以外的金鑰
   由 command_listener._local_real_key_gate 在寫入前讀一次帳戶)。 */
/* ccy = 那家 lib/account_*.py get_equity 回的幣別(字面值;BingX 是動態 row.asset,這裡是它的預設值)。
   讀帳失敗時 runtime 寫 currency: null,畫面靠它推幣別(tests/check_venue_ccy.py 逐支對 lib) */
/* Bitget 閘門 = cloudcmd.BITGET_VERIFIED_MODES = lib/venue_traits.py bitget 列的 verified_modes(tests/check_bitget_surfaces.py 釘住同值)。
   空 = 兩個視角都不列;只開一種 = 說明區講另一種會被拒 */
const BITGET_VERIFIED_MODES = ["classic", "uta"];
/* Bitunix 閘門 = cloudcmd.BITUNIX_VERIFIED_MODES = lib/venue_traits.py bitunix 列(tests/check_bitunix_surfaces.py 釘住同值)。空 = 兩個視角都不列 */
const BITUNIX_VERIFIED_MODES = ["one_way", "hedge"];
/* 磚的順序看下面的 CX_TILE_ORDER,不看這裡的鍵。keyUrl = 「到 X 建金鑰」開的 API 管理頁,沒有就不出那顆鈕;
   不帶語系段(各家自己轉到用戶語系,網頁實測後選的),兩邊同值(tests/check_web_desktop_parity.js)。Bitget 不出這顆鈕(Wei 定案),所以沒有 keyUrl */
const CX_VENUES = { binance: { label: "Binance", env: "BINANCE", ccy: "USDT", keyUrl: "https://www.binance.com/my/settings/api-management" },
  bingx: { label: "BingX", env: "BINGX", ccy: "USDT", keyUrl: "https://bingx.com/accounts/api" },
  okx: { label: "OKX", env: "OKX", pass: true, ccy: "USD", keyUrl: "https://www.okx.com/account/my-api" },
  gateio: { label: "Gate.io", env: "GATEIO", ccy: "USDT", keyUrl: "https://www.gate.com/myaccount/api_key_manage" },
  bybit: { label: "Bybit", env: "BYBIT", ccy: "USDT", keyUrl: "https://www.bybit.com/app/user/api-management" },
  bitget: { label: "Bitget", env: "BITGET", pass: true, ccy: "USDT", modes: BITGET_VERIFIED_MODES },
  stockcoin: { label: "StockCoin", env: "STOCKCOIN", ccy: "USDT" },
  bitunix: { label: "Bitunix", env: "BITUNIX", ccy: "USDT", modes: BITUNIX_VERIFIED_MODES, keyUrl: "https://www.bitunix.com/account/api-management" } };
const CX_LOCAL_REAL = ["binance", "okx", "bingx", "gateio", "bybit", "stockcoin", "bitget", "bitunix"];
/* Hyperliquid(用錢包連接,沒有金鑰欄):= cloudcmd.HYPERLIQUID_VERIFIED_MODES = lib/venue_traits.py hyperliquid 列(tests/check_hyperliquid_surfaces.js 釘住)。
   空 = 磚、幣別都不列;改這個常數就連 cloudcmd 那份一起改;跟網頁比磚的測試只讀上面的字面表,這一家要另外對。開發版接測試網時照開(preload hlTestnet) */
const HYPERLIQUID = "hyperliquid", HYPERLIQUID_VERIFIED_MODES = ["standard"];
const HL_ON = HYPERLIQUID_VERIFIED_MODES.length > 0 || (typeof window !== "undefined" && !!window.blave && window.blave.hlTestnet === true);
if (HL_ON) { CX_VENUES[HYPERLIQUID] = { label: "Hyperliquid", env: "HYPERLIQUID", ccy: "USDC", wallet: true }; CX_LOCAL_REAL.push(HYPERLIQUID); }
/* 雲端主機的 workspace 太舊、lib 還沒開閘的交易所(api /cloud/state 的 config_supports_<id>,同網頁 configSupportsBitget):
   選了就講先更新主機程式、出〔更新雲端主機〕,主鈕停用。這台電腦的 lib 跟 app 同包,不看這個 */
const CX_CLOUD_CFG_GATED = ["bitget", "bitunix", "hyperliquid"];
// Hyperliquid 那一欄 api 另外看人:還沒對這個人開放(hyperliquid_open false)也是 false,那時更新沒有用,不算太舊(按了由 api 回還沒開放;同網頁 hlShown)
const cxCloudBehind = (id) => { const c = (TR_BAGS.cloud.st && TR_BAGS.cloud.st.cloud) || {}; return CX_CLOUD_CFG_GATED.indexOf(id) >= 0 && c["config_supports_" + id] !== true && !(id === "hyperliquid" && c.hyperliquid_open === false); };
const cxVenueOpen = (id) => !Array.isArray(CX_VENUES[id].modes) || CX_VENUES[id].modes.length > 0;
// 磚的順序(網頁同一份,tests/check_web_desktop_parity.js);沒開的那家不在 CX_VENUES 裡,後面的往前補
const CX_TILE_ORDER = ["okx", "binance", "hyperliquid", "bybit", "bingx", "gateio", "bitget", "stockcoin", "bitunix"];
const cxVenuesFor = (env) => CX_TILE_ORDER.filter((id) => CX_VENUES[id] && cxVenueOpen(id) && (env === "cloud" || CX_LOCAL_REAL.indexOf(id) >= 0));
/* 統一期貨入口:0.1.18 藏、統一行情(lib/president_quote 實盤 tick)驗過後開。關著時只藏連接框的下拉那一項,其餘(帳戶列、
   部位頁、狀態句、開通中／開通過的「繼續」鈕)對已綁定的機器照舊。tests/check_shell_connect_venues 讀這個值決定期望清單 */
const PRES_LOCAL_ON = true;
// 這台電腦的下拉列不列統一:旗標開、或這個框是「繼續」帶著 president 進來的(少了那一項 select 會變空白)
const cxPresListed = () => PRES_LOCAL_ON || CXF.venue === "president";
/* 群益本機入口(renderer/capital_local.js:憑證、帳密、開通清單)。0.1.50 開;關掉 = 這台電腦的下拉不列群益,
   已綁的照舊走「繼續」 */
const CAPL_LOCAL_ON = true;
const cxCaplListed = () => CAPL_LOCAL_ON || CXF.venue === CAPITAL;
/* 永豐期貨入口(renderer/sinopac.js:表單、開通清單、帳戶列、頁首、事件列)。= main.js SINOPAC_LOCAL_ON(tests/check_shell_sinopac_local.js 釘兩處相同);
   翻開要跟 runtime 的期貨閘門(venue_traits verified_modes)同一版。關著 = 磚不列永豐,永豐的開通、登入停止、重試那幾態一律不出 */
const SINOPAC_LOCAL_ON = true;
// 不在 CX_VENUES 裡的帳戶(lib/account_paper.py、account_capital.py、account_president.py;永豐旗標開才算)
const TR_VENUE_CCY_OTHER = Object.assign({ paper: "USDT", capital: "TWD", president: "TWD" }, SINOPAC_LOCAL_ON ? { sinopac: "TWD" } : {});
// 讀不到帳戶幣時的退路:那家的固定幣別;自訂交易所查不到 = null(畫面不帶幣別、不出倍數,改講 tr.ccyUnknown)
function trVenueCcy(id) {
  if (Object.prototype.hasOwnProperty.call(TR_VENUE_CCY_OTHER, id)) return TR_VENUE_CCY_OTHER[id];
  return Object.prototype.hasOwnProperty.call(CX_VENUES, id) && CX_VENUES[id].ccy ? CX_VENUES[id].ccy : null;
}

function trEl(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
function trReport() { return (TR.st && TR.st.report) || null; }
/* 主機存的換合約設定(只列跟 SYMBOL 不同的);舊 runtime 沒這欄 = 照 SYMBOL */
function trContracts() { const c = ((trReport() || {}).config || {}).contracts; return c && typeof c === "object" && !Array.isArray(c) ? c : null; }
function trVenueId() { return trVenueIds(trReport())[0] || null; }
function trTwBroker(id) { return id === "capital" || id === "president" || (id === "sinopac" && SINOPAC_LOCAL_ON); }   // 台灣期貨券商(同 trOrderLots 認的那幾家;永豐看旗標)
// 給人看的交易所名:這一版只有模擬交易;其餘 id 首字大寫(同雲端 venueLabel 的退路)
function trVenueLabel(id, short) {
  if (!id) return "";
  if (id === PAPER) return short ? t("cx.paperShort") : t("cx.paper");
  if (id === "capital") return t("cap.venue");   // 群益(雲端 renderer/capital.js、這台電腦 renderer/capital_local.js)
  if (id === "president") return t("pres.venue");   // 統一期貨(這台電腦視角,renderer/president.js)
  if (id === "sinopac" && SINOPAC_LOCAL_ON) return t("sp.venue");   // 永豐期貨(renderer/sinopac.js)
  if (/__a[0-9]{1,3}$/.test(id)) return trAcctName(trReport(), id, (v) => trVenueLabel(v, short));   // 加開的帳戶(<交易所>__aN)寫帳戶名,清單沒有就寫交易所名(= 網頁 venueLabel)
  if (Object.prototype.hasOwnProperty.call(CX_VENUES, id)) return CX_VENUES[id].label;   // Gate.io、OKX:首字大寫會寫錯
  return id.charAt(0).toUpperCase() + id.slice(1);
}
function trIsPaper() { return envMoney(TR.st) === "paper"; }   // 多帳戶整機層每個帳戶都是模擬才算(分類表 C);單帳戶、帳戶視圖 = 那一家是模擬
/* 存金額框的〔模擬〕／〔實盤〕(同網頁 pfIsPaper):只綁模擬交易才寫模擬;綁了任何一家真的交易所就是實盤——
   只看排第一的那家(trIsPaper)時,統一＋模擬同綁會把送到統一的真錢單標成模擬(設計稽核 r2 M2) */
// 多帳戶照選到的那個帳戶(trPoSt):加開的帳戶進不了整機的 trVenueIds,看整機會把真錢帳戶寫成模擬
function trCfPaperOnly() { const st = trPoSt(TR), ids = trVenueIds((st && st.report) || {}); return ids.length > 0 && ids.every((id) => id === PAPER); }
// 部位表判斷交不交易用(trTradesSym):台灣期貨券商 "tw"、連接框那五家與模擬交易 "crypto"、其他(自訂交易所、沒綁)null
function trVenueKind(id) { return !id ? null : trTwBroker(id) ? "tw" : id === PAPER ? "paper" : Object.prototype.hasOwnProperty.call(CX_VENUES, id) ? "crypto" : null; }
function trCcy() { const id = trVenueId(), e = trLiveEntry(trReport(), id); return (e && e.currency) || trVenueCcy(id); }
// 單位:模擬帳戶寫「模擬 USDT」(三通道之一:記號、外框、單位)
function trUnit() { return trCcy(); }   // 「模擬」記號只留頂列與動到錢的確認框標題;單位寫幣別本身(同雲端版)
// 數字後面接帳戶幣;幣別未知(null)就只有數字
function trWithUnit(s) { const c = trUnit(); return c ? s + " " + c : s; }
function trEquity() { const e = trLiveEntry(trReport(), trVenueId()); return trEqOk(e) ? trLiveTotal(e) : null; }
/* 總覽的總權益(同網頁 buildOvStats):多帳戶、全部帳戶 = 每個帳戶加起來,一種幣一段、不換匯(同 trZoneTotals);
   讀不到的不加、名字放 excl。選了一個帳戶 = 那個帳戶的;單帳戶照舊 */
function trOvEquity() {
  const r = trReport();
  if (!trMulti(r) || r.__acct) return { segs: [{ v: trEquity(), ccy: trUnit() }], excl: [] };
  const a = trScopeAcct(r), segs = [], excl = [];
  (a ? [a] : trAcctList(r, (v) => trVenueLabel(v, true))).forEach((x) => {
    const m = trLensRun({ id: x.id }, () => ({ v: trEquity(), ccy: trUnit() }), () => ({ v: null }));
    if (m.v == null) { excl.push(x); return; }
    const sg = segs.find((y) => y.ccy === m.ccy); if (sg) sg.v += m.v; else segs.push(m);
  });
  return { segs: segs.length ? segs : [{ v: null }], excl: a || !segs.length ? [] : excl };
}
function trFmt(v, signed) {
  if (typeof v !== "number" || !isFinite(v)) return null;
  const a = Math.abs(v), dp = Math.abs(a - Math.round(a)) < 0.005 ? 0 : 2;
  const s = a.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  if (!signed) return (v < 0 ? "-" : "") + s;
  return (Math.round(a * 100) === 0 ? "" : v > 0 ? "+" : "-") + s;
}
function trFmt2(v, signed) {
  if (typeof v !== "number" || !isFinite(v)) return null;
  const s = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (v < 0 ? "-" : signed && v > 0 ? "+" : "") + s;
}
function trFmtPrice(v) {
  if (typeof v !== "number" || !isFinite(v) || v <= 0) return null;
  return v.toLocaleString("en-US", { minimumFractionDigits: v < 10 ? 4 : v < 1000 ? 2 : 1, maximumFractionDigits: v < 10 ? 4 : v < 1000 ? 2 : 1 });
}
const tr2 = (n) => String(n).padStart(2, "0");
const trMD = (d) => tr2(d.getMonth() + 1) + "/" + tr2(d.getDate());
// 到期日:台灣那一天(同 api notify date_zh、網頁 ovTwDay);收 epoch 毫秒,讀不出來回 null
function trTwDay(ms) {
  if (typeof ms !== "number" || !isFinite(ms) || ms <= 0 || isNaN(new Date(ms).getTime())) return null;
  const d = new Date(ms + 8 * 3600000);
  return t("tr.ov.twDay", { m: d.getUTCMonth() + 1, d: d.getUTCDate(), mon: new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" }).format(d) });
}
function trStamp(ts) { const ms = trMs(ts); if (ms == null) return "—"; const d = new Date(ms); return trMD(d) + " " + tr2(d.getHours()) + ":" + tr2(d.getMinutes()); }
function trHM(ms) { const d = new Date(ms); return tr2(d.getHours()) + ":" + tr2(d.getMinutes()); }
function trMoneyInto(node, v, signed, ccy) {
  const s = trFmt(v, signed);
  node.textContent = s == null ? "—" : s;
  const c = ccy || trUnit();
  if (s != null && c) node.appendChild(trEl("span", "ccy", c));
}
// 口數字串:整數(取整同機器對帳器 trRoundLots)、負號 U+2212(同 trTwd;輸入框那邊仍走 trFmt 的 hyphen,parse 認的是它);不是數字 null
function trLotsFmt(v, signed) { const s = typeof v === "number" && isFinite(v) ? trFmt(trRoundLots(v), signed) : null; return s == null ? null : s.replace(/^-/, "−"); }
/* 口數「目標」(部位表目標格與「N 支策略」拆解):不取整、最多兩位小數。對帳器取整的是差額(manager/reconciler.py round-half-up),
   不是目標——目標 0.5、實際 1 時差額 −0.5 會賣 1 口,目標格若也取整成 1 就跟差額對不起來(稽核 integ-0124 P2-3) */
function trLotsTgtFmt(v, signed) {
  if (typeof v !== "number" || !isFinite(v)) return null;
  const a = Math.round(Math.abs(v) * 100) / 100;
  return (a === 0 ? "" : v < 0 ? "\u2212" : signed ? "+" : "") + a.toLocaleString("en-US", { maximumFractionDigits: 2 });
}
// 口數格(同網頁 paintVenueLots):整數、可帶正負號、後綴「口」不跟帳戶幣;不是數字 = 「—」
function trLotsInto(node, v, signed) {
  const s = trLotsFmt(v, signed);
  node.textContent = s == null ? "—" : s;
  if (s != null) node.appendChild(trEl("span", "ccy lots", t(trLotsKey(Math.round(v), "tr.lotsUnit", "tr.lotUnit"))));
}
/* 群益口數單的標的(#14):商品名(大台／小台／微台,同金額表)+ 括號帶合約代碼——換月時要對得上券商對帳單。
   只給口數單用(trOrderLots):trCapitalCanon 只看前綴,加密代號也可能剛好以 TX / TM 開頭。認不得回 false */
function trTxfSymInto(node, sym) {
  const raw = trCanonSym(String(sym || "").replace(/@spot$/i, "")), canon = trCapitalCanon(raw), sp = trTxfSpec(canon);
  if (!sp) return false;
  node.appendChild(trEl("span", "sname", t(sp.prod)));
  if (raw !== canon) node.append(LANG === "zh" ? "（" : " (", trEl("span", "mono", raw), LANG === "zh" ? "）" : ")");
  return true;
}
// 口數單的月份合約:orders.jsonl 的 symbol 是帳本 key(TXF),成交的月份在 legs[].resolved_symbol(lib 0.1.13 起),
// 沒成交的單是送單時的合約 legs[].sent_symbol(0.1.45 起;群益只知道別名,不寫);都沒有就用 symbol
function trOrderContract(o) {
  const legs = Array.isArray(o.legs) ? o.legs : [], pick = (k) => { const l = legs.find((x) => x && typeof x[k] === "string" && x[k]); return l && l[k]; };
  return pick("resolved_symbol") || pick("sent_symbol") || String(o.symbol || "");
}
/* 口數單實際的口數:腿上有 sent_qty(實際送出的口數,0.1.45 起)時,成交的腿算成交口數、沒成交的算送出口數。
   整筆 signed_diff 是取整與平倉上限之前的差額(平倉 1 口會寫成 6 口),只在舊列(任一腿沒有 sent_qty)退回它 */
function trOrderLotsQty(o) {
  const legs = Array.isArray(o.legs) ? o.legs : [];
  const q = legs.map((l) => (!l || !(typeof l.sent_qty === "number" && l.sent_qty > 0) ? null
    : typeof l.executed_qty === "number" && l.executed_qty > 0 ? l.executed_qty : l.sent_qty));
  return legs.length && q.every((x) => x != null) ? q.reduce((a, b) => a + b, 0) : Math.abs(typeof o.signed_diff === "number" ? o.signed_diff : NaN);
}
// cols = [[字, class, 單位?, title?]]:整表只有一區時單位寫在欄頭(units spec §9.4);title = 欄頭的原生說明(th 在橫捲容器裡,氣泡會被裁)
function trHead(cols) {
  const thead = document.createElement("thead"), row = document.createElement("tr");
  // 單位放欄名後的括號裡、跟欄名同一個字樣(「金額（USDT）」;zh 全形、en 半形,Wei 10-15)。
  // 有說明的欄頭:字畫虛線底線(停上去看得到原生 title);只剩帳上與優化表的金額兩處,等定案放哪裡
  cols.forEach((c) => { const label = c[2] ? t("tr.colUnit", { label: c[0], unit: c[2] }) : c[0];
    const th = trEl("th", c[1], c[3] ? "" : label); th.scope = "col"; if (c[3]) { const sp = th.appendChild(trEl("span", "th-tip", label)); sp.title = c[3]; }
    row.appendChild(th); });
  thead.appendChild(row); return thead;
}
let trTipSeq = 0;
// 區段標籤上的解釋:觸發點是一顆鈕(鍵盤到得了),氣泡是 app.css 的 .tip
function trTipLabel(cls, text, tip) {
  const frag = document.createDocumentFragment();
  if (!text) { frag.appendChild(document.createTextNode("")); return frag; }   // 沒有字就不畫鈕:空鈕畫不出字,只剩一條孤立的點線底線
  const b = trEl("button", cls + " tr-tipb", text); b.type = "button"; b.dataset.fk = "tip:" + text;   // 重畫後找回同一顆(trPosFocusBack)
  const box = trEl("span", "tip", tip); box.setAttribute("role", "tooltip"); box.id = "tr-tip-" + (++trTipSeq);
  b.setAttribute("aria-describedby", box.id);
  frag.append(b, box); return frag;
}
function trSec(labelNode, acts) { const s = trEl("div", "pf-sec"); s.appendChild(labelNode); if (acts) s.appendChild(acts); return s; }
/* 策略組合區段標籤旁的問號:外開教學頁的那一段(spec portfolio-help-icon §1)。氣泡跟 aria-label 是同一句,
   不掛 aria-describedby、不加 title(讀屏會念兩次)。feature_used 只有 name 一格,哪一顆寫進名字(網頁 GA 改帶 tab) */
/* 區段標籤旁的說明外連(canon strategy-report › 說明文章外連;QA 0159 R4-2):會開瀏覽器的不用「?」(? 只給頁內泡泡),
   改成文字「說明」＋ arrow-up-right,可及名稱補「(在瀏覽器開啟)」、包含可見字;網址帶電腦版說明外連的 src */
function poHelpGroup(label, anchor, fk) {
  const g = trEl("span", "lbl-grp"), hb = trEl("button", "pf-help"); hb.type = "button"; hb.dataset.fk = fk;
  hb.setAttribute("aria-label", t("po.guideAria"));
  hb.appendChild(trEl("span", "", t("po.guide")));
  const NS = "http://www.w3.org/2000/svg", ic = document.createElementNS(NS, "svg");   // Lucide arrow-up-right
  ic.setAttribute("class", "ic"); ic.setAttribute("viewBox", "0 0 24 24"); ic.setAttribute("aria-hidden", "true");
  ["M7 7h10v10", "M7 17 17 7"].forEach((d) => { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); ic.appendChild(p); });
  hb.appendChild(ic);
  hb.addEventListener("click", () => { window.blave.openExternal(docsUrl("portfolio") + "?src=desktop_learn#" + anchor); trackFeature(fk === "po-help-opt" ? "po_help_opt" : "po_help_cfg"); });
  g.append(label, hb); return g;
}
function poCfgSec() { return trSec(poHelpGroup(trTipLabel("label", t("po.secAmounts"), t("tr.zeroMeansOff")), "amounts", "po-help-cfg"), trPickBtn()); }
// 重畫一個面板之前:資料指紋沒變就跳過;焦點在這個面板裡的輸入框時也跳過(打到一半不能被輪詢洗掉)
function trShould(key, box, data) {
  const sig = LANG + "|" + JSON.stringify(data);
  if (TR.sig[key] === sig) return false;
  const a = document.activeElement;
  if (a && a.tagName === "INPUT" && box.contains(a)) return false;
  TR.sig[key] = sig; return true;
}

/* ── 輪詢 ───────────────────────────────────────────── */
// 這支檔比 app.js 先載入(app.js 的開場一路 await,會在後面的 <script> 載入之前就走到 enterWorkspace),
// 所以載入當下不碰 DOM 與 app.js 的東西:接線全部放在第一次 trInit() 裡。
function trInit() {
  if (TRP.started) return; TRP.started = true;
  TR_BAGS.local.api = envApi("local", window.blave); TR_BAGS.cloud.api = envApi("cloud", window.blave);
  trWire(); envWire(); cxWire(); psWire(); trPoll();
}
/* 選單列 / Dock / 結束攔截的字:主行程沒有翻譯表,由這裡依目前語言交過去(換語言時 app.js 的 applyStatic 會再叫一次) */
function trPushLabels() {
  if (typeof window.blave.tradeLabels !== "function") return;
  // 停損沒跟上的通知內文:一句一個 key、這裡接起來(同 api notify 推播句),{venue}／{symbol}／{side} 由主行程 p1Fill 代入
  const PN = { venue: "{venue}", symbol: "{symbol}", side: "{side}" }, pn = (parts) => parts.join(LANG === "zh" ? "" : " ");
  window.blave.tradeLabels({ running: t("tr.autoOn"), paperVenue: t("cx.paperShort"), pause: t("tm.pause"), open: t("tm.open"), quit: t("tm.quit"),
    notifTitle: t("tm.notifTitle"), notifBody: t("tm.notifBody"), pauseFail: t("tm.pauseFail"), phoneHalt: t("tm.phoneHalt"), phoneHaltFail: t("tm.phoneHaltFail"), phoneHaltUnsure: t("tm.phoneHaltUnsure"), phoneHaltUnsureBody: t("tm.phoneHaltUnsureBody"), loginBootTitle: t("tm.loginBoot.title"), loginBootBody: t("tm.loginBoot.body"), pauseUnknown: t("tr.cmdUnknown"), quitTitle: t("tm.quitTitle"), quitBody: t("tm.quitBody"),
    quitGo: t("tm.quitGo"), quitStay: t("tm.quitStay"), ok: t("tm.ok"), hidden: t(window.blave.platform === "win32" ? "tm.hiddenWin" : "tm.hidden"), phoneHiddenTitle: t("tm.phoneHiddenTitle"), phoneHidden: t(window.blave.platform === "win32" ? "tm.phoneHiddenWin" : "tm.phoneHidden"), updateReady: t("tm.updateReady"), restarting: t("tm.restarting"),
    quitTurnTitle: t("tm.quitTurnTitle"), quitTurnBody: t("tm.quitTurnBody"), quitTurnBodyN: t("tm.quitTurnBodyN", { n: "{n}" }), quitQueuedN: t("tm.quitQueuedN", { n: "{n}" }), quitQueuedTitle: t("tm.quitQueuedTitle"),   // 結束攔截:本機 agent 回合還在跑(兩條以上主行程填數字)
    unsavedTitle: t("tm.unsavedTitle"), unsavedBody: t("tm.unsavedBody"), unsavedGo: t("tm.unsavedGo"), unsavedNote: t("tm.unsavedNote"),   // 結束 / 關窗攔截:策略組合有還沒儲存的變更
    presQuitTitle: t("pres.quit.title"), presQuitBody: t("pres.quit.body", { lots: "{lots}" }), caplQuitBody: t("capl.quit.body", { lots: "{lots}" }), presQuitUnknown: t("pres.quit.unknown"), caplQuitUnknown: t("capl.quit.unknown"),   // 結束攔截:統一還有部位(主行程填口數)
    moveTitle: t("tm.move.title"), moveBody: t("tm.move.body"), moveGo: t("tm.move.go"), moveNo: t("tm.move.no"),   // 搬到「應用程式」那一問
    moveAuthExists: t("tm.move.authExists"), moveAuthApps: t("tm.move.authApps"), gotIt: t("src.gotIt"),   // 搬移要系統授權時的提示框(只有「知道了」)
    movePauseFirst: t("tm.move.pauseFirst"), movePauseFirstBody: t("tm.move.pauseFirstBody"), moveClosingBody: t("tm.move.closingBody"), moveClosingUnsureBody: t("tm.move.closingUnsureBody"), moveJobBody: t("tm.move.jobBody"), moveWaitEngine: t("tm.move.waitEngine"), moveTurn: t("tm.move.turn"), moveFail: t("tm.move.fail"),   // 同一種提示框:下單中、平倉中、長工作在跑、引擎還在裝、回合剛開始、搬移失敗
    // 本機 P1 通知的字:跟總覽時間軸同一組(trEventText),只有拒單的註解是通知專用
    ev_halt: t("tr.ov.evHaltAuto"), ev_halt_n: t("tr.ov.evRestartStoppedNote"),   // 本機的 lib 隨 app 出貨:0.1.27 起 HALT 是完全凍結
    ev_order_error: t("tr.ov.evErr"), ev_order_error_n: t("tm.evOrderErrNote"),
    ev_hl_vault_deposit: t("tr.ov.evHlVault"), ev_hl_vault_deposit_n: t("tm.evHlVaultNote"), ev_hl_vault_deposit_no_amt_n: t("tm.evHlVaultNoteNoAmt"),
    ev_order_error_star: t("tm.evCloseAllFail"), ev_order_error_star_acct: t("tm.evCloseAllFailAcct"), ev_order_error_star_n: t("tm.evCloseAllFailNote"),
    ev_execution_interrupted: t("tr.ov.evExecInterrupted"), ev_execution_interrupted_n: t("tr.ov.evExecInterruptedNote"),
    ev_execution_interrupted_hang: t("tr.ov.evHaltAuto"), ev_execution_interrupted_hang_n: t("tm.evExecHangNote", { keys: "{keys}" }),
    ev_execution_interrupted_acct: t("tm.evHangHaltedAcct", { name: "{name}" }), ev_execution_interrupted_acct_n: t("tm.evExecInterruptedAcctNote", { keys: "{keys}" }),
    ev_execution_interrupted_hang_acct: t("tm.evHangHaltedAcct", { name: "{name}" }), ev_execution_interrupted_hang_acct_n: t("tm.evExecHangAcctNote", { keys: "{keys}" }),
    ev_reconciler_hang_halted: t("tr.ov.evHaltAuto"), ev_reconciler_hang_halted_n: t("tm.evHangHaltedNote"),
    ev_reconciler_hang_halted_acct: t("tm.evHangHaltedAcct", { name: "{name}" }), ev_reconciler_hang_halted_acct_n: t("tm.evHangHaltedAcctNote"),
    ev_accounts_runtime_missing: t("macct.amr.title"), ev_accounts_runtime_missing_n: t("macct.amr.unset"),
    ev_accounts_runtime_missing_runtime_n: t("macct.amr.runtime"), ev_accounts_runtime_missing_unset_n: t("macct.amr.unset"), ev_accounts_runtime_missing_venue_n: t("macct.amr.venue"),
    ev_machine_woke: t("tr.ov.evWoke"), ev_machine_woke_n: t("tm.evWokeNote", { d: "{d}" }), ev_machine_woke_held_n: t("tm.evWokeNoteHeld", { d: "{d}" }),
    ev_protect_not_resized: t("tr.ov.evProtectNotResized"), side_long: t("tm.sideLong"), side_short: t("tm.sideShort"),
    ev_protect_not_resized_up_n: pn([t("tm.evProtectLead", PN), t("tm.evProtectGapUp"), t("tm.evProtectRetry", PN)]),
    ev_protect_not_resized_down_n: pn([t("tm.evProtectLead", PN), t("tm.evProtectGapDown"), t("tm.evProtectRetry", PN)]),
    ev_protect_not_resized_partial_n: pn([t("tm.evProtectPartial", PN), t("tm.evProtectPartialFix", PN)]),
    ev_protect_not_resized_rejected: t("tr.ov.evProtectRejected"),
    ev_protect_not_resized_rejected_n: pn([t("tm.evProtectRejected", PN), t("tm.evProtectRejectedRetry"), t("tm.evProtectRejectedFix", PN)]),
    ev_protect_not_resized_rejected_past_n: pn([t("tm.evProtectRejected", PN), t("tm.evProtectRejectedPast"), t("tm.evProtectRejectedFix", PN)]),
    ev_protect_not_resized_rejected_replaced_n: pn([t("tm.evProtectRejected", PN), t("tm.evProtectRejectedReplaced")]),
    ev_protect_not_resized_rejected_gave_up: t("tr.ov.evProtectGaveUp"), ev_protect_not_resized_rejected_gave_up_n: pn([t("tm.evProtectGaveUp", PN), t("tm.evProtectGaveUpStop"), t("tm.evProtectGaveUpFix", PN)]),
    ev_protect_not_resized_locked_full: t("tr.ov.evProtectLockedFull"), ev_protect_not_resized_locked_full_n: pn([t("tm.evProtectLockedFull", PN), t("tm.evProtectLockedFullFix")]),
    ev_protect_not_resized_locked: t("tr.ov.evProtectLocked"), ev_protect_not_resized_locked_n: pn([t("tm.evProtectLocked", PN), t("tm.evProtectLockedFix")]),
    ev_protect_not_resized_unaligned_n: pn([t("tm.evProtectUnaligned", PN), t("tm.evProtectRetry", PN)]),
    ev_protect_not_resized_restored: t("tr.ov.evProtectRestored"), ev_protect_not_resized_restored_n: t("tm.evProtectRestored", PN),
    dur_min: t("tr.ov.durMin", { m: "{m}" }), dur_hour: t("tr.ov.durHour", { h: "{h}" }), dur_hour_min: t("tr.ov.durHourMin", { h: "{h}", m: "{m}" }),
    ev_execution_fallback_market: t("tr.ov.evExecFallback"), ev_execution_fallback_market_n: t("tr.ov.evExecFallbackNote"),
    ev_execution_stuck: t("tr.ov.evExecStuck"), ev_execution_stuck_n: t("tr.ov.evExecStuckNote"),
    ev_machine_restart_stopped: t("tr.ov.evRestartStopped"), ev_machine_restart_stopped_n: t("tm.evRestartStoppedNote"), ev_machine_restart_stopped_paper_n: t("tm.evRestartStoppedNotePaper"), ev_machine_restart_stopped_hl_n: t("tm.evRestartStoppedNoteHl"),
    ev_venue_stops_missing: t("tm.evBitgetNoStop"), ev_venue_stops_missing_n: t("tr.ov.evBitgetNoStopNote"),
    ev_data_gap_exposed: t("tr.ov.evDataGap"), ev_data_gap_exposed_n: t("tm.evDataGapNote"),
    ev_venue_login_blocked: t("tr.ov.evPresStopped"), ev_venue_login_blocked_n: t("tr.ov.evPresStoppedNote"),
    ev_venue_login_blocked_capital: t("tr.ov.evCapStopped"), ev_venue_login_blocked_capital_n: t("tr.ov.evCapStoppedNote"),
    ev_venue_login_blocked_capital_locked_n: t("tr.ov.evCapLockedNote"),
    ev_venue_login_blocked_sinopac: t("sp.ev.stopped"),
    // 永豐登入停了的通知內文照原因(同事件列 trSpStopNote;這裡自己列,主行程的每個 ev_* 都要有字)
    ...Object.fromEntries([["KEY", "sp.err.key"], ["NO_FUTURES", "sp.err.noFut"], ["CERT", "sp.err.cert"], ["CLOCK", "sp.err.clock"], ["NOT_SIGNED", "sp.err.notSigned"],
      ["VERSION", "sp.err.version"], ["UNKNOWN", "sp.err.unknown"]].map(([k, key]) => ["ev_venue_login_blocked_sinopac_n_" + k, t("sp.ev.stoppedNote", { reason: t(key).replace(/[。.]\s*$/, "") })])),
    ev_order_unconfirmed: t("tr.ov.evUnconfirmed"), ev_order_unconfirmed_n: t("tm.evUnconfirmedNote"),
    ev_clock_skew_hold: t("tr.ov.evClockHold"), ev_clock_skew_hold_n: t("tm.evClockHoldNote"),
    ev_tw_entry_hold: t("tr.ov.evTwHold"), ev_tw_entry_hold_n: t("tm.evTwHoldNote"),
    ev_position_left_open: t("tm.evLeftOpen"), ev_order_records_unread: t("tm.evRecordsUnread"), ev_hand_close_broken: t("tm.evHandCloseBroken"), ev_close_book_unclear: t("tm.evCloseMayRemain"), ev_close_seen_filled: t("tm.evCloseSeenFilled"), ev_hand_close_unread: t("tm.evHandCloseUnread"),   // 內文是列上機器寫的那句(p1FromState say);沒寫才用下面的
    ev_position_left_open_n: pn([t("tm.evLeftOpenNote"), t("tm.evLeftOpenNoteDo")]), ev_order_records_unread_n: pn([t("tm.evRecordsUnreadNote"), t("tm.evRecordsUnreadNoteDo")]), ev_hand_close_broken_n: pn([t("tm.evHandCloseBrokenNote"), t("tm.evHandCloseBrokenNoteDo")]), ev_close_book_unclear_n: t("tm.evCloseMayRemainNote"), ev_close_seen_filled_n: pn([t("tm.evCloseSeenFilledNote"), t("tm.evCloseSeenFilledNoteDo")]), ev_hand_close_unread_n: pn([t("tm.evHandCloseUnreadNote"), t("tm.evHandCloseUnreadNoteDo")]),
    ev_order_unconfirmed_close_waits_n: t("tr.err.unconfirmedCloseWaits"),
    ev_tw_clock_unchecked: t("tr.ov.evClockUnchecked"), ev_tw_clock_unchecked_n: t("tm.evClockUncheckedNote"),
    ev_tw_clock_unchecked_unmeasured_n: t("tm.evClockUncheckedUnmeasuredNote"), ev_tw_clock_unchecked_far_n: t("tm.evClockUncheckedFarNote"),
    ev_tw_clock_unchecked_far_halt_n: t("tm.evClockUncheckedFarHaltNote"),
    ev_manual_close_required: t("tm.evCloseIdentity"), ev_manual_close_required_n: t("tm.evCloseIdentityNote"),
    ev_manual_close_required_lag: t("tm.evCloseLag"), ev_manual_close_required_lag_n: t("tm.evCloseLagNote"),
    ev_manual_close_required_queued: t("tm.evCloseQueued"), ev_manual_close_required_queued_n: t("tm.evCloseQueuedNote"),
    ev_manual_close_required_no_fill_n: t("tm.evCloseNoFillNote"),
    ev_close_unconfirmed: t("tm.evCloseNoReport"), ev_close_unconfirmed_n: t("tm.evCloseNoReportNote"),
    ev_halt_hl_agent_gone_n: t("tm.evHaltHlGone"), ev_halt_hl_main_key_n: t("tm.evHaltHlMainKey"), ev_halt_hl_agent_foreign_n: t("tm.evHaltHlForeign"), ev_halt_hl_key_plain_n: t("tm.evHaltHlPlain"),
    ev_halt_unconfirmed_n: t("tm.evHaltUnconfirmedNote"),   // 大寫開頭、不帶標的(標題已帶「· 標的」)
    ev_halt_unexplained_acct: t("tm.evHaltUnexplainedAcct"),   // 只停了一個帳戶:標題寫是哪一個
    ev_unx_check: t("tr.ov.evUnxCheck"), ev_unx_check_any: t("tr.ov.evUnxCheckAny"), ev_unx_unconfirmed: t("tr.ov.evUnxUnconfirmed"),   // 對不上時換的內文(p1UnxNote)
    ev_halt_unexplained: t("tr.ov.evHaltUnexplained"),   // 帳戶對不上(halt.unexplained):標題「部位對不上 · 標的」,內文是機器那句原因
    ev_order_unconfirmed_close_all: t("tr.ov.evUnconfirmedCloseAll"), ev_order_unconfirmed_close_all_n: t("tr.ov.evUnconfirmedCloseAllNote"),
    ev_order_unconfirmed_stuck: t("tr.ov.evUnconfirmedStuck"), ev_order_unconfirmed_stuck_n: t("tr.ov.evUnconfirmedStuckNote"),
    stratOne: t("tr.ov.evStratOne", { name: "{name}" }), stratTwo: t("tr.ov.evStratTwo", { a: "{a}", b: "{b}" }),
    stratMany: t("tr.ov.evStratMany", { name: "{name}", n: "{n}", more: "{more}" }), withStrat: t("tm.evWithStrat", { strat: "{strat}", note: "{note}" }),
    // 選單列兩行狀態、app 選單「顯示」兩項與官網、結束攔截多的那一句、通知標題的前綴(主行程:traytext.js / main.js)
    stDayPnl: t("tm.stDayPnl", { v: "{v}" }), stFills: t("tm.stFills", { n: "{n}" }), stFill: t("tm.stFill"),   // 狀態行尾的當日損益與成交(traytext.dayTail;spec retention-p1 §5)
    lang: LANG, stLocal: t("tm.stLocal"), stLocalOnly: t("tm.stLocalOnly"), noAccount: t("tr.noAccount"), runningZ: t("tr.runningZ"), stCloud: t("tm.stCloud"), stOn: t("tm.stOn"), stPaused: t("tm.stPaused"), stUnknown: t("tm.stUnknown"), stMayTrade: t("tm.stMayTrade"), stLoginStopped: t("tr.s.presStopped"), stReadFailing: t("tm.stReadFailing"), stNotStarted: t("tr.notStarted"),
    // 重複提醒(主行程 remNotify;spec halt-silent-b §4)與句子裡的台灣期貨商短名
    remHaltTitle: t("tm.remHaltTitle"), remHaltSince: t("tm.remHaltSince"), remHaltWhy: t("tm.remHaltWhy"), remHaltUp: t("tm.remHaltUp"), remHaltDown: t("tm.remHaltDown"),
    remUnreachTitle: t("tr.head.readRetry"), remUnreachBody: t("tm.remUnreachBody"), remUnreachBodyCap: t("tm.remUnreachBodyCap"), remBackTitle: t("tm.remBackTitle"), hlLostTitle: t("tr.hl.lostTitle"), hlLostTitleN: t("tr.hl.lostTitleN"), hlLostBody: t("tm.hlLostBody"),
    brokerCapital: t("tr.ov.brokerCapital"), brokerPresident: t("tr.ov.brokerPresident"), brokerSinopac: t("tr.ov.brokerSinopac"),
    moneyPaper: t("tr.mode.paper"), moneyReal: t("tr.mode.real"), venueCapital: t("cap.venue"), venuePresident: t("pres.venue"), pauseLocal: t("tm.pauseLocal"), quitCloudNote: t("tm.quitCloudNote"),
    // Binance 金鑰重查的通知(主行程 binanceNotify):這些事件只會來自這台電腦,{where} 在這裡就填好;{ip} 留給主行程填
    key_ipTitle: t("tm.key.ipTitle", { where: t("env.local") }), key_ipBody: t("tm.key.ipBody", { ip: "{ip}" }), key_rejTitle: t("tm.key.rejTitle", { where: t("env.local") }),
    key_rejSameIpBody: t("tm.key.rejSameIpBody"), key_rejUnknownBody: t("tm.key.rejUnknownBody"),
    key_permTitle: t("tm.key.permTitle", { where: t("env.local") }), key_permBody: t("tm.key.permBody"),
    notifPrefixLocal: t("tm.notifPrefixLocal"), notifPrefixCloud: t("tm.notifPrefixCloud"),
    br_captchaTitle: t("br.need.captcha"), br_captcha: t("br.notif.captcha"),   // 內建瀏覽器:搜尋要過驗證、app 不在前景(主行程 browserNotify)
    // 回合結束的系統通知(主行程 replyCue):內文前綴與空摘錄的字;標題是對話標題,不加「這台電腦：」
    rc_await: t("rc.await"), rc_fail: t("rc.fail"), rc_doneEmpty: t("rc.doneEmpty"), rc_awaitEmpty: t("rc.awaitEmpty"), rc_failEmpty: t("rc.failEmpty"),
    ...Object.fromEntries(TR_MENU_KEYS.map((k) => ["menu" + k.charAt(5).toUpperCase() + k.slice(6), t(k)])) });
}
// app 選單每一格的字(主行程 main.js appMenuTemplate 的 MENU_EN;字串表 menu.x → tm 的鍵 menuX)
const TR_MENU_KEYS = ["menu.about", "menu.services", "menu.hide", "menu.hideOthers", "menu.showAll", "menu.quit", "menu.file", "menu.newTab", "menu.closeTab", "menu.close", "menu.edit",
  "menu.undo", "menu.redo", "menu.cut", "menu.copy", "menu.paste", "menu.pasteStyle", "menu.delete", "menu.selectAll", "menu.view", "menu.local", "menu.cloud",
  "menu.actualSize", "menu.zoomIn", "menu.zoomOut", "menu.fullEnter", "menu.fullExit", "menu.window", "menu.minimize", "menu.zoom", "menu.front", "menu.help", "menu.site", "menu.copyLink", "menu.tabN", "menu.tabLast"];
function trWire() {
  $("tr-tabs").addEventListener("click", (e) => { const b = e.target.closest(".main-tab"); if (b) trSetTab(b.dataset.tab); });
  $("tr-tabs").addEventListener("keydown", (e) => {
    const i = TR_TABS.indexOf(TR.tab);
    const j = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? TR_TABS.length - 1 : -1;
    if (j < 0 || j >= TR_TABS.length || j === i) return;
    e.preventDefault(); trSetTab(TR_TABS[j], true);
  });
  /* 選中態看 aria-current(envShowMain 管它)。導覽項是冪等的(spec p3-0160 R5-11):再點一次只收展開層,不再切回歡迎頁——
     像開關一樣切換,用戶會以為內容不見了。策略組合同 */
  $("tr-nav").addEventListener("click", () => {
    if (!$("tr-nav").hasAttribute("aria-current")) trOpen();
    else sideReclick(null);
  });
  $("po-nav").addEventListener("click", () => {
    if (!$("po-nav").hasAttribute("aria-current")) poOpen();
    else sideReclick(null);
  });
  $("tr-home").addEventListener("click", () => envGoHome());
  // 中欄落到歡迎頁(或雲端的開通頁)與離開,不論走哪一條路(envShowMain、trLeave、libLeave 各自翻 DOM):首頁鈕的 aria-current 與側欄選中跟著
  { const mo = new MutationObserver(() => envHomeSync()); ["main-empty", "cv-empty"].forEach((id) => mo.observe($(id), { attributes: true, attributeFilter: ["hidden"] })); envHomeSync(); }

  window.addEventListener("resize", () => { if (TR.open && TR.tab === "over") { TR.sig.over = null; trPaintOver(); } });
}
async function trPoll() {
  clearTimeout(TRP.timer);
  if (TRP.polling) { TRP.again = true; return; }   // 在途那一輪結束後立刻再跑一次(剛切視角:新的那一邊不必多等一輪才載入清單)
  TRP.polling = true; TRP.again = false;
  const L = TR_BAGS.local, C = TR_BAGS.cloud, S = TR_BAGS[ENV.cur], now = Date.now();
  const burst = trBurstOn(ENV.burst, now);
  try {
    /* 爆發窗:叫主行程真的去重抓一次(它自己有 5 秒地板)。**不 await**——那一支會打網路,postJSON 逾時 20 秒,
       await 它等於把整輪輪詢(含本機那一份狀態)卡住 20 秒:網路斷掉時切回這台電腦會看到凍住的狀態帶。
       抓回來的那一份下一輪(2.5 秒)就讀得到,不必這一輪等它(稽核 B-2) */
    if (burst && typeof window.blave.cloudRefresh === "function") window.blave.cloudRefresh().catch(() => {});
    try { L.st = await L.api.tradeStatus(); } catch (_) { }   // 主行程沒回:下一輪再問,畫面維持上一份
    /* 雲端:這裡問的是主行程手上那一份(不打網路;主行程自己輪詢、自己節流)。看得見雲端時每 15 秒問一次;
       看這台電腦時靠主行程的推送(onCloudState → cloudDirty)+ 60 秒一次,只為了更新切換器那一格。
       app 一開就問第一次:主行程是懶啟動,有人問了才開始輪詢。 */
    // 雲端有在途的指令時每一輪都問(這一支只拿主行程手上那一份、不打網路;主行程自己 15 秒去要一次)
    if (ENV.cloudDirty || trPendAny(C) || burst || now - ENV.cloudAt >= (ENV.cur === "cloud" ? ENV_POLL_SEEN : ENV_POLL_OTHER)) {
      ENV.cloudDirty = false; ENV.cloudAt = now;
      try {
        C.st = await C.api.tradeStatus();
        // 雲端的清單就在那份狀態裡(沒有 I/O):不管現在看哪一邊都跟著換——登出 / 換帳號之後切過去的第一幀不可以是上一個人的策略名(稽核 N5)
        // 清單缺席 ≠ 空清單(S4 §1.1 ②):只有這一份真的帶了 strategies_summary 才算載入——否則存金額會把整個組合移出
        await trLoadStrategies(C);
        C.listLoaded = trCloudListOk(C.st && C.st.cloud && C.st.cloud.strategies_ok, C.list, ((C.st && C.st.report) || {}).config ? C.st.report.config.amounts : null);
        trCloudOwnerCheck(C);
        trSentCheck(C, now);
        if (envCloudKind(C.st) === "signedOut") { C.edits = {}; C.picked = null; C.ov.curve = null; C.ov.ui = []; C.ov.uiErr = false; C.ov.uiAt = 0; C.ov.uiTry = 0; C.ov.curveErr = false; C.ov.perf = null; C.ov.perfErr = false; C.ov.total = null; }   // ui 與 uiErr、curve 與 curveErr 各是一組,一起清
        if (typeof rpCloudPrune === "function") rpCloudPrune(C.list);   // 看著的那支被雲端刪了 / 換了帳號:報告收掉、回自動下單頁
        if (typeof libCloudChanged === "function") libCloudChanged(C.list);   // 策略庫雲端視角的「已安裝」(renderer/library.js):清單多了那支才算下載完成
        if (typeof rpCloudWatch === "function") rpCloudWatch(C.list);   // 開著那支在平台上換了內容(回合結束後才同步到、或網頁發起的回合):補抓
        if (typeof rpWfSync === "function") rpWfSync();   // 雲端主機的 config_supports_wf 翻面:樣本外驗證分頁跟著換(落後態 ↔ 旋鈕)
        if (typeof rpXtSync === "function") rpXtSync();   // config_supports_exec_test 翻面:成交測試的霧跟著換
        // 雲端回 REVOKED／NO_APP_SECRET(authRevoked 讀這份)翻面:左下角帳號那一格換成「登入」、手機圖示收掉(app.js sideCvPaint)
        if (typeof sideCvPaint === "function" && authRevoked() !== ENV.sideRv) { ENV.sideRv = authRevoked(); sideCvPaint(); }
      } catch (_) { }
    }
    // 策略清單另外接:它失敗不能連累狀態,也不能把「沒載入」當成「一支都沒有」(listLoaded 只有成功才會變 true)
    if (S === L && S.open) { try { await trLoadStrategies(S); S.listLoaded = true; } catch (_) { } }
    trWith(L, trPoGone); trWith(C, trPoGone);   // 策略組合看的帳戶被解除了:草稿丟掉(排在 trPendingCheck、畫面之前)
    trWith(L, trPendingCheck); trWith(C, trPendingCheck);   // 兩邊各自的過場都要收(切走了照樣收斂)
    if (typeof spCxCheck === "function") { trWith(L, spCxCheck); trWith(C, spCxCheck); }   // 策略頁「連接中」:帳戶進了報告、路由齊了沒(portfolio.js)
    if (typeof cfgAutoCheck === "function") trWith(L, cfgAutoCheck);   // 配置頁〔連接帳戶〕之後:第一份回報到了自動存、再開啟動框(portfolio.js;只有這台電腦)
    /* **不早收窗**(稽核 B-1):早收那一版只認得 C.pending 與 trAmountsPending,而雲端寫入有三種不經過它們——
       連接交易所(只設 cxSaved)、解除綁定、重新測試(只設 cxPend)——窗一開就被下一輪當場關掉,等於沒開。
       要早收就得把每一種寫入的「等到了」訊號逐一列進來,漏一個就是靜默失效。窗本來就有到期日(30 秒 / 上限 90 秒),
       那才是保證;多幾個請求換「每一種寫入都真的被加速」,划算。 */
    trAutoSeen(L, now); trAutoSeen(C, now);   // 「沒有紀錄超過 10 分鐘」的起點,兩邊各自記
    trPaint();
    envPaintLocalDots();
    if (!$("ps-scrim").hidden) psLive();
    trCfTick();   // 存金額的框開著:會不會送單翻面了就換標題
    if (TR_TWN.wanted) trTwNamesWant();   // 名字表上次沒拿到:表的簽章沒變就不會再走 trTwName,輪詢這裡補問
    if (typeof poAddSync === "function") poAddSync();   // 策略頁首「加到策略組合」↔「到策略組合」
    if (typeof onbPaint === "function") onbPaint();   // 首頁的〔加到策略組合〕跟著狀態檔(renderer/welcome.js;自己有指紋)
    if (typeof upPaint === "function") upPaint();   // 設定 › 關於 的雲端那一行與聊天的更新入口:讀的是這一份雲端狀態
    cxGateSlowSync();
    if (!$("cx-scrim").hidden) cxModalPaint();
    if (typeof tcWaiting === "function" && tcWaiting()) tcTick();   // 達錢在等結果:新的那份一到就畫,不等 tcPoll 的下一拍
  } finally {
    // 排下一輪放在 finally(稽核 N7):畫面函式就算丟例外,輪詢鏈也不能斷——斷了本機的狀態帶與綠點會凍在舊值
    TRP.polling = false;
    const cxOn = !$("cx-scrim").hidden;   // 連接交易所的框開著也算「在看」:剛連上要幾秒內看到已連接
    // 達錢的框或詳情頁在等結果(touchance.js tcWaiting):資料頁開著時本機原本 15 秒一輪,這段收到 2.5 秒(spec loader-2026-12-11 §2.5:不超過 4 秒)
    let tcWait = false; try { tcWait = typeof tcWaiting === "function" && tcWaiting(); } catch (_) { }
    clearTimeout(TRP.timer); TRP.timer = setTimeout(trPoll, TRP.again ? 0 : trStartWaitOn(Date.now()) ? TR_START_POLL_MS : trPendAny(L) || trPendAny(C) || trBurstOn(ENV.burst, Date.now()) || tcWait ? TR_POLL_PENDING : TR_BAGS[ENV.cur].open || cxOn ? TR_POLL_OPEN : TR_POLL_IDLE);
  }
}
function trPollSoon(ms) { clearTimeout(TRP.timer); TRP.timer = setTimeout(trPoll, ms || 0); }
/* 雲端存完的金額對上了沒(S4 §3.2):對上 / 被別處改掉 → 清掉記號、照報告畫;主機不再 running → 清掉。
   逾時**不清**記號、不出紅字(Wei 拍板:ack 已經明確說寫進去了,沒對上只是回報遲了)。
   ack 逾時(結果不明)那一份:過了收斂窗口,再按就是新的意圖——request_id 在那一刻換掉(Wei 拍板)。 */
// 換了人或換了主機、這次沒送:上一份的東西先丟(同輪詢那一道),儲存列講一句。was = 那張表、那個框是誰的哪一台
function trSigninGone(S, was) {
  if (S.epoch != null && S.epoch !== trOwnerEp(S)) trCloudOwnerCheck(S);
  trPoSay(S, trOwnerText(S, was, "save")); if (TR === S && S.open && S.view === "po") poPaintCfg();
}
/* 這一次沒送的那一句。先比登入(「|」前面那段),一樣再看原本是不是別人的團隊主機(換到別隊的也算);主行程擋下、重讀之後還是原本那一份 = 分不出是哪一種。
   kind:"stop" = 暫停與平倉(原本那台可能還在下單,要講去哪裡停)、"save" = 存金額(不叫人再試:再試會存進新的那台)、其他動作不帶 */
function trOwnerText(S, was, kind) {
  const ep = trOwnerEp(S), from = String(was).split("|"), stop = kind === "stop", save = kind === "save";
  if (was == null || ep == null || was === ep) return t(save ? "own.anySave" : stop ? "own.anyStop" : "own.any");
  if (from[0] !== String(ep).split("|")[0]) return t(save ? "macct.signinChanged" : stop ? "own.signinStop" : "own.signin");
  if (save) return t("own.hostSave");
  return from.length > 1 ? t(stop ? "own.teamStop" : "team.accessLost") : t(stop ? "own.hostStop" : "own.host");
}
/* 雲端的確認框記住開框那一刻是誰的哪一台:按下時已經不是就不送、收框、講一句(trOwnerRefuse);框開著時換了由 trCloudOwnerCheck 收。
   ownSay "po" = 講在策略組合的儲存列;ownSent = 框開著是在等已經送出的那一則,收掉就好、不講沒送出;
   ownStop = 這個框(或這一顆)是暫停、平倉;ownAny = 在這台電腦那一邊也開得起來的框(送上雲端)。
   存金額框不走這裡(own: false):它留著框、框裡講、主鈕停用(trCfOpen) */
function trOwned(o) {
  const S = TR_BAGS.cloud, own = trOwnerEp(S), wrap = (x) => (x && x.onOk ? Object.assign({}, x, { onOk: gate(x.onOk, x.ownStop) }) : x);
  const gate = (f, stop) => () => (trSameOwner(S, own) ? f() : trOwnerRefuse(S, own, stop ? Object.assign({}, o.owned, { kind: "stop" }) : o.owned));
  o.owned = { own, title: o.title, say: o.ownSay || null, sent: !!o.ownSent, kind: o.ownStop ? "stop" : null, any: !!o.ownAny };
  delete o.ownSay; delete o.ownSent; delete o.ownStop; delete o.ownAny;
  if (o.onOk) o.onOk = gate(o.onOk);
  if (o.alt) o.alt = wrap(o.alt);
  if (o.choices) o.choices = o.choices.map(wrap);
  return o;
}
// 開著的框(確認框、連接框、出入金那個小框)不是現在這個人、這台主機的了:收掉。還沒按過就講一句;回 true = 講了
function trOwnedDrop(S) {
  const other = cxOwnedDrop(S) || trFlOwnedDrop(S), c = typeof delCtx !== "undefined" ? delCtx : null, w = c && c.owned;
  if (w && w.own !== trOwnerEp(S)) {
    const quiet = w.sent || c.acted;
    delClose(false);
    if (!quiet) { trOwnerTell(S, w.own, w); return true; }
  }
  if (!other) return false;
  trOwnerTell(S, other.own, other); return true;
}
/* 這一次沒有送出:一定要看得到(暫停、全部平倉按了沒送,機器還在交易)。換人之後可能不在自動下單頁,所以用一個只有「知道了」的框;
   別的框開著時退到頁首那一句。w = { title, say, kind, any }(trOwned) */
function trOwnerTell(S, was, w) {
  if (w && w.say === "po") { trPoSay(S, trOwnerText(S, was, "save")); if (TR === S && S.open && S.view === "po") poPaintCfg(); return; }
  const text = trOwnerText(S, was, w && w.kind);
  if (typeof delCtx !== "undefined" && delCtx || (ENV.cur !== "cloud" && !(w && w.any)) || !$("cx-scrim").hidden) { trAlert(text, null, S); if (ENV.cur !== "cloud") srSay(text); return; }
  confirmBox({ title: (w && w.title) || t("env.cloud"), lines: [text], ok: t("cdel.gotIt"), single: true, env: ENV.cur === "cloud" ? "cloud" : undefined, onOk: () => {} });
}
// 主行程先看到換了、沒送:重讀一次再照上面講
async function trOwnerLost(S, own, w) { try { S.st = await S.api.tradeStatus(); } catch (_) { } trOwnerRefuse(S, own, w); }
// 按下時(或主行程)發現不是同一個人、同一台:先把上一份丟掉、收框,再講;框已經講過就不講第二次
function trOwnerRefuse(S, own, w) {
  const told = S.epoch != null && S.epoch !== trOwnerEp(S) ? trCloudOwnerCheck(S) : trOwnedDrop(S);
  if (!told) trOwnerTell(S, own, w);
  trPaint(); trPollSoon(0);
}
// 儲存列那一句「改動沒有儲存」。第一次畫出來才念(paintBar):人在別頁、或框還蓋著時先不念;念過之後離開策略組合頁就清掉(trPoLeft)
function trPoSay(S, text) { S.poGone = text; S.poGoneSaid = false; S.sig.cfg = null; }
function trPoLeft(S) { if (S.poGone && S.poGoneSaid) { S.poGone = null; S.sig.cfg = null; } }
/* 丟草稿之前:正在打字先離開那一格(離開時會把字寫回草稿;整張表在打字時也不重畫,trShould),選擇策略框是替那份草稿勾的也收掉。回 true = 剛才在打字 */
function trDraftLeave(S) {
  const here = S === TR_BAGS[ENV.cur], a = document.activeElement, typing = here && !!a && a.tagName === "INPUT" && $("po-cfg").contains(a);
  if (typing) a.blur();
  if (here && !$("ps-scrim").hidden && psMode !== "mg") psClose();
  return typing;
}
/* 登出 / 換帳號 / 換了主機(trOwnerEp 變了):上一份的在途金額、request_id 都不是這個人、這台的(稽核 #8)。
   回 true = 收掉了一個開著的確認框,而且講過沒送出 */
function trCloudOwnerCheck(C) {
  const ep = trOwnerEp(C), moved = C.epoch != null && ep !== C.epoch;
  if (envCloudKind(C.st) === "signedOut" || moved) {
    trDraftLeave(C); C.edits = {}; C.raw = {}; C.bad = {}; C.a1 = null; C.poSeen = null;
    C.sent = null; C.sentAcct = null; C.allocInflight = null; C.sentRep = null; C.sentBefore = null; C.notApplied = null; C.notAppliedAcct = null; C.save = null; C.saveAcct = null; C.saveStray = false; C.saveErr = null; C.saveUnknownAt = 0; C.reqIds = {}; C.reqFor = {}; C.sig.cfg = null; C.picked = null; C.ct = { edits: {}, basis: {}, sent: null }; C.mg = null;
    // 上一個人的過場與在途那一趟也不是這個人的:不清的話,B 按的暫停會併進 A 那一趟(trSend 單飛)而根本沒送出(稽核 M2)
    C.pending = null; C.pendBy = {}; C.acctErrs = {}; C.sending = {}; C.ub = null; C.exec = { edit: null, err: null, raw: null }; C.cxSaved = null; C.cxPend = null; C.spCx = null; C.spGo = null; C.spErr = null; C.spAdded = null; trAlert("", null, C);
    C.poGone = null; C.ubKeep = null; C.ownPaused = null;
    C.just = { picked: {}, removed: {} };   // 呼吸點 5 分鐘樂觀標記也是上一個人的
    CDEL.gone.clear(); CDEL.busy.clear(); CDEL.ids = {};   // 上一個人的刪除在途 / 壓抑不是這個人的
    // 落點也是上一個人的:A 落歡迎頁之後換成正在下單的 B,要重判成自動下單頁(稽核 v030 P1-1)
    C.landDone = false; C.landWait = false; }
  // 總覽的曲線、績效、筆數、事件也是上一個人的。換一份新的物件:在途那一趟回來時認得出自己過期(trLoadCurve)
  if (moved) C.ov = { ...C.ov, curve: null, curveErr: false, perf: null, perfErr: false, total: null, gate: null, flOpen: false, sel: null, ui: [], uiErr: false, uiAt: 0, uiTry: 0, uiSeq: 0, uiReq: null, geo: null, at: 0 };
  // S5 收斂:「已存到」→ 報告裡長出交易所就換成分頁(讀屏播一次);「已送出、等回報」→ 帳戶讀取時間比送出新 / 解除的那一家消失
  const r = C.st && C.st.report;
  // 模擬帳戶在送出當下就念過「已連接」了(畫面也已經是骨架):報告追上時不再念第二次
  if (C.cxSaved && r && trHasAccount(r)) { const said = C.cxSaved.venue === PAPER; C.cxSaved = null; C.sig = {}; if (!said) srSay(t("cx.connected")); }
  if (C.cxSaved && envCloudKind(C.st) !== "running") C.cxSaved = null;
  if (C.cxPend && r) {
    const readAt = r.account && typeof r.account.read_at === "number" ? r.account.read_at * 1000 : 0;
    if ((C.cxPend.what === "retest" && readAt > C.cxPend.at) || (C.cxPend.what === "unbind" && !trHasAccount(r)) || Date.now() - C.cxPend.at > TR_CONFIRM_CLOUD_MS) { C.cxPend = null; C.sig.set = null; }
  }
  C.epoch = ep;
  return moved ? trOwnedDrop(C) : false;
}
// 主機回報的這支台指期策略現在下哪個合約:config.contracts 有寫就照它,沒寫就是 SYMBOL 自己的(去 R1);不是台指期 = null
function trCtReported(rep, n, list) {
  const c = rep && rep.config && rep.config.contracts && rep.config.contracts[n];
  if (typeof c === "string" && Object.prototype.hasOwnProperty.call(TR_TXF_SPECS, c)) return c;
  const st = (rep && rep.states && rep.states[n]) || {}, x = (list || []).find((y) => y.name === n) || {};
  const sym = String(x.symbol || st.symbol || "").trim().toUpperCase().replace(/R1$/, "");
  return trTxfSpec(sym) ? sym : null;
}
// 存檔那一刻主機回報的金額(「存之前的值」);讀不到 = null(放行規則退回只看相符與 30 秒)
// 多帳戶(acct = 存的那個帳戶):比的是那個帳戶那一欄,不是整機 amounts(機器從 allocations 推的加總)
function trSentBeforeOf(S, acct) {
  const r = S && S.st && S.st.report, c = r && r.config;
  if (acct && c && typeof c === "object") return trAllocCol(c, acct, trAcctLegacy(r));
  const a = c && c.amounts; return a && typeof a === "object" ? Object.assign({}, a) : null;
}
/* 同一個帳戶上一筆存的還沒落地(等回報中,或已經講過「主機還沒套用」):它送出的值與它存之前的值。
   接著再存一次時一起當「存之前的值」——回報先走到上一筆,是主機照順序套用到一半,不是別處改的 */
function trSentPrior(S, acct) {
  const mine = (id) => (id || null) === (acct || null), col = S.sent ? (mine(S.sentAcct) ? S.sent : null) : S.notApplied && mine(S.notAppliedAcct) ? S.notApplied : null;
  return col ? [col].concat(S.sentBefore || []) : [];
}
// 報告裡跟送出那份同一個口徑的金額:整機 amounts;多帳戶存的那個帳戶那一欄
function trSentRepOf(rep, acct) { const c = (rep || {}).config; return acct && c && typeof c === "object" ? trAllocCol(c, acct, trAcctLegacy(rep)) : (c || {}).amounts; }
function trSentCheck(C, now) {
  if (C.saveUnknownAt && now - C.saveUnknownAt > TR_CONFIRM_CLOUD_MS) { delete C.reqIds.amounts; C.saveUnknownAt = 0; }
  // 「主機還沒套用」那一句:金額對上、而且(只換合約那種)合約也真的換過來了才收(稽核:只比金額會在下一輪就被收掉)
  if (C.notApplied) { const rep0 = (C.st || {}).report || {}, nc = C.notAppliedCt;
    const ctOk0 = !nc || Object.keys(nc).every((n) => trCtReported(rep0, n, C.list) === nc[n]);
    if (trSentSettled(C.notApplied, trSentRepOf(rep0, C.notAppliedAcct), 0, null, ctOk0) === "same") { C.notApplied = null; C.notAppliedCt = null; C.notAppliedAcct = null; C.sig.cfg = null; srSay(t("tr.cloud.pendDone")); } }
  if (!C.sent) return;
  const amts = trSentRepOf((C.st || {}).report, C.sentAcct);   // 多帳戶:送出的是那個帳戶那一欄,報告也取那一欄比
  /* 報告又是真相:picker 的草稿交回 stored。比的是送出的那一份(不是報告):那一份就是存的時候的草稿,
     主機沒套用(timeout / 別處改了)時也要放掉,表才會照主機上的值畫;存完之後又勾了別的才留著 */
  const done = () => { const sent = C.sent; C.sent = null; C.sentAcct = null; if (C.ct) C.ct.sent = null; if (C.save === "sent") C.save = null; C.sig.cfg = null; if (!trPickDirty(C.picked, sent, trPickKeep("cloud", C.picked, sent, (C.list || []).map((x) => x.name)))) C.picked = null; };
  if (envCloudKind(C.st) !== "running") { done(); return; }
  const rep = (C.st || {}).report || {}, ctSent = C.ct && C.ct.sent;
  const ctOk = !ctSent || Object.keys(ctSent).every((n) => trCtReported(rep, n, C.list) === ctSent[n]);
  const v = trSentSettled(C.sent, amts, now - (C.sentAt || now), C.sentBefore, ctOk);
  if (v === "wait") return;
  // 30 秒到了還不符:改顯示主機上的值,儲存列那一格講「主機還沒套用」;之後報告對上剛存的那份就收掉那一句
  const pinned = C.sent, pinnedCt = ctSent ? Object.assign({}, ctSent) : null, pinnedAcct = C.sentAcct || null;
  done();
  if (v === "same") { srSay(t("tr.cloud.pendDone")); return; }
  if (v === "timeout") { C.notApplied = pinned; C.notAppliedCt = pinnedCt; C.notAppliedAcct = pinnedAcct; }   // "changed":別處改了,照主機上的值畫,不講主機還沒套用
  // 兩種都不算存成功:ack 那一刻點的燈收回,側欄改照主機回報畫
  if (C.just) { envJustUndo(C.just, C.sentBefore, pinned); ENV.sig.side = null; }
}

/* 金額表要的三件事(標的、合約/現貨、是不是投資組合策略)不在 listStrategies 裡,從 loadStrategy 的 stats 與
   程式碼頂層常數讀;照 mtime 快取,策略沒動就不重讀。分類規則同 runtime 的 strategy_reporter.is_portfolio_stats。 */
async function trLoadStrategies(S) {
  const list = await S.api.listStrategies();
  const out = [];
  if (S.env === "cloud") S.meta = new Map();      // 雲端的 meta 全部來自清單本身、重建不花錢:不留上一個帳號同名策略的標的
  for (const x of list) {
    let m = S.meta.get(x.name);
    if (!m || m.mtime !== x.mtime) {
      // 雲端的清單自己帶著標的與類別(沒有單支策略可讀);合約 / 現貨由主機回報的 states 補
      const d = !x.remote && x.hasBacktest ? await S.api.loadStrategy(x.name) : null;
      const s = (d && d.stats) || {};
      const sym = x.remote ? x.symbol : typeof s.symbol === "string" && s.symbol ? s.symbol : null;
      const mk = /^MARKET\s*=\s*["'](spot|swap)["']/m.exec((d && d.code) || "");
      m = { mtime: x.mtime, symbol: sym, market: mk ? mk[1] : "swap",
            portfolio: x.remote ? !!x.portfolio : !sym && Object.keys(s).some((k) => k.indexOf("benchmark_") === 0),
            universe: x.remote ? [] : trUniverse(d && d.code) };   // 雲端清單不帶組合的標的:雲端的 Type C 看不出來
      m.twd = trIsTwd([sym].concat(m.universe)); m.twdAll = trAllTwd([sym].concat(m.universe));
      S.meta.set(x.name, m);
    }
    out.push({ name: x.name, displayName: x.displayName || x.name, hasBacktest: !!x.hasBacktest, symbol: m.symbol, market: m.market, portfolio: m.portfolio, twd: m.twd === true, twdAll: m.twdAll === true, universe: m.universe || [], srcMarket: x.srcMarket || null });
  }
  S.list = out;
}
/* 已存的金額。**報告明寫 config: null = 主機讀不到設定檔**(可能寫到一半),回 null——不可以退成 {}:
   拿 {} 當底去存,會把主機上的整份組合覆蓋掉。config 是 {}(新機)照常回 {},第一次存要過 */
function trStored() {
  const r = trReport(); if (r && r.config === null) return null;
  // 多帳戶:只有策略組合頁看那一個帳戶的那一欄;整機的呼叫點(啟動框計畫句、補齊單、部位分頁…)照舊整機(程式稽核 P2-1)
  // 帳戶視圖(trAcctLens)的 amounts 已經是那個帳戶那一欄:不再套一次(會把非原本帳戶算成全 0)
  const c = (r || {}).config || {}, acct = TR.view === "po" && !(r && r.__acct) && typeof trPoAcct === "function" ? trPoAcct(r) : null;
  if (acct) return trPoUnread(TR, r) ? TR.poSeen.col : trAllocCol(c, acct, trAcctLegacy(r));
  return c.amounts && typeof c.amounts === "object" ? c.amounts : {};
}
/* 策略組合看的帳戶(多帳戶時一次一個;這台電腦與雲端視角同一套,雲端存 allocations 走 trSend):沒選、或選的不在清單 → 原本那個帳戶(清單第一個) */
function trPoAcct(r) {
  if (!trMulti(r)) return null;
  const list = trAcctList(r); if (!list.length) return null;
  if (trPoUnread(TR, r)) return TR.poSeen.id;
  // 剛新增、回報還沒帶到的那個帳戶照舊選著(不退回原本那個帳戶,程式稽核 P2-2):那一欄全 0,存檔送進新帳戶的 id
  return list.some((a) => a.id === TR.poAcct) || (TR.poAcct && TR.poAcct === TR.poNew) ? TR.poAcct : list[0].id;
}
/* 策略組合的草稿是哪個帳戶的(S.poSeen,上一次看到的那個):那個帳戶被解除後 trPoAcct 會退回第一個帳戶,草稿整組丟掉、講一句(S.poGone,儲存列),
   不然會套到遞補的帳戶上。帳戶還在、用戶沒換,第一個帳戶卻換人了(別處新增了原本那個)→ 留在正在看的這個。回 true = 剛丟掉。
   回報沒帶帳戶清單(derived)時不知道帳戶在不在:留在 poSeen 那個、不給存(trPoUnread)。用戶自己換帳戶的地方要把 poSeen 清成 null */
function trPoGone() {
  const S = TR, r = trReport(); if (!r || r.__acct || trCfgUnread(r)) return false;
  const was = S.poSeen, ep = trOwnerEp(S);   // ep:雲端換了帳號,上一個人的帳戶不算
  const see = () => { const id = trPoAcct(r); return id ? { id, name: trAcctName(r, id, (v) => trVenueLabel(v, true)), ep, col: trAllocCol(r.config || {}, id, trAcctLegacy(r)) } : null; };
  if (trAcctList(r).some((a) => a.derived)) { if (!was) S.poSeen = see(); return false; }
  if (S.saveStray) { S.saveStray = false; S.saveErr = null; S.sig.cfg = null; if (S.save === "failed") S.save = S.sent && S.env === "cloud" ? "sent" : null; }   // 清單回來了:「帳戶狀態剛變了」那一句收掉,草稿留著
  if (S.poNew && trAcctIn(r, S.poNew)) S.poNew = null;   // 回報帶到了:之後不見就是真的不見
  if (was && was.ep === ep && trMulti(r) && trAcctIn(r, was.id) && trPoAcct(r) !== S.poAcct) S.poAcct = was.id;
  S.poSeen = see();
  if (!was || was.ep !== ep || was.id === S.poNew || !trAcctGone(r, was.id)) return false;
  const here = S === TR_BAGS[ENV.cur], typing = trDraftLeave(S);
  const had = [S.edits, S.raw, S.bad, S.ct.edits].some((x) => Object.keys(x || {}).length > 0) || !!S.picked;
  S.edits = {}; S.bad = {}; S.raw = {}; S.picked = null; S.a1 = null; S.ct.edits = {}; S.ct.basis = {}; delete S.reqIds.amounts; S.saveUnknownAt = 0; S.sig.cfg = null;
  if (S.save === "failed") { S.save = S.sent && S.env === "cloud" ? "sent" : null; S.saveErr = null; }   // 那個帳戶上一次沒存成的原因
  if (had) trPoSay(S, t("macct.goneUnsaved", { name: was.name }));
  if (typing) $("po-h").focus();
  return true;
}
// 這個帳戶正在解除:平倉後解除(trUbGateAcct),或直接解除的指令在途、回報還沒跟上(S.ubKeep)
function trPoUnbinding(id) {
  const k = TR.ubKeep;
  return trUbGateAcct(trAcctList(trReport()).find((a) => a.id === id)) || (!!k && k.id === id && Date.now() - k.at < TR_CONFIRM_CLOUD_MS);
}
/* 策略組合(含選擇策略框、策略頁加進策略組合、優化)看的那個帳戶的交易所／幣別／淨值(程式稽核 r2 N6 分類表 B「看範圍帳戶」):多帳戶時是 trPoAcct,
   不是原本那個帳戶——trVenueId 在整機回報上只會是原本那個(加開帳戶 order:false 進不了 trVenueIds),永豐當原本帳戶時替 binance__a3 選策略
   會把加密策略全鎖成「只能下台指期」、幣別寫 TWD。單帳戶、已經在帳戶視圖裡(trPoAcct 在視圖上不准用)→ 照 trVenueId／trUnit／trEquity。
   剛新增、回報還沒帶到的帳戶:交易所照 id,幣別照那一家的固定幣別,淨值不知道 */
function trPoAcctHere() { const r = trReport(); return r && !r.__acct && typeof trPoAcct === "function" ? trPoAcct(r) : null; }   // typeof:同 trStored(只切了部分函式的測試沒有 trPoAcct = 單帳戶)
// 存 acct 的那一次還在等回覆時,策略組合頁已經換到別的帳戶:草稿與儲存列是那個帳戶的,不清、不寫(失敗寫在 acct 自己那一列,trSlotAlert)
function trPoElsewhere(S, acct) { return !!acct && !trWith(S, () => trPoSameAcct(trReport(), acct, trPoAcctHere())); }
function trPoVenue() { const a = trPoAcctHere(); return a ? trAcctVenue(a) : trVenueId(); }
function trPoUnit() { const a = trPoAcctHere(); return a ? trLensRun({ id: a }, trUnit, () => trVenueCcy(trAcctVenue(a))) : trUnit(); }
function trPoEquity() { const a = trPoAcctHere(); return a ? trLensRun({ id: a }, trEquity, () => null) : trEquity(); }
/* 金額已經送到主機、報告還沒把它帶回來(雲端才有這一態:S.sent 只在雲端寫)。
   存檔失敗那一次不算——那時原因行要講失敗,不是講等待(spec-desktop-waiting-states §6)。 */
function trAmountsPending(bag) { const S = bag || TR; return S.env === "cloud" && !!S.sent && S.save !== "failed"; }
/* 等回報等到比平常久:換成帶數字的那一句(照 app.js 的 plan.err.slow + PLAN_SLOW_MS 那個既有形狀,不另造計時器——
   輪詢本來就每 2.5 / 4 秒重畫一次,門檻一過下一輪就換字)。
   常態那一句**不講秒數**:爆發窗之後常態約 5 秒,講了也讀完就結束;而「通常五秒」在兜底那次(推播漏掉、
   等機器自己那班報告)會讓人覺得壞了。數字只在真的慢的時候才相關,那時才出現(spec §2-3)。 */
const TR_PEND_SLOW_MS = 20000;
/* 常態句分兩版(spec §2):Z 那版說「回報進來就能啟動」——鈕真的停用;非 Z 那版只說這一頁的數字還是舊的,
   因為鈕本來就能按、也不擋(按下去機器用的是它手上那一份,那一份已經是新的了:ack 在寫檔之後才送)。
   比平常久的那一句兩版共用。 */
function trPendKey(bag, now, z) {
  const S = bag || TR;
  if (!trAmountsPending(S)) return null;
  if (S.sentAt && (now || Date.now()) - S.sentAt > TR_PEND_SLOW_MS) return "tr.cloud.startPendSlow";
  return z ? "tr.cloud.startPendAmounts" : "tr.cloud.startPendAmountsStale";
}
/* 存完之後又改過了:等回報那一句先收起來(畫面上的數字是他正在打的,不是「舊的」)。
   底稿用 trBase()——等回報期間那是送出的那一份,跟金額表、跟儲存列同一個判準(trAmountTable 的 dirty)。 */
function trAmountsEdited() {
  const base = trBase();
  return base ? trDirty(trNames(), base, TR.edits) || Object.keys(TR.bad).length > 0 || trPickDirty(TR.picked, base, trPickKeep(TR.env, TR.picked, base, trListNames())) : false;
}
/* 金額表的底稿。存完、報告還沒對上時是送出的那一份(雲端 S.sent;兩邊 trAllocPin):報告還是舊的,拿它當底會把剛存的那幾格送回舊值 */
function trBase() { if (TR.env === "cloud" && trSentHere()) return TR.sent; const s = trStored(); return (s && trAllocPin(TR)) || s; }
/* 畫表(開框)那一刻的底稿 was 跟現在的不同:打字時整張表不重畫,別支的金額可能已經在別處改了,照 was 送會寫回去。
   「主機還沒套用」時不算(底稿退回主機上的舊值,was 才是剛存的)。zeroOk = 只多了金額 0 的策略不算 */
function trBaseMoved(was, zeroOk) {
  const now = trBase(), on = (m) => (zeroOk ? Object.fromEntries(Object.entries(m).filter((x) => Number(x[1]) > 0)) : m);
  return !!was && !!now && !trNotAppliedHere() && trSentSettled(on(was), on(now), 0, null) !== "same";
}
/* 雲端存完等回報的那一份是不是現在看的這一欄:多帳戶時記著存的是哪個帳戶(S.sentAcct),等的時候換了帳戶,
   別的帳戶那一欄不拿它當底、不畫灰、不講「主機還沒套用」(那是另一個帳戶的事) */
// 多帳戶那一份只在 trStored 也回那一欄的地方算數(策略組合頁、不在帳戶視圖、看的就是那個帳戶);別處 trStored 是整機,拿一欄當底會錯
function trColHere(acct) { if (!acct) return true; const r = trReport(); return TR.view === "po" && !(r && r.__acct) && typeof trPoAcct === "function" && trPoAcct(r) === acct; }
function trAcctColHere(acct) { return acct ? trColHere(acct) : !(typeof trPoAcct === "function" && TR.view === "po" && trPoAcct(trReport())); }
function trSentHere() { return !!TR.sent && trAcctColHere(TR.sentAcct); }
function trNotAppliedHere() { return !!TR.notApplied && trAcctColHere(TR.notAppliedAcct); }
/* 結束 / 關窗前主行程來問(main.js draftGate,executeJavaScript):兩個視角裡有沒有還沒儲存的策略組合變更——勾選草稿、金額、換合約。
   草稿只在記憶體裡,不另外存(Wei 0.1.26):有就先問一聲再走 */
function trUnsavedAny() { return Object.keys(TR_BAGS).some((k) => trWith(TR_BAGS[k], trUnsaved)); }
// 這一袋的策略組合有沒有沒存的改動(= 儲存列的 dirty:金額草稿、壞字、picker 新勾／取消勾、換合約草稿)。策略頁「有帳戶、沒路由」的〔儲存〕也看它
function trUnsaved() { return trAmountsEdited() || trCtDirty(trNames()); }
/* 表上列哪些(spec-desktop-strategy-picker §6):已存的 ∪ picker 勾的——picked 是 Set 就照它,null 就是已存的 key。
   不再看 hasBacktest:回測過但沒勾的不進表。這台電腦:已存但清單找不到的名字也列(用內部名畫,要移掉去 picker 取消勾選);
   雲端:清單找不到的走 trHidden(表上不列、原樣帶著送——api 讀不到 ≠ 已刪除)。 */
function trNamesOf(picked) {
  const base = picked ? [...picked] : Object.keys(trBase() || {});
  if (TR.env !== "cloud") return base;
  const list = trListNames(); return base.filter((n) => list.indexOf(n) >= 0);
}
function trNames() { return trNamesOf(TR.picked); }
function trListNames() { return TR.list.map((x) => x.name); }
function trDisplay(n) { const x = TR.list.find((y) => y.name === n); return x ? x.displayName : n; }
/* 事件列上的策略名稱(canon notifications §3.1):規則同 api openclaw/strategy_names.clean 一字不差,
   tests/check_web_desktop_parity.js 拿 api 的 CASES 跑這一份。過不了就退代號,不截一半 */
const TR_LABEL_MAX = 40;
const TR_LABEL_TLDS = ["com", "net", "org", "io", "co", "me", "ly", "cc", "gg", "tv", "to", "so", "sh", "gl", "gd",
  "im", "fm", "ai", "app", "dev", "xyz", "top", "vip", "pro", "info", "biz", "link", "site",
  "club", "online", "shop", "tw", "cn", "hk", "jp", "kr", "sg", "us", "uk", "ru"];
// 不帶 u 旗標:/i 才不會把 ſ、K(U+212A)折成 ASCII(api 那邊用 re.A)
const TR_LABEL_URL = new RegExp("://|www\\.|[a-z0-9-]\\.(?:" + TR_LABEL_TLDS.join("|") + ")(?![a-z0-9])", "i");
const TR_LABEL_UNSAFE = /[、;:；：「」\r\n\x0b\x0c\x85\u2028\u2029]|[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u;
const TR_LABEL_FOLD = { "[": "［", "]": "］", "（": "(", "）": ")" };
const trLabelTrim = (v) => v.replace(/^[ \t\u00a0\u3000]+|[ \t\u00a0\u3000]+$/g, "");
function trStratLabel(name, code) {
  let v = typeof name === "string" ? trLabelTrim(name) : "";
  if (!v || (v.startsWith("[") && v.endsWith("]"))) return null;
  if (TR_LABEL_UNSAFE.test(v) || TR_LABEL_URL.test(v)) return null;
  v = trLabelTrim(Array.from(v.replace(/[[\]（）]/g, (c) => TR_LABEL_FOLD[c])).slice(0, TR_LABEL_MAX).join(""));
  return v && v !== code ? v : null;
}
// 事件那一列的策略段:雲端用 api 查好的 strategy_label(讀不到名稱時就是代號),沒有這欄(舊 api、這台電腦的事件)查自己的清單。
// 回 { text, code }:code = 寫的是代號,包 .mono
function trEvStrat(code, apiLabel) {
  if (typeof code !== "string" || !code) return null;
  const name = typeof apiLabel === "string" && apiLabel ? (apiLabel !== code ? apiLabel : null) : trStratLabel(trDisplay(code), code);
  return name ? { text: name, code: false } : { text: code, code: true };
}

/* ── 開/關視圖 ─────────────────────────────────────────── */
async function trOpen(tab) {
  const S = TR;
  // 中欄一次只有一個視圖:先把這一邊的策略報告收掉(各邊各自選中的那支互不影響)
  if (S.env === "local") await stratSelect(null); else if (typeof rpCloudSelect === "function") await rpCloudSelect(null);
  if (typeof libLeave === "function") libLeave(S.env);   // 策略庫也收(renderer/library.js)
  if (typeof rptLeave === "function") rptLeave(S.env);   // 報告也收(renderer/reports.js)
  if (S !== TR_BAGS[ENV.cur]) { S.open = true; return; }   // 等的時候切走了:只記下這一邊是開著的,不碰另一邊的畫面
  if (typeof trOnbReset === "function") trOnbReset();   // 每次進這一頁重判清單空那張卡(§B3;兩個視角都是)
  S.open = true; S.view = "tr"; S.sig = {};
  envShowMain();
  trPaint();
  if (tab && !$("tr-tabs").hidden) trSetTab(tab);   // 指定分頁的入口(之後的通知、狀態帶)一律走 trSetTab:底線、tabindex、面板三件事一起換
  trPollSoon(0);
}
// 離開自動下單／策略組合頁(落回那一邊的歡迎頁)。不帶 env = 這台電腦(app.js 選了本機策略時叫);雲端那一邊另外帶 "cloud"
function trLeave(env) {
  const e = env === "cloud" ? "cloud" : "local", L = TR_BAGS[e];
  if (!L.open) return;
  L.open = false;
  if (ENV.cur === e && typeof trOnbReset === "function") trOnbReset();
  if (ENV.cur === e) { $("tr").hidden = true; $("po").hidden = true; $("tr-nav").removeAttribute("aria-current"); $("po-nav").removeAttribute("aria-current"); }
}
function trRepaint() { TR.sig = {}; TR_BAGS.local.sig = {}; ENV.sig = {}; ENV.cells = {}; trPaint(); if (!$("cx-scrim").hidden) cxModalPaint(); }

/* ── 標題列 / 狀態帶 ───────────────────────────────────────── */
/* 這台電腦還在等狀態檔時,講清楚在等什麼:第一次安裝引擎(daemon 要等它裝完才起得來)/ 更新引擎,其餘「載入中…」。
   讀 engine.js 的主行程安裝快照(ENG.snap,enginesetup.js);字要少 */
function trLoadingText() {
  const s = TR.env === "local" && typeof ENG !== "undefined" ? ENG.snap : null;
  if (s && s.phase === "run") return t(s.kind === "first" ? "tr.loadingEngine" : "tr.loadingEngineUpd");
  return t("tr.loading");
}
/* 空狀態導引這一刻的判斷(trZGuide 的輸入在這裡湊齊):頁首、部位、總覽三處同一份。zv / pend 沒給就照 trPaintHead 同一條算 */
// 選擇策略框有沒存的勾選(Z-draft 的輸入):底稿與 keep 同金額表的 dirty(trAmountsEdited)
function trZDraft() { const base = trBase(); return !!base && trPickDirty(TR.picked, base, trPickKeep(TR.env, TR.picked, base, trListNames())); }
// 整機層(多帳戶)不照原本那個帳戶鎖:任一帳戶下得了就不算鎖(分類表 C);帳戶視圖、單帳戶照那一家
function trZRows(r) {
  if (!TR.listLoaded) return null;
  const any = trMulti(r) && !r.__acct, vid = trVenueId();
  return trPickRows(TR.list, [], (r || {}).can_trade_portfolio === true, !any && vid === PAPER && !trPaperTwOk(), !any && trTwBroker(vid), {}, any ? null : trTwdVenueLock(vid), any ? null : trTwStockSelf(vid));
}
function trZNow(state, zv, pend) {
  const r = trReport() || {};
  if (!zv) { zv = trZView(state, r); pend = trAmountsEdited() ? null : trPendKey(TR, Date.now(), zv.off && !zv.noStart); }
  const zc = trZCase(trReport(), trZRows(r), trZDraft());
  const wait = !trReport() || !TR.listLoaded || trFirstReadPending(r) || trPickOff() || !!pend;
  const g = trZGuide({ zc, pure: zv.reason === "tr.startOffNoAmt" && !zv.noStart, dead: state === "dead" && trDeadKind(r) !== "died", pend, wait, tab: TR.view === "tr" ? TR.tab : null });
  g.zc = zc; return g;
}
// 執行中頂列狀態詞的 tooltip:上次對帳時間(spec trade-header-simplify §6:正常時不寫在狀態列)。沒有快照不出
function trRecTip(state, r) { const ms = state === "running" && r && r.last_reconcile ? trMs(r.last_reconcile.ts) : null; return ms ? t("tr.head.recTip", { t: trStamp(ms / 1000) }) : ""; }
/* 頁首〔到策略組合設定〕(Wei 12-14 裁示 7):暫停中、選了策略金額全是 0,或缺路由又不是解除連接後金額還在(要重新設定金額),不在等存檔回報。
   按下去跳到策略組合、焦點在第一個金額格,不在本頁開框;策略幾支都一樣 */
function trRefillGo(state, zv, pend) {
  const r = trReport() || {};
  return state === "halted" && zv.off && !pend && !trMulti(r) && (trSetupZ(r) || (trUnrouted(r).length > 0 && !trReroute(r)));
}
/* 頁首那顆該按的鈕:trPaintHead 畫的、原因句「先核對再按「{btn}」」講的,同一份判斷(r2 稽核 M7;同網頁 pfHaltUnxBtn)。
   gv / pend 沒給就照 trPaintHead 同一條算。回 { zg, key }:zg = 導引(trZNow,〔到策略組合設定〕蓋上去);key = 畫面上那顆的字——
   啟動停用時是導引鈕(選擇策略、設定金額、到策略組合設定…;霧開著時是霧上那顆),其餘一律啟動下單(帳戶確認、重開沒確認停住時主鈕字不是
   「先核對再按」的那顆;同網頁 pfHaltUnxBtn 退回 pfStart) */
function trHeadBtn(state, gv, pend) {
  const r = trReport() || {};
  if (!gv) { gv = trGoView(state, r, TR.pending, Date.now()); if (trFailStopped(state, r)) gv.zv.reason = null; }
  const zv = gv.zv;
  if (pend === undefined) pend = trAmountsEdited() ? null : trPendKey(TR, Date.now(), zv.off && !zv.noStart);
  const zg = trZNow(state, zv, pend);
  if (trRefillGo(state, zv, pend)) { zg.btn = "tr.goCfgSet"; zg.fill = true; zg.zc = "amt"; zg.reason = null; }   // 到策略組合、焦點在第一個金額格(trZGo "amt");原因已在狀態句
  // 帳戶視圖(選了帳戶的頁首句):主鈕是 trPaintScopeBtn 畫的〔啟動下單〕,原因句「先核對再按「{btn}」」跟著它
  if (r.__acct) return { zg, key: "tr.start" };
  return { zg, key: zv.off && zg.btn ? zg.btn : zv.off && zg.fogOn ? TR_ZCASE_BTN[zg.fog] : "tr.start" };
}
function trZVars(key) { return key === "tr.startOffNoVenueStrat" ? { venue: trVenueLabel(trVenueId(), true) } : null; }
// 下單程式在跑、沒有金額(spec §6-2):缺的是策略還是金額分開講;有金額但這家下不了、沒路由的照舊那一句
function trRunZText(r) {
  const zc = trZCase(r, trZRows(r), trZDraft());
  return zc === "draft" ? t("tr.runningZDraft") : zc === "pick" ? t("tr.runningZPick") : zc === "noStrat" ? t("tr.runningZNoStrat") : zc === "noVenue" ? t("tr.runningZNoVenue", { venue: trVenueLabel(trVenueId(), true) })
    : zc === "amt" ? t("tr.runningZZero") : t("tr.runningZ");
}
/* 狀態句拆段(spec-paused §2.4):頂列與標題下都從這一份來,不另判(§3)。
   top = 頂列短詞;lead = 標題下開頭那段狀態詞(頂列有詞時不畫);tail = 原因、時間與出口;fail = 讀帳失敗前綴(只在標題下);bad = 頂列接「串接失敗」。
   狀態寫在同一句話裡、帶出口的(異常停止、下單機起不來、登入已停止…)lead 給 null、整句放 tail:拆了文法會斷、出口跟著不見(規則 1) */
function trStateParts(state) {
  const r = trReport() || {}, rec = r.reconciler || {};
  const P = (top, lead, tail) => ({ top: top || "", lead: lead || null, tail: tail || "", fail: null, bad: false });
  // 雲端:主機停機就講停機(心跳那一句在這裡沒有意義);主機那一輪沒回報成功 = 讀不到,不沿用寫死「這台電腦」的那兩句
  if (TR.env === "cloud") {
    if (envCloudKind(TR.st) === "stopped") return P(t("side.stopped"), t("side.stopped"));
    if (state === "unknown") return P(null, null, t("tr.cloud.unknown"));
  }
  // 過場中講過場(設計師 A-2):不能一邊亮綠點一邊寫「對帳沒有在跑」
  // 帳戶範圍的過場只講那個帳戶自己的;全部帳戶時寫在帳戶表那一列
  const fly = trPendHere(r);
  if (fly) { const w = fly.want === "halted" ? t("tr.stopping") : fly.want === "acct" ? t("tr.acct.confirming") : t("tr.starting"); return P(w, w); }
  // 常駐程式不在跑:誠實講,並給出口(重試中 / 起不來請重開 Blave)。灰字,同其他故障
  const down = trHostDown(TR.st, Date.now());
  if (down === "lock") { const k = TR.st.lockRetry; return P(t("tr.hostShort"), null, t("tr.hostLock", { n: Math.max(1, Math.min(Number(k.attempt) || 1, 99)), max: Math.max(1, Math.min(Number(k.max) || 4, 99)) })); }
  const zS = trNoAmounts(r) && !trRestartUnconfirmed(r);   // Z:狀態句不叫人按停用的「啟動下單」(v2 §9-1)
  if (down) return P(t("tr.hostShort"), null, down === "retry" ? t(zS ? "tr.hostRetryZ" : "tr.hostRetry") : t("tr.hostDown"));
  // 第一份報告還在路上:通用的「載入中…」只有在「不知道在等誰、多久、會不會自己好」時才該用,這裡三件事都知道(spec §1 規則 5)
  if (state === "loading") return P(null, null, TR.env === "cloud" ? t("tr.cloud.hdFetching") : trLoadingText());
  if (state === "unknown") return P(null, null, t("tr.unknown"));
  // 永豐(這台電腦):登入停了 = 紅記號那句,出口在主鈕旁的〔重新登入〕;自動重試中 = 下一次重試的時刻,沒有鈕(spec §6.1)
  // 兩個視角同一句(spec §1.2 雲端流程逐字同;設計稽核 M3)
  if ((typeof trSpHeldRun === "function" && trSpHeldRun(state, r))) return P(t("sp.st.stopped"), null, t("sp.head.stopped"));
  if (state === "running" && trVenueIds(r).indexOf("sinopac") >= 0) { const at = (typeof trSpRetryAt === "function" ? trSpRetryAt(r, "sinopac") : null); if (at !== null) return P(t("sp.st.retry"), null, t("sp.head.retry", { time: (at > 0 && typeof spHm === "function" && spHm(at)) || "—" })); }
  const hlLost = state === "running" && typeof trHlLostHere === "function" ? trHlLostHere(r) : null;
  if (hlLost) return P(trHlLostTitle(r, hlLost), null, t("tr.hl.lostHead"));
  // 統一登入逾時、等下一次(排法同上面永豐那句);登入停了的不算(trAcctWait)
  const pr = state === "running" ? trVenueIds(r).find((id) => /^president/.test(id) && trVenueWait(r, id) === "retry") : null;
  if (pr) return P(t("sp.st.retry"), null, t("pres.head.retry", { time: spHm(trWaitAt(r, pr)) || "—" }));
  if (trPresHeldRun(state, r)) return P(t("tr.s.presStopped"), null, t(TR.env === "cloud" ? "tr.presStoppedCloud" : "tr.presStopped"));   // 不接「串接失敗」前綴,出口在主鈕旁的〔重新登入〕
  // 狀態詞與後果在同一句(「沒有在下單，停損也不執行」),整句放 tail:頂列只講「沒有在下單」,標題下講全句。登入停了有出口,排在它後面
  if (trReadFailRun(state, r)) return P(t("tr.s.notTrading"), null, trReadFailText(r));
  if (state === "setup") return P(t("cap.pending"), trVenueLabel(trVenueIds(r)[0], true) + " · " + t("cap.pending"));   // 開通中(統一／群益本機):不接「串接失敗」前綴、不講已暫停;交易所名已在頂列記號裡
  // 雲端剛存了金鑰 / 模擬帳戶、主機還沒回報(S5):標頭不跟內文打架——「連接中…」,過了上限「沒有收到主機確認」(v2 §5)
  if (state === "noaccount" && TR.env === "cloud" && TR.cxSaved) return P(null, null, trCxSavedStale(TR.cxSaved, Date.now()) ? t("tr.cloud.hdNoConfirm")
    : trCxAssumed(TR.cxSaved, Date.now()) ? t("tr.cloud.hdFetching") : t("tr.cloud.hdConnecting"));
  if (state === "noaccount") return P(null, null, trNoAccountStopped(r) ? t("tr.head.noVenue") : t("tr.noAccount"));
  // 下單程式在跑、但沒有任何策略設金額(§8):不寫「自動下單執行中」——那讀起來像在照策略下單
  const on = state === "running" ? t("tr.s.on") : null;
  let p = P(on, t("tr.autoOn"));
  if (trNoAmounts(r)) { p = P(on, ...trLeadCut(t("tr.runningZ"))); p.z = true; }
  // 帳戶視圖、新增後還沒心跳:頁首寫「開通中」(runtime 不再等它寫「沒有在下單」),不講執行中(spec multi-account-manage §0 H3 第 4 點)
  const wk = state === "running" && r.__acct && r.__starting !== "nobeat" ? trVenueIds(r).map((id) => trVenueWait(r, id)).find(Boolean) : null;
  if (wk) { const w = trAcctWord(wk); p = P(w, w); }   // 連接中、重試登入、等開盤:跟帳戶列、選單同一個詞
  else if (state === "running" && r.__acct && r.__starting) { const w = t(r.__starting === "nobeat" ? "tr.s.notTrading" : "cap.pending"); p = P(w, w); }
  // 主機重開、沒能確認停住:狀態詞「可能仍在下單」+ 紅字原因行(先暫停、再更新)。不提早 return:讀帳失敗的前綴照樣要接
  if (state === "unconfirmed") p = P(t("tr.cloud.mayTrade"), t("tr.cloud.mayTrade"), t("tr.cloud.restartUnconfirmed"));
  /* 已暫停一律帶原因行(常駐、不截斷):重開過 = 什麼單都不下(B,優先);HALT = 不開新倉、平倉停損照走(A)。
     兩者同時成立(先按暫停、之後又重開)講 B——那時「平倉照常」已經不成立 */
  // 暫停中又遇到統一登入停了:平倉與停損也送不出去,不接 HALT 那句「平倉照常」(設計複查 v045 R3)
  // 帳戶視圖、舊版新增後留下的暫停:照一般暫停(機器的英文原因不印)
  else if (state === "halted" && r.__acct && !r.__mhalt && r.halt && r.halt.source === "account_added") p = P(t("tr.halted"), t("tr.halted"), trNoAmounts(r) ? t("tr.head.needAmt") : "");
  else if (state === "halted" && trVenueIds(r).indexOf("president") >= 0 && trPresLoginHeld(r, "president")) p = P(t("tr.halted"), t("tr.halted"), t(TR.env === "cloud" ? "tr.presStoppedCloud" : "tr.presStoppedHalted"));
  else if (state === "halted" && trVenueIds(r).indexOf("sinopac") >= 0 && typeof trSpLoginHeld === "function" && trSpLoginHeld(r, "sinopac")) p = P(t("tr.halted"), t("tr.halted"), t("sp.head.stoppedHalted"));   // 永豐登入停了:平倉也送不出去,不接 HALT 那句「平倉照常」
  else if (state === "halted") { const rk = trRestartKind(r), ask = trAcctAsk(r), done = !trBookHold(r) && TR.acctDone && (TR.acctDone.outcome === "kept" || TR.acctDone.outcome === "reset");
    // 解除連接後又連回來、金額全是 0:對帳器被停掉的樣子像剛重開,但這是暫停、要講停損也不跑(spec trade-header-simplify §7),不落「尚未啟動」
    if (!ask && !done && trAppRestartQuiet(r) && !(trHeadSimple(r, TR.acctDone) && /^(?:exchange unbound|venue rebind)/.test(String((r.halt && r.halt.reason) || "")))) p = P(t("tr.s.off"), t("tr.notStarted"));
    else { const hw = envHeadWord(state, TR.st), w = ask ? t("env.st.autoPaused") : done || rk || (hw !== "env.st.autoPaused" && hw !== "env.st.agentPaused") ? t("tr.halted") : t(hw);
      // 一行的那幾態(trHeadSimple):整句放 tail,狀態詞「已暫停」照寫在句首(同網頁,設計複看必改 3),後果黏在它後面不拆
      const sc = r.__acct ? null : trScopeAcct(r), hs = trHeadSimple(r, TR.acctDone, sc), why = hs ? "" : trHaltReasonText(r, TR.acctDone, () => trHeadBtn(state).key);
      // 讀帳類暫停整句放 tail(spec halt-silent-b §3 與檔尾補註):開頭一律「已暫停，停損也不執行」(tr.head.pausedAll),只有舊 lib(沒凍結、holds_all 不是 true、
      // 對帳器活著)又讀得到時平倉停損照走,只寫「已暫停」(同網頁 9c4865fea oldUp);原因句接「一度讀不到，現在正常」或「讀不到{V}帳戶」
      const hr = !hs && !ask ? trHaltRead(r) : null, rt = hr ? trHaltReadText(hr) : "", rd = !!rt && why.slice(-rt.length) === rt;
      const oldUp = rd && hr.up && !trHaltFreeze(r) && r.halt.holds_all !== true && trRecAlive(r);
      p = hs ? P(w, null, trHeadLeft(hs.text, sc ? trAcctLens(r, sc.id) : r)) : rd ? P(w, null, t(oldUp ? "tr.halted" : "tr.head.pausedAll") + " · " + why) : P(w, w, why); p.tip = hs ? hs.tip : null; p.read = rd; } }
  // 「尚未啟動下單」講的是狀態、不是叫人按鈕(§12:不需要 Z 變體);「停了、不是你按的」在 Z 時去掉尾巴
  // 帳戶視圖(trAcctLens):只有這個帳戶的對帳器停了,寫跟列上同一個詞;不寫「尚未啟動」
  else if (state === "dead") p = trDeadKind(r) === "died" ? P(t("tr.s.died"), null, t(r.__acct ? (rec.heartbeat_at ? "macct.died" : "macct.diedNoT") : zS ? "tr.diedZ" : "tr.died", { t: rec.heartbeat_at ? trStamp(rec.heartbeat_at) : "—" }))
    : r.__acct ? P(t("tr.s.notTrading"), t("tr.s.notTrading"), rec.heartbeat_at ? t("tr.lastRun", { t: trStamp(rec.heartbeat_at) }) : "")
    : P(t("tr.s.off"), t("tr.notStarted"), rec.heartbeat_at ? t("tr.lastRun", { t: trStamp(rec.heartbeat_at) }) : "");
  // 在跑、統一有口在倉(只在這台電腦、Windows):同一句尾接「電腦保持清醒」——設計師裁定 A,不另立橫幅、不講「不會平倉」
  else if (!trNoAmounts(r) && TR.env === "local" && window.blave.platform === "win32") { const lots = presHeldLots(r); if (lots > 0) p.tail = t("tr.presAwake", { n: lots }); }
  // 統一、群益下單程式剛起來、第一筆帳戶回報還沒回來:中性句,不講失敗也不講「尚未啟動」(讀到帳戶或寬限過後照舊;對帳器自己掛了的照講)
  if (state === "dead" && trDeadKind(r) !== "died" && (trPresBooting(r, Date.now()) || trCaplBooting(r, Date.now()))) return P(t("tr.presBooting"), t("tr.presBooting"));   // 頂列同一句,標題下去掉後沒字(設計落地稽核 M1;Wei 裁定用 tr.presBooting)
  // 執行中、休市還沒讀到帳戶:狀態詞不換(跟昨晚有讀到的人同一句),後面接幾點自動連上。沒設金額、開通中那兩種整句照舊
  if (state === "running" && !p.z && !(r.__acct && r.__starting)) { const wl = trVenueIds(r).map((id) => trWaitLine(r, id)).find(Boolean); if (wl) p.tail = [p.tail, wl].filter(Boolean).join(" · "); }
  // 讀帳失敗標在狀態行最前面(細節在 設定 分頁的帳戶段);頁面與暫停鈕照常在。頂列接短詞 cx.failShort(en 版 IP 會被省略號切掉)
  // 失敗而且下單程式沒在跑:整句換成帶出口的那一句(到「設定」),不把三個狀態串成一串(設計稽核 desktop-10-08 #7)
  // 讀帳類舊暫停那兩句本身就在講讀不讀得到:不接「串接失敗」(串接失敗暗示要自己修;spec halt-silent-b 網頁複看第 3 題)
  const bad = !p.read && trHeadFailed(r, trKeyBad(TR.env), TR.scope);
  // 例外:全部帳戶、有一筆單可能已成交——「不要手動補單」要留著(ma-manage R7.12 補裁一、R7.13)
  const keepUnconf = state === "halted" && trWholeFailed(r) && trHaltUnconfirmedSym(r.halt) !== null;
  if (bad && !keepUnconf && trFailStopped(state, r)) { const q = P(p.top, null, t("cx.failStopped")); q.bad = true; return q; }
  if (bad) { p.fail = t("cx.failShort"); p.bad = true; }
  return p;
}
// 固定格式「狀態詞 · 其餘」的字串(tr.runningZ* 兩語都是)切成 [lead, tail];不是拿頂列短詞去比對
function trLeadCut(s) { const i = s.indexOf(" · "); return i < 0 ? [null, s] : [s.slice(0, i), s.slice(i + 3)]; }
// 整句:讀屏、title、TR.lastSaid 與沒有頂列詞時看得到的那一行
function trStateJoin(p) { return [p.fail, p.lead, p.tail].filter(Boolean).join(" · "); }
// 頂列那一句:不帶時間、不帶出口。沒連交易所、讀取中、讀不到不出(trTbHas)
// 策略組合頁(多帳戶)頂列那一格的狀態詞:觸發器選的帳戶(trPoAcct)那一個,跟選單列尾同字(設計稽核 r3 R4)。不是這一頁、單帳戶、讀不到這個帳戶的狀態 → ""(照整機)
function trPoTbWord(has) {
  const r = trReport(); if (!has || TR.view !== "po" || !r || r.__acct || !trMulti(r)) return "";
  const id = trPoAcct(r), a = trAcctList(r, (v) => trVenueLabel(v, true)).find((x) => x.id === id), w = a ? trAcctRowView(TR.st, a).word : "unknown";
  return w === "unknown" ? "" : trAcctWord(w);
}
function trTbHas(state) { return state !== "noaccount" && state !== "loading" && state !== "unknown" && (!!trVenueId() || trHasAccount(trReport())); }   // 多帳戶:原本那個帳戶沒連、加開的連著也算(分類表 C)
// 雲端主機在跑、但這一刻連不上或回報過舊:envHeadState 沿用上一份回報,頂列與切換器那格不能因此講「執行中」——同系統匣「讀不到狀態」(稽核 B1)
function trTbUnsure() { const c = TR.env === "cloud" && TR.st && TR.st.cloud; return !!c && envCloudKind(TR.st) === "running" && (!TR.st.alive || !!c.transient || !!c.stale); }
// 例外:上一份回報說「可能仍在下單」就照講(危險詞不降級,稽核 B3)
function trTbText(state, p) { return !trTbHas(state) ? "" : trTbUnsure() && state !== "unconfirmed" ? t("tm.stUnknown") : trStateShort(p || trStateParts(state)); }
function trStateShort(p) { return p.bad ? t("cx.failShort") + (p.top ? " · " + p.top : "") : p.top; }
/* 看著一個帳戶(帳戶層):狀態詞就是帳戶表那一列的詞,只寫一個;後面只接要動作的那一句(設計稽核必修 7;= 網頁 pfScopeBits)。
   指令在途、還沒讀到、帳戶表也寫「—」的照原句。不是帳戶視圖回 null */
function trScopeParts(p) {
  const r = trReport(); if (!r || !r.__acct || r.__mhalt) return null;
  const keep = TR.st, W = keep && keep.whole; if (!W || trPendHere(r)) return null;
  let v = null, why = "", say = "", hl = false;
  TR.st = W;
  try { const a = trAcctList(W.report, (x) => trVenueLabel(x, true)).find((x) => x.id === r.__acct); if (a) { v = trAcctRowView(W, a); why = trAcctWhy(a, v.word); hl = a.venue === "hyperliquid"; say = v.word === "auto" ? trHlHaltSay(W.report, a) : ""; } } finally { TR.st = keep; }
  if (!v || v.word === "unknown") return null;
  const w = trAcctWord(v.word), out = (tail, lead) => ({ ...p, top: w, lead: lead === undefined ? w : lead, tail: tail || "", fail: null, bad: false, z: false });
  // 讀不到帳:頁首接同一句短句;Hyperliquid 自動暫停照舊寫整句,找不到私鑰的那句本來就有後果
  if (why && p.tail !== t("tr.hl.lostHead") && (why === t("macct.why.key") || why === t("macct.why.unread") || (hl && v.word !== "auto"))) return { ...out(why), read: false, tip: null };
  if (say) return out(say);
  if (v.word === "noamt" || p.z || p.bad) return out("");
  // 整句以狀態詞開頭的(「已暫停，停損也不執行」):去掉那個詞,前面接的是列上的詞
  const cut = [t("tr.halted"), t("tr.s.notTrading")].find((x) => p.tail.indexOf(x) === 0);
  return out(cut ? p.tail.slice(cut.length).replace(/^(?: · |，|, )/, "") : p.tail);
}
/* 標題下那一行 = trStateParts 再換兩處(spec-autotrade-empty;其餘各態不受影響):
   ① 下單程式在跑、沒有金額:「還沒有策略設定金額」換成缺的那一步(§6-2);
   ② 純 Z 還沒啟動:「尚未啟動下單(· 上次執行)」不寫,缺哪一步那句搬到這一行;霧開著或等回報時空著(v2 §2)。
   只認 dead 分支自己那句(異常停止、統一開機中、串接失敗停著、過場、常駐程式不在跑都是別的字,照舊) */
function trHeadParts(state, zg) {
  const p = trStateParts(state), r = trReport() || {}, sc = trScopeParts(p);
  if (sc) return sc;
  if (p.z) { const [lead, tail] = trLeadCut(trRunZText(r)); return { ...p, lead, tail }; }
  if (state === "dead" && zg && zg.status !== null && !p.fail && p.lead === t("tr.notStarted")) return { ...p, lead: null, tail: zg.status ? t(zg.status, trZVars(zg.status)) : "" };
  return p;
}
/* 讀帳失敗 + 下單程式沒在跑(停著、或 HALT 但對帳器不在):統一登入失敗停掉就是這一型。HALT 中對帳器還活著的不算(它在跑) */
function trFailStopped(state, r) { return trHeadFailed(r, trKeyBad(TR.env), TR.scope) && (state === "dead" || (state === "halted" && !trRecRunning(TR.st))); }
/* 全頁唯一的紅字槽。want = 這句話在狀態變成什麼的時候就不成立了(例:「它還在交易」在已暫停之後是假話)→ 到了就自己清掉。
   src = 這一則是誰寫的。**指令的失敗與「讀不到雲端」共用這一格**,而 trPaintHead 每一輪都會重畫:
   沒有這個標記的話,送完指令那一步的 trPaint() 會把剛寫上去的錯誤當場洗掉,畫面上等於一句話都沒出現過。 */
function trAlert(text, want, bag, src) {
  const S = bag || TR, was = S.alertText, wasCmd = S.alertSrc === "cmd";
  S.heldPart = false;   // 部分成功那句(trSaveStart)換字就不再歸它清
  S.alertText = text || ""; S.alertWant = text ? want || null : null; S.alertPress = null; S.alertSrc = text ? src || "cmd" : null; S.alertCode = null;
  if (S !== TR_BAGS[ENV.cur]) return;              // 另一邊的事:記著,切過去才出現
  trAlertShow();
  if ((S.alertSrc === "cmd" || wasCmd) && text !== was) setTimeout(() => { if (TR === S && S.open && S.view === "tr") trPaintHead(); }, 0);   // 原因那一段在頁首狀態句裡:換字就重畫(不在 trPaintHead 裡面重入)
  if (text && text !== was) srSay(text);
}
// 指令的失敗畫在狀態句的原因那一段(trPaintHead);#tr-alert 只剩「讀不到雲端」那一則
function trAlertShow() {
  const S = TR_BAGS[ENV.cur], a = $("tr-alert"), own = !!S.alertText && S.alertSrc !== "cmd"; a.hidden = !own;
  if (!own) { a.textContent = ""; a.dataset.k = ""; return; }
  // 每一輪都會重畫:同一句、同一個來源就不動
  const key = (S.alertSrc || "") + "\u0000" + S.alertText;
  if (a.dataset.k === key && a.textContent.indexOf(S.alertText) === 0) return;
  a.dataset.k = key; a.textContent = S.alertText;
}
// 畫進狀態句原因那一段的:只有指令的失敗(src "cmd");讀不到雲端與其他帶鈕的提示照舊自己一行
// 看著一個帳戶時,它自己那一則失敗(寫在帳戶表那一列)也畫在頁首
function trHeadAlert(S) {
  const sc = S && S.view !== "po" ? S.scope || null : null, own = sc ? trAcctSay(S, sc) : null;
  if (own) return trStopText(own, own.text, trWholeAcct(S, sc));
  if (!trWholeMoved(S)) return !S || !S.alertText || S.alertSrc !== "cmd" ? "" : S.alertPress ? trStopText(S.alertPress, S.alertText, sc ? trWholeAcct(S, sc) : null) : S.alertText;
  if (sc) return trWholeSay(S, sc, true);
  // 全部帳戶:總覽有一列寫得出來就只寫在列上;其他分頁、策略組合頁,或一列都寫不出來,寫頁首(R7.15 第 1、2 題)。還在交易的那句優先
  const ids = trAcctList(trWholeSt(S).report).map((a) => a.id);
  if (S.view !== "po" && S.tab === "over" && ids.some((id) => trWholeSay(S, id, false))) return "";
  const all = ids.map((id) => trWholeSay(S, id, true));
  return all.find((x) => x && x !== t("tr.ov.evCloseAllFailAny")) || all.find(Boolean) || "";
}
/* 整台暫停沒成、啟動又生效(ma-manage R7.14):鈕回到每一列,那句也跟著過去。記錄只有整台那一份(alertText＋alertPress),畫的時候才判斷:
   寫在主鈕是〔暫停下單〕的列(選進那個帳戶時看頁首那顆,headAct);停了、平倉沒有證據的列也寫;那一列之後自己按過暫停或啟動(press.off)就不寫。
   帳戶視圖把 TR.st 換掉了,整機的在 st.whole */
function trWholeSt(S) { return (S.st && S.st.whole) || S.st; }
function trWholeMoved(S) { return !!S && !!S.alertText && S.alertSrc === "cmd" && S.alertWant === "halted" && !!S.alertPress && !S.pending && trAcctLayerOf(trWholeSt(S)); }
function trWholeAcct(S, id) { return trAcctList((trWholeSt(S) || {}).report).find((a) => a.id === id) || null; }
// 整台那句在這個帳戶要寫什麼;head = 選進去的頁首(false = 帳戶表那一列)
function trWholeSay(S, id, head) {
  const p = S.alertPress, a = trWholeMoved(S) && !(p.off || {})[id] ? trWholeAcct(S, id) : null; if (!a || a.bound === false) return "";
  const v = trAcctRowView(trWholeSt(S), a);
  return (p.cmd === "close_all" && ((a.halt && a.halt.halted) || trPressStopped(p, a))) || (head ? v.headAct : v.act) === "pause" ? trStopText(p, S.alertText, a) : "";
}
function trWholeOff(S, id) { const p = S.alertPress; if (p && id) p.off = Object.assign({}, p.off, { [id]: true }); }
/* 按暫停那一刻(稽核 ma-ui-026 七-2):was 整台已經停著,讀不到回報也當成停著(多等一份證據,不會少講);wasAll 確定看到整台停著;
   halts 哪些帳戶已經停著,null = 讀不到,每一個都當成停著。
   haltAt、marked = 那次暫停的時間、有沒有「停著時又按過」的記號(讀不到也算有;前一次按的還沒有結果由 trRun 補:之後看到的記號分不出是哪一次的) */
function trHaltSnap(st) {
  const s = trPendState(st, null), blind = s === "loading" || s === "unknown", l = trAcctList((st && st.report) || {});
  const h = (st && st.report && st.report.halt) || {};
  return { haltAt: h.at || null, marked: blind || h.already_halted === true, was: blind || s === "halted", wasAll: s === "halted", halts: blind || l.some((a) => a.derived) ? null : l.filter((a) => a.halt && a.halt.halted).map((a) => a.id) };
}
/* 每個連著的帳戶都停了(或之後自己按過)→ 整台那句收掉(R7.14、R7.15);平倉要有證據,不看停了沒;連接失敗又沒停的不算停。按之前就停著的帳戶,被蓋掉的啟動還沒生效時可能是舊回報:
   整台的暫停已經解了(= 啟動生效了,機器先解帳戶再解整台)才算,或照 trPauseProven */
function trWholeAllStopped(p, close) {
  const r = (TR.st && TR.st.report) || {}, on = trAcctList(r).filter((a) => a.bound !== false);
  const fresh = !(p.over || []).length || (p.wasAll && trPendState(TR.st, null) !== "halted");
  return on.length > 0 && on.every((a) => !!(p.off || {})[a.id] || (close ? trCloseOk(p, a)
    : !!a.halt && a.halt.halted === true && trPauseSeen(p, (p.halts || []).indexOf(a.id) >= 0) && trPauseProven(p, a.halt, !fresh && (!p.halts || p.halts.indexOf(a.id) >= 0))));
}
function trWholeClear() {
  const p = TR.alertPress, close = !!p && p.cmd === "close_all"; if (TR.pending || TR.alertWant !== "halted" || !p) return;
  if (trWholeAllStopped(p, close) || (close && trCloseOk(p, null))) { trDropStopIds(TR.reqIds, null); trAlert(""); }
  else if (close && trWholeAllStopped(p, false)) trDropStopIds(TR.reqIds, null);
}
// 原因那一段換成失敗句:狀態詞與後果(看得到的那一行的第一段)照留(設計實作審查必改 1)
// stale =「最後更新 {t}」:畫面上的狀態與部位是舊的,接在失敗句後面、不用紅字(ma-manage R7.16);vis 只剩它時不當狀態詞留
function trDescSegs(vis, alc, stale) {
  const keep = stale && vis === stale ? "" : String(vis || "").split(" · ")[0];
  return (keep ? [{ t: keep }, { t: " · " }] : []).concat([{ t: alc, c: "danger" }], stale ? [{ t: " · " + stale }] : []);
}
/* kind:"stop" = 暫停那兩個指令(沒送到 = 它還在交易,要講撤 API key 那句);其餘一般失敗不講那句(稽核 S2-B)。
   env 由呼叫端帶(跨 await 之後 TR 可能已經是另一邊了)。雲端**不可以**沿用本機那組句子:它們寫死了「這台電腦」。 */
// Type B 的拒絕(TYPE_B: 「名」…)→ 一句完整的話,名字換成顯示名;其他代碼回 null,照原文那句
/* runtime 存金額時點名拒絕的那支(「CODE: 「名」…」)→ 句子(同網頁 pfRejectText df9f96df)。NOT_TXF = 統一只下台指期(碼是統一的);
   MARKET_VENUE = 策略的市場跟交易所不符(群益只下台指期、台指期／台股策略綁到加密交易所) */
function trTwVenueName(id) { return id === "capital" ? t("cap.venue") : id === "sinopac" ? t("sp.venue") : t("pres.venue"); }   // 永豐要寫永豐,不要落到統一
function trRejectSentence(rc, kind) {
  if (rc.code === "UPDATE_RUNNING") return t("tr.cloud.updRunning");
  if (rc.code === "PAUSE_NOT_WRITTEN" || rc.code === "ENV_UNREADABLE") return t("tr.startRefused");
  // 點名好幾支時最多列三支,其餘「等 N 支」(句子裡的名字寫顯示名;引號在字串裡,多的那段接在引號外)
  const ns = (rc.names && rc.names.length ? rc.names : [rc.name]).map(trDisplay), name = ns.slice(0, 3).join(t("tr.rejNameSep")), more = ns.length > 3 ? t("tr.rejMore", { n: ns.length - 3 }) : "";
  if (rc.code === "TYPE_B") return t("tr.typeB.rejected", { name, more });
  if (rc.code === "NOT_TXF") return t("tr.notTxf.rejected", { name, more, venue: trTwVenueName(rc.sinopac ? "sinopac" : "president") });
  if (rc.code === "NEEDS_ROUTING") return t("tr.needsRouting.rejected", { name, more });
  if (rc.code === "BAD_ROUTE") return t(kind === "start" ? "tr.badRoute.startRejected" : "tr.badRoute.rejected", { name, more });   // runtime 原句帶檔案路徑、只有中文:留給 agent 與 log
  if (rc.code === "SAVE_FAILED") return t("tr.saveFailed.rejected");   // runtime:存設定時檔案被占用,這次什麼都沒改   // runtime 拒絕啟動:解綁後重新綁定、還沒存過下單設定
  // 台指期／個股期貨／台股策略綁到加密交易所:講到它是哪個市場(稽核 r4 P2:原句只講台指期)
  if (rc.code === "MARKET_VENUE" && rc.crypto && rc.market) return t("tr.marketVenue.crypto", { name, more, market: t({ "\u53f0\u6307\u671f": "tr.mktName.txf", "\u500b\u80a1\u671f\u8ca8": "tr.mktName.stockFut", "\u53f0\u80a1": "tr.mktName.twStock" }[rc.market]) });
  if (rc.code === "US_SYMBOL") return t("tr.usSymbol.rejected", { name, more });   // 美股訊號策略(runtime _us_signal_refusal),同網頁一碼一句
  if (rc.code === "US_VENUE") return t("tr.usVenue.rejected", { name, more });
  if (rc.code === "FX_NO_LIVE") return t("tr.fxNoLive.rejected", { name, more });   // 外匯策略(runtime _fx_refusal),同網頁一碼一句
  // 程式在最後一次成功回測之後改過(runtime _stale_backtest_refusal),同網頁一碼一句;機器會自己重跑(can_auto_backtest)時分「還在更新」與「被擋下」兩句
  if (rc.code === "STALE_BACKTEST") { const af = typeof trAutoFor === "function" ? trAutoFor(TR, Date.now()) : null, a = af && rc.name ? af(rc.name) : null;
    return t(a && (a.k === "wait" || a.k === "data") ? "tr.staleBacktest.running" : a && a.k !== "fund" ? "tr.staleBacktest.blocked" : "tr.staleBacktest.rejected", { name }); }
  // 綁的加密交易所沒有這支的下單標的(runtime _venue_symbol_refusal):合約／現貨各一句,標的與交易所照原句填;超過五檔列五檔再接「等 N 檔」(同網頁);原句形狀對不上就照原文那句
  const vs = rc.code === "VENUE_SYMBOL" ? rc.venueSymbol : null;
  if (vs) { const n = vs.total && vs.total > vs.syms.length ? vs.total : vs.syms.length;
    const symbol = vs.syms.join(t("wf.listSep")) + (n > vs.syms.length ? t("tr.venueSymbol.more", { total: n, more: n - vs.syms.length }) : "");
    return t(vs.spot ? "tr.venueSymbol.rejectedSpot" : "tr.venueSymbol.rejected", { name, symbol, venue: vs.venue }); }
  if (rc.code === "MARKET_VENUE") return t("tr.marketVenue.rejected", { name, more, president: trTwVenueName("president"), capital: trTwVenueName("capital") });
  return null;
}
function trSendError(res, kind, env, acct) {
  // 團隊主機的拒收(部署鎖、版本對不上、要先更新;renderer/team.js):照碼出字,句尾的鈕由各畫面的錯誤行接(teamErrBtn)
  const teamTx = typeof teamRefusalText === "function" ? teamRefusalText(res) : null; if (teamTx) return teamTx;
  const e = res && res.error ? String(res.error) : "", k = trKindOf(res);
  const rc = k === "rejected" ? trRejectCode(e) : null;
  // BAD_ROUTE 的前提就是 exchanges 被手改過,key 可能不是合格的策略名、解析不出名字:照樣在地化,只是不點名(不落 runtime 的中文原句)
  // 任何一個名字不合格、清單解析不乾淨(空名字、名字裡有 」、裸的 BAD_ROUTE)都用這句;同網頁 workspace_pf_rej_bad_route_any 的判法
  // NEEDS_ROUTING 同一個判法;啟動被拒跟存檔被拒各一句(設計 hl-followup-strings §6)
  const routeCode = k === "rejected" ? (/^(?:\w+Error: )?(BAD_ROUTE|NEEDS_ROUTING)\b/.exec(e.trim()) || [])[1] : null, routeNamed = /^(?:\w+Error: )?(?:BAD_ROUTE|NEEDS_ROUTING): (?:、?「[A-Za-z0-9_-]{1,64}」)+(?: |$)/.test(e.trim());
  const known = routeCode && !routeNamed ? t(routeCode === "NEEDS_ROUTING" ? "tr.needsRouting.rejectedAny" : kind === "start" ? "tr.badRoute.startRejectedAny" : "tr.badRoute.rejectedAny") : rc ? trRejectSentence(rc, kind) : null;
  if (k === "superseded") return t("tr.startPaused");
  if (e === "UPDATE_REQUIRED") return t("minv.trade");   // 最低版本閘:只擋啟動,暫停不受影響;叫人重按沒有用,要講去哪裡更新
  if ((env || TR.env) === "cloud") {
    // 409:api 不排隊、不記稽核 = 真的什麼都沒送出,不可沿用本機 daemon 沒跑時「已排隊」的說法。
    // 已停機那一態不出紅字:整頁會被下一份 state 換成停機態,那裡話講得更完整。machine_state 缺席時不臆測,走通用那句
    if (e === "MACHINE_NOT_RUNNING") { const m = res && res.machineState;
      if (m === "stopped") return "";
      if (m === "starting") return t("tr.cloud.startingNow");
      if (m === "none") return t("tr.cloud.noMachine"); }
    if (e === "TOKEN_ROTATING") return t("tr.cloud.tokenRotating");
    /* 失去團隊主機的存取(api 不排隊)。畫面已經退回他自己那台時,這裡只能暫停(api 放行的只有 halt),其他去網頁;不叫他去找建立者。讀不到是誰的主機 = 分不出是哪一種 */
    if (e === "TEAM_HOST_ACCESS_LOST") { const c = ((TR_BAGS.cloud || {}).st || {}).cloud, ep = trOwnerEp(TR_BAGS.cloud), own = String(ep).split("|").length < 2;
      if (ep == null || (c && (c.code !== "OK" || c.team_host_unread))) return t(kind === "save" ? "own.anySave" : kind === "stop" ? "own.anyStop" : "own.any");
      return t(kind === "stop" && !(own && trOwnHalted(acct)) ? (own ? "own.selfStop" : "own.teamStop") : !own ? "team.accessLost" : kind === "save" ? "own.selfSave" : "own.self"); }
    if (e === "OWNER_CHANGED") return t(kind === "save" ? "own.anySave" : kind === "stop" ? "own.anyStop" : "own.any");   // 換了人或換了主機:主行程沒送;只有代號,分不出是哪一種
    if (e === "NOT_TEAM_OWNER") return t("team.ownerOnly");   // Hyperliquid 只有建立者能連接、續期、解除(api 不排隊)
    if (e === "RATE_LIMITED") return kind === "stop" ? t("tr.cloud.tooSoonStop") : t("tr.cloud.tooSoon");
    if (e === "AUDIT_UNAVAILABLE") return t("tr.cloud.notSent");
    if (k === "unknown") return t("tr.cloud.cmdUnknown");
    if (known) return known;
    if (k === "rejected") return t("tr.cloud.cmdRejected", { err: trRejectText(e).slice(0, 200) });
    return kind === "stop" ? t("tr.cloud.cmdNotDelivered") : t("tr.cloud.cmdFailed");
  }
  if (k === "unknown") return t("tr.cmdUnknown");
  if (known) return known;
  if (k === "rejected") return t("tr.cmdRejected", { err: trRejectText(e).slice(0, 200) });
  return kind === "stop" ? t("tr.cmdNotDelivered") : t("tr.cmdFailed");
}
/* 〔重新載入〕(CONFIG_CHANGED;設計 team-mvp-d0 §五):重讀雲端,丟掉這次沒存的金額與下單方式修改(同〔還原〕那一組欄位) */
function trTeamReload() {
  const S = TR_BAGS.cloud;
  S.edits = {}; S.bad = {}; S.raw = {}; S.picked = null; S.a1 = null; S.ct.edits = {}; S.ct.basis = {}; delete S.reqIds.amounts;
  S.saveUnknownAt = 0; S.save = null; S.saveErr = null; S.exec = { edit: null, err: null, raw: null }; S.sig.cfg = null; S.sig.set = null;
  if (typeof window.blave.cloudRefresh === "function") window.blave.cloudRefresh().catch(() => {});
  trPollSoon(0);
  if (TR === S) trPaint();
}
/* 他自己那台(acct = 那個帳戶)是不是已經暫停:是的話,被擋下的平倉不講「可能還在下單」(頁首正寫著已暫停)。這一輪讀不到、回報是舊的 = 不知道 → false */
function trOwnHalted(acct) {
  const st = (TR_BAGS.cloud || {}).st; if (!st || st.alive !== true) return false;
  if (trExecState(st) === "halted") return true;
  const a = acct ? trAcctList(st.report).find((x) => x.id === acct) : null;
  return !!(a && a.halt && a.halt.halted === true);
}
/* 失去團隊主機存取的人停了他自己那台(trSend 的回應帶 ownHost):看到機器真的停了,頁首才接一句講停的是哪一台。
   S.ownPaused = { p 按下那一則, ep 是誰, on };不再停著、換了人或主機就收 */
function trOwnPausedMark(S, p, ep, res, name) { if (res && res.ownHost === true && (res.ok || trKindOf(res) === "unknown")) S.ownPaused = { p, ep, name: name || null, on: false }; }
function trOwnPausedCheck() {
  const S = TR, o = S.ownPaused; if (!o) return;
  if (o.ep !== trOwnerEp(S)) { S.ownPaused = null; return; }
  if (["loading", "unknown"].indexOf(trPendState(S.st, null)) >= 0) return;
  const done = o.p.acct ? trAcctPendDone(o.p.acct, o.p) || trWholeHaltSince(o.p) : trWholeDone("halted", o.p);
  if (o.on && !done) S.ownPaused = null;
  else if (!o.on && done) { o.on = true; srSay(trOwnPausedText(S)); }
}
function trOwnPausedText(S) { const o = S.ownPaused; return !o || !o.on || o.ep !== trOwnerEp(S) ? "" : o.p.acct ? t("own.selfPausedAcct", { name: o.name }) : t("own.selfPaused"); }
function trPendingCheck() {
  const state = trExecState(TR.st), cloud = TR.env === "cloud";
  trOwnPausedCheck();
  // 平倉停了就換 request_id(同暫停),那句另看證據(trWholeClear)
  if (TR.alertWant && trWholeDone(TR.alertWant, TR.alertPress)) { trDropStopIds(TR.reqIds, null); if (!(TR.alertPress && TR.alertPress.cmd === "close_all")) trAlert(""); }
  trWholeClear();
  if (TR.heldPart && trRecAll(TR.st)) trAlert("");   // 部分成功時沒起來的帳戶後來也起來了:那句收掉
  // 原因不在了就清(spec trade-header-simplify §5 ②):缺路由被拒,路由補上之後那句就是假話
  if (TR.alertText && TR.alertCode === "NEEDS_ROUTING" && !trUnrouted(trReport() || {}).length) trAlert("");
  if (TR.rerouted && TR.st && TR.st.report && !trUnrouted(TR.st.report).length) TR.rerouted = null;   // 路由補上了:下一次解除再接回要重新存
  // 答完帳戶確認的那一句只活到 HALT 解除(按了啟動下單)為止
  const rp0 = TR.st && TR.st.report; if (TR.acctDone && rp0 && !(rp0.halt && rp0.halt.halted)) TR.acctDone = null;
  Object.keys(TR.pendBy || {}).forEach(trAcctPendCheck);
  const eds = trAcctList((TR.st && TR.st.report) || {}).map((a) => a.id);
  Object.keys(TR.acctErrs || {}).filter(Boolean).forEach((id) => { const e = TR.acctErrs[id];   // 後來還是生效了:那句是假話;帳戶解除了:同一個 id 之後可能是另一個帳戶
    const gone = eds.length && eds.indexOf(id) < 0, live = e.want && !trSlot(TR, id), done = live && (trAcctPendDone(id, e) || trWholeHaltSince(e)), end = e.cmd === "close_all" ? live && trCloseOk(e, trWholeAcct(TR, id)) : done;
    if (gone || done || end) trDropStopIds(TR.reqIds, id);
    if (gone || end) trAcctSaySet(TR, id, ""); });
  const p = TR.pending; if (!p) return;
  // 雲端:等的過程中主機停機了——人要看到的是「它停了」,不是「我按的那個不知道怎樣」(規格 §1.4)
  if (cloud && envCloudKind(TR.st) === "stopped") { TR.pending = null; trClearRunIds(TR.reqIds); trAlert(""); return; }
  // 收斂了 = 這個意圖已經完成:下一次按同一顆鈕是新的意圖,要換一顆 request_id(不換的話 15 分鐘內會被當成重送、整個不執行)
  const pr = (TR.st && TR.st.report) || {};
  // 帳戶確認:報告裡不再有 book_hold 就算答完(兩個答案都拿掉它;HALT 照舊,所以不能等狀態變)
  const acctDone = p.want === "acct" && !!TR.st && !!TR.st.report && !trBookHold(pr);
  /* 啟動之後機器隨即自動暫停(守門擋下,如接回後讀帳是空的):指令有送到、也執行了,當場收掉過場、不出「沒有送到」,原因交給頁首。
     暫停時間是機器時鐘;雲端換成伺服器時鐘再比(同 repAfterAck,不加那 20 秒——方向相反,加了就收不到一秒後的暫停) */
  const cs0 = (TR.st && TR.st.cloud) || {}, skew = cloud && cs0.server_time > 0 && cs0.fetched_at > 0 ? cs0.server_time * 1000 - cs0.fetched_at : 0;
  const haltAt = pr.halt && pr.halt.halted && !trHaltByUser(pr.halt) ? trMs(pr.halt.at) : null;
  const pst = trWholeDone(p.want, p) ? p.want : null, autoHalted = p.want === "running" && typeof p.at === "number" && haltAt != null && haltAt > p.at + skew;
  // 整台的暫停解了、但一個帳戶都不會恢復:啟動已經生效,各帳戶照舊停著(trWholeNone)
  // 要等回條之後才產生的回報:整台本來就沒暫停時,手上那份舊的也符合(稽核 P3-6)。雲端比主機存檔的時間,留 20 秒給回條前就在路上的
  const repAfterAck = p.ackedAt > 0 && (cloud ? cs0.reported_at > 0 && cs0.server_time > 0 && cs0.fetched_at > 0 && cs0.reported_at * 1000 > p.ackedAt + skew + 20000 : pr.reported_at * 1000 > p.ackedAt);
  const noneUp = p.want === "running" && !p.acct && repAfterAck && !(pr.halt && pr.halt.halted) && trWholeNone(pr);
  // 平倉那一則(自己的「可能已執行」,或被這次暫停蓋掉的)留給 trWholeClear 看證據收
  if (pst === p.want || acctDone || autoHalted || noneUp) { TR.pending = null; trClearRunIds(TR.reqIds); if (p.want === "halted" && TR.alertPress && TR.alertPress.cmd === "close_all") trWholeClear(); else trAlert(""); }
  /* 等到逾時還沒對上。本機:ack 代表指令檔已經落地,沒收斂就是真的失敗,照原本那兩句。
     雲端:ack 只代表機器收下了,沒收斂多半是那份回報還沒送出來——**不可以因為沒收斂就說「沒送到」**
     (規格 §1.3);說了就是叫一個暫停其實已經生效的人去交易所撤 key。一律走「結果不明」。
     **逾時 = 這個意圖到此為止**(Wei 拍板):`reqIds` 一起清掉。不清的話下一次按會沿用同一顆,而 api 的
     佔位還在(900 秒)→ 回 duplicate、不再排一次,ack 回條也早過期 → 畫面只說「結果不明」,機器繼續用真錢跑。
     代價:如果其實只是慢,重按會真的執行兩次——halt 冪等無害,close_all 由 in-flight 標記與確認框擋一層。 */
  else if (Date.now() > p.until) { TR.pending = null; trClearRunIds(TR.reqIds); if (trCloseSaid(TR.alertPress, p)) return; p.maybe = cloud || !!p.unknown;
    /* 雲端收過 ok 回條、回條之後存的回報說對帳器沒起來:結果是知道的,不可以講成「還沒回報」(29026,09-23)。
       讀不到新狀態(!alive)、或手上那份回報不比回條晚,都不下斷言。回條時間換成伺服器時鐘再比(同 envHeadState 避開時鐘差),
       留 20 秒給回條前就開始送、晚到的舊回報 */
    trAlert(cloud ? (p.acked && p.want === "running" && state === "dead" && TR.st.alive && repAfterAck ? t("tr.cloud.startedNotRunning") : t("tr.cloud.cmdUnknown"))
      : p.unknown ? t("tr.cmdUnknown") : p.want === "halted" ? t("tr.cmdNotDelivered") : t("tr.cmdFailed"), p.want); TR.alertPress = p; }
}
/* 暫停(含暫停並關閉部位)真的生效了嗎(ma-manage R7.13)。整台與帳戶、「暫停中…」與失敗句同一個判準:
   按下時還沒停(!was)→ 現在停著就算。按下時已經停著 → 舊回報本來就寫著停,要看到按下之後的證據:更新的那一次暫停,或回條之後才產生的回報仍寫著停。
   都沒有時只有一種可以收:按下時在等的啟動確定沒執行(never)、還停著——那時沒有在交易;平倉沒送到的照留。
   p = 按下那一則(at、cmd、ackedAt、over = 被它蓋掉的啟動);h = 現在的暫停。時間是主機的鐘,雲端換算;回報留 20 秒給回條前就在路上的 */
function trPauseProven(p, h, was, stopped) {
  const on = !!(h && h.halted); if (!on && !stopped) return false;   // stopped:主機重開停住,沒有 HALT 也是停著(七-4),那時只看回條後的回報或啟動確定沒執行
  if (!was) return true;
  const cloud = TR.env === "cloud", cs = (TR.st && TR.st.cloud) || {}, skew = cloud && cs.server_time > 0 && cs.fetched_at > 0 ? cs.server_time * 1000 - cs.fetched_at : 0;
  const at = on ? trMs(h.at) : null, rep = cloud ? cs.reported_at : ((TR.st && TR.st.report) || {}).reported_at;
  // 已經停著再按平倉,主機不改 at、只換 close_id(ca+主機毫秒,command_listener._close_all):比時間,不是換了就算——晚到的回報可能帶著上一次的(七-5)
  const cm = on && /^ca(\d{13})$/.exec(h.close_id || ""), late = (x) => x > p.at + skew - (cloud ? 2000 : 0);
  if ((on && at != null && late(at)) || (cm && late(Number(cm[1])))) return true;
  // 自動暫停中再按暫停,主機留著原本的 at、只加 already_halted:同一次暫停在按下之後才出現這個記號 = 送到了(帳戶自己的暫停沒有這個記號)
  if (on && !p.acct && p.marked === false && h.already_halted === true && !!h.at && h.at === p.haltAt) return true;
  if (p.ackedAt > 0 && rep > 0 && rep * 1000 > p.ackedAt + skew + (cloud ? 20000 : 0)) return true;
  return p.cmd === "halt" && (p.over || []).length > 0 && p.over.every((o) => o.never === true);
}
/* 「暫停並關閉部位」沒送到:停了不等於平了(ma-manage R7.15 第 4 題)。有平倉的證據才收(trCloseOk),沒有就換成「平倉沒有完成」(trStopText)。
   p = 按下那一則;a = 帳戶那一列(null = 整台) */
function trPressMs(p) { const c = (TR.env === "cloud" && TR.st && TR.st.cloud) || {}; return p.at + (c.server_time > 0 && c.fetched_at > 0 ? c.server_time * 1000 - c.fetched_at : 0); }
// 回報是按下之後產生的。之前的說停著也不算:那之後可能又啟動了(稽核 ma-ui-026 十-1)
function trRepAfter(p) { return !p || !(p.at > 0) || (TR.env === "cloud" ? ((TR.st && TR.st.cloud) || {}).reported_at : trWholeReport().reported_at) * 1000 > trPressMs(p); }
// 按下時畫面還在交易(!was)、之後看到停著:回報要晚於按下才算。主機回過條的不用看
function trPauseSeen(p, was) { return was === true || (!!p && p.acked === true) || trRepAfter(p); }
function trWholeReport() { return (trWholeSt(TR) || {}).report || {}; }
// 按下之後真的停住了。按之前就停著、又沒有還在等的啟動:現在停著就是停著
function trPressStopped(p, a) {
  const st = trWholeSt(TR), h = trWholeReport().halt, open = (p.over || []).some((o) => o.never !== true);
  if (trPendState(st, null) === "halted" && trPauseProven(p, h, open && (p.acct ? p.wasAll : p.was), true)) return true;
  if (!a || !a.halt || a.halt.halted !== true) return false;
  const lifted = !p.acct && p.wasAll && trPendState(st, null) !== "halted";
  return trPauseProven(p, a.halt, open && !lifted && (p.acct ? p.was : !p.halts || p.halts.indexOf(a.id) >= 0));
}
/* 平倉的證據(稽核 ma-ui-026 複審八、九):① 這個帳戶自己的 last_flatten 比按下新(平倉行程拿到鎖才寫;halt.close_id 在起平倉之前就寫了,不能用;
   多帳戶整台那份在各帳戶起來之前就寫了,也不用)。帶 request_id 的是「平倉後解除」,不是這一次。
   ② 回條說 started,而且停了(already_running 可能是別的帳戶在平;api 說重複時舊回條不往上帶,見 trSend)。
   ③ 停了之後的一輪對帳:帳本全是 0、沒有要送的單、沒有結果不明的單。不看帳戶讀數:台灣期貨商的可能是舊的。
   ④ 更早那一次平倉做完、都平了,而且從它開始前就一直停著(R7.15:有平倉的證據就收,不管它在按下之前還是之後做完;中間啟動過會重開部位,不算) */
function trCloseOk(p, a) {
  const r = trWholeReport(), x = a || r, f = x.last_flatten; if (!a && trMulti(r)) return false;
  const m = f && !f.request_id ? /^ca(\d{13})$/.exec(f.close_id || "") : null;
  if (m && Number(m[1]) > trPressMs(p) - (TR.env === "cloud" ? 2000 : 0)) return true;
  return trPressStopped(p, a) && (/^close_all=(?:restart_stopped:)?started$/.test(String(p.result || "")) || trFlatSince(p, r, a) || trCloseHeld(p, x, r));
}
function trCloseHeld(p, x, r) {
  if (!trRepAfter(p)) return false;
  const f = x.last_flatten, at = f && !f.request_id && f.done_at && f.ok === true ? trMs(f.started_at) : null;
  return at != null && [x.halt, r.halt].some((h) => !!h && h.halted === true && trMs(h.at) != null && trMs(h.at) <= at);
}
function trFlatSince(p, r, a) {
  const lr = (a || r).last_reconcile, h = a && a.halt && a.halt.halted ? a.halt : r.halt;
  if (r.self_ledger !== true || !lr || !(trMs(lr.ts) > Math.max(trPressMs(p), (h && h.halted && trMs(h.at)) || 0)) || !Array.isArray(lr.orders) || lr.orders.length) return false;
  if (!trLedgerFlat(lr) || trHaltUnconfirmedSym(r.halt) !== null) return false;
  return a ? Array.isArray(a.order_unconfirmed) && !a.order_unconfirmed.length && trHaltUnconfirmedSym(a.halt) === null : trNoUnconfirmed(r.order_errors);
}
// 主機回了、但這一次沒有起平倉(close_all= 後面不是 started;以後新增的值也算)。沒有回覆、或回覆裡沒有 close_all= 不算
function trCloseNot(p) { const m = p && p.cmd === "close_all" ? /^close_all=(?:restart_stopped:)?(.*)$/.exec(String(p.result || "")) : null; return !!m && m[1] !== "started"; }
// 結果已經知道了:雲端也只等 60 秒(從按下算),不等 TR_CONFIRM_CLOUD_MS(ma-manage R7.17 第 7 條)
function trCloseNotWait(p) { p.until = Math.min(p.until, p.at + TR_CONFIRM_MS); }
// 回條之後的回報寫著還在下單(時間同 repAfterAck)
function trTradingAfter(p, a) {
  const st = trWholeSt(TR), cloud = TR.env === "cloud", rep = cloud ? ((TR.st && TR.st.cloud) || {}).reported_at : trWholeReport().reported_at, off = (x) => !!(x.halt && x.halt.halted);
  if (!(rep * 1000 > p.ackedAt + trPressMs(p) - p.at + (cloud ? 20000 : 0)) || trPendState(st, null) === "halted") return false;
  const on = a ? [a] : trAcctList(trWholeReport()).filter((x) => x.bound !== false);
  return !on.length || on.some((x) => !off(x));
}
/* 畫哪一句("" = 不寫)。沒有起平倉的(ma-manage R7.17)照回覆寫:等滿時間,先看證據、還在交易、有沒有平倉在跑。
   其他的「可能已執行」那句(p.maybe)不換字 */
function trStopText(p, text, a) {
  if (!p || p.cmd !== "close_all") return text;
  if (trCloseNot(p)) return Date.now() <= p.until || trCloseOk(p, a) ? "" : trTradingAfter(p, a) ? t(TR.env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered") : trCloseBusy(p, a) ? "" : t("tr.ov.evCloseAllFailAny");
  return trCloseOk(p, a) ? "" : p.maybe || !trPressStopped(p, a) ? text : trCloseBusy(p, a) ? "" : t("tr.ov.evCloseAllFailAny");
}
/* 平倉還在跑(這個帳戶的,或整台那支剛開始):先不寫「平倉沒有完成」,也不當證據,紀錄留著(R7.16)。十分鐘沒有結果當成中途死掉。
   多帳戶整台(a = null):每個連著的帳戶都有證據、按過、或還在平,才不寫 */
function trCloseBusy(p, a) {
  const r = trWholeReport(), run = (f) => !!f && !f.request_id && !f.done_at && trMs(f.started_at) > trPressMs(p) - p.at + Date.now() - TR_STALE_MS;
  if (run(r.last_flatten) || (a && run(a.last_flatten))) return true;
  const on = a ? [] : trAcctList(r).filter((x) => x.bound !== false);
  return on.length > 0 && on.every((x) => !!(p.off || {})[x.id] || trCloseOk(p, x) || run(x.last_flatten));
}
// 平倉被 api 當成重複:只補了暫停,這次平倉沒有排進去(trSend)
function trCloseMissed(cmd, res) { return cmd === "close_all" && !!res && res.ok === true && res.duplicate === true; }
// 平倉那一則還寫著(e = 那則紀錄,p = 現在要寫或要收的):別的暫停成功、失敗都不蓋它
function trCloseSaid(e, p) { return !!e && e.cmd === "close_all" && p.want === "halted" && p.cmd !== "close_all"; }
// 這次暫停蓋掉的、還在等的啟動(前一次暫停蓋掉的也算)
function trOver(...ps) { return ps.flatMap((p) => (!p ? [] : p.want === "running" ? [p] : p.over || [])); }
/* 一個帳戶的等待有沒有等到。啟動:那個帳戶在運作中,或按下之後才又自動暫停(按之前就停著的是舊回報,不算)。
   暫停:看帳戶自己的 halt、不看狀態詞(停著的帳戶可能寫未設金額) */
function trAcctPendDone(id, p) {
  const pr = (TR.st && TR.st.report) || {}, a = trAcctList(pr).find((x) => x.id === id), cloud = TR.env === "cloud", cs = (TR.st && TR.st.cloud) || {};
  if (!a) return false;
  const skew = cloud && cs.server_time > 0 && cs.fetched_at > 0 ? cs.server_time * 1000 - cs.fetched_at : 0;
  if (p.want !== "running") return trPauseSeen(p, p.was) && trPauseProven(p, a.halt, p.was);
  const at = a.halt && a.halt.halted ? trMs(a.halt.at) : null, s = trPendState(TR.st, { acct: id });
  return s === "running" || (s === "auto" && typeof p.at === "number" && at != null && at > p.at + skew);
}
// 帳戶的「暫停沒送到」:整台後來停了,它也停了。按下時整台已經停著的,要更新的暫停才算
function trWholeHaltSince(e) { return e.want === "halted" && trPauseSeen(e, e.wasAll) && trPauseProven(e, ((TR.st && TR.st.report) || {}).halt, e.wasAll, trPendState(TR.st, null) === "halted"); }
// 整台等到了沒:狀態走到要的那個;暫停另看 trPauseProven。p = 按下那一則(沒記的當按下時還沒停)
function trWholeDone(want, p) { return trPendState(TR.st, null) === want && (want !== "halted" || (p && p.was ? trPauseProven(p, ((TR.st && TR.st.report) || {}).halt, true, true) : trPauseSeen(p))); }
function trAcctPendCheck(id) {
  const S = TR, p = S.pendBy[id], cloud = S.env === "cloud", list = trAcctList((S.st && S.st.report) || {}), a = list.find((x) => x.id === id);
  const drop = () => { trSlotSet(S, id, null); trClearRunIds(S.reqIds, id); };
  if ((cloud && envCloudKind(S.st) === "stopped") || (list.length && !a)) { drop(); return; }   // 主機停了、帳戶解除了:沒有東西可等
  const e = trAcctSay(S, id);
  if (trAcctPendDone(id, p)) { drop(); if (!(e && e.cmd === "close_all" && p.want === "halted" && !trCloseOk(e, a))) trSlotAlert(S, id, ""); return; }
  if (Date.now() <= p.until) return;
  drop(); if (trCloseSaid(e, p)) return; p.maybe = cloud || !!p.unknown;
  // 等到上限還沒有證據:同整台那幾句,帳戶停著也照寫(那可能是按下之前的暫停,R7.13)
  trSlotAlert(S, id, cloud ? t("tr.cloud.cmdUnknown") : p.unknown ? t("tr.cmdUnknown") : p.want === "halted" ? t("tr.cmdNotDelivered") : t("tr.cmdFailed"), p.want, p);
}
// 指令的失敗句:整台寫頁首,帳戶寫它自己那一列(看著它時頁首也畫,trHeadAlert)
function trSlotAlert(S, acct, text, want, press) {
  if (!acct) { trAlert(text, want || null, S); return; }
  trAcctSaySet(S, acct, text, want, press);
  if (S.sig) S.sig.set = null;
}
// 帳戶的失敗句每個帳戶一份(= 網頁 pfFailBy),操作一個不洗掉別的;不屬於哪一列的(新增、帳戶不在了)放 "",下一次操作任一列就收
function trAcctSay(S, id) { return (S.acctErrs || {})[id || ""] || null; }
// press = 按下那一則(trPauseProven 要看)
function trAcctSaySet(S, id, text, want, press) { const m = S.acctErrs = S.acctErrs || {}; if (text) m[id || ""] = Object.assign({}, press, { text, want: want || null }); else delete m[id || ""]; }
/* 上一趟暫停、平倉的 request_id 用過了沒(prev = 那一趟送出的時間)。暫停重送無害:之後有更新的回報就換。
   兩支平倉同時跑,群益會反手開倉(manager/flatten.py SINGLE-FLIGHT,主機有鎖,第二支直接退出);做完再送一次是安全的,只是多平一次。
   所以平倉只在看到那一次跑過了(last_flatten)、現在又在下單才換 */
function trStopIdSpent(S, cmd, args, prev) {
  const r = (S.st && S.st.report) || {}, c = (S.st && S.st.cloud) || {}, t0 = prev + (c.server_time > 0 && c.fetched_at > 0 ? c.server_time * 1000 - c.fetched_at : 0);
  if (cmd === "halt") return c.reported_at * 1000 > t0;
  if (cmd !== "close_all" || (r.halt && r.halt.halted)) return false;
  const id = args && args.account, x = id ? trAcctList(r).find((a) => a.id === id) : r, f = x && x.last_flatten, m = f ? /^ca(\d{13})$/.exec(f.close_id || "") : null;
  return !!m && Number(m[1]) > t0 && !(x.halt && x.halt.halted);
}
/* 送一個指令,順便管兩件事。
   ① **同一顆指令同時只飛一趟**(稽核 B-3):暫停側的鈕永遠可按,所以 ack 窗(最長 20 秒)之內按第二次是正常操作。
      那時 `reqIds` 還沒寫進去(要等第一趟回來),再送一次會鑄出**第二顆** request_id,api 的去重完全沒機會生效——
      雲端會排兩筆、本機 daemon.js:128 每次都鑄新 id 根本沒有去重,兩邊都變成 `close_all` 跑兩次
      (`command_listener` 每一筆都另起一支 flatten)。在途時直接把同一趟的結果交給第二個呼叫端:不重複送,鈕照樣可按。
   ② request_id 的沿用(契約 §4):同一個意圖重試沿用同一顆——沒排進佇列的失敗(409/429/503/連不上)與 ack 逾時
      都要沿用,否則「其實前一次已經進去了」會變成同一個動作執行兩次。被接受 / 被主機拒絕 = 這一顆用完了。
   本機那條路沒有 requestId 這個欄位,②等於原樣轉呼。
   ③ owner = 這一則是看著誰的哪一台按的(跨 await 才送的要帶開框那一刻的;沒帶 = 現在畫面上這一份)。不是同一份就不送、講一句,回 OWNER_CHANGED。
      存金額的那一句由呼叫端講在儲存列 */
async function trSend(S, cmd, args, intent, stops, owner) {
  const own = owner === undefined ? trOwnerEp(S) : owner, cloud = S.env === "cloud", stop = cmd === "halt" || cmd === "close_all" || cmd === "close_then_unbind";
  const what = () => (stop ? { kind: "stop", title: t(cmd === "close_then_unbind" ? "tr.unbind" : "tr.stop") } : null), tell = () => { if (cmd !== "amounts") trOwnerRefuse(S, own, what()); };
  if (cloud && !trSameOwner(S, own)) { tell(); return { ok: false, error: "OWNER_CHANGED", kind: "undelivered" }; }
  const post = (c, a, id, i) => (cloud ? S.api.tradeSend(c, a, id, i, stops, own) : S.api.tradeSend(c, a, id, i, stops));
  const key = trSendKey(cmd, args);
  trStopMark(S, cmd, args);
  if (S.sending[key]) return S.sending[key];
  // 回應掉了的那一次可能已經執行、又從別處啟動:再沿用同一顆 api 不會排(七-1)
  const sentAt = Date.now(), prev = (S.reqAt || {})[key]; if (prev && S.reqIds[key] && trStopIdSpent(S, cmd, args, prev)) delete S.reqIds[key];
  const starts = trStartSeq(S, args && args.account), runs = !!S.ov && TR_RUN_CMDS.includes(cmd);
  if (runs) trEvOld(S);
  const flight = (async () => {
    let res = await post(cmd, args, S.reqIds[key] || null, intent || null);
    /* api 說重複 = 這一次沒有排進去,拿到的是上一次的結果;中間別處可能啟動過。用新的 id 補一次暫停(多停一次無害),平倉不補(會變成先後兩次)。
       等回條時這裡又按了啟動就不補(稽核 ma-ui-026 八-1) */
    if (res && res.duplicate === true && (cmd === "halt" || cmd === "close_all") && trStartSeq(S, args && args.account) === starts) {
      const again = await post("halt", args && args.account ? { account: args.account } : {}, null, null);
      // 平倉:停到了也留著 duplicate,讓上面知道這次平倉沒有排進去(trCloseMissed);舊回條的結果不往上帶
      res = cmd === "halt" ? again || res : again && again.ok ? { ok: true, duplicate: true } : Object.assign({}, again, { duplicate: true });
    }
    // 主行程先看到換了:畫面跟著重讀、把上一份丟掉
    if (cloud && trNotOwner(res)) { if (cmd === "amounts") { try { S.st = await S.api.tradeStatus(); } catch (_) { } } else await trOwnerLost(S, own, what()); return res; }
    // 等回條時換了人或換了主機:編號不記到新的那一份(新主機的平倉沿用它,api 只回重複、不排)
    if (cloud && !trSameOwner(S, own)) return res;
    /* 每一個雲端寫入都開窗,不只存金額:halt / resume / close_all 的結果一樣只出現在下一份報告裡,
       而 C.pending 那條路只是叫畫面每 2.5 秒問主行程手上那一份,主行程照舊 15 秒才去抓一次——同一個病。
       trSend 是雲端寫入的唯一出口(envApi 的 tradeSend),掛在這裡一處就全收 */
    if (S.env === "cloud" && res && res.ok) ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_BURST_MS, TR_BURST_MAX_MS);
    /* 指令成功 = 事件流多了一筆(暫停 / 恢復 / 連接…):總覽那份 60 秒快取作廢,下一次畫總覽就重讀。
       不作廢的話剛按完「啟動,等新訊號才進場」,事件清單最新一筆還停在上一次(e2e 0.1.8 #76) */
    if (res && res.ok && S.ov) S.ov.at = 0;
    if (runs && !cloud && S.ov) trEvOld(S);
    if ((res && res.ok) || trKindOf(res) === "rejected" || (cmd === "close_all" && res && res.duplicate)) delete S.reqIds[key];
    else if (res && typeof res.requestId === "string") { S.reqIds[key] = res.requestId; (S.reqAt = S.reqAt || {})[key] = sentAt; }
    return res;
  })();
  S.sending[key] = flight;
  try { return await flight; } finally { if (S.sending[key] === flight) delete S.sending[key]; }
}
/* 送「會改變執行狀態」的指令(稽核 S3):一進來就掛 pending——確認框一關、ack 還沒回來的那段時間鈕就已經是過場態,
   不會再開第二個確認框、送第二個 close_all / restart_reconciler。失敗才把 pending 拿掉。 */
async function trRun(want, steps, cmd) {
  const S = TR;
  if (trBtnLocked(S.pending, want === "halted")) return;   // 暫停照送(新的意圖蓋掉舊的過場);啟動在過場中不重複送
  const again = (!!S.pending && S.pending.want === "halted") || (S.alertWant === "halted" && !!S.alertPress);
  S.pending = { want, cmd: cmd || null, at: Date.now(), until: Date.now() + (S.env === "cloud" ? TR_CONFIRM_CLOUD_MS : TR_CONFIRM_MS), over: want === "halted" ? trOver(S.pending, ...Object.values(S.pendBy || {})) : [] };
  if (want === "halted") { Object.assign(S.pending, trHaltSnap(S.st)); if (again) S.pending.marked = true; }
  if (want === "halted") Object.keys(S.pendBy || {}).forEach((id) => { if (S.pendBy[id].want === "running") trClearRunIds(S.reqIds, id); trSlotSet(S, id, null); });   // 整台暫停蓋掉每個帳戶在等的
  const mine = S.pending, ep = trOwnerEp(S), starts = trStartSeq(S, null);   // 跨 await 抓住自己那一顆意圖(同 N8 的規矩,層級從「袋」下到「意圖」)
  trAlert("", null, S); S.ownPaused = null; trPaint();
  let res = null;
  // 每一步之前看自己是不是已經被暫停蓋掉:蓋掉了就不再送下一步(本機啟動的 restart_reconciler)——多一個沒人要的指令,
  // 而且「暫停」之後緊接著冒出「對帳器重新啟動」的事件,讀起來像暫停沒生效
  for (const step of steps) { if (S.pending !== mine) break; res = await step(S); if (!res || !res.ok || trHeldVenue(res)) break; }
  if (trNotOwner(res)) { if (S.pending === mine) S.pending = null; trPaint(); return; }   // 沒送出,trSend 講過了
  const kind = want === "halted" ? "stop" : "start";
  if (want === "halted" && (S.pending === mine || !S.pending) && trStartSeq(S, null) === starts) trOwnPausedMark(S, mine, ep, res);   // 回報比回條先到時過場已經收掉
  /* 已經被更新的那一次意圖取代了(暫停側可重入:第二次按會蓋掉這一顆),或早就收斂清掉了:結果不歸我寫。
     不守的話,先回來的那一趟會把**還在飛的那一次**的過場態清掉,並寫出「暫停沒送到、去交易所撤 key」——
     而它其實正要執行。
     **唯一的例外:平倉那一趟的結果永遠要講**,不管後來誰蓋了 pending。`close_all` 跟 `halt` 共用 `want:"halted"`
     這個槽:先按平倉、再按暫停 → 暫停收斂、鈕變「啟動」,而平倉其實沒送出去、部位還在——沒有這一句,畫面上零提示。
     綁自己那一則(alertPress):有平倉的證據才收,不會被別人的收斂順手清掉。 */
  if (want === "halted" && res && !res.ok && trKindOf(res) === "unknown") mine.maybe = true;
  if (trCloseMissed(mine.cmd, res)) { trAlert(t("tr.ov.evCloseAllFailAny"), "halted", S); S.alertPress = mine; }
  // 主機回了、沒有起平倉:回覆晚到也記;之後這裡又按過啟動就不寫。什麼時候寫看 trStopText,所以不走 trAlert(它會當場唸出來)
  if (res && res.ok && trCloseNot({ cmd: mine.cmd, result: res.result }) && trStartSeq(S, null) === starts) { mine.acked = true; mine.ackedAt = Date.now(); mine.result = res.result; trCloseNotWait(mine);
    Object.assign(S, { heldPart: false, alertText: t("tr.ov.evCloseAllFailAny"), alertWant: "halted", alertSrc: "cmd", alertCode: null, alertPress: mine }); }
  if (S.pending !== mine) {
    if (mine.cmd === "close_all" && !(res && res.ok)) { trAlert(trSendError(res, "stop", S.env), "halted", S); S.alertPress = mine; }
  } else {
    const held = trHeldVenue(res);
    /* 帳戶還沒確認時的啟動:機器收下了、但 HALT 照舊(result "held: …")。當場收掉「啟動中…」(不等逾時、不講沒送到)、
       不補 restart_reconciler。**雲端也照這個 result 收**:偽造它只會讓畫面停在「已暫停」,是安全方向 */
    // 標頭照舊是「已暫停」+「確認帳戶」那一題,不另寫一句(同網頁);讀屏把那一題唸一次(按了啟動卻沒動,不能靜悄悄)
    if (held) { S.pending = null; delete S.reqIds[mine.cmd]; }
    else if (res && res.ok) {
      mine.acked = true; mine.ackedAt = Date.now(); mine.result = res.result;
      if (want === "running" && typeof presFirstDone === "function") presFirstDone();   // 第一次真錢啟動的說明:啟動 ack 成功才記成看過   // 機器收下了(「暫停中…」照樣停用到收斂或逾時,trHaltInFlight)
      // 常駐程式沒在跑時的 halt 只是排進佇列(下次啟動才吃):沒有東西在交易,不必等狀態。
      // **只信本機那條路**:雲端的 result 是用戶主機寫的字典,照它清 pending 等於讓策略碼把過場態關掉
      if (S.env === "local" && res.result && res.result.queued) S.pending = null;
    } else if (trKindOf(res) === "unknown") {
      // 可能已經執行:不說「沒送到」、不叫人重按;留著 pending 看狀態檔,到了就自己清
      mine.unknown = true;
      if (!trCloseSaid(S.alertPress, mine)) { trAlert(t(S.env === "cloud" ? "tr.cloud.cmdUnknown" : "tr.cmdUnknown"), want, S); S.alertPress = mine; }
    } else { S.pending = null; if (!trCloseSaid(S.alertPress, mine)) { trAlert(trSendError(res, kind, S.env), want, S); S.alertPress = mine; trAlertCode(S, res); } }
  }
  trPaint(); trPollSoon(800);
  // 排在 trPaint 之後:它換狀態句時會自己唸一次,後唸的才留在 live region
  const heldV = S.pending === null && trHeldVenue(res);
  if (heldV) srSay(t("tr.acct.reason", { v: trVenueLabel(heldV, true) }));
}

// 被拒的碼記在紅字旁(trPendingCheck 看它判「原因還在不在」);只有機器明確拒絕才有碼
function trAlertCode(S, res) { const rc = trKindOf(res) === "rejected" ? trRejectCode(String((res && res.error) || "")) : null; S.alertCode = rc ? rc.code : null; }
/* 對不上的倉位(設計 v033-decisions 1b-B):標的／換之前／Bitget 現在,下面一句出口。數字原樣、不換算;沒有那一腿寫「沒有倉位」 */
function trPaintMismatch(m) {
  const box = $("tr-mm"); if (!box) return;
  const sig = m ? LANG + "|" + JSON.stringify(m.legs) : "";
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig; box.textContent = ""; box.hidden = !m;
  if (!m) return;
  const leg = (side, q) => {
    if (typeof q !== "number" || !isFinite(q)) return trEl("span", "pos-word", t("tr.mm.none"));
    const g = trEl("span", "pos-leg");
    g.append(trEl("span", "dir " + (side === "long" ? "buy" : "sell"), t(side === "long" ? "tr.rel.long" : "tr.rel.short")), " ",
      trEl("span", "num", q.toLocaleString("en-US", { maximumFractionDigits: 8 })));
    return g;
  };
  const scroll = trEl("div", "pf-scroll"), tbl = trEl("table", "pf-tbl");
  tbl.appendChild(trHead([[t("tr.mm.colSym"), ""], [t("tr.mm.colBefore"), "n"], [t("tr.mm.colNow"), "n"]]));
  const tb = document.createElement("tbody");
  m.legs.forEach((x) => {
    const tr = document.createElement("tr"), a = trEl("td", "n"), b = trEl("td", "n");
    a.appendChild(leg(x.side, x.before)); b.appendChild(leg(x.side, x.now));
    tr.append(trEl("td", "sym", String(x.symbol || "").slice(0, 40)), a, b); tb.appendChild(tr);
  });
  tbl.appendChild(tb); scroll.appendChild(tbl);
  box.append(scroll, trEl("p", "tr-mm-foot", t("tr.mm.foot")));
}
/* 自動下單頁 #tr-go 與策略頁頭〔啟動下單〕共用的判定(spec strategy-page-autotrade §5 trGoClick):鈕字、zv(沒有能下的金額時停用與原因)、
   過場鎖。ask = 換金鑰後要回答「還是同一個帳戶嗎」(鈕字「確認帳戶」、按了開 trAskAccount,不給啟動) */
function trGoView(state, r, pending, nowMs) {
  const ask = state === "halted" && trAcctAsk(r), pendingAcct = !!pending && pending.want === "acct";
  const zv = ask ? { off: false, reason: null } : trZView(state, r || {});
  const key = ask ? (pendingAcct ? "tr.acct.confirming" : "tr.acct.btn")
    : pending ? (pending.want === "halted" ? "tr.stopping" : "tr.starting") : trStopSide(state) || trRestartUnconfirmed(r) ? "tr.stop" : "tr.start";
  const flying = trHaltInFlight(pending, nowMs);
  const locked = ask ? pendingAcct : trBtnLocked(pending, trStopSideNow(state, pending) || trRestartUnconfirmed(r)) || trStartPending(pending) || flying;
  return { ask, pendingAcct, zv, key, flying, locked };
}
/* 按下 #tr-go／策略頁〔啟動下單〕:五道守門照順序,一道都不能少。回實際走的那一步("start" | "acct" | "stop" | "web" | null) */
function trGoClick(b) {
  // 頂列選了一個帳戶:主鈕是那個帳戶的(trPaintScopeBtn),跟列尾同一支
  if (b && b.dataset && b.dataset.scope) { if (b.getAttribute("aria-disabled") !== "true") trAcctAct(b.dataset.scope, b.dataset.act, b); return "scope"; }
  // 雲端停機時這顆是「加值」(外開瀏覽器):主機不在,送什麼都是 409
  // 停機原因(planStopKind):扣款失敗 → 重新付款;切換前低餘額 → 加值;取消到期、自己停的 → 雲端主機頁〔繼續主機〕
  if (TR.env === "cloud" && envCloudKind(TR.st) === "stopped") { const k = planStopKind(); if (k === "fail") planRepay(); else if (k === "hourly") bindGo("topup_cloud"); else planHostGo(); return "web"; }
  if (trStartPending(TR.pending) || trHaltInFlight(TR.pending, Date.now())) return null;   // 啟動在途:主鈕講實話、不能按,暫停走旁邊那顆(#tr-go-stop);暫停在途:停用
  // 換金鑰後要回答「還是同一個帳戶嗎」:這顆就是「確認帳戶」(不給啟動下單——機器會回 held、HALT 照舊)
  if (envHeadState(TR.st, Date.now()) === "halted" && trAcctAsk(trReport())) { if (TR.pending) return null; trAskAccount(b); return "acct"; }
  const stopSide = trStopSideNow(envHeadState(TR.st, Date.now()), TR.pending) || trRestartUnconfirmed(trReport());   // 重開沒停住:整段都只給暫停
  if (trBtnLocked(TR.pending, stopSide)) return null;   // 過場中只鎖啟動那一側;暫停照按
  if (stopSide) { trAskStop(b); return "stop"; }
  trAskStart(b); return "start";
}
/* 「看過」(spec halt-silent-b §4,Wei 12-15 裁示 3):視窗在前景、這台電腦的自動下單頁頁首顯示這一次的自動暫停／讀不到,連續 2 秒
   → 告訴主行程(p1-seen),重複提醒就停。每一次(halt.at／outage.since)報一次;換了一次重新算。永豐 worker 自己的斷線沒有起點,只報交易所 */
const TR_SEEN_MS = 2000;
let trSeenKey = null, trSeenSent = null, trSeenTimer = null;
function trSeenNow() {
  const L = TR_BAGS.local;
  if (ENV.cur !== "local" || !L.open || L.view !== "tr" || trPendAny(L) || !document.hasFocus() || document.visibilityState !== "visible") return null;
  const st = L.st, r = st && st.report, state = st ? trExecState(st) : null;
  if (!r || typeof r !== "object" || r.error) return null;
  if (state === "halted" && envAutoHalt(st) && r.halt.at != null) return { halt: r.halt.at };
  if (trReadFailRun(state, r)) return { venue: r.reconciler.outage.venue, since: r.reconciler.outage.since };
  /* 永豐 worker 自己的斷線:起點在 sinopac_connect.login_retry.since(跟它發的 exchange_unreachable 同一個起點)。頁首一開始重試就寫重試中,
     但照其他家的規則滿 30 分才算看過(Wei 12-16;看過只停重複的提醒,第一則 N3 照發);讀不到起點不回報 */
  if (state === "running" && trVenueIds(r).indexOf("sinopac") >= 0 && typeof trSpRetryAt === "function" && trSpRetryAt(r, "sinopac") !== null) {
    const lr = r.sinopac_connect && r.sinopac_connect.login_retry, since = lr && typeof lr.since === "number" && isFinite(lr.since) ? lr.since : null;
    return since != null && Date.now() / 1000 - since >= TR_EX_UNREACH_P1_MIN * 60 ? { venue: "sinopac", since } : null;
  }
  return null;
}
let trSeenHooked = false;
function trSeenTick() {
  if (!trSeenHooked) {   // 視窗回前景、離開前景:重新起算(重畫要等下一輪輪詢)
    trSeenHooked = true;
    window.addEventListener("focus", () => { trSeenKey = null; trSeenTick(); });
    window.addEventListener("blur", () => { trSeenKey = null; clearTimeout(trSeenTimer); trSeenTimer = null; });
  }
  const x = trSeenNow(), k = x ? JSON.stringify(x) : null;
  if (k === trSeenKey) return;
  trSeenKey = k; clearTimeout(trSeenTimer); trSeenTimer = null;
  if (!k) trSeenSent = null;   // 那一件不在了(讀到、啟動、離開這一頁):下一次再出現就重新送,同一個 key 的下一段也送得出去
  if (!k || k === trSeenSent || typeof window.blave.p1Seen !== "function") return;
  trSeenTimer = setTimeout(() => {
    trSeenTimer = null;
    const y = trSeenNow();
    if (y && JSON.stringify(y) === k) { trSeenSent = k; window.blave.p1Seen(y); } else trSeenKey = null;   // 2 秒內離開了:下一次重畫重新起算
  }, TR_SEEN_MS);
}
function trPaintHeadText() {
  // state = 文字與鈕字用的(雲端讀不到新狀態時 = 上一份回報自己說的,見 envHeadState);綠點另外看保守的 trExecState
  const state = envHeadState(TR.st, Date.now()), hp = trHeadParts(state, trZNow(state)), text = trStateJoin(hp), ro = TR.env === "cloud";
  const kind = ro ? envCloudKind(TR.st) : null, stopped = kind === "stopped", quiet = trAllLayer();   // 全部帳戶、帳戶層:每個帳戶的狀態在帳戶表,這一行不出
  // 綠點只留切換器那一顆(設計 v4 §6):這一行不再畫點,它是這頁狀態的文字載體
  // 標題列狀態行。雲端讀不到新狀態時,後面接「最後更新」(保留上一次的數字,但要講它不是現況)
  const c = (ro && TR.st && TR.st.cloud) || null;
  const staleAt = c && (c.transient ? c.last_ok_at : c.stale && !stopped && c.reported_at ? c.reported_at * 1000 : !TR.st.alive && !stopped && kind === "running" ? c.last_ok_at : 0);
  const stale = staleAt ? t("tr.cloud.stale", { t: trStamp(staleAt / 1000) }) : "", full = stale ? text + " · " + stale : text;
  // 頂列(spec-paused §2.1):每一頁都出短狀態詞,含自動下單頁與雲端視角;沒連交易所、讀取中、讀不到不出。交易所名已在前面的記號裡,句尾不重複
  const id = trVenueId(), has = trTbHas(state), tbState = quiet ? "" : trTbText(state, hp);   // 全部帳戶、帳戶層:狀態逐列寫在帳戶表,頂列不出
  const tbBar = trPoTbWord(has) || tbState;   // 策略組合頁(多帳戶):頂列狀態詞照觸發器選的帳戶(設計稽核 r3 R4)
  // 標題下那一行(§2.2):頂列有詞時去掉開頭那段狀態詞(lead),只講原因、時間與出口;去完沒字整行不出。讀屏與 title 照用整句(full)
  const vis = quiet ? stale : tbState && hp.top && !(trTbUnsure() && state !== "unconfirmed") ? [hp.fail, hp.tail, stale].filter(Boolean).join(" · ") : full;   // 頂列退成「讀不到狀態」時狀態詞沒講過,不去;「可能仍在下單」頂列照講(trTbText),照去
  // 頁首送出的指令失敗(讀不到雲端那一則除外,它另起一行):只換「· 原因」那一段,狀態詞與後果照留(設計實作審查必改 1、對照表 #6)
  const alc = trHeadAlert(TR_BAGS[ENV.cur]);
  const ownP = ro && !alc ? trOwnPausedText(TR) : "";
  const desc = $("tr-desc"); desc.textContent = ""; desc.hidden = !vis && (quiet || !!full) && !alc && !ownP;   // 本來就空(Z 霧開著)照舊留空行
  // 異常停止那一句:tr.diedLead 那一段加重;前面若有「串接失敗 · 」、後面接「最後更新」就不拆
  const pendH = trPendHere(trReport());
  const died = !quiet && state === "dead" && !pendH && !trHostDown(TR.st, Date.now()) && trDeadKind(trReport()) === "died";
  const cutAt = died && full === text && !trHeadFailed(trReport(), trKeyBad(TR.env), TR.scope) ? trDiedCut(vis, t("tr.diedLead")) : -1;
  const tx = trEl("span", "txt");
  // 重開那一條原因行升為正文墨色(警示語氣但不用紅字);HALT 那一條照舊次要灰
  // A′(自動暫停、什麼單都不下)與沒有交易所的重開停止(B0)同 B 一級
  // 用原因句本身定位(同下面 C 的紅字):前面有「串接失敗 · 」、後面接「最後更新」都照樣升(新狀態稽核 §3-1)
  const hr = trReport() || {};
  // 帳戶對不上(halt.unexplained):用戶自己按的暫停也升,那兩句是按啟動前要先做的事(designer halt-unexplained-copy-review §一「顏色」,同網頁 warn)
  const inkReason = state === "halted" && (trRestartKind(hr) || (trHaltStopsAll(hr.halt) && !(trHaltFreeze(hr) && trHaltByUser(hr.halt))) || trAcctAsk(hr) || trHaltUnexplained(hr.halt).length) ? trHaltReasonText(hr, TR.acctDone, () => trHeadBtn(state).key) : "";
  const inkAt = inkReason ? vis.indexOf(inkReason) : -1;
  /* 「可能仍在下單」那一條原因行用紅字(錢可能還在外面暴露、而用戶以為停了);狀態詞本身一般墨色。
     紅的只有原因那一句本身:前面可能有「串接失敗 · 」、後面可能接「 · 最後更新…」(回報過舊),兩種都不能讓紅字消失 */
  const ucReason = state === "unconfirmed" ? t("tr.cloud.restartUnconfirmed") : "", ucAt = ucReason ? vis.indexOf(ucReason) : -1;
  if (cutAt > 0) tx.append(trEl("span", "up", vis.slice(0, cutAt)), vis.slice(cutAt));
  else if (ucAt >= 0) tx.append(vis.slice(0, ucAt), trEl("span", "danger", ucReason), vis.slice(ucAt + ucReason.length));   // 去掉開頭後原因句可能在第 0 字
  else if (inkAt >= 0) tx.append(vis.slice(0, inkAt), trEl("span", "ink", inkReason), vis.slice(inkAt + inkReason.length));
  else tx.textContent = vis;
  if (alc) { tx.textContent = ""; trDescSegs(vis, alc, stale).forEach((g) => tx.append(g.c ? trEl("span", g.c, g.t) : g.t)); }
  // 串接失敗停著:帶設定分頁同一個紅記號(眼睛才不會先落在標題與灰鈕上,把失敗漏掉)
  const failStop = !quiet && trFailStopped(state, hr) && !hp.read;   // 讀帳類舊暫停那兩句不掛「串接失敗」的紅記號(同 trStateParts 的 p.read)
  if (failStop) { const m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); desc.appendChild(m); }
  desc.classList.toggle("fail", failStop);
  desc.appendChild(tx); desc.title = quiet ? vis : full;   // 單行截斷,全文放 title
  // 不改決定的說明掛在狀態句上(spec trade-header-simplify §2-4:title＋可聚焦);會停下的保護(停損不執行)照舊寫在句子裡
  // 虛線只畫在句首的狀態詞「已暫停」上(設計複看必改 2);句首不是它就只掛 title
  if (ownP) { tx.append((vis ? " · " : "") + ownP); desc.title = [desc.title, ownP].filter(Boolean).join(" · "); }
  if (hp.tip && !pendH && !quiet) { const hw = t("tr.halted"), f0 = tx.firstChild;
    if (f0 && f0.nodeType === 3 && f0.nodeValue.indexOf(hw) === 0) { const s0 = trEl("span", "has-tip", hw); s0.title = hp.tip; s0.tabIndex = 0; f0.nodeValue = f0.nodeValue.slice(hw.length); tx.insertBefore(s0, f0); }
    else tx.title = hp.tip; }
  trPaintMismatch(state === "halted" && !pendH ? trHaltMismatch(hr) : null);
  // 帶著出口的句子(「請重開 Blave」「按『啟動下單』重新開始」)不能被截斷:這時候狀態行可以換行
  /* 狀態句換行。**Z 一律換行**:標頭改成三列之後這一行跨滿寬,沒有 .wrap 的狀態會被截成一行、而且看起來很正常——
     被藏掉的正是「部位現在沒有人在管」那半句(設計師在 V2b 點名的陷阱)。running + Z 與「尚未啟動下單 · 最後執行」
     這兩種以前沒有 .wrap,現在靠 trNoAmounts 一起接住 */
  desc.classList.toggle("wrap", !!alc || !!ownP || !!trHostDown(TR.st, Date.now()) || (ro && state === "unknown") || died || failStop || state === "halted" || state === "unconfirmed" || trNoAmounts(trReport()) || (state === "noaccount" && trNoAccountStopped(trReport()))
    || trReadFailRun(state, trReport()));   // 重試中那句帶後果(停損也不執行),不能被省略號吃掉   // 帶出口 / 原因行的句子不截(已暫停的原因行常駐,不可以被省略號吃掉)
  // 狀態變了講一次(輪詢每幾秒重畫,不能每次都講)
  if (TR.lastSaid !== null && TR.lastSaid !== text && text && TR.open && TR.view !== "po" && state !== "loading") srSay(text);
  TR.lastSaid = text;
  // 切換器右邊那一句(tbState,上面跟標題下同一份 hp 算):這一邊的狀態
  const txt = $("tr-tb-txt");
  // 出事(這一格有紅短劃那種事)時,狀態詞加重;其餘灰字
  // 團隊主機(設計 team-mvp-d0 v2 §四):開頭「團隊主機（建立者）」字重 600,別人拿著部署鎖時尾巴多「X正在修改」;單人主機兩個都是 null
  const tmLead = ro && typeof teamTbLead === "function" ? teamTbLead(TR.st) : null, tmEdit = ro && typeof teamTbEditing === "function" ? teamTbEditing(TR.st) : null;
  const tbUp = !!tbBar && envCell(TR.env, TR.st, !!pendH).dot === "bad", tbTip = trRecTip(state, hr), tsig = LANG + "|" + tbBar + "|" + tbUp + "|" + tmLead + "|" + tmEdit + "|" + tbTip;
  if (ENV.sig.tb !== tsig) {
    ENV.sig.tb = tsig; txt.textContent = ""; txt.title = tbTip ? tbBar + " · " + tbTip : tbBar;
    if (tbTip) txt.tabIndex = 0; else txt.removeAttribute("tabindex");
    txt.classList.toggle("has-tip", !!tbTip);
    if (tmLead || tmEdit) txt.title = [tmLead, tbBar, tmEdit].filter(Boolean).join(" · ");
    if (tmLead) { txt.append(trEl("b", "tm-lead", tmLead)); if (tbBar || tmEdit) txt.append(" · "); }
    if (tbUp) txt.append(trEl("span", "up", tbBar));
    else if (tbBar) txt.append(tbBar);
    if (tmEdit) txt.append((tbBar ? " · " : "") + tmEdit);
  }
  // 記號排在這一句的最前面(切換器格內不放):看得見的這一邊連的是模擬還是哪一家交易所
  const mny = has ? envMoney(TR.st) : null, tm = $("tr-tb-mode");
  tm.hidden = !mny; tm.className = "mode " + (mny || "paper"); tm.textContent = envVenueText(mny, id);
  return { state, ro, stopped, failStop };
}
/* 頁首(trPaintHeadText 跑在頂列選的帳戶的視圖上;= 網頁 pfLensSync 後的 renderPfHead):狀態句與頂列短詞換成那個帳戶的,
   主鈕、P1 已讀、雲端那格紅字照整機回報(視圖會拿掉 daemon.reconcilers,down 與整機層要看原回報;點擊時 trReport() 也是整機的) */
function trPaintHead() {
  const sc = trScopeHeadAcct(), h = sc ? (trLensRun(sc, trPaintHeadText, trPaintHeadText), trHeadRaw()) : trPaintHeadText();
  const state = h.state, ro = h.ro, stopped = h.stopped, failStop = h.failStop, c = (ro && TR.st && TR.st.cloud) || null;
  trSeenTick();
  /* 雲端連續讀不到:同樣寫在全頁唯一的紅字槽(讀得到了就自己收掉)。
     **這一格現在也裝指令的失敗**(§1.4 那五種話),所以這裡只准動自己那一則:
     不成立時只收自己寫的那句,不可以把剛送完指令寫上去的錯誤一起洗掉。 */
  if (ro) {
    if (envUnreachAlert(c, Date.now())) { if (TR.alertSrc !== "cmd") trAlert(t("tr.cloud.unreach", { t: trStamp((c.last_ok_at || 0) / 1000) }), null, TR, "unreach"); }   // 斷線正是暫停送不到的主因:那句還在就不蓋(稽核 八-3)
    else if (TR.alertSrc === "unreach") trAlert("");
  }
  trAlertShow();
  trPaintAcctTrig();
  // 全頁級的「只能看」退場(規格 §6):啟動 / 暫停在雲端按得動之後,那一句就是假話。
  // 金額與連接交易所這一批還沒開,各自在自己的位置講(S4 / S5),不在這裡出一句整頁級的
  trPaintRoNote(null);
  trPaintQuote(TR.pending ? null : state);
  if (typeof udPaintTrade === "function") udPaintTrade(false);   // 下單中的策略用到、過期的手動資料(renderer/userdata.js;只在這台電腦)
  trPaintVerdict(stopped);
  // 執行鈕:沒帳戶時不放(那顆「連接交易所」在 onboard 裡,同畫面不出現兩顆主要鈕)。
  // 同一顆鈕就地更新、不重建:確認框關掉之後焦點要回得到它,輪詢重畫也不能把焦點洗掉。
  const act = $("tr-act");
  let b = $("tr-go");
  /* 存完金額、等主機回報那一行(spec-desktop-waiting-states §2)。條件是 sentOn && 沒再改 && 存檔沒失敗,
     **跟 Z、跟金額、跟 trExecState 都無關**:非 Z(有金額,常見的那一種)也要出,鈕照樣能按、不擋——
     機器拿的是它手上那一份設定,而那一份在 ack 送回來之前就寫好了(runtime/command_listener.py:2387 → :4602),
     所以這一行講的只有「這一頁的數字還是舊的」,不是警告。
     常態句分兩版,判準是**鈕到底能不能按**(zv.off),不是 trNoAmounts:重開沒確認停住(C)+ 沒有金額
     那一格 trZView 回 none(鈕照樣能按,§8 照現行),拿 trNoAmounts 當判準就會一邊說「回報進來就能啟動」
     一邊讓人按得下去——正是這一批在修的那種自相矛盾。noStart(B0)沒有啟動鈕,也不能講「就能啟動」。 */
  // 要回答帳戶確認時(已暫停 + book_hold 在問):主鈕換成「確認帳戶」,Z 的停用不出(spec §1:Z 時也一樣)
  const gv = trGoView(state, trReport(), TR.pending, Date.now()), ask = gv.ask, pendingAcct = gv.pendingAcct, zv = gv.zv;
  if (failStop) zv.reason = null;   // 狀態句已帶出口(到「設定」):此刻該處理的是登入,不叫人去配金額(鈕照樣停用)
  const pend = trAmountsEdited() ? null : trPendKey(TR, Date.now(), zv.off && !zv.noStart);
  // 雲端而且不知道現況:不放主鈕——「暫停下單」「啟動下單」哪一個字都是在替它下結論(這一刀的鈕本來就不能按,說明行還在)
  // 沒有交易所、但主機重開停著(B0):一定是 Z,不出「啟動下單」;出口是〔連接交易所〕,連好後啟動下單的 resume 清掉重開停住(v2 §9-1)
  // 統一／群益本機開通中(setup,只有這台電腦視角):主鈕換成「繼續」回到那家的開通清單(同設定 › 帳戶那一列);啟動 / 暫停都不出。
  // 群益本機入口旗標關著的版本沒有那份清單:不給「繼續」(同設定 › 帳戶那一列),只留標頭
  const pcBtn = $("tr-pres-continue");
  if (!b || stopped || (state !== "halted" && state !== "running")) trPaintHlBtn(null);   // 下面幾條會提早結束,先收掉
  if (state === "setup" && !stopped && TR.env === "local") {
    if (b) { if (document.activeElement === b) $("tr-h").focus(); b.remove(); }
    trPaintGoStop(false); trPaintNoAmt(null);
    const sv = trVenueIds(trReport())[0];
    if (sv !== "president" && !CAPL_LOCAL_ON) { if (pcBtn) pcBtn.remove(); return; }
    const go = pcBtn || trEl("button", "btn-fill"); go.className = "btn-fill"; go.textContent = t("cap.continue"); go.dataset.venue = sv; delete go.dataset.stop;
    if (!pcBtn) { go.type = "button"; go.id = "tr-pres-continue"; go.addEventListener("click", () => cxModalOpen(go, go.dataset.venue)); act.appendChild(go); }
    return;
  }
  // 統一登入停了、對帳程式還活著:〔繼續〕回開通框的確認登入,描邊排在「暫停下單」左邊;暫停鈕照舊在
  const spHeld = !stopped && (typeof trSpHeldRun === "function" && trSpHeldRun(state, trReport()));   // 永豐:雲端視角也給〔重新登入〕(開通框兩個視角都接得住確認登入)
  const presHeld = (TR.env === "local" && !stopped && trPresHeldRun(state, trReport())) || spHeld;
  if (pcBtn && (!presHeld || !$("tr-go"))) { if (document.activeElement === pcBtn) $("tr-h").focus(); pcBtn.remove(); }
  const b0 = state === "noaccount" && trNoAccountStopped(trReport());
  // 全部帳戶、帳戶層:啟停在總覽帳戶表的每一列,右上角空(spec multi-account-manage §2.3)
  if (trAllLayer()) {
    if ((b && document.activeElement === b) || (pcBtn && document.activeElement === pcBtn)) $("tr-h").focus();
    if (b) b.remove(); if (pcBtn) pcBtn.remove();
    trPaintGoStop(false); trPaintNoAmt(null); trPaintGoCfg(null); return;
  }
  if (!stopped && (b0 || state === "noaccount" || state === "loading" || (ro && state === "unknown"))) { if (b) { if (document.activeElement === b) $("tr-h").focus(); b.remove(); } trPaintGoStop(false); trPaintNoAmt(pend); return; }
  // 團隊主機的成員看建立者停機的主機:沒有開機、付款那類鈕(只有建立者能開);停機句在頁頭(trPaintVerdict)
  if (ro && stopped && typeof teamCloudMember === "function" && teamCloudMember(TR.st)) {
    if (b) { if (document.activeElement === b) $("tr-h").focus(); b.remove(); }
    trPaintGoStop(false); trPaintNoAmt(pend);
    return;
  }
  if (!b) {
    b = trEl("button", "btn-fill"); b.type = "button"; b.id = "tr-go";
    b.addEventListener("click", () => trGoClick(b));
    act.appendChild(b);
  }
  trPaintHlBtn(state);   // 要在 tr-go 之後:插在它左邊
  if (trPaintScopeBtn(b)) return;
  if (ro && stopped) {
    b.textContent = t({ fail: "plan.repay", ended: "plan.resumeWeb", self: "plan.resumeHostWeb" }[planStopKind()] || "plan.addCredit");
    b.disabled = false; b.hidden = false; b.title = ""; b.classList.remove("is-busy", "is-ro");
    b.setAttribute("aria-disabled", "false"); b.removeAttribute("aria-describedby");
    trPaintGoStop(false); trPaintNoAmt(pend);
    return;
  }
  // 登入停了:能解決的只有〔重新登入〕→ 實心,〔暫停下單〕退成描邊(Wei 11-04,只這個場景;開通中的 cap.continue 不動)
  if (presHeld) {
    let go = $("tr-pres-continue");
    if (!go) {
      go = trEl("button", "btn-fill", ""); go.type = "button"; go.id = "tr-pres-continue"; go.dataset.venue = "president";
      go.addEventListener("click", () => { if (go.dataset.stop === "1" && go.dataset.venue === "president") trackFeature("pres_stop_cont"); cxModalOpen(go, go.dataset.venue); });
      act.insertBefore(go, b);
    }
    go.className = "btn-fill"; go.dataset.stop = "1"; go.textContent = t("tr.presRelogin");
    go.dataset.venue = spHeld ? "sinopac" : "president"; if (spHeld) go.textContent = t("sp.relogin");
  }
  b.classList.toggle("btn-out", presHeld); b.classList.toggle("btn-fill", !presHeld);
  b.classList.remove("is-ro"); b.removeAttribute("aria-describedby");
  // 指令通道通不通:本機看常駐程式;雲端看主機在不在 running(指令是 api 排進佇列、機器自己取,跟本機那支 listener 無關)
  const up = ro ? envCloudKind(TR.st) === "running" : trChannelUp(TR.st);
  // 重開沒停住(含已按暫停之後):主鈕一律「暫停下單」,「啟動下單」不出現——按啟動會清掉重開紀錄、叫起一支還沒確認停下的舊程式;該做的是更新
  b.textContent = t(gv.key);
  // 啟動過場用 aria-disabled(不是 disabled):disabled 的鈕會把焦點丟到 BODY。暫停過場整段 disabled(下面 flying),兩者都掛 is-busy
  const busy = !!TR.pending, flying = gv.flying, locked = gv.locked;
  b.setAttribute("aria-disabled", locked ? "true" : "false"); b.classList.toggle("is-busy", busy);
  trPaintGoStop(trStartPending(TR.pending));
  // 沒有策略設金額(§8):啟動下單停用、原因行常駐(aria-describedby 指過去)
  // 空狀態導引(spec-autotrade-empty):純 Z 時原因行、頁首鈕字與停用鈕的說明跟著缺的那一步換;其餘照 zv
  const zg = trHeadBtn(state, gv, pend).zg;
  if (zg.reason !== undefined) trPaintNoAmt(zg.reason, trZVars(zg.reason));
  else trPaintNoAmt(pend || zv.reason, zv.book ? { n: trBookQty(zv.book) } : null);
  trPaintGoCfg(zg.btn, zg.fill, zg.zc);
  if (zv.off || zv.book) b.setAttribute("aria-describedby", zg.desc);   // 帳本非空那句講的是按下去會發生什麼,讀屏也要聽到
  if (trStartPending(TR.pending)) b.setAttribute("aria-describedby", "tr-go-hint");
  // 狀態不明時鈕照給、而且不看狀態檔裡的 listener 旗標(那份檔就是不能信的那個):暫停是安全方向
  const usable = state === "unknown" ? !!(TR.st && TR.st.alive) : up;
  // 平倉後解除進行中(④):不給啟動。暫停一拿掉,flatten 收尾 kick 的那一輪會照策略開回部位,接著金鑰被刪(機器端也擋,稽核 closeout3 S2)
  const ubRun = !!(TR.ub && TR.ub.state === "run");
  if (ubRun && document.activeElement === b) { $("tr-h").focus(); TR.focusParked = true; }
  // disabled 的鈕會把焦點丟到 BODY(確認框關掉時焦點剛還給它):先把焦點交給標題(tabindex=-1),再停用
  if (flying && document.activeElement === b) { $("tr-h").focus(); TR.focusParked = true; }
  b.disabled = flying || zv.off || (!busy && !usable);   // zv.off:沒有策略設金額時啟動下單**永遠**按不了(不變式,tests/check_shell_trade.js 列舉)
  // 暫停收斂(或逾時)放開之後,焦點還回主鈕——停在標題或掉到 body 都等於把鍵盤使用者丟在原地(新狀態稽核 §3-8)
  if (ubRun) b.disabled = true;   // 焦點已在上面交給標題;下一行看到停用就不還回來
  // 最多一顆主鈕(spec trade-header-simplify §2-2):啟動不了、旁邊已經有讓它可行的那顆(設定金額、選擇策略…)時,不擺停用的啟動下單陪襯
  const lone = zv.off && !!zg.btn;
  if (lone && document.activeElement === b) $("tr-h").focus();
  b.hidden = lone;
  if (!flying && TR.focusParked) { TR.focusParked = false; const ae = document.activeElement; if (!b.disabled && (!ae || ae === document.body || ae === $("tr-h"))) b.focus(); }
  b.title = zv.off ? "" : ubRun ? t("tr.ub.runLine") : !busy && !usable ? t("tr.cmdUnavailable") : "";   // 停用的原因在原因行,不讓「連不上」蓋掉它
}
/* 啟動在途時主鈕右邊那顆「暫停下單」(spec-desktop-start-pending-stop §2 B)。文字鈕、不是第二顆實心鈕;
   只在 want:"running" 的過場出現,收斂或被暫停蓋掉就收。焦點不搬過來:剛按完啟動的人按 Enter 不該變成開暫停框。
   主鈕的 aria-describedby 指向旁邊那句只給讀屏的說明,過場開始時播一次。 */
/* 備案 B(post-connect-flow;設計稽核 review-post-connect-b 必改 1):純 Z(沒有能下的金額)時,動作列多一顆鈕,
   放在停用的「啟動下單」左邊;原因行只留一句話,頁首高度不跳(#108)。
   spec-autotrade-empty v3:缺的是哪一步(zc)就寫那件事、按了直接做,而且實心(它是畫面上唯一能按的鈕);
   沒路由、這家下不了(zc = null)照舊描邊「到策略組合」。部位上霧時由 trZGuide 收掉(卡上那顆是唯一的鈕) */
function trPaintGoCfg(key, fill, zc) {
  let u = $("tr-go-cfg");
  TR.zBridge = !!key;
  if (!key) { if (u) { if (document.activeElement === u) $("tr-h").focus(); u.remove(); } return; }
  if (!u) { u = trEl("button", "btn-out", ""); u.type = "button"; u.id = "tr-go-cfg"; u.addEventListener("click", () => trZGo(u.dataset.go, u)); $("tr-act").insertBefore(u, $("tr-go")); }
  u.dataset.go = zc || "cfg"; u.dataset.fk = "go-" + u.dataset.go;
  u.classList.toggle("btn-fill", !!fill); u.classList.toggle("btn-out", !fill);
  if (u.textContent !== t(key)) u.textContent = t(key);
}
/* 頁首鈕與部位霧卡上的鈕按下去(spec §4):選擇策略 = 到配置頁、開選擇策略框(opener 是配置頁的 #tr-pick,確定後焦點落在第一個金額格);
   設定金額 = 到配置頁、焦點在第一個金額格;新增策略 = 側欄＋同一個新增策略框 */
async function trZGo(kind, from) {
  if (kind === "noStrat" || kind === "noVenue") { if (typeof nsOpen === "function") nsOpen(from); return; }
  if (kind !== "pick" && kind !== "amt" && kind !== "draft") { poOpen("cfg", true); return; }
  await poOpen("cfg");
  if (TR.view !== "po") return;
  if (kind === "amt" || kind === "draft") { trFocusFirstAmt(); return; }
  const b = $("tr-pick");
  if (b && b.isConnected && !b.disabled) { psToAmt = true; await psOpen(b); if ($("ps-scrim").hidden) psToAmt = false; } else $("po-h").focus();
}
function trFocusFirstAmt() { const i = $("po-cfg").querySelector(".amt-in:not(:disabled)"); if (i && i.offsetParent) i.focus(); else psRefocus(); }
/* 鈕旁的原因行(Z 時常駐,--ink-3 12px,在狀態行下面自己一行)。句子裡的「部位」做成連結,點了切到部位分頁。
   **節點常駐、只換內容**(e2e 0.1.8 #108):原本沒有原因就把節點拿掉,連續操作時頁首高度一下多 22px 一下少 22px,
   分頁列跟著跳、容易點錯。沒有原因時清空內容,高度由 CSS 的 min-height 佔著 */
/* 帳本上機器人部位的總量,給原因行那一句:口數 venue 寫「3 口」(Σ|口數|),加密寫「300 USDT」(帳本的 size 是成本,同 trReleaseRows 的列)。
   一台機器一個 venue,整本同一種單位;混到的話以口數為準(口數那幾列才是會被平掉的合約) */
function trBookQty(rows) {
  const lots = rows.filter((x) => x.lots), sum = (a) => a.reduce((s, x) => s + Math.abs(x.v), 0);
  if (lots.length) { const n = sum(lots); return trLotsFmt(n) + " " + t(trLotsKey(Math.round(n), "tr.lotsUnit", "tr.lotUnit")); }
  return trWithUnit(trFmt(sum(rows)));
}
function trPaintNoAmt(key, vars) {
  let p = $("tr-noamt");
  if (!p) { p = trEl("p", "tr-noamt", ""); p.id = "tr-noamt"; $("tr-quote").after(p); }   // 行情句之後:狀態句 → 行情句 → Z 佔位行
  // 這一行裡有可 Tab 的「部位」連結:清空 / 重建之前焦點在它身上的話先交給標題,不然會掉到 BODY
  const hadFocus = p.contains(document.activeElement);
  TR.noAmtLink = !!key && t(key, vars).toLowerCase().indexOf(t("po.nav").toLowerCase()) >= 0;
  if (!key) { if (hadFocus) $("tr-h").focus(); p.textContent = ""; p.classList.remove("cx-wait"); delete p.dataset.key; return; }
  if (p.dataset.key === key + "|" + LANG + (vars ? "|" + JSON.stringify(vars) : "")) return;   // vars(帳本口數)變了也要重畫
  if (hadFocus) $("tr-h").focus();
  p.dataset.key = key + "|" + LANG + (vars ? "|" + JSON.stringify(vars) : ""); p.textContent = "";
  /* 等回報那一句前面加 16/2 圓環 spinner(§2-3c):讓「正在發生某件事」出現在停用的鈕正下方、
     離接觸點幾個 px,而不是讓一顆靜止的灰鈕自己解釋。**spinner 只放在句子上,不放進鈕裡**——
     放進鈕裡就是規則 6 要避免的那個誤讀(用戶按的是儲存,不是啟動下單)。沿用 §5 的 .cx-wait,不新做元件。
     句子整段包在一個 span 裡:.cx-wait 是 flex,不包的話每個文字節點都會變成一個 flex item,句子會被切成好幾欄 */
  const wait = key === "tr.cloud.startPendAmounts" || key === "tr.cloud.startPendAmountsStale" || key === "tr.cloud.startPendSlow";
  p.classList.toggle("cx-wait", wait);
  if (wait) { const sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); p.appendChild(sp); }
  const line = wait ? trEl("span", "") : p;
  const text = t(key, vars), word = t("po.nav"), at = text.toLowerCase().indexOf(word.toLowerCase());   // 句子裡的「策略組合」是連結(兩頁之間唯一的一條);不分大小寫才兩語都接
  // 備案 B:Z 時出口是動作列的「到策略組合」(trPaintGoCfg),原因行只留一句話。有金額、但這家都下不了(加密策略、改綁統一)講成「還沒有{venue}能下的策略金額」
  if (key === "tr.startOffNoAmt") {
    const rr = trReport() || {}, a = (rr.config || {}).amounts || {};
    // 整機層(多帳戶,分類表 C):逐帳戶看,點名有金額卻下不了的那個帳戶的交易所(原本只看原本那個帳戶的那一欄與交易所)
    const ls = trWholeLenses(rr, true), hit = ls ? ls.find((x) => Object.values((x.config || {}).amounts || {}).some((v) => Number(v) > 0)) : null;
    const any = ls ? !!hit : Object.keys(a).some((k) => Number(a[k]) > 0), vid = hit ? trVenueIds(hit)[0] : trVenueId();
    line.append(trUnrouted(rr).length ? t("tr.startOffNoRoute") : any ? t("tr.startOffNoVenueAmt", { venue: trVenueLabel(vid, true) }) : t("tr.cfgNull"));   // 沒有金額、讀得到設定的那幾格由 trZGuide 換成缺哪一步;剩下的是設定讀不到
  } else if (at < 0) line.append(text);
  else {
    const a = trEl("button", "btn-quiet tr-noamt-link", text.slice(at, at + word.length)); a.type = "button"; a.addEventListener("click", () => poOpen("cfg", true));
    line.append(text.slice(0, at), a, text.slice(at + word.length));
  }
  if (wait) p.appendChild(line);
}
/* 配置頁儲存列格位的「去啟動」(post-connect-flow 第 4 列):envHeadState 每個值都列舉,新增狀態時這裡要跟著決定。
   running／unconfirmed → 不畫(在下單,或可能仍在下單);dead → 還沒開始下單;halted → 下單已暫停;
   loading／unknown／setup／noaccount → 不畫(還沒有可以啟動的東西,自動下單頁會講原因)。沒有這家能下的金額也不畫 */
/* 一家都沒連,而且沒有正在連的:沒有綁定、回報裡沒有帶金鑰的交易所(綁定中、失敗)、券商沒有開通中、剛送出的連接還沒回報(同網頁 pfNoVenueYet) */
function trNoVenueYet(r) {
  const vs = (r && r.venues) || {};
  if (trVenueIds(r).length || Object.keys(vs).some((id) => vs[id] && vs[id].credentials)) return false;
  if (r && (r.capital_connect || r.capital_local_connect || r.president_connect)) return false;
  return !TR.cxSaved && !TR.cxPend && !(typeof spCxOn === "function" && spCxOn(TR, Date.now()));
}
function trGoStartKey(state, r) {
  const M = { running: null, unconfirmed: null, dead: "po.goIdle", halted: "po.goHalt", loading: null, unknown: null, setup: null, noaccount: "tr.noAccount" };
  if (!Object.prototype.hasOwnProperty.call(M, state)) return null;
  if (state === "noaccount" && !trNoVenueYet(r)) return null;
  if (r && (r.__acct || trMulti(r))) return null;   // 多帳戶:啟停在總覽的帳戶表,儲存列不導過去(= 網頁 pfGoStartKey)
  return M[state] && trTradableFunded(r || {}) > 0 ? M[state] : null;
}
/* 儲存列「去啟動」那一格的守門(paintBar 與 cfgAutoCheck 共用):過場中、要確認帳戶、金鑰被拒、上次存失敗、讀不到設定都不畫 */
function trCfgGoKey(cfgBad) {
  return TR.save !== "failed" && !cfgBad && !TR.pending && !trAcctAsk(trReport()) && !trKeyBad(TR.env) ? trGoStartKey(envHeadState(TR.st, Date.now()), trReport()) : null;
}
/* 配置頁沒連帳戶、有草稿時主鈕換〔連接帳戶〕(spec connect-autosave §2-1):這台電腦、單帳戶、一家都沒連、機器會自動儲存
   (回報帶 amounts_if_idle;舊 runtime 照 §11-1 退回〔還原〕〔儲存〕,不出一顆做不到它說的事的鈕)。
   雲端不做(連接框在雲端是兩段式、amounts 的 if_idle 要 api 放行,A1 未上) */
function trCfgCxDraft() {
  const r = trReport();
  return TR.env === "local" && !!r && r.amounts_if_idle === true && !trMulti(r) && envHeadState(TR.st, Date.now()) === "noaccount" && trNoVenueYet(r);
}
/* 「確認帳戶」的確認框(spec-account-confirm §2.2):主鈕「同一個帳戶」、次鈕「不同帳戶」(不用紅色:兩個都是正當答案、都不下單);
   預設焦點與 Esc 在取消(confirmBox 本來的行為)。送的是 book_account_confirm {venue, same},沒有任何祕密;
   pending 用 "acct",報告裡 book_hold 不見了才收斂(trPendingCheck)。答完 HALT 照舊,主鈕自己換回「啟動下單」 */
function trAskAccount(opener) {
  const h = trBookHold(trReport()); if (!h) return;
  const venue = h.venue, v = trVenueLabel(venue, true);
  const send = (same) => {
    srSay(t("tr.acct.sent"));
    return trRun("acct", [(S) => trSend(S, "book_account_confirm", { venue, same }).then((res) => {
      if (res && res.ok) S.acctDone = { venue, outcome: res.result && typeof res.result === "object" ? String(res.result.outcome || "") : "" };
      // 機器拒絕(ok:false,"ValueError: …"):過場由 trRun 收掉、講機器的原因,去掉 Python 的例外名(同網頁)
      else if (res && typeof res.error === "string") return Object.assign({}, res, { error: res.error.replace(/^ValueError: /, "") });
      return res;
    })], "book_account_confirm");
  };
  confirmBox(trCloudBox({ title: t("tr.acct.title", { v }), opener, lines: [t("tr.acct.body", { v }), t("tr.acct.ifSame", { v }), t("tr.acct.ifDiff", { v })],
    ok: t("tr.acct.same"), onOk: () => send(true), alt: { label: t("tr.acct.diff"), onOk: () => send(false) } }));
}
// 「{time} 讀到的部位」的時間:當天只寫 HH:mm,其他天 MM/DD HH:mm
function trRelTime(ms, nowMs) { const d = new Date(ms); return d.toDateString() === new Date(nowMs).toDateString() ? trHM(ms) : trMD(d) + " " + trHM(ms); }
function trPaintGoStop(on) {
  let s = $("tr-go-stop"), hint = $("tr-go-hint");
  if (!on) { if (s) s.remove(); if (hint) hint.remove(); TR.goStopSaid = false; return; }
  if (!s) {
    s = trEl("button", "btn-quiet tr-go-stop", t("tr.stop")); s.type = "button"; s.id = "tr-go-stop";
    // 框的 opener 給主鈕:選了暫停之後這顆會收掉,焦點回到它身上就掉到 BODY 了
    s.addEventListener("click", () => {
      const r = trReport(), a = trScopeLayer(r) ? trScopeAcct(r) : null, op = $("tr-go") || s;
      if (a) { if (trStartPending(trSlot(TR, a.id))) trAcctPause(op, a); } else if (TR.pending) trAskStop(op);
    });
    $("tr-act").appendChild(s);
  }
  s.textContent = t("tr.stop");
  if (!hint) { hint = trEl("span", "sr-only", ""); hint.id = "tr-go-hint"; $("tr-act").appendChild(hint); }
  hint.textContent = t("tr.startingHint");
  if (!TR.goStopSaid) { TR.goStopSaid = true; srSay(t("tr.startingHint")); }
}
function trPaintRoNote(key) {
  const n = $("tr-ro-note"), sig = LANG + "|" + key;
  if (ENV.sig.ro === sig) return;
  ENV.sig.ro = sig; n.textContent = ""; n.hidden = !key;
  if (!key) return;
  const go = trEl("button", "btn-quiet", t("plan.openWs")); go.type = "button";
  go.addEventListener("click", () => window.blave.openExternal(planWebUrl()));
  n.append(t(key) + " ", go);
}
const TR_QUOTE_VENUE = { capital: "cap.venue", president: "pres.venue", sinopac: "sp.venue", touchance: "tr.quote.venue.touchance" };
const TR_QUOTE_SHORT = { capital: "tr.quote.short.capital", president: "tr.quote.short.president", sinopac: "tr.quote.short.sinopac", touchance: "tr.quote.short.touchance" };
// 台指期實盤行情來源那一句(trQuoteLine):狀態句正下方自己一行、.tr-ro-note 的字級;退路句 .is-fallback 升一階;不播讀屏(是事實不是事件)
function trPaintQuote(state) {
  const stored = trStored() || {}, lots = Object.keys(stored).some((n) => stored[n] > 0 && trRowIsLot(n));
  const n = $("tr-quote"), q = trQuoteLine(trReport(), TR.env, trVenueId(), state, lots), sig = LANG + "|" + (q ? q.key + "|" + q.why + "|" + q.broker + "|" + (q.b || q.broker) + "|" + !!q.tc : "");
  if (ENV.sig.quote === sig) return;
  ENV.sig.quote = sig; n.hidden = !q; n.classList.toggle("is-fallback", !!(q && q.fallback));
  const b = q ? { broker: t(TR_QUOTE_VENUE[q.broker] || "pres.venue"), b: t(TR_QUOTE_SHORT[q.b || q.broker] || "tr.quote.short.president") } : null;
  n.textContent = q ? t(q.key, { ...b, why: q.why ? t(q.why, b) : "" }) : "";
}
// 停機:紅記號 + 一段話(數字來自方案頁同一個來源;拿不到數字就用不帶數字的那句,不寫死)
function trPaintVerdict(on) {
  const tmStop = on && typeof teamStoppedText === "function" ? teamStoppedText(TR.st) : null;
  const box = $("tr-verdict"), v = on ? planVars() : null, k = on ? planStopKind() : "", sig = LANG + "|" + (on ? v.m + "|" + v.h + "|" + k + "|" + v.gu + "|" + tmStop : "");
  box.hidden = !on;
  if (ENV.sig.verdict === sig) return;
  ENV.sig.verdict = sig; box.textContent = "";
  if (!on) return;
  const row = trEl("div", "verdict"), mark = trEl("span", "fault-mark"); mark.setAttribute("aria-hidden", "true");
  // 團隊主機的成員:停機的是建立者的主機,付款與刪機的事不歸他;只講等誰開機(設計 team-mvp-d0 v2 §四)
  if (tmStop) { row.append(mark, trEl("span", "", tmStop)); box.appendChild(row); return; }
  // 方案制:扣款失敗與取消到期都講刪機日(grace_until);用戶自己停的講方案照常;都不講餘額
  const gu = (key) => t(v.gu ? key : key + "NoNum", v);
  const body = trEl("span", "", k === "fail" ? gu("tr.cloud.stoppedPlan") : k === "ended" ? gu("tr.cloud.stoppedEnded") : k === "self" ? t("tr.cloud.stoppedPlanOk") : v.m && v.h ? t("tr.cloud.stoppedBody", v) : t("tr.cloud.stoppedBody0"));
  // 第二行講停著不管的後果(續扣、刪機);用戶自己停的方案照常續約,沒有這一行
  const after = k === "fail" ? gu("tr.cloud.stoppedPlan2") : k === "ended" ? gu("tr.cloud.stoppedEnded2") : k === "self" ? "" : v.m && v.h ? t("tr.cloud.stoppedBody2", v) : t("tr.cloud.stoppedBody02");
  if (after) body.append(document.createElement("br"), after);
  row.append(mark, body);
  box.appendChild(row);
}

/* 雲端的確認框:標題列的「雲端」記號 + 錢記號,鈕正上方再講一次目的地(規格 §5:同一件事刻意講三次——
   花真錢的動作,人要在按下去的前一秒知道他在動哪一台)。本機不給這兩個參數,框逐位元組不變。 */
function trCloudBox(o) {
  if (TR.env !== "cloud") return o;
  const id = trVenueId(), money = envMoney(TR.st), r = trReport();
  // 整機層(多帳戶,分類表 C):框腳列每個會起來的帳戶的交易所,不只原本那個(trWhereTidy 收掉空段)
  const ven = trMulti(r) && !r.__acct && trAcctList(r).length ? (o.ven != null ? o.ven : trWholeVenueText(r)) : trVenueLabel(id, true);
  o.env = "cloud"; o.mark = envMoneyText(money) || null; o.markKind = money || null;
  o.footWhere = trWhereTidy(t("tr.cloud.footWhere", { where: t("env.cloud"), money: envMoneyText(money), venue: ven }));
  if (o.own === false) { delete o.own; return o; }
  return trOwned(o);
}
/* 啟動還沒生效時按暫停:框最上面講清楚「排在啟動後面、最後停在暫停、中間若已下單部位會留著」。不寫「取消」——做不到。
   不再叫人去選「暫停並關閉部位」:那顆鈕就在框底,第二段也講了它平掉什麼(設計稽核 S3) */
function trStopAfterStartLead() {
  const row = trEl("div", "verdict is-calm"), mark = trEl("span", "fault-mark"); mark.setAttribute("aria-hidden", "true");
  row.append(mark, trEl("span", "", t("tr.stopAfterStart")));
  return row;
}
// 模擬帳戶沒有交易所、也沒有你手動開的單:暫停框用模擬那組(不講「交易所上的停損單」;spec retention-p1 §6.1)
/* acct(多帳戶,設計稽核 M1):帳戶範圍的暫停框——同一個框,標題「暫停「{name}」」、主鈕〔暫停下單〕、送帶 account 的 halt／close_all;
   一般那句拆兩段(macct.stopLead＋macct.stopNamed,同網頁);模擬、self_ledger、凍結三種變體照現行。不寫「其他帳戶照常下單」(canon confirm-modal) */
function trAskStop(opener, acct) {
  const r = trReport() || {}, freeze = trHaltFreeze(r), choice = (trIsPaper() ? "tr.stopChoicePaper" : r.self_ledger === true ? "tr.stopChoiceSelf" : "tr.stopChoice") + (freeze ? "Freeze" : "");
  if (acct) {
    const named = choice === "tr.stopChoice" ? [t("macct.stopLead"), t("macct.stopNamed", { name: acct.name })] : freeze ? [trFreezeLead(r, choice, acct), t(choice + "2")] : [t(choice)];
    const cl = TR.env === "cloud", starting = trStartPending(trPendHere(r)), go = (close) => { trackEvent("macct_pause", { close: close ? (cl ? "c_y" : "l_y") : (cl ? "c_n" : "l_n") }); trAcctDo(acct, close ? "close_all" : "halt", close ? { account: acct.id } : { account: acct.id, reason: "desktop ui" }); };
    if (starting) trackFeature("trade_stop_start");
    confirmBox(trCloudBox({ title: t("macct.pauseTitle", { name: acct.name }), ownStop: true, lead: starting ? trStopAfterStartLead() : null, mark: trIsPaper() ? t("tr.mode.paper") : null, opener,
      lines: named.concat([t(trNoAmounts(r) ? "tr.closeAllWarn2Z" : "tr.closeAllWarn2")]), ok: t("tr.stopKeep"), onOk: () => go(false),
      alt: r.can_flatten === true ? { label: t("tr.stopFlat"), danger: true, onOk: () => go(true) } : null }));
    return;
  }
  if (trStartPending(TR.pending)) trackFeature("trade_stop_start");
  confirmBox(trCloudBox({
    title: t("tr.stop"), ownStop: true, mark: trIsPaper() ? t("tr.mode.paper") : null, opener,
    lead: trStartPending(TR.pending) ? trStopAfterStartLead() : null,
    // 重開沒停住(C):沒有啟動鈕,「之後按啟動下單」要先更新(audit S1)
    // 凍結時選句只講暫停期間不送單,「暫停並關閉部位」那句另起一行(<選句>2)
    lines: trStopAllLines(r, choice, freeze)
      .concat([trRestartUnconfirmed(r) ? t("tr.cloud.closeAllWarn2Unconfirmed") : t(trNoAmounts(r) ? "tr.closeAllWarn2Z" : "tr.closeAllWarn2")]),
    ok: t("tr.stopKeep"), onOk: () => trRun("halted", [(S) => trSend(S, "halt", { reason: "desktop ui" })], "halt"),
    // 沒有平倉層的 workspace 不給「看起來成功但沒平」的鈕(同雲端 can_flatten)
    alt: r.can_flatten === true ? { label: t("tr.stopFlat"), danger: true, onOk: () => trRun("halted", [(S) => trSend(S, "close_all", {})], "close_all") } : null,
  }));
}
// 凍結時的第一段:暫停期間不送單＋停損單那句(trExStopSay),同一段(= 網頁 pfAskHalt)
function trFreezeLead(r, choice, scope) { return [t(choice), trExStopSay(r, scope)].filter(Boolean).join(LANG === "zh" ? "" : " "); }
/* 整機暫停框的選句。多帳戶(只平自己那組的機器,真錢):「暫停並關閉部位」講所有帳戶(canon confirm-modal › 暫停框(多帳戶主機);
   同網頁 allSelf:pfAcctStopAllSelf＋pfAcctStopAllSelfFreeze2,凍結時第二句只在平得了倉時出) */
function trStopAllLines(r, choice, freeze) {
  if (trMulti(r) && choice.indexOf("tr.stopChoiceSelf") === 0) return [freeze ? trFreezeLead(r, choice) : t("macct.stopLead")].concat(!freeze || r.can_flatten === true ? [t("macct.stopAllSelf2")] : []);
  return freeze ? [trFreezeLead(r, choice), t(choice + "2")] : [t(choice)];
}
// 中文句子裡夾英文名(Binance)前後要空一格;英文句子本來就有空格
// 頭尾各自看:開頭是英文字就前面墊、結尾是英文字就後面墊(「永豐期貨、Binance」只墊後面;copy 第 13 條,設計稽核 r3 R2)
function trPadLatin(name) { if (LANG !== "zh" || !name) return name; const s = String(name); return (/^[\x21-\x7e]/.test(s) ? " " : "") + s + (/[\x21-\x7e]$/.test(s) ? " " : ""); }
// 英文名兩邊都墊了空格,但句子裡緊鄰全形標點那一側不該有(「，Binance 上」不是「， Binance 上」)
function trTidyZh(s) { return LANG === "zh" ? s.replace(/([，。、：；「」（）]) | ([，。、：；「」（）])/g, "$1$2") : s; }
/* Blave 的帳本基準寫了沒(回報裡的對帳快照 last_reconcile,lib/portfolio._write_reconcile_snapshot):
   "built" = 快照帶 ledger(對帳器已經拿自己的帳本在比)→ 之後啟動不會再把帳戶上的部位算成 Blave 的;
   "none"  = 快照帶 needs_baseline(基準還沒寫)→ 第一次對帳會照 1.5 倍規則收編同方向的現有部位(_auto_baseline,一次定案);
   "unknown" = 沒有快照、兩個欄位都沒有,或原因是 unconfigured(還沒存過金額:新機存第一份金額時 runtime 會寫一份從零開始的基準,
   那時什麼都不收編;舊機則會收編——從這一格看不出是哪一種)。純函式 */
function trBookBaseline(r) {
  const last = r && r.last_reconcile;
  if (!last || typeof last !== "object") return "unknown";
  if (last.ledger && typeof last.ledger === "object") return "built";
  const nb = last.needs_baseline;
  return nb && typeof nb === "object" && nb.reason !== "unconfigured" ? "none" : "unknown";
}
/* 啟動框的句子分兩層(Wei 0928 第 3 點 A 案的逐句分類):keep = 每次都要看的常駐句,details = 看懂一次就好的、收在「細節」裡。
   回 { keep: [句], note: 一行說明 | null, details: [{ label?, items | text }] },純函式(tests/check_shell_start_box.js 切出來跑)。
   這台電腦(mockup 03 A 版):常駐只有 venue 通用的「只動 Blave 自己那一份」;電腦會停的事縮成一行(note),電腦醒著才跑 / 睡眠關機不平倉 /
   重開要再按啟動 / 交易所端停損單(真錢;模擬帳戶沒有交易所端的停損單,那句在那裡是假的)進點開的小卡,每條 ≤25 字、沒有小標。
   雲端沒有 note:照舊收合的「細節」。同一件事不在常駐與細節各講一次(設計稽核 desktop-10-08 #3)。
   雲端:常駐換成主機費與停機門檻(金額來自方案頁同一個來源;拿不到數字就整句不出——不寫死、也不生一句沒有數字的半套說法)。
   own = 回報證明機器只碰帳本裡的部位(self_ledger);那一句只給真錢(模擬帳戶沒有用戶手動開的部位),而且跟著帳本基準分三種說法(book):
   還沒建 → 「同方向的部位第一次對帳會算進來」＋細節裡 1.5 倍那一段;已建 → 只講「你自己開的不算 Blave 的」(那時沒有東西會被算進來,
   講了會讓人以為手動部位抵掉了目標、實際曝險比預期大);讀不到 → 只講兩種情況都成立的那半句 */
function trStartNotes(o) {
  const keep = [], items = [], details = [];
  if (o.own && o.real) {
    // 統一(這台電腦):同月份手動交易分不清那一句取代加密口吻的三種說法(完成頁那段說明搬過來的,設計師裁定)
    keep.push(t(o.pres ? "tr.keep.pres" : o.book === "none" ? "tr.keep.ownFirst" : o.book === "built" ? "tr.keep.ownBuilt" : "tr.keep.own"));
    if (!o.pres && o.book === "built") keep.push(t("tr.keep.ownBuilt2"));
    if (o.book === "none") details.push({ label: t("tr.det.own"), text: t("tr.det.ownRule") });
  }
  if (o.cloud) {
    // 方案制(o.mo)沒有時價與「餘額低於 N 停機」:停機的原因是方案沒付款
    if (o.mo) keep.push(t("tr.cloud.means.3m"));
    else if (o.v && o.v.h && o.v.m) keep.push(t("tr.cloud.means.3", o.v));
    items.push(t("tr.cloud.means.1"), t("tr.cloud.means.4"));
  } else {
    // awake = 設定 › 一般「自動下單時不讓電腦睡」開著:閒置不會睡,停的只剩闔蓋、沒電、手動睡眠、關機、結束 Blave;關著照舊版
    const a = o.awake ? "a" : "";
    items.push(t(o.awake && o.win ? "tr.means.1aWin" : "tr.means.1" + a), o.paper ? t("tr.means.2p" + a) : trTidyZh(t("tr.means.2" + a, { venue: o.venue })), t("tr.means.3"));
    // 台灣期貨券商(群益／統一)沒有券商端停損單型(lib/order_president place_stop_order 是 NotImplementedError):「建議掛上」那句在那裡是假的
    if (o.real) items.push(o.tw ? trTidyZh(t("tr.means.twStop", { venue: o.venue })) : t(o.stop === "hl" ? "tr.means.hlStop" : "tr.means.4"));
    if (o.real && !o.tw && o.stop === "hlMix") items.push(t("tr.means.hlStop"));   // 混了別家:交易所停損單那句照留,Hyperliquid 另講一列
    if (o.real && !o.tw && o.twMix) items.push(trTidyZh(t("tr.means.twStop", { venue: o.twMix })));   // 整機框混了台灣期貨券商:只點名那幾家沒有券商端停損單(設計稽核 r3 R2)
    if (o.pres) items.push(t("tr.means.presNight"));   // 台指期夜盤也會下單、電腦要一直開著
  }
  return { keep, note: o.cloud ? null : t("tr.stopLine"), details: details.concat([o.cloud ? { label: t("tr.det.cloud"), items } : { items }]) };
}
// 兩邊都在用真錢:只知道「都是真錢」,不知道是不是同一個帳戶 → 灰記號的提醒(規格 §3),不是封鎖
function trBothReal() {
  if (TR.env !== "cloud" || envMoney(TR.st) !== "real" || envMoney(TR_BAGS.local.st) !== "real") return null;
  const row = trEl("div", "verdict is-calm"), mark = trEl("span", "fault-mark"); mark.setAttribute("aria-hidden", "true");
  const box = trEl("span", "");
  box.append(trEl("strong", "", t("tr.cloud.bothReal.h")), " " + t("tr.cloud.bothReal.b"));
  row.append(mark, box); return row;
}
// 「單變了」重畫後這麼久內主鈕的點擊不算(稽核 0158 M1;同網頁 armAt 600ms)。雙擊的第二下(e.detail > 1)在啟動框一律不算
const TR_CHANGED_ARM_MS = 600;
/* 啟動框開著、補齊因為列不出單停用(還沒讀到帳:Wei 裁定稽核 0158 R1;讀到帳但訊號還沒算出來:同一原則):
   trCatchPlan 算得出來之後原地重畫,補齊變可選。trPaint 每一輪叫;重畫不自動預選補齊(用戶要自己選),重畫後 600ms 內的點擊不算(同單變了)。
   讀到帳、等訊號那一段(spec add-then-start-0160 補記):框開著時 2 秒讀一次(trPoll 看 trStartWaitOn)、最多 1 分鐘,到了還算不出就原地換成逾時那句 */
const TR_START_POLL_MS = 2000, TR_START_WAIT_MS = 60000;
/* 補齊列不出單的原因(重畫時比這個,換了就原地重畫):rc 重算中、err 讀帳失敗、lag 等交易所回報部位、read 還沒讀到帳、sig 等訊號 */
function trStartKind(r) { return trRecomputing(r) ? "rc" : trStartAny(r, trStartUnread) || "sig"; }
function trStartUnread(r) {
  const bad = trPosErrId(r); if (bad) return trVenueWait(r, bad) ? "read" : "err";   // 等開盤、重試登入、連接中:停用照舊,只是不講成讀不到
  if (trPosLagId(r)) return "lag";
  return !trHasAccount(r) || trPosUnread(r) ? "read" : null;
}
function trPosLagId(r) { return trVenueIds(r).find((id) => trPosPending(trLiveEntry(r, id))) || null; }
// 整台的框:在每個會起來的帳戶視圖上問,回第一個有答案的;其他框照那一份報告(= 網頁 pfCatchAny)
function trStartAny(r, fn) {
  const l = r && !r.__acct ? trWholeEach(r, (x) => (x ? fn(x) : null)) : null;
  return l && l.length ? l.find(Boolean) || null : fn(r);
}
function trStartWaitOn(nowMs) { const w = TR.startUnread; return !!w && !!w.until && !w.late && nowMs < w.until && typeof delCtx !== "undefined" && delCtx === w.ctx; }
function trStartReadRefresh() {
  const w = TR.startUnread; if (!w) return;
  if (typeof delCtx === "undefined" || delCtx !== w.ctx) { TR.startUnread = null; return; }
  const ac = w.acct || null;
  // 帳戶範圍(M2):這一輪也在那個帳戶的視圖上判;帳戶不見了交給 trAskStart 收框
  const next = trLensRun(ac, () => {
    const r = trReport() || {};
    if (!(ac ? trCatchPlan(r) : trCatchWhole(r))) {
      if (trStartKind(r) !== w.kind) return [null];   // 例如永豐回報到了、訊號還在算:換成那一態、重新計時
      // 等訊號那一態:策略報錯進來(或恢復了)就原地換,沿用同一個 1 分鐘
      if (w.kind === "sig" && trSigFaceKey(r) !== (w.fail || "")) return [w.until ? { until: w.until, late: w.late } : null];
      if (w.until && !w.late && Date.now() >= w.until) return [{ until: w.until, late: true }];
      return null;
    }
    return [null];
  }, () => [null]);
  if (!next) return;
  TR.startUnread = null; trAskStart(w.opener, true, false, w.pre, true, next[0], w.err, ac);
}
/* 啟動框「補齊部位」等訊號那一格:組合裡有金額的策略,最近一次執行是失敗(spec retention-p1-2026-12-04 §1)。
   失敗 = 最新那筆 strategy_failed 晚於 report.states[名].updated_at(live tick 成功才寫,事件列判已恢復同一欄);讀不到 updated_at 就只算開框之後的。
   transient(資料源沒回應,會自己好)不算。事件來源:本機 r.events、雲端 TR.ov.ui(/cloud/events,併過的帶 count)。讀不到事件 = 不判。
   回 null | { kind: "fail"|"noData", name, n: 其餘幾支, d: 那筆 payload, count: 那支今天(台北日)失敗幾次 }。權限那支單獨講(出口不同) */
function trStartFail(r) {
  const amts = (r.__acct ? trStored() : trWholeAmounts(r)) || {}, funded = Object.keys(amts).filter((n) => Number(amts[n]) > 0);
  const evs = (Array.isArray(r.events) ? r.events : []).concat(Array.isArray(TR.ov && TR.ov.ui) ? TR.ov.ui : []);
  if (!funded.length) return null;
  const day = (ms) => new Date(ms + 8 * 3600000).toISOString().slice(0, 10), by = {};
  evs.forEach((ev) => {
    if (!ev || ev.type !== "strategy_failed") return;
    const d = trEvPayload(ev), ms = trMs(ev.ts);
    if (typeof d.strategy !== "string" || funded.indexOf(d.strategy) < 0 || ms == null) return;
    const x = by[d.strategy] || (by[d.strategy] = { ms: -1, d: null, days: {} }), c = typeof ev.count === "number" && ev.count >= 1 ? Math.floor(ev.count) : 1;
    x.days[day(ms)] = (x.days[day(ms)] || 0) + c;
    if (ms > x.ms) { x.ms = ms; x.d = d; }
  });
  const open0 = TR.startOpenAt || 0, fails = [];
  Object.keys(by).forEach((name) => {
    const x = by[name], st = (r.states || {})[name], up = st && typeof st.updated_at === "number" ? st.updated_at * 1000 : null;
    if (x.d.transient === true || (up != null ? up >= x.ms : x.ms < open0)) return;
    fails.push({ name, ms: x.ms, d: x.d, count: x.days[day(x.ms)] || 1, noData: trStrategyFailedNoteKey(x.d) === "tr.ov.evStrategyFailedNoData" });
  });
  // 開框先算(signal_preview)失敗的:機器只給代碼,沒有錯誤輸出;why = 沒有這份資料的權限
  funded.forEach((name) => {
    if (fails.some((f) => f.name === name) || trSigKind(r, name) !== "fail") return;
    const it = trSigItem(r, name), noData = it.err === "DATA" && !!it.why;
    fails.push({ name, ms: (it.at || 0) * 1000, d: { strategy: name, error: noData ? "DataAccessError" : "" }, count: 1, noData });
  });
  if (!fails.length) return null;
  fails.sort((a, b) => b.ms - a.ms || (a.name < b.name ? -1 : 1));
  const nd = fails.find((f) => f.noData);
  if (nd) return { kind: "noData", name: nd.name, n: 0, d: nd.d, count: nd.count };
  return { kind: "fail", name: fails[0].name, n: fails.length - 1, d: fails[0].d, count: fails[0].count };
}
/* 開框先算訊號(指令 signal_preview {names};機器 command_listener._cmd_signal_preview):只算不存、不排程、不下單。
   只在用戶動作時送(勾好策略、打開金額頁、開啟動框、〔重新整理〕),重畫與輪詢不送;送不成就照舊等,不出聲。S.sigAsk[名] = { at, was: 送出那刻的 item.at, off: 不用等了 }。
   一支策略的訊號現在是哪一種(= 網頁 pfSigKind):live 排程算過的;ok 剛先算好、10 分鐘內、最新那根;run 在算(問了 60 秒內、排隊、執行中);
   fail 算不出來;late 還沒存過的策略、這台主機不會先算(按下啟動才算);null 存過了、等排程。
   還沒存過的策略 states 裡可能留著很久以前那份:主機會先算時不拿它當訊號 */
const TR_SIG_OK_S = 600, TR_SIG_RUN_MS = 60000, TR_SIG_MAX = 20, TR_SIG_NAME_RE = /^[A-Za-z0-9_-]{1,128}$/;
function trSigItem(r, n) {
  const m = r && r.can_preview_signal === true && r.signal_preview && r.signal_preview.items;
  return m && typeof m === "object" && Object.prototype.hasOwnProperty.call(m, n) && m[n] && typeof m[n] === "object" ? m[n] : null;
}
function trSigSaved(r, n) { const raw = TR.st && TR.st.whole ? TR.st.whole.report : r; return trAllocNames((raw || {}).config || {}).indexOf(n) >= 0; }   // 存金額那個框的視圖把草稿放進 config:照整機那份看
function trSigLive(r, n) { const s = r && r.states && Object.prototype.hasOwnProperty.call(r.states, n) ? r.states[n] : null; return s && (s.symbol || s.weights) ? s : null; }
function trSigKind(r, n) {
  const host = !!r && r.can_preview_signal === true, saved = trSigSaved(r, n);
  if (trSigLive(r, n) && (saved || !host)) return "live";
  const rest = saved ? null : "late";
  if (!host) return rest;
  const it = trSigItem(r, n), ask = (TR.sigAsk || {})[n];
  if (it && (it.status === "queued" || it.status === "running")) return "run";
  if (ask && !ask.off && Date.now() - ask.at < TR_SIG_RUN_MS && (it ? it.at : null) === ask.was) return "run";
  if (!it) return rest;
  if (it.status === "ok") {
    const pv = r.backtest_previews && typeof r.backtest_previews === "object" ? r.backtest_previews[n] : null;
    const now = Number(r.reported_at) || Number(((TR.st || {}).cloud || {}).reported_at) || Date.now() / 1000;   // 主機自己的鐘
    return pv && pv.latest === true && now - it.at <= TR_SIG_OK_S && !trNoSignalYet(n) && trPvOf(r, n) ? "ok" : rest;
  }
  return it.status === "failed" && (it.err === "DATA" || it.err === "TIMEOUT" || it.err === "EXIT") ? "fail" : rest;
}
// force = 用戶按〔重新整理〕:一分鐘內問過的也再問;在算的不重問
function trSigAsk(S, names, force) {
  const r = S.st && S.st.report, now = Date.now(); if (!r || r.can_preview_signal !== true) return;
  const q = S.sigAsk || (S.sigAsk = {});
  const list = trWith(S, () => (names || []).filter((n, i, a) => typeof n === "string" && TR_SIG_NAME_RE.test(n) && a.indexOf(n) === i
    && ["live", "ok", "run"].indexOf(trSigKind(r, n)) < 0 && (force || !q[n] || now - q[n].at >= TR_SIG_RUN_MS))).slice(0, TR_SIG_MAX);
  if (!list.length) return;
  list.forEach((n) => { const it = trSigItem(r, n); q[n] = { at: now, was: it ? it.at : null, off: false }; });
  const mine = list.map((n) => q[n]);
  Promise.resolve().then(() => S.api.tradeSend("signal_preview", { names: list })).then((x) => {
    const sk = x && x.ok && x.result && x.result.skipped, bad = !x || !x.ok;
    list.forEach((n, i) => { if (bad || (sk && typeof sk === "object" && Object.prototype.hasOwnProperty.call(sk, n))) mine[i].off = true; });
  }, () => { mine.forEach((k) => { k.off = true; }); });
}
/* 補齊單用的訊號:排程算過的照用,剛先算好的補進去(used = 這樣補的那幾支)。hold = 這份單還列不出來:在算,或還沒存過、訊號拿不到。
   liveOnly:不收先算的(送補齊前最後那次核對;resume 會清掉訊號閘,只能憑排程真的算出來的那份放行) */
function trSigMix(r, stored, liveOnly) {
  const states = Object.assign({}, (r || {}).states || {}), used = []; let hold = false;
  Object.keys(stored || {}).forEach((n) => {
    if (!(Number(stored[n]) > 0)) return;
    const k = trSigKind(r, n);
    if (k === "live") return;
    if (k === "ok" && !liveOnly) { states[n] = trPvOf(r, n); used.push(n); return; }
    if (k !== null) hold = true;
  });
  return { states, used, hold };
}
// 還沒存過、這台主機不會先算的那種(「按下啟動後才算」):有一支還在算就先轉圈
function trSigAfter(r) {
  const amts = (r.__acct ? trStored() : trWholeAmounts(r)) || {}, ks = Object.keys(amts).filter((n) => Number(amts[n]) > 0).map((n) => trSigKind(r, n));
  return ks.indexOf("late") >= 0 && ks.indexOf("run") < 0;
}
const trSigFaceKey = (r) => trStartFailKey(trStartFail(r)) + (trSigAfter(r) ? "|after" : "");
/* 補齊單裡有先算的訊號時,送 resume 前等那幾支真的跑出來(states 有它、而且不是按下前那一份;帳戶範圍還要金額已經落地),再只憑真的訊號重算一次單。
   o = { acct, used, had: 按下前各支的 updated_at, plan: 畫面上那份單, live: () => 只憑真的訊號算的單, open, owner, seq }
   回 "same" | "changed" | "late"(等了 1 分鐘) | "closed"(框關了) | "gone"(換了人、又按了暫停) */
async function trSigSettle(S, o) {
  const id = o.acct ? o.acct.id : null, until = Date.now() + TR_START_WAIT_MS;
  if (S.env === "cloud") ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_START_WAIT_MS, TR_START_WAIT_MS);
  for (;;) {
    if (!trSameOwner(S, o.owner) || trStopSeq(S, id) !== o.seq) return "gone";
    if (!o.open()) return "closed";
    const r = (S.st && S.st.report) || {}, col = id ? trAllocCol(r.config || {}, id, trAcctLegacy(r)) : null;
    if (o.used.every((n) => { const s = trSigLive(r, n); return s && (!(n in o.had) || s.updated_at !== o.had[n]) && (!col || o.zero || col[n] > 0); })) {
      const p = trWith(S, o.live);
      if (p) return trCatchSame(p, o.plan) ? "same" : "changed";
    }
    if (Date.now() >= until) return "late";
    await new Promise((x) => setTimeout(x, TR_START_POLL_MS));
    try { S.st = await S.api.tradeStatus(); } catch (_) { }
  }
}
// 按下前各支的 updated_at(沒有狀態檔的不放)
function trSigHad(r, used) { const had = {}; used.forEach((n) => { const s = trSigLive(r, n); if (s) had[n] = s.updated_at; }); return had; }
// 重畫要不要換(trStartReadRefresh 比這個):哪一種、點名哪支、另外幾支
const trStartFailKey = (f) => (f ? f.kind + ":" + f.name + ":" + f.n : "");
/* 報錯那一態的原因行:灰記號＋一句＋一顆鈕,不轉圈、不等 1 分鐘。鈕先收框(算取消,onCancel 照常)再做事:
   程式出錯 → 提示詞填進輸入框不送出(焦點照 canon「主動作成功、結果在別處」);沒有資料權限 → 資料閘門那顆(同事件列 trEvDataGate)。閘門給不出鈕就只有句子 */
function trStartFailWhy(f) {
  const sp = trEl("span", "cf-wait cf-fail"), mk = trEl("span", "fault-mark"), box = trEl("span", "");
  mk.setAttribute("aria-hidden", "true");
  const nm0 = trDisplay(f.name), nm = Array.from(nm0).length > 20 ? Array.from(nm0).slice(0, 20).join("") + "…" : nm0;
  // 兩支以上:同 tr.ov.evStratMany,zh {n} = 總支數、en {more} = 其餘幾支(f.n 是其餘幾支)
  box.append(t(f.kind === "noData" ? "tr.opt.catchNoData" : f.n ? "tr.opt.catchFailedMany" : "tr.opt.catchFailed", f.n ? { name: nm, n: f.n + 1, more: f.n } : { name: nm }));
  let b = null;
  if (f.kind === "noData") {
    const g = typeof dataGateAction === "function" ? dataGateAction("event", { btn: () => b }) : null;
    if (g) { b = trEl("button", "btn-quiet", g.label); if (g.idle) b.dataset.signin = g.idle;
      b.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); delClose(false); g.on(); }); }
  } else {
    b = trEl("button", "btn-quiet", t("tr.err.ask"));
    b.addEventListener("click", async (e) => {
      e.preventDefault(); e.stopPropagation(); trackFeature("start_fail_ask"); delClose(false);
      trAskFill(await trEvFailPrompt(f.d, f.count, trDisplay(f.name)));
    });
  }
  if (b) { b.type = "button"; box.append(LANG === "zh" ? "" : " ", b); }
  sp.append(mk, box);
  return sp;
}
// wait = 等訊號那一輪的 { until, late }(重畫時沿用同一個 1 分鐘;不給 = 這一刻還在等就從頭算)
// acct = { id, name }:帳戶範圍的啟動框(設計稽核 M2;canon confirm-modal › 多帳戶主機),整段跑在那個帳戶的視圖上(trLensRun),送 resume／resume_wait {accounts}
function trAskStart(opener, presOk, changed, pre0, refresh, wait, err, acct) {
  if (acct && !(trReport() && trReport().__acct === acct.id)) {
    return trLensRun(acct, () => trAskStart(opener, presOk, changed, pre0, refresh, wait, err, acct), () => {
      // 帳戶已經不在這台電腦上:框收掉,清單那一列講(不退成整機框)
      if (typeof delCtx !== "undefined" && delCtx && delCtx.startBox) { delCtx.acted = true; delClose(false); }
      TR.startUnread = null;
      // 只是回報沒帶清單:不說它不在了,草稿還在,講在儲存列
      if (acct.save && !trAcctGone(trReport(), acct.id)) { TR.save = "failed"; TR.saveErr = t("macct.changedSave"); TR.sig.cfg = null; srSay(TR.saveErr); trPaint(); return; }
      trAcctSaySet(TR, null, t(TR.env === "cloud" ? "macct.rej.goneC" : "macct.rej.gone")); if (TR.sig) TR.sig.set = null; trPaint();   // 雲端視角不講這台電腦(程式稽核 r2 N5)
    });
  }
  // 第一次用真錢啟動統一策略(這台電腦):先多一道口數＋權益數的確認(renderer/president.js presFirstGate)
  if (!presOk && typeof presFirstGate === "function") return presFirstGate(() => trAskStart(opener, true, false, null, false, null, err, acct), opener);
  const r = trReport() || {}, canWait = r.can_wait_start === true, cloud = TR.env === "cloud";
  const title0 = acct ? t("macct.startTitle", { name: acct.name }) : t("tr.start");
  if (!changed && !refresh) TR.startOpenAt = Date.now();   // 讀不到 updated_at 時,只算這之後的 strategy_failed(trStartFail)
  // 第二道:沒有策略設金額時啟動下單不送(鈕本來就停用)。按下時重算走到這裡(changed):舊的單不能留著,框換成原因句、主鈕停用,
  // 不無聲收框(稽核 0158 B4;canon confirm-modal ❌「沒講為什麼」)
  const zv0 = trZView(envHeadState(TR.st, Date.now()), r);
  if (zv0.off) {
    // 帳戶範圍:列上的〔啟動下單〕沒有頁首那層停用,第一次開框也要講原因(不無聲)
    if (changed || acct) { const why = t(zv0.reason || "tr.startOffNoAmt");
      if (delCtx && delCtx.startBox) delCtx.acted = true;
      confirmBox(trCloudBox({ title: title0, lines: (err ? [err] : []).concat(why), ok: t("tr.start"), okDisabled: true, okWhy: why, opener, stay: true, tail: changed ? t("tr.opt.catchChanged") : null, dblGuard: true, onOk: () => {},
        onCancel: () => { if (typeof spStartClosed === "function") spStartClosed(); } }));
      delCtx.startBox = true; }
    return;
  }
  // 解除連接後又連回來:先存金額再啟動(spec trade-header-simplify §3.1)。清過帳本、還沒啟動過也走那個框:對帳快照的帳本是解除前那份,補齊的單列不準
  // 帳戶範圍不走這條(它送整份舊形狀的 amounts):視圖的路由一律這家、整機的清帳本只在單帳戶(trBookReset)
  if (!acct && ((trReroute(r) && !trRerouted(TR)) || trBookReset(r))) { trAskSaveStart(opener); return; }
  /* 順序照雲端:先送所選指令(resume_wait 的 gate 要先落地),對帳器沒在跑再叫它起來。
     **雲端不順帶送 restart_reconciler**:那份報告可能是一分鐘前的,照它判等於瞎猜;而主機重開後對帳器停著的情況,
     機器端的 resume / resume_wait 自己會把它起來(command_listener._start_after_restart_stop)。
     其他原因死掉的雲端對帳器,電腦版沒有重啟鈕:「對帳器停了」那一態照實講,重啟在網頁工作頁做 */
  /* 框裡等 ack 才關(spec trade-header-simplify §3.4,設計實作審查 #4):被拒、逾時寫在框底、框留著(trSaveStart)。表底失敗:按下之前的那些不再講成現在式(trErrLoud)
     how = "start:<按下的那條>:<開框時預選的那條>":主行程記 trade_started 的 mode / pre(雲端的啟動不經主行程,不記) */
  // acct.save(spec multi-account-manage §4.2):先存這個帳戶的金額,選補齊的再送啟動
  const go = (cmd, how, settle) => { TR.startAt = Date.now(); if (acct && acct.save) return trSaveAcctStart(TR, { acct, cmd, how, settle: settle || null, redraw: (x) => { if (delCtx) delCtx.acted = true; trAskStart(opener, true, false, pre, true, null, x.err, acct); } });
    return trSaveStart(TR, { sending: null, cmd, how, acct: acct ? acct.id : null, redraw: (x) => { if (delCtx) delCtx.acted = true; trAskStart(opener, true, false, pre, true, null, x.err, acct); } }); };
  // 還沒有訊號的先請主機算(signal_preview):開框時送一次,重畫不送
  const want = () => { const m = (acct ? trStored() : trWholeAmounts(r)) || {}; return Object.keys(m).filter((n) => Number(m[n]) > 0); };
  if (!changed && !refresh) trSigAsk(TR, want());
  // real = 連的是真的交易所;沒連交易所(主機重開後停著、只有啟動鈕清得掉)兩個都不是:不掛記號、句子用不講「真實委託」的那一組
  const paper = trIsPaper(), real = envMoney(TR.st) === "real";
  /* 一個帳戶都不會恢復:照樣能按(先解掉整台的暫停,列上的〔續期〕〔換錢包〕才出來),框裡只留那一塊。送等新訊號;
     按下時有帳戶已經修好就換回一般的框,不拿「不會恢復」當它的確認 */
  if (!acct && trWholeNone(r)) {
    if ((changed || refresh) && delCtx && delCtx.startBox) delCtx.acted = true;
    TR.startUnread = null;
    confirmBox(trCloudBox({ title: title0, mark: paper ? t("tr.mode.paper") : real ? t("tr.mode.real") : null, markKind: real ? "real" : "paper", opener, lines: [], extra: trAlsoNode(r), ven: "",
      stay: true, tail: changed ? t("tr.opt.catchChanged") : null, armMs: changed || refresh ? TR_CHANGED_ARM_MS : 0, dblGuard: true, ok: t("tr.start"),
      onCancel: () => { if (typeof spStartClosed === "function") spStartClosed(); },
      onOk: () => { if (!trWholeNone(trReport() || {})) { trAskStart(opener, true, true); return; }
        TR.startAt = Date.now();
        trSaveStart(TR, { sending: null, cmd: canWait ? "resume_wait" : "resume", how: canWait ? "start:wait:wait" : "start:single:catch", acct: null, redraw: (x) => { if (delCtx) delCtx.acted = true; trAskStart(opener, true, false, null, true, null, x.err, null); } }); } }));
    delCtx.startBox = true;
    if (err) { const p = trEl("p", "cf-block cf-err", err); p.setAttribute("role", "alert"); $("del-body").appendChild(p); }
    return;
  }
  // 整機框(多帳戶,分類表 C):「{venue}上的部位」列每個會起來的帳戶的交易所;券商端沒有停損單那句只在每一家都是台灣期貨券商時講
  const wv = !acct && trMulti(r) && !r.__acct ? trWholeVenues(r, true) : [], whole = wv.length > 0;
  const recomputing = trRecomputing(r), rkS = trRestartKind(r);
  const notes = trStartNotes({ awake: typeof AWAKE === "undefined" || AWAKE !== false, cloud, paper, real, own: r.self_ledger === true, book: trBookBaseline(r), v: cloud ? planVars() : null, mo: cloud && planMo(), venue: paper ? "" : whole ? trPadLatin(trWholeVenueText(r, true, null, true)) : trPadLatin(trVenueLabel(trVenueId(), true)), tw: whole ? wv.every(trTwBroker) : trTwBroker(trVenueId()),
    twMix: whole && !wv.every(trTwBroker) && wv.some(trTwBroker) ? trPadLatin(trWholeVenueText(r, true, trTwBroker, true)) : "", stop: trStopKind(whole ? wv : trStopVens(r, acct)), pres: !cloud && trVenueId() === "president", win: window.blave.platform === "win32" });
  if (!cloud) notes.details[notes.details.length - 1].items.push(trAwakeCloudGo());   // 要 24 小時跑:去雲端那一袋(K4)
  // 兩個選項的機制說明收進〔細節〕,選項底下只講「現在會怎樣」(Wei 12-15 簡化稽核 #3);兩條提醒也收進去(#2)
  /* 整機框(多帳戶)有的帳戶一律市價(台灣期貨券商;限價追價時的 Hyperliquid)、其他帳戶不是:兩種下法分開講(設計稽核 r3 §3,macct.catchDescMix);每家結果相同照原句 */
  const atMkt = (v) => trExecAt(r, v) === "market", other = wv.find((v) => !atMkt(v)), mix = !!other && wv.some(atMkt);
  const catchDesc = mix ? trTidyZh(t("macct.catchDescMix", { tw: trPadLatin(trWholeVenueText(r, true, atMkt, true)), how: trCatchHow(r, other) }))
    : t("tr.opt.catchDesc", { how: trCatchHow(r, whole ? other || wv[0] : trVenueId()) });
  if (canWait) notes.details[notes.details.length - 1].items.unshift(catchDesc,
    t(r.can_wait_reduce === true ? "tr.opt.waitDesc" : "tr.opt.waitDescOld"));
  trStartKeepToDetails(notes);
  // 補齊會送出的單(post-connect-flow 第 8 列):口數或金額取自部位表的差額,最多三檔,其餘「等 N 檔」
  // 路由還空著(只成功一半之後、回報還沒帶回路由):trCatchPlan 把沒路由的成員當 0 算、列出平倉單——不列(頁首簡化複稽)
  const plan0 = trUnrouted(r).length ? null : acct ? trCatchPlan(r) : trCatchWhole(r), will = plan0 ? plan0.text : null;
  /* 預選補齊(spec 0158-catchup-intro §1.3):補齊可選、讀過帳而且部位資料不超過 10 分鐘、算得出至少一筆單、訊號不是 Blave 關著時的舊訊號。
     少一條就預選等新訊號;台灣期貨商等開盤、重試登入時也是(還沒讀過帳,補齊只是能選)。保護靠單攤在選項裡、主鈕寫明補齊、焦點停在取消(confirmBox 預設) */
  // 整機多帳戶:資料夠新要每個會起來的帳戶都夠新
  const fr = acct ? null : trWholeEach(r, (x) => !!x && trBookFresh(x));
  const okRead = (x) => !!x && trHasAccount(x) && !trPosUnknown(x), rd = acct ? null : trWholeEach(r, okRead);
  const kind = trStartKind(r), read = rd && rd.length ? rd.every(Boolean) : okRead(r), known = read && (fr ? fr.length > 0 && fr.every(Boolean) : trBookFresh(r));
  // changed(按下時單變了,§1.5):預選不動錢的「等新訊號」,補齊照樣可選、選了要重新按一次(canon confirm-modal ❌「兩個都不選＋主鈕停用」;
  // 雙擊的第二下由 armMs／dblGuard 擋,稽核 0158 M1,同網頁)。pre 記的是第一次開框時的預選(埋點 trade_started.pre),重畫不改
  const waitOpen = !!trStartAny(r, (x) => trVenueIds(x).some((id) => trWaitOpenId(x, id)));
  const preCatch = !changed && !refresh && !recomputing && known && !waitOpen && !!plan0 && plan0.n > 0 && rkS !== "app";
  // 列不出要下哪些單(trCatchPlan 回 null):還沒讀到帳(第一次讀帳在等、沒連帳戶,R1),或讀到帳但訊號還沒算出來。
  // 補齊停用、講原因,算得出來後 trStartReadRefresh 重畫——補齊永遠只送畫面上列過的單
  const catchOff = recomputing || !plan0;
  /* 讀到帳、訊號還沒算出來:轉圈＋「正在算訊號…」,1 分鐘還沒出來換「等了 1 分鐘還沒算出訊號。」＋〔重新整理〕(再等一輪,焦點回取消)。
     送單後等交易所回報部位(SnapshotLag,spec 0162 a-start-catch §2)同一套:轉圈＋「等永豐回報中…」、逾時句講哪一家沒回報。
     讀帳失敗(§3)不轉圈、不 2 秒一讀(不一定會自己好),下一份報告讀成功由 trStartReadRefresh 重畫。
     原因句本身就是停用的原因;轉圈 aria-hidden,字進 aria-describedby */
  const vName = (id) => trPadLatin(trVenueLabel(id, true)), lagId = kind === "lag" ? trStartAny(r, trPosLagId) : null;
  const sigWait = kind === "sig" && !plan0, posWait = kind === "lag";
  const sigFail = sigWait ? trStartFail(r) : null, sigAfter = sigWait && !sigFail && trSigAfter(r);
  const wt = (sigWait && !sigAfter) || posWait ? wait || { until: Date.now() + TR_START_WAIT_MS, late: false } : null;
  const waitWhy = (busy, late) => {
    const sp = trEl("span", "cf-wait");
    if (wt.late) {
      const rb = trEl("button", "btn-quiet", t("tr.opt.catchRetry")); rb.type = "button";
      rb.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); trSigAsk(TR, want(), true); trAskStart(opener, true, false, pre, true, null, null, acct); });
      sp.append(late + (LANG === "zh" ? "" : " "), rb);
    } else { const sn = trEl("span", "spin16"); sn.setAttribute("aria-hidden", "true"); sp.append(sn, busy); }
    return sp;
  };
  // 等訊號時有策略在報錯:不轉圈、不等 1 分鐘,直接講是哪支(trStartFail);trAskStart 每跑一次都記 start_sig_fail(開框、狀態變了重畫、〔再試一次〕、按下時重算),外殼每日去重,所以每天一列
  if (sigFail) trackFeature("start_sig_fail");
  const catchWhy = recomputing ? t("tr.cloud.recomputing")
    : trUnrouted(r).length ? t("tr.opt.catchAfterSave")
    : kind === "err" ? trTidyZh(t("tr.opt.catchReadErr", { venue: vName(trStartAny(r, trPosErrId)) }))
    : posWait ? waitWhy(t("sp.posPending"), trTidyZh(t("tr.opt.catchPosLate", { venue: vName(lagId) })))
    : !read || kind === "read" ? t("tr.opt.catchNeedRead") : sigFail ? trStartFailWhy(sigFail) : sigAfter ? t("tr.opt.catchAfter") : sigWait ? waitWhy(t("tr.opt.catchComputing"), t("tr.opt.catchLate")) : null;
  // 開框時補齊因為部位未知停用(spec 0162 §6;feature_used 沒有 prop,拆兩個名字)。重畫不算
  if (!changed && !refresh && (kind === "lag" || kind === "err")) trackFeature(kind === "lag" ? "start_pos_lag" : "start_pos_err");
  const pre = pre0 || (preCatch ? "catch" : "wait");
  const sw = acct ? null : trWholeEach(r, (x) => (x ? trWaitStranded(x) : 0)), stranded = sw ? sw.reduce((a, b) => a + (b || 0), 0) : trWaitStranded(r);
  // 照什麼、多少錢下單(設計 A6):跟自動下單 › 部位表底合計同一個格式(trPlanTotal),讀已存配置
  const plan = trPlanLine(acct ? trStored() : trWholeAmounts(r)), dc = trDeferredCloseLine(r), dcl = trBookChangeLines(r).concat(dc ? [dc] : []);
  // 原地重畫(單變了、讀到帳、等訊號逾時、重新整理)不算取消:不讓 cfSupersede 叫舊框的 onCancel
  const redraw = () => { if ((changed || refresh) && delCtx && delCtx.startBox) delCtx.acted = true; };
  const onCancel = () => { if (typeof spStartClosed === "function") spStartClosed(); if (acct && acct.onCancel) acct.onCancel(); };
  /* 按下補齊那一刻用最新的回報再算一次(§1.5):變成重算中,或單跟框裡寫的不一樣,就不送、框留著換成新的單並講一句;
     比的是每筆的方向＋標的＋數量(trCatchSame),不比整句:台股股名晚到時同一份單的字會不同,比字會誤擋(同網頁)。修掉舊版「框開著時進入重算,按了框關掉、什麼都沒送」 */
  // 帳戶範圍:重算也在那個帳戶的視圖上(帳戶不見了算變了,交給 trAskStart 收框);送出在視圖外面
  const catchUp = (mode) => {
    let p2 = null;
    const moved = trLensRun(acct, () => { const r2 = trReport() || {}; p2 = acct ? trCatchPlan(r2) : trCatchWhole(r2); return trRecomputing(r2) || !p2 || !trCatchSame(p2, plan0); }, () => true);
    if (moved) { trackFeature("start_catch_chg"); trAskStart(opener, true, true, pre, undefined, undefined, undefined, acct); return; }
    const how = "start:" + mode + ":" + (mode === "single" ? "catch" : pre), used = p2.used || [];   // 舊機只有一顆鈕:它的預設就是補齊
    if (!used.length) { go("resume", how); return; }
    // 單裡有先算的訊號:等真的訊號出來、單沒變才送(存金額那個框關掉也照走完,同它存檔途中)。存金額那個框由 trSaveAcctStart 存完再等
    const bare = acct ? { id: acct.id, name: acct.name } : null;
    const live = () => trLensRun(bare, () => (bare ? trCatchPlan(trReport() || {}, true) : trCatchWhole(trReport() || {}, true)), () => null);
    // 沒送出的兩種(單變了、等不到):框照最新的回報重畫,什麼都沒啟動
    const again = (end) => {
      if (end === "changed") { trackFeature("start_catch_chg"); trAskStart(opener, true, true, pre, undefined, undefined, undefined, acct); return; }
      if (delCtx) delCtx.acted = true;
      trAskStart(opener, true, false, pre, true, null, t("tr.opt.catchLate"), acct);
    };
    const o = { acct: bare, used, had: trSigHad(trReport() || {}, used), plan: p2, live, seq: trStopSeq(TR, bare ? bare.id : null), owner: acct && acct.owner !== undefined ? acct.owner : trOwnerEp(TR) };
    if (acct && acct.save) { go("resume", how, Object.assign(o, { again, draft: () => trLensRun({ id: acct.id, name: acct.name, save: acct.save }, () => trCatchPlan(trReport() || {}, true), () => null), redraw: (e) => { if (delCtx) delCtx.acted = true; trAskStart(opener, true, false, pre, true, null, e, bare); } })); return; }
    trSettleStart(TR, o, (end) => {
      if (end === "same") go("resume", how); else again(end);
    });
  };
  redraw();
  // 整機補齊會連「等新訊號」中的帳戶一起補(機器清掉它們的訊號閘);回報沒說是哪幾個帳戶在等,主機支援就講
  const clears = !acct && canWait && trMulti(r) && r.can_wait_account === true ? [t("macct.catchClears")] : [];
  const also = acct ? null : trAlsoNode(r);   // 整機框「也會恢復」「不會恢復」:選項下面那兩塊(帳戶範圍不出)
  // 每支策略都空手、沒有要補的單也照出兩個選項,補齊那項寫「現在沒有要補的單」(Wei 12-16 裁示,頁首 spec 第 14 條)
  confirmBox(trCloudBox(Object.assign({
    title: title0, ownSay: acct && acct.save ? "po" : null, mark: paper ? t("tr.mode.paper") : real ? t("tr.mode.real") : null, markKind: real ? "real" : "paper", opener, onCancel, extra: also, ven: whole ? trWholeVenueText(r, false, null, true) : null,
    lead: trBothReal(), stay: true, tail: changed ? t("tr.opt.catchChanged") : null, armMs: changed || refresh || err ? TR_CHANGED_ARM_MS : 0, dblGuard: true,
    keep: notes.keep, details: notes.details, note: notes.note,   // 本機:一行＋點開的小卡;雲端:細節一律收合(展開時整框在 1366 寬就出捲軸,設計稽核 desktop-10-08 #3)
  }, canWait ? {
    // 重開過(主機 / Blave):到現在都沒有下單,部位可能跟訊號對不上——最上面的狀態句,在選「補齊 / 等新訊號」之前講
    lines: plan.concat(rkS === "machine" ? [t("tr.cloud.restartStartLine")] : rkS === "app" ? [t("tr.restartStartLineLocal")] : []).concat(dcl).concat(clears),
    choicesLabel: t("tr.opt.legend"),
    // 補齊固定排第一(順序不隨狀態換);主鈕跟著預選換字、不停用
    choices: [
      // Blave 重開(本機):關著的時候策略沒跑,現在補齊用的可能是舊訊號——掛在它影響的那個選項裡。主機重開(B)由重算那一句與閘門講
      { id: "catch", title: t("tr.opt.catch"), checked: preCatch,
        // 讀過帳就照列單(資料舊也列,同網頁):手動選補齊時送出的就是畫面上這幾筆(稽核 0158 M2);資料新不新只管預選
        // 選項底下一句「現在會怎樣」:要下的單照列(最多三筆,其餘「和另外 N 檔」;真錢底線),沒有要補的單講沒有
        // 整機多帳戶:每筆帶帳戶名一列一筆(trCatchRowsNode),說明那句不再重複
        desc: plan0 && plan0.n > 0 ? (plan0.who ? null : t("tr.opt.catchNow", { orders: plan0.bare })) : t("tr.opt.catchNoneNow"),
        list: plan0 && plan0.n > 0 && plan0.who ? trCatchRowsNode(plan0) : null, warn: rkS === "app" ? t("tr.opt.catchStale") : null,
        disabled: catchOff, why: catchWhy, ok: t("tr.startCatchUp"), onOk: () => catchUp("catch") },
      // 機器的 lib 等新訊號時放行減倉(報告 can_wait_reduce)才講「只減不加」;沒有這個旗標的機器照舊句(spec retention-p1 §2.2)
      { id: "wait", title: t("tr.opt.wait"), checked: !preCatch, desc: t("tr.opt.waitNow"), warn: stranded ? t("tr.opt.waitStranded", { n: stranded }) : null,
        ok: t("tr.startWait"), onOk: () => { go("resume_wait", "start:wait:" + pre); } },
    ],
    ok: t("tr.start"),
  } : {
    // 機器端只有一種啟動方式(舊 lib,沒有 can_wait_start):沒有東西可選,照舊一顆主鈕;按下時一樣重算
    lines: plan.concat(rkS === "machine" ? [t("tr.cloud.restartStartLine")] : rkS === "app" ? [t("tr.restartStartLineLocal")] : []).concat(dcl)
      .concat(catchOff ? [catchWhy] : []).concat([t("tr.startWarn1")]).concat(will ? [will] : []),
    ok: t("tr.startCatchUp"), okDisabled: catchOff, okWhy: catchOff ? catchWhy : null, onOk: () => catchUp("single"),
  })));
  delCtx.startBox = true;
  if (err) { const p = trEl("p", "cf-block cf-err", err); p.setAttribute("role", "alert"); $("del-body").appendChild(p); }   // 框裡送出的指令失敗:寫在框底,框留著
  TR.startUnread = !plan0 ? { ctx: delCtx, opener, pre, kind, until: wt ? wt.until : 0, late: !!(wt && wt.late), fail: kind === "sig" ? trSigFaceKey(r) : "", acct: acct || null, err: err || null } : null;
  // 等訊號:這一輪起 2 秒讀一次;雲端另開爆發窗,主行程才會真的去重抓(它自己有 5 秒地板)
  if (wt && !wt.late) { if (cloud) ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_START_WAIT_MS, TR_START_WAIT_MS); trPollSoon(TR_START_POLL_MS); }
}

/* ── 先存金額再啟動(spec trade-header-simplify §3.1、§3.4;Wei 12-15 簡化稽核 #5–#7、裁示 10)──────────────
   解除連接後又連回來、金額還在(trReroute),或清過帳本還沒重新啟動(trBookReset)。這兩態都列不出準的補齊單(路由空著時沒路由的成員算 0;
   帳本清過時對帳快照還是解除前那份),而且帳本清過就不准補齊——只有一條路:等新訊號,不出選項。
   框裡:「沿用解除連接前的金額，合計 X，下到 {交易所}。」＋行尾〔到策略組合改〕(關框、跳策略組合、焦點在第一個金額格;框裡不再有金額格),
   下一行列策略(最多三支＋和另外 N 支),再一句「現在不會下單，等新訊號才進場。」。
   主鈕先送 amounts(原樣,runtime 存檔時繼承唯一連著的那家,路由就補上),ack 成功再送 resume_wait。路由已經好了(只成功一半、或清過帳本那條路)只送啟動。
   st = { err: 框底那句 | null, changed: 按下時組合變了 } */
/* 沿用金額那一句的合計:照每支的幣別分開加(口數列寫「N 口」),幣別混用時並列「1,000 USDT、5 口」。
   合計與清單只算這家下得了的列(trReuseGoes);送出的 amounts 照原樣整份。
   回 { ok, text, rows: [{ n, v, unit }] };算進去的列有一支看不出幣別 = ok false(不准啟動,不拿猜的幣別湊合計) */
function trReuseTotals(stored) {
  const rows = [], sums = new Map(), r = trReport() || {}; let ok = true;
  Object.keys(stored || {}).forEach((n) => {
    const v = Number(stored[n]); if (!(v > 0) || !trReuseGoes(n, r)) return;
    const lot = trRowIsLot(n), z = lot ? null : trZoneOf(n);
    if (!lot && (!z || z === TR_ZONE_UNKNOWN)) ok = false;
    const key = lot ? "lots" : z, unit = lot ? t(trLotsKey(v, "tr.lotsUnit", "tr.lotUnit")) : z === TR_ZONE_UNKNOWN ? null : z;
    rows.push({ n, v, unit }); sums.set(key, (sums.get(key) || 0) + v);
  });
  const segs = [...sums.entries()].map(([k, v]) => ({ n: trFmt(v), u: k === "lots" ? t(trLotsKey(v, "tr.lotsUnit", "tr.lotUnit")) : k, lots: k === "lots" }));
  return { ok: ok && rows.length > 0, text: ok ? segs.map((x) => x.n + " " + x.u).join(LANG === "zh" ? "、" : ", ") : "", segs, rows };
}
function trRerouted(S) { return !!S.rerouted && Date.now() - S.rerouted.at < 10 * 60000; }
function trAskSaveStart(opener, st) {
  const S = TR, o = st || {}, r = trReport() || {}, cloud = S.env === "cloud", stored = trBase() || {}, names = Object.keys(stored);
  const saved = trRerouted(S) || !trUnrouted(r).length, canWait = r.can_wait_start === true;
  const blocked = !saved && !trReuseTotals(stored).ok;   // 合計算不出來(有策略看不出幣別):不准啟動
  const redraw = (x) => { if (delCtx) delCtx.acted = true; trAskSaveStart(opener, x); };
  const press = () => {
    /* amounts 是整份覆蓋:按下當下重讀(稽核 M-2,同一般存檔那道)。讀不到設定就不送;框開著時組合或金額變了(agent 加了策略)就重畫、不送 */
    const now = trBase(), r1 = trReport() || {};
    if (now === null || trCfgUnread(r1)) { redraw({ err: t("tr.cfgNull") }); return; }
    if (!saved && trAmountsKey(now) !== trAmountsKey(stored)) { redraw({ changed: true }); return; }
    trSaveStart(S, { sending: saved ? null : Object.assign({}, stored), cmd: "resume_wait", how: "start:wait:wait", redraw, track: true });
  };
  const lines = [], venue = trPadLatin(trVenueLabel(trVenueId(), true)), rt = trReuseTotals(stored);
  if (!saved) {
    /* 沿用句＝計畫句,一律帶合計(真錢底線:清單只列三支,合計是用戶按下前看得到這一筆錢的地方;設計複看必改 1)。幣別混用時分幣並列。
       有策略看不出幣別(合計算不出來)就不准啟動、講原因。〔到策略組合改〕在句尾:金額一律在策略組合改 */
    const row = trEl("span", "cf-reuse"), go = trEl("button", "btn-quiet", t("tr.reuse.toPo")); go.type = "button";
    go.addEventListener("click", (e) => { e.preventDefault(); if (delCtx) delCtx.acted = true; delClose(false); trZGo("amt"); });
    row.append(trTidyZh(t("tr.reuse.plan", { total: rt.text || "—", venue })) + (LANG === "zh" ? "" : " "), go);
    lines.push(row);
    // 每支都寫「名稱 金額 幣別」,最多三支,其餘「 和另外 N 支」(前面空一格,同網頁)
    lines.push(trEl("span", "cf-reuse-l", rt.rows.slice(0, 3).map((x) => trDisplay(x.n) + " " + trFmt(x.v) + (x.unit ? " " + x.unit : "")).join(LANG === "zh" ? "、" : ", ")
      + (rt.rows.length > 3 ? " " + t("tr.rejMore", { n: rt.rows.length - 3 }).trim() : "")));
  } else {
    /* 金額剛存好、回報還沒帶回新路由(trRerouted):照現況讀,空路由會算成 0 支、整句不見,還指著舊交易所的會算錯幣別與金額;
       照存檔後的路由畫(同網頁 pfFlowPlanPara)。回報跟上之後兩種讀法相同 */
    const asSaved = trRerouted(S);
    lines.push(...(asSaved ? trAsSaved(() => trPlanLine(stored)) : trPlanLine(stored)));
  }
  lines.push(...trBookChangeLines(r));
  const dc = trDeferredCloseLine(r); if (dc) lines.push(dc);
  lines.push(t("tr.reuse.waitOnly"));
  const paper = trIsPaper(), real = envMoney(TR.st) === "real";
  const notes = trStartNotes({ awake: typeof AWAKE === "undefined" || AWAKE !== false, cloud, paper, real, own: r.self_ledger === true, book: trBookBaseline(r), v: cloud ? planVars() : null, mo: cloud && planMo(), venue: paper ? "" : trPadLatin(trVenueLabel(trVenueId(), true)), tw: trTwBroker(trVenueId()), stop: trStopKind(trStopVens(r)), pres: !cloud && trVenueId() === "president", win: window.blave.platform === "win32" });
  if (!cloud) notes.details[notes.details.length - 1].items.push(trAwakeCloudGo());
  trStartKeepToDetails(notes);
  const onCancel = () => { if (typeof spStartClosed === "function") spStartClosed(); };
  confirmBox(trCloudBox({
    title: t("tr.start"), mark: paper ? t("tr.mode.paper") : real ? t("tr.mode.real") : null, markKind: real ? "real" : "paper", opener, onCancel,
    lead: trBothReal(), stay: true, tail: o.changed ? t("tr.opt.catchChanged") : null, armMs: o.changed || o.err ? TR_CHANGED_ARM_MS : 0, dblGuard: true,
    keep: notes.keep, details: notes.details, note: notes.note, lines,
    // 舊 lib(沒有等新訊號)不懂等新訊號、送 resume_wait 等於補齊:這兩態不准補齊,主鈕停用、講原因
    ok: t("tr.startWait"), okDisabled: !canWait || blocked, okWhy: blocked ? t("tr.reuse.noTotal") : !canWait ? t("tr.opt.catchBookReset") : null, onOk: () => { if (!blocked) press(); },
  }));
  delCtx.startBox = true; delCtx.ssBox = true;
  if (blocked || !canWait) { const pb = trEl("p", "cf-block", t(blocked ? "tr.reuse.noTotal" : "tr.opt.catchBookReset")); pb.id = "del-ok-why"; $("del-body").appendChild(pb); $("del-ok").setAttribute("aria-describedby", "del-ok-why"); }
  if (o.err) { const pe = trEl("p", "cf-block cf-err", o.err); pe.setAttribute("role", "alert"); $("del-body").appendChild(pe); }   // 框裡送出的指令失敗:寫在框底、主鈕上方,框留著
}
/* 啟動框兩條提醒(只動 Blave 自己那一份…、單向持倉…)每次啟動都一樣成立,看了不改按不按:收進〔細節〕(Wei 12-15 簡化稽核 #2)。
   常駐只留會停下的保護那一行(note) */
function trStartKeepToDetails(notes) {
  if (!notes.keep.length) return;
  const g = notes.details[notes.details.length - 1];
  if (g && g.items) g.items.unshift(...notes.keep); else notes.details.push({ items: notes.keep.slice() });
  notes.keep = [];
}
/* 存這份金額就等於這個帳戶開始下單(spec multi-account-manage §4.2;= 網頁 pfSaveStarts):帳戶層、這個帳戶還沒有能下的金額(或剛新增、還沒心跳)、
   自己沒暫停,存下去會有能下的金額,而且主機會「先閘訊號再存」(can_wait_account;舊主機照一般存金額框) */
function trSaveStarts(id, amounts) {
  const r = trReport() || {}, a = trAcctList(r, (v) => trVenueLabel(v, true)).find((x) => x.id === id);
  if (!a || r.can_wait_account !== true || !trScopeLayer(r) || trAcctPend(id) || a.bound === false || (a.halt && a.halt.halted)) return null;
  const s = trAcctState(r, a), w = trAcctRowView(TR.st, a).word;
  if (w !== "noamt" && s !== "starting" && !(w === s && TR_ACCT_WAIT.indexOf(s) >= 0 && trNoAmounts(trAcctLens(r, id)))) return null;
  return trLensRun({ id, save: amounts }, () => trTradableFunded(trReport()), () => false) ? a : null;
}
const TR_WARM_READY_MS = 4000, TR_WARM_RETRY_MS = 20000, TR_WARM_POLL_MS = 2000;   // = 網頁 PF_WARM_*
// NO_SIGNAL_YET: 「a」、「b」 … → 策略名(= 網頁 pfSignalNames)
function trSignalNames(err) { const m = /NO_SIGNAL_YET: ((?:、?「[^」]+」)+)/.exec(String(err || "")); return m ? m[1].match(/「[^」]+」/g).map((x) => x.slice(1, -1)) : []; }
function trSignalReady(r, n) {
  const f = (r || {}).signals_frozen, s = (r || {}).states;
  return !(f && Array.isArray(f.pending) && f.pending.indexOf(n) >= 0) && !!s && typeof s === "object" && Object.prototype.hasOwnProperty.call(s, n);
}
/* 帳戶範圍「存金額＋啟動」框的送出。等新訊號:金額跟 wait_account 一起送(機器先寫訊號閘再存金額),存完不送 resume——它會把閘刪掉。
   補齊:存完再送 resume {accounts}。有策略還沒算過訊號(NO_SIGNAL_YET,機器整份沒收):先用 0 存一次讓它開始算,算好再存;
   這段時間金額沒設,框底講明,關框就不再存,草稿留在策略組合頁 */
async function trSaveAcctStart(S, o) {
  const on = S.saveStartOn || (S.saveStartOn = {}), id = o.acct.id, seq = trStopSeq(S, id);
  if (on[id]) return;
  const { acct } = o, ctx = delCtx, open = () => !!ctx && delCtx === ctx && !$("del-scrim").hidden, cloud = S.env === "cloud", gated = o.cmd === "resume_wait", st = o.settle || null;
  let gate = gated || !!st;   // 補齊單裡有先算的訊號:金額也先帶著等新訊號的閘存,核對過真的訊號才送 resume(它會清掉閘)
  const owner = acct.owner === undefined ? trOwnerEp(S) : acct.owner;   // 開框那一刻是誰(trCfOpen):每一次送之前比
  const wait = (ms) => new Promise((x) => setTimeout(x, ms)), rep = () => (S.st && S.st.report) || {};
  let base = acct.stored;   // 每一次送之前比的底稿:開框那一份;暖機存過 0 之後是存進去的那一份
  const send = async (col, waitAcct) => {
    if (!trSameOwner(S, owner)) return { ok: false, signin: true };
    if (!trPoElsewhere(S, id) && trWith(S, () => trBaseMoved(base, true))) return { ok: false, moved: true };   // 開框之後別支在別處改了:照開框那份送會寫回去
    if (!trAcctIn(rep(), id)) return { ok: false, text: t(trAcctGone(rep(), id) ? "macct.goneUnsaved" : "macct.changed", { name: acct.name }) };
    const busy = trAllocBusy(S, acct.id, Date.now());
    if (busy) return { ok: false, text: t("macct.allocPending", { name: trAcctName(rep(), busy, (v) => trVenueLabel(v, true)) }) };
    const al = trAllocWith(rep().config || {}, acct.id, trAcctLegacy(rep()), col), args = waitAcct ? { allocations: al, wait_account: acct.id } : { allocations: al };
    if (cloud) { const key = trAllocKey(acct.id, al) + (waitAcct ? "|wait" : ""); if (S.reqFor.amounts !== key) delete S.reqIds.amounts; S.reqFor.amounts = key; }
    const rec = trAllocSend(S, acct.id, col === acct.save ? trDraftSig(S) : null);
    const res = cloud ? await trSend(S, "amounts", args, null, undefined, owner) : await S.api.tradeSend("amounts", args);
    trAllocAck(S, rec, res, trAllocCol({ allocations: al }, acct.id, null));
    if (trNotOwner(res)) return { ok: false, signin: true };
    return { ok: !!(res && res.ok), res, al };
  };
  const why = (x) => { if (x.moved) return t(open() ? "macct.movedBox" : "macct.movedSave"); if (x.text) return x.text; const e = String((x.res && x.res.error) || ""), b = /\bWAIT_TYPE_B: 「([^」]+)」/.exec(e);
    if (b) return t("macct.waitTypeB", { name: trDisplay(b[1]) });
    if (/\bNO_SIGNAL_YET\b/.test(e)) return t("macct.noSignal");
    if (/\bWAIT_ACCOUNT_UNSUPPORTED\b|\bbad wait_account\b/.test(e)) return t("macct.changed");
    return trErrText(S, id, x.res, "save"); };
  const lock = () => { if (!on[id]) return; $("del-body").querySelectorAll("input, button, select").forEach((x) => { x.disabled = true; }); $("del-cancel").textContent = t("set.close"); $("del-ok").textContent = t("tr.starting"); delOkBusy(true); };
  on[id] = true; if (ctx) ctx.acted = true;
  if (open()) lock();
  let out = null, left = false, checked = false, end0 = null;
  /* 先用 0 存一次(機器才開始算訊號)。別支照開框那一份:回報可能還停在上一筆之前,照它送會把剛存的金額寫回舊值 */
  const saveZero = async () => {
    const had = acct.stored, col = {};
    Object.keys(acct.save).forEach((n) => { col[n] = had[n] > 0 ? had[n] : 0; });
    const z = await send(col, false);
    if (z.ok) {
      base = trAllocCol({ allocations: z.al }, acct.id, null);
      // 這個帳戶更早存的那一筆(等回報中、或已經講「主機還沒套用」)不再算數:留著的話底稿是那一筆,送之前那一比就失效
      if (cloud && S.sent && S.sentAcct === acct.id) Object.assign(S, { sent: null, sentAcct: null, sentBefore: null, save: null });
      if (cloud && S.notApplied && S.notAppliedAcct === acct.id) Object.assign(S, { notApplied: null, notAppliedCt: null, notAppliedAcct: null });
    }
    return z;
  };
  const warming = () => { const p = trEl("p", "cf-block", t("macct.warm")); p.setAttribute("role", "status"); $("del-body").appendChild(p); $("del-cancel").textContent = t("del.cancel"); };
  try {
    out = await send(acct.save, gate);
    /* 這份組合不能帶著等新訊號的閘存(有 Type B、舊主機):這個帳戶沒停著,不帶閘一存就下單,先算的訊號還沒核對過。先用 0 存一次讓它開始算,
       真的訊號出來、單跟框上一樣才存金額;不一樣、等不到就重畫,金額還是 0 */
    if (!out.ok && gate && !gated && /\bWAIT_TYPE_B\b|\bWAIT_ACCOUNT_UNSUPPORTED\b|\bbad wait_account\b/.test(String((out.res && out.res.error) || ""))) {
      gate = false; if (open()) warming();
      const z = await saveZero();
      if (!z.ok) out = z;
      else {
        end0 = await trSigSettle(S, Object.assign({}, st, { live: st.draft, zero: true, open, owner, seq }));
        if (end0 === "same" && open()) { lock(); out = await send(acct.save, false); checked = true; } else left = !open();
      }
    }
    if (!out.ok && gate && /\bNO_SIGNAL_YET\b/.test(String((out.res && out.res.error) || "")) && open()) {
      const names = trSignalNames(out.res.error), until = Date.now() + TR_CONFIRM_CLOUD_MS;
      warming();
      let tried = Date.now();
      const z = await saveZero();
      if (!z.ok) out = z;
      if (z.ok) for (;;) {
        await wait(TR_WARM_POLL_MS);
        if (!open()) { left = true; break; }
        if (Date.now() > until) break;   // out 還是 NO_SIGNAL_YET 那一次:框底講訊號還沒算出來
        try { S.st = await S.api.tradeStatus(); } catch (_) { }
        const ready = names.length > 0 && names.every((n) => trSignalReady(rep(), n));
        if (Date.now() - tried < (ready ? TR_WARM_READY_MS : TR_WARM_RETRY_MS)) continue;
        if (!open()) { left = true; break; }
        tried = Date.now(); lock();   // 這一次送出去就會設好金額:〔取消〕換回〔關閉〕
        out = await send(acct.save, true);
        if (out.ok || !/\bNO_SIGNAL_YET\b/.test(String((out.res && out.res.error) || ""))) break;
        if (open()) $("del-cancel").textContent = t("del.cancel");
      }
      if (!out.ok && !open() && trKindOf(out.res) !== "unknown") left = true;
    }
  } finally { delete on[id]; }
  if (!trSameOwner(S, owner)) { if (open()) delClose(false); if (out.signin) trSigninGone(S, owner); return; }   // 換了人:框是上一個人的,收掉;存過了也不啟動他的主機
  if (end0 === "gone") { if (open()) delClose(false); trPaint(); trPollSoon(800); return; }   // 等的時候又按了暫停:金額還是 0,不存
  if ((end0 === "changed" || end0 === "late") && open()) { st.again(end0); trPollSoon(800); return; }
  // 沒存成:框開著寫框底,關了寫在策略組合的儲存列(草稿還在那裡)
  if (!out.ok) {
    const e = left ? t("macct.warmLeft", { name: acct.name }) : why(out);
    if (open()) { o.redraw({ err: e }); return; }
    if (trPoElsewhere(S, id)) { trSlotAlert(S, id, e); srSay(e); trPaint(); trPollSoon(800); return; }
    S.save = "failed"; S.saveErr = e; S.sig.cfg = null; srSay(e); trPaint(); if (TR === S && S.open && S.view === "po") poPaintCfg(); trPollSoon(800); return;
  }
  acct.onSaved(out.al); trackFeature("amt_start");
  if (st && !checked) {
    on[id] = true; if (open()) lock();
    let end; try { end = await trSigSettle(S, Object.assign({}, st, { open: () => true, owner, seq })); } finally { delete on[id]; }
    if (end === "changed" || end === "late") {   // 金額存了、補齊沒送:帶閘存的現在是等新訊號,沒帶閘的、停著的(等的這段時間機器自己停)照原本那句
      const off = trHaltedNow(rep(), { account: id }) || (trRestartStopped(rep()) && !trRestartUnconfirmed(rep()));
      const e = t(gate && !off ? "tr.start.heldWait" : "tr.reroute.half", { why: t(end === "changed" ? "tr.opt.catchChanged" : "tr.opt.catchLate") });
      if (end === "changed") trackFeature("start_catch_chg");
      // 重畫的框照回報上的金額列單:剛存的還沒回報到就不重畫(會寫成沒有要補的單),收框、那一列講
      const col = trAllocCol(rep().config || {}, id, trAcctLegacy(rep()));
      if (open() && st.used.every((n) => col[n] > 0)) st.redraw(e); else { if (open()) delClose(false); trSlotAlert(S, id, e, "running"); trPaint(); }
      trPollSoon(800); return;
    }
  }
  const was = open();
  let reread = true;
  try { S.st = await S.api.tradeStatus(); } catch (_) { reread = false; }
  /* 送 resume 前重看(讀不到就不送,那一列講啟動沒送):存檔這段時間按過暫停(這裡送的看序號,選單列、手機按的看剛讀的狀態)就不送——resume 不分誰按的,一律清掉暫停。金額照樣存著 */
  const now = rep(), me = trAcctList(now).find((x) => x.id === id);
  const stopped = !trSameOwner(S, owner) || trStopSeq(S, id) !== seq || !!S.pending || !!(now.halt && now.halt.halted) || !!(me && me.halt && me.halt.halted);
  if (gated || stopped) { if (was) delClose(false); }
  else if (!reread) { if (was) delClose(false); trSlotAlert(S, id, t("tr.reroute.halfNotSent"), "running"); }
  else await trSaveStart(S, { sending: null, half: true, cmd: o.cmd, how: o.how, acct: id, owner, redraw: (x) => { delClose(false); if (!x.paused) trSlotAlert(S, id, x.err, "running"); } });   // 金額存好了、啟動沒成:收框,那一列講原因(又按了暫停的不留字)
  trPollSoon(800);
  // 收框後回總覽、全部帳戶,焦點落在這個帳戶的名字
  if (was && TR === S && $("del-scrim").hidden) { if (TR.scope) trSetScope(null); await trOpen("over"); trAcctRowOpener(acct.id).focus(); }
}
/* 沒有要存金額的啟動框:按下補齊、單裡有先算的訊號,先等真的訊號(trSigSettle)。什麼都還沒送,〔取消〕照常;done 收 "same"／"changed"／"late" */
async function trSettleStart(S, o, done) {
  const ctx = delCtx, open = () => !!ctx && delCtx === ctx && !$("del-scrim").hidden;
  if (!ctx || ctx.busy) return; ctx.busy = true;
  $("del-body").querySelectorAll("input, button, select").forEach((x) => { x.disabled = true; }); $("del-ok").textContent = t("tr.starting"); delOkBusy(true);
  const end = await trSigSettle(S, Object.assign({}, o, { open }));
  if (end === "gone") { if (open()) delClose(false); return; }
  if (end === "closed" || TR !== S) return;
  done(end);
}
/* 框裡按下主鈕之後(§3.4):主鈕轉圈「啟動中…」、其他控件停用、〔取消〕改〔關閉〕;關了框照頁首「啟動中…」等。
   先 amounts、再啟動(本機另補 restart_reconciler,同 trAskStart)。被拒或逾時:框開著就原地重畫、原因寫框底;框關了寫在頁首狀態句那一格。
   金額存了、啟動沒成:S.rerouted 記著,重畫的框不再出沿用那一行,再按只送啟動 */
async function trSaveStart(S, o) {
  const acct = o.acct || null, on = S.saveStartOn || (S.saveStartOn = {}), slot = () => trSlot(S, acct), drop = () => trSlotSet(S, acct, null);
  if (on[acct || ""]) return;
  if (acct && (S.pending || slot())) { o.redraw({ err: t("macct.changed") }); return; }   // 開框之後這個帳戶或整台有別的指令在途:不靜靜不送
  if (trBtnLocked(slot(), false)) return;
  on[acct || ""] = true;
  const ctx = delCtx, open = () => !!ctx && delCtx === ctx && !$("del-scrim").hidden, cloud = S.env === "cloud", owner = o.owner === undefined ? trOwnerEp(S) : o.owner;   // 按下那一刻(框已比過):分兩步送,第二步也照它
  if (ctx) ctx.acted = true;   // 等待中按〔關閉〕不算取消(不叫 spStartClosed):啟動已經在路上
  const mine = { want: "running", cmd: o.cmd, acct, at: Date.now(), until: Date.now() + (cloud ? TR_CONFIRM_CLOUD_MS : TR_CONFIRM_MS) }; trSlotSet(S, acct, mine); trWholeOff(S, acct); trDropStopIds(S.reqIds, acct, true); S.starts = Object.assign({}, S.starts, { [acct || ""]: ((S.starts || {})[acct || ""] || 0) + 1 });
  if (open() && slot()) { $("del-body").querySelectorAll("input, button, select").forEach((x) => { x.disabled = true; }); $("del-cancel").textContent = t("set.close"); $("del-ok").textContent = t("tr.starting"); delOkBusy(true); }
  trSlotAlert(S, acct, ""); if (!acct) Object.keys(S.acctErrs || {}).forEach((id) => { if (S.acctErrs[id].want === "halted") delete S.acctErrs[id]; });   // 整台啟動 = 每個帳戶都再按過(R7.15)
  trPaint();
  const run = (async () => {
    let res = null, fail = null, half = !!o.half, stops, sent = false;   // half:金額剛另外存好了(trSaveAcctStart);stops:存檔那一刻的暫停次數,存檔途中別處按了暫停主行程才比得出來
    try {
      if (o.sending) {
        if (cloud) { const key = trAmountsKey(o.sending); if (S.reqFor.amounts !== key) delete S.reqIds.amounts; S.reqFor.amounts = key; }
        res = cloud ? await trSend(S, "amounts", { amounts: o.sending }, null, undefined, owner) : await S.api.tradeSend("amounts", { amounts: o.sending });
        if (res && res.ok) { S.rerouted = { at: Date.now() }; if (S.sig) S.sig.cfg = null; half = true; stops = res.stops; } else fail = trSendError(res, "save", S.env);
      }
      if (!fail && slot() === mine) {
        sent = true;
        // 帳戶範圍(M2):resume／resume_wait {accounts:[id]};機器只清這個帳戶的暫停、踢一輪,起不了沒在跑的那支——它沒在跑才補整機 restart_reconciler(只起沒在跑的,在跑的不動)
        const args = o.acct ? { accounts: [o.acct] } : {};
        res = cloud ? await trSend(S, o.cmd, args, null, undefined, owner) : await trSend(S, o.cmd, args, o.how, stops);
        mine.never = !!trHeldVenue(res) || !!trHeldAccts(res) || !!res && !res.ok && trKindOf(res) !== "unknown" && !(cloud && TR_MAYBE_SENT.indexOf(res.error) >= 0) && !/resumed, but/.test(String(res.error));   // 「resumed, but …」:暫停已經解了、只是對帳器沒回來(七-3)
        if (!cloud && res && res.ok && !trHeldVenue(res) && !trHeldAccts(res) && slot() === mine && !(o.acct ? trRecRunningAcct(S.st, o.acct) : trRecAll(S.st))) res = await trSend(S, "restart_reconciler", trRestartArgs(S.st, o.acct));   // 多帳戶:有一支沒在跑就補(trRecAll);帳戶範圍只起那一支
      }
    } finally { delete on[acct || ""]; if (!sent) mine.never = true; }   // never:這個啟動確定沒執行(沒送出、沒送到、被拒、held: 先確認帳戶而暫停沒解);不明、送到了都不算(R6-2)
    return { res, fail, half };
  })();
  // 等 ack 的上限(§3.4):本機 TR_START_WAIT_MS、雲端 TR_CONFIRM_CLOUD_MS。到了一律收框(裁示 B4,見 unsure);pending 留著,照狀態收斂或逾時(trPendingCheck)
  let timer = null; const LATE = {};
  const out = await Promise.race([run, new Promise((r) => { timer = setTimeout(() => r(LATE), cloud ? TR_CONFIRM_CLOUD_MS : TR_START_WAIT_MS); })]);
  clearTimeout(timer);
  /* 等不到 ack(或回條說結果不明):不講沒送到(Wei 12-14 裁示 B4)。主機已經在跑就當成功收框;沒在跑也收框,
     交給頁首照「啟動中…」繼續等(pending 留著,收斂或逾時由 trPendingCheck 收),原因那一段寫還不確定 */
  const unsure = () => {
    mine.unknown = true; if (open()) delClose(false);
    if (trPendState(S.st, mine) !== "running") trSlotAlert(S, acct, t("tr.startUnsure"), "running");
  };
  if (out !== LATE && trNotOwner(out.res)) {
    if (slot() === mine) drop(); if (open()) delClose(false);
    if (o.sending && !out.half) trOwnerTell(S, owner, { title: t("tr.start") });   // 金額那一步的句子由這裡講(trSend 只講啟動那一步)
    trPaint(); return;
  }
  if (out === LATE) { if (slot() === mine) unsure(); else if (open()) delClose(false); trPaint(); return; }   // pending 已被逾時清掉:框也收掉,不停在轉圈
  const { res, half } = out; let fail = out.fail; const paused = !fail && trKindOf(res) === "superseded";   // 送出前又按了暫停:框開著講一句,關了頁首不留字(R7.10)
  if (slot() !== mine) { if (open()) delClose(false); trPaint(); return; }   // 被暫停蓋掉了:結果不歸這裡講
  const held = !fail && (trHeldVenue(res) || (trHeldAccts(res) || [])[0]);
  if (held) { drop(); delete S.reqIds[trSendKey(o.cmd, acct ? { accounts: [acct] } : {})]; }
  else if (!fail && res && res.ok) {
    mine.acked = true; mine.ackedAt = Date.now();
    if (typeof presFirstDone === "function") presFirstDone();
    if (o.track) trackFeature("start_reroute");
    if (!cloud && res.result && res.result.queued) drop();
  } else if (!fail && trKindOf(res) === "unknown") { unsure(); trPaint(); trPollSoon(800); return; }   // 可能已經執行:留著 pending 看狀態檔
  else {
    drop();
    // 只成功一半:機器明確拒絕就講它的原因;沒送到就講啟動那步沒送到(不接「什麼都沒有改變」——金額已經存了)
    if (!fail) fail = !half ? trErrText(S, acct, res, "start") : paused ? t("tr.reroute.halfPaused") : ["PAUSE_NOT_WRITTEN", "ENV_UNREADABLE"].indexOf((trRejectCode(res && res.error) || {}).code) >= 0 ? t("tr.reroute.halfRefused") : trKindOf(res) === "rejected" ? t("tr.reroute.half", { why: trErrText(S, acct, res, "start") }) : t("tr.reroute.halfNotSent");
  }
  if (fail && open()) o.redraw({ err: fail, paused });
  else if (fail && !paused) { trSlotAlert(S, acct, fail, "running"); if (!acct) trAlertCode(S, res); }
  else if (open()) delClose(false);
  /* 多帳戶整機啟動只起來一部分(「reconciler restarted; held: <id> <CODE>」,稽核 desktop-ma-r2 R-P3-b):照成功收(其他帳戶已經在下單),
     沒起來的帳戶各一句寫在頁首原因那一段;不寫的話框收掉就像全部都啟動了 */
  const part = !fail && trHeldPartial(res);
  if (part) { trSlotAlert(S, acct, trHeldPartialText(S.st && S.st.report, part), null); if (!acct) S.heldPart = true; }
  trPaint(); trPollSoon(800);
  if (held && !slot()) srSay(t("tr.acct.reason", { v: trVenueLabel(trAcctVenue(held), true) }));
}
/* 補起對帳器的參數:帳戶範圍、而且 daemon 說它收 {account}(daemon.restart_account)→ 只起那一支,其他沒在跑的帳戶不動;
   舊 daemon 沒這欄照整機 {}(它只起沒在跑的,在跑的不動) */
function trRestartArgs(st, acct) { const d = st && st.report && st.report.daemon; return acct && d && d.restart_account === true ? { account: acct } : {}; }
/* pending 收斂看的狀態:整機看 trExecState;帳戶範圍(啟動這個帳戶)看那個帳戶——整台本來就有別的帳戶在跑,看整機會立刻當成已啟動。
   那個帳戶在運作中 = "running"、已自動暫停 = "auto",其他照帳戶狀態詞 */
function trPendState(st, p) {
  if (!p || !p.acct) { const s = trExecState(st), r = (st && st.report) || {}; return s === "halted" && !(r.halt && r.halt.halted) && trAllAcctsPaused(r) ? "ownPaused" : s; }   // 每個帳戶剛好都自己停著,不是整台已暫停(= 網頁 pfAwaitDone)
  const r = st && st.report, a = r ? trAcctList(r).find((x) => x.id === p.acct) : null, s = a ? trAcctStateHere(r, a) : null;
  return s && trAcctRuns(s) ? "running" : s;   // 新增後還沒心跳的也算起來了
}
/* 帳戶範圍的啟動被帳本確認擋下(機器 _resume_accounts:「held: <id>[,<id>] await book_account_confirm」;整機那種是 trHeldVenue 的 awaits):回 [id] 或 null */
function trHeldAccts(res) {
  const m = res && res.ok && typeof res.result === "string" ? /^held: ([a-z0-9_,]{2,200}) await book_account_confirm$/.exec(res.result) : null;
  const ids = m ? m[1].split(",") : [];
  return ids.length && ids.every((x) => TR_ACCT_ID_RE.test(x)) ? ids : null;
}
// 這個帳戶的對帳器在跑(daemon.reconcilers[id].running);沒有 reconcilers(舊 daemon)照整機
function trRecRunningAcct(st, id) {
  const m = st && st.report && st.report.daemon && st.report.daemon.reconcilers;
  if (!m || typeof m !== "object" || Array.isArray(m)) return trRecAll(st);
  return !!st.alive && !!m[id] && m[id].running === true;
}
// 沒起來的帳戶各一句(最多三個帳戶,其餘併成「還有 n 個」);名字用清單上的(沒有就交易所名)
function trHeldPartialText(r, part) {
  const lines = part.slice(0, 3).map((x) => t(trHeldCodeKey(x.code), { name: trAcctName(r, x.id, (v) => trVenueLabel(v, true)) }));
  if (part.length > 3) lines.push(t("macct.heldMore", { n: part.length - 3 }));
  return lines.join(LANG === "zh" ? "" : " ");
}

/* 休市時按的全部平倉延到開盤、還沒執行(回報 deferred_close,lib/portfolio.defer_paper_tw_close):啟動下單(補齊、等新訊號都是)
   會取消它、改照策略目標下單(lib/portfolio._paper_tw_deferred),框裡先講、列出是哪幾檔。沒有就 null。
   台指期(群益、統一,回報的是根代號)一句講完、不列口數(Wei 核准原文);一次只綁一家,不會跟模擬台股同時有 */
function trDeferredCloseLine(r) {
  const keys = Array.isArray(r && r.deferred_close) ? r.deferred_close.filter((k) => typeof k === "string" && k) : [];
  if (!keys.length) return null;
  if (keys.some((k) => /^(TXF|MXF|TMF)$/.test(k))) return t("tr.deferTxfCancel");
  const labs = keys.slice(0, 3).map((k) => { const s = k.replace(/@spot$/, ""), n = trTwName(s); return n ? s + " " + n : s; });
  const syms = labs.join(LANG === "zh" ? "、" : ", ") + (keys.length > 3 ? (LANG === "zh" ? "" : " ") + t("tr.opt.catchMore", { n: keys.length - 3 }) : "");
  return t("tr.deferredClose", { syms });
}

/* 啟動確認框「細節」最後一行:這台電腦醒著才跑,要 24 小時就到雲端那一袋(開主機、登入都在那一頁自己講;app 內閉環,不外開網頁)。
   先收框再切:框開著時 envCanSwitch 不放行 */
function trAwakeCloudGo() {
  const span = document.createElement("span"), b = document.createElement("button");
  b.type = "button"; b.className = "btn-quiet"; b.textContent = t("tr.means.cloudGo");
  b.addEventListener("click", () => { trackFeature("awake_cloud_go"); delClose(false); envSwitchGuarded("cloud"); });
  span.append(t("tr.means.cloud") + (LANG === "zh" ? "" : " "), b);
  return span;
}
/* 補齊部位那一刻會送出的單:部位表同一套(目標 − 帳上 Blave 那份;口數列取整;金額列過平台門檻或機器回報的 gates;交易所不交易的不算)。
   第一次讀帳前不知道帳上,不講。回 { text, n, key, items }(n = 幾筆;items = 每筆 { k: 方向＋標的, q: 數量, exact: 口數／股數 },給 trCatchSame 比;
   key = 「方向標的 數量」排序後接起來,只給人讀與 log;知道但沒有單是 { text: null, n: 0, key: "", items: [] }),不知道回 null。
   有標的因為訊號還沒算出來被略過、又一筆單都沒有:回 null(不知道),不講「沒有要補的單」(稽核 0158 B1)
   (spec 0158-catchup-intro §1.3:預選補齊要分得出「沒有單」和「不知道」) */
/* 這一檔(部位表的 key)下到哪幾家,啟動框的補齊單與「等新訊號」提醒共用(spec display-ccy §4.1):names = 貢獻它的策略,照各自的路由(trRouteOf);
   一支都沒有路由(只在帳上、要平的)= 帳上持有它的那幾家,判不出就是綁著的每一家 */
function trSymVenues(r, sym, names) {
  const vs = (names || []).map((n) => trRouteOf(n, r)).filter(Boolean).filter((v, i, a) => a.indexOf(v) === i);
  if (vs.length) return vs;
  const base = trCanonSym(String(sym).replace(/@spot$/, "")), ids = trVenueIds(r);
  const held = ids.filter((id) => { const e = trLiveEntry(r, id); return !!e && !!e.positions && Object.keys(e.positions).some((k) => (trTwFutVenue(id) ? trTwFutCanon(k) : trCanonSym(k)) === base); });
  return held.length ? held : ids;
}
// 這一檔有沒有哪一家會下它
function trSymTraded(r, sym, names) { return trSymVenues(r, sym, names).some((id) => trTradesSym(trVenueKind(id), sym)); }
/* 補齊單的幣別:標的自己的計價(trSymZone,同部位表:貢獻策略的 quote_ccy → 交易對尾碼 → 市場);判不出就不寫單位,
   不拿下到那家的帳戶幣補(同網頁 pfCatchWill 與兩邊的部位表;catch-plan-fix 複稽 P3-7) */
function trSymCcy(r, sym, names) {
  const q = trQuoteMap() || {}, z = trSymZone(sym, names.map((n) => q[n]), names.map((n) => trSrcMarket(r, n)));
  return z !== TR_ZONE_UNKNOWN && z !== TR_ZONE_LOTS ? z : null;
}
function trCatchPlan(r, liveOnly) {
  if (!trHasAccount(r) || trPosUnknown(r)) return null;
  const stored = trStored() || {}, mix = trSigMix(r, stored, liveOnly), used = mix.used;
  if (mix.hold) return null;
  const st2 = poPartStates(stored, mix.states), target = trClientTargets(stored, st2, trContracts()), bk = trBook(r, target);
  const gates = ((bk.last || {}).gates) || {}, contribs = trContribs(stored, st2, trContracts()), namesOf = (sym) => (contribs[sym] || []).map((c) => c.name);
  // 列在前三筆的是現在就會成交的:休市中的台股要等開盤(lib/order_paper._check_session),排最後,不把唯一現在會下的那筆藏進「另外 N 檔」
  const out = [], later = [], keys = [], items = [], twShut = !trTwSessionOpen(Date.now(), r.tw_trading_day);
  let anyTw = false, notYet = false;
  Object.keys(target).concat(Object.keys(bk.mine).filter((k) => !(k in target))).sort().forEach((sym) => {
    if (!trSymTraded(r, sym, namesOf(sym)) || trUsNoAuto(r, sym, namesOf(sym))) return;
    if ((contribs[sym] || []).some((c) => c.notYet)) { notYet = true; return; }   // 訊號還沒算出來:會下什麼單不知道,不講
    const spec = trTxfSpec(trCapitalCanon(sym.replace(/@spot$/, ""))), raw = target[sym] || 0, ts = spec ? trLotsTarget(raw).lots : raw, as = bk.mine[sym] || 0, d = ts - as;
    const gs = spec ? null : trGateSide(gates[sym], ts, as);
    if (spec ? !Math.round(Math.abs(d)) : Math.abs(d) < (gs ? gs.usd : 10)) return;
    // 台股的差額是台幣(模擬交易以台幣計價、帳戶幣是 USDT):照標的的幣別寫,不寫帳戶幣;模擬盤寫股數(同策略組合表)
    const sym0 = sym.replace(/@spot$/, ""), twStock = !spec && TR_TWSTOCK_RE.test(trCanonSym(sym0)), u = twStock ? TR_TXF_CCY : trSymCcy(r, sym, namesOf(sym));
    const sh = twStock ? trCatchShares(d, trTwLots(sym, stored, st2)) : null;
    if (sh === 0) return;   // 不足 1 股:模擬盤整股成交,這一筆不會下
    const n = spec ? trLotsFmt(Math.abs(d)) + " " + t(trLotsKey(Math.abs(d), "tr.lotsUnit", "tr.lotUnit"))
      : sh != null ? t(sh === 1 ? "po.twShare" : "po.twShares", { n: trFmt(sh) }) : trFmt(Math.round(Math.abs(d))) + (u ? " " + u : "");
    const twn = twStock ? trTwName(sym0) : "", lab = spec ? t(spec.prod) : twn ? sym0 + " " + twn : trShortSym(sym0);   // 只有顯示的字去掉計價幣(後面的數字已經帶幣別);keys、items 照舊比全代號
    if (twStock) anyTw = true;
    (twStock && twShut ? later : out).push({ side: t(d > 0 ? "tr.opt.buy" : "tr.opt.sell"), sym: (LANG === "zh" && /^[\x21-\x7e]/.test(lab) ? " " : "") + lab, n });
    keys.push((d > 0 ? "+" : "-") + sym + " " + n);   // 方向＋標的＋數量,不含股名(股名晚到會讓同一份單的那句字不同,同網頁 pfCatchWill)
    // q = 畫面上寫的那個數(口數、股數、金額取整後):比對只放過捨入,畫面上的數字不同就算變了
    items.push({ k: (d > 0 ? "+" : "-") + sym, q: spec ? Math.round(Math.abs(d)) : sh != null ? sh : Math.round(Math.abs(d)), exact: !!spec || sh != null });
  });
  out.push(...later);
  if (!out.length) return notYet ? null : { text: null, n: 0, key: "", items: [], used };
  const rows = out.map((o) => Object.assign({}, o)), shut = anyTw && twShut;
  // bare = 不帶「會」的那一串(啟動框選項底下「現在買進 …」那一句用,簡化稽核 #3)
  // en 每筆句首大寫、逗號串(「Now: Buy SOL 500 USDT, Sell ETH 300 USDT」,設計複看 §4)
  const bareArr = out.map((o) => { const x = t("tr.opt.catchWillMore", o); return LANG === "zh" ? x : x.charAt(0).toUpperCase() + x.slice(1); }), more = out.length > 3 ? (LANG === "zh" ? "" : " ") + t("tr.opt.catchMore", { n: out.length - 3 }) : "";
  const bare = bareArr.slice(0, 3).join(LANG === "zh" ? "、" : ", ") + more;
  // 「會」／Will 只寫在第一筆,其餘用 catchWillMore,不每筆重複(設計稽核 0158 S3,同網頁 pfCatchWillMore)
  out.forEach((o, i) => { out[i] = t(i ? "tr.opt.catchWillMore" : "tr.opt.catchWill", o); });
  // 模擬盤休市不收台股的單(lib/order_paper._check_session),對帳器留到開盤:「現在就下單」對台股那幾筆不成立。zh 句號後不墊空格(設計稽核 0158 S2)
  const closed = anyTw && twShut ? (LANG === "zh" ? "" : " ") + t("tr.opt.catchTwClosed") : "";
  return { key: keys.sort().join("|"), items, rows, shut, used, bare: bare + closed, text: out.slice(0, 3).join(LANG === "zh" ? "、" : "; ") + (out.length > 3 ? (LANG === "zh" ? "" : " ") + t("tr.opt.catchMore", { n: out.length - 3 }) : "") + (LANG === "zh" ? "。" : ".") + closed, n: out.length };
}
/* 帳戶範圍的啟動框(設計稽核 M2):整個 trAskStart 跑在那個帳戶的視圖上(trAcctLens)——計畫句、補齊單、按下時重算、等新訊號都只算這個帳戶。
   同步那一段把 TR.st.report 換成視圖、跑完換回(重畫、〔重新整理〕、按下時重算都再進來一次);送出不在這裡面。
   acct = { id, name } | null(null = 整機,照原樣跑)。帳戶不在清單了 → gone() */
function trLensRun(acct, fn, gone) {
  if (!acct) return fn();
  const st0 = TR.st, r0 = st0 && st0.report;
  if (r0 && r0.__acct === acct.id) return fn();
  const lens = r0 ? trAcctLens(r0, acct.id) : null;
  if (!lens || lens === r0) return gone ? gone() : undefined;
  // 存金額＋啟動那個框(acct.save,spec multi-account-manage §4.2):計畫、補齊單照要存的那一欄算
  if (acct.save) lens.config = Object.assign({}, lens.config, { amounts: Object.assign({}, acct.save), exchanges: Object.keys(acct.save).reduce((o, n) => Object.assign(o, { [n]: trAcctVenue(acct.id) }), {}) });
  TR.st = Object.assign({}, st0, { report: lens, whole: st0 });   // whole:頁首要用整機回報算這個帳戶在表上的那一列
  try { return fn(); } finally { if (TR.st && TR.st.report === lens) TR.st = st0; }
}
/* 整機啟動框的補齊單(多帳戶;= 網頁 pfCatchAllAccts):整機啟動會起來的每個帳戶(trWholeGo)各算一份,每筆帶帳戶名;
   有一個帳戶列不出(讀不到帳、訊號還沒算出來)整份就是不知道(null),不悄悄少列一個帳戶。items 的 k 前面接帳戶 id(按下時重算逐帳戶比)。
   who 的 rows 給 trCatchRowsNode 畫。單帳戶、清單還沒帶 → trCatchPlan 原樣 */
function trCatchWhole(r, liveOnly) {
  const ta = r && r.trade_accounts;
  if (!trMulti(r)) return trCatchPlan(r, liveOnly);
  if (!Array.isArray(ta) || !ta.length) return null;   // 多帳戶但清單還沒帶:列不出每個帳戶的單 = 不知道(只列原本那個帳戶會少列,resume 卻是整機)
  const lab = (v) => trVenueLabel(v, true);
  let rows = [], items = [], unread = false, shut = false; const used = [];
  trAcctList(r, lab).filter(trWholeGo(r)).forEach((a) => {
    const p = trLensRun({ id: a.id, name: a.name }, () => trCatchPlan(trReport(), liveOnly), () => null);
    if (!p) { unread = true; return; }
    (p.used || []).forEach((n) => { if (used.indexOf(n) < 0) used.push(n); });
    rows = rows.concat((p.rows || []).map((o) => Object.assign({ who: a.name }, o)));
    p.items.forEach((it) => items.push(Object.assign({}, it, { k: a.id + ":" + it.k })));
    shut = shut || !!p.shut;
  });
  if (unread) return null;
  if (!rows.length) return { text: null, n: 0, key: "", items: [], rows: [], used };
  const line = (o) => { const x = t("tr.opt.catchWillMore", o); return LANG === "zh" ? x : x.charAt(0).toUpperCase() + x.slice(1); };
  const more = rows.length > 3 ? t("tr.opt.catchMore", { n: rows.length - 3 }) : null, closed = shut ? t("tr.opt.catchTwClosed") : null, sp = LANG === "zh" ? "" : " ";
  const text = rows.slice(0, 3).map((o) => o.who + " " + line(o)).join(LANG === "zh" ? "、" : "; ") + (more ? sp + more : "");
  return { key: items.map((x) => x.k + " " + x.q).sort().join("|"), items, used, n: rows.length, who: true, rows: rows.slice(0, 3).map((o) => ({ who: o.who, text: line(o) })), more, closed,
    bare: text + (closed ? sp + closed : ""), text: text + (LANG === "zh" ? "。" : ".") + (closed ? sp + closed : "") };
}
/* 整機啟動框(多帳戶)逐帳戶跑同一支(在各自的視圖上;= 網頁 pfWholeStartAccts):回每個會起來的帳戶的結果陣列;單帳戶、清單還沒帶回 null(呼叫端照整機)。
   all = 框以外的(策略組合表底合計):「不會恢復」的帳戶也算 */
function trWholeEach(r, fn, all) {
  const ta = r && r.trade_accounts;
  if (!trMulti(r) || !Array.isArray(ta) || !ta.length) return null;
  return trAcctList(r, (v) => trVenueLabel(v, true)).filter(all ? trWholeStartIn : trWholeGo(r)).map((a) => trLensRun({ id: a.id, name: a.name }, () => fn(trReport()), () => null));
}
// 整機計畫句的金額(多帳戶:會起來的帳戶各自那一欄加總,= 網頁 pfAcctAmountsOf(pfWholeStartAccts()));單帳戶照 trStored
function trWholeAmounts(r) {
  const cols = trWholeEach(r, (x) => Object.assign({}, ((x || {}).config || {}).amounts || {}));
  if (!cols) return trStored();
  const out = {}; cols.forEach((c) => Object.keys(c || {}).forEach((n) => { out[n] = (out[n] || 0) + (Number(c[n]) || 0); }));
  return out;
}
// 補齊單一筆一列、前面帳戶名固定寬(canon confirm-modal › 多帳戶主機;= 網頁 pfCatchRowsNode)
/* 停著時帳戶上的部位少了、Blave 帳本跟著改的那幾檔(halt.book_changes,{venue, symbol, side, from, to, unit, account?};designer close-rows-review §9.5):
   補齊會列出要買幾口,這幾句講為什麼。整台的框 = 整機那份＋各帳戶自己暫停的那份,只列這次會起來的帳戶、前面帶帳戶名(同補齊清單);
   兩份會列到同一筆,照帳戶＋標的＋方向去重(原本那個帳戶的列沒帶 account,它的 id 就是交易所名)。看著一個帳戶的框只列它的。改前改後一樣的不列。
   回 [{ who, sym, from, to, unit }](= 網頁 pfBookChanges) */
function trBookChanges(r) {
  const own = r && r.__acct, list = r && !own && trMulti(r) ? trAcctList(r, (v) => trVenueLabel(v, true)).filter(trWholeGo(r)) : null, seen = new Set(), out = [];
  const add = (halt, id) => (halt && Array.isArray(halt.book_changes) ? halt.book_changes : []).forEach((c) => {
    if (!c || typeof c.symbol !== "string" || !c.symbol || typeof c.from !== "number" || typeof c.to !== "number" || c.from === c.to) return;
    const acct = id || c.account || c.venue, a = list ? list.find((x) => x.id === acct) : null;
    if (list && !a) return;
    const key = acct + "|" + c.symbol + "|" + c.side;
    if (seen.has(key)) return;
    seen.add(key); out.push({ who: a ? a.name : null, sym: c.symbol, from: c.from, to: c.to, unit: c.unit });
  });
  const h = (r || {}).halt;
  if (list) { add(h, null); list.forEach((a) => add(a.halt, a.id)); return out; }
  // 整台停著時,一個帳戶的視圖拿到的是整機那份:只留這個帳戶的
  add(own && h && Array.isArray(h.book_changes) ? { book_changes: h.book_changes.filter((c) => c && (c.account || c.venue) === own) } : h, own || null);
  if (own) add((trAcctList(r).find((a) => a.id === own) || {}).halt, own);
  return out;
}
// 計畫句下面的節點陣列(沒有就空):一檔一列,最多三列,其餘「和另外 N 檔」
function trBookChangeLines(r) {
  const rows = trBookChanges(r); if (!rows.length) return [];
  const box = trEl("span", "cf-ords");
  rows.slice(0, 3).forEach((x) => {
    const key = trCanonSym(x.sym), base = key.replace(/@spot$/i, ""), spec = trTxfSpec(base);
    const amt = (v) => (x.unit === "lots" ? v.toLocaleString("en-US") + " " + t(trLotsKey(v, "tr.lotsUnit", "tr.lotUnit")) : trQtyFmt(v) + " " + trShortSym(base));
    const line = trEl("span", "cf-ord"); if (x.who) { const who = trEl("span", "who", x.who); who.title = x.who; line.appendChild(who); }
    // 「從 5 口改成 0 口」:兩邊都是漢字的那格空格拿掉
    line.appendChild(trEl("span", "t", t("tr.start.bookChange", { sym: spec ? t(spec.prod) : base, from: amt(x.from), to: amt(x.to) }).replace(/([\u3400-\u9fff]) (?=[\u3400-\u9fff])/g, "$1")));
    box.appendChild(line);
  });
  if (rows.length > 3) box.appendChild(trEl("span", "cf-ord more", t("tr.opt.catchMore", { n: rows.length - 3 })));
  return [box];
}
function trCatchRowsNode(w) {
  const box = trEl("span", "cf-opt-l cf-ords");
  w.rows.forEach((x) => { const line = trEl("span", "cf-ord"), who = trEl("span", "who", x.who); who.title = x.who; line.append(who, trEl("span", "t", x.text)); box.appendChild(line); });
  if (w.more) box.appendChild(trEl("span", "cf-ord more", w.more));
  if (w.closed) box.appendChild(trEl("span", "cf-ord", w.closed));
  return box;
}
// Hyperliquid 的 API 錢包停單,選了那個帳戶時頁首接的那一句
function trHlHaltSay(r, a) { const k = a.venue === "hyperliquid" && trHlHaltKey(r, (a.halt || {}).reason); return k ? t(k) : ""; }
/* 整機啟動框「也會恢復」(canon confirm-modal › 多帳戶主機;= 網頁 pfAlsoResumes):會被整機啟動一起解掉的自動暫停帳戶(trAcctWholeLifts)一列一個,
   帳戶名＋原因短句(可能已成交最先講:一起恢復會再下單;下單程式反覆卡住用事件列那句,舊版留下的剛新增寫「新增後沒啟動過」,其他自動暫停寫「已自動暫停」)。沒有就 null */
const TR_ACCT_AUTO_SRC = ["reconciler", "portfolio", "hang_watch"];   // = 網頁 PF_ACCT_AUTO_SRC
function trAlsoResumes(r) {
  if (!trMulti(r)) return null;
  return trAlsoBox("macct.also", trAcctList(r, (v) => trVenueLabel(v, true)).filter((a) => trAcctWholeLifts(a) && !trHlDead(r, a)), (a) => {
    const src = (a.halt || {}).source;
    return trHaltWhyShort(a.halt || {}) || trHlWhy(r, a) || (src === "account_added" ? t("macct.alsoAdded") : TR_ACCT_AUTO_SRC.indexOf(src) !== -1 ? t("macct.st.auto") : "");
  });
}
function trAlsoBox(label, rows, whyOf) {
  if (!rows.length) return null;
  const box = trEl("div", "acct-also"), ul = trEl("ul", "acct-also-rows");
  box.appendChild(trEl("span", "gl", t(label)));
  rows.forEach((a) => {
    const li = trEl("li", ""), nm = trEl("span", "nm", a.name), why = whyOf(a); nm.title = a.name; li.appendChild(nm);
    if (why) li.appendChild(trEl("span", "why", why));
    ul.appendChild(li);
  });
  box.appendChild(ul);
  return box;
}
/* 「也會恢復」下面接「不會恢復」(trWholeStay,寫錢包原因);都沒有就 null。有「不會恢復」才連用戶自己暫停的一起列(照帳戶表的順序):
   跟著整台停的那幾列也寫「已暫停」,漏了會以為它跟著起來(R7.7) */
function trAlsoNode(r) {
  const stay = trWholeStay(r).map((a) => a.id), rows = stay.length ? trAcctList(r, (v) => trVenueLabel(v, true)).filter((a) => stay.indexOf(a.id) >= 0 || trAcctUserPaused(a)) : [];
  const l = [trAlsoResumes(r), trAlsoBox("macct.alsoNot", rows, (a) => (stay.indexOf(a.id) >= 0 ? trHlWhy(r, a) : t("macct.alsoUser")))].filter(Boolean);
  if (l.length < 2) return l[0] || null;
  const f = document.createDocumentFragment(); f.append(...l); return f;
}
/* 按下時的單跟框裡寫的算不算同一份(spec §1.5;稽核 0158 B3):同一組「方向＋標的」,而且每筆的數量照畫面上的精度(口數、股數、金額取整)完全相同。
   只放過捨入雜訊(1,200.3 與 1,199.8 都寫 1,200);畫面上的數字只要不同就算變了——真錢的確認不能讓用戶同意 X、送出 X×1.04。
   不比整句(股名晚到時字會不同)。兩邊都是 null(不知道)算同一份;一邊 null 不算 */
function trCatchSame(a, b) {
  if (!a || !b) return !a && !b;
  const A = (a.items || []).slice().sort((x, y) => (x.k < y.k ? -1 : 1)), B = (b.items || []).slice().sort((x, y) => (x.k < y.k ? -1 : 1));
  return A.length === B.length && A.every((x, i) => x.k === B[i].k && x.exact === B[i].exact && Math.round(x.q) === Math.round(B[i].q));
}
/* 部位資料夠新(spec 0158-catchup-intro §1.3 ②):資料時間 = 對帳快照與帳戶讀取取較新的(同 trBook),不超過 TR_STALE_MS */
function trBookFresh(r, nowMs) {
  const a = r && r.last_reconcile ? trMs(r.last_reconcile.ts) : null, b = r && r.account ? trMs(r.account.read_at) : null;
  const at = Math.max(a == null ? -Infinity : a, b == null ? -Infinity : b);
  return isFinite(at) && (nowMs == null ? Date.now() : nowMs) - at <= TR_STALE_MS;
}

/* 選「等新訊號」會一直開著的部位(Wei 10-17):帳上有 Blave 的部位、策略的目標已經比它小(平倉、減碼、翻向)。
   resume_wait 把每條有金額策略的現在訊號記成基準,它的標的兩邊都不動,直到訊號方向再變——暫停中已經想平的部位就一直開著。
   標的範圍照機器端的 gate:有金額的策略碰到的每個標的(投資組合權重 0 的成分也算);還沒算出訊號的不算;差額過門檻的才算(同 trCatchPlan)。回幾檔 */
function trWaitStranded(r) {
  if (!trHasAccount(r) || trPosUnread(r) || trCfBookBad(r)) return 0;
  const stored = trStored() || {}, st2 = poPartStates(stored, r.states || {}), contracts = trContracts();
  const target = trClientTargets(stored, st2, contracts), bk = trBook(r, target), gates = ((bk.last || {}).gates) || {};
  const keys = new Set(), notYet = new Set(), names = {}, add = (k, n) => { keys.add(k); (names[k] = names[k] || []).push(n); };
  Object.keys(stored).forEach((n) => {
    const s = st2[n], paperTw = trPaperOf(n);
    if (!(Number(stored[n]) > 0) || !s) return;
    if (s.weights && typeof s.weights === "object") { Object.keys(s.weights).forEach((sym) => add(trCanonSym(sym) + (s.market === "spot" || trTwCash(sym, paperTw) ? "@spot" : ""), n)); return; }
    if (!s.symbol) return;
    const sym = trCanonSym(trEffSym(n, s.symbol, contracts)), k = sym + (s.market === "spot" || trTwCash(sym, paperTw) ? "@spot" : "");
    add(k, n); if (s.notYet === true) notYet.add(k);
  });
  let n = 0;
  keys.forEach((sym) => {
    const as = bk.mine[sym] || 0;
    if (!as || notYet.has(sym) || !trSymTraded(r, sym, names[sym]) || trUsNoAuto(r, sym, names[sym])) return;
    const spec = trTxfSpec(trCapitalCanon(sym.replace(/@spot$/, ""))), raw = target[sym] || 0, ts = spec ? trLotsTarget(raw).lots : raw, d = ts - as;
    if (!(ts * as < 0 || Math.abs(ts) < Math.abs(as))) return;
    const gs = spec ? null : trGateSide(gates[sym], ts, as);
    if (spec ? !Math.round(Math.abs(d)) : Math.abs(d) < (gs ? gs.usd : 10)) return;
    n++;
  });
  return n;
}

/* ── 分頁 ───────────────────────────────────────────── */
function trSetTab(tab, focus) {
  TR.tab = tab; TR.landed = true;
  trackFeature(TR_TAB_FEATURE[tab]);   // 每次都記:進到這一頁的落點、人切分頁、切視角後同步都是「這個分頁在他眼前」;api 每日去重,多記無妨
  // 離開總覽:出入金的小框收掉(它掛在 body 上);回來那一次重畫把「更多指標」、出入金表的展開與選中收掉(只活在這一趟;spec C-14、D-3.1)
  if (tab !== "over") { TR.ov.away = true; if (typeof trFlPopOpen === "function" && trFlPopOpen()) trFlPopClose(true, true); }
  if (tab !== "pos" && TR.netOpen) TR.netOpen.clear();   // 部位表的拆解展開只活在這一趟
  $("tr-tabs").querySelectorAll(".main-tab").forEach((b) => {
    const on = b.dataset.tab === tab;
    b.setAttribute("aria-selected", on ? "true" : "false"); b.tabIndex = on ? 0 : -1;
    if (on && focus) b.focus();
  });
  TR_TABS.forEach((k) => { $("tr-" + k).hidden = k !== tab; });
  trPaintHead();   // 部位上霧時頁首那顆導引鈕收起、狀態行空著(spec-autotrade-empty §3):頁首跟著分頁換
  trPaintTab();
}
function trPaint() {
  trUbTick();
  trStartReadRefresh();
  if (!envPaint()) return;                         // 雲端沒有主機可看(沒主機 / 未登入 / 啟動中 / 讀不到):中欄是空態,這一頁不畫
  trPaintHead();
  if (!TR.open) return;
  if (TR.view === "po") { poPaint(); return; }   // 策略組合頁(portfolio.js):不看 noaccount,沒連交易所也能設金額
  // unknown(狀態檔這一輪沒寫出來)也走這個版面,但畫的是一段說明、不是 onboard——標題列的暫停鈕還在
  const state = trExecState(TR.st), assumed = TR.env === "cloud" && state === "noaccount" && trCxAssumed(TR.cxSaved, Date.now());
  // 模擬帳戶剛連上、報告還沒帶進來:畫分頁 + 骨架,不畫 onboard(S-1)
  /* 模擬帳戶剛存好、第一份報告還沒到:收掉分頁列(五個分頁在沒有資料時通往五張空畫面),
     內文用 §5 那組 .cx-wait 兩行(做完什麼 + spinner + 在等什麼)。骨架退場:骨架承諾的是「馬上就到,
     形狀先給你」,這裡等的是主機下一班回報,而且填進去那一刻是跳不是補(spec §3-2,設計師收回 §11 的核准) */
  const bare = assumed || state === "noaccount" || state === "loading" || state === "unknown";
  $("tr-tabs").hidden = bare; $("tr-onboard").hidden = !bare;
  if (bare) {
    TR_TABS.forEach((k) => { $("tr-" + k).hidden = true; });
    if (state === "noaccount") TR.landed = false;   // 連上之後重新決定落點(狀態不明只是暫時的,回來要留在原分頁)
    trPaintOnboard(state); return;
  }
  // 落點一律總覽(同網頁):金額在策略組合頁設,部位分頁只列帳戶持倉;手動選過就不再蓋台
  if (!TR.landed || !TR.tab) { trSetTab("over"); return; }
  TR_TABS.forEach((k) => { $("tr-" + k).hidden = k !== TR.tab; });
  const sc = trScopeTabAcct();
  if (sc) trLensRun(sc, trPaintTab, trPaintTab); else trPaintTab();
}
/* 「等主機」那兩行(spec v2 §5 定稿、waiting-states §3 沿用):第 1 行是已經完成的事,
   第 2 行是 16/2 圓環 spinner + 在等誰 / 多久 / 會自己好 / 不用做事。done = 第 1 行那句的 key */
function trWaitTwoLines(done) {
  const box = document.createDocumentFragment();
  box.appendChild(trEl("p", "cx-saved", t(done)));
  const wait = trEl("p", "cx-saved cx-wait"), sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true");
  wait.append(sp, trEl("span", "", t("tr.cloud.cxWaiting")));
  box.appendChild(wait);
  return box;
}
function trPaintTab() {
  if (TR.tab === "over") trPaintOver();
  else if ((TR.tab === "pos" || TR.tab === "assets") && trAllAccts(trReport())) trPaintByAcct(TR.tab);
  else if (TR.tab === "pos") trPaintPos();
  else if (TR.tab === "assets") trPaintAssets();
  else if (TR.tab === "hist") trPaintHist();
  else if (TR.tab === "set") trPaintSet();
}
/* 自動下單沒連帳戶那張卡畫哪一種(spec first-strategy-sidebar §B3;雲端視角同一條:onb-new-cloud-spec,Wei 12-04/12-05,清單是雲端主機回報的那份)。
   只在現行會畫 poFog("connect") 的那個分支裡判:
   清單是空的 → "new"(〔新增策略〕),一有策略就回 "connect";清單還沒到 → "wait",進這一頁起 TR_ONB_WAIT_MS 還沒到就定成 "connect",之後清單才到也不換,
   直到下一次進這一頁或 state 變了(trOnbReset)才重判:不會先出〔連接帳戶〕又跳成〔新增策略〕,讀失敗也不會卡在空白。
   回傳值進 trPaintOnboard 的指紋;到點自己排一次重畫,不等下一輪輪詢 */
const TR_ONB_WAIT_MS = 3000;
const TR_ONB = { pick: null, state: null, env: null, since: 0, timer: null };
function trOnbReset() { if (TR_ONB.timer) clearTimeout(TR_ONB.timer); TR_ONB.pick = null; TR_ONB.state = null; TR_ONB.env = null; TR_ONB.since = 0; TR_ONB.timer = null; }
function trOnbPick(state, saved) {
  if (TR_ONB.state !== state || TR_ONB.env !== TR.env) { trOnbReset(); TR_ONB.state = state; TR_ONB.env = TR.env; }
  if (state !== "noaccount" || saved) return null;
  if (TR_ONB.pick) return TR_ONB.pick;   // 只有逾時退回的那一張是釘住的
  if (TR.listLoaded) return TR.list.length === 0 ? "new" : "connect";   // 清單到了就照現況(§B6:一有策略就回〔連接帳戶〕)
  if (!TR_ONB.since) TR_ONB.since = Date.now();
  if (Date.now() - TR_ONB.since >= TR_ONB_WAIT_MS) return (TR_ONB.pick = "connect");
  const env = TR.env;
  if (!TR_ONB.timer) TR_ONB.timer = setTimeout(() => { TR_ONB.timer = null; if (TR.env === env && TR.open) trPaint(); }, TR_ONB_WAIT_MS - (Date.now() - TR_ONB.since));   // 還在同一個視角才重畫
  return "wait";
}
function trPaintOnboard(state) {
  const box = $("tr-onboard");
  const fails = trFailedIds(trReport());
  const saved = TR.env === "cloud" ? TR.cxSaved : null, savedStale = trCxSavedStale(saved, Date.now());
  const assumed = TR.env === "cloud" && state === "noaccount" && trCxAssumed(saved, Date.now());
  const onb = trOnbPick(state, saved);
  if (!trShould("onboard", box, [state, fails, TR.env, saved && [saved.venue, saved.code, saved.detail], savedStale, TR.env === "cloud" && envCloudKind(TR.st), trNoAccountStopped(trReport()), onb])) return;
  box.textContent = "";
  /* 等主機第一份報告(spec-desktop-waiting-states §3):兩條路同一套——第 1 行講已經完成的事,
     第 2 行圓環 spinner + 在等誰、多久、會自己好、不用做事(§5 定稿的那組字與 .cx-wait,不另寫)。
     標頭已經講了「正在跟你的主機要資料」,所以這裡不再出第二次「載入中…」(§1 規則 4) */
  if (assumed || (state === "loading" && TR.env === "cloud")) { box.appendChild(trWaitTwoLines(assumed ? "tr.cloud.cxSavedPaperDone" : "tr.cloud.machineUp")); return; }
  if (state === "loading") return;   // 等狀態檔:標題下那一行已經講了在等什麼(trLoadingText),內容區不再出第二個「載入中…」
  // 「要停就按暫停下單」只在那顆鈕真的能按的時候才講(下單機不在跑時鈕是 disabled,那句就是假話)
  if (state === "unknown") { box.appendChild(trEl("div", "pf-state", TR.env === "cloud" ? t("env.empty.unreach") : t("tr.unknownBody") + (TR.st && TR.st.alive ? t("tr.unknownStop") : ""))); return; }
  // 還沒連交易所(沒有在等回報):Setup fog,示意底是總覽(設計 desktop-portfolio-spec §4.6)。
  // 沒有交易所的重開停止(B0)也走這裡:設計簡化複看 §1 要它跟沒連接交易所同一個樣子,連好後按啟動下單 resume 會清掉重開停住
  if (!saved) {
    if (onb === "wait") box.appendChild(trEl("div", "pf-state", trLoadingText()));   // 清單還沒到:一行等待字,不上霧(canon:等待中不出霧)
    else box.appendChild(poFog(onb === "new" ? "onb-new" : "connect"));
    return;
  }
  const cloud = TR.env === "cloud", ob = trEl("div", "pf-onboard");
  // 雲端:只講「還沒接交易所」+「這台電腦連的不會帶過來」(spec-desktop-cloud-writable §6 / §8.4);出口是下面那顆鈕,句子裡不再寫「只能看」
  ob.appendChild(trEl("p", "", t("tr.onboard.cloud") + (LANG === "zh" ? "" : " ") + t("tr.cloud.onboardExtra")));   // 走到這裡一定是雲端(saved 只有雲端有)
  /* 雲端(S5):同一顆「連接交易所」。金鑰送出、主機說寫進去了之後,這裡換成「已存到、等回報」:呼吸點 + 一句,沒有鈕、不倒數;
     權限的結果(沒設白名單、現貨/合約沒開)只在這一態講一次——雲端那把 app 不會重查,之後畫出來就是一份永遠不更新的舊判決 */
  if (saved && savedStale) {
    // 等太久主機還沒回報(沒有這一家、也沒有錯):講清楚,鈕還回來(再連一次是安全的:同一把金鑰再查再寫)。不出紅字——不知道是哪裡慢
    ob.textContent = "";
    ob.appendChild(trEl("p", "", t(saved.venue === PAPER ? "tr.cloud.cxSavedStalePaper" : "tr.cloud.cxSavedStale")));   // 模擬帳戶沒有金鑰,不能講「金鑰已經送出」
    const b = trEl("button", "btn-fill", t("cx.title")); b.type = "button"; b.id = "tr-connect"; b.addEventListener("click", () => cxModalOpen(b)); ob.appendChild(b);
  } else if (saved) {   // 真實交易所(模擬在 trPaint 就走骨架那條)
    // 兩行(v2 §5);這一條只有真實交易所走得到(模擬在上面就被 assumed 接走)
    ob.textContent = "";
    ob.appendChild(trWaitTwoLines("tr.cloud.cxSavedBn"));
    const calm = (text) => { const p = trEl("p", "plan-err is-calm"), m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); p.append(m, trEl("span", "", text)); ob.appendChild(p); };
    if (saved.venue === BINANCE) {
      if (saved.code === "NO_IP_RESTRICT") calm(t("cx.chk.noWhitelistCloud"));
      if (saved.detail && saved.detail.futures === false) calm(t("cx.note.noFutures")); else if (saved.detail && saved.detail.spot === false) calm(t("cx.note.noSpot"));
    }
  } else {
    // B0(沒有交易所的重開停止)也走這裡:頁首沒有鈕,〔連接交易所〕就是主鈕(實心;設計簡化複看 §1)
    const b = trEl("button", "btn-fill", t("cx.title")); b.type = "button"; b.id = "tr-connect"; b.addEventListener("click", () => cxModalOpen(b)); ob.appendChild(b); }
  box.appendChild(ob);
}

/* ── 策略組合 › 配置:策略與金額 + 各商品的總訊號部位(同網頁 renderPosTab;分頁殼與霧在 portfolio.js 的 poPaint)──
   顯示判斷不看 noaccount(設計 desktop-portfolio-spec §3.2):沒連交易所也能設金額,只有清單沒載入、設定讀不到會擋 */
function poPaintCfg() {
  const box = $("po-cfg"), r = trReport() || {};
  if (TR.view !== "po" || box.hidden) return;
  trPoGone();
  const names = trNames(), stored = trBase(), states = poCfgStates(r);
  // 灰字的時間戳滿 24 小時才帶日期:dead 時快照凍住、app 一直開著,沒有別的資料會變——每一筆失敗的時間戳本身進簽章,跨過那一刻才會重畫
  const now = Date.now(), stamps = (Array.isArray(r.order_errors) ? r.order_errors : []).map((e) => e && typeof e === "object" ? [trErrStamp(e.last_at || e.ts, now), trCloseLapsed(e, now)] : null);
  const data = [TR.env, TR.listLoaded, names, TR.list, stored, states, trPoEquity(), trPoUnit(), TR.save, TR.saveErr, r.last_reconcile, r.account, r.self_ledger, r.order_errors, stamps, trExecState(TR.st), trPoFires(), envHeadState(TR.st, now), trSentHere(), trNotAppliedHere(), !!(TR.st && TR.st.alive),
    TR.picked ? [...TR.picked].sort() : null, trCfgUnread(r), trTxfPrice(),   // 報價回來了:口數列的名目、合計、倍數要換上
    r.quote_ccy, r.signals_frozen, trFxView(),   // 分區與「還沒有訊號」;匯率換了,倍數與可用額度要換上
    trContracts(), TR.ct, r.can_switch_contract, (r.last_reconcile || {}).rollovers, r.scheduled, Object.keys(TR.flash || {}), trLoadingText(), trPoVenue(), r.config, trCfgCxDraft(), trPoAcct(r), TR.poGone ? [TR.poGone, $("del-scrim").hidden] : null, trOwnerEp(TR), trPoAcct(r) ? [trPoUnbinding(trPoAcct(r)), trPoUnread(TR, r)] : null, TR_TWN.v];   // trCfgCxDraft:儲存列主鈕〔連接帳戶〕↔〔儲存〕;TR_TWN.v:台股名字表拿到了   // 合約下拉、換倉中、呼吸點;綁哪家與已存金額(「去啟動」那一列)
  if (!trShould("cfg", box, data)) return;
  const refocus = trPosFocusOf(box);
  box.textContent = "";
  // 「選擇策略」三個分支都在(後兩個停用):鈕不在不在之間跳,位置穩定(picker §2)
  if (!TR.listLoaded || !trReport()) {
    // 策略清單還沒回來(或讀失敗):不畫金額表、更不畫儲存列——「清單是空的」在這時候不是事實,不能邀請人把策略移出組合
    box.appendChild(poCfgSec());
    box.appendChild(trEl("div", "pf-state", trLoadingText()));   // 策略組合頁頁首沒有狀態行:等什麼寫在這裡(只此一處)
  } else if (stored === null) {
    // 主機讀不到設定檔:金額不畫(畫 0 是假話)、不給存,下一份報告讀到就自己恢復
    box.appendChild(poCfgSec());
    box.appendChild(trEl("div", "pf-state", t("tr.cfgNull")));
  } else if (!names.length && !trPickDirty(TR.picked, stored, trPickKeep(TR.env, TR.picked, stored, trListNames())) && !Object.keys(TR.bad).length) {
    // Setup fog(canon › Components › Setup fog);草稿把策略都取消勾選、等著儲存時不上霧(儲存列是唯一的出口)
    box.appendChild(poFog(TR.list.some((x) => x.hasBacktest) ? "pick" : "po-new"));
  } else {
    box.appendChild(trAmountTable(names, stored, states));
    box.appendChild(poSigTable(r, stored, states, "cfg"));
  }
  trPosFocusBack(box, refocus, $("po-h"));
}
/* 策略組合 › 配置才用:投資組合還沒有實盤權重時,畫機器回報的回測最後一期(r.previews,機器端 portfolio_reporter.typec_previews)。
   自動下單 › 部位不用:對帳器只照實盤的 state.json 下單,拿預覽算差額會畫出一筆不會發生的單 */
function poCfgStates(r) {
  const out = Object.assign({}, r.states || {}), pv = r.previews;
  if (pv && typeof pv === "object") Object.keys(pv).forEach((n) => { const p = pv[n], cur = out[n];
    if (cur && cur.weights && typeof cur.weights === "object") return;
    if (p && p.weights && typeof p.weights === "object" && !Array.isArray(p.weights)) out[n] = p; });
  return out;
}
/* ── 自動下單 › 部位:唯讀的策略組合配置對照帳上(設計 autotrade-bridge-mockup A 案;同網頁 buildPositionsSection → buildSigTargets("trade"))──
   讀機器回報的已存配置(不是策略組合頁上未儲存的修改):按下啟動會照的就是這一份 */
function trPaintPos(peek) {
  const box = $("tr-pos"), r = trReport() || {}, now = Date.now(), fog = trZNow(envHeadState(TR.st, now)).fog;
  const errs = Array.isArray(r.order_errors) ? r.order_errors : [];
  if (errs.some(trCloseSelf)) trCloseEvLoad();
  const stamps = errs.map((e) => e && typeof e === "object" ? [trErrStamp(e.last_at || e.ts, now), trCloseLapsed(e, now), trUnxMode(r, e), trCloseRowGone(e)] : null);
  const data = [TR.env, TR.list, r.account, r.last_reconcile, r.self_ledger, r.config, r.states, r.order_errors, stamps, r.quote_ccy, r.signals_frozen, r.can_trade_portfolio,
    trEquity(), trUnit(), trTxfPrice(), trFxView(), trExecState(TR.st), envHeadState(TR.st, now), TR.startAt || 0, !!TR.noAmtLink, !!TR.zBridge, fog, TR_TWN.v];
  if (peek) return { data, fog };   // 全部帳戶:逐帳戶要指紋,不畫
  if (!trShould("pos", box, data)) return;
  const refocus = trPosFocusOf(box);
  box.textContent = "";
  // 還沒選策略(或沒有能勾的):部位是唯一真的空著的一格,上霧＋卡(spec-autotrade-empty §4);選了、金額 0 照畫表
  if (fog) box.appendChild(poFog(fog === "pick" ? "pos-pick" : fog === "draft" ? "pos-draft" : "pos-new", fog));
  else box.appendChild(poSigTable(r, trStored() || {}, r.states || {}, "trade"));
  trPosFocusBack(box, refocus, $("tr-tab-pos"));
}
/* ── 全部帳戶 › 部位、資產:照帳戶分組、併成一張表(spec desktop-multi-account §3;= 網頁 pfGroupedByAcct、pfGroupMerge)──
   每個帳戶在自己的視圖(trAcctLens)上跑單帳戶那一套,同一個標的兩個帳戶都有就各列一次。組標題一列:圖、名字、交易所、狀態,小計在右邊;
   表頭與區段標籤只有一份,表外的句子接在那一組底下。霧不進組:別組有內容時只留組標題,全部都沒內容才整頁一層。
   讀不到的帳戶組標題照留、講原因,數字「—」、整組退一階 */
function trPaintByAcct(kind) {
  const r = trReport(), pos = kind === "pos", box = $("tr-" + kind), peek = () => (pos ? trPaintPos(true) : trPaintAssets(true));
  const whole = pos ? trZNow(envHeadState(TR.st, Date.now())).fog : null, list = trAcctList(r, (v) => trVenueLabel(v, true)).map((a) => {
    const v = trAcctRowView(TR.st, a), bad = trAcctReadBad(r, a);
    const st = v.dot === "red" ? v.word : !bad ? null : TR_ACCT_WAIT.indexOf(v.word) >= 0 ? v.word : "fail";   // 自己停著又讀不到:原因也要寫
    return Object.assign({ a, bad, st }, trLensRun({ id: a.id }, peek));
  });
  if (!trShould(kind, box, ["by-acct", whole, list.map((g) => [g.a.id, g.a.name, g.a.venue, g.bad, g.st, g.data])])) return;
  const refocus = trPosFocusOf(box); box.textContent = "";
  list.forEach((g) => { g.zones = []; g.kids = trLensRun({ id: g.a.id }, () => { const x = trReport(), f = document.createDocumentFragment();
    if (!pos) trAssetsInto(f, x, trVenueIds(x)); else if (!g.fog) f.appendChild(poSigTable(x, trStored() || {}, x.states || {}, "trade", g.zones));
    return [...f.children]; }); });
  if (pos && !list.some((g) => g.kids.length)) {
    const fog = whole || ["draft", "pick"].find((k) => list.some((g) => g.fog === k)) || (list.find((g) => g.fog) || {}).fog;
    if (fog) { box.appendChild(poFog(fog === "pick" || fog === "draft" ? "pos-" + fog : "pos-new", fog)); trPosFocusBack(box, refocus, $("tr-tab-pos")); return; }
  }
  const is = (c) => (n) => n.classList.contains(c), sec = pos ? list.map((g) => g.kids.find(is("pf-sec"))).find(Boolean) : trSec(trEl("span", "label", t("tr.account")));
  list.forEach((g) => {
    const kids = g.kids.filter((n) => !is("pf-sec")(n)), from = kids.find(is(pos ? "po-foot" : "pf-acct")), sum = from ? from.querySelector(pos ? ".po-tot" : ".amt") : pos ? null : trEl("span", "amt");
    if (!from && sum) sum.append(trEl("span", "lbl", t("tr.equity")), "—");   // 還沒有讀數的帳戶
    const h = trEl("div", "acct-grp-h"), nm = trEl("span", "nm", g.a.name), ven = trAcctVenShown(g.a); nm.title = g.a.name;
    h.append(trAcctLogo(g.a.venue), nm); if (ven) h.appendChild(trEl("span", "sub", ven)); if (g.st) h.appendChild(trEl("span", "st", trAcctWord(g.st)));
    if (sum) { const w = trEl("span", "pf-total sum"); w.appendChild(sum); h.appendChild(w); }   // .pf-total:並列、倍數與它的泡照表底那一套
    const scroll = kids.find(is("pf-scroll")), at = scroll ? kids.indexOf(scroll) : kids.length, rest = (n) => n !== scroll && (n !== from || (pos && n.children.length > 0));
    // 兩組同一個標的的〔請 agent 查原因〕、倍數鈕:重畫後焦點、開著的泡要還給同一組的那一顆
    kids.forEach((n) => n.querySelectorAll("[data-fk]").forEach((b) => { b.dataset.fk += "@" + g.a.id; if (b.classList.contains("mult")) b.classList.toggle("is-on", TR_MULT_TIP.open && !TR_MULT_TIP.muted && TR_MULT_TIP.fk === b.dataset.fk); }));
    Object.assign(g, { h, pre: kids.slice(0, at).filter(rest), post: kids.slice(at).filter(rest), tbl: scroll ? scroll.querySelector(".pf-tbl") : null });
  });
  if (sec) box.appendChild(sec);
  const host = list.find((g) => g.tbl);
  if (!host) list.forEach((g) => { const b = trEl("div", "acct-grp" + (g.bad ? " is-stale" : "")); b.append(g.h, ...g.pre, ...g.post); box.appendChild(b); });
  else {
    // 單位每組都一樣就留在欄頭,不一樣就寫在各組自己那一列(同一張表裡多個計價區的寫法)
    const cols = pos ? 4 : 3, units = pos ? list.filter((g) => g.tbl && g.zones.length).map((g) => (g.zones.length === 1 ? trZoneUnit(g.zones[0]) : "")) : [], one = units.length > 0 && units.every((u) => u && u === units[0]);
    const tbl = trEl("table", host.tbl.className + " acct-grp-tbl"), scroll = trEl("div", "pf-scroll");
    const vens = list.map((g) => trVenueLabel(g.a.venue, true)).filter((x, i, l) => x && l.indexOf(x) === i).join(LANG === "zh" ? "、" : ", ");
    const head = host.tbl.children[0];   // 表頭用第一組的那一列;單位與帳上的說明改成講全部
    if (pos) { const th = head.children[0].children, label = t("tr.col.target"); th[1].textContent = one ? t("tr.colUnit", { label, unit: units[0] }) : label; th[2].children[0].title = t("po.actualTip", { venue: vens }); }
    tbl.appendChild(head);
    const span = (n, cls) => { const row = trEl("tr", cls), td = trEl("td"); td.colSpan = cols; td.appendChild(n); row.appendChild(td); return row; };
    list.forEach((g) => {
      const own = g.tbl ? [...g.tbl.children].filter((n) => n.tagName === "TBODY") : [], bodies = own.length ? own : [document.createElement("tbody")], first = bodies[0], top = first.firstChild;
      const lead = [span(g.h, "acct-grp-row"), ...g.pre.map((n) => span(n, "acct-grp-extra"))];
      if (pos && !one && g.zones.length === 1) { const z = g.zones[0], row = span(document.createTextNode(trZoneLabel(z)), "grp"); row.firstChild.className = "grp-l" + (z === TR_ZONE_LOTS || z === TR_ZONE_UNKNOWN ? " cjk" : ""); lead.push(row); }
      lead.forEach((n) => first.insertBefore(n, top));
      g.post.forEach((n) => bodies[bodies.length - 1].appendChild(span(n, "acct-grp-extra")));
      bodies.forEach((b) => { if (g.bad) b.classList.add("is-stale"); tbl.appendChild(b); });
    });
    scroll.appendChild(tbl); box.appendChild(scroll);
  }
  trPosFocusBack(box, refocus, $("tr-tab-" + kind));
}
/* 「選擇策略」現在開不開得了(picker §2):儲存生命週期中不開(存好了還在等主機回報對上時,底稿是上一份回報,
   這時送出去會把在路上的新金額整包蓋掉)、讀不到設定不開、清單沒載入不開、雲端讀不到新狀態不開(同儲存鈕的 stale) */
function trPickOff() {
  const cloud = TR.env === "cloud";
  return TR.save === "saving" || (cloud && TR.save === "sent") || !TR.listLoaded || trStored() === null || trCfgUnread(trReport()) || (cloud && !(TR.st && TR.st.alive));
}
function trPickBtn() {
  const acts = trEl("div", "pf-acts"), b = trEl("button", "pf-act", t("tr.pick")); b.type = "button"; b.id = "tr-pick"; b.dataset.fk = "pick";
  b.disabled = trPickOff();
  b.addEventListener("click", () => psOpen(b));
  acts.appendChild(b); return acts;
}
/* 這一列是不是台指期口數列:標的看主機回報的 states,沒有就看清單(同金額表那一格的 sym) */
function trRowTxf(n) { const st = ((trReport() || {}).states || {})[n] || {}, x = TR.list.find((y) => y.name === n) || {}, s = trCtPend() ? trCtStored(n) : null; return s ? trTxfSpec(s) : trTxfSpec(trEffSym(n, st.symbol || x.symbol, trContracts())); }
function trRowIsLot(n) { return !!trRowTxf(n); }
/* 台指期換執行合約(契約 txf-contract-switch;同網頁 pfCtStored / pfCt / pfCtGate)。存著的生效合約:主機回報 config.contracts 蓋過策略的 SYMBOL;
   不是台指期 = null。trCt = 這一頁待存的那一個(下拉剛選的、雲端送出還沒對上的),沒有就是存著的 */
/* 「存著的」合約要跟「存著的」口數(trBase)出自同一份快照:雲端存完、報告還沒對上時 trBase 是送出的那一份(新合約的口數),
   合約也要讀送出的那一份(ct.sent),不然換算基準 = 新合約口數 × 舊合約點值,第一步會送出放大的口數(稽核 P0-1)。
   不認 R1(同網頁 pfCtStored;runtime 沒覆寫時 TXFR1 也不是口數列) */
function trCtPend() { return TR.env === "cloud" && !!TR.sent; }
function trCtStored(n) {
  const st = ((trReport() || {}).states || {})[n] || {}, x = TR.list.find((y) => y.name === n) || {};
  const sym = String(x.symbol || st.symbol || "").trim().toUpperCase();
  if (!trTxfSpec(sym) || x.portfolio === true) return null;
  const sent = trCtPend() && TR.ct && TR.ct.sent ? TR.ct.sent[n] : null;
  if (typeof sent === "string" && trTxfSpec(sent)) return sent;
  const c = (trContracts() || {})[n];
  return typeof c === "string" && trTxfSpec(c) ? c : sym;
}
function trCt(n) { const s = trCtStored(n); if (!s) return null; const e = TR.ct && TR.ct.edits ? TR.ct.edits[n] : null; return e && trTxfSpec(e) ? e : s; }
// 畫下拉 = 機器回報 can_switch_contract === true(下單停著、對帳器沒在跑也可能是 true;只看這一欄,契約 §7)。其餘一律純文字
function trCtGate(n) { return !!trCtStored(n) && !trCtPend() && (trReport() || {}).can_switch_contract === true; }   // 雲端存完待對上期間純文字(稽核 P0-1 第二道)
// 這一列「新」那一側的每點價值與商品名(金額表、確認框的新值、口數換算);總訊號部位與確認框的「原」讀 trRowTxf
function trRowTxfNew(n) { const c = trCtStored(n) ? trCt(n) : null; return c ? trTxfSpec(c) : trRowTxf(n); }
function trCtDirty(names) { const ed = (TR.ct && TR.ct.edits) || {}; return names.some((n) => { const s = trCtStored(n); return !!s && !!ed[n] && ed[n] !== s; }); }
// 換合約 = 待存:口數照基準(口數 × 每點價值)換算寫進 edits,切回存著的合約且口數回到原值就不算改動(同網頁 pfCtPick)
function trCtPick(n, root) {
  const cur = trCt(n), sp = trTxfSpec(root);
  if (!cur || !sp || root === cur || trCtPend()) return;
  const stored = (trBase() || {})[n] || 0, lots = TR.edits[n] != null ? TR.edits[n] : stored;
  /* 換算基準 = 用戶原本的名目價值(口數 × 每點價值),存檔後也留著:連續來回切換不拿取整後的口數再換回去、不累積誤差。
     基準跟手上這個合約的口數對不上了(別處改過口數)就重算 */
  if (TR.ct.basis[n] == null || trCtConv(TR.ct.basis[n], TR_TXF_SPECS[cur].cv) !== lots) TR.ct.basis[n] = lots * TR_TXF_SPECS[cur].cv;
  const nx = trCtConv(TR.ct.basis[n], sp.cv);
  if (root === trCtStored(n)) delete TR.ct.edits[n]; else TR.ct.edits[n] = root;
  if (nx === stored) delete TR.edits[n]; else TR.edits[n] = nx;
  delete TR.bad[n]; if (TR.raw) delete TR.raw[n];
  if (TR.save === "failed" || TR.save === "saved") { TR.save = TR.sent && TR.env === "cloud" ? "sent" : null; TR.saveErr = null; }
  delete TR.reqIds.amounts;
  trackFeature("contract_switch");
  TR.sig.cfg = null; poPaintCfg(); ctFocus("cfg", n);
}
// 金額表選單每個合約後面寫的口數(同 trCtPick 的換算)
function trCtLotsFor(n) {
  return (root) => { const cur = trCt(n), lots = TR.edits[n] != null ? TR.edits[n] : (trBase() || {})[n] || 0;
    const b0 = TR.ct.basis[n], basis = b0 != null && trCtConv(b0, TR_TXF_SPECS[cur].cv) === lots ? b0 : lots * TR_TXF_SPECS[cur].cv; return trCtConv(basis, TR_TXF_SPECS[root].cv); };
}
// 這次要送的 contracts:機器回報能換、而且有合約真的變了才帶;帶就帶整份(每支台指期成員的生效合約)
function trCtPayload(names) {
  if ((trReport() || {}).can_switch_contract !== true) return null;
  const out = {}; let ch = false;
  names.forEach((n) => { const s = trCtStored(n); if (!s) return; out[n] = trCt(n); if (out[n] !== s) ch = true; });
  return ch ? out : null;
}
// 換倉中(機器回報 last_reconcile.rollovers):標的旁一個小標,原因放 title(卡住時用戶唯一看得到的線索)
function trCtRollTag(n) {
  const list = ((trReport() || {}).last_reconcile || {}).rollovers, r = Array.isArray(list) ? list.find((x) => x && x.strategy === n) : null;
  if (!r) return null;
  const prod = (c) => { const sp = trTxfSpec(c); return sp ? t(sp.prod) : "—"; };
  const why = { closing: "ct.rollClosing", waiting_gate: "ct.rollGate", waiting_pending: "ct.rollPending", halted: "ct.rollHalted" }[r.state];
  const tag = trEl("span", "ct-roll", t("ct.rolling"));
  if (why) { const w = t(why, { from: prod(r.from), to: prod(r.to) }); tag.title = w; tag.setAttribute("aria-label", t("ct.rolling") + " — " + w); }
  return tag;
}
/* 依計價分區(units spec §9)的資料:回報頂層 quote_ccy 與 signals_frozen(舊 runtime 沒有這兩欄 = 照尾碼推、沒有 pending) */
function trQuoteMap() { const q = (trReport() || {}).quote_ccy; return q && typeof q === "object" && !Array.isArray(q) ? q : null; }
// 沒連交易所而舊的下單程式還活著時訊號凍住:之後才勾的策略完全沒有 state.json,畫「還沒有訊號」,不畫成 0
/* 「等下次執行」在這兩種情況是假話,改講「主機版本較舊，更新後才會算」(同網頁 pfHostOld,Wei 10-14):訊號被凍住(signals_frozen),
   或主機的 lib 不會算投資組合(can_trade_portfolio 不是 true;缺席 = 更舊的 runtime) */
function trHostOld() { const r = trReport() || {}; return !!(r.signals_frozen && typeof r.signals_frozen === "object") || r.can_trade_portfolio !== true; }
function trNoSignalYet(n) { const f = (trReport() || {}).signals_frozen; return !!f && typeof f === "object" && Array.isArray(f.pending) && f.pending.indexOf(n) >= 0; }
/* 推不出區、也還沒有成分的列(剛勾進、還沒存也還沒跑過的投資組合:回報沒有它的 quote_ccy)退回策略本身的市場。
   先看 runtime strategy_market(本機在 strategy_kinds;雲端讀 /oauth/desktop/cloud/state 的 strategies_summary[].market,同網頁 stratMarket——
   api 從策略索引的 summary 帶出來(651fb09e),機器 runtime 要會回報 market(11593e0 起)才有;"mixed" 就是未定),沒有才看清單的 twdAll——UNIVERSE 每一檔都是台股才算(twd 是「有一檔台股」,
   混了加密的也是 true,不能拿來當幣別;稽核 S2)。只認台股 → TWD,同網頁 pfRowUnit;加密的幣別要看成分,不拿帳戶幣猜(§9.2) */
function trZoneOf(n) {
  const r = trReport() || {}, st = (r.states || {})[n] || {}, x = TR.list.find((y) => y.name === n) || {}, tc = trTypeC(st, n);
  const z = trRowZone(n, st.symbol || x.symbol, tc, x.portfolio === true, trQuoteMap());
  if (z !== TR_ZONE_UNKNOWN) return z;
  const mk = trSrcMarket(r, n);
  // 美股(同 trSymZone):成分是 AMZN 這種沒有尾碼的代號,有成分也推不出,市場說 us_stock 就是 USD
  if (mk === "us_stock") return "USD";
  if (tc && tc.keys.length) return z;
  return (mk ? mk === "tw_stock" : x.twdAll === true) ? TR_TXF_CCY : z;
}
// 幣別未定的原因:全是還沒回報的投資組合 = 跑過一次、算出成分就知道;單一標的(BTCUSD 這種)或跑過還未定 = 混了幣別或看不出計價,再跑也不會變
function trUnknownWhyKey(ns, states) { return ns.some((n) => (states && states[n]) || !(TR.list.find((y) => y.name === n) || {}).portfolio) ? "tr.ccyMixed" : "tr.ccyAfterRun"; }
function trUnknownWhy(ns, states) { return t(trUnknownWhyKey(ns, states)); }
function trZoneLabel(z) { return z === TR_ZONE_LOTS ? t("tr.grpLots") : z === TR_ZONE_UNKNOWN ? t("tr.grpUnknown") : z; }
// 整表只有一區時寫在欄頭的單位:口數區寫「口」,未定區不寫
function trZoneUnit(z) { return z === TR_ZONE_LOTS ? t("tr.lotsUnit") : z === TR_ZONE_UNKNOWN ? null : z; }
/* 匯率與顯示幣別是 api 的信封欄位(不依交易所):兩個視角都讀雲端那一份。沒登入 / 還沒讀到 = 沒有匯率(合計不讀匯率,倍數與換算才要) */
function trFxView() {
  const c = typeof TR_BAGS !== "undefined" && TR_BAGS.cloud.st ? TR_BAGS.cloud.st.cloud : null;
  const fx = c && c.fx_rates && typeof c.fx_rates === "object" ? c.fx_rates : null, base = c && typeof c.currency === "string" && c.currency ? c.currency.toUpperCase() : "USD";
  const ls = typeof localStorage !== "undefined" ? localStorage : null;
  if (fx) {
    // 記住這一份(換了才寫):登入失效時的退路
    const sig = JSON.stringify([fx, base]);
    if (trFxView.last !== sig) { trFxView.last = sig; try { if (ls) ls.setItem("ws_fx_cache", JSON.stringify({ fx, base, at: Date.now() })); } catch (_) { /* noop */ } }
    return { fx, base };
  }
  /* 退路(Mac e2e 10-14):登入失效／沒連上時雲端那份沒有匯率,台指期口數換算整個停擺。用上次拿到的那一份(這台電腦 localStorage),
     標 cached = 拿到的時間——數字是 ≈ 的換算,畫面要講是哪一天的匯率;一次都沒拿過才是 null */
  let k = null;
  try { k = ls ? JSON.parse(ls.getItem("ws_fx_cache") || "null") : null; } catch (_) { k = null; }
  // 超過 30 天不用(USD/TWD 一年可能漂 5–10%,台指期口數會差):回到「沒有匯率」,原因另講(稽核 r4 P2);7 天以上確認框提醒日期
  if (k && k.fx && typeof k.fx === "object" && typeof k.at === "number") {
    if (Date.now() - k.at > 30 * 86400000) return { fx: null, base, expired: k.at };
    return { fx: k.fx, base: typeof k.base === "string" ? k.base : "USD", cached: k.at };
  }
  return { fx: null, base };
}
/* 金額表、部位表底與啟動框共用的分區合計與淨值倍數(分母是畫面上那一份淨值);acctZone 只給區的排序用。
   go(選填)= trOrderAmounts 的結果:合計的段只加會下單的列;小計(zones)與淨值倍數照舊吃 amounts 全部列 */
function trZoneSum(amounts, eq, money, go, at) {   // at = { vid, unit }:金額表給策略組合看的那個帳戶(分類表 B);沒給 = 這一刻的帳戶(啟動框在帳戶視圖裡、部位表底)
  const fv = trFxView(), vid = at ? at.vid : trVenueId(), acct = at ? at.unit : trUnit(), mf = money || trRowMoney, mo = {};
  const mult = trEquityMult(amounts, trZoneOf, mf, vid, acct, eq, fv.fx, trPaperTwOk(), mo);
  /* 倍數那一段的字:綁了交易所但淨值還沒讀到、或分子要換匯而匯率缺,寫「淨值 —」(不寫 0.00×);
     沒綁、或這個帳戶不交易這些列,整段不出 */
  const multText = mult != null ? t("tr.equityMult", { x: trMultFmt(mult) }) : vid && (!(typeof eq === "number" && isFinite(eq) && eq > 0) || mo.fxMiss) ? t("tr.equityMultNa") : "";
  const sort = (ks) => trZoneOrder(ks, vid, trMultZone(vid, acct, ks)), zt = trZoneTotals(amounts, trZoneOf, mf, sort);
  return { zones: zt.zones, order: zt.order, total: go ? trZoneTotals(go, trZoneOf, mf, sort).total : zt.total, mult, multText,
    acctZone: trMultZone(vid, acct, Object.keys(amounts).map(trZoneOf)) };
}
/* 合計的數字(§4.3,同網頁 pfPaintSegs):段與段之間一個「+」(屬於後一段、跟著它折行),一段(≈、數字、代碼)不斷行;約數取整到元。
   算不出來「—」,一段都沒有「0」(不帶代碼)。回裝段的那一格 */
function trPaintSegs(node, tt) {
  const tot = trEl("span", "tot");
  if (tt.missing || !tt.segs.length) tot.appendChild(trEl("span", "n", tt.missing ? "—" : "0"));
  else tt.segs.forEach((x, i) => {
    const sg = trEl("span", "sg"), n = trEl("span", "n", (x.approx ? "≈ " : "") + trFmt(x.approx ? Math.round(x.v) : x.v));
    if (i) sg.appendChild(trEl("span", "pl", "+"));
    if (x.ccy) n.appendChild(trEl("span", "ccy", x.ccy));
    sg.appendChild(n); tot.appendChild(sg);
  });
  node.appendChild(tot);
  return tot;
}
// 這一列的錢:口數列換成參考金額(沒有報價 = null),其他照原值
function trRowMoney(n, v) { const sp = trRowTxfNew(n); return sp ? trTxfRefMoney(sp, v, trTxfPrice()) : v; }
function trRowMoneyStored(n, v) { const sp = trRowTxf(n); return sp ? trTxfRefMoney(sp, v, trTxfPrice()) : v; }
/* 金額表畫到口數列時叫(同網頁 renderPosTab 裡的 loadTxfQuote):報價過期才在背景問主行程。
   問不到不清掉手上那一份;失敗後 60 秒再問(同主行程的退避),合計與目標部位在沒有報價時照網頁畫「—」 */
function trTxfWant(now) {
  const t0 = now == null ? Date.now() : now;
  if (TR_TXF.busy || t0 - TR_TXF.at < (TR_TXF.price == null ? TR_TXF_RETRY_MS : TR_TXF_MS)) return false;
  if (typeof window === "undefined" || !window.blave || typeof window.blave.txfQuote !== "function") return false;
  TR_TXF.busy = true;
  Promise.resolve(window.blave.txfQuote()).then((p) => { if (typeof p === "number" && isFinite(p) && p > 0) TR_TXF.price = p; })
    .catch(() => {}).finally(() => { TR_TXF.busy = false; TR_TXF.at = Date.now(); });
  return true;
}
/* 台股代號後面的名字(1438 三地開發;0.1.25,同網頁):總訊號部位表(配置與自動下單 › 部位)與「N 支策略」拆解句。
   表在主行程(twnames.js,本機快取一天);每個視窗拿到一份就不再問,拿到時 TR_TWN.v +1 讓兩張表的簽章變、重畫一次。拿不到只顯示代號 */
function trTwNamesWant(now) {
  const t0 = now == null ? Date.now() : now;
  if (TR_TWN.names || TR_TWN.busy || t0 - TR_TWN.at < TR_TWN_RETRY_MS) return false;
  if (typeof window === "undefined" || !window.blave || typeof window.blave.twNames !== "function") return false;
  TR_TWN.busy = true;
  Promise.resolve(window.blave.twNames()).then((m) => { if (m && typeof m === "object" && Object.keys(m).length) { TR_TWN.names = m; TR_TWN.v++; trPaint(); document.querySelectorAll(".bt-sym[data-syms]").forEach((el) => trTwMetaFill(el, el.dataset.syms)); } })
    .catch(() => {}).finally(() => { TR_TWN.busy = false; TR_TWN.at = Date.now(); });
  return true;
}
/* 回測頁首那格標的(report-backtest buildMeta):全是台股才換。一檔「2330 台積電」,多檔同投資組合列的寫法(前三檔名字＋等 N 檔);沒有名字就留代號 */
function trTwMetaFill(el, raw) {
  el.dataset.syms = raw;
  const keys = String(raw).split(/[\s,;|/]+/).filter(Boolean);
  if (!keys.length || !keys.every((k) => TR_TWSTOCK_RE.test(k.toUpperCase())) || !keys.some((k) => trTwName(k))) return;
  const L = trTypeCLabel({ n: 0, keys }, t, trTwName, null);
  el.textContent = keys.length === 1 ? keys[0] + " " + trTwName(keys[0]) : L.text;
  el.classList.remove("mono"); if (keys.length > 1) el.title = L.tip;   // 名字是漢字,不進等寬
}
/* 列的 key(1438@spot / 2330.TW)→ 名字;不是台股、或還沒拿到表 → ""。台指期(TXF…)不是數字代號,不會進來 */
function trTwName(sym) {
  const s = String(sym || "").trim().replace(/@spot$/i, "").toUpperCase();
  if (!TR_TWSTOCK_RE.test(s)) return "";
  TR_TWN.wanted = true; trTwNamesWant();
  return (TR_TWN.names && TR_TWN.names[s.replace(/\.TWO?$/, "")]) || "";
}
/* 券商台股列(沒綁交易所、照著去券商下單):整股單＋零股單 →「2 張 340 股」;不足一張「340 股」;剛好整張「2 張」;不足一股「0 股」 */
function trTwLotsText(lots, odd) {
  const L = Math.abs(lots || 0), O = Math.abs(odd || 0), parts = [];
  if (L) parts.push(t(L === 1 ? "po.twLot" : "po.twLots", { n: trFmt(L) }));
  if (O || !L) parts.push(t(O === 1 ? "po.twShare" : "po.twShares", { n: trFmt(O) }));
  return (lots < 0 || odd < 0 ? "-" : "") + parts.join(" ");
}
/* 代號格裡的名字:截尾(.tw-name 有寬度上限),全名在 title */
function trTwNameEl(sym) {
  const nm = trTwName(sym);
  if (!nm) return null;
  const el = trEl("span", "tw-name", nm); el.title = nm;
  return el;
}
/* 金額表的策略名(spec-0.1.12-pf-strategy-link):清單上有這支才是鈕,點了開它的進出場紀錄;
   不在清單(被刪、資料夾改名)照舊純文字,不帶人進死路。整列不可點:每列都有金額輸入框 */
function trStratName(n) {
  if (!TR.list.some((y) => y.name === n)) return trEl("span", "", trDisplay(n));
  const b = trEl("button", "pf-strat", trDisplay(n)); b.type = "button"; b.dataset.name = n;
  b.addEventListener("click", () => trStratOpen(n, b));
  return b;
}
/* 輪詢重畫(對帳、讀帳每輪都會改簽章)會整張重建,焦點所在的那顆鈕跟著被拆掉、掉到 body。重建前記下是哪一顆
   (策略名認 data-name;選擇策略、還原、儲存、區段標題的說明鈕認 data-fk),重建後還給同一顆;
   找不到或現在按不到(那一列變成文字、儲存列收起、鈕停用)→ 交給「部位」分頁鈕(同還原鈕)。
   不能改成「焦點在鈕上就不重畫」:數字會停住 */
function trPosKey(el) { return el.classList.contains("pf-strat") ? "strat:" + el.dataset.name : el.dataset.fk ? "fk:" + el.dataset.fk : null; }
function trPosFocusOf(box) {
  const a = document.activeElement;
  return a && a !== box && box.contains(a) && a.dataset ? trPosKey(a) : null;
}
function trPosFocusBack(box, key, fallback) {
  if (key == null) return;
  const b = [...box.querySelectorAll(".pf-strat, [data-fk]")].find((x) => trPosKey(x) === key && !x.disabled && !x.closest("[hidden]")) || fallback || $("po-h");
  if (b) b.focus({ preventScroll: true });   // 自動重畫不是用戶按的:只還焦點,不把畫面捲過去(下面幾處同)
}
/* 同結果卡那條「從別處打開策略某個分頁」(results.js resOpenStrat),但分頁要在 select **之前**定:
   stratSelect 自己畫 rpTab(RP),雲端則是資料到了才畫,畫完再補切會閃一下、雲端那條也切不到 */
async function trStratOpen(n, el) {
  const S = TR, x = S.list.find((y) => y.name === n), st = S.st;
  // 焦點在金額格時輪詢不重畫這張表,鈕可能比清單舊;雲端清單沒讀到(不是 OK)不下「已刪除」的結論,照開、讀不到由報告頁講
  const gone = !x || (S.env === "cloud" && st && st.cloud && st.cloud.code === "OK" && !envCloudList(st).some((y) => y.name === n));
  if (gone) {
    // 同結果卡的已刪除態:原地換成純文字並唸一句;焦點留在那個名字上,不掉到 body
    const s = trEl("span", "", el.textContent); s.tabIndex = -1;
    el.replaceWith(s); s.focus(); srSay(t("res.gone.strat"));
    return;
  }
  // 雲端要等資料回來才知道成不成功,讀不到由報告頁自己講:照開就算;本機確定打開了才算
  if (S.env === "cloud") { RPC.tab = trStratTab(x); trackFeature("trade_strat_open"); await rpCloudSelect(n, true); }
  else {
    RP.tab = trStratTab(x); await stratSelect(n, true);
    // 清單說在、檔案卻讀不到(agent 剛從 shell 刪掉):stratSelect 已收到歡迎頁,帶回「部位」並講一句,不靜靜落在歡迎頁
    if (RP.name === null) {
      await poOpen("cfg"); srSay(t("res.gone.strat"));
      const tb = $("po-h"); if (tb && tb.offsetParent) tb.focus();
      return;
    }
    if (RP.name !== n || !RP.data) return;   // 等的時候點了別支
    trackFeature("trade_strat_open");
  }
  resFocusHead();
}
/* 配置表「部位」格(spec portfolio-help-icon §2,同網頁 pfPaintPosCell):主行方向字＋不帶號的數字,副行訊號倍數／投資組合持倉檔數,
   副行只在有方向時畫。判斷順序:主機版本較舊 → 還沒有訊號 → 金額 0 不下單 → 空手 → 多／空。
   口數列取整同機器對帳器(trRoundLots),取整前的原值與名目台幣掛在數字上;取整後 0 口是空手,原值照樣掛著。
   雲端等回報(sentOn):數字是拿舊金額算的,整格灰一階;部位是 0 時畫金額欄同一種短線 */
function trPaintPosCell(td, a, pos, tc, f) {
  const pc = f.sentOn ? " pend-col" : "";
  td.textContent = ""; td.title = ""; td.className = "n pos" + pc;
  if (f.unread) { td.className = "n pos na" + pc; td.textContent = "—"; return; }
  if (f.noSig) { td.className = "n pos na pending" + pc; td.textContent = t("po.hostOld"); return; }
  if (f.notYet) { td.className = "n pos na" + pc; td.textContent = "—"; td.title = t("tr.sigNotYet"); return; }
  const raw = a * pos, lots = f.txf ? trRoundLots(raw) : null;
  const zero = !a || (f.txf ? !lots : tc ? !tc.long && !tc.short : !pos);
  if (zero && f.sentOn) { td.appendChild(trEl("span", "amt-dash")); return; }
  const word = (k) => td.appendChild(trEl("span", "pos-word", t(k)));
  if (!a) { word("tr.amtOff"); return; }
  const rawTip = f.txf && raw !== lots ? t("po.lotsRawTip", { n: trLotsTgtFmt(raw) }) : "";
  if (zero && f.clamped) {
    // 空頭被壓成 0(模擬盤的台股是現股、或策略寫 MARKET = "spot";lib/portfolio,同總訊號部位表):副行講原因,不讓人以為策略壞了(設計稽核 M1、r2 S4)
    const box = trEl("span", "cell2"); box.append(trEl("span", "pos-word", t("tr.flat")), trEl("span", "pos-sub", t(f.clamped === "spot" ? "tr.spotNoShort" : "tr.paperTwNoShort"))); td.appendChild(box); return;
  }
  if (zero) { const w = word("tr.flat"); if (rawTip) w.title = rawTip; return; }
  const leg = (v, num) => { const g = trEl("span", "pos-leg"); g.append(trEl("span", "dir " + (v > 0 ? "buy" : "sell"), t(v > 0 ? "tr.rel.long" : "tr.rel.short")), " ", num); return g; };
  const money = (v) => trEl("span", "num", trFmt(Math.abs(v)));
  const main = trEl("span", "pos-main");
  let sub;
  if (f.txf) {
    const num = trEl("span", "num", trLotsFmt(Math.abs(lots))), m = trTxfRefMoney(f.txf, Math.abs(lots), trTxfPrice());
    num.title = [rawTip, m != null ? t("tr.lotsNotionalTip", { amt: trFmt(Math.round(m)) }) : ""].filter(Boolean).join("\n");
    main.appendChild(leg(lots, num)); sub = t("tr.sigLine", { x: trSignalText(pos, null) });
  } else if (tc) {
    if (tc.long && tc.short) { main.classList.add("split"); main.append(leg(1, money(a * tc.long)), trEl("span", "sep", "·"), leg(-1, money(a * tc.short))); }
    else main.appendChild(leg(tc.long - tc.short, money(a * (tc.long - tc.short))));
    sub = t("tr.typeCHold", { n: tc.n });
  } else { main.appendChild(leg(pos, money(a * pos))); sub = t("tr.sigLine", { x: trSignalText(pos, null) }); }
  const box = trEl("span", "cell2"); box.append(main, trEl("span", "pos-sub", sub)); td.appendChild(box);
}
function trAmountTable(names, stored, states) {
  if (!TR_AS_SAVED) return trAsSaved(() => trAmountTable(names, stored, states));   // 配置頁是存檔前的編輯面(trSavedRoute)
  const frag = document.createDocumentFragment();
  frag.appendChild(poCfgSec());
  const total = trEl("div", "pf-total"), levCfg = trEl("div", "pf-foot lev"), bar = trEl("div", "pf-savebar"), cloud = TR.env === "cloud";
  const acct = trPoAcctHere(), owner = trOwnerEp(TR), ubOn = () => !!acct && trPoUnbinding(acct);   // 這張表畫的是誰的哪個帳戶:跟 names、stored 一起固定,存檔時比對(trCfOpen)
  /* 雲端(spec-desktop-cloud-s4):跟本機同一張表、同一套驗證,只差三件——讀不到新狀態不給存(amounts 是整份覆蓋,
     拿舊報告當底會蓋掉別處剛改的)、存完要等主機回報才對得上(.pend 記號)、送出走 trSend(單飛 + request_id 沿用)。 */
  // 讀不到金額設定:兩個視角都擋(本機的回報也是 build_report(),amounts 一樣是整份覆蓋)
  const cfgBad = trCfgUnread(trReport());
  const stale = cloud && (!(TR.st && TR.st.alive) || cfgBad), sentOn = cloud && trSentHere();
  const hidden = cloud ? trHidden(names, stored, trListNames()) : [];
  const gates = ((trReport() || {}).last_reconcile || {}).gates || {};
  const grpCells = {};   // 區標題列的小計格(打字時跟著合計重畫)
  const paintTotal = () => {
    // 雲端:合計跟確認框同一個口徑——表上沒列出、但照原樣帶著送的那幾支也算進去(稽核 L3)
    // 淨值快照:確認框用這裡顯示的那一個(不再自己讀一次),同一組金額兩處的倍數才會一樣(0.0.3 實機 989.95x / 988.37x)
    const eq = trPoEquity();
    const am = cloud ? trSendAmounts("cloud", names, stored, TR.edits, trListNames()) : trCurrentAmounts(names, stored, TR.edits);
    // 合計只加會下單的列(spec display-ccy §4.4):打字時從輸入事件進來、不在 trAmountTable 的包裝裡,自己照存檔後的路由算
    const zt = trZoneSum(am, eq, null, trAsSaved(() => trOrderAmounts(am)), { vid: trPoVenue(), unit: trPoUnit() });
    // 區標題(§9.4):小計只在錢的區有兩列以上時出(一列就等於那一列);口數區不加口數、未定區沒有幣別,都不出
    // 模擬帳戶台股的可用額度(spec paper-tw-cash-short §2):多區時在 TWD 區標題列,只有 TWD 一區時在合計列
    const pc = trPaperCapOf(am);
    Object.keys(grpCells).forEach((z) => { const g = grpCells[z], Z = zt.zones[z];
      g.sub.textContent = Z && Z.rows >= 2 && z !== TR_ZONE_LOTS && z !== TR_ZONE_UNKNOWN ? trFmt(Z.sum) : "";
      if (g.avail) g.avail.set(pc); });
    /* 表底合計:各幣並列、單位一律帶(口數區是 ≈ 名目 TWD,跟台股併成一段);全是口數列也出(units spec §5 電腦版 #4) */
    total.textContent = ""; total.classList.toggle("par", zt.total.segs.length > 1);
    if (!Object.keys(grpCells).length && zt.order.length === 1 && zt.order[0] === TR_TXF_CCY && pc) { const av = trPaperAvailEl(); av.set(pc); total.appendChild(av.el); }
    total.appendChild(trEl("span", "lbl", t("tr.total")));
    trPaintSegs(total, zt.total);
    // 淨值倍數搬到自動下單 › 部位的合計列(設計 autotrade-bridge A7:跟著帳上走)
    /* 配置頁的槓桿提醒(leverage-hint SPEC §3.4):合計列正下方靠右一句,倍數照正在改的金額算、打字時跟著重畫。
       跟有沒有失敗無關,不影響儲存鈕 */
    const fact = trLevFactNow(am, states, zt.mult);
    levCfg.textContent = fact ? trLevFactText(fact) : ""; levCfg.hidden = !fact;
    if (fact) trLevSeen(levCfg, "cfg");
  };
  const anyBad = () => Object.keys(TR.bad).length > 0;
  // 表上會變的只有空的新列:存了等於沒存,不給按(已存列的改動、移出、換合約、路由都算有東西可存)
  const onlyBlank = () => { const left = names.filter((n) => !trBlankNew(n, stored, TR.edits, TR.raw));
    return left.length < names.length && !trRouteDirty(trReport()) && !trCtDirty(left) && !trDirty(left, stored, TR.edits) && !left.some((n) => !(n in stored)) && !trRemoved(stored, trSendAmounts(TR.env, left, stored, TR.edits, trListNames())).length; };
  const saveOff = () => anyBad() || stale || cfgBad || onlyBlank() || ubOn();   // 清單讀不到(trPoUnread)不停用:多半一下就過,按了才由 trCfOpen 擋下、講一句
  const settles = TR.cfgSettles = [];   // 每一格的離開欄位驗證:按「儲存」時全部重跑一次,不靠 blur 有沒有先發生(稽核 audit-0.1.13-web S1);自動儲存也跑這一份
  let svBtn = null;   // 儲存鈕:blur 時只更新它的 disabled,不重建整列——打完直接點「儲存」時,mousedown 要落在還活著的那顆鈕上(稽核 R3)
  const paintBar = () => {
    bar.textContent = ""; bar.hidden = false;
    if (TR.save === "saving" && trSaveHere(TR)) { bar.appendChild(trEl("span", "txt", t("tr.saving"))); return; }
    if (TR.save === "saved" && trSaveHere(TR)) { const ok = trEl("span", "txt ok", t("tr.saved")); ok.setAttribute("role", "status"); bar.appendChild(ok); return; }
    // dirty 含 picker 的草稿(0.1.26:新勾的、被取消勾選的,金額 0 也算):被取消勾選的那列已經從表上消失,儲存列是它唯一的出口;換了合約也算
    const dirty = trDirty(names, stored, TR.edits) || anyBad() || trPickDirty(TR.picked, stored, hidden) || trCtDirty(names);
    const routeDirty = !dirty && !sentOn && trRouteDirty(trReport());   // 路由跟現在綁的那家不同:沒改金額也要能存一次
    if (!ubOn()) TR.saveWhy = null;
    // 剛才那個帳戶解除了、改的金額沒存(trPoGone):講到用戶改了這個帳戶為止
    if (dirty) TR.poGone = null;
    if (TR.poGone && !TR.poGoneSaid && $("del-scrim").hidden) { TR.poGoneSaid = true; srSay(TR.poGone); }
    if (TR.poGone && TR.save !== "failed") { bar.appendChild(trEl("span", "txt err", TR.poGone)); return; }
    // 雲端存完、還沒對上、而且沒再改:只有一句等回報的話,沒有鈕(不出「已儲存 ✓」:這台電腦沒有套用任何東西)
    if (sentOn && !dirty && TR.save !== "failed") { bar.appendChild(trEl("span", "txt", t("tr.cloud.pendAmounts"))); return; }
    // 等了 30 秒主機還沒套用剛存的那份:畫面已改顯示主機上的值,這一格講清楚(套用後自動收掉)
    if (cloud && trNotAppliedHere() && !dirty && TR.save !== "failed") { bar.appendChild(trEl("span", "txt", t("tr.cloud.notApplied"))); return; }
    // 存好了、還沒在下單(post-connect-flow 第 4 列):儲存列的位置換成「還沒開始下單／下單已暫停 ·〔到自動下單啟動〕」
    // 過場中(剛按了啟動／暫停)、要確認帳戶、金鑰被拒:自動下單頁的出口不是「啟動下單」,不畫(稽核 audit-post-connect-b)
    const goKey = !dirty && !routeDirty ? trCfgGoKey(cfgBad) : null;
    // 一家都沒連:存完金額也不會下單,這裡講;〔連接交易所〕開連接框,cx_open 在框裡記
    if (goKey === "tr.noAccount") {
      const cb = trEl("button", "btn-fill", t("cx.connect")); cb.type = "button"; cb.dataset.fk = "go-connect";
      cb.addEventListener("click", () => cxModalOpen(cb));
      bar.append(trEl("span", "txt", t(goKey)), cb); return;
    }
    if (goKey) {
      const gb = trEl("button", "btn-fill", t("po.goBtn")); gb.type = "button"; gb.dataset.fk = "go-start";
      gb.addEventListener("click", () => { trackFeature("cfg_go_start"); trOpen("pos").then(() => { const g = $("tr-go"); if (g && !g.hidden) g.focus(); }); });
      bar.append(trEl("span", "txt", t(goKey)), gb); return;
    }
    // 沒連帳戶、有草稿:〔還原〕〔連接帳戶〕,不留〔儲存〕(spec connect-autosave §2-1);停用條件同〔儲存〕。收下金鑰後由 cfgAutoCheck 自動存一次
    const cxDraft = dirty && TR.save !== "failed" && trCfgCxDraft();
    // 這個帳戶正在解除:〔儲存〕停用的原因,出現時念一次,停用的鈕指到這一句
    const offWhy = ubOn() ? t("macct.unbindNoSave", { name: trAcctName(trReport(), acct, (v) => trVenueLabel(v, true)) }) : null;
    if (offWhy && dirty && !cfgBad && !stale) { const w = trEl("span", "txt", offWhy); w.id = "po-save-why"; bar.appendChild(w); if (TR.saveWhy !== offWhy) { TR.saveWhy = offWhy; srSay(offWhy); } }
    else if (TR.save === "failed" || (TR.save === "saving" && TR.saveErr && TR.saveErrAcct === acct)) { const tx = bar.appendChild(trEl("span", "txt err", TR.saveErr || t("tr.cmdFailed")));
      if (TR.saveStale && !trAutoFor(TR, Date.now())) tx.append(LANG === "zh" ? "" : " ", trRerunAskBtn(TR.saveStale, false));   // 回測後改過程式碼被擋:句尾接〔請 agent 重跑〕,草稿金額不動;機器會自己重跑時句尾不接鈕(〔請 agent 修正〕在框裡那一列)
      // 團隊主機的拒收(renderer/team.js teamErrBtn):建立者〔強制放開〕——放開之後錯誤句收掉、焦點回〔儲存〕,金額由建立者自己按、自己確認
      // (不替他按;設計 SPEC §十);版本衝突、讀不到版本是〔重新載入〕
      const tb = typeof teamErrBtn === "function" ? teamErrBtn(TR.saveErr, () => {
        const S = TR_BAGS.cloud; S.save = null; S.saveErr = null; S.sig.cfg = null; if (TR === S) poPaintCfg();
        const sv = $("po").querySelector('[data-fk="save"]'); if (sv && !sv.disabled) sv.focus(); }, trTeamReload) : null; if (tb) tx.append(" ", tb); }
    else { bar.hidden = !dirty && !routeDirty; bar.appendChild(trEl("span", "txt", cfgBad ? (cloud ? t("tr.cloud.cfgUnread") : t("tr.cfgUnreadLocal")) : stale ? t("tr.cloud.saveStale") : routeDirty ? t("tr.routeSave") : "")); }   // 有改動時只放兩顆鈕(同網頁):「尚未儲存」那句退場
    const rv = trEl("button", "pf-cancel", t("tr.revert")); rv.type = "button"; rv.dataset.fk = "revert";
    // 還原 = 回到底稿(雲端存完還沒對上時是送出的那一份);picker 的草稿一起放掉(新勾的列消失、被取消勾選的列帶原金額回來);內容變了,request_id 也跟著換(S4 §4)
    rv.addEventListener("click", () => { TR.edits = {}; TR.bad = {}; TR.raw = {}; TR.picked = null; TR.a1 = null; TR.ct.edits = {}; TR.ct.basis = {}; if (TR.save !== "saving") { delete TR.reqIds.amounts; TR.saveUnknownAt = 0; TR.save = TR.sent && cloud ? "sent" : null; }   // 還在送的是別的帳戶那一筆:它的記號不動
      TR.saveErr = null; TR.sig.cfg = null; poPaintCfg(); $("po-h").focus(); });
    if (cxDraft) {
      const cb = trEl("button", "btn-fill", t("cx.connect")); cb.type = "button"; cb.dataset.fk = "cx-draft";
      cb.disabled = saveOff(); svBtn = cb;
      cb.addEventListener("click", () => { settles.forEach((f) => f()); if (anyBad() || saveOff()) return; trackFeature("cfg_cx_draft"); cxModalOpen(cb, undefined, () => cfgAutoArm(TR_BAGS.local, CXF.venue)); });
      bar.append(rv, cb); return;
    }
    const sv = trEl("button", "btn-fill", t("tr.save")); sv.type = "button"; sv.dataset.fk = "save";
    if (offWhy) sv.setAttribute("aria-describedby", "po-save-why");
    sv.disabled = saveOff(); svBtn = sv;   // 有一格看不懂就不給存:確認框列的必須是用戶打的那個數
    sv.addEventListener("click", () => { settles.forEach((f) => f()); if (ubOn()) { paintBar(); return; } if (!anyBad()) trCfOpen({ names, stored, acct, owner, opener: sv }); });
    bar.append(rv, sv);
  };
  if (!names.length) {
    // 兩句分開(picker §13-1):有回測過的策略、只是一支都沒勾 → 叫人按旁邊那顆「選擇策略」;連候選都沒有才叫人去聊天
    const any = TR.list.some((x) => x.hasBacktest);
    frag.appendChild(trEl("div", "pf-state", any ? t("tr.pick.noneChosen") : cloud ? t("side.cloud.emptyCut1") : t("tr.noStrategies")));
    paintBar(); frag.appendChild(bar);             // 空狀態也可能有「移出組合」等著儲存(全部取消勾選):early return 會把儲存鈕吞掉,移除永遠送不出去
    return frag;
  }
  // 機器凍結訊號(signals_frozen)期間:表上的訊號不會動,表頭上面一句(同網頁 pfSignalsPaused)
  const frozen = (trReport() || {}).signals_frozen;
  if (frozen && typeof frozen === "object") frag.appendChild(trEl("p", "pf-frozen", t("po.signalsPaused")));
  // 換倉紀錄讀不出來(rollovers 一列 strategy null、state record_unreadable):整個台指期家族暫停下單,有台指期列就在表上面講一句
  const rolls = ((trReport() || {}).last_reconcile || {}).rollovers;
  if (Array.isArray(rolls) && rolls.some((x) => x && x.state === "record_unreadable") && names.some((n) => !!trRowTxf(n))) frag.appendChild(trEl("p", "pf-frozen err", t("ct.recordUnreadable")));
  const scroll = trEl("div", "pf-scroll"), tbl = trEl("table", "pf-tbl zoned");
  /* 依計價分區(units spec §9):一區一個 tbody,區標題寫單位;只有一區時不畫區標題,單位回欄頭 */
  const zoneOf = {}; names.forEach((n) => { zoneOf[n] = trZoneOf(n); });
  const zoneKeys = Object.keys(zoneOf).map((n) => zoneOf[n]), zones = trZoneOrder(zoneKeys, trPoVenue(), trMultZone(trPoVenue(), trPoUnit(), zoneKeys));
  // 整表都是未定區:欄頭寫「幣別未定」、停上去講原因(單位回欄頭的規則照舊,只是未定區也要有字)
  const oneUnknown = zones.length === 1 && zones[0] === TR_ZONE_UNKNOWN;
  const oneUnit = oneUnknown ? t("tr.grpUnknown") : zones.length === 1 ? trZoneUnit(zones[0]) : null;
  const head = trHead([[t("tr.col.strategy"), ""], [t("tr.col.symbol"), "c-sym"], [t("tr.col.amount"), "n", oneUnit, oneUnknown ? trUnknownWhy(names, states) : ""], [t("tr.col.pos"), "n" + (sentOn ? " pend-col" : ""), oneUnit]]);
  if (sentOn) head.querySelector("th:last-child").title = t("tr.cloud.pendTarget");
  tbl.appendChild(head);
  // 排序鍵跟顯示同一套換算(同網頁 sortVal):口數列換成參考金額,換不了當 0
  const sortVal = (n) => { const m = trRowMoney(n, stored[n] || 0); return m == null ? 0 : m; };
  zones.forEach((z) => {
    const tb = document.createElement("tbody");
    if (zones.length > 1) {
      // 區標題列(§9.4):不加框線、不加底色,區與區之間靠間距;每一格照欄位排(窄欄收掉標的欄時對齊不跑)
      const g = trEl("tr", "grp"), sub = trEl("span", "");
      const c0 = trEl("td", "grp-l" + (z === TR_ZONE_LOTS || z === TR_ZONE_UNKNOWN ? " cjk" : ""), trZoneLabel(z)), c3 = trEl("td", "n"), c4 = trEl("td", "n");
      if (z === TR_ZONE_UNKNOWN) c0.title = trUnknownWhy(names.filter((n) => zoneOf[n] === z), states);
      const avail = z === TR_TXF_CCY ? trPaperAvailEl() : null;
      if (avail) c3.appendChild(avail.el);
      c3.appendChild(sub);
      g.append(c0, trEl("td", "c-sym"), c3, c4); tb.appendChild(g);
      grpCells[z] = { sub, avail };
    }
    names.filter((n) => zoneOf[n] === z).sort((a, b) => sortVal(b) - sortVal(a)).forEach((n) => {
      const x = TR.list.find((y) => y.name === n) || {}, st = states[n] || {};
      const sym = trEffSym(n, st.symbol || x.symbol, trContracts()), market = st.market || x.market, tc = trTypeC(st, n), isC = !!tc || x.portfolio === true, noSig = trNoSignalYet(n);
      // 回報的 states 裡還沒有這支(還沒跑出第一次 live tick;選擇策略框新勾、還沒存的也是):部位寫「—」,不是空手
      const notYet = !isC && !noSig && !(states && states[n]);
      // 台指期列:這一格是口數;標的欄寫商品名(微台／小台／大台,同網頁)。換了合約(待存)就照新的那一個
      const txf = isC ? null : trRowTxfNew(n), ctOn = !isC && trCtGate(n);
      if (txf) trTxfWant();   // 口數列的參考金額要報價:統一與模擬交易在這台電腦也下台指期
      // 投資組合(§8):標的列成分代號(trTypeCLabel);還沒算過權重寫「—」並說下次執行後才有。持有多少看下表(一檔一列)
      // 還沒跑過、回報沒有成分(選擇策略框剛勾進的草稿也是)的,先列策略檔的 UNIVERSE(Wei 10-16:≤3 檔全列、>3 檔「等 N 檔」、hover 全列);
      // 動態組出來讀不到 UNIVERSE 的才寫「—」
      const draftTc = isC && !tc && Array.isArray(x.universe) && x.universe.length ? { n: 0, long: 0, short: 0, keys: x.universe.slice() } : null;
      const tcl = isC && (tc || draftTc) ? trTypeCLabel(tc || draftTc, t, trTwName, x.universe) : null;
      const symText = isC ? (tcl ? tcl.text : "—") : txf ? t(txf.prod) : sym || "—";
      const symTip = isC && !tcl ? t("tr.typecPending") : tcl ? tcl.tip : "";
      // 美股純代號(trUsNoAuto):A 型取代市場標籤,投資組合在「投資組合」後面再接一個
      // 存了必被拒(US_SYMBOL)的那種也標「不能自動下單」:投資組合不論成分是不是股票永續
      const usLock = !(stored[n] > 0) && trUsSaveRefused(trReport(), n);
      const usNo = usLock || (isC ? trUsNoAuto(trReport(), null, [n]) && (!(tc || draftTc) || (tc || draftTc).keys.every((k) => trUsNoAuto(trReport(), k, [n])))
        : !txf && trUsNoAuto(trReport(), sym || null, [n]));
      // 「不能自動下單」掛原因句,同策略頁頭那個狀態詞(portfolio.js;spec p3-0160-decisions R3-1、P2 (2))。
      // 路由那家不交易這支(spec display-ccy §4.4,trNotTradedBy)同一顆小標、同一個位置,原因句寫路由那一家
      const fx = trFxOnly(trReport(), n), ntb = usNo ? null : trNotTradedBy(n);
      const why = fx ? t("sp.fxWhy") : ntb ? t("po.notTradedTip", { venue: trVenueLabel(ntb, true) }) : t("sp.usWhy");
      const noAutoTag = () => { const w = trEl("span", "mkt-tag no-auto has-tip", t(fx ? "tr.mkt.btOnly" : "tr.mkt.noAuto")), d = trEl("span", "sr-only", why);
        d.id = "tr-tip-" + (++trTipSeq); w.tabIndex = 0; w.title = why; w.setAttribute("aria-describedby", d.id); first.append(w, d); };
      const row = document.createElement("tr");
      const first = trEl("td", "key");
      first.appendChild(trStratName(n));
      // 市場標籤:剛選進、還沒回報、清單也沒寫市場的不猜(不先標「合約」)
      if (isC || market) { if (!isC && (usNo || ntb)) noAutoTag(); else first.appendChild(trEl("span", "mkt-tag", isC ? t("po.mktPortfolio") : t(trMktKey(sym, market === "spot", !!txf)))); }
      else if (ntb) noAutoTag();
      if ((usNo || ntb) && isC) noAutoTag();
      // 草稿列(選擇策略框或策略頁「加到策略組合」勾進來、還沒存):標「未儲存」;存了會送單時下面再一句(spec F4)
      if (!(n in stored)) { first.appendChild(trEl("span", "mkt-tag unsaved", t("po.unsaved"))); if (trCfWillOrder(n, trPvOf(trReport(), n) || st, trContracts())) first.appendChild(trEl("span", "pf-note live", t("po.willOrder"))); }
      // 標的格:台指期列可以換合約(安靜觸發器,canon › Dropdown menu);換倉中掛小標。窄欄時同一份在策略名下那行
      const symInto = (host) => {
        if (ctOn) host.appendChild(ctTrigger("cfg", n, trCt(n), (root) => trCtPick(n, root), trCtLotsFor(n)));
        else { host.append(symText); const tw = isC || txf ? null : trTwNameEl(sym); if (tw) host.appendChild(tw); }
        const roll = txf ? trCtRollTag(n) : null; if (roll) host.appendChild(roll);
        // 換合約換算不足一口:這一格是 0 口(不下單),講出來讓用戶自己決定要不要填口數
        if (txf && TR.ct && TR.ct.basis[n] > 0 && (TR.edits[n] != null ? TR.edits[n] : stored[n] || 0) === 0) host.appendChild(trEl("span", "pf-note ct-under", t("ct.underLot")));
        return host;
      };
      const sub = symInto(trEl("span", "sub-sym" + (isC || txf ? "" : " mono"))); if (symTip) sub.title = symTip;
      first.appendChild(sub);
      // 投資組合策略沒有實盤路徑:0 → >0 是機器端必拒的轉換,從源頭鎖掉並講原因;已經 >0 的存量不鎖
      // 機器端的 lib 能讓投資組合自動下單(回報 can_trade_portfolio)就不鎖
      const locked = usLock || (!!x.portfolio && !(stored[n] > 0) && !((trReport() || {}).can_trade_portfolio === true));
      // 美股訊號(usLock):金額格鎖住,沒存過的這一列存檔時不送(trCfOpen blankNew),講一次;已存的舊列不講(它照送)
      if (usLock) first.appendChild(trEl("span", "pf-note", t(n in stored ? "tr.usLockStored" : "tr.usLockNew")));   // 已存的舊列照送、存檔會整份被拒:先講出口
      // 雲端其實支援投資組合策略(已撥款的照跑),只是 app 不能從 0 開始撥(機器會拒):講真話,不沿用本機那句
      else if (locked) first.appendChild(trEl("span", "pf-note", cloud ? t("tr.typeCHost") : t("tr.typeC")));   // 真正的原因是機器的 lib 太舊(spec-0.1.13-order-copy #12);出口在選擇策略框
      // 模擬交易裡的台幣計價存量(擋之前加進來的):照常列、講原因、可以減可以移出,不能再加(這一格其實是口數)
      const twdRow = trPaperTw(n);
      if (twdRow) first.appendChild(trEl("span", "pf-note", t("tr.pick.twd")));
      row.appendChild(first);
      const symTd = symInto(trEl("td", (txf || isC ? "sname" : "sym") + " c-sym")); if (symTip) symTd.title = symTip;   // 商品名與「等 N 檔」是漢字:不進等寬
      row.appendChild(symTd);
      const c = trEl("td", "n"), wrap = trEl("span", "amt-inw"), inp = trEl("input", "amt-in");
      inp.type = "text"; inp.inputMode = txf ? "numeric" : "decimal"; inp.dataset.amt = n;   // 選擇策略確定後的焦點靠它找到新列(psApply)
      // 送出中:本機照舊 disabled;雲端用唯讀(ack 最長約 20 秒,disabled 會把焦點丟到 BODY)
      const saving = TR.save === "saving" && trSaveHere(TR);
      if (cloud) { inp.disabled = locked; inp.readOnly = saving; } else inp.disabled = locked || saving;
      inp.setAttribute("aria-label", trDisplay(n) + " — " + (txf ? t("tr.lotsAria") : zoneOf[n] !== TR_ZONE_UNKNOWN ? t("tr.amountAria", { ccy: zoneOf[n] }) : t("tr.col.amount")));
      // 沒有金額的列留空,不預填 0(同網頁):預填的 0 留在格子裡,滑鼠點中間再打 1000 會變 10,000
      inp.value = usLock ? "" : TR.raw && TR.raw[n] != null ? TR.raw[n] : TR.edits[n] != null ? trFmt(TR.edits[n]) : stored[n] ? trFmt(stored[n]) : "";   // 鎖住的美股列不送,不顯示之前打的字
      if (TR.flash && TR.flash[n]) { inp.classList.add("flash"); delete TR.flash[n]; }   // 從優化套用過來、這一格剛改過
      // 格子只放數字:單位在區標題(或只有一區時在欄頭),units spec §9.6
      wrap.append(inp);
      // 雲端存完還沒對上:這一格是送出的值 → .pend(灰一階 + 短線);再改就拿掉(它現在是用戶打的值)。短線那格一律留位,欄不跳
      const dash = sentOn ? trEl("span", "amt-dash") : null;
      const setPend = (on) => { inp.classList.toggle("pend", on); if (dash) dash.classList.toggle("off", !on); };
      if (dash) { dash.setAttribute("aria-hidden", "true"); wrap.appendChild(dash); setPend(TR.edits[n] == null); }
      c.appendChild(wrap); row.appendChild(c);
      // 投資組合還沒算出成分(沒有權重):一樣是「—」,不是空手(同網頁 3b67fa10)
      const cNotYet = isC && !tc && !noSig;
      const tgt = trEl("td", "n pos");
      const pos0 = typeof st.position === "number" ? st.position : 0;
      // 單一標的的台股做空、路由模擬交易:對帳器目標是 0(現股不放空,lib 逐支壓 0),部位欄同樣寫空手;加密現貨的空頭會抵別支的多單,不壓
      const paperShort = !isC && !txf && pos0 < 0 && trTwCash(sym || "", trPaperOf(n)), pos = paperShort ? 0 : pos0;   // Type A 只有這一種:現貨的空頭是加總後才壓
      // 最小進場額:機器端只在門檻大於平台那顆 10 時才回報;填得比它小就永遠不會進場,而且完全靜音
      const g0 = sym ? gates[trCanonSym(sym) + (market === "spot" || trTwCash(sym, trPaperOf(n)) ? "@spot" : "")] : null;
      const gate = g0 && typeof g0.entry_usd === "number" ? g0.entry_usd : g0 && g0.side !== "reduce" && typeof g0.usd === "number" ? g0.usd : null;
      let gateRow = null;
      if (gate != null && !txf) {   // 口數列不掛(同網頁:門檻是錢,這一格是口)
        gateRow = document.createElement("tr");
        const ntd = trEl("td", "note"); ntd.colSpan = 4;
        ntd.appendChild(trEl("span", "pf-note", t("tr.gateHint", { m: trFmt(gate), c: trPoUnit() || "" }).replace(/ {2,}/g, " ").replace(/ (?=，)/g, "")));
        gateRow.appendChild(ntd);
      }
      const repaint = () => {
        const a = TR.edits[n] != null ? TR.edits[n] : stored[n] || 0;
        trPaintPosCell(tgt, a, pos, tc, { noSig, notYet: notYet || cNotYet, txf, sentOn, clamped: paperShort ? "paper" : (tc && tc.clamped) || null, unread: trPoUnread(TR, trReport()) });
        if (gateRow) {
          const show = a > 0 && a < gate;
          if (show && !gateRow.parentNode) row.insertAdjacentElement("afterend", gateRow);
          else if (!show && gateRow.parentNode) gateRow.remove();
          row.classList.toggle("has-note", show || !!badRow.parentNode);
        }
      };
      const badRow = document.createElement("tr"), btd = trEl("td", "note"); btd.colSpan = 4;
      const bmsg = trEl("span", "pf-note err", ""); bmsg.id = "tr-bad-" + n;
      btd.appendChild(bmsg); badRow.appendChild(btd);
      const markBad = (why) => {                    // why:null / false = 沒事;"bad" = 不是數字;"big" = 超過上限;"twd" = 模擬交易的台幣標的不能加
        const bad = !!why, msg = why === "big" ? t("tr.amountTooBig") : why === "twd" ? t("tr.pick.twd") : why === "oldLots" ? t("tr.badLotsOld") : txf ? t("tr.badLots") : t("tr.badAmount"), was = bmsg.textContent;
        if (bad) { TR.bad[n] = true; bmsg.textContent = msg; } else delete TR.bad[n];
        inp.setAttribute("aria-invalid", bad ? "true" : "false");
        if (bad) inp.setAttribute("aria-describedby", bmsg.id); else inp.removeAttribute("aria-describedby");
        if (bad && (!badRow.parentNode || was !== msg)) { if (!badRow.parentNode) row.insertAdjacentElement("afterend", badRow); srSay(msg); }
        else if (!bad && badRow.parentNode) badRow.remove();
        row.classList.toggle("has-note", bad || !!(gateRow && gateRow.parentNode));
      };
      const parse = (s) => (txf ? trParseLots(s) : trParseAmount(s));
      // 進欄位時把千分位拿掉(同網頁 d0a249ef):blur 回寫成「1,999」後再補一個 0 會變「1,9990」,解析器只認逗號後三位而整格變紅。
      // 不記進 raw:這不是用戶打的字,沒改的值重畫時照舊畫成帶千分位、也不會被當成改過;重畫後焦點交回來會再走一次這裡
      inp.addEventListener("focus", () => { if (inp.value.indexOf(",") < 0) return; const v = parse(inp.value); if (v != null) inp.value = String(v); });
      inp.addEventListener("input", () => {
        const v = parse(inp.value);
        // 看不懂的字不進 edits(上一個看得懂的值留著);整格標成無效、儲存鈕鎖住(稽核 S11)
        if (v != null) { TR.edits[n] = v; if (txf && TR.ct) TR.ct.basis[n] = v * txf.cv; }   // 手打的口數是之後換合約的換算基準
        if (TR.raw) TR.raw[n] = inp.value;   // 原字跟著記:重畫時放回去(「2.」打到一半被重畫,不能變回「2」)
        // 內容變了 = 新的意圖:上一趟的 request_id 不能沿用,否則 api 當成重送、新數字永遠不會套用(S4 §4)
        delete TR.reqIds.amounts; TR.saveUnknownAt = 0; setPend(false);
        if (TR.save === "failed" || TR.save === "saved") { TR.save = TR.sent && cloud ? "sent" : null; TR.saveErr = null; }
        // 打到一半不報錯(「100,00」是「100,000」的半路):看不懂就什麼都不標,合計停在上一個看得懂的值。
        // 晚罰早賞:這一格已經是紅的、現在看得懂了 → 立刻消紅
        if (v != null && TR.bad[n]) markBad(null);
        paintTotal(); repaint(); paintBar(); bar.hidden = false;   // 打到一半看不懂時 edits 沒變,儲存列也不能消失
      });
      // 離開(或按 Enter)才驗:看不懂 → 紅框 + 一句原因;看得懂 → 回寫正規化後的值(「1500.5」→「1,500.50」)。Enter 只驗、不送出
      const settle = () => { let why = (txf ? trLotsError(inp.value) : trAmountError(inp.value)) || (twdRow && parse(inp.value) > (stored[n] || 0) ? "twd" : null);
        // 沒動過的舊設定是小數口數(0.1.12 以前存的 2.5):點名是舊設定,不讓人以為是自己剛打錯(稽核建議 2)
        if (txf && why === "bad" && TR.edits[n] == null && !Number.isInteger(Number(stored[n] || 0)) && inp.value === trFmt(stored[n] || 0)) why = "oldLots";
        // 留空不換成 0,記在 raw:口數格確認框要點名(7-2);沒存過金額的錢格補 0 就是預填
        const blank = (txf || !(stored[n] > 0)) && !String(inp.value).trim();
        markBad(why); if (!why) { inp.value = blank ? "" : trFmt(parse(inp.value)); if (TR.raw) { if (blank) TR.raw[n] = ""; else delete TR.raw[n]; } } if (svBtn && svBtn.isConnected) svBtn.disabled = saveOff(); else paintBar(); };
      inp.addEventListener("blur", settle); settles.push(settle);
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); settle(); } });
      row.appendChild(tgt); tb.appendChild(row); repaint();
      // 整張表重畫:打錯的那格留著原字與紅字(設計稽核 B7,同網頁);只有打到一半、還沒驗過的照舊不標紅
      if (TR.bad[n]) { delete TR.bad[n]; if (TR.raw && TR.raw[n] != null) settle(); }
    });
    tbl.appendChild(tb);
  });
  scroll.appendChild(tbl); frag.appendChild(scroll);
  // 等回報時把表頭那句 hover 才看得到的說明放成表下常駐的一行(spec §2-3b):待回報的記號才有人解釋
  if (sentOn) frag.appendChild(trEl("div", "pf-foot", t("tr.cloud.pendTarget")));
  if (hidden.length) frag.appendChild(trEl("div", "pf-foot", t("tr.cloud.hidden", { n: hidden.length })));
  paintTotal(); frag.appendChild(total); frag.appendChild(levCfg);
  paintBar(); frag.appendChild(bar);
  return frag;
}
/* 確認框的兩種小標(配置的確認框與套用金額的確認框共用一份;同網頁 pfCloseTag / pfCtCloses)。
   「平倉」:原本有金額、這次歸 0,而且這次存檔可能立即下單 */
// held = 帳上有沒有(trStratHeld／讀過帳的 mine):只有確定有才標,不知道不標
function trCloseTag(old, now, running, held) { return running && old > 0 && !(now > 0) && held === true ? t("tr.cfTagClose") : null; }
/* 這支策略的標的帳上(Blave 自己那份)有沒有部位:有才標「平倉」。
   讀不到(沒連交易所、第一次讀帳前、投資組合)回 null = 不知道,不標 */
function trStratHeld(n) {
  const r = trReport() || {}, st = r.states || {}, s = st[n];
  const x = TR.list.find((y) => y.name === n);
  if (!trHasAccount(r) || trFirstReadPending(r) || !s || !s.symbol || s.weights || (x && x.portfolio === true)) return null;   // 投資組合一律當讀不到帳
  /* 只有**確定**帳上沒有才回 false(同網頁 pfStratHeld 00825f03)。判不出來一律 null(不標,框上 tr.cf.closeMaybe 講):任一家讀帳失敗、讀數過期(超過 6 分鐘)、
     同標的另有策略(淨部位 0 可能是多空互抵)、台指期家族裡別的合約還有部位(剛換合約,平的是它)、換合約還沒存 */
  if (trVenueIds(r).some((id) => { const e = trLiveEntry(r, id); return !!e && e.ok === false; })) return null;
  const at = r.account ? trMs(r.account.read_at) : null; if (at != null && Date.now() - at > 6 * 60 * 1000) return null;
  const stored = trStored() || {}, st2 = poPartStates(stored, st), bk = trBook(r, trClientTargets(stored, st2, trContracts()));
  const keyOf = (m) => { const q = st2[m]; if (!q || !q.symbol || q.weights) return null; const y = trCanonSym(trEffSym(m, q.symbol, trContracts())); return y + (q.market === "spot" || trTwCash(y, trPaperOf(m)) ? "@spot" : ""); };
  const key = keyOf(n);
  if (Object.keys(stored).some((m) => m !== n && keyOf(m) === key)) return null;
  if (bk.mine[key]) return true;
  if (trTxfSpec(key) && (trCtStored(n) !== trCt(n) || Object.keys(TR_TXF_SPECS).some((k) => k !== key && bk.mine[k]))) return null;
  return false;
}
/* 帳本模式下同標的的手動部位(同網頁 pfManualPart 00825f03)。回帶正負號的量;0 = 沒有;null = 判不出來(不畫那一行、不註「含手動」、那一列照常進合計)。
   帳本的 size 是**成本**、讀帳的 size 是**市值**(數量 × 現價),不能直接相減:金額列比**數量**——帳本 ledger[sym].qty(方向看 side)對讀帳 size ÷ mark_price,
   差超過較大那個的 0.5% 才算,顯示 = 差的數量 × mark_price。帳本沒有這一檔、帳戶有:整份帳戶部位都是手動(市值,不必換算)。
   判不出來:對帳快照比讀帳新或沒有讀帳結果、帳本列 legacy 或沒有 qty、讀帳沒有 mark_price、同標的兩列讀帳或兩列帳本、快照沒有 ledger、帳本有而讀帳沒有。口數列直接比口數。
   out(可省):差額跟帳本反號、沒超過帳本(帳戶比帳本少,不是用戶加開)時寫 out.acct = 帳戶實際的量(口數列口數、金額列市值),畫成「帳戶實際 N」 */
function trManualPart(r, sym, lot, bk, out) {
  if (r.self_ledger !== true) return 0;
  const shrink = (d, book) => !!book && !!d && Math.sign(d) !== Math.sign(book) && Math.abs(d) <= Math.abs(book);
  if (lot) { const a = bk.actual[sym] || 0, m = bk.mine[sym] || 0; if (out && shrink(a - m, m)) out.acct = a; return a - m; }
  // 對帳快照比讀帳新(下單那一輪剛寫完帳本,讀帳還是上一輪的)、或根本沒有讀帳結果:兩邊不是同一刻,比出來的差是成交、不是手動 → 判不出來(同網頁 30ea6d23)
  const acctMs = r.account && r.account.venues ? trMs(r.account.read_at) : null, lastMs = bk.last ? trMs(bk.last.ts) : null;
  if (acctMs == null || (lastMs != null && lastMs > acctMs)) return null;
  const led = bk.last && bk.last.ledger; if (!led || typeof led !== "object") return null;
  let row = null, rows = 0;
  Object.keys(led).forEach((k0) => { if (trCanonKey(k0) === sym) { row = led[k0] || {}; rows++; } });
  if (rows > 1 || (row && (row.legacy || typeof row.qty !== "number" || !isFinite(row.qty)))) return null;
  const bookQty = row ? (row.side === "short" || row.side === "sell" ? -1 : 1) * Math.abs(row.qty) : 0;
  let pos = null, n = 0;
  if (!/@spot$/.test(sym)) trVenueIds(r).forEach((id) => { const e = trLiveEntry(r, id); if (!e || !e.ok || !e.positions) return;
    Object.keys(e.positions).forEach((k0) => { if (trCanonSym(k0) === sym) { pos = e.positions[k0] || {}; n++; } }); });
  if (n > 1) return null;
  if (!pos) return bookQty ? null : 0;
  if (!bookQty) return trSigned(pos);
  const mark = pos.mark_price; if (typeof mark !== "number" || !(mark > 0)) return null;
  const acctQty = trSigned(pos) / mark, d = acctQty - bookQty;
  if (Math.abs(d) <= 0.005 * Math.max(Math.abs(acctQty), Math.abs(bookQty))) return 0;
  if (out && shrink(d, bookQty)) out.acct = trSigned(pos);
  return d * mark;
}
/* 機器的 lib 會在模擬交易裡下台股(台幣換美元記帳、休市不下單;runtime 回報 can_paper_twstock)。缺這欄 = 舊 runtime,照舊鎖 */
function trPaperTwOk() { return ((typeof trReport === "function" && trReport()) || {}).can_paper_twstock === true; }
/* 模擬帳戶台股的可用額度(trPaperCap):amounts = 存檔後的金額;路由照存檔後算(trAsSaved,配置頁與確認框同一條)。
   不判斷回 null:機器還不能在模擬交易下台股、匯率缺或過期(不退 1:1)、其餘見 trPaperCap */
function trPaperCapOf(amounts) {
  return trAsSaved(() => {
    const r = trReport() || {};
    if (r.can_paper_twstock !== true) return null;
    const fv = trFxView(); if (!fv.fx) return null;
    const e = trLiveEntry(r, PAPER), sts = r.states || {};
    const rows = Object.keys(amounts || {}).filter((n) => trPaperOf(n)).map((n) => {
      const z = trZoneOf(n), mk = trSrcMarket(r, n), x = TR.list.find((y) => y.name === n) || {};
      const tw = z === TR_TXF_CCY && mk !== "tw_stock_futures" && mk !== "tw_index_futures";
      const spot = !tw && z !== TR_TXF_CCY && z !== TR_ZONE_LOTS && z !== TR_ZONE_UNKNOWN && ((sts[n] || {}).market || x.market) === "spot" ? z : null;
      return { name: n, v: Number(amounts[n]) || 0, tw, spot };
    });
    return trPaperCap(rows, e, fv.fx, (e && e.currency) || trVenueCcy(PAPER));
  });
}
/* 「可用 ≈ N」(策略組合 › 配置的 TWD 區標題列;只有 TWD 一區時在合計列):觸發點是一顆鈕(鍵盤到得了),口徑放 .tip。
   超過時同一段字轉紅,讀屏多念一個「超過」。回 { el, set(pc) };pc 為 null 整段不出 */
function trPaperAvailEl() {
  const el = trEl("span", "pf-avail-w"), b = trEl("button", "tr-tipb pf-avail"), sr = trEl("span", "sr-only", ""), tip = trEl("span", "tip", "");
  b.type = "button"; b.dataset.fk = "paper-avail"; tip.setAttribute("role", "tooltip"); tip.id = "tr-tip-" + (++trTipSeq); b.setAttribute("aria-describedby", tip.id);
  el.append(b, tip); el.hidden = true;
  return { el, set: (pc) => {
    el.hidden = !pc; b.textContent = ""; tip.textContent = pc ? t("tr.paperAvailTip") : ""; if (!pc) return;   // 不出時連字都清掉(表上讀 textContent 的地方不會多一段)
    cxMonoNums(b, t("tr.paperAvail", { amt: trFmt(pc.cap) }));
    sr.textContent = pc.over ? " " + t("tr.paperAvailOver") : ""; b.appendChild(sr);
    b.classList.toggle("over", pc.over);
  } };
}
/* 模擬交易下不了的台幣標的(台股,機器的 lib 太舊時;台指期照機器支援):金額不能往上加——配置分頁的輸入格與套用金額走同一道(trCfOpen) */
function trPaperTw(n) { const x = TR.list.find((y) => y.name === n); return trPoVenue() === PAPER && !!x && x.twd === true && !trTxfSpec(x.symbol) && !trPaperTwOk(); }
/* 「{舊合約}平倉」:這支換了合約、舊合約上別的策略加起來取整是 0(沒人撐了)、而且帳上那個合約真的還有部位才標;其他策略還撐著就只是減倉,不標 */
function trCtCloseTag(n, sending, stored) {
  const from = trCtStored(n), r = trReport() || {};
  if (!from || from === trCt(n) || !((Number(stored[n]) || 0) > 0) || !trHasAccount(r)) return null;
  const st = r.states || {}; let net = 0;
  Object.keys(sending).forEach((m) => { if (m !== n && trCt(m) === from) net += (sending[m] || 0) * (st[m] && typeof st[m].position === "number" ? st[m].position : 0); });
  if (trRoundLots(net)) return null;
  const bk = trBook(r, trClientTargets(stored, poPartStates(stored, st), trContracts()));
  return bk.mine[from] ? t("ct.tagClose", { prod: t(TR_TXF_SPECS[from].prod) }) : null;
}
/* 框用的訊號。stored = 已存;sending = 要存的。回 { states, px: {標的: 收盤價}, missing: [算不出的策略], old: [用到的預覽不是最新那根的] }。
   草稿(不在 stored)一律用預覽:它手上的 state.json 是以前上線時留下的,排程現在沒在算它 */
function trCfStates(r, stored, sending, contracts) {
  const live = (r && r.states) || {}, states = {}, px = {}, pvPx = {}, missing = [], old = [];
  Object.keys(sending).concat(Object.keys(stored)).forEach((n) => {
    if (n in states || missing.indexOf(n) >= 0) return;
    const s = live[n], hasLive = !!s && (!!s.symbol || (!!s.weights && typeof s.weights === "object")), draft = !(n in stored);
    if (hasLive && !draft && !trNoSignalYet(n)) {
      /* 實盤 state 沒有收盤價:帳上沒這檔(沒有 mark)時顆數會整個不見,同一列一下有一下沒有(0.1.29 Mac 實測)。
         只借它預覽的收盤當換算價,訊號照用實盤那份 */
      const pv = trPvOf(r, n);
      if (pv && pv.weights) Object.keys(pv.closes || {}).forEach((k) => { const v = Number(pv.closes[k]); if (v > 0) pvPx[trCanonSym(k)] = v; });
      else if (pv && pv.close) pvPx[trCanonSym(trEffSym(n, pv.symbol, contracts))] = pv.close;
      states[n] = s; return;
    }
    const pv = trPvOf(r, n);
    if (!pv) { missing.push(n); return; }
    states[n] = pv; if (!pv.latest) old.push(n);
    if (pv.weights) Object.keys(pv.closes || {}).forEach((k) => { const v = Number(pv.closes[k]); if (v > 0) px[trCanonSym(k)] = v; });
    else if (pv.close) px[trCanonSym(trEffSym(n, pv.symbol, contracts))] = pv.close;
    // 台股:預覽帶的未還原收盤(runtime 1.1.134 起)蓋掉還原價
    if (pv.raw_closes && typeof pv.raw_closes === "object") Object.keys(pv.raw_closes).forEach((k) => { const v = Number(pv.raw_closes[k]), c = trCanonSym(k); if (v > 0 && isFinite(v) && TR_TWSTOCK_RE.test(c)) px[c] = v; });
  });
  /* 台股換股數用未還原收盤:實盤 state 的 raw_closes(目標最後變動那一根,同 trTwLots 與總訊號部位表)優先,任一支 live 策略查到的同一檔都算;
     草稿用預覽的 raw_closes;都沒有才用預覽的還原價(0.1.27 以前的 lib 寫的預覽沒有 closes) */
  Object.keys(live).forEach((n) => { const rc = live[n] && live[n].raw_closes;
    if (rc && typeof rc === "object") Object.keys(rc).forEach((k) => { const v = Number(rc[k]), c = trCanonSym(k); if (v > 0 && isFinite(v) && TR_TWSTOCK_RE.test(c)) px[c] = v; }); });
  return { states, px, pvPx, missing, old };
}
/* 下一輪對帳器先不動的部分(lib/portfolio 的 first_signal_wait 與訊號閘)。快照 caps 沒有 first_signal_wait = 舊 lib,前一種不算。
   還沒算出第一個訊號的成員:草稿一律算(存檔時 runtime 移走它的舊 state.json;當根的 state 會留著、對帳器就不等,框照等算,只差那句說明);
   已存的看快照 awaiting 還在窗內(過了窗它照常對帳,沒貢獻的部位照賣)。標的同對帳器:SYMBOL,組合看 UNIVERSE,都沒有看預覽。
   等第一個訊號只凍「被換掉、帳上還撐著的那段」:對帳器第一輪看上一輪快照(= 現在這份),這次不再有貢獻的成員(移出／歸 0、或自己又在等)
   各取它在快照的貢獻,但不超過帳上扣掉留下成員那份之後還有的(閘中的取剩下的,見 trCfRows 的 trCfHold);窗內目標 = 其他成員現在要的 + 那段,
   而且永遠落在 [帳上, 其他成員現在要的] 之間——別支的減碼(停損)照送,加碼先抵掉那段、窗結束才送。
   同一檔兩支以上新成員:先算出來的那支(快照列 cohort)等最後一支算出來才算進去;算過的成員又在等不算新成員。快照那一列已在窗內(帶 awaiting 與 frozen)就沿用它的 frozen;
   基準還沒寫(needs_baseline)或那一檔在等 pending,對帳器整檔不動,不給 anchor。
   訊號閘:快照那一列 gated,而且撐它的閘中策略這次還有金額。回 { wait: {標的: [策略]}, gate: [標的], anchor: {標的: {frozen, contributors, cohort}}, reduce: {標的: 見 trCfWaitReduce} } */
function trCfHolds(r, stored, sending, contracts, st) {
  const last = (r && r.last_reconcile) || {}, tg = last.target && typeof last.target === "object" ? last.target : {}, live = (r && r.states) || {};
  const wait = {}, gate = [], now = Date.now() / 1000, funded = (n) => Number(sending[n]) > 0;
  const add = (k, n) => { const a = (wait[k] = wait[k] || []); if (a.indexOf(n) < 0) a.push(n); };
  const newLib = Array.isArray(last.caps) && last.caps.indexOf("first_signal_wait") >= 0;
  if (newLib) {
    Object.keys(sending).forEach((n) => {
      if (!funded(n) || n in stored) return;
      const x = TR.list.find((y) => y.name === n) || {}, paper = trPaperOf(n), pv = (st && st.states[n]) || null;
      const keys = !x.portfolio && x.symbol ? [trEffSym(n, x.symbol, contracts)] : (x.universe || []).length ? x.universe
        : pv && pv.weights ? Object.keys(pv.weights) : pv && pv.symbol ? [trEffSym(n, pv.symbol, contracts)] : [];
      keys.forEach((k) => { const c = trCanonSym(k); add(c + (x.market === "spot" || trTwCash(c, paper) ? "@spot" : ""), n); });
    });
    Object.keys(tg).forEach((k) => { const a = (tg[k] || {}).awaiting; if (!a || typeof a !== "object") return;
      Object.keys(a).forEach((n) => { const s = live[n];
        if (n in stored && funded(n) && Number(a[n]) > now && !(s && (s.symbol || (s.weights && typeof s.weights === "object")))) add(trCanonKey(k), n); }); });
  }
  const anchor = {}, reduce = {}, pend = Array.isArray(last.baseline_pending) ? last.baseline_pending.map(trCanonKey) : [];
  if (newLib && last.needs_baseline == null) Object.keys(wait).forEach((k) => { if (pend.indexOf(k) < 0) anchor[k] = { frozen: 0, contributors: [], cohort: [] }; });
  Object.keys(tg).forEach((k) => { const row = tg[k] || {}, cs = Array.isArray(row.contributors) ? row.contributors : [], an = anchor[trCanonKey(k)];
    if (an) { const inWin = !!row.awaiting && typeof row.frozen === "number" && isFinite(row.frozen);
      an.contributors = cs; an.inWin = inWin; if (inWin) { an.frozen = row.frozen; an.cohort = Array.isArray(row.cohort) ? row.cohort : []; } }
    if (row.gated !== true) return;
    // 閘中的那支貢獻列帶 gated: true(同一個 lib 起);舊 lib 沒有這欄:沒綁交易所以外的 gated 列都當閘中,撐它的還有金額就算
    if (cs.some((c) => c && funded(c.strategy) && (newLib ? c.gated === true : !row.unrouted))) {
      gate.push(trCanonKey(k));
      const rd = row.wait_reduce === true ? trCfWaitReduce(cs, sending, st, row.wait_used) : null;
      if (rd) reduce[trCanonKey(k)] = rd;
    } });
  return { wait, gate, anchor, reduce };
}
/* 等新訊號的那一列(快照帶 wait_reduce,lib 只被訊號閘擋)這一輪會不會減倉(spec wait-signal-allow-reduce §2、§2a;照 lib/portfolio aggregate_portfolio,後端 a8b81ca7)。
   都跟 resume 那時比(貢獻列的 wait_position 記錄值、wait_amount 當時的金額),不跟上一輪:
   閘中的那支 曝險 = 新金額 × 現在訊號;比 wait_amount × wait_position 大 → 變大;訊號 ≤ 90% 記錄值或金額比當時低、而且曝險比較小 → 縮小。
   方向變了(含 0)那支的閘解開;全部都解開 → { kind: "lift" }(照一般列)。有縮小、沒有變大 → { kind: "shrink", room }(往淨目標減:同方向而且更小才下,trCfWaitTarget)。
   room = 縮了的每一支「自己縮的量(then − now)− 快照貢獻列的 wait_released(替它放行過的)」扣到 0 為止再加總(同 lib);快照沒有 wait_released 的舊 lib 才用縮量加總減 wait_used:
   減的量最多到這裡(Wei 12-05),鄰居的減倉、別支的超額不跟著減。啟動時是 0、現在也是 0 的那支 = 閘著沒變(lib 同一條)。
   沒被閘的鄰居自己減倉不放行(Wei 12-04 拿掉):只要還有一支閘著、沒有縮小,整個 key 照擋。缺記錄值或現在訊號 → null(照擋) */
function trCfWaitReduce(cs, sending, st, used) {
  const sig = (n, c) => { const s = st && st.states ? st.states[n] : null; return s && typeof s.position === "number" && isFinite(s.position) ? s.position : Number(c.position); };
  const SHRINK = 0.1;   // = lib/portfolio WAIT_REDUCE_MIN_SHRINK:訊號至少比記錄值小 10% 才算縮
  const sgn = (x) => (x > 0 ? 1 : x < 0 ? -1 : 0);
  let gated = 0, grow = false, shrink = 0, own = 0, perStrat = true;
  for (const c of cs) {
    if (!c || c.strategy == null || c.gated !== true) continue;
    const wp = Number(c.wait_position), wa = Number(c.wait_amount), pos = sig(c.strategy, c), amt = Number(sending[c.strategy]) || 0;
    if (!(amt > 0)) continue;   // 金額 0(調成 0 或移出):lib 整支跳過,不是閘中、也不算縮(稽核 B-7)
    if (c.wait_position == null || c.wait_amount == null || !isFinite(wp) || !isFinite(wa) || !isFinite(pos)) return null;
    if (sgn(pos) !== sgn(wp)) continue;
    gated++;
    const now = Math.abs(amt * pos), then = Math.abs(wa * wp);
    const rel = Number(c.wait_released);
    if (c.wait_released == null || !isFinite(rel)) perStrat = false;
    if (now > then + 1e-9) grow = true;
    else if ((Math.abs(pos) <= (1 - SHRINK) * Math.abs(wp) + 1e-12 || amt < wa) && now < then - 1e-9) {
      shrink += then - now;
      if (perStrat) own += Math.max(0, then - now - rel);
    }
  }
  if (!gated) return { kind: "lift" };
  const u = Number(used);
  // 每支各自扣:max(0, 這支的縮量 − 替它放行過的 wait_released) 加總(lib _wait_books,第五輪複稽 P2-2);舊 lib 沒有 wait_released → 加總後減 wait_used
  const room = perStrat ? own : Math.max(0, shrink - (isFinite(u) && u > 0 ? u : 0));
  return shrink > 0 && !grow ? { kind: "shrink", room } : null;
}
/* 等新訊號那一列這一輪對帳器要去的目標(trCfWaitReduce 的結果;full = 沒有閘時的淨目標,as = 帳上,lot = 口數列)。不會動 → null。
   shrink:淨目標跟帳上同方向而且更小才去(lib _wait_reduces),越過 0 或反向整列不動;往淨目標最多走 rd.room(口數往下取整,lib _wait_reduce_cap);lift:照一般列 */
function trCfWaitTarget(rd, full, as, lot) {
  if (!rd) return null;
  if (rd.kind === "lift") return full;
  if (!(as && full * as > 0 && Math.abs(full) < Math.abs(as))) return null;
  const room = lot ? Math.floor((rd.room || 0) + 1e-9) : rd.room || 0, step = Math.min(Math.abs(as) - Math.abs(full), room);
  return step > 0 ? as - Math.sign(as) * step : null;
}
// 帳上各標的的現價(交易所回報的 mark_price):只有 live 策略持有、沒有預覽收盤價的標的,用它換算數量
function trMarks(r) {
  const out = {};
  trVenueIds(r).forEach((id) => { const e = trLiveEntry(r, id); if (!e || !e.ok || !e.positions) return;
    Object.keys(e.positions).forEach((s) => { const p = e.positions[s] || {}, k = trTwBroker(id) ? trTwFutCanon(s) : trCanonSym(s);
      if (typeof p.mark_price === "number" && isFinite(p.mark_price) && p.mark_price > 0) out[k] = p.mark_price; }); });
  return out;
}
/* 一個標的的錢 → 下單單位:台指期列本來就是口;台股以「股」、不足 1 股捨去(買不起的那一股不算);股票永續(stock = trUsPerp)
   也寫「股」但照交易所的小數股、不捨去;其餘以顆。沒有價格 = null(呼叫端照錢寫,不湊一個像數量的數) */
function trCfQty(sym, money, px, stock) {
  const k = trCanonSym(String(sym).replace(/@spot$/i, ""));
  if (!(px > 0)) return null;
  const q = Math.abs(money) / px;
  if (TR_TWSTOCK_RE.test(k)) { const sh = Math.floor(q + 1e-9); return { n: sh, text: trFmt(sh), unit: "tr.cf.unitShares" }; }
  return { n: q, text: trQtyFmt(q), unit: stock ? "tr.cf.unitShares" : "tr.cf.unitCoins" };
}
/* 框裡的一支策略這一刻空手:Type A 部位 0(只能做多的負部位同 trClientTargets 壓成 0)、投資組合沒有一檔持有(trTypeC 的 n,現貨負權重已壓 0) */
function trCfFlat(s, n) {
  const tc = trTypeC(s, n);
  if (tc) return tc.n === 0;
  if (!s || typeof s.position !== "number") return false;
  return s.position === 0 || (s.position < 0 && trCfLongOnly(s, n));
}
// 只能做多:現貨,或路由到模擬交易的台股現股(trTwCash)。合約判不出能不能做空,算不是
function trCfLongOnly(s, n) {
  const x = TR.list.find((y) => y.name === n) || {};
  if (((s && s.market) || x.market) === "spot") return true;
  const tc = trTypeC(s, n), paper = trPaperOf(n), keys = tc ? tc.keys : s && s.symbol ? [s.symbol] : [];
  return keys.length > 0 && keys.every((k) => trTwCash(k, paper));
}
/* 框的內容(純計算,畫面在 trCfOpen)。o = { r, stored, sending, firing, contractsBefore, contractsAfter, mine, gates, covered(sym, 撐它的策略), lot(sym), lastAt }
   回 { kind: "orders" | "changes", rows: [...], zones: [...], st }:
     orders  = [{ sym, side: "buy"|"sell", lots?, qty?, money, z, by }](會送單:新目標 − 帳上,過了下單門檻才列;門檻同部位表 sigRow)
     changes = [{ sym, was, now, lots, qty?, z, by }](目標有變的,口數列比取整後的口數);by = 撐這一列的策略
   下一輪對帳器先不動的標的(trCfHolds)照它:等新訊號的不列單;等第一個訊號、又算不出(沒有預覽)的那幾檔目標不知道,兩種都不列。
   其他算不出的(過了等待窗、舊 lib)沒有貢獻:對帳器只算有 state.json 的,帳上那些檔下一輪照樣賣,照列。
   回傳另帶 held = {wait: [這一輪不動、沒列單的標的], names: [在等的策略], gate: [被訊號閘擋下的標的]}(框的說明句用) */
function trCfRows(o) {
  if (!TR_AS_SAVED) return trAsSaved(() => trCfRows(o));
  /* 被換掉、帳上還撐著的那段(同 lib/portfolio _first_signal_targets):離開的成員(沒金額、或自己又在等)只算帳上 as 扣掉留下成員那份之後
     還有的,同號且不超過;閘中的離開成員自己的目標沒到帳,取剩下的全部。快照已在窗內(an.inWin)就從它的 frozen 接著扣這次才離開的 */
  function trCfHold(an, sending, ws, as, acct) {
    const within = (v, room) => (v * room <= 0 ? 0 : Math.abs(v) <= Math.abs(room) ? v : room), val = (c) => (isFinite(Number(c.contribution)) ? Number(c.contribution) : 0);
    const cs = an.contributors.filter((c) => c && c.strategy != null && an.cohort.indexOf(c.strategy) < 0).sort((a, b) => (String(a.strategy) < String(b.strategy) ? -1 : 1));
    const back = (c) => ws.indexOf(c.strategy) >= 0, leaving = (c) => !(Number(sending[c.strategy]) > 0) || back(c);
    if (an.inWin) {
      // 讀帳模式:帳上少了(手動平倉、標記價)那段跟著縮,只縮不長(同 lib 每輪以上一輪其他成員那份夾)
      const f0 = acct ? within(an.frozen, as - cs.reduce((a, c) => a + val(c), 0)) : an.frozen;
      let room = as - cs.reduce((a, c) => a + val(c), 0) - f0, hold = f0;
      cs.filter(leaving).forEach((c) => { room += val(c); const x = within(val(c), room); room -= x; hold += x; });
      return hold;
    }
    let room = as - cs.filter((c) => !leaving(c)).reduce((a, c) => a + val(c), 0), hold = 0;
    const take = (v) => { const x = within(v, room); room -= x; hold += x; };
    take(cs.filter((c) => leaving(c) && !back(c) && c.gated !== true).reduce((a, c) => a + val(c), 0));
    cs.filter((c) => back(c) && c.gated !== true).forEach((c) => take(val(c)));
    if (cs.some((c) => leaving(c) && c.gated === true)) { hold += room; room = 0; }
    return hold;
  }
  const st = trCfStates(o.r, o.stored, o.sending, o.contractsAfter);
  const known = (am) => { const x = {}; Object.keys(am).forEach((n) => { if (st.missing.indexOf(n) < 0) x[n] = am[n]; }); return x; };
  const before = trAsSaved(() => trClientTargets(known(o.stored), st.states, o.contractsBefore), false), after = trClientTargets(known(o.sending), st.states, o.contractsAfter);
  const holds = trCfHolds(o.r, o.stored, o.sending, o.contractsAfter, st), gated = new Set(holds.gate), blind = new Set();
  Object.keys(holds.wait).forEach((k) => { if (holds.wait[k].some((n) => st.missing.indexOf(n) >= 0)) blind.add(k); });
  const held = { wait: [], names: [], gate: [] }, hit = (a, k) => { if (a.indexOf(k) < 0) a.push(k); };
  // 區(單位)跟部位表同一個判法:只看撐這個標的的那幾支策略的計價(trContribs)
  const qmap = trQuoteMap() || {}, cs0 = trAsSaved(() => trContribs(known(o.stored), st.states, o.contractsBefore), false), cs1 = trContribs(known(o.sending), st.states, o.contractsAfter);
  const zoneOf = (sym) => { const cs = (cs1[sym] || []).concat(cs0[sym] || []); return trSymZone(sym, cs.map((c) => qmap[c.name]), cs.map((c) => trSrcMarket(o.r, c.name))); };
  // 每列的貢獻策略(移出的只在 cs0):表頭時間只看這幾支用的預覽
  const by = (sym) => (cs1[sym] || []).concat(cs0[sym] || []).map((c) => c.name);
  const marks = trMarks(o.r || {}), priceOf = (sym) => { const k = trCanonSym(sym.replace(/@spot$/i, "")); return st.px[k] || marks[k] || marks[trCanonSym(sym)] || st.pvPx[k] || null; };
  const rows = [];
  if (o.firing) {
    /* 休市中的台股:對帳器留到開盤(lib/portfolio._paper_tw_closed_keys、lib/order_paper._check_session),同部位表的 trTwClosedKeys 與補齊那句的 trTwSessionOpen。
       照列但標 closed、排最後,不算進「下一輪要送的 N 筆」 */
    const r0 = o.r || {}, twShut = !trTwSessionOpen(Date.now(), r0.tw_trading_day), twHeld = trTwClosedKeys(r0.last_reconcile);
    const twClosed = (sym) => TR_TWSTOCK_RE.test(trCanonSym(sym.replace(/@spot$/i, ""))) && (twShut || twHeld.has(sym));
    const syms = Object.keys(after).concat(Object.keys(o.mine).filter((k) => o.mine[k])).filter((k, i, a) => a.indexOf(k) === i && o.covered(k, by(k)) && !trUsNoAuto(o.r, k, by(k)));
    syms.forEach((sym) => {
      // 新成員算不出(沒預覽):下一輪 = 其他成員這次存的 + 被換掉的那段,照算。基準未寫／pending 時對帳器整檔不動(沒有 anchor),
      // 目標不知道:不列單(框的標題照 trCfWillOrder)
      const an0 = holds.wait[sym] ? holds.anchor[sym] : null, an = blind.has(sym) ? an0 : null, ws = holds.wait[sym] || [], lot = o.lot(sym);
      if (blind.has(sym) && !an) { if (o.mine[sym] || after[sym]) { hit(held.wait, sym); ws.forEach((n) => hit(held.names, n)); } return; }
      const as = o.mine[sym] || 0, frozen = an0 ? trCfHold(an0, o.sending, ws, as, !(o.r && o.r.self_ledger === true)) : 0, froze = lot ? Math.round(Math.abs(frozen)) > 0 : Math.abs(frozen) >= 1;
      const others = an ? (cs1[sym] || []).filter((c) => ws.indexOf(c.name) < 0 && an.cohort.indexOf(c.name) < 0).reduce((a, c) => a + c.v, 0) : 0;
      // 窗內目標夾在 [帳上, 其他成員要的] 與 [帳上, 同一輪沒有等待時的目標(after)] 之間:不會比沒有它時多買或反向
      const settle = (x) => { const y = /@spot$/.test(sym) ? Math.max(0, x) : x; return lot ? trLotsTarget(y).lots : y; }, base = an ? settle(others) : 0;
      const full = after[sym] || 0, clamp = (x, lo, hi) => Math.min(Math.max(x, Math.min(lo, hi)), Math.max(lo, hi));
      const raw = an ? clamp(clamp(settle(others + frozen), base, as), full, as) : full;
      const actsAt = (x) => { const g = lot ? null : trGateSide(o.gates[sym], x, as); return lot ? Math.round(Math.abs(x - as)) > 0 : Math.abs(x - as) >= (g ? g.usd : 10); };
      const ts0 = lot ? trLotsTarget(raw).lots : raw;
      // 等新訊號的標的:這一輪會減倉就照減倉後的目標列單(只減不加,trCfWaitTarget),不然整列不動
      const wt = gated.has(sym) ? trCfWaitTarget(holds.reduce[sym], ts0, as, lot) : null;
      const ts = wt == null ? ts0 : wt, d = ts - as, acts = actsAt(ts);
      // 閘中的標的照點名,這次差額不夠下單也算:用戶要知道它還在等新訊號(0.1.29 Mac 實測只講了台股)
      if (gated.has(sym) && (wt == null || !acts)) { if (actsAt(ts0) || Math.abs(ts0) > 0 || as) hit(held.gate, sym); return; }
      if (!acts) { if (ws.length && o.mine[sym] && (froze || !an0)) { hit(held.wait, sym); ws.forEach((n) => hit(held.names, n)); } return; }
      const row = { sym, side: d > 0 ? "buy" : "sell", money: Math.abs(d), z: zoneOf(sym), by: by(sym),
        venues: by(sym).map((n) => trSavedRoute(n, o.r)).filter((v, i, a) => v && a.indexOf(v) === i) };   // 存檔後送到哪幾家(混了兩家時標模擬)
      if (lot) row.lots = Math.round(Math.abs(d));
      else { const q = trCfQty(sym, d, priceOf(sym), trUsPerp(o.r, sym, by(sym))); if (q && q.n === 0) return; row.qty = q; }
      if (twClosed(sym)) row.closed = true;
      rows.push(row);
    });
    rows.sort((a, b) => ((a.closed ? 1 : 0) - (b.closed ? 1 : 0)) || (a.side === b.side ? 0 : a.side === "buy" ? -1 : 1) || (a.sym < b.sym ? -1 : a.sym > b.sym ? 1 : 0));
    return { kind: "orders", rows, st, held };
  }
  Object.keys(before).concat(Object.keys(after)).filter((k, i, a) => a.indexOf(k) === i && !blind.has(k)).forEach((sym) => {
    const lot = o.lot(sym), was = before[sym] || 0, now = after[sym] || 0;
    const same = lot ? trRoundLots(was) === trRoundLots(now) : Math.round(was) === Math.round(now);
    if (same) return;
    const row = { sym, was: lot ? trRoundLots(was) || 0 : was, now: lot ? trRoundLots(now) || 0 : now, lots: lot, z: zoneOf(sym), by: by(sym), held: !!o.mine[sym] };
    // 不會自動下單的美股列只寫金額:不換數量、也不算預覽撐的列(表頭不寫依哪一根),同網頁 pfUsNoAuto
    if (trUsNoAuto(o.r, sym, by(sym))) row.noAuto = true;
    else if (!lot) row.qty = now > 0 ? trCfQty(sym, now, priceOf(sym), trUsPerp(o.r, sym, by(sym))) : null;
    rows.push(row);
  });
  rows.sort((a, b) => ((b.was ? 1 : 0) - (a.was ? 1 : 0)) || (a.sym < b.sym ? -1 : a.sym > b.sym ? 1 : 0));
  return { kind: "changes", rows, st, held };
}
/* 讀帳失敗時帳上的數字不能拿來減:trLivePositions 跳過 ok === false 的交易所,算出來是空的,整份目標會被列成買進(同網頁 pfCfBookBad)。
   對帳器用帳本在比(self_ledger 且快照有 ledger)或快照比讀帳新時,trBook 走的不是這份,數字是對的 */
function trCfBookBad(r) {
  if (!trVenueIds(r).some((id) => { const e = trLiveEntry(r, id); return !!e && e.ok === false; })) return false;
  const last = r.last_reconcile || null, led = last && last.ledger && typeof last.ledger === "object";
  if (r.self_ledger === true && led) return false;
  return !(last && (trMs(last.ts) || 0) > (trMs(r.account && r.account.read_at) || 0));
}
// 開著的存金額框(trCfTick 看它要不要翻面)
const TR_CF = { cur: null };
/* 策略頁金額框的輸入格(trCfOpen 的 o.input):加密「金額」＋幣別、台股「金額」TWD、台指期「口數」(機器能換合約才出合約下拉)。
   iv = { raw, ct } 由這裡寫;每次打字／換合約叫 onChange。Enter 只在 enterOk() 為真時等於按主鈕(不會下單的那一型、主鈕可按)。
   refEl = 輸入格下面那一行(換算量,trCfOpen 的 paintBody 寫) */
function trCfField(inp, iv, refEl, onChange, enterOk) {
  const w = trEl("div", "fld cf-in-fld"), lots = inp.kind === "lots", z = lots ? null : trZoneOf(inp.name);
  const unit = lots ? t("tr.lotsUnit") : z && z !== TR_ZONE_UNKNOWN && z !== TR_ZONE_LOTS ? z : "";
  const lab = trEl("label", "fld-l", lots ? t("tr.lotsAria") : t("tr.col.amount")); lab.htmlFor = "cf-in";
  const row = trEl("div", "cf-in-row"), i = trEl("input", "amt-in cf-in"), err = trEl("p", "cf-in-err");
  i.id = "cf-in"; i.type = "text"; i.inputMode = lots ? "numeric" : "decimal"; i.autocomplete = "off"; i.spellcheck = false; i.value = iv.raw;
  err.id = "cf-in-err"; err.hidden = true;
  const bad = () => { const v = lots ? trParseLots(iv.raw) : trParseAmount(iv.raw); return iv.raw.trim() !== "" && v == null; };
  const paintErr = () => { const b = bad(); err.hidden = !b; err.textContent = b ? t(lots ? "tr.badLots" : "tr.badAmount") : "";
    if (b) i.setAttribute("aria-describedby", "cf-in-err"); else i.removeAttribute("aria-describedby"); i.setAttribute("aria-invalid", b ? "true" : "false"); };
  i.addEventListener("input", () => { iv.raw = i.value; paintErr(); onChange(); });
  i.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); if (enterOk()) $("del-ok").click(); } });
  row.appendChild(i);
  if (unit) row.appendChild(trEl("span", "cf-in-unit", unit));
  if (lots && trCtGate(inp.name)) {
    const cur = trCtStored(inp.name), sw = trEl("span", "set-selw cf-in-ct"), sel = trEl("select", "set-sel");
    Object.keys(TR_TXF_SPECS).forEach((k) => { const op = trEl("option", "", t(TR_TXF_SPECS[k].prod)); op.value = k; sel.appendChild(op); });
    sel.value = iv.ct || cur;
    const aria = () => sel.setAttribute("aria-label", t("ct.aria", { prod: t(TR_TXF_SPECS[sel.value].prod) }));
    aria();
    sel.addEventListener("change", () => { iv.ct = sel.value === cur ? null : sel.value; aria(); onChange(); });
    sw.appendChild(sel); row.appendChild(sw);
  }
  w.append(lab, row, err);
  if (refEl) w.appendChild(refEl);
  paintErr();
  return w;
}
/* o = { names, stored, acct, owner, opener, source, onCancel, onSaved, input, from, err }。stored 傳 trBase()(雲端存完等回報時是送出的那一份)。
   o.acct = 畫 names、stored 那一刻看的帳戶(多帳戶;單帳戶 null)。表畫好之後帳戶可能被解除、畫面退回別的帳戶,而 names、stored 還是舊那一欄:
   開框與按下時各比一次,不是同一個就不送。策略組合頁、多帳戶一定要帶,沒帶就不送;其他沒帶 = 現在這個。o.owner = 那一刻是誰(trOwnerEp),一起比
   o.source === "optimize"(優化分頁「套用金額」;portfolio.js mgApply 先把建議寫進 edits 再叫這裡):同一個框、同一條規則(§7-3);
   取消時 o.onCancel 把 edits 放回去。存好之後 o.onSaved(sending, stored)。
   o.input = { name, initial, kind: "amount" | "lots" }(策略頁頭的主鈕,spec strategy-page-autotrade §5):表頭前面多一個輸入格,
   送出的是「已存的整份 + 這一支」(sendingNow),策略組合頁其他支沒存的草稿、勾選、換合約都不跟著送,存成功也只清這一支;
   存失敗重開同一個框、輸入值留著,原因在框底(o.err)——框關掉的話錯誤會落在用戶看不到的策略組合頁。
   o.from === "sp"(策略頁發起,含「有帳戶、沒路由」的〔儲存〕):成功後 picker 與換合約草稿不動 */
/* o.auto(spec connect-autosave §2-3):配置頁〔連接帳戶〕之後的自動儲存——守門全照走,只是不出框:送出才回 "sent",其餘(擋下)回 undefined;
   每一步帶 if_idle(對帳器活著時機器回 RECONCILER_ALIVE、什麼都不寫,o.onBusy)、被拒走 o.onFail;不搶焦點 */
function trCfOpen(o) {
  const S = TR, cloud = S.env === "cloud", opt = o || {}, inp = opt.input || null, stored = opt.stored, opener = opt.opener || null, sp = opt.from === "sp" || !!inp;
  if (!TR.listLoaded || (!inp && Object.keys(TR.bad).length)) return;   // 有輸入格時只看這一格,策略組合頁別支的壞字不擋
  if (!stored || trStored() === null || trCfgUnread(trReport())) return;   // 讀不到金額設定:兩邊都不給存
  if (cloud && (!(S.st && S.st.alive) || trCfgUnread(trReport()))) return;   // 讀不到新狀態 / 設定不給存(儲存鈕已經 disabled;這裡是第二道)
  const acct = opt.acct === undefined ? trPoAcctHere() : opt.acct, onS = (f) => (TR === S ? f() : trWith(S, f)), owner = opt.owner === undefined ? trOwnerEp(S) : opt.owner, sameOwner = () => trSameOwner(S, owner);
  const sameAcct = () => sameOwner() && onS(() => trPoSameAcct(trReport(), acct, trPoAcctHere()) && !(S.view === "po" && trPoUnread(TR, trReport())));
  const acctName = !acct ? null : onS(() => trPoName(TR, trReport(), acct));
  const gone = () => !!acct && onS(() => trAcctGone(trReport(), acct)), goneText = (other) => (!sameOwner() ? trOwnerText(S, owner, "save") : gone() ? t("macct.goneUnsaved", { name: acctName }) : t(other));
  // 取消時把草稿放回去(優化的套用金額):帳戶已經不是那個就不放
  const cancel = () => { if (opt.onCancel && sameAcct()) opt.onCancel(); };
  // 沒送出去、框裡也還沒講過:解除了、換了人 → 草稿已丟,儲存列留一句(paintBar 念);其他(回報這一份沒帶清單)→ 草稿留著、可以再按
  const refuseAcct = () => {
    const say = goneText("macct.changedSave");
    if (!sameOwner()) trSigninGone(S, owner);
    else { onS(trPoGone); if (gone()) trPoSay(S, say); else { if (S.save !== "saving") S.save = "failed"; S.saveErr = say; S.saveErrAcct = acct; S.saveStray = onS(() => trPoUnread(TR, trReport())); srSay(say); } }
    S.sig.cfg = null; if (TR === S && S.open && S.view === "po") poPaintCfg();
    if (opt.auto) { if (typeof opt.onSkip === "function") opt.onSkip(); } else if (typeof opt.onFail === "function") opt.onFail(say);
  };
  const poMulti = S.view === "po" && trMulti(trReport());
  if (!sameAcct() || (poMulti && !opt.auto && opt.acct === undefined)) { if (opt.onCancel) opt.onCancel(); refuseAcct(); return; }
  // 底稿跟畫表那一刻不同了:換成現在的再開框,表也重畫(改過的那幾格是草稿,留著)
  const fresh = () => onS(() => ({ names: sp && !inp ? trNamesOf(null) : trNames(), stored: trBase() }));
  if (trBaseMoved(stored)) { S.sig.cfg = null; if (S.open && S.view === "po") poPaintCfg(); trCfOpen(Object.assign({}, opt, fresh())); return; }
  // 輸入格:raw = 用戶打的字;ct = 框裡下拉選的合約(null = 存著的那個)
  const iv = inp ? { raw: inp.initial == null ? "" : String(inp.initial), ct: inp.ct || null } : null;
  const ivVal = () => (inp.kind === "lots" ? trParseLots(iv.raw) : trParseAmount(iv.raw));
  const sendingNow = () => { const v = ivVal(); return Object.assign({}, stored, { [inp.name]: v == null ? Number(stored[inp.name]) || 0 : v }); };
  // 換合約的判讀(trCt / trCtPayload / trRowTxfNew)讀 TR.ct.edits:有輸入格時換成只有框裡那一支的選擇,策略組合頁那份不算進來
  const ctView = (f) => { if (!inp) return f(); const keep = S.ct; S.ct = Object.assign({}, keep, { edits: iv.ct ? { [inp.name]: iv.ct } : {} }); try { return f(); } finally { S.ct = keep; } };
  const stP = trPoSt(S), pendH = trPendHere(stP && stP.report), mayFire = trMayFire(stP, pendH), old = (n) => Number(stored[n]) || 0;
  /* 從策略頁開、這支還沒在策略組合裡:標題＝主鈕講「加到策略組合／加入並下單」,不然用戶不知道金額存去哪(canon confirm-modal;spec p3-0160 §4b) */
  const addNew = !!inp && sp && !(inp.name in stored);
  /* 開框那一刻沒在跑、沒暫停、下得了(spView addStart):講「加入並啟動下單」,存完接著開啟動框(spec add-then-start-0160 A-1;承諾跟行為綁在一起:
     存完接不接看的是按下去那一刻鈕上寫的字,見 onSaved 的 chain) */
  const addKey = (fire) => (fire ? "sp.cf.addFire" : inp && inp.addStart ? "sp.cf.addStart" : "po.add");
  const okText = (fire) => t(addNew ? addKey(fire) : fire ? "tr.cf.titleFire" : "tr.save");
  let names, sending, removed, ctAll, ctPending, joined, swappedNs, blankNew = [];
  const arrow = (dd, was) => { dd.append(trEl("span", "was", was), trEl("span", "arr", "→")); };
  const cfRow = (cls, label, dd) => { const r = trEl("div", "cf-row" + (cls ? " " + cls : "")); r.append(trEl("dt", "", label), dd); return r; };
  // 口數列:下方小字寫商品名與名目(框裡沒有標的欄,商品名只能放這裡;§9.8)。0 口只寫商品名
  const lotsRef = (sp, v, from) => { const m = v > 0 ? trTxfRefMoney(sp, v, trTxfPrice()) : null, ref = trEl("span", "cf-ref");
    if (from) ref.append(trEl("span", "", t(from.prod)), trEl("span", "arr", "→"));
    ref.append(m == null ? t(sp.prod) : t("tr.txfConfirmRef", { prod: t(sp.prod), amt: trFmt(Math.round(m)) })); return ref; };
  const list = (ns) => ns.map(trDisplay).join(LANG === "zh" ? "、" : ", ");
  /* 不隨報告變的那一段(表下):策略層的變動與擋下的原因。改金額的列已經在上面那張標的表,這裡只放標的表講不出來的——
     移出(· 平倉)、加入但金額 0、換合約(大台 → 微台 · 舊合約平倉)。口數格留空、模擬交易台股往上加、雲端讀不到／壞值、匯率舊。
     有輸入格時隨打字重算(derive),所以是一個容器、不是 fragment */
  const extra = trEl("div", "cf-extra");
  let hold0 = null, stratRows = [], blank = [], blocked = false, haltNote = false, paperCashKey = null;
  const keepsPos = (n) => { if (!hold0) return false; const ks = trCfSymsOf(n, (hold0.r0.states || {})[n], hold0.ct);
    return !!ks && ks.length > 0 && ks.every((k) => hold0.keys.indexOf(k) >= 0); };
  const derive = () => ctView(() => {
  names = inp ? Object.keys(stored).concat(inp.name in stored ? [] : [inp.name]) : opt.names;
  blankNew = inp ? [] : names.filter((n) => trBlankNew(n, stored, TR.edits, TR.raw) || (!(n in stored) && trUsSaveRefused(trReport(), n)));   // 存檔前算好:清掉 edits／raw 之後判不出
  sending = inp ? sendingNow() : trSendAmounts(S.env, names.filter((n) => blankNew.indexOf(n) < 0), stored, TR.edits, trListNames()); removed = trRemoved(stored, sending);
  ctAll = trCtPayload(Object.keys(sending)); ctPending = Object.keys(sending).some((n) => { const c = trCtStored(n); return !!c && trCt(n) !== c; });
  joined = Object.keys(sending).filter((n) => !(n in stored));
  swappedNs = Object.keys(sending).filter((n) => { const f = trCtStored(n); return !!f && f !== trCt(n); });
  extra.textContent = "";
  // 這支的標的這一輪全被對帳器先不動(等新成員的第一個訊號、或等新訊號):存了不會平倉,不標
  hold0 = (() => { if (!mayFire) return null; const r0 = trReport() || {}, ct = Object.assign({}, trContracts(), ctAll || {});
    const h = trCfHolds(r0, stored, sending, ct, trCfStates(r0, stored, sending, ct)); return { keys: Object.keys(h.wait).concat(h.gate), ct, r0 }; })();
  // 輸入格那一支金額還是 0(剛打開、還沒打字):不出「名字 0 加入」那一列——框標題與頁首已經講過是哪一支
  stratRows = removed.concat(joined.filter((n) => !(Number(sending[n]) > 0) && !(inp && n === inp.name)), swappedNs.filter((n) => removed.indexOf(n) < 0));
  if (stratRows.length) {
    const dl = trEl("dl", "cf-rows cf-amt cf-strat");
    stratRows.filter((n, i, a) => a.indexOf(n) === i).forEach((n) => {
      const dd = document.createElement("dd"), was = old(n);
      if (removed.indexOf(n) >= 0) {
        if (was > 0) arrow(dd, trFmt(was));
        dd.appendChild(trEl("span", "tag", mayFire && was > 0 && trStratHeld(n) === true && !keepsPos(n) ? t("tr.cfTagRemove") + " · " + t("tr.cfTagClose") : t("tr.cfTagRemove")));
        dl.appendChild(cfRow("", trDisplay(n), dd)); return;
      }
      const now = Number(sending[n]) || 0, from = trCtStored(n), sp = trRowTxfNew(n), swapped = !!from && from !== trCt(n);
      dd.append(trEl("span", "n", trFmt(now)));
      if (!(n in stored)) dd.appendChild(trEl("span", "tag", t("tr.cfTagAdd")));
      const close = trCloseTag(was, now, mayFire && !keepsPos(n), trStratHeld(n)); if (close) dd.appendChild(trEl("span", "tag", close));
      const ctClose = trCtCloseTag(n, sending, stored); if (ctClose) dd.appendChild(trEl("span", "tag", ctClose));
      if (sp) dd.appendChild(lotsRef(sp, now, swapped ? TR_TXF_SPECS[from] : null));
      dl.appendChild(cfRow("", trDisplay(n), dd));
    });
    extra.appendChild(dl);
  }
  // 口數格留空(7-2):會存成 0、這支不會下單——點名講一次,不擋(有輸入格時留空就停用主鈕,不走這句)
  const zeroed = Object.keys(sending).filter((n) => !(sending[n] > 0) && Number(stored[n]) > 0);
  blank = inp ? [] : trBlankLots(Object.keys(sending), TR.raw, trRowTxfNew, zeroed);
  if (blank.length) extra.appendChild(trEl("p", "cf-zeroed", t("tr.saveBlankLots", { names: blank.map(trDisplay).join(LANG === "zh" ? "、" : ", ") })));
  // 模擬帳戶台股超過可用額度(spec paper-tw-cash-short §3):只提醒、不擋。輸入格那一支講這一格最多填多少,其餘講整個台股的上限
  { const pc = trPaperCapOf(sending), left = inp ? (inp.tw ? trPaperCapLeft(pc, inp.name) : null) : null;
    paperCashKey = inp ? (left == null ? null : left > 0 ? "tr.cfPaperCashLeft" : "tr.cfPaperCashNone") : pc && pc.over ? "tr.cfPaperCashOver" : null;
    if (paperCashKey) extra.appendChild(cxMonoNums(trEl("p", "cf-zeroed cf-paper-cash"), t(paperCashKey, { cap: trFmt(pc.cap), left: trFmt(Math.max(0, left || 0)) }))); }
  const hid = cloud ? trHidden(names, stored, trListNames()) : [], badStored = cloud ? trBadStored(sending) : [];
  if (hid.length) extra.appendChild(trEl("p", "cf-note", t("tr.cloud.hidden", { n: hid.length })));
  if (badStored.length) extra.appendChild(trEl("p", "cf-block", t("tr.cloud.badStored", { names: list(badStored) })));
  // 模擬交易不支援的台股:不能往上加(配置分頁的輸入格擋一道;套用金額走這裡,同一道)
  const paperTw = Object.keys(sending).filter((n) => trPaperTw(n) && (Number(sending[n]) || 0) > old(n));
  if (paperTw.length) extra.appendChild(trEl("p", "cf-block", t("tr.pick.twd") + (LANG === "zh" ? "：" : ": ") + list(paperTw)));
  blocked = badStored.length > 0 || paperTw.length > 0;   // 存不進去(模擬帳戶超過 10 倍不再擋,#13)
  /* 換算用的是 7 天以上前存下的台幣匯率(登入失效／讀不到雲端):確認框講是哪一天的(稽核 r4 P2)。
     只在框裡真的有用匯率算出來的數時出(spec display-ccy §5.6):〔套用金額〕這次有換算(opt.fxConv),或出了模擬帳戶台股可用額度那一句 */
  { const fv = trFxView(); if (fv.cached && Date.now() - fv.cached > 7 * 86400000 && (paperCashKey || (opt.source === "optimize" && opt.fxConv === true))) extra.appendChild(trEl("p", "cf-note", t("tr.fxOld", { d: new Date(fv.cached).toISOString().slice(0, 10) }))); }
  // 暫停中(HALT,下單程式在跑):不開新倉,但減碼與平倉存了就會執行(§7-2),標題「儲存金額」藏住這件事,要講。
  // 凍結(halt.freeze)時什麼都不送,標題已經講完,不出句(稽核 0.1.27 batch2);那句減碼平倉照走在凍結時是假話。剛按啟動也不出
  const pausedNow = trExecState(stP) === "halted" && !trStartPending(pendH), frozen = pausedNow && trHaltFreeze(stP && stP.report);
  haltNote = !blocked && mayFire && pausedNow && !frozen;
  if (haltNote) extra.appendChild(trEl("p", "cf-note", t("tr.saveWarnHalted")));
  // 上一次從策略頁存失敗(重開的這個框):原因放框底,主鈕可以再按
  if (opt.err) { const eb = extra.appendChild(trEl("p", "cf-block", opt.err)), tb = typeof teamErrBtn === "function" ? teamErrBtn(opt.err, () => { eb.remove(); const ok = $("del-ok"); if (ok && !ok.disabled) ok.focus(); }, () => { delClose(false); trTeamReload(); }) : null; if (tb) eb.append(" ", tb); }
  });
  derive();

  /* 會隨報告變的那一段:標的表。開框就畫、不等草稿的預覽:拿當下手上的訊號／預覽算得出的列照列,算不出的那支不列也不講。
     標題只看會不會送單(trCfWillOrder),不看預覽到了沒——判不出單時照寫「儲存並下單」,表下一句講下一輪照最新訊號算 */
  const body = trEl("div", "cf-live"), cf = { S, sending, stored, body, blocked, sig: null };
  const relevant = (n) => (!(n in stored) && Number(sending[n]) > 0) || ((n in stored) && Number(sending[n]) !== old(n));
  // 輸入格下面那一行(單腳不送單時只寫換算量,不出表);台股每一腳都換算不到 1 股時 cf.noShare
  const refEl = inp ? trEl("p", "cf-ref cf-in-ref") : null;
  // 有輸入格時主鈕停用:空白、0、看不懂、跟存的一樣(沒換合約)、台股每一腳都不到 1 股
  const inOff = () => { if (!inp) return false; const v = ivVal(); if (v == null || !(v > 0)) return true;
    return (v === old(inp.name) && !iv.ct) || !!cf.noShare; };
  /* 框開著時 trCfTick 可能在另一個視角是 TR 的時候叫進來:那時借 trWith 換過去算。
     tick = 新報告到了:表不補畫(預覽晚到也不換上,版面不在游標底下跳),只有會不會送單翻面時才整個重畫——標題要跟著講「下單」 */
  const paintBody = (tick) => (TR === S ? (f) => f() : (f) => trWith(S, f))(() => ctView(() => trAsSaved(() => {
    const r = trReport() || {}, sP = trPoSt(S), firing = trCfFiring(sP, trPendHere(sP && sP.report)), recon = trHasAccount(r);
    const ctBefore = trContracts(), ctAfter = Object.assign({}, ctBefore, ctAll || {});
    const tgt0 = trClientTargets(sending, poPartStates(sending, r.states || {}), ctAfter);
    const bk = recon ? trBook(r, tgt0) : null, last = bk ? bk.last : null;
    const args = { r, stored, sending, contractsBefore: ctBefore, contractsAfter: ctAfter,
      mine: bk ? bk.mine : {}, gates: (last || {}).gates || {}, covered: (sym, names) => !recon || trSavedKinds(names, r).some((k) => trTradesSym(k, sym)),
      lot: (sym) => trIsLot(last, sym) || !!trTxfSpec(trCapitalCanon(sym.replace(/@spot$/, ""))) };
    // 第一次讀帳還沒回來、或讀帳失敗:帳上是空的不能拿來減,不列單、列目標「原 → 新」,表下講下一輪照最新訊號算
    const firstRead = firing && recon && (trFirstReadPending(r) || trCfBookBad(r));
    let m = firing && recon && !firstRead ? trCfRows(Object.assign({ firing: true }, args)) : null;
    const orders = !!m && m.rows.length > 0, held = (m && m.held) || { wait: [], names: [], gate: [] };
    if (!orders) m = trCfRows(Object.assign({ firing: false }, args));
    /* 存檔後會變的:金額;帳算不出單的時候(firstRead)再加金額沒變但路由、合約會變的(有金額才算),帳讀得到時列單那條已經算準。
       路由 "" 或沒有紀錄時對帳器不交易它,存了才開始;舊報告沒有 exchanges 判不出,不算。合約照框裡選的(ctView) */
    const ex = r.config && typeof r.config.exchanges === "object" ? r.config.exchanges : null;
    const moves = (n) => { if (relevant(n)) return true; if (!firstRead || !(n in stored) || !(Number(sending[n]) > 0)) return false;
      const to = ex ? trSavedRoute(n, r) : "", c0 = trCtStored(n);
      return (!!to && to !== (typeof ex[n] === "string" ? ex[n] : "")) || (!!c0 && trCt(n) !== c0); };
    // 會送就寫「下單」(canon):在跑、有帳戶、存檔後會變的那支這家下得了,就是「儲存並下單」,這一刻列不出單也照寫
    const fire = orders || Object.keys(sending).concat(Object.keys(stored)).some((n) => moves(n) && trCfWillOrder(n, m.st.states[n] || (r.states || {})[n], ctAfter));
    if (tick && fire === cf.firing) return;
    // 含新加入的(old 是 0):第一次加進組合、訊號空手時,這張表是框裡唯一會變的東西
    const amtOnly = Object.keys(sending).filter((n) => (Number(sending[n]) || 0) !== old(n));
    // 對帳器先不動的那句只講算得出的:等的那支沒有訊號、沒有預覽時整句不出(不留半句)
    const known = (ns) => ns.every((n) => m.st.missing.indexOf(n) < 0);
    const hw = held.wait.length && known(held.names) ? held.wait : [], hg = held.gate;
    const nextOn = fire && (!orders || m.st.missing.some(moves) || m.st.old.some(moves));
    // 移出或歸 0、判不出帳上有沒有部位、也沒列成賣單:標籤不能講(空手的人會看到假話),用一句講會發生什麼
    const sold = (n) => { const ks = trCfSymsOf(n, (r.states || {})[n], ctAfter); return orders && !!ks && ks.length > 0 && ks.every((k) => m.rows.some((x) => x.sym === k && x.side === "sell")); };
    const closeMaybe = fire && Object.keys(stored).some((n) => old(n) > 0 && !(Number(sending[n]) > 0) && trStratHeld(n) === null && !keepsPos(n) && !sold(n));
    const sig = JSON.stringify([fire, m, hw, hg, nextOn, closeMaybe, TR_TWN.v, trTxfPrice()]);
    if (sig === cf.sig) return; cf.sig = sig;
    body.textContent = "";
    // 單腳(加密、台指期)不送單:輸入格下面只寫換算量,不出「原 → 新」表(那一列就是輸入格本身)
    const oneLeg = !!inp && !!inp.oneLeg && !fire;
    // 台股:這一支自己的每一腳(金額 × 權重 ÷ 收盤)都不到 1 股才停用(同對帳器 trCatchShares 0 不下);空手、價格讀不到不擋
    cf.noShare = !!inp && !!inp.tw && (() => { const st0 = m.st.states[inp.name], v = ivVal(); if (!st0 || !(v > 0)) return false;
      const w = st0.weights && typeof st0.weights === "object" ? st0.weights : st0.symbol ? { [st0.symbol]: st0.position == null ? 1 : st0.position } : null;
      const legs = w ? Object.keys(w).filter((k) => Number(w[k]) > 0) : [];
      return legs.length > 0 && legs.every((k) => { const px = m.st.px[trCanonSym(k)]; return px > 0 && Math.floor(v * Number(w[k]) / px) < 1; }); })();
    if (refEl) {
      refEl.textContent = ""; const spIn = inp.kind === "lots" ? trRowTxfNew(inp.name) : null, vIn = ivVal();
      // 台指期沒有報價就不出(只剩商品名的那一行用戶看了不知道要做什麼);數字一律 mono,同框裡的下單列
      const mIn = spIn && vIn > 0 ? trTxfRefMoney(spIn, vIn, trTxfPrice()) : null;
      if (mIn != null) cxMonoNums(refEl, t("tr.txfConfirmRef", { prod: t(spIn.prod), amt: trFmt(Math.round(mIn)) }));
      else if (!spIn && oneLeg && vIn > 0) {
        /* 單腳不送單:換算的是「輸入的金額 ÷ 這一支標的的價」,不看訊號方向——訊號是空單或空手時表上沒有正的那一列,
           以前拿表上第一列算,空單策略(SOLUSDT 0 → -712)就整行不見(0.1.39 開發版實跑) */
        const ks = trCfSymsOf(inp.name, m.st.states[inp.name], ctAfter), k0 = ks && ks.length === 1 ? ks[0] : null, c0 = k0 ? trCanonSym(k0.replace(/@spot$/i, "")) : null;
        const px0 = c0 ? m.st.px[c0] || m.st.pvPx[c0] || trMarks(r)[c0] || null : null, q0 = k0 ? trCfQty(k0, vIn, px0, trUsPerp(r, k0, [inp.name])) : null;
        if (q0 && q0.n > 0) cxMonoNums(refEl, q0.text + " " + t(q0.unit));
      }
      refEl.hidden = !refEl.textContent;
    }
    const sub = trEl("p", "cf-sub");
    const zones = m.rows.map((x) => x.z).filter((z, i, a) => a.indexOf(z) === i), multi = zones.length > 1;
    const ccys = zones.map((z) => (z === TR_ZONE_LOTS ? t("tr.lotsUnit") : z === TR_ZONE_UNKNOWN ? t("tr.grpUnknown") : z)).join(LANG === "zh" ? "、" : ", ");
    if (!oneLeg && m.rows.length) {
      const nOpen = m.rows.filter((x) => !x.closed).length;
      // 全部台股都留到開盤(這一輪一筆都不送):表頭講開盤後要送,逐列不再標休市(稽核 0.1.27 batch2 P2-2)
      sub.textContent = (m.kind === "orders" ? t(nOpen ? "tr.cf.capOrders" : "tr.cf.capOrdersOpen", { n: String(nOpen || m.rows.length) }) : t(m.rows.length === 1 ? "tr.cf.capChangesOne" : "tr.cf.capChanges", { n: String(m.rows.length), ccy: ccys }));
      if (sub.textContent) body.appendChild(sub);
      const dl = trEl("dl", "cf-rows cf-amt"), mixed = m.kind === "orders" && m.rows.map((x) => x.venues || []).flat().filter((v, i, a) => a.indexOf(v) === i).length > 1;
      m.rows.forEach((x) => {
        const label = trEl("dt", ""), dd = document.createElement("dd"), sp = x.lots != null && x.lots !== false ? trTxfSpec(trCapitalCanon(x.sym.replace(/@spot$/, ""))) : null;
        const symText = sp ? t(sp.prod) : x.sym.replace(/@spot$/, ""), tw = sp ? "" : trTwName(x.sym);
        if (m.kind === "orders") label.appendChild(trEl("span", "side " + x.side, t(x.side === "buy" ? "tr.cf.buy" : "tr.cf.sell")));
        label.append(symText + (tw ? " " + tw : ""));
        const unit = (k, n) => " " + t(k === "lots" ? trLotsKey(n, "tr.lotsUnit", "tr.lotUnit") : k);
        if (m.kind === "orders") {
          dd.append(trEl("span", "n", x.lots != null ? trFmt(x.lots) + unit("lots", x.lots) : x.qty ? x.qty.text + unit(x.qty.unit) : trFmt(Math.round(x.money)) + (x.z && x.z !== TR_ZONE_UNKNOWN ? " " + x.z : "")));
          if (x.closed && nOpen) dd.appendChild(trEl("span", "tag", t("po.twClosedHold")));
          // 框裡的單跨了兩家:送到模擬交易的那幾列標「模擬交易」,混在〔實盤〕框裡才看得出不是真錢(設計稽核 r2 S6);只有一家照舊不標
          if (mixed && x.venues && x.venues.length && x.venues.every((v) => v === PAPER)) dd.appendChild(trEl("span", "tag", t("cx.paperShort")));
        } else {
          const f = (v) => (x.lots ? trLotsFmt(v) : trFmt(Math.round(v)));
          arrow(dd, f(x.was));   // 原本是 0 也寫「0 → 新值」(canon)
          dd.append(trEl("span", "n", f(x.now)));
          // 平倉只標讀過帳、這家下得了、帳上真的有部位的;第一次讀帳前不知道,不標
          const close = trCloseTag(x.was, x.now, fire, recon && !firstRead ? x.held : null); if (close) dd.appendChild(trEl("span", "tag", close));
          // 單位只有一種時寫在表頭,每列不重複(Wei 10-23)
          if (multi && !x.lots && x.z !== TR_ZONE_UNKNOWN) dd.appendChild(trEl("span", "ccy", x.z));
          if (x.lots) { if (sp) dd.appendChild(lotsRef(sp, x.now, null)); }
          else if (x.qty && x.qty.n > 0) dd.appendChild(trEl("span", "cf-ref", x.qty.text + unit(x.qty.unit)));
        }
        const row = trEl("div", "cf-row"); row.append(label, dd); dl.appendChild(row);
      });
      body.appendChild(dl);
    } else if (!oneLeg && amtOnly.length) {
      // 金額改了、但這一刻沒有一個標的的目標跟著變(訊號 0、或改的那支算不出,含新加入的):表上改列金額的「原 → 新」,不出一個空框
      sub.textContent = t(amtOnly.length === 1 ? "tr.cf.capAmountsOne" : "tr.cf.capAmounts", { n: String(amtOnly.length) }); body.appendChild(sub);
      const dl = trEl("dl", "cf-rows cf-amt");
      amtOnly.forEach((n) => { const dd = document.createElement("dd"), sp = trRowTxfNew(n), now = Number(sending[n]) || 0;
        arrow(dd, trFmt(old(n))); dd.append(trEl("span", "n", trFmt(now))); if (sp) dd.appendChild(lotsRef(sp, now, null));
        dl.appendChild(cfRow("", trDisplay(n), dd)); });
      body.appendChild(dl);
    }
    // 說明句只在表講不完時出,放表下(canon):列不出單、有策略算不出、用到不是最新那根的預覽
    if (nextOn) body.appendChild(trEl("p", "cf-note", t("tr.cf.nextRound")));
    if (closeMaybe) body.appendChild(trEl("p", "cf-note", t("tr.cf.closeMaybe")));
    // 一句最多點名三檔,其餘「和另外 N 檔」(同補齊那句 trCatchPlan)
    const syms = (ks) => { const ns = ks.map((k) => { const b = k.replace(/@spot$/, ""), sp = trTxfSpec(trCapitalCanon(b)), tw = sp ? "" : trTwName(k); return sp ? t(sp.prod) : b + (tw ? " " + tw : ""); });
      return ns.slice(0, 3).join(LANG === "zh" ? "、" : ", ") + (ns.length > 3 ? (LANG === "zh" ? "" : " ") + t("tr.opt.catchMore", { n: ns.length - 3 }) : ""); };
    if (hw.length) body.appendChild(trEl("p", "cf-note", t("tr.cf.held", { syms: syms(hw), names: list(held.names) })));
    if (hg.length) body.appendChild(trEl("p", "cf-note", t("tr.cf.gated", { syms: syms(hg) })));
    const title = t(addNew ? addKey(fire) : fire ? "tr.cf.titleFire" : "tr.cf.title"), named = acctName ? t("macct.namedTitle", { title, name: acctName }) : title;   // 多帳戶:標題寫是哪個帳戶
    if (cf.ctx && delCtx === cf.ctx) {
      $("del-title").textContent = named; $("del-ok").textContent = okText(fire); $("del-ok").disabled = blocked || inOff();
      const mk = $("del-mark"), paper = trCfPaperOnly(); mk.hidden = !fire; mk.className = "mode " + (paper ? "paper" : "real"); mk.textContent = fire ? t(paper ? "tr.mode.paper" : "tr.mode.real") : "";
    }
    cf.title = named; cf.firing = fire; cf.rows = m.rows.length + amtOnly.length; cf.notes = (nextOn ? 1 : 0) + (closeMaybe ? 1 : 0) + (hw.length ? 1 : 0) + (hg.length ? 1 : 0);
  })));
  paintBody();
  const frag = document.createDocumentFragment();
  if (inp) frag.appendChild(trCfField(inp, iv, refEl, () => {
    // 打字／換合約:整段重算(送出的這一份、表下、標的表),主鈕的停用跟著換
    derive(); cf.sending = sending; cf.blocked = blocked; cf.sig = null; paintBody();
    if (cf.ctx && delCtx === cf.ctx) $("del-ok").disabled = blocked || inOff();
    if (cf.gone) hold();
  }, () => !cf.firing && !$("del-ok").disabled));
  // 這支目前版的樣本外驗證沒過:輸入格下講事實,不寫建議、不上紅(canon confirm-modal;spec p3-0160 §4b)
  if (inp && opt.oosFail) frag.appendChild(trEl("p", "cf-in-ref cf-oos", t("sp.oosFail")));
  frag.append(body, extra);
  const anyChange = !!inp || cf.rows > 0 || cf.notes > 0 || stratRows.length > 0 || blank.length > 0 || !!paperCashKey || Object.keys(sending).some((n) => Number(sending[n]) !== old(n));
  // 框腳左邊的「到策略組合」(策略頁的輸入格框,台股沒有):關框、把已填的金額帶成草稿(poAdd)
  const link = inp && opt.toPo ? { label: t("po.addGo"), onClick: () => opt.toPo(ivVal()) } : null;
  const marked = () => { if (!S.just) S.just = { picked: {}, removed: {} }; envJustMark(S.just, stored, sending, Date.now()); if (!cloud) envPaintLocalDots(); else ENV.sig.side = null; trackFeature("portfolio_save"); };
  /* 多帳戶、這個帳戶還沒有能下的金額:存下去就會開始下單 → 換成「啟動「名稱」」框,選補齊或等新訊號(spec multi-account-manage §4.2) */
  const stA = S.view === "po" && !inp && !opt.auto && !blocked && !ctPending ? trWith(S, () => { const r = trReport(), id = trMulti(r) ? trPoAcct(r) : null; return id ? trSaveStarts(id, sending) : null; }) : null;
  if (stA) {
    trAskStart(opener, false, false, null, false, null, opt.err || null, { id: stA.id, name: stA.name, owner, stored, save: sending, onCancel: cancel, onSaved: (al) => {
      marked(); if (trAllocMulti(al)) trackEvent("macct_alloc", { env: cloud ? "c" : "l" });
      const away = trPoElsewhere(S, stA.id);
      if (S.a1 && !away) { if (joined.some((n) => S.a1.has(n))) trackFeature("po_add_saved"); joined.forEach((n) => S.a1.delete(n)); }
      if (S.picked && !away) blankNew.forEach((n) => S.picked.delete(n));
      if (!away) { S.edits = {}; S.raw = {}; S.ct.edits = {}; }
      S.saveErr = null; S.saveUnknownAt = 0; S.sig.cfg = null;
      if (cloud) { const rc = S.st && S.st.cloud; S.notApplied = null; S.notAppliedAcct = null; S.sentBefore = (S.allocInflight || {}).before || null; S.save = "sent"; S.sent = trAllocCol({ allocations: al }, stA.id, null); S.sentAcct = stA.id; S.sentAt = Date.now(); S.sentRep = rc && typeof rc.reported_at === "number" ? rc.reported_at : null; S.ct.sent = null; }
      else { S.save = null; if (!away) S.picked = null; }
      srSay(t(cloud ? "tr.cloud.pendAmounts" : "tr.saved"));
    } });
    return;
  }
  // 記號與框腳的交易所照要存的那個帳戶(多帳戶時整份回報有一個真錢就算真錢,會把模擬帳戶的框標成真錢);帳戶還沒進清單就照整份
  const inAcct = (o) => (acct ? trLensRun({ id: acct }, () => trCloudBox(o), () => trCloudBox(o)) : trCloudBox(o));
  const box = inAcct({
    own: false, title: cf.title, mark: cf.firing ? t(trCfPaperOnly() ? "tr.mode.paper" : "tr.mode.real") : null, markKind: trCfPaperOnly() ? "paper" : "real", lines: [], extra: frag,
    okDisabled: blocked || inOff(), ok: okText(cf.firing), opener, link, focus: inp ? "cf-in" : null,
    armMs: opt.err ? TR_CHANGED_ARM_MS : 0, dblGuard: true,   // 帶著原因重開的框:連點的第二下不算(同啟動框),不然沒看就存了
    onCancel: () => { TR_CF.cur = null; cancel(); }, wrapTitle: !!acctName,
    onOk: async () => {
      TR_CF.cur = null;
      if (cf.gone) return;   // 框裡講過了(主鈕也停用)
      if (!sameAcct()) { refuseAcct(); return; }
      if (inp && inOff()) return;   // Enter 與主鈕都走這裡:停用條件在送出那一刻再看一次
      const firedAt = cf.firing;
      const mine = () => TR === S && S.open && S.view === "po";   // 等回應的時候可能已經切到另一邊:那時不碰畫面
      const repaint = () => { S.sig.cfg = null; if (mine()) poPaintCfg(); };
      // 框開著的時候報告可能變成 config: null(主機讀不到設定):底稿已經不可信,不送(開框前那一道擋不到這段)
      if (trWith(S, () => trStored() === null || trCfgUnread(trReport()))) { repaint(); if (opt.auto && typeof opt.onSkip === "function") opt.onSkip(); return; }
      // 框開著時旗標可能被輪詢翻成 false(下單停了、主機程式舊):有待存的合約就不送,講原因
      /* 從策略頁存失敗:有輸入格就重開同一個框(輸入值、選的合約留著,原因在框底);沒有框可重開的(〔儲存〕直送)交給 onFail 畫在頁首。
         S.save／S.saveErr 照寫,回策略組合頁也看得到 */
      const failOut = () => {
        if (inp) { if (TR === S && $("del-scrim").hidden && $("cx-scrim").hidden) trCfOpen(Object.assign({}, opt, { owner, input: Object.assign({}, inp, { initial: iv.raw, ct: iv.ct }), err: S.saveErr })); }
        else if (typeof opt.onFail === "function") opt.onFail(S.saveErr);
      };
      /* 別的帳戶那一筆還沒落地:不送,講是哪一個(底稿是回報,這時存會把它寫回舊值)。那一筆還在送(「儲存中」)時不蓋掉它的記號,
         不然切回去看到的是這一句、還按得到儲存;句子只畫在這個帳戶(paintBar 的 failed) */
      const allocBusy = acct && !opt.auto ? trAllocBusy(S, acct, Date.now()) : null;
      if (allocBusy) { if (S.save !== "saving") S.save = "failed"; S.saveErrAcct = acct; S.saveErr = t("macct.allocPending", { name: trWith(S, () => trAcctName(trReport(), allocBusy, (v) => trVenueLabel(v, true))) }); srSay(S.saveErr); repaint(); failOut(); return; }
      // 框開著時別支在別處改了:照框裡那份送會寫回去。不送,換成現在的重開一次給人看
      if (onS(() => trBaseMoved(stored))) { repaint(); if (opt.auto) { if (typeof opt.onSkip === "function") opt.onSkip(); return; }
        if (TR === S) trCfOpen(Object.assign({}, opt, fresh(), { owner, err: t("macct.movedSave") }, inp ? { input: Object.assign({}, inp, { initial: iv.raw, ct: iv.ct }) } : {})); return; }
      S.saveStale = null;   // 存檔被 STALE_BACKTEST 擋下的那一支(儲存列那句後面接〔請 agent 重跑〕);每次按儲存重來
      if (ctPending && !ctAll) { S.save = "failed"; S.saveErr = t(trCtErrKey("CONTRACT_SWITCH_UNSUPPORTED", trExecState(S.st) === "running")); repaint(); failOut(); return; }
      // 雲端存完、報告還沒對上:換合約的存檔一律擋(底稿那一份還沒被主機確認,換算基準不可信;稽核 P0-1)
      if (ctAll && trWith(S, trCtPend)) { S.save = "failed"; S.saveErr = t("ct.waitReport"); repaint(); failOut(); return; }
      S.save = "saving"; S.saveErr = null; S.saveAcct = acct || null; repaint();
      // 只送 amounts(+ 換了合約時的 contracts);下單方式是設定分頁的另一個指令(trExecSend)。
      // 雲端走 trSend:單飛 + request_id 沿用(沒送到 / 結果不明之後同一份內容重按 = 同一顆);本機照舊直送
      const steps = trCtSteps(sending, stored, ctAll, (n) => trWith(S, () => trCtStored(n)));
      if (opt.auto) steps.forEach((x) => { x.if_idle = true; });
      // 自動儲存沒有框:送出到 ack 之間用戶還能打字。記下送出那一刻的草稿,回來時變了就不清(spec connect-autosave §2-6「存後改表」)
      const sentDraft = trDraftSig(S);
      /* 多帳戶(這台電腦與雲端視角):送那個帳戶的那一欄,機器自己推 amounts／exchanges。參數只有 {allocations}(api 電腦版通道 keys 要剛好是它):
         換合約不跟 allocations 一起送,有待換的先擋;自動儲存的 if_idle 也帶不上,多帳戶不自動存(機器什麼都沒寫,草稿留著,同 RECONCILER_ALIVE 那條) */
      const poA = S.view === "po" && typeof trPoAcct === "function" ? trWith(S, () => trPoAcct(trReport())) : null;
      // 多帳戶卻不知道存哪個帳戶(策略頁那兩條本該先帶去策略組合,spAmt／spRoute;漏進來的走這裡):舊形狀 amounts 一律不送(= 網頁 pfAcctArgs)
      if (!poA && trWith(S, () => trMulti(trReport()))) { S.save = opt.auto ? null : "failed"; S.saveErr = opt.auto ? null : t("macct.spMulti"); repaint(); if (opt.auto) { if (typeof opt.onSkip === "function") opt.onSkip(); } else failOut(); return; }
      if (poA && ctPending) { S.save = "failed"; S.saveErr = t("macct.ctNo"); repaint(); failOut(); return; }
      if (poA && opt.auto) { S.save = null; S.saveErr = null; repaint(); if (typeof opt.onBusy === "function") opt.onBusy(); return; }
      let res = null, done = 0;
      let sentAl = null;
      for (const step of steps) {
        if (done && !sameOwner()) break;   // 分兩步存,中間換了人:第二步不送到他的主機
        if (poA) sentAl = trWith(S, () => { const rr = trReport(); return trAllocWith((rr || {}).config || {}, poA, trAcctLegacy(rr), step.amounts); });
        // 雲端 request_id 沿用鍵:多帳戶是帳戶＋整份 allocations,單帳戶是金額＋合約
        if (cloud) { const key = poA ? trAllocKey(poA, sentAl) : trAmountsKey(step.amounts) + JSON.stringify(step.contracts || null); if (S.reqFor.amounts !== key) delete S.reqIds.amounts; S.reqFor.amounts = key; }
        const rec = trAllocSend(S, poA, sp ? null : sentDraft);   // 策略頁那條只送一支,策略組合頁的草稿沒送
        if (poA) res = cloud ? await trSend(S, "amounts", { allocations: sentAl }, null, undefined, owner) : await S.api.tradeSend("amounts", { allocations: sentAl });
        else res = cloud ? await trSend(S, "amounts", step, null, undefined, owner) : await S.api.tradeSend("amounts", step);
        trAllocAck(S, rec, res, poA ? trAllocCol({ allocations: sentAl }, poA, null) : Object.assign({}, step.amounts));
        if (poA && res && res.ok && trAllocMulti(sentAl)) trackEvent("macct_alloc", { env: cloud ? "c" : "l" });
        if (!(res && res.ok)) break;
        done++;
        if (done < steps.length && cloud) delete S.reqIds.amounts;   // 第二步是新內容:不沿用第一步那顆 request_id
      }
      if (trNotOwner(res)) { S.save = null; S.saveErr = null; refuseAcct(); return; }   // 主行程沒送
      if (!sameOwner()) { S.save = null; S.saveErr = null; repaint(); return; }   // 等回應時換了人、換了主機:結果不寫到那一頁
      clearTimeout(S.saveTimer);
      const typed = opt.auto && trDraftSig(S) !== sentDraft, away = trPoElsewhere(S, poA);
      let quiet = null;
      if (res && res.ok) marked();
      // 從策略頁「加到策略組合」進來的草稿存成功了(§9);按的是「儲存並下單」另記一筆。策略頁的輸入格框記自己那一筆(o.track),picker 的 a1 不動
      if (res && res.ok && sp) { if (opt.track === "sp_amt_saved") trackFeature("sp_amt_saved"); else if (opt.track === "po_add_saved") trackFeature("po_add_saved"); if (firedAt) trackFeature("po_save_orders"); }
      else if (res && res.ok) { if (S.a1 && joined.some((n) => S.a1.has(n))) trackFeature("po_add_saved"); if (firedAt) trackFeature("po_save_orders"); if (S.a1 && !away) joined.forEach((n) => S.a1.delete(n)); }
      /* 成功後清哪些草稿:策略組合頁的儲存列 = 整組(stored 又是真相);策略頁 = 只有這一支的金額格(與框裡換的合約),
         別支的金額草稿、picker 的勾選、換合約草稿都留著(spec §5;「有帳戶、沒路由」的〔儲存〕沒有輸入格,什麼都不清) */
      const clearDrafts = (all) => {
        if (away) return;
        if (!sp) { S.edits = {}; S.raw = {}; S.ct.edits = {}; if (all) S.picked = null; return; }
        if (inp) { delete S.edits[inp.name]; if (S.raw) delete S.raw[inp.name]; if (iv.ct) delete S.ct.edits[inp.name]; }
      };
      // 空列沒送出去,草稿也拿掉:雲端靠 picked 跟 sent 一致才放掉(trSentCheck),留著會一直算沒存,之後別處加的策略被下一次存檔平掉
      if (res && res.ok && S.picked && !away) blankNew.forEach((n) => S.picked.delete(n));
      if (res && res.ok && cloud) {
        // ack ok = 主機已經寫進設定檔,不是「已套用」:格子畫送出的值 + .pend,等報告對上(trPoll 裡的 trSentSettled)
        const rc = S.st && S.st.cloud;
        // 多帳戶:等的是那個帳戶那一欄(含 trAllocWith 補的 0 格,報告那一欄也會有),記著是哪個帳戶(trSentHere、trSentCheck)
        S.notApplied = null; S.notAppliedAcct = null; S.sentBefore = (S.allocInflight || {}).before || null; S.save = "sent"; S.sent = poA ? trAllocCol({ allocations: sentAl }, poA, null) : sending; S.sentAcct = poA || null; S.sentAt = Date.now(); S.sentRep = rc && typeof rc.reported_at === "number" ? rc.reported_at : null; clearDrafts(false); S.saveUnknownAt = 0;
        S.ct.sent = ctAll;   // 換算基準(ct.basis)留著:之後再切回來照原本的名目換,不拿取整後的口數
        srSay(t("tr.cloud.pendAmounts"));
      } else if (res && res.ok && away) {
        S.save = null; srSay(t("tr.saved"));
      } else if (res && res.ok) {
        S.save = "saved"; if (!typed) clearDrafts(true);   // 存進去了(自動儲存送出後又改了表:草稿留著,cfgAutoCheck 看到草稿就不開框):stored 又是真相,picker 的選擇交回去(雲端在報告對上時清,trSentCheck)
        srSay(t("tr.saved"));
        S.saveTimer = setTimeout(() => { if (S.save === "saved") { S.save = null; repaint(); } }, 4000);
      } else if (opt.auto && done === 0 && res && /\b(RECONCILER_ALIVE|TYPE_B_NEW)\b/.test(String(res.error || ""))) {
        // 對帳器在跑、或草稿新加入的是 Type B(runtime 不讓自動儲存加它):機器什麼都沒寫,不出句子,草稿留著,儲存列回〔還原〕〔儲存〕(§3 態 6、§2-4)
        S.save = null; S.saveErr = null; quiet = /\bTYPE_B_NEW\b/.test(String(res.error)) ? "typeb" : "busy";
      } else {
        // 沒送到 / 結果不明 / 被拒絕(拒絕原因是不可信輸入,包在本地化前導裡、走 textContent)。換合約被拒講人話;
        // 兩步存檔第一步成功、第二步出事:合約已換、口數停在換算值
        const ck = res && res.error ? trCtErrKey(res.error, trExecState(S.st) === "running") : null;
        const half = done > 0 && steps.length > 1 ? (() => { const n = Object.keys(ctAll).find((k) => steps[0].amounts[k] !== sending[k]); return n ? t("ct.half", { prod: t(TR_TXF_SPECS[ctAll[n]].prod), n: trFmt(steps[0].amounts[n]) }) : null; })() : null;
        const why = half || (ck ? t(ck) : trErrText(S, poA, res, "save")); srSay(why);
        if (away) { S.save = S.sent && cloud ? "sent" : null; S.saveErr = null; trSlotAlert(S, poA, why); } else { S.save = "failed"; S.saveErr = why; }
        const rj = !half && !ck && res && res.error ? trRejectCode(res.error) : null;
        if (rj && rj.code === "STALE_BACKTEST" && !away) { S.saveStale = rj.name; trackFeature("save_stale"); }
        // 結果不明:同一份內容再按沿用同一顆 id;過了收斂窗口才算新的意圖(trPoll 到時清掉 reqIds.amounts)
        S.saveUnknownAt = cloud && trKindOf(res) === "unknown" ? Date.now() : 0;
      }
      S.sig.cfg = null;
      try { S.st = await S.api.tradeStatus(); } catch (_) { }   // 下一輪輪詢會補
      if (mine()) { poPaintCfg(); if (!opt.auto && !away) $("po-h").focus(); }   // 儲存列可能收掉了:焦點不能掉到 BODY。自動儲存不是用戶按的,焦點不動
      if (away) { trPollSoon(1500); return; }
      if (res && res.ok && typeof opt.onSaved === "function") opt.onSaved(sending, stored, addNew && !firedAt && !!inp.addStart);   // 套用金額:回配置分頁、剛改的格子閃一下(要在上面那次重畫之後)
      if (quiet === "typeb" && typeof opt.onSkip === "function") opt.onSkip();
      else if (quiet === "busy" && typeof opt.onBusy === "function") opt.onBusy();
      else if (!(res && res.ok)) failOut();
      trPollSoon(1500);
    },
  });
  // 只有記號在會送單時才出(canon):雲端的 trCloudBox 一律帶「模擬／真錢」,不送單時拿掉
  if (!cf.firing) box.mark = null;
  // 什麼都沒變(例如只是把空格改成 0)才直接存;有變就一律開框(Wei 10-17 推翻「沒連交易所不跳框」)。存不進去的照樣開框講原因
  if (opt.auto) { if (blocked) return "skip"; box.onOk(); return "sent"; }
  if (!anyChange && !blocked) { box.onOk(); return; }
  confirmBox(box);
  cf.ctx = delCtx; TR_CF.cur = cf;
  // 擋下時框裡只留改了什麼和原因:「下一輪…有單就送」這類說明(.cf-note)跟「沒有儲存」相反,收掉
  const notes = (off) => [body, extra].forEach((x) => x.querySelectorAll(".cf-note").forEach((p) => { p.hidden = off; }));
  function hold() { extra.appendChild(cf.gone); notes(true); $("del-ok").disabled = true; }
  cf.paint = () => {
    const okb = $("del-ok");
    if (cf.gone && cf.goneFor) return;   // 解除了、換了人:回不來
    if (sameAcct()) { if (cf.gone) { cf.gone.remove(); cf.gone = null; notes(false); okb.disabled = cf.blocked || inOff(); } paintBody(true); return; }
    // 框開著時這個帳戶不見了:留著框講原因、主鈕停用(不自己收框)。框裡講過,儲存列就不再講一次;只是回報沒帶清單的,清單回來就放開
    const say = goneText("macct.changedBox"); cf.goneFor = !sameOwner() || gone();
    if (cf.goneFor && S.poGone) { S.poGone = null; S.sig.cfg = null; if (TR === S && S.open && S.view === "po") poPaintCfg(); }
    if (cf.gone && cf.gone.textContent === say) return;
    if (cf.gone) cf.gone.remove();
    cf.gone = trEl("p", "cf-block cf-err", say); cf.gone.setAttribute("role", "alert");
    if (document.activeElement === okb) $("del-cancel").focus();
    hold();
  };
}
/* 開著的存金額框:新報告到了(trPoll)只看會不會送單翻面了沒(翻面才重畫,見 trCfOpen 的 paintBody)。框收掉就停 */
function trCfTick() {
  const cf = TR_CF.cur;
  if (!cf || delCtx !== cf.ctx || $("del-scrim").hidden) { TR_CF.cur = null; return; }
  cf.paint();
}
/* 請機器背景重算這支的回測到最新資料(stats_refresh,同「更新績效」那條;同碼不定版):只為了拿到最新那一根的預覽。
   一分鐘內請過就不再請;ack 的 CODE_CHANGED(程式改過還沒回測)記下來 */
function trPvRequest(S, name) {
  const q = (S.pvReq = S.pvReq || {}), prev = q[name], now = Date.now();
  if (prev && now - prev.at < 60000) return;
  const rec = { at: now, code: prev && prev.code === "CODE_CHANGED" ? prev.code : null };
  q[name] = rec;
  Promise.resolve().then(() => S.api.tradeSend("stats_refresh", { names: [name] })).then((r) => {
    const res = r && r.ok && r.result && typeof r.result === "object" ? r.result : null, code = res && res.skipped ? res.skipped[name] : null;
    rec.code = code === "CODE_CHANGED" ? code : res && Array.isArray(res.started) && res.started.indexOf(name) >= 0 ? null : rec.code;
  }, () => {});
}
/* 部位表同一個標的有兩支以上有金額的策略(ux-order-1-4-5 §2.2 方案 A):標的格放一顆「N 支策略」mini tag,
   點開下面一列拆解(每支策略的 金額 × 訊號 = 貢獻,最後一句是合計)。展開狀態只在記憶體(TR.netOpen),重畫保留、切走分頁清掉 */
function trNetRows(sym, cs, cell, tb, lot, unit, cols) {
  const id = "tr-net-" + sym.replace(/[^A-Za-z0-9]/g, "_"), open = TR.netOpen.has(sym);
  const b = trEl("button", "net-tag", t("tr.net.tag", { n: cs.length })), cv = trEl("span", "cv7");
  b.type = "button"; b.dataset.fk = "net:" + sym; cv.setAttribute("aria-hidden", "true"); b.appendChild(cv);
  b.setAttribute("aria-expanded", String(open)); b.setAttribute("aria-controls", id);
  cell.appendChild(b);
  // 拆解句裡的數帶這一區的單位(句子會被單獨讀到);每一行的貢獻只放數字,單位在區標題
  const x2 = (x) => (x < 0 ? "\u2212" : "") + Math.abs(x).toFixed(2), withU = (s) => (unit ? s + " " + unit : s);
  const lotsU = (v, signed) => trLotsTgtFmt(v, signed) + " " + t(trLotsKey(Math.round(Math.abs(v) * 100) / 100, "tr.lotsUnit", "tr.lotUnit"));
  const amt = (v) => (lot ? lotsU(v) : withU(trFmt(v)));
  const row = document.createElement("tr"), td = trEl("td", "note"), box = trEl("div", "net-box");
  row.id = id; row.className = "net-row"; row.hidden = !open; td.colSpan = cols || 4;
  cs.forEach((c) => {
    const line = trEl("div", "net-line"), v = trEl("span", "v mono " + (c.v > 0 ? "buy" : c.v < 0 ? "sell" : ""), lot ? trLotsTgtFmt(c.v, true) : trFmt(c.v, true));
    if (c.notYet) { v.textContent = "—"; v.className = "v mono na"; v.title = t("tr.sigNotYet"); }
    const nm = trEl("span", "nm"); nm.appendChild(trStratName(c.name));
    line.append(nm, trEl("span", "f mono", trFmt(c.amount) + " × " + (c.notYet ? "—" : x2(c.x))), v);
    box.appendChild(line);
  });
  const ns = trNetSum(cs), twn = trTwName(sym), base0 = sym.replace(/@spot$/i, "").replace(/(USDT|USDC|BUSD|FDUSD|USD)$/i, "") || sym, base = twn ? base0 + " " + twn : base0;
  box.appendChild(trEl("div", "net-sum", ns.kind === "sumOffZero" ? t("tr.net.sumOffZero", { l: amt(ns.l), s: amt(ns.s), base })
    : t(ns.kind === "sumOff" ? "tr.net.sumOff" : "tr.net.sum", { t: lot ? lotsU(ns.t, true) : withU(trFmt(ns.t, true)), l: amt(ns.l), s: amt(ns.s), m: amt(ns.m) })));
  td.appendChild(box); row.appendChild(td); tb.appendChild(row);
  b.addEventListener("click", () => {
    const on = b.getAttribute("aria-expanded") !== "true";
    b.setAttribute("aria-expanded", String(on)); row.hidden = !on;
    if (on) { TR.netOpen.add(sym); trackFeature("trade_net_open"); } else TR.netOpen.delete(sym);
  });
}
/* 把拒單原文({err} 填原文,agent 要的是代碼)填進本機的聊天輸入框、展開聊天欄、焦點放進去;**不送出**。
   雲端視角也填本機聊天框(本機 agent 經 blave 工具去查),絕不送進雲端。框裡原本有字就接在後面另起一行 */
function trErrAsk(sym, err) {
  const ta = $("ta"), text = t(TR.env === "cloud" ? "tr.err.askPromptCloud" : "tr.err.askPrompt", { sym, err: String(err).slice(0, 200) });
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);
  const before = ta.value;
  ta.value = ta.value.trim() ? ta.value.replace(/\s+$/, "") + "\n" + text : text;
  autosize(); ta.focus(); if (typeof taMarkPrefill === "function") taMarkPrefill(before);
  trackFeature("trade_err_ask");
}
function trLivePositions(r) {
  const out = {};
  trVenueIds(r).forEach((id) => {
    const e = trLiveEntry(r, id);
    if (!e || !e.ok || !e.positions) return;
    // 群益讀帳回的是解析後的合約代碼(TM2608 / TX2608 / MTX2608):要轉回列用的 TMF / TXF / MXF,不然跟目標對不上(誤報「另有手動」、多一列幻影策略外;同 trPosDetail)
    Object.keys(e.positions).forEach((s) => { const k = trTwBroker(id) ? trTwFutCanon(s) : trCanonSym(s); out[k] = (out[k] || 0) + trSigned(e.positions[s]); });
  });
  return out;
}
/* 帳戶的「實際」與 Blave 的帳本(同網頁 pfBookState;兩頁共用一份,數字才不會各說各話)。
   實際 = 兩個真值來源取較新的:下單那一輪對帳器會立刻重讀持倉寫進快照,帳戶讀取器要等自己的下一輪 */
function trBook(r, target) {
  const last = r.last_reconcile || null, live = trLivePositions(r), acct = r.account && r.account.venues ? r.account : null, actual = {};
  const lastMs = last ? trMs(last.ts) : null, acctMs = acct ? trMs(acct.read_at) : null;
  const reconNewer = last && (!acct || (lastMs || 0) > (acctMs || 0));
  if (acct && !reconNewer) {
    Object.keys(live).forEach((k) => { actual[k] = live[k]; });
    if (last && lastMs != null && Date.now() - lastMs < TR_STALE_MS) {
      Object.keys(last.actual || {}).forEach((k0) => { const k = trCanonKey(k0); if (/@spot$/.test(k)) actual[k] = trSigned(last.actual[k0]); });
    }
  } else if (last) Object.keys(last.actual || {}).forEach((k0) => { actual[trCanonKey(k0)] = trSigned(last.actual[k0]); });
  // 只管自己的部位時,「實際」是 Blave 的帳本(對帳器拿它比目標);帳本完全沒有的帳戶部位是「策略外」(自動下單 › 部位標小標)
  const own = r.self_ledger === true ? trOwnBook(last, actual, target) : null;
  return { last, actual, mine: own ? own.book : actual, unmanaged: own ? own.unmanaged : {} };
}
/* 休市中對帳器兩邊都不動的模擬盤台股鍵(對帳快照 last_reconcile.market_closed,lib/portfolio._paper_tw_closed_keys;同網頁 pfTwClosedKeys):
   這些列的差額不上買賣色、不算「會下單」。快照過舊(TR_STALE_MS)時不用:那一輪的休市判斷可能早就不成立 */
function trTwClosedKeys(last) {
  const ms = last ? trMs(last.ts) : null;
  if (ms == null || Date.now() - ms >= TR_STALE_MS || !Array.isArray(last.market_closed)) return new Set();
  return new Set(last.market_closed.filter((k) => typeof k === "string").map(trCanonKey));
}
/* 對帳快照 target 裡標 gated: true 的列(lib/portfolio:「等新訊號」啟動、或對執行中的組合加了策略,下一個訊號之前不送單;同網頁 pfGatedKeys):
   這一輪不會下單——差額灰、不算待下單、不掛拒單。舊 runtime 沒這欄 = 空;快照過舊(TR_STALE_MS)不用 */
function trGatedKeys(last) {
  const ms = last ? trMs(last.ts) : null, tg = last && last.target && typeof last.target === "object" ? last.target : null;
  if (ms == null || Date.now() - ms >= TR_STALE_MS || !tg) return new Set();
  return new Set(Object.keys(tg).filter((k) => !!tg[k] && tg[k].gated === true).map(trCanonKey));
}
/* 快照 target 裡帶 wait_reduce 的列(lib/portfolio 等新訊號、只被訊號閘擋:加倉等新訊號、減倉照下;spec wait-signal-allow-reduce §4)。
   gated 仍是真 = 這一輪沒東西可減;gated 假 = 這一輪正在減。舊 lib 沒這欄 = 空;快照過舊不用(同 trGatedKeys) */
function trWaitReduceKeys(last) {
  const ms = last ? trMs(last.ts) : null, tg = last && last.target && typeof last.target === "object" ? last.target : null;
  if (ms == null || Date.now() - ms >= TR_STALE_MS || !tg) return new Set();
  return new Set(Object.keys(tg).filter((k) => !!tg[k] && tg[k].wait_reduce === true).map(trCanonKey));
}
/* 對帳快照 target 裡還在等第一個訊號的列(lib/portfolio._first_signal_targets:帶 awaiting,目標已換成窗內目標):
   回 Map(列 → { signed: 對帳器這一輪往哪走, names: [還在等的策略] })。舊 lib(caps 沒有 first_signal_wait)、快照過舊、awaiting 全過期 = 空 */
function trAwaitKeys(last) {
  const out = new Map(), ms = last ? trMs(last.ts) : null, tg = last && last.target && typeof last.target === "object" ? last.target : null;
  if (ms == null || Date.now() - ms >= TR_STALE_MS || !tg || !Array.isArray(last.caps) || last.caps.indexOf("first_signal_wait") < 0) return out;
  const now = Date.now() / 1000;
  Object.keys(tg).forEach((k) => { const row = tg[k] || {}, a = row.awaiting; if (!a || typeof a !== "object") return;
    const names = Object.keys(a).filter((n) => Number(a[n]) > now); if (!names.length) return;
    const size = Number(row.size) || 0;
    out.set(trCanonKey(k), { signed: row.side === "long" ? size : row.side === "short" ? -size : 0, names }); });
  return out;
}
/* 還沒跑過(沒有狀態檔)的策略也要在總訊號部位表列商品寫 0(同網頁 pfTargetParts,Wei 10-13):標的退回回測的 symbol、訊號 0 */
function poPartStates(stored, states) {
  const out = Object.assign({}, states || {});
  Object.keys(stored || {}).forEach((n) => {
    if (out[n] && (out[n].symbol || out[n].weights)) return;
    const x = TR.list.find((y) => y.name === n);
    // notYet:還沒跑出第一次 live tick(回報的 states 裡沒有這支)——訊號不是 0,是還沒算;畫「—」不畫 ×0(post-connect-flow 第 7 列)
    if (x && x.symbol && x.portfolio !== true) out[n] = { symbol: x.symbol, market: x.market, position: 0, notYet: true };
  });
  return out;
}
/* 各商品的總訊號部位(同網頁 buildSigTargets(mode);設計 autotrade-bridge-mockup A 案):同一標的的各檔策略「金額 × 訊號」加總,一標的一列。兩個地方用同一個列函式:
   - mode "cfg"(策略組合 › 配置):只有「標的｜目標」,目標上色;多支策略的標的用「N 支策略」展開。不管連沒連交易所都一樣
   - mode "trade"(自動下單 › 部位):讀機器回報的已存配置,「標的｜目標｜帳上｜差額」;標的格只寫標的(貢獻的策略與金額在策略組合頁,Wei 10-15 拿掉);帳上有、策略沒要的部位在區尾標「策略外」;
     差額只在下單執行中上色、拒單掛在那一列底下;門檻腳注與淨值倍數在表底合計列。帳上、差額、拒單、門檻、淨值×只在這一頁(同一個差額不在兩頁出現)
   投資組合每個持有的成分一列,權重 0 的不列;還沒算過的投資組合在它的計價區尾列一列講原因。
   seen(可省):把這張表有哪些計價區放進這個陣列(trPaintByAcct 併表時要) */
function poSigTable(r, stored, states, mode, seen) {
  if (mode === "cfg" && !TR_AS_SAVED) return trAsSaved(() => poSigTable(r, stored, states, mode));
  const frag = document.createDocumentFragment(), trade = mode === "trade";
  if (trade && r && r.__acct) stored = trFundedHere(r, stored);
  const st2 = poPartStates(stored, states), target = trClientTargets(stored, st2, trContracts()), contribs = trContribs(stored, st2, trContracts());
  const recon = trade && trHasAccount(r), bk = recon ? trBook(r, target) : null, mine = bk ? bk.mine : {}, last = bk ? bk.last : null, gates = (last || {}).gates || {};
  const twClosed = recon ? trTwClosedKeys(last) : new Set(), gatedK = recon ? trGatedKeys(last) : new Set(), awaitK = recon ? trAwaitKeys(last) : new Map();
  const waitRK = recon ? trWaitReduceKeys(last) : new Set(), canWR = !!r && r.can_wait_reduce === true;
  // 綁了但第一次讀帳還沒回來(沒有對帳快照、綁定的交易所也還沒有任何讀帳結果):帳上與差額寫「—」,不畫一個手上沒有的 0(帳上本來有部位的人會以為要整筆下單)
  const firstRead = recon && trFirstReadPending(r);
  // 永豐剛送單、部位還在等回報(trPosPending):帳上與差額同樣寫「—」,表底講一句;不能畫成 0(會以為整筆還要下)
  const posPend = recon && !firstRead && trVenueIds(r).some((id) => trPosPending(trLiveEntry(r, id)));
  // 還在等開盤／等登入的帳戶(台灣期貨商才有 waiting)沒有部位讀數,只影響台指期那幾列(可能等整個週末,別家照畫),表底不加字。
  // 帳本在就照帳本寫,不在才寫「—」、不是 0:跟啟動框停用補齊同一個判斷(trCfBookBad)。沒帶 waiting 但還在連接中的(trVenueWait)同一條
  const twWait = recon && !firstRead && trVenueIds(r).some((id) => { const e = trLiveEntry(r, id); return !!e && e.ok === false && (typeof e.waiting === "string" || (typeof trVenueWait === "function" && !!trVenueWait(r, id))); });
  const rowWait = (k) => twWait && !!trTxfSpec(trCapitalCanon(k)), twNone = twWait && trCfBookBad(r), acctNone = recon && !!r.__acct && !firstRead && !twWait && trAcctBookUnread(r), posNone = (k) => posPend || acctNone || (twNone && rowWait(k));   // acctNone:多帳戶、這個帳戶的帳本讀不到
  // Blave 帳本上有、已經沒有策略要的(對帳器會平掉):列成目標 0。帳上有、帳本沒有的(用戶自己的):區尾「策略外」,目標與差額「—」
  const extra = recon ? Object.keys(mine).filter((k) => mine[k] && !(k in target)) : [];
  const outside = recon && !firstRead ? Object.keys(bk.unmanaged).filter((k) => bk.unmanaged[k] && !(posPend || (twNone && rowWait(k))) && !/@spot$/.test(k) && !(k in target)) : [];   // 策略要的標的不另列「策略外」:那一列底下寫「另有手動 N」
  // 沒有對帳快照(acctNone)但讀得到帳:策略外的部位照列、寫讀到的數字;有快照卻 acctNone = 現在讀不到,那是舊數字,寫「—」
  const outOld = acctNone && !!last;
  const waiting = Object.keys(stored).filter((n) => { const x = TR.list.find((y) => y.name === n) || {}, st = (states || {})[n];
    return x.portfolio === true && !(st && st.weights && typeof st.weights === "object") && !(TR.just && TR.just.removed && TR.just.removed[n] && Date.now() - TR.just.removed[n] < ENV_JUST_MS); });
  const fundedN = Object.keys(stored).filter((n) => stored[n] > 0).length, picked = Object.keys(stored).length > 0;
  const syms = Object.keys(target).concat(extra).filter((k, i, a) => a.indexOf(k) === i).sort();
  // 沒有任何金額、也沒有要平、沒有策略外的部位:整段不出(連標題都不印;自動下單頁由原因行那條連結當出口)。下單頁「選了策略、金額全 0」照畫,目標 0 灰
  if (!((trade ? picked : fundedN) && (syms.length || waiting.length)) && !extra.length && !outside.length) return frag;
  const showPlan = trade ? picked : true;
  const namesOf = {};
  Object.keys(stored).forEach((n) => { const s = st2[n]; if (!s || !s.symbol || s.weights) return; const sym = trCanonSym(trEffSym(n, s.symbol, trContracts())), k = sym + (s.market === "spot" || trTwCash(sym, trPaperOf(n)) ? "@spot" : ""); (namesOf[k] = namesOf[k] || []).push(n); });
  const usNo = (sym) => trUsNoAuto(r, sym, (contribs[sym] || []).map((c) => c.name));
  // 交易所與幣別(分類表):cfg = 策略組合看的那個帳戶(B,trPoVenue);trade = 自動下單 › 部位,選了帳戶時已經跑在帳戶視圖上(A／視圖)
  const po = mode === "cfg", vid = po ? trPoVenue() : trVenueId(), unitHere = po ? trPoUnit() : trUnit(), vk = trVenueKind(vid), covered = (sym) => recon && trTradesSym(vk, sym) && !usNo(sym);
  const hs = envHeadState(TR.st, Date.now()), running = hs === "running" || hs === "unconfirmed";
  const det = recon ? trPosDetail(r) : {}, detRows = [];   // 持倉細節(均價、未實現、保證金、槓桿):帳上不是 0 的列底下一行小字
  if (trade) {
    // 區段標題「策略組合」+ 右上「到策略組合修改」:頁首原因行**實際畫出**連結(TR.noAmtLink)或動作列有導引鈕(TR.zBridge)時藏——一個畫面一條橋
    const sec = trSec(trEl("span", "label", t("po.nav")));
    if (!TR.noAmtLink && !TR.zBridge) { const acts = trEl("div", "pf-acts"), lk = trEl("button", "btn-quiet hit44 po-bridge", t("po.bridgeEdit")); lk.type = "button"; lk.dataset.fk = "po-bridge"; lk.addEventListener("click", () => poOpen("cfg", true)); acts.appendChild(lk); sec.appendChild(acts); }
    frag.appendChild(sec);
  } else frag.appendChild(trSec(trTipLabel("label", t("po.sigTargets"), t("po.sigTargetsTip"))));
  const qmap = trQuoteMap() || {};
  const zoneOfSym = {}; syms.concat(outside).forEach((sym) => { const cs = contribs[sym] || []; zoneOfSym[sym] = trSymZone(sym, cs.map((c) => qmap[c.name]), cs.map((c) => trSrcMarket(r, c.name))); });
  const items = (showPlan ? syms.map((sym) => ({ sym, z: zoneOfSym[sym] })).concat(waiting.map((n) => ({ wait: n, z: trZoneOf(n) }))) : extra.map((sym) => ({ sym, z: zoneOfSym[sym] })))
    .concat(outside.map((sym) => ({ out: sym, z: zoneOfSym[sym] })));
  const zoneKeys = items.map((it) => it.z), zones = trZoneOrder(zoneKeys, vid, trMultZone(vid, unitHere, zoneKeys));
  if (seen) seen.push(...zones);
  // 配置表的台股列寫整張數、單位在格子裡(「N 張」＋小字 TWD):整表只有台股那一區時,欄頭不再掛「（TWD）」
  const twLots = {};
  if (!trade) syms.forEach((sym) => { if (zoneOfSym[sym] === TR_TXF_CCY) { const x = trTwLots(sym, stored, st2); if (x) twLots[sym] = x; } });
  const oneUnit = zones.length === 1 && !(zones[0] === TR_TXF_CCY && !trade) ? trZoneUnit(zones[0]) : null, cols = trade ? 4 : 2;
  const scroll = trEl("div", "pf-scroll"), tbl = trEl("table", "pf-tbl zoned pf-sig");
  const venueName = vid ? trVenueLabel(vid, true) : "";
  tbl.appendChild(trHead(trade ? [[t("tr.col.symbol"), ""], [t("tr.col.target"), "n", oneUnit], [t("tr.col.held"), "n", null, t("po.actualTip", { venue: venueName })], [t("tr.col.diff"), "n"]]
    : [[t("tr.col.symbol"), ""], [t("tr.col.target"), "n", oneUnit]]));
  const lotRow = (sym) => trIsLot(last, sym) || !!trTxfSpec(trCapitalCanon(sym.replace(/@spot$/, "")));
  const numText = (lot, v) => (lot ? trLotsFmt(v, true) : trFmt(v, true));
  const symCell = (sym) => { const sp = lotRow(sym) ? trTxfSpec(trCapitalCanon(sym)) : null;
    const c = trEl("td", sp ? "sname" : "sym", sp ? t(sp.prod) : sym.replace(/@spot$/, ""));
    const tw = sp ? null : trTwNameEl(sym); if (tw) c.appendChild(tw);
    // 這個標的只有剛選進、還沒回報、清單也沒寫市場的策略:不猜「合約」
    const guess = !/@spot$/.test(sym) && (namesOf[sym] || []).length > 0 && namesOf[sym].every((n) => st2[n] && st2[n].notYet === true && !st2[n].market);
    if (!sp && usNo(sym)) c.appendChild(trEl("span", "mkt-tag", t("tr.mkt.noAuto")));
    else if (!guess) c.appendChild(trEl("span", "mkt-tag", t(trMktKey(sym, false, !!sp)))); return c; };
  const dash = (tip) => { const c = trEl("td", "n na", "—"); if (tip) c.title = t("po.notTradedTip", { venue: venueName }); return c; };
  const pending = new Set(), rowOf = {};
  zones.forEach((z) => {
    const tb = document.createElement("tbody");
    if (zones.length > 1) { const g = trEl("tr", "grp"), c0 = trEl("td", "grp-l" + (z === TR_ZONE_LOTS || z === TR_ZONE_UNKNOWN ? " cjk" : ""), trZoneLabel(z)); c0.colSpan = cols; g.appendChild(c0); tb.appendChild(g); }
    // 區內可對帳的在前,再照代號;還沒算過的投資組合、策略外排區尾
    const zs = items.filter((it) => it.z === z && it.sym).sort((a, b) => (covered(b.sym) ? 1 : 0) - (covered(a.sym) ? 1 : 0) || (a.sym < b.sym ? -1 : a.sym > b.sym ? 1 : 0));
    zs.forEach((it) => sigRow(it.sym, z, tb));
    items.filter((it) => it.z === z && it.wait).forEach((it) => {
      const row = document.createElement("tr"), nc = trEl("td", "sname");
      nc.append(trStratName(it.wait), trEl("span", "mkt-tag", t("po.mktPortfolio")));
      row.append(nc, trEl("td", "n na pending", trHostOld() ? t("po.hostOld") : t("tr.typecPending")));
      for (let i = 2; i < cols; i++) row.appendChild(trEl("td", "n"));
      tb.appendChild(row);
    });
    items.filter((it) => it.z === z && it.out).forEach((it) => {
      const lot = lotRow(it.out), row = document.createElement("tr"), sc = symCell(it.out);
      sc.appendChild(trEl("span", "mkt-tag own-tag", t("tr.unmanagedTag")));
      row.append(sc, trEl("td", "n na", "—"), outOld ? dash(false) : trEl("td", "n", numText(lot, bk.unmanaged[it.out])), trEl("td", "n na", "—"));
      tb.appendChild(row); if (!outOld) detRow(it.out, tb, lot, bk.unmanaged[it.out], 0);
    });
    tbl.appendChild(tb);
  });
  function sigRow(sym, z, tb) {
    const lot = lotRow(sym), row = document.createElement("tr"), sc = symCell(sym);
    // 口數列照對帳器的規則:多支策略加總後才取整,目標與差額都是機器真的會下的整數口;取整前的值與名目放 tooltip
    const raw = target[sym] || 0, lt = lot ? trLotsTarget(raw) : null, ts = lt ? lt.lots : raw;
    const noSig = (namesOf[sym] || []).length > 0 && namesOf[sym].every((n) => trNoSignalYet(n));
    // 有一支還沒跑出第一次 live tick(states 裡沒有):這個標的的目標算不出來,目標與差額寫「—」(post-connect-flow 第 7 列)
    const notYet = !noSig && (namesOf[sym] || []).some((n) => st2[n] && st2[n].notYet === true && Number(stored[n]) > 0);
    const tc = trEl("td", "n" + (trade ? (ts ? "" : " na") : " " + (ts > 0 ? "buy" : ts < 0 ? "sell" : "na")), noSig ? t("po.hostOld") : notYet ? "—" : numText(lot, ts));
    if (noSig) tc.className = "n na pending";
    if (notYet) { tc.className = "n na"; tc.title = t("tr.sigNotYet"); }
    const tw = !trade && !noSig && !notYet && z === TR_TXF_CCY ? twLots[sym] : null;
    if (!trade && !noSig && !notYet && z === TR_TXF_CCY) {
      if (tw) {
        // 模擬交易寫股數(模擬盤整股成交),其他寫整張(真實券商整張下單)
        const sh = tw.unit === "shares", q = tw.shares, d = tw.date ? tw.date.slice(5).replace("-", "/") : null;
        tc.className = "n " + (q > 0 ? "buy" : q < 0 ? "sell" : "na");
        tc.textContent = sh ? t(Math.abs(q) === 1 ? "po.twShare" : "po.twShares", { n: trFmt(q) }) : trTwLotsText(tw.lots, tw.odd);
        tc.appendChild(trEl("span", "sub", trFmt(Math.round(tw.twd)) + " " + TR_TXF_CCY));
        // 「0」為什麼是 0 寫在格子裡(td 不能聚焦,title 鍵盤與觸控都看不到):買不起一股(券商也收零股,不足一張不再是 0)
        if (!q && tw.twd > 0 && tw.price) tc.appendChild(trEl("span", "sub", t("po.twSharesZero", { px: trFmt(tw.price) })));
        if (tw.price && d) tc.title = sh ? t(tw.est ? "po.twSharesTipEst" : "po.twSharesTip", { d, px: trFmt(tw.price) })
          : t(tw.est ? "po.twLotsTipEst" : "po.twLotsTip", { d, px: trFmt(tw.price), l: trFmt(Math.abs(tw.lots)), s: trFmt(Math.abs(tw.odd)) });
      } else if (zones.length === 1) tc.textContent = trFmt(Math.round(ts), true) + " " + TR_TXF_CCY;
    }
    if (lt && !noSig && !notYet) { const sp = trTxfSpec(trCapitalCanon(sym)), m = ts && sp ? trTxfRefMoney(sp, Math.abs(ts), trTxfPrice()) : null;
      tc.title = [lt.raw !== null ? t("po.lotsRawTip", { n: trLotsTgtFmt(lt.raw) }) : "", m != null ? t("tr.lotsNotionalTip", { amt: trFmt(Math.round(m)) }) : ""].filter(Boolean).join("\n"); }
    row.append(sc, tc);
    if (trade) {
      if (!covered(sym)) { const tip = !usNo(sym); row.append(dash(tip), dash(tip)); }
      else if (firstRead || posNone(sym)) row.append(dash(false), dash(false));
      else if (notYet) { row.append(trEl("td", "n", numText(lot, mine[sym] || 0))); const dd = row.appendChild(trEl("td", "n na", "—")); dd.title = t("tr.sigNotYet"); }
      else {
        // 沒回報這個標的 = 帳上就是 0:畫成「—」會把「差額正等著下單」這個最重要的事實藏掉
        const as = mine[sym] || 0, d = ts - as;
        // 上色對齊真正觸發下單的門檻:平台 10,或該標的在交易所的最小下單量(gates);口數列差 1 口就送單。沒在下單時不上色(上色 = 機器會去買／賣)
        // 休市中的模擬盤台股:兩邊都不下(market_closed),過門檻的差額也灰、不算會下單,原因寫「休市中，開盤後下單」
        const gs = lot ? null : trGateSide(gates[sym], ts, as), willTrade = lot ? Math.round(Math.abs(d)) > 0 : Math.abs(d) >= (gs ? gs.usd : 10);
        /* 等第一個訊號(快照列帶 awaiting):對帳器這一輪往窗內目標走,不是整個目標——差額照那一段算會不會下單,夾在 [帳上, 目標] 之間
           (同 lib 與存金額框 trCfRows 的夾法;快照是上一輪的,金額改過時不超出現在的目標)。被留住的那段灰 */
        const aw = awaitK.get(sym), wt = aw ? Math.min(Math.max(aw.signed, Math.min(ts, as)), Math.max(ts, as)) : ts, dw = wt - as;
        const winTrade = !aw ? willTrade : lot ? Math.round(Math.abs(dw)) > 0 : Math.abs(dw) >= (gs ? gs.usd : 10);
        // 優先序:等新訊號(快照 target gated,開盤也不下)> 等第一個訊號 > 休市
        const gated = gatedK.has(sym), awaiting = !gated && !!aw && !winTrade, closed = !gated && !awaiting && twClosed.has(sym), acts = willTrade && winTrade && !closed && !gated;
        const held = !acts && Math.round(Math.abs(d)) > 0;
        const dc = trEl("td", "n " + (!rowWait(sym) && acts && running ? (d > 0 ? "buy" : "sell") : acts || held ? "hold" : "na"), numText(lot, d));
        // 灰色差額 = 低於下單門檻、這輪不下單:「這輪不下單:」+ 原因放這一格的 tooltip(門檻腳注不再佔合計列);減倉／平倉門檻等於平坦的 10 時沒有要解釋的(同網頁)
        const short = sym.replace(/@spot$/i, "").replace(/(USDT|USDC|BUSD|FDUSD|USD)$/i, "") || sym;
        // 等新訊號的列(spec retention-p1 §2.1):tooltip 回答「要等到什麼時候」;舊 lib(gated、沒有 wait_reduce)照舊句
        const wr = waitRK.has(sym), why = !held ? null : gated ? t(wr ? "tr.opt.waitTip" : "tr.opt.waitTipOld")
          : awaiting ? t("tr.cf.held", { syms: short, names: aw.names.map(trDisplay).join(LANG === "zh" ? "、" : ", ") }) : closed ? (willTrade ? t("po.twClosedHold") : null) : lot ? t("tr.gateFootReduce", { sym: short })
          : gs && !((gs.reduce || gs.close) && gs.usd <= 10) ? (gs.band ? t("tr.gateFootBand", { sym: short, m: trFmt(gs.usd) }) : gs.reduce ? t("tr.gateFootReduce", { sym: short }) : t("tr.gateFootEntry", { sym: short, m: trFmt(gs.usd) })) : null;
        if (why) dc.title = closed || gated || awaiting ? why : t("tr.gateFootLead") + why;
        else if (wr) dc.title = t("tr.opt.waitTip");   // 這一輪正在減(gated 假):差額照一般列上色,tooltip 照樣講要等什麼
        /* 看得見的標記(td 不能聚焦,title 鍵盤與觸控看不到,同目標格的 po.twSharesZero):差額取整後不是 0 才出。
           wait_reduce → 只減不加;gated 而且機器的 lib 不會放行減倉(舊 lib,can_wait_reduce 不是真)→ 等新訊號;新 lib 的 gated 沒有 wait_reduce = 別的原因擋著(訊號 NaN、沒路由),不標 */
        const wMark = Math.round(Math.abs(d)) > 0 ? (wr ? "tr.opt.waitMark" : gated && !canWR ? "tr.opt.waitMarkOld" : null) : null;
        if (wMark) dc.appendChild(trEl("span", "sub", t(wMark)));
        row.append(trEl("td", "n", numText(lot, as)), dc);
        if (acts) pending.add(sym);   // 不看 running:沒在跑時灰字「上次下單失敗」也要掛得上(丙案)
      }
    }
    tb.appendChild(row); rowOf[sym] = row;
    /* 只管自己的部位(帳本模式)時,同一標的帳戶比帳本多出來的是手動部位(Wei 10-14,同網頁 5d93c656):帳上、差額照舊只算策略那份,
       這一列底下多一行「另有手動 N」(tooltip:對帳不會動它)。交易所的均價／未實現／保證金是整個帳戶那一檔的,拆不出策略那份——
       細節行尾註明「含手動」,這一列也不進表底合計 */
    if (trade && !firstRead && !posNone(sym) && covered(sym)) { const as = mine[sym] || 0, sh = {}, mp = rowWait(sym) ? 0 : trManualPart(r, sym, lot, bk, sh) || 0; detRow(sym, tb, lot, as, mp, sh.acct); }   // 帳戶還沒讀到(rowWait):比不出手動,不寫「帳戶實際 0 口」;照樣進表底合計的分母
    if (!trade && contribs[sym] && contribs[sym].length >= 2) trNetRows(sym, contribs[sym], sc, tb, lot, trZoneUnit(z), cols);
  }
  // 帳上不是 0 的列底下:均價 · 未實現 · 保證金(槓桿),只寫讀得到的那幾樣;一樣都沒有就不加這一行。未實現與保證金取整到元、未實現帶正負號(同網頁 pfFmtSignedAmt)
  // 口數列(台指期)的未實現與保證金是台幣(TAIFEX 保證金、點值 × 指數),跟帳戶幣不同:數字後面寫幣別,表底也不跟別的幣別加在一起。
  // 帳上不為 0 的每一列都進表底合計的分母(沒有細節的、含手動的以空物件記):缺一列,那一項就不畫(缺一列的和是低估)
  /* acct = 帳戶比帳本少時帳戶實際的量(trManualPart 的 out):那一口不是手動開的、是帳本多記,改寫「帳戶實際 N」、不註「含手動」 */
  function detRow(sym, tb, lot, as, manual, acct) {
    const hasManual = Math.abs(manual) > 1e-9, x = as ? det[sym] || {} : null, has = !!x && Object.keys(x).length > 0;
    const unit = unitHere, rowCcy = lot || zoneOfSym[sym] === TR_TXF_CCY ? TR_TXF_CCY : unit, ccy = rowCcy !== unit ? rowCcy : null, money = (v) => (ccy ? v + " " + ccy : v);
    if (x) detRows.push(Object.assign({ ccy: rowCcy || "" }, hasManual ? {} : x));
    if (!has && !hasManual) return;
    const td = trEl("td", "note po-det"), seg = (node) => { if (segN++) td.append(" · "); td.append(node); }; let segN = 0;
    const fewer = hasManual && typeof acct === "number", qty = (v) => (lot ? trLotsFmt(v, true) + " " + t(trLotsKey(Math.abs(v), "tr.lotsUnit", "tr.lotUnit")) : trFmt(v, true));
    if (hasManual) { const ml = trEl("span", "po-manual", fewer ? t("po.acctActual", { n: qty(acct) }) : t("po.manualPart", { n: qty(manual) })); ml.title = t(fewer ? "tr.acctActualTip" : "tr.unmanagedTip"); seg(ml); }
    if (has && "entry_price" in x) seg(t("po.dEntry", { v: trFmtPrice(x.entry_price) }));
    if (has && "unrealized_pnl" in x) seg(t("po.dUpnl", { v: money(trFmt(Math.round(x.unrealized_pnl) || 0, true)) }));   // 取整後是 0 寫「0」、不帶正負號
    if (has && "margin" in x) seg(t("po.dMargin", { v: money(trFmt(Math.round(x.margin))) }) + ("leverage" in x ? t("po.dLev", { x: x.leverage.toLocaleString("en-US", { maximumFractionDigits: 2 }) }) : ""));
    if (hasManual && has && !fewer) td.append(t("po.detInclManual"));
    const row = document.createElement("tr"); td.colSpan = cols; row.appendChild(td);
    const host = tb.lastChild; if (host && host.classList) host.classList.add("has-note");
    tb.appendChild(row); rowOf[sym] = row;   // 拒單接在細節行底下(列 → 細節 → 拒單,同網頁)
  }
  scroll.appendChild(tbl); frag.appendChild(scroll);
  if (!trade) return frag;
  /* 表底合計列:左邊未實現與保證金的合計(有細節的列全部都有才加,缺一列的和是低估),右邊「合計」＋各幣並列＋淨值倍數(跟金額表、啟動框同一個格式 trPlanTotal)。
     兩邊都不用「·」隔(會折行的列,spec display-ccy §4.5):左邊兩欄各自不斷行,倍數是合計後面另一塊 */
  const foot = trEl("div", "pf-total po-foot"); let footN = 0;
  const oneCcy = detRows.every((x) => x.ccy === (detRows[0] || {}).ccy);   // 台幣(口數列)與帳戶幣不相加
  const sumOf = (f) => (oneCcy && detRows.length && detRows.every((x) => f in x) ? detRows.reduce((s, x) => s + x[f], 0) : null);
  const su = sumOf("unrealized_pnl"), sm = sumOf("margin");
  if (su !== null || sm !== null) {
    const left = trEl("span", "po-gate");
    if (su !== null) left.appendChild(trEl("span", "f", t("po.dUpnl", { v: trFmt(Math.round(su) || 0, true) })));
    if (sm !== null) left.appendChild(trEl("span", "f", t("po.dMargin", { v: trFmt(Math.round(sm)) })));
    foot.appendChild(left); footN++;
  }
  // 右邊:合計算不出來(缺報價)時整段不畫——淨值×只拿帳戶幣那部分算,跟「—」放在一起互相矛盾(設計稽核電腦版必改 1)
  const pt = fundedN ? trPlanTotal(stored) : null;
  if (pt && pt.ok) {
    const right = trEl("span", "po-tot");
    right.appendChild(trEl("span", "lbl", t("tr.total")));
    const tot = trPaintSegs(right, pt.total);
    if (pt.mult) tot.appendChild(trMultEl(pt));
    foot.appendChild(right); footN++;
  }
  /* 下單失敗:每個還欠著單的標的各掛它最新的那一筆(trLiveOrderErrs,同網頁),掛在那一列底下(靠右,跟著差額);整台機器的平倉沒做成("*")放表底。
     音量各筆自己算(spec 丙案):對帳器在跑、而且是最近一輪的失敗 = 紅字「下單失敗:…」;否則降成灰字「上次下單失敗:…」帶時間。
     狀態跟頁頭同一個來源(envHeadState):雲端讀不到新狀態時兩處才不會一紅一灰 */
  const openSet = new Set(syms.filter((k) => (mine[k] || 0) !== 0));
  const errs = firstRead ? new Map() : trLiveOrderErrs(r.order_errors, pending, { open: openSet, twOpen: [...openSet].some((k) => !!trTxfSpec(k)), running, orders: r.orders, report: r, held: new Set(Object.keys((bk && bk.actual) || {}).filter((k) => bk.actual[k])) });
  const errLines = [], errFoot = [];
  errs.forEach((le, key) => {
    const sym = String(le.symbol || "—").replace(/@spot$/, ""), err = String(le.error || le.message || ""), closeAll = trIsCloseAll(err);
    const cd = trCloseDeferred(le, TR.env === "cloud");
    // 統一回覆休市(kind broker_session_closed,manager/reconciler._note_broker_shut;api P3):市場沒開、下個時段再送,不是下單失敗——灰字、不問 agent;
    // 照 kind 組句,不印機器原句(en 介面會整句中文;design review M8)
    const bsc = le.kind === "broker_session_closed";
    const loud = !closeAll && !bsc && trErrLoud(le, hs, TR.startAt, r.last_reconcile);
    // 保證金進場列(SPEC §3.2;lib 2026-11-20-d 起帶 leg):短附註,修法在合計列底下講一次(trLevFoot)。減碼、平倉腿與沒有 leg 的舊列照全文
    const lev = !cd && !bsc && !closeAll && le.kind !== "order_unconfirmed" && !TR_TW_NOTICE[le.kind] && !TR_OWN_WORDS.includes(le.kind) && le.leg === "entry" && trLevMarginRow(trOrderErrParse(err, le), le);
    errLines.push({ lev, loud });
    const unx = cd || bsc ? null : trUnxMode(r, le), say = cd || bsc ? null : trBookRow(le, running) || trCloseRowText(le, Date.now(), unx);
    const plain = say ? say.line : lev ? t(loud ? "po.marginShort" : "po.marginShortLast") : cd ? t(cd.rowNote) : bsc ? t("tr.ov.evBrokerShut") : le.kind === "order_unconfirmed" ? t(le.close_all === true ? (unx === "here" || trCloseRowGone(le) ? "tr.ov.evUnxUnconfirmed" : "tr.ov.evUnconfirmedCloseAllNote")   // close_all 優先(同網頁)
      : le.manual === true ? "tr.err.unconfirmedManual" : le.close_waits === true ? "tr.err.unconfirmedCloseWaits" : "tr.err.unconfirmed") : TR_TW_NOTICE[le.kind] || TR_OWN_WORDS.includes(le.kind) ? err.slice(0, 300) : trOrderErrParse(err, le) ? trOrderErrText("", err, le, trCloseShut(le) && trCloseRowGone(le)).replace(/^[\s:：—-]+/, "").replace(/^[a-z]/, (c) => c.toUpperCase()) : null;
    // 平倉沒做成、現在就要處理的也是紅字,時間照留;不併進 loud(那是「這張單會再送」,還會帶到合計列底下那段的顏色)
    const line = trEl("span", loud ? "pf-note err" : say && say.red ? "pf-note err past" : "pf-note past");
    if (say && say.tip) line.title = say.tip;
    // 節流中的重複失敗只更新那一列的 last_at／count(4647a2e):時間寫最後一次失敗(trLiveOrderErrs 比成交也看它)
    if (!loud) { const stamp = trErrStamp(le.last_at || le.ts, Date.now()); if (stamp) line.appendChild(trEl("span", "ts mono", stamp)); }
    // 不可信輸入(機器回報的原文):截長、走文字節點
    line.append(plain || (loud ? t("po.orderFailedRow", { err: trOrderErrRaw(err) }) : t("po.orderFailedLast", { err: trOrderErrRaw(err) })));
    // 「請 agent 查原因」:只把一句話填進本機聊天框、不送出(聊天框那一句離開了這一列,照舊帶標的);平倉失敗的答案就是那行字,不問
    if (!closeAll && !bsc && !TR_OWN_WORDS.includes(le.kind)) { const b = trEl("button", "btn-quiet tr-err-ask", t("tr.err.ask")); b.type = "button"; b.dataset.fk = "errask:" + key; b.addEventListener("click", () => trErrAsk(sym, err)); line.append(" ", b); }
    const host = rowOf[key];
    if (host) {
      const er = document.createElement("tr"), td = trEl("td", "note po-err"); td.colSpan = cols; td.appendChild(line); er.appendChild(td);
      host.classList.add("has-note");
      host.parentNode.insertBefore(er, host.nextSibling);
    } else { const f2 = trEl("div", "pf-foot"); f2.appendChild(line); errFoot.push(f2); }
  });
  if (footN) frag.appendChild(foot);
  // 保證金進場列的修法(SPEC §3.3):合計列正下方、跟表底其他說明並存時排最前面,一句一行
  const levFoot = trLevFoot(errLines, pt && pt.ok ? trLevFactNow(stored, r.states || {}, pt.x) : null);
  if (levFoot) levFoot.texts.forEach((s, i) => { const d = trEl("div", "pf-foot lev" + (levFoot.err ? " err" : ""), s); if (!i) trLevSeen(d, "pos"); frag.appendChild(d); });
  if (outside.length) frag.appendChild(trEl("div", "pf-foot", t("tr.unmanagedTip")));
  /* 等讀帳(第一次讀帳、永豐送單後的快照):表底一行圓環＋一句(.cx-wait 那組;設計 sinopac-equity-loader §3 #3／#4),帳上與差額的「—」才讀得出是在等。
     常駐程式死了／不知道就沒有人在讀:兩句都不出(轉一個不會結束的圈、等一個不會來的回報都比不放更糟) */
  if ((posPend || firstRead) && hs !== "dead" && hs !== "unknown") {
    const w = trEl("div", "pf-foot cx-wait"), sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true");
    w.append(sp, trEl("span", "", t(posPend ? "sp.posPending" : "cap.s.readRun"))); frag.appendChild(w);
  }
  errFoot.forEach((f2) => frag.appendChild(f2));
  return frag;
}
/* 帳戶回報的持倉細節(機器 v024 起;同網頁 pfLiveDetail):{ 列 key: { entry_price, unrealized_pnl, margin, leverage } },沒有 key 或不是有限值就不放;
   同一個 key 有兩列回報(兩家、群益兩個月份)對不準是哪一份,整列不給 */
function trPosDetail(r) {
  const out = {}, dup = {}, F = ["entry_price", "unrealized_pnl", "margin", "leverage"];
  trVenueIds(r).forEach((id) => { const e = trLiveEntry(r, id); if (!e || !e.ok || !e.positions) return;
    Object.keys(e.positions).forEach((s) => { const k = trTwFutVenue(id) ? trTwFutCanon(s) : trCanonSym(s); if (k in out) dup[k] = true;
      const p = e.positions[s] || {}, d = {}; F.forEach((f) => { if (typeof p[f] === "number" && isFinite(p[f])) d[f] = p[f]; }); out[k] = d; }); });
  Object.keys(dup).forEach((k) => { out[k] = {}; });
  return out;
}
/* 帳戶視圖的部位表列哪些策略:金額分到別的帳戶、這裡是 0 的不出「0／—／—」那一列;有部位的照列(要平的,或策略外)。
   這個帳戶一支都沒分到時照單帳戶「金額全 0 照畫」;部位讀不到時留著它下得了的,不當成沒有 */
function trFundedHere(r, stored) {
  const names = Object.keys(stored), blind = trPosUnread(r) || trAcctBookUnread(r);
  if (!names.some((n) => stored[n] > 0)) return stored;
  return names.filter((n) => stored[n] > 0 || (blind && trTradesRow(n, r, trVenueId()))).reduce((o, n) => { o[n] = stored[n]; return o; }, {});
}
/* 自動下單 › 部位的合計與啟動框那一句用同一個格式(設計 A6:數字不會兩樣)。stored = 機器回報的已存金額;
   支數與合計只算會下單的列(trOrderAmounts,照呼叫端當下的路由讀法);淨值倍數吃全部列。
   回 { ok: 合計算得出來(沒缺報價), total: { segs, missing }, mult: "淨值 1.42×" | "淨值 —" | "", x, eq, n: 會下單、有金額的策略數 } */
function trPlanTotal(stored, box) {
  /* 雲端換合約後待對上:trRowMoneyStored 的每點價值讀 ct.sent(新合約),口數就要配同一份(S.sent = trBase()),不能拿回報裡的舊口數——
     1 大台 → 20 微台那幾秒會把合計講成 1/20(稽核 P1-2)。ack 在機器寫檔之後才回,機器手上已經是那一份 */
  if (trCtPend()) stored = trBase() || stored;
  /* 整機層(多帳戶;程式稽核 r2 N6 分類表 C):會不會下單逐帳戶在視圖上判再加總——整機回報只看得到原本那個帳戶,永豐當原本帳戶、
     BTC 只分給 binance__a3 時會被判成不下單,整機框的計畫句整句不見。整機多帳戶不出淨值倍數 */
  const r0 = trReport(), each = r0 && !r0.__acct && trMulti(r0) ? trWholeEach(r0, (x) => trOrderAmounts(((x || {}).config || {}).amounts || {}), !box) : null;
  const am = stored || {}, eq = trEquity();
  const go = each ? Object.keys(am).reduce((o, n) => { o[n] = each.reduce((v, g) => v + ((g && Number(g[n])) || 0), 0); return o; }, {}) : trOrderAmounts(am);
  const zt = trZoneSum(am, eq, trRowMoneyStored, go);
  // 整機多帳戶不出淨值倍數(設計稽核 r3 §3):分母只有原本那個帳戶的淨值、跨幣也加不起來;要看倍數選進那個帳戶
  return { ok: !zt.total.missing, total: zt.total, mult: each ? "" : zt.multText, x: each ? null : zt.mult, eq: each ? null : eq, n: Object.keys(go).filter((k) => go[k] > 0).length };
}
/* 提醒曝光(feature_used;api 名字上限 16 字,網頁 GA4 叫 trade_lev_hint_pos_shown／trade_lev_hint_cfg_shown):
   節點真的進到視窗才送(隱藏分頁裡先畫好的不算)、本機記當天日期一天一次(同 upd_move_shown)。今天送過就不再 observe */
const TR_LEV_FEATURE = { pos: "lev_pos_shown", cfg: "lev_cfg_shown" };   // pos = 部位頁合計列底下那一段、cfg = 配置頁那一句
const TR_LEV_SEEN_KEY = "ws_lev_seen_day:";
function trLevSentToday(k) { try { return localStorage.getItem(TR_LEV_SEEN_KEY + k) === new Date().toDateString(); } catch (_) { return false; } }
const TR_LEV_SEEN_IO = typeof IntersectionObserver === "function" ? new IntersectionObserver((ents) => {
  ents.forEach((en) => {
    if (!en.isIntersecting) return;
    TR_LEV_SEEN_IO.unobserve(en.target);
    const k = en.target.dataset.lev;
    if (!Object.prototype.hasOwnProperty.call(TR_LEV_FEATURE, k) || trLevSentToday(k)) return;
    try { localStorage.setItem(TR_LEV_SEEN_KEY + k, new Date().toDateString()); } catch (_) { /* noop */ }
    trackFeature(TR_LEV_FEATURE[k]);
  });
}) : null;
let trLevWatched = [];
function trLevSeen(node, k) {
  node.dataset.lev = k;
  if (!TR_LEV_SEEN_IO) return;
  // 重畫拆掉的舊節點先放掉,observer 不一直抓著它們
  trLevWatched = trLevWatched.filter((n) => { if (n.isConnected) return true; TR_LEV_SEEN_IO.unobserve(n); return false; });
  if (trLevSentToday(k)) return;
  TR_LEV_SEEN_IO.observe(node); if (trLevWatched.indexOf(node) < 0) trLevWatched.push(node);
}
/* 部位頁合計列的淨值倍數(SPEC §3.5,canon › Tooltip;同網頁 pfMultEl):觸發點是一顆鈕,泡裡只有算式「分子 ÷ 淨值 帳戶幣」,
   分子或分母缺一個就不掛泡、只寫字。hover、鍵盤 focus 之外點一下也開(TR_MULT_TIP.open,點別處收);Esc 只收泡、焦點不動,
   離開或失焦後才再出現(TR_MULT_TIP.muted)。兩個狀態都跨輪詢重畫保留;焦點由 trPosFocusBack 認 data-fk 還回來 */
const TR_MULT_TIP = { open: false, muted: false, wired: false, fk: null };   // fk:開著的是哪一顆(全部帳戶時一組一顆)
function trMultEl(pt) {
  const eq = pt.eq, ok = typeof pt.x === "number" && isFinite(pt.x) && typeof eq === "number" && isFinite(eq) && eq > 0;
  if (!ok) return trEl("span", "n mult", pt.mult);
  // 同 trTipLabel 的鈕＋泡,只是 data-fk 固定(字裡的倍數每輪會變,重畫後才找得回同一顆)
  const w = trEl("span", "pf-mult-w"), b = trEl("button", "n mult tr-tipb", pt.mult), tip = trEl("span", "tip", trFmt(Math.round(pt.x * eq)) + " ÷ " + trFmt(Math.round(eq)) + (trUnit() ? " " + trUnit() : ""));
  b.type = "button"; b.dataset.fk = "po-mult"; tip.setAttribute("role", "tooltip"); tip.id = "tr-tip-" + (++trTipSeq); b.setAttribute("aria-describedby", tip.id);
  w.append(b, tip);
  b.classList.toggle("is-on", TR_MULT_TIP.open && !TR_MULT_TIP.muted && TR_MULT_TIP.fk === b.dataset.fk);
  if (TR_MULT_TIP.muted) b.setAttribute("data-tip-off", "");
  const back = () => { if (!b.isConnected) return; TR_MULT_TIP.muted = false; b.removeAttribute("data-tip-off"); };
  b.addEventListener("blur", back); b.addEventListener("mouseleave", back);
  trMultTipWire();
  return w;
}
function trMultTipSet(on, fk) {
  TR_MULT_TIP.open = on; TR_MULT_TIP.fk = on ? fk : null;
  document.querySelectorAll(".pf-total .tr-tipb.mult").forEach((x) => x.classList.toggle("is-on", on && x.dataset.fk === fk));
}
function trMultTipWire() {
  if (TR_MULT_TIP.wired || typeof document === "undefined" || typeof window === "undefined") return;
  TR_MULT_TIP.wired = true;
  document.addEventListener("click", (e) => {
    const b = e.target && e.target.closest ? e.target.closest(".pf-total .tr-tipb.mult") : null;
    if (b) { TR_MULT_TIP.muted = false; b.removeAttribute("data-tip-off"); }
    trMultTipSet(!!b && !(TR_MULT_TIP.open && TR_MULT_TIP.fk === b.dataset.fk), b ? b.dataset.fk : null);
  });
  // app.js tipEsc 只看 :hover／focus 的那顆;點開的(is-on)要這裡收。window capture:收到了就不往下關框
  window.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.isComposing || e.keyCode === 229) return;
    const shown = [...document.querySelectorAll(".pf-total .tr-tipb.mult")].filter((x) => x.getClientRects().length > 0 && !TR_MULT_TIP.muted
      && (x.classList.contains("is-on") || x.matches(":hover, :focus-visible")));
    if (!shown.length) return;
    trMultTipSet(false); TR_MULT_TIP.muted = true;
    shown.forEach((x) => x.setAttribute("data-tip-off", ""));
    e.preventDefault(); e.stopPropagation();
  }, true);
}
/* 啟動確認框最上面那一句(計畫句,spec display-ccy §4.6),回要放進框的幾行:會下單的列一支都沒有金額 = [](不出)。
   一種幣:「照策略組合 N 支策略，合計 ≈ X 下單。」一行;兩種以上:第一行只講支數、第二行「合計」＋並列;
   合計算不出來(缺報價)或一段都沒有只留第一行,句子裡不夾「—」。
   一種幣的合計包成 .plan-tot:句子裡的半形空格在 CJK 字旁只剩一條縫,「合計 ≈」要跟表底一樣分得開(同網頁 01b51a54);
   不是 ≈ 的合計不補(數字前面那一格空格就夠,補了變成兩格寬) */
function trPlanLine(stored) {
  const p = trPlanTotal(stored, true); if (!p.n) return [];   // 啟動框的計畫句
  const one = p.n === 1, segs = p.total.segs;
  if (p.ok && segs.length === 1) {
    const x = segs[0], txt = (x.approx ? "≈ " : "") + trFmt(x.approx ? Math.round(x.v) : x.v) + (x.ccy ? " " + x.ccy : "");
    const mark = "\u0000", parts = t(one ? "tr.startPlanOne" : "tr.startPlan", { n: String(p.n), total: mark }).split(mark), frag = document.createDocumentFragment();
    frag.append(parts[0], trEl("span", "plan-tot" + (x.approx ? " approx" : ""), txt), parts.slice(1).join(""));
    return [frag];
  }
  const first = t(one ? "tr.startPlanNOne" : "tr.startPlanN", { n: String(p.n) });
  if (!p.ok || segs.length < 2) return [first];
  const amt = trEl("span", "plan-amt");
  amt.appendChild(trEl("span", "lbl", t("tr.total"))); trPaintSegs(amt, p.total);
  return [first, amt];
}

/* ── 資產 / 交易歷史 / 設定 ───────────────────────────────────── */
function trPaintAssets(peek) {
  const box = $("tr-assets"), r = trReport() || {};
  const ids = trVenueIds(r);
  if (peek) return { data: [ids, r.account, trUnit()] };
  if (!trShould("assets", box, [ids, r.account, trUnit()])) return;
  box.textContent = "";
  trAssetsInto(box, r, ids);
}
function trAssetsInto(box, r, ids) {
  box.appendChild(trSec(trEl("span", "label", t("tr.account"))));
  ids.forEach((id) => {
    const e = trLiveEntry(r, id), row = trEl("div", "pf-acct");
    row.appendChild(trEl("span", "who", trVenueLabel(id, true)));
    const amt = trEl("span", "amt"); amt.appendChild(trEl("span", "lbl", t("tr.equity")));
    const ccy = (e && e.currency) || trUnit(), twd = ccy === "TWD";   // TWD 不給小數(canon Numbers:價格 = 整數 + 幣別後綴;同網頁 fmtAmount)
    const v = trEqOk(e) ? (twd ? trTwd(trLiveTotal(e)) : trFmt2(trLiveTotal(e))) : null;
    amt.appendChild(document.createTextNode(v == null ? "—" : v));
    if (v != null && ccy) amt.appendChild(trEl("span", "ccy", ccy));
    row.appendChild(amt); box.appendChild(row);
    // 錢包分佈(同雲端 buildAccountBlock):這份清單就是「錢在哪」的答案,常駐展開
    const wallets = trEqOk(e) ? trWalletRows(e) : [];
    if (wallets.length) {
      box.appendChild(trEl("div", "pf-wallets-cap", t("tr.acctBreakdown")));
      const list = trEl("div", "pf-wallets");
      wallets.forEach((w) => {
        const wr = trEl("div", "pf-wallet-row"), wa = trEl("span", "w-amt", trFmt2(w.amount));
        if (trUnit()) wa.appendChild(trEl("span", "ccy", trUnit()));
        wr.append(trEl("span", "w-name", trAcctLabel(w.key)), wa); list.appendChild(wr);
      });
      box.appendChild(list);
    }
    trPaintMargin(box, trMarginModel(e, r.account && r.account.read_at), ccy, twd);
  });
  // 持幣表(同雲端 appendHoldings):估不出價值的幣(下架幣之類)畫「—」但照列,藏起來 = 錢憑空消失
  const holds = trHoldingRows(r, ids);
  if (!holds.length) return;
  box.appendChild(trSec(trEl("span", "label", t("tr.holdings"))));
  const scroll = trEl("div", "pf-scroll"), tbl = trEl("table", "pf-tbl");
  tbl.appendChild(trHead([[t("tr.col.asset"), ""], [t("tr.col.qty"), "n"], [t("tr.col.value"), "n"]]));
  const tb = document.createElement("tbody");
  holds.forEach((h) => {
    const tr = document.createElement("tr"), c = trEl("td", "sym", h.asset);
    const tag = [h.venue ? trVenueLabel(h.venue, true) : "", h.wallet ? trAcctLabel(h.wallet) : ""].filter(Boolean).join(" ");
    if (tag) c.appendChild(trEl("span", "mkt-tag", tag));
    // 數量不再接幣名:第一欄就是那個幣(價值欄的 USDT 是換算單位,留著)
    // 計價幣(USDT 這類)與台幣照金額寫 2 位;幣量才到 8 位(QA 0159 #4:模擬帳戶 99,999.34551057)
    const n = Number(h.amount), cashLike = TR_QUOTE_SUFFIX.indexOf(String(h.asset).toUpperCase()) >= 0 || /^(USD|TWD)$/i.test(String(h.asset));
    const qc = trEl("td", "n", isFinite(n) ? n.toLocaleString("en-US", { maximumFractionDigits: cashLike ? 2 : 8 }) : "—");
    const val = trFmt2(h.usdt_value), vc = trEl("td", "n", val == null ? "—" : val);
    if (val != null) vc.appendChild(trEl("span", "ccy", "USDT"));   // usdt_value 本身就是 USDT 計價
    tr.append(c, qc, vc); tb.appendChild(tr);
  });
  tbl.appendChild(tb); scroll.appendChild(tbl); box.appendChild(scroll);
}
// 錢包 key → 顯示名(同雲端 acctLabel);沒對到的 key 原樣顯示,交易所新加的錢包不能因為沒翻譯就隱形
function trAcctLabel(k) {
  const L = {
    trading: t("tr.acct.trading"), unified: t("tr.acct.trading"), swap: t("tr.acct.swap"), futures: t("tr.acct.swap"),
    std_futures: t("tr.acct.stdFut"), coinm_perp: t("tr.acct.coinm"), copy_trading: t("tr.acct.copy"),
    spot: t("tr.acct.spot"), fund: t("tr.acct.fund"), funding: t("tr.acct.fund"), cash: t("tr.acct.cash"),
    cross_margin: t("tr.acct.crossMargin"), isolated_margin: t("tr.acct.isoMargin"),
    earn: t("tr.acct.earn"), options: t("tr.acct.options"), trading_bots: t("tr.acct.bots"),
  };
  return Object.prototype.hasOwnProperty.call(L, k) ? L[k] : String(k);
}
// 保證金區塊(trMarginModel 的畫法):caption 右側掛更新時間;風險指標的 label 掛解釋 tip,低於維持保證金 = 紅字 + mini tag(顏色不是唯一載體)
function trPaintMargin(box, m, ccy, twd) {
  if (!m) return;
  const cap = trEl("div", "pf-wallets-cap margin"); cap.appendChild(trEl("span", "", t("tr.margin")));
  if (m.at != null) { const u = trEl("span", "upd", t("tr.marginUpdated") + " "); u.appendChild(trEl("span", "ts", trStamp(m.at))); cap.appendChild(u); }   // 漢字不進 mono,只有時間
  box.appendChild(cap);
  const list = trEl("div", "pf-wallets"), L = { available: "tr.marginAvail", initial_margin: "tr.marginInitial", maintenance_margin: "tr.marginMaint" };
  const money = (v) => { const s = twd ? trTwd(v) : trFmt2(v), wa = trEl("span", "w-amt", s == null ? "—" : s); if (s != null && ccy) wa.appendChild(trEl("span", "ccy", ccy)); return wa; };
  m.rows.forEach((x) => { const wr = trEl("div", "pf-wallet-row"); wr.append(trEl("span", "w-name", t(L[x.key])), money(x.value)); list.appendChild(wr); });
  if (m.risk) {
    const wr = trEl("div", "pf-wallet-row risk"), nm = trEl("span", "w-name"); nm.appendChild(trTipLabel("", t("tr.riskRatio"), t("tr.riskRatioTip")));
    if (m.risk.below) nm.appendChild(trEl("span", "mini_tag danger", t("tr.belowMaint")));
    const pct = m.risk.ratio == null ? "—" : (m.risk.ratio < 0 ? "−" : "") + Math.abs(m.risk.ratio).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + "%";
    wr.append(nm, trEl("span", "w-amt" + (m.risk.below ? " danger" : ""), pct)); list.appendChild(wr);
  }
  box.appendChild(list);
}
// 「未確認成交」的說明:body 層級的 fixed 單例(同 report-wf 的 .wf-tip)——列在橫捲容器裡,行內氣泡會被裁掉。
// hover 與鍵盤 focus 開,點一下切換(觸控);leave / blur / Esc 收
let trHistTipEl = null, trHistTipAt = null, trHistTipOpened = 0, trHistTipQuiet = false;
function trHistTipBox() {
  if (trHistTipEl) return trHistTipEl;
  trHistTipEl = trEl("div", "tip hist-tip");
  trHistTipEl.id = "hist-tip";
  trHistTipEl.setAttribute("role", "tooltip");
  trHistTipEl.setAttribute("aria-hidden", "true");
  document.body.appendChild(trHistTipEl);
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.isComposing && e.keyCode !== 229 && trHistTipHide()) { e.preventDefault(); e.stopPropagation(); } }, true);   // 同 report-robust.js:先收泡泡、不往下傳
  const gone = () => { if (trHistTipAt && !trHistTipAt.getClientRects().length) trHistTipHide(); };
  document.addEventListener("pointermove", gone);
  document.addEventListener("keyup", gone);
  document.addEventListener("scroll", trHistTipHide, true);   // fixed 的氣泡不跟著觸發鈕捲
  if (window.blave && window.blave.onWindowActive) window.blave.onWindowActive((on) => { if (!on) trHistTipHide(); });
  return trHistTipEl;
}
function trHistTipShow(anchor, text) {
  const tip = trHistTipBox(), r = anchor.getBoundingClientRect();
  trHistTipAt = anchor; trHistTipOpened = Date.now();
  tip.textContent = text;
  tip.style.left = Math.max(0, Math.min(r.left, window.innerWidth - 272)) + "px";
  tip.classList.add("is-on");   // 先顯示才量得到高度:下方放不下(最舊那列在視窗底)就放上方
  const h = tip.offsetHeight;
  tip.style.top = (r.bottom + 6 + h > window.innerHeight ? Math.max(0, r.top - 6 - h) : r.bottom + 6) + "px";
  tip.setAttribute("aria-hidden", "false");
}
function trHistTipHide() {
  if (!trHistTipEl) return false;
  const shown = trHistTipEl.classList.contains("is-on");
  trHistTipAt = null;
  trHistTipEl.classList.remove("is-on");
  trHistTipEl.setAttribute("aria-hidden", "true");
  return shown;
}
function trHistTipBtn(text, tip, fk) {
  const b = trEl("button", "tr-tipb px", text);
  b.type = "button"; b.dataset.fk = fk;
  b.setAttribute("aria-describedby", "hist-tip");
  trHistTipBox();   // 先建好:讀屏第一次 focus 就念得到 aria-describedby 指的說明
  const open = () => { if (!trHistTipQuiet) trHistTipShow(b, tip); };
  b.addEventListener("mouseenter", open);
  b.addEventListener("focus", open);
  b.addEventListener("mouseleave", trHistTipHide);
  b.addEventListener("blur", trHistTipHide);
  // 觸控一點會先 focus 再 click:剛被 focus 打開的那一下不算「再點一次收起」
  b.addEventListener("click", () => { if (trHistTipAt === b && Date.now() - trHistTipOpened > 400) trHistTipHide(); else open(); });
  return b;
}
// 這筆單的金額是什麼幣:全部帳戶照單上那個帳戶的幣(原本那個可能是台幣帳戶);其他照看著的那個帳戶
function trOrderCcy(r, o) {
  const id = o.account || o.exchange;
  if (!id || !trAllAccts(r)) return trUnit();
  const e = trLiveEntry(r, id); return (e && e.currency) || trVenueCcy(trAcctVenue(id));
}
function trPaintHist() {
  const box = $("tr-hist"), r = trReport() || {};
  const orders = trOrdersShown(r).slice().reverse();
  if (!trShould("hist", box, [orders, trUnit(), TR.list.map((x) => x.displayName), trMulti(r) && !r.__acct ? trAcctList(r).map((a) => [a.id, a.name, trOrderCcy(r, { account: a.id })]) : null])) return;
  const refocus = trPosFocusOf(box), tipWasOn = !!trHistTipAt;
  trHistTipHide();
  box.textContent = "";
  box.appendChild(trSec(trEl("span", "label", t("tr.recentOrders"))));
  if (!orders.length) { box.appendChild(trEl("div", "pf-state", t("tr.noOrders"))); return; }
  const byAcct = trMulti(r) && !r.__acct, log = trEl("div", byAcct ? "pf-log has-acct" : "pf-log");   // 全部帳戶:最後一欄寫帳戶名(= 網頁)
  const ccyOf = (o) => (byAcct ? trOrderCcy(r, o) : trUnit()), money = orders.filter((o) => !trOrderLots(o)), ccys = [...new Set(money.map(ccyOf))];
  if (ccys.length > 1) log.classList.add("multi-ccy");   // 窄欄不收列內的幣別(表下一行只寫得下一種)
  orders.forEach((o) => {
    if (!o || typeof o !== "object") return;
    // fill_state:runtime portfolio_reporter.pair_unconfirmed_orders 配好的(各表面同一份規則,這裡只照著畫)
    const fstate = o.fill_state, unsettled = fstate === "unconfirmed" || fstate === "unfilled";
    const row = trEl("div", fstate === "unfilled" ? "pf-log-row unfilled" : "pf-log-row");
    row.appendChild(trEl("span", "ts mono", trStamp(o.ts)));
    const sell = o.action === "SELL";
    const act = trEl("span", "act " + (unsettled ? "pend" : sell ? "sell" : "buy"), sell ? t("tr.sell") : t("tr.buy"));
    // 由哪些策略觸發:除錯用的補充,收進 title(這一列在橫捲容器裡,氣泡會被裁掉)
    const who = (Array.isArray(o.contributors) ? o.contributors : []).map((c) => (typeof c === "string" ? c : c && c.strategy)).filter(Boolean);
    if (who.length) act.title = t("tr.contributors", { names: who.map(trDisplay).join(LANG === "zh" ? "、" : ", ") });
    row.appendChild(act);
    const sym = String(o.symbol || ""), ss = trEl("span", "");
    if (!(trOrderLots(o) && trTxfSymInto(ss, trOrderContract(o)))) { ss.className = "mono"; ss.textContent = sym.replace(/@spot$/, ""); const tw = trTwNameEl(sym); if (tw) ss.appendChild(tw); }
    ss.appendChild(trEl("span", "mkt-tag", t(trMktKey(sym, false, !!o.asset_spec && o.asset_spec.type === "futures_contracts"))));
    row.appendChild(ss);
    // 金額 = 交易所實際成交(Σ 數量×成交價);任一腿缺成交資料就整筆退回委託目標(部分和比意圖值更誤導)
    const legs = Array.isArray(o.legs) ? o.legs : [];
    let fill = 0;
    const hasFill = legs.length > 0 && legs.every((l) => {
      const ok = l && typeof l.executed_qty === "number" && l.executed_qty > 0 && typeof l.fill_price === "number" && l.fill_price > 0;
      if (ok) fill += l.executed_qty * l.fill_price; return ok;
    });
    const target = Math.abs(typeof o.signed_diff === "number" ? o.signed_diff : NaN);
    const amt = trEl("span", "amt mono");
    if (trOrderLots(o)) {
      // 口數單(同網頁):欄位寫「N 口」(群益整條鏈的原生單位);TWD 名目市值是推導值,收進 title,算不出就不掛
      const n = trOrderLotsQty(o), lots = trFmt(n), cv = trOrderCv(o);
      amt.textContent = lots == null ? "—" : lots;
      if (lots != null) {
        amt.appendChild(trEl("span", "ccy lots", t(trLotsKey(n, "tr.lotsUnit", "tr.lotUnit"))));
        if (hasFill && cv) amt.title = t("tr.orderNotional", { amount: trFmt(fill * cv) + " TWD" });
      }
    } else {
      const val = trFmt(hasFill ? fill : target);
      amt.textContent = val == null ? "—" : val;
      if (val != null) {
        const ccy = ccyOf(o); if (ccy) amt.appendChild(trEl("span", "ccy", ccy));
        if (hasFill && target > 0 && trFmt(target) !== val) amt.title = t("tr.orderTarget", { amount: ccy ? trFmt(target) + " " + ccy : trFmt(target) });
      }
    }
    row.appendChild(amt);
    const px = legs.map((l) => trFmtPrice(l && l.fill_price)).filter(Boolean);
    if (fstate === "unconfirmed") row.appendChild(trHistTipBtn(t("tr.fillUnconfirmed"), t("tr.fillUnconfirmedTip"), "hist:" + o.ts + ":" + sym + ":" + o.action));
    else if (fstate === "unfilled") row.appendChild(trEl("span", "px", t("tr.fillNone")));
    else if (fstate === "late" && !px.length) row.appendChild(trEl("span", "px", t("tr.pxUnreported")));
    else row.appendChild(trEl("span", "px mono", px.length ? "@ " + px.join(" → ") : ""));
    const oid = byAcct ? String(o.account || o.exchange || "") : "";
    row.appendChild(oid ? trAcctNameEl(r, oid) : trEl("span", "ex mono", trVenueLabel(String(o.exchange || ""), true)));
    log.appendChild(row);
  });
  box.appendChild(log);
  // 窄欄(<520)時列內的幣別收到這一行;口數單的「口」留在列內,全是口數單時這一行沒有對象,不出
  if (ccys.some((c) => !c)) box.appendChild(trEl("div", "pf-foot", t("tr.ccyUnknown")));
  else if (ccys.length === 1) box.appendChild(trEl("div", "pf-foot unit-note", t("tr.unitNote", { c: ccys[0] })));
  // 重畫後焦點回到同一顆「未確認成交」;那一列不在了就不搶焦點(不走 trPosFocusBack 的 #po-h 兜底:那在別的分頁)
  // 焦點還回去會再觸發 focus:重畫前氣泡是收著的(例如剛按 Esc)就別讓它自己打開
  if (refocus) { const b = [...box.querySelectorAll("[data-fk]")].find((x) => trPosKey(x) === refocus); if (b) { trHistTipQuiet = !tipWasOn; b.focus({ preventScroll: true }); trHistTipQuiet = false; } }
}
/* 設定 › 帳戶的帳戶清單(多帳戶;spec desktop-multi-account §3「設定 › 帳戶：清單」、參照面網頁 pfAcctListSection):每個帳戶一列,
   名稱｜交易所(名稱就是交易所名時不重複寫)｜狀態詞。狀態詞與紅點照 trAcctState(= 網頁 pfAcctState)。
   這一刀只讀:改名、換金鑰、逐帳戶解除、〔新增帳戶〕跟著指令通道那一刀(argsOk 帶帳戶、主行程 trusted 新增)一起出。單帳戶回 null,畫面不變 */
function trAcctRowsSig(r) { return trMulti(r) ? LANG + "|" + TR.env + "|" + JSON.stringify([trAcctList(r, (v) => trVenueLabel(v, true)).map((a) => [a.id, a.name, trAcctRowView(TR.st, a), trAcctStateHere(r, a, true), ((e) => e && trStopText(e, e.text, a))(trAcctSay(TR, a.id))]), TR.acctErrs || null, TR.acctBusy || null, Object.keys(TR.pendBy || {}), trAcctCanAdd(r)]) : ""; }
/* 設定 › 帳戶 的多帳戶版型(待設計師定):"both" = 原本那一列＋帳戶清單(這一刀的預設,原本那一列的重新測試、券商〔繼續〕都還在);
   "list" = 多帳戶時只畫清單(同網頁 pfAcctListSection) */
const MACCT_SET_LAYOUT = "list";   // 設計稽核 12-19 §3 選 list;兩個視角都是(雲端帶帳戶的指令與頂列觸發器 F 第八刀接好)
// 設定 › 帳戶 只畫清單(不畫原本那一列):多帳戶。原本那一列的〔重新測試〕〔繼續／重新登入〕搬進清單列(trAcctRows)
function trSetList(r) { return MACCT_SET_LAYOUT === "list" && trMulti(r); }
/* 頂列帳戶觸發器(設計稽核 M7;spec §3「帳戶選單：觸發器＋清單」、canon strategy-report › 帳戶記號:電腦版在中欄頂列;參照面網頁 pfAcctTrigger):
   多帳戶才有(兩個視角),取代頂列的錢記號。選單第一列「全部帳戶」、其下每個帳戶一列(名稱｜交易所 · 狀態,紅點同清單)。
   TR.scope = 選的帳戶 id(null = 全部);跟策略組合的 TR.poAcct 分開記(程式稽核 P2-1),選了帳戶才把策略組合也帶到同一個帳戶(同網頁 pfSetScopeNow)。
   選的帳戶不在清單了退回全部(不退 list[0])。送 macct_scope l_all／l_one */
function trScopeAcct(r) {
  if (!trMulti(r) || !TR.scope) return null;
  const a = trAcctList(r, (v) => trVenueLabel(v, true)).find((x) => x.id === TR.scope);
  if (!a && trAcctList(r).length) TR.scope = null;
  return a || null;
}
/* 帳戶範圍的〔啟動下單〕要不要擋(程式稽核 r3 R1;= 網頁 pfUbGateNow 看著一個帳戶那半):只擋正在平倉後解除的就是這個帳戶——
   這邊送的(TR.ub.id)、或回報說它自己的 unbind_after_close 還在跑(沒停住)。別的帳戶在解不擋(canon unbind-positions:其他帳戶全程照跑) */
function trUbGateAcct(a) {
  const u = a && a.unbind_after_close;
  return !!a && ((!!TR.ub && TR.ub.state === "run" && TR.ub.id === a.id) || (!!u && typeof u === "object" && u.held !== true));
}
const TR_ACCT_ACT_KEY = { pause: "tr.stopKeep", start: "tr.start", amt: "po.goAmounts", rekey: "cx.changeKey", retest: "cx.retest", cont: "cap.continue", relogin: "tr.presRelogin", confirm: "tr.acct.btn" };
// a:Hyperliquid 沒有金鑰可換,同一個動作寫〔續期〕／〔重新連接〕／〔換錢包〕(trHlBtnKey)
function trAcctActText(act, head, a) { return t(act === "rekey" && a.venue === HYPERLIQUID ? trHlBtnKey(trReport() || {}, a.id, Date.now()) : act === "amt" && head ? "tr.goCfgSet" : act === "retest" && TR.cx.retest ? "cx.retesting" : TR_ACCT_ACT_KEY[act]); }
// 這一邊給不給換這家的金鑰(這台電腦照本機開放的交易所,雲端照雲端連接框那一份)
function trAcctCanRekey(a) {
  return TR.env === "local" ? CX_LOCAL_REAL.indexOf(a.venue) >= 0 && cxVenueOpen(a.venue)
    : Object.prototype.hasOwnProperty.call(CX_VENUES, a.venue) && cxVenueOpen(a.venue) && !cxCloudBehind(a.venue);
}
// 鈕的停用:這個帳戶有指令在送、正在平倉後解除(只擋啟動)。busy = 轉圈
function trAcctBtnGate(b, a, act) {
  const busy = trAcctPend(a.id) || TR.acctBusy === a.id, ub = act === "start" && trUbGateAcct(a);
  b.setAttribute("aria-disabled", busy || ub || (act === "retest" && !!TR.cx.retest) ? "true" : "false");
  b.title = ub ? t("tr.ub.runLine") : "";
  return busy;
}
function trAcctPend(id) { return !!trSlot(TR, id); }
// 這個帳戶現在的那顆鈕:有指令在途時一律是暫停(啟動在途按得下去,暫停在途停用),其餘照 trAcctRowView
function trAcctActNow(a, head) { return trAcctPend(a.id) ? "pause" : trAcctRowView(TR.st, a)[head ? "headAct" : "act"]; }
/* 選了一個帳戶、帳戶層時的主鈕(trAcctRowView 的 headAct;沒有能按的就不出)。回 true = 主鈕已畫好;整機層回 false,照整機鈕 */
function trPaintScopeBtn(b) {
  const r = trReport() || {}, a = trScopeLayer(r) ? trScopeAcct(r) : null;
  if (!a) { delete b.dataset.scope; delete b.dataset.act; return false; }
  const pend = trSlot(TR, a.id), starting = trStartPending(pend);
  let act = trAcctActNow(a, true);
  if (act === "rekey" && !trAcctCanRekey(a)) act = "none";
  if (!starting) trPaintGoStop(false);
  trPaintNoAmt(null); trPaintGoCfg(null);
  const pc = $("tr-pres-continue"); if (pc) { if (document.activeElement === pc) $("tr-h").focus(); pc.remove(); }
  if (act === "none") { if (document.activeElement === b) $("tr-h").focus(); b.remove(); return true; }
  b.dataset.scope = a.id; b.dataset.act = act; b.textContent = trAcctActText(act, true, a);
  b.className = act === "pause" ? "btn-out" : "btn-fill"; b.hidden = false; b.disabled = false; b.removeAttribute("aria-describedby");
  const busy = trAcctBtnGate(b, a, act);
  b.classList.toggle("is-busy", busy);
  // 在途同整台那一套:主鈕寫啟動中…／暫停中…、不能按;啟動在途時旁邊那顆〔暫停下單〕按得下去
  if (pend) { b.textContent = t(starting ? "tr.starting" : "tr.stopping"); if (starting) { b.className = "btn-fill is-busy"; b.setAttribute("aria-describedby", "tr-go-hint"); trPaintGoStop(true); } }
  return true;
}
/* 帳戶範圍的鈕能不能出:帳戶層,而且整台的指令沒在送 */
function trScopeLayer(r) { return !!r && !r.__acct && !TR.pending && trAcctLayerOf(TR.st); }
// 全部帳戶、帳戶層(策略組合頁不算)
function trAllLayer() { const r = trReport(); return TR.view !== "po" && !!r && !trScopeAcct(r) && trScopeLayer(r); }
/* 頁首狀態句跑在哪個帳戶的視圖上(= 網頁 pfLensId 的自動下單那半):選了帳戶、而且不在整機層(trScopeLayer 用原回報算);策略組合頁不換 */
function trScopeHeadAcct() {
  const r = trReport();
  if (TR.view === "po" || !r || r.__acct) return null;
  const a = trScopeAcct(r);
  return a && trScopeLayer(r) ? { id: a.id, name: a.name } : null;
}
// 部位、資產、交易歷史跟著選的帳戶(整機層也換:看的是那個帳戶的帳,不是狀態;= 網頁 pfLens 不分整機層)。
// 總覽不換:曲線、績效、月報酬、出入金、事件都是平台那一份(整台),只換統計格會同頁兩種口徑;網頁總覽怎麼分帳戶待對照
function trScopeTabAcct() {
  const r = trReport();
  if (TR.view === "po" || ["pos", "assets", "hist"].indexOf(TR.tab) < 0 || !r || r.__acct) return null;
  const a = trScopeAcct(r);
  return a ? { id: a.id, name: a.name } : null;
}
// 主鈕那一半要的整機值(頁首文字跑在帳戶視圖上時另外算一次;= trPaintHeadText 回的那四個)
function trHeadRaw() {
  const state = envHeadState(TR.st, Date.now()), ro = TR.env === "cloud", stopped = ro && envCloudKind(TR.st) === "stopped";
  return { state, ro, stopped, failStop: trFailStopped(state, trReport() || {}) && !trHeadParts(state, trZNow(state)).read };
}
let trAcctMenuEl = null, trAcctMenuOn = false;
function trPaintAcctTrig() {
  const r = trReport() || {}, on = trMulti(r) && trAcctList(r).length > 0, tb = $("tr-tb");
  let b = $("tr-acct-trig");
  $("tr-tb-mode").hidden = $("tr-tb-mode").hidden || on;
  if (!on) { if (b) { if (document.activeElement === b) $("tr-h").focus(); b.remove(); } if (trAcctMenuOn) trAcctMenuClose(false); return; }
  if (!b) { b = trEl("button", "acct-trig"); b.type = "button"; b.id = "tr-acct-trig"; b.setAttribute("aria-haspopup", "menu"); b.addEventListener("click", () => (trAcctMenuOn ? trAcctMenuClose(true) : trAcctMenuShow(b))); tb.insertBefore(b, $("tr-tb-mode")); }
  // 策略組合頁:觸發器就是那一頁的帳戶選單(設計稽核 r2 N4,= 網頁 pfAcctTrigger(false)):寫看著的那個帳戶,選單不列「全部帳戶」
  const po = TR.view === "po", list = trAcctList(r, (v) => trVenueLabel(v, true)), lost = po && trPoUnread(TR, r), a = lost ? { id: TR.poSeen.id, name: TR.poSeen.name, venue: trAcctVenue(TR.poSeen.id) } : po ? list.find((x) => x.id === trPoAcct(r)) || null : trScopeAcct(r), label = a ? a.name : t("macct.all");
  // n = 沒在下單的帳戶(= 網頁):開通中、起不來的照理會下單,不算
  // 看著哪個範圍,紅點只講那個範圍(設計稽核 §3.6);選單裡別的帳戶照亮
  const alerts = (lost ? [] : a ? [a] : list).filter((x) => trAcctRowView(TR.st, x).dot === "red").length, n = a ? 0 : list.filter((x) => { const s = trAcctStateHere(r, x); return !trAcctRuns(s) && s !== "unknown" && !trAcctNoRow(TR.st); }).length;
  const sig = JSON.stringify([LANG, label, alerts, n, trAcctMenuOn, po, a && a.venue]);
  if (b.dataset.sig === sig) return;
  b.dataset.sig = sig; b.textContent = "";
  b.setAttribute("aria-expanded", trAcctMenuOn ? "true" : "false");
  b.setAttribute("aria-label", t(a ? "macct.ariaOne" : alerts && n ? "macct.ariaN" : "macct.aria", { label, n }));   // 只有 nobeat 紅點時 n 是 0:不念「0 個沒在下單」(= 網頁)
  if (alerts) { const d = trEl("span", "acct-dot"); d.setAttribute("aria-hidden", "true"); b.appendChild(d); }
  if (a && TR_ACCT_LOGO.indexOf(a.venue) >= 0) b.appendChild(trAcctLogo(a.venue));   // 「全部帳戶」、沒有圖的不留空位(= 網頁)
  b.appendChild(trEl("span", "tx", label)); b.title = a ? a.name + " · " + trVenueLabel(a.venue, true) : label;
  const cv = trEl("span", "ct-cv"); cv.setAttribute("aria-hidden", "true"); b.appendChild(cv);
}
function trAcctMenuShow(trig) {
  if (!trAcctMenuEl) {
    trAcctMenuEl = trEl("div", "ct-menu acct-menu"); trAcctMenuEl.id = "tr-acct-menu"; trAcctMenuEl.setAttribute("role", "menu"); trAcctMenuEl.hidden = true;
    trAcctMenuEl.addEventListener("keydown", (e) => {
      const items = [...trAcctMenuEl.querySelectorAll(".ct-mi")], i = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); trAcctMenuClose(true); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus(); }
      else if (e.key === "Home" || e.key === "End") { e.preventDefault(); items[e.key === "Home" ? 0 : items.length - 1].focus(); }
      else if (e.key === "Tab") trAcctMenuClose(false);
    });
    document.addEventListener("pointerdown", (e) => { if (trAcctMenuOn && !trAcctMenuEl.contains(e.target) && !($("tr-acct-trig") && $("tr-acct-trig").contains(e.target))) trAcctMenuClose(false); }, true);
    window.addEventListener("resize", () => { if (trAcctMenuOn) trAcctMenuClose(false); });
    document.body.appendChild(trAcctMenuEl);
  }
  const r = trReport() || {}, po = TR.view === "po", cur = po ? trAcctList(r).find((x) => x.id === trPoAcct(r)) || null : trScopeAcct(r), m = trAcctMenuEl;
  trAcctMenuOn = true; m.textContent = ""; m.setAttribute("aria-label", t("macct.scopeLabel"));
  const item = (label, tail, checked, alert, pick, venue) => {
    const it = trEl("button", "ct-mi acct-mi"); it.type = "button"; it.tabIndex = -1; it.setAttribute("role", "menuitemradio"); it.setAttribute("aria-checked", checked ? "true" : "false");
    if (venue) it.appendChild(trAcctLogo(venue));
    it.appendChild(trEl("span", "nm", label));
    if (tail) { const v = trEl("span", "acct-tv"); if (alert) { const d = trEl("span", "acct-dot"); d.setAttribute("aria-hidden", "true"); v.appendChild(d); } v.appendChild(document.createTextNode(tail)); it.appendChild(v); }
    it.addEventListener("click", () => { trAcctMenuClose(false); pick(); const tg = $("tr-acct-trig"); if (tg) tg.focus(); });
    m.appendChild(it);
  };
  if (!po) { item(t("macct.all"), null, !cur, false, () => trSetScope(null)); const dv = trEl("div", "acct-dv"); dv.setAttribute("role", "separator"); m.appendChild(dv); }
  trAcctList(r, (v) => trVenueLabel(v, true)).forEach((a) => {
    const rv = trAcctRowView(TR.st, a), ven = trAcctVenShown(a), word = trAcctWord(rv.word);
    item(a.name, (ven ? ven + " · " : "") + word, !!cur && cur.id === a.id, rv.dot === "red", () => trSetScope(a.id), a.venue);
  });
  m.hidden = false; trig.setAttribute("aria-expanded", "true"); trig.dataset.sig = "";
  const rc = trig.getBoundingClientRect(), gap = 8, pw = m.offsetWidth, ph = m.offsetHeight;
  m.style.left = Math.round(Math.max(gap, Math.min(rc.left, window.innerWidth - gap - pw))) + "px";
  m.style.top = Math.round(rc.bottom + gap + ph > window.innerHeight - gap && rc.top - gap - ph > gap ? rc.top - gap - ph : rc.bottom + gap) + "px";
  const on = m.querySelector('[aria-checked="true"]') || m.querySelector(".ct-mi"); if (on) on.focus();
}
function trAcctMenuClose(refocus) {
  if (!trAcctMenuOn) return;
  trAcctMenuOn = false; if (trAcctMenuEl) trAcctMenuEl.hidden = true;
  const tg = $("tr-acct-trig"); if (tg) { tg.setAttribute("aria-expanded", "false"); tg.dataset.sig = ""; if (refocus) tg.focus(); }
}
// 換範圍:選了帳戶時策略組合也帶到這個帳戶(有草稿先問,同網頁 pfPoSwitch);全部只換頁首。策略組合頁的觸發器也走這裡
function trSetScope(id, then) {
  const S = TR, go = () => { S.scope = id; S.sig.pos = S.sig.assets = S.sig.hist = null; if (id && id !== trPoAcct(trReport())) { S.poAcct = id; S.poSeen = null; S.edits = {}; S.raw = {}; S.picked = null; S.ct.edits = {}; S.sig.cfg = null; S.poGone = null; } trackEvent("macct_scope", { to: S.env === "cloud" ? (id ? "c_one" : "c_all") : (id ? "l_one" : "l_all") }); trPaint(); if (then) then(); };
  if (id && id !== trPoAcct(trReport()) && trDraftUnsaved(S)) { confirmBox({ title: t("macct.switchTitle", { name: trPoName(TR, trReport(), trPoAcct(trReport())) }), lines: [], ok: t("macct.switchOk"), opener: $("tr-acct-trig"), onOk: go }); return; }
  go();
}
/* api 的電腦版名單(account_status.can_add_local,B0):一分鐘問一次;問不到、沒欄位都當不能新增 */
const TR_ACCT_API = { at: 0, ok: null, busy: false };
function trAcctApiOk() {
  if (!TR_ACCT_API.busy && Date.now() - TR_ACCT_API.at > 60000 && window.blave && typeof window.blave.accountStatus === "function") {
    TR_ACCT_API.busy = true;
    Promise.resolve().then(() => window.blave.accountStatus()).then((b) => { TR_ACCT_API.ok = b ? b.can_add_local === true : null; }, () => { TR_ACCT_API.ok = null; })
      .finally(() => { TR_ACCT_API.busy = false; TR_ACCT_API.at = Date.now(); if (TR.open && TR.view === "tr") trPaintSet(); });
  }
  return TR_ACCT_API.ok;
}
// 〔新增帳戶〕出不出:這台電腦照 §5.1;雲端視角照 api 的 multi_account(= 網頁 pfAcctCanAdd,accounts.gate(new=True)),主機要在跑、帳戶數未到上限
function trAcctCanAdd(r) {
  if (TR.env === "cloud") return trAcctCanAddCloud(r, TR.st && TR.st.cloud, envCloudKind(TR.st));
  return TR.env === "local" && trAcctCanAddLocal(r, trAcctApiOk());
}
// 雲端主機能新增但帳戶數已到上限(〔新增帳戶〕因此不出,要講上限;= 網頁清單下那一行)
function trAcctCloudFull(r, c) { const m = c && c.multi_account; return !!m && m.can_add === true && !!r && trMulti(r) && trAcctList(r).length >= (m.max || TR_ACCT_MAX); }
function trAcctCanAddCloud(r, c, kind) {
  const m = c && c.multi_account;
  if (!m || m.can_add !== true || kind !== "running" || !r) return false;
  return (trMulti(r) ? trAcctList(r).length : trVenueIds(r).length) < (m.max || TR_ACCT_MAX);
}
/* 設定 › 帳戶的帳戶清單(多帳戶;spec §3「設定 › 帳戶：清單、就地改名、〔新增帳戶〕、〔解除連接〕」,參照面網頁 pfAcctListSection):
   每列 名稱(就地改名)｜交易所｜狀態｜〔換金鑰〕或搬來的〔重新測試〕〔繼續〕｜〔確認帳戶〕｜〔解除連接〕;暫停／啟動在頁首(兩個視角同一套)。單帳戶只有〔新增帳戶〕或 null */
// 設定 › 帳戶 標題列:組標題＋靠右的〔新增帳戶〕(單、多帳戶都在這裡;不能新增就沒有這顆)
function trAcctHead(r) {
  const h = trEl("div", "pfs-head"); h.appendChild(trEl("h6", "", t("tr.account")));
  if (trAcctCanAdd(r)) {
    const add = trEl("button", "pf-act macct-add", t("macct.add")); add.type = "button"; add.id = "macct-add"; add.disabled = !!TR.acctBusy;
    add.addEventListener("click", () => trAcctKeyOpen(add, null)); h.appendChild(add);
  }
  return h;
}
// 新增失敗:不屬於哪一列,掛在卡片下
function trAcctAddErr() {
  const e = trAcctSay(TR, null); if (!e) return null;
  const er = trEl("p", "pfs-note err macct-err", e.text); er.setAttribute("role", "alert"); return er;
}
function trAcctRows(r) {
  const list = trAcctList(r, (v) => trVenueLabel(v, true));
  if (!list.length) return null;
  // 雲端視角(Wei 裁 1A):改名、暫停、啟動、解除、確認帳戶走雲端那條帶帳戶的指令(api B0 收同網頁形狀);換金鑰與新增這一刀只在這台電腦
  const local = TR.env === "local", acts0 = local || TR.env === "cloud", frag = document.createDocumentFragment(), legacy = trAcctLegacy(r);
  const ul = trEl("ul", "pfs-card macct-list"); ul.setAttribute("aria-label", t("macct.listLabel"));
  list.forEach((a) => {
    const li = trEl("li", "cx-row macct-row"), s = trAcctStateHere(r, a), ven = trVenueLabel(a.venue, true), busy = !!TR.acctBusy;
    li.dataset.acct = a.id; li.appendChild(trAcctLogo(a.venue));
    if (acts0) {
      const inp = trEl("input", "macct-nm"); inp.type = "text"; inp.id = "macct-nm-" + a.id; inp.maxLength = 20; inp.value = a.name; inp.title = a.name; inp.disabled = busy;
      inp.setAttribute("aria-label", t("macct.name") + " · " + ven);
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") inp.blur(); else if (e.key === "Escape") { inp.value = a.name; inp.blur(); } });
      inp.addEventListener("change", () => trAcctRename(a, inp));
      const said = trAcctSay(TR, a.id); if (said) inp.addEventListener("blur", () => { if (trAcctSay(TR, a.id) === said) trAcctRename(a, inp); });   // 沒改就離開不會有 change
      const hit = trEl("label", "macct-nmw"); hit.appendChild(inp); li.appendChild(hit);   // 外觀 32、熱區 44
    } else { const nm = trEl("span", "n", a.name); nm.title = a.name; li.appendChild(nm); }
    /* 交易所｜狀態(網頁 .pfs-meta):寬欄各佔一欄、窄欄併成名稱下一行「交易所 · 狀態」。名稱就是交易所名時交易所格留空(欄位照樣對齊) */
    const meta = trEl("span", "macct-meta"), v = trEl("span", "macct-ven", trAcctVenShown(a)); v.title = v.textContent; meta.appendChild(v);
    if (s === "fail" && v.textContent) { const sep = trEl("span", "macct-sep", "·"); sep.setAttribute("aria-hidden", "true"); meta.appendChild(sep); }
    // 狀態只在連接失敗時寫(修法就在這一列);其他狀態在總覽的帳戶表
    if (s === "fail") {
      const st = trEl("span", "cn-st macct-st"), m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true");
      st.append(m, trEl("span", "", trAcctWord("fail"))); meta.appendChild(st);
    }
    li.appendChild(meta);
    if (acts0 && s !== "unknown") {
      const acts = trEl("span", "pf-acts macct-acts"), btn = (key, idp, fn) => { const b = trEl("button", "pf-act", t(key)); b.type = "button"; b.id = idp + a.id; b.disabled = busy; b.addEventListener("click", () => fn(b)); acts.appendChild(b); return b; };
      /* 原本那一列的出口搬進來(設計稽核 §3 版型 list):原本那個帳戶連接失敗給〔重新測試〕、券商開通中或登入停了給〔繼續〕／〔重新登入〕,取代〔換金鑰〕 */
      // 出口照帳戶自己的狀態挑,跟帳戶表列尾同一支(trAcctExit;整機暫停時讀帳失敗、登入停了的出口照給)
      const ex = trAcctExit(r, a);
      // Hyperliquid 沒有金鑰可換:同一個位置放〔續期〕／〔重新連接〕／〔換錢包〕
      if (ex === "rekey" && a.venue === HYPERLIQUID) { if (trAcctCanRekey(a)) btn(trHlBtnKey(r, a.id, Date.now()), "macct-rk-", (b) => cxHlOpen(b, a)); }
      else if (ex === "retest") btn(TR.cx.retest ? "cx.retesting" : "cx.retest", "macct-rt-", () => cxRetest());
      else if (ex === "cont" || ex === "relogin") btn(TR_ACCT_ACT_KEY[ex], "macct-cont-", (b) => cxModalOpen(b, a.venue));
      else if (trAcctCanRekey(a)) btn("cx.changeKey", "macct-rk-", (b) => trAcctKeyOpen(b, a));
      if (s === "confirm") btn("tr.acct.btn", "macct-cf-", (b) => trAcctConfirm(b, a));
      btn("tr.unbind", "macct-ub-", (b) => trAcctUnbind(b, a));
      li.appendChild(acts);
    }
    const hw = trHlRow(r, a.id); if (hw) { const w = trEl("div", "macct-sub"), fr = trHlFeeRow(a.id); w.appendChild(hw); if (fr) w.appendChild(fr); li.appendChild(w); }
    const said = trAcctSay(TR, a.id), errTx = said ? trStopText(said, said.text, a) : "";
    if (errTx) { const er = trEl("p", "pf-note err macct-err", errTx); er.setAttribute("role", "alert"); li.appendChild(er); }
    ul.appendChild(li);
  });
  frag.appendChild(ul);
  const canAdd = trAcctCanAdd(r);
  if (!canAdd && local && TR_ACCT_API.ok === true && list.length >= TR_ACCT_MAX) frag.appendChild(trEl("p", "pfs-note macct-note", t("macct.rej.limit", { n: TR_ACCT_MAX })));   // 到上限要講(設計稽核 M13)
  else if (!canAdd && !local && trAcctCloudFull(r, TR.st && TR.st.cloud)) frag.appendChild(trEl("p", "pfs-note macct-note", t("macct.rej.limitC", { n: TR.st.cloud.multi_account.max || TR_ACCT_MAX })));   // 雲端到上限也講(設計稽核 r2 M13)
  // App 註(spec §3 偏離段;設計稽核 M12):手機 App 在 App 多帳戶 spec 上線前只看得到原本那個帳戶
  const lg = list.find((a) => a.id === legacy);
  if (lg) frag.appendChild(trEl("p", "pfs-note macct-note", t("macct.appNote", { legacy: lg.name }) + (LANG === "zh" ? "" : " ") + t("macct.appNote2")));
  return frag;
}
/* 拒收原句 → 句子(帳戶類的碼照 TR_ACCT_REFUSE_KEY;其他照一般失敗句)。other = 拒收點名的另一個帳戶,有名字就帶。
   kind "add" = 新增帳戶:主機沒有新的帳戶回報時任何帳戶指令都會收到 MULTI_ACCOUNT_UNAVAILABLE,不是新增就不講「不能新增帳戶」(= 網頁 pfAcctRefuse) */
function trAcctRefuseText(res, kind, acct) {
  const err = String((res && (res.refused || (res.detail && res.detail.refused) || res.error || (res.detail && (res.detail.error || res.detail.reason)))) || ""), rf = trAcctRefuse(err), r = trReport();
  if (!rf) return res && res.code === "INCOMPLETE_PAIR" ? t("macct.rej.pair") : res && res.code === "BAD_KEY_FORMAT" ? t("macct.rej.keyFormat") : trSendError(res, kind || "save", TR.env, acct);
  // 點名的帳戶只認清單裡真的有的 id(原句的 other 可能是普通英文字:SAME_ACCOUNT: this…,程式稽核 P3)
  const known = !!rf.other && trAcctList(r).some((a) => a.id === rf.other), name = known ? trAcctName(r, rf.other, (v) => trVenueLabel(v, true)) : null;
  if (rf.other && !known && ["capital", "president", "sinopac", "paper"].concat(Object.keys(CX_VENUES)).indexOf(trAcctVenue(rf.other)) < 0) rf.other = null;
  if (rf.code === "MULTI_ACCOUNT_UNAVAILABLE" && kind !== "add") return t("macct.changed");
  if (rf.code === "SAME_ACCOUNT" && !name) return t("macct.rej.sameNoName");
  if (rf.code === "UNBIND_BUSY" && !name) return t("macct.rej.unbindBusyAny");
  if ((rf.code === "ONE_PER_MACHINE" || rf.code === "OS_UNSUPPORTED") && !rf.other) return trSendError(res, kind || "save", TR.env);   // 沒點名哪一家:退回通用句,不印空的 {venue}(設計稽核 M10,同網頁)
  const key = TR.env === "cloud" && Object.prototype.hasOwnProperty.call(TR_ACCT_REFUSE_KEY_C, rf.code) ? TR_ACCT_REFUSE_KEY_C[rf.code] : TR_ACCT_REFUSE_KEY[rf.code];
  return trTidyZh(t(key, { name: name || "", n: TR_ACCT_MAX, venue: rf.other ? trPadLatin(trVenueLabel(trAcctVenue(rf.other), true)) : "", btn: t("tr.start") }));
}
/* 雲端視角講雲端主機(設計稽核 r2 N8 A 案:照網頁 workspace_acct_*,「這台主機」換「雲端主機」);句子裡沒有機器名的碼兩個視角共用。
   UPDATE_WORKSPACE 在雲端是主機的程式舊,出口是更新雲端主機,不是更新 Blave */
const TR_ACCT_REFUSE_KEY_C = { SINGLE_ONLY: "macct.rej.unavailableC", MULTI_ACCOUNT_UNAVAILABLE: "macct.rej.unavailableC", ACCOUNT_LIMIT: "macct.rej.limitC",
  NO_ACCOUNT: "macct.rej.goneC", NOT_MULTI_ACCOUNT: "macct.rej.notMultiC", MACHINE_HALTED: "macct.rej.haltedC", RESTART_STOPPED: "macct.rej.restartC",
  ONE_PER_MACHINE: "macct.rej.oneC", OS_UNSUPPORTED: "macct.rej.osC", UPDATE_WORKSPACE: "macct.rej.updateCloud" };
// 指令失敗的句子:帶帳戶的先認帳戶那組拒收碼,整台照一般那組。S 是送出的那一袋(跨 await 之後 TR 可能換邊)
function trErrText(S, acct, res, kind) { return acct ? trWith(S, () => trAcctRefuseText(res, kind, acct)) : trSendError(res, kind, S.env); }
// 新增被拒一律送 macct_refused(程式稽核 P2-3):帳戶類的碼照原句;主行程連接檢查的碼(金鑰被拒、讀不到淨值、權限)照碼歸類
const TR_ACCT_KEY_CODE = { REJECTED: "REJECTED", TRADING_DISABLED: "REJECTED", IP_OR_KEY: "REJECTED", BAD_SECRET: "REJECTED", MODE_UNVERIFIED: "REJECTED",
  INCOMPLETE_PAIR: "INCOMPLETE_PAIR", BAD_KEY_FORMAT: "INCOMPLETE_PAIR", LIB_BROKEN: "LIB_BROKEN", NO_CHECK: "UPDATE_APP" };
function trAcctRefuseCode(res) {
  const rf = trAcctRefuse(String((res && (res.refused || (res.detail && res.detail.refused) || res.error || (res.detail && (res.detail.error || res.detail.reason)))) || ""));
  return rf ? trMacctShort(rf.code) : res && Object.prototype.hasOwnProperty.call(TR_ACCT_KEY_CODE, res.code) ? TR_ACCT_KEY_CODE[res.code] : "UNKNOWN";
}
function trAcctRefuseTrack(res) { trackEvent("macct_refused", { code: trAcctRefuseCode(res) }); }
/* 新增／換金鑰框的失敗句:帳戶類拒收照 TR_ACCT_REFUSE_KEY;其他照單帳戶連接框那一套(cxChkText,同一組碼與字),不落「指令沒有送到」 */
function trAcctKeyFail(res, venue, add) {
  if (trAcctRefuse(String((res && (res.refused || (res.detail && res.detail.refused) || res.error || (res.detail && (res.detail.error || res.detail.reason)))) || ""))) return trAcctRefuseText(res, add ? "add" : "save");
  const was = { venue: CXF.venue, env: CXF.env }; CXF.venue = venue; CXF.env = "local";
  try { return cxChkText(res || { code: "SEND_FAILED", detail: {} }); } finally { CXF.venue = was.venue; CXF.env = was.env; }
}
/* 暫停、平倉另外佔這個帳戶的一格(trSlot):回條到了鈕照樣停用,等回報說它停了才放(同整台,Wei 09-22 選 B),不重送同一則 */
async function trAcctDo(a, cmd, args, after) {
  const S = TR, stop = !!a && (cmd === "halt" || cmd === "close_all"), old = stop ? trSlot(S, a.id) : null;
  if (old && old.want === "halted" && old.cmd === cmd) return null;
  const me = stop ? trAcctList(trReport()).find((x) => x.id === a.id) : null, mine = stop ? { want: "halted", cmd, acct: a.id, at: Date.now(), until: Date.now() + (S.env === "cloud" ? TR_CONFIRM_CLOUD_MS : TR_CONFIRM_MS), was: !me || !!me.derived || !!(me.halt && me.halt.halted), wasAll: trHaltSnap(S.st).was, over: trOver(old, S.pending) } : null;
  if (stop) { trSlotSet(S, a.id, mine); trWholeOff(S, a.id); S.ownPaused = null; } else S.acctBusy = a ? a.id : "add";
  trAcctSaySet(S, null, ""); if (a) trAcctSaySet(S, a.id, ""); S.sig.set = null; trPaintSet(); if (stop) trPaint();
  const ep = trOwnerEp(S), starts = trStartSeq(S, a && a.id);
  let res = null; try { res = await trSend(S, cmd, args); } catch (_) { res = null; }
  if (!stop) S.acctBusy = null;
  if (trNotOwner(res)) { if (stop && trSlot(S, a.id) === mine) trSlotSet(S, a.id, null); S.sig.set = null; if (TR === S) trPaint(); return res; }   // 沒送出,trSend 講過了
  if (stop && [mine, null].indexOf(trSlot(S, a.id) || null) >= 0 && trStartSeq(S, a.id) === starts) trOwnPausedMark(S, mine, ep, res, a.name);
  const err = (want) => trAcctSaySet(S, a ? a.id : null, trAcctRefuseText(res, stop ? "stop" : "save", a && a.id), want, want && mine);
  if (res && res.ok) {
    // 常駐程式沒在跑時的暫停只排進佇列(只信本機):沒有東西在交易,不必等
    if (stop) { mine.acked = true; mine.ackedAt = Date.now(); mine.result = res.result; const not = trCloseNot(mine) && trStartSeq(S, a.id) === starts; if (not) trCloseNotWait(mine); if (trCloseMissed(cmd, res) || not) trAcctSaySet(S, a.id, t("tr.ov.evCloseAllFailAny"), "halted", mine); if (S.env === "local" && res.result && res.result.queued && trSlot(S, a.id) === mine) trSlotSet(S, a.id, null); }
    if (after) after(res);
  } else if (!stop) err();
  else {
    const kept = trCloseSaid(trAcctSay(S, a.id), mine), unk = trKindOf(res) === "unknown"; if (unk) mine.maybe = true;
    if (trSlot(S, a.id) !== mine) { if (cmd === "close_all") err("halted"); }   // 被後來的暫停蓋掉:只有平倉沒成還要講(同 trRun)
    else { if (unk) mine.unknown = true; else trSlotSet(S, a.id, null); if (!kept) err("halted"); }
  }
  S.sig.set = null; if (TR === S) trPaint(); trPollSoon(800);
  return res;
}
// 就地改名(account_rename;名字照 api clean_name 清過才送,沒變不送)
function trAcctRename(a, inp) {
  const v = trAcctNameClean(inp.value), dup = t(TR.env === "cloud" ? "macct.dupNameC" : "macct.dupName");
  if (!v || v === a.name) { inp.value = a.name; if ((trAcctSay(TR, a.id) || {}).text === dup) trAcctSaySet(TR, a.id, ""); return; }   // 放棄改名:撞名那句收掉,下一輪重畫
  // 同名擋下(設計稽核 M11;同網頁,不分大小寫)
  if (trAcctList(trReport(), (x) => trVenueLabel(x, true)).some((x) => x.id !== a.id && x.name.toLowerCase() === v.toLowerCase())) { inp.value = a.name; trAcctSaySet(TR, a.id, dup); TR.sig.set = null; trPaintSet(); return; }
  inp.value = v; trAcctDo(a, "account_rename", { account: a.id, name: v });
}
// 暫停這個帳戶:沿用整機暫停框,帶帳戶範圍(設計稽核 M1)
function trAcctPause(opener, a) { trLensRun({ id: a.id, name: a.name }, () => trAskStop(opener, a), () => {}); }
/* 啟動這個帳戶:沿用整機啟動框,帶帳戶範圍(設計稽核 M2;canon confirm-modal › 多帳戶主機):計畫句、補齊單、按下時重算都只算這個帳戶(trAcctLens),
   可選等新訊號,送 resume／resume_wait {accounts:[id]}。被 hold、沒暫停也沒在跑的那支(M14)同一個框:機器只清暫停、踢一輪,
   它的對帳器沒在跑由 trSaveStart 補整機 restart_reconciler(只起沒在跑的),還是沒起來照部分成功那條寫頁首 */
function trAcctStart(opener, a) { trAskStart(opener, false, false, null, false, null, null, { id: a.id, name: a.name }); }
// 解除這個帳戶:沿用整機解除框,帶帳戶範圍(設計稽核 M3、程式稽核 P1-4)
function trAcctUnbind(opener, a) { trUnbind(opener, a.id); }
// 確認帳本帳戶(加開帳戶的 book_hold;程式稽核 P2-5):送 book_account_confirm {account, same}
function trAcctConfirm(opener, a) {
  const v = trVenueLabel(a.venue, true);
  const own = (o) => (TR.env === "cloud" ? trOwned(o) : o);
  confirmBox(own({ title: t("macct.namedTitle", { title: t("tr.acct.title", { v }), name: a.name }), lines: [t("tr.acct.body"), t("tr.acct.ifSame", { v }), t("tr.acct.ifDiff")], ok: t("tr.acct.same"), opener,
    alt: { label: t("tr.acct.diff"), onOk: () => trAcctDo(a, "book_account_confirm", { account: a.id, same: false }) },
    onOk: () => trAcctDo(a, "book_account_confirm", { account: a.id, same: true }) }));
}
// 這台電腦的下單程式找不到這個帳戶的私鑰(主行程 hyperliquid_local keyLost;雲端主機沒有這件事)
function trHlLost() { const l = TR.env === "local" && TR_BAGS.local.st && TR_BAGS.local.st.hlLost; return Array.isArray(l) ? l : []; }
// 這一頁(單帳戶,或選了的那個帳戶)的 → 帳戶 id;多帳戶沒選時頁首照常講其他帳戶
function trHlLostHere(r) { const id = r.__acct || (trMulti(r) ? null : "hyperliquid"); return id && trHlLost().indexOf(id) >= 0 ? id : null; }
function trHlLostTitle(r, id) { return trMulti(r) || r.__acct ? t("tr.hl.lostTitleN", { name: trAcctName(r, id, (v) => trVenueLabel(v, true)) }) : t("tr.hl.lostTitle"); }
/* 錢包列的狀態:錢包本身壞了先講(續期或重新連接救得回來的那一種),再講這台電腦找不到私鑰 */
function trHlRowState(r, id) { const w = trHlWallet(r, id, Date.now()); return trHlLost().indexOf(id) >= 0 && !(w && ["gone", "main_key", "foreign", "plain"].indexOf(w.kind) >= 0) ? { kind: "lost" } : w; }
/* API 錢包列(兩個視角,同網頁):一行狀態、不放鈕。還沒讀過就不出;沒查到結果、停單標記是主錢包私鑰照標記講(同帳戶表與那顆鈕),另外三種標記不看 */
function trHlRow(r, id) {
  const w = trHlKind(r, id, trHlHalt(r, id)) === "main_key" ? { kind: "main_key" } : trAcctVenue(id) === "hyperliquid" ? trHlRowState(r, id) : null; if (!w) return null;
  const p = trEl("p", "pf-note hl-wallet"), date = w.until ? p3Ymd(w.until) : "", bad = ["gone", "main_key", "foreign", "plain", "lost"].indexOf(w.kind) >= 0;
  const v = trEl("span", "v" + (bad ? " bad" : w.kind === "soon" ? " soon" : ""), t({ ok: "tr.hl.until", soon: "tr.hl.left", unknown: "tr.hl.untilUnknown", gone: "tr.hl.gone", main_key: "tr.hl.mainKey", foreign: "tr.hl.foreign", plain: "tr.hl.plain", lost: "tr.hl.lost" }[w.kind], { date, n: w.days }));
  if (w.kind === "gone") { v.title = t("tr.hl.goneTip"); v.tabIndex = 0; v.classList.add("has-tip"); }
  p.append(trEl("span", "", t("tr.hl.wallet")), v);
  return p;
}
const trHlSig = (r) => trVenueIds(r).concat(trAcctList(r).map((a) => a.id)).filter((id) => trAcctVenue(id) === "hyperliquid").map((id) => [trHlRowState(r, id), trHlBtnKey(r, id, Date.now()), trHlFeeOn()]);
/* ── Hyperliquid 的 Blave 費(設計 hl-fee-consent §3、§3.1;spec §6.3b)──
   on = api 給了收費地址與費率;rows = 剛讀到的帳戶(ask = 要請他同意;g 相同 = 同一個主錢包)。讀不到、舊 api:rows 空的,什麼都不出。
   shut = 這次開 app 按過 ✕ 的帳戶。沒綁 Hyperliquid、連接框也沒選它的人不會打這支 */
const TR_HL_FEE = {}, TR_HL_FEE_EVERY = 600000, TR_HL_FEE_SOON = 60000, TR_HL_FEE_BACK = 15000, TR_HL_FEE_X = 300;
let trHlFeeGen = 0, trHlFeeHooked = false;
function trHlFeeReset() { trHlFeeGen++; Object.keys(TR_HL_FEE).forEach((k) => delete TR_HL_FEE[k]); }   // 換人、登出(team.js teamReset)
function trHlFeeOf(env) {
  const own = trOwnerEp(TR_BAGS[env]); let e = TR_HL_FEE[env];
  if (!e || e.own !== own) e = TR_HL_FEE[env] = { own, at: 0, ok: false, on: false, rows: [], busy: false, again: false, page: 0, shut: {}, shutAt: 0, shown: false };
  return e;
}
// 開過授權頁的十分鐘內:回到這裡就重讀(fresh = 請 api 重問 Hyperliquid,不用它記著的答案)
const trHlFeeWaits = (e) => e.page > 0 && Date.now() - e.page < TR_HL_FEE_EVERY;
function trHlFeeLoad(env, e) {
  if (e.busy || !HL_ON || typeof window.blave.hlFee !== "function") return;
  const gen = trHlFeeGen; e.busy = true;
  Promise.resolve().then(() => window.blave.hlFee(env, trHlFeeWaits(e))).catch(() => null).then((b) => {
    e.busy = false; e.at = e.again ? 0 : Date.now(); e.again = false; if (gen !== trHlFeeGen || TR_HL_FEE[env] !== e) return;
    e.ok = !!b && typeof b === "object" && Array.isArray(b.accounts);
    if (e.ok) e.on = b.on === true;   // 這次沒讀到:連結照上一次的,邀請收起來
    e.rows = e.ok && e.on ? b.accounts : [];
    if (!e.rows.some((x) => x.ask)) e.page = 0;
    if (TR.open && TR.view === "tr") trPaint();
    if (!$("cx-scrim").hidden) cxModalPaint();
  });
}
function trHlFee(env) {
  const e = trHlFeeOf(env);
  if (!trHlFeeHooked) { trHlFeeHooked = true; window.addEventListener("focus", () => { const x = TR_HL_FEE[ENV.cur]; if (x && trHlFeeWaits(x) && Date.now() - x.at > TR_HL_FEE_BACK) trHlFeeLoad(ENV.cur, x); }); }
  if (Date.now() - e.at > (e.ok && !trHlFeeWaits(e) ? TR_HL_FEE_EVERY : TR_HL_FEE_SOON)) trHlFeeLoad(env, e);
  return e;
}
const trHlFeeMember = () => TR.env === "cloud" && typeof teamCloudMember === "function" && teamCloudMember(TR.st);   // 團隊主機:只有建立者看得到
function trHlFeeOn() { return !trHlFeeMember() && trHlFee(TR.env).on; }
// 有兩個以上的 Hyperliquid 帳戶:讀屏要分得出是哪一個,鈕名後面接帳戶名;只有一個就照鈕名
function trHlFeeAria(btn, id) {
  const hl = trAcctList(trReport() || {}, (v) => trVenueLabel(v, true)).filter((a) => a.venue === HYPERLIQUID), a = hl.length > 1 ? hl.find((x) => x.id === id) : null;
  return a ? t("macct.rowAria", { btn, name: a.name }) : btn;
}
function trHlFeeLink(id, ask) {
  const tx = t("tr.hl.feeLink"), b = trEl("button", "btn-quiet ph-web hl-fee-ln", tx), say = trHlFeeAria(tx, id); b.type = "button"; b.append(libExtIcon());
  if (say !== tx) b.setAttribute("aria-label", say);
  if (ask) b.dataset.fk = "hlfee-go:" + id;   // 總覽重畫後找回同一顆
  b.addEventListener("click", () => {
    const env = TR.env; trHlFeeOf(env).page = Date.now();
    // false = 連按的那一下,沒有多開一頁
    Promise.resolve(window.blave.hlFeeOpen(env, id, ask)).then((ok) => { if (ok) trackFeature(ask ? "hl_fee_open" : "hl_fee_set"); }).catch(() => {});
  });
  return b;
}
/* 關掉一條之後,另一個視角記著的答案也舊了(同一個主錢包兩邊都會有):邀請先收起來,api 記好後下一次畫到就重讀 */
function trHlFeeOther(env, done) {
  const o = TR_HL_FEE[env === "cloud" ? "local" : "cloud"]; if (!o) return;
  o.rows = []; if (done) { o.at = 0; o.again = o.busy; }
}
// 設定 › 帳戶「API 錢包 … 到期」底下那一行;api 沒給收費地址與費率就沒有
function trHlFeeRow(id) { if (!trHlFeeOn()) return null; const p = trEl("p", "pf-note hl-fee-row"); p.appendChild(trHlFeeLink(id, false)); return p; }
/* 頁首有沒有事(紅字、原因句、要更新、整台讀不到、回報停了、正在啟停)。多帳戶看著全部時頁首只寫整台的;
   切換器旁那顆紅點不能看:任何一個帳戶壞了都會亮 */
function trHlFeeHeadOk(r) {
  const st = TR.st || {}, now = Date.now(), h = r.halt || {}, cloud = TR.env === "cloud", c = (cloud && st.cloud) || {};
  if (!st.alive || trHostDown(st, now) || (cloud && (envCloudKind(st) !== "running" || c.transient || c.stale || trOwnPausedText(TR)))) return false;
  if ((TR.alertText && TR.alertSrc !== "cmd") || trHeadAlert(TR) || trSlot(TR, null)) return false;
  if (h.halted && !trHaltByUser(h)) return false;
  if (trMulti(r)) return true;   // 帳戶自己的在 trHlFeeAcctOk
  const state = envHeadState(st, now), p = trHeadParts(state, trZNow(state));
  if (p.fail || p.bad || p.read) return false;
  if (p.top === t("tr.s.on") || p.top === t("tr.s.off")) return true;
  return state === "halted" && p.top === t("tr.halted") && !!trHeadSimple(r, TR.acctDone, null) && !trAcctAsk(r) && !trCloseLeft(r);
}
// 這個 Hyperliquid 帳戶自己有沒有事。row = 帳戶表那一列(單帳戶沒有)
function trHlFeeAcctOk(r, id, row) {
  const w = trHlRowState(r, id);
  if (!w || w.kind !== "ok" || (TR.ub && (!trMulti(r) || TR.ub.id === id))) return false;
  if (!trMulti(r)) return true;
  const a = (r.trade_accounts || []).find((x) => x && x.id === id), lens = trAcctLens(r, id);
  return !!row && !!a && !!lens && ["run", "hollow", "grey"].indexOf(row.dot) >= 0 && !row.err && !row.why && row.act !== "confirm" && !trHaltUnexplained(a.halt).length && !trCloseLeft(lens);
}
// 要出哪幾條:[{ id, name }]。一個主錢包一條;它底下任何一個帳戶有事就收;看著一個帳戶時只出那個帳戶的
function trHlFeeAsks(r) {
  const multi = trMulti(r), list = multi ? trAcctList(r, (v) => trVenueLabel(v, true)) : trVenueIds(r).map((id) => ({ id, venue: id, name: trVenueLabel(id, true) }));
  const hl = list.filter((a) => a.venue === HYPERLIQUID); if (!hl.length || trHlFeeMember()) return [];
  const e = trHlFee(TR.env), sc = multi ? trScopeAcct(r) : null; if (!e.rows.some((x) => x.ask) || !trHlFeeHeadOk(r)) return [];
  const rows = multi ? trAcctTblRows(r) : [], g = (id) => (e.rows.find((x) => x.account === id) || {}).g, done = {}, out = [];
  hl.forEach((a) => {
    const k = g(a.id); if (k === undefined || done[k] || (sc && sc.id !== a.id)) return;
    done[k] = true;
    const same = hl.filter((x) => g(x.id) === k), ids = same.map((x) => x.id);
    if (!e.rows.some((x) => x.g === k && x.ask) || e.rows.some((x) => x.g === k && e.shut[x.account]) || !ids.every((id) => trHlFeeAcctOk(r, id, rows.find((x) => x.id === id)))) return;
    out.push({ id: a.id, name: a.name });
  });
  return out;
}
function trHlFeeBox(asks) {
  const box = trEl("div", "hl-fee-asks"), env = TR.env, e = trHlFeeOf(env);
  asks.forEach((a) => {
    const row = trEl("div", "hl-fee-ask"), nm = trEl("span", "nm", a.name), x = trEl("button", "ph-notice-x"), NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    nm.title = a.name; svg.setAttribute("class", "ic"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); p.setAttribute("d", "M18 6 6 18M6 6l12 12"); svg.appendChild(p);
    x.type = "button"; x.title = t("tr.hl.feeAskX"); x.setAttribute("aria-label", trHlFeeAria(t("tr.hl.feeAskX"), a.id)); x.dataset.fk = "hlfee-x:" + a.id; x.appendChild(svg);
    x.addEventListener("click", () => {
      if (Math.abs(Date.now() - e.shutAt) < TR_HL_FEE_X) return;   // 剛關掉一條,下一條補到同一個位置:連點的第二下不算
      const at = [...$("tr-over").querySelectorAll(".hl-fee-ask")].indexOf(row);
      trackFeature("hl_fee_close"); e.shut[a.id] = true; e.shutAt = Date.now(); trHlFeeOther(env, false);   // 沒存到也先收:下次開 app 再出,不跳錯誤
      Promise.resolve(window.blave.hlFeeDismiss(env, a.id)).catch(() => {}).then(() => trHlFeeOther(env, true));
      trPaint();
      const next = [...$("tr-over").querySelectorAll(".hl-fee-ask")][at]; (next ? next.querySelector(".ph-notice-x") : $("tr-h")).focus();
    });
    row.append(nm, trEl("span", "tx", t("tr.hl.feeAsk")), trHlFeeLink(a.id, true), x); box.appendChild(row);
  });
  if (!e.shown) { e.shown = true; trackFeature("hl_fee_shown"); }
  return box;
}
/* 自動暫停講了 API 錢包的原因,或這台電腦找不到私鑰(那時不會暫停,狀態句另講):頁首主鈕左邊接同一顆〔續期〕／〔重新連接〕／〔換錢包〕(位置同〔重新登入〕;換好錢包、還沒按〔啟動下單〕就不出)。選了帳戶看那個帳戶的暫停,沒選看整機的 */
function trPaintHlBtn(state) {
  const r = trReport() || {}, sc = trScopeHeadAcct(), id = sc ? sc.id : trHlHaltId(r.halt && r.halt.reason) || trHlLostHere(r), bad = trHlLost().indexOf(id) >= 0, a = trAcctList(r, (v) => trVenueLabel(v, true)).find((x) => x.id === id) || null;
  const on = HL_ON && !!state && !!id && trHlDead(r, { id }) && (bad || (!!trHlHalt(r, id) && (state === "halted" || !!sc))) && !TR.pending && !(sc && a && trAcctActNow(a, true) === "rekey") && !(TR.env === "cloud" && cxCloudBehind(HYPERLIQUID)) && (TR.env !== "cloud" || envCloudKind(TR.st) === "running");
  // 主鈕自己就是〔續期〕那一顆時(讀不到帳)不放第二顆
  let b = $("tr-hl-go");
  if (!on) { if (b) { if (document.activeElement === b) $("tr-h").focus(); b.remove(); } return; }
  if (!b) { b = trEl("button", "btn-out", ""); b.type = "button"; b.id = "tr-hl-go"; b.addEventListener("click", () => cxHlOpen(b, b._acct)); $("tr-act").insertBefore(b, $("tr-go")); }
  b._acct = trMulti(r) ? a : null; b.textContent = t(trHlBtnKey(r, id, Date.now()));
}
/* 新增帳戶(a = null)或換這個帳戶的金鑰:開連接框的帳戶模式(設計稽核 M8;cxModalOpen 的 acct)——新增是交易所磚＋名稱欄,換金鑰停在那一家。
   送出在 cxConnectAcct(本機 acctAdd)／cxConnectCloud(雲端帶 account),成功接 cxAcctDone */
function trAcctKeyOpen(opener, a) {
  cxModalOpen(opener, a ? a.venue : undefined, undefined, a ? { kind: "rekey", a } : { kind: "add" });
}
function trPaintSet() {
  const box = $("tr-set"), r = trReport(), id = trVenueId(), ro = TR.env === "cloud";
  // 統一下單程式剛起來那幾秒:上一輪的舊失敗當「還沒讀過」畫(圓環 + 串接中…),同標題下那一行不講失敗
  // 群益、永豐同理(trCaplBooting／trSpBooting):重開後 worker 還沒寫出新快照
  const e = id && !(!ro && id === "president" && trPresBooting(r, Date.now())) && !(!ro && id === CAPITAL && trCaplBooting(r, Date.now())) && !(!ro && trSpBooting(r, id, Date.now())) && trVenueWait(r, id) !== "connecting" ? trLiveEntry(r, id) : null, wk = id ? trVenueWait(r, id) : null;
  const bn = !ro && id === BINANCE ? CXF.bn : null;   // Binance 金鑰重查的結果(主行程 binance_link 的 state;只有這台電腦)
  // 雲端:按過重新測試 / 解除之後,那一列灰字「已送出,等回報」直到報告跟上(帳戶讀取時間比送出新 / 這一家消失)
  const pend = ro && TR.cxPend ? TR.cxPend : null;
  // 登入停了而頁首已有〔重新登入〕:這一列不再放鈕、不再講一次,狀態詞寫「登入已停止」(設計稽核 v045 M5)
  const headRelogin = (!ro && id === "president" && trPresLoginHeld(r, "president") && trPresHeldRun(envHeadState(TR.st, Date.now()), r))
    || (id === "sinopac" && (typeof trSpHeldRun === "function" && trSpHeldRun(envHeadState(TR.st, Date.now()), r)));
  // 等開盤(統一時段外、永豐休市):灰記號＋「等開盤」,下一行講幾點自動連上——頁首正在講同一句(執行中)就不重複;登入逾時等下一次 = 「重試登入中」
  const waitLine = e ? trWaitLine(r, id) : null, waitSay = waitLine && trStateParts(envHeadState(TR.st, Date.now())).tail.indexOf(waitLine) < 0 ? waitLine : null;
  // 永豐(spec §1.3、§6.1):開通中 = 實心點＋「開通中」＋〔繼續〕;登入停了 = 紅記號＋「登入已停止」、下一行講原因;重試中 = 灰記號＋「重試登入中」、沒有鈕
  const spW = (typeof trSpWip === "function" && trSpWip(r, id)), spLogin = !spW && (typeof trSpLoginHeld === "function" && trSpLoginHeld(r, id)), spRetry = !spW && !spLogin && ((typeof trSpRetryAt === "function" ? trSpRetryAt(r, id) : null) !== null || wk === "retry" || wk === "wait");
  if (!trShould("set", box, [trHlSig(r), headRelogin, wk, waitSay, spW, spLogin, spRetry, id, TR.unbinding, TR.ub && TR.ub.state, TR.ub && TR.ub.box, ro, TR.cx.retest, TR.cx.err, e && [e.ok, e.error], bn && [bn.verdict, bn.last && [bn.last.code, bn.last.detail]], pend && pend.what, ro && trCapWip(r, id), trExecStored(r), trExecTw(r, id), TR.exec, !!TR.sending.execution, trAcctRowsSig(r), !ro && id === "president" && [presWip(r), trPresStopped(r, id), trPresLoginStopped(r, id), trPresLoginHeld(r, id)], !ro && id === CAPITAL && [trCapWip(r, id), trCaplStopped(r, id)]])) return;
  const hadFocus = box.contains(document.activeElement) ? document.activeElement.id : null;
  box.textContent = "";
  // 版面同網頁 .pfs(上限 640):帳戶一張卡、下單方式一張卡
  const wrap = trEl("div", "pfs"), g1 = trEl("div", "pfs-grp"), g2 = trEl("div", "pfs-grp"), card = trEl("div", "pfs-card");
  wrap.appendChild(g1); g2.appendChild(card); wrap.appendChild(g2); box.appendChild(wrap); g1.appendChild(trAcctHead(r));
  // 單帳戶 = 只有一列的清單:圖、交易所名、連線狀態、右邊的動作(模擬以外都是真錢,不另掛「真錢」)
  const row = trEl("li", "cx-row macct-row"); row.dataset.acct = id || ""; row.appendChild(trAcctLogo(id));
  const nm = trEl("span", "n", trVenueLabel(id, true)); nm.title = nm.textContent; row.appendChild(nm);
  // 三態:讀得到帳戶 = 綠點;讀過而失敗 = 紅記號;還沒讀過(剛綁上那幾秒)= 圓環 + 「串接中…」(.cx-wait 那組,spec-desktop-006 §1.3 D)
  // 群益在雲端開通中(spec w-row-pending):讀帳失敗是預期的,不畫紅;靜態實心點 +「開通中」+「繼續」回到清單
  // 統一在這台電腦開通中(d-row-pending)同一個長相:讀帳失敗是預期的(worker 還沒寫第一份快照)
  const presW = !ro && id === "president" && presWip(r);
  // 開通過又停掉的(稽核 integ-0118 B-1):畫紅記號「串接失敗」,但「繼續」照給——「確認登入」只在開通框裡
  // 登入停了也算:worker 還在讀、只有 STOP 檔(下單自己的登入失敗)時,這一列同樣要給〔重新登入〕(稽核 v045 closeout2 B3)
  const presIn = presW || (!ro && (trPresStopped(r, id) || trPresLoginHeld(r, id)));
  // 登入停了(不是開通中):出口跟頁首同一顆〔重新登入〕,重新測試救不回登入、不畫(設計複查 v045 S1／S2)
  const presLogin = !ro && !presW && trPresLoginHeld(r, id);
  // 群益本機入口受 CAPL_LOCAL_ON 管:關掉的版本遇到留下的綁定不給「繼續」(框裡的步驟不在),只留解除綁定
  const caplW = !ro && id === CAPITAL && trCapWip(r, id), caplStop = !ro && trCaplStopped(r, id) && CAPL_LOCAL_ON;
  const capWip = (ro && trCapWip(r, id)) || presW || caplW || spW, hlLost = trHlLost().indexOf(id) >= 0;   // 找不到私鑰:重新測試救不回來,出口是〔續期〕
  const failed = !capWip && !spRetry && ((!!e && !e.ok && !trPosPending(e)) || !!(bn && bn.verdict) || presLogin || spLogin || hlLost), st = trEl("span", "cn-st macct-st" + (capWip ? " cx-wait" : spRetry ? " is-calm" : failed ? "" : e ? " on" : " cx-wait"));
  if (capWip) st.appendChild(trEl("span", "cap-dot"));
  else if (spRetry) { const m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); st.appendChild(m); }
  else if (trEqOk(e) && !failed) st.appendChild(trEl("i", "dot"));
  else if (failed) { const m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); st.appendChild(m); }
  else { const sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); st.appendChild(sp); }
  st.appendChild(trEl("span", "", capWip ? t("cap.pending") : presLogin ? t("tr.s.presStopped") : spLogin ? t("sp.st.stopped") : spRetry ? t(wk === "wait" ? "tr.wait.st" : "sp.st.retry") : failed ? t("cx.failShort") : e ? t("cx.connected") : t("cx.connecting")));
  const meta = trEl("span", "macct-meta"); meta.appendChild(trEl("span", "macct-ven")); meta.appendChild(st); row.appendChild(meta);
  const acts = trEl("span", "pf-acts macct-acts");
  if ((capWip && !presW && !spW && (ro || CAPL_LOCAL_ON)) || caplStop) { const go = trEl("button", "pf-act", t("cap.continue")); go.type = "button"; go.id = "cap-continue"; go.addEventListener("click", () => cxModalOpen(go, CAPITAL)); acts.appendChild(go); }
  // 統一:「繼續」回到清單當下那一步(開通中、或開通過又停掉 → 那一類登入失敗的列與「確認登入」);登入停了叫〔重新登入〕
  if ((spW || spLogin) && !headRelogin) { const go = trEl("button", "pf-act", t(spLogin ? "sp.relogin" : "cap.continue")); go.type = "button"; go.id = "sp-continue"; go.addEventListener("click", () => cxModalOpen(go, "sinopac")); acts.appendChild(go); }
  if (presIn && !headRelogin) { const go = trEl("button", "pf-act", t(presLogin ? "tr.presRelogin" : "cap.continue")); go.type = "button"; go.id = "pres-continue"; go.addEventListener("click", () => cxModalOpen(go, "president")); acts.appendChild(go); }
  // 兩個視角都按得動(S5):雲端的重新測試 / 解除走雲端指令,吃當下那一袋。
  // 「重新測試」在讀帳失敗 / 金鑰重查出事(紅記號 + 串接失敗)時畫,Binance 重查的灰記號(沒設白名單、現貨 / 合約沒開)也畫——
  // 它是 24 小時自動重查之前唯一能叫 binanceRecheck 的入口(Wei 0.0.6)。乾淨的已連接與串接中都沒有東西要重試;鈕消失時焦點由最後一行交給設定分頁
  const bnD = (bn && bn.last && bn.last.ok && bn.last.detail) || {};
  const bnNote = !!(bn && bn.last && bn.last.ok) && (bn.last.code === "NO_IP_RESTRICT" || bnD.futures === false || bnD.spot === false);
  if ((failed || bnNote) && !presLogin && !spLogin && !hlLost) {
    const rt = trEl("button", "pf-act", TR.cx.retest ? t("cx.retesting") : t("cx.retest")); rt.type = "button"; rt.id = "cx-retest";
    rt.disabled = TR.cx.retest || !id; rt.addEventListener("click", cxRetest);
    acts.appendChild(rt);
  }
  // 平倉後解除進行中:進度只看這顆鈕(spec §3)。用 aria-disabled 不用 disabled:關掉 ④ 時焦點要回得來(設計稽核 M6)
  const unbindingClose = !!(TR.ub && TR.ub.state === "run");
  /* 永豐、這台電腦、已連接或串接中才有〔換金鑰〕,開框直接到表單(sinopac.js spRekeyOpen)。開通中、登入停了、重試登入中各有自己的出口;
     串接失敗的出口是〔重新測試〕(多半是下單程式沒跟上,不是金鑰),三顆鈕在 288 寬也會撐出橫捲(設計稽核 11-24 必修 1)。
     雲端不出:主機那一端每次都要整組重填(spFix 在雲端不只清金鑰) */
  if (id === "sinopac" && SINOPAC_LOCAL_ON && !ro && !spW && !spLogin && !spRetry && !failed && !headRelogin && typeof spRekeyOpen === "function") {
    const k = trEl("button", "pf-act", t("cx.changeKey")); k.type = "button"; k.id = "sp-rekey";
    k.disabled = !!TR.unbinding || unbindingClose; k.addEventListener("click", () => spRekeyOpen(k));
    acts.appendChild(k);
  }
  // Hyperliquid(兩個視角):單帳戶的〔續期〕,同一條連接流程、帶原本那個帳戶
  if (id === "hyperliquid" && HL_ON && !trMulti(r)) {
    const k = trEl("button", "pf-act", t(trHlBtnKey(r, id, Date.now()))); k.type = "button"; k.id = "hl-renew";
    k.disabled = !!TR.unbinding || unbindingClose; k.addEventListener("click", () => cxHlOpen(k, null));
    acts.appendChild(k);
  }
  const ub = trEl("button", "pf-act", unbindingClose ? t("tr.ub.runningBtn") : TR.unbinding ? t("tr.unbinding") : t("tr.unbind")); ub.type = "button"; ub.id = "tr-unbind";
  ub.disabled = !!TR.unbinding || !id || !trEnvNames(id).length;
  if (unbindingClose) ub.setAttribute("aria-disabled", "true");
  ub.addEventListener("click", () => { if (ub.getAttribute("aria-disabled") !== "true") trUnbind(ub); });
  acts.appendChild(ub); row.appendChild(acts);
  const listed = trSetList(r), own = trEl("div", "macct-sub");
  if (!listed) { const ul = trEl("ul", "pfs-card macct-list"); ul.setAttribute("aria-label", t("macct.listLabel")); row.appendChild(own); ul.appendChild(row); g1.appendChild(ul); }
  else { const accts = trAcctRows(r); if (accts) g1.appendChild(accts); }
  const addErr = trAcctAddErr(); if (addErr) g1.appendChild(addErr);
  /* 列下的位置(.macct-sub):原因句(Binance 重查的紅／灰句與 IP 晶片、讀帳失敗)掛在那個帳戶的列下(設計稽核 §3 搬遷表);
     平倉沒有完成那一行掛在解除的那個帳戶列下(canon unbind-positions)。多帳戶的列不在(清單還沒帶到)就接在卡片後面 */
  const rowSub = (acct) => { if (!listed) return own; const li = acct ? [...box.querySelectorAll(".macct-row")].find((x) => x.dataset.acct === acct) : null; if (!li) return g1; let w = li.querySelector(".macct-sub"); if (!w) { w = trEl("div", "macct-sub"); li.appendChild(w); } return w; };
  const sub = rowSub(id);
  // 失敗原因放在這一列下面(紅記號 + 次要字),不佔用標題區那個唯一的紅字槽
  const errLine = (text) => { const p = trEl("p", "plan-err"), m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); p.append(m, trEl("span", "", text)); return p; };
  if (bn && bn.verdict) {   // 重查出事(spec §5.4):講哪一種+下一步;IP 換了就把新 IP 連同複製鈕給他
    // 照 reason 講;同一個 reason 底下再照出事那一次的代號講對的原因(存著的金鑰壞了 ≠ 被 Binance 拒絕;合約被關 ≠ 交易權限全關)
    const v = bn.verdict, code = v.code || (bn.last && bn.last.code);
    const text = v.reason === "IP_CHANGED" ? t("cx.re.ipChanged")
      : v.reason === "TRADING_LOST" ? t("cx.re.tradingOff")
      : code === "BAD_SECRET" || code === "BAD_KEY_FORMAT" ? t("cx.re.badKey") : t("cx.re.rejected");
    sub.appendChild(errLine(text));
    if (v.reason === "IP_CHANGED" && v.ip) { const w = trEl("div", "cx-re-ip"); w.appendChild(cxIpChip(v.ip)); sub.appendChild(w); }   // IP 放句子下面(句子不再夾 {ip}):拿不到 IP 就只有句子
  } else if (bn && bn.last && bn.last.ok) {   // 連得上:沒設白名單、現貨或合約其中一個沒開,如實講(灰記號,不是錯)
    const calm = (text) => { const p = errLine(text); p.classList.add("is-calm"); sub.appendChild(p); }, d = bn.last.detail || {};
    if (bn.last.code === "NO_IP_RESTRICT") calm(t("cx.chk.noWhitelist"));
    if (d.futures === false) calm(t("cx.note.noFutures")); else if (d.spot === false) calm(t("cx.note.noSpot"));
  }
  // 統一登入失敗停掉:出口是〔重新登入〕→ 開通框的「確認登入」,講這個就好,讀帳原文(worker error 的轉述)不出
  if (presLogin) { if (!headRelogin) sub.appendChild(errLine(t("cx.presStopped"))); }
  else if (spLogin) sub.appendChild(errLine(spReasonText(r)));   // 原因句同 §4 那一類(不帶券商原文)
  // 重試中不重講原因:頁首那句已帶下一次重試的時間
  else if (spRetry) { if (waitSay) sub.appendChild(trEl("p", "pf-note", waitSay)); }
  else if (e && !e.ok && !capWip && !trPosPending(e)) {
    const ae = trAcctErr(e.error);
    // 帳戶模式擋下(Bitget 統一帳戶還沒開放;OKX 不支援合約):讀帳戶就會擋,講怎麼改,不出原文
    if (trErrToken(ae.msg) === "bitget_uta_unsupported") sub.appendChild(errLine(t("cx.err.bitgetUtaBound")));
    else if (trErrToken(ae.msg) === "bitget_copy_trading_key") sub.appendChild(errLine(t("cx.err.bitgetCopyKeyBound")));
    else if (trHlTag(ae.msg)) sub.appendChild(errLine(t(TR_HL_HALT[trHlTag(ae.msg)])));
    else if (trErrToken(ae.msg) === "okx_account_mode") sub.appendChild(errLine(t("cx.err.okxMode")));
    // 永豐:原文是 lib 的工程英文(快照過舊、get_equity 這類),換成白話一句
    else if (id === "sinopac") sub.appendChild(errLine(t(spAcctErrKey(ae.msg, ro))));
    // 停掉的(status failed)重開不會起來,出口是這一列的〔繼續〕
    else if ((id === "president" || id === CAPITAL) && TR_TW_DOWN_RE.test(ae.msg)) sub.appendChild(errLine(t(ro ? "tr.acct.twDownCloud" : caplStop || trPresStopped(r, id) ? "tr.acct.twStopped" : "tr.acct.twDown", { name: trVenueLabel(id, true) })));
    // 列上已有「串接失敗」記號與交易所名:這一行只留原因,有階段代碼才帶括號(設計稽核 desktop-10-08 #5)
    else sub.appendChild(errLine(ae.stage === "—" ? ae.msg.slice(0, 200) : t("cx.fail", { stage: ae.stage, msg: ae.msg.slice(0, 200) })));
  }
  if (TR.cx.err) sub.appendChild(errLine(TR.cx.err));
  if (!listed) { const hw = trHlRow(r, id); if (hw) { sub.appendChild(hw); const fr = trHlFeeRow(id); if (fr) sub.appendChild(fr); } }   // 多帳戶在 trAcctRows 掛
  if (pend) (listed ? g1 : sub).appendChild(trEl("p", listed ? "pfs-note" : "pf-note", t("tr.cloud.pendRow")));   // 送出的不一定是原本那個帳戶:多帳戶掛卡片下
  // 關掉框之後才停住:頁面要講,不然鈕從「平倉中…」變回〔解除綁定〕像什麼都沒發生(設計稽核 S3;web 同一句、同一個位置)
  if (!TR.unbinding && TR.ub && TR.ub.state === "fail") {
    const ubAcct = listed ? TR.ub.id : null;   // 清單版型:框是帳戶範圍開的(trAcctUnbind),重開也帶同一個帳戶
    const p = trEl("p", "pf-note ub-held"), a = trEl("button", "btn-quiet hit44sq", t("tr.ub.failTitleN")); a.type = "button"; a.id = "tr-ub-held";
    a.addEventListener("click", () => trUnbind(a, ubAcct || undefined)); p.appendChild(a); rowSub(ubAcct).appendChild(p);
  }
  trExecSection(card, r, id);
  const back = hadFocus && $(hadFocus); if (back && !back.disabled) back.focus({ preventScroll: true }); else if (hadFocus) $("tr-tab-set").focus({ preventScroll: true });
}
/* ── 設定 › 下單方式:整個組合一種(0.1.26;機器端 runtime/exec_style.py)───────────────
   對帳器把每個標的各策略的部位加總後只下一筆,所以下單方式是組合層級的一個設定,不分策略。
   選單三項:市價 / TWAP / 限價追價。TWAP 多一格時長(整數分鐘 1–1440 = runtime _exec_spec_strict 的範圍;範圍外不送、講一行),
   片數由機器依金額與交易所最小單量算,不是設定。追價沒有參數(機器端 45 秒追不到轉市價)。
   自訂(custom)只能跟 agent 說:是現值時列成選項,改選別的 = 放棄自訂。
   改了立即送(同網頁),送出帶兩份:execution_default(runtime 1.1.127 起)+ 展開到每支成員的舊 map(更舊的 runtime 只認它)。
   現值讀報告的 execution_effective(runtime 依同一條遷移規則算好的);沒有這欄 = 舊 runtime,讀 config.execution_default。
   台灣期貨券商(統一、群益、永豐)的下單程式不經這一層、只下市價單:選單停用、固定顯示市價,下面一行講為什麼。 */
const TR_TWAP_DEFAULT_MIN = 15;   // = 網頁 TWAP_MINS 唯一的固定選項
function trExecKey(spec) {
  if (!spec || typeof spec !== "object") return "market";
  if (spec.type === "twap") { const n = Math.round(Number(spec.duration_min)); return Number.isFinite(n) && n >= 1 ? "twap:" + Math.min(n, 1440) : "market"; }
  if (spec.type === "chase") return "chase";
  if (spec.type === "custom" && typeof spec.module === "string" && /^[a-z0-9_]{1,64}$/.test(spec.module)) return "custom:" + spec.module;
  return "market";
}
function trExecSpec(key) {
  if (key.indexOf("twap:") === 0) return { type: "twap", duration_min: parseInt(key.slice(5), 10) };
  if (key === "chase") return { type: "chase" };
  if (key.indexOf("custom:") === 0) return { type: "custom", module: key.slice(7) };
  return { type: "market" };
}
function trExecArgs(key, amounts) {
  const spec = trExecSpec(key), map = {};
  if (spec.type !== "market") Object.keys(amounts && typeof amounts === "object" ? amounts : {}).forEach((n) => { map[n] = Object.assign({}, spec); });
  return { execution_default: spec, execution: map };
}
function trExecMinutes(text) {
  const v = String(text == null ? "" : text).trim();
  if (!/^\d{1,4}$/.test(v)) return null;
  const n = parseInt(v, 10); return n >= 1 && n <= 1440 ? n : null;
}
// null = 設定檔讀不到(不給改)
function trExecStored(r) {
  if (!r || r.config === null) return null;
  return trExecKey("execution_effective" in r ? r.execution_effective : (r.config || {}).execution_default);
}
// 現在生效的下單方式:台灣期貨券商一律市價(帳戶視圖還沒讀到帳時 id 是 null,照那個帳戶的交易所);其餘是送出中的那個 → 報告的(讀不到設定時當市價,同網頁 execCurrent)
function trExecCurrent(r, id) { return trTwBroker(id || (r && r.__acct && trAcctVenue(r.__acct))) ? "market" : TR.exec.edit != null ? TR.exec.edit : trExecStored(r) || "market"; }
// 送到這一家實際的下法:Hyperliquid 還不能限價追價,機器改送市價(lib/execute.py CHASE_OFF;那邊拿掉時這裡、trExecTw 的 hl 與 tr.exec.chaseHl 一起拿掉)
function trExecAt(r, id) {
  const k = trExecCurrent(r, id);
  return k === "chase" && trAcctVenue(id || (r && r.__acct) || "") === "hyperliquid" ? "market" : k;
}
// 啟動框「補齊部位」說明的「怎麼下」(spec portfolio-help-icon §4):跟設定分頁同一個值
function trCatchHow(r, id = trVenueId()) {
  const k = trExecAt(r, id);
  if (k.indexOf("twap:") === 0) return t("tr.opt.catchHow.twap", { min: k.slice(5) });
  if (k === "chase") return t("tr.opt.catchHow.chase");
  if (k.indexOf("custom:") === 0) return t("tr.opt.catchHow.custom", { module: k.slice(7) });
  return t("tr.opt.catchHow.market");
}
// 設定列:左名稱(下面可接一行次要字)、右控件(同網頁 .pfs-row)
function trSetRow(name, ctl) {
  const row = trEl("div", "pfs-row"), l = trEl("div", "pfs-lbl"), c = trEl("div", "pfs-ctl");
  l.appendChild(name);
  ctl.forEach((x) => c.appendChild(x)); row.append(l, c); return row;
}
function trSetTip(text, tip) { const w = trEl("span", "pfs-tip"); w.appendChild(trTipLabel("pfs-tipb", text, tip)); return w; }
/* 這張設定管到的帳戶裡台灣期貨券商(機器一律市價):some = 有、every = 全部都是;hl = 有 Hyperliquid、noChase = 沒有一個帳戶真的會限價追價。多帳戶照帳戶清單的交易所(加開的 id 是 <交易所>__aN),
   看著一個帳戶只算它、解除了的不算;單帳戶照原本那一家(= 網頁 buildExecSection) */
function trExecTw(r, id) {
  const a = trScopeAcct(r), vs = a ? [a.venue] : trMulti(r) ? trAcctList(r).filter((x) => x.bound !== false).map((x) => x.venue) : [id];
  return { some: vs.some(trTwBroker), every: vs.length > 0 && vs.every(trTwBroker), hl: vs.indexOf("hyperliquid") >= 0, noChase: vs.every((v) => v === "hyperliquid" || trTwBroker(v)) };
}
function trExecSection(box, r, id) {
  const S = TR, stored = trExecStored(r);
  if (stored === null) { box.append(trSetRow(trEl("span", "pfs-name", t("tr.exec")), []), trEl("p", "pfs-msg", t("tr.exec.unread"))); return; }
  if (S.exec.edit != null && S.exec.edit === stored) S.exec.edit = null;   // 報告對上了
  const tw = trExecTw(r, id), cur = tw.every ? "market" : trExecCurrent(r, null);   // 其他帳戶照存著的值送
  const isTwap = cur.indexOf("twap:") === 0, busy = !!S.sending.execution;
  // TWAP／限價追價的原理收進「下單方式」的 tooltip(稽核 W3)
  const how = tw.every ? null : isTwap ? t("tr.exec.noteTwap") : cur === "chase" && !tw.noChase ? t("tr.exec.noteChase") : null;
  const name = trEl("span", "pfs-name", how ? undefined : t("tr.exec")), ctl = []; if (how) name.appendChild(trSetTip(t("tr.exec"), how));
  const w = trEl("span", "f-selw"), sel = trEl("select", "f-input"); sel.id = "tr-exec-sel";
  sel.setAttribute("aria-label", t("tr.exec"));
  const opts = ["market", "twap", "chase"].concat(cur.indexOf("custom:") === 0 ? [cur] : [], ["custom-ask"]);
  opts.forEach((k) => { const o = trEl("option", "", k === "market" ? t("tr.exec.market") : k === "twap" ? t("tr.exec.twap") : k === "chase" ? t("tr.exec.chase")
    : k === "custom-ask" ? t("tr.exec.customAsk") : t("tr.exec.custom", { module: k.slice(7) })); o.value = k; sel.appendChild(o); });
  sel.value = isTwap ? "twap" : cur; sel.disabled = busy;
  const chaseHl = cur === "chase" && tw.hl; if (chaseHl) sel.setAttribute("aria-describedby", "tr-exec-hl");
  w.appendChild(sel); ctl.push(tw.every ? trSetTip(t("tr.exec.market"), t("tr.exec.tw")) : w);   // 全部是台灣期貨券商:沒得選,寫「市價」、原因收進提示
  let min = null;
  if (isTwap) {
    min = trEl("input", "f-input txt"); min.id = "tr-exec-min"; min.type = "text"; min.inputMode = "numeric"; min.maxLength = 4;
    min.setAttribute("aria-label", t("tr.exec.minLabel"));
    min.value = S.exec.raw != null ? S.exec.raw : cur.slice(5); min.disabled = busy;
    if (S.exec.raw != null && S.exec.err) { min.setAttribute("aria-invalid", "true"); min.setAttribute("aria-describedby", "tr-exec-err"); }
    const hit = trEl("label", "pfs-min"); hit.appendChild(min); ctl.push(hit, trEl("span", "u", t("tr.exec.minUnit")));
    min.addEventListener("change", () => {
      const n = trExecMinutes(min.value);
      if (n == null) { S.exec.raw = min.value; S.exec.err = t("tr.exec.badMin"); S.sig.set = null; trPaintSet(); srSay(S.exec.err); return; }
      trExecSend("twap:" + n);
    });
  }
  sel.addEventListener("change", () => {
    // 「自訂——跟 agent 說」是入口不是狀態(同網頁 chatAskCustomExec):不改設定,選單彈回原值,帶一句話進聊天框
    if (sel.value === "custom-ask") { sel.value = isTwap ? "twap" : cur; trExecAskCustom(); return; }
    if (sel.value === "twap") { const n = min ? trExecMinutes(min.value) : null; trExecSend("twap:" + (n || TR_TWAP_DEFAULT_MIN)); }
    else trExecSend(sel.value);
  });
  box.appendChild(trSetRow(name, ctl));
  // 分鐘格填錯 = 欄位錯誤:欄位下一行紅字(canon › States › Error,同網頁 .pfs-msg.err);送出失敗才是 .plan-err 那一行
  if (S.exec.err && S.exec.raw != null) { const p = trEl("p", "pfs-msg err", S.exec.err); p.id = "tr-exec-err"; box.appendChild(p); }
  else if (S.exec.err) { const p = trEl("p", "plan-err"), m = trEl("span", "fault-mark"), sp = trEl("span", "", S.exec.err); m.setAttribute("aria-hidden", "true"); p.append(m, sp); const slot = trEl("div", "pfs-msg"); slot.appendChild(p); box.appendChild(slot);
    const tb = typeof teamErrBtn === "function" ? teamErrBtn(S.exec.err, () => { if (!S.execLast || S.sending.execution || ENV.cur !== S.env) return false; trExecSend(S.execLast); return true; }, trTeamReload, true) : null; if (tb) sp.append(" ", tb); }
  else if (S.env === "cloud" && S.exec.edit != null) box.appendChild(trEl("p", "pfs-msg", t("tr.cloud.pendRow")));
  if (chaseHl) { const p = trEl("p", "pfs-msg tr-exec-note", t("tr.exec.chaseHl")); p.id = "tr-exec-hl"; box.appendChild(p); }
  // 也有台灣期貨券商:那幾個帳戶不照選單;其餘不掛說明行(設定分頁本身就是組合層級)
  if (tw.some && !tw.every) box.appendChild(trEl("p", "pfs-msg tr-exec-note", t("tr.exec.tw")));
}
/* 同網頁 chatAskCustomExec:框是空的才放那一句,已有草稿就不覆蓋、只聚焦;**不送出**。
   雲端視角也填本機聊天框(本機 agent 經 blave 工具去改雲端主機),絕不送進雲端——同 trErrAsk */
function trExecAskCustom() {
  const ta = $("ta"); if (!ta) return;
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);
  if (!ta.value.trim()) { ta.value = t(TR.env === "cloud" ? "tr.exec.customPrefillCloud" : "tr.exec.customPrefill"); if (typeof taMarkPrefill === "function") taMarkPrefill(); }
  autosize(); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
}
async function trExecSend(key) {
  const S = TR, cloud = S.env === "cloud", r = trReport();
  if (!r || r.config === null || S.sending.execution || ENV.cur !== S.env || key.indexOf("custom:") === 0) return;   // custom 只能跟 agent 設(宿主也拒收)
  const args = trExecArgs(key, (r.config || {}).amounts);
  // 在途時選單停用(trSend 自己掛 S.sending;本機那條這裡掛,連點不送第二次)
  S.execLast = key;   // 〔強制放開並儲存〕重送這一個(renderer/team.js teamErrBtn)
  const flight = cloud ? trSend(S, "execution", args) : (S.sending.execution = S.api.tradeSend("execution", args));
  S.exec = { edit: key, err: null, raw: null }; S.sig.set = null; trPaintSet();
  let res = null;
  try { res = await flight; } catch (_) { } finally { if (!cloud) delete S.sending.execution; }
  if (trNotOwner(res)) { if (S.exec.edit === key) S.exec = { edit: null, err: null, raw: null }; }   // 沒送出,trSend 講過了
  else if (!res || !res.ok) { S.exec = { edit: null, err: trSendError(res, "save", S.env) || t("tr.cmdFailed"), raw: null }; srSay(S.exec.err); }
  else trackFeature("exec_set");
  S.sig.set = null; if (TR === S && S.open) trPaintSet();
  trPollSoon(cloud ? 1500 : 300);
}
// 解除綁定要移掉的環境變數名。宿主(daemon.js argsOk 的 REMOVABLE)只放行這一版認得的 key,多送一個就整包 BAD_ARGS。
function trEnvNames(id) {
  if (id === PAPER) return ["PAPER_API_KEY", "PAPER_SECRET_KEY", "PAPER_BOUND_TS"];
  if (id === CAPITAL) return ["capital_api_key", "capital_password"];   // 雲端 capUnbindSend、這台電腦 caplUnbind(名字由主行程決定)
  if (id === "president") return ["president_account", "president_password", "president_ca_password", "president_ca_path", "president_url", "president_test_url"];   // = daemon.js PRESIDENT_ENV
  if (id === "sinopac" && SINOPAC_LOCAL_ON) return ["sinopac_api_key", "sinopac_secret_key", "sinopac_ca_passwd", "sinopac_person_id", "sinopac_ca_path"];   // = daemon.js SINOPAC_ENV(主行程 sinopacUnbind 自己帶)
  if (id === HYPERLIQUID) return ["hyperliquid_api_key", "hyperliquid_secret_key"];   // 沒開放的版本也要解得掉(安全方向)
  const v = Object.prototype.hasOwnProperty.call(CX_VENUES, id) ? CX_VENUES[id] : null;
  return v ? [v.env + "_API_KEY", v.env + "_SECRET_KEY"].concat(v.pass ? [v.env + "_PASSPHRASE"] : []) : [];
}
/* ── 解除綁定(spec unbind-positions-2026-11-05 A 版;混合機器 unbind-consistency §5)──────────────
   有部位時三顆鈕:取消｜平倉並解除(紅字次鈕)｜自己處理並解除(主鈕,不動錢的那條)。平倉並解除送 close_then_unbind,
   順序由機器負責(平倉 → 重讀歸零 → 才刪金鑰);框停在「平倉中」,全部成交機器自己解除,沒全部成交停在「平倉失敗」,
   不會自己接著解除。台指期休市不給平倉;這台平不了的(雲端群益 close_unbind_manual)只給保留。
   判定順序:模擬 → 沒部位 → 不能平(舊 runtime／平不了／休市)→ 有部位 */
function trUbPositions(r, id) {
  const none = { n: null, rows: null, at: null };
  if (!r) return none;
  const last = r.last_reconcile && typeof r.last_reconcile === "object" ? r.last_reconcile : null;
  if (r.self_ledger === true) {
    const book = last && last.ledger;
    if (!book || typeof book !== "object") return none;
    const rows = trReleaseRows(book);
    if (rows.length) return { n: rows.length, rows, at: trMs(last.ts) };
    // 那一輪有送單:帳本空不代表現在空(快照在送單之前寫,lib/portfolio)
    return Array.isArray(last.orders) && last.orders.length ? none : { n: 0, rows: [], at: null };
  }
  const a = r.account, at = a ? trMs(a.read_at) : null, e = trLiveEntry(r, id);
  if (at == null || Date.now() - at > TR_STALE_MS || !e || !e.ok || !e.positions || typeof e.positions !== "object") return none;
  const rows = trReleaseRows(e.positions);
  return { n: rows.length, rows, at };
}
function trUbKind(r, id) {
  if (id === PAPER) return { kind: "paper" };
  const p = trUbPositions(r, id);
  if (p.n === 0) return { kind: "x0", p };
  // 舊 runtime:不給「看起來成功、其實沒平」的鈕。主錢包私鑰、明文私鑰:Blave 不會用它簽單,平不掉(同網頁 ubMainKey)
  const no = trHlNoSign(r, id);
  if (r.can_close_unbind !== true || no) return { kind: "cant", p, old: true, why: no ? TR_HL_HALT[no] : null };
  if (Array.isArray(r.close_unbind_manual) && r.close_unbind_manual.indexOf(id) >= 0) return { kind: "cant", p };
  const ses = r.txf_session;
  // 前端不自己算台指期時段;新 lib(txf_close_refuses)休市照樣給平倉鈕,平不了停在失敗態(Wei 11-15)
  if (trTwBroker(id) && ses && ses.open === false && r.txf_close_refuses !== true) return { kind: "closed", p, next: Number(ses.next_open) || null };
  return { kind: "ask", p };
}
// 收到的可能是帳戶 id(okx__a2),一律講交易所。券商 app 的名字(「到{app} app 自己平」):台灣兩家用短名,其餘同交易所名
function trUbApp(acct) { const id = trAcctVenue(acct); return id === "president" ? t("tr.ub.appPres") : id === CAPITAL ? t("tr.ub.appCap") : trVenueLabel(id, true); }
function trUbSay(key, vars) { return trTidyZh(t(key, vars)); }
function trUbVenue(acct) { return trPadLatin(trVenueLabel(trAcctVenue(acct), true)); }
/* 部位清單(cf-rows),st(x) 回列尾狀態 { text, bad, done, spin } 或 null。超過 6 列只列 5 列 + 「還有 N 個」 */
function trUbRowsEl(rows, at, st) {
  const f = document.createDocumentFragment();
  if (at != null) f.appendChild(trEl("p", "cf-sub", t("tr.relReadAt", { time: trRelTime(at, Date.now()) })));
  const dl = trEl("dl", "cf-rows ub"), shown = rows.length > 6 ? rows.slice(0, 5) : rows;
  shown.forEach((x) => {
    const s = st ? st(x) : null, row = trEl("div", "cf-row pos" + (s && s.done ? " done" : "")), dt = trEl("dt", "mono", x.sym.replace(/@spot$/, "")), dd = document.createElement("dd");
    if (x.v) dt.appendChild(trEl("span", "side " + (x.v > 0 ? "buy" : "sell"), x.v > 0 ? t("tr.rel.long") : t("tr.rel.short")));
    (x.lots ? trLotsInto : trMoneyInto)(dd, Math.abs(x.v));
    row.append(dt, dd);
    if (s) {
      const c = trEl("span", "cf-st" + (s.bad ? " bad" : ""));
      if (s.spin) { const sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); c.appendChild(sp); }
      c.appendChild(document.createTextNode(s.text)); row.appendChild(c);
    }
    dl.appendChild(row);
  });
  f.appendChild(dl);
  if (shown.length < rows.length) f.appendChild(trEl("p", "cf-sub", t("tr.relMore", { n: rows.length - shown.length })));
  return f;
}
function trUbTitle(base, n) { return n == null ? t(base + "N") : n === 1 ? t(base + "1") : t(base, { n }); }
// 每一態都帶帳戶記號(真錢／模擬,同 web 與雲端),標題長的換行不截(設計稽核 M3、M4)
function trUbMark(o) { const paper = trIsPaper(); o.mark = t(paper ? "tr.mode.paper" : "tr.mode.real"); o.markKind = paper ? "paper" : "real"; o.wrapTitle = true; return trCloudBox(o); }
/* 關框後焦點回頁面上的〔解除綁定〕(④ 期間它是「平倉中…」、aria-disabled 仍可聚焦);那顆鈕會隨回報重畫,所以關框那一刻才找。
   找不到(分頁換了)退回設定分頁鈕(設計稽核 M6) */
const TR_UB_OPENER = { isConnected: true, focus() { const b = $("tr-unbind") || $("tr-tab-set"); if (b) b.focus(); } };
// 回報裡這一家的等待紀錄。不比 request_id:重開 app 前、或另一個表面發起的也是這一家正在平倉／已停住(設計稽核 M1,同 web pfUbView)
function trUbMarker(r, id) { const m = r && r.unbind_after_close; return m && typeof m === "object" && Array.isArray(m.venues) && m.venues.indexOf(id) >= 0 ? m : null; }
/* acctId(多帳戶,設計稽核 M3、程式稽核 P1-4):帳戶範圍的解除框——同一個框與三顆鈕、平倉中與失敗態,部位只列這個帳戶,
   標題換成帶帳戶名的(macct.ubAsk*／macct.namedTitle);送帶 account 的 credentials_remove／close_then_unbind(trUbArgs)。
   clear_book 照回報 unbind_clears_book 帶,框裡那句後果跟著走(同單帳戶)。
   refused = 機器剛回的「平不了」(trUbClose):回報可能看不出來,照它畫,不再給平倉鈕(同網頁 ubForce) */
function trUnbind(opener, acctId, refused) {
  const S = TR, id = acctId || trVenueId(), cloud = S.env === "cloud"; if (!id) return;
  const an = acctId ? trAcctName(trReport(), acctId, (v) => trVenueLabel(v, true)) : null;
  const named = (title) => (an ? t("macct.namedTitle", { title, name: an }) : title);
  if (S.ub && S.ub.id === id) { trUbShow(S, opener); return; }   // 平倉中／平倉失敗:回到那個框,不另起一次
  const r = trReport() || {}, k0 = trUbKind(r, id), venue = trUbVenue(id);
  const k = !refused || k0.kind !== "ask" ? k0 : refused === "market_closed" ? { kind: "closed", p: k0.p, next: null }
    : { kind: "cant", p: k0.p, old: refused === "unsupported", why: "tr.ub.cantBlave" };
  const keep = { ok: t("tr.ub.keepGo"), onOk: () => trUbKeep(S, id) };
  if (k.kind === "paper" || k.kind === "x0") {
    const lines = k.kind === "paper" ? [t("tr.unbindWarnPaper")] : an ? [t("macct.ubX0", { name: an })].concat(id === "president" ? [t("tr.ub.x0Pres")] : [])
      : [t(cloud ? "tr.ub.x0Cloud" : "tr.ub.x0")].concat(id === "president" ? [t("tr.ub.x0Pres")] : id === "sinopac" ? [t("sp.ub.x0")] : []);
    confirmBox(trUbMark({ title: named(t("tr.unbind")), lines, ok: t("tr.unbind"), opener, onOk: () => trUbKeep(S, id) }));
    return;
  }
  const p = k.p, lead = p.rows ? trUbRowsEl(p.rows, p.at) : null, head = p.rows ? [] : [t("tr.ub.unreadN")];
  if (k.kind === "cant" || k.kind === "closed") {
    const lines = k.kind === "closed"
      ? [k.next ? trUbSay("tr.ub.closedWhen", { time: trRelTime(k.next * 1000, Date.now()) }) : t("tr.ub.closedWhenN"), trUbSay("tr.ub.closedLater", { app: trPadLatin(trUbApp(id)) })]
      : k.old ? (k.why ? [t(k.why)] : []).concat(trUbSay("tr.ub.keepOld", { venue })) : [t("tr.ub.cantClose")];
    // 機器解除就清帳本(回報 unbind_clears_book)才講接回後的後果:同一顆鈕在哪個框按都講;沒這個值就不講
    if (r.unbind_clears_book === true) lines.push(t("tr.ub.keepRejoin"));
    confirmBox(trUbMark(Object.assign({ title: named(trUbTitle("tr.ub.closedTitle", p.n)), opener, lead, lines: head.concat(lines) }, keep)));
    return;
  }
  confirmBox(trUbMark(Object.assign({
    title: an ? (p.n == null ? t("macct.ubAskN", { name: an }) : p.n === 1 ? t("macct.ubAsk1", { name: an }) : t("macct.ubAsk", { name: an, n: p.n })) : trUbTitle("tr.ub.askTitle", p.n), opener, lead,
    lines: head.concat([t(r.self_ledger === true ? "tr.ub.closeSelf" : "tr.ub.closeAll"), trUbSay(r.unbind_clears_book === true ? "tr.ub.keep" : "tr.ub.keepAskOld", { venue })]),
    // stay:按了不關框,原地換成「平倉中」(設計稽核 M7)
    alt: { label: t("tr.ub.closeGo"), danger: true, stay: true, ownStop: true, onOk: () => trUbClose(S, id, p.rows || [], p.at, false) },
  }, keep)));
}
// 自己處理並解除 = 原本的解除綁定(credentials_remove,機器清掉這一家的帳本);停在平倉失敗時選它,機器順手清掉等著的那一筆
/* 解除的結果寫在哪(稽核 ma-ui-026 八-2):多帳戶只動那個帳戶自己的句子,別的帳戶的「暫停沒送到」留著;單帳戶照舊寫頁首 */
function trUbTell(S, multi, id, text) {
  if (!multi) { trAlert(text, text ? "noaccount" : null, S); return; }
  trAcctSaySet(S, id, text, null); if (!text) trWholeOff(S, id);
  if (!S.alertPress) trAlert("", null, S);
}
async function trUbKeep(S, id) {
  const mine = () => TR === S && S.open, cloud = S.env === "cloud", own = trOwnerEp(S);
  trackFeature("unbind_keep");
  S.ub = null; S.unbinding = true; if (mine()) trPaintSet();
  // 統一(這台電腦):機器上的五行與憑證先拿掉,成功了主行程才丟掉它存的帳密(presidentUnbind)
  // 清不清帳本由畫面決定:回報說會清才帶 clear_book(同框裡那句後果);統一／群益與雲端群益由主行程照同一個值帶
  const clear = (trReport() || {}).unbind_clears_book === true ? { clear_book: true } : {};
  const multi = trMulti(trReport()), acctArgs = { account: id, ...clear };
  if (multi) S.ubKeep = { id, at: Date.now() };
  // 多帳戶:一律帶 account(舊形狀機器回 UPDATE_APP;台灣券商也走這條,程式稽核 P2-4、P2-8)
  const res = multi ? (cloud ? await trSend(S, "credentials_remove", acctArgs) : await S.api.tradeSend("credentials_remove", acctArgs))
    : cloud && id === CAPITAL ? await capUnbindSend(S, own) : cloud ? await trSend(S, "credentials_remove", { env: trEnvNames(id), ...clear })
    : id === "president" ? await window.blave.presidentUnbind() : id === CAPITAL ? await window.blave.caplUnbind()
    : id === "sinopac" ? await window.blave.sinopacUnbind()
    : await S.api.tradeSend("credentials_remove", { env: trEnvNames(id), ...clear });
  S.unbinding = false; S.sig = {};
  if (cloud && !trSameOwner(S, own)) { S.ubKeep = null; if (mine()) trPaintSet(); return; }   // 等回條時換了人或換了主機:結果不寫到新的那一份(沒送出的那一句已經講了)
  // 失敗文案帶 S.env:跨 await 之後 TR 可能已經是另一邊,不帶會拿本機那組「這台電腦」的句子
  if (!res || !res.ok) { S.ubKeep = null; if (!trNotOwner(res)) trUbTell(S, multi, id, trErrText(S, multi && id, res, "unbind")); if (mine()) { trPaintSet(); $("tr-tab-set").focus(); } trPollSoon(1500); return; }
  if (multi) trackEvent("macct_removed", { close: cloud ? "c_n" : "l_n" });
  trUbTell(S, multi, id, ""); if (!multi) S.edits = {};   // 多帳戶:草稿可能是別的帳戶的,這個帳戶不見時 trPoGone 才丟
  if (cloud) { S.cxPend = { what: "unbind", at: Date.now() }; if (mine()) { trPaintSet(); $("tr-tab-set").focus(); } trPollSoon(1500); return; }   // 雲端要等回報:那一列灰字
  if (mine()) $("tr-nav").focus();             // 這個分頁馬上會整個換成 onboard:焦點先停在入口
  trPollSoon(300);
}
const TR_UB_ACK_GRACE_MS = { local: 20000, cloud: 90000 };   // 送出後多久還看不到機器的等待紀錄,就當沒在跑(雲端回報較慢)
async function trUbClose(S, id, rows, at, retry) {
  trackFeature(retry ? "unbind_retry" : "unbind_close");
  const rid = "ub" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);   // 每按一次一個:機器端靠它認重送
  S.ub = { id, rid, rows, at, state: "run", sentAt: Date.now(), ackAt: null, lf: null, m: null, box: false, multi: trMulti(trReport()) };
  trUbShow(S);
  if (TR === S && S.open) trPaintSet();
  const multi = trMulti(trReport());
  const args = { ...(multi ? { account: id } : { env: trEnvNames(id) }), request_id: rid, ...((trReport() || {}).unbind_clears_book === true ? { clear_book: true } : {}) }, cloud = S.env === "cloud";
  trStopMark(S, "close_then_unbind", args);   // 這台電腦不經 trSend
  delete S.reqIds[trSendKey("close_then_unbind", args)];   // 每按一次都是新的:沿用會被 api 當重複、不排;機器自己認得重送(稽核 八-5)
  // 統一／群益(這台電腦):走主行程,它等機器真的解除了(回報裡那一家不見)才丟掉存的帳密
  const res = cloud || multi ? (cloud ? await trSend(S, "close_then_unbind", args) : await S.api.tradeSend("close_then_unbind", args))
    : id === "president" ? await window.blave.presidentUnbind({ close: true, requestId: rid })
    : id === CAPITAL ? await window.blave.caplUnbind({ close: true, requestId: rid })
    : id === "sinopac" ? await window.blave.sinopacUnbind({ close: true, requestId: rid })
    : await S.api.tradeSend("close_then_unbind", args);
  const u = S.ub; if (!u || u.rid !== rid) return;
  const state = res && res.ok ? String(res.result || "").replace(/^close_then_unbind=(?:restart_stopped:)?/, "") : null;
  if (multi && res && res.ok && !retry) trackEvent("macct_removed", { close: cloud ? "c_y" : "l_y" });
  if (state === "started" || state === "already_running" || state === "held" || state === "unconfirmed") { u.ackAt = Date.now(); trPollSoon(cloud ? 1500 : 500); return; }
  S.ub = null;
  if (state === "not_bound") { trPollSoon(300); return; }
  // 機器說平不了(休市／群益／舊 workspace／Hyperliquid 的私鑰不能簽單):回到同一個帳戶、不給平倉的那個框,不當成錯誤
  if (state === "market_closed" || state === "capital_manual" || state === "unsupported") { trPollSoon(300); if (u.box) trUnbind(TR_UB_OPENER, multi ? id : null, state); return; }
  if (u.box) delClose(false);
  const away = trNotOwner(res) || (res && res.error === "TEAM_HOST_ACCESS_LOST");   // 不是這台的了:平倉也沒送,講原本那台可能還在下單
  trUbTell(S, multi, id, state === "flatten_busy" ? t("tr.ub.busy") : trErrText(S, multi && id, res, away ? "stop" : "unbind") || t("tr.cmdFailed"));
  if (TR === S && S.open) trPaintSet();
  trPollSoon(1500);
}
// 這一筆在機器上的狀態:run(平倉中)/ fail(停住)/ done(那一家已經不在)
function trUbState(S, r) {
  const u = S.ub, v = r && r.venues && r.venues[u.id];
  if (r && r.venues && !(v && v.credentials)) return "done";
  const m = trUbMarker(r, u.id);
  if (m) { u.m = m; if (m.request_id) u.rid = m.request_id; }   // 機器正在等的那一筆才是這一家的結果(按下時 already_running／unconfirmed 是別筆)
  if (r && r.last_flatten && r.last_flatten.request_id === u.rid) u.lf = r.last_flatten;
  if (m && m.held) return "fail";
  // 送出去夠久了機器還沒有這一筆(沒收到、或被清掉),金鑰也還在:不能一直轉圈
  const since = u.ackAt || u.sentAt;
  if (!m && Date.now() - since > TR_UB_ACK_GRACE_MS[S.env === "cloud" ? "cloud" : "local"]) return "fail";
  return "run";
}
function trUbTick() {
  const S = TR;
  if (!S.ub) {
    // 重開 app／重載畫面:記憶體裡沒有這一筆,但機器還在等或已停住 → 從回報接回來(清單退回帳本或帳上現有的部位,同 web)
    const r = trReport(), id = trVenueId(), m = id && trUbMarker(r, id);
    if (!m) return;
    const p = trUbPositions(r, id);
    S.ub = { id, rid: m.request_id || null, rows: p.rows || [], at: p.at, state: m.held ? "fail" : "run", sentAt: Date.now(), ackAt: Date.now(), lf: null, m, box: false, adopted: true, multi: trMulti(r) };
    trUbState(S, r);
    return;
  }
  const u = S.ub;
  const state = trUbState(S, trReport());
  if (state === u.state && state !== "run") return;
  if (state === "done") {
    S.ub = null; if (!u.multi) S.edits = {}; trUbTell(S, !!u.multi, u.id, "");   // 按下時是不是多帳戶:解除完只剩一個帳戶,別的帳戶那句也要留
    if (u.box) delClose(false);
    if (S.open && $("tr-nav")) $("tr-nav").focus();
    return;
  }
  if (state !== u.state) { u.state = state; if (u.box) trUbShow(S); }
}
// 休市被拒、按之前沒暫停:機器撤回這次自己掛的 HALT,策略照跑(Wei 11-16)。照回報的停止狀態講,不照 why 推
function trUbFailStateKey(r) { return (r.halt && r.halt.halted) || trRestartKind(r) ? "tr.ub.failState" : "tr.ub.failStateRun"; }
function trUbShow(S, opener) {
  const u = S.ub; if (!u) return;
  const lf = u.lf || {}, m = u.m || {}, manual = Array.isArray(m.manual) ? m.manual : [];
  const keyOf = (k) => trCanonKey(k).replace(/@spot$/, "");
  const closed = new Set((lf.closed || []).map(keyOf)), unconf = new Set((lf.unconfirmed || []).map(keyOf));
  const unclosed = new Set((lf.unclosed || []).map((x) => keyOf(x && x.key)));
  const rows = u.rows.slice();
  [...unclosed, ...unconf].forEach((k) => { if (k !== "*" && !rows.some((x) => x.sym === k)) rows.push({ sym: k, v: 0, lots: false }); });
  const onCancel = () => { u.box = false; if (TR === S && S.open) trPaintSet(); }, pending = u.state === "run";
  if (pending) {
    const busyLabel = t("tr.ub.runningBtn"), run = manual.indexOf(u.id) >= 0 ? () => ({ text: t("tr.ub.stManual") }) : () => ({ text: t("tr.ub.running"), spin: true });
    // 焦點留在「平倉中…」(同 web focusOk,設計稽核 M5)
    confirmBox(trUbMark({ title: t("tr.ub.runTitle"), opener: TR_UB_OPENER, lead: trUbRowsEl(rows, null, run), lines: [t("tr.ub.runLine")],
      ownSent: true, cancel: t("tr.ub.close"), ok: busyLabel, onOk: () => {}, stay: true, onCancel, focus: "del-ok" }));
    delOkBusy(true);   // 等待樣式:aria-disabled、焦點留在鈕上(同 delOkBusy 的刪除中)
    u.box = true;
    return;
  }
  // 「有 N 個沒平掉」只數真的沒成交的:未確認那筆可能已經成交,只有未確認時用沒有數字的標題(設計稽核 S2,web 同一算法)
  const n = unclosed.size - (unclosed.has("*") ? 1 : 0), venue = trUbVenue(u.id), app = trPadLatin(trUbApp(u.id));
  const st = (x) => unconf.has(x.sym) ? { text: t("tr.ub.stUnconf"), bad: true } : unclosed.has(x.sym) ? { text: t("tr.ub.stNoFill"), bad: true }
    : closed.has(x.sym) ? { text: t("tr.ub.stDone"), done: true } : manual.indexOf(u.id) >= 0 ? { text: t("tr.ub.stManual") } : null;
  const lines = [];
  // 只放券商真的回的話(last_flatten.reply);我們自己的原因(msg:逾時、帳本沒基準…)不冒充成券商回覆(設計稽核 S3)
  if (lf.reply) lines.push(trEl("span", "ub-reply", trUbSay("tr.ub.failReply", { venue, msg: String(lf.reply).slice(0, 300) })));
  lines.push(t(trUbFailStateKey(trReport() || {})));
  const hasUnconf = unconf.size > 0 || m.why === "unconfirmed";
  if (hasUnconf) { const w = trEl("span", "", trUbSay("tr.ub.unconfirmed", { app })); w.id = "ub-unconf"; lines.push(w); }
  if ((trReport() || {}).unbind_clears_book === true) lines.push(t("tr.ub.keepRejoin"));
  // 重新平倉:群益自動新平倉對已平的部位再送一次會反手開新倉,有未確認的單就不給(機器端也擋)
  confirmBox(trUbMark({ title: n > 0 ? trUbTitle("tr.ub.failTitle", n) : t("tr.ub.failTitleN"), opener: TR_UB_OPENER, lead: rows.length ? trUbRowsEl(rows, null, st) : null, lines,
    ok: t("tr.ub.keepGo"), onOk: () => trUbKeep(S, u.id), onCancel,
    alt: trHlNoSign(trReport() || {}, u.id) ? null : { label: t("tr.ub.retryGo"), danger: true, stay: true, ownStop: true, disabled: hasUnconf, why: hasUnconf ? "ub-unconf" : null, onOk: () => trUbClose(S, u.id, u.rows, u.at, true) } }));
  u.box = true;
}

/* ── 總覽:PnL 條 + 權益曲線 + 事件時間軸 ─────────────────────────
   兩邊都是同一組兩支(權益曲線 + 當日損益、事件流),TR.env 只決定來源(envApi):
   tradeEquity:這台電腦 = 宿主(daemon.js)在 app 開著時每個整點記一筆(依「這次綁定」切段);雲端 = 平台每小時的快照
   (主行程 cloudOverview → /cloud/overview,同網頁工作頁 GET /openclaw/agent/overview 那一份);
   tradeEvents:這台電腦 = 宿主記的暫停/恢復/連接/解除,雲端 = 平台的事件流(主行程 cloudEvents → /cloud/events)。
   「未實現損益」只有雲端有,有帶這一欄才有第三格(trOvUnreal);這台電腦維持兩格。
   tradePerformance:組合績效 + 回撤圖 + 月報酬 + 出入金表 + 平台算好的累積損益曲線(雲端 cloudPerformance → /cloud/performance,同網頁
   GET /openclaw/agent/performance;這台電腦 localPerformance → /local/performance,上傳到平台的那一台、那一所)。累積損益只讀平台那條
   (跳變跳過、接著算),讀不到就說讀不到,不本機推算(spec overview-perf-and-flows-2026-12-16 A-6)。 */
const TR_RANGES = [["1D", 1], ["1W", 7], ["1M", 30], [null, "all"]];   // 「全部」送 "all" = 全歷史(spec overview-perf-and-flows A-3.4)
const TR_EV_DAYS = 90;   // 事件列固定拿 90 天,跟「全部」拆開(同上)
// 所選區間的下限(秒);「全部」沒有下限
function trOvFrom() { const d = trOvDays(TR); return d === "all" ? -Infinity : Date.now() / 1000 - d * 86400; }
// 不到兩筆時沒有區間鈕,一律看 1M;他選過的 S.ov.days 留著,滿兩筆就回到那一個
function trOvFew(S) { return S.ov.total != null && S.ov.total < 2; }
function trOvDays(S) { return trOvFew(S) ? 30 : S.ov.days; }
// 「這台電腦」那一邊(本機權益檔＋平台那份績效):只決定讀不到那一句、交易次數那一格、「自 MM/DD 起算」,畫法同一條路
function trOvLocal() { return TR.env !== "cloud"; }
async function trLoadCurve(again) {
  const S = TR, ov = S.ov, days = trOvDays(S), picked = ov.days, cloud = S.env === "cloud", stale = () => S.ov !== ov || ov.days !== picked;
  if (cloud) S.ov.gate = "on";
  // 計價幣釘住帳戶回報的那一個(雲端 api 會折成用戶在網頁選的幣;不釘的話曲線跟上面的總權益單位對不起來)
  // curveErr = 這一輪讀不到(不是「還沒有紀錄」):畫面要說得出是哪一種。未實現有這一欄才留成 null(畫「—」),不然那格會消失再出現(同網頁 loadOvPart)
  const lost = () => ({ curve: [], ...((ov.curve || {}).unrealized !== undefined ? { unrealized: null } : {}) });
  try { const cv = await S.api.tradeEquity({ days, currency: trWith(S, trUnit) }); if (stale()) return;   // 等的期間切了區間或換了帳號:這份是舊的
    const good = !!cv && cv.code === "OK";
    S.ov.curve = good ? cv : lost(); S.ov.curveErr = !good;
    if (good) S.ov.total = Number.isInteger(cv.total) && cv.total >= 0 ? cv.total : null; }
  catch (_) { if (stale()) return; S.ov.curve = lost(); S.ov.curveErr = true; }
  if (trOvDays(S) !== days && !again) return trLoadCurve(true);   // 筆數跨過兩筆:該看的區間換了,重抓一次
  /* 組合績效:雲端照打。這台電腦先看能不能打(未登入、平台旗標關、上傳關著都不打,spec C-8.1),能打才帶 venue 與本機權益的
     起算點(since = 本機曲線的 baseline_ts,daemon 在裁區間之前算,切區間不變;標記也送同一個值)去問平台那一份 */
  let q = { days, currency: trWith(S, trUnit) };
  if (!cloud) {
    let mv = null; try { mv = await S.api.mobileViewState(); } catch (_) { mv = null; }
    if (stale()) return;
    const venue = trWith(S, trVenueId);
    S.ov.gate = trLocalPerfGate(mv, venue, q.currency);
    q = { ...q, venue, since: trOvSince(S) };
  }
  // perfErr = 這一輪讀不到;gate 不是 on 時這一邊沒有這一份(perf null、perfErr false)
  if (S.ov.gate !== "on") { S.ov.perf = null; S.ov.perfErr = false; }
  else try { const pf = await S.api.tradePerformance(q); if (stale()) return;
    S.ov.perf = pf && pf.code === "OK" ? pf : null; S.ov.perfErr = !pf || pf.code !== "OK"; }
  catch (_) { if (stale()) return; S.ov.perf = null; S.ov.perfErr = true; }
  await trLoadEvents(S); if (stale()) return;
  S.sig.over = null; if (TR === S && S.open && S.tab === "over") trPaintOver();
}
/* 事件列:總覽每輪載;部位表有查到沒成交的平倉單時也要(trCloseEvLoad)。已經在載就等同一份。uiAt = 上次載到的時間,0 = 沒有(或 trEvOld 作廢了);uiTry = 上次試的時間
   uiErr = 這一輪讀不到(不是「沒有事件」):畫面要說得出是哪一種。載到過的留著上一份
   一律拿最長那一段:「恢復／啟動」看前一筆暫停,只拿圖表範圍的話同一筆在 1D、1M 會叫不同名字(QA 0159 R4-3);畫面照樣只列範圍內的 */
function trLoadEvents(S) {
  const ov = S.ov, seq = ov.uiSeq;
  const run = async () => {
    let ev = null; try { ev = await S.api.tradeEvents({ days: TR_EV_DAYS }); } catch (_) { ev = null; }
    if (S.ov !== ov) return;
    ov.uiTry = Date.now(); ov.uiErr = !ev || ev.code !== "OK";
    if (ov.uiErr) return;
    ov.ui = Array.isArray(ev.events) ? ev.events : []; if (ov.uiSeq === seq) ov.uiAt = ov.uiTry;
  };
  return ov.uiReq || (ov.uiReq = run().finally(() => { ov.uiReq = null; }));
}
// 啟動、暫停、平倉送出時(這台電腦的啟動要等 ack 才記,成功後再一次):手上的事件可能少了中間那次啟動,重新載到之前當成沒載到;在途那一趟載到的也不算
function trEvOld(S) { S.ov.uiAt = 0; S.ov.uiSeq++; }
// 部位表用:60 秒一次,載失敗也是隔 60 秒再試。載到後重畫(指紋裡有 trCloseActGone)
function trCloseEvLoad() {
  const S = TR, ov = S.ov;
  if (ov.uiReq || Date.now() - (ov.uiErr ? ov.uiTry : ov.uiAt) <= 60000) return;
  trLoadEvents(S).then(() => { if (TR === S && S.ov === ov && S.open && S.tab === "pos") trPaintTab(); });
}
// 這台電腦的起算點(本機權益曲線第一點,秒):績效與手動調整出入金都送它;雲端沒有(主行程不送)
/* 本機曲線還沒有屬於這次綁定的點(daemon 回 baseline_ts null):送「現在」,平台那份就從現在算起(各格累積中),
   不讀也不寫這台、這所換綁之前的歷史(稽核 P3-1) */
function trOvSince(S) { const b = S.ov.curve && S.ov.curve.baseline_ts; return typeof b === "number" && isFinite(b) && b >= 0 ? b : Math.floor(Date.now() / 1000); }
function trCurvePoints() {
  const raw = TR.ov.curve && Array.isArray(TR.ov.curve.curve) ? TR.ov.curve.curve : [];
  const pts = raw.filter((p) => p && typeof p.ts === "number" && isFinite(p.ts) && typeof p.equity === "number" && isFinite(p.equity))
    .map((p) => ({ t: p.ts, v: p.equity, b: p.basis || "equity" })).sort((a, b) => a.t - b.t);
  const from = trOvFrom();
  return pts.filter((p) => p.t >= from);
}
/* 區間剛好一筆、現在讀得到:現在的權益當線的終點({ t, v, b, now: true }),沒有就是 null。只在畫的時候接上,不併進 TR.ov.curve——
   筆數、起算點、當日損益都不能算到它。口徑(basis)不同不接 */
function trOvNow(pts) {
  const nw = TR.ov.curve && TR.ov.curve.now, num = (v) => typeof v === "number" && isFinite(v);
  if (pts.length !== 1 || !nw || !num(nw.ts) || !num(nw.equity) || (nw.basis || "equity") !== pts[0].b) return null;
  return { t: Math.max(nw.ts, pts[0].t + 1), v: nw.equity, b: pts[0].b, now: true };
}
// 登入、上傳開關換了:不等 60 秒那一輪,下一次重畫就重讀(spec A-9:登入或打開開關後不重開就換態)。hasToken／MV 是 app.js 的
function trOvAuthSig() {
  const tok = typeof hasToken !== "undefined" && hasToken ? "1" : "0", mv = typeof MV !== "undefined" && MV ? [MV.signedIn, MV.visible, MV.on].map((x) => (x ? "1" : "0")).join("") : "-";
  return tok + mv;
}
function trPaintOver() {
  const box = $("tr-over"), r = trReport() || {};
  const auth = trOvAuthSig(); if (TR.ov.auth !== auth) { TR.ov.auth = auth; TR.ov.at = 0; }
  if (TR.ov.away) { TR.ov.away = false; TR.ov.more = false; TR.ov.moreSent = false; TR.ov.flOpen = false; TR.ov.sel = null; }
  if (!TR.ov.curve || (TR.ov.at || 0) < Date.now() - 60000) { TR.ov.at = Date.now(); trLoadCurve(); }
  // 出入金的小框開著:不重畫(框貼著的記號／列會被換掉);關框時會補畫一次
  if (trFlPopOpen()) return;
  // 還沒選策略／金額全 0(spec-autotrade-empty §3):權益曲線、事件沒有資料時整區不畫,不印空狀態句——頁首那一句是這一頁唯一的導引
  const z = !!trZCase(trReport(), trZRows(r), trZDraft());
  const tbl = trMulti(r) && !trScopeAcct(r) ? trAcctTblRows(r) : null;
  const one = trMulti(r) && !!trScopeAcct(r);
  const fee = trHlFeeAsks(r);
  const data = [TR.env, trOvEquity(), one && TR.scope, trUnit(), TR.ov.mode, TR.ov.days, TR.ov.curve && { ...TR.ov.curve, now: trOvNow(trCurvePoints()) }, TR.ov.curveErr, TR.ov.total, TR.ov.perf, TR.ov.perfErr, TR.ov.gate, TR.ov.more, TR.ov.flOpen, TR.ov.sel, TR.ov.ui, TR.ov.uiErr, r.orders, r.halt, (r.trade_accounts || []).map((a) => trHaltUnexplained(a && a.halt)), trExpiredSig(), trCloseFactSig(), r.events, r.order_errors, (Array.isArray(r.order_errors) ? r.order_errors : []).map(trCloseRowGone), z, r.states, tbl, trAcctList(r).map((a) => [a.id, a.name]), fee];   // now 每分鐘換時間:沒畫到就不進指紋,免得整片白白重建;帳戶名:改名後出入金的字要跟著換
  if (!trShould("over", box, data)) return;
  // 整塊重建:鍵盤停在有 data-fk 的鈕(記號、日期、編輯、新增、tooltip)上時,重建後放回同一顆;記號鈕下一格才放,交給 trOvPlaceMarks
  const ae = document.activeElement, keep = ae && box.contains(ae) && ae.dataset && ae.dataset.fk ? ae.dataset.fk : null;
  if (keep && !TR.ov.focusFk) TR.ov.focusFk = { fk: keep, final: false, keep: true };
  const evOld = box.querySelector(".ev-list"), evTop = evOld ? evOld.scrollTop : 0, evOf = [TR.env, TR.scope, TR.ov.days].join("|"), evSame = box.dataset.ev === evOf;
  /* 先整塊組在外面、一次換上去,再放回原來捲到的地方:邊清邊接的話,中途一量版面(記號的字寬會),捲動位置就被夾到還沒接完的高度 */
  const top = box.scrollTop, out = document.createDocumentFragment();
  if (tbl) out.appendChild(trAcctTbl(tbl));   // 多帳戶、全部帳戶:最上面一張帳戶表
  out.appendChild(trOvStats());
  if (fee.length) out.appendChild(trHlFeeBox(fee));   // 還沒同意 Blave 費:請一次(設計 hl-fee-consent §3.1)
  if (!one) out.appendChild(trOvPerf());   // 績效區:PnL 條與曲線之間(同網頁 mockup 序);這一邊沒有這一份就是空的
  if (!one) out.appendChild(trOvCurve(z));   // 看著一個帳戶:績效、曲線、月報酬、出入金都是整台的,不畫(同網頁 acctOnly)
  if (!one) out.appendChild(trOvMonthly());   // 月報酬、出入金表:曲線之下、事件之上(spec C-3、D-3.2)
  if (!one) out.appendChild(trOvFlows());
  out.appendChild(trOvEvents(r, z));
  box.textContent = ""; box.appendChild(out); if (top && box.scrollTop !== top) box.scrollTop = top;
  trEvListFocus(box);
  // 事件清單自己會捲:重畫後回到原處;換了視角、帳戶或期間就是另一份清單,從頭看
  const evNew = box.querySelector(".ev-list"); box.dataset.ev = evOf; if (evNew && evSame && evTop) evNew.scrollTop = evTop;
  trFlFocusBack(box);
  if (TR.ov.focusFk && TR.ov.focusFk.keep && !TR.ov.focusFk.fk.startsWith("mk:")) TR.ov.focusFk = null;   // 那一顆不在了:不留著等,免得之後搶焦點
}
/* 總覽最上面的帳戶表(spec multi-account-manage §2.2;= 網頁 pfAcctTbl):一列一個帳戶、各自一顆鈕。
   先算成純資料(進 trShould 的指紋),再畫;內容沒變不動節點,重畫時 data-fk 把焦點還給同一顆 */
const TR_ACCT_LOGO = ["binance", "bingx", "okx", "gateio", "bybit", "bitget", "sinopac", "president", "capital", "hyperliquid", "paper"];
// 交易所圖(模擬用 Blave 的記號,同網頁);沒有圖的(自訂交易所)留一樣寬的空位
function trAcctLogo(venue) {
  if (TR_ACCT_LOGO.indexOf(venue) < 0) return trEl("span", "acct-logo-gap");
  const im = trEl("img", "acct-logo"); im.src = "img/venues/" + venue + (venue === "paper" ? ".svg" : ".png"); im.alt = ""; return im;
}
function trAcctTblRows(r) {
  const layer = trScopeLayer(r);
  return trAcctList(r, (v) => trVenueLabel(v, true)).map((a) => {
    const v = trAcctRowView(TR.st, a), e = trAcctSay(TR, a.id), err = (e ? trStopText(e, e.text, a) : trWholeSay(TR, a.id, false)) || null;
    const p = trSlot(TR, a.id), now = trAcctActNow(a, false), act = !layer || (now === "rekey" && !trAcctCanRekey(a)) ? "none" : now;
    return { id: a.id, name: a.name, venue: a.venue, ven: trAcctVenShown(a), w: p ? t(trStartPending(p) ? "tr.starting" : "tr.stopping") : trAcctWord(v.word) + (v.word === "paused" && err !== t("tr.ov.evCloseAllFailAny") && trCloseLeft(trAcctLens(r, a.id)) ? " · " + t("tr.head.leftOpen") : ""), dot: p ? "none" : v.dot, act, txt: act === "none" ? "" : trAcctActText(act, false, a), err, why: err || (p ? "" : trAcctWhy(a, v.word) || (v.word === "wait" && trWaitLine(trAcctLens(r, a.id) || r, a.venue)) || ""),
      m: trAcctRowMoney(r, a), busy: (!!p && !trStartPending(p)) || TR.acctBusy === a.id, ub: act === "start" && trUbGateAcct(a), rt: act === "retest" && !!TR.cx.retest };
  });
}
/* 會下單的金額合計、權益:都在這個帳戶的視圖上算,不換算幣別(口數寫「N 口」,幣別混用並列);讀不到寫「—」。
   none = 讀得到、確定沒設金額:狀態已經寫「未設金額」,金額那格留白 */
function trAcctRowMoney(r, a) {
  return trLensRun({ id: a.id }, () => {
    const v = trReport() || {}, no = trNoAmounts(v), tot = no ? null : trReuseTotals(trStored() || {}), n = tot ? tot.rows.length : 0;
    const e = trLiveEntry(v, trVenueId()), eq = trEqOk(e) ? trWithUnit(trUnit() === TR_TXF_CCY ? trTwd(trLiveTotal(e)) : trFmt2(trLiveTotal(e))) : null;
    return { amt: n && tot.ok ? tot.text : "—", segs: n && tot.ok ? tot.segs : null, none: no && !trCfgUnread(v), eq: eq || "—" };
  }, () => ({ amt: "—", eq: "—" }));
}
/* Hyperliquid 帳戶的原因短句(帳戶表第二行、整台啟動框;= 網頁 pfHlWhy):哪一種照 trHlKind。word = 那一列的狀態詞 */
function trHlWhy(r, a, word) {
  if (a.venue !== "hyperliquid" || a.bound === false) return "";
  const k = trHlKind(r, a.id, trHlHalt(r, a.id), word === "fail" || trAcctUnread(r, a));
  return k ? t({ gone: "macct.why.hlGone", main_key: "tr.hl.mainKey", foreign: "macct.why.hlForeign", plain: "tr.hl.plain", lost: "tr.hl.lost", unread: "macct.why.unread", check: "macct.why.hlCheck" }[k]) : "";
}
// 自動暫停、連接失敗的原因短句(同事件列的說明);講不出來就不寫
// 讀不到帳先講金鑰,換好才換回可能已成交(設計稽核 §3.12;期貨商沒有金鑰,不寫這句)。同網頁 pfAcctWhy
function trAcctWhy(a, word) {
  const unread = trAcctUnread(trReport(), a), hl = word === "auto" || word === "fail" || unread ? trHlWhy(trReport(), a, word) : ""; if (hl) return hl;
  if ((word === "fail" || unread) && a.bound !== false && !trTwFutVenue(a.venue)) return t("macct.why.key");
  return word === "auto" ? trHaltWhyShort(a.halt || {}) : "";
}
// 暫停原因的短句(帳戶表第二行、整台啟動框「也會恢復」);講不出來回空字串
function trHaltWhyShort(h) {
  const m = trHaltUnconfirmedSym(h);
  if (m !== null) return m ? t("macct.why.unconf", { sym: m }) : t("macct.why.unconfNosym");
  return h.source === "hang_watch" ? t("macct.why.hang") : "";
}
// 下單金額那一格:數字與幣別代碼等寬,「口」用一般字;一種單位一段,放不下整段換行(= 網頁 pfAcctMoneyNode)
function trAcctMoneyNode(text, segs) {
  const box = trEl("span", "mny");
  if (!segs) { box.appendChild(trEl("span", text === "—" ? "mono na" : "mono", text)); return box; }
  segs.forEach((x, i) => {
    if (i) box.append(LANG === "zh" ? "、" : ", ");
    const g = box.appendChild(trEl("span", "sg")); g.appendChild(trEl("span", "mono", x.lots ? x.n : x.n + " " + x.u));
    if (x.lots) g.append(" " + x.u);
  });
  return box;
}
function trAcctTbl(rows) {
  const box = trEl("div", "at"), tbl = box.appendChild(trEl("div", "at-t")), head = tbl.appendChild(trEl("div", "at-h")), ul = tbl.appendChild(trEl("ul", "at-l"));
  box.id = "macct-tbl"; head.setAttribute("aria-hidden", "true"); ul.setAttribute("aria-label", t("macct.listLabel"));
  [["h-nm", "macct.scopeLabel"], ["h-st", "macct.col.state"], ["h-amt r", "macct.col.amt"], ["h-eq r", "macct.col.eq"]].forEach(([c, k]) => head.appendChild(trEl("span", c, t(k))));
  const was = TR.rowSaid || {}, said = TR.rowSaid = {}, fresh = new Map();   // 句子 → 哪幾個帳戶
  rows.forEach((d) => {
    if (d.err) { said[d.id] = d.err; if (was[d.id] !== d.err) fresh.set(d.err, (fresh.get(d.err) || []).concat(d.name)); }
    const li = ul.appendChild(trEl("li", "ar")), name = li.appendChild(trEl("div", "c-name"));
    name.appendChild(trAcctLogo(d.venue));
    const nmw = name.appendChild(trEl("span", "nmw")), nm = nmw.appendChild(trEl("button", "nm")); nm.type = "button"; nm.dataset.fk = "macct-nm:" + d.id; nm.title = d.name;
    nm.appendChild(trEl("span", "tx", d.name)); nm.addEventListener("click", () => { trSetScope(d.id); const tg = $("tr-acct-trig"); if (tg && $("del-scrim").hidden) tg.focus(); });
    if (d.ven) nmw.appendChild(trEl("span", "sub", d.ven));
    const st = li.appendChild(trEl("div", "c-st is-" + d.dot)); st.appendChild(trEl("span", "dot")).setAttribute("aria-hidden", "true");
    st.appendChild(trEl("div", "tx", !d.err && d.why ? d.w + " · " + d.why : d.w));
    if (d.err) li.appendChild(trEl("div", "err", d.err));
    const mny = li.appendChild(trEl("div", "money")), cell = (cls, k, text, segs) => { const c = mny.appendChild(trEl("div", cls)); c.append(trEl("span", "k", t(k) + " "), trAcctMoneyNode(text, segs)); };   // 欄名(.k)看得見的只有表頭沒寫到的那種排法,其餘留給讀屏
    cell("c-eq", "macct.col.eq", d.m.eq, null); if (!d.m.none) cell("c-amt", "macct.amtShort", d.m.amt, d.m.segs);
    const act = li.appendChild(trEl("div", "c-act"));
    if (d.act !== "none") {
      const text = d.txt, b = act.appendChild(trEl("button", "at-go", text)); b.type = "button"; b.dataset.fk = "macct-act:" + d.id;
      b.setAttribute("aria-label", t("macct.rowAria", { btn: text, name: d.name }));
      if (d.busy || d.ub || d.rt) b.setAttribute("aria-disabled", "true");
      if (d.ub) b.title = t("tr.ub.runLine");
      if (d.busy) { const sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); b.insertBefore(sp, b.firstChild); }
      b.addEventListener("click", () => { if (b.getAttribute("aria-disabled") !== "true") trAcctAct(d.id, d.act, null); });
    }
  });
  if (fresh.size) srSay([...fresh].map(([say, who]) => who.join(LANG === "zh" ? "、" : ", ") + (LANG === "zh" ? "：" : ": ") + say).join(LANG === "zh" ? "" : " "));   // 表會重畫:掛 role=alert 每次都再唸,所以只唸這次新出現的句子
  return box;
}
// 列尾開的框沒有固定的觸發控件(表會重畫):關框時找同一列的鈕,換字、不見了就回這一列的名字
function trAcctRowOpener(id) {
  return { isConnected: true, focus() { const q = (k) => $("tr-over").querySelector('[data-fk="' + k + ":" + id + '"]'), n = q("macct-act") || q("macct-nm") || $("tr-h"); n.focus(); } };
}
const TR_ACCT_ROW_TM = { start: "start", pause: "pause", amt: "amt", confirm: "confirm", rekey: "rekey", retest: "rekey", cont: "rekey", relogin: "rekey" };
/* 列尾(head = null)與頁首主鈕(head = 那顆鈕)共用:按下那一刻照最新的回報再判一次,跟畫面上那顆不一樣就不做 */
function trAcctAct(id, act, head) {
  const r = trReport() || {}, a = trAcctList(r, (v) => trVenueLabel(v, true)).find((x) => x.id === id), p = a && trSlot(TR, a.id);
  if (!a || !trScopeLayer(r) || (p && !trStartPending(p)) || trAcctActNow(a, !!head) !== act) { trPaint(); return; }
  const op = head || trAcctRowOpener(id);
  trAcctSaySet(TR, null, ""); trAcctSaySet(TR, a.id, "");
  const tm = (TR.env === "cloud" ? "c_" : "l_") + TR_ACCT_ROW_TM[act];
  if (!head) trackEvent("macct_row", { act: tm });
  if (act === "pause") trAcctPause(op, a);
  else if (act === "start") trAcctStart(op, a);
  else if (act === "confirm") trAcctConfirm(op, a);
  else if (act === "amt") { trSetScope(id, () => trZGo("amt")); }
  else if (act === "retest") cxRetest();
  else if (act === "cont" || act === "relogin") cxModalOpen(op, a.venue);
  else if (a.venue === HYPERLIQUID) cxHlOpen(op, a);
  else trAcctKeyOpen(op, a);
}
function trStatCell(label, value, cls, sub, tip, ccy) {
  const c = trEl("div", "stat" + (cls.hero ? " hero" : cls.half ? " half" : " wide"));
  const sl = trEl("div", "sl" + (tip ? " sl-tip" : ""));
  if (tip) sl.appendChild(trTipLabel("", label, tip)); else sl.textContent = label;
  c.appendChild(sl);
  // 四捨五入後是 0 就寫「0.00」、不帶號不上色(模擬帳戶的手續費很容易出現紅色的「-0.00」)
  // TWD 帳戶整數(同資產分頁 trTwd;設計稽核 desktop-10-08 #1),其他幣兩位
  const unit = ccy === undefined ? trUnit() : ccy, twd = unit === TR_TXF_CCY, zero = typeof value === "number" && (twd ? Math.round(value) === 0 : Math.round(value * 100) === 0);
  const s = twd ? (typeof value === "number" && isFinite(value) ? (cls.signed && !zero && value > 0 ? "+" : "") + trTwd(zero ? 0 : value) : null)
    : cls.signed ? trFmt2(zero ? 0 : value, !zero) : trFmt2(value);
  const sv = trEl("div", "sv" + (s == null ? " na" : cls.signed && !zero ? (value > 0 ? " pos" : value < 0 ? " neg" : "") : ""), s == null ? "—" : s);
  if (s != null && unit) sv.appendChild(trEl("span", "unit", unit));
  c.appendChild(sv);
  if (sub) c.appendChild(trEl("div", "sub mono", sub));
  return c;
}
// 百分比:四捨五入後是 0 就寫「0.00%」,不帶正負號(不出現「-0.00%」)
function trPct(p) { const r = Math.round(p * 100) / 100; return (r > 0 ? "+" : r < 0 ? "-" : "") + Math.abs(r).toFixed(2) + "%"; }
// 幣別不同:一種幣一段,中間一個「+」(同表底合計 trPaintSegs)
function trEquitySegs(sv, segs) {
  sv.textContent = "";
  segs.forEach((x, i) => {
    const sg = trEl("span", "sg"); if (i) sg.appendChild(trEl("span", "pl", "+"));
    sg.append(trEl("span", "n", x.ccy === TR_TXF_CCY ? trTwd(x.v) : trFmt2(x.v))); if (x.ccy) sg.appendChild(trEl("span", "unit", x.ccy));
    sv.appendChild(sg);
  });
}
// 「未實現」那格(同網頁 ovUnrealVal):數字 → 畫;null = 有這個數字但這次加不齊(有帳戶讀不到)→ 畫「—」;沒帶這一欄(這台電腦、舊 api)或不是數字 → undefined,不畫這一格。
// 數字是整台的,看著一個帳戶時不拿來講
function trOvUnreal(one) { const v = (TR.ov.curve || {}).unrealized; return !one && (v === null || (typeof v === "number" && isFinite(v))) ? v : undefined; }
function trOvStats() {
  const grid = trEl("div", "bt-stats ov-stats"), cv = TR.ov.curve || {};
  const e = trOvEquity(), one = trMulti(trReport()) && !!trScopeAcct(trReport());
  const hero = trStatCell(t("tr.ov.equity"), e.segs[0].v, { hero: true }, null, t("tr.ov.equityTip") + (trIsPaper() ? (LANG === "zh" ? "" : " ") + t("cx.perfNote") : ""), e.segs[0].ccy || null);
  if (e.excl.length) hero.querySelector(".sl").appendChild(trEl("span", "acct-excl", e.excl.length === 1 ? t("macct.eqExcl", { name: e.excl[0].name }) : t("macct.eqExclN", { n: e.excl.length })));
  if (e.segs.length > 1) trEquitySegs(hero.querySelector(".sv"), e.segs);
  grid.appendChild(hero);
  // today = null:沒有夠新的基準(app 好幾天沒開;雲端今天不到兩筆快照、或跨過資金異動)→「—」,不拿好幾天前的點冒充「當日」;讀不到也是「—」,不是 0
  const today = !one && cv.today && typeof cv.today === "object" ? cv.today : {};   // 當日損益是整台的:看著一個帳戶時不拿來講
  const dp = typeof today.pnl === "number" && isFinite(today.pnl) ? today.pnl : null;
  const pct = dp != null && typeof today.start_equity === "number" && today.start_equity > 0 ? (dp / today.start_equity) * 100 : null;
  const unreal = trOvUnreal(one);
  grid.appendChild(trStatCell(t("tr.ov.day"), dp, { signed: true, half: unreal !== undefined }, pct == null ? null : trPct(pct)));
  if (unreal !== undefined) grid.appendChild(trStatCell(t("tr.ov.unreal"), unreal, { signed: true, half: true }, null, t("tr.ov.unrealTip")));
  return grid;
}
/* 組合績效(照網頁 buildOvPerf;spec overview-perf-and-flows C 部):六格 + 「更多指標」、表面只有指標名 + 數字 + 一行副字,
   定義 / 口徑 / gating 全在 label 的 tooltip。status 由平台判(ok = 顯示數字;estimate = 有數字但樣本不足,印真數字、muted;
   accumulating = 「—」),這裡不自算樣本門檻。accumulating 帶 reason 時改口講「為什麼還沒有數字」({d} 代入該指標的定義句);
   estimate 的 reason 另一張表(同一個碼兩種意思)。reason 是平台給的字串:只認表上有的(hasOwnProperty),不認得就退回概括那句。 */
const TR_PERF_REASON = { insufficient_samples: "tr.ov.perf.reason.insufficientSamples", flow_merged: "tr.ov.perf.reason.flowMerged", zero_volatility: "tr.ov.perf.reason.zeroVolatility",
  zero_downside: "tr.ov.perf.reason.zeroDownside", zero_drawdown: "tr.ov.perf.reason.zeroDrawdown", insufficient_days: "tr.ov.perf.reason.insufficientDays" };
const TR_PERF_VOL_EST = { insufficient_samples: "tr.ov.perf.volEst.insufficientSamples", flow_merged: "tr.ov.perf.volEst.flowMerged" };
const trPerfReason = (table, r) => (typeof r === "string" && Object.prototype.hasOwnProperty.call(table, r) ? t(table[r]) : null);
// 值格式器(同網頁:正號 +、負號 U+2212、兩位小數);回 { text, cls }。ratio = 比例(整數 %、不帶號不上色;C-11)
function trPerfFmt(kind, v) {
  const pct = (x) => Math.abs(x * 100).toFixed(2) + "%";
  if (kind === "pctSigned") { const z = Math.round(v * 10000) === 0; return { text: (z ? "" : v > 0 ? "+" : "−") + pct(z ? 0 : v), cls: z ? "" : v > 0 ? "pos" : "neg" }; }
  if (kind === "pct") return { text: pct(v), cls: "" };
  if (kind === "drawdown") return Math.round(v * 10000) > 0 ? { text: "−" + pct(v), cls: "neg" } : { text: pct(0), cls: "" };   // 回撤是正比例,顯示為負;0 = 沒回撤(中性)
  if (kind === "ratio") return { text: Math.round(v * 100) + "%", cls: "" };
  if (kind === "count" || kind === "days") return { text: Math.round(v).toLocaleString("en-US"), cls: "" };
  return { text: (v < 0 ? "−" : "") + Math.abs(v).toFixed(2), cls: "" };
}
const trSp = () => (LANG === "zh" ? "" : " ");   // 兩句接起來:zh 不留空白、en 一個空白
/* 一格的內容:[名稱, metric, 定義句(met), 累積中那句 | null, 格式, 估計值句(met) | null, 副字(met) | null]。
   定義句後面接的兩句(累積報酬的「已排除 N 次」、年化那五格的「只算最近 N 天」)只在 ok 時接 */
function trPerfCellsOf(m) {
  const ddDays = m.max_drawdown && typeof m.max_drawdown.window_days === "number" ? m.max_drawdown.window_days : null;
  // 年化、波動、Sharpe、Sortino、Calmar 只涵蓋每小時視窗:比最大回撤那格的天數短才講(C-10)
  const win = (key) => (met) => { const w = met.window_days; return t(key) + (met.status === "ok" && typeof w === "number" && ddDays != null && Math.floor(w) < Math.floor(ddDays) ? trSp() + t("tr.ov.perf.window", { n: String(Math.floor(w)) }) : ""); };
  const def = (key) => () => t(key);
  const tmpl = (key, defKey) => t(key).split("{d}").join(t(defKey));
  const volEst = (met) => {
    const byReason = trPerfReason(TR_PERF_VOL_EST, met.reason); if (byReason) return byReason;
    const h = met.sample_hours; if (typeof h !== "number" || !isFinite(h) || h < 1) return null;   // 講不出樣本量就退回累積中:數字旁標「0 小時」是錯的標注
    return h < 48 ? t("tr.ov.perf.volTipEstHours", { n: String(Math.round(h)) }) : t("tr.ov.perf.volTipEstDays", { n: String(Math.floor(h / 24)) });   // 天數往下取整(168h 才升 ok,round 會講成「只有 7 天」)
  };
  const cum = (met) => t("tr.ov.perf.cumTip") + (met.status === "ok" && met.excluded_anomalies > 0 ? trSp() + t("tr.ov.perf.excluded", { n: String(met.excluded_anomalies) }) : "");
  const ddSub = (met) => (met.status === "ok" && Math.round(met.value * 10000) > 0 && met.days >= 1 ? t(met.days === 1 ? "tr.ov.perf.ddSinceOne" : "tr.ov.perf.ddSince", { n: String(met.days) }) : null);
  const winSub = (met) => (met.status === "ok" && met.days > 0 ? t("tr.ov.perf.winSub", { w: String(met.wins || 0), n: String(met.days) }) : null);
  const six = [
    [t("tr.ov.perf.cum"), m.cumulative_return, cum, tmpl("tr.ov.perf.accum", "tr.ov.perf.cumTip"), "pctSigned", null, null],
    [t("tr.ov.perf.dd"), m.max_drawdown, (met) => t("tr.ov.perf.ddTipOk", { n: String(typeof met.window_days === "number" ? met.window_days : 0) }), t("tr.ov.perf.ddTipGating"), "drawdown", null, null],
    [t("tr.ov.perf.curDd"), m.current_drawdown, def("tr.ov.perf.curDdTip"), tmpl("tr.ov.perf.accum", "tr.ov.perf.curDdTip"), "drawdown", null, ddSub],
    [t("tr.ov.perf.ann"), m.annual_return, win("tr.ov.perf.annTipOk"), t("tr.ov.perf.annTipGating"), "pctSigned", null, null],
    [t("tr.ov.perf.sharpe"), m.sharpe, win("tr.ov.perf.sharpeTipOk"), t("tr.ov.perf.sharpeTipGating"), "fixed", null, null],
    [t("tr.ov.perf.win"), m.win_day_ratio, def("tr.ov.perf.winTip"), tmpl("tr.ov.perf.reason.insufficientDays", "tr.ov.perf.winTip"), "ratio", null, winSub],
  ];
  const more = [
    [t("tr.ov.perf.vol"), m.volatility, win("tr.ov.perf.volTipOk"), t("tr.ov.perf.volTipGating"), "pct", volEst, null],
    [t("tr.ov.perf.trades"), m.trade_count, def("tr.ov.perf.tradesTip"), null, "count", null, null],
    [t("tr.ov.perf.sortino"), m.sortino, win("tr.ov.perf.sortinoTip"), tmpl("tr.ov.perf.need7", "tr.ov.perf.sortinoTip"), "fixed", null, null],
    [t("tr.ov.perf.calmar"), m.calmar, win("tr.ov.perf.calmarTip"), tmpl("tr.ov.perf.need7", "tr.ov.perf.calmarTip"), "fixed", null, null],
    [t("tr.ov.perf.longest"), m.longest_drawdown_days, def("tr.ov.perf.longestTip"), tmpl("tr.ov.perf.accum", "tr.ov.perf.longestTip"), "days", null, null],
    [t("tr.ov.perf.best"), m.best_day, def("tr.ov.perf.dayTip"), tmpl("tr.ov.perf.noPnlDay", "tr.ov.perf.dayTip"), "pctSigned", null, null],
    [t("tr.ov.perf.worst"), m.worst_day, def("tr.ov.perf.dayTip"), tmpl("tr.ov.perf.noPnlDay", "tr.ov.perf.dayTip"), "pctSigned", null, null],
  ];
  return { six, more };
}
// 一格 → { label(名稱鈕 + 氣泡), sv(數字或「資料累積中」), sub(副字或 null) }
function trPerfCell([name, met0, tipOk, tipGate, kind, tipEst, subOf]) {
  const met = met0 && typeof met0 === "object" ? met0 : {};
  const num = typeof met.value === "number" && isFinite(met.value), ok = met.status === "ok" && num;
  // estimate:有數字但樣本不足;講不出「樣本多少」的指標退回累積中(寧可不顯示,不讓數字配到錯的標注)
  const estTip = !ok && met.status === "estimate" && num && tipEst ? tipEst(met) : null;
  const reason = trPerfReason(TR_PERF_REASON, met.reason);
  const tip = ok ? tipOk(met) : estTip ? estTip : reason ? reason.split("{d}").join(tipOk(met)) : tipGate || tipOk(met);
  const sl = trEl("div", "sl sl-tip"); sl.appendChild(trTipLabel("", name, tip));
  let sv;
  if (ok || estTip) {
    const r = trPerfFmt(kind, met.value); sv = trEl("div", "sv" + (r.cls ? " " + r.cls : "") + (estTip ? " est" : ""), r.text);
    if (kind === "days") {   // 「18 天」:數字 mono、「天」sans(C-11);整句跟網頁同一對 key(單複數兩句)
      const parts = t(Math.round(met.value) === 1 ? "tr.ov.perf.daysOne" : "tr.ov.perf.days", { n: "\u0001" }).split("\u0001");
      sv.textContent = ""; if (parts[0]) sv.appendChild(trEl("span", "dunit", parts[0])); sv.append(r.text); if (parts[1]) sv.appendChild(trEl("span", "dunit", parts[1]));
    }
  } else sv = trEl("div", "sv na", t("tr.ov.perf.gating"));   // 缺值「—」,為什麼沒有數字在 tooltip
  return { sl, sv, sub: subOf ? subOf(met) : null };
}
/* 沒有績效可看時標題旁那一顆,跟標題、區間鈕同一行(trOvCurve 畫;spec empty-no-sentences §2 第 10、11 列),不打端點(C-8.1):
   未登入 =〔登入看績效〕;上傳關著 =〔開啟上傳看績效〕(開 設定 › 連結,停在那個開關) */
function trOvPerfGo(gate) {
  const b = trEl("button", "pf-act ov-hit"); b.type = "button";
  if (gate === "off") {
    b.dataset.fk = "ov-upload"; b.textContent = t("tr.ov.perf.uploadOn");
    b.addEventListener("click", () => { trackFeature("ov_perf_upload"); trOvGoUpload(); }); return b;
  }
  b.dataset.fk = "ov-login";
  // 同設定外面其他「登入 Blave」:等待中被重畫也畫成「取消等待」、按了取消同一次(signInLabel);等待中再按是取消,不記
  if (typeof signInLabel === "function") signInLabel(b, t("tr.ov.perf.login")); else b.textContent = t("tr.ov.perf.login");
  b.addEventListener("click", () => { if (typeof planLoginBusy === "undefined" || !planLoginBusy) trackFeature("ov_perf_login"); if (typeof planSignIn === "function") planSignIn(b); });
  return b;
}
function trOvPerf() {
  const frag = document.createDocumentFragment(), local = trOvLocal(), P = TR.ov.perf;
  // 平台旗標關著／還沒判出來:連標題都沒有;未登入、上傳關著、不到兩筆:標題那一行在 trOvCurve
  if (TR.ov.gate !== "on" || trOvFew(TR)) return frag;
  frag.appendChild(trSec(trEl("span", "label", t("tr.ov.perf.label")), P && local ? trOvSinceEl(P) : null));
  if (!P) { frag.appendChild(trEl("div", "pf-state", t(TR.ov.perfErr ? (local ? "tr.ov.perfUnreachLocal" : "tr.ov.perfUnreach") : "tr.loading"))); return frag; }
  const m = P.metrics || {}, cells = trPerfCellsOf(m), grid = trEl("div", "bt-stats ov-stats perf-stats");
  cells.six.forEach((c) => { const x = trPerfCell(c), cell = trEl("div", "stat"); cell.append(x.sl, x.sv, trEl("div", "sub", x.sub || "")); grid.appendChild(cell); });   // 每格都留一行副字的高度,六格才等高
  frag.appendChild(grid);
  // 更多指標:原生 details(canon overlays › Accordion);展開狀態只活在這一趟(進頁收起),每趟第一次展開記一次
  const det = trEl("details", "ov-more"), sum = trEl("summary", "", t("tr.ov.perf.more"));
  det.open = !!TR.ov.more; det.appendChild(sum);
  const mg = trEl("div", "ov-more-grid");
  cells.more.filter((c) => !(local && c[1] === m.trade_count)).forEach((c) => { const x = trPerfCell(c), it = trEl("div", "ov-mi"); it.append(x.sl, x.sv); mg.appendChild(it); });   // 這台電腦沒有交易次數(Wei 裁)
  det.appendChild(mg);
  requestAnimationFrame(() => trOvMoreSide(mg));
  det.addEventListener("toggle", () => {
    trOvMoreSide(mg);
    if (det.open === !!TR.ov.more) return;   // 重畫時帶著 open 建出來的那一下不算
    TR.ov.more = det.open; TR.sig.over = null;
    if (det.open && !TR.ov.moreSent) { TR.ov.moreSent = true; trackFeature("ov_more_open"); }
  });
  frag.appendChild(det);
  return frag;
}
/* 更多指標的泡泡往哪邊長:欄數跟著寬度自動折(auto-fill),CSS 不知道一格落在哪一欄——排好之後量,
   從格子左緣往右放不下 260 的那幾格改往左長(.tip-l),泡泡才不會被內容欄裁掉(check_shell_tip_wrap ②) */
function trOvMoreSide(mg) {
  if (!mg || !mg.isConnected || !mg.getBoundingClientRect) return;
  const right = mg.getBoundingClientRect().right;
  mg.querySelectorAll(".ov-mi").forEach((it) => { const tip = it.querySelector(".tip"), w = tip ? Math.max(260, tip.offsetWidth) : 260; it.classList.toggle("tip-l", it.getBoundingClientRect().left + w > right); });
}
// 「自 MM/DD 起算」:平台這份的起算點比本機曲線第一點晚超過 1 天才出(C-8.1);不同年寫 YYYY/MM/DD
function trOvSinceEl(P) {
  const b0 = P.baseline_ts, c = TR.ov.curve && Array.isArray(TR.ov.curve.curve) ? TR.ov.curve.curve : [];
  const first = c.reduce((a, p) => (p && typeof p.ts === "number" && p.ts < a ? p.ts : a), Infinity);
  if (typeof b0 !== "number" || !isFinite(first) || b0 - first <= 86400) return null;
  const d = new Date(b0 * 1000), ds = (d.getFullYear() !== new Date().getFullYear() ? d.getFullYear() + "/" : "") + trMD(d);
  const acts = trEl("span", "pf-acts"), btn = trEl("button", "tr-tipb ov-since"); btn.type = "button"; btn.dataset.fk = "tip:ov-since";
  const parts = t("tr.ov.perf.since", { d: "\u0001" }).split("\u0001");
  btn.append(parts[0], trEl("span", "mono", ds), parts[1] || "");
  const tip = trEl("span", "tip", t("tr.ov.perf.sinceTip")); tip.setAttribute("role", "tooltip"); tip.id = "tr-tip-" + (++trTipSeq);
  btn.setAttribute("aria-describedby", tip.id); acts.append(btn, tip); return acts;
}
// 〔開啟上傳看績效〕:開 設定 › 連結(手機查看那個開關在那一類;spec 寫隱私,開關實際不在那裡),焦點停在開關上
function trOvGoUpload() {
  if (typeof setOpen !== "function") return;
  setOpen().then(() => { if (typeof setCat === "function") setCat("connect"); const sw = $("mv-sw"); if (sw) sw.focus(); });
}
/* 平台算好的累積損益(異動點的跳變跳過、水位接續,從 0 起算):{ pts: [{ t, v }] } 或 null(這一邊沒有 / 還沒讀到 / 讀不到)。
   不再從本機曲線推算(spec A-6) */
function trPnlServerPoints() {
  const pc = TR.ov.perf && Array.isArray(TR.ov.perf.pnl_curve) ? TR.ov.perf.pnl_curve : null;
  if (!pc) return null;
  const from = trOvFrom();
  return { pts: pc.filter((p) => p && typeof p.ts === "number" && isFinite(p.ts) && p.ts >= from && typeof p.pnl === "number" && isFinite(p.pnl)).map((p) => ({ t: p.ts, v: p.pnl })).sort((a, b) => a.t - b.t) };
}
/* 圖上記號與出入金表的那一份(spec B-5.1):api 有 flows 就用它;舊 api 只有 anomalies → 偵測到的異動畫成唯讀記號(沒有表) */
function trFlRows() {
  const P = TR.ov.perf; if (!P) return null;
  if (Array.isArray(P.flows)) return P.flows;
  return (Array.isArray(P.anomalies) ? P.anomalies : []).map((a, i) => ({ id: "a:" + i, day: a.day, ts: a.ts, venue: a.venue, currency: a.currency,
    type: a.detected_as === "venue_change" ? "venue_change" : a.amount == null ? "unknown" : a.amount > 0 ? "in" : "out", source: "detected", amount: a.amount,
    mark_amount: null, mark_direction: null, adjusted: "none", pending: false, markable: false, unmarkable_reason: null, blocked_by: null, effective: false, undoable: false, stale_reason: null }));
}
// 帳號接了不只一所:記號、框、hover 帶所名,表多一欄「帳戶」(D-6.1)
function trFlMulti() {
  const P = TR.ov.perf, rows = trFlRows() || [], vs = new Set(rows.map((r) => r.venue).filter(Boolean));
  ((P && P.markable_venues) || []).forEach((v) => vs.add(v));
  return vs.size > 1;
}
/* 出入金的帳戶名(= 網頁 ovFlVenue):帳戶清單的名字;已經解除的寫「OKX（已解除）」,不佔序號 */
function trFlVenue(v) {
  if (!v) return "";
  const r = trReport(), lab = (x) => trVenueLabel(x, true), a = trAcctList(r, lab).find((x) => x.id === v);
  if (a) return a.name;
  const n = lab(trAcctVenue(v)), gone = trMulti(r) || (!!r && TR_ACCT_SCOPED_RE.test(v));
  return gone ? t("macct.gone", { name: n }) : n;
}
// 金額字(原幣、千分位、兩位;負號 U+2212):TWD 整數(同總權益)
// noUnit:表上幣別另外畫成一格小字,只借 ccy 決定小數位
// 沒有小數位的幣別(同網頁 OV_FL_ZERO_DP)
const TR_FL_ZERO_DP = ["TWD", "JPY", "KRW", "VND"];
const trFlDp = (ccy) => (TR_FL_ZERO_DP.indexOf(ccy) >= 0 ? 0 : 2);
// 輸入格的預填:照幣別小數位、不帶千分位
function trFlPlain(v, ccy) { return Number(v.toFixed(trFlDp(ccy))).toLocaleString("en-US", { maximumFractionDigits: trFlDp(ccy) }); }   // 千分位(trFlNum 照收)
function trFlMoney(v, ccy, signed, noUnit) {
  if (typeof v !== "number" || !isFinite(v)) return null;
  const dp = trFlDp(ccy), a = Math.abs(v), s = a.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  const z = Number(s.replace(/,/g, "")) === 0;
  return (signed && !z ? (v > 0 ? "+" : "−") : "") + s + (ccy && !noUnit ? "\u00a0" + ccy : "");   // 金額與幣別之間不換行(設計稽核 B5)
}
// 台北日(YYYY-MM-DD,api 已照日切算好)→ 畫面的字:框的事實句 MM/DD、表上 YYYY/MM/DD
const trFlMD = (day) => (typeof day === "string" && day.length === 10 ? day.slice(5, 7) + "/" + day.slice(8, 10) : "—");
const trFlYMD = (day) => (typeof day === "string" && day.length === 10 ? day.replace(/-/g, "/") : "—");
// 量字寬(記號鈕要先知道多寬才排得出列):一支離屏 canvas,sans 12px
let trTextCtx = null;
function trTextW(s) {
  if (!trTextCtx) { const c = document.createElement("canvas"); trTextCtx = c.getContext ? c.getContext("2d") : null; }
  if (!trTextCtx) return s.length * 12;
  trTextCtx.font = "12px " + trToken("--font-sans");
  return trTextCtx.measureText(s).width;
}
// 圖上的記號:區間內的每一列對到曲線上時間最近的那一點(這台電腦的曲線是本機檔的秒級時戳,平台是整點;C-7.1)
function trOvMarks(series) {
  const rows = trFlRows(); if (!rows || series.length < 2) return [];
  const t0 = series[0].t, t1 = series[series.length - 1].t, multi = trFlMulti();
  return rows.filter((r) => r.ts >= t0 - 3600 && r.ts <= t1 + 3600).map((r) => {
    let best = t0, bd = Infinity; series.forEach((p) => { const d = Math.abs(p.t - r.ts); if (d < bd) { bd = d; best = p.t; } });
    const label = (multi ? trFlVenue(r.venue) + " " : "") + t(trFlowMarkKey(r));
    return { id: r.id, t: best, row: r, label, solid: r.adjusted !== "none", w: Math.ceil(trTextW(label)) + 14 };   // 左右內距各 6 + 邊 1
  });
}
// hover 小卡那一列(D-6):出金 3,000,000 TWD · 手動;不是出入金 · 手動;資金跳了 …;等另一筆／沒生效接在最後
function trFlHoverLine(r, multi) {
  const pre = multi ? trFlVenue(r.venue) + " " : "", a = trFlowAmt(r), money = trFlMoney(a.v == null ? null : a.muted ? a.v : Math.abs(a.v), r.currency, a.muted);
  let s;
  if (r.adjusted === "not_flow") s = t("tr.fl.type.notFlow");
  else if (r.type === "venue_change" || r.type === "unknown" || a.v == null) s = money ? t("tr.fl.hoverJump", { amt: money }) : t("tr.fl.mk.jump");
  else s = t(trFlowMarkKey(r)) + " " + money;
  const st = trFlowStateKey(r);
  if (st) s += " · " + t(st); else if (r.adjusted !== "none") s += " · " + t("tr.fl.src.manual");
  return pre + s;
}
// 回撤圖要的點:平台算好的全歷史回撤裁到主圖的時間範圍(C-7.2 暫定:兩張圖共用主圖的範圍)。<2 點 → null(不畫)
function trOvDdPoints(series) {
  const dc = TR.ov.perf && Array.isArray(TR.ov.perf.drawdown_curve) ? TR.ov.perf.drawdown_curve : [];
  const t0 = series[0].t, t1 = series[series.length - 1].t;
  const pts = dc.filter((p) => p.ts >= t0 && p.ts <= t1).map((p) => ({ t: p.ts, v: p.drawdown }));
  return pts.length >= 2 ? pts : null;
}
// 圖下日期與 hover 的日期:視窗起訖不在同一年時日期部分帶年(C-7.2)
function trOvStamp(ts, yr) {
  if (!yr) return trStamp(ts);
  const ms = trMs(ts); if (ms == null) return "—"; const d = new Date(ms);
  return d.getFullYear() + "/" + trMD(d) + " " + tr2(d.getHours()) + ":" + tr2(d.getMinutes());
}
function trOvCurve(z) {
  const gate = TR.ov.gate, perfOn = gate === "on", all = trCurvePoints(), few = trOvFew(TR);
  /* 累積損益讀平台那條;這台電腦沒有平台那份(未登入／上傳關著／平台旗標關)時只有權益(spec A-6、C-8.1),模式鈕不出。
     不到兩筆一律畫權益,存著的 TR.ov.mode 不動 */
  const isPnl = perfOn && !few && TR.ov.mode === "pnl", srv = perfOn ? trPnlServerPoints() : null;
  const pts = isPnl ? (srv ? srv.pts : []) : all, nowPt = isPnl ? null : trOvNow(all);
  const plan = trOvPlan({ total: TR.ov.total, n: pts.length, now: !!nowPt, loaded: !!TR.ov.curve, err: !!TR.ov.curveErr, z: !!z, other: Math.max(all.length, srv ? srv.pts.length : 0) >= 2 });
  const frag = document.createDocumentFragment(); if (plan.hide) return frag;
  const sec = few ? trSec(trTipLabel("label", t("tr.ov.perf.label"), t(trOvLocal() ? "tr.ov.recTip" : "tr.ov.recTipCloud"))) : trEl("div", "pf-sec");
  if (!few && (gate === "login" || gate === "off")) sec.append(trEl("span", "label", t("tr.ov.perf.label")), trOvPerfGo(gate));
  if (perfOn && !few) {
    const modes = trEl("span", "ov-modes"); modes.setAttribute("role", "group"); modes.setAttribute("aria-label", t("tr.ov.curve"));
    [["equity", t("tr.ov.modeEquity")], ["pnl", t("tr.ov.modePnl")]].forEach((m) => {
      const b = trEl("button", "rng", m[1]); b.type = "button"; b.setAttribute("aria-pressed", TR.ov.mode === m[0] ? "true" : "false");
      b.addEventListener("click", () => { TR.ov.mode = m[0]; TR.sig.over = null; trPaintOver(); trRefocus("ov-modes", m[1]); });
      modes.appendChild(b);
    });
    sec.appendChild(modes);
  }
  const acts = trEl("span", "pf-acts ov-ranges"); acts.setAttribute("role", "group"); acts.setAttribute("aria-label", t("tr.ov.range"));
  if (!few) TR_RANGES.forEach((x) => {
    const label = x[0] || t("tr.ov.rangeAll");
    const b = trEl("button", "rng", label); b.type = "button"; b.setAttribute("aria-pressed", TR.ov.days === x[1] ? "true" : "false");
    b.addEventListener("click", () => { TR.ov.days = x[1]; TR.ov.at = 0; TR.sig.over = null; trPaintOver(); trRefocus("ov-ranges", label); });
    acts.appendChild(b);
  });
  if (!few) sec.appendChild(acts);
  frag.appendChild(sec);
  // 還沒讀過(第一次開這一頁)/ 這一輪讀不到:各說各的,都不是「沒有紀錄」
  if (plan.draw === "loading") { frag.appendChild(trEl("div", "pf-state", t("tr.loading"))); return frag; }
  if (plan.draw === "err") { frag.appendChild(trEl("div", "pf-state", t("tr.ov.curveUnreach"))); return frag; }
  // 這台電腦的口徑換過(0.0.4 只記下單錢包,之後記全帳戶):線在那裡斷開、圖下 basisNote。資金異動不再切段(權益畫整段,C-7.1)
  let cut = 0;
  all.forEach((p, i) => { if (i && p.b !== all[i - 1].b) cut = i; });
  if (isPnl && !srv) { frag.appendChild(trEl("div", "pf-state", t(TR.ov.perfErr ? (trOvLocal() ? "tr.ov.perfUnreachLocal" : "tr.ov.perfUnreach") : "tr.loading"))); return frag; }   // 平台那條讀不到就說讀不到,不本機推算
  if (plan.draw === "none") { frag.appendChild(trEl("div", "pf-state ov-none", t("tr.ov.emptyBaseline"))); return frag; }
  // 記號與回撤圖要兩筆真的紀錄才有;接到現在的那一條、單獨一點都沒有
  const line = plan.draw === "line", series = nowPt ? pts.concat(nowPt) : pts, marks = perfOn && line ? trOvMarks(series) : [], dd = perfOn && line && TR.ov.perf ? trOvDdPoints(series) : null, multi = trFlMulti();
  const yr = new Date(trMs(series[0].t)).getFullYear() !== new Date(trMs(series[series.length - 1].t)).getFullYear();
  const frame = trEl("div", "ov-frame"), canvas = trEl("canvas", "ov-canvas"), tip = trEl("div", "cv-tip"), mk = trEl("div", "ov-marks");
  const tipD = trEl("span", "d"), tipV = trEl("span", "v"); tip.append(tipD, tipV); tip.hidden = true;
  // 圖本身沒有可讀的數字:起訖值與筆數放進 label
  const first = series[0], last = series[series.length - 1];
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", t(isPnl ? "tr.ov.curveAriaPnl" : line ? "tr.ov.curveAria" : nowPt ? "tr.ov.curveAriaNow" : "tr.ov.curveAriaOne",
    { a: trWithUnit(trFmt2(first.v, isPnl)), b: trWithUnit(trFmt2(last.v, isPnl)), n: series.length, d: trOvStamp(first.t, yr) }));
  frame.append(canvas, mk);
  let ddc = null;
  if (dd) {   // 回撤圖:緊貼主圖、同一個外框、同一組時間範圍與左右內距(C-7)
    ddc = trEl("canvas", "ov-dd"); ddc.setAttribute("role", "img");
    const cd = TR.ov.perf.metrics && TR.ov.perf.metrics.current_drawdown, deep = dd.reduce((a, p) => Math.max(a, p.v), 0);
    ddc.setAttribute("aria-label", t("tr.ov.ddAria", { a: trPerfFmt("drawdown", deep).text, b: cd && typeof cd.value === "number" ? trPerfFmt("drawdown", cd.value).text : "—" }));
    frame.appendChild(ddc);
  }
  frame.appendChild(tip); frag.appendChild(frame);
  if (cut > 0 && !isPnl) frag.appendChild(trEl("div", "pf-foot", t("tr.ov.basisNote")));
  const opts = { marks, sel: TR.ov.sel, noDates: !!dd, yr };
  const draw = () => { trDrawCurve(canvas, series, isPnl, opts); if (ddc) trDrawDd(ddc, dd, TR.ov.geo, yr); };
  const full = () => { if (!canvas.isConnected) return; opts.sel = TR.ov.sel; draw(); trOvPlaceMarks(mk, marks, multi); };
  TR.ov.remark = full;
  requestAnimationFrame(full);
  const onTheme = () => { if (!canvas.isConnected) { window.removeEventListener("blave:theme", onTheme); return; } full(); };
  if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("blave:theme", onTheme);
  /* hover(設計師 spec-desktop-ov-curve-hover-2026-09-25,照網頁 ovHover;C-7):兩張圖同一條垂直線、各一顆圓點,滑鼠在任一張上都觸發。
     小卡:日期、數值、回撤、(資金異動那一點)出入金;垂直釘在圖框頂,只落在繪圖區,右邊放不下翻左。小框開著時不出(D-3.1) */
  trCvEscWire();
  // Esc 收掉之後游標還在圖上也不再出現,離開 canvas 才恢復(同 tipEsc 的 data-tip-off):不然手一抖下一個 mousemove 就把卡叫回來
  let quiet = false;
  const hide = () => {
    if (!canvas.isConnected || tip.hidden) return false;   // 圖被換掉:舊閉包不吃這一下 Esc
    tip.hidden = true; draw(); quiet = true;
    return true;
  };
  const onMove = (e) => {
    if (quiet || !TR.ov.geo || trFlPopOpen()) return;   // 還沒畫過(requestAnimationFrame 之前)/ 小框開著
    draw();   // 先重畫(清掉上一條線、幾何跟著目前尺寸)再讀 geo:canvas 剛被拉寬時第一個 mousemove 才不會畫錯位
    const g = TR.ov.geo, x = e.offsetX; let bi = -1, bd = Infinity;
    series.forEach((p, i) => { const d = Math.abs(g.xAt(p.t) - x); if (d < bd) { bd = d; bi = i; } });
    if (bi < 0) return;
    const p = series[bi], px = g.xAt(p.t), py = g.yAt(p.v), ink = trToken("--ink-3");
    const ctx = canvas.getContext("2d");
    ctx.strokeStyle = ink; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(Math.round(px) + 0.5, g.padT); ctx.lineTo(Math.round(px) + 0.5, g.padT + g.ih); ctx.stroke();
    ctx.fillStyle = trToken(isPnl ? (p.v >= 0 ? "--color-greenText" : "--color-redText") : "--color-data-1");   // 點色跟線段同色
    ctx.beginPath(); ctx.arc(px, py, 3, 0, Math.PI * 2); ctx.fill();
    // 回撤那一列:這個時間點落在回撤圖的範圍裡才出(這台電腦起算日之前留白、不出這一列)
    let ddv = null;
    if (ddc && TR.ov.ddGeo && p.t >= dd[0].t - 3600) {
      let di = 0, dbest = Infinity; dd.forEach((q, i) => { const d = Math.abs(q.t - p.t); if (d < dbest) { dbest = d; di = i; } });
      ddv = dd[di].v; const dg = TR.ov.ddGeo, dctx = ddc.getContext("2d");
      dctx.strokeStyle = ink; dctx.lineWidth = 1; dctx.beginPath(); dctx.moveTo(Math.round(px) + 0.5, dg.padT); dctx.lineTo(Math.round(px) + 0.5, dg.padT + dg.ih); dctx.stroke();
      dctx.fillStyle = trToken("--color-red"); dctx.beginPath(); dctx.arc(px, dg.yAt(ddv), 3, 0, Math.PI * 2); dctx.fill();
    }
    tipD.textContent = p.now ? t("tr.ov.now") : trOvStamp(p.t, yr); tipV.textContent = trWithUnit(trFmt2(p.v, isPnl));
    while (tip.children.length > 2) tip.removeChild(tip.lastChild);
    if (ddv != null) tip.appendChild(trEl("span", "d", t("tr.ov.ddRow", { v: trPerfFmt("drawdown", ddv).text })));
    marks.filter((m) => m.t === p.t).forEach((m) => tip.appendChild(trEl("span", "d", trFlHoverLine(m.row, multi))));
    const right = g.W - g.padR;
    tip.style.maxWidth = (right - g.padL) + "px";   // 卡不得比繪圖區寬(288 欄:貼 padL 後右緣仍會探進右軸欄)
    tip.hidden = false;   // 先顯示才量得到寬
    const tw = tip.offsetWidth;
    let left = px + 16; if (left + tw > right) left = px - 16 - tw; if (left < g.padL) left = g.padL;
    tip.style.left = left + "px";
    trCvHide = hide;
  };
  const onLeave = () => { tip.hidden = true; draw(); quiet = false; if (trCvHide === hide) trCvHide = null; };
  [canvas, ddc].filter(Boolean).forEach((c) => { c.addEventListener("mousemove", onMove); c.addEventListener("mouseleave", onLeave); });
  return frag;
}
/* 記號鈕(D-3):線的右側 4px、貼圖頂;疊到排第二列,兩列都放不下的只畫線不畫鈕(選中的那一顆一定畫)。真的 <button>,點了開小框。
   幾何每次整張重畫時重排(尺寸、主題變了跟著走);hover 只重畫 canvas、不動這些鈕 */
function trOvPlaceMarks(box, marks, multi) {
  const g = TR.ov.geo; box.textContent = ""; if (!g || !g.layout) return;
  const byId = new Map(marks.map((m) => [m.id, m]));
  g.layout.filter((x) => x.row >= 0).forEach((x) => {
    const m = byId.get(x.id); if (!m) return;
    const r = m.row, b = trEl("button", "ov-mk" + (TR.ov.sel === m.id ? " is-sel" : ""), m.label); b.type = "button"; b.dataset.fk = "mk:" + m.id; b.dataset.id = m.id;
    b.style.left = x.left + "px"; b.style.top = (2 + x.row * 24) + "px";
    b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-expanded", "false");
    const stK = trFlowStateKey(r);   // 讀屏名帶完整內容:手動／等另一筆／沒生效(D-6)
    b.setAttribute("aria-label", trFlFact(r, multi) + (stK ? " · " + t(stK) : r.adjusted !== "none" ? " · " + t("tr.fl.src.manual") : ""));
    b.addEventListener("click", () => trFlMarkClick(m.id, b));
    box.appendChild(b);
  });
  if (TR.ov.focusFk) trFlFocusBack($("tr-over"));
  if (TR.ov.focusFk && TR.ov.focusFk.keep) TR.ov.focusFk = null;
}
// 曲線讀數卡的 Esc:模組層只掛一支(曲線每次重畫都重建,掛在 trOvCurve 裡會一次漏一支)。trCvHide = 目前顯示中那張圖的收法
let trCvHide = null, trCvEscN = 0;
function trCvEscWire() {
  if (trCvEscN) return;
  trCvEscN++;
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.isComposing && e.keyCode !== 229 && trCvHide && trCvHide()) { e.preventDefault(); e.stopPropagation(); } }, true);   // 同 trHistTipBox:先收讀數卡、不往下傳
}
// 重畫之後把焦點放回同一顆鈕(整段是重建的,不放回去焦點會掉到 BODY)
function trRefocus(groupCls, label) {
  const g = $("tr-over").querySelector("." + groupCls); if (!g) return;
  const b = [...g.querySelectorAll("button")].find((x) => x.textContent === label); if (b) b.focus();
}
function trToken(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
/* 縱軸範圍。權益:最少是最新權益的 1%,以資料中間點為中心往上下展開;資料本身比 1% 寬就照資料(QA 0159 R4-4;spec p3-0160 §8)——
   10 萬 USDT 上 0.7 的雜訊應該畫成近乎平線。損益照舊含 0 */
const TR_CURVE_MIN_FRAC = 0.01;
function trCurveRange(vs, isPnl) {
  let lo = Infinity, hi = -Infinity;
  vs.forEach((v) => { lo = Math.min(lo, v); hi = Math.max(hi, v); });
  if (isPnl) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  else { const need = Math.abs(vs[vs.length - 1]) * TR_CURVE_MIN_FRAC; if (hi - lo < need) { const mid = (hi + lo) / 2; lo = mid - need / 2; hi = mid + need / 2; } }
  if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
  return [lo, hi];
}
/* o = { marks: [{ id, t, w, solid }], sel, noDates, yr }:資金異動記號(垂直 1px --chart-cutoff;虛線 3／3 = 系統猜的、實線 = 你標的;C-7.1、D-6)
   與記號鈕排列(trOvMarkLayout);最後一點是現在(p.now)時右下角寫「現在」、終點畫圓點,只有一點時畫那顆圓點、右下角不寫;有記號時繪圖區上緣讓出鈕列(列數 × 24 + 4,D-3)。有回撤圖時日期寫在回撤圖底下、主圖下緣收到 8(C-7) */
function trDrawCurve(canvas, pts, isPnl, o) {
  o = o || {};
  const W = canvas.clientWidth, H = canvas.clientHeight; if (!W || !H) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  const ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr);
  let [lo, hi] = trCurveRange(pts.map((p) => p.v), isPnl);
  const span = hi - lo; lo -= span * 0.08; hi += span * 0.08;
  ctx.font = "12px " + trToken("--font-mono");   // 字全是數字與時間:canon canvas 字 12px、數字讀 --font-mono;先設字級再量字
  const ticks = [0, 1, 2, 3].map((i) => lo + ((hi - lo) * i) / 3), labels = ticks.map((v) => trFmt2(v, isPnl) || "");
  // 右軸欄寬 = 最寬刻度字 + 8,下限 72、上限四成寬(同 report-wf.js 量字的做法)
  const labelW = labels.reduce((m, s) => Math.max(m, ctx.measureText(s).width), 0);
  const padL = 8, padR = Math.min(Math.max(72, Math.ceil(labelW) + 8), Math.floor(W * 0.4)), padB = o.noDates ? 8 : 22;
  const t0 = pts[0].t, t1 = pts[pts.length - 1].t || t0 + 1;
  const xAt = (tt) => padL + ((tt - t0) / Math.max(1, t1 - t0)) * (W - padL - padR);
  const marks = o.marks || [], layout = trOvMarkLayout(marks.map((m) => ({ id: m.id, x: xAt(m.t), w: m.w })), W, o.sel);
  const rowsUsed = layout.reduce((a, x) => Math.max(a, x.row + 1), 0), padT = marks.length ? Math.max(1, rowsUsed) * 24 + 4 : 12;
  const yAt = (v) => padT + (1 - (v - lo) / (hi - lo)) * (H - padT - padB);
  TR.ov.geo = { xAt, yAt, padL, padR, padT, ih: H - padT - padB, W, t0, t1, layout };   // hover 疊圖、小卡定位、回撤圖對齊、記號鈕用
  ctx.fillStyle = trToken("--ink-3"); ctx.strokeStyle = trToken("--border-hairline"); ctx.lineWidth = 1;
  for (let i = 0; i <= 3; i++) {
    const y = Math.round(yAt(ticks[i])) + 0.5;
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(labels[i], W - padR + 6, y + 4);   // +4 ≈ 12px 數字字高的一半:字的中線對格線
  }
  if (!o.noDates) {
    ctx.fillText(trOvStamp(t0, o.yr), padL, H - 6);
    const live = pts[pts.length - 1].now === true, endLabel = live ? t("tr.ov.now") : pts.length > 1 ? trOvStamp(t1, o.yr) : "";
    if (live) ctx.font = "12px " + trToken("--font-sans");   // 漢字不進 mono
    if (endLabel) ctx.fillText(endLabel, W - padR - ctx.measureText(endLabel).width, H - 6);
  }
  const cutC = trToken("--chart-cutoff");
  marks.forEach((m) => {
    const x = Math.round(xAt(m.t)) + 0.5;
    ctx.save(); ctx.strokeStyle = cutC; ctx.lineWidth = 1; ctx.setLineDash(m.solid ? [] : [3, 3]);
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, padT + (H - padT - padB)); ctx.stroke(); ctx.restore();
  });
  ctx.lineWidth = 1.5; ctx.lineJoin = "round"; ctx.lineCap = "round";
  const end = pts[pts.length - 1], dot = (c) => { if (!end.now && pts.length > 1) return; ctx.fillStyle = c; ctx.beginPath(); ctx.arc(xAt(end.t), yAt(end.v), 3, 0, Math.PI * 2); ctx.fill(); };
  // Blave 沒開著的時段直接連起來(Wei 09-22):不斷線、沒有孤立點;圖下也不另外講(Wei 0.1.8:這不用寫)
  if (!isPnl) {
    // 權益:一條線,主資料序列色(同雲端;賺賠訊號歸 PnL 條的數字)
    ctx.strokeStyle = trToken("--color-data-1");
    ctx.beginPath(); pts.forEach((p, i) => (i && p.b === pts[i - 1].b ? ctx.lineTo(xAt(p.t), yAt(p.v)) : ctx.moveTo(xAt(p.t), yAt(p.v)))); ctx.stroke();
    dot(trToken("--color-data-1"));
    return;
  }
  /* 累積損益:照雲端工作頁 workspace.html drawOvPnl——0 是水位線(虛線、比格線亮一階 --color-greyMedium),
     線逐段依 0 上下取 --color-greenText / --color-redText,跨過 0 的那一段在交越點切開。不鋪面積(雲端也沒有) */
  const zy = Math.round(yAt(0)) + 0.5;
  ctx.save(); ctx.setLineDash([3, 4]); ctx.strokeStyle = trToken("--color-greyMedium");
  ctx.beginPath(); ctx.moveTo(padL, zy); ctx.lineTo(W - padR, zy); ctx.stroke(); ctx.restore();
  const G = trToken("--color-greenText"), Rd = trToken("--color-redText");
  trPnlSegments(pts).forEach((sg) => {
    ctx.strokeStyle = sg.pos ? G : Rd; ctx.beginPath();
    ctx.moveTo(xAt(sg.t0), sg.v0 === 0 && sg.cut0 ? zy : yAt(sg.v0)); ctx.lineTo(xAt(sg.t1), sg.v1 === 0 && sg.cut1 ? zy : yAt(sg.v1)); ctx.stroke();
  });
  dot(end.v >= 0 ? G : Rd);
}
/* 回撤圖(C-7):外觀 96 = 名稱列 22 + 繪圖區 52 + 日期列 22;時間範圍與左右內距照主圖(g = 主圖的 geo)。Y:0 在上、往下是跌幅,
   格線兩條(0 與範圍內最深處),右側標 0.00% 與 −x.xx%;線 1.5px --color-red,線到 0 之間填紅 12%(＝熱圖第一階,疊在所在面上)。
   日期標籤只寫在這裡(主圖不寫) */
function trDrawDd(canvas, dd, g, yr) {
  const W = canvas.clientWidth, H = canvas.clientHeight; if (!W || !H || !g) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  const ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr);
  const padT = 22, ih = H - padT - 22, deep = dd.reduce((a, p) => Math.max(a, p.v), 0);
  const yAt = (v) => padT + (deep > 0 ? (v / deep) * ih : 0);
  TR.ov.ddGeo = { yAt, padT, ih };
  ctx.font = "12px " + trToken("--font-mono");
  ctx.fillStyle = trToken("--ink-3"); ctx.strokeStyle = trToken("--border-hairline"); ctx.lineWidth = 1;
  [[0, "0.00%"], [deep, deep > 0 ? trPerfFmt("drawdown", deep).text : null]].forEach(([v, s], i) => {
    const y = Math.round(i ? padT + ih : padT) + 0.5;
    ctx.beginPath(); ctx.moveTo(g.padL, y); ctx.lineTo(W - g.padR, y); ctx.stroke();
    if (s) ctx.fillText(s, W - g.padR + 6, y + 4);
  });
  const e0 = trOvStamp(g.t0, yr), e1 = trOvStamp(g.t1, yr);
  ctx.fillText(e0, g.padL, H - 6); ctx.fillText(e1, W - g.padR - ctx.measureText(e1).width, H - 6);
  ctx.font = "12px " + trToken("--font-sans");   // 「回撤」是漢字:不進 mono
  ctx.fillText(t("tr.ov.dd"), g.padL, padT - 6);
  const red = trToken("--color-red");
  ctx.beginPath(); ctx.moveTo(g.xAt(dd[0].t), padT); dd.forEach((p) => ctx.lineTo(g.xAt(p.t), yAt(p.v))); ctx.lineTo(g.xAt(dd[dd.length - 1].t), padT); ctx.closePath();
  ctx.save(); ctx.globalAlpha = 0.12; ctx.fillStyle = red; ctx.fill(); ctx.restore();
  ctx.strokeStyle = red; ctx.lineWidth = 1.5; ctx.lineJoin = "round"; ctx.lineCap = "round";
  ctx.beginPath(); dd.forEach((p, i) => (i ? ctx.lineTo(g.xAt(p.t), yAt(p.v)) : ctx.moveTo(g.xAt(p.t), yAt(p.v)))); ctx.stroke();
}
/* 月報酬(C-6):列＝年(新的在下)、欄＝1–12 月 + 全年;色階照報告熱圖 8 階,字一律 --ink。三種空格:還沒開始／還沒到 = 留白(該欄表頭退色)、
   期間內沒資料 = 「—」、四捨五入後是 0 = 0.00% 不上色。一個月都沒有就整塊不出(連區標題)。載入後捲到最右(先露出最近的月份) */
function trOvMonthly() {
  const frag = document.createDocumentFragment(), P = TR.ov.perf;
  if (TR.ov.gate !== "on" || !P || trOvFew(TR)) return frag;
  const now = new Date(), grid = trOvMonthGrid(P.monthly_returns, P.yearly_returns, { y: now.getUTCFullYear(), m: now.getUTCMonth() + 1 });
  if (!grid) return frag;
  frag.appendChild(trSec(trTipLabel("label", t("tr.ov.mon"), t("tr.ov.monTip"))));
  const wrap = trEl("div", "ov-mon-wrap"), tb = trEl("div", "ov-mon"); tb.setAttribute("role", "table"); tb.setAttribute("aria-label", t("tr.ov.mon"));
  const head = trEl("div", "ov-mon-row"); head.setAttribute("role", "row");
  const corner = trEl("div", "ov-mon-y"); corner.setAttribute("role", "columnheader"); head.appendChild(corner);
  grid.dim.forEach((d, i) => { const h = trEl("div", "ov-mon-h mono" + (d ? " dim" : ""), String(i + 1)); h.setAttribute("role", "columnheader"); head.appendChild(h); });
  const hy = trEl("div", "ov-mon-h", t("tr.ov.monYear")); hy.setAttribute("role", "columnheader"); head.appendChild(hy);
  tb.appendChild(head);
  grid.years.forEach((yr) => {
    const row = trEl("div", "ov-mon-row"); row.setAttribute("role", "row");
    const yc = trEl("div", "ov-mon-y mono", String(yr.year)); yc.setAttribute("role", "rowheader"); row.appendChild(yc);
    yr.cells.forEach((c) => {
      const cell = trEl("div", "ov-mon-c" + (c.kind === "val" ? " v" + (trOvMonCls(c.v) ? " " + trOvMonCls(c.v) : "") : " " + c.kind), c.kind === "val" ? trOvMonFmt(c.v) : c.kind === "gap" ? "—" : "");
      cell.setAttribute("role", "cell");
      if (c.kind === "blank") cell.setAttribute("aria-hidden", "true");
      else cell.setAttribute("aria-label", t("tr.ov.monAria", { y: String(yr.year), m: String(c.m), v: c.kind === "val" ? trOvMonFmt(c.v) : "—" }));
      row.appendChild(cell);
    });
    const tot = trEl("div", "ov-mon-c ov-mon-t" + (yr.total != null && trOvMonCls(yr.total) ? " " + trOvMonCls(yr.total) : yr.total == null ? " gap" : ""), yr.total != null ? trOvMonFmt(yr.total) : "—");
    tot.setAttribute("role", "cell"); tot.setAttribute("aria-label", t("tr.ov.monAriaYear", { y: String(yr.year), v: yr.total != null ? trOvMonFmt(yr.total) : "—" }));
    row.appendChild(tot); tb.appendChild(row);
  });
  wrap.appendChild(tb); frag.appendChild(wrap);
  /* 捲動位置:最近一個有值的月份那一格右緣對到可視範圍右緣;捲到最右時它本來就看得到(不被釘住的年份欄蓋住)就照舊捲到最右
     (設計稽核 overview-024 B2:一月時「捲到最右」會把當月那格捲到年份欄後面) */
  requestAnimationFrame(() => {
    const max = wrap.scrollWidth - wrap.clientWidth, last = [...wrap.querySelectorAll(".ov-mon-c.v")].pop(), yc = wrap.querySelector(".ov-mon-y");
    if (!last) { wrap.scrollLeft = max; return; }
    const pin = yc ? yc.offsetWidth : 0, target = last.offsetLeft + last.offsetWidth - wrap.clientWidth;
    wrap.scrollLeft = last.offsetLeft - max >= pin ? max : Math.max(0, Math.min(max, target));
  });
  return frag;
}

/* ── 出入金表與手動調整(spec overview-perf-and-flows B、D 部)─────────────────────────
   一張表(預設收起成一行,原生 details)+ 圖上可點的記號 + 一個貼著觸發點的小框(canon overlays › 貼著控件的小確認框,帶一個輸入格的變體;
   同每日損益頁「標記出入金」)。圖與表用 flows[].id 對應;寫入走 envApi flowSend(主行程直打 api,不經指令佇列)。
   未登入、上傳關著、平台旗標關著的這台電腦沒有這個功能(那三態沒有績效區)。 */
function trOvFlows() {
  const frag = document.createDocumentFragment(), P = TR.ov.perf;
  if (TR.ov.gate !== "on" || !P || !Array.isArray(P.flows)) return frag;   // 讀不到、載入中、舊 api:整塊不出(D-3.1)
  const rows = P.flows.slice().sort((a, b) => b.ts - a.ts || (a.id < b.id ? -1 : 1)), venues = Array.isArray(P.markable_venues) ? P.markable_venues : [];
  if (!rows.length && (!venues.length || trOvFew(TR))) return frag;   // 沒有任何一筆,又不能標或紀錄還不到兩筆:整塊不出
  const multi = trFlMulti(), box = trEl("div", "ov-fl");
  if (venues.length) {   // 「新增」在 details 前面(DOM 先到它)、排版放右邊;收起時也按得到
    const add = trEl("button", "pf-act ov-fl-add ov-hit", t("tr.fl.add")); add.type = "button"; add.dataset.fk = "fl-add";
    add.setAttribute("aria-label", t("tr.fl.addAria")); add.setAttribute("aria-haspopup", "dialog"); add.setAttribute("aria-expanded", "false");
    add.addEventListener("click", () => trFlPop(null, add)); box.appendChild(add);
  }
  if (!rows.length) { box.appendChild(trEl("span", "ov-fl-empty", t("tr.fl.title"))); frag.appendChild(box); return frag; }
  const det = trEl("details", "ov-fl-det"), sum = trEl("summary", "");
  const totals = trFlowTotals(rows), money = totals.length === 1 ? trFlMoney(totals[0].v, totals[0].ccy, true) : null;
  sum.append(trEl("span", "ov-fl-t", t("tr.fl.title")), " ");
  // 摘要 = 筆數(單複數兩句)+ 只有一種幣別時接「 · 淨入金」(同網頁 ovFlCount／ovFlCountOne／ovFlNet;多幣別只寫筆數)
  const meta = trEl("span", "ov-fl-sum"), mono = (tpl, vals) => tpl.split(/([\u0001\u0002])/).forEach((p) => meta.append(p === "\u0001" || p === "\u0002" ? trEl("span", "mono", vals[p]) : p));
  mono(t(rows.length === 1 ? "tr.fl.countOne" : "tr.fl.count", { n: "\u0001" }), { "\u0001": String(rows.length) });
  if (money) { meta.append(" · "); mono(t("tr.fl.net", { amt: "\u0002" }), { "\u0002": money }); }
  sum.appendChild(meta); det.appendChild(sum); det.open = !!TR.ov.flOpen;
  det.addEventListener("toggle", () => {
    if (det.open === !!TR.ov.flOpen) return;   // 點記號替他展開的那一下(先記了 flOpen)、重畫帶 open 建出來的,都不算
    TR.ov.flOpen = det.open; TR.sig.over = null;
    if (det.open) trackFeature("ov_flow_open");
  });
  const editable = rows.some((r) => r.markable || r.undoable);
  const tbl = trEl("table", "ov-fl-tbl" + (multi ? " is-multi" : "")), thead = trEl("thead"), hr = trEl("tr");
  const th = (node, cls) => { const c = trEl("th", cls || ""); c.scope = "col"; if (typeof node === "string") c.textContent = node; else c.appendChild(node); hr.appendChild(c); };
  th(trTipLabel("", t("tr.fl.col.day"), t("tr.fl.dayTip")));
  if (multi) th(t("tr.fl.col.acct"));
  th(t("tr.fl.col.type")); th(t("tr.fl.col.amt"), "num"); th(t("tr.fl.col.src"));
  if (editable) th(trEl("span", "sr-only", t("tr.fl.edit")));
  thead.appendChild(hr); tbl.appendChild(thead);
  const tbody = trEl("tbody");
  rows.forEach((r) => {
    const tr = trEl("tr", TR.ov.sel === r.id ? "is-sel" : ""); tr.dataset.id = r.id;
    const a = trFlowAmt(r), st = trFlowStateKey(r);
    const dc = trEl("td", "day"), db = trEl("button", "ov-fl-day mono", trFlYMD(r.day)); db.type = "button"; db.dataset.fk = "fd:" + r.id;
    db.setAttribute("aria-pressed", TR.ov.sel === r.id ? "true" : "false"); db.setAttribute("aria-label", t("tr.fl.dayPick", { d: trFlYMD(r.day) }));
    db.addEventListener("click", () => trFlPick(r.id)); dc.appendChild(db); tr.appendChild(dc);
    const acct = multi ? trFlVenue(r.venue) : "";
    if (multi) { const ac = trEl("td", "acct", acct); ac.title = acct; tr.appendChild(ac); }
    tr.appendChild(trEl("td", "type", t(trFlowTypeKey(r))));
    const am = trEl("td", "num amt" + (a.muted ? " muted" : ""));
    const ms = trFlMoney(a.v, r.currency, true, true); am.append(ms == null ? "—" : ms); if (ms != null && r.currency) am.appendChild(trEl("span", "ccy", r.currency));
    tr.appendChild(am);
    const sc = trEl("td", "src", t(trFlowSrcKey(r)) + (st ? " · " + t(st) : "")); sc.title = (multi ? acct + " · " : "") + sc.textContent; if (multi) sc.dataset.acct = acct;   // 窄版併成「帳戶 · 來源」
    tr.appendChild(sc);
    if (editable) {
      const ec = trEl("td", "ed");
      if (r.markable || r.undoable) {
        const eb = trEl("button", "ov-fl-edit", t("tr.fl.edit")); eb.type = "button"; eb.dataset.fk = "fe:" + r.id;
        eb.setAttribute("aria-label", t("tr.fl.editAria", { d: trFlYMD(r.day), t: t(trFlowTypeKey(r)) }));
        eb.setAttribute("aria-haspopup", "dialog"); eb.setAttribute("aria-expanded", "false");
        eb.addEventListener("click", () => { trFlSelect(r.id); trFlPop(r, eb); });
        ec.appendChild(eb);
      }
      tr.appendChild(ec);
    }
    tr.addEventListener("click", (e) => { if (!e.target.closest("button")) trFlPick(r.id); });   // 整列的滑鼠點擊是加值,鍵盤走日期鈕
    tbody.appendChild(tr);
  });
  tbl.appendChild(tbody);
  if (totals.length) {
    const tf = trEl("tfoot");
    totals.forEach((x, i) => {
      const tr = trEl("tr", i ? "" : "first"), span = (multi ? 3 : 2);
      const lc = trEl("td", "sum", i ? "" : t("tr.fl.total", { d: trFlYMD(P.since) })); lc.colSpan = span; tr.appendChild(lc);   // 多幣別:起日只寫第一列(同網頁)
      const am = trEl("td", "num amt"); am.append(trFlMoney(x.v, x.ccy, true, true)); am.appendChild(trEl("span", "ccy", x.ccy)); tr.appendChild(am);
      const rest = trEl("td", "rest"); rest.colSpan = editable ? 2 : 1; tr.appendChild(rest);
      tf.appendChild(tr);
    });
    tbl.appendChild(tf);
  }
  det.appendChild(tbl); box.appendChild(det); frag.appendChild(box);
  return frag;
}
// 選中一筆(圖與表同時標出;同一時間只選一筆)。只動 DOM 的 class,不重畫(小框可能正要開)
function trFlSelect(id) {
  TR.ov.sel = id;
  const box = $("tr-over"); if (!box) return;
  box.querySelectorAll(".ov-fl-tbl tbody tr").forEach((tr) => { const on = tr.dataset.id === id; tr.classList.toggle("is-sel", on); const d = tr.querySelector(".ov-fl-day"); if (d) d.setAttribute("aria-pressed", on ? "true" : "false"); });
  box.querySelectorAll(".ov-mk").forEach((b) => b.classList.toggle("is-sel", b.dataset.id === id));
  if (id && !box.querySelector('.ov-mk[data-id="' + id + '"]') && TR.ov.remark) TR.ov.remark();   // 放不下沒畫的那一顆:選中了一定畫
}
// 點表上一列(或日期鈕):那一列選中、圖上那顆變選中;圖不在畫面裡才捲回來(上方留 72)。再點一次取消、不捲(D-3.1)
function trFlPick(id) {
  if (trFlPopOpen()) trFlPopClose(true, true);   // 框開著時點列:收框、照常選取(不重畫,按下去的這顆還在)
  if (TR.ov.sel === id) { trFlSelect(null); return; }
  trFlSelect(id); trackFeature("ov_flow_pick");
  const fr = $("tr-over") && $("tr-over").querySelector(".ov-frame"); if (!fr || !fr.getBoundingClientRect) return;
  const rc = fr.getBoundingClientRect(), vh = window.innerHeight || 0;
  if (rc.top < 0 || rc.bottom > vh) {
    const sc = fr.closest(".pf") || document.scrollingElement, red = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (sc && sc.scrollBy) sc.scrollBy({ top: rc.top - 72, behavior: red ? "auto" : "smooth" });
  }
}
// 點圖上的記號:只開小框、畫面不捲;表在下面自己展開、那一列標好(這次展開不記 ov_flow_open)
function trFlMarkClick(id, btn) {
  const row = (trFlRows() || []).find((r) => r.id === id); if (!row) return;
  trFlSelect(id);
  if (!TR.ov.flOpen) { TR.ov.flOpen = true; const det = $("tr-over").querySelector(".ov-fl-det"); if (det) det.open = true; }
  trFlPop(row, btn);
}
// 存完或關框後把焦點放回開框的那個控件(重畫後找 data-fk;那一筆不見了就回「新增」)。markers 是 rAF 才放,放好時會再叫一次。
// final = 用戶自己存完或關框:捲過去,看得到焦點停在哪;自動重畫只還焦點、不捲
function trFlFocusBack(box) {
  const f = TR.ov.focusFk; if (!f || !box) return;
  const el = box.querySelector('[data-fk="' + f.fk + '"]') || (f.final ? box.querySelector('[data-fk="fl-add"]') || box.querySelector(".ov-fl-det summary") : null);
  if (el) { el.focus({ preventScroll: !f.final }); TR.ov.focusFk = null; }
}

/* 小框(D-4、D-5):一次只開一個;position: fixed,開在觸發控件下方 10、左緣對齊,右邊放不下往左收到內容欄右緣 12,下方放不下翻上方。
   Tab 困在框內、Esc 或點框外關閉(框裡的 tooltip 開著時 app.js 的 tipEsc 先收它)、焦點回觸發控件 */
let trFlPopSt = null;
// 存成功才記(名字寫字面:check_shell_telemetry 逐一認送出點);不帶金額、日期、帳戶
const TR_FL_TRACK = {
  mark: () => { trackFeature("ov_flow_mark"); },
  none: () => { trackFeature("ov_flow_none"); },
  add: () => { trackFeature("ov_flow_add"); },
  undo: () => { trackFeature("ov_flow_undo"); },
};
function trFlPopOpen() { return !!(trFlPopSt && trFlPopSt.el.isConnected); }
// keepFocus:焦點由呼叫端處理(存成功後等重讀、換開另一個框);noPaint:換開另一個框時不重畫(新的觸發控件會被換掉)
function trFlPopClose(keepFocus, noPaint) {
  const st = trFlPopSt; if (!st) return;
  trFlPopSt = null; st.el.remove(); document.removeEventListener("mousedown", st.outside, true); document.removeEventListener("scroll", st.scroll, true);
  if (st.anchor && st.anchor.setAttribute) st.anchor.setAttribute("aria-expanded", "false");
  if (!keepFocus) st.S.ov.focusFk = { fk: st.fk, final: true };
  if (!noPaint && TR === st.S) trPaintOver();
  if (!keepFocus && st.S.ov.focusFk && st.anchor && st.anchor.isConnected) { st.anchor.focus(); st.S.ov.focusFk = null; }
}
// 小框開著時換了人或換了主機:收掉;沒在存的回 { own, title } 給 trOwnedDrop 講一句
function trFlOwnedDrop(S) {
  const st = trFlPopSt; if (!st || st.S !== S || st.own === trOwnerEp(S)) return null;
  trFlPopClose(true, true); return st.busy ? null : { own: st.own, title: st.title };
}
function trFlPlace(el, anchor) {
  const r = anchor.getBoundingClientRect(), over = $("tr-over"), col = over ? over.getBoundingClientRect() : { right: window.innerWidth };
  const w = el.offsetWidth, h = el.offsetHeight, vv = window.visualViewport, vh = vv ? vv.height : window.innerHeight;
  let left = r.left; if (left + w > col.right - 12) left = Math.max(12, col.right - 12 - w);
  let top = r.bottom + 10; if (top + h > vh - 8 && r.top - 10 - h >= 8) top = r.top - 10 - h;
  el.style.left = Math.round(left) + "px"; el.style.top = Math.round(top) + "px";
}
/* 框裡與讀屏名的事實句:多所時帶所名(D-5.1)。zh 接在日期後面(「11/24 統一期貨 資金跳了 …」);
   en 放句首接冒號(「Capital Futures: Funds jumped … on 10/19」,設計稽核 overview-024 §5)。build(d) = 用日期組出那一句 */
function trFlSay(r, multi, build) {
  const md = trFlMD(r.day);
  if (!multi) return build(md);
  return LANG === "zh" ? build(md + " " + trFlVenue(r.venue)) : trFlVenue(r.venue) + ": " + build(md);
}
// 唯讀與沒生效的原因句;other_venue 寫出擋住它的那一所
function trFlWhy(r) {
  if (!trHas(TR_FLOW_WHY, r.unmarkable_reason)) return null;
  return t(TR_FLOW_WHY[r.unmarkable_reason], { venue: trFlVenue(r.blocked_by) });
}
function trFlErrText(code, add, blockedBy) { return t(trFlowErrKey(code, add), { venue: trFlVenue(blockedBy) }); }
// 事實句(記號鈕的讀屏名、唯讀框):入金／出金 + 金額;不是出入金照標的;連接或解除連接、算不出金額的寫「資金異動」(同網頁 ovFlFactIn／Out／Move)
function trFlFact(r, multi) {
  const a = trFlowAmt(r), k = trFlowMarkKey(r);
  if (r.adjusted === "not_flow") return trFlSay(r, multi, (d) => d + " " + t(TR_FLOW_TYPE.not_flow));   // 同網頁讀屏名「11/28 不是出入金」
  if (k === "tr.fl.mk.jump" || a.v == null) return trFlSay(r, multi, (d) => t("tr.fl.factJump", { d }));
  return trFlSay(r, multi, (d) => t(k === TR_FLOW_TYPE.in ? "tr.fl.factIn" : "tr.fl.factOut", { d, amt: trFlMoney(Math.abs(a.v), r.currency) }));
}
function trFlPop(row, anchor) {
  if (trFlPopSt && trFlPopSt.anchor === anchor) { trFlPopClose(false); return; }   // 開著時再點同一顆 = 關框
  if (trFlPopSt) trFlPopClose(true, true);
  const S = TR, P = S.ov.perf || {}, multi = trFlMulti(), kind = row ? trFlowPopKind(row) : "add";
  const el = trEl("div", "ov-pop"); el.setAttribute("role", "dialog");
  const fk = anchor.dataset.fk || "";
  const st = trFlPopSt = { el, anchor, fk, S, own: trOwnerEp(S), title: t("tr.fl.title"), busy: false, outside: null };
  const errEl = trEl("p", "ov-pop-err"); errEl.setAttribute("role", "alert");
  const btn = (txt, cls, on) => { const b = trEl("button", cls, txt); b.type = "button"; b.addEventListener("click", on); return b; };
  const close = () => trFlPopClose(false);
  const fact = (txt) => el.appendChild(trEl("p", "ov-pop-fact", txt));
  const note = (txt) => { if (txt) el.appendChild(trEl("p", "ov-pop-note", txt)); };
  const execs = [];
  const save = async (op, body, track, isAdd) => {
    if (st.busy) return;
    st.busy = true; el.setAttribute("aria-busy", "true"); execs.forEach((b) => { b.disabled = true; }); errEl.textContent = "";
    let res = null;
    try { res = await S.api.flowSend(op, { ...body, since: trOvSince(S) }, st.own); } catch (_) { res = null; }
    const open = trFlPopSt === st;   // 存檔中按了取消／Esc:寫入照樣可能成功
    if (res && res.code === "OWNER_CHANGED") { if (open) trFlPopClose(true, true); trOwnerLost(S, st.own, { title: st.title }); return; }
    if (res && res.ok) {   // 成功就記、就重讀,不管框還在不在(稽核 P2-2);框已經關了就不搶焦點
      track();
      if (open) { S.ov.focusFk = { fk, final: false }; trFlPopClose(true); }
      S.ov.at = Date.now(); S.sig.over = null;
      // 不用等重算:後端是現算的。記號鈕是重畫後下一格才放,等它放好再退回「新增」
      trLoadCurve().then(() => requestAnimationFrame(() => requestAnimationFrame(() => { if (open && S.ov.focusFk) { S.ov.focusFk.final = true; trFlFocusBack($("tr-over")); } })));
      return;
    }
    if (!open) return;
    st.busy = false; el.removeAttribute("aria-busy");
    execs.forEach((b) => { b.disabled = b.dataset.need === "1" && !b.dataset.ok; });
    errEl.textContent = trFlErrText(res && res.code, isAdd, res && res.blocked_by);
  };
  if (kind === "edit") {   // 偵測到、還沒標:事實 + 金額(預設＝整個跳變、全選)+ 當天損益即時算 + 標成出金／入金、取消 + 不是出入金
    const inn = row.amount > 0, label = t(inn ? "tr.fl.amtIn" : "tr.fl.amtOut");
    const jumpS = trFlSay(row, multi, (d) => t("tr.fl.jump", { d, amt: trFlMoney(row.amount, row.currency, true) }));
    el.setAttribute("aria-label", jumpS); fact(jumpS);
    const f = trEl("label", "ov-pop-f"), lab = trEl("span", "ov-pop-l", label), w = trEl("span", "ov-pop-in"), inp = trEl("input", "mono");
    inp.type = "text"; inp.inputMode = "decimal"; inp.autocomplete = "off"; inp.value = trFlPlain(Math.abs(row.amount), row.currency);   // 照幣別小數位、不帶千分位(不出 2801313.4199999)
    w.append(inp, trEl("span", "u", row.currency || "")); f.append(lab, w); el.appendChild(f);
    const pv = trEl("p", "ov-pop-pv"), pvv = trEl("span", "mono"); pv.setAttribute("aria-live", "polite"); pv.append(trEl("span", "", t("tr.fl.pv")), pvv); el.appendChild(pv);
    el.appendChild(errEl);
    const go = btn(t(inn ? "tr.fl.doIn" : "tr.fl.doOut"), "ov-pop-go", () => { const b = trFlMarkBody(row, "flow", inp.value); if (b) save("mark", b, TR_FL_TRACK.mark, false); });
    go.dataset.need = "1"; execs.push(go);
    const upd = () => { const v = trFlNum(inp.value); go.disabled = !v || st.busy; if (v) go.dataset.ok = "1"; else delete go.dataset.ok;
      const day = v ? row.amount - (inn ? v : -v) : null, s = day == null ? null : trFlMoney(day, row.currency, true);
      const zero = day == null || Math.abs(day) < (row.currency === "TWD" ? 0.5 : 0.005);   // 0 不上色(同 trFlMoney 的取整)
      pvv.textContent = s == null ? "—" : s; pvv.className = "mono" + (zero ? "" : day > 0 ? " pos" : " neg"); };
    inp.addEventListener("input", upd); inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); if (!go.disabled) go.click(); } });
    upd();
    const acts = trEl("div", "ov-pop-acts"); acts.append(go, btn(t("tr.fl.cancel"), "ov-pop-ol", close)); el.appendChild(acts);
    const nf = btn(t("tr.fl.notFlowBtn"), "ov-pop-ol ov-pop-wide", () => save("mark", trFlMarkBody(row, "not_flow"), TR_FL_TRACK.none, false)); execs.push(nf);
    el.appendChild(nf);
    st.first = inp;
  } else if (kind === "marked") {   // 已標過:已標成…;等另一筆／沒生效的原因;撤銷標記(照 undoable)、關閉
    const a = trFlowAmt(row), off = !row.pending && !row.effective;   // 沒生效:事實句尾接「 · 沒生效」(設計稽核 §5)
    const head = trFlSay(row, multi, (d) => (row.adjusted === "not_flow" ? t("tr.fl.doneNot", { d }) : t(row.mark_direction === "in" ? "tr.fl.doneIn" : "tr.fl.doneOut", { d, amt: trFlMoney(a.v == null ? null : Math.abs(a.v), row.currency) || "" })))
      + (off ? " · " + t("tr.fl.noEffect") : "");
    el.setAttribute("aria-label", head); fact(head);
    if (row.pending) note(t("tr.fl.pendingNote"));
    else if (!row.effective) note(row.stale_reason === "changed" ? t("tr.fl.changed") : trFlWhy(row));
    el.appendChild(errEl);
    const acts = trEl("div", "ov-pop-acts");
    if (row.undoable) { const u = btn(t("tr.fl.undo"), "ov-pop-ol", () => save("unmark", { venue: row.venue, day: row.day }, TR_FL_TRACK.undo, false)); execs.push(u); acts.appendChild(u); }
    const c = btn(t("tr.fl.close"), "ov-pop-ol", close); acts.appendChild(c); el.appendChild(acts);
    st.first = c;
  } else if (kind === "readonly") {   // 只能看:事實 + 一句原因 + 關閉(D-5.4)
    const a = trFlowAmt(row);
    const head = row.type === "venue_change" && a.v != null ? trFlSay(row, multi, (d) => t("tr.fl.jump", { d, amt: trFlMoney(a.v, row.currency, true) }))
      : trFlFact(row, multi);
    el.setAttribute("aria-label", head); fact(head); note(trFlWhy(row));
    const c = btn(t("tr.fl.close"), "ov-pop-ol", close), acts = trEl("div", "ov-pop-acts"); acts.appendChild(c); el.appendChild(acts);
    st.first = c;
  } else {   // 新增(D-5.3):帳戶(多所才出)→ 方向 → 日期 → 金額;一天一所一筆、填淨額
    el.setAttribute("aria-label", t("tr.fl.addAria"));
    const vs = Array.isArray(P.markable_venues) ? P.markable_venues : [];
    let venue = vs[0], dir = "in";
    const seg = (items, cur, on) => { const g = trEl("div", "set-seg ov-pop-seg"); g.setAttribute("role", "group");
      items.forEach(([v, txt]) => { const b = trEl("button", "", txt); b.type = "button"; b.setAttribute("aria-pressed", v === cur ? "true" : "false");
        b.addEventListener("click", () => { g.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false")); on(v); }); g.appendChild(b); });
      return g; };
    if (vs.length > 1) {
      const f = trEl("div", "ov-pop-f"), lab = trEl("span", "ov-pop-l", t("tr.fl.acct")); lab.id = "ov-pop-acct"; f.appendChild(lab);
      if (vs.length <= 3) { const g = seg(vs.map((v) => [v, trFlVenue(v)]), venue, (v) => { venue = v; }); g.setAttribute("aria-labelledby", lab.id); f.appendChild(g); st.first = g.querySelector("button"); }
      else { const sel = trEl("select", ""); vs.forEach((v) => { const o = trEl("option", "", trFlVenue(v)); o.value = v; sel.appendChild(o); }); sel.setAttribute("aria-labelledby", lab.id);
        sel.addEventListener("change", () => { venue = sel.value; }); f.appendChild(sel); st.first = sel; }
      el.appendChild(f);
    }
    const go = btn(t("tr.fl.doIn"), "ov-pop-go", () => submit()); go.dataset.need = "1"; execs.push(go);
    const fd = trEl("div", "ov-pop-f"), dl = trEl("span", "ov-pop-l", t("tr.fl.dir")); dl.id = "ov-pop-dir"; fd.appendChild(dl);
    const dg = seg([["in", t("tr.fl.type.in")], ["out", t("tr.fl.type.out")]], dir, (v) => { dir = v; go.textContent = t(v === "in" ? "tr.fl.doIn" : "tr.fl.doOut"); }); dg.setAttribute("aria-labelledby", dl.id);
    fd.appendChild(dg); el.appendChild(fd);
    const fdate = trEl("label", "ov-pop-f"), dlab = trEl("span", "ov-pop-l"); dlab.appendChild(trTipLabel("", t("tr.fl.date"), t("tr.fl.dateTip")));
    const di = trEl("input", "mono"); di.type = "date"; if (P.markable_from) di.min = P.markable_from; if (P.markable_to) { di.max = P.markable_to; di.value = P.markable_to; }
    fdate.append(dlab, di); el.appendChild(fdate);
    const fa = trEl("label", "ov-pop-f"), alab = trEl("span", "ov-pop-l"); alab.appendChild(trTipLabel("", t("tr.fl.amount"), t("tr.fl.amtTip")));
    const w = trEl("span", "ov-pop-in"), ai = trEl("input", "mono"); ai.type = "text"; ai.inputMode = "decimal"; ai.autocomplete = "off";
    // 單位寫那一所的原幣:清單裡有就用,沒有就用那一所回報的帳戶幣(不退回總權益的顯示幣別;稽核 P3-4)
    const ccyOf = (v) => { const r = (trFlRows() || []).find((x) => x.venue === v && x.currency); if (r) return r.currency;
      return trWith(S, () => { const e = trLiveEntry(trReport(), v); return (e && e.currency) || trVenueCcy(v) || ""; }); };
    const unit = trEl("span", "u", ccyOf(venue)); w.append(ai, unit); fa.append(alab, w); el.appendChild(fa);
    el.appendChild(errEl);
    const upd = () => { const ok = !!trFlNum(ai.value) && !!di.value; go.disabled = !ok || st.busy; if (ok) go.dataset.ok = "1"; else delete go.dataset.ok; unit.textContent = ccyOf(venue); };
    [ai, di].forEach((x) => x.addEventListener("input", upd)); el.addEventListener("click", upd);
    ai.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); if (!go.disabled) go.click(); } });
    const submit = () => {
      const r = trFlAddBody(trFlRows(), P, venue, di.value, dir, ai.value); if (!r) return;
      if (r.err) { errEl.textContent = t(r.err === "range" ? TR_FLOW_ERR.DAY_OUT_OF_RANGE : TR_FLOW_ERR_LOCAL[r.err]); return; }
      save("mark", r.body, TR_FL_TRACK.add, true);
    };
    upd();
    const acts = trEl("div", "ov-pop-acts"); acts.append(go, btn(t("tr.fl.cancel"), "ov-pop-ol", close)); el.appendChild(acts);
    if (!st.first) st.first = ai;
  }
  el.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key !== "Tab") return;
    const f = [...el.querySelectorAll("button, input, select")].filter((x) => !x.disabled && x.offsetParent !== null);
    if (!f.length) return;
    const a = f[0], z = f[f.length - 1];
    if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); }
    else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
  });
  /* 點框外關框;點的是另一個開框／選取的控件(記號、日期、編輯、新增)時這裡不動,交給它自己的 click——
     這裡先關框會整塊重畫,按下去的那顆鈕被換掉,click 就落空(稽核 P2-1) */
  st.outside = (e) => { const tg = e.target; if (el.contains(tg) || tg === anchor || (tg.closest && tg.closest(".ov-mk, .ov-fl-day, .ov-fl-edit, .ov-fl-add"))) return; close(); };
  document.addEventListener("mousedown", st.outside, true);
  st.scroll = () => { if (trFlPopSt === st && anchor.isConnected) trFlPlace(el, anchor); };   // 頁面捲動時跟著觸發控件走(框是 position: fixed)
  document.addEventListener("scroll", st.scroll, true);
  document.body.appendChild(el);
  anchor.setAttribute("aria-expanded", "true");
  trFlPlace(el, anchor);
  if (window.visualViewport) window.visualViewport.addEventListener("resize", () => { if (trFlPopSt === st) trFlPlace(el, anchor); }, { once: true });
  const f0 = st.first; if (f0) { f0.focus(); if (f0.tagName === "INPUT" && f0.type === "text") f0.select(); }
}
// 機器側事件 → 兩段字(標題、後果註解)。白名單:不認得的型別不畫
// 拒單原文 → 在地化的那一句;比不到就照舊 tr.orderFailed(原文是不可信輸入:截長、走 textContent)
function trOrderErrText(sym, err, row, gone) {   // gone = 休市被拒的平倉不再叫用戶自己平(trCloseShut)
  const p = trOrderErrParse(err, row);
  if (p && p.kind === "paperLev") return t("tr.err.paperLev", { sym, gross: trFmt(p.gross), cap: trFmt(p.cap), x: p.x, c: trCcy() });
  if (p && p.kind === "paperBroke") return t("tr.err.paperBroke", { sym });
  if (p && p.kind === "okx_account_mode") return t("tr.err.okxMode", { sym });
  if (p && p.kind === "gateio_price_deviated") return t("tr.err.gateDeviated", { sym });
  // 平倉並解除被休市拒、這次的暫停撤回了(列上 halt_lifted,manager/flatten._record_refusals):策略照跑,不講「沒有停損」
  if (p && p.kind === "market_closed" && row && row.halt_lifted === true) return t("tr.err.marketClosedRun", { sym });
  if (p && p.kind === "market_closed" && gone) return t("tr.err.marketClosedThen", { sym });
  if (trLevMarginRow(p, row)) return t("tr.err.marginLev", { sym, venue: trVenueLabel(row.exchange, true) });
  if (p && Object.prototype.hasOwnProperty.call(TR_REJECT_TEXT, p.kind)) return t(TR_REJECT_TEXT[p.kind], { sym });
  return t("tr.orderFailed", { sym, err: String(err == null ? "" : err).slice(0, 200) });
}
/* 事件級別:先讀 api 帶的 level(trEvApiLevel),缺欄位才用這張表——鏡射 api agent_events.SPECS + level_for
   (halt 看 source、主機重開看 trigger),同網頁 ovEvLevel;不在表裡的當 P3。標題顏色只看它:1 紅、2 強調、3 一般字 */
const TR_EV_P1 = ["order_error", "order_unconfirmed", "manual_close_required", "close_unconfirmed", "execution_interrupted", "execution_fallback_market", "execution_stuck",
  "market_hold", "settings_unsafe", "machine_restart_stop_failed", "downtime_paused", "venue_stops_missing", "venue_login_blocked", "data_gap_exposed", "broker_cert_expiring_live", "hl_vault_deposit", "reconciler_hang_halted", "accounts_runtime_missing"];
const TR_AMR_NOTE = { runtime: "macct.amr.runtime", unset: "macct.amr.unset", venue: "macct.amr.venue" };   // accounts_runtime_missing 的說明照 reason
// 雲端視角那一組(程式稽核 r3 P3;出口:runtime 聯絡我們、unset 更新雲端主機、venue 到設定解除連接;設計稽核 r4)
const TR_AMR_NOTE_C = { runtime: "macct.amr.runtimeC", unset: "macct.amr.unsetC", venue: "macct.amr.venueC" };
const TR_EV_P2 = ["reconciler_dead", "reconciler_hang_restarted", "machine_woke", "venue_disconnected", "strategy_failed", "bar_stale", "target_stale", "dead_members", "scheduler_error",
  "venue_unbound", "market_check_off", "ui_override", "settings_rollback_failed", "report_degraded", "exchange_unreachable",
  "machine_silent", "disk_full", "memory_low", "report_rejected", "tw_feed_fallback",
  "venue_login_recovered", "protect_not_resized", "broker_cert_expiring"];   // canon notifications.md:封鎖那則是 P1,恢復升 P2
// 下單那一腿背後的策略:一支、兩支照列,三支以上「A 等 N 支策略」;沒有回 null。三個 key 同網頁
// workspace_ov_ev_strat_one/two/many。名稱一般字、代號包 .mono、其餘字灰(designer v034 UX P3),一律走 textContent
function trStratEl(names) {
  const list = Array.isArray(names) ? names.filter((x) => typeof x === "string" && x) : [];
  if (!list.length) return null;
  // 名稱查這一邊的策略清單、套同一份規則(0.1.46);order_errors 來自報告,沒有 api 的 strategy_labels。代號才 .mono
  // 先用完整代號查名稱,查不到要寫代號時才截 40(先截再查,長代號永遠查不到)
  const lab = list.map((x) => { const r = trEvStrat(x); return r.code ? { text: r.text.slice(0, 40), code: true } : r; });
  const A = "\u0001", B = "\u0002", N = "\u0003", M = "\u0004";
  const tpl = list.length === 1 ? t("tr.ov.evStratOne", { name: A }) : list.length === 2 ? t("tr.ov.evStratTwo", { a: A, b: B })
    : t("tr.ov.evStratMany", { name: A, n: N, more: M });
  const vals = { [A]: lab[0], [B]: lab[1], [N]: { text: String(list.length), code: true }, [M]: { text: String(list.length - 1), code: true } };   // 數字也 mono(同網頁)
  const span = trEl("span", "dim");
  tpl.split(/([\u0001-\u0004])/).forEach((part) => {
    if (Object.prototype.hasOwnProperty.call(vals, part)) span.appendChild(trEl("span", vals[part].code ? "mono" : "", vals[part].text));
    else if (part) span.append(part);
  });
  return span;
}
// api(/cloud/events)每筆帶的級別 "P1"/"P2"/"P3";沒帶或認不得(舊 api、這台電腦記的那份)回 null,交給 trEvLevel
/* 讀不到帳戶:對帳器不 HALT,30 分起每 2 小時再發一則 exchange_unreachable。滿 30 分升 P1,每一家都一樣;模擬帳戶維持 P2
   (Wei 12-15 裁示 1;同 api agent_events.UNREACHABLE_P1_MIN 與 level_for、main.js p1UnreachLong、網頁 exUnreachP1) */
const TR_EX_UNREACH_P1_MIN = 30;
function trExUnreachMin(type, d) { return type === "exchange_unreachable" && !!d && typeof d.minutes === "number" && isFinite(d.minutes) && d.minutes >= TR_EX_UNREACH_P1_MIN; }
function trExUnreachP1(type, d) { return trExUnreachMin(type, d) && d.venue !== "paper"; }
function trEvApiLevel(ev) { const m = /^P([123])$/.exec(ev && typeof ev.level === "string" ? ev.level : ""); return m ? Number(m[1]) : null; }
function trEvLevel(type, d) {
  d = d || {};
  if (type === "halt" || type === "halt_close") return d.source === "reconciler" || d.source === "portfolio" ? 1 : 3;
  if (type === "machine_restart_stopped") return d.trigger === "resume" ? 2 : d.trigger === "upgrade" ? 3 : 1;
  if (trExUnreachP1(type, d)) return 1;
  const cc = trCloseCase(type, d);
  if (cc) return TR_CLOSE_CASE[cc][0];
  const bookLv = trBookLevel(type, d);
  if (bookLv !== null) return bookLv;
  if (type === "order_error" && trCloseResumed(d)) return 3;
  if (type === "order_error" && d.exchange === "paper") return 2;   // 模擬沒有真錢在風險上:同 api level_for
  if (type === "protect_not_resized" && ["rejected", "rejected_gave_up", "locked_full"].includes(d.reason)) return 1;   // 部位沒有有效的停損停利:同 api level_for
  if (type === "command_expired") { const x = trExpired(d); return x.close ? 1 : x.what.length ? 2 : 3; }
  return TR_EV_P1.includes(type) ? 1 : TR_EV_P2.includes(type) ? 2 : 3;
}
const trEvClass = (lv) => (lv === 1 ? "err" : lv === 2 ? "hl" : "");
// 說明要帶的值缺一個就整句不出(同網頁 evNote):半句「已經 分鐘沒有回報」比沒有更糟
function trEvNote(key, vars) {
  const s = t(key), need = s.match(/\{[a-z_]+\}/g) || [];
  if (need.some((p) => { const x = (vars || {})[p.slice(1, -1)]; return x == null || x === ""; })) return null;
  return t(key, vars);
}
const trEvNum = (x) => (typeof x === "number" && isFinite(x) ? String(Math.round(x * 100) / 100) : null);
/* 機器／平台事件 → [標題, 後果註解, 級別, 註解的 tooltip, 代號, 代號後的補充]。標題是字串,或 [key, vars](值要包 .mono 的句子,trEvBody 拼)。白名單:不認得的型別回 null 不畫。desktop_action(用戶自己按的指令回音)
   整類不畫(Wei 10-20,designer events-list-audit-2026-10-20);bar_stale 帶 computed=true 時訊號已準時算出,不畫 */
// 永豐登入停了的註解:{reason} = 那一類的錯誤句去掉句號(spec §6.2;表外的當原因不明,不帶券商原文)
const TR_SP_REASON = { KEY: "sp.err.key", NO_FUTURES: "sp.err.noFut", CERT: "sp.err.cert", CLOCK: "sp.err.clock", NOT_SIGNED: "sp.err.notSigned", VERSION: "sp.err.version", UNKNOWN: "sp.err.unknown" };
function trSpStopNote(reason) {
  const k = TR_SP_REASON[String(reason || "")] || TR_SP_REASON.UNKNOWN;
  return t("sp.ev.stoppedNote", { reason: t(k).replace(/[。.]\s*$/, "") });
}
const TR_BROKER_KEY = { capital: "tr.ov.brokerCapital", president: "tr.ov.brokerPresident", sinopac: "tr.ov.brokerSinopac", touchance: "tr.ov.brokerTouchance" };
/* strategy_failed 的 error 是 manager/alert_failure 收的輸出尾段(500 字);lib.data 的 DataAccessError = 外殼這輪沒給 Blave 資料 key。
   事件沒帶原因(signed_out／no_card…只寫進 perf_refresh.json),外殼手上的 data_access 是「現在」不是出事當下,所以只分這一種 */
function trStrategyFailedNoteKey(d) {
  return /\bDataAccessError\b/.test(d && typeof d.error === "string" ? d.error : "") ? "tr.ov.evStrategyFailedNoData" : "tr.ov.evStrategyFailedNote";
}
const trEvPayload = (ev) => (ev.payload && typeof ev.payload === "object" ? ev.payload : ev.data && typeof ev.data === "object" ? ev.data : ev);   // 機器事件的欄位叫 payload(runtime/events.py);data 是平台格式
/* 台指期三家的平倉沒做成是哪一種(同 api notify.close_case、main.js p1CloseCase、網頁 pfCloseCase;check_web_desktop_parity.js 逐格比):回 TR_CLOSE_CASE 的鍵,
   不是這幾種回 null、照舊。queued 與 no_fill 靠有沒有 open 分兩種;開盤前那幾種少了 open 或 until 就講不出幾點,不算。值 = [級別(同 api _CLOSE_CASE_LEVEL), 整句] */
const TR_CLOSE_CASE = { wait_open: [2, "tr.ov.evCloseWaitOpen"], wait_open_unknown: [2, "tr.ov.evCloseWaitOpenUnknown"], queued_open: [3, "tr.ov.evCloseWaitOpenAgain"],
  no_report: [1, "tr.ov.evCloseNoReport"], ended: [2, "tr.ov.evCloseEndedAgain"], no_record: [2, "tr.ov.evCloseNoRecord"],
  no_fill_open: [2, "tr.ov.evCloseNoFillOpen"], no_fill: [1, "tr.ov.evCloseNoFill"] };
// epoch 秒 → 台灣時間 HH:MM;不是合理的時間回 null(同 api notify._tw_hm)
function trTwHm(v) { return typeof v === "number" && v > 0 && v < 4102444800 ? new Date(v * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Taipei" }) : null; }
function trCloseCase(kind, d) {
  const e = d || {}, tw = e.exchange === "president" || e.exchange === "sinopac", pre = trTwHm(e.open) !== null && trTwHm(e.until) !== null;
  if (!tw && e.exchange !== "capital") return null;
  if (kind === "close_unconfirmed") {
    if (e.reason === "wait_open" && pre) return e.accepted === true ? "wait_open" : "wait_open_unknown";
    return e.reason === "no_report" && e.open == null ? "no_report" : null;
  }
  if (kind !== "manual_close_required") return null;
  if (e.reason === "no_fill" && tw && e.open == null && e.until == null) return "no_fill";
  if (!pre) return null;
  return e.reason === "queued" ? "queued_open" : e.reason === "no_record" ? "no_record" : !tw ? null : e.reason === "ended" ? "ended" : e.reason === "no_fill" ? "no_fill_open" : null;
}
// 部位表那一行:句子裡的時間過了、部位還開著 → 換回「平倉沒有完成」那兩句。事件列是紀錄,不換。
// 還沒回報的(no_report、群益 queued)句子裡沒有時間,不換:換了反而少掉「看過委託」
function trCloseLapsed(e, nowMs) {
  const c = e && typeof e === "object" ? trCloseCase(e.kind, e) : null, at = c && c !== "no_report" ? e.until : null;
  return trTwHm(at) !== null && nowMs >= at * 1000;
}
// 平倉沒做成、認得的券商＋原因才有自己的句子。同 main.js p1ManualClose、api agent_overview._error_events
function trManualCloseKnown(e) {
  if (e && trCloseCase(e.kind, e)) return true;
  if (!e || e.kind !== "manual_close_required") return false;
  const r = e.reason == null ? "identity" : e.reason;
  return (e.exchange === "capital" && ["identity", "snapshot_lag", "queued"].indexOf(r) >= 0) || ((e.exchange === "president" || e.exchange === "sinopac") && (r === "snapshot_lag" || (r === "queued" && e.open == null)));   // 盤中的 queued 沒帶 open(同 api _close_queued_tw)
}
// 平台那一則講的是不是這一列,照 api 的去重鍵(agent_overview._error_events):同型別、同一家、同一組商品、同一件事——
// 開盤前那幾種看原因與那一盤的開盤時刻(ended 與 no_fill 要做的事一樣,算同一種),盤中真的送出去的(沒回報、沒成交)每按一次一則、看那一列的時間,其他看原因與台北日
function trManualCloseSame(ev, e) {
  if (!ev || ev.type !== e.kind || typeof ev.ts !== "number") return false;
  const d = trEvPayload(ev), ms = trMs(e.ts);
  const syms = (x) => [...new Set(String(x.symbols || "").split(",").map((s) => s.trim()).filter(Boolean))].sort().join();
  const same = (x, at) => { const c = trCloseCase(e.kind, x), pre = c && x.open != null;
    if (["no_report", "no_fill"].indexOf(c) >= 0) return x.reason + Math.round(at / 1000);   // 平台存整秒、會進位
    return JSON.stringify([c === "ended" ? "no_fill" : x.reason == null ? "identity" : x.reason, pre ? x.open : new Date(at + 8 * 3600000).toISOString().slice(0, 10)]); };
  const acct = (x) => x.account || x.exchange;   // 沒帶帳戶的是原本那個,id 就是交易所名;同一家兩個帳戶不是同一則
  return ms != null && d.exchange === e.exchange && acct(d) === acct(e) && syms(d) === syms(e) && same(d, ev.ts * 1000) === same(e, ms);
}
/* 帳戶跟 Blave 的紀錄對不上時,平倉沒做成的列不叫人再按:統一、永豐再按會照舊口數再送一張,平到的可能是用戶自己的部位(designer close-rows-review §1;
   同網頁 pfUnxMode)。範圍跟著暫停走:整台暫停 = 每個帳戶的列都換(再按是整台一起平),只停一個帳戶 = 只換它的列;沒在暫停 = 照舊。
   acct = 列是哪個帳戶的(沒帶的是原本那個,id 就是交易所名)。帳戶自己的 halt.unexplained 要機器回報有帶才有。
   → "here" 對不上的那一家(有一筆認不出是哪家時,每一家都當它)、"other" 同一個暫停裡的別家(部位表照一般句,事件列只留事實)、null 照舊 */
function trUnxRows(r, acct) {
  const accts = (Array.isArray(r && r.trade_accounts) ? r.trade_accounts : []).filter(Boolean);
  if (r && (r.__acct ? r.__mhalt : r.halt && r.halt.halted)) return trHaltUnexplained(r.halt).concat(...accts.map((a) => trHaltUnexplained(a.halt)));
  return [].concat(...accts.filter((a) => a.id === acct).map((a) => trHaltUnexplained(a.halt)));
}
function trUnxMode(r, e) {
  const d = e || {}, rows = trUnxRows(r, d.account || (r && r.__acct) || d.exchange); if (!rows.length) return null;
  const ven = (x) => String(x || "").replace(/__a\d{1,3}$/, ""), v = ven(d.exchange), tw = ["capital", "president", "sinopac"];
  return !v || v === "*" || rows.some((u) => ven(u.venue) === v || tw.indexOf(ven(u.venue)) < 0) ? "here" : "other";
}
// 列型 → [對不上那家的事實, 別家的事實(事件列用)];不在表上的(等開盤、登不進群益)本來就沒叫人去平,不換
const TR_UNX_SAY = { queued_open: ["tr.ov.evUnxWaitOpen"], no_record: ["tr.ov.evUnxNoRecord"], no_report: ["tr.ov.evUnxNoReport"],
  queued: ["tr.ov.evUnxQueued"], snapshot_lag: ["tr.ov.evUnxLag"], ended: ["tr.ov.evUnxEnded", "tr.ov.evUnxEndedOpen"],
  no_fill_open: ["tr.ov.evUnxNoFill", "tr.ov.evUnxNoFillOpen"], no_fill: ["tr.ov.evUnxNoFill", "tr.ov.evUnxNoFillOpen"] };
// → [事實, 「先到{券商}核對。」| null(句子已經講「不要自己平倉」)];事件列只用事實。null = 這一型不換
function trUnxSay(kind, d, mode) {
  const c = mode ? trCloseCase(kind, d) || (kind === "manual_close_required" ? d.reason : null) : null;
  const x = typeof c === "string" && Object.prototype.hasOwnProperty.call(TR_UNX_SAY, c) ? TR_UNX_SAY[c] : null; if (!x) return null;
  const broker = t(Object.prototype.hasOwnProperty.call(TR_BROKER_KEY, d.exchange) ? TR_BROKER_KEY[d.exchange] : "tr.ov.brokerOther");
  return [t((mode === "other" && x[1]) || x[0], { broker, at: trTwHm(d.until) }), c === "queued_open" || c === "no_record" ? null : trVenueFill(t("tr.ov.evUnxCheck"), broker)];
}
// 台灣券商的平倉單查到沒成交、部位還在:機器只在原列補 still_open,不標 released(lib/portfolio.mark_park_released)。同網頁 pfCloseRow
function trCloseNotFilled(e) { return !!e && e.kind === "close_unconfirmed" && e.still_open === true && trCloseCase(e.kind, e) !== null; }
// 上面那種列是什麼時候查到的(ms):列上的 still_open_at,舊機器沒有就用平台那則事件的;都沒有 = 0
function trCloseSeenMs(e) {
  if (Number.isInteger(e.still_open_at) && e.still_open_at > 0) return e.still_open_at;
  const sent = trMs(e.ts);
  return (Array.isArray(TR.ov && TR.ov.ui) ? TR.ov.ui : []).reduce((ms, ev) => {
    const d = ev && ev.type === "order_unconfirmed_released" ? trEvPayload(ev) : null;
    return d && d.still_open === true && d.exchange === e.exchange && d.symbol === e.symbol && (d.account || "") === (e.account || "") && ev.ts * 1000 >= sent ? Math.max(ms, ev.ts * 1000) : ms;
  }, 0);
}
/* 平倉沒做成、叫用戶自己到 app 平掉的那幾種,之後啟動過就只講事實,用現成的句子;不是這幾種回 null(「看過委託再平」的不在內)。
   查到沒成交的寫「這筆單沒有成交。」;這次沒送的照對不上帳時的事實句;身分那種只留標題。事件列與部位表共用,同網頁 pfCloseFactSay */
const TR_CLOSE_FACT = { no_fill: "tr.ov.evUnconfirmedReleasedCloseAllNone", no_fill_open: "tr.ov.evUnconfirmedReleasedCloseAllNone", ended: "tr.ov.evUnxEnded", queued_open: "tr.ov.evUnxWaitOpen", no_record: "tr.ov.evUnxNoRecord" };
function trCloseFactSay(kind, d) {
  if (kind !== "manual_close_required") return null;
  const c = trCloseCase(kind, d); if (!c && (d.reason === "snapshot_lag" || d.reason === "queued")) return null;
  return t(c ? TR_CLOSE_FACT[c] : "tr.ov.evManualClose", { broker: c ? t(TR_BROKER_KEY[d.exchange]) : "", at: trTwHm(d.until) });
}
// 休市被拒、叫用戶開盤後自己平的那一列(manager/flatten._refuse_tw_futures)。halt_lifted 那句本來就沒停著,不算。同網頁 pfCloseShut
function trCloseShut(e) { return !!e && e.kind == null && e.symbol !== "*" && e.halt_lifted !== true && (trOrderErrParse(e.error, e) || {}).kind === "market_closed"; }
// 句子裡有「到 app 平掉」的列:上面那幾種、事後查到沒成交的、休市被拒的,加「沒有一起平倉」那一列(結果不明的單)與過了時間會換成「平倉沒有完成」的(wait_open)
function trCloseSelf(e) {
  return !!e && (trCloseNotFilled(e) || (e.kind === "order_unconfirmed" && e.close_all === true) || trCloseFactSay(e.kind, e) !== null || trCloseShut(e) || (e.kind === "close_unconfirmed" && e.reason === "wait_open"));
}
// 機器那一列的時間(重複失敗只更新 last_at)。平台的事件存整秒、會進位,最多比實際晚半秒:補上,不然這一列之前的暫停會被當成之後又按。同網頁 pfCloseRowAt
function trCloseRowAt(e) { const at = trMs(e.last_at || e.ts); return at > 0 ? at + 500 : 0; }
/* 平台那一則是什麼時候知道的 = 它自己的時間(同網頁 ovCloseRowMs)。平台存整秒、會四捨五入:補到那一秒的尾巴,不然同一秒按下的那次平倉會被當成之後又按。
   開盤前那幾種同一盤只留一則、身分那種一天一則:停著時再按一次只有機器多一列,看最新那一列的時間 */
function trCloseRowMs(ev) {
  const errs = trWholeReport().order_errors, ms = ev.ts * 1000 + 999;
  return (Array.isArray(errs) ? errs : []).reduce((m, e) => { const at = e && e.kind === ev.type ? trCloseRowAt(e) : 0; return at > m && trManualCloseSame(ev, e) ? at : m; }, ms);
}
// 不再叫用戶自己平、只講事實或結果;總覽與部位的重畫指紋也看它。不是事後查到的列,寫下的時候就知道結果了:看列自己的時間
function trCloseRowGone(e) {
  if (trCloseNotFilled(e)) return trCloseActGone(e, trCloseSeenMs(e));
  return trCloseSelf(e) && e.released !== true ? trCloseActGone(e, trCloseRowAt(e)) : !!e && e.released === true && e.close_all === true && trCloseActGone(e, trMs(e.released_at));
}
// 現在有沒有停著:整台,或這一列那個帳戶(同網頁 pfHaltedNow)
function trHaltedNow(r, e) {
  if (!r) return false;
  if (r.__acct ? r.__mhalt === true : !!(r.halt && r.halt.halted)) return true;
  const id = e.account || r.__acct || e.exchange;
  return trAcctList(r).some((a) => a.id === id && !!(a.halt && a.halt.halted));
}
// 部位表那一行的顏色:現在就要人處理的紅字(過了可以再按的時間也算),還在等時間的、模擬帳戶的灰字(designer close-rows-review §2)
function trCloseRed(e, nowMs) {
  if (trManualCloseKnown(e)) { const c = trCloseCase(e.kind, e); return trCloseLapsed(e, nowMs) || !c || TR_CLOSE_CASE[c][0] === 1; }
  return trAcctVenue(e && e.exchange) !== "paper";
}
/* 平倉沒做成、有自己句子的列 → { head, note, code, tip, line }(事件列用 head／note／code,部位表用 line);其他 null。
   兩種:認得原因的(trEventText 那一句)、整家沒平成("*",十幾種原因用戶能做的都一樣,原文留在 tip)。nowMs 只有部位表傳(trCloseLapsed)。
   unx = trUnxMode:帳戶對不上時換句,事件列只留事實,部位表只換對不上的那一家;red 只給部位表 */
function trCloseRowText(e, nowMs, unx) {
  if (!e || typeof e !== "object") return null;
  // 該收掉的只講沒有成交,不退回「還沒回報」那句:已經查到了
  if (nowMs != null && unx !== "here" && trCloseNotFilled(e)) { const gone = trCloseRowGone(e), s = t(gone ? "tr.ov.evUnconfirmedReleasedCloseAllNone" : "tr.ov.evUnconfirmedReleasedCloseAllOpen"); return { head: s, note: null, code: null, tip: null, red: !gone, line: s }; }
  const mode = nowMs == null || unx === "here" ? unx : null;
  const raw = String(e.error || e.message || ""), late = nowMs != null && trCloseLapsed(e, nowMs);
  // 等開盤與讀不到紀錄的還不知道結果:時間過了照舊換成「平倉沒有完成」;該收掉的(over)只留那一句,不叫他去平
  const plain = !trUnxSay(e.kind, e, mode) && trCloseFactSay(e.kind, e) !== null && !(late && ["queued_open", "no_record"].includes(trCloseCase(e.kind, e))) && trCloseRowGone(e), lapsed = late && !plain;
  if (!lapsed && trManualCloseKnown(e)) { const [head, note, , , code] = trEventText(e.kind, e, null, mode, plain ? trCloseRowAt(e) : null), more = nowMs != null && trUnxSay(e.kind, e, mode); return { head, note, code, tip: null, plain, red: nowMs != null && !plain && trCloseRed(e, nowMs), line: head + (note ? " — " + note : "") + (more && more[1] ? (LANG === "zh" ? "" : " ") + more[1] : "") }; }
  if (!lapsed && (e.kind != null || e.symbol !== "*" || !TR_CLOSE_STAR_RE.test(raw) || trCloseDeferred(e, false))) return null;
  const id = String(e.exchange || "").replace(/__a\d{1,3}$/, "");
  const v = Object.prototype.hasOwnProperty.call(TR_BROKER_KEY, id) || Object.prototype.hasOwnProperty.call(CX_VENUES, id) ? trReadVenue(id) : null;
  const say = (k) => (v ? trVenueFill(t(k), v) : t(k + "Any")), head = say("tr.ov.evCloseAllFail");
  const over = lapsed && !mode && trCloseRowGone(e);
  const note = over ? null : mode ? (nowMs == null ? null : say("tr.ov.evUnxCheck")) : id === "paper" ? t("tr.ov.evCloseAllFailDoPaper") : say("tr.ov.evCloseAllFailDo");
  return { head, note, code: null, tip: lapsed ? null : trOrderErrRaw(raw), red: nowMs != null && !over && trCloseRed(e, nowMs), line: head + (note ? (LANG === "zh" ? "" : " ") + note : "") };
}
/* 這次暫停之後有平倉沒做成、而且那個部位讀回來還開著(designer close-rows-review §7.1):頁首與帳戶表那一列接「還有部位沒平掉」,平掉就消失。
   讀不到部位、有對不上(頁首已經叫人先核對)→ false。order_errors 不會清:暫停之前的失敗不算。r = 單帳戶回報或帳戶視圖;整機回報 = 有一個帳戶成立就算。同網頁 pfCloseLeft */
function trCloseLeft(r) {
  if (!r) return false;
  if (trMulti(r) && !r.__acct) return trAcctList(r).some((a) => trCloseLeft(trAcctLens(r, a.id)));
  const own = r.__acct ? ((r.trade_accounts || []).find((a) => a && a.id === r.__acct) || {}).halt : null, halts = [r.halt, own].filter((h) => h && h.halted);
  if (!halts.length || trUnxRows(r, r.__acct).length || !trVenueIds(r).length || !trVenueIds(r).every((id) => { const e = trLiveEntry(r, id); return !!e && e.ok === true && !!e.positions; })) return false;
  const since = Math.min(...halts.map((h) => Math.floor((trMs(h.at) || 0) / 1000) * 1000));
  const errs = (Array.isArray(r.order_errors) ? r.order_errors : []).filter((e) => e && typeof e === "object" && trIsCloseAll(e.error) && !trCloseDeferred(e, false) && !trCloseResumed(e) && e.kind !== "broker_session_closed" && (trMs(e.last_at || e.ts) || 0) >= since);
  if (!errs.length) return false;
  const bk = trBook(r, {}), open = new Set(Object.keys(bk.mine).filter((k) => bk.mine[k] && bk.actual[k]));
  if (!open.size) return false;
  // 加密、模擬整家沒平成的("*")部位表不掛,這裡自己認
  return errs.some((e) => e.symbol === "*" && !trTwFutVenue(e.exchange)) && [...open].some((k) => !trTxfSpec(k))
    || trLiveOrderErrs(errs, null, { open, twOpen: [...open].some((k) => !!trTxfSpec(k)), running: false, orders: r.orders, report: r }).size > 0;
}
// 頁首那兩句純講後果的接上去:停損也不執行那句留著;「不開新倉，平倉停損照常」換掉(部位還在,講照常會以為沒事)。
// 剛按完的紅字已經是「平倉沒有完成，部位可能還在」時不接,同一件事不講兩次
function trHeadLeft(text, r) {
  if (text !== t("tr.head.pausedAll") && text !== t("tr.head.pausedKeep") || !trCloseLeft(r) || trHeadAlert(TR) === t("tr.ov.evCloseAllFailAny")) return text;
  return (text === t("tr.head.pausedKeep") ? t("tr.halted") : text) + " · " + t("tr.head.leftOpen");
}
/* 「沒有 Blave 資料權限,這一輪沒跑」那幾列裡最新的一筆(只有它接出口鈕,舊的同類列只留字);本機視角才有(雲端機不設 BLAVE_DATA_ACCESS)。沒有 → null */
function trEvGateEv(events, local) {
  if (!local || !Array.isArray(events)) return null;
  let best = null, bestMs = null;
  for (const ev of events) {
    if (!ev || ev.type !== "strategy_failed" || (ev.no_data !== true && trStrategyFailedNoteKey(trEvPayload(ev)) !== "tr.ov.evStrategyFailedNoData")) continue;
    const ms = trMs(ev.ts);
    if (ms != null && (bestMs == null || ms > bestMs)) { best = ev; bestMs = ms; }
  }
  return best;
}
/* 機器事件同一件事一天只畫一列(照抄 api agent_overview._EVENTS_MERGE_BY;canon notifications.md「只合併畫面」,events.jsonl 照舊每筆都記):
   型別＋台北日＋策略代號相同就併。由新到舊讀(同 api ORDER BY ts DESC, id DESC:秒數相同看事件 id,沒有 id 看檔案裡的先後),
   第一筆當代表(ts、payload 是最近一次),之後只加 count、把 first_ts(秒,同 api)往前推;no_data = 整組有沒有一筆是沒有資料權限(事件列的鈕看整組)。
   K 棒沒到位但訊號已準時算出(computed)的那筆先丟掉(api 同樣在合併前跳過),不搶代表 */
const TR_EV_MERGE = ["strategy_failed", "scheduler_error", "bar_stale"];
function trEvMerge(events) {
  const out = [], seen = {};
  const sec = (x) => (x.ms == null ? 0 : Math.floor(x.ms / 1000)), id = (x) => (typeof x.ev.id === "number" && isFinite(x.ev.id) ? x.ev.id : -1);
  const rows = (Array.isArray(events) ? events : []).filter((ev) => ev && typeof ev.type === "string").map((ev, i) => ({ ev, ms: trMs(ev.ts), i }))
    .sort((a, b) => sec(b) - sec(a) || id(b) - id(a) || b.i - a.i);
  for (const { ev, ms } of rows) {
    const d = trEvPayload(ev);
    if (ev.type === "bar_stale" && d.computed === true) continue;
    if (TR_EV_MERGE.indexOf(ev.type) < 0 || ms == null) { out.push(ev); continue; }
    const key = JSON.stringify([ev.type, new Date(ms + 8 * 3600000).toISOString().slice(0, 10), d.strategy == null ? null : d.strategy]);
    const nd = ev.type === "strategy_failed" && trStrategyFailedNoteKey(d) === "tr.ov.evStrategyFailedNoData";
    if (seen[key]) { seen[key].count += 1; seen[key].first_ts = ms / 1000; if (nd) seen[key].no_data = true; continue; }
    out.push(seen[key] = Object.assign({}, ev, { count: 1, first_ts: ms / 1000, no_data: nd }));
  }
  return out;
}
/* 例外原文進〔請 agent 查原因〕的提示詞之前先過主行程的遮蔽(shell/redact.js,同 app.js 回合失敗卡的 redactText),照原文快取。
   遮不到(舊 preload、主行程出錯)、整則被排除 → null;遮完還帶遮罩記號 → TR_EV_SENSITIVE(提示詞照實說含敏感字串、請看 strategy.log,
   原文不放;稽核 P3-e) */
const TR_EV_REDACT = new Map(), TR_EV_SENSITIVE = { sensitive: true };
async function trEvRedacted(raw) {
  if (TR_EV_REDACT.has(raw)) return TR_EV_REDACT.get(raw);
  const B = typeof window !== "undefined" && window.blave && typeof window.blave.redactText === "function" ? window.blave : null;
  let v = null;
  try { v = B ? await B.redactText(raw) : null; } catch (_) { v = null; }
  const safe = typeof v === "string" && v.trim() ? (/⟦R/.test(v) ? TR_EV_SENSITIVE : v) : null;
  if (TR_EV_REDACT.size > 200) TR_EV_REDACT.clear();
  TR_EV_REDACT.set(raw, safe);
  return safe;
}
/* 「策略執行失敗」的原因(SPEC-0170-event-merge §2):例外原文不上列。資料源這輪沒回應(transient)、沒有資料權限、
   有錯誤輸出 → 程式出錯、沒有錯誤輸出,四句固定字 */
const trEvFailCode = (d) => typeof d.error === "string" && !!d.error.trim();
function trEvFailReason(d) {
  if (d.transient === true) return t("tr.ov.evStrategyFailedReasonTransient");
  if (trStrategyFailedNoteKey(d) === "tr.ov.evStrategyFailedNoData") return t("tr.ov.evStrategyFailedReasonNoData");
  return t(trEvFailCode(d) ? "tr.ov.evStrategyFailedReasonCode" : "tr.ov.evStrategyFailedReasonNone");
}
/* 「策略執行失敗」那列:併過的(count ≥ 2,本機 trEvMerge 或 api)說明改成「{first} 起，{原因}」(列首時間就是最後一次)。
   這支策略最新的那一列(latest = 各策略最近一次失敗的 ms,trOvEvents 算),之後 state.json 又寫過(live tick 成功才寫,
   report.states[].updated_at)→ 標已恢復、標題退一般字(蓋過 api 的級別)、不出鈕(recovered)。
   沒恢復、原因是程式出錯或沒有留下錯誤訊息 → 接〔請 agent 查原因〕(ask);資料源沒回應會自己好、沒有資料權限接的是資料閘門那顆 */
function trEvFailRow(ev, d, txt, r, latest) {
  if (!txt || ev.type !== "strategy_failed") return txt;
  const o = txt.slice(), lastMs = trMs(ev.ts), firstMs = typeof ev.first_ts === "number" && isFinite(ev.first_ts) ? ev.first_ts * 1000 : null;
  if (typeof ev.count === "number" && ev.count >= 2 && lastMs != null && firstMs != null)
    o[1] = t("tr.ov.evStrategyFailedSpan", { first: trHM(firstMs), reason: trEvFailReason(d) });
  const st = r && r.states && typeof d.strategy === "string" ? r.states[d.strategy] : null;
  o.recovered = !!(st && typeof st.updated_at === "number" && lastMs != null && latest && latest[d.strategy] === lastMs && st.updated_at * 1000 > lastMs);
  if (o.recovered) { o[2] = 3; o[5] = t("tr.ov.evRecovered"); }
  o.ask = !o.recovered && d.transient !== true && trStrategyFailedNoteKey(d) !== "tr.ov.evStrategyFailedNoData";
  return o;
}
/* 〔請 agent 查原因〕的提示詞(事件列與啟動框共用;SPEC-0170-event-merge §3):{err} = 遮過的錯誤輸出最後 200 字,遮完還帶記號寫「含敏感字串，請看 strategy.log」,
   遮不到或沒有輸出寫「沒有留下錯誤訊息」;只失敗一次用不帶次數那句;雲端視角用 …Cloud 那組(本機 agent 經 blave 工具去查) */
async function trEvFailPrompt(d, n, name) {
  const raw = trEvFailCode(d) ? d.error : "", safe = raw ? await trEvRedacted(raw) : null;
  const err = safe === TR_EV_SENSITIVE ? t("tr.ov.evFailAskSensitive") : safe ? safe.trim().slice(-200) : t("tr.ov.evStrategyFailedReasonNone");
  return t("tr.ov.evFailAskPrompt" + (TR.env === "cloud" ? "Cloud" : "") + (n >= 2 ? "" : "Once"), { name, n, err });
}
// 提示詞填進本機聊天輸入框、展開聊天欄、焦點進去,**不送出**(同 trErrAsk);框裡原本有字就接在後面另起一行
function trAskFill(text) {
  const ta = $("ta"); if (!ta) return;
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);
  const before = ta.value;
  ta.value = ta.value.trim() ? ta.value.replace(/\s+$/, "") + "\n" + text : text;
  autosize(); ta.focus(); if (typeof taMarkPrefill === "function") taMarkPrefill(before);
}
/* 〔請 agent 查原因〕(同 trErrAsk):提示詞填進聊天輸入框、展開聊天欄、焦點進去,不送出。{err} = 遮過的錯誤輸出最後 200 字,
   遮完還帶記號寫「錯誤訊息含敏感字串，請看 strategy.log」,遮不到或沒有輸出寫「沒有留下錯誤訊息」;只失敗一次用不帶次數那句 */
function trEvFailAskBtn(body, ev, d, strat) {
  const b = trEl("button", "btn-quiet tr-err-ask", t("tr.err.ask")); b.type = "button"; b.dataset.fk = "evfailask";
  b.addEventListener("click", async () => {
    const n = typeof ev.count === "number" && ev.count >= 2 ? Math.floor(ev.count) : 1;
    trAskFill(await trEvFailPrompt(d, n, strat ? strat.text : String(d.strategy || "")));
    trackFeature("ev_fail_ask");
  });
  body.append(" ", b);
}
/* 那一列句子後面同一行接一顆文字鈕,照**現在**的帳號狀態出(事件沒帶出事當下的原因):表跟資料卡同一張(app.js dataGateAction)。拿得到資料、啟動中、查不到 → 不出 */
function trEvDataGate(body) {
  if (typeof dataGateAction !== "function") return;
  let b = null;
  const g = dataGateAction("event", { btn: () => b });
  if (!g) return;
  b = trEl("button", "btn-quiet", g.label); b.type = "button"; b.dataset.fk = "evgate";
  if (g.idle) b.dataset.signin = g.idle;   // 登入等待中畫成「取消等待」時,planLogin 收尾換回原字
  b.addEventListener("click", () => g.on());
  body.append(" ", b);
}
// 電腦睡了多久:未滿 1 小時「N 分鐘」,否則「N 小時 M 分」(M 是 0 省略),同 api notify machine_woke
function trSleepText(minutes) {
  const m = typeof minutes === "number" && isFinite(minutes) && minutes >= 0 ? Math.floor(minutes) : 0, h = Math.floor(m / 60);
  return h ? (m % 60 ? t("tr.ov.durHourMin", { h, m: m % 60 }) : t("tr.ov.durHour", { h })) : t("tr.ov.durMin", { m });
}
// 存進金庫的合計,讀不出金額回 null(同 main.js p1Usdc)
const trHlUsdc = (v) => (typeof v === "number" && isFinite(v) && v >= 0.01 ? v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace(/\.00$/, "") : null);
/* 雲端主機離線超過 15 分鐘,那段時間按的指令沒有執行(command_expired;designer 028-identity-guard-strings §10)。只有平台發。
   回 { close: 過期的平倉指令,〔暫停並關閉部位〕優先(同 api _expired_close,事件上的 account 也是它的), what: 其他操作的鈕名,知道是哪個帳戶的接帳戶名(command_accounts) };指令名同 api notify._COMMAND_EXPIRED_WHAT,不在表裡的(P3)不點名。同網頁 ovExpired */
const TR_EXP_CMD = { resume: "tr.start", resume_wait: "tr.start", restart_reconciler: "tr.start", amounts: "tr.cf.title", execution: "tr.ov.evExpExec",
  credentials: "tr.ov.evExpConnect", sinopac_pfx: "tr.ov.evExpConnect", credentials_remove: "tr.unbind", book_account_confirm: "tr.acct.btn",
  close_all: "tr.stopFlat", close_then_unbind: "tr.ub.closeGo" };
function trExpired(d) {
  const cmds = Array.isArray(d && d.commands) ? d.commands : [], close = ["close_all", "close_then_unbind"].find((c) => cmds.includes(c)) || null, what = [];
  cmds.forEach((c) => {
    if (c === close || typeof c !== "string" || !Object.prototype.hasOwnProperty.call(TR_EXP_CMD, c)) return;
    const w = t(TR_EXP_CMD[c]), at = trExpiredAccts(d, c).map((x) => trAcctNameClean(x.name)).filter(Boolean);
    (at.length ? at.map((n) => w + (LANG === "zh" ? "（" + n + "）" : " (" + n + ")")) : [w]).forEach((s) => { if (!what.includes(s)) what.push(s); });
  });
  return { close, what };
}
const trExpiredAccts = (d, cmd) => (Array.isArray(d.command_accounts) ? d.command_accounts : []).filter((x) => x && x.cmd === cmd);
// 過期的平倉是哪幾個帳戶的;null = 整台
function trExpiredScope(d) {
  const ids = trExpiredAccts(d, trExpired(d).close).map((x) => x.account).filter(Boolean);
  return typeof d.account === "string" && d.account ? [d.account] : ids.length ? ids : null;
}
// 這個範圍現在停著嗎:整台停著、主機重開後停住、或那個帳戶自己停著都算;讀不到 = null
function trExpiredPaused(ids) {
  const r = trWholeReport(), of = (h) => (h && typeof h.halted === "boolean" ? h.halted : null), list = ids && trMulti(r) ? trAcctList(r) : null;
  const all = [of(r.halt)].concat(list ? ids.map((id) => of((list.find((a) => a.id === id) || {}).halt)) : []);
  return all.includes(true) || trRestartStopped(r) ? true : all.includes(null) ? null : false;
}
/* 平倉過期那列要不要只留標題(designer 028-identity-guard-strings §10.1;同網頁 ovExpiredDone)。ms = 這列的時間。
   ① 之後同一個範圍又平過一次、又過期一次、或解除連接 → 是。那次動作要蓋得住這列:整台那列要整台的才算;單帳戶主機的解除連接不帶帳戶,算整台。看全部事件,不看篩過帳戶的那份
   ② 〔暫停並關閉部位〕過期時平台補做暫停:現在沒停 = 之後啟動過,部位可能是新開的 → 是。停著或讀不到就照講,之後又暫停時那句會回來(刻意的:那時確實停著,句子也是先看委託)。
     回報比這列晚不到 2 分鐘時,補做的暫停可能還沒報上來,先照講。〔平倉並解除〕沒有連帶暫停,只看 ① */
const TR_EXP_SETTLE_MS = 2 * 60 * 1000;
function trExpiredDone(d, ms) {
  const mine = trExpiredScope(d), again = trCloseAgain(ms, mine);
  if (again || trExpired(d).close !== "close_all") return again;
  const rep = TR.env === "cloud" ? ((TR.st && TR.st.cloud) || {}).reported_at : trWholeReport().reported_at;
  return rep * 1000 >= ms + TR_EXP_SETTLE_MS && trExpiredPaused(mine) === false;
}
// 上面的 ①(過期列與查到結果那列共用;同網頁 ovCloseAgain)。mine = 帳戶 id 清單,null = 整台
function trCloseAgain(ms, mine) {
  const covers = (ids) => !ids || (!!mine && mine.every((id) => ids.includes(id)));
  return (Array.isArray(TR.ov && TR.ov.ui) ? TR.ov.ui : []).some((ev) => {
    if (!ev || !(ev.ts * 1000 > ms)) return false;
    const e = ev.data && typeof ev.data === "object" ? ev.data : ev, own = e.account ? [e.account] : null, r = trWholeReport();
    if (ev.type === "command_expired") return !!trExpired(e).close && covers(trExpiredScope(e));
    if (ev.type === "venue_disconnected") return covers(own || (mine ? [e.venue] : null));
    return (ev.type === "halt" || ev.type === "halt_close") && covers(own) && trHaltCloses(ev.type, trHaltNow(ev, e, own ? trAcctList(r).find((a) => a.id === e.account) : r));
  });
}
// 從 ms 之前一直停到現在(同網頁 ovStoppedSince):蓋得住這個範圍的暫停還在,而且比 ms 早 = 之後沒啟動過(整台啟動解不掉帳戶自己的暫停,時間也不會變)。讀不到時間不算;主機重開的停住不看,它的時間是最後一次心跳
function trStoppedSince(mine, ms) {
  const r = trWholeReport(), list = mine ? trAcctList(r) : [];
  return [r.halt].concat((mine || []).map((id) => (list.find((a) => a.id === id) || {}).halt)).some((h) => { const at = h && h.halted === true ? trMs(h.at) : null; return at > 0 && at < ms; });
}
/* 查到結果的平倉單,「到交易所或券商 app 平掉」那句要不要收掉(canon notifications.md「停車解除」;同網頁 ovCloseActGone,事件列與部位表共用)。ms = 查到結果的時間,沒有就收掉。
   比過期列嚴:那句先叫人看委託,這句直接叫他平,照做會平到新部位。所以讀不到停了沒有也收掉。
   之後有沒有啟動過:先看 trStoppedSince;證明不了才看事件,事件沒載到就先收。不拿暫停時間跟啟動事件比:平台的啟動事件記的是收到回報的時間,最多晚兩分鐘 */
function trCloseActGone(d, ms) {
  if (!(ms > 0)) return true;
  const r = trWholeReport(), id = d.account || d.exchange, mine = id && id !== "*" ? [id] : null;   // * 不知道是哪個帳戶:任一個停著就算停著
  if (trExpiredPaused(mine || trAcctList(r).map((a) => a.id)) !== true) return true;
  // 已經停著時再按「暫停並關閉部位」不會有新的暫停事件(雲端),只換暫停上的 close_id。對別家按「平倉並解除」也會換整台那個,
  // 所以要那次平倉的紀錄(last_flatten,同一個 close_id)真的包含這個帳戶;對不上或讀不到就當沒按過
  const recs = [r].concat(mine ? [trAcctList(r).find((a) => a.id === id) || {}] : []);
  if (recs.some((h) => { const press = (h.halt || {}).close_id, m = /^ca(\d{13})$/.exec(press || ""); return !!m && Number(m[1]) > ms && recs.some((x) => { const f = x.last_flatten || {}; return f.close_id === press && Array.isArray(f.venues) && f.venues.includes(id); }); })) return true;
  const still = trStoppedSince(mine, ms);
  if (!TR.ov || !TR.ov.uiAt) return !still;
  if (trCloseAgain(ms, mine)) return true;
  // 有成交那句:查到之前就啟動過、之後才停的也收,看之後有沒有新的暫停(停著時對不上帳的那種 halt 事件不是新的暫停)
  return !still && TR.ov.ui.some((ev) => {
    if (!ev || !(ev.ts * 1000 > ms)) return false;
    const x = trEvPayload(ev), at = x.account;
    if (ev.type === "halt" || ev.type === "halt_close") return d.filled === true && x.unexplained !== true && (!at || (!!mine && at === id));
    return (ev.type === "resume" || ev.type === "resume_wait") && (!at || !mine || at === id);
  });
}
// 平台那幾則平倉沒做成的,現在是不是只講事實(總覽的重畫指紋)
function trCloseFactSig() {
  return (Array.isArray(TR.ov.ui) ? TR.ov.ui : []).filter((ev) => ev && trCloseFactSay(ev.type, trEvPayload(ev)) !== null).map((ev) => trCloseActGone(trEvPayload(ev), trCloseRowMs(ev)));
}
// 平倉過期那列的說明;原因在標題的提示。〔暫停並關閉部位〕過期時平台把暫停照送,一律講已暫停;〔平倉並解除〕沒有連帶暫停,看現在有沒有停
function trExpiredNote(d, x, what, ms) {
  if (!x.close) return what ? t("tr.ov.evExpOpNote", { what }) : t("tr.ov.evExpOpNoteBare");
  const also = what ? [t("tr.ov.evExpAlso", { what })] : [];
  if (trExpiredDone(d, ms)) return also[0] || null;
  const note = t(x.close === "close_all" ? "tr.ov.evExpPausedNote" : trExpiredPaused(trExpiredScope(d)) ? "tr.ov.evExpUnbindPausedNote" : "tr.ov.evExpUnbindNote");
  return [note].concat(also).join(LANG === "zh" ? "" : " ");
}
// 進總覽的重畫指紋:停了沒有、回報跨過 2 分鐘,都會換掉那列的字
function trExpiredSig() {
  return (Array.isArray(TR.ov.ui) ? TR.ov.ui : []).filter((ev) => ev && ev.type === "command_expired" && ev.data && trExpired(ev.data).close).map((ev) => trExpiredNote(ev.data, trExpired(ev.data), "", ev.ts * 1000));
}
function trEventText(type, d, strat, unx, ms) {   // unx = trUnxMode,只有平倉沒做成那幾列用;ms = 事件時間,只有指令過期與平倉沒做成那幾列用
  const v = { venue: trVenueLabel(String(d.venue || ""), true), minutes: d.minutes };
  const lv = trEvLevel(type, d), str = (x) => (typeof x === "string" ? x : "");
  const out = (head, note, tip, code, tail) => [head, note == null ? null : note, lv, tip || null, code || null, tail || null, null];
  // 帶策略的那幾種:策略段由呼叫端照 trEvStrat 查好(名稱;查不到是代號),沒傳就寫代號
  const outS = (...a) => { const o = out(...a); o[6] = strat || (str(d.strategy) ? { text: d.strategy, code: true } : null); return o; };
  // 「或重開 Blave」只在本機視角:雲端主機沒有 app 可重開(同 api notify 的句子)
  // 讀不到帳戶的分支:模擬滿 30 分 → 永豐 worker 25 分那則(P2)→ 每一家滿 30 分(P1,群益、永豐 150 分起也是這一句;設計真畫面複看第 7 條)→ 未滿 30 分
  // 模擬帳戶讀不到滿 30 分(P2,同 api _PAPER_UNREADABLE_*):沒有真錢、沒有可以去下單的地方,不講平倉停損與出口;滿 120 分改寫小時
  if (type === "exchange_unreachable" && d.venue === "paper" && trExUnreachMin(type, d)) {
    const m = Math.floor(d.minutes);
    return out(m < 120 ? ["tr.ov.evPaperUnreadable", { minutes: m }] : ["tr.ov.evPaperUnreadableHour", { hours: Math.floor(m / 60) }], t("tr.ov.evPaperUnreadableNote"));
  }
  // 永豐連不上(spec sinopac-connect §6.2):worker 25 分鐘那則(P2)講誰在處理;滿 30 分起(P1)走下面讀不到那句
  if (type === "exchange_unreachable" && d.venue === "sinopac" && typeof d.minutes === "number" && isFinite(d.minutes) && d.minutes >= 0 && !trExUnreachP1(type, d)) {
    const m = Math.floor(d.minutes);
    return out(m < 120 ? ["sp.ev.unreachMin", { n: m }] : ["sp.ev.unreachHour", { n: Math.floor(m / 60) }], t("sp.ev.unreachNote"));
  }
  /* 讀不到帳戶滿 30 分(P1):同本機通知 N3 與 api 推播——不下單、平倉停損也不執行,出口是直接到交易所下單;群益是檢查連線
     (用戶自己電腦上登入,修得到)。交易所寫短名(trReadVenue),多帳戶也只寫交易所。未滿 2 小時寫分鐘,之後寫小時(取整數) */
  if (trExUnreachP1(type, d)) {
    const vn = trReadVenue(String(d.venue || "")), m = Math.floor(d.minutes);
    return out(m < 120 ? ["tr.ov.evExUnreachP1", { venue: vn, minutes: m }, vn] : ["tr.ov.evExUnreachP1Hour", { venue: vn, hours: Math.floor(m / 60) }, vn],
      d.venue === "capital" ? t("tr.ov.evExUnreachP1NoteCap") : trVenueFill(t("tr.ov.evExUnreachP1Note"), vn), t("tr.ov.evExUnreachP1Tip"));
  }
  // 未滿 30 分(或舊 runtime 沒帶分鐘):同一套「讀不到」講法,不標紅(設計真畫面複看第 3 條)
  if (type === "exchange_unreachable") { const vn = trReadVenue(String(d.venue || "")); return out(["tr.ov.evExUnreach", { venue: vn, minutes: d.minutes }, vn], t("tr.ov.evExUnreachNote"), t("tr.ov.evExUnreachTip")); }
  // 接回:過了帳戶守門的(gated)才是「已接回下單」,同本機 N4 與 api;舊 runtime 沒帶的沒過守門、暫停中也可能發,照舊「已恢復連線」(複看第 2 條)
  if (type === "exchange_recovered" && d.gated === true) { const vn = trReadVenue(String(d.venue || "")); return out(["tr.ov.evExBackGated", { venue: vn }, vn], null); }
  if (type === "exchange_recovered") return out(["tr.ov.evExBack", v], null);
  // Bitget 換帳戶類型後倉位全對上、自動恢復(P3,只進事件列;對不上的那一種走 halt)
  // stops_unknown:Blave 自己的下單紀錄讀不到,說不出我方止損還在不在(仍是 P3,註解講一句)
  if (type === "venue_mode_switched" && d.venue === "bitget") return out(t(d.mode === "classic" ? "tr.ov.evBitgetClassic" : "tr.ov.evBitgetUta"), d.stops_unknown === true ? t("tr.ov.evBitgetStopsUnknown") : null);
  // 換完倉位都對上、但 Blave 掛過止損的腿在 Bitget 上不見了(P1;下單照常、不補掛)。讀不到計畫單時當成不見,標題照實講讀不到
  if (type === "venue_stops_missing" && d.venue === "bitget") {
    const legs = (Array.isArray(d.legs) ? d.legs : []).filter((x) => x && typeof x.symbol === "string" && (x.side === "long" || x.side === "short"));
    const names = legs.slice(0, 10).map((x) => x.symbol.slice(0, 24) + " " + t(x.side === "long" ? "tr.rel.long" : "tr.rel.short")).join(", ");
    const head = d.unreadable === true ? (d.mode === "classic" ? "tr.ov.evBitgetStopsUnreadClassic" : "tr.ov.evBitgetStopsUnreadUta")
      : d.mode === "classic" ? "tr.ov.evBitgetNoStopClassic" : "tr.ov.evBitgetNoStopUta";
    return out(t(head), t("tr.ov.evBitgetNoStopNote"), null, names, legs.length > 10 ? t("tr.ov.evDeadMore", { total: legs.length, more: legs.length - 10 }) : null);
  }
  if (type === "venue_login_blocked" && d.venue === "president") return out(t("tr.ov.evPresStopped"), t("tr.ov.evPresStoppedNote"));
  if (type === "venue_login_blocked" && d.venue === "sinopac") return out(t("sp.ev.stopped"), trSpStopNote(d.reason));
  // 確認登入清掉 STOP(runtime sinopac_connect):下單已恢復
  if (type === "venue_login_recovered" && d.venue === "sinopac") return out(t("sp.ev.recovered"), null);
  // 群益 307:密碼被群益鎖住,重填之前要先到群益解鎖
  if (type === "venue_login_blocked" && d.venue === "capital") return out(t("tr.ov.evCapStopped"), t(d.reason === "LOCKED" ? "tr.ov.evCapLockedNote" : "tr.ov.evCapStoppedNote"));
  /* K 棒沒到位(0.1.56 Wei:列上不出代號):策略段只寫顯示名稱,讀不到名稱只拿掉策略段、列照畫(標的與等待時間照帶),不退回代號;標的 mono。minutes 是機器算的盤中時間
     (wait_for_bar._open_minutes),滿 120 分鐘改寫小時、無條件捨去(同 target_stale);同網頁 workspace_ov_ev_bar_stale_note(_hour) */
  if (type === "bar_stale") {
    if (d.computed === true) return null;
    const m = typeof d.minutes === "number" && isFinite(d.minutes) && d.minutes >= 0 ? Math.floor(d.minutes) : null;
    const o = out(t("tr.ov.evBarStale"), m === null ? null : m < 120 ? t("tr.ov.evBarStaleNote", { minutes: m }) : t("tr.ov.evBarStaleNoteHour", { hours: Math.floor(m / 60) }), null, str(d.symbol).slice(0, 40) || null);
    // 兩支同名時 api 的 strategy_label 補了「（代號）」(openclaw/strategy_names.py):這一列也拿掉(copy-0156 §3,同網頁)
    const dup = "（" + d.strategy + "）", nm = strat && !strat.code ? (strat.text.endsWith(dup) ? strat.text.slice(0, -dup.length) : strat.text) : "";
    o[6] = !nm ? null : nm === strat.text ? strat : { text: nm, code: false }; return o;
  }
  // 目標部位過久沒更新(同網頁 workspace_ov_ev_target_stale):換算門檻同 api notify._age_text;沒 age_s 用不帶時間那句
  if (type === "target_stale") {
    const s = d.age_s, m = typeof s === "number" && isFinite(s) && s >= 0 ? Math.floor(s / 60) : null, h = m == null ? 0 : Math.floor(m / 60);
    return outS(t("tr.ov.evTargetStale"),
      m == null ? t("tr.ov.evTargetStaleNote") : m < 120 ? t("tr.ov.evTargetStaleMin", { n: m }) : h < 48 ? t("tr.ov.evTargetStaleHour", { n: h }) : t("tr.ov.evTargetStaleDay", { n: Math.floor(h / 24) }));
  }
  // 成分股停止更新:列前 10 檔,其餘「等 N 檔」——{total}/{more} 兩個都給,語系自己挑
  if (type === "dead_members") {
    const syms = (Array.isArray(d.symbols) ? d.symbols : []).filter((x) => typeof x === "string" && x).map((x) => x.replace(/@spot$/, ""));
    return outS(t("tr.ov.evDeadMembers"), t("tr.ov.evDeadMembersNote"), null, syms.slice(0, 10).join(", "),
      syms.length > 10 ? t("tr.ov.evDeadMore", { total: syms.length, more: syms.length - 10 }) : null);
  }
  // 資料斷太久而帳上有部位(wait_for_bar._track_gap,P1):keys 照 dead_members 列前 10 個
  if (type === "data_gap_exposed") {
    const keys = (Array.isArray(d.keys) ? d.keys : []).filter((x) => typeof x === "string" && x).map((x) => x.replace(/@spot$/, ""));
    return outS(t("tr.ov.evDataGap"), typeof d.minutes === "number" && isFinite(d.minutes) ? t("tr.ov.evDataGapNote", v) : t("tm.evDataGapNote"),
      null, keys.slice(0, 10).join(", ") || null, keys.length > 10 ? t("tr.ov.evDeadMore", { total: keys.length, more: keys.length - 10 }) : null);
  }
  // 券商自己的台指期行情斷了、改用 Blave 資料(lib/data._tw_feed_episode,P2);券商名照固定對照表,不讀 payload 原文
  if (type === "tw_feed_fallback")
    return out(t("tr.ov.evFeedFallback", { broker: t(Object.prototype.hasOwnProperty.call(TR_BROKER_KEY, d.venue) ? TR_BROKER_KEY[d.venue] : "tr.ov.brokerOther") }),
      t("tr.ov.evFeedFallbackNote"));
  if (type === "execution_fallback_market") return out(t("tr.ov.evExecFallback"), t("tr.ov.evExecFallbackNote"));
  // 卡住被監看殺掉時那腿還在送(cause hang,0.1.58):講可能已成交、不要手動補單,同結果不明那句
  if (type === "execution_interrupted" && d.cause === "hang") {
    const sym = trHangKeys(d.keys);
    // 帶帳戶 = 只停了那一個帳戶:不講整台、指那個帳戶自己的鈕
    if (typeof d.account === "string" && d.account) return out(t("tr.ov.evExecHang"), sym ? t("tr.ov.evExecHangAcctNote", { sym }) : t("tr.ov.evExecHangAcctNoteNosym"));
    return out(t("tr.ov.evExecHang"), sym ? t("tr.ov.evHaltUnconfirmedNote", { sym }) : t("tr.ov.evHaltUnconfirmedNoteNosym"));
  }
  if (type === "execution_interrupted") return out(t("tr.ov.evExecInterrupted"), t("tr.ov.evExecInterruptedNote"));
  if (type === "reconciler_hang_restarted") return out(t("tr.ov.evHangRestarted"), null);
  // 多帳戶只剩原本那個帳戶在下單(P1):標題同通知,說明照 reason(認不得照 unset)。網頁 ovEventRow 另案補
  if (type === "accounts_runtime_missing") { const M = TR.env === "cloud" ? TR_AMR_NOTE_C : TR_AMR_NOTE; return out(t("macct.amr.title"), t(M[d.reason] || M.unset)); }
  if (type === "reconciler_hang_halted") return out(t("tr.ov.evHangHalted"));   // 0.1.62 Wei:暫停類事件只留標題,說明在頁首原因行
  if (type === "machine_woke") return out(t("tr.ov.evWoke"), t(d.held === true ? "tr.ov.evWokeNoteHeld" : "tr.ov.evWokeNote", { d: trSleepText(d.minutes) }));
  /* 停損固定張數的交易所(StockCoin):部位改了數量,停損停利沒能照新數量重掛(failed,附註照 change 選)或只蓋部分部位、沒動(partial)。
     版型同 venue_stops_missing:標題、交易所、代號(mono)、多空、附註;side／reason 不認得只留標題(同網頁) */
  /* 另有標題的 reason:restored(補掛上了,沒有附註但照畫交易所與代號)、rejected 等。標題 [key, 附註 key|null] */
  if (type === "protect_not_resized") {
    const side = d.side === "long" ? "tr.rel.long" : d.side === "short" ? "tr.rel.short" : null;
    const own = { restored: ["tr.ov.evProtectRestored", null],
      rejected: ["tr.ov.evProtectRejected", d.replaced === true ? "tr.ov.evProtectRejectedReplacedNote" : d.past === true ? "tr.ov.evProtectRejectedPastNote" : "tr.ov.evProtectRejectedNote"],
      rejected_gave_up: ["tr.ov.evProtectGaveUp", "tr.ov.evProtectGaveUpNote"],
      locked_full: ["tr.ov.evProtectLockedFull", "tr.ov.evProtectLockedFullNote"], locked: ["tr.ov.evProtectLocked", "tr.ov.evProtectLockedNote"] };
    const hk = Object.prototype.hasOwnProperty.call(own, d.reason) ? own[d.reason] : null;
    if (!side || (!hk && d.reason !== "failed" && d.reason !== "partial")) return out(t(hk ? hk[0] : "tr.ov.evProtectNotResized"), null);
    const note = hk ? hk[1] : d.reason === "partial" ? "tr.ov.evProtectPartial" : d.change === "up" ? "tr.ov.evProtectFailedUp" : d.change === "down" ? "tr.ov.evProtectFailedDown" : "tr.ov.evProtectFailedRetry";
    const o = out(t(hk ? hk[0] : "tr.ov.evProtectNotResized"), note ? t(note) : null, null, str(d.symbol).replace(/@spot$/, "").slice(0, 40) || null, t(side));
    o[7] = v.venue || null; return o;
  }
  // kind 只有 overdue/abandoned;認不得的照樣是通用句(同網頁)
  if (type === "execution_stuck") return d.kind === "abandoned" ? out(t("tr.ov.evExecAbandoned"), t("tr.ov.evExecAbandonedNote"))
    : out(t(d.kind === "overdue" ? "tr.ov.evExecOverdue" : "tr.ov.evExecStuck"), t("tr.ov.evExecStuckNote"));
  if (type === "scheduler_error") return outS(t("tr.ov.evSchedErr"), t("tr.ov.evSchedErrNote"));
  if (type === "strategy_failed") return outS(t("tr.ov.evStrategyFailed"), trStrategyFailedNoteKey(d) === "tr.ov.evStrategyFailedNoData" ? t("tr.ov.evStrategyFailedNoData") : trEvFailReason(d));
  // 主機重開、對帳那支程式停著:標題已暫停,說明講「什麼單都不下」——跟 HALT 那列(平倉停損照常)並排時要分得出來;顏色跟 trigger
  if (type === "machine_restart_stopped") return out(t("tr.ov.evRestartStopped"));
  if (type === "machine_restart_stop_failed") return out(t("tr.ov.evRestartStopFailed"), t("tr.ov.evRestartStopFailedNote"));
  // 全部平倉跳過這家、部位還開著:symbols 是逗號分隔的帳本 key,讀不到快照時是空字串 → 只講那一句、不帶標的。
  // reason snapshot_lag(群益、統一、永豐):部位快照還沒跟上剛送的單——講「沒替哪家平倉」(券商名照固定對照表,
  // 不讀 payload 原文;同 api notify.py _VENUE_NAMES 的短名)。其他(群益的執行身分登不進 API)沿用原句。
  // 開盤前那幾種、沒回報、沒成交:一種一整句(trCloseCase),不拆說明
  if (type === "manual_close_required" || type === "close_unconfirmed") {
    const syms = String(d.symbols || "").split(",").map((x) => x.trim()).filter(Boolean).join(", "), cc = trCloseCase(type, d), ux = trUnxSay(type, d, unx);
    if (ux) return out(ux[0], null, null, syms);
    const fact = ms == null ? null : trCloseFactSay(type, d);
    if (fact !== null && trCloseActGone(d, ms)) { const o = out(fact, null, null, syms); o[2] = 3; o.plain = true; return o; }   // 之後啟動過:一般字,蓋過平台的級別
    if (cc) return out(t(TR_CLOSE_CASE[cc][1], { broker: t(TR_BROKER_KEY[d.exchange]), open: trTwHm(d.open), at: trTwHm(d.until) }), null, null, syms);
    if (type === "close_unconfirmed") return null;
    if (d.reason === "snapshot_lag") {
      const broker = t(Object.prototype.hasOwnProperty.call(TR_BROKER_KEY, d.exchange) ? TR_BROKER_KEY[d.exchange] : "tr.ov.brokerOther");
      return out(t("tr.ov.evManualCloseLag", { broker }), null, null, syms);   // 整句同 api(TG／信件同一句),不拆說明
    }
    // reason queued(三家):上一筆平倉還沒回報、可能排在開盤,這次沒再送
    if (d.reason === "queued") {
      const broker = t(Object.prototype.hasOwnProperty.call(TR_BROKER_KEY, d.exchange) ? TR_BROKER_KEY[d.exchange] : "tr.ov.brokerOther");
      return out(t("tr.ov.evManualCloseQueued", { broker }), null, null, syms);
    }
    return out(t("tr.ov.evManualClose"), t("tr.ov.evManualCloseNote"), null, syms);
  }
  if (type === "downtime_paused") return out(t("tr.ov.evHaltAuto"), t("tr.ov.evDowntimeNote"));   // 不是 HALT:連平倉都凍結,不能用 evHaltNote 那句
  // order_error / order_unconfirmed / order_unconfirmed_released 不在這裡:都從 order_errors[] 那列畫(trOvEvents,released 那列畫成灰字),
  // 雲端事件流再畫一次就是兩列
  // 以下同網頁 ovEventRow(網頁原本就有、電腦版補上的 8 種,加稽核補畫的 5 種)
  if (type === "reconciler_dead") return out(t("tr.ov.evRecDead"), null);
  if (type === "reconciler_recovered") return out(t("tr.ov.evRecBack"), null);
  if (type === "venue_unbound") return out(["tr.ov.evVenueUnbound", v], t("tr.ov.evVenueUnboundNote"));
  if (type === "ui_override") return out(t("tr.ov.evUiOverride"), t("tr.ov.evUiOverrideNote"));
  if (type === "machine_silent") return out(t("tr.ov.evMachineSilent"), trEvNote("tr.ov.evMachineSilentNote", { minutes: trEvNum(d.minutes) }));
  if (type === "machine_recovered") return out(t("tr.ov.evMachineBack"), null);
  if (type === "disk_full") { const p = trEvNum(d.disk_pct); return out(t("tr.ov.evDiskFull"), trEvNote("tr.ov.evDiskFullNote", { disk_pct: p && p + "%" })); }
  if (type === "memory_low") {
    const a = trEvNum(d.mem_avail_mb), tot = trEvNum(d.mem_total_mb);
    return out(t("tr.ov.evMemLow"), trEvNote("tr.ov.evMemLowNote", { mem_avail: a && a + "MB", mem_total: tot && tot + "MB" }));
  }
  // Hyperliquid API 錢包快到期(剩 31 天、7 天)、已到期(designer close-rows-review §9.1);_live = 那個帳戶有策略配了錢。只有平台發,這台電腦的帳戶沒有
  if (type === "broker_cert_expiring" || type === "broker_cert_expiring_live")
    return d.stage === "expired" ? out(t("tr.ov.evCertExpired"), t("tr.ov.evCertExpiredNote")) : out(t("tr.ov.evCertSoon"), trEvNote("tr.ov.evCertSoonNote", { date: trTwDay(d.not_after) }));
  if (type === "command_expired") {
    const x = trExpired(d), what = x.what.join(LANG === "zh" ? "、" : ", ");
    return out(t(x.close ? "tr.ov.evExpClose" : "tr.ov.evExpOp"), trExpiredNote(d, x, what, ms), x.close ? t("tr.ov.evExpWhy") : null);
  }
  // 有錢從 Hyperliquid 帳戶存進金庫(§9.2):讀不到金額(機器帶 null)只留後句;金庫地址放提示,用戶靠它認是不是自己存的
  if (type === "hl_vault_deposit") {
    const usdc = trHlUsdc(d.usdc);
    return out(t("tr.ov.evHlVault"), usdc ? t("tr.ov.evHlVaultNote", { usdc }) : t("tr.ov.evHlVaultNoteNoAmt"), /^0x[0-9a-f]{40}$/i.test(str(d.vault)) ? t("tr.ov.evHlVaultTip", { vault: d.vault }) : null);
  }
  if (type === "report_rejected" || type === "report_degraded") {
    const rej = type === "report_rejected", full = str(d.title) || (rej ? str(d.report_id) : ""), chars = Array.from(full);
    const title = chars.length > 40 ? chars.slice(0, 40).join("") + "…" : full;
    const key = rej ? "tr.ov.evReportRejected" : "tr.ov.evReportDegraded";
    const head = full ? t(key, { title }) : t(key).replace(/\s?[「“]\{title\}[」”]/, "");   // 標題全空時連引號一起拿掉
    if (rej) return out(head, trEvNote("tr.ov.evReportRejectedNote", { field: str(d.field) || null }));
    const n = typeof d.count === "number" && isFinite(d.count) && d.count >= 1 ? Math.floor(d.count) : null;
    return out(head, n == null ? t("tr.ov.evReportDegradedNoteNoCount") : t("tr.ov.evReportDegradedNote", { count: n }));
  }
  if (type === "market_hold") return outS(t("tr.ov.evMarketHold"), t("tr.ov.evMarketHoldNote"));
  if (type === "settings_unsafe") return out(t("tr.ov.evSettingsUnsafe"), t("tr.ov.evSettingsUnsafeNote"));
  if (type === "settings_rollback_failed") return out(t("tr.ov.evSettingsRollbackFailed"), t("tr.ov.evSettingsRollbackFailedNote"));
  if (type === "market_check_off") return out(t("tr.ov.evMarketCheckOff"), t("tr.ov.evMarketCheckOffNote"));
  return null;
}
/* 這一筆暫停是「暫停並關閉部位」:這台電腦記的 halt_close 帶 closing(daemon 照 close_all 的 ack 判,只掛暫停的是 false;舊紀錄沒有這欄當有);
   雲端事件與現在的 HALT 沒有指令型別,認 runtime command_listener._cmd_close_all 與 manager/flatten.py 寫進 HALT 的固定 reason */
const TR_CLOSE_ALL_REASON = "close all positions";
function trHaltCloses(type, d) {
  if (type === "halt_close") return !d || d.closing !== false;
  // runtime 判完才寫的 closing(command_listener._mark_halt_closing;HALT 與平台 halt 事件都帶);沒有這欄(舊 runtime)才認 reason
  return !!d && (typeof d.closing === "boolean" ? d.closing : d.reason === TR_CLOSE_ALL_REASON);
}
/* 雲端的 halt 事件是 HALT 剛掛上那一刻凍住的:它就是現在這筆 HALT(事件 ts = halt.at,同一秒;reason 也相同)時,
   closing 先看報告裡現在的值(runtime 判完平倉才改 true),事件那份只在對不上時用。秒數容許差 1:api 存事件時 MySQL DATETIME(0) 會把小數秒四捨五入(稽核 r3 P3-1)。這台電腦記的那一筆照它自己的(daemon 照 ack 記)。
   同網頁 ovHaltCloses 一條規則(稽核 r2 P2-2:不用「兩分鐘內」,會把一般暫停對到後來的平倉) */
function trHaltNow(ev, d, r) {
  const h = r && r.halt;
  return h && typeof h.closing === "boolean" && trHaltIsNow(ev, d, h) ? Object.assign({}, d, { closing: h.closing }) : d;
}
function trHaltIsNow(ev, d, h) {
  if (d === ev || ev.type !== "halt" || !h || !h.halted || typeof ev.ts !== "number") return false;
  const ms = trMs(h.at);
  return ms != null && Math.abs(Math.floor(ms / 1000) - Math.floor(ev.ts)) <= 1 && d.reason === h.reason;
}
// 標題:字串整段上級別色;[key, vars] 照網頁 evFill,字上級別色、代進去的值(交易所、分鐘)包 .mono。包一層,×N 才接在整句後面
function trEvHead(head, cls) {
  if (!Array.isArray(head)) return trEl("span", cls, head);
  const box = trEl("span", ""), vals = head[1] || {};
  // 第三格 = 代進 {venue} 的名字:zh 名字是漢字時拿掉它跟漢字之間的空格(trVenueTpl)
  String(head.length > 2 ? trVenueTpl(t(head[0]), head[2]) : t(head[0])).split(/(\{[a-z_]+\})/).forEach((seg) => {
    if (!seg) return;
    const ph = /^\{([a-z_]+)\}$/.exec(seg);
    if (!ph) box.appendChild(trEl("span", cls, seg));
    else if (vals[ph[1]] != null && vals[ph[1]] !== "") box.appendChild(trEl("span", "mono", String(vals[ph[1]])));
  });
  return box;
}
// ×N 緊接標題、在代號前:接在代號後會被讀成槓桿倍數(同網頁)。count 未合併為 1,>1 才出
function trEvCount(body, count) {
  if (typeof count === "number" && isFinite(count) && count >= 2) body.append(" ", trEl("span", "mono dim", "×" + Math.floor(count)));
}
// 策略段:zh 包「」(名稱與代號都包,同 api 的 TG／信件),en 不加;代號 .mono、名稱一般字。一律 textContent
function trStratSpan(st) {
  const box = trEl("span", ""), parts = String(t("tr.ov.evStratName", { name: "\u0001" })).split("\u0001");
  if (parts[0]) box.append(parts[0]);
  box.appendChild(trEl("span", st.code ? "mono" : "", st.text));
  if (parts.length > 1 && parts.slice(1).join("")) box.append(parts.slice(1).join(""));
  return box;
}
// 一列事件的內容:標題(級別色)→ ×N → 策略(名稱一般字、代號 .mono)→ 代號(.mono)→ 代號後的補充 → 「— 說明」(說明的 tooltip 掛 title)
function trEvBody(body, head, note, lv, tip, count, code, tail, strat, pre) {
  const h = body.appendChild(trEvHead(head, trEvClass(lv))); if (tip && !note) h.title = tip;
  trEvCount(body, count);
  if (strat) body.append(" ", trStratSpan(strat));
  if (pre) body.append(" ", trEl("span", "", pre));   // 代號前的一般字(交易所名)
  // 中文標題以全形冒號收尾(後面接清單)時不再補空格
  if (code) body.append(typeof head === "string" && /：$/.test(head) ? "" : " ", trEl("span", "mono", code));
  if (tail) body.append(" ", trEl("span", "", tail));
  if (note) { const n = trEl("span", "dim", "— " + note); if (tip) n.title = tip; body.append(" ", n); }
}
/* 事件 = 狀態改變或要人看的事;成交不是事件(spec-0.1.19 §1.1)——買進／賣出列只在交易歷史分頁,
   這裡標題列右側數成交筆數帶路過去。數的是連結打開的那一組(交易歷史畫的 trOrdersShown,不分區間):
   只數事件區間內的話,區間外的舊單會讓「成交 6 筆」對上 7 列(0.1.28 Wei 實測)。0 筆整行不出 */
function trOvFills(r) {
  // 送出沒確認／確認沒成交的列(fill_state)在交易歷史照列,但不算「成交」
  const n = trOrdersShown(r).filter((o) => !(o && (o.fill_state === "unconfirmed" || o.fill_state === "unfilled"))).length;
  if (!n) return null;
  const acts = trEl("div", "pf-acts ev-fills"), cnt = trEl("span", "");
  const parts = t(n === 1 ? "tr.ov.evFillsOne" : "tr.ov.evFills").split("{n}");   // 數字單獨一個 .mono,字串自己決定數字落在哪
  cnt.append(parts[0], trEl("span", "mono", String(n)), parts.slice(1).join("{n}"));
  const go = trEl("button", "btn-quiet hit44", t("tr.ov.evFillsLink")); go.type = "button";
  go.addEventListener("click", () => trSetTab("hist", true));
  acts.append(cnt, go); return acts;
}
// 事件列看著哪個帳戶:總覽拿到的是整台的回報,照頂列選的;"" = 全部
function trEvScope(r) { return r.__acct || (trMulti(r) && (trScopeAcct(r) || {}).id) || ""; }
/* 多帳戶「全部帳戶」:事件列右欄寫帳戶名,title 全名 · 交易所(= 網頁 ovEventRow 的 is-acct)。看著一個帳戶、整台的事件不出 */
// 列上沒帶帳戶、只有交易所:是原本那個帳戶的(id 就是交易所名)。同一家還有別的帳戶時,只信會帶帳戶的那幾型(api agent_events.SPECS),其他說不準、不寫
const TR_EV_ACCT_TYPES = ["order", "order_error", "order_unconfirmed", "order_unconfirmed_released", "manual_close_required", "close_unconfirmed", "execution_fallback_market", ...Object.keys(TR_BOOK_KIND)];
function trEvLegacyAcct(r, d, type) {
  const same = trAcctList(r).filter((a) => trAcctVenue(a.id) === d.exchange), own = same.find((a) => a.id === d.exchange);
  return own && (same.length === 1 || TR_EV_ACCT_TYPES.indexOf(type) >= 0) ? own.id : "";
}
function trEvAcctCell(r, d, type) {
  if (!trMulti(r) || trEvScope(r) || !d || typeof d !== "object") return null;
  const id = typeof d.account === "string" && d.account ? d.account : trEvLegacyAcct(r, d, type);
  if (!id) return null;
  return trAcctNameEl(r, id, trAcctNameClean(d.account_name));
}
function trAcctNameEl(r, id, given) {
  const lab = (v) => trVenueLabel(v, true), nm = given || trAcctName(r, id, lab), x = trEl("span", "ex is-acct", nm);
  x.title = nm + " · " + lab(trAcctVenue(id));
  return x;
}
function trOvEvents(r, z) {
  const frag = document.createDocumentFragment(), label = trEl("span", "label", t("tr.ov.events")); label.id = "tr-ev-label";
  const from = trOvFrom() * 1000, rows = [], only = trEvScope(r);
  const fills = trOvFills((only && !r.__acct && trAcctLens(r, only)) || r);
  frag.appendChild(trSec(label, fills));
  // 看著一個帳戶:別的帳戶的事件不列(同網頁 ovEventRow);沒帶帳戶的是整台的,照列
  const evOther = (d) => !!only && !!d && typeof d.account === "string" && !!d.account && d.account !== only;
  // data:事件的 payload(團隊主機的操作者欄讀 actor_name);from2:帶 account 的那份(沒有平台事件的下單失敗列用)
  const push = (ms, build, data, from2, type) => { if (evOther(from2 || data)) return; if (ms != null && ms >= from) rows.push({ ms, build, data, acct: trEvAcctCell(r, from2 || data, type) }); };
  /* 這台電腦:從這個 app 的畫面做的動作(宿主在指令 ack 成功時記的;聊天裡做的不會有)。
     雲端:平台的事件流(/cloud/events),欄位包在 data 裡、型別也多得多——認不得的型別不畫(沒有文案就是一行代號)。
     有了它,「已暫停下單」那一列在恢復之後不會消失,也才有「已恢復下單 / 已連接 / 已解除」。 */
  // 照時間排:「啟動」還是「恢復」看前一筆暫停／啟動是哪一個(稽核 0127b1 P1-6)
  const ui = (Array.isArray(TR.ov.ui) ? TR.ov.ui : []).slice().sort((a, b) => ((a && a.ts) || 0) - ((b && b.ts) || 0)), uiHalts = [], unxSeen = new Set();
  // 主機重開後停住(machine_restart_stopped)也是暫停(那一列寫「已暫停下單」,同網頁):機器事件在 r.events,不在 ui 裡,照時間插進來只拿來判前一筆
  const stops = (Array.isArray(r.events) ? r.events : []).filter((ev) => ev && ev.type === "machine_restart_stopped").map((ev) => ({ ms: trMs(ev.ts), stop: true })).filter((x) => x.ms != null);
  const seq = ui.filter((ev) => ev && typeof ev.ts === "number").map((ev) => ({ ms: ev.ts * 1000, ev })).concat(stops).sort((a, b) => a.ms - b.ms);
  /* 監看掛的暫停(halt,source hang_watch,P3)跟「下單程式反覆卡住,已暫停」(reconciler_hang_halted,P1)是同一件事:
     P1 在暫停前 2 分鐘到後 15 分鐘之內就不再列 P3 這列(設計稽核 0157 S2;網頁 ovEv 同規則)。P1 是重生後的對帳器啟動完才發,
     啟動 sweep 慢時會晚好幾分鐘。拿不到 P1 那筆時照列。多帳戶各停各的:同一個帳戶才算同一件 */
  const evAcct = (d) => (d && typeof d.account === "string" ? d.account : "");
  const hangMs = (Array.isArray(r.events) ? r.events : []).filter((ev) => ev && ev.type === "reconciler_hang_halted").map((ev) => ({ ms: trMs(ev.ts), acct: evAcct(trEvPayload(ev)) }))
    .concat(ui.filter((ev) => ev && ev.type === "reconciler_hang_halted" && typeof ev.ts === "number").map((ev) => ({ ms: ev.ts * 1000, acct: evAcct(ev.data) }))).filter((x) => x.ms != null);
  const hangDup = (src, ms, acct) => src === "hang_watch" && ms != null && hangMs.some((x) => x.acct === acct && x.ms - ms >= -120000 && x.ms - ms <= 900000);
  const machineEvs = trEvMerge(r.events), failLatest = {};
  // 送單時卡住(execution_interrupted,cause hang)與同一個帳戶、同一個標的的自動暫停是同一次事故:時間窗同 hangDup,只留前者(設計稽核 §3.2)
  const execHangs = (Array.isArray(r.events) ? r.events : []).map((ev) => ({ type: ev && ev.type, ms: ev ? trMs(ev.ts) : null, d: trEvPayload(ev) || {} }))
    .concat(ui.map((ev) => ({ type: ev && ev.type, ms: ev && typeof ev.ts === "number" ? ev.ts * 1000 : null, d: (ev && ev.data) || ev || {} })))
    .filter((x) => x.type === "execution_interrupted" && x.d.cause === "hang" && x.ms != null && evAcct(x.d));
  const unconfDup = (h, ms, acct) => { const sym = acct && ms != null ? trHaltUnconfirmedSym(h) : null;
    return sym != null && execHangs.some((x) => evAcct(x.d) === acct && x.ms - ms >= -120000 && x.ms - ms <= 900000 && (!sym || trHangKeys(x.d.keys).split(", ").indexOf(sym) >= 0)); };
  ui.map((ev) => [ev, ev && ev.data && typeof ev.data === "object" ? ev.data : ev]).concat(machineEvs.map((ev) => [ev, trEvPayload(ev)])).forEach(([ev, d]) => {
    const ms = ev && ev.type === "strategy_failed" && d && typeof d.strategy === "string" ? trMs(ev.ts) : null;
    if (ms != null && !(failLatest[d.strategy] >= ms)) failLatest[d.strategy] = ms;
  });
  let lastRun = null;
  seq.forEach(({ ev, stop }) => {
    if (stop) { lastRun = "halt"; return; }
    if (!ev || typeof ev.ts !== "number" || typeof ev.type !== "string") return;
    const d = ev.data && typeof ev.data === "object" ? ev.data : ev;   // 平台格式的欄位在 data;這台電腦那一份直接放最外層
    if (evOther(d)) return;
    if (ev.type === "halt" && (hangDup(d.source, ev.ts * 1000, evAcct(d)) || unconfDup(d, ev.ts * 1000, evAcct(d)))) { lastRun = "halt"; return; }
    const venue = trVenueLabel(String(d.venue || ""), true);
    let head = null, note = null, lv = 3, tip = null, code = null, tail = null, strat = null, pre = null, fx = null;
    // 誰按的看 source(鏡射平台的 _HALT_AUTO_SOURCES);這台電腦記的那一筆沒有 source = 人按的
    // halt 的字照 source(trEvLevel);顏色在 push 那裡讓 api 的 level 蓋過
    // 機器自己掛的那種(halt.park_mismatch)api 的事件沒帶是哪一家:對得上現在這份回報的暫停才寫,啟動之後照舊寫已自動暫停
    const parkH = ev.type === "halt" && d.unexplained !== true ? [r.halt].concat((r.trade_accounts || []).map((a) => a && a.halt)).find((h) => trHaltPark(h) && trHaltIsNow(ev, d, h)) : null;
    if (ev.type === "halt" && (d.unexplained === true || parkH)) { const u = parkH ? trHaltPark(parkH) : d; head = t("tr.ov.evHaltUnexplained"); lv = 1; code = trUnxSym(u) || null; note = t("tr.ov.evHaltUnexplainedNote", { venue: trUnxVenue(u) }); tip = typeof d.reason === "string" && d.reason ? d.reason : null; unxSeen.add(parkH ? u.park_id : String(d.park_id || "")); if (parkH) lastRun = "halt"; }
    // 這次平倉什麼都沒平、只有台指期休市留著:照一般暫停寫,台指期由緊接的 kept 列講
    else if (ev.type === "halt" || ev.type === "halt_close") { lv = trEvLevel(ev.type, d); const closes = lv !== 1 && trHaltCloses(ev.type, trHaltNow(ev, d, r)); head = t(lv === 1 || d.source === "hang_watch" ? "tr.ov.evHaltAuto" : closes ? "tr.ov.evHaltClose" : d.by === "phone" ? "tr.ov.evHaltPhone" : "tr.ov.evHalt"); note = trHlTag(d.reason) ? t(TR_HL_HALT[trHlTag(d.reason)]) : d.source === "hang_watch" ? t("tr.ov.evHaltHangNote") : trHaltUnconfirmedSym(d) != null ? trHaltUnconfirmedNote(d, evAcct(d)) : closes ? null
      : trHaltStopsAll(d) || trHaltFreeze(r) ? null : t("tr.ov.evHaltNote"); uiHalts.push({ ms: ev.ts * 1000, acct: evAcct(d) }); lastRun = "halt"; }
    // 前一筆是暫停才叫「恢復」;第一次啟動(或之前的暫停不在紀錄裡,例如對帳器自動暫停)寫「已啟動下單」。標題已經講完,不帶說明
    else if (ev.type === "resume" || ev.type === "resume_wait") { head = t(lastRun === "halt" ? "tr.ov.evResume" : "tr.ov.evStart"); lastRun = "resume"; }
    else if (ev.type === "venue_connected" && venue) head = ["tr.ov.evConnected", { venue }];
    else if (ev.type === "machine_restart_stopped") { const txt = trEventText(ev.type, d); if (txt) [head, note, lv, tip, code, tail] = txt; lastRun = "halt"; }
    // 雲端格式(欄位在 data)才是平台記的「被解除」(P2);這台電腦記的那筆是用戶自己按的,一般字
    else if (ev.type === "venue_disconnected" && venue) { head = ["tr.ov.evDisconnected", { venue }]; lv = d !== ev ? 2 : 3; }
    else { const txt = trEvFailRow(ev, d, trEventText(ev.type, d, trEvStrat(d.strategy, ev.strategy_label), trUnxMode(r, d), ev.type === "manual_close_required" ? trCloseRowMs(ev) : ev.ts * 1000), r, failLatest); if (txt) { [head, note, lv, tip, code, tail, strat, pre] = txt; fx = txt; } }   // 雲端才有的型別(交易所連不上…);desktop_action 回 null 不畫
    if (!head) return;
    push(ev.ts * 1000, (body) => { trEvBody(body, head, note, fx && (fx.recovered || fx.plain) ? lv : trEvApiLevel(ev) || lv, tip, ev.count, code, tail, strat, pre); if (fx && fx.ask) trEvFailAskBtn(body, ev, d, strat); }, d, null, ev.type);
  });
  // 目前的 HALT(狀態檔的現況):畫面上按的那一次已經在上面了,兩分鐘內的同一件事不重複列;自動暫停、聊天裡的暫停只有這裡看得到
  const halt = r.halt || {}, haltMs = trMs(halt.at), haltAcct = r.__acct && !r.__mhalt ? r.__acct : "";   // 帳戶視圖上的 halt 是這個帳戶自己的;整台停著時是整台的。畫面按的那筆(daemon uiEvent)沒記帳戶,照舊只比時間
  if (halt.halted && !trHaltPark(halt) && !uiHalts.some((x) => haltMs != null && (x.acct === "" || x.acct === haltAcct) && Math.abs(x.ms - haltMs) < 120000) && !hangDup(halt.source, haltMs, haltAcct) && !unconfDup(halt, haltMs, haltAcct)) push(haltMs, (body) => {
    // 顏色照級別(execute / settings 的暫停由 execution_interrupted / settings_unsafe 那列當 P1,這列不再紅一次);字照舊
    // agent 自己按的急停寫「已暫停下單」,同雲端事件流那一列與頁首(Wei 12-16);其他不是人按的照舊「已自動暫停下單」
    const auto = !!halt.source && halt.source !== "web";
    const closes = !auto && trHaltCloses("halt", halt);
    body.appendChild(trEl("span", trEvClass(trEvLevel("halt", halt)), auto ? t(trAgentHalt(halt) ? "tr.ov.evHalt" : "tr.ov.evHaltAuto") : t(closes ? "tr.ov.evHaltClose" : trHaltByPhone(halt) ? "tr.ov.evHaltPhone" : "tr.ov.evHalt")));
    // 平倉那一列標題已經講完,不帶說明(設計稽核 S2);什麼單都不送的暫停也只留標題(0.1.62 Wei:「已暫停下單」就夠,說明在頁首原因行)
    if (trHlTag(halt.reason)) body.append(" ", trEl("span", "dim", "— " + t(TR_HL_HALT[trHlTag(halt.reason)])));
    else if (halt.source === "hang_watch") body.append(" ", trEl("span", "dim", "— " + t("tr.ov.evHaltHangNote")));   // 下單程式反覆卡住(0.1.58)
    else if (trHaltUnconfirmedSym(halt) != null) body.append(" ", trEl("span", "dim", "— " + trHaltUnconfirmedNote(halt, haltAcct)));
    else if (!closes && trExitsRun(r)) body.append(" ", trEl("span", "dim", "— " + t("tr.ov.evHaltNote")));   // 凍結、全停、下單程式沒在跑時平倉停損也不走,不能講照常執行(同頁首,trExitsRun)
  });
  // 帳戶對不上(halt.unexplained):平台已記成事件的(雲端,同 park_id)上面畫過了;這台電腦沒有平台事件,從狀態檔畫
  // 標題「部位對不上」＋標的(mono)＋「— 先到{venue}核對」,tooltip 是機器那句原因(口數、送單前後),同雲端那一列
  // 看著全部帳戶時,各帳戶自己的暫停也看(右欄寫是哪一個)
  const unxRows = (h, id) => trHaltUnexplained(h).filter((u) => !unxSeen.has(u.park_id)).forEach((u) => { if (u.park_id) unxSeen.add(u.park_id); push(trMs(u.at), (body) => trEvBody(body, t("tr.ov.evHaltUnexplained"),
    t("tr.ov.evHaltUnexplainedNote", { venue: trUnxVenue(u) }), 1, typeof u.reason === "string" && u.reason ? u.reason : null, null, trUnxSym(u) || null, null, null), id ? { account: id } : null); });
  unxRows(halt); if (!r.__acct) (r.trade_accounts || []).forEach((a) => a && unxRows(a.halt, a.id));
  trUnconfirmedRows(r.order_errors).forEach(({ e, ms }) => {
    const unx = trUnxMode(r, e), notFilled = !unx && trCloseNotFilled(e), gone = trCloseRowGone(e);
    if (!notFilled && TR.env === "cloud" && trManualCloseKnown(e) && ui.some((ev) => trManualCloseSame(ev, e))) return;   // 平台事件流已經有同一句
    push((notFilled && trCloseSeenMs(e)) || ms, (body) => {
      const sym = String(e.symbol || "").replace(/@spot$/, ""), raw = String(e.error || e.message || ""), twn = trTwName(sym), tw = trTwNameEl(sym);
      const strat = trStratEl(e.strategies);
      const tail = (note) => { body.append(" ", trEl("span", "mono", sym)); if (tw) body.appendChild(tw); if (strat) body.append(" ", strat); body.append(" ", trEl("span", "dim", "— " + note)); };
      if (notFilled) { body.appendChild(trEl("span", gone ? "" : "err", t("tr.ov.evUnconfirmedReleased"))); tail(t(gone ? "tr.ov.evUnconfirmedReleasedCloseAllNone" : "tr.ov.evUnconfirmedReleasedCloseAllOpen")); return; }
      if (e.kind === "order_unconfirmed" && e.released === true) {   // 查到結果、解除了:P3 列(標題一般字、說明灰),講結果
        if (e.interrupted === true) { body.appendChild(trEl("span", "", t("tr.ov.evUnconfirmedCloseAll"))); tail(t("tr.ov.evUnconfirmedInterruptedNote")); return; }
        body.appendChild(trEl("span", e.close_all === true && e.filled !== true && e.still_open === true && !gone ? "err" : "", t("tr.ov.evUnconfirmedReleased")));   // 部位還在是 P1(同 api level_for)
        tail(t(e.close_all === true ? (e.filled === true ? (unx ? "tr.ov.evUnxFilled" : gone ? "tr.ov.evUnconfirmedReleasedCloseAllFilledOnly" : "tr.ov.evUnconfirmedReleasedCloseAllFilled") : e.still_open === true && !gone ? "tr.ov.evUnconfirmedReleasedCloseAllOpen" : "tr.ov.evUnconfirmedReleasedCloseAllNone")
          : e.filled === true ? "tr.ov.evUnconfirmedReleasedFilled" : "tr.ov.evUnconfirmedReleasedNone"));
        return;
      }
      if (e.kind === "order_unconfirmed") {   // 停車的單(lib/portfolio):原文不進畫面,講後果
        if (e.close_all === true) { body.appendChild(trEl("span", "err", t("tr.ov.evUnconfirmedCloseAll"))); tail(t(unx || gone ? "tr.ov.evUnxUnconfirmed" : "tr.ov.evUnconfirmedCloseAllNote")); return; }
        body.appendChild(trEl("span", "err", t(e.stuck === true ? "tr.ov.evUnconfirmedStuck" : "tr.ov.evUnconfirmed")));
        tail(t(e.stuck === true ? "tr.ov.evUnconfirmedStuckNote" : e.close_waits === true ? "tr.err.unconfirmedCloseWaits" : "tr.ov.evUnconfirmedNote"));
        return;
      }
      const book = trBookRow(e);
      if (book) { trEvBody(body, book.head, book.note, trBookLevel(e.kind, e), null, e.count, book.code); return; }
      if (TR_OWN_WORDS.includes(e.kind) && raw) { body.append(trEl("span", "", raw.slice(0, 300)), " ", trEl("span", "mono", sym)); if (tw) body.appendChild(tw); return; }
      if (TR_TW_NOTICE[e.kind]) { body.appendChild(trEl("span", "err", t(TR_TW_NOTICE[e.kind]))); tail(raw.slice(0, 300)); return; }
      // 統一回覆休市、下個時段再送(kind broker_session_closed;api P3):一般字、照 kind 組句(不印機器原句,design review M8),不掛「下單失敗」
      if (e.kind === "broker_session_closed") { body.appendChild(trEl("span", "", t("tr.ov.evBrokerShut"))); trEvCount(body, e.count); body.append(" ", trEl("span", "mono", sym)); return; }
      const cd = trCloseDeferred(e, TR.env === "cloud");
      if (cd) {   // 一列可能是幾個 key(逗號串起):各自去掉 @spot
        body.append(trEl("span", "", t(cd.title)), " ", trEl("span", "mono", String(e.symbol || "").split(",").map((s) => s.replace(/@spot$/, "")).join(", ")));
        // 延後那列不帶附註:標題已講等開盤(copy #8 不重述標題,設計稽核 0153 #2);部位表那一行沒標題,照帶。取消那列的附註講原因,留著
        // 時鐘量不到／差超過一小時那列(clock unmeasured／far)附註講的是標題沒講的事(不是休市),照帶
        if (cd.note && (cd.cancel || e.clock === "unmeasured" || e.clock === "far")) body.append(" ", trEl("span", "dim", "— " + t(cd.note)));
        return;
      }
      if (trCloseResumed(e)) {   // 整家的("*")不印代號
        body.appendChild(trEl("span", "", t("tr.ov.evUnconfirmedCloseAll"))); trEvCount(body, e.count);
        if (sym && sym !== "*") { body.append(" ", trEl("span", "mono", sym)); if (tw) body.appendChild(tw); }
        body.append(" ", trEl("span", "dim", "— " + t("tr.ov.evResumedMidwayNote"))); return;
      }
      const say = trCloseRowText(e, null, unx);
      if (say) { trEvBody(body, say.head, say.note, say.plain ? 3 : trEvLevel(e.kind || "order_error", e), say.tip, e.count, say.code); return; }
      const shut = trCloseShut(e) && gone;   // 休市被拒、之後啟動過:一般字
      body.appendChild(trEl("span", shut ? "" : trEvClass(trEvLevel("order_error", e)), t("tr.ov.evErr")));
      trEvCount(body, e.count);   // lib/portfolio._record_order_error 同標的同原因併成一列、累加 count
      if (strat) body.append(" ", strat);
      if (trOrderErrParse(raw, e)) body.append(" ", trEl("span", "dim", "— " + trOrderErrText(twn ? sym + " " + twn : sym, raw, e, shut)));   // 認得的原因:整句在地化(句子自己帶標的;台股帶名字)
      else { body.append(" ", trEl("span", "mono", sym)); if (tw) body.appendChild(tw); body.append(" ", trEl("span", "dim", "— " + raw.slice(0, 160))); }
    }, null, e, e.kind || "order_error");
  });
  const gateEv = trEvGateEv(machineEvs, TR.env === "local");
  machineEvs.forEach((ev) => {
    const evd = trEvPayload(ev);
    if (evOther(evd)) return;
    const txt = trEvFailRow(ev, evd, trEventText(ev.type, evd, trEvStrat(evd.strategy, ev.strategy_label)), r, failLatest);
    if (!txt) return;
    push(trMs(ev.ts), (body) => {
      trEvBody(body, txt[0], txt[1], txt.recovered ? txt[2] : trEvApiLevel(ev) || txt[2], txt[3], ev.count, txt[4], txt[5], txt[6], txt[7]);
      if (txt.ask) trEvFailAskBtn(body, ev, evd, txt[6]);
      else if (ev === gateEv && !txt.recovered) trEvDataGate(body);
    }, null, evd, ev.type);
  });
  /* 讀不到就說讀不到:絕不可以把「這一輪沒讀到」畫成「這段期間沒有事件」(同權益曲線的先例——讀不到就不畫,不斷言)。
     報告裡的那幾種(下單、現在的 HALT、下單失敗)是另一個來源,讀得到就照列,所以這一句是加在清單上面、不取代清單。 */
  if (TR.ov.uiErr) frag.appendChild(trEl("div", "pf-state", t("tr.ov.evUnreach")));
  // 不到兩筆紀錄時沒有區間鈕,「這段期間」沒有東西可以指:有成交只留標題那一行,沒有就整塊不出(同網頁 renderOverTab)
  if (!rows.length && (z || trOvFew(TR)) && !TR.ov.uiErr) return !z && fills ? frag : document.createDocumentFragment();
  if (!rows.length) { if (!TR.ov.uiErr) frag.appendChild(trEl("div", "pf-state", t(!TR.ov.curve && !TR.ov.curveErr ? "tr.loading" : "tr.ov.evEmpty"))); return frag; }   // 紀錄有幾筆還沒讀到:先不寫「沒有事件」,免得寫出來又整塊收掉
  rows.sort((a, b) => b.ms - a.ms);
  // 240px 的捲動容器;一天一組 .ev-group,日期標 sticky 只釘在自己那組的範圍內(trade.css)。tabindex 由 trEvListFocus 在畫完後決定
  const list = trEl("div", "ev-list"); list.setAttribute("role", "region"); list.setAttribute("aria-labelledby", "tr-ev-label"); frag.appendChild(list);
  const today = new Date().toDateString(), yest = new Date(Date.now() - 86400000).toDateString();
  let curKey = null, group = null;
  rows.slice(0, 200).forEach((x) => {
    const d = new Date(x.ms), key = d.toDateString();
    if (key !== curKey) {
      curKey = key; group = trEl("div", "ev-group"); list.appendChild(group);
      const head = trEl("div", "ev-day"), human = key === today ? t("tr.ov.today") : key === yest ? t("tr.ov.yesterday") : null;
      if (human) head.append(human + " · ");
      head.appendChild(trEl("span", "mono", trMD(d)));
      group.appendChild(head);
    }
    const row = trEl("div", "ev-row"), body = trEl("span", "body");
    row.append(trEl("span", "ts mono", trHM(x.ms)), body); x.build(body);
    if (x.acct) row.appendChild(x.acct);
    // 團隊主機:右側多一欄操作者(沒有 actor 的事件留空);單人主機不出這一欄
    const who = TR.env === "cloud" && typeof teamEvWho === "function" ? teamEvWho(TR.st, x.data) : null;
    if (who != null) { const w = trEl("span", "who", who); if (who) w.title = who; row.appendChild(w); }
    group.appendChild(row);
  });
  return frag;
}
// 清單真的溢出才是一個 tab 停留點;不溢出的清單不該被 Tab 停到(spec-0.1.19 §1.3)
function trEvListFocus(box) {
  const list = box.querySelector(".ev-list"); if (!list) return;
  if (list.scrollHeight > list.clientHeight) list.tabIndex = 0; else list.removeAttribute("tabindex");
}

/* ── 連接交易所(模擬交易 / Binance 真錢)────────────────────────────────────
   入口在自動下單頁的 onboard(照雲端版):#tr-connect 直接開 #cx-scrim 這個框;連好之後的「重新測試 / 解除綁定」在 設定 分頁的帳戶段(trPaintSet)。
   設定 modal 不再有「連線」分類(批次 ④ 會以「資料來源」回來)。這個框只連**這台電腦**:狀態固定用 TR_BAGS.local 那一袋,
   雲端視角開不起來(第一刀唯讀)——cxModalOpen 硬擋,不只靠那顆鈕的 aria-disabled。IPC 不變(tradeSend credentials / retest_accounts)。 */
let cxOpener = null;
/* 表單自己的狀態(不放進袋子的 sig:金鑰不該變成一個到處被複製的字串)。ip:undefined = 還沒查 / null = 查不到 / 字串 = IPv4。
   bn = 主行程 binance_link 的 state(重查結果),設定分頁的帳戶那一列用。 */
/* venue:null = 還沒選(交易所磚);PAPER 只在框腳「先用模擬交易」送出那一下。bound = 綁著真實帳戶(停在那一家、主鈕換金鑰);
   paperBound = 綁著模擬(磚照出,連上真實帳戶直接取代) */
const CXF = { env: "local", venue: null, apiKey: "", secret: "", passphrase: "", ip: undefined, ipBusy: false, res: null, lockUntil: 0, lockTimer: null, bn: null, bound: false, paperBound: false, kc: null, acct: null, acctName: "", hl: false };
const cxBag = () => TR_BAGS[CXF.env === "cloud" ? "cloud" : "local"];
// 雲端主機現在的對外 IP(cloud.js 只在 running 時交出來;停機的主機沒有固定 IP)
function cxCloudIp() { const c = TR_BAGS.cloud.st && TR_BAGS.cloud.st.cloud; const ip = c && c.machine && c.machine.public_ip; return typeof ip === "string" && ip ? ip : null; }
function cxForget() { CXF.apiKey = ""; CXF.secret = ""; CXF.passphrase = ""; CXF.res = null; CXF.kc = null; CXF.hl = false; if (typeof capForget === "function") capForget(); if (typeof presForget === "function") presForget(); if (typeof caplForget === "function") caplForget(); if (typeof spForget === "function") spForget(); }
/* 兩個視角共用這個框(spec-desktop-cloud-s5 §2:只差五處)。雲端只在主機 running 時開得起來。 */
/* venue:設定分頁群益「繼續」直接帶進群益那條;統一「繼續」只有這台電腦。
   沒指定 venue 不預選:框頂是交易所磚,模擬交易退到框腳(spec connect-account-plan1 §2-1) */
/* onConnected:策略頁的〔自動下單〕／〔連接帳戶〕接連接框時帶(spec strategy-page-autotrade §5)。過了上面兩道早退才記,
   框沒開成就不留;cxModalClose(true)(四條完成路都經過它)叫一次,關掉沒接(false)就丟掉 */
const CXW = { cb: null };
// 帳戶模式只收兩種形狀;換金鑰的帳戶 id 要合規、那一家要是這個框連得了的加密交易所(台灣期貨組下一版)
function cxAcctMode(acct) {
  if (!acct || typeof acct !== "object") return null;
  if (acct.kind === "add") return { kind: "add" };
  const a = acct.a, ven = a && trAcctVenue(a.id);
  return acct.kind === "rekey" && a && TR_ACCT_ID_RE.test(String(a.id)) && Object.prototype.hasOwnProperty.call(CX_VENUES, ven) && cxVenueOpen(ven) ? { kind: "rekey", a: { id: a.id, name: a.name } } : null;
}
// macct_added 的 kind(api desktop_telemetry):l／c 視角 × crypto／txf(台灣期貨三家)
function cxAcctKind(env, venue) { return (env === "cloud" ? "c_" : "l_") + (venue === CAPITAL || venue === "president" || venue === "sinopac" ? "txf" : "crypto"); }
/* acct:多帳戶的帳戶模式(設計稽核 M8;同網頁 cxOpen 的 cxAcct)。{ kind: "add" } = 〔新增帳戶〕(磚只列加密組、框腳沒有模擬、帶名稱欄);
   { kind: "rekey", a } = 換那個帳戶的金鑰(停在那一家)。每次開框都重設、關框清掉:殘留會把金鑰送進別的帳戶。送出一律帶 account(本機 acctAdd、雲端 cloudConnect) */
function cxModalOpen(opener, venue, onConnected, acct) {
  const env = ENV.cur;
  if (TR.env !== env || !$("cx-scrim").hidden) return;
  if (acct != null && !cxAcctMode(acct)) return;   // 帶了帳戶模式卻不合規:不開(落回一般模式會鎖在第一家、送不帶帳戶的金鑰)
  if (env === "cloud" && envCloudKind(TR_BAGS.cloud.st) !== "running") return;
  CXW.cb = typeof onConnected === "function" ? onConnected : null;
  CXF.env = env; CXF.own = env === "cloud" ? trOwnerEp(TR_BAGS.cloud) : null;   // 這個框是替誰的哪一台開的:送的每一則都帶,換了就收框(cxOwnedDrop)
  const L = cxBag(); L.cx = { busy: false, err: null, retest: false };
  cxOpener = opener || null; cxForget();
  // 綁著真實帳戶(開通中的統一／群益不算):停在那一家、沒有「換一家」(格 7)。綁著模擬不鎖:磚照出,連上真實帳戶直接取代(格 3)
  /* 模擬跟真實帳戶(含統一、群益)不會同時綁著:runtime 每次綁定都把其他交易所的金鑰擠掉(save_routing._venue_cred_ids,一台一家)。
     只有手改 .env 才會兩個都在;那時 ids 依字母排、paper 在 president 前,取第一家真實帳戶,不落到「取代模擬」那一態 */
  const st = TR_BAGS[env].st, ids = trVenueIds(st && st.report), real = ids.find((id) => id !== PAPER) || null, bound = ids.length > 0 && !trSetupOnly(st);
  CXF.bound = bound && !!real; CXF.paperBound = bound && !real;
  CXF.venue = CXF.bound ? real : venue === CAPITAL ? CAPITAL : venue === "president" && env === "local" ? venue : null;   // 群益:雲端 capital.js / 這台電腦 capital_local.js
  if (bound && venue === "president" && env === "local" && trPresLoginHeld(st && st.report, "president")) CXF.venue = venue;   // 跟別家同綁時第一家不是統一:〔繼續〕要開統一
  if (venue === "sinopac" && SINOPAC_LOCAL_ON && (!bound || real === "sinopac")) CXF.venue = venue;   // 〔繼續〕〔重新登入〕回永豐那一條(兩個視角)
  CXF.acct = cxAcctMode(acct); CXF.acctName = "";
  if (CXF.acct) { CXF.bound = CXF.acct.kind === "rekey"; CXF.paperBound = false; CXF.venue = CXF.bound ? trAcctVenue(CXF.acct.a.id) : null; }
  const hlId = CXF.bound && CXF.venue === HYPERLIQUID ? (CXF.acct ? CXF.acct.a.id : HYPERLIQUID) : null;
  CXF.hlRe = !!hlId && trHlRe(st && st.report, hlId, Date.now()); CXF.hlChg = !!hlId && trHlMain(st && st.report, hlId);
  $("cx-cancel").textContent = t("del.cancel");   // 上一次是〔換錢包〕框就停在「關閉」;永豐那條自己不寫這顆
  trackFeature("cx_open");
  if (CXF.venue === CAPITAL && env === "cloud" && typeof capResume === "function") capResume();
  if (CXF.venue && CX_VENUES[CXF.venue] && !CX_VENUES[CXF.venue].wallet && env === "local" && CXF.ip === undefined) cxIpLookup();
  $("view-ws").inert = true;
  const sc = $("cx-scrim"); sc.hidden = false;
  requestAnimationFrame(() => sc.classList.add("open"));
  L.sig.cxm = null; cxModalPaint();
  cxFocusStart();
  cxSignupLoad();
}
// 焦點:還沒選 → 第一塊磚;選了一家 → 〔到 X 建金鑰〕(StockCoin 沒有那顆 → 第一個欄位);群益／統一 → 那條的第一步
function cxFocusStart() {
  const f = $("cx-body").querySelector(".cx-tile, #cx-keypage, input, .cap-step.is-cur button") || $(CXF.hlChg ? "cx-cancel" : "cx-close");   // 〔換錢包〕沒有欄位,同一般確認框:落在取消那顆(canon agent-workspace › 一般確認框)
  f.focus();
}
/* connected:true = 金鑰／帳戶存進去了(本機 cxConnected、雲端兩段式、群益 c-done、統一 d-done、灰句期間報告帶出那一家);
   "handoff" = 群益交給 agent 走遠端桌面(只是把一句送進聊天,什麼都沒綁),關框照 true 的樣子、但不算接上;false = 沒接就關。
   策略頁的「連接中」只在 true 那一下開始等(onConnected),false 連同旗標一起收掉 */
function cxModalClose(connected) {
  const sc = $("cx-scrim"); if (sc.hidden) return;
  sc.classList.remove("open"); sc.hidden = true; $("view-ws").inert = false;
  if (typeof capFootLock === "function") capFootLock(false);   // 程式關框(完成、換頁)不留著鎖
  cxForget(); $("cx-body").textContent = ""; cxBag().sig.cxm = null;   // 欄位連同 DOM 一起丟:關掉的框裡不留金鑰
  CXF.acct = null; CXF.acctName = "";
  $("cx-go").classList.remove("is-lock");   // 驗證碼那一步的灰鈕不帶到下一次開框(群益本機、統一那兩條不管這個 class)
  const o = cxOpener; cxOpener = null;
  const cb = CXW.cb; CXW.cb = null;
  if (connected === true && cb) cb(); else if (!connected && TR_BAGS[CXF.env]) TR_BAGS[CXF.env].spCx = null;
  // 策略頁頭當場換成停用的「連接中…」(或收掉):不等下一輪 trPoll——中間那 1 秒多鈕還能再按(0.1.39 開發版實跑)
  if ((connected === true && cb) || !connected) { if (typeof hoPaint === "function" && !$("rp").hidden) hoPaint(); }
  // 連上之後 onboard(連同那顆鈕)會整個換成分頁:焦點退到側欄的入口,不能掉到 BODY。策略頁頭那顆會變成停用的「連接中…」:焦點給策略名
  if (!connected && o && o.isConnected) o.focus();
  else if (o && o.id === "rp-go" && $("rp-name").offsetParent) $("rp-name").focus();
  else if (connected === true && typeof cfgAutoStay === "function" && cfgAutoStay()) cfgAutoFocusBar();   // 配置頁草稿連的:留在配置頁,焦點落儲存列(不跳側欄)
  else $("tr-nav").focus();
}
// 連接框開著時換了人或換了主機:收掉(欄位一起清)。還沒送過 → 回 { own, title } 給 trOwnedDrop 講一句;在等已經送出的 → 只收框,主行程沒送的由 cxLost 講
function cxOwnedDrop(S) {
  if ($("cx-scrim").hidden || CXF.env !== "cloud" || CXF.own === trOwnerEp(S)) return null;
  const w = { own: CXF.own, title: $("cx-title").textContent };
  const sent = (S.cx && S.cx.busy) || CXF.hl || (typeof CAP !== "undefined" && (CAP.busy || CAP.sent)) || (typeof SP !== "undefined" && (SP.busy || SP.awaitCert || SP.sent));
  cxModalClose(false);
  return sent ? null : w;
}
/* 連接框(一般、Hyperliquid、群益、永豐)的這一趟主行程沒送:框收掉、講一句。回 true = 到此為止。
   要排在「框關了就不寫結果」那一道之前問:輪詢可能已經先把框收掉了,那樣就沒有人講沒送出 */
function cxLost(r, own) {
  if (!r || !(trNotOwner(r) || r.code === "OWNER_CHANGED" || trNotOwner(r.detail))) return false;
  const open = !$("cx-scrim").hidden && CXF.env === "cloud" && CXF.own === own, title = open ? $("cx-title").textContent : t("cx.title");
  if (open) cxModalClose(false);
  trOwnerLost(TR_BAGS.cloud, own, { title }); return true;
}
// 打開表單(選到 Binance)就查一次對外 IP;表單開著期間不自動重查。查不到不擋表單
async function cxIpLookup() {
  if (CXF.env === "cloud") return;   // 雲端用主機回報的 IP,不從這台電腦查
  if (CXF.ipBusy || typeof window.blave.binanceIp !== "function") return;
  CXF.ipBusy = true; CXF.ip = undefined; cxModalPaint();
  let ip = null; try { ip = await window.blave.binanceIp(); } catch (_) { }   // 查不到
  CXF.ipBusy = false; CXF.ip = typeof ip === "string" && /^[0-9.]{7,15}$/.test(ip) ? ip : null;   // 只收 IPv4;主行程已經驗過,這裡再守一次
  if (!$("cx-scrim").hidden) cxModalPaint();
}
/* IP 的複製元件(連接框與設定分頁「IP 換了」共用;設計師規格 v2 方案 C):chip 裡是 IP + 一顆 icon 鈕(視覺 24、熱區 28),
   旁邊一個 status 槽——複製成功才換成勾、講「已複製」2 秒。可及名稱固定講出複製的是什麼。icon 用 DOM 組(這個檔不用 innerHTML)。 */
const CX_ICONS = { copy: [["rect", { width: 14, height: 14, x: 8, y: 8, rx: 2, ry: 2 }], ["path", { d: "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" }]], check: [["path", { d: "M20 6 9 17l-5-5" }]],
  ext: [["path", { d: "M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" }]] };
function cxIcon(name) {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "ic ic-" + name); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  for (const [tag, attrs] of CX_ICONS[name]) { const n = document.createElementNS(NS, tag); Object.keys(attrs).forEach((k) => n.setAttribute(k, String(attrs[k]))); svg.appendChild(n); }
  return svg;
}
function cxIpChip(ip) {
  const w = trEl("div", "cx-chipw"), chip = trEl("span", "cx-chip"), b = trEl("button", "cx-icb"), said = trEl("span", "cx-said");
  b.type = "button"; b.setAttribute("aria-label", t("cx.ip.copyThis")); b.append(cxIcon("copy"), cxIcon("check")); said.setAttribute("role", "status");
  b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(ip); } catch (_) { return; }
    b.classList.add("is-done"); said.textContent = t("cx.ip.copied");
    setTimeout(() => { if (b.isConnected) { b.classList.remove("is-done"); said.textContent = ""; } }, 2000);
  });
  chip.append(trEl("span", "v", ip), b); w.append(chip, said);
  return w;
}
// 檢查結果 → 那一句(spec §5.3)。字面 key 一個一個寫:check_shell_strings 靠字面掃「用到的 key」
/* Binance 以外的四家:句子不能寫死「Binance」。REJECTED = 那一家拒絕(runtime 讀帳戶失敗,原因已遮過金鑰);UNKNOWN = 回了但不是權益;
   NO_CHECK = 這台的 lib 還沒有那一家的帳戶讀取器(更新之前);LIB_BROKEN = 那支 lib 在、但載入失敗(這台電腦的程式壞了,
   不歸咎交易所,叫人回報) */
function cxChkTextVenue(r) {
  const c = r && r.code, name = trVenueLabel(CXF.venue, true), d = (r && r.detail) || {};
  if (c === "BAD_KEY_FORMAT") return t("cx.chk.keyFormatV", { venue: name });
  if (c === "INCOMPLETE_PAIR") return CX_VENUES[CXF.venue] && CX_VENUES[CXF.venue].pass ? t("cx.chk.incompletePass") : t("cx.chk.incomplete");
  if (c === "MODE_UNVERIFIED") return d.mode === "uta" ? t("cx.err.bitgetUta") : t("cx.err.bitgetClassic");
  if (c === "REJECTED" && trErrToken(d.reason) === "bitget_uta_unsupported") return t("cx.err.bitgetUta");
  if (c === "REJECTED" && trErrToken(d.reason) === "bitget_copy_trading_key") return t("cx.err.bitgetCopyKey");
  if (c === "REJECTED") return trErrToken(d.reason) === "okx_account_mode" ? t("cx.err.okxMode") : t("cx.chk.rejectedV", { venue: name, reason: String(d.reason || "—").slice(0, 200) });
  // 這兩家以外的 IP 畫在錯誤句下面、而且查得到才畫(cxIpAddFor):句子不指「上面的 IP」,也不寫死 Binance
  if (c === "TRADING_DISABLED") return t("cx.chk.tradingV", { venue: name });
  if (c === "IP_OR_KEY") return t("cx.chk.ipOrKeyV", { venue: name });
  if (c === "UNKNOWN") return t("cx.chk.unknownV", { venue: name });
  if (c === "NO_CHECK") return t("cx.chk.noCheckV", { venue: name });
  if (c === "LIB_BROKEN") return t("cx.chk.libBrokenV", { venue: name, reason: String(d.reason || "—").slice(0, 200) });
  return null;
}
function cxChkText(r) {
  const c = r && r.code;
  // 雲端的 REJECTED 是**主機**拒絕這個指令(例如主機的 runtime 太舊、還不認得這家),帶的是 detail.error,不是交易所拒絕金鑰:
  // 不走 cxChkTextVenue 那句「{venue} 沒有接受這把金鑰：{reason}」(那條只有本機才有 reason,雲端會永遠是「：—」,設計稽核 005 第 2 條)
  if (CXF.venue !== BINANCE && CXF.venue !== PAPER && !(CXF.env === "cloud" && c === "REJECTED")) { const v = cxChkTextVenue(r); if (v) return v; }
  if (CXF.env === "cloud") return cxChkTextCloud(r);
  return c === "TRADING_DISABLED" ? (CXF.ip ? t("cx.chk.trading") : t("cx.chk.tradingNoIp"))
    : c === "IP_OR_KEY" ? t("cx.chk.ipOrKey") : c === "BAD_KEY_FORMAT" ? t("cx.chk.keyFormat")
    : c === "BAD_SECRET" ? t("cx.chk.secret") : c === "CLOCK" ? t(window.blave.platform === "win32" ? "cx.chk.clock.win" : "cx.chk.clock") : c === "RATE_LIMITED" ? t("cx.chk.rate") : c === "NETWORK" ? t("cx.chk.network")
    : c === "SEND_FAILED" ? cxSendFailText(r)
    : t("cx.chk.unknown");
}
/* 20 秒逾時分兩句真話(spec-desktop-006 §1.3 C):TIMEOUT = daemon 沒收走指令、撤回成功、沒存(紅,叫人再連);
   UNKNOWN_RESULT = daemon 收走了還沒回 ack、可能還在查、可能稍後會存(灰,叫人先去 設定 › 帳戶 看)。其餘照舊 */
function cxSendFailText(r) {
  const e = String(r.detail && r.detail.error || "—").slice(0, 200);
  if (e === "TIMEOUT") return t("cx.chk.engineTimeout");
  if (e === "UNKNOWN_RESULT") return t("cx.chk.gateSlow", { venue: trVenueLabel(CXF.venue, true) });
  return TR_BAGS.local.st && TR_BAGS.local.st.alive ? t("cx.chk.sendFail", { err: e }) : t("cx.down");
}
const cxGateSlow = (r) => !!r && r.code === "SEND_FAILED" && !!r.detail && r.detail.error === "UNKNOWN_RESULT";
/* 雲端連接的結果 → 那一句(spec-desktop-cloud-s5 §4)。
   本機那組寫死「這台電腦」的(時間、網路、限速)另寫雲端版;「上面這個 IP」在雲端就是主機的 IP,沿用。 */
function cxChkTextCloud(r) {
  const c = r && r.code, d = (r && r.detail) || {};
  return c === "TRADING_DISABLED" ? (cxCloudIp() ? t("cx.chk.trading") : t("cx.chk.tradingNoIp"))
    : c === "INCOMPLETE_PAIR" ? t("cx.chk.incomplete") : c === "IP_OR_KEY" ? t("cx.chk.ipOrKey") : c === "BAD_KEY_FORMAT" ? t("cx.chk.keyFormat")
    : c === "BAD_SECRET" ? t("cx.chk.secret") : c === "CLOCK" ? t("cx.chk.clockCloud") : c === "NETWORK" ? t("cx.chk.networkCloud")
    : c === "RATE_LIMITED" ? t("cx.chk.rateCloud") : c === "RATE_BANNED" ? t("cx.chk.bannedCloud") : c === "RATE_BACKOFF" ? t("cx.chk.backoffCloud")
    : c === "REJECTED" ? (trErrToken(d.error) === "okx_account_mode" ? t("cx.err.okxMode")
      : trErrToken(d.error) === "bitget_uta_unsupported" ? t("cx.err.bitgetUta")
      : trErrToken(d.error) === "bitget_copy_trading_key" ? t("cx.err.bitgetCopyKey") : t("tr.cloud.cmdRejected", { err: String(d.error || "—").slice(0, 200) }))
    : c === "CMD_UNKNOWN" ? t("tr.cloud.cxUnknown")
    : c === "UNDELIVERED" ? (trSendError({ error: d.error, kind: d.kind || "undelivered", machineState: d.machineState, team: d.team }, "connect", "cloud") || t("side.stopped"))
    : t("cx.chk.unknown");
}
/* 改金鑰驗證碼(api key_change_gate:帳號 24 小時內配對過新手機)。關卡擋下時連接框換成驗證碼那一步,雲端連接、雲端群益與雲端永豐共用;
   狀態與字串照網頁 js/key_verify.js 的 view／statusText。until = 這道關自己消失的時間,不是鎖的時間 */
const KC_GATE = { KEY_CHANGE_VERIFY: 1, KEY_CHANGE_CODE_INVALID: 1, VERIFY_LOCKED: 1 };
const KC_REASON = { cooldown: "cooldown", limited: "limited", send_failed: "failed" };
const KC_TEXT = { sent: "cx.kc.sent", resent: "cx.kc.resent", cooldown: "cx.kc.cooldown", limited: "cx.kc.limited", failed: "cx.kc.failed", noemail: "cx.kc.noemail", invalid: "cx.kc.invalid", locked: "cx.kc.locked" };
// 關卡回應 → 這一步的畫面。prev = 上一個畫面:碼錯時寄送狀態那句沿用。dead = 沒有碼可輸(鎖住、沒有 email)。
// 紅字只有碼錯與鎖住;過期不是用戶的錯:重寄成功是 resent 一句,重寄沒成功(冷卻、達上限)才在狀態句前講過期
function kcView(r, prev) {
  const c = r && r.code, d = (r && r.detail) || {};
  if (c === "VERIFY_LOCKED") return { status: null, err: "locked", until: d.until || null, dead: true, expired: false };
  if (c === "KEY_CHANGE_CODE_INVALID") return { status: prev ? prev.status : "sent", err: "invalid", until: prev ? prev.until : null, dead: false, expired: prev ? prev.expired : false };
  const status = d.sent ? (r.expired ? "resent" : "sent") : KC_REASON[d.reason] || (d.reason ? "failed" : "noemail");
  // 過期後重寄撞到上限:手上沒有能用的碼,比照沒有 email(停用輸入、焦點給取消)
  const expired = !!r.expired && (status === "cooldown" || status === "limited");
  return { status, err: null, until: !d.sent && d.reason !== "cooldown" ? d.until || null : null, dead: status === "noemail" || (expired && status === "limited"), expired };
}
// 寄送狀態那一句:CJK 句號結尾直接接,其他語言隔一格(同網頁 statusText)
function kcStatusText(v) {
  if (!v.status) return "";
  const s = t(KC_TEXT[v.status]);
  if (!v.expired) return s;
  const e = t("cx.kc.expired");
  if (v.dead) return e;   // 過期＋達上限:只講過期,時間句另起一行
  return e + (/[。！？]$/.test(e) ? "" : " ") + s;
}
const kcSay = (v) => [kcStatusText(v), v.err ? t(KC_TEXT[v.err]) : "", v.until ? t("cx.kc.until", { t: trStamp(v.until) }) : ""].filter(Boolean).join(" ");
const kcReady = (kc) => !!kc && !kc.view.dead && /^\d{6}$/.test(kc.code);
// 主鈕能不能按;.btn-fill 的 aria-disabled 本身不變灰,這一步碼沒滿／沒有碼可輸時靠 .is-lock 灰掉(送的時候是圓環,不灰)
function kcGo(go, kc, off) { go.setAttribute("aria-disabled", off || !kcReady(kc) ? "true" : "false"); go.classList.toggle("is-lock", !!kc && !kcReady(kc)); }
// 埋點 key_verify(語意在 api 登記 JSON):step 只有 shown / ok / locked,不帶碼
function kcTrack(step) { try { window.blave.trackEvent("key_verify", { step }); } catch (_) { } }
/* 送完之後驗證碼那一步的下一個狀態:關卡回應 → 這一步(碼清空);其他 = 退回原本的流程(null)。
   碼帶著送、回的不是關卡也不是沒送到 = 過了關卡(碼一次性,已經用掉)→ ok */
function kcNext(kc, r) {
  const c = r && r.code;
  if (c === "VERIFY_LOCKED") kcTrack("locked");
  else if (KC_GATE[c]) { if (!kc) kcTrack("shown"); }
  else { if (kc && c !== "UNDELIVERED" && c !== "UNKNOWN") kcTrack("ok"); return null; }
  return { code: "", view: kcView(r, kc && kc.view) };
}
/* 驗證碼那一步的內容(框標題與主鈕由呼叫端換):原因、寄送狀態、欄位、紅字、時間句。碼只在 holder.code(CXF.kc / CAP.kc / SP.kc),
   退回表單、框關掉、通過就丟。sync = 打字時只改主鈕能不能按,不重畫 */
function kcStep(holder, busy, ok, sync) {
  const v = holder.view, w = trEl("div", "cx-kc-step");
  w.appendChild(trEl("p", "cx-manual-note", t("cx.kc.why")));
  const st = kcStatusText(v); if (st) w.appendChild(trEl("p", "cx-manual-note", st));
  const l = trEl("label", "fld"); l.appendChild(trEl("span", "fld-l", t("cx.kc.label")));
  const i = trEl("input", "f-input"); i.id = "cx-kc"; i.type = "text"; i.inputMode = "numeric"; i.autocomplete = "one-time-code"; i.maxLength = 6; i.spellcheck = false;
  i.value = holder.code; i.readOnly = !!busy; i.disabled = v.dead;
  i.addEventListener("input", () => { holder.code = i.value.replace(/\D/g, "").slice(0, 6); if (i.value !== holder.code) i.value = holder.code; sync(); });
  i.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); if (kcReady(holder) && !busy) ok(); } });
  l.appendChild(i); w.appendChild(l);
  if (v.err) { const p = trEl("p", "plan-err"), m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); p.append(m, trEl("span", "", t(KC_TEXT[v.err]))); w.appendChild(p); }
  if (v.until) {   // 時間整段一個 mono(canon:時間戳用等寬)
    const p = trEl("p", "cx-hint");
    t("cx.kc.until").split("{t}").forEach((part, k) => { if (k) p.appendChild(trEl("span", "mono", trStamp(v.until))); if (part) p.append(part); });
    w.appendChild(p);
  }
  return w;
}
// 這一步開著時焦點去哪:沒有碼可輸 → 取消;其他 → 欄位
function kcFocus(kc) { const f = kc && kc.view.dead ? $("cx-cancel") : $("cx-kc"); if (f) f.focus(); }
// 取消／✕／Esc:驗證碼那一步開著 → 退回表單(用戶剛填的金鑰還在),焦點回送出鈕;沒開 → 關框
function cxDismiss() {
  if ($("cx-scrim").dataset.lock) return;   // 有總時限的送出等待中(capital.js capFootLock):Esc、點框外、取消、✕ 都不關
  if (CXF.env === "cloud" && CXF.venue === CAPITAL && typeof CAP !== "undefined" && CAP.kc) return capKcBack();
  if (CXF.env === "cloud" && CXF.venue === "sinopac" && typeof SP !== "undefined" && SP.kc) return spKcBack();
  if (!CXF.kc) return cxModalClose(false);
  CXF.kc = null; CXF.res = null; cxBag().sig.cxm = null; cxModalPaint();
  const go = $("cx-go");
  if (!go.hidden) go.focus(); else { const f = $("cx-modal").querySelector("#cx-body input:not([disabled]), #cx-body select:not([disabled]), #cx-body button:not([disabled])"); if (f) f.focus(); }
}
// 灰記號(不是錯):限速兩種輕的
const cxCalm = (r) => !!r && (r.code === "RATE_LIMITED" || r.code === "RATE_BACKOFF");
/* 框頂(spec connect-account-plan1 §2、§6):還沒選 → 兩組交易所磚,點了就進那一家(沒有選中態、沒有主鈕);選了 → 頭列名稱＋「換一家」。
   兩個視角共用;群益(capital.js／capital_local.js)、統一(president.js)也呼叫 cxVenueField,頭列在那幾條裡照樣出、換得回別家 */
// 句子裡的數字(100,000)用 mono(canon:數字一律 mono);其餘照原字
function cxMonoNums(el, text) {
  String(text).split(/(\d[\d,.]*\d|\d)/).forEach((x, i) => { if (!x) return; if (i % 2) el.appendChild(trEl("span", "mono", x)); else el.append(x); });
  return el;
}
/* 台灣期貨那組列哪幾家:雲端只有群益(交給 capital.js);這台電腦是 Windows 才列群益本機(CAPL_LOCAL_ON)與統一(PRES_LOCAL_ON)。
   回 null = 這台電腦不是 Windows:不出磚,原位講 cx.macTw(兩家的下單程式都只在 Windows 跑) */
/* 永豐(SINOPAC_LOCAL_ON)兩個平台與雲端都有,新的排最後(舊用戶的位置不動);Mac 只列永豐、磚下照舊留 cx.macTw(twGroup 判平台) */
function cxTwTiles(env, platform) {
  const sp = SINOPAC_LOCAL_ON ? ["sinopac", "sp.venue"] : null;
  if (env !== "local") return [[CAPITAL, "cap.venue"], sp].filter(Boolean);   // 雲端:Linux 與為群益／統一開的 Windows 主機都開永豐(Wei 11-17)
  if (platform !== "win32") return sp ? [sp] : null;
  return [cxCaplListed() ? [CAPITAL, "cap.venue"] : null, cxPresListed() ? ["president", "pres.venue"] : null, sp].filter(Boolean);
}
// 「到 X 建金鑰」的網址:沒有 keyUrl 就不出鈕
function cxKeyUrl(id) { return (Object.prototype.hasOwnProperty.call(CX_VENUES, id) && CX_VENUES[id].keyUrl) || null; }
// 步驟 1 的權限句:合約權限另一格的那幾家講「合約交易」
const cxPermKey = (id) => (id === BINANCE || id === "gateio" ? "cx.perm.futures" : "cx.perm");
/* 這台電腦、Binance 以外被拒時,錯誤句下面多接 IP 白名單那一句＋IP(spec §2-5);reason 已經講了真原因的不接。
   Binance 與雲端視角的 IP 常駐在步驟 1,不重複(雲端寫入前不查非 Binance 金鑰,被拒那一刻等不到,Wei 11-10) */
const CX_IPADD_SKIP = ["okx_account_mode", "bitget_uta_unsupported", "bitget_copy_trading_key"];
function cxIpAddFor(r, venue, cloud) {
  const c = r && r.code;
  if (cloud || venue === BINANCE || !Object.prototype.hasOwnProperty.call(CX_VENUES, venue)) return false;
  if (c === "IP_OR_KEY" || c === "TRADING_DISABLED") return true;
  return c === "REJECTED" && CX_IPADD_SKIP.indexOf(trErrToken(((r && r.detail) || {}).reason)) < 0;
}
// 兩句接成一段:CJK 標點結尾直接接,其他語言隔一格
const cxJoin = (a, b) => a + (/[。！？：]$/.test(a) ? "" : " ") + b;
function cxPick(L, id) {
  trackFeature("cx_venue_pick");
  CXF.venue = id; cxForget(); L.cx.err = null; L.sig.cxm = null; cxModalPaint();
  if (Object.prototype.hasOwnProperty.call(CX_VENUES, id) && !CX_VENUES[id].wallet && CXF.env === "local" && CXF.ip === undefined) cxIpLookup();
  cxFocusStart();
}
// 「換一家」:回到磚、清掉已填的欄位,焦點回剛才那塊磚
function cxUnpick(L) {
  const was = CXF.venue;
  CXF.venue = null; cxForget(); L.cx.err = null; L.sig.cxm = null; cxModalPaint();
  const f = $("cx-tile-" + was) || $("cx-body").querySelector(".cx-tile"); if (f) f.focus();
}
/* 「沒有帳戶？」開戶連結(spec exchange-signup-links §3 A2;名單 api 給、主行程 signuplinks.js 驗過)。每次開框問一次(主行程有快取),
   晚到時只在還沒選交易所才補畫:填金鑰那一步重畫會蓋掉正在打的字 */
const CX_SU = { links: [] };
async function cxSignupLoad() {
  let l = null;
  try { l = await window.blave.signupLinks(); } catch (_) {}
  CX_SU.links = (Array.isArray(l) ? l : []).filter((x) => x && Object.prototype.hasOwnProperty.call(CX_VENUES, x.venue));
  if (!$("cx-scrim").hidden && !CXF.venue) cxModalPaint();
}
function cxSignupRow() {
  const p = trEl("p", "cx-signup"), ln = trEl("span", "ln"), tip = trEl("span", "tip", t("cx.signup.tip"));
  tip.id = "cx-su-tip"; tip.setAttribute("role", "tooltip");
  CX_SU.links.forEach(({ venue, url }) => {
    const name = trVenueLabel(venue), suBtn = trEl("button", "btn-quiet", name);
    suBtn.type = "button"; suBtn.id = "cx-su-" + venue;
    suBtn.setAttribute("aria-label", t("cx.signup.open", { venue: name })); suBtn.setAttribute("aria-describedby", tip.id);
    suBtn.addEventListener("click", () => { trackFeature("cx_signup"); window.blave.openExternal(url); });
    ln.appendChild(suBtn);
  });
  p.append(trEl("span", "", t("cx.signup.lead")), ln, tip);
  return p;
}
function cxTiles(L) {
  const w = trEl("div", "cx-pick"), off = !!L.cx.busy;
  if (CXF.paperBound) w.appendChild(trEl("p", "cx-replace", t(HL_ON && !cxHlReplaces() ? "cx.replacePaperHl" : "cx.replacePaper")));
  const group = (gid, labelKey, items, note) => {
    const lab = trEl("p", "cx-grp", t(labelKey)); lab.id = "cx-grp-" + gid;
    if (gid === "crypto" && CX_SU.links.length) { const h = trEl("div", "cx-grph"); h.append(lab, cxSignupRow()); w.appendChild(h); }
    else w.appendChild(lab);
    if (note) { w.appendChild(note); return; }
    const g = trEl("div", "cx-tiles"); g.setAttribute("role", "group"); g.setAttribute("aria-labelledby", lab.id);
    items.forEach(([id, name]) => {
      const b = trEl("button", "cx-tile"); b.type = "button"; b.id = "cx-tile-" + id; b.disabled = off;
      b.appendChild(trEl("span", "n", name)); b.addEventListener("click", () => cxPick(L, id)); g.appendChild(b);
    });
    w.appendChild(g);
  };
  const tw = CXF.acct ? [] : cxTwTiles(CXF.env, window.blave.platform);   // 新增帳戶:台灣期貨組下一版(runtime 對券商新增一律拒收)
  /* Mac 的台灣期貨段:一句講要 Windows,後面接〔改用雲端主機〕開加購框、預選 Windows(QA 0158 P3-10;spec p3-0160 §11)。
     統一的憑證要在自己的 Windows 申請是開通流程的事,這裡不寫 */
  const macTw = () => { const p = trEl("p", "cx-macnote", t("cx.macTw"));
    if (typeof p3Live === "function" && p3Live()) { const b = trEl("button", "btn-quiet hit44", t("cx.macTwGo")); b.type = "button";
      b.addEventListener("click", () => { trackFeature("cx_mac_tw_cloud"); cxModalClose(false); p3OpenAddon(null, p3TierOf("windows", "starter"), undefined, "cloud", undefined, true); });
      p.append(b); }
    return p; };
  const twGroup = () => { if (tw === null) group("tw", "cap.group.tw", [], macTw()); else if (tw.length) { group("tw", "cap.group.tw", tw.map(([id, k]) => [id, t(k)])); if (CXF.env === "local" && window.blave.platform !== "win32") w.appendChild(macTw()); } };
  const twFirst = typeof MKT !== "undefined" && mktTwFirst(MKT.v);   // 主要市場台指期:台灣期貨那組排前面
  if (twFirst) twGroup();
  group("crypto", "cx.group.crypto", cxVenuesFor(CXF.env).map((id) => [id, trVenueLabel(id)]));
  if (!twFirst) twGroup();
  return w;
}
// noName:標題已經是「連接群益期貨／連接統一期貨」的那幾步,頭列只留「換一家」,名字不講第二次(稽核 v052 建議 7)
function cxVenueField(L, noName) {
  if (!CXF.venue || CXF.venue === PAPER) return cxTiles(L);
  const fut = CXF.venue === CAPITAL || CXF.venue === "president" || CXF.venue === "sinopac";
  const off = !!L.cx.busy || (fut && ((typeof CAP !== "undefined" && CXF.env === "cloud" && CAP.busy) || (typeof CAPL !== "undefined" && CXF.venue === CAPITAL && CXF.env === "local" && CAPL.busy)
    || (typeof PRES !== "undefined" && CXF.venue === "president" && PRES.busy) || (typeof SP !== "undefined" && CXF.venue === "sinopac" && SP.busy)));
  const w = trEl("div", "cx-pick"), head = trEl("div", "cx-picked");
  if (!noName) head.appendChild(trEl("span", "n", trVenueLabel(CXF.venue)));
  // 綁著真實帳戶:一次只綁一家,換家要先解除綁定,所以沒有「換一家」(格 7)
  if (!CXF.bound) { const b = trEl("button", "btn-quiet", t("cx.change")); b.type = "button"; b.id = "cx-change"; b.disabled = off; b.addEventListener("click", () => cxUnpick(L)); head.appendChild(b); }
  if (head.children.length) w.appendChild(head);
  return w;
}
// 步驟 1、2:編號 12px mono、不畫圈(spec §2-3)
function cxStep(no) {
  const s = trEl("div", "cx-step"), n = trEl("span", "no", no);
  n.setAttribute("aria-hidden", "true"); s.append(n, trEl("div", "cx-step-b"));
  return s;
}
/* 〔到 X 建金鑰〕:外開那一家的 API 管理頁(main.js open-external,只收 http/https)。步驟 1 常駐 IP 的(Binance、雲端每一家)
   同時把 IP 寫進剪貼簿(同網頁),鈕旁講「IP 已複製」2 秒;IP 還沒查到或查不到時只開頁 */
function cxKeyPageBtn(venue) {
  const w = trEl("div", "cx-chipw cx-kp"), b = trEl("button", "btn-out", t("cx.keyPage", { venue: trVenueLabel(venue) })), said = trEl("span", "cx-said");
  b.type = "button"; b.id = "cx-keypage"; b.appendChild(cxIcon("ext")); said.setAttribute("role", "status");
  b.addEventListener("click", async () => {
    trackFeature("cx_key_page");
    const url = cxKeyUrl(venue); if (url) window.blave.openExternal(url);
    const ip = CXF.env === "cloud" ? cxCloudIp() : venue === BINANCE ? CXF.ip : null;
    if (typeof ip !== "string" || !ip) return;
    try { await navigator.clipboard.writeText(ip); } catch (_) { return; }
    said.textContent = t("cx.ip.copiedOpen");
    setTimeout(() => { if (said.isConnected) said.textContent = ""; }, 2000);
  });
  w.append(b, said);
  return w;
}
// 步驟 1 底下的 IP(Binance 兩個視角、雲端每一家):雲端是主機回報的(不查、沒有「再查一次」);這台電腦查詢中／查不到同一個 chip 殼、灰字
function cxIpSlot(cloud, cip) {
  const f = document.createDocumentFragment();
  if (cloud ? cip : CXF.ip) { f.appendChild(cxIpChip(cloud ? cip : CXF.ip)); return f; }
  const lost = !cloud && !(CXF.ipBusy || CXF.ip === undefined), w = trEl("div", "cx-chipw"), chip = trEl("span", "cx-chip is-empty");
  chip.appendChild(trEl("span", "v", cloud ? t("cx.ip.cloudNone") : lost ? t("cx.ip.noneLong") : t("cx.ip.loading"))); w.appendChild(chip);
  if (lost) { const rb = trEl("button", "btn-quiet", t("cx.ip.retry")); rb.type = "button"; rb.id = "cx-ip-retry"; rb.addEventListener("click", cxIpLookup); w.appendChild(rb); }
  f.appendChild(w);
  if (lost) f.appendChild(trEl("p", "cx-hint", t("cx.ip.fail")));
  return f;
}
// 真實帳戶、這一家要的金鑰還沒填滿:主鈕停用,Enter 也不送
function cxKeysBlank(venue) {
  if (venue === PAPER || venue === CAPITAL || venue === "president" || venue === "sinopac" || venue === HYPERLIQUID) return false;
  return !CXF.apiKey.trim() || !CXF.secret.trim() || !!(CX_VENUES[venue] && CX_VENUES[venue].pass && !CXF.passphrase.trim());
}
// 這台電腦開通中的那一家(統一／群益,沒有別家綁著、對帳器也沒在跑:trSetupOnly);沒有 → null
function cxSetupWip() {
  const st = TR_BAGS.local.st, r = st && st.report;
  return trSetupOnly(st) ? trVenueIds(r).find((id) => trPresWip(r, id) || trCaplWip(r, id) || (typeof trSpWip === "function" && trSpWip(r, id))) || null : null;
}
/* 綁著模擬、自動下單正在跑、選了一家(還沒到驗證碼那一步):主鈕正上方講連上會停掉模擬、先暫停(designer replace-paper A 案)。
   沒在跑就沒有東西可停,不出 */
function cxStopsRun(paperBound, picked, kc, head) { return !!paperBound && !!picked && !kc && head === "running"; }
function cxModalPaint() {
  // 金鑰沒填滿的停用只屬於下面這條;換到群益、統一那幾條不帶過去。框腳的「先用模擬交易」在那幾條也不出(腳由它們自己畫)
  $("cx-go").classList.remove("is-lock"); $("cx-go").disabled = false; $("cx-paper").hidden = true; $("cx-stops").hidden = true;
  if (CXF.venue === CAPITAL && CXF.env === "cloud") return capPaint();   // 群益整個框交給 capital.js
  if (typeof capFootRestore === "function") capFootRestore();
  if (CXF.venue === CAPITAL && CXF.env === "local") {   // 群益本機整個框交給 capital_local.js;第一次進來先找憑證、讀系統地區
    if (!CAPL.started) caplStart();
    return caplPaint();
  }
  if (typeof caplFootRestore === "function") caplFootRestore();
  if (CXF.venue === "president" && CXF.env === "local") {   // 統一整個框交給 president.js;第一次進來先問主行程存了什麼、看 PSCCA
    if (!PRES.started) { PRES.started = true; presResume(); }
    return presPaint();
  }
  if (typeof presFootRestore === "function") presFootRestore();
  if (CXF.venue === "sinopac" && SINOPAC_LOCAL_ON) {   // 永豐整個框交給 sinopac.js(兩個視角);第一次進來先問主行程存了什麼
    if (!SP.started) { SP.started = true; spResume(); }
    return spPaint();
  }
  if (typeof spFootRestore === "function") spFootRestore();
  const L = cxBag(), box = $("cx-body"), go = $("cx-go"), cloud = CXF.env === "cloud";
  // 雲端:框開著時主機停了 → 框不自己關(可能正在貼金鑰),主鈕鎖住、結果那一格講原因;限速不做 app 端計時鎖(主機自己在冷卻)
  const down = cloud && envCloudKind(TR_BAGS.cloud.st) !== "running";
  // picked = 選了一家交易所(磚那一態與模擬送出那一下都不是)
  const venue = CXF.venue, picked = !!venue && venue !== PAPER, locked = !cloud && Date.now() < CXF.lockUntil, hl = venue === HYPERLIQUID, kc = cloud || hl ? CXF.kc : null;
  if (hl && cxHlOld(CXF.res) && CXF.res.ver !== cxHlCloudVer()) CXF.res = null;   // 主機更新完了:那次的拒絕不算數,回到可以按
  const old = hl && !kc && cxHlOld(CXF.res), behind = (cloud && picked && !kc && cxCloudBehind(venue)) || old;
  const blank = !kc && !L.cx.busy && picked && (behind || cxKeysBlank(venue));
  const other = hl && !kc && !behind ? cxHlOther() : null;
  const off = L.cx.busy || (venue === BINANCE && locked) || down || behind || !!other || (!!kc && !kcReady(kc));
  // 綁著模擬、連 Hyperliquid:留得下來就講會留著,留不下來就照其他交易所講會取代
  const paperHl = hl && CXF.paperBound && !CXF.bound && !other ? (cxHlBeside() ? "stays" : cxHlReplaces() ? "replaced" : null) : null;
  const stops = cxStopsRun(CXF.paperBound && (!hl || paperHl === "replaced"), picked, !!kc, envHeadState(L.st, Date.now()));
  const cip = cloud ? cxCloudIp() : null;
  const sig = LANG + "|" + JSON.stringify([CXF.env, CXF.bound, CXF.paperBound, CXF.acct, venue, CXF.hl, L.cx, cloud ? cip : CXF.ip === undefined ? "?" : CXF.ip, CXF.ipBusy, CXF.res && [CXF.res.code, CXF.res.detail, CXF.res.expired], kc && kc.view, locked, down, behind, other, paperHl, stops, HL_ON && CXF.paperBound && cxHlReplaces(), cxHlFeeSays(), picked ? 0 : CX_SU.links]);
  // 等的時候圓環在字前(同 app.js 更新鈕);只在字換了才重組——輪詢重畫不能重啟圓環的動畫
  // 已綁定的真實帳戶:主鈕跟入口同一個字「換金鑰」(一次只綁一家,「連接帳戶」會被讀成再接一家);磚那一態沒有主鈕
  // 驗證碼那一步:主鈕就是這一步的動作「確認」,送的時候圓環在字前
  const goLabel = kc ? t("cx.kc.ok") : L.cx.busy ? t("cx.connecting") : CXF.hlChg ? t("tr.unbind") : hl ? t(CXF.bound && !CXF.hlRe ? "cx.hl.renewGo" : "cx.hl.go") : CXF.bound ? t("cx.changeKey") : CXF.acct ? t("macct.addOk") : t("cx.connect");
  go.hidden = !kc && !picked;
  if (hl && CXF.hl) go.hidden = true;   // 等瀏覽器簽名那一態沒有主鈕
  const hlTitle = CXF.hlChg ? "cx.hl.changeTitle" : CXF.hlRe ? "cx.hl.reconnectTitle" : "cx.hl.renewTitle";
  $("cx-cancel").textContent = t(CXF.hlChg ? "set.close" : "del.cancel");
  $("cx-title").textContent = kc ? t("cx.kc.title") : CXF.acct ? (CXF.acct.kind === "add" ? t("macct.addTitle") : t(hl ? hlTitle : "macct.rekeyTitle", { name: CXF.acct.a.name })) : hl && CXF.bound ? (CXF.hlChg ? t("cx.hl.change") : t(hlTitle, { name: trVenueLabel(HYPERLIQUID, true) })) : t("cx.title");   // 框的名稱(aria-labelledby)跟著這一步換
  if (go.textContent.trim() !== goLabel || !!go.querySelector(".spin16") !== !!L.cx.busy) {
    go.textContent = "";
    if (L.cx.busy) { const sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); go.append(sp, " "); }
    go.append(goLabel);
    if (hl && !kc && !L.cx.busy && !CXF.hlChg) go.append(cxIcon("ext"));
  }
  go.setAttribute("aria-disabled", off ? "true" : "false"); go.classList.toggle("is-busy", !!L.cx.busy); go.classList.toggle("is-lock", !!kc && !kcReady(kc));
  if (blank) {   // 真 disabled:按了也沒有原因可講。焦點在鈕上時(連接失敗清了欄位)退到第一個空欄,不掉到 body
    const refocus = document.activeElement === go;
    go.disabled = true;
    if (refocus) { const e = [["cx-api", "apiKey"], ["cx-secret", "secret"], ["cx-pass", "passphrase"]].find(([id, k]) => $(id) && !CXF[k].trim()); if (e) $(e[0]).focus(); }
  }
  // 框腳的模擬(格 1、4):綁著任何一種都不出(綁著模擬時框頂一句講會被取代);驗證碼那一步不出;送出中停用(格 5)
  const pb = $("cx-paper"); pb.hidden = !!kc || CXF.bound || CXF.paperBound || !!CXF.acct; pb.disabled = !!L.cx.busy || down;
  box.setAttribute("aria-busy", L.cx.busy ? "true" : "false");
  // 雲端的五處差異之 1、4:標題列灰底 +「雲端」記號;鈕正上方講目的地(選了一家才有目的地)
  $("cx-modal").querySelector(".modal-head").classList.toggle("cloud", cloud);
  $("cx-env").hidden = !cloud; $("cx-env").textContent = cloud ? t("env.cloud") : "";
  // 這台電腦的統一／群益開通中、改選了別家:連上會把開通中那家擠掉(金鑰、憑證設定一起刪),鈕正上方先講(Wei 11-06)
  const wip = !cloud && picked ? cxSetupWip() : null, cancels = !!wip && venue !== wip;
  $("cx-where").hidden = CXF.hlChg || (!(cloud && picked) && !cancels);
  $("cx-where").textContent = cloud && picked ? t("tr.cloud.footWhere", { where: t("env.cloud"), money: envMoneyText("real"), venue: trVenueLabel(venue, true) })
    : cancels ? trUbSay("cx.cancelSetup", { venue: trPadLatin(trVenueLabel(wip, true)) }) : "";
  $("cx-stops").hidden = !stops; $("cx-stops").textContent = stops ? t("cx.replacePaperRun") : "";
  if (L.sig.cxm === sig && box.firstChild) return;
  L.sig.cxm = sig;
  const hadId = box.contains(document.activeElement) ? document.activeElement.id : null;
  box.textContent = "";
  if (kc) {
    box.appendChild(kcStep(kc, L.cx.busy, cxConnect, () => kcGo(go, CXF.kc, L.cx.busy || down)));
    if (down) { const p = trEl("p", "plan-err"), m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); p.append(m, trEl("span", "", t("side.stopped"))); box.appendChild(p); }
    const back = hadId && $(hadId); if (back && !back.disabled) back.focus();
    return;
  }
  if (!(hl && CXF.bound)) box.appendChild(cxVenueField(L));   // 續期:標題講過是哪一個,不再出交易所那一行
  if (behind) {   // 主機的 lib 還沒開閘:不出金鑰欄(送了也綁不起來),講先更新、出更新鈕(同網頁 cxBitgetUpdate)
    const p = trEl("p", "ps-next", (hl ? t("cx.hl.updCloud") : t("cx.venueUpdate", { venue: trVenueLabel(venue, true) })) + " "), b = trEl("button", "btn-quiet", t("up.cloud.go"));
    b.type = "button"; b.dataset.fk = "cx-upd";
    b.addEventListener("click", () => upCloudUpdate(b));
    if (upcRingOn("cx-upd")) btnBusy(b, true);   // 刷新那一輪會重畫這個框:環照記號畫回來
    p.appendChild(b); box.appendChild(p);
  }
  else if (CXF.hlChg) cxHlChgBody(box);
  else if (hl) cxHlBody(box, L, paperHl === "stays" ? "cx.hl.paperStays" : paperHl && !stops ? "cx.replacePaper" : null);
  else if (picked) {
    // 步驟 1:建金鑰(StockCoin 沒有那顆)、權限句;Binance 再接白名單那句與 IP。這台電腦的其他家被拒才帶(spec §4);
    // 雲端每一家都常駐(Wei 11-10:雲端寫入前不查非 Binance 金鑰,被拒那一刻等不到;OKX 沒綁 IP 的交易金鑰閒置 14 天會被刪)
    const s1 = cxStep("1"), b1 = s1.lastChild;
    if (cxKeyUrl(venue)) b1.appendChild(cxKeyPageBtn(venue));
    const perm = t(cxPermKey(venue));
    if (venue === BINANCE || cloud) {
      b1.appendChild(trEl("p", "cx-hint is-ink2", cxJoin(perm, t(cloud ? "cx.ip.lineCloud" : "cx.ip.line"))));
      b1.appendChild(cxIpSlot(cloud, cip));
    }
    else b1.appendChild(trEl("p", "cx-hint is-ink2", perm));
    box.appendChild(s1);
    const s2 = cxStep("2"), b2 = s2.lastChild;
    const fld = (id, label, key, hint) => {
      const l = trEl("label", "fld"); l.appendChild(trEl("span", "fld-l", label));
      const i = trEl("input", "f-input"); i.id = id; i.type = "password"; i.autocomplete = "off"; i.spellcheck = false; i.setAttribute("autocapitalize", "off");
      i.value = CXF[key]; i.readOnly = !!L.cx.busy;
      i.addEventListener("input", () => { CXF[key] = i.value; cxModalPaint(); });   // 簽章不含金鑰:只更新主鈕,不重畫欄位
      i.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); cxConnect(); } });
      l.appendChild(i);
      if (hint) { const h = trEl("p", "cx-hint", hint); h.id = id + "-hint"; i.setAttribute("aria-describedby", h.id); l.appendChild(h); }
      b2.appendChild(l);
    };
    fld("cx-api", t("cx.apiKey"), "apiKey"); fld("cx-secret", t("cx.secretKey"), "secret");
    // OKX 的 Passphrase 是建立 API 金鑰時自己設的那組:最常見的錯是填成登入密碼(設計稽核 005 第 10 條)
    if (CX_VENUES[venue].pass) fld("cx-pass", t("cx.passphrase"), "passphrase", venue === "okx" ? t("cx.passHint") : t("cx.passHintV", { venue: trVenueLabel(venue, true) }));
    // StockCoin 目前只讀得到合約帳戶,這句只對它講(同網頁 cx_note_stockcoin)
    if (venue === "stockcoin") b2.appendChild(trEl("p", "cx-hint", t("cx.note.stockcoin")));
    // 新增帳戶:名稱,沒填就用淡字那個預設名(機器配 id;名字照 api clean_name 清過才送,同網頁 cxAcctName)
    if (CXF.acct && CXF.acct.kind === "add") {
      const l = trEl("label", "fld"), i = trEl("input", "f-input"); l.appendChild(trEl("span", "fld-l", t("macct.name")));
      i.id = "cx-acct-name"; i.type = "text"; i.maxLength = 20; i.autocomplete = "off"; i.spellcheck = false; i.placeholder = trAcctDefaultName((TR_BAGS[CXF.env].st || {}).report, venue); i.value = CXF.acctName; i.readOnly = !!L.cx.busy;
      i.addEventListener("input", () => { CXF.acctName = i.value; });
      i.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); cxConnect(); } });
      l.appendChild(i); b2.appendChild(l);
    }
    // Bitget 只開了一種帳戶類型:送出前先講另一種會被拒(兩種都開就不講)
    if (venue === "bitget" && BITGET_VERIFIED_MODES.length === 1) b2.appendChild(trEl("p", "cx-hint", BITGET_VERIFIED_MODES[0] === "classic" ? t("cx.note.bitgetClassicOnly") : t("cx.note.bitgetUtaOnly")));
    // 金鑰去向:整句是提示泡的觸發點(canon › Tooltip:hover 與鍵盤 focus 都出、Esc 收,app.js tipEsc 靠 aria-describedby 認)。雲端的五處差異之 3
    const kp = trEl("p", "cx-hint cx-keyat"), tw = trEl("span", "cx-tipw"), tg = trEl("span", "mp-tip", t(cloud ? "cx.fact.keyCloud" : "cx.fact.key")), tip = trEl("span", "tip", t(cloud ? "cx.leadCloud" : "cx.lead"));
    tg.tabIndex = 0; tg.id = "cx-keyat"; tip.id = "cx-store"; tip.setAttribute("role", "tooltip"); tg.setAttribute("aria-describedby", tip.id);
    tw.append(tg, tip); kp.appendChild(tw); b2.appendChild(kp);
    box.appendChild(s2);
  }
  const slot = trEl("div", ""); slot.setAttribute("role", "status"); box.appendChild(slot);
  const msg = down ? t("side.stopped") : old ? null : other ? cxHlOtherText(other) : (picked || (cloud && venue === PAPER)) && CXF.res ? (hl ? cxHlText(CXF.res) : cxChkText(CXF.res)) : L.cx.err;
  const calm = !down && CXF.res && (cloud ? cxCalm(CXF.res) : (CXF.res.code === "RATE_LIMITED" && venue === BINANCE) || cxGateSlow(CXF.res));
  if (msg) {
    const p = trEl("p", "plan-err" + (calm ? " is-calm" : "")), m = trEl("span", "fault-mark"), s = trEl("span", "", msg);
    m.setAttribute("aria-hidden", "true");
    // 同一個訊息槽(canon copy #5):錯誤句下一行接白名單那句與 IP;查不到 IP 就不接
    const ipx = !down && !hl && cxIpAddFor(CXF.res, venue, cloud) ? CXF.ip : null;
    if (ipx) s.append(trEl("span", "cx-ipadd", t("cx.chk.ipAdd")), cxIpChip(ipx));
    p.append(m, s); slot.appendChild(p);
    if (!down && !calm && CXF.res) cxBindErr(box, p, CXF.res.code);
  }
  // 真錢的等待(交易所做簽名讀取要 2–8 秒):同一個槽講在等什麼,不加記號、不加第二個圓環;模擬送出那一下只講連接中
  else if (L.cx.busy && !cloud && picked && !hl) slot.appendChild(trEl("p", "cx-manual-note", t("cx.gate.checking", { venue: trVenueLabel(venue, true) })));
  else if (L.cx.busy && venue === PAPER) slot.appendChild(trEl("p", "cx-manual-note", t("cx.connecting")));
  const back = hadId && $(hadId); if (back && !back.disabled) back.focus(); else if (hadId) cxFocusStart();
}
/* ── Hyperliquid:用錢包連接(spec hyperliquid-trading §3.8;主行程 hyperliquid_local.js)──
   沒有欄位:一句前提、一顆主鈕 → 機器產生 API 錢包、系統瀏覽器開簽章頁 → 框停在等待(可〔打開授權頁〕)。
   這台電腦的結果問主行程(hlState);雲端的結果在簽章頁與主機回報,第一次綁等回報出現那個帳戶就關框 */
function cxHlChgBody(box) {
  box.appendChild(trEl("p", "cx-hint is-ink2", t(CXF.env === "cloud" ? "cx.hl.changeNoteCloud" : "cx.hl.changeNoteLocal")));
  const ol = trEl("ol", "pres-todo");
  ["cx.hl.change1", "cx.hl.change2", "cx.hl.change3"].forEach((k) => ol.appendChild(trEl("li", "", t(k))));
  box.appendChild(ol);
}
// 〔換錢包〕框的主鈕:接現有的解除流程(先關這框,解除框關掉時焦點回到開框的那顆鈕)
function cxHlUnbind() {
  if (ENV.cur !== CXF.env || $("cx-go").getAttribute("aria-disabled") === "true") return;
  const o = cxOpener, id = CXF.acct ? CXF.acct.a.id : undefined;
  cxModalClose(false); trUnbind(o, id);
}
function cxHlBody(box, L, paper) {   // paper = 「策略會留在模擬帳戶」「會取代模擬帳戶」那一句的 key;在跑時換成主鈕上方那句(cx-stops)
  if (!CXF.hl) {
    if (paper) box.appendChild(trEl("p", "cx-hint is-ink2", t(paper)));
    box.appendChild(trEl("p", "cx-hint is-ink2", t("cx.hl.note")));
    if (cxHlFeeSays()) box.appendChild(trEl("p", "cx-hint is-ink2", t("cx.hl.fee"))); return;
  }
  const w = trEl("p", "cx-manual-note"), sp = trEl("span", "spin16"), b = trEl("button", "btn-quiet", t("cx.hl.reopen"));
  sp.setAttribute("aria-hidden", "true"); b.type = "button"; b.id = "cx-hl-reopen";
  b.addEventListener("click", () => window.blave.hlReopen(CXF.env));
  w.setAttribute("role", "status"); w.append(sp, " ", t("cx.hl.wait")); box.append(w);
  const p = trEl("p", "cx-hint"); p.appendChild(b); box.appendChild(p);
}
/* 只能連一個帳戶、已經連著別的(Wei 12-22):按之前就講先解除哪一家、鎖主鈕;伺服器與這台電腦的下單程式各自再擋。回那一家的 id 或 null。
   能不能再加:雲端看 api 的 multi_account(Windows 主機沒有多帳戶,一律不能),這台電腦看 account_status 的名單;還沒問到不擋。
   只連著模擬帳戶時,Linux 雲端連上直接取代(Wei 12-22)、不擋;Windows 雲端、已有多帳戶設定的雲端、這台電腦,下單程式不取代,照擋(runtime _admit_add) */
const cxHlWin = () => { const st = cxBag().st; return CXF.env === "cloud" && typeof capIsWindows === "function" && capIsWindows(st && st.report, (st && st.cloud) || {}) === true; };
function cxHlOther() {
  if (cxHlAccount() !== "new") return null;
  const cloud = CXF.env === "cloud", st = cxBag().st, r = st && st.report, m = ((cloud && st && st.cloud) || {}).multi_account, win = cxHlWin();
  if (cloud ? !win && (!m || m.can_add || m.reason === "ACCOUNT_LIMIT") : TR_ACCT_API.ok !== false) return null;
  const ids = trVenueIds(r).concat(trAcctList(r).map((a) => trAcctVenue(a.id)));
  return ids.find((id) => id !== PAPER) || (ids.length && (!cloud || win || trMulti(r)) ? PAPER : null);
}
// 連上之後模擬帳戶留得下來:這個人能有第二個帳戶,而且下單程式開得了
function cxHlBeside() {
  const st = cxBag().st, r = st && st.report;
  return CXF.env === "cloud" ? !cxHlWin() && trAcctCanAddCloud(r, st && st.cloud, "running") : trAcctCanAddLocal(r, TR_ACCT_API.ok);
}
// 連上會取代模擬帳戶:只有 Linux 雲端、單帳戶。還沒問到能不能多帳戶也算(講會留著、結果被取代並暫停比較糟)
const cxHlReplaces = () => CXF.env === "cloud" && !trMulti(cxBag().st && cxBag().st.report) && !cxHlOther() && !cxHlBeside();
// 只能一個帳戶時占著的那一家(真的優先於模擬)
const cxHlHeld = () => { const ids = trVenueIds(cxBag().st && cxBag().st.report); return ids.find((id) => id !== PAPER) || ids[0] || null; };
const cxHlOtherText = (v) => { const k = CXF.env === "cloud" ? "cx.hl.otherCloud" : "cx.hl.otherLocal"; return v === PAPER ? t(k + "Paper") : trUbSay(k, { name: trUbVenue(v) }); };
// 主行程的代號 → 一句話。帳戶類拒收照帳戶那組(同一句),簽章頁也會出現的照簽章頁的字
const CX_HL_TEXT = { NO_SEAL: "sp.err.noSeal", SEAL_UNAVAILABLE: "sp.err.noSeal", STORE_UNREADABLE: "sp.err.noSeal", NO_LOGIN: "cx.hl.login", EMAIL_REQUIRED: "cx.hl.noEmail", APP_SECRET_REQUIRED: "conn.expired", INVALID_CREDENTIALS: "conn.expired",
  MODE_UNSUPPORTED: "cx.hl.closed", UNAVAILABLE: "cx.hl.closed", EXPIRED: "cx.hl.expired",
  DAEMON_DOWN: "cx.down", TIMEOUT: "cx.chk.engineTimeout", RATE_LIMITED: "tr.cloud.tooSoon", UNKNOWN: "cx.hl.noKey", BAD_ARGS: "cx.hl.noKey", REPLACED: "cx.hl.noKey", DUPLICATE: "cx.hl.noKey", NETWORK_MISMATCH: "cx.hl.noKey" };
// 簽完名才被拒(只有這台電腦這一條會回):鏈上已經授權,原因後面接去哪裡撤
const CX_HL_REFUSED = { MODE_UNSUPPORTED: "cx.hl.mode", NOT_MAIN_ACCOUNT: "cx.hl.notMain", MAIN_CHANGED: "cx.hl.mainChanged", SAME_ACCOUNT: "cx.hl.same", NO_ACCOUNT: "cx.hl.noAccount", WALLET_MISMATCH: "cx.hl.wallet" };
// 雲端:開框時旗標說夠新(旗標整台主機一個,已連著的版本夠續期、不夠再加一個),按了才被主機說太舊。跟開框就知道太舊同一態:給〔立即更新〕、主鈕停用(同網頁 hlOld)
const cxHlOld = (r) => CXF.env === "cloud" && CXF.venue === HYPERLIQUID && !!r && !r.refused && ((r.detail || {}).refused || r.code) === "UPDATE_WORKSPACE";
const cxHlCloudVer = () => ((TR_BAGS.cloud.st && TR_BAGS.cloud.st.cloud) || {}).config_version || null;
function cxHlText(r) {
  const c = (r && r.code) || "UNKNOWN", d = (r && r.detail) || {};
  if (r && r.refused) {
    const held = c === "SINGLE_ONLY" ? cxHlHeld() : null;   // 去簽名的時候綁了別家
    const why = held ? cxHlOtherText(held) : c === "SINGLE_ONLY" ? trAcctRefuseText({ error: c }, "save") : t(Object.prototype.hasOwnProperty.call(CX_HL_REFUSED, c) ? CX_HL_REFUSED[c] : "cx.hl.unknown");
    return r.name ? why + (LANG === "zh" ? "" : " ") + t(c === "WALLET_MISMATCH" ? "cx.hl.revokeFrom" : "cx.hl.revokeAt", { name: r.name }) : why;
  }
  if (c === "OTHER_ACCOUNT_BOUND" && d.venue) return cxHlOtherText(d.venue);
  if ((d.refused || c) === "SINGLE_ONLY" || c === "OTHER_ACCOUNT_BOUND") { const v = cxHlHeld(); if (v) return cxHlOtherText(v); }
  if ((d.refused || c) === "MODE_UNSUPPORTED" && CXF.env === "cloud") return t("cx.hl.updCloud");   // 那台主機的程式還鎖著(太舊),更新了才有
  if ((d.refused || c) === "UPDATE_WORKSPACE") return t(CXF.env === "cloud" ? "cx.hl.updCloud" : "cx.hl.updLocal");
  if (Object.prototype.hasOwnProperty.call(CX_HL_TEXT, c)) return t(CX_HL_TEXT[c]);
  if (trAcctRefuse(d.refused || c)) return trAcctRefuseText({ error: d.refused || c }, "save");
  return trSendError({ error: c, kind: c === "UNKNOWN_RESULT" ? "unknown" : "undelivered", machineState: d.machineState, team: d.team }, "connect", CXF.env) || t("side.stopped");
}
// 送哪個帳戶:〔新增帳戶〕與第一次綁都是 "new"(Wei 12-22),續期是那個帳戶自己的 id
const cxHlFeeSays = () => HL_ON && CXF.venue === HYPERLIQUID && !CXF.hl && cxHlAccount() === "new" && trHlFee(CXF.env).on;   // 連之前先講 Blave 費:只有新連接(續期、換錢包那幾個框不出)
const cxHlAccount = () => (CXF.acct ? (CXF.acct.kind === "rekey" ? CXF.acct.a.id : "new") : CXF.bound ? HYPERLIQUID : "new");
const cxHlHave = (st) => JSON.stringify([trVenueIds(st && st.report).filter((v) => trAcctVenue(v) === HYPERLIQUID), trAcctList(st && st.report).map((a) => a.id).filter((v) => trAcctVenue(v) === HYPERLIQUID)]);
const CXHL = { timer: null, had: "" };
// 〔續期〕／〔重新連接〕:開框就直接送,不多按一下(同網頁);〔換錢包〕停在框裡;送不了的(主機沒在跑、程式太舊)停在表單
function cxHlOpen(opener, a) {
  if (a) trAcctKeyOpen(opener, a); else cxModalOpen(opener, HYPERLIQUID);
  if (!$("cx-scrim").hidden && CXF.venue === HYPERLIQUID && CXF.bound && !CXF.hlChg && !(CXF.env === "cloud" && cxCloudBehind(HYPERLIQUID))) cxConnect();
}
async function cxConnectHl() {
  const L = cxBag(), env = CXF.env, acct = CXF.acct, kc0 = CXF.kc, own = CXF.own;
  if (L.cx.busy || CXF.hl || ENV.cur !== env || (kc0 && !kcReady(kc0)) || (env === "cloud" && envCloudKind(TR_BAGS.cloud.st) !== "running")) return;
  const had = cxHlHave(L.st), account = cxHlAccount(), mine = () => !$("cx-scrim").hidden && CXF.env === env && CXF.venue === HYPERLIQUID && CXF.acct === acct && CXF.own === own;
  L.cx = { busy: true, err: null, retest: false }; CXF.res = null; cxModalPaint();
  const go = (code) => window.blave.hlConnect({ env, account, keyChangeCode: code || undefined, owner: own });
  let r = null, expired = false;
  try {
    r = await go(kc0 && kc0.code);
    if (r && r.code === "KEY_CHANGE_CODE_EXPIRED") { expired = true; r = await go(null); }
  } catch (_) { }
  L.cx.busy = false;
  if (cxLost(r, own) || !mine()) return;
  L.sig.cxm = null;
  if (kc0 && CXF.kc !== kc0 && !(r && r.code === "OK")) return cxModalPaint();   // 送碼途中退回了表單:沒過的結果不上畫面
  CXF.res = Object.assign({ detail: {} }, r && typeof r.code === "string" ? r : { code: "UNKNOWN" }, { expired });
  CXF.kc = kcNext(kc0, CXF.res);
  if (CXF.kc) { CXF.res = null; srSay(kcSay(CXF.kc.view)); cxModalPaint(); kcFocus(CXF.kc); return; }
  if (CXF.res.code === "OK") {
    CXF.res = null; CXF.hl = true; CXHL.had = had; srSay(t("cx.hl.wait")); cxModalPaint(); $("cx-hl-reopen").focus();
    clearInterval(CXHL.timer); CXHL.timer = setInterval(cxHlTick, 2000); return;
  }
  if (acct && acct.kind === "add") trAcctRefuseTrack({ error: CXF.res.detail.refused || CXF.res.code });
  if (cxHlOld(CXF.res)) CXF.res.ver = cxHlCloudVer();
  srSay(cxHlText(CXF.res)); cxModalPaint(); (document.querySelector('#cx-body [data-fk="cx-upd"]') || $("cx-go")).focus();
}
async function cxHlTick() {
  if ($("cx-scrim").hidden || CXF.venue !== HYPERLIQUID || !CXF.hl) { clearInterval(CXHL.timer); return; }
  const env = CXF.env, acct = CXF.acct, L = cxBag();
  if (env === "cloud") {   // 續期看不出來(帳戶本來就在):框留著,結果看簽章頁
    if (CXF.own === trOwnerEp(L) && cxHlHave(L.st) !== CXHL.had) cxHlDone(acct, null, env);
    return;
  }
  let s = null; try { s = await window.blave.hlState(); } catch (_) { }
  if (!s || $("cx-scrim").hidden || !CXF.hl || CXF.env !== env || CXF.acct !== acct || !CXF.hl) return;
  if (s.phase === "bound") return cxHlDone(acct, s.account, env);
  if (s.phase !== "refused" && s.phase !== "expired") return;
  clearInterval(CXHL.timer);
  CXF.hl = false; CXF.res = s.phase === "expired" ? { code: "EXPIRED", detail: {} } : { code: s.code || "UNKNOWN", detail: {}, refused: true, name: s.name };
  srSay(cxHlText(CXF.res)); L.sig.cxm = null; cxModalPaint(); $("cx-go").focus();
}
function cxHlDone(acct, account, env) {
  const L = TR_BAGS.local, C = TR_BAGS.cloud;
  clearInterval(CXHL.timer);
  if (acct) { trackFeature("cx_real_ok"); return cxAcctDone(env === "cloud" ? C : L, acct, HYPERLIQUID, { account }, env); }
  if (env === "local") { L.api.tradeSend("retest_accounts", {}).catch(() => {}); return cxConnected(); }
  trackFeature("cx_real_ok"); srSay(t("cx.connected")); C.sig = {}; cxModalClose(true); trPaint(); trPollSoon(1500);
}
/* 交易所說是哪一格的錯(金鑰被拒、格式不對、密鑰錯)→ 那一格的 id。錯誤句綁到那一格(aria-describedby＋aria-invalid),讀屏停在欄位上念得到原因;
   送出後焦點落哪一格也照這張表(cxConnect) */
const CX_BAD_FIELD = { BAD_SECRET: "cx-secret", IP_OR_KEY: "cx-api", BAD_KEY_FORMAT: "cx-api" };
function cxBindErr(box, p, code) {
  const id = Object.prototype.hasOwnProperty.call(CX_BAD_FIELD, code) ? CX_BAD_FIELD[code] : null, f = id ? box.querySelector("#" + id) : null;
  if (!f) return null;
  p.id = "cx-err"; f.setAttribute("aria-invalid", "true");
  f.setAttribute("aria-describedby", [f.getAttribute("aria-describedby"), p.id].filter(Boolean).join(" "));
  return f;
}
function cxWire() {
  $("cx-cancel").addEventListener("click", cxDismiss);
  $("cx-close").addEventListener("click", cxDismiss);
  $("cx-go").addEventListener("click", cxConnect);
  $("cx-paper").addEventListener("click", cxPaperGo);
  $("cx-scrim").addEventListener("mousedown", (e) => { if (e.target === $("cx-scrim")) { e.preventDefault(); cxDismiss(); } });   // 驗證碼那一步點框外 = 退回表單(金鑰留著),同取消;擋掉預設才不會把剛給的焦點落回 body
  $("cx-scrim").addEventListener("keydown", (e) => trapTab(e, $("cx-modal")));   // Esc 在 app.js 的 escTop(document 層)
  // 重查結果:開場拿一次,之後主行程有變就推過來(設定分頁帳戶那一列)
  const onBn = (st) => { CXF.bn = st && typeof st === "object" ? st : null; trRepaint(); };   // 標題列、切換器那格、設定分頁帳戶列都看它
  if (typeof window.blave.binanceState === "function") window.blave.binanceState().then(onBn).catch(() => {});
  if (typeof window.blave.onBinanceState === "function") window.blave.onBinanceState(onBn);
}
function cxSendFail(res) {
  const e = res && res.error ? String(res.error) : "", k = trErrorKind(e), L = TR_BAGS.local;
  if (k === "unknown") return t("tr.cmdUnknown");
  if (e === "DAEMON_DOWN" || !L.st || !L.st.alive) return t("cx.down");
  return k === "rejected" ? t("tr.cmdRejected", { err: e.slice(0, 200) }) : t("cx.sendFail", { err: e.slice(0, 200) || "—" });
}
async function cxConnected(say) {
  const L = TR_BAGS.local;
  trackFeature(CXF.venue === PAPER ? "cx_paper_ok" : "cx_real_ok");
  srSay(say || t("cx.connected"));
  try { L.st = await L.api.tradeStatus(); } catch (_) { }   // 輪詢會補
  L.sig = {}; cxModalClose(true); trPaint(); trPollSoon(1500);
}
/* Binance:金鑰交給主行程查權限(沒有交易權限的 key 不存),過了才由主行程送進 daemon。這裡只拿到代號。
   沒通過 = 沒有儲存;欄位怎麼處理照 spec §5.3(Secret 貼錯才清 Secret,其餘保留內容)。 */
async function cxConnectBinance() {
  const L = TR_BAGS.local;
  if (Date.now() < CXF.lockUntil) return;
  L.cx = { busy: true, err: null, retest: false }; CXF.res = null; cxModalPaint();
  let r = null; try { r = await window.blave.binanceConnect(CXF.apiKey.trim(), CXF.secret.trim()); } catch (_) { }   // 主行程沒回
  L.cx.busy = false;
  if ($("cx-scrim").hidden) { cxForget(); return; }   // 檢查期間用戶關了框:結果不上畫面(存了的話輪詢會帶出已連接)
  if (r && r.ok) { cxForget(); return cxConnected(); }
  CXF.res = r && typeof r.code === "string" ? r : { code: "UNKNOWN" };
  if (CXF.res.code === "BUSY") CXF.res = null;
  if (CXF.res && CXF.res.code === "RATE_LIMITED") {   // 鎖主鈕(429:60 秒 / 418:5 分鐘),不顯示倒數;時間到自己解開
    CXF.lockUntil = Date.now() + Math.min(Math.max(Number(CXF.res.lockMs) || 60000, 1000), 600000);
    clearTimeout(CXF.lockTimer); CXF.lockTimer = setTimeout(() => { if (!$("cx-scrim").hidden) cxModalPaint(); }, CXF.lockUntil - Date.now() + 50);
  }
  if (CXF.res && CXF.res.code === "BAD_SECRET") CXF.secret = "";
  if (CXF.res) srSay(cxChkText(CXF.res));
  L.sig.cxm = null; cxModalPaint();
  const c = CXF.res && CXF.res.code, f = (Object.prototype.hasOwnProperty.call(CX_BAD_FIELD, c) && $(CX_BAD_FIELD[c])) || $("cx-go");
  if (f) f.focus();
}
/* 雲端(S5):兩種都走主行程的 cloud-connect(金鑰只有這一條路;名字與形狀在主行程決定)。**不從這台電腦查 Binance**——
   白名單設成雲端 IP 的好金鑰從這裡查必定被拒;權限由雲端主機寫入前自己查。結果畫在框內那一格,框不關;
   成功才關框,onboard 換成「已存到、等回報」(ack 說的是金鑰寫進去了,帳戶讀不讀得到是下一份報告的事)。 */
async function cxConnectCloud() {
  const C = TR_BAGS.cloud;
  if (envCloudKind(C.st) !== "running") { cxModalPaint(); return; }
  const kc0 = CXF.kc;
  if (kc0 && !kcReady(kc0)) return;   // 碼沒滿 6 位(或沒有碼可輸):主鈕停用,Enter 也不能用空欄位重送金鑰
  const venue = CXF.venue, acct = CXF.acct, own = CXF.own;
  if (acct && venue === PAPER) return;
  C.cx = { busy: true, err: null, retest: false }; CXF.res = null; cxModalPaint();
  // 帳戶模式(M8):驗證碼前後兩趟都帶同一個 account(與新增的名稱);開框那一刻定,不在途中換
  const acctArgs = acct ? Object.assign({ account: acct.kind === "add" ? "new" : acct.a.id }, acct.kind === "add" ? { name: trAcctNameClean(CXF.acctName) || trAcctDefaultName((C.st || {}).report, venue) } : {}) : {};
  // 每一趟主行程都鑄新的 request_id(關卡擋下時 api 沒佔那顆);碼過期 = 不帶碼再送一次,讓 api 寄新的一組
  const go = (code) => window.blave.cloudConnect(Object.assign(venue === PAPER ? { venue: "paper" } : { venue, apiKey: CXF.apiKey, secret: CXF.secret, passphrase: CXF.passphrase }, acctArgs, { keyChangeCode: code || undefined, lang: LANG }), own);
  let r = null, expired = false;
  try {
    r = await go(kc0 && kc0.code);
    if (r && r.code === "KEY_CHANGE_CODE_EXPIRED") { expired = true; r = await go(null); }
  } catch (_) { }
  C.cx.busy = false;
  if (cxLost(r, own) || CXF.own !== own) return;   // 後者:換了人或換了主機之後又開了新的框,這一趟的結果跟它無關(也不清它的欄位)
  if ($("cx-scrim").hidden || CXF.env !== "cloud" || CXF.acct !== acct) { cxForget(); return; }   // 等的時候用戶關了框(或關了又開成別的帳戶模式):結果不上畫面(寫進去的話下一份報告會帶出已連接)
  // 送碼途中退回了表單:沒過的結果不上畫面;過了照走(金鑰已經存了)
  if (kc0 && CXF.kc !== kc0 && !(r && r.ok)) { C.sig.cxm = null; cxModalPaint(); return; }
  if (r && r.ok && acct) { kcNext(kc0, { code: "OK" }); cxForget(); trackFeature("cx_real_ok"); ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_BURST_MS, TR_BURST_MAX_MS); return cxAcctDone(C, acct, venue, r, "cloud"); }
  if (r && r.ok) {
    kcNext(kc0, { code: "OK" });
    cxForget();
    trackFeature(venue === PAPER ? "cx_paper_ok" : "cx_real_ok");
    C.cxSaved = { venue, code: r.code, detail: r.detail || {}, at: Date.now() };
    ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_BURST_MS, TR_BURST_MAX_MS);   // S5 那段等待同一種形狀:連上之後等主機把交易所帶進回報
    // 模擬:直接講已連接(畫面已經是下單設定的骨架);真實交易所講已存、正在等主機確認
    srSay(venue === PAPER ? t("cx.connected") : (venue === BINANCE ? t("tr.cloud.cxSavedBn") : t("tr.cloud.cxSavedV", { venue: trVenueLabel(venue, true) })) + " " + t("tr.cloud.cxWaiting"));
    C.sig = {}; cxModalClose(true); trPaint(); trPollSoon(1500);
    return;
  }
  CXF.res = r && typeof r.code === "string" ? Object.assign({}, r, { expired }) : { code: "UNKNOWN", detail: {} };
  if (CXF.res.code === "BAD_SECRET") CXF.secret = "";
  // 帳戶類拒收(名單、上限、ACCOUNT_MISMATCH…;機器回的原句):照帳戶那組句子講,新增被拒記 macct_refused
  // 被 api accounts.gate 擋下(detail.refused,cloudcmd ACCOUNT_GATE_CODES)也走這裡:不落「指令沒有送到」
  const acctWhy = CXF.res.detail ? CXF.res.detail.refused || CXF.res.detail.error : "";
  if (acct && trAcctRefuse(String(acctWhy || ""))) {
    if (acct.kind === "add") trAcctRefuseTrack(Object.assign({}, CXF.res, { error: acctWhy }));
    C.cx.err = trAcctRefuseText(Object.assign({}, CXF.res, { error: acctWhy }), acct.kind === "add" ? "add" : "save"); CXF.res = null; srSay(C.cx.err); C.sig.cxm = null; cxModalPaint(); const g = $("cx-go"); if (g) g.focus(); return;
  }
  CXF.kc = kcNext(kc0, CXF.res);
  if (CXF.kc) { CXF.res = null; srSay(kcSay(CXF.kc.view)); C.sig.cxm = null; cxModalPaint(); kcFocus(CXF.kc); return; }
  srSay(cxChkText(CXF.res));
  C.sig.cxm = null; cxModalPaint();
  const c = CXF.res.code, f = (Object.prototype.hasOwnProperty.call(CX_BAD_FIELD, c) && $(CX_BAD_FIELD[c])) || $("cx-go");
  if (f) f.focus();
}
async function cxConnect() {
  if (!CXF.venue) return;   // 還沒選一家:沒有主鈕,Enter 也不送
  if (CXF.venue === CAPITAL) {
    if (CXF.env === "cloud" && ENV.cur === "cloud" && !$("cx-scrim").hidden) return capPrimary();
    if (CXF.env === "local" && ENV.cur === "local" && !$("cx-scrim").hidden) return caplPrimary();
    return;
  }
  if (CXF.venue === "president") { if (CXF.env === "local" && ENV.cur === "local" && !$("cx-scrim").hidden) return presPrimary(); return; }
  if (CXF.venue === "sinopac") { if (SINOPAC_LOCAL_ON && CXF.env === ENV.cur && !$("cx-scrim").hidden) return spPrimary(); return; }
  if (CXF.venue === HYPERLIQUID) return $("cx-scrim").hidden ? undefined : CXF.hlChg ? cxHlUnbind() : cxConnectHl();
  if (!CXF.kc && cxKeysBlank(CXF.venue)) return;
  if (CXF.env === "cloud") { if (!TR_BAGS.cloud.cx.busy && !$("cx-scrim").hidden && ENV.cur === "cloud" && (CXF.kc || !cxCloudBehind(CXF.venue))) return cxConnectCloud(); return; }
  const L = TR_BAGS.local;
  if (L.cx.busy || ENV.cur !== "local" || $("cx-scrim").hidden) return;
  if (CXF.acct) return CXF.venue === PAPER ? undefined : cxConnectAcct();   // 帳戶模式一律走 acctAdd(帶 account),不走舊形狀的 credentials
  if (CXF.venue === BINANCE) return cxConnectBinance();
  if (CXF.venue !== PAPER) return cxConnectVenue();
  return cxConnectPaper();
}
/* 帳戶模式、這台電腦(M8):金鑰交給主行程 acct-add(trusted;Binance 先過權限查),回 { ok, account }。拒收照帳戶那組句子(trAcctKeyFail),框留著 */
async function cxConnectAcct() {
  const L = TR_BAGS.local, venue = CXF.venue, acct = CXF.acct, isNew = acct.kind === "add";
  if (venue === BINANCE && Date.now() < CXF.lockUntil) return;
  const name = isNew ? trAcctNameClean(CXF.acctName) || trAcctDefaultName((L.st || {}).report, venue) : "";
  L.cx = { busy: true, err: null, retest: false }; CXF.res = null; L.acctBusy = isNew ? "add" : acct.a.id; cxModalPaint();
  let r = null; try { r = await window.blave.acctAdd({ venue, apiKey: CXF.apiKey, secret: CXF.secret, passphrase: CXF.passphrase, account: isNew ? "new" : acct.a.id, name: name || undefined }); } catch (_) { }
  L.cx.busy = false; L.acctBusy = null;
  if ($("cx-scrim").hidden || CXF.env !== "local" || CXF.venue !== venue || CXF.acct !== acct) { cxForget(); return; }   // 等的時候關了框／換了一家:結果不上畫面
  if (r && r.ok) { cxForget(); return cxAcctDone(L, acct, venue, r, "local"); }
  if (isNew) trAcctRefuseTrack(r);
  if (r && r.code === "BAD_SECRET") CXF.secret = "";
  L.cx.err = trAcctKeyFail(r, venue, isNew); srSay(L.cx.err); L.sig.cxm = null; cxModalPaint();
  const f = $("cx-go"); if (f) f.focus();
}
/* 帳戶模式成功:換金鑰講一句;新增記 macct_added(kind 照實際交易所類別)、跳策略組合、範圍切到新帳戶、自動開〔選擇策略〕(Wei 12-17 裁 7B)。
   帳戶 id:本機 acct-add、雲端 cloud-connect 都從 ack 的 result.account 取(runtime _cmd_account_credentials 回它,api ack 原樣存 result);
   沒帶(舊 lib)→ 清單底講「正在新增帳戶」,等回報帶出來 */
function cxAcctDone(S, acct, venue, r, env) {
  cxModalClose(true); S.sig.set = null; trPollSoon(800);
  if (acct.kind !== "add") { srSay(t("macct.rekeyed", { name: acct.a.name })); return; }
  trackEvent("macct_added", { kind: cxAcctKind(env, venue) });
  const id = r && typeof r.account === "string" && TR_ACCT_ID_RE.test(r.account) ? r.account : null;
  if (!id || TR !== S) { trAcctSaySet(S, null, t("macct.adding")); if (TR === S) trPaint(); return; }
  S.poAcct = id; S.poNew = id; S.poSeen = null; S.edits = {}; S.raw = {}; S.picked = null;
  poOpen(); setTimeout(() => { if (TR === S && S.view === "po" && $("ps-scrim").hidden) psOpen($("po-h")); }, 0);
}
// 框腳「先用模擬交易」:綁模擬、關框(spec §2「先用模擬交易」)。綁著任何一種都不出這顆;雲端走 cxConnectCloud 的模擬那條
function cxPaperGo() {
  const L = cxBag();
  if (L.cx.busy || CXF.bound || CXF.paperBound || CXF.kc || CXF.acct) return;
  CXF.venue = PAPER; cxForget(); L.cx.err = null; L.sig.cxm = null;
  return cxConnect();
}
async function cxConnectPaper() {
  const L = TR_BAGS.local;
  L.cx = { busy: true, err: null, retest: false }; cxModalPaint();
  // 模擬交易的綁定:同雲端,寫一組固定值的 PAPER_* 進 workspace 的 .env(不是金鑰,是「已啟用」的記號)
  const res = await L.api.tradeSend("credentials", { env: { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper", PAPER_BOUND_TS: String(Math.floor(Date.now() / 1000)) } });
  L.cx.busy = false;
  if (!res || !res.ok) { L.cx.err = cxSendFail(res); srSay(L.cx.err); cxModalPaint(); return; }
  return cxConnected();
}
/* OKX / BingX / Gate.io / Bybit 綁在這台電腦:金鑰交給主行程(venue-connect)送 daemon。runtime 寫入前先用那一家的
   lib/account_* 讀一次帳戶(_local_real_key_gate),讀不到就不寫——所以回來 ok = 讀得到帳戶(交易權限要到下單才確認,字照實講);
   不 ok = 沒有儲存,照那一家的原因講、框留著 */
async function cxConnectVenue() {
  const L = TR_BAGS.local, venue = CXF.venue;
  L.cx = { busy: true, err: null, retest: false }; CXF.res = null; cxModalPaint();
  let r = null; try { r = await window.blave.venueConnect({ venue, apiKey: CXF.apiKey, secret: CXF.secret, passphrase: CXF.passphrase }); } catch (_) { }
  L.cx.busy = false;
  if ($("cx-scrim").hidden || CXF.env !== "local" || CXF.venue !== venue) { cxForget(); return; }   // 等的時候關了框 / 換了一家:結果不上畫面
  if (r && r.ok) {
    cxForget();
    L.api.tradeSend("retest_accounts", {}).catch(() => {});   // 帳戶讀取器馬上讀一輪:設定分頁不用等下一個週期
    return cxConnected(t("cx.linkOk"));
  }
  CXF.res = r && typeof r.code === "string" ? r : { code: "SEND_FAILED", detail: {} };
  srSay(cxChkText(CXF.res)); L.sig.cxm = null; cxModalPaint();
  const c = CXF.res.code, f = c === "BAD_KEY_FORMAT" || c === "INCOMPLETE_PAIR" || c === "REJECTED" ? $("cx-api") : $("cx-go"); if (f) f.focus();
}
/* 灰句(可能還在查)期間輪詢的報告出現了這一家 → 金鑰其實存了、帳戶也讀到了:走 ok 那條路關框。
   不關的話框裡說「可能還在查」、底下帳戶列已經「已連接」是兩套話(spec-desktop-006 §1.3 C)。每輪 trPoll 叫一次 */
function cxGateSlowSync() {
  if ($("cx-scrim").hidden || CXF.env !== "local" || !cxGateSlow(CXF.res)) return;
  const L = TR_BAGS.local;
  if (trVenueIds(L.st && L.st.report).indexOf(CXF.venue) < 0) return;
  // 先關框(連同清金鑰):cxConnected 要等 tradeStatus 回來才關,中間 trPoll 的 cxModalPaint 會把框畫回閒置表單閃一下
  cxModalClose(true); cxConnected(t("cx.linkOk"));
}
async function cxRetest() {
  const S = TR, cloud = S.env === "cloud";   // 吃當下那一袋:雲端的重新測試走雲端指令
  if (S.cx.retest || ENV.cur !== S.env) return;
  S.cx = { busy: false, err: null, retest: true }; S.sig.set = null; trPaint();
  const res = cloud ? await trSend(S, "retest_accounts", {}) : await S.api.tradeSend("retest_accounts", {});
  // Binance:帳戶讀取之外,金鑰的權限與白名單也重查一次(用戶自己按的:結果直接上畫面,不發系統通知)。
  // 雲端沒有這一半:那把金鑰 app 不重查
  if (!cloud && trVenueId() === BINANCE && typeof window.blave.binanceRecheck === "function") try { CXF.bn = await window.blave.binanceRecheck(); } catch (_) { }   // 結果由推送補
  S.cx.retest = false;
  if (!res || !res.ok) { S.cx.err = cloud ? trSendError(res, "retest", "cloud") : cxSendFail(res); srSay(S.cx.err); }
  else if (cloud) S.cxPend = { what: "retest", at: Date.now() };   // 等帳戶讀取時間比送出時間新
  S.sig.set = null; trPaint(); trPollSoon(1500);
}

/* ── 選擇下單策略的框(#ps-scrim;spec-desktop-strategy-picker,照雲端工作頁 psOpen / psApply)────────────
   殼同 cx 框(.scrim > .set-modal);兩個視角共用,雲端視角 head 灰底 + 「雲端」記號;「確定」不寫主機(0.1.26 起只改草稿),所以沒有目的地行——目的地寫在儲存的確認框。
   候選集合在開框時算一次,框開著不隨輪詢重建(打勾到一半被洗掉比名單慢幾秒更糟)。
   Esc 與 Tab 圈都在這裡自己接(app.js 的 escTop / trapTab 不動):escTop 沒認得這個框時回 null、不會 preventDefault,
   這裡就補上;它先關了別層(defaultPrevented)這裡就不再關第二層。 */
// 同一個框兩種用途:配置(勾選改表上的草稿,儲存才寫 amounts)與優化(只改優化自己的清單,portfolio.js)。psToAmt = 從自動下單頁的導引開的(spec-autotrade-empty §4)
let psOpener = null, psMode = "amounts", psToAmt = false, psFromWhy = false;
function psWire() {
  $("ps-cancel").addEventListener("click", () => psClose());
  $("ps-close").addEventListener("click", () => psClose());
  $("ps-ok").addEventListener("click", psApply);
  $("ps-scrim").addEventListener("mousedown", (e) => { if (e.target === $("ps-scrim")) psClose(); });
  $("ps-scrim").addEventListener("keydown", psTrap);
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.isComposing || e.keyCode === 229 || e.defaultPrevented || $("ps-scrim").hidden) return;
    e.preventDefault(); psClose();
  });
}
// 焦點圈在框裡(同 app.js trapTab,但 checkbox 也算——那支只抓 button / select)
function psTrap(e) {
  if (e.key !== "Tab") return;
  const f = [...$("ps-modal").querySelectorAll("button, input")].filter((x) => !x.disabled && x.offsetParent);
  if (!f.length) return;
  const first = f[0], last = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}
// 原因句(.ps-note)是勾選框的 aria-describedby;它本身 aria-hidden,不然包在 label 裡會先被併進名稱、再當描述念第二次。i = 列序,只拿來拼唯一 id
// 名字前的旗標色塊(.ps-flag)每列都有、沒旗標就空著(名字才對得齊);色跟側欄同一條 [data-flag] → --flag。色不是唯一管道:有旗標的勾選框 accessible name 同側欄(side.flagAria)
function psRow(r, cloud, i) {
  const row = trEl("label", "ps-row" + (r.locked ? " is-locked" : "")), cb = trEl("input", "ps-cb"), fg = trEl("span", "ps-flag");
  cb.type = "checkbox"; cb.value = r.name; cb.checked = r.checked; cb.disabled = r.locked; fg.setAttribute("aria-hidden", "true");
  if (r.flag) { row.dataset.flag = String(r.flag); if (typeof SF_COLORS !== "undefined") cb.setAttribute("aria-label", t("side.flagAria", { name: r.display, color: t(SF_COLORS[r.flag]) })); }
  const nm = trEl("span", "ps-name", r.display);
  if (r.live) { const d = trEl("span", "run-dot live"); d.setAttribute("aria-hidden", "true"); nm.insertBefore(d, nm.firstChild); }   // 正在配置裡跑:同側欄那顆呼吸點、同一個判定
  if (r.gone) nm.appendChild(trEl("span", "ps-gone", t("tr.pick.gone")));
  let note = null;
  if (r.note === "twd" || r.note === "twdKeep") note = nm.appendChild(trEl("span", "ps-note", r.note === "twd" ? t("tr.pick.twd") : t("tr.pick.twdKeep")));
  else if (r.note === "txf" || r.note === "txfKeep") note = nm.appendChild(trEl("span", "ps-note", t(r.note === "txf" ? "tr.pick.txf" : "tr.pick.txfKeep", { venue: trTwVenueName(trPoVenue()) })));
  else if (r.note === "twStockSelf") note = nm.appendChild(trEl("span", "ps-note", t("tr.pick.twStockSelf")));
  else if (r.note === "twdVenue") note = nm.appendChild(trEl("span", "ps-note", t("tr.pick.twdVenue", { venue: trVenueLabel(trPoVenue(), true) })));
  else if (r.note === "stale" || r.note === "staleKeep") note = nm.appendChild(trEl("span", "ps-note", t(r.note === "stale" ? "tr.pick.stale" : "tr.pick.staleKeep")));
  else if (r.locked && r.note !== "auto") note = nm.appendChild(trEl("span", "ps-note", cloud ? t("tr.typeCHost") : t("tr.typeC")));
  if (note) { note.id = "ps-why-" + i; note.setAttribute("aria-hidden", "true"); cb.setAttribute("aria-describedby", note.id); }
  row.append(cb, fg, nm);
  if (r.auto && r.auto.k !== "fund") {
    // 自動重跑回測那幾列:列尾格先建好(就算現在空著),框開著時 psLive 只換附註、列尾、disabled,勾選格不搬家
    // tabindex -1:列尾鈕收掉時焦點落在這一列本身(不跳到取消鈕——再按 Enter 會關框丟掉剛勾的;也不跳到下一顆鈕——連按會替另一支重跑)
    const w = trEl("div", "ps-rw"), tail = trEl("span", "ps-tail"); w.dataset.auto = r.name; w.dataset.i = String(i); w.setAttribute("tabindex", "-1");
    w.append(row, tail); psAutoPaint(w, r); return w;
  }
  if (r.note !== "stale" && r.note !== "staleKeep") return row;
  // 要重跑的那列:〔請 agent 重跑〕在列尾。鈕不能放進 label(互動元素不巢狀),外面包一層;點 label 照舊切勾選格。Tab:勾選格 → 這顆 → 下一列
  const w = trEl("div", "ps-rw"); w.append(row, trRerunAskBtn(r.name, true)); return w;
}
/* 自動重跑回測那一列的附註與列尾(設計 auto-rebacktest-2026-12-16):等待 = 灰字「更新績效中」,在跑那支列尾 16 的圓環;
   被擋 = 8×2 紅短橫 + 深一階的字 + 一顆文字鈕;資料錯誤還在重試 = 灰字、沒有鈕。r.auto = null 是跑完了:附註與列尾收掉 */
const TR_AUTO_NOTE = {
  LOOKAHEAD: (v) => t("tr.pick.auto.LOOKAHEAD", v), END_PINNED: (v) => t("tr.pick.auto.END_PINNED", v), SETTLEMENT_MASK: (v) => t("tr.pick.auto.SETTLEMENT_MASK", v),
  REFUSED: (v) => t("tr.pick.auto.REFUSED", v), NO_TRADES: (v) => t("tr.pick.auto.NO_TRADES", v), EXIT: (v) => t("tr.pick.auto.EXIT", v),
  TIMEOUT: (v) => t("tr.pick.auto.TIMEOUT", v), MINT_FAILED: (v) => t("tr.pick.auto.MINT_FAILED", v), DATA_STOP: (v) => t("tr.pick.auto.DATA_STOP", v),
  NO_RECORD: (v) => t("tr.pick.auto.NO_RECORD", v),
};
const TR_AUTO_WHY = {
  LOOKAHEAD: (v) => t("tr.pick.fixWhy.LOOKAHEAD", v), END_PINNED: (v) => t("tr.pick.fixWhy.END_PINNED", v), SETTLEMENT_MASK: (v) => t("tr.pick.fixWhy.SETTLEMENT_MASK", v),
  REFUSED: (v) => t("tr.pick.fixWhy.REFUSED", v), NO_TRADES: (v) => t("tr.pick.fixWhy.NO_TRADES", v),
};
function psAutoPaint(w, r) {
  const row = w.querySelector(".ps-row"), cb = row.querySelector(".ps-cb"), nm = row.querySelector(".ps-name"), tail = w.querySelector(".ps-tail"), a = r.auto;
  const hadFocus = tail.contains(document.activeElement);
  let note = nm.querySelector(".ps-note");
  if (note) note.remove();
  tail.textContent = "";
  cb.disabled = r.locked; row.classList.toggle("is-locked", r.locked);
  if (!a || a.k === "fund") { cb.removeAttribute("aria-describedby"); w.dataset.k = ""; if (hadFocus) w.focus(); return; }
  const block = a.k === "fix" || a.k === "retry" || a.k === "noData";
  note = trEl("span", "ps-note" + (block ? " is-block" : ""));
  if (block) { const m = trEl("span", "fault-mark"); note.appendChild(m); }
  note.append(a.k === "wait" ? t("tr.pick.autoWait") : a.k === "data" ? t("tr.pick.autoData") : a.k === "noData" ? t("tr.pick.autoNoData") : TR_AUTO_NOTE[a.code]());
  note.id = "ps-why-" + w.dataset.i; note.setAttribute("aria-hidden", "true"); cb.setAttribute("aria-describedby", note.id);
  nm.appendChild(note);
  w.dataset.k = a.k + ":" + (a.code || "") + (a.spin ? ":spin" : "");
  if (a.k === "wait" && a.spin) { const sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); tail.appendChild(sp); }
  else if (a.k === "fix") tail.appendChild(psFixBtn(r));
  else if (a.k === "retry") tail.appendChild(psRetryBtn(r));
  else if (a.k === "noData" && typeof dataGateAction === "function") {
    let b = null;
    const g = dataGateAction("event", { btn: () => b });
    if (g) { b = trEl("button", "btn-quiet ps-rerun", g.label); b.type = "button"; if (g.idle) b.dataset.signin = g.idle;
      b.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); psClose(); g.on(); }); tail.appendChild(b); }
  }
  // 焦點在剛被收掉的列尾鈕上(按了〔再跑一次〕、或那一列換態):換上的新鈕,沒有就落在這一列本身(tabindex -1),不掉到 BODY、不跳別處
  if (hadFocus && !tail.contains(document.activeElement)) { const nb = tail.querySelector("button"); (nb || w).focus(); }
}
// 〔請 agent 修正〕:收框、帶原因的提示詞填進輸入框、不送出(同〔請 agent 重跑〕trAskFill)
function psFixBtn(r) {
  const b = trEl("button", "btn-quiet ps-rerun", t("tr.pick.fix")); b.type = "button"; b.dataset.fk = "fix:" + r.name;
  b.setAttribute("aria-label", t("tr.pick.fixAria", { name: r.display }));
  b.addEventListener("click", (e) => {
    e.preventDefault(); e.stopPropagation(); psClose(); trackFeature("pick_fix_ask");
    trAskFill(t("tr.pick.fixPrompt", { name: r.display, why: TR_AUTO_WHY[r.auto.code]() }));
  });
  return b;
}
/* 〔再跑一次〕:送 stats_refresh {names:[name], retry:true}(runtime 忘掉這次失敗、排到最前面),當下就換成「更新績效中」不等 ack;
   ack 沒說排進去(auto 沒有這支)就退回原樣,附註換成沒排進去那句 */
function psRetryBtn(r) {
  const b = trEl("button", "btn-quiet ps-rerun", t("ver.rerunRetry")); b.type = "button"; b.dataset.fk = "retry:" + r.name;
  b.setAttribute("aria-label", t("tr.pick.retryAria", { name: r.display }));
  b.addEventListener("click", async (e) => {
    e.preventDefault(); e.stopPropagation();
    const S = TR, w = b.closest(".ps-rw"), was = r.auto;
    trackEvent("pick_auto_retry", { code: trAutoCode(was.code) });
    S.autoAsk = S.autoAsk || {}; S.autoAsk[r.name] = Date.now();
    r.auto = { k: "wait", spin: false }; if (w) psAutoPaint(w, r);
    let res = null;
    try { res = await S.api.tradeSend("stats_refresh", { names: [r.name], retry: true }); } catch (_) { res = null; }
    const ok = res && res.ok && res.result && Array.isArray(res.result.auto) && res.result.auto.indexOf(r.name) >= 0;
    if (ok) return;
    delete S.autoAsk[r.name];
    if (!w || !w.isConnected) return;
    r.auto = was; psAutoPaint(w, r);
    const n = w.querySelector(".ps-note"); if (n) { n.lastChild.textContent = t("tr.pick.autoRetryFail"); }
  });
  return b;
}
// 埋點的碼:runtime 的大寫碼轉小寫,SETTLEMENT_MASK 超過 16 字縮成 settle_mask(api desktop_telemetry pick_auto_block／pick_auto_retry)
function trAutoCode(code) { return code === "SETTLEMENT_MASK" ? "settle_mask" : String(code || "EXIT").toLowerCase(); }
// 框打開與框開著換態時各記一次(外殼每日去重):有列在等 → pick_auto_wait;有列被擋 → pick_auto_block 帶碼
function psAutoTrack(rows) {
  if (rows.some((r) => r.auto && (r.auto.k === "wait" || r.auto.k === "data"))) trackFeature("pick_auto_wait");
  const seen = new Set();
  rows.forEach((r) => { const a = r.auto; const c = a && (a.k === "fix" || a.k === "retry") ? a.code : a && a.k === "noData" ? "NO_DATA" : null; if (c && !seen.has(c)) { seen.add(c); trackEvent("pick_auto_block", { code: trAutoCode(c) }); } });
}
// 配置用途的列(psOpen 開框、psLive 框開著時重算同一份)
function psAmountRows(S, names, prefs) {
  return trPickRows(typeof sfApplyOrder === "function" ? sfApplyOrder(S.list, prefs.order) : S.list, names, (trReport() || {}).can_trade_portfolio === true, trPoVenue() === PAPER && !trPaperTwOk(), trTwBroker(trPoVenue()), prefs.flags, trTwdVenueLock(trPoVenue()), trTwStockSelf(trPoVenue()), trStaleBacktest(trReport()), trAutoFor(S, Date.now()));   // 台灣期貨券商(統一、群益)只下台指期:非台指期的列鎖住,已勾的可以取消
}
// 這一袋的自動重跑判斷函式;剛按〔再跑一次〕的那支,報告還沒跟上(兩分鐘內)照「更新績效中」畫,不閃回原樣
const PS_RETRY_HOLD_MS = 120000;
function trAutoFor(S, nowMs) {
  const f = trAutoOf((S.st && S.st.report) || null, S.autoSeen, nowMs);
  if (!f) return null;
  return (n) => { const a = f(n), at = S.autoAsk && S.autoAsk[n]; return a && a.k === "retry" && at && nowMs - at < PS_RETRY_HOLD_MS ? { k: "wait", spin: false } : a; };
}
/* 框開著、輪詢拿到新報告(trPoll):只動自動重跑回測那幾列的附註、列尾、disabled——不重建清單、不動任何勾選、不搶焦點(設計 §行為 1)。
   跑完或被擋時,框裡的 role=status 念一句;同一輪好幾支跑完只念「N 支績效已更新」 */
function psLive() {
  const S = TR;
  if ($("ps-scrim").hidden || psMode !== "amounts" || S !== TR_BAGS[ENV.cur]) return;
  const ws = [...$("ps-list").querySelectorAll(".ps-rw[data-auto]")];
  if (!ws.length || !trAutoFor(S, Date.now())) return;
  const rows = psAmountRows(S, psNames || [], trPickPrefs(S, typeof SF !== "undefined" ? SF : null)), by = {};
  rows.forEach((r) => { by[r.name] = r; });
  const done = [], blocked = [], changed = [];
  ws.forEach((w) => {
    const r = by[w.dataset.auto]; if (!r) return;
    const a = r.auto, k = !a || a.k === "fund" ? "" : a.k + ":" + (a.code || "") + (a.spin ? ":spin" : "");
    if (k === w.dataset.k) return;
    const was = w.dataset.k;
    psAutoPaint(w, r); changed.push(r);
    if (!k && was) done.push(r.display);
    else if (a && (a.k === "fix" || a.k === "retry" || a.k === "noData") && !/^(fix|retry|noData):/.test(was)) blocked.push(r.display);
  });
  if (changed.length) psAutoTrack(changed);
  const say = done.length > 1 ? t("tr.pick.liveMany", { n: done.length }) : done.length ? t("tr.pick.liveDone", { name: done[0] }) : blocked.length ? t("tr.pick.liveBlock", { name: blocked[0] }) : "";
  if (say) { const lv = $("ps-live"); if (lv) { lv.textContent = ""; setTimeout(() => { lv.textContent = say; }, 50); } }
}
let psNames = null;   // 開框那一刻表上的名字(psLive 用同一份判「已在表裡」)
let psLoading = false;
/* fresh = 呼叫端剛重讀過清單(poAdd 鎖住那條),不再讀一次 */
// opts.check:優化分頁〔改配置〕來的,預勾優化這組。鎖照配置算(下單鎖只放過已在配置裡的),鎖住的那支勾不上;框頭講改的是配置
async function psOpen(opener, mode, fresh, opts) {
  const S = TR, mg = mode === "mg", view = S.view;
  // psLoading:重讀還沒回來時再按一次不重讀、不開第二個框
  if (S !== TR_BAGS[ENV.cur] || !$("ps-scrim").hidden || psLoading) return;
  // 這台電腦的清單只在策略組合／自動下單頁開著時跟著輪詢重讀:在別頁剛裝好、剛回測完的那支,開框前不重讀就列不出來(0.1.28 Wei 實機)。
  // 讀失敗照舊用手上那份開框
  if (S.env === "local" && !fresh) { psLoading = true; try { await trLoadStrategies(S); S.listLoaded = true; } catch (_) { } finally { psLoading = false; } }
  // 重讀那一下用戶切走了(到聊天、策略頁、另一個視角):不把框開在別頁上
  if (S !== TR_BAGS[ENV.cur] || !S.open || S.view !== view || !$("ps-scrim").hidden || (!mg && trPickOff())) return;
  psMode = mg ? "mg" : "amounts";
  if (!mg) trackFeature("strategy_picker");
  const cloud = S.env === "cloud", names = mg ? mgMembers() : trNames(), prefs = trPickPrefs(S, typeof SF !== "undefined" ? SF : null);
  // 優化只是試算、不下單:下單才有的鎖(模擬交易的台幣標的、統一只下台指期、舊 lib 的投資組合)不套
  const rows = mg ? trPickRows(typeof sfApplyOrder === "function" ? sfApplyOrder(S.list, prefs.order) : S.list, names, true, false, false, prefs.flags)
    : psAmountRows(S, names, prefs);
  const dotsUp = envDotsUp(S.env, S.st), now = Date.now();
  rows.forEach((r) => { r.live = dotsUp && envRunDot(r.name, S.st, now, S.just); });
  if (!mg && rows.some((r) => r.note === "stale" || r.note === "staleKeep")) trackFeature("pick_stale");
  if (!mg) psAutoTrack(rows);
  psNames = mg ? null : names;
  let lv = $("ps-live");   // 跑完／被擋時念一句的地方(psLive);框裡只建一次
  if (!lv) { lv = trEl("div", "sr-only"); lv.id = "ps-live"; lv.setAttribute("role", "status"); lv.setAttribute("aria-live", "polite"); $("ps-modal").appendChild(lv); }
  lv.textContent = "";
  psFromWhy = !!(opts && opts.check);
  if (psFromWhy) { rows.forEach((r) => { r.checked = !r.locked && opts.check.indexOf(r.name) >= 0; }); $("ps-title").textContent = t("mg.why.pickTitle"); }
  psOpener = opener || null;
  $("ps-modal").querySelector(".modal-head").classList.toggle("cloud", cloud);
  $("ps-env").hidden = !cloud; $("ps-env").textContent = cloud ? t("env.cloud") : "";
  const list = $("ps-list"); list.textContent = "";
  if (!rows.length) {   // 歡迎頁③、Z 導引會直接開框:空的時候也要有出路(一般從策略組合頁走的是 po-new 霧)
    const p = trEl("p", "ps-next", t("tr.pick.empty") + " "), b = trEl("button", "btn-quiet", t("lib.nav")); b.type = "button"; b.dataset.fk = "pick-empty";
    b.addEventListener("click", () => { psClose(); if (typeof libOpen === "function") libOpen(); });
    p.appendChild(b); list.appendChild(p);
  }
  else rows.forEach((r, i) => list.appendChild(psRow(r, cloud, i)));
  // 清單是空的(一列都沒有;全部鎖住的不算):沒有東西可「確定」,底部只留一顆「關閉」(0.1.29 e2e 稽核建議 5)
  const cancel = $("ps-cancel"); $("ps-ok").hidden = !rows.length;
  cancel.dataset.i18n = rows.length ? "del.cancel" : "set.close"; cancel.textContent = t(cancel.dataset.i18n);
  // 統一而且每一列都被「只下台指期」鎖住(post-connect-flow 第 9 列):清單底下一行出口,到策略庫(有官方的台指期策略)
  if (!mg && rows.length && rows.every((r) => r.note === "txf")) {
    const p = trEl("p", "ps-next", t("tr.pick.noTxf") + " "), b = trEl("button", "btn-quiet", t("lib.nav")); b.type = "button"; b.dataset.fk = "pick-notxf";
    b.addEventListener("click", () => { psClose(); if (typeof libOpen === "function") libOpen(); });
    p.appendChild(b); list.appendChild(p);
  }
  // 投資組合策略被鎖(機器的 lib 太舊):清單底下一行 + 更新出口,幾支都只出一行(order-copy #12)。
  // 這台電腦 = 設定 › 一般、焦點在「檢查更新」;雲端 = 同一個「更新雲端主機」動作(自動下單可能在跑就先問;不經雲端 agent,走既有的更新例外)
  if (rows.some((r) => r.note === "typeC")) {
    const p = trEl("p", "ps-next", (cloud ? t("tr.typeCNextHost") : t("tr.typeCNext")) + " "), b = trEl("button", "btn-quiet", cloud ? t("up.cloud.go") : t("minv.btn"));
    b.type = "button";
    // 雲端:框留著、這顆出環,刷新回來才關框再分流(opener 按下當下先存:等待中按 Esc 關框會把 psOpener 清掉)
    b.addEventListener("click", () => { const o = psOpener; if (cloud) upCloudUpdate(o, { ring: b, before: psClose }); else { psClose(); setOpen().then(() => { setCat("display"); const u = $("set-up-btn"); if (u && !u.hidden) u.focus(); }); } });
    p.appendChild(b); list.appendChild(p);
  }
  $("view-ws").inert = true;
  const sc = $("ps-scrim"); sc.hidden = false;
  requestAnimationFrame(() => sc.classList.add("open"));
  const first = list.querySelector(".ps-cb:not(:disabled)");
  (first || $("ps-cancel")).focus();
}
function psClose() {
  const sc = $("ps-scrim"); if (sc.hidden) return;
  sc.classList.remove("open"); sc.hidden = true; $("view-ws").inert = false;
  const o = psOpener, fromWhy = psFromWhy; psOpener = null; psToAmt = false;
  if (fromWhy) { psFromWhy = false; $("ps-title").textContent = t("tr.pick.title"); }
  if (o && o.isConnected && !o.disabled) o.focus(); else if (!(fromWhy && mgWhyFocus())) psRefocus();
}
// 確定之後表重畫、開框那顆鈕已經是新的一顆:焦點落回它;沒有(讀不到設定那一態鈕停用)就退到分頁鈕,不能掉到 BODY
function psRefocus() { const b = $("tr-pick"); if (b && b.isConnected && !b.disabled && b.offsetParent) b.focus(); else $("po-h").focus(); }
/* 「確定」(picker §6;0.1.26 Wei 改成草稿):勾的集合成為 picked、表只列這些,什麼都不送——加入與移出(金額 0 也一樣)
   都等「儲存」連金額一起寫(trCfOpen,同一份原子寫入);呼吸點、主機排程與總訊號部位都只看已存的那一份,所以存之前不會動。還原把 picked 丟掉 */
function psApply() {
  const S = TR;
  const sel = new Set([...$("ps-list").querySelectorAll(".ps-cb")].filter((c) => c.checked).map((c) => c.value));
  const refocus = psToAmt ? trFocusFirstAmt : psRefocus;
  const fromWhy = psFromWhy;
  if (psMode === "mg") { psOpener = null; psClose(); mgSetMembers(S, [...sel]); return; }   // 只改優化分頁自己的清單,不送任何指令
  psClose();
  const mine = () => TR === S && S.open && S.view === "po";
  // 框開著期間報告變成 config: null / 讀不到設定:底稿已不可信,不記草稿(儲存列那句由 trAmountTable 講)
  let added = [];
  if (trStored() !== null && !trCfgUnread(trReport())) {
    added = trPickDiff(sel, trBase() || {}, []).added;
    S.picked = trSetEq(sel, trNamesOf(null)) ? null : sel;   // 跟已存的一模一樣 = 沒改:stored 照舊是真相
    if (S.save === "saved") { clearTimeout(S.saveTimer); S.save = null; }   // 「已儲存」那一行會蓋掉儲存列:又改了就收起來
  }
  if (added.length) trSigAsk(S, added);
  S.sig.cfg = null;
  if (!mine()) return;
  poPaintCfg();
  if (fromWhy) {   // 留在優化分頁:下一步是套用,不搬去配置的金額格
    S.sig.opt = null; mgPaint();
    const ap = $("mg-apply"); if (ap && !ap.disabled) ap.focus(); else if (!mgWhyFocus()) $("po-h").focus();
    return;
  }
  // 新勾了:下一步是填金額,焦點落在第一支新列的金額格(同網頁;勾選順序 = 框裡的順序);沒有新勾的或那格停用就回〔選擇策略〕
  const inp = added.length ? [...$("po-cfg").querySelectorAll(".amt-in")].find((x) => x.dataset.amt === added[0]) : null;
  if (inp && !inp.disabled && inp.offsetParent) inp.focus(); else refocus();
}

/* ── 視角:「這台電腦｜雲端」切換器、頂列灰底、雲端側欄、雲端空態(spec-desktop-local-and-cloud §1–§4.1)────────
   除了切換器、⌘⇧1/⌘⇧2 與畫面上的文字鈕,沒有任何東西會自己切視角;重開 app 一律回到這台電腦(雲端可能是真錢,開場不該落在那裡)。
   雲端來的字串(策略名)一律 textContent。 */
function envWire() {
  // 切視角的三個入口(切換器、⌘⇧1/⌘⇧2、app 選單「顯示」)都走 envSwitchGuarded:守門規則只有一份
  $("envsw").addEventListener("click", (e) => { const b = e.target.closest("button[data-env]"); if (b) envSwitchGuarded(b.dataset.env); });
  // ⌘⇧1 / ⌘⇧2(⌘1–9 留給對話分頁):輸入框有焦點時也生效;確認框、圖片放大開著時不生效(先讓人處理眼前那個框),設定開著可以。
  // 看 e.code 不看 e.key:按著 ⇧ 時 e.key 是「!」「@」(依鍵盤配置而變)
  document.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;   // 輸入法組字中:不搶(搬焦點會把組到一半的字提交或丟掉)
    if (!e.metaKey || e.ctrlKey || e.altKey || !e.shiftKey || (e.code !== "Digit1" && e.code !== "Digit2")) return;
    if (envSwitchGuarded(e.code === "Digit1" ? "local" : "cloud")) e.preventDefault();
  });
  if (typeof window.blave.onEnvSwitch === "function") window.blave.onEnvSwitch((env) => { envSwitchGuarded(env); });
  // 主行程說雲端那邊變了(另一邊出事、登入登出):下一輪就去拿新的那一份
  if (typeof window.blave.onCloudState === "function") window.blave.onCloudState(() => { ENV.cloudDirty = true; trPollSoon(0); });
  document.documentElement.dataset.env = "local";
}
/* 現在能不能切視角:還沒進工作頁不行;確認框、連接交易所的框、圖片放大開著不行(先讓人處理眼前那個框)。
   設定開著可以(envSwitch 自己不搬焦點)。回 true = 有切(或本來就在那一邊)。 */
// 組字中不切:app 選單有了 ⌘⇧1/⌘⇧2 之後 macOS 先讓選單吃鍵,keydown 上的 isComposing 守門看不到那一次——
// 所以改成自己記「現在有沒有在組字」,三個入口(點、鍵、選單)都看它。切過去會搬焦點,組到一半的字會丟
// 記組字的那一格:compositionend 不一定會來(組到一半被程式寫值、那一格被拿掉),那一格不在畫面上、不是焦點就不算。
// 寫輸入框值的人叫 envImeReset(那一格):只放掉同一格的
let ENV_COMPOSING = null;
document.addEventListener("compositionstart", (e) => { ENV_COMPOSING = e.target; }, true);
document.addEventListener("compositionend", () => { ENV_COMPOSING = null; }, true);
function envImeReset(el) { if (ENV_COMPOSING === el) ENV_COMPOSING = null; }
function envComposing() {
  const el = ENV_COMPOSING;
  if (el && (!el.isConnected || el !== document.activeElement)) ENV_COMPOSING = null;
  return !!ENV_COMPOSING;
}
// 開通頁看得見嗎(稽核 Q1):從這一頁按「綁卡」外開瀏覽器,回來要重查帳號狀態,不然畫面一直停在「綁卡」
function envOpenVisible() { return ENV.cur === "cloud" && !$("cv-empty").hidden; }
function envCanSwitch() { return !envComposing() && !$("view-ws").hidden && $("del-scrim").hidden && $("cx-scrim").hidden && $("ps-scrim").hidden && $("lb-scrim").hidden && $("ns-scrim").hidden && $("idea-scrim").hidden && $("lai-scrim").hidden && $("rpn-scrim").hidden && $("shr-scrim").hidden && $("mgm-scrim").hidden && (!$("udm-scrim") || $("udm-scrim").hidden); }   // 兩個表單 modal(新增策略 / 新增報告)開著也不切:送出時才讀視角,切了會送去另一台;分享框同理(公開的是開框那一袋的那一份)
function envSwitchGuarded(env) {
  if ((env !== "local" && env !== "cloud") || !envCanSwitch()) return false;
  envSwitch(env); return true;
}
function envSwitch(env, via) {
  if (env !== "local" && env !== "cloud") return;
  const head = () => { const h = !$("cv-empty").hidden ? $("cv-h") : !$("po").hidden ? $("po-h") : $("tr-h"); if (h && h.offsetParent) h.focus(); };
  if (env === ENV.cur) { if (via === "link") head(); return; }
  if (env === "cloud") trackFeature("view_cloud");
  if (trFlPopOpen()) trFlPopClose(true, true);   // 出入金的小框是那一邊總覽的:換邊就收掉
  // 換了一邊 = 放棄「等著送上雲端」那個意圖(承重牆①:沒有 TTL,靠這條收斂)。
  // hoAsk 是切完才記 pending,所以它自己那一次切過去不會被這行洗掉
  if (typeof HO !== "undefined") HO.pending = null;
  // 報告頁首那句「送不上去」講的是按下去那一刻的事:離開又回來時它會讀起來像現況,離開就收掉
  if (env === "local" && typeof hoNote === "function") hoNote(null);
  // 順序(spec §1.4):關確認框(等同取消,焦點不回 opener)→ 存這一邊 → 換 → 畫 → 標題 → 播報
  // 關確認框這一行**目前走不到**:確認框開著時 ⌘⇧1/⌘⇧2 不生效、#view-ws 是 inert(切換器點不到)。留著當保險——
  // 批次 ② 選單列的「顯示」兩項進來之後,才有確認框開著也能切視角的入口。
  if (!$("del-scrim").hidden) { if (delCtx) delCtx.opener = null; delClose(false); }
  const from = TR_BAGS[ENV.cur], list = $(ENV.cur === "cloud" ? "strat-list-cloud" : "strat-list");
  const fromPane = from.view === "po" ? $(from.poTab === "opt" ? "po-opt" : "po-cfg") : from.tab ? $("tr-" + from.tab) : null;
  from.scroll = { list: list.scrollTop, tab: fromPane && !fromPane.hidden ? fromPane.scrollTop : 0 };
  // 焦點在面板裡的輸入框時 trShould 會跳過重畫(打到一半不能被輪詢洗掉)——切視角不是輪詢:先放掉焦點,
  // 不然另一邊的金額表(含輸入框、儲存列)會留在這一邊的標題底下(稽核 N4)
  const ae = document.activeElement; if (ae && ae.tagName === "INPUT" && ($("tr").contains(ae) || $("po").contains(ae))) ae.blur();
  const prev = ENV.cur;
  trPoLeft(TR); ENV.cur = env; TR = TR_BAGS[env]; TR.sig = {}; ENV.sig = {};
  document.documentElement.dataset.env = env;
  if (env === "cloud") ENV.cloudDirty = true;
  envShowMain();
  trPaint(); trAlertShow();
  if (typeof onbPaint === "function") onbPaint();   // 首頁是共用的 DOM:換成這一邊的〔加到策略組合〕與資料清單(renderer/welcome.js)
  if (TR.open && TR.view !== "po" && TR.tab && !$("tr-tabs").hidden) trSetTab(TR.tab);   // 分頁列是共用的 DOM:底線與 tabindex 換成這一邊的
  // 策略報告是共用的 DOM,兩邊各自選中一支:頁首與程式碼換成這一邊的;圖若是在看另一邊時畫的(容器藏著、量不到寬)也重畫一次
  rpRepaint();
  // 對話裡插一條「切到 …」系統行(A′ 四層標示的 ③;只在對話有內容時,連續切只留最後一條)
  chatSwitched(prev, env);
  // 每邊各自的捲動位置(面板是共用的 DOM,剛重畫完)
  const to = $(env === "cloud" ? "strat-list-cloud" : "strat-list"); to.scrollTop = (TR.scroll && TR.scroll.list) || 0;
  const toPane = TR.view === "po" ? $(TR.poTab === "opt" ? "po-opt" : "po-cfg") : TR.tab ? $("tr-" + TR.tab) : null;
  if (TR.open && toPane && !toPane.hidden) toPane.scrollTop = (TR.scroll && TR.scroll.tab) || 0;
  // 動效:側欄與中欄內容淡入,無位移(prefers-reduced-motion 時 CSS 直接換)
  document.querySelectorAll(".pane-strategies, .pane-main").forEach((n) => { n.classList.remove("env-fade"); void n.offsetWidth; n.classList.add("env-fade"); });
  srSay(envName(env));
  // 設定開著時不搬焦點(稽核 N3):切換器在遮罩後面,焦點過去之後 Esc 關不掉設定、Tab 在遮罩後面走
  if (!$("set-scrim").hidden) { /* noop */ }
  else if (via === "link") head(); else $("env-" + env).focus();   // 鍵盤使用者可以馬上切回
  trPollSoon(0);
}
/* 中欄誰該出現(兩邊各自的狀態不動,切回來原樣)。兩邊都是自動下單(或策略組合)/ 策略報告 / welcome 三選一;
   雲端的報告是 app.js 的 RPC 那一袋(#rp 是共用的 DOM),沒有主機可看(開通頁 #cv-empty 開著)時全收。雲端第一次落在哪見 trCloudLand */
function envShowMain() {
  const cloud = ENV.cur === "cloud";
  if (cloud) {
    const gate = !$("cv-empty").hidden, rp = !gate && typeof RPC !== "undefined" && !!(RPC.name && RPC.data);
    const C = TR_BAGS.cloud, po = C.view === "po", open = !!C.open;
    $("rp").hidden = !rp; $("main-empty").hidden = gate || rp || open; $("tr").hidden = gate || rp || !open || po; $("po").hidden = gate || rp || !open || !po;
    envNavMark(rp || !open ? null : po ? "po" : "tr");
    if (typeof udShowMain === "function") udShowMain();   // 資料頁只在這台電腦:雲端視角一律收(renderer/userdata.js)
    if (typeof libShowMain === "function") libShowMain(gate);   // 策略庫(第五個視圖)開著就蓋掉上面那幾個;開通頁開著時跟側欄入口一起收
    if (typeof rptShowMain === "function") rptShowMain(gate);   // 報告(第六個視圖;renderer/reports.js)同一條
    return;
  }
  const L = TR_BAGS.local, rp = !L.open && !!(RP.name && RP.data);
  $("rp").hidden = !rp;
  $("main-empty").hidden = L.open || rp;
  $("tr").hidden = !L.open || L.view === "po"; $("po").hidden = !L.open || L.view !== "po";
  envNavMark(!L.open ? null : L.view === "po" ? "po" : "tr");
  // 資料頁(第七個視圖;renderer/userdata.js)開著就蓋掉其餘。放在策略庫、報告之前:三個互斥(開哪個都先收另外兩個),
  // 那兩個沒開時只收自己,不會把資料頁蓋掉的格子翻回來
  if (typeof udShowMain === "function") udShowMain();
  if (typeof libShowMain === "function") libShowMain(false);
  if (typeof rptShowMain === "function") rptShowMain(false);
}
// 側欄「策略組合」「自動下單」兩顆的選中態互斥(aria-current);null = 兩顆都沒選
function envNavMark(which) {
  [["po", "po-nav"], ["tr", "tr-nav"]].forEach(([k, id]) => { if (which === k) $(id).setAttribute("aria-current", "page"); else $(id).removeAttribute("aria-current"); });
}
/* 側欄已選中的那一項再點一次(Wei 09-28)。瀏覽器展開層蓋著中欄時,人眼前看到的是展開層、不是那一頁:這一下先收展開層、露出那一頁
   (那一頁本來就開著,MutationObserver 看不到「新畫面冒出來」,不收就永遠沒反應)。
   back = 這一區還在第二層(策略庫、報告的詳情):先回第一層的列表。
   都沒有才 leave() 收掉那一頁,由 envShowMain 落到這一邊的 welcome;leave 是 null(策略庫、策略組合、自動下單三個導覽項,R5-11)= 已在列表就什麼都不做。
   守門同切視角:框開著 / 組字中不動 */
function sideReclick(leave, back) {
  if (!envCanSwitch()) return;
  if (typeof BR !== "undefined" && BR.exp && BR.bw && !BR.bw.hidden) { brCollapse(true); return; }
  if (back) { back(); return; }
  if (!leave) return;
  leave(); envShowMain();
}
/* 中欄現在是不是這個視角的起點:歡迎頁(#main-empty),或雲端被擋住時的開通頁(#cv-empty) */
function envAtHome() { return !$("main-empty").hidden || (ENV.cur === "cloud" && !$("cv-empty").hidden); }
/* 首頁鈕的 aria-current;落在歡迎頁時側欄三個導覽項都不能還亮著(sidebar-reclick-0160 §4:0.1.59 看到〔策略庫〕還亮著) */
function envHomeSync() {
  const b = $("tr-home"); if (!b) return;
  if (!envAtHome()) { b.removeAttribute("aria-current"); return; }
  b.setAttribute("aria-current", "page");
  ["po-nav", "tr-nav", "lib-nav"].forEach((id) => { const n = $(id); if (n) n.removeAttribute("aria-current"); });
}
/* 首頁鈕(spec home-button-0160 §3):回到目前這個視角的歡迎頁,不換視角。一下就到——收掉瀏覽器展開層、策略庫(清單與詳情)、報告、
   策略組合／自動下單,取消策略選取,再由 envShowMain 落到 #main-empty。守門同 sideReclick;已在起點(含雲端開通頁)什麼都不做、不記埋點;焦點留在鈕上 */
async function envGoHome() {
  if (!envCanSwitch()) return;
  const brOpen = typeof BR !== "undefined" && BR.exp && BR.bw && !BR.bw.hidden;
  if (envAtHome() && !brOpen) return;
  if (brOpen) brCollapse(true);
  const S = TR, env = S.env;
  if (env === "local") await stratSelect(null); else if (typeof rpCloudSelect === "function") await rpCloudSelect(null);
  if (typeof libLeave === "function") libLeave(env);
  if (typeof rptLeave === "function") rptLeave(env);
  trLeave(env);
  if (S !== TR_BAGS[ENV.cur]) return;   // 等的時候切了視角:那一邊照記,不碰眼前的畫面
  envShowMain(); envHomeSync();
  trackFeature("top_home");
}
/* 每一輪都叫(trPaint 的第一步):切換器兩格、側欄、視窗標題、雲端空態。回 false = 中欄現在是雲端空態,自動下單頁不必畫。
   每一塊都有自己的指紋,沒變就不碰 DOM(焦點與 hover 不被輪詢洗掉)。 */
/* 側欄雲端列尾:「可能仍在下單」是整台雲端的事、字又長(1024 寬時把名字吃到只剩一個字),改成切換器那個紅短劃,
   完整的字放 title 與 aria-label(新狀態稽核 2-1)。其他詞夠短,照舊寫字 */
function envRowMark(w) {
  if (w !== "tr.cloud.mayTrade") return trEl("span", "stx", t(w));
  const m = trEl("span", "dot bad"); m.setAttribute("role", "img"); m.setAttribute("aria-label", t(w)); m.title = t(w);
  return m;
}
/* 呼吸點放在名字 span 裡面最前面(同網頁:名字是 ellipsis 的那一格,放外面會被擠成獨立一格);裝飾,讀屏不唸 */
function envDotInto(nm, on) {
  let d = nm.querySelector(".run-dot");
  if (!on) { if (d) d.remove(); return; }
  if (!d) { d = trEl("span", "run-dot live"); d.setAttribute("aria-hidden", "true"); nm.insertBefore(d, nm.firstChild); }
}
// 這台電腦的側欄(app.js stratRefresh 建的列):每輪狀態回來、清單重建後各畫一次
function envPaintLocalDots() {
  const st = TR_BAGS.local.st, now = Date.now();
  const L = TR_BAGS.local, up = envDotsUp("local", st);
  $("strat-list").querySelectorAll(".strat-row").forEach((b) => { const nm = b.querySelector(".strat-name"); if (nm) envDotInto(nm, up && envRunDot(b.dataset.name, st, now, L.just)); });
  // 資料夾組尾的綠點與可及名稱跟著列上的點(renderer/stratgroups.js)
  if (typeof sgHeadsSync === "function") sgHeadsSync($("strat-list"));
}
/* 這個視角現在被擋著嗎(envPaint 的 gate;左下選單「報告」reports.js rptMenuGo 共用):null = 沒擋;"ready" = 主機 running 而且有一支等著送上雲端;
   "gate" = 雲端主機不是 running／stopped(沒主機、沒登入、啟動中、讀不到) */
function envGated() {
  if (ENV.cur !== "cloud") return null;
  const kind = envCloudKind(TR_BAGS.cloud.st);
  if (kind === "running" && typeof hoPendingId === "function" && hoPendingId()) return "ready";
  return kind !== "running" && kind !== "stopped" ? "gate" : null;
}
function envPaint() {
  const cloud = ENV.cur === "cloud", C = TR_BAGS.cloud, kind = envCloudKind(C.st);
  // 雲端金額只在送出中那幾秒算在途(S4 §3.1):存完等回報那段主機在正常下單,不能讓綠點消失好幾分鐘
  const cells = { local: envCell("local", TR_BAGS.local.st, !!TR_BAGS.local.pending), cloud: envCell("cloud", C.st, !!C.pending || C.save === "saving") };
  ["local", "cloud"].forEach((env) => envPaintCell(env, cells[env]));
  // 側欄
  const pid = typeof hoPendingId === "function" ? hoPendingId() : null;
  /* 雲端通了、但還有一支在等著送上來 → 中欄**不放行**到自動下單頁:留在 #cv-empty,換成「準備好了」卡(規格 §2)。
     用 kind === "running" 判,**不可以**用 hoCloudLive():後者多要求「1 小時內同步過」,
     於是「running 但讀不到」那一態 gate 會是 false、卡不出現、人照樣掉在自動下單頁——正是要修的那一格 */
  const gate = !!envGated();
  $("side-nav").hidden = gate; $("strat-head").hidden = gate;
  // 雲端還沒放行時側欄不寫字:中欄的 #cv-empty 已經逐態講了同一件事(沒有主機、啟動中、讀不到、準備好了)
  $("strat-list").hidden = cloud; $("strat-list-cloud").hidden = !cloud || gate;
  // 雲端還沒放行(含「準備好了」):左欄沒東西可列,系統代收成細軌,不動用戶的收合偏好(設計師裁定 0.1.60 #7、empty-no-sentences S3)
  if (typeof paneSideForce === "function") paneSideForce(cloud && gate);
  // 雲端視角的 placeholder。走 dataset:換語言時 applyStatic 會照 data-i18n-ph 重填
  const inGate = envInputGate();
  const phKey = !cloud ? "ws.placeholder" : !inGate || kind === "loading" ? "chat.ph.cloud" : kind === "unreach" ? "chat.ph.cloudUnreach" : "chat.ph.cloudGate";
  if (ENV.sig.ph !== phKey) { ENV.sig.ph = phKey; $("ta").dataset.i18nPh = phKey; $("ta").placeholder = t(phKey); if (!cloud && typeof tdPhSync === "function") tdPhSync(); }   // 切回這台電腦:圖表可能還開著(tv-draw.js)
  if ($("ta").disabled !== inGate) {   // 打到一半的字留著,切回這台電腦就能送;原因只在開通卡講一次
    $("ta").disabled = inGate;
    if (inGate) $("ta").setAttribute("aria-describedby", "cv-h"); else $("ta").removeAttribute("aria-describedby");
    sendBtnSync();
  }
  // 鎖住的樣式(同 web .chat-input.is-locked)只給長時間不能輸入的 gate;loading 只有幾秒,框照常、只有 textarea 停用,不閃一下灰
  $("ta").closest(".chat-input").classList.toggle("is-locked", inGate && kind !== "loading");
  if (cloud) envPaintSide(kind, C.st);
  if (typeof sgHeadPaint === "function") sgHeadPaint();   // 新增資料夾鈕與上限訊息依目前視角(#strat-head 兩個視角共用)
  const cur = cells[ENV.cur];
  // 視窗標題:{money} 槽放的是交易所名 / 「模擬」(Wei 0.0.6);是空的就連同前面的「 · 」一起省略
  const money = envVenueText(cur.money, cur.venue);
  const where = (ENV.cur === "cloud" && typeof teamTbLead === "function" ? teamTbLead(C.st) : null) || envName(ENV.cur);   // 團隊主機:{where} 用頂列同一個字
  document.title = money ? t("env.winTitle", { where, money }) : t("env.winTitle0", { where });
  // 中欄
  $("cv-empty").hidden = !gate;
  if (gate) { envShowMain(); $("tr-tb-txt").textContent = ""; ENV.sig.tb = null; $("tr-tb-mode").hidden = true; envPaintEmpty(kind, pid); return false; }
  if (cloud) { trCloudLand(TR); envShowMain(); }
  return true;
}
/* 雲端這次開著第一次看得到主機時落在哪(0.1.30 Wei:雲端也有歡迎頁)。只有從沒下過單的才落歡迎頁(同這台電腦開 app 的落點);
   在下單、已暫停、帳上有部位都落自動下單頁——狀態不能被歡迎頁擋住。「下過單」看 last_reconcile(對帳器跑過一輪 = 按過啟動,
   重開機也留著)、最近的下單紀錄、暫停旗標與帳上部位,任一個有就算。只判一次,之後照用戶自己走到哪。
   狀態還沒讀到先開自動下單頁(它有自己的載入態);讀到時用戶還停在那裡、沒選策略也沒開別頁,才改落歡迎頁 */
function trCloudLand(C) {
  if (C.landDone) return;
  const s = trExecState(C.st), r = (C.st && C.st.report) || {};
  if (s === "loading") { if (!C.landWait) { C.landWait = true; C.open = true; C.view = "tr"; } return; }
  C.landDone = true;
  const held = trVenueIds(r).some((id) => { const e = trLiveEntry(r, id); return !!(e && e.ok && e.positions && Object.keys(e.positions).length); });
  const traded = s === "running" || s === "unconfirmed" || s === "dead" || s === "halted" || trStartPending(C.pending)
    || !!r.last_reconcile || (Array.isArray(r.orders) && r.orders.length > 0) || held;
  const still = !C.landWait || (C.open && C.view === "tr" && !(typeof RPC !== "undefined" && RPC.name) && !(typeof libBag === "function" && libBag("cloud").open) && !(typeof rptBag === "function" && rptBag("cloud").open));
  if (traded) C.open = true; else if (still) C.open = false;
}
const ENV_ICONS = {   // lucide monitor / cloud(寫死的常數,不吃任何外來資料)
  local: ["M4 3h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z", "M8 21h8", "M12 17v4"],
  cloud: ["M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"],
};
function envIcon(env) {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "envsw-ic"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  for (const d of ENV_ICONS[env]) { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); svg.appendChild(p); }
  return svg;
}
function envPaintCell(env, c) {
  const b = $("env-" + env), on = ENV.cur === env;
  // 看過才消:現在看得見的那一邊 = 看過了;同一件事(sig)之後不再亮紅記號。只消記號,狀態詞留著
  if (c.sig && on) ENV.seen[env] = c.sig;
  if (!c.sig) delete ENV.seen[env];
  const mark = envCellMark(c, ENV.seen[env]), w = envCellWords(c);
  // 看得見的那一格:狀態詞跟頂列同一句(設計落地稽核 S1);頂列沒詞(沒連帳戶、未登入…)照 envCell
  const tb = on && !trAllLayer() ? trTbText(envHeadState(TR.st, Date.now())) : "";
  // 剛被同意進團隊主機、還沒看過:雲端那格右上一顆中性灰點(renderer/team.js teamNewDot;切到雲端就記成看過)
  const tmDot = env === "cloud" && typeof teamNewDot === "function" ? teamNewDot(TR_BAGS.cloud.st, on) : false;
  const sig = LANG + "|" + JSON.stringify([c, on, mark, tb, tmDot]);
  if (ENV.cells[env] === sig) return;
  const first = ENV.cells[env] == null; ENV.cells[env] = sig;
  b.setAttribute("aria-pressed", on ? "true" : "false");
  // 格內 = 圖示 + 至多一個記號(格寬固定 40,不會忽寬忽窄)。名字、錢記號、狀態詞都在 title 與 aria-label:
  // 另一邊的事靠它們讀得到;看得見的這一邊另外寫在切換器右邊那一句
  b.textContent = ""; b.appendChild(envIcon(env));
  const dotCls = mark ? (mark === "run" ? "run-dot live" : "dot " + mark) : tmDot ? "dot tm-new" : null;   // 團隊主機的灰點排在既有記號之後:格內至多一個
  if (dotCls) { const d = trEl("i", dotCls); d.setAttribute("aria-hidden", "true"); b.appendChild(d); }
  const money = w.money ? envMoneyText(c.money) : "", state = tb || (w.state ? t(w.state) : "");
  const where = envName(env), tip0 = money && state ? t("env.tip", { where, money, state }) : money || state ? t("env.tip1", { where, x: money || state }) : where;
  const tip = tmDot && !mark ? tip0 + (LANG === "zh" ? "，" : ", ") + t("team.newDot") : tip0;
  // 快捷鍵由程式接、不進譯文;只接在 title。讀屏會把符號唸出來,所以 aria-label 不接,改用 aria-keyshortcuts
  b.title = tip + "  " + (env === "cloud" ? "\u21e7\u23182" : "\u21e7\u23181");
  b.setAttribute("aria-label", tip); b.setAttribute("aria-keyshortcuts", env === "cloud" ? "Meta+Shift+2" : "Meta+Shift+1");
  // 狀態詞變了播報一次(例:「雲端：已暫停」);第一次畫不算變化
  const word = c.word ? t(c.word) : "";
  if (!first && word && ENV.said[env] !== word) srSay(t("env.cellAria1", { where: envName(env), x: word }));
  ENV.said[env] = word;
}
/* ── 雲端策略的刪除(spec-desktop-cloud-strategy-row-delete-pullback §1–§3)──────────────
   刪雲端是機器端直接移除檔案、救不回來 → 開確認框(本機是進垃圾桶,列內兩段式;分界只有「可不可逆」)。
   CDEL.gone:已刪、清單還沒跟上的(壓抑到清單不再有它或 60 秒,不然列會「長回來」);
   CDEL.busy:送出中 / 結果不明的那幾支(列顯示「刪除中…」、不畫 ✕)。request_id 以「指令+名字」為單位記,兩支並刪不會併成一趟。 */
const CDEL = { gone: new Map(), busy: new Map(), ids: {} };
const CDEL_HOLD_MS = 60000;
// 這支策略還在雲端下單設定的組合裡嗎。規則同機器端 `_cmd_delete_strategy`:amounts / weights / exchanges 的 key 聯集,金額 0 也算。
// config 讀不到(null / 沒有)→ null:不預判,交給機器裁決
function cdelInUse(cfg, name) {
  if (!cfg || typeof cfg !== "object") return null;
  return ["amounts", "weights", "exchanges"].some((k) => cfg[k] && typeof cfg[k] === "object" && Object.prototype.hasOwnProperty.call(cfg[k], name));
}
// 清單更新了:已經不在的就放掉壓抑;逾時的也放掉(結果不明那幾支回到原樣)
function cdelPrune(names, now) {
  for (const [n, at] of CDEL.gone) if (names.indexOf(n) < 0 || now - at > CDEL_HOLD_MS) CDEL.gone.delete(n);
  for (const [n, b] of CDEL.busy) if (b.state === "unknown" && (names.indexOf(n) < 0 || now - b.at > CDEL_HOLD_MS)) { CDEL.busy.delete(n); delete CDEL.ids[n]; }
}
function cdelTitle(x) { return t("cdel.title", { name: String(x.displayName || x.name).slice(0, 40) }); }
function cdelAsk(x, opener) {
  const C = TR_BAGS.cloud, cfg = C.st && C.st.report ? C.st.report.config : null;
  if (cdelInUse(cfg, x.name) === true) return cdelBlocked(x, opener);
  confirmBox(trOwned({ title: cdelTitle(x), lines: [t("cdel.body"), t("cdel.only")], ok: t("del.ok"), opener, env: "cloud", onOk: () => cdelRun(x, opener) }));
  $("del-title").title = String(x.displayName || x.name);
}
function cdelBlocked(x, opener) {
  const p = trEl("p", "cf-block", t("cdel.inUse"));
  confirmBox({ title: cdelTitle(x), lines: [], extra: p, ok: t("del.ok"), okDisabled: true, opener, env: "cloud",
    alt: { label: t("cdel.goPos"), onOk: () => poOpen("cfg") }, onOk: () => {} });
}
// 結果的框開不起來(別的框開著、組字中、人已經切回這台電腦):不排隊、不搶焦點——寫進雲端那一份的紅字槽並唸出來
function cdelTell(text, box) {
  if (ENV.cur === "cloud" && envCanSwitch()) { box(); return; }
  trAlert(text, null, TR_BAGS.cloud); srSay(text);
}
async function cdelRun(x, opener) {
  const S = TR_BAGS.cloud, name = x.name, own = trOwnerEp(S);
  if (CDEL.busy.has(name)) return;
  CDEL.busy.set(name, { state: "sending", at: Date.now() }); ENV.sig.side = null; trPaint();
  // ✕ 在刪除中不畫:框關掉時焦點回到它、它又被重畫掉 → 焦點給同一列的 .strat-row,不掉到 BODY
  const ae = document.activeElement; if (!ae || ae === document.body || !ae.isConnected) { const r = cdelRowBtn(name, null); if (r) r.focus(); }
  srSay(t("cdel.sayPending", { name: x.displayName || name }));
  const res = await S.api.tradeSend("delete_strategy", { name }, CDEL.ids[name] || null, null, undefined, own);
  if (trNotOwner(res)) { CDEL.busy.delete(name); await trOwnerLost(S, own, { title: cdelTitle(x) }); return; }
  if (!trSameOwner(S, own)) return;   // 等回條時換了人或換了主機:結果不記到同名的那一支
  const k = trKindOf(res);
  if (res && res.ok && /=absent$/.test(String(res.result || ""))) {
    // 主機上本來就沒有這支(清單是 api 的索引,可能比主機舊):不假裝刪了什麼,講明;列交給下一份清單決定
    delete CDEL.ids[name]; CDEL.busy.delete(name); ENV.sig.side = null; trPaint();
    return cdelTell(t("cdel.absent"), () => confirmBox({ title: cdelTitle(x), lines: [t("cdel.absent")], ok: t("cdel.gotIt"), opener: cdelRowBtn(name, opener), env: "cloud", single: true, onOk: () => {} }));
  }
  if (res && res.ok) {
    delete CDEL.ids[name]; CDEL.busy.delete(name); CDEL.gone.set(name, Date.now());
    if (typeof sfCloudForget === "function") sfCloudForget(name);   // 側欄順序 / 旗標裡的這個名字順手清掉(stratflags.js)
    if (typeof sugCollapse === "function") sugCollapse();   // 灰字建議可能正指著這支(句子沒帶策略名可比對):刪了就作廢,同換對話
    const wasHere = !!document.activeElement && !!document.activeElement.closest && !!document.activeElement.closest('.strat-wrap[data-name="' + name + '"]');
    const rows = [...$("strat-list-cloud").querySelectorAll(":scope > .strat-wrap:not([hidden])")], at = rows.findIndex((w) => w.dataset.name === name);
    const next = at >= 0 ? rows[at + 1] || rows[at - 1] : null;
    if (typeof RPC !== "undefined" && RPC.name === name && typeof rpCloudSelect === "function") rpCloudSelect(null);
    ENV.sig.side = null; trPaint();
    srSay(t("cdel.sayDone", { name: x.displayName || name }));
    if (wasHere) { const n = next && $("strat-list-cloud").querySelector('.strat-wrap[data-name="' + next.dataset.name + '"] .strat-row'); if (n) n.focus(); else $("tr-nav").focus(); }
    return;
  }
  if (k === "unknown") {
    // 可能已經刪了:維持「刪除中…」,等清單更新或壓抑窗到期;request_id 留著(同一個意圖)
    if (res && typeof res.requestId === "string") CDEL.ids[name] = res.requestId;
    CDEL.busy.set(name, { state: "unknown", at: Date.now() }); ENV.sig.side = null; trPaint();
    return cdelTell(t("cdel.unknown"), () => confirmBox({ title: cdelTitle(x), lines: [t("cdel.unknown")], ok: t("cdel.gotIt"), opener: cdelRowBtn(name, opener), env: "cloud", single: true, onOk: () => {} }));
  }
  CDEL.busy.delete(name); ENV.sig.side = null; trPaint();
  const back = cdelRowBtn(name, opener);
  if (k === "rejected") {
    delete CDEL.ids[name];   // 機器已經判過:再試是新的意圖
    const err = String((res && res.error) || "");
    if (/remove it there first/.test(err)) return cdelTell(t("cdel.inUse"), () => cdelBlocked(x, back));
    const p = trEl("p", "cf-block", t("cdel.rejected", { err: err.slice(0, 200) }));
    return cdelTell(t("cdel.rejected", { err: err.slice(0, 200) }), () => confirmBox(trOwned({ title: cdelTitle(x), lines: [], extra: cdelBoth(p, t("cdel.rejectedHint")), ok: t("cdel.retry"), opener: back, env: "cloud", onOk: () => cdelRun(x, back) })));
  }
  // 沒送到:再試一次沿用同一顆 request_id(api 可能其實收到了,不能讓同一個動作變兩次)
  if (res && typeof res.requestId === "string") CDEL.ids[name] = res.requestId;
  const p = trEl("p", "cf-block", t("cdel.failed"));
  cdelTell(t("cdel.failed"), () => confirmBox(trOwned({ title: cdelTitle(x), lines: [], extra: cdelBoth(p, t("cdel.failedHint")), ok: t("cdel.retry"), opener: back, env: "cloud", onOk: () => cdelRun(x, back) })));
}
function cdelBoth(block, hint) { const f = document.createDocumentFragment(); f.append(block, trEl("p", "", hint)); return f; }
// 框關掉之後焦點回到哪:那一列的 .strat-row(✕ 在刪除中會藏起來);列不在了就回原本的 opener
function cdelRowBtn(name, fallback) { const r = $("strat-list-cloud").querySelector('.strat-wrap[data-name="' + name + '"] .strat-row'); return r || fallback; }

function envPaintSide(kind, st) {
  // 側欄頂不寫「雲端 / 這台電腦」(Wei:最上面的切換器已經有了);這裡只畫雲端那幾份策略
  const all = kind === "running" || kind === "stopped" ? envCloudList(st) : [];
  cdelPrune(all.map((x) => x.name), Date.now());
  const shown = all.filter((x) => !CDEL.gone.has(x.name));   // 已刪、清單還沒跟上的先不畫
  // 側欄偏好:帳號上的順序與旗標(api /cloud/state 的 strat_order / strat_flags,網頁工作頁同一份)疊上這裡剛改、還沒同步回來的(renderer/stratflags.js)
  const prefs = typeof sfCloudPrefs === "function" ? sfCloudPrefs(st && st.cloud) : { order: [], flags: {} };
  const list = typeof sfApplyOrder === "function" ? sfApplyOrder(shown, prefs.order) : shown;
  const ho = typeof HO !== "undefined" && HO.on && typeof hoCloudLive === "function" && hoCloudLive();
  // 列尾的刪除:機器停著 / 名字不合規 / 刪除中 → 不畫(跟 HO 旗標無關)。agent 回合中照畫、是鎖(busy.js),點了講原因
  const canDel = kind === "running";
  // 側欄**不放任何 handoff 提示**(Wei 看實機後拍板):等著送上來的那條回頭路住在中欄的「準備好了」卡(規格 §2)
  const sel = typeof RPC !== "undefined" ? RPC.name : null, dotsUp = envDotsUp("cloud", st);
  const sig = LANG + "|" + JSON.stringify([kind, ho, canDel, sel, [...CDEL.busy.keys()], prefs.flags, prefs.groups, list.map((x) => [x.name, x.displayName, envStratWord(x.name, st), dotsUp && envRunDot(x.name, st, Date.now(), TR_BAGS.cloud.just)])]);
  if (ENV.sig.side === sig) return;
  if (typeof sfCloudHold === "function" && sfCloudHold(() => { ENV.sig.side = null; trPaint(); })) return;   // 拖拉中不重建,拖完補畫
  ENV.sig.side = sig;
  // 點一支 → 中欄畫雲端那一份的報告(app.js 的 rpCloudSelect;資料走主行程的 cloudStrategy)。鈕不能包鈕,刪除鈕放在同一個 wrap 裡(同本機清單)
  const box = $("strat-list-cloud");
  // 拖完 / Alt+↑/↓ / 掛旗標後,順序與旗標進了 sig,下一輪輪詢會整個重建:焦點在清單裡就記住是哪一列的哪顆鈕,建完接回去(不掉到 BODY)
  const ae = document.activeElement, aw = ae && box.contains(ae) ? ae.closest(".strat-wrap") : null, ah = ae && box.contains(ae) ? ae.closest(".sg-head") : null;
  const keep = aw ? { name: aw.dataset.name, cls: ae.classList.contains("strat-flagbtn") ? ".strat-flagbtn" : ".strat-row" } : null;
  const keepHead = ah ? { gid: ah.dataset.gid, cls: ae.classList.contains("sg-more") ? ".sg-more" : ".sg-tog" } : null;   // 組標題也接回(資料夾改了進 sig、會整個重建)
  box.textContent = ""; box.removeAttribute("role");
  if (!list.length) { box.appendChild(trEl("p", "pf-state", ho ? t("ho.emptyHint") : t("side.cloud.emptyCut1"))); if (typeof sgLayout === "function") sgLayout(box, SF_CLOUD, []); return; }
  list.forEach((x) => {
    const wrap = trEl("div", "strat-wrap cs-row"), row = trEl("button", "strat-row"); row.type = "button"; row.dataset.name = x.name; wrap.dataset.name = x.name;
    if (x.name === sel) row.setAttribute("aria-current", "true");
    const nm = trEl("span", "strat-name"); stratNameFill(nm, x.displayName); nm.title = typeof stratTip === "function" ? stratTip(x.displayName, x.name) : x.name; row.appendChild(nm);
    if (dotsUp && envRunDot(x.name, st, Date.now(), TR_BAGS.cloud.just)) envDotInto(nm, true);
    const deleting = CDEL.busy.has(x.name);
    if (deleting) { wrap.classList.add("is-deleting"); row.setAttribute("aria-busy", "true"); row.appendChild(trEl("span", "stx", t("cdel.pending"))); }
    else { const w = envStratWord(x.name, st); if (w) row.appendChild(envRowMark(w)); }
    // 再點一次選中的那支 = 收掉、回雲端自動下單頁。選取一換整張清單就重建,焦點接回同名那一列(不掉到 BODY)
    row.addEventListener("click", () => {
      if (typeof SF !== "undefined" && SF.justDragged) return;   // 拖完放開那一下的 click 不是點選
      if (x.name === RPC.name) sideReclick(() => rpCloudSelect(null)); else rpCloudSelect(x.name);
      const ae = document.activeElement, r = cdelRowBtn(x.name, null);
      if (r && (!ae || ae === document.body)) r.focus();
    });
    wrap.appendChild(row);
    if (typeof sfRowActions === "function") sfRowActions(wrap, row, x, SF_CLOUD);   // 旗標鈕 + 右鍵面板,接在名字與 ✕ 之間
    if (canDel && !deleting && /^[A-Za-z0-9_-]{1,64}$/.test(x.name) && typeof armedDelete === "function") {
      const d = armedDelete(wrap, t("cdel.aria", { name: x.displayName || x.name }), (btn) => cdelAsk(x, btn), true);
      busyLock(d, busyOn()); d.onBusy = () => busyHit("del"); wrap.appendChild(d);
    }
    box.appendChild(wrap);
  });
  if (typeof sgLayout === "function") sgLayout(box, SF_CLOUD, list);   // 資料夾:列照組重排、插組標題、組尾綠點(列上的點已畫好)
  if (keep) { const w = [...box.querySelectorAll(":scope > .strat-wrap")].find((r) => r.dataset.name === keep.name), b = w && w.querySelector(keep.cls); if (b) b.focus(); }   // 名字不一定是合法 selector:逐列比
  if (keepHead) { const h = box.querySelector(':scope > .sg-head[data-gid="' + keepHead.gid + '"]'), b = h && h.querySelector(keepHead.cls); if (b) b.focus(); }
}
/* 開通頁(mockup-cloud-empty 方向 A):電腦版把人帶進雲端方案的主要入口,跟 web 雲端主機頁同一張卡,整頁只有這張卡,換狀態只換卡裡一格;
   狀態頁(啟動中、讀不到、重新登入這類)不留招攬字。主鈕**直接開已上線的那一套**——登入走 planLogin、綁卡外開瀏覽器、方案制的主機到網站開;
   這裡不另寫一條開通流程。數字都來自 planVars／planSpec,拿不到就那一格不畫,不寫死。 */
function envPaintEmpty(kind, pid) {
  // 「準備好了」那一態在 envOpenView 之外另判:它的條件是「還有一支等著送上雲端」,不是帳號狀態
  const ready = kind === "running" && !!pid;
  const pv = planView(), view = ready ? "ready" : envOpenView(kind, hasToken, pv), v = planVars(), spec = planSpec(view === "repay" || view === "web");
  // 這一頁要的數字:帳號狀態與公開價目(規格列與一期幾天登入後也讀這份)。查回來會重畫
  // 最多每 30 秒問一次:查不到(離線)時重畫又會走到這裡,不設間隔就是一個空轉的迴圈
  if (((hasToken && !acct && !acctPending) || !pub) && Date.now() - (ENV.askedAt || 0) > 30000) {
    ENV.askedAt = Date.now();
    if (hasToken && !acct) acctCheck();
    if (!pub) pubLoad().then(envPlanChanged);
  }
  const slow = view === "starting" && planSince && Date.now() - planSince > PLAN_SLOW_MS;
  const err = view === "starting" || view === "loading" || view === "unreach" || view === "ready" ? null : planErr;
  const tmWait = typeof teamCloudWait === "function" ? teamCloudWait() : null;   // 在隊、還不能用團隊主機:起點頂上一句「等 X 開放團隊主機。」
  const sig = LANG + "|" + JSON.stringify([view, pid || null, pv, spec, v.p, v.h, v.y, v.x, v.cy, v.pd, v.yd, planMo(), v.d, v.u, v.gu, v.t, v.v, slow, err && err.key, planLoginBusy, cur, tmWait]);
  if (ENV.sig.empty === sig) return;
  ENV.sig.empty = sig;
  const box = $("cv-body"), focusK = box.contains(document.activeElement) ? document.activeElement.dataset.k : null;
  box.textContent = "";
  if (view === "loading") { const st = trEl("div", "cv-st is-flat"); st.appendChild(trEl("p", "", t("tr.loading"))); box.appendChild(st); return; }
  const btn = (cls, label, on, k) => { const b = trEl("button", cls, label); b.type = "button"; b.dataset.k = k; if (on) b.addEventListener("click", on); return b; };
  const after = () => { ENV.sig.empty = null; ENV.cloudDirty = true; trPollSoon(0); };
  const errEl = () => { const e = trEl("p", "plan-err" + (err.calm ? " is-calm" : "")); e.setAttribute("role", "status"); const m = trEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); e.append(m, trEl("span", "", t(err.key))); return e; };
  let main = null, side = null;
  // 主鈕的 data-k 照樣是 "main":登入前按的那顆也是 main,所以人回來時焦點正好落在它身上(下面那段依 data-k 還原焦點),按 Enter 就走
  if (view === "ready") { main = btn("btn-fill", t("ho.back.btn"), () => hoBack(pid), "main"); side = btn("btn-quiet", t("ho.ready.stay"), () => { hoStay(); after(); }, "stay"); }
  else if (view === "out") { main = planLoginBusy ? btn("btn-out", t("oauth.cancel"), planLogin, "main") : btn("btn-fill", t("cn.blave.btn"), () => Promise.resolve(planLogin()).then(after), "main"); side = trEl("span", "wait", planLoginBusy ? t("pv.w.waiting") : t("pv.w.out.cli")); }
  else if (view === "relogin") main = btn("btn-fill", t("plan.relogin"), () => Promise.resolve(planRelogin()).then(after), "main");
  else if (view === "card") main = btn("btn-fill", t(planMo() && pv === "offer" ? "env.open.bind" : "plan.addCard"), () => bindGo("bind_cloud"), "main");
  // 方案制要雲端主機:到網站開(電腦版的開通只開方案、不建主機);切換前照舊在 app 內啟動
  else if (view === "start" && planMo()) main = btn("btn-fill", t((typeof p3Live === "function" && p3Live()) ? "p3.h.title" : "plan.cloudWeb"), cloudWebGo, "main");
  else if (view === "start") { main = btn("btn-fill", t("plan.start"), planAsk, "main"); main.disabled = !planPriceOk(v); }
  else if (view === "repay") main = btn("btn-fill", t("plan.repay"), planRepay, "main");
  else if (view === "web") main = btn("btn-fill", t((typeof p3Live === "function" && p3Live()) ? "p3.h.title" : "plan.cloudWeb"), cloudWebGo, "main");
  else if (view === "starting") { if (slow) main = btn("btn-out", t("plan.recheck"), () => { planSince = Date.now(); acctCheck(); after(); }, "main"); }
  else main = btn("btn-out", t("plan.recheck"), () => { trackFeature("cloud_recheck"); acctCheck(); if (typeof window.blave.cloudRefresh === "function") window.blave.cloudRefresh(); after(); }, "main");   // unknown／unreach
  if (["starting", "unreach", "unknown", "relogin", "ready"].includes(view)) {
    const st = trEl("div", "cv-st"); box.appendChild(st);
    if (view === "ready") st.append(trEl("h4", "", t("ho.ready.h")), trEl("p", "", t("ho.ready.body", { id: typeof hoLabel === "function" ? hoLabel(pid, RP.list) : pid })));
    else if (view === "starting") { const p = trEl("p", "is-up"), d = trEl("i", "dot busy"); d.setAttribute("aria-hidden", "true"); p.append(d, trEl("span", "", t(slow ? "plan.err.slow" : "env.empty.starting"))); st.appendChild(p); }
    else st.appendChild(err ? errEl() : trEl("p", "", t(view === "unreach" ? "env.empty.unreach" : view === "unknown" ? "env.empty.unknown" : "env.empty.relogin")));
    if (main) { const act = trEl("div", "cv-act"); act.appendChild(main); if (side) act.appendChild(side); st.appendChild(act); }
  } else {
    const c = envOpenCard(view, pv, v, planMo(), err), page = trEl("div", "cv-ce"), card = trEl("div", "cv-card"); box.appendChild(page);
    page.appendChild(trEl("h3", "", t(c.head)));
    if (tmWait) { const w = trEl("p", "cv-pend", tmWait); w.setAttribute("role", "status"); page.appendChild(w); }
    if (pid) page.appendChild(trEl("p", "cv-pend", t("env.open.pend", { id: typeof hoLabel === "function" ? hoLabel(pid, RP.list) : pid })));   // 寫策略名稱,同上面 ho.ready.body(QA 0159 R5-5)
    if (spec || c.tag || c.more) {
      const top = trEl("div", "cv-top"), right = trEl("div", "cv-prw");
      // 階名用對外那組(「Linux 基本」,pricing §2.2),不印 api 的 label(Starter);認不得的 tier 才退 label。規格另起一段小字
      if (spec) { const k = "p3.tier." + spec.tier, s = trEl("span", "cv-spec", t(k) !== k ? t(k) : spec.label); s.appendChild(trEl("span", "cv-spec-hw", t("p3.h.specV", { c: spec.vcpu, r: spec.ram }))); top.appendChild(s); }
      if (c.tag) right.appendChild(trEl("span", "cv-pr is-tag", c.tag));
      if (c.more) { const a = btn("ln-arrow", "", cloudPricingGo, "more"), ar = trEl("span", "ar", "→"); ar.setAttribute("aria-hidden", "true"); a.append(trEl("span", "lbl", t("env.open.more")), ar); right.appendChild(a); }
      if (c.tag || c.more) top.appendChild(right);
      card.appendChild(top);
    }
    if (c.note) card.appendChild(trEl("p", "cv-note", c.note));
    if (err) card.appendChild(errEl()); else if (c.msg) card.appendChild(trEl("p", "cv-slot", c.msg));
    const act = trEl("div", "cv-acts"); act.appendChild(main); card.appendChild(act);
    /* 有一支等著上雲端:給一個講得出結果的出口(QA 0159 R5-5)——取消這支的待送、切回這台電腦、焦點回這支的策略頁頭。
       頂列切換鈕只換畫面,用戶看不出待送會不會留著;待送由 envSwitch 換邊時清(收斂在那一處) */
    if (pid) act.appendChild(btn("btn-quiet hit44", t("env.open.stayLocal"), () => {
      trackFeature("cloud_stay_local");
      envSwitchGuarded("local");
      requestAnimationFrame(() => { const h = $("rp-name"); if (ENV.cur === "local" && h && h.offsetParent) h.focus(); });
    }, "stay-local"));
    if (side) { const f = trEl("p", "cv-foot"); f.appendChild(side); card.appendChild(f); }
    page.appendChild(card);
  }
  if (focusK) { const again = [...box.querySelectorAll("button")].find((b) => b.dataset.k === focusK); if (again && !again.disabled) again.focus(); else $("cv-h").focus(); }
}
// 帳號 / 方案狀態變了(app.js 的 planPaint、sidePaint 叫):人在雲端視角就重畫;剛按了啟動 → 請主行程馬上重問雲端,不等下一輪
function envPlanChanged() {
  if (!TRP.started || ENV.cur !== "cloud") return;
  if (planView() === "starting" && envCloudKind(TR_BAGS.cloud.st) === "none" && typeof window.blave.cloudRefresh === "function") { window.blave.cloudRefresh().catch(() => {}); ENV.cloudDirty = true; }
  trPaint();
}
