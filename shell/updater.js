// Blave 電腦版 — 自動更新(主行程用;spec §13)。
//
// app 版號 = 框架版號:runtime / lib / references 是隨包的 extraResources,一次更新換一整包。
// 規則:
//   - 啟動後與之後每 4 小時查一次,失敗與電腦醒來時早點再試(下面 createUpdater 的 retry 那段);有新版就在背景下載。自己重啟只有 main.js scheduledInstall 一支(沒在下單、沒人在用才走):每天 06:00(spec desktop-update-pill §5),
//     以及手機對話開著、視窗收進背景時不等 06:00;其餘都等人按。
//   - 自動下單在跑的時候不安裝:「重新啟動並更新」那顆鈕在執行中是擋下來的(isTrading),
//     用戶先暫停、或正常結束 app(結束 = 停止下單)時才裝。結束時自動安裝是安全的——那一刻已經沒有東西在下單。
//   - 用戶的東西(策略、帳本、state/、workspace .env)都在 BLAVE_HOME,不在 app 包裡,更新碰不到。
//   - 沒有更新來源(開發版、沒設 BLAVE_UPDATE_URL 打出來的包)= 整個關掉,畫面只顯示版號。
//
// 這個檔不 require electron / electron-updater:由 main.js 注入,node 測試才跑得動。
const fs = require("fs"), path = require("path");
const sig = require("./updatesig");
const CHECK_EVERY_MS = 4 * 3600 * 1000;
const FIRST_CHECK_MS = 30 * 1000;   // 啟動後先讓 app 把該做的做完
const REFRESH_STALE_MS = 30 * 60 * 1000;   // refresh 這麼久沒有任何進度就當它卡死(Mac 交給 Squirrel 的本機 proxy 起不來時 promise 永遠不結束)
const CHECK_STALE_MS = 2 * 60 * 1000;   // 查版本(只抓一份 yml)這麼久沒回應:當成這次查詢失敗
const CHECK_RETRY_MS = 60 * 1000;                          // 查版本第一次失敗
const DL_RETRY_MS = [5, 15, 60].map((m) => m * 60 * 1000);   // 下載斷線,這幾次用完就等每 4 小時那一輪
const DL_PER_DAY = 4;                                      // 一次整包約 275 MB;只限自動觸發的,用戶自己按與最低版本閘不受限、也不計入
const CANCEL_WAIT_MS = 60 * 1000;                          // 第二次取消之後再等這麼久,還沒結束就不等了
const WAKE_MS = 60 * 1000, WAKE_FRESH_MS = 30 * 60 * 1000;   // 剛醒來網路還沒接上;剛查過就不用再查
const FAIL_STAGE ={ checking: "check", downloading: "download", staging: "staging", ready: "install", blocked: "install" };
// 這幾個位置 Squirrel 永遠暫存不了(volume = 唯讀的檔案系統,多半是磁碟映像;translocated = macOS 隔離執行的唯讀副本)。
// other_ro 只在錯誤本身就是 readonly 時才算:access() 失敗與 permission 類訊息都可能是 TCC 或暫存目錄一時沒權限,不等於這個位置裝不了
const RO_LOCS = ["volume", "translocated"];

/* opts:{ autoUpdater, nativeUpdater, feedUrl, currentVersion, isTrading(), onState(state), setTimer?, setOnce?, clearOnce?, log?, busy()?, now()? }
   busy() = 有人正要裝(停單並更新收工中、閒著自動裝準備中、確認框開著):這時已下載的那版不准被換掉
   state:{ phase, version?, percent?, error? }
     phase = off(沒有更新來源)| idle | checking | downloading | staging(下載完,系統正在驗章與暫存)|
             ready(已暫存,等重啟)| blocked(已暫存,但下單執行中)| error
   **ready 的定義是「Squirrel 已經驗過簽章、暫存好了」,不是「zip 下載完」**(稽核 M1):electron-updater 在 macOS 先 emit
   自己的 update-downloaded,之後才交給 Squirrel 抓 zip、驗章、暫存;那一步會失敗的情況很常見(從 DMG / Downloads 直接開
   = 唯讀的 translocation、沒簽章的包、磁碟滿、/Applications 沒寫入權)。所以要聽 electron 原生 autoUpdater 的
   update-downloaded 才算 ready;在那之後的 error 是安裝失敗,要講出來、也要能再試,不能吞掉。
   **Windows(NSIS)沒有 Squirrel 那一層**:electron-updater 自己下載 Setup.exe、驗 sha512 與簽章,它的 update-downloaded 就是
   「已暫存」;main.js 在 win32 不給 nativeUpdater(null),這裡就把那個事件直接當 ready——不然 phase 永遠卡在 staging。
   opts.signed = { keys }(只有 win32 給):包沒有 Authenticode,electron-updater 只比 yml 的 sha512,所以另外要求 yml 帶
   離線私鑰的簽章(updatesig.js)。驗在 electron-updater 下載完、暫存之前那一步(verifySignature),不過就不暫存、不裝。 */
