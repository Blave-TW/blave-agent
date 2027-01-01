// shell/renderer/trade.js 的純邏輯(不碰 DOM 的那一段),從原文切出來跑:
//   trExecState   狀態字判定(雲端 pfExecState 的移植 + 電腦版的「狀態檔還沒有」「常駐程式不在」)
//   trAmountsToSend / trZoneTotals / trParseAmount   金額表:送出去的 membership、依計價分區的合計與倍數、輸入解析
//   trClientTargets / trGateSide   目標部位與門檻側
// 跑法:node tests/check_shell_trade.js
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
const a = src.indexOf("/* ── 純邏輯("), b = src.indexOf("/* ── 純邏輯到此");
if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊的標記");
const block = src.slice(a, b);
if (/\bdocument\b|\$\(|window\./.test(block.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, ""))) throw new Error("純邏輯區塊碰了 DOM");
eval(block.replace(/^const /gm, "var "));
// 狀態句拆段(spec-paused 0.1.61):production 只有 trStateParts / trHeadParts;測試用整句與這一態的短詞(切換器說明同一個詞)這兩個視角驗;頂列那個詞出自 envCell
const STATE_FNS = ["trPendHere", "trHlPaused", "trStateParts", "trLeadCut", "trStateJoin"];
const STATE_SHIM = "\nfunction trScopeAcct() { return null; }   // 頂列選帳戶(多帳戶)不在這支的範圍:check_shell_multi_account.js 驗\nfunction trHeadLeft(x) { return x; }   // 「還有部位沒平掉」:check_shell_left_open.js 驗\nfunction trStateText(s) { return trStateJoin(trStateParts(s)); }\nfunction trShortState(s) { return trStateParts(s).top; }\n";
// trEquityMult 認台灣期貨券商走 trTwBroker(純邏輯區外、看 SINOPAC_LOCAL_ON):照原文取來,永豐旗標當開著測
eval(/\nfunction trTwBroker\(id\) \{[^\n]*\}/.exec(src)[0].replace(/SINOPAC_LOCAL_ON/g, "true"));
// 行情句的永豐登入停止判斷(trSpLoginHeld)讀純邏輯區外的同一個旗標:當開著測
var SINOPAC_LOCAL_ON = true;
let red = 0; const ok = (name, c) => { console.log((c ? "PASS  " : "FAIL  ") + name); if (!c) red++; };
const J = JSON.stringify;
// 標題下那句常駐折行:class 寫在 index.html,trade.js 沒有任何一行會把它拿掉或整串換掉
const descWraps = () => /<div class="main-head-desc wrap" id="tr-desc"><\/div>/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8"))
  && !/desc\.classList\.(toggle|remove|replace)\([^)]*"wrap"/.test(src) && !/desc\.className\s*=/.test(src) && !/\$\("tr-desc"\)\.(className|classList)/.test(src);

const V = { paper: { credentials: true, pair: true, order: true, account: true } };
const acct = (okv) => ({ venues: { paper: { ok: okv, equity: 10000, error: okv ? null : "get_equity: boom" } } });
const st = (r, alive = true) => ({ alive, report: r });
ok("狀態檔還沒寫出來 = loading", trExecState({ alive: true, report: null }) === "loading" && trExecState(null) === "loading");
ok("沒綁任何交易所 = noaccount(就算 HALT 在、對帳器活著也一樣,順序最先)", trExecState(st({ venues: {}, halt: { halted: true }, reconciler: { alive: true } })) === "noaccount");
ok("金鑰不成對 / 缺 lib 不算帳戶", trExecState(st({ venues: { x: { credentials: true, pair: false, order: true, account: true } } })) === "noaccount"
  && trExecState(st({ venues: { x: { credentials: true, pair: true, order: false, account: true } } })) === "noaccount");
ok("連上的規則(稽核 S-2:放寬已撤回):四個欄位都要——缺 pair 或 pair: false 都不算連上", J(trVenueIds({ venues: { paper: { credentials: true, pair: true, order: true, account: true } } })) === J(["paper"])
  && J(trVenueIds({ venues: { x: { credentials: true, pair: false, order: true, account: true } } })) === "[]" && J(trVenueIds({ venues: { x: { credentials: true, order: true, account: true } } })) === "[]"
  && !/pair !== false/.test(src));
ok("剛連上、帳戶還沒讀過:算有帳戶(不閃回 onboard)", trExecState(st({ venues: V, account: null, reconciler: { alive: false } })) === "dead");
// 稽核 S5:讀帳失敗 / 狀態檔 build 失敗時,頁面不能變成 onboard、暫停鈕不能消失
ok("S5 讀帳失敗:仍算有帳戶(不回 onboard),另外列為串接失敗", trExecState(st({ venues: V, account: acct(false), halt: {}, reconciler: { alive: true } })) === "running" && J(trFailedIds({ venues: V, account: acct(false) })) === J(["paper"]));
// 0.1.18 Wei 實測:統一在這台電腦開通中(存了帳密、憑證 ok、probe 還在跑)就被當成綁定完成,標頭講「串接失敗 · 已暫停 · Blave 重開過」。
// 只綁了開通中的統一、對帳器沒在跑 = setup:不是 halted / dead、不列串接失敗、切換器不出事
{ const VP = { president: { credentials: true, pair: true, order: true, account: true } }, accP = { venues: { president: { ok: false, error: "no snapshot yet" } } };
  const pcW = { worker: { status: "idle", at: null } }, pcOk = { worker: { status: "ok", at: 1 } };
  const appRestart = { reconciler: { alive: false, heartbeat_at: 1 }, daemon: { reconciler: { running: false, wanted: false } } };
  ok("統一開通中 = setup(HALT 在、app 重開過那組欄位在,也一樣)", trExecState(st({ venues: VP, account: accP, president_connect: pcW, halt: { halted: true }, ...appRestart })) === "setup"
    && trExecState(st({ venues: VP, account: null, president_connect: { worker: { status: "running" } }, halt: {}, reconciler: { alive: false } })) === "setup");
  // 稽核 integ-0118 B-1:開通過(runtime 寫 worker.ok_at、之後失敗不清)、worker 才登入失敗停掉(機器重開落在維護時段 / 改密碼)——不是開通中:
  // 重開警示(B / C)與解除暫停鈕要在、讀帳失敗列為串接失敗、選單列不講「尚未啟動下單」(check_shell_tray_resident.js)
  { const pcF = { worker: { status: "failed", error: "LOGIN_FAILED:MAINTENANCE", ok_at: 5, wanted: false, at: 9 } };
    const mr = { reconciler: { alive: false, stopped: { reason: "machine_restart", at: 7 } }, daemon: { reconciler: { running: false, wanted: false } } };
    const S1 = st({ venues: VP, account: accP, president_connect: pcF, halt: {}, ...mr });
    ok("B-1 開通過→維護時段重開→登入失敗:重開停著 = halted(B,機器重開),不是 setup", trExecState(S1) === "halted" && trRestartKind(S1.report) === "machine" && !trSetupOnly(S1));
    ok("B-1 …重開沒停住 = unconfirmed(可能仍在下單)", trExecState(st({ venues: VP, account: accP, president_connect: pcF, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", gated: false } } })) === "unconfirmed");
    ok("B-1 …HALT 中 = halted(解除暫停鈕照一般狀態機畫);讀帳失敗列為串接失敗", trExecState(st({ venues: VP, account: accP, president_connect: pcF, halt: { halted: true }, reconciler: { alive: false } })) === "halted"
      && J(trFailedIds({ venues: VP, account: accP, president_connect: pcF })) === J(["president"]));
    ok("B-1 開通過又停掉:設定 › 帳戶 那一列不是開通中、但「繼續」照給(「確認登入」只在開通框裡);從沒 ok 過的是開通中、ok 的兩者皆非",
      trPresStopped({ president_connect: pcF }, "president") && !trPresWip({ president_connect: pcF }, "president")
      && !trPresStopped({ president_connect: { worker: { status: "failed", error: "LOGIN_FAILED:PASSWORD" } } }, "president") && trPresWip({ president_connect: { worker: { status: "failed" } } }, "president")
      && !trPresStopped({ president_connect: pcOk }, "president") && !trPresStopped({ president_connect: pcF }, "paper")
      && /const presIn = presW \|\| \(!ro && \(trPresStopped\(r, id\) \|\| trPresLoginHeld\(r, id\)\)\);/.test(src) && /if \(presIn && !headRelogin\) \{ const go = trEl\("button", "pf-act", t\(presLogin \? "tr\.presRelogin" : "cap\.continue"\)\);[^\n]*"pres-continue"/.test(src)
      && /!ro && id === "president" && \[presWip\(r\), trPresStopped\(r, id\), trPresLoginStopped\(r, id\), trPresLoginHeld\(r, id\)\], !ro && id === CAPITAL && \[trCapWip\(r, id\), trCaplStopped\(r, id\)\],/.test(src));
    ok("設計稽核 v045:登入停了的頁首〔重新登入〕實心、〔暫停下單〕描邊;設定 › 帳戶那一列頁首有鈕時不畫〔繼續〕與那句、狀態詞「登入已停止」;選單列寫短詞",
      /go\.className = "btn-fill"; go\.dataset\.stop = "1"; go\.textContent = t\("tr\.presRelogin"\);/.test(src) && /b\.classList\.toggle\("btn-out", presHeld \|\| hlMain\); b\.classList\.toggle\("btn-fill", !presHeld && !hlMain\);/.test(src)
      && /presLogin \? t\("tr\.s\.presStopped"\)/.test(src) && /if \(presLogin\) \{ if \(!headRelogin\) sub\.appendChild\(errLine\(t\("cx\.presStopped"\)\)\); \}/.test(src)
      && /stLoginStopped: t\("tr\.s\.presStopped"\)/.test(src) && /go\.textContent = t\("cap\.continue"\); go\.dataset\.venue = sv; delete go\.dataset\.stop;/.test(src));
    { const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"), M = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
      ok("設計複查 v045 R2/R3:登入停了的通知與事件列指〔重新登入〕不再叫人按「繼續」;暫停中遇到登入停了,標題下不接「平倉照常」",
        S.includes('"tr.ov.evPresStoppedNote": "新單與平倉都送不出去。到自動下單按「重新登入」。"') && S.includes('"tr.ov.evPresStoppedNote": "New orders and closes can’t go out. Press Sign In Again on the auto-trading page."')
        && S.includes('"tr.ov.evPresStoppedNoteCloud": "新單與平倉都送不出去。到網站確認登入。"') && S.includes('"tr.ov.evPresStoppedNoteCloud": "New orders and closes can’t go out. Confirm the login on the website."')
        && !/Press Continue on the auto-trading page/.test(S + M) && /ev_venue_login_blocked_n: "New orders and closes can’t go out\. Press Sign In Again on the auto-trading page\."/.test(M)
        && /else if \(state === "halted" && one && trVenueIds\(r\)\.indexOf\("president"\) >= 0 && trPresLoginHeld\(r, "president"\)\) p = P\(t\("tr\.halted"\), t\("tr\.halted"\), t\(TR\.env === "cloud" \? "tr\.presStoppedCloud" : "tr\.presStoppedHalted"\)\);/.test(src)
        && S.includes('"tr.presStoppedHalted": "統一登入已停止，新單與平倉都送不出去，要重新登入。"') && !/照常/.test(S.match(/"tr\.presStoppedHalted": "[^"]*"/g).join(""))); }
    ok("B-1 從沒 ok 過的 worker 碰到機器重開(停著 / 沒停住):也不是 setup——重開警示一律優先", trExecState(st({ venues: VP, account: accP, president_connect: pcW, halt: {}, ...mr })) === "halted"
      && trExecState(st({ venues: VP, account: accP, president_connect: pcW, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", gated: false } } })) === "unconfirmed"); }
  ok("統一開通中:不算串接失敗;worker ok 之後讀帳失敗才算", J(trFailedIds({ venues: VP, account: accP, president_connect: pcW })) === J([])
    && J(trFailedIds({ venues: VP, account: accP, president_connect: pcOk })) === J(["president"]));
  ok("worker ok 之後照一般狀態機(halted)", trExecState(st({ venues: VP, account: accP, president_connect: pcOk, halt: { halted: true }, reconciler: { alive: false } })) === "halted");
  ok("對帳器在跑(開通過、之後 worker 失敗)不算 setup:暫停鈕要在", trExecState(st({ venues: VP, account: accP, president_connect: { worker: { status: "failed" } }, halt: {}, reconciler: { alive: true }, daemon: { reconciler: { running: true } } })) === "running");
  ok("還綁著別家(模擬)就不是 setup", trExecState(st({ venues: { ...VP, ...V }, account: accP, president_connect: pcW, halt: {}, reconciler: { alive: false } })) === "dead");
  // 稽核 integ-0118 B-2:雲端那份狀態(st.cloud)不進 setup——「繼續」開的框只接這台電腦的統一,雲端照一般狀態機、開通交給網頁
  { const cloudSt = { alive: true, cloud: { code: "OK", machine: { state: "running" } }, report: { venues: VP, account: accP, president_connect: pcW, halt: {}, reconciler: { alive: false } } };
    ok("B-2 雲端視角:同一份開通中的回報不是 setup(dead,照一般狀態機);setup 分支畫「繼續」只在這台電腦", trExecState(cloudSt) === "dead" && !trSetupOnly(cloudSt)
      && trExecState(st(cloudSt.report)) === "setup" && /if \(state === "setup" && !stopped && TR\.env === "local"\) \{/.test(src)); }
  ok("沒有 president_connect(不是統一、或舊狀態檔)照舊", trExecState(st({ venues: VP, account: accP, halt: {}, reconciler: { alive: false } })) === "dead");
  ok("接線:setup 的標頭句「統一期貨 · 開通中」、短詞「開通中」、切換器詞 cap.pending(頂列不寫)、主鈕換「繼續」回開通清單、別的態把它拿掉",
    /if \(state === "setup"\) return P\(t\("cap\.pending"\), fbWhy \|\| trVenueLabel\(trVenueIds\(r\)\[0\], true\) \+ " · " \+ t\("cap\.pending"\)\);/.test(src) && /if \(state === "setup"\) return set\(null, "cap\.pending"\);/.test(src)
    && /go\.dataset\.venue = sv;/.test(src) && /go\.id = "tr-pres-continue"; go\.addEventListener\("click", \(\) => cxModalOpen\(go, go\.dataset\.venue\)\);/.test(src)
    && /if \(sv !== "president" && !CAPL_LOCAL_ON\) \{ if \(pcBtn\) pcBtn\.remove\(\); return; \}/.test(src) && /if \(pcBtn\) pcBtn\.remove\(\);/.test(src)); }
// 0.1.28:群益在這台電腦開通中(capital_local_connect)同一條 setup;雲端那份 capital_connect 不算這台電腦的開通
{ const VC = { capital: { credentials: true, pair: true, order: true, account: true } }, accC = { venues: { capital: { ok: false, error: "no snapshot yet" } } };
  const w = { worker: { status: "idle" } }, appRestart = { reconciler: { alive: false, heartbeat_at: 1 }, daemon: { reconciler: { running: false, wanted: false } } };
  const mr = { reconciler: { alive: false, stopped: { reason: "machine_restart", at: 7 } }, daemon: { reconciler: { running: false, wanted: false } } };
  ok("群益本機開通中 = setup(HALT、app 重開過那組欄位在也一樣);開通過(ok_at)/ ok 之後照一般狀態機",
    trExecState(st({ venues: VC, account: accC, capital_local_connect: w, halt: { halted: true }, ...appRestart })) === "setup"
    && trExecState(st({ venues: VC, account: accC, capital_local_connect: { worker: { status: "failed", ok_at: 5 } }, halt: { halted: true }, ...appRestart })) === "halted"
    && trExecState(st({ venues: VC, account: accC, capital_local_connect: { worker: { status: "ok" } }, halt: { halted: true }, ...appRestart })) === "halted");
  ok("…機器重開過 / 對帳器在跑 / 還綁別家 / 雲端視角 / 只有雲端的 capital_connect:都不是 setup",
    trExecState(st({ venues: VC, account: accC, capital_local_connect: w, halt: {}, ...mr })) === "halted"
    && trExecState(st({ venues: VC, account: accC, capital_local_connect: w, halt: {}, reconciler: { alive: true }, daemon: { reconciler: { running: true } } })) === "running"
    && trExecState(st({ venues: { ...VC, ...V }, account: accC, capital_local_connect: w, halt: {}, reconciler: { alive: false } })) === "dead"
    && !trSetupOnly({ alive: true, cloud: { code: "OK" }, report: { venues: VC, capital_local_connect: w, halt: {}, reconciler: { alive: false } } })
    && trExecState(st({ venues: VC, account: accC, capital_connect: w, halt: {}, reconciler: { alive: false } })) === "dead");
  ok("…統一與群益都在開通中 = setup;群益本機開通中不算串接失敗", trExecState(st({ venues: { ...VC, president: VC.capital }, capital_local_connect: w, president_connect: w, halt: {}, reconciler: { alive: false } })) === "setup"
    && J(trFailedIds({ venues: VC, account: accC, capital_local_connect: w })) === "[]"); }
ok("S5 狀態檔 build 失敗(只有 error、沒有 venues)= unknown,不是 noaccount", trExecState(st({ error: "boom" })) === "unknown" && trExecState(st({ daemon: {} })) === "unknown" && trExecState(st({ error: "x", venues: V })) === "unknown");
// 心跳檔新鮮期 300 秒:app 重開後 5 分鐘內上一次的心跳還算 alive,但監督者說對帳器沒在跑 → 不能畫「執行中」
ok("重開後舊心跳還新鮮、監督者說沒在跑 = dead", trExecState(st({ venues: V, halt: {}, reconciler: { alive: true }, daemon: { reconciler: { running: false } } })) === "dead"
  && trExecState(st({ venues: V, halt: {}, reconciler: { alive: true }, daemon: { reconciler: { running: true } } })) === "running"
  && trExecState(st({ venues: V, halt: {}, reconciler: { alive: true } })) === "running");
ok("M2 啟動下單要不要補 restart:聽監督者的,沒講才退回心跳", trRecRunning(st({ reconciler: { alive: true }, daemon: { reconciler: { running: false } } })) === false
  && trRecRunning(st({ reconciler: { alive: false }, daemon: { reconciler: { running: true } } })) === true
  && trRecRunning(st({ reconciler: { alive: true } })) === true && trRecRunning(st({ reconciler: { alive: false } })) === false
  && trRecRunning({ alive: false, report: { reconciler: { alive: true } } }) === false && trRecRunning(null) === false);
// 稽核 S1:常駐程式不在跑時的誠實狀態
const T0 = 1_000_000_000;
ok("S1 在跑 / 從沒起過(引擎還沒裝)= 不是 down", trHostDown({ running: true, lastExit: { code: 1, at: T0 } }, T0) === null && trHostDown({ running: false, lastExit: null }, T0) === null && trHostDown(null, T0) === null);
ok("S1 剛死 = 宿主重試中;90 秒後還沒起來 = 起不來", trHostDown({ running: false, lastExit: { code: 1, at: T0 } }, T0 + 5000) === "retry" && trHostDown({ running: false, lastExit: { code: 1, at: T0 } }, T0 + 91000) === "down");
ok("S1 宿主重試滿 5 次 = 起不來(不再顯示重新啟動中)", trHostDown({ running: false, restarts: 5, lastExit: { code: 1, at: T0 } }, T0 + 1000) === "down");
ok("等上一個下單機放鎖 = lock(含重試那支剛起來 running:true 的那幾秒);重試用完(lockRetry:null + exit 3)= 起不來", trHostDown({ running: false, lockRetry: { attempt: 2, max: 4, nextAt: T0 + 5000 }, lastExit: { code: 3, at: T0 } }, T0) === "lock"
  && trHostDown({ running: true, lockRetry: { attempt: 2, max: 4, nextAt: null }, lastExit: { code: 3, at: T0 } }, T0) === "lock" && trHostDown({ running: false, lockRetry: null, lastExit: { code: 3, at: T0 } }, T0) === "down");
ok("S1 exit 2/3 與 spawn 失敗不會重試 = 直接起不來", ["2", "3"].every((c) => trHostDown({ running: false, lastExit: { code: +c, at: T0 } }, T0) === "down") && trHostDown({ running: false, lastExit: { code: null, at: T0, error: "EACCES" } }, T0) === "down");
// 稽核 S2:error → 說法
ok("S2 UNKNOWN_RESULT = 結果不明(不能說沒送到)", trErrorKind("UNKNOWN_RESULT") === "unknown");
ok("S2 TIMEOUT / DAEMON_DOWN / BAD_ARGS / 空 = 沒送到", ["TIMEOUT", "DAEMON_DOWN", "BAD_ARGS", "NOT_ALLOWED", "", null, undefined].every((e) => trErrorKind(e) === "undelivered"));
ok("S2 handler 自己的字串 = 被拒絕", trErrorKind("ValueError: amounts must be numbers") === "rejected");
ok("HALT 優先於對帳器死活", trExecState(st({ venues: V, account: acct(true), halt: { halted: true }, reconciler: { alive: false } })) === "halted");
ok("對帳器沒心跳 = dead", trExecState(st({ venues: V, account: acct(true), halt: { halted: false }, reconciler: { alive: false } })) === "dead");
ok("全部正常 = running", trExecState(st({ venues: V, account: acct(true), halt: { halted: false }, reconciler: { alive: true } })) === "running");
ok("常駐程式不在:狀態檔說對帳器活著也不信", trExecState(st({ venues: V, account: acct(true), halt: {}, reconciler: { alive: true } }, false)) === "dead");
ok("指令通道:常駐程式不在或 listener 死了 = 不通", !trChannelUp(st({ command_listener: { alive: true } }, false)) && !trChannelUp(st({ command_listener: { alive: false } })) && trChannelUp(st({ command_listener: { alive: true } })));

// 稽核 S11:看不懂的回 null(不是 0、更不是放大後的數)
ok("S11 正常寫法:純數字、千分位、$、前後空白、兩位小數、空字串 = 0", trParseAmount("1,000") === 1000 && trParseAmount(" $12.345 ") === 12.35 && trParseAmount("1500.5") === 1500.5 && trParseAmount(".5") === 0.5 && trParseAmount("1,234,567.89") === 1234567.89 && trParseAmount("") === 0 && trParseAmount("0") === 0);
ok("S11 歐式小數不會被放大:「1,5」不是 15、「1.000,50」不是 1", trParseAmount("1,5") === null && trParseAmount("1.000,50") === null && trParseAmount("1,00") === null && trParseAmount("12,3456") === null);
ok("S11 科學記號 / 夾字母 / 負數 / 多個小數點 拒收", ["1e5", "1e999", "12abc", "abc", "-5", "1.2.3", ".", ",", "1 000", "Infinity", "NaN"].every((x) => trParseAmount(x) === null));
ok("S11 上限對齊宿主 1e9", trParseAmount("1000000000") === 1e9 && trParseAmount("1000000000.01") === null && trParseAmount("1,000,000,001") === null);
const names = ["a", "b", "c"], stored = { b: 300, gone: 50 };
ok("送出:表上的每一支都送(在表上 = 在組合裡,同網頁 currentAmounts);已在組合的改 0 仍留 key;勾了沒填錢的以 0 進去", J(trAmountsToSend(names, stored, { a: 500, b: 0 })) === J({ a: 500, b: 0, c: 0 }));
ok("送出:沒改的沿用已存值", J(trAmountsToSend(names, stored, {})) === J({ a: 0, b: 300, c: 0 }));
ok("表上沒列的存量 = 移出組合(picker 取消勾選是唯一的路;「清單載入後不在清單上」的推論退役)", J(trRemoved(stored, trAmountsToSend(names, stored, {}))) === J(["gone"]));
// keep = 表上沒列、但要原樣帶著的(雲端讀不到的那幾支);不在 stored 的 keep 不憑空長出來
ok("keep 的那幾支原樣帶著、不算移出;沒 keep / 壞 keep 就是只送表上的", J(trAmountsToSend([], stored, {}, ["b", "gone", "nope"])) === J({ b: 300, gone: 50 }) && J(trRemoved(stored, trAmountsToSend([], stored, {}, ["b", "gone"]))) === J([])
  && J(trAmountsToSend([], stored, {}, true)) === J({}) && J(trAmountsToSend([], stored, {})) === J({}));
{ const zt = trZoneTotals({ a: 500, b: 300 }, () => "USDT", null);
  ok("合計:只有一區 = 一段、帶那一區的幣、不加 ≈(倍數另由 trEquityMult 算)", J(zt.total) === J({ segs: [{ ccy: "USDT", v: 800, approx: false }], missing: false }) && !("mult" in zt) && zt.zones.USDT.rows === 2 && zt.zones.USDT.sum === 800);
  ok("spec-0.1.13 #3:表上只有幣別未定區時合計照加、沒有幣別", J(trZoneTotals({ a: 500 }, () => TR_ZONE_UNKNOWN, null).total) === J({ segs: [{ ccy: null, v: 500, approx: false }], missing: false })); }
{ const vm = require("vm"), c = vm.createContext({ t: (k) => k });
  vm.runInContext(src.slice(src.indexOf("const PAPER = "), src.indexOf("\nfunction trEl(")).replace(/^const /gm, "var "), c);
  ok("spec-0.1.13 #3 讀帳失敗的幣別退路:群益 TWD、OKX USD、模擬與其他四家 USDT;自訂交易所 / 沒有交易所 = null(不再寫死 USDT)",
    vm.runInContext("[trVenueCcy('capital'), trVenueCcy('okx'), trVenueCcy('paper'), trVenueCcy('binance'), trVenueCcy('bingx'), trVenueCcy('gateio'), trVenueCcy('bybit'), trVenueCcy('myex'), trVenueCcy(null), trVenueCcy('toString')].join()", c)
      === "TWD,USD,USDT,USDT,USDT,USDT,USDT,,,");
  ok("#3 接線:trCcy = 讀到的幣別 → 那家的固定幣別;不再有 || \"USDT\"", /function trCcy\(\) \{ const id = trVenueId\(\), e = trLiveEntry\(trReport\(\), id\); return \(e && e\.currency\) \|\| trVenueCcy\(id\); \}/.test(src)); }
ok("沒有淨值(null / 0)就沒有倍數,不拿 0 去除", trEquityMult({ a: 1 }, () => "USDT", null, "binance", "USDT", null, null) === null && trEquityMult({ a: 1 }, () => "USDT", null, "binance", "USDT", 0, null) === null);
// 查證報告 #1:台指期口數列(同網頁 TXF_SPECS / txfRefMoney / paintTotal)
ok("台指期口數列:TXF / MXF / TMF(大小寫、空白不拘)= 200 / 50 / 10 點值;其他標的不是", trTxfSpec("TXF").cv === 200 && trTxfSpec("mxf").cv === 50 && trTxfSpec(" TMF ").cv === 10
  && trTxfSpec("TXF").prod === "tr.txfProd.txf" && trTxfSpec("BTCUSDT") === null && trTxfSpec("2330") === null && trTxfSpec(null) === null && trTxfSpec("toString") === null);
ok("口數 → 參考金額:0 口 = 0;有報價 = 口 × 點值 × 指數;沒報價 = null(不猜)", trTxfRefMoney(TR_TXF_SPECS.TXF, 0, null) === 0
  && trTxfRefMoney(TR_TXF_SPECS.TXF, 2, 20000) === 8000000 && trTxfRefMoney(TR_TXF_SPECS.MXF, 2, null) === null && trTxfRefMoney(TR_TXF_SPECS.MXF, 2, 0) === null);
ok("口數輸入(spec-0.1.13 #2):整數照收、千分位可、空白 = 0;小數、負數、看不懂 = null(不再截成整數)", trParseLots("5") === 5 && trParseLots(" 12 ") === 12 && trParseLots("1,000") === 1000 && trParseLots("") === 0
  && ["1.9", "2.0", "2.", ".5", "-3", "-1", "abc", "1,00", "1e3", "$3", "1 000"].every((x) => trParseLots(x) === null));
ok("口數錯誤分兩種:不是整數 = bad、整數但超過 1e9 = big;看得懂 = null", trLotsError("2.5") === "bad" && trLotsError("abc") === "bad" && trLotsError("-1") === "bad"
  && trLotsError("1,000,000,001") === "big" && trLotsError("1000000000") === null && trLotsError("") === null && trLotsError("3") === null);
ok("spec-0.1.13 #4 單複數:顯示的數 |n| = 1 用單數;0、0.5、1.2、2、-2、NaN、非數字用複數", trLotsKey(1, "m", "o") === "o" && trLotsKey(-1, "m", "o") === "o"
  && [0, 0.5, 1.2, 2, -2, NaN, null, "1"].every((n) => trLotsKey(n, "m", "o") === "m"));
{ const TXF = TR_TXF_SPECS.TXF, MXF = TR_TXF_SPECS.MXF, TMF = TR_TXF_SPECS.TMF;
  { const cxp = src.slice(src.indexOf("  else if (picked) {\n    const ks = cxKeySteps("), src.indexOf("  const slot = trEl(", src.indexOf("const ks = cxKeySteps(")));
  const STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
  ok("StockCoin 說明句:只在選 StockCoin 時出、放在步驟 2 欄位下、金鑰去向那句之前(磚那一態不畫;本機與雲端同一段 code);zh / en 都有",
    /\n    if \(venue === "stockcoin"\) b2\.appendChild\(trEl\("p", "cx-hint", t\("cx\.note\.stockcoin"\)\)\);\n/.test(cxp)
    && cxp.indexOf('fld("cx-api"') < cxp.indexOf('"cx.note.stockcoin"') && cxp.indexOf('"cx.note.stockcoin"') < cxp.indexOf('"cx.fact.key"')
    && STR.zh["cx.note.stockcoin"] === "金鑰要建成合約類型，並先在 StockCoin App 把資金轉進合約帳戶，Blave 只讀得到那裡的餘額。" && STR.en["cx.note.stockcoin"] === "Create a futures-type key, and move your funds into the futures account in the StockCoin app first. Blave can only read that balance.");
}
{ const S3 = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"), has = (k, v) => S3.includes(J(k) + ": " + J(v));
  ok("order-copy #8 暫停框:主鈕「暫停下單 / Pause Trading」(0.1.27;en Title Case,Wei 11-23);舊 lib 第一句照舊講出場照常(兩種 self_ledger 各一句)", has("tr.stopKeep", "暫停下單") && has("tr.stopKeep", "Pause Trading")
    && /^"tr\.stopChoice": "平倉與停損停利照常執行。/m.test(S3.split("\n").map((l) => l.trim()).join("\n")) && has("tr.stopChoiceSelf", "平倉與停損停利照常執行。「暫停並關閉部位」只平自動下單建立的部位，你手動開的單不動。"));
  // 凍結那兩組把「暫停並關閉部位」拆到 <選句>2 另起一行(文案清長句):四種組合畫出來的框都要有鈕上的字
  ok("0.1.27 稽核 s18 暫停框:四種組合的引號裡寫的是鈕上的字「暫停並關閉部位」(tr.stopFlat;凍結那組在 Freeze2);重建句講照金額重建、不寫「下單機會」",
    has("tr.stopFlat", "暫停並關閉部位") && ["tr.stopChoice", "tr.stopChoiceFreeze2", "tr.stopChoiceSelf", "tr.stopChoiceSelfFreeze2"].every((k) => new RegExp(J(k).replace(/\./g, "\\.") + ': "[^"]*「暫停並關閉部位」').test(S3))
    && !S3.includes("「關閉部位」") && !S3.includes("下單機會") && ["tr.closeAllWarn2", "tr.cloud.closeAllWarn2Unconfirmed"].every((k) => new RegExp(J(k).replace(/\./g, "\\.") + ': "[^"]*照金額重建部位').test(S3)));
  ok("0.1.27 完全凍結:暫停框照 halt.freeze 換句(Freeze 那組講什麼單都不送);freeze 那兩句不提照常執行",
    /freeze = trHaltFreeze\(r\), choice = \(trIsPaper\(\) \? "tr\.stopChoicePaper" : r\.self_ledger === true \? "tr\.stopChoiceSelf" : "tr\.stopChoice"\) \+ \(freeze \? "Freeze" : ""\);/.test(src)
    && /lines: trStopAllLines\(r, choice, freeze\)\n/.test(src) && /return freeze \? \[trFreezeLead\(r, choice\), t\(choice \+ "2"\)\] : \[t\(choice\)\];\n\}/.test(src)
    && ["tr.stopChoiceFreeze", "tr.stopChoiceSelfFreeze", "tr.stopChoicePaperFreeze", "tr.haltReasonFreeze", "tr.haltUnboundFreeze", "tr.haltUnboundBackFreeze", "tr.haltRebindFreeze", "tr.acct.doneSameFreeze"].every((k) => S3.includes(J(k) + ": ") && !new RegExp(J(k).replace(/\./g, "\\.") + ': "[^"]*照常執行').test(S3)));
  // 停損單那句由 trExStopSay 接在後面(行為在 check_shell_trade_header.js、check_shell_multi_account.js):凍結的前半跟模擬那組同字、自己不提交易所的停損單
  ok("凍結的前半:真錢兩組跟模擬那組一字不差(兩語)", ["tr.stopChoiceFreeze", "tr.stopChoiceSelfFreeze", "tr.stopChoicePaperFreeze"].every((k) => has(k, "While paused, no orders go out, not even exits, stops or take-profits.") && has(k, "暫停期間什麼單都不送，平倉與停損停利也不執行。")));
  // 0.1.71 留存 P1 §6.1:模擬帳戶的暫停框與重開停住通知不講「交易所上的停損單」(模擬沒有交易所);引號裡照樣是鈕上的字
  ok("§6.1 模擬那組(tr.stopChoicePaper／Freeze／Freeze2、tm.evRestartStoppedNotePaper)兩語都在、都不提交易所的停損單;Paper／PaperFreeze2 引號裡是「暫停並關閉部位」",
    ["tr.stopChoicePaper", "tr.stopChoicePaperFreeze", "tr.stopChoicePaperFreeze2", "tm.evRestartStoppedNotePaper"].every((k) => (S3.match(new RegExp(J(k).replace(/\./g, "\\.") + ': "([^"]*)"', "g")) || []).length === 2
      && !new RegExp(J(k).replace(/\./g, "\\.") + ': "[^"]*(交易所上的停損單|Stop orders on the exchange)').test(S3))
    && ["tr.stopChoicePaper", "tr.stopChoicePaperFreeze2"].every((k) => new RegExp(J(k).replace(/\./g, "\\.") + ': "[^"]*「暫停並關閉部位」').test(S3))); }
{ // order-copy #14:lib 的 [order_reject:<kind>] 放在最前面 → 六句白話(每句自己帶標的);沒有 token 照舊原文
  const K = ["insufficient_margin", "below_min_size", "symbol_unavailable", "key_permission", "reduce_only_rejected", "paper_margin"];
  ok("order-copy #14 token:六種都認、只認最前面;舊的兩個 token 照舊;沒有 token = null", K.every((k) => trErrToken("[order_reject:" + k + "] Binance error -2019: x") === k)
    && trErrToken("close_symbol: [order_reject:key_permission] x") === null && trErrToken("[order_reject:nope] x") === null
    && trErrToken("OKX 帳戶模式 [okx_account_mode] (OKX 51010)") === "okx_account_mode" && trErrToken("Binance error -2019: Margin is insufficient.") === null
    && ["__proto__", "constructor", "toString"].every((k) => trErrToken("[order_reject:" + k + "] x") === null && !Object.prototype.hasOwnProperty.call(TR_REJECT_TEXT, k)));   // 稽核 S5:原型上的名字不能被當成分類
  ok("order-copy #14 對照表:六種 → tr.err.margin / minSize / symbol / key / reduceOnly / paperMargin", J(K.map((k) => TR_REJECT_TEXT[k])) === J(["tr.err.margin", "tr.err.minSize", "tr.err.symbol", "tr.err.key", "tr.err.reduceOnly", "tr.err.paperMargin"])
    && /if \(p && Object\.prototype\.hasOwnProperty\.call\(TR_REJECT_TEXT, p\.kind\)\) return t\(TR_REJECT_TEXT\[p\.kind\], \{ sym \}\);/.test(src));
  // Bitget 40092(lib/account_bitget error_of 的句子形狀):固定標記先認,不落成通用的 tr.err.symbol;前面有呼叫端前綴也認
  { const b = "[order_reject:symbol_unavailable] Bitget 依所在地區或帳戶資格不開放這項交易給這個帳戶 [bitget_account_eligibility]（code=40092），跟策略本身無關：換一個能交易的標的";
    ok("Bitget 40092:[bitget_account_eligibility] → tr.err.bitgetEligibility(帶 {sym});沒有那個標記的 symbol_unavailable 照舊 tr.err.symbol",
      trErrToken(b) === "bitget_account_eligibility" && trErrToken("close_symbol: " + b) === "bitget_account_eligibility" && TR_REJECT_TEXT.bitget_account_eligibility === "tr.err.bitgetEligibility"
      && trErrToken("[order_reject:symbol_unavailable] bitget code=45119: x") === "symbol_unavailable"); }
  // Bitget 統一帳戶沒開放:lib _require_verified 的句子形狀(kind=key_permission)→ 照實講還不支援,不落成 tr.err.key;閘門值照 trade.js 原文
  { eval("var BITGET_VERIFIED_MODES = " + /\nconst BITGET_VERIFIED_MODES = (\[[^\]]*\]);/.exec(src)[1]);
    const u = "[order_reject:key_permission] 這組 Bitget 金鑰的帳戶是統一帳戶 [bitget_account_mode:uta]，Blave 還不支援 Bitget 的統一帳戶（目前只支援經典帳戶）";
    // UTA 開了(0.1.33)就不再有這種拒絕;萬一舊 lib 還丟,照一般的 key_permission(只認最前面)
    const shut = BITGET_VERIFIED_MODES.indexOf("uta") < 0, want = shut ? "bitget_uta_unsupported" : "key_permission";
    ok("Bitget UTA 沒開放:[bitget_account_mode:uta] → tr.err.bitgetUta(下單)、讀帳那列 cx.err.bitgetUtaBound;經典帳戶的標記照舊 key_permission",
      trErrToken(u) === want && trErrToken("close_symbol: " + u) === (shut ? want : null) && TR_REJECT_TEXT.bitget_uta_unsupported === "tr.err.bitgetUta"
      && trErrToken("[order_reject:key_permission] x [bitget_account_mode:classic]") === "key_permission"
      && src.includes('if (trErrToken(ae.msg) === "bitget_uta_unsupported") sub.appendChild(errLine(t("cx.err.bitgetUtaBound")));')); }
  // Bitget 40731(lib/account_bitget error_of 的句子形狀,kind=key_permission):跟單金鑰先認,不落成 tr.err.key;連接框、讀帳那列、雲端視角都換句
  { const c = "CoinwError: 這個 CoinW 帳戶是分倉模式 [coinw_split_layout]，Blave 不支援";
    ok("CoinW 分倉:[coinw_split_layout] → cx.err.coinwSplit(連接框本機與雲端),下面不接 IP 白名單",
      trErrToken(c) === "coinw_split_layout" && src.includes('if (c === "REJECTED" && trErrToken(d.reason) === "coinw_split_layout") return t("cx.err.coinwSplit");')
      && src.includes(': trErrToken(d.error) === "coinw_split_layout" ? t("cx.err.coinwSplit")') && /const CX_IPADD_SKIP = \[[^\]]*"coinw_split_layout"/.test(src)); }
  { const c = "[order_reject:key_permission] 這組 Bitget 金鑰屬於跟單或帶單帳戶 [bitget_copy_trading_key]（code=40731），Bitget 不讓它讀一般帳戶或下單";
    ok("Bitget 40731:[bitget_copy_trading_key] → tr.err.bitgetCopyKey(下單)、cx.err.bitgetCopyKeyBound(讀帳那列)、cx.err.bitgetCopyKey(連接框本機與雲端)",
      trErrToken(c) === "bitget_copy_trading_key" && trErrToken("close_symbol: " + c) === "bitget_copy_trading_key" && TR_REJECT_TEXT.bitget_copy_trading_key === "tr.err.bitgetCopyKey"
      && src.includes('else if (trErrToken(ae.msg) === "bitget_copy_trading_key") sub.appendChild(errLine(t("cx.err.bitgetCopyKeyBound")));')
      && src.includes('if (c === "REJECTED" && trErrToken(d.reason) === "bitget_copy_trading_key") return t("cx.err.bitgetCopyKey");')
      && src.includes(': trErrToken(d.error) === "bitget_copy_trading_key" ? t("cx.err.bitgetCopyKey")')
      // 對帳器的 CREDENTIAL HALT(manager/reconciler reason 尾端帶標記)→ 橫幅 tr.haltBitgetCopyKey
      && src.includes('if (H && rk !== "machine" && /\\[bitget_copy_trading_key\\]/.test(String((r.halt && r.halt.reason) || ""))) return t("tr.haltBitgetCopyKey");')); }
  const vm = require("vm"), ta = { value: "", focused: false, focus() { this.focused = true; } }, ctx = { $: () => ta, t: (k, v) => k + "|" + v.sym + "|" + v.err, TR: { env: "local" }, autosize() {}, tracked: [], String,
    paneSt: { chat: { off: true } }, opened: [], paneToggle(k, off) { ctx.opened.push([k, off]); }, trackFeature: (x) => ctx.tracked.push(x) };
  vm.createContext(ctx); vm.runInContext(src.slice(src.indexOf("function trErrAsk("), src.indexOf("function trLivePositions(")), ctx);
  vm.runInContext("trErrAsk('BTCUSDT', '[order_reject:key_permission] Binance error -2015: x')", ctx);
  const first = ta.value; ta.value = "我想問  "; ctx.TR.env = "cloud"; vm.runInContext("trErrAsk('ETHUSDT', 'raw')", ctx);
  ok("order-copy #14 請 agent 查原因:填進本機聊天框({err} 是原文)、展開聊天欄、焦點放進去、不送出;原本有字就接在後面另起一行;雲端視角用 askPromptCloud(一樣填本機框)",
    first === "tr.err.askPrompt|BTCUSDT|[order_reject:key_permission] Binance error -2015: x" && ta.value === "我想問\ntr.err.askPromptCloud|ETHUSDT|raw" && ta.focused
    && J(ctx.opened[0]) === J(["chat", false]) && J(ctx.tracked) === J(["trade_err_ask", "trade_err_ask"]) && !/submitMessage|sendDraft/.test(src.slice(src.indexOf("function trErrAsk("), src.indexOf("function trLivePositions("))), J(ta.value)); }
ok("ux §2.1 訊號欄:×1.00 / ×−1.00(U+2212)/ ×1.80 / ×0;拿不到也是 ×0(units spec §3.3,同網頁)", trSignalText(1) === "×1.00" && trSignalText(-1) === "×\u22121.00" && trSignalText(1.8) === "×1.80" && trSignalText(0) === "×0"
  && [undefined, null, NaN, "1"].every((x) => trSignalText(x) === "×0"));
{ const tc = (w, market) => trTypeC({ weights: w, market: market || "swap" });
  ok("units §8.2 Type C 訊號 = 持有權重合計:只做多 ×0.99、只做空 ×−0.40、多空混合 Σ|w'| 不帶號、算過但空手 ×0", trSignalText(undefined, tc({ A: 0.5, B: 0.49, C: 0 })) === "×0.99"
    && trSignalText(undefined, tc({ A: -0.3, B: -0.1 })) === "×\u22120.40" && trSignalText(undefined, tc({ A: 0.5, B: -0.3 })) === "×0.80" && trSignalText(undefined, tc({ A: 0, B: 0 })) === "×0"
    && trSignalText(undefined, tc({ A: -0.5, B: 0.5 }, "spot")) === "×0.50"); }
{ const st = { a: { symbol: "BTCUSDT", market: "swap", position: 1 }, b: { symbol: "BTC-USDT", market: "swap", position: -1 }, c: { weights: { BTCUSDT: 0.5, ETHUSDT: 0.5 }, market: "swap" }, z: { symbol: "BTCUSDT", market: "swap", position: 1 } };
  const C = trContribs({ a: 1000, b: 1000, c: 400, z: 0 }, st);
  ok("ux §2.2 拆解:跟 trClientTargets 同一套(canon 代號、Type C 金額 × 權重),逐支留著;金額 0 的不算", J(C.BTCUSDT.map((r) => [r.name, r.v, r.w])) === J([["a", 1000, false], ["b", -1000, false], ["c", 200, true]]) && C.ETHUSDT.length === 1
    && Object.keys(C).every((k) => Math.abs(C[k].reduce((s, r) => s + r.v, 0) - trClientTargets({ a: 1000, b: 1000, c: 400, z: 0 }, st)[k]) < 1e-9));
  ok("ux §2.3 合計句:同方向 sum、一多一空同額 sumOffZero、部分抵銷 sumOff(m = 抵銷掉的那一份)", trNetSum([{ v: 1000 }, { v: 800 }]).kind === "sum"
    && J(trNetSum([{ v: 1000 }, { v: -1000 }])) === J({ kind: "sumOffZero", t: 0, l: 1000, s: 1000, m: 1000 }) && J(trNetSum([{ v: 1000 }, { v: -400 }])) === J({ kind: "sumOff", t: 600, l: 1000, s: 400, m: 400 })
    && trNetSum([{ v: -300 }, { v: -100 }]).kind === "sum"); }
}
/* ── 依計價分區(designer 0124-review units spec §9)── 每一條都做過 mutation(把實作改壞看它紅) */
{ // a = 口數列(×100 換成名目台幣),b = USDT 列,c = 台股 TWD 列,u = 幣別未定
  const Z = { a: TR_ZONE_LOTS, b: "USDT", c: "TWD", u: TR_ZONE_UNKNOWN }, zone = (n) => Z[n], ref = (n, v) => (n === "a" ? v * 100 : v);
  const FX = { USDT: 1, USD: 1, TWD: 32 };
  const segs = (am, zf, m, sort) => J(trZoneTotals(am, zf || zone, m === undefined ? ref : m, sort).total);
  // 金額的幣別 spec §4.2:不讀匯率、一種幣一段;台股與口數區併成一段 TWD(含口數就 ≈);0 元的區不成段;幣別未定不成段;缺報價整個算不出來
  ok("display-ccy §4.2 兩區以上各幣並列、不換算、不讀匯率(2 口 → ≈ 200 TWD、500 USDT 兩段,照 sort 給的區序)",
    segs({ a: 2, b: 500 }, null, undefined, (ks) => ["b", "a"].map((n) => Z[n]).filter((z) => ks.indexOf(z) >= 0)) === J({ segs: [{ ccy: "USDT", v: 500, approx: false }, { ccy: "TWD", v: 200, approx: true }], missing: false })
    && segs({ a: 2, b: 500 }) === J({ segs: [{ ccy: "TWD", v: 200, approx: true }, { ccy: "USDT", v: 500, approx: false }], missing: false }));
  ok("display-ccy §4.2 同幣合併:台股 TWD 與台指期口數併成一段 TWD,帶 ≈;位置是先出現的那一區(3,200 + 2 口 = ≈ 3,400 TWD)",
    segs({ c: 3200, a: 2, b: 500 }) === J({ segs: [{ ccy: "TWD", v: 3400, approx: true }, { ccy: "USDT", v: 500, approx: false }], missing: false })
    && segs({ b: 500, c: 3200 }) === J({ segs: [{ ccy: "USDT", v: 500, approx: false }, { ccy: "TWD", v: 3200, approx: false }], missing: false }));
  ok("display-ccy §7-3 金額為 0 的區不成段(0 元 TWD + 500 USDT = 一段 USDT);全是 0 = 沒有段",
    segs({ c: 0, b: 500 }) === J({ segs: [{ ccy: "USDT", v: 500, approx: false }], missing: false }) && segs({ c: 0, b: 0 }) === J({ segs: [], missing: false }));
  ok("display-ccy §4.2 幣別未定不成段(還有別區時);表上只有它時是一段沒有幣別的數",
    segs({ b: 500, u: 70 }) === J({ segs: [{ ccy: "USDT", v: 500, approx: false }], missing: false }) && segs({ u: 70 }) === J({ segs: [{ ccy: null, v: 70, approx: false }], missing: false }));
  ok("display-ccy §4.2 缺台指期報價:整個合計算不出來(missing);0 口的口數列不問報價",
    JSON.parse(segs({ a: 2, b: 500 }, null, (n, v) => (n === "a" ? null : v))).missing === true && JSON.parse(segs({ a: 0, b: 500 }, null, (n, v) => (n === "a" ? null : v))).missing === false);
  ok("§9.4 小計的原料:每區列數(含 0 元的列)與原單位加總", J(trZoneTotals({ b: 500, b2: 0, c: 1 }, (n) => (n === "c" ? "TWD" : "USDT"), null).zones) === J({ USDT: { rows: 2, sum: 500, money: 500 }, TWD: { rows: 1, sum: 1, money: 1 } }));
  ok("只有口數區:合計 = 名目 TWD、≈(全是口數列也出合計,推翻 desktop-10-08 #4);缺報價 → missing", segs({ a: 2 }) === J({ segs: [{ ccy: "TWD", v: 200, approx: true }], missing: false })
    && JSON.parse(segs({ a: 2 }, null, () => null)).missing === true); }
ok("§9.2 分區鍵:台指期 → 口數區(Type C 不算);quote_ccy 有值就照用(null = runtime 判不出,退尾碼——稽核 integ-0124 P1-1 C);台股 TWD;白名單精確尾碼(FDUSD 不讀成 USD、BTCUSD 不推)",
  trRowZone("t", "TXF", null, false, null) === TR_ZONE_LOTS && trRowZone("t", "TXF", null, false, { t: "TWD" }) === TR_ZONE_LOTS
  && trRowZone("s", "BTCUSDT", null, false, { s: "USDC" }) === "USDC" && trRowZone("s", "BTCUSDT", null, false, { s: null }) === "USDT" && trRowZone("s", "BTCUSD", null, false, { s: null }) === TR_ZONE_UNKNOWN && trRowZone("s", "BTCUSDT", null, false, { other: "X" }) === "USDT"
  && trRowZone("s", "2330", null, false, null) === "TWD" && trRowZone("s", "00631L.TW", null, false, null) === "TWD" && trRowZone("s", "ETHFDUSD", null, false, null) === "FDUSD"
  && trRowZone("s", "BTC-USDC", null, false, null) === "USDC" && trRowZone("s", "BTCUSD", null, false, null) === TR_ZONE_UNKNOWN && trRowZone("s", "BTCUSD_PERP", null, false, null) === TR_ZONE_UNKNOWN
  && trRowZone("s", "USDT", null, false, null) === TR_ZONE_UNKNOWN && trRowZone("s", null, null, false, null) === TR_ZONE_UNKNOWN);
ok("§9.2 SOLUSDC 算 USDC:分區不看帳戶幣(函式根本不收帳戶幣;綁 Binance 的 USDT 帳戶也一樣)", trRowZone("sol", "SOLUSDC", null, false, null) === "USDC" && trRowZone.length === 5);
{ const tc = (w) => trTypeC({ weights: w, market: "spot" });
  ok("§9.2 Type C:成分全台股 → TWD;跨幣別 → 未定;quote_ccy null 時往下推成分;還沒算權重退回清單的「2330,2454」;成分是台指期不推",
    trRowZone("c", null, tc({ 2330: 0.5, 2454: 0 }), true, null) === "TWD" && trRowZone("c", null, tc({ BTCUSDT: 0.5, "2330": 0.5 }), true, null) === TR_ZONE_UNKNOWN
    && trRowZone("c", null, tc({ BTCUSDT: 0.5, ETHUSDT: 0.5 }), true, { c: null }) === "USDT" && trRowZone("c", "2330,2454", null, true, null) === "TWD" && trRowZone("c", null, null, true, null) === TR_ZONE_UNKNOWN
    && trRowZone("c", null, tc({ TXF: 1 }), true, null) === TR_ZONE_UNKNOWN && trRowZone("c", null, tc({ BTCUSDT: 1 }), true, { c: "usdc" }) === "USDC"); }
ok("§9.3 區順序:固定 USDT → USDC → 其他(字母序)→ TWD → 台指期(口)→ 幣別未定;沒綁不動",
  J(trZoneOrder([TR_ZONE_UNKNOWN, "TWD", TR_ZONE_LOTS, "FDUSD", "USDC", "BUSD", "USDT"], null, null)) === J(["USDT", "USDC", "BUSD", "FDUSD", "TWD", TR_ZONE_LOTS, TR_ZONE_UNKNOWN]));
ok("§9.3 綁加密所:帳戶幣那一區第一、其他加密區跟著,台股與台指期照固定序在後;綁台灣券商:口數區第一",
  J(trZoneOrder(["TWD", "USDT", "USDC", TR_ZONE_LOTS], "binance", "USDC")) === J(["USDC", "USDT", "TWD", TR_ZONE_LOTS])
  && J(trZoneOrder(["USDT", "TWD", TR_ZONE_LOTS, TR_ZONE_UNKNOWN], "capital", TR_ZONE_LOTS)) === J([TR_ZONE_LOTS, "USDT", "TWD", TR_ZONE_UNKNOWN]));
ok("永豐(sinopac)同群益／統一是台灣期貨券商:口數區、區排序、口數單、只算台指期策略的金額(trTwFutVenue)",
  trMultZone("sinopac", "TWD", []) === TR_ZONE_LOTS && J(trZoneOrder(["USDT", "TWD", TR_ZONE_LOTS], "sinopac", TR_ZONE_LOTS)) === J([TR_ZONE_LOTS, "USDT", "TWD"])
  && trOrderLots({ exchange: "sinopac", symbol: "X" })
  && trTradableFunded({ venues: { sinopac: { credentials: true, pair: true, order: true, account: true } }, config: { amounts: { a: 100, b: 100 } }, states: { a: { symbol: "BTCUSDT" }, b: { symbol: "TXF" } } }) === 1);
ok("§9.3 帳戶幣那一區(排序用):加密所 = 帳戶幣;OKX 回 USD、表上只有 USDT → USDT 區(平台匯率兩者同為 1);台灣券商 = 口數區(帳戶幣要是 TWD);沒綁 / 帳戶幣未知 = null",
  trMultZone("binance", "USDT", ["USDT"]) === "USDT" && trMultZone("okx", "USD", ["USDT", "TWD"]) === "USDT" && trMultZone("okx", "USD", ["USD"]) === "USD"
  && trMultZone("capital", "TWD", []) === TR_ZONE_LOTS && trMultZone("president", "USDT", []) === null && trMultZone(null, "USDT", ["USDT"]) === null && trMultZone("myex", null, ["USDT"]) === null
  && trMultZone("binance", "TWD", ["TWD", "USDT"]) === null && trZoneOrder(["TWD", "USDT"], "binance", "TWD")[0] === "USDT");
// 0.1.28 USD 區只會是美股(runtime quote_ccy 只有 us_stock 回 USD):不是加密所交易的區——OKX 帳戶幣 USD 有 USDT 區就掛 USDT,USD 區不往前排
ok("§9.3 USD 區不當帳戶區:OKX USD 帳戶、表上 USD＋USDT → USDT 區;綁定時 USD 區排在加密區後面(同網頁 pfAcctGroup／pfGroups.traded)",
  trMultZone("okx", "USD", ["USD", "USDT"]) === "USDT" && J(trZoneOrder(["USDT", "USD"], "okx", "USD")) === J(["USDT", "USD"])
  && J(trZoneOrder(["USD", "USDC", "TWD"], "okx", "USDC")) === J(["USDC", "USD", "TWD"]));
/* 淨值倍數(稽核 integ-0124 P1-1;Wei 10-13 安全檢查拿掉、只留表底一個倍數):綁定交易所會下單的列全部換成帳戶幣 ÷ 淨值。
   FX 故意沒有 USDC(平台匯率表常見情況):缺匯率當 1:1,不能把那一列丟掉 */
{ const FX = { USD: 1, USDT: 1, TWD: 32, BUSD: 2 }, ref = (n, v) => (n === "lot" ? v * 100 : v);
  const zm = { u1: "USDT", c1: "USDC", c2: "USDC", tw: "TWD", lot: TR_ZONE_LOTS, unk: TR_ZONE_UNKNOWN, bu: "BUSD" }, zone = (n) => zm[n];
  const near = (x, y) => typeof x === "number" && Math.abs(x - y) < 1e-9;
  ok("A:OKX 帳戶幣 USD、只跑 BTCUSDC 永續 20,000、淨值 1,000 → 20 倍(舊碼分區後是 null)", near(trEquityMult({ c1: 20000 }, zone, ref, "okx", "USD", 1000, FX), 20));
  ok("B:OKX USDT 5,000 + USDC 15,000、淨值 1,000 → 20 倍(不是只算 USDT 區的 5 倍);Binance USDT 帳戶同樣", near(trEquityMult({ u1: 5000, c2: 15000 }, zone, ref, "okx", "USD", 1000, FX), 20)
    && near(trEquityMult({ u1: 5000, c2: 15000 }, zone, ref, "binance", "USDT", 1000, FX), 20));
  ok("C:quote_ccy 回 null 的 BTCUSDT 退尾碼進 USDT 區、算進倍數;仍判不出的未定列也照 1:1 算進去(多算比漏算安全)",
    near(trEquityMult({ s: 20000 }, (n) => trRowZone(n, "BTCUSDT", null, false, { s: null }), ref, "binance", "USDT", 1000, FX), 20)
    && near(trEquityMult({ unk: 3000, u1: 1000 }, zone, ref, "binance", "USDT", 1000, FX), 4));
  ok("加密所:台股(TWD)與台指期口數列不算;兩邊都有匯率才換算(1,000 BUSD ÷ 2 = 500 USD)", near(trEquityMult({ u1: 500, tw: 3200, lot: 2 }, zone, ref, "binance", "USDT", 1000, FX), 0.5)
    && near(trEquityMult({ bu: 1000 }, zone, ref, "okx", "USD", 1000, FX), 0.5) && near(trEquityMult({ c1: 700 }, zone, ref, "paper", "USDT", 1000, null), 0.7));
  ok("台灣券商:只算口數列名目 TWD ÷ TWD 淨值(USDT 列不算);缺報價 = null;帳戶幣不是 TWD = null",
    near(trEquityMult({ lot: 2, u1: 500 }, zone, ref, "capital", "TWD", 1000, FX), 0.2) && near(trEquityMult({ lot: 3 }, zone, ref, "president", "TWD", 100, FX), 3)
    && trEquityMult({ lot: 2 }, zone, () => null, "capital", "TWD", 1000, FX) === null && trEquityMult({ lot: 2 }, zone, ref, "capital", "USDT", 1000, FX) === null);
  ok("永豐期貨(旗標開)同台灣券商:口數列名目 TWD ÷ TWD 淨值(11-23 實測沒有倍數);判斷走 trTwBroker 不寫死",
    near(trEquityMult({ lot: 3, u1: 500 }, zone, ref, "sinopac", "TWD", 100, FX), 3) && /const tw = trTwBroker\(venueId\);/.test(src.slice(src.indexOf("function trEquityMult("), src.indexOf("function trEquityMult(") + 400)));
  ok("沒綁 / 帳戶幣未知 / 加密帳戶讀成 TWD = null", trEquityMult({ u1: 500 }, zone, ref, null, "USDT", 1000, FX) === null && trEquityMult({ u1: 500 }, zone, ref, "binance", null, 1000, FX) === null
    && trEquityMult({ u1: 500 }, zone, ref, "binance", "TWD", 1000, FX) === null);
  // 實機 integ2 10-18:模擬交易 100,000 USDT、台股 Type C 1,000,000 TWD 寫成「淨值 0.00×」——TWD 列整列被跳過、0 ÷ 淨值
  ok("模擬交易會下台股(paperTw):台股列換帳戶幣算進去(1,000,000 ÷ 32 ÷ 100,000 ≈ 0.31);缺 TWD 匯率 = null;機器不會下台股時照舊不算",
    near(trEquityMult({ tw: 1000000 }, zone, ref, "paper", "USDT", 100000, FX, true), 0.3125) && trEquityMult({ tw: 1000000 }, zone, ref, "paper", "USDT", 100000, { USD: 1, USDT: 1 }, true) === null
    && near(trEquityMult({ tw: 1000000, u1: 10000 }, zone, ref, "paper", "USDT", 100000, FX, false), 0.1));
  ok("一列都沒算進去(加密所只掛台股、模擬交易不下台股)= null,不寫 0.00×", trEquityMult({ tw: 1000000 }, zone, ref, "binance", "USDT", 100000, FX, true) === null
    && trEquityMult({ tw: 1000000 }, zone, ref, "paper", "USDT", 100000, FX, false) === null && near(trEquityMult({ u1: 0 }, zone, ref, "binance", "USDT", 1000, FX), 0)); }
ok("§3.3 台指期目標口數取整 = 機器對帳器 sign(x)·floor(|x|+0.5):0.5 → 1、−0.5 → −1(Math.round 會給 −0)、1.49 → 1、−2.5 → −3",
  trRoundLots(0.5) === 1 && trRoundLots(-0.5) === -1 && trRoundLots(1.49) === 1 && trRoundLots(-2.5) === -3 && trRoundLots(2.5) === 3 && Object.is(trRoundLots(0) + 0, 0) && trRoundLots(-0.4) === 0);
ok("§9.1 交不交易:加密所不交易台股與台指期;台灣券商只交易台指期;認不得的交易所(null)一律當有交易",
  trTradesSym("crypto", "BTCUSDT") && !trTradesSym("crypto", "2330") && !trTradesSym("crypto", "TXF") && trTradesSym("tw", "TXF") && !trTradesSym("tw", "2330") && !trTradesSym("tw", "BTCUSDT")
  && trTradesSym(null, "TXF") && trTradesSym(null, "2330") && trTradesSym("crypto", "ETHUSDT@spot"));
ok("§9.2 部位表一個標的的區:台指期口數、台股 TWD、貢獻策略的 quote_ccy 全同才用,不同或沒有就退尾碼",
  trSymZone("TXF", ["TWD"]) === TR_ZONE_LOTS && trSymZone("2330@spot", ["USDT"]) === "TWD" && trSymZone("BTCUSDT", ["USDC"]) === "USDC" && trSymZone("BTCUSDT", ["USDC", "USDT"]) === "USDT"
  && trSymZone("SOLUSDC", [null]) === "USDC" && trSymZone("BTCUSD", []) === TR_ZONE_UNKNOWN);
ok("§9.2 沒有尾碼的美股代號(AMZN):quote_ccy 是 null 時,貢獻策略全是 us_stock 才退 USD;有 mixed／沒有市場就照舊未定;quote_ccy 有值照用",
  trSymZone("AMZN", [null], ["us_stock"]) === "USD" && trSymZone("AMZN", [null, null], ["us_stock", "us_stock"]) === "USD"
  && trSymZone("AMZN", [null, null], ["us_stock", "mixed"]) === TR_ZONE_UNKNOWN && trSymZone("AMZN", [null], [null]) === TR_ZONE_UNKNOWN
  && trSymZone("AMZN", [null]) === TR_ZONE_UNKNOWN && trSymZone("AMZN", [], []) === TR_ZONE_UNKNOWN && trSymZone("AMZN", ["USDT"], ["us_stock"]) === "USDT"
  && trSymZone("AMZNUSDT", [null], ["us_stock"]) === "USDT");
// 0.1.25 Windows 實測:台股、台指期的市場小標寫成 Perp／合約(runtime 對沒宣告 MARKET 的策略一律回 swap)
{ const K = (sym, spot, fut) => trMktKey(sym, spot, fut);
  ok("市場小標:台指期家族與券商合約代碼 = 期貨(就算 market 寫 swap)",
    ["TXF", "MXF", "TMF", "TXFR1", "TXFJ6", "mxfj6", "TM2610", "MTX2608", "TX2608"].every((x) => K(x, false) === "tr.mkt.fut") && K("BTCUSDT", false, true) === "tr.mkt.fut");
  ok("市場小標:台股代號 = 現貨(swap、@spot、.TW／.TWO、ETF 字尾都一樣)",
    ["2330", "2330.TW", "6488.TWO", "00631L", "1438@spot", "2330.tw"].every((x) => K(x, false) === "tr.mkt.spot"));
  ok("市場小標:加密照舊(@spot 或 market spot = 現貨,其餘合約);TX／TM 開頭的幣不當台指期",
    K("BTCUSDT", false) === "tr.mkt.swap" && K("BTCUSDT@spot", false) === "tr.mkt.spot" && K("ETHUSDT", true) === "tr.mkt.spot"
    && K("TXUSDT", false) === "tr.mkt.swap" && K("TMFUSDT", false) === "tr.mkt.swap" && K("1000PEPEUSDT", false) === "tr.mkt.swap");
  ok("市場小標:三處(金額表、部位表、下單紀錄)都走 trMktKey,不再只看 @spot 結尾",
    (src.match(/t\(trMktKey\(/g) || []).length === 3 && !/\/@spot\$\/\.test\(sym\) \? t\("tr\.mkt\.spot"\) : t\("tr\.mkt\.swap"\)/.test(src)
    && !/market === "spot" \? t\("tr\.mkt\.spot"\) : t\("tr\.mkt\.swap"\)/.test(src)); }
ok("dirty:改回原值不算改過", trDirty(names, stored, { b: 300 }) === false && trDirty(names, stored, { b: 301 }) === true && trDirty(names, stored, { a: 0 }) === false);

const states = { s1: { symbol: "BTC-USDT", position: 1 }, s2: { symbol: "BTCUSDT", position: -0.5 }, s3: { symbol: "ETHUSDT", position: -1, market: "spot" }, s4: { position: 1 } };
ok("目標部位:同標的加總(dash 正規化)、現貨負值壓 0、沒 symbol 的跳過", J(trClientTargets({ s1: 1000, s2: 400, s3: 100, s4: 9 }, states)) === J({ BTCUSDT: 800, "ETHUSDT@spot": 0 }));
// 0.1.27 模擬交易的台股(回報 can_paper_twstock):同網頁 pfClientTargets 與 lib/portfolio.aggregate_portfolio——一律 @spot、每支的空頭先壓 0 再加總
{ const tw = { long: { symbol: "2330", position: 1 }, short: { symbol: "2330", position: -1 }, c: { weights: { "2454": 0.5, "2317": -0.5, BTCUSDT: -0.5 }, market: "swap" }, btc: { symbol: "BTCUSDT", position: -1 } };
  const amt = { long: 30000, short: 50000, c: 10000, btc: 1000 };
  globalThis.PAPER = "paper"; let vid = "paper", okTw = true;
  globalThis.trReport = () => ({ venues: { [vid]: { credentials: true, pair: true, order: true, account: true } } }); globalThis.trPaperTwOk = () => okTw;
  const on = trClientTargets(amt, tw);
  vid = "binance"; const crypto = trClientTargets(amt, tw);
  vid = "paper"; okTw = false; const old = trClientTargets(amt, tw);
  // 稽核 web-integ B3:標的格與「持有：」(trTypeC)同一條——MARKET=swap 的台股投資組合路由到模擬交易,負權重壓 0
  okTw = true; const tcPaper = trTypeC(tw.c, "c"), tcNoName = trTypeC(tw.c);
  vid = "binance"; const tcBn = trTypeC(tw.c, "c"); vid = "paper";
  ok("trTypeC:模擬交易的台股負權重壓 0(不算持有);加密的負權重照舊算空頭;別家交易所、沒給策略名照舊",
    J(tcPaper) === J({ n: 2, long: 0.5, short: 0.5, keys: ["2317", "2454", "BTCUSDT"], held: ["2454", "BTCUSDT"], clamped: "paper" }) && !("clamped" in tcBn)
    && tcBn.n === 3 && tcBn.short === 1 && tcNoName.n === 3
    && (src.match(/tc = trTypeC\(st, n\)/g) || []).length === 3 && !/trTypeC\(st\)/.test(src));
  delete globalThis.trReport; delete globalThis.trPaperTwOk; delete globalThis.PAPER;
  const SJ = (o) => J(Object.keys(o).sort().map((k) => [k, o[k]]));
  ok("模擬交易台股:一多 30,000 一空 50,000 → 2330@spot 30,000(空頭不抵多單);投資組合的台股負權重壓 0、加密照舊可空;別家交易所或舊 lib 照舊加總",
    SJ(on) === SJ({ "2330@spot": 30000, "2454@spot": 5000, BTCUSDT: -6000 })
    && SJ(crypto) === SJ({ 2330: -20000, 2454: 5000, 2317: -5000, BTCUSDT: -6000 }) && SJ(old) === SJ(crypto)); }
{ const pr = trTypeC({ weights: { BTCUSDT: 0.5, ETHUSDT: -0.3, SOLUSDT: 0 }, market: "swap" });
  ok("units §8.2/§8.3 投資組合那一列:檔數只數持有的(w' ≠ 0,universe 裡的 0 權重不算);多、空各自加總", pr && pr.n === 2 && Math.abs(pr.long - 0.5) < 1e-9 && Math.abs(pr.short - 0.3) < 1e-9 && J(pr.keys) === J(["BTCUSDT", "ETHUSDT", "SOLUSDT"]));
  ok("…現貨的負權重壓 0(同 trClientTargets)、壞權重當 0、都不算持有;單一標的策略回 null", J(trTypeC({ weights: { A: -0.5, B: 0.5, C: "x" }, market: "spot" })) === J({ n: 1, long: 0.5, short: 0, keys: ["A", "B", "C"], held: ["B"], clamped: "spot" })
    && trTypeC({ symbol: "BTCUSDT", position: 1 }) === null && trTypeC(null) === null && trTypeC({ weights: [0.5] }) === null);
  // 0.1.26 用戶回報:權重全 0 的 Type C(GOOGL 順勢＋AMZN 逆勢)回報的 weights 是 {},標的寫「0 檔」、分到「幣別未定」。
  // runtime 另帶 universe(含 0 權重):keys 用它,n 照舊只數持有的;舊 runtime 沒這欄 = 現行行為
  { const flat = { weights: {}, universe: ["GOOGLUSDT", "AMZNUSDT"], market: "swap" }, f = trTypeC(flat);
    ok("0.1.26 空手的投資組合:n = 0、keys = universe 全部成分、訊號 ×0、分區照成分推 USDT(quote_ccy null 也一樣)", f && f.n === 0 && J(f.keys) === J(["GOOGLUSDT", "AMZNUSDT"])
      && trSignalText(undefined, f) === "×0" && trRowZone("g", null, f, true, { g: null }) === "USDT" && trRowZone("g", null, f, true, null) === "USDT");
    const part = trTypeC({ weights: { BTCUSDT: 0.5 }, universe: ["BTCUSDT", "ETHUSDT", "ETHUSDT", 3, ""], market: "swap" });
    ok("…部分持有:n 只數持有的、keys = weights ∪ universe(去重、壞元素丟掉),多空加總不受 universe 影響", part.n === 1 && J(part.keys) === J(["BTCUSDT", "ETHUSDT"]) && part.long === 0.5 && part.short === 0);
    const old = trTypeC({ weights: {}, market: "swap" });
    ok("…舊 runtime(沒有 universe):照現行行為,keys 空、分區未定;universe 不是陣列當沒有", old && old.n === 0 && J(old.keys) === "[]" && trRowZone("g", null, old, true, { g: null }) === TR_ZONE_UNKNOWN
      && J(trTypeC({ weights: {}, universe: "GOOGLUSDT", market: "swap" }).keys) === "[]");
    ok("…keys 空時退回清單的標的推幣別(同還沒算過權重)", trRowZone("g", "GOOGLUSDT,AMZNUSDT", old, true, null) === "USDT");
    // Wei 10-16:標的格直接列代號(去計價尾碼),超過 3 檔寫「前 3 檔 等 N 檔」。實機 10-18(283／30／112 檔):有持股數持股,空手數 UNIVERSE
    const tf = (k, v) => k + (v ? JSON.stringify(v) : "");
    const L = (st, u) => trTypeCLabel(trTypeC(st), tf, undefined, u);
    const big = { weights: { TSLAUSDT: 0.3 }, universe: ["GOOGLUSDT", "AMZNUSDT", "TSLAUSDT", "NVDAUSDT", "BTCUSDC"], market: "swap" };
    ok("…空手:列成分代號、去掉 USDT 尾碼,hover「成分(目前空手)」", J(L(flat)) === J({ text: "GOOGL" + "ak.sep" + "AMZN", tip: "tr.typecMembersFlat" + J({ list: "GOOGL" + "ak.sep" + "AMZN" }) }));
    ok("…有持股:只列持有的、數字是持股數(不是回報成分的檔數),hover「持有：」", J(L(big)) === J({ text: "TSLA", tip: "tr.typecHeld" + J({ list: "TSLA" }) })
      && L({ weights: { GOOGLUSDT: 0.5 }, universe: ["GOOGLUSDT", "AMZNUSDT"], market: "swap" }).text === "GOOGL" && trShortSym("ETHUSDT@spot") === "ETH" && trShortSym("USDT") === "USDT");
    { const U = Array.from({ length: 283 }, (_, i) => String(1101 + i)), held = {}; U.slice(10, 40).forEach((k) => { held[k] = 1 / 30; });
      const w112 = Object.assign({}, held); U.slice(100, 182).forEach((k) => { w112[k] = 0; });
      const fresh = trTypeCLabel({ n: 0, long: 0, short: 0, keys: U.slice() }, tf, undefined, U), saved = L({ weights: held, universe: Object.keys(held), market: "spot" }, U), rebound = L({ weights: held, universe: Object.keys(w112), market: "spot" }, U);
      const flatU = L({ weights: {}, universe: Object.keys(w112), market: "spot" }, U), flatNoU = L({ weights: {}, universe: Object.keys(w112), market: "spot" }, []);
      ok("…實機 283／30／112:還沒跑 = UNIVERSE 283;持有 30 檔時存檔後與重綁後(回報成分 112)都是 30;空手回到 UNIVERSE 283,讀不到 UNIVERSE 才退回回報的 112",
        /"n":283/.test(fresh.text) && /"n":30,/.test(saved.text) && rebound.text === saved.text && /"n":283/.test(flatU.text) && /"n":112/.test(flatNoU.text), J([fresh.text, saved.text, rebound.text, flatU.text, flatNoU.text])); }
    // Wei 0.1.26:台股成分寫名字(nameOf = trTwName,查不到退代號),hover 寫「名字（代號）」;加密照舊
    { const NM = { 1303: "南亞", 2603: "長榮", 2801: "彰銀" }, nameOf = (k) => NM[k] || "";
      const tw = { weights: { 1303: 0.01, 2603: 0.01 }, universe: ["1303", "2603", "2801", "9999", "2330"], market: "spot" }, twFlat = { weights: {}, universe: tw.universe, market: "spot" };
      const LN = trTypeCLabel(trTypeC(twFlat), tf, nameOf), pair = (n, c) => "tr.twNameCode" + J({ name: n, code: c });
      ok("…台股成分寫名字、查不到的退回代號;hover 台股寫「名字（代號）」、查不到的只寫代號", LN.text === "tr.typecSymsMore" + J({ list: ["南亞", "長榮", "彰銀"].join("ak.sep"), n: 5, k: 2 })
        && LN.tip === "tr.typecMembersFlat" + J({ list: [pair("南亞", "1303"), pair("長榮", "2603"), pair("彰銀", "2801"), "9999", "2330"].join("ak.sep") })
        && trTypeCLabel(trTypeC(tw), tf, nameOf).text === ["南亞", "長榮"].join("ak.sep"));
      ok("…加密成分不查名字:同一個 nameOf 下照舊寫 BTC、ETH;沒給 nameOf 也照舊寫代號", J(trTypeCLabel(trTypeC({ weights: { BTCUSDT: 0.5, ETHUSDT: 0.5 }, market: "swap" }), tf, nameOf)) === J({ text: "BTC" + "ak.sep" + "ETH", tip: "tr.typecHeld" + J({ list: "BTC" + "ak.sep" + "ETH" }) })
        && trTypeCLabel(trTypeC(twFlat), tf).text === "tr.typecSymsMore" + J({ list: ["1303", "2603", "2801"].join("ak.sep"), n: 5, k: 2 }));
      const STR = (() => { const raw = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"); return (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")"); })();
      ok("…「等 N 檔」「and N more」數字兩邊是不間斷空格(檔／more 不會單獨掉到下一行);名字（代號）兩語都有", STR.zh["tr.typecSymsMore"] === "{list} 等\u00a0{n}\u00a0檔" && STR.en["tr.typecSymsMore"] === "{list} and\u00a0{k}\u00a0more"
        && STR.zh["tr.twNameCode"] === "{name}（{code}）" && STR.en["tr.twNameCode"] === "{name} ({code})"); }
    ok("…舊 runtime 的空手列(keys 空)照舊寫 0 檔、不掛 hover;金額表那一格用 trTypeCLabel", J(L({ weights: {}, market: "swap" })) === J({ text: "tr.nSyms" + J({ n: 0 }), tip: "" })
      && /const tcl = isC && \(tc \|\| draftTc\) \? trTypeCLabel\(tc \|\| draftTc, t, trTwName, x\.universe\) : null;/.test(src) && /const symTip = isC && !tcl \? t\("tr\.typecPending"\) : tcl \? tcl\.tip : "";/.test(src)
      && /universe: x\.remote \? \[\] : trUniverse\(d && d\.code\)/.test(src)); }
  ok("§8.3 上下兩表同一個篩選:0 權重的成分不進部位表(trContribs / trClientTargets)", !("SOLUSDT" in trContribs({ c: 1000 }, { c: { weights: { BTCUSDT: 0.5, SOLUSDT: 0 }, market: "swap" } }))
    && !("SOLUSDT" in trClientTargets({ c: 1000 }, { c: { weights: { BTCUSDT: 0.5, SOLUSDT: 0 }, market: "swap" } }))); }
// 台指期換執行合約(txf-contract-switch §2):生效合約 = config.contracts[name](合法家族代號、策略 SYMBOL 也是台指期家族),否則照 SYMBOL;
// 目標與拆解的 key 要是生效合約(= last_reconcile.target 的 key),每點價值跟著生效合約
{ const ST = { a: { symbol: "TXF", position: 1 }, b: { symbol: "TXF", position: -1 }, c: { symbol: "BTCUSDT", position: 1 }, r: { symbol: "TXFR1", position: 1 } };
  const AM = { a: 20, b: 1, c: 100, r: 4 }, CT = { a: "TMF", c: "TMF", r: "MXF", b: "txf" };
  ok("生效合約:override 合法才換、非台指期策略與壞值照 SYMBOL、R1 寫法也算家族", trEffSym("a", "TXF", CT) === "TMF" && trEffSym("c", "BTCUSDT", CT) === "BTCUSDT"
    && trEffSym("b", "TXF", CT) === "TXF" && trEffSym("r", "TXFR1", CT) === "MXF" && trEffSym("a", "TXF", null) === "TXF" && trEffSym("a", "TXF", undefined) === "TXF"
    && trEffSym("toString", "TXF", {}) === "TXF" && trEffSym("a", "TXF", { a: "XXX" }) === "TXF");
  ok("目標部位:override 的策略落在生效合約、同 SYMBOL 沒換的留在原合約;不帶 contracts 跟以前一樣",
    J(trClientTargets(AM, ST, CT)) === J({ TMF: 20, TXF: -1, BTCUSDT: 100, MXF: 4 }) && J(trClientTargets(AM, ST)) === J({ TXF: 19, BTCUSDT: 100, TXFR1: 4 }));
  const CB = trContribs(AM, ST, CT);
  ok("拆解:同一套 key(TMF 只有 a、TXF 只有 b)", J(Object.keys(CB).sort()) === J(["BTCUSDT", "MXF", "TMF", "TXF"]) && CB.TMF.length === 1 && CB.TMF[0].name === "a" && CB.TXF[0].name === "b");
  ok("每點價值跟著生效合約:20 微台 = 1 大台的名目", trTxfRefMoney(trTxfSpec(trEffSym("a", "TXF", CT)), 20, 20000) === trTxfRefMoney(trTxfSpec("TXF"), 1, 20000));
  ok("畫面接線:金額列、口數判定、部位表目標與拆解都讀主機的 config.contracts,簽章含它",
    /function trContracts\(\) \{ const c = \(\(trReport\(\) \|\| \{\}\)\.config \|\| \{\}\)\.contracts;/.test(src)
    && /return s \? trTxfSpec\(s\) : trTxfSpec\(trEffSym\(n, st\.symbol \|\| x\.symbol, trContracts\(\)\)\); \}/.test(src)   // 雲端待對上時讀送出的那一份(稽核 P0-1)
    && /const sym = trEffSym\(n, st\.symbol \|\| x\.symbol, trContracts\(\)\), market/.test(src)
    && /trClientTargets\(stored, st2, trContracts\(\)\)/.test(src) && /trContribs\(stored, st2, trContracts\(\)\)/.test(src)
    && /trFxView\(\),[^\n]*\n\s*trContracts\(\), TR\.ct, r\.can_switch_contract/.test(src)
    // 0.1.24 有合約下拉了:存檔照 trCtSteps 送(只有機器回報 can_switch_contract 且合約真的變了才帶 contracts);選擇策略那一條仍只帶 amounts
    && /const steps = trCtSteps\(sending, stored, ctAll, /.test(src) && /res = cloud \? await trSend\(S, "amounts", step, null, undefined, owner\) : await S\.api\.tradeSend\("amounts", Object\.assign\(\{\}, step, more\)\);/.test(src)
    && /if \(\(trReport\(\) \|\| \{\}\)\.can_switch_contract !== true\) return null;/.test(src)); }
ok("部位正負號", trSigned({ side: "long", size: 5 }) === 5 && trSigned({ side: "sell", size: 5 }) === -5 && trSigned({}) === 0 && trSigned(null) === 0);
ok("門檻側:|實際|>|目標| 走減倉側", J(trGateSide({ entry_usd: 84, reduce_usd: 42 }, 100, 300)) === J({ usd: 42, reduce: true, close: false, band: false }) && J(trGateSide({ entry_usd: 84, reduce_usd: 42 }, 300, 100)) === J({ usd: 84, reduce: false, close: false, band: false }));
// 全平 / 翻向只過平坦地板 close_usd(跟 web 的 pfGateSide 同一條規則;web tests/check_pf_gate_side.js 的格)
{ const G = { entry_usd: 84, reduce_usd: 42, close_usd: 10 }, u = (g, t, a) => trGateSide(g, t, a);
  ok("全平(多、空)用 min(該側, close_usd)", J(u(G, 0, 300)) === J({ usd: 10, reduce: true, close: true, band: false }) && J(u(G, 0, -300)) === J({ usd: 10, reduce: true, close: true, band: false }));
  ok("翻向兩種大小都用 min:目標較小走減倉側、目標較大走進場側", J(u(G, -100, 300)) === J({ usd: 10, reduce: true, close: true, band: false }) && J(u(G, -500, 300)) === J({ usd: 10, reduce: false, close: true, band: false }));
  ok("部分減倉、同向加倉、act=0 進場:不用 close_usd", J(u(G, 100, 300)) === J({ usd: 42, reduce: true, close: false, band: false }) && J(u(G, 300, 100)) === J({ usd: 84, reduce: false, close: false, band: false }) && J(u(G, 300, 0)) === J({ usd: 84, reduce: false, close: false, band: false }));
  ok("close_usd 缺席 / null / NaN / 0 / 負 / 字串 / Infinity → 退回該側(不可算出 NaN 或 0 把每列都畫成會成交)", [undefined, null, NaN, 0, -5, "10", Infinity].every((cu) => J(u({ entry_usd: 84, reduce_usd: 42, close_usd: cu }, 0, 300)) === J({ usd: 42, reduce: true, close: false, band: false })));
  ok("close_usd 比該側大 → 取該側", J(u({ entry_usd: 84, reduce_usd: 5, close_usd: 10 }, 0, 300)) === J({ usd: 5, reduce: true, close: false, band: false }));
  // 0.1.24 A 案:門檻說明改成灰色差額格的 tooltip;被平坦的 10 擋住的全平/翻向不講半口,用通用那句
  ok("灰色差額的 tooltip(同網頁 6ae71405):「這輪不下單:」接在原因前;減倉／全平／翻向被平坦的 10 擋住時沒有要解釋的、不掛 tooltip",
    /gs && !\(\(gs\.reduce \|\| gs\.close\) && gs\.usd <= 10\) \? \(gs\.band \? t\("tr\.gateFootBand"/.test(src) && /\) : null;\n\s*if \(why\) dc\.title = closed \|\| gated \|\| awaiting \|\| hold \? why : t\("tr\.gateFootLead"\) \+ why;/.test(src) && !/po\.gateTip/.test(src)); }
// 漂移容忍帶(稽核 B1;lib/portfolio.compute_diff:同向且兩邊都有倉時 applied = max(該側, band_usd),快照 gates 多 band_usd、usd 已含它;
// web 的 pfGateSide 同一條規則):帶內的差額只是 mark 在動,不畫成會下單、也不讓 trLiveOrderErr 把舊拒單當仍欠著
{ const G = { entry_usd: 84, reduce_usd: 42, close_usd: 10, band_usd: 500, usd: 500 }, u = (g, t, a) => trGateSide(g, t, a);
  ok("同向、兩邊都有倉:門檻 = max(該側, band_usd)——加倉側與減倉側都是;空單同向也算", J(u(G, 10000, 9900)) === J({ usd: 500, reduce: false, close: false, band: true })
    && J(u(G, 9900, 10000)) === J({ usd: 500, reduce: true, close: false, band: true }) && J(u(G, -10000, -9900)) === J({ usd: 500, reduce: false, close: false, band: true }));
  ok("band_usd 比該側小 → 取該側(max),不標 band", J(u({ ...G, band_usd: 20 }, 9900, 10000)) === J({ usd: 42, reduce: true, close: false, band: false }));
  ok("act=0 進場、全平、翻向:不看帶(lib 那邊 <= 0 那支與帶互斥)", J(u(G, 10000, 0)) === J({ usd: 84, reduce: false, close: false, band: false })
    && J(u(G, 0, 10000)) === J({ usd: 10, reduce: true, close: true, band: false }) && J(u(G, -10000, 9900)) === J({ usd: 10, reduce: false, close: true, band: false }) && J(u(G, -100, 300)) === J({ usd: 10, reduce: true, close: true, band: false }));
  ok("band_usd 缺席 / null / NaN / 0 / 負 / 字串 / Infinity → 舊行為(該側)", [undefined, null, NaN, 0, -5, "500", Infinity].every((bu) => J(u({ entry_usd: 84, reduce_usd: 42, close_usd: 10, band_usd: bu }, 10000, 9900)) === J({ usd: 84, reduce: false, close: false, band: false })));
  ok("灰色差額的 tooltip:帶內的列講「在容忍帶內」(usd 是帶不是半口,不能套「超出不到半口」)", /\(gs\.band \? t\("tr\.gateFootBand", \{ sym: short, m: trFmt\(gs\.usd\) \}\) : gs\.reduce \? t\("tr\.gateFootReduce"/.test(src)); }
// ── 設計 v4(自動下單頁 polish)──
ok("金額錯誤分兩種:不是數字 = bad、是數字但超過上限 = big;看得懂 = null(空白 = 0;打到一半的「100,00」算 bad,但只在 blur 才會問)", trAmountError("1,500.50") === null && trAmountError("0") === null && trAmountError("abc") === "bad" && trAmountError("100,00") === "bad" && trAmountError("") === null
  && trAmountError("-5") === "bad" && trAmountError("1e9") === "bad" && trAmountError("2000000000") === "big" && trAmountError("2,000,000,000.5") === "big" && trAmountError("$ 1000000001") === "big" && trAmountError(null) === null);
ok("spec-0.1.13 #5 / #13:模擬帳戶的 10 倍上限退役——沒有 TR_PAPER_MAX_LEV / trLevCheck / levBlock / levStillOver / levOverShort,倍數不上 .over;確認框不再因倍數停用;舊 lib 拒單 tr.err.paperLev 的解析留著",
  !/TR_PAPER_MAX_LEV|trLevCheck|tr\.levBlock|tr\.levStillOver|tr\.levOverShort/.test(src) && !/"n over"/.test(src) && /\n  blocked = badStored\.length > 0 \|\| paperTw\.length > 0;/.test(src) && /kind: "paperLev"/.test(src)
  && !/"tr\.levBlock"|"tr\.levStillOver"|"tr\.levOverShort"/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8")));
ok("拒單原文解析:模擬槓桿上限、淨值歸零;其他原文 / 怪輸入回 null(退回原句)", J(trOrderErrParse("order rejected: gross notional 120000.5 exceeds 10× paper equity 9945.2")) === J({ kind: "paperLev", gross: 120000.5, x: "10", cap: 99452 })
  && J(trOrderErrParse("paper account equity would be <= 0 after this fill")) === J({ kind: "paperBroke" }) && trOrderErrParse("Insufficient margin") === null && trOrderErrParse(null) === null && trOrderErrParse({}) === null);
ok("lib 的錯誤 token:[okx_account_mode] / [gateio_price_deviated] 認得出來(下單失敗與帳戶讀取兩條路共用 trErrToken);沒 token 的照舊",
  trErrToken("OKX 帳戶模式不支援合約：到 OKX 設定 → 帳戶模式 [okx_account_mode] (OKX 51010: x | /api/v5/trade/order)") === "okx_account_mode"
  && J(trOrderErrParse("Gate.io 盤口偏離標記價太遠 [gateio_price_deviated] (Gate.io MARKET_PRICE_TOO_DEVIATED: x | /futures)")) === J({ kind: "gateio_price_deviated" })
  && J(trOrderErrParse("AccountModeError: ... [okx_account_mode] ...")) === J({ kind: "okx_account_mode" })
  && trErrToken("okx_account_mode without brackets") === null && trErrToken("[other_token]") === null && trErrToken(null) === null);
{ const f = src.slice(src.indexOf("function trOrderErrText("), src.indexOf("\n}\n", src.indexOf("function trOrderErrText(")));
  ok("拒單那一句:兩個 token 各有在地化的句子(表底紅字、灰字「上次」、總覽事件列都走 trOrderErrText)",
    /p\.kind === "okx_account_mode"\) return t\("tr\.err\.okxMode", \{ sym \}\)/.test(f) && /p\.kind === "gateio_price_deviated"\) return t\("tr\.err\.gateDeviated", \{ sym \}\)/.test(f));
  ok("帳戶讀取失敗(設定分頁)帶 [okx_account_mode]:講怎麼改,不出 cx.fail 的原文", /else if \(trErrToken\(ae\.msg\) === "okx_account_mode"\) sub\.appendChild\(errLine\(t\("cx\.err\.okxMode"\)\)\);\n\s*\/\/[^\n]*\n\s*else if \(id === "sinopac"\) sub\.appendChild\(errLine\(t\(spAcctErrKey\(ae\.msg, ro\)\)\)\);\n\s*\/\/[^\n]*\n\s*else if \(\(id === "president" \|\| id === CAPITAL\) && TR_TW_DOWN_RE\.test\(ae\.msg\)\) [^\n]*\n\s*\/\/[^\n]*\n\s*else sub\.appendChild\(errLine\(ae\.stage === "—" \? ae\.msg\.slice\(0, 200\) : t\("cx\.fail"/.test(src)); }
ok("dead 分兩種:監督者被叫去跑(wanted:true)= 異常;沒有 wanted / 舊狀態檔 / 雲端沒有 daemon 區塊 = 你還沒按啟動", trDeadKind({ daemon: { reconciler: { wanted: true, running: false } } }) === "died" && trDeadKind({ daemon: { reconciler: { wanted: false } } }) === "off"
  && trDeadKind({ daemon: { reconciler: {} } }) === "off" && trDeadKind({ daemon: {} }) === "off" && trDeadKind({}) === "off" && trDeadKind(null) === "off" && trDeadKind({ daemon: { reconciler: { wanted: "true" } } }) === "off");
{ const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"), html = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8"), appSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
  ok("輸入途中不報錯:input 事件裡沒有標紅(只有「已經紅、現在看得懂」才消紅);blur 與 Enter 才驗,Enter 不送出", (() => { const i = src.indexOf('inp.addEventListener("input"'), j = src.indexOf('const settle = ', i), body = src.slice(i, j).replace(/\/\/.*$/gm, "");
    return i > 0 && j > i && !/markBad\((?!null\))/.test(body) && /if \(v != null && TR\.bad\[n\]\) markBad\(null\);/.test(body) && /bar\.hidden = false;/.test(body)
      && /const settle = \(\) => \{ let why = \(txf \? trLotsError\(inp\.value\) : trAmountError\(inp\.value\)\) \|\| \(twdRow && [^;]+\);[\s\S]{0,400}?markBad\(why\);/.test(src) && /if \(e\.key === "Enter" && !e\.isComposing\) \{ e\.preventDefault\(\); settle\(\); \}/.test(src); })());
// 過期的拒單紅字不可以留在表底(Wei 在 Electron 44 實機看到:22:26 的「部位要到 110,000」掛在寫著 20,000 的表下面)。
// 機器端 lib/portfolio._record_order_error 只 append、留最後 5 筆,從來不清 → 規則在 renderer:只顯示**標的還欠著一張單**的那一筆
{ const E = (sym, err) => ({ ts: "2026-09-21T14:26:00", symbol: sym, error: err });
  const P = (...k) => new Set(k);
  // 0.1.24(設計稽核必改 1,同網頁 pfLiveOrderErrs):每個還欠著單的標的各掛它最新的一筆,回 Map(列 key → 那一筆)
  const L = (errs, pend, ctx) => trLiveOrderErrs(errs, pend, ctx), G = (m, k) => (m.get(k) || {}).error || null;
  ok("那筆失敗還欠著(標的仍有可下單差額)→ 照樣掛出來", G(L([E("BTCUSDT", "boom")], P("BTCUSDT")), "BTCUSDT") === "boom");
  ok("用戶把金額改小 / 後來補成交,差額已在門檻內 → 那筆失敗是歷史,不掛(這就是 Wei 撞到的那一個)", L([E("BTCUSDT", "boom")], P("ETHUSDT")).size === 0 && L([E("BTCUSDT", "boom")], P()).size === 0);
  ok("最新那筆已解決、較舊那筆還欠著 → 掛還欠著的那一筆(不是無腦取最後一筆)", G(L([E("ETHUSDT", "old"), E("BTCUSDT", "new")], P("ETHUSDT")), "ETHUSDT") === "old" && L([E("ETHUSDT", "old"), E("BTCUSDT", "new")], P("ETHUSDT")).size === 1);
  ok("兩檔同時被拒、兩檔都還欠著 → 兩列各掛自己那一筆(稽核必改 1:以前只看得到一個)", (() => { const m = L([E("ETHUSDT", "e"), E("BTCUSDT", "b")], P("ETHUSDT", "BTCUSDT")); return m.size === 2 && G(m, "ETHUSDT") === "e" && G(m, "BTCUSDT") === "b"; })());
  ok("同一檔兩筆 → 取比較新的那一筆", G(L([{ ts: "2026-09-21T14:20:00", symbol: "BTCUSDT", error: "old" }, { ts: "2026-09-21T14:26:00", symbol: "BTCUSDT", error: "new" }], P("BTCUSDT")), "BTCUSDT") === "new");
  ok("標的寫法不一致(小寫、帶 - 、@spot)也對得起來", G(L([E("btc-usdt@spot", "s")], P("BTCUSDT@spot")), "BTCUSDT@spot") === "s" && L([E("BTCUSDT@spot", "s")], P("BTCUSDT")).size === 0);
  { // 重複被拒:機器只更新那一列的 last_at(lib/portfolio._record_order_error repeat),ts 停在第一次
    const F = (o) => Object.assign({ ts: "2026-12-22T10:20:00", symbol: "BTCUSDT", exchange: "okx", error: "f" }, o), O = (ts, ex = "okx") => ({ ts, symbol: "BTCUSDT", exchange: ex, legs: [{ executed_qty: 1 }] });
    const n = (errs, ...o) => L(errs, P("BTCUSDT"), { open: new Set(), running: true, orders: o }).size;
    ok("失敗、成交、再失敗(只動 last_at)→ 照掛;最後一次失敗之後才成交 → 收掉", n([F({ last_at: "2026-12-22T11:20:00", count: 4 })], O("2026-12-22T10:30:00")) === 1
      && n([F({ last_at: "2026-12-22T11:20:00", count: 4 })], O("2026-12-22T11:30:00")) === 0 && n([F()], O("2026-12-22T10:30:00")) === 0);
    ok("成交只清同一家的失敗:別家同標的成交不算;有一筆沒寫交易所、又不知道連著哪幾家就留著(其餘在 fixtures/order_err_fills.json)", n([F()], O("2026-12-22T10:30:00", "binance")) === 1 && n([F()], Object.assign(O("2026-12-22T10:30:00"), { exchange: null })) === 1 && n([F({ exchange: undefined })], O("2026-12-22T10:30:00", "binance")) === 1);
    ok("同一列有兩筆:掛最後一次失敗比較晚的那筆", G(L([F({ error: "again", last_at: "2026-12-22T11:20:00" }), F({ ts: "2026-12-22T10:50:00", error: "other" })], P("BTCUSDT")), "BTCUSDT") === "again");
    ok("台灣期貨整家沒平成(\"*\")也照最後一次失敗比", L([{ ts: "2026-12-22T10:20:00", last_at: "2026-12-22T11:20:00", symbol: "*", exchange: "capital", error: "close-all: flatten failed" }], P(), { open: new Set(["TMF"]), twOpen: true, running: false, orders: [{ ts: "2026-12-22T10:30:00", symbol: "TMF", exchange: "capital", legs: [{ executed_qty: 1 }] }] }).size === 1); }
  ok("壞輸入不拋:不是陣列 / 列裡不是物件 / 沒有 symbol", L(null, P("BTCUSDT")).size === 0 && L(undefined, P("BTCUSDT")).size === 0 && L([null, 5, "x"], P("BTCUSDT")).size === 0
    && L([E(undefined, "b")], P("BTCUSDT")).size === 0 && L([E("BTCUSDT", "b")], null).size === 0);
  { // 帳本那幾種(lib/portfolio、manager/flatten):整個帳戶的各佔一行放表底;另外兩種看帳戶上還有沒有部位,不看差額(同網頁 check_pf_order_err.js)
    const say = "讀不到下單紀錄，什麼單都先不送。要平倉，到交易所或券商 app 看過委託再平。", K = ["order_records_unread", "signal_gate_unread", "hand_close_broken", "close_book_unclear", "position_left_open"];
    const R = (kind, o) => ({ ts: "2026-12-23T01:00:00", symbol: /unclear|left/.test(kind) ? "BTCUSDT" : "*", exchange: "binance", kind, error: (kind === "close_book_unclear" ? "close-all: " : "") + say, ...o });
    const keys = (rows, o = {}, ...p) => [...L(rows, P(...p), { open: new Set(o.open || []), held: new Set(o.held || []), running: !!o.running, orders: [] }).keys()].sort().join();
    const reds = (live, o) => K.map((k) => (trBookRow(R(k, o), live).red ? 1 : 0)).join("");
    ok("帳本那五種:整個帳戶的沒有差額也掛,一種一行、一個帳戶一行;讀回來(released)就收掉", keys([R(K[0]), R(K[1]), R(K[0], { ts: "2026-12-23T03:00:00" })]) === "*order_records_unread|binance,*signal_gate_unread|binance"
      && keys([R(K[0], { exchange: "okx" }), R(K[0], { exchange: "okx", account: "okx__a2" })]) === "*order_records_unread|okx,*order_records_unread|okx__a2" && keys([R(K[0], { released: true })]) === "");
    { const C = ["settings_unread", "settings_unread_all"], reds2 = (o) => C.map((k) => (trBookRow(R(k, o), true).red ? 1 : 0)).join("");
      ok("…下單設定讀不到那兩種:同一格一列,照印機器的句子,平倉照送的那種不紅,模擬都不紅;讀回來就收掉", keys([R(C[0])]) === "*settings_unread|binance" && keys([R(C[1])]) === "*settings_unread_all|binance" && keys(C.map((k) => R(k, { released: true }))) === ""
        && C.every((k) => trBookRow(R(k)).line === say && trBookRow(R(k)).code === null) && reds2() === "01" && reds2({ exchange: "paper" }) === "00", [C.map((k) => keys([R(k)])), reds2()]); }
    ok("…自己平掉的紀錄壞了:帳本還有部位才掛;可能有部位沒平到:帳戶還有才掛,跟差額無關", keys([R(K[2])]) === "" && keys([R(K[2])], { open: ["ETHUSDT"] }) === "*hand_close_broken|binance" && keys([R(K[4])], { held: ["BTCUSDT"] }) === "BTCUSDT" && keys([R(K[4])], {}, "BTCUSDT") === "");
    ok("…平倉後帳本不確定:帳本是 0、帳戶還有就掛;下單中不掛;一般平倉失敗照舊只看帳本", keys([R(K[3])], { held: ["BTCUSDT"] }) === "BTCUSDT" && keys([R(K[3])], { held: ["BTCUSDT"], running: true }) === "" && keys([R(K[3])]) === "" && keys([E("BTCUSDT", "close-all: x")], { held: ["BTCUSDT"] }) === "");
    { const W = R(K[3], { symbol: "*", error: "close-all: 沒有平倉：讀不到下單設定，分不出哪些部位是 Blave 開的。到交易所或券商 app，平掉不是你開的部位。" }), one = "*close_book_unclear|binance", b = trBookRow(W);
      ok("…整個帳戶沒平成(讀不到下單設定):掛在表底,跟網頁一樣;照印機器的句子,標題是冒號前面", keys([W], { held: ["BTCUSDT"] }) === one && keys([W]) === one && b.head === "沒有平倉" && b.code === null && b.red === true && b.line === W.error.slice(11), [keys([W]), b]);
      // 只綁一個帳戶的機器寫那一家的名字,不寫 "*":台灣券商之後有成交也不收,模擬照掛但不紅
      const on = (x) => { const e = { ...W, exchange: x }; return [[...L([e], P(), { open: new Set(["TMF"]), held: new Set(), twOpen: true, running: false, orders: [{ ts: "2026-12-24T02:00:00", symbol: "TMF", exchange: x, legs: [{ executed_qty: 1 }] }] }).keys()].join(), trBookRow(e).red].join(); }, got = ["*", "president", "capital", "sinopac", "paper"].map(on);
      ok("…那一列寫的是哪一家都照掛,模擬不紅", got.join(" ") === "*close_book_unclear|*,true *close_book_unclear|president,true *close_book_unclear|capital,true *close_book_unclear|sinopac,true *close_book_unclear|paper,false", got); }
    ok("…印機器原句(close-all: 拿掉);停著時只有要用戶自己去平的兩種紅,模擬都不紅", K.every((k) => trBookRow(R(k)).line === say) && reds(false) === "00011" && reds(true) === "10111" && reds(true, { exchange: "paper" }) === "00000" && reds(true, { exchange: "paper__a2" }) === "00000", [reds(false), reds(true)]);
    { const Q = (o) => ({ ts: "2026-12-24T01:00:00", symbol: "ETHUSDT@spot", exchange: "okx", kind: "close_book_unclear", reason: "no_quantity", coin: "ETH", error: "close-all: ETH 沒有賣：機器那句。", ...o }), b0 = (k, v) => k + (v ? "(" + v.coin + ")" : ""), t0 = globalThis.t; globalThis.t = b0;
      const b = trBookRow(Q(), false), old = trBookRow(Q({ coin: undefined }), false);
      ok("現貨紀錄沒有數量:部位表與事件列用自己的字,標題後面不接代號,停著也紅、模擬不紅;沒帶 coin 或 reason、別的原因照印機器那句", b.head === b0("tr.ov.evSpotUnsold") && b.note === b.line && b.line === b0("tr.ov.evSpotUnsoldNote", { coin: "ETH" }) && b.code === null && b.red === true && trBookRow(Q({ exchange: "paper" }), true).red === false
        && old.head === "ETH 沒有賣" && old.code === "ETHUSDT" && [{ reason: undefined }, { reason: "none" }, { coin: " " }].every((o) => J(trBookRow(Q(o), false)) === J(old)), [b, old]); globalThis.t = t0; }
    /* 當作成交(close_seen_filled):帳戶上還有這個標的就留著,下單中、之後又有成交都一樣,等機器標 released;全部平倉寫的那列前面多一段 close-all: */
    { const S = (o) => ({ ts: "2026-12-24T01:00:00", symbol: "TMF", exchange: "sinopac", kind: "close_seen_filled", error: "TMF 上一筆平倉當作成交，不會再送。到券商 app 看那筆委託。", ...o }), CA = { error: "close-all: TMF 上一筆平倉當作成交，不會再送。" };
      const k = (o, c) => [...L([S(o)], P(), { open: new Set(), held: new Set(["TMF"]), running: false, orders: [], ...c }).keys()].join(), fill = { orders: [{ ts: "2026-12-24T02:00:00", symbol: "TMF", exchange: "sinopac", legs: [{ executed_qty: 1 }] }] };
      ok("當作成交:帳戶上還有就留著(停著、下單中、之後有成交、全部平倉寫的都一樣);帳戶沒有了、released 就收掉", k() === "TMF" && k(CA, { running: true }) === "TMF" && k({}, fill) === "TMF" && k(CA, fill) === "TMF" && k({}, { held: new Set() }) === "" && k({ released: true }) === "");
      ok("…停著也紅、句子自己帶標的,後面不再接代號", trBookRow(S(), false).red === true && trBookRow(S()).code === null && trBookRow(S()).head === "TMF 上一筆平倉當作成交，不會再送"); }
    /* 認不出是哪個帳戶的舊紀錄(book_unplaced):帳戶還有、或有單等著送就掛;停著也紅 */
    { const S = (o) => ({ ts: "2026-12-24T01:00:00", last_at: "2026-12-24T03:00:00", symbol: "BTCUSDT", exchange: "okx", account: "okx", kind: "book_unplaced", error: "先不買不賣：舊紀錄分不出是哪個帳戶的。每個帳戶都沒有這個標的，就會恢復。", ...o });
      ok("舊紀錄分不出帳戶:帳戶還有就掛(停著、下單中一樣),只有單等著送也掛;都沒有、released 就收掉", [false, true].every((running) => keys([S()], { held: ["BTCUSDT"], running }) === "BTCUSDT") && keys([S()], {}, "BTCUSDT") === "BTCUSDT" && keys([S()]) === "" && keys([S({ released: true })], { held: ["BTCUSDT"] }, "BTCUSDT") === "");
      const r = trBookRow(S(), false); ok("…印原句;標題切在冒號、後面接標的;停著也紅,模擬不紅", r.line === S().error && r.head === "先不買不賣" && r.note === "舊紀錄分不出是哪個帳戶的。每個帳戶都沒有這個標的，就會恢復。" && r.code === "BTCUSDT" && r.red === true && trBookRow(S({ exchange: "paper" }), true).red === false
        && J([trBookRow(S({ error: "On hold: an old record doesn't name the account." }), true)].map((x) => [x.head, x.note])) === J([["On hold", "an old record doesn't name the account."]])); }
    /* 帳戶少了、紀錄已扣(ledger_short):只在事件列,不佔部位表下單失敗那一行 */
    { const Q = (o) => ({ ts: "2026-12-24T01:00:00", symbol: "BTCUSDT", exchange: "binance", kind: "ledger_short", side: "long", qty: 0.1, unit: "base", mixed: false, paused: false, error: "x", ...o });
      ok("帳戶少了、紀錄已扣:部位表不掛,也不蓋掉同標的真的下單失敗", keys([Q()], { held: ["BTCUSDT"], open: ["BTCUSDT"] }, "BTCUSDT") === ""
        && [...L([E("BTCUSDT", "x"), Q()], P("BTCUSDT"), { open: new Set(["BTCUSDT"]), held: new Set(), running: true, orders: [] }).values()].map((e) => e.kind || "reject").join() === "reject"); }
    { const N = new Function("LANG", "t", "trShortSym", "trLotsKey", "trQtyFmt", ["TR_SHORT_HEAD", "trSpotCoin", "trLedgerUnread", "trRestText"].map((n) => new RegExp("^const " + n + " = [^\\n]*$", "m").exec(src)[0]).join("\n") + "\n" + src.slice(src.indexOf("function trLedgerShortNote("), src.indexOf("\n}\n", src.indexOf("function trLedgerShortNote(")) + 2) + "; return Object.assign(trLedgerShortNote, { unread: trLedgerUnread });")("zh", (k, v) => k.replace("tr.ov.ev", "") + (v ? "(" + (v.coin ? v.coin + "/" : "") + v.qty + (v.min ? "/" + v.min : "") + ")" : "") + "\u3002", (x) => x.replace("USDT", ""), (n, a) => a, String);
      const L1 = (o) => N({ kind: "ledger_short", symbol: "BTCUSDT", qty: 0.1, unit: "base", ...o });
      ok("…附註:只扣一部分問是不是自己那份;扣到 0 還有剩(rest)講剩什麼、取代那句;紀錄沒扣、出場後還有剩各自的字", J([L1({ mixed: true }), L1({ mixed: false, paused: true }), L1({ mixed: true, rest: "both" }), L1({ mixed: false, rest: "stops" }), L1({ kind: "ledger_short_unsure" }), L1({ kind: "exit_leftover", rest: "stops" }), L1({ kind: "exit_leftover", rest: "x" }), L1({ kind: "netted_writeoff", side: "short", min: 10 }), L1({ kind: "netted_writeoff", side: "short" }), L1({ kind: "netted_writeoff", side: "short", min: 10, qty: 0 })])
        === J(["LedgerShortNote(0.1 BTC)\u3002LedgerShortOwn(0.1 BTC)\u3002", "LedgerShortNotePaused(0.1 BTC)\u3002", "LedgerShortNote(0.1 BTC)\u3002RestBoth\u3002", "LedgerShortNote(0.1 BTC)\u3002RestStops\u3002", "LedgerShortKeptNote\u3002", "RestStops\u3002", "RestPosition\u3002", "NettedOffNote(0.1 BTC/10)\u3002", "NettedLeftNote(0.1 BTC)\u3002", null]));
      ok("…扣掉時不確定部位還在不在(check):只說扣掉多少,後面加核對、不接「有新訊號才再進場」;停損單還掛著時只留「核對、先平掉、最後取消停損」那一句,不先叫他取消停損;確定還有部位的不加", J([L1({ mixed: false, check: true, own: "no" }), L1({ mixed: true, check: true, own: "no" }), L1({ mixed: true, rest: "stops", check: true, own: "no" }), L1({ rest: "both", check: true }), L1({ rest: "position", check: true }), L1({ mixed: false, check: 1 })])
        === J(["LedgerShortNoteUnread(0.1 BTC)\u3002LedgerShortCheck\u3002", "LedgerShortNoteUnread(0.1 BTC)\u3002LedgerShortCheck\u3002", "LedgerShortNoteUnread(0.1 BTC)\u3002LedgerShortCheckStops\u3002", "LedgerShortNote(0.1 BTC)\u3002RestBoth\u3002", "LedgerShortNote(0.1 BTC)\u3002RestPosition\u3002", "LedgerShortNote(0.1 BTC)\u3002"]));
      ok("…現貨少賣(標的帶 @spot、機器帶 coin):整句換掉,不看 rest、mixed、check、停著沒有;合約、舊機器沒帶 coin 照舊", J([{ mixed: true }, { rest: "both" }, { check: true, own: "no" }, { paused: true }].map((o) => L1({ symbol: "ETHUSDT@spot", coin: "ETH", qty: 2, ...o }))) === J(Array(4).fill("SpotLessNote(ETH/2 ETH)\u3002"))
        && J([L1({ symbol: "ETHUSDT@spot", mixed: false }), L1({ coin: "BTC", mixed: false })]) === J(["LedgerShortNote(0.1 ETH)\u3002", "LedgerShortNote(0.1 BTC)\u3002"]));
      // 標題跟附註同一個判斷:說「讀不到部位」的那幾列,附註才寫 Blave 的紀錄;主行程的系統通知標題也是同一份(main.js p1LedgerUnread)
      { const main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), M = new Function(/^const p1LedgerUnread = .*$/m.exec(main)[0] + "; return p1LedgerUnread;")();
        const rows = [[{ check: true }, true], [{ check: true, rest: "stops" }, true], [{ check: true, rest: "both" }, false], [{ check: true, rest: "position" }, false], [{ check: 1 }, false], [{}, false], [{ rest: "stops" }, false], [{ check: true, paused: true }, true], [{ kind: "exit_leftover", check: true }, false], [{ kind: "ledger_back", check: true, rest: "stops" }, false]];
        ok("…讀不到才扣的(check):標題、附註、系統通知標題同一個判斷;rest 是 both、position 或沒帶 check 照舊寫部位變少", rows.every(([o, want]) => { const e = { kind: "ledger_short", symbol: "BTCUSDT", qty: 0.1, unit: "base", ...o }; return N.unread(e) === want && M(e.kind, e) === want && /NoteUnread/.test(N(e)) === want; })
          && /t\(trLedgerUnread\(e\) \? "tr\.ov\.evLedgerShortUnread" : TR_SHORT_HEAD\[e\.kind\]\), trLedgerShortNote\(e\)/.test(src)); }
      ok("…紀錄扣掉後又讀到(ledger_back):講不再管它;停損停利單還在才多接一句先平再取消,rest 只認 stops;不帶數量", J([{}, { rest: "stops" }, { rest: "both" }].map((o) => L1({ kind: "ledger_back", qty: undefined, ...o }))) === J(["LedgerBackNote\u3002", "LedgerBackNote\u3002LedgerBackStops\u3002", "LedgerBackNote\u3002"]));
      ok("…用戶自己那一邊也有部位(own):只平 Blave 那份、帶數量;不知道、沒帶、拿不到數量:平到只剩他自己的;停損單還在時各有一句", J([{ own: "yes" }, { own: "yes", rest: "stops" }, { own: "unknown" }, { rest: "stops" }, {}, { own: "yes", qty: 0 }, { own: "yes", rest: "both" }].map((o) => L1({ mixed: false, check: true, ...o }).split("\u3002")[1]))
        === J(["LedgerShortCheckOwn(0.1 BTC)", "LedgerShortCheckStopsOwn(0.1 BTC)", "LedgerShortCheckOwnUnk", "LedgerShortCheckStopsOwnUnk", "LedgerShortCheckOwnUnk", "LedgerShortCheckOwnUnk", "RestBoth"]));
      // 字本身的順序:先核對、先平掉,最後才取消(反過來照做,部位還開著、停損先沒了);讀 .po,每種語言都驗
      ok("…停損單還掛著那句:核對 → 平掉 → 取消,只出現一次取消", [["zh", "", "\u6838\u5c0d", "\u5148\u5e73\u6389", "\u53d6\u6d88"], ["en", "", "Check", "close it first", "cancel"], ["zh", "Own", "\u6838\u5c0d", "\u5148\u5e73 Blave \u7684 {qty}", "\u53d6\u6d88"], ["en", "Own", "Check", "first close only Blave\u2019s {qty}", "cancel"],
        ["zh", "OwnUnk", "\u6838\u5c0d", "\u5148\u5e73\u5230\u53ea\u5269\u4f60\u81ea\u5df1\u7684", "\u53d6\u6d88"], ["en", "OwnUnk", "Check", "first close down to just your own part", "cancel"]].every(([l, own, ...steps]) => {
        const s = new RegExp('msgid "tr\\.ov\\.evLedgerShortCheckStops' + own + '"\nmsgstr "([^"]*)"').exec(fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8"))[1], at = steps.map((x) => s.indexOf(x));
        return at[0] >= 0 && at[0] < at[1] && at[1] < at[2] && s.split(steps[2]).length === 2; }));
      ok("…五型都不進部位表那一行", ["ledger_short", "ledger_short_unsure", "ledger_back", "exit_leftover", "netted_writeoff"].every((kind) => keys([{ ts: "2026-12-24T01:00:00", symbol: "BTCUSDT", exchange: "binance", kind, side: "long", rest: "both", error: "x" }], { held: ["BTCUSDT"], open: ["BTCUSDT"] }, "BTCUSDT") === "")); }
    /* 讀不到手動平倉紀錄滿 2 分鐘(hand_close_unread):點名了標的是 P1,名單空的只停新倉、P2;機器的列是陣列,api 的事件是逗號字串 */
    { const H = (symbols, exchange = "binance") => ({ kind: "hand_close_unread", symbol: "*", exchange, symbols, error: "部分標的的平倉與停損先不送：讀不到先前的平倉紀錄。新倉也全部先停。" }), lv = (s, x) => trBookLevel("hand_close_unread", H(s, x));
      ok("手動平倉紀錄讀不到:有標的 P1、空的 P2、模擬都是 P2", J([lv(["TMF"]), lv("TMF,BTCUSDT@spot"), lv([]), lv(""), lv(undefined), lv(","), lv([null]), lv(["TMF"], "paper"), lv([], "paper__a2")]) === "[1,1,2,2,2,2,2,2,2]", [lv(["TMF"]), lv([null])]);
      ok("…標題切在冒號,其餘當說明;下單中有標的才紅,停著不紅", J([trBookRow(H(["TMF"]), true), trBookRow(H(["TMF"]), false), trBookRow(H([]), true)].map((x) => [x.head, x.note.slice(0, 11), x.code, x.red])) === J([["部分標的的平倉與停損先不送", "讀不到先前的平倉紀錄。", null, true], ["部分標的的平倉與停損先不送", "讀不到先前的平倉紀錄。", null, false], ["部分標的的平倉與停損先不送", "讀不到先前的平倉紀錄。", null, false]])); }
    ok("…不降成「上次下單失敗」、不問 agent;別的列、沒帶原句不歸它", K.every((k) => !trErrLoud(R(k), "running", 0, null) && TR_OWN_WORDS.includes(k)) && trBookRow(E("BTCUSDT", "x")) === null && trBookRow(R(K[0], { error: "" })) === null && trBookRow(null) === null); }
  { const CA = (sym, ex) => ({ ts: "2026-09-21T14:26:00", symbol: sym, exchange: ex, error: "close-all: flatten failed" });
    const ctx = (open, running) => ({ open: new Set(open), twOpen: open.some((k) => /^(TXF|MXF|TMF)$/.test(k)), running });
    ok("平倉失敗(close-all:)例外:不看欠單;只在沒在跑、而且該列實際不是 0 時掛;沒給 ctx 一律不掛",
      G(L([CA("BTCUSDT", "binance")], P(), ctx(["BTCUSDT"], false)), "BTCUSDT") !== null && L([CA("BTCUSDT", "binance")], P(), ctx(["BTCUSDT"], true)).size === 0
      && L([CA("BTCUSDT", "binance")], P(), ctx([], false)).size === 0 && L([CA("BTCUSDT", "binance")], P("BTCUSDT")).size === 0);
    ok("平倉失敗:台指期那條腿的合約代碼轉回家族(TXFJ6 → TXF、群益 TM2610 → TMF);\"*\" 只認台灣期貨券商、而且還有台指期部位",
      G(L([CA("TXFJ6", "president")], P(), ctx(["TXF"], false)), "TXF") !== null && G(L([CA("TM2610", "capital")], P(), ctx(["TMF"], false)), "TMF") !== null
      && G(L([CA("*", "capital")], P(), ctx(["TXF"], false)), "*") !== null && L([CA("*", "binance")], P(), ctx(["TXF"], false)).size === 0 && L([CA("*", "capital")], P(), ctx(["BTCUSDT"], false)).size === 0);
    const fill = (ex, sym, ts, q = 1) => ({ ts, exchange: ex, symbol: sym, legs: [{ executed_qty: q }] }), star = (o) => L([CA("*", "capital")], P(), Object.assign(ctx(["TMF"], false), { orders: [o] })).size;
    ok("平倉失敗的 \"*\"(整家沒讀到):之後那家台灣期貨又成交過 → 是過去的事,暫停時不再冒出來;之前的成交、別家的、沒成交的不算(實機 12-22)",
      star(fill("capital", "TMF", "2026-09-22T05:00:18")) === 0 && star(fill("capital", "TM2701", "2026-09-22T05:00:18")) === 0
      && star(fill("capital", "TMF", "2026-09-20T05:00:18")) === 1 && star(fill("president", "TMF", "2026-09-22T05:00:18")) === 1 && star(fill("capital", "TMF", "2026-09-22T05:00:18", 0)) === 1);
    const two = (...o) => L([CA("*", "capital")], P(), Object.assign(ctx(["TMF", "MXF", "BTCUSDT"], false), { orders: o })).size, at = "2026-09-22T05:00:18";
    ok("…還開著的每個台指期商品之後都成交過才收掉:微台成交過、小台還沒 → 照掛;別的幣不算",
      two(fill("capital", "TMF", at)) === 1 && two(fill("capital", "TMF", at), fill("capital", "MTX2701", at)) === 0 && two(fill("capital", "TMF", at), fill("president", "MXF", at)) === 1);
    ok("平倉失敗一列講兩個商品(MXF,TMF):掛在還開著的那一列;小台已經平了就掛微台",
      [...L([CA("MXF,TMF", "capital")], P(), ctx(["MXF", "TMF"], false)).keys()].join() === "MXF" && [...L([CA("MXF,TMF", "capital")], P(), ctx(["TMF"], false)).keys()].join() === "TMF"
      && L([CA("MXF,TMF", "capital")], P(), ctx([], false)).size === 0); }
  ok("接線:總訊號部位表吃 trLiveOrderErrs(每列各掛一筆、\"*\" 放表底);pending = 會觸發下單的列,口數列差 1 口也算(用 lot,不是 !gs);舊的單筆版本退場",
    /trLiveOrderErrs\(r\.order_errors, pending, \{ open: openSet, twOpen: /.test(src) && /if \(acts\) pending\.add\(sym\);/.test(src) && !/\(!gs && Math\.round/.test(src)
    && !/function trLiveOrderErr\(/.test(src) && /const host = rowOf\[key\];/.test(src));
  ok("口數列的差額不被畫成灰色(同一個 ≥10 的誤用)", /acts: willTrade, d: d0 \} = trBookMove\(bk, sym, ts, gates\[sym\], lot\);/.test(src) && /const will = \(x\) => lot \? Math\.round\(Math\.abs\(x\)\) > 0 : Math\.abs\(x\) >= \(gs \? gs\.usd : 10\);/.test(src) && /const raw = target\[sym\] \|\| 0, lt = lot \? trLotsTarget\(raw\) : null, ts = lt \? lt\.lots : raw;/.test(src) && /const lotRow = \(sym\) => trIsLot\(last, sym\) \|\|/.test(src)); }

// 稽核 B0:按口數的標的(群益 / futures_contracts)——機器端不寫 gates、下單也沒門檻(差 1 口就送單),
// 但畫面的 acts 是拿「≥ 10」在比口數。**不可以用「沒有 gate」當口數訊號**:lib/portfolio.py:1119 是「兩側門檻都等於 flat 就不寫 gates」,
// 那是一般加密標的的常態——用 !gs 會把每條加密列都當成口數列,過期紅字又掛回去(9749e29 白做)
{ const snap = (t, a) => ({ ts: "2026-09-21T14:27:00", target: t, actual: a, orders: [] });
  ok("認得出口數列:asset_spec.type、target.exchange、actual.exchange 任一個說 capital 就算", trIsLot(snap({ TXF: { amount: 3, asset_spec: { type: "futures_contracts" } } }, {}), "TXF") === true
    && trIsLot(snap({ TXF: { amount: 3, exchange: "capital" } }, {}), "TXF") === true && trIsLot(snap({}, { TXF: { size: 1, exchange: "capital" } }), "TXF") === true);
  ok("一般加密列不是口數列(就算它沒有 gate);壞 / 缺的快照不拋", !trIsLot(snap({ BTCUSDT: { amount: 100, exchange: "binance" } }, {}), "BTCUSDT") && !trIsLot(snap({ BTCUSDT: 100 }, {}), "BTCUSDT")
    && !trIsLot(null, "BTCUSDT") && !trIsLot(snap(null, null), "BTCUSDT") && !trIsLot(snap({}, {}), "BTCUSDT") && !trIsLot(snap({ BTCUSDT: { asset_spec: "x" } }, {}), "BTCUSDT"));
  ok("標的寫法不一致(小寫、帶 -、@spot)也對得起來", trIsLot(snap({ "txf@spot": { exchange: "capital" } }, {}), "TXF@spot") === true && trIsLot(snap({ "btc-usdt": { exchange: "capital" } }, {}), "BTCUSDT") === true); }

  ok("稽核 R3:blur 不重建儲存列(打完直接點「儲存」,mousedown 要落在還活著的那顆鈕上)——只更新鈕的 disabled", /if \(svBtn && svBtn\.isConnected\) svBtn\.disabled = saveOff\(\); else paintBar\(\); \};/.test(src) && /sv\.disabled = saveOff\(\); svBtn = sv;/.test(src));
  ok("「模擬」只留頂列記號與確認框標題:單位只寫幣別、側欄記號與綠點的節點拿掉、資產與設定帳戶列不掛、cx.perfNote 只剩總覽一處", /function trUnit\(\) \{ return trCcy\(\); \}/.test(src) && !/tr-nav-mode|tr-nav-dot/.test(html + src)
    && (src.match(/"mode paper"/g) || []).length === 0 && (src.match(/t\("cx\.perfNote"\)/g) || []).length === 1 && /mark: trIsPaper\(\) \? t\("tr\.mode\.paper"\) : null/.test(src));
  ok("綠燈只留切換器那顆:標題下那一行不再畫 run-dot(側欄策略列的呼吸點另外畫,在 envDotInto)", !/run-dot/.test(src.slice(src.indexOf("function trPaintHeadText("), src.indexOf("\nfunction ", src.indexOf("function trPaintHeadText(") + 1)) + src.slice(src.indexOf("function trPaintHead("), src.indexOf("\nfunction ", src.indexOf("function trPaintHead(") + 1)))
    && (src.match(/trEl\("span", "run-dot live"\)/g) || []).length === 2 && /if \(r\.live\) \{ const d = trEl\("span", "run-dot live"\);/.test(src) && /function envDotInto\(nm, on\) \{[\s\S]{0,120}?if \(!d\) \{ d = trEl\("span", "run-dot live"\)/.test(src));
  ok("頂列:每一頁都在,只寫 trTopView 挑的那一個詞(四個詞之一,出自 envCell,不從狀態句拆);標題下與讀屏同一份 hp;開 / 關這一頁不為頂列重畫",
    /const id = trVenueId\(\), has = trTbHas\(state\), top = trTopView\(\), tbBar = top\.top \? t\(top\.top\) : "";/.test(src) && /quiet = da \? da === "running" : trAllLayer\(\) && \(/.test(src) && !/trTbText|trStateShort|trPoTbWord|trTbUnsure/.test(src)
    && /function trTbHas\(state\) \{ return state !== "noaccount" && state !== "loading" && state !== "unknown" && \(!!trVenueId\(\) \|\| trHasAccount\(trReport\(\)\)\); \}/.test(src)
    && /hp = trHeadParts\(state, trZNow\(state\)\), text = trStateJoin\(hp\)/.test(src) && !/pageOpen|trShortState|trStateText|trHeadText/.test(src)
    && /S\.open = true; S\.view = "tr"; S\.sig = \{\};\n/.test(src) && /removeAttribute\("aria-current"\); \$\("po-nav"\)\.removeAttribute\("aria-current"\); \}\n/.test(src));
  // Wei 0.0.6:頂列記號寫交易所名(模擬 = 「模擬」),狀態詞後面不再重複交易所名;視窗標題同一個詞;tr.tb 拿掉
  ok("頂列記號 = 交易所名 / 模擬;後面只接那一個詞(不接「 · Binance」),出事時加重;視窗標題走同一支;tr.tb 不再用", /tm\.textContent = envVenueText\(mny, id\);/.test(src)
    && /ENV\.sig\.tb = tsig; txt\.textContent = ""; txt\.title = \[tmLead, tbBar, tmEdit\]\.filter\(Boolean\)\.join\(" · "\);/.test(src) && /if \(tbBar\) txt\.append\(top\.up \? trEl\("span", "up", tbBar\) : tbBar\);/.test(src)
    && /const money = envVenueText\(cur\.money, cur\.venue\);/.test(src) && !/"tr\.tb"/.test(src) && /out\.money = envMoney\(st\); out\.venue = trVenueIds\(r\)\[0\] \|\| null;/.test(src));
  ok("確認框:不再組字串(lines: []),走通用的 .cf-* 節點;擋下時 okDisabled(0.1.41 起不等草稿的預覽);常駐的「儲存後可能立即下單」退場(canon 確認 modal:不放後果句),只剩暫停中那一句(凍結時不出,標題已經講完)", /\n  blocked = badStored\.length > 0 \|\| paperTw\.length > 0;/.test(src) && /lines: \[\], extra: frag,\n\s*okDisabled: blocked \|\| inOff\(\),/.test(src) && /\n  haltNote = !blocked && mayFire && pausedNow && !frozen;\n  if \(haltNote\) extra\.appendChild\(trEl\("p", "cf-note", t\("tr\.saveWarnHalted"\)\)\);/.test(src) && !/tr\.saveWarnFreeze/.test(src) && !/"tr\.saveWarn"/.test(src)
    && /\$\("del-ok"\)\.disabled = !!okDisabled \|\| !!\(choices && !pre\);/.test(appSrc) && /classList\.remove\("has-alt", "has-choices"\); \$\("del-ok"\)\.disabled = false;/.test(appSrc));   // choices 有預選(pre)那列才一開就能按(方案制預選的週期)
  ok(".cf-* 是通用樣式(在 app.css、不綁金額確認框):下一批「送上雲端」要重用", /\.cf-row\.total dd \{ font-size: 16px/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.css"), "utf8")) && !/\.cf-row(?!\.grp|s \.cf-row\.grp| dd \.(mult|cf-ref)|\.total \{ border-top-color|\.same)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8")));   // 例外:分區標題列、口數小字與沒變的列退灰只有金額確認框用
  ok("畫面上不再出現「對帳沒有在跑」「心跳」;刪掉的四個 key 兩語都刪了", !/"tr\.(paperCcy|saveLine|recDead|lastBeat)"/.test(S) && !/最後心跳|對帳沒有在跑|last heartbeat|Reconciler not running/.test(S)); }
ok("舊快照只有 usd:減倉腿回 null", trGateSide({ usd: 84 }, 0, 100) === null && trGateSide({ usd: 84 }, 100, 0).usd === 84 && trGateSide(null, 1, 0) === null);
ok("時間:epoch 秒與沒帶時區的 ISO(當 UTC)都吃", trMs(1000) === 1000000 && trMs("2026-09-20T16:52:05.377713") === Date.UTC(2026, 8, 20, 16, 52, 5, 377) && trMs("x") === null && trMs(null) === null);

// 稽核 S3:啟動/暫停在指令在途時不可重入。trRun 從原文切出來,DOM 相關的換成空函式
// 非同步那段要是懸空(promise 永遠不回),node 會靜靜地 exit 0——沒跑到結尾一律算紅
process.on("beforeExit", () => { console.log("FAIL  非同步測試沒有跑到結尾"); process.exit(1); });
// 設定分頁的帳戶列:真的跑一次 trPaintSet(真字串表),看模擬帳戶 / 真實交易所 × 本機 / 雲端各畫出什麼。
// 模擬帳戶沒有金鑰、沒有交易所:「重新測試」按了永遠是已連接,說明也不能講「移除金鑰」
{ const vm = require("vm"), R = path.join(__dirname, "..", "shell", "renderer");
  const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
  const node = (tag) => ({ tag, id: "", className: "", kids: [], text: "", dataset: {}, disabled: false, focused: 0, classList: { add() {} },
    appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); }, setAttribute(k, v) { (this.attrs = this.attrs || {})[k] = v; }, addEventListener() {}, focus() { this.focused++; ctx.document.activeElement = this; },
    contains(x) { return flat(this).includes(x); },
    get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
  const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
  const ctx = { LANG: "zh", Date, Math, Object, Array, String, Number, JSON, isFinite, isNaN, Set, Map };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const /gm, "var ") + "\n" + fs.readFileSync(path.join(R, "i18n.js"), "utf8").replace(/^(const|let) /gm, "var "), ctx);
  vm.runInContext(src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")).replace(/^const /gm, "var "), ctx);
  vm.runInContext(src.slice(src.indexOf("const PAPER = "), src.indexOf("const cxVenuesFor")).replace(/^const /gm, "var ") + "\n" + ["trEl", "trReport", "trVenueId", "trEnvNames", "trAcctRowsSig", "trAcctRows", "trAcctHead", "trAcctSay", "trAcctSaySet", "trAcctAddErr", "trAcctLogo", "trHlRow", "trCmdOff", "trCmdOffText", "trRetestGate", "trPaintSet", "trUnbind", "trUbOther", "trUbKind", "trUbBlocked", "trUbPositions", "trUbVenue", "trUbSay", "trUbTitle", "trUbList", "trLensRun", "trUbMark", "trUbApp", "trPadLatin", "trTidyZh", "trTipLabel", "trTwBroker", "trExecKey", "trExecStored", "trExecCurrent", "trSetRow", "trSetTip", "trExecTw", "trScopeAcct", "trExecSection"].map(cutF).join("\n") + "\nvar TR_ACCT_LOGO = []; function trHlHead() { return null; }", ctx);
  const frag = () => { const f = node("#frag"); f.frag = true; return f; }, textNode = (s) => { const n = node("#text"); n.text = String(s); return n; };
  const tipbs = (root) => flat(root).filter((n) => / tr-tipb\b/.test(" " + n.className));
  // acctOk:true = 已連接、false = 讀帳失敗、null = 還沒讀過(串接中…);bn = Binance 金鑰重查的 state(主行程 binance_link)
  // err = 讀帳失敗時的 error 欄位(字串或統一那種物件);pc = 狀態檔的 president_connect
  const paint = (venue, env, lang, focusRetest, acctOk = true, bn = null, err = "get_equity: paper ledger unreadable", pc = undefined, head = "unknown", tr = {}) => {
    const box = node("div"), tab = node("button"), els = { "tr-set": box, "tr-tab-set": tab };
    ctx.document = { createElement: node, createDocumentFragment: frag, createTextNode: textNode, activeElement: null };
    if (focusRetest) { const was = node("button"); was.id = "cx-retest"; box.kids.push(was); ctx.document.activeElement = was; }
    ctx.$ = (id) => els[id] || flat(box).find((n) => n.id === id) || null;
    ctx.trShould = () => true; ctx.trSec = (x) => x; ctx.trVenueLabel = (id) => id; ctx.cxRetest = () => {}; ctx.cxIpChip = () => node("span");
    ctx.trHlSig = () => null; ctx.trHlLost = () => []; ctx.trSetList = () => false; ctx.trAcctCanAdd = () => false;
    ctx.planWebUrl = () => ""; ctx.window = { blave: { openExternal() {} } }; ctx.CXF = { bn };
    ctx.envHeadState = () => head;   // 頁首狀態預設不在這組測資裡:頁首〔重新登入〕那條另由原文斷言
    ctx.TR = { env, cx: { retest: false, err: null }, unbinding: false, cxPend: null, exec: { edit: null, err: null, raw: null }, sending: {},
      st: { alive: true, report: { venues: { [venue]: { credentials: true, pair: true, order: true, account: true } }, account: { venues: acctOk == null ? {} : { [venue]: acctOk ? { ok: true, equity: 1000 } : { ok: false, error: err } } }, president_connect: pc } } };
    Object.assign(ctx.TR, tr);
    vm.runInContext("LANG = " + JSON.stringify(lang) + "; trPaintSet();", ctx);
    const all = flat(box), T = ((tbl) => (k) => tbl[k])(vm.runInContext("STRINGS[LANG]", ctx));   // 當下那一語的表:斷言時 LANG 可能已經換了
    const pcb = all.find((n) => n.id === "pres-continue");
    return { retest: all.some((n) => n.id === "cx-retest"), unbind: all.some((n) => n.id === "tr-unbind"), ub: all.find((n) => n.id === "tr-unbind"), pres: pcb ? pcb.textContent : null, foots: all.filter((n) => n.className === "pf-foot").map((n) => n.textContent),
      errs: all.filter((n) => n.className === "plan-err").map((n) => n.textContent), tipbs: tipbs(box), T, tab, active: ctx.document.activeElement };
  };
  // 10-08 Wei 截圖:設定分頁底部一條孤立的點線——.tr-tipb 的字不見了就只剩點線底線。設定分頁本來就不掛解釋鈕;
  // trTipLabel 收到空字一律不畫鈕(只回文字節點);缺 key 不會變空(t() 回 key 本身),鈕照畫、字是 key
  { ctx.document = { createElement: node, createDocumentFragment: frag, createTextNode: textNode, activeElement: null }; ctx.trTipSeq = 0;
    const tl = (text, keyed) => { ctx.__t = text; return vm.runInContext(keyed ? 'trTipLabel("label", t(__t), "tip")' : 'trTipLabel("label", __t, "tip")', ctx); };
    const hasBtn = (f) => flat(f).some((n) => n.tag === "button"), hasTip = (f) => flat(f).some((n) => n.className === "tip");
    const e1 = tl(""), e2 = tl(null), okF = tl("x"), miss = tl("no.such.key.zzz", true);
    ok("trTipLabel:空字 / null 只回文字節點,不畫鈕、不掛泡泡;有字才是鈕 + .tip", !hasBtn(e1) && !hasTip(e1) && e1.textContent === "" && !hasBtn(e2) && !hasTip(e2)
      && hasBtn(okF) && hasTip(okF) && tipbs(okF).length === 1 && tipbs(okF)[0].textContent === "x" && tipbs(okF)[0].dataset.fk === "tip:x");
    ok("缺 key:t() 回 key 本身(不是空字),鈕照畫、字是 key——漏翻在畫面上長得醒目,不會變成孤立點線", vm.runInContext('t("no.such.key.zzz")', ctx) === "no.such.key.zzz" && tipbs(miss).length === 1 && tipbs(miss)[0].textContent === "no.such.key.zzz");
    ctx.presWip = () => false;
    const dumb = ["zh", "en"].flatMap((lang) => ["local", "cloud"].flatMap((env) => ["paper", "binance", "president"].map((venue) => ({ lang, env, venue, r: paint(venue, env, lang) }))))
      .filter((c) => c.r.tipbs.map((b) => b.textContent).join() !== (c.venue === "president" ? c.r.T("tr.exec.market") : "")).map((c) => c.lang + "/" + c.env + "/" + c.venue);
    delete ctx.presWip;
    ok("設定分頁的 .tr-tipb 只有台灣期貨那顆「市價」,其他一顆都沒有(本機 / 雲端 × 模擬 / Binance / 統一 × zh / en)" + (dumb.length ? " ✗ " + dumb : ""), dumb.length === 0); }
  // 10-08 Wei e2e:統一的讀帳 error 是物件 {stage, type, msg}(其他 lib 是「stage: msg」字串),畫成「串接失敗（—）：[object Object]」
  { const objErr = { stage: "get_equity", type: "RuntimeError", msg: "president worker error: 統一期貨 login failed: TIMEOUT — x" };
    ctx.presWip = () => false;   // 開通過(worker.ok_at 在)
    const okW = { worker: { status: "ok", ok_at: 5, at: 9 } }, stopW = { worker: { status: "failed", error: "LOGIN_FAILED:TIMEOUT", ok_at: 5, at: 9 } }, deadW = { worker: { status: "failed", error: "SNAPSHOT_WRITE", ok_at: 5, at: 9 } };
    const errs = (...a) => paint(...a).errs.join("\n");
    const e1 = errs("president", "local", "zh", false, false, null, objErr, okW);
    // 設計稽核 desktop-10-08 #5:列上已有紅記號「串接失敗」與交易所名,這一行只留原因;有階段代碼才帶括號,沒有就只有原因句
    ok("讀帳 error 是物件:stage 取 .stage、訊息取 .msg,不出 [object Object];不重述交易所名與「串接失敗」;字串照舊拆「stage: msg」", e1 === "president worker error: 統一期貨 login failed: TIMEOUT — x（get_equity）"
      && !/object Object/.test(e1) && !/串接失敗|president 串接/.test(e1) && errs("binance", "local", "zh", false, false) === "paper ledger unreadable（get_equity）"
      && errs("binance", "local", "zh", false, false, null, "boom") === "boom" && errs("binance", "local", "en", false, false, null, { msg: "boom" }) === "boom"
      && J(trAcctErr(objErr)) === J({ stage: "get_equity", msg: objErr.msg }) && J(trAcctErr({ msg: "x" })) === J({ stage: "—", msg: "x" }) && J(trAcctErr("boom")) === J({ stage: "—", msg: "boom" }) && J(trAcctErr(null)) === J({ stage: "—", msg: "" }));
    ok("開通過又登入失敗停掉(trPresStopped + LOGIN_FAILED):這一列先講「登入已停止,按「重新登入」確認登入」,不出讀帳原文;停掉但不是登入失敗 → 照原文", errs("president", "local", "zh", false, false, null, objErr, stopW) === "登入已停止，按「重新登入」確認登入。"
      && errs("president", "local", "en", false, false, null, objErr, stopW) === "Login stopped. Press Sign In Again to confirm login."
      && /TIMEOUT/.test(errs("president", "local", "zh", false, false, null, objErr, deadW)) && trPresLoginStopped({ president_connect: stopW }, "president") && !trPresLoginStopped({ president_connect: deadW }, "president")
      && !trPresLoginStopped({ president_connect: { worker: { status: "failed", error: "LOGIN_FAILED:TIMEOUT" } } }, "president"));
    // 設計複查 v045 S1／S2:登入停了,帳戶列只留〔重新登入〕與〔解除綁定〕(不畫〔重新測試〕);停掉但不是登入失敗照舊〔繼續〕＋〔重新測試〕
    const zS = paint("president", "local", "zh", false, false, null, objErr, stopW), eS = paint("president", "local", "en", false, false, null, objErr, stopW), zD = paint("president", "local", "zh", false, false, null, objErr, deadW);
    ok("登入停了:帳戶列〔重新登入〕(zh/en 同頁首那顆)＋〔解除綁定〕,沒有〔重新測試〕;不是登入失敗的停掉照舊〔繼續〕＋〔重新測試〕",
      zS.pres === "重新登入" && eS.pres === "Sign In Again" && !zS.retest && !eS.retest && zS.unbind && zD.pres === "繼續" && zD.retest && zD.unbind, { zS: [zS.pres, zS.retest], eS: [eS.pres, eS.retest], zD: [zD.pres, zD.retest] });
    const hS = paint("president", "local", "zh", false, false, null, objErr, stopW, "running");
    ok("登入停了而頁首已有〔重新登入〕:帳戶列不重複畫,只剩〔解除綁定〕、不講那一句", hS.pres === null && !hS.retest && hS.unbind && hS.errs.length === 0, [hS.pres, hS.retest, hS.errs]);
    // 稽核 v045 closeout2 B3:worker 還在讀(ok)、只有 STOP 檔(回報的 login_stop)、下單已暫停 → 這一列給〔重新登入〕、狀態詞「登入已停止」、講那一句、不畫重新測試
    const lsW = { worker: { status: "ok", ok_at: 5, at: 9 }, login_stop: { kind: "TIMEOUT", at: 20 } };
    const bP = paint("president", "local", "zh", false, true, null, undefined, lsW);
    ok("只有 STOP 檔、已暫停(B'):帳戶列有〔重新登入〕與「登入已停止」那一句,沒有重新測試", bP.pres === "重新登入" && !bP.retest && bP.unbind && bP.errs.join("") === "登入已停止，按「重新登入」確認登入。", [bP.pres, bP.retest, bP.errs]);
    delete ctx.presWip; }
  const cases = [];
  ["zh", "en"].forEach((lang) => ["local", "cloud"].forEach((env) => ["paper", "binance"].forEach((venue) => cases.push({ lang, env, venue, r: paint(venue, env, lang) }))));
  const bad = (f) => cases.filter(f).map((c) => c.lang + "/" + c.env + "/" + c.venue);
  // Wei 0.0.6:「重新測試」只在讀帳失敗 / 金鑰重查出事(紅記號)時畫;已連接(綠點)與串接中都沒有——模擬與真實交易所同一條
  const b1 = bad((c) => c.r.retest || !c.r.unbind);
  ok("帳戶列:已連接時沒有「重新測試」(模擬 / 真實交易所都沒有);兩者都有「解除綁定」(本機 / 雲端 × zh / en)" + (b1.length ? " ✗ " + b1 : ""), b1.length === 0);
  { const ub = (tr) => paint("binance", "local", "zh", false, true, null, undefined, undefined, "unknown", tr).ub, idle = ub({}), busy = ub({ unbinding: true }), closing = ub({ ub: { state: "run", id: "binance" } });
    ok("〔解除連接〕:解除中停用、寫「解除中…」;平倉並解除進行中用 aria-disabled 擋;平常按得下去", idle.disabled === false && !(idle.attrs || {})["aria-disabled"] && busy.disabled === true && busy.textContent !== idle.textContent && (closing.attrs || {})["aria-disabled"] === "true", [idle.disabled, busy.disabled, busy.textContent, closing.attrs]); }
  // 解除綁定的後果只在確認框講(本機、雲端都一樣);tr.unbindDesc / tr.cloud.unbindDesc / tr.unbindDescPaper 退役(0.1.37 模擬帳戶那句也拿掉)
  const b2 = bad((c) => c.r.foots.length !== 0);
  ok("帳戶列說明:模擬帳戶與真實交易所(本機/雲端 × zh/en)都沒有說明行;三個 unbindDesc key 退役" + (b2.length ? " ✗ " + b2 : ""), b2.length === 0
    && !/tr\.(cloud\.)?unbindDesc(Paper)?"/.test(src) && !vm.runInContext("['tr.unbindDesc', 'tr.cloud.unbindDesc', 'tr.unbindDescPaper'].some((k) => k in STRINGS.zh || k in STRINGS.en)", ctx));
  // 稽核 L1 + Wei 0.0.6:讀帳失敗(串接失敗)時才有「重新測試」;已連接、串接中都沒有——模擬與真實交易所同一條
  const pf = ["local", "cloud"].flatMap((env) => ["paper", "binance"].map((v) => paint(v, env, "zh", false, false)));
  ok("讀帳失敗:本機 / 雲端 × 模擬 / Binance 都有「重新測試」;已連接沒有;串接中(還沒讀過)也沒有", pf.every((r) => r.retest)
    && !paint("paper", "local", "zh").retest && !paint("binance", "cloud", "zh").retest && !paint("binance", "local", "zh", false, null).retest && !paint("paper", "local", "zh", false, null).retest);
  ok("Binance 金鑰重查出事(verdict,帳戶讀得到也算失敗態)→ 有「重新測試」;灰記號(沒白名單 / 合約沒開 / 現貨沒開)也有——它是 24 小時自動重查前唯一的入口;重查乾淨(last.ok、沒註記)→ 沒有",
    paint("binance", "local", "zh", false, true, { verdict: { reason: "IP_CHANGED", ip: "1.2.3.4" }, last: null }).retest === true
    && paint("binance", "local", "zh", false, true, { verdict: null, last: { ok: true, code: "NO_IP_RESTRICT", detail: {} } }).retest === true
    && paint("binance", "local", "zh", false, true, { verdict: null, last: { ok: true, code: "OK", detail: { spot: true, futures: false } } }).retest === true
    && paint("binance", "local", "zh", false, true, { verdict: null, last: { ok: true, code: "OK", detail: { spot: false, futures: true } } }).retest === true
    && paint("binance", "local", "zh", false, true, { verdict: null, last: { ok: true, code: "OK", detail: { spot: true, futures: true } } }).retest === false
    && paint("binance", "local", "zh", false, null, { verdict: null, last: { ok: true, code: "OK", detail: { spot: true, futures: true } } }).retest === false);
  const fp = paint("paper", "local", "zh", true), fb = paint("binance", "local", "zh", true), fbFail = paint("binance", "local", "zh", true, false);
  ok("焦點在「重新測試」上、這一列變成已連接(鈕不見了):模擬 / Binance 都把焦點交給設定分頁,不掉到 BODY;還在失敗的留在重新測試上", fp.tab.focused === 1 && fp.active === fp.tab
    && fb.tab.focused === 1 && fb.active === fb.tab && fbFail.tab.focused === 0 && fbFail.active && fbFail.active.id === "cx-retest");
  // 頂列記號 / 視窗標題的那個詞(envVenueText):模擬 → 「模擬」;真的交易所 → CX_VENUES 的名字(OKX / Gate.io 不是首字大寫);沒連 → 空
  { const c2 = { t: (k) => ({ "tr.mode.paper": "模擬", "cx.paperShort": "模擬交易" })[k] || k }; vm.createContext(c2);
    vm.runInContext(src.slice(src.indexOf("const PAPER = "), src.indexOf("const cxVenuesFor")).replace(/^const /gm, "var ") + "\n" + cutF("trVenueLabel") + "\n" + src.match(/const envVenueText = [^\n]*/)[0].replace(/^const /, "var "), c2);
    ok("記號的字:模擬 → 「模擬」;Binance / OKX / Gate.io 照表;表外 id 首字大寫;沒連 → 空(不再有「真錢」)",
      vm.runInContext('[envVenueText("paper", "paper"), envVenueText("real", "binance"), envVenueText("real", "okx"), envVenueText("real", "gateio"), envVenueText("real", "kraken"), envVenueText(null, null)].join("|")', c2) === "模擬|Binance|OKX|Gate.io|Kraken|"); }
  /* 按「解除綁定」跳出的確認框(spec unbind-positions A 版):沒部位只給一句後果＋解除綁定;有部位三顆鈕(取消｜平倉並解除 紅字次鈕｜
     自己處理並解除 主鈕);台指期休市、這台平不了(close_unbind_manual)、舊 runtime(沒有 can_close_unbind)不給平倉鈕 */
  const warn = (venue, env, lang, extra) => { let box = null; ctx.confirmBox = (o) => { box = o; }; ctx.trCloudBox = (o) => o; ctx.trIsPaper = () => venue === "paper";
    ctx.trUbRowsEl = (rows) => ({ rows }); ctx.trRelTime = () => "11/06 08:45"; ctx.TR_STALE_MS = 600000; ctx.trMs = (x) => x * 1000;
    ["presWip", "trPresStopped", "trPresLoginStopped", "trPresLoginHeld", "trCapWip", "trCaplStopped"].forEach((f) => { if (typeof ctx[f] !== "function") ctx[f] = () => false; });
    paint(venue, env, lang);
    const r = ctx.TR.st.report; r.account.read_at = Date.now() / 1000; r.account.venues[venue] = { ok: true, equity: 1000, positions: {} };
    if (extra) extra(r);
    vm.runInContext("trUnbind(null)", ctx); return { box, line: box && box.lines[0], tbl: vm.runInContext("STRINGS[LANG]", ctx) }; };
  const wcases = []; ["zh", "en"].forEach((lang) => ["local", "cloud"].forEach((env) => ["paper", "binance"].forEach((venue) => wcases.push({ lang, env, venue, w: warn(venue, env, lang) }))));
  const wKey = (c) => c.venue === "paper" ? "tr.unbindWarnPaper" : c.env === "cloud" ? "tr.ub.x0Cloud" : "tr.ub.x0";
  const b3 = wcases.filter((c) => !c.w.tbl[wKey(c)] || c.w.line !== c.w.tbl[wKey(c)] || c.w.box.alt).map((c) => c.lang + "/" + c.env + "/" + c.venue);
  // 設計稽核 desktop-10-08 #6:這台電腦那句講「登入資料」不講金鑰;沒部位時不寫「部位沒人管」(spec §2:沒部位那句是假警報)
  ok("解除綁定確認框(沒部位):模擬帳戶用自己那句;本機講「這台電腦」、雲端講「主機」,都講登入資料、不講沒人管,只有一顆解除綁定" + (b3.length ? " ✗ " + b3 : ""), b3.length === 0
    && wcases.filter((c) => c.venue === "paper").every((c) => /從頭算|start over/.test(c.w.line) && !/100,000/.test(c.w.line) && !/金鑰|keys/.test(c.w.line))
    && wcases.filter((c) => c.venue !== "paper").every((c) => /登入資料|Login details/.test(c.w.line) && !/沒人管|unmanaged/.test(c.w.line))
    && wcases.filter((c) => c.venue !== "paper" && c.env === "cloud").every((c) => /主機|server/.test(c.w.line)));
  const pos = (r, id) => { r.account.venues[id].positions = { BTCUSDT: { side: "long", size: 0.01, mark_price: 100000 } }; };
  const ask = warn("binance", "local", "zh", (r) => { r.can_close_unbind = true; r.unbind_clears_book = true; pos(r, "binance"); });
  ok("有部位、開盤中、機器有這個指令:三顆鈕——主鈕自己處理並解除、紅字次鈕平倉並解除;標題帶部位數;內文兩句各講一條路",
    ask.box.ok === ask.tbl["tr.ub.keepGo"] && ask.box.alt && ask.box.alt.danger === true && ask.box.alt.label === ask.tbl["tr.ub.closeGo"]
    && ask.box.title === ask.tbl["tr.ub.askTitle1"] && ask.box.lines.length === 2 && /平倉並解除/.test(ask.box.lines[0]) && /自己處理並解除/.test(ask.box.lines[1]));
  const old = warn("binance", "local", "zh", (r) => { pos(r, "binance"); });
  ok("舊 runtime(沒有 can_close_unbind):不給平倉鈕,只留自己處理並解除", !old.box.alt && old.box.ok === old.tbl["tr.ub.keepGo"]);
  const closed = warn("president", "local", "zh", (r) => { r.can_close_unbind = true; r.unbind_clears_book = true; r.txf_session = { open: false, next_open: 1794789905 }; pos(r, "president"); });
  ok("統一、台指期休市:不給平倉鈕,標題「沒人管」,寫開盤時間、開盤後再來或到 app 自己平",
    !closed.box.alt && closed.box.title === closed.tbl["tr.ub.closedTitle1"] && /11\/06 08:45/.test(closed.box.lines[0]) && /app/.test(closed.box.lines[1]));
  const crypt = warn("binance", "local", "zh", (r) => { r.can_close_unbind = true; r.txf_session = { open: false, next_open: 1 }; pos(r, "binance"); });
  ok("加密不受台指期休市影響:照樣給平倉鈕", !!(crypt.box.alt && crypt.box.alt.danger));
  const man = warn("capital", "cloud", "zh", (r) => { r.can_close_unbind = true; r.unbind_clears_book = true; r.close_unbind_manual = ["capital"]; pos(r, "capital"); });
  ok("雲端群益平不了(close_unbind_manual):不給平倉鈕,寫明要到群益 app 自己平", !man.box.alt && man.box.lines[0] === man.tbl["tr.ub.cantClose"]);
  const look = ["zh", "en"].map((lang) => warn("fubon", "local", lang, (r) => { r.can_close_unbind = true; r.close_unbind_manual = ["fubon"]; pos(r, "fubon"); }));
  ok("只能看的富邦:不給平倉鈕,講富邦、不講群益", look.every((w) => !w.box.alt && w.box.lines[0] === w.tbl["fb.ub.cantClose"]) && /富邦 app/.test(look[0].box.lines[0]) && /Fubon app/.test(look[1].box.lines[0]));
  const kindOf = (id) => { ctx._r = Object.assign({}, ctx.TR.st.report, { can_close_unbind: true, close_unbind_manual: ["fubon"] }); return vm.runInContext("trUbKind(_r, " + JSON.stringify(id) + ").kind", ctx); };
  ctx.trUbPositions = ((real) => { ctx._real = real; return () => ({ n: 1, rows: [], at: null }); })(ctx.trUbPositions);
  ok("…多帳戶的帳戶 id(fubon__a2)同一條;別家不受影響", kindOf("fubon__a2") === "cant" && kindOf("okx__a2") === "ask" && kindOf("okx") === "ask"); ctx.trUbPositions = ctx._real;
  const rj = (o) => o.box.lines.indexOf(o.tbl["tr.ub.keepRejoin"]) >= 0;
  ok("自己處理並解除在休市、平不了的框也講接回同一帳戶的後果(Wei 11-06 三個框都補);舊 runtime 不清帳本,不講",
    rj(closed) && rj(man) && !rj(old) && closed.box.lines[closed.box.lines.length - 1] === closed.tbl["tr.ub.keepRejoin"]);
  const askKept = warn("binance", "local", "zh", (r) => { r.can_close_unbind = true; pos(r, "binance"); });
  const closedKept = warn("president", "local", "zh", (r) => { r.can_close_unbind = true; r.txf_session = { open: false, next_open: 1794789905 }; pos(r, "president"); });
  ok("機器不清帳本(回報沒有 unbind_clears_book):不講接回的後果——有部位那句退回 keepAskOld(點名鈕),休市框不補句",
    askKept.box.lines.length === 2 && /^「自己處理並解除」後沒人管，要自己到 ?binance ?處理。$/i.test(askKept.box.lines[1]) && askKept.box.lines.indexOf(askKept.tbl["tr.ub.keep"]) < 0 && !rj(closedKept));
  const unread = warn("binance", "local", "zh", (r) => { r.can_close_unbind = true; r.account.venues.binance = { ok: false, error: "x" }; });
  ok("讀不到部位:不當成沒部位,走「可能有」那一組(標題 askTitleN、第一句 unreadN),照樣給平倉鈕",
    unread.box.title === unread.tbl["tr.ub.askTitleN"] && unread.box.lines[0] === unread.tbl["tr.ub.unreadN"] && !!unread.box.alt);
  { // 認不出是不是原來的帳戶那一題:統一登入用帳號密碼,另一版(加開帳戶的統一也是);中文句子不留多的空格,英文交易所名補上
    const cutF = (n) => { const i = src.indexOf("\nfunction " + n + "("); return src.slice(i, src.indexOf("\n}\n", i) + 2); }, one = (n) => new RegExp("^(?:function|const) " + n + "\\b.*$", "m").exec(src)[0];
    const mk = (lang) => new Function("LANG", "t", "trVenueLabel", one("TR_ACCT_SCOPED_RE") + "\n" + one("trAcctVenue") + "\n" + one("trPadLatin") + "\n" + one("trAcctBodyKey") + "\n" + cutF("trAcctAskSay") + "\n" + one("trPadName") + "; return { trAcctAskSay, trAcctBodyKey, trPadLatin };")(lang,
      (k, v) => { let x = vm.runInContext("STRINGS", ctx)[lang][k]; for (const n in v || {}) x = x.split("{" + n + "}").join(v[n]); return x; }, (v) => ({ okx: "OKX", sinopac: lang === "zh" ? "永豐" : "SinoPac", president: lang === "zh" ? "統一期貨" : "President Futures" })[v]);
    const z = mk("zh"), en = mk("en"), title = vm.runInContext("STRINGS", ctx).zh["tr.acct.title"];
    ok("確認帳戶:統一講重新登入、不講金鑰(帳戶 id 也認得);永豐與加密講金鑰,交易所名前後的空格只給英文名", [z, en].every((x) => !/金鑰|key/.test(x.trAcctAskSay("president")) && x.trAcctAskSay("president") === x.trAcctAskSay("president__a2") && x.trAcctBodyKey("president__a2") === "tr.acct.bodyPres" && x.trAcctBodyKey("okx__a2") === "tr.acct.body")
      && /原來的永豐帳戶/.test(z.trAcctAskSay("sinopac")) && /原來的 OKX 帳戶/.test(z.trAcctAskSay("okx__a2")) && /same OKX account/.test(en.trAcctAskSay("okx")) && title.replace("{v}", z.trPadLatin("統一期貨")) === "這還是原來的統一期貨帳戶嗎？", [z.trAcctAskSay("okx__a2"), z.trAcctAskSay("president")]);
    { const S = vm.runInContext("STRINGS", ctx).zh, say = (k, n) => S[k].replace("{v}", z.trPadLatin(n)).trim();
      ok("確認完那三句:中文名前後不留空格,英文交易所名補上、句首不多一格", say("tr.acct.doneDiff", "統一期貨").startsWith("統一期貨已從零開始") && say("tr.acct.doneDiff", "OKX").startsWith("OKX 已從零開始") && ["tr.acct.doneSame", "tr.acct.doneSameFreeze"].every((k) => say(k, "永豐").includes("同一個永豐帳戶") && say(k, "OKX").includes("同一個 OKX 帳戶"))
        && /"tr\.acct\.doneDiff", \{ v: trPadName\(vl\(done\.venue\)\) \}\)\.trim\(\);/.test(src)); }
    ok("確認帳戶:兩個框、兩處讀屏都走同一支", /lines: \[t\(trAcctBodyKey\(venue\)\)/.test(src) && /lines: \[t\(trAcctBodyKey\(a\.id\)\)/.test(src) && !/t\("tr\.acct\.reason"/.test(src.replace(cutF("trAcctAskSay"), ""))); }
  /* 機器回報的 close_state(runtime portfolio_reporter.close_state):nothing → 沒部位那個框;blocked → 列部位、只給直接解除、附交易所那句;沒列、舊機器照舊。
     按下去機器才答 nothing_to_close／key_rejected 時,重開的是同兩個框 */
  const REJ = "[order_reject:key_permission] OKX account level 1 takes no contract orders — switch it on OKX", saw = ctx.trackFeature, feats = [];
  ctx.trackFeature = (n) => feats.push(n);
  const cs = (state, extra) => (r) => { r.can_close_unbind = true; r.unbind_clears_book = true; r.close_state = state ? { okx: state } : {}; if (extra) extra(r); };
  const rej = (r) => { r.self_ledger = true; r.account.venues.okx = { ok: false, error: { stage: "get_equity", type: "RuntimeError", msg: REJ } }; };
  const none = warn("okx", "local", "zh", cs("nothing", rej)), f1 = feats.splice(0);
  ok("close_state nothing(從沒下過單、帳本讀不到):直接解除那個框,沒有平倉鈕;講部位不會自動平倉(聊天下的單不在 Blave 帳上);帳上沒部位那一種照舊不講", !none.box.alt && none.box.ok === none.tbl["tr.unbind"] && none.box.lines.join("|") === none.tbl["tr.ub.x0"] + "|" + none.tbl["tr.ub.x0Pos"] && f1.length === 0
    && warn("okx", "local", "zh", (r) => { r.can_close_unbind = true; r.self_ledger = true; r.last_reconcile = { ts: Date.now() / 1000, ledger: {} }; }).box.lines.indexOf(none.tbl["tr.ub.x0Pos"]) < 0);
  const held = (r) => { rej(r); r.last_reconcile = { ts: Date.now() / 1000, ledger: { BTCUSDT: { size: 500 } } }; };
  const blk = warn("okx", "local", "zh", cs("blocked", held)), f2 = feats.splice(0);
  ok("close_state blocked:標題帶部位數、列部位、沒有平倉鈕、主鈕自己處理並解除;說平不了、附交易所那句(不帶標記)、講到哪裡自己處理",
    !blk.box.alt && blk.box.ok === blk.tbl["tr.ub.keepGo"] && blk.box.title === blk.tbl["tr.ub.closedTitle1"] && blk.box.lines[0] === blk.tbl["tr.ub.cantBlave"]
    && blk.box.lines[1] === "OKX account level 1 takes no contract orders — switch it on OKX" && /okx/.test(blk.box.lines[2]) && f2.length === 0);
  const raw = warn("okx", "local", "zh", cs("blocked", (r) => { held(r); r.account.venues.okx.error.msg = "okx GET /account retCode=50111 invalid key"; })), blank = warn("okx", "local", "zh", cs("blocked", (r) => { held(r); r.account.venues.okx.error.msg = ""; }))
  ok("…原因是交易所原文(沒有標記):前面講是誰回的;沒有原因時那一行不出", /^okx ?回覆：okx GET \/account retCode=50111 invalid key$/.test(raw.box.lines[1]) && blank.box.lines.length === raw.box.lines.length - 1 && !blank.box.lines.some((x) => /回覆/.test(x)), [raw.box.lines, blank.box.lines]);
  const stale = warn("okx", "local", "zh", cs("nothing", held)), same = warn("okx", "local", "zh", cs(null, held)), olds = warn("okx", "local", "zh", (r) => { r.can_close_unbind = true; held(r); }), f3 = feats.splice(0);
  ok("帳上看得到部位時 nothing 不算數;沒列、舊機器沒有這一欄 → 照舊給平倉鈕,不記", [stale, same, olds].every((x) => !!x.box.alt) && f3.length === 0);
  // check = 紀錄可能漏了一筆成交(這個帳戶的 book_check.json 有 rows):帳本空不代表沒部位
  const bare = (r) => { r.self_ledger = true; r.last_reconcile = { ts: Date.now() / 1000, ledger: {} }; };
  const chk = warn("okx", "local", "zh", cs("check", bare)), noChk = [null, "nothing", "later"].map((s) => warn("okx", "local", "zh", cs(s, bare)));
  ok("close_state check、帳本空:給平倉鈕,標題與第一句用讀不到部位那版;沒有 check(含不認得的值)照舊直接解除", !!chk.box.alt && chk.box.alt.label === chk.tbl["tr.ub.closeGo"]
    && chk.box.title === chk.tbl["tr.ub.askTitleN"] && chk.box.lines[0] === chk.tbl["tr.ub.unreadN"] && noChk.every((x) => !x.box.alt && x.box.ok === x.tbl["tr.unbind"]), [chk.box, noChk.map((x) => x.box)]);
  const chkHeld = warn("okx", "local", "zh", cs("check", (r) => { bare(r); r.last_reconcile.ledger = { BTCUSDT: { size: 500 } }; })), chkOld = warn("okx", "local", "zh", cs("check", (r) => { bare(r); r.can_close_unbind = false; }));
  ok("…帳本有部位:照帳本列;機器不能平倉後解除:不給平倉鈕,也不是「沒部位」那個框", chkHeld.box.title === chkHeld.tbl["tr.ub.askTitle1"] && !!chkHeld.box.alt
    && !chkOld.box.alt && chkOld.box.ok === chkOld.tbl["tr.ub.keepGo"] && chkOld.box.title === chkOld.tbl["tr.ub.closedTitleN"], [chkHeld.box, chkOld.box]);
  const again = (state) => { let box = null; ctx.confirmBox = (o) => { box = o; }; vm.runInContext("trUnbind(null, null, " + JSON.stringify(state) + ")", ctx); return box; };
  warn("okx", "local", "zh", cs(null, held)); feats.length = 0;
  const g1 = again("nothing_to_close"), g2 = again("key_rejected"), f4 = feats.splice(0), T9 = vm.runInContext("STRINGS[LANG]", ctx);
  ok("按了平倉才被機器擋下:nothing_to_close → 直接解除那個框;key_rejected → 平不了那個框", !g1.alt && g1.ok === T9["tr.unbind"] && !g2.alt && g2.lines[0] === T9["tr.ub.cantBlave"] && f4.length === 0);
  warn("okx", "local", "zh", cs("check", bare)); feats.length = 0;
  const g3 = again("key_rejected"); feats.length = 0;
  ok("check 的框按了平倉、機器說平不了 → 平不了那個框,標題不寫 0 個部位", !g3.alt && g3.title === T9["tr.ub.closedTitleN"] && g3.lines[0] === T9["tr.ub.unreadN"] && g3.lines[1] === T9["tr.ub.cantBlave"], g3);
  ctx.trackFeature = saw; }
// 平倉後解除(close_then_unbind)的過場:機器回報驅動,不是畫面自己推進(spec §5:中途關頁也照樣做完)
{ const vm = require("vm");
  const cut = (n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
  const c = { Date, Math, Set, Array, String, Number, Object };
  vm.createContext(c);
  vm.runInContext(src.match(/const TR_UB_ACK_GRACE_MS = [^\n]*/)[0].replace(/^const /, "var ") + "\n" + cut("trUbMarker") + "\n" + cut("trUbMarkerOf") + "\n" + cut("trUbMarkerKey") + "\n" + cut("trMs") + "\n" + cut("trUbRow") + "\n" + src.match(/const TR_ACCT_SCOPED_RE = [^\n]*/)[0].replace(/^const /, "var ") + "\n" + cut("trAcctVenue") + "\n" + cut("trTwFutVenue") + "\n" + cut("trAcctCred") + "\n" + cut("trUbState"), c);
  const S = (env, sentAgo, ackAgo) => ({ env, ub: { id: "binance", rid: "ub1", sentAt: Date.now() - sentAgo, ackAt: ackAgo == null ? null : Date.now() - ackAgo } });
  const bound = { venues: { binance: { credentials: true } } };
  const st = (s, r) => c.trUbState(s, r);
  ok("過場:機器還在等(held:false)→ 平倉中;held → 平倉失敗;那一家不見了 → 解除完成;別的 request_id 不算",
    st(S("local", 1000, 500), Object.assign({ unbind_after_close: { request_id: "ub1", venues: ["binance"], held: false } }, bound)) === "run"
    && st(S("local", 1000, 500), Object.assign({ unbind_after_close: { request_id: "ub1", venues: ["binance"], held: true, why: "unclosed" } }, bound)) === "fail"
    && st(S("local", 1000, 500), Object.assign({ unbind_after_close: { request_id: "other", venues: ["okx"], held: true } }, bound)) === "run"
    && st(S("local", 1000, 500), { venues: {} }) === "done");
  { const s1 = S("local", 1000, 500), r1 = Object.assign({ unbind_after_close: { request_id: "fromWeb", venues: ["binance"], held: true, why: "unconfirmed" },
      last_flatten: { request_id: "fromWeb", unconfirmed: ["TXF"] } }, bound);
    ok("這一家的等待紀錄不比 request_id(重開前、另一個表面發起的也是它):接上那一筆的狀態與結果(設計稽核 M1)",
      st(s1, r1) === "fail" && s1.ub.rid === "fromWeb" && s1.ub.lf === r1.last_flatten); }
  const tick = cut("trUbTick"), ubSrc = cut("trUbShow"), unb = cut("trUnbind"), mk = cut("trUbMark");
  ok("重開 app／重載:記憶體沒有這一筆但回報有這一家的等待紀錄 → 從回報接回 ④ 或 ⑤(清單退回現有部位)",
    /if \(!S\.ub\) \{[\s\S]*trUbMarkerOf\(r, id\)[\s\S]*state: m\.held \? "fail" : "run"/.test(tick));
  ok("②→④ 不閃:平倉並解除與重新平倉的次鈕都 stay(原地換內容);confirmBox 的 alt.stay 不關框",
    /alt: \{ label: t\("tr\.ub\.closeGo"\), danger: true, stay: true/.test(unb) && /alt: trHlNoSign\(trReport\(\) \|\| \{\}, u\.id\) \? null : \{ label: t\("tr\.ub\.retryGo"\), danger: true, stay: true/.test(ubSrc)
    && /if \(delCtx && delCtx\.altStay\) \{ if \(go\) go\(\); return; \}/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8")));
  ok("④ 焦點在「平倉中…」;④⑤ 關框後焦點回頁面上的〔解除綁定〕(關框那一刻才找那顆鈕)",
    /focus: "del-ok"/.test(ubSrc) && (ubSrc.match(/opener: TR_UB_OPENER/g) || []).length === 2 && /const b = \$\("tr-unbind"\) \|\| \(TR\.ub && \$\("macct-ub-" \+ TR\.ub\.id\)\) \|\| \$\("tr-tab-set"\)/.test(src));
  ok("④ 平倉中:〔啟動下單〕停用、title 講原因(機器端也拒整機 resume;稽核 closeout3 S2);頁首沒有〔解除暫停〕(Wei 12-15 裁示 8)",
    /if \(ubRun\) b\.disabled = true;/.test(src) && /b\.title = zv\.off \? "" : ubRun \? t\("tr\.ub\.runLine"\)/.test((cut("trPaintHeadText") + cut("trPaintHead")))
    && !/tr-go-rel|trPaintGoRel/.test(src));
  ok("每一態都帶帳戶記號(真錢／模擬)、標題換行不截;① 也走它",
    /o\.mark = t\(paper \? "tr\.mode\.paper" : "tr\.mode\.real"\)/.test(mk) && /o\.wrapTitle = true/.test(mk) && /confirmBox\(trUbMark\(\{ title: named\(t\("tr\.unbind"\)\)/.test(unb));
  ok("送出去夠久了機器沒有這一筆、金鑰還在 → 不一直轉圈,當平倉失敗;雲端回報慢,等得比本機久",
    st(S("local", 60000, 30000), bound) === "fail" && st(S("cloud", 60000, 30000), bound) === "run" && st(S("cloud", 200000, 120000), bound) === "fail");
  const sh = cut("trUbShow");
  ok("平倉失敗那一態:有未確認的單時「重新平倉並解除」停用並指到原因句(群益自動新平倉會反手);主鈕仍是自己處理並解除",
    /disabled: hasUnconf, why: hasUnconf \? "ub-unconf" : null/.test(sh) && /ok: t\("tr\.ub\.keepGo"\), onOk: \(\) => trUbKeep\(S, u\.id, u\.multi\)/.test(sh));
  ok("解除與平倉後解除:回報 unbind_clears_book 為 true 才帶 clear_book(畫面決定清不清,同框裡那句後果)",
    /const clear = \(trReport\(\) \|\| \{\}\)\.unbind_clears_book === true \? \{ clear_book: true \} : \{\};/.test(src)
    && /"credentials_remove", \{ env: trEnvNames\(id\), \.\.\.clear \}/.test(src)
    && /request_id: rid, \.\.\.\(\(trReport\(\) \|\| \{\}\)\.unbind_clears_book === true \? \{ clear_book: true \} : \{\}\)/.test(src)
    && /const clearBookArg = \(host\) =>[\s\S]{0,200}unbind_clears_book === true \? \{ clear_book: true \} : \{\}/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")));
  { const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    ok("這台電腦統一／群益開通中、改選別家:連接框鈕正上方講會取消那家的開通(cx.cancelSetup);雲端照舊講目的地",
    /function cxSetupWip\(\) \{[\s\S]{0,200}trSetupOnly\(st\)[\s\S]{0,120}trPresWip\(r, id\) \|\| trCaplWip\(r, id\)/.test(src)
    && /const wip = !cloud && picked \? cxSetupWip\(\) : null, cancels = !!wip && venue !== wip;/.test(src)
    && /cancels \? trUbSay\("cx\.cancelSetup", \{ venue: trPadLatin\(trVenueLabel\(wip, true\)\) \}\)/.test(src));
  ok("綁定(credentials)一律不帶 clear_book:換綁擠掉的那家畫面沒講,帳本不動(Wei 11-06)",
      /send\("credentials", Object\.assign\(\{ env \}, extra \|\| \{\}\), \{ trusted: true \}\)/.test(mainSrc) && /ownedSend\(owner\)\("credentials", args, built\.secrets/.test(mainSrc) && !/clear_book/.test((/function cloudConnectArgs\([\s\S]*?\n\}/.exec(mainSrc) || [""])[0])
      && /cmd === "credentials_remove" \? \{ \.\.\.args, \.\.\.clearBookArg\(cloudHost\(\)\) \} : args/.test(mainSrc)
      && !/"credentials", \{ env: \{ PAPER_API_KEY[^\n]*clear_book/.test(src)); }
  { const cl = cut("trUbClose"), arg = vm.runInContext("(" + cut("trUbStateArg") + ")", c), ms = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    ok("平倉後解除:回報有 close_state 那一欄才帶 close_state: true(舊機器不收這個參數);主行程那三家同一條;機器答的兩個新結果回到框裡、不當錯誤",
      arg({ close_state: {} }).close_state === true && [null, {}, { close_state: null }, { close_state: true }].every((r) => !("close_state" in arg(r))) && /\.\.\.trUbStateArg\(trReport\(\)\) \}/.test(cl)
      && /\.\.\.clearBookArg\(h\), \.\.\.closeStateArg\(h\) \}/.test(ms) && /const closeStateArg = \(host\) =>[^\n]*typeof r\.close_state === "object" \? \{ close_state: true \} : \{\}/.test(ms)
      && /state === "nothing_to_close" \|\| state === "key_rejected"\) \{ trPollSoon\(300\); if \(u\.box\) trUnbind\(/.test(cl)); }
  ok("平倉失敗那一態也講接回同一帳戶的後果(keepRejoin),只在機器解除就清帳本時",
    /if \(\(trReport\(\) \|\| \{\}\)\.unbind_clears_book === true\) lines\.push\(t\("tr\.ub\.keepRejoin"\)\)/.test(sh));
  ok("平倉失敗的標題只數沒成交的(只有未確認時用不帶數字的 failTitleN);「回覆」那行只放 last_flatten.reply(券商真的回的話),不放我們自己的 msg",
    /const n = unclosed\.size - \(unclosed\.has\("\*"\) \? 1 : 0\)/.test(sh) && /title: n > 0 \? trUbTitle\("tr\.ub\.failTitle", n\) : t\("tr\.ub\.failTitleN"\)/.test(sh)
    && /if \(lf\.reply\) lines\.push/.test(sh) && !/lf\.msg/.test(sh));
  const mainSrc2 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const mc = {}; vm.createContext(mc);
  vm.runInContext("var _forgetWhenGone = {};\n" + (() => { const i = mainSrc2.indexOf("function forgetWhenGone("); let d = 0; for (let k = mainSrc2.indexOf("{", i); ; k++) { if (mainSrc2[k] === "{") d++; else if (mainSrc2[k] === "}" && --d === 0) return mainSrc2.slice(i, k + 1); } })(), mc);
  let forgot = 0; mc._forgetWhenGone.president = () => { forgot++; };
  mc.forgetWhenGone({ venues: { president: { credentials: true } } });
  const keptWhileBound = forgot === 0;
  mc.forgetWhenGone({ venues: {} });
  ok("統一／群益本機平倉後解除:回報裡那一家還在就不丟存的帳密;不見了才丟,而且只丟一次",
    keptWhileBound && forgot === 1 && (mc.forgetWhenGone({ venues: {} }), forgot === 1)
    && /if \(o && o\.close === true\) return unbindAfterClose\("president"/.test(mainSrc2) && /if \(o && o\.close === true\) return unbindAfterClose\("capital"/.test(mainSrc2)); }
(async () => {
  const c0 = src.indexOf("async function trRun("), c1 = src.indexOf("\nfunction trPaintHead()");
  if (c0 < 0 || c1 < 0) throw new Error("找不到 trRun");
  var TR = { pending: null }, TR_CONFIRM_MS = 60000, alerts = [];
  var trAlert = (x) => { if (x) alerts.push(x); }, trPaint = () => {}, trPollSoon = () => {}, t = (k) => k, trStopText = (p, x) => x, trWholeInSay = () => "", trWholeInParts = () => null;   // 頁首寫哪一句在 check_shell_macct_pending
  var trSendError = (res, kind) => kind + ":" + trErrorKind(res && res.error);
  var trAcctList = () => [];
  for (const n of ["trPendState", "trOver", "trCloseSaid", "trCloseMissed", "trCloseNot", "trHaltSnap", "trUnsureText", "trHaltNot"]) eval(src.slice(src.indexOf("\nfunction " + n + "("), src.indexOf("\n}", src.indexOf("\nfunction " + n + "(")) + 2).replace("\nfunction " + n, n + " = function"));
  var trNotOwner = eval("(" + /^function trNotOwner[^\n]*/m.exec(src)[0] + ")"), trOwnerEp = eval("(" + /^function trOwnerEp[^\n]*/m.exec(src)[0] + ")"), trOwnPausedMark = eval("(" + /^function trOwnPausedMark[^\n]*/m.exec(src)[0] + ")");
  eval(src.slice(c0, c1).replace("async function trRun", "trRun = async function"));
  let sent = 0, seenPending = null; const rels = [];
  const slow = () => { sent++; seenPending = TR.pending && TR.pending.want; return new Promise((r) => { rels.push(r); }); };
  const p1 = trRun("halted", [slow]);
  ok("S3 指令送出的當下 pending 已經掛上(鈕已是過場態)", seenPending === "halted");
  await trRun("running", [slow]);
  ok("S3 在途時再按「啟動」:不送第二個指令(那個重複送就是真的多開一次倉)", sent === 1);
  /* 規格 §1.3(Wei 拍板):緊急停止**不可以**被自己的過場態鎖住——前一個指令還在路上不是「不能停」的理由。
     重複送 halt 是安全的:api 那邊 halt 有自己的速率桶,本機 daemon 沒跑時照樣排隊(daemon.js:149),
     而同一次動作的重試沿用同一顆 request_id(trSend),不會變成兩顆。 */
  const p2 = trRun("halted", [slow]);
  ok("S3 在途時再按「暫停」:照送得出去", sent === 2 && TR.pending && TR.pending.want === "halted");
  rels.forEach((r) => r({ ok: true })); await p1; await p2;
  ok("S3 成功:pending 留著等狀態檔", TR.pending && TR.pending.want === "halted" && alerts.length === 0);
  TR.pending = null; await trRun("halted", [async () => ({ ok: false, error: "TIMEOUT" })]);
  ok("S3/S2 確定沒執行:pending 拿掉、暫停專用那句", TR.pending === null && alerts.pop() === "stop:undelivered");
  await trRun("running", [async () => ({ ok: false, error: "TIMEOUT" })]);
  ok("S2 啟動沒成功不走暫停那句(不說「它還在交易」)", alerts.pop() === "start:undelivered");
  await trRun("halted", [async () => ({ ok: false, error: "UNKNOWN_RESULT" })]);
  ok("S2 結果不明:pending 留著看狀態、說結果不明", TR.pending && TR.pending.unknown === true && alerts.pop() === "tr.cmdUnknown");
  TR.pending = null; let second = 0;
  await trRun("running", [async () => ({ ok: false, error: "X" }), async () => { second++; return { ok: true }; }]);
  ok("第一步失敗:後面的步驟(restart_reconciler)不送", second === 0 && TR.pending === null);

  /* 稽核 B-3:暫停側的鈕永遠可按,所以 ack 窗(最長 20 秒)之內按第二次是正常操作。那時 reqIds 還沒寫進去
     (要等第一趟回來),再送一次會鑄出**第二顆** request_id——雲端排兩筆、本機 daemon.js:128 每次都鑄新 id 根本
     沒有去重,兩邊都變成 close_all 跑兩次(每一筆各起一支 flatten)。在途時把同一趟的結果交給第二個呼叫端。 */
  { const s0 = src.indexOf("async function trSend("), s1 = src.indexOf("async function trRun(");
    if (s0 < 0 || s1 < 0 || s0 > s1) throw new Error("找不到 trSend");
    eval(src.slice(s0, s1).replace("async function trSend", "trSend = async function"));
    eval(src.slice(src.indexOf("function trEvOld("), src.indexOf("\n", src.indexOf("function trEvOld("))).replace("function trEvOld", "trEvOld = function"));
    let calls = 0; const rel = [], rids = [];
    const bag = { reqIds: {}, sending: {}, api: { tradeSend: (cmd, args, rid) => { calls++; rids.push(rid); return new Promise((r) => rel.push(r)); } } };
    const a = trSend(bag, "close_all", {}), b = trSend(bag, "close_all", {});
    ok("B-3 在途時第二次按同一顆指令:不再送一次(不會有第二顆 request_id 在飛)", calls === 1 && rel.length === 1);
    rel[0]({ ok: true });
    ok("B-3 兩個呼叫端拿到的是同一趟的結果", (await a) === (await b));
    const c3 = trSend(bag, "close_all", {});
    ok("B-3 飛完了就放開(下一次按照樣送得出去)", calls === 2 && rel.length === 2);
    rel[1]({ ok: true }); await c3;
    ok("B-3 在途標記不會留下來(留著的話這顆指令就永遠送不出去了)", Object.keys(bag.sending).length === 0 && rids.join() === ",")
    ;
    // e2e 0.1.8 #76:指令成功 = 事件流多一筆,總覽的 60 秒快取要作廢(不然剛按完啟動,事件清單還停在上一次)
    const ovBag = (res) => ({ reqIds: {}, sending: {}, ov: { at: 12345 }, api: { tradeSend: async () => res } });
    const okBag = ovBag({ ok: true }), badBag = ovBag({ ok: false, error: "DAEMON_DOWN" });
    await trSend(okBag, "resume_wait", {}); await trSend(badBag, "resume_wait", {});
    ok("#76 指令成功:總覽快取作廢(下一次畫就重讀事件);失敗不動", okBag.ov.at === 0 && badBag.ov.at === 12345
      && /if \(!TR\.ov\.curve \|\| \(TR\.ov\.at \|\| 0\) < Date\.now\(\) - 60000\) \{ TR\.ov\.at = Date\.now\(\); trLoadCurve\(\); \}/.test(src)); }

  /* 稽核 B-4:暫停側可重入 → 舊的那一趟回來時,不可以把**還在飛的那一次**的過場態清掉,
     更不可以寫出「暫停沒送到、去交易所撤 key」——那一趟其實正要執行。 */
  { TR.pending = null; alerts.length = 0;
    const rel2 = [], slow2 = () => new Promise((r) => rel2.push(r));
    const q1 = trRun("halted", [slow2]); const first = TR.pending;
    const q2 = trRun("halted", [slow2]); const second2 = TR.pending;
    rel2[0]({ ok: false, error: "OFFLINE" }); await q1;
    ok("B-4 舊的那一趟回來:不清掉新的 pending、不寫假的「沒送到」", TR.pending === second2 && second2 !== first && alerts.length === 0);
    rel2[1]({ ok: true }); await q2;
    ok("B-4 新的那一趟自己收(pending 留著等狀態)", TR.pending === second2 && !second2.unknown); }

  /* spec-desktop-start-pending-stop §1.2:本機兩步啟動(resume → restart_reconciler)在第一步還沒回來時被暫停蓋掉,
     第二步不送——多一個沒人要的指令,而且讓「暫停」之後緊接著冒出「對帳器重新啟動」。 */
  { TR.pending = null; alerts.length = 0;
    const relS = [], stepCalls = [];
    const s1 = (S) => { stepCalls.push("resume"); return new Promise((r) => relS.push(r)); };
    const s2 = async () => { stepCalls.push("restart_reconciler"); return { ok: true }; };
    const qs = trRun("running", [s1, s2], "resume");
    const qh = trRun("halted", [async () => { stepCalls.push("halt"); return { ok: true }; }], "halt");
    relS[0]({ ok: true }); await qs; await qh;
    ok("啟動被暫停蓋掉:第二步(restart_reconciler)不送", stepCalls.join() === "resume,halt", stepCalls.join());
    TR.pending = null; stepCalls.length = 0;
    await trRun("running", [async () => { stepCalls.push("resume"); return { ok: true }; }, s2], "resume");
    ok("陽性對照:沒被蓋掉的啟動兩步都送", stepCalls.join() === "resume,restart_reconciler"); }

  /* 稽核 R2-1(Wei 拍):**平倉那趟的結果永遠要講,不管後來誰蓋了 pending**。close_all 跟 halt 共用 want:"halted"
     這個槽——先按平倉再按暫停,暫停收斂、鈕變「啟動」,而平倉其實沒送出去、部位還在;B-4 的守衛不能把這一句吞掉。 */
  { TR.pending = null; alerts.length = 0;
    const rel3 = [], slow3 = () => new Promise((r) => rel3.push(r));
    const q1 = trRun("halted", [slow3], "close_all"); const q2 = trRun("halted", [slow3], "halt"); const cur = TR.pending;
    rel3[0]({ ok: false, error: "TIMEOUT" }); await q1;
    ok("R2-1 ① 平倉被暫停蓋掉、平倉回沒送到:紅字照出、現在的 pending(暫停那顆)不動", alerts.pop() === "stop:undelivered" && TR.pending === cur && cur.cmd === "halt");
    rel3[1]({ ok: true }); await q2;
    TR.pending = null; alerts.length = 0;
    const q3 = trRun("halted", [slow3], "close_all");
    TR.pending = null;   // 暫停先收斂:trPendingCheck 把 pending 清掉了
    rel3[2]({ ok: false, error: "TIMEOUT" }); await q3;
    ok("R2-1 ② 暫停先收斂清掉 pending、平倉才回 TIMEOUT:一樣要講,而且不把已經清掉的 pending 扶回來", alerts.pop() === "stop:undelivered" && TR.pending === null);
    TR.pending = null; alerts.length = 0;
    const q4 = trRun("halted", [slow3], "halt"); trRun("halted", [slow3], "halt");
    rel3[3]({ ok: false, error: "TIMEOUT" }); await q4;
    ok("R2-1 對照:被蓋掉的是 halt 就照 B-4 不講(halt 冪等,新的那趟會自己講)", alerts.length === 0); }

  /* ── S4 雲端填金額(spec-desktop-cloud-s4)── */
  { const B = 1_800_000_000;   // ack 當下那份報告的時間(主機的秒)
    ok("S4 §3.2 報告對上送出的那一份 = same(兩邊取到小數兩位)", trSentSettled({ a: 1500, b: 0 }, { a: 1500.001, b: 0 }, 1000) === "same");
    // 網頁 2149bbe8 的時間軸:ack 之後第一筆回報 reported_at = 按儲存那一秒、金額還是舊的;主機約 10 秒後才套用
    const tl = [[2000, { a: 900 }], [5000, { a: 900 }], [12000, { a: 1500 }]].map(([ms, rep]) => trSentSettled({ a: 1500 }, rep, ms));
    ok("時間軸重現:ack 後 2 秒、5 秒來的回報金額還是舊的 → wait(不再因為報告比 ack 當下新就放行、格子不跳回舊值);12 秒主機套用 → same", J(tl) === J(["wait", "wait", "same"]), J(tl));
    ok("30 秒內只有金額相符才放開;30 秒到了還不符 → timeout(改顯示回報值、提示主機還沒套用)", trSentSettled({ a: 1500 }, { a: 900 }, 29999) === "wait" && trSentSettled({ a: 1500 }, { a: 900 }, 30000) === "timeout");
    // 存之前的值(before = { a: 900 }):回報 = 剛存的 → same;= 存之前的 → 等(主機還沒套用);跟兩者都不同 → changed(別處改過,立刻放開、不講主機還沒套用)
    const BF = { a: 900 };
    ok("三分法:回報 = 剛存的值 → same;= 存之前的值 → wait(30 秒到了 timeout);兩者都不同(別處改了)→ changed;比對取到小數兩位、key 要一樣",
      trSentSettled({ a: 1500 }, { a: 1500.004 }, 1000, BF) === "same" && trSentSettled({ a: 1500 }, { a: 900.001 }, 1000, BF) === "wait" && trSentSettled({ a: 1500 }, { a: 900 }, 30000, BF) === "timeout"
      && trSentSettled({ a: 1500 }, { a: 1200 }, 1000, BF) === "changed" && trSentSettled({ a: 1500 }, { a: 900, b: 0 }, 1000, BF) === "changed" && trSentSettled({ a: 1500 }, { a: 1200 }, 1000, null) === "wait");
    ok("changed 不記 notApplied(只有 timeout 才講主機還沒套用);存檔時記下存之前的值(0.1.26 起只剩儲存一條存檔路徑,送出前記)",
      /if \(v === "timeout"\) \{ C\.notApplied = pinned; C\.notAppliedCt = pinnedCt; C\.notAppliedAcct = pinnedAcct; \}/.test(src) && (src.match(/S\.sentBefore = \(S\.allocInflight \|\| \{\}\)\.before \|\| null;/g) || []).length === 2 && /trSentSettled\(C\.sent, amts, now - \(C\.sentAt \|\| now\), C\.sentBefore, ctOk\)/.test(src));
    // 稽核 P1(同網頁 987321f9):只換合約、口數不變時,金額第一份就相同——回報的合約還是舊的就繼續等,不算套用
    ok("只換合約、口數不變:金額對上但回報合約還是舊的(ctOk false)→ wait,30 秒到了 timeout;合約也對上 → same",
      trSentSettled({ a: 1 }, { a: 1 }, 1000, { a: 1 }, false) === "wait" && trSentSettled({ a: 1 }, { a: 1 }, 30000, { a: 1 }, false) === "timeout" && trSentSettled({ a: 1 }, { a: 1 }, 1000, { a: 1 }, true) === "same"
      && /const ctOk = !ctSent \|\| Object\.keys\(ctSent\)\.every\(\(n\) => trCtReported\(rep, n, C\.list\) === ctSent\[n\]\);/.test(src));
    ok("S4 §3.2 key 集合不同就不是 same(amounts 整份覆蓋,少一個 key = 移出組合)",
      trSentSettled({ a: 1500 }, { a: 1500, b: 0 }, 1000) === "wait" && trSentSettled({ a: 1500, b: 0 }, { a: 1500 }, 1000) === "wait");
    ok("trSentCheck:timeout 時記 notApplied、儲存列講 tr.cloud.notApplied;之後報告對上剛存的那份就收掉;新的一次儲存清掉",
      /if \(v === "timeout"\) \{ C\.notApplied = pinned; C\.notAppliedCt = pinnedCt; C\.notAppliedAcct = pinnedAcct; \}/.test(src) && /if \(cloud && trNotAppliedHere\(\) && !dirty && TR\.save !== "failed"\) \{ bar\.appendChild\(trEl\("span", "txt", t\("tr\.cloud\.notApplied"\)\)\); return; \}/.test(src)
      && /if \(trSentSettled\(C\.notApplied, trSentRepOf\(rep0, C\.notAppliedAcct\), 0, null, ctOk0\) === "same"\)/.test(src) && (src.match(/S\.notApplied = null; S\.notAppliedAcct = null; S\.sentBefore = \(S\.allocInflight \|\| \{\}\)\.before \|\| null; S\.save = "sent";/g) || []).length === 2
      && /before: \[trSentBeforeOf\(S, a\)\]\.concat\(was \? \[was\.col\]\.concat\(was\.before\) : trSentPrior\(S, a\)\)/.test(src) && /for \(const step of steps\) \{[\s\S]*?trAllocSend\(S, poA, sp \? null : sentDraft\);/.test(src));
    // 網頁稽核 r5 P1-A:換合約又改口數分兩步送(第一步 a: 4 換算口數＋新合約,第二步 a: 6),回報等於第一步的中間值 → 還在等,不是「別處改過」
    ok("分兩步存:回報 = 第一步的中間值 → wait(不誤判成別處改過);= 存之前的值 → wait;= 最終值 → same;都不是 → changed",
      trSentSettled({ a: 6 }, { a: 4 }, 1000, [{ a: 1 }, { a: 4 }]) === "wait" && trSentSettled({ a: 6 }, { a: 1 }, 1000, [{ a: 1 }, { a: 4 }]) === "wait"
      && trSentSettled({ a: 6 }, { a: 6 }, 1000, [{ a: 1 }, { a: 4 }]) === "same" && trSentSettled({ a: 6 }, { a: 9 }, 1000, [{ a: 1 }, { a: 4 }]) === "changed");
    ok("S4 §3.4 底稿用送出的那一份:沒改的格子送的是上一次送出的值", J(trAmountsToSend(["a", "b"], { a: 1500, b: 800 }, { b: 1000 })) === J({ a: 1500, b: 1000 }));
    // 稽核 #1(真錢):api 讀不到清單時回空陣列 → 外殼不可以因此把整個組合移出。第五個參數是清單上的名字(trListNames)
    const stored1 = { momo: 1500, trend: 800 };
    ok("#1 雲端、清單空、組合有金額:送出內容仍帶全部 key(不會變成 {})", J(trSendAmounts("cloud", [], stored1, {}, [])) === J(stored1));
    ok("#1 雲端、清單只剩一支:另一支(清單找不到)照樣帶著,不推論移出", J(trSendAmounts("cloud", ["momo"], stored1, { momo: 2000 }, ["momo"])) === J({ momo: 2000, trend: 800 }));
    ok("picker:雲端清單找得到、只是被取消勾選的 = 移出(不再被當成讀不到帶回去)", J(trSendAmounts("cloud", ["momo"], stored1, {}, ["momo", "trend"])) === J({ momo: 1500 })
      && J(trHidden(["momo"], stored1, ["momo", "trend"])) === J([]) && J(trHidden(["momo"], stored1, ["momo"])) === J(["trend"]));
    ok("這台電腦:表上沒列的就是取消勾選的 = 移出組合(清單可信,不帶 keep)", J(trSendAmounts("local", ["momo"], stored1, {}, ["momo", "trend"])) === J({ momo: 1500 }) && J(trSendAmounts("local", ["momo"], stored1, {}, [])) === J({ momo: 1500 }));
    ok("#1 雲端清單空 + 組合有金額 = 不算載入(不給存);空組合的空清單才算", trCloudListOk(true, [], stored1) === false && trCloudListOk(true, [], {}) === true
      && trCloudListOk(true, [{ name: "momo" }], stored1) === true && trCloudListOk(false, [{ name: "momo" }], stored1) === false);
    // 稽核 #2:收斂 / 逾時只換啟動暫停那一組的 request_id
    const ids = { halt: "1", close_all: "2", resume: "3", resume_wait: "4", amounts: "A", update: "U", restart_reconciler: "R" };
    trClearRunIds(ids);
    ok("#2 收斂時只清 halt / close_all / resume / resume_wait,amounts / update / restart_reconciler 留著", J(ids) === J({ amounts: "A", update: "U", restart_reconciler: "R" }));
    // S4 §4 ④:request_id 綁內容
    ok("④ 內容 key 與順序無關、改一個數字就不同", trAmountsKey({ a: 1, b: 2 }) === trAmountsKey({ b: 2, a: 1 }) && trAmountsKey({ a: 1, b: 2 }) !== trAmountsKey({ a: 1, b: 3 }));
    ok("M1 表上沒列出、存量裡有的那幾支 = 表下「有 N 支讀不到」的 N", J(trHidden(["momo"], { momo: 1, trend: 2, x: 0 })) === J(["trend", "x"]) && trHidden(["a"], {}).length === 0);
    ok("L1 已有組合跡象(對帳跑過 / 有排程)卻沒有 amounts = 讀不到設定,不給存;新機兩個訊號都沒有 = 照樣能第一次存",
      trCfgUnread({ config: {}, last_reconcile: { at: 1 } }) === true && trCfgUnread({ config: null, scheduled: ["a"] }) === true
      && trCfgUnread({ config: {}, last_reconcile: null, scheduled: [] }) === false && trCfgUnread({ config: { amounts: {} }, last_reconcile: { at: 1 } }) === false
      && trCfgUnread({ config: {}, scheduled: null }) === false && trCfgUnread(null) === false);
    ok("L3 主機設定裡不合法的值挑得出來(非數字 / 負數 / 超過上限);合法的不挑",
      J(trBadStored({ a: 1, b: "x", c: -1, d: 2e9, e: NaN, f: 0 })) === J(["b", "c", "d", "e"])); }
  { const tsrc = src;
    const fnOf = (name) => { const i = tsrc.indexOf("function " + name + "("); if (i < 0) return ""; const j = tsrc.indexOf("\nfunction ", i + 1), k = tsrc.indexOf("\nasync function ", i + 1);
      return tsrc.slice(i, Math.min(j < 0 ? Infinity : j, k < 0 ? Infinity : k)); };
    const tbl = fnOf("trAmountTable");
    // §4:request_id 綁內容不綁指令名——改一格 / 還原都要換掉,不然 429 之後改了數字再存,api 當成重送、新數字永遠不會套用
    ok("S4 §4 輸入框的 input 事件清掉 reqIds.amounts", /inp\.addEventListener\("input", \(\) => \{[\s\S]*?delete TR\.reqIds\.amounts;/.test(tbl));
    ok("S4 §4 還原也清掉 reqIds.amounts", /rv\.addEventListener\("click", \(\) => \{[^\n]*delete TR\.reqIds\.amounts;/.test(tbl));
    ok("S4 §4 雲端存檔走 trSend(單飛 + request_id 沿用),不直叫 tradeSend", /cloud \? await trSend\(S, "amounts", step, null, undefined, owner\)/.test(fnOf("trCfOpen")));
    ok("S4 §1.1 ① 讀不到新狀態不給存:儲存鈕 disabled、儲存函式也擋", /sv\.disabled = saveOff\(\);/.test(tbl)
      && /if \(cloud && \(!\(S\.st && S\.st\.alive\) \|\| trCfgUnread\(trReport\(\)\)\)\) return;/.test(fnOf("trCfOpen")));
    ok("S4 §1.1 ② 雲端清單走 trCloudListOk(strategies_ok + 空清單有金額不算)", /C\.listLoaded = trCloudListOk\(C\.st && C\.st\.cloud && C\.st\.cloud\.strategies_ok, C\.list,/.test(tsrc) && !/C\.listLoaded = true/.test(tsrc));
    ok("#1 存檔走 trSendAmounts(依視角);④ 雲端送出前內容變了就換 request_id", /sending = inp \? sendingNow\(\) : trSendAmounts\(S\.env, names\.filter\(\(n\) => blankNew\.indexOf\(n\) < 0\), /.test(fnOf("trCfOpen"))
      && /if \(S\.reqFor\.amounts !== key\) delete S\.reqIds\.amounts;/.test(fnOf("trCfOpen")));
    ok("L3 雲端表下合計與確認框同口徑(看不見但照送的那幾支也算);讀不到設定時儲存函式也擋",
      /const am = cloud \? trSendAmounts\("cloud", names, stored, TR\.edits, trListNames\(\)\) : trCurrentAmounts\(names, stored, TR\.edits\);\n(?:\s*\/\/[^\n]*\n)?\s*const zt = trZoneSum\(am, eq, null, trAsSaved\(\(\) => trOrderAmounts\(am\)\), \{ vid: trPoVenue\(\), unit: trPoUnit\(\) \}\)/.test(tbl)
      && /if \(cloud && \(!\(S\.st && S\.st\.alive\) \|\| trCfgUnread\(trReport\(\)\)\)\) return;/.test(fnOf("trCfOpen")));
    { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      const app = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.css"), "utf8");
      { // 鎖住的樣式(.chat-input.is-locked)只給長時間不能輸入的 gate;loading 那幾秒 textarea 照樣停用、框不換(設計複審裁 5)
        const ep = fnOf("envPaint"), m = ep.match(/\$\("ta"\)\.closest\("\.chat-input"\)\.classList\.toggle\("is-locked", ([^;]+)\);/);
        const cond = m ? new Function("inGate", "kind", "return !!(" + m[1] + ");") : null;
        const kinds = ["loading", "signedOut", "unreach", "none", "starting", "stopped", "running"];
        const gateOf = (k) => k !== "running" && k !== "stopped";   // = envCloudGated
        const got = cond ? kinds.map((k) => [k, cond(gateOf(k), k), cond(false, k)]) : [];
        ok("envPaint:雲端 gate 掛 .is-locked、loading 不掛、不在 gate(或本機視角)一律拿掉;textarea 停用照舊跟著 inGate",
          !!cond && got.every(([k, onGate, off]) => onGate === (k !== "loading" && gateOf(k)) && off === false) && /\$\("ta"\)\.disabled = inGate;/.test(ep)
          && ep.indexOf('classList.toggle("is-locked"') < ep.indexOf("if (gate) {"), JSON.stringify(got)); }
      ok("spec-desktop-005 §2:雲端輸入框不再鋪灰底、不另設 placeholder 色——兩個視角同一個 --ink-3(灰底上 --ink-3 過不了 AA)",
        !/data-env="cloud"\][^{]*\.chat-input/.test(css) && !/data-env="cloud"\][^{]*\.chat-input/.test(app)
        && /\.chat-input textarea::placeholder \{ color: var\(--ink-3\); \}/.test(app) && !/\.ho-down/.test(css)); }
    { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      const blk = (w) => { const m = css.match(new RegExp("@container \\(max-width: " + w + "px\\) \\{([\\s\\S]*?)\\n\\}")); return m ? m[1] : ""; };
      const c700 = blk(700), c520 = blk(520), iCf = css.indexOf(".pf-tbl.cf-apply td.na {"), iPend = css.indexOf(".pf-tbl td.na.pending { color: var(--ink-3); }");
      ok("0.1.26 稽核 M1:中欄 ≤700 投資組合多空並列拆兩行、中點收掉、標的格可換行(不再只等 ≤520,預設 1280 寬會橫捲)",
        /\.pf-tbl td\.pos \.pos-main\.split \{ display: inline-grid; justify-items: end; \}/.test(c700) && /\.pf-tbl td\.pos \.pos-main\.split \.sep \{ display: none; \}/.test(c700)
        && /\.pf-tbl td\.c-sym \{ white-space: normal; \}/.test(c700) && !/pos-main\.split/.test(c520) && /\.pf-tbl \.c-sym \{ display: none; \}/.test(c520), J([c700.length, c520.length]));
      ok("0.1.26 稽核 M4:「主機版本較舊」那句(td.na.pending)用 --ink-3,排在 td.na 的 greyDark 之後才蓋得過;「—」(td.na)維持停用灰 --ink-disabled(套用金額表 cf-apply 0.1.27 退場)",
        iCf < 0 && iPend > css.indexOf(".pf-tbl td.na { color: var(--ink-disabled); }") && /\.pf-tbl td\.na \{ color: var\(--ink-disabled\); \}/.test(css));
      ok("0.1.26 稽核 M3:投資組合列標的格不是 td.sym(mono),跟台指期一樣走 sname(sans);單一代號列照舊 sym",
        /\.pf-tbl td\.sym, [^{]*\{ font-family: var\(--font-mono\)/.test(css) && !/\.sname[^{]*\{[^}]*font-family: var\(--font-mono\)/.test(css)
        && /trEl\("td", \(txf \|\| isC \? "sname" : "sym"\) \+ " c-sym"\)/.test(fnOf("trAmountTable"))); }
    { const tp = fnOf("trAmountTable");
      ok("units §8 金額表 Type C 列:標的欄與名稱下那一小行寫 成分代號(trTypeCLabel)、還沒算過寫「—」+ tr.typecPending;部位格多空並列直接寫兩邊(trPaintPosCell 的 split),不再有 tr.grossTip 的 title",
        /const symText = isC \? \(tcl \? tcl\.text : "—"\) : txf \? t\(txf\.prod\) : sym \|\| "—";/.test(tp)
        && /symInto\(trEl\("span", "sub-sym" \+ \(isC \|\| txf \? "" : " mono"\)\)\); if \(symTip\) sub\.title = symTip;/.test(tp) && /const symTd = symInto\(trEl\("td", \(txf \|\| isC \? "sname" : "sym"\) \+ " c-sym"\)\); if \(symTip\) symTd\.title = symTip;/.test(tp)
        && /else \{ host\.append\(symText\);/.test(tp)
        && /trPaintPosCell\(tgt, a, pos, tc, \{ noSig, notYet: notYet \|\| cNotYet, txf, sentOn, clamped: paperShort \? "paper" : \(tc && tc\.clamped\) \|\| null, unread: trPoUnread\(TR, trReport\(\)\) \}\);/.test(tp)
        && /if \(tc\.long && tc\.short\) \{ main\.classList\.add\("split"\);/.test(fnOf("trPaintPosCell")) && !/tr\.grossTip/.test(tsrc)); }
    const tp = fnOf("trAmountTable");
    ok("查證 #1 接線:輸入與離開欄位都走 parse(口數列 trParseLots);最小進場額那句口數列不掛;確認框口數列列「N 口商品」(策略列與標的列都是;框裡不再有合計列,canon 確認 modal 只列會變的)",
      /const parse = \(s\) => \(txf \? trParseLots\(s\) : trParseAmount\(s\)\);/.test(tp) && /const v = parse\(inp\.value\);/.test(tp) && /inp\.value = blank \? "" : trFmt\(parse\(inp\.value\)\)/.test(tp)
      && /if \(gate != null && !txf\)/.test(tp)
      && /if \(sp\) dd\.appendChild\(lotsRef\(sp, now, swapped \? TR_TXF_SPECS\[from\] : null\)\);/.test(fnOf("trCfOpen")) && /if \(x\.lots\) \{ if \(sp\) dd\.appendChild\(lotsRef\(sp, x\.now, null\)\); \}/.test(fnOf("trCfOpen"))
      && /ref\.append\(m == null \? t\(sp\.prod\) : t\("tr\.txfConfirmRef", \{ prod: t\(sp\.prod\), amt: trFmt\(Math\.round\(m\)\) \}\)\)/.test(fnOf("trCfOpen")));
    // A 段錯誤輸入 7-2:口數格留空靜默存成 0。留空的格不換成「0」、記進 raw;確認框點名「留空會存成 0、不會下單」(不擋);改成 0 的那幾支已有自己那句,不重講;錢的格照舊正規化
    // 進欄位時拿掉千分位(同網頁 d0a249ef):「1,999」再打一個 0 不會變成看不懂的「1,9990」。把 focus handler 抓出來對假 input 跑:
    // 有逗號 → 純數字;沒逗號 / 看不懂的原字不動;raw 不碰(沒改的值不會被當成改過、重畫照舊畫千分位)
    ok("進欄位時拿掉千分位:有逗號換成 String(parse(value)),沒逗號或看不懂不動,不寫 raw", (() => {
      const m = tp.match(/inp\.addEventListener\("focus", \(\) => \{ (.*?) \}\);\n/); if (!m) return false;
      const run = (value, txf) => { const inp = { value }, parse = (x) => (txf ? trParseLots(x) : trParseAmount(x)); new Function("inp", "parse", m[1])(inp, parse); return inp.value; };
      return run("1,999") === "1999" && run("1,500.50") === "1500.5" && run("1999") === "1999" && run("2.") === "2." && run("1,9990") === "1,9990" && run("1,000", true) === "1000" && run("2.50", true) === "2.50"
        && !/raw/.test(m[1]) && tp.indexOf('inp.addEventListener("focus"') < tp.indexOf('inp.addEventListener("input"'); })());
    ok("7-2 留空口數:trBlankLots 只挑口數列、raw 是空字串、不在改成 0 名單裡的", J(trBlankLots(["a", "b", "c", "d"], { a: "", b: "0", c: "", d: "" }, (n) => n !== "c", ["d"])) === J(["a"])
      && J(trBlankLots(["a"], null, () => true)) === "[]" && J(trBlankLots(["a"], { a: "" }, () => true)) === J(["a"]));
    ok("7-2 接線:離開欄位時口數格留空不變 0(raw 記成 \"\");確認框出 tr.saveBlankLots(cf-zeroed 那一句的位置)、改成 0 的排除;兩語都有",
      /const blank = \(txf \|\| !\(stored\[n\] > 0\)\) && !String\(inp\.value\)\.trim\(\);/.test(tp) && /if \(TR\.raw\) \{ if \(blank\) TR\.raw\[n\] = ""; else delete TR\.raw\[n\]; \}/.test(tp)
      && /blank = inp \? \[\] : trBlankLots\(Object\.keys\(sending\), TR\.raw, trRowTxfNew, zeroed\);/.test(fnOf("trCfOpen")) && /trEl\("p", "cf-zeroed", t\("tr\.saveBlankLots", \{ names: blank\.map\(trDisplay\)/.test(fnOf("trCfOpen"))
      && (() => { const ST = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
        return ST.zh["tr.saveBlankLots"] === "{names}：口數留空會存成 0，這支策略不會下單。" && /blank lot count is saved as 0/.test(ST.en["tr.saveBlankLots"] || ""); })());
    { const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
      const has = (k, v) => S.includes(J(k) + ": " + J(v));
      ok("查證 #1 字串沿用網頁譯法(workspace_pf_lots_unit / lots_aria / grp_lots / grp_unknown / cf_equity_mult / lots_notional_tip / typec_n / typec_pending / no_signal_yet / txf_prod_*;target_gross_tip 隨部位欄合併退役)",
        has("tr.lotsUnit", "口") && has("tr.lotsUnit", "lots") && has("tr.lotsAria", "口數") && has("tr.lotsAria", "Lots")
        && has("tr.grpLots", "台指期（口）") && has("tr.grpLots", "TAIEX futures (lots)") && has("tr.grpUnknown", "幣別未定") && has("tr.grpUnknown", "Currency not set")
        && has("tr.equityMult", "淨值 {x}×") && has("tr.equityMult", "{x}× equity") && has("tr.lotsNotionalTip", "≈ {amt} TWD（名目）") && has("tr.lotsNotionalTip", "≈ {amt} TWD notional")
        && has("tr.nSyms", "{n} 檔") && has("tr.typecPending", "計算中…") && has("tr.typecPending", "Computing…")
        && has("po.hostOld", "主機版本較舊，更新後才會算") && has("po.hostOld", "Machine is outdated; computed after update") && !/"tr\.grossTip":/.test(S) && has("tr.col.pos", "部位") && has("tr.col.pos", "Position")
        && !/"tr\.(ofEquity|lev|txfConfirm|txfConfirm1|txfConfirmNoQuote|txfConfirmNoQuote1)":/.test(S)
        && has("tr.txfProd.txf", "大台") && has("tr.txfProd.mxf", "小台") && has("tr.txfProd.tmf", "微台") && has("tr.txfProd.txf", "Full-size") && has("tr.txfProd.mxf", "Mini") && has("tr.txfProd.tmf", "Micro")); }
    { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      ok("units spec §5 電腦版 #1:窄欄收單位那條與格內單位槽退場(單位在區標題或欄頭,窄欄照樣看得到)", !/\.pf-tbl \.ccy:not\(\.lots\)/.test(css) && !/amt-unit|lots-unit/.test(css)
        && !/amt-unit|lots-unit|tr\.unitNote|moneyCcy/.test(fnOf("trAmountTable"))); }
    ok("#2 trPendingCheck 不再整包清 reqIds", !/reqIds = \{\}/.test(fnOf("trPendingCheck")) && (fnOf("trPendingCheck").match(/trClearRunIds\(TR\.reqIds\)/g) || []).length === 3);
    // trSentCheck 的行為:收斂清記號並播一次讀屏、主機停了清掉、逾時不清記號但清 request_id
    let said = []; var srSay = (x) => said.push(x); var envCloudKind = (st) => st.kind; var t = (k) => k;
    eval(tsrc.match(/const TR_CONFIRM_CLOUD_MS = \d+;/)[0].replace("const", "var")); eval(fnOf("trSentRepOf")); eval(fnOf("trSentCheck"));
    const bag = (o) => Object.assign({ sent: { a: 1500 }, sentRep: 1e9, save: "sent", saveUnknownAt: 0, reqIds: { amounts: "R" }, sig: {},
      st: { kind: "running", cloud: { reported_at: null }, report: { config: { amounts: { a: 900 } } } } }, o);
    let C = bag(); trSentCheck(C, 1e12 + 1e9);
    ok("S4 §3.3 逾時不清記號、不出字(Wei 拍板)", C.sent !== null && C.save === "sent" && said.length === 0);
    C = bag({ st: { kind: "running", cloud: {}, report: { config: { amounts: { a: 1500 } } } } }); trSentCheck(C, 1e12);
    ok("S4 §3.2 對上了:清掉記號、讀屏播一次 pendDone", C.sent === null && C.save === null && said.join() === "tr.cloud.pendDone");
    said = []; C = bag({ st: { kind: "stopped", cloud: {}, report: null } }); trSentCheck(C, 1e12);
    ok("S4 §3.2 主機停了:清掉,不播", C.sent === null && said.length === 0);
    // 稽核 P2:只換合約、存檔逾時後的「主機還沒套用」——下一輪回報金額相同、合約還是舊的,不收;合約真的換過來才收
    { eval(fnOf("trCtReported"));
      const cr = (ct) => ({ kind: "running", cloud: {}, report: { config: { amounts: { a: 1 }, contracts: ct }, states: {} } });
      said = []; C = bag({ sent: { a: 1 }, sentAt: 1, ct: { sent: { a: "TMF" } }, list: [{ name: "a", symbol: "TXF" }], st: cr({}) }); trSentCheck(C, 31000);
      const timedOut = C.notApplied && C.notAppliedCt && C.notAppliedCt.a === "TMF";
      trSentCheck(C, 32000); const still = !!C.notApplied;
      C.st = cr({ a: "TMF" }); trSentCheck(C, 33000);
      ok("只換合約:逾時記 notApplied(帶合約);下一輪金額相同、合約還是舊的 → 不收;合約對上 → 收掉並播一次", timedOut && still && C.notApplied === null && said.join() === "tr.cloud.pendDone", J({ timedOut, still, said })); }
    // 稽核 S2:「取消勾選有錢的 X + 勾新的 Y」→ $0 那趟立即送、X 只 stage;報告對上時 picked 不能歸 null(否則 X 回到表上、staged 移除靜默丟掉)
    const two = [{ name: "a" }, { name: "x" }], rep = (am) => ({ kind: "running", cloud: {}, report: { config: { amounts: am } } });
    C = bag({ sent: { a: 1500, x: 900, y: 0 }, picked: new Set(["a", "y"]), list: [...two, { name: "y" }], st: rep({ a: 1500, x: 900, y: 0 }) }); trSentCheck(C, 1e12);
    ok("S2 對上了、x 還 staged(有錢、清單上、沒勾)→ sent 清掉但 picked 保留", C.sent === null && C.save === null && C.picked instanceof Set && C.picked.has("a") && !C.picked.has("x"));
    C = bag({ sent: { a: 1500, y: 0 }, picked: new Set(["a", "y"]), list: [...two, { name: "y" }], st: rep({ a: 1500, y: 0 }) }); trSentCheck(C, 1e12);
    ok("S2 對上了、沒有 staged(只有勾新的 y)→ picked 歸 null(stored 又是真相)", C.sent === null && C.picked === null);
    C = bag({ sent: { a: 1500, H9: 900 }, picked: new Set(["a"]), list: [{ name: "a" }], st: rep({ a: 1500, H9: 900 }) }); trSentCheck(C, 1e12);
    ok("S2 對上了、H9 有錢但清單讀不到(hidden)→ 不算 staged,picked 照樣歸 null", C.sent === null && C.picked === null);
    said = [];
    C = bag({ sent: null, save: "failed", saveUnknownAt: 1e12 }); trSentCheck(C, 1e12 + 1000);
    ok("S4 §4 ack 逾時之後、收斂窗口內:同一份內容重按沿用同一顆", C.reqIds.amounts === "R");
    trSentCheck(C, 1e12 + 241000);
    const alertCalls = []; var trAlert = (...a) => alertCalls.push(a); var CDEL = { gone: new Map([["x", 1]]), busy: new Map([["y", {}]]), ids: { y: "R" } };
    globalThis.trOwnerKey = eval("(" + /^function trOwnerKey[\s\S]*?\n}/m.exec(src)[0] + ")");   // trOwnerEp 在檔頭那一段切出來,只看得到全域
    var trOwnedDrop = () => false;   // 收框:check_shell_owner_check.js 真的跑
    var trDraftLeave = () => false;   // 離開正在打字的格子、收選擇策略框:check_shell_save_account.js 真的跑
    eval(/^const TR_OV_EMPTY = [^\n]*/m.exec(src)[0].replace("const ", "globalThis.") + "\nglobalThis.trOvDrop = " + fnOf("trOvDrop"));
    eval(fnOf("trCloudOwnerCheck"));
    const ob = (ep, kind) => ({ env: "cloud", epoch: 3, sent: { a: 1 }, sentRep: 5, save: "sent", saveErr: null, saveUnknownAt: 7, reqIds: { amounts: "R", halt: "H" }, reqFor: { amounts: "k" }, sig: {},
      st: { kind: kind || "running", cloud: { epoch: ep } } });
    let O = ob(3); trCloudOwnerCheck(O);
    ok("#8 同一個人:在途金額與 request_id 留著", O.sent !== null && O.reqIds.amounts === "R" && O.save === "sent");
    O = ob(4); trCloudOwnerCheck(O);
    ok("#8 換帳號(epoch 變了):sent / save / saveUnknownAt / reqIds 全清", O.sent === null && O.save === null && O.saveUnknownAt === 0 && J(O.reqIds) === "{}" && J(O.reqFor) === "{}" && O.epoch === 4);
    ok("M2 換帳號:上一個人的過場、在途那一趟、紅字也清(B 的暫停不會併進 A 那一趟)", (() => { const X = Object.assign(ob(9), { pending: { want: "running" }, sending: { halt: 1 }, acctErrs: { okx__a2: { text: "x" } } });
      trCloudOwnerCheck(X); return X.pending === null && J(X.acctErrs) === "{}" && J(X.sending) === "{}" && alertCalls.some((c) => c[0] === "" && c[2] === X); })());
    { const ov = () => ({ mode: "pnl", days: 7, curve: { curve: [1] }, curveErr: true, perf: {}, perfErr: true, total: 1, gate: "on", flOpen: true, sel: "f1", ui: [1], uiErr: true, uiAt: 5, uiTry: 5, uiSeq: 1, uiReq: 1, geo: {}, at: 9, ccyBusy: true, curveLate: true, perfLate: true, got: { curve: {} } });
      const X = Object.assign(ob(9), { ov: ov() }), Y = Object.assign(ob(3), { ov: ov() }), old = X.ov; trCloudOwnerCheck(X); trCloudOwnerCheck(Y);
      ok("換帳號:總覽的曲線、績效、筆數、事件、換幣的等待全清,而且換一份新的物件(在途那一趟認得出過期);選的區間與模式留著;同一個人不動",
        X.ov !== old && J(X.ov) === J({ mode: "pnl", days: 7, curve: null, curveErr: false, perf: null, perfErr: false, total: null, gate: null, flOpen: false, sel: null, ui: [], uiErr: false, uiAt: 0, uiTry: 0, uiSeq: 0, uiReq: null, geo: null, at: 0, ccyBusy: false, curveLate: false, perfLate: false, got: null }) && J(Y.ov) === J(ov()), J(X.ov)); }
    ok("換帳號也清雲端刪除的在途 / 壓抑 / request_id(上一個人的)", CDEL.gone.size === 0 && CDEL.busy.size === 0 && J(CDEL.ids) === "{}");
    O = ob(3, "signedOut"); trCloudOwnerCheck(O);
    ok("#8 登出:一樣全清", O.sent === null && J(O.reqIds) === "{}");
    // 稽核 v030 P1-1:A(從沒下過單)落歡迎頁 → 不重開 app 換成 B(雲端正在下單)→ 要重判成自動下單頁(0.2.4 入門步驟拿掉,沒有第一次判斷要重設)
    {
      const land = new Function("trExecState", "trStartPending", "RPC", "trVenueIds", "trLiveEntry", "return " + fnOf("trCloudLand").trim())(
        (st) => st.kind, () => false, { name: null }, () => [], () => null);
      const X = Object.assign(ob(5), { epoch: 5, open: true, view: "tr", st: { kind: "noaccount", cloud: { epoch: 5 }, report: {} } });
      land(X); trCloudOwnerCheck(X); const a = X.open, kept = X.landDone;
      X.st = { kind: "running", cloud: { epoch: 6 }, report: { last_reconcile: { ts: 1 } } }; trCloudOwnerCheck(X); land(X);
      ok("換帳號:A 落歡迎頁、B 在下單 → 換成 B 後落自動下單頁(同一個人不重判);trCloudOwnerCheck 不再碰入門步驟的 ONB", a === false && kept === true && X.open === true && X.landDone === true && !/ONB|onbV/.test(fnOf("trCloudOwnerCheck")), J({ a, open: X.open })); }
    ok("S4 §4 過了收斂窗口:request_id 換掉(再按是新的意圖)", C.reqIds.amounts === undefined && C.saveUnknownAt === 0); }
  /* ── 09-22 第三批 ── */
  { // 「暫停中…」整段真的停用(Wei 09-22 選 B;audit 2-4):ack 之後、結果不明都一樣,收斂或過了上限才恢復
    ok("暫停過場:ack 前後都停用;過了收斂上限 / 啟動過場 / 沒有過場 → 不停用",
      trHaltInFlight({ want: "halted", until: 2e12 }, 1e12) === true && trHaltInFlight({ want: "halted", acked: true, until: 2e12 }, 1e12) === true
      && trHaltInFlight({ want: "halted", until: 1e12 }, 2e12) === false && trHaltInFlight({ want: "running", until: 2e12 }, 1e12) === false && trHaltInFlight(null, 1) === false);
    const head = src.slice(src.indexOf("function trPaintHead("), src.indexOf("\nfunction ", src.indexOf("function trPaintHead(") + 1));
    const gview = src.slice(src.indexOf("function trGoView("), src.indexOf("\nfunction ", src.indexOf("function trGoView(") + 1)), gclick = src.slice(src.indexOf("function trGoClick("), src.indexOf("\nfunction ", src.indexOf("function trGoClick(") + 1));
    ok("2-4 結果不明(ack 逾時)也還是停用,到收斂上限才放開", trHaltInFlight({ want: "halted", unknown: true, until: 2e12 }, 1e12) === true && trHaltInFlight({ want: "halted", unknown: true, until: 1e12 }, 2e12) === false);
    ok("主鈕在暫停在途時是 disabled 屬性(不是只有 aria-disabled),click 也擋;停用前先把焦點交給標題(不掉到 BODY)",
      /const flying = trHaltInFlight\(pending, nowMs\);/.test(gview) && /\|\| flying;\n\s*return \{ ask, pendingAcct, zv, key, flying, locked \};/.test(gview) && /const busy = !!TR\.pending, flying = gv\.flying, locked = gv\.locked;\n\s*b\.setAttribute\("aria-disabled", locked \? "true" : "false"\)/.test(head)
      && /if \(flying && document\.activeElement === b\) \{ \$\("tr-h"\)\.focus\(\); TR\.focusParked = true; \}\s*b\.disabled = flying \|\| /.test(head)
      && /trHaltInFlight\(TR\.pending, Date\.now\(\)\)\) return null;/.test(gclick) && /mine\.acked = true;/.test(src)); }
  { // 讀不到主機設定(config: null):trStored 不退成 {};兩個視角都不給存
    ok("config: null → trCfgUnread;config: {}(新機)→ 不算", trCfgUnread({ config: null }) === true && trCfgUnread({ config: {} }) === false);
    const stor = src.slice(src.indexOf("function trStored("), src.indexOf("\nfunction ", src.indexOf("function trStored(") + 1));
    eval(stor.replace("function trStored(", "var trStored = function (") );
    var trReport = () => REP; let REP = { config: null };
    ok("trStored:config null → null(不可退成 {});{} → {};有 amounts → 那一份", trStored() === null && ((REP = { config: {} }), JSON.stringify(trStored())) === "{}" && ((REP = { config: { amounts: { a: 1 } } }), trStored().a === 1));
    ok("讀不到設定:存檔函式兩個視角都擋、金額表整張不畫(畫 0 是假話)", /if \(!stored \|\| trStored\(\) === null \|\| trCfgUnread\(trReport\(\)\)\) return;/.test(src)
      && /else if \(stored === null\) \{[\s\S]{0,200}t\("tr\.cfgNull"\)/.test(src) && /const cfgBad = trCfgUnread\(trReport\(\)\);/.test(src)); }
  { // 主機重開後對帳器停著(reconciler.stopped.reason === "machine_restart"):「已暫停」,不是「死了」;原因行帶出口
    const V2 = { paper: { credentials: true, pair: true, order: true, account: true } };
    const rs = { alive: true, report: { venues: V2, halt: { halted: false }, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } } };
    ok("machine_restart → halted(按鈕是「啟動下單」);其他原因停的照舊是 dead", trExecState(rs) === "halted" && trRestartStopped(rs.report)
      && trExecState({ alive: true, report: { venues: V2, halt: {}, reconciler: { alive: false, stopped: { reason: "other" } } } }) === "dead"
      && trExecState({ alive: true, report: { venues: V2, halt: {}, reconciler: { alive: false, stopped: null } } }) === "dead");
    // 定稿(eval-downtime-behavior-unified):已暫停一律帶原因行;重開那條優先、墨色;HALT 那條次要灰;常駐不截斷
    const stx = src.slice(src.indexOf("function trStateParts("), src.indexOf("\nfunction ", src.indexOf("function trStateParts(") + 1));
    ok("狀態行:重開(主機 / Blave)講 B、HALT 講 A,兩者同時講 B", /const sc = r\.__acct \? null : trScopeAcct\(r\), hs = trHeadSimple\(r, TR\.acctDone, sc\), why = hs \? "" : trHaltReasonText\(r, TR\.acctDone, \(\) => trHeadBtn\(state\)\.key\);\n(?:[^\n]*\n){4}\s*p = hs \? P\(w, null, trHeadLeft\(hs\.text, sc \? trAcctLens\(r, sc\.id\) : r\)\) : rd \? P\(w, null, t\(oldUp \? "tr\.halted" : "tr\.head\.pausedAll"\) \+ " · " \+ why\) : P\(w, w, why\); p\.tip = hs \? hs\.tip : null; p\.read = rd; \} \}/.test(stx) && /return rk === "machine" \? t\(z \? "tr\.cloud\.restartStoppedZ" : trRestartFlat\(r\) \? \(rows \? "tr\.cloud\.restartStoppedFlatRows" : "tr\.cloud\.restartStoppedFlat"\) : rows \? "tr\.cloud\.restartStoppedRows" : "tr\.cloud\.restartStopped"\)\n\s*: rk === "app" \? t\(z \? "tr\.restartStoppedLocalZ" : trRestartFlat\(r\) \? \(rows \? "tr\.restartStoppedLocalFlatRows" : "tr\.restartStoppedLocalFlat"\) : rows \? "tr\.restartStoppedLocalRows" : "tr\.restartStoppedLocal"\)\n\s*: trHaltFreeze\(r\) && trHaltByUser\(r\.halt\) && !trRestartUnconfirmed\(r\) \? t\("tr\.haltReasonFreeze"\)\n\s*: trHaltStopsAll\(r && r\.halt\) \|\| trAcctStopsAll\(r\) \? \(trRestartUnconfirmed\(r\) \? t\("tr\.cloud\.haltReasonUnconfirmed"\) : t\(z \? "tr\.haltReasonAllZ" : r && r\.__acct \? "macct\.haltReasonAll" : rows \? "tr\.haltReasonAllRows" : "tr\.haltReasonAll"\)\)\n[^\n]*\n[^\n]*\n\s*: r && r\.reconciler && \(!trRecAlive\(r\) \|\| trWholeUnread\(r\)\) \? t\(trHaltByUser\(r\.halt\) \? "tr\.haltReasonFreeze" : "tr\.haltReasonAllZ"\) : t\("tr\.haltReason"\);/.test(src)
      && descWraps() && /else if \(inkAt >= 0\) tx\.append\(vis\.slice\(0, inkAt\), trEl\("span", "ink", inkReason\), vis\.slice\(inkAt \+ inkReason\.length\)\);/.test(src) && !/rkCut/.test(src));
    const Vp = { paper: { credentials: true, pair: true, order: true, account: true } };
    const reopened = { alive: true, report: { venues: Vp, halt: {}, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } } };
    const never = { alive: true, report: { venues: Vp, halt: {}, reconciler: { alive: false, heartbeat_at: null }, daemon: { reconciler: { running: false, wanted: false } } } };
    ok("Blave 結束再打開(上次跑過)= 已暫停(app);從沒跑過 = 尚未啟動(dead);對帳器自己掛了(wanted)= dead",
      trRestartKind(reopened.report) === "app" && trExecState(reopened) === "halted" && trRestartKind(never.report) === null && trExecState(never) === "dead"
      && trExecState({ alive: true, report: { venues: Vp, halt: {}, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: true } } } }) === "dead"
      && trExecState({ ...reopened, alive: false }) === "dead");
    { // 稽核第三輪測試洞:HALT + 結束 app 再打開 → 判成 "app",狀態行用 tr.restartStoppedLocal(不是 HALT 那條)
      const haltApp = { alive: true, report: { venues: Vp, config: { amounts: { a: 100 } }, halt: { halted: true, at: 1, source: "desktop ui" }, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } } };
      const fn2 = (n) => src.slice(src.indexOf("function " + n + "("), src.indexOf("\nfunction ", src.indexOf("function " + n + "(") + 1));
      var TR = { env: "local", st: haltApp, pending: null }, trReport = () => TR.st.report, t = (k) => k, trStamp = () => "—", envHeadWord = () => null, trKeyBad = () => false;
      eval(STATE_FNS.map(fn2).join("\n") + STATE_SHIM); eval(fn2("trFailStopped")); eval(fn2("trHaltReasonText")); eval(fn2("trAcctAskSay")); eval(fn2("trPadName")); eval(fn2("trExStopSay")); eval(fn2("trHeadSimple")); eval(fn2("trHaltReasonBase")); eval(fn2("trHaltUnexplained")); eval(fn2("trHaltPark")); eval(fn2("trUnxVenue"));
      ok("HALT + Blave 結束再打開:kind = app、狀態 halted、狀態行是 Blave 重開那條(不是 HALT 的「平倉照常」)",
        trRestartKind(haltApp.report) === "app" && trExecState(haltApp) === "halted" && trStateText("halted") === "tr.halted · tr.restartStoppedLocal");
      eval(fn2("trHaltMismatch"));
      const mmLegs = [{ symbol: "BTCUSDT", side: "long", before: 0.05, now: 0.03 }, { symbol: "ETHUSDT", side: "short", before: 1.2, now: null }];
      const mmR = (o) => ({ venues: Vp, config: { amounts: { a: 100 } }, halt: { halted: true, at: 1, source: "reconciler", reason: "[bitget_account_mode_mismatch] x",
        mismatch: { kind: "bitget_mode_mismatch", venue: "bitget", mode: "uta", legs: mmLegs } }, reconciler: { alive: true, heartbeat_at: 100 }, daemon: { reconciler: { running: true, wanted: true } }, ...o });
      ok("Bitget 換帳戶類型對不上(halt.mismatch):原因句換成 Bitget 專屬那句、帶對不上的腿數;經典那一邊用 Classic 那句;形狀不對、沒暫停照舊",
        trHaltReasonText(mmR({}), null) === "tr.haltBitgetMismatchUta" && /\{ n: mm\.legs\.length \}/.test(fn2("trHaltReasonBase"))
        && trHaltReasonText(mmR({ halt: { ...mmR({}).halt, mismatch: { ...mmR({}).halt.mismatch, mode: "classic" } } }), null) === "tr.haltBitgetMismatchClassic"
        && trHaltMismatch(mmR({ halt: { ...mmR({}).halt, mismatch: { kind: "other", legs: mmLegs } } })) === null
        && trHaltMismatch(mmR({ halt: { ...mmR({}).halt, mismatch: { ...mmR({}).halt.mismatch, legs: [] } } })) === null
        && trHaltMismatch(mmR({ halt: { ...mmR({}).halt, halted: false } })) === null
        && trHaltReasonText(mmR({ halt: { ...mmR({}).halt, mismatch: undefined } }), null) === "tr.haltReasonAll");
      // 已暫停時帳戶對不上(halt.unexplained;designer halt-unexplained-copy-review §一):對不上那兩句放最前面、兩家都列、標的去重,
      // zh 句間不空格、en 用空格;雲端事件沒有 venue／symbol 時從 park_id 拆;主機重開停住也接(同網頁);{btn} 是畫面上那顆(Z 態「解除暫停」)
      { const ux = (u, o) => mmR({ halt: { halted: true, at: 1, source: "web", reason: "close all positions", unexplained: u }, ...o });
        const U = (id, venue, symbol) => ({ park_id: id, ...(venue ? { venue } : {}), ...(symbol ? { symbol } : {}), at: 2, reason: "x" });
        var trVenueLabel = (v) => v, LANG = "zh";
        const tv = (k, v) => k + (v ? JSON.stringify(v) : "");
        var t = tv;
        eval(fn2("trUnxSym"));
        const base = trHaltReasonBase(ux([]), null);
        const one = trHaltReasonText(ux([U("capital:TMF@1", "capital", "TMF")]), null);
        const two = trHaltReasonText(ux([U("capital:TMF@1", "capital", "TMF"), U("capital:TMF@2", "capital", "TMF"), U("TMFK6@3", "president", "TMFK6")]), null);
        LANG = "en"; const en = trHaltReasonText(ux([U("capital:TMF@1", "capital", "TMF")]), null); LANG = "zh";
        const nosym = trHaltReasonText(ux([{ park_id: "@1", venue: "capital" }]), null);
        ok("帳戶對不上:原因行 = 對不上(券商＋標的)＋先核對再按「啟動下單」＋原本的底句;zh 不空格、en 空格",
          one === 'tr.haltUnexplained{"venue":"capital","symbols":"TMF"}tr.haltUnexplainedDo{"btn":"tr.start"}' + base
          && en === 'tr.haltUnexplained{"venue":"capital","symbols":"TMF"} tr.haltUnexplainedDo{"btn":"tr.start"} ' + base, one + " | " + en);
        ok("帳戶對不上:兩家都列、標的去重(zh 頓號);沒有標的用 Nosym 那句",
          two.startsWith('tr.haltUnexplained{"venue":"capital、president","symbols":"TMF、TMFK6"}') && nosym.startsWith('tr.haltUnexplainedNosym{"venue":"capital"}'), two + " | " + nosym);
        ok("帳戶對不上:沒有 unexplained、壞資料、沒暫停照舊",
          trHaltReasonText(ux([]), null) === base && trHaltReasonText(ux([null, { park_id: "" }, "x"]), null) === base
          && trHaltUnexplained({ halted: false, unexplained: [U("a")] }).length === 0);
        // 還在下單時發現對不上、機器自己掛的暫停:halt.park_mismatch 一個物件,時間與原因用暫停的;跟 unexplained 可能同時有
        { const pm = { park_id: null, venue: "president", symbol: "TMFK6" }, H = { halted: true, at: "A", reason: "R", park_mismatch: pm };
          ok("halt.park_mismatch 當成對不上那幾筆的一筆;兩個同時有都列,啟動了、形狀不對都不算", JSON.stringify(trHaltUnexplained(H)) === JSON.stringify([{ ...pm, at: "A", reason: "R" }])
            && trHaltUnexplained({ ...H, unexplained: [U("a")] }).length === 2 && trHaltUnexplained({ ...H, halted: false }).length === 0 && trHaltUnexplained({ ...H, park_mismatch: [pm] }).length === 0 && trHaltUnexplained({ ...H, park_mismatch: { venue: 1 } }).length === 0); }
        const zr = ux([U("capital:TMF@1", "capital", "TMF")], { config: { amounts: { a: 0 } } }), zv = trZView("halted", zr);
        let asked = 0; const zText = trHaltReasonText(zr, null, () => { asked++; return "tr.goCfgSet"; });
        // r2 稽核 M7:{btn} 由呼叫端交進來(trHeadBtn,跟頁首畫鈕同一份判斷;四態在 check_shell_trade_header.js),這裡不自己判;沒有對不上就不算
        ok("帳戶對不上:第二句填呼叫端交進來的那顆鈕(btn()),沒給 = 啟動下單;沒有對不上時不叫 btn()",
          !("release" in zv) && zText.includes('tr.haltUnexplainedDo{"btn":"tr.goCfgSet"}') && asked === 1 && one.includes('{"btn":"tr.start"}')
          && (trHaltReasonText(ux([]), null, () => { asked++; return "x"; }), asked === 1), JSON.stringify(zv) + " " + zText);
        const mr = ux([U("capital:TMF@1", "capital", "TMF")]), mRestart = trRestartKind;
        trRestartKind = () => "machine"; const mText = trHaltReasonText(mr, null); trRestartKind = mRestart;
        ok("帳戶對不上:主機重開停住也接(HALT 檔跨重開都在;同網頁)", mText.startsWith('tr.haltUnexplained{"venue":"capital","symbols":"TMF"}'), mText);
        ok("帳戶對不上:券商與標的從 park_id 拆(雲端事件沒有這兩欄)",
          trUnxVenue(U("capital:TMF@1")) === "capital" && trUnxVenue(U("TMFK6@1")) === "president" && trUnxVenue(U("TMFK6@1", "capital")) === "capital"
          && trUnxSym(U("capital:TMF@1")) === "TMF" && trUnxSym(U("TMFK6@1.5")) === "TMFK6" && trUnxSym(U("x@1", null, "MXF")) === "MXF");
        ok("帳戶對不上:永豐的 park_id sinopac:TXF@… 拆成永豐與 TXF、富邦的 fubon:TMF@… 拆成富邦與 TMF,不是統一",
          trUnxVenue(U("sinopac:TXF@1")) === "sinopac" && trUnxSym(U("sinopac:TXF@1")) === "TXF"
          && trUnxVenue(U("fubon:TMF@1")) === "fubon" && trUnxSym(U("fubon:TMF@1")) === "TMF");
        ok("帳戶對不上:原因行升成正文墨色(用戶自己按的暫停也升)", /\|\| trAcctAsk\(hr\) \|\| trHaltUnexplained\(hr\.halt\)\.length\) \? trHaltReasonText\(hr, TR\.acctDone, \(\) => trHeadBtn\(state\)\.key\)/.test(src));
        t = (k) => k; }
      { // 接回後讀帳是空的而自動暫停(designer rebind-autohalt-ux 3.2):專屬句;別的自動暫停、Z、主機重開照舊。比對字串是機器端 manager/reconciler.py 的原文
        const er = (o, h) => mmR({ halt: { halted: true, at: 1, source: "reconciler", reason: "positions read back empty while strategies still hold targets — confirm this is the right account", ...h }, ...o });
        const recSrc = fs.readFileSync(path.join(__dirname, "..", "manager", "reconciler.py"), "utf8");
        ok("讀帳是空的自動暫停:原因句換成 tr.haltEmptyRead;其他原因、沒有金額(Z)、主機重開都不講這句",
          recSrc.includes('reason = ("positions read back empty while') && trHaltReasonText(er({}), null) === "tr.haltEmptyRead"
          && trHaltReasonText(er({}, { reason: "credentials rejected" }), null) === "tr.haltReasonAll"
          && trHaltReasonText(er({ config: { amounts: {} } }), null) !== "tr.haltEmptyRead"
          && trHaltReasonText(er({ reconciler: { stopped: { reason: "machine_restart" } } }), null) === "tr.cloud.restartStopped"); }
      { // 0.1.58 一小時內第 3 次卡住(source hang_watch):專屬句;沒有金額(Z)時不叫人按啟動下單,退回 Z 句;主機重開照舊
        const hg = (o) => mmR({ halt: { halted: true, at: 1, source: "hang_watch", reason: "reconciler hung 3 times within 1h — paused; press 啟動下單 to resume" }, ...o });
        ok("0.1.58 hang_watch 暫停:原因句 tr.haltHangWatch;沒有金額(Z)、主機重開不講這句",
          trHaltReasonText(hg({}), null) === "tr.haltHangWatch"
          && trHaltReasonText(hg({ config: { amounts: {} } }), null) !== "tr.haltHangWatch"
          && trHaltReasonText(hg({ reconciler: { stopped: { reason: "machine_restart" } } }), null) === "tr.cloud.restartStopped"); }
      ok("對不上的清單畫在狀態句下面(#tr-mm,停暫停才出、過場中不出),欄位:標的／換之前／Bitget 現在,沒有那一腿寫「沒有倉位」",
        /trPaintMismatch\(state === "halted" && !pendH \? trHaltMismatch\(hr\) : null\);/.test(src)
        && /\[\[t\("tr\.mm\.colSym"\), ""\], \[t\("tr\.mm\.colBefore"\), "n"\], \[t\("tr\.mm\.colNow"\), "n"\]\]/.test(fn2("trPaintMismatch"))
        && /t\("tr\.mm\.none"\)/.test(fn2("trPaintMismatch")) && /t\("tr\.mm\.foot"\)/.test(fn2("trPaintMismatch"))
        && fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8").includes('<div class="tr-mm" id="tr-mm" hidden></div>')); }
    ok("主機重開 + 已按過暫停:講重開那條(kind = machine 優先)", trRestartKind({ halt: { halted: true }, reconciler: { stopped: { reason: "machine_restart" } } }) === "machine");
    ok("啟動框:重開過才多那一行(主機 / Blave 各一句,最上面的狀態句),HALT 後再啟動不加", /rkL = trNeverRan\(r\) \? null : rkS;/.test(src) && /lines: plan\.concat\(rkL === "machine" \? \[t\("tr\.cloud\.restartStartLine"\)\] : rkL === "app" \? \[t\("tr\.restartStartLineLocal"\)\] : \[\]\)\.concat\(dcl\)\.concat\(clears\),/.test(src));   // 0.1.24 A6:最上面先一句「照策略組合 N 支…」
    { /* Wei 12-15 裁示 8:頁首不再出〔解除暫停〕,也就不必判機器上有沒有自己下單的策略程式(selfOrdering):
         主行程不再每輪掃策略資料夾、renderer 不再讀這個欄位。自己寫程式下單、要放行的人請 agent 處理 */
      const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
      const appR = (o) => ({ venues: Vp, config: { amounts: {} }, halt: { halted: true, at: 1, source: "desktop ui" }, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } }, ...o });
      ok("Z + 暫停(重開過也一樣):不出解除暫停、原因行是 Z 那句;狀態行是「Blave 重開過,下單程式沒在跑」(不再有 ZH 那句);有沒有 selfOrdering 都一樣",
        [appR({}), appR({ selfOrdering: true }), appR({ selfOrdering: false })].every((r) => trExecState({ alive: true, report: r }) === "halted" && J(trZView("halted", r)) === J({ off: true, reason: "tr.startOffNoAmt" }) && trHaltReasonText(r, null) === "tr.restartStoppedLocalZ")
        && J(trZView("halted", appR({ reconciler: { alive: true }, daemon: { reconciler: { running: true } } }))) === J({ off: true, reason: "tr.startOffNoAmt" })
        && trHaltReasonText(appR({ account_guard: { book_hold: { venue: "binance", reason: "x", since: 1 } } }), null) === "tr.acct.reason"
        && trHaltReasonText(appR({ config: { amounts: { a: 100 } } }), null) === "tr.restartStoppedLocal" && !/selfOrdering|self_ordering/.test(src));
      ok("接線:主行程的 trade-status 不再掃策略資料夾、不掛 selfOrdering", /handle\("trade-status", \(\) => Object\.assign\(\{\}, tradeHost\(\)\.status\(\), \{ hlLost: hyperliquid\(\)\.keyLost\(\) \}\)\);/.test(mainSrc) && !/SELF_ORDER_RE|stratSelfOrdering|selfOrdCache/.test(mainSrc));
      const safeLine = mainSrc.match(/^const SAFE_ID = ([^\n]*);$/m);
      ok("SAFE_ID 還是原本那條 id 白名單(逐字),拒收空白 / 換行 / 夾著 import 的字", !!safeLine && safeLine[1] === "/^[A-Za-z0-9][\\w.:\\/-]{0,127}$/"
        && (() => { const re = eval(safeLine[1]); return re.test("abc-1.2:x") && !re.test("a b") && !re.test("a\nb") && !re.test("from lib import execute") && !re.test("x|from lib import execute"); })()); } }
  { // S5 已存到、等回報:3 分鐘沒回報就換成「主機沒回報」、鈕還回來(畫面不倒數)
    const at = 1e12, sv = { venue: "binance", at };
    ok("S5 等回報:3 分鐘前不換、到 3 分鐘換;沒存過 / 沒有時間不換", trCxSavedStale(sv, at + 179999) === false && trCxSavedStale(sv, at + 180000) === true
      && trCxSavedStale(null, at + 1e9) === false && trCxSavedStale({ venue: "paper" }, at + 1e9) === false && TR_CX_SAVED_MS === 180000);
    const ob = src.slice(src.indexOf("function trPaintOnboard("), src.indexOf("\nfunction ", src.indexOf("function trPaintOnboard(") + 1));
    ok("S5 過了上限:講「主機沒回報」+ 連接鈕回來;重畫簽章帶著這個狀態(輪詢到了才換得過去);沒有倒數", /savedStale = trCxSavedStale\(saved, Date\.now\(\)\)/.test(ob)
      && /saved && \[saved\.venue, saved\.code, saved\.detail\], savedStale,/.test(ob) && /if \(saved && savedStale\) \{[\s\S]*?t\(saved\.venue === PAPER \? "tr\.cloud\.cxSavedStalePaper" : "tr\.cloud\.cxSavedStale"\)[\s\S]*?b\.id = "tr-connect"/.test(ob) && !/秒|countdown|remaining/.test(ob.replace(/\/\*[\s\S]*?\*\//g, ""))); }
  { // spec-restart-gated-false-display:主機重開、沒能確認停住(stopped.gated === false 嚴格)
    const Vg = { paper: { credentials: true, pair: true, order: true, account: true } };
    const C0 = (o) => ({ alive: false, report: { venues: Vg, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1, ...o } } } });
    ok("gated:false 未暫停 → unconfirmed(不是 dead / halted / running);B 的原因行與重開啟動框那一行都帶不出來(kind 不是 machine)",
      trExecState(C0({ gated: false })) === "unconfirmed" && trRestartKind(C0({ gated: false }).report) === null && trRestartUnconfirmed(C0({ gated: false }).report));
    ok("gated:true 與缺欄位:照現行(已暫停 + B);只有嚴格的 false 才進(0 / null / 字串都不算)",
      trExecState(C0({ gated: true })) === "halted" && trExecState(C0({})) === "halted" && trRestartKind(C0({}).report) === "machine"
      && [0, null, "false", undefined].every((g) => !trRestartUnconfirmed(C0({ gated: g }).report)));
    const Ch = C0({ gated: false }); Ch.report.halt = { halted: true, at: 2, source: "web" };
    ok("gated:false 已按暫停 → halted,原因行是 A(舊對帳器認 HALT;B 的「什麼單都不下」是假話)", trExecState(Ch) === "halted" && trRestartKind(Ch.report) === null);
    ok("主鈕在 unconfirmed 是「暫停下單」那一側;已暫停之後也不給「啟動下單」", trStopSide("unconfirmed") === true
      && /: still \|\| trStopSide\(state\) \|\| trRestartUnconfirmed\(r\) \? "tr\.stop" : "tr\.start";/.test(src) && /trGoFace\(b, t\(gv\.key\), trGoKind\(gv\.key\)\);/.test(src));
    const fn3 = (n) => src.slice(src.indexOf("function " + n + "("), src.indexOf("\nfunction ", src.indexOf("function " + n + "(") + 1));
    var TR = { env: "cloud", st: C0({ gated: false }), pending: null }, trReport = () => TR.st.report, t = (k) => k, trStamp = () => "—", envHeadWord = () => null, trKeyBad = () => false;
    eval(STATE_FNS.map(fn3).join("\n") + STATE_SHIM); eval(fn3("trFailStopped")); eval(fn3("trHaltReasonText")); eval(fn3("trExStopSay")); eval(fn3("trHeadSimple"));
    { // 設計稽核 desktop-10-08 #7:讀帳失敗 + 下單程式沒在跑 → 整句換成帶出口的 cx.failStopped(不把「串接失敗 · 已暫停 · 重開過」串成一串);對帳器還在跑的照舊前綴形
      const Vf = { president: { credentials: true, pair: true, order: true, account: true } }, accF = { venues: { president: { ok: false, error: { stage: "get_equity", msg: "x" } } } };
      const F = (rec, alive = true) => ({ alive, report: { venues: Vf, account: accF, config: { amounts: {} }, halt: { halted: true, at: 2, source: "desktop ui" }, reconciler: rec } });
      TR.st = F({ alive: false, heartbeat_at: 1 }); const stopped = trStateText("halted"), stoppedShort = trShortState("halted");
      TR.st = F({ alive: true, heartbeat_at: 1 }); const running = trStateText("halted");
      { // 群益重新連接、帳本從零開始:接在暫停那一行後面;沒有旗標、不是暫停中都不接
        const S = "tr.haltBookRestarted", again = (v) => { const x = F({ alive: true, heartbeat_at: 1 }); x.report.halt = { ...x.report.halt, ...(v ? { book_restarted: v } : {}) }; return x; };
        TR.st = again(null); const plain = trStateText("halted"); TR.st = again("capital"); const said = trStateText("halted"), run = trStateText("running");
        const t0 = t, L0 = LANG; let zh, en;
        try { t = (k, v) => (k === S ? "S." : t0(k, v) + "."); LANG = "zh"; zh = trStateParts("halted").tail; LANG = "en"; en = trStateParts("halted").tail; } finally { t = t0; LANG = L0; }
        ok("群益帳本從零開始(halt.book_restarted):那一句接在暫停那一行後面;沒有旗標、執行中都沒有", said === plain + " · " + S && !plain.includes(S) && !run.includes(S));
        ok("…前面那句有句點時:中文直接接,英文隔一格", zh.endsWith(".S.") && en.endsWith(". S.")); }
      TR.st = { alive: true, report: { venues: Vf, account: accF, halt: {}, reconciler: { alive: false }, daemon: { reconciler: { wanted: true, running: false } } } }; const dead = trStateText("dead");
      TR.st = { alive: true, report: { venues: Vf, account: { venues: { president: { ok: true, equity: 1 } } }, halt: { halted: true }, reconciler: { alive: false } } }; const okAcct = trStateText("halted");
      ok("#7 狀態句:失敗 + 停著(halted 而對帳器不在、或 dead)= cx.failStopped;HALT 中對帳器活著 = 「串接失敗 · 已暫停 · …」;讀帳沒失敗照舊;頂列短詞不變",
        stopped === "cx.failStopped" && dead === "cx.failStopped" && running.indexOf("cx.failShort · tr.halted") === 0 && okAcct.indexOf("cx.failShort") < 0 && stoppedShort === "tr.halted"
        && trFailStopped("halted", F({ alive: false }).report) === true && trFailStopped("running", F({ alive: true }).report) === false, J([stopped, running, dead, okAcct]));
      const head7 = (fn3("trPaintHeadText") + fn3("trPaintHead"));
      ok("#7 標題下那一行:失敗停著時前面掛設定分頁同一個紅記號(.fault-mark + .fail)、可換行;原因行(先到部位設定金額)壓掉、鈕照樣停用",
        /const failStop = !quiet && !da && trFailStopped\(state, hr\) && !hp\.read && !hp\.still && !hp\.fly;[^\n]*\n\s*if \(failStop\) \{ const m = trEl\("span", "fault-mark"\); m\.setAttribute\("aria-hidden", "true"\); desc\.appendChild\(m\); \}\n\s*desc\.classList\.toggle\("fail", failStop\);/.test(head7)
        && /if \(failStop\) zv\.reason = null;/.test(head7) && descWraps()
        && /\.main-head-desc\.fail \{ display: flex; align-items: flex-start; gap: var\(--space-8\); \}/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8")));
      const S7 = (() => { const raw = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"); return (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")"); })();
      ok("#7 字串:兩語都有、帶「設定」這個出口、不提「部位」", S7.zh["cx.failStopped"] === "連接失敗，下單程式沒在跑。到「設定」處理。"
        && /Settings/.test(S7.en["cx.failStopped"]) && !/部位|Positions/.test(S7.zh["cx.failStopped"] + S7.en["cx.failStopped"]));
      TR.st = C0({ gated: false }); }
    { // 10-13 乾淨機模擬 發現 2:統一開通成功回到頁面、worker 剛起、帳戶讀取器還沒讀到它之後那一輪 → 中性句 tr.presBooting;TR_PRES_BOOT_MS 沒回報或 worker 失敗照舊 cx.failStopped
      const Vf = { president: { credentials: true, pair: true, order: true, account: true } }, now = Math.floor(Date.now() / 1000);
      const stale = { read_at: now - 40, venues: { president: { ok: false, error: { stage: "get_equity", msg: "no snapshot" } } } };
      const dead = (w, acct) => ({ alive: true, report: { venues: Vf, account: acct === undefined ? stale : acct, config: { amounts: {} }, halt: {}, president_connect: { worker: w },
        reconciler: { alive: false }, daemon: { reconciler: { running: false, wanted: false } } } });
      const fresh = { status: "ok", ok_at: now - 5, wanted: true, at: now - 5 }, late = { status: "ok", ok_at: now - TR_PRES_BOOT_MS / 1000 - 30, wanted: true, at: now - TR_PRES_BOOT_MS / 1000 - 30 }, bad = { status: "failed", error: "WORKER_FAILED", ok_at: now - 5, at: now - 5 };
      TR.env = "local";
      TR.st = dead(fresh); const booting = trStateText("dead"), bootShort = trShortState("dead");
      TR.st = dead(late); const tooLate = trStateText("dead");
      TR.st = dead(bad); const failed = trStateText("dead");
      ok("統一 worker 剛起(TR_PRES_BOOT_MS 內、帳戶回報還是上一輪的)= tr.presBooting、不列串接失敗、頂列短詞同一句 tr.presBooting、不帶失敗(0.1.61 M1);過了沒回報 = cx.failStopped;worker 失敗 = cx.failStopped",
        trExecState(dead(fresh)) === "dead" && booting === "tr.presBooting" && bootShort === "tr.presBooting" && trFailedIds(dead(fresh).report).length === 0
        && tooLate === "cx.failStopped" && failed === "cx.failStopped" && J(trFailedIds(dead(late).report)) === J(["president"]) && J(trFailedIds(dead(bad).report)) === J(["president"])
        && trPresBooting(dead(fresh).report, Date.now()) && !trPresBooting(dead(late).report, Date.now()) && !trPresBooting(dead(bad).report, Date.now()), J([booting, bootShort, tooLate, failed]));
      TR.st = dead(fresh, { read_at: now - 5, venues: stale.venues }); const readThisRound = trStateText("dead");
      ok("…read_at 不早於 ok_at = 這一輪讀到了,照講失敗;account 還沒有 = 啟動中;running + wanted(確認登入後重起、有 ok_at)也算啟動中、沒 wanted 不算",
        readThisRound === "cx.failStopped" && trPresBooting(dead(fresh, null).report, Date.now())
        && trPresBooting(dead({ status: "running", wanted: true, ok_at: now - 500, at: now - 5 }).report, Date.now()) && !trPresBooting(dead({ status: "running", ok_at: now - 500, at: now - 5 }).report, Date.now())
        && !trPresBooting({ venues: Vf, account: stale }, Date.now()), readThisRound);
      const died = dead(fresh); died.report.daemon.reconciler.wanted = true; TR.st = died;
      ok("…對帳器自己掛了(died)那句照講,不被啟動中蓋掉", trStateText("dead").indexOf("tr.died") === 0, trStateText("dead"));
      { const S2 = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
        const cuts = ["zh", "en"].flatMap((l) => ["tr.died", "tr.diedZ"].map((k) => { const full = S2[l][k].replace("{t}", "11/06 14:32"), lead = S2[l]["tr.diedLead"]; return [l + ":" + k, trDiedCut(full, lead), full.slice(0, trDiedCut(full, lead))]; }));
        ok("異常停止那一句的加重段:zh / en 的 tr.died、tr.diedZ 都以 tr.diedLead 開頭,trDiedCut 切出的就是它;頁首用 trDiedCut、不再找「 · 」",
          cuts.every(([k, n, head]) => n > 0 && head === S2[k.split(":")[0]]["tr.diedLead"]) && trDiedCut("下單程式在跑 · x", S2.zh["tr.diedLead"]) === -1
          && /const cutAt = [^\n]*\? trDiedCut\(vis, t\("tr\.diedLead"\)\) : -1;/.test(src) && !/cutAt = [^\n]*indexOf\(" · "\)/.test(src), J(cuts)); }
      ok("設定 › 帳戶那一列:啟動中那幾秒把舊失敗當還沒讀過(e = null → 圓環 + 串接中…)", /const e = id && !\(!ro && id === "president" && trPresBooting\(r, Date\.now\(\)\)\) && !\(!ro && id === CAPITAL && trCaplBooting\(r, Date\.now\(\)\)\) && !\(!ro && trSpBooting\(r, id, Date\.now\(\)\)\) && trVenueWait\(r, id\) !== "connecting" \? trLiveEntry\(r, id\) : null, wk = /.test(src));
      TR.env = "cloud"; TR.st = C0({ gated: false }); }
    ok("狀態行:可能仍在下單 + 紅字原因行;頂列短詞同一個詞;已按暫停後是「已暫停 · A」",
      trStateText("unconfirmed") === "tr.cloud.mayTrade · tr.cloud.restartUnconfirmed" && trShortState("unconfirmed") === "tr.cloud.mayTrade"
      // 雲端主機重開過、對帳器沒在跑,人按的暫停:平倉停損也不走,講「什麼單都不送」(tr.haltReasonFreeze),不講「照常執行」(int-023 r2 P3-6)
      && ((TR.st = Ch), trStateText("halted") === "tr.halted · tr.haltReasonFreeze"));
    ok("紅字那一段包 .danger、不截斷;CSS 用 --color-redText", /trEl\("span", "danger", ucReason\)/.test(src)
      && /\.main-head-desc \.danger \{ color: var\(--color-redText\); \}/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8")));
    { // 稽核 B3:讀帳失敗的前綴照樣接;B4:紅字只包原因那一句(前面有前綴、後面接「最後更新」都還是紅的)
      const Cf = C0({ gated: false }); Cf.report.account = { venues: { paper: { ok: false, error: "x" } } }; TR.st = Cf;   // 讀帳失敗 = trFailedIds 有東西
      ok("B3 unconfirmed + 讀帳失敗:狀態行也有「串接失敗 · 」前綴(同頂列短詞)", trStateText("unconfirmed") === "cx.failShort · tr.cloud.mayTrade · tr.cloud.restartUnconfirmed");
      TR.st = C0({ gated: false }); }
    const head = (fn3("trPaintHeadText") + fn3("trPaintHead"));
    ok("B4 紅字那一段用原因句本身定位(不要求 full === text):回報過舊接了「最後更新」、前面有「串接失敗」都還是紅",
      /const ucReason = state === "unconfirmed" \? t\("tr\.cloud\.restartUnconfirmed"\) : "", ucAt = ucReason \? vis\.indexOf\(ucReason\) : -1;/.test(head)
      && /else if \(ucAt >= 0\) tx\.append\(vis\.slice\(0, ucAt\), trEl\("span", "danger", ucReason\), vis\.slice\(ucAt \+ ucReason\.length\)\);/.test(head) && !/ucCut/.test(head));
    // 0.1.24(desktop-portfolio-spec §3.5):雲端在跑那一行粗體 lead 與 idle / lag 兩句退場,只剩一句 saveWarn;unconfirmed 照 trMayFire 算在下單
    ok("B1 存金額確認框:unconfirmed 也算在下單(trMayFire 收 unconfirmed;框裡只剩「儲存後可能立即下單。」一句)",
      /const stP = trPoSt\(S\), pendH = trPendHere\(stP && stP\.report\), mayFire = trMayFire\(stP, pendH\)/.test(fn3("trCfOpen")) && /s === "running" \|\| s === "unconfirmed"/.test(fn3("trMayFire")) && !/saveLive|saveIdle|saveLag/.test(fn3("trCfOpen")));
    // 統一回覆休市(kind broker_session_closed,api P3):部位表灰字照機器原句、不問 agent;事件列一般字、不掛「下單失敗」
    // design review M8:照 kind 組句(tr.ov.evBrokerShut),不印機器原句(en 介面會整句中文)
    ok("broker_session_closed:部位表不紅、不放「請 agent 查原因」;事件列一般字;兩處都照 kind 組句、不印原句",
      /const bsc = le\.kind === "broker_session_closed";/.test(src) && /bsc \? t\("tr\.ov\.evBrokerShut"\)/.test(src)
      && /if \(!closeAll && !bsc && !quota && !route && occ === null && !TR_OWN_WORDS\.includes\(le\.kind\)\) \{ const b = trEl\("button", "btn-quiet tr-err-ask"/.test(src)
      && /if \(e\.kind === "broker_session_closed"\) \{ body\.appendChild\(trEl\("span", "", t\("tr\.ov\.evBrokerShut"\)\)\);/.test(src));
    // 那一行畫出來的顏色、字與時間:tests/check_shell_own_positions.js「下單失敗那一行」跑真的 poSigTable
    ok("B2 下單失敗用不用現在式:unconfirmed 也算在下單,停著不算",
      trErrLoud({ ts: "2026-09-21T14:26:00" }, "unconfirmed", 0, { ts: "2026-09-21T14:25:59" }) === true && trErrLoud({ ts: "2026-09-21T14:26:00" }, "halted", 0, null) === false);
    ok("不亮綠點:切換器那一格只在 running 才亮(unconfirmed 不借用 running)", /\n  if \(state !== "running"\) return out;\n[\s\S]{0,1400}?\n  out\.run = true;\n  return out;\n\}/.test(src) && trExecState(C0({ gated: false })) !== "running"); }
  { // 事件清單補兩種
    const ev = src.slice(src.indexOf("const TR_EV_P1 = ["), src.indexOf("function trOvEvents("));
    var PAPER = "paper", CX_VENUES = {}, trVenueLabel = (x) => x, t = (k, v) => k + (v ? JSON.stringify(v) : "");
    eval(ev.replace(/^const /gm, "var "));
    ok("S4 machine_restart_stop_failed 事件:同網頁那一列(可能沒停住;先暫停、再更新)", J(trEventText("machine_restart_stop_failed", {}).slice(0, 2)) === J(["tr.ov.evRestartStopFailed", "tr.ov.evRestartStopFailedNote"]));
    ok("machine_restart_stopped 事件(0.1.62 Wei):只留標題「主機重開，已暫停下單」,不帶「什麼單都不送」", J(trEventText("machine_restart_stopped", {}).slice(0, 2)) === J(["tr.ov.evRestartStopped", null]));
    ok("desktop_action 不畫", trEventText("desktop_action", { action: "update" }) === null);
    // 0.1.58 下單程式卡住自救、睡醒(copy-0158 §1–§3)
    ok("0.1.58 卡住已重啟 P2、反覆卡住已暫停 P1(0.1.62 起只留標題)、睡醒 P2",
      J(trEventText("reconciler_hang_restarted", {}).slice(0, 3)) === J(["tr.ov.evHangRestarted", null, 2])
      && J(trEventText("reconciler_hang_halted", {}).slice(0, 3)) === J(["tr.ov.evHangHalted", null, 1])
      && trEventText("machine_woke", { minutes: 45 })[2] === 2);
    ok("0.1.58 execution_interrupted 帶 cause hang:送單時卡住的標題、結果不明那句帶標的;沒帶 cause 照舊",
      J(trEventText("execution_interrupted", { keys: "BTCUSDT#market(market), ETHUSDT@spot#market(market)", cause: "hang" }).slice(0, 2))
        === J(["tr.ov.evExecHang", 'tr.ov.evHaltUnconfirmedNote{"sym":"BTCUSDT, ETHUSDT"}'])
      && J(trEventText("execution_interrupted", { keys: "", cause: "hang" }).slice(0, 2)) === J(["tr.ov.evExecHang", "tr.ov.evHaltUnconfirmedNoteNosym"])
      && J(trEventText("execution_interrupted", { keys: "BTCUSDT#market(market)", cause: "hang", account: "okx" }).slice(0, 2)) === J(["tr.ov.evExecHang", 'tr.ov.evExecHangAcctNote{"sym":"BTCUSDT"}'])
      && J(trEventText("execution_interrupted", { keys: "", cause: "hang", account: "okx" }).slice(0, 2)) === J(["tr.ov.evExecHang", "tr.ov.evExecHangAcctNoteNosym"])
      && J(trEventText("execution_interrupted", { keys: "BTCUSDT#market(market)" }).slice(0, 2)) === J(["tr.ov.evExecInterrupted", "tr.ov.evExecInterruptedNote"]));
    ok("0.1.58 睡醒的附註:未滿 1 小時寫分鐘、整點不寫分、held 加等策略那半句",
      trEventText("machine_woke", { minutes: 45 })[1] === 'tr.ov.evWokeNote{"d":"tr.ov.durMin{\\"m\\":45}"}'
      && trEventText("machine_woke", { minutes: 120, held: true })[1] === 'tr.ov.evWokeNoteHeld{"d":"tr.ov.durHour{\\"h\\":2}"}'
      && trEventText("machine_woke", { minutes: 125 })[1] === 'tr.ov.evWokeNote{"d":"tr.ov.durHourMin{\\"h\\":2,\\"m\\":5}"}');
    { // 停損停利沒跟上部位數量(protect_not_resized,P2):版型同 venue_stops_missing——標題、交易所(一般字)、代號(mono)、多空、附註;
      // failed 附註照 change 選(讀不到用只講重試那句),partial 一句;side／reason 認不得只留標題(同網頁)
      const pe = (d) => trEventText("protect_not_resized", d) || [];
      const up = pe({ venue: "stockcoin", symbol: "BTCUSDT", side: "long", reason: "failed", change: "up", error: "x" });
      ok("protect_not_resized:P2、標題中性;交易所在代號前、多空在代號後;failed 照 change 選句、partial 一句;認不得只留標題",
        J([up[0], up[1], up[2], up[4], up[5], up[7]]) === J(["tr.ov.evProtectNotResized", "tr.ov.evProtectFailedUp", 2, "BTCUSDT", "tr.rel.long", "stockcoin"])
        && pe({ venue: "stockcoin", symbol: "BTCUSDT", side: "short", reason: "failed", change: "down" })[1] === "tr.ov.evProtectFailedDown"
        && pe({ venue: "stockcoin", symbol: "BTCUSDT", side: "short", reason: "failed" })[1] === "tr.ov.evProtectFailedRetry"
        && J(pe({ venue: "stockcoin", symbol: "ETHUSDT@spot", side: "short", reason: "partial", change: "up" }).slice(0, 6))
          === J(["tr.ov.evProtectNotResized", "tr.ov.evProtectPartial", 2, null, "ETHUSDT", "tr.rel.short"])
        && J(pe({ symbol: "BTCUSDT", side: "up", reason: "failed" }).slice(0, 2)) === J(["tr.ov.evProtectNotResized", null])
        && J(pe({ symbol: "BTCUSDT", side: "long", reason: "oops" }).slice(0, 2)) === J(["tr.ov.evProtectNotResized", null])
        && pe({ symbol: "BTCUSDT", side: "long", reason: "failed" })[7] === null
        && trEvLevel("protect_not_resized", {}) === 2 && trEvLevel("protect_not_resized", { reason: "locked_full" }) === 1
        && /if \(pre\) body\.append\(" ", trEl\("span", "", pre\)\);\s*\/\/[^\n]*\n\s*\/\/[^\n]*\n\s*if \(code\)/.test(src)
        && /ev\.count, txt\[4\], txt\[5\], txt\[6\], txt\[7\]\)/.test(src) && /\[head, note, lv, tip, code, tail, strat, pre\] = txt;/.test(src)); }
    { // restored:自己的標題、P2、沒附註但照畫交易所、代號、多空;side 讀不到只留標題。Bitunix 不重掛,unprotected／user_stop 已拿掉,當成認不得的 reason
      const pe = (d) => trEventText("protect_not_resized", d) || [], sc = { venue: "stockcoin", symbol: "BTCUSDT", side: "long" };
      const rs = pe({ ...sc, reason: "restored" });
      ok("protect_not_resized restored P2 沒附註仍有交易所、代號、多空;side 讀不到只留標題;unprotected／user_stop 只剩通用標題、P2",
        J([rs[0], rs[1], rs[2], rs[4], rs[5], rs[7]]) === J(["tr.ov.evProtectRestored", null, 2, "BTCUSDT", "tr.rel.long", "stockcoin"])
        && J(pe({ symbol: "BTCUSDT", reason: "restored" }).slice(0, 3)) === J(["tr.ov.evProtectRestored", null, 2])
        && J(pe({ ...sc, reason: "unprotected" }).slice(0, 3)) === J(["tr.ov.evProtectNotResized", null, 2])
        && J(pe({ ...sc, reason: "user_stop" }).slice(0, 3)) === J(["tr.ov.evProtectNotResized", null, 2])); }
    { // StockCoin 觸發被拒(P1,附註照 replaced／past)、整個部位鎖住(P1)、部分鎖住(P2);partial 不分交易所同一句
      const pe = (d) => (trEventText("protect_not_resized", { venue: "stockcoin", symbol: "BTCUSDT", side: "long", ...d }) || []).slice(0, 3);
      ok("protect_not_resized rejected／locked_full／locked、missing 與 partial:標題、附註、級別",
        J(pe({ reason: "rejected", replaced: false, past: false })) === J(["tr.ov.evProtectRejected", "tr.ov.evProtectRejectedNote", 1])
        && J(pe({ reason: "rejected", replaced: false, past: true })) === J(["tr.ov.evProtectRejected", "tr.ov.evProtectRejectedPastNote", 1])
        && J(pe({ reason: "rejected", replaced: true })) === J(["tr.ov.evProtectRejected", "tr.ov.evProtectRejectedReplacedNote", 1])
        && J(pe({ reason: "rejected_gave_up" })) === J(["tr.ov.evProtectGaveUp", "tr.ov.evProtectGaveUpNote", 1])
        && J(pe({ reason: "locked_full" })) === J(["tr.ov.evProtectLockedFull", "tr.ov.evProtectLockedFullNote", 1])
        && J(pe({ reason: "missing" })) === J(["tr.ov.evProtectMissing", "tr.ov.evProtectMissingNote", 1])
        && J(pe({ reason: "missing", paused: true })) === J(["tr.ov.evProtectMissing", "tr.ov.evProtectMissingPausedNote", 1])
        && J(pe({ reason: "missing", paused: true, unsure: true })) === J(["tr.ov.evProtectMissingUnsure", "tr.ov.evProtectMissingUnsurePausedNote", 1])
        && J(pe({ venue: "kucoin__a2", reason: "missing", paused: true, why: "region" })) === J(["tr.ov.evProtectMissing", "tr.ov.evProtectMissingRegionNote" + J({ venue: "KuCoin" }), 1])
        && J(pe({ reason: "missing", unsure: true })) === J(["tr.ov.evProtectMissingUnsure", "tr.ov.evProtectMissingUnsureNote", 1])
        && J(pe({ reason: "resize_unseen" })) === J(["tr.ov.evProtectNotResized", "tr.ov.evProtectResizeUnseenNote", 2])
        && J(pe({ reason: "failed", unsure: true, price: "62,000/70,000", stop_qty: "0.5 BTC", stop_kind: "both" })) === J(["tr.ov.evProtectUnread" + J({ stop: "tm.stopBoth" }), "tr.ov.evProtectUnreadNote" + J({ price: "62,000／70,000" }), 2])
        && J(pe({ reason: "failed", unsure: true, stop_kind: "tp" })) === J(["tr.ov.evProtectUnread" + J({ stop: "tm.stopTp" }), null, 2])
        && J(pe({ reason: "took_yours", price: "62,000/70,000", stop_qty: "0.5 BTC", qty: "0.2 BTC", stop_kind: "both" })) === J(["tr.ov.evProtectTook" + J({ stop: "tm.stopBoth" }), "tr.ov.evProtectTookNote" + J({ price: "62,000／70,000", n: "0.5 BTC", qty: "0.2 BTC" }), 1])
        && J(pe({ reason: "took_yours", price: "62,000", stop_qty: "0.5 BTC", qty: "0.5 BTC", stop_kind: "tp" })) === J(["tr.ov.evProtectTook" + J({ stop: "tm.stopTp" }), "tr.ov.evProtectTookAllNote" + J({ price: "62,000", n: "0.5 BTC", qty: "0.5 BTC" }), 1])
        && J(pe({"reason": "stop_stuck", "change": "closed", "price": "62,000/70,000", "stop_qty": "0.5 BTC", "stop_kind": "both"})) === J(["tr.ov.evProtectStuck" + J({ stop: "tm.stopBoth" }), "tr.ov.evProtectStuckClosedNote" + J({"price": "62,000／70,000", "n": "0.5 BTC", "qty": ""}), 1])
        && J(pe({"reason": "stop_stuck", "change": "moved", "price": "62,000/70,000", "stop_qty": "0.5 BTC", "stop_kind": "both"})) === J(["tr.ov.evProtectStuck" + J({ stop: "tm.stopBoth" }), "tr.ov.evProtectStuckMovedNote" + J({"price": "62,000／70,000", "n": "0.5 BTC", "qty": ""}), 1])
        && J(pe({"reason": "stop_stuck", "change": "both", "price": "62,000/70,000", "stop_qty": "0.5 BTC", "stop_kind": "both"})) === J(["tr.ov.evProtectStuck" + J({ stop: "tm.stopBoth" }), "tr.ov.evProtectStuckBothNote" + J({"price": "62,000／70,000", "n": "0.5 BTC", "qty": ""}), 1])
        && J(pe({"reason": "stop_stuck", "change": "price", "price": "62,000/70,000", "stop_qty": "0.5 BTC", "stop_kind": "both"})) === J(["Tr.ov.evProtectOldPrice" + J({ stop: "tm.stopBoth", n: "" }), "tr.ov.evProtectOldPriceNote" + J({ price: "62,000／70,000", n: "0.5 BTC", qty: "", to: "", count: "", user_price: "" }), 2])
        && J(pe({"reason": "stop_stuck", "change": "x", "price": "62,000/70,000", "stop_qty": "0.5 BTC", "stop_kind": "both"})) === J(["tr.ov.evProtectStuck" + J({ stop: "tm.stopBoth" }), null, 1])
        && J(pe({"reason": "stop_stuck", "change": "moved", "paused": true, "price": "1", "stop_qty": "2 BTC", "qty": "1 BTC", "stop_kind": "tp"})) === J(["tr.ov.evProtectStuck" + J({ stop: "tm.stopTp" }), "tr.ov.evProtectStuckMovedPausedNote" + J({"price": "1", "n": "2 BTC", "qty": "1 BTC"}), 1])
        && J(pe({"reason": "stop_stuck", "change": "closed", "stop_qty": "2 BTC", "stop_kind": "sl"})) === J(["tr.ov.evProtectStuck" + J({ stop: "tm.stopSl" }), null, 1])
        && J(pe({"reason": "stop_short", "change": "stuck", "paused": false, "price": "1", "stop_qty": "2 BTC", "qty": "3 BTC", "stop_kind": "sl"})) === J(["tr.ov.evProtectShort", "tr.ov.evProtectShortSetNote" + J({"price": "1", "n": "2 BTC", "qty": "3 BTC", "to": "3 BTC"}), 1])
        && J(pe({"reason": "stop_short", "change": "stuck", "paused": true, "price": "1", "stop_qty": "2 BTC", "qty": "3 BTC", "stop_kind": "sl"})) === J(["tr.ov.evProtectShort", "tr.ov.evProtectShortSetNote" + J({"price": "1", "n": "2 BTC", "qty": "3 BTC", "to": "3 BTC"}), 1])
        && J(pe({"reason": "stop_short", "change": "fired", "paused": false, "price": "1", "stop_qty": "2 BTC", "qty": "3 BTC", "stop_kind": "sl"})) === J(["tr.ov.evProtectShort", "tr.ov.evProtectShortFiredNote" + J({"price": "1", "n": "2 BTC", "qty": "3 BTC"}), 1])
        && J(pe({ reason: "stop_short", change: "unfilled", contracts: 3, price: "50,000", stop_qty: "2 BTC", qty: "3 BTC", stop_kind: "sl" })) === J(["xw.booked", ["tr.ov.evProtectUnfilledNote" + J({ stop: "tm.stopSl", price: "50,000" }), "tm.evProtectUnfilledLeft" + J({ qty: "3 BTC" })].join(LANG === "zh" ? "" : " ")
          + (LANG === "zh" ? "" : " ") + "tm.evProtectUnfilledFix" + J({ venue: trVenueLabel("stockcoin", true) }), 1]) && J(pe({ reason: "stop_short", change: "unfilled", price: "1", stop_qty: "2 BTC" })) === J(["xw.booked", null, 1])
        && J(pe({ reason: "missing", past: true, paused: true })) === J(["tr.ov.evProtectMissing", "tr.ov.evProtectRejectedPastNote", 1]) && J(pe({ reason: "missing", past: true, unsure: true })) === J(["tr.ov.evProtectMissingUnsure", "tr.ov.evProtectMissingUnsureNote", 1])
        && J(pe({"reason": "stop_short", "change": "x", "paused": false, "price": "1", "stop_qty": "2 BTC", "qty": "3 BTC", "stop_kind": "sl"})) === J(["tr.ov.evProtectShort", null, 1])
        && J(pe({"reason": "stop_short", "change": "fired", "price": "1", "stop_qty": "2 BTC", "stop_kind": "sl"})) === J(["tr.ov.evProtectShort", null, 1])
        && J(pe({ reason: "left_to_user", change: "up", price: "62,000/70,000", stop_qty: "0.5 BTC", qty: "0.8 BTC", stop_kind: "both" })) === J(["tr.ov.evProtectLeftSize" + J({ stop: "tm.stopBoth" }), "tr.ov.evProtectLeftSizeNote" + J({ price: "62,000／70,000", n: "0.5 BTC", qty: "0.8 BTC" }), 2])
        && [["left_to_user", "up", 300, "tm.qtyContracts" + J({ qty: "3 BTC", c: "300" })], ["left_to_user", "down", 1, "tm.qtyContract" + J({ qty: "3 BTC" })], ["stop_short", "fired", 1300, "tm.qtyContracts" + J({ qty: "3 BTC", c: "1,300" })],
          ["left_to_user", "up", "300", "3 BTC"], ["left_to_user", "closed", 300, "3 BTC"], ["took_yours", null, 300, "3 BTC"]].every(([reason, change, contracts, qty]) => pe({ reason, change, contracts, price: "1", stop_qty: "2 BTC", qty: "3 BTC" })[1].endsWith(J({ price: "1", n: "2 BTC", qty })))
        && pe({ reason: "stop_short", change: "stuck", contracts: 300, price: "1", stop_qty: "2 BTC", qty: "3 BTC" })[1].endsWith(J({ price: "1", n: "2 BTC", qty: "3 BTC", to: "tm.qtyContracts" + J({ qty: "3 BTC", c: "300" }) }))
        && J(pe({ reason: "left_to_user", change: "down", price: "1", stop_qty: "2 BTC", qty: "1 BTC", unsure: true })) === J(["tr.ov.evProtectLeftSize" + J({ stop: "tm.stopSl" }), "tr.ov.evProtectLeftSizeWasNote" + J({ price: "1", n: "2 BTC", qty: "1 BTC" }), 2])
        && J(pe({ reason: "left_to_user", change: "up", price: "1", stop_qty: "2 BTC", qty: "2 BTC", unsure: true })) === J(["tr.ov.evProtectLeftSize" + J({ stop: "tm.stopSl" }), "tr.ov.evProtectLeftSizeSameNote" + J({ price: "1", n: "2 BTC", qty: "2 BTC" }), 2])
        && J(pe({ reason: "left_to_user", change: "closed", price: "1", stop_qty: "2 BTC", qty: "0 BTC" })) === J(["tr.ov.evProtectLeftClosed" + J({ stop: "tm.stopSl" }), "tr.ov.evProtectLeftClosedNote" + J({ price: "1", n: "2 BTC", qty: "0 BTC" }), 1])
        && J(pe({ reason: "left_to_user", change: "closed", price: "1", stop_qty: "2 BTC", qty: "0 BTC", unsure: true })) === J(["tr.ov.evProtectLeftClosed" + J({ stop: "tm.stopSl" }), "tr.ov.evProtectLeftClosedMaybeNote" + J({ price: "1", n: "2 BTC", qty: "0 BTC" }), 1])
        && J(pe({ reason: "left_to_user", change: "down_all", price: "1", stop_qty: "2 BTC", qty: "0 BTC" })) === J(["tr.ov.evProtectLeftSize" + J({ stop: "tm.stopSl" }), "tr.ov.evProtectLeftSizeNote" + J({ price: "1", n: "2 BTC", qty: "0 BTC" }), 2])
        && J(pe({ reason: "left_to_user", change: "up" })) === J(["tr.ov.evProtectLeftSize" + J({ stop: "tm.stopSl" }), null, 2])
        && J(pe({ reason: "locked" })) === J(["tr.ov.evProtectLocked", "tr.ov.evProtectLockedNote", 2])
        && pe({ venue: "bitunix", reason: "partial" })[1] === "tr.ov.evProtectPartial" && pe({ reason: "partial" })[1] === "tr.ov.evProtectPartial"); }
    { // CoinW 停損其餘那幾種(網頁 pfStopCase):標題、附註、級別各一列;值不齊換成通用那句,不留 {price} 之類的空格
      const V = { price: "50,000", stop_qty: "0.008 BTC", qty: "0.003 BTC", stop_kind: "sl" }, K = "tr.ov.evProtect";
      const pe = (d) => { const x = trEventText("protect_not_resized", { venue: "coinw", symbol: "BTCUSDT", side: "long", ...V, ...d }) || []; return [x[0].replace(/\{.*$/, "").replace(/^t(m|r\.ov)\.evProtect/i, ""), String(x[1] || "").replace(/\{.*$/, "").replace(/^t(m|r\.ov)\.evProtect/, ""), x[2]].join("|"); };
      const M = { maybe_yours: true }, F = { reason: "failed" }, L = { reason: "left_to_user" }, S = { reason: "stop_short" };
      const want = [[{ ...F, gave_up: true }, "NotPlaced|NotPlacedNote|1"], [{ reason: "missing", gave_up: true, ...M }, "NotPlaced|NotPlacedNote|1"],
        [{ ...L, ...M, change: "closed" }, "MaybeClosed|MaybeClosedNote|1"], [{ ...L, ...M, change: "closed", count: 2 }, "MaybeClosed|MaybeClosedManyNote|1"], [{ ...L, ...M, change: "up" }, "MaybeSize|MaybeSizeNote|1"], [{ ...L, ...M, change: "down", qty: "" }, "MaybeSize|NotDoneNote|1"],
        [{ ...L, ...M, change: "closed", unsure: true }, "Unread|MaybeGoneNote|1"], [{ ...F, ...M, unsure: true }, "Unread|MaybeGoneNote|2"], [{ ...F, ...M, unsure: true, price: "" }, "Unread|NotDoneNote|2"], [{ ...L, ...M, change: "down", unsure: true }, "MaybeSize|MaybeSizeWasNote|1"], [{ ...L, ...M, change: "down", unsure: true, count: 2 }, "Unread|NotDoneNote|1"],
        [{ ...L, ...M, change: "down", unsure: true, qty: "0.008 BTC" }, "Unread|NotDoneNote|2"], [{ ...L, ...M, change: "down", unsure: true, qty: "" }, "Unread|NotDoneNote|1"], [{ ...L, ...M, change: "up", unsure: true }, "Unread|NotDoneNote|1"],
        [{ ...L, ...M, change: "down", count: 2 }, "MaybeSize|MaybeSizeTwoNote|1"], [{ ...S, ...M, change: "stuck", count: 3 }, "MaybeSize|MaybeSizeManyNote|1"],
        // 用戶自己在交易所把停損撤掉、改小,或改了價格、Blave 改回來的
        [{ reason: "no_stop_by_user", change: "cancelled", price: "", stop_qty: "", qty: "" }, "Missing|UserOffNote|1"], [{ reason: "no_stop_by_user", change: "resized" }, "Short|UserResizedNote|1"], [{ reason: "no_stop_by_user", change: "resized", stop_qty: "" }, "Short||1"], [{ reason: "no_stop_by_user" }, "NotDone|NotDoneNote|1"],
        [{ reason: "price_put_back", user_price: "51,000" }, "PutBack|PutBackNote|2"], [{ reason: "price_put_back", user_price: "51,000", price: "" }, "PutBack|PutBackBareNote|2"], [{ ...S, ...M, change: "stuck" }, "MaybeSize|MaybeSizeNote|1"], [{ ...S, ...M, change: "fired" }, "Short|NotDoneNote|1"], [{ ...F, ...M, why: "tp_short" }, "MaybeSize|MaybeSizeNote|2"],
        [{ ...F, ...M, why: "price" }, "NotDone|NotDoneNote|2"], [{ reason: "stop_stuck", change: "moved", ...M }, "NotDone|NotDoneNote|1"], [{ reason: "took_yours", ...M }, "Took|TookNote|1"],
        [{ ...F, why: "price" }, "OldPrice|OldPriceNote|2"], [{ reason: "stop_stuck", change: "price" }, "OldPrice|OldPriceNote|2"], [{ reason: "stop_stuck", change: "price", price: "" }, "Stuck||1"], [{ ...F, why: "unread" }, "Unread|OverUnreadNote|2"], [{ ...F, why: "unread", qty: "" }, "NotDone|NotDoneNote|2"], [{ ...F, unsure: true }, "Unread|UnreadNote|2"],
        [{ reason: "stops_alike", count: 2 }, "Alike|AlikeNote|1"], [{ reason: "stops_alike", count: 1 }, "NotDone|NotDoneNote|1"], [{ ...F, why: "full" }, "NotDone|NotDoneNote|2"], [{ ...F, venue: "coinw__a2" }, "NotDone|NotDoneNote|2"], [{ ...F, venue: "kucoin", stops_follow_book: true }, "NotDone|NotDoneNote|2"], [{ ...F, venue: "kucoin", stops_follow_book: true, why: "price" }, "OldPrice|OldPriceNote|2"], [{ reason: "price_put_back" }, "PutBack|PutBackBareNote|2"],
        // 先前被改大、Blave 後來減碼
        [{ reason: "larger_by_user", change: "down" }, "EnlargedTitle|EnlargedNote|2"], ...["price", "stop_qty", "qty"].map((k) => [{ reason: "larger_by_user", change: "down", [k]: "" }, "NotDone|NotDoneNote|2"]),
        // 下單暫停中 Blave 的部位變小
        [{ reason: "larger_paused", change: "down" }, "LargerPausedTitle|LargerPausedNote|2"], [{ reason: "larger_paused", change: "down", unsure: true }, "LargerPausedTitle|OverUnreadNote|2"], [{ reason: "larger_paused", change: "down", qty: "" }, "NotDone|NotDoneNote|2"],
        // KuCoin 的單筆:只叫他撤
        ...[[{}, "LargerPausedTitle|OneNote|2"], [{ frozen: true, venue: "kucoin__a2" }, "LargerPausedTitle|OneNote|2"], [{ unsure: true }, "Unread|OneWasNote|2"], [{ price: "" }, "NotDone|NotDoneNote|2"], [{ stop_qty: "" }, "NotDone|NotDoneNote|2"]].map(([d, w]) => [{ reason: "larger_paused", change: "down", venue: "kucoin", stops_follow_book: true, ...d }, w]),
        [{ reason: "no_take_profit", venue: "kucoin", stops_follow_book: true, price: "", stop_qty: "", qty: "" }, "NoTpTitle|NoTp|2"], [{ reason: "no_take_profit", venue: undefined, stops_follow_book: true }, "NotDone|NotDoneNote|2"],
        // 停損沒平掉、Blave 用市價補平了;值不齊用通用句
        [{ reason: "closed_by_blave", venue: "kucoin", stops_follow_book: true, stop_qty: "" }, "Closed|ClosedNote|1"], ...["price", "qty"].map((k) => [{ reason: "closed_by_blave", venue: "kucoin", stops_follow_book: true, [k]: "" }, "NotDone|NotDoneNote|1"]), [{ reason: "made_up_later", venue: "kucoin", stops_follow_book: true }, "NotDone|NotDoneNote|2"],
        // 好幾張加起來的:不叫他把「那張」改成 Blave 的數量
        ...[[{ reason: "larger_many", change: "down", paused: true }, "LargerPausedTitle|ManyNote|2"], [{ reason: "larger_many", frozen: true, each_over: true }, "LargerPausedTitle|ManyNote|2"], [{ reason: "larger_many", unsure: true }, "Unread|ManyWasNote|2"], [{ reason: "failed", why: "unread_many" }, "Unread|ManyWasNote|2"], [{ reason: "stop_short", change: "stuck_many" }, "Short||1"]]
          .flatMap(([d, w]) => [[d, w], ...(d.reason === "stop_short" ? [] : [{ count: 1 }, { count: undefined }, { price: "" }, { stop_qty: "" }, { qty: "" }, { venue: undefined }].map((g) => [{ ...d, ...g }, "NotDone|NotDoneNote|2"]))]).map(([d, w]) => [{ venue: "kucoin", stops_follow_book: true, count: 3, ...d }, w]),
        // 標題帶交易所名的那兩種:帶旗標的別家也用自己那句,讀不到是哪一家用通用句
        ...[["larger_by_user", "EnlargedTitle|EnlargedNote|2"], ["larger_paused", "LargerPausedTitle|OneNote|2"]].flatMap(([reason, line]) => [[{ reason, change: "down", venue: "kucoin", stops_follow_book: true }, line], [{ reason, change: "down", venue: undefined, stops_follow_book: true }, "NotDone|NotDoneNote|2"]]),
        [{ ...F, change: "up", venue: "stockcoin" }, "NotResized|FailedUp|2"], [{ ...S, change: "stuck" }, "Short|ShortSetNote|1"], [{ ...S, change: "stuck", paused: true }, "Short|ShortSetNote|1"]];
      const got = want.map(([d]) => pe(d));
      ok("CoinW 停損那幾則:標題、附註、級別照 gave_up → maybe_yours → why 選;值不齊用通用句", J(got) === J(want.map((x) => x[1])), J(got.filter((g, i) => g !== want[i][1])));
      const raw = (d) => trEventText("protect_not_resized", { venue: "coinw", symbol: "BTCUSDT", side: "long", ...V, ...d });
      ok("…標題帶停損／停利與張數、附註的 {to} 接張數:停手那則沒帶是哪一種寫停損停利,tp_short 寫停利,{n} 在「一樣的」那兩句是張數",
        raw({ ...F, gave_up: true, stop_kind: undefined })[0].includes("tm.stopBoth") && raw({ ...F, gave_up: true, stop_kind: "sl" })[0].includes("tm.stopSl") && raw({ ...F, ...M, why: "tp_short" })[0].includes("tm.stopTp")
        && raw({ reason: "stops_alike", count: 2 }).slice(0, 2).every((x) => x.includes('"n":"2"')) && raw({ ...L, ...M, change: "up", contracts: 300 })[1].includes("tm.qtyContracts")
        && /"qty":"0\.003 BTC"/.test(raw({ reason: "no_stop_by_user", change: "resized", contracts: 3 })[1]) && /"user_price":"51,000／70,000"/.test(raw({ reason: "price_put_back", user_price: "51,000/70,000" })[1])
        && ((r) => [0, 1].every((i) => r[i].includes('"venue":"kucoin"')) && r[7] === null)(raw({ reason: "no_take_profit", venue: "kucoin", stops_follow_book: true }))
        && raw({ reason: "larger_by_user", contracts: 3 })[1].includes("tm.qtyContracts")
        && ((r) => r[0].includes('"venue":"kucoin"') && r[7] === null && r[1].includes('"n":"0.008 BTC"') && r[1].includes('"count":"3"') && r[1].includes("tm.qtyContracts"))(raw({ reason: "larger_many", venue: "kucoin", stops_follow_book: true, count: 3, contracts: 3 }))
        && J([{}, { venue: "coinw__a2" }, { price: "" }, { venue: "kucoin", stops_follow_book: true }].map((o) => raw({ reason: "larger_by_user", ...o })[7])) === J([null, "coinw__a2", "coinw", null])
        && raw({ reason: "larger_by_user", venue: "kucoin", stops_follow_book: true })[0].includes('"venue":"kucoin"') && raw({ reason: "larger_paused", venue: "coinw__a2" })[0].includes('"venue":"coinw"')
        && J(["okx", undefined].map((venue) => raw({ reason: "larger_by_user", venue })[0])) === J(["tr.ov.evProtectNotResized", "tr.ov.evProtectNotResized"]));
      const KC = { venue: "kucoin", stops_follow_book: true, change: "down" };
      ok("…標題沒寫交易所的(讀不到),列上照寫是哪一家;寫了的才拿掉", J([{ reason: "larger_paused", unsure: true }, { reason: "larger_many", unsure: true, count: 3 }, { reason: "failed", why: "unread_many", count: 3 }, { reason: "larger_paused" }, { reason: "larger_many", count: 3 }].map((o) => raw({ ...KC, ...o })[7])) === J(["kucoin", "kucoin", "kucoin", null, null]));
      const SP = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")(), tab = src.slice(src.indexOf('= { not_placed: ["tr.ov.evProtectNotPlaced"'));
      const heads = [...tab.slice(0, tab.indexOf("}[kase]")).matchAll(/[:?] \["([^"]+)"/g)].map((m) => m[1]);
      ok("…標題有沒有 {venue} 跟 key 的 …Title 對得上(兩語)", heads.length > 20 && ["zh", "en"].every((l) => heads.every((k) => typeof SP[l][k] === "string" && SP[l][k].includes("{venue}") === /Title$/.test(k))), J(heads)); }
    { // Bitunix 進連接框(0.1.68):顯示名由 CX_VENUES 給,不再有特例
      const lab = src.slice(src.indexOf("function trVenueLabel("), src.indexOf("function trIsPaper("));
      const cxv = /const CX_VENUES = \{([\s\S]*?)\};/.exec(src)[1];
      ok("CX_VENUES 有 bitunix(label Bitunix);trVenueLabel 不再有 bitunix 特例",
        /bitunix: \{ label: "Bitunix", env: "BITUNIX"/.test(cxv) && !/"bitunix"/.test(lab)); }
    ok("0.1.58 hang_watch 的暫停(P3):事件列寫自動暫停、附註反覆卡住,不寫成用戶按的;暫停原因句照 source 選字",
      /head = t\(lv === 1 \|\| d\.source === "hang_watch" \? "tr\.ov\.evHaltAuto"/.test(src)
      && / : d\.source === "hang_watch" \? t\("tr\.ov\.evHaltHangNote"\)/.test(src)
      && /if \(halt\.source === "hang_watch"\) body\.append\(" ", trEl\("span", "dim", "— " \+ t\("tr\.ov\.evHaltHangNote"\)\)\);/.test(src)
      && /if \(H && rk !== "machine" && !z && r\.halt && r\.halt\.source === "hang_watch"\) return t\(rows \? "tr\.haltHangWatchRows" : "tr\.haltHangWatch"\);/.test(src));
    ok("strategy_failed 說明只寫原因(SPEC-0170-event-merge §2;舊句「這一輪沒有產生訊號」不再出):DataAccessError(含模組前綴)→ 沒有資料權限(只一次的那句 evStrategyFailedNoData);transient → 資料源沒回應;有錯誤輸出 → 程式出錯(不印原文);沒有 error、非字串 → 沒有留下錯誤訊息",
      trEventText("strategy_failed", { error: "Traceback ...\nlib.data.DataAccessError: Blave data is not reachable" })[1] === "tr.ov.evStrategyFailedNoData"
      && trEventText("strategy_failed", { error: "fetch_data() raised while checking freshness: x\nDataAccessError: y" })[1] === "tr.ov.evStrategyFailedNoData"
      && trEventText("strategy_failed", { error: "KeyError: 'close'" })[1] === "tr.ov.evStrategyFailedReasonCode"
      && trEventText("strategy_failed", { error: "MyDataAccessErrorish" })[1] === "tr.ov.evStrategyFailedReasonCode"
      && trEventText("strategy_failed", { error: "UsStockUnavailable: x", transient: true })[1] === "tr.ov.evStrategyFailedReasonTransient"
      && trEventText("strategy_failed", {})[1] === "tr.ov.evStrategyFailedReasonNone" && trEventText("strategy_failed", { error: 42 })[1] === "tr.ov.evStrategyFailedReasonNone"
      && trEventText("strategy_failed", { error: "  \n " })[1] === "tr.ov.evStrategyFailedReasonNone");
    ok("close_order_cut:改小 P3 一般字、整張撤掉 P2,字相同,標題加一句;別家不畫", J(trEventText("close_order_cut", { venue: "kucoin", symbol: "BTCUSDT" }).slice(0, 3)) === J(["tr.ov.evCloseCut", "tr.ov.evCloseCutNote", 3]) && trEventText("close_order_cut", { venue: "okx" }) === null
      && J(trEventText("close_order_cut", { venue: "kucoin", symbol: "BTCUSDT", gone: true, order: "1" }).slice(0, 3)) === J(["tr.ov.evCloseCut", "tr.ov.evCloseCutNote", 2]));
    ok("venue_mode_switched(Bitget 換帳戶類型、倉位全對上):P3 一般字、照 mode 選句、沒有註解;別家不畫",
      J(trEventText("venue_mode_switched", { venue: "bitget", mode: "uta" }).slice(0, 3)) === J(["tr.ov.evBitgetUta", null, 3])
      && trEventText("venue_mode_switched", { venue: "bitget", mode: "classic" })[0] === "tr.ov.evBitgetClassic"
      && trEventText("venue_mode_switched", { venue: "okx", mode: "uta" }) === null
      && trEventText("venue_mode_switched", { venue: "bitget", mode: "uta", stops_unknown: true })[1] === "tr.ov.evBitgetStopsUnknown"
      && trEventText("venue_mode_switched", { venue: "bitget", mode: "uta", stops_unknown: true })[2] === 3);
    { const ns = trEventText("venue_stops_missing", { venue: "bitget", mode: "uta", unreadable: false, legs: [{ symbol: "ACNUSDT", side: "short" }, { symbol: "x", side: "up" }] });
      const nu = trEventText("venue_stops_missing", { venue: "bitget", mode: "uta", unreadable: true, legs: [{ symbol: "NVDAUSDT", side: "long" }] });
      const mainSrc2 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
      ok("venue_stops_missing(換完倉位都對上、有腿沒止損):P1 紅字、列出那幾腿(壞的腿不列)、讀不到用另一句;本機 P1 通知也會叫",
        ns[0] === "tr.ov.evBitgetNoStopUta" && ns[1] === "tr.ov.evBitgetNoStopNote" && ns[2] === 1 && ns[4] === "ACNUSDT tr.rel.short"
        && nu[0] === "tr.ov.evBitgetStopsUnreadUta" && nu[4] === "NVDAUSDT tr.rel.long"
        && trEventText("venue_stops_missing", { venue: "okx", legs: [] }) === null
        && /const P1_TYPES = \[[^\]]*"venue_stops_missing"[^\]]*\]/.test(mainSrc2) && /ev_venue_stops_missing: t\("tm\.evBitgetNoStop"\)/.test(src));
      ok("order_unconfirmed 跟 order_error 一樣只從 order_errors[] 那列畫(雲端事件流不再畫一次,免得同一件事兩列)",
        trEventText("order_unconfirmed", { symbol: "BTCUSDT", strategies: ["a"] }) === null && trEventText("order_error", {}) === null);
      const S4 = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
      ok("讀不到止損單那兩句拆成兩句(每句 ≤25 字,同 api notify.py):統一／經典",
        S4.includes('"tr.ov.evBitgetStopsUnreadUta": "Bitget 換成統一帳戶後讀不到止損單。以下倉位當成沒有止損："')
        && S4.includes('"tr.ov.evBitgetStopsUnreadClassic": "Bitget 換成經典帳戶後讀不到止損單。以下倉位當成沒有止損："'));
      ok("沒有止損那則標題也以全形冒號收尾(同讀不到那則),英文同步;冒號後面接清單不補空格",
        S4.includes('"tr.ov.evBitgetNoStopUta": "Bitget 換成統一帳戶後，以下倉位沒有止損："') && S4.includes('"tr.ov.evBitgetNoStopClassic": "Bitget 換成經典帳戶後，以下倉位沒有止損："')
        && S4.includes('these positions have no stop-loss:"')
        && /if \(code\) body\.append\(typeof head === "string" && \/：\$\/\.test\(head\) \? "" : " ", trEl\("span", "mono", code\)\);/.test(src)); }
    const mc = trEventText("manual_close_required", { exchange: "capital", symbols: "TMF, TXF", reason: "x" }), mc0 = trEventText("manual_close_required", { symbols: "" });
    ok("manual_close_required:帶標的時接在後面;symbols 空字串只講那一句;註解同網頁", mc[0] === "tr.ov.evManualClose" && mc[4] === "TMF, TXF" && mc[1] === "tr.ov.evManualCloseNote" && mc0[0] === "tr.ov.evManualClose" && !mc0[4]);
    // snapshot_lag(api cf3ce179 起群益、統一都分流成 manual_close_required):講「沒替哪家平倉」,不再說群益;券商名照對照表
    const lagC = trEventText("manual_close_required", { exchange: "capital", symbols: "TMF", reason: "snapshot_lag" }),
      lagP = trEventText("manual_close_required", { exchange: "president", symbols: "", reason: "snapshot_lag" }),
      lagS = trEventText("manual_close_required", { exchange: "sinopac", symbols: "TXF", reason: "snapshot_lag" }), fbS = trEventText("tw_feed_fallback", { venue: "sinopac" }),
      lagX = trEventText("manual_close_required", { exchange: "constructor", reason: "snapshot_lag" }), idC = trEventText("manual_close_required", { exchange: "capital", symbols: "TMF", reason: "identity" });
    const SZ = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
    ok("永豐(sinopac)的快照落後與行情改用 Blave 照對照表寫永豐,不是「這家券商」",
      lagS[0] === 'tr.ov.evManualCloseLag{"broker":"tr.ov.brokerSinopac"}' && fbS[0] === 'tr.ov.evFeedFallback{"broker":"tr.ov.brokerSinopac"}'
      && SZ.zh["tr.ov.brokerSinopac"] === "永豐" && SZ.en["tr.ov.brokerSinopac"] === "SinoPac");
    ok("manual_close_required snapshot_lag:整句「沒替{券商}平倉：…」(不拆說明);群益／統一照對照表,表外(含 constructor 這種原型名)= 這家券商;身分問題沿用原句",
      lagC[0] === 'tr.ov.evManualCloseLag{"broker":"tr.ov.brokerCapital"}' && lagC[1] === null && lagC[4] === "TMF"
      && lagP[0] === 'tr.ov.evManualCloseLag{"broker":"tr.ov.brokerPresident"}' && !lagP[4] && lagX[0] === 'tr.ov.evManualCloseLag{"broker":"tr.ov.brokerOther"}'
      && idC[0] === "tr.ov.evManualClose" && idC[1] === "tr.ov.evManualCloseNote"
      && /const TR_BROKER_KEY = \{ capital: "tr\.ov\.brokerCapital", president: "tr\.ov\.brokerPresident", sinopac: "tr\.ov\.brokerSinopac", fubon: "tr\.ov\.brokerFubon", touchance: "tr\.ov\.brokerTouchance" \};/.test(src) 
      && /Object\.prototype\.hasOwnProperty\.call\(TR_BROKER_KEY, d\.exchange\) \? TR_BROKER_KEY\[d\.exchange\] : "tr\.ov\.brokerOther"/.test(src));
    ok("…整句與 api notify.py _MANUAL_CLOSE_SNAPSHOT_LAG 逐字同(去掉 🚨,{broker_zh}、{app_zh} → {broker}、{broker} app);券商短名同 _VENUE_NAMES",
      SZ.zh["tr.ov.evManualCloseLag"] === "沒替{broker}平倉：還沒讀到最新的部位。到{broker} app 看過委託再平。"
      && SZ.en["tr.ov.evManualCloseLag"] === "Not closed on {broker}: Blave hasn’t read the latest positions yet. Check your orders in {broker}’s app before closing there." && !("tr.ov.evManualCloseLagNote" in SZ.zh)
      && SZ.zh["tr.ov.brokerCapital"] === "群益" && SZ.zh["tr.ov.brokerPresident"] === "統一" && SZ.en["tr.ov.brokerCapital"] === "Capital" && SZ.en["tr.ov.brokerPresident"] === "President" && SZ.zh["tr.ov.brokerOther"] === "這家券商" && SZ.en["tr.ov.brokerOther"] === "your broker"); }
  { // 設計稽核可後修 §3-1:雲端的投資組合策略那句講真話;L3:框開著時變成讀不到設定 → 送出前再擋一次;L2:=absent 講明
    ok("order-copy #12 沒撥過款的投資組合策略:金額表那一列講「要先更新」(雲端 tr.typeCHost、本機 tr.typeC),tr.cloud.typeC 退役", /if \(locked\) first\.appendChild\(trEl\("span", "pf-note", cloud \? t\("tr\.typeCHost"\) : t\("tr\.typeC"\)\)\);/.test(src) && !/tr\.cloud\.typeC/.test(src));
    const save = src.slice(src.indexOf("function trCfOpen("), src.indexOf("\nfunction ", src.indexOf("function trCfOpen(") + 1));
    const gate = "if (trWith(S, () => trStored() === null || trCfgUnread(trReport())))";
    ok("L3 存金額:確認框按下之後、送出之前再查一次設定讀不讀得到", save.indexOf(gate) > save.indexOf("onOk: async () => {") && save.indexOf(gate) < save.indexOf('trSend(S, "amounts"'));
    const run = src.slice(src.indexOf("async function cdelRun("), src.indexOf("\nfunction cdelBoth"));
    ok("L2 刪除回 =absent:不當成刪掉了(不壓抑列),講「主機上本來就沒有」", /if \(res && res\.ok && \/=absent\$\/\.test\(String\(res\.result \|\| ""\)\)\) \{/.test(run)
      && run.indexOf("=absent") < run.indexOf("CDEL.gone.set(") && /t\("cdel\.absent"\)/.test(run)); }
  { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), acss = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.css"), "utf8");
    ok("設計稽核必修:灰記號真的是灰的;設定窗與確認框有字型(掛在 html, body,不只 .app);關於的小點已拿掉(spec-desktop-settings-cleanup §1-1)",
      /\.verdict\.is-calm \.fault-mark \{ background: var\(--ink-3\); \}/.test(css) && /html, body \{[^}]*font-family: var\(--font-sans\)/.test(acss)
      && !/\.up-dot/.test(acss));
    ok("設計稽核(版面):框標題一律貼左、確認框與連接框的腳都換行(目的地那一行獨占一列)、文字鈕停用灰階退場、關於那顆本機鈕對齊、.app 不重複宣告字型",
      /\.modal-head > h6 \{ margin-right: auto; \}/.test(acss) && /\.del-modal \.modal-foot, \.cx-modal \.modal-foot \{ flex-wrap: wrap; \}/.test(acss)
      && /\.btn-quiet:disabled, \.btn-quiet:disabled:hover \{ color: var\(--ink-disabled\); cursor: not-allowed; text-decoration: none; \}/.test(acss)
      && /\.btn-quiet \{\n  flex: none; padding: 0;/.test(acss) && !/\.app \{[^}]*font-family/.test(acss) && !/\.set-about \.st\.bad|\.up-cf/.test(acss)
      && /#strat-list-cloud \.strat-wrap:is\(:hover, :has\(:focus-visible\)\):where\(:has\(\.cs-del:not\(:disabled\)\)\) \.strat-row \{ padding-right: calc\(var\(--space-32\) \+ var\(--space-8\)\); \}/.test(css));
    { const en = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "en.po"), "utf8");
      ok("停機那幾句 en 用彎撇號(同檔其他句;事件列 tr.ov.evRestartStoppedNote 0127b1 改成沒有撇號的一句)", ["tr.cloud.restartStopped", "tr.restartStoppedLocal", "tm.evRestartStoppedNote", "tr.cloud.means.4"]
        .every((k) => { const m = en.match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]*)"')); return m && !/'/.test(m[1]) && /’/.test(m[1]); })); }
    { const en = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "en.po"), "utf8"), g2 = (k) => (en.match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]*)"')) || [])[1];
      ok("主機重開那句 en 同網頁 workspace_pf_paused_restart、這台電腦那句(tr.restartStoppedLocal)同句型:兩句拆開、不用破折號(copy.md 介面標點 #6);沒連帳戶那句 tr.cloud.restartNoAccountZ 已刪(頁首簡化後沒人用、字還叫人按已拿掉的〔解除暫停〕)", g2("tr.cloud.restartStopped") === "The machine restarted, so no orders are going out. Nothing is managing your positions, and stops won’t run. Press Start Trading to resume."
        && g2("tr.cloud.restartNoAccountZ") === undefined
        && g2("tr.restartStoppedLocal") === "Blave was restarted, so no orders are going out. Nothing is managing your positions, and stops won’t run. Press Start Trading to resume."); }
    ok("「暫停下單」文字鈕:--ink-2、熱區跟主鈕等高", /\.main-head \.tr-go-stop \{ color: var\(--ink-2\); min-height: 32px;/.test(css)); }
  { // S5 雲端連接的結果句
    let trVenueLabel = (v) => v.toUpperCase();
    var CXF = { env: "cloud", venue: "okx" }, cxCloudIp = () => "1.2.3.4", trSendError = (r) => (r.machineState === "stopped" ? "" : "send:" + r.error);
    eval(src.slice(src.indexOf("function trRejectText("), src.indexOf("/* 部位表點策略名的落點")));
    var trRouteVenue = () => "KuCoin"; eval(src.slice(src.indexOf("const CX_KUCOIN_TEXT = "), src.indexOf("function cxChkTextVenue(")).replace("const ", "var "));
    eval(src.slice(src.indexOf("function cxChkTextCloud("), src.indexOf("const cxCalm")));
    const T = (code, detail) => cxChkTextCloud({ code, detail: detail || {} });
    ok("雲端連 KuCoin:因地區限制、統一帳戶照這台電腦那幾句,不印原文", ["[order_reject:region_blocked] KuCoin /x code=40010", "KuCoin [kucoin_account_mode:unified] x"].map((x) => T("REJECTED", { error: "kucoin did not accept this key: " + x })).join() === ["cx.err.kucoinRegion", "cx.err.kucoinUta"].map((k) => t(k, { venue: "KuCoin" })).join());
    ok("KuCoin 的金鑰比程式認得的新:雲端講先更新主機程式,這台電腦講先更新 Blave;其他幾種金鑰兩邊同一句", T("REJECTED", { error: "kucoin did not accept this key: KuCoin [kucoin_key_newer] x" }) === 'cx.venueUpdate{"venue":"KuCoin"}'
      && cxKucoinText("KuCoin [kucoin_key_newer] x") === 'cx.chk.noCheckV{"venue":"KuCoin"}' && T("REJECTED", { error: "KuCoin [kucoin_key_old] x" }) === cxKucoinText("KuCoin [kucoin_key_old] x"));
    { const ST = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
      ok("本機時鐘不準:Windows 換 cx.chk.clock.win(Windows 設定的路徑,不寫「系統設定」)", /c === "CLOCK" \? t\(window\.blave\.platform === "win32" \? "cx\.chk\.clock\.win" : "cx\.chk\.clock", \{ venue: trVenueLabel\(CXF\.venue, true\) \}\)/.test(src)
        && ["zh", "en"].every((l) => ["cx.chk.clock", "cx.chk.clock.win"].every((k) => ST[l][k].includes("{venue}") && !/Binance/.test(ST[l][k])))
        && /Windows 設定 › 時間與語言/.test(ST.zh["cx.chk.clock.win"]) && !/系統設定/.test(ST.zh["cx.chk.clock.win"]) && /Windows Settings/.test(ST.en["cx.chk.clock.win"])); }
    ok("S5 每個代號一句;時鐘 / 網路 / 限速三種用雲端版", T("CLOCK") === "cx.chk.clockCloud" && T("NETWORK") === 'cx.chk.networkCloud{"venue":"OKX"}' && T("RATE_LIMITED") === "cx.chk.rateCloud"
      && T("RATE_BANNED") === "cx.chk.bannedCloud" && T("RATE_BACKOFF") === "cx.chk.backoffCloud" && T("IP_OR_KEY") === "cx.chk.ipOrKey" && T("INCOMPLETE_PAIR") === "cx.chk.incomplete" && T("TRADING_DISABLED") === "cx.chk.trading");
    ok("S5 主機綁定前問過交易所、帳戶設定要改:只印 lib 那一句,不印例外名、代碼與標記",
      T("REJECTED", { error: "ValueError: REJECTED: [order_reject:key_permission] 這個 Bitunix 帳戶是雙向持倉" }) === 'tr.cloud.cmdRejected{"err":"這個 Bitunix 帳戶是雙向持倉"}');
    ok("S5 提領不再擋(沒有 WITHDRAW_ENABLED 那句、走不明);拒絕原文截 200、結果不明不叫人重按、主機停了講停機", T("WITHDRAW_ENABLED") === "cx.chk.unknown" && !/cx\.chk\.withdraw/.test(src)
      && T("REJECTED", { error: "z".repeat(300) }) === 'tr.cloud.cmdRejected{"err":"' + "z".repeat(200) + '"}' && T("CMD_UNKNOWN") === "tr.cloud.cxUnknown"
      && T("UNDELIVERED", { error: "MACHINE_NOT_RUNNING", machineState: "stopped" }) === "side.stopped" && T("UNDELIVERED", { error: "RATE_LIMITED" }) === "send:RATE_LIMITED"); }
  { // 本機綁 OKX 等四家:LIB_BROKEN 是這台電腦的程式壞了(帶原因、叫人回報),UNKNOWN 只留給交易所回應看不懂
    const fn = src.slice(src.indexOf("const CX_KUCOIN_TEXT = "), src.indexOf("function cxChkText("));
    const ctx = require("vm").createContext({ CXF: { env: "local", venue: "okx" }, CX_VENUES: { okx: { label: "OKX", pass: true } }, trVenueLabel: () => "OKX", trErrToken: () => null,
      t: (k, o) => k + (o ? JSON.stringify(o) : "") });
    require("vm").runInContext(fn, ctx);
    const TV = (code, detail) => require("vm").runInContext("cxChkTextVenue(" + J({ code, detail: detail || {} }) + ")", ctx);
    { // 稽核 v052 B4:TRADING_DISABLED／IP_OR_KEY 不准落到 Binance 那兩句(「上面的 IP」「Binance 拒絕」),本機與雲端同一條。IP 放哪:這台電腦畫在錯誤句下面(cxIpAddFor),雲端常駐步驟 1
      const ST4 = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
      const cx2 = require("vm").createContext({ CXF: { env: "local", venue: "okx" }, CX_VENUES: { okx: { label: "OKX", pass: true } }, trVenueLabel: () => "OKX", trErrToken: () => null,
        BINANCE: "binance", PAPER: "paper", cxChkTextCloud: (r) => "cloud:" + r.code, cxSendFailText: () => "send", window: { blave: { platform: "darwin" } }, t: (k, o) => k + (o ? JSON.stringify(o) : "") });
      require("vm").runInContext(fn + "\n" + src.slice(src.indexOf("function cxChkText("), src.indexOf("function cxSendFailText(")), cx2);
      const TX = (env, venue, code) => { cx2.CXF.env = env; cx2.CXF.venue = venue; cx2.CXF.ip = "1.2.3.4"; return require("vm").runInContext("cxChkText(" + J({ code, detail: {} }) + ")", cx2); };
      const want = { TRADING_DISABLED: 'cx.chk.tradingV{"venue":"OKX"}', IP_OR_KEY: 'cx.chk.ipOrKeyV{"venue":"OKX"}' };
      ok("B4:OKX 等四家遇 TRADING_DISABLED／IP_OR_KEY → 帶 {venue} 的 V 句(本機、雲端都是);Binance 照舊 cx.chk.trading／ipOrKey(IP 在上面常駐)",
        Object.keys(want).every((c) => TV(c) === want[c] && TX("local", "okx", c) === want[c] && TX("cloud", "okx", c) === want[c])
        && TX("local", "binance", "TRADING_DISABLED") === "cx.chk.trading" && TX("local", "binance", "IP_OR_KEY") === "cx.chk.ipOrKey" && TX("cloud", "binance", "IP_OR_KEY") === "cloud:IP_OR_KEY",
        J(Object.keys(want).map((c) => [TV(c), TX("local", "okx", c), TX("cloud", "okx", c)])));
      const kcSay = (reason) => { cx2.CXF.venue = "kucoin"; return require("vm").runInContext("cxChkTextVenue(" + J({ code: "REJECTED", detail: { reason } }) + ")", cx2); };
      ok("KuCoin 說金鑰、密碼、簽名或 IP 不對(400003–400006):跟雲端同一句;其他原因照印", ["400003", "400004", "400005", "400006"].every((c) => kcSay("KucoinError: kucoin /api/v1/account-overview code=" + c + ": Invalid KC-API-PASSPHRASE") === want.IP_OR_KEY)
        && kcSay("KucoinError: kucoin /x code=400007: y").startsWith("cx.chk.rejectedV"), J(kcSay("code=400004: x")));
      ok("B4:兩句 V 版兩語都帶 {venue}、不指方向(上面／下面／above／below)、不寫死 Binance",
        ["cx.chk.tradingV", "cx.chk.ipOrKeyV"].every((k) => ["zh", "en"].every((l) => /\{venue\}/.test(ST4[l][k] || "") && !/上面|下面|above|below|Binance/i.test(ST4[l][k]))), J(["zh", "en"].map((l) => [ST4[l]["cx.chk.tradingV"], ST4[l]["cx.chk.ipOrKeyV"]]))); }
    const ST = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
    ok("本機 LIB_BROKEN → cx.chk.libBrokenV(帶 venue 與原因,截 200);UNKNOWN 照舊 unknownV;WITHDRAW_ENABLED 沒有專屬句了",
      TV("LIB_BROKEN", { reason: "lib/account_okx.py could not load (SyntaxError)" }) === 'cx.chk.libBrokenV{"venue":"OKX","reason":"lib/account_okx.py could not load (SyntaxError)"}'
      && TV("LIB_BROKEN", { reason: "q".repeat(300) }) === 'cx.chk.libBrokenV{"venue":"OKX","reason":"' + "q".repeat(200) + '"}' && TV("UNKNOWN") === 'cx.chk.unknownV{"venue":"OKX"}' && TV("WITHDRAW_ENABLED") === null);
    ok("cx.chk.libBrokenV 兩語都有 {venue}{reason}、講這台電腦、叫人回報;提領那幾句已從字串表移除、IP 白名單那兩句(cx.ip.line／cx.chk.ipAdd)只講白名單,權限在步驟 1 的 cx.perm",
      ["zh", "en"].every((l) => /\{venue\}/.test(ST[l]["cx.chk.libBrokenV"]) && /\{reason\}/.test(ST[l]["cx.chk.libBrokenV"]))
      && /這台電腦/.test(ST.zh["cx.chk.libBrokenV"]) && /回報/.test(ST.zh["cx.chk.libBrokenV"]) && /this computer/.test(ST.en["cx.chk.libBrokenV"]) && /report/i.test(ST.en["cx.chk.libBrokenV"])
      && ["cx.chk.withdraw", "cx.chk.withdrawV", "cx.note.wdUnchecked"].every((k) => !(k in ST.zh) && !(k in ST.en))
      && ["cx.ip.line", "cx.chk.ipAdd"].every((k) => /白名單/.test(ST.zh[k]) && !/建議|拒絕|務必/.test(ST.zh[k]) && /whitelist/i.test(ST.en[k]) && !/suggest|refuse|reject/i.test(ST.en[k])) && /不勾提領/.test(ST.zh["cx.perm"])); }
  var fnS = (n) => src.slice(src.indexOf("function " + n + "("), src.indexOf("\nfunction ", src.indexOf("function " + n + "(") + 1));
  { // audit-trading-ux 1-2(A′):HALT 依 source 分支,規則同 api agent_event_copy
    ok("A′ 來源:portfolio / web / user / flatten / desktop 與缺欄位 = A;reconciler 與認不得的來源 = A′",
      ["portfolio", "web", "user", "flatten", "desktop"].every((x) => !trHaltStopsAll({ halted: true, source: x }))
      && [undefined, null, {}, { halted: true }, { halted: true, source: "" }, { halted: true, source: 7 }].every((h) => !trHaltStopsAll(h))
      && trHaltStopsAll({ halted: true, source: "reconciler" }) && trHaltStopsAll({ halted: true, source: "healthcheck" }));
    const Vh = { paper: { credentials: true, pair: true, order: true, account: true } };
    const H = (src, stopped) => ({ alive: true, report: { venues: Vh, config: { amounts: { a: 100 } }, halt: { halted: true, at: 3, source: src }, reconciler: { alive: true, ...(stopped ? { stopped } : {}) } } });
    TR.st = H("reconciler"); const aP = trStateText("halted"); TR.st = H("portfolio"); const pP = trStateText("halted");
    TR.st = H("reconciler", { reason: "machine_restart", at: 1 }); const bP = trStateText("halted");
    // 頁首簡化 §7:平倉照走的暫停(A)寫成一行 tr.head.pausedKeep;A′ 與重開照舊
    ok("A′ 狀態行:reconciler → 什麼單都不下;portfolio → A(tr.head.pausedKeep);重開(B)仍優先", aP === "tr.halted · tr.haltReasonAll" && pP === "tr.head.pausedKeep" && bP === "tr.halted · tr.cloud.restartStopped");
    // 0.1.27 完全凍結(runtime 帶 halt.freeze + holds_all):用戶按的暫停講「什麼單都不送」、自動暫停照 A′、重開(B)仍優先;凍結時存金額不再講「可能立即下單」
    const F = (src, stopped) => { const x = H(src, stopped); x.report.halt.freeze = true; x.report.halt.holds_all = true; return x; };
    const fz = {}; ["web", "desktop", undefined, "reconciler", "portfolio"].forEach((x) => { TR.st = F(x); fz[String(x)] = trStateText("halted"); });
    TR.st = F("web", { reason: "machine_restart", at: 1 }); const fB = trStateText("halted");
    ok("0.1.27 凍結 狀態行:web / desktop / 沒有 source → tr.head.pausedAll(頁首簡化 §7,一行);reconciler / portfolio → haltReasonAll;重開仍優先",
      ["web", "desktop", "undefined"].every((k) => fz[k] === "tr.head.pausedAll") && fz.reconciler === "tr.halted · tr.haltReasonAll"
      && fz.portfolio === "tr.halted · tr.haltReasonAll" && fB === "tr.halted · tr.cloud.restartStopped", JSON.stringify(fz));
    ok("0.1.27 凍結:trMayFire 為 false(暫停中存金額不會立刻下單);舊 lib 的單純 HALT 照舊 true",
      trMayFire(F("web"), null) === false && trMayFire(H("web"), null) === true);
    const head = (fnS("trPaintHeadText") + fnS("trPaintHead"));
    ok("A′ / B / B0 與帳戶對不上的原因行升正文墨色,用原因句本身定位(前面有「串接失敗 · 」也照升)", /const inkReason = hp\.ink \? \(typeof hp\.ink === "string" \? hp\.ink : text\) : state === "halted" && \(trRestartKind\(hr\) \|\| \(trHaltStopsAll\(hr\.halt\) && !\(trHaltFreeze\(hr\) && trHaltByUser\(hr\.halt\)\)\) \|\| trAcctAsk\(hr\) \|\| trHaltUnexplained\(hr\.halt\)\.length\) \? trHaltReasonText\(hr, TR\.acctDone, \(\) => trHeadBtn\(state\)\.key\) : "";/.test(head)   // B0 不再有那句(設計簡化複看 §1:改寫「已暫停 · 還沒連接交易所」)
      && /const inkAt = inkReason \? vis\.indexOf\(inkReason\) : -1;/.test(head) && !/full === text && !trFailedIds/.test(head.slice(head.indexOf("const inkReason"))));
    ok("事件列(0.1.62):halt 列與 UI 補的 HALT 列,什麼單都不送的暫停只留標題(不帶「什麼單都不送」);平倉照常的舊 lib 暫停照帶 evHaltNote",
      /note = trHlTag\(d\.reason\) \? t\(TR_HL_HALT\[trHlTag\(d\.reason\)\]\) : d\.source === "hang_watch" \? t\("tr\.ov\.evHaltHangNote"\) : trHaltUnconfirmedSym\(d\) != null \? trHaltUnconfirmedNote\(d, evAcct\(d\), r\) : closes \? null\n\s+: trHaltStopsAll\(d\) \|\| trHaltFreeze\(r\) \? null : t\(trEvHaltHlKey\(ev, d, r, evAcct\(d\)\) \|\| "tr\.ov\.evHaltNote"\);/.test(src)
      && /else if \(!closes && trExitsRun\(r\)\) body\.append\(" ", trEl\("span", "dim", "— " \+ t\("tr\.ov\.evHaltNote"\)\)\);/.test(src)   // 頁首簡化稽核 B6:同頁首 trExitsRun(對帳器沒在跑也不講照常)
      && (src.match(/"tr\.ov\.evRestartStoppedNote"/g) || []).length === 1 && /ev_halt_n: t\("tr\.ov\.evRestartStoppedNote"\)/.test(src)); }   // 只剩 P1 通知內文用(範圍外,照舊)
  { // audit 2-1(B0):沒有交易所 + 重開停止
    const B0 = (o) => ({ alive: true, report: { venues: {}, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1, ...o } } } });
    ok("B0 判定:沒交易所 + 重開停著才算;gated:false、沒停、有交易所都不算", trNoAccountStopped(B0({}).report) && trNoAccountStopped(B0({ gated: true }).report)
      && !trNoAccountStopped(B0({ gated: false }).report) && !trNoAccountStopped({ venues: {}, halt: {}, reconciler: {} })
      && !trNoAccountStopped({ ...B0({}).report, venues: { paper: { credentials: true, pair: true, order: true, account: true } } }) && !trNoAccountStopped(null) && !trNoAccountStopped({ error: "x" }));
    TR.st = B0({}); const b0t = trStateText("noaccount"); TR.st = { alive: true, report: { venues: {}, halt: {}, reconciler: {} } }; const n0 = trStateText("noaccount");
    // 設計簡化複看 §1(Wei 12-15 裁示 8):B0 不出〔解除暫停〕,跟沒連接交易所同一個樣子
    ok("B0 狀態行:「已暫停 · 還沒連接交易所」(tr.head.noVenue);一般 noaccount 照舊", b0t === "tr.head.noVenue" && n0 === "tr.noAccount");
    const head = (fnS("trPaintHeadText") + fnS("trPaintHead")), start = fnS("trAskStart"), pc = fnS("trPendingCheck");
    // 設計簡化複看 §1:B0 也不出〔解除暫停〕,跟沒連接交易所同一個樣子——onboard 的〔連接交易所〕就是主鈕(實心)
    ok("B0:不出「啟動下單」也不出「解除暫停」;沒有原因行;onboard 的〔連接交易所〕實心", /const b0 = state === "noaccount" && trNoAccountStopped\(trReport\(\)\);\n/.test(head) && /\n\s*if \(trAllLayer\(\)\) \{\n\s*const pauseAll = trAllStop\(trReport\(\)\);\n(?:[^\n]*\n){3}\s*if \(!pauseAll\) \{ if \(b\) b\.remove\(\); return; \}\n[\s\S]{0,700}?trGoFace\(b, t\("tr\.stop"\), "pause"\); return;\n  \}\n/.test(head) && /\n\s*if \(!stopped && \(b0 \|\| state === "noaccount"[^\n]*\{ if \(b\) \{ if \(document\.activeElement === b\) \$\("tr-h"\)\.focus\(\); b\.remove\(\); \} trPaintGoStop\(false\); trPaintNoAmt\(pend\); return; \}/.test(head)
      && /trEl\("button", "btn-fill", t\("cx\.title"\)\)/.test(src) && !/trPaintGoRel|tr-go-rel/.test(src));
    ok("B0 啟動框與 b0Done 退場(沒有啟動鈕了);解除暫停的框(trAskRelease／trReleaseKind)整段退場", !/restartNoAccountStart|b0Done|trAskRelease|trReleaseKind/.test(src)
      && J(trZView("noaccount", B0({}).report)) === J({ off: true, reason: null, noStart: true }) && trZView("noaccount", { ...B0({}).report, config: { amounts: { a: 5 } } }).release === undefined); }
  { // 1-4 撤回(後端:Type A/C 重開停止期間照跑):啟動框的第二句不分 B
    // Wei 0928 第 3 點:那一句不再獨立成段——一般暫停的併進「補齊部位」的說明,Blave 重開的縮成一句掛在那個選項裡;主機重開(B)照舊不出(新狀態稽核 1-2)
    ok("啟動框的舊訊號句:只有 Blave 重開才掛在「補齊部位」選項裡;tr.startWarn2 / tr.startWarn2Local / tr.startChoice 退役", /const stale = rkS === "app" \|\| \(!!acct && !cloud && trWholeStop\(trWholeReport\(\)\)\);/.test(src) && /warn: \[heldLine, stale \? t\("tr\.opt\.catchStale"\) : null\]\.filter\(Boolean\)/.test(src)
      && !/startWarn2|startChoice|restartStartWarn2/.test(src)); }
  { // S1:C 裡沒有啟動鈕,框裡不能叫人「之後按啟動下單」
    ok("S1 C 的暫停框與存金額框:用不叫人按啟動的那兩句", /trRestartUnconfirmed\(r\) \? t\("tr\.cloud\.closeAllWarn2Unconfirmed"\) : t\(trNoAmounts\(r\) \? "tr\.closeAllWarn2Z" : "tr\.closeAllWarn2"\)/.test(src)
      && !/tr\.cloud\.saveIdle/.test(src)); }   // 存金額框的 idle 那兩句 0.1.24 退場(desktop-portfolio-spec §3.5),框裡不再叫人之後按啟動
  { // 2-2(v4 撤回):C 期間標頭不再有「立即更新到最新版本」——雲端的更新走關於第二行的「更新雲端主機」(app.js upCloudUpdate,0.1.15),標頭沒有第二個入口
    ok("2-2 v4:標頭沒有更新鈕(trPaintGoUpd / trUpdAct / #tr-go-upd 都拿掉;trade.js 只碰 up.cloud.go 一個 up.* 字)", !/trPaintGoUpd|trUpdAct|tr-go-upd|updParked/.test(src) && [...new Set(src.match(/t\("up\.[^"]*"\)/g) || [])].join() === 't("up.cloud.go")' 
      && !/\.main-head \.tr-go-upd \{/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"))); }
  { // 總覽曲線(Wei 09-22):沒紀錄的時段直接連起來;累積損益照雲端 drawOvPnl 零上綠、零下紅、0 是水位線
    const segs = trPnlSegments([{ t: 0, v: 10 }, { t: 10, v: 30 }, { t: 20, v: -10 }, { t: 30, v: -20 }, { t: 40, v: 0 }]);
    const near = (x, y) => Math.abs(x - y) < 1e-9;
    ok("PnL 線段:同側一段一色(>= 0 綠);跨 0 在內插的交越點切開、兩半各取各的色(落在 0 算跨,同 drawOvPnl 切出零長的一段)", segs.length === 6
      && segs[0].pos && segs[0].t0 === 0 && segs[0].t1 === 10
      && segs[1].pos && segs[1].t0 === 10 && near(segs[1].t1, 17.5) && segs[1].v1 === 0 && segs[1].cut1
      && !segs[2].pos && near(segs[2].t0, 17.5) && segs[2].v0 === 0 && segs[2].cut0 && segs[2].t1 === 20
      && !segs[3].pos && !segs[4].pos && segs[4].t1 === 40 && segs[4].v1 === 0 && segs[4].cut1 && segs[5].pos && segs[5].t0 === 40 && segs[5].t1 === 40
      && trPnlSegments([{ t: 0, v: 5 }]).length === 0 && trPnlSegments([]).length === 0);
    ok("PnL 線段:時間差再大也照連(沒有缺口規則)", trPnlSegments([{ t: 0, v: 1 }, { t: 1e6, v: 2 }]).length === 1);
    const draw = fnS("trDrawCurve");
    ok("曲線不斷線:畫圖不看缺口,圓點只有終點是現在或只有一點時才畫(spec empty-no-sentences §1.3);圖下不再出「沒開著的時段」那一句(Wei 0.1.8)", !/TR_GAP_S/.test(draw) && (draw.match(/arc\(/g) || []).length === 1 && /if \(!end\.now && pts\.length > 1\) return;/.test(draw) && !/TR_GAP_S|gapNote/.test(src)
      && /if \(!isPnl\) \{[\s\S]*?trToken\("--color-data-1"\)[\s\S]*?return;\n\s*\}/.test(draw));
    ok("曲線 canvas 字 12px、讀 --font-mono(canon type.md canvas),只有右下角「現在」換 --font-sans(漢字不進 mono),先設字級再量字;右軸欄跟著最寬的刻度字走,不是固定 72",
      /ctx\.font = "12px " \+ trToken\("--font-mono"\);/.test(draw) && (draw.match(/ctx\.font =/g) || []).length === 2 && /if \(live\) ctx\.font = "12px " \+ trToken\("--font-sans"\);/.test(draw)
      && draw.indexOf('ctx.font = "12px') >= 0 && draw.indexOf('ctx.font = "12px') < draw.indexOf("measureText")
      && /const labelW = labels\.reduce\(\(m, s\) => Math\.max\(m, ctx\.measureText\(s\)\.width\), 0\);/.test(draw)
      && /padR = Math\.min\(Math\.max\(72, Math\.ceil\(labelW\) \+ 8\), Math\.floor\(W \* 0\.4\)\)/.test(draw) && /ctx\.fillText\(labels\[i\], W - padR \+ 6, y \+ 4\);/.test(draw));
    ok("PnL 照 drawOvPnl:0 的虛線 [3,4] greyMedium、綠 greenText / 紅 redText、線寬 1.5 圓角;不寫死 hex",
      /ctx\.setLineDash\(\[3, 4\]\); ctx\.strokeStyle = trToken\("--color-greyMedium"\);/.test(draw) && /const zy = Math\.round\(yAt\(0\)\) \+ 0\.5;/.test(draw)
      && /const G = trToken\("--color-greenText"\), Rd = trToken\("--color-redText"\);/.test(draw) && /ctx\.strokeStyle = sg\.pos \? G : Rd;/.test(draw)
      && /ctx\.lineWidth = 1\.5; ctx\.lineJoin = "round"; ctx\.lineCap = "round";/.test(draw) && !/#[0-9a-fA-F]{3,8}\b/.test(draw)); }
  { // 文字:po 兩語
    const po = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
    const get = (l, k) => { const m = po(l).match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]*)"')); return m ? m[1] : null; };
    const strs = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
    ok("「沒開著的時段」那一句整句拿掉:兩份 .po 與產生的 strings.js 都沒有 tr.ov.gapNote", !/tr\.ov\.gapNote/.test(po("zh") + po("en") + strs) && !/沒開著的時段沒有紀錄|connects straight across/.test(strs));
    ok("A′ / B0 / S1 文字照稽核;事件兩句 note 同網頁語序", /^什麼單都不下，平倉與停損也不執行。/.test(get("zh", "tr.haltReasonAll")) && /^No orders are going out — exits and stops won’t run either\./.test(get("en", "tr.haltReasonAll"))
      && get("zh", "tr.cloud.restartNoAccountZ") === null && get("zh", "tr.cloud.restartNoAccountStart") === null && get("zh", "tr.cloud.restartNoAccount") === null
      && get("zh", "tr.ov.evHaltNote") === "平倉與停損停利照常執行，停開新倉" && get("zh", "tr.ov.evRestartStoppedNote") === "什麼單都不送"   // 稽核 0127b1 P2-20:跟狀態列同一個講法,一句就夠
      && /更新主機後按「啟動下單」/.test(get("zh", "tr.cloud.closeAllWarn2Unconfirmed")) && get("zh", "tr.cloud.saveIdleUnconfirmed") === null   // 存金額框的 idle 那句 0.1.24 退場
      && /after you update the machine and press Start Trading/.test(get("en", "tr.cloud.closeAllWarn2Unconfirmed")) && get("en", "tr.cloud.saveIdleUnconfirmed") === null
      && get("en", "tr.cloud.restartStartWarn2") === null && get("zh", "tr.cloud.restartStartWarn2") === null);
    ok("側欄「已停」→「已暫停」;設定的雲端舊版那句照稽核", get("zh", "side.cloud.st.halted") === "已暫停" && get("en", "side.cloud.st.halted") === "Paused"
      && get("zh", "up.c.needsUpdate") === null);   // v4:那一句退場(雲端更新走「檢查更新」,沒有第四個狀態)
    const en = po("en").split("\n").filter((l) => l.startsWith("msgstr ")).join("\n");
    // Wei 11-23(稽核 release-0160-e):英文下單鈕一律 Title Case(canon design-system/copy.md Casing);句子裡點名這些鈕的地方跟著鈕名(兩語都講同一顆鈕)。
    // ct.errRun 是動作句(啟動下單後才能換合約),不是點名鈕,不算
    const enMain = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), enNoRun = en.replace('msgstr "Start trading to switch contracts"', "");
    ok("EN 下單鈕 Title Case(Wei 11-23):啟動／暫停／補齊／等新訊號／儲存並下單／加入並啟動下單／確認帳戶(解除暫停已退場);句子裡點名的鈕名同字;sentence case 的鈕名在 .po 與主行程預設字都不再出現",
      get("en", "tr.start") === "Start Trading" && get("en", "tr.stop") === "Pause Trading" && get("en", "tr.stopKeep") === "Pause Trading" && get("en", "tr.stopFlat") === "Pause and Close Positions"
      && get("en", "tr.startCatchUp") === "Start and Catch Up Positions" && get("en", "tr.startWait") === "Start, Wait for New Signals" && get("en", "tr.cf.titleFire") === "Save and Place Orders"
      && get("en", "tr.cf.title") === "Save Amounts" && get("en", "sp.cf.addStart") === "Add and Start Trading" && get("en", "sp.cf.addFire") === "Add and Place Orders"
      && get("en", "tr.acct.btn") === "Confirm Account" && get("en", "tm.pause") === "Pause Trading (Keep Positions)"
      && get("en", "up.restart") === "Restart to finish updating" && get("en", "cx.connect") === "Connect Account" && get("en", "cx.title") === "Connect Account"
      && get("en", "cx.paperFoot") === "Try a Paper Account First" && get("en", "cx.keyPage") === "Create a Key on {venue}"
      && /Press Start Trading to resume/.test(get("en", "tr.died")) && /“Pause and Close Positions”/.test(get("en", "tr.stopChoice"))
      && ["Start trading", "Pause trading", "Pause and close positions", "Start and catch up positions", "Start, wait for new signals", "Save and place orders", "Release pause", "Close positions and release", "Add and start trading"]
        .every((x) => enNoRun.indexOf(x) < 0 && enMain.indexOf(x) < 0)
      && en.indexOf("Update to the Latest Version Now") < 0 && /pause: "Pause Trading \(Keep Positions\)"/.test(enMain));
    // v4 §7 驗收:「立即更新到最新版本」那顆鈕已經不在,全 app 可見字串(兩語 .po、產出的 strings.js、renderer 與主行程的 js)都不能再叫人去按它
    const SH = path.join(__dirname, "..", "shell"), shellSrc = [po("zh"), po("en")].concat(["renderer", "."].flatMap((d) => fs.readdirSync(path.join(SH, d)).filter((f) => /\.(js|html)$/.test(f)).map((f) => fs.readFileSync(path.join(SH, d, f), "utf8")))).join("\n");
    ok("全 app 不再出現「立即更新到最新版本」/ Update to the latest version now(兩語);三句改講「更新雲端主機」(0.1.15:檢查更新不再碰雲端)", !/立即更新到最新版本|Update to the latest version now/i.test(shellSrc)
      && ["tr.cloud.restartUnconfirmed", "tr.ov.evRestartStopFailedNote", "tr.cloud.haltReasonUnconfirmed"].every((k) => /「更新雲端主機」/.test(get("zh", k)) && !/檢查更新/.test(get("zh", k)) && /Update Cloud Machine/.test(get("en", k)) && !/Check for updates/.test(get("en", k)))
      ); }
  { // 重開停著、策略還沒用開機後的資料算完(stopped.recomputed === false):鎖「補齊部位」,「等新訊號」照給
    const SR = (o) => ({ reconciler: { stopped: { reason: "machine_restart", at: 1, ...o } } });
    ok("recomputed:只有嚴格的 false 才鎖;true / 缺欄位(舊 runtime)/ 沒有 stopped 都不鎖", trRecomputing(SR({ recomputed: false })) && !trRecomputing(SR({ recomputed: true }))
      && !trRecomputing(SR({})) && [0, null, "false", undefined].every((x) => !trRecomputing(SR({ recomputed: x }))) && !trRecomputing({ reconciler: {} }) && !trRecomputing(null));
    const start = fnS("trAskStart");
    // Wei 0928 第 3 點:兩顆鈕變成兩個選項——重算中「補齊部位」那個選項停用、原因句掛在它裡面;行為測試在 check_shell_start_box.js
    ok("recomputed 啟動框:「補齊部位」選項停用＋原因句;「等新訊號」照常;按下去再查一次;只有一種啟動方式的舊機照舊 okDisabled",
      /const recomputing = trRecomputing\(r\), rkS = trRestartKind\(r\), rkL = /.test(start)
      // 0.1.58 R1:停用條件多了「還沒讀到帳」,原因句重算中優先
      && /const catchOff = recomputing \|\| !plan0;/.test(start)
      // 0.1.62(spec 0162 a-start-catch §2–3):重算中 → 讀帳失敗 → 等交易所回報部位 → 還沒讀到帳 → 等訊號,原因句各一種
      && /const catchWhy = recomputing \? t\("tr\.cloud\.recomputing"\)\n\s*: trUnrouted\(r\)\.length \? t\("tr\.opt\.catchAfterSave"\)\n\s*: kind === "err" \? trTidyZh\(t\("tr\.opt\.catchReadErr", \{ venue: vName\(trStartAny\(r, trPosErrId\)\) \}\)\)\n\s*: posWait \? waitWhy\(trPosWaitSay\(lagId\), trTidyZh\(t\("tr\.opt\.catchPosLate", \{ venue: vName\(lagId\) \}\)\)\)\n\s*: !read \|\| kind === "read" \? t\("tr\.opt\.catchNeedRead"\) : kind === "book" \? t\("tr\.opt\.catchNoBook"\) : sigFail \? trStartFailWhy\(sigFail\) : sigAfter \? t\("tr\.opt\.catchAfter"\) : sigWait \? waitWhy\(t\("tr\.opt\.catchComputing"\), t\("tr\.opt\.catchLate"\)\) : null;/.test(start)
      // 0.1.71 留存 P1 §1:等訊號時有策略在報錯 → 講是哪支＋鈕,不轉圈(行為在 check_shell_start_box.js)
      && /const sigFail = sigWait \? trStartFail\(r\) : null, sigAfter = sigWait && !sigFail && trSigAfter\(r\);/.test(start)
      // 0.1.60 讀到帳、等訊號:轉圈＋正在算、1 分鐘後逾時句＋〔重新整理〕;0.1.62 等快照同一套(行為在 check_shell_start_box.js)
      && /const sigWait = kind === "sig" && !plan0, posWait = kind === "lag";/.test(start) && /const kind = trStartKind\(r\), read = rd && rd\.length \? rd\.every\(Boolean\) : okRead\(r\),/.test(start) && /const okRead = \(x\) => !!x && trHasAccount\(x\) && !trPosUnknown\(x\),/.test(start)
      && /disabled: catchOff, why: catchWhy, ok: t\("tr\.startCatchUp"\), onOk: \(\) => catchUp\("catch"\) \},/.test(start)
      && /const plan0 = trUnrouted\(r\)\.length \? null : acct \? trCatchPlan\(r\) : trCatchWhole\(r\), will = plan0 \? plan0\.text : null;/.test(start)
      // 0.1.58:按下去再查一次,重算中或單變了就不送、框留著重畫(行為在 check_shell_start_box.js)
      && /return trRecomputing\(r2\) \|\| !p2 \|\| !trCatchSame\(p2, plan0\); \}, \(\) => true\);\n\s*if \(moved\) \{ trackFeature\("start_catch_chg"\); trAskStart\(opener, true, true, pre, undefined, undefined, undefined, acct\); return; \}/.test(start)
      // 頁首簡化(Wei 12-15 簡化稽核 #3):選項底下只講「現在會怎樣」;「只減不加」那句機制收進〔細節〕
      && /desc: t\("tr\.opt\.waitNow"\), warn: stranded \? t\("tr\.opt\.waitStranded", \{ n: stranded \}\) : null,\n\s*ok: t\("tr\.startWait"\), onOk: \(\) => \{ go\("resume_wait", "start:wait:" \+ pre\); \} \},/.test(start)
      && /const catchDesc = mix \? [^\n]*\n\s*: t\("tr\.opt\.catchDesc", \{ how: trCatchHow\(r, whole \? other \|\| wv\[0\] : trVenueId\(\)\) \}\);/.test(start) && /items\.unshift\(t\("tr\.opt\.named", \{ name: t\("tr\.opt\.catch"\), desc: catchDesc \}\),\n\s*t\("tr\.opt\.named", \{ name: t\("tr\.opt\.wait"\), desc: t\(r\.can_wait_reduce === true \? "tr\.opt\.waitDesc" : "tr\.opt\.waitDescOld"\) \}\)\)/.test(start)
      && /\.concat\(catchOff \? \[catchWhy\] : \[\]\)\.concat\(\[t\("tr\.startWarn1"\)\]\)/.test(start)
      && /ok: t\("tr\.startCatchUp"\), okDisabled: catchOff, okWhy: catchOff \? catchWhy : null, onOk: \(\) => catchUp\("single"\),/.test(start));
    const po = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
    ok("recomputed 文字(zh / en)", /msgid "tr\.cloud\.recomputing"\nmsgstr "策略正在用開機後的資料重算，算完才能補齊部位。算完後關掉這個框再開一次。"/.test(po("zh"))
      && /msgid "tr\.cloud\.recomputing"\nmsgstr "Strategies are recomputing on post-restart data\. Catch up becomes available when they finish; close this box and open it again then\."/.test(po("en"))); }
  { // round-2 稽核 B1(列舉):C(主機重開、沒能確認停住)裡沒有啟動鈕——看得到的狀態字一個都不可以叫人按「啟動下單」
    //   每一種 C 子狀態 × zh / en,用真的字串表畫:未暫停、已暫停 × 每一類 halt.source(白名單 / 自動 / 認不得 / 缺欄位)、讀帳失敗、回報過舊
    const vm = require("vm"), R = path.join(__dirname, "..", "shell", "renderer");
    const cutB = (x, y) => src.slice(src.indexOf(x), src.indexOf(y));
    const fnC = (n) => src.slice(src.indexOf("function " + n + "("), src.indexOf("\nfunction ", src.indexOf("function " + n + "(") + 1));
    const ctx = { LANG: "zh", Date, Math, Object, Array, String, Number, JSON, isFinite, isNaN, Set, Map };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const /gm, "var ") + "\n" + fs.readFileSync(path.join(R, "i18n.js"), "utf8").replace(/^(const|let) /gm, "var "), ctx);
    vm.runInContext((cutB("/* ── 純邏輯(", "/* ── 純邏輯到此") + cutB("/* ── 視角純邏輯(", "/* ── 視角純邏輯到此")).replace(/^const /gm, "var "), ctx);
    vm.runInContext(STATE_FNS.map(fnC).join("\n") + STATE_SHIM + fnC("trFailStopped") + fnC("trReport"), ctx);
    ctx.trStamp = () => "09/21 22:26"; ctx.trKeyBad = () => false;
    const Vc = { binance: { credentials: true, pair: true, order: true, account: true } };
    const sources = [null, "web", "user", "flatten", "portfolio", "desktop", "reconciler", "healthcheck", "desktop-agent", "", undefined];
    const cases = [];
    sources.forEach((src0) => [false, true].forEach((acctFail) => {
      const report = { venues: Vc, config: { amounts: { a: 100 } }, halt: src0 === null ? { halted: false } : { halted: true, at: 5, ...(src0 === undefined ? {} : { source: src0 }) },
        reconciler: { alive: false, heartbeat_at: 9, stopped: { reason: "machine_restart", at: 1, gated: false } },
        account: { venues: { binance: acctFail ? { ok: false, error: "x" } : { ok: true, equity: 1000 } } } };
      cases.push({ name: String(src0) + (acctFail ? "+acctFail" : ""), st: { alive: true, running: true, report, cloud: { code: "OK", machine: { state: "running" } } } });
    }));
    const bad = [];
    ["zh", "en"].forEach((lang) => { ctx.LANG = lang; vm.runInContext("LANG = " + JSON.stringify(lang), ctx);
      cases.forEach((c) => {
        ctx.TR = { env: "cloud", st: c.st }; vm.runInContext("var TR = this.TR", ctx);
        const state = vm.runInContext("trExecState(TR.st)", ctx);
        const texts = [vm.runInContext("trStateText(" + JSON.stringify(state) + ")", ctx), vm.runInContext("trShortState(" + JSON.stringify(state) + ")", ctx),
          vm.runInContext('t("tr.cloud.stale", { t: "x" })', ctx), vm.runInContext('t("tr.stop")', ctx)];
        const w = vm.runInContext('envStratWord("a", TR.st)', ctx); if (w) texts.push(vm.runInContext("t(" + JSON.stringify(w) + ")", ctx));
        if (texts.some((x) => /啟動下單|Start trading/i.test(String(x)))) bad.push(lang + ":" + c.name + " → " + texts[0]);
      }); });
    ok("B1 列舉:C 的每一種子狀態(" + cases.length + " 種 × zh/en)看得到的狀態字都沒有「啟動下單」/ Start trading" + (bad.length ? ":" + bad.slice(0, 3).join(" | ") : ""), cases.length === 22 && bad.length === 0);
    ctx.LANG = "zh"; vm.runInContext('LANG = "zh"', ctx);
    ctx.TR = { env: "cloud", st: cases.find((c) => c.name === "reconciler").st }; vm.runInContext("var TR = this.TR", ctx);
    ok("B1 C + 自動 HALT 的原因行指向更新(不是 A′ 那句)", /舊版下單程式可能還在跑，先按「更新雲端主機」。不確定暫停原因，可以在聊天請 agent 查。$/.test(vm.runInContext('trStateText("halted")', ctx))); }
  { // round-2 稽核 B2:B0 的去向行沒有交易所時不留空段
    ok("B2 去向行濾掉空段:「雲端 ·  · 」→「雲端」;三段齊全照原樣", trWhereTidy("雲端 ·  · ") === "雲端" && trWhereTidy("雲端 · 真錢 · Binance") === "雲端 · 真錢 · Binance"
      && trWhereTidy("Cloud · Paper · ") === "Cloud · Paper" && /o\.footWhere = trWhereTidy\(t\("tr\.cloud\.footWhere"/.test(src)); }
  { // 0.0.3 實機:同一組金額,表上「你淨值的 N x」跟確認框的倍數要一樣(兩處用同一個淨值快照)
    // 淨值快照(確認框倍數跟表上一致)隨確認框不再列合計與淨值倍數退場(0.1.27,canon 確認 modal):倍數在自動下單 › 部位的合計列
    ok("確認框不再算淨值倍數:trShownEquity／TR.eqShown 退場", !/trShownEquity|eqShown/.test(src) && /const zt = trZoneSum\(am, eq, /.test(src)); }
  { // 0.0.3 實機:按下啟動之後,啟動前的失敗不再講成現在式
    ok("按下啟動記時間(表底紅字只給這之後的失敗);框裡等 ack(trSaveStart,頁首簡化 §3.4)", /const go = \(cmd, how, settle\) => \{ TR\.startAt = Date\.now\(\); if \(acct && acct\.save\) return trSaveAcctStart\(TR, [^\n]*\n\s*return trSaveStart\(TR, \{ sending: null, cmd, how, seen, acct: acct \? acct\.id : null, redraw:/.test(fnS("trAskStart")));
    const po = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
    ok("本機重開的啟動框那一句(zh / en):講 Blave 關著時訊號沒有更新,不講「暫停期間照常更新」", /msgid "tr\.opt\.catchStale"\nmsgstr "Blave 關著時訊號沒更新，/.test(po("zh")) && /msgid "tr\.opt\.catchStale"\nmsgstr "Signals didn’t update while Blave was closed/.test(po("en"))
      && /msgid "po\.orderFailedLast"\nmsgstr "上次下單失敗：\{err\}"/.test(po("zh")) && !/msgid "tr\.orderFailedLastWhy"/.test(po("zh"))); }   // 0.1.24:列下面那句不帶標的(同網頁)
  { // 設計師新狀態稽核(09-22)
    const po = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
    const get = (l, k) => { const m = po(l).match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]*)"')); return m ? m[1] : null; };
    ok("2-4 A′ 不再叫人去事件列找原因(事件列從來不印 halt.reason);改成請 agent 查", ["tr.haltReasonAll", "tr.cloud.haltReasonUnconfirmed"].every((k) => !/事件列/.test(get("zh", k)) && !/Events/.test(get("en", k)) && /agent/.test(get("zh", k)) && /agent/.test(get("en", k))));
    ok("§3-5 累積損益圖讀屏唸「累積損益曲線」,權益照舊", /t\(isPnl \? "tr\.ov\.curveAriaPnl" : line \? "tr\.ov\.curveAria" : /.test(src) && /^累積損益曲線/.test(get("zh", "tr.ov.curveAriaPnl")) && /^Cumulative PnL curve/.test(get("en", "tr.ov.curveAriaPnl")));
    const head = (fnS("trPaintHeadText") + fnS("trPaintHead"));
    ok("§3-8 暫停收斂放開後焦點還回主鈕(停在標題或掉到 body 都不行);只在先前停過焦點時才動", /if \(!flying && TR\.focusParked\) \{ TR\.focusParked = false; const ae = document\.activeElement; if \(!b\.disabled && \(!ae \|\| ae === document\.body \|\| ae === \$\("tr-h"\)\)\) b\.focus\(\); \}/.test(head));
    const appSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.js"), "utf8");
    ok("2-3 停用的主鈕 aria-describedby 指到為什麼按不了那一句;關框收掉", /if \(okDisabled && okWhy && x === okWhy\) p\.id = "del-ok-why";/.test(appSrc)
      && /if \(okDisabled && okWhy && \$\("del-ok-why"\)\) \$\("del-ok"\)\.setAttribute\("aria-describedby", "del-ok-why"\); else \$\("del-ok"\)\.removeAttribute\("aria-describedby"\);/.test(appSrc)
      && /\$\("del-ok"\)\.disabled = false; \$\("del-ok"\)\.removeAttribute\("aria-describedby"\);/.test(appSrc.slice(appSrc.indexOf("function delClose"))));
    const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
    ok("2-1 側欄雲端列尾:C 的長詞改紅短劃(title + aria-label 帶全文),其他詞照舊寫字", /function envRowMark\(w\) \{\n\s*if \(w !== "tr\.cloud\.mayTrade"\) return trEl\("span", "stx", t\(w\)\);\n\s*const m = trEl\("span", "dot bad"\); m\.setAttribute\("role", "img"\); m\.setAttribute\("aria-label", t\(w\)\); m\.title = t\(w\);/.test(src)
      && /if \(w\) row\.appendChild\(envRowMark\(w\)\);/.test(src) && /\.strat-row \.dot\.bad \{ flex: none; display: inline-block; width: 8px; height: 2px; background: var\(--color-red\); \}/.test(css)); }
  { // v2 §8:沒有策略設金額(Z)時停用「啟動下單」+「解除暫停」
    const Vz = { paper: { credentials: true, pair: true, order: true, account: true } };
    ok("Z 判定:沒有任何金額 > 0(含沒有設定檔);讀不到設定檔(config: null)不算 Z(不猜)", trNoAmounts({ config: { amounts: {} } }) && trNoAmounts({ config: { amounts: { a: 0, b: "0" } } }) && trNoAmounts({})
      && !trNoAmounts({ config: { amounts: { a: 0, b: 5 } } }) && !trNoAmounts({ config: null }) && !trNoAmounts(null));
    // 不變式(列舉):Z 時只要主鈕會是「啟動下單」,它就一定停用
    const halts = [{}, { halted: true, source: "web" }, { halted: true, source: "reconciler" }];
    const recs = [{ alive: true }, { alive: false }, { alive: false, heartbeat_at: 100 }, { alive: false, stopped: { reason: "machine_restart", at: 1 } }, { alive: false, stopped: { reason: "machine_restart", at: 1, gated: true } }, { alive: true, stopped: { reason: "machine_restart", at: 1, gated: false } }];
    const daemons = [undefined, { reconciler: { running: false, wanted: false } }, { reconciler: { running: false, wanted: true } }, { reconciler: { running: true } }];
    const cfgs = [{ amounts: {} }, { amounts: { a: 0 } }, undefined];
    let n = 0; const bad = [];
    [Vz, {}].forEach((venues) => halts.forEach((halt) => recs.forEach((reconciler) => daemons.forEach((daemon) => cfgs.forEach((config) => {
      const r = { venues, halt, reconciler, ...(daemon ? { daemon } : {}), ...(config ? { config } : {}) }, st0 = { alive: true, report: r }, state = trExecState(st0);
      const hasBtn = !(state === "loading" || state === "unknown" || (state === "noaccount" && !trNoAccountStopped(r)));
      const saysStart = hasBtn && !trStopSide(state) && !trRestartUnconfirmed(r);
      if (saysStart) { n++; if (!trZView(state, r).off) bad.push(state + ":" + JSON.stringify(r)); }
    })))));
    ok("不變式:沒有策略設金額時「啟動下單」永遠停用(列舉 " + n + " 種會出「啟動下單」的報告)" + (bad.length ? ":" + bad[0].slice(0, 160) : ""), n > 20 && bad.length === 0);
    const Zr = (o) => ({ venues: Vz, config: { amounts: {} }, halt: {}, reconciler: { alive: false }, ...o });
    const zv = (o) => { const r = Zr(o); return trZView(trExecState({ alive: true, report: r }), r); };
    const Rst = { alive: false, stopped: { reason: "machine_restart", at: 1 } };
    // Wei 12-15 裁示 8:頁首不再出〔解除暫停〕(只剩 B0 沒有交易所的重開停止)
    ok("§8 表:dead / HALT / 重開停止 / Blave 重開 → 停用、都沒有解除暫停;原因行 Z 那句",
      J(zv({})) === J({ off: true, reason: "tr.startOffNoAmt" })
      && J(zv({ halt: { halted: true, source: "web" } })) === J({ off: true, reason: "tr.startOffNoAmt" })
      && J(zv({ reconciler: Rst })) === J({ off: true, reason: "tr.startOffNoAmt" })
      && J(zv({ reconciler: Rst, account: { read_at: Date.now() / 1000, venues: { paper: { ok: true, positions: {} } } } })) === J({ off: true, reason: "tr.startOffNoAmt" })
      && J(zv({ reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } })) === J({ off: true, reason: "tr.startOffNoAmt" }));
    ok("§8 表:running / 可能仍在下單(C)/ 一般 noaccount / 有金額 → 照現行(全 false);B0 也不出解除暫停",
      !zv({ reconciler: { alive: true } }).off && !zv({ reconciler: { alive: true, stopped: { reason: "machine_restart", at: 1, gated: false } } }).off
      && !trZView("noaccount", Zr({ venues: {} })).off && !trZView("dead", Zr({ config: { amounts: { a: 5 } } })).off && trZView("noaccount", Zr({ venues: {}, reconciler: Rst })).release === undefined && trZView("noaccount", Zr({ venues: {}, reconciler: Rst })).noStart === true);
    { // 0.1.20(Wei 10-08):金額全 0 但帳本上還有機器人的部位 → 主鈕改成可按的「啟動下單」(走既有 resume),不出「解除暫停」,原因行換成帳本那句。
      // 死角是對帳器沒在跑(dead / 重開停著 / 沒有自己下單的策略):HALT 只擋新倉,對帳器活著第一輪就會照金額 0 平掉
      const led = { TXF: { side: "long", size: 2, unit: "contracts" } }, ledC = { BTCUSDT: { side: "short", size: 300, qty: 0.004 } };
      const B = (o, l) => zv({ last_reconcile: { ts: 1, ledger: l === undefined ? led : l, actual: {} }, ...o });
      const on = (v) => J(v) === J({ off: false, reason: "tr.startOnBook", book: v.book }) && Array.isArray(v.book) && v.book.length > 0;
      ok("0.1.20 帳本非空:dead / HALT / 重開停止 / Blave 重開 / 沒有自己下單的策略 → 啟動下單可按、沒有解除暫停、原因行 tr.startOnBook",
        on(B({})) && on(B({ halt: { halted: true, source: "web" } })) && on(B({ reconciler: Rst })) && on(B({ reconciler: Rst, selfOrdering: false }))
        && on(B({ reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } })) && on(B({ halt: { halted: true, source: "reconciler" }, reconciler: { alive: true } }))
        && on(B({}, ledC)) && on(B({ halt: { halted: true, source: "web" } }, { "ETHUSDT@spot": { side: "long", size: 50 } })));
      ok("0.1.20 帳本空 / 只有 size 0 / 沒有快照 / 沒有 ledger 欄位:照舊停用(拿掉這一刀會紅)",
        J(B({}, {})) === J({ off: true, reason: "tr.startOffNoAmt" }) && J(B({}, { TXF: { side: "long", size: 0 } })) === J({ off: true, reason: "tr.startOffNoAmt" })
        && J(B({}, null)) === J({ off: true, reason: "tr.startOffNoAmt" }) && J(zv({ last_reconcile: { ts: 1, actual: { TXF: { side: "long", size: 2 } } } })) === J({ off: true, reason: "tr.startOffNoAmt" })
        && J(B({ halt: { halted: true, source: "web" } }, {})) === J({ off: true, reason: "tr.startOffNoAmt" }));
      ok("0.1.20 帳本非空不碰其他態:running / C / B0 / 有金額照現行", !B({ reconciler: { alive: true } }).book && !B({ reconciler: { alive: true, stopped: { reason: "machine_restart", at: 1, gated: false } } }).book
        && J(trZView("noaccount", Zr({ venues: {}, reconciler: Rst, last_reconcile: { ledger: led } }))) === J({ off: true, reason: null, noStart: true })
        && !trZView("dead", Zr({ config: { amounts: { a: 5 } }, last_reconcile: { ledger: led } })).book);
      ok("0.1.20 trBookRows:size ≠ 0 的每一列(含現貨)、口數列標 lots、方向帶正負號", J(trBookRows({ last_reconcile: { ledger: { ...led, ...ledC, "ETHUSDT@spot": { side: "long", size: 50 }, X: { side: "long", size: 0 } } } }))
        === J([{ sym: "TXF", v: 2, lots: true }, { sym: "BTCUSDT", v: -300, lots: false }, { sym: "ETHUSDT@spot", v: 50, lots: false }]) && J(trBookRows({})) === "[]" && J(trBookRows({ last_reconcile: null })) === "[]");
      // 原因行那一句:兩語都有、帶 {n}、講「先平掉」;口數 venue 用口、加密用數量(trBookQty 在 DOM 側,鎖原文)
      const strings = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
      ok("0.1.20 tr.startOnBook 兩語都有(po2js 產物)、帶 {n}、講啟動後先平掉", /"tr\.startOnBook": "帳本上還有 \{n\}的部位。啟動後下單程式會先照目前金額（0）平掉。"/.test(strings)
        && /"tr\.startOnBook": "The ledger still holds \{n\} in positions\. Once started, the order program closes them first, following the current amounts \(0\)\."/.test(strings));
      ok("0.1.20 trBookQty:口數列 Σ|口| + 口;加密 Σ|成本| + 帳戶幣", /const lots = rows\.filter\(\(x\) => x\.lots\), sum = \(a\) => a\.reduce\(\(s, x\) => s \+ Math\.abs\(x\.v\), 0\);\n\s*if \(lots\.length\) \{ const n = sum\(lots\); return trLotsFmt\(n\) \+ " " \+ t\(trLotsKey\(Math\.round\(n\), "tr\.lotsUnit", "tr\.lotUnit"\)\); \}\n\s*return trWithUnit\(trFmt\(sum\(rows\)\)\);/.test(src)
        && /const text = t\(key, vars\), word = t\("po\.nav"\)/.test(src) && /p\.dataset\.key = key \+ "\|" \+ LANG \+ \(vars \? "\|" \+ JSON\.stringify\(vars\) : ""\);/.test(src));
      { // 稽核該修 3:「部位」連結兩語都要命中——en 句中是 "in positions"、分頁名 "Positions",比對不分大小寫、連結字照句中原樣
        const sb = {}; require("vm").runInNewContext(strings + "\nthis.S = STRINGS;", sb);
        // 0.1.24:連結字換成頁名「策略組合」(兩頁之間唯一的連結);設定金額的那一句 tr.startOffNoAmt 兩語都要命中
        const hit = (l) => sb.S[l]["tr.startOffNoAmt"].toLowerCase().indexOf(sb.S[l]["po.nav"].toLowerCase()) >= 0;
        ok("0.1.20 原因行的「策略組合」連結:不分大小寫比對、連結字取句中原樣;zh / en 兩語都命中",
          /at = text\.toLowerCase\(\)\.indexOf\(word\.toLowerCase\(\)\)/.test(fnS("trPaintNoAmt")) && /trEl\("button", "btn-quiet tr-noamt-link", text\.slice\(at, at \+ word\.length\)\)/.test(fnS("trPaintNoAmt")) && hit("zh") && hit("en")); } }
    // 解除暫停的確認框與頁首那顆鈕整段退場(Wei 12-15 裁示 8);trReleaseRows 留給解除綁定框(trUbPositions)
    ok("稽核 S8:清單的口數看部位的 unit(contracts)或台指期代號,不只看代號", J(trReleaseRows({ "2330": { side: "long", size: 3, unit: "contracts" }, TX2610: { side: "short", size: 1 }, BTCUSDT: { side: "long", size: 5 } }).map((x) => x.lots)) === J([true, true, false])
      && J(trReleaseRows({ BTCUSDT: { side: "short", size: 120 }, "ETH-USDT": { side: "long", size: 80 }, "SOLUSDT@spot": { side: "long", size: 5 } })) === J([{ sym: "BTCUSDT", v: -120, lots: false }, { sym: "ETHUSDT", v: 80, lots: false }]));
    const head = (fnS("trPaintHeadText") + fnS("trPaintHead")), noamt = fnS("trPaintNoAmt"), pend = fnS("trPendingCheck");
    ok("§8 接線:主鈕 disabled 帶 zv.off、aria-describedby 指原因行、title 不讓「連不上」蓋掉原因;原因行與導引鈕每次畫", /b\.disabled = flying \|\| zv\.off \|\| \(!busy && !usable\);/.test(head)
      && /if \(zv\.off \|\| zv\.book\) b\.setAttribute\("aria-describedby", zg\.desc\);/.test(head) && /b\.title = zv\.off \? "" :/.test(head) && /else trPaintNoAmt\(pend \|\| zv\.reason, zv\.book \? \{ n: trBookQty\(zv\.book\) \} : null\);\n\s*trPaintGoCfg\(zg\.btn, zg\.fill, zg\.zc\);/.test(head)
      && /const zv0 = trZView\(envHeadState\(TR\.st, Date\.now\(\)\), r\);\n\s*if \(zv0\.off\) \{/.test(fnS("trAskStart")) && /\n    return;\n  \}/.test(fnS("trAskStart")));
    ok("§8 原因行的「策略組合」是跳頁的連結,排在行情句之後",
      /word = t\("po\.nav"\)/.test(noamt) && /poOpen\("cfg", true\)/.test(noamt) && /\$\("tr-quote"\)\.after\(p\)/.test(noamt));   // 行情句之後(設計 spec desktop-live-source-line §2)
    ok("過場收斂只剩到達要的狀態、帳戶答完、啟動後隨即自動暫停三條(解除在途那條隨〔解除暫停〕退場);過場字沒有「解除中…」",
      /if \(pst === p\.want \|\| acctDone \|\| autoHalted \|\| noneUp\) \{/.test(pend) && !/released|relDone/.test(pend)
      && /const w = fly\.want === "halted" \? t\("tr\.stopping"\) : fly\.want === "acct" \? t\("tr\.acct\.confirming"\) : t\("tr\.starting"\); return P\(w, w\); \}/.test(fnS("trStateParts")));
    ok("§8 running + Z 的狀態行不寫「自動下單執行中」", /let p = P\(on, t\("tr\.autoOn"\)\); p\.on = state === "running";\n\s*if \(trNoAmounts\(r\)\) \{ p = P\(on, \.\.\.trLeadCut\(t\("tr\.runningZ"\)\)\); p\.z = true; \}/.test(fnS("trStateParts")));
    const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
    ok("視覺稽核 2-4:停用的實心鈕有一條比填色亮一階的框(只靠填色對 darkBody 只有 1.5:1)", /\.btn-fill:disabled(?:, [^{,]+)* \{ background: var\(--surface-muted\); color: var\(--ink-3\); border: 1px solid var\(--color-greyMedium\); cursor: not-allowed; opacity: 1; \}/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.css"), "utf8")));
    ok("稽核 R5:原因行收掉 / 重建之前,焦點在那條「部位」連結上就先交給標題(不掉到 BODY);標頭早退拿掉主鈕時同理",
      /const hadFocus = p\.contains\(document\.activeElement\);/.test(noamt) && /if \(!key\) \{ if \(hadFocus\) \$\("tr-h"\)\.focus\(\); p\.textContent = ""; p\.classList\.remove\("cx-wait"\); delete p\.dataset\.key; return; \}/.test(noamt)
      && !/p\.remove\(\)/.test(noamt) && /\.main-head \.tr-noamt \{ min-height: 18px; \}/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"))   // #108:節點常駐、只清內容
      && /if \(hadFocus\) \$\("tr-h"\)\.focus\(\);\n\s*p\.dataset\.key = key/.test(noamt)
      && /\{ if \(b\) \{ if \(document\.activeElement === b\) \$\("tr-h"\)\.focus\(\); b\.remove\(\); \} trPaintGoStop\(false\);/.test(head));
  { /* V2b 標頭三列(spec §12-4):列 1 標題 | 動作槽,狀態句與原因行跨滿寬;中欄 ≤520 且**兩顆**鈕時鈕自己一列。
       舊的 flex 版在 1024 最小視窗 + 三欄全開(中欄 336)把文字欄壓到 60 px,最長的狀態 36 行 */
    const css2 = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
    const cq = css2.slice(css2.indexOf("@container (max-width: 520px)"), css2.indexOf("}\n", css2.indexOf(".unit-note { display: block; }")));
    ok("V2b:.main-head 是 grid、.txt 走 display: contents、標題與動作槽同一列(那一列至少 32 高)、動作槽靠右",
      /\.main-head \{ flex: none; display: grid; grid-template-columns: minmax\(0, 1fr\) auto; grid-template-rows: minmax\(32px, auto\); column-gap: var\(--space-16\); align-items: start;/.test(css2)
      && /\.main-head > \.txt \{ display: contents; \}/.test(css2) && /\.main-head-name \{ grid-column: 1; grid-row: 1; align-self: center; \}/.test(css2)
      && /\.main-head \.act \{ grid-column: 2; grid-row: 1; justify-self: end;/.test(css2)
      && /\.main-head:not\(:has\(\.act\)\) \{ grid-template-columns: minmax\(0, 1fr\); column-gap: 0; \}/.test(css2));
    ok("V2b:.txt 底下每一個孩子都跨滿寬(狀態句、原因行、更新入口、唯讀說明、停機區塊、紅字)——漏一個就會被塞進第二欄",
      /\.main-head-desc, \.main-head \.tr-noamt, \.main-head \.tr-go-upd, \.main-head \.tr-ro-note, \.main-head #tr-verdict, \.main-head \.pf-alert, \.main-head \.tr-mm \{ grid-column: 1 \/ -1; \}/.test(css2));
    ok("V2b:中欄 ≤520 + 兩顆鈕才換列、各佔一半;一顆鈕留在標題列(不用無條件換行那一種)",
      /\.main-head:has\(\.act button \+ button\) \.act \{ grid-column: 1 \/ -1; grid-row: 2; justify-self: stretch;/.test(cq)
      && /\.main-head:has\(\.act button \+ button\) \.act > button \{ flex: 1 1 0; min-width: max-content; \}/.test(cq)
      && !/\.main-head \.act \{ grid-column: 1 \/ -1/.test(cq));
    // 陷阱:狀態句預設 nowrap + 省略號,跨滿寬之後少了 .wrap 會被截成一行**而且看起來很正常**——藏掉的是「部位現在沒有人在管」
    ok("V2b 陷阱:每一種狀態都掛 .wrap(常駐,沒有任何一行拿掉)", descWraps()
      && /\.main-head-desc \{[^}]*white-space: nowrap; \}/.test(css2) && /\.main-head-desc\.wrap \{ white-space: normal; text-wrap: pretty; overflow: visible; max-width: 44em; \}/.test(css2)); }
    ok("§8 原因行樣式:--ink-3 12px", /\.main-head \.tr-noamt \{ margin: var\(--space-4\) 0 0; font-size: 12px; line-height: 1\.5; color: var\(--ink-3\); \}/.test(css)); }
  { // 稽核 S-1:模擬帳戶送出後直接當成已連接(不進「連接中…」等待態)
    const paint = fnS("trPaint"), skel = fnS("trPaintSkel"), cx = src.slice(src.indexOf("async function cxConnectCloud("), src.indexOf("\nfunction ", src.indexOf("async function cxConnectCloud(")));
    const now = 1e12;
    ok("模擬:存下的紀錄在上限內算已連接;真實交易所不算;過了上限兩邊都不算(退回 onboard 講主機沒回報)",
      trCxAssumed({ venue: "paper", at: now }, now + 1000) === true && trCxAssumed({ venue: "binance", at: now }, now + 1000) === false
      && trCxAssumed({ venue: "paper", at: now }, now + TR_CX_SAVED_MS) === false && trCxAssumed(null, now) === false);
    ok("模擬(spec-desktop-waiting-states §3):收掉分頁列與骨架,走 onboard 的等待兩行;骨架元件與 CSS 都拿掉",
      /const bare = assumed \|\| state === "noaccount" \|\| state === "loading" \|\| state === "unknown";/.test(paint)
      && !/trPaintSkel|tr-skel/.test(src) && !/tr-skel/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8")));
    ok("模擬:送出成功後讀屏念「已連接」,不念「正在等主機確認」;真實交易所照舊念已存 + 等確認",
      /srSay\(venue === PAPER \? t\("cx\.connected"\) : \(venue === BINANCE \? t\("tr\.cloud\.cxSavedBn"\) : t\("tr\.cloud\.cxSavedV", \{ venue: trVenueLabel\(venue, true\) \}\)\) \+ " " \+ t\("tr\.cloud\.cxWaiting"\)\);/.test(cx));
    // 追加稽核 4:報告真的帶出 paper 的那一刻不可以再念一次(同一件事對讀屏講兩次);真實交易所那時才第一次念
    ok("模擬:報告追上時不重複念「已連接」;真實交易所照念", /const said = C\.cxSaved\.venue === PAPER; C\.cxSaved = null; C\.sig = \{\}; if \(!said\) srSay\(t\("cx\.connected"\)\);/.test(src)); }
  { /* spec-desktop-waiting-states:機器的上一份報告不可以否定用戶剛做的事。
       存完金額到下一份報告之間,標頭原來寫「還沒有策略設定金額,先到部位設定」——那是假的,
       而且叫人再做一次他剛做完的事;鈕照舊停用(它作用在機器實際持有的設定上),換的是理由。 */
    const Vp2 = { paper: { credentials: true, pair: true, order: true, account: true } };
    const rz = (o) => ({ venues: Vp2, config: { amounts: {} }, halt: {}, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } }, ...o });
    /* 定稿:等回報那一行**不在 trZView 裡**。它的條件只有 sentOn && 沒再改 && 存檔沒失敗,跟 Z、
       跟金額、跟 trExecState 都無關;非 Z(有金額,常見的那一種)也要出。trZView 繼續只決定**鈕**。 */
    ok("§2 trZView 只吃 (state, r):原因行不再由它決定(Z 自己那一句照舊)",
      /^function trZView\(state, r\) \{/m.test(src) && trZView("dead", rz()).reason === "tr.startOffNoAmt"
      && trZView("halted", rz({ halt: { halted: true, source: "web" }, reconciler: { alive: true } })).reason === "tr.startOffNoAmt");   // Wei 12-15 裁示 8:暫停中也不出解除暫停,照 Z 那句
    ok("§2 鈕的行為沒變:Z 停用、非 Z 不停用(等回報那一行不動鈕)",
      trZView("dead", rz()).off === true && trZView("dead", rz({ config: { amounts: { a: 100 } } })).off === false
      && trZView("halted", rz({ halt: { halted: true, source: "web" }, reconciler: { alive: true } })).off === true);
    { /* 行為:trPaintHead 那一整條組合式**從原文切出來跑**(改了就露餡)。非 Z 是常見的那一種,
         所以它必須真的出線;又改過 / 有格子看不懂 / 存檔失敗 / 本機都不出。 */
      const vm = require("vm");
      let NOW = 1e12;
      const ctx2 = { Date: { now: () => NOW }, Object, Array, String, Number, JSON, isFinite, isNaN, Set, Map };
      vm.createContext(ctx2);
      vm.runInContext(src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")).replace(/^const /gm, "var "), ctx2);
      // fnS 切到下一個 function 為止,所以 trAmountsPending 那一段本身就帶著 TR_PEND_SLOW_MS(不另外宣告)
      vm.runInContext([fnS("trReport"), fnS("trStored"), fnS("trBase"), fnS("trPoAcctHere"), fnS("trPoCol"), fnS("trPoHolds"), fnS("trBaseMoved"), fnS("trAcctColHere"), fnS("trColHere"), fnS("trSentHere"), fnS("trNotAppliedHere"), fnS("trNamesOf"), fnS("trNames"), fnS("trListNames"), fnS("trAmountsPending"), fnS("trPendKey"), fnS("trAmountsEdited")].join("\n"), ctx2);
      const ZV = "var ask = false, still = false; var r = trReport(); " + (src.match(/^ {2}const zv = ask \|\| still \? .+$/m) || [""])[0].trim().replace(/^const /, "var ");
      const PEND = (src.match(/^ {2}const pend = .+$/m) || [""])[0].trim().replace(/^const /, "var ");
      const rp = (amounts, o2) => ({ venues: V, halt: {}, reconciler: { alive: false, heartbeat_at: 100 },
        daemon: { reconciler: { running: false, wanted: false } }, config: { amounts }, ...o2 });
      const line = (o, amounts, state, o2) => {
        ctx2.TR = { env: "cloud", save: "sent", sent: { a: 100 }, sentAt: 1e12, edits: {}, bad: {},
          list: [{ name: "a", hasBacktest: true }], st: { alive: true, report: rp(amounts === undefined ? { a: 100 } : amounts, o2) }, ...o };
        vm.runInContext("var TR = this.TR; var state = " + JSON.stringify(state || "dead"), ctx2);
        return vm.runInContext(ZV + "\n" + PEND + "\npend", ctx2);
      };
      ok("§2 組合式真的切得出來(接線改名就紅,不是永遠 true)",
        /trAmountsEdited\(\)/.test(PEND) && /trPendKey\(/.test(PEND) && /zv\.off && !zv\.noStart/.test(PEND) && /trZView\(state, r \|\| \{\}\)/.test(ZV));
      ok("§2 非 Z(有金額,常見的那一種)也出這一行,而且是「這一頁的數字還是舊的」那一句;Z 才是「回報進來就能啟動」",
        line({}, { a: 100 }) === "tr.cloud.startPendAmountsStale" && line({}, {}) === "tr.cloud.startPendAmounts");
      ok("§2 非 Z 時鈕不受影響(這一行不擋人按啟動下單)", trZView("dead", rz({ config: { amounts: { a: 100 } } })).off === false);
      /* 判準是鈕能不能按、不是有沒有金額:重開沒確認停住(C)沒有金額時 trZView 回 none(鈕照樣能按),
         那一格必須講「這一頁的數字還是舊的」,不能講「回報進來就能啟動」——會一邊那樣說一邊讓人按下去。 */
      ok("§2 C(重開沒確認停住)+ 沒有金額:鈕能按,所以句子不講「回報進來就能啟動」",
        trZView("dead", rz({ reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1, gated: false } } })).off === false
        && line({}, {}, "dead", { reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1, gated: false } } }) === "tr.cloud.startPendAmountsStale");
      ok("§2 存完又改過 / 有格子看不懂 → 收起來(畫面上的數字是他正在打的,不是「舊的」)",
        line({ edits: { a: 7 } }) === null && line({ bad: { a: 1 } }) === null && line({ edits: { a: 100 } }) !== null);
      ok("§2 存檔失敗、本機、沒送過 → 不出(失敗要讓儲存列講失敗)",
        line({ save: "failed" }) === null && line({ env: "local" }) === null && line({ sent: null }) === null);
      NOW = 1e12 + 20001;
      ok("§2 過了 20 秒:Z 與非 Z 都換成同一句升級句(時間一到就換,不另造計時器)",
        line({}, { a: 100 }) === "tr.cloud.startPendSlow" && line({}, {}) === "tr.cloud.startPendSlow");
      NOW = 1e12; }
    { /* §2-3 定稿:常態那一句**不講秒數**(爆發窗之後常態約 5 秒);超過 20 秒才升級成帶「最久大約兩分鐘」那一句。
         照 app.js 的 plan.err.slow + PLAN_SLOW_MS 那個既有形狀,不另造計時器 */
      eval(fnS("trAmountsPending").replace(/^function /, "var trAmountsPending2 = function "));
      eval(fnS("trPendKey").replace(/^function /, "var trPendKey = function ").replace("trAmountsPending(S)", "trAmountsPending2(S)"));
      eval(src.match(/^const TR_PEND_SLOW_MS = [^\n]*$/m)[0].replace(/^const /, "var "));
      const T1 = 1e12, bag = { env: "cloud", sent: { a: 1 }, save: "sent", sentAt: T1 };
      ok("§2 20 秒之前是不講秒數那一句;之後升級成帶數字那一句", trPendKey(bag, T1 + 1000, true) === "tr.cloud.startPendAmounts"
        && trPendKey(bag, T1 + TR_PEND_SLOW_MS, true) === "tr.cloud.startPendAmounts" && trPendKey(bag, T1 + TR_PEND_SLOW_MS + 1, true) === "tr.cloud.startPendSlow"
        && TR_PEND_SLOW_MS === 20000);
      // 常態句分兩版(Z / 非 Z),升級句兩版共用——慢的時候講的是「主機還在回報」,那跟有沒有金額無關
      ok("§2 Z 與非 Z 各一句常態句;過了 20 秒兩邊都換成同一句升級句",
        trPendKey(bag, T1 + 1000, true) === "tr.cloud.startPendAmounts" && trPendKey(bag, T1 + 1000, false) === "tr.cloud.startPendAmountsStale"
        && trPendKey(bag, T1 + 9e6, true) === "tr.cloud.startPendSlow" && trPendKey(bag, T1 + 9e6, false) === "tr.cloud.startPendSlow");
      /* 這條比的是**寫死的 5000**,不是 cloud.js 的 MIN_GAP_MS。它保的是「升級句的門檻不會被調到
         跟常態等待同一個數量級」;它**不會**在有人把 MIN_GAP_MS 從 5 秒改大時變紅(那時 20 秒可能
         已經不到三倍了,這裡照樣綠)。要連動得把 MIN_GAP_MS 從 cloud.js 讀進來比——刻意不做:
         renderer 這支測試不該依賴 main process 那個檔的內部常數名。 */
      ok("§2 門檻不得低於常態(約 5 秒)的三倍", TR_PEND_SLOW_MS >= 3 * 5000);
      ok("§2 沒在等的時候兩句都不出(本機、失敗、沒送過)", trPendKey({ env: "local", sent: { a: 1 }, sentAt: T1 }, T1 + 9e6) === null
        && trPendKey({ env: "cloud", sent: { a: 1 }, save: "failed", sentAt: T1 }, T1 + 9e6) === null && trPendKey({ env: "cloud", sent: null }, T1) === null);
      ok("§2 送出時間有記下來(沒有它就永遠升不了級)", /S\.sent = poA \? trAllocCol\(\{ allocations: sentAl \}, poA, null\) : sending; S\.sentAcct = poA \|\| null; S\.sentAt = Date\.now\(\);/.test(src) && /sent: null, sentAt: 0,/.test(src)); }
    // 送出中那一態怎麼算:只有雲端、而且存檔沒失敗
    // trAmountsPending 讀袋子(不在純邏輯區):從原文切出來跑
    eval(fnS("trAmountsPending").replace(/^function /, "var trAmountsPending = function "));
    const AP = (bag) => trAmountsPending(bag);
    ok("§2 判定:雲端 + 有 sent + 沒失敗;本機不算、失敗不算(失敗時原因行要講失敗)",
      AP({ env: "cloud", sent: { a: 1 }, save: "sent" }) === true && AP({ env: "cloud", sent: { a: 1 }, save: "failed" }) === false
      && AP({ env: "local", sent: { a: 1 } }) === false && AP({ env: "cloud", sent: null }) === false);
    ok("§2 aria-describedby 指到畫面上那一句(trZGuide.desc:原因行;純 Z 還沒啟動時是狀態行、部位霧開著時是卡上那句,spec-autotrade-empty §6-1)", /if \(zv\.off \|\| zv\.book\) b\.setAttribute\("aria-describedby", zg\.desc\);/.test((fnS("trPaintHeadText") + fnS("trPaintHead"))));
    const po2 = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
    const zhOf = (k) => (po2("zh").match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\nmsgstr "([^\n]*)"')) || [])[1] || "";
    ok("§2 常態那一句:講在等誰、會自己好,**不講秒數**,也不叫人再去設定金額",
      zhOf("tr.cloud.startPendAmounts") === "新金額已送到主機，正在等回報。回報進來就能啟動。"
      && /You’ll be able to start once it reports back\./.test(po2("en"))
      && !/分鐘|秒/.test(zhOf("tr.cloud.startPendAmounts")) && !/先到「部位」/.test(zhOf("tr.cloud.startPendAmounts")));
    ok("§2 非 Z 那一句:一樣不講秒數,只說這一頁的數字還是舊的——不說「回報進來就能啟動」(鈕本來就能按),也不是警告",
      zhOf("tr.cloud.startPendAmountsStale") === "新金額已送到主機，正在等回報。這一頁的數字還是舊的。"
      && /The numbers on this page are still the old ones\./.test(po2("en"))
      && !/分鐘|秒/.test(zhOf("tr.cloud.startPendAmountsStale")) && !/就能啟動|先到「部位」/.test(zhOf("tr.cloud.startPendAmountsStale")));
    ok("§2 慢的那一句才講數字,而且叫人不要再按一次(同 plan.err.slow 的語氣)",
      zhOf("tr.cloud.startPendSlow") === "比平常久。主機還在回報，不用再按一次，最久大約兩分鐘。"
      && /Taking longer than usual\./.test(po2("en")) && /兩分鐘/.test(zhOf("tr.cloud.startPendSlow")));
    // §2-3c(a):spinner 放在原因行上,**不放進鈕裡**
    const noamt = fnS("trPaintNoAmt");
    ok("§2-3c spinner 在等回報那一句的句首(沿用 .cx-wait / .spin16),句子整段包在一個 span 裡(不然 flex 會把它切成好幾欄)",
      /const wait = key === "tr\.cloud\.startPendAmounts" \|\| key === "tr\.cloud\.startPendAmountsStale" \|\| key === "tr\.cloud\.startPendSlow";/.test(noamt) && /p\.classList\.toggle\("cx-wait", wait\);/.test(noamt)
      && /if \(wait\) \{ const sp = trEl\("span", "spin16"\); sp\.setAttribute\("aria-hidden", "true"\); p\.appendChild\(sp\); \}/.test(noamt)
      && /const line = wait \? trEl\("span", ""\) : p;/.test(noamt)
      && /\.main-head \.tr-noamt\.cx-wait \{ display: flex; align-items: flex-start; gap: var\(--space-8\); \}/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8")));
    /* §1 規則 6:控件只有在「用戶按了這顆控件、動作還在路上」時才可以用進行式標籤冒充狀態。
       這一段用戶按的是儲存,不是啟動下單——所以那顆鈕從頭到尾就是「啟動下單」,只是停用。
       列舉打包版裡每一個「…中…」的控件標籤,確認它們都只出現在自己那顆控件的在途分支裡。 */
    const head6 = (fnS("trPaintHeadText") + fnS("trPaintHead"));
    ok("§1 規則 6:等回報期間主鈕的字沒變(沒有 tr.starting / 沒有另造進行式),spinner 也不在鈕裡",
      !/spin16/.test(head6)
      && /trGoFace\(b, t\(gv\.key\), trGoKind\(gv\.key\)\);/.test(head6) && /const key = ask \? \(pendingAcct \? "tr\.acct\.confirming" : "tr\.acct\.btn"\)\n\s*: pending \? \(pending\.want === "halted" \? "tr\.stopping" : "tr\.starting"\) : still \|\| trStopSide\(state\)/.test(src));
    { /* 規則 6 的閘門:控件的字不會變成狀態。清單**從 strings.js 掃出來**(zh 值以「中…」結尾),
         不是手寫——手寫的話新加一個進行式標籤沒有人會發現。掃 renderer 每一個檔、每一個出現處
         (不是只查第一個),原文先剝註解(註解裡出現 pending 這個字不守任何門)。
         要求:每個出現處前面 WIN 字內要有**自己那顆控件的在途旗標**——讀它(if / 三元)或在同一段
         動作裡設它(SRC.busy = true 後才換字)都算,因為「使用者按了才變字」正是規則 6 要的。
         STATUS_ONLY 是從來不掛在控件上的狀態字(讀取中 / 偵測中 / 群益清單列右側的安裝中、匯入中、讀取中、查詢中),它們本來就是狀態,不受本條管。
         守不住的情形:WIN 字內剛好有個無關的 pending / busy。要真正的防護得做 AST,這裡換來的是
         「新增一個沒人守的進行式標籤會紅」,那是稽核指出的那個洞。 */
      const S2 = (() => { const raw = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
        return (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")"); })();
      // 群益開通清單右側的短結果(renderer/capital.js capRow 的 .cap-r):列的狀態,不掛在任何控件上
      const STATUS_ONLY = ["tr.loading", "cn.detecting", "cx.ip.loading", "tr.cloud.hdConnecting", "cap.s.setupRun", "cap.pfx.importing", "cap.s.readRun", "cap.s.querying",
        "pres.s.setupRun", "pres.s.orderRun", "pres.s.probeRun", "pres.s.workerRun",   // 統一清單列右側(renderer/president.js 同 capRow)
        "sp.s.setupRun", "sp.s.loginRun", "sp.s.simRun", "sp.s.simWait", "sp.s.workerRun",   // 永豐清單列右側(renderer/sinopac.js 同 capRow)
        "tr.presBooting",    // 標題下狀態行:統一下單程式剛起、第一筆帳戶回報還沒回來(trPresBooting),不掛在任何控件上
        "tr.typecPending",   // 投資組合還沒有權重時表格格子裡的字(機器在算第一輪,Wei 10-15 改「計算中…」),不掛在任何控件上
        "tr.posPending",     // 自動下單 › 部位表底:剛送單、部位還在等回報(trPosPending;永豐、富邦連接框完成頁的讀屏同一句),不掛在任何控件上
        "ud.h.checking",     // 補歷史框「檢查中」那一步的狀態句(renderer/userdata.js;role=status 的段落),不掛在任何控件上
        "sc.trying",         // 收集腳本設定卡「試跑中」那一步的狀態句(renderer/userdata.js;role=status 的段落),不掛在任何控件上
        "team.loading"];     // 團隊頁讀取中(renderer/team.js;role=status 的段落),不掛在任何控件上
        // tc.st.starting 0.1.74 起是「連接中」(圓環已經講在等,不帶「…」;collect-detail-redesign §2),不再是進行式標籤
      const prog = Object.keys(S2.zh).filter((k) => /中…$/.test(S2.zh[k]) && STATUS_ONLY.indexOf(k) < 0);
      const RD = path.join(__dirname, "..", "shell", "renderer");
      const files = fs.readdirSync(RD).filter((f) => f.endsWith(".js") && f !== "strings.js" && f !== "i18n.js");
      /* 最後一項 t("cx.connected") = 設定頁帳號列那個 failed ? … : connected ? … : 串接中…
         的三元,「既沒失敗也還沒連上」就是它的在途條件。 */
      const WIN = 260;  // 夠到 app.js 方案卡那張 per-state 表的 st: ["busy"](離標籤 240 字)
      const FLAG = /pending|busy|optBusy|save === "saving"|cx\.retest|unbinding|deleting|flying|updating|restarting|want === "|view === "starting"|t\("cx\.connected"\)|saveStartOn|on\[id\]|on\[acct|trStartPending\(|if \(pend\)|slot\(\)|trVenueWait\(r, id\) === "connecting"/;   // saveStartOn:存金額順便啟動送出中;trVenueWait:頁首狀態句「連接中…」。restarting:主行程更新重開收工中(0.1.10)
      const bad = []; let seen = 0;
      files.forEach((f) => {
        const bare = fs.readFileSync(path.join(RD, f), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
        prog.forEach((k) => {
          const needle = 't("' + k + '")';
          for (let at = bare.indexOf(needle); at >= 0; at = bare.indexOf(needle, at + 1)) {
            seen++;
            if (!FLAG.test(bare.slice(Math.max(0, at - WIN), at))) bad.push(f + ":" + k + "@" + at);
          }
        });
      });
      ok("§1 規則 6:掃出來的 " + prog.length + " 個進行式標籤,在 renderer 全部檔案裡的 " + seen
        + " 個出現處都有自己的在途旗標守著" + (bad.length ? ":" + bad.slice(0, 3).join(", ") : ""),
        prog.length >= 10 && seen >= 15 && bad.length === 0);
      ok("§1 規則 6:清單是掃出來的、跨檔掃、而且 STATUS_ONLY 真的只放狀態字(新加一個進行式標籤會自己被納入)",
        prog.indexOf("tr.starting") >= 0 && prog.indexOf("tr.loading") < 0 && files.length >= 4
        && files.indexOf("app.js") >= 0 && STATUS_ONLY.every((k) => /中…$/.test(S2.zh[k]))); }
    // §2-3c(b):儲存列只講自己的職責,等待那半句交給標頭(規則 4:一個視窗只講一次)
    ok("§2-3c 儲存列不再重複講等待", /msgid "tr\.cloud\.pendAmounts"\nmsgstr "新金額已存到雲端主機。"/.test(po2("zh"))
      && /msgid "tr\.cloud\.pendAmounts"\nmsgstr "The new amounts are saved on the cloud machine\."/.test(po2("en"))
      && !/回報/.test((po2("zh").match(/msgid "tr\.cloud\.pendAmounts"\nmsgstr "([^\n]*)"/) || [])[1] || ""));
    // §2-3b:兩種「—」要分得出來
    const pos = fnS("trAmountTable");
    const cellF = fnS("trPaintPosCell");
    ok("§2-3b 等回報時部位格不畫「—」(那是「策略沒有部位」的意思),部位是 0 時改畫待回報記號;表下常駐一句說明",
      /if \(zero && f\.sentOn\) \{ td\.appendChild\(trEl\("span", "amt-dash"\)\); return; \}/.test(cellF) && (cellF.match(/textContent = "—"/g) || []).length === 2 && /if \(f\.unread\) \{ td\.className = "n pos na" \+ pc; td\.textContent = "—"; return; \}/.test(cellF) && /if \(f\.notYet\) \{[^\n]*td\.textContent = "—"; td\.title = t\("tr\.sigNotYet"\); return; \}/.test(cellF)   // 只有兩種「—」:訊號還沒算出來(post-connect-flow 第 7 列,帶 tooltip)、回報沒帶帳戶清單(不知道是誰的部位);都不是等回報
      && /if \(sentOn\) frag\.appendChild\(trEl\("div", "pf-foot", t\("tr\.cloud\.pendTarget"\)\)\);/.test(pos)); }
  { /* 動作後的爆發輪詢窗(§2-4:真正的止血)。窗是**時間**不是條件——報告永遠不來也會到期,
       到期回到誠實的等待畫面,不會一直轉。這裡把兩個純函式真的跑一遍。 */
    eval(fnS("trBurstBump").replace(/^function /, "var trBurstBump = function "));
    eval(fnS("trBurstOn").replace(/^function /, "var trBurstOn = function "));
    eval(src.match(/^const TR_BURST_MS = [^\n]*$/m)[0].replace(/^const /, "var "));
    const T0b = 1e12;
    const b1 = trBurstBump(null, T0b, TR_BURST_MS, TR_BURST_MAX_MS);
    ok("按一次:窗從現在起算 30 秒", b1.until === T0b + TR_BURST_MS && trBurstOn(b1, T0b + 29999) && TR_BURST_MS === 30000);
    // **有到期日**:這一條紅了就代表窗變成「等到好為止」,報告不來就會一直快輪詢
    ok("窗有到期日:過了就關,不管有沒有等到東西", trBurstOn(b1, T0b + TR_BURST_MS) === false && trBurstOn(b1, T0b + 9e6) === false
      && trBurstOn(null, T0b) === false && /until > now/.test(fnS("trBurstOn")));
    // 連續存檔:只把到期往後推,但總長有上限
    let b = b1;
    for (let i = 1; i <= 40; i++) b = trBurstBump(b, T0b + i * 2000, TR_BURST_MS, TR_BURST_MAX_MS);   // 每 2 秒存一次、存 80 秒
    ok("一直改金額不會把窗推到無限長:總長上限 " + TR_BURST_MAX_MS / 1000 + " 秒(從第一次按下起算)", b.until === T0b + TR_BURST_MAX_MS && b.start === T0b
      && trBurstOn(b, T0b + TR_BURST_MAX_MS) === false
      && trBurstBump(b, T0b + 85000, TR_BURST_MS, TR_BURST_MAX_MS).until === T0b + TR_BURST_MAX_MS);   // 窗還開著時再存,照樣頂在上限
    // 兩次存檔很近:同一個窗往後延,不是開第二個(第二次的 start 還是第一次那個)
    const b2 = trBurstBump(b1, T0b + 2000, TR_BURST_MS, TR_BURST_MAX_MS);
    ok("兩次存檔靠很近:延長同一個窗,不開第二個", b2.start === T0b && b2.until === T0b + 2000 + TR_BURST_MS);
    // 窗過期之後再存一次 = 新的一次(重新拿滿 30 秒與新的上限)
    const b3 = trBurstBump(b, T0b + TR_BURST_MAX_MS + 1, TR_BURST_MS, TR_BURST_MAX_MS);
    ok("窗過期之後再存:重新開一個(不是永遠被舊的上限綁住)", b3.start === T0b + TR_BURST_MAX_MS + 1 && b3.until === b3.start + TR_BURST_MS);
    // 地板:畫面每 2.5 秒催一次,但真正出去的請求由主行程的 MIN_GAP_MS 擋成 5 秒一次
    const cloudSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "cloud.js"), "utf8");
    const mainSrc2 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    ok("地板 5 秒:cloud-refresh 沒帶 force,所以吃得到 MIN_GAP_MS;催得再快也追不過它",
      /const POLL_FOREGROUND_MS = 15 \* 1000, POLL_BACKGROUND_MS = 60 \* 1000, BACKOFF_MS = 60 \* 1000, MIN_GAP_MS = 5 \* 1000;/.test(cloudSrc)
      && /if \(!force && now\(\) - lastTryAt < MIN_GAP_MS\) return snap;/.test(cloudSrc)
      && /ipcMain\.handle\("cloud-refresh", \(e\) => \{ if \(!fromOurPage\(e\)\) return null; cloudHost\(\)\.start\(\); return cloudHost\(\)\.refresh\(\)\.then/.test(mainSrc2)
      && !/refresh\(true\)/.test((mainSrc2.match(/ipcMain\.handle\("cloud-refresh"[^\n]*/) || [""])[0]));   // 那一支不可以帶 force——帶了就繞過地板
    // 接線:窗期間每輪都叫主行程重抓、每輪都重讀、tick 收到 2.5 秒;等到了就提早收窗
    const poll = fnS("trPoll");
    /* 接線。兩條是稽核抓出來的回歸:
       B-2 那一支**不可以 await**(它打網路、postJSON 逾時 20 秒,await 會把本機那一份狀態一起凍住);
       B-1 **不可以早收窗**——早收只認得 C.pending / trAmountsPending,而連接交易所、解除綁定、重新測試
       這三種雲端寫入都不設那兩個,窗一開就被下一輪當場關掉(等於沒開,而且那幾條路一個請求都沒多)。 */
    ok("接線:窗期間重抓(不 await)→ 重讀 → 2.5 秒一輪;而且不早收窗",
      /if \(burst && typeof window\.blave\.cloudRefresh === "function"\) window\.blave\.cloudRefresh\(\)\.catch\(\(\) => \{\}\);/.test(poll)
      && !/await window\.blave\.cloudRefresh/.test(poll)
      && /ENV\.cloudDirty \|\| trPendAny\(C\) \|\| burst \|\|/.test(poll)
      && !/ENV\.burst = null/.test(poll));
    { /* 行為版:窗開著時**下一輪還活著**。B-1 的回歸只用 regex 看不出來——早收那一行在的時候
         regex 照樣通過,而窗其實已經被關掉了。這裡真的跑一次 trPoll 的收窗那一段。 */
      const tick = (bag, burstAt, now) => { const ENV2 = { burst: { start: burstAt, until: burstAt + TR_BURST_MS } };
        // trPoll 裡那一段(現在應該整段不存在):照原文有沒有那一行決定要不要跑
        if (/ENV\.burst = null/.test(poll)) { if (ENV2.burst && !bag.pending && !trAmountsPending2(bag)) ENV2.burst = null; }
        return trBurstOn(ENV2.burst, now); };
      const conn = { env: "cloud", cxSaved: { venue: "paper", at: T0b } };          // 連接交易所:只設 cxSaved
      const retest = { env: "cloud", cxPend: { what: "retest", at: T0b } };          // 重新測試:只設 cxPend
      const unbind = { env: "cloud", cxPend: { what: "unbind", at: T0b } };          // 解除綁定:同上
      const amt = { env: "cloud", sent: { a: 1 }, save: "sent", sentAt: T0b };
      ok("B-1 每一種雲端寫入開的窗,下一輪都還活著(連接 / 重新測試 / 解除綁定 / 存金額)",
        [conn, retest, unbind, amt].every((bag) => tick(bag, T0b, T0b + 1) === true)); }
    ok("觸發點:每一個雲端寫入(trSend 一處全收)+ 連接交易所;本機不開窗(本機沒有這條延遲)",
      /if \(S\.env === "cloud" && res && res\.ok\) ENV\.burst = trBurstBump\(ENV\.burst, Date\.now\(\), TR_BURST_MS, TR_BURST_MAX_MS\);/.test(fnS("trSend"))
      && /ENV\.burst = trBurstBump\(ENV\.burst, Date\.now\(\), TR_BURST_MS, TR_BURST_MAX_MS\);   \/\/ S5/.test(src));
    /* **等待那一態要一直看得見**:窗只是讓它短,不是把它繞過去。窗到期之後(報告還是沒來)
       畫面必須還是那句誠實的等待,而不是空白或永遠的 spinner——這一條紅了就代表那個狀態變成沒人看得到的狀態。 */
    const Vb = { paper: { credentials: true, pair: true, order: true, account: true } };
    const rb = { venues: Vb, config: { amounts: {} }, halt: {}, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } };
    ok("窗到期、報告還是沒來:等待那一態照樣在(鈕停用 + 帶數字那一句),不是空白也不是一直轉",
      trBurstOn(b1, T0b + TR_BURST_MS) === false && trZView("dead", rb).off === true
      && trPendKey({ env: "cloud", sent: { a: 1 }, save: "sent", sentAt: T0b }, T0b + TR_BURST_MAX_MS, true) === "tr.cloud.startPendSlow"
      && trPendKey({ env: "cloud", sent: { a: 1 }, save: "sent", sentAt: T0b }, T0b + TR_BURST_MAX_MS, false) === "tr.cloud.startPendSlow"); }
  { /* §3 載入態:一個視窗只講一次等待,而且通用的「載入中…」只有在三件事都不知道時才用 */
    const po3 = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
    const get3 = (l, k) => { const m = po3(l).match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]*)"')); return m ? m[1] : null; };
    ok("§3 標頭講在等誰,不再用通用的「載入中…」(雲端第一份報告 / 模擬剛存好兩條路都是)",
      /if \(state === "loading"\) return P\(null, null, TR\.env === "cloud" \? t\("tr\.cloud\.hdFetching"\) : trLoadingText\(\)\);/.test(fnS("trStateParts"))
      && get3("zh", "tr.cloud.hdFetching") === "正在跟你的主機要資料" && get3("en", "tr.cloud.hdFetching") === "Fetching data from your machine");
    const ob3 = fnS("trPaintOnboard");
    ok("§3 等待只講一次:內文那兩行不再附第二句「載入中…」;第 1 行兩條路各講各已經完成的事",
      !/t\("tr\.loading"\)/.test(fnS("trWaitTwoLines")) && get3("zh", "tr.cloud.machineUp") === "你的主機在跑。"
      && get3("zh", "tr.cloud.cxSavedPaperDone") === "模擬帳戶已存到雲端主機。"
      && (ob3.match(/tr\.loading/g) || []).length === 0);   // 0.1.24(Wei 10-14):本機那條路也不在內文講了,標頭那一句(trLoadingText)就是唯一一個
    ok("§3 第 2 行沿用 §5 定稿那句(在等誰 / 多久 / 會自己好 / 不用做事),沒有另寫一套", /t\("tr\.cloud\.cxWaiting"\)/.test(fnS("trWaitTwoLines"))
      && /^正在等主機確認，通常一兩分鐘。/.test(get3("zh", "tr.cloud.cxWaiting"))); }
  { // v2 §5:雲端 S5「等主機確認」
    const po = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
    const get = (l, k) => { const m = po(l).match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]*)"')); return m ? m[1] : null; };
    ok("S5 標頭:真實交易所存了、還沒回報 → 連接中…;過了 3 分鐘 → 沒有收到主機確認;模擬帳戶直接當已連接(畫骨架,標頭寫讀取中)", /if \(state === "noaccount" && TR\.env === "cloud" && TR\.cxSaved\) return P\(null, null, trCxSavedStale\(TR\.cxSaved, Date\.now\(\)\) \? t\("tr\.cloud\.hdNoConfirm"\)\n\s*: trCxAssumed\(TR\.cxSaved, Date\.now\(\)\) \? t\("tr\.cloud\.hdFetching"\) : t\("tr\.cloud\.hdConnecting"\)\);/.test(fnS("trStateParts"))
      && fnS("trStateParts").indexOf("TR.cxSaved") < fnS("trStateParts").indexOf("trNoAccountStopped(r) ?"));
    const ob = fnS("trPaintOnboard"), css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
    // 每一個 @media (prefers-reduced-motion …) 區塊的內容(數大括號)
    const rmBlocks = (c) => { const out = []; let i = c.indexOf("@media (prefers-reduced-motion"); while (i >= 0) { let d = 0, k = c.indexOf("{", i); const s0 = k; for (; k < c.length; k++) { if (c[k] === "{") d++; else if (c[k] === "}" && --d === 0) break; } out.push(c.slice(s0, k)); i = c.indexOf("@media (prefers-reduced-motion", k); } return out; };
    ok("S5 內文兩行:第一行已完成的事、第二行圓環 spinner + 正在等主機確認;沒有呼吸點", /ob\.appendChild\(trWaitTwoLines\("tr\.cloud\.cxSavedBn"\)\);/.test(ob) && !/dot busy/.test(ob)
      && /const wait = trEl\("p", "cx-saved cx-wait"\), sp = trEl\("span", "spin16"\);/.test(fnS("trWaitTwoLines")) && /t\("tr\.cloud\.cxWaiting"\)/.test(fnS("trWaitTwoLines"))
      && /if \(assumed \|\| \(state === "loading" && TR\.env === "cloud"\)\) \{ box\.appendChild\(trWaitTwoLines\(assumed \? "tr\.cloud\.cxSavedPaperDone" : "tr\.cloud\.machineUp"\)\); return; \}/.test(ob));
    // reduced-motion 不准停圓環:app.css 全域那條 `* { animation: none !important }` 會連它一起停,所以 trade.css 要在 reduce 裡把它轉回來
    { const appRm = rmBlocks(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "app.css"), "utf8")), allRm = rmBlocks(css).concat(appRm);
      const brCss = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "browser.css"), "utf8"), brRm = rmBlocks(brCss);
      ok("spinner 照 canon Loader:16/2、缺口 1/4、currentColor、1s linear;**沒有** reduced-motion 例外(全域停動畫那條要被轉回來)", /\.spin16 \{ flex: none; display: inline-block; width: 16px; height: 16px; box-sizing: border-box; border: 2px solid currentColor; border-top-color: transparent; border-radius: 50%; animation: trSpin 1s linear infinite; \}/.test(css)
        && !allRm.some((b) => /spin16[^{]*\{[^}]*animation:\s*none/.test(b))
        && (!appRm.some((b) => /\*\s*\{[^}]*animation:\s*none !important/.test(b)) || rmBlocks(css).some((b) => /\.spin16 \{ animation: trSpin 1s linear infinite !important; \}/.test(b)))
        && !/cx-saved \.dot/.test(css));
      ok("內建瀏覽器的 .br-spin 也是載入圓環:reduced-motion 下同樣轉回來(稽核 v052 L2),呼吸點照停",
        /\.br-spin \{[^}]*animation: brSpin 1s linear infinite; \}/.test(brCss)
        && !brRm.concat(appRm).some((b) => /br-spin[^{]*\{[^}]*animation:\s*none/.test(b))
        && (!appRm.some((b) => /\*\s*\{[^}]*animation:\s*none !important/.test(b)) || brRm.some((b) => /\.br-spin \{ animation: brSpin 1s linear infinite !important; \}/.test(b)))
        && brRm.some((b) => /\.br-pulse \{ animation: none;/.test(b))); }
    ok("稽核 B3 退場:頁首沒有〔解除暫停〕,最低版本閘那句 minv.release 跟著拿掉(兩語都不在)", get("zh", "minv.release") === null && get("en", "minv.release") === null);
    ok("狀態行的分隔符統一成「 · 」(不混「・」)", ["tr.runningZ"].every((k) => / · /.test(get("zh", k)) && !/・/.test(get("zh", k))));
    ok("§13-2 模擬帳戶逾時自己一句:不提金鑰、講「再試一次」;真實交易所那句不動", /^模擬帳戶已送出，.*可以再試一次/.test(get("zh", "tr.cloud.cxSavedStalePaper")) && !/金鑰/.test(get("zh", "tr.cloud.cxSavedStalePaper"))
      && /^The paper account was sent,/.test(get("en", "tr.cloud.cxSavedStalePaper")) && /^金鑰已送出，/.test(get("zh", "tr.cloud.cxSavedStale")));
    ok("S5 文字(zh / en)", get("zh", "tr.cloud.hdConnecting") === "連接中…" && get("en", "tr.cloud.hdNoConfirm") === "No confirmation from the machine" && get("zh", "tr.cloud.cxSavedPaper") === null
      && /^正在等主機確認，通常一兩分鐘。/.test(get("zh", "tr.cloud.cxWaiting")) && /^Waiting for the machine to confirm, usually a minute or two\./.test(get("en", "tr.cloud.cxWaiting"))); }
  { // v2 §9-1(列舉):Z 時任何狀態字都不叫人按「啟動下單」——那顆停用或根本不在。真的字串表、zh / en、兩個視角
    const vm = require("vm"), R = path.join(__dirname, "..", "shell", "renderer");
    const cutB = (x, y) => src.slice(src.indexOf(x), src.indexOf(y));
    const ctx = { LANG: "zh", Date, Math, Object, Array, String, Number, JSON, isFinite, isNaN, Set, Map };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const /gm, "var ") + "\n" + fs.readFileSync(path.join(R, "i18n.js"), "utf8").replace(/^(const|let) /gm, "var "), ctx);
    vm.runInContext((cutB("/* ── 純邏輯(", "/* ── 純邏輯到此") + cutB("/* ── 視角純邏輯(", "/* ── 視角純邏輯到此")).replace(/^const /gm, "var "), ctx);
    vm.runInContext(STATE_FNS.map(fnS).join("\n") + STATE_SHIM + fnS("trFailStopped") + fnS("trReport"), ctx);
    ctx.trStamp = () => "09/21 22:26"; ctx.trKeyBad = () => false;
    const Vz = { paper: { credentials: true, pair: true, order: true, account: true } };
    const halts = [{}, { halted: true, source: "web" }, { halted: true, source: "reconciler" }, { halted: true, source: "portfolio" }];
    const recs = [{ alive: true }, { alive: false }, { alive: false, heartbeat_at: 100 }, { alive: false, stopped: { reason: "machine_restart", at: 1 } }, { alive: false, stopped: { reason: "machine_restart", at: 1, gated: true } }];
    const daemons = [undefined, { reconciler: { running: false, wanted: false } }, { reconciler: { running: false, wanted: true } }];
    const cfgs = [{ amounts: {} }, { amounts: { a: 0 } }, undefined];
    const hosts = [{ alive: true, running: true }, { alive: false, running: false, lastExit: { code: 1, at: Date.now() }, restarts: 1 }];
    const bad = []; let n = 0;
    ["zh", "en"].forEach((lang) => { vm.runInContext("LANG = " + JSON.stringify(lang), ctx);
      [Vz, {}].forEach((venues) => halts.forEach((halt) => recs.forEach((reconciler) => daemons.forEach((daemon) => cfgs.forEach((config) => hosts.forEach((host) => ["local", "cloud"].forEach((env) => {
        const report = { venues, halt, reconciler, ...(daemon ? { daemon } : {}), ...(config ? { config } : {}), account: { venues: { paper: { ok: true, equity: 1000 } } } };
        const st = { ...host, report, ...(env === "cloud" ? { cloud: { code: "OK", machine: { state: "running" } } } : {}) };
        ctx.TR = { env, st }; vm.runInContext("var TR = this.TR", ctx);
        const state = vm.runInContext("trExecState(TR.st)", ctx), z = vm.runInContext("trNoAmounts(TR.st.report) || trNoAccountStopped(TR.st.report)", ctx);
        if (!z) return;
        n++;
        const texts = [vm.runInContext("trStateText(" + JSON.stringify(state) + ")", ctx), vm.runInContext("trShortState(" + JSON.stringify(state) + ")", ctx)];
        const zv = vm.runInContext("trZView(" + JSON.stringify(state) + ", TR.st.report)", ctx); if (zv.reason) texts.push(vm.runInContext("t(" + JSON.stringify(zv.reason) + ")", ctx));
        // §12:「尚未啟動下單」是狀態描述(不需要 Z 變體),先拿掉再查「叫人按鈕」的字
        const notStarted = vm.runInContext('t("tr.notStarted")', ctx);
        if (texts.some((x) => /啟動下單|Start trading/i.test(String(x).split(notStarted).join("")))) bad.push(lang + "/" + env + "/" + state + ": " + texts[0]);
      })))))));
    });
    ok("§9-1 列舉:Z 的每一種報告(" + n + " 種,zh / en × 本機 / 雲端 × 下單機在不在)狀態行、頂列短詞、原因行都沒有「啟動下單」/ Start trading" + (bad.length ? ":" + bad.slice(0, 2).join(" | ") : ""), n > 500 && bad.length === 0);
    vm.runInContext('LANG = "zh"', ctx);
    const one = (report, st0) => { ctx.TR = { env: "local", st: { alive: true, running: true, ...st0, report } }; vm.runInContext("var TR = this.TR", ctx); return vm.runInContext("trStateText(trExecState(TR.st))", ctx); };
    { // §12:狀態句只講發生了什麼(不提金額、不提鈕);出口只在原因行。B0 是唯一保留出口的狀態句
      const Vz2 = { paper: { credentials: true, pair: true, order: true, account: true } };
      const cases = [["A′", { venues: Vz2, config: { amounts: {} }, halt: { halted: true, source: "reconciler" }, reconciler: { alive: true } }],
        ["B(本機、有 HALT)", { venues: Vz2, config: { amounts: {} }, halt: { halted: true, source: "web" }, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } }],
        ["B(本機、沒 HALT)", { venues: Vz2, config: { amounts: {} }, halt: {}, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } }],
        ["dead", { venues: Vz2, config: { amounts: {} }, halt: {}, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: true } } }]];
      vm.runInContext('LANG = "zh"', ctx);
      const bad2 = cases.filter(([, r]) => { const txt = one(r); return /還沒有策略設定金額|解除暫停|「部位」/.test(txt); });
      ok("§12 Z 的狀態句不提金額、不提鈕(A′ / B 雲端 / B 本機兩種 / dead)" + (bad2.length ? ":" + bad2[0][0] + " → " + one(bad2[0][1]) : ""), bad2.length === 0
        && /主機重開過，什麼單都不下。部位現在沒有人在管/.test(one({ venues: Vz2, config: { amounts: {} }, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } })));
      ok("§12 A(用戶自己按的暫停)與「尚未啟動下單」不需要 Z 變體:原句本來就沒提鈕", /: P\(t\("tr\.s\.off"\), t\("tr\.notStarted"\), rec\.heartbeat_at \? t\("tr\.lastRun"[^\n]*\) : ""\);/.test(fnS("trStateParts"))
        && !/tr\.notStartedZ|tr\.haltReasonZ/.test(src) && /不開新倉，平倉與停損停利照常執行。/.test(one({ venues: { paper: { credentials: true, pair: true, order: true, account: true } }, config: { amounts: {} }, halt: { halted: true, source: "web" }, reconciler: { alive: true } })));   // Wei 12-15 裁示 8:不再有「被擋著」那句與〔解除暫停〕
      // 設計簡化複看 §1:B0 改寫「已暫停 · 還沒連接交易所」,出口是 onboard 的〔連接交易所〕
      ok("§12 B0 的狀態句是「已暫停 · 還沒連接交易所」(沒有停用的啟動鈕,也就沒有原因行)", /^已暫停 · 還沒連接交易所$/.test(one({ venues: {}, config: { amounts: {} }, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }))
        && trZView("noaccount", { venues: {}, config: { amounts: {} }, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }).reason === null);
      // 驗收:一個標頭裡「還沒有策略設定金額」只出現一次(狀態句 + 原因行合起來算)
      const once = cases.concat([["B(雲端)", { venues: Vz2, config: { amounts: {} }, halt: {}, reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }]])
        .map(([n2, r]) => { const zv2 = trZView(vm.runInContext("trExecState({ alive: true, running: true, report: this.R })", Object.assign(ctx, { R: r })), r);
          const full = one(r) + (zv2.reason ? vm.runInContext("t(" + JSON.stringify(zv2.reason) + ")", ctx) : ""); return [n2, (full.match(/還沒有策略設定金額/g) || []).length]; });
      // 頁首簡化 §4、§7:出口是〔解除暫停〕的那兩態(A′、B 本機有 HALT)不講金額,講被擋著的是自己的策略程式;其餘照舊一次
      ok("§12 驗收:任一 Z 狀態的標頭裡「還沒有策略設定金額」只出現一次(Wei 12-15 裁示 8:不再有出口是解除暫停的那兩態)" + JSON.stringify(once), once.every(([, c]) => c === 1));
      // 驗收(代理指標):en 1024 的標頭 ≤ 6 行 —— harness 量不到排版,改鎖字數(稽核量到原本 216px / 8+4 行,砍掉尾巴後約 130px)
      vm.runInContext('LANG = "en"', ctx);
      const lens = cases.map(([n2, r]) => [n2, one(r).length]);
      ok("§12 驗收(代理):en 的 Z 狀態句都 ≤ 150 字元" + JSON.stringify(lens), lens.every(([, L]) => L <= 150));
      vm.runInContext('LANG = "zh"', ctx); } }
  /* ── 總覽:雲端也畫權益曲線與當日損益(0.1.1)。同一條畫圖路,TR.env 只決定資料來源;
     三態分得出來:還沒讀過(載入中)/ 讀不到(讀不到,不是 0、不是「還沒有紀錄」)/ 讀到了但點不夠(還不夠畫)。 */
  { const vm = require("vm"), R = path.join(__dirname, "..", "shell", "renderer");
    // 整支切出來(數大括號);async 的那支把前綴一起帶上
    const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return (src.slice(i - 6, i) === "async " ? "async " : "") + src.slice(i, k + 1); } throw new Error("no " + n); };
    const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")), envb = src.slice(src.indexOf("/* ── 視角純邏輯("), src.indexOf("/* ── 視角純邏輯到此"));
    // 總覽整段(0.2.4 起函式多、常數跨行):切「總覽:PnL 條」到「機器側事件」那一整段,加上段外用到的幾支
    const ovRegion = src.slice(src.indexOf("/* ── 總覽:PnL 條"), src.indexOf("// 機器側事件 → 兩段字")).replace(/^(const|let) /gm, "var ");
    const consts = ["tr2", "trMD", "trRouteSig"].map((c) => { const m = src.match(new RegExp("^const " + c + " = [^\\n]*", "m")); if (!m) throw new Error("no " + c); return m[0].replace(/^const /, "var "); }).join("\n") + "\n" + ovRegion;
    const fns = ["trEl", "trSec", "trReport", "trVenueId", "trVenueLabel", "trCcy", "trUnit", "trWithUnit", "trEquity", "trOvEquity", "trEquitySegs", "trIsPaper", "trFmt", "trFmt2", "trStamp", "trHM", "trTipLabel", "trWith", "trZRows"].map(cutF).join("\n");
    const node = (tag) => ({ tag, id: "", className: "", kids: [], text: "", dataset: {}, attrs: {}, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); },
      setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {}, get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
    const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
    const box = node("div"); box.querySelector = () => null;
    const ctx = vm.createContext({ document: { createElement: node, createDocumentFragment: () => node("#frag"), createTextNode: (s) => s }, requestAnimationFrame: () => 0, Date, Math, JSON, Array, Object, Number, String, isFinite, console, Map, Set,
      $: (id) => (id === "tr-over" ? box : null), t: (k, v) => (v ? k + "|" + JSON.stringify(v) : k), LANG: "en", CX_VENUES: {}, PAPER: "paper", BINANCE: "binance", trShould: () => true, trOvEvents: () => node("div"), trEvListFocus: () => {}, trZDraft: () => false, trackFeature: () => {} });
    vm.runInContext((pure + envb).replace(/^const /gm, "var ") + "\n" + consts + "\n" + fns + "\nvar trTipSeq = 0;\ntrHlFeeAsks = () => []; trDrawCurve = () => {}; trExpiredSig = () => []; trCloseFactSig = () => []; trCloseRowGone = () => false; trCvEscWire = () => {};", ctx);
    // 有一支策略設了金額:這一段測的是一般總覽;還沒選策略／金額全 0 的總覽另在 check_shell_autotrade_empty.js
    const REPORT = { venues: { binance: { credentials: true, pair: true, order: true, account: true } }, account: { venues: { binance: { ok: true, equity: 1234.5, currency: "USDT" } } }, config: { amounts: { s1: 100 } } };
    // at = 現在:畫的時候不再去讀(讀是另外測);還沒讀過那一態給一個永遠不回的 api
    // gate:trLoadCurve 判的那一態(雲端恆 on);畫面測試不給 = 還沒判出來(沒有績效區),測績效區的那幾條自己給 on
    const bag = (env, ov) => ({ env, st: { report: REPORT }, sig: {}, open: false, tab: "over", api: { tradeEquity: () => new Promise(() => {}), tradeEvents: () => new Promise(() => {}) }, ov: { mode: "equity", days: 30, curve: null, curveErr: false, perf: null, perfErr: false, gate: null, ui: [], uiErr: false, geo: null, at: Date.now(), auth: "0-", ...ov } });
    const H = 3600, now = Math.floor(Date.now() / 1000);
    // 主行程 cloud.js 對好形狀後、envApi 攤平的那一份:第三點之前有一筆入金(anomaly);0.2.4 起 basis 不再依異動換
    const CLOUD = { code: "OK", curve: [{ ts: now - 5 * H, equity: 1000, basis: "equity" }, { ts: now - 4 * H, equity: 1010, basis: "equity" }, { ts: now - 3 * H, equity: 2010, basis: "equity" }, { ts: now - 2 * H, equity: 2030, basis: "equity" }, { ts: now - H, equity: 2020, basis: "equity" }],
      currency: "USDT", baseline_ts: now - 5 * H, today: { pnl: 12.5, start_equity: 1000 }, unrealized: null, anomalies: [{ ts: now - 3 * H, note: "flow_detected" }] };
    const LOCAL = { code: "OK", curve: [{ ts: now - 5 * H, equity: 1000, basis: "equity" }, { ts: now - 4 * H, equity: 1010, basis: "equity" }, { ts: now - 3 * H, equity: 2010, basis: "wallets" }, { ts: now - 2 * H, equity: 2030, basis: "wallets" }, { ts: now - H, equity: 2020, basis: "wallets" }],
      currency: "USDT", baseline_ts: now - 5 * H, today: { pnl: 12.5, start_equity: 1000 } };
    // 主行程 cloud.js 對好形狀的組合績效:三格 ok、波動 estimate(有數字)、年化 accumulating 帶 reason、Sharpe accumulating 不帶
    const PERF = { code: "OK", metrics: { cumulative_return: { value: 0.1234, status: "ok" }, max_drawdown: { value: 0.061, status: "ok", window_days: 12 }, annual_return: { value: null, status: "accumulating", reason: "flow_merged" },
      volatility: { value: 0.4567, status: "estimate", reason: "insufficient_time", sample_hours: 30 }, sharpe: { value: null, status: "accumulating" }, trade_count: { value: 1234, status: "ok" } },
      pnl_curve: [{ ts: now - 5 * H, pnl: 0 }, { ts: now - 4 * H, pnl: 10 }, { ts: now - 3 * H, pnl: null }, { ts: now - 2 * H, pnl: 30 }, { ts: now - H, pnl: 20 }], currency: "USDT", baseline_ts: null };
    const paint = (b) => { ctx.TR = b; box.textContent = ""; vm.runInContext("TR = this.TR; trPaintOver()", ctx); return flat(box); };
    const cls = (all, c) => all.filter((n) => (" " + n.className + " ").includes(" " + c + " "));
    const canvasOf = (all) => all.find((n) => n.tag === "canvas");
    const foots = (all) => cls(all, "pf-foot").map((n) => n.textContent), states = (all) => cls(all, "pf-state").map((n) => n.textContent);
    const dayCell = (all) => { const c = cls(all, "stat"); return c.length === 2 || c.length === 3 ? cls(flat(c[1]), "sv")[0] : null; };
    { const un = (env, unrealized, o) => { const all = paint(Object.assign(bag(env, { curve: { ...CLOUD, unrealized } }), o)), c = cls(all, "stat"); return { n: c.length, half: c.filter((x) => /\bhalf\b/.test(x.className)).length, sv: c[2] && cls(flat(c[2]), "sv")[0], tip: !!c[2] && cls(flat(c[2]), "sl-tip").length }; };
      const a = un("cloud", -3.5), z = un("cloud", 0), b = un("cloud", null), none = [un("cloud", undefined), un("cloud", NaN), un("cloud", "3"), un("local", undefined)];
      ok("第三格「未實現（合約持倉）」有數字:負數紅、0 不帶號、名稱掛說明", a.n === 3 && a.half === 2 && a.sv.textContent === "-3.50USDT" && a.sv.className.includes("neg") && a.tip === 1 && z.n === 3 && z.sv.textContent === "0.00USDT" && z.tip === 1, J([a, z]));
      ok("null(有帳戶讀不到):那格照畫、寫「—」、說明照掛", b.n === 3 && b.half === 2 && b.sv.textContent === "—" && b.sv.className.includes("na") && b.tip === 1, J(b));
      ok("沒有這一欄或不是數字:不畫這一格,維持兩格各半", none.every((x) => x.n === 2 && x.half === 0), J(none));
      ok("看著一個帳戶:數字是整台的,不畫", vm.runInContext("(() => { const T = TR; TR = { ov: { curve: { unrealized: 5 } } }; const r = [trOvUnreal(true), trOvUnreal(false)]; TR = T; return r[0] === undefined && r[1] === 5; })()", ctx) === true); }
    { const all = paint(bag("cloud", { curve: CLOUD }));
      const cv = canvasOf(all), day = dayCell(all);
      // spec overview-perf-and-flows C-7.1(Wei 裁):權益畫整段,資金異動不再只畫最後一段、圖下不再有那一句(記號代替)
      ok("雲端:有資金異動也畫整段(讀屏 label 5 筆、從 1000.00 起)與當日損益格(+12.50、+1.25%);圖下沒有資金異動那一句、也不講口徑那一句",
        !!cv && cv.attrs.role === "img" && /"n":5/.test(cv.attrs["aria-label"]) && /"a":"1,?000\.00 USDT"/.test(cv.attrs["aria-label"]) && /^tr\.ov\.curveAria\|/.test(cv.attrs["aria-label"])
        && !!day && day.textContent.startsWith("+12.50") && day.className.includes("pos") && cls(all, "sub").some((n) => n.textContent === "+1.25%")
        && foots(all).length === 0 && states(all).length === 0); }
    { const flat1 = CLOUD.curve.map((p) => ({ ...p, basis: "flow1" }));
      const one = canvasOf(paint(bag("cloud", { curve: { ...CLOUD, anomalies: [] , curve: CLOUD.curve.map((p) => ({ ...p, basis: "flow0" })) } })));
      const before = paint(bag("cloud", { curve: { ...CLOUD, curve: flat1 } }));
      ok("雲端:沒有資金異動 / 異動在所選區間之前(區間內只有一段)→ 照舊全畫 5 筆、不出資金異動那一句",
        !!one && /"n":5/.test(one.attrs["aria-label"]) && !!canvasOf(before) && /"n":5/.test(canvasOf(before).attrs["aria-label"]) && !foots(before).some((x) => x.startsWith("tr.ov.flowNote")));
      const fresh = paint(bag("cloud", { curve: { ...CLOUD, curve: CLOUD.curve.slice(0, 2).concat([{ ts: now - H, equity: 146.74, basis: "equity" }]), anomalies: [{ ts: now - H, note: "venue_change" }] } }));
      ok("雲端:剛換綁、最後一筆在異動之後 → 照樣整段畫(3 筆),沒有 flowWait 那一態", !!canvasOf(fresh) && /"n":3/.test(canvasOf(fresh).attrs["aria-label"]) && states(fresh).length === 0 && foots(fresh).length === 0); }
    { const all = paint(bag("cloud", { curve: CLOUD, mode: "pnl", gate: "on" })), cv = canvasOf(all);
      // spec A-6:累積損益只讀平台那條,不再從本機曲線推算;平台那份還沒回來 = 載入中
      ok("雲端:累積損益 mode、組合績效還沒回來 → 績效區與曲線各一行載入中,不畫本機推算的線", !cv && states(all).join() === "tr.loading,tr.loading" && foots(all).length === 0); }
    { const all = paint(bag("local", { curve: LOCAL })), cv = canvasOf(all), day = dayCell(all);
      ok("這台電腦不變:同一條路畫,口徑換過那一句照舊(不是資金異動)、當日損益照算", !!cv && /"n":5/.test(cv.attrs["aria-label"]) && !!day && day.textContent.startsWith("+12.50") && foots(all).includes("tr.ov.basisNote") && !foots(all).some((x) => x.startsWith("tr.ov.flowNote"))); }
    { // cx.perfNote 從總覽區腳搬進總權益氣泡:模擬才接、zh 不加空白、真錢氣泡不變
      const tipOf = (lang, venue) => { ctx.LANG = lang; const b = bag("local", { curve: LOCAL }); b.st = { report: { venues: { [venue]: { credentials: true, pair: true, order: true, account: true } }, account: { venues: { [venue]: { ok: true, equity: 1000, currency: "USDT" } } }, config: { amounts: { s1: 100 } } } };
        const all = paint(b); ctx.LANG = "en"; return { tip: cls(all, "tip")[0].textContent, foots: foots(all) }; };
      const pz = tipOf("zh", "paper"), pe = tipOf("en", "paper"), rz = tipOf("zh", "binance");
      ok("模擬:總權益氣泡接 cx.perfNote(zh 不加空白、en 一個空白),區腳不再出;真錢氣泡只有第一句", pz.tip === "tr.ov.equityTipcx.perfNote" && pe.tip === "tr.ov.equityTip cx.perfNote" && rz.tip === "tr.ov.equityTip" && ![pz, pe, rz].some((x) => x.foots.some((f) => f.includes("cx.perfNote"))), JSON.stringify({ pz, pe, rz })); }
    { // 設計稽核 desktop-10-08 #1:TWD 帳戶(統一)總權益與當日損益整數、負值 U+2212(同資產分頁的淨值 trTwd);USDT 照舊兩位
      const TWD = { venues: { president: { credentials: true, pair: true, order: true, account: true } }, account: { venues: { president: { ok: true, equity: 12145031.5, currency: "TWD" } } } };
      const twd = (pnl) => { const bg = bag("local", { curve: { ...LOCAL, currency: "TWD", today: { pnl, start_equity: 12141581.5 } } }); bg.st = { report: TWD }; const all = paint(bg), c = cls(all, "stat"); return { eq: cls(flat(c[0]), "sv")[0], day: cls(flat(c[1]), "sv")[0] }; };
      const up = twd(3450), dn = twd(-3450.4), z = twd(0.3);
      ok("#1 TWD:總權益 12,145,032 TWD(不是 12,145,031.50);當日損益 +3,450 / −3,450(U+2212)、四捨五入到 0 寫 0 不帶號不上色",
        up.eq.textContent === "12,145,032TWD" && up.day.textContent === "+3,450TWD" && up.day.className.includes("pos") && dn.day.textContent === "−3,450TWD" && dn.day.className.includes("neg")
        && z.day.textContent === "0TWD" && !/pos|neg/.test(z.day.className), J([up.eq.textContent, up.day.textContent, dn.day.textContent, z.day.textContent])); }
    { const all = paint(bag("cloud", { curve: { code: "OK", curve: [], currency: "USDT", baseline_ts: null, today: null, unrealized: null, anomalies: [] } }));
      const one = paint(bag("cloud", { curve: { code: "OK", curve: [{ ts: now - H, equity: 5, basis: "flow0" }], currency: "USDT", baseline_ts: now - H, today: null, unrealized: null, anomalies: [] } }));
      const oneL = paint(bag("local", { curve: { ...LOCAL, curve: [{ ts: now - H, equity: 5, basis: "wallets" }], today: null } }));
      ok("舊 api 沒帶 total:沒有點 →「這段期間沒有紀錄。」一句,不整塊藏掉;只有一筆 → 照畫、沒有句子;當日損益是「—」不是 0", states(all).join() === "tr.ov.emptyBaseline" && !canvasOf(all) && dayCell(all).textContent === "—"
        && states(one).join() === "" && !!canvasOf(one) && states(oneL).join() === "" && !!canvasOf(oneL), J([states(all), states(one), states(oneL)])); }
    { const all = paint(bag("cloud", { curve: { code: "UNREACH", curve: [] }, curveErr: true }));
      ok("雲端:讀不到 →「讀不到」那一句(不是「還沒有紀錄」),當日損益「—」不上色、沒有 0.00", states(all).join() === "tr.ov.curveUnreach" && !canvasOf(all) && dayCell(all).textContent === "—" && dayCell(all).className.includes("na") && !flat(box).some((n) => /0\.00/.test(n.text)));
      const ld = paint(bag("cloud", { curve: null }));
      ok("雲端:還沒讀過 → 載入中(不是「還沒有紀錄」;績效區同時是載入中)", states(ld).join() === "tr.loading,tr.loading" && !canvasOf(ld)); }
    // 組合績效六格(照網頁 buildOvPerf)
    { const all = paint(bag("cloud", { curve: CLOUD, perf: PERF, gate: "on" })), grid = cls(all, "perf-stats")[0], stats = grid ? cls(flat(grid), "stat") : [];
      const sv = (i) => cls(flat(stats[i]), "sv")[0], tip = (i) => cls(flat(stats[i]), "tip")[0].textContent, lbl = (i) => flat(stats[i]).find((n) => n.tag === "button").textContent;
      // spec C-10(Wei 12-16 裁):六格 = 累積報酬、最大回撤、目前回撤、年化報酬、Sharpe、獲利日比例;波動與交易次數收進「更多指標」
      ok("雲端:組合績效六格照裁示順序、label 走網頁那組字串", !!grid && stats.length === 6 && [lbl(0), lbl(1), lbl(2), lbl(3), lbl(4), lbl(5)].join() === "tr.ov.perf.cum,tr.ov.perf.dd,tr.ov.perf.curDd,tr.ov.perf.ann,tr.ov.perf.sharpe,tr.ov.perf.win"
        && cls(all, "label").some((n) => n.textContent === "tr.ov.perf.label"));
      const more = cls(all, "ov-mi"), msv = (i) => cls(flat(more[i]), "sv")[0], mtip = (i) => cls(flat(more[i]), "tip")[0].textContent;
      ok("ok 格:累積報酬 +12.34% 綠、最大回撤 −6.10% 紅(tooltip 帶 {n} 天);交易次數 1,234 收進「更多指標」第 2 個", stats.length === 6 && sv(0).textContent === "+12.34%" && sv(0).className.includes("pos")
        && sv(1).textContent === "−6.10%" && sv(1).className.includes("neg") && tip(1) === 'tr.ov.perf.ddTipOk|{"n":"12"}' && more.length === 7 && msv(1).textContent === "1,234" && tip(0) === "tr.ov.perf.cumTip");
      ok("accumulating 格:「—」(缺值 .na);帶 reason 的 tooltip 用 reason 那句、{d} 代入定義句;不帶的用 gating 那句", stats.length === 6
        && sv(3).textContent === "tr.ov.perf.gating" && sv(3).className === "sv na" && tip(3) === "tr.ov.perf.reason.flowMerged" && sv(4).textContent === "tr.ov.perf.gating" && tip(4) === "tr.ov.perf.sharpeTipGating");
      { const tcss = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), P3 = JSON.parse(JSON.stringify(PERF)); P3.metrics.cumulative_return = { value: null, status: "accumulating" }; P3.metrics.sortino = { value: null, status: "accumulating" };
        const a3 = paint(bag("cloud", { curve: CLOUD, perf: P3, gate: "on" })), s3 = flat(cls(flat(cls(a3, "perf-stats")[0]), "stat")[0]);
        ok("累積報酬累積中:「—」是缺值的樣子,提示講還在累積、帶定義句(不是只剩定義);更多指標的「—」同一個樣子,顏色走 --ink-disabled", cls(s3, "sv")[0].className === "sv na" && cls(s3, "tip")[0].textContent === "tr.ov.perf.accum" && cls(flat(cls(a3, "ov-mi")[2]), "sv")[0].className === "sv na"
          && [".ov-stats", ".ov-mi"].every((x) => tcss.includes(x + " .sv.na { color: var(--ink-disabled); }")) && !/\.sv\.gating/.test(tcss)); }
      ok("estimate 格(更多指標第 1 個):波動印真數字 45.67%、muted(est);tooltip 講樣本 30 小時", more.length === 7 && msv(0).textContent === "45.67%" && msv(0).className.includes("est") && mtip(0) === 'tr.ov.perf.volTipEstHours|{"n":"30"}');
      // reason 是平台給的字串:原型上的鍵不算、認不得的退回概括那句;estimate 講不出樣本量 → 退回累積中
      const P2 = JSON.parse(JSON.stringify(PERF)); P2.metrics.annual_return.reason = "constructor"; P2.metrics.sharpe.reason = "newcode"; P2.metrics.volatility = { value: 0.1, status: "estimate", reason: "flow_merged" }; P2.metrics.max_drawdown = { value: 0.1, status: "estimate" };
      const all2 = paint(bag("cloud", { curve: CLOUD, perf: P2, gate: "on" })), st2 = cls(flat(cls(all2, "perf-stats")[0]), "stat"), mo2 = cls(all2, "ov-mi");
      const sv2 = (i) => cls(flat(st2[i]), "sv")[0], tip2 = (i) => cls(flat(st2[i]), "tip")[0].textContent;
      ok("reason 守門:constructor / 不認得的碼退回 gating 那句;波動 estimate 帶 flow_merged 用 volEst 那張表;沒有 estimate 文案的指標退回累積中", st2.length === 6
        && tip2(3) === "tr.ov.perf.annTipGating" && tip2(4) === "tr.ov.perf.sharpeTipGating" && cls(flat(mo2[0]), "sv")[0].textContent === "10.00%" && cls(flat(mo2[0]), "tip")[0].textContent === "tr.ov.perf.volEst.flowMerged" && sv2(1).textContent === "tr.ov.perf.gating");
      const un = paint(bag("cloud", { curve: CLOUD, perf: null, perfErr: true, gate: "on" }));
      ok("雲端:組合績效讀不到 → 標題 + 讀不到那一句,沒有六格、也沒有 0", cls(un, "perf-stats").length === 0 && states(un).join() === "tr.ov.perfUnreach" && cls(un, "label").some((n) => n.textContent === "tr.ov.perf.label"));
      const lo = paint(bag("local", { curve: LOCAL }));
      ok("這台電腦、開關狀態還沒判出來:沒有組合績效這一段(沒有標題、沒有格、沒有讀不到)", cls(lo, "perf-stats").length === 0 && !cls(lo, "label").some((n) => n.textContent === "tr.ov.perf.label") && !states(lo).includes("tr.ov.perfUnreach"));
      // 累積損益:平台那條優先(異動點的跳變已剔除;null 點不畫、出一句);沒有那一份才本機推算(最後一段減首點)
      const pn = paint(bag("cloud", { curve: CLOUD, perf: PERF, mode: "pnl", gate: "on" })), cvp = canvasOf(pn);
      ok("累積損益用平台那條:4 個有數字的點、從 0 到 20.00;圖下不再講跳變(記號代替,C-10.1)", !!cvp && /"n":4/.test(cvp.attrs["aria-label"]) && /"a":"0\.00 USDT","b":"\+20\.00 USDT"/.test(cvp.attrs["aria-label"]) && foots(pn).length === 0);
      const pn2 = paint(bag("cloud", { curve: CLOUD, perf: null, perfErr: true, mode: "pnl", gate: "on" })), cvp2 = canvasOf(pn2);
      ok("組合績效讀不到:累積損益說讀不到,不本機推算(spec A-6)", !cvp2 && states(pn2).filter((x) => x === "tr.ov.perfUnreach").length === 2); }
    // 讀取:OK 寫進 curve、UNREACH / 拋例外記成 curveErr;等的期間切了區間那份不寫進來(舊區間的);計價幣釘住帳戶回報的
    { const load = async (api, days) => { const b = bag("cloud", {}); b.api = api; ctx.TR = b; if (days) ctx.TR.ov.days = days; await vm.runInContext("TR = this.TR; trLoadCurve()", ctx); return b.ov; };
      const seen = [], seenPf = []; const okApi = { tradeEquity: async (q) => { seen.push(q); return CLOUD; }, tradePerformance: async (q) => { seenPf.push(q); return PERF; }, tradeEvents: async () => ({ code: "OK", events: [] }) };
      const o1 = await load(okApi);
      ok("trLoadCurve:OK → curve / perf 各是那一份、curveErr / perfErr false;兩支都帶著 days 與釘住的計價幣(USDT)去問", o1.curve === CLOUD && o1.curveErr === false && o1.perf === PERF && o1.perfErr === false
        && JSON.stringify(seen) === '[{"days":30,"currency":"USDT"}]' && JSON.stringify(seenPf) === '[{"days":30,"currency":"USDT"}]');
      const o2 = await load({ tradeEquity: async () => ({ code: "UNREACH", curve: [] }), tradePerformance: async () => ({ code: "UNREACH" }), tradeEvents: okApi.tradeEvents });
      const o3 = await load({ tradeEquity: async () => { throw new Error("boom"); }, tradePerformance: async () => { throw new Error("boom"); }, tradeEvents: okApi.tradeEvents });
      ok("trLoadCurve:UNREACH 與拋例外都記成 curveErr(curve 清成空的,不留上一份);組合績效同樣記成 perfErr", o2.curveErr === true && o2.curve.curve.length === 0 && o3.curveErr === true && o3.curve.curve.length === 0
        && o2.perf === null && o2.perfErr === true && o3.perf === null && o3.perfErr === true);
      const o5 = await load({ tradeEquity: okApi.tradeEquity, tradePerformance: async () => null, tradeEvents: okApi.tradeEvents });
      ok("trLoadCurve:雲端的 tradePerformance 回 null → 讀不到(perf null、perfErr true);這台電腦的幾態另在 check_shell_ov_perf.js", o5.perf === null && o5.perfErr === true);
      { const keep = async (prev, tradeEquity) => { const b = bag("cloud", {}); b.ov.curve = prev; b.api = { ...okApi, tradeEquity }; ctx.TR = b; await vm.runInContext("TR = this.TR; trLoadCurve()", ctx); return "unrealized" in b.ov.curve ? b.ov.curve.unrealized : "沒有"; }, thr = async () => { throw new Error("x"); }, un = async () => ({ code: "UNREACH", curve: [] });
        const got = []; for (const f of [thr, un]) for (const prev of [{ curve: [], unrealized: 5 }, { curve: [], unrealized: null }, { curve: [] }, null]) got.push(await keep(prev, f));
        ok("未實現:重抓失敗 → 有這一欄的留成 null(畫「—」,不讓那格消失),本來就沒有的不冒出來", J(got) === J([null, null, "沒有", "沒有", null, null, "沒有", "沒有"]), J(got)); }
      const o4 = await (async () => { const b = bag("cloud", {}); b.api = { tradeEquity: async () => { b.ov.days = 7; return CLOUD; }, tradePerformance: okApi.tradePerformance, tradeEvents: okApi.tradeEvents }; ctx.TR = b; await vm.runInContext("TR = this.TR; trLoadCurve()", ctx); return b.ov; })();
      const o6 = await (async () => { const b = bag("cloud", {}), fresh = { ...b.ov, curve: null, total: null }; b.api = { ...okApi, tradeEquity: async () => { b.ov = fresh; return { ...CLOUD, total: 1 }; } }; ctx.TR = b; await vm.runInContext("TR = this.TR; trLoadCurve()", ctx); return b.ov; })();
      ok("trLoadCurve:等回應的期間換了帳號 → 上一個人的曲線與筆數不寫進新的那一份", o6.curve === null && o6.total === null, J(o6));
      ok("trLoadCurve:等回應的期間切了區間 → 這份不寫進來(curve 仍是 null,由新區間那一趟填)", o4.curve === null && o4.curveErr === false); }
    // 原文:一條畫圖路——總覽三支不看 TR.env(只有資料來源看);曲線一律畫、不再依視角跳過;讀不到那一句與資金異動那一句兩語都在
    ok("總覽的 trPaintOver / trOvStats / trOvCurve 原文裡沒有 TR.env 分支(一條路,TR.env 只決定資料來源)", ["trPaintOver", "trOvStats", "trOvCurve"].every((n) => !/TR\.env\s*[!=]==/.test(cutF(n).replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "")))
      && /out\.appendChild\(trOvStats\(\)\);\n\s*if \(fee\.length\) out\.appendChild\(trHlFeeBox\(fee\)\);[^\n]*\n\s*\/\*[^*]*\*\/\n\s*if \(shows\) \{\n\s*out\.appendChild\(trOvPerf\(\)\);[^\n]*\n\s*out\.appendChild\(trOvCurve\(z\)\);[^\n]*\n\s*out\.appendChild\(trOvMonthly\(\)\);[^\n]*\n\s*out\.appendChild\(trOvFlows\(\)\);[^\n]*\n\s*\}\n\s*out\.appendChild\(trOvEvents\(r, z\)\);/.test(cutF("trPaintOver")) && /TR\.ov\.curveErr,/.test(cutF("trPaintOver")));
    { const po = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8");
      const get = (l, k) => { const m = po(l).match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^\\n]*)"')); return m ? m[1] : null; };
      // spec C-10.1:作廢的七個字串兩語都拿掉(權益畫整段、hover 第三行拿掉);basisNote 留著(那是這台電腦口徑換過,不是資金異動)
      const gone = ["tr.ov.flowNote", "tr.ov.flowTip", "tr.ov.flowWait", "tr.ov.pnlAnom", "tr.ov.vsStart", "tr.ov.vsSeg", "tr.ov.vsBasis"];
      ok("讀不到那一句只講「讀不到」(後半「不代表沒有紀錄」拿掉,spec empty-no-sentences §4 第 8 條);C-10.1 作廢的七個字串兩語都不在、原文也不再引用;basisNote 留著", /讀不到/.test(get("zh", "tr.ov.curveUnreach")) && !/沒有紀錄/.test(get("zh", "tr.ov.curveUnreach")) && /Can’t read/.test(get("en", "tr.ov.curveUnreach"))
        && gone.every((k) => get("zh", k) === null && get("en", k) === null && !src.includes('"' + k + '"')) && !!get("zh", "tr.ov.basisNote")); }
    ok("hover 小卡沒有第三行(相對起點的差額拿掉,C-7.2);多的是回撤那一列與出入金那一列", !/vsSeg|vsBasis|vsStart/.test(cutF("trOvCurve")) && /t\("tr\.ov\.ddRow"/.test(cutF("trOvCurve")) && /trFlHoverLine\(m\.row, multi\)/.test(cutF("trOvCurve")));
    ok("登出:curve 與 curveErr、perf 與 perfErr 一起清", /C\.ov\.curve = null; C\.ov\.ui = \[\]; C\.ov\.uiErr = false; C\.ov\.uiAt = 0; C\.ov\.uiTry = 0; C\.ov\.curveErr = false; C\.ov\.perf = null; C\.ov\.perfErr = false;/.test(src) && /curve: null, curveErr: false, perf: null, perfErr: false,/.test(src));
    { const S = fs.readFileSync(path.join(R, "strings.js"), "utf8");
      const block = (n) => S.split(`  ${n}: {`)[1].split("\n  },")[0], keysOf = (b) => new Set([...b.matchAll(/^\s*"([^"]+)":/gm)].map((m) => m[1]));
      const en = keysOf(block("en")), zh = keysOf(block("zh"));
      const need = [...new Set([...Object.values(ctx.TR_PERF_REASON), ...Object.values(ctx.TR_PERF_VOL_EST), ...Object.values(ctx.TR_FLOW_ERR), ...Object.values(ctx.TR_FLOW_ERR_ADD), ...Object.values(ctx.TR_FLOW_ERR_LOCAL), ctx.TR_FLOW_ERR_FAIL,
        ...Object.values(ctx.TR_FLOW_WHY), ...Object.values(ctx.TR_FLOW_TYPE), ...Object.values(ctx.TR_FLOW_SRC), "tr.fl.mk.jump", "tr.fl.pending", "tr.fl.noEffect", "tr.ov.perf.label", "tr.ov.perf.gating", "tr.ov.perfUnreach", "tr.ov.perfUnreachLocal"])];
      const miss = need.filter((k) => !en.has(k) || !zh.has(k));
      ok("組合績效的 reason 表那幾個 key(map 裡放的、t(\"…\") 掃不到)兩語都在:" + (miss.join() || "無缺"), miss.length === 0);
      // 有沒有這一段看 TR.ov.gate(trLoadCurve 判的那一態);這台電腦與雲端的差只在讀不到那一句、交易次數、「自 MM/DD 起算」(trOvLocal)
      ok("trOvPerf 原文沒有 TR.env 分支(有沒有這一段看 TR.ov.gate)", !/TR\.env/.test(cutF("trOvPerf")) && /if \(TR\.ov\.gate !== "on" \|\| trOvFew\(TR\)\) return frag;/.test(cutF("trOvPerf"))); } }
  /* ── 選擇策略 picker(spec-desktop-strategy-picker,照雲端工作頁 psOpen / psApply;Wei 09-24 採納 §13 三條偏離)──
     純邏輯直接跑;trNames / 表空狀態用 vm 帶假 DOM 跑真的 trAmountTable;接線用原文的字面查。 */
  { const vm = require("vm"), R = path.join(__dirname, "..", "shell", "renderer");
    const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return (src.slice(i - 6, i) === "async " ? "async " : "") + src.slice(i, k + 1); } throw new Error("no " + n); };
    const N = (o) => Object.assign({ hasBacktest: true }, o);
    const L = [N({ name: "b_new", displayName: "Zeta" }), N({ name: "a_old", displayName: "alpha" }), N({ name: "nobt", displayName: "NoBT", hasBacktest: false }), N({ name: "pf", displayName: "Port", portfolio: true }), N({ name: "pf2", displayName: "Port2", portfolio: true })];
    const rows = trPickRows(L, ["a_old", "gone", "pf2"], false), by = Object.fromEntries(rows.map((r) => [r.name, r]));
    ok("候選 = 有回測的 ∪ 表上的:沒回測的不列;已存但清單找不到的列出來(gone,用內部名);順序照 list 序(= 側欄序,0.1.23 不再照顯示名排)、gone 在最底",
      J(rows.map((r) => r.name)) === J(["b_new", "a_old", "pf", "pf2", "gone"]) && by.gone.gone === true && by.gone.display === "gone" && by.a_old.gone === false && !("nobt" in by));
    // 0.1.23(Wei 10-12,用戶提議):列的順序照側欄、名字前帶側欄同款旗標。順序由呼叫端先 sfApplyOrder(stratflags.js 的純函式)再進來;旗標從第六個參數進來
    { const sfSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "stratflags.js"), "utf8"), sctx = {};
      require("vm").runInNewContext(sfSrc.slice(sfSrc.indexOf("function sfApplyOrder("), sfSrc.indexOf("// 存檔與 api 都寬容收")) + "\nthis.apply = sfApplyOrder;", sctx);
      const ordered = sctx.apply(L, ["pf2", "a_old"]), flags = { a_old: 1, pf: 3, b_new: 4, gone: 2, nobt: 2 };
      const rs = trPickRows(ordered, ["a_old", "gone"], false, false, false, flags), byF = Object.fromEntries(rs.map((r) => [r.name, r]));
      ok("順序照 order:order 內的先(pf2、a_old)、其餘照 list 原序(b_new、pf)、gone 最底;trPickRows 自己不排序", J(rs.map((r) => r.name)) === J(["pf2", "a_old", "b_new", "pf", "gone"]) && J(sctx.apply(L, []).map((x) => x.name)) === J(L.map((x) => x.name)), J(rs.map((r) => r.name)));
      ok("旗標對應 flags[內部名]:1–3 帶上、4(六色期殘值)與沒設的 null;gone 的就算表裡有殘鍵也 null;flags 不給 / 形狀錯一律 null",
        byF.a_old.flag === 1 && byF.pf.flag === 3 && byF.b_new.flag === null && byF.pf2.flag === null && byF.gone.flag === null
        && trPickRows(L, [], false).every((r) => r.flag === null) && trPickRows(L, [], false, false, false, [1]).every((r) => r.flag === null), J(byF));
      const cl = { env: "cloud", st: { cloud: { strat_order: ["x"], strat_flags: { x: 2 } } } }, SFm = { order: ["y"], flags: { y: 3 } };
      ok("trPickPrefs:雲端讀 st.cloud 的 strat_order / strat_flags(不看 SF);這台電腦讀 SF;缺的(雲端沒 st、stratflags 還沒載入)→ 空序 / 無旗標",
        J(trPickPrefs(cl, SFm)) === J({ order: ["x"], flags: { x: 2 } }) && J(trPickPrefs({ env: "local" }, SFm)) === J({ order: ["y"], flags: { y: 3 } })
        && J(trPickPrefs({ env: "cloud", st: null }, SFm)) === J({ order: [], flags: {} }) && J(trPickPrefs({ env: "local" }, null)) === J({ order: [], flags: {} })
        && J(trPickPrefs({ env: "cloud", st: { cloud: { strat_order: "a", strat_flags: [1] } } }, null)) === J({ order: [], flags: {} }));
      ok("接線:psOpen 先 trPickPrefs(S, SF)、list 過 sfApplyOrder(沒載入就原序)再進 trPickRows,旗標當第六個參數",
        /prefs = trPickPrefs\(S, typeof SF !== "undefined" \? SF : null\);\n[^\n]*\n\s*const rows = mg \? trPickRows\(typeof sfApplyOrder === "function" \? sfApplyOrder\(S\.list, prefs\.order\) : S\.list, names, true, false, false, prefs\.flags\)\n\s*: psAmountRows\(S, names, prefs\);/.test(src)
        // 配置用途的列另放 psAmountRows(框開著時 psLive 重算同一份):旗標第六、stale 第九、自動重跑回測(trAutoFor)第十
        && /return trPickRows\(typeof sfApplyOrder === "function" \? sfApplyOrder\(S\.list, prefs\.order\) : S\.list, names, [^\n]*trTwBroker\(trPoVenue\(\)\), prefs\.flags, trTwdVenueLock\(trPoVenue\(\)\), trTwStockSelf\(trPoVenue\(\)\), trStaleBacktest\(trReport\(\)\), trAutoFor\(S, Date\.now\(\)\)\);/.test(cutF("psAmountRows")));
      const tcss = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      ok("CSS:.ps-flag 同側欄色條 2×16 pill、每列都佔位;只有 .ps-row[data-flag] 的上色,色走 app.css 的 [data-flag] → --flag(不另寫色)",
        /\.ps-flag \{ flex: none; width: 2px; height: 16px; border-radius: var\(--radius-pill\); \}/.test(tcss) && /\.ps-row\[data-flag\] \.ps-flag \{ background: var\(--flag\); \}/.test(tcss)
        && !/ps-flag[^\n]*#[0-9a-f]{3,6}\b/i.test(tcss) && !/\.ps-(row|flag)[^\n]*--color-flag/.test(tcss)); }
    ok("checked = 在表裡(不看金額);Type C 不在表裡且機器不支援 = locked、已在表裡的 Type C 不鎖;機器支援(can_trade_portfolio)就都不鎖",
      by.a_old.checked && by.gone.checked && by.pf2.checked && !by.b_new.checked && by.pf.locked && !by.pf2.locked && !by.a_old.locked
      && trPickRows(L, ["a_old"], true).every((r) => !r.locked) && trPickRows([], [], false).length === 0);
    // e2e 0.1.8 #91:模擬交易(USDT 帳戶)擋台幣計價的標的;真實交易所(群益…)不受影響
    { const T = [N({ name: "txf", displayName: "台指期", symbol: "TXF", twd: true }), N({ name: "tsmc", displayName: "台積電", twd: true }), N({ name: "tw5", displayName: "台股組合", portfolio: true, twd: true }), N({ name: "btc", displayName: "BTC" })];
      const p = Object.fromEntries(trPickRows(T, ["tsmc"], true, true).map((r) => [r.name, r])), real = trPickRows(T, ["tsmc"], true, false);
      ok("模擬交易:台股(台幣計價、非台指期)不在表裡 → 鎖住、原因 twd;已在表裡的存量不鎖(才取消得掉)、原因 twdKeep;台指期照機器支援(lib/order_paper 口數成交)不鎖;加密的不受影響", !p.txf.locked && p.txf.note === null && !p.txf.checked && !p.tsmc.locked && p.tsmc.note === "twdKeep" && p.tsmc.checked && !p.btc.locked && p.btc.note === null, J(p));
      ok("同時是 Type C(機器不支援)與台幣計價:只出台幣那一條;不是模擬交易(群益等真實 venue)一律不擋", trPickRows(T, [], false, true).find((r) => r.name === "tw5").note === "twd" && trPickRows(T, [], false, false).find((r) => r.name === "tw5").note === "typeC"
        && real.every((r) => !r.locked && r.note === null) && trPickRows(T, [], true).every((r) => !r.locked), J(real));
      ok("台幣計價的判別:TXF / MXF / TMF、台股代號(2330、00878、00631L、2330.TW);加密與美股代號不算;組合看 UNIVERSE", ["TXF", "mxf", "TMF", "2330", "00878", "00631L", "2330.TW", "6488.TWO"].every((s) => trIsTwd(s)) && ["BTCUSDT", "1000PEPEUSDT", "AAPL", "ETH", "", null, 2330, "TXFF", "123", "1234567"].every((s) => !trIsTwd(s))
        && trIsTwd([null, "BTCUSDT", "2317"]) && !trIsTwd(["BTCUSDT", "ETHUSDT"]) && J(trUniverse("X = 1\nUNIVERSE = ['2330', \"2317\",\n  '2454']\n")) === J(["2330", "2317", "2454"]) && trUniverse("UNIVERSE = load()\n").length === 0 && trUniverse(null).length === 0);
      ok("接線:框看的是連接的對象(模擬交易)、不是視角;金額表的存量列講原因、加金額被擋(可以減、可以移出);機器端 order_paper 的口數支援沒有動",
        /const cloud = S\.env === \"cloud\", names = mg \? mgMembers\(\) : trNames\(\), prefs = [^\n]*\n[^\n]*\n[^\n]*\n\s*: psAmountRows\(S, names, prefs\);/.test(src)
        && /return trPickRows\([^\n]*, names, \(trReport\(\) \|\| \{\}\)\.can_trade_portfolio === true, trPoVenue\(\) === PAPER && !trPaperTwOk\(\), trTwBroker\(trPoVenue\(\)\), prefs\.flags, trTwdVenueLock\(trPoVenue\(\)\), trTwStockSelf\(trPoVenue\(\)\), trStaleBacktest\(trReport\(\)\), trAutoFor\(S, Date\.now\(\)\)\);/.test(src) && /const twdRow = trPaperTw\(n\);/.test(src) && /function trPaperTw\(n\) \{ const x = TR\.list\.find\(\(y\) => y\.name === n\); return trPoVenue\(\) === PAPER && !!x && x\.twd === true && !trTxfSpec\(x\.symbol\) && !trPaperTwOk\(\); \}/.test(src)
        && /\(twdRow && parse\(inp\.value\) > \(stored\[n\] \|\| 0\) \? "twd" : null\)/.test(src) && /whole lots|WHOLE LOTS/.test(fs.readFileSync(path.join(__dirname, "..", "lib", "order_paper.py"), "utf8"))); }
    // 0.1.18 Bug 2:統一期貨只下台指期——標的不是 TXF / MXF / TMF 的在 picker 就鎖(runtime _cmd_amounts 存的時候也擋 NOT_TXF)
    { const T = [N({ name: "txf", displayName: "台指期", symbol: "TXF" }), N({ name: "mxf", displayName: "小台", symbol: "mxf" }), N({ name: "btc", displayName: "BTC", symbol: "BTCUSDT" }), N({ name: "tsmc", displayName: "台積電", symbol: "2330" }), N({ name: "pf", displayName: "組合", portfolio: true }), N({ name: "r1", displayName: "R1", symbol: "TXFR1" })];
      const p = Object.fromEntries(trPickRows(T, ["btc"], true, false, true).map((r) => [r.name, r])), other = trPickRows(T, ["btc"], true, false, false);
      // 跟 runtime NOT_TXF 同一條(稽核 audit-post-connect-b):標的看得出來而且不是 TXF／MXF／TMF 才鎖;看不出來(組合沒有單一標的)不判;TXFR1 不去 R1 → 鎖
      ok("統一:TXF / MXF 不鎖;BTCUSDT、台股、TXFR1、投資組合不在表裡 → 鎖住、原因 txf;已在表裡的 BTCUSDT 存量不鎖、原因 txfKeep;別的 venue 一律不鎖",
        !p.txf.locked && p.txf.note === null && !p.mxf.locked && p.btc.locked === false && p.btc.note === "txfKeep" && p.btc.checked && p.tsmc.locked && p.tsmc.note === "txf" && p.pf.locked && p.pf.note === "txf" && p.r1.locked && p.r1.note === "txf"
        && other.every((r) => !r.locked && r.note === null), J(p));
      // 稽核:runtime 擋「路由到統一的 Type C」存任何金額,出路只有取消勾選——已勾的投資組合(及任何已勾的列)一定能取消勾選,只是不能新勾
      { const TC = [N({ name: "pf", displayName: "組合", portfolio: true }), N({ name: "pf2", displayName: "組合2", portfolio: true }), N({ name: "btc", displayName: "BTC", symbol: "BTCUSDT" }), N({ name: "tsmc", displayName: "台積電", symbol: "2330", twd: true })];
        const combos = [[true, false, true], [false, false, true], [false, true, false], [true, true, true], [false, false, false]];
        const all = combos.flatMap(([can, paper, txfOnly]) => trPickRows(TC, ["pf", "btc", "tsmc"], can, paper, txfOnly));
        const q = Object.fromEntries(trPickRows(TC, ["pf"], false, false, true).map((r) => [r.name, r]));
        ok("統一:已勾的投資組合不鎖(能取消勾選)、標 txfKeep;沒勾的投資組合鎖住不能新勾;各種組合下,已勾的列一律不鎖",
          q.pf.checked && !q.pf.locked && q.pf.note === "txfKeep" && q.pf2.locked && !q.pf2.checked && all.filter((r) => r.checked).every((r) => !r.locked), J(q)); }
      ok("接線:第五個參數 = 連接的是台灣期貨券商(統一或群益,trTwBroker);psRow 畫 tr.pick.txf / txfKeep", /trPoVenue\(\) === PAPER && !trPaperTwOk\(\), trTwBroker\(trPoVenue\(\)\), prefs\.flags, trTwdVenueLock\(trPoVenue\(\)\), trTwStockSelf\(trPoVenue\(\)\), trStaleBacktest\(trReport\(\)\), trAutoFor\(S, Date\.now\(\)\)\);/.test(src)
        && /else if \(r\.note === "txf" \|\| r\.note === "txfKeep"\) note = nm\.appendChild\(trEl\("span", "ps-note", t\(r\.note === "txf" \? "tr\.pick\.txf" : "tr\.pick\.txfKeep", \{ venue: trTwVenueName\(trPoVenue\(\)\) \}\)\)\);/.test(src)); }
    const stored = { a: 100, z: 0, gone: 50 };
    // 0.1.26(Wei):picker 的勾選是草稿,儲存才寫——草稿跟已存的差 = 新勾的 + 被取消勾選的(金額 0 也算)
    { const d = trPickDiff(new Set(["a", "new1"]), stored);
      ok("草稿差異:勾新的 → added;取消勾選 → removed,$0 跟有錢的都算", J(d.added) === J(["new1"]) && J(d.removed) === J(["z", "gone"]) && trPickDirty(new Set(["a", "new1"]), stored)); }
    ok("沒有差異 = 不 dirty:全勾著、picked null、stored 讀不到", !trPickDirty(new Set(["a", "z", "gone"]), stored) && !trPickDirty(null, stored) && !trPickDirty(new Set(), null) && J(trPickDiff(null, stored)) === J({ added: [], removed: [] }));
    ok("只取消一支 $0 的也算 dirty(以前會立刻送出、不出儲存列)", trPickDirty(new Set(["a", "gone"]), stored) && J(trPickDiff(new Set(["a", "gone"]), stored).removed) === J(["z"]));
    // 稽核 S1:雲端 stored 裡 api 清單暫時讀不到的(H0 $0、H9 有錢)框裡沒列、用戶沒看到:不算移出
    { const hs = { a: 100, H0: 0, H9: 900 }, list = ["a", "b"], keep = trPickKeep("cloud", new Set(["a", "b"]), hs, list);
      ok("S1 keep(雲端)= 清單找不到的存量 [H0, H9];這台電腦沒有 keep", J(keep) === J(["H0", "H9"]) && trPickKeep("local", new Set(["a", "b"]), hs, list).length === 0);
      ok("S1 勾 a+b:H0、H9 不算移出,只有 b 是新勾的", J(trPickDiff(new Set(["a", "b"]), hs, keep)) === J({ added: ["b"], removed: [] }));
      const keepB = trPickKeep("cloud", new Set(["b"]), hs, list);
      ok("S1 只勾 b:移出的只有清單上被取消勾選的 a,H0、H9 不算", J(trPickDiff(new Set(["b"]), hs, keepB).removed) === J(["a"])); }
    ok("trSetEq:順序無關、少一個 / 多一個都不等", trSetEq(new Set(["a", "b"]), ["b", "a"]) && !trSetEq(new Set(["a"]), ["a", "b"]) && !trSetEq(new Set(["a", "b"]), ["a"]) && trSetEq(new Set(), []));
    // trNames:已存的 ∪ 勾的,不看 hasBacktest;雲端把清單找不到的濾掉(trHidden 那條路),這台電腦照列
    const node = (tag) => ({ tag, id: "", className: "", kids: [], text: "", dataset: {}, attrs: {}, hidden: false, disabled: false, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); },
      setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {}, get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
    const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
    const ctx = vm.createContext({ document: { createElement: node, createElementNS: (_ns, tag) => node(tag), createDocumentFragment: () => node("#frag") }, Date, Math, JSON, Array, Object, Number, String, Set, isFinite, console, $: () => null, t: (k) => k, LANG: "zh", envHeadState: () => "running", trKeyBad: () => false });
    const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此"));
    vm.runInContext(pure.replace(/^const /gm, "var ") + "\nvar trTipSeq = 0;\n" + ["trOwnerKey", "trEl", "trSec", "trTipLabel", "poHelpGroup", "poCfgSec", "trReport", "trContracts", "trStored", "trBase", "trPoCol", "trPoHolds", "trBaseMoved", "trAcctColHere", "trColHere", "trSentHere", "trNotAppliedHere", "trNamesOf", "trNames", "trListNames", "trDisplay", "trPickOff", "trPickBtn", "trStratName", "trTwNamesWant", "trTwName", "trTwNameEl", "trTxfWant", "trRowTxf", "trRowTxfNew", "trCtPend", "trCtStored", "trCt", "trCtGate", "trCtDirty", "trCtRollTag", "trRowMoneyStored", "trCtPayload", "trRowIsLot", "trRowMoney", "trLotsFmt", "trLotsTgtFmt", "trQuoteMap", "trNoSignalYet", "trZoneOf", "trUnknownWhyKey", "trUnknownWhy", "trZoneLabel", "trZoneUnit", "trFxView", "trTwBroker", "trZoneSum", "trPaintSegs", "trOrderAmounts", "trWillOrder", "trNoAutoRow", "trNoneBound", "trRouteOf", "trTradesRow", "trNotTradedBy", "trPaintPosCell", "trAmountTable", "trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity", "trPaperTwOk", "trPaperTw", "trStratHeld", "trGoStartKey", "trCfgGoKey", "trWholeReport", "trWholeSt", "trCfgCxDraft", "trTradableFunded", "trPaperCapOf", "trPaperAvailEl", "cxMonoNums"].map(cutF).join("\n"), ctx);
    const bag = (env, o) => ({ env, list: L, listLoaded: true, picked: null, sent: null, save: null, edits: {}, bad: {}, st: { alive: true, report: { config: { amounts: { a_old: 100, gone: 50, z0: 0 } } } }, ...o });
    const names = (b) => { ctx.TR = b; return vm.runInContext("TR = this.TR; trNames()", ctx); };
    ok("trNames(這台電腦):picked null = 已存的 key(含清單找不到的 gone,不含只回測過的 b_new);勾了就是勾的那一份", J(names(bag("local"))) === J(["a_old", "gone", "z0"])
      && J(names(bag("local", { picked: new Set(["a_old", "b_new"]) }))) === J(["a_old", "b_new"]) && J(names(bag("local", { picked: new Set() }))) === J([]));
    ok("trNames(雲端):清單找不到的不列(走 trHidden 原樣帶著),勾了同樣過濾", J(names(bag("cloud"))) === J(["a_old"]) && J(names(bag("cloud", { picked: new Set(["a_old", "b_new", "gone"]) }))) === J(["a_old", "b_new"]));
    // 表空狀態兩句(§13-1)+ 儲存列:全部取消勾選(staged 移除有錢的)表空但儲存列照畫;連候選都沒有才叫人去聊天
    const paint = (b) => { ctx.TR = b; const f = vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), {})", ctx), all = flat(f);
      const st = all.find((n) => n.className === "pf-state"), bar = all.find((n) => n.className === "pf-savebar"), pick = all.find((n) => n.className === "pf-act");
      return { state: st ? st.textContent : null, bar: bar ? !bar.hidden : null, barTxt: bar ? bar.textContent : "", pick: pick ? { txt: pick.textContent, off: pick.disabled, id: pick.id } : null }; };
    const p1 = paint(bag("local", { picked: new Set() }));
    ok("全部取消勾選:表空、寫「還沒有選策略」那句、儲存列照畫(有錢的 staged 移除要送得出去)、「選擇策略」鈕照在", p1.state === "tr.pick.noneChosen" && p1.bar === true && !/tr\.unsaved/.test(p1.barTxt) && p1.pick && p1.pick.txt === "tr.pick" && !p1.pick.off && p1.pick.id === "tr-pick");
    const p2 = paint(bag("local", { list: [], st: { alive: true, report: { config: { amounts: {} } } } })), p3 = paint(bag("cloud", { list: [], st: { alive: true, report: { config: { amounts: {} } } } }));
    ok("連候選都沒有:這台電腦講 tr.noStrategies、雲端講 side.cloud.emptyCut1,儲存列不出(沒有 dirty)", p2.state === "tr.noStrategies" && p2.bar === false && p3.state === "side.cloud.emptyCut1" && p3.bar === false);
    const p4 = paint(bag("local", { st: { alive: true, report: { config: { amounts: {} } } } }));
    ok("有回測過的策略、一支都沒勾(picked null、stored 空):表空寫「還沒有選策略」,不是叫人去聊天", p4.state === "tr.pick.noneChosen" && p4.bar === false);
    const off = (o) => paint(bag(o.env || "local", { st: { alive: true, report: { config: { amounts: {} } } }, ...o })).pick.off;   // 表空那條路就夠看鈕
    ok("「選擇策略」停用:儲存中、雲端存好等回報(sent)、清單沒載入、讀不到設定、雲端讀不到新狀態;正常時可按",
      off({ save: "saving" }) && off({ env: "cloud", save: "sent", sent: {} }) && off({ listLoaded: false }) && off({ st: { alive: true, report: { config: null } } })
      && off({ env: "cloud", st: { alive: false, report: { config: { amounts: {} } } } }) && !off({}) && !off({ env: "cloud" }));
    // 接線(原文字面)
    const apply = cutF("psApply"), tbl = cutF("trAmountTable"), save = cutF("trCfOpen");
    ok("psApply(0.1.26 草稿):跟已存的一樣就不記 picked;不送任何指令、不點呼吸點、不開確認框;讀不到設定不記草稿",
      /S\.picked = trSetEq\(sel, trNamesOf\(null\)\) \? null : sel;/.test(apply) && !/tradeSend|trSend\(|envJustMark|confirmBox|trPollSoon|await/.test(apply)
      && /if \(trStored\(\) !== null && !trCfgUnread\(trReport\(\)\)\) \{/.test(apply) && !/^async /.test(apply));
    ok("dirty 含草稿差異(儲存列 + 等回報那句 + 表空不上霧,三處都帶 keep);還原與儲存成功清掉 picked;雲端報告對上時拿送出的那一份比(timeout 也放掉);換帳號清",
      /const dirty = trDirty\(names, stored, TR\.edits\) \|\| anyBad\(\) \|\| trPickDirty\(TR\.picked, stored, hidden\) \|\| trCtDirty\(names\) \|\| !!trLotsOk\(TR, TR\.edits, TR\.edits\);/.test(tbl) && /\|\| trPickDirty\(TR\.picked, base, trPickKeep\(TR\.env, TR\.picked, base, trListNames\(\)\)\) : false;/.test(cutF("trAmountsEdited"))
      && /!names\.length && !trPickDirty\(TR\.picked, stored, trPickKeep\(TR\.env, TR\.picked, stored, trListNames\(\)\)\)/.test(cutF("poPaintCfg"))
      && /TR\.edits = \{\}; TR\.bad = \{\}; TR\.raw = \{\}; TR\.picked = null;/.test(tbl) && /S\.save = "saved"; if \(!typed\) clearDrafts\(true\);/.test(save) && /if \(!sp\) \{ S\.edits = \{\}; S\.raw = \{\}; S\.ct\.edits = \{\}; if \(all\) S\.picked = null; return; \}/.test(save)
      && /const sent = C\.sent; C\.sent = null;[^\n]*if \(!trPickDirty\(C\.picked, sent, trPickKeep\("cloud", C\.picked, sent, .*?\)\)\) C\.picked = null; \}/.test(cutF("trSentCheck"))
      && /C\.reqFor = \{\}; C\.sig\.cfg = null; C\.picked = null;/.test(cutF("trCloudOwnerCheck")) && !/trPickStaged|trPickApply/.test(src));
    ok("儲存走 trSendAmounts(env, …, trListNames()):雲端只把清單找不到的帶著;確認框移出的列沿用 trRemoved(列上標 tr.cfTagRemove)", /sending = inp \? sendingNow\(\) : trSendAmounts\(S\.env, names\.filter\(\(n\) => blankNew\.indexOf\(n\) < 0\), stored, TR\.edits, trListNames\(\)\); removed = trRemoved\(stored, sending\);/.test(save)
      && /\n  stratRows = removed\.concat\(/.test(save) && /t\("tr\.cfTagRemove"\)/.test(save) && !/tr\.saveRemoved/.test(save) && !/loaded/.test(cutF("trSendAmounts")));
    ok("picker 的殼:框在 index.html(cx 之後、del 之前)、切視角守門含 ps-scrim、開框 inert、Esc / Tab 在 trade.js 自己接(app.js 不動)、關框焦點回開框那顆鈕",
      (() => { const html = fs.readFileSync(path.join(R, "index.html"), "utf8"), i = html.indexOf('id="cx-scrim"'), j = html.indexOf('id="ps-scrim"'), k = html.indexOf('id="del-scrim"');
        return i > 0 && j > i && k > j && /role="dialog" aria-modal="true" aria-labelledby="ps-title" hidden/.test(html) && /data-i18n="tr\.pick\.title"/.test(html) && !/tr\.pick\.hint/.test(html) && /id="ps-ok" data-i18n="tr\.pick\.ok"/.test(html); })()
      && /\$\("ps-scrim"\)\.hidden && \$\("lb-scrim"\)\.hidden/.test(cutF("envCanSwitch")) && /\$\("view-ws"\)\.inert = true;/.test(cutF("psOpen")) && /\$\("view-ws"\)\.inert = false;/.test(cutF("psClose"))
      && /e\.key !== "Escape" \|\| e\.isComposing \|\| e\.keyCode === 229 \|\| e\.defaultPrevented \|\| \$\("ps-scrim"\)\.hidden\) return;/.test(cutF("psWire")) && /querySelectorAll\("button, input"\)/.test(cutF("psTrap"))
      && /if \(o && o\.isConnected && !o\.disabled\) o\.focus\(\); else if \(!\(fromWhy && mgWhyFocus\(\)\)\) psRefocus\(\);/.test(cutF("psClose")) && /const first = list\.querySelector\("\.ps-cb:not\(:disabled\)"\);/.test(cutF("psOpen")));
    ok("列:整列 label、真 disabled 的 checkbox、gone 用 tr.pick.gone、Type C 註記依視角(tr.typeC / tr.cloud.typeC);空清單 tr.pick.empty",
      /trEl\("label", "ps-row" \+ \(r\.locked \? " is-locked" : ""\)\)/.test(cutF("psRow")) && /cb\.disabled = r\.locked;/.test(cutF("psRow")) && /if \(r\.gone\) nm\.appendChild\(trEl\("span", "ps-gone", t\("tr\.pick\.gone"\)\)\);/.test(cutF("psRow"))
      && /cloud \? t\("tr\.typeCHost"\) : t\("tr\.typeC"\)/.test(cutF("psRow")) && /trEl\("p", "ps-next", t\("tr\.pick\.empty"\) \+ " "\)/.test(cutF("psOpen")));
    ok("order-copy #12 清單底下:有被鎖的投資組合策略就出一行 ps-next + 更新鈕(本機 minv.btn → 設定 › 一般、焦點檢查更新;雲端 up.cloud.go → upCloudUpdate(含確認),不經雲端 agent);只出一行",
      /if \(rows\.some\(\(r\) => r\.note === "typeC"\)\) \{/.test(cutF("psOpen")) && /cloud \? t\("tr\.typeCNextHost"\) : t\("tr\.typeCNext"\)/.test(cutF("psOpen"))
      && /cloud \? t\("up\.cloud\.go"\) : t\("minv\.btn"\)/.test(cutF("psOpen")) && /const o = psOpener; if \(cloud\) upCloudUpdate\(o, \{ ring: b, before: psClose \}\); else \{ psClose\(\); setOpen\(\)\.then\(\(\) => \{ setCat\("display"\); const u = \$\("set-up-btn"\); if \(u && !u\.hidden\) u\.focus\(\); \}\); \}/.test(cutF("psOpen")));
    { const css = fs.readFileSync(path.join(R, "trade.css"), "utf8"), tok = fs.readFileSync(path.join(R, "tokens.css"), "utf8");
      ok("CSS:.ps-gone 用 --ink-2 不用紅(§13-2);.pf-act:disabled 灰階不用 opacity;checkbox 勾選 = 墨色(--control-fill / --control-fill-text,不用橘)、勾號只引 tokens.css 的變數、trade.css 不寫 hex;modal 440",
        /\.ps-gone \{[^}]*color: var\(--ink-2\)/.test(css) && !/\.ps-gone \{[^}]*--color-red/.test(css) && /\.pf-act:disabled \{ color: var\(--ink-disabled\); border-color: var\(--border-hairline\); cursor: not-allowed; \}/.test(css)
        && /\.ps-cb:checked \{ background-color: var\(--control-fill\); border-color: var\(--control-fill\); \}/.test(css) && /\.ps-cb:checked::after \{[^}]*background: var\(--control-fill-text\);[^}]*mask: var\(--check-indicator\)/.test(css) && /\.ps-cb:disabled:checked::after \{ content: none; \}/.test(css) && !/\.ps-cb[^{]*\{[^}]*--color-primary/.test(css) && /\.ps-cb:disabled:checked \{[^}]*var\(--check-indicator-disabled\)/.test(css) && !/#[0-9a-f]{3,6}\b/i.test(css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/#[a-z][\w-]*/g, ""))
        && /--check-indicator: url\(/.test(tok) && (tok.match(/--check-indicator-disabled: url\(/g) || []).length === 2 && /\.ps-modal \{ width: min\(440px, 92vw\); \}/.test(css) && /\.ps-row \{[^}]*min-height: 44px/.test(css)); }
    { const S = fs.readFileSync(path.join(R, "strings.js"), "utf8"), block = (n) => S.split(`  ${n}: {`)[1].split("\n  },")[0];
      const vals = (b) => Object.fromEntries([...b.matchAll(/^\s*("(?:[^"\\]|\\.)*"): ("(?:[^"\\]|\\.)*"),?$/gm)].map((m) => [JSON.parse(m[1]), JSON.parse(m[2])]));
      const en = vals(block("en")), zh = vals(block("zh")), keys = ["tr.pick", "tr.pick.title", "tr.pick.hint", "tr.pick.ok", "tr.pick.empty", "tr.pick.gone", "tr.pick.noneChosen"];
      // 0.1.24(設計稽核必改 4,同網頁):兩種模式的標題都是「選擇策略」、提示句拿掉(優化是試算,不會進金額表)
      ok("i18n:tr.pick.* 兩語都在;標題 = 「選擇策略」(同鈕名);提示句退場;gone 的 en 講 this computer;noneChosen 只講狀態、不點名旁邊那顆鈕(spec empty-no-sentences §4 第 13 條)",
        keys.filter((k) => k !== "tr.pick.hint").every((k) => en[k] && zh[k]) && !zh["tr.pick.hint"] && !en["tr.pick.hint"] && zh["tr.pick.title"] === zh["tr.pick"] && en["tr.pick.title"] === en["tr.pick"]
        && /this computer/.test(en["tr.pick.gone"]) && !/server/.test(en["tr.pick.gone"])
        && zh["tr.pick.noneChosen"] === "還沒有選策略。" && en["tr.pick.noneChosen"] === "No strategies picked yet." && zh["tr.pick.ok"] === "確定" && en["tr.pick.ok"] === "Done"); } }
  /* ── 0.1.12 市場檢查出貨前整個拿掉:框、金額表、被拒那一句都不看市場;舊開發版機器的報告就算還帶 market_gate 也不理 ── */
  { const vm = require("vm");
    const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
    const N = (o) => Object.assign({ hasBacktest: true }, o);
    const L = ["btc_bn", "xau_bn", "tw2330", "txf", "spy", "old_btc", "btc_spy"].map((n) => N({ name: n, displayName: n.toUpperCase() }))
      .concat([N({ name: "pf_us", displayName: "PF_US", portfolio: true, twd: true }), N({ name: "tw_old", displayName: "TW_OLD", twd: true })]);
    // 0.1.12 開發版報告的形狀(機器判好的原因 + 停單):這一版的外殼一律不讀
    const STALE = { market_gate: { data_venues: ["binance"], verdicts: { spy: { market: "us_stock", reasons: { okx: "us", paper: "us" } }, xau_bn: { market: "crypto_perp:binance", reasons: { okx: "src" } },
      tw2330: { market: "tw_stock", reasons: { okx: "twStock", paper: "twStock" } }, old_btc: { market: null, reasons: { okx: "legacyMoved" } } }, holds: { xau_bn: { venue: "okx", reason: "src" } } } };
    const by = (rows) => Object.fromEntries(rows.map((r) => [r.name, r]));
    { const p = by(trPickRows(L, ["xau_bn", "old_btc"], false, false, () => ({ reason: "us", market: "us_stock" })));
      ok("框:不看市場——美股、台股、來源不同、舊回測都不鎖、沒有原因;只剩 Type C(機器不支援)會鎖(多傳的參數不理)",
        ["btc_bn", "xau_bn", "tw2330", "spy", "old_btc", "btc_spy", "tw_old"].every((n) => !p[n].locked && p[n].note === null) && p.pf_us.locked && p.pf_us.note === "typeC"
        && Object.values(p).every((r) => !("reason" in r) && !("market" in r)), J(p)); }
    { const p = by(trPickRows(L, [], false, true));
      ok("框(模擬交易):台幣計價照代號形狀鎖(tr.pick.twd),美股照收", p.tw_old.note === "twd" && p.tw_old.locked && p.pf_us.note === "twd" && !p.spy.locked && p.spy.note === null, J(p)); }
    ok("拒絕代碼:CODE: 「名」 → { code, name };ValueError 前綴可有可無;認不得 / 名字不合格 = null;trRejectText 去掉例外名與代碼",
      ((x) => x.code === "TYPE_B" && x.name === "grid" && J(x.names) === J(["grid"]))(trRejectCode("ValueError: TYPE_B: 「grid」沒有合法的 INTERVAL(Type B)")) && ((x) => x.code === "SOME_CODE" && x.name === "spy")(trRejectCode("SOME_CODE: 「spy」x"))
      // 一次點名好幾支(NEEDS_ROUTING):全部收進 names;MARKET_VENUE 反方向帶市場與「加密貨幣交易所」
      && J(trRejectCode("RuntimeError: NEEDS_ROUTING: 「a」、「b」、「c」 還沒有對應的交易所").names) === J(["a", "b", "c"])
      && ((x) => x.market === "台股" && x.crypto === true)(trRejectCode("ValueError: MARKET_VENUE: 「tw」是台股策略,binance 是加密貨幣交易所、下不了"))
      && trRejectCode("ValueError: amounts must be numbers") === null && trRejectCode("SOME_CODE: 「a b」x") === null && trRejectText("ValueError: SOME_CODE: 「x」y") === "「x」y" && trRejectText("ValueError: bad strategy name") === "bad strategy name");
    // 0.1.29 埋點:啟動還沒生效時按暫停、框打開就記(同網頁 GA4 trade_stop_while_starting);一般暫停不記
    ok("trAskStop:啟動待生效才送 feature_used trade_stop_start", /function trAskStop\(opener, acct, deaf = trDeaf\(trWholeSt\(TR\)\)\) \{\n  const r = trReport\(\) \|\| \{\}[^\n]*;\n  if \(acct\) \{[\s\S]*?\n    return;\n  \}\n  if \(trStartPending\(TR\.pending\)\) trackFeature\("trade_stop_start"\);/.test(src) && /if \(starting\) trackFeature\("trade_stop_start"\);/.test(src) && (src.match(/"trade_stop_start"/g) || []).length === 2);
    { const sctx = vm.createContext({ LANG: "zh", TR: { list: L, env: "local" }, t: (k, o) => k + (o ? " " + JSON.stringify(o) : ""), String, JSON, Object, Array, trKindOf, trErrorKind, trRejectCode, trRejectText });
      vm.runInContext(["trDisplay", "trTwVenueName", "trRejectSentence", "trSendError"].map(cutF).join("\n"), sctx);
      ok("trTwVenueName:永豐寫永豐、群益寫群益、統一寫統一(永豐不落到統一)", vm.runInContext('trTwVenueName("sinopac")', sctx) === "sp.venue" && vm.runInContext('trTwVenueName("capital")', sctx) === "cap.venue" && vm.runInContext('trTwVenueName("president")', sctx) === "pres.venue");
      const se = (err, kind, env) => vm.runInContext("trSendError(" + JSON.stringify({ ok: false, error: err }) + ", " + JSON.stringify(kind) + ", " + JSON.stringify(env) + ")", sctx);
      for (const env of ["local", "cloud"]) {
        const b = se("ValueError: TYPE_B: 「grid」沒有合法的 INTERVAL(Type B)", "save", env), u = se("ValueError: MARKET_US: 「spy」用到美股資料", "save", env);
        const x = se("ValueError: NOT_TXF: 「grid」的標的是 BTCUSDT,統一期貨只能下台指期(TXF／MXF／TMF)", "save", env);
        const xs = se("ValueError: NOT_TXF: 「grid」的標的是 BTCUSDT,永豐期貨只能下台指期(TXF／MXF／TMF)", "save", env);
        ok(`被拒(${env}):NOT_TXF 原句是永豐 → 交易所名寫永豐(sp.venue),不落成統一`, xs === 'tr.notTxf.rejected {"name":"grid","more":"","venue":"sp.venue"}', xs);
        const xr = se("ValueError: READ_ONLY_VENUE: 「grid」不能用富邦期貨下單,富邦期貨現在只能看帳戶——請取消勾選後再儲存", "save", env);
        ok(`被拒(${env}):只能看的富邦 → fb.readOnly.rejected 帶顯示名`, xr === 'fb.readOnly.rejected {"name":"grid","more":""}', xr);
        const mv = se("ValueError: MARKET_VENUE: 「grid」的標的是 BTCUSDT,群益期貨只能下台指期(TXF／MXF／TMF)——請取消勾選後再儲存", "save", env);
        const gen = env === "cloud" ? "tr.cloud.cmdRejected" : "tr.cmdRejected";
        for (const [zh, code, want] of [["統一期貨", "NOT_TXF", "pres.venue"], ["永豐期貨", "NOT_TXF", "sp.venue"], ["富邦期貨", "NOT_TXF", "fb.venue"], ["群益期貨", "MARKET_VENUE", null]]) {
          const got = [`「grid」的標的是 BTCUSDT,${zh}只能下台指期(TXF／MXF／TMF)`, `「grid」是投資組合(Type C)策略,${zh}只能下台指期(TXF／MXF／TMF)單一合約`].map((b) => se(`ValueError: ${code}: ${b}——請取消勾選後再儲存`, "save", env));
          ok(`被拒(${env}):${zh}只能下台指期 → 句子寫的是${zh}`, got.every((g) => (want ? g === `tr.notTxf.rejected {"name":"grid","more":"","venue":"${want}"}` : /^tr\.marketVenue\.rejected .*"capital":"cap\.venue"/.test(g))), got);
        }
        ok(`被拒(${env}):TYPE_B → tr.typeB.rejected;NOT_TXF → tr.notTxf.rejected 帶顯示名與交易所名(pres.venue,不寫死);MARKET_VENUE → tr.marketVenue.rejected 帶統一／群益在地名;其他代碼走一般那句、去掉例外名與代碼`,
          b === 'tr.typeB.rejected {"name":"grid","more":""}' && x === 'tr.notTxf.rejected {"name":"grid","more":"","venue":"pres.venue"}'
          && mv === 'tr.marketVenue.rejected {"name":"grid","more":"","president":"pres.venue","capital":"cap.venue"}' && u === gen + ' {"err":"「spy」用到美股資料"}', J([b, x, mv, u]));
        // 美股訊號策略(runtime _us_signal_refusal 的五種原句):一碼一句、名字換顯示名,不落成中文原句(同網頁 pfRejectText)
        const us = ["ValueError: US_SYMBOL: 「grid」是投資組合(Type C)策略,美股訊號目前只能用單一標的策略下單——請取消勾選後再儲存",
          "ValueError: US_SYMBOL: 「grid」是 Type B 策略,美股訊號只能用 Type A 單一標的策略下單——請取消勾選後再儲存",
          "ValueError: US_SYMBOL: 「grid」SYMBOL 是 NVDA,要寫成 Binance 股票永續的名稱(例如 NVDA → NVDAUSDT)——請改好後再儲存,或取消勾選",
          "ValueError: US_VENUE: 「grid」的下單標的 NVDAUSDT 在 OKX 沒有對應的股票永續——請改綁有這檔的交易所,或取消勾選後再儲存",
          "ValueError: US_VENUE: 「grid」的下單標的 NVDAUSDT 在 Gate.io 是加密幣、不是股票永續——請改綁有這檔股票永續的交易所,或取消勾選後再儲存"].map((e) => se(e, "save", env));
        const fxr = se("ValueError: FX_NO_LIVE: 「grid」用到外匯日線,外匯目前只能回測、沒有下單管道——請取消勾選後再儲存", "save", env);
        ok(`被拒(${env}):FX_NO_LIVE → tr.fxNoLive.rejected,帶顯示名,不落中文原句`, fxr === 'tr.fxNoLive.rejected {"name":"grid","more":""}', fxr);
        const mcr = se("ValueError: MC_DATA: 「grid」用到 MultiCharts 的歷史資料，只能回測。到「選擇策略」取消勾選後再儲存。", "save", env);
        ok(`被拒(${env}):MC_DATA → tr.mcData.rejected,帶顯示名,不落中文原句`, mcr === 'tr.mcData.rejected {"name":"grid","more":""}', mcr);
        ok(`被拒(${env}):US_SYMBOL → tr.usSymbol.rejected、US_VENUE → tr.usVenue.rejected,帶顯示名`, J(us) === J(Array(3).fill('tr.usSymbol.rejected {"name":"grid","more":""}').concat(Array(2).fill('tr.usVenue.rejected {"name":"grid","more":""}'))), J(us));
        // 程式在最後一次成功回測之後改過(runtime _stale_backtest_refusal 原句):一碼一句、名字換顯示名,不落成中文原句(同網頁 pfRejectText)
        const stale = se("ValueError: STALE_BACKTEST: 「grid」的程式在最後一次回測之後改過,要先回測成功才能自動下單——到「選擇策略」取消勾選後再儲存,或請 agent 重跑回測", "save", env);
        ok(`被拒(${env}):STALE_BACKTEST → tr.staleBacktest.rejected,帶顯示名`, stale === 'tr.staleBacktest.rejected {"name":"grid"}', stale);
        // 綁的加密交易所沒有下單標的(runtime _venue_symbol_refusal 原句,1.1.168):名字換顯示名、標的與交易所填進在地句,合約／現貨各一句;超過五檔列五檔再接「等 N 檔」(同網頁);原句形狀對不上照原文那句
        const vsym = ["ValueError: VENUE_SYMBOL: 「grid」的下單標的 XAUUSDT 在 OKX 沒有可下單的合約。請 agent 改成 OKX 上有的標的，或取消勾選後再儲存。",
          "ValueError: VENUE_SYMBOL: 「grid」的下單標的 A、B 在 Gate.io 沒有可下單的現貨。請 agent 改成 Gate.io 上有的標的，或取消勾選後再儲存。",
          "ValueError: VENUE_SYMBOL: 「grid」的下單標的 A、B、C、D、E 等 7 檔 在 Bybit 沒有可下單的合約。請 agent 改成 Bybit 上有的標的，或取消勾選後再儲存。",
          "ValueError: VENUE_SYMBOL: 「grid」換了說法"].map((e) => se(e, "save", env));
        ok(`被拒(${env}):VENUE_SYMBOL → 合約 tr.venueSymbol.rejected／現貨 tr.venueSymbol.rejectedSpot,帶顯示名、標的、交易所;超過五檔列五檔再接 tr.venueSymbol.more(全部幾檔、沒列的幾檔);對不上形狀走一般那句`,
          J(vsym) === J(['tr.venueSymbol.rejected {"name":"grid","symbol":"XAUUSDT","venue":"OKX"}', 'tr.venueSymbol.rejectedSpot {"name":"grid","symbol":"Awf.listSepB","venue":"Gate.io"}',
            'tr.venueSymbol.rejected {"name":"grid","symbol":"Awf.listSepBwf.listSepCwf.listSepDwf.listSepEtr.venueSymbol.more {\\"total\\":7,\\"more\\":2}","venue":"Bybit"}', gen + ' {"err":"「grid」換了說法"}']), J(vsym));
        // 稽核 r4 P2:好幾支被點名 → 最多列三支、其餘「等 N 支」;台股綁到加密交易所 → 講到台股
        const many = se("RuntimeError: NEEDS_ROUTING: 「a」、「b」、「c」、「d」、「e」 還沒有對應的交易所——請先到策略組合存一次下單設定,再啟動下單", "save", env);
        const lots = se("ValueError: LOTS_REFILL: 「a」、「b」、「c」、「d」的金額要改成口數，再存一次。", "save", env);
        ok(`被拒(${env}):LOTS_REFILL → tr.lotsRefill.rejected,最多列三支`, /^tr\.lotsRefill\.rejected /.test(lots) && /tr\.rejMore/.test(lots) && !/"d"|「d」/.test(lots), lots);
        const tw = se("ValueError: MARKET_VENUE: 「grid」是台股策略,binance 是加密貨幣交易所、下不了——請改綁台灣期貨商,或取消勾選後再儲存", "save", env);
        const st = se("RuntimeError: NEEDS_ROUTING: 「a」 還沒有對應的交易所——請先到策略組合存一次下單設定,再啟動下單", "start", env);
        ok(`啟動被拒(${env}):NEEDS_ROUTING 走 trSendError 翻成 tr.needsRouting.rejected(按啟動下單時那一句)`, /^tr\.needsRouting\.rejected /.test(st), st);
        // 啟動被拒(設計 hl-followup-strings §6):名字解析不出來就不點名;BAD_ROUTE 講沒有啟動,不講沒有儲存;讀不到 .env 有代碼,不把英文原句丟給用戶
        const stBad = "RuntimeError: BAD_ROUTE: 「b2」、「b3」 的交易所設定壞了(不是交易所代號),沒有啟動;請 agent 照 references/manager.md 的 BAD_ROUTE 處理";
        const sts = [se("RuntimeError: NEEDS_ROUTING: 「a」、「b 2」 還沒有對應的交易所", "start", env), se(stBad, "start", env), se(stBad.replace("b3", "b 3"), "start", env),
          se("RuntimeError: ENV_UNREADABLE: could not read .env (PermissionError) — trading not started; try again", "start", env)];
        ok(`啟動被拒(${env}):NEEDS_ROUTING 不點名、BAD_ROUTE 點名與不點名、ENV_UNREADABLE 各一句`, J(sts) === J(["tr.needsRouting.rejectedAny",
          'tr.badRoute.startRejected {"name":"b2tr.rejNameSepb3","more":""}', "tr.badRoute.startRejectedAny", "tr.startRefused"]), J(sts));
        // runtime _cmd_amounts BAD_ROUTE(exchanges 裡的值不是交易所代號):原句只有中文、帶 manager/ 路徑——一碼一句,不落 trRejectText
        const br = se("ValueError: BAD_ROUTE: 「b2」、「b3」 的交易所設定壞了(不是交易所代號),沒有儲存;請 agent 照 references/manager.md 的 BAD_ROUTE 處理", "save", env);
        ok(`存檔被拒(${env}):BAD_ROUTE → tr.badRoute.rejected,兩支都點名、不帶原句與路徑`, br === 'tr.badRoute.rejected {"name":"b2tr.rejNameSepb3","more":""}', br);
        // 稽核 v029-wave2 A-P2-1:手改的 key 不是合格策略名 → 解析不出名字,照樣在地化、不點名,不落原句
        const brBad = se("ValueError: BAD_ROUTE: 「b 2」 的交易所設定壞了(不是交易所代號),沒有儲存;請 agent 照 references/manager.md 的 BAD_ROUTE 處理", "save", env);
        const brAny = ["ValueError: BAD_ROUTE: 「b2」、「b 3」 的交易所設定壞了", "ValueError: BAD_ROUTE: 「」 的交易所設定壞了", "ValueError: BAD_ROUTE: 「a」」 的交易所設定壞了",
          "ValueError: BAD_ROUTE", "BAD_ROUTE: 「b2」、「x/y」 的"].map((x) => se(x, "save", env));
        ok(`存檔被拒(${env}):BAD_ROUTE 名字不合格(第一個或後面任一個)、空名字、名字裡有 」、裸的代碼 → 一律 tr.badRoute.rejectedAny;全合格才點名`,
          brBad === "tr.badRoute.rejectedAny" && brAny.every((x) => x === "tr.badRoute.rejectedAny"), J([brBad, brAny]));
        ok(`被拒(${env}):五支點名 → 列前三支 + 「和另外 2 支」;台股策略綁加密 → tr.marketVenue.crypto 帶市場名(台股)`,
          many === 'tr.needsRouting.rejected {"name":"atr.rejNameSepbtr.rejNameSepc","more":"tr.rejMore {\\"n\\":2}"}' && tw === 'tr.marketVenue.crypto {"name":"grid","more":"","market":"tr.mktName.twStock"}', J([many, tw])); } }
    { const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
      ok("tr.notTxf.rejected／tr.pick.txf／txfKeep 不再寫死「統一期貨」:帶 {venue};兩語都有 MARKET_VENUE 那句;群益在地名「群益期貨／Capital Futures」(跟選單同一個 cap.venue);美股 US_VENUE 同網頁原文、US_SYMBOL 改白話(QA R3-9,網頁 workspace_pf_rej_us_symbol 待前端同改);VENUE_SYMBOL 合約／現貨兩句與「等 N 檔」兩語同網頁原文",
        /"tr\.notTxf\.rejected": "[^"]*\{venue\}只能下台指期。到「選擇策略」取消勾選後再儲存。"/.test(S) && /"tr\.pick\.txf": "\{venue\}只能下台指期/.test(S) && !/"tr\.(notTxf\.rejected|pick\.txf|pick\.txfKeep)": "[^"]*統一期貨/.test(S)
        && S.includes('"tr.usSymbol.rejected": "「{name}」{more}用美股訊號，現在還不能自動下單。到「選擇策略」取消勾選後再儲存。"')
        && S.includes('"tr.usSymbol.rejected": "“{name}”{more} uses a US-stock signal and can’t auto-trade yet. Uncheck it in Pick Strategies, then save."') && !/"tr\.usSymbol\.rejected": "[^"]*(SYMBOL|Type A|NVDAUSDT)/.test(S)
        && S.includes('"tr.usVenue.rejected": "“{name}”{more}: this exchange doesn’t list its symbol as a stock perpetual. Connect an exchange that lists that stock perpetual, or uncheck it in Pick Strategies, then save."')
        && S.includes('"tr.venueSymbol.rejected": "「{name}」的下單標的 {symbol} 在 {venue} 沒有可下單的合約。請 agent 改成 {venue} 有的標的，或到「選擇策略」取消勾選後再儲存。"')
        && S.includes('"tr.venueSymbol.rejectedSpot": "「{name}」的下單標的 {symbol} 在 {venue} 沒有可下單的現貨。請 agent 改成 {venue} 有的標的，或到「選擇策略」取消勾選後再儲存。"')
        && S.includes('"tr.venueSymbol.rejected": "“{name}”: {venue} has no tradable contract for {symbol}. Ask the agent to switch to a symbol {venue} lists, or uncheck it in Pick Strategies, then save."')
        && S.includes('"tr.venueSymbol.rejectedSpot": "“{name}”: {venue} has no spot market for {symbol}. Ask the agent to switch to a symbol {venue} lists, or uncheck it in Pick Strategies, then save."')
        && S.includes('"tr.venueSymbol.more": " 等 {total} 檔"') && S.includes('"tr.venueSymbol.more": " and {more} more"')
        && S.includes('"cap.venue": "群益期貨"') && S.includes('"cap.venue": "Capital Futures"') && !S.includes("tr.venueCapitalFull") && /"tr\.marketVenue\.rejected": "[^"]*\{president\}或\{capital\}/.test(S)); }
    // QA R3-9(0.1.60):存了必被拒(US_SYMBOL)的美股訊號列——金額格鎖住、沒存過的不送,整次存檔不被它拖垮、其他列照存
    { const r = { strategy_kinds: { usc: { type: "C", market: "us_stock" }, usb: { type: "B", market: "us_stock" }, usa: { type: "A", market: "us_stock" }, perp: { type: "A", market: "us_stock" }, eth: { type: "A", market: "crypto" } },
        states: { perp: { symbol: "NVDAUSDT" }, usa: { symbol: "NVDA" } } };
      const keepTR = globalThis.TR; globalThis.TR = { list: [{ name: "usc", portfolio: true }, { name: "usb" }, { name: "usa" }, { name: "perp" }, { name: "eth", symbol: "ETHUSDT" }, { name: "draft", portfolio: true, srcMarket: "us_stock" }] };
      const got = ["usc", "usb", "usa", "perp", "eth", "draft"].map((n) => trUsSaveRefused(r, n)); globalThis.TR = keepTR;   // 純邏輯段讀的是全域 TR(這個 async 區塊自己有一個 var TR)
      ok("trUsSaveRefused:美股投資組合、裸代號單一標的 → 存了必被拒(Type B 不看檔頭,usb 沒標的照裸代號那條鎖);股票永續單一標的、加密不算;清單只有 srcMarket(雲端草稿)也認得",
        J(got) === J([true, true, true, false, false, true]));
      // 外匯(runtime 市場 forex):不論型別、標的,存了必被拒(FX_NO_LIVE);雲端清單的 srcMarket 也認得;mixed 外殼分不出、不鎖(存檔照拒)
      const rf = { strategy_kinds: { fxa: { type: "A", market: "forex" }, fxc: { type: "C", market: "forex" }, mx: { type: "A", market: "mixed" } }, states: { fxa: { symbol: "EURUSD=X" } } };
      globalThis.TR = { list: [{ name: "fxa" }, { name: "fxc", portfolio: true }, { name: "mx", symbol: "BTCUSDT" }, { name: "cfx", srcMarket: "forex" }] };
      const gotFx = ["fxa", "fxc", "mx", "cfx"].map((n) => trUsSaveRefused(rf, n)), only = ["fxa", "mx"].map((n) => trFxOnly(rf, n)); globalThis.TR = keepTR;
      ok("trUsSaveRefused／trFxOnly:外匯策略(A、C、雲端清單)存了必被拒;外匯當濾網的 mixed 不鎖", J(gotFx) === J([true, true, false, true]) && J(only) === J([true, false]), J([gotFx, only]));
      ok("配置表外匯列的狀態詞是「只能回測」、tooltip sp.fxWhy(美股列照舊 tr.mkt.noAuto／sp.usWhy)",
        /const fx = trFxOnly\(trReport\(\), n\), ntb = usNo \? null : trNotTradedBy\(n\);/.test(src) && /const why = fx \? t\("sp\.fxWhy"\) : ntb \? t\("po\.notTradedTip", \{ venue: trVenueLabel\(ntb, true\) \}\) : t\("sp\.usWhy"\);/.test(src) && /t\(fx \? "tr\.mkt\.btOnly" : "tr\.mkt\.noAuto"\)/.test(src));
      ok("存檔框:沒存過、存了必被拒的美股列跟留空的新列一樣不送(blankNew),配置表那一列金額格鎖住、講存檔時不會加入(已存的舊列講會被擋、先取消勾選)",
        /blankNew = inp \? \[\] : names\.filter\(\(n\) => trBlankNew\(n, stored, TR\.edits, TR\.raw\) \|\| \(!\(n in stored\) && trUsSaveRefused\(trReport\(\), n\)\)\);/.test(src)
        && /const usLock = !\(stored\[n\] > 0\) && trUsSaveRefused\(trReport\(\), n\);/.test(src) && /const locked = usLock \|\| \(/.test(src)
        && /if \(usLock\) first\.appendChild\(trEl\("span", "pf-note", t\(n in stored \? "tr\.usLockStored" : "tr\.usLockNew"\)\)\);/.test(src)); }
    // 列(psRow):原因句 = 勾選框的 aria-describedby
    { const mk = (tag) => ({ tag, id: "", className: "", kids: [], text: "", attrs: {}, dataset: {}, setAttribute(k, v) { this.attrs[k] = String(v); }, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); }, get textContent() { return this.text + this.kids.map((k) => k.textContent).join(""); }, set textContent(v) { this.text = v; } });
      const pctx = vm.createContext({ LANG: "zh", document: { createElement: mk }, t: (k, o) => k + (o ? " " + JSON.stringify(o) : "") });
      vm.runInContext(["trEl", "psRow"].map(cutF).join("\n"), pctx);
      const rowOf = (r, cloud, i) => { pctx.R = r; const n = vm.runInContext(`psRow(R, ${cloud}, ${i})`, pctx), cb = n.kids[0], fg = n.kids[1], note = n.kids[2].kids.find((x) => x.className === "ps-note");
        return { name: r.name, locked: cb.disabled, desc: cb.attrs["aria-describedby"], noteId: note ? note.id : null, note: note ? note.text : null, hidden: note ? note.attrs["aria-hidden"] : null,
          slot: fg.className === "ps-flag" && fg.attrs["aria-hidden"] === "true" && n.kids[2].className === "ps-name", flag: n.dataset.flag, label: cb.attrs["aria-label"] }; };
      // 0.1.23 旗標:每列第二個子節點都是 .ps-flag 空位(沒旗標的列也有,名字才對得齊);有旗標的列 data-flag 掛在列上(app.css [data-flag] → --flag 同側欄)、
      // 勾選框的 accessible name 走 side.flagAria(色不是唯一管道);stratflags.js 沒載入(SF_COLORS 沒有)就只有色塊
      { const fr = rowOf({ name: "f1", display: "F1", locked: false, checked: true, note: null, flag: 2 }, false, 80), nf = rowOf({ name: "f0", display: "F0", locked: false, checked: false, note: null, flag: null }, false, 81);
        pctx.SF_COLORS = { 1: "side.flagC1", 2: "side.flagC2", 3: "side.flagC3" };
        const fr2 = rowOf({ name: "f1", display: "F1", locked: false, checked: true, note: null, flag: 2 }, false, 82); delete pctx.SF_COLORS;
        ok("psRow:有旗標 → 列 data-flag=2、.ps-flag 空位在勾選框與名字之間;沒旗標 → 空位照在、不掛 data-flag、不改名稱;SF_COLORS 在時勾選框 aria-label = side.flagAria 帶全名與色名",
          fr.slot && fr.flag === "2" && fr.label === undefined && nf.slot && nf.flag === undefined && nf.label === undefined && fr2.flag === "2" && fr2.label === 'side.flagAria {"name":"F1","color":"side.flagC2"}', J([fr, nf, fr2])); }
      // 0.1.12 實測 08a:鎖住的勾選框要念得到原因——aria-describedby 指向同一列的 .ps-note(唯一 id);原因句 aria-hidden,不在 label 名稱裡重念;沒原因句的列不掛
      const rs = trPickRows(L, ["tw_old"], false, true).map((r, i) => rowOf(r, false, i));
      [true, false].forEach((cloud, k) => rs.push(rowOf({ name: "pf", display: "PF", locked: true, checked: false, note: null }, cloud, 90 + k)));   // Type C 鎖住列(本機 / 雲端各一句)
      const withNote = rs.filter((x) => x.noteId), ids = withNote.map((x) => x.noteId);
      ok("psRow:有原因句的列,勾選框 aria-describedby = 那一句的 id(每列唯一)、原因句 aria-hidden;鎖住的列一定有;沒原因句的列不掛",
        rs.some((x) => x.locked) && rs.filter((x) => x.locked).every((x) => x.noteId) && withNote.every((x) => x.desc === x.noteId && x.hidden === "true") && new Set(ids).size === ids.length
        && rs.some((x) => !x.noteId) && rs.filter((x) => !x.noteId).every((x) => x.desc === undefined), J(rs));
      ok("psRow:原因句只剩台幣兩句與 Type C(本機 / 雲端)", rs.filter((x) => x.note).every((x) => /^tr\.(pick\.twd|pick\.twdKeep|typeC|typeCHost)$/.test(x.note)), J(rs.map((x) => x.note))); }
    // 0.1.71 留存 P1 §4:回測後改過程式碼的那支(報告 stale_backtest)在勾選時就標出來——新勾的鎖住、已在表裡的照樣能取消勾選;別的鎖同時成立只講那一條
    { const L = [{ name: "b_new", displayName: "Zeta", hasBacktest: true }, { name: "a_old", displayName: "alpha", hasBacktest: true }, { name: "pf", displayName: "Port", portfolio: true, hasBacktest: true }, { name: "pf2", displayName: "Port2", portfolio: true, hasBacktest: true }];
      const st = (n) => ["b_new", "a_old", "pf"].indexOf(n) >= 0, rows4 = Object.fromEntries(trPickRows(L, ["a_old"], false, false, false, {}, null, null, st).map((r) => [r.name, r]));
      ok("§4 trPickRows:stale 新勾 → 鎖、note stale;已在表裡 → 不鎖、note staleKeep;同時是 Type C(機器不支援)→ 只講 typeC;沒標的照常",
        rows4.b_new.locked === true && rows4.b_new.note === "stale" && rows4.a_old.locked === false && rows4.a_old.note === "staleKeep" && rows4.pf.note === "typeC" && rows4.pf.locked === true
        && rows4.pf2.note === "typeC" && trPickRows(L, ["a_old"], false).every((r) => r.note !== "stale" && r.note !== "staleKeep"), J(rows4));
      const rep4 = (x) => vm.runInContext(cutF("trStaleBacktest") + "; trStaleBacktest(" + J(x) + ")", vm.createContext({}));
      ok("§4 trStaleBacktest:報告有 stale_backtest 陣列才回判斷函式;舊 runtime(沒這欄)、不是陣列、沒有報告 → null",
        rep4({ stale_backtest: ["a"] })("a") === true && rep4({ stale_backtest: ["a"] })("b") === false && rep4({}) === null && rep4({ stale_backtest: "a" }) === null && rep4(null) === null);
      const mk = (tag) => ({ tag, id: "", className: "", kids: [], text: "", attrs: {}, dataset: {}, on: {}, setAttribute(k, v) { this.attrs[k] = String(v); }, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); },
        addEventListener(k, f) { this.on[k] = f; }, get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; } });
      const log = [], ta = { value: "", focus() { log.push("focus"); } };
      const qctx = vm.createContext({ LANG: "zh", document: { createElement: mk }, t: (k, o) => k + (o ? " " + JSON.stringify(o) : ""), trDisplay: (n) => n.toUpperCase(), trackFeature: (n) => log.push("track:" + n),
        psClose: () => log.push("close"), $: (id) => (id === "ta" ? ta : null), autosize: () => {}, paneSt: { chat: { off: false } } });
      vm.runInContext(["trEl", "psRow", "trRerunAskBtn", "trAskFill"].map(cutF).join("\n"), qctx);
      const draw = (r, i) => { qctx.R = r; return vm.runInContext(`psRow(R, false, ${i})`, qctx); };
      const w1 = draw({ name: "b_new", display: "Zeta", locked: true, checked: false, note: "stale" }, 70), w2 = draw({ name: "a_old", display: "alpha", locked: false, checked: true, note: "staleKeep" }, 71), w3 = draw({ name: "x", display: "X", locked: false, checked: false, note: null }, 72);
      const lab = w1.kids[0], cb = lab.kids[0], note = lab.kids[2].kids.find((x) => x.className === "ps-note"), btn = w1.kids[1];
      ok("§4 psRow:要重跑的列外面包 div.ps-rw(label＋鈕,鈕不在 label 裡);鎖住的勾選框 aria-describedby 指原因句 tr.pick.stale;鈕 tr.pick.rerun;已在表裡的列原因句 staleKeep、勾選框可用;一般列照舊是 label",
        w1.tag === "div" && w1.className === "ps-rw" && lab.tag === "label" && /is-locked/.test(lab.className) && cb.disabled === true && note && note.text === "tr.pick.stale" && cb.attrs["aria-describedby"] === note.id
        && btn.tag === "button" && btn.text === "tr.pick.rerun" && /btn-quiet/.test(btn.className) && w2.kids[0].kids[0].disabled === false && w2.kids[0].kids[2].kids.find((x) => x.className === "ps-note").text === "tr.pick.staleKeep"
        && w3.tag === "label", J([w1.className, lab.className, note && note.text]));
      btn.on.click({ preventDefault() {}, stopPropagation() {} });
      ok("§4 picker 裡的〔請 agent 重跑〕:先收 picker(等同取消),提示詞填進輸入框(顯示名)、不送出、焦點在輸入框、記 pick_stale_ask",
        J(log) === J(["close", "track:pick_stale_ask", "focus"]) && ta.value === 'tr.pick.rerunPrompt {"name":"B_NEW"}', J([log, ta.value]));
      const po = cutF("psOpen");
      ok("§4 psOpen:只在下單用的 picker 傳報告的 stale_backtest 與自動重跑回測(psAmountRows;優化分頁的 picker 不傳);有要重跑的列記 pick_stale、有自動重跑的列走 psAutoTrack",
        /: psAmountRows\(S, names, prefs\);/.test(po) && /prefs\.flags, trTwdVenueLock\(trPoVenue\(\)\), trTwStockSelf\(trPoVenue\(\)\), trStaleBacktest\(trReport\(\)\), trAutoFor\(S, Date\.now\(\)\)\);/.test(cutF("psAmountRows")) && /if \(!mg\) psAutoTrack\(rows\);/.test(po) && /trPickRows\(typeof sfApplyOrder === "function" \? sfApplyOrder\(S\.list, prefs\.order\) : S\.list, names, true, false, false, prefs\.flags\)\n/.test(po)
        && /if \(!mg && rows\.some\(\(r\) => r\.note === "stale" \|\| r\.note === "staleKeep"\)\) trackFeature\("pick_stale"\);/.test(po)); }
    { const node = (tag) => ({ tag, id: "", className: "", kids: [], text: "", attrs: {}, hidden: false, disabled: false, value: "", parentNode: null, dataset: {},
        classList: { toggle() {} }, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); }, insertAdjacentElement() {}, remove() {},
        querySelector() { return { title: "" }; }, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, addEventListener() {},
        get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
      const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
      const ctx = vm.createContext({ document: { createElement: node, createElementNS: (_ns, tag) => node(tag), createDocumentFragment: () => node("#frag") }, Date, Math, JSON, Array, Object, Number, String, Set, isFinite, console, $: () => null,
        t: (k, o) => k + (o ? " " + JSON.stringify(o) : ""), LANG: "zh", PAPER: "paper", CX_VENUES: { okx: { label: "OKX" }, binance: { label: "Binance" } }, srSay() {}, trIsPaper: () => false, trUnit: () => "USDT", trEquity: () => null, trMoneyInto() {}, envHeadState: () => "running", trKeyBad: () => false });
      const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此"));
      vm.runInContext(pure.replace(/^const /gm, "var ") + "\nvar trTipSeq = 0;\n"
        + ["trOwnerKey", "trEl", "trSec", "trTipLabel", "poHelpGroup", "poCfgSec", "trHead", "trAmtCol", "trFmt", "trReport", "trContracts", "trStored", "trBase", "trPoCol", "trPoHolds", "trBaseMoved", "trAcctColHere", "trColHere", "trSentHere", "trNotAppliedHere", "trNamesOf", "trNames", "trListNames", "trDisplay", "trPickOff", "trPickBtn", "trVenueId", "trVenueLabel", "trStratName", "trTwNamesWant", "trTwName", "trTwNameEl", "trTxfWant", "trRowTxf", "trRowTxfNew", "trCtPend", "trCtStored", "trCt", "trCtGate", "trCtDirty", "trCtRollTag", "trRowMoneyStored", "trCtPayload", "trRowIsLot", "trRowMoney", "trLotsFmt", "trLotsTgtFmt", "trQuoteMap", "trNoSignalYet", "trZoneOf", "trUnknownWhyKey", "trUnknownWhy", "trZoneLabel", "trZoneUnit", "trFxView", "trTwBroker", "trZoneSum", "trPaintSegs", "trOrderAmounts", "trWillOrder", "trNoAutoRow", "trNoneBound", "trRouteOf", "trTradesRow", "trNotTradedBy", "trPaintPosCell", "trAmountTable", "trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity", "trPaperTwOk", "trPaperTw", "trStratHeld", "trGoStartKey", "trCfgGoKey", "trWholeReport", "trWholeSt", "trCfgCxDraft", "trTradableFunded", "trPaperCapOf", "trPaperAvailEl", "cxMonoNums", "trVenueKind"].map(cutF).join("\n"), ctx);
      const venuesOf = (id) => ({ [id]: { credentials: true, pair: true, order: true, account: true } });
      const bag = (venue, amounts, o) => ({ env: "local", list: L, listLoaded: true, picked: null, sent: null, save: null, edits: {}, bad: {}, st: { alive: true, report: Object.assign({ venues: venuesOf(venue), config: { amounts } }, STALE) }, ...o });
      const paint = (b, states) => { ctx.TR = b; const all = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), this.STATES)", Object.assign(ctx, { STATES: states || {} })));
        const rows = all.filter((n) => n.tag === "tr"), bar = all.find((n) => n.className === "pf-savebar"), sv = bar && bar.kids.find((k) => k.className === "btn-fill");
        const rowOf = (dn) => rows.find((r) => r.kids[0] && r.kids[0].kids[0] && r.kids[0].kids[0].text === dn);
        return { rows, rowOf, sv, bar }; };
      const notes = (r) => r.kids[0].kids.filter((k) => k.className === "pf-note").map((k) => k.textContent);
      const input = (r) => r.kids[2].kids[0].kids[0];
      const p0 = paint(bag("okx", { xau_bn: 100, btc_bn: 50, spy: 10, tw2330: 0, old_btc: 0 }, { edits: { btc_bn: 80 } }), { xau_bn: { symbol: "XAUUSDT", position: 1 } });
      ok("金額表(報告帶舊的 market_gate 原因與停單):每一列照常可改、沒有原因句、沒有停單說明列;儲存鈕照常、不掛 aria-describedby",
        ["XAU_BN", "BTC_BN", "SPY", "TW2330", "OLD_BTC"].every((dn) => notes(p0.rowOf(dn)).length === 0 && input(p0.rowOf(dn)).disabled === false)
        && !p0.rows.some((r) => /holdrow/.test(r.className)) && p0.rowOf("XAU_BN").kids[3].className !== "n hold-cell"
        && p0.sv.disabled === false && !("aria-describedby" in p0.sv.attrs) && !p0.bar.kids.some((k) => k.id === "tr-save-why"), J(p0.rows.map((r) => r.className)));
      const p2 = paint(bag("paper", { tw_old: 30 }, { edits: { tw_old: 20 } }));
      ok("金額表(模擬交易):台幣計價的存量照舊 tr.pick.twd", J(notes(p2.rowOf("TW_OLD"))) === J(["tr.pick.twd"]));
      /* Wei 10-17:剛勾進、還沒存也還沒跑過的台股 Type C(回報 quote_ccy 沒有它、states 沒有它、清單沒有標的)——欄頭與合計一個單位都沒有。
         退回清單的 twd、本機 strategy_kinds 的 market、雲端清單的 market;真的推不出,欄頭寫「幣別未定」並講原因 */
      { const zt = (list, report, states) => { ctx.TR = bag("okx", {}, { list, picked: new Set(list.map((x) => x.name)) }); Object.assign(ctx.TR.st.report, { quote_ccy: {}, states: states || {} }, report || {});
          const all = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), this.STATES)", Object.assign(ctx, { STATES: states || {} })));
          const ths = all.filter((n) => n.tag === "th"), tot = all.find((n) => n.className === "pf-total"), grp = all.filter((n) => /^grp-l/.test(n.className));
          return { ths: ths.map((n) => n.textContent), tip: ths.map((n) => (n.kids[0] && n.kids[0].title) || "").filter(Boolean), tot: tot ? tot.textContent : null, grp: grp.map((n) => [n.textContent, n.title || ""]) }; };
        const amt = (u) => "tr.colUnit " + JSON.stringify({ label: "tr.col.amount", unit: u }), C = (o) => Object.assign({ hasBacktest: true, portfolio: true, symbol: null, market: "spot" }, o);
        const tw = zt([C({ name: "tw_breakout_candle", twd: true, twdAll: true })]);
        ok("台股 Type C 還沒跑過(清單 UNIVERSE 全是台股 twdAll):欄頭「金額（TWD）」;還沒填金額,合計是「0」不帶代碼(display-ccy §4.2:0 元的區不成段)", tw.ths.includes(amt("TWD")) && tw.tot === "tr.total0", J(tw));
        const twMix = zt([C({ name: "tw_btc", twd: true, twdAll: false })]);
        ok("台股混加密的 Type C 還沒跑過、runtime 也判不出市場(只有 twd「有一檔台股」):幣別未定,不當 TWD(稽核 S2,同網頁 pfRowUnit)", twMix.ths.includes(amt("tr.grpUnknown")) && !twMix.ths.includes(amt("TWD")), J(twMix));
        { const A = {}; vm.createContext(A); vm.runInContext("var TR_TWD_RE = " + (/const TR_TWD_RE = (\/[^\n]+\/[a-z]*);/.exec(src) || [])[1] + ";\n" + cutF("trAllTwd"), A);
          ok("trAllTwd:每一檔都是台股才算;混加密、空清單、只有 null 都不算", A.trAllTwd(["2330", "2454"]) && A.trAllTwd([null, "2330"]) && !A.trAllTwd(["2330", "BTCUSDT"]) && !A.trAllTwd([]) && !A.trAllTwd([null])); }
        const kd = zt([C({ name: "tw_dyn", twd: false })], { strategy_kinds: { tw_dyn: { type: "C", market: "tw_stock" } } });
        ok("UNIVERSE 動態取得(twd 讀不出):本機看 strategy_kinds 的 market tw_stock → TWD", kd.ths.includes(amt("TWD")), J(kd));
        const cl = zt([C({ name: "tw_cloud", twd: false, srcMarket: "tw_stock" })]);
        ok("雲端清單帶 market tw_stock → TWD;envCloudList 把 market 帶成 srcMarket(不撞 spot／swap 的 market)", cl.ths.includes(amt("TWD"))
          && /srcMarket: typeof x\.market === "string" \? x\.market : null/.test(cutF("envCloudList")) && /srcMarket: x\.srcMarket \|\| null/.test(src), J(cl));
        const cr = zt([C({ name: "c_new", twd: false })], { strategy_kinds: { c_new: { type: "C", market: "crypto" } } });
        ok("推不出(加密 Type C 還沒跑):欄頭寫「金額（幣別未定）」、停上去講跑過一次就知道", cr.ths.includes(amt("tr.grpUnknown")) && J(cr.tip) === J(["tr.ccyAfterRun"]), J(cr));
        const mx = zt([C({ name: "mix", twd: false })], {}, { mix: { weights: { BTCUSDT: 0.5, BTCUSD: 0.5 }, market: "swap" } });
        ok("跑過還是推不出(成分混幣別):原因改講混了幣別,不說跑一次就知道", mx.ths.includes(amt("tr.grpUnknown")) && J(mx.tip) === J(["tr.ccyMixed"]), J(mx));
        const ta = zt([{ name: "b", hasBacktest: true, symbol: "BTCUSD", market: "swap" }]);
        ok("單一標的看不出計價(BTCUSD,還沒跑過):原因講看不出計價,不說跑一次就知道(runtime 跑過也判不出)", ta.ths.includes(amt("tr.grpUnknown")) && J(ta.tip) === J(["tr.ccyMixed"]), J(ta));
        const mixK = zt([C({ name: "mx2", twd: true })], { strategy_kinds: { mx2: { type: "C", market: "mixed" } } });
        const held = zt([C({ name: "h", twd: true })], {}, { h: { weights: { BTCUSDT: 0.5, 2330: 0.5 }, market: "spot" } });
        ok("台股＋加密混的不當台股:strategy_kinds 說 mixed 就不看 twd(twd 只是「有一檔台股」);已經有成分還推不出的不退回市場", mixK.ths.includes(amt("tr.grpUnknown")) && held.ths.includes(amt("tr.grpUnknown")), J([mixK, held]));
        // 美股:quote_ccy 是 null(舊 runtime／判不出),市場是 us_stock → USD;有成分(AMZN 沒尾碼)也一樣;mixed 照舊未定
        const usA = zt([{ name: "us_a", hasBacktest: true, symbol: "AMZN", market: "swap" }], { strategy_kinds: { us_a: { type: "A", market: "us_stock" } } });
        const usC = zt([C({ name: "us_c", twd: false })], { strategy_kinds: { us_c: { type: "C", market: "us_stock" } } }, { us_c: { weights: { AMZN: 0.5, GOOGL: 0.5 }, market: "spot" } });
        const usCl = zt([C({ name: "us_cl", twd: false, srcMarket: "us_stock" })]);
        const usMx = zt([{ name: "us_mx", hasBacktest: true, symbol: "AMZN", market: "swap" }], { strategy_kinds: { us_mx: { type: "A", market: "mixed" } } });
        ok("美股列 quote_ccy 沒值:strategy_kinds／雲端清單說 us_stock → USD(Type A、有成分的 Type C 都是);mixed 照舊幣別未定",
          [usA, usC, usCl].every((x) => x.ths.includes(amt("USD"))) && usMx.ths.includes(amt("tr.grpUnknown")), J([usA, usC, usCl, usMx]));
        // 0.1.28 美股純代號的市場標籤(設計師 desktop-0128-misc-review §1):A 型取代「合約」,投資組合「投資組合」後面接
        { const keyOf = (list, report, states, n) => { ctx.TR = bag("okx", {}, { list, picked: new Set(list.map((x) => x.name)) }); Object.assign(ctx.TR.st.report, { quote_ccy: {}, states: states || {} }, report || {});
            const all = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), this.STATES)", Object.assign(ctx, { STATES: states || {} })));
            const k = all.filter((x) => x.tag === "td" && /(^| )key( |$)/.test(x.className || x.cls || "")); return k.length === 1 ? k[0].kids.filter((c) => /(^| )mkt-tag( |$)/.test(c.className || c.cls || "") && !/(^| )unsaved( |$)/.test(c.className || c.cls || "")).map((c) => c.textContent) : null; };
          // 「不能自動下單」掛原因句(spec p3-0160-decisions R3-1、P2 (2)):has-tip、可聚焦、title 與 aria-describedby 指到的 sr-only 同一句 sp.usWhy
          const tipOf = (list, report, states) => { ctx.TR = bag("okx", {}, { list, picked: new Set(list.map((x) => x.name)) }); Object.assign(ctx.TR.st.report, { quote_ccy: {}, states: states || {} }, report || {});
            const all = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), this.STATES)", Object.assign(ctx, { STATES: states || {} })));
            const k = all.filter((x) => x.tag === "td" && /(^| )key( |$)/.test(x.className || x.cls || "")); if (k.length !== 1) return null;
            return k[0].kids.filter((c) => /(^| )no-auto( |$)/.test(c.className || c.cls || "")).map((w) => { const id = w.getAttribute ? w.getAttribute("aria-describedby") : (w.attrs || {})["aria-describedby"]; const d = k[0].kids.find((x) => x.id === id);
              return { tip: /(^| )has-tip( |$)/.test(w.className || w.cls || ""), tab: w.tabIndex, title: w.title, sr: d ? d.textContent + "|" + (d.className || d.cls) : null }; }); };
          const a = keyOf([{ name: "us_a", hasBacktest: true, symbol: "AMZN", market: "swap" }], { strategy_kinds: { us_a: { type: "A", market: "us_stock" } } }, null, "us_a");
          const c = keyOf([C({ name: "us_c", twd: false, srcMarket: "us_stock" })], {}, { us_c: { weights: { AMZN: 0.5, GOOGL: 0.5 }, market: "spot" } }, "us_c");
          const b = keyOf([{ name: "c_a", hasBacktest: true, symbol: "BTCUSDT", market: "swap" }], { strategy_kinds: { c_a: { type: "A", market: "crypto" } } }, null, "c_a");
          ok("配置列市場標籤:美股 A 型只出 tr.mkt.noAuto;美股投資組合 po.mktPortfolio 後接 tr.mkt.noAuto;加密照舊合約",
            J(a) === J(["tr.mkt.noAuto"]) && J(c) === J(["po.mktPortfolio", "tr.mkt.noAuto"]) && J(b) === J(["tr.mkt.swap"]), J([a, c, b]));
          const ta = tipOf([{ name: "us_a", hasBacktest: true, symbol: "AMZN", market: "swap" }], { strategy_kinds: { us_a: { type: "A", market: "us_stock" } } });
          const tc = tipOf([C({ name: "us_c", twd: false, srcMarket: "us_stock" })], {}, { us_c: { weights: { AMZN: 0.5, GOOGL: 0.5 }, market: "spot" } });
          const good = (x) => Array.isArray(x) && x.length === 1 && x[0].tip && x[0].tab === 0 && x[0].title === "sp.usWhy" && x[0].sr === "sp.usWhy|sr-only";
          ok("配置列「不能自動下單」標籤掛 sp.usWhy:A 型與投資組合都是 has-tip、tabIndex 0、title 與 aria-describedby 同一句", good(ta) && good(tc), J([ta, tc])); }
        const two = zt([C({ name: "c_new", twd: false }), { name: "btc", hasBacktest: true, symbol: "BTCUSDT", market: "swap" }]);
        ok("兩區時未定區的區標題掛原因(title)", two.grp.some((g) => g[0] === "tr.grpUnknown" && g[1] === "tr.ccyAfterRun"), J(two)); }
      /* 查證報告 #1:群益台指期(雲端視角)——這一格是口數不是錢。對齊網頁 TXF_SPECS / txfRefMoney / paintTotal */
      { const TST = { txf: { symbol: "TXF", position: 1 }, btc_bn: { symbol: "BTCUSDT", position: 1 } };
        const paintT = (venue, amounts, eq) => { ctx.trEquity = () => eq; ctx.TR = bag(venue, amounts, { env: "cloud" }); ctx.TR.st.report.states = TST;
          const all = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), this.TST)", Object.assign(ctx, { TST })));
          const rows = all.filter((n) => n.tag === "tr"), tot = all.find((n) => n.className === "pf-total");
          return { rowOf: (dn) => rows.find((r) => r.kids[0] && r.kids[0].kids[0] && r.kids[0].kids[0].text === dn), tot: tot ? tot.textContent : null, totHidden: !!tot && tot.hidden,
            note: all.some((n) => /unit-note|amt-unit|lots-unit/.test(n.className)), ths: all.filter((n) => n.tag === "th").map((n) => n.textContent) }; };
        const q = paintT("capital", { txf: 2 }, 1000000), r = q.rowOf("TXF"), inp = input(r);
        ok("查證 #1 群益台指期列:格子只放口數(整欄都是口數 → 欄名「口數」、不帶括號)、輸入只收數字鍵盤、aria 講口數、標的欄寫商品名(非等寬)",
          r.kids[2].kids[0].kids.length === 1 && q.ths[2] === "tr.lotsAria" && inp.inputMode === "numeric" && /tr\.lotsAria$/.test(inp.attrs["aria-label"])
          && r.kids[1].className === "sname c-sym" && r.kids[1].textContent === "tr.txfProd.txf" && inp.value === "2", J([q.ths, inp.attrs, r.kids[1].className]));
        // units spec §3.3:目標部位是口數(不靠報價),整欄都是口數、名目換不出來時不畫合計(有報價時照畫,見 check_shell_txf_quote)
        const dirOf = (td) => { const leg = td.kids[0] && td.kids[0].kids[0] && td.kids[0].kids[0].kids[0]; return leg && leg.kids[0] ? leg.kids[0].className : ""; };   // td › .cell2 › .pos-main › .pos-leg › .dir
        ok("查證 #1:沒有報價 → 部位照寫「多 2」(口數 × 訊號,方向字上買色、數字不帶號);全是口數列 → 名目換不出來、不畫合計",
          /^tr\.rel\.long 2tr\.sigLine /.test(r.kids[3].textContent) && dirOf(r.kids[3]) === "dir buy" && q.totHidden === true, J([r.kids[3].textContent, q.tot, q.totHidden]));
        { const z = paintT("capital", { txf: 0 }, 1000000);
          ok("#4 0 口的口數列:也不畫合計;部位寫「不下單」不寫「—」", z.totHidden === true && z.rowOf("TXF").kids[3].textContent === "tr.amtOff", z.tot); }
        ok("spec portfolio-help-icon §2:訊號併進部位格的副行(訊號 ×1.00),一列四格、沒有獨立的訊號欄", r.kids.length === 4 && r.kids[3].textContent.endsWith('tr.sigLine {"x":"×1.00"}') && r.kids[3].className === "n pos");
        const qm = paintT("capital", { txf: 2, btc_bn: 500 }, 1000000);
        ok("查證 #1:表上混一列口數 → 兩區;沒有報價也沒有匯率 → 合計「—」(不拿半個未知數湊加總)", qm.tot === "tr.total—", qm.tot);
        const qc = paintT("okx", { btc_bn: 500 }, 1000);
        ok("查證 #1:沒有口數列、只有一區 → 合計帶單位;淨值倍數 0.1.24 起在自動下單 › 部位(A 案),金額表不寫", qc.tot === 'tr.total500USDT', qc.tot);
        ok("units spec §5 電腦版 #1:表下「金額單位」那一行與格內單位槽都退場", q.note === false && qm.note === false && qc.note === false, J([q.note, qm.note, qc.note]));
        /* spec-0.1.13 #2 / #4:口數格的錯誤態與單位單複數——接上真的 input / blur 處理器 */
        { const made = [], mk0 = ctx.document.createElement;
          ctx.document.createElement = (tag) => { const n = node(tag); n.on = {}; n.addEventListener = (ev, fn) => { n.on[ev] = fn; };
            n.insertAdjacentElement = (_p, el) => { el.parentNode = n; }; n.remove = function () { this.parentNode = null; }; made.push(n); return n; };
          const r2 = paintT("capital", { txf: 2 }, 1000000).rowOf("TXF"), inp2 = input(r2), unit2 = {}; ctx.TR.reqIds = {};
          const msg = () => { const m = made.find((n) => n.id === "tr-bad-txf"), row = m && made.find((n) => n.tag === "tr" && n.kids[0] && n.kids[0].kids[0] === m);
            return row && row.parentNode ? m.text : null; };   // 註記列插在那一列後面時才算出現
          const blur = (v) => { inp2.value = v; inp2.on.blur(); return { bad: !!ctx.TR.bad.txf, inv: inp2.attrs["aria-invalid"], msg: msg() }; };
          const type = (v) => { inp2.value = v; inp2.on.input(); return { bad: !!ctx.TR.bad.txf, edit: ctx.TR.edits.txf, unit: unit2.text }; };
          const res = ["abc", "2.5", "-1"].map(blur);
          ok("#2 口數格離開欄位才驗:abc / 2.5 / -1 都標紅、aria-invalid、整寬註記列寫 tr.badLots,不再把 2.5 截成 2",
            res.every((x) => x.bad && x.inv === "true" && x.msg === "tr.badLots") && ctx.TR.edits.txf === undefined, J(res));
          const fixed = type("3"), blank = blur(""), sepT = type("1,000"), sep = blur("1,000");
          ok("#2 紅的那一格一改成合法值就消紅;空白 = 0、千分位可", fixed.bad === false && fixed.edit === 3 && blank.bad === false && sepT.edit === 1000 && sep.bad === false && sep.inv === "false" && inp2.value === "1,000");
          ok("#2 打字途中不報錯(input 不標紅)", type("2.").bad === false);
          ok("units spec §9.6:口數格沒有單位槽(單位在欄頭或區標題),打字不再改格內單位", type("1").edit === 1 && !made.some((n) => n.className === "lots-unit" || n.className === "amt-unit"));
          { const r3 = paintT("capital", { txf: 2.5 }, 1000000).rowOf("TXF"), inp3 = input(r3); ctx.TR.reqIds = {}; inp3.on.blur();
            const m3 = made.filter((n) => n.id === "tr-bad-txf").pop();
            ok("稽核建議 2:沒動過的舊小數口數(2.5)在驗證時點名是舊設定 tr.badLotsOld;改過的照舊 tr.badLots", !!m3 && m3.text === "tr.badLotsOld" && ctx.TR.bad.txf === true
              && (inp3.value = "2.5", inp3.on.input(), inp3.on.blur(), made.filter((n) => n.id === "tr-bad-txf").pop().text === "tr.badLots"), m3 && m3.text); }
          /* display-ccy §4.4:配置表底照存檔後的路由算——打字時從 input 事件進來(不在 trAmountTable 的 trAsSaved 裡),paintTotal 自己包。
             綁 Binance、這支的路由是空字串(解除綁定後還沒重存):對帳器現況不下它,存檔後會繼承 Binance,所以配置表底要算進去 */
          { ctx.TR = bag("binance", { btc_bn: 500 }, { env: "local" }); ctx.TR.st.report.config.exchanges = { btc_bn: "" }; ctx.TR.st.report.states = TST; ctx.TR.reqIds = {};
            const r4 = flat(vm.runInContext("TR = this.TR; trAmountTable(trNames(), trBase(), this.TST)", Object.assign(ctx, { TST }))).find((n) => n.tag === "tr" && n.kids[0] && n.kids[0].kids[0] && n.kids[0].kids[0].text === "BTC_BN");
            const totN = () => made.filter((n) => /^pf-total/.test(n.className) && !/po-foot/.test(n.className)).pop(), t0 = totN().textContent, inp4 = input(r4);
            inp4.value = "600"; inp4.on.input();
            ok("display-ccy §4.4 配置表底照存檔後的路由:沒路由、存了會繼承 Binance 的列算進合計,打字重算時也一樣(paintTotal 自己包 trAsSaved)",
              t0 === "tr.total500USDT" && totN().textContent === "tr.total600USDT", J([t0, totN().textContent])); }
          ctx.document.createElement = mk0; }
        ctx.trEquity = () => null; }
    }
    ok("接線:連接框「台灣期貨」那組磚雲端列群益(永豐旗標開才多列永豐;0.1.58 隨附、旗標關著)、這台電腦(Windows)列群益本機(CAPL_LOCAL_ON)與統一(PRES_LOCAL_ON);cx.cap.local* 已刪;交易所磚不預選、點了就進那一家;框頂沒有事實列(權限句在步驟 1、金鑰去向是欄位下那句提示泡;「不經過 AI」那行 Wei 10-21 拿掉)",
      /if \(env !== "local"\) return \[\[CAPITAL, "cap\.venue"\], sp\]\.filter\(Boolean\);/.test(src) && /const sp = SINOPAC_LOCAL_ON \? \["sinopac", "sp\.venue"\] : null;/.test(src) && /group\("tw", "cap\.group\.tw", tw\.map\(/.test(src) && !/go\.hidden = !cloud && CXF\.venue === CAPITAL;/.test(src)
      && !/cx\.cap\.local/.test(src) && !/cx\.cap\.local/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"))
      && /b\.addEventListener\("click", \(\) => cxPick\(L, id\)\);/.test(src)
      && !/cx\.acct\.meta/.test(src + fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"))
      && !/t\("cx\.fact\.perm"\)|cx-facts/.test(src) && /t\(cxPermKey\(venue\)\)/.test(src) && !/cx\.fact\.ai/.test(src));
    ok("接線:選擇策略框沒有 #ps-next、psOpen 不送 pick_gate_lock、外殼不讀 market_gate",
      !/ps-next/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8")) && !/pick_gate_lock/.test(src) && !/market_gate/.test(src)); }
  /* ── 部位表策略名 → 那支的進出場紀錄(spec-0.1.12-pf-strategy-link):落點、不可點的條件、埋點、點下去才發現不在 ── */
  { const vm = require("vm");
    const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return (src.slice(i - 6, i) === "async " ? "async " : "") + src.slice(i, k + 1); } throw new Error("no " + n); };
    const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")), envb = src.slice(src.indexOf("/* ── 視角純邏輯("), src.indexOf("/* ── 視角純邏輯到此"));
    const node = (tag) => ({ tag, className: "", text: "", type: "", tabIndex: 0, on: {}, swapped: null, focused: false, dataset: {},
      addEventListener(k, f) { this.on[k] = f; }, replaceWith(m) { this.swapped = m; }, focus() { this.focused = true; },
      get textContent() { return this.text; }, set textContent(v) { this.text = v; } });
    const ctx = vm.createContext({ document: { createElement: node, activeElement: null }, console, JSON, Object, Array, String, Number, Math });
    vm.runInContext((pure + envb).replace(/^const /gm, "var ") + "\n" + ["trEl", "trDisplay", "trStratName", "trTwNamesWant", "trTwName", "trTwNameEl", "trStratOpen", "trPosKey", "trPosFocusOf", "trPosFocusBack"].map(cutF).join("\n") + `
      var TR = null, RP = { tab: "code", name: null, data: null }, RPC = { tab: "code", name: null }, LOG = [], SEL_OK = true;
      function t(k) { return k; }
      function srSay(s) { LOG.push("say:" + s); }
      function trackFeature(n) { LOG.push("track:" + n); }
      function resFocusHead() { LOG.push("focus"); }
      var TABPOS = { offsetParent: {}, focus() { LOG.push("tabpos"); } };
      function $(id) { return id === "po-h" ? TABPOS : null; }   // 0.1.24:金額在策略組合 › 配置,退路是那一頁的標題
      async function trOpen(tab) { LOG.push("open:" + tab); }
      async function poOpen(tab) { LOG.push("open:" + tab); }
      async function stratSelect(n, f) { LOG.push("local:" + n + ":" + RP.tab + ":" + f); RP.name = SEL_OK ? n : null; RP.data = SEL_OK ? {} : null; }
      async function rpCloudSelect(n, f) { LOG.push("cloud:" + n + ":" + RPC.tab + ":" + f); RPC.name = n; }`, ctx);
    const L = [{ name: "a", displayName: "A 策略", portfolio: false }, { name: "c", displayName: "C 組合", portfolio: true }];
    const cloudSt = (names, code = "OK") => ({ cloud: { code, strategies: names.map((n) => ({ name: n })) } });
    const run = async (bag, n, pre) => { ctx.BAG = bag; vm.runInContext("TR = this.BAG; LOG = []; RP.tab = RPC.tab = 'code'; SEL_OK = true", ctx);
      const el = vm.runInContext(`trStratName(${J(n)})`, ctx); if (pre) pre(); if (el.on.click) await el.on.click(); return { el, log: vm.runInContext("LOG.slice()", ctx) }; };
    ok("落點:Type C(清單上 portfolio)= 回測數據,其他 = 進出場紀錄(沒有回測由 rpTab 退回程式碼)",
      vm.runInContext("trStratTab({ portfolio: true })", ctx) === "bt" && vm.runInContext("trStratTab({ portfolio: false })", ctx) === "tr" && vm.runInContext("trStratTab({})", ctx) === "tr");
    { const r = await run({ env: "local", list: L }, "zz");
      ok("不在清單(被刪、資料夾改名):純文字 span、沒有 click、不送埋點", r.el.tag === "span" && r.el.className === "" && r.el.text === "zz" && !r.el.on.click && r.log.length === 0, J(r)); }
    { const r = await run({ env: "local", list: L }, "a");
      ok("本機一般策略:<button type=button class=pf-strat data-name>、字是顯示名;點了 → 分頁在 select 之前就是 tr、確定打開才送 trade_strat_open、焦點交給標題",
        r.el.tag === "button" && r.el.type === "button" && r.el.className === "pf-strat" && r.el.text === "A 策略" && r.el.dataset.name === "a"
        && J(r.log) === J(["local:a:tr:true", "track:trade_strat_open", "focus"]), J(r.log)); }
    { const r = await run({ env: "local", list: L }, "c");
      ok("本機 Type C:落回測數據", J(r.log) === J(["local:c:bt:true", "track:trade_strat_open", "focus"]), J(r.log)); }
    { const r = await run({ env: "cloud", list: L, st: cloudSt(["a", "c"]) }, "c");
      ok("雲端 Type C:RPC.tab 在 rpCloudSelect 之前就是 bt、不動本機那一袋(雲端照開就送埋點)", J(r.log) === J(["track:trade_strat_open", "cloud:c:bt:true", "focus"]) && vm.runInContext("RP.tab", ctx) === "code", J(r.log)); }
    { const r = await run({ env: "cloud", list: L, st: cloudSt(["a"]) }, "a");
      ok("雲端一般策略:落進出場紀錄", J(r.log) === J(["track:trade_strat_open", "cloud:a:tr:true", "focus"]), J(r.log)); }
    { const bag = { env: "local", list: L.slice() }, r = await run(bag, "a", () => { bag.list = [L[1]]; });
      ok("本機:畫的時候在、點下去那刻清單已經沒有 → 不換頁、不送埋點;原地換成 span(同字、tabIndex -1、拿焦點),唸 res.gone.strat",
        J(r.log) === J(["say:res.gone.strat"]) && !!r.el.swapped && r.el.swapped.tag === "span" && r.el.swapped.text === "A 策略" && r.el.swapped.tabIndex === -1 && r.el.swapped.focused, J(r)); }
    { const r = await run({ env: "cloud", list: L, st: cloudSt(["c"]) }, "a");
      ok("雲端:清單讀到了(code OK)而且沒有這支 → 不在,同上", J(r.log) === J(["say:res.gone.strat"]) && r.el.swapped && r.el.swapped.tag === "span", J(r.log)); }
    { const r = await run({ env: "cloud", list: L, st: cloudSt([], "UNREACH") }, "a");
      ok("雲端:讀不到清單(不是 OK)不下「已刪除」的結論,照開(讀不到由報告頁自己講)", J(r.log) === J(["track:trade_strat_open", "cloud:a:tr:true", "focus"]), J(r.log)); }
    { const r = await run({ env: "local", list: L }, "a", () => vm.runInContext("SEL_OK = false", ctx));
      ok("稽核 C2 本機:清單說在、stratSelect 讀不到 → 回「部位」、唸 res.gone.strat、焦點給部位分頁鈕;不送埋點、不聚焦標題",
        J(r.log) === J(["local:a:tr:true", "open:cfg", "say:res.gone.strat", "tabpos"]), J(r.log)); }
    { // 稽核 S1:輪詢重畫前後焦點
      // 元素替身:class、dataset、停用、是不是在 [hidden] 裡(儲存列收起)
      const el = (cls, ds, o = {}) => ({ cls, classList: { contains: (c) => cls.split(" ").includes(c) }, dataset: ds || {}, disabled: !!o.disabled,
        closest: (q) => (q === "[hidden]" && o.hidden ? {} : null), focus() { ctx.LOG.push("focus:" + (this.dataset.name || this.dataset.fk || cls)); } });
      const box = (kids) => ({ contains: (a) => kids.includes(a), querySelectorAll: (q) => (q === ".pf-strat, [data-fk]" ? kids.filter((k) => k.classList.contains("pf-strat") || !!k.dataset.fk) : []) });
      const of = (act, b) => { ctx.document.activeElement = act; ctx.B = b; return vm.runInContext("trPosFocusOf(this.B)", ctx); };
      const back = (b, n) => { ctx.B = b; ctx.N = n; vm.runInContext("LOG = []; trPosFocusBack(this.B, this.N)", ctx); return vm.runInContext("LOG.slice()", ctx); };
      const a1 = el("pf-strat", { name: "a" }), inp = el("amt-in"), sv1 = el("btn-fill", { fk: "save" }), pk1 = el("pf-act", { fk: "pick" }), tip1 = el("label tr-tipb", { fk: "tip:策略" });
      const b1 = box([a1, inp, sv1, pk1, tip1]), outside = el("pf-strat", { name: "a" });
      ok("稽核 S1 / 表外鈕:重畫前記下焦點在這個面板裡的哪一顆(策略名、儲存、選擇策略、區段說明鈕);輸入框、表外、沒焦點都不記",
        of(a1, b1) === "strat:a" && of(sv1, b1) === "fk:save" && of(pk1, b1) === "fk:pick" && of(tip1, b1) === "fk:tip:策略"
        && of(inp, b1) === null && of(outside, b1) === null && of(null, b1) === null);
      const a2 = el("pf-strat", { name: "a" }), c2 = el("pf-strat", { name: "c" }), sv2 = el("btn-fill", { fk: "save" }), rv2 = el("pf-cancel", { fk: "revert" });
      ok("稽核 S1 / 表外鈕:重畫後還給同一顆(策略名同名、儲存還給儲存);沒記就不動焦點",
        J(back(box([c2, a2, rv2, sv2]), "strat:a")) === J(["focus:a"]) && J(back(box([c2, a2, rv2, sv2]), "fk:save")) === J(["focus:save"])
        && J(back(box([c2, a2, rv2, sv2]), "fk:revert")) === J(["focus:revert"]) && J(back(box([c2, a2]), null)) === "[]");
      ok("稽核 S1 / 表外鈕:找不到、停用、或在收起的儲存列裡 → 部位分頁鈕(不聚焦按不到的鈕)",
        J(back(box([c2]), "strat:a")) === J(["tabpos"]) && J(back(box([el("btn-fill", { fk: "save" }, { disabled: true })]), "fk:save")) === J(["tabpos"])
        && J(back(box([el("btn-fill", { fk: "save" }, { hidden: true })]), "fk:save")) === J(["tabpos"]) && J(back(box([c2]), "fk:save")) === J(["tabpos"]));
      ok("稽核 S1 / 表外鈕 接線:trPaintPos 在 trShould 之後、清空之前記,整張畫完才還;沒有改成「焦點在鈕上就不重畫」;"
        + "選擇策略、還原、儲存、區段說明鈕都帶 data-fk",
        /if \(!trShould\("cfg", box, data\)\) return;\n\s*const refocus = trPosFocusOf\(box\);\n\s*box\.textContent = "";/.test(cutF("poPaintCfg"))
        && /box\.appendChild\(poSigTable\(r, stored, states, "cfg"\)\);\n\s*\}\n\s*trPosFocusBack\(box, refocus, \$\("po-h"\)\);\n\}$/.test(cutF("poPaintCfg"))
        && !/pf-strat|BUTTON/.test(cutF("trShould"))
        && /b\.id = "tr-pick"; b\.dataset\.fk = "pick";/.test(src) && /rv\.dataset\.fk = "revert";/.test(src) && /sv\.dataset\.fk = "save";/.test(src)
        && /b\.dataset\.fk = "tip:" \+ text;/.test(cutF("trTipLabel"))); }
    ok("接線:金額表名字那一格走 trStratName(其餘三樣不動)",
      /const first = trEl\("td", "key"\);\n\s*first\.appendChild\(trStratName\(n\)\);\n[^\n]*\n\s*if \(isC \|\| market\) \{ if \(!isC && \(usNo \|\| ntb\)\) noAutoTag\(\); else first\.appendChild\(trEl\("span", "mkt-tag"/.test(src)); }
  /* ── 查證 #1 同類:群益口數在下單紀錄、總覽事件、表下單位那一行(同網頁 :15140、:16054)── */
  { const vm = require("vm");
    const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
    const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此"));
    const consts = ["tr2", "trMD", "trRouteSig"].map((c) => src.match(new RegExp("^const " + c + " = [^\\n]*", "m"))[0].replace(/^const /, "var ")).join("\n");
    const node = (tag) => ({ tag, id: "", className: "", kids: [], text: "", attrs: {}, title: "", dataset: {}, style: {}, classList: { add() {}, remove() {}, contains: () => false }, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); },
      setAttribute(k, v) { this.attrs[k] = v; }, on: {}, addEventListener(e, f) { this.on = Object.assign({}, this.on, { [e]: f }); }, get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
    const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
    const hist = node("div");
    const ctx = vm.createContext({ SINOPAC_LOCAL_ON: true, trScopeAcct: () => null, document: { createElement: node, createDocumentFragment: () => node("#frag"), body: node("body"), addEventListener() {} }, window: { addEventListener() {} }, Date, Math, JSON, Array, Object, Number, String, isFinite, console,
      $: (id) => (id === "tr-hist" ? hist : null), t: (k, v) => (v ? k + "|" + JSON.stringify(v) : k), LANG: "zh", CX_VENUES: {}, PAPER: "paper", trShould: () => true, trUnit: () => "TWD", trSetTab: (tab, focus) => { ctx.tabbed = [tab, focus]; } });
    // 事件列的策略段(trEvStrat 與名稱規則),0.1.46
    const labels = src.slice(src.indexOf("/* 事件列上的策略名稱"), src.indexOf("\n\n/* ── 開/關視圖")).replace(/^const /gm, "var ");
    vm.runInContext(pure.replace(/^const /gm, "var ") + "\n" + consts + "\n" + labels + "\n" + src.slice(src.indexOf("const TR_EV_P1 = ["), src.indexOf("function trOvEvents(")).replace(/^const /gm, "var ")
      + src.match(/^let trHistTipEl = [^\n]*/m)[0].replace(/^let /, "var ") + "\n"
      + ["trEl", "trSec", "trFmt", "trFmtPrice", "trStamp", "trHM", "trTwDay", "trReport", "trDisplay", "trStratName", "trVenueLabel", "trTxfSymInto", "trOrderContract", "trOrderLotsQty", "trWithUnit", "trPosKey", "trPosFocusOf", "trHistTipBox", "trHistTipShow", "trHistTipHide", "trHistTipBtn", "trPaintHist", "trTwNamesWant", "trTwName", "trTwNameEl", "trOvFills", "trBook", "trLivePositions", "trOrderErrText", "trVenueKind", "trTwBroker", "trOvEvents", "trOvFew", "trOvDays", "trOvFrom", "trWholeSt", "trWholeReport", "trStopCut", "trUbSay", "trUbApp", "trPadLatin", "trTidyZh"].map(cutF).join("\n") + "\nvar CAPITAL = \"capital\";", ctx);
    const now = Math.floor(Date.now() / 1000);
    const CAP = { ts: now - 60, action: "BUY", symbol: "TX2610", exchange: "capital", signed_diff: 2, legs: [{ executed_qty: 2, fill_price: 23000 }] };
    const CAP_SPEC = { ts: now - 50, action: "SELL", symbol: "TMF", exchange: "paper", asset_spec: { type: "futures_contracts", contract_value: 10 }, signed_diff: -3, legs: [] };
    const BTC = { ts: now - 40, action: "BUY", symbol: "BTCUSDT", exchange: "okx", signed_diff: 500, legs: [{ executed_qty: 0.005, fill_price: 100000 }] };
    const paintHist = (orders) => { ctx.TR = { st: { report: { orders } }, list: [], ov: { days: 7, ui: [], uiErr: false } }; hist.textContent = ""; vm.runInContext("TR = this.TR; trPaintHist()", ctx); return flat(hist); };
    ok("下單紀錄判口數單(同網頁 lotBased):futures_contracts 或群益;群益解析代碼 → 台指期代號查點值;單上有點值優先",
      vm.runInContext("trOrderLots({ exchange: 'capital' }) && trOrderLots({ asset_spec: { type: 'futures_contracts' } }) && !trOrderLots({ exchange: 'okx' }) && !trOrderLots(null)", ctx)
      && vm.runInContext("[trCapitalCanon('MTX2610'), trCapitalCanon('TX2610'), trCapitalCanon('TM2610'), trCapitalCanon('TXF'), trCapitalCanon('MXF')].join()", ctx) === "MXF,TXF,TMF,TXF,MXF"
      && vm.runInContext("trOrderCv({ symbol: 'MTX2610' }) === 50 && trOrderCv({ symbol: 'TX2610', asset_spec: { contract_value: 7 } }) === 7 && trOrderCv({ symbol: 'BTCUSDT' }) === null", ctx));
    { const all = paintHist([CAP, CAP_SPEC, BTC]), amts = all.filter((n) => n.className === "amt mono");
      // 畫的順序是新到舊:BTC、CAP_SPEC、CAP
      const [b, spec, cap] = amts;
      ok("下單紀錄:群益單寫「N 口」(.ccy.lots、不是帳戶幣),名目市值收 title(口×成交點×點值 TWD);asset_spec 口數單同樣寫口、沒成交不掛 title;加密單照舊帳戶幣",
        cap.textContent === "2tr.lotsUnit" && cap.kids[0].className === "ccy lots" && cap.title === 'tr.orderNotional|{"amount":"9,200,000 TWD"}'
        && spec.textContent === "3tr.lotsUnit" && spec.title === "" && b.textContent === "500TWD" && b.kids[0].className === "ccy", J(amts.map((a) => [a.textContent, a.title])));
      ok("下單紀錄:有錢的單 → 表下單位那一行照出", all.some((n) => n.className === "pf-foot unit-note")); }
    { // 月份合約:富邦、統一是 MXFA7,群益是 MTX2608;三種商品都寫商品名,後面帶合約代碼
      const L = (symbol, exchange, contract) => ({ ts: now - 60, action: "BUY", symbol, exchange, signed_diff: 1, asset_spec: { type: "futures_contracts", contract_value: 10 }, legs: [{ sent_qty: 1, executed_qty: 1, fill_price: 23000, ...(contract ? { resolved_symbol: contract } : {}) }] });
      const name = (o) => { const row = paintHist([o]).find((n) => n.className === "pf-log-row"); return row.kids[2].textContent; }, got = [L("TXF", "fubon", "TXFA7"), L("MXF", "fubon", "MXFA7"), L("TMF", "fubon", "TMFA7"), L("MXF", "president", "MXFJ6"), L("MXF", "capital", "MTX2608"), L("MXF", "fubon")].map(name);
      const want = [["txf", "TXFA7"], ["mxf", "MXFA7"], ["tmf", "TMFA7"], ["mxf", "MXFJ6"], ["mxf", "MTX2608"], ["mxf", ""]].map(([k, c]) => "tr.txfProd." + k + (c ? "（" + c + "）" : "") + "tr.mkt.fut");
      ok("下單紀錄:台指期三種商品、各家的月份代碼都寫商品名", J(got) === J(want), J(got)); }
    { // 只有開頭跟台指期一樣的代號照一般的單寫:單位、名稱、名目市值都不換;沒寫交易所的舊列也一樣
      const L = (symbol, o) => Object.assign({ ts: now - 60, action: "BUY", symbol, exchange: "okx", signed_diff: 500, legs: [{ executed_qty: 2, fill_price: 200 }] }, o);
      const cell = (o) => { const row = paintHist([o]).find((n) => n.className === "pf-log-row"), a = flat(row).find((n) => /^amt/.test(n.className)); return [row.kids[2].textContent, a.textContent, (a.title || "").split("|")[0]]; };
      const plain = ["TXNUSDT", "TMUSUSDT"].flatMap((x) => [cell(L(x)), cell(L(x, { exchange: undefined }))]);
      ok("下單紀錄:TXNUSDT、TMUSUSDT 寫原代號與金額,不當台指期", J(plain) === J(["TXNUSDT", "TXNUSDT", "TMUSUSDT", "TMUSUSDT"].map((x) => [x + "tr.mkt.swap", "400TWD", "tr.orderTarget"])), J(plain));
      const lots = ["TXFA7", "MXFA7", "TMFA7", "CDFA7"].map((x) => cell(L(x, { exchange: "fubon", signed_diff: 2, asset_spec: { type: "futures_contracts" } }))), old = ["TXFA7", "MXFA7", "TMFA7", "TX2610", "MTX00", "TM0000"].map((x) => vm.runInContext("[trOrderLots({ symbol: " + J(x) + " }), trOrderCv({ symbol: " + J(x) + " })].join()", ctx));
      ok("下單紀錄:月份合約寫口數與商品名(個股期貨寫代號);舊列沒有交易所、沒有點值時照代碼認得出來",
        J(lots.map((c) => c.slice(0, 2))) === J(["tr.txfProd.txf（TXFA7）", "tr.txfProd.mxf（MXFA7）", "tr.txfProd.tmf（TMFA7）", "CDFA7"].map((n) => [n + "tr.mkt.fut", "2tr.lotsUnit"])) && J(old) === J(["true,200", "true,50", "true,10", "true,200", "true,50", "true,10"]), J([lots, old])); }
    ok("代號換台指期只認整個代碼:部位、補齊、關閉部位的列都走這一支", ["TXNUSDT", "TMUSUSDT", "TXNUSDT@spot", "TXN", "TMUS", "TXO22000J6", "MTXUSDT"].every((x) => vm.runInContext("trTxfSpec(trCapitalCanon(" + J(x) + ")) === null && trCapitalCanon(" + J(x) + ") === " + J(x.replace("@spot", "")), ctx))
      && vm.runInContext('["TXFR1", "TXFA7", "MXFA7", "TMFA7", "TX00", "MTX00", "TM0000", "MTX2608"].map(trCapitalCanon).join()', ctx) === "TXF,TXF,MXF,TMF,TXF,MXF,TMF,MXF");
    ok("下單紀錄:全是口數單 → 表下「金額單位」那一行不出(沒有對象)", !paintHist([CAP, CAP_SPEC]).some((n) => n.className === "pf-foot unit-note"));
    /* ── spec-0.1.19 §1:成交列移出事件、標題列右側「成交 N 筆 · 看交易歷史」、一天一組 .ev-group ── */
    { const paintEv = (report, days = 7, o = {}) => { ctx.TR = { st: { report }, list: [], ov: { days, ui: [], uiErr: false, curve: { curve: [] }, ...o } }; ctx.tabbed = null; return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)); };
      const err = { ts: now - 30, symbol: "BTCUSDT", error: "boom" };
      const all = paintEv({ orders: [CAP, BTC], order_errors: [err] }), rows = all.filter((n) => n.className === "ev-row").map((r) => r.textContent);
      ok("§1.1 事件不含成交列:買進／賣出不出現在 .ev-row;下單失敗(order_error)照列", !rows.some((x) => /tr\.buy|tr\.sell|TX2610|500TWD/.test(x)) && rows.length === 1 && /tr\.ov\.evErr/.test(rows[0])
        && !/trOrdersShown\(r\)\.forEach/.test(cutF("trOvEvents")), J(rows));
      { // 收盤後按的全部平倉延到開盤／開盤前按啟動下單取消延後:一般字中性句(台股、台指期各自),不是紅字下單失敗
        const dfr = [{ ts: now - 29, symbol: "2330@spot", exchange: "paper", error: "close-all: 台股休市中,開盤後第一輪平倉", kind: "market_closed_deferred" },
          { ts: now - 28, symbol: "TMF", exchange: "president", error: "close-all: 台指期休市中,開盤後第一輪平倉", kind: "market_closed_deferred" },
          { ts: now - 27, symbol: "2330@spot,2317@spot", exchange: "paper", error: "close-all: 開盤前已按啟動下單,延後的台股平倉取消,改照策略目標下單" },
          { ts: now - 26, symbol: "TMF", exchange: "capital", error: "close-all: 機器重開後按了啟動下單(重開後要按它才會恢復下單),延後的台指期平倉一併取消,改照策略目標下單" },
          { ts: now - 25, symbol: "TMF", exchange: "capital", error: "close-all: 台指期現在不收單,開盤後再按一次全部平倉" }];
        ok("取消延後:記在 paper 的台指期代號也說台指期", vm.runInContext("trCloseDeferred({ symbol: 'TMF', exchange: 'paper', error: 'close-all: 開盤前已按啟動下單,延後的台指期平倉取消' }).title", ctx) === "tr.ov.evDeferCancelFut"
          && vm.runInContext("trCloseDeferred({ symbol: '2330@spot', exchange: 'paper', kind: 'market_closed_deferred' }).title", ctx) === "tr.ov.evDeferStock");
        const evAll = paintEv({ order_errors: dfr }), evRows = evAll.filter((n) => n.className === "ev-row").map((r) => r.textContent);
        const want = ["tr.ov.evErr", "tr.ov.evDeferCancelFut TMF — tr.ov.evDeferCancelNote", "tr.ov.evDeferCancelStock 2330, 2317 — tr.ov.evDeferCancelNote",
          "tr.ov.evDeferFut TMF", "tr.ov.evDeferStock 2330"];
        ok("全部平倉延到開盤／取消延後:中性句、台股台指期各自;要再按一次的照舊下單失敗",
          evRows.length === 5 && want.every((w, i) => evRows[i].includes(w)) && evRows.slice(1).every((r) => !/tr\.ov\.evErr/.test(r))
          && !evAll.some((n) => n.className === "err" && /tr\.ov\.evDefer/.test(n.textContent)), J(evRows));
        // 平倉沒成交、帳戶也讀不到部位(unseen):自己的標題與附註,不叫下單失敗、不印機器那句;有拒單原因也一樣
        { const one = (o) => paintEv({ orders: [], order_errors: [{ ts: new Date(Date.now() - 60e3).toISOString().replace("Z", ""), symbol: "BTCUSDT", exchange: "binance", error: "機器那句", ...o }] }).filter((n) => n.className === "ev-row").map((r) => r.textContent).join();
          const got = [one({ unseen: true }), one({ unseen: true, error: "[order_reject:insufficient_margin] x" }), one({})];
          ok("平倉沒成交、讀不到部位:事件列自己的標題與附註;沒帶 unseen 的照舊", got.slice(0, 2).every((x) => x.includes("tr.ov.evCloseUnfilled BTCUSDT — tr.ov.evCloseUnfilledNote") && !/tr\.ov\.evErr|機器那句|tr\.err\./.test(x)) && got[2].includes("tr.ov.evErr BTCUSDT — 機器那句"), J(got));
          // 下單方式沒做完、平倉沒成功而部位還在:自己的標題與附註(字在 check_shell_order_words.js);認不得的值照舊
          const w = [one({ exec_style: "chase", exec_filled: true }), one({ still_booked: "refused", error: "[order_reject:below_min_size] x" })], old = [one({ exec_style: "x", exec_filled: true }), one({ still_booked: "part" })];
          const MR = "[order_reject:insufficient_margin] x", cx = ctx.CX_VENUES; ctx.CX_VENUES = { binance: { label: "Binance" } };
          const why = ["entry", "reduce"].map((leg) => one({ exec_style: "custom", exec_filled: false, leg, error: MR })); ctx.CX_VENUES = cx;
          ok("…沒做完的寫出認得的原因:保證金不夠帶上怎麼修(marginLev),進場、減碼一樣", why.every((x) => /xw\.custom BTCUSDT — .*r\.err\.marginLev.*。xw\.none/.test(x)) && !/insufficient_margin/.test(why.join()), J(why));
          const at = new Date(Date.now() - 60e3).toISOString().replace("Z", ""), mine = [["long", 10], ["short", 10], ["long", 100]].map(([side, size]) => paintEv({ orders: [], reconciler: { alive: true }, self_ledger: true,
            last_reconcile: { ts: at, target: {}, actual: { BTCUSDT: { side, size } }, ledger: { BTCUSDT: { side: "long", size: 50 } } }, order_errors: [{ ts: at, symbol: "BTCUSDT", exchange: "binance", error: "機器那句", still_booked: "refused" }] }).filter((n) => n.className === "ev-row").map((r) => r.textContent).join());
          ok("平倉沒成功、帳戶剩他自己的(同方向、反方向、比帳本大):事件列寫原因、會再試,不叫他去平", mine.every((x) => /xw\.booked BTCUSDT — xw\.refused ?xw\.again$/.test(x)), J(mine));
          // Blave 自己先不送的單:標題、原因、怎麼處理,後面不接標的;修好以後只留一句、一般色(哪一句在 check_shell_route_held.js)
          const RH = { route_held: "entry", route_old: "okx", route_now: "binance", route_symbols: ["BTCUSDT"], route_strategies: ["a"], count: 2 }, ago = (m) => new Date(Date.now() - m * 60000).toISOString().replace("Z", ""), pick = (rows) => paintEv({ orders: [], order_errors: rows }).filter((n) => n.className === "ev-row").map((n) => { const b = flat(n).find((x) => x.className === "body"); return b.kids[0].className + "|" + b.textContent; });
          const R1 = { ts: ago(1), symbol: "BTCUSDT", exchange: "binance", error: "機器那句", ...RH }, R2 = { ...R1, ts: ago(60) }, rh = [pick([R1]), pick([R2]), pick([{ ...R2, route_symbols: ["BTCUSDT", "ETHUSDT"] }]), pick([R2, { ...R1, symbol: "BTCUSDT,ETHUSDT", silent: true }]), pick([{ ...R1, route_now: "paper", route_old: undefined }])];
          ok("先不送的單:事件列整句、紅字;修好以後只留一句、只有一個標的才接代號;標的變了另寫的那列不再畫一次;模擬是一般色", J(rh) === J([["err|rh.bare ×2 — rh.notrh.doWalk"], ["hl|rh.doneEntry ×2 BTCUSDT"], ["hl|rh.doneEntry ×2"], ["err|rh.bare ×2 — rh.notrh.doWalk"], ["hl|rh.entry ×2 — rh.brokenEntryrh.doAsk"]]), J(rh));
          { const t0 = ctx.t; ctx.t = (k, v) => (["xw.filled", "xw.noneOff", "xw.filledOff", "rh.doWalk"].includes(k) ? "到 A › B → C 看" : t0(k, v)); const nb = [one({ exec_style: "chase", exec_filled: true }), pick([R1]).join(), one({ exec_style: "custom", exec_filled: false, error: MR })]; ctx.t = t0;
            ok("事件列的附註:路徑的 › → 前面是不斷行空格,不會自己落到行首", nb.every((x) => x.includes("到 A\u00a0› B\u00a0→ C 看")), J(nb)); }
          ok("沒做完、平倉沒成功:事件列換標題與附註,不叫下單失敗;認不得的值照舊", w[0].includes("xw.chase BTCUSDT — xw.filled") && w[1].includes("xw.booked BTCUSDT — xw.refused") && !/tr\.ov\.evErr|tr\.err\.|機器那句/.test(w.join()) && old.every((x) => x.includes("tr.ov.evErr BTCUSDT — 機器那句")), J([w, old])); }
        // 設計稽核 0153 #2:延後那列的附註重述標題(copy #8),事件列不帶;取消那列講原因,照帶
        ok("延後那兩列事件列不帶附註(標題已講等開盤);取消那兩列照帶", evRows.slice(3).every((r) => !/tr\.ov\.evDeferNote|—/.test(r))
          && evRows.slice(1, 3).every((r) => r.includes("— tr.ov.evDeferCancelNote")), J(evRows)); }
      { // Hyperliquid 三型(designer close-rows-review-2026-12-23 §9.1–§9.3);句子跟網頁逐字比在 check_web_desktop_parity.js
        const V = "0x" + "ab".repeat(20), H = { venue: "hyperliquid" }, JAN20 = Date.UTC(2027, 0, 19, 16, 30);   // 台灣 1 月 20 日 00:30
        const RS = { exchange: "hyperliquid", reason: "resumed", error: "close-all: 沒有平倉：中途按了「啟動下單」。 / Not closed: trading was started midway." };
        const all = paintEv({ events: [{ id: 1, ts: now - 1, type: "hl_vault_deposit", payload: { ...H, usdc: 1234.5, vault: V } }, { id: 2, ts: now - 2, type: "hl_vault_deposit", payload: { ...H, usdc: null, vault: "<b>" } },
          { id: 3, ts: now - 3, type: "broker_cert_expiring_live", payload: { ...H, stage: "expired", not_after: JAN20 } }, { id: 4, ts: now - 4, type: "broker_cert_expiring", payload: { ...H, stage: "31d", not_after: JAN20 } }],
          order_errors: [{ ...RS, ts: now - 5, symbol: "*" }, { ...RS, ts: now - 6, symbol: "BTCUSDT" }, { ...RS, ts: now - 7, symbol: "ETHUSDT", reason: undefined }] });
        const got = all.filter((n) => n.className === "ev-row").map((r) => { const b = r.kids.find((k) => k.className === "body"); return [b.kids[0].className, b.textContent, (flat(b).find((n) => n.className === "dim") || {}).title || ""]; });
        ok("金庫存入 P1(讀不到金額只留後句、地址放提示)、錢包到期照帳戶有沒有配錢 P1／P2、中途按了啟動下單一般字且不印 *;沒帶原因的平倉列照舊紅", J(got.slice(0, 6)) === J([
          ["err", 'tr.ov.evHlVault — tr.ov.evHlVaultNote|{"usdc":"1,234.50"}', 'tr.ov.evHlVaultTip|{"vault":"' + V + '"}'], ["err", "tr.ov.evHlVault — tr.ov.evHlVaultNoteNoAmt", ""],
          ["err", "tr.ov.evCertExpired — tr.ov.evCertExpiredNote", ""], ["hl", got[3] && got[3][1], ""],
          ["", "tr.ov.evUnconfirmedCloseAll — tr.ov.evResumedMidwayNote", ""], ["", "tr.ov.evUnconfirmedCloseAll BTCUSDT — tr.ov.evResumedMidwayNote", ""]])
          && /^tr\.ov\.evCertSoon/.test(got[3][1]) && got[6][0] === "err", J(got));
        const T0 = ctx.t, STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")(),
          days = ["zh", "en"].map((l) => { ctx.t = (k, v) => Object.entries(v || {}).reduce((s, [n, x]) => s.split("{" + n + "}").join(x), STR[l][k]); return vm.runInContext("[trTwDay(" + JAN20 + "), trTwDay(null), trTwDay(1e20), trTwDay('x')].join('|')", ctx); }); ctx.t = T0;
        ok("到期日照台灣那一天(中英文各自的寫法);讀不出來整句不出", J(days) === J(["1 月 20 日|||", "Jan 20|||"]), J(days));
        ok("金庫金額:整數不帶小數、有小數兩位、不到一分與不是數字當讀不到", vm.runInContext("[500, 1234.5, 0.004, 0, null, '5', NaN].map((x) => String(trHlUsdc(x))).join()", ctx) === "500,1,234.50,null,null,null,null,null"); }
      { // 成員離開團隊(designer team-leave-copy §2):keys = 那台有沒有連接真的交易所,沒帶(讀不到)照 P1;級別同 api agent_events.level_for
        const L = (s, o, lv) => ({ ts: now - s, type: "team_member_left", data: { member: "<b>Amy</b>", team: "T1", membership: 9, ...o }, ...(lv ? { level: lv } : {}) });
        const show = (evs) => paintEv({}, 7, { uiAt: 1, ui: evs }).filter((n) => n.className === "ev-row").map((r) => { const b = r.kids.find((k) => k.className === "body"); return [b.kids[0].className, b.textContent]; });
        { const tm = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "team.js"), "utf8"); vm.runInContext(/^const TEAM_NAME_MAX = .*$/m.exec(tm)[0] + "\n" + /^function teamClean\(.*$/m.exec(tm)[0], ctx); }   // 名字的清理用真的那支
        const HEAD = 'tr.ov.evTeamLeft|{"member":"<b>Amy</b>"}', red = ["err", HEAD + " — tr.ov.evTeamLeftNote"], blue = ["hl", HEAD], evs = (lv) => [L(1, { keys: true }, lv && "P1"), L(2, {}, lv && "P1"), L(3, { keys: false }, lv && "P2")];
        ok("成員離開:有金鑰、讀不到是 P1 帶換金鑰那句,沒有金鑰是 P2 只講誰離開;api 沒帶級別時自己判的一樣", [true, false].every((lv) => J(show(evs(lv))) === J([red, red, blue])), J([show(evs(true)), show(evs(false))]));
        const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")(), T0 = ctx.t;
        const said = ["zh", "en"].map((l) => { ctx.t = (k, v) => Object.entries(v || {}).reduce((x, [n, y]) => x.split("{" + n + "}").join(y), S[l][k] || k); const r = [show([L(1, { keys: true })]), show([L(1, { member: undefined, keys: true })])]; ctx.t = T0; return r; });
        ok("成員離開:兩語照定稿、名字原樣當字;沒帶名字寫 —、列照出(同網頁)", J(said) === J([[[["err", "<b>Amy</b> 離開了團隊 — 對方可能看過交易所金鑰原文，請到各交易所換新金鑰。"]], [["err", "— 離開了團隊 — 對方可能看過交易所金鑰原文，請到各交易所換新金鑰。"]]], [[["err", "<b>Amy</b> left your team — They may have read your exchange API keys. Create new keys at each exchange."]], [["err", "— left your team — They may have read your exchange API keys. Create new keys at each exchange."]]]]), J(said)); }
      { // 台灣券商的平倉單查到沒成交、部位還在(close_unconfirmed 補 still_open,沒有 released)
        const CU = { ts: now - 50, symbol: "TMF", symbols: "TMF", exchange: "president", kind: "close_unconfirmed", reason: "no_report", error: "x" };
        const H = { halt: { halted: true } }, AT = (now - 40) * 1000, show = (o, rep = H, ui = []) => paintEv({ ...rep, order_errors: [{ ...CU, still_open_at: AT, ...o }] }, 7, { uiAt: 1, ui }).filter((n) => n.className === "ev-row" && /TMF/.test(n.textContent)).map((r) => { const b = r.kids.find((k) => k.className === "body"); return [b.kids[0].className, b.textContent]; })[0];
        const got = show({ still_open: true }), old = show({}), odd = show({ still_open: 1 });
        ok("close_unconfirmed 帶 still_open:事件列講查到沒成交、部位還在(紅字);沒帶或不是 true 照舊", got[0] === "err" && /^tr\.ov\.evUnconfirmedReleased TMF.*— tr\.ov\.evUnconfirmedReleasedCloseAllOpen$/.test(got[1]) && !/evUnconfirmedReleased/.test(old[1]) && J(odd) === J(old), J([got, old]));
        const NONE = /^tr\.ov\.evUnconfirmedReleased TMF.*— tr\.ov\.evUnconfirmedReleasedCloseAllNone$/, none = (x) => x[0] === "" && NONE.test(x[1]);
        ok("…又在下單了、讀不到、停的是別的帳戶、之後啟動過 → 只講沒有成交、一般字;只停那個帳戶也算停著", none(show({ still_open: true }, { halt: { halted: false } })) && none(show({ still_open: true }, {})) && none(show({ still_open: true }, { trade_accounts: [{ id: "okx", halt: { halted: true } }] })) && none(show({ still_open: true }, H, [{ type: "resume", ts: now - 20 }]))
          && /CloseAllOpen$/.test(show({ still_open: true }, { trade_accounts: [{ id: "president", halt: { halted: true } }] })[1]));
        { const P = { still_open: true, part_filled: true }, GO = [{ type: "resume", ts: now - 20 }], got = [show(P), show(P, H, GO), show(P, {})], tail = (x) => x[0] + "|" + x[1].split("Released").pop();
          ok("…平倉單已成交幾口(part_filled):說其餘的沒有成交、部位還在(紅字);之後啟動過、又在下單了只說其餘的,一般字;不是 true 跟沒帶一樣;還沒查到結果的第一句寫已成交一部分", J(got.map(tail)) === J(["err|CloseAllRestOpen", "|NoneRestHalted", "|NoneRestHalted"])
            && [1, "true", false, null].every((v) => J(show({ still_open: true, part_filled: v })) === J(show({ still_open: true }))) && /evCloseNoReportPart/.test(show({ part_filled: true })[1]) && !/Part/.test(show({ part_filled: 1 })[1]), J(got)); }
        // 停車的單查到結果(released):有成交、沒成交兩句,收掉後只講結果
        { const RL = { ts: now - 60, symbol: "BTCUSDT", exchange: "okx", kind: "order_unconfirmed", park_id: "p1", close_all: true, released: true, released_at: new Date(AT).toISOString().replace("Z", "") }, go = [{ type: "resume_wait", ts: now - 20 }];
          const two = (ui, o) => [{ filled: false, still_open: true }, { filled: true }].map((x) => { const b = paintEv({ ...H, order_errors: [{ ...RL, ...x, ...o }] }, 7, { uiAt: 1, ui }).find((n) => n.className === "ev-row" && /BTCUSDT/.test(n.textContent)).kids.find((k) => k.className === "body"); return b.kids[0].className + "|" + b.textContent.split("CloseAll")[1]; });
          ok("查到結果的平倉單:停著、之後沒動過 → 留著動作句;啟動過、列上沒有查到的時間 → 只講結果,紅字退成一般字", J(two([])) === J(["err|Open", "|Filled"]) && [two(go), two([], { released_at: undefined })].every((x) => J(x) === J(["|None", "|FilledOnly"])), J([two([]), two(go), two([], { released_at: undefined })]));
          { const rel = (ui, o, rep = H) => paintEv({ ...rep, order_errors: [{ ...RL, filled: false, still_open: true, part_filled: true, ...o }] }, 7, { uiAt: 1, ui }).filter((n) => n.className === "ev-row").map((n) => n.kids.find((k) => k.className === "body")).filter((b) => /BTCUSDT/.test(b.textContent)).map((b) => b.kids[0].className + "|" + b.textContent.split("Released").pop())[0];
            const got = [rel([]), rel(go), rel([], { still_open: undefined }), rel([], {}, { halt: { halted: true, unexplained: [{ park_id: "p9", venue: "okx", symbol: "X" }] } }), rel([], { filled: true }), rel([], { part_filled: 1 })];
            ok("…平倉單已成交幾口(part_filled):要他平的說其餘的、部位還在(紅字);啟動過、部位沒說還在、對不上帳只說其餘的沒有成交;有成交、不是 true 照舊", J(got) === J(["err|CloseAllRestOpen", "|NoneRestHalted", "|NoneRestHalted", "|NoneRestHalted", "|CloseAllFilled", "err|CloseAllOpen"]), J(got)); }
          // 新倉在全部平倉之後才查到成交(after_close_all):停著、之後沒動過 → 叫他自己平;停著時一般的列不說恢復開倉
          const ent = (o, rep = H, ui = []) => { const b = paintEv({ ...rep, order_errors: [{ ...RL, close_all: undefined, exchange: "sinopac", symbol: "TMF", filled: true, ...o }] }, 7, { uiAt: 1, ui }).filter((n) => n.className === "ev-row").map((n) => n.kids.find((k) => k.className === "body")).find((x) => /TMF/.test(x.textContent)); return b.kids[0].className + "|" + b.textContent.split("Released").pop(); };
          ok("全部平倉之後新倉才成交:停著叫他自己平(紅字);啟動過、對不上帳只講結果;停著時不說恢復開倉", J([ent({ after_close_all: true }), ent({ after_close_all: true }, H, go), ent({ after_close_all: true }, { halt: { halted: true, unexplained: [{ park_id: "p9", venue: "sinopac", symbol: "TMF" }] } }), ent({}), ent({ filled: false }), ent({}, {}), ent({ filled: false }, {})])
            === J(["err|CloseAllFilled", "|CloseAllFilledOnly", "|CloseAllFilledOnly", "|CloseAllFilledOnly", "|CloseAllNone", "|Filled", "|None"]), J([ent({ after_close_all: true }), ent({ after_close_all: true }, H, go), ent({}), ent({ filled: false }), ent({}, {})]));
          { const part = { filled: false, part_filled: true }, got = [ent(part, {}), ent(part), ent({ ...part, filled: true }, {}), ent({ ...part, closed_apart: true }, {}), ent({ ...part, closed_apart: true }), ent({ filled: false, closed_apart: true }, {}), ent({ ...part, part_filled: 1 }, {})];
            ok("新倉已成交幾口、其餘查到沒成交(part_filled):只說其餘的沒有成交,停著、或同標的還有新倉在等(closed_apart)時不說恢復開倉;有成交、一口都沒成交的平倉、不是 true 照舊",
              J(got) === J(["|NoneRest", "|NoneRestHalted", "|Filled", "|NoneRestHalted", "|NoneRestHalted", "|CloseApart", "|None"]), J(got)); }
          { const row = (o, rep = H, ui = []) => { const b = paintEv({ ...rep, order_errors: [{ ...RL, close_all: undefined, released: undefined, exchange: "sinopac", symbol: "TMF", ...o }] }, 7, { uiAt: 1, ui }).filter((n) => n.className === "ev-row").map((n) => n.kids.find((k) => k.className === "body")).find((x) => /TMF|fb\.prod\.tmf/.test(x.textContent)); return b.kids[0].className + "|" + b.textContent; };
            const un = [row({ released: true, filled: false, unsure: true }), row({ released: true, filled: false, unsure: true, close_waits: true, close_waits_short: true })];
            ok("停住過、之後沒有結果的單(unsure):標題「還是不明」、去永豐看,不寫沒成交,新倉平倉同一句", un.every((x) => /^\|tr\.ov\.evUnconfirmedStuck TMF.*— tr\.ov\.evUnconfirmedUnsureNote/.test(x) && !/Released/.test(x)), J(un));
            const w = [row({ close_waits: true, close_waits_short: true }, {}), row({ close_waits: true }, {})];
            const cw = (o, rep = {}, ui = []) => row(o, rep, ui).split("— ").pop().replace("Filledtr.", "Filled tr."), S0 = { close_waits: true, close_waits_short: true }, HH = { halt: { halted: true } }, P = { part_filled: true };
            ok("平倉還沒結果的兩種:沒收到回覆(約 2 分鐘)、已收單沒回報(最多 16 分鐘),各先講這筆平倉可能已經成交", /— tr\.err\.closeMayFilled ?tr\.err\.closeWaitShort$/.test(w[0]) && /— tr\.err\.closeMayFilled ?tr\.err\.closeWaitLong$/.test(w[1]), J(w));
            { const F = { exchange: "fubon", overdue: true }, got = [row({ ...F, reduce_only: true, close_waits: true }, {}), row({ ...F, entry_waits: true }, {}), row({ ...F, reduce_only: true, close_waits: true }), row({ ...F, exchange: "sinopac", entry_waits: true }, {})];
              ok("富邦的單過了等的時間還查不到(overdue):標題「還是不明」,平倉、新倉各一句,停著時同一句;別家照舊", /^err\|tr\.ov\.evUnconfirmedStuck fb\.prod\.tmf.*— tr\.err\.overdueClose$/.test(got[0]) && /^err\|tr\.ov\.evUnconfirmedStuck fb\.prod\.tmf.*— tr\.err\.overdueEntry$/.test(got[1])
                && /tr\.err\.overdueClose$/.test(got[2]) && /tr\.ov\.evUnconfirmed TMF.*— tr\.err\.unconfirmedEntryWaits$/.test(got[3]), J(got)); }
            { const got = [cw({ ...S0, ...P }), cw({ close_waits: true, ...P }), cw(S0, HH), cw({ ...S0, ...P }, HH), cw({ close_waits: true }, HH), cw({ close_waits: true, ...P }, HH), cw({ ...S0, part_filled: 1 })];
              ok("…已成交幾口的換第一句;下單停著時不說會照訊號再送、也不說急著平先看委託", J(got) === J([["Part", "ShortPart"], ["Part", "Long"], ["May", "ShortHalted"], ["Part", "ShortHalted"], ["May", "LongHalted"], ["Part", "LongHalted"], ["May", "Short"]].map(([a, b]) => `tr.err.close${a}Filled tr.err.closeWait${b}`)), J(got)); }
            { const R0 = { reduce_only: true }, got = [cw(R0), cw({ ...R0, ...P }), cw(R0, HH), cw({ ...R0, exchange: "fubon" }), cw({ ...R0, exchange: "okx" }), cw({ ...R0, stuck: true }), cw({ reduce_only: "x" }), cw({ ...R0, streak: 3 })];
              ok("收了單、下一筆不等它的平倉(只帶 reduce_only):台灣四家叫他先不要自己買賣,不寫要等多久,停著也同一句;別家、卡住的照舊", J(got.slice(0, 4)) === J(["May", "Part", "May", "May"].map((a) => `tr.err.close${a}Filled tr.err.closeWaitNone`)) && got.slice(4, 7).every((x) => !/closeWaitNone/.test(x)), J(got)); }
            { const C0 = { ...S0, reduce_only: true, exchange: "president" }, got = [cw({ ...C0, streak: 2 }), cw({ ...C0, streak: 21, exchange: "capital", account: "capital__a2" }), cw({ ...C0, streak: 3, silent: true }), cw({ ...C0, streak: 3 }, HH), cw({ ...C0, streak: 3, silent: true }, HH), cw({ ...C0, streak: 2, ...P }), cw({ ...C0, streak: 3, ...P }), cw(C0), cw({ ...C0, silent: true }), cw({ ...C0, streak: "2" }), cw({ ...C0, streak: 1 })];
              ok("策略平倉連續第 2 張起沒有確認收單(streak):叫他先暫停再自己平,帶次數與券商,不跳通知的那幾張(silent)也是;停著時換一句;已成交幾口、第 1 張、沒帶次數的照原本那句",
                /closeStreak\b.*"n":2,.*closeStreakDo\b.*appPres/.test(got[0]) && /closeStreak\b.*"n":21,.*appCap/.test(got[1]) && /closeStreak\b.*"n":3,/.test(got[2]) && got.slice(3, 5).every((x) => /closeStreakHalted.*"n":3,/.test(x)) && got.slice(5, 7).every((x) => x === "tr.err.closePartFilled tr.err.closeWaitShortPart") && got.slice(7).every((x) => x === "tr.err.closeMayFilled tr.err.closeWaitShort"), J(got)); }
            const st = [{}, { streak: 27, exchange: "capital", account: "capital__a2" }, { silent: true }, { stuck: true }, { close_all: true }, { streak: 2 }, { streak: "3" }].map((o) => row({ entry_waits: true, streak: 3, ...o }).split(" — ")[1]);
            ok("新倉連續第 3 張起沒有確認收單(streak):換一句、帶次數與券商;stuck、全部平倉照自己的;silent、不到 3、不是數字照 entry_waits",
              /EntryStreak.*"n":3,/.test(st[0]) && /EntryStreak.*"n":27,.*appCap/.test(st[1]) && /EvUnconfirmedStuckNote$/i.test(st[3]) && /EvUnconfirmedCloseAllNote$/i.test(st[4]) && [2, 5, 6].every((i) => /EntryWaits$/.test(st[i])), J(st)); }
          // 帳戶對不上:Blave 的紀錄是錯的,照「到 app 平掉」做可能平到他自己的部位(同網頁 check_ov_event_manual_close.js、api _still_open)
          const U = (v) => ({ halted: true, unexplained: [{ park_id: "p9", venue: v, symbol: "X" }] }), ON = { halted: true }, OFF = { halted: false }, rep = (whole, own, other) => ({ halt: whole, trade_accounts: [{ id: "okx", halt: own || OFF }, { id: "bybit", halt: other || OFF }] });
          const say = (r2, o) => { const b = paintEv({ ...r2, order_errors: [{ ...RL, filled: false, still_open: true, ...o }] }, 7, { uiAt: 1, ui: [] }).filter((n) => n.className === "ev-row").map((n) => n.kids.find((k) => k.className === "body")).find((x) => /evUnconfirmedReleased /.test(x.textContent)); return b.kids[0].className + "|" + b.textContent.split("CloseAll")[1]; };
          const none = "|None", open = "err|Open", star = { exchange: "*" }, a2 = (whole, own) => say({ halt: whole, trade_accounts: [{ id: "okx", halt: OFF }, { id: "okx__a2", halt: own }] }, { account: "okx__a2" });
          ok("…對不上帳的就是這一家(整台的暫停、它自己的、還在下單時發現的)、或認不出是哪一家 → 只講沒有成交、一般字", J([rep(U("okx")), rep(OFF, U("okx")), rep({ halted: true, park_mismatch: { venue: "okx", park_id: "p9" } }), rep(U("zzz")), { halt: U("okx") }].map((x) => say(x))) === J(Array(5).fill(none)), J([rep(U("okx")), rep(OFF, U("okx")), rep(U("zzz"))].map((x) => say(x))));
          const TW = { exchange: "president" }, tw = (whole, own, other) => ({ halt: whole, trade_accounts: [{ id: "president", halt: own || OFF }, { id: "capital", halt: other || OFF }] });
          ok("…對不上的是別家、沒有對不上 → 照舊請他平", J([say(tw(U("capital")), TW), say(tw(OFF, ON, U("capital")), TW), say(rep(ON))]) === J(Array(3).fill(open)), J([say(tw(U("capital")), TW), say(tw(OFF, ON, U("capital")), TW), say(rep(ON))]));
          ok("…加開的帳戶只看它自己的", J([a2(OFF, U("okx")), say({ halt: OFF, trade_accounts: [{ id: "okx", halt: U("okx") }, { id: "okx__a2", halt: ON }] }, { account: "okx__a2" })]) === J([none, open]));
          ok("…交易所 *:不知道是哪個帳戶,任一個對不上就不請他平", J([say(rep(ON, OFF, U("bybit")), star), say(rep(OFF, ON, U("bybit")), star), say(rep(U("bybit")), star), say(rep(ON), star), say(rep(OFF, ON), star)]) === J([none, none, none, open, open]), J([say(rep(ON, OFF, U("bybit")), star), say(rep(OFF, ON, U("bybit")), star), say(rep(U("bybit")), star), say(rep(ON), star), say(rep(OFF, ON), star)])); }
        { // 停放的是停損停利單、而且觸發了(stop_fired):先於 filled、close_all 判;全部平倉還有部位的才紅字叫他平
          const ST = (o, ui, more) => { const b = paintEv({ ...H, ...more, order_errors: [{ ts: now - 60, symbol: "ETHUSDT", exchange: "coinw", kind: "order_unconfirmed", park_id: "cid:cwstop.1.2", released: true, released_at: new Date(AT).toISOString().replace("Z", ""), ...o }] }, 7, { uiAt: 1, ui: ui || [] }).find((n) => n.className === "ev-row" && /ETHUSDT/.test(n.textContent)).kids.find((k) => k.className === "body"); return b.kids[0].className + "|" + b.textContent.split("evUnconfirmedReleased").pop(); };
          ok("停損停利單觸發:有沒有 filled、是不是全部平倉都講觸發;還有部位的紅字,啟動過就收掉;不是 true 照舊",
            [{ stop_fired: true, filled: false }, { stop_fired: true, filled: true }, { stop_fired: true, close_all: true, filled: false }, { stop_fired: true, filled: false, still_open: true }].every((o) => ST(o) === "|Stop")
            && ST({ stop_fired: true, close_all: true, filled: false, still_open: true }) === "err|StopOpen" && ST({ stop_fired: true, close_all: true, filled: false, still_open: true }, [{ type: "resume_wait", ts: now - 20 }]) === "|Stop"
            && ST({ stop_fired: "yes", filled: false }) === "|CloseAllNone" && ST({ filled: false }) === "|CloseAllNone" && ST({ filled: false }, [], { halt: { halted: false } }) === "|None");   // 停著時不說恢復開倉
          const UX = { halt: { halted: true, unexplained: [{ park_id: "p9", venue: "coinw", symbol: "X" }] } }, FO = { stop_fired: true, close_all: true, filled: false, still_open: true };
          ok("…這家的帳戶對不上:停損觸發那句也不叫他去平、一般字", ST(FO, [], UX) === "|Stop" && !/DoneOpen/.test(ST({ ...FO, stop_fired: undefined, stop_case: "gone", stop_kind: "sl", side: "long", qty: "0.1 ETH" }, [], UX)), J([ST(FO, [], UX)]));
          // 停放的是「停損有沒有觸發」(stop_case;字照 029-review-round2 §13.6):停放、全部平倉、答完各一句;欄位不齊照舊
          const A = (o, ui) => { const b = paintEv({ ...H, order_errors: [{ ts: now - 60, symbol: "ETHUSDT", exchange: "coinw", kind: "order_unconfirmed", park_id: "cid:cwstop.1.2", stop_case: "gone", stop_kind: "sl", side: "long", qty: "0.1 ETH", ...o }] }, 7, { uiAt: 1, ui: ui || [] }).find((n) => n.className === "ev-row" && /ETHUSDT/.test(n.textContent)).kids.find((k) => k.className === "body"); return (b.kids[0].className + "|" + b.kids[0].textContent + "|" + b.textContent.split("— ").pop()).replace(/\|\{[^}]*\}/g, "").replace("Tr.", "tr."); };
          const RLS = { released: true, released_at: new Date(AT).toISOString().replace("Z", ""), filled: false }, go = [{ type: "resume_wait", ts: now - 20 }], K = "tr.ov.evStop";
          const got = [A({}), A({ stop_case: "shrunk", stuck: true }), A({ close_all: true }), A({ close_all: true }, go), A(RLS), A({ ...RLS, paused: true }), A({ ...RLS, close_all: true, still_open: true }), A({ ...RLS, close_all: true, still_open: true }, go), A({ ...RLS, stop_fired: true }), A({ qty: null })];
          ok("停損有沒有觸發:停放、全部平倉、答 0、答觸發各自的標題與說明;叫他去平的只在還停著時", J(got) === J([`err|${K}Ask|${K}AskGone`, `err|${K}Ask|${K}AskShrunk`, `err|tr.ov.evUnconfirmedCloseAll|${K}AskCloseAll`, `err|tr.ov.evUnconfirmedCloseAll|${K}AskCloseAllOnly`,
            `|${K}Done|${K}DoneNone`, `|${K}Done|${K}DoneHeld`, `err|${K}Done|${K}DoneOpen`, `|${K}Done|${K}DoneHeld`, `|${K}Done|tr.ov.evUnconfirmedReleasedStop`, "err|tr.ov.evUnconfirmed|tr.ov.evUnconfirmedNote"]), J(got)); }
        ok("…部位表那一行同一句、紅字,收掉後只講沒有成交、一般字;帳戶對不上照舊先核對", vm.runInContext("(() => { const e = " + J({ ...CU, still_open: true, still_open_at: AT }) + "; TR = { st: { report: { halt: { halted: true } } }, ov: { ui: [], uiAt: 1 } }; const a = trCloseRowText(e, Date.now(), null), b = trCloseRowText(e, Date.now(), 'here'); TR.st.report = {}; const c = trCloseRowText(e, Date.now(), null); return a.red === true && a.line === 'tr.ov.evUnconfirmedReleasedCloseAllOpen' && b.line !== a.line && b.line !== c.line && c.red === false && c.line === 'tr.ov.evUnconfirmedReleasedCloseAllNone'; })()", ctx)); }
      { // 帳本分不清楚、先不開新倉(kind book_unclear):機器自己的整句,不是下單失敗
        const said = "暫時不開新倉，到這個訊號出場為止。成交紀錄有一行讀不懂，可能漏記一筆。";
        const rows = paintEv({ order_errors: [{ ts: now - 5, symbol: "BTCUSDT", exchange: "binance", kind: "book_unclear", silent: true, error: said }] }).filter((n) => n.className === "ev-row").map((r) => r.kids.find((k) => k.className === "body"));
        ok("book_unclear 事件列只印機器原句加標的,沒有「下單失敗」、不是紅字", rows.length === 1 && rows[0].textContent === said + " BTCUSDT" && !flat(rows[0]).some((n) => n.className === "err"), J(rows.map((b) => b.textContent)));
        ok("book_unclear 部位表印原句,不套「下單失敗：」", /TR_TW_NOTICE\[le\.kind\] \|\| TR_OWN_WORDS\.includes\(le\.kind\) \? trOwnWords\(le, err\)/.test(src));
        const why = (w) => paintEv({ order_errors: [{ ts: now - 5, symbol: "BTCUSDT", exchange: "coinw", kind: "book_unclear", why: w, silent: true, error: said }] }).filter((n) => n.className === "ev-row").map((r) => r.kids.find((k) => k.className === "body").textContent);
        ok("讀不到先前的停損單(why stops_unread)換成自己的字、兩處同一個;認不得的 why 照印機器原句", J(why("stops_unread")) === J(["tr.err.stopsUnread BTCUSDT"]) && J(why("x")) === J([said + " BTCUSDT"])
          && vm.runInContext("trOwnWords({ kind: 'order_records_unread', why: 'stops_unread' }, 'x')", ctx) === "x"); }
      { // 帳本那五種:第一句當標題(顏色照級別)、其餘當說明;整個帳戶的不印 *,自己帶標的的不重複
        const show = (kind, error, o) => { const b = paintEv({ order_errors: [{ ts: now - 5, symbol: "*", exchange: "binance", kind, error, ...o }] }).filter((n) => n.className === "ev-row")[0].kids.find((k) => k.className === "body"); return b.kids[0].className + "|" + b.textContent; };
        const S = { symbol: "BTCUSDT@spot" }, got = [show("order_records_unread", "讀不到下單紀錄。寫信來。"), show("signal_gate_unread", "On hold. Pause, then start."), show("hand_close_broken", "紀錄壞了。先核對部位。"), show("close_book_unclear", "close-all: 沒有平倉。平掉不是你開的部位。", S), show("position_left_open", "BTCUSDT 的訊號出場了。自己平掉。", S), show("order_records_unread", "讀不到。", { exchange: "paper" }), show("position_left_open", "x", { ...S, exchange: "paper" })];
        ok("帳本那五種的事件列:標題、標的、說明與顏色", J(got) === J(["err|讀不到下單紀錄 — 寫信來。", "hl|On hold — Pause, then start.", "err|紀錄壞了 — 先核對部位。", "err|沒有平倉 BTCUSDT — 平掉不是你開的部位。", "err|BTCUSDT 的訊號出場了 — 自己平掉。", "hl|讀不到。", "|x"]), got); }
      { // 雲端主機離線超過 15 分鐘,指令沒有執行(designer 028-money-strings §1);句子跟網頁逐字比在 check_web_desktop_parity.js
        const CE = (commands, o) => ({ type: "command_expired", data: { commands, pressed_at: now - 1000, ...o } });
        const show = (evs, rep = {}) => paintEv({ ...rep, events: evs.map((e, i) => ({ id: i + 1, ts: now - 1 - i, ...e })) }).filter((n) => n.className === "ev-row").map((r) => { const b = r.kids.find((k) => k.className === "body"); return [b.kids[0].className, b.textContent, (flat(b).find((n) => n.className === "dim") || {}).title || ""]; });
        const WHY = "tr.ov.evExpWhy", OP = "tr.ov.evExpOp — tr.ov.evExpOpNote", also = (w) => 'tr.ov.evExpAlso|{"what":"' + w + '"}';
        ok("指令過期:平倉 P1 紅、原因只在提示、別的操作 P2、不在表裡的一般字不點名;平倉和別的一起過期補一句,同名只列一次",
          J(show([CE(["close_all"]), CE(["close_then_unbind"], { account: "okx" }), CE(["amounts"]), CE(["dca_stop", "toString", null]), CE("close_all"), CE(["close_all", "resume", "resume_wait", "amounts"])])) === J([
            ["err", "tr.ov.evExpClose — tr.ov.evExpPausedNote", WHY], ["err", "tr.ov.evExpClose — tr.ov.evExpUnbindNote", WHY], ["hl", OP + '|{"what":"tr.cf.title"}', ""],
            ["", OP + "Bare", ""], ["", OP + "Bare", ""], ["err", "tr.ov.evExpClose — tr.ov.evExpPausedNote" + also("tr.start、tr.cf.title"), WHY]]),
          J(show([CE(["amounts"]), CE(["x"]), CE(["close_all", "resume", "amounts"])])));
        ok("指令過期:暫停中沒有那顆鈕,改請用戶到交易所平;平倉並解除照叫他按,不說沒有暫停", J(show([CE(["close_all"]), CE(["close_then_unbind"])], { halt: { halted: true } }).map((x) => x[1])) === J(["tr.ov.evExpClose — tr.ov.evExpPausedNote", "tr.ov.evExpClose — tr.ov.evExpUnbindPausedNote"])); }
      { // 平倉、暫停一直沒確認有沒有執行(close-notices-format §2–3)
        const at = (s, type, data) => ({ id: s, ts: now - s, type, data: data || {} }), off = { halt: { halted: true } }, go = { halt: { halted: false } };
        const row = (type, data, rep, after) => { const b = paintEv({ reported_at: now, ...rep }, 7, { ui: [at(600, type, data)].concat(after || []) }).filter((n) => n.className === "ev-row").map((x) => x.kids.find((k) => k.className === "body")).find((n) => /ev(Close|Halt)Unsure/.test(n.textContent));
          return b ? [b.kids[0].className, b.textContent, (flat(b).find((n) => n.title) || {}).title || ""] : null; };
        const C = "close_all_unsure", H = "halt_unsure", CT = "tr.ov.evCloseUnsure", HT = "tr.ov.evHaltUnsure", say = (T, n) => ["err", T + (n ? " — " + n : ""), T + "Why"], K = { account: "okx" };
        const got = [row(C, {}, go), row(C, {}, {}), row(C, {}, off), row(C, {}, go, [at(30, "resume")]), row(C, {}, off, [at(30, "resume")]), row(C, K, go, [at(30, "resume", { account: "bybit" })]), row(C, K, go, [at(30, "resume", K)]), row(C, {}, go, [at(30, "resume", K)]),
          row(C, {}, off, [at(30, "halt", { closing: true })]), row(C, K, go, [at(30, "venue_disconnected", { venue: "okx" })]), row(H, {}, go), row(H, {}, {}), row(H, {}, off), row(H, {}, go, [at(30, "resume")])];
        const N = CT + "Note", P = "tr.ov.evExpPausedNote", HN = HT + "Note" + HT + "Key";
        ok("沒確認的平倉、暫停:沒停或讀不到照講;平倉停著改請用戶到交易所平,暫停停著只留標題;之後同一個範圍啟動過(整台的平倉:任何一個帳戶)、又平過、解除連接只留標題,帳戶自己的不算別的帳戶",
          J(got) === J([say(CT, N), say(CT, N), say(CT, P), say(CT), say(CT), say(CT, N), say(CT), say(CT), say(CT), say(CT), say(HT, HN), say(HT, HN), say(HT), say(HT)]), J(got));
        const unx = (o) => ({ halt: { halted: false }, trade_accounts: [{ id: "okx", bound: true, halt: { halted: true, unexplained: [{ park_id: "sinopac:TMF@1", venue: "sinopac", symbol: "TMF", at: now - 50, reason: "x" }] } }, { id: "bybit", bound: true, halt: { halted: false } }], ...o });
        const odd = [row(C, {}, unx()), row(C, {}, unx({ trade_accounts: [{ id: "okx", bound: true, halt: { halted: true } }, { id: "bybit", bound: true, halt: { halted: true } }] })), row(H, {}, unx())];
        ok("整台的平倉沒確認、有帳戶對不上:不叫他再按平倉;每個帳戶都停著照停著講;暫停那句不變", J(odd) === J([say(CT, CT + "Unx"), say(CT, P), say(HT, HN)]), J(odd));
        ok("只有模擬帳戶的暫停:強調色、不講撤金鑰", J(row(H, { exchange: "paper" }, go)) === J(["hl", HT + " — " + HT + "Note", HT + "Why"]), J(row(H, { exchange: "paper" }, go))); }
      { // 已經沒停(之後啟動過)就只留標題,原因提示掛在標題上;停著就照講。看著一個帳戶時別的事件不畫,判斷照樣看整台的回報與全部事件
        const at = (s, type, data) => ({ id: s, ts: now - s, type, data: data || {} }), EXP = at(600, "command_expired", { commands: ["close_all"], account: "okx" });
        const row = (ui, rep) => paintEv({ reported_at: now, ...rep }, 7, { ui }).filter((n) => n.className === "ev-row").map((x) => x.kids.find((k) => k.className === "body")).find((b) => /evExpClose/.test(b.textContent));
        const off = { halt: { halted: true } }, go = { halt: { halted: false } }, unbound = at(30, "venue_disconnected", { venue: "okx" });
        const done = [row([EXP], go), row([EXP], { ...go, __acct: "okx" }), row([EXP, unbound], off)], still = [row([EXP], off), row([EXP], {}), row([EXP], { ...go, reported_at: now - 590 })];
        ok("平倉過期、已經沒停或解除了:只留標題,提示在標題上;還停著、讀不到、回報還太早照講", done.every((b) => b.textContent === "tr.ov.evExpClose" && b.kids[0].title === "tr.ov.evExpWhy") && still.every((b) => b.textContent === "tr.ov.evExpClose — tr.ov.evExpPausedNote" && !b.kids[0].title), J(done.concat(still).map((b) => b && b.textContent))); }
      { // Y3:模擬拒單是 P2(api level_for),事件列標題強調色、不是紅;真帳戶照舊紅
        const pe = paintEv({ order_errors: [{ ts: now - 20, symbol: "2330@spot", exchange: "paper", error: "boom" }, { ts: now - 19, symbol: "BTCUSDT", exchange: "binance", error: "boom" }] });
        const heads = pe.filter((n) => n.textContent === "tr.ov.evErr" && n.tag === "span").map((n) => n.className);
        ok("模擬拒單事件列標題 hl(P2),真帳戶 err(P1);api 沒帶 level 時 trEvLevel 同 level_for",
          J(heads.sort()) === J(["err", "hl"]) && vm.runInContext("trEvLevel('order_error', { exchange: 'paper' }) === 2 && trEvLevel('order_error', { exchange: 'okx' }) === 1 && trEvLevel('order_error') === 1", ctx), J(heads)); }
      { // 平倉沒做成的列:不印機器原文
        const MC = (o) => ({ ts: now - 20, symbol: "MXF,TMF", symbols: "MXF,TMF", exchange: "capital", kind: "manual_close_required", reason: "snapshot_lag", error: "close-all: RAW", ...o });
        const ST = (ex, o) => ({ ts: now - 20, symbol: "*", exchange: ex, error: "close-all: get_positions failed: RAW", ...o });
        const evOf = (env, ui, ...errs) => { ctx.TR = { env, st: { report: { halt: { halted: true }, order_errors: errs } }, list: [], ov: { days: 7, ui, uiAt: 1, uiErr: false } }; ctx.CX_VENUES = { binance: { label: "Binance" } };
          return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((n) => n.className === "ev-row").map((r) => { const b = r.kids[r.kids.length - 1], n = flat(b).find((x) => x.className === "dim"); return { t: b.textContent.trim(), tip: n ? n.title : "", cls: b.kids[0].className }; }); };
        const lag = evOf("local", [], MC())[0], que = evOf("local", [], MC({ reason: "queued", until: 1793899200 }))[0], idn = evOf("local", [], MC({ reason: "identity" }))[0];
        ok("這台電腦:快照落後、排隊、身分三種走 trEventText 那一句,紅字、帶標的,不印原文",
          lag.t === 'tr.ov.evManualCloseLag|{"broker":"tr.ov.brokerCapital"} MXF, TMF' && lag.cls === "err" && /^tr\.ov\.evManualCloseQueued\|/.test(que.t) && idn.t === "tr.ov.evManualClose MXF, TMF — tr.ov.evManualCloseNote"
          && ![lag, que, idn].some((x) => /RAW|evErr/.test(x.t)), J([lag, que, idn]));
        // 加密交易所的快照落後:兩句接起來、點名標的,紅字;看雲端也是(api 給頁面的是下單失敗,不畫)。沒有標的的照舊印原文
        { const C = (o) => MC({ exchange: "binance", symbol: "BTCUSDT,ETHUSDT", symbols: "BTCUSDT,ETHUSDT", ...o }), v = '|{"symbol":"BTCUSDT, ETHUSDT","venue":"Binance"}', zh = vm.runInContext("LANG", ctx) === "zh";
          const one = evOf("local", [], C())[0], cl = evOf("cloud", [{ ts: now - 20, type: "order_error", data: { exchange: "binance", symbol: "BTCUSDT,ETHUSDT", error: "close-all: RAW" } }], C()), none = evOf("local", [], C({ symbols: "" }))[0], vz = zh ? v.replace(", E", "、E") : v;
          ok("加密交易所的快照落後:自己一句、點名標的,紅字,不印原文;沒有標的的照舊", one.t.startsWith("tr.ov.evLagCrypto" + vz) && one.t.includes("tr.ov.evLagCryptoDo" + vz) && one.cls === "err" && !/RAW|evErr/.test(one.t)
            && cl.length === 1 && cl[0].t === one.t && /RAW/.test(none.t), J([one, cl, none]));
          ok("…全部平倉平得比紀錄少(close_all)、帳戶裡還有部位的是 P1;只剩停損停利單、一般扣帳、現貨少賣、模擬帳戶照舊(同 api level_for)", J([{ rest: "position" }, { rest: "both" }, { rest: "stops" }, {}, { rest: "both", close_all: "true" }, { rest: "both", close_all: undefined }, { rest: "both", symbol: "ETHUSDT@spot" }, { rest: "both", exchange: "paper" }]
            .map((o) => vm.runInContext("trEvLevel", ctx)("ledger_short", { symbol: "BTCUSDT", exchange: "coinw", close_all: true, ...o }))) === J([1, 1, 2, 2, 2, 2, 2, 3])); }
        const odd = evOf("local", [], MC({ exchange: "president", reason: "identity" }))[0];
        ok("認不得的組合照舊印原文(統一沒有身分問題)", /RAW/.test(odd.t), J(odd));
        // 開盤前那幾種、沒回報、沒成交(tests/_close_rows.js):一種一整句,顏色照級別;認不得的組合照舊印原文
        { const SC = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), CR = require("./_close_rows.js"), KEY = vm.runInContext("TR_CLOSE_CASE", ctx), BR = { capital: "Capital", president: "President", sinopac: "Sinopac" }, OLD = { queued: "evManualCloseQueued", snapshot_lag: "evManualCloseLag", identity: "evManualClose" };
          const at = (ex) => ({ broker: "tr.ov.broker" + BR[ex], open: CR.OPEN_HM, at: CR.AT_HM });
          const bad = CR.ROWS.filter((r) => { const x = evOf("local", [], { ...r.row, ts: now - 20 })[0];
            if (r.kase) { const v = JSON.parse(x.t.slice(x.t.indexOf("|") + 1, x.t.lastIndexOf("}") + 1)), w = at(r.row.exchange);
              return !(x.t.startsWith(KEY[r.kase][1] + "|") && x.t.endsWith("} TMF") && v.broker === w.broker && (r.row.open == null || v.open === w.open) && (r.row.until == null || v.at === w.at) && x.cls === ["", "err", "hl", ""][r.level]); }
            return r.before ? !(x.t.startsWith("tr.ov." + OLD[r.before]) && x.cls === "err") : !(/RAW/.test(x.t) && x.t.startsWith("tr.ov.evErr")); });
          ok("平倉沒做成每一種 × 每一家的事件列(" + CR.ROWS.length + " 格):自己的整句、券商短名、台灣時間、級別的顏色;認不得的照舊印原文", CR.ROWS.length === 66 && bad.length === 0, J(bad.map((r) => [r.id, evOf("local", [], { ...r.row, ts: now - 20 })[0]])));
          ok("…八種各有自己的 key,兩語都有字,沒有說明句", new Set(Object.values(KEY).map((x) => x[1])).size === 8 && Object.values(KEY).every((x) => ["zh", "en"].every((l) => SC[l][x[1]])) && CR.ROWS.filter((r) => r.kase).every((r) => vm.runInContext("trEventText", ctx)(r.row.kind, r.row)[1] === null));
          // 看雲端:平台那一則跟機器那一列是同一件 → 只畫一列,而且是它自己那一句(平台那一則畫不出來就會兩邊都不見)
          const known = CR.ROWS.filter((r) => r.kase || r.before), pfOf = (row, o) => ({ ts: now - 20, type: row.kind, data: { exchange: row.exchange, symbols: row.symbols, reason: row.reason, open: row.open, until: row.until, accepted: row.accepted, ...o } });
          const two = known.filter((r) => { const x = evOf("cloud", [pfOf(r.row)], { ...r.row, ts: now - 20 }), y = evOf("local", [], { ...r.row, ts: now - 20 }); return x.length !== 1 || x[0].t !== y[0].t; });
          ok("看雲端:平台有同一則 → 每一種都只剩一列、字跟機器那一列一樣", two.length === 0, J(two.map((r) => r.id)));
          const R0 = (n, ex) => ({ ...CR.ROWS.find((r) => r.name === n && r.row.exchange === ex).row, ts: now - 20 }), n2 = (ev, row) => evOf("cloud", [ev], row).length === 2;
          ok("…原因不同、那一盤不同、型別不同就是另一件;同一盤跨日、平倉沒成交與上一筆沒成交算同一件(同 api 的去重鍵)",
            n2(pfOf(R0("D1", "capital")), R0("D2", "capital")) && n2(pfOf(R0("B", "sinopac")), R0("F", "sinopac")) && n2(pfOf(R0("C2", "sinopac")), R0("D2", "sinopac"))
            && n2(pfOf(R0("A", "sinopac"), { open: CR.OPEN - 22500 }), R0("A", "sinopac")) && n2(pfOf(R0("B", "capital"), { open: undefined }), R0("B", "capital"))
            && !n2({ ...pfOf(R0("A", "sinopac")), ts: now - 86400 }, R0("A", "sinopac")) && n2({ ...pfOf(R0("G2", "sinopac")), ts: now - 86400 }, R0("G2", "sinopac"))
            && !n2(pfOf(R0("G1", "sinopac")), R0("E", "sinopac")) && n2(pfOf(R0("G2", "sinopac")), R0("E", "sinopac")) && !n2(pfOf(R0("A", "sinopac")), R0("A 沒回覆收到", "sinopac"))
            && evOf("cloud", [{ ...pfOf(R0("身分", "capital")), type: "order_error" }], R0("身分", "capital")).length === 1);   // 平台的下單失敗不畫、也不能把機器那一列藏掉
          ok("平台送來認不得的 close_unconfirmed 不畫", vm.runInContext("trEventText", ctx)("close_unconfirmed", { exchange: "sinopac", reason: "new_one", symbols: "TMF" }) === null); }
        const pf = { ts: now - 20, type: "manual_close_required", data: { exchange: "capital", symbols: "TMF,MXF", reason: "snapshot_lag" } };
        ok("看雲端:平台有同一則就不再畫機器那一列;平台沒有(讀不到、別家、別的商品、前一天的)照畫",
          evOf("cloud", [pf], MC()).length === 1 && evOf("cloud", [], MC()).length === 1 && evOf("cloud", [{ ...pf, data: { ...pf.data, symbols: "TXF" } }], MC()).length === 2
          && evOf("cloud", [pf], MC({ exchange: "president" })).length === 2 && evOf("cloud", [{ ...pf, ts: pf.ts - 86400 }], MC()).length === 2 && evOf("cloud", [pf], ST("binance")).length === 2);
        const s1 = evOf("local", [], ST("capital"))[0], s2 = evOf("local", [], ST("binance"))[0], s3 = evOf("local", [], ST("*"))[0], s4 = evOf("local", [], ST("paper"))[0], s5 = evOf("cloud", [], ST("binance__a2", { error: "close-all spot: scope read failed: RAW" }))[0];
        const say = (x) => x.t.replace(/ — /, "|").split("|");
        ok("整家沒平成(*):認得的交易所用有名字的那組、* 用 Any、模擬帳戶的說明是另一句;標題+說明、不印 *,原文留在滑鼠提示",
          J(say(s1)) === J(["tr.ov.evCloseAllFail", "tr.ov.evCloseAllFailDo"]) && J(say(s2)) === J(say(s1)) && J(say(s5)) === J(say(s1)) && J(say(s3)) === J(["tr.ov.evCloseAllFailAny", "tr.ov.evCloseAllFailDoAny"]) && J(say(s4)) === J(["tr.ov.evCloseAllFailAny", "tr.ov.evCloseAllFailDoPaper"])
          && s1.tip === "get_positions failed: RAW" && s1.cls === "err" && s4.cls === "hl", J([s1, s2, s3, s4, s5]));
        ok("…帶 kind、有標的、或取消延後的列不算整家沒平成", !/evCloseAllFail/.test([evOf("local", [], ST("capital", { kind: "x" })), evOf("local", [], ST("capital", { symbol: "TMF" })),
          evOf("local", [], ST("capital", { error: "close-all: 開盤前已按啟動下單,延後的台指期平倉取消" })), evOf("local", [], ST("capital", { error: "boom" }))].map((x) => x[0].t).join("\n")));
        ctx.CX_VENUES = {}; }
      const fills = all.find((n) => n.className === "pf-acts ev-fills"), link = fills && fills.kids.find((k) => k.tag === "button");
      ok("§1.4 標題列右側「成交 N 筆 ·」+ 看交易歷史:在 .pf-sec 的 .pf-acts 槽、數字 .mono、用複數 key(2 筆)", !!fills && all.find((n) => n.className === "pf-sec").kids.includes(fills)
        && fills.kids[0].kids.some((k) => k && k.className === "mono" && k.textContent === "2") && fills.kids[0].textContent.includes("tr.ov.evFills")
        && link && link.className === "btn-quiet hit44" && link.textContent === "tr.ov.evFillsLink" && link.attrs.type !== "submit", J(fills && fills.textContent));
      link.on.click(); ok("§1.4 點了切到交易歷史分頁(trSetTab hist,焦點跟到分頁)", J(ctx.tabbed) === J(["hist", true]));
      ok("§1.4 1 筆用單數 key", (() => { const f = paintEv({ orders: [CAP] }).find((n) => n.className === "pf-acts ev-fills"); return !!f && f.kids[0].textContent.includes("tr.ov.evFillsOne") && !f.kids[0].textContent.includes("tr.ov.evFills|"); })());
      // 0.1.28 Wei 實測「成交 6 筆」、交易歷史 7 列:N 改數連結打開的那一組(交易歷史 = trOrdersShown 全部,不分區間),不再只數事件區間內
      { const hist7 = paintHist([CAP, { ...CAP, ts: now - 31 * 86400 }]).filter((n) => n.className === "pf-log-row").length;
        const f = paintEv({ orders: [CAP, { ...CAP, ts: now - 31 * 86400 }] }, 30).find((n) => n.className === "pf-acts ev-fills");
        ok("§1.4 N = 交易歷史的列數:區間外(31 天前)的單也算,兩邊對得上", hist7 === 2 && !!f && f.kids[0].kids.some((k) => k && k.className === "mono" && k.textContent === "2"), J([hist7, f && f.textContent])); }
      { const f = paintEv({ orders: [CAP, { ...CAP, ts: now - 50, fill_state: "unconfirmed" }, { ...CAP, ts: now - 40, fill_state: "unfilled" }, { ...CAP, ts: now - 30, fill_state: "late" }] }).find((n) => n.className === "pf-acts ev-fills");
        ok("§1.4 N 不算送出未確認／未成交的列(fill_state),補記成交照算", !!f && f.kids[0].kids.some((k) => k && k.className === "mono" && k.textContent === "2"), J(f && f.textContent)); }
      { const evRows = (ui, halt, extra) => { ctx.TR = { st: { report: { orders: [], halt, ...extra } }, list: [], ov: { days: 30, ui, uiErr: false } };
          return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((n) => n.className === "ev-row").map((x) => x.textContent); };
        const rc = evRows([{ ts: now - 60, type: "halt_close", closing: true }]), rh = evRows([{ ts: now - 60, type: "halt_close", closing: false }]), rp = evRows([{ ts: now - 60, type: "halt" }]);
        const rn = evRows([], { halted: true, at: new Date((now - 600) * 1000).toISOString(), source: "web", reason: "close all positions" });
        // 稽核 r2 P2-2:雲端 halt 事件只在 ts = halt.at(同一秒)、reason 也相同時才是現在這筆 HALT,closing 先看報告裡現在的值
        const T = now - 600, curClose = { halted: true, at: new Date(T * 1000).toISOString(), source: "web", reason: "close all positions", closing: true };
        const same = evRows([{ ts: T, type: "halt", data: { source: "web", reason: "close all positions", closing: false } }], curClose);
        const earlier = evRows([{ ts: T - 60, type: "halt", data: { source: "web", reason: "user request" } }], curClose);
        const otherReason = evRows([{ ts: T, type: "halt", data: { source: "web", reason: "user request" } }], curClose);
        ok("雲端 halt 事件對到現在的 HALT(同一秒、同 reason):事件凍住 closing false,現在 true → 寫並開始關閉部位;一分鐘前的一般暫停、同秒不同 reason 不對過去",
          same.some((x) => /evHaltClose/.test(x)) && earlier.length === 1 && !/evHaltClose/.test(earlier[0]) && otherReason.length === 1 && !/evHaltClose/.test(otherReason[0]), J([same, earlier, otherReason])); 
        ok("暫停並關閉部位(0.1.28 Wei 實測只寫已暫停):halt_close 真的開始平倉寫 evHaltClose;只掛了暫停、一般暫停寫 evHalt;沒有畫面紀錄的 close-all HALT 也寫 evHaltClose",
          rc.length === 1 && /tr\.ov\.evHaltClose/.test(rc[0]) && rh.length === 1 && /tr\.ov\.evHalt(?!Close)/.test(rh[0]) && !/evHaltClose/.test(rh[0])
          && rp.length === 1 && !/evHaltClose/.test(rp[0]) && rn.length === 1 && /tr\.ov\.evHaltClose/.test(rn[0]), J([rc, rh, rp, rn]));
        // 設計稽核 S2:平倉那一列標題已經講完,不帶「平倉與停損停利照常執行」;一般暫停照帶
        ok("暫停並關閉部位那一列不帶 evHaltNote 說明;一般暫停、只掛了暫停照帶", !/evHaltNote/.test(rc[0]) && !/evHaltNote/.test(rn[0]) && /evHaltNote/.test(rp[0]) && /evHaltNote/.test(rh[0]), J([rc, rn, rp, rh]));
        // 稽核 B-3:HALT 的 closing(runtime 判完才寫)優先於 reason——只掛了暫停(halted_only／群益手動)寫已暫停
        const rf = evRows([], { halted: true, at: new Date((now - 600) * 1000).toISOString(), source: "web", reason: "close all positions", closing: false });
        ok("現在的 HALT:closing false(沒開始平倉)即使 reason 是 close all positions 也寫已暫停下單", rf.length === 1 && !/evHaltClose/.test(rf[0]) && /tr\.ov\.evHalt/.test(rf[0]), J(rf));
        // QA 0158 P1-1:凍結(0.1.27)或 holds_all 的暫停並關閉部位,平倉單正在送,事件列不得再寫「什麼單都不送」;沒平倉的凍結暫停照寫
        const iso = (x) => new Date(x * 1000).toISOString();
        const fc = evRows([{ ts: now - 60, type: "halt_close", closing: true }], { halted: true, freeze: true, at: iso(now - 60), source: "web", reason: "close all positions", closing: true });
        const fa = evRows([], { halted: true, holds_all: true, at: iso(now - 600), source: "web", reason: "close all positions", closing: true });
        const fp = evRows([{ ts: now - 60, type: "halt" }], { halted: true, freeze: true, at: iso(now - 60), source: "web", reason: "user request", closing: false });
        const fu = evRows([], { halted: true, freeze: true, at: iso(now - 600), source: "unbound", reason: "venue unbound" });
        // 現在的 HALT、沒有畫面紀錄:freeze:true 卻沒 holds_all(人按的 web 暫停)不能講「平倉與停損停利照常執行」;沒凍結的舊 lib 照講
        const fw = evRows([], { halted: true, freeze: true, at: iso(now - 600), source: "web", reason: "user request" });
        // 頁首簡化稽核 B6:「照常執行」還要下單程式真的在跑(trExitsRun,同頁首);舊 lib 對帳器停掉時不講
        const fo = evRows([], { halted: true, at: iso(now - 600), source: "web", reason: "user request" }, { reconciler: { alive: true } });
        const fd = evRows([], { halted: true, at: iso(now - 600), source: "web", reason: "user request" }, { reconciler: { alive: false } });
        ok("現在的 HALT:凍結的一般暫停不帶 evHaltNote(只留標題);沒凍結、下單程式在跑照帶;沒凍結但下單程式沒在跑也不帶", fw.length === 1 && /tr\.ov\.evHalt/.test(fw[0]) && !/evHaltNote|evRestartStoppedNote|—/.test(fw[0])
          && fo.length === 1 && /evHaltNote/.test(fo[0]) && fd.length === 1 && !/evHaltNote/.test(fd[0]), J([fw, fo, fd]));
        ok("凍結／holds_all 下的暫停並關閉部位:寫 evHaltClose、不帶 evRestartStoppedNote;凍結的一般暫停、解除連接的自動暫停(0.1.62)也不帶,只留標題",
          fc.length === 1 && /evHaltClose/.test(fc[0]) && !/evRestartStoppedNote/.test(fc[0]) && fa.length === 1 && /evHaltClose/.test(fa[0]) && !/evRestartStoppedNote/.test(fa[0])
          && fp.length === 1 && /tr\.ov\.evHalt/.test(fp[0]) && !/evRestartStoppedNote|evHaltNote|—/.test(fp[0])
          && fu.length === 1 && /tr\.ov\.evHalt/.test(fu[0]) && !/evRestartStoppedNote|evHaltNote|—/.test(fu[0]), J([fc, fa, fp, fu])); }
      ok("§1.4 N 照連著的交易所算;0 筆整行不出(事件也空時只剩 label + 空態句)",
        !!paintEv({ orders: [{ ...CAP, ts: now - 8 * 86400 }] }).some((n) => n.className === "pf-acts ev-fills")
        && !paintEv({ orders: [{ ...CAP, exchange: "paper" }], venues: { president: { credentials: true, pair: true, order: true, account: true } } }).some((n) => n.className === "pf-acts ev-fills")
        && (() => { const e = paintEv({ orders: [] }); return e.some((n) => n.className === "pf-state" && n.textContent === "tr.ov.evEmpty") && !e.some((n) => n.className === "ev-list"); })());
      { const say = (a) => a.filter((n) => n.className === "pf-state").map((n) => n.textContent).join(), at = (o, r = {}) => paintEv({ orders: [], ...r }, 7, o);
        ok("紀錄不到兩筆又沒有事件:整塊不出(連標題);有事件、讀不到照出;兩筆以上或舊的來源沒帶 total 時照舊一句", [0, 1].every((total) => at({ total }).length === 1)
          && at({ total: 1 }, { order_errors: [err] }).some((n) => n.className === "ev-row") && say(at({ total: 0, uiErr: true })) === "tr.ov.evUnreach" && [2, null].every((total) => say(at({ total })) === "tr.ov.evEmpty"), J([0, 1, 2, null].map((total) => say(at({ total })))));
        { const got = [0, 1].map((total) => at({ total }, { orders: [CAP] })), z = flat(vm.runInContext("trOvEvents(TR.st.report, true)", ctx));
          ok("紀錄不到兩筆、沒有事件但有成交:只留標題那一行(事件/成交 N 筆 · 看交易歷史),底下沒有句子;缺策略或金額照舊整塊不出",
            got.every((a) => a[0].kids.length === 1 && a[0].kids[0].className === "pf-sec" && a.some((n) => n.className === "label" && n.textContent === "tr.ov.events") && a.some((n) => n.className === "pf-acts ev-fills") && say(a) === "")
            && z.length === 1 && say(at({ total: 2 }, { orders: [CAP] })) === "tr.ov.evEmpty" && say(at({ total: 1, uiErr: true }, { orders: [CAP] })) === "tr.ov.evUnreach", J([got.map((a) => a[0].textContent), z.length])); }
        ok("還不知道有幾筆紀錄:寫載入中,不先寫「沒有事件」再收掉", say(at({ curve: null })) === "tr.loading" && say(at({ curve: null, curveErr: true })) === "tr.ov.evEmpty"); }
      /* d0 釘在台北當天 12:00:這條要 d0-60 與 d0-120 落在同一天、d0-86400-60 落在前一天。用真的現在時刻的話,
         00:00–00:02 之間跑 d0-120 會跨到前一天、多分出一組而假紅;中午離兩邊的午夜都夠遠 */
      { const d0 = Math.floor((Date.now() / 1000 + 8 * 3600) / 86400) * 86400 + 12 * 3600 - 8 * 3600, e2 = [{ ts: d0 - 60, symbol: "A", error: "x" }, { ts: d0 - 120, symbol: "B", error: "y" }, { ts: d0 - 86400 - 60, symbol: "C", error: "z" }];
        const ev = paintEv({ order_errors: e2 }), list = ev.find((n) => n.className === "ev-list"), groups = list ? list.kids.filter((k) => k.className === "ev-group") : [];
        ok("§1.2 DOM:.ev-list(role=region、aria-labelledby 指向 label 的 id)> 一天一組 .ev-group > .ev-day + .ev-row…;列只 append 到當天那組", !!list && list.attrs.role === "region" && list.attrs["aria-labelledby"] === "tr-ev-label"
          && ev.some((n) => n.className === "label" && n.id === "tr-ev-label") && groups.length === 2 && groups[0].kids[0].className === "ev-day" && groups[0].kids.filter((k) => k.className === "ev-row").length === 2
          && groups[1].kids.filter((k) => k.className === "ev-row").length === 1 && !list.kids.some((k) => k.className === "ev-row" || k.className === "ev-day"), J(groups.map((g) => g.kids.map((k) => k.className)))); }
      ok("§1.3 tabindex 只在溢出時加:trPaintOver 畫完事件後叫 trEvListFocus;scrollHeight > clientHeight 才 tabIndex 0,否則拿掉", /out\.appendChild\(trOvEvents\(r, z\)\);\n\s*box\.textContent = ""; box\.appendChild\(out\); trKeepTop\(box, top\);\n\s*trEvListFocus\(box\);/.test(src)
        && /if \(list\.scrollHeight > list\.clientHeight\) list\.tabIndex = 0; else list\.removeAttribute\("tabindex"\);/.test(cutF("trEvListFocus")));
      { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
        ok("§1.2 CSS:.ev-list max-height 240 直向捲動、不 contain;.ev-group relative;.ev-day sticky top 0、底色 --bg-body、margin 改 padding;.ev-fills 12px ink-3", /\.ev-list \{ max-height: 240px; overflow-y: auto; \}/.test(css)
          && !/\.ev-list \{[^}]*overscroll-behavior/.test(css) && /\.ev-group \{ position: relative; \}/.test(css)
          && /\.ev-day \{ position: sticky; top: 0; z-index: 1; background: var\(--bg-body\); margin: 0; padding: var\(--space-12\) 0 var\(--space-4\);/.test(css)
          && /\.ev-fills \{ gap: var\(--space-6\); font-size: 12px; color: var\(--ink-3\); \}/.test(css)); }
      { const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
        ok("§1.4 文案兩語:成交 {n} 筆 · / {n} fills · / {n} fill ·;連結字的名詞 = 分頁標籤(交易歷史 / Order History)", S.includes('"tr.ov.evFills": "成交 {n} 筆 ·"') && S.includes('"tr.ov.evFillsOne": "成交 {n} 筆 ·"')
          && S.includes('"tr.ov.evFills": "{n} fills ·"') && S.includes('"tr.ov.evFillsOne": "{n} fill ·"') && S.includes('"tr.ov.evFillsLink": "看交易歷史"') && S.includes('"tr.ov.evFillsLink": "View order history"')); } }
    { const paintUi = (ui) => { ctx.TR = { st: { report: {} }, list: [], ov: { days: 7, ui, uiErr: false } }; return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((n) => n.className === "ev-row").map((r) => r.textContent); };
      const d0 = Math.floor(Date.now() / 1000), first = paintUi([{ ts: d0 - 60, type: "resume" }]);
      const again = paintUi([{ ts: d0 - 30, type: "resume_wait" }, { ts: d0 - 120, type: "halt" }, { ts: d0 - 200, type: "resume" }]);
      const n = (rows, re) => rows.filter((x) => re.test(x)).length;
      ok("稽核 0127b1 P1-6:第一次啟動寫「已啟動下單」、暫停之後的才寫「已恢復下單」(先照時間排);兩種都不帶說明(不再「已恢復下單 — 恢復下單」)",
        first.length === 1 && n(first, /tr\.ov\.evStart/) === 1 && n(again, /tr\.ov\.evResume/) === 1 && n(again, /tr\.ov\.evStart/) === 1 && ![...first, ...again].some((x) => /tr\.ov\.ev(Start|Resume).*—/.test(x)), J([first, again]));
      // 主機重開後停住也算暫停(同網頁):雲端的 ui 流裡那一筆、或這台電腦的機器事件(r.events,ts 是 ISO 字串)在前 → 「已恢復下單」
      const paintEv = (ui, events) => { ctx.TR = { st: { report: { events } }, list: [], ov: { days: 7, ui, uiErr: false } }; return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row").map((x) => x.textContent); };
      const iso = (sec) => new Date(sec * 1000).toISOString();
      { // 用戶把停損改大、剛好蓋得住(api stop_covers):這台電腦的事件列不列;改小、單位不同、讀不懂的照列
        const n = (o) => paintEv([], [{ ts: iso(d0 - 100), type: "protect_not_resized", payload: { venue: "coinw", symbol: "BTCUSDT", side: "long", reason: "no_stop_by_user", change: "resized", price: "50,000", stop_qty: "0.008 BTC", qty: "0.003 BTC", ...o } }]).length;
        const got = [{}, { stop_qty: "0.003 BTC" }, { stop_qty: "0.002 BTC" }, { stop_qty: "8 張" }, { stop_qty: "?" }, { stop_qty: undefined }, { change: "cancelled" }].map(n);
        ok("停損被改大或剛好蓋得住:不列;改小、單位不同、數量讀不懂、撤光的照列", J(got) === J([0, 0, 1, 1, 1, 1, 1]), J(got)); }
      { // 設計稽核 0157 S2:hang_watch 的暫停(P3)跟「下單程式反覆卡住」(P1)±2 分鐘內是同一件事,只留 P1;拿不到 P1、或超過 2 分鐘照列
        const hh = (rows) => rows.filter((x) => /tr\.ov\.evHaltAuto/.test(x) && /tr\.ov\.evHaltHangNote/.test(x)).length;
        const p1 = { ts: d0 - 100, type: "reconciler_hang_halted", data: {} }, hw = (dt) => ({ ts: d0 - 100 + dt, type: "halt", data: { source: "hang_watch" } });
        // P1 是重生後的對帳器啟動完才發:暫停在 P1 前 2 分鐘內到前 15 分鐘(P1 晚到)都算同一件;P1 早於暫停超過 2 分鐘、或晚超過 15 分鐘就不是
        const both = paintEv([p1, hw(1)], []), late = paintEv([p1, hw(-600)], []), far = paintEv([p1, hw(130)], []), tooLate = paintEv([p1, hw(-901)], []), alone = paintEv([hw(1)], []);
        ctx.TR = { st: { report: { halt: { halted: true, source: "hang_watch", at: iso(d0 - 99) }, events: [{ ts: iso(d0 - 100), type: "reconciler_hang_halted", payload: {} }] } }, list: [], ov: { days: 7, ui: [], uiErr: false } };
        const local = flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row").map((x) => x.textContent);
        ctx.TR = { st: { report: { halt: { halted: true, source: "hang_watch", at: iso(d0 - 99) }, events: [] } }, list: [], ov: { days: 7, ui: [], uiErr: false } };
        const localAlone = flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row").map((x) => x.textContent);
        ok("設計稽核 0157 S2:雲端事件流與這台電腦現況的 hang_watch 暫停,reconciler_hang_halted 在前 2 分鐘到後 15 分鐘內就不列;超出、或拿不到 P1 照列",
          hh(both) === 0 && hh(late) === 0 && hh(far) === 1 && hh(tooLate) === 1 && hh(alone) === 1 && hh(local) === 0 && hh(localAlone) === 1 && both.some((x) => /tr\.ov\.evHangHalted/.test(x)), J({ both, late, far, tooLate, alone, local, localAlone }));
        // 多帳戶:兩個帳戶差不多時間各自停住,只收同一個帳戶的那一列;帳戶視圖從狀態檔畫的那一列同規則
        const A = (e, account) => ({ ...e, data: { ...e.data, account } });
        const two = paintEv([A(p1, "okx"), A(hw(1), "okx"), A(hw(2), "bybit__a2")], []);
        const lens = (account) => { ctx.TR = { st: { report: { __acct: "okx", halt: { halted: true, source: "hang_watch", at: iso(d0 - 99) }, events: [{ ts: iso(d0 - 100), type: "reconciler_hang_halted", payload: { account } }] } }, list: [], ov: { days: 7, ui: [{ ts: d0 - 99, type: "halt", data: { source: "web", account: "bybit__a2" } }], uiErr: false } };
          return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row").map((x) => x.textContent); };
        // 這台電腦從畫面暫停一個帳戶:ui 那筆沒有帳戶,帳戶視圖不能再從狀態檔多畫一列
        ctx.TR = { st: { report: { __acct: "okx", halt: { halted: true, source: "web", at: iso(d0 - 99) }, events: [] } }, list: [], ov: { days: 7, ui: [{ ts: d0 - 99, type: "halt", venue: null }], uiErr: false } };
        const own = flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row");
        // 看著一個帳戶:別的帳戶那句「按這個帳戶的啟動下單」不能出現;沒帶帳戶的照列。機器事件(payload)與平台事件(data)都要
        const scoped = (__acct) => { const x = (account) => ({ cause: "hang", keys: "BTCUSDT#m(m)", ...(account ? { account } : {}) });
          ctx.TR = { st: { report: { ...(__acct ? { __acct } : {}), events: ["okx", "bybit__a2", ""].map((a) => ({ ts: iso(d0 - 50), type: "execution_interrupted", payload: x(a) })) } }, list: [], ov: { days: 7, ui: ["okx", "bybit__a2", ""].map((a) => ({ ts: d0 - 40, type: "execution_interrupted", data: x(a) })), uiErr: false } };
          return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((n) => n.className === "ev-row").length; };
        ok("帳戶視圖只列這個帳戶與整台的事件;全部帳戶都列", scoped("okx") === 4 && scoped("") === 6, J([scoped("okx"), scoped("")]));
        ok("從畫面暫停一個帳戶:事件列只有一列", own.length === 1, J(own.map((x) => x.textContent)));
        ok("多帳戶:卡住暫停兩列只在同一個帳戶才合併;別的帳戶同一刻停住不會少一列", hh(two) === 1 && hh(lens("okx")) === 0 && hh(lens("bybit__a2")) === 1, J({ two, okx: lens("okx"), other: lens("bybit__a2") })); }
      { // agent 自己按的急停(Wei 12-16):這台電腦從狀態檔畫的那一列跟雲端事件流同字「已暫停下單」;對帳器的照舊「已自動暫停下單」
        const stRow = (source) => { ctx.TR = { st: { report: { halt: { halted: true, source, at: iso(d0 - 99) }, events: [] } }, list: [], ov: { days: 7, ui: [], uiErr: false } };
          return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row").map((x) => x.textContent); };
        const loc = stRow("agent"), rec = stRow("reconciler"), cl = paintEv([{ ts: d0 - 99, type: "halt", data: { source: "agent", reason: "x" } }], []);
        const dLoc = stRow("desktop-agent");
        ok("desktop-agent 急停的狀態檔那列同 agent:tr.ov.evHalt、不是 evHaltAuto", dLoc.length === 1 && /tr\.ov\.evHalt(?!Auto)/.test(dLoc[0]) && !/evHaltAuto/.test(dLoc[0]), J(dLoc));
        ok("agent 急停的事件列:這台電腦(狀態檔)與雲端都是 tr.ov.evHalt、不是 evHaltAuto;對帳器的狀態檔那列仍是 evHaltAuto",
          loc.length === 1 && /tr\.ov\.evHalt(?!Auto)/.test(loc[0]) && !/evHaltAuto/.test(loc[0]) && cl.length === 1 && /tr\.ov\.evHalt(?!Auto)/.test(cl[0])
          && rec.length === 1 && /tr\.ov\.evHaltAuto/.test(rec[0]), J({ loc, rec, cl })); }
      { // 0.1.46:兩支策略各一列「K 棒沒到位」以前字一模一樣;雲端用 api 的 strategy_label,這台電腦的事件查清單
        const rowsOf = (ui, events, list) => { ctx.TR = { st: { report: { events } }, list, ov: { days: 7, ui, uiErr: false } }; return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row").map((x) => x.textContent); };
        const cloud = rowsOf([{ ts: d0 - 60, type: "bar_stale", data: { strategy: "a_1m", minutes: 7 }, strategy_label: "台指期籌碼" },
          { ts: d0 - 90, type: "bar_stale", data: { strategy: "b_1m", minutes: 7 }, strategy_label: "b_1m" }], [], []);
        const local = rowsOf([], [{ ts: iso(d0 - 60), type: "strategy_failed", payload: { strategy: "a_1m" } },
          { ts: iso(d0 - 90), type: "scheduler_error", payload: { strategy: "c_1m" } }], [{ name: "a_1m", displayName: "台指期籌碼" }, { name: "c_1m", displayName: "到 t.me/x" }]);
        // 0.1.56 Wei:K 棒沒到位讀不到名稱只拿掉策略段、列照畫,不退代號(只有這一型;其他型別照舊退代號)
        ok("事件列帶策略:雲端有名稱的那列寫名稱、K 棒沒到位沒名稱那列照畫但不寫代號;這台電腦查清單、網址名稱退代號",
          cloud.length === 2 && cloud[0].includes("台指期籌碼") && !cloud.some((x) => x.includes("b_1m")) && local.length === 2 && local[0].includes("台指期籌碼") && local[1].includes("c_1m") && !local[1].includes("t.me"), J([cloud, local]));
        // 雲端兩支同名:api 的 strategy_label 是「名稱（代號）」;K 棒沒到位兩列都只寫名稱(同網頁),策略失敗那列照 §3.1 留後綴
        const dup = rowsOf([{ ts: d0 - 60, type: "bar_stale", data: { strategy: "a_1m", symbol: "TXF", minutes: 7 }, strategy_label: "台指期籌碼（a_1m）" },
          { ts: d0 - 90, type: "bar_stale", data: { strategy: "b_1m", symbol: "TXF", minutes: 7 }, strategy_label: "台指期籌碼（b_1m）" },
          { ts: d0 - 120, type: "strategy_failed", data: { strategy: "b_1m" }, strategy_label: "台指期籌碼（b_1m）" }], [], []);
        ok("雲端同名:K 棒沒到位兩列都寫「台指期籌碼」、不出代號;策略失敗那列照帶「（b_1m）」",
          dup.length === 3 && dup.slice(0, 2).every((x) => x.includes("台指期籌碼") && !/[ab]_1m/.test(x)) && dup[2].includes("台指期籌碼（b_1m）"), J(dup));
        ctx.TR = { st: { report: { events: [], order_errors: [{ ts: iso(d0 - 60), symbol: "TXF", error: "x", strategies: ["a_1m", "c_1m"] }] } },
          list: [{ name: "a_1m", displayName: "台指期籌碼" }, { name: "c_1m", displayName: "到 t.me/x" }], ov: { days: 7, ui: [], uiErr: false } };
        const t0 = ctx.t; ctx.t = (k, v) => { let x = k === "tr.ov.evStratTwo" ? "策略「{a}」、「{b}」" : k; if (v) for (const n in v) x = x.split("{" + n + "}").join(v[n]); return x; };
        const spans = (() => { try { return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)); } finally { ctx.t = t0; } })();
        const nameSpan = spans.find((x) => x.text === "台指期籌碼"), codeSpan = spans.find((x) => x.text === "c_1m");
        ok("下單失敗那列的策略段:名稱一般字、讀不到名稱的寫代號 mono(trStratEl)", !!nameSpan && nameSpan.className === "" && !!codeSpan && codeSpan.className === "mono", J(spans.map((x) => [x.className, x.text]))); }
      { // 留存 B2(retention-findings-2026-12-04):這台電腦的機器事件照 api _EVENTS_MERGE_BY 合併——型別＋台北日＋策略,只合併畫面;字照 SPEC-0170-event-merge
        const rowsN = (TRx) => { ctx.TR = TRx; return flat(vm.runInContext("TR = this.TR; trOvEvents(TR.st.report)", ctx)).filter((x) => x.className === "ev-row"); };
        const paintN = (events, states, env = "local") => rowsN({ env, st: { report: { events, states } }, list: [{ name: "a", displayName: "測試-0050" }], ov: { days: 7, ui: [], uiErr: false } });
        const txt = (rows) => rows.map((x) => x.textContent), btnOf = (row) => flat(row).find((n) => n.tag === "button") || null;
        const headCls = (row) => { const body = row.kids.find((k) => k.className === "body"); const h = body && body.kids[0]; return h ? h.className : null; };
        const day0 = Math.floor((d0 + 8 * 3600) / 86400) * 86400 - 8 * 3600;   // 今天台北 00:00
        const fail = (sec, error, strategy = "a", extra = {}) => ({ ts: iso(sec), type: "strategy_failed", payload: Object.assign({ strategy, exit_code: 1, error }, extra) });
        const KE = "Traceback (most recent call last):\n  File \"x.py\", line 2998\nKeyError: 'High'\n", ND = "lib.data.DataAccessError: Blave data is not reachable";
        const run = (from, n, error = KE) => Array.from({ length: n }, (_, i) => fail(from + i * 360, error));
        const yStart = day0 - 86400 + 3600, ev80 = run(yStart, 80), lastY = yStart + 79 * 360;
        const hm = (sec) => { const d = new Date(sec * 1000); return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"); };
        const span = (first, reason) => 'tr.ov.evStrategyFailedSpan|{"first":"' + first + '","reason":"' + reason + '"}';
        const r80 = paintN(ev80, {}), t80 = txt(r80);
        ok("留存 B2 80 筆同原因、同一個台北日 → 一列:×80、說明「{first} 起,程式出錯」(不寫最後一次、不印例外原文)、接〔請 agent 查原因〕",
          r80.length === 1 && /×80/.test(t80[0]) && t80[0].includes(span(hm(yStart), "tr.ov.evStrategyFailedReasonCode")) && !/"last"/.test(t80[0])
          && !t80[0].includes("KeyError") && !t80[0].includes("Traceback") && t80[0].includes("測試-0050") && !!btnOf(r80[0]) && btnOf(r80[0]).textContent === "tr.err.ask");
        const mid = ev80.slice(); mid.splice(40, 0, fail(yStart + 39 * 360 + 100, ND));
        const mixed = txt(paintN(mid, {}));
        ok("留存 B2 中間夾一筆不同原因:照 api 只看策略、照樣併成一列 ×81,原因寫最近一次那筆", mixed.length === 1 && /×81/.test(mixed[0]) && mixed[0].includes(span(hm(yStart), "tr.ov.evStrategyFailedReasonCode")));
        const rND = paintN(ev80.concat([fail(lastY + 100, ND)]), {});
        ok("留存 B2 最近一次是沒有資料權限:原因寫那句、不接查原因鈕(那種接資料閘門的鈕)", rND.length === 1 && /×81/.test(rND[0].textContent)
          && rND[0].textContent.includes("tr.ov.evStrategyFailedReasonNoData") && !btnOf(rND[0]));
        const cross = txt(paintN(run(day0 - 2 * 86400 + 3600, 30).concat(run(day0 - 86400 + 3600, 50)), {}));
        ok("留存 B2 跨台北日 → 每天一列(×30、×50)", cross.length === 2 && cross.some((x) => /×30/.test(x)) && cross.some((x) => /×50/.test(x)));
        const two = txt(paintN(run(yStart, 3).concat([fail(yStart + 10, KE, "b"), fail(yStart + 20, KE, "b")]), {}));
        ok("留存 B2 不同策略不併", two.length === 2 && two.some((x) => /×3/.test(x)) && two.some((x) => /×2/.test(x)));
        const r1 = paintN([fail(yStart, KE)], {});
        ok("留存 B2 只有一筆:沒有 ×N、說明只寫原因(不寫「起」、沒有舊句)、照樣接查原因鈕", r1.length === 1 && !/×/.test(r1[0].textContent) && r1[0].textContent.includes("— tr.ov.evStrategyFailedReasonCode")
          && !r1[0].textContent.includes("tr.ov.evStrategyFailedSpan") && !r1[0].textContent.includes("tr.ov.evStrategyFailedNote") && !!btnOf(r1[0]));
        const back = paintN(ev80, { a: { updated_at: lastY + 300 } }), notYet = paintN(ev80, { a: { updated_at: lastY - 300 } });
        ok("留存 B2 最後一次失敗之後又成功寫出訊號 → 標「已恢復」、標題退一般字、不出鈕;還沒成功過的照 P2 強調色、有鈕",
          back.length === 1 && back[0].textContent.includes("tr.ov.evRecovered") && headCls(back[0]) === "" && !btnOf(back[0])
          && notYet.length === 1 && !notYet[0].textContent.includes("tr.ov.evRecovered") && headCls(notYet[0]) === "hl" && !!btnOf(notYet[0]));
        const rT = paintN(run(yStart, 2).concat([fail(lastY + 50, "UsStockUnavailable: Yahoo answered 429", "a", { transient: true })]), {});
        ok("留存 B2 資料源這輪沒回應(transient):原因寫固定句、不印上游原文、不出查原因鈕(會自己好)", rT.length === 1 && rT[0].textContent.includes("tr.ov.evStrategyFailedReasonTransient")
          && !rT[0].textContent.includes("Yahoo") && !btnOf(rT[0]));
        // 期貨三大法人天數不夠(TwHistoryShort):認型別、不比中文;標題與說明換自己的字,接那顆鈕;transient 的照舊
        const HS_SAY = "資料不足：期貨三大法人（TX）在這台電腦只連續收到 3 個交易日（2026-09-22 起），策略要從 2026-09-01 起。這次沒有算。", HS = "fetch_data() raised while checking freshness: x\nlib.data.TwHistoryShort: " + HS_SAY + "\n";
        const hs1 = paintN([fail(yStart, HS)], {}), hs3 = paintN(run(yStart, 3, HS), {}), hsBack = paintN(run(yStart, 3, HS), { a: { updated_at: lastY } });
        ok("天數不夠:一次的標題＋說明、三次的「{first} 起」、都有鈕;恢復後標已恢復、沒有鈕", hs1.length === 1 && hs1[0].textContent.includes("tr.ov.evHistoryShort") && hs1[0].textContent.includes("tr.ov.evHistoryShortNote") && !hs1[0].textContent.includes("evStrategyFailed") && !!btnOf(hs1[0])
          && hs3.length === 1 && hs3[0].textContent.includes('tr.ov.evHistoryShortSpan|{"first":"' + hm(yStart) + '"}') && /×3/.test(hs3[0].textContent) && !!btnOf(hs3[0]) && headCls(hs3[0]) === "hl"
          && hsBack[0].textContent.includes("tr.ov.evRecovered") && !btnOf(hsBack[0]), txt(hs1.concat(hs3)));
        const hsT = paintN([fail(yStart, HS, "a", { transient: true }), fail(yStart + 9, "lib.data.TwCalendarUnavailable: 暫時不能算", "b", { transient: true })], {});
        ok("抓不到交易日清單(transient):照舊「策略執行失敗／資料源沒回應」、沒有鈕", hsT.length === 2 && hsT.every((x) => x.textContent.includes("tr.ov.evStrategyFailedReasonTransient") && !x.textContent.includes("evHistoryShort") && !btnOf(x)));
        const rNone = paintN([{ ts: iso(yStart), type: "strategy_failed", payload: { strategy: "a" } }, { ts: iso(yStart + 60), type: "strategy_failed", payload: { strategy: "a" } }], {});
        ok("留存 B2 沒有錯誤輸出:原因寫沒有留下錯誤訊息、接查原因鈕", rNone.length === 1 && rNone[0].textContent.includes(span(hm(yStart), "tr.ov.evStrategyFailedReasonNone")) && !!btnOf(rNone[0]));
        const others = txt(paintN([{ ts: iso(yStart), type: "scheduler_error", payload: { strategy: "a" } }, { ts: iso(yStart + 60), type: "scheduler_error", payload: { strategy: "a" } },
          { ts: iso(yStart), type: "bar_stale", payload: { strategy: "a", minutes: 3 } }, { ts: iso(yStart + 60), type: "bar_stale", payload: { strategy: "a", minutes: 9 } },
          { ts: iso(yStart + 120), type: "bar_stale", payload: { strategy: "a", minutes: 1, computed: true } },
          { ts: iso(yStart), type: "exchange_unreachable", payload: { venue: "binance" } }, { ts: iso(yStart + 60), type: "exchange_unreachable", payload: { venue: "binance" } }], {}));
        ok("留存 B2 排程器出錯、K 棒沒到位同樣併(computed 的那筆不算、不搶代表);名單外的型別一筆一列",
          others.length === 4 && others.filter((x) => /tr\.ov\.evSchedErr/.test(x) && /×2/.test(x)).length === 1 && others.filter((x) => /tr\.ov\.evBarStale/.test(x) && /×2/.test(x) && /minutes":9/.test(x)).length === 1
          && others.filter((x) => /tr\.ov\.evExUnreach/.test(x)).length === 2);
        const twoDays = paintN(run(day0 - 2 * 86400 + 3600, 3).concat(run(day0 - 86400 + 3600, 4)), { a: { updated_at: d0 } });
        const recRows = twoDays.filter((x) => x.textContent.includes("tr.ov.evRecovered"));
        ok("留存 B2 P3 已恢復只標這支策略最新那一列(前一天那列照舊強調色、有鈕)", twoDays.length === 2 && recRows.length === 1 && recRows[0].textContent.includes("×4")
          && twoDays.filter((x) => !x.textContent.includes("tr.ov.evRecovered")).every((x) => headCls(x) === "hl" && !!btnOf(x)));
        const tieA = { id: 10, ts: yStart, type: "strategy_failed", payload: { strategy: "a", error: KE } }, tieB = { id: 11, ts: yStart, type: "strategy_failed", payload: { strategy: "a", error: ND } };
        const tie1 = txt(paintN([tieA, tieB], {})), tie2 = txt(paintN([tieB, tieA], {}));
        ok("留存 B2 P3 同一秒兩筆:代表列是 id 大的那筆(兩種排列都一樣)", tie1.length === 1 && tie1[0].includes("ReasonNoData") && tie2.length === 1 && tie2[0].includes("ReasonNoData"));
        const cl = rowsN({ env: "cloud", st: { report: { events: [], states: {} } }, list: [], ov: { days: 7, ui: [{ ts: lastY, first_ts: yStart, count: 80, level: "P2", type: "strategy_failed", data: { strategy: "a", error: KE }, strategy_label: "測試-0050" }], uiErr: false } });
        const clRec = rowsN({ env: "cloud", st: { report: { events: [], states: { a: { updated_at: lastY + 60 } } } }, list: [], ov: { days: 7, ui: [{ ts: lastY, first_ts: yStart, count: 80, level: "P2", type: "strategy_failed", data: { strategy: "a", error: KE }, strategy_label: "測試-0050" }], uiErr: false } });
        ok("留存 B2 雲端 api 已併好的那一列畫成同一句、接查原因鈕;已恢復時 api 的 P2 也退一般字、不出鈕", cl.length === 1 && /×80/.test(cl[0].textContent)
          && cl[0].textContent.includes(span(hm(yStart), "tr.ov.evStrategyFailedReasonCode")) && !cl[0].textContent.includes("KeyError") && !!btnOf(cl[0])
          && clRec.length === 1 && clRec[0].textContent.includes("tr.ov.evRecovered") && headCls(clRec[0]) === "" && !btnOf(clRec[0]));
        // 〔請 agent 查原因〕:原文先過主行程遮蔽(同 main.js redact-text handler)才進提示詞;只填輸入框、不送出;埋點 ev_fail_ask
        const RD = require(path.join(__dirname, "..", "shell", "redact.js"));
        const realRedact = (x) => { const o = RD.redact(String(x || ""), []); return Promise.resolve(o.split(RD.EXCLUDED).join("").split(RD.MASK).join("").trim() ? o : ""); };
        const flush = async () => { for (let i = 0; i < 5; i++) await new Promise((res) => setTimeout(res, 0)); };
        const ta = { value: "", focused: 0, focus() { this.focused++; } }, tracked = [], $0 = ctx.$;
        Object.assign(ctx, { $: (id) => (id === "ta" ? ta : $0(id)), autosize: () => {}, trackFeature: (n) => tracked.push(n) });
        const ask = async (events, env = "local", redact = realRedact, pre = "") => {
          ta.value = pre; ctx.window.blave = redact ? { redactText: redact } : {};
          const rows = paintN(events, {}, env), b = rows.length ? btnOf(rows[0]) : null;
          if (!b || !b.on || !b.on.click) return null;
          b.on.click(); await flush(); return ta.value; };
        const fakeVal = ["abcdef", "123456"].join("");   // 拆開寫:整串字面值會被 gitleaks 當成金鑰
        const leak = "Traceback\nFileNotFoundError: /Users/bob/Blave/x.csv via https://a.example/q?apikey=" + fakeVal + "\n";
        tracked.length = 0;
        const p1 = await ask(run(yStart, 3, leak));
        ok("留存 B2 P2-b 查原因:提示詞帶名稱、次數與遮過的原文(家目錄與 ?apikey= 遮掉);只填輸入框、埋 ev_fail_ask",
          typeof p1 === "string" && p1.startsWith("tr.ov.evFailAskPrompt|") && p1.includes('"name":"測試-0050"') && p1.includes('"n":3') && p1.includes("~/Blave/x.csv")
          && p1.includes("?…") && !p1.includes("bob") && !p1.includes(fakeVal) && tracked.join() === "ev_fail_ask" && ta.focused > 0);
        const pH = await ask(run(yStart, 3, HS));
        ok("天數不夠的查原因:自己那句(不叫 agent 修)、只放型別後面那一句", pH === 'tr.ov.evHistoryShortAsk|' + JSON.stringify({ name: "測試-0050", err: HS_SAY }), pH);
        const p2 = await ask(run(yStart, 2, "Traceback\nValueError: token sk-abcdefghijklmnopqrstuvwxyz0123 rejected\n"));
        ok("留存 B2 P2-b 遮完還帶遮罩記號 → 提示詞的錯誤寫「錯誤訊息含敏感字串，請看 strategy.log」(稽核 P3-e:不說沒有留下錯誤訊息)", typeof p2 === "string" && p2.includes('"err":"tr.ov.evFailAskSensitive"') && !p2.includes("sk-") && !p2.includes("⟦R"));
        const p3 = await ask(run(yStart, 2, "Traceback\nOSError: no preload\n"), "local", null);
        ok("留存 B2 P2-b 遮不到(沒有 redactText)→ 提示詞的錯誤寫沒有留下錯誤訊息、不帶原文", typeof p3 === "string" && p3.includes('"err":"tr.ov.evStrategyFailedReasonNone"') && !p3.includes("no preload"));
        const p4 = await ask([fail(yStart, KE)], "cloud", realRedact, "我想問  ");
        ok("留存 B2 查原因:雲端視角用雲端那句、只一次用不帶次數那句;輸入框已有字就接在下一行", typeof p4 === "string" && p4.startsWith("我想問\ntr.ov.evFailAskPromptCloudOnce|") && p4.includes("KeyError: 'High'"));
        const p5 = await ask(run(yStart, 2), "cloud");
        ok("留存 B2 查原因:雲端多次用 tr.ov.evFailAskPromptCloud", typeof p5 === "string" && p5.startsWith("tr.ov.evFailAskPromptCloud|") && p5.includes('"n":2'));
        ctx.$ = $0; }
      const cloudMrs = paintEv([{ ts: d0 - 30, type: "resume" }, { ts: d0 - 120, type: "machine_restart_stopped", data: { downtime_s: 600 } }], []);
      const localMrs = paintEv([{ ts: d0 - 30, type: "resume" }], [{ ts: iso(d0 - 120), type: "machine_restart_stopped", payload: { downtime_s: 600 } }]);
      const afterMrs = paintEv([{ ts: d0 - 120, type: "resume" }], [{ ts: iso(d0 - 30), type: "machine_restart_stopped", payload: {} }]);
      ok("事件列:主機重開後停住(machine_restart_stopped)在前也算暫停 → 「已恢復下單」;雲端 ui 流與機器事件兩種來源都認;在後面的不影響前面那次啟動",
        n(cloudMrs, /tr\.ov\.evResume/) === 1 && n(cloudMrs, /tr\.ov\.evRestartStopped/) === 1 && n(localMrs, /tr\.ov\.evResume/) === 1 && n(localMrs, /tr\.ov\.evStart/) === 0
        && n(afterMrs, /tr\.ov\.evStart/) === 1 && n(afterMrs, /tr\.ov\.evResume/) === 0, J([cloudMrs, localMrs, afterMrs])); }
    { const one = { ...CAP, ts: now - 30, signed_diff: -1 }, all = paintHist([CAP, CAP_SPEC, BTC, one]), syms = all.filter((n) => n.tag === "span" && (n.className === "mono" || n.className === "") && n.kids.some((k) => k && k.className === "mkt-tag")).map((n) => n.textContent);
      ok("spec-0.1.13 #14 下單紀錄:群益單「大台（TX2610）」;只有別名的口數單(TMF)只寫商品名;加密單照舊代號;台指期小標寫期貨不寫合約",
        syms.includes("tr.txfProd.txf（TX2610）tr.mkt.fut") && syms.includes("tr.txfProd.tmftr.mkt.fut") && syms.includes("BTCUSDTtr.mkt.swap"), J(syms));
      ok("spec-0.1.13 #4 下單紀錄:1 口用單數 key(tr.lotUnit),2 口照舊複數", all.some((n) => n.className === "amt mono" && n.textContent === "1tr.lotUnit") && all.some((n) => n.className === "amt mono" && n.textContent === "2tr.lotsUnit")); }
    { // 真資料的形狀(audit-0.1.13-desktop D1):orders.jsonl 的 symbol 是帳本 key TXF,月份合約在 legs[].resolved_symbol
      const REAL = { ts: now - 20, action: "BUY", symbol: "TXF", exchange: "capital", asset_spec: { type: "futures_contracts", contract_value: 200 }, signed_diff: 2,
        legs: [{ signed_diff: 2, reduce_only: false, fill_price: 23000, executed_qty: 2, exchange: "capital", resolved_symbol: "TX2610" }] };
      const OLD = { ...REAL, ts: now - 10, legs: [{ signed_diff: 2, executed_qty: 2, fill_price: 23000, exchange: "capital" }] };
      const syms = paintHist([REAL, OLD]).filter((n) => n.tag === "span" && n.kids.some((k) => k && k.className === "mkt-tag")).map((n) => n.textContent);
      ok("#14 真資料:symbol TXF + legs[].resolved_symbol TX2610 → 下單紀錄寫「大台（TX2610）」;舊列沒有 resolved_symbol 只寫商品名(總覽事件自 0.1.20 不列成交)",
        syms.includes("tr.txfProd.txf（TX2610）tr.mkt.fut") && syms.includes("tr.txfProd.txftr.mkt.fut"), J(syms)); }
    { // 沒成交的單(統一 11-04):整筆 signed_diff −6 是平倉上限前的差額,實際送出 1 口、合約 TXFK6——寫送單時的合約與口數
      const NONE = { ts: now - 20, action: "SELL", symbol: "TXF", exchange: "president", asset_spec: { type: "futures_contracts", contract_value: 200 },
        signed_diff: -6, fill_state: "unfilled", legs: [{ signed_diff: 0, reduce_only: true, executed_qty: 0, fill_price: 0, sent_qty: 1, sent_symbol: "TXFK6" }] };
      const OLD = { ...NONE, ts: now - 10, legs: [{ signed_diff: 0, executed_qty: 0, fill_price: 0 }] };
      const rows = paintHist([NONE, OLD]).filter((n) => /^pf-log-row/.test(n.className)), [old, none] = rows;
      const amt = (r) => r.kids.find((k) => k && k.className === "amt mono").textContent;
      ok("未成交的單:寫送單時的合約「大台（TXFK6）」與實際送出 1 口(不是整筆差額 6 口);舊列沒有 sent_* 照舊",
        /tr\.txfProd\.txf（TXFK6）/.test(none.textContent) && amt(none) === "1tr.lotUnit"
        && !/TXFK6/.test(old.textContent) && amt(old) === "6tr.lotsUnit", J([none.textContent, old.textContent])); }
    { // 送出後沒回報成交(runtime pair_unconfirmed_orders 配好的 fill_state);設計稽核 order-history-fill-state-2026-10-28 §4
      const base = { action: "BUY", symbol: "TMF", exchange: "capital", asset_spec: { type: "futures_contracts", contract_value: 10 }, signed_diff: 1 };
      const UNC = { ...base, ts: now - 40, fill_state: "unconfirmed", legs: [{ executed_qty: 0, fill_price: 0 }] };
      const NONE = { ...base, ts: now - 30, action: "SELL", signed_diff: -1, fill_state: "unfilled", legs: [{ executed_qty: 0, fill_price: 0 }] };
      const LATE = { ...base, ts: now - 20, late_fill: true, fill_state: "late", legs: [{ executed_qty: 1, fill_price: 46934, resolved_symbol: "TM2611" }] };
      const LATE0 = { ...base, ts: now - 10, action: "SELL", signed_diff: -1, late_fill: true, fill_state: "late", legs: [{ executed_qty: 1, resolved_symbol: "TM2611" }] };
      const rows = paintHist([UNC, NONE, LATE, LATE0]).filter((n) => /^pf-log-row/.test(n.className));
      const [late0, late, none, unc] = rows, kid = (r, c) => r.kids.find((k) => k && k.className === c);
      const ub = kid(unc, "tr-tipb px");
      ok("下單紀錄 fill_state:未確認 → 動作照「買進」、class act pend;狀態是可 focus 的 button.tr-tipb(aria-describedby=hist-tip、data-fk),沒有原生 title",
        rows.length === 4 && kid(unc, "act pend") && kid(unc, "act pend").textContent === "tr.buy" && !kid(unc, "act buy")
        && ub && ub.tag === "button" && ub.type === "button" && ub.textContent === "tr.fillUnconfirmed" && ub.attrs["aria-describedby"] === "hist-tip" && !!ub.dataset.fk
        && ["mouseenter", "focus", "mouseleave", "blur", "click"].every((e) => typeof ub.on[e] === "function") && !ub.title && !unc.title, J(rows.map((r) => r.textContent)));
      ok("下單紀錄 fill_state:未成交 → 列加 unfilled、「賣出」act pend、狀態 span.px「未成交」無 title",
        none.className === "pf-log-row unfilled" && kid(none, "act pend").textContent === "tr.sell" && kid(none, "px").textContent === "tr.fillNone" && !kid(none, "px").title, J(none.textContent));
      ok("下單紀錄 fill_state:補記 → 照常買賣色、合約月份;有價寫 @ 價,沒價常駐「成交價未回報」(sans);整列沒有 title",
        kid(late, "act buy").textContent === "tr.buy" && /TM2611/.test(late.textContent) && kid(late, "px mono").textContent === "@ 46,934.0"
        && kid(late0, "act sell") && kid(late0, "px").textContent === "tr.pxUnreported" && !kid(late0, "px mono") && !late.title && !late0.title, J([late.textContent, late0.textContent]));
      const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
      ok("文案(設計稽核版):未確認說明講 Blave 怎麼記、不叫用戶做事;未成交;成交價未回報;已送出／補記說明那幾條拿掉",
        S.includes('"tr.fillUnconfirmedTip": "沒回報成交的口數沒算進策略部位。實際部位以券商軟體為準。"') && S.includes('"tr.fillNone": "未成交"') && S.includes('"tr.pxUnreported": "成交價未回報"')
        && S.includes('"tr.pxUnreported": "Price not reported"') && S.includes("\"tr.fillUnconfirmedTip\": \"Lots with no fill report aren't counted in the strategy position. The broker's app shows the actual position.\"")
        && !/tr\.(sentBuy|sentSell|fillNoneTip|fillLateTip)/.test(S + cutF("trPaintHist")));
      const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      ok("CSS:act pend 用 --ink-3、未成交口數 --ink-3;說明氣泡是 fixed 單例 .hist-tip(同 .rob-tip)",
        /\.pf-log-row \.act\.pend \{ color: var\(--ink-3\); \}/.test(css) && /\.pf-log-row\.unfilled \.amt \{ color: var\(--ink-3\); \}/.test(css)
        && /\.tip\.hist-tip \{ position: fixed;[^}]*z-index: var\(--z-dropdown\); \}/.test(css) && /\.tip\.hist-tip\.is-on \{ display: block; \}/.test(css)
        && /document\.body\.appendChild\(trHistTipEl\)/.test(cutF("trHistTipBox")) && /e\.key === "Escape"/.test(cutF("trHistTipBox"))); }
    { // 說明氣泡的開關:hover / focus 開、Esc / blur 收、觸控 focus 後緊接的 click 不收、之後再點一次收
      const mk = (tag) => { const cls = new Set(); const n = { tag, className: "", kids: [], attrs: {}, dataset: {}, style: {}, on: {}, text: "",
        classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
        setAttribute(k, v) { this.attrs[k] = v; }, appendChild(c) { this.kids.push(c); return c; }, addEventListener(e, f) { this.on[e] = f; },
        getBoundingClientRect: () => rect, offsetHeight: 47, getClientRects: () => [1], set textContent(v) { this.text = v; }, get textContent() { return this.text; } }; return n; };
      let rect = { left: 900, top: 32, bottom: 50 }, winOn = null;
      const docOn = {}, winKey = [], body = mk("body"), clock = { t: 1000 };
      const c2 = vm.createContext({ document: { createElement: mk, body, addEventListener: (e, f, cap) => { docOn[e] = [f, cap]; } },
        window: { innerWidth: 1024, innerHeight: 680, blave: { onWindowActive: (f) => { winOn = f; } }, addEventListener: (e, f, cap) => { if (e === "keydown") winKey.push(f, cap); } }, Date: { now: () => clock.t }, Math });
      const escKey = () => { const ev = { key: "Escape", pd: 0, sp: 0, preventDefault() { this.pd++; }, stopPropagation() { this.sp++; } }; winKey[0](ev); return ev; };
      vm.runInContext(src.match(/^let trHistTipEl = [^\n]*/m)[0].replace(/^let /, "var ") + "\n" + ["trEl", "trHistTipBox", "trHistTipShow", "trHistTipHide", "trHistTipBtn"].map(cutF).join("\n"), c2);
      const b = vm.runInContext("trHistTipBtn('未確認成交', '說明', 'hist:x')", c2), tip = () => body.kids[0], on = () => !!tip() && tip().classList.contains("is-on");
      const early = body.kids.length === 1 && tip().id === "hist-tip" && !on();
      b.on.focus(); const shown = on() && tip().text === "說明" && tip().attrs.role === "tooltip" && tip().style.left === "752px" && tip().style.top === "56px";
      b.on.click(); const keptOnTap = on();
      clock.t += 1000; b.on.click(); const toggledOff = !on();
      b.on.mouseenter(); const e1 = escKey(), escOff = !on() && e1.pd === 1 && e1.sp === 1 && winKey[1] === true;
      const e2 = escKey(), escPass = e2.pd === 0 && e2.sp === 0;   // 泡泡已收:這一下照常往下傳(關框)
      b.on.focus(); b.on.blur(); const blurOff = !on();
      rect = { left: 10, top: 642, bottom: 660 }; b.on.focus(); const above = on() && tip().style.top === "589px";
      docOn.scroll[0](); const scrollOff = !on() && docOn.scroll[1] === true;
      b.on.focus(); winOn(false); const winOff = !on();
      ok("說明氣泡:按鈕一建就先建好氣泡(讀屏);focus 開(限制在視窗內、掛 body、role=tooltip);觸控那一下 click 不收、再點一次收;Esc(window capture;收掉看得見的才擋住不往下傳)、blur、捲動(capture)、視窗失焦收;下方放不下改放上方;只建一顆",
        early && shown && keptOnTap && toggledOff && escOff && escPass && blurOff && above && scrollOff && winOff && body.kids.length === 1 && tip().attrs["aria-hidden"] === "true",
        J([early, shown, keptOnTap, toggledOff, escOff, escPass, blurOff, above, tip().style.top, scrollOff, winOff, body.kids.length])); }
    { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      const narrow = css.slice(css.indexOf("@container (max-width: 520px)"));
      // 0.1.61(designer desktop-widescreen-2026-11-24 §7.1-3):商品欄不再是 1fr,欄全照內容寬、靠左
      ok("交易歷史欄位對齊(設計複驗):.pf-log 是 grid 六欄、.pf-log-row 是 subgrid 跨滿、口數不靠 margin-left:auto;窄欄(@container 520)同一區塊改五欄",
        /\.pf-log \{ display: grid; grid-template-columns: max-content max-content max-content max-content max-content max-content; justify-content: start; \}/.test(css)
        && /\.pf-log-row \{ display: grid; grid-template-columns: subgrid; grid-column: 1 \/ -1; align-items: baseline; \}/.test(css)
        && /\.pf-log-row \.amt \{ margin-left: 0; text-align: right; \}/.test(css)
        && css.indexOf(".pf-log-row .amt { margin-left: 0;") > css.indexOf(".pf-log-row .amt { margin-left: auto; }")
        && /^  \.pf-log \{ grid-template-columns: max-content max-content max-content max-content max-content; \}/m.test(narrow.slice(0, narrow.indexOf("\n}")))); }
    { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), at = (w) => { const i = css.indexOf("@container (max-width: " + w + "px) {"); return css.slice(i, css.indexOf("\n}", i)); };
      ok("交易歷史「全部帳戶」:中欄 ≤760 就折成兩行(1280 的視窗中欄 592,六欄放不下),帳戶名在第一行最右;窄欄(520)與總覽數字格那一段(720)都不寫", /\.pf-log\.has-acct \{ grid-template-columns: max-content max-content minmax\(0, 1fr\) max-content; justify-content: stretch; \}/.test(at(760))
        && /> \.ex \{ grid-row: 1; grid-column: 4;/.test(at(760)) && /> \.amt \{ grid-row: 2; grid-column: 2 \/ 4;/.test(at(760)) && /> \.px \{ grid-row: 2; grid-column: 4;/.test(at(760)) && (css.match(/\.pf-log\.has-acct \{/g) || []).length === 1 && !/\.pf-log/.test(at(720))); }
    { ctx.trUnit = () => null; const all = paintHist([CAP, BTC]); ctx.trUnit = () => "TWD";
      const b = all.filter((n) => n.className === "amt mono")[0];
      ok("spec-0.1.13 #3 下單紀錄:帳戶幣未知 → 加密單不帶幣別、表下改講 tr.ccyUnknown(不出「金額單位：null」)", b.textContent === "500" && all.some((n) => n.className === "pf-foot" && n.textContent === "tr.ccyUnknown")
        && !all.some((n) => /null/.test(n.textContent || "")), J(b && b.textContent)); }
    { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      ok("下單紀錄窄寬:收列內幣別、不收「口」", /\.pf-log-row \.ex, \.pf-log-row \.ccy:not\(\.lots\) \{ display: none; \}/.test(css)); }
    ok("「金額單位」那一行與 tr.ccyUnknown 只剩交易歷史在用;金額表、部位表、確認框的單位在區標題(units spec §5 電腦版 #1、#6)",
      !/tr\.unitNote|tr\.ccyUnknown/.test(cutF("trAmountTable") + cutF("trCfOpen") + cutF("poSigTable")) && /tr\.unitNote/.test(cutF("trPaintHist")));
    { const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
      ok("名目市值字串沿用網頁 workspace_pf_order_notional", S.includes('"tr.orderNotional": "名目市值約 {amount}"') && S.includes('"tr.orderNotional": "Notional value ≈ {amount}"')); } }
  /* ── 設計稽核 B1(capital-lots):交易所部位表的群益列——目標、實際、差額、不歸 Blave 管都是「±N 口」(同網頁 paintVenueLots)── */
  { const vm = require("vm");
    const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
    const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")) + src.slice(src.indexOf("/* ── 視角純邏輯("), src.indexOf("/* ── 視角純邏輯到此"));
    const node = (tag) => ({ tag, id: "", className: "", kids: [], text: "", attrs: {}, title: "", dataset: {}, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); },
      setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }, on: {}, addEventListener(e, f) { this.on = Object.assign({}, this.on, { [e]: f }); }, get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
    const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
    const ctx = vm.createContext({ document: { createElement: node, createDocumentFragment: () => node("#frag") }, Date, Math, JSON, Array, Object, Number, String, Set, isFinite, console,
      t: (k, v) => (v ? k + "|" + JSON.stringify(v) : k), LANG: "zh", CX_VENUES: { binance: { label: "Binance" } }, PAPER: "paper", trUnit: () => "TWD", TR_STALE_MS: 600000,
      envHeadState: () => "running", trPlanTotal: () => ({ ok: false, total: { segs: [], missing: true }, mult: "", n: 1 }), trRowTxf: () => null, trDisplay: (n) => n, trFmt2: String, trFmtPrice: String, poOpen() {} });
    vm.runInContext(pure.replace(/^const /gm, "var ") + "\nvar trTipSeq = 0;\n" + ["trOwnerKey", "trEl", "trStratName", "trSec", "trTipLabel", "poHelpGroup", "poCfgSec", "trHead", "trAmtCol", "trFmt", "trMoneyInto", "trLotsFmt", "trLotsTgtFmt", "trLotsInto", "trReport", "trContracts", "trVenueId", "trQuoteMap", "trZoneLabel", "trZoneUnit", "trVenueKind", "trTwBroker", "trLivePositions", "trBook", "trTwHeldKeys", "trTwClosedKeys", "trGatedKeys", "trRowUnrouted", "trWaitReduceKeys", "trAwaitKeys", "trHoldKeys", "trIsPaper", "trPaperTwOk", "poPartStates", "poSigTable", "trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity", "trPosDetail", "trManualPart", "trStored", "trEquity", "trTxfPrice", "trNoSignalYet", "trVenueLabel", "trNetRows", "trWithUnit", "trTwNamesWant", "trTwName", "trTwNameEl"].map(cutF).join("\n"), ctx);
    const now = Math.floor(Date.now() / 1000);
    const V = { credentials: true, pair: true, order: true, account: true };
    // 對帳快照照真的形狀(check_shell_stale_err.js 那一份):口數列 exchange = capital、asset_spec.type = futures_contracts;MXF 只在帳戶上(快照沒有)
    const CAPREP = { venues: { capital: V }, self_ledger: true, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: now },
      account: { read_at: now, venues: { capital: { ok: true, equity: 1000000, currency: "TWD", positions: { TXF: { side: "long", size: 3 }, MXF: { side: "short", size: 1 } } } } },
      config: { amounts: { txf: 2 } }, states: { txf: { symbol: "TXF", market: "swap", position: 1 } }, orders: [], order_errors: [],
      last_reconcile: { ts: now - 30, target: { TXF: { side: "long", size: 2, exchange: "capital", asset_spec: { type: "futures_contracts", contract_value: 200 } } },
        actual: { TXF: { side: "long", size: 3, exchange: "capital" } }, ledger: { TXF: { side: "long", size: 1 } }, gates: {} } };
    const BTCREP = { venues: { binance: V }, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: now },
      account: { read_at: now, venues: { binance: { ok: true, equity: 5000, positions: { BTCUSDT: { side: "long", size: 100 } } } } },
      config: { amounts: { b: 300 } }, states: { b: { symbol: "BTCUSDT", market: "swap", position: 1 } }, orders: [], order_errors: [],
      last_reconcile: { ts: now - 30, target: { BTCUSDT: { side: "long", size: 300, exchange: "binance", asset_spec: null } }, actual: { BTCUSDT: { side: "long", size: 100, exchange: "binance" } }, gates: {} } };
    // 0.1.24 A 案:目標／帳上／差額在自動下單 › 部位(poSigTable "trade");策略組合 › 配置只有目標("cfg",N 支策略的展開在那裡)
    const paintP = (r, open, mode) => { ctx.TR = { env: "cloud", st: { alive: true, report: r }, netOpen: open || new Set(), list: [], just: null }; return flat(vm.runInContext("poSigTable(TR.st.report, TR.st.report.config.amounts, TR.st.report.states, " + J(mode || "trade") + ")", ctx)); };
    const rowsOf = (all) => all.filter((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td").map((r) => r.kids.map((c) => c.textContent));
    const unitsOf = (all) => all.filter((n) => n.tag === "span" && /\bccy\b/.test(n.className)).map((n) => n.className + ":" + n.text);
    const thsOf = (all) => all.filter((n) => n.tag === "th").map((n) => n.textContent);
    { const all = paintP(CAPREP), rows = rowsOf(all), units = unitsOf(all);
      const txf = rows.find((r) => r[0].startsWith("tr.txfProd.txf")), mxf = rows.find((r) => r[0].startsWith("tr.txfProd.mxf"));
      ok("設計稽核 B1 + units §9.6:群益列目標 / 實際 / 差額只放口數(整數、帶正負號),只有一區 → 單位「口」寫在目標欄頭(同網頁),不掛帳戶幣、不畫區標題",
        !!txf && txf[1] === "+2" && txf[2] === "+1" && txf[3] === "+1" && J(thsOf(all)) === J(["tr.col.symbol", "tr.colUnit|" + JSON.stringify({ label: "tr.col.target", unit: "tr.lotsUnit" }), "tr.col.held", "tr.col.diff"])
        && J(units) === J([]) && !all.some((n) => n.className === "grp"), J([rows, units]));
      // 帳上有、策略沒要的部位(A 案):同一張表區尾一列「策略外」,目標與差額「—」;負口數 −1 用 U+2212
      ok("A 案:只在帳戶上的 MXF 在區尾列「策略外」、目標與差額「—」、帳上 −1 口(U+2212)",
        !!mxf && /tr\.unmanagedTag/.test(mxf[0]) && mxf[1] === "—" && mxf[2] === "−1" && mxf[3] === "—" && !rows.some((r) => r.some((c) => /^-\d/.test(c))), J(rows));
      ok("#9 trLotsFmt:整數、U+2212、帶號版 +3 / −2、不是數字 null", vm.runInContext("[trLotsFmt(-1.4), trLotsFmt(2.6, true), trLotsFmt(-2, true), trLotsFmt(0, true), trLotsFmt(NaN)]", ctx).join("|") === "−1|+3|−2|0|");
      ok("spec-0.1.13 #14 總訊號部位表:口數列的標的欄寫商品名(.sname,非等寬)、不帶合約代碼", all.filter((n) => n.tag === "td" && /^sname\b/.test(n.className)).map((n) => n.text).join() === "tr.txfProd.txf,tr.txfProd.mxf"
        && !rows.some((r) => /^(TXF|MXF)/.test(r[0])), J(rows)); }
    { const r = JSON.parse(JSON.stringify(CAPREP)); r.last_reconcile.target.TXF.size = 1.6; r.config.amounts.txf = 1.6;
      const txf = rowsOf(paintP(r)).find((x) => x[0].startsWith("tr.txfProd.txf"));
      // 0.1.24(lib/portfolio:Wei 10-13 起對帳器把口數目標加總後先 half-up 取整,不再只取整差額;同網頁 pfLotsTarget):目標格取整、原值進 title
      const tcell = paintP(r).find((n) => n.tag === "td" && n.text === "+2");
      ok("口數目標先取整(1.6 → +2),差額 = 取整後的目標 − 實際(2 − 1 = +1);取整前的 1.6 寫在 title", !!txf && txf[1] === "+2" && txf[3] === "+1" && !!tcell && /po\.lotsRawTip\|\{"n":"1\.6"\}/.test(tcell.title), J([txf, tcell && tcell.title])); }
    { const r = JSON.parse(JSON.stringify(CAPREP)); r.last_reconcile.target.TXF.size = 0.5; r.config.amounts.txf = 0.5;
      const txf = rowsOf(paintP(r)).find((x) => x[0].startsWith("tr.txfProd.txf"));
      ok("目標 0.5、實際 1 → 目標取整 +1(floor(0.5 + 0.5),同對帳器)、差額 0:不會再出現「買 1 口又賣回來」那種假差額", !!txf && txf[1] === "+1" && txf[2] === "+1" && txf[3] === "0", J(txf));
      ok("trLotsTgtFmt:最多兩位、U+2212、帶號 / 不帶號、0 不帶號、不是數字 null", vm.runInContext("[trLotsTgtFmt(0.5, true), trLotsTgtFmt(-0.5, true), trLotsTgtFmt(2, true), trLotsTgtFmt(1.234), trLotsTgtFmt(0, true), trLotsTgtFmt(NaN)]", ctx).join("|") === "+0.5|−0.5|+2|1.23|0|"); }
    { const all = paintP(BTCREP), rows = rowsOf(all), btc = rows.find((x) => x[0].startsWith("BTCUSDT"));
      ok("units §9.2 加密列:單位看標的自己的計價(USDT 在欄頭),不看帳戶幣(這組的 trUnit 是 TWD)", !!btc && btc[1] === "+300" && btc[3] === "+200" && thsOf(all)[1] === "tr.colUnit|" + JSON.stringify({ label: "tr.col.target", unit: "USDT" }), J([rows, thsOf(all)])); }
    // 0.1.28 美股純代號(設計師 desktop-0128-misc-review §1):標籤「不能自動下單」、帳上與差額「—」且不掛「{venue} 不交易」;mixed 照舊
    { const us = (mk) => { const r = JSON.parse(J(BTCREP)); r.config.amounts.us = 100; r.states.us = { symbol: "AMZN", market: "swap", position: 1 };
        r.strategy_kinds = { us: { type: "A", market: mk } }; const all = paintP(r);
        const row = all.find((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td" && n.kids[0].textContent.startsWith("AMZN"));
        return { row, btc: rowsOf(all).find((x) => x[0].startsWith("BTCUSDT")) }; };
      const u = us("us_stock"), m = us("mixed"), cells = u.row ? u.row.kids.map((c) => c.textContent) : null;
      ok("美股列:標籤 tr.mkt.noAuto(不出合約)、帳上與差額「—」沒有 title;同表 BTCUSDT 照常", !!cells && cells[0] === "AMZNtr.mkt.noAuto" && cells[2] === "—" && cells[3] === "—"
        && !u.row.kids[2].title && !u.row.kids[3].title && !!u.btc && u.btc[3] === "+200", J([cells, u.btc]));
      const mc = m.row ? m.row.kids.map((c) => c.textContent) : null;
      ok("…策略市場是 mixed:照舊標合約、帳上寫 0(Binance 當有交易)", !!mc && mc[0] === "AMZNtr.mkt.swap" && mc[2] !== "—", J(mc)); }
    // 0.1.27 稽核 P2-3:休市中對帳器兩邊都不動的模擬盤台股鍵(last_reconcile.market_closed,同網頁 pfTwClosedKeys):差額灰、title 講休市;快照過舊不採用
    { const TWREP = { venues: { paper: V }, self_ledger: false, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: now }, can_paper_twstock: true,
        account: { read_at: now - 60, venues: { paper: { ok: true, equity: 100000, positions: {} } } },
        config: { amounts: { tw: 200000 }, exchanges: { tw: "paper" } }, states: { tw: { weights: { 2330: 0.5 }, market: "spot" } }, orders: [], order_errors: [],
        last_reconcile: { ts: now - 30, target: { "2330@spot": { side: "long", size: 100000, exchange: "paper" } }, actual: {}, gates: {}, market_closed: ["2330@spot"] } };
      const diffOf = (r) => { const row = paintP(r).find((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td" && n.kids[0].textContent.startsWith("2330")); return row ? row.kids[3] : null; };
      const shut = diffOf(TWREP), open = JSON.parse(JSON.stringify(TWREP)), stale = JSON.parse(JSON.stringify(TWREP));
      delete open.last_reconcile.market_closed; stale.last_reconcile.ts = now - 3600; stale.account.read_at = now - 3600;
      const o = diffOf(open), st = diffOf(stale);
      ok("P2-3 休市中的模擬盤台股:差額灰(hold)、title 是 po.twClosedHold;沒有 market_closed 或快照過舊時照常上買色",
        !!shut && shut.className === "n hold" && shut.title === "po.twClosedHold" && !!o && o.className === "n buy" && !o.title && !!st && st.className === "n buy",
        [shut && [shut.className, shut.title], o && o.className, st && st.className]);
      // F7:快照 target 標 gated(「等新訊號」啟動、或執行中加了策略):差額灰、title 是啟動框「等新訊號」那句(同網頁 pfGatedKeys);先於休市判;過舊不採用
      const g = JSON.parse(JSON.stringify(TWREP)); g.last_reconcile.target["2330@spot"].gated = true;
      const gOpen = JSON.parse(JSON.stringify(g)); delete gOpen.last_reconcile.market_closed;
      const gStale = JSON.parse(JSON.stringify(gOpen)); gStale.last_reconcile.ts = now - 3600; gStale.account.read_at = now - 3600;
      const gc = diffOf(g), go = diffOf(gOpen), gs = diffOf(gStale);
      const bg = JSON.parse(JSON.stringify(BTCREP)); bg.last_reconcile.target.BTCUSDT.gated = true;
      const brow = paintP(bg).find((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td" && n.kids[0].textContent.startsWith("BTCUSDT")), bd = brow && brow.kids[3];
      // 0.1.71 留存 P1 §2.1:舊 lib(gated、沒有 wait_reduce)的 tooltip 是 tr.opt.waitTipOld(＝改版前 waitDesc 那句),數字下一行「等新訊號」
      const sub = (c) => (c ? c.kids.find((k) => k.className === "sub") : null);
      ok("F7 gated 的列:差額灰(hold)不上買色,title 是 tr.opt.waitTipOld(模擬／真錢同一句)、數字下一行 tr.opt.waitMarkOld;gated＋休市講等新訊號不講開盤;快照過舊照常上色、不標",
        !!gc && gc.className === "n hold" && gc.title === "tr.opt.waitTipOld" && !!go && go.className === "n hold" && go.title === "tr.opt.waitTipOld"
        && !!bd && bd.className === "n hold" && bd.title === "tr.opt.waitTipOld" && !!gs && gs.className === "n buy"
        && sub(gc) && sub(gc).textContent === "tr.opt.waitMarkOld" && sub(bd) && sub(bd).textContent === "tr.opt.waitMarkOld" && !sub(gs),
        [gc && [gc.className, gc.title], go && [go.className, go.title], bd && [bd.className, bd.title], gs && gs.className]);
      // §2.1 新 lib(快照 wait_reduce):gated 真 = 這一輪沒東西可減(灰)、gated 假 = 正在減(照一般列上色);兩種都標「只減不加」、tooltip tr.opt.waitTip
      const W = (gated, pos, rep) => { const x = JSON.parse(JSON.stringify(BTCREP)); Object.assign(x.last_reconcile.target.BTCUSDT, { gated, wait_reduce: true }); if (pos != null) x.states.b.position = pos; Object.assign(x, rep || {});
        const row = paintP(x).find((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td" && n.kids[0].textContent.startsWith("BTCUSDT")); return row && row.kids[3]; };
      const wg = W(true), wr = W(false, 0.2), w0 = W(true, 1 / 3), wOld = (() => { const x = JSON.parse(JSON.stringify(bg)); x.can_wait_reduce = true;
        const row = paintP(x).find((n) => n.tag === "tr" && n.kids.length === 4 && n.kids[0].tag === "td" && n.kids[0].textContent.startsWith("BTCUSDT")); return row && row.kids[3]; })();
      ok("§2.1 wait_reduce＋gated(這輪要加倉):差額灰、標「只減不加」、tooltip waitTip", !!wg && wg.className === "n hold" && wg.title === "tr.opt.waitTip" && sub(wg) && sub(wg).textContent === "tr.opt.waitMark",
        wg && [wg.className, wg.title, wg.textContent]);
      ok("§2.1 wait_reduce、gated 假(這輪正在減):照一般列上賣色、算待下單;一樣標「只減不加」、tooltip waitTip", !!wr && wr.className === "n sell" && wr.title === "tr.opt.waitTip" && sub(wr) && sub(wr).textContent === "tr.opt.waitMark",
        wr && [wr.className, wr.title, wr.textContent]);
      ok("§2.1 差額取整後是 0:不標", !!w0 && !sub(w0), w0 && w0.textContent);
      ok("§2.1 新 lib(can_wait_reduce)的 gated 列沒有 wait_reduce(訊號 NaN、沒路由等別的原因):不標「等新訊號」,tooltip 照舊句", !!wOld && !sub(wOld) && wOld.title === "tr.opt.waitTipOld",
        wOld && [wOld.title, wOld.textContent]); }
    { const r = JSON.parse(JSON.stringify(BTCREP)); r.config.amounts = { b: 300, tw: 300000, sol: 100 };
      r.states = { b: { symbol: "BTCUSDT", market: "swap", position: 1 }, tw: { weights: { 2330: 0.5, 2454: 0 }, market: "spot" }, sol: { symbol: "SOLUSDC", market: "spot", position: 1 } };
      r.quote_ccy = { b: "USDT", tw: "TWD", sol: "USDC" };
      const all = paintP(r), tbodies = all.filter((n) => n.tag === "tbody"), grp = all.filter((n) => n.tag === "tr" && n.className === "grp").map((n) => n.textContent), rows = rowsOf(all);
      const tw = rows.find((x) => x[0].startsWith("2330"));
      ok("units §9.2/§9.3 部位表綁 Binance:分三區(USDT 第一、USDC、TWD 在後),一區一個 tbody;SOLUSDC 留在 USDC;0 權重的 2454 不出列",
        J(grp) === J(["USDT", "USDC", "TWD"]) && tbodies.length === 3 && rows.some((x) => x[0].startsWith("SOLUSDC")) && !rows.some((x) => x[0].startsWith("2454")) && thsOf(all)[1] === "tr.col.target", J([grp, rows]));
      ok("§9.1 加密所不交易台股:2330 的實際與差額寫「—」、不上色;目標照算(300,000 × 0.5)", !!tw && tw[1] === "+150,000" && tw[2] === "—" && tw[3] === "—", J(tw)); }
    { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
      ok("units spec §5 電腦版 #1:窄寬收幣別那條退場(部位表的單位在欄頭或區標題)", !/\.pf-tbl \.ccy:not\(\.lots\)/.test(css)); }
    /* ux-order-1-4-5 §2.2 方案 A:同一個標的兩支以上有金額的策略 → 「N 支策略」mini tag,點開拆解列;展開狀態跟著 TR.netOpen */
    { ctx.trDisplay = (n) => n.toUpperCase(); const tracked = []; ctx.trackFeature = (x) => tracked.push(x);
      const NET = JSON.parse(JSON.stringify(BTCREP)); NET.config.amounts = { a: 1000, b: 1000, z: 0 };
      NET.states = { a: { symbol: "BTCUSDT", market: "swap", position: 1 }, b: { symbol: "BTCUSDT", market: "swap", position: -1 }, z: { symbol: "BTCUSDT", market: "swap", position: 1 } };
      const all = paintP(NET, null, "cfg"), tag = all.find((n) => n.className === "net-tag"), row = all.find((n) => n.className === "net-row");   // 「N 支策略」展開留在策略組合 › 配置(自動下單用來源小字)
      ok("ux §2.2 一多一空同金額的 BTC:標的格出「2 支策略」(金額 0 的不算),aria-expanded false、aria-controls 指拆解列;表底那句 tr.net.foot 退場(同網頁)",
        !!tag && tag.textContent === 'tr.net.tag|{"n":2}' && tag.attrs["aria-expanded"] === "false" && tag.attrs["aria-controls"] === row.id && row.hidden === true
        && !all.some((n) => n.text === "tr.net.foot"), J(tag && tag.attrs));
      const lines = all.filter((n) => n.className === "net-line").map((n) => n.textContent), sum = all.find((n) => n.className === "net-sum");
      ok("ux §2.2 拆解列:每支 名字|金額 × 訊號|貢獻(正綠負紅,只放數字);合計句 sumOffZero 帶多、空(這一區的單位 USDT)與 base", J(lines) === J(["A1,000 × 1.00+1,000", "B1,000 × \u22121.00-1,000"])
        && all.filter((n) => /^v mono/.test(n.className)).map((n) => n.className).join() === "v mono buy,v mono sell"
        && sum.text === 'tr.net.sumOffZero|{"l":"1,000 USDT","s":"1,000 USDT","base":"BTC"}', J([lines, sum && sum.text]));
      tag.on.click(); ok("ux §2.2 點開:拆解列出現、aria-expanded true、記進 TR.netOpen、送 trade_net_open", row.hidden === false && tag.attrs["aria-expanded"] === "true" && ctx.TR.netOpen.has("BTCUSDT") && J(tracked) === J(["trade_net_open"]));
      const again = paintP(NET, ctx.TR.netOpen, "cfg"); ok("ux §2.2 重畫保留展開", again.find((n) => n.className === "net-row").hidden === false && again.find((n) => n.className === "net-tag").attrs["aria-expanded"] === "true");
      ok("ux §2.2 只有一支有金額的標的:沒有 tag、沒有表底那句", !paintP(BTCREP, null, "cfg").some((n) => n.className === "net-tag" || n.text === "tr.net.foot")); }
    ok("設計稽核 B1:口數格函式——不是數字畫「—」", (() => { const n = node("td"); ctx.N = n; vm.runInContext("trLotsInto(this.N, NaN, true)", ctx); return n.textContent === "—"; })()); }
  // 10-08 統一實測:平倉列(close-on-removal)沒有 asset_spec,交易歷史與事件把 1 口印成「49,567 TWD」——統一的單、台指期標的的舊列都算口數單
  { const close = { action: "SELL", symbol: "TMF", signed_diff: -1, exchange: "president", asset_spec: null, legs: [{ resolved_symbol: "TMFJ6", fill_price: 49567, executed_qty: 1 }] };
    ok("口數單判定:統一的單沒有 asset_spec 也是口數;標的是 TMF 的舊列(沒交易所、沒 spec)也是;BTCUSDT 模擬單不是", trOrderLots(close) && trOrderLots({ symbol: "TMF", asset_spec: null }) && trOrderLots({ symbol: "TX2610", exchange: "capital" })
      && !trOrderLots({ symbol: "BTCUSDT", exchange: "paper", asset_spec: null }) && !trOrderLots(null));
    const rows = [{ symbol: "BTCUSDT", exchange: "paper" }, close, { symbol: "TXF" }, null, "x"];
    const bound = (...ids) => ({ orders: rows, venues: Object.fromEntries(ids.map((i) => [i, { credentials: true, pair: true, order: true, account: true }])) });
    ok("下單紀錄／事件只列目前連著的交易所:綁統一時模擬交易那幾筆不列、沒寫交易所的舊列照列;沒綁任何交易所全列;壞列丟掉", J(trOrdersShown(bound("president")).map((o) => o.symbol)) === J(["TMF", "TXF"])
      && J(trOrdersShown(bound("paper")).map((o) => o.symbol)) === J(["BTCUSDT", "TXF"]) && trOrdersShown(bound()).length === 3 && trOrdersShown(null).length === 0
      && /const orders = trOrdersShown\(r\)\.slice\(\)\.reverse\(\);/.test(src) && /const n = trOrdersShown\(r\)\.filter\(\(o\) => !\(o && \(o\.fill_state === "unconfirmed" \|\| o\.fill_state === "unfilled"\)\)\)\.length;/.test(src)); }
  // 0.1.18 設計師裁定 A:統一在倉橫幅整塊拿掉,改在狀態句「自動下單執行中」尾接「統一有 {n} 口在倉,電腦保持清醒」(只在這台電腦 + Windows;不講「不會平倉」)
  { const vm = require("vm"), R = path.join(__dirname, "..", "shell", "renderer");
    const cutB = (x, y) => src.slice(src.indexOf(x), src.indexOf(y));
    const fnC = (n) => src.slice(src.indexOf("function " + n + "("), src.indexOf("\nfunction ", src.indexOf("function " + n + "(") + 1));
    const pres = fs.readFileSync(path.join(R, "president.js"), "utf8"), presHeld = pres.slice(pres.indexOf("function presHeldLots("), pres.indexOf("\n}\n", pres.indexOf("function presHeldLots(")) + 3);
    const ctx = { LANG: "zh", Date, Math, Object, Array, String, Number, JSON, isFinite, isNaN, Set, Map, window: { blave: { platform: "win32" } }, PRESIDENT: "president", trStamp: () => "—", trKeyBad: () => false };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const /gm, "var ") + "\n" + fs.readFileSync(path.join(R, "i18n.js"), "utf8").replace(/^(const|let) /gm, "var "), ctx);
    vm.runInContext((cutB("/* ── 純邏輯(", "/* ── 純邏輯到此") + cutB("/* ── 視角純邏輯(", "/* ── 視角純邏輯到此")).replace(/^const /gm, "var "), ctx);
    vm.runInContext(STATE_FNS.map(fnC).join("\n") + STATE_SHIM + fnC("trFailStopped") + fnC("trReport") + presHeld + '\nLANG = "zh";', ctx);
    const VP = { president: { credentials: true, pair: true, order: true, account: true } };
    const rep = (positions, acctOk = true, amounts = { a: 1 }) => ({ venues: VP, config: { amounts }, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: 9 },
      account: { venues: { president: { ok: acctOk, equity: 1, error: acctOk ? null : "x", positions } } } });
    const run = (env, report) => { ctx.TR = { env, st: { alive: true, running: true, report }, pending: null }; vm.runInContext("var TR = this.TR", ctx);
      return [vm.runInContext("trExecState(TR.st)", ctx), vm.runInContext('trStateText("running")', ctx)]; };
    const two = run("local", rep({ TXFJ6: { size: 2 } })), none = run("local", rep({})), noPos = run("local", rep(undefined));
    ok("A 統一 2 口在倉(這台電腦、Windows):狀態句 = 自動下單執行中 · 統一有 2 口在倉(0.1.60 去掉睡眠那半句);沒部位就只有前半句", two[0] === "running" && two[1] === "自動下單執行中 · 統一有 2 口在倉"
      && none[1] === "自動下單執行中" && noPos[1] === "自動下單執行中", J([two, none, noPos]));
    const fail = run("local", rep({ TXFJ6: { size: 1 } }, false));
    ok("A 讀帳失敗前綴照接、清醒那段在最尾;Z(沒策略設金額)不接", /^連接失敗 · 自動下單執行中 · 統一有 1 口在倉$/.test(fail[1]) && run("local", rep({ TXFJ6: { size: 1 } }, true, {}))[1] === t_zh("tr.runningZ"), fail[1]);
    ok("A 雲端視角不接;Mac 不接", run("cloud", rep({ TXFJ6: { size: 2 } }))[1].indexOf("在倉") < 0
      && ((ctx.window.blave.platform = "darwin"), run("local", rep({ TXFJ6: { size: 2 } }))[1] === "自動下單執行中"));
    ctx.window.blave.platform = "win32"; vm.runInContext('LANG = "en"', ctx);
    ok("A en:lot(s) open at President(0.1.60 去掉睡眠那半句);兩語都不講平倉、不講睡眠", run("local", rep({ TXFJ6: { size: 3 } }))[1] === "Auto-trading running · 3 lot(s) open at President"
      && !/平倉|close|清醒|睡|awake|sleep/i.test(vm.runInContext('STRINGS.zh["tr.presAwake"] + STRINGS.en["tr.presAwake"]', ctx)));
    ok("A 橫幅退場:index.html 沒有 #pres-banner、president.js / trade.js 沒有 presBannerPaint、CSS 沒有 .pres-banner、pres.held.* 兩個 key 退役",
      !/pres-banner/.test(fs.readFileSync(path.join(R, "index.html"), "utf8")) && !/presBannerPaint|pres\.held\./.test(pres + src) && !/pres-banner/.test(fs.readFileSync(path.join(R, "president.css"), "utf8"))
      && !vm.runInContext('"pres.held.lead" in STRINGS.zh || "pres.held.sub" in STRINGS.zh || "pres.held.lead" in STRINGS.en', ctx));
    function t_zh(k) { return vm.runInContext("STRINGS.zh[" + JSON.stringify(k) + "]", ctx); } }
  // 統一綁定的這台電腦:台指期實盤行情來源那一句(trQuoteLine;lib/data 每次 live tick 寫 state/twfutures_live_source.json、reporter 原樣帶出)
  { const q = (s, reason, w) => ({ twfutures_live_source: { source: s, reason }, president_connect: { worker: { status: w || "ok" } } });
    const L = (r, env, id, state, lots) => trQuoteLine(r, env === undefined ? "local" : env, id || "president", state === undefined ? "running" : state, lots === undefined ? true : lots);
    ok("行情句 永豐(spec sinopac-reduce-phase2 §2):自己帳號的行情 → tr.quote.live、broker sinopac;退 Blave 帶原因;登入停止(spLoginStopped)講 noLogin;雲端視角不出",
      J(L(q("sinopac", null), "local", "sinopac")) === J({ key: "tr.quote.live", why: null, fallback: false, broker: "sinopac" })
      && J(L(q("blave", "not_ok:QUOTE_SILENT"), "local", "sinopac")) === J({ key: "tr.quote.blave", why: "tr.quote.why.notOk", fallback: true, broker: "sinopac" })
      && (() => { globalThis.spLoginStopped = () => true; try { return L(q("blave", "stale"), "local", "sinopac").why === "tr.quote.why.noLogin"; } finally { delete globalThis.spLoginStopped; } })()
      && L(q("sinopac", null), "cloud", "sinopac") === null);
    ok("行情句:統一 → tr.quote.live;Blave 快取帶原因 key、fallback;empty / 不認得的原因退 noFile", J(L(q("president", null))) === J({ key: "tr.quote.live", why: null, fallback: false, broker: "president" })
      && J(L(q("blave", "stale"))) === J({ key: "tr.quote.blave", why: "tr.quote.why.stale", fallback: true, broker: "president" })
      && L(q("blave", "not_ok:RuntimeError: boom")).why === "tr.quote.why.notOk" && L(q("blave", "no_overlap")).why === "tr.quote.why.noOverlap"
      && L(q("blave", "not_enabled")).why === "tr.quote.why.notEnabled" && L(q("blave", "no_file")).why === "tr.quote.why.noFile"
      && L(q("blave", "empty")).why === "tr.quote.why.noFile" && L(q("blave", "weird")).why === "tr.quote.why.noFile"
      && J(L(q("blave", "paused", "failed"))) === J({ key: "tr.quote.live", why: null, fallback: false, broker: "president" }));   // 市場沒開不是退路(worker 狀態也不看)
    { const lf = (extra) => ({ twfutures_live_source: { source: "blave", reason: "stale" }, president_connect: { worker: { status: "failed", error: "LOGIN_FAILED:TIMEOUT", ok_at: 1 }, ...extra } });
      const other = (st, err) => ({ twfutures_live_source: { source: "blave", reason: "stale" }, president_connect: { worker: { status: st, error: err, ok_at: 1 } } });
      ok("行情句:noLogin 只在真的登入失敗(LOGIN_FAILED 或回報帶 login_stop);剛啟動、沒寫出快照照 reason 講;統一正常句不看它",
        L(lf()).why === "tr.quote.why.noLogin" && L(other("ok", null)).why === "tr.quote.why.stale" && L({ ...other("ok", null), president_connect: { worker: { status: "ok", ok_at: 1 }, login_stop: { kind: "TIMEOUT", at: 1 } } }).why === "tr.quote.why.noLogin"
        && L(other("running")).why === "tr.quote.why.stale" && L(other("failed", "WORKER_FAILED")).why === "tr.quote.why.stale" && L(other("idle")).why === "tr.quote.why.stale"
        && L(q("blave", "no_file", "idle")).why === "tr.quote.why.noFile" && L(q("president", null, "failed")).key === "tr.quote.live"
        && L({ twfutures_live_source: { source: "blave", reason: "stale" } }).why === "tr.quote.why.stale"); }
    { const cq = (s, reason, w, err) => ({ twfutures_live_source: { source: s, reason }, capital_local_connect: { worker: { status: w || "ok", ok_at: 1, error: err } } });
      const C = (r, state) => L(r, "local", "capital", state);
      ok("行情句:綁群益同一句、券商名照綁的那家;統一的來源不算群益的;換月保護、連線數滿各一句;群益 worker 登入被拒(LOGIN_FAILED)才 = noLogin,起不來(WORKER_FAILED／SNAPSHOT_*／沒寫原因)照 reason 講",
        J(C(cq("capital", null))) === J({ key: "tr.quote.live", why: null, fallback: false, broker: "capital" })
        && J(C(cq("president", null))) === J({ key: "tr.quote.blave", why: "tr.quote.why.noFile", fallback: true, broker: "capital" })
        && C(cq("blave", "not_ok:QUOTE_ROLL_GUARD")).why === "tr.quote.why.roll" && C(cq("blave", "not_ok:QUOTE_CONN_LIMIT")).why === "tr.quote.why.connLimit"
        && C(cq("blave", "price_mismatch")).why === "tr.quote.why.notOk" && C(cq("blave", "not_ok:QUOTE_SILENT")).why === "tr.quote.why.notOk"
        && C(cq("blave", "stale", "failed", "LOGIN_FAILED:PASSWORD")).why === "tr.quote.why.noLogin" && C(cq("blave", "stale", "failed", "WORKER_FAILED")).why === "tr.quote.why.stale"
        && C(cq("blave", "no_file", "failed", "SNAPSHOT_TIMEOUT")).why === "tr.quote.why.noFile" && C(cq("blave", "stale", "failed")).why === "tr.quote.why.stale"
        && C(cq("blave", "paused", "failed", "LOGIN_FAILED:PASSWORD")).key === "tr.quote.live"
        && L({ ...cq("capital", null), venues: { capital: { credentials: true, pair: true, order: true, account: true } } }, "local", "paper").broker === "capital"); }
    { const BOUND = { credentials: true, pair: true, order: true, account: true }, R = (pc) => ({ venues: { president: BOUND }, president_connect: pc });
      const STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
      const mainSrc2 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
      const stopped = R({ worker: { status: "failed", error: "LOGIN_FAILED:TIMEOUT", ok_at: 1, at: 2 } }), cloud = R({ worker: { status: "ok", ok_at: 1 }, login_stop: { kind: "TIMEOUT", at: 3 } });
      ok("統一登入停了、對帳程式活著:trPresHeldRun 只認 running;本機看 worker,雲端看 login_stop;開通中、別家、沒寫出快照都不算",
        trPresHeldRun("running", stopped) && trPresHeldRun("running", cloud) && !trPresHeldRun("halted", stopped) && !trPresHeldRun("dead", stopped)
        && !trPresHeldRun("running", R({ worker: { status: "failed", error: "WORKER_FAILED", ok_at: 1 } })) && !trPresHeldRun("running", R({ worker: { status: "failed", error: "LOGIN_FAILED:TIMEOUT" } }))
        && !trPresHeldRun("running", { venues: { okx: BOUND }, president_connect: { worker: { status: "failed", error: "LOGIN_FAILED:X", ok_at: 1 } } }) && !trPresHeldRun("running", R({ worker: { status: "ok", ok_at: 1 } })));
      ok("統一跟模擬同綁(第一家是 paper):照樣認得登入停止,〔繼續〕開統一的框",
        trPresHeldRun("running", { venues: { paper: BOUND, president: BOUND }, president_connect: { worker: { status: "failed", error: "LOGIN_FAILED:TIMEOUT", ok_at: 1 } } })
        && /if \(bound && \(env === "local" \|\| venue !== "president"\) && trTwFutVenue\(venue\) && ids\.indexOf\(venue\) >= 0\) CXF\.venue = venue/.test(src));
      const H = src.slice(src.indexOf("function trStateParts(state)"), src.indexOf("function trHeadParts"));
      ok("狀態行與頂列:這一態不寫「執行中」,本機雲端各一句,字都講單送不出去;暫停鈕照舊、〔繼續〕插在它左邊用開通框",
        /trPresHeldRun\(state, r\)\) return cant\(t\("tr\.s\.presStopped"\), t\(TR\.env === "cloud" \? "tr\.presStoppedCloud" : "tr\.presStopped"\)\)/.test(H)
        && /送不出去/.test(STR.zh["tr.presStopped"]) && /can’t go out/.test(STR.en["tr.presStopped"]) && !/執行中/.test(STR.zh["tr.presStopped"])
        && /act\.insertBefore\(go, b\)/.test(src) && /trackFeature\("pres_stop_cont"\); cxModalOpen\(go, go\.dataset\.venue\)/.test(src));
      // spec desktop-halt-silent §4-1(Wei 12-15):讀持倉連續失敗滿 30 分、重試中 → 不准講執行中;字由設計師定(批次 B),先用「讀不到狀態」
      const RO = (long) => ({ venues: { president: BOUND }, reconciler: { alive: true, outage: { since: 100, last: 200, venue: "president", kind: "unknown", minutes: long ? 31 : 29, long } } });
      ok("trReadFailRun:只認 running 且 outage.long === true;已暫停、沒在跑、不滿 30 分、沒這欄都不算",
        trReadFailRun("running", RO(true)) && !trReadFailRun("halted", RO(true)) && !trReadFailRun("dead", RO(true)) && !trReadFailRun("running", RO(false))
        && !trReadFailRun("running", { venues: { president: BOUND }, reconciler: { alive: true } }) && !trReadFailRun("running", null)
        && !trReadFailRun("running", { reconciler: { outage: { long: 1 } } }));
      const EC = src.slice(src.indexOf("function envCell(env, st, pending)"), src.indexOf("\n}\n", src.indexOf("function envCell(env, st, pending)")));
      ok("狀態行與切換器:讀不到滿 30 分不寫執行中——狀態行講「沒有在下單，停損也不執行 · 讀不到{V}帳戶，重試中」(spec halt-silent-b §3)、切換器紅記號「沒有在下單」(恢復之前都亮);排在統一／永豐／富邦登入停了後面",
        /if \(solo && trPresHeldRun\(state, r\)\) return cant\([^\n]*\n[^\n]*\n  if \(solo && trReadFailRun\(state, r\)\) return cant\(t\("tr\.s\.notTrading"\), trReadFailText\(r\)\);/.test(H)
        && /trSpHeldRun\(state, r\)\) return set\("bad", "sp\.st\.stopped", NOT\);\n  if \(!multi && typeof trFbHeldRun === "function" && trFbHeldRun\(state, r\)\) return set\("bad", "sp\.st\.stopped", NOT\);\n[^\n]*\n  if \(!multi && trReadFailRun\(state, r\)\) return set\(r\.reconciler\.outage\.venue === "paper" \? null : "bad", NOT, NOT\);/.test(EC)
        && EC.indexOf("trReadFailRun") < EC.indexOf("out.run =")
        && /stReadFailing: t\("tm\.stReadFailing"\)/.test(src) && /stReadFailing: ""/.test(mainSrc2)
        && STR.zh["tr.s.notTrading"] === "沒有在下單" && STR.zh["tm.stReadFailing"] === "沒有在下單 · 讀不到帳戶" && STR.en["tm.stReadFailing"] === "Not trading · Can't read account");
      ok("venue_login_blocked:P1 紅字、事件列有字;別家不畫;本機 P1 通知會叫",
        trEvLevel("venue_login_blocked", {}) === 1 && trEventText("venue_login_blocked", { venue: "president", reason: "TIMEOUT" })[2] === 1 && trEventText("venue_login_blocked", { venue: "x" }) === null
        && /const P1_TYPES = \[[^\]]*"venue_login_blocked"[^\]]*\]/.test(mainSrc2) && /ev_venue_login_blocked: t\("tr\.ov\.evPresStopped"\)/.test(src));
      { const cp = trEventText("venue_login_blocked", { venue: "capital", reason: "PASSWORD" }), cl = trEventText("venue_login_blocked", { venue: "capital", reason: "LOCKED" }),
          pr = trEventText("venue_login_blocked", { venue: "president", reason: "PASSWORD" });
        ok("venue_login_blocked 群益:P1、標題講群益不講統一;307 先到群益解鎖、300 只重填;本機通知同一組字",
          cp && cl && cp[2] === 1 && cp[0] === cl[0] && cp[0] !== pr[0] && cp[1] !== cl[1]
          && STR.zh["tr.ov.evCapStopped"] === "群益登入已停止" && /先到群益解鎖/.test(STR.zh["tr.ov.evCapLockedNote"]) && !/解鎖/.test(STR.zh["tr.ov.evCapStoppedNote"])
          && /Unlock it with Capital/.test(STR.en["tr.ov.evCapLockedNote"]) && /再到自動下單按「重新登入」。$/.test(STR.zh["tr.ov.evCapLockedNote"]) && /再到網站按「重新登入」。$/.test(STR.zh["tr.ov.evCapLockedNoteCloud"])
          && ["zh", "en"].every((l) => ["tr.ov.evCapStoppedNoteCloud", "tr.ov.evCapLockedNoteOld", "tr.ov.evPresStoppedNoteCloud"].every((k) => /到網站|on the website\.$/.test(STR[l][k]) && !/自動下單|auto-trading page/.test(STR[l][k])))
          && mainSrc2.includes('ev_venue_login_blocked_capital_locked_n: "' + STR.en["tr.ov.evCapLockedNote"] + '"')
          && /ev_venue_login_blocked_capital: t\("tr\.ov\.evCapStopped"\)/.test(src) && /ev_venue_login_blocked_capital_locked_n: t\("tr\.ov\.evCapLockedNote"\)/.test(src)
          && /capital \? "_capital"/.test(mainSrc2) && /capital && e\.payload\.reason === "LOCKED"/.test(mainSrc2)
          && /ev_venue_login_blocked_capital: "Capital login stopped"/.test(mainSrc2));
        ok("venue_login_recovered 群益:「群益登入已恢復」,只有標題", JSON.stringify(trEventText("venue_login_recovered", { venue: "capital" }).slice(0, 2)) === JSON.stringify(["tr.ov.evCapRecovered", null]) && STR.zh["tr.ov.evCapRecovered"] === "群益登入已恢復" && !/venue_login_recovered/.test(mainSrc2)); }
      { const q = trEventText("manual_close_required", { exchange: "capital", symbols: "TMF", reason: "queued", until: 1793899200 }),
          qs = trEventText("manual_close_required", { exchange: "capital", symbols: "TMF", reason: "queued" });
        ok("manual_close_required queued(群益上一筆平倉沒回報):到券商 app 看過委託再平,有沒有時間同一句;不叫人不要自己下單",
          q && q[2] === 1 && q[0] === 'tr.ov.evManualCloseQueued{"broker":"tr.ov.brokerCapital"}' && q[4] === "TMF" && qs && qs[0] === q[0]
          && /到\{broker\} app 看過委託再平/.test(STR.zh["tr.ov.evManualCloseQueued"]) && /Check your orders in \{broker\}’s app before closing/.test(STR.en["tr.ov.evManualCloseQueued"])
          && !/不要自己|Don't/.test(STR.zh["tr.ov.evManualCloseQueued"] + STR.en["tr.ov.evManualCloseQueued"])); } }
    // 0.1.70 達錢(spec touchance-live-tail §7.5):lib/data 回報 tc: true 時的三種句子與原因對照;沒有 tc 照舊、只多認 label_mismatch
    { const tq = (s, reason, extra) => ({ twfutures_live_source: { source: s, reason, tc: true, ...(extra || {}) } });
      const T = (r, id) => L(r, "local", id === undefined ? "paper" : id);
      ok("行情句 tc:用達錢 → 實盤行情：達錢;清單第一家是達錢而休市 → 同一句、不是退路",
        J(T(tq("touchance", null))) === J({ key: "tr.quote.live", why: null, fallback: false, broker: "touchance", b: "touchance", tc: true })
        && J(T(tq("blave", "paused"))) === J(T(tq("touchance", null))) && J(T(tq("blave", "paused"), "president")) === J(T(tq("touchance", null))));
      ok("行情句 tc:達錢沒用上、券商接上 → liveWhy,{broker} 是券商、{why} 講達錢,退路色;券商的登入停止不看",
        J(T(tq("president", "lag"), "president")) === J({ key: "tr.quote.liveWhy", why: "tr.quote.why.stale", fallback: true, broker: "president", b: "touchance", tc: true })
        && J(T({ ...tq("capital", "not_ok:TC_NOT_RUNNING"), capital_local_connect: { worker: { status: "failed", error: "LOGIN_FAILED:PASSWORD", ok_at: 1 } } }, "capital"))
          === J({ key: "tr.quote.liveWhy", why: "tr.quote.why.tcClosed", fallback: true, broker: "capital", b: "touchance", tc: true }));
      ok("行情句 tc:落到 Blave → 沿用 tr.quote.blave,{why} 照達錢的原因;每個 reason 對到 §7.5 那張表",
        J(T(tq("blave", "stale", { broker: "president", broker_reason: "stale" }), "president")) === J({ key: "tr.quote.blave", why: "tr.quote.why.stale", fallback: true, broker: "touchance", b: "touchance", tc: true })
        && [["stale", "stale"], ["lag", "stale"], ["not_ok:TC_NOT_RUNNING", "tcClosed"], ["not_ok:TC_LOGIN_REFUSED", "tcRefused"], ["not_ok:TC_NO_QUOTE", "tcNoPlan"],
          ["label_mismatch", "labelMismatch"], ["no_file", "noFile"], ["empty", "noFile"], ["no_overlap", "noOverlap"], ["gap", "noOverlap"], ["not_ok:TC_DOWN", "notOk"], ["price_mismatch", "notOk"]]
          .every(([r, k]) => T(tq("blave", r)).why === "tr.quote.why." + k));
      ok("行情句 tc:沒綁統一、群益、永豐(只接達錢、或綁模擬)也出;沒有 tc 又沒綁那三家照舊不出",
        T(tq("touchance", null), "sinopac") !== null && T(tq("touchance", null), "paper") !== null && L(q("blave", "stale"), "local", "paper") === null
        && T(tq("touchance", null), "paper") && L(tq("touchance", null), "cloud") === null && L(tq("touchance", null), "local", "paper", "running", false) === null);
      ok("行情句 沒有 tc:回傳形狀一字不改,只多認 label_mismatch(三家共用那句)",
        J(L(q("blave", "label_mismatch"))) === J({ key: "tr.quote.blave", why: "tr.quote.why.labelMismatch", fallback: true, broker: "president" })
        && !("tc" in L(q("president", null))) && !("b" in L(q("blave", "stale"))));
      const STRq = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
      ok("行情句 tc:畫的時候 {broker}／{b} 各自換名;簽章帶 b 與 tc(達錢 → 券商換句會重畫);字在兩語都有",
        /sig = LANG \+ "\|" \+ \(q \? q\.key \+ "\|" \+ q\.why \+ "\|" \+ q\.broker \+ "\|" \+ \(q\.b \|\| q\.broker\) \+ "\|" \+ !!q\.tc : ""\)/.test(src)
        && /broker: t\(TR_QUOTE_VENUE\[q\.broker\] \|\| "pres\.venue"\), b: t\(TR_QUOTE_SHORT\[q\.b \|\| q\.broker\] \|\| "tr\.quote\.short\.president"\)/.test(src)
        && /touchance: "tr\.quote\.venue\.touchance"/.test(src) && /touchance: "tr\.quote\.short\.touchance"/.test(src)
        && STRq.zh["tr.quote.liveWhy"] === "實盤行情：{broker}（{why}）" && STRq.zh["tr.quote.venue.touchance"] === "達錢" && STRq.zh["tr.quote.short.touchance"] === "達錢"
        && STRq.zh["tr.quote.why.labelMismatch"] === "{b}的 K 線跟 Blave 對不上" && STRq.zh["tr.quote.why.tcClosed"] === "達錢沒開或還沒登入"
        && STRq.zh["tr.quote.why.stale"] === "{b}的行情超過 90 秒沒更新"
        && ["tr.quote.liveWhy", "tr.quote.why.tcRefused", "tr.quote.why.tcNoPlan", "tr.ov.brokerTouchance"].every((k) => STRq.en[k] && STRq.zh[k])); }
    ok("行情句:雲端視角、別家、沒有那一欄、沒有台指期口數、狀態不在跑 / 過場中都不出;已暫停、沒停住照出",
      L(q("president", null), "cloud") === null && L(q("president", null), "local", "okx") === null && L({ venues: {} }) === null && L(null) === null
      && L(q("president", null), "local", "president", "running", false) === null
      && ["dead", "setup", "noaccount", "loading", "unknown", null].every((s) => L(q("president", null), "local", "president", s) === null)
      && ["halted", "unconfirmed"].every((s) => L(q("blave", "stale"), "local", "president", s).fallback === true));
    const html = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "index.html"), "utf8"), css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8");
    ok("行情句:#tr-quote 緊接 #tr-desc、Z 佔位行插在它之後;退路句 .is-fallback 升 --ink-2;過場中不出;不埋點",
      /id="tr-desc"><\/div>\s*(<!--[\s\S]*?-->\s*)?<p class="tr-ro-note" id="tr-quote" hidden>/.test(html) && /\$\("tr-quote"\)\.after\(p\)/.test(src)
      && /\.tr-ro-note\.is-fallback \{ color: var\(--ink-2\); \}/.test(css) && /trPaintQuote\(TR\.pending \? null : state\);/.test(src)
      && !/feature_used[^\n]*quote/.test(src)); }
  { // 下單結果不明:追蹤不了而整台暫停的狀態句、已解除的停車單不再掛在部位表
    t = (k, v) => k + (v ? JSON.stringify(v) : "");
    const UH = { halted: true, at: "2026-10-27T01:00:00+00:00", source: "reconciler",
      reason: "[order_unconfirmed_unparked] BTCUSDT: an order's outcome is unknown and Blave cannot track it (x) — check" };
    ok("HALT reason 帶 [order_unconfirmed_unparked]:認出標的,狀態句換 tr.haltUnconfirmed(不顯示英文)",
      trHaltUnconfirmedSym(UH) === "BTCUSDT" && trHaltUnconfirmedSym({ reason: "close all positions" }) === null
      && trHaltReasonText({ halt: UH, reconciler: { alive: true }, venues: V }) === 'tr.haltUnconfirmed{"sym":"BTCUSDT"}');
    const LE = (rel) => trLiveOrderErrs([{ ts: "2026-10-27T01:00:00", symbol: "BTCUSDT", exchange: "binance", kind: "order_unconfirmed", released: rel, error: "x" }],
      new Set(["BTCUSDT"]), { open: new Set(), running: true, orders: [] });
    ok("已解除(released)的停車單不掛在部位表;還沒解除的照掛", LE(true).size === 0 && LE(undefined).size === 1);
    { const row = { ts: "2026-10-27T01:00:00", symbol: "BTCUSDT", exchange: "coinw", kind: "order_unconfirmed", error: "x" }, ask = { stop_case: "shrunk", stop_kind: "sl", side: "long", qty: "0.006 BTC" };
      const after = (e) => trLiveOrderErrs([e], new Set(["BTCUSDT"]), { open: new Set(["BTCUSDT"]), running: true, report: { venues: ["coinw"] }, orders: [{ ts: "2026-10-27T01:01:00", symbol: "BTCUSDT", exchange: "coinw", legs: [{ executed_qty: 0.002 }] }] }).size;
      ok("等用戶回答停損平了多少的那份,其餘部分之後成交了還是掛著;一般停車單照舊收掉", after({ ...row, ...ask }) === 1 && after(row) === 0, after(row)); }
    globalThis.t = (k, v) => k + (v ? JSON.stringify(v) : "");   // the eval'd pure block reads the global t
    { // designer v034 UX 定稿(Wei:不掛例外):這批每一條都 ≤2 句、整條 ≤40(計法同 web tools/check_copy_length)
      const raw = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "zh.po"), "utf8");
      const val = (k) => { const m = new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^"]*)"').exec(raw); return m ? m[1] : null; };
      const count = (v) => (v.match(/[\u4e00-\u9fff]/g) || []).length + (v.match(/\{[a-z_]+\}|[A-Za-z0-9]+/g) || []).length;
      const KEYS = ["tr.haltUnconfirmed", "tr.haltUnconfirmedNosym", "tr.ov.evHaltUnconfirmedNote", "tr.ov.evHaltUnconfirmedNoteNosym", "tm.evHaltUnconfirmedNote",
        "tr.ov.evUnconfirmedStuckNote", "tr.ov.evUnconfirmedCloseAllNote", "tr.ov.evUnconfirmedReleasedCloseAllFilled", "tr.ov.evUnconfirmedReleasedCloseAllFilledOnly",
        "tr.ov.evUnconfirmedReleasedCloseAllNone", "tr.ov.evUnconfirmedReleasedCloseAllOpen", "tr.ov.evUnconfirmedReleasedCloseAllRestOpen", "tr.ov.evUnconfirmedReleasedStop", "tr.ov.evUnconfirmedReleasedStopOpen", "tr.err.unconfirmedManual", "tr.ov.evUnconfirmedNote", "tr.err.unconfirmed"];
      const bad = KEYS.filter((k) => { const v = val(k); return v == null || v.split("。").filter(Boolean).length > 2 || count(v) > 40; });
      ok("下單結果不明這批的字:每條 ≤2 句、≤40 字", !bad.length);
      ok("stuck 那句與 manual 部位表那句都有「不要手動補單」;全部平倉那句講「不要自己下單」",
        /不要手動補單/.test(val("tr.ov.evUnconfirmedStuckNote")) && /不要手動補單/.test(val("tr.err.unconfirmedManual"))
        && /不要自己下單/.test(val("tr.ov.evUnconfirmedCloseAllNote")));
      { const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
        ok("期貨商還沒說結果的新倉(entry_waits):部位列與事件列同一句,講最多等 16 分鐘、先不要自己買賣",
          /le\.entry_waits === true \? "tr\.err\.unconfirmedEntryWaits" : "tr\.err\.unconfirmed"\)/.test(src) && /e\.entry_waits === true \? "tr\.err\.unconfirmedEntryWaits" : "tr\.ov\.evUnconfirmedNote"\)/.test(src)
          && /16 分鐘/.test(val("tr.err.unconfirmedEntryWaits")) && /不要自己買賣/.test(val("tr.err.unconfirmedEntryWaits")));
        ok("連續沒有確認收單(streak):部位列與事件列走同一支,silent 的照樣掛在部位表",
          /le\.kind === "order_unconfirmed" \? \([^\n]*?trCloseWaitsSay\(r, le\)\) \|\| trEntryStreak\(le\) \|\| t\(/.test(src) && /tail\(\(e\.stuck !== true && trCloseWaitsSay\(r, e\)\) \|\| trEntryStreak\(e\) \|\| t\(e\.stuck === true/.test(src)
          && trLiveOrderErrs([{ ts: "2026-10-27T01:00:00", symbol: "TMF", exchange: "sinopac", kind: "order_unconfirmed", entry_waits: true, park_id: "a", error: "x" }, { ts: "2026-10-27T01:16:00", symbol: "TMF", exchange: "sinopac", kind: "order_unconfirmed", entry_waits: true, park_id: "b", silent: true, error: "x" }],
            new Set(["TMF"]), { open: new Set(), running: true, orders: [] }).get("TMF").park_id === "b"
          && /連續 \{n\} 次/.test(val("tr.err.unconfirmedEntryStreak")) && /不要自己買賣/.test(val("tr.err.unconfirmedEntryStreak")));
        ok("平倉結果不明:部位列與事件列同一支,約 2 分鐘與最多 16 分鐘各一句,都叫他先不要自己買賣;停著那兩句不說再送",
          (src.match(/(?<!function )trCloseWaitsSay\(r, l?e\)/g) || []).length === 2
          && ["Short", "ShortPart", "ShortHalted"].every((k) => /盤中約 2 分鐘）不要自己買賣/.test(val("tr.err.closeWait" + k))) && ["Long", "LongHalted"].every((k) => /盤中最多 16 分鐘）不要自己買賣/.test(val("tr.err.closeWait" + k)))
          && ["ShortHalted", "LongHalted", "None"].every((k) => !/再送|急著/.test(val("tr.err.closeWait" + k))) && /照訊號再送/.test(val("tr.err.closeWaitShort"))); }
      ok("平倉先查到沒成交、旁邊的新倉另有一則(closed_apart):說沒成交,不說恢復開倉;已成交幾口的說其餘的",
        /e\.part_filled === true \? \(off \|\| e\.closed_apart === true \? "tr\.ov\.evUnconfirmedReleasedNoneRestHalted" : "tr\.ov\.evUnconfirmedReleasedNoneRest"\) : e\.closed_apart === true \? "tr\.ov\.evUnconfirmedReleasedCloseApart" : off \? "tr\.ov\.evUnconfirmedReleasedCloseAllNone" : "tr\.ov\.evUnconfirmedReleasedNone"/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"))
        && /沒有成交/.test(val("tr.ov.evUnconfirmedReleasedCloseApart")) && !/恢復開倉/.test(val("tr.ov.evUnconfirmedReleasedCloseApart")));
      ok("新倉其餘的沒成交(part_filled)兩句:說的是其餘的,下單停著那句不說恢復開倉",
        val("tr.ov.evUnconfirmedReleasedNoneRest") === "其餘的沒有成交，這個標的恢復開倉。" && val("tr.ov.evUnconfirmedReleasedNoneRestHalted") === "其餘的沒有成交。");
      ok("整台暫停的事件說明帶標的,讀不到標的走沒有標的那句",
        trHaltUnconfirmedNote({ reason: "[order_unconfirmed_unparked] BTCUSDT@spot: x" }) === 'tr.ov.evHaltUnconfirmedNote{"sym":"BTCUSDT"}'
        && trHaltUnconfirmedNote({ reason: "[order_unconfirmed_unparked]" }) === "tr.ov.evHaltUnconfirmedNoteNosym"
        && trHaltReasonText({ halt: { halted: true, source: "reconciler", reason: "[order_unconfirmed_unparked]" }, reconciler: { alive: true }, venues: V }) === "tr.haltUnconfirmedNosym"); }
    { // 一張單一列(designer v034 UX P2-1):解除了只剩那一列 P3、時間用 released_at;manual 沒解除不畫;沒有 id 的照舊
      const R = trUnconfirmedRows([
        { kind: "order_unconfirmed", park_id: "P1", ts: "2026-10-27T01:00:00" },
        { kind: "order_unconfirmed", park_id: "P1", ts: "2026-10-27T02:00:00", stuck: true },
        { kind: "order_unconfirmed", park_id: "P2", ts: "2026-10-27T01:10:00" },
        { kind: "order_unconfirmed", park_id: "P2", ts: "2026-10-27T02:10:00", stuck: true, released: true, released_at: "2026-10-27T03:00:00", filled: true },
        { kind: "order_unconfirmed", park_id: "manual:X:1", ts: "2026-10-27T01:20:00", manual: true },
        { kind: "order_unconfirmed", inflight_id: "ETH_market", ts: "2026-10-27T01:30:00", close_all: true, stuck: true },
        { kind: "order_unconfirmed", ts: "2026-10-27T01:40:00" }, { kind: "order_unconfirmed", ts: "2026-10-27T01:41:00" },
        { symbol: "S", error: "x", ts: "2026-10-27T01:50:00" }]);
      const by = (f) => R.filter(({ e }) => f(e));
      ok("一張單一列:還沒解除畫最新那列,解除了只畫那列(時間 released_at),manual 沒解除不畫,沒有 id 的一列一列",
        by((e) => e.park_id === "P1").length === 1 && by((e) => e.park_id === "P1")[0].e.stuck === true
        && by((e) => e.park_id === "P2").length === 1 && R.find(({ e }) => e.park_id === "P2").ms === trMs("2026-10-27T03:00:00")
        && by((e) => e.manual === true).length === 0 && by((e) => e.inflight_id === "ETH_market").length === 1
        && by((e) => e.kind === "order_unconfirmed" && !e.park_id && !e.inflight_id).length === 2 && by((e) => e.symbol === "S").length === 1);
      // 帳戶不同、id 一樣是兩張單
      for (const key of ["park_id", "inflight_id"]) { const U = (ts, o) => ({ kind: "order_unconfirmed", [key]: "BTC_market", ts: "2026-10-27T0" + ts + ":00:00", ...o }), REL = { released: true, released_at: "2026-10-27T05:00:00" };
        const see = (...x) => trUnconfirmedRows(x).map(({ e }) => [e.account || e.exchange, !!e.released]);
        ok("兩個帳戶同一個 " + key + ":各一列,一個解除了收不掉另一個的;只寫交易所的是原本那個帳戶的;沒寫是誰的只在同 id 只有一個帳戶時併",
          JSON.stringify(see(U(1, { exchange: "okx", account: "okx" }), U(2, { exchange: "okx", account: "okx__a2" }), U(3, { exchange: "okx", account: "okx__a2", ...REL }))) === '[["okx",false],["okx__a2",true]]'
          && JSON.stringify(see(U(1, { exchange: "okx" }), U(2, { exchange: "okx", account: "okx", ...REL }))) === '[["okx",true]]'
          && JSON.stringify(see(U(1, { exchange: "*" }), U(2, { exchange: "okx", ...REL }))) === '[["okx",true]]'
          && see(U(1, { exchange: "*" }), U(2, { exchange: "okx", ...REL }), U(3, { exchange: "okx", account: "okx__a2" })).length === 3, see(U(1, { exchange: "okx", account: "okx" }), U(3, { exchange: "okx", account: "okx__a2", ...REL })));
        // 同一個帳戶下一次平同一個商品,id 也一樣:上一次的「已解除」只收得掉它之前的
        const A = { exchange: "okx", account: "okx" }, two = see(U(1, { ...A, ...REL }), U(6, A)), old = see(U(1, A), U(2, { ...A, ...REL })), eq = see(U(5, A), U(1, { ...A, ...REL }));
        ok("同一個帳戶同一個 " + key + ":已解除之後又有一筆結果不明,兩列都在;之前或同時的才收掉", JSON.stringify(two.map((x) => x[1]).sort()) === "[false,true]" && JSON.stringify(old) === '[["okx",true]]' && JSON.stringify(eq) === '[["okx",true]]', [two, old, eq]);
        { const C = { ...A, close_all: true, released: true }, r1 = U(1, { ...C, released_at: "2026-10-27T02:00:00", filled: true }), r2 = U(3, { ...C, released_at: "2026-10-27T04:00:00", still_open: true });
          ok("同一個帳戶同一個 " + key + " 兩次都解除了:畫後一次的結果與時間", [[r1, r2], [r2, r1]].every((l) => { const x = trUnconfirmedRows(l); return x.length === 1 && x[0].e === r2 && x[0].ms === trMs(r2.released_at); }), trUnconfirmedRows([r1, r2])); }
        ok("沒有結果不明的單 · " + key + ":連帳戶與先後一起看", trNoUnconfirmed([U(1, A), U(2, { ...A, ...REL })]) === true && trNoUnconfirmed([U(1, { ...A, ...REL }), U(6, A)]) === false
          && trNoUnconfirmed([U(1, A), U(2, { exchange: "okx", account: "okx__a2", ...REL })]) === false && trNoUnconfirmed([U(1, { exchange: "okx" }), U(2, { ...A, ...REL })]) === true); } }
  }
  // 0.1.61 spec-paused:頂列短詞每一頁都出,而且跟標題下那一行出自同一份 trStateParts;頂列有詞時標題下去掉開頭那段狀態詞(§2.3 逐態表,真字串 zh)
  { const vm = require("vm"), R = path.join(__dirname, "..", "shell", "renderer");
    const cutB = (x, y) => src.slice(src.indexOf(x), src.indexOf(y));
    const fnC = (n) => src.slice(src.indexOf("function " + n + "("), src.indexOf("\nfunction ", src.indexOf("function " + n + "(") + 1));
    const pres = fs.readFileSync(path.join(R, "president.js"), "utf8"), presHeld = pres.slice(pres.indexOf("function presHeldLots("), pres.indexOf("\n}\n", pres.indexOf("function presHeldLots(")) + 3);
    const ctx = { LANG: "zh", Date, Math, Object, Array, String, Number, JSON, isFinite, isNaN, Set, Map, window: { blave: { platform: "win32" } }, PRESIDENT: "president", trStamp: () => "11/24 09:12", trKeyBad: () => false,
      trVenueLabel: (id) => ({ binance: "Binance", okx: "OKX" })[id] || id };   // 交易所顯示名本身在別處測;這裡只看句子怎麼代
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const /gm, "var ") + "\n" + fs.readFileSync(path.join(R, "i18n.js"), "utf8").replace(/^(const|let) /gm, "var "), ctx);
    vm.runInContext((cutB("/* ── 純邏輯(", "/* ── 純邏輯到此") + cutB("/* ── 視角純邏輯(", "/* ── 視角純邏輯到此")).replace(/^const /gm, "var "), ctx);
    vm.runInContext(STATE_FNS.map(fnC).join("\n") + STATE_SHIM + ["trTbHas", "trVenueId"].map(fnC).join("\n") + "\n" + fnC("trFailStopped") + fnC("trReport") + presHeld + '\nLANG = "zh";', ctx);
    const Z = (k, v) => vm.runInContext("t(" + J(k) + (v ? ", " + J(v) : "") + ")", ctx);
    const VB = { binance: { credentials: true, pair: true, order: true, account: true } }, VP = { president: VB.binance };
    const acct = (v, ok0 = true, extra) => ({ venues: { [v]: { ok: ok0, equity: 1, ...(ok0 ? {} : { error: "x" }), ...extra } } });
    const rep = (o) => ({ venues: VB, config: { amounts: { a: 1 } }, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: 9 }, account: acct("binance"), ...o });
    /* 回 [頂列, 標題下看得到的那一段, 整句, parts, 狀態, 切換器說明那個詞]。頂列與說明走 production 的 envCell;看得到的那一段照 trPaintHeadText 的規則:
       只有正常在下單時去掉開頭的狀態詞(綠點講了),其他一律整句 */
    const row = (env, report, st0, pending) => {
      ctx.TR = { env, st: { alive: true, running: true, ...st0, report }, pending: pending || null }; vm.runInContext("var TR = this.TR", ctx);
      const state = vm.runInContext("envHeadState(TR.st, Date.now())", ctx), p = vm.runInContext("trStateParts(" + J(state) + ")", ctx);
      const c = vm.runInContext("envCell(TR.env, TR.st, TR.pending)", ctx), top = c.top ? Z(c.top) : "", say = c.word ? Z(c.word) : c.run ? Z("tr.autoOn") : "";
      const full = vm.runInContext("trStateJoin", ctx)(p), vis = p.on && !(env === "cloud" && c.top === "tm.stUnknown") ? [p.fail, p.tail].filter(Boolean).join(" · ") : full;
      return [top, vis, full, p, state, say]; };
    const cloud = { cloud: { code: "OK", machine: { state: "running" } } };
    const T = {
      run: row("local", rep()),
      runLots: row("local", rep({ venues: VP, account: acct("president", true, { positions: { TXFJ6: { size: 2 } } }) })),
      runZ: row("local", rep({ config: { amounts: {} } })),
      halt: row("local", rep({ halt: { halted: true, source: "web", at: 1 } })),
      auto: row("local", rep({ halt: { halted: true, source: "reconciler", at: 1 } })),
      agent: row("local", rep({ halt: { halted: true, source: "agent", at: 1 } })), agentCloud: row("cloud", rep({ halt: { halted: true, source: "agent", at: 1 } }), cloud),
      dAgentCloud: row("cloud", rep({ halt: { halted: true, source: "desktop-agent", at: 1 } }), cloud),
      unc: row("cloud", rep({ halt: {}, reconciler: { alive: false, heartbeat_at: 9, stopped: { reason: "machine_restart", at: 1, gated: false } } }), cloud),
      offLast: row("local", rep({ reconciler: { alive: false, heartbeat_at: 9 } }), { running: false }),
      offNever: row("local", rep({ reconciler: { alive: false, heartbeat_at: null }, daemon: { reconciler: { running: false, wanted: false } } }), { running: false }),
      died: row("local", rep({ reconciler: { alive: false, heartbeat_at: 9 }, daemon: { reconciler: { running: false, wanted: true } } }), { running: false }),
      pend: row("local", rep({ halt: { halted: true, source: "web", at: 1 } }), {}, { want: "halted" }),
      failHalt: row("local", rep({ halt: { halted: true, source: "web", at: 1 }, account: acct("binance", false) })),
      cloudHalt: row("cloud", rep({ halt: { halted: true, source: "web", at: 1 } }), cloud),
      cloudStop: row("cloud", rep(), { ...cloud, cloud: { code: "OK", machine: { state: "stopped" } } }),
      noAcct: row("local", rep({ venues: {} })),
      boot: row("local", rep({ venues: VP, account: { read_at: Math.floor(Date.now() / 1000) - 40, venues: { president: { ok: false, error: { stage: "get_equity", msg: "no snapshot" } } } }, config: { amounts: {} }, halt: {},
        president_connect: { worker: { status: "ok", ok_at: Math.floor(Date.now() / 1000) - 5, wanted: true, at: Math.floor(Date.now() / 1000) - 5 } }, reconciler: { alive: false }, daemon: { reconciler: { running: false, wanted: false } } }), { running: false }) };
    const got = Object.fromEntries(Object.entries(T).map(([k, v]) => [k, [v[0], v[1], v[5]]]));
    const ON = Z("tr.autoOn"), J2 = (...x) => x.join(" · ");
    const E = {   // [頂列, 標題下, 切換器說明]
      run: ["", "", ON], runLots: ["", Z("tr.presAwake", { n: 2 }), ON], runZ: ["", Z("tr.runningZ"), Z("tr.runningZ")],
      halt: ["", Z("tr.head.pausedKeep"), Z("tr.halted")], unc: [Z("tr.cloud.mayTrade"), J2(Z("tr.cloud.mayTrade"), Z("tr.cloud.restartUnconfirmed")), Z("tr.cloud.mayTrade")],
      offLast: ["", J2(Z("tr.notStarted"), Z("tr.lastRun", { t: "11/24 09:12" })), Z("tr.notStarted")], offNever: ["", Z("tr.notStarted"), Z("tr.notStarted")],
      died: [Z("tr.s.notTrading"), Z("tr.died", { t: "11/24 09:12" }), Z("tr.s.died")], pend: ["", Z("tr.stopping"), Z("tr.stopping")],
      failHalt: [Z("cx.failShort"), J2(Z("cx.failShort"), Z("tr.head.pausedKeep")), Z("tr.halted")],
      cloudHalt: ["", Z("tr.head.pausedKeep"), Z("tr.halted")], cloudStop: [Z("tr.s.notTrading"), Z("side.stopped"), Z("side.stopped")], noAcct: ["", Z("tr.noAccount"), ""], boot: ["", Z("tr.presBooting"), Z("tr.presBooting")] };
    ok("逐態:頂列、標題下看得到的那一段、切換器說明(執行中／在倉／沒設金額／已暫停／可能仍在下單／尚未啟動兩種／異常停止整句／過場／連接失敗又已暫停／雲端已暫停／已停機／沒連帳戶)",
      Object.keys(E).every((k) => J(got[k]) === J(E[k])), J(Object.keys(E).filter((k) => J(got[k]) !== J(E[k])).map((k) => [k, got[k], E[k]])));
    const auto0 = () => row("local", rep({ halt: { halted: true, source: "reconciler", at: 1 } }));
    ok("不是人按的暫停:頂列不寫,標題下是整句「已暫停 · 原因」(頂列不講,切掉就沒有一處寫已暫停);說明是 env.st.autoPaused",
      T.auto[0] === "" && T.auto[5] === Z("env.st.autoPaused") && T.auto[1] === T.auto[2] && T.auto[3].tail && T.auto[1] === Z("env.st.autoPaused") + " · " + T.auto[3].tail, J(T.auto.slice(0, 3)));
    { // spec halt-silent-b §3(B3):重試中、讀帳類舊暫停兩句,真字串 zh/en、拉丁名留空格、漢字名不留
      const nowS = Math.floor(Date.now() / 1000), OUT = (venue, long = true) => ({ reconciler: { alive: true, heartbeat_at: 9, outage: { since: nowS - 1900, last: nowS - 10, venue, kind: "unknown", minutes: 31, long } } });
      const RH = (venue, ok0, age = 60, o) => rep({ halt: { halted: true, source: "reconciler", at: 1, kind: "read", venue, freeze: true }, account: { read_at: nowS - age, venues: { [venue]: { ok: ok0, equity: 1 } } }, ...o });
      const rf = row("local", rep(OUT("binance"))), rfP = row("local", rep({ venues: VP, account: acct("president"), ...OUT("president") })), rfN = row("local", rep(OUT(null)));
      const rf29 = row("local", rep(OUT("binance", false)));
      const cell = (rp) => { row("local", rp); return vm.runInContext("envCell('local', TR.st, false)", ctx); };
      const cB = cell(rep(OUT("binance"))), cP = cell(rep({ venues: { paper: VB.binance }, account: acct("paper"), ...OUT("paper") }));
      ok("切換器:讀不到滿 30 分 → 紅記號＋「沒有在下單」;模擬帳戶不亮紅記號、詞照講、也不亮綠點(設計真畫面複看第 5 條)",
        cB.dot === "bad" && cB.word === "tr.s.notTrading" && cB.run === false && cP.dot === null && cP.word === "tr.s.notTrading" && cP.run === false, J([cB, cP]));
      ok("B3 重試中:頂列「沒有在下單」、標題下整句「沒有在下單，停損也不執行 · 讀不到 Binance 帳戶，重試中」;不滿 30 分照舊執行中",
        rf[0] === "沒有在下單" && rf[1] === "沒有在下單，停損也不執行 · 讀不到 Binance 帳戶，重試中" && rf[2] === rf[1] && rf29[0] === "" && rf29[5] === ON, J([rf.slice(0, 3), rf29.slice(0, 2)]));
      ok("B3 重試中:台灣期貨商寫短名、不留空格(讀不到統一帳戶);回報沒帶交易所寫「讀不到帳戶，重試中」",
        rfP[1] === "沒有在下單，停損也不執行 · 讀不到統一帳戶，重試中" && rfN[1] === "沒有在下單，停損也不執行 · 讀不到帳戶，重試中", J([rfP[1], rfN[1]]));
      const up = row("local", RH("binance", true)), down = row("local", RH("binance", false)), pres = row("local", RH("president", true, 60, { venues: VP }));
      const old = row("local", RH("binance", true, 400)), noAcct = row("local", rep({ halt: { halted: true, source: "reconciler", at: 1, kind: "read", venue: "binance", freeze: true }, account: null }));
      const z = row("local", RH("binance", true, 60, { config: { amounts: {} } }));
      ok("B3 讀帳類舊暫停:讀得到 →「已暫停，停損也不執行 · Binance 帳戶一度讀不到，現在正常」;讀不到 →「… · 讀不到 Binance 帳戶」;頂列不寫、說明是 env.st.autoPaused「已暫停」",
        up[1] === "已暫停，停損也不執行 · Binance 帳戶一度讀不到，現在正常" && down[1] === "已暫停，停損也不執行 · 讀不到 Binance 帳戶" && up[0] === "" && up[5] === Z("env.st.autoPaused")
        && pres[1] === "已暫停，停損也不執行 · 統一帳戶一度讀不到，現在正常", J([up.slice(0, 2), down[1], pres[1]]));
      ok("B3 讀帳類舊暫停:讀數超過 5 分鐘、沒有讀數、Z 都退回一般自動暫停那句;讀不到那句不接「串接失敗」",
        [old, noAcct, z].every((x) => x[1].indexOf("一度讀不到") < 0 && x[1].indexOf("讀不到 Binance") < 0 && x[1].indexOf("已暫停，停損也不執行") < 0)
        && old[1] === auto0()[1] && down[3].fail === null && down[2].indexOf(Z("cx.failShort")) < 0);
      ok("B3 讀帳類舊暫停:標題下也不掛「串接失敗」的紅記號(trPaintHead 的 failStop 看 hp.read)", /const failStop = !quiet && !da && trFailStopped\(state, hr\) && !hp\.read && !hp\.still && !hp\.fly;/.test(src) && down[3].read === true && up[3].read === true && !row("local", RH("binance", true, 400))[3].read);
      // spec halt-silent-b 檔尾補註(int/023 稽核 P2-1,同網頁 9c4865fea):讀帳類一律講原因句。舊 lib = 沒凍結、holds_all 不是 true(沒帶也算)、對帳器活著;
      // 只有舊 lib 又讀得到時開頭只寫「已暫停」,其他都帶「停損也不執行」;都不落 pausedKeep「平倉停損照常」。替身照 runtime 的真實形狀帶 holds_all
      const HK = (ok0, h, o) => row("local", RH("binance", ok0, 60, { halt: { halted: true, source: "reconciler", at: 1, kind: "read", venue: "binance", ...h }, ...o }));
      const OLD = { freeze: false, holds_all: false }, deadRec = { reconciler: { alive: false, heartbeat_at: 9 } };
      const oUp = HK(true, OLD), oDown = HK(false, OLD), oNoField = HK(true, { freeze: false }), fUp = HK(true, { freeze: true, holds_all: true }), fDown = HK(false, { freeze: true, holds_all: true });
      const onlyHolds = HK(true, { holds_all: true }), onlyFreeze = HK(true, { freeze: true }), oDead = HK(true, OLD, deadRec);
      ok("B3 舊 lib(holds_all false、對帳器活著)讀得到 →「已暫停 · Binance 帳戶一度讀不到，現在正常」;沒帶 holds_all 的舊 runtime 同一句;說明照舊 env.st.autoPaused",
        oUp[1] === "已暫停 · Binance 帳戶一度讀不到，現在正常" && oNoField[1] === oUp[1] && oUp[5] === Z("env.st.autoPaused") && oUp[3].read === true, J([oUp.slice(0, 2), oNoField[1]]));
      ok("B3 舊 lib 還讀不到、凍結兩態、只有 holds_all:true、只帶 freeze、對帳器沒在跑:都帶「停損也不執行」＋原因句",
        oDown[1] === "已暫停，停損也不執行 · 讀不到 Binance 帳戶" && fDown[1] === oDown[1] && [fUp, onlyHolds, onlyFreeze, oDead].every((x) => x[1] === "已暫停，停損也不執行 · Binance 帳戶一度讀不到，現在正常"),
        J([oDown[1], fDown[1], fUp[1], onlyHolds[1], onlyFreeze[1], oDead[1]]));
      ok("B3 讀帳類不落 pausedKeep「平倉停損照常」(trHeadSimple 排除 kind read)", [oUp, oDown, oNoField, fUp, fDown, onlyHolds, onlyFreeze, oDead].every((x) => x[1].indexOf(Z("tr.head.pausedKeep")) < 0 && /讀不到/.test(x[1]))
        && /if \(h\.kind === "read" && trHaltRead\(r\)\) return null;/.test(src));
      // int-023 r2 P2-1:心跳還新鮮、supervisor 說對帳器沒在跑(daemon.reconciler.running false)→ 停損不走,舊 lib 讀得到也帶「停損也不執行」
      const supDead = HK(true, OLD, { daemon: { reconciler: { running: false, wanted: true } } });
      ok("B3 舊 lib 讀得到、但 supervisor 說對帳器沒在跑(心跳還新鮮):帶「停損也不執行」,不只寫「已暫停」(trRecAlive,同 trExitsRun)",
        supDead[1] === "已暫停，停損也不執行 · Binance 帳戶一度讀不到，現在正常" && /const oldUp = rd && hr\.up && !trHaltFreeze\(r\) && r\.halt\.holds_all !== true && trRecAlive\(r\);/.test(src), supDead[1]);
      // int-023 r2 P3-1:讀帳類但讀數過期(5 分鐘外)、舊 lib、對帳器活著 → 照一般那套落 pausedKeep(同網頁 pfHaltRead 是 null 時的 pfPausedBits)
      const staleOld = row("local", RH("binance", true, 400, { halt: { halted: true, source: "reconciler", at: 1, kind: "read", venue: "binance", freeze: false, holds_all: false } }));
      ok("B3 讀帳類、讀數過期的舊 lib:不講讀不到原因句,落 pausedKeep「已暫停 · 不開新倉，平倉停損照常」(同網頁)", staleOld[1] === Z("tr.head.pausedKeep") && staleOld[1].indexOf("讀不到") < 0, staleOld[1]);
      // int-023 r2 P3-6:holds_all false 但對帳器沒在跑 → 不講「照常執行」;自動暫停走全停那句
      const deadAuto = row("local", rep({ reconciler: { alive: false, heartbeat_at: 9 }, halt: { halted: true, source: "reconciler", at: 1, holds_all: false } }));
      ok("暫停(holds_all false、自動來源)而對帳器沒在跑:原因句是全停那句(不叫人按啟動的 tr.haltReasonAllZ),不講「平倉與停損停利照常執行」", deadAuto[1].indexOf(Z("tr.haltReason")) < 0 && deadAuto[1].indexOf(Z("tr.haltReasonAllZ")) >= 0, deadAuto[1]);
      vm.runInContext('LANG = "en"', ctx);
      const rfE = row("local", rep(OUT("binance"))), upE = row("local", RH("president", true, 60, { venues: VP }));
      vm.runInContext('LANG = "zh"', ctx);
      ok("B3 en:Not trading, stops won’t run either · Can't read the Binance account, retrying;台灣期貨商寫 President",
        rfE[1] === "Not trading, stops won’t run either · Can't read the Binance account, retrying" && upE[1] === "Paused, stops won’t run either · The President account was unreadable, now it's back", J([rfE[1], upE[1]])); }
    ok("agent 自己按的急停:頂列不寫,說明與標題下整句開頭是「已暫停下單」(同事件列 tr.ov.evHalt,Wei 12-16),不是 env.st.autoPaused「已暫停」;兩個視角同字",
      [T.agent, T.agentCloud, T.dAgentCloud].every((v) => v[0] === "" && v[5] === Z("tr.ov.evHalt") && v[1] === v[2] && v[2] === Z("tr.ov.evHalt") + " · " + v[3].tail && v[5] !== Z("env.st.autoPaused")), J([T.agent.slice(0, 3), T.agentCloud.slice(0, 3)]));
    ok("§2.2 規則 1:整句帶出口的不拆(異常停止、統一登入停了、下單機起不來、串接失敗停著)——lead 是 null、看得到的 = 整句",
      T.died[3].lead === null && T.died[1] === T.died[2]
      && [row("local", rep(), { alive: true, running: false, lastExit: { code: 1, at: Date.now() }, restarts: 9 }),
        row("local", rep({ halt: { halted: true, source: "web", at: 1 }, account: acct("binance", false), reconciler: { alive: false, heartbeat_at: 9 } }), { running: false })].every((x) => x[3].lead === null && x[0] && x[1] === x[2]),
      J([T.died.slice(0, 3)]));
    ok("M1 統一下單程式剛起:頂列不寫,標題下與說明都是「下單程式啟動中…」",
      T.boot[4] === "dead" && T.boot[0] === "" && [1, 2, 5].every((i) => T.boot[i] === Z("tr.presBooting")), J(T.boot.slice(0, 3)));
    { // 稽核 B1:雲端主機在跑、這一刻連不上(alive false / transient,上一份回報 30 分鐘前)或回報過舊(stale):頂列不講「執行中」,同系統匣「讀不到狀態」;標題下照出整句(狀態詞頂列沒講)
      const now = Date.now(), cl = (o, alive) => ({ alive, cloud: { code: "OK", machine: { state: "running" }, last_ok_at: now - 30 * 60000, ...o } });
      const tr0 = row("cloud", rep(), cl({ transient: true }, false)), dead0 = row("cloud", rep(), cl({}, false)), st0 = row("cloud", rep(), cl({ stale: true, reported_at: Math.floor(now / 1000) - 600, server_time: Math.floor(now / 1000), fetched_at: now }, true));
      const halt0 = row("cloud", rep({ halt: { halted: true, source: "web", at: 1 } }), cl({ transient: true }, false)), ok0 = row("cloud", rep(), cl({}, true)), stop0 = row("cloud", rep(), { alive: false, cloud: { code: "OK", machine: { state: "stopped" } } });
      ok("B1 雲端連不上／回報過舊:頂列 = 讀不到狀態(transient、alive false、stale 三種;已暫停也一樣),標題下照出整句;連得上不寫字、說明是執行中;已停機講沒有在下單、說明是已停機",
        [tr0, dead0, st0, halt0].every((x) => x[4] !== "unknown" && x[0] === Z("tm.stUnknown") && x[1] === x[2] && x[0].indexOf(Z("tr.s.on")) < 0)
        && tr0[2] === Z("tr.autoOn") && ok0[0] === "" && ok0[1] === "" && ok0[5] === ON && stop0[0] === Z("tr.s.notTrading") && stop0[5] === Z("side.stopped") && Z("tm.stUnknown") === "讀不到狀態", J([tr0, dead0, st0, halt0, ok0, stop0].map((x) => x.slice(0, 3).concat(x[4]))));
      // 稽核 B3:上一份回報是「可能仍在下單」(主機重開沒能確認停住)就照講危險詞,不降成讀不到狀態
      const uncR = rep({ halt: {}, reconciler: { alive: false, heartbeat_at: 9, stopped: { reason: "machine_restart", at: 1, gated: false } } });
      const uTr = row("cloud", uncR, cl({ transient: true }, false)), uSt = row("cloud", uncR, cl({ stale: true, reported_at: Math.floor(now / 1000) - 600, server_time: Math.floor(now / 1000), fetched_at: now }, true));
      ok("B3 雲端連不上／回報過舊＋可能仍在下單:頂列照講「可能仍在下單」(transient、stale 兩種)", [uTr, uSt].every((x) => x[4] === "unconfirmed" && x[0] === Z("tr.cloud.mayTrade")), J([uTr, uSt].map((x) => x.slice(0, 3).concat(x[4]))));
      ok("B3 同情境標題下是整句「可能仍在下單 · 原因」(紅字仍找得到原因那句;trPaintHead 再接最後更新)",
        [uTr, uSt].every((x) => x[1] === x[2] && x[2] === Z("tr.cloud.mayTrade") + " · " + Z("tr.cloud.restartUnconfirmed")), J([uTr, uSt].map((x) => x.slice(0, 3)))); }
    ok("§2.2 沒連帳戶／讀取中:頂列沒詞,標題下照出整句", T.noAcct[0] === "" && T.noAcct[1] === T.noAcct[2] && T.noAcct[2] === Z("tr.noAccount"));
    // §3 三種以前一上一下講不同話的情況:切換器說明那個詞一定跟標題下開頭那段是同一件事
    const pair = (x) => { const L = x[3].lead; return L === null || L === x[5] || (L === Z("tr.runningZ").split(" · ")[0] && x[5] === Z("tr.runningZ")) || (x[4] === "setup" && x[5] === Z("cap.pending")); };
    const S3 = {
      quiet: row("local", rep({ config: { amounts: {} }, halt: {}, reconciler: { alive: false, heartbeat_at: 9 }, daemon: { reconciler: { running: false, wanted: false } } }), { running: false }),
      ask: row("local", rep({ halt: { halted: true, source: "web", at: 1 }, account_guard: { venue: "binance", book_hold: { venue: "binance", ask: true, halted: true } } })),
      rk: row("local", rep({ halt: { halted: true, source: "reconciler", at: 1 }, reconciler: { alive: false, heartbeat_at: 9 }, daemon: { reconciler: { running: false, wanted: false } } }), { running: false }) };
    ok("§3 安靜回復:標題下與說明都是「尚未啟動下單」(不是「已暫停」),頂列不寫", S3.quiet[3].lead === Z("tr.notStarted") && S3.quiet[5] === Z("tr.notStarted") && S3.quiet[0] === "", J(S3.quiet.slice(0, 3)));
    // 頁首簡化 §7:確認帳戶那一態寫成一行「已暫停，停損也不執行 · 認不出…」,後果黏在狀態詞上不拆(lead null、整句在標題下)
    ok("§3 換金鑰要確認帳戶(人按的暫停也一樣):頂列不寫、說明「已暫停」、標題下是 tr.head.acct 整句", S3.ask[3].lead === null && S3.ask[0] === "" && S3.ask[5] === Z("tr.halted") && S3.ask[1] === Z("tr.head.acct"), J(S3.ask.slice(0, 3)));
    ok("§3 Blave 重開過(來源是對帳器、envHeadWord 會說自動暫停):說明跟標題下同是「已暫停」", S3.rk[3].lead === Z("tr.halted") && S3.rk[5] === Z("tr.halted") && S3.rk[0] === "", J(S3.rk.slice(0, 3)));
    const all = Object.values(T).concat(Object.values(S3));
    ok("切換器說明與標題下開頭那段在每一態都是同一個詞;頂列只會是四個詞之一或不寫", all.every(pair) && all.every((x) => ["", "tr.cloud.mayTrade", "tm.stUnknown", "cx.failShort", "tr.s.notTrading"].some((k) => x[0] === (k && Z(k)))), J(all.filter((x) => !pair(x)).map((x) => [x[0], x[1], x[5]])));
    const headP = (fnC("trPaintHeadText") + fnC("trPaintHead"));
    ok("trPaintHead:正常在下單時標題下只留後續句,其他一律整句＋最後更新(雲端讀不到新狀態時也是整句);沒字才 hidden(本來就空的照舊);title 與讀屏用整句",
      /const vis = quiet \? stale : hp\.on && !\(ro && top\.cell\.top === "tm\.stUnknown"\) \? \[hp\.fail, hp\.tail, stale\]\.filter\(Boolean\)\.join\(" · "\) : full;/.test(headP)
      && /desc\.hidden = !vis && \(quiet \|\| !!full\) && !alc && !ownP;/.test(headP)
      && /desc\.appendChild\(tx\); trNamedBack\(desc, lnAt\); desc\.title = quiet \? vis : full;/.test(headP) && /srSay\(text\)/.test(headP) && /else tx\.textContent = vis;/.test(headP)
      && headP.indexOf("const vis =") < headP.indexOf("desc.textContent = \"\"") && !/trShortState|trStateText/.test(headP)); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();

