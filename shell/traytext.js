// Blave 電腦版 — 視窗之外的字(選單列、結束確認框、系統通知標題)怎麼組(主行程用;設計規格 §1.5、字串表 tm.*)。
//
// 有了雲端視角之後,「暫停下單」「自動下單執行中」這些字要講清楚是哪一邊:
//   - 選單列多一行雲端的狀態;暫停只給這台電腦(雲端的暫停要用戶在雲端視角親手做)。
//   - 這台電腦在下單時按結束:雲端也在下單的話多一句「雲端的下單不受影響」。
//   - 系統通知標題第一個詞 = 哪一邊。
// 雲端那一行的資料來自雲端主機的回報——那台機器上的策略碼寫得進去的東西,進選單列之前一律當不可信輸入:
// 只取我們認得的形狀(布林、已知的 id 長相),字串過 clean()。
//
// 這個檔不 require electron。
const BAD_CHARS = /[\u0000-\u001f\u007f​-‏‪-‮⁦-⁩﻿]/g;
function clean(s, max) {
  if (typeof s !== "string") return "";
  const out = s.replace(BAD_CHARS, " ").replace(/\s+/g, " ").trim();
  const n = max || 40;
  return out.length > n ? out.slice(0, n - 1) + "…" : out;
}
const fmt = (tpl, vars) => String(tpl || "").replace(/\{(\w+)\}/g, (_m, k) => (vars && vars[k] != null ? String(vars[k]) : ""));
const venueReady = (v) => !!(v && typeof v === "object" && v.credentials && v.pair && v.order && v.account);
const VENUE_ID = /^[a-z][a-z0-9_]{0,31}$/;
/* 多帳戶(spec desktop-multi-account;程式稽核 P1-2、P1-3):daemon.reconcilers(每個帳戶一支,只在多帳戶時有)任一支在跑 → true、
   全都沒在跑 → false、沒有這一塊(單帳戶、舊 daemon)→ null(照舊看頂層)。= renderer trade.js trRecInfos／trRecRunning */
