const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("blave", {
  // 聊天附件檔名上限:主行程 shell/attach.js 的 ATTACH_NAME_MAX,經 webPreferences.additionalArguments 進來(數字只寫在那一處)。0 = 沒拿到:畫面不擋,仍由主行程擋
  attachNameMax: Number(((process.argv || []).find((a) => a.indexOf("--blave-attach-name-max=") === 0) || "").split("=")[1]) || 0,
  hiddenBoot: (process.argv || []).includes("--blave-hidden-boot"),   // 隱藏重開的頁(renderer/hidden-boot.js)
  onHiddenBootShown: (fn) => ipcRenderer.on("hidden-boot-shown", () => fn()),
  hlTestnet: (process.argv || []).includes("--blave-hl-testnet"),   // 開發版接 Hyperliquid 測試網(main.js HL_TESTNET)
  platform: process.platform,   // app.js 掛到 <html data-platform>:Windows 的捲軸樣式只認這個記號
  detectAgents: () => ipcRenderer.invoke("detect-agents"),
  saveConnection: (choice) => ipcRenderer.invoke("save-connection", choice),
  loadConnection: () => ipcRenderer.invoke("load-connection"),
  openExternal: (url) => ipcRenderer.invoke("open-external", url),
  getLocale: () => ipcRenderer.invoke("get-locale"),
  deleteStrategy: (name) => ipcRenderer.invoke("delete-strategy", name),
  listSessions: () => ipcRenderer.invoke("list-sessions"),
  loadSessionImages: (id) => ipcRenderer.invoke("load-session-images", id),
  // 聊天結果卡(renderer/results.js):每輪一列 { ts, items },主行程驗形狀才落地
  saveTurnResults: (id, entry) => ipcRenderer.invoke("save-turn-results", id, entry),
  loadTurnResults: (id) => ipcRenderer.invoke("load-turn-results", id),
  loadSession: (id) => ipcRenderer.invoke("load-session", id),
  deleteSession: (id) => ipcRenderer.invoke("delete-session", id),
  listStrategies: () => ipcRenderer.invoke("list-strategies"),
  // 側欄偏好(renderer/stratflags.js):這台電腦的策略順序與旗標,存 userData 的 ui-prefs.json(主行程清洗);set 只動有帶的鍵,回清洗後的整份
  // 開機自動開啟(設定 › 一般):{ supported, on },on 是系統實際狀態
  autostart: () => ipcRenderer.invoke("autostart"),
  autostartSet: (on) => ipcRenderer.invoke("autostart-set", on === true),
  onLoginClick: (fn) => ipcRenderer.on("login-click", () => fn()),   // 點了開機提醒「自動下單還沒恢復」
  onNoticeClick: (fn) => ipcRenderer.on("notice-click", () => fn()),   // 點了「還有 N 個標的」那則
  noticeClickTake: () => ipcRenderer.invoke("notice-click-take"),
  loginClickTake: () => ipcRenderer.invoke("login-click-take"),   // 點的那一刻(毫秒);沒有 = 0,拿一次就沒了
  keepAwake: () => ipcRenderer.invoke("keep-awake"),
  keepAwakeSet: (on) => ipcRenderer.invoke("keep-awake-set", on === true),
  // 回覆好了通知我(設定 › 一般):開關與「系統通知已關閉」那一行;reply-cue 是回合結束時交給主行程判斷要不要發系統通知
  replyNotify: () => ipcRenderer.invoke("reply-notify"),
  replyNotifySet: (on) => ipcRenderer.invoke("reply-notify-set", on === true),
  replySoundSet: (on) => ipcRenderer.invoke("reply-sound-set", on === true),
  replyNotifyOs: () => ipcRenderer.invoke("reply-notify-os"),
  replyCue: (kind, snippet, sid, title) => ipcRenderer.send("reply-cue", { kind: String(kind), snippet: typeof snippet === "string" ? snippet : "", ...(typeof sid === "string" && sid ? { sid } : {}), ...(typeof title === "string" && title ? { title } : {}) }),
  theme: () => ipcRenderer.invoke("theme"),
  themeSet: (v) => ipcRenderer.invoke("theme-set", typeof v === "string" ? v : ""),
  redactText: (text) => ipcRenderer.invoke("redact-text", typeof text === "string" ? text : ""),   // 回合失敗卡「錯誤訊息」的原文:主行程遮過才上畫面
  errReportPending: (sid) => ipcRenderer.invoke("err-report-pending", typeof sid === "string" ? sid : null),   // sid = 剛結束那一輪的對話;沒帶 = 剛開 app
  errReportDecide: (id, action, always) => ipcRenderer.invoke("err-report-decide", String(id), String(action), always === true),
  errReportMode: () => ipcRenderer.invoke("err-report-mode"),
  errReportModeSet: (m) => ipcRenderer.invoke("err-report-mode-set", typeof m === "string" ? m : ""),
  slotFirstReply: () => ipcRenderer.invoke("slot-first-reply"),
  welcomePrefs: () => ipcRenderer.invoke("welcome-prefs"),
  mainMarket: () => ipcRenderer.invoke("main-market"),
  // { v, fresh } 改值;{ seal: true } 從連結畫面進工作頁;{ shown: true } 第二步畫出來了。主行程再驗一次值域
  mainMarketSet: (p) => ipcRenderer.invoke("main-market-set", p && typeof p === "object" ? { v: p.v, fresh: p.fresh === true, seal: p.seal === true, shown: p.shown === true, ab: p.ab === "a" || p.ab === "b" ? p.ab : null } : {}),
  onMainMarket: (fn) => ipcRenderer.on("main-market", (_e, s) => fn(s)),
  welcomePrefsSet: (p) => ipcRenderer.invoke("welcome-prefs-set", { ...(p && "done" in p ? { done: p.done === true } : {}), ...(p && "cloudDone" in p ? { cloudDone: p.cloudDone === true } : {}) }),
  abFirstReply: () => ipcRenderer.invoke("ab-first-reply"),   // 首開 A/B:{ g: "a"|"b", log } 或 null(不在實驗裡)
  introCheck: () => ipcRenderer.invoke("intro-check"),
  introSeen: () => ipcRenderer.invoke("intro-seen"),
  firstRunInfo: () => ipcRenderer.invoke("first-run-info"),   // 首開:{ fresh, turn, contract, ver, layout, flag } 或 null(讀不到,不出卡)
  firstRunConf: () => ipcRenderer.invoke("first-run-conf"),   // public_tiers 的 desktop.first_run(驗過)或 null(問不到)
  signupLinks: () => ipcRenderer.invoke("signup-links"),   // 連接框的開戶連結 [{ venue, url }];問不到 = []
  firstRunSet: (p) => ipcRenderer.invoke("first-run-set", p && "firstLayout" in p ? { firstLayout: p.firstLayout } : { firstRun: p ? p.firstRun : undefined }),   // 一次寫一格
  firstCompare: (p) => ipcRenderer.invoke("first-compare", p),   // 首開第二段:{ orig, mine } 各 { strategy, version } → 兩版重疊那一段的數字與判定,或 null
  stratPrefs: () => ipcRenderer.invoke("strat-prefs"),
  stratPrefsSet: (p) => ipcRenderer.invoke("strat-prefs-set", { stratOrder: p && p.stratOrder, stratFlags: p && p.stratFlags, stratGroups: p && p.stratGroups, stratGroupsCollapsed: p && p.stratGroupsCollapsed }),
  // agent 改資料夾的往返(renderer/stratflags.js sgAgentOn):主行程問 begin／push,畫面回 { ok } / { applied }
  onSgAgent: (fn) => ipcRenderer.on("sg-agent", (_e, m) => fn(m && typeof m === "object" ? { id: m.id, kind: m.kind, env: m.env, groups: m.groups } : {})),
  sgAgentReply: (id, r) => ipcRenderer.invoke("sg-agent-reply", id, { ok: !!(r && r.ok === true), applied: !(r && r.applied === false) }),
  // 雲端那一袋的部位大小(renderer/portfolio.js):存 ui-prefs.json、主行程綁這次登入;換人讀回 null
  mgSizingCloud: () => ipcRenderer.invoke("mg-sizing-cloud"),
  mgSizingCloudSet: (v) => ipcRenderer.invoke("mg-sizing-cloud-set", v),
  mgOptCloudSet: (v) => ipcRenderer.invoke("mg-opt-cloud-set", v),
  loadStrategy: (name) => ipcRenderer.invoke("load-strategy", name),
  strategyLogicI18n: (id, lang) => ipcRenderer.invoke("strategy-logic-i18n", id, lang),
  // 轉出檔「下載…」:主行程讀檔 + 開存檔框。ref = { session, id }(對話裡那張卡的快照)或 { strategy, target }(程式碼分頁);不過內容、不過路徑
  saveExport: (ref) => ipcRenderer.invoke("save-export", ref ? { session: ref.session, id: ref.id, strategy: ref.strategy, target: ref.target } : null),
  revealExport: (token) => ipcRenderer.invoke("reveal-export", token),   // 只收 saveExport 回的 token
  loadSessionExports: (id) => ipcRenderer.invoke("load-session-exports", id),
  // 策略版本(renderer/versions.js):這台電腦讀 strategies/<name>/versions/;雲端走 /cloud/version
  loadVersion: (name, n) => ipcRenderer.invoke("load-version", name, n),
  compareVersions: (name, a, b) => ipcRenderer.invoke("compare-versions", name, a, b),
  cloudVersion: (q) => ipcRenderer.invoke("cloud-version", { name: q && q.name, op: q && q.op, n: q && q.n, a: q && q.a, b: q && q.b }),
  // 完整歷史回測圖表(renderer/report-trades.js 往左補):這台電腦讀 strategies/<name>/chart/;雲端走 /cloud/chart_data
  loadChart: (q) => ipcRenderer.invoke("load-chart", { name: q && q.name, part: q && q.part, cid: q && q.cid, hash: q && q.hash }),
  cloudChart: (q) => ipcRenderer.invoke("cloud-chart", { name: q && q.name, part: q && q.part, cid: q && q.cid }),
  accountStatus: () => ipcRenderer.invoke("account-status"),
  authState: () => ipcRenderer.invoke("auth-state"),   // 登入狀態的單一來源:out / in / revoked
  balance: () => ipcRenderer.invoke("balance"),   // Blave 餘額:{ balance, trial } 或 null(讀不到);憑證在主行程
  // 方案狀態橫幅(renderer/planbanner.js):{ ok, active };force = 付款回程、登入切換。主行程說「可能變了」時叫 fn
  planBanner: (force) => ipcRenderer.invoke("plan-banner", force === true),
  onPlanBannerStale: (fn) => ipcRenderer.on("plan-banner-stale", () => fn()),
  // 改價 v3 付款框(renderer/planv3.js):報價、試用綁卡、綁卡付第一期、框內開主機、只開 888 階、付款頁回程
  plan3Quote: () => ipcRenderer.invoke("plan3-quote"),
  plan3BindTrial: (o) => ipcRenderer.invoke("plan3-bind-trial", o),
  plan3BindPay: (o) => ipcRenderer.invoke("plan3-bind-pay", o),
  plan3Addon: (o) => ipcRenderer.invoke("plan3-addon", o),
  plan3AgentStart: (o) => ipcRenderer.invoke("plan3-agent-start", o),
  plan3BindResult: () => ipcRenderer.invoke("plan3-bind-result"),
  plan3BindDrop: () => ipcRenderer.invoke("plan3-bind-drop"),
  strategyDataNeed: (name) => ipcRenderer.invoke("strategy-data-need", name),
  publicPricing: () => ipcRenderer.invoke("public-pricing"),
  txfQuote: () => ipcRenderer.invoke("txf-quote"),   // 台指期指數(雲端視角口數列的參考金額);問不到 = null
  twNames: () => ipcRenderer.invoke("tw-names"),   // 台股代號 → 名字 { "1438": "三地開發" };拿不到 = {}
  tradeLabels: (labels) => ipcRenderer.send("trade-labels", labels),
  p1Seen: (x) => ipcRenderer.send("p1-seen", x && typeof x === "object" ? { halt: x.halt, venue: x.venue, since: x.since } : null),   // 自動下單頁看過這一次的暫停／讀不到:重複提醒停(主行程驗形狀)
  cloudStatus: () => ipcRenderer.invoke("cloud-status"),
  cloudRefresh: () => ipcRenderer.invoke("cloud-refresh"),
  cloudStratPrefsSet: (p) => ipcRenderer.invoke("cloud-strat-prefs", { strat_order: p && p.strat_order, strat_flags: p && p.strat_flags, strat_groups: p && p.strat_groups, epoch: p && p.epoch, owner: p && p.owner }),   // 雲端 tab 側欄的順序 / 旗標 / 資料夾
  onCloudState: (fn) => ipcRenderer.on("cloud-state", (_e, s) => fn(s)),
  cloudEvents: (q) => ipcRenderer.invoke("cloud-events", q),
  cloudOverview: (q) => ipcRenderer.invoke("cloud-overview", q),
  cloudPerformance: (q) => ipcRenderer.invoke("cloud-performance", q),
  localPerformance: (q) => ipcRenderer.invoke("local-performance", q),
  flowWrite: (side, op, q, owner) => ipcRenderer.invoke("flow-write", side, op, q, owner),
  cloudStrategy: (name) => ipcRenderer.invoke("cloud-strategy", { name }),
  cloudStrategyLite: (name) => ipcRenderer.invoke("cloud-strategy-lite", { name }),
  // 雲端的報告清單 / 本體(renderer/reports.js):主行程打 api、圖換成 data URI 才交過來;force = 送出「新增報告」後的輪詢,跳過 5 分鐘快取
  cloudReports: (force) => ipcRenderer.invoke("cloud-reports", force),
  cloudReport: (id, ver) => ipcRenderer.invoke("cloud-report", id, ver),   // ver = 清單的 stored_at(同 id 覆寫後換一份)
  // 報告公開分享(renderer/report-share.js):view = "local" | "cloud";回 { code, share?, displayName? }(穩定代號,沒有憑證)
  shareState: (view, id) => ipcRenderer.invoke("share-state", view, id),
  sharePublish: (view, id, a) => ipcRenderer.invoke("share-publish", view, id, { byline: a && a.byline, confirmed: !!a && a.confirmed === true, update: !!a && a.update === true }),
  shareRevoke: (view, id) => ipcRenderer.invoke("share-revoke", view, id),
  // 設定 › 公開連結(renderer/report-sharelist.js):這個帳號所有公開中的報告;取消只給代碼
  shareList: () => ipcRenderer.invoke("share-list"),
  shareRevokeCode: (code) => ipcRenderer.invoke("share-revoke-code", code),
  // 報告存成 PDF(renderer/report-pdf.js):主行程開存檔框、自己讀報告、自己寫檔;回 { code: OK | CANCELED | BUSY | FAIL };OK 另帶 { dir, token }(token 給 revealExport)
  reportPdf: (view, id, ver, lang) => ipcRenderer.invoke("report-pdf", view, id, ver, lang),
  onReportPdfSaving: (fn) => ipcRenderer.on("report-pdf-saving", () => fn()),   // 存檔框按了儲存、開始產
  // 雲端寫入:只有指令名與參數過得來(金鑰不走這支,主行程也拒收);requestId = 重試時沿用上一趟那顆
  cloudSend: (cmd, args, requestId, configVersion, owner) => ipcRenderer.invoke("cloud-send", cmd, args, requestId, configVersion, owner),   // owner:trade.js trOwnerKey
  team: (op, fields) => ipcRenderer.invoke("team", op, fields),   // 團隊頁(主行程 shell/team.js):{ ok, body } 或 { ok:false, code, quote?, reason?, cause? }
  // 送上雲端／拉回這台電腦(shell/transfer.js):只給策略資料夾名與提議的新名字;檔與金鑰由主行程讀,這裡拿不到
  transferUp: (name, to, requestId, owner) => ipcRenderer.invoke("transfer-up", name, to, requestId, owner),
  transferUpCheck: (name) => ipcRenderer.invoke("transfer-up-check", name),
  transferDown: (name, to, owner) => ipcRenderer.invoke("transfer-down", name, to, owner),
  cloudAck: (id) => ipcRenderer.invoke("cloud-ack", id),   // 沒等到回條的暫停、平倉後來怎麼了(cloudcmd.js ackOf)
  // 雲端連交易所:金鑰只走這一支(cloud-send 拒收 credentials);回應只有 { ok, code, detail },沒有金鑰值
  cloudConnect: (a, owner) => ipcRenderer.invoke("cloud-connect", { venue: a && a.venue, apiKey: a && a.apiKey, secret: a && a.secret, passphrase: a && a.passphrase, keyChangeCode: a && a.keyChangeCode, lang: a && a.lang, account: a && a.account, name: a && a.name }, owner),
  // 雲端群益開通(cloud_capital.js):憑證檔由主行程開對話框讀進記憶體,這裡只拿得到檔名與代號
  capitalPick: () => ipcRenderer.invoke("capital-pick"),
  capitalCreds: (id, pw, o, owner) => ipcRenderer.invoke("capital-creds", { id, pw, keyChangeCode: o && o.keyChangeCode, lang: o && o.lang }, owner),
  capitalStep: (name, owner) => ipcRenderer.invoke("capital-step", name, owner),
  capitalUpload: (pw, owner) => ipcRenderer.invoke("capital-upload", pw, owner),
  capitalUnbind: (owner) => ipcRenderer.invoke("capital-unbind", owner),
  capitalForget: () => ipcRenderer.invoke("capital-forget"),
  // 統一本機開通(president_local.js):密碼送進主行程一次,這裡拿得回來的只有代號、張數、到期日、帳號
  presidentInfo: () => ipcRenderer.invoke("president-info"),
  presidentCreds: (account, password) => ipcRenderer.invoke("president-creds", { account, password }),
  presidentScan: () => ipcRenderer.invoke("president-scan"),
  presidentPick: () => ipcRenderer.invoke("president-pick"),
  presidentTcem: () => ipcRenderer.invoke("president-tcem"),
  presidentCert: (caPassword, source) => ipcRenderer.invoke("president-cert", { caPassword, source }),
  presidentStep: (name, o) => ipcRenderer.invoke("president-step", name, o || {}),
  // o = { close: true, requestId }:平倉後解除(close_then_unbind);沒帶 = 原本的直接解除
  presidentUnbind: (o) => ipcRenderer.invoke("president-unbind", o || {}),
  // 達錢行情連接(touchance_local.js):check／start／stop;結果看回報的 touchance_connect
  tcStep: (op) => ipcRenderer.invoke("tc-step", op),
  // 群益本機的憑證那一段(capital_local.js):拿得回來的只有代號、張數、到期日
  caplScan: () => ipcRenderer.invoke("capl-scan"),
  caplLocale: () => ipcRenderer.invoke("capl-locale"),
  caplWizard: () => ipcRenderer.invoke("capl-wizard"),
  caplRegion: () => ipcRenderer.invoke("capl-region"),
  caplPick: () => ipcRenderer.invoke("capl-pick"),
  caplImport: (pw) => ipcRenderer.invoke("capl-import", pw),
  caplForget: () => ipcRenderer.invoke("capl-forget"),
  caplInfo: () => ipcRenderer.invoke("capl-info"),
  caplConnect: (id, pw) => ipcRenderer.invoke("capl-connect", { id, pw }),
  caplStep: (name, o) => ipcRenderer.invoke("capl-step", name, o || {}),
  caplOld: (remove) => ipcRenderer.invoke("capl-old", remove === true),
  caplUnbind: (o) => ipcRenderer.invoke("capl-unbind", o || {}),
  // 永豐本機開通(sinopac_local.js):欄位送進主行程一次,拿得回來的只有代號與到期日;憑證檔路徑不回來
  sinopacInfo: () => ipcRenderer.invoke("sinopac-info"),
  sinopacPick: () => ipcRenderer.invoke("sinopac-pick"),
  sinopacBind: (a) => ipcRenderer.invoke("sinopac-bind", a || {}),
  sinopacStep: (name) => ipcRenderer.invoke("sinopac-step", name),
  sinopacClose: () => ipcRenderer.invoke("sinopac-close"),
  sinopacUnbind: (o) => ipcRenderer.invoke("sinopac-unbind", o || {}),
  // 富邦本機開通(fubon_local.js):同永豐那組,拿得回來的只有代號與到期日;沒有雲端那一組
  fubonInfo: () => ipcRenderer.invoke("fubon-info"),
  fubonPick: () => ipcRenderer.invoke("fubon-pick"),
  fubonBind: (a) => ipcRenderer.invoke("fubon-bind", a || {}),
  fubonStep: (name) => ipcRenderer.invoke("fubon-step", name),
  fubonClose: () => ipcRenderer.invoke("fubon-close"),
  fubonUnbind: (o) => ipcRenderer.invoke("fubon-unbind", o || {}),
  // 雲端主機的永豐開通(cloud_sinopac.js):同上,只回代號
  sinopacCloudPick: () => ipcRenderer.invoke("sinopac-cloud-pick"),
  sinopacCloudUpload: (a, owner) => ipcRenderer.invoke("sinopac-cloud-upload", a || {}, owner),
  sinopacCloudStep: (name, owner) => ipcRenderer.invoke("sinopac-cloud-step", name, owner),
  // 最低版本閘:{ blocked, min, current, checked_at };被擋時 trade-send 的啟動類回 UPDATE_REQUIRED、send-message 回 { blocked: "UPDATE_REQUIRED" }
  minVersionState: () => ipcRenderer.invoke("min-version-state"),
  onMinVersionState: (fn) => ipcRenderer.on("min-version-state", (_e, st) => fn(st)),
  // app 選單「顯示」的兩項:"local" | "cloud"
  onEnvSwitch: (fn) => ipcRenderer.on("env-switch", (_e, env) => fn(env)),
  updateState: () => ipcRenderer.invoke("update-state"),
  updateCheck: () => ipcRenderer.invoke("update-check"),
  updateMove: () => ipcRenderer.invoke("update-move"),   // 更新卡在唯讀位置時關於列的「移到應用程式」:主行程照搬移那一問的關卡走
  updateInstall: (opts) => ipcRenderer.invoke("update-install", { confirmed: !!(opts && opts.confirmed === true) }),   // confirmed = 已在 §4.1 按了重新啟動
  // 更新 modal 的主行程↔畫面往返:主行程送 update-ask → 畫面來拿 → 答 ok / 取消;update-ask-close = 主行程那邊已當取消,框收掉
  updateAskGet: () => ipcRenderer.invoke("update-ask-get"),
  updateAskAnswer: (id, ok) => ipcRenderer.invoke("update-ask-answer", id, ok === true),
  onUpdateAsk: (fn) => ipcRenderer.on("update-ask", () => fn()),
  onUpdateTradeBusy: (fn) => ipcRenderer.on("update-trade-busy", (_e, code) => fn(code)),   // 選單列／系統匣按更新,被還沒做完的交易擋下
  onUpdateAskClose: (fn) => ipcRenderer.on("update-ask-close", (_e, id) => fn(id)),
  updateNotes: () => ipcRenderer.invoke("update-notes"),   // { v, zh, en } | null:不在 update-state 廣播裡
  updateAuto: () => ipcRenderer.invoke("update-auto"),
  updateAutoSet: (on) => ipcRenderer.invoke("update-auto-set", on === true),
  updateShowBackup: () => ipcRenderer.invoke("update-show-backup"),   // 換版時備份的資料夾:主行程開 Finder(路徑不經畫面)
  tradeCloseNot: () => ipcRenderer.invoke("trade-close-not"),   // 換版時按的平倉沒有送出(重開後補講):[{ acct, at }],acct null = 整台
  tradeCloseNotAck: (accts) => ipcRenderer.invoke("trade-close-not-ack", accts),   // 部位都沒了,或按了〔知道了〕
  updateBootCancel: () => ipcRenderer.send("update-boot-cancel"),   // 剛開 app 那一則更新提示:只能取消、或在游標移上去時按住(計時在主行程)
  updateBootHold: (on) => ipcRenderer.send("update-boot-hold", on === true),
  onUpdateState: (fn) => ipcRenderer.on("update-state", (_e, st) => fn(st)),
  telemetryGet: () => ipcRenderer.invoke("telemetry-get"),
  telemetrySet: (on) => ipcRenderer.invoke("telemetry-set", on),
  telemetryInstallId: () => ipcRenderer.invoke("telemetry-install-id"),
  trackFeature: (name, props) => ipcRenderer.send("track-feature", name, props),   // 功能被使用:只有白名單裡的名字會落表(主行程驗);props 只有 telemetry.js FEATURE_EXTRA 點名的才帶得出去
  trackEvent: (ev, props) => ipcRenderer.send("track-event", ev, props),   // 卡在哪一步:事件與屬性值都由主行程對白名單驗
  featureFlags: () => ipcRenderer.invoke("feature-flags"),
  // 自帶資料來源:金鑰的值只經過 dataSrcSave／dataSrcSaveMany 一次;其餘三支只有名稱
  dataSrcList: () => ipcRenderer.invoke("datasrc-list"),
  dataSrcSave: (input) => ipcRenderer.invoke("datasrc-save", input),
  dataSrcSaveMany: (inputs) => ipcRenderer.invoke("datasrc-save-many", inputs),
  dataSrcBlockers: (name) => ipcRenderer.invoke("datasrc-blockers", name),
  dataSrcRemove: (name) => ipcRenderer.invoke("datasrc-remove", name),
  // 資料頁(手動更新＋補歷史):寫入一律經主行程交 lib/userdata.py;補歷史只交檔案的位元組,不交路徑
  udList: () => ipcRenderer.invoke("ud-list"),
  udDetail: (id) => ipcRenderer.invoke("ud-detail", id),
  udCreate: (input) => ipcRenderer.invoke("ud-create", input),
  udAdd: (input) => ipcRenderer.invoke("ud-add", input),
  udNeedsPublish: (input) => ipcRenderer.invoke("ud-needs-publish", input),
  udBlockers: (id) => ipcRenderer.invoke("ud-blockers", id),
  udRemove: (id) => ipcRenderer.invoke("ud-remove", id),
  udInbound: (input) => ipcRenderer.invoke("ud-inbound", input),
  udHasMap: (file) => ipcRenderer.invoke("ud-has-map", file),
  udPlan: (id, file, o) => ipcRenderer.invoke("ud-plan", id, file, o),
  udApply: (id, file, o) => ipcRenderer.invoke("ud-apply", id, file, o),
  udDiscard: (file) => ipcRenderer.invoke("ud-discard", file),
  udSnap: () => ipcRenderer.invoke("ud-snap"),
  udTurnRows: (snap, sid) => ipcRenderer.invoke("ud-turn-rows", snap, sid),
  udStale: (names) => ipcRenderer.invoke("ud-stale", names),
  udTradeStale: () => ipcRenderer.invoke("ud-trade-stale"),
  // 收集腳本:畫面只送草稿 id、資料 id 與用戶的選擇(名稱、排程選項、發布延遲);雜湊與金鑰對應留在主行程
  scTry: (cd) => ipcRenderer.invoke("ud-sc-try", cd),
  scCards: (sid) => ipcRenderer.invoke("ud-sc-cards", sid),
  scTarget: (cd) => ipcRenderer.invoke("ud-sc-target", cd),
  scDrafts: () => ipcRenderer.invoke("ud-sc-drafts"),
  scDiscard: (cd) => ipcRenderer.invoke("ud-sc-discard", cd),
  scEnable: (cd, choice) => ipcRenderer.invoke("ud-sc-enable", cd, choice),
  scReconfirm: (id, cd, choice) => ipcRenderer.invoke("ud-sc-reconfirm", id, cd, choice),
  scRun: (id) => ipcRenderer.invoke("ud-sc-run", id),
  scPause: (id) => ipcRenderer.invoke("ud-sc-pause", id),
  scResume: (id) => ipcRenderer.invoke("ud-sc-resume", id),
  scLog: (id) => ipcRenderer.invoke("ud-sc-log", id),
  // 設定 › Agent 規則:這台電腦的常駐規則與回覆語言。存檔回的是本機 daemon 的結果
  rulesState: () => ipcRenderer.invoke("rules-state"),
  rulesSave: (rules, base) => ipcRenderer.invoke("rules-save", { rules, base }),
  replyLangSave: (lang, custom) => ipcRenderer.invoke("reply-lang-save", { lang, custom }),
  // Binance 真錢連接:金鑰只經過 binanceConnect 一次(主行程查過權限才存);其餘三支不碰金鑰
  binanceIp: () => ipcRenderer.invoke("binance-ip"),
  binanceState: () => ipcRenderer.invoke("binance-state"),
  binanceRecheck: () => ipcRenderer.invoke("binance-recheck"),
  binanceConnect: (apiKey, secret) => ipcRenderer.invoke("binance-connect", { apiKey, secret }),
  // OKX / BingX / Gate.io / Bybit 綁在這台電腦:金鑰只經過這一次(主行程驗形狀、送 daemon),回應只有代號
  // 新增帳戶／換加開帳戶的金鑰(多帳戶;main.js acct-add):金鑰只經過這一次
  acctAdd: (a) => ipcRenderer.invoke("acct-add", { venue: a && a.venue, apiKey: a && a.apiKey, secret: a && a.secret, passphrase: a && a.passphrase, account: a && a.account, name: a && a.name }),
  venueConnect: (a) => ipcRenderer.invoke("venue-connect", { venue: a && a.venue, apiKey: a && a.apiKey, secret: a && a.secret, passphrase: a && a.passphrase }),
  // Hyperliquid(hyperliquid_local.js):私鑰不經過畫面,回應只有代號與帳戶 id
  hlConnect: (a) => ipcRenderer.invoke("hl-connect", { env: a && a.env, account: a && a.account, keyChangeCode: a && a.keyChangeCode, owner: a && a.owner }),
  hlState: () => ipcRenderer.invoke("hl-state"),
  hlReopen: (env) => ipcRenderer.invoke("hl-reopen", env),
  hlFee: (env, fresh) => ipcRenderer.invoke("hl-fee", { env, fresh: fresh === true }),
  hlFeeOpen: (env, account, ask) => ipcRenderer.invoke("hl-fee-open", { env, account, ask: ask === true }),
  hlFeeDismiss: (env, account) => ipcRenderer.invoke("hl-fee-dismiss", { env, account }),
  onBinanceState: (fn) => ipcRenderer.on("binance-state", (_e, st) => fn(st)),
  onOpenSession: (fn) => ipcRenderer.on("open-session", (_e, id) => fn(typeof id === "string" ? id : "")),   // 點了回合結束的系統通知
  onReplySound: (fn) => ipcRenderer.on("reply-sound", () => fn()),   // 回合結束、視窗不在前面、提示音開著:主行程叫畫面響那一聲
  tradeStatus: () => ipcRenderer.invoke("trade-status"),
  tradeEvents: (q) => ipcRenderer.invoke("trade-events", q),
  tradeEquity: (q) => ipcRenderer.invoke("trade-equity", q),
  tradeSend: (cmd, args, requestId, intent, stops) => ipcRenderer.invoke("trade-send", cmd, args, requestId, intent, stops),   // 參數順序同 renderer 的 envApi.tradeSend;intent = "start:<按下的>:<預選>",主行程記 trade_started 的 mode / pre;stops = 先存金額那一趟回條帶的暫停次數
  modelOptions: (kind) => ipcRenderer.invoke("model-options", kind),
  loadModelPrefs: () => ipcRenderer.invoke("load-model-prefs"),
  saveModelPrefs: (prefs) => ipcRenderer.invoke("save-model-prefs", prefs),
  startOAuth: (lang, intent) => ipcRenderer.invoke("start-oauth", lang, intent),
  cancelOAuth: () => ipcRenderer.invoke("cancel-oauth"),
  reopenOAuth: () => ipcRenderer.invoke("reopen-oauth"),
  clearConnection: () => ipcRenderer.invoke("clear-connection"),
  hasBlaveToken: () => ipcRenderer.invoke("has-blave-token"),
  // 自帶 API 金鑰(renderer/apikey.js):金鑰值只經過 apikeySet 一次(主行程先打供應商驗過才存);test 重驗已存的那把、remove 刪掉、cancel 中止驗證。
  // **沒有讀出金鑰的路**:回應只有 { ok, code, status },存了哪一家跟著 detectAgents 回來(apikey.saved)
  apikeySet: (a) => ipcRenderer.invoke("apikey-set", { preset: a && a.preset, key: a && a.key, connect: !!a && a.connect === true }),
  apikeyTest: () => ipcRenderer.invoke("apikey-test"),
  apikeyRemove: () => ipcRenderer.invoke("apikey-remove"),
  apikeyCancel: () => ipcRenderer.invoke("apikey-cancel"),
  // 策略庫(renderer/library.js):清單由主行程打 api(畫面的 CSP 不外連);購買帶登入憑證、只在主行程;已安裝對照表存 userData
  libraryList: (lang, force) => ipcRenderer.invoke("library-list", lang, force),
  libraryReport: (id, lang) => ipcRenderer.invoke("library-report", id, lang),
  libraryPurchase: (id, confirmTopup, box) => ipcRenderer.invoke("library-purchase", id, confirmTopup, box),
  libraryBindBuy: (id, opts) => ipcRenderer.invoke("library-bind-buy", id, opts),
  libraryBindResult: () => ipcRenderer.invoke("library-bind-result"),
  libraryCheckoutQuote: (id) => ipcRenderer.invoke("library-checkout-quote", id),
  libraryCardCheckout: (id, o) => ipcRenderer.invoke("library-card-checkout", id, o),
  libraryInstalled: (patch) => ipcRenderer.invoke("library-installed", patch),
  libraryPurchases: () => ipcRenderer.invoke("library-purchases"),
  libraryDelisted: (lang) => ipcRenderer.invoke("library-delisted", lang),
  libraryOwnedOpened: (id) => ipcRenderer.invoke("library-owned-opened", id),
  libraryDownload: (id) => ipcRenderer.invoke("library-download", id),
  // 本機報告(renderer/reports.js):信封清單 / 一份本體 + sidecar 圖(data URI);renderer 不碰 fs
  reportsList: () => ipcRenderer.invoke("reports-list"),
  reportLoad: (id) => ipcRenderer.invoke("report-load", id),
  cancelAgentLogin: () => ipcRenderer.invoke("cancel-agent-login"),
  agentLogin: (kind) => ipcRenderer.invoke("agent-login", kind),
  onAgentLoginSpawned: (fn) => ipcRenderer.on("agent-login-spawned", () => fn()),   // 登入行程 spawn 了(偵測跑完之後)
  signOutBlave: () => ipcRenderer.invoke("sign-out-blave"),
  mobileViewState: () => ipcRenderer.invoke("mobile-view-state"),
  mobileViewSet: (on) => ipcRenderer.invoke("mobile-view-set", on === true),
  // 手機 App 跟這台電腦對話(relay.js):只有開關、同步進度與數字,沒有憑證與對話內容
  relayState: () => ipcRenderer.invoke("relay-state"),
  relaySet: (on) => ipcRenderer.invoke("relay-set", on === true),
  relayRetry: () => ipcRenderer.invoke("relay-retry"),
  relayPhones: () => ipcRenderer.invoke("relay-phones"),
  relayAskShown: (id) => ipcRenderer.invoke("relay-ask-shown", String(id || "")),
  relayAskNo: (id) => ipcRenderer.invoke("relay-ask-no", String(id || "")),
  relayNoticeShown: (id) => ipcRenderer.invoke("relay-notice-shown", String(id || "")),
  relayNoticeClose: (id) => ipcRenderer.invoke("relay-notice-close", String(id || "")),
  onRelayState: (fn) => ipcRenderer.on("relay-state", (_e, st) => fn(st && typeof st === "object" ? st : null)),
  ensureEngine: () => ipcRenderer.invoke("ensure-engine"),
  sendMessage: (payload) => ipcRenderer.invoke("send-message", payload),
  stopTurn: (sid) => ipcRenderer.invoke("stop-turn", typeof sid === "string" ? sid : null),   // true = 停止旗標寫下了;結果照樣等 turn-end。沒帶 sid = 只有一條在跑時停它
  turnsState: () => ipcRenderer.invoke("turns-state"),   // [{ sid, phase, origin }]:畫面重載時補回哪幾條在跑
  // 對話分頁(renderer/chattabs.js):開著哪些／順序／選中存 ui-prefs;⌘T／⌘W 由選單送來;手機來的對話開成背景分頁;最後一個分頁關掉時請主行程關窗
  tabsPrefs: () => ipcRenderer.invoke("tabs-prefs"),
  tabsPrefsSet: (p) => ipcRenderer.invoke("tabs-prefs-set", p && typeof p === "object" ? { tabs: Array.isArray(p.tabs) ? p.tabs.filter((x) => typeof x === "string") : [], sel: typeof p.sel === "string" ? p.sel : null } : null),
  onTabNew: (fn) => ipcRenderer.on("tab-new", () => fn()),
  onTabClose: (fn) => ipcRenderer.on("tab-close", () => fn()),
  onTabGo: (fn) => ipcRenderer.on("tab-go", (_e, n) => fn(n)),
  onTabOpen: (fn) => ipcRenderer.on("tab-open", (_e, o) => fn(o && typeof o === "object" ? { sid: typeof o.sid === "string" ? o.sid : "", origin: o.origin === "mobile" ? "mobile" : "desktop", focus: o.focus !== false, echo: typeof o.echo === "string" ? o.echo : "", since: Number.isFinite(o.since) ? o.since : 0 } : null)),
  windowClose: () => ipcRenderer.send("window-close"),
  // 安裝進度(renderer/engine.js):主行程那一份快照,拉一次 + 之後每次變動推過來
  engineState: () => ipcRenderer.invoke("engine-state"),
  onEngineState: (fn) => ipcRenderer.on("engine-state", (_e, s) => fn(s)),
  // Codex 引擎隨包(main.js codexPkg):按〔連結〕／〔再試一次〕(reinstall = 隨包那顆跑不起來時重抓);進度拉一次 + 之後推過來
  codexPkgEnsure: (o) => ipcRenderer.invoke("codex-pkg-ensure", o && o.reinstall === true ? { reinstall: true } : null),
  codexPkgState: () => ipcRenderer.invoke("codex-pkg-state"),
  onCodexPkgState: (fn) => ipcRenderer.on("codex-pkg-state", (_e, s) => fn(s)),
  onTurnEvent: (fn) => ipcRenderer.on("turn-event", (_e, c) => fn(c)),
  onTurnEnd: (fn) => ipcRenderer.on("turn-end", (_e, r) => fn(r)),
  onWindowActive: (fn) => ipcRenderer.on("window-active", (_e, on) => fn(on === true)),
  // 內建瀏覽器(renderer/browser.js):只送分頁 id、中欄 bounds、用戶動作;網址只有用戶在網址列自己打的
  onBrowserEvent: (fn) => ipcRenderer.on("browser-event", (_e, ev) => fn(ev)),
  browserExpand: (id, bounds) => ipcRenderer.invoke("browser-expand", id, bounds),
  browserBounds: (bounds) => ipcRenderer.send("browser-bounds", bounds),
  browserCollapse: () => ipcRenderer.invoke("browser-collapse"),
  browserTakeover: (id) => ipcRenderer.invoke("browser-takeover", id),
  browserHandback: (id) => ipcRenderer.invoke("browser-handback", id),
  browserUserDone: (id, choice) => ipcRenderer.invoke("browser-user-done", id, choice),
  browserNavigate: (id, url) => ipcRenderer.invoke("browser-navigate", id, url),
  browserReload: (id) => ipcRenderer.invoke("browser-reload", id),
  browserOpenLive: (sessionId, snapshotId) => ipcRenderer.invoke("browser-open-live", sessionId, snapshotId),
  browserShowLive: (url) => ipcRenderer.invoke("browser-show-live", url),   // 點瀏覽卡:開即時頁(分頁還在就切過去)
  browserSnapshot: (sessionId, snapshotId) => ipcRenderer.invoke("browser-snapshot", sessionId, snapshotId),
  browserHistory: (sessionId) => ipcRenderer.invoke("browser-history", sessionId),
  browserBlockVisible: (on) => ipcRenderer.send("browser-block-visible", on),
  browserOpenExternal: (id) => ipcRenderer.invoke("browser-open-external", id),
  browserPrefs: () => ipcRenderer.invoke("browser-prefs"),
  browserPrefsSet: (p) => ipcRenderer.invoke("browser-prefs-set", p),
  browserClear: () => ipcRenderer.invoke("browser-clear"),
  tvOpen: () => ipcRenderer.invoke("tv-open"),
  // 靈感捕捉(main.js「靈感捕捉」、browser/hub.js):key 只有 tv / web;歷史的列不帶網址,開來源送編號
  hubOpen: (key) => ipcRenderer.invoke("hub-open", key),
  tvSigned: () => ipcRenderer.invoke("tv-signed"),
  ideaList: () => ipcRenderer.invoke("idea-list"),
  ideaOpen: (id) => ipcRenderer.invoke("idea-open", id),
  ideaOpenLink: (url) => ipcRenderer.invoke("idea-open-link", url),
  ideaDelete: (id) => ipcRenderer.invoke("idea-delete", id),
  ideaUndo: (id) => ipcRenderer.invoke("idea-undo", id),
  ideaUndoClear: () => ipcRenderer.send("idea-undo-clear"),
  onIdeasChanged: (fn) => ipcRenderer.on("ideas-changed", () => fn()),
  browserChartOpen: (sessionId) => ipcRenderer.invoke("browser-chart-open", sessionId),
  pineInstall: (ref) => ipcRenderer.invoke("pine-install", ref ? { session: ref.session, id: ref.id, strategy: ref.strategy } : null),
});