function createUpdater(opts) {
  const au = opts.autoUpdater, log = opts.log || (() => {});
  const timer = opts.setTimer || ((fn, ms) => { const t = setInterval(fn, ms); if (t.unref) t.unref(); return t; });
  const setOnce = opts.setOnce || setTimeout, clearOnce = opts.clearOnce || clearTimeout;
  let feedUrl = opts.feedUrl || null;
  let state = { phase: feedUrl ? "idle" : "off", version: null, percent: null, error: null }, started = false, pushed = null, refreshing = false, refreshAt = 0;
  // lastErr:上一個處理過的 error 物件(去重用)。stuck = 這一輪確定在唯讀位置暫存失敗:不再查、不再下載,畫面請用戶搬(MOVE_NEEDED)
  let lastErr = null, stuck = false;
  const location = () => { try { return opts.location ? opts.location() : "na"; } catch (_) { return "na"; } };
  const now = opts.now || Date.now, busy = () => !!(opts.busy && opts.busy());
  // lastBad:上一次的結果是失敗。再查的那幾秒畫面不能退回「已是最新版」(renderer upPlan 看 checking 時的 failed)
  let lastBad = false;
  const push = () => { const ps = publicState(); pushed = pushKey(ps); try { opts.onState(ps); } catch (_) { /* 畫面壞掉不該影響更新 */ } };
  const set = (patch) => { if (patch.phase !== "checking") lastBad = patch.phase === "error"; state = { ...state, ...patch }; push(); };
  // 失敗在哪一步(埋點 update_failed):階段取自出錯那一刻的 phase,不是錯誤訊息
  let failErr = null;   // 最後一次失敗是哪一種(updateErrKind 的值)
  const fail = (stage, info, quiet) => { failErr = (info && info.err) || "none"; if (quiet) return; try { if (opts.onFail) opts.onFail(stage, info || { loc: location(), err: "none" }); } catch (_) { /* 追蹤不該影響更新 */ } };
  // 已下載的狀態每次讀都重新看一次「現在有沒有在下單」:下載完成當下在跑、之後暫停了,鈕要跟著解鎖
  // MOVE_NEEDED 的 phase 是 error、不會變 blocked:下單中另外帶 trading,更新圓鈕的「…」看它
  const publicState = () => ({ ...state, current: opts.currentVersion, phase: state.phase === "ready" || state.phase === "blocked" ? (opts.isTrading() ? "blocked" : "ready") : state.phase,
    ...(stuck ? { trading: !!opts.isTrading() } : {}), ...(lastBad && state.phase === "checking" ? { failed: true } : {}) });
  const pushKey = (ps) => ps.phase + (ps.trading ? ":trading" : "");

  /* 失敗後早點再試、電腦醒來補查、下載卡住(spec desktop-update-retry §1)。三者共用一個計時器:check()／refresh() 真的開始就清掉,
     所以不管幾種觸發疊在一起,最多只有一個在等。
     **ready / blocked 時不准走到這裡**:那時 check() 會去 refresh(),Windows 一找到更新的版本就先清掉已下載好的安裝檔。
     等的期間狀態會變,所以時間到了再看一次 phase,不靠排的那一刻。 */
  // dl:這次下載 { token, done(electron-updater 的下載 promise) }。free:這次檢查不受每日次數限制。wakeOk:上次失敗是查版本或網路類,醒來值得補查
  // hung:取消兩次都沒結束的那次下載——electron-updater 會一直接回它,所以它結束之前(或重開 app)只查、不下載。badDl:上次下載失敗過,之後照 DL_RETRY_MS 的節奏(bootupdate.js 那一輪看它)
  let hung = null, badDl = false, pend = null, badChecks = 0, dlTry = 0, okAt = null, dl = null, free = false, wakeOk = false, dls = { day: null, n: 0 };
  const disarm = () => { if (pend) clearOnce(pend); pend = null; };
  const arm = (ms, fn) => { disarm(); const h = setOnce(() => { if (pend === h) pend = null; fn(); }, ms); if (h && h.unref) h.unref(); pend = h; };
  const canRetry = () => !!feedUrl && !stuck && (state.phase === "idle" || state.phase === "error");
  const retryIn = (ms) => arm(ms, () => { if (canRetry()) check(); });
  const nextTry = () => { if (dlTry < DL_RETRY_MS.length) retryIn(DL_RETRY_MS[dlTry++]); else dlTry = 0; };
  const today = () => new Date(now()).toDateString();
  // mustUpdate:被最低版本閘擋著的期間,自動的查與重試也不受每日次數限制(不然網路差的人會卡到隔天)。每次現看,不記在某一次檢查上
  const must = () => { try { return !!(opts.mustUpdate && opts.mustUpdate()); } catch (_) { return false; } };
  const dlSpent = () => !free && !must() && dls.day === today() && dls.n >= DL_PER_DAY;
  const dlCount = () => { if (!free && !must()) dls = { day: today(), n: dls.day === today() ? dls.n + 1 : 1 }; };
  /* 問 feed 有沒有新版,加逾時:連線可能掛著不報錯(同 stalled() 的理由),不加的話狀態一直停在檢查中,之後每一次檢查、用戶自己按都被擋。
     逾時就斷線、當成失敗。electron-updater 在那次真的結束之前,再查都接回同一個 promise;asking = 它還沒結束。
     放棄之後它才回來的話,結果一律不看(各事件裡看 phase),下一次檢查接手的才算 */
  let asking = false;
  let applying = false;   // install() 真的開始了:接下來的錯誤是安裝的,不能當成那次查詢晚到的結果
  const ask = () => new Promise((res, rej) => {
    const h = setOnce(() => {
      log("update check got no answer, dropping it"); rej(new Error("update check timed out"));
      try { Promise.resolve(au.netSession.closeAllConnections()).catch(() => {}); } catch (_) { /* 沒斷成:下一次檢查再逾時一次 */ }
    }, CHECK_STALE_MS);
    if (h && h.unref) h.unref();
    asking = true; applying = false;   // 新的一次查詢:上次按了安裝卻沒重開的話,不能算到這次頭上
    const end = (go) => (x) => { asking = false; clearOnce(h); go(x); };
    Promise.resolve().then(() => au.checkForUpdates()).then(end(res), end(rej));
  });
  // 版本閘觸發的當下剛好有一次檢查在跑(那次可能受次數限制):閘只在狀態變的時候叫一次,所以記著,等它結束補一次。它自己開始下載、或已經排了重試就不用
  let owed = false;
  const payOwed = () => { if (!owed) return; owed = false; if (!pend && canRetry()) check({ free: true }); };
  // 查版本失敗:第一次多半是網路還沒通,1 分鐘後再試、不記;連續第二次起才記。斷線重試途中查不到,接著排下一次
  function checkFailed(e) {
    const first = ++badChecks === 1;
    wakeOk = true;
    fail("check", { loc: location(), err: updateErrKind(e) }, first);
    if (first) retryIn(CHECK_RETRY_MS); else if (dlTry) nextTry();
  }
  /* 下載中這麼久沒有進度:連線可能掛著不報錯(electron-updater 的逾時掛在 socket 事件,Electron 的 net 沒有那個事件)。
     只改狀態不夠:它的 downloadPromise 還掛著,下一次「下載」拿到的是同一個永遠不結束的 promise。所以先取消、等它真的結束,才當成失敗進重試。
     取消只讓整包下載那條當場結束,差量那條要等連線斷掉,所以兩個都做。等它結束還有一個理由:它收尾時會清空暫存資料夾,
     拖到下一版下載好之後才收尾就會清掉那一版。取消不會發 error 事件,狀態與紀錄在這裡寫。
     沒結束就再等一輪、再取消一次;還是沒結束就記一筆失敗、畫面照下載失敗講,不開第二個下載。之後它真的結束了才接著排重試 */
  function stalled() {
    if (state.phase !== "downloading") return;
    log("update download stalled, cancelling it");
    const mine = dl = dl || {};
    const lost = () => { dl = null; disarm(); badDl = true; fail("download", { loc: location(), err: "none" }); set({ phase: "error", error: "UPDATE_FAILED" }); };
    const ended = () => {
      if (hung && hung === mine) { hung = null; if (state.phase === "error") { wakeOk = true; nextTry(); } return; }
      if (dl !== mine || state.phase !== "downloading") return;   // 等的期間下載好了,或 error 事件已經處理過
      lost(); wakeOk = true; nextTry();
    };
    mine.cancels = (mine.cancels || 0) + 1;
    if (mine.cancels < 2) watchDownload();
    else arm(CANCEL_WAIT_MS, () => { if (dl !== mine || state.phase !== "downloading") return; log("update download did not end after two cancels; not starting another one"); hung = mine; wakeOk = false; lost(); });
    try { if (mine.token) mine.token.cancel(); } catch (_) { /* 下面斷線那步照做 */ }
    try { Promise.resolve(au.netSession.closeAllConnections()).catch(() => {}); } catch (_) { /* 下一輪再試 */ }
    Promise.resolve(mine.done).then(ended, ended);
  }
  const watchDownload = () => arm(REFRESH_STALE_MS, stalled);
  // 電腦醒來(main.js 接 powerMonitor)。取代正在等的那一次重試,不另外多給一次。驗章、權限、磁碟這類失敗醒來也不查
  function resume() {
    if (!started || !canRetry()) return false;
    if (state.phase === "error" ? !wakeOk : okAt === null || now() - okAt <= WAKE_FRESH_MS) return false;
    retryIn(WAKE_MS);
    return true;
  }

  function start() {
    if (started || !feedUrl) return false;
    started = true;
    if (opts.signed) {
      const why = sig.keysProblem(opts.signed.keys) || (typeof au.verifySignature !== "function" ? "electron-updater has no verifySignature hook" : null);
      // 驗不了就整個不更新(畫面只顯示版號),不退回只比 sha512
      if (why) { log("updates disabled: " + why); feedUrl = null; set({ phase: "off" }); return false; }
      requireSignature(opts.signed.keys);
    }
    au.autoDownload = true;
    au.autoInstallOnAppQuit = true;      // 結束 app = 已經停止下單,這時裝是安全的
    au.allowDowngrade = false;
    au.allowPrerelease = false;
    au.setFeedURL({ provider: "generic", url: feedUrl });
    au.on("checking-for-update", () => { if (!refreshing) set({ phase: "checking", error: null }); });
    au.on("update-available", (i) => {
      if (refreshing) return;
      if (state.phase !== "checking" && asking) { au.autoDownload = false; return; }   // 逾時放棄的那次晚到,或查的途中放棄的下載自己好了(ready):狀態不動。electron-updater 發完這個事件才看 autoDownload
      asking = false;   // 有答案了:緊接著來的錯誤是下載的,不能當成這次查詢的吞掉
      badChecks = 0;
      // 看查之前定的那個值,不重算:查的途中跨日或 hung 結束了,electron-updater 這一次照樣不下載
      if (!au.autoDownload) { log("update " + (i && i.version) + " found but not downloading it now"); set({ phase: "error", error: "UPDATE_FAILED" }); return; }
      dlCount(); set({ phase: "downloading", version: i && i.version, percent: 0 }); watchDownload();
    });
    au.on("update-not-available", () => { if (!refreshing && state.phase !== "checking" && asking) return;   // 同上
      if (!refreshing) set({ phase: "idle", version: null, checkedAt: Date.now() });   // 「已是最新版 · {t} 檢查過」用的時間
      if (!refreshing) { badChecks = 0; dlTry = 0; badDl = false; okAt = now(); }
    });
    au.on("download-progress", (p) => { if (refreshing) refreshAt = now(); else if (state.phase === "downloading") { set({ percent: p && Number.isFinite(p.percent) ? Math.floor(p.percent) : null }); watchDownload(); } });
    au.on("update-downloaded", (i) => {
      refreshing = false; disarm(); dlTry = 0; dl = null; badDl = false; wakeOk = false;
      if (opts.signed) {
        // 快取裡已經有同一個 sha512 的檔時,electron-updater 不重新下載、也就不走 verifySignature:在這裡再驗一次 yml。
        // 必須同步設 autoInstallOnAppQuit——發完這個事件它緊接著掛「結束時安裝」,看的就是這一刻的值
        const m = sig.verifyManifest(i, { keys: opts.signed.keys, feed: feedUrl, currentVersion: opts.currentVersion });
        au.autoInstallOnAppQuit = !m.error;
        if (m.error) { log("downloaded update rejected: " + m.error); badDl = true; fail("download", { loc: location(), err: "signature" }); set({ phase: "error", error: "UPDATE_FAILED" }); return; }
      }
      set({ phase: opts.nativeUpdater ? "staging" : "ready", version: i && i.version, percent: 100 });
    });
    if (opts.nativeUpdater) opts.nativeUpdater.on("update-downloaded", () => set({ phase: "ready", percent: 100 }));
    au.on("error", (e) => {
      if (refreshing) { log("update refresh failed, keeping " + state.version + ": " + (e && e.message)); return; }
      /* 同一次 Squirrel 失敗會收到兩次(electron-updater 6.8.12):MacUpdater 先把原生 error 轉發一次;下載 promise 還掛著
         nativeUpdater.once("error", reject) 時,同一個物件被 reject 進去,AppUpdater.downloadUpdate 的 dispatchError 再發一次。
         第二次 phase 已是 error,不擋會把 INSTALL_FAILED 蓋成 UPDATE_FAILED、多記一筆 other。只認同一個物件,新的錯誤照常處理 */
      if (e && e === lastErr) { log("update error repeated (same object), ignored"); return; }
      lastErr = e || null;
      log("update error: " + (e && e.message));
      if (asking && !applying && state.phase !== "checking") { asking = false; return; }   // 同上:失敗也不記、不動狀態。只吞這一個,之後的錯誤照常
      applying = false;
      if (stuck) return;   // 已經請用戶搬:之後再來的錯不蓋掉那一態(蓋成 UPDATE_FAILED 的話「檢查更新」會出現、按了卻不查)
      // 下載已經當成失敗、正在等下一次:晚到的錯誤不再記一次、也不能把那一次重試清掉
      if (state.phase === "error" && (pend || hung)) return;
      const installing = state.phase === "staging" || state.phase === "ready" || state.phase === "blocked";
      const loc = location(), err = updateErrKind(e), during = state.phase;
      disarm();
      if (during === "checking") { set({ phase: "error", error: "UPDATE_FAILED" }); checkFailed(e); return; }
      wakeOk = during === "downloading" && isNetworkErr(e);
      fail(FAIL_STAGE[during] || "other", { loc, err });
      // 只在量得到唯讀時才停:暫存失敗不等於在唯讀位置(同一輪重試成功過),不在「應用程式」也不等於不可寫
      if (state.phase === "staging" && (RO_LOCS.indexOf(loc) >= 0 || (loc === "other_ro" && err === "readonly"))) {
        stuck = true;
        set({ phase: "error", error: "MOVE_NEEDED" });
        try { if (opts.onReadOnly) opts.onReadOnly(loc); } catch (_) { /* 提示壞掉不該影響更新 */ }
        return;
      }
      set({ phase: "error", error: installing ? "INSTALL_FAILED" : "UPDATE_FAILED" });
      // 驗章、權限、磁碟滿、校驗不符再抓一次多半還是一樣,等每 4 小時那一輪
      if (during === "downloading") { dl = null; badDl = true; if (wakeOk) nextTry(); else dlTry = 0; }
    });
    timer(() => check(), CHECK_EVERY_MS);
    setOnce(() => check(), FIRST_CHECK_MS)?.unref?.();
    return true;
  }
  /* electron-updater 在 doDownloadUpdate 下載完(含差量組裝)、改名進快取之前叫 this.verifySignature(暫存檔):回字串 = 刪檔、
     發 ERR_UPDATER_INVALID_SIGNATURE。公開的 verifyUpdateCodeSignature 只在 app-update.yml 有 publisherName 時才會被叫到,
     未簽章包沒有,所以掛在這一層;原本那支(Authenticode)最後照叫,SignPath 接上後兩道都在。
     electron-updater 釘死 6.8.12,tests/check_shell_updatesig.js 會核對這個呼叫點還在。 */
  function requireSignature(keys) {
    let pending = null;
    const authenticode = au.verifySignature;
    au.disableWebInstaller = true;
    au.on("update-available", (i) => { pending = i; });   // 它先發這個才開始下載,拿到的就是等一下要下載的那份 yml
    au.verifySignature = async (file) => {
      try {
        const m = sig.verifyManifest(pending, { keys, feed: feedUrl, currentVersion: opts.currentVersion });
        if (m.error) { log("update rejected: " + m.error); return m.error; }
        if ((await sig.sha512File(file)) !== m.sha512) { log("update rejected: installer sha512 differs from the signed manifest"); return "installer sha512 differs from the signed manifest"; }
        return await authenticode.call(au, file);
      } catch (e) {
        log("update rejected: verification failed: " + (e && e.message));
        return "update verification failed";
      }
    };
  }
  /* 已下載(ready / blocked)時照樣查,但只在 feed 比已下載那版新才下載(同版再下載,Mac 會讓 Squirrel 整個重新暫存一次)。
     查的期間事件不動 phase、查失敗不動 phase:已下載那版還在。新版一開始下載:
     - Windows:electron-updater 在下載前就清掉 pending/ 裡的舊 Setup.exe(DownloadedUpdateHelper sha512 不同 → emptyDir),
       舊版已裝不了,phase 先切 downloading 再下載,之後失敗走一般的 error。
     - Mac:Squirrel 暫存的舊版在它自己的 ShipIt 快取,要到新 zip 下載完、交給 Squirrel 重新暫存時才被清掉,
       所以下載期間維持 ready(仍可裝),electron-updater 的 update-downloaded 之後才進 staging;下載失敗就留在舊的 ready。
     busy() 時不查;查的途中變 busy 就不下載(Windows 一下載舊安裝檔就沒了,停完單會裝不到)。今天的下載次數用完也一樣留著舊的。
     Mac 換新版途中失敗不進重試:舊的那版還能裝 */
  function refresh(o) {
    if (busy()) return false;
    if (refreshing && now() - refreshAt < REFRESH_STALE_MS) return false;
    free = !!(o && o.free);
    lastErr = null;   // 同 check()
    if (refreshing) log("update refresh stalled, starting over");
    disarm();
    refreshing = true; refreshAt = now();
    const restore = () => { au.autoDownload = true; };
    au.autoDownload = false;
    ask().then((r) => {
      restore();
      const v = r && r.isUpdateAvailable && r.updateInfo && r.updateInfo.version;
      if (!sig.newer(v, state.version)) { refreshing = false; return; }
      if (busy()) { refreshing = false; log("update " + v + " found but an install is under way; keeping " + state.version); return; }
      if (dlSpent()) { refreshing = false; log("update " + v + " found but today's downloads are used up; keeping " + state.version); return; }
      log("update " + v + " found while " + state.version + " is downloaded; fetching it");
      dlCount();
      if (!opts.nativeUpdater) { refreshing = false; set({ phase: "downloading", version: v, percent: 0, error: null }); watchDownload(); }
      const done = au.downloadUpdate(r.cancellationToken);
      if (!opts.nativeUpdater) dl = { token: r.cancellationToken, done };
      return done;
    }).catch((e) => {
      restore();
      if (refreshing) { refreshing = false; log("update refresh failed, keeping " + state.version + ": " + (e && e.message)); }
    });
    return true;
  }
  // o.free:用戶自己按、最低版本閘(main.js)——不受每日下載次數限制、也不計入
  function check(o) {
    if (state.phase === "ready" || state.phase === "blocked") return feedUrl ? refresh(o) : false;
    // stuck:這次啟動的位置永遠裝不上,重下載重試只是每 4 小時再失敗一次;搬過去重開(新的一輪)才再查
    if (stuck || !feedUrl || ["checking", "downloading", "staging"].indexOf(state.phase) >= 0) { if (state.phase === "checking" && o && o.free && must()) owed = true; return false; }
    disarm();
    free = !!(o && o.free);
    au.autoDownload = !hung && !dlSpent();   // 今天的次數用完(或上一次下載還掛著):照樣查,有新版也不下載;查完還原
    lastErr = null;   // 去重只管同一次失敗:electron-updater 會把失敗的 promise 快取起來,下一次檢查可能丟出同一個物件,不清就永遠停在 downloading
    // 按下去那一刻就講「檢查中」:electron-updater 的 checking-for-update 事件要等它連上 feed 才發,那之前畫面還停在舊的「已是最新版」
    set({ phase: "checking", error: null });
    // electron-updater 查 feed 失敗是先 emit error 再 reject:error 那支記過了(phase 已是 error)就不再記一次
    // 下載失敗(含驗章不過)已經由 error 事件處理過;downloadPromise 的 reject 接住,不留成 unhandled rejection
    ask().then((r) => { au.autoDownload = true; if (r && r.downloadPromise) { r.downloadPromise.catch(() => {}); if (state.phase === "downloading") dl = { token: r.cancellationToken, done: r.downloadPromise }; } })
      .catch((e) => { au.autoDownload = true; log("check failed: " + (e && e.message)); if (state.phase === "ready" || state.phase === "blocked") return; const counted = state.phase === "error"; set({ phase: "error", error: "CHECK_FAILED" }); if (!counted) checkFailed(e); })
      .then(payOwed);
    return true;
  }
  /* ready ↔ blocked、MOVE_NEEDED 的 trading 只跟著下單狀態變,沒有事件會 set():選單列 5 秒那一輪叫這支,跟上次推給畫面的不同才推(暫停後「…」拿掉、
     開始下單後補上)。其餘 phase 都由 set() 推,這裡不管 */
  function poll() {
    const ps = publicState();
    if ((ps.phase !== "ready" && ps.phase !== "blocked" && !stuck) || pushKey(ps) === pushed) return false;
    push();
    return true;
  }
  // 「重新啟動並更新」:只有已下載、而且現在沒有在下單才做。下單中要先收工,由 main.js restartToUpdate 決定(planRestart)
  // o.silent:Windows 閒著自動裝用,NSIS 帶 /S 不跳進度窗;第二個參數在 silent 時才生效(--force-run,裝完重開)。Mac 的 Squirrel 兩個都不看
  function install(o) {
    if (state.phase !== "ready" && state.phase !== "blocked") return { ok: false, error: "NOT_READY" };
    if (opts.isTrading()) return { ok: false, error: "TRADING" };
    applying = true; refreshing = false;   // 裝的時候出錯要照常講 INSTALL_FAILED,不當成背景查新版的失敗吞掉
    setImmediate(() => au.quitAndInstall(!!(o && o.silent), true));
    return { ok: true };
  }
  return { start, check, resume, install, poll, state: publicState, failErr: () => failErr, dlFailed: () => badDl };
}

