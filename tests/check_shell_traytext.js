// shell/traytext.js:視窗之外的字(選單列的狀態行、結束確認框多的那一句、通知標題的前綴)。
// 雲端那一行的資料來自雲端主機的回報 = 不可信輸入。跑法:node tests/check_shell_traytext.js
const fs = require("fs"), path = require("path");
const { clean, cloudLine, cloudTrading, statusLine, notifTitle, quitDetail, venueLabel } = require("../shell/traytext.js");
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const after = [];   // 非同步的那幾條:檔尾等它們跑完再結算
const V = { credentials: true, pair: true, order: true, account: true };
const st = (o = {}) => ({ alive: true, cloud: { code: "OK", machine: { state: "running" } }, report: { venues: { binance: V }, halt: { halted: false }, reconciler: { alive: true } }, ...o });
const L = { moneyPaper: "模擬", moneyReal: "真錢", stOn: "執行中", stPaused: "已暫停", stUnknown: "讀不到狀態" };
const TPL = "雲端：{money} · {state}";
const j = (x) => JSON.stringify(x);

t("雲端在下單:Binance · 執行中(Wei 0.0.6:{money} 槽寫交易所名,不寫「真錢」)", j(cloudLine(st())) === '{"money":"real","venue":"binance","state":"on"}' && statusLine(TPL, cloudLine(st()), L) === "雲端：Binance · 執行中");
t("只有模擬帳戶 → 模擬(記號寫「模擬」);混著真的 → real、venue 是排序後第一家真的", cloudLine(st({ report: { venues: { paper: V }, reconciler: { alive: true } } })).money === "paper"
  && statusLine(TPL, cloudLine(st({ report: { venues: { paper: V }, reconciler: { alive: true } } })), L) === "雲端：模擬 · 執行中"
  && j(cloudLine(st({ report: { venues: { paper: V, okx: V }, reconciler: { alive: true } } }))) === '{"money":"real","venue":"okx","state":"on"}');
t("交易所名照表(OKX / Gate.io / BingX 不是首字大寫);表外 id 首字大寫;長得不像 id 的回空;舊呼叫端沒帶 venue → 退回「真錢」",
  statusLine(TPL, { money: "real", venue: "okx", state: "on" }, L) === "雲端：OKX · 執行中" && statusLine(TPL, { money: "real", venue: "gateio", state: "on" }, L) === "雲端：Gate.io · 執行中"
  && statusLine(TPL, { money: "real", venue: "bingx", state: "on" }, L) === "雲端：BingX · 執行中" && statusLine(TPL, { money: "real", venue: "kraken", state: "on" }, L) === "雲端：Kraken · 執行中"
  && venueLabel("<b>") === "" && venueLabel("A B") === "" && venueLabel(5) === "" && statusLine(TPL, { money: "real", state: "on" }, L) === "雲端：真錢 · 執行中");
{ const LT = { ...L, venueCapital: "群益", venuePresident: "統一期貨" };
  t("台灣券商寫翻好的名字(群益 / 統一期貨),不是 id 首字大寫;字還沒交 → 整行不出",
    statusLine(TPL, { money: "real", venue: "capital", state: "on" }, LT) === "雲端：群益 · 執行中"
    && statusLine(TPL, { money: "real", venue: "president", state: "paused" }, LT) === "雲端：統一期貨 · 已暫停"
    && statusLine(TPL, { money: "real", venue: "capital", state: "on" }, L) === null && statusLine(TPL, { money: "real", venue: "president", state: "on" }, L) === null
    && statusLine(TPL, cloudLine(st({ report: { venues: { capital: V }, reconciler: { alive: true } } })), LT) === "雲端：群益 · 執行中"); }
