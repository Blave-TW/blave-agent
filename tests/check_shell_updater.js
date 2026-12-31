// shell/updater.js:永遠不自己重啟、下單執行中不安裝、沒有更新來源就整個關掉。
// 跑法:node tests/check_shell_updater.js
const fs = require("fs"), os = require("os"), path = require("path"), { EventEmitter } = require("events");
const { createUpdater, createDevFake, isNetworkErr, planRestart, movePlan, moveNeedsAuth, moveAuthReason } = require("../shell/updater.js");
let red = 0; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
const tick = () => new Promise((r) => setTimeout(r, 5));
function fakeAU() { const au = new EventEmitter(); au.calls = []; au.setFeedURL = (o) => au.calls.push(["feed", o]); au.checkForUpdates = () => { au.calls.push(["check"]); return Promise.resolve(); }; au.quitAndInstall = (...a) => au.calls.push(["install", ...a]); return au; }

/* ── 失敗後早點再試、電腦醒來補查、下載卡住(spec desktop-update-retry-2026-12-30 §1)──
   假時鐘 + 照 electron-updater 6.8.12 順序發事件的假 autoUpdater:查失敗先 error 再 reject;有新版而且 autoDownload 才下載;下載失敗發 error */
const MIN = 60000, HOUR = 60 * MIN;
const netErr = () => new Error("net::ERR_NETWORK_IO_SUSPENDED"), flush = async () => { for (let i = 0; i < 20; i++) await null; };
function world(o = {}) {
  const w = { now: new Date(2026, 11, 30, 8, 0).getTime(), q: [], feed: "0.4.0", checks: [], downloads: 0, fails: [], states: [], cancels: 0, closes: 0, installer: null };
  const add = (fn, ms, every) => { const x = { at: w.now + ms, ms, fn, every }; w.q.push(x); return x; };
  w.at0 = w.now;
  w.go = async (ms) => { const end = w.now + ms;
    for (;;) { await flush(); const x = w.q.filter((y) => y.at <= end).sort((a, b) => a.at - b.at)[0]; if (!x) break; w.now = Math.max(w.now, x.at); if (x.every) x.at += x.ms; else w.q = w.q.filter((y) => y !== x); x.fn(); }
    w.now = end; await flush(); };
  // 在等的一次性計時器(不含每 4 小時那個、不含開 app 30 秒那個)
  w.waiting = () => w.q.filter((x) => !x.every && x.ms !== 30000).map((x) => Math.round((x.at - w.now) / 1000));
  const au = w.au = new EventEmitter(); au.setFeedURL = () => {}; au.quitAndInstall = () => {};
  au.netSession = { closeAllConnections: () => { w.closes++; if (w.held && o.cut) w.release(netErr()); return Promise.resolve(); } };
  // feed = "hang":查版本不回也不報錯。結束之前再查,electron-updater 接回同一個 promise
  w.held = null;
  au.checkForUpdates = () => {
    if (w.held) return w.held;
    w.checks.push((w.now - w.at0) / MIN); au.emit("checking-for-update");
    if (w.feed === "hang") return (w.held = new Promise((res) => { w.release = (f) => { w.feed = f; w.held = null; res(reply()); }; }));
    return reply();
  };
  const reply = () => {
    if (w.feed instanceof Error) { const e = w.feed; w.feed = new Error(e.message); au.emit("error", e); return Promise.reject(e); }
    if (w.feed === "0.3.1") { au.emit("update-not-available", {}); return Promise.resolve({ isUpdateAvailable: false, updateInfo: { version: w.feed } }); }
    au.emit("update-available", { version: w.feed });
    const r = { isUpdateAvailable: true, updateInfo: { version: w.feed }, cancellationToken: { cancel: () => { w.cancels++; if (w.live && !o.deaf) { const rej = w.rej; w.live = null; rej(new Error("cancelled")); } } } };   // 取消:promise 結束、不發 error 事件
    if (au.autoDownload) r.downloadPromise = au.downloadUpdate();
    return Promise.resolve(r);
  };
  // 下載一開始,electron-updater 就清掉暫存資料夾裡別版的安裝檔(Windows 已下載待裝的那一份)
  // 上一次還沒結束就接回同一個 promise,不是新的下載
  w.live = null;
  au.downloadUpdate = () => { if (w.live) return w.live; w.downloads++; w.installer = null; const p = w.live = new Promise((res, rej) => { w.rej = rej; w.res = res; }); p.catch(() => {}); return p; };
  w.dlFail = async (e) => { au.emit("error", e); w.live = null; w.rej(e); await flush(); };
  w.dlDone = async () => { w.installer = w.feed; w.live = null; w.res([]); au.emit("update-downloaded", { version: w.feed }); if (o.native) o.native.emit("update-downloaded"); await flush(); };
  w.up = createUpdater({ autoUpdater: au, nativeUpdater: o.native || null, feedUrl: "https://example.invalid/u", currentVersion: "0.3.1", isTrading: () => !!o.trading, onState: (s) => w.states.push(s),
    now: () => w.now, setTimer: (fn, ms) => add(fn, ms, true), setOnce: (fn, ms) => add(fn, ms, false), clearOnce: (x) => { w.q = w.q.filter((y) => y !== x); }, onFail: (stage, info) => w.fails.push(stage + ":" + info.err), location: () => "na", mustUpdate: () => !!w.gated });
  w.up.start();
  return w;
}
const ph = (w) => w.up.state().phase;