/* 按「重新啟動以完成更新」(聊天那一格 / 關於列 / 選單列)之後怎麼走(spec-desktop-update-prompt-0.1.10 §0)。
   asking = 已經有確認框開著(跟結束攔截共用 quitAsking):不疊第二個。confirm = 下單中,先問、確認後收工再裝 */
function planRestart({ phase, turn, asking, trading }) {
  if (phase !== "ready" && phase !== "blocked") return "not_ready";
  if (turn) return "busy";
  if (asking) return "asking";
  return trading ? "confirm" : "install";
}

/* 搬到「應用程式」那一問怎麼走(§4;只有 macOS 打包版會遇到:Squirrel 在唯讀 / translocation 的位置裝不上)。main.js askMoveToApps 照這張表做,
   問之前與按「移」之後各判一次(按「移」之後一律當 manual 判)。
   manual = 用戶自己按(關於列的連結、更新圓鈕):不看拒絕過、這一輪問過沒。其餘都是自動:按過「不要移」、這一輪問過、下單中都不跳框(Wei 12-01)。
   回:skip | defer(自動:全部平倉中、長工作在跑、引擎在裝、回合在跑,之後同一輪補問)| ask | auth(要系統授權:只給「知道了」的提示)|
       trading / closing / held / job / engine(manual:提示原因,不搬)| turn(manual:畫面講回覆中)
   trading:搬移會重開 = 停單。closing:全部平倉會先掛 HALT,trading 那時是 false,但平倉行程還在送單,用的直譯器就在要被搬走的 bundle 裡。
   held:統一／群益還有部位,結束前要先問「這幾口不會平倉」,不替用戶搬。job:回測這類長工作在跑,搬完重開就白跑。
   引擎安裝中、搬移要授權(needsAuth)都不搬。觀察到的事實(10-13 兩次重現):第一次安裝時按「移」,安裝永遠停在「安裝引擎 已下載 0.0 MB」、鎖檔留著、兩個殭屍子行程;
   app.log 有 `cp: /Applications/Blave.app/Blave.app: Operation not permitted` 與
   `Failed to copy to applications directory even with authorization`(= 走了授權分支);預先關掉搬移就裝得完。
   機制未定案(稽核 2026-10-13 integ-0124 P1):最可能是 Electron 授權分支對 /bin/rm、/bin/cp
   各叫一次不指定 pid 的 wait(),搶走別的子行程(pip、`claude auth status`、登入 shell)的結束狀態,libuv 之後拿到 ECHILD、
   那個子行程的 close 永遠不發。所以擋兩層:needsAuth 讓授權分支根本不會被執行(不只保 pip);engine 留著,
   因為不必授權的成功路徑會把正在跑 pip 的那顆隨包 Python 丟進垃圾桶。背景編 .pyc 不算(enginesetup busy() 的註解):結束 app 時會被收掉 */
