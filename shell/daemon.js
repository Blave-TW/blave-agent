/* 本機常駐程式(runtime/local_daemon.py)在外殼這一側的宿主:起它、把簽章 secret 經 stdin 交給它、
   寫指令檔、讀 ack 與狀態檔。設計:blave-canon output/specs/desktop-local-daemon-design-2026-09.md。

   - secret 每次啟動重新產生,只存在這個行程的記憶體與 daemon 的記憶體:不進環境變數(同用戶 `ps -E`
     讀得到)、不落檔、不過 IPC 給 renderer。renderer 只能說「我要送哪個指令」,簽章在這裡做。
   - stdin 這條 pipe 一直握著不關:daemon 讀到 EOF = app 沒了 → 它自己收工並帶走對帳器。所以 app 被
     SIGKILL 也不會留下一支沒人管的下單行程。
   - 不依賴 electron:測試(tests/check_shell_daemon.js)直接 require 這個檔。 */
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const { spawn } = require("child_process");
const wsfile = require("./wsfile");

// renderer 可以要求送的指令。比 daemon 的 ALLOWED 窄:畫面上沒有的功能不開(報告排程、偏好、刪策略…
// 在電腦版走別條路或還沒做);多開一個就是多一個 renderer 被攻破時能碰到的面。
const UI_COMMANDS = new Set(["halt", "resume", "resume_wait", "amounts", "execution", "credentials", "credentials_remove", "close_then_unbind",
  "restart_reconciler", "retest_accounts", "close_all", "book_account_confirm", "version_restore", "stats_refresh", "signal_preview",
  "manage_optimize", "manage_backtest", "manage_cancel", "rename_strategy", "account_rename"]);
// manage_optimize 是 Deferred(腳本最長 120 秒才 ack),等 ack 的時間另給;雲端那條(main.js cloud-send)也用這一份
// rename_strategy:runtime 給改名子行程 60 秒(_RENAME_TIMEOUT_S;剛開 app 冷啟動 import numpy/pandas 可能好幾秒),再加排隊,等 90 秒
const CMD_TIMEOUT_MS = { manage_optimize: 150000, rename_strategy: 90000 };
// 只有主行程送得出的(send(…, { trusted: true })):設定 › Agent 規則的兩個寫入(shell/agentrules.js)。不放進 UI_COMMANDS:
// renderer 的寫入必須經過 rules-save / reply-lang-save 那兩支 IPC——「規則檔讀不到就不寫」那道閘在那裡,通用的 trade-send 繞得過它;
// api 的雲端白名單(CLOUD_COMMANDS = UI_COMMANDS + …,api/tests/check_desktop_cloud_command.py 釘住)也就不跟著變。
// president_local(統一本機開通,shell/president_local.js)也只有主行程送:帳密在這裡封裝,renderer 碰不到密文以外的東西;
// 它不在 api 的任何清單(runtime local_daemon.LOCAL_ONLY)
// capital_local(群益本機開通,shell/capital_local.js)同一套:身分證與交易密碼在主行程封裝
// sinopac_local(永豐本機開通,shell/sinopac_local.js)同一套:金鑰、身分證、憑證密碼在主行程封裝
// touchance_local(達錢行情連接,shell/touchance_local.js):沒有憑證,但會在用戶機上起常駐行程、開本機連線,只准主行程送
// hyperliquid_local(Hyperliquid 連接,shell/hyperliquid_local.js):私鑰由 daemon 產生、封裝交回主行程,只准主行程送
// strategy_import(拉回這台電腦,shell/transfer.js down):主行程比過兩份 sha256、把檔寫進 state/transfer_in/<id>/ 之後才送,
// 指令只帶暫存代號與雜湊;renderer 送不了,也就塞不進任意的檔
// send() 記下最近一次真的寫出去的這幾道(trade_stopped 的用戶三類,telemetry.js STOP_USER_CMD 同一組)
const STOP_CMDS = new Set(["halt", "close_all", "close_then_unbind", "credentials_remove", "credentials"]);
const PAUSE_CMDS = new Set(["halt", "close_all", "close_then_unbind"]);
const CLOSE_CMDS = new Set(["close_all", "close_then_unbind"]), LAUNCH_CMDS = new Set(["resume", "resume_wait", "restart_reconciler"]);
const LAUNCH_SEEN_MS = 30000, LAUNCH_MAX_MS = 5 * 60000;   // 啟動成功之後等狀態檔反映(見 launchPending);心跳停住時最多等五分鐘
const MAIN_ONLY_COMMANDS = new Set(["preferences_set", "reply_lang_set", "president_local", "capital_local", "sinopac_local", "fubon_local", "touchance_local", "strategy_import", "hyperliquid_local"]);
const PRESIDENT_OPS = ["setup", "cert", "secrets", "probe", "host", "test_order", "start", "stop"];   // = runtime president_connect.LOCAL_OPS
const CAPITAL_OPS = ["setup", "bind", "secrets", "probe", "start", "stop"];   // = runtime capital_local.LOCAL_OPS
const TOUCHANCE_OPS = ["check", "start", "stop"];   // = runtime touchance_local.LOCAL_OPS
const SINOPAC_OPS = require("./sinopac_local").OPS, SINOPAC_LOGIN_OPS = require("./sinopac_local").LOGIN_OPS;
const FUBON_OPS = require("./fubon_local").OPS, FUBON_LOGIN_OPS = require("./fubon_local").LOGIN_OPS;
const ID_RE = /^[A-Za-z0-9_-]{1,64}$/;
const MAX_BYTES = 16 * 1024;          // = daemon 的 MAX_BYTES;超過它會直接拒收
const HEARTBEAT_DEAD_MS = 60 * 1000;  // 設計 §4:heartbeat_at 超過 60 秒 = daemon 死了
/* exit 3 = 另一支 daemon 還握著這個 workspace 的鎖。最常見的是上一個 app 的那支還在收工:它發現 app 沒了 ≤1 秒、
   等對帳器撤單 5 秒、補 SIGKILL 3 秒,最壞約 10 秒放鎖(上一個 app 自己的 stop() 也是 9 秒強殺)。2+5+10 秒蓋過這個
   最壞情況,再多一次 10 秒當餘裕;27 秒後還握著的就不是「在收工」,是另一個活著的實例,落到原本的失敗狀態。
   **只等不殺**:持鎖的可能是另一個合法的 app。 */
const LOCK_RETRY_MS = [2000, 5000, 10000, 10000];
const LOCK_SETTLE_MS = 3000;          // exit 3 在 python 起來的頭一兩秒內就會發生;撐過這段才算拿到鎖
const STOP_KILL_MS = 9000, STOP_GIVE_UP_MS = 11000;   // 收工預算(見 stop());只有測試會換

/* renderer 送來的參數在這裡先驗形狀(稽核 S6):daemon 端的 handler 會再驗一次語意,這一層擋的是
   「renderer 被攻破時能塞什麼」——例如 credentials 帶任意 key 寫進 workspace 的 .env。
   **renderer 這條路只收模擬交易**。Binance 的金鑰走另一條:主行程(binance_link.js)查過權限(沒有交易權限的 key 不存)
   之後才用 send(…, { trusted: true }) 送,那時認 TRUSTED_CRED_KEYS。renderer 被攻破也繞不過那道檢查。
   解除綁定是安全方向,renderer 可以拿掉兩種。 */
const CRED_KEYS = { PAPER_API_KEY: /^paper$/, PAPER_SECRET_KEY: /^paper$/, PAPER_BOUND_TS: /^\d{9,11}$/ };
/* trusted(主行程送的)那條路,一家一組:payload 必須**剛好是其中一組**(多一個、少一個都不收——半把金鑰留在 .env 比沒有更糟)。
   Binance 的形狀照 binance_link;OKX / BingX / Gate.io / Bybit 的金鑰長相各不同(OKX 是帶連字號的 UUID),只擋明顯不是金鑰的,
   同 cloudcmd.js KEY_SHAPE / PASS_SHAPE;名字同 cloudcmd.CONNECT_VENUES(= 網頁 CX_VENUES) */