t("已暫停", cloudLine(st({ report: { venues: { binance: V }, halt: { halted: true }, reconciler: { alive: true } } })).state === "paused");
t("讀不到新狀態(alive=false:連不上 / 回報過舊)→ 不講執行中也不講已暫停", cloudLine(st({ alive: false })).state === "unknown" && cloudLine(st({ alive: false, report: { venues: { binance: V }, halt: { halted: true } } })).state === "unknown");
t("主機重開後對帳器停著(reconciler.stopped.reason = machine_restart)→ 已暫停(同畫面),不是不明",
  cloudLine(st({ report: { venues: { binance: V }, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } } })).state === "paused"
  && cloudLine(st({ report: { venues: { binance: V }, reconciler: { alive: false, stopped: { reason: "other" } } } })).state === "notStarted"
  // 沒有金額、主機上有策略照自己的排程在跑:不說尚未啟動;排程讀不到整行不出;有金額照舊
  && [[["g"], {}, "ownRun"], [["g"], { a: 0 }, "ownRun"], [["g"], { a: 5 }, "notStarted"], [[], {}, "notStarted"], [null, {}, null], [null, { a: 5 }, "notStarted"]].every(([own, amounts, want]) => { const l = cloudLine(st({ report: { venues: { binance: V }, config: { amounts }, own_schedule: own, reconciler: { alive: false } } })); return (l && l.state) === want; })
  && cloudLine(st({ alive: false, report: { venues: { binance: V }, reconciler: { alive: false, stopped: { reason: "machine_restart" } } } })).state === "unknown");
{ const Cg = (o, halt) => st({ report: { venues: { binance: V }, halt: halt || {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1, ...o } } } });
  const LL = { ...L, stMayTrade: "可能仍在下單" };
  t("主機重開沒停住(gated === false 嚴格)→ 可能仍在下單:「雲端：真錢 · 可能仍在下單」;結束確認框不替它背書(cloudTrading false)",
    cloudLine(Cg({ gated: false })).state === "mayTrade" && statusLine(TPL, cloudLine(Cg({ gated: false })), LL) === "雲端：Binance · 可能仍在下單" && cloudTrading(Cg({ gated: false })) === false);
  t("…已按暫停 → 已暫停;gated true / 缺欄位 → 已暫停;缺 stMayTrade 那個字 → 整行不顯示",
    cloudLine(Cg({ gated: false }, { halted: true })).state === "paused" && cloudLine(Cg({ gated: true })).state === "paused" && cloudLine(Cg({})).state === "paused"
    && statusLine(TPL, cloudLine(Cg({ gated: false })), L) === null); }
{ // 「讀不到狀態」只給真的讀不到(連不上 / 回報過舊);讀得到、對帳器只是沒在跑 = 雲端頁同一句「尚未啟動下單」(trade.js trStateParts 的 dead)
  const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
  const zh = (k) => { const i = S.indexOf("zh:"), m = new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"').exec(S.slice(i)); return m && m[1]; };
  const en = (k) => { const m = new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"').exec(S.slice(0, S.indexOf("zh:"))); return m && m[1]; };
  const LZ = { moneyReal: "真錢", moneyPaper: "模擬", stOn: zh("tm.stOn"), stPaused: zh("tm.stPaused"), stUnknown: zh("tm.stUnknown"), stNotStarted: zh("tr.notStarted") };
  const idle = st({ report: { venues: { binance: V }, halt: { halted: false }, reconciler: { alive: false, heartbeat_at: 5 } } });
  const gone = st({ alive: false, report: { venues: { binance: V }, halt: { halted: false }, reconciler: { alive: false } } });
  t("讀得到、下單程式沒在跑 → 「雲端：Binance · 尚未啟動下單」(跟雲端頁同一句,不是讀不到狀態)", cloudLine(idle).state === "notStarted" && statusLine(TPL, cloudLine(idle), LZ) === "雲端：Binance · 尚未啟動下單");
  t("讀不到(alive=false)→ 照舊「雲端：Binance · 讀不到狀態」", cloudLine(gone).state === "unknown" && statusLine(TPL, cloudLine(gone), LZ) === "雲端：Binance · 讀不到狀態");
  t("兩條路的字不一樣(zh / en 都是):同一份報告只差 alive", zh("tr.notStarted") !== zh("tm.stUnknown") && en("tr.notStarted") && en("tr.notStarted") !== en("tm.stUnknown"));
  t("尚未啟動不替雲端背書(結束確認框不說雲端在下單)", cloudTrading(idle) === false);
  const trSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"), mainSrc2 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  t("接線:renderer 交 stNotStarted = tr.notStarted(雲端頁那一句);主行程的 tmLabels 有這個 key(沒有的話 trade-labels 會把它濾掉)",
    /stNotStarted: t\("tr\.notStarted"\)/.test(trSrc) && /\bstNotStarted: ""/.test(mainSrc2.slice(mainSrc2.indexOf("let tmLabels = {"), mainSrc2.indexOf("};", mainSrc2.indexOf("let tmLabels = {")))));
  t("缺 stNotStarted 那個字 → 整行不顯示(不拿讀不到狀態頂替)", statusLine(TPL, cloudLine(idle), L) === null);
  // 稽核 L2:報告帶 error(這一輪 build 失敗)= 雲端頁的 trExecState 第一條就回 unknown;選單列同一句,不講尚未啟動 / 執行中 / 已暫停
  const errd = (rec, halt) => st({ report: { error: "build failed", venues: { binance: V }, halt: halt || { halted: false }, reconciler: rec } });
  t("報告帶 error:一律「讀不到狀態」(對帳器沒心跳、有心跳、已暫停都一樣),跟雲端頁同一句",
    [errd({ alive: false }), errd({ alive: true }), errd({ alive: false }, { halted: true })].every((x) => cloudLine(x).state === "unknown")
    && statusLine(TPL, cloudLine(errd({ alive: false })), LZ) === "雲端：Binance · 讀不到狀態" && cloudTrading(errd({ alive: true })) === false); }
{ // 選單列圖示旁不放任何小點(Wei 09-23):本機新版、雲端新版都不點;「新版已下載」那一行留在選單裡
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), tt = require("../shell/traytext.js");
  t("選單列圖示旁沒有小點:main.js 不呼叫 setTitle;雲端那條規則不留死碼;選單的「新版已下載」照留", !/\.setTitle\(/.test(mainSrc)
    && !/cloudUpdateWaiting|cloudNeedsUpdate/.test(mainSrc) && !("cloudNeedsUpdate" in tt) && /m\.update \? \[\{ label: m\.update\.restarting \? tmLabels\.restarting : tmLabels\.updateReady \+ \(m\.update\.ask && !m\.update\.busy \? "…" : ""\), enabled: !m\.update\.busy, click: /.test(mainSrc)); }
{ // 連上的規則(Wei 09-23):pair 沒帶 = 連上,只有 pair: false 不算;main.js 的 venueReady 同一條
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const S = (v) => ({ alive: true, running: true, cloud: { code: "OK", machine: { state: "running" } }, report: { venues: { paper: v }, reconciler: { alive: true } } });
  t("連上的規則(稽核 S-2 撤回放寬):四個欄位都要;缺 pair 或 pair: false 都不算連上,三處同一條", cloudLine(S({ credentials: true, pair: true, order: true, account: true })) !== null
    && cloudLine(S({ credentials: true, order: true, account: true })) === null && cloudLine(S({ credentials: true, pair: false, order: true, account: true })) === null
    && /const venueReady = \(v\) => !!\(v && v\.credentials && v\.pair && v\.order && v\.account\);/.test(mainSrc)
    && !/pair !== false/.test(mainSrc) && !/pair !== false/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "traytext.js"), "utf8"))); }
{ // 頁首不出〔解除暫停〕(Wei 12-15 裁示 8):release 那條例外整段拿掉;trade_started 只有一處,啟動框的 intent 照傳
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const preload = fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8");
  const tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  t("解除暫停退場:主行程不再看 release、renderer 不送 release;preload 照帶 intent、trade_started 只記一處",
    /if \(cmd === "resume" \|\| cmd === "resume_wait"\) Promise\.resolve\(out\)/.test(mainSrc) && !/"release"/.test(mainSrc)
    && /tradeSend: \(cmd, args, requestId, intent, stops\) => ipcRenderer\.invoke\("trade-send", cmd, args, requestId, intent, stops\),/.test(preload)
    && /ipcMain\.handle\("trade-send", async \(e, cmd, args, _requestId, intent, since\) =>/.test(mainSrc)
    && !/"release"\)/.test(tr) && !/trAskRelease/.test(tr) && (mainSrc.match(/trade_started/g) || []).length === 1); }
{ /* 稽核 R1:整條鏈一段都不 mock —— trSend → envApi(local)→ **真的 preload.js** → main.js 的遙測判斷式與 mode／pre 解析。
     上一版從 preload 起跳,漏掉 envApi 那一段(`o[k] = (...a) => host[k](...a)`):把它改成只轉兩個參數,測試照樣全綠,
     trade_started 的 mode／pre 卻全退成照指令猜。起點往上搬一層,那一段就被蓋住了 */
  const vm = require("vm"), R = path.join(__dirname, "..", "shell");
  const trSrc = fs.readFileSync(path.join(R, "renderer", "trade.js"), "utf8"), mainSrc = fs.readFileSync(path.join(R, "main.js"), "utf8");
  // ① 真的 preload.js,只把 electron 換成記錄器
  const invoked = []; let api = null;
  const pctx = { require: (m) => (m === "electron" ? { contextBridge: { exposeInMainWorld: (_k, o) => { api = o; } }, ipcRenderer: { invoke: (...a) => { invoked.push(a); return Promise.resolve({ ok: true }); }, on: () => {}, send: () => {} } } : require(m)), console };
  pctx.process = { platform: process.platform, argv: [] };   // preload 讀 process.platform(Windows 捲軸記號)與 process.argv(附件檔名上限);vm 裡沒有 Node 的 process
  vm.createContext(pctx); vm.runInContext(fs.readFileSync(path.join(R, "preload.js"), "utf8"), pctx);
  // ② 真的 renderer:ENV_API / envApi / trSend,其餘依賴給最小替身
  const body = (n) => { const i2 = trSrc.indexOf("function " + n + "("); let d = 0, k = trSrc.indexOf("{", i2); for (; k < trSrc.length; k++) { if (trSrc[k] === "{") d++; else if (trSrc[k] === "}" && --d === 0) break; } return trSrc.slice(i2, k + 1); };
  const pick = (re) => trSrc.match(re)[0];
  const env = { console, t: (k) => k, host: api };
  vm.createContext(env);
  vm.runInContext([pick(/const ENV_API = \[[^\]]*\];/), pick(/const ENV_CLOUD_CMDS = \[[^\]]*\];/), body("envApi"), body("envCloudList"), pick(/const TR_ACCT_SCOPED_CMDS = \[[^\]]*\];/), body("trSendKey"),   // trSend 的單飛／request_id 鍵分帳戶(程式稽核 r2 N2)
    ["trNotOwner", "trOwnerEp", "trSameOwner"].map(body).join("\n"), /function trStopMark\([^\n]*/.exec(trSrc)[0], /function trStartSeq\([^\n]*/.exec(trSrc)[0], trSrc.slice(trSrc.indexOf("async function trSend("), trSrc.indexOf("\n/* 送「會改變執行狀態」的指令"))].join("\n"), env);
  vm.runInContext("TR = { env: 'local', pending: null, sending: {}, reqIds: {}, api: envApi('local', host) }", env);
  // ③ main.js 的參數表、遙測判斷式與 mode／pre 解析,逐字切出來跑
  const params = mainSrc.match(/ipcMain\.handle\("trade-send", async \(([^)]*)\) =>/)[1];
  const i0 = mainSrc.indexOf('if (cmd === "resume" || cmd === "resume_wait") Promise.resolve(out)');
  const cond = mainSrc.slice(i0, mainSrc.indexOf(" Promise.resolve(out)", i0)).replace(/^if /, "");
  const h0 = mainSrc.indexOf("const how = /^start:", i0), howSrc = mainSrc.slice(h0 + "const how = ".length, mainSrc.indexOf(";\n", h0));
  const tracks = new Function(params, "return !!" + cond + ";"), howOf = new Function(params, "const h = " + howSrc + "; return h[1] + \":\" + h[2];");
  const fires = (a) => tracks.apply(null, [{}].concat((a || []).slice(1))), how = (a) => howOf.apply(null, [{}].concat((a || []).slice(1)));
  after.push(vm.runInContext("trSend(TR, 'resume_wait', {}, 'start:wait:catch')", env).then(() => {
    const st = invoked[0]; invoked.length = 0;
    return vm.runInContext("trSend(TR, 'resume', {})", env).then(() => {
      t("R1 全鏈(trSend → envApi → 真的 preload → main 判斷式):啟動框的 intent 原樣送到主行程、記 mode／pre;沒帶 intent 的舊路照指令猜,兩條都記「開始下單」",
        JSON.stringify(st) === '["trade-send","resume_wait",{},null,"start:wait:catch",null]' && fires(st) === true && how(st) === "wait:catch"
        && JSON.stringify(invoked[0]) === '["trade-send","resume",{},null,null,null]' && fires(invoked[0]) === true && how(invoked[0]) === "catch:catch", [st, invoked[0]]);
    });
  })); }
{ /* 選單列的更新那一行(v4 §4 / mockup §4):只有 app 新版已暫存好時多一行「重新啟動以完成更新」(不可點、沒有點、沒有徽章),
     前後各一條分隔線;雲端的更新**不進選單列**(v4 全 app 只有三個可見狀態:cloudUpdateLine 與「打開 Blave 更新…」那兩句退場,open-about 也退場) */
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), tt = require("../shell/traytext.js"), pre2 = fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8");
  const appSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8"), trSrc2 = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
  const zh = (k) => { const m = new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"').exec(S.slice(S.indexOf("zh:"))); return m && m[1]; }, en = (k) => { const m = new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"').exec(S.slice(0, S.indexOf("zh:"))); return m && m[1]; };
  const menuBody = mainSrc.slice(mainSrc.indexOf("function trayMenu(m)"), mainSrc.indexOf("function trayDockMenu("));
  // 0.1.9 起選單一組一組排(trayGroups:組與組之間一條分隔線,缺席的組連它上面那條一起不出;行為在 tests/check_shell_tray_resident.js 跑)
  t("v4 選單列:新版已暫存好(updateWaiting = ready | blocked)才多一組,字是 tm.updateReady、0.1.10 起可按(下單中「…」、回合中停用)、自成一組(前後有分隔線);那一行進 trayKey、也是 tooltip",
    /m\.update \? \[\{ label: m\.update\.restarting \? tmLabels\.restarting : tmLabels\.updateReady \+ \(m\.update\.ask && !m\.update\.busy \? "…" : ""\), enabled: !m\.update\.busy, click: /.test(menuBody)
    && /const updateWaiting = \(\) => \{ try \{ const p = updater\(\)\.state\(\)\.phase; return p === "blocked" \|\| p === "ready"; \}/.test(mainSrc)
    && /update: updateWaiting\(\) \|\| restarting \? \{ ask: /.test(mainSrc) && /m\.update \? tmLabels\.updateReady : ""/.test(mainSrc) && /tray\.setToolTip\(m\.alert && m\.local \? m\.full \|\| m\.local : m\.update \? \(m\.update\.restarting \? tmLabels\.restarting : tmLabels\.updateReady\) : m\.full \|\| m\.local \|\| app\.name\)/.test(mainSrc));
  t("v4 選單列:那一行的字「重新啟動以完成更新 / Restart to finish updating」(renderer 交 tm.updateReady;主行程的英文預設同一句)",
    zh("tm.updateReady") === "重新啟動以完成更新" && en("tm.updateReady") === "Restart to finish updating" && /updateReady: t\("tm\.updateReady"\)/.test(trSrc2) && /updateReady: "Restart to finish updating",/.test(mainSrc));
  t("v4 選單列:雲端的更新不進選單列——traytext 沒有 cloudUpdateLine、main.js 沒有 trayCloudUpdate / openAbout / open-about、preload / app.js 沒有 onOpenAbout、trade.js 不交那兩個字、字串表也沒有",
    !("cloudUpdateLine" in tt) && !/cloudUpdateLine|trayCloudUpdate|openAbout|open-about|cloudUpdate:|cloudUpdateStale/.test(mainSrc) && !/onOpenAbout|open-about/.test(pre2) && !/onOpenAbout/.test(appSrc)
    && !/cloudUpdate|cloudUpdateStale/.test(trSrc2) && zh("tm.cloudUpdate") === null && zh("tm.cloudUpdateStale") === null && en("tm.cloudUpdate") === null);
  t("v4 選單列:選單裡沒有別的更新字(沒有「打開 Blave 更新」「有新版」那類句子)", !/Open Blave to update|new version \{nv\}/.test(mainSrc)); }
{ // T1:主行程只收預設物件裡已經有的 key(for k of Object.keys(tmLabels)):畫面交過來、預設沒有的字會被靜靜丟掉
  // (例:少了 stMayTrade,選單列的雲端那一行就在最該講話的狀態整行消失)。列舉 trPushLabels 交的每一個 key
  const tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"), mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const a = tr.indexOf("window.blave.tradeLabels({"), b = tr.indexOf("});", a);
  const body = tr.slice(a + "window.blave.tradeLabels(".length, b + 1).replace(/,\s*\{(?:[^{}"]|"[^"]*")*\}\)/g, ")");   // t("…", { where: … }) 裡的代入值不是 key
  const pushed = [...body.matchAll(/([A-Za-z_]\w*): /g)].map((m) => m[1]).filter((k) => k !== "lang");   // lang 另外收(main.js 直接讀 labels.lang)
  const i = mainSrc.indexOf("let tmLabels = {"), j = mainSrc.indexOf("};", i), defs = new Set([...mainSrc.slice(i, j).matchAll(/([A-Za-z_]\w*): /g)].map((m) => m[1]));
  const missing = pushed.filter((k) => !defs.has(k));
  t("T1 trPushLabels 交的每一個字,tmLabels 預設物件裡都有那個 key(不然主行程收不下)" + (missing.length ? ":缺 " + missing.join() : ""), pushed.length > 40 && missing.length === 0
    && /for \(const k of Object\.keys\(tmLabels\)\)/.test(mainSrc) && /labels\.lang === "zh"/.test(mainSrc));
  // 反方向(round-2 稽核 T1):選單列用到的每一個字,畫面都要交——預設物件有但沒人交,換語言後那一行就停在英文預設
  // (更糟的是 stMayTrade:預設是英文,zh 用戶在 C 裡看到的是英文)。列舉 traytext.js 的 labels.* 與 main.js 的 tmLabels.st*
  const trayUsed = [...new Set([...fs.readFileSync(path.join(__dirname, "..", "shell", "traytext.js"), "utf8").matchAll(/\blabels\.([A-Za-z_]\w*)/g)].map((m) => m[1])
    .concat([...mainSrc.matchAll(/\btmLabels\.(st[A-Z]\w*)/g)].map((m) => m[1])))].filter((k) => k !== "lang");
  const unpushed = trayUsed.filter((k) => pushed.indexOf(k) < 0);
  t("T1 反方向:選單列用到的每一個字(含 stMayTrade)trPushLabels 都有交" + (unpushed.length ? ":沒交 " + unpushed.join() : ""), trayUsed.length >= 6 && trayUsed.indexOf("stMayTrade") >= 0 && unpushed.length === 0 && trayUsed.every((k) => defs.has(k))); }
t("對帳器心跳不在(報告讀得到)→ 不講執行中,講尚未啟動下單", cloudLine(st({ report: { venues: { binance: V }, reconciler: { alive: false } } })).state === "notStarted");
t("沒有可講的 → null(整行不顯示):沒登入、沒主機、啟動中、停機、沒回報、沒連好交易所、還沒問到", [null, undefined, {}, st({ cloud: { code: "NO_LOGIN" } }), st({ cloud: { code: "OK", machine: { state: "none" } } }), st({ cloud: { code: "OK", machine: { state: "starting" } } }),
  st({ cloud: { code: "OK", machine: { state: "stopped" } } }), st({ report: null }), st({ report: { venues: {} } }), st({ report: { venues: { binance: { credentials: true } } } }), st({ report: "x" }), st({ report: { venues: "x" } })].every((s) => cloudLine(s) === null));
t("結束確認框那一句:只有「確定在下單」才說(那一句是在替雲端做保證)", cloudTrading(st()) === true && cloudTrading(st({ alive: false })) === false && cloudTrading(st({ report: { venues: { binance: V }, halt: { halted: true }, reconciler: { alive: true } } })) === false && cloudTrading(null) === false);

// 不可信輸入
t("場所 id 長得不像 id 的不算(雲端主機寫得進去的字串不拿來判斷、更不顯示)", cloudLine(st({ report: { venues: { "<img src=x>": V, "A B": V, ["x".repeat(40)]: V }, reconciler: { alive: true } } })) === null);
t("輸出只由我們自己的字組成:回報裡塞什麼字串都進不了那一行", (() => { const s = st(); s.report.halt = { halted: false, source: "‮gnp.exe", at: "<b>" }; s.report.venues.binance.label = "EVIL"; s.cloud.machine.os_type = "EVIL"; const out = statusLine(TPL, cloudLine(s), L); return out === "雲端：Binance · 執行中"; })());
t("clean:控制字元、零寬、bidi 覆寫、換行都拿掉;過長截斷", clean("a\u0000b\nc‮d​e", 40) === "a b c d e" && clean("x".repeat(100), 10).length === 10 && clean("x".repeat(100), 10).endsWith("…") && clean(5) === "" && clean(null) === "");
t("字還沒交(任何一個要用到的是空的)→ 整行不顯示,不拿英文硬湊(模擬那一行要 moneyPaper;交易所名不是交的字,不受影響)", statusLine("", cloudLine(st()), L) === null && statusLine(TPL, cloudLine(st()), { ...L, stOn: "" }) === null
  && statusLine(TPL, cloudLine(st({ report: { venues: { paper: V }, reconciler: { alive: true } } })), { ...L, moneyPaper: "" }) === null && statusLine(TPL, cloudLine(st()), { ...L, moneyReal: "" }) === "雲端：Binance · 執行中"
  && statusLine(TPL, null, L) === null && statusLine(TPL, cloudLine(st()), null) === null);
t("字本身帶控制字元(renderer 交來的也過一次 clean)", statusLine("雲端：{money}\n· {state}", cloudLine(st()), L) === "雲端：Binance · 執行中");
{ // Wei 0.0.6 接線:這台電腦那一行帶 venue;選單列不再另列一行交易所名;結束確認框的 {venue} 走同一張表;renderer 的頂列記號 / 視窗標題也寫交易所名、tr.tb 拿掉
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), trSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  t("main.js:trayLocalLine 走 TT.localLine(帶 venue;0.1.9 起沒在下單也講)、沒有那一行 venueName(live.venue)、venueName 走 TT.venueLabel;trade.js:記號與視窗標題走 envVenueText、tr.tb 不在;.po 也拿掉 tr.tb",
    /function trayLocalLine\(live, st\) \{\n\s*const l = trayDayLine\(st\), base = l && TT\.statusLine\(l\.money \? tmLabels\.stLocal : tmLabels\.stLocalOnly, l, tmLabels\);\n\s*if \(!base\) return live \? tmLabels\.running : null;/.test(mainSrc)
    && /const trayLine = \(st\) => TT\.trayAcct\(st, TT\.localLine\(st, lastTray \|\| lastVenue\)\);/.test(mainSrc) && !/label: venueName\(live\.venue\)/.test(mainSrc) && /id === "paper" \? tmLabels\.paperVenue : TT\.venueLabel\(id\)/.test(mainSrc)
    && /tm\.textContent = envVenueText\(mny, id\);/.test(trSrc) && /const money = envVenueText\(cur\.money, cur\.venue\);/.test(trSrc) && !/"tr\.tb"/.test(trSrc)
    && ["zh", "en"].every((l) => !/msgid "tr\.tb"\n/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8"))));
  // 結束確認框的 {venue}:表上的照表;表外 id 首字大寫;長得不像 id(venueLabel 回空)也退回首字大寫的原字——那句不能變成「部位留在。」
  const TT = require("../shell/traytext.js"), tmLabels = { paperVenue: "模擬交易" };
  const venueName = eval("(" + mainSrc.match(/const venueName = (\([^\n]*?);\s*$/m)[1] + ")");
  t("main.js venueName:paper → 模擬交易;okx → OKX;kraken → Kraken;「my venue」→ My venue(不是空字串);空 → 空", venueName("paper") === "模擬交易" && venueName("okx") === "OKX" && venueName("kraken") === "Kraken"
    && venueName("my venue") === "My venue" && venueName("") === "" && venueName(null) === "");
  tmLabels.venueCapital = "群益期貨"; tmLabels.venuePresident = "統一期貨";
  t("main.js venueName:台灣券商用 renderer 交的中文名(群益期貨 / 統一期貨);還沒交退回 id 那條", venueName("capital") === "群益期貨" && venueName("president") === "統一期貨"
    && (delete tmLabels.venueCapital, venueName("capital") === "Capital")); }
t("通知標題的前綴:有才加;結束框的那一句:有才加、隔一行", notifTitle("這台電腦：", "下單失敗") === "這台電腦：下單失敗" && notifTitle("", "下單失敗") === "下單失敗" && quitDetail("A", "B") === "A\n\nB" && quitDetail("A", "") === "A");

// 接線(main.js 原文)
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
t("main.js:選單列不為了雲端那一行去啟動輪詢(雲端宿主沒啟動過 = 沒有那一行)", /const cloudSt = \(\) => \(_cloud && _cloud\.isRunning\(\) \? _cloud\.status\(\) : null\);/.test(src) && !/cloudSt = [^\n]*cloudHost\(\)/.test(src));
t("main.js:雲端那一行、提醒點進 trayKey(狀態變了才會重畫)", /const m = \{[^\n]*cloud: trayCloudLine\(\)[^\n]*\n\s*alert: TT\.localAlert\(st, TT\.localLine\(st, lastVenue\)\) \};\n[^\n]*\n\s*const key = JSON\.stringify\(\[show, m,/.test(src));
t("main.js:暫停只給這台電腦——選單列、Dock、失敗框三處都用 pauseLabel(),而且都只送本機的 halt", (src.match(/pauseLabel\(\)/g) || []).length >= 4 && !/label: tmLabels\.pause,/.test(src) && (src.match(/click: pauseFromMenu/g) || []).length === 2);
t("main.js:本機 P1 通知、暫停通知(選單列、手機)、內建瀏覽器要用戶回來的通知、0.1.70 開機提醒與重複提醒(有內文、只有標題兩種)、Hyperliquid 私鑰不見、0.2.10 併成一則的那則,標題都過前綴", (src.match(/TT\.notifTitle\(tmLabels\.notifPrefixLocal,/g) || []).length === 9 && !/new Notification\(\{ title: tmLabels\["ev_"/.test(src));
t("main.js:結束確認框多的那一句只在雲端確定在下單時加", /TT\.quitDetail\([^\n]*TT\.cloudTrading\(cloudSt\(\)\) \? tmLabels\.quitCloudNote : ""\)/.test(src));
t("main.js:app 選單的兩個視角送 env-switch,只送自家頁面、只有兩個固定值", /click: \(\) => onEnv\("local"\)/.test(src) && /click: \(\) => onEnv\("cloud"\)/.test(src) && (src.match(/onEnv\(/g) || []).length === 2 && /appMenuTemplate\(tmLabels, dev, full, envSwitchFromMenu,/.test(src) && (src.match(/envSwitchFromMenu\(/g) || []).length === 1 && /isOurPageUrl\(w\.webContents\.getURL\(\)\)\) w\.webContents\.send\("env-switch", env\)/.test(src));
t("main.js:官網入口是固定常數、語言段只有兩個值(renderer 交來的 lang 走白名單)", /const SITE_URL = \{ zh: "https:\/\/blave\.org\/zh", en: "https:\/\/blave\.org\/en" \};/.test(src) && /if \(labels\.lang === "zh" \|\| labels\.lang === "en"\) uiLang = labels\.lang;/.test(src) && /shell\.openExternal\(SITE_URL\[siteLang\(\)\]\)/.test(src));
t("main.js:發佈版的選單不放重新載入與開發者工具", /const dev = !\(app\.isPackaged && require\("\.\/package\.json"\)\.blaveRelease\);/.test(src) && /\.\.\.\(dev \? \[\{ role: "reload" \}/.test(src));
const pre = fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8");
t("preload:renderer 待接的三個入口都在", /minVersionState:/.test(pre) && /onMinVersionState:/.test(pre) && /onEnvSwitch:/.test(pre));
// app 選單不中英混語(設計師 spec-desktop-005 §1):每一格都帶 label、字跟 app 的語言走;編輯選單沒有替代 / 語音;全螢幕只有一格、字跟著狀態換
{ const fs = require("fs"), path = require("path");
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const cutM = (a, b) => { const i = mainSrc.indexOf(a); return mainSrc.slice(i, mainSrc.indexOf(b, i)); };
  const app = { name: "Blave" };
  const MENU_EN = eval("(" + cutM("const MENU_EN = ", " };\n").replace("const MENU_EN = ", "") + " })");
  const appMenuTemplate = eval("(" + cutM("function appMenuTemplate", "\nfunction appMenuSync") + ")");
  const po = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "zh.po"), "utf8"), zh = {};
  for (const m of po.matchAll(/msgid "menu\.([A-Za-z]+)"\nmsgstr "([^"]*)"/g)) zh["menu" + m[1][0].toUpperCase() + m[1].slice(1)] = m[2];
  const items = (tpl) => { const out = []; const walk = (xs, top) => xs.forEach((x) => { if (x.type !== "separator") out.push({ ...x, top }); if (x.submenu) walk(x.submenu, false); }); walk(tpl, true); return out; };
  const dev = (tpl) => items(tpl).filter((x) => ["reload", "forceReload", "toggleDevTools"].includes(x.role));
  const onFull = () => {};
  const tz = appMenuTemplate(zh, false, false, () => {}, () => {}, onFull), tzFull = appMenuTemplate(zh, false, true, () => {}, () => {}, onFull), ten = appMenuTemplate({}, false, false, () => {}, () => {}, onFull);
  const noLabel = items(tz).filter((x, i) => !(i === 0 && x.top) && !x.label);
  t("app 選單:除了 app 名稱那一格(系統放名字),每一格都有 label", noLabel.length === 0);
  // 「對話分頁 {n}」是主行程代數字的那一格(⌘1–⌘8):比對時把數字換回 {n}
  const fromCat = (cat, label) => Object.values(cat).includes(label) || Object.values(cat).includes(String(label).replace(/\d+$/, "{n}"));
  t("app 選單:zh 介面每一格的字都來自 zh.po(沒有一格退回英文)", items(tz).slice(1).every((x) => fromCat(zh, x.label)) && Object.keys(MENU_EN).every((k) => zh[k]));
  const tabs = items(tz).filter((x) => /^CmdOrCtrl\+[1-9]$/.test(x.accelerator || ""));
  t("app 選單「顯示」:⌘1–⌘9 切對話分頁也列出(QA 0159 R4-10);只顯示不註冊(畫面 keydown 接),⌘9 = 最後一個",
    tabs.length === 9 && tabs.every((x) => x.registerAccelerator === false && typeof x.click === "function") && tabs[0].label === zh.menuTabN.replace("{n}", "1") && tabs[8].label === zh.menuTabLast
    && tz[3].submenu.findIndex((x) => x.accelerator === "CmdOrCtrl+1") > tz[3].submenu.findIndex((x) => x.accelerator === "Cmd+Shift+2"));
  t("app 選單:字照 spec §1.2 / Wei 拍板(顯示;隱藏 Blave、結束 Blave 帶空格,同選單列圖示與結束確認框;拷貝;沒有「設定⋯」)",
    tz[3].label === "顯示" && items(tz).some((x) => x.role === "hide" && x.label === "隱藏 Blave") && items(tz).some((x) => x.role === "quit" && x.label === "結束 Blave")
    && /msgid "tm\.quitGo"\nmsgstr "結束 Blave"/.test(po)
    && items(tz).some((x) => x.role === "copy" && x.label === "拷貝") && !items(tz).some((x) => /設定|Settings/.test(x.label || "")));
  t("app 選單:還沒交字時整份是英文退路(Title Case 的 This Computer)", items(ten).slice(1).every((x) => fromCat(MENU_EN, x.label)) && items(ten).some((x) => x.label === "This Computer"));
  t("編輯選單逐項列:沒有 editMenu 整包(不帶 Substitutions / Speech),複製貼上的 role 都在", !items(tz).some((x) => /Menu$/.test(x.role || ""))
    && ["undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "delete", "selectAll"].every((r) => items(tz).some((x) => x.role === r)));
  const fs1 = (tpl) => items(tpl).filter((x) => /全螢幕|Full Screen/.test(x.label || ""));
  t("全螢幕只有一格、不帶 role(帶 togglefullscreen role 時 macOS 會再插一份 🌐F 的),自己的 click + ⌃⌘F;字跟著狀態換(進入 / 離開)",
    !items(tz).some((x) => /fullscreen/i.test(x.role || "")) && fs1(tz).length === 1 && fs1(tz)[0].label === "進入全螢幕" && fs1(tz)[0].accelerator === "Ctrl+Cmd+F" && fs1(tz)[0].click === onFull
    && fs1(tzFull).length === 1 && fs1(tzFull)[0].label === "離開全螢幕" && fs1(ten)[0].label === "Enter Full Screen");
  t("視窗與輔助說明選單帶 role(系統認得,自己加視窗清單與搜尋)", tz.some((x) => x.top !== false && x.role === "window") && tz.some((x) => x.role === "help"));
  t("發佈版的選單不放重新載入與開發者工具", dev(tz).length === 0 && dev(appMenuTemplate(zh, true, false, () => {}, () => {})).length === 3
    && /const dev = !\(app\.isPackaged && require\("\.\/package\.json"\)\.blaveRelease\);/.test(mainSrc));
  const body = cutM("function appMenuSync()", "\n}\n");
  t("換語言、進出全螢幕、結束要不要先問(…)會重建選單(key 含語言、全螢幕、ask、tm.quit、每一個 menu 字);視窗的 enter/leave-full-screen 叫它", /JSON\.stringify\(\[uiLang, full, ask, tmLabels\.quit, Object\.keys\(MENU_EN\)\.map\(\(k\) => tmLabels\[k\]\)\]\)/.test(body)
    && /win\.on\("enter-full-screen", appMenuSync\); win\.on\("leave-full-screen", appMenuSync\);/.test(mainSrc));
  t("renderer 交每一個 menu 字;主行程每一個 menu 鍵預設空的(= 用英文退路)", /\.\.\.Object\.fromEntries\(TR_MENU_KEYS\.map/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"))
    && /\.\.\.Object\.fromEntries\(Object\.keys\(MENU_EN\)\.map\(\(k\) => \[k, ""\]\)\)/.test(mainSrc));
  const trSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const keys = eval(/const TR_MENU_KEYS = (\[[\s\S]*?\]);/.exec(trSrc)[1]).map((k) => "menu" + k.charAt(5).toUpperCase() + k.slice(6));
  t("renderer 交的鍵跟主行程的鍵一模一樣(少一個 = 那一格永遠是英文)", JSON.stringify(keys.slice().sort()) === JSON.stringify(Object.keys(MENU_EN).sort())); }
{ // T2:真的跑一次 trPushLabels(zh)——T1 用正規式讀原始碼,`//` 註解吃掉同一行後面的 key 它看不出來(0.1.27 稽核:ev_order_error 被吃掉,中文本機「下單失敗」通知變英文)
  const vm = require("vm"), tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"), mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const S = vm.runInNewContext(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + ";STRINGS");
  const src = (a, b) => tr.slice(tr.indexOf(a), tr.indexOf(b, tr.indexOf(a)) + b.length);
  let got = null;
  vm.runInNewContext(src("function trPushLabels()", "\n}\n") + src("function trAcctAskSay(", "\n}\n") + src("const TR_FB_REASON = ", "\n") + src("const trFbReason = ", "\n") + src("function trFbStopNote(", "\n") + src("function trPadName(", "\n") + "const trVenueLabel = (v) => v;" + src("const TR_MENU_KEYS = [", "];") + src("const TR_WORD_KEYS = [", "\nconst trOrderWordLabels = ") + src(" () => TR_WORD_KEYS.reduce(", ";\n") + ";trPushLabels();",
    { window: { blave: { platform: "darwin", tradeLabels: (o) => { got = o; } } }, LANG: "zh", t: (k) => S.zh[k] || S.en[k] || k });
  const i = mainSrc.indexOf("let tmLabels = {"), defs = [...mainSrc.slice(i, mainSrc.indexOf("};", i)).matchAll(/((?:ev|xw|fb)_\w+): /g)].map((m) => m[1]);
  const bad = defs.filter((k) => !got || typeof got[k] !== "string" || !/[\u4e00-\u9fff]/.test(got[k]));
  t("T2 中文本機的 P1 通知:主行程每一個 ev_*、xw_*、fb_* 字 trPushLabels 都交了中文" + (bad.length ? ":缺 " + bad.join() : ""), defs.length >= 10 && bad.length === 0
    && got.ev_order_error === "下單失敗" && got.ev_order_error_n === S.zh["tm.evOrderErrNote"]); }
// ── 0.1.71 留存 P1 §5:選單列狀態行尾併上當日損益與成交筆數(本機、雲端都加;Wei 12-04)。當日損益 = 總覽同一份 today;成交 = 交易歷史同一份 orders,台北日、模擬也算
{ const TT = require("../shell/traytext.js"), D = TT.dayTail, LB = { stDayPnl: "當日損益 {v}", stFills: "成交 {n} 筆", stFill: "成交 1 筆" };
  const NOW = Date.UTC(2026, 11, 4, 3, 0, 0), iso = (ms) => new Date(ms).toISOString().slice(0, 19);   // 台北 12-04 11:00
  const rep = (orders, venues) => ({ venues: venues || { paper: V }, orders });
  const o = (ms, extra) => Object.assign({ ts: iso(ms), exchange: "paper", symbol: "BTCUSDT" }, extra || {});
  const three = [o(NOW - 3600e3), o(NOW - 7200e3), o(NOW - 9 * 3600e3), o(NOW - 12 * 3600e3)];   // 最後一筆 = 台北 12-03 23:00(前一天)
  t("§5 有損益、有成交:「 · 當日損益 +12.34 USDT · 成交 3 筆」(U+00B7 前後半形空格;台北日只算今天)",
    D({ today: { pnl: 12.344, start_equity: 1000 }, ccy: "USDT", report: rep(three) }, LB, NOW) === " · 當日損益 +12.34 USDT · 成交 3 筆");
  t("§5 負數用 U+2212、千分位兩位小數;一筆用單數那句", D({ today: { pnl: -1234.5 }, ccy: "USDT", report: rep([o(NOW - 60e3)]) }, LB, NOW) === " · 當日損益 −1,234.50 USDT · 成交 1 筆");
  t("§5 四捨五入是 0:寫 0.00、不帶號;TWD 寫整數(0 寫 0)", D({ today: { pnl: 0.004 }, ccy: "USDT", report: rep([]) }, LB, NOW) === " · 當日損益 0.00 USDT"
    && D({ today: { pnl: 1234.6 }, ccy: "TWD", report: rep([]) }, LB, NOW) === " · 當日損益 +1,235 TWD" && D({ today: { pnl: -0.4 }, ccy: "twd", report: rep([]) }, LB, NOW) === " · 當日損益 0 TWD");
  t("§5 拿不到當日損益(today null／不是數字):那一欄不出、不寫 0;成交 0 筆不出;兩欄都沒有 → 空字串",
    D({ today: null, ccy: "USDT", report: rep([o(NOW - 60e3)]) }, LB, NOW) === " · 成交 1 筆" && D({ today: { pnl: NaN }, ccy: "USDT", report: rep([]) }, LB, NOW) === ""
    && D({ today: null, report: rep([o(NOW - 13 * 3600e3)]) }, LB, NOW) === "" && D(null, LB, NOW) === "");
  t("§5 送出沒確認／確認沒成交不算;別家交易所的單不算(同交易歷史 trOrdersShown);ts 是秒數也認",
    D({ report: rep([o(NOW - 60e3, { fill_state: "unconfirmed" }), o(NOW - 60e3, { fill_state: "unfilled" }), o(NOW - 60e3, { exchange: "okx" }), { ts: NOW / 1000 - 30, exchange: "paper" }]) }, LB, NOW) === " · 成交 1 筆");
  { const RAW = { credentials: true, pair: true, order: false, account: false }, multi = (ta) => ({ venues: { paper: V, okx__a2: RAW }, trade_accounts: ta, orders: [o(NOW - 60e3, { account: "paper" }), o(NOW - 60e3, { exchange: "okx", account: "okx__a2" }), o(NOW - 60e3, { exchange: "okx", account: "okx__a9" })] });
    t("§5 多帳戶:加開帳戶的成交也算(真的回報 order／account 是 false),清單上沒有的不算;有真錢帳戶時不算模擬的(Wei 12-30),只有模擬的人照舊看得到",
      D({ report: multi([{ id: "paper" }, { id: "okx__a2" }]) }, LB, NOW) === " · 成交 1 筆" && D({ report: { ...multi([{ id: "paper" }]), venues: { paper: V } } }, LB, NOW) === " · 成交 1 筆");
    const own = (orders, venues, ta) => D({ report: { venues, orders, ...(ta ? { trade_accounts: ta } : {}) } }, LB, NOW), P = o(NOW - 60e3, { exchange: "paper" }), B = o(NOW - 60e3, { exchange: "binance" }), N = o(NOW - 60e3, { exchange: null });
    t("§5 成交筆數:真錢+模擬只算真錢;今天只有模擬成交就整欄不出;沒寫是誰的,兩種都有時不算、只有一種照舊", own([P, P, B], { paper: V, binance: V }) === " · 成交 1 筆" && own([P, P], { paper: V, binance: V }) === "" && own([P, P], { paper: V, okx__a2: RAW }, [{ id: "paper" }, { id: "okx__a2" }]) === ""
      && own([N], { paper: V, binance: V }) === "" && own([N], { paper: V }) === " · 成交 1 筆" && own([N, B], { binance: V }) === " · 成交 2 筆" && own([P, P], { paper: V }) === " · 成交 2 筆"); }
  // 這台電腦接了兩個以上帳戶(spec equity-per-account-2026-12-29 §3.4):分幣並列、不換算
  { const M = { ...LB, stDayExcl: "（不含「{name}」）", stDayExclN: "（不含 {n} 個帳戶）" }, d = (id, currency, pnl) => ({ id, currency, today: pnl == null ? null : { pnl } }), say = (accts, ta, full, L2) => D({ accts, today: { pnl: 999 }, ccy: "USDT", report: { ...rep([]), trade_accounts: ta || accts.map((a) => ({ id: a.id, name: a.id === "president" ? "統一" : a.id })) } }, L2 || M, NOW, full);
    t("§5 多帳戶:同幣相加、不同幣並列;有算不出來的講不含誰", say([d("binance", "USDT", 100), d("okx__a2", "USDT", 20), d("capital", "TWD", 3500), d("president", "TWD", null)]) === " · 當日損益 +120.00 USDT · +3,500 TWD（不含「統一」）");
    t("§5 多帳戶:算不出來的有兩個以上講幾個;清單上有、沒給數字的也算", say([d("binance", "USDT", -5), d("okx__a2", "USDT", null)], [{ id: "binance" }, { id: "okx__a2" }, { id: "president" }]) === " · 當日損益 −5.00 USDT（不含 2 個帳戶）");
    t("§5 多帳戶:沒取名的寫交易所名", say([d("binance", "USDT", 1), d("okx__a2", "USDT", null)], [{ id: "binance" }, { id: "okx__a2" }]) === " · 當日損益 +1.00 USDT（不含「OKX」）");
    t("§5 多帳戶:取整後是 0 的幣不寫;每一種都是 0 留第一個算得出來的那種", say([d("binance", "USDT", 0.001), d("capital", "TWD", 3500)]) === " · 當日損益 +3,500 TWD" && say([d("okx__a2", "USDT", null), d("capital", "TWD", 0), d("binance", "USDT", 0)]) === " · 當日損益 0 TWD（不含「okx__a2」）");
    t("§5 多帳戶:每一個都算不出來、還沒讀到、「不含…」的字還沒交 → 整欄不出,不拿單一帳戶的數字頂", say([d("binance", "USDT", null), d("capital", "TWD", null)]) === "" && say([], [{ id: "binance" }, { id: "capital" }]) === "" && say([d("binance", "USDT", 1), d("capital", "TWD", null)], null, false, LB) === "");
    // Wei 12-30:當日損益只算真錢帳戶;只有模擬帳戶才寫模擬的
    { const P = (n) => d("paper", "USDT", n);
      t("§5 真錢+模擬:只算真錢;模擬算不出來也不寫「不含」", say([P(300), d("binance", "USDT", -20)]) === " · 當日損益 −20.00 USDT" && say([P(null), d("binance", "USDT", -20)]) === " · 當日損益 −20.00 USDT" && say([P(300), d("okx__a2", "USDT", 0)]) === " · 當日損益 0.00 USDT", [say([P(300), d("binance", "USDT", -20)]), say([P(null), d("binance", "USDT", -20)])]);
      t("§5 真錢+模擬、多種幣:真錢的分幣並列,模擬那一份哪種幣都不加", say([d("binance", "USDT", -20), d("capital", "TWD", 3500), P(300)]) === " · 當日損益 −20.00 USDT · +3,500 TWD" && say([d("capital", "TWD", 3500), P(300)]) === " · 當日損益 +3,500 TWD");
      t("§5 真錢帳戶讀不到:不寫模擬的——只有它就整欄不出,還有別的真錢帳戶就寫「不含」它", say([P(300), d("binance", "USDT", null)]) === "" && say([P(300)], [{ id: "paper" }, { id: "binance" }]) === "" && say([P(300)], [{ id: "paper" }, { id: "binance", bound: false }]) === "" && say([P(300), d("binance", "USDT", null)], null, true) === ""
        && say([P(300), d("binance", "USDT", -20), d("president", "TWD", null)]) === " · 當日損益 −20.00 USDT（不含「統一」）");
      const one = (venue, venues, ta) => D({ today: { pnl: 300 }, ccy: "USDT", venue, report: { ...rep([], venues), ...(ta ? { trade_accounts: ta } : {}) } }, M, NOW), ALL = " · 當日損益 +300.00 USDT";
      t("§5 只有模擬、只有真錢:照舊", one("paper", { paper: V }) === ALL && one("paper", { paper: V }, [{ id: "paper" }]) === ALL && one("binance", { binance: V }) === ALL && one("okx__a2", {}, [{ id: "okx__a2" }]) === ALL && say([d("binance", "USDT", 5), d("okx__a2", "USDT", 6)]) === " · 當日損益 +11.00 USDT");
      t("§5 沒有帳戶清單、兩種都連著:那個數是模擬的就不寫,是真錢的照寫", one("paper", { paper: V, president: V }) === "" && one("binance", { binance: V, paper: V }) === ALL
        && one("paper", { paper: V, okx__a2: { credentials: true, pair: true, order: false, account: false } }) === "" && one("paper", { paper: V, president: { credentials: true, pair: true, order: false, account: false } }) === ALL);
      const err = (venue) => D({ today: { pnl: 300 }, ccy: "USDT", venue, report: { error: "x" } }, M, NOW);
      t("§5 這一輪讀不到回報、手上留著的數是模擬的:不知道有沒有真錢帳戶,不寫;.env 讀不到(清單每一列都寫沒綁)也不改寫模擬的", err("paper") === "" && err("binance") === ALL && D({ accts: [P(300), d("binance", "USDT", null)], report: { venues: {}, venues_unread: true, trade_accounts: [{ id: "paper", bound: false }, { id: "binance", bound: false }] } }, M, NOW) === "");
      t("§5 雲端那份是整台加總(不帶 venue):真錢與模擬都連著就不寫,只有一種照舊", one(undefined, { binance: V, paper: V }) === "" && one(undefined, { paper: V }, [{ id: "paper" }, { id: "okx__a2" }]) === "" && one(undefined, { paper: V }) === ALL && one(undefined, { binance: V, okx: V }) === ALL); }
    { const long = [d("binance", "USDT", -1234567.89), d("capital", "TWD", 12345678), d("hyperliquid", "USDC", 1234567.89), d("okx__a2", "USDT", null)], ta = long.map((a) => ({ id: a.id, name: "名字很長很長很長很長很長很長很長的帳戶" })), all = " · 當日損益 −1,234,567.89 USDT · +12,345,678 TWD · +1,234,567.89 USDC（不含「名字很長很長很長很長很長很長很長的帳戶」）";
      t("§5 多帳戶:放不下就整欄不出(不切一半),成交照寫;提示用的全文照寫", say(long, ta) === "" && say(long, ta, true) === all && D({ accts: long, report: { ...rep([o(NOW - 60e3, { account: "binance" })]), trade_accounts: ta } }, M, NOW) === " · 成交 1 筆", [say(long, ta), say(long, ta, true)]); } }
  /* 加開的期貨商帳戶登入停了:帳戶代號是 fubon__a4,回報 venues 裡還是交易所名(runtime portfolio_reporter.venues,鍵名固定),照樣認得是哪一家。
     venues 每一列的形狀 = 加開加密帳戶(order、account 都是 false)與期貨商(都是 true)各一 */
  { const W = { venueFubon: "富邦", venueCapital: "群益", venuePresident: "統一", venueSinopac: "永豐" }, L4 = { ...LB, ...W, moneyPaper: "模擬", moneyReal: "真錢", stOn: "執行中", stLoginStopped: "登入已停止" }, RAW = { credentials: true, pair: true, order: false, account: false }, at = { at: 1 };
    const STOP = { fubon: { fubon_connect: { login_stop: at } }, capital: { capital_connect: { login_stop: at, probe: { state: "ok" }, worker: { status: "ok" } } }, president: { president_connect: { login_stop: at } }, sinopac: { sinopac_connect: { login_stop: at } } }, bad = [];
    for (const v of Object.keys(STOP)) for (const other of ["okx__a2", "paper", null]) for (const stop of [true, false]) {
      const ids = [other, v + "__a4"].filter(Boolean), venues = { [v]: V, ...(other ? { [other]: other === "paper" ? V : RAW } : {}) };
      const st = { running: true, alive: true, report: { venues, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: 1 }, config: { amounts: { a: 1 } }, orders: [], ...(stop ? STOP[v] : {}), trade_accounts: ids.map((id) => ({ id, name: id, bound: true })), daemon: { reconciler: { running: true }, reconcilers: Object.fromEntries(ids.map((id) => [id, { running: true, wanted: true }])) } } };
      const top = TT.localLine(st), day = { report: st.report, accts: ids.map((id) => ({ id, currency: "USDT", today: { pnl: 1 } })) }, got = [TT.statusLine("{money} · {state}", TT.dayLine(TT.trayAcct(st, top), day, L4, NOW), L4), TT.localAlert(st, top)];
      const name = W[({ fubon: "venueFubon", capital: "venueCapital", president: "venuePresident", sinopac: "venueSinopac" })[v]], want = stop ? [name + " · 登入已停止", true] : [(other === "okx__a2" ? "真錢" : name) + " · 執行中", false];
      if (JSON.stringify(got) !== JSON.stringify(want)) bad.push([v, other, stop, got]); }
    t("加開的期貨商帳戶登入停了:四家都寫停的那一家「登入已停止」並掛提醒點;沒停照寫執行中", bad.length === 0, bad); }
  // 原本接模擬、後來加開真錢帳戶:前綴、狀態、當日損益講的是同一組帳戶(整行組起來比)
  { const RAW = { credentials: true, pair: true, order: false, account: false }, L3 = { ...LB, stDayExcl: "（不含「{name}」）", stDayExclN: "（不含 {n} 個帳戶）", moneyPaper: "模擬", moneyReal: "真錢", stOn: "執行中", stPaused: "已暫停", stNotStarted: "尚未啟動下單", stReadFailing: "沒有在下單 · 讀不到帳戶", stLoginStopped: "登入已停止", stUnknown: "讀不到狀態", stMayTrade: "可能仍在下單", runningZ: "還沒有策略設定金額", venuePresident: "統一" };
    const long = { long: true, minutes: 40, venue: "x" }, off = { halt: { halted: true, source: "account_added" } }, NAMES = { binance__a2: "Binance", okx__a3: "OKX", president: "統一" };
    // reals:真錢帳戶 { id: { …trade_accounts 那一列, down: 對帳器沒在跑, pnl } }
    const say = (reals, top, o) => { const ids = Object.keys(reals), x = o || {}, up = (d) => ({ running: !d, wanted: true });
      const st = { running: true, alive: true, report: { venues: { paper: V, ...Object.fromEntries(ids.map((id) => [id, RAW])) }, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: 1 }, config: { amounts: { a: 1 } }, orders: [],
        trade_accounts: [{ id: "paper", bound: true }].concat(ids.map((id) => { const { down, pnl, ...row } = reals[id]; return { id, name: NAMES[id], bound: true, ...row }; })),
        daemon: { reconciler: up(false), reconcilers: { paper: up(x.paperDown), ...Object.fromEntries(ids.map((id) => [id, up(reals[id].down)])) } }, ...(top || {}) } };
      const accts = [{ id: "paper", currency: "USDT", today: { pnl: 300 } }].concat(ids.filter((id) => typeof reals[id].pnl === "number").map((id) => ({ id, currency: "USDT", today: { pnl: reals[id].pnl } })));
      const day = { report: st.report, accts }, l = TT.dayLine(TT.trayAcct(st, TT.localLine(st, "paper")), day, L3, NOW); return TT.statusLine("這台電腦：{money} · {state}", l, L3) + D(day, L3, NOW); };
    const A = "binance__a2", B = "okx__a3", got = [say({ [A]: { pnl: 50 } }), say({ [A]: { pnl: 50 }, [B]: {} }), say({ [A]: { pnl: 50, ...off } }), say({ [A]: { ...off, pnl: 1 }, [B]: { pnl: 2 } }), say({ [A]: { pnl: 50, down: true } }), say({ [A]: { pnl: 50, outage: long } }), say({ [A]: { pnl: 50 } }, { reconciler: { alive: true, heartbeat_at: 1, outage: long } }),
      say({ [A]: { pnl: 50 } }, { halt: { halted: true } }), say({ president: { pnl: 5 } })];
    t("選單列:原本是模擬、加開真錢帳戶 → 寫真錢那個帳戶、它自己的狀態,接它的損益(兩個真錢帳戶的加總寫「真錢」);停著的不借模擬的「執行中」,模擬讀不到也不算到它頭上", JSON.stringify(got) === JSON.stringify([
      "這台電腦：Binance · 執行中 · 當日損益 +50.00 USDT", "這台電腦：真錢 · 執行中 · 當日損益 +50.00 USDT（不含「OKX」）", "這台電腦：Binance · 已暫停 · 當日損益 +50.00 USDT", "這台電腦：真錢 · 執行中 · 當日損益 +3.00 USDT", "這台電腦：Binance · 尚未啟動下單 · 當日損益 +50.00 USDT",
      "這台電腦：Binance · 沒有在下單 · 讀不到帳戶 · 當日損益 +50.00 USDT", "這台電腦：Binance · 執行中 · 當日損益 +50.00 USDT", "這台電腦：Binance · 已暫停 · 當日損益 +50.00 USDT", "這台電腦：統一 · 執行中 · 當日損益 +5.00 USDT"]), got);
    // 接的數字是兩個以上真錢帳戶的:不寫任何一家的名字。main.js 那幾行切原文整行跑
    { const M0 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
      const fn = (n) => { const i = M0.indexOf("function " + n + "("); return M0.slice(i, M0.indexOf("\n}", i) + 2); }, one = (n) => /^.*$/m.exec(M0.slice(M0.indexOf("const " + n + " = ")))[0];
      const L4 = { ...L3, stLocal: "這台電腦：{money} · {state}", stLocalOnly: "這台電腦：{state}", stCloud: "雲端：{money} · {state}", noAccount: "還沒連接交易所", venueFubon: "富邦期貨" };
      const K = "kucoin__a2", O = "okx__a3", F = "fubon", H = { halt: { halted: true, source: "web" } }, LONG = "名字很長很長很長很長很長很長很長的帳戶";
      const mk = (rows, orders, top) => ({ running: true, alive: true, cloud: { code: "OK", machine: { state: "running" } }, report: { venues: Object.fromEntries(Object.keys(rows).map((id) => [id, /__a/.test(id) ? RAW : V])), halt: { halted: false },
        reconciler: { alive: true, heartbeat_at: 1 }, config: { amounts: { a: 1 } }, orders: (orders || []).map((id) => ({ account: id, exchange: id.replace(/__a\d$/, ""), ts: Date.now() / 1000, action: "BUY" })),
        trade_accounts: Object.keys(rows).map((id) => ({ id, name: id, bound: true, ...rows[id] })), daemon: { reconciler: { running: true }, reconcilers: Object.fromEntries(Object.keys(rows).map((id) => [id, { running: true, wanted: true }])) }, ...(top || {}) } });
      const pnls = (m) => ({ accts: Object.keys(m).map((id) => ({ id, currency: id === F ? "TWD" : "USDT", today: { pnl: m[id] } })) });
      const run = (st, day) => new Function("TT", "tmLabels", "cloudSt", "trayDayLocal", "trayDayCloud", "lastTray", "lastVenue", [one("trayLine"), one("trayDayLine"), fn("trayLocalLine"), fn("trayLocalFull"), fn("trayCloudLine")].join("\n")
        + "\nreturn (st) => ({ line: trayLocalLine(null, st), full: trayLocalFull(st), venue: (trayLine(st) || {}).venue, cloud: trayCloudLine() });")(TT, L4, () => st, () => ({ report: st.report, ...day }), () => ({ report: st.report, ...day }), null, null)(st);
      const rows = { paper: {}, [K]: {}, [O]: {}, [F]: {} }, P3 = pnls({ [K]: 386.4, [O]: -36.4, [F]: 23200 }), SUM = " · 當日損益 +350.00 USDT · +23,200 TWD";
      const a = run(mk({ [K]: {}, [O]: {} }, [O]), pnls({ [K]: 386.4, [O]: -36.4 })), a3 = run(mk(rows, [F]), P3);
      t("選單列:好幾個真錢帳戶的損益與成交 → 「真錢」,不寫其中一家;提示全文同一個字;記住的那一家(trayLine)照舊", a.line === "這台電腦：真錢 · 執行中 · 當日損益 +350.00 USDT · 成交 1 筆" && a.full === a.line && a.venue === "kucoin"
        && a3.line === "這台電腦：真錢 · 執行中" + SUM + " · 成交 1 筆" && a3.full === a3.line && a3.venue === "fubon", [a, a3]);
      const lg = run(mk({ ...rows, [O]: { name: LONG } }), pnls({ [K]: 123456789012345, [F]: 123456789012345 }));
      t("…太長、那一行沒寫損益:行與提示一樣是「真錢」", lg.line === "這台電腦：真錢 · 執行中" && lg.full.indexOf("這台電腦：真錢 · 執行中 · 當日損益 ") === 0, lg);
      const n1 = run(mk(rows, [K]), {});
      t("…只接成交筆數也算(那 1 筆可能是另一家的)", n1.line === "這台電腦：真錢 · 執行中 · 成交 1 筆" && n1.full === n1.line, n1);
      const s1 = run(mk({ paper: {}, [K]: {} }, [K]), pnls({ paper: 9, [K]: 5 })), s2 = run(mk(rows), {});
      t("…只有一個真錢帳戶(旁邊有模擬)、後面沒有接數字 → 照舊寫名字", s1.line === "這台電腦：KuCoin · 執行中 · 當日損益 +5.00 USDT · 成交 1 筆" && s1.full === s1.line && s2.line === "這台電腦：富邦期貨 · 執行中" && s2.full === s2.line, [s1, s2]);
      const w1 = run(mk(rows, [], { fubon_connect: { login_stop: { at: 1 } } }), P3), w2 = run(mk({ [K]: H, [O]: { outage: long } }), pnls({ [K]: 1, [O]: 2 })), w3 = run(mk({ [K]: H, [O]: H }), pnls({ [K]: 1, [O]: 2 }));
      t("…登入停了、讀不到帳戶講的是那一家:名字留著;每一個都暫停的照加總寫「真錢」,狀態的字不變", w1.line === "這台電腦：富邦期貨 · 登入已停止" + SUM && w2.line === "這台電腦：OKX · 沒有在下單 · 讀不到帳戶 · 當日損益 +3.00 USDT" && w3.line === "這台電腦：真錢 · 已暫停 · 當日損益 +3.00 USDT", [w1, w2, w3]);
      const D7 = { today: { pnl: 7 }, ccy: "USDT" }, two = mk({ binance: {}, [K]: {} }, [K]), old = mk({ okx: {}, binance: {} }); delete old.report.trade_accounts; delete old.report.daemon;
      const c = [run(two, D7), run(mk({ binance: {} }, ["binance"]), D7), run(old, D7), run(mk({ binance: {}, [K]: {} }), {})].map((x) => x.cloud);
      t("…雲端那一行同一條:整台的損益 → 「真錢」;只有一個真錢帳戶、沒有接數字 → 照舊寫名字", JSON.stringify(c) === JSON.stringify(["雲端：真錢 · 執行中 · 當日損益 +7.00 USDT · 成交 1 筆", "雲端：Binance · 執行中 · 當日損益 +7.00 USDT · 成交 1 筆", "雲端：真錢 · 執行中 · 當日損益 +7.00 USDT", "雲端：Binance · 執行中"]), c);
      const l1 = { money: "real", venue: "binance", state: "on" }, own = { ...D7, venue: "binance", report: old.report };
      t("…沒有帳戶清單、那個數只屬於一家 → 名字留著;沒有那一行、還沒有數字的原樣", TT.dayLine(l1, own, L4, NOW) === l1 && TT.dayLine(null, own, L4, NOW) === null && TT.dayLine(l1, null, L4, NOW) === l1); }
    // 不管哪一種組合:寫著「模擬」的那一行,後面不會是真錢的數字
    const mix = []; for (const a of [{ pnl: 50 }, { pnl: 50, ...off }, { pnl: 50, down: true }, { pnl: 50, outage: long }, {}, { bound: false, pnl: 50 }]) for (const b of [null, { pnl: -7 }, { bound: false, pnl: 3 }]) for (const top of [{}, { halt: { halted: true } }, { reconciler: { alive: true, heartbeat_at: 1, outage: long } }, { reconciler: { alive: false, stopped: { reason: "machine_restart", gated: false } } }]) for (const pd of [false, true]) {
      const s = say(b ? { [A]: a, [B]: b } : { [A]: a }, top, { paperDown: pd }); if (/：模擬 /.test(s) && /當日損益/.test(s)) mix.push(s); }
    t("…寫「模擬」的那一行不接真錢的損益(" + 6 * 3 * 4 * 2 + " 種組合)", mix.length === 0, mix);
    const only = { running: true, alive: true, report: { venues: { paper: V }, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: 1 }, trade_accounts: [{ id: "paper", bound: true }] } }, real = { running: true, alive: true, report: { venues: { binance: V, okx__a3: RAW }, trade_accounts: [{ id: "binance", bound: true }, { id: B, bound: true }] } };
    const l0 = { money: "real", venue: "binance", state: "on" }, p0 = { money: "paper", venue: "paper", state: "on" };
    t("…只有模擬、原本就是真錢、讀不到回報的,原樣", TT.trayAcct(only, p0) === p0 && TT.trayAcct(real, l0) === l0 && TT.trayAcct({ report: { error: "x" } }, p0) === p0 && TT.trayAcct(null, null) === null && TT.trayAcct(only, { state: "none" }).state === "none");
    t("…提醒點、手機、埋點照舊看 localLine", /alert: TT\.localAlert\(st, TT\.localLine\(st, lastVenue\)\) \};/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")) && (fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8").match(/TT\.trayAcct\(/g) || []).length === 2); }
  // 真錢帳戶在不在下單、選單列寫誰、圖示的點:原本接的那個不管是模擬還是真錢,都看清單上每一個(形狀同 runtime trade_accounts／local_daemon infos)
  { const RAW = { credentials: true, pair: true, order: false, account: false }, LONG = { since: 1, long: true }, S = (s) => ({ halted: true, source: s }), NOPE = { halted: false };
    // m:{ 帳戶: { halt, outage, run, wanted, bound } },沒有 __a 的那個是原本接的
    const st = (m, top) => { const ids = Object.keys(m), first = ids.find((i) => !/__a/.test(i)) || ids[0], info = (i) => ({ running: m[i].run !== false, wanted: m[i].wanted === undefined ? m[i].run !== false : m[i].wanted });
      return { running: true, alive: true, report: { venues: Object.fromEntries(ids.filter((i) => m[i].bound !== false).map((i) => [i, /__a/.test(i) ? RAW : V])), halt: NOPE, reconciler: { alive: m[first].run !== false, heartbeat_at: 1, outage: m[first].outage || null }, config: { amounts: { a: 1 } },
        trade_accounts: ids.map((i) => ({ id: i, bound: m[i].bound !== false, halt: m[i].halt || NOPE, outage: m[i].outage || null })), daemon: { reconciler: { running: ids.some((i) => m[i].run !== false) }, reconcilers: Object.fromEntries(ids.map((i) => [i, info(i)])) }, ...top } }; };
    const R = (m, top) => TT.realTrading(st(m, top).report), B = "binance", K = "okx__a2", P = "paper";
    t("真錢帳戶在下單:在跑、或當掉了要自己再起來;整台或它自己暫停就不算,沒暫停卻沒在跑 = 看不出來", R({ [P]: {}, [K]: {} }) === true && R({ [P]: {}, [K]: { run: false, wanted: true } }) === true && R({ [P]: {}, [K]: { halt: S("web") } }) === false && R({ [P]: {}, [K]: { run: false } }) === null
      && R({ [P]: {}, [K]: {} }, { halt: S("web") }) === false && R({ [P]: {} }) === false && R({ [B]: { halt: S("web") }, [K]: {} }) === true && R({ [B]: {} }) === true && R({ [P]: {}, [K]: { bound: false } }) === false && TT.realTrading({ error: "x" }) === null && TT.realTrading(null) === null);
    t("…單帳戶、舊 daemon(沒有各帳戶對帳器)照連好的交易所", TT.realTrading({ venues: { binance: V } }) === true && TT.realTrading({ venues: { paper: V } }) === false && TT.realTrading({ venues: { paper: V, binance: { credentials: true } } }) === false && TT.realTrading({ venues: { paper: V, okx__a2: RAW } }) === true && TT.realTrading({ venues: { binance: V }, halt: S("web") }) === false);
    const L1 = (m, top) => { const s = st(m, top), l = TT.trayAcct(s, TT.localLine(s)); return l.venue + ":" + l.state; };
    t("選單列:原本接的真錢帳戶停著或讀不到、加開的在跑 → 寫加開的;原本那個照常就留它;每一個都停著照最輕的那個", L1({ [B]: { halt: S("web") }, [K]: {} }) === "okx:on" && L1({ [B]: { outage: LONG }, [K]: {} }) === "okx:on" && L1({ [B]: { run: false }, [K]: {} }) === "okx:on" && L1({ [B]: {}, [K]: { halt: S("web") } }) === "binance:on" && L1({ [B]: {}, [K]: {} }) === "binance:on"
      && L1({ [B]: { halt: S("web") }, [K]: { outage: LONG } }) === "okx:readFailing" && L1({ [B]: { halt: S("web") }, [K]: { halt: S("web") } }) === "binance:paused" && L1({ [B]: {}, [K]: {} }, { halt: S("web") }) === "binance:paused" && L1({ [B]: { run: false }, [K]: { run: false } }) === "binance:paused",
      [L1({ [B]: { halt: S("web") }, [K]: {} }), L1({ [B]: { outage: LONG }, [K]: {} }), L1({ [B]: { run: false }, [K]: {} }), L1({ [B]: { halt: S("web") }, [K]: { outage: LONG } }), L1({ [B]: { run: false }, [K]: { run: false } })]);
    // 這一輪讀不到 .env:清單每一列都寫沒綁(realAccts 同一條),照各自的狀態寫,不退回原本那個帳戶的「執行中」;讀得到時沒綁的照舊不算
    { const un = (top) => { const s = st({ [B]: { halt: S("web") }, [K]: {} }, top); s.report.trade_accounts.forEach((a) => { a.bound = false; }); const l = TT.trayAcct(s, { money: "real", venue: B, state: "on" }); return l.venue + ":" + l.state; };
      t("選單列:這一輪讀不到 .env(每一列都寫沒綁)→ 照樣看每一個帳戶,停著的那個不寫「執行中」", un({ venues_unread: true }) === "okx:on" && un({}) === "binance:on", [un({ venues_unread: true }), un({})]); }
    const A = (m, top, o) => { const s = Object.assign(st(m, top), o); return TT.localAlert(s, TT.localLine(s)); };
    t("圖示的點:任何一個真錢帳戶自動暫停、或讀不到滿 30 分就掛,別的帳戶在跑也掛", A({ [P]: {}, [K]: { halt: S("reconciler") } }) && A({ [P]: {}, [K]: { outage: LONG } }) && A({ [B]: { halt: S("reconciler") }, [K]: {} }) && A({ [B]: {}, [K]: { outage: LONG } }) && A({ [B]: { outage: LONG }, [K]: {} }));
    t("…自己按的、剛加開掛著的、模擬帳戶的、停著的帳戶讀不到、整台已經自己按暫停、背景程式不在、解除連接的:不掛", !A({ [P]: {}, [K]: { halt: S("web") } }) && !A({ [P]: {}, [K]: { halt: S("account_added") } }) && !A({ [P]: { halt: S("reconciler") }, [K]: {} }) && !A({ [P]: { outage: LONG }, [K]: {} }) && !A({ [B]: {}, [K]: { run: false, outage: LONG } })
      && !A({ [B]: {}, [K]: { halt: S("web"), outage: LONG } }) && !A({ [B]: {}, [K]: { outage: LONG } }, { halt: S("web") }) && !A({ [B]: {}, [K]: { outage: LONG } }, {}, { alive: false }) && !A({ [B]: {}, [K]: { bound: false, halt: S("reconciler") } }) && !A({ [B]: {}, [K]: {} }));
    // 雲端那一行:回報沒有 daemon 那一塊,看每個帳戶自己的心跳
    { const C = (o) => { const s = { alive: true, cloud: { code: "OK", machine: { state: "running" } }, report: { venues: { paper: V, okx__a2: RAW }, reconciler: { alive: true }, trade_accounts: [{ id: "paper", bound: true, alive: true }, { id: "okx__a2", bound: true, alive: true, ...o }] } }, l = TT.trayAcct(s, TT.cloudLine(s)); return l.money + ":" + l.venue + ":" + l.state; };
      t("雲端那一行:原本是模擬、加開真錢帳戶 → 寫真錢那個、它自己的狀態", C({}) === "real:okx:on" && C({ alive: false }) === "real:okx:notStarted" && C({ halt: S("web") }) === "real:okx:paused", [C({}), C({ alive: false }), C({ halt: S("web") })]); } }
  t("§5 字還沒交(缺 stDayPnl／stFills／stFill)→ 那一欄不出;沒有幣別 → 損益那欄不出", D({ today: { pnl: 1 }, ccy: "USDT", report: rep([]) }, {}, NOW) === ""
    && D({ today: { pnl: 1 }, report: rep([]) }, LB, NOW) === "");
  t("§5 雲端回報是不可信輸入:幣別只收 2–8 個英文字母,orders 不是陣列就當沒有", D({ today: { pnl: 1 }, ccy: "<b>", report: { venues: { paper: V }, orders: "x" } }, LB, NOW) === "");
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  t("§5 接線:本機那一行接 trayDayLocal(daemon equity() 的 today,60 秒最多讀一次)、雲端那一行接 trayDayCloud(雲端 overview,5 分鐘最多問一次、換帳號作廢);只有帶交易所名的那一態才接",
    /return l\.money \? base \+ TT\.dayTail\(trayDayLocal\(st\), tmLabels, Date\.now\(\)\) : base;/.test(mainSrc) && /base && l \? base \+ TT\.dayTail\(trayDayCloud\(st\), tmLabels, Date\.now\(\)\) : base/.test(mainSrc)
    && /TRAY_DAY_LOCAL_MS = 60000/.test(mainSrc) && /TRAY_DAY_CLOUD_MS = 300000/.test(mainSrc));
  t("§5 tray_open:選單列與 Dock 選單打開(menu-will-show)送 feature_used,每次重建都掛", (mainSrc.match(/\.on\("menu-will-show", trayOpened\)/g) || []).length === 2
    && /function trayOpened\(\) \{ tm\(\)\.track\("feature_used", \{ name: "tray_open" \}\); \}/.test(mainSrc)); }
// spec desktop-halt-silent §4-1(Wei 12-15):讀持倉連續失敗滿 30 分、重試中(reconciler.outage.long)= 什麼單都沒送,選單列不准講執行中
{ const { localLine, readFailing } = require("../shell/traytext.js"), mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const ro = (long) => ({ since: 1, last: 2, venue: "president", kind: "unknown", minutes: long ? 31 : 29, long });
  const loc = (rec, extra = {}) => ({ alive: true, running: true, report: { venues: { president: V }, reconciler: { alive: true, ...rec }, config: { amounts: { a: 1 } }, ...extra } });
  t("readFailing:只認 outage.long === true;不滿 30 分、沒有這欄、舊 runtime、壞形狀都不算", readFailing({ reconciler: { outage: ro(true) } }) === true
    && !readFailing({ reconciler: { outage: ro(false) } }) && !readFailing({ reconciler: {} }) && !readFailing({}) && !readFailing(null)
    && !readFailing({ reconciler: { outage: { long: "true" } } }) && !readFailing({ reconciler: { outage: "x" } }));
  t("本機那一行:滿 30 分 → readFailing,不是 on;不滿 30 分照舊 on", localLine(loc({ outage: ro(true) })).state === "readFailing" && localLine(loc({ outage: ro(false) })).state === "on");
  t("…已暫停(HALT)壓過它(HALT 自己會講);統一登入停了也排在它前面(那一態有出口)",
    localLine(loc({ outage: ro(true) }, { halt: { halted: true, source: "reconciler" } })).state === "paused"
    && localLine(loc({ outage: ro(true) }, { president_connect: { login_stop: { kind: "TIMEOUT", at: 1 } } })).state === "loginStopped");
  t("雲端那一行同一條:readFailing,不算 cloudTrading(結束框不替雲端保證在下單)", cloudLine(st({ report: { venues: { binance: V }, reconciler: { alive: true, outage: ro(true) } } })).state === "readFailing"
    && !cloudTrading(st({ report: { venues: { binance: V }, reconciler: { alive: true, outage: ro(true) } } })));
  { const S0 = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"), zh0 = (k) => (new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"').exec(S0.slice(S0.indexOf("zh:"))) || [])[1];
    t("字:「沒有在下單 · 讀不到帳戶」(spec halt-silent-b §5,雲端那一行同一組);字還沒交整行不出,絕不退回執行中或讀不到狀態",
      statusLine(TPL, { money: "real", venue: "binance", state: "readFailing" }, { ...L, stReadFailing: zh0("tm.stReadFailing") }) === "雲端：Binance · 沒有在下單 · 讀不到帳戶"
      && statusLine(TPL, { money: "real", venue: "binance", state: "readFailing" }, L) === null); }
  { const close = mainSrc.slice(mainSrc.indexOf('win.on("close", (e) => {'), mainSrc.indexOf('win.on("close", (e) => {') + 4000);
    t("收進背景那則「自動下單照常執行」:讀不到滿 30 分不發(照選單列那一行);攔截照舊只看 trading(稽核 M4)",
      /readFail = !!\(st0 && st0\.report && !st0\.report\.error && \(TT\.recAny\(st0\.report\) === null \? TT\.readFailing\(st0\.report\) : \(trayLine\(st0\) \|\| \{\}\)\.state === "readFailing"\)\);[^\n]*\n    if \(trading && !hiddenSaid && !readFail && tmLabels\.hidden/.test(close)
      && /if \(quitting \|\| quitConfirmed \|\| restarting === "installing" \|\| \(!trading && !turn && !phone\)\)/.test(close));
  }
  t("手機看這台電腦:api 還不認得 readFailing(認不得整條丟掉、退回報告欄位會判成在下單),送出去之前換成 unknown",
    /line: \(st\) => \{ const l = st \? TT\.localLine\(st, lastVenue\) : null; return l && l\.state === "readFailing" \? \{ \.\.\.l, state: "unknown" \} : l; \}/.test(mainSrc)); }
// spec halt-silent-b §5、§4:系統匣的點、句子裡的交易所名、讀帳類舊暫停的判斷(主行程用)
{ const { localAlert, autoHalt, venueTpl, venueFill, haltRead } = require("../shell/traytext.js");
  const L0 = (state, venue) => ({ money: venue === "paper" ? "paper" : "real", venue: venue || "binance", state });
  const ST = (halt) => ({ report: { halt } });
  t("localAlert:自動暫停、讀不到(不是模擬)、統一登入停了、可能仍在下單掛點;自己按的暫停、執行中、讀不到的模擬不掛",
    localAlert(ST({ halted: true, source: "reconciler" }), L0("paused")) && localAlert(ST({ halted: true, source: "close_symbol" }), L0("paused"))
    && !localAlert(ST({ halted: true, source: "web" }), L0("paused")) && !localAlert(ST({ halted: true, source: "flatten" }), L0("paused"))
    && !localAlert(ST({ halted: true, source: "close_then_unbind" }), L0("paused"))   // 平倉後解除連接補寫的 HALT 是用戶自己按的
    && !localAlert(ST({ halted: true }), L0("paused"))   // 沒有 source 的暫停不掛點
    && localAlert(ST({}), L0("readFailing")) && !localAlert(ST({}), L0("readFailing", "paper")) && localAlert(ST({}), L0("loginStopped")) && localAlert(ST({}), L0("mayTrade"))
    && ["on", "onZ", "notStarted", "unknown", "none"].every((x) => !localAlert(ST({ halted: true, source: "reconciler" }), L0(x))) && !localAlert(null, null)
    && !localAlert(ST({ halted: false, source: "reconciler" }), L0("paused")));   // 主機重開停住(paused 但沒有 HALT)不算自動暫停
  t("autoHalt:同 schedupdate.USER_HALT_SOURCES(web／user／flatten 以外、有 source 的都算)", autoHalt({ halted: true, source: "hang_watch" }) && !autoHalt({ halted: true, source: "" }) && !autoHalt({ halted: true, source: "account_added" }) && !autoHalt({ halted: false, source: "reconciler" })
    && [path.join("shell", "schedupdate.js"), path.join("shell", "traytext.js")].every((f) => /const USER_HALT_SOURCES = \["web", "user", "flatten", "close_then_unbind"\];/.test(fs.readFileSync(path.join(__dirname, "..", f), "utf8"))));
  t("venueTpl／venueFill:zh 拉丁名留空格、漢字名拿掉跟漢字之間那格;en 不動;句首名字也對", venueFill("讀不到 {venue} 帳戶，重試中", "Binance", true) === "讀不到 Binance 帳戶，重試中"
    && venueFill("讀不到 {venue} 帳戶，重試中", "統一", true) === "讀不到統一帳戶，重試中" && venueFill("{venue} 帳戶當時讀不到", "群益", true) === "群益帳戶當時讀不到"
    && venueFill("現在還是讀不到 {venue} 帳戶，要處理部位就直接到 {venue} 下單。", "永豐", true) === "現在還是讀不到永豐帳戶，要處理部位就直接到永豐下單。"
    && venueFill("Can't read the {venue} account", "統一", false) === "Can't read the 統一 account" && venueTpl("a · {venue} 帳戶", "統一", true) === "a · {venue}帳戶");
  const nowMs = Date.now(), RH = (o) => ({ halt: { halted: true, kind: "read", venue: "binance" }, config: { amounts: { a: 1 } }, account: { read_at: nowMs / 1000 - 60, venues: { binance: { ok: true } } }, ...o });
  t("haltRead:讀得到 up、讀不到 down;讀數超過 5 分鐘、沒這家、不是 read、主機重開停住、Z 回 null",
    JSON.stringify(haltRead(RH(), nowMs)) === JSON.stringify({ venue: "binance", up: true }) && haltRead(RH({ account: { read_at: nowMs / 1000 - 60, venues: { binance: { ok: false } } } }), nowMs).up === false
    && haltRead(RH({ account: { read_at: nowMs / 1000 - 301, venues: { binance: { ok: true } } } }), nowMs) === null && haltRead(RH({ account: { read_at: nowMs / 1000, venues: {} } }), nowMs) === null
    && haltRead(RH({ halt: { halted: true, venue: "binance" } }), nowMs) === null && haltRead(RH({ reconciler: { stopped: { reason: "machine_restart" } } }), nowMs) === null
    && haltRead(RH({ config: { amounts: {} } }), nowMs) === null && haltRead(RH({ account: null }), nowMs) === null && haltRead(null, nowMs) === null
    && haltRead(RH({ account: { read_at: new Date(nowMs - 60000).toISOString(), venues: { binance: { ok: true } } } }), nowMs).up === true); }
// 期貨商登入停了:四家都講,名字是停的那一家(連著好幾家時不是第一家);群益停了可能沒有原因也沒有時間
{ const T = require("../shell/traytext.js"), ok1 = { status: "ok", ok_at: 1 }, bad = (e) => ({ status: "failed", error: e, ok_at: 1 }), stop = { reason: "UNKNOWN", at: null };
  const rep = (vs, x) => ({ alive: true, running: true, report: { venues: Object.fromEntries(vs.map((v) => [v, V])), halt: { halted: false }, reconciler: { alive: true }, daemon: { reconciler: { running: true, wanted: true } }, config: { amounts: { a: 1 } }, account: { read_at: Date.now() / 1000, venues: Object.fromEntries(vs.map((v) => [v, { ok: true, equity: 1 }])) }, ...x } });
  const L2 = { stTpl: "{env}:{money} · {state}", local: "這台電腦", cloud: "雲端", venueCapital: "群益期貨", venuePresident: "統一期貨", venueSinopac: "永豐期貨", venueFubon: "富邦期貨", stLoginStopped: "登入已停止", stOn: "執行中", stOnZ: "z", stPaused: "已暫停" };
  const S = [["capital", { capital_local_connect: { worker: bad("LOGIN_FAILED:unknown") } }], ["capital", { capital_connect: { probe: { state: "ok" }, worker: ok1, login_stop: stop } }], ["president", { president_connect: { worker: ok1, login_stop: stop } }], ["sinopac", { sinopac_connect: { worker: ok1, login_stop: stop } }], ["sinopac", { sinopac_local: {}, sinopac_connect: { worker: bad("LOGIN_FAILED:x"), probe: { status: "failed" } } }], ["fubon", { fubon_connect: { worker: ok1, login_stop: stop } }]];
  const got = S.map(([v, x]) => [["binance", v], [v]].map((vs) => { const l = T.localLine(rep(vs, x)); return l && l.state + "/" + l.venue + "/" + T.statusLine("{money}|{state}", l, L2); }));
  t("登入停了:四家的系統匣都講、寫停的那一家", S.every(([v], i) => got[i].every((g) => g === "loginStopped/" + v + "/" + L2["venue" + v[0].toUpperCase() + v.slice(1)] + "|登入已停止")), JSON.stringify(got));
  const multi = T.localLine(rep(["binance", "sinopac"], { ...S[3][1], daemon: { reconcilers: { binance: { running: true, wanted: true }, sinopac: { running: true, wanted: true } } } }));
  t("多帳戶、別家還在跑:也寫停的那一家", multi.state === "loginStopped" && multi.venue === "sinopac", JSON.stringify(multi));
  const none = [{ capital_connect: { probe: { state: "ok" }, worker: ok1 } }, { capital_connect: { probe: { state: "ok" }, worker: ok1, login_stop: null } }].map((x) => T.loginStopped(rep(["capital"], x).report));
  t("主機沒帶 login_stop 或是 null:不說停了;那一家沒綁也不說", none.every((x) => x === null) && T.loginStopped(rep(["okx"], S[1][1]).report) === null && T.loginStopped(null) === null, JSON.stringify(none)); }
{ const T = require("../shell/traytext.js"), W = (w) => ({ venues: { president: V }, halt: { halted: false }, reconciler: { alive: true }, config: { amounts: { a: 1 } }, president_connect: { worker: { status: "ok", ok_at: 1 } }, account: { read_at: Date.now() / 1000, venues: { president: { ok: false, waiting: w, retry_at: 9e9, error: { msg: "x" } } } } });
  const good = W("closed"); good.account.venues.president = { ok: true, equity: 1 };
  const line = (r) => { const s0 = st({ report: r }), l = T.localLine(s0); return j([l, T.localAlert(s0, l), T.readFailing(r)]); };
  t("統一等開盤／等下一次登入:匣跟讀得到帳戶時同一句、不掛提醒點、不講讀不到", ["closed", "login", "account", "login_retry"].every((w) => line(W(w)) === line(good)) && T.localLine(st({ report: good })).state === "on" && !T.localAlert(st({ report: W("closed") }), T.localLine(st({ report: W("closed") })))); }
Promise.all(after).then(() => { console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0); });