function movePlan({ manual, platform, packaged, inApps, declined, askedThisRun, trading, closing, held, job, engine, turn, needsAuth }) {
  if (platform !== "darwin" || !packaged || inApps) return "skip";
  if (!manual && (askedThisRun || declined)) return "skip";
  if (trading) return manual ? "trading" : "skip";
  if (closing) return manual ? "closing" : "defer";
  if (held) return manual ? "held" : "skip";
  if (job) return manual ? "job" : "defer";
  if (engine) return manual ? "engine" : "defer";
  if (turn) return manual ? "turn" : "defer";
  return needsAuth ? "auth" : "ask";
}
/* app.moveToApplicationsFolder() 會不會走授權分支。條件照抄 Electron 44.4.3 shell/browser/ui/cocoa/electron_bundle_mover.mm 的
   needAuthorization(升 Electron 時重對一次):/Applications 不可寫,或那裡已有同名 bundle 而它不可寫。判不出來一律當成要授權。
   用 access() 問、不看擁有者與權限位元:10-13 那顆 /Applications/Blave.app 是自己擁有的 755,授權分支照樣走了;
   同一台機器上 access(W_OK) 對它回 EPERM(macOS 的 App 管理保護)。
   回傳原因給提示框挑字:"exists" = 那裡已有一份(先判:標準帳號 + 已裝過的人該去開那份,不是再拖一次)、"apps" = 資料夾不可寫或判不出來、null = 不必授權 */