const BN_KEY = /^[A-Za-z0-9]{16,128}$/, ANY_KEY = /^[\x21-\x7e]{4,256}$/, PASSPHRASE = /^[^\r\n]{1,256}$/;
const TRUSTED_SETS = [
  { BINANCE_API_KEY: BN_KEY, BINANCE_SECRET_KEY: BN_KEY },
  { OKX_API_KEY: ANY_KEY, OKX_SECRET_KEY: ANY_KEY, OKX_PASSPHRASE: PASSPHRASE },
  { BINGX_API_KEY: ANY_KEY, BINGX_SECRET_KEY: ANY_KEY },
  { GATEIO_API_KEY: ANY_KEY, GATEIO_SECRET_KEY: ANY_KEY },
  { BYBIT_API_KEY: ANY_KEY, BYBIT_SECRET_KEY: ANY_KEY },
  { STOCKCOIN_API_KEY: ANY_KEY, STOCKCOIN_SECRET_KEY: ANY_KEY },
];
// Bitget 只在閘門翻開後才收(cloudcmd.BITGET_VERIFIED_MODES);解除綁定一直拿得掉
const BITGET_SET = { BITGET_API_KEY: ANY_KEY, BITGET_SECRET_KEY: ANY_KEY, BITGET_PASSPHRASE: PASSPHRASE };
if (require("./cloudcmd").BITGET_VERIFIED_MODES.length) TRUSTED_SETS.push(BITGET_SET);
// Bitunix 同上(cloudcmd.BITUNIX_VERIFIED_MODES)
const BITUNIX_SET = { BITUNIX_API_KEY: ANY_KEY, BITUNIX_SECRET_KEY: ANY_KEY };
if (require("./cloudcmd").BITUNIX_VERIFIED_MODES.length) TRUSTED_SETS.push(BITUNIX_SET);
// CoinW 同上(cloudcmd.COINW_VERIFIED_MODES)
const COINW_SET = { COINW_API_KEY: ANY_KEY, COINW_SECRET_KEY: ANY_KEY };
if (require("./cloudcmd").COINW_VERIFIED_MODES.length) TRUSTED_SETS.push(COINW_SET);
// KuCoin 同上(cloudcmd.KUCOIN_VERIFIED_MODES)
const KUCOIN_SET = { KUCOIN_API_KEY: ANY_KEY, KUCOIN_SECRET_KEY: ANY_KEY, KUCOIN_PASSPHRASE: PASSPHRASE };
if (require("./cloudcmd").KUCOIN_VERIFIED_MODES.length) TRUSTED_SETS.push(KUCOIN_SET);
const TRUSTED_CRED_KEYS = Object.assign({}, ...TRUSTED_SETS);
// 統一的五行由 president_local 的 cert 步寫(runtime local_bind_gate);解除綁定是安全方向,renderer 可以拿掉
// = runtime president_connect._bound_env 寫的六行(稽核 S4:少一行解綁後會留 PRESIDENT_TEST_URL)
const PRESIDENT_ENV = ["PRESIDENT_ACCOUNT", "PRESIDENT_PASSWORD", "PRESIDENT_CA_PASSWORD", "PRESIDENT_CA_PATH", "PRESIDENT_URL", "PRESIDENT_TEST_URL"];
// 群益本機的兩行(runtime capital_local._bound_env 寫的 sentinel)
const CAPITAL_ENV = ["CAPITAL_API_KEY", "CAPITAL_PASSWORD"];
// 永豐的五行(runtime sinopac_service.bound_env 寫的哨兵與憑證路徑;機器端用小寫名)。只有 sinopac_local 的 bind 寫得進去,renderer 可以拿掉
const SINOPAC_ENV = ["SINOPAC_API_KEY", "SINOPAC_SECRET_KEY", "SINOPAC_CA_PASSWD", "SINOPAC_PERSON_ID", "SINOPAC_CA_PATH"];
// 富邦的四行(runtime fubon_service.bound_env):同上,只有 fubon_local 的 bind 寫得進去
const FUBON_ENV = ["FUBON_API_KEY", "FUBON_CA_PASSWORD", "FUBON_PERSON_ID", "FUBON_CA_PATH"];
// Hyperliquid 的兩行(主地址＋vault 標記)由 daemon 的 hyperliquid_local 寫;不進 TRUSTED_SETS(沒有貼金鑰這條路),解除綁定拿得掉
const HYPERLIQUID_ENV = ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"];
const REMOVABLE = new Set([...HYPERLIQUID_ENV, ...Object.keys(CRED_KEYS), ...Object.keys(TRUSTED_CRED_KEYS), ...Object.keys(BITGET_SET), ...Object.keys(BITUNIX_SET), ...Object.keys(COINW_SET), ...Object.keys(KUCOIN_SET), ...PRESIDENT_ENV, ...CAPITAL_ENV, ...SINOPAC_ENV, ...FUBON_ENV]);
// 帳戶 id、名稱、種類(= api accounts.valid_id／clean_name／KINDS;spec desktop-multi-account §4.3)
const ACCT_ID_RE = /^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/, ACCT_KINDS = ["normal", "lead"], ACCT_MAX_PER = 32;   // = api TRADE_ACCOUNTS_MAX
const acctVenue = (id) => String(id).replace(/__a[0-9]{1,3}$/, "");
/* 這個帳戶在回報 venues 裡還有沒有金鑰。台灣四家期貨商一台只有一個帳戶、鍵名固定,加開的(capital__a2)在 venues 裡是交易所名;
   其他家照帳戶代號找,同一家別的帳戶不算(= trade.js trAcctCred) */
const TW_FUTURES = new Set(["president", "capital", "sinopac", "fubon"]);
const acctCred = (v, id) => !!((v[id] && v[id].credentials) || (TW_FUTURES.has(acctVenue(id)) && v[acctVenue(id)] && v[acctVenue(id)].credentials));
// 台灣券商存金鑰那一步:多帳戶換金鑰多一個 account(它自己的帳戶 id),〔新增帳戶〕進來的是 "new"(只有 ADD_BROKERS 那幾家);其餘形狀照舊兩個鍵
const ADD_BROKERS = new Set(["fubon", "sinopac"]);   // = renderer/trade.js CX_ADD_TW
const ownAcctOk = (a, keys, bind, venue) => keys.length === 2 || (bind && keys.length === 3 && a.account === "new" && ADD_BROKERS.has(venue)) || (bind && keys.length === 3 && ACCT_ID_RE.test(String(a.account)) && acctVenue(a.account) === venue);
/* 這台有好幾個交易所帳戶時,這家台灣券商自己的帳戶 id(runtime 沒帶就回 UPDATE_APP);一個帳戶 = null,照原本的形狀送。
   判準 = trade.js trMulti。只存過逐帳戶金額、沒有帳戶清單的機器:那家就是原本那個帳戶,id 是券商名 */
function brokerAccount(r, venue) {
  const list = r && Array.isArray(r.trade_accounts) ? r.trade_accounts : [], al = r && r.config && r.config.allocations;
  const own = list.find((x) => x && x.bound !== false && ACCT_ID_RE.test(String(x.id)) && acctVenue(x.id) === venue);
  if (own) return own.id;
  const v = r && r.venues && r.venues[venue];
  return !list.length && al && typeof al === "object" && Object.keys(al).length && v && v.credentials ? venue : null;
}
// 名稱要已經是清過的樣子(= api clean_name(name) === name):1–20 個字、沒有控制／格式／代理／私用／分隔字元、沒有連續空白、頭尾不空白
const acctNameOk = (n) => typeof n === "string" && n.length > 0 && Array.from(n).length <= 20 && n === n.trim() && !/\s{2}|[^\S ]/.test(n)
  && !/[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Zl}\p{Zp}]/u.test(n);
