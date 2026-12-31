// shell/cloudcmd.js:對雲端主機下指令(寫入)。不打真的 api、不用真的時鐘(post 與 setTimer 都是假的)。
// 釘住:body 的鍵恰好是契約那五個、金鑰只隨 credentials、重試沿用同一顆 request_id、每個錯誤碼落在對的桶、
// ack pending→done、逾時是「結果不明」不是「沒送到」、憑證與金鑰不出現在回傳、換帳號丟棄在途、ack 輪詢真的有退避。
// 跑法:node tests/check_shell_cloud_cmd.js
const fs = require("fs"), path = require("path");
const M = require("../shell/cloudcmd.js");
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const TOKEN = "acct-TTTT", SECRET = "appsec-SSSS", KEY = "BNKEY-aaaaaaaa", SKEY = "BNSECRET-bbbbbbbb";
const QID = "9b1c" + "0".repeat(28);
const queued = (o = {}) => ({ status: 200, body: { status: "queued", id: QID, ...o } });
const ackDone = (o = {}) => ({ status: 200, body: { status: "done", cmd: "halt", ok: true, result: { halted: true }, ts: 1, ...o } });

/* 假世界:時鐘只由 setTimer 推進(所以 ack 退避的每一段都看得到),post 依路徑取回應 */
function world(o = {}) {
  const w = { clock: 1e12, posts: [], waits: [], creds: "creds" in o ? o.creds : { token: TOKEN, appSecret: SECRET },
    cmdRes: o.cmdRes === undefined ? queued() : o.cmdRes, ackRes: o.ackRes === undefined ? { status: 200, body: { status: "pending" } } : o.ackRes };
  w.cmd = M.createCloudCmd({ apiBase: "https://x", now: () => w.clock, getCreds: () => w.creds,
    setTimer: (fn, ms) => { w.waits.push(ms); w.clock += ms; fn(); return 0; },
    post: async (u, b) => {
      w.posts.push({ u, b });
      if (w.onPost) await w.onPost(w.posts.length);
      const r = u.indexOf("/ack") >= 0 ? w.ackRes : w.cmdRes;
      if (r === "throw") throw new Error("net");
      return typeof r === "function" ? r(w.posts.length) : r;
    } });
  return w;
}
const ackCalls = (w) => w.posts.filter((p) => p.u.indexOf("/ack") >= 0).length;

