// shell/daemon.js(本機常駐程式的宿主)對**真的** runtime/local_daemon.py 跑一輪:啟動、簽章指令、
// 拒收沒簽的、狀態檔、收工。跑法:node tests/check_shell_daemon.js(需要 python3;不碰 ~/Blave)
const fs = require("fs"), os = require("os"), path = require("path");
const { createDaemonHost, UI_COMMANDS, MAIN_ONLY_COMMANDS, argsOk, closeAllStarted } = require("../shell/daemon.js");
const ROOT = path.join(__dirname, "..");
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), "blave-dh-")), WS = path.join(BASE, "workspace");
fs.mkdirSync(path.join(WS, "manager"), { recursive: true });
fs.mkdirSync(path.join(WS, "strategies"), { recursive: true });
fs.writeFileSync(path.join(WS, "manager", "wait_for_bar.py"), "");
fs.symlinkSync(path.join(ROOT, "lib"), path.join(WS, "lib"));   // halt 走 lib/guard;用 repo 那份,唯讀
let red = 0;
const t = (name, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + name); if (!ok) red++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PY = process.env.BLAVE_TEST_PYTHON || "python3";
const host = createDaemonHost({ python: PY, script: path.join(ROOT, "runtime", "local_daemon.py"), base: BASE, workspace: WS,
  env: { PATH: process.env.PATH, HOME: os.homedir(), BLAVE_KLINE_SOURCE: "binance", BLAVE_PROXY_TOKEN: "must-not-matter" } });

