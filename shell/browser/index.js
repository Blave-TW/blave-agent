// 電腦版內建瀏覽器(主行程):分頁(WebContentsView)、隔離 session、網路層政策、agent 工具、畫面事件、快照。
// 契約:.claude/output/specs/desktop-browser-agent-tools-2026-09-26.md(工具與安全)、
//       .claude/output/specs/desktop-browser-mcp-interface-2026-09-26.md(MCP 介面,凍結)、
//       .claude/output/designer/spec-desktop-browser-2026-09-26.md §7(畫面事件)。
// renderer 不持有任何頁面物件:只收 browser-event、只送 id 與 bounds。
"use strict";
const policy = require("./policy");
const gate = require("./gate");
const C = require("./content");
const { createTabs } = require("./tabs");
const { createPage } = require("./cdp");
const { createPace } = require("./pace");
const { createMcpServer } = require("./mcp");
const { createSnapshots } = require("./snapshots");
const { createCapture, sweepCites } = require("./capture");
const { TOOLS, INSTRUCTIONS } = require("./tools");
const IP = require("./inpage");
const VF = require("./verify");
const { TV_CHART } = require("./pine");
const tvg = require("./tvgate");
const soc = require("./socialgate");
const IT = require("./ideaturn");

const PARTITION = "persist:agent-browser";
const LOAD_TIMEOUT_MS = 20000, WAIT_MAX_MS = 25000, AGENT_WINDOW_MS = 3000, PRESS_MS = 5000 /* 按下去之後多久內開的視窗算他按的,同瀏覽器 */, SEARCH_LOAD_MS = 12000;
/* 讀得到就算好,不等所有資源載完(實測 09-28:廣告多的新聞站永遠到不了 load,browser_wait 四次各等滿 20–25 秒)。
   READY_TEXT_MIN:主文件解析完之後,40 字以上的段落合計至少這麼多字,而且連續兩次量到的字數一樣(內容不再長)才算;每 EARLY_EVERY_MS 量一次。
   WAIT_STRAGGLER_MS:等好幾頁時,第一頁好了之後最多再等其他頁這麼久就先回。READ_WAIT_MS:browser_read 遇到還在載的頁自己短等的上限 */
const READY_TEXT_MIN = 400, EARLY_EVERY_MS = 700, WAIT_STRAGGLER_MS = 3000, READ_WAIT_MS = 5000;
const THUMB_EVERY_MS = 2000, THUMB_W = 240;
const TV_SHOT_MAX = 1568;   // 用戶開著的那一頁與圖表頁截圖的長邊上限(px):線要讀得準(references/drawn-lines.md)
const BROKER_WAIT_MS = 6000;   // 圖表頁還沒載到說得出有沒有接券商:最多等這麼久
const TV_LOGIN = "sessionid";   // 圖表網站的登入 cookie(它的 cookie 政策列為認證用;實測沒登入的瀏覽器沒有這一顆)
const PARK_X = 20000;   // 不在畫面上的分頁停在視窗外(實測:沒掛上視窗的 view 拍不到縮圖,掛在視窗外可以)
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * o: { electron: { WebContentsView, session, nativeImage }, stateDir, getWin(), uiLang(), openWeb(url), track(name),
 *      loadPrefs() → {enabled}, savePrefs(p), version, reducedMotion(), notify(kind)?(app 不在前景時的系統通知),
 *      ideas?(靈感捕捉的歷史,shell/ideas.js),
 *      userPresent()?(視窗在不在畫面上;沒給就自己問視窗), engines?(搜尋引擎表,預設 verify.js 的 ENGINES) }
 */