(async () => {
  // ── interpret:指令那一段 ──
  t("200 queued → QUEUED,帶佇列 id;duplicate 原樣往上交", (() => { const a = M.interpret(queued()), b = M.interpret(queued({ duplicate: true }));
    return a.code === "QUEUED" && a.id === QID && a.duplicate === false && b.duplicate === true; })());
  t("401 兩種、409(+machine_state)、429、413、503 稽核、5xx、連不上",
    M.interpret({ status: 401, body: { error_code: "INVALID_CREDENTIALS" } }).code === "INVALID_CREDENTIALS"
    && M.interpret({ status: 401, body: { error_code: "APP_SECRET_REQUIRED" } }).code === "APP_SECRET_REQUIRED"
    && M.interpret({ status: 409, body: { error_code: "MACHINE_NOT_RUNNING", machine_state: "starting" } }).machineState === "starting"
    && M.interpret({ status: 409, body: { machine_state: "weird" } }).machineState === null
    && M.interpret({ status: 429, body: {} }).code === "RATE_LIMITED" && M.interpret({ status: 413, body: {} }).code === "BODY_TOO_LARGE"
    && M.interpret({ status: 503, body: { error_code: "AUDIT_UNAVAILABLE" } }).code === "AUDIT_UNAVAILABLE"
    && M.interpret({ status: 503, body: {} }).code === "OFFLINE" && M.interpret({ status: 500, body: {} }).code === "OFFLINE" && M.interpret(null).code === "OFFLINE");
  t("400 只認契約那三個代號,別的字串不往畫面帶(一律 BAD_COMMAND)",
    ["UNKNOWN_COMMAND", "REQUEST_ID_REQUIRED", "BAD_COMMAND"].every((e) => M.interpret({ status: 400, body: { error_code: e } }).code === e)
    && M.interpret({ status: 400, body: { error_code: "SOMETHING ELSE " + SKEY } }).code === "BAD_COMMAND");
  t("端點不見了(404)= 確定沒排進去;2xx 但拿不到佇列 id = 跟逾時一樣不可知",
    M.interpret({ status: 404, body: {} }).code === "BAD_RESPONSE" && M.interpret({ status: 200, body: {} }).code === "UNKNOWN_RESULT"
    && M.interpret({ status: 200, body: { status: "queued", id: "短" } }).code === "UNKNOWN_RESULT");

  // ── 三桶(實作地圖 §7):409 必須是 undelivered,不可沿用本機「已排隊」 ──
  t("undelivered 那一桶的每個代號都在表裡", ["MACHINE_NOT_RUNNING", "BAD_COMMAND", "UNKNOWN_COMMAND", "REQUEST_ID_REQUIRED",
    "BODY_TOO_LARGE", "AUDIT_UNAVAILABLE", "RATE_LIMITED", "OFFLINE", "INVALID_CREDENTIALS", "APP_SECRET_REQUIRED"].every((c) => M.KIND[c] === "undelivered"));
  t("ack 逾時是 unknown;表裡沒有任何 rejected(它只來自機器的 ok:false)",
    M.KIND.UNKNOWN_RESULT === "unknown" && !Object.keys(M.KIND).some((k) => M.KIND[k] === "rejected"));

  // ── body 的鍵 ──
  { const w = world({ ackRes: ackDone() }); const r = await w.cmd.send("halt", { reason: "user" });
    const b = w.posts[0].b;
    t("指令:POST 契約那支端點,鍵恰為 token / app_secret / request_id / cmd / args", w.posts[0].u === "https://x" + M.ENDPOINT
      && JSON.stringify(Object.keys(b).sort()) === '["app_secret","args","cmd","request_id","token"]'
      && b.cmd === "halt" && JSON.stringify(b.args) === '{"reason":"user"}' && M.REQUEST_ID_RE.test(b.request_id));
    t("ack:另一支端點,鍵恰為 token / app_secret / id,問的是指令回來的那個 id", w.posts[1].u === "https://x" + M.ACK_ENDPOINT
      && JSON.stringify(Object.keys(w.posts[1].b).sort()) === '["app_secret","id","token"]' && w.posts[1].b.id === QID);
    t("機器回條 ok → ok:true + result", r.ok === true && r.result.halted === true && r.id === QID);
  }
  { const w = world({ ackRes: ackDone() }); await w.cmd.send("resume");
    t("沒帶 args:body 仍有 args = {}", JSON.stringify(w.posts[0].b.args) === "{}"); }

  // ── secrets 只隨 credentials ──
  { const w = world({ ackRes: ackDone({ cmd: "credentials", result: "credentials=2" }) });
    await w.cmd.send("credentials", { venue: "binance" }, { BINANCE_API_KEY: KEY, BINANCE_SECRET_KEY: SKEY });
    const b = w.posts[0].b;
    t("credentials:secrets 在 body 頂層(不是 args.env,那個 api 一律 400)", JSON.stringify(Object.keys(b).sort()) === '["app_secret","args","cmd","request_id","secrets","token"]'
      && b.secrets.BINANCE_API_KEY === KEY && !("env" in b.args)); }
  { const w = world({ ackRes: ackDone() }); await w.cmd.send("halt", {}, { BINANCE_API_KEY: KEY });
    t("別的指令帶了 secrets:丟掉,不讓金鑰白跑一趟", !("secrets" in w.posts[0].b) && !JSON.stringify(w.posts).includes(KEY)); }

  // ── 重試沿用同一顆 request_id(冪等:close_all 兩次、amounts 舊值蓋新值) ──
  { const w = world({ cmdRes: { status: 503, body: { error_code: "AUDIT_UNAVAILABLE" } } });
    const a = await w.cmd.send("close_all", {});
    t("503 稽核 → 沒送出(undelivered),回傳帶著這次的 request_id", a.ok === false && a.error === "AUDIT_UNAVAILABLE" && a.kind === "undelivered" && M.REQUEST_ID_RE.test(a.requestId));
    w.cmdRes = queued({ duplicate: true }); w.ackRes = ackDone({ cmd: "close_all", result: { started: true } });
    const b = await w.cmd.send("close_all", {}, null, { requestId: a.requestId });
    t("重試沿用同一顆 request_id;api 回 duplicate 照樣去問 ack", w.posts[1].b.request_id === a.requestId && b.ok === true && b.duplicate === true);
    t("兩次是不同動作時才是不同顆", (await w.cmd.send("close_all", {})).requestId !== a.requestId);
    const bad = await w.cmd.send("halt", {}, null, { requestId: "短的" });
    t("呼叫端給了壞形狀的 request_id:不偷偷換一顆新的(那等於毀掉冪等)", bad.ok === false && bad.error === "BAD_ARGS" && bad.requestId === null); }

  // ── 各錯誤碼各自的桶 ──
  for (const [name, res, code, ms] of [
    ["409 沒主機", { status: 409, body: { error_code: "MACHINE_NOT_RUNNING", machine_state: "stopped" } }, "MACHINE_NOT_RUNNING", "stopped"],
    ["429 太快", { status: 429, body: { error_code: "ERR429" } }, "RATE_LIMITED", null],
    ["503 稽核寫不進去", { status: 503, body: { error_code: "AUDIT_UNAVAILABLE" } }, "AUDIT_UNAVAILABLE", null],
    ["401 憑證被撤", { status: 401, body: { error_code: "INVALID_CREDENTIALS" } }, "INVALID_CREDENTIALS", null],
    ["連不上", "throw", "OFFLINE", null]]) {
    const w = world({ cmdRes: res }); const r = await w.cmd.send("halt", {});
    t(name + " → " + code + " / undelivered,而且不去問 ack", r.ok === false && r.error === code && r.kind === "undelivered"
      && r.machineState === ms && ackCalls(w) === 0); }
  { const w = world({ ackRes: ackDone({ ok: false, error: "unknown command foo", result: undefined }) });
    const r = await w.cmd.send("retest_accounts", {});
    t("機器回 ok:false → rejected(機器上的字串原樣往上交,畫面自己截斷)", r.ok === false && r.kind === "rejected" && r.error === "unknown command foo"); }

  // ── ack:pending → done、逾時、退避 ──
  { const w = world({ ackRes: (n) => (n >= 4 ? ackDone() : { status: 200, body: { status: "pending" } }) });
    const r = await w.cmd.send("resume", {});
    t("ack pending → done:問到有回條為止", r.ok === true && ackCalls(w) === 3); }
  { const w = world();   // 一直 pending
    const r = await w.cmd.send("amounts", { amounts: { momo: 1500 } });
    t("問滿 20 秒還沒回條 → UNKNOWN_RESULT(不是失敗,不可說沒送到)", r.ok === false && r.error === "UNKNOWN_RESULT" && r.kind === "unknown" && r.id === QID);
    // 字面值:拿模組自己的常數當標準的話,把上限改成 10 秒也會全綠
    t("ack 退避就是這一條序列(500 起、×1.6、封頂 3000、總窗 20000 → 10 次,固定每秒是 20 次)",
      w.waits.join(" ") === "500 800 1280 2048 3000 3000 3000 3000 3000 372" && ackCalls(w) === 10, JSON.stringify(w.waits));
    t("常數沒有被偷偷放寬", M.ACK_FIRST_MS === 500 && M.ACK_FACTOR === 1.6 && M.ACK_MAX_MS === 3000 && M.ACK_WINDOW_MS === 20000
      && w.waits.reduce((a, b) => a + b, 0) === 20000); }
  { const w = world({ ackRes: (n) => (n === 2 ? { status: 429, body: {} } : n === 3 ? "throw" : n === 4 ? { status: 503, body: {} } : ackDone()) });
    const r = await w.cmd.send("halt", {});
    t("ack 階段的 429 / 連不上 / 5xx 只是這次沒問到:繼續問,不會變成 undelivered", r.ok === true && ackCalls(w) === 4); }
  { const w = world({ ackRes: { status: 401, body: {} } }); const r = await w.cmd.send("halt", {});
    t("ack 401(憑證被撤):提早停,但指令已經在佇列裡 → 結果不明,不是沒送到", r.error === "UNKNOWN_RESULT" && r.kind === "unknown" && ackCalls(w) === 1); }

  // ── 憑證與金鑰不出現在任何回傳 ──
  { const w = world({ ackRes: ackDone({ cmd: "credentials", result: "credentials=2" }) });
    const r = await w.cmd.send("credentials", { venue: "binance" }, { BINANCE_API_KEY: KEY, BINANCE_SECRET_KEY: SKEY });
    const s = JSON.stringify(r);
    t("回傳裡沒有 token / app_secret / 金鑰值", !s.includes(TOKEN) && !s.includes(SECRET) && !s.includes(KEY) && !s.includes(SKEY) && r.ok === true); }

  // ── 這一份是誰的 ──
  { const w = world({ ackRes: ackDone() }); w.onPost = async () => { w.creds = { token: "acct-B", appSecret: "sb" }; };
    const r = await w.cmd.send("close_all", {});
    t("指令已經上線、api 也回了 queued,途中換帳號:丟掉,但桶是 unknown(它會執行,不可叫人重按)",
      r.ok === false && r.error === "ACCOUNT_CHANGED" && r.kind === "unknown" && ackCalls(w) === 0); }
  { const w = world({ cmdRes: "throw", ackRes: ackDone() }); w.onPost = async () => { w.creds = { token: "acct-B", appSecret: "sb" }; };
    const r = await w.cmd.send("close_all", {});
    t("陽性對照:網路斷(post 拋例外)時換帳號 → undelivered,那才是真的沒送出", r.error === "ACCOUNT_CHANGED" && r.kind === "undelivered"); }
  { const w = world({ ackRes: ackDone() }); w.onPost = async (n) => { if (n === 2) w.creds = { token: "acct-B", appSecret: "sb" }; };
    const r = await w.cmd.send("close_all", {});
    t("ack 途中換帳號:丟掉,桶是 unknown", r.error === "ACCOUNT_CHANGED" && r.kind === "unknown"); }
  { const w = world({ ackRes: ackDone() }); w.onPost = async (n) => { if (n === 1) w.cmd.reset(); };
    const r = await w.cmd.send("halt", {});
    t("在途登出(reset):同樣丟掉", r.error === "ACCOUNT_CHANGED" && ackCalls(w) === 0); }
  // 讀不到憑證(safeStorage 暫時不可用、鑰匙圈被鎖)不是換帳號:在途那一顆不可以被作廢成「結果不明」
  { const w = world({ ackRes: (n) => (n >= 3 ? ackDone() : { status: 200, body: { status: "pending" } }) });
    w.onPost = async (n) => { w.creds = n <= 2 ? null : { token: TOKEN, appSecret: SECRET }; };
    const r = await w.cmd.send("halt", {});
    t("ack 途中憑證一時讀不到:照樣問完、照樣收得到回條(不當成登出)", r.ok === true && ackCalls(w) === 2); }
  { let reads = 0; const w = world({ ackRes: (n) => (n >= 4 ? ackDone() : { status: 200, body: { status: "pending" } }) });
    const real = w.creds; w.creds = real; const cmd2 = M.createCloudCmd({ apiBase: "https://x", now: () => w.clock,
      getCreds: () => { reads++; return real; }, setTimer: (fn, ms) => { w.clock += ms; fn(); return 0; },
      post: async (u) => { w.posts.push({ u, b: {} }); return u.indexOf("/ack") >= 0 ? (w.posts.length >= 5 ? ackDone() : { status: 200, body: { status: "pending" } }) : queued(); } });
    await cmd2.send("halt", {});
    t("憑證一輪只讀一次(safeStorage 解密 + 讀檔):四個請求讀不超過 6 次", reads <= 6, "reads=" + reads); }
  { const w = world({ creds: null }); const r = await w.cmd.send("halt", {});
    t("沒登入 / 舊登入沒有 app_secret:不發請求", r.error === "NO_LOGIN" && w.posts.length === 0
      && (await world({ creds: { token: TOKEN, appSecret: null } }).cmd.send("halt", {})).error === "NO_LOGIN"); }
  { const w = world({ ackRes: ackDone() });   // 啟動 = resume + restart_reconciler:同一個人的並行指令不可以互相作廢
    const [a, b] = await Promise.all([w.cmd.send("resume", {}), w.cmd.send("restart_reconciler", {})]);
    t("同一個人同時送兩個指令:兩個都正常收到回條,各自一顆 request_id", a.ok === true && b.ok === true
      && w.posts[0].b.request_id !== w.posts[1].b.request_id); }

  // ── POST 照按下順序排隊、ack 照舊並行(start-pending-stop §1.1) ──
  { let release = null; const hold = new Promise((r) => { release = r; });
    const w = world({ ackRes: (n) => (n >= 1 ? ackDone() : null) });
    // 第一個 POST(resume)卡在網路上,直到放行
    w.onPost = async (n) => { if (n === 1) await hold; };
    const pa = w.cmd.send("resume", {});
    await new Promise((r) => setImmediate(r));
    const pb = w.cmd.send("halt", { reason: "x" });
    await new Promise((r) => setImmediate(r));
    t("前一個 POST 還在路上時,下一個 POST 不出門", w.posts.length === 1 && w.posts[0].b.cmd === "resume");
    release();
    const [a, b] = await Promise.all([pa, pb]);
    const cmds = w.posts.filter((p) => p.u.indexOf("/ack") < 0).map((p) => p.b.cmd);
    t("api 收到的順序 = 按下的順序(resume 然後 halt)", cmds.join(",") === "resume,halt" && a.ok && b.ok, cmds.join(",")); }
  { // 計時器全部攔下不跑:第一個指令會停在 ack 的第一段等待裡
    const timers = [], posts = [];
    const cmd = M.createCloudCmd({ apiBase: "https://x", now: () => 1e12, getCreds: () => ({ token: TOKEN, appSecret: SECRET }),
      setTimer: (fn) => { timers.push(fn); return 0; },
      post: async (u, b) => { posts.push({ u, b }); return u.indexOf("/ack") >= 0 ? ackDone() : queued(); } });
    let firstDone = false;
    cmd.send("resume", {}).then(() => { firstDone = true; });
    const pb = cmd.send("halt", {});
    for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r));
    t("第二個 POST 不等第一個的 ack(第一個還卡在 ack 等待裡,第二個已經出門)",
      !firstDone && posts.filter((p) => p.u.indexOf("/ack") < 0).map((p) => p.b.cmd).join(",") === "resume,halt");
    while (timers.length) timers.shift()();
    await pb; }
  { let release = null; const hold = new Promise((r) => { release = r; });
    const w = world({ ackRes: ackDone() }); w.onPost = async (n) => { if (n === 1) await hold; };
    const pa = w.cmd.send("resume", {}); await new Promise((r) => setImmediate(r));
    const pb = w.cmd.send("halt", {}); await new Promise((r) => setImmediate(r));
    w.cmd.reset(); release();
    const b = await pb; await pa;
    t("排隊中登出:後面那個不打上線,算確定沒送出", b.error === "ACCOUNT_CHANGED" && b.kind === "undelivered"
      && w.posts.filter((p) => p.u.indexOf("/ack") < 0).length === 1); }

  { // 登出再登入(同一顆 token):登出前還在路上的啟動 POST,登入後按的暫停仍然要排在它後面
    let release = null; const hold = new Promise((r) => { release = r; });
    const w = world({ ackRes: ackDone() }); w.onPost = async (n) => { if (n === 1) await hold; };
    const pa = w.cmd.send("resume", {}); await new Promise((r) => setImmediate(r));
    w.cmd.reset();
    const pb = w.cmd.send("halt", {}); await new Promise((r) => setImmediate(r));
    t("登出再登入後的暫停不插隊:前一個 POST 還在路上時不出門", w.posts.filter((p) => p.u.indexOf("/ack") < 0).length === 1);
    release(); await pa; const b = await pb;
    t("…放行後照順序出門、照樣收得到回條", w.posts.filter((p) => p.u.indexOf("/ack") < 0).map((p) => p.b.cmd).join(",") === "resume,halt" && b.ok === true); }

  // ── 只給雲端的指令的參數(delete_strategy / update)──
  t("delete_strategy 只收 {name},name 過機器端那條 regex;update 不再是這個 app 送的指令(用本機 app 不觸發雲端 agent 回合)",
    M.cloudArgsOk("delete_strategy", { name: "btc_4h-v2" }) && !M.cloudArgsOk("delete_strategy", { name: "../x" }) && !M.cloudArgsOk("delete_strategy", { name: "a".repeat(65) })
    && !M.cloudArgsOk("delete_strategy", { name: "a", x: 1 }) && !M.cloudArgsOk("delete_strategy", {}) && !M.cloudArgsOk("delete_strategy", { name: 3 })
    && !M.cloudArgsOk("update", {}) && !M.cloudArgsOk("halt", {}) && !M.cloudArgsOk("delete_strategy", null) && JSON.stringify(M.CLOUD_ONLY_COMMANDS) === '["delete_strategy","workspace_update"]');
  // 0.1.60 更新雲端主機改送機器直接指令:不收任何參數(沒有 ref、沒有 --allow 清單;機器與 api 兩邊也都拒)
  t("workspace_update 只收空物件:任何參數、陣列、null 都拒",
    M.cloudArgsOk("workspace_update", {}) && !M.cloudArgsOk("workspace_update", { ref: "main" }) && !M.cloudArgsOk("workspace_update", { allow: [] })
    && !M.cloudArgsOk("workspace_update", []) && !M.cloudArgsOk("workspace_update", null) && !require("../shell/daemon").UI_COMMANDS.has("workspace_update"));

  // ── 雲端連交易所(S5)──
  { const shape = (k, s) => /^[A-Za-z0-9]{8,}$/.test(k) && /^[A-Za-z0-9]{8,}$/.test(s);
    const p = M.connectSecrets({ venue: "paper", apiKey: "x", secret: "y", env: { BLAVE_X: "1" } }, shape, 1700000000.7);
    t("連接:模擬交易的名字由主行程決定(renderer 帶什麼都不影響),只有三個 PAPER_*", JSON.stringify(p) === JSON.stringify({ venue: "paper", secrets: { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper", PAPER_BOUND_TS: "1700000000" } }));
    const b = M.connectSecrets({ venue: "binance", apiKey: " KEYaaaaaaaa ", secret: "SECbbbbbbbb", BLAVE_TOKEN: "evil", env: { BLAVE_X: "1" } }, shape, 1);
    t("連接:Binance 只放兩個 BINANCE_*,值 trim 過;renderer 多塞的鍵不會進 secrets", JSON.stringify(b.secrets) === JSON.stringify({ BINANCE_API_KEY: "KEYaaaaaaaa", BINANCE_SECRET_KEY: "SECbbbbbbbb" }));
    t("連接:形狀不對 / 少一欄 / 不認得的交易所 → 不送出", M.connectSecrets({ venue: "binance", apiKey: "k", secret: "" }, shape, 1).error === "BAD_KEY_FORMAT"
      && M.connectSecrets({ venue: "binance", apiKey: "short", secret: "SECbbbbbbbb" }, shape, 1).error === "BAD_KEY_FORMAT"
      && ["capital", "kraken", "crypto_other", "__proto__", "toString"].every((v) => M.connectSecrets({ venue: v, apiKey: "not-a-real-key", secret: "not-a-real-secret" }, shape, 1).error === "BAD_ARGS")
      && M.connectSecrets(null, shape, 1).error === "BAD_ARGS"); }
  { // 電腦版開放的另外四家(OKX / BingX / Gate.io / Bybit):env 名同網頁 CX_VENUES;OKX 多一個 passphrase
    const K = "not-a-real-key-0001", S = "not-a-real-secret-0001", P = "not a real passphrase";
    const shape = () => { throw new Error("binance shape check used for another venue"); };
    const got = (v, o) => M.connectSecrets({ venue: v, apiKey: " " + K + " ", secret: S, passphrase: P, extra: "x", ...o }, shape, 1);
    const J = JSON.stringify;
    t("連接:OKX 三個 OKX_*(含 PASSPHRASE,值 trim 過);BingX / Gate.io / Bybit 各兩個,多塞的鍵與 passphrase 不會進 secrets",
      J(got("okx").secrets) === J({ OKX_API_KEY: K, OKX_SECRET_KEY: S, OKX_PASSPHRASE: P })
      && J(got("bingx").secrets) === J({ BINGX_API_KEY: K, BINGX_SECRET_KEY: S }) && J(got("gateio").secrets) === J({ GATEIO_API_KEY: K, GATEIO_SECRET_KEY: S })
      && J(got("bybit").secrets) === J({ BYBIT_API_KEY: K, BYBIT_SECRET_KEY: S }) && got("okx").venue === "okx");
    t("連接:少一欄 → INCOMPLETE_PAIR(OKX 沒有 passphrase 也是);帶空白 / 換行的金鑰 → BAD_KEY_FORMAT;都不送出",
      got("okx", { passphrase: "" }).error === "INCOMPLETE_PAIR" && got("bybit", { secret: "" }).error === "INCOMPLETE_PAIR"
      && got("bingx", { apiKey: "not a key" }).error === "BAD_KEY_FORMAT" && got("okx", { passphrase: "a\nb" }).error === "BAD_KEY_FORMAT"
      && !got("gateio", { apiKey: "" }).secrets);
    t("解除 / daemon 白名單共用的 env 名:venueEnvNames", J(M.venueEnvNames("okx")) === J(["OKX_API_KEY", "OKX_SECRET_KEY", "OKX_PASSPHRASE"])
      && J(M.venueEnvNames("gateio")) === J(["GATEIO_API_KEY", "GATEIO_SECRET_KEY"]) && J(M.venueEnvNames("paper")) === "[]" && J(M.venueEnvNames("capital")) === "[]"); }
  { const R = (e) => M.interpretConnect({ ok: false, kind: "rejected", error: e });
    t("連接結果:ok + binance dict → OK / NO_IP_RESTRICT,帶 spot / futures", (() => { const a = M.interpretConnect({ ok: true, result: { credentials: 2, binance: { checked: true, code: "NO_IP_RESTRICT", spot: false, futures: true } } });
      return a.ok && a.code === "NO_IP_RESTRICT" && a.detail.spot === false && a.detail.futures === true && M.interpretConnect({ ok: true, result: { credentials: 3, binance: null } }).code === "OK"; })());
    t("連接結果:舊 runtime 回字串也算 OK(Wei:這版不撤 key)", M.interpretConnect({ ok: true, result: "credentials=2" }).ok === true);
    t("連接結果:認得的拒絕碼原樣往上交;限速依說明字串分三種",
      R("ValueError: IP_OR_KEY: rejected by binance").code === "IP_OR_KEY" && R("ValueError: BAD_SECRET: x").code === "BAD_SECRET"
      && R("ValueError: RATE_LIMITED: HTTPError 429").code === "RATE_LIMITED" && R("ValueError: RATE_LIMITED: HTTPError 418 banned").code === "RATE_BANNED"
      && R("ValueError: RATE_LIMITED: backing off 40s").code === "RATE_BACKOFF");
    t("連接結果:提領不再擋(Wei 2026-10-15),WITHDRAW_ENABLED 不在表上;舊 runtime 送來的和其他不認得的代號都走一般拒絕(原文截 200)", !M.CONNECT_CODES.includes("WITHDRAW_ENABLED")
      && R("ValueError: WITHDRAW_ENABLED: 這把金鑰有提領權限").code === "REJECTED" && /WITHDRAW_ENABLED/.test(R("ValueError: WITHDRAW_ENABLED: x").detail.error)
      && R("ValueError: EVIL_CODE: " + "z ".repeat(500)).code === "REJECTED" && R("boom " + "z ".repeat(500)).detail.error.length === 200);
    { const V = (e, sec) => M.interpretVenueBind({ ok: false, error: e }, sec || {}), K = "Ab1CdE2fGh3IjK4lMn5OpQ6rSt7UvW8x";
      const a = V("ValueError: LIB_BROKEN: lib/account_okx.py could not load (SyntaxError: invalid syntax, line 12) — not saved");
      const b = V("ValueError: LIB_BROKEN: lib/account_bybit.py could not load (ImportError: No module named 'pybit')");
      const c = V("ValueError: LIB_BROKEN: lib/account_okx.py could not load (RuntimeError: " + K + ")", { OKX_API_KEY: K });
      const d = V("ValueError: LIB_BROKEN: lib/account_okx.py could not load (" + "y".repeat(400) + ")");
      t("本機綁定 LIB_BROKEN(lib 在、import 失敗):自己的代號,reason = 冒號後整句,「— not saved」尾巴有沒有都收",
        a.ok === false && a.code === "LIB_BROKEN" && a.detail.reason === "lib/account_okx.py could not load (SyntaxError: invalid syntax, line 12)"
        && b.code === "LIB_BROKEN" && b.detail.reason === "lib/account_bybit.py could not load (ImportError: No module named 'pybit')");
      t("LIB_BROKEN 的 reason 也遮金鑰、截 200;不在 CONNECT_CODES(表上的代號會丟掉原因)",
        c.code === "LIB_BROKEN" && c.detail.reason.indexOf(K) < 0 && /•••/.test(c.detail.reason) && d.code === "LIB_BROKEN" && d.detail.reason.length <= 200 && !M.CONNECT_CODES.includes("LIB_BROKEN"));
      t("LIB_BROKEN 不吃掉旁邊幾條:NO_CHECK / REJECTED / UNKNOWN 照舊;句中提到 LIB_BROKEN 不算",
        V("ValueError: no permission check exists for okx on this workspace (run 更新 blave agent first) — not saved").code === "NO_CHECK"
        && V("ValueError: REJECTED: okx did not accept this key (RuntimeError: 50113) — not saved").code === "REJECTED"
        && V("ValueError: UNKNOWN: okx's account answer could not be read — not saved").code === "UNKNOWN"
        && V("RuntimeError: wrapped ValueError: LIB_BROKEN: x").code === "SEND_FAILED");
      { const x = V("ValueError: CLOCK: this computer's clock is too far off kucoin's — not saved"); t("本機綁定 CLOCK:自己的代號(畫面講這台電腦的時間),不是交易所拒絕", x.ok === false && x.code === "CLOCK" && JSON.stringify(x.detail) === "{}"); } }
    t("連接結果:被拒原文用這一次送出的金鑰值再遮一次(模擬那三個不是祕密,不遮)", (() => {
      const r = M.interpretConnect({ ok: false, kind: "rejected", error: "boom KEYaaaaaaaa / SECbbbbbbbb paper" }, { BINANCE_API_KEY: "KEYaaaaaaaa", BINANCE_SECRET_KEY: "SECbbbbbbbb", PAPER_API_KEY: "paper" });
      return r.code === "REJECTED" && !/KEYaaaaaaaa|SECbbbbbbbb/.test(r.detail.error) && /paper/.test(r.detail.error); })()
      && (() => { const K = "Ab1CdE2fGh3IjK4lMn5OpQ6rSt7UvW8x";   // 真的金鑰英數混雜(規則只遮混合的片段)
        const low = M.interpretConnect({ ok: false, kind: "rejected", error: "x " + K.toLowerCase() + " y" }, { BINANCE_API_KEY: K }).detail.error;
        const part = M.interpretConnect({ ok: false, kind: "rejected", error: "key " + K.slice(0, 20) + "..." }, { BINANCE_API_KEY: K }).detail.error;
        const edge = M.interpretConnect({ ok: false, kind: "rejected", error: "q ".repeat(95) + K }, { BINANCE_API_KEY: "zz" + K }).detail.error;   // 跨在第 200 字上:先遮再截
        const code = M.interpretConnect({ ok: false, kind: "rejected", error: "ValueError: SOMETHING_ODD: HTTPError 418" }, {}).detail.error;
        const cls = M.interpretConnect({ ok: false, kind: "rejected", error: "BinanceAPIExceptionWrapper: APIErrorCodeUnauthorized" }, {}).detail.error;
        if (cls !== "BinanceAPIExceptionWrapper: APIErrorCodeUnauthorized") return false;   // 只遮字母數字混合的:例外類名照原樣
        return !/ab1cde2fgh3/i.test(low) && !/Ab1CdE2fGh3IjK4/.test(part) && !/Ab1CdE2f/.test(edge) && code === "ValueError: SOMETHING_ODD: HTTPError 418"; })()
      && /CC\.interpretConnect\(r, built\.secrets\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")));
    t("連接結果:沒送到 / 結果不明分開,帶 machineState 給畫面選句",
      M.interpretConnect({ ok: false, kind: "undelivered", error: "MACHINE_NOT_RUNNING", machineState: "stopped" }).detail.machineState === "stopped"
      && M.interpretConnect({ ok: false, kind: "undelivered", error: "RATE_LIMITED" }).code === "UNDELIVERED"
      && M.interpretConnect({ ok: false, kind: "unknown", error: "UNKNOWN_RESULT" }).code === "CMD_UNKNOWN" && M.interpretConnect(null).code === "UNDELIVERED"); }
  { const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    const h = (mainSrc.match(/\n  handle\("cloud-connect"[\s\S]*?\n  \}, cxDenied\);/) || [""])[0];
    t("main.js:cloud-connect 走 handle()(只收自家頁面)、送的是 credentials + connectSecrets 的 secrets、每次新的 request_id(不帶第四個參數)、不跑本機 Binance 檢查",
      h.length > 100 && /const args = cloudConnectArgs\(a\);\n    if \(!args\) return \{ ok: false, code: "BAD_ARGS", detail: \{\} \};/.test(h) && /ownedSend\(owner\)\("credentials", args, built\.secrets, \{ keyChangeCode: code, lang: a && a\.lang \}\);/.test(h) && !/binanceLink|binance_check|requestId/.test(h.replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, ""))
      && /cloudConnect: \(a, owner\) => ipcRenderer\.invoke\("cloud-connect", \{ venue: a && a\.venue, apiKey: a && a\.apiKey, secret: a && a\.secret, passphrase: a && a\.passphrase, keyChangeCode: a && a\.keyChangeCode, lang: a && a\.lang, account: a && a\.account, name: a && a\.name \}, owner\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8"))); }

  // ── 改金鑰驗證碼關卡(api app_auth.key_change_gate):403 / 429 的代號與明細、帶碼重送換一顆 request_id ──
  { const UNTIL = "2026-10-31T08:00:00+00:00";
    const v = M.interpret({ status: 403, body: { error_code: "KEY_CHANGE_VERIFY", until: UNTIL, retry_after: 100, sent: false, reason: "cooldown" } });
    const lk = M.interpret({ status: 429, body: { error_code: "VERIFY_LOCKED", until: UNTIL } });
    t("關卡:403 三個代號原樣、429 VERIFY_LOCKED 不當一般限速;明細只收 until / sent / 認得的 reason",
      v.code === "KEY_CHANGE_VERIFY" && v.gate.until === UNTIL && v.gate.sent === false && v.gate.reason === "cooldown"
      && ["KEY_CHANGE_CODE_INVALID", "KEY_CHANGE_CODE_EXPIRED"].every((c) => M.interpret({ status: 403, body: { error_code: c, until: UNTIL } }).code === c)
      && lk.code === "VERIFY_LOCKED" && lk.gate.until === UNTIL && M.interpret({ status: 429, body: {} }).code === "RATE_LIMITED"
      && M.interpret({ status: 403, body: { error_code: "KEY_CHANGE_VERIFY", until: "nope", reason: "x " + SKEY } }).gate.until === null
      && M.interpret({ status: 403, body: { error_code: "KEY_CHANGE_VERIFY", reason: "weird" } }).gate.reason === null
      && M.interpret({ status: 403, body: { error_code: "OTHER" } }).code === "BAD_RESPONSE");
    t("關卡的代號都是 undelivered(api 在佔 request_id 之前就擋)",
      ["KEY_CHANGE_VERIFY", "KEY_CHANGE_CODE_INVALID", "KEY_CHANGE_CODE_EXPIRED", "VERIFY_LOCKED", "KEY_CHANGE_CHECK_UNAVAILABLE"].every((c) => M.KIND[c] === "undelivered"));
    let n = 0;
    const w = world({ cmdRes: () => (++n === 1 ? { status: 403, body: { error_code: "KEY_CHANGE_VERIFY", until: UNTIL, sent: true } } : queued()),
      ackRes: ackDone({ cmd: "credentials", result: { credentials: 2, binance: null } }) });
    const sec = { BINANCE_API_KEY: KEY, BINANCE_SECRET_KEY: SKEY };
    const r1 = await w.cmd.send("credentials", {}, sec, { lang: "zh" });
    const r2 = await w.cmd.send("credentials", {}, sec, { keyChangeCode: "123456", lang: "zh" });
    const b1 = w.posts[0].b, b2 = w.posts[1].b;
    t("關卡:第一趟沒帶碼、回 gate 明細;帶碼重送 body 多 key_change_code、request_id 換一顆;lang 只收 zh / en",
      !r1.ok && r1.error === "KEY_CHANGE_VERIFY" && r1.kind === "undelivered" && r1.gate.sent === true
      && !("key_change_code" in b1) && b1.lang === "zh" && b2.key_change_code === "123456" && b2.request_id !== b1.request_id && r2.ok
      && M.interpretConnect(r1, sec).code === "KEY_CHANGE_VERIFY" && M.interpretConnect(r1, sec).detail.until === UNTIL);
    const w2 = world({ ackRes: ackDone() });
    await w2.cmd.send("halt", {}, null, { keyChangeCode: "123456", lang: "zh" });
    await w2.cmd.send("credentials", {}, sec, { keyChangeCode: "12345x", lang: "fr" });
    t("關卡:碼與 lang 只隨 credentials／sinopac_pfx;形狀不對的碼、不認得的語言不送",
      !("key_change_code" in w2.posts[0].b) && !("lang" in w2.posts[0].b)
      && !("key_change_code" in w2.posts[2].b) && !("lang" in w2.posts[2].b));
    // 永豐的金鑰封在 sinopac_pfx 裡(api agent_command.KEY_BIND_COMMANDS):碼與 lang 隨它;拿公鑰的 sinopac_pfx_key、其他永豐指令不帶
    const w3 = world({ ackRes: ackDone() }), o3 = { keyChangeCode: "123456", lang: "en" };
    for (const c of ["sinopac_pfx", "sinopac_pfx_key", "sinopac_probe", "capital_pfx"]) await w3.cmd.send(c, {}, null, o3);
    const b3 = w3.posts.filter((p) => p.u.indexOf("/ack") < 0).map((p) => p.b);
    t("關卡:sinopac_pfx 帶碼與 lang(碼一樣要 6 碼);sinopac_pfx_key／sinopac_probe／capital_pfx 不帶;KEY_GATE_CMDS = api KEY_BIND_COMMANDS",
      b3.length === 4 && b3[0].cmd === "sinopac_pfx" && b3[0].key_change_code === "123456" && b3[0].lang === "en"
      && b3.slice(1).every((b) => !("key_change_code" in b) && !("lang" in b))
      && JSON.stringify(M.KEY_GATE_CMDS) === JSON.stringify(["credentials", "sinopac_pfx"]));
    const w4 = world({ ackRes: ackDone() });
    await w4.cmd.send("sinopac_pfx", {}, null, { keyChangeCode: "12345x", lang: "fr" });
    t("關卡:sinopac_pfx 形狀不對的碼、不認得的語言不送", !("key_change_code" in w4.posts[0].b) && !("lang" in w4.posts[0].b));
    const spH = (/handle\("sinopac-cloud-upload", \(_e, a, owner\) => \{[\s\S]*?\n    \}, spDenied\);/.exec(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")) || [""])[0];
    t("主行程 sinopac-cloud-upload:碼先過 KEY_CHANGE_CODE_RE 才往下交,lang 原樣給 cloudcmd 再驗",
      /const CC = require\("\.\/cloudcmd"\);/.test(spH) && /const code = CC\.KEY_CHANGE_CODE_RE\.test\(s\("keyChangeCode"\)\) \? s\("keyChangeCode"\) : null;/.test(spH)
      && /keyChangeCode: code, lang: s\("lang"\) \}, owner\)/.test(spH));
    const CCap = require("../shell/cloud_capital.js");
    const cap = CCap.createCapital({ send: async () => r1 });
    const sc = await cap.saveCreds({ id: "A123456789", pw: "pw1234" });
    t("雲端群益:關卡代號原樣、明細同連接框(畫面走同一套輸碼流程)", sc.code === "KEY_CHANGE_VERIFY" && sc.detail.until === UNTIL && sc.detail.sent === true);
    let seen = null; const cap2 = CCap.createCapital({ send: async (c, a, sx, o) => { seen = o; return r1; } });
    await cap2.saveCreds({ id: "A123456789", pw: "pw1234", keyChangeCode: "654321", lang: "en" });
    const mainSrc2 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    t("雲端群益:碼與語言交給 cloudCmd.send 的第四個參數(cloudcmd 再驗形狀、鑄新的 request_id)", seen && seen.keyChangeCode === "654321" && seen.lang === "en"
      && /send: \(cmd, args, secrets, o, owner\) => ownedSend\(owner\)\(cmd, cmd === "credentials_remove" \? \{ \.\.\.args, \.\.\.clearBookArg\(cloudHost\(\)\) \} : args, secrets, o\)/.test(mainSrc2)); }

  // ── 畫面:驗證碼那一步的狀態機(trade.js kcView／kcNext／kcStatusText,連接框與雲端群益共用)與雲端群益送出流程(capital.js capSaveCreds)──
  { const rd = (f) => fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", f), "utf8");
    const fn = (src, name) => { const i = src.indexOf((src.indexOf("async function " + name + "(") >= 0 ? "async " : "") + "function " + name + "("); return src.slice(i, src.indexOf("\n}", i) + 2); };
    const cst = (src, name) => { const m = new RegExp("^const " + name + " = [^\\n]*;$", "m").exec(src); return m ? m[0] : ""; };
    const T = { "cx.kc.until": "還沒有儲存。{t} 之後不用驗證碼。" };
    const tr = rd("trade.js");
    const ev = [];
    const K = new Function("ev", "T", "const t = (k) => T[k] || k; const trStamp = (x) => x; const kcTrack = (step) => ev.push(step);\n"
      + ["KC_GATE", "KC_REASON", "KC_TEXT", "kcStatusText", "kcUntil", "kcTitle", "kcSay", "kcReady"].map((n) => cst(tr, n)).join("\n") + "\n" + ["kcView", "kcNext", "kcStep"].map((n) => fn(tr, n)).join("\n") + "\n" + (/^function kcGo\([^\n]*$/m.exec(tr) || [""])[0]
      + "\nconst trEl = (tag, cls, txt) => { const n = { tag, cls: cls || \"\", kids: txt ? [txt] : [], attrs: {}, on: {}, classList: { add: (c) => { n.cls += \" \" + c; } }, appendChild(c) { n.kids.push(c); return c; }, append(...c) { n.kids.push(...c); }, setAttribute(k, x) { n.attrs[k] = x; }, addEventListener(k, f) { n.on[k] = f; } }; return n; };\nreturn { kcView, kcStatusText, kcNext, kcReady, kcTitle, kcSay, kcGo, kcStep };")(ev, T);
    const V = (code, detail, expired) => K.kcView({ code, detail: detail || {}, expired });
    const sent = V("KEY_CHANGE_VERIFY", { sent: true }), inv = K.kcView({ code: "KEY_CHANGE_CODE_INVALID" }, V("KEY_CHANGE_VERIFY", { sent: false, reason: "limited", until: "U" }));
    const lock = V("VERIFY_LOCKED", { until: "U" }), noMail = V("KEY_CHANGE_VERIFY", { sent: false, until: "U" });
    const failExp = V("KEY_CHANGE_VERIFY", { sent: false, reason: "send_failed", until: "U" }, true), spent = V("KEY_CHANGE_VERIFY", { sent: false, reason: "cooldown", until: "U" }, true), cool = V("KEY_CHANGE_VERIFY", { sent: false, reason: "cooldown", until: "U" });
    const limExp = V("KEY_CHANGE_VERIFY", { sent: false, reason: "limited", until: "U" }, true), resent = V("KEY_CHANGE_VERIFY", { sent: true }, true);
    t("kcView:寄出可輸、碼錯沿用上一句、鎖住與沒有 email 沒有碼可輸且帶時間句、紅短劃只有碼錯與鎖住",
      sent.status === "sent" && !sent.err && !sent.dead && !sent.until && inv.status === "limited" && inv.err === "invalid" && inv.until === "U"
      && lock.dead && lock.err === "locked" && lock.until === "U" && !lock.status && noMail.status === "noemail" && noMail.dead && noMail.until === "U" && !noMail.err
      && [V("KEY_CHANGE_VERIFY", { sent: false, reason: "limited" }), V("KEY_CHANGE_VERIFY", { sent: false, reason: "send_failed" }), noMail, cool, spent, resent].every((v) => !v.err));
    t("kcView:過期重寄成功是 resent;第一次開框就撞到冷卻是 cooldown、還能輸;過期後重寄才撞到是 spent、沒有碼可輸、不帶時間句;沒寄出、過期又達上限沒有碼可輸,帶時間句",
      resent.status === "resent" && !resent.dead && cool.status === "cooldown" && !cool.dead && !cool.until && spent.status === "spent" && spent.dead && !spent.until
      && failExp.status === "failed" && failExp.dead && failExp.until === "U" && limExp.status === "expired" && limExp.dead && limExp.until === "U" && K.kcStatusText(lock) === "");
    // 畫面:一句 → 欄位 → 最多一行;沒有碼可輸的四種不畫欄位、〔確認〕藏起來、標題換「無法驗證」
    const draw = (v) => K.kcStep({ code: "", view: v }, false, () => {}, () => {}), txt = (n) => (typeof n === "string" ? n : n.kids.map(txt).join("")), box = (w) => w.kids.find((n) => n.tag === "input");
    const lim = V("KEY_CHANGE_VERIFY", { sent: false, reason: "limited", until: "U" }), at = "還沒有儲存。U 之後不用驗證碼。";
    t("kcStep:能輸的五種都有欄位、最多兩行字;碼錯時下面那行是錯誤,不再疊時間句",
      [[sent, "cx.kc.sent"], [resent, "cx.kc.resent"], [cool, "cx.kc.cooldown"], [lim, "cx.kc.limited|" + at], [inv, "cx.kc.limited|cx.kc.invalid"]].every(([v, want]) => { const w = draw(v); return !!box(w) && w.kids.filter((n) => n.tag === "p").map(txt).join("|") === want && w.kids.indexOf(box(w)) === 1; }));
    t("kcStep:沒有碼可輸的四種不畫欄位,一句加時間句;只有鎖住那句帶紅短劃",
      [[failExp, "cx.kc.failed"], [noMail, "cx.kc.noemail"], [limExp, "cx.kc.expired"], [lock, "cx.kc.locked"]].every(([v, want]) => { const w = draw(v); return !box(w) && w.kids.map(txt).join("|") === want + "|" + at && /plan-err/.test(w.kids[0].cls) === (v === lock); }));
    { const w = draw(spent); t("kcStep:剛失效還要等 30 秒 → 只有那一句,沒有欄位、時間句、紅短劃", !box(w) && w.kids.map(txt).join("|") === "cx.kc.spent" && !/plan-err/.test(w.kids[0].cls)); }
    { const i = box(draw(sent)), e = box(draw(inv)); t("欄位名不印:名稱用框標題、說明用上面那句與下面那行;碼錯標 aria-invalid;一格、收單次驗證碼的自動填入",
      i.attrs["aria-labelledby"] === "cx-title" && i.attrs["aria-describedby"] === "cx-kc-say cx-kc-note" && !i.attrs["aria-invalid"] && e.attrs["aria-invalid"] === "true" && i.maxLength === 6 && i.autocomplete === "one-time-code" && !/cx\.kc\.(why|label)/.test(tr)); }
    { const go = () => { const g = { hidden: false, cls: {}, setAttribute() {}, classList: { toggle: (c, on) => { g.cls[c] = on; } } }; return g; }, a = go(), b = go(), c = go(); c.hidden = true;
      K.kcGo(a, { code: "", view: sent }, false); K.kcGo(b, { code: "", view: spent }, false); K.kcGo(c, null, false);
      t("〔確認〕:沒有碼可輸就藏起來;標題換「無法驗證」;不在這一步不動它", a.hidden === false && a.cls["is-lock"] === true && b.hidden === true && c.hidden === true && K.kcTitle({ view: sent }) === "cx.kc.title" && [failExp, noMail, limExp, lock, spent].every((v) => K.kcTitle({ view: v }) === "cx.kc.dead_title")
        && /go\.hidden = kc \? kc\.view\.dead : !picked;/.test(tr) && /\$\("cx-title"\)\.textContent = kc \? kcTitle\(kc\) :/.test(tr) && /\$\("cx-title"\)\.textContent = CAP\.kc \? kcTitle\(CAP\.kc\) :/.test(rd("capital.js"))); }
    { const css = rd("trade.css"); t("框:只有這一步縮到 360,目的地那行收掉;欄位一格 44 高、mono 20",
      /\.cx-modal:has\(\.cx-kc-step\) \{ width: min\(360px, 92vw\); \}/.test(css) && /\.cx-modal:has\(\.cx-kc-step\) \.del-where \{ display: none; \}/.test(css) && /\.f-input\.cx-kc-in \{ height: 44px;[^}]*font-family: var\(--font-mono\); font-size: 20px; letter-spacing: \.4em; text-align: center; border-radius: var\(--radius-md\); \}/.test(css)); }
    let kc = K.kcNext(null, { code: "KEY_CHANGE_VERIFY", detail: { sent: true } }); const shown = !!kc && kc.code === "" && ev.join() === "shown";
    kc.code = "111111"; kc = K.kcNext(kc, { code: "KEY_CHANGE_CODE_INVALID" });
    const und = K.kcNext({ code: "123456", view: sent }, { code: "UNDELIVERED" }), passed = K.kcNext({ code: "123456", view: sent }, { code: "REJECTED" }), none = K.kcNext(null, { code: "OK" });
    const locked = K.kcNext({ code: "", view: sent }, { code: "VERIFY_LOCKED", detail: {} });
    t("kcNext:要碼出現(shown 一次)、錯碼清空不重送 shown、鎖住留在這一步(dead,送 locked)、其他退回表單;沒送到不算 ok、過了關卡送 ok、沒在驗證的成功不送",
      shown && kc.code === "" && kc.view.err === "invalid" && und === null && passed === null && none === null && locked && locked.view.dead && ev.join() === "shown,ok,locked");
    t("kcReady:滿 6 位數字、不在死路才能按", K.kcReady({ code: "123456", view: sent }) && !K.kcReady({ code: "12345", view: sent }) && !K.kcReady({ code: "123456", view: lock }) && !K.kcReady(null));
    // capSaveCreds:錯碼留在這一步重輸、過期不帶碼再送一次、每趟都經主行程(主行程鑄新的 request_id)、通過送 ok、then 記在這一步給「確認」用
    const q = [], calls = [], said = []; let CAP = { kc: { code: "", view: sent }, id: "A123456789", pw: "pw", busy: false, msg: null };
    const window = { blave: { capitalCreds: async (id, pw, o) => { calls.push(o.keyChangeCode || null); return q.shift(); } } };   // eslint-disable-line no-unused-vars
    const CXF = { own: 1 }, TR_BAGS = { cloud: {} }, cxLost = () => false, trSameOwner = () => true;   // eslint-disable-line no-unused-vars -- 換人那幾條在 check_shell_owner_check.js
    const capDown = () => false, capCC = () => null, capPaint = () => {}, kcFocus = () => {}, capTrack = () => {}, srSay = (x) => said.push(x), kcSay = (v) => v.status || v.err;   // eslint-disable-line no-unused-vars
    const LANG = "zh", kcNext = K.kcNext, kcReady = K.kcReady;   // eslint-disable-line no-unused-vars
    const capSaveCreds = eval("(" + fn(rd("capital.js"), "capSaveCreds") + ")");
    ev.length = 0;
    CAP.kc.code = "12"; const r0 = await capSaveCreds();
    const then = async () => {};
    q.push({ code: "KEY_CHANGE_CODE_INVALID", detail: {} }); CAP.kc.code = "111111"; await capSaveCreds(then);
    const afterInvalid = CAP.kc && CAP.kc.code === "" && CAP.kc.view.err === "invalid" && CAP.kc.then === then && CAP.msg === null;
    q.push({ code: "KEY_CHANGE_CODE_EXPIRED", detail: {} }, { code: "KEY_CHANGE_VERIFY", detail: { sent: true } }); CAP.kc.code = "222222"; await capSaveCreds(then);
    const afterExpired = !!CAP.kc && CAP.kc.view.status === "resent";
    q.push({ code: "OK" }); CAP.kc.code = "333333"; CAP.unlockUsed = CAP.unlockOpened = true; const ok = await capSaveCreds(then); t("重存帳密:解鎖那兩個記號一起清,再被鎖時主鈕先是〔到群益解鎖〕", CAP.unlockUsed === false && CAP.unlockOpened === false);
    t("capSaveCreds:碼沒滿 6 位不送、錯碼留在這一步、過期自動不帶碼再送、通過收起並送 ok",
      r0 === false && CAP.kc === null && ok === true && afterInvalid && afterExpired && JSON.stringify(calls) === JSON.stringify(["111111", "222222", null, "333333"]) && ev.join() === "ok");
    // 送碼途中按了取消(CAP.kc 被清掉):沒過的結果不上畫面、不重開這一步
    CAP.kc = { code: "444444", view: sent }; q.push({ code: "KEY_CHANGE_CODE_INVALID", detail: {} });
    const pend = capSaveCreds(then); CAP.kc = null; await pend;
    t("capSaveCreds:送碼途中退回表單,關卡回應不重開這一步", CAP.kc === null && CAP.msg === null);
    // 雲端永豐 spcGo(renderer/sinopac.js):同 capSaveCreds 的關卡流程——擋下換驗證碼那一步(表單五格照舊留著)、錯碼留在這一步、
    // 碼過期(含帶碼那趟主機回 KEY_EXPIRED、重試撞到用掉的碼)不帶碼整包再送一次、通過收起並送 ok、等回報的 cert;拿公鑰失敗不記 ok
    { const q2 = [], up = [], said2 = [];
      let SP = { kc: null, busy: false, msg: null, apiKey: "AK", secret: "SK", id: "A123456789", caPw: "", capw: false, fix: null, info: {}, awaitCert: null };
      const window = { blave: { sinopacCloudUpload: async (a) => { up.push(a.keyChangeCode || null); if (a.lang !== "zh" || a.apiKey !== "AK" || a.personId !== "A123456789") up.push("BAD"); return q2.shift(); } } };   // eslint-disable-line no-unused-vars
      const spDown = () => false, spFormReady = () => true, spPaint = () => {}, spCloud = () => true, spBurst = () => {}, spTrack = () => {}, spMsgPlace = () => "frame";   // eslint-disable-line no-unused-vars
      const kcFocus = () => {}, srSay = (x) => said2.push(x), kcSay = (v) => v.status || v.err, LANG = "zh", kcNext = K.kcNext, kcReady = K.kcReady;   // eslint-disable-line no-unused-vars
      const $ = (id) => (id === "cx-scrim" ? { hidden: false } : null);   // eslint-disable-line no-unused-vars
      const spcGo = eval("(" + fn(rd("sinopac.js"), "spcGo") + ")"), code = (c) => { if (SP.kc) SP.kc.code = c; };
      ev.length = 0;
      q2.push({ code: "KEY_CHANGE_VERIFY", detail: { sent: true }, fromPfx: true }); await spcGo();
      const gated = !!SP.kc && SP.kc.view.status === "sent" && !SP.busy && SP.msg === null && SP.apiKey === "AK" && SP.id === "A123456789" && ev.join() === "shown";
      code("12"); await spcGo(); const short = up.length === 1;
      q2.push({ code: "KEY_CHANGE_CODE_INVALID", detail: {}, fromPfx: true }); code("111111"); await spcGo();
      const inval = !!SP.kc && SP.kc.code === "" && SP.kc.view.err === "invalid";
      q2.push({ code: "KEY_CHANGE_CODE_EXPIRED", detail: {}, fromPfx: true }, { code: "KEY_CHANGE_VERIFY", detail: { sent: true }, fromPfx: true }); code("222222"); await spcGo();
      const resent = !!SP.kc && SP.kc.view.status === "resent";
      q2.push({ code: "SENT", fromPfx: true }); code("333333"); await spcGo();
      t("spcGo(雲端永豐):關卡擋下換驗證碼那一步且表單留著、碼沒滿 6 位不送、錯碼留在這一步、過期不帶碼整包再送、通過收起送 ok 並等回報的 cert",
        gated && short && inval && resent && SP.kc === null && !!SP.awaitCert && SP.busy === true && SP.apiKey === "AK"
        && JSON.stringify(up) === JSON.stringify([null, "111111", "222222", null, "333333"]) && ev.join() === "shown,ok");
      SP = Object.assign(SP, { kc: { code: "444444", view: K.kcView({ code: "KEY_CHANGE_VERIFY", detail: { sent: true } }) }, busy: false, awaitCert: null });
      ev.length = 0; q2.push({ code: "UNDELIVERED", error: "OFFLINE" }); await spcGo();
      t("spcGo:拿公鑰那一步就失敗(沒 fromPfx)= 碼沒用到,退回表單講錯、不記 ok", SP.kc === null && SP.msg && SP.msg.code === "UNDELIVERED" && ev.length === 0);
      SP.kc = { code: "555555", view: K.kcView({ code: "KEY_CHANGE_VERIFY", detail: { sent: true } }) }; SP.msg = null;
      q2.push({ code: "KEY_CHANGE_CODE_INVALID", detail: {}, fromPfx: true });
      const pend = spcGo(); SP.kc = null; await pend;
      t("spcGo:送碼途中退回表單,關卡回應不重開這一步", SP.kc === null && SP.msg === null && SP.busy === false);
      // 等回應的時候關框再開(spForget 換掉整個 SP):上一個框的關卡回應不寫進新開的框,過期也不替新框重送
      const fresh = () => ({ kc: null, busy: false, msg: null, apiKey: "", secret: "", id: "", caPw: "", capw: false, fix: null, info: {}, awaitCert: null });
      Object.assign(SP, { kc: null, busy: false, msg: null, awaitCert: null }); ev.length = 0; up.length = 0;
      q2.push({ code: "KEY_CHANGE_VERIFY", detail: { sent: true }, fromPfx: true });
      const p1 = spcGo(); SP = fresh(); await p1; const reopened = SP;
      SP = Object.assign(fresh(), { apiKey: "AK", secret: "SK", id: "A123456789", kc: { code: "666666", view: K.kcView({ code: "KEY_CHANGE_VERIFY", detail: { sent: true } }) } });
      q2.push({ code: "KEY_CHANGE_CODE_EXPIRED", detail: {}, fromPfx: true }, { code: "KEY_CHANGE_VERIFY", detail: { sent: true }, fromPfx: true });
      const p2 = spcGo(); SP = fresh(); await p2;
      t("spcGo:等回應時關框再開,新框不跳驗證碼那一步、不轉圈、不記 shown;過期那一趟不替新框重送",
        reopened.kc === null && reopened.busy === false && reopened.awaitCert === null && SP.kc === null && SP.busy === false
        && ev.length === 0 && JSON.stringify(up) === JSON.stringify([null, "666666"]));
      q2.length = 0; } }

  // ── host_owner:畫面以為在操作哪一台(輪到自己、guard 過了才問)──
  { const w = world({ ackRes: () => ackDone() }), log = []; const o = (v, g) => ({ guard: () => { log.push("guard"); return g !== false; }, host: () => { log.push("host"); return v; } });
    await w.cmd.send("halt", {}, null, o("self")); await w.cmd.send("halt", {}, null, o(5)); await w.cmd.send("halt", {}, null, o(null)); await w.cmd.send("halt", {}); await w.cmd.send("halt", {}, null, o(5, false));
    const b = w.posts.filter((x) => x.u.indexOf("/ack") < 0).map((x) => ("host_owner" in x.b ? x.b.host_owner : "none"));
    t("host_owner:自己的 self、團隊主機帶擁有者 uid、說不準不帶、沒給就不帶;guard 沒過不問", JSON.stringify(b) === '["self",5,"none","none"]' && log.join() === "guard,host,guard,host,guard,host,guard"); }
  { const w = world({ cmdRes: { status: 409, body: { error_code: "HOST_CHANGED" } } }), r = await w.cmd.send("halt", {}, null, { guard: () => true, host: () => "self" });
    t("api 說主機換了 → OWNER_CHANGED、確定沒送出、不去問 ack,moved 讓主行程先換信封", r.ok === false && r.error === "OWNER_CHANGED" && r.kind === "undelivered" && r.moved === true && w.posts.length === 1); }

  // ── 原文:不 require electron、不 log、不落地 ──
  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "cloudcmd.js"), "utf8");
  const code = src.replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
  t("這個檔不 require electron / fs、不寫檔、不 log(body 裡有金鑰與兩顆憑證)",
    !/require\("electron"\)|require\("fs"\)/.test(code) && !/console\.|writeFile|appendFile/.test(code));
  t("打包清單帶 cloudcmd.js(S2 接線後沒有它,發佈版一 require 就整個當掉)",
    /"cloudcmd\.js"/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "electron-builder.config.js"), "utf8")));
  // ── 窗過了之後再問一次(暫停、平倉一直沒有回條) ──
  { const ask = async (ackRes, o = {}) => { const w = world({ ackRes, ...o }); return [await w.cmd.ackOf(o.id || QID), w]; };
    const pend = (b) => ({ status: 200, body: { status: "pending", ...b } });
    const got = []; for (const r of [pend(), pend({ gave_up: true }), pend({ gave_up: "yes" }), ackDone(), ackDone({ ok: false, error: "no" }), { status: 401, body: {} }, { status: 500, body: {} }, "throw"]) got.push((await ask(r))[0]);
    t("ackOf:還在等、放棄了、回條到了(收下與沒收下);問不到、憑證不認、gave_up 不是 true 都不當成放棄", JSON.stringify(got) === JSON.stringify([{ state: "pending" }, { state: "gave_up" }, { state: "pending" },
      { state: "done", ok: true, result: { halted: true } }, { state: "done", ok: false, error: "no" }, null, null, null]), JSON.stringify(got));
    const [r1, w1] = await ask(ackDone()), [r2, w2] = await ask(ackDone(), { id: "../x" }), [r3, w3] = await ask(ackDone(), { creds: null });
    t("ackOf:只 POST 回條那一支、只問一次、body 恰為 token / app_secret / id;id 形狀不對、沒登入不打網路", !!r1 && w1.posts.length === 1 && w1.posts[0].u === "https://x" + "/oauth/desktop/cloud/command/ack"
      && JSON.stringify(Object.keys(w1.posts[0].b).sort()) === '["app_secret","id","token"]' && r2 === null && !w2.posts.length && r3 === null && !w3.posts.length);
    const w4 = world({ ackRes: ackDone() }); w4.onPost = async () => { w4.cmd.reset(); };
    t("ackOf:問的時候登出了,回來的不算數", (await w4.cmd.ackOf(QID)) === null); }
  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