function moveAuthReason(exePath, appsDir = "/Applications") {
  const writable = (p) => { try { fs.accessSync(p, fs.constants.W_OK); return true; } catch (_) { return false; } };
  try {
    const dst = path.join(appsDir, path.basename(path.resolve(exePath, "../../..")));   // exe = X.app/Contents/MacOS/X
    if (fs.existsSync(dst) && !writable(dst)) return "exists";
    return writable(appsDir) ? null : "apps";
  } catch (_) { return "apps"; }
}
const moveNeedsAuth = (exePath, appsDir) => moveAuthReason(exePath, appsDir) !== null;

/* app bundle 在哪(埋點 update_failed 的 loc,也是 stuck 的判準)。只有 macOS 打包版有意義,其餘 "na"。
   translocated:路徑含 /AppTranslocation/(Gatekeeper 從隔離的位置開,唯讀掛載);apps:Electron isInApplicationsFolder;
   volume:bundle 本身 access(W_OK) 回 EROFS(唯讀的檔案系統,Squirrel 看的也是 statfs 的 MNT_RDONLY);
   其餘看上層資料夾可不可寫:other_writable／other_ro。/Applications 底下的 bundle 會因 App 管理保護回 EPERM,所以 apps 先判、不看權限 */
function appLocation({ platform, packaged, exePath, inApps, access }) {
  if (platform !== "darwin" || !packaged || typeof exePath !== "string") return "na";
  const bundle = path.resolve(exePath, "../../..");
  if (/\/AppTranslocation\//.test(bundle)) return "translocated";
  if (inApps) return "apps";
  const acc = access || ((p) => fs.accessSync(p, fs.constants.W_OK));
  const code = (p) => { try { acc(p); return null; } catch (e) { return (e && e.code) || "ERR"; } };
  if (code(bundle) === "EROFS") return "volume";
  return code(path.dirname(bundle)) === null ? "other_writable" : "other_ro";
}
/* 更新錯誤的類型(埋點 update_failed 的 err),只送列舉、不送原文。Electron 的 autoUpdater error 帶 domain／code(Squirrel 的 NSError);
   讀不到就比對訊息。字樣出處:Squirrel.Mac SQRLUpdater.m(SQRLUpdaterErrorReadOnlyVolume = 8,"Cannot update while running on a read-only volume")、
   SQRLCodeSignature.m("did not pass validation"、"Could not get code signature for running application")、
   electron-updater 的 ERR_UPDATER_INVALID_SIGNATURE。none = 呼叫端手上沒有錯誤物件(看門狗、下次啟動才發現沒換版) */
function updateErrKind(e) {
  if (!e) return "none";
  const msg = String(e.message || e), dom = typeof e.domain === "string" ? e.domain : "";
  if ((dom === "SQRLUpdaterErrorDomain" && e.code === 8) || /read-only volume/i.test(msg)) return "readonly";
  if (dom === "SQRLCodeSignatureErrorDomain" || e.code === "ERR_UPDATER_INVALID_SIGNATURE" || /code signature|did not pass validation|invalid signature/i.test(msg)) return "signature";
  if (/\b(EACCES|EPERM)\b|permission|not permitted/i.test(msg)) return "permission";
  return "other";
}

/* 網路類:斷線、逾時、睡著、伺服器 5xx(下載失敗後值得早點再試)。不改 updateErrKind:它的值跟 api 白名單綁在一起。
   只認得出來的才算,其餘(磁碟滿、校驗不符、沒見過的)照平常的節奏。Electron net 的 message 是 net::ERR_*(FILE_* 是本機檔案,磁碟滿也在裡面);
   5xx 有兩種寫法、另外兩句整句比對,都出自 builder-util-runtime 的 httpExecutor */
const NET_ERR = /net::ERR_(?!FILE_)[A-Z0-9_]+|\b(ECONNRESET|ECONNABORTED|ECONNREFUSED|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|EPIPE|ENETDOWN|ENETUNREACH|EHOSTUNREACH)\b|\bHTTP_ERROR_5\d\d\b|", status 5\d\d: |^Request timed out$|aborted by the server$/;
const isNetworkErr = (e) => !!e && updateErrKind(e) === "other" && NET_ERR.test((e.code ? e.code + " " : "") + String(e.message || e));

/* 開發版的假更新(spec desktop-update-pill §10):開發版沒有更新來源,膠囊與更新 modal 看不到。BLAVE_DEV_FAKE_UPDATE=1 或給一個 x.y.z,
   只在沒打包時生效;打包版一律 null(包裡帶著這個變數也不會變成「有新版」)。 */
function devFakeVersion(env, isPackaged) {
  const v = !isPackaged && env ? env.BLAVE_DEV_FAKE_UPDATE : null;
  if (!v) return null;
  return /^\d+\.\d+\.\d+$/.test(v) ? v : "9.9.9";
}
/* 同 createUpdater 的介面;install 不真的重開,只記一行並叫 opts.onInstall(main.js 幾秒後收回 restarting／quitConfirmed／draftOk)。
   兩條都會設 restarting(下單中那條還會先照真的流程停掉開發版的下單),所以收回之前看得到「重新啟動中…」 */
function createDevFake(opts) {
  const log = opts.log || (() => {});
  const publicState = () => ({ phase: opts.isTrading() ? "blocked" : "ready", version: opts.version, percent: 100, error: null, current: opts.currentVersion });
  let pushed = null;
  const push = () => { const ps = publicState(); pushed = ps.phase; try { opts.onState(ps); } catch (_) { /* 畫面壞掉不影響 */ } };
  return {
    start() { setTimeout(push, 1000).unref?.(); return true; },
    check() { push(); return true; },
    resume() { return false; },
    poll() { const ps = publicState(); if (ps.phase === pushed) return false; push(); return true; },
    install() {
      if (opts.isTrading()) return { ok: false, error: "TRADING" };
      log("dev fake update: install requested (not restarting)");
      try { if (opts.onInstall) opts.onInstall(); } catch (_) { /* 開發用 */ }
      return { ok: true };
    },
    state: publicState,
  };
}

module.exports = { createUpdater, planRestart, devFakeVersion, createDevFake, movePlan, moveNeedsAuth, moveAuthReason, appLocation, updateErrKind, isNetworkErr, CHECK_EVERY_MS };