async function retryCases() {
  // 查版本失敗
  { const w = world(); w.feed = netErr(); await w.go(30000);
    t("查版本第一次失敗:不記 update_failed、畫面照樣是失敗、1 分鐘後再試一次", w.fails.length === 0 && ph(w) === "error" && w.waiting().join() === "60");
    await w.go(MIN);
    t("…連續第二次失敗才記 update_failed: check,之後照 4 小時、不再加快", w.checks.length === 2 && w.fails.join() === "check:other" && w.waiting().length === 0);
    await w.go(4 * HOUR - 2 * MIN); const n = w.checks.length; await w.go(MIN);
    t("…中間沒有多查;4 小時那一輪照跑、連續第三次失敗也記", n === 2 && w.checks.length === 3 && w.fails.length === 2 && w.waiting().length === 0);
    w.feed = "0.3.1"; await w.go(4 * HOUR); w.feed = netErr(); await w.go(4 * HOUR);
    t("…查成功過就從頭數:下一次失敗又是第一次(不記、1 分鐘後再試)", w.fails.length === 2 && ph(w) === "error" && w.waiting().length === 1); }
  { const w = world(); w.feed = netErr(); await w.go(30000); w.feed = "0.3.1"; await w.go(MIN);
    t("查版本第一次失敗、1 分鐘後成功:一筆都不記", ph(w) === "idle" && w.fails.length === 0 && w.waiting().length === 0); }
  { const w = world(); w.au.checkForUpdates = () => Promise.reject(Object.assign(new Error("boom"))); await w.go(30000); const a = w.fails.length; await w.go(MIN);
    t("另一個記錄點(只有 reject、沒有 error 事件)口徑一樣:第一次不記、第二次記一筆", a === 0 && w.fails.join() === "check:other" && w.up.state().error === "CHECK_FAILED"); }
  { const w = world(); await w.go(30000); await w.dlFail(Object.assign(new Error("bad"), { code: "ERR_UPDATER_INVALID_SIGNATURE" })); const sig = w.up.failErr();
    w.feed = netErr(); w.up.check(); await flush();
    t("沒記的那一次照樣更新 failErr(開 app 那一輪靠它分「驗章不過」與「網路慢」)", sig === "signature" && w.fails.length === 1 && w.up.failErr() === "other"); }

  // 下載失敗
  { const w = world(); const seen = []; await w.go(30000);
    for (let i = 0; i < 4; i++) { await w.dlFail(netErr()); seen.push(w.waiting().join()); if (i < 3) await w.go([5, 15, 60][i] * MIN); }
    t("下載斷線:5、15、60 分鐘後各再試一次,之後回到 4 小時;每次都記", seen.join("|") === "300|900|3600|" && w.downloads === 4 && w.fails.join() === Array(4).fill("download:other").join());
    await w.go(4 * HOUR);
    t("同一天第 5 次不下載:照樣去查,畫面留在失敗、不停在下載中,也不多記一筆", w.downloads === 4 && w.checks.length === 5 && ph(w) === "error" && w.up.state().error === "UPDATE_FAILED" && w.fails.length === 4 && w.waiting().length === 0);
    t("…查完就還原 autoDownload", w.au.autoDownload === true);
    w.feed = "0.3.1"; w.up.check(); await flush(); t("…那一版下架了就回到「已是最新版」", ph(w) === "idle"); w.feed = "0.4.0";
    await w.go(10 * HOUR); const sameDay = w.downloads; for (let i = 0; i < 48 && w.downloads === 4; i++) await w.go(10 * MIN);
    t("隔天重新算:又會下載", sameDay === 4 && w.downloads === 5 && ph(w) === "downloading"); }
  { const w = world(); await w.go(30000); for (let i = 0; i < 4; i++) { await w.dlFail(netErr()); if (i < 3) await w.go([5, 15, 60][i] * MIN); }
    w.up.check(); await flush(); const auto = w.downloads; w.up.check({ free: true }); await flush();
    t("一天 4 次只限自動的:用完之後自動不下載,用戶自己按(與最低版本閘)照樣下載", auto === 4 && w.downloads === 5 && ph(w) === "downloading");
    await w.dlFail(new Error("disk")); w.up.check(); await flush(); t("…按過之後自動的照樣受限", w.downloads === 5 && ph(w) === "error"); }
  { const w = world(); await w.go(30000); for (let i = 0; i < 6; i++) { await w.dlFail(new Error("disk")); w.up.check({ free: true }); await flush(); } await w.dlFail(new Error("disk")); const n = w.downloads; w.up.check(); await flush();
    t("用戶自己按的不計入:按了六次,自動的次數沒有少", n === 7 && w.downloads === 8 && ph(w) === "downloading"); }
  { const w = world(); await w.go(30000); for (let i = 0; i < 3; i++) { await w.dlFail(netErr()); await w.go([5, 15, 60][i] * MIN); } await w.dlDone(); w.feed = "0.5.0"; w.up.check({ free: true }); await flush();
    t("手上有一版待裝、今天次數用完:用戶自己按照樣換更新的", w.downloads === 5 && ph(w) === "downloading" && w.up.state().version === "0.5.0"); }
  { const main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    t("main.js:不受限的只有兩個呼叫點——畫面按〔檢查更新〕與最低版本閘", (main.match(/check\(\{ free: true \}\)/g) || []).length === 2 && /"update-check", \(e\) => \(fromOurPage\(e\) \? updater\(\)\.check\(\{ free: true \}\)/.test(main) && /onBlocked: \(\) => \{ try \{ updater\(\)\.check\(\{ free: true \}\)/.test(main)); }
  for (const [name, e] of [["驗章不過", Object.assign(new Error("New version is not signed"), { code: "ERR_UPDATER_INVALID_SIGNATURE" })], ["沒有權限", new Error("EACCES: permission denied, open 'x'")], ["磁碟滿", Object.assign(new Error("ENOSPC: no space left on device, write"), { code: "ENOSPC" })],
    ["檔案校驗不符", Object.assign(new Error("sha512 checksum mismatch, expected a, got b"), { code: "ERR_CHECKSUM_MISMATCH" })], ["沒見過的", new Error("something else")]]) {
    const w = world(); await w.go(30000); await w.dlFail(e); const wait = w.waiting().length; await w.go(3 * HOUR);
    t("下載失敗(" + name + "):不加快,照 4 小時", wait === 0 && w.downloads === 1 && w.checks.length === 1 && ph(w) === "error"); }
  t("isNetworkErr:Electron 與 electron-updater 的斷線、逾時、伺服器 5xx 都認得;權限、磁碟、校驗、4xx 不算", ["net::ERR_NETWORK_IO_SUSPENDED", "net::ERR_INTERNET_DISCONNECTED", "net::ERR_NETWORK_CHANGED", "net::ERR_CONNECTION_RESET", "net::ERR_CONNECTION_CLOSED", "net::ERR_TIMED_OUT", "net::ERR_NAME_NOT_RESOLVED",
      "net::ERR_CONTENT_LENGTH_MISMATCH", "net::ERR_HTTP2_PING_FAILED", "net::ERR_ABORTED", 'Cannot download "https://x/y", status 503: Service Unavailable', "Request timed out", "Request has been aborted by the server", "read ECONNRESET"].every((m) => isNetworkErr(new Error(m)))
    && isNetworkErr(Object.assign(new Error("503 Service Unavailable"), { code: "HTTP_ERROR_503" })) && !isNetworkErr(Object.assign(new Error("404 Not Found"), { code: "HTTP_ERROR_404" }))
    && ["net::ERR_FILE_NO_SPACE", 'Cannot download "https://x/y", status 404: Not Found', "sha512 checksum mismatch, expected 503, got 504", "EPERM: operation not permitted, rename"].every((m) => !isNetworkErr(new Error(m))) && !isNetworkErr(null));
  { const w = world(); await w.go(30000); await w.dlFail(netErr()); w.feed = netErr(); await w.go(5 * MIN); const a = w.waiting().join(); await w.go(MIN); const b = w.waiting().join();
    t("斷線重試時還是離線:先隔 1 分鐘再查一次,仍失敗就接著排 15 分鐘那一次(不會掉回 4 小時)", a === "60" && b === "900" && w.downloads === 1);
    w.feed = "0.4.0"; await w.go(15 * MIN); t("…網路回來就接著下載", w.downloads === 2 && ph(w) === "downloading"); }

  { const w = world(); await w.go(30000); await w.dlFail(netErr()); w.feed = netErr(); const at = w.checks.length; await w.go(3.5 * HOUR); const seq = w.checks.slice(at).map((m) => Math.round(m)); const none = w.waiting().length; await w.go(30 * MIN);
    t("斷線重試時一直查不到版本:5(隔 1 分鐘再查一次)、15、60 各一次,用完就等 4 小時,不從 15 重來", JSON.stringify(seq) === JSON.stringify([5, 6, 21, 81].map((m) => Math.round(m + 0.5))) && none === 0 && w.waiting().length === 0 && w.checks.length === at + 5, w.checks); }
  { const w = world(); await w.go(30000); for (let i = 0; i < 3; i++) { await w.dlFail(netErr()); await w.go([5, 15, 60][i] * MIN); } await w.dlFail(new Error("disk")); const at = w.now, mid = new Date(2026, 11, 31).getTime();
    await w.go(mid - at - 1000); const real = w.au.checkForUpdates; w.au.checkForUpdates = () => { w.now = mid + 1000; return real(); }; w.up.check(); await flush();
    t("今天次數用完、查的途中跨過午夜:這一次沒下載就不顯示下載中", w.downloads === 4 && ph(w) === "error"); }

  { const { createBootRun, TICK_MS } = require("../shell/bootupdate.js"), w = world(); w.feed = netErr(); w.up.check(); await flush(); let over = false;
    const run = createBootRun({ now: () => w.now, hidden: () => true, state: () => w.up.state(), check: () => w.up.check(), sig: () => w.up.failErr() === "signature", dlFailed: () => w.up.dlFailed(), failed: () => false, done: () => {}, judge: async () => null });
    const span = async (ms) => { for (const end = w.now + ms; w.now < end && !over;) { await w.go(TICK_MS); over = await run.tick(); if (ph(w) === "downloading") await w.dlFail(netErr()); } };
    await span(3 * MIN); const looks = w.checks.length; w.feed = "0.4.0"; await span(6 * MIN);
    t("開機藏著、網路一直斷:查不到版本時照樣每 60 秒查;一旦下載失敗過就照 5／15／60,十分鐘內用不完當天的次數", looks >= 3 && w.downloads === 2, [looks, w.downloads, w.checks]); }

  // 被最低版本閘擋著(稽核 D1):自動的查與重試都不受一天 4 次限制
  const spent = async () => { const w = world(); await w.go(30000); for (let i = 0; i < 4; i++) { await w.dlFail(netErr()); if (i < 3) await w.go([5, 15, 60][i] * MIN); } return w; };
  { const w = await spent(); w.gated = true; w.up.check({ free: true }); await flush(); const a = w.downloads; await w.dlFail(netErr()); await w.go(5 * MIN); const b = w.downloads; await w.dlFail(netErr()); await w.go(4 * HOUR);
    t("被版本閘擋著、當天次數早就用完:閘觸發的那次斷線後,5 分鐘的重試與 4 小時那輪都照樣下載", a === 5 && b === 6 && w.downloads >= 7 && ph(w) === "downloading");
    await w.dlFail(new Error("disk")); w.gated = false; w.up.check(); await flush(); t("…閘放開之後自動的又受限", ph(w) === "error" && w.up.state().error === "UPDATE_FAILED"); }
  { const w = world(); w.gated = true; await w.go(30000); for (let i = 0; i < 5; i++) { await w.dlFail(new Error("disk")); w.up.check(); await flush(); } await w.dlFail(new Error("disk")); w.gated = false; const n = w.downloads; w.up.check(); await flush();
    t("…擋著的時候下載的不計入:放開之後當天的次數還在", n === 6 && w.downloads === 7); }
  { const w = await spent(), n = w.downloads; w.feed = "hang"; w.up.check(); await flush(); w.gated = true; const hit = w.up.check({ free: true }); w.release("0.4.0"); await flush();
    t("閘觸發的當下剛好有一次受限的檢查在跑:等它結束補一次,真的下載", hit === false && w.downloads === n + 1 && ph(w) === "downloading"); }
  { const w = world(); w.feed = "hang"; await w.go(30000); w.gated = true; w.up.check({ free: true }); w.release("0.4.0"); await flush();
    t("…在跑的那次自己就開始下載了:不補", w.checks.length === 1 && w.downloads === 1);
    const v = world(); v.feed = "hang"; await v.go(30000); v.up.check({ free: true }); v.release("0.3.1"); await flush(); t("…沒有被擋的時候,檢查中再按一次不會排第二次", v.checks.length === 1 && ph(v) === "idle"); }
  { const main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"); t("main.js 把「現在有沒有被版本閘擋著」交給 updater", /mustUpdate: \(\) => !!\(_gate && _gate\.state\(\)\.blocked\),/.test(main)); }

  // 查版本卡住(稽核 S1):不回也不報錯
  { const w = world({ cut: true }); w.feed = "hang"; await w.go(30000); await w.go(2 * MIN - 1); const before = ph(w); await w.go(1); const s = ph(w) + "," + w.closes + "," + w.fails.length + "," + w.waiting().join(); w.feed = "0.4.0"; await w.go(MIN);
    t("查版本兩分鐘沒有回應:斷線、當成這次查詢失敗(第一次不記),1 分鐘後再查就查得到", before === "checking" && s === "error,1,0,60" && w.downloads === 1 && ph(w) === "downloading", s); }
  { const w = world(); w.feed = "hang"; await w.go(30000); await w.go(2 * MIN); const pressed = w.up.check({ free: true }); await flush(); const a = ph(w); await w.go(2 * MIN); const b = ph(w) + w.fails.length; w.up.check({ free: true }); await flush(); w.release("0.4.0"); await flush();
    t("…斷線之後還是不結束:用戶自己按不會被擋(照樣去查、再逾時一次),它一回來就接著走", pressed === true && a === "checking" && b === "error1" && ph(w) === "downloading" && w.downloads === 1, [a, b]); }
  { const w = world(); w.feed = "hang"; await w.go(30000); await w.go(2 * MIN); const n = w.waiting().join(); w.release("0.4.0"); await flush();
    t("…放棄的那次晚到、查到新版:不下載、狀態不動,照排好的重試", ph(w) === "error" && w.downloads === 0 && w.waiting().join() === n); }
  { const w = world(); w.feed = "hang"; await w.go(30000); await w.go(5 * MIN + 1); const n = w.fails.length; w.release(netErr()); await flush();
    t("…放棄的那次晚到、是失敗:不多記一筆", ph(w) === "error" && n === 1 && w.fails.length === 1, w.fails); }
  for (const [name, trading] of [["ready", false], ["blocked", true]]) { const w = world({ trading }); await w.go(30000); await w.dlDone(); w.feed = "hang"; w.up.check(); await flush(); await w.go(2 * MIN); const mid = ph(w); w.release("0.5.0"); await flush(); const late = [ph(w), w.installer, w.downloads].join();
    w.feed = "hang"; w.up.check({ free: true }); await flush(); await w.go(2 * MIN); w.release(netErr()); await flush();
    t("已下載待裝(" + name + ")時查版本卡住:晚到的新版或錯誤都不動手上那一版", mid === name && late === name + ",0.4.0,1" && ph(w) === name && w.installer === "0.4.0" && w.fails.length === 0, [mid, late, ph(w), w.fails]);
    w.feed = "0.5.0"; w.up.check({ free: true }); await flush(); t("…之後照常換得到更新的版本(" + name + ")", w.downloads === 2 && w.up.state().version === "0.5.0"); }
  // 查版本還掛著時按「重新啟動並更新」:安裝失敗要講出來,不能當成那次查詢晚到的結果
  { const w = world(); await w.go(30000); await w.dlDone(); w.feed = "hang"; w.up.check(); await flush(); const ok = w.up.install().ok; w.au.emit("error", new Error("install failed")); const a = [ph(w), w.up.state().error, w.fails.join()].join();
    w.release(netErr()); await flush();
    t("查版本還沒結束時安裝失敗:照樣講 INSTALL_FAILED;之後那次查詢才失敗,不蓋掉、不多記", ok === true && a === "error,INSTALL_FAILED,install:other" && w.up.state().error === "INSTALL_FAILED" && w.fails.length === 1, [ok, a, w.up.state().error, w.fails]); }
  { const o = { trading: true }, w = world(o); await w.go(30000); await w.dlDone(); w.feed = "hang"; w.up.check(); await flush(); await w.go(2 * MIN); const r = w.up.install().error; w.release(netErr()); await flush();
    t("…安裝被擋下(下單中)就不算開始:那次查詢晚到的失敗照樣不動手上那一版", r === "TRADING" && ph(w) === "blocked" && w.fails.length === 0, [r, ph(w), w.fails]); }
  { const w = world(); await w.go(30000); await w.dlDone(); const ok = w.up.install().ok; w.feed = "hang"; w.up.check(); await flush(); await w.go(2 * MIN); w.release(netErr()); await flush();
    t("…按了安裝卻沒重開、也沒報錯:之後另一次查詢晚到的失敗不算安裝失敗,手上那一版還在", ok === true && ph(w) === "ready" && w.installer === "0.4.0" && w.fails.length === 0, [ok, ph(w), w.fails]); }
  // 放棄的那次下載在檢查途中自己完成(稽核 S3)
  for (const [name, feed] of [["查到新版", "0.5.0"], ["已是最新版", "0.3.1"], ["查詢失敗", netErr()]]) { const w = world({ deaf: true }); await w.go(30000); await w.go(30 * MIN); await w.go(HOUR); const gave = ph(w); w.feed = "hang"; w.up.check(); await flush(); w.feed = "0.4.0"; await w.dlDone(); const ok = ph(w); w.release(feed); await flush();
    t("放棄的那次下載在檢查途中下載好了:檢查回來(" + name + ")不會把「可以更新」蓋掉", gave === "error" && ok === "ready" && ph(w) === "ready" && w.installer === "0.4.0" && w.up.state().version === "0.4.0", [gave, ok, ph(w), w.installer]); }

  // Mac 暫存失敗、要用戶搬:照舊
  { const native = new EventEmitter(), w = world({ native }); await w.go(30000); w.au.emit("update-downloaded", { version: "0.4.0" }); w.au.emit("error", netErr());
    t("Mac 暫存失敗:不進重試", w.up.state().error === "INSTALL_FAILED" && w.waiting().length === 0); }

  // 電腦醒來
  { const w = world(); w.feed = "0.3.1"; await w.go(30000); await w.go(29 * MIN);
    t("醒來:上次成功不到 30 分鐘不查", w.up.resume() === false && w.waiting().length === 0);
    await w.go(MIN); const edge = w.up.resume(); await w.go(1); const r = !edge && w.up.resume(), wait = w.waiting().join(); await w.go(MIN);
    t("醒來:超過 30 分鐘,60 秒後查一次", r === true && wait === "60" && w.checks.length === 2 && w.waiting().length === 0); }
  { const w = world(); await w.go(30000); await w.dlFail(netErr()); await w.go(5 * MIN); await w.dlFail(netErr()); const before = w.waiting().join(); w.up.resume(); w.up.resume(); const after = w.waiting().join(); await w.go(MIN);
    t("失敗後醒來:取代正在等的那一次(仍只有一個計時器),60 秒後就試", before === "900" && after === "60" && w.downloads === 3);
    await w.dlFail(netErr()); t("…醒來那次算進重試次數:再失敗就是最後一次(60 分鐘)", w.waiting().join() === "3600"); }
  { const w = world(); t("剛開 app、還沒查過(idle、沒有上次成功)就醒來:不另外排,等 30 秒那一次", w.up.resume() === false && w.waiting().length === 0); }
  { const w = world(); w.feed = netErr(); await w.go(30000); await w.go(MIN); const none = w.waiting().length, r = w.up.resume(); w.feed = "0.3.1"; await w.go(MIN);
    t("上次是查版本失敗:醒來 60 秒後查", none === 0 && r === true && ph(w) === "idle" && w.checks.length === 3); }
  { const w = world(); await w.go(30000); for (let i = 0; i < 4; i++) { await w.dlFail(netErr()); if (i < 3) await w.go([5, 15, 60][i] * MIN); } const r = w.up.resume(); await w.go(MIN);
    t("今天自動下載已滿 4 次:醒來照樣查,但不下載", r === true && w.checks.length === 5 && w.downloads === 4 && ph(w) === "error"); }
  for (const [name, e] of [["驗章不過", Object.assign(new Error("New version is not signed"), { code: "ERR_UPDATER_INVALID_SIGNATURE" })], ["沒有權限", new Error("EACCES: permission denied, open 'x'")], ["磁碟滿", Object.assign(new Error("ENOSPC: no space left on device, write"), { code: "ENOSPC" })],
    ["檔案校驗不符", Object.assign(new Error("sha512 checksum mismatch, expected a, got b"), { code: "ERR_CHECKSUM_MISMATCH" })], ["沒見過的", new Error("something else")]]) {
    const w = world(); await w.go(30000); await w.dlFail(e); await w.go(HOUR); const r = w.up.resume(); await w.go(HOUR);
    t("上次下載失敗(" + name + "):醒來不查、不重抓", r === false && w.checks.length === 1 && w.downloads === 1 && ph(w) === "error"); }
  { const native = new EventEmitter(), w = world({ native }); await w.go(30000); w.au.emit("update-downloaded", { version: "0.4.0" }); w.au.emit("error", netErr()); t("Mac 暫存失敗後醒來:不查", w.up.resume() === false && w.waiting().length === 0); }
  { const w = world(); await w.go(30000); w.up.resume(); t("下載中醒來:不查,卡住的計時不動", w.checks.length === 1 && w.up.resume() === false && w.waiting().join() === "1800");
    w.au.emit("update-available", { version: "0.4.0" }); }
  // 最重要的一條:已下載待裝的那版不准被動到。feed 上已經有更新的版本,一查就會清掉手上這份安裝檔
  for (const [name, trading] of [["ready", false], ["blocked(下單中)", true]]) {
    const w = world({ trading }); w.feed = "0.3.1"; await w.go(30000); await w.go(HOUR); w.feed = "0.4.0"; w.up.check(); await flush(); await w.dlDone(); w.feed = "0.5.0";   // 先查成功過、而且超過 30 分鐘:擋得住的只剩「已下載待裝」這一條
    const n = w.checks.length, st = w.states.length;
    const r = w.up.resume(); await w.go(2 * HOUR);
    t("已下載待裝(" + name + ")時醒來:不查、不排計時器,那一版還在", r === false && w.checks.length === n && w.states.length === st && w.installer === "0.4.0" && w.up.state().version === "0.4.0" && ph(w) === (trading ? "blocked" : "ready") && w.waiting().length === 0); }
  { const w = world(); w.feed = "0.3.1"; await w.go(30000); await w.go(HOUR); w.up.resume(); w.feed = "0.4.0"; w.up.check(); await flush(); await w.dlDone(); w.feed = "0.5.0"; const n = w.checks.length; await w.go(5 * MIN);
    t("醒來後的 60 秒內剛好下載好:到時間也不查,那一版還在", w.checks.length === n && w.installer === "0.4.0" && ph(w) === "ready"); }
  { const native = new EventEmitter(), w = world({ native }); await w.go(30000); await w.dlDone(); w.feed = "0.5.0"; w.up.check(); await flush(); await w.dlFail(netErr());
    t("Mac 背景換新版途中斷線:留在原本下載好的那版、不進重試", ph(w) === "ready" && w.up.state().version === "0.4.0" && w.waiting().length === 0 && w.fails.length === 0); }
  { const w = world(); await w.go(30000); for (let i = 0; i < 3; i++) { await w.dlFail(netErr()); await w.go([5, 15, 60][i] * MIN); } await w.dlDone(); w.feed = "0.5.0"; w.up.check(); await flush();
    t("今天的下載次數用完、手上有一版待裝:查到更新的也不下載,那一版還在", w.downloads === 4 && w.installer === "0.4.0" && ph(w) === "ready" && w.up.state().version === "0.4.0" && w.au.autoDownload === true); }

  // 五種觸發疊在一起
  { const w = world(); w.feed = netErr(); let most = 0; const look = () => { most = Math.max(most, w.waiting().length); };
    const poke = [() => w.up.check(), () => w.up.resume(), () => w.go(MIN), () => w.up.check(), () => w.up.resume(), () => w.go(4 * HOUR), () => { w.feed = "0.4.0"; return w.up.check(); }, () => w.dlFail(netErr()), () => w.up.resume(), () => w.up.check(), () => w.dlFail(netErr()), () => { w.feed = netErr(); return w.up.check(); }, () => w.go(2 * HOUR)];
    for (const f of poke) { await f(); await flush(); look(); }
    t("4 小時、開 app 30 秒、用戶按、醒來、失敗重試疊在一起:任何時刻最多一個計時器在等", most === 1, most); }
  { const w = world(); await w.go(30000); await w.dlFail(netErr()); w.up.check(); await flush(); t("檢查真的開始就清掉正在等的那一次(剩下的是下載卡住那個)", w.waiting().join() === "1800" && w.downloads === 2);
    { const x = world(); x.feed = netErr(); await x.go(30000); x.feed = "0.3.1"; const was = x.waiting().length; x.up.check(); await flush(); t("…查完沒有新版也不留", was === 1 && x.waiting().length === 0); }
    await w.dlDone(); t("下載好之後一個都不留", w.waiting().length === 0); }

  // 「關於」那一列:重試的那幾秒不能閃回「已是最新版」
  { const app = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8"), a = app.indexOf("function upPlan(o)"), body = app.slice(a, app.indexOf("\n}\n", a) + 2);
    const consts = (app.match(/^const UP_RETRY_MS = .*$/m) || [""])[0];
    const row = new Function(consts + "\n" + body + "\nreturn (up) => { const s = upPlan({ up, cloud: null, kind: \"none\", localTurn: false, cloudTurn: false, mem: {}, now: 0, wu: null }).row.status; return s ? s[0] : null; };")();
    const w = world(); w.feed = "0.3.1"; await w.go(30000); w.states.length = 0; w.up.check(); const okRow = row(w.up.state()); await flush(); w.feed = netErr(); w.up.check(); await flush(); const bad = row(w.up.state()); w.states.length = 0; w.up.check();
    const during = w.states.map(row); await flush(); w.feed = "0.3.1"; w.up.check(); await flush();
    t("上次查成功:查詢中照舊沿用「已是最新版」;上次失敗:查詢中不講,查完才講", okRow === "up.row.latest" && bad === "up.row.checkFail" && during.length > 0 && during.every((x) => x === null) && row(w.up.state()) === "up.row.latest", { okRow, bad, during }); }
  t("main.js:電腦醒來 → updater().resume();開發版的假更新也有這一支", /powerMonitor\.on\("resume", \(\) => updater\(\)\.resume\(\)\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")) && createDevFake({ isTrading: () => false, onState: () => {} }).resume() === false);
}

async function stallCases() {
  { const w = world(); await w.go(30000); await w.go(29 * MIN); w.au.emit("download-progress", { percent: 40 }); await w.go(29 * MIN); const alive = ph(w);
    await w.go(MIN);
    t("下載中有進度就重新算;滿 30 分鐘沒進度才當失敗:記一筆、取消並斷線、5 分鐘後再試", alive === "downloading" && ph(w) === "error" && w.fails.join() === "download:none" && w.cancels === 1 && w.closes === 1 && w.waiting().join() === "300");
    w.au.emit("download-progress", { percent: 41 }); t("…晚到的進度不把畫面拉回下載中", ph(w) === "error" && w.waiting().join() === "300"); }
  { const w = world(); await w.go(30000); await w.dlDone(); w.feed = "0.5.0"; w.up.check(); await flush(); await w.go(30 * MIN);
    t("Windows 換新版途中卡住也一樣(取消的是換新版那一次)", ph(w) === "error" && w.cancels === 1 && w.waiting().join() === "300"); }
  { const w = world(); await w.go(30000); await w.go(30 * MIN); await w.go(5 * MIN);
    t("永遠不結束的下載:30 分鐘後取消,5 分鐘後真的開始第二次下載(不是接回同一個)", w.downloads === 2 && w.live !== null && ph(w) === "downloading"); }
  { const w = world({ deaf: true }); await w.go(30000); await w.go(30 * MIN); const early = ph(w), rec = w.fails.length, wait = w.waiting().join(); await w.go(30 * MIN); const again = w.cancels;
    w.live = null; w.rej(new Error("cancelled")); await flush();
    t("取消了還沒結束:先不當失敗、不排重試,30 分鐘後再取消一次;真的結束才記一筆、進重試", early === "downloading" && rec === 0 && wait === "1800" && again === 2 && w.up.dlFailed() && ph(w) === "error" && w.fails.join() === "download:none" && w.waiting().join() === "300");
    w.au.emit("error", new Error("net::ERR_CONNECTION_CLOSED")); t("…晚到的錯誤:不多記、不清掉正在等的重試", w.fails.length === 1 && w.waiting().join() === "300"); }
  { const w = world({ deaf: true }); await w.go(30000); await w.go(61 * MIN); const st = w.up.state(), kick = w.rej;
    t("取消兩次還沒結束:記一筆失敗、畫面不停在下載中、不排重試", w.cancels === 2 && st.phase === "error" && st.error === "UPDATE_FAILED" && w.fails.join() === "download:none" && w.waiting().length === 0);
    w.up.check({ free: true }); await flush(); w.au.emit("error", netErr()); await w.go(9 * HOUR);
    t("…之後用戶按、4 小時那輪都只查不下載,不多記、不顯示下載中;醒來也不查", w.downloads === 1 && w.checks.length >= 3 && w.fails.length === 1 && ph(w) === "error" && w.up.resume() === false && !w.states.slice(-4).some((s) => s.phase === "downloading"));
    w.live = null; kick(new Error("cancelled")); await flush(); const wait = w.waiting().join(); await w.go(5 * MIN);
    t("…那次真的結束了才接著排重試,開始的是新的下載;失敗沒有再記一次", wait === "300" && w.downloads === 2 && ph(w) === "downloading" && w.fails.length === 1); }
  { const w = world({ deaf: true }); await w.go(30000); await w.go(61 * MIN); await w.dlDone(); t("放棄之後它自己下載好了:照樣是下載好的那一版", ph(w) === "ready" && w.installer === "0.4.0" && w.waiting().length === 0 && !w.up.dlFailed()); }
  { const w = world({ deaf: true }); await w.go(30000); await w.go(30 * MIN); await w.dlDone(); t("取消的同時剛好下載完:照樣是下載好的那一版,不記失敗", ph(w) === "ready" && w.installer === "0.4.0" && w.fails.length === 0 && w.waiting().length === 0); }

  /* 真的 electron-updater 6.8.12:卡住的下載不放掉的話,它的 downloadPromise 一直掛著,之後每次「再試」都接回同一個。
     網路層換成 node http;closeAllConnections 照 Electron 文件的意思(進行中的請求全部失敗)。真的 Electron net 沒有在這裡跑 */
  const EU = path.join(__dirname, "..", "shell", "node_modules", "electron-updater");
  if (!fs.existsSync(EU)) { console.log("SKIP  真的 electron-updater 的卡住(shell/node_modules 沒裝)"); return; }
  const http = require("http"), zlib = require("zlib"), crypto = require("crypto");
  const elec = fs.realpathSync(path.join(__dirname, "..", "shell", "node_modules", "electron", "index.js"));
  const had = require.cache[elec]; require.cache[elec] = { id: elec, filename: elec, loaded: true, exports: { autoUpdater: new EventEmitter() } };
  const { NsisUpdater } = require(path.join(EU, "out", "NsisUpdater.js")), BU = require(path.join(__dirname, "..", "shell", "node_modules", "builder-util-runtime"));
  const sha = (b) => crypto.createHash("sha512").update(b).digest("base64");
  // 舊版與新版前 8 塊一樣、後 8 塊不同:有舊安裝檔時走差量(只抓後半)
  const K = 16 * 1024, same = crypto.randomBytes(8 * K), oldExe = Buffer.concat([same, crypto.randomBytes(8 * K)]), exe = Buffer.concat([same, crypto.randomBytes(8 * K)]);
  const blockmap = (b) => { const sizes = [], sums = []; for (let i = 0; i < b.length; i += K) { const s = b.subarray(i, i + K); sizes.push(s.length); sums.push(crypto.createHash("sha256").update(s).digest("base64").slice(0, 24)); } return zlib.gzipSync(JSON.stringify({ version: "2", files: [{ name: "file", offset: 0, checksums: sums, sizes }] })); };
  const files = { "/u/Blave-0.4.0.exe": exe, "/u/Blave-0.4.0.exe.blockmap": blockmap(exe), "/u/Blave-0.3.1.exe.blockmap": blockmap(oldExe),
    "/u/latest.yml": Buffer.from("version: 0.4.0\nfiles:\n  - url: Blave-0.4.0.exe\n    sha512: " + sha(exe) + "\n    size: " + exe.length + "\npath: Blave-0.4.0.exe\nsha512: " + sha(exe) + "\nreleaseDate: '2026-12-30T00:00:00.000Z'\n") };
  files["/u/latest-mac.yml"] = files["/u/latest-linux.yml"] = files["/u/latest.yml"];   // 檔名照跑測試的這台的系統找
  let hang = true, hits = 0, ranged = false;
  const srv = http.createServer((q, s) => { const p = decodeURIComponent(q.url.split("?")[0]), f = files[p]; if (!f) { s.statusCode = 404; return s.end(); }
    const m = /bytes=(\d+)-(\d+)/.exec(q.headers.range || ""), body = m ? f.subarray(+m[1], +m[2] + 1) : f; if (m) { s.statusCode = 206; s.setHeader("content-range", "bytes " + m[1] + "-" + m[2] + "/" + f.length); }
    s.setHeader("content-length", body.length);
    if (p.endsWith(".exe")) { hits++; ranged = !!m; if (hang) { s.write(body.subarray(0, 100)); return; } }   // 送一點就不動了,也不斷線
    s.end(body); });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const feed = "http://127.0.0.1:" + srv.address().port + "/u", TMP = fs.mkdtempSync(path.join(os.tmpdir(), "blave-stall-")), until = async (f) => { for (let i = 0; i < 500 && !f(); i++) await new Promise((r) => setTimeout(r, 10)); return f(); };
  for (const diff of [false, true]) {
    hang = true; hits = 0;
    const dir = fs.mkdtempSync(path.join(TMP, "a-")), cfg = path.join(dir, "app-update.yml"), reqs = new Set();
    fs.writeFileSync(cfg, "provider: generic\nurl: " + feed + "\nupdaterCacheDirName: c\n");
    if (diff) { fs.mkdirSync(path.join(dir, "c")); fs.writeFileSync(path.join(dir, "c", "installer.exe"), oldExe); }
    class NodeHttp extends BU.HttpExecutor {
      createRequest(o, cb) { const r = http.request({ ...o, agent: false }); reqs.add(r); r.on("close", () => reqs.delete(r)); r.on("response", cb); return r; }
      download(url, destination, options) { return options.cancellationToken.createPromise((resolve, reject, onCancel) => { const ro = { headers: options.headers || undefined, redirect: "manual" }; BU.configureRequestUrl(url, ro); BU.configureRequestOptions(ro);
        this.doDownload(ro, { destination, options, onCancel, callback: (e) => (e == null ? resolve(destination) : reject(e)), responseHandler: null }, 0); }); }
    }
    const au = new NsisUpdater(null, { version: "0.3.1", name: "Blave", isPackaged: true, appUpdateConfigPath: cfg, userDataPath: dir, baseCachePath: dir, whenReady: () => Promise.resolve(), quit() {}, relaunch() {}, onQuit() {} });
    au.httpExecutor = new NodeHttp(); au.logger = null; au.disableWebInstaller = true;
    Object.defineProperty(au, "netSession", { get: () => ({ closeAllConnections: async () => { for (const r of reqs) r.destroy(new Error("net::ERR_CONNECTION_CLOSED")); } }) });
    const q = []; const up = createUpdater({ autoUpdater: au, nativeUpdater: null, feedUrl: feed, currentVersion: "0.3.1", isTrading: () => false, onState: () => {}, setTimer: () => 0, setOnce: (fn, ms) => { const x = { fn, ms }; q.push(x); return x; }, clearOnce: (x) => { const i = q.indexOf(x); if (i >= 0) q.splice(i, 1); } });
    const fire = (ms) => { const x = q.find((y) => y.ms === ms); q.splice(q.indexOf(x), 1); x.fn(); }, P = "真的 electron-updater(" + (diff ? "差量" : "整包") + "):";
    up.start(); up.check(); await until(() => hits > 0); const hung = up.state().phase === "downloading" && au.downloadPromise !== null;
    fire(30 * MIN); const freed = await until(() => au.downloadPromise === null && up.state().phase === "error");
    t(P + "卡住的下載真的被放掉", hung && ranged === diff && freed && up.state().phase === "error", { ranged, hung, freed, st: up.state() });
    const n = hits; hang = false; fire(5 * MIN); await until(() => up.state().phase === "ready");
    t(P + "5 分鐘後那一次是新的下載,下載得完,安裝檔在", hits > n && up.state().phase === "ready" && sha(fs.readFileSync(path.join(dir, "c", "pending", "Blave-0.4.0.exe"))) === sha(exe), { hits, n, st: up.state() });
  }
  srv.closeAllConnections(); srv.close(); fs.rmSync(TMP, { recursive: true, force: true }); if (had) require.cache[elec] = had; else delete require.cache[elec];
}

(async () => {
  let trading = false, states = [];
  let native = null;
  const mk = (extra = {}) => { const au = fakeAU(); native = new EventEmitter(); states = []; return { au, up: createUpdater({ autoUpdater: au, nativeUpdater: native, feedUrl: "https://example.invalid/mac", currentVersion: "0.3.1", isTrading: () => trading, onState: (s) => states.push(s), setTimer: () => 0, ...extra }) }; };

  let { au, up } = mk({ feedUrl: null, autoUpdater: null });
  t("沒有更新來源:phase=off、start/check/install 都不做事也不炸", up.state().phase === "off" && up.start() === false && up.check() === false && up.install().ok === false);

  ({ au, up } = mk());
  t("start:設好 generic 來源、背景下載、不准降版", up.start() === true && au.autoDownload === true && au.allowDowngrade === false && au.allowPrerelease === false
    && JSON.stringify(au.calls[0]) === JSON.stringify(["feed", { provider: "generic", url: "https://example.invalid/mac" }]));
  t("start 叫兩次只生效一次", up.start() === false);
  t("結束 app 時自動安裝是開的(結束=已停止下單)", au.autoInstallOnAppQuit === true);
  const syncPhase = (up.check(), up.state().phase); await tick();
  t("check 會去查;按下那一刻就先講 checking(不等 electron-updater 連上 feed 才發的事件——那之前畫面會停在舊的「已是最新版」)", au.calls.some((c) => c[0] === "check") && syncPhase === "checking");
  au.emit("update-available", { version: "0.4.0" }); au.emit("download-progress", { percent: 41.7 });
  t("下載中:帶新版號與整數百分比", up.state().phase === "downloading" && up.state().version === "0.4.0" && up.state().percent === 41 && up.state().current === "0.3.1");
  t("下載中按安裝:拒絕", up.install().error === "NOT_READY" && !au.calls.some((c) => c[0] === "install"));
  t("下載中不重複檢查", up.check() === false);

  au.emit("update-downloaded", { version: "0.4.0" });
  t("zip 下載完 ≠ 可以裝:先是 staging(系統還在驗章、暫存),安裝鈕不給按", up.state().phase === "staging" && up.install().error === "NOT_READY" && up.check() === false);
  trading = true; native.emit("update-downloaded");
  t("Squirrel 暫存好了才算已下載;下單執行中:phase=blocked、安裝被擋、沒有叫 quitAndInstall", up.state().phase === "blocked" && up.install().error === "TRADING" && !au.calls.some((c) => c[0] === "install"));
  trading = false;
  t("暫停之後同一個狀態自己變成 ready(不用等下一個事件)", up.state().phase === "ready");
  const r = up.install(); await tick();
  t("沒在下單:安裝 → quitAndInstall", r.ok === true && au.calls.some((c) => c[0] === "install"));
  // 稽核 M1:暫存 / 安裝階段的 error 不能吞——鈕會變成按了沒反應,而且 4 小時的檢查永遠空轉
  ({ au, up } = mk()); up.start(); au.emit("update-available", { version: "0.4.0" }); au.emit("update-downloaded", { version: "0.4.0" });
  au.emit("error", new Error("Could not move bundle: read-only volume"));
  t("暫存失敗(translocation / 沒簽章 / 磁碟滿):phase=error + INSTALL_FAILED,可以再檢查", up.state().phase === "error" && up.state().error === "INSTALL_FAILED" && up.state().version === "0.4.0" && up.check() === true);
  ({ au, up } = mk()); up.start(); au.emit("update-downloaded", { version: "0.4.0" }); native.emit("update-downloaded"); au.emit("error", new Error("install failed"));
  t("已暫存之後的 error 也講出來(不留一顆按了沒反應的鈕)", up.state().phase === "error" && up.state().error === "INSTALL_FAILED" && up.install().error === "NOT_READY");

  // Windows(NSIS):沒有 Squirrel 那一層,main.js 給 nativeUpdater=null → electron-updater 的 update-downloaded 直接 = ready(不然永遠卡 staging)
  ({ au, up } = mk({ nativeUpdater: null })); up.start(); au.emit("update-available", { version: "0.4.0" }); au.emit("update-downloaded", { version: "0.4.0" });
  t("win32(nativeUpdater=null):update-downloaded 就是 ready、可以裝", up.state().phase === "ready" && up.state().version === "0.4.0" && up.state().percent === 100 && up.install().ok === true);
  ({ au, up } = mk({ nativeUpdater: null })); up.start(); trading = true; au.emit("update-downloaded", { version: "0.4.0" });
  t("win32:下單中一樣 blocked、不裝", up.state().phase === "blocked" && up.install().error === "TRADING"); trading = false;
  ({ au, up } = mk({ nativeUpdater: null })); up.start(); au.emit("update-downloaded", { version: "0.4.0" }); au.emit("error", new Error("sig mismatch"));
  t("win32:暫存後的 error 一樣講 INSTALL_FAILED", up.state().phase === "error" && up.state().error === "INSTALL_FAILED");
  ({ au, up } = mk()); up.start(); au.emit("error", new Error("net down"));
  t("檢查失敗:phase=error,之後可以再查", up.state().phase === "error" && up.check() === true);
  ({ au, up } = mk()); up.start(); up.check(); au.emit("update-not-available");
  t("沒有新版:idle + checkedAt(「已是最新版 · {t} 檢查過」的時間,經 state() 交出去);再查一次照樣可以", up.state().phase === "idle" && Math.abs(up.state().checkedAt - Date.now()) < 5000 && up.check() === true);
  ({ au, up } = mk({ onState: () => { throw new Error("renderer gone"); } })); up.start();
  t("畫面那邊丟例外不影響更新", (() => { try { au.emit("update-available", { version: "9" }); return up.state().phase === "downloading"; } catch (_) { return false; } })());

  // 0.1.10 §2:ready ↔ blocked 只跟著下單狀態變、沒有事件 → 選單列 5 秒那一輪叫 poll(),phase 跟上次推的不同才推
  ({ au, up } = mk()); up.start(); trading = true; au.emit("update-downloaded", { version: "0.4.0" }); native.emit("update-downloaded");
  const n0 = states.length;
  t("poll:下單中已經推過 blocked,狀態沒變 → 不推", states[n0 - 1].phase === "blocked" && up.poll() === false && states.length === n0);
  trading = false;
  t("poll:暫停(trading true → false)→ 剛好推一次,phase ready", up.poll() === true && states.length === n0 + 1 && states[n0].phase === "ready");
  t("poll:再叫一次 → 不推", up.poll() === false && states.length === n0 + 1);
  trading = true;
  t("poll:又開始下單(false → true)→ 推一次,phase blocked", up.poll() === true && states.length === n0 + 2 && states[n0 + 1].phase === "blocked"); trading = false;
  ({ au, up } = mk()); up.start(); au.emit("update-available", { version: "0.4.0" });
  const n1 = states.length;
  t("poll:phase 不是 ready / blocked(下載中、off、idle、error)永遠不推", up.poll() === false && (trading = true, up.poll() === false) && states.length === n1
    && (() => { const x = mk({ feedUrl: null, autoUpdater: null }); return x.up.poll() === false && states.length === 0; })()); trading = false;
  await retryCases();
  await stallCases();
  // 0.1.10 §0:planRestart 全矩陣(phase × turn × asking × trading)
  { const phases = ["off", "idle", "checking", "downloading", "staging", "ready", "blocked", "error"], bad = [];
    for (const phase of phases) for (const turn of [false, true]) for (const asking of [false, true]) for (const trading of [false, true]) {
      const want = phase !== "ready" && phase !== "blocked" ? "not_ready" : turn ? "busy" : asking ? "asking" : trading ? "confirm" : "install";
      const got = planRestart({ phase, turn, asking, trading }); if (got !== want) bad.push([phase, turn, asking, trading, got, want].join()); }
    t("planRestart 全矩陣 8×2×2×2:沒下載好 → not_ready;回合在跑 → busy;已有框 → asking;下單中 → confirm;其餘 → install", bad.length === 0); if (bad.length) console.log(bad.slice(0, 5)); }
  // 0.1.10 §4:搬移那一問(movePlan)。自動、沒有回合與平倉時,跟舊的 shouldAskMove 八條件逐組相同(ask = 舊的 true)
  { let hits = 0, bad = 0;
    for (const platform of ["darwin", "win32"]) for (const packaged of [true, false]) for (const inApps of [true, false]) for (const declined of [true, false]) for (const trading of [true, false]) for (const askedThisRun of [true, false]) for (const installing of [true, false]) for (const needsAuth of [true, false]) {
      const base = platform === "darwin" && packaged && !inApps && !declined && !trading && !askedThisRun;
      const got = movePlan({ platform, packaged, inApps, declined, trading, askedThisRun, engine: installing, turn: false, needsAuth });
      const want = base ? (installing ? "defer" : needsAuth ? "auth" : "ask") : "skip";
      if (got === "ask") hits++; if (got !== want) bad++; }
    t("movePlan 自動全矩陣 256 組:只有 darwin、打包版、不在 Applications、沒拒絕過、沒在下單、這次還沒問過、引擎沒在裝、搬移不必授權,那一組問;只差要授權 → 提示;引擎在裝 → 等裝完同一輪補問", bad === 0 && hits === 1); }
  { const p = (o) => movePlan({ platform: "darwin", packaged: true, inApps: false, declined: false, askedThisRun: false, trading: false, closing: false, held: false, job: false, engine: false, turn: false, needsAuth: false, ...o });
    const M = { manual: true };
    t("不是 macOS 打包版、已在 Applications → 自動、manual 都 skip", [{}, M].every((x) => p({ ...x, platform: "win32" }) === "skip" && p({ ...x, packaged: false }) === "skip" && p({ ...x, inApps: true }) === "skip"));
    t("按過「不要移」、這一輪問過 → 自動不問;只有用戶自己按才問(Wei 12-01)", p({ declined: true }) === "skip" && p({ askedThisRun: true }) === "skip" && p({ ...M, declined: true, askedThisRun: true }) === "ask");
    t("下單中 → 自動 skip(不跳框);manual 講", p({ trading: true }) === "skip" && p({ ...M, trading: true }) === "trading");
    t("全部平倉中 → 自動等(defer);manual 講;都不搬", p({ closing: true }) === "defer" && p({ ...M, closing: true }) === "closing");
    t("統一／群益有部位 → 自動 skip、manual 講,不替用戶跳過「這幾口不會平倉」那一問", p({ held: true }) === "skip" && p({ ...M, held: true }) === "held");
    t("回測這類長工作在跑 → 自動等(defer);manual 講", p({ job: true }) === "defer" && p({ ...M, job: true }) === "job");
    t("引擎在裝、回合在跑 → 自動等;manual 分別講", p({ engine: true }) === "defer" && p({ turn: true }) === "defer" && p({ ...M, engine: true }) === "engine" && p({ ...M, turn: true }) === "turn");
    t("要系統授權 → 只給提示", p({ needsAuth: true }) === "auth" && p({ ...M, needsAuth: true }) === "auth" && p({ needsAuth: true, engine: true }) === "defer");
    t("真錢的關卡排在最前面:下單中 > 平倉中 > 部位 > 長工作 > 引擎 > 回合 > 授權", ["trading", "closing", "held", "job", "engine", "turn"].every((k, n, a) => p({ ...M, needsAuth: true, ...Object.fromEntries(a.slice(n).map((x) => [x, true])) }) === k));
    t("任何一道關卡成立都不會是 ask(manual 與自動)", ["trading", "closing", "held", "job", "engine", "turn", "needsAuth"].every((k) => p({ [k]: true }) !== "ask" && p({ ...M, [k]: true }) !== "ask")); }
  // moveNeedsAuth:照 Electron 的 needAuthorization,用真的目錄權限驗(root 什麼都寫得進去,那時跳過權限那幾案)
  { const apps = fs.mkdtempSync(path.join(os.tmpdir(), "blave-apps-")), exe = "/Volumes/Blave/Blave.app/Contents/MacOS/Blave", dst = path.join(apps, "Blave.app");
    const root = typeof process.getuid === "function" && process.getuid() === 0;
    t("moveNeedsAuth:目的資料夾可寫、裡面沒有同名 app → 不必授權", moveNeedsAuth(exe, apps) === false);
    fs.mkdirSync(path.join(apps, "Other.app")); fs.chmodSync(path.join(apps, "Other.app"), 0o555);
    t("moveNeedsAuth:別的名字的 app 不可寫不算(只看同名 bundle)", moveNeedsAuth(exe, apps) === false);
    fs.mkdirSync(dst);
    t("moveNeedsAuth:已有同名 app、可寫 → 不必授權", moveNeedsAuth(exe, apps) === false);
    fs.chmodSync(dst, 0o555);
    t("moveNeedsAuth:已有同名 app、不可寫 → 要授權", root || moveNeedsAuth(exe, apps) === true);
    t("moveAuthReason:已有同名 app、不可寫 → \"exists\"(提示改開那一份)", root || moveAuthReason(exe, apps) === "exists");
    fs.chmodSync(apps, 0o555);
    t("moveAuthReason:資料夾也不可寫時仍回 \"exists\"(已裝過的人該去開那份,不是再拖一次)", root || moveAuthReason(exe, apps) === "exists");
    fs.chmodSync(apps, 0o755);
    t("moveNeedsAuth:bundle 改過名就看改過的那個名字(Electron 用 bundlePath 的最後一段)", moveNeedsAuth("/x/Blave 2.app/Contents/MacOS/Blave", apps) === false);
    fs.chmodSync(dst, 0o755); fs.chmodSync(apps, 0o555);
    t("moveNeedsAuth:目的資料夾不可寫 → 要授權", root || moveNeedsAuth(exe, apps) === true);
    t("moveAuthReason:目的資料夾不可寫、同名 app 可寫 → \"apps\"(提示拖進去)", root || moveAuthReason(exe, apps) === "apps");
    fs.chmodSync(apps, 0o755);
    t("moveNeedsAuth:目的資料夾不存在、路徑不是字串 → 當成要授權(判不出來不冒險)", moveNeedsAuth(exe, path.join(apps, "nope")) === true && moveNeedsAuth(undefined, apps) === true);
    t("moveAuthReason:不必授權回 null、判不出來回 \"apps\"", moveAuthReason(exe, apps) === null && moveAuthReason(undefined, apps) === "apps");
    fs.chmodSync(path.join(apps, "Other.app"), 0o755); fs.rmSync(apps, { recursive: true, force: true }); }

  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "updater.js"), "utf8");
  t("整個檔只有 install() 一處會叫 quitAndInstall(永遠不自己重啟)", (src.match(/quitAndInstall\(/g) || []).length === 1);
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  t("main.js:原生 Squirrel 那顆只在 darwin 注入(win32 是 null)", /nativeUpdater: feedUrl && process\.platform === "darwin" \? require\("electron"\)\.autoUpdater : null/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")));
  t("main.js:isTrading 走保守判定 tradeMaybeLive;開發版沒有更新來源;安裝 IPC 只收自家頁面", /isTrading: \(\) => !!tradeMaybeLive\(\)/.test(mainSrc) && /const feedUrl = app\.isPackaged \?/.test(mainSrc) && /"update-install", \(e, opts\) => \(!fromOurPage\(e\) \? \{ ok: false, error: "NOT_ALLOWED" \} : restartToUpdate\(\{ confirmed: !!\(opts && opts\.confirmed === true\) \}\)\)\);/.test(mainSrc));
  t("tmLabels 預設物件就有回合中結束那兩句(畫面還沒交字前按結束也不會是空的)", (() => { const i = mainSrc.indexOf("let tmLabels = {"), j = mainSrc.indexOf("};", i); const d = mainSrc.slice(i, j);
    return /quitTurnTitle: "/.test(d) && /quitTurnBody: "/.test(d); })() && !/tmLabels\.quitTurnTitle \|\|/.test(mainSrc));
  t("關視窗:本機 agent 回合在跑時也只藏起來(同下單中);「背景照常下單」那則只在真的在下單時講",
    /const trading = tradeMaybeLive\(\), turn = anyTurn\(\), phone = [^\n]*;\s*if \(quitting \|\| quitConfirmed \|\| restarting === "installing" \|\| \(!trading && !turn && !phone\)\) \{[\s\S]{0,600}?\n      return;\n    \}\n    e\.preventDefault\(\); win\.hide\(\);/.test(mainSrc) && /if \(trading && !hiddenSaid/.test(mainSrc));
  t("回合收尾時視窗可能已關:回合事件(含 turn-end)只送還沒銷毀的主視窗、送失敗不拋", /function turnWin\(\) \{ return BrowserWindow\.getAllWindows\(\)\.find\(\(w\) => !w\.isDestroyed\(\) && isOurPageUrl/.test(mainSrc) && /try \{ w\.webContents\.send\(ch, \{ \.\.\.\(payload \|\| \{\}\), sid \}\); return true; \} catch/.test(mainSrc) && /sendTurn\(rec\.sid, "turn-end", end\);/.test(mainSrc));
  t("結束 Blave:本機 agent 回合還在跑時先問一次(同自動下單那一道),確認過才結束", /if \(!quitting && !quitConfirmed && anyTurnOrQueued\(\)\) \{\s*e\.preventDefault\(\);/.test(mainSrc) && /message: nLive < 1 && turnQueue\.length && tmLabels\.quitQueuedTitle \? tmLabels\.quitQueuedTitle : tmLabels\.quitTurnTitle/.test(mainSrc));
  const cfg = fs.readFileSync(path.join(__dirname, "..", "shell", "electron-builder.config.js"), "utf8");
  t("打包:updater.js 在 files、release 沒設更新來源會 throw、來源必須 https、有來源才出 zip", /"updater\.js"/.test(cfg) && /release 要設 BLAVE_UPDATE_URL/.test(cfg) && /\^https:/.test(cfg) && /target: "zip"/.test(cfg));
  t("release 指令不再把目標寫死成 dmg(不然 zip 不會出)", !/--mac dmg --publish never/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "package.json"), "utf8").split('"release"')[1]));
  // — app 更新後 workspace 的官方檔案要跟上(不然是新 runtime + 舊 lib 的混搭)—
  const m = mainSrc.match(/^const officialStale = .*$/m);
  t("main.js 有 officialStale", !!m); if (m) eval(m[0].replace(/^const /, "var "));
  t("隨包的比較新 → 要拷;一樣 / workspace 比較新 / 隨包讀不到 → 不拷(只往上不往下)", officialStale("2026-09-21", "2026-09-10") && officialStale("2026-09-21-b", "2026-09-21")
    && officialStale("2026-09-21", "") && !officialStale("2026-09-21", "2026-09-21") && !officialStale("2026-09-10", "2026-09-21") && !officialStale("", "2026-09-21"));
  t("在常駐程式起來之前同步(它 import 的是 workspace 的 lib)", /startStep\("workspace sync", syncOfficialOnUpdate\);[^\n]*\n\s*startStep\("trade host", tradeStartIfReady\);/.test(mainSrc));
  { const E = require("../shell/enginesetup.js"), D = ["pandas==3.0.6", "numpy==2.5.3"];
    t("Python 相依的記號檔比內容(清單變了要重裝;只裝換掉的那幾個)", /deps: WORKSPACE_DEPS/.test(mainSrc) && E.depsTodo(D, D.join("\n"), null).length === 0 && E.depsTodo(D, "pandas==3.0.5\nnumpy==2.5.3", null).join() === "pandas==3.0.6"); }
  t("只有拿到單一實例鎖的那一份才同步(第二份 app 不准把新 lib 拷進正在下單的 workspace)", /if \(app\.hasSingleInstanceLock\(\)\) startStep\("workspace sync", syncOfficialOnUpdate\);/.test(mainSrc));
  t("VERSION 是 OFFICIAL_FILES 的最後一項(中途失敗 → 版號不變 → 下次重來)", /const OFFICIAL_FILES = \[[^\]]*"VERSION",\s*\];/.test(mainSrc));
  t("常駐程式的 env 帶 PY_ENV(不把 __pycache__ 寫進 .app)", /BLAVE_AGENT_STATE: path\.join\(BASE, "state"\),\s*\.\.\.PY_ENV/.test(mainSrc));
  t("防回滾:Squirrel 層比版號", /ElectronSquirrelPreventDowngrades: true/.test(cfg));
  t("package.json 版號是嚴格 A.B.C(Squirrel 防降版要求)", /^[0-9]+\.[0-9]+\.[0-9]+$/.test(require("../shell/package.json").version));
  t("選單列:新版在等的時候選單多一行(圖示旁不加小點、0.1.10 起可按),而且會觸發重畫(進 trayKey)", /m\.update \? \[\{ label: m\.update\.restarting \? tmLabels\.restarting : tmLabels\.updateReady \+ \(m\.update\.ask && !m\.update\.busy \? "…" : ""\), enabled: !m\.update\.busy, click: /.test(mainSrc) && !/\.setTitle\(/.test(mainSrc) && !/cloudUpdateWaiting/.test(mainSrc) && /update: updateWaiting\(\) \|\| restarting \? \{ ask: !!maybe, busy: !!\(anyTurn\(\) \|\| restarting\), restarting: !!restarting \} : null/.test(mainSrc) && /const key = JSON\.stringify\(\[show, m, [^\n]*m\.update \? tmLabels\.updateReady : "", m\.update && m\.update\.restarting \? tmLabels\.restarting : ""\]\);/.test(mainSrc));
  // 覆寫前備份被改過的官方檔:把 main.js 那一段切出來,對臨時目錄真的跑一次
  // 0.1.11 Windows 真機:0.1.6 → 0.1.10 說「你改過的 38 個」,其實一個都沒改——比的是新隨包,不是舊官方版
  {
    const os = require("os"), crypto = require("crypto"), a0 = mainSrc.indexOf("function listFiles("), b0 = mainSrc.indexOf("const readVersion =");
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-bk-")), REPO = path.join(tmp, "repo"), WS = path.join(tmp, "ws"), BASE = path.join(tmp, "base"), __dirname = path.join(tmp, "shell");
    const OFFICIAL_DIRS = ["lib"], OFFICIAL_FILES = ["AGENTS.md", "VERSION"];
    const w = (f, c) => { fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f, c); };
    const git = (c) => crypto.createHash("sha1").update("blob " + Buffer.byteLength(c) + "\0").update(c).digest("hex");
    eval(mainSrc.slice(a0, b0).replace(/^const /gm, "var "));
    t("blobSha = git 的 blob sha(git hash-object 對 \"hello\\n\" 是 ce0136…)", blobSha(Buffer.from("hello\n")) === "ce013625030ba8dba906f756967f9e9ca394464a");
    const reset = () => { fs.rmSync(tmp, { recursive: true, force: true }); };
    // ── 舊版(v1)官方檔拷進 workspace,copyOfficial 記下清單;接著出新版(v2)──
    reset();
    w(path.join(REPO, "lib/data.py"), "data v1"); w(path.join(REPO, "lib/same.py"), "same"); w(path.join(REPO, "lib/sub/x.py"), "x v1"); w(path.join(REPO, "AGENTS.md"), "rules v1"); w(path.join(REPO, "VERSION"), "1");
    for (const f of ["lib/data.py", "lib/same.py", "lib/sub/x.py", "AGENTS.md", "VERSION"]) w(path.join(WS, f), fs.readFileSync(path.join(REPO, f)));
    writeOfficialManifest();
    let man = {}; try { man = JSON.parse(fs.readFileSync(path.join(BASE, "state/official-manifest.json"), "utf8")).files; } catch (_) { /* 沒寫到那裡:下面那條紅 */ }
    t("清單:每個官方檔(VERSION 以外)記 git blob sha、路徑一律 /;放在 workspace 外(BASE/state,agent 動不到)", man["lib/sub/x.py"] === git("x v1") && man["AGENTS.md"] === git("rules v1") && !("VERSION" in man) && Object.keys(man).length === 4
      && !fs.readdirSync(WS).some((f) => /manifest/.test(f)));
    w(path.join(REPO, "lib/data.py"), "data v2"); w(path.join(REPO, "lib/sub/x.py"), "x v2"); w(path.join(REPO, "AGENTS.md"), "rules v2"); w(path.join(REPO, "VERSION"), "2");
    w(path.join(WS, "lib/data.py"), "data v1 + agent edit");   // 只有這一支是真的被改過
    w(path.join(WS, "lib/order_mine.py"), "user's own");
    let bk = backupChangedOfficial("1-test");
    t("新版改了、用戶沒動(x.py、AGENTS.md):不算用戶改過、不備份、不報", !bk.saved.includes(path.join("lib", "sub", "x.py")) && !bk.saved.includes("AGENTS.md") && !fs.existsSync(path.join(WS, ".official-backup/1-test/AGENTS.md")));
    t("用戶真的改過(data.py):備份、要報;內容是覆寫前那一份;用戶自己加的檔、VERSION、跟新版一樣的都不碰",
      JSON.stringify(bk.saved) === JSON.stringify([path.join("lib", "data.py")]) && fs.readFileSync(path.join(WS, ".official-backup/1-test/lib/data.py"), "utf8") === "data v1 + agent edit" && !fs.existsSync(path.join(WS, ".official-backup/1-test/lib/order_mine.py")));
    // ── 0.1.10 以前拷的 workspace:沒有清單,認 git 歷史(official-known.json)──
    reset();
    w(path.join(REPO, "lib/data.py"), "data v2"); w(path.join(REPO, "AGENTS.md"), "rules v2"); w(path.join(REPO, "VERSION"), "2");
    w(path.join(WS, "lib/data.py"), "data v1"); w(path.join(WS, "AGENTS.md"), "rules v1 edited by me");
    w(path.join(__dirname, "official-known.json"), JSON.stringify({ paths: { "lib/data.py": [git("data v0"), git("data v1")], "AGENTS.md": [git("rules v1")] } }));
    bk = backupChangedOfficial("2-test");
    t("沒有清單(0.1.10 以前拷的):內容是歷史上某一版官方檔 → 不報;不是任何一版 → 備份、要報", JSON.stringify(bk.saved) === JSON.stringify(["AGENTS.md"]));
    w(path.join(WS, "lib/data.py"), "data v1\r\n"); w(path.join(__dirname, "official-known.json"), JSON.stringify({ paths: { "lib/data.py": [git("data v1\n")] } })); w(path.join(WS, "AGENTS.md"), "rules v2");
    bk = backupChangedOfficial("3-test");
    t("Windows 換成 CRLF 的官方檔:轉回 LF 比對也認得", bk.saved.length === 0);
    fs.rmSync(path.join(__dirname, "official-known.json")); bk = backupChangedOfficial("4-test");
    t("清單與歷史表都讀不到:寧可多報(備份),不吞改動", JSON.stringify(bk.saved) === JSON.stringify([path.join("lib", "data.py")]));
    reset();
    t("備份失敗就不覆寫(try 裡備份在 copyOfficial 之前)", mainSrc.indexOf("backupChangedOfficial(`") < mainSrc.indexOf("copyOfficial();", mainSrc.indexOf("backupChangedOfficial(`")));
    t("copyOfficial:官方檔拷完、寫 VERSION 之前記下清單(清單記不下來不擋更新)",
      /for \(const f of OFFICIAL_FILES\) \{ if \(f === "VERSION"\) writeOfficialManifest\(\); fs\.cpSync\(path\.join\(REPO, f\), path\.join\(WS, f\)\); \}/.test(mainSrc)
      && /catch \(e\) \{ console\.error\("\[update\] official manifest not written: "/.test(mainSrc));
  }
  { // 真的歷史表:凍結、打包進 app;兩次真機誤報的檔都認得
    const K = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "shell", "official-known.json"), "utf8")).paths, has = (p, h) => Array.isArray(K[p]) && K[p].includes(h);
    t("official-known.json:Windows 0.1.6 → 0.1.10 抽查的三支(0.1.6 原檔)都認得", has("lib/strategy.py", "1fcad5c414f5dccfd187e776e00b749176bda89c") && has("lib/venue.py", "4c7e527cc4ce9e45787d0d8062ca8280b2ff35e3") && has("references/billing.md", "013c22136b48ee80760b8e440f6ab782c1ea4cca"));
    t("official-known.json:Wei 的 Mac 0.1.9 → 0.1.10 說改過的 2 支(0.1.9 原檔)也認得", has("AGENTS.md", "b5398d1a0238e28890dc1318244e795dd0b19fa2") && has("references/portfolio-steps.md", "218868e24854885d6a50be6805c00396861b7db8"));
    t("official-known.json 打包進 app(electron-builder files)", /"official-known\.json"/.test(cfg));
  }
  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