function recAny(r) {
  const m = r && r.daemon && r.daemon.reconcilers;
  if (!m || typeof m !== "object" || Array.isArray(m)) return null;
  const v = Object.keys(m).map((k) => m[k]).filter((i) => i && typeof i === "object");
  return v.length ? v.some((i) => i.running === true) : null;
}
// 加開帳戶裡綁著的那幾家(venues 裡它們沒有 order 那一格,四格判斷認不到;只剩加開帳戶時靠這個)。= renderer trHasAccount 的 trade_accounts 那半
function addedBound(r) { return (r && Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter((a) => a && a.bound === true && typeof a.id === "string" && /^[a-z0-9]{2,20}__a[0-9]{1,3}$/.test(a.id)).map((a) => a.id.replace(/__a[0-9]{1,3}$/, "")).sort(); }   // 回報裡的場所 id 是小寫的 env 前綴;長得不像的不拿來顯示
/* 整台暫停,或每個綁著的帳戶都各自暫停(= renderer trAllAcctsPaused):對帳器照跑,但沒有一個帳戶在下單。
   pausedHalts = 講得出「誰按的」的那幾份暫停:整台的那一份,不然是各帳戶自己的 */
const boundAccts = (r) => (r && Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter((a) => a && a.bound !== false);
function pausedHalts(r) {
  if (r && r.halt && r.halt.halted) return [r.halt];
  const l = boundAccts(r);
  return l.length > 0 && l.every((a) => a.halt && a.halt.halted === true) ? l.map((a) => a.halt) : [];
}
const paused = (r) => pausedHalts(r).length > 0;
/* 監督者明說沒有一支對帳器在跑、也沒有要再起來的。wanted = 崩潰重生的空窗;多帳戶每一支都看,不只原本那個帳戶的。讀不到 = 不知道 → false */
function recsOff(r) {
  const d = (r && r.daemon) || {}, l = recAny(r) === null ? [d.reconciler] : Object.values(d.reconcilers).filter((i) => i && typeof i === "object");
  return l.every((i) => !!i && i.running === false && i.wanted !== true);
}
/* 這個帳戶(trade_accounts 一列)裡 Blave 還有沒有部位。看不出來一律當有:少寫一家,人會以為那裡沒有部位。
   看自己帳本的機器:帳本空、最後一輪卻有單 = 快照寫在送單之前,看不出來;但那一輪在暫停之後,單沒有送(關閉部位後訊號還在就是這樣)。
   對帳器在跑時最慢 5 分鐘寫一次快照(manager/reconciler RECONCILE_EVERY_S):太久沒寫 = 停著,之後在那裡下過的單它不知道。
   running = 它的對帳器在跑:讀不到帳戶的那幾輪(期貨商休市)不送單也不寫快照,舊了也算數 */
const SNAP_FRESH_MS = 10 * 60000;
function mayHold(r, a, running) {
  if (!a) return true;
  const some = (m) => Object.values(m).some((p) => !!p && typeof p === "object" && Number(typeof p.size === "number" ? p.size : p.qty || 0) !== 0);
  if (r.self_ledger !== true) { const e = a.account, at = tsMs(e && e.read_at); return !(e && e.ok === true && isObj(e.positions) && at != null && Date.now() - at <= READ_FRESH_MS && !some(e.positions)); }
  const cs = isObj(r.close_state) ? r.close_state[a.id] : null, last = a.last_reconcile;
  if (cs === "nothing") return false;   // Blave 從沒在這裡下過單
  if (!isObj(last) || !isObj(last.ledger) || some(last.ledger) || cs === "check" || !Array.isArray(a.order_unconfirmed) || a.order_unconfirmed.length) return true;
  const h = r.halt && r.halt.halted ? r.halt : a.halt, at = tsMs(h && h.halted && h.at), ts = tsMs(last.ts);
  if (ts == null || (!running && Date.now() - ts > SNAP_FRESH_MS)) return true;
  return !(Array.isArray(last.orders) && (!last.orders.length || (at != null && ts > at)));
}
/* 多帳戶:停掉這台電腦的下單之後,部位會留在哪幾家 = 在下單的(對帳器在跑、或當掉了正要自己再起來,而且沒暫停),加上暫停或停著、但 Blave 還有部位的。
   照設定頁的帳戶順序、同一家只列一次。單帳戶、舊 daemon → [] */
function leftVenues(r) {
  if (recAny(r) === null) return [];
  const m = r.daemon.reconcilers, rows = {}, seq = (id) => Number((/__a([0-9]{1,3})$/.exec(id) || [])[1] || 0);
  (Array.isArray(r.trade_accounts) ? r.trade_accounts : []).forEach((a) => { if (a && typeof a.id === "string") rows[a.id] = a; });
  const ids = [...new Set(Object.keys(m).filter((id) => isObj(m[id])).concat(Object.keys(rows)))].filter((id) => {
    const a = rows[id], i = m[id];
    if (!/^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/.test(id) || (a && a.bound === false && r.venues_unread !== true)) return false;   // 這一輪讀不到 .env:每一列都寫沒綁,不算
    return (isObj(i) && (i.running === true || i.wanted === true) && !(r.halt && r.halt.halted) && !(a && a.halt && a.halt.halted)) || mayHold(r, a, isObj(i) && i.running === true);
  });
  return [...new Set(ids.sort((a, b) => seq(a) - seq(b) || (a < b ? -1 : 1)).map((id) => id.replace(/__a[0-9]{1,3}$/, "")))];
}
/* 連著的真錢帳戶與它們有沒有在下單(開機提醒、更新確認框、重開停住的通知、選單列)。清單上的每一個都看,不只原本接的那個;
   沒有帳戶清單的(單帳戶)看連好的交易所。這一輪讀不到 .env 時每一列都寫沒綁:照樣算連著 */
function realAccts(r) {
  if (!isObj(r)) return [];
  const rows = Array.isArray(r.trade_accounts) ? r.trade_accounts.filter((a) => isObj(a) && (a.bound !== false || r.venues_unread === true)).map((a) => a.id) : null;
  const vs = isObj(r.venues) ? Object.keys(r.venues).filter((k) => venueReady(r.venues[k]) || (/__a[0-9]{1,3}$/.test(k) && isObj(r.venues[k]) && r.venues[k].credentials && r.venues[k].pair)) : [];
  return (rows || vs).filter((id) => typeof id === "string" && /^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/.test(id) && !isPaper(id));
}
/* true = 有真錢帳戶在下單:對帳器在跑、或當掉了正要自己再起來,而且沒暫停(同 leftVenues)。沒有各帳戶對帳器的狀態(單帳戶、舊 daemon)→ 沒暫停就算。
   false = 沒有真錢帳戶,或每一個都暫停著。null = 看不出來:沒暫停、對帳器卻沒在跑,或讀不到回報 */
function realTrading(r) {
  if (!isObj(r) || r.error || !isObj(r.venues)) return null;
  const m = recAny(r) === null ? null : r.daemon.reconcilers, rows = Array.isArray(r.trade_accounts) ? r.trade_accounts : [];
  const free = realAccts(r).filter((id) => { const a = rows.find((x) => isObj(x) && x.id === id); return !(r.halt && r.halt.halted) && !(a && a.halt && a.halt.halted); });
  return free.some((id) => !m || (isObj(m[id]) && (m[id].running === true || m[id].wanted === true))) ? true : free.length ? null : false;
}
const joinNames = (a, zh) => (zh ? a.join("、") : a.length < 3 ? a.join(" and ") : a.slice(0, -1).join(", ") + ", and " + a[a.length - 1]);   // = renderer trUbLess 的 and
/* 給人看的交易所名(同 renderer trade.js CX_VENUES 的 label:首字大寫會把 OKX / Gate.io / BingX 寫錯)。
   選單列與結束確認框從 0.0.7 起寫交易所名、不寫「真錢」(Wei 0.0.6 實測);不在表上的 id 首字大寫 */
const VENUE_LABELS = { binance: "Binance", okx: "OKX", bingx: "BingX", gateio: "Gate.io", bybit: "Bybit", stockcoin: "StockCoin", bitunix: "Bitunix", coinw: "CoinW", kucoin: "KuCoin" };
function venueLabel(id) {
  if (typeof id !== "string" || !VENUE_ID.test(id)) return "";
  return Object.prototype.hasOwnProperty.call(VENUE_LABELS, id) ? VENUE_LABELS[id] : id.charAt(0).toUpperCase() + id.slice(1);
}
// 台灣券商的名字要翻(群益 / Capital):字由 renderer 交過來,還沒交是空的,不拿 id 首字大寫頂
const venueWord = (v, labels) => (v === "paper" ? labels.moneyPaper : v === "capital" ? labels.venueCapital : v === "president" ? labels.venuePresident : v === "sinopac" ? labels.venueSinopac : v === "fubon" ? labels.venueFubon : venueLabel(v)) || "";

/* 沒有能下的金額。判準同頁首(trade.js trNoAmounts;tests/check_shell_topbar.js 拿同一批回報比):讀不到設定不算;多帳戶看每個連著的帳戶在 allocations 的那一格,
   策略沒有那一列時算原本那個帳戶的 amounts;單帳戶有一支缺路由、或路由指到沒有金鑰的那家也算沒有。策略的標的這家下不了的不在這裡判 */
function noAmounts(r) {
  const c = r.config; if (c === null) return false;
  const am = isObj(c) && isObj(c.amounts) ? c.amounts : {}, al = isObj(c) && isObj(c.allocations) ? c.allocations : {}, ex = isObj(c) ? c.exchanges : null;
  const rows = (Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter((a) => a && typeof a.id === "string");
  if (rows.length) {
    const first = (rows.find((a) => !/__a[0-9]{1,3}$/.test(a.id)) || {}).id;
    return !rows.some((a) => a.bound !== false && [...new Set(Object.keys(am).concat(Object.keys(al)))].some((n) => Number(isObj(al[n]) ? al[n][a.id] : a.id === first ? am[n] : 0) > 0));
  }
  if (!Object.keys(am).some((n) => Number(am[n]) > 0)) return true;
  const bound = Object.keys(r.venues).filter((id) => isObj(r.venues[id]) && r.venues[id].credentials && r.venues[id].pair).map((id) => id.toLowerCase());
  return isObj(ex) && Object.keys(am).some((n) => !ex[n] || (typeof ex[n] === "string" && !bound.includes(ex[n].trim().toLowerCase())));
}
/* 雲端宿主的 status() → 選單列那一行要的東西,或 null(沒有可講的:沒登入、沒主機、沒連交易所、讀不到)。
   回 { money: "paper" | "real", state: "on" | "paused" | "mayTrade" | "notStarted" | "ownRun" | "unknown" }。
   unknown = 主機在運行、有連好的帳戶,但現在讀不到新狀態(連不上 / 回報過舊):不講「執行中」也不講「已暫停」。
   notStarted = 讀得到、對帳器沒在跑:雲端頁同一份資料寫「尚未啟動下單」(trade.js trStateParts 的 dead 且不是 died——雲端沒有監督者欄位),這裡同一句。 */
function cloudLine(st) {
  const c = st && st.cloud, r = st && st.report;
  if (!c || c.code !== "OK" || !c.machine || c.machine.state !== "running" || !r || typeof r !== "object" || !r.venues || typeof r.venues !== "object") return null;
  const ids = Object.keys(r.venues).filter((k) => VENUE_ID.test(k) && venueReady(r.venues[k])).sort();
  if (!ids.length) return null;
  const money = ids.every((k) => k === "paper") ? "paper" : "real";
  const venue = money === "paper" ? "paper" : ids.filter((k) => k !== "paper")[0];   // 那一行寫的交易所名(同畫面 trVenueId:排序後第一家真的)
  if (!st.alive) return { money, venue, state: "unknown" };
  if (r.error) return { money, venue, state: "unknown" };   // 這一輪報告 build 失敗:雲端頁同樣講讀不到(trExecState 第一條),不猜執行中 / 尚未啟動
  if (r.halt && r.halt.halted) return { money, venue, state: "paused" };
  // 主機重開後對帳器停著、等人按「啟動下單」:同畫面一律「已暫停」(不是「不明」)
  // 主機重開、但沒能確認停住(舊對帳器沒有重開閘門、停止後又有心跳;嚴格 === false):不能說已暫停——可能仍在下單。
  // halt 排在前面先判:「重開沒停住但已按暫停」回 paused,那是真話(舊對帳器認 HALT)
  if (r.reconciler && r.reconciler.stopped && r.reconciler.stopped.reason === "machine_restart" && r.reconciler.stopped.gated === false) return { money, venue, state: "mayTrade" };
  if (r.reconciler && r.reconciler.stopped && r.reconciler.stopped.reason === "machine_restart") return { money, venue, state: "paused" };
  if (r.reconciler && r.reconciler.alive && loginStopped(r)) return { money, venue: loginStopped(r), state: "loginStopped" };
  if (r.reconciler && r.reconciler.alive && readFailing(r)) return { money, venue, state: "readFailing" };
  if (r.reconciler && r.reconciler.alive) return { money, venue, state: "on" };
  // 沒有金額、主機上有策略照自己的排程在跑:同畫面(trade.js trOwnRun)寫「有策略照排程執行」;排程讀不到就整行不出,不說尚未啟動
  const own = r.own_schedule, none = noAmounts(r);
  if (none && own === null) return null;
  return { money, venue, state: none && Array.isArray(own) && own.length ? "ownRun" : "notStarted" };
}
/* 選單列 / Dock 第一行:這台電腦現在怎樣(0.1.9 起常駐,沒在下單也講;設計 spec-desktop-tray-resident-0.1.9 §2.2)。
   st = 下單宿主的 status(),沒有宿主(引擎還沒裝好)傳 null。回 { money?, venue?, state } 或 null(常駐程式剛起、第一份報告還在路上:這一行先不出)。
   state:none 還沒連接交易所 / notStarted / paused / mayTrade / unknown / on / onZ(下單程式在跑、沒有策略設金額)/ loginStopped(期貨商登入停了,venue = 停的那一家)/ readFailing(讀不到券商帳戶滿 30 分、重試中)。沒有 money = 樣板不帶交易所名。
   判定照 renderer trExecState 的順序;on / onZ 的條件跟 main.js tradeLive() 同一組欄位。
   lastVenue:狀態檔這一輪 build 失敗(沒有 venues)時,上一次看到的場所。 */
// 這台電腦開通的券商 → 回報裡它的開通狀態欄(runtime president_connect / capital_local)
const LOCAL_CONNECT = { president: "president_connect", capital: "capital_local_connect" };
/* 期貨商登入停了、對帳器還在跑:單全被擋,不准講在執行。回停的那一家(venues 的 id),沒有回 null。
   判法同頁首(trade.js trTwStopRun 與 trCapLoginHeld／trPresLoginHeld／trSpLoginHeld／trFbLoginHeld;tests/check_shell_topbar.js 拿同一批回報比);主機沒帶 login_stop = 不知道,不猜 */
const isObj = (x) => !!x && typeof x === "object", sect = (c, k) => (isObj(c) && isObj(c[k]) ? c[k] : {});
const loginFailed = (w) => w.status === "failed" && String(w.error || "").indexOf("LOGIN_FAILED") === 0;
const SP_RESUME_MS = 1500000;   // = trade.js trSpRekey:換金鑰後機器自己接回的那一段,25 分鐘沒動過不算
const LOGIN_STOPPED = {
  capital(r) {
    const c = r.capital_connect, l = r.capital_local_connect, lw = sect(l, "worker"), e = r.account && isObj(r.account.venues) ? r.account.venues.capital : null;
    if (loginFailed(lw) && lw.ok_at && (!isObj(c) || sect(c, "worker").status === "ok")) return true;
    return isObj(c) && isObj(c.login_stop) && ((isObj(e) && (e.ok === true || e.ever_ok === true)) || (sect(c, "probe").state === "ok" && sect(c, "worker").status === "ok"));
  },
  president(r) { const c = r.president_connect, w = sect(c, "worker"); return isObj(c) && (isObj(c.login_stop) || (loginFailed(w) && !!w.ok_at)); },
  sinopac(r) {
    const c = r.sinopac_connect, w = sect(c, "worker");
    if (!isObj(c)) return false;
    if (isObj(c.login_stop)) return true;
    if (!isObj(r.sinopac_local) || typeof w.ok_at !== "number" || w.status === "ok") return false;
    if (c.busy && typeof c.updated_at === "number" && Date.now() - c.updated_at * 1000 < SP_RESUME_MS && (c.busy === "sinopac_local:resume" || w.status === "running")) return false;
    return sect(c, "probe").status !== "ok";
  },
  fubon(r) { return isObj(r.fubon_connect) && isObj(r.fubon_connect.login_stop); },
};
function loginStopped(r) { return (isObj(r) && isObj(r.venues) && Object.keys(LOGIN_STOPPED).find((id) => isObj(r.venues[id]) && LOGIN_STOPPED[id](r))) || null; }
/* 對帳器在跑、讀持倉連續失敗滿 30 分(狀態檔 reconciler.outage.long;runtime portfolio_reporter.read_outage):
   一直重試、讀到自動接回,這段時間什麼單都沒送。不准講執行中(Wei 12-15,spec desktop-halt-silent §4-1);也不是已暫停,沒有東西要按 */
function readFailing(r) {
  const o = r && r.reconciler && r.reconciler.outage;
  return !!o && typeof o === "object" && o.long === true;
}
function localLine(st, lastVenue) {
  if (!st) return { state: "none" };
  const r = st.report;
  if (!r || typeof r !== "object") return st.running ? null : { state: "none" };
  if (r.error || !r.venues || typeof r.venues !== "object") {
    const v = typeof lastVenue === "string" && VENUE_ID.test(lastVenue) ? lastVenue : null;
    return v ? { money: v === "paper" ? "paper" : "real", venue: v, state: "unknown" } : { state: "unknown" };
  }
  const ready = Object.keys(r.venues).filter((k) => VENUE_ID.test(k) && venueReady(r.venues[k])).sort(), ids = ready.length ? ready : addedBound(r);
  if (!ids.length) return { state: "none" };
  const money = ids.every((k) => k === "paper") ? "paper" : "real";
  const venue = money === "paper" ? "paper" : ids.filter((k) => k !== "paper")[0];
  const line = (state) => ({ money, venue, state }), stopped = () => ({ money, venue: loginStopped(r), state: "loginStopped" });   // 連著好幾家時寫停的那一家,不是第一家
  // 多帳戶:任一支在跑就是在下單(原本那個帳戶被擋下、心跳檔還在時不能講已暫停)
  const any = recAny(r);
  if (any === true && st.alive && !paused(r)) return loginStopped(r) ? stopped() : line(readFailing(r) ? "readFailing" : "on");
  const rec = r.reconciler || {}, sup = r.daemon && r.daemon.reconciler;
  // 統一／群益在這台電腦開通中(只綁了開通中的券商、worker 從來沒 ok 過(ok_at)、對帳器沒在跑、機器沒重開過;同 trade.js trSetupOnly):不是已暫停,講「尚未啟動下單」
  const recRun = sup && typeof sup.running === "boolean" ? sup.running : !!rec.alive;
  const wip = (k) => { const c = r[LOCAL_CONNECT[k]]; return !!c && typeof c === "object" && !(c.worker && (c.worker.status === "ok" || c.worker.ok_at)); };
  if (ids.every((k) => LOCAL_CONNECT[k] && wip(k)) && !(st.alive && recRun) && !(rec.stopped && rec.stopped.reason === "machine_restart")) return line("notStarted");
  if (paused(r)) return line("paused");
  if (rec.stopped && rec.stopped.reason === "machine_restart") return line(rec.stopped.gated === false ? "mayTrade" : "paused");
  // app 重開後對帳器等人按「啟動下單」(trRestartKind "app"):已暫停
  if (st.alive && sup && sup.running === false && sup.wanted !== true && rec.heartbeat_at) return line("paused");
  // 心跳舊了(睡眠醒來)但監督者說對帳器在跑 = 可能還在下單:講讀不到,不講沒在跑
  if (!st.alive) return line(st.running && sup && sup.running ? "unknown" : "notStarted");
  if (!rec.alive || (sup && sup.running === false)) return line("notStarted");
  if (loginStopped(r)) return stopped();
  if (readFailing(r)) return line("readFailing");
  const a = r.config && r.config.amounts;   // 同 trNoAmounts:設定檔讀不到(null)不算沒設金額
  return line(r.config !== null && !(a && typeof a === "object" && Object.keys(a).some((k) => Number(a[k]) > 0)) ? "onZ" : "on");
}
/* 系統匣圖示要不要掛提醒點(spec halt-silent-b §5,Wei 12-15 裁示 4):單沒在照常送、要人打開來看的那幾態。只看這台電腦
   (雲端的暫停有平台通知)。自動暫停 = 不是用戶按的(同 schedupdate.USER_HALT_SOURCES、renderer envAutoHalt);
   讀不到的模擬帳戶照 api 維持 P2,不掛點。line = localLine 的結果 */
const USER_HALT_SOURCES = ["web", "user", "flatten", "close_then_unbind"];   // close_then_unbind:平倉後解除連接那一流程在原 HALT 讀不到時補寫的(runtime command_listener._restore_halt),是用戶自己按的
const autoHalt = (h) => !!(h && h.halted && typeof h.source === "string" && h.source && h.source !== "account_added" && USER_HALT_SOURCES.indexOf(h.source) < 0);   // account_added:runtime 1.1.200 以前加開帳戶時掛的,不是出事
/* 好幾個帳戶時上面那一行講不到的:有一個真錢帳戶自動暫停,或讀不到滿 30 分(照單帳戶那兩條;整台已經暫停就看整台的) */
function acctAlert(st) {
  const r = st && st.report;
  if (!isObj(r) || r.error || recAny(r) === null || (r.halt && r.halt.halted)) return false;
  const real = realAccts(r), m = r.daemon.reconcilers;
  return (Array.isArray(r.trade_accounts) ? r.trade_accounts : []).some((a) => isObj(a) && real.includes(a.id)
    && (a.halt && a.halt.halted ? autoHalt(a.halt) : st.alive === true && isObj(m[a.id]) && m[a.id].running === true && isObj(a.outage) && a.outage.long === true));
}
function localAlert(st, line) {
  const s = line && line.state, r = st && st.report;
  if (acctAlert(st)) return true;
  if (s === "loginStopped" || s === "mayTrade") return true;
  if (s === "readFailing") return line.venue !== "paper";
  return s === "paused" && pausedHalts(r).some(autoHalt);
}
/* 交易所名代進句子(同網頁 cxVenueTpl／cxVenueFill):zh 句子在 {venue} 前後留了半形空格給 Binance 這類拉丁名;
   名字是漢字(統一)時,拿掉它跟漢字之間的那一格。名字頭尾各自看 */
const CJK_CH = /[⺀-鿿豈-﫿＀-￯]/, LATIN_CH = /[\x20-\x7e]/;
function venueTpl(tpl, name, zh, ph) {
  const p = ph || "{venue}", s = String(tpl || ""), v = name == null ? "" : String(name);
  if (!zh || !v) return s;
  const padL = LATIN_CH.test(v.charAt(0)), padR = LATIN_CH.test(v.charAt(v.length - 1)), parts = s.split(p);
  return parts.map((seg, i) => {
    if (i > 0 && !padR && seg.charAt(0) === " " && CJK_CH.test(seg.charAt(1))) seg = seg.slice(1);
    if (i < parts.length - 1 && !padL && seg.slice(-1) === " " && CJK_CH.test(seg.charAt(seg.length - 2))) seg = seg.slice(0, -1);
    return seg;
  }).join(p);
}
const venueFill = (tpl, name, zh, ph) => venueTpl(tpl, name, zh, ph).split(ph || "{venue}").join(name == null ? "" : String(name));
/* 0.2.3 以前「未分類讀持倉錯誤連 3 次」掛的暫停(回報 halt.kind "read"、halt.venue):回 { venue, up }(up = 現在讀得到)。
   讀不讀得到不確定(帳戶讀數沒有這家、讀數超過 5 分鐘)、主機重開停住、沒設金額時回 null,退回一般暫停那句(同網頁 pfHaltRead、renderer trHaltRead) */
const READ_FRESH_MS = 5 * 60 * 1000;
function haltRead(r, nowMs) {
  const h = r && r.halt;
  if (!h || !h.halted || h.kind !== "read" || typeof h.venue !== "string" || !VENUE_ID.test(h.venue)) return null;
  if (r.reconciler && r.reconciler.stopped && r.reconciler.stopped.reason === "machine_restart") return null;
  const a = r.config && r.config.amounts;
  if (r.config !== null && !(a && typeof a === "object" && Object.keys(a).some((k) => Number(a[k]) > 0))) return null;
  const acc = r.account && typeof r.account === "object" ? r.account : null, e = acc && acc.venues && typeof acc.venues === "object" ? acc.venues[h.venue] : null;
  const at = tsMs(acc && acc.read_at);
  if (!e || typeof e !== "object" || typeof e.ok !== "boolean" || at == null || nowMs - at > READ_FRESH_MS) return null;
  return { venue: h.venue, up: e.ok === true };
}
/* 雲端現在是不是「確定在下單」(結束確認框要不要多那一句)。保守:不確定就不說——那一句是在替雲端做保證。 */
const cloudTrading = (st) => { const l = cloudLine(st); return !!(l && l.state === "on"); };

/* 選單列的一行字。labels 缺任何一個要用到的字 → 回 null(整行不顯示):字由 renderer 依語言交過來,
   還沒交之前不拿英文退路硬湊一行進中文選單。 */
function statusLine(tpl, line, labels) {
  if (!tpl || !line || !labels) return null;
  // {money} 槽:模擬寫「模擬」記號,真的交易所寫它的名字(沒帶 venue 的舊呼叫端退回「真錢」)。沒有 money 的那幾態(還沒連接交易所…)樣板本來就不帶這一槽
  const money = !line.money ? "" : line.money === "paper" ? labels.moneyPaper : /^(capital|president|sinopac|fubon)$/.test(line.venue) ? venueWord(line.venue, labels) : venueLabel(line.venue) || labels.moneyReal;
  // readFailing:「沒有在下單 · 讀不到帳戶」(spec halt-silent-b §5);字還沒交就整行不出,不退回別的詞
  const state = line.state === "loginStopped" ? labels.stLoginStopped : line.state === "readFailing" ? labels.stReadFailing : line.state === "on" ? labels.stOn : line.state === "onZ" ? labels.runningZ : line.state === "paused" ? labels.stPaused
    : line.state === "mayTrade" ? labels.stMayTrade : line.state === "notStarted" ? labels.stNotStarted : line.state === "ownRun" ? labels.stOwnRun : line.state === "none" ? labels.noAccount : labels.stUnknown;
  if ((line.money && !money) || !state) return null;
  return clean(fmt(tpl, { money, state }), 80);
}
/* 狀態行尾的當日損益與成交筆數(spec retention-p1-2026-12-04 §5;本機與雲端那一行都接,Wei 12-04)。回 "" 或「 · 當日損益 +12.34 USDT · 成交 3 筆」。
   o.today = 總覽「當日損益」同一份({ pnl },daemon equity() / 雲端 overview 的 today),o.ccy = 那一份的計價幣;拿不到 → 那一欄不出,不寫 0。
   o.report.orders = 交易歷史同一份來源:連好的交易所的單(同 trOrdersShown;多帳戶照單上的帳戶,清單上每個帳戶的都算)、台北日今天;有真錢帳戶時只算真錢的,
   只有模擬時才算模擬的(Wei 12-30);送出沒確認／確認沒成交不算;0 筆不出。
   格式同總覽卡(trStatCell):USDT 兩位、千分位;TWD 整數;取整後是 0 不帶號;負號 U+2212。雲端回報是不可信輸入:只收認得的形狀。
   o.venue = 這個數是哪個帳戶的(只有這台電腦帶);o.accts(這台電腦接了兩個以上帳戶):見 dayMany;full = 給提示用的,太長也照寫 */
const TPE_DAY = (ms) => new Date(ms + 8 * 3600000).toISOString().slice(0, 10);
const tsMs = (ts) => { if (typeof ts === "number" && isFinite(ts)) return ts * 1000; if (typeof ts !== "string" || !ts) return null; const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : ts + "Z"); return isNaN(d.getTime()) ? null : d.getTime(); };
// 多帳戶(= trade.js trAllAccts):清單上的帳戶 id;不是多帳戶、只有原本那個帳戶回 null
function acctIds(r) {
  const l = (Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter((a) => a && typeof a.id === "string" && /^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/.test(a.id)).map((a) => a.id);
  return l.length > 1 || l.some((id) => /__a[0-9]{1,3}$/.test(id)) ? l : null;
}
// 兩個以上帳戶(= trade.js trOvAll 看的那個數)
function manyAccts(r) { return (acctIds(r || {}) || []).length > 1; }
/* 當日損益算哪幾個帳戶:renderer/dayaccts.js(總覽全部帳戶頁同一份)。hasMoney = 這台有沒有真錢／模擬帳戶:看清單上每一個與連好的交易所;
   讀不到、金鑰不見的真錢帳戶也算有——不會因為它讀不到就改寫模擬的。加開的帳戶在 venues 裡 order／account 是 false,有金鑰就算(這一輪沒帶清單時只剩這裡看得到) */
const { isPaperAcct: isPaper, dayAccts } = require("./renderer/dayaccts.js");
const hasMoney = (r, paper) => (acctIds(r) || []).concat(isObj(r.venues) ? Object.keys(r.venues).filter((k) => (VENUE_ID.test(k) && venueReady(r.venues[k])) || (/^[a-z0-9]{2,20}__a[0-9]{1,3}$/.test(k) && isObj(r.venues[k]) && r.venues[k].credentials && r.venues[k].pair)) : []).some((id) => isPaper(id) === paper);
/* 選單列那一行寫哪一個帳戶:真錢帳戶裡有在下單的那個,名字與狀態都照它的。localLine 只認得原本接的那個——模擬在跑、真錢帳戶停著,
   或原本那個停著、加開的在跑,都會寫錯人。都一樣時留原本那個;整台的狀態(已暫停、讀不到狀態…)照舊。
   只給選單列的字用:手機看到的、埋點照 localLine */
const ACCT_STATES = ["on", "readFailing", "notStarted", "paused"], ACCT_LINE = ["on", "onZ", "readFailing"];
function trayAcct(st, line) {
  const r = st && st.report;
  if (!line || !line.money || !isObj(r) || (line.money === "real" && !["on", "readFailing"].includes(line.state))) return line;
  const on = dayAccts(acctIds(r) || []).filter((id) => !isPaper(id)), recs = recAny(r) === null ? null : r.daemon.reconcilers;
  const down = (a) => (recs ? !(isObj(recs[a.id]) && recs[a.id].running === true) : a.alive === false);   // 雲端回報沒有 daemon 那一塊:看它自己的心跳
  const late = (a) => ("outage" in a ? isObj(a.outage) && a.outage.long === true : a.id === line.venue && line.state === "readFailing");
  const all = (Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter((a) => a && (a.bound !== false || r.venues_unread === true) && on.includes(a.id)).map((a) => ({ id: a.id,   // 這一輪讀不到 .env:同 realAccts
    state: a.halt && a.halt.halted ? "paused" : down(a) ? "notStarted" : late(a) ? "readFailing" : "on" }));
  if (!all.length) return line;
  const rank = (x) => ACCT_STATES.indexOf(x.state) * 2 + (x.id === line.venue ? 0 : 1), a = all.sort((x, y) => rank(x) - rank(y))[0];
  if (a.id === line.venue && a.state === line.state) return line;
  return { money: "real", venue: line.state === "loginStopped" ? line.venue : a.id.replace(/__a[0-9]{1,3}$/, ""), state: ACCT_LINE.includes(line.state) ? a.state : line.state };
}
// 一個當日損益:{ zero(取整後是 0), text };幣別或數字認不得 → null
function dayAmt(td, c) {
  const ccy = typeof c === "string" && /^[A-Za-z]{2,8}$/.test(c) ? c.toUpperCase() : null;
  if (!ccy || typeof td !== "number" || !isFinite(td)) return null;
  const dp = ccy === "TWD" ? 0 : 2, r = Number(Math.abs(td).toFixed(dp)), sign = r === 0 ? "" : td > 0 ? "+" : "\u2212";
  return { zero: r === 0, text: sign + r.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp }) + " " + ccy };
}
/* 接了兩個以上帳戶的當日損益:只算真錢帳戶,同一種幣相加、不同幣並列不換算,是 0 的幣不寫(每一種都是 0 就留第一種);算不出來的帳戶寫「不含…」。
   accts = daemon equity().accounts。一個都算不出來、「不含…」的字還沒交、或整欄超過 DAY_MANY_MAX 個字 → null:只寫一部分會被當成全部 */
const DAY_MANY_MAX = 80;
function dayMany(accts, r, labels, full) {
  const sums = [], out = [];
  dayAccts(acctIds(r) || []).forEach((id) => {
    const a = (Array.isArray(accts) ? accts : []).find((x) => x && x.id === id), td = a && a.today && typeof a.today === "object" ? a.today.pnl : null;
    if (!a || !dayAmt(td, a.currency) || r.trade_accounts.some((x) => x && x.id === id && x.bound === false)) { out.push(id); return; }   // 剛解除連接、手上那份還留著它的數:不算
    const c = a.currency.toUpperCase(), s = sums.find((x) => x.c === c); if (s) s.v += td; else sums.push({ c, v: td });
  });
  if (!sums.length) return null;
  const amts = sums.map((s) => dayAmt(s.v, s.c)), live = amts.filter((x) => !x.zero);
  let text = fmt(labels.stDayPnl, { v: (live.length ? live : amts.slice(0, 1)).map((x) => x.text).join(" · ") });
  if (out.length) {
    const tpl = out.length === 1 ? labels.stDayExcl : labels.stDayExclN; if (!tpl) return null;
    const a = r.trade_accounts.find((x) => x && x.id === out[0]);
    text += fmt(tpl, { n: out.length, name: clean(a.name, 20) || venueWord(out[0].replace(/__a[0-9]{1,3}$/, ""), labels) });
  }
  return full || text.length <= DAY_MANY_MAX ? text : null;
}
function dayTail(o, labels, nowMs, full) {
  if (!o || !labels) return "";
  const parts = [], rep = o.report && typeof o.report === "object" ? o.report : {}, many = o.accts && labels.stDayPnl ? dayMany(o.accts, rep, labels, full) : null;
  // 只有一個數的:它是模擬的(o.venue)、或分不出是誰的(雲端整台加總,不帶 venue)而兩種都有 → 不寫;
  // 是模擬的,現在有任何真錢帳戶(剛換過去、手上那份還沒重讀)或這一輪讀不到回報,也不寫
  const whose = typeof o.venue === "string" ? o.venue : null;
  const mixed = !(whose && !isPaper(whose)) && ((!!whose && (!!rep.error || !isObj(rep.venues))) || ((!!whose || hasMoney(rep, true)) && hasMoney(rep, false)));
  const one = o.accts || mixed ? null : dayAmt(o.today && typeof o.today === "object" ? o.today.pnl : null, o.ccy);
  if (labels.stDayPnl && one) parts.push(fmt(labels.stDayPnl, { v: one.text }));
  const r = rep, ids = r.venues && typeof r.venues === "object" ? Object.keys(r.venues).filter((k) => VENUE_ID.test(k) && venueReady(r.venues[k])) : [];
  const accts = acctIds(r), here = (x) => (accts ? !(x.account || x.exchange) || accts.indexOf(String(x.account || x.exchange)) >= 0 : !x.exchange || ids.indexOf(String(x.exchange)) >= 0);
  const real = hasMoney(r, false), sim = (x) => real && (x.account || x.exchange ? isPaper(x.account || x.exchange) : hasMoney(r, true));   // 沒寫是誰的、兩種帳戶都有:分不出來,不算
  const day = TPE_DAY(nowMs), n = (Array.isArray(r.orders) ? r.orders : []).filter((x) => x && typeof x === "object" && here(x) && !sim(x)
    && x.fill_state !== "unconfirmed" && x.fill_state !== "unfilled" && tsMs(x.ts) != null && TPE_DAY(tsMs(x.ts)) === day).length;
  if (n === 1 && labels.stFill) parts.push(labels.stFill);
  else if (n > 1 && labels.stFills) parts.push(fmt(labels.stFills, { n }));
  return (many ? [many] : []).concat(parts.map((x) => clean(x, 40))).map((x) => " · " + x).join("");
}
/* 選單列那一行接的數字是兩個以上真錢帳戶的(加總的當日損益、成交筆數)→ 不寫任何一家的名字:回一份沒有 venue 的,statusLine 寫「真錢」。
   用全文判斷:太長沒寫出來的那一行跟提示寫同一個。只講一家的那兩態(登入停了、讀不到帳戶)要看得出是哪一家,名字留著;
   帶 venue 的當日損益只是那一個帳戶的,不算 */
function dayLine(line, o, labels, nowMs) {
  if (!line || line.money !== "real" || !o || line.state === "loginStopped" || line.state === "readFailing" || realAccts(o.report).length < 2) return line;
  return dayTail(typeof o.venue === "string" ? { ...o, today: null } : o, labels, nowMs, true) ? { ...line, venue: null } : line;
}
const notifTitle = (prefix, title) => (prefix ? prefix + title : title);
const quitDetail = (body, note) => (note ? body + "\n\n" + note : body);

/* 「留下 / 動作」兩顆鈕的原生確認框。noLink 之後 Windows 照陣列順序由左往右畫,Windows 慣例是動作在左、取消在最右;
   macOS 的 [留下, 動作] 本來就畫成「動作｜留下」(預設鈕在最右),不能跟著反。預設鈕與 Esc 一律落在留下那顆;goIndex = 動作那顆的回傳值 */
function stayGo(platform, stay, go) {
  const win = platform === "win32";
  return { buttons: win ? [go, stay] : [stay, go], defaultId: win ? 1 : 0, cancelId: win ? 1 : 0, goIndex: win ? 0 : 1 };
}

module.exports = { loginStopped, recAny, recsOff, realAccts, realTrading, paused, pausedHalts, addedBound, leftVenues, joinNames, clean, fmt, cloudLine, localLine, readFailing, localAlert, autoHalt, venueTpl, venueFill, haltRead, cloudTrading, statusLine, dayTail, dayLine, trayAcct, manyAccts, hasMoney, TPE_DAY, notifTitle, quitDetail, venueLabel, VENUE_LABELS, VENUE_ID, stayGo };