const sameKeys = (o, set) => { const a = Object.keys(o), b = Object.keys(set); return a.length === b.length && a.every((k) => Object.prototype.hasOwnProperty.call(set, k)); };
const NAME_RE = /^[A-Za-z0-9_\-.]{1,128}$/;
const CONTRACT_NAME_RE = /^[A-Za-z0-9_-]{1,64}$/, CONTRACT_ROOTS = ["TXF", "MXF", "TMF"];
const PREFS_RULES_CEILING = 100, PREFS_RULE_CHARS_CEILING = 1000;
const PREFS_FILE_CHARS_MAX = 16000;   // = agentrules.READ_PY 的讀取上限;超過就讀不回來,設定頁變 readFail、連刪都刪不了
const PREFS_LINE_BREAK = /[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]/;
const REPLY_LANGS = ["zh", "cn", "en", "es", "pt", "vi", "ja"], REPLY_LANG_CUSTOM_MAX = 40;   // = runtime strategy_reporter
function execSpecOk(s) {
  if (!s || typeof s !== "object" || Array.isArray(s)) return false;
  const k = Object.keys(s);
  if (s.type === "market" || s.type === "chase") return k.length === 1;
  if (s.type === "twap") return k.length === 2 && Number.isInteger(s.duration_min) && s.duration_min >= 1 && s.duration_min <= 1440;
  return false;   // custom 只能由 agent 在機器上設;渲染端從不送,收了等於讓被攻破的渲染端切到某個自訂執行器
}
function argsOk(cmd, a, trusted) {
  if (!a || typeof a !== "object" || Array.isArray(a)) return false;
  const keys = Object.keys(a);
  if (cmd === "credentials") {
    const env = a.env;
    if (!(env && typeof env === "object" && !Array.isArray(env) && Object.keys(env).length > 0)) return false;
    // trusted 的那包必須剛好是某一家的一整組:只送一半會在 .env 留下半把金鑰
    const allow = trusted === true ? TRUSTED_SETS.find((s) => sameKeys(env, s)) : CRED_KEYS;
    if (!(!!allow && Object.keys(env).every((k) => Object.prototype.hasOwnProperty.call(allow, k) && typeof env[k] === "string" && allow[k].test(env[k])))) return false;
    if (keys.length === 1) return true;
    /* 多帳戶(spec desktop-multi-account §4.3,形狀 = api agent_command._account_args_error):新增帳戶與換加開帳戶的金鑰只走主行程(trusted)。
       venue 必帶、要是 env 那一組的交易所;"new" 才收 name／kind;換金鑰的 account 要是那一家的帳戶 id */
    if (trusted !== true || !keys.every((k) => ["env", "venue", "account", "name", "kind"].indexOf(k) >= 0) || keys.indexOf("account") < 0) return false;
    const venue = a.venue, isNew = a.account === "new", setVenue = Object.keys(env)[0].split("_")[0].toLowerCase();
    if (typeof venue !== "string" || venue !== setVenue || !(isNew || (ACCT_ID_RE.test(String(a.account)) && acctVenue(a.account) === venue))) return false;
    if (!isNew && (a.name !== undefined || a.kind !== undefined)) return false;
    return (a.name === undefined || acctNameOk(a.name)) && (a.kind === undefined || ACCT_KINDS.indexOf(a.kind) >= 0);
  }
  if (cmd === "hyperliquid_local") return trusted === true && require("./hyperliquid_local").argsOk(a);
  if (cmd === "account_rename") return keys.length === 2 && ACCT_ID_RE.test(String(a.account)) && acctNameOk(a.name);
  // 照帳戶解除(多帳戶):account 取代 env,兩者互斥;其餘鍵同單帳戶那條
  if ((cmd === "credentials_remove" || cmd === "close_then_unbind") && keys.indexOf("account") >= 0)
    return ACCT_ID_RE.test(String(a.account)) && keys.every((k) => k === "account" || (k === "clear_book" && a.clear_book === true) || (cmd === "close_then_unbind" && (k === "request_id" || (k === "close_state" && a.close_state === true))))
      && (a.request_id === undefined || (typeof a.request_id === "string" && ID_RE.test(a.request_id)));
  // 解除綁定只准拿掉這一版認得的憑證 key(handler 自己也永遠不刪 blave_*)
  // clear_book:只收 true(畫面說了解除後帳本清掉才帶,runtime _cmd_credentials_remove)
  if (cmd === "credentials_remove") return keys.every((k) => k === "env" || (k === "clear_book" && a.clear_book === true)) && Array.isArray(a.env) && a.env.length > 0 && a.env.length <= 16
    && a.env.every((n) => typeof n === "string" && REMOVABLE.has(n.toUpperCase()));
  // 平倉後解除:同一份名字,多一個選填的 request_id(機器端靠它認重送)、close_state: true(畫面認得 nothing_to_close／key_rejected)
  if (cmd === "close_then_unbind") return keys.every((k) => k === "env" || k === "request_id" || (k === "clear_book" && a.clear_book === true) || (k === "close_state" && a.close_state === true)) && Array.isArray(a.env) && a.env.length > 0 && a.env.length <= 16
    && a.env.every((n) => typeof n === "string" && REMOVABLE.has(n.toUpperCase())) && (a.request_id === undefined || (typeof a.request_id === "string" && ID_RE.test(a.request_id)));
  // 多帳戶存金額:只帶 allocations {策略: {帳戶 id: 金額}}(機器自己推 amounts／exchanges;= api _allocations_error,金額上限照這一層的 1e9)
  // wait_account(選填):這個帳戶這次加上去的金額等新訊號才進場,要在 allocations 裡有格子。畫面看回報的 can_wait_account 才帶
  if (cmd === "amounts" && keys.indexOf("allocations") >= 0) {
    const al = a.allocations;
    const w = a.wait_account;
    if (!keys.every((k) => k === "allocations" || k === "wait_account")) return false;
    if (w !== undefined && !(typeof w === "string" && ACCT_ID_RE.test(w) && !!al && typeof al === "object"
      && Object.values(al).some((r) => !!r && typeof r === "object" && Object.prototype.hasOwnProperty.call(r, w)))) return false;
    return !!al && typeof al === "object" && !Array.isArray(al) && Object.keys(al).length >= 1 && Object.keys(al).length <= 200
      && Object.keys(al).every((n) => CONTRACT_NAME_RE.test(n) && al[n] && typeof al[n] === "object" && !Array.isArray(al[n]) && Object.keys(al[n]).length <= ACCT_MAX_PER
        && Object.keys(al[n]).every((id) => ACCT_ID_RE.test(id) && typeof al[n][id] === "number" && isFinite(al[n][id]) && al[n][id] >= 0 && al[n][id] <= 1e9));
  }
  if (cmd === "amounts") {
    const m = a.amounts, c = a.contracts;
    // if_idle:只收 true(配置頁連接後自動儲存才帶,runtime _cmd_amounts 對帳器活著就回 RECONCILER_ALIVE、什麼都不寫;spec connect-autosave R1)
    if (!keys.every((k) => k === "amounts" || k === "contracts" || (k === "if_idle" && a.if_idle === true) || k === "lots_ok")) return false;
    // lots_ok:LOTS_REFILL 之後用戶在口數格重打過同一個數字的策略(runtime _refilled_lots),要是這次存的
    if (a.lots_ok !== undefined && !(Array.isArray(a.lots_ok) && a.lots_ok.length >= 1 && a.lots_ok.length <= 200 && !!m && a.lots_ok.every((n) => typeof n === "string" && Object.prototype.hasOwnProperty.call(m, n)))) return false;
    if (!(m && typeof m === "object" && !Array.isArray(m) && Object.keys(m).length <= 200
      && Object.keys(m).every((k) => NAME_RE.test(k) && typeof m[k] === "number" && isFinite(m[k]) && m[k] >= 0 && m[k] <= 1e9))) return false;
    // 台指期換執行合約(契約 txf-contract-switch §1):選填、整份送;沒帶 = 機器保留已存的。名字規則 = api agent_command,
    // 值只收三個家族代號原字(不收 TXFR1、小寫)。策略的 SYMBOL 是不是台指期家族這裡不知道,由機器端判
    return c === undefined || (!!c && typeof c === "object" && !Array.isArray(c) && Object.keys(c).length <= 200
      && Object.keys(c).every((k) => CONTRACT_NAME_RE.test(k) && Object.prototype.hasOwnProperty.call(m, k) && CONTRACT_ROOTS.indexOf(c[k]) >= 0));
  }
  /* 下單方式(整個組合一種;= runtime _cmd_execution):execution_default 必帶;execution 是給舊 runtime 的展開 map(選填,
     值必須跟 execution_default 一樣——兩份講不同的話,新舊 runtime 會照不同的那份下單)。custom 拒收(見 execSpecOk) */
  if (cmd === "execution") {
    if (!keys.every((k) => k === "execution_default" || k === "execution") || !execSpecOk(a.execution_default)) return false;
    const m = a.execution;
    return m === undefined || (!!m && typeof m === "object" && !Array.isArray(m) && Object.keys(m).length <= 200
      && Object.keys(m).every((k) => CONTRACT_NAME_RE.test(k) && JSON.stringify(m[k]) === JSON.stringify(a.execution_default)));
  }
  // accounts(多帳戶):只啟動這幾個帳戶,1–ACCT_MAX_PER 個、不重複(= api _id_list_error)。alone:整台停著也只起這一個,其他帳戶留著停(剛好一個帳戶)
  if (cmd === "resume" || cmd === "resume_wait") return keys.every((k) => k === "strategies" || k === "accounts" || k === "alone") && (a.strategies === undefined
    || (Array.isArray(a.strategies) && a.strategies.length > 0 && a.strategies.length <= 200 && a.strategies.every((n) => typeof n === "string" && NAME_RE.test(n))))
    && (a.accounts === undefined || (Array.isArray(a.accounts) && a.accounts.length >= 1 && a.accounts.length <= ACCT_MAX_PER && new Set(a.accounts).size === a.accounts.length
      && a.accounts.every((x) => typeof x === "string" && ACCT_ID_RE.test(x)))) && (a.alone === undefined || (a.alone === true && a.strategies === undefined && Array.isArray(a.accounts) && a.accounts.length === 1));
  // 換金鑰後「還是同一個帳戶嗎」的回答:剛好 venue(或多帳戶的 account)+ same 兩個欄位,不帶任何祕密(同機器端 _cmd_book_account_confirm 的規則)
  if (cmd === "book_account_confirm") return keys.length === 2 && typeof a.same === "boolean"
    && ((typeof a.venue === "string" && /^[a-z0-9]{2,20}$/.test(a.venue)) || (typeof a.account === "string" && ACCT_ID_RE.test(a.account)));
  if (cmd === "halt") return keys.every((k) => k === "reason" || k === "account") && (a.reason === undefined || (typeof a.reason === "string" && a.reason.length <= 200))
    && (a.account === undefined || (typeof a.account === "string" && ACCT_ID_RE.test(a.account)));
  if (cmd === "close_all") return keys.length === 0 || (keys.length === 1 && typeof a.account === "string" && ACCT_ID_RE.test(a.account));   // 只平這個帳戶
  if (cmd === "restart_reconciler") return keys.length === 0 || (keys.length === 1 && typeof a.account === "string" && ACCT_ID_RE.test(a.account));   // 只起這個帳戶那一支(runtime _restart_reconciler)
  // 整份覆寫 state/preferences.md。上限是傳輸天花板(= api agent_command.PREFS_RULES_CEILING / _CHARS_CEILING),
  // 不是介面的 10 × 150:agent 自己寫超過之後,送出「刪掉一條」的那份陣列也要過得了這道。
  // 擋的斷行字元 = Python splitlines 會切開的那組:讀出來的規則裡不可能有,寫進去卻會在機器上多出一行
  if (cmd === "preferences_set") return keys.length === 1 && Array.isArray(a.rules) && a.rules.length <= PREFS_RULES_CEILING
    && a.rules.every((r) => typeof r === "string" && !PREFS_LINE_BREAK.test(r) && Array.from(r.trim()).length >= 1 && Array.from(r.trim()).length <= PREFS_RULE_CHARS_CEILING)
    && a.rules.reduce((n, r) => n + Array.from(r).length + 3, 0) <= PREFS_FILE_CHARS_MAX;   // 落檔一條 = "- " + 規則 + "\n";用沒 strip 的長度,只會估多
  // 同 api agent_command._reply_lang_args_error:lang 是 "" 或七碼之一;custom 非空時 lang 必須是 "";兩個都空 = 清掉(自動)。
  // 不收 if_unset(那是網頁舊版自動帶入才送的)
  if (cmd === "reply_lang_set") {
    if (!keys.every((k) => k === "lang" || k === "custom") || typeof a.lang !== "string" || (a.lang && REPLY_LANGS.indexOf(a.lang) < 0)) return false;
    if (a.custom === undefined || a.custom === "") return true;
    const n = typeof a.custom === "string" ? Array.from(a.custom.trim()).length : 0;
    return !a.lang && n >= 1 && n <= REPLY_LANG_CUSTOM_MAX && !/[\r\n<>]/.test(a.custom);
  }
  /* 策略版本就地還原:剛好 name + n。名字規則比 NAME_RE 窄(不收「.」)= runtime _cmd_version_restore 與 api 的版本端點;
     版號同 main.js versionN。有金額的策略由機器端的 restore() 在動檔前拒絕,這一層只擋形狀 */
  if (cmd === "version_restore") return keys.length === 2 && typeof a.name === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(a.name)
    && Number.isInteger(a.n) && a.n > 0 && a.n <= 1000000;
  /* 策略改名(renderer/stratrename.js):剛好 name + display_name。名字規則同 version_restore(= runtime _cmd_rename_strategy);
     display_name 這一層只擋形狀,名稱規則(1–60 字、不收的字、包在 [ ] 裡、同名)由機器端 lib.strategy.rename 判 */
  if (cmd === "rename_strategy") return keys.length === 2 && typeof a.name === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(a.name)
    && typeof a.display_name === "string" && a.display_name.length <= 400;
  // 更新績效(renderer/perf.js):names,1–50 支、不重複,名字規則同 version_restore;成交測試那顆多帶 exec_test,只能是 true、只配一支;
  // 選擇策略的〔再跑一次〕多帶 retry,只能是 true、只配一支、不跟 exec_test 一起(= runtime _stats_refresh_args、api _stats_refresh_args_error)
  if (cmd === "stats_refresh") return keys.every((k) => k === "names" || k === "exec_test" || k === "retry") && Array.isArray(a.names) && a.names.length >= 1 && a.names.length <= 50
    && a.names.every((n) => typeof n === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(n)) && new Set(a.names).size === a.names.length
    && (a.exec_test === undefined || (a.exec_test === true && a.names.length === 1))
    && (a.retry === undefined || (a.retry === true && a.names.length === 1 && a.exec_test === undefined)) && keys.indexOf("names") >= 0;
  // 開框先算訊號(renderer/trade.js trSigAsk):剛好 names,1–20 支、不重複(= runtime _signal_preview_args、api _signal_preview_args_error)
  if (cmd === "signal_preview") return keys.length === 1 && Array.isArray(a.names) && a.names.length >= 1 && a.names.length <= 20
    && a.names.every((n) => typeof n === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(n)) && new Set(a.names).size === a.names.length;
  // 拉回:= runtime strategy_transfer.import_args 的暫存形狀;檔的內容由 daemon 讀暫存時再驗一次
  if (cmd === "strategy_import") {
    const T = require("./transfer");
    return keys.every((k) => k === "name" || k === "to" || k === "stage" || k === "files") && T.NAME_RE.test(String(a.name))
      && (a.to === undefined || T.NAME_RE.test(String(a.to))) && /^[0-9a-f]{32}$/.test(String(a.stage))
      && Array.isArray(a.files) && a.files.length >= 1 && a.files.length <= T.MAX_FILES
      && a.files.every((x) => x && typeof x === "object" && Object.keys(x).length === 2 && T.FILE_RE.test(String(x.f)) && /^[0-9a-f]{64}$/.test(String(x.sha256)));
  }
  // 密文只驗形狀(base64、長度);內容由 daemon 解開後再驗
  if (cmd === "president_local") {
    if (PRESIDENT_OPS.indexOf(a.op) < 0) return false;
    const sealedOk = (v) => typeof v === "string" && v.length > 0 && v.length <= 8192 && /^[A-Za-z0-9+/]+={0,2}$/.test(v);
    if (a.op === "cert" || a.op === "secrets") return ownAcctOk(a, keys, a.op === "cert", "president") && sealedOk(a.sealed);
    // 會登入的四步(president_local.js LOGIN_OPS = runtime _LOGIN_OPS)必帶 expect:封好的存檔帳密,daemon 比對手上那組
    if (["probe", "test_order", "start", "host"].indexOf(a.op) >= 0 && !sealedOk(a.expect)) return false;
    // 主機只收兩種形狀;網址是不是統一那兩台由 runtime normalize_host 決定
    if (a.op === "host") return keys.length === 3 && ((a.env === "test" || a.env === "live") || (typeof a.url === "string" && a.url.length > 0 && a.url.length <= 200 && !/[\r\n]/.test(a.url)));
    if (a.op === "probe" || a.op === "test_order" || a.op === "start") return keys.length === 2;
    return keys.length === 1;
  }
  if (cmd === "capital_local") {
    if (CAPITAL_OPS.indexOf(a.op) < 0) return false;
    if (a.op === "bind" || a.op === "secrets") return ownAcctOk(a, keys, a.op === "bind", "capital") && typeof a.sealed === "string" && a.sealed.length > 0 && a.sealed.length <= 8192 && /^[A-Za-z0-9+/]+={0,2}$/.test(a.sealed);
    if (a.op === "probe") return keys.every((k) => k === "op" || k === "after_unlock") && (a.after_unlock === undefined || a.after_unlock === true);
    return keys.length === 1;
  }
  if (cmd === "touchance_local") return keys.length === 1 && TOUCHANCE_OPS.indexOf(a.op) >= 0;
  if (cmd === "sinopac_local") {
    if (SINOPAC_OPS.indexOf(a.op) < 0) return false;
    if (a.op === "bind" || a.op === "secrets") return ownAcctOk(a, keys, a.op === "bind", "sinopac") && typeof a.sealed === "string" && a.sealed.length > 0 && a.sealed.length <= 8192 && /^[A-Za-z0-9+/]+={0,2}$/.test(a.sealed);
    // 會登入的三步必帶 expect(存著的那組封好),daemon 比對手上那組(sinopac_local.js LOGIN_OPS)
    if (SINOPAC_LOGIN_OPS.indexOf(a.op) >= 0) return keys.length === 2 && typeof a.expect === "string" && a.expect.length > 0 && a.expect.length <= 8192 && /^[A-Za-z0-9+/]+={0,2}$/.test(a.expect);
    return keys.length === 1;
  }
  if (cmd === "fubon_local") {
    if (FUBON_OPS.indexOf(a.op) < 0) return false;
    const blob = a.op === "bind" || a.op === "secrets" ? "sealed" : FUBON_LOGIN_OPS.indexOf(a.op) >= 0 ? "expect" : null;   // 會登入的必帶 expect,同永豐
    if (!blob) return keys.length === 1;
    return ownAcctOk(a, keys, a.op === "bind", "fubon") && typeof a[blob] === "string" && a[blob].length > 0 && a[blob].length <= 8192 && /^[A-Za-z0-9+/]+={0,2}$/.test(a[blob]);
  }
  /* 優化與移動窗格回測:剛好 members / allocator / params(= runtime _validate_manage_args 的形狀;語意由 handler 再驗)。
     成員 1–64 支、不重複、名字不帶路徑字元;allocator 是 null(舊腳本的內建)或目錄名;params ≤ 32 個、值只收有限數字 / 布林 / ≤200 字 */
  if (cmd === "manage_optimize" || cmd === "manage_backtest") {
    if (!(keys.length === 3 && ["members", "allocator", "params"].every((k) => keys.indexOf(k) >= 0))) return false;
    const m = a.members, p = a.params;
    if (!(Array.isArray(m) && m.length >= 1 && m.length <= 64 && new Set(m).size === m.length
      && m.every((n) => typeof n === "string" && n.length >= 1 && n.length <= 64 && !/^\./.test(n) && n.indexOf("..") < 0 && !/[/\\,\s\x00-\x1f]/.test(n)))) return false;
    if (!(a.allocator === null || (typeof a.allocator === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(a.allocator)))) return false;
    return !!p && typeof p === "object" && !Array.isArray(p) && Object.keys(p).length <= 32 && Object.keys(p).every((k) => k.length >= 1 && k.length <= 64
      && (typeof p[k] === "boolean" || (typeof p[k] === "number" && isFinite(p[k])) || (typeof p[k] === "string" && p[k].length <= 200)));
  }
  return keys.length === 0;   // retest_accounts / manage_cancel:不收參數
}
function createDaemonHost({ python, script, base, workspace, env, extraEnv = {}, log = () => {}, spawnFn = spawn, lockRetryMs = LOCK_RETRY_MS, lockSettleMs = LOCK_SETTLE_MS,
  updateGate = () => null, onAct = () => {}, onCloseRefused = () => {}, platform = process.platform, stopKillMs = STOP_KILL_MS, stopGiveUpMs = STOP_GIVE_UP_MS }) {
  const stateDir = path.join(workspace, "state");
  const inDir = path.join(stateDir, "local_cmd", "in"), ackDir = path.join(stateDir, "local_cmd", "ack");
  const statusFile = path.join(stateDir, "local_status.json");
  let child = null, secret = null, stopping = false, lastExit = null, restarts = 0;
  let lockTries = 0, lockTimer = null, lockNextAt = 0, startedAt = 0, lastCmd = null;

  function start() {
    if (child) return true;
    if (lockTimer) { clearTimeout(lockTimer); lockTimer = null; }   // 等鎖期間有人又叫了 start():舊的那個 timer 不清,stop() 之後它還會再冒一支出來
    stopping = false;
    secret = crypto.randomBytes(32).toString("hex");
    fs.mkdirSync(inDir, { recursive: true }); fs.mkdirSync(ackDir, { recursive: true });
    startedAt = Date.now();
    // Windows:venv 的 python.exe 是 venvlauncher,真的直譯器是它的子行程——工作管理員看到兩支 local_daemon.py 是一支 daemon,不是兩支
    let c;
    try {
      c = spawnFn(python, [script, "--secret-stdin"], {
        cwd: workspace, stdio: ["pipe", "ignore", "pipe"], windowsHide: true,
        // BLAVE_AGENT_LOCAL 是 daemon 的啟動閘門,必須由這裡帶;其餘是呼叫端給的最小環境(不含任何 Blave 憑證)
        env: { ...env, ...extraEnv, BLAVE_AGENT_LOCAL: "1", BLAVE_AGENT_BASE: base, BLAVE_AGENT_WORKSPACE: workspace },
      });
    } catch (err) {   // EPERM 這類是同步 throw:start() 會從計時器重入,不接就是主行程未捕捉例外
      lastExit = { code: null, sig: null, at: Date.now(), error: String((err && err.code) || err) };
      log(`local daemon failed to start: ${lastExit.error}`);
      secret = null;
      return false;
    }
    child = c;
    if (!eqTimer) { eqTimer = setInterval(eqTick, 60000); if (eqTimer.unref) eqTimer.unref(); }
    const first = setTimeout(eqTick, 20000); if (first.unref) first.unref();   // 開 app 後的第一筆,不必等到下一分鐘
    // spawn 失敗(venv 的 python 被搬走、沒有執行權限)走 error 不走 exit:不接就是主行程的未捕捉例外,
    // 而且 child 永遠不清 → isRunning() 恆真、before-quit 的 stop() 等不到 exit、app 關不掉(稽核 B1)
    c.on("error", (err) => {
      lastExit = { code: null, sig: null, at: Date.now(), error: String((err && err.code) || err) };
      log(`local daemon failed to start: ${lastExit.error}`);
      if (child === c) { child = null; secret = null; }
    });
    c.stdin.on("error", () => {});               // daemon 先死時寫 stdin 會 EPIPE;不要讓它變成未捕捉例外
    c.stdin.write(secret + "\n");                // 只寫這一行;之後不 end()——EOF 是「app 沒了」的訊號
    let tail = "";
    c.stderr.on("data", (d) => { tail = (tail + d).slice(-2000); });
    c.on("exit", (code, sig) => {
      lastExit = { code, sig, at: Date.now(), tail };
      log(`local daemon exited code=${code} sig=${sig}`);
      if (child === c) { child = null; secret = null; }
      // 自己死掉(不是我們叫它收工)→ 退避重啟,最多 5 次;重啟只是把 daemon 帶回來,**對帳器不會自己啟動**
      // (daemon 的規矩),用戶要再按一次「啟動下單」。exit 2 = 環境不對:重啟也沒用,不試。
      if (!stopping && code === 3 && lockTries < lockRetryMs.length) {
        const wait = lockRetryMs[lockTries++]; lockNextAt = Date.now() + wait;
        log(`workspace lock is held by another daemon — retry ${lockTries}/${lockRetryMs.length} in ${wait}ms`);
        lockTimer = setTimeout(() => { lockTimer = null; if (!child && !stopping) start(); }, wait); if (lockTimer.unref) lockTimer.unref();
      } else if (!stopping && code !== 2 && code !== 3 && restarts < 5) {
        const wait = Math.min(30000, 2000 * 2 ** restarts); restarts++;
        const tm = setTimeout(() => { if (!child && !stopping) start(); }, wait); if (tm.unref) tm.unref();
      }
    });
    const okTimer = setTimeout(() => { if (child === c) restarts = lockTries = 0; }, 120000); if (okTimer.unref) okTimer.unref();   // 穩定跑兩分鐘就歸零
    return true;
  }

  /* 收工:關 stdin(EOF)+ SIGTERM,兩條都會走到 daemon 的收工路徑(對帳器先撤自己的掛單)。
     設計 §5 的時間預算:對帳器 ≤3 秒、daemon 等它 5 秒、再補 SIGKILL 3 秒 → 這裡等 9 秒才強殺。
     win32:Node 的 kill() 不分訊號名,一律 TerminateProcess——沒有 handler、沒有撤單;所以只送 EOF,
     等同一個 9 秒預算,逾時才 kill()(那時 daemon 早該走完 EOF 那條)。darwin 的順序一字不變。 */
  function stop() {
    if (lockTimer) { clearTimeout(lockTimer); lockTimer = null; }
    const c = child; if (!c) return Promise.resolve();
    stopping = true;
    return new Promise((resolve) => {
      const kill = setTimeout(() => { try { c.kill("SIGKILL"); } catch (_) {} }, stopKillMs);
      // 不管怎樣 11 秒內一定放行:結束 app 不能卡在一支收不掉的子行程上
      const giveUp = setTimeout(() => { if (child === c) { child = null; secret = null; } resolve(); }, stopGiveUpMs);
      const done = () => { clearTimeout(kill); clearTimeout(giveUp); resolve(); };
      c.once("exit", done); c.once("error", done);
      try { c.stdin.end(); } catch (_) {}
      if (platform !== "win32") { try { c.kill("SIGTERM"); } catch (_) {} }
    });
  }

  function writeCommand(cmd, args, signed) {
    const id = crypto.randomBytes(12).toString("hex");
    const body = JSON.stringify({ id, cmd, args: args || {}, ts: Date.now() / 1000 });
    const mac = signed ? crypto.createHmac("sha256", secret).update(Buffer.from(body, "utf8")).digest("hex") : "";
    const payload = JSON.stringify({ body, mac });
    if (Buffer.byteLength(payload) > MAX_BYTES) throw new Error("TOO_LARGE");
    const tmp = path.join(inDir, id + ".json.tmp");
    fs.writeFileSync(tmp, payload, { mode: 0o600 });
    fs.renameSync(tmp, path.join(inDir, id + ".json"));
    return id;
  }
  function withdraw(id) { try { fs.unlinkSync(path.join(inDir, id + ".json")); return true; } catch (_) { return false; } }
  function readAck(id) {
    if (!ID_RE.test(id)) return null;
    try { return JSON.parse(fs.readFileSync(path.join(ackDir, id + ".json"), "utf8")); } catch (_) { return null; }
  }
  // 送出過幾次會停住這個啟動的暫停:整台的,加上它點名的帳戶(整台啟動不解用戶按的單一帳戶暫停,不算)
  const pauses = {};
  function stopSeq(args) { return [""].concat((args && Array.isArray(args.accounts) && args.accounts) || []).reduce((n, k) => n + (pauses[k] || 0), 0); }
  /* 為了更新要重開時擋在這裡(畫面、選單列、手機、規則、綁金鑰、匯入策略都走這一個口;spec win-update-after-shutdown A5-3)。
     updateGate():null = 照常 | "hold" = 正要換版、還沒交給安裝程式:只收平倉 | "shut" = 已經交出去或正在收工:平倉也不收。
     暫停不進來,任何時候都放行。收下的啟動、平倉叫 onAct(cmd, args):main.js 靠它取消這次換版;它回一支函式的話,指令送到了才叫(確定沒送到的不叫)。平倉沒收叫 onCloseRefused(cmd, args):重開後補講。open = 還沒回覆的指令數(暫停不算) */
  const NOT_SENT = ["DAEMON_DOWN", "SUPERSEDED", "TOO_LARGE", "WRITE_FAILED", "TIMEOUT"];   // deliver() 確定機器沒收到的那幾種
  let open = 0;
  async function send(cmd, args, opts = {}) {
    const trusted = opts.trusted === true;
    if (!UI_COMMANDS.has(cmd) && !(trusted && MAIN_ONLY_COMMANDS.has(cmd))) return { ok: false, error: "NOT_ALLOWED" };
    if (!argsOk(cmd, args || {}, trusted)) return { ok: false, error: "BAD_ARGS" };
    if (cmd === "halt") return deliver(cmd, args, opts);
    const gate = updateGate();
    if (gate && !(gate === "hold" && CLOSE_CMDS.has(cmd))) { if (CLOSE_CMDS.has(cmd)) onCloseRefused(cmd, args); return { ok: false, error: "APP_UPDATING" }; }
    const sent = CLOSE_CMDS.has(cmd) || LAUNCH_CMDS.has(cmd) ? onAct(cmd, args) : null;
    open++;
    try {
      const r = await deliver(cmd, args, opts);
      if ((r.ok || r.error === "UNKNOWN_RESULT") && LAUNCH_CMDS.has(cmd)) launchAt = Date.now();   // 被收走但沒回覆的也可能正在起來
      if (typeof sent === "function" && NOT_SENT.indexOf(r.error) < 0) sent();
      return r;
    } finally { open--; }
  }
  /* 啟動回了 ok、狀態檔還沒反映的那一段也算沒做完。反映了 = 監督者說在跑(或要它跑)而且沒掛著暫停,之後由「在下單」那道擋;
     沒真的起來的(先問帳戶、起來就停)等到狀態檔的心跳比回覆晚 LAUNCH_SEEN_MS 才放。常駐程式不在 = 沒有東西會起來 */
  let launchAt = 0;
  function launchPending(st) {
    if (!launchAt) return false;
    const r = st.report, d = (r && !r.error && r.daemon) || {}, up = [d.reconciler].concat(Object.values(d.reconcilers || {})).some((x) => x && (x.running || x.wanted));
    if (!child || (up && !(r.halt && r.halt.halted)) || Number(d.heartbeat_at || 0) * 1000 >= launchAt + LAUNCH_SEEN_MS || Date.now() >= launchAt + LAUNCH_MAX_MS) launchAt = 0;
    return launchAt > 0;
  }
  const pending = () => open > 0 || launchPending(status());
  /* 送一個指令並等 ack。stops = 開始送之前的 stopSeq:之後又按了暫停就不送(SUPERSEDED)。回 {ok, result} / {ok:false, error};daemon 沒在跑、逾時也走 error。
     `halt` 在 daemon 沒跑(或 secret 不在)時照送不簽——它是安全方向,daemon 起來就會吃到。 */
  async function deliver(cmd, args, { timeoutMs = CMD_TIMEOUT_MS[cmd] || 20000, by = null, stops = null } = {}) {
    const live = !!(child && secret);
    if (!live && cmd !== "halt") return { ok: false, error: "DAEMON_DOWN" };
    if (stops !== null && stopSeq(args) !== stops) return { ok: false, error: "SUPERSEDED" };
    /* 解除帳戶成功:那個帳戶的曲線重新起算,別的帳戶不動(eqUnbound)。還剩哪些帳戶要在送出之前先看一次(status() 記進 eqBound)。
       平倉後解除:機器平完才自己刪金鑰——曲線的 reset 與時間軸的「解除」等回報裡那一家真的不見了才記(status()) */
    const unbinds = cmd === "credentials_remove" || cmd === "close_then_unbind";
    if (unbinds) status();
    const unbound = () => {
      if (cmd === "close_then_unbind") (args.account ? [args.account] : unbindVenues(args.env)).forEach((id) => ubWaiting.set(id, args.account));
      else eqUnbound(args.account);
    };
    let id;
    try { fs.mkdirSync(inDir, { recursive: true }); id = writeCommand(cmd, args, live); }
    catch (e) { return { ok: false, error: e.message === "TOO_LARGE" ? "TOO_LARGE" : "WRITE_FAILED" }; }
    // trade_stopped 分用戶三類用(telemetry.js stopWhy):只記指令名與時間,不記參數(credentials 帶金鑰)
    if (STOP_CMDS.has(cmd)) lastCmd = { cmd, at: Date.now() };
    if (PAUSE_CMDS.has(cmd)) { const k = (args && args.account) || ""; pauses[k] = (pauses[k] || 0) + 1; }
    if (!live) return { ok: true, result: { queued: true } };
    const closes = CLOSE_CMDS.has(cmd);
    if (closes) closeSent.set(id, Date.now());
    const until = Date.now() + timeoutMs;
    while (Date.now() < until) {
      const a = readAck(id);
      if (a && a.ok && unbinds) unbound();
      if (a && closes) closeAcked(id, a);
      if (a && a.ok && (cmd === "credentials" || cmd === "retest_accounts")) setTimeout(eqTick, 12000);   // 連上後第一筆:等帳戶讀取器讀完
      if (a && a.ok) uiAccounts(cmd, args, a.result).forEach((id) => uiEvent(cmd, cmd === "close_all" ? { closing: closeAllStarted(a.result) } : cmd === "halt" && by === "phone" ? { by } : cmd === "credentials" && args.venue ? { venue: args.venue } : undefined, id));   // 加開帳戶、換它的金鑰:寫這次連的那一家,不是有記錄的那一家
      if (a) return a.ok ? { ok: true, result: a.result } : { ok: false, error: String(a.error || "FAILED") };
      if (!child) { const w = withdraw(id); if (closes) closeAcked(id, w ? { ok: false } : null); return { ok: false, error: w ? "DAEMON_DOWN" : "UNKNOWN_RESULT" }; }
      await new Promise((r) => setTimeout(r, 150));
    }
    // 指令檔還在 in/ 的話 120 秒內仍會被執行——逾時就是逾時,不能讓它在用戶以為「沒送到」之後才生效(稽核 S2)
    if (withdraw(id)) { if (closes) closeAcked(id, { ok: false }); return { ok: false, error: "TIMEOUT" }; }
    const late = readAck(id);
    if (closes) closeAcked(id, late);
    if (late && late.ok && unbinds) unbound();
    if (late) return late.ok ? { ok: true, result: late.result } : { ok: false, error: String(late.error || "FAILED") };
    return { ok: false, error: "UNKNOWN_RESULT" };   // daemon 已經收走、還沒回:可能已執行,畫面不能說「沒送到」
  }

  /* 狀態檔原樣交出去,外加宿主這一側知道的事。檔案是 daemon 原子寫的,讀到一半的情形不存在;
     讀不到 / 壞掉 → report:null,畫面照「還沒有狀態」處理,不猜。 */
  const ubWaiting = new Map();   // 帳戶代號(單帳戶是交易所名)→ 解除的帳戶(單帳戶的是 undefined)
  function ubSettle(report) {
    const v = report && report.venues;
    if (!ubWaiting.size || !v || typeof v !== "object" || report.venues_unread === true) return;   // venues_unread:這一輪讀不到 .env,venues 是空的,不代表解除了
    for (const [id, account] of [...ubWaiting]) {
      if (acctCred(v, id)) continue;
      ubWaiting.delete(id);
      eqUnbound(account);
      uiEvent("credentials_remove", null, account);
    }
  }
  /* 平倉指令:送出(或 ack 說在平)後 CLOSE_SENT_MS 內,狀態檔可能還沒有 flattening。一道一筆:後一道被拒不能清掉前一道。
     a = ack;null = 已被 daemon 收走、結果不明,當成可能在平 */
  const closeSent = new Map();
  function closeAcked(id, a) { if (!a || (a.ok && CLOSING_RE.test(String(a.result || "")))) closeSent.set(id, Date.now()); else closeSent.delete(id); }
  function closingNow() { for (const [id, at] of closeSent) if (Date.now() - at >= CLOSE_SENT_MS) closeSent.delete(id); return closeSent.size > 0; }
  const heartbeatMs = (report) => { const hb = report && report.daemon && Number(report.daemon.heartbeat_at); return hb ? (hb > 1e12 ? hb : hb * 1000) : 0; };
  function status() {
    let report = null;
    try { report = JSON.parse(fs.readFileSync(statusFile, "utf8")); } catch (_) { /* 還沒寫出來 */ }
    if (report && !report.error && report.venues_unread !== true && report.venues && typeof report.venues === "object") eqBound = { ids: eqIds(report), at: heartbeatMs(report) };
    ubSettle(report);
    const hbMs = heartbeatMs(report);
    const alive = !!child && !!hbMs && Date.now() - hbMs <= HEARTBEAT_DEAD_MS;
    // 在等鎖(nextAt = 下一次嘗試的時間)或重試剛起、還沒撐過 settle(nextAt:null)。重試用完 → null,畫面回到 lastExit.code === 3 的失敗狀態
    const lockRetry = lockTimer ? { attempt: lockTries, max: lockRetryMs.length, nextAt: lockNextAt }
      : (lockTries > 0 && child && Date.now() - startedAt < lockSettleMs ? { attempt: lockTries, max: lockRetryMs.length, nextAt: null } : null);
    // startedAt:這次起常駐程式前的 Date.now()(毫秒);trade_stopped 拿它認報告是不是這一場的
    return { running: !!child, alive, stopping, startedAt, lockRetry, lastExit: lastExit && { code: lastExit.code, at: lastExit.at, error: lastExit.error || null }, restarts, report, closing: closingNow() };
  }

  /* ── 權益歷史 ─────────────────────────────────────────────
     雲端的權益曲線來自平台每小時的快照;電腦版沒有平台那一層,由宿主在 app 開著時自己記:
     每個連著的帳戶每個整點一筆(外加連上之後的第一筆),寫進 state/equity_history.jsonl。只記讀成功的帳戶;
     app 關著的時段就是沒有點(畫面斷線不插值)。解除綁定寫一筆 reset,之後的曲線從新帳戶重新起算——
     模擬帳戶的 10,000 跟下一個帳戶的淨值不能連成一條線。reset 帶 venue = 只切那個帳戶,沒帶 = 全部切掉。 */
  const eqFile = path.join(stateDir, "equity_history.jsonl");
  let eqTimer = null;
  /* 畫面上的是哪一個帳戶:只看有沒有連著,不看這一輪讀不讀得到。接了多個帳戶時要是帳戶清單上的 id——
     固定鍵名的期貨商在 venues 裡是交易所名(capital),加開的那個帳戶是 capital__a2:名字對不上的不是帳戶,選了它就誰都沒記到。
     原本的帳戶都解除了、只剩後來加開的(venues 裡一個都對不上):記最早加開、還綁著的那一個。只當退路——照清單排會把原本的帳戶換掉。
     編號整台共用、不重複發(lib/accounts.next_seq),照它排,之後再加開也不會換人 */
  const acctList = (report) => (report && Array.isArray(report.trade_accounts) && report.trade_accounts.length ? report.trade_accounts : null);
  const acctSeq = (id) => Number((/__a([0-9]{1,3})$/.exec(id) || [])[1] || 0);
  function liveId(report) {
    const v = (report && report.venues) || {}, ta = acctList(report);
    const own = Object.keys(v).filter((k) => v[k] && v[k].credentials && v[k].account && (!ta || ta.some((x) => x && x.id === k))).sort()[0];
    return own || (ta || []).filter((x) => x && x.bound === true && acctSeq(String(x.id))).map((x) => x.id).sort((a, b) => acctSeq(a) - acctSeq(b))[0] || null;
  }
  // 要記的帳戶:清單上每一個連著的(暫停中的也是,帳上可能還有部位);沒有清單的只有 liveId 那一個
  function eqIds(report) {
    const v = (report && report.venues) || {}, own = (id) => !!(v[id] && v[id].credentials && v[id].account), ta = acctList(report);
    return ta ? ta.filter((x) => x && typeof x.id === "string" && (x.bound === true || own(x.id))).map((x) => x.id) : [liveId(report)].filter(Boolean);
  }
  function liveAccount(report, id = liveId(report)) {
    const a = (report && report.account && report.account.venues) || {}, e = id && a[id];
    // bound:這次綁定的身分。解除後再綁同一家(不論從畫面或從聊天)bound 會換,曲線就不會連成一條(稽核 S9)
    const bound = boundTs(id), tot = e && e.ok ? liveTotal(e) : null;
    return tot ? { venue: id, equity: tot.v, basis: tot.basis, partial: tot.partial, currency: e.currency || null, bound } : null;
  }
  /* 曲線記的是整個帳戶(各錢包加總,沒有才退回 equity),跟畫面 trLiveTotal 與平台 agent_equity_snapshot 同一條:
     equity 只是下單那個錢包,拿它畫曲線會跟上面的總權益對不起來。basis = 這個數字是哪一種:
     "wallets" 各錢包加總、"equity" 只有下單錢包(模擬帳戶、沒有錢包分佈的 lib、0.0.4 記的每一個點)。
     partial = lib 說這一輪錢包分佈讀失敗、accounts 只剩下單錢包:不記點、不算當日損益 */
  function liveTotal(e) {
    const a = e.accounts;
    if (a && typeof a === "object" && !Array.isArray(a)) {
      const vs = Object.keys(a).map((k) => a[k]);
      if (vs.length && vs.every((v) => typeof v === "number" && isFinite(v))) return { v: vs.reduce((s, v) => s + v, 0), basis: "wallets", partial: e.accounts_partial === true };
    }
    return typeof e.equity === "number" && isFinite(e.equity) ? { v: e.equity, basis: "equity", partial: false } : null;
  }
  const eqBasis = (r) => r.basis || "equity";   // 沒有 basis 的點 = 0.0.4 記的,那時只算下單錢包
  // <VENUE>_BOUND_TS 是綁定當下寫進 .env 的時間戳(不是秘密);只讀這一行,不碰其他 key
  function boundTs(id) {
    try {
      const m = fs.readFileSync(path.join(workspace, ".env"), "utf8").match(new RegExp("^" + String(id).toUpperCase().replace(/[^A-Z0-9]/g, "_") + "_BOUND_TS\\s*=\\s*(\\d{9,11})\\s*$", "mi"));
      return m ? Number(m[1]) : null;
    } catch (_) { return null; }
  }
  // 讀過的列留在記憶體(每分鐘要看、幾個帳戶一年好幾 MB),大小與修改時間對不上才重讀。null = 檔案在、這一下讀不到
  let eqMem = null;
  const eqStat = () => { const s = fs.statSync(eqFile); return { size: s.size, mtime: s.mtimeMs }; };
  const eqFresh = (s) => !!eqMem && eqMem.size === s.size && eqMem.mtime === s.mtime;
  function eqAppend(row) {
    const line = JSON.stringify(row) + "\n";
    try {
      let had = false; try { had = eqFresh(eqStat()); } catch (_) { /* 還沒有檔案 */ }
      wsfile.append(eqFile, line);
      const s = eqStat();   // 沒寫成、沒寫全、別人也在寫:大小對不上,下次重讀
      if (had && s.size === eqMem.size + Buffer.byteLength(line)) { eqMem.rows.push(JSON.parse(line)); eqMem.size = s.size; eqMem.mtime = s.mtime; } else eqMem = null;
    } catch (_) { eqMem = null; /* 記不到就少一個點 */ }
  }
  function eqReset(id) { eqAppend({ ts: Math.floor(Date.now() / 1000), reset: true, ...(id ? { venue: id } : {}) }); }
  const eqCuts = (r, id) => !!r.reset && (!r.venue || r.venue === id);
  /* 解除了一個帳戶。只接一個帳戶的(指令沒帶帳戶)、或一個帳戶都不剩:全部切掉——只接一個帳戶時直接改連別家不寫 reset,
     只切這一個會讓更早那一家的舊點跟之後連回來的別的帳戶接成一條。還有別的帳戶:只切它。
     剩哪些看最後一份讀得到的回報(eqBound),扣掉之後才解除、那一份還沒寫到的;從沒讀到過就只切它,切掉的不會自己回來 */
  let eqBound = null;
  const eqGone = new Map();   // 帳戶 → 解除的時間(毫秒)
  function eqUnbound(account) {
    if (account) eqGone.set(account, Date.now());
    const left = eqBound && eqBound.ids.filter((id) => id !== account && !(eqBound.at && eqGone.get(id) >= eqBound.at));
    eqReset(account && (!left || left.length) ? account : null);
  }
  /* 一個帳戶現在這一段的點:最後一次 reset 之後、account_since 跟現在相同的。account_since 是機器端給的「從什麼時候起是現在這個交易所帳戶」
     (runtime account_reader;沒換過是 null),同一個帳戶 id 換了交易所帳戶就會變,兩個帳戶才不會連成一條線。
     這一輪是 null 或沒帶:沿用這個帳戶最後一點的,不跳回換之前的那一段。舊的點沒有這一欄,當成 null */
  const eqSince = (r) => (r && Number.isInteger(r.account_since) && r.account_since > 0 ? r.account_since : null);
  function eqSegment(rows, id, report) {
    let from = 0;
    rows.forEach((r, i) => { if (eqCuts(r, id)) from = i + 1; });
    const own = rows.slice(from).filter((r) => !r.reset && r.venue === id && typeof r.equity === "number" && isFinite(r.equity));
    const a = (report && report.account && report.account.venues) || {}, since = eqSince(a[id]) || eqSince(own[own.length - 1]);
    return { since, pts: own.filter((r) => eqSince(r) === since) };
  }
  function eqTick() {
    const st = status(); if (!st.alive) return;
    eqIds(st.report).forEach((id) => eqNote(st.report, id));
  }
  function eqNote(report, id) {
    const acc = liveAccount(report, id); if (!acc || acc.partial) return;
    const rows = eqLoad(); if (!rows) return;
    // 剛解除、這份讀數還是解除之前讀的:記下去就是舊帳戶的錢接在新的一段前面
    const cut = rows.filter((r) => eqCuts(r, id)).pop(); if (cut && report.account.read_at <= cut.ts) return;
    const ts = Math.floor(Date.now() / 1000), bucket = Math.floor(ts / 3600);
    /* 同一小時同一帳戶只記一筆,跟它自己這一段的最後一點比(檔尾可能是別的帳戶)。口徑換了(升級那一刻)、換了交易所帳戶照記,
       新的第一個點不等到下一個整點 */
    const { pts, since } = eqSegment(rows, id, report), last = pts[pts.length - 1];
    if (last && Math.floor(last.ts / 3600) === bucket && eqBasis(last) === acc.basis) return;
    eqAppend({ ts, venue: acc.venue, equity: acc.equity, basis: acc.basis, currency: acc.currency, ...(acc.bound ? { bound: acc.bound } : {}), ...(since ? { account_since: since } : {}) });
  }
  function eqLoad() {
    let s, txt = "";
    try { s = eqStat(); if (eqFresh(s)) return eqMem.rows; eqMem = null; txt = fs.readFileSync(eqFile, "utf8"); } catch (e) { eqMem = null; return e.code === "ENOENT" ? [] : null; }
    const out = [];
    for (const line of txt.split("\n")) { if (!line) continue; try { const r = JSON.parse(line); if (r && typeof r.ts === "number") out.push(r); } catch (_) { /* 壞行跳過 */ } }
    if (!txt || txt.endsWith("\n")) eqMem = { ...s, rows: out };   // 最後一行沒寫完的不留:下一筆會接在它後面
    return out;
  }
  /* 不知道記哪一個帳戶(還沒有狀態檔、這一輪讀不到):從最後一個整點有記的那幾個裡挑,順序同 liveId。
     只看那個整點:直接改連別家不寫 reset,更早那一家的舊點還在檔裡 */
  function eqPick(rows, report) {
    const open = new Map(), ta = acctList(report);
    rows.forEach((r) => { if (!r.reset) open.set(r.venue, r.ts); else if (r.venue) open.delete(r.venue); else open.clear(); });
    const hour = Math.floor(Math.max(...open.values()) / 3600);
    return [...open.keys()].filter((id) => Math.floor(open.get(id) / 3600) === hour && (!ta || ta.some((x) => x && x.id === id)))
      .sort((a, b) => acctSeq(a) - acctSeq(b) || (a < b ? -1 : 1))[0] || null;
  }
  /* 給畫面的形狀(renderer/trade.js 的 trLoadCurve):curve 只含現在這個帳戶這一段的點(eqSegment)。
     today = 今天(本地時間)第一個可用基準到現在的損益,扣掉出入金;有解釋不了的資金進出是 null(dayPnl);本機帳戶讀取器沒有未實現,不帶 unrealized,畫面不畫那一格。
     total = 起算點之後的總筆數(裁區間之前);now = 現在的權益,畫面在區間只有一筆時拿來當線的終點,不寫進紀錄檔。
     venue = 這份屬於哪個帳戶(接了多個帳戶時畫面照它放在那個帳戶的頁);那個帳戶這一輪讀不到也是同一個 id、歷史照它篩,
     連記哪一個都不知道(還沒有狀態檔)才是 null,那時照 eqPick 挑的那一家篩——有帳戶清單、它已經不在上面(解除了)就給空的,不掛在別的帳戶下面。currency:讀不到就用最後一筆的,都沒有是 null。
     now 要跟紀錄同一種算法,對不上或讀不到就是 null:硬接會畫出假的漲跌(spec empty-no-sentences §3)。
     account = 只要這一個帳戶的;認不得它(解除了、這一輪讀不到清單)就給空的,不退回原本那一個——別的帳戶的線不能畫在它的頁。
     accounts(清單上有兩個以上帳戶、沒指定 account 時才有)= 每個帳戶的當日損益,today 是 null 代表算不出來 */
  const EQ_NOW_MAX_S = 360;   // 帳戶每分鐘讀一次(runtime local_daemon.ACCOUNT_EVERY_S);超過就是連幾輪都沒讀到,不能叫「現在」
  function equity({ days, account } = {}) {
    const st = status(), rows = eqLoad() || [], ta = acctList(st.report), main = liveId(st.report);
    if (account == null) {
      const by = new Map((ta || []).filter((x) => x && typeof x.id === "string").map((x) => [x.id, []])), e = eqOne(st, rows, main, days);
      if (by.size < 2) return e;
      rows.forEach((r) => { if (r.reset) by.forEach((l) => l.push(r)); else if (by.has(r.venue)) by.get(r.venue).push(r); });   // 先分好再各自算:整份檔只走一遍
      return { ...e, accounts: [...by].map(([id, own]) => { const x = eqOne(st, own, id, 1); return { id, currency: x.currency, today: x.today, total: x.total }; }) };
    }
    return (ta ? ta.some((x) => x && x.id === account) : account === main) ? eqOne(st, rows, account, days) : { curve: [], venue: null, currency: null, baseline_ts: null, today: null, total: 0, now: null };
  }
  function eqOne(st, rows, id, days) {
    const acc = id ? liveAccount(st.report, id) : null, bound = id ? boundTs(id) : null;
    let pts = eqSegment(rows, id || eqPick(rows, st.report), st.report).pts;
    let fresh = true;   // 有這次綁定的點;沒有時曲線照舊畫沒帶 bound 的舊點,但起算點給 null(畫面送「現在」,不拿換綁前的歷史算績效)
    if (bound) { const i = pts.findIndex((r) => r.bound === bound); fresh = i >= 0; pts = i >= 0 ? pts.slice(i).filter((r) => r.bound === bound) : pts.filter((r) => !r.bound); }
    const baseline = pts.length && fresh ? pts[0].ts : null;
    // 當日損益只在同一個口徑裡算:從最後一次換口徑之後的點找基準(只算合約錢包的舊點減全帳戶的新值 = 把現貨、資金當成獲利)
    const cur = acc ? acc.basis : pts.length ? eqBasis(pts[pts.length - 1]) : null;
    let run = pts.length;
    while (run > 0 && eqBasis(pts[run - 1]) === cur) run--;
    const same = pts.slice(run);
    const mid = new Date(); mid.setHours(0, 0, 0, 0); const midS = mid.getTime() / 1000;
    const before = same.filter((r) => r.ts < midS).pop(), first = same.find((r) => r.ts >= midS);
    // 「昨天最後一點」太舊(app 好幾天沒開)就不是今天的基準:退到今天第一點;兩個都沒有 → 不報當日損益
    const start = (before && midS - before.ts <= 12 * 3600 ? before : null) || first || null;
    const nowS = Math.floor(Date.now() / 1000), readAt = st.report && st.report.account && st.report.account.read_at;
    const pnl = acc && !acc.partial && start ? dayPnl(id, same.slice(same.indexOf(start)), { ts: typeof readAt === "number" ? readAt : nowS, equity: acc.equity, currency: acc.currency }, st.report.account.venues[id].flows) : null;
    const today = pnl === null ? null : { pnl, start_equity: start.equity };
    const total = pts.length, currency = (acc ? acc.currency : total && pts[total - 1].currency) || null;
    const live = st.alive && acc && !acc.partial && typeof readAt === "number" && nowS - readAt <= EQ_NOW_MAX_S && (!total || (fresh && eqBasis(pts[total - 1]) === acc.basis));
    const d = days === "all" ? 3660 : Number(days) > 0 ? Math.min(Number(days), 3660) : 90;   // "all" = 總覽「全部」(全歷史)
    pts = pts.filter((r) => r.ts >= Date.now() / 1000 - d * 86400);
    return { curve: pts.map((r) => ({ ts: r.ts, equity: r.equity, basis: eqBasis(r) })), venue: id, currency, baseline_ts: baseline, today,
      total, now: live ? { ts: nowS, equity: acc.equity, basis: acc.basis } : null };
  }

  /* 用戶在畫面上做的事(暫停 / 恢復 / 連接 / 解除)。雲端這些來自平台的事件流;電腦版沒有那一層,
     由宿主在指令 ack 成功時自己記一筆,總覽的時間軸才畫得出「已暫停 → 已恢復」。只記型別、時間、哪個帳戶(多帳戶主機),不記其他參數。
     手機送來的暫停多記 by: "phone"(主行程 send 的選項,不從參數讀:畫面送的 reason 是任意字),那一列寫「從手機暫停」 */
  const uiFile = path.join(stateDir, "ui_events.jsonl");
  const UI_EVENT = { halt: "halt", close_all: "halt_close", resume: "resume", resume_wait: "resume_wait", credentials: "venue_connected", credentials_remove: "venue_disconnected" };
  // 一筆指令要記哪幾個帳戶([undefined] = 整台)。範圍照參數,不照結果:整台啟動的結果也帶 accounts=(順便解掉的那幾個)。
  // 啟動只記真的啟動到的:held(先問帳本)不記;點名帳戶的照結果的 accounts=,略過的不在裡面。看不懂的結果照記:少一筆啟動,「到 app 平掉」會多留著
  function uiAccounts(cmd, args, result) {
    const a = args || {}, start = cmd === "resume" || cmd === "resume_wait", out = String(result || "");
    if (start && out.startsWith("held:")) return [];
    if (start && Array.isArray(a.accounts)) { const m = / accounts=([^\s;]*)/.exec(out), done = m && m[1].split(","); return a.accounts.filter((id) => !done || done.includes(id)); }
    return [cmd === "credentials" ? undefined : a.account];   // 綁定的 account 可以是 "new",還不是 id
  }
  // 帶帳戶的那筆,交易所照帳戶 id
  function uiEvent(cmd, extra, account) {
    const type = UI_EVENT[cmd]; if (!type) return;
    const acc = liveAccount(status().report);
    try { fs.mkdirSync(stateDir, { recursive: true }); wsfile.append(uiFile, JSON.stringify({ ts: Math.floor(Date.now() / 1000), type, venue: account ? acctVenue(account) : acc ? acctVenue(acc.venue) : null, ...(account ? { account } : {}), ...extra }) + "\n"); } catch (_) { /* 少一筆事件 */ }
  }
  /* 自動下單執行中結束 app(主行程的結束確認框按了「結束 Blave」):這台電腦從這一刻起什麼單都不下、也不平倉,
     再開時是「已暫停」。不記的話時間軸上看不出下單是什麼時候停的(e2e 0.1.8 #76)。沿用 halt 那一列,
     holds_all 讓說明換成「什麼單都不送」(renderer trHaltStopsAll) */
  function noteQuit() { uiEvent("halt", { holds_all: true }); }
  function events({ days } = {}) {
    /* 檔案不在 = 這台電腦上真的沒做過那幾件事(空清單就是誠實的答案)。其餘(EACCES / EIO / 檔壞了)是**讀不到**,
       往上拋——畫面才會說「讀不到」,而不是替資料斷言「這段期間沒有發生事情」。 */
    let txt = ""; try { txt = fs.readFileSync(uiFile, "utf8"); } catch (e) { if (e && e.code === "ENOENT") return []; throw e; }
    const from = Date.now() / 1000 - (Number(days) > 0 ? Math.min(Number(days), 3660) : 30) * 86400, out = [];
    for (const line of txt.split("\n")) { if (!line) continue; try { const r = JSON.parse(line); if (r && typeof r.ts === "number" && r.ts >= from && typeof r.type === "string") out.push({ ts: r.ts, type: r.type, venue: typeof r.venue === "string" ? r.venue : null, ...(typeof r.holds_all === "boolean" ? { holds_all: r.holds_all } : {}), ...(typeof r.closing === "boolean" ? { closing: r.closing } : {}), ...(r.by === "phone" ? { by: "phone" } : {}), ...(typeof r.account === "string" && ACCT_ID_RE.test(r.account) ? { account: r.account } : {}) }); } catch (_) { /* 壞行跳過 */ } }
    return out.slice(-500);
  }

  // 統一本機開通的封裝(shell/president_local.sealFor):金鑰由這次啟動的 secret 衍生,daemon 沒在跑就沒有
  function sealPresident(obj) { return child && secret ? require("./president_local").sealFor(secret, obj) : null; }
  // 群益本機的封裝(shell/capital_local.sealFor):同一把 secret、另一組 info／AAD,統一的密文在群益那邊打不開
  function sealCapital(obj) { return child && secret ? require("./capital_local").sealFor(secret, obj) : null; }
  // Hyperliquid:daemon 封的私鑰在主行程打開、重起後再封回去;secret 不出這個檔
  function openHyperliquid(blob) { return child && secret ? require("./hyperliquid_local").openFor(secret, blob) : null; }
  function sealHyperliquid(obj) { return child && secret ? require("./hyperliquid_local").sealFor(secret, obj) : null; }
  // 永豐本機的封裝(shell/sinopac_local.sealFor):同一把 secret、自己的 info／AAD
  function sealSinopac(obj) { return child && secret ? require("./sinopac_local").sealFor(secret, obj) : null; }
  function sealFubon(obj) { return child && secret ? require("./fubon_local").sealFor(secret, obj) : null; }

  // 台灣四家券商本機還有沒有部位(自動更新的閘看四家,結束攔截與防睡眠只看統一、群益;main.js twLots):讀不到時沿用最後一次讀成功的口數、並標成不確定(president_local.twHeld)
  const twMemo = { president: {}, capital: {}, sinopac: {}, fubon: {} };
  function twHeld() {
    const P = require("./president_local"), r = status().report;
    return { president: P.twHeld(r, "president", twMemo.president), capital: P.twHeld(r, "capital", twMemo.capital),
      sinopac: P.twHeld(r, "sinopac", twMemo.sinopac), fubon: P.twHeld(r, "fubon", twMemo.fubon) };
  }

  return { start, stop, send, pending, stopSeq, status, equity, events, noteQuit, lastCmd: () => lastCmd, sealPresident, sealCapital, twHeld, sealSinopac, sealFubon, brokerAccount: (v) => brokerAccount(status().report, v), openHyperliquid, sealHyperliquid, _eqTick: eqTick, isRunning: () => !!child };
}
/* 起點到現在的損益,扣掉這段的出入金。算法同雲端總覽(api openclaw/agent_overview.py venue_anomalies、_period_pnl):
   信任的四家逐步扣掉落在那一步的流水,扣完還跳超過 max(前一筆 10%, 500 原幣) = 有不是賺賠的錢進出 → null,不給錯的數字。
   下面四個常數 = 那邊的 FLOW_ENABLED_VENUES、ANOMALY_PCT、ANOMALY_MIN_USDT、_flow_to_usdt 的 1:1 那幾個,一邊改了另一邊跟著改。
   跟雲端不同的兩處:流水是別的幣(BTC…)這台電腦沒有當時的價格 → null;模擬帳戶沒有外部資金進出,大賺大賠是真的,不套門檻。
   pts = 起點起、同一個口徑的點;now = { ts 讀帳的時間, equity, currency } */