(async () => {
  t("daemon 沒跑:resume 直接回 DAEMON_DOWN,不寫檔", (await host.send("resume", {})).error === "DAEMON_DOWN"
    && !fs.existsSync(path.join(WS, "state", "local_cmd", "in")));
  t("畫面沒有的指令不送(delete_strategy)", (await host.send("delete_strategy", { name: "x" })).error === "NOT_ALLOWED");
  t("白名單不含會動報告排程 / 偏好的指令", !["report_delete", "preferences_set", "tz_set"].some((c) => UI_COMMANDS.has(c)));
  t("設定 › Agent 規則的兩個寫入只准主行程送(trusted),renderer 的 trade-send 送不出來", MAIN_ONLY_COMMANDS.has("preferences_set") && MAIN_ONLY_COMMANDS.has("reply_lang_set")
    && (await host.send("preferences_set", { rules: ["x"] })).error === "NOT_ALLOWED" && (await host.send("reply_lang_set", { lang: "en" })).error === "NOT_ALLOWED");
  // 設定 › Agent 規則:形狀同 api agent_command 的兩支驗證;上限是傳輸天花板(100 × 1000),不是介面的 10 × 150
  t("preferences_set:規則陣列,每條單行、1–1000 字、至多 100 條;[] 合法(刪掉最後一條)",
    argsOk("preferences_set", { rules: ["每個策略都要設停損", "字".repeat(1000)] }) && argsOk("preferences_set", { rules: [] })
    && argsOk("preferences_set", { rules: Array.from({ length: 100 }, (_, i) => "r" + i) }) && argsOk("preferences_set", { rules: ["含\t的也收(agent 寫得出來,整份覆寫時要送得回去)"] })
    && [{ rules: Array.from({ length: 101 }, () => "r") }, { rules: ["字".repeat(1001)] }, { rules: ["  "] }, { rules: [3] }, { rules: "a" }, {},
      { rules: ["a"], x: 1 }, ...["a\nb", "a\rb", "a\x0bb", "a\x1cb", "a\x85b", "a\u2028b", "a\u2029b"].map((r) => ({ rules: [r] }))].every((a) => !argsOk("preferences_set", a)));
  t("reply_lang_set:七碼或空、custom 與 lang 互斥、custom ≤40 字不含 < > 換行、不收 if_unset",
    ["zh", "cn", "en", "es", "pt", "vi", "ja", ""].every((l) => argsOk("reply_lang_set", { lang: l })) && argsOk("reply_lang_set", { lang: "", custom: "Deutsch" })
    && argsOk("reply_lang_set", { lang: "", custom: "" }) && argsOk("reply_lang_set", { lang: "", custom: "한".repeat(40) })
    && [{ lang: "de" }, { lang: "ZH" }, { lang: "en", custom: "Deutsch" }, { lang: "", custom: "한".repeat(41) }, { lang: "", custom: "<b>" },
      { lang: "", custom: "a\nb" }, { lang: "", custom: "   " }, { lang: "", custom: 5 }, { lang: "en", if_unset: true }, { custom: "Deutsch" }, {}].every((a) => !argsOk("reply_lang_set", a)));
  // 參數形狀:renderer 被攻破時不能藉 credentials 把任意 key 寫進 .env,也不能拿掉別的 key
  { // 多帳戶(spec desktop-multi-account §4.3;形狀 = api agent_command._account_args_error)
    const OKX = { OKX_API_KEY: "k-123456", OKX_SECRET_KEY: "s-123456", OKX_PASSPHRASE: "p 1" }, PAPER = { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper" };
    t("多帳戶 credentials:新增與換加開帳戶金鑰只收 trusted;venue 要是那一組的交易所;name／kind 只跟 new;renderer 帶 account 一律不收",
      argsOk("credentials", { env: OKX, venue: "okx", account: "new", name: "主力 2", kind: "normal" }, true) && argsOk("credentials", { env: OKX, venue: "okx", account: "okx__a2" }, true)
      && argsOk("credentials", { env: OKX, venue: "okx", account: "okx" }, true) && argsOk("credentials", { env: OKX }, true)
      && !argsOk("credentials", { env: OKX, venue: "okx", account: "new" }) && !argsOk("credentials", { env: PAPER, venue: "paper", account: "new" })
      && !argsOk("credentials", { env: OKX, venue: "bybit", account: "new" }, true) && !argsOk("credentials", { env: OKX, account: "new" }, true)
      && !argsOk("credentials", { env: OKX, venue: "okx", account: "bybit__a2" }, true) && !argsOk("credentials", { env: OKX, venue: "okx", account: "okx__a2", name: "x" }, true)
      && !argsOk("credentials", { env: OKX, venue: "okx", account: "new", kind: "copy" }, true) && !argsOk("credentials", { env: OKX, venue: "okx", name: "x" }, true)
      && !argsOk("credentials", { env: OKX, venue: "okx", account: "new", extra: 1 }, true) && !argsOk("credentials", { env: { OKX_API_KEY: "k-123456" }, venue: "okx", account: "new" }, true)
      && ["", " a", "a ", "a  b", "W".repeat(21), "a\tb", "a\u202eb", "a\u0007"].every((n) => !argsOk("credentials", { env: OKX, venue: "okx", account: "new", name: n }, true))
      && argsOk("credentials", { env: OKX, venue: "okx", account: "new", name: "W".repeat(20) }, true));
    t("account_rename 在白名單、剛好 account＋清過的 name", UI_COMMANDS.has("account_rename") && argsOk("account_rename", { account: "okx__a2", name: "期貨" })
      && !argsOk("account_rename", { account: "okx__a2" }) && !argsOk("account_rename", { account: "../x", name: "a" }) && !argsOk("account_rename", { account: "okx", name: "a ", x: 1 }));
    t("照帳戶解除:account 取代 env(互斥);close_then_unbind 另收 request_id;clear_book 只收 true",
      argsOk("credentials_remove", { account: "okx__a2" }) && argsOk("credentials_remove", { account: "okx__a2", clear_book: true }) && argsOk("close_then_unbind", { account: "okx__a2", request_id: "r1" })
      && !argsOk("credentials_remove", { account: "okx__a2", env: ["OKX_API_KEY"] }) && !argsOk("credentials_remove", { account: "okx__a2", request_id: "r1" })
      && !argsOk("close_then_unbind", { account: "okx__a2", clear_book: false }) && !argsOk("credentials_remove", { account: "OKX" }));
    t("amounts 只帶 allocations:{策略: {帳戶 id: 金額}},不跟 amounts／contracts 並送;金額有限、0–1e9",
      argsOk("amounts", { allocations: { trend: { binance: 500, okx__a2: 0 } } }) && !argsOk("amounts", { allocations: { trend: { binance: 1 } }, amounts: { trend: 1 } })
      && !argsOk("amounts", { allocations: {} }) && !argsOk("amounts", { allocations: { trend: { binance: -1 } } }) && !argsOk("amounts", { allocations: { trend: { binance: Infinity } } })
      && !argsOk("amounts", { allocations: { trend: { "BAD": 1 } } }) && !argsOk("amounts", { allocations: { "a.b": { binance: 1 } } }) && !argsOk("amounts", { allocations: { trend: { binance: 2e9 } } }));
    t("amounts 的 wait_account:只跟 allocations 一起、合法 id、在 allocations 裡有格子",
      argsOk("amounts", { allocations: { trend: { binance: 500, okx__a2: 100 } }, wait_account: "okx__a2" }) && argsOk("amounts", { allocations: { trend: { binance: 500 } }, wait_account: "binance" })
      && !argsOk("amounts", { allocations: { trend: { binance: 500 } }, wait_account: "okx__a2" }) && !argsOk("amounts", { amounts: { trend: 1 }, wait_account: "binance" })
      && [null, 5, "", "../x", "toString", ["binance"], true].every((w) => !argsOk("amounts", { allocations: { trend: { binance: 1 } }, wait_account: w }))
      && !argsOk("amounts", { allocations: null, wait_account: "binance" }) && !argsOk("amounts", { allocations: { trend: null }, wait_account: "binance" })
      && !argsOk("amounts", { allocations: { trend: { binance: 1 } }, wait_account: "binance", if_idle: true }));
    t("resume／resume_wait 收 accounts(1–32、不重複);halt、close_all 收一個 account;book_account_confirm 收 account 或 venue",
      ["resume", "resume_wait"].every((c) => argsOk(c, { accounts: ["okx__a2"], alone: true }) && !argsOk(c, { alone: true }) && !argsOk(c, { accounts: ["okx__a2"], alone: false }) && !argsOk(c, { accounts: ["okx__a2"], alone: true, strategies: ["a"] }) && !argsOk(c, { accounts: ["binance", "okx__a2"], alone: true })) && !argsOk("halt", { account: "okx__a2", alone: true })
      && argsOk("resume", { accounts: ["okx__a2"] }) && argsOk("resume_wait", { accounts: ["binance", "okx__a2"] }) && !argsOk("resume", { accounts: [] }) && !argsOk("resume", { accounts: ["a", "a"] })
      && !argsOk("resume", { account: "okx__a2" }) && argsOk("halt", { account: "okx__a2", reason: "desktop ui" }) && !argsOk("halt", { account: "x y" })
      && argsOk("close_all", {}) && argsOk("close_all", { account: "okx__a2" }) && !argsOk("close_all", { accounts: ["okx__a2"] })
      && argsOk("book_account_confirm", { account: "okx__a2", same: true }) && argsOk("book_account_confirm", { venue: "okx", same: false })
      && !argsOk("book_account_confirm", { account: "okx__a2", venue: "okx", same: true }));
    t("restart_reconciler 收 {} 或剛好一個合法 account(只起那一支);壞 id、多欄、accounts 陣列都拒",
      argsOk("restart_reconciler", {}) && argsOk("restart_reconciler", { account: "okx__a2" }) && argsOk("restart_reconciler", { account: "binance" })
      && !argsOk("restart_reconciler", { account: "../x" }) && !argsOk("restart_reconciler", { account: "OKX" }) && !argsOk("restart_reconciler", { account: 5 })
      && !argsOk("restart_reconciler", { account: "okx__a2", reason: "x" }) && !argsOk("restart_reconciler", { accounts: ["okx__a2"] })
      && !argsOk("retest_accounts", { account: "okx__a2" })); }
  t("credentials 只收這一版認得的 key 與值", argsOk("credentials", { env: { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper", PAPER_BOUND_TS: "1789920000" } })
    && !argsOk("credentials", { env: { BINANCE_API_KEY: "x" } }) && !argsOk("credentials", { env: { PAPER_API_KEY: "paper", PATH: "/tmp" } })
    && !argsOk("credentials", { env: {} }) && !argsOk("credentials", { env: { PAPER_API_KEY: "paper" }, extra: 1 }));
  t("credentials_remove 只准拿掉認得的 key", argsOk("credentials_remove", { env: ["PAPER_API_KEY", "paper_secret_key"] })
    && !argsOk("credentials_remove", { env: ["blave_api_key"] }) && !argsOk("credentials_remove", { env: [] }));
  // clear_book(Wei 2026-11-06):畫面說了解除會清帳本才帶;只收 true
  t("解除／平倉後解除收 clear_book: true,其他值拒;綁定一律不收(換綁不清帳本)",
    argsOk("credentials_remove", { env: ["PAPER_API_KEY"], clear_book: true })
    && argsOk("close_then_unbind", { env: ["PAPER_API_KEY"], request_id: "r1", clear_book: true })
    && [true, false, "true", 1, null].every((v) => !argsOk("credentials", { env: { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper", PAPER_BOUND_TS: "1789920000" }, clear_book: v }))
    && [false, "true", 1, null].every((v) => !argsOk("credentials_remove", { env: ["PAPER_API_KEY"], clear_book: v })
      && !argsOk("close_then_unbind", { env: ["PAPER_API_KEY"], clear_book: v })));
  t("平倉後解除收 close_state: true(兩種形狀),其他值拒;直接解除不收",
    argsOk("close_then_unbind", { env: ["PAPER_API_KEY"], request_id: "r1", clear_book: true, close_state: true }) && argsOk("close_then_unbind", { account: "okx__a2", request_id: "r1", close_state: true })
    && [false, "true", 1, null].every((v) => !argsOk("close_then_unbind", { env: ["PAPER_API_KEY"], close_state: v }) && !argsOk("close_then_unbind", { account: "okx__a2", close_state: v }))
    && !argsOk("credentials_remove", { env: ["PAPER_API_KEY"], close_state: true }) && !argsOk("credentials_remove", { account: "okx__a2", close_state: true }));
  t("amounts:名字、有限非負數、上限", argsOk("amounts", { amounts: { a_b: 1000, c: 0 } }) && !argsOk("amounts", { amounts: { a: -1 } })
    && !argsOk("amounts", { amounts: { a: 1e12 } }) && !argsOk("amounts", { amounts: { "../x": 1 } }) && !argsOk("amounts", { amounts: { a: "1" } }));
  // 台指期換執行合約(txf-contract-switch §1):contracts 選填、整份;值只收三個家族代號原字、名字要在這次的 amounts 裡
  { const A = { txf_st: 20, mxf_x: 3, btc: 100 };
    t("amounts + contracts:整份、空的、不帶都收", argsOk("amounts", { amounts: A, contracts: { txf_st: "TMF", mxf_x: "TXF" } })
      && argsOk("amounts", { amounts: A, contracts: {} }) && argsOk("amounts", { amounts: A }) && argsOk("amounts", { amounts: A, contracts: { txf_st: "TXF" } })
      && argsOk("amounts", { amounts: Object.fromEntries(Array.from({ length: 200 }, (_, i) => ["s" + i, 1])), contracts: Object.fromEntries(Array.from({ length: 200 }, (_, i) => ["s" + i, "MXF"])) }));
    t("amounts + contracts:型別或形狀錯就拒", [
      { amounts: A, contracts: null }, { amounts: A, contracts: [] }, { amounts: A, contracts: "TMF" }, { amounts: A, contracts: 1 },
      { amounts: A, contracts: { txf_st: "tmf" } }, { amounts: A, contracts: { txf_st: "TXFR1" } }, { amounts: A, contracts: { txf_st: "BTCUSDT" } },
      { amounts: A, contracts: { txf_st: 10 } }, { amounts: A, contracts: { txf_st: null } }, { amounts: A, contracts: { txf_st: ["TMF"] } },
      { amounts: A, contracts: { other: "TMF" } }, { amounts: A, contracts: { constructor: "TMF" } }, { amounts: A, contracts: { __proto__: null, "a.b": "TMF" } },
      { amounts: { ["x".repeat(65)]: 1 }, contracts: { ["x".repeat(65)]: "TMF" } },
      { amounts: Object.fromEntries(Array.from({ length: 200 }, (_, i) => ["s" + i, 1])), contracts: Object.fromEntries(Array.from({ length: 201 }, (_, i) => ["s" + i, "MXF"])) },
      { amounts: A, contracts: { txf_st: "TMF" }, extra: 1 }, { amounts: A, venue: "paper" }, { contracts: { txf_st: "TMF" } },
    ].every((a) => !argsOk("amounts", a))); }
  t("不收參數的指令帶了參數就拒", argsOk("close_all", {}) && !argsOk("close_all", { venue: "x" }) && (await host.send("close_all", { x: 1 })).error === "BAD_ARGS");
  // 策略版本就地還原:剛好 name + n;名字規則 = runtime / api 那一條(128、不收「.」),版號 1..1e6 的整數
  t("version_restore:在白名單裡,剛好 name + n", UI_COMMANDS.has("version_restore") && argsOk("version_restore", { name: "momo_" + "x".repeat(123), n: 1000000 })
    && [{}, { name: "momo" }, { n: 1 }, { name: "momo", n: 1, x: 1 }, { name: "x".repeat(129), n: 1 }, { name: "a.b", n: 1 }, { name: "../x", n: 1 },
      { name: "momo", n: 0 }, { name: "momo", n: 1000001 }, { name: "momo", n: 1.5 }, { name: "momo", n: "1" }, { name: "momo", n: true }, { name: 5, n: 1 }]
      .every((a) => !argsOk("version_restore", a)));
  /* 畫面事件:**「沒有這個檔」與「讀不到這個檔」是兩件事**(同雲端那一支)。
     檔不在 = 這台電腦上真的沒做過那幾件事 → 空清單;讀不到(EACCES / EIO / 檔壞了)要往上拋,
     renderer 的 catch 才會把它畫成「讀不到」,而不是替資料斷言「這段期間沒有發生事情」。 */
  { const uiFile = path.join(WS, "state", "ui_events.jsonl");
    t("事件:檔案不在 = 真的沒有事件(空清單,不拋)", !fs.existsSync(uiFile) && JSON.stringify(host.events({ days: 30 })) === "[]");
    fs.mkdirSync(path.join(WS, "state"), { recursive: true });
    fs.writeFileSync(uiFile, JSON.stringify({ ts: Math.floor(Date.now() / 1000), type: "halt", venue: "paper" }) + "\n{壞行}\n");
    t("事件:讀得到就照列,壞行跳過", host.events({ days: 30 }).length === 1 && host.events({ days: 30 })[0].type === "halt");
    fs.chmodSync(uiFile, 0o000);
    let threw = false; try { host.events({ days: 30 }); } catch (_) { threw = true; }
    // root 讀得到任何檔:那種環境下這一條測不到,別假裝驗過
    if (process.getuid && process.getuid() === 0) console.log("SKIP  事件:讀不到就往上拋(以 root 跑,chmod 擋不住)");
    else t("事件:讀不到(EACCES)就往上拋,不可以回空清單冒充「沒有事件」", threw);
    fs.chmodSync(uiFile, 0o600); fs.unlinkSync(uiFile);
    // e2e 0.1.8 #76:自動下單執行中結束 app → 時間軸上要有一筆(沿用 halt 那一列,說明是「什麼單都不下」)
    const before = Math.floor(Date.now() / 1000); host.noteQuit();
    const ev = host.events({ days: 1 });
    t("事件:結束 app 記一筆 halt,帶 holds_all(說明換成什麼單都不下)", ev.length === 1 && ev[0].type === "halt" && ev[0].holds_all === true && ev[0].ts >= before);
    fs.writeFileSync(uiFile, JSON.stringify({ ts: before, type: "resume_wait", venue: "paper", holds_all: "yes", extra: { x: 1 } }) + "\n");
    t("事件:holds_all 只收布林,其餘欄位不往畫面送", JSON.stringify(host.events({ days: 1 })) === JSON.stringify([{ ts: before, type: "resume_wait", venue: "paper" }]));
    fs.unlinkSync(uiFile);
    const mainSrc = fs.readFileSync(path.join(ROOT, "shell", "main.js"), "utf8"), q = mainSrc.slice(mainSrc.indexOf('app.on("before-quit"'));
    t("事件:只有「自動下單還在執行」那個確認框按了結束才記(agent 回合那個框不記)", (q.match(/_tradeHost\.noteQuit\(\)/g) || []).length === 1
      && q.indexOf("_tradeHost.noteQuit()") > q.indexOf("tmLabels.quitTitle") && q.indexOf("_tradeHost.noteQuit()") < q.indexOf("tmLabels.quitTurnTitle")); }
  // spawn 同步 throw(EPERM 不走 error 事件;start() 會從計時器重入,不接就是主行程未捕捉例外)
  { const eperm = createDaemonHost({ python: PY, script: "x.py", base: BASE, workspace: WS, env: {}, spawnFn: () => { throw Object.assign(new Error("spawn EPERM"), { code: "EPERM" }); } });
    let ok = true, r; try { r = eperm.start(); } catch (_) { ok = false; }
    t("spawn 同步 throw EPERM:start() 不丟、回 false、isRunning=false、lastExit 記 EPERM", ok && r === false && !eperm.isRunning() && eperm.status().lastExit.error === "EPERM"); }
  // spawn 失敗(python 不在):不能是未捕捉例外,isRunning 要回 false,stop() 要馬上回來(稽核 B1)
  const bad = createDaemonHost({ python: path.join(BASE, "no-such-python"), script: "x.py", base: BASE, workspace: WS, env: {} });
  bad.start(); await sleep(300);
  const t0 = Date.now(); await bad.stop();
  t("spawn 失敗:isRunning=false、stop() 不卡", !bad.isRunning() && Date.now() - t0 < 1000 && (await bad.send("resume", {})).error === "DAEMON_DOWN");
  host.start();
  for (let i = 0; i < 100 && !host.status().alive; i++) await sleep(200);
  const st = host.status();
  t("起得來、狀態檔有心跳", st.running && st.alive && st.report && st.report.daemon.signed === true);
  t("狀態檔不含 secret 與任何 key 值", !/[0-9a-f]{64}/.test(JSON.stringify(st.report)));
  { // 啟動在主行程等版本閘(最多 5 秒)時按了暫停:暫停先寫檔,晚到的啟動不送(網頁稽核 int-026-web P3-1 的電腦版)
    const has = typeof host.stopSeq === "function", seq = (a) => (has ? host.stopSeq(a) : 0), s0 = seq({}), sA = seq({ accounts: ["okx__a2"] }), sB = seq({ accounts: ["okx__a3"] });
    const first = await host.send("halt", { reason: "menu bar" }), late = await host.send("resume_wait", {}, { stops: s0 }), lateA = await host.send("resume_wait", { accounts: ["okx__a2"] }, { stops: sA });
    t("等版本閘時按暫停(選單列、手機也算):後到的啟動不送,暫停留著", has && first.ok === true && late.error === "SUPERSEDED" && lateA.error === "SUPERSEDED" && fs.existsSync(path.join(WS, "state", "HALT")));
    const w1 = seq({}), a1 = seq({ accounts: ["okx__a2"] }), b1 = seq({ accounts: ["okx__a3"] }); await host.send("halt", { account: "okx__a2" });
    t("只暫停一個帳戶:擋那個帳戶晚到的啟動,不擋整台與別的帳戶", has && seq({}) === w1 && seq({ accounts: ["okx__a3"] }) === b1 && seq({ accounts: ["okx__a2"] }) !== a1 && sB !== undefined); }
  const h = await host.send("halt", {});
  t("簽章的 halt → ack ok、HALT 檔出現", h.ok === true && fs.existsSync(path.join(WS, "state", "HALT")));
  // 暫停並關閉部位的事件列要分得出有沒有真的開始平倉:這個 workspace 沒有 manager/flatten.py,runtime 回 halted_only → closing false
  { const uiFile = path.join(WS, "state", "ui_events.jsonl"), s1 = host.stopSeq({}), ca = await host.send("close_all", {}), lateC = await host.send("resume_wait", {}, { stops: s1 });
    const ev = host.events({ days: 1 }).filter((e) => e.type === "halt_close");
    t("close_all 只掛了暫停(halted_only):事件 halt_close 帶 closing false", ca.ok === true && ca.result === "close_all=halted_only" && ev.length === 1 && ev[0].closing === false);
    t("等版本閘時按〔暫停並關閉部位〕:close_all 自己送出去(不降成一般暫停),後到的啟動不送", ca.ok === true && lateC.error === "SUPERSEDED");
    t("closeAllStarted:started / already_running(含重開停止的前綴)才算在平倉", closeAllStarted("close_all=started") && closeAllStarted("close_all=already_running")
      && closeAllStarted("close_all=restart_stopped:started") && ["close_all=halted_only", "close_all=halted_capital_manual", "close_all=restart_stopped:nothing_closed",
        "close_all=restart_stopped:capital_manual", "", null, undefined, { x: 1 }].every((r) => !closeAllStarted(r)));
    try { fs.unlinkSync(uiFile); } catch (_) {} }
  // 模擬 agent 往 in/ 丟一份沒簽的 resume:daemon 要拒收,HALT 還在
  const forged = "forged" + Date.now();
  const inDir = path.join(WS, "state", "local_cmd", "in");
  fs.writeFileSync(path.join(inDir, forged + ".json"), JSON.stringify({ body: JSON.stringify({ id: forged, cmd: "resume", args: {}, ts: Date.now() / 1000 }), mac: "" }));
  let ack = null;
  for (let i = 0; i < 50 && !ack; i++) { await sleep(200); try { ack = JSON.parse(fs.readFileSync(path.join(WS, "state", "local_cmd", "ack", forged + ".json"), "utf8")); } catch (_) {} }
  t("沒簽的 resume 被拒、HALT 沒被拿掉", ack && ack.ok === false && fs.existsSync(path.join(WS, "state", "HALT")));
  { const pf = path.join(WS, "state", "preferences.md"), rl = path.join(WS, "state", "reply_lang");
    const p = await host.send("preferences_set", { rules: ["每個策略都要設停損", "回測至少三年"] }, { trusted: true });
    t("preferences_set 經 daemon → ack 回真正落檔的陣列、檔案是 `- ` 條列", p.ok === true && JSON.stringify(p.result && p.result.rules) === '["每個策略都要設停損","回測至少三年"]'
      && fs.readFileSync(pf, "utf8") === "- 每個策略都要設停損\n- 回測至少三年\n");
    const r1 = await host.send("reply_lang_set", { lang: "", custom: "Deutsch" }, { trusted: true }), r2 = await host.send("reply_lang_set", { lang: "", custom: "" }, { trusted: true });
    t("reply_lang_set 經 daemon → 自訂語言落檔;兩個都空 = 刪檔(自動)", r1.ok === true && r1.result && r1.result.custom === "Deutsch" && r2.ok === true && !fs.existsSync(rl)); }
  const big = await host.send("amounts", { amounts: Object.fromEntries(Array.from({ length: 200 }, (_, i) => ["s".repeat(120) + i, 1])) });
  t("超過 16KB 的指令在這一側就擋下", big.error === "TOO_LARGE");
  { /* 這台電腦的事件記哪個帳戶(「到 app 平掉」照帳戶收):替身程式照抄 runtime 的回答(command_listener._cmd_resume、_resume_accounts、_held_for_book、_lift_pauses) */
    const B2 = fs.mkdtempSync(path.join(os.tmpdir(), "blave-dh2-")), W2 = path.join(B2, "workspace"), S2 = path.join(W2, "state"), says = path.join(B2, "says.txt"), fake = path.join(B2, "fake.js");
    fs.mkdirSync(S2, { recursive: true });
    fs.writeFileSync(fake, `const fs = require("fs"), d = ${JSON.stringify(path.join(S2, "local_cmd"))}; setInterval(() => { for (const f of fs.readdirSync(d + "/in").filter((x) => x.endsWith(".json"))) {
      fs.unlinkSync(d + "/in/" + f); fs.writeFileSync(d + "/ack/" + f + ".t", JSON.stringify({ ok: true, result: fs.readFileSync(${JSON.stringify(says)}, "utf8") })); fs.renameSync(d + "/ack/" + f + ".t", d + "/ack/" + f); } }, 20); setTimeout(() => process.exit(), 60000);`);
    const h2 = createDaemonHost({ python: process.execPath, script: fake, base: B2, workspace: W2, env: { PATH: process.env.PATH } }), uf = path.join(S2, "ui_events.jsonl"), rep = path.join(S2, "local_status.json");
    const report = (ids) => fs.writeFileSync(rep, JSON.stringify({ venues: Object.fromEntries(ids.map((v) => [v, { credentials: true }])) }));
    const did = async (cmd, args, says_, opt) => { try { fs.unlinkSync(uf); } catch (_) {} fs.writeFileSync(says, says_); await h2.send(cmd, args, opt); return JSON.stringify(h2.events({ days: 1 }).map((e) => [e.type, e.account || "", ...(e.account ? [e.venue] : [])])); };
    fs.writeFileSync(rep, JSON.stringify({ venues: {}, daemon: { add_brokers: ["fubon", "sinopac"] } }));
    t("〔新增帳戶〕能列哪幾家期貨商(daemon.add_brokers):回報原樣交給畫面", JSON.stringify(h2.status().report.daemon.add_brokers) === '["fubon","sinopac"]');
    report(["okx", "okx__a2"]); h2.start(); const A2 = ["okx__a2", "okx"];
    t("事件帶帳戶:暫停、平倉照 args.account;整台的不帶", await did("halt", { account: "okx__a2" }, "halted account=okx__a2") === JSON.stringify([["halt", ...A2]]) && await did("close_all", { account: "okx__a2" }, "close_all=started") === JSON.stringify([["halt_close", ...A2]])
      && await did("halt", {}, "halted", { by: "phone" }) === '[["halt",""]]' && h2.events({ days: 1 })[0].by === "phone");
    t("解除連接照 args.account;單帳戶的不帶", await did("credentials_remove", { account: "okx__a2" }, "removed") === JSON.stringify([["venue_disconnected", ...A2]]) && await did("credentials_remove", { env: ["OKX_API_KEY"] }, "removed") === '[["venue_disconnected",""]]');
    const cu = await did("close_then_unbind", { account: "okx__a2" }, "x"); h2.status(); const mid = h2.events({ days: 1 }).length; report(["okx"]); h2.status(); const end = h2.events({ days: 1 });
    t("平倉並解除一個帳戶:回報裡那個帳戶不見了才記,帶帳戶", cu === "[]" && mid === 0 && end.length === 1 && end[0].type === "venue_disconnected" && end[0].account === "okx__a2");
    for (const [c, w] of [["resume", "resumed"], ["resume_wait", "resumed_wait"]]) {
      const two = { accounts: ["okx", "okx__a2"] };
      t(c + " 點名帳戶:每個啟動到的各一筆,略過的不記;沒有一個啟動、held(先問帳本)不記", await did(c, two, w + " accounts=okx,okx__a2") === JSON.stringify([[c, "okx", "okx"], [c, ...A2]]) && await did(c, two, w + " accounts=okx__a2 (none paused)") === JSON.stringify([[c, ...A2]])
        && await did(c, two, "resumed accounts= (skipped okx,okx__a2: no reconciler)") === "[]" && await did(c, { accounts: ["okx__a2"], alone: true }, w + " accounts=okx__a2; reconciler restarted") === JSON.stringify([[c, ...A2]]) && await did(c, { accounts: ["okx__a2"], alone: true }, "reconciler restarted; held: okx__a2 START_FAILED") === JSON.stringify([[c, ...A2]]) && await did(c, two, "held: okx await book_account_confirm") === "[]" && await did(c, {}, "held: okx awaits book_account_confirm") === "[]");
      t(c + " 整台:一筆、不帶帳戶(結果的 accounts= 只是順便解掉的那幾個)", await did(c, {}, w + " accounts=okx__a2 kept=okx; reconciler already running") === JSON.stringify([[c, ""]]) && await did(c, two, "看不懂") === JSON.stringify([[c, "okx", "okx"], [c, ...A2]]));
    }
    t("綁定的 account 可以是 new:不當帳戶記", await did("credentials", { env: { OKX_API_KEY: "k-123456", OKX_SECRET_KEY: "s-123456", OKX_PASSPHRASE: "p-123456" }, venue: "okx", account: "new" }, "ok", { trusted: true }) === '[["venue_connected",""]]' && !/new/.test(fs.readFileSync(uf, "utf8")));
    /* 解除帳戶與曲線、「已連接」寫哪一家:OKX 是有記錄的那一個,旁邊加開 Binance */
    { const eqh = path.join(S2, "equity_history.jsonl"), sec = Math.floor(Date.now() / 1000), on = { credentials: true, account: true }, K = { OKX_API_KEY: "k-123456", OKX_SECRET_KEY: "s-123456", OKX_PASSPHRASE: "p-123456" };
      const two = (v, ids) => fs.writeFileSync(rep, JSON.stringify({ venues: v, trade_accounts: ids.map((id) => ({ id, bound: true })), account: { venues: { okx: { ok: true, equity: 3, currency: "USDT" }, binance__a2: { ok: true, equity: 5, currency: "USDT" } } } }));
      const seed = () => { fs.writeFileSync(eqh, [7200, 3600].map((ago, i) => JSON.stringify({ ts: sec - ago, venue: "okx", equity: 300 + i, currency: "USDT" }) + "\n").join("")); two({ okx: on, binance__a2: { credentials: true, account: false } }, ["binance__a2", "okx"]); };
      const cut = async (args) => { seed(); const sent = did("credentials_remove", args, "removed"); if (args.account === "okx") two({ binance__a2: { credentials: true, account: false } }, ["binance__a2"]);   // 回報比回覆先換:它已經不在上面
        await sent; two({ okx: on, binance__a2: { credentials: true, account: false } }, ["binance__a2", "okx"]); const e = h2.equity({ days: "all" }); return [e.curve.length, e.baseline_ts === sec - 7200]; };
      const other = await cut({ account: "binance__a2" }), self = await cut({ account: "okx" }), whole = await cut({ env: ["OKX_API_KEY"] });
      t("解除別的帳戶:有記錄的那一個的曲線與起算點都留著;解除它自己、單帳戶的解除照舊重新起算", JSON.stringify([other, self, whole]) === "[[2,true],[0,false],[0,false]]");
      // 平倉並解除:機器平完、回報裡不見了才算。okx 與加開的都解除後再綁 OKX 的另一個帳戶,代號又是 okx
      const gone = async (account, left) => { await did("close_then_unbind", { account }, "x"); two(left.okx ? { okx: on } : left, Object.keys(left)); h2.status(); };
      const next = () => { fs.appendFileSync(eqh, JSON.stringify({ ts: sec, venue: "okx", equity: 5000, currency: "USDT" }) + "\n"); two({ okx: on }, ["okx"]); const e = h2.equity({ days: "all" }); return [e.curve.map((x) => x.equity), e.baseline_ts === sec]; };
      seed(); await gone("binance__a2", { okx: on }); const keep = h2.equity({ days: "all" }).curve.length;
      seed(); await gone("okx", { binance__a2: { credentials: true, account: false } }); await gone("binance__a2", {}); const fresh = next();
      t("平倉並解除:別的帳戶不動有記錄的那條曲線;有記錄的那一個解除後,同一家另一個帳戶從它自己的第一點開始", JSON.stringify([keep, fresh]) === "[2,[[5000],true]]");
      // 逾時之後才讀到的成功也算:解除帳戶兩條路都重新起算
      const late = async (cmd) => { for (let i = 0; i < 40; i++) { seed(); fs.writeFileSync(says, "x"); const r = await h2.send(cmd, { account: "okx" }, { timeoutMs: 60 }); if (!r.ok) continue; two({}, []); h2.status(); return next(); } return null; };
      const l1 = await late("credentials_remove"), l2 = await late("close_then_unbind");
      t("解除在逾時之後才讀到成功:曲線一樣重新起算", JSON.stringify([l1, l2]) === "[[[5000],true],[[5000],true]]");
      // 台灣四家期貨商加開的帳戶:回報的 venues 寫交易所名、帳戶清單寫代號。還在上面就還沒解除;讀不到 .env 的那一輪不算
      const resets = () => fs.readFileSync(eqh, "utf8").split("\n").filter((l) => /"reset"/.test(l)).length, saw = () => { h2.status(); return [h2.events({ days: 1 }).map((e) => [e.type, e.account]), resets()]; }, off = [];
      for (const b of ["president", "capital", "sinopac", "fubon"]) { const id = b + "__a2", gone = (e) => JSON.stringify(e) === JSON.stringify([[["venue_disconnected", id]], 1]), still = (e) => JSON.stringify(e) === "[[],0]";
        seed(); two({ [b]: on }, [id]);
        for (const say of ["started", "already_running", "held", "flatten_busy", "key_rejected", "market_closed", "unconfirmed"]) { await did("close_then_unbind", { account: id }, "close_then_unbind=" + say); if (!still(saw())) off.push([b, say, saw()]); }
        fs.writeFileSync(rep, JSON.stringify({ venues: {}, venues_unread: true })); if (!still(saw())) off.push([b, "unread", saw()]);
        two({ okx: on }, ["okx"]); if (!gone(saw())) off.push([b, "gone", saw()]); }
      t("平倉並解除台灣期貨商加開的帳戶:平倉中、停住、沒平成、讀不到設定時都不算解除;真的不見了才記一次、曲線重新起算", !off.length); if (off.length) console.log(JSON.stringify(off));
      const venue = async (cmd, args, opt) => { await did(cmd, args, "ok", opt); return h2.events({ days: 1 }).map((e) => e.venue); };
      two({ binance__a2: { credentials: true, account: false } }, ["binance__a2"]); const okx = await venue("credentials", { env: K, venue: "okx", account: "new" }, { trusted: true }), halt = await venue("halt", {});
      t("加開帳戶:「已連接」寫這次連的那一家;整台的事件寫交易所名,不是帳戶代號", JSON.stringify([okx, halt]) === '[["okx"],["binance"]]'); }
    fs.writeFileSync(uf, ["OKX", "okx__a2222", "../x", 3, null, { a: 1 }, "okx__a2"].map((account) => JSON.stringify({ ts: Math.floor(Date.now() / 1000), type: "resume", venue: "okx", account })).join("\n") + "\n");
    t("讀事件:帳戶形狀不對的拿掉那一欄,事件照列(當整台的)", JSON.stringify(h2.events({ days: 1 }).map((e) => ("account" in e ? e.account : "-"))) === '["-","-","-","-","-","-","okx__a2"]');
    await h2.stop(); fs.rmSync(B2, { recursive: true, force: true }); }
  // 權益歷史:reset 之前的點不進曲線;今天的損益以今天第一個點為基準;沒有帳戶時 today 是 null(不編數字)
  const now = Math.floor(Date.now() / 1000), eqf = path.join(WS, "state", "equity_history.jsonl");
  fs.writeFileSync(eqf, [{ ts: now - 9000, venue: "paper", equity: 5 }, { ts: now - 8000, reset: true }, "garbage",
    { ts: now - 7200, venue: "paper", equity: 10000 }, { ts: now - 3600, venue: "paper", equity: 10100 }]
    .map((r) => (typeof r === "string" ? r : JSON.stringify(r))).join("\n") + "\n");
  const eq = host.equity({ days: 1 });
  t("equity():reset 前的點與壞行不進曲線", eq.curve.length === 2 && eq.curve[0].equity === 10000 && eq.baseline_ts === now - 7200);
  t("equity():沒有讀得到的帳戶 → today 是 null;不帶 unrealized(帶 null 畫面會多一格「—」)", eq.today === null && !("unrealized" in eq));
  const pid = st.report.daemon.pid;
  await host.stop();
  let gone = false; try { process.kill(pid, 0); } catch (_) { gone = true; }
  t("stop():daemon 行程結束", gone && !host.isRunning());
  t("stop() 之後 status 不再說活著", host.status().alive === false);
  host.start();
  for (let i = 0; i < 100 && !host.status().alive; i++) await sleep(200);
  t("再起一份:拿得到鎖、換了新的 secret 也能簽", host.status().alive && (await host.send("halt", {})).ok === true);
  await host.stop();
  fs.rmSync(BASE, { recursive: true, force: true });
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
