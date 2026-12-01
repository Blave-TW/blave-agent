// 電腦版 Mac 自動更新卡在唯讀位置(從磁碟映像直接開、Gatekeeper 隔離執行):shell/updater.js
//   1. appLocation / updateErrKind:位置與錯誤類型都是列舉,判準照 Squirrel.Mac 與 Electron 的原始碼
//   2. 同一次 Squirrel 失敗 electron-updater 會發兩次 error:只處理第一次(畫面留 INSTALL_FAILED / MOVE_NEEDED、埋點一筆)
//   3. 只在量得到唯讀時才停止重試(MOVE_NEEDED):暫存失敗但位置可寫、在「應用程式」裡、Windows 都照舊重試
//   4. 真的 electron-updater 6.8.12 MacUpdater(假 electron 原生 autoUpdater + 本機 feed)重現兩次 emit 的順序
// 跑法:node tests/check_shell_update_readonly.js
const fs = require("fs"), os = require("os"), path = require("path"), http = require("http"), crypto = require("crypto"), { EventEmitter } = require("events");
const SHELL = path.join(__dirname, "..", "shell");
const { createUpdater, appLocation, updateErrKind } = require("../shell/updater.js");
let red = 0; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
const tick = () => new Promise((r) => setImmediate(r));
const errOf = (code) => () => { throw Object.assign(new Error(code), { code }); };
// Electron 的原生 autoUpdater error:message 由 localizedDescription + recoverySuggestion 組成,帶 code / domain(electron_api_auto_updater.cc)
const RO_MSG = "Cannot update while running on a read-only volume. The application is on a read-only volume. Please move the application and try again. If you're on macOS Sierra or later, you'll need to move the application out of the Downloads directory. See https://github.com/Squirrel/Squirrel.Mac/issues/182 for more information.";
const roErr = () => Object.assign(new Error(RO_MSG), { code: 8, domain: "SQRLUpdaterErrorDomain" });