const FLOW_VENUES = new Set(["binance", "bingx", "okx", "gateio"]), JUMP_PCT = 0.1, JUMP_MIN = 500, USD_LIKE = new Set(["USDT", "USDC", "BUSD", "FDUSD", "USD"]);
function dayPnl(id, pts, now, flows) {
  const start = pts[0], venue = acctVenue(id);
  if (venue === "paper") return now.equity - start.equity;
  const moved = FLOW_VENUES.has(venue) && Array.isArray(flows) ? flows.filter((f) => f && f.ts > start.ts) : [], steps = pts.concat({ ...now, ts: Math.max(now.ts, pts[pts.length - 1].ts) });
  let net = 0;
  for (let i = 1; i < steps.length; i++) {
    const a = steps[i - 1], b = steps[i];
    if (a.currency && b.currency && a.currency !== b.currency) return null;
    let flow = 0;
    for (const f of moved) {
      if (!(f.ts > a.ts && f.ts <= b.ts)) continue;
      if (f.currency !== b.currency && !(USD_LIKE.has(f.currency) && USD_LIKE.has(b.currency))) return null;
      flow += (f.direction === "in" ? 1 : -1) * f.amount;
    }
    if (Math.abs(b.equity - a.equity - flow) > Math.max(JUMP_PCT * Math.abs(a.equity), JUMP_MIN)) return null;
    net += flow;
  }
  return now.equity - start.equity - net;
}
/* close_all 的 ack(runtime command_listener._cmd_close_all):只有 started / already_running 真的有平倉程式在跑;
   halted_only、halted_capital_manual、nothing_closed、capital_manual 只掛了暫停(或什麼都沒送),事件列不能寫成在平倉 */