function createBrowser(o) {
  const E = o.electron;
  // 背景分頁一律用桌機視窗排版(agent 讀到桌機版內容、縮圖也是桌機版);只有顯示到中欄時才換成中欄大小
  let ses = null, win = null, cur = null, seq = 0;
  // OAuth 登入子視窗(白名單身分提供者的 window.open;細節與邊界見 oauth.js)
  const oauth = require("./oauth").createOauth({ electron: E, session: () => session(), getWin: () => o.getWin(), registrable: policy.registrable });
  let pendingOauth = null;   // setWindowOpenHandler 放行的那一個(did-create-window 接管時比對)
  // canon 第 4 條裁定:@eN ref 標籤對用戶不顯示(只留 1.5px 墨色目標 outline);
  // 標籤退到開發模式旗標——環境變數,預設關(除錯 agent 的元素定位時才開)
  const DEV_MARKS = process.env.BLAVE_BROWSER_DEV_MARKS === "1";
  const parkSize = { width: 1280, height: 800 };
  let expanded = null, blockVisible = false, thumbTimer = null;
  const views = new Map();          // tab id → { view, wc, page, loadTimer, lastReq, http }
  const wcTab = new Map();          // webContents id → tab id
  const agentUntil = new Map();     // webContents id → 時間戳:這之前的導覽/POST 算 agent 觸發
  const backstop = new Map();       // webContents id → { kind, detail }
  const snaps = createSnapshots(o.stateDir);
  let prefs = Object.assign({ enabled: true }, (o.loadPrefs && o.loadPrefs()) || {});
  let mcp = null;
  const ideaTurns = IT.createTurns((row, mine) => (o.ideas ? o.ideas.add(row, mine) : null));
  /* agent 能不能對這個網址動手:網址政策之外,〔找靈感〕那一輪沒勾的渠道也不行(ideaturn.js)。用戶自己的分頁不歸後面那條管。
     find 不給 = 拿著租約的這一輪,而且只管它那條對話的分頁;還沒拿租約的(openPage)自己帶 */
  const agentNo = (url, t, find) => policy.agent(url) || (own(t) ? null : IT.offList(find !== undefined ? find : cur && (!t || t.scope === cur.sessionId) ? cur.find : null, url));
  const engines = o.engines || VF.ENGINES;
  const searchGate = VF.createGate({ now: () => Date.now(), sleep });

  const tabs = createTabs({ create: createView, destroy: destroyView, emit: (type, p) => emit(type, p) });

  function emit(type, payload) {
    // 記住畫面的網址列現在是哪一個(「用系統瀏覽器開」要跟它一致):t.shown = 頁的網址,t.refused = 擋下頁講的那個,蓋在它上面。只在畫面會換的這幾種事件動
    if (/^page_(open|nav|loaded|blocked)$/.test(type) && payload.kind !== "download") {
      const t = tabs.get(payload.id), v = t && views.get(t.id);
      if (t && (type === "page_nav" || type === "page_blocked")) t.refused = null;
      if (t && payload.url && type !== "page_blocked") t.shown = type === "page_loaded" && v ? v.wc.getURL() : t.url;
    }
    const w = win || (o.getWin && o.getWin());
    if (!w || w.isDestroyed()) return;
    const sid = payload && payload.session_id !== undefined ? payload.session_id : cur ? cur.sessionId : null;
    try { w.webContents.send("browser-event", Object.assign({ type, session_id: sid, turn: tabs.turn(), seq: ++seq }, payload || {})); } catch (_) { /* 視窗正在關 */ }
  }

  // ── session:獨立 partition,權限全拒(例外一項見下),網路層政策,下載全擋 ──
  function session() {
    if (ses) return ses;
    ses = E.session.fromPartition(PARTITION);
    // 唯一的例外:用戶自己開的那一格圖表要把他複製的東西寫進剪貼簿(tv.js permOk;這個 partition 還有 agent 的分頁與登入視窗,不整個放行)
    ses.setPermissionRequestHandler((wc, perm, cb, details) => cb(tv.allow("request", wc ? wcTab.get(wc.id) : null, perm, details)));
    ses.setPermissionCheckHandler((wc, perm, _origin, details) => tv.allow("check", wc ? wcTab.get(wc.id) : null, perm, details));
    ses.setDevicePermissionHandler(() => false);
    // 用戶在自己那一格圖表登入或登出了(tv.js):只看這顆 cookie 在不在,不讀值
    if (o.tvDraw === true) ses.cookies.on("changed", (_e, c, _cause, removed) => { if (c && c.name === TV_LOGIN && /(^|\.)tradingview\.com$/i.test(c.domain || "")) tv.cookie(!removed).catch(() => {}); });
    for (const ev of ["select-hid-device", "select-serial-port", "select-usb-device"]) ses.on(ev, (e, _d, cb) => { e.preventDefault(); try { cb(ev === "select-serial-port" ? "" : null); } catch (_) { /* 版本差異 */ } });
    ses.on("will-download", (e, item, wc) => {
      e.preventDefault(); try { item.cancel(); } catch (_) { /* 已取消 */ }
      const id = wc && wcTab.get(wc.id);
      const name = C.scrub(item.getFilename ? item.getFilename() : "", 200);
      if (id) { emit("page_blocked", { id, kind: "download", detail: name }); if (wc && agentActive(wc.id)) backstop.set(wc.id, { kind: "download", detail: name }); }
    });
    ses.webRequest.onBeforeRequest((d, cb) => {
      const main = d.resourceType === "mainFrame";
      const frame = main || d.resourceType === "subFrame";
      const bad = policy.network(d.url, main ? "main" : "sub");
      const wcId = d.webContentsId, id = wcId !== undefined ? wcTab.get(wcId) : null;
      const blockPrivate = (host) => { if (main && id) emit("page_blocked", { id, kind: "scheme", reason: "private_address", like: null, detail: C.scrub(host || "", 200) }); cb({ cancel: true }); };
      if (bad) { if (main && id) emit("page_blocked", { id, kind: bad.reason === "ads" ? "domain" : "scheme", reason: bad.reason, like: bad.like || null, detail: C.scrub(bad.host || "", 200) }); return cb({ cancel: true }); }
      // 主機名不是 IP、但解析到內網(`192.168.1.1.nip.io`、指到 127.x 的公開網域):頁面層級的請求先解析一次再放行(複審 B-1)
      if (frame) {
        let host = ""; try { const u = new URL(d.url); if (u.protocol === "http:" || u.protocol === "https:") host = u.hostname; } catch (_) { /* 非 URL */ }
        if (host && !/^[\d.]+$/.test(host) && !host.includes(":")) {
          return dnsPrivate(host, d.url).then((priv) => (priv ? blockPrivate(host) : proceed()), () => proceed());
        }
      }
      return proceed();
      function proceed() {
      // 「開了就生效」的網址直接擋,不先跳「仍要開啟」的確認卡:agent 動作中的由下面的守門擋,頁面自己轉的由 wentToAct 擋。用戶自己按出來的照樣走外送檢查
      const acting = agentActive(wcId), t = main && id ? tabs.get(id) : null;
      const pass = !!t && !!t.allowOnce && t.allowOnce === d.url; if (pass) t.allowOnce = null;   // 「仍要開啟」只算這一次載入:請求一出來就用掉,不管接下來放不放
      if (t && !acting && !pass && wentToAct(t, d.url)) return cb({ cancel: true });
      if (t && !(acting && toAct(t, d.url))) {
        if (pass) seeHost(d.url);
        else if (holdForConfirm(t, d.url)) { if (wcId !== undefined) backstop.set(wcId, { kind: "confirm" }); return cb({ cancel: true }); }
      }
      if (id) {
        const v = views.get(id); if (v) v.lastReq = Date.now();
        // 後盾(spec §3.2 第 6 條):agent 動作後 3 秒內,同一分頁的文件層 POST 與 agent 不能去的網址由 cdp.guard(Fetch)以 Aborted 取消
        // (原頁不動)。webRequest 比 Fetch 先看到請求(實測),所以守門開著時這裡放行給它;守門沒開起來才在這裡取消
        // (原頁會換成一張錯誤頁,但不會送出去)。非文件請求(XHR / fetch)帶檔案上傳 Fetch 不管,一律在這裡擋。
        if (acting) {
          if (!frame && (d.uploadData || []).some((u) => u && u.file)) { backstop.set(wcId, { kind: "file" }); return cb({ cancel: true }); }
          if (frame && !(v && v.page.guarded())) {
            if (d.method !== "GET" && d.method !== "HEAD") { backstop.set(wcId, { kind: "submit" }); return cb({ cancel: true }); }
            if (main) { const a = agentNo(d.url, t); if (a) { backstop.set(wcId, { kind: "blocked", reason: a.reason, host: a.host }); return cb({ cancel: true }); } }
          }
        }
      }
      cb({});
      }
    });
    // 後盾(DNS rebinding:解析時是公網、連線時換成內網):頁面層級的回應真的來自內網位址 → 停掉、標成擋下
    ses.webRequest.onResponseStarted(async (d) => {
      if (d.resourceType !== "mainFrame" && d.resourceType !== "subFrame") return;
      if (!d.ip || !policy.resolvesPrivate([{ address: d.ip }])) return;
      let host = ""; try { host = new URL(d.url).hostname; } catch (_) { return; }
      if (policy.privateHost(host)) return;   // 網址本身就是內網位址的,前面 network() 已經擋了,不會走到這裡
      // 走代理時 d.ip 是代理本身(常常就是 127.0.0.1 的 Clash),不代表網站在內網
      try { if (typeof ses.resolveProxy === "function" && (await ses.resolveProxy(d.url)) !== "DIRECT") return; } catch (_) { return; }
      const id = d.webContentsId !== undefined ? wcTab.get(d.webContentsId) : null, v = id ? views.get(id) : null;
      if (v) { try { v.wc.stop(); v.wc.loadURL("about:blank"); } catch (_) { /* 已關 */ } if (d.resourceType === "mainFrame") emit("page_blocked", { id, kind: "scheme", reason: "private_address", like: null, detail: C.scrub(host, 200) }); }
      else if (d.webContentsId !== undefined && oauth.owns(d.webContentsId)) oauth.abortPrivate();   // 稽核 B-P2-2:OAuth 子視窗不在 wcTab,rebinding 後盾也要蓋到
    });
    return ses;
  }
  // 主機名 → 是否解析到內網,快取 60 秒(Chromium 自己也有 DNS 快取,這裡只省掉重複的 IPC)
  const dnsCache = new Map(), DNS_TTL_MS = 60000;
  // 走代理時(公司代理、本機的 Clash 等)瀏覽器自己不解析,本機的 DNS 答案不代表連到哪裡:不判;DNS 慢就放行(後盾還在)
  async function dnsPrivate(host, url) {
    const hit = dnsCache.get(host); if (hit && Date.now() - hit.at < DNS_TTL_MS) return hit.priv;
    if (!ses || typeof ses.resolveHost !== "function") return false;
    if (typeof ses.resolveProxy === "function" && (await ses.resolveProxy(url)) !== "DIRECT") return false;
    const r = await within(ses.resolveHost(host), 2000);
    const priv = policy.resolvesPrivate(r && r.endpoints);
    dnsCache.set(host, { priv, at: Date.now() }); if (dnsCache.size > 500) dnsCache.clear();
    return priv;
  }
  const agentActive = (wcId) => (agentUntil.get(wcId) || 0) > Date.now();
  // ── 外送檢查(複審 B-2):agent 的分頁要導去這一輪沒出現過的網域、網址又帶著長參數或讀過的字 → 先停,請用戶確認 ──
  const READ_TEXT_MAX = 200000;
  function seeHost(url) { if (!cur) return; try { cur.seen.add(policy.registrable(new URL(String(url)).hostname)); } catch (_) { /* 非網址 */ } }
  /** onBeforeRequest(頁面主框架)呼叫:回 true = 這一次導覽先擋下、改成請用戶確認 */
  function holdForConfirm(t, url) {
    if (!cur || !t || t.by !== "agent" || t.userControl) return false;
    const x = policy.exfilRisk(url, cur.seen, cur.readText);
    if (!x) { seeHost(url); return false; }
    t.heldUrl = url;
    needUser(t, "confirm", null, x.host, null, url);
    return true;
  }
  const toAct = (t, url) => { const a = agentNo(url, t); return a && (a.reason === "social_action" || a.reason === IT.NOT_PICKED) ? a : null; };
  /** 頁面自己轉到「開了就生效」的網址(agent 的分頁、用戶沒在操作):不去,那一格變成擋下頁。agent 按出來的由 markAgent 的守門擋。
      回合結束後也判:那時 cur 是空的,事件不帶對話代號,跟 page_nav 一樣 */
  function wentToAct(t, url) {
    const v = t && views.get(t.id);
    if (!v || t.by !== "agent" || t.userControl || Date.now() - v.pressedAt < PRESS_MS) return false;
    const a = toAct(t, url); if (!a) return false;
    v.refusedFor = a.reason; if (a.reason === IT.NOT_PICKED) { t.moving = true; return true; }   // 沒勾的渠道:不變成擋下頁,那一格在 did-fail-load 收掉
    countGate(url);
    // 帶著沒去成的那個網址:擋下頁與網址列講的是它。這種取消會讓分頁換成一張錯誤頁,但分頁記的網址還是前一頁的,所以另外記在 t.refused
    emit("page_blocked", { id: t.id, kind: "domain", reason: a.reason, like: null, detail: C.scrub(a.host, 200), url: C.scrub(url, 2000) });
    t.refused = { url: String(url), reason: a.reason, host: a.host }; t.moving = true;
    return true;
  }
  /** agent 動手前開守門。回 false = 守門開不起來,這個動作不做(寧可不動,不要沒有後盾地動)。 */
  async function markAgent(t) {
    const v = views.get(t.id); if (!v) return false;
    agentUntil.set(v.wc.id, Date.now() + AGENT_WINDOW_MS); backstop.delete(v.wc.id); v.agentInputAt = Date.now(); v.pressedAt = 0;
    const wcId = v.wc.id;
    if (own(t) && cur && !pine.busy()) cur.acted = t.id;
    return v.page.guard(AGENT_WINDOW_MS, (req) => {
      if (req.method !== "GET" && req.method !== "HEAD") { backstop.set(wcId, { kind: "submit" }); return false; }
      if (req.main && own(t) && !pine.busy()) { backstop.set(wcId, { kind: "leave" }); return false; }   // 用戶開著的那一頁不替他換網址
      if (req.main) { const a = agentNo(req.url, t); if (a) { backstop.set(wcId, { kind: "blocked", reason: a.reason, host: a.host }); return false; } }
      return true;
    }).then(() => true, () => false);
  }

  // ── 分頁的 view ──
  /* captureBeyondViewport 會暫時改掉頁面的 viewport;還原時偶爾停在錯的尺寸,之後這一頁就一直用那個窄寬度排版
     (實測:中欄 544 寬,頁面 innerWidth 卻是 240,排成手機版)。每次擷取後、每次放到中欄時都清一次 */
  function unEmulate(v) { if (v.wide) { wideEmulate(v); return; } v.parkEmu = false; v.emuGen = (v.emuGen || 0) + 1; try { v.wc.debugger.sendCommand("Emulation.clearDeviceMetricsOverride").catch(() => {}); } catch (_) { /* 沒掛 debugger */ } }
  /* parked 分頁常駐 1280×800 override:視窗外的 view 會被裁到 0 寬(實測 innerWidth = 0),
     頁面用 0 視口排版就出行動版(TradingView 連 Pine Editor 入口都沒有、SPA 路由也會壞)。
     設一次不再動,不會閃;進中欄時 bounds() 的 unEmulate 清掉、用真實大小。 */
  function parkEmulate(v) {
    if (v.parkEmu) return;   // 成功才設 flag(先設再清會跟 attach 之後的補設 race,補設看到 flag 提前 return)
    // 世代計數(稽核 A-P2-1):送出 override 後、promise 回來前用戶展開(unEmulate)→ resolve 不能
    // 把 flag 設回 true,不然 CDP 端是 clear、flag 卻是 true,之後每次 park 都提前 return
    const g = v.emuGen = (v.emuGen || 0) + 1;
    try { v.wc.debugger.sendCommand("Emulation.setDeviceMetricsOverride", { width: parkSize.width, height: parkSize.height, deviceScaleFactor: 0, mobile: false }).then(() => { if (v.emuGen === g) v.parkEmu = true; }, () => { /* 還沒掛 debugger:下一次 park / attach 之後補設 */ }); }
    catch (_) { /* 同上 */ }
  }
  /* 顯示在中欄、但頁面要用比中欄寬的寬度排版(「送進 TradingView」:窄版面沒有 Pine 那顆鈕,pine.js TV_MIN_W):
     排版寬 v.wide、縮小到剛好放進中欄。v.wide 還在的期間,每次換位置(bounds)都重算一次,不會被 unEmulate 清掉 */
  function wideEmulate(v) {
    let b; try { b = v.view.getBounds(); } catch (_) { return Promise.resolve(false); }
    if (!v.wide || !(b.width > 0)) return Promise.resolve(false);
    v.parkEmu = false; v.emuGen = (v.emuGen || 0) + 1;
    const s = Math.min(1, b.width / v.wide);
    try { return v.wc.debugger.sendCommand("Emulation.setDeviceMetricsOverride", { width: v.wide, height: Math.max(1, Math.round(b.height / s)), deviceScaleFactor: 0, mobile: false, scale: s }).then(() => true, () => false); }
    catch (_) { return Promise.resolve(false); }
  }
  /** 分頁現在的網址。about:blank 從來不是一格 agent 分頁該在的網址(openUrl 只收 http(s)),看到它就是 priming 的空文件、或真網址
      還沒 commit(loadURL 之後到 did-navigate 之前 getURL 仍回空文件):報要載的那個網址,不能讓 tabFor 把它當成被擋的 scheme */
  const pageUrl = (t, v) => { const u = v.wc.getURL(); return u && u !== "about:blank" ? u : t.url; };
  function park(v, i) { try { v.view.setBounds({ x: PARK_X + (i || 0) * (parkSize.width + 50), y: 0, width: parkSize.width, height: parkSize.height }); } catch (_) { /* 已銷毀 */ } parkEmulate(v); }
  function createView(t) {
    win = o.getWin(); if (!win || win.isDestroyed()) { tabs.failed(t.id, "network"); return; }
    const view = new E.WebContentsView({ webPreferences: {
      session: session(), sandbox: true, contextIsolation: true, nodeIntegration: false, nodeIntegrationInSubFrames: false,
      webSecurity: true, allowRunningInsecureContent: false, backgroundThrottling: false, disableDialogs: true, spellcheck: false,
      safeDialogs: true, devTools: false, navigateOnDragDrop: false, autoplayPolicy: "document-user-activation-required",
    } });
    const wc = view.webContents;
    const v = { view, wc, page: createPage(wc), pace: createPace(), loadTimer: null, lastReq: Date.now(), http: 0, agentInputAt: 0, pressedAt: 0, navs: 0 };
    views.set(t.id, v); wcTab.set(wc.id, t.id);
    win.contentView.addChildView(view); park(v, views.size);
    wc.setAudioMuted(true);
    // 空文件(下面的 priming)的事件不算這一格的載入:只認網址(空文件的 did-stop-loading 可能在 priming 收掉之後才到),分頁物件的其他事件照常
    const priming = (u) => u === "about:blank" || (!!v.priming && !u);
    wc.setWindowOpenHandler(({ url, disposition }) => {
      if (views.get(t.id) !== v) return { action: "deny" };   // 這一格已經關了(close 延到下一輪):不開任何東西
      // 稽核 S7:頁面自己開的 popup(不在 agent 動作窗口內、也不是用戶在操作)一律不開,不能拿來佔滿 8 格
      const pressed = t.visible && Date.now() - v.pressedAt < PRESS_MS, by = agentActive(wc.id) ? "agent" : t.userControl || pressed ? "user" : null;
      if (own(t) && by === "agent") return { action: "deny" };   // 用戶開著的那一頁:agent 的動作不替他開新視窗
      if (by === "user") { v.pressedAt = 0; if (!own(t)) takeover(t.id); }   // 一下只開一個;agent 開的分頁照舊算他接手
      // OAuth 例外(Wei 實測 Google 登入沒反應):白名單身分提供者放行成受控視窗(oauth.js,
      // allow 路線保住 window.opener/postMessage——GSI 型流程要;did-create-window 下面接管)。
      // 只認用戶手勢(稽核 B-P3):agent 的 3 秒窗不開——走到這裡的多半是頁面腳本趁窗口 window.open
      if (by === "user" && oauth.isIdp(url)) {
        const opts = oauth.allowOptions();
        if (opts) { pendingOauth = { url: String(url), opener: wc.getURL() || t.url }; return opts; }
        return { action: "deny" };   // 已有一個登入視窗:聚焦它,不疊第二個
      }
      // 其餘 popup 一律不開新視窗;過了網路層就在瀏覽器裡開一個新分頁(計入名額)
      if (!policy.network(url, "main")) {
        if (!by) return { action: "deny" };
        if (by === "agent" && agentNo(url, t)) return { action: "deny" };
        let host = ""; try { host = policy.registrable(new URL(url).hostname); } catch (_) { return { action: "deny" }; }
        if (tv.sameTab(t.id, url, disposition)) { setImmediate(() => { if (views.get(t.id) === v) wc.loadURL(url).catch(() => {}); }); return { action: "deny" }; }   // 開在背景的話,用戶看起來像沒反應
        setImmediate(() => tabs.open(url, host, by));
      }
      return { action: "deny" };
    });
    wc.on("did-create-window", (childWin, details) => {
      // 只有上面 IdP 分支會 allow;保險:不是剛放行的那個就關掉
      if (pendingOauth && details && details.url === pendingOauth.url) { const po = pendingOauth; pendingOauth = null; oauth.adopt(childWin, po.url, po.opener); }
      else try { childWin.destroy(); } catch (_) { /* 已關 */ }
    });
    wc.on("will-attach-webview", (e) => e.preventDefault());
    wc.on("login", (e, _d, _a, cb) => { e.preventDefault(); cb(); });
    wc.on("select-bluetooth-device", (e, _l, cb) => { e.preventDefault(); cb(""); });
    wc.on("did-start-navigation", (d) => {
      if (priming(d.url) || !d.isMainFrame || d.isSameDocument) return;
      // 首次 park override 只能下在這裡:renderer 已經在了、文件還沒解析(createView 當下就下會
      // SIGSEGV——沒載過東西的 webContents 碰 emulation 會炸,實測;之後的 park() 再下都安全)
      if (!t.visible) parkEmulate(v);
      t.moving = true;   // 到 did-navigate(或載完還在原頁)才收;被取消、打不開的都沒有換成
      if (v.refusedFor) { t.reason = null; if (t.status === "blocked") t.status = "ready"; }   // 擋下頁之後又去了別頁(用戶按上一頁、打網址):照平常算,原因一起清
      v.http = 0; v.refusedFor = null; t.snapshotId = null; t.read = false; t.thumbDone = false; t.thumbsAfterRead = 0;
      if (t.status === "ready") {   // 點連結 / 回上一頁 / 用戶在網址列換頁:回到載入中,逾時照 20 秒算
        t.status = "loading"; t.partial = false;
        if (v.loadTimer) clearTimeout(v.loadTimer);
        v.loadTimer = setTimeout(() => { v.loadTimer = null; if (t.status === "loading") { t.partial = true; tabs.loaded(t.id, C.scrub(wc.getTitle(), 300)); emit("page_loaded", { id: t.id, title: t.title, partial: true }); } }, LOAD_TIMEOUT_MS);
      }
    });
    wc.on("did-navigate", (_e, url, code) => { if (priming(url)) return; t.url = url; v.http = code || 0; v.navs++; t.userTyped = false; v.pressedAt = 0; t.moving = false; emit("page_nav", { id: t.id, url: C.scrub(url, 2000), http: v.http }); early(t, v); tv.navigated(t.id).catch(() => {}); if (t.onHttp) { const f = t.onHttp; t.onHttp = null; f(v.http); } });
    wc.on("page-favicon-updated", (_e, favs) => { if (priming(wc.getURL())) return; fetchFavicon(t, v, favs).catch(() => {}); });
    wc.on("page-title-updated", (_e, title) => { if (priming(wc.getURL())) return; t.title = C.scrub(title, 300); emit("page_title", { id: t.id, title: t.title }); });
    wc.on("did-stop-loading", () => {
      if (priming(wc.getURL())) return;
      if (v.loadTimer) { clearTimeout(v.loadTimer); v.loadTimer = null; }
      if (wc.getURL()) t.hadDoc = true;
      if (t.status === "ready" && t.early) { t.early = false; t.partial = false; }   // 提早算好的那一頁真的載完了
      if (t.status === "loading") { tabs.loaded(t.id, C.scrub(wc.getTitle(), 300)); emit("page_loaded", { id: t.id, title: t.title, url: C.scrub(wc.getURL(), 2000) }); if (!t.refused) t.moving = false; }   // 載完了還在這一頁(例如點了下載):網址列剛換成 live,照平常算
      v.page.quiet().catch(() => {});
      fetchFavicon(t, v, []).catch(() => {});
    });
    wc.on("did-fail-load", (_e, code, _desc, url, isMain) => {
      if (isMain && t.allowOnce === url) t.allowOnce = null;                       // 請求還沒出來就失敗:「仍要開啟」也不留到下一次
      if (priming(url) || !isMain || code === -3) return;                          // -3 = 被新的導覽取代
      t.onHttp = null;   // 點來源的那一次沒開成:同一格之後的結果不算它的
      if (code === -20 || code === -27) {                          // 我們自己取消的(網路層政策 / 後盾;已發 page_blocked 或由工具回報)
        if (v.loadTimer) { clearTimeout(v.loadTimer); v.loadTimer = null; }
        // 已經有一份文件(導覽被取消,原頁還在)→ 回到 ready;第一次載入就被擋 → 這一格是擋下頁
        if (t.status === "loading") { if (!v.refusedFor && (t.hadDoc || (t.need && t.need.kind === "confirm"))) t.status = "ready"; else { t.status = "blocked"; t.reason = v.refusedFor || "policy"; } }
        if (v.refusedFor === IT.NOT_PICKED && t.status === "blocked") setImmediate(() => { if (views.get(t.id) === v) { destroyView(t); emit("page_closed", { id: t.id }); tabs.pump(); } });
        return;
      }
      const reason = code === -105 || code === -137 ? "dns" : code === -7 || code === -118 ? "timeout" : "network";
      if (t.status === "loading" || t.status === "ready") { emit("page_fail", { id: t.id, reason }); tabs.failed(t.id, reason); }
    });
    wc.on("render-process-gone", () => { if (t.status === "loading" || t.status === "ready") { emit("page_fail", { id: t.id, reason: "network" }); tabs.failed(t.id, "network"); } });
    // 別的網站的 iframe(Google 的登入鈕就是)裡按的那一下不進下面的 input-event,只有這裡看得到。只記真的按下,agent 自己的不算;輸入計數也在這裡記(autoHandback)
    wc.on("before-mouse-event", (_e, m) => { if (m.type === "mouseDown" && t.visible && !agentActive(wc.id) && !v.agentInputting && Date.now() - v.agentInputAt > 1500) { v.pressedAt = v.userInputAt = Date.now(); v.userInputs = (v.userInputs || 0) + 1; } });
    // 接手:用戶在展開的那一頁點或打字(agent 自己的輸入 600ms 內不算)
    wc.on("input-event", (_e, inp) => {
      const users = /^(mouseDown|rawKeyDown|keyDown)$/.test(inp.type) && !expected(v, inp.type === "mouseDown" ? "down" : "key");
      if (users) v.hands = (v.hands || 0) + 1;
      if (own(t) && users) { if (v.marked) unmark(v); ownTouched(t, v); }
      if (!(v.poised && users) && (v.agentInputting || Date.now() - v.agentInputAt < 600)) return;   // poised:agent 還在等、什麼都沒送,這時來的一定是用戶
      if (inp.type === "mouseMove") v.strayed = true; else { v.userInputAt = Date.now(); v.userInputs = (v.userInputs || 0) + 1; if (!/^mouse(Enter|Leave)$/.test(inp.type)) v.touches = (v.touches || 0) + 1; }   // 用戶 3 秒內碰過這一頁 → 讀取帶不跟著捲;計數給 autoHandback 比前後
      if (inp.type === "keyDown" || inp.type === "rawKeyDown" || inp.type === "char") { v.userKeyNav = v.navs; t.userTyped = true; }   // 用戶在這份文件裡打過字(unsaved;userTyped:這一頁不收成快照)
      if (!t.visible || t.userControl) return;
      if (inp.type === "mouseDown" || inp.type === "rawKeyDown" || inp.type === "keyDown") takeover(t.id);
    });
    v.loadTimer = setTimeout(() => {
      v.loadTimer = null;
      if (t.status === "loading") { t.partial = true; tabs.loaded(t.id, C.scrub(wc.getTitle(), 300)); emit("page_loaded", { id: t.id, title: t.title, partial: true, url: C.scrub(wc.getURL(), 2000) }); }
    }, LOAD_TIMEOUT_MS);
    // 先載一份空文件把 renderer 叫起來、把 debugger 掛好,再載真的網址:沒有 renderer 之前任何 CDP 指令都不回(實測),
    // 而用戶改過欄位的紀錄(inpage.watchEdits,Page.addScriptToEvaluateOnNewDocument)要在第一份真文件建好之前登記完——
    // 直接載真網址的話本機一類快的頁面一定搶先(實測登記在 loadURL 前、後、did-start-navigation 裡三種都輸)。
    // 空文件的那幾個事件不算這一格的載入(v.priming);空文件約 40ms,最多等 1.5 秒
    v.priming = true;
    const primed = () => {
      if (views.get(t.id) !== v || wc.isDestroyed()) return;   // 等的期間被關掉了;app 結束、視窗關掉時分頁不經 destroyView 就死
      v.priming = false;
      try { wc.loadURL(t.url).catch(() => { /* did-fail-load 會處理 */ }); } catch (_) { tabs.failed(t.id, "network"); }
    };
    // 空文件還沒載完就被關:loadURL 在銷毀途中才失敗,這時掛 debugger 會 CHECK、整個 app SIGTRAP(attach 本身也擋已銷毀的)
    v.primed = new Promise((res) => { setTimeout(res, 1500); try { wc.loadURL("about:blank").then(res, res); } catch (_) { res(); } })
      .then(() => (views.get(t.id) === v ? v.page.attach().catch(() => {}) : null)).then(primed);
  }
  /* 還在載、但已經讀得到的頁提早算好(partial)。只管 agent 自己開的一般頁:搜尋分頁(可能是驗證頁)、用戶的頁、
     用戶接手中的頁、agent 不能去的網址都不量——那些頁不在這裡跑任何東西 */
  function early(t, v) {
    if (t.by !== "agent" || t.searchTab) return;
    const nav = v.navs; let last = -1;
    const same = () => views.get(t.id) === v && v.navs === nav && t.status === "loading";
    const tick = async () => {
      if (!same()) return;
      if (!t.userControl && !t.verify && !agentNo(pageUrl(t, v), t)) {
        let n = 0; try { n = Number(await within(v.page.run(IP.readable), 1500)) || 0; } catch (_) { n = 0; }
        if (!same()) return;
        if (n >= READY_TEXT_MIN && n === last) {
          t.partial = true; t.early = true; tabs.loaded(t.id, C.scrub(v.wc.getTitle(), 300));
          emit("page_loaded", { id: t.id, title: t.title, partial: true, url: C.scrub(v.wc.getURL(), 2000) });
          return;
        }
        last = n;
      }
      setTimeout(tick, EARLY_EVERY_MS);
    };
    setTimeout(tick, EARLY_EVERY_MS);
  }
  function destroyView(t) {
    const v = views.get(t.id); if (!v) return;
    views.delete(t.id); wcTab.delete(v.wc.id); agentUntil.delete(v.wc.id); backstop.delete(v.wc.id);
    if (v.loadTimer) clearTimeout(v.loadTimer);
    if (expanded === t.id) expanded = null;
    v.page.detach();
    try { if (win && !win.isDestroyed()) win.contentView.removeChildView(v.view); } catch (_) { /* 已移除 */ }
    // close 延到下一輪:這裡常是從這一格自己的事件裡被叫到(did-fail-load → tabs.failed)。app 正在結束時 Electron 的 close
    // 會同步刪掉 webContents,Chromium 還在通知觀察者 → CHECK 失敗、整個 app SIGTRAP
    setImmediate(() => { try { if (!v.wc.isDestroyed()) v.wc.close(); } catch (_) { /* 已關 */ } });
    if (t.status === "discarded") emit("page_discarded", { id: t.id, snapshot_id: t.snapshotId || null });
  }

  // ── 接手 / 交還 / 請求卡 ──
  function takeover(id) {
    const t = tabs.get(id); if (!t || t.userControl) return;
    t.userControl = true; t.touchedAt = Date.now(); emit("user_takeover", { id });
    const v = views.get(id); if (v) unmark(v);
  }
  function handback(id, auto) {
    const t = tabs.get(id); if (!t) return;
    // 搜尋驗證接手中按「交還」:不在這裡收手——交給 handVerify 那一段強制重判;過了它自己自動交還,還在驗證頁就當按早了、
    // 卡與「你在操作」都留著繼續等(verify.js waitVerify)。這顆鈕在 0.1.20 是卡上主鈕,誤按不能把這次搜尋變成「不搜尋」
    if (auto !== true && t.need && t.need.kind === "captcha") { t.userDone = "done"; return; }
    if (!own(t)) t.userControl = false;
    if (t.need) { t.userDone = "done"; t.need = null; }
    emit("handback", auto === true ? { id, auto: true } : { id });
  }
  /* 用戶在聊天送出訊息 = 他接手過的那幾頁交回來了(Wei 2026-09-28):這個對話裡 agent 開的、他接手中的分頁自動交還。
     只打開「你在操作」這一道鎖——網址政策、驗證頁、敏感欄位、送出類動作的守門都照舊由 tabFor 與各工具判。
     留給用戶的:驗證頁、當下網址 agent 不能去的頁(登入後的帳戶頁:交還了縮圖就會開始拍)、焦點在敏感欄位或 iframe /
     closed shadow root 裡(金流商的卡號欄在 iframe,看不進去)、問不到或判不出焦點的頁。別的對話的分頁、用戶自己開的分頁不在 reachable 裡。
     判不出來一律不交還(稽核 P1-2 fail-closed):這一道是自動交還唯一的人工確認替代品,錯就錯在留給用戶那一邊 */
  async function handable(t) {
    const v = views.get(t.id); if (!v) return false;
    const open = () => !verifying(t) && !agentNo(pageUrl(t, v), t);
    if (!open()) return false;
    let f; try { f = await within(v.page.focused(), 1500); } catch (_) { return false; }
    if (!f || !f.desc || !f.desc.tag) return false;   // 頁面沒有 activeElement / evaluate 沒回物件 / 描述是空的:判不出
    if (f.desc.tag === "iframe" || f.desc.opaque || gate.sensitiveField(f.desc)) return false;
    return open();
  }
  // since = 送出當下每一頁的輸入計數(beginTurn 記的):送出到 agent 第一次用瀏覽器之間可能隔幾分鐘,這段時間他又碰過的那頁還是他的
  async function autoHandback(c, since) {
    for (const t of tabs.reachable()) {
      if (t.by !== "agent" || !t.userControl) continue;
      const v = views.get(t.id); if (!v) continue;
      const touched = v.userInputs || 0;
      if (since && since.has(t.id) && since.get(t.id) !== touched) continue;
      if (!(await handable(t))) continue;
      // 等焦點的這段時間他又在這一頁動手了(輸入計數變了)→ 這一輪還是他的
      if (cur === c && t.userControl && (v.userInputs || 0) === touched) handback(t.id, true);
    }
  }
  /* 用戶在這份文件裡改過欄位(主行程看到他打字 userKeyNav,或頁內 watchEdits 記到貼上 / 拖放 / IME)、欄位裡還留著他改過的內容:
     agent 在這一格導覽會把它沖掉。回 true = 不導覽(他打過字而問不到也當成有) */
  async function unsaved(v) {
    const typed = v.userKeyNav === v.navs;
    let r; try { r = await within(v.page.run(IP.dirtyFields), 1500); } catch (_) { return typed; }
    if (!typed && !(r && r.edited)) return false;
    return (Number(r && r.n) || 0) > 0;
  }
  /* 這個欄位是用戶改過的(稽核 P2-3):fill 會蓋掉、type 會接在後面、按鍵會送出或改掉他寫到一半的東西。d = describe 的結果 */
  const userField = (t, v, d) => !!(d && d.dirty && (v.userKeyNav === v.navs || d.pageEdited)) && !(own(t) && tvg.page(pageUrl(t, v)) === "chart");   // 他那一頁圖表上打得進去的只有商品搜尋框:打開時就帶著現在的商品,不是他寫到一半的東西
  const UNSAVED_MSG = "the user typed into a form on this page and has not sent it; going to another address in this tab would throw that away. Read the page as it is, or open the address in a new tab (browser_open without `tab`)";
  const UNSAVED_FIELD_MSG = "the user typed into this field and has not sent it; filling it, typing into it or pressing a key in it would change or send what they wrote. Leave it as it is: fill only fields the user has not touched, and ask them to finish or clear this one";
  /* 「由你按」的框:跟著那個元素走(頁面重排、面板開關),元素不見了就收。用戶在自己那一頁點了或按了鍵、或送出下一句,也收 */
  function unmark(v) { v.marked = null; return v.page.run(IP.mark, ["clear"]).catch(() => {}); }
  async function markNeed(v, b, box) {
    const m = v.marked = { box }, label = o.uiLang() === "zh" ? "由你按" : "Your turn", draw = () => v.page.run(IP.mark, ["need", { box: m.box, label }]).catch(() => {});
    await draw();
    while (b && v.marked === m && !v.wc.isDestroyed()) {
      await sleep(400); if (v.marked !== m || v.wc.isDestroyed()) return;
      const w = await v.page.whereIs(b).catch(() => null); if (v.marked !== m) return;
      if (w === "gone") { unmark(v); return; }
      if (w && ["x", "y", "w", "h"].some((k) => Math.abs(w.box[k] - m.box[k]) > 1)) { m.box = w.box; await draw(); }
    }
  }
  /* d = 要用戶按的那個元素的描述:還要他自己填密碼的多帶 secret,要按的是送出鈕的多帶 send(renderer brNeedWhat 看這兩個決定狀態列的字);kind 不變 */
  function needUser(t, kind, ref, summary, box, url, b, d) {
    t.need = { kind, ref: ref || null, summary: summary || "" }; t.userDone = null;
    // url:確認網址那一態要顯示的是「被擋下的那個網址」,不是分頁現在的頁(用戶要看的就是它帶了什麼)
    emit("need_user", Object.assign({ id: t.id, kind, target_ref: ref || null, summary: C.scrub(summary || "", 300) }, url ? { url: C.scrub(url, 2000) } : {}, gate.wantsSecret(d) ? { secret: true } : {}, kind === "action" && gate.sendsOff(d) ? { send: true } : {}));
    const v = views.get(t.id);
    if (v && box) markNeed(v, b, box).catch(() => {});
  }

  // ── 用戶開著的那一頁(他自己的分頁):agent 看得到、幫得上忙,界線全部在這裡與 tvgate.js ──
  const own = (t) => !!t && t.by === "user";
  /* 「你在操作」這道鎖只管 agent 開的分頁;用戶自己的分頁本來就是他的,改由 ownTouched 停手 */
  const held = (t) => !!t.userControl && !own(t);
  /* 用戶的分頁只有「中欄正顯示的那一頁」看得到:收起來、換到別頁、關掉就不行。每一次呼叫都照當下判 */
  const inView = (t) => !own(t) || t.id === expanded;
  const urlOf = (t, v) => (own(t) ? policy.citeUrl(v.wc.getURL()) : v.wc.getURL());   // 用戶那一頁的網址交出去之前拿掉像祕密的參數
  const heard = (t, s) => { if (own(t) && cur && s) cur.readText = (cur.readText + "\n" + s).slice(-READ_TEXT_MAX); };   // 外送檢查(holdForConfirm)要認得從他那一頁讀到的字
  /* agent 自己送的真輸入會回到 input-event:真的要送出的那一刻(strike)才記下要來幾個,來了就扣。多出來的就是用戶(寧可多停一次);
     是不是自己那一下另由頁面那一側認(inpage.js input) */
  function expect(v, down, key) { v.expect = { down, key }; }
  function expected(v, k) { const e = v.expect; if (!e || !(v.agentInputting || Date.now() - v.agentInputAt < 1500) || !(e[k] > 0)) return false; e[k]--; return true; }   // 期限從動作做完起算:機器忙時游標滑過去可能要好幾秒
  /* 埋點 user_tab:agent 對用戶開著的那一頁做了哪一類事。只有類別與是不是圖表網站,不帶網址、標題、按鈕名稱 */
  const siteOf = (t) => { const v = views.get(t.id); let u = t.url; try { if (v) u = pageUrl(t, v); } catch (_) { /* 已關 */ } return tvg.page(u) ? "tv" : "other"; };
  const tell = (t, act, site) => { if (o.tvDraw === true && o.trackUserTab && own(t)) { try { o.trackUserTab(act, site || siteOf(t)); } catch (_) { /* 追蹤不擋 */ } } };
  const LOOK = ["browser_snapshot", "browser_read", "browser_get", "browser_screenshot"], ACT = ["browser_click", "browser_fill", "browser_type", "browser_press"];
  function outcome(name, r) {
    let x; try { x = JSON.parse(r.content[0].text); } catch (_) { return null; }
    if (!x.error) return LOOK.includes(name) ? "read" : ACT.includes(name) ? "act" : null;
    if (["not_allowed", "own_page", "needs_user"].includes(x.error) || (x.error === "sensitive_field" && x.ref)) return "refused";   // 這一下不做,留給用戶
    return ["broker_connected", "blocked_policy", "sensitive_field"].includes(x.error) ? "hidden" : null;   // 整頁不看
  }
  /* agent 這一輪已經動過他這一頁,用戶又自己點或打字 → 這一輪不再動(還能看)。正在等他做的那一步不算 */
  function ownTouched(t, v) {
    if (!cur || cur.acted !== t.id || cur.stopped || t.need) return;
    cur.stopped = true; tell(t, "stopped"); unmark(v);
    standDown(v);
  }
  /* 收掉守門與 agent 窗口。agent 有一下還沒到(strike):留到它自己的時間到 */
  function standDown(v) {
    if ((v.lateUntil || 0) > Date.now()) return Promise.resolve();
    agentUntil.delete(v.wc.id); backstop.delete(v.wc.id); return v.page.disarm().catch(() => {});
  }
  /* 那一下是用戶的:他自己那一頁 → 這一輪停手;agent 開的分頁 → 算他接手 */
  function usersHand(t, v) {
    if (!own(t) || pine.busy()) { takeover(t.id); return; }
    if (cur && !t.need) { cur.acted = t.id; ownTouched(t, v); }
  }
  /* 圖表上有沒有接著券商。"free" 以外都不看、不動 */
  async function broker(v, ms) {
    const end = Date.now() + ms;
    for (;;) {
      let s; try { s = await v.page.runMain(tvg.BROKER); } catch (_) { s = "wait"; }
      if (s === "free") return s;
      if (s !== "wait") return "on";
      if (Date.now() >= end) return "unknown";
      await sleep(400);
    }
  }
  /* tabFor 之外、要問過頁面才知道的那幾關:讀之前、動之前、交出去之前都問。回 null = 可以 */
  async function pageNo(t, v) {
    if (own(t)) {
      if (pine.busy()) return ERR("page_busy", MSG.page_busy, { tab: t.alias });
      // 他的游標停在密碼、驗證碼、卡號欄(或看不進去的框裡):整頁不看
      let f = null; try { f = await within(v.page.focused(), 1500); } catch (_) { f = null; }
      if (!f || !f.desc || !f.desc.tag || f.desc.tag === "iframe" || f.desc.opaque || gate.sensitiveField(f.desc)) return ERR("sensitive_field", MSG.own_typing, { tab: t.alias });
    }
    if (tvg.page(pageUrl(t, v)) === "chart") {
      const b = await broker(v, BROKER_WAIT_MS);
      if (b !== "free") return ERR("broker_connected", b === "on" ? MSG.broker_on : MSG.broker_unknown, { tab: t.alias });
    }
    return null;
  }
  /* 分級:圖表頁走白名單(tvgate.js),同網站其他頁多一關,其餘照 gate.js。用戶那一頁不替他換網址 */
  function grade(action, t, v, d, key) {
    const p = tvg.page(pageUrl(t, v));
    if (p === "chart") return tvg.classify(action, d, key, !own(t));
    if (policy.social(pageUrl(t, v))) {   // 列名的社群站:只讀
      const s = soc.classify(action, d, key), g = s.ok && !s.nav ? gate.classify(action, d, key) : s;
      if (!g.ok) return Object.assign({ social: true }, g);
      return action === "click" && own(t) && gate.realLink(d) ? { ok: false, error: "own_page" } : g;
    }
    const g = gate.classify(action, d, key);
    // 發文、按讚這類字在 TradingView 其他頁本來就不按:照那一頁的規矩拒絕,不變成請求卡
    if (g.write && p === "site") { const s = tvg.site("click", g.by || d); return s.ok ? g : s; }
    if (p === "site" && action === "press" && key === "Enter" && d && d.enter) { const s = tvg.site("click", d.enter); if (!s.ok) return s; }
    if (!g.ok) return g;
    const press = action === "click" || (action === "press" && key === "Enter" && d && gate.buttonLike(d));
    if (press && own(t) && gate.realLink(d)) return { ok: false, error: "own_page" };
    return press && p === "site" ? tvg.site("click", d) : g;
  }
  /* 點下去會一起按到的另一顆(cdp.js describe 的 inner、outer)也照同一套判:真滑鼠會按到目標裡面那顆(含內嵌框架),點擊會往外傳到外面那顆。
     外面那顆只看短名字:整張卡片可按時,它的「名字」是整段內文。圖表頁的白名單已經連外層一起認,不再看外面 */
  function others(t, v, x) {
    if (x.inner) { const g = grade("click", t, v, x.inner); if (!g.ok) return g; }
    if (!x.outer || tvg.page(pageUrl(t, v)) === "chart") return { ok: true };
    const cut = (s) => (String(s || "").length > 40 ? "" : s), out = x.outer;
    return grade("click", t, v, Object.assign({}, out, { name: cut(out.name), text: cut(out.text), label: cut(out.label), ax: cut(out.ax) }));
  }
  /* 擋下來的次數,按網域累計(這次啟動):只寫這台電腦,不記按鈕名稱與網址(看得出哪個網站常常誤擋) */
  const gated = new Map();
  function countGate(url) {
    let host; try { host = policy.registrable(new URL(url).hostname); } catch (_) { return; }
    const n = (gated.get(host) || 0) + 1; gated.set(host, n);
    jsonLog(o.gateLog, { ts: new Date().toISOString(), host, n });
  }
  const tally = (t, v, g) => { if (g.social || g.write) countGate(pageUrl(t, v)); };
  function refused(t, g) {
    const v = views.get(t.id); if (v) tally(t, v, g);
    if (g.error === "own_page") return ERR(g.error, MSG.own_page, { tab: t.alias });
    const what = g.what ? "\"" + C.scrub(g.what, 80) + "\"" : "this control (it has no name)";
    return ERR(g.error, "you may not press " + what + " on this page, by any route. Name it to the user, say it is theirs to do, and go on with what you can do" + (g.social ? ". " + MSG.social : ""), { tab: t.alias });
  }
  /** 送出那一刻中欄開著哪一頁。回 null(沒開、或不是人在這台按的)| { id, blocked, why? } | { id, own, tab, host, chart } */
  function openPage(sessionId, opts) {
    if (o.tvDraw !== true || !opts || opts.userSent !== true || opts.noUser || !expanded || pine.busy()) return null;
    const t = tabs.get(expanded), v = t && views.get(t.id);
    if (!v || !t.visible || (t.status !== "loading" && t.status !== "ready") || (!own(t) && t.scope !== sessionId)) return null;
    const url = pageUrl(t, v);
    const f = opts.find || null; if (IT.toolOff(f, "")) return null;   // 只勾策略庫:這一輪什麼頁都不看
    const a = agentNo(url, t, f);
    if (a && a.reason === IT.NOT_PICKED) return null;
    if (a && a.reason === "social_action") return { id: t.id, blocked: true, why: a.reason };   // 只有這一種帶原因:那句話不一樣(runtime user_page_note)
    if (a || verifying(t)) return { id: t.id, blocked: true };
    let host = ""; try { host = new URL(url).hostname; } catch (_) { return null; }
    return { id: t.id, own: own(t), tab: own(t) ? tabs.nameUser(t.id) : t.alias, host, chart: tvg.page(url) === "chart" };
  }

  // ── 縮圖(只在聊天區塊看得到時拍;每 2 秒一輪)──
  function thumbs() {
    if (thumbTimer || !blockVisible) return;
    thumbTimer = setInterval(async () => {
      if (!blockVisible) { clearInterval(thumbTimer); thumbTimer = null; return; }
      for (const [id] of views) {
        const t = tabs.get(id); if (!t || t.status !== "loading" && t.status !== "ready") continue;
        if (t.read && t.thumbDone) continue;   // 讀完、而且之後沒再動過的頁不再拍
        if (!shootable(t)) continue;
        await captureThumb(id);
      }
    }, THUMB_EVERY_MS);
  }
  /* 用戶的頁不拍縮圖、不存快照:他自己開的分頁(agent 要看時當場截,browser_screenshot),與他接手操作中的 agent 分頁——頁面上可能是他的帳戶。
     搜尋分頁也不拍:它不進清單(沒有地方放縮圖),而且它可能是一張驗證頁——那一頁是用戶的,在認出來之前也不能先拍到 */
  const shootable = (t) => !!t && t.by === "agent" && !t.userControl && !t.searchTab && !t.verify;
  async function captureThumb(id) {
    const t = tabs.get(id), v = views.get(id); if (!t || !v || !shootable(t)) return;
    if (tvg.page(pageUrl(t, v)) === "chart" && (await broker(v, 0)) !== "free") return;
    t.thumbAt = Date.now();
    // 縮圖走 CDP Page.captureScreenshot:分頁停在視窗外、或視窗被別的 app 蓋住時,capturePage 回空圖 / UnknownVizError(實測),
    // CDP 仍拍得到。直接在 CDP 端縮到縮圖寬,不經過全尺寸 PNG。拍不到再退 capturePage。
    try {
      const data = await withoutMarks(v, async () => {
        try {
          const m = await within(v.wc.debugger.sendCommand("Page.getLayoutMetrics"), 2000);
          const vp = m.cssLayoutViewport || m.layoutViewport || { clientWidth: 1280, clientHeight: 800 };
          const w = Math.max(1, vp.clientWidth), h = Math.max(1, vp.clientHeight);
          const r = await within(v.wc.debugger.sendCommand("Page.captureScreenshot", { format: "jpeg", quality: 60, clip: { x: vp.pageX || 0, y: vp.pageY || 0, width: w, height: h, scale: THUMB_W / w } }), 3000);
          if (r && r.data) return r.data;
        } catch (_) { /* 退 capturePage */ }
        const img = await within(v.wc.capturePage(undefined, { stayHidden: true }), 3000);
        return img.isEmpty() ? null : img.resize({ width: THUMB_W }).toJPEG(60).toString("base64");
      });
      if (!data) return;
      emit("thumb", { id, dataURI: data });
      // 讀完之後再多拍兩輪才停:讀取常在頁面第一次畫完之前就結束,只拍一張會停在空白畫面(實測)
      if (t.read && (t.thumbsAfterRead = (t.thumbsAfterRead || 0) + 1) >= 3) t.thumbDone = true;
    } catch (_) { /* 還沒畫出來 */ }
  }
  /* 每個動作或讀取之後補拍一張(同一分頁至少隔 500ms),而且重新開始拍——讀過的頁之後又被點、被捲,縮圖不能凍在舊畫面 */
  function bumpThumb(t) {
    t.thumbDone = false; t.thumbsAfterRead = 0;
    if (!blockVisible || t.thumbPending) return;
    const wait = Math.max(0, 500 - (Date.now() - (t.thumbAt || 0)));
    t.thumbPending = true;
    setTimeout(() => { t.thumbPending = false; captureThumb(t.id); }, wait + 120);
  }
  /* agent 為了「讓用戶看得到」多等的時間:只花在展開在看的那一頁,每輪累計 3 秒封頂,超過就改瞬間模式 */
  const EXTRA_WAIT_MS = 3000;
  function spend(t, ms) {
    if (!cur || !t.visible || (o.reducedMotion && o.reducedMotion())) return false;
    if ((cur.extra || 0) + ms > EXTRA_WAIT_MS) return false;
    cur.extra = (cur.extra || 0) + ms; return true;
  }
  function viewSize(v) { try { const b = v.view.getBounds(); return { vw: b.width, vh: b.height }; } catch (_) { return { vw: 1280, vh: 800 }; } }

  // ── 工具 ──
  const R = (obj, isError) => ({ content: [{ type: "text", text: JSON.stringify(obj) }], isError: !!isError });
  const ERR = (error, message, extra) => R(Object.assign({ ok: false, error, message }, extra || {}), error !== "needs_user" && error !== "still_waiting");
  const MSG = {
    social: "On social sites you only read: links, tabs, \"show more\" and scrolling work; reacting, following, joining, posting and typing do not. To search, open the site's own search address with browser_open. If the user wants something posted, write the text in your reply for them to paste. If they asked you to press it, tell them in the reply's language: 「社群網站上我只讀，「{button}」要你自己按。」 / \"I only read on social sites, so \"{button}\" is yours to press.\" (no name: 這顆鈕 / that button)",
    not_found: "no such tab; call browser_tabs to see the tabs you can use",
    user_in_control: "the user is operating this tab: you cannot read or act on it until they hand it back. Tell the user exactly this in your reply and give no other reason: 「這一頁你正在操作。弄好之後按聊天裡那一頁的『交還 agent』，或請求卡上的『好了，交還 agent』，也可以直接回我一句話，我就接著讀。」 (English UI: \"You're in control of this page. When you're done, press 'Hand back' on that page in the chat, or 'Done, hand back to agent' on the request card, or just reply here, and I'll pick it up.\") The tab is still open and nothing was lost. Work on another tab meanwhile; use this one after they hand it back",
    stale_ref: "the ref is out of date; call browser_snapshot again",
    not_in_view: "the user closed or collapsed that page, or switched to another one: you can no longer see it. Say so in the reply, and never open its address yourself to get around it",
    page_busy: "the app is pasting into this page right now; tell the user to ask again when it is done",
    own_page: "this is the page the user has open: it is not sent to another address, closed or captured for a report. To open an address use browser_open without `tab`",
    own_typing: "the user's cursor is in a password, code or card field, or in a frame that cannot be checked, so this page is not looked at. Tell them to click elsewhere on the page and ask again",
    user_moved: "the user clicked or typed on this page after you started, so you do nothing more on it in this turn; you may still look. Take one more look, then say what is done and what is not: 「你動了圖表，我先停手。{what is not done}，要我繼續就回我一句。」 / \"You moved the chart, so I stopped. {what is not done}. Reply if you want me to carry on.\"",
    broker_on: "a broker is connected in TradingView, so this page is neither looked at nor touched. Tell the user: 「TradingView 上接著券商，這一頁我不看也不動。在 TradingView 中斷券商連線後，我就能幫忙。」 / \"A broker is connected in TradingView, so I don't read or act on this page. Disconnect it there and I can help.\"",
    broker_unknown: "it could not be told whether a broker is connected in TradingView (the chart may still be loading), so this page is neither looked at nor touched. Tell the user: 「我確認不了這一頁有沒有接券商，先不看。重新載入這一頁，再說一次。」 / \"I can't tell whether a broker is connected on this page, so I'm not looking at it. Reload it and ask again.\"",
    no_image: "the model in use cannot read images, so a screenshot would tell you nothing. When the answer needs the picture, tell the user: 「這個模型看不到圖。換一個能讀圖的模型，或直接告訴我線的價位。」 / \"This model can't see images. Switch to one that can, or tell me the line's prices.\"",
    into_frame: "the page itself never received this click or key, and an embedded frame is now in that place: it may have pressed something else inside that frame. Do not say it was done and do not repeat it. Look at the page first; if you cannot, tell the user what you were pressing and that something else may have been pressed, and ask them to check",
    not_landed: "it could not be confirmed that the page received this click or key (the computer is busy, or the page did not answer). Do not say it was done and do not repeat it blindly: look at the page first, and do it once more only when the page shows that nothing happened",
    changed: "the page changed while you were about to act: this control now says or does something else, it was switched on or off since you saw it, or the focus is somewhere else. Nothing was pressed. Take a new snapshot and decide again from what it shows",
    cut: "the control changed or went away while it was being pressed, so the rest of that press was held back. It may have had an effect or none: do not say it was done. Take a new snapshot and go by what it shows",
    landed_late: "the click or key you sent before did reach the page after all, only late. Nothing was pressed now. Take a new snapshot and look at what it did before you do anything else",
    still_out: "the click or key you sent before may still be on its way, so nothing was pressed now. Look at the page in a few seconds and go by what it shows",
    obscured: "the element is covered by another element (often a cookie banner or popup); close that first",
    browser_off: "the user turned the built-in browser off",
    needs_user_verification: VF.REFUSED,
    confirm_url: "this address goes to a site not seen in this turn and carries a long query or text read from a page; the user must confirm it before it opens. Tell them what the link is for, then browser_wait until=user_done",
  };
  const blockedMsg = (r) => ({ not_picked: "the user did not pick this source for this search; use only the sources they picked", sensitive_domain: "this page is off limits to the agent: exchange, broker, bank and payment pages, and the user's private pages (mail, document lists, photos, notes, private messages). One shared Google document by its own link still opens", blocklist: "this site is on the harmful-site list", social_action: "this address acts on a social site as the user (sign out, vote, share, compose, join); it is theirs to open", blave: "use lib/data.py for Blave data instead of the Blave website", private_address: "local and private network addresses are blocked", scheme: "only http(s) pages can be opened", port: "only ports 80/443 are allowed", credentials_in_url: "URLs with credentials are blocked", ads: "ad/tracking domains are blocked", lookalike: "this address imitates a protected site (possible phishing)", oauth: "sign-in and app-authorization pages are for the user to handle" }[r] || "blocked by policy");

  /** 搜尋引擎的結果頁只能經 browser_search 開(它才有 Google 每分鐘 4 次的速率、驗證頁處理與退路) */
  function searchUrl(raw) {
    let u; try { u = new URL(String(raw || "")); } catch (_) { return false; }
    const h = u.hostname.toLowerCase(), e = VF.engineOf(u.href, engines);
    // 驗證頁的網址也算:那一頁只會由 browser_search 交給用戶,agent 不能自己開過去
    return (!!e && (engines[e].search.test(u.pathname) || !!VF.verifyPage(u.href, engines))) || (/(^|\.)bing\.com$/.test(h) && u.pathname.startsWith("/search"));
  }
  /* 驗證頁:agent 的每一支工具都不碰(tabFor 是它們唯一的入口)。認定 = 搜尋時認出來的(t.verify,過了才清)、
     正在等用戶過驗證、或分頁當下的網址就是驗證頁(agent 自己開到、被轉過去的) */
  function verifying(t) {
    if (!t) return false;
    if (t.verify || (t.need && t.need.kind === "captcha")) return true;
    const v = views.get(t.id); let url = t.url;
    try { if (v && !v.wc.isDestroyed()) url = pageUrl(t, v); } catch (_) { /* 已關 */ }
    return !!VF.verifyPage(url, engines);
  }
  function tabFor(alias) {
    const t = tabs.byAlias(alias);
    if (!t) return { e: ERR("not_found", MSG.not_found) };
    if (!inView(t)) return { e: ERR("not_in_view", MSG.not_in_view, { tab: t.alias }) };
    if (verifying(t)) return { e: ERR("needs_user_verification", MSG.needs_user_verification, { tab: t.alias }) };
    if (held(t)) {
      // 他停在 agent 不能去的網址(登入後的帳戶頁):叫他按「交還 agent」也沒用,照實回被擋(只帶主機名,跟 browser_tabs 一樣)
      const uv = views.get(t.id), ua = uv ? agentNo(pageUrl(t, uv), t) : null;
      if (ua) return { e: ERR("blocked_policy", blockedMsg(ua.reason), { tab: t.alias, reason: ua.reason, host: ua.host }) };
      return { e: ERR("user_in_control", MSG.user_in_control, { tab: t.alias }) };
    }
    if (t.status === "blocked") return { e: ERR("blocked_policy", blockedMsg(t.reason), { tab: t.alias, reason: t.reason }) };
    if (t.status === "failed") return { e: ERR("load_failed", "the page could not be opened", { tab: t.alias, reason: t.reason }) };
    if (t.status === "discarded" || t.status === "queued") return { e: ERR("not_found", t.status === "queued" ? "the tab is still queued; call browser_wait" : "the tab was closed to free memory; open the URL again", { tab: t.alias }) };
    const v = views.get(t.id); if (!v) return { e: ERR("not_found", MSG.not_found) };
    const a = agentNo(pageUrl(t, v), t);
    if (a) return { e: ERR("blocked_policy", blockedMsg(a.reason), { tab: t.alias, reason: a.reason, host: a.host }) };
    tabs.use(t.id);   // 前面回合留下來的分頁:過了上面每一關(照當下的網址與狀態判)才算這一輪接上
    return { t, v };
  }
  /* 進門判過之後又過了一段時間(browser_read 的短等、擷取等圖載完、動作後的落定、讀頁面本身)才把內容交出去:
     交出去之前用當下的狀態把 tabFor 的判斷整組重跑一次(稽核 P1-1)。這段時間裡轉址落到 agent 不能去的網址或驗證頁、
     用戶接手、分頁被擋或關掉,都照進門就被擋的那個回應回。回 null = 還是可以交 */
  function recheck(t, v) {
    const x = tabFor(t.alias);
    return x.e || (x.t === t && x.v === v ? null : ERR("not_found", MSG.not_found));
  }
  const primedOf = (t) => { const v = t && views.get(t.id); return v && v.primed ? v.primed : Promise.resolve(); };
  function firstUse() {
    if (cur && !cur.used) { cur.used = true; cur.usedAt = Date.now(); emit("block_open", { anchor: "turn" }); if (o.track) o.track("browser_agent"); }
  }
  function openUrl(url, by) {
    let u; try { u = new URL(String(url || "").slice(0, 2000)); } catch (_) { return { error: "invalid_args" }; }
    const a = by === "agent" ? agentNo(u.href, null) : policy.network(u.href, "main");
    const host = policy.registrable(u.hostname);
    if (a && a.reason === "social_action") { countGate(u.href); return { blocked: a }; }   // 登出、投票、分享這類網址:只回給 agent,不開一個擋下的分頁
    if (a && a.reason === IT.NOT_PICKED) return { blocked: a };
    if (a) {
      const t = tabs.addBlocked(u.href, host, by, a.reason);
      emit("page_blocked", { id: t.id, kind: ["private_address", "scheme", "port", "credentials_in_url", "lookalike"].includes(a.reason) ? "scheme" : "domain", reason: a.reason, like: a.like || null, detail: C.scrub(u.hostname, 200) });
      return { tab: t, blocked: a };
    }
    const r = tabs.open(u.href, host, by);
    return r.error ? r : { tab: r.tab };
  }
  async function settle(v, ms) {
    await sleep(ms || 700);
    const b = backstop.get(v.wc.id); if (b) backstop.delete(v.wc.id);
    return b || null;
  }
  /* 用戶自己那一頁:動作做完把目標框收掉、焦點放掉,不留東西蓋住他的圖。「由你按」的框不收;他動過手就不碰 */
  async function tidy(t, v, focus) {
    if (!own(t) || v.wc.isDestroyed() || agentNo(pageUrl(t, v), t)) return;
    const mine = focus && !t.need, hands = v.hands || 0;   // 正請他按某一顆:焦點與滑鼠是他的(回合收尾會清掉 need,一進來就要記)
    if (!v.marked) await v.page.run(IP.mark, ["unframe"]).catch(() => {});
    if (mine && (v.hands || 0) === hands) { await v.page.run(IP.dropFocus).catch(() => {}); if (!v.strayed) await v.page.away().catch(() => {}); }
  }
  /* 頁面沒收到(或問不出來):守門留著照原本的時間收——晚到的那一下一樣擋得住;帶他離開、要他接手那幾種照實回,其餘一律回沒按到。
     sent = false:根本沒送出去,沒有東西會晚到。msg = cut:按下去之後變了,後半沒給頁面;into_frame:那個位置後來是內嵌框架,可能按到別的東西(頁面這時看不看得進去都要講) */
  async function notLanded(t, v, before, sent, msg, d) {
    if (!sent) { await standDown(v); await v.page.run(IP.mark, ["clear"]).catch(() => {}); return ERR("not_landed", MSG.not_landed, { tab: t.alias }); }
    const r = await afterAction(t, v, before, null, true, d); let x = null; try { x = JSON.parse(r.content[0].text); } catch (_) { /* 當成沒按到 */ }
    return x && x.error && !(msg === "into_frame" && x.error === "sensitive_field") ? r : ERR(msg === "cut" ? "cut" : "not_landed", MSG[msg || "not_landed"], { tab: t.alias });
  }
  /* unread:回的快照不會交給 agent(名字不記)。d:這次動的那個元素 */
  async function afterAction(t, v, before, key, unread, d) {
    const b = await settle(v);
    if (!(cur && cur.stopped)) await tidy(t, v, key === "Enter");
    if (b) {
      if (b.kind === "leave") return refused(t, { error: "own_page" });
      if (b.reason === "social_action") countGate("https://" + b.host);
      if (b.kind === "blocked") return ERR("blocked_policy", blockedMsg(b.reason), { tab: t.alias, reason: b.reason, host: b.host });
      if (b.kind === "download") return ERR("download_blocked", "downloads are blocked; tell the user the file name if they want it", { filename: b.detail || "" });
      if (b.kind === "confirm") return ERR("needs_user", MSG.confirm_url, { kind: "confirm", tab: t.alias });
      needUser(t, b.kind === "file" ? "file" : "submit", null, b.kind === "file" ? "upload" : "form submission", null, null, null, d);
      return ERR("needs_user", "this action submits data; the user must do it themselves. Explain what you prepared and wait with browser_wait until=user_done", { kind: b.kind === "file" ? "file" : "submit", tab: t.alias });
    }
    const url = v.wc.getURL();
    // 稽核 S5b:動作後以「當下」網址重判——SPA pushState 進後台、bfcache 回到後台都沒有網路請求,只有這裡接得到
    const now = agentNo(url, t);
    if (now) return ERR("blocked_policy", blockedMsg(now.reason), { tab: t.alias, reason: now.reason, host: now.host });
    // 動作把頁面帶到驗證頁、或落定的這段時間用戶接手了:那一頁的內容不回
    if (verifying(t)) return ERR("needs_user_verification", MSG.needs_user_verification, { tab: t.alias });
    if (held(t)) return ERR("user_in_control", MSG.user_in_control, { tab: t.alias });
    const no = (await pageNo(t, v)) || recheck(t, v); if (no) return no;
    if (own(t) && cur && cur.stopped) return ERR("user_moved", MSG.user_moved, { tab: t.alias });
    let snap = null, seen = null; try { const s = await v.page.snapshot({ interactive_only: true }, gate.sensitiveField); snap = s.text ? s.text.slice(0, 4000) : ""; seen = s.seen; } catch (_) { /* 還在載 */ }
    if (own(t)) { const gone = (await pageNo(t, v)) || recheck(t, v); if (gone) return gone; heard(t, snap); }
    if (!unread) v.page.tell(seen, 4000);
    return R(C.envelope(urlOf(t, v), v.wc.getTitle(), snap || "", { tab: t.alias, url: C.scrub(urlOf(t, v), 2000), navigated: url !== before }));
  }
  async function waitLoaded(t, ms) {
    const end = Date.now() + ms;
    while (Date.now() < end) { if (t.status !== "loading" && t.status !== "queued") return; await sleep(200); }
  }
  function status(t) {
    if (held(t)) return "user_control";
    if (t.need && !t.userDone) return "needs_user";
    return { loading: "loading", queued: "queued", ready: "ready", failed: "failed", blocked: "blocked", discarded: "ready", closed: "failed" }[t.status] || t.status;
  }
  // 稽核 S9:用戶接手中、或當下網址被政策擋的分頁,只回主機名、不回標題
  const tabInfo = (t) => {
    const v = views.get(t.id), url = v ? (own(t) ? policy.citeUrl(pageUrl(t, v)) : pageUrl(t, v)) : t.url;
    const hide = held(t) || !!agentNo(url, t) || verifying(t);
    let host = ""; try { host = new URL(url).hostname; } catch (_) { /* 不是網址 */ }
    return { tab: t.alias, status: status(t), url: hide ? host : C.scrub(url, 2000), title: hide ? "" : C.scrub(t.title, 300), partial: !!t.partial, http_status: v && v.http >= 400 ? v.http : undefined, reason: t.reason || undefined,
      from_previous_turn: (!own(t) && t.turn !== tabs.turn()) || undefined, user_page: own(t) || undefined, note: held(t) && !verifying(t) ? MSG.user_in_control : undefined };
  };
  const TABS_NOTE = "tabs marked from_previous_turn were opened in an earlier turn and are still open: keep using them by the same id (browser_read, browser_snapshot, browser_click) instead of opening the same address again";

  /* 人在不在:視窗在畫面上(沒縮到 Dock、沒藏起來),而且這一輪不是從雲端視角送出的。不在就不問,直接走退路 */
  function present() {
    if (!cur || cur.noUser || cur.noVerify) return false;
    if (o.userPresent) return !!o.userPresent();
    const w = o.getWin && o.getWin();
    try { return !!w && !w.isDestroyed() && w.isVisible() && !w.isMinimized(); } catch (_) { return false; }
  }
  /* 搜尋分頁落在驗證頁:標成「要你操作」交給用戶,等它離開。這裡不對那一頁做任何事(verify.js 檔頭的紅線)。
     回 verify.waitVerify 的結果。這一輪怎麼收場記在 c.verifyEnd(稽核 P2-4,分開記):"declined" 用戶跳過(按出口 / 關掉那一格;
     按「交還」不算——還在驗證頁就照等)、"timeout" 逾時、"absent" 人不在——記了就不再問,回的值讓 searchOnce 對模型講對的原因;
     "closed"(引擎斷線、回合結束、分頁壞掉)不是用戶的決定,不記,下一次搜尋照樣問 */
  async function handVerify(t, engine, c, asked, deadline, here) {
    t.verify = engine;
    const v = views.get(t.id); if (!v) return "closed";
    if (asked) return "declined";
    if (c.verifyEnd) return c.verifyEnd === "declined" ? "declined" : c.verifyEnd;
    if (!present()) { c.verifyEnd = "absent"; return "absent"; }
    if (deadline - Date.now() < VF.VERIFY_MIN_MS) return "timeout";   // 這次呼叫快到期了:不問(下一次搜尋還可以問)
    needUser(t, "captcha", null, engines[engine].name);
    if (o.notify) { try { o.notify("captcha"); } catch (_) { /* 通知發不出去不影響流程 */ } }
    const vf = VF.marks(engine, engines);
    let seen = v.navs;
    let got = await VF.waitVerify({
      now: () => Date.now(), sleep, deadline,
      alive: () => cur === c && here() && views.get(t.id) === v && t.status !== "closed" && t.status !== "failed",
      present, choice: () => t.userDone || null, consume: () => { t.userDone = null; }, touchedAt: () => (t.userControl ? t.touchedAt || 0 : 0),
      loading: () => t.status === "loading",
      // 只在「導覽走了、載完了、網址是這個引擎的搜尋頁」之後才看一次頁面(跟每一張搜尋結果頁同一支只讀的判別);網址還是驗證頁時什麼都不跑。
      // force(用戶按了交還):同一次導覽判過「還沒過」也再判一次——那一次可能是頁面還沒長好
      left: async (force) => {
        if ((v.navs === seen && !force) || t.status === "loading") return false;
        seen = v.navs;
        if (!VF.searchPage(v.wc.getURL(), engine, engines)) return false;
        try { const r = await v.page.serp(engine, vf); return !!r && !r.captcha; } catch (_) { return false; }
      },
    });
    t.need = null; t.userDone = null; emit("need_clear", { id: t.id });
    if (got === "passed") {
      t.verify = null;
      if (t.userControl) { t.userControl = false; emit("handback", { id: t.id, auto: true }); }   // 過了就自動接續,用戶不用按「交還 agent」
    } else if (got === "closed") {
      if (t.status === "closed") { got = "exit"; c.verifyEnd = "declined"; }   // 他把驗證頁那一格關掉了 = 這次不做
    } else {
      c.verifyEnd = got === "timeout" ? "timeout" : got === "absent" ? "absent" : "declined";
      if (got === "exit") t.userControl = false;   // 按了出口:那一格還給 agent(逾時的話用戶可能還在操作,留給他——稽核 B3)
    }
    return got;
  }
  /* 一次搜尋最晚什麼時候一定要回:SEARCH_CALL_MAX_MS 是「等驗證」的期限(在排隊之前就起算),過了之後還要載入、讀結果;
     排在驗證後面的搜尋開始時可能只剩幾十秒(稽核 P2-13)。過了期限 SEARCH_TAIL_MS 就不再開新的一輪,直接回 search_unavailable;
     連這樣都沒回的(某一輪卡住)由 mcp.js 在 SEARCH_HARD_MAX_MS 收掉 */
  const SEARCH_TAIL_MS = 30000, SEARCH_HARD_MAX_MS = VF.SEARCH_CALL_MAX_MS + 60000;
  async function doSearch(args, ctx) {
    const here = () => !ctx || !ctx.connected || ctx.connected();   // 呼叫的那一端還在等(引擎沒有先斷線)
    const query = String(args.query || "").trim().slice(0, 500);
    if (!query) return ERR("invalid_args", "query is required");
    const count = Math.max(1, Math.min(10, Math.floor(Number(args.count) || 5)));
    const c = cur, deadline = Date.now() + VF.SEARCH_CALL_MAX_MS;
    // 同一輪的搜尋一個一個來、兩次之間留間隔(verify.js SEARCH_GAP_MS):平行連發就是被要求驗證的原因
    return searchGate.run(() => (cur === c && c ? searchOnce(c, query, count, deadline, here) : ERR("browser_off", "this turn has ended")));
  }
  async function searchOnce(c, query, count, deadline, here) {
    if (!here()) return ERR("cancelled", "the engine stopped waiting for this search");
    let engine = c.skipGoogle ? "ddg" : "google", fallback = c.skipGoogle ? "captcha_twice" : null;
    const lim = tabs.search(engine);
    if (lim && lim.scope === "turn") return ERR("rate_limited", "search limit for this turn reached", { retry_in_s: 0 });
    if (lim) { engine = "ddg"; fallback = "google_rate"; tabs.search("ddg"); }
    const hl = o.uiLang() === "zh" ? "zh-TW" : "en";
    const urlFor = (e) => engines[e].url(query, hl, Math.min(10, count + 3));
    const r = openUrl(urlFor(engine), "agent");
    if (r.error) return ERR(r.error, "search could not open a tab", { retry_in_s: r.retry_in_s });
    let t = r.tab; t.searchTab = true;
    await waitLoaded(t, SEARCH_LOAD_MS);
    let raw = null, why = "failed", asked = false;
    for (let round = 0; round < 4; round++) {
      if (!here()) return ERR("cancelled", "the engine stopped waiting for this search");
      if (Date.now() > deadline + SEARCH_TAIL_MS) { if (why === "failed") why = "timeout"; raw = null; break; }
      const v = views.get(t.id);
      if (!v || t.status === "failed" || t.status === "blocked") { raw = null; break; }
      try { raw = await v.page.serp(engine, VF.marks(engine, engines)); } catch (_) { raw = null; }
      if (raw && engine === "google" && raw.consent) {
        // 同意頁:只按「全部拒絕」(spec §3.2 允許的 cookie 橫幅動作);找不到 → 交給用戶
        const ok = await v.page.run(function () { const b = Array.from(document.querySelectorAll("button,input[type=submit]")).find((x) => /reject all|全部拒絕|全部拒绝|alle ablehnen|tout refuser/i.test(x.innerText || x.value || "")); if (!b) return false; b.click(); return true; }).catch(() => false);
        if (ok) { t.status = "loading"; await sleep(500); await waitLoaded(t, SEARCH_LOAD_MS); t.status = "ready"; continue; }
      }
      if (raw && raw.captcha) {
        const got = await handVerify(t, engine, c, asked, deadline, here); asked = true;
        if (cur !== c) return ERR("browser_off", "this turn has ended");
        if (got === "passed") { await waitLoaded(t, SEARCH_LOAD_MS); continue; }   // 分頁已經在搜尋結果上:照常讀
        if (why === "failed") why = got === "declined" ? "captcha" : got === "closed" ? "failed" : VF.reasonOf(got);   // 留第一個原因:Google 那一次逾時、退路又是驗證頁 → 原因是逾時;closed = 分頁壞掉,不是沒人
        if (engine === "google") { c.captchas = (c.captchas || 0) + 1; if (c.captchas >= 2) c.skipGoogle = true; }
        // 沒交到用戶手上的驗證頁(沒問、或問了但他沒在看也沒接手)收掉,不佔 8 格名額;他在看 / 在操作的留給他
        if (!t.visible && !t.userControl) { tabs.close(t.id); emit("page_closed", { id: t.id }); }
        if (!here()) return ERR("cancelled", "the engine stopped waiting for this search");   // 沒有人在等結果了:不往退路搜
        const next = VF.nextEngine(engine);
        if (!next) { raw = null; break; }
        engine = next; fallback = c.skipGoogle ? "captcha_twice" : "captcha"; asked = false;
        // 驗證頁那一格留著不動(它是用戶的):退路一律另開一格
        const r2 = openUrl(urlFor(engine), "agent"); if (r2.error || r2.blocked) { raw = null; break; }
        t = r2.tab; t.searchTab = true;
        await waitLoaded(t, SEARCH_LOAD_MS); continue;
      }
      if (raw && engine === "google") await resolveGoto(raw.items, count);   // 只解要回的那幾筆:每一筆都是一次 google.com 請求
      const res = C.normalizeSerp(raw, count);
      if (!res.length && engine === "google") { engine = "ddg"; fallback = "parse_failed"; t.status = "loading"; v.wc.loadURL(urlFor("ddg")).catch(() => {}); await waitLoaded(t, SEARCH_LOAD_MS); continue; }
      tabs.markRead(t.id); t.isSearch = true;
      emit("search", { id: t.id, source: engine, results: res.map((x) => ({ rank: x.rank, title: C.scrub(x.title, 300), url: C.scrub(x.url, 2000) })) });
      for (const x of res) seeHost(x.url);   // 搜尋結果裡的網站算這一輪出現過
      emit("page_done", { id: t.id, snapshot_id: null });
      return R(C.envelope(v.wc.getURL(), v.wc.getTitle(), { results: res }, { source: engine, tab: t.alias, fallback_reason: fallback }));
    }
    const u = VF.unavailable(why);
    return ERR("search_unavailable", u.message, { reason: u.reason });
  }

  /* Google 結果連結現在是不透明的 /goto?url=…(真網址不在 DOM 裡,只有 cite 的主機名)。用同一個 session 問一次它的轉址目標,
     不跟過去(redirect: manual,拿到 Location 就中止)——結果清單回真網址,agent 開的時候照樣過網址政策。問不到的那筆丟掉。 */
  function resolveGoto(items, max) {
    const gotoRe = /^https:\/\/www\.google\.[a-z.]+\/goto\?/;
    const one = (it) => new Promise((resolve) => {
      let done = false; const fin = (u) => { if (!done) { done = true; resolve(u); } };
      try {
        const rq = E.net.request({ url: it.href, session: session(), redirect: "manual" });
        rq.on("redirect", (_st, _m, url) => { fin(url); try { rq.abort(); } catch (_) { /* 已結束 */ } });
        rq.on("response", () => fin(null)); rq.on("error", () => fin(null));
        rq.end(); setTimeout(() => { fin(null); try { rq.abort(); } catch (_) { /* 已結束 */ } }, 5000);
      } catch (_) { fin(null); }
    }).then((u) => { it.href = u || ""; });
    return Promise.all(items.filter((it) => !it.ad && gotoRe.test(it.href)).slice(0, max).map(one)).then(() => {
      for (const it of items) if (gotoRe.test(it.href)) it.href = "";
    });
  }

  async function doWait(args) {
    // 不指名 = 這一輪用到的分頁(含接上的前面回合的分頁:agent 在 t3 上 browser_open(tab=t3) 之後不帶參數等,等的就是它)
    const ids = Array.isArray(args.tabs) ? args.tabs : args.tab ? [args.tab] : tabs.inTurn().filter((t) => t.status !== "closed").map((t) => t.alias);
    const until = args.until || "load";
    // 驗證頁那一格的按鈕結果是 browser_search 在等的:until=user_done 不讀也不清它(稽核 P2-7——並行的這一支先看到就把
    // userDone 清掉,搜尋那邊空等到逾時),當作不在清單裡;指名只等它的,照其他工具的說法拒絕
    const all = ids.map((a) => tabs.byAlias(a)).filter((t) => t && inView(t));
    const list = until === "user_done" ? all.filter((t) => !verifying(t)) : all;
    if (all.length && !list.length) return ERR("needs_user_verification", MSG.needs_user_verification, { tab: all[0].alias });
    if (!list.length) return ERR("not_found", MSG.not_found);
    const ms = Math.min(WAIT_MAX_MS, Math.max(1000, (Number(args.timeout_s) || 20) * 1000));
    if (until === "ms") { await sleep(Math.min(WAIT_MAX_MS, Math.max(0, Number(args.value) || 1000))); return R({ ok: true, tabs: list.map(tabInfo) }); }
    const end = Date.now() + ms;
    const done = async (t) => {
      if (held(t)) return until !== "user_done" ? true : false;
      if (until === "user_done") return !t.need || !!t.userDone;
      if (t.status === "loading" || t.status === "queued") return false;
      if (t.status !== "ready") return true;
      if (until === "networkidle") { const v = views.get(t.id); return !v || Date.now() - v.lastReq > 500; }
      if (until === "text") {
        const v = views.get(t.id);
        if (!v || !inView(t) || agentNo(v.wc.getURL(), t) || verifying(t) || (await pageNo(t, v))) return true;   // 被擋的頁、驗證頁不拿來逐字試探
        try { return await v.page.hasText(String(args.value || "")); } catch (_) { return false; }
      }
      return true;
    };
    let firstAt = 0;
    while (Date.now() < end) {
      let n = 0; for (const t of list) if (await done(t)) n++;
      if (n === list.length) {
        const out = list.map(tabInfo);
        for (const t of list) if (until === "user_done" && t.userDone) { if (t.userDone === "skip") out.find((x) => x.tab === t.alias).status = "skipped"; t.userDone = null; t.need = null; }
        return R({ ok: true, tabs: out });
      }
      // 等好幾頁載入:有頁好了就不讓最慢的那一頁拖到逾時——再等其他頁一下就先回,哪幾頁還在載講清楚
      if (until === "load" && list.some((t) => t.status === "ready" && !held(t))) {
        if (!firstAt) firstAt = Date.now();
        if (Date.now() - firstAt >= WAIT_STRAGGLER_MS) {
          const out = list.map(tabInfo), slow = out.filter((x) => x.status === "loading" || x.status === "queued").map((x) => x.tab);
          return R({ ok: true, tabs: out, still_loading: slow, note: "read the tabs that are ready now. " + slow.join(", ") + " still loading: read them after the others (browser_read waits a few seconds by itself), and do not call browser_wait again for them" });
        }
      }
      await sleep(250);
    }
    return ERR("still_waiting", "not done yet; read the tabs that are ready, and wait once more at most", { tabs: list.map(tabInfo) });
  }

  async function doRead(t, v, args) {
    // 還在載的頁:自己短等(讀得到就走),不用 agent 另外呼叫 browser_wait;等不到就照舊讀現在有的
    if (t.status === "loading") await waitLoaded(t, READ_WAIT_MS);
    // 等完重判一次才進頁面(驗證頁裡不跑任何東西);讀完再判一次才交出去、才存快照
    const gone = recheck(t, v) || (await pageNo(t, v)); if (gone) return gone;
    let ex; try { ex = await v.page.extract(); } catch (_) { return ERR("load_failed", "could not read the page", { tab: t.alias, reason: "network" }); }
    const late = (await pageNo(t, v)) || recheck(t, v); if (late) return late;
    const r = C.readPart(ex, args, (n) => tabs.readBudget(n));
    if (cur && r && typeof r.content === "string") cur.readText = (cur.readText + "\n" + r.content).slice(-READ_TEXT_MAX);
    if (r.error) return ERR(r.error, r.message, { tab: t.alias });
    const part = args.part || "full";
    const reduced = o.reducedMotion ? o.reducedMotion() : false;
    if (part === "full" || part === "section") {
      // 讀取計數用區塊數(不是字元數);讀取帶只畫這一次真的讀進來的那幾塊,依文件順序重播,不讓 agent 等
      const [s0, s1] = r.span || [0, 0], blocks = ex.blocks || [];
      const read = blocks.filter((b) => b.end > s0 && b.at < s1), last = read[read.length - 1];
      const n = blocks.filter((b) => b.at < s1).length;
      const pos = last && ex.view ? Math.min(1, Math.max(0, (last.top - ex.view.sy) / Math.max(1, ex.view.vh))) : null;
      emit("page_progress", { id: t.id, n, total: blocks.length, pos });
      if (t.visible && read.length && !own(t)) {   // 用戶那一頁不掃讀取帶、不替他捲
        // 密集判定(pace.js;canon 第 9 條):讀也算動作。密集=讀取帶不掃動直接落定(per 0)、不跟著捲
        const pace = v.pace.arrive();
        if (pace.cut) v.page.run(IP.mark, ["settle"]).catch(() => {});
        const inst = pace.mode === "instant";
        const per = inst ? 0 : Math.min(240, Math.floor(1600 / read.length));
        const follow = !reduced && !inst && Date.now() - (v.userInputAt || 0) > 3000;
        v.page.run(IP.mark, ["read", { rects: read.map((b) => ({ top: b.top, h: b.h, left: b.left, w: b.w })), per, follow }, reduced]).catch(() => {});
        // 「結束」=帶落定;瞬間/減少動態=事件當下就算落定
        if (inst || reduced || !per) v.pace.end();
        else setTimeout(() => v.pace.end(), Math.min(1600, read.length * per) + 60);
      }
      const line = ex.meta.description || (ex.headings[0] && ex.headings[0].text) || ex.meta.title;
      if (line && !own(t)) emit("page_extract", { id: t.id, line: C.scrub(line, 140) });
    } else if (part === "outline") {
      emit("page_act", { id: t.id, kind: "outline" });
      if (t.visible && !own(t)) v.page.run(IP.mark, ["frames", { rects: (ex.headings || []).map((h) => h.r).filter(Boolean), stagger: 60, hold: 600 }, reduced]).catch(() => {});
    } else if (part === "links") {
      emit("page_act", { id: t.id, kind: "links" });
      if (t.visible && !own(t)) v.page.run(IP.mark, ["frames", { rects: ex.linkRects || [], stagger: 0, hold: 600 }, reduced]).catch(() => {});
    } else if (part === "meta") emit("page_act", { id: t.id, kind: "meta" });
    bumpThumb(t);
    await noteRead(t, v, ex);
    return R(C.envelope(urlOf(t, v), ex.meta.title || v.wc.getTitle(), r.content, { tab: t.alias, part, next_offset: r.next_offset === undefined ? undefined : r.next_offset, total_chars: r.total_chars }));
  }
  // 任何一種 browser_read(與 browser_capture:引用圖的出處頁)都算「讀了」:存快照、進這一輪的來源清單——摘要列的「讀了 N 頁」就是數這份清單(renderer brTakeSources)
  async function noteRead(t, v, ex) {
    if (own(t)) { if (cur) t.readTurn = cur.turnKey; emit("page_done", { id: t.id, snapshot_id: null, read: true }); return; }   // 用戶開著的那一頁不存快照
    const at = v.wc.getURL();
    if (!t.snapshotId || (cur && t.snapTurn !== cur.turnKey)) await saveSnapshot(t, v, ex);   // 前面回合存的快照是那一輪看到的樣子:這一輪讀就另存一份
    // 只停在中繼頁:不進來源、不算讀過(回合紀錄也不記 done)。settled = 這一頁載完了、之後沒再走(還在載 / 逾時算好的 partial 都不算)
    const relay = C.isRelay(ex, v.wc.getTitle(), t.status === "ready" && !t.partial);
    if (!relay) { t.readEver = true; if (cur) { t.readTurn = cur.turnKey; ideaTurns.readPage(cur.turnKey, at, policy.citeUrl(at)); } }   // 讀過就算,之後這一格再導覽也不收回;readTurn:哪一輪讀的(回合紀錄)
    if (cur && !relay && t.snapshotId && !cur.sources.some((x) => x.snapshot_id === t.snapshotId)) {
      const src = { id: t.id, url: C.scrub(v.wc.getURL(), 2000), title: C.scrub(ex.meta.title || v.wc.getTitle(), 300), snapshot_id: t.snapshotId };
      const same = cur.sources.findIndex((x) => x.url === src.url); if (same >= 0) cur.sources[same] = src; else cur.sources.push(src);
    }
    tabs.markRead(t.id);
    emit("page_done", Object.assign({ id: t.id, snapshot_id: t.snapshotId || null, read: true }, relay ? { relay: true } : {}));
  }

  // 報告引用圖(browser_capture):流程在 capture.js
  const doCapture = createCapture({
    nativeImage: E.nativeImage, reportsDir: o.reportsDir, getWin: () => o.getWin && o.getWin(), uiLang: () => o.uiLang(), reducedMotion: () => (o.reducedMotion ? o.reducedMotion() : false),
    ERR, R, MSG, blockedMsg, agentNo, emit, viewSize, withMask, noteRead, recheck, cur: () => cur, expanded: () => expanded,
    colorSpace: () => { try { const w = o.getWin && o.getWin(); return w && E.screen ? E.screen.getDisplayMatching(w.getBounds()).colorSpace : null; } catch (_) { return null; } },
  }).doCapture;
  // 截圖一律 best-effort:拍不到就只留文字,絕不擋工具結果(分級與網域規則才是不能壞的)
  const within = (p, ms) => Promise.race([p, sleep(ms).then(() => { throw new Error("timeout"); })]);
  /* 稽核 S2:截圖前把有值的敏感欄位(同 fill 拒填那份判定)與金流商 iframe 蓋掉,拍完拿掉。
     列不出欄位、或蓋掉的數量對不上 → 回 null,呼叫端不拍。 */
  const PAY_IFRAME_RE = "(^|\\.)(stripe\\.com|stripe\\.network|paypal\\.com|paypalobjects\\.com|braintreegateway\\.com|braintree-api\\.com|adyen\\.com|checkout\\.com|ecpay\\.com\\.tw|newebpay\\.com|tappaysdk\\.com|squareup\\.com|klarna\\.com)$";
  let lastMasked = -1;   // 測試看得到這一次蓋了幾格
  async function withoutMarks(v, fn, force) {
    // 展開在中欄的那頁不做藏/放:每次擷取(縮圖 2 秒一輪+每動作補拍)都把即時頁上的游標/外框層
    // 藏了又放,就是「開著瀏覽器畫面閃來閃去」的來源(量測:操作 8 秒 marks 層翻動 18 次;
    // view bounds 與頁面 resize 都是 0)。代價:這頁操作中的縮圖/快照帶著標記層——縮圖上本來
    // 就有 app 自畫的游標層,回合結束的整頁升級多半已 park、照樣拍乾淨版
    const live = !force && wcTab.get(v.wc.id) === expanded;   // force(回合結束整頁升級,一次性)照藏:快照別把標記烤進去(稽核 A-P2-2)
    if (!live) await v.page.run(IP.marksVisible, [false]).catch(() => {});
    try { return await fn(); } finally { if (!live) await v.page.run(IP.marksVisible, [true]).catch(() => {}); }
  }
  async function withMask(v, fn, force) {
    let list; try { list = await v.page.run(IP.fieldCandidates); } catch (_) { return null; }
    const idx = (list || []).filter((d) => gate.sensitiveField(d)).map((d) => d.i);
    let n; try { n = await v.page.run(IP.maskFields, [idx, PAY_IFRAME_RE]); } catch (_) { return null; }
    lastMasked = n;
    try {
      if (n !== idx.length) return null;
      return await withoutMarks(v, fn, force);
    } finally { await v.page.run(IP.unmaskFields).catch(() => {}); }
  }
  async function saveSnapshot(t, v, ex) {
    if (!cur) return;
    const image = await withMask(v, () => captureSnapshotImage(v));
    t.snapshotId = snaps.save(cur.sessionId, { url: v.wc.getURL(), title: ex.meta.title || v.wc.getTitle(), markdown: ex.markdown, image, turn: cur.turnKey }); t.snapTurn = cur.turnKey;
  }
  async function captureSnapshotImage(v, full) {
    // 操作中(browser_read 存快照)只拍當下視口:captureBeyondViewport 會動 viewport、整頁 reflow,
    // agent 打字點擊時高頻觸發就是畫面一直閃的原因(Wei 實測 TradingView)。整頁版只在回合結束升級一次。
    if (!full) {
      try { const shot = await within(v.wc.debugger.sendCommand("Page.captureScreenshot", { format: "webp", quality: 70 }), 5000); return { data: Buffer.from(shot.data, "base64"), ext: "webp" }; }
      catch (_) { return null; }
    }
    let image = null;
    try {
      const shot = await within(v.wc.debugger.sendCommand("Page.captureScreenshot", { format: "webp", quality: 70, captureBeyondViewport: true, clip: await fullClip(v) }), 8000);
      image = { data: Buffer.from(shot.data, "base64"), ext: "webp" };
    } catch (_) {
      try { const shot = await within(v.wc.debugger.sendCommand("Page.captureScreenshot", { format: "webp", quality: 70 }), 5000); image = { data: Buffer.from(shot.data, "base64"), ext: "webp" }; }
      catch (_e) { /* 只留文字 */ }
    } finally {
      unEmulate(v);   // 全頁擷取逾時或拋錯時一樣要清:它可能已經把 viewport 改掉了(複審 P2-6)
    }
    return image;
  }
  async function fullClip(v) {
    const m = await within(v.wc.debugger.sendCommand("Page.getLayoutMetrics"), 5000);
    const cs = m.cssContentSize || m.contentSize;
    return { x: 0, y: 0, width: Math.min(cs.width, 1600), height: Math.min(cs.height, 12000), scale: 1 };
  }

  /* 動手前最後一刻再判一次:進門之後(量位置、滑游標、開守門)用戶點了這一頁 = 他接手了,這個動作不做。
     已經開的守門與 agent 窗口一起收掉——不然接下來 3 秒內他自己按的送出會被當成 agent 觸發而取消 */
  async function stillMine(t, v) {
    const gone = recheck(t, v) || (own(t) && cur && cur.stopped ? ERR("user_moved", MSG.user_moved, { tab: t.alias }) : null); if (!gone) return null;
    v.pace.end();
    await standDown(v);
    await unmark(v);
    return gone;
  }
  const moved = (t) => recheck(t, views.get(t.id)) || ERR("user_moved", MSG.user_moved, { tab: t.alias });
  /* 送出前的最後一步,所有等待都做完之後,整個再判一次:回合還在、那一頁還給看、位置上還是目標、還是同一個東西而且分級照樣過、用戶沒有動手。judge = 重問目標並分級,過了回 passed;hands = 動手前用戶輸入過幾次。
     回 passed 才送,回別的就是不送的理由。passed:剛判過的是哪一個(b)、什麼樣子(face)——按下去那一刻頁內照它再比一次;last = 送出前一刻不必問頁面的那幾樣再看一次 */
  const passed = (b, x) => ({ go: true, b, face: b === null ? null : IP.face(x, true) });
  function lastLook(t, v, hands, judge) {
    const c = cur;
    return async (hit) => {
      const no = await pageNo(t, v); if (no) return no;
      if (hit && !(await hit())) return "obscured";
      const g = await judge(); if (!g.go) return g;
      g.last = () => {
        if (cur !== c) return ERR("browser_off", "this turn has ended");
        if ((v.hands || 0) !== hands) { usersHand(t, v); return moved(t); }
        return recheck(t, v) || (own(t) && cur.stopped ? moved(t) : null);
      };
      return g.last() || g;
    };
  }
  /* 送一下真輸入。send(ready) = cdp 的 click / press;look = 送出前最後判的那一次。額度到送出前一刻才給 */
  async function strike(t, v, send, look) {
    let held = null; v.poised = true; v.expect = null; v.strayed = false;
    const ready = async (hit, kind) => {
      const g = await look(hit); if (!g || !g.go) { held = g; return g === "obscured" ? g : "held"; }
      return { b: g.b, face: g.face, fire: () => {
        const no = g.last && g.last(); if (no) { held = no; return "held"; }
        v.poised = false; v.expect = { down: kind === "down" ? 1 : 0, key: kind === "key" ? 1 : 0 }; return null;
      } };
    };
    let r; try { r = (await agentInput(v, () => send(ready))) || {}; } finally { v.poised = false; }
    if (r.miss) { v.expect = null; v.lateUntil = Date.now() + AGENT_WINDOW_MS; v.miss = Object.assign({ turn: cur && cur.turnKey }, r.miss); }
    if (r.other || r.error === "moved") usersHand(t, v);
    if (r.error === "moved") return { error: "held", r: moved(t) };
    if (r.error === "changed") return { error: "held", r: ERR("changed", MSG.changed, { tab: t.alias }) };
    return r.error === "held" ? { error: "held", r: held } : r;
  }
  /* 上一下沒按到:再動手之前先問它後來到了沒。到了 → 先看頁面;還可能在路上 → 先不按。回 null = 可以動手 */
  async function outstanding(t, v) {
    const m = v.miss; if (!m) return null;
    const a = await v.page.arrived(m);
    if (a && a.other && m.turn === cur.turnKey) { v.miss = null; usersHand(t, v); return moved(t); }
    if (a && a.gone) { v.miss = null; return null; }
    if (a && a.hit) { v.miss = null; v.lateUntil = 0; return ERR("landed_late", MSG.landed_late, { tab: t.alias }); }
    if (Date.now() < (v.lateUntil || 0)) return ERR("not_landed", MSG.still_out, { tab: t.alias });
    v.miss = null; return null;
  }
  async function doAct(name, t, v, args) {
    if (own(t) && name === "browser_back") return refused(t, { error: "own_page" });
    if (own(t) && cur.stopped) return ERR("user_moved", MSG.user_moved, { tab: t.alias });
    const hands = v.hands || 0;
    const w = tabs.action(); if (w) return ERR("rate_limited", "too many actions; slow down", { retry_in_s: w });
    { const no = (await pageNo(t, v)) || recheck(t, v); if (no) return no; }
    const before = v.wc.getURL();
    if (name === "browser_scroll") {
      const dir = args.direction === "up" ? "up" : "down";
      emit("page_act", { id: t.id, kind: "scroll" });
      const paceS = v.pace.arrive();   // 密集判定(pace.js):密集=捲動瞬間完成
      if (paceS.cut) v.page.run(IP.mark, ["settle"]).catch(() => {});
      const pos = await v.page.scroll(dir, args.amount === "half" ? "half" : "page", paceS.mode === "instant" ? 0 : spend(t, 300) ? 300 : 0);   // 展開在看的那一頁有過程地捲
      v.pace.end();   // 捲完=結束
      bumpThumb(t);
      return R({ ok: true, tab: t.alias, url: C.scrub(urlOf(t, v), 2000), scroll_y: pos.y, scroll_max: pos.max });
    }
    if (name === "browser_back") {
      if (!v.wc.navigationHistory.canGoBack()) return ERR("invalid_args", "no page to go back to");
      if (await unsaved(v)) return ERR("needs_user", UNSAVED_MSG, { kind: "unsaved_input", tab: t.alias });
      if (!(await markAgent(t))) return ERR("internal", "could not arm the navigation guard; try again");
      { const gone = await stillMine(t, v); if (gone) return gone; }
      v.wc.navigationHistory.goBack(); await waitNav(v);
      return afterAction(t, v, before);
    }
    { const no = await outstanding(t, v); if (no) return no; }
    if (name === "browser_press") {
      const key = String(args.key || "");
      const f = await v.page.focused(true).catch(() => undefined);
      const judge = (x) => {
        if (x === undefined && key === "Enter") return ERR("changed", MSG.changed, { tab: t.alias });   // 讀不到游標停在哪:不知道會按到什麼,不按
        const g = grade("press", t, v, x ? x.desc : { inForm: false }, key);
        if (g.error === "not_allowed" || g.error === "own_page") return refused(t, g);
        if (!g.ok) { tally(t, v, g); needUser(t, g.kind, null, "Enter", null, null, null, x && x.desc); return ERR("needs_user", "pressing Enter here submits a form; the user must do it", { kind: g.kind, tab: t.alias }); }
        return x && userField(t, v, x.desc) ? ERR("needs_user", UNSAVED_FIELD_MSG, { kind: "unsaved_input", tab: t.alias }) : null;
      };
      { const no = judge(f); if (no) return no; }
      if (!(await markAgent(t))) return ERR("internal", "could not arm the navigation guard; try again");
      emit("page_act", { id: t.id, kind: "press", text: key });
      if (t.visible && f && f.backendNodeId !== undefined) {   // 焦點欄位框一下
        v.marked = null;
        try { const q = await v.page.center(f.backendNodeId, false); if (!q.error) await v.page.run(IP.mark, ["ref", { box: q.box, label: key, tag: true }, false]); } catch (_) { /* 看不到就不框 */ }   // 按鍵小標(「Enter」)照常顯示:那是給用戶看的動作,不是 @eN 內部代號(canon 第 4 條裁定)
      }
      const onScreenK = await pageVisible(t, v);
      { const gone = await stillMine(t, v); if (gone) return gone; }
      const r = await strike(t, v, (ready) => v.page.press(key, onScreenK, 0, ready), lastLook(t, v, hands, async () => {
        const x = await v.page.focused(true).catch(() => undefined), no = judge(x); if (no) return no;
        return (x ? x.backendNodeId : null) === (f ? f.backendNodeId : null) && gate.sameFace(x && x.desc, f && f.desc) ? passed(x && x.desc.tag !== "body" ? x.backendNodeId : null, x && x.desc) : ERR("changed", MSG.changed, { tab: t.alias });
      }));
      bumpThumb(t);
      if (r.error === "held") { await standDown(v); if (!v.marked) await v.page.run(IP.mark, ["unframe"]).catch(() => {}); return r.r; }
      if (r.error === "not_landed") return notLanded(t, v, before, !!r.miss, r.into ? "into_frame" : null, f && f.desc);
      if (r.error === "cut") return notLanded(t, v, before, true, "cut", f && f.desc);
      if (r.error) return ERR("invalid_args", "unsupported key");
      return afterAction(t, v, before, key, false, f && f.desc);
    }
    const b = v.page.node(args.ref);
    if (b === null) return ERR("stale_ref", MSG.stale_ref, { tab: t.alias });
    let d; try { d = await v.page.describe(b); } catch (_) { return ERR("stale_ref", MSG.stale_ref, { tab: t.alias }); }
    // agent 照快照上的名字決定要按哪一個:現在不叫那個名字了就不做。現在念不出名字的(滑過才出現),真的要送之前再比一次
    const saw = await v.page.since(b, d).catch(() => null);
    if (saw === null) return ERR("stale_ref", MSG.stale_ref, { tab: t.alias });
    if (saw === "changed") return ERR("changed", MSG.changed, { tab: t.alias, ref: args.ref });
    const action = name === "browser_click" ? "click" : name === "browser_type" ? "type" : "fill";
    const g = grade(action, t, v, d);
    if (g.error === "not_allowed" || g.error === "own_page") return refused(t, g);
    // 真滑鼠只在「頁面真的看得到」時送:視窗被蓋住、縮小、在背景時頁面是 hidden,Chromium 不送 mousedown(實測),點擊會無聲落空
    const onScreen = await pageVisible(t, v);
    let pos = null; try { pos = await v.page.center(b, onScreen); } catch (_) { pos = { error: "obscured" }; }
    if (g.ok && action === "click" && onScreen && pos.error && tvg.page(before) === "chart") pos = await v.page.reveal(b).catch(() => pos);
    const refuse = (g) => {
      if (g.error === "not_allowed" || g.error === "own_page") return refused(t, g);
      if (g.error === "sensitive_field") return ERR("sensitive_field", "passwords, one-time codes, card and ID numbers are typed by the user, not by you", { tab: t.alias, ref: args.ref });
      tally(t, v, g);
      needUser(t, g.kind, args.ref, d.name || d.label || "", pos && !pos.error ? pos.box : null, null, b, d);
      return ERR("needs_user", g.kind === "file" ? "uploads are done by the user" : "the user must press this themselves; tell them what you filled in and what to check, then browser_wait until=user_done", { kind: g.kind, tab: t.alias, ref: args.ref });
    };
    if (!g.ok) return refuse(g);
    const look = lastLook(t, v, hands, async () => {
      let x; try { x = await v.page.describe(b, action === "click" ? pos : null); } catch (_) { return ERR("stale_ref", MSG.stale_ref, { tab: t.alias }); }
      const g2 = grade(action, t, v, x); if (!g2.ok) return refuse(g2);
      if (action === "click") { const g3 = others(t, v, x); if (!g3.ok) return refuse(g3); }
      if (action !== "click" && userField(t, v, x)) return ERR("needs_user", UNSAVED_FIELD_MSG, { kind: "unsaved_input", tab: t.alias, ref: args.ref });
      if (saw === "hidden" && (await v.page.since(b, x).catch(() => null)) !== "same") return ERR("changed", MSG.changed, { tab: t.alias, ref: args.ref });
      return gate.sameFace(x, d) ? passed(b, x) : ERR("changed", MSG.changed, { tab: t.alias, ref: args.ref });
    });
    if (action !== "click" && userField(t, v, d)) return ERR("needs_user", UNSAVED_FIELD_MSG, { kind: "unsaved_input", tab: t.alias, ref: args.ref });
    // 打字不走座標(Input.insertText 打進焦點),量不到中心點不擋:Monaco / CodeMirror 的
    // 打字入口是 1px 隱藏 textarea,center() 對它一定 not_visible / obscured——只有點擊真的要座標
    if (pos.error && action === "click") return ERR(pos.error === "not_visible" ? "invalid_args" : "obscured", pos.error === "not_visible" ? "the element is not visible" : MSG.obscured, { tab: t.alias });
    if (pos.error) pos = null;
    if (pos && pos.direct && t.visible) pos.check = true;
    const label = String(args.ref);
    const reduced = o.reducedMotion ? o.reducedMotion() : false;
    const text = String(args.text == null ? "" : args.text).slice(0, 5000);
    // 展開在看的那一頁:游標真的滑過去(mouseMoved 路徑,在 agentInput 窗內,不算用戶接手)、到點才出點擊環;
    // 背景分頁沒有滑鼠可演,只把目標框位置交給畫面,由縮圖那層畫游標與點擊環
    // 密集判定(pace.js;canon 第 9 條):密集=瞬間模式(游標直接出現、不滑行、字一次填入、環只留靜止單幀)
    const pace = v.pace.arrive();
    v.marked = null;   // 接下來的目標框會換掉「由你按」那一個
    if (pace.cut) await v.page.run(IP.mark, ["settle"]).catch(() => {});
    const inst = pace.mode === "instant";
    const glide = !inst && onScreen && spend(t, 300) ? 260 : 0;
    if (pos) {
      await v.page.run(IP.mark, ["ref", { box: pos.box, label, tag: DEV_MARKS }, reduced]).catch(() => {});
      if (t.visible) await v.page.run(IP.mark, ["move", { x: pos.x, y: pos.y, ms: glide }, reduced]).catch(() => {});
    }
    emit("page_act", Object.assign({ id: t.id, kind: action === "click" ? "click" : "type", ref: label, text: action === "click" ? C.scrub(d.name || d.text, 80) : C.scrub(text, 80), box: pos ? pos.box : null }, viewSize(v)));
    if (!(await markAgent(t))) return ERR("internal", "could not arm the navigation guard; try again");
    { const gone = await stillMine(t, v); if (gone) return gone; }
    if (action === "click") {
      const c = await strike(t, v, (ready) => v.page.click(b, pos, glide, ready), look);
      v.pace.end();   // 點擊落地=結束(不含環的 0.45s;沒按下去也算收掉)
      if (c.error === "not_landed" || c.error === "cut") { await v.page.run(IP.mark, ["clear"]).catch(() => {}); bumpThumb(t); return notLanded(t, v, before, c.error === "cut" || !!c.miss, c.error === "cut" ? "cut" : c.into ? "into_frame" : null, d); }
      if (c.error) {
        // 沒按下去:這個動作不存在,守門與 agent 窗口立刻收掉——不然接下來 3 秒內用戶自己按的送出會被當成 agent 觸發而取消
        await standDown(v);
        if (!v.marked) await v.page.run(IP.mark, ["clear"]).catch(() => {});
        return c.error === "held" ? c.r : ERR("obscured", MSG.obscured, { tab: t.alias });
      }
      if (t.visible) await v.page.run(IP.mark, ["click", { x: pos.x, y: pos.y, instant: inst }, reduced]).catch(() => {});
    } else {
      // browser_type 40 字內逐字(給只認逐字輸入事件的欄位;reduced-motion 不影響它)。
      // 密集(瞬間模式)收成一次填入是拍板過的收斂:連續操作時逐字本身就是「畫面一直在動」;
      // 長文字(貼 code)一律一次 insertText 進——逐鍵幾千字打不完,Monaco 一類編輯器也收 insertText。
      // browser_fill 只在展開在看、40 字內、還有多等額度時逐字(35ms/字),其餘一次填入
      const perChar = !inst && text.length <= 40 && (action === "type" || spend(t, text.length * 35));   // 瞬間模式:字一次填入
      { const no = await look(null); if (!no.go) { v.pace.end(); await standDown(v); if (!v.marked) await v.page.run(IP.mark, ["clear"]).catch(() => {}); return no; } }
      expect(v, 0, 1);   // 編輯器先送一次全選
      const f = await agentInput(v, () => v.page.fill(b, text, d, { clear: action === "fill", perChar, delay: 35 }));
      v.pace.end();   // 填完=結束
      if (f.error) return ERR(f.error, f.message, { tab: t.alias });
    }
    bumpThumb(t);
    return afterAction(t, v, before, null, false, d);
  }
  /** agent 自己送的輸入在送出期間與之後 600ms 不算用戶接手(CDP 的輸入也會觸發 input-event,而且可能晚到);
      頁內的 watchEdits 同一個窗口內也不記(不然 agent 自己填的欄位會被當成用戶改過的)。 */
  async function agentInput(v, fn) {
    v.agentInputting = true;
    // 守門與 agent 窗口從動作做完起算:機器忙時游標滑過去就可能超過 AGENT_WINDOW_MS,按下去時守門已經收了
    const keep = () => { if (agentActive(v.wc.id)) { agentUntil.set(v.wc.id, Date.now() + AGENT_WINDOW_MS); v.page.guardFor(AGENT_WINDOW_MS); } };
    const beat = setInterval(keep, 500); keep();
    await v.page.run(IP.agentInput, [true]).catch(() => {});
    try { return await fn(); } finally { clearInterval(beat); keep(); v.agentInputting = false; v.agentInputAt = Date.now(); v.page.run(IP.agentInput, [false]).catch(() => {}); }
  }
  async function pageVisible(t, v) {
    if (!t.visible) return false;
    // visibilityState 是 visible 也可能好幾秒不出一格畫面(實測遇過,原因沒查到底):那時真滑鼠一樣進不去。等得到一格畫面才算
    try { return (await v.page.run(function (ms) { return document.visibilityState !== "visible" ? "hidden" : new Promise((r) => { requestAnimationFrame(() => r("visible")); setTimeout(() => r("no_frame"), ms); }); }, [1000])) === "visible"; } catch (_) { return false; }
  }
  async function waitNav(v) { await sleep(300); const end = Date.now() + 8000; while (Date.now() < end && v.wc.isLoading()) await sleep(200); }

  async function call(name, args, ctx) {
    // 經 MCP 進來的已經在 acquire 拿過租約(mcp.js 在計時之前叫)
    if (!cur || !ctx.live() || (ctx.turnId !== undefined && cur.turnKey !== ctx.turnId)) return ERR("browser_off", "this turn has ended");
    if (!prefs.enabled) return ERR("browser_off", MSG.browser_off);
    firstUse();
    if (name === "browser_search") return doSearch(args, ctx);
    if (name === "browser_open") {
      if (searchUrl(args.url)) return ERR("invalid_args", "use browser_search for web searches");
      if (args.tab) {
        const x = tabFor(args.tab); if (x.e) return x.e;
        if (own(x.t)) return refused(x.t, { error: "own_page" });
        const a = agentNo(String(args.url || ""), x.t);
        if (a && a.reason === "social_action") countGate(String(args.url));
        if (a) return ERR("blocked_policy", blockedMsg(a.reason), { reason: a.reason, host: a.host, like: a.like });
        let host = ""; try { host = policy.registrable(new URL(String(args.url)).hostname); } catch (_) { return ERR("invalid_args", "url must be an absolute http(s) URL"); }
        if (await unsaved(x.v)) return ERR("needs_user", UNSAVED_MSG, { kind: "unsaved_input", tab: x.t.alias });
        const gone = recheck(x.t, x.v); if (gone) return gone;
        const w = tabs.chargePage(host); if (w) return ERR(w.error, "too many pages opened; slow down", { retry_in_s: w.retry_in_s });   // 稽核 S6:在既有分頁導覽也扣開頁速率
        x.t.status = "loading"; x.v.wc.loadURL(String(args.url)).catch(() => {});
        return R({ ok: true, tab: x.t.alias, url: C.scrub(args.url, 2000), status: "loading" });
      }
      const r = openUrl(args.url, "agent");
      await primedOf(r.tab);   // 空文件那 ~40ms 過了才回:回來之後的第一個工具看到的是真網址
      if (r.error === "invalid_args") return ERR("invalid_args", "url must be an absolute http(s) URL");
      if (r.error) return ERR(r.error, "too many pages opened; slow down", { retry_in_s: r.retry_in_s });
      if (r.blocked) return ERR("blocked_policy", blockedMsg(r.blocked.reason), { tab: r.tab && r.tab.alias, reason: r.blocked.reason, host: r.blocked.host, like: r.blocked.like });
      return R({ ok: true, tab: r.tab.alias, url: C.scrub(r.tab.url, 2000), status: r.tab.status === "queued" ? "queued" : "loading" });
    }
    if (name === "browser_open_many") {
      const urls = Array.isArray(args.urls) ? args.urls.slice(0, 8) : [];
      if (!urls.length) return ERR("invalid_args", "urls must be a non-empty array (max 8)");
      if (urls.some(searchUrl)) return ERR("invalid_args", "use browser_search for web searches");
      const out = [];
      for (const u of urls) {
        const r = openUrl(u, "agent");
        await primedOf(r.tab);
        if (r.error) out.push({ url: C.scrub(u, 2000), status: "blocked", error: r.error, retry_in_s: r.retry_in_s });
        else if (r.blocked) out.push({ tab: r.tab && r.tab.alias, url: C.scrub(u, 2000), status: "blocked", error: "blocked_policy", reason: r.blocked.reason });
        else out.push({ tab: r.tab.alias, url: C.scrub(r.tab.url, 2000), status: r.tab.status === "queued" ? "queued" : "loading" });
      }
      return R({ ok: true, tabs: out });
    }
    if (name === "browser_wait") return doWait(args);
    if (name === "browser_tabs") { const list = tabs.reachable().filter(inView).map(tabInfo); return R({ ok: true, tabs: list, queued: tabs.queued(), note: list.some((x) => x.from_previous_turn) ? TABS_NOTE : undefined }); }
    if (name === "browser_close") { const t = tabs.byAlias(args.tab); if (!t) return ERR("not_found", MSG.not_found); if (own(t)) return refused(t, { error: "own_page" }); if (verifying(t)) return ERR("needs_user_verification", MSG.needs_user_verification, { tab: t.alias }); if (t.userControl) return ERR("user_in_control", MSG.user_in_control, { tab: t.alias }); tabs.close(t.id); emit("page_closed", { id: t.id }); return R({ ok: true }); }
    const x = tabFor(args.tab); if (x.e) return x.e;
    const { t, v } = x;
    if (own(t) && name === "browser_capture") return refused(t, { error: "own_page" });
    if (["browser_snapshot", "browser_get", "browser_screenshot", "browser_capture"].includes(name)) { const no = (await pageNo(t, v)) || recheck(t, v); if (no) return no; }
    const late = async () => (own(t) || tvg.page(pageUrl(t, v)) === "chart" ? await pageNo(t, v) : null) || recheck(t, v);   // 拿到之後、交出去之前再問一次
    if (name === "browser_snapshot") {
      emit("page_act", { id: t.id, kind: "snapshot" });
      const s = await v.page.snapshot({ scope: args.scope, interactive_only: !!args.interactive_only }, gate.sensitiveField);
      if (s.error) return ERR(s.error, MSG[s.error], { tab: t.alias });
      if (tvg.page(pageUrl(t, v)) === "chart" && !args.scope) {
        const rows = await v.page.named("(" + IP.treeEyes.toString() + ")()", IP.treeEye, s.seen).catch(() => []);
        if (rows.length) { s.text += "\nOn the chart, by name (click to hide or show):\n" + rows.join("\n"); s.refs += rows.length; }
      }
      { const gone = await late(); if (gone) return gone; }
      heard(t, s.text); v.page.tell(s.seen);
      return R(C.envelope(urlOf(t, v), v.wc.getTitle(), s.text, { tab: t.alias, refs: s.refs, truncated: s.truncated }));
    }
    if (name === "browser_read") return doRead(t, v, args);
    if (name === "browser_get") {
      const what = args.what;
      if (what === "url") return R(C.envelope(urlOf(t, v), v.wc.getTitle(), urlOf(t, v), { tab: t.alias }));
      if (what === "title") return R(C.envelope(urlOf(t, v), v.wc.getTitle(), v.wc.getTitle(), { tab: t.alias }));
      let val = "";
      if (!args.ref) { if (what !== "text") return ERR("invalid_args", "ref is required"); val = await v.page.run(function () { return String(document.body ? document.body.innerText : "").slice(0, 12000); }); }
      else {
        const b = v.page.node(args.ref); if (b === null) return ERR("stale_ref", MSG.stale_ref, { tab: t.alias });
        const d = await v.page.describe(b).catch(() => null); if (!d) return ERR("stale_ref", MSG.stale_ref, { tab: t.alias });
        if (what === "value" && gate.sensitiveField(d)) val = "";
        else if (what === "attr" && /^(value)$/i.test(String(args.name || "")) && gate.sensitiveField(d)) val = "";
        else val = await v.page.callOn(b, function (w, n) { if (w === "text") return String(this.innerText || this.textContent || "").slice(0, 12000); if (w === "value") return String(this.value == null ? "" : this.value).slice(0, 12000); return String(this.getAttribute(String(n)) || "").slice(0, 12000); }, [what, String(args.name || "")]);
      }
      { const gone = await late(); if (gone) return gone; }
      heard(t, val);
      const n = tabs.readBudget(String(val).length); if (String(val).length && !n) return ERR("budget_exhausted", "read budget used up");
      return R(C.envelope(urlOf(t, v), v.wc.getTitle(), String(val).slice(0, n), { tab: t.alias }));
    }
    if (name === "browser_screenshot") {
      if (cur.noImage) return ERR("no_image", MSG.no_image, { tab: t.alias });
      const fine = own(t) || tvg.page(pageUrl(t, v)) === "chart", cap = fine ? TV_SHOT_MAX : 1280;
      const got = await withMask(v, async () => {
        let d = fine && !args.annotate ? await tvPicture(v).catch(() => null) : await v.page.screenshot(!!args.annotate);
        if (!d) { try { const img = await within(v.wc.capturePage(undefined, { stayHidden: true }), 5000); if (!img.isEmpty()) d = img.toPNG().toString("base64"); } catch (_) { /* 拍不到 */ } }
        return { d };
      }, fine);
      { const gone = await late(); if (gone) return gone; }
      if (!got) return ERR("sensitive_field", "a password / card / code field on this page has a value that could not be hidden, so no screenshot was taken; use browser_snapshot or browser_read", { tab: t.alias });
      let data = got.d;
      if (!data) return ERR("screenshot_failed", "could not capture this tab right now; use browser_snapshot or browser_read instead", { tab: t.alias });
      try { const img = E.nativeImage.createFromBuffer(Buffer.from(data, "base64")); const s = img.getSize(); if (Math.max(s.width, s.height) > cap) data = (s.width >= s.height ? img.resize({ width: cap }) : img.resize({ height: cap })).toPNG().toString("base64"); } catch (_) { /* 原圖 */ }
      const meta = C.envelope(urlOf(t, v), v.wc.getTitle(), "", { tab: t.alias });
      return { content: [{ type: "text", text: JSON.stringify(meta) }, { type: "image", mimeType: "image/png", data }], isError: false };
    }
    if (name === "browser_capture") return doCapture(t, v, args);
    if (["browser_click", "browser_fill", "browser_type", "browser_press", "browser_scroll", "browser_back"].includes(name)) return doAct(name, t, v, args);
    return ERR("invalid_args", "unknown tool");
  }

  const IDEA_MSG = { browser_off: "this turn has ended", invalid_args: "give idea, name, and exactly one of url, library_id or tab",
    source_unread: "that source was not read in this turn. tab: only the page the user has open beside the conversation, after you looked at it in this turn (snapshot, read or screenshot). any other page: browser_read it, then pass its source_url as url (list pages are refused). library_id: one from this turn's list. Fix that and call once more; refused again → leave this idea unsaved and write the reply",
    idea_limit: "no more ideas can be saved in this turn (or from this source); write the reply", save_failed: "could not be saved; do not retry, write the reply" };
  /* 不碰瀏覽器就回得了的:存點子、這一輪勾的渠道用不到的工具。在拿租約與長出瀏覽卡之前就分出去(mcp.js noLease) */
  const turnOf = (ctx) => (ctx && ctx.turnId !== undefined ? ctx.turnId : cur ? cur.turnKey : null);
  const noLease = (name, key) => name === "idea_save" || IT.toolOff(ideaTurns.find(key), name);
  function direct(name, args, ctx) {
    if (name !== "idea_save") return ERR("blocked_policy", blockedMsg(IT.NOT_PICKED), { reason: IT.NOT_PICKED });
    const e = ctx.live() ? ideaTurns.save(turnOf(ctx), args) : "browser_off";
    return e ? ERR(e, IDEA_MSG[e]) : R({ ok: true });
  }
  async function counted(name, args, ctx) {
    if (noLease(name, turnOf(ctx))) return direct(name, args, ctx);
    const t = args && args.tab ? tabs.byAlias(args.tab) : null, site = own(t) ? siteOf(t) : "";
    const r = await call(name, args, ctx);
    if (own(t)) {
      const a = outcome(name, r); if (a) tell(t, a, site);
    }
    // 這一輪開始時開著的那一頁(agent 開的也算):看過就記交出去那一刻的網址,他之後換頁,存的還是看的那一頁
    if (t && (own(t) || (cur && cur.turnKey === turnOf(ctx) && cur.open === t.id)) && outcome(name, r) === "read") { try { ideaTurns.readTab(turnOf(ctx), t.alias, policy.citeUrl(JSON.parse(r.content[0].text).source_url)); } catch (_) { /* 沒有出處:不算讀過 */ } }
    return r;
  }

  /* 租約(0.1.37 對話分頁並行):瀏覽器只有一個,同時只給一輪用。每一輪開跑都照樣掛 MCP、各一顆 token(pend),
     **第一次呼叫瀏覽器工具時**才拿租約、這一輪結束才還——大部分回合不碰瀏覽器,開跑就佔會擋住別條。
     拿到租約那一刻才設 cur、開新一輪的分頁 scope、自動交還、看報告資料夾(以前在 beginTurn 做的那幾件)。
     別條拿著時原地等(FIFO),告訴主行程這一輪開始等、等完了(onWaiting:那個分頁的狀態列換字、換回;onWait:一輪只記第一次);等滿 LEASE_WAIT_MS 回 browser_busy。
     LEASE_WAIT_MS + 最長的工具上限(搜尋 SEARCH_HARD_MAX_MS)要短於引擎那端的 600 秒(mcpcode BROWSER_TOOL_TIMEOUT_MS) */
  const LEASE_WAIT_MS = o.leaseWaitMs || 240000;   // o.leaseWaitMs 只給測試縮短
  const pend = new Map();   // turnKey → { sessionId, turnKey, noUser, userSent, waitSaid, inputs }
  const leaseQ = [];        // [{ key, resolve, timer, connected }]
  let curReady = null, lastKey = 0;
  function activate(p) {
    pend.delete(p.turnKey);
    // seen / readText:外送檢查用(policy.exfilRisk)——這一輪開過的網域、讀過的字
    // noUser:這一輪是從雲端視角送出的(畫面上不是這台電腦的對話)→ 遇到驗證頁不問,直接走退路
    // noVerify:新增報告框送出的回合——人在,但看的是報告頁,不是瀏覽器(QA 0.1.59 R3-14:等驗證等了 3.5 分鐘、報告頁卡在寫作中)→ 遇到驗證頁同樣不問
    const c = cur = { sessionId: p.sessionId, turnKey: p.turnKey, used: false, captchas: 0, skipGoogle: false, verifyEnd: null, noUser: p.noUser, noVerify: p.noVerify, noImage: p.noImage, find: p.find, open: p.open, sources: [], seen: new Set(), readText: "" };
    tabs.newTurn(p.sessionId, p.share);
    for (const v of views.values()) v.pace.newTurn();   // 跨回合重置:每回合第一動作完整效果(canon 第 9 條)
    watchReports(c);
    // userSent:這一輪是用戶在這台電腦的聊天送出的(main.js send-message)。沒帶的、從雲端視角送的都不交還
    curReady = (p.userSent && !c.noUser ? autoHandback(c, p.inputs) : Promise.resolve()).catch(() => {});
    return curReady;
  }
  const BUSY_MSG = "the built-in browser is being used by another conversation on this computer and did not free up in time. Do not call it again right away";
  // 同一輪可能有兩支工具一起等:第一支開始等、最後一支等完才講。只給畫面換字用
  function waiting(p, d) {
    const was = p.waits || 0; p.waits = was + d;
    if (!was === !p.waits || !o.onWaiting) return;
    try { o.onWaiting(p.sessionId, p.waits > 0); } catch (_) { /* 主行程那邊壞掉不擋等待 */ }
  }
  /* 回 null = 這一輪拿著租約了;回一個工具結果 = 拿不到(這一輪已結束、等太久) */
  async function acquire(key, ctx) {
    if (cur && cur.turnKey === key) { if (curReady) await curReady; return null; }
    const p = pend.get(key);
    if (!p) return ERR("browser_off", "this turn has ended");
    if (!cur && !leaseQ.length) { await activate(p); return null; }
    if (!p.waitSaid) { p.waitSaid = true; if (o.onWait) { try { o.onWait(p.sessionId); } catch (_) { /* 主行程那邊壞掉不擋等待 */ } } }
    waiting(p, 1);
    const got = await new Promise((resolve) => {
      const w = { key, resolve, connected: ctx && ctx.connected ? ctx.connected : () => true,
        timer: setTimeout(() => { const i = leaseQ.indexOf(w); if (i >= 0) leaseQ.splice(i, 1); resolve("busy"); }, LEASE_WAIT_MS) };
      leaseQ.push(w);
    });
    waiting(p, -1);
    if (got === "busy") { if (o.onBusy) { try { o.onBusy(p.sessionId); } catch (_) { /* 同上 */ } } return ERR("browser_busy", BUSY_MSG); }
    if (got !== "ok") return ERR("browser_off", "this turn has ended");
    if (curReady) await curReady;
    return null;
  }
  /* 租約空出來:依序找下一個還在等、那一輪也還在的,把同一輪排著的呼叫一起放行 */
  function grantNext() {
    while (!cur && leaseQ.length) {
      const w = leaseQ.shift(); clearTimeout(w.timer);
      const p = pend.get(w.key);
      if (!p || !w.connected()) { w.resolve("off"); continue; }
      activate(p);
      for (let i = leaseQ.length - 1; i >= 0; i--) if (leaseQ[i].key === w.key) { const x = leaseQ.splice(i, 1)[0]; clearTimeout(x.timer); x.resolve("ok"); }
      w.resolve("ok");
    }
  }
  function dropTurnWaits(key) {
    for (let i = leaseQ.length - 1; i >= 0; i--) if (leaseQ[i].key === key) { const x = leaseQ.splice(i, 1)[0]; clearTimeout(x.timer); x.resolve("off"); }
  }

  /* 「匯整成報告」只在這一輪真的有報告寫進 workspace/reports/ 時才顯示(canon 設計系統 第 1 條):
     看的是檔案系統事件,不是猜 agent 在做什麼。一輪只發一次。 */
  let reportWatch = null;
  function watchReports(c) {
    if (!o.reportsDir) return;
    try { require("fs").mkdirSync(o.reportsDir, { recursive: true }); } catch (_) { return; }
    try {
      reportWatch = require("fs").watch(o.reportsDir, (_ev, name) => {
        if (cur !== c || c.reported || !/^[A-Za-z0-9_-]{1,64}\.json$/.test(String(name || ""))) return;
        c.reported = true; emit("report_write", {});
      });
      reportWatch.on("error", () => { /* 目錄被刪:這一輪就不顯示 */ });
    } catch (_) { reportWatch = null; }
  }

  /* favicon(canon 第 2、8 條:字母格 / favicon)。Electron 不會自己下載 favicon(實測:頁面宣告了 icon,伺服器 0 次請求),
     所以要畫就得替這個網站發一次請求——跟一般瀏覽器載入頁面時抓 favicon 是同一件事:同一個 partition(同 cookie / 快取)、
     每個網站這次啟動只抓一次、先用快取。FAVICON_FETCH = false 就只畫字母格。
     favicon 是不可信內容:只收 image/*、≤64KB、轉成 data URL(renderer 不拿遠端網址當 <img src>),存進快照目錄(0600、跟快照一起清)。 */
  const FAVICON_FETCH = true, FAVICON_MAX = 64 * 1024;
  const favCache = new Map(), favPending = new Map(), favTried = new Map();
  const FAV_MIME = /^image\/(png|x-icon|vnd\.microsoft\.icon|jpeg|gif|webp|svg\+xml|avif|bmp)$/i;
  async function fetchFavicon(t, v, favs) {
    let host; try { host = new URL(pageUrl(t, v)).host; } catch (_) { return; }
    const known = favCache.get(host);
    if (known) { emit("page_favicon", { id: t.id, dataURI: known.data, plate: known.plate }); return; }
    if (!FAVICON_FETCH || favPending.has(host) || favTried.get(host) >= 2) return;
    favPending.set(host, true);
    // 頁面自己宣告的 <link rel=icon> 優先(讀 DOM,不發請求);Electron 給的候選常只有預設的 /favicon.ico
    // app 只有暗色主題:網站宣告了暗色版(media="(prefers-color-scheme: dark)")就排第一
    let declared = []; try { declared = await v.page.run(function () { return Array.from(document.querySelectorAll('link[rel~="icon" i], link[rel="shortcut icon" i], link[rel="apple-touch-icon" i]')).map((l) => ({ href: l.href, dark: /prefers-color-scheme\s*:\s*dark/i.test(l.media || "") })).slice(0, 8); }); } catch (_) { /* 讀不到就用候選 */ }
    declared = (declared || []).sort((a, b) => (b.dark ? 1 : 0) - (a.dark ? 1 : 0)).map((d) => d.href);
    // 稽核 R8:只抓跟頁面同一個可註冊網域的 icon(頁面可以在 <link> 寫任何第三方網址——不能讓網頁指使 app 替用戶打別人);agent 不能去的網址也不抓
    const pageReg = policy.registrable(new URL(pageUrl(t, v)).hostname);
    const sameSite = (f) => { try { const u = new URL(f); return policy.registrable(u.hostname) === pageReg; } catch (_) { return false; } };
    const cands = [...new Set((declared || []).concat(favs || []))].filter((f) => /^https?:\/\//i.test(String(f)) && sameSite(f) && !policy.network(f, "sub") && !policy.agent(f));
    try {
      for (const url of cands) {
        if ((favTried.get(host) || 0) >= 2) break;   // 每個網站最多試兩個網址
        favTried.set(host, (favTried.get(host) || 0) + 1);
        const data = await fetchIcon(url);
        if (!data) continue;
        const got = { data, plate: needsPlate(data) };
        favCache.set(host, got);
        if (cur) snaps.saveFavicon(cur.sessionId, host, got.data, got.plate);
        emit("page_favicon", { id: t.id, dataURI: got.data, plate: got.plate });
        return;
      }
    } finally { favPending.delete(host); }
  }
  /* 深色 favicon 在暗底上看不見:算不透明像素的平均亮度,對暗底(--color-darkCard #1a2328)對比 <3:1 才墊淺底。
     解不開的格式(svg、部分 ico)不墊。 */
  /** PNG / JPEG 標頭裡的寬高(不解碼);讀不到回 null */
  function imageSize(buf) {
    if (buf.length >= 24 && buf.readUInt32BE(0) === 0x89504e47) return { w: buf.readUInt32BE(16), h: buf.readUInt32BE(20) };
    if (buf.length >= 4 && buf[0] === 0xff && buf[1] === 0xd8) {
      for (let i = 2; i + 9 < buf.length;) {
        if (buf[i] !== 0xff) return null;
        const m = buf[i + 1], len = buf.readUInt16BE(i + 2);
        if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) return { h: buf.readUInt16BE(i + 5), w: buf.readUInt16BE(i + 7) };
        i += 2 + len;
      }
    }
    return null;
  }
  function needsPlate(dataURI) {
    try {
      // 先讀標頭尺寸:超過 256×256 就不解碼(小小的 64KB 也能宣告成解碼後吃掉大量記憶體的圖)
      const raw = Buffer.from(String(dataURI).split(",")[1] || "", "base64"), dim = imageSize(raw);
      if (!dim || dim.w > 256 || dim.h > 256 || !dim.w || !dim.h) return false;
      const img = E.nativeImage.createFromDataURL(dataURI); if (img.isEmpty()) return false;
      const bm = img.resize({ width: 16, height: 16 }).toBitmap();   // BGRA
      let sum = 0, n = 0;
      const lin = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
      for (let i = 0; i + 3 < bm.length; i += 4) { if (bm[i + 3] < 128) continue; sum += 0.2126 * lin(bm[i + 2]) + 0.7152 * lin(bm[i + 1]) + 0.0722 * lin(bm[i]); n++; }
      if (!n) return false;
      const bg = 0.2126 * lin(0x1a) + 0.7152 * lin(0x23) + 0.0722 * lin(0x28);
      return (sum / n + 0.05) / (bg + 0.05) < 3;
    } catch (_) { return false; }
  }
  /* 不帶 cookie、不跟轉址(轉到哪裡都不管,直接放棄)、5 秒逾時真的中止、邊讀邊數,超過 64KB 立刻中止 */
  async function fetchIcon(url) {
    const ac = new AbortController(), timer = setTimeout(() => ac.abort(), 5000);
    try {
      const res = await session().fetch(url, { cache: "force-cache", credentials: "omit", redirect: "manual", signal: ac.signal });
      const mime = String(res.headers.get("content-type") || "").split(";")[0].trim();
      const len = Number(res.headers.get("content-length") || 0);
      if (res.status !== 200 || !FAV_MIME.test(mime) || len > FAVICON_MAX || !res.body) { ac.abort(); return null; }
      const reader = res.body.getReader(), parts = []; let size = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.length;
        if (size > FAVICON_MAX) { ac.abort(); return null; }
        parts.push(Buffer.from(value));
      }
      const buf = Buffer.concat(parts);
      if (!buf.length) return null;
      return "data:" + mime.toLowerCase() + ";base64," + buf.toString("base64");
    } catch (_) { return null; } finally { clearTimeout(timer); }   // 拿不到就畫字母格
  }

  // 「送進 TradingView」的診斷 log:一次結果一行 JSON;超過 256KB 換檔(留一份 .1)。寫不進去就算了
  const pineLog = (entry) => jsonLog(o.pineLog, entry);
  function jsonLog(file, entry) {
    if (!file) return;
    const fs = require("fs");
    try {
      fs.mkdirSync(require("path").dirname(file), { recursive: true });
      try { if (fs.statSync(file).size > 256 * 1024) fs.renameSync(file, file + ".1"); } catch (_) { /* 還沒有檔 */ }
      fs.appendFileSync(file, JSON.stringify(entry) + "\n", { mode: 0o600 });
    } catch (_) { /* 唯讀磁碟、沒權限 */ }
  }
  /* 「送進 TradingView」(pine.js):外殼自己的確定性流程,不經 agent 工具、不佔 agent 的 alias 與速率。
     分頁是 user 分頁;動手前照樣開導覽守門(動作後 3 秒內的文件層送出一律取消),交接時收掉——
     之後用戶自己按的送出與登入子視窗才不會被當成程式觸發 */
  const pineLayout = {
    width: (t, v) => { try { return t.visible && expanded === t.id ? v.view.getBounds().width : 0; } catch (_) { return 0; } },
    widen: async (t, v, w) => { v.wide = w; const ok = await wideEmulate(v); if (!ok) v.wide = 0; return ok; },
    narrow: async (t, v) => { v.wide = 0; if (t.visible) unEmulate(v); else parkEmulate(v); await sleep(150); },
  };
  const pine = require("./pine").createPine({
    open: (url) => openUrl(url, "user"), tab: (id) => tabs.get(id), view: (id) => views.get(id) || null,
    waitLoaded, visible: pageVisible, input: (v, fn, t, look) => (look ? strike(t, v, fn, look) : agentInput(v, fn)), arm: markAgent,
    disarm: (t) => { const v = views.get(t.id); return v ? standDown(v) : null; },
    emit, sensitive: gate.sensitiveField, enabled: () => !!prefs.enabled, lang: () => o.uiLang(), reduced: () => (o.reducedMotion ? o.reducedMotion() : false), sleep,
    log: pineLog,
    width: (t, v) => pineLayout.width(t, v), widen: (t, v, w) => pineLayout.widen(t, v, w), narrow: (t, v) => pineLayout.narrow(t, v),
  });

  const tvSignedIn = async () => (await session().cookies.get({ url: TV_CHART, name: TV_LOGIN })).length > 0;
  const hub = require("./hub").createHub({
    open: (url) => openUrl(url, "user"), go: (_t, v, url) => { try { v.wc.loadURL(url).catch(() => {}); } catch (_) { /* 已關 */ } },
    tab: (id) => tabs.get(id), view: (id) => views.get(id) || null, url: (t, v) => pageUrl(t, v), allowed: (url) => !policy.network(url, "main"),
    at: (url) => { const t = tabs.all().find((x) => x.url === url && views.has(x.id) && x.status !== "blocked" && x.status !== "failed"); return t ? { t, v: views.get(t.id) } : null; },
    busy: () => pine.busy(), enabled: () => !!prefs.enabled, emit,
  });
  const tv = require("./tv").createTv({
    open: (url) => openUrl(url, "user"), go: (_t, v, url) => { try { v.wc.loadURL(url).catch(() => {}); } catch (_) { /* 已關 */ } },
    tab: (id) => tabs.get(id), view: (id) => views.get(id) || null, url: (t, v) => pageUrl(t, v),
    busy: () => pine.busy(), enabled: () => o.tvDraw === true && !!prefs.enabled, emit, sleep, log: o.tvLog ? (x) => jsonLog(o.tvLog, x) : null,
    signed: tvSignedIn,
    touched: (v) => (v.touches || 0) > 0,
  });
  /* 那一格現在看得到的畫面,PNG、base64。先走 CDP:有浮層壓著時那一格停在視窗外(bounds away),capturePage 會回空圖。
     不帶 clip、不放大:那兩樣會動到頁面的 viewport,用戶會看到圖閃一下。長邊超過 TV_SHOT_MAX 才縮(模型端也會縮到差不多) */
  async function tvPicture(v) {
    let img = null;
    try { const r = await within(v.wc.debugger.sendCommand("Page.captureScreenshot", { format: "png" }), 3000); if (r && r.data) img = E.nativeImage.createFromBuffer(Buffer.from(r.data, "base64")); } catch (_) { /* 退 capturePage */ }
    if (!img || img.isEmpty()) img = await within(v.wc.capturePage(undefined, { stayHidden: true }), 3000);
    if (!img || img.isEmpty()) return null;
    const { width: w, height: h } = img.getSize(), k = TV_SHOT_MAX / Math.max(w, h);
    if (k < 1) img = img.resize({ width: Math.round(w * k), height: Math.round(h * k), quality: "best" });
    return img.toPNG().toString("base64");
  }

  /* 拿著租約的那一輪收尾:記下這一輪的分頁與來源(重開 app 時重建聊天區塊)、發 turn_sources */
  function endLeaseTurn(c) {
    try { sweepCites(o.reportsDir, c.cites); } catch (_) { /* 清不掉:留著,不擋回合收尾 */ }
    if (!c.used) return;
    if (c.acted && !c.stopped) { const at = tabs.get(c.acted), av = at && views.get(at.id); if (av) tidy(at, av, true).catch(() => {}); }
    const favOf = (u) => { try { return favCache.get(new URL(u).host) || null; } catch (_) { return null; } };
    // 這一輪開的(關掉的只留讀過的),加上前面回合留下來、這一輪讀過的分頁(稽核 P2-7:只記這一輪開的,重開 app 時那一輪的格子是空的、
    // 整頁快照也不升級)。前面回合的分頁這一輪只操作沒讀:不進格子,跟即時的瀏覽卡一樣
    const readNow = (t) => t.readTurn === c.turnKey;
    const rows = tabs.inTurn().filter((t) => (t.turn === tabs.turn() && t.status !== "closed" && t.reason !== IT.NOT_PICKED) || readNow(t)).map((t) => ({ id: t.id, url: C.scrub(own(t) ? policy.citeUrl(t.url) : t.url, 2000), title: C.scrub(t.title, 300), status: t.status === "blocked" && t.reason !== IT.NOT_PICKED ? "blocked" : t.status === "failed" ? "failed" : readNow(t) ? "done" : "open", snapshot_id: t.snapshotId || null, search: !!t.isSearch }));
    const sources = c.sources.slice();
    // ts = agent 第一次用瀏覽器的時間,不是回合開始:回合開始比 runtime 寫進逐字稿的那句用戶訊息早,
    // 重開對話時區塊會排到那句的上面
    snaps.logTurn(c.sessionId, { ts: (c.usedAt || c.turnKey) / 1000, end: Date.now() / 1000, tabs: rows, sources });
    const withFav = (a) => a.map((r) => { const f = favOf(r.url); return Object.assign({}, r, { fav: f ? f.data : null, plate: !!(f && f.plate) }); });
    emit("turn_sources", { session_id: c.sessionId, sources: withFav(sources), tabs: withFav(rows) });
    for (const t of tabs.reachable()) { if (t.need && !t.userDone) { t.need = null; emit("need_clear", { id: t.id }); } }
    // 驗證頁那一格:回合結束就沒有 agent 在等它了,「你在操作／交還 agent」收掉(e2e 0.1.8 #198)。頁面留著,用戶照樣可以繼續按;
    // 那一格仍然是驗證頁(t.verify 不清),agent 的工具照樣碰不到
    for (const t of tabs.reachable()) { if (t.verify && t.userControl) { t.userControl = false; emit("handback", { id: t.id, auto: true }); } }
    // 快照圖升級成整頁版(beyond-viewport 只在這裡做:一輪一次;操作中存的是視口版,見 captureSnapshotImage)
    (async () => {
      for (const r of rows) {
        if (!r.snapshot_id) continue;
        const v = views.get(r.id); if (!v || !shootable(tabs.get(r.id))) continue;   // 讀過之後被用戶接手的頁:快照留著 agent 讀的那一版,不再拍
        if (tvg.page(pageUrl(tabs.get(r.id), v)) === "chart" && (await broker(v, 0)) !== "free") continue;
        const image = await withMask(v, () => captureSnapshotImage(v, true), true);
        if (image) snaps.updateImage(c.sessionId, r.snapshot_id, image);
        if (expanded !== r.id) parkEmulate(v);   // 整頁擷取的 unEmulate 也清掉 park override,補回去(不然頁面回到 0 寬行動版)
      }
    })().catch(() => {});
  }

  // ── 對外 ──
  return {
    PARTITION,
    tvOpen: () => { win = o.getWin() || win; return tv.open(); },
    /** 圖表網站在這個瀏覽器登入過沒有;問不到當有 */
    tvSigned: async () => { try { return await tvSignedIn(); } catch (_) { return true; } },
    /** 靈感捕捉的 TradingView 格、網頁格(key),與點來源開的那一格(hub.js) */
    hubOpen: (key) => { win = o.getWin() || win; return hub.home(key); },
    sourceOpen: (url, http) => { win = o.getWin() || win; return hub.source(url, http); },
    pineInstall: (job) => { win = o.getWin() || win; return pine.install(job); },
    enabled: () => !!prefs.enabled,
    /** 中欄現在是不是一張 agent 看得了的圖表(輸入框的提示字用):跟送出那一刻同一套判斷,接著券商、還沒載到說得出來的都不算 */
    async chartOpen(sessionId) {
      const p = openPage(sessionId, { userSent: true });
      return !!p && p.chart === true && (await broker(views.get(p.id), 0)) === "free";
    },
    /** 回合開始:設定開著才回 { url, token };主行程把它寫進單次設定檔 / Codex 環境。 */
    async beginTurn(w, sessionId, opts) {
      if (!prefs.enabled) return null;
      win = w || win;
      if (!mcp) { mcp = createMcpServer({ tools: TOOLS, call: counted, acquire, noLease, instructions: INSTRUCTIONS, version: o.version, maxMs: (name) => (name === "browser_search" ? SEARCH_HARD_MAX_MS : 0) }); await mcp.start(); }
      // turnKey 也是這一輪的開始時間(logTurn 的 ts 退路):兩輪同一毫秒開跑時往後推一毫秒,不撞號
      const turnKey = lastKey = Math.max(Date.now(), lastKey + 1);
      for (const v of views.values()) if (v.marked) unmark(v);   // 上一輪留下的「由你按」
      const find = (opts && opts.find) || null, ideas = ideaTurns.begin(turnKey, find, opts && opts.libIds);
      const page = openPage(sessionId, opts);   // 送出那一刻開著的那一頁:這一輪只認它,之後換頁不跟
      // 租約不在這裡拿(見 acquire):這裡只記下這一輪,第一次呼叫瀏覽器工具時才變成 cur
      pend.set(turnKey, { sessionId, turnKey, noUser: !!(opts && opts.noUser), noVerify: !!(opts && opts.noVerify), noImage: !!(opts && opts.noImage), find, userSent: !!(opts && opts.userSent === true), share: page && page.own ? page.id : null, open: page && !page.blocked ? page.id : null, waitSaid: false,
        inputs: new Map([...views].map(([id, v]) => [id, v.userInputs || 0])) });   // 送出當下的輸入計數(autoHandback 比對)
      return { url: mcp.url(), token: mcp.beginTurn(turnKey), key: turnKey, ideas, page: page && (page.blocked ? { blocked: true, why: page.why } : { tab: page.tab, host: page.host, chart: page.chart }) };
    },
    /** 回合結束(key = beginTurn 回的那一輪):作廢那一輪的 token;拿著租約的那一輪另外記下分頁與來源(endLeaseTurn)、
        還租約、交給下一個在等的。沒帶 key 不做事 */
    endTurn(key) {
      if (key === undefined || key === null) return;
      if (mcp) mcp.endTurn(key);
      ideaTurns.end(key);
      pend.delete(key); dropTurnWaits(key);
      const k = key;
      if (!cur || cur.turnKey !== k) return;
      if (reportWatch) { try { reportWatch.close(); } catch (_) { /* 已關 */ } reportWatch = null; }
      const c = cur; cur = null; curReady = null;
      try { endLeaseTurn(c); } finally { grantNext(); }
    },
    active: () => !!cur,
    // ── renderer 的 IPC(main.js 用 fromOurPage 的 handle() 註冊)──
    expand(id, bounds) {
      const t = tabs.get(String(id || "")); if (!t) return { error: "NOT_FOUND" };
      if (expanded && expanded !== t.id) { const pv = views.get(expanded); if (pv) park(pv, 0); }
      tabs.setVisible(t.id, true); expanded = t.id;
      const v = views.get(t.id);
      if (!v) return { id: t.id, live: false, by: t.by, tv: tv.owns(t.id), status: t.status, url: C.scrub(t.url, 2000), title: t.title, snapshot_id: t.snapshotId || null, reason: t.reason || null };
      this.bounds(bounds);
      return { id: t.id, live: true, by: t.by, tv: tv.owns(t.id), status: status(t), url: C.scrub(pageUrl(t, v), 2000), title: t.title, user: !!t.userControl, need: t.need ? { kind: t.need.kind, summary: C.scrub(t.need.summary, 300) } : null,
        refused: t.refused ? { url: C.scrub(t.refused.url, 2000), reason: t.refused.reason, host: C.scrub(t.refused.host, 200) } : null };
    },
    bounds(b) {
      if (!expanded) return;
      const v = views.get(expanded); if (!v) return;
      const ok = b && [b.x, b.y, b.width, b.height].every((n) => Number.isFinite(n)) && b.width > 40 && b.height > 40;
      if (!ok) { park(v, 0); return; }
      // 稽核 B2:renderer 量的是 CSS px,setBounds 要 DIP;主視窗被縮放(Cmd+=)時乘上縮放倍率
      let z = 1; try { const w = o.getWin(); z = (w && !w.isDestroyed() && w.webContents.getZoomFactor()) || 1; } catch (_) { /* 用 1 */ }
      const nb = { x: b.away === true ? PARK_X : Math.round(b.x * z), y: Math.round(b.y * z), width: Math.round(b.width * z), height: Math.round(b.height * z) };
      // 位置沒變就不動:setBounds 會打斷觸控板的捲動手勢(macOS 上捲到一半就停住),畫面每次重畫都送一次 bounds
      try { const cb = v.view.getBounds(); if (cb.x !== nb.x || cb.y !== nb.y || cb.width !== nb.width || cb.height !== nb.height) { v.view.setBounds(nb); unEmulate(v); } } catch (_) { /* 已關 */ }
    },
    collapse() { if (expanded) { const v = views.get(expanded); if (v) park(v, 0); } tabs.setVisible(null, false); expanded = null; },
    takeover, handback,
    userDone(id, choice) { const t = tabs.get(String(id || "")); if (!t) return;
      if (choice === "open") {   // 外送檢查的「仍要開啟」:這個網址放行一次
        if (!t.heldUrl) return;
        const url = t.heldUrl, v = views.get(t.id); t.heldUrl = null; t.userDone = "done"; emit("need_clear", { id: t.id });
        if (v) { t.allowOnce = url; t.status = "loading"; v.wc.loadURL(url).catch(() => {}); }
        return;
      }
      t.userDone = choice === "skip" ? "skip" : choice === "ddg" ? "ddg" : "done"; if (choice !== "done" && !own(t)) t.userControl = false; emit("need_clear", { id: t.id }); const v = views.get(t.id); if (v) unmark(v); },
    navigate(id, url) {
      const t = tabs.get(String(id || "")); if (!t) return { error: "NOT_FOUND" };
      let u; try { u = new URL(/^[a-z][a-z0-9+.-]*:/i.test(String(url)) ? String(url) : "https://" + String(url)); } catch (_) { return { error: "BAD_URL" }; }
      const bad = policy.network(u.href, "main"); if (bad) return { error: "BLOCKED", reason: bad.reason };
      const v = views.get(t.id); if (!v) return { error: "NOT_LIVE" };
      takeover(t.id); t.status = "loading"; v.wc.loadURL(u.href).catch(() => {});
      return { ok: true };
    },
    /** 重新載入;被收成快照的分頁照名額重開(同一個 id);失敗的分頁開一個新分頁(回新 id)。 */
    reload(id) {
      const t = tabs.get(String(id || "")); if (!t) return false;
      const v = views.get(t.id); if (v) { v.wc.reload(); return true; }
      if (t.status === "discarded") return tabs.revive(t.id);
      if (t.status === "failed") { const r = openUrl(t.url, "user"); if (r.tab && !r.blocked) { tv.adopt(t.id, r.tab.id); hub.adopt(t.id, r.tab.id); return r.tab.id; } return false; }
      return false;
    },
    openLive(sessionId, snapshotId) { const s = snaps.load(sessionId, snapshotId); if (!s) return null; const r = openUrl(s.url, "user"); return r.tab && !r.blocked ? r.tab.id : null; },
    /** 點開就是要看即時頁(Wei 2026-09-27):這個網址的分頁還活著就切過去,不在了(收成快照、關掉、重開 app)
     *  就重新導覽——user 分頁、照樣走網路層政策;外送擋只看 agent 分頁,用戶自己點的來源不會誤觸發確認卡。 */
    showLive(url) {
      url = String(url || "");
      for (const t of tabs.all()) if (t.url === url && views.has(t.id) && t.status !== "blocked" && t.status !== "failed") return { id: t.id, existing: true };
      const r = openUrl(url, "user");
      return r.tab && !r.blocked ? { id: r.tab.id, existing: false } : null;
    },
    snapshot: (sessionId, snapshotId) => snaps.load(sessionId, snapshotId),
    /** 每輪紀錄 + 各列的 favicon(快照目錄裡存的 data URL;沒有就是 null,畫字母格) */
    history(sessionId) {
      const favs = snaps.favicons(sessionId), fav = (u) => { try { return favs[new URL(u).host] || null; } catch (_) { return null; } };
      const add = (x) => { const f = fav(x.url); return Object.assign({}, x, { fav: f ? f.data : null, plate: !!(f && f.plate) }); };
      return snaps.turns(sessionId).map((r) => Object.assign({}, r, { tabs: (r.tabs || []).map(add), sources: (r.sources || []).map(add) }));
    },
    removeSession: (sessionId) => snaps.removeSession(sessionId),
    /** 「用系統瀏覽器開」:只收分頁 id;網址由這裡從分頁自己拿、自己檢查(policy.externalUrl)。回網址或 null */
    externalUrl(id) {
      const t = typeof id === "string" ? tabs.get(id) : null; if (!t) return null;
      const v = views.get(t.id); let live = "";
      try { live = v && !v.wc.isDestroyed() ? String(v.wc.getURL() || "") : ""; } catch (_) { live = ""; }
      return policy.externalUrl(t, live);
    },
    setBlockVisible(on) { blockVisible = !!on; if (on) thumbs(); },
    _captureThumb: (id) => captureThumb(id),
    prefs: () => ({ enabled: !!prefs.enabled, draw: o.tvDraw === true }),
    setPrefs(p) { if (p && typeof p.enabled === "boolean") prefs.enabled = p.enabled; if (o.savePrefs) o.savePrefs(prefs); return { enabled: prefs.enabled }; },
    async clearData() {
      const wcs = [...views.values()].map((v) => v.wc);
      for (const t of tabs.all()) tabs.close(t.id);
      // 分頁的 close 延到下一輪:等頁面真的銷毀才清,不然清到一半頁面還能寫 cookie / storage
      await Promise.race([Promise.all(wcs.map((w) => (w.isDestroyed() ? 0 : new Promise((r) => w.once("destroyed", r))))), sleep(3000)]);
      oauth.close();   // 清瀏覽資料連登入視窗一起收(它的 cookie 就在這個 partition)
      await session().clearStorageData(); await session().clearCache(); snaps.clearAll();
      favCache.clear(); favTried.clear();   // 看過哪些網站也是瀏覽資料
      return true;
    },
    _tabs: tabs, _call: counted, _acquire: acquire, _cur: () => cur, _oauth: oauth, _verifying: (alias) => verifying(tabs.byAlias(alias)),   // 測試用
    _agentActive: (id) => { const v = views.get(id); return !!v && agentActive(v.wc.id); },
    _marked: (id) => { const v = views.get(id); return v && v.marked ? v.marked.box : null; },
    _imageSize: (b) => imageSize(b), _needsPlate: (d) => needsPlate(d),
    _viewBounds: (id) => { const v = views.get(id); return v ? v.view.getBounds() : null; },
    _pineLayout: (id) => { const t = tabs.get(id), v = views.get(id); return t && v ? { width: () => pineLayout.width(t, v), widen: (w) => pineLayout.widen(t, v, w), narrow: () => pineLayout.narrow(t, v) } : null; },
    _maskProbe: async (alias) => {
      const t = tabs.byAlias(alias), v = t && views.get(t.id); if (!v) return null;
      let inside = null;
      const r = await withMask(v, async () => { inside = await v.page.run(function () { return !!document.getElementById("__blave_mask"); }); return true; });
      const after = await v.page.run(function () { return !!document.getElementById("__blave_mask"); });
      const list = await v.page.run(IP.fieldCandidates);
      return { ran: !!r, masked: lastMasked, maskedDuring: inside, gone: !after, candidates: list.length };
    },
  };
}

module.exports = { createBrowser, PARTITION };