(async () => {
  // ── 1. 位置 ──
  { const EXE = (b) => b + "/Contents/MacOS/Blave", M = { platform: "darwin", packaged: true, inApps: false };
    const loc = (bundle, o) => appLocation({ ...M, exePath: EXE(bundle), ...o });
    t("translocated:路徑含 /AppTranslocation/(先判,不問權限)", loc("/private/var/folders/x/T/AppTranslocation/ABC-123/d/Blave.app", { access: () => { throw new Error("不該問"); } }) === "translocated");
    t("apps:isInApplicationsFolder 為真就是 apps,bundle 回 EPERM(App 管理保護)也一樣、不問權限", loc("/Applications/Blave.app", { inApps: true, access: () => { throw new Error("不該問"); } }) === "apps");
    t("volume:bundle 回 EROFS(唯讀檔案系統,磁碟映像)", loc("/Volumes/Blave 0.1.66/Blave.app", { access: errOf("EROFS") }) === "volume");
    t("外接可寫的磁碟(/Volumes 底下但可寫):other_writable,不當成唯讀", loc("/Volumes/Ext/Blave.app", { access: () => {} }) === "other_writable");
    t("other_ro:bundle 不是唯讀檔案系統、上層資料夾不可寫(EACCES/EPERM)", loc("/opt/apps/Blave.app", { access: (p) => { if (p === "/opt/apps") throw Object.assign(new Error("x"), { code: "EACCES" }); } }) === "other_ro"
      && loc("/opt/apps/Blave.app", { access: (p) => { if (p === "/opt/apps/Blave.app") throw Object.assign(new Error("x"), { code: "EPERM" }); } }) === "other_writable");
    t("Windows、開發版、exe 不是字串:na", appLocation({ platform: "win32", packaged: true, exePath: "C:/x/Blave.exe" }) === "na" && loc("/x/Blave.app", { packaged: false }) === "na" && appLocation({ ...M, exePath: undefined }) === "na");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "blave-loc-")), b = path.join(dir, "Blave.app");
    fs.mkdirSync(path.join(b, "Contents", "MacOS"), { recursive: true });
    t("真的目錄(暫存、可寫):other_writable", appLocation({ ...M, exePath: EXE(b) }) === "other_writable");
    fs.rmSync(dir, { recursive: true, force: true }); }

  // ── 1b. 錯誤類型 ──
  t("readonly:Squirrel SQRLUpdaterErrorReadOnlyVolume(domain + code 8);只有訊息也認", updateErrKind(roErr()) === "readonly" && updateErrKind(new Error(RO_MSG)) === "readonly");
  t("signature:SQRLCodeSignatureErrorDomain、「did not pass validation」、electron-updater 的 ERR_UPDATER_INVALID_SIGNATURE",
    updateErrKind(Object.assign(new Error("Code signature at URL file:///x/Blave.app/ did not pass validation: code failed to satisfy specified code requirement(s)"), { code: -1, domain: "SQRLCodeSignatureErrorDomain" })) === "signature"
    && updateErrKind(new Error("Could not get code signature for running application")) === "signature" && updateErrKind(Object.assign(new Error("New version is not signed by the application owner"), { code: "ERR_UPDATER_INVALID_SIGNATURE" })) === "signature");
  t("permission:EACCES／EPERM／Operation not permitted／permission", ["EACCES: permission denied, open '/x'", "Operation not permitted", "You don’t have permission to save the file", "EPERM: rename"].every((m) => updateErrKind(new Error(m)) === "permission"));
  t("other:其餘(網路、伺服器);none:手上沒有錯誤物件", updateErrKind(new Error("net::ERR_INTERNET_DISCONNECTED")) === "other" && updateErrKind(Object.assign(new Error("Update check failed"), { code: 5, domain: "SQRLUpdaterErrorDomain" })) === "other" && updateErrKind(null) === "none");

  // ── 2 / 3. createUpdater ──
  const mk = (o = {}) => {
    const au = new EventEmitter(), native = new EventEmitter(), states = [], fails = [], ro = [];
    au.calls = []; au.setFeedURL = () => {}; au.checkForUpdates = () => { au.calls.push("check"); return Promise.resolve(); }; au.quitAndInstall = () => au.calls.push("install");
    let timerFn = null;
    const up = createUpdater({ autoUpdater: au, nativeUpdater: o.win ? null : native, feedUrl: "https://example.invalid/mac", currentVersion: "0.1.60", isTrading: () => false,
      onState: (s) => states.push(s), setTimer: (fn) => { timerFn = fn; return 0; }, onFail: (stage, info) => fails.push([stage, info]), location: () => o.loc || "other_writable", onReadOnly: (l) => ro.push(l) });
    up.start();
    const toStaging = () => { au.emit("update-available", { version: "0.1.66" }); au.emit("update-downloaded", { version: "0.1.66" }); };
    return { au, native, up, states, fails, ro, toStaging, timer: () => timerFn && timerFn() };
  };
  { const x = mk(); x.toStaging(); const e = roErr(); x.au.emit("error", e); await tick(); x.au.emit("error", e);
    t("同一個 error 物件發兩次(第二次晚一個 tick):只記一筆 staging,畫面保留 INSTALL_FAILED(不被蓋成 UPDATE_FAILED)",
      x.fails.length === 1 && x.fails[0][0] === "staging" && x.up.state().error === "INSTALL_FAILED" && x.states.filter((s) => s.phase === "error").length === 1, x.fails); }
  { const x = mk(); x.toStaging(); const e = new Error("x"); x.au.emit("error", e); x.au.emit("error", e);
    t("同步連發兩次也只記一筆", x.fails.length === 1); }
  { const x = mk(); x.toStaging(); x.au.emit("error", new Error("a")); x.au.emit("error", new Error("b"));
    t("不同的 error 物件:各記一筆(第二筆在 error 階段 = other)、照常處理,不吞新的錯誤", x.fails.map((f) => f[0]).join() === "staging,other" && x.up.state().error === "UPDATE_FAILED", x.fails); }
  { const x = mk(); x.toStaging(); x.au.emit("error", roErr());
    t("onFail 第二個參數帶 { loc, err }(列舉值)", JSON.stringify(x.fails[0][1]) === '{"loc":"other_writable","err":"readonly"}', x.fails); }

  for (const loc of ["volume", "translocated"]) {
    const x = mk({ loc }); x.toStaging(); const e = roErr(); x.au.emit("error", e); await tick(); x.au.emit("error", e);
    const checks = x.au.calls.filter((c) => c === "check").length;
    const r1 = x.up.check(); x.timer(); await tick();
    t("暫存失敗 + 位置唯讀(" + loc + "):MOVE_NEEDED、叫 onReadOnly 一次、埋點一筆", x.up.state().phase === "error" && x.up.state().error === "MOVE_NEEDED" && x.up.state().version === "0.1.66"
      && x.ro.join() === loc && x.fails.length === 1, { st: x.up.state(), ro: x.ro });
    t("…之後不再查、不再下載(按檢查與 4 小時那一輪都不動)", r1 === false && x.au.calls.filter((c) => c === "check").length === checks && x.up.state().error === "MOVE_NEEDED"); }
  { const x = mk(); const e = new Error("same object"); x.up.check(); x.au.emit("update-available", { version: "0.1.66" }); x.au.emit("error", e); await tick();
    const first = x.up.state().phase; x.up.check(); x.au.emit("update-available", { version: "0.1.66" }); x.au.emit("error", e); await tick();
    t("P2-5 下一次檢查丟出同一個物件(electron-updater 快取住失敗的 promise):照常處理,不卡在 downloading、之後還能再查", first === "error" && x.up.state().phase === "error" && x.fails.length === 2 && x.up.check() === true, x.up.state()); }
  { const x = mk(); x.toStaging(); x.native.emit("update-downloaded"); const e = new Error("y"); x.au.emit("error", e); x.native.emit("update-downloaded"); x.up.check(); await tick(); x.toStaging(); x.au.emit("error", e);
    t("P2-5 已暫存之後的 refresh 開始也清", x.up.state().phase === "error" && x.fails.length === 2, x.up.state()); }
  { const x = mk({ loc: "volume" }); x.toStaging(); x.au.emit("error", roErr()); x.au.emit("error", new Error("later, different")); 
    t("P3-1 MOVE_NEEDED 之後再來一個不同的 error:留在 MOVE_NEEDED,不多記一筆", x.up.state().error === "MOVE_NEEDED" && x.fails.length === 1); }
  { let live = false; const au = new EventEmitter(); au.setFeedURL = () => {}; au.checkForUpdates = () => Promise.resolve(); const states = [];
    const up = createUpdater({ autoUpdater: au, nativeUpdater: new EventEmitter(), feedUrl: "https://x/", currentVersion: "0.1.60", isTrading: () => live, onState: (s) => states.push(s), setTimer: () => 0, location: () => "volume" }); up.start();
    au.emit("update-available", { version: "0.1.66" }); au.emit("update-downloaded", { version: "0.1.66" }); const before = "trading" in up.state(); au.emit("error", roErr());
    const n = states.length, a = up.poll(); live = true; const b = up.poll(), c = up.poll(), last = states[states.length - 1];
    t("MOVE_NEEDED 帶 trading(圓鈕的「…」),下單開始／停止由 poll 補推、沒變不推;其他狀態不帶", before === false && a === false && b === true && c === false && states.length === n + 1 && last.trading === true && last.error === "MOVE_NEEDED" && (live = false, up.poll() === true && states[states.length - 1].trading === false)); }
  { const x = mk({ loc: "other_ro" }); x.toStaging(); x.au.emit("error", roErr());
    const y = mk({ loc: "other_ro" }); y.toStaging(); y.au.emit("error", new Error("Operation not permitted"));
    const z = mk({ loc: "other_ro" }); z.toStaging(); z.au.emit("error", new Error("Code signature at URL file:///x did not pass validation"));
    t("other_ro:只有 readonly 才停(access() 失敗、permission 類訊息可能是 TCC 或暫存目錄一時沒權限);permission、驗章失敗照舊重試",
      x.up.state().error === "MOVE_NEEDED" && y.up.state().error === "INSTALL_FAILED" && y.up.check() === true && z.up.state().error === "INSTALL_FAILED" && z.up.check() === true && z.ro.length === 0); }
  for (const loc of ["other_writable", "apps", "na"]) {
    const x = mk({ loc }); x.toStaging(); x.au.emit("error", roErr());
    t("暫存失敗但位置不是唯讀(" + loc + "):照舊 INSTALL_FAILED、可以再查(b4ef79cd:失敗幾次後同一輪又暫存成功)、不叫 onReadOnly",
      x.up.state().error === "INSTALL_FAILED" && x.ro.length === 0 && x.up.check() === true); }
  { const x = mk({ loc: "volume" }); x.au.emit("update-available", { version: "0.1.66" }); x.au.emit("error", new Error("net"));
    const y = mk({ loc: "volume" }); y.toStaging(); y.native.emit("update-downloaded"); y.au.emit("error", new Error("install failed"));
    t("唯讀位置但不是暫存那一步失敗(下載中、已暫存之後):不停", x.up.state().error === "UPDATE_FAILED" && x.up.check() === true && y.up.state().error === "INSTALL_FAILED" && x.ro.length === 0 && y.ro.length === 0); }
  { const x = mk({ win: true, loc: "na" }); x.au.emit("update-available", { version: "0.1.66" }); x.au.emit("error", roErr());
    t("Windows(沒有原生 Squirrel、位置 na):照舊 UPDATE_FAILED、照舊重試", x.up.state().error === "UPDATE_FAILED" && x.up.check() === true && x.ro.length === 0); }
  { const au = new EventEmitter(); au.setFeedURL = () => {}; au.checkForUpdates = () => Promise.resolve(); const fails = [];
    const up = createUpdater({ autoUpdater: au, nativeUpdater: new EventEmitter(), feedUrl: "https://x/", currentVersion: "0.1.60", isTrading: () => false, onState: () => {}, setTimer: () => 0,
      onFail: (s, i) => fails.push(i), location: () => { throw new Error("boom"); } }); up.start();
    au.emit("update-available", { version: "0.1.66" }); au.emit("update-downloaded", { version: "0.1.66" }); au.emit("error", roErr());
    t("location() 丟例外:當 na,照舊 INSTALL_FAILED(判不出來不停重試)", up.state().error === "INSTALL_FAILED" && fails[0].loc === "na"); }

  // ── 4. 真的 MacUpdater:Squirrel 在問過 feed、還沒抓 zip 之前就回唯讀錯誤(SQRLUpdater.m 的 isRunningOnReadOnlyVolume) ──
  const EU = path.join(SHELL, "node_modules", "electron-updater");
  if (!fs.existsSync(EU)) { console.log("SKIP  真的 MacUpdater(shell/node_modules 沒裝)"); }
  else {
    const native = new EventEmitter();
    native.feed = null; native.setFeedURL = (o) => { native.feed = o; }; native.quitAndInstall = () => {};
    // 假 Squirrel:照 SQRLUpdater 的順序先 GET feed(帶 Basic auth),再依 mode 決定唯讀錯誤(不抓 zip)或抓完 zip 才回驗章錯誤
    native.mode = "readonly";
    // 連線要留著(keepAlive):收滿 content-length 就關連線的話,伺服器端的 finish 可能永遠不發,reject 就一直掛著
    const agent = new http.Agent({ keepAlive: true });
    const get = (url, headers) => new Promise((ok, no) => http.get(url, { headers, agent }, (r) => { const b = []; r.on("data", (d) => b.push(d)); r.on("end", () => ok({ status: r.statusCode, body: Buffer.concat(b) })); }).on("error", no));
    native.checkForUpdates = () => {
      (async () => {
        const f = await get(native.feed.url + "/", native.feed.headers);
        if (native.mode === "readonly") { native.emit("error", roErr()); return; }
        await get(JSON.parse(f.body.toString()).url);
        // 真的 Squirrel 抓完 zip 還要解壓、驗章(秒級)才回錯:等伺服器那端的 finish 把 reject 拿掉,只剩 MacUpdater 自己的轉發
        for (let i = 0; i < 1000 && native.listenerCount("error") > 1; i++) await new Promise((r) => setTimeout(r, 10));
        native.emit("error", Object.assign(new Error("Code signature at URL file:///x did not pass validation"), { code: -1, domain: "SQRLCodeSignatureErrorDomain" }));
      })().catch((e) => native.emit("error", e));
    };
    // MacUpdater 的建構子拿 electron 模組的 autoUpdater:先把那個模組換成假的(只換 require 快取,不起 Electron)。node 解析時會走實際路徑
    const elecPath = fs.realpathSync(path.join(SHELL, "node_modules", "electron", "index.js"));
    require.cache[elecPath] = { id: elecPath, filename: elecPath, loaded: true, exports: { autoUpdater: native } };
    const { MacUpdater } = require(path.join(EU, "out", "MacUpdater.js"));
    const BU = require(path.join(SHELL, "node_modules", "builder-util-runtime"));
    class NodeHttp extends BU.HttpExecutor {
      createRequest(o, cb) { const r = http.request(o); r.on("response", cb); return r; }
      download(url, destination, options) {
        return options.cancellationToken.createPromise((resolve, reject, onCancel) => {
          const ro = { headers: options.headers || undefined, redirect: "manual" };
          BU.configureRequestUrl(url, ro); BU.configureRequestOptions(ro);
          this.doDownload(ro, { destination, options, onCancel, callback: (e) => (e == null ? resolve(destination) : reject(e)), responseHandler: null }, 0);
        });
      }
    }
    const zip = crypto.randomBytes(64 * 1024), sha = crypto.createHash("sha512").update(zip).digest("base64");
    const files = { "/desktop/mac/latest-mac.yml": Buffer.from(`version: 0.1.66\nfiles:\n  - url: Blave-0.1.66-mac.zip\n    sha512: ${sha}\n    size: ${zip.length}\npath: Blave-0.1.66-mac.zip\nsha512: ${sha}\nreleaseDate: '2026-12-01T00:00:00.000Z'\n`), "/desktop/mac/Blave-0.1.66-mac.zip": zip };
    const srv = http.createServer((q, s) => { const f = files[decodeURIComponent(q.url.split("?")[0])]; if (!f) { s.statusCode = 404; return s.end(); } s.setHeader("content-length", f.length); s.setHeader("connection", "close"); s.end(f); });
    await new Promise((r) => srv.listen(0, "127.0.0.1", r));
    const FEED = `http://127.0.0.1:${srv.address().port}/desktop/mac`, TMP = fs.mkdtempSync(path.join(os.tmpdir(), "blave-macup-"));
    const realRun = async (mode, loc) => {
      native.mode = mode; native.removeAllListeners();
      const dir = fs.mkdtempSync(path.join(TMP, mode + "-")), cfg = path.join(dir, "app-update.yml");
      fs.writeFileSync(cfg, `provider: generic\nurl: ${FEED}\nupdaterCacheDirName: blave-updater\n`);
      const appA = { version: "0.1.60", name: "Blave", isPackaged: true, appUpdateConfigPath: cfg, userDataPath: dir, baseCachePath: dir, whenReady: () => Promise.resolve(), quit() {}, relaunch() {}, onQuit() {} };
      const mu = new MacUpdater(null, appA); mu.httpExecutor = new NodeHttp(); mu.logger = null;
      mu._testOnlyOptions = { platform: "darwin", isUseDifferentialDownload: false }; mu.disableDifferentialDownload = true;
      const emitted = []; mu.on("error", (e) => emitted.push(e));
      const fails = [], ro = [], lg = [];
      const u = createUpdater({ autoUpdater: mu, nativeUpdater: native, feedUrl: FEED, currentVersion: "0.1.60", isTrading: () => false, onState: () => {}, setTimer: () => 0,
        log: (m) => lg.push(m), onFail: (s, i) => fails.push([s, i]), location: () => loc, onReadOnly: (l) => ro.push(l) });
      u.start(); u.check();
      for (let i = 0; i < 1000 && emitted.length < (mode === "readonly" ? 2 : 1); i++) await new Promise((r) => setTimeout(r, 10));
      for (let i = 0; i < 10; i++) await new Promise((r) => setTimeout(r, 10));
      mu.closeServerIfExists();
      return { u, emitted, fails, ro, lg };
    };
    let R = await realRun("readonly", "volume");
    t("真 MacUpdater:唯讀錯誤在抓 zip 之前 → electron-updater 對同一個物件發兩次 error(轉發一次、dispatchError 一次)", R.emitted.length === 2 && R.emitted[0] === R.emitted[1], R.emitted.length);
    t("…外殼只處理第一次:埋點一筆 staging(loc=volume、err=readonly)、MOVE_NEEDED、onReadOnly 一次;第二次留一行 log",
      R.fails.length === 1 && R.fails[0][0] === "staging" && R.fails[0][1].loc === "volume" && R.fails[0][1].err === "readonly" && R.u.state().error === "MOVE_NEEDED" && R.ro.length === 1
      && R.lg.some((l) => /update error repeated \(same object\), ignored/.test(l)), { fails: R.fails, st: R.u.state(), lg: R.lg });
    R = await realRun("readonly", "other_writable");
    t("…同樣兩次 emit、位置可寫:畫面保留 INSTALL_FAILED(以前被第二次蓋成 UPDATE_FAILED),埋點一筆、沒有 other", R.emitted.length === 2 && R.fails.length === 1 && R.fails[0][0] === "staging" && R.u.state().error === "INSTALL_FAILED", R.fails);
    R = await realRun("signature", "other_writable");
    t("真 MacUpdater:zip 抓完之後才失敗(驗章):reject 已經拿掉,只發一次 error、埋點一筆 staging/signature", R.emitted.length === 1 && R.fails.length === 1 && R.fails[0][1].err === "signature" && R.u.state().error === "INSTALL_FAILED", { n: R.emitted.length, fails: R.fails });
    agent.destroy(); srv.close(); fs.rmSync(TMP, { recursive: true, force: true }); delete require.cache[elecPath];
  }

  // ── 5. electron-updater 的兩個掛點還在(升版時重對) ──
  if (fs.existsSync(EU)) {
    const mac = fs.readFileSync(path.join(EU, "out", "MacUpdater.js"), "utf8"), au = fs.readFileSync(path.join(EU, "out", "AppUpdater.js"), "utf8");
    t("electron-updater 釘死 6.8.12;MacUpdater 轉發原生 error、下載中掛 once(\"error\", reject)、zip 送完才拿掉;AppUpdater 下載失敗 dispatchError",
      require(path.join(SHELL, "package.json")).dependencies["electron-updater"] === "6.8.12"
      && /this\.nativeUpdater\.on\("error", it => \{\s*this\._logger\.warn\(it\);\s*this\.emit\("error", it\);/.test(mac) && /this\.nativeUpdater\.once\("error", reject\);/.test(mac)
      && /response\.on\("finish", \(\) => \{\s*if \(!errorOccurred\) \{\s*this\.nativeUpdater\.removeListener\("error", reject\);/.test(mac)
      && /const errorHandler = \(e\) => \{[\s\S]{0,400}this\.dispatchError\(e\);/.test(au));
  }
  console.log(red ? `\n${red} FAIL` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