// 解除綁定的 env 名 → 交易所 id(統一／群益是自己那一組名字,其餘 {ID}_API_KEY)
function unbindVenues(names) {
  const out = new Set();
  (Array.isArray(names) ? names : []).forEach((n) => {
    const k = String(n).toLowerCase();
    if (PRESIDENT_ENV.indexOf(k) >= 0 || PRESIDENT_ENV.indexOf(k.toUpperCase()) >= 0) out.add("president");
    else if (CAPITAL_ENV.indexOf(k) >= 0 || CAPITAL_ENV.indexOf(k.toUpperCase()) >= 0) out.add("capital");
    else if (SINOPAC_ENV.indexOf(k.toUpperCase()) >= 0) out.add("sinopac");
    else if (FUBON_ENV.indexOf(k.toUpperCase()) >= 0) out.add("fubon");
    else { const m = /^(.+)_api_key$/.exec(k); if (m) out.add(m[1]); }
  });
  return [...out];
}
/* 結果是「平倉已經開始(或本來就在跑)」;held、market_closed 那些也是 ok,但機器什麼都不會刪 */
const CLOSING_RE = /^close_(?:all|then_unbind)=(?:restart_stopped:)?(?:started|already_running)$/, CLOSE_SENT_MS = 30000;
function closeAllStarted(result) { return /^close_all=/.test(String(result || "")) && CLOSING_RE.test(String(result)); }
module.exports = { CLOSING_RE, createDaemonHost, UI_COMMANDS, CMD_TIMEOUT_MS, MAIN_ONLY_COMMANDS, PRESIDENT_ENV, CAPITAL_ENV, SINOPAC_ENV, FUBON_ENV, argsOk, dayPnl, closeAllStarted, ACCT_ID_RE, acctNameOk, acctVenue, brokerAccount };
