// Hyperliquid 連接,主行程這一側(shell/hyperliquid_local.js)+ daemon.js 的 hyperliquid_local 那道閘。
// 假 daemon 照 spec hyperliquid-trading §26.2-f 的形狀、假 api 照 §26.2-c。不起 Electron、不連網、不簽任何東西;私鑰是固定的假值。
//   1. 封裝:info／AAD／op 鍵名／上限跟 runtime/hyperliquid_connect.py 同一組(那支不在這棵樹上時講出來);換一把 secret 打不開
//   2. 這台電腦:keygen → /pending → 開簽章頁 → status store → 存好讀得回來 → 才送 stored → 回報 bound;存不了就不送 stored
//   3. 驗證碼關卡:帶碼重送沿用同一把;api 不收就不開頁
//   4. 拒收、過期、daemon 在 stored 之後重啟、連按兩次
//   5. 補交:一次啟動交一次;記錄收斂;丟掉的條件;私鑰不見要看得出來
//   6. 替雲端:同一顆 request_id 重問、碼照抄
//   8. Blave 費:讀、開授權頁、按 ✕
//   7. 任何回給畫面的、寫 log 的、送 api 的都沒有私鑰
// 跑法:node tests/check_shell_hyperliquid_local.js
const fs = require("fs"), os = require("os"), path = require("path");
const H = require("../shell/hyperliquid_local"), D = require("../shell/daemon");
process.on("beforeExit", () => { console.log("FAIL  非同步測試沒有跑到結尾"); process.exit(1); });
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const J = JSON.stringify, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f) => { for (let i = 0; i < 400; i++) { if (f()) return true; await sleep(5); } return false; };
const SECRET = "s".repeat(64), addr = (c) => "0x" + c.repeat(40), key = (c) => "0x" + c.repeat(64);

function rig(o = {}) {
  const dir = o.dir || fs.mkdtempSync(path.join(os.tmpdir(), "hl-local-"));
  const R = { dir, order: [], posts: [], opened: [], logs: [], outs: [], clock: 1e12, started: 1, n: 0, secret: SECRET, alive: true, report: {}, login: true, canSeal: true, failWrite: false, canAdd: async () => true,
    status: () => ({ phase: "pending" }), stored: () => ({ ok: true, result: { phase: "bound", account: "hyperliquid" } }), secrets: () => ({ ok: true, result: { secrets: 1, refused: 0 } }),
    api: (u, b) => ({ status: 200, body: b.pending_id ? { ok: true } : { pending_id: "p".repeat(32), network: "testnet" } }) };
  R.agent = () => addr("abcdef"[R.n - 1]); R.key = () => key(String(R.n));
  const host = {
    status: () => ({ alive: R.alive, startedAt: R.started, report: R.report }),
    sealHyperliquid: (x) => H.sealFor(R.secret, x), openHyperliquid: (b) => H.openFor(R.secret, b),
    send: async (cmd, a, opt) => {
      if (cmd !== "hyperliquid_local" || !opt || opt.trusted !== true || !D.argsOk(cmd, a, true)) throw new Error("daemon.js would refuse this: " + J(a));
      R.order.push(a.op);
      if (a.op === "keygen") { if (R.keygenErr) return { ok: false, error: R.keygenErr }; R.n++; R.kgAccount = a.account; R.kgArgs = a;
        return { ok: true, result: { phase: "pending", account: a.account, agent_address: R.agent(), agent_name: "blave-ab12-a", valid_until: 1e12 + 1, expires_in: 1800, network: "testnet", short: "ab12", ...R.ackMore } }; }
      if (a.op === "status") { const s = R.status(a.agent_address); return s.error ? { ok: false, error: s.error } : { ok: true, result: s }; }
      if (a.op === "stored") { R.fileAtStored = fs.existsSync(path.join(dir, "hyperliquid.bin")); return R.stored(a.agent_address); }
      R.handed = a.sealed.map((b) => H.openFor(R.secret, b)); return R.secrets(a);
    } };
  const enc = (v) => Buffer.from("X" + Buffer.from(v).toString("base64").split("").reverse().join(""));
  const hl = H.createHyperliquid({ userData: dir, apiBase: "https://api.test", pollMs: 1, feeWaitMs: 40, canAdd: () => R.canAdd(), now: () => R.clock, host: () => (R.noHost ? null : host),
    seal: { available: () => R.canSeal, encrypt: (v) => { if (R.failWrite) throw new Error("x"); return enc(v); }, decrypt: (b) => { if (R.noDecrypt || /^Xgarbage/.test(b.toString())) throw new Error("x"); return Buffer.from(b.toString().slice(1).split("").reverse().join(""), "base64").toString(); } },
    creds: () => (R.login ? { token: "tok", appSecret: "sec", who: R.who || "w" } : null), log: (m) => R.logs.push(m), open: (u) => R.opened.push(u),
    post: async (u, b) => { R.posts.push([u.replace("https://api.test", ""), b]); const r = R.api(u, b); if (!r) throw new Error("offline"); return r; } });
  R.hl = hl;
  R.connect = async (a) => { const r = await hl.connect({ env: "local", account: "new", lang: "zh", guard: () => true, ...a }); R.outs.push(r); return r; };
  R.phase = (p) => until(() => { const s = hl.state(); R.outs.push(s); return s.phase === p; });
  R.store = () => ({ phase: "store", sealed: H.sealFor(R.secret, { agent: R.agent(), secret: R.key() }) });
  R.keys = () => hl._load().keys;
  rigs.push(R); return R;
}
const rigs = [];

(async () => {
  // ── 1 ──
  const b = H.sealFor(SECRET, { agent: addr("a"), secret: key("1") });
  ok("1 封了打得開;換一把 secret、改一個 byte、別家的密文都打不開", J(H.openFor(SECRET, b)) === J({ agent: addr("a"), secret: key("1") }) && H.openFor("t".repeat(64), b) === null
    && H.openFor(SECRET, (b[20] === "A" ? b.slice(0, 20) + "B" : b.slice(0, 20) + "A") + b.slice(21)) === null
    && H.openFor(SECRET, require("../shell/sinopac_local").sealFor(SECRET, { agent: addr("a"), secret: key("1") })) === null && H.openFor(SECRET, H.sealFor(SECRET, { agent: "x", secret: key("1") })) === null);
  ok("1 密文裡找不到明文", !Buffer.from(b, "base64").toString("latin1").includes("1111111111"));
  const rtFile = path.join(process.env.BLAVE_HL_RUNTIME_DIR || path.join(__dirname, "..", "runtime"), "hyperliquid_connect.py");
  if (!fs.existsSync(rtFile)) console.log("SKIP  1 runtime/hyperliquid_connect.py 不在這棵樹上(int/026-hl 還沒合):常數沒有跟機器端比對。BLAVE_HL_RUNTIME_DIR 可以指過去");
  else {
    const rt = fs.readFileSync(rtFile, "utf8"), num = (n) => Number((new RegExp("^" + n + " = (\\d+)", "m").exec(rt) || [])[1]);
    ok("1 info／AAD／上限跟 runtime 同一組", rt.includes('_SEAL_INFO = b"' + H.SEAL_INFO + '"') && rt.includes('_SEAL_AAD = b"' + H.SEAL_AAD + '"') && num("SEALED_MAX") === H.SEALED_MAX && num("SEALED_MAX_CHARS") === 4096);
    ok("1 四個 op 的鍵跟 runtime LOCAL_OPS 同一組", /LOCAL_OPS = \{"keygen": \{"op", "account", "purpose"(?:, "can_add")?\}, "status": \{"op", "agent_address"\},\s*"stored": \{"op", "agent_address"\}, "secrets": \{"op", "sealed"\}\}/.test(rt));
  }
  const kg = { op: "keygen", account: "new", purpose: "bind", can_add: false }, { can_add: _c, ...kr } = kg;
  ok("1 daemon.js:只有主行程送得出;畫面那條與沒標 trusted 的都擋", D.MAIN_ONLY_COMMANDS.has("hyperliquid_local") && !D.UI_COMMANDS.has("hyperliquid_local") && D.argsOk("hyperliquid_local", kg, true) && !D.argsOk("hyperliquid_local", kg));
  ok("1 形狀不對擋:別家帳戶、撤銷、多一個鍵、大寫地址、空清單、九把、不是 base64", [{ ...kr, account: "binance" }, { ...kr, account: "hyperliquid__a1x" }, { ...kg, purpose: "revoke" }, { ...kg, x: 1 }, kr, { ...kg, can_add: "true" }, { ...kg, account: "hyperliquid" }, { op: "status", agent_address: addr("A") },
    { op: "stored" }, { op: "secrets", sealed: [] }, { op: "secrets", sealed: Array(9).fill(b) }, { op: "secrets", sealed: ["{}"] }, { op: "revoke" }].every((a) => !D.argsOk("hyperliquid_local", a, true)));
  ok("1 續期不帶 can_add,新增一定帶", D.argsOk("hyperliquid_local", { ...kr, account: "hyperliquid__a2" }, true) && D.argsOk("hyperliquid_local", { ...kg, can_add: true }, true));
  { const got = async (canAdd, account) => { const R = rig(); R.canAdd = canAdd; await R.connect({ account: account || "new" }); return R.kgArgs; };
    ok("1 can_add 照 api 的名單,問不到、不是 true 都送 false;續期不問", (await got(async () => true)).can_add === true && (await got(async () => { throw new Error("x"); })).can_add === false && (await got(async () => "yes")).can_add === false && (await got(async () => null)).can_add === false
      && !("can_add" in (await got(async () => { throw new Error("asked"); }, "hyperliquid"))));
    { const say = async (canAdd) => { const R = rig(); R.canAdd = canAdd; R.keygenErr = "SINGLE_ONLY"; return (await R.connect()).code; };
      ok("1 機器說只能連一個:名單真的說不行才照講,問不到就講連不上", (await say(async () => false)) === "SINGLE_ONLY" && (await say(async () => null)) === "OFFLINE" && (await say(async () => { throw new Error("x"); })) === "OFFLINE"); }
    { const go = async (canAdd, venues) => { const R = rig(); R.canAdd = canAdd; R.report = { venues }; const r = await R.connect({ account: "new" }); return [r.code, !!R.kgArgs]; }, paper = { paper: { credentials: true } };
      ok("1 只連著模擬:名單沒問到就不產生錢包(連上會不會取代模擬講不準);問到了照走", (await go(async () => null, paper)).join() === "OFFLINE,false" && (await go(async () => false, paper))[1] === true && (await go(async () => true, paper))[1] === true && (await go(async () => null, {}))[1] === true); }
    const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"); ok("1 名單的答案由主行程問,畫面交不進來", /canAdd: async \(\) => \{ const b = await accountStatus\(\); return b \? b\.can_add_local === true : null; \},/.test(mainSrc));
    const R = rig(); R.api = () => ({ status: 409, body: { error_code: "OTHER_ACCOUNT_BOUND", venue: "binance" } }); const a = await R.connect({ env: "cloud" }); R.api = () => ({ status: 409, body: { error_code: "OTHER_ACCOUNT_BOUND", venue: "<b>" } });
    ok("1 雲端已綁別家:代碼與那一家帶給畫面,形狀不對的不帶", J(a) === J({ code: "OTHER_ACCOUNT_BOUND", detail: { venue: "binance" } }) && J(await R.connect({ env: "cloud" })) === J({ code: "OTHER_ACCOUNT_BOUND", detail: {} }), a); }
  ok("1 沒有貼金鑰這條路:trusted 的 credentials 也不收;解除綁定拿得掉", !D.argsOk("credentials", { env: { HYPERLIQUID_API_KEY: addr("a"), HYPERLIQUID_SECRET_KEY: key("1") } }, true)
    && D.argsOk("credentials_remove", { env: ["hyperliquid_api_key", "hyperliquid_secret_key"] }));

  // ── 2 ──
  { const R = rig(); R.report = { hl_addresses: { network: "testnet", accounts: {}, local: [] } };
    const r = await R.connect();
    ok("2 按下去:keygen 帶 new、交 api 公開地址、開簽章頁", r.code === "OK" && R.kgAccount === "new" && R.posts[0][0] === "/oauth/desktop/hyperliquid/pending"
      && J(R.opened) === J(["https://blave.org/agent/zh/hyperliquid/connect?p=" + "p".repeat(32) + "&net=testnet"]), [r, R.opened]);
    const p0 = R.posts[0][1], allowed = ["phase", "account", "agent_address", "agent_name", "valid_until", "network", "hl_addresses", "lang", "purpose", "expires_in", "short", "token", "app_secret"];
    ok("2 第一則只有契約那幾欄(api LOCAL_BODY_KEYS),沒有 pending_id", J(Object.keys(p0).sort()) === J(allowed.sort()) && p0.phase === "pending" && p0.agent_address === addr("a"), Object.keys(p0));
    await sleep(20); ok("2 還沒簽:一直問,不存、不送 stored", R.order.filter((x) => x === "status").length > 1 && !R.order.includes("stored") && !fs.existsSync(path.join(R.dir, "hyperliquid.bin")));
    ok("2 〔重新打開〕開同一頁", R.hl.reopen("local") === true && R.opened.length === 2 && R.opened[0] === R.opened[1]);
    R.status = () => R.store();
    ok("2 簽完 → bound,帶帳戶 id", await R.phase("bound") && R.hl.state().account === "hyperliquid");
    ok("2 送 stored 的那一刻檔案已經在了", R.fileAtStored === true && R.order.filter((x) => x === "stored").length === 1);
    ok("2 存下來的是那一把、記著帳戶;檔案權限 0600、裡面沒有明文", J(R.keys()) === J({ [addr("a")]: { secret: key("1"), account: "hyperliquid", at: 1e12 } }) && (process.platform === "win32" || (fs.statSync(path.join(R.dir, "hyperliquid.bin")).mode & 0o777) === 0o600)
      && !fs.readFileSync(path.join(R.dir, "hyperliquid.bin"), "utf8").includes("1111111111"));
    await until(() => R.posts.length === 2);
    ok("2 結果用同一個 pending_id 回報", J(Object.keys(R.posts[1][1]).sort()) === J(["account", "agent_address", "app_secret", "pending_id", "phase", "token"]) && R.posts[1][1].phase === "bound" && R.posts[1][1].pending_id === "p".repeat(32), R.posts[1]);
    ok("2 綁好之後〔重新打開〕沒有作用", R.hl.reopen("local") === false);
    // 續期
    ok("2 機器沒說續期哪一種帳戶模式都收 → 第一則不帶那格", !("renew_any_mode" in p0));
    R.ackMore = { renew_any_mode: true };
    R.status = () => R.store(); await R.connect({ account: "hyperliquid" }); await R.phase("bound");
    ok("2 …機器說了 → 第一則帶 renew_any_mode(簽章頁照它放行)", R.posts.filter((x) => x[1].phase === "pending").pop()[1].renew_any_mode === true);
    ok("2 續期帶原本的帳戶;綁好後舊那把丟掉", R.kgAccount === "hyperliquid" && J(Object.keys(R.keys())) === J([addr("b")]), Object.keys(R.keys())); }
  { const R = rig(); R.failWrite = true; R.status = () => R.store(); await R.connect(); await sleep(30);
    ok("2 寫不進去:不送 stored、還在等", !R.order.includes("stored") && R.hl.state().phase === "waiting" && R.logs.length > 0);
    R.failWrite = false; ok("2 寫得進去了就接上", await R.phase("bound")); }
  { const R = rig(); R.noDecrypt = true; R.status = () => R.store(); await R.connect(); await sleep(30);
    ok("2 寫了讀不回來:不送 stored", !R.order.includes("stored") && R.hl.state().phase === "waiting"); R.noDecrypt = false; await R.phase("bound"); }
  { const R = rig(); let n = 0; R.status = () => R.store(); R.stored = () => (++n < 3 ? { ok: false, error: "ValueError: UNKNOWN: not saved this time (OSError) — send stored again" } : { ok: true, result: { phase: "bound", account: "hyperliquid" } });
    await R.connect(); ok("2 stored 這次沒成:再送,不當成失敗", await R.phase("bound") && n === 3); }
  { const R = rig(); R.status = () => ({ phase: "store", sealed: H.sealFor(R.secret, { agent: addr("f"), secret: key("9") }) }); await R.connect(); await sleep(20);
    ok("2 封包裡的地址不是這一把:不存", !R.order.includes("stored") && !Object.keys(R.keys()).length); }
  { const R = rig(); R.canSeal = false; ok("2 加密儲存不能用:不產生錢包", (await R.connect()).code === "NO_SEAL" && !R.order.length);
    R.canSeal = true; R.login = false; ok("2 沒登入:不產生錢包", (await R.connect()).code === "NO_LOGIN" && !R.order.length);
    R.login = true; ok("2 形狀不對的帳戶不送", (await R.connect({ account: "binance" })).code === "BAD_ARGS" && !R.order.length); }

  // ── 3 ──
  { const R = rig(), gate = { status: 403, body: { error_code: "KEY_CHANGE_VERIFY", sent: true, until: "2026-12-23T00:00:00Z" } }; R.api = () => gate;
    const r = await R.connect();
    ok("3 關卡擋下:代號與明細照給、不開頁、不輪詢", r.code === "KEY_CHANGE_VERIFY" && r.detail.sent === true && !R.opened.length && !R.order.includes("status"), r);
    R.api = (u, b) => ({ status: 200, body: { pending_id: "p".repeat(32), network: "testnet" } }); R.clock += 60000;
    const r2 = await R.connect({ code: "123456" });
    ok("3 帶碼重送:同一把、剩下的時間扣掉", r2.code === "OK" && R.n === 1 && R.posts[1][1].key_change_code === "123456" && R.posts[1][1].agent_address === addr("a") && R.posts[1][1].expires_in === 1740, R.posts[1]); }
  { const R = rig(); R.api = () => ({ status: 403, body: { error_code: "UNAVAILABLE" } }); ok("3 還沒開放", (await R.connect()).code === "UNAVAILABLE" && !R.opened.length);
  { const R = rig(); R.api = () => ({ status: 409, body: { error_code: "EMAIL_REQUIRED" } }); ok("3 帳號沒有信箱:兩條路都把代碼帶給畫面,不開頁面", (await R.connect()).code === "EMAIL_REQUIRED" && (await R.connect({ env: "cloud" })).code === "EMAIL_REQUIRED" && !R.opened.length); }
    R.api = () => ({ status: 409, body: { error_code: "NETWORK_MISMATCH" } }); ok("3 網路對不上照碼往上", (await R.connect()).code === "NETWORK_MISMATCH" && !R.opened.length);
    R.api = () => ({ status: 200, body: { pending_id: "../x?y", network: "testnet" } }); ok("3 看不懂的 pending_id 不開頁", (await R.connect()).code !== "OK" && !R.opened.length);
    R.api = () => ({ status: 200, body: { pending_id: "p".repeat(32), network: "mainnet" } }); ok("3 api 說的網路跟錢包的不同:不開頁", (await R.connect()).code === "NETWORK_MISMATCH" && !R.opened.length);
    R.api = () => null; ok("3 連不上 api", (await R.connect()).code === "OFFLINE" && !R.opened.length); }

  // ── 4 ──
  { const R = rig(); R.keygenErr = "ValueError: SINGLE_ONLY: this machine keeps one exchange account in this version"; const r = await R.connect();
    ok("4 機器在產生前拒收:只回代號,不打 api", J(r) === J({ code: "SINGLE_ONLY", detail: {} }) && !R.posts.length);
    R.keygenErr = "ValueError: something " + key("7"); ok("4 看不懂的錯:UNKNOWN,原句不外傳", J(await R.connect()) === J({ code: "UNKNOWN", detail: {} })); }
  { const R = rig(); R.status = () => ({ phase: "refused", code: "NOT_MAIN_ACCOUNT" }); await R.connect();
    ok("4 被拒時畫面拿得到 API 錢包的名字、拿不到地址", await R.phase("refused") && typeof R.hl.state().name === "string" && !!R.hl.state().name && !/0x[0-9a-f]{40}/i.test(JSON.stringify(R.hl.state())), R.hl.state());
    ok("4 簽完被拒:代號到畫面、也回報", await R.phase("refused") && R.hl.state().code === "NOT_MAIN_ACCOUNT" && await until(() => R.posts.length === 2) && R.posts[1][1].phase === "refused" && R.posts[1][1].code === "NOT_MAIN_ACCOUNT"); }
  { const R = rig(); R.status = () => R.store(); R.stored = () => ({ ok: true, result: { phase: "refused", code: "SAME_ACCOUNT" } }); await R.connect(); await R.phase("refused");
    ok("4 存了才被拒:那一把丟掉", !Object.keys(R.keys()).length); }
  { const R = rig(); R.status = () => R.store(); R.stored = () => { R.status = () => ({ phase: "expired" }); return { ok: false, error: "UNKNOWN_RESULT" }; }; await R.connect(); await until(() => Object.keys(R.keys()).length); await sleep(20);
    ok("4 交過 stored 之後 daemon 說過期:先等回報,不馬上說過期、也不回報", R.hl.state().phase === "waiting" && R.posts.length === 1, R.hl.state());
    R.clock += 121000; ok("4 等兩分鐘還是沒列:過期", await R.phase("expired"));
    ok("4 stored 之後 daemon 不記得了:私鑰留著(可能已經綁好)", J(Object.keys(R.keys())) === J([addr("a")]) && R.keys()[addr("a")].account === null);
    R.report = { hl_addresses: { accounts: { hyperliquid: { main: addr("9"), agent: addr("a") } } } }; R.started = 2; await R.hl.resync({ alive: true, startedAt: 2, report: R.report });
    ok("4 回報列著它:認成綁好、補交過去", R.keys()[addr("a")].account === "hyperliquid" && J(R.handed) === J([{ agent: addr("a"), secret: key("1") }])); }
  { const R = rig(); R.report = { hl_addresses: { accounts: { hyperliquid__a2: { agent: addr("a") } } } }; R.status = () => ({ phase: "expired" }); await R.connect();
    ok("4 daemon 說過期、回報卻列著它 = 綁好了", await R.phase("bound") && R.hl.state().account === "hyperliquid__a2"); }
  { const R = rig(); R.status = () => R.store(); R.stored = () => { R.status = () => ({ phase: "expired" }); return { ok: false, error: "UNKNOWN_RESULT" }; }; await R.connect(); await until(() => Object.keys(R.keys()).length); await sleep(20);
    R.clock += 60000; R.report = { hl_addresses: { accounts: { hyperliquid: { agent: addr("a") } } } };
    ok("4 …重啟後的回報晚一點才列它:綁好,簽章頁也收到 bound", await R.phase("bound") && await until(() => R.posts.length === 2) && R.posts[1][1].phase === "bound", R.hl.state()); }
  { const R = rig(); R.status = () => R.store(); R.stored = () => { R.clock += 36.5 * 60000; R.status = () => ({ phase: "expired" }); return { ok: false, error: "UNKNOWN_RESULT" }; }; await R.connect(); await until(() => Object.keys(R.keys()).length); await sleep(20);
    R.clock += 60000; await sleep(20); ok("4 …等的時候跨過 37 分鐘不提早收", R.hl.state().phase === "waiting", R.hl.state());
    R.status = () => ({ error: "DAEMON_DOWN" }); R.clock += 121000; ok("4 …之後問不到也會收", await R.phase("expired")); }
  { // 稽核複稽 R1:重啟後的 daemon 手上沒有私鑰,狀態查詢搶在補交前面、回報已經列著新的那把
    const go = async (secrets) => { const R = rig(); if (secrets) R.secrets = secrets; R.status = () => R.store(); R.report = { hl_addresses: { accounts: {} } };
      R.stored = () => { R.started = 2; R.status = () => ({ phase: "expired" }); R.report = { hl_addresses: { accounts: { hyperliquid: { agent: addr("a") } } } }; return { ok: false, error: "UNKNOWN_RESULT" }; };
      await R.connect(); await R.phase("bound"); const early = R.handed; for (let i = 0; i < 60; i++) { await R.hl.resync({ alive: true, startedAt: 2, report: R.report }); R.clock += 5000; } return [R, early]; };
    const [A, early] = await go(); ok("4 從回報推出來的綁好不算交過:下一輪就補交,交一次就停", early === undefined && J(A.handed) === J([{ agent: addr("a"), secret: key("1") }]) && A.order.filter((x) => x === "secrets").length === 1 && !A.hl.keyLost().length, [A.order, A.hl.keyLost()]);
    const [B] = await go(() => ({ ok: true, result: { secrets: 0, refused: 1 } })); ok("4 …一直交不進去:看得出這個帳戶的私鑰不見了", J(B.hl.keyLost()) === J(["hyperliquid"]), B.hl.keyLost()); }
  { const R = rig(); R.status = () => { R.status = () => ({ error: "DAEMON_DOWN" }); return { phase: "bound" }; }; await R.connect(); await sleep(20); ok("4 綁好但沒說哪個帳戶、之後問不到:先等", R.hl.state().phase === "waiting");
    R.clock += 121000; ok("4 …兩分鐘後照綁好收尾,帳戶留空、簽章頁也收到", await R.phase("bound") && R.hl.state().account === null && await until(() => R.posts.length === 2) && R.posts[1][1].phase === "bound", R.hl.state()); }
  { const R = rig(); R.status = () => { R.status = () => ({ phase: "expired" }); return { phase: "bound" }; }; await R.connect(); await sleep(20); R.clock += 121000; ok("4 綁好但沒說哪個帳戶、接著重啟不記得:不會變成過期", await until(() => R.hl.state().phase !== "waiting") && R.hl.state().phase === "bound", R.hl.state()); }
  { const R = rig(); await R.connect(); await R.connect(); const seen = new Set(); R.status = (a) => { seen.add(a); return { phase: "pending" }; }; await sleep(30);
    ok("4 再按一次:舊那條不再問", J([...seen]) === J([addr("b")]), [...seen]); }
  { const R = rig(); R.status = () => ({ error: "DAEMON_DOWN" }); await R.connect(); await sleep(20); ok("4 問不到:繼續等", R.hl.state().phase === "waiting"); R.clock += 38 * 60000; ok("4 超過 37 分鐘:過期", await R.phase("expired")); }
  { const R = rig(); let n = 0; R.status = () => ({ phase: "expired" }); R.api = (u, x) => (x.pending_id ? (++n < 3 ? null : { status: 200, body: { ok: true } }) : { status: 200, body: { pending_id: "p".repeat(32), network: "testnet" } });
    await R.connect(); await until(() => n >= 3); await sleep(20); ok("4 回報連不上就再送,收到就停", n === 3, n); }

  // ── 5 ──
  { const R = rig(); R.status = () => R.store(); await R.connect(); await R.phase("bound");
    const st = (o) => ({ alive: true, startedAt: 5, report: { venues: { hyperliquid: { credentials: true } }, hl_addresses: { accounts: { hyperliquid: { agent: addr("a") } } } }, ...o });
    R.order.length = 0; ok("5 daemon 沒在跑:不送", await R.hl.resync(st({ alive: false })) === null && !R.order.length);
    R.secrets = () => ({ ok: false, error: "UNKNOWN_RESULT" }); ok("5 沒送成:代號", (await R.hl.resync(st())).code === "UNKNOWN_RESULT"); ok("5 30 秒內不重送", await R.hl.resync(st()) === null && R.order.length === 1);
    R.secrets = () => ({ ok: true, result: { secrets: 1, refused: 0 } }); R.clock += 31000; ok("5 30 秒後補上", (await R.hl.resync(st())).code === "OK");
    R.clock += 31000; ok("5 同一次啟動只交一次;換一次啟動再交", await R.hl.resync(st()) === null && (await R.hl.resync(st({ startedAt: 6 }))).code === "OK" && R.order.length === 3);
    ok("5 私鑰都在:keyLost 空", !R.hl.keyLost().length);
    const DAY = 86400000, later = async (o) => { await R.hl.resync(st(o)); R.clock += DAY + 1000; await R.hl.resync(st(o)); };
    await later(); ok("5 回報還列著就留著", Object.keys(R.keys()).length === 1);
    await later({ report: { error: "x" } }); ok("5 讀不到回報:留著", Object.keys(R.keys()).length === 1);
    await later({ report: { venues: {}, hl_addresses: { accounts: {} } } }); ok("5 平倉後解除、機器真的拿掉了:一天後清,檔案一起拿掉", !fs.existsSync(path.join(R.dir, "hyperliquid.bin")));
    const s7 = st({ startedAt: 7 }); await R.hl.resync(s7); R.clock += 91000; await R.hl.resync(s7); await R.hl.resync(s7); ok("5 .env 綁著、這裡沒有私鑰:看得出是哪個帳戶,log 只記一次", J(R.hl.keyLost()) === J(["hyperliquid"]) && R.logs.filter((m) => /has no key/.test(m)).length === 1, R.logs); }
  { const R = rig(); R.status = () => R.store(); await R.connect(); await R.phase("bound"); R.hl.forget("hyperliquid__a1"); ok("5 解除別的帳戶:不動這一把", Object.keys(R.keys()).length === 1); R.hl.forget("hyperliquid"); ok("5 解除這一個:丟掉", !Object.keys(R.keys()).length); }
  { const R = rig(); R.status = () => R.store(); await R.connect(); await R.phase("bound"); R.noDecrypt = true; const rep = { alive: true, startedAt: 9, report: { hl_addresses: { accounts: { hyperliquid: { agent: addr("a") } } } } };
    R.order.length = 0; await R.hl.resync(rep); R.clock += 91000; await R.hl.resync(rep); ok("5 檔案在、解不開:不送、不刪、看得出來", !R.order.length && J(R.hl.keyLost()) === J(["hyperliquid"]) && fs.existsSync(path.join(R.dir, "hyperliquid.bin")));
  }
  { const R = rig(); R.status = () => R.store(); R.stored = () => { R.status = () => ({ phase: "expired" }); return { ok: false, error: "UNKNOWN_RESULT" }; }; await R.connect(); await sleep(20); R.clock += 121000; await R.phase("expired"); await R.connect(); await sleep(20); R.clock += 121000; await R.phase("expired");
    R.clock += 25 * 3600000; const seen = { alive: true, startedAt: 3, report: { venues: {} } }; await R.hl.resync(seen); ok("5 沒綁成的:回報沒有地址那欄就不刪", R.keys()[addr("a")] !== undefined);
    seen.report.hl_addresses = { accounts: {} }; await R.hl.resync(seen); R.clock += 25 * 3600000; await R.hl.resync(seen); ok("5 沒綁成的:一天後、回報沒列它才丟", R.keys()[addr("a")] === undefined, Object.keys(R.keys())); }

  // ── 8 稽核 hl-shell-026-2026-12-22:綁著的私鑰不能不見、不見了要講 ──
  const seed = (R, m) => { R.hl._save(Object.fromEntries(Object.entries(m).map(([a, [k, account]]) => [addr(a), { secret: key(k), account: account || null, at: R.clock }]))); };
  const bin = (R) => path.join(R.dir, "hyperliquid.bin"), asides = (R) => fs.readdirSync(R.dir).filter((f) => f.startsWith("hyperliquid.bin.unreadable"));
  const rep = (accounts, x) => ({ venues: Object.fromEntries(Object.keys(accounts).map((id) => [id, { credentials: true }])), hl_addresses: { accounts: Object.fromEntries(Object.entries(accounts).map(([id, a]) => [id, { agent: addr(a) }])) }, ...x });
  const tick = (R, report, startedAt = 1) => { R.report = report; R.started = startedAt; return R.hl.resync({ alive: true, startedAt, report }); };
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"], e: ["5", "hyperliquid__a2"] }); const before = fs.readFileSync(bin(R));
    R.status = () => R.store(); R.stored = () => ({ ok: true, result: { phase: "bound", account: "hyperliquid__a3" } }); let n = 0; const real = R.status; R.status = () => { R.noDecrypt = ++n === 1; return real(); };
    await R.connect(); await until(() => n === 1); await R.phase("bound");
    ok("8 解密失敗一次:這輪不存、原檔不動,下一輪接上;三個帳戶的都在", n >= 2 && !asides(R).length && J(Object.keys(R.keys()).sort()) === J([addr("a"), addr("d"), addr("e")]), [n, asides(R), Object.keys(R.keys())]);
    ok("8 沒有搬走過", before.length > 0 && fs.existsSync(bin(R))); }
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"] }); const before = fs.readFileSync(bin(R)), rd = fs.readFileSync; R.status = () => R.store(); await R.connect();
    fs.readFileSync = (f, ...x) => { if (f === bin(R)) { const e = new Error("busy"); e.code = "EBUSY"; throw e; } return rd(f, ...x); };
    let refusedNew; try { R.clock += 40000; await sleep(40); R.clock += 40000; await sleep(40); refusedNew = await R.connect(); } finally { fs.readFileSync = rd; }
    ok("8 檔案讀不到(別的程式占著):多久都不搬、不存、不送 stored", !asides(R).length && fs.readFileSync(bin(R)).equals(before) && !R.order.includes("stored"));
    ok("8 …這時按連接:不產生錢包,講加密儲存不能用", refusedNew.code === "STORE_UNREADABLE" && R.order.filter((x) => x === "keygen").length === 1, refusedNew); }
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"] }); fs.writeFileSync(bin(R), "Xgarbage"); R.status = () => R.store();
    const wait = async () => { for (let k = 0; k < 4; k++) { R.hl._load(); R.clock += 11000; } };
    ok("8 解不開還不到三次、30 秒:先不當成壞掉", (await R.connect()).code === "STORE_UNREADABLE" && !asides(R).length);
    await wait(); fs.writeFileSync(bin(R) + ".unreadable-" + R.clock, "Xgarbage0"); await R.connect(); await R.phase("bound"); const first = asides(R).map((f) => fs.readFileSync(path.join(R.dir, f), "utf8"));
    fs.writeFileSync(bin(R), "Xgarbage2"); await wait(); await R.connect({ account: "hyperliquid" }); await R.phase("bound"); const all = asides(R).map((f) => fs.readFileSync(path.join(R.dir, f), "utf8")).sort();
    ok("8 真的壞掉(連續解不開、加密儲存本身是好的)才另存;第二次用另一個檔名、不蓋前一份", J(first.sort()) === J(["Xgarbage", "Xgarbage0"]) && J(all) === J(["Xgarbage", "Xgarbage0", "Xgarbage2"]), all); }
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"] }); const before = fs.readFileSync(bin(R)); R.noDecrypt = true; for (let k = 0; k < 5; k++) { R.hl._load(); R.clock += 20000; }
    R.status = () => R.store(); const r = await R.connect();
    ok("8 加密儲存整個不能解(鑰匙圈鎖著):不算檔案壞掉,不搬、不產生錢包", r.code === "STORE_UNREADABLE" && !asides(R).length && fs.readFileSync(bin(R)).equals(before) && !R.order.length, r); }
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"] }); fs.writeFileSync(bin(R), "Xgarbage"); for (let k = 0; k < 4; k++) { R.hl._load(); R.clock += 11000; } R.failWrite = false;
    const enc0 = R.failWrite; R.status = () => R.store(); await R.connect(); const rn = fs.renameSync; let broke = false; fs.renameSync = (a, b) => rn(a, b); const ws = fs.writeSync; fs.writeSync = () => { broke = true; throw new Error("ENOSPC"); };
    try { await until(() => broke); await sleep(10); } finally { fs.writeSync = ws; fs.renameSync = rn; }
    ok("8 新檔寫不下去時舊檔還在原位(先寫好新的才搬)", enc0 === false && broke && fs.existsSync(bin(R)) ); await R.phase("bound"); }
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"], e: ["5", "hyperliquid__a2"] }); fs.renameSync(bin(R), bin(R) + ".unreadable-1"); seed(R, { a: ["1", "hyperliquid__a3"], d: ["6", "hyperliquid"] });
    await tick(R, rep({ hyperliquid: "d", hyperliquid__a2: "e", hyperliquid__a3: "a" }));
    ok("8 搬走的那份後來解得開:缺的合回來、已經有的不蓋,確認寫好才拿掉那份", !asides(R).length && R.keys()[addr("e")].secret === key("5") && R.keys()[addr("d")].secret === key("6") && Object.keys(R.keys()).length === 3, Object.keys(R.keys()));
    fs.writeFileSync(bin(R) + ".unreadable-2", "Xgarbage"); R.clock += 3600000; await tick(R, R.report, 2); ok("8 還解不開的那份留著", J(asides(R)) === J(["hyperliquid.bin.unreadable-2"])); }
  { const R = rig(), log = [], fsy = fs.fsyncSync, rn = fs.renameSync; fs.fsyncSync = (fd) => { log.push("fsync"); return fsy(fd); }; fs.renameSync = (a, b) => { log.push("rename"); return rn(a, b); };
    try { seed(R, { d: ["4", "hyperliquid"] }); } finally { fs.fsyncSync = fsy; fs.renameSync = rn; }
    ok("8 存檔:改名前先寫進磁碟,改名後再對資料夾做一次(Windows 沒有這步)", J(log) === J(process.platform === "win32" ? ["fsync", "rename"] : ["fsync", "rename", "fsync"]), log); }

  // P2-1
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"] }); R.report = rep({ hyperliquid: "d" }); R.status = () => R.store();
    R.stored = () => { R.status = () => ({ phase: "bound" }); return { ok: false, error: "UNKNOWN_RESULT" }; }; await R.connect(); await until(() => R.order.filter((x) => x === "stored").length === 1); await sleep(30);
    ok("8 機器說綁好、沒說是哪個帳戶:不猜,第一個帳戶的私鑰還在、新的先不記帳戶", !!R.keys()[addr("d")] && R.keys()[addr("d")].account === "hyperliquid" && R.keys()[addr("a")].account === null && R.hl.state().phase === "waiting", [R.keys()[addr("a")], R.hl.state()]);
    R.report = rep({ hyperliquid: "d", hyperliquid__a2: "a" }); ok("8 …等回報列出來才記", await R.phase("bound") && R.hl.state().account === "hyperliquid__a2" && R.keys()[addr("a")].account === "hyperliquid__a2" && !!R.keys()[addr("d")]); }
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"] }); R.report = rep({ hyperliquid: "d" }); R.status = () => ({ phase: "bound" }); await R.connect(); await sleep(20); R.clock += 3 * 60000; await R.phase("bound");
    ok("8 …回報一直沒列:照樣收尾,帳戶留空、不刪任何一把", R.hl.state().account === null && !!R.keys()[addr("d")]); }
  { const R = rig(); seed(R, { a: ["1", "hyperliquid"], d: ["4", "hyperliquid"] }); await tick(R, rep({ hyperliquid: "d", hyperliquid__a2: "a" }));
    const R2 = rig(); seed(R2, { d: ["4"], a: ["1", "hyperliquid"] }); await tick(R2, rep({ hyperliquid: "d", hyperliquid__a2: "a" }));
    ok("8 記錯帳戶的照回報改正,兩把都留著", J(Object.values(R2.keys()).map((k) => k.account).sort()) === J(["hyperliquid", "hyperliquid__a2"]) && J(Object.values(R.keys()).map((k) => k.account).sort()) === J(["hyperliquid", "hyperliquid__a2"]), R.keys()); }

  // P2-2
  { const R = rig(); seed(R, { d: ["4", "hyperliquid"], e: ["5", "hyperliquid__a2"], f: ["6"] }); const sent = [], bad = new Set([addr("e"), addr("f")]), r0 = rep({ hyperliquid: "d", hyperliquid__a2: "e" });
    R.secrets = (a) => { const got = a.sealed.map((b) => H.openFor(R.secret, b).agent); sent.push(got); const no = got.filter((x) => bad.has(x)).length; return { ok: true, result: { secrets: got.length - no, refused: no } }; };
    await tick(R, r0); ok("8 綁著的跟沒綁成的分開交", J(sent) === J([[addr("d"), addr("e")], [addr("f")]]), sent); sent.length = 0;
    await tick(R, r0); ok("8 被拒收:30 秒內不重送", !sent.length); R.clock += 31000; const x = await tick(R, r0);
    ok("8 被拒收不算交完:30 秒後一把一把重送,看得出是哪一把", x.code === "REFUSED" && J(sent) === J([[addr("d")], [addr("e")], [addr("f")]]), [x, sent]); sent.length = 0;
    bad.delete(addr("e")); R.clock += 31000; await tick(R, r0); ok("8 收過的不再送(每收一次會重啟對帳器)", J(sent) === J([[addr("e")], [addr("f")]]), sent); sent.length = 0;
    for (let k = 0; k < 5; k++) { R.clock += 31000; await tick(R, r0); } ok("8 沒綁成的被拒三次就不再送", !sent.length, sent);
    R.clock += 31000; bad.clear(); await tick(R, rep({ hyperliquid: "d", hyperliquid__a2: "e", hyperliquid__a3: "f" })); ok("8 …後來回報列出它就再送", J(sent) === J([[addr("f")]]), sent); }
  { const R = rig(); R.status = () => R.store(); await R.connect(); await R.phase("bound"); R.order.length = 0; await tick(R, rep({ hyperliquid: "a" })); ok("8 剛綁好的 daemon 已經有:不再交一次", !R.order.length, R.order); await tick(R, R.report, 2); ok("8 …daemon 重啟後才交", J(R.order) === J(["secrets"])); }

  // P1-2
  { const R = rig(), r0 = rep({ hyperliquid: "d" }); await tick(R, r0); ok("8 剛起來:先不報", !R.hl.keyLost().length); R.clock += 60000; await tick(R, r0); ok("8 一分鐘:還不報", !R.hl.keyLost().length); R.clock += 31000; await tick(R, r0);
    ok("8 綁著、這裡沒有私鑰超過 90 秒:報那個帳戶,log 一次", J(R.hl.keyLost()) === J(["hyperliquid"])); await tick(R, r0, 2); ok("8 daemon 重啟不會閃掉", J(R.hl.keyLost()) === J(["hyperliquid"]) && R.logs.filter((m) => /key/.test(m)).length === 1, R.logs);
    R.clock += 95000; await tick(R, r0, 2); R.status = () => R.store(); await R.connect({ account: "hyperliquid" }); await R.phase("bound"); await tick(R, r0, 2); ok("8 重新連接好了:收掉(回報還是舊的那一份也一樣)", !R.hl.keyLost().length); }
  { const R = rig(), r0 = rep({ hyperliquid: "d" }); seed(R, { d: ["4", "hyperliquid"] }); R.secrets = () => ({ ok: true, result: { secrets: 0, refused: 1 } }); for (let k = 0; k < 4; k++) { await tick(R, r0); R.clock += 31000; } await tick(R, r0);
    ok("8 有私鑰、daemon 一直不收:一樣要報", J(R.hl.keyLost()) === J(["hyperliquid"])); R.secrets = () => ({ ok: true, result: { secrets: 1, refused: 0 } }); R.clock += 31000; await tick(R, r0); await tick(R, r0); ok("8 …收了就收掉", !R.hl.keyLost().length); }
  { const R = rig(), r0 = rep({ hyperliquid: "d" }); seed(R, { d: ["4", "hyperliquid"] }); await tick(R, r0); R.clock += 200000; await tick(R, r0); ok("8 交好了的不報", !R.hl.keyLost().length); await tick(R, rep({}), 1); ok("8 解除了的不報", !R.hl.keyLost().length); }

  { const main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), i0 = main.indexOf("const hlLostSaid = "), body = main.slice(i0, main.indexOf("\n}\n", i0) + 2), shown = [], W = { ids: [], labels: {}, focus: true };
    const go = new Function("hyperliquid", "tmLabels", "Notification", "TT", "p1Alive", "notifWatch", "showMain", "app", "BrowserWindow", "_tradeHost", "let p1Badge = 0;" + body + "; return hlLostNotify;")(() => ({ keyLost: () => W.ids }), W.labels,
      Object.assign(function (o) { shown.push(o); this.on = () => {}; this.show = () => {}; }, { isSupported: () => true }), { notifTitle: (a, b) => a + b }, new Set(), () => {}, () => {}, {}, { getFocusedWindow: () => (W.focus ? {} : null) }, { status: () => ({ report: W.report }) });
    go(); W.ids = ["hyperliquid"]; go(); ok("8 通知:沒事不發;字還沒交過來先不發(之後補)", !shown.length); Object.assign(W.labels, { hlLostTitle: "T", hlLostTitleN: "「{name}」T", hlLostBody: "B", notifPrefixLocal: "P:" }); go(); go();
    ok("8 通知:視窗在前景也發(P1)、同一段只一次", J(shown) === J([{ title: "P:T", body: "B" }]), shown); W.ids = []; go(); W.ids = ["hyperliquid"]; go(); ok("8 通知:修好又壞再發一次", shown.length === 2);
    W.report = { trade_accounts: [{ id: "hyperliquid", name: "主" }, { id: "hyperliquid__a2", name: "$&二" }] }; W.ids = ["hyperliquid", "hyperliquid__a2"]; go(); go(); ok("8 通知:一個帳戶一則、多帳戶帶名字,發過的不重發", shown.length === 3 && shown[2].title === "P:「$&二」T", shown);
    ok("8 通知:每 5 秒那一輪接上、狀態交給畫面", /resync\(_tradeHost\.status\(\)\)\.catch\(\(\) => \{\}\)\.then\(hlLostNotify\)/.test(main) && /handle\("trade-status", [^\n]*hlLost: hyperliquid\(\)\.keyLost\(\)/.test(main)); }

  // P2-3、P2-4
  { const main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), i0 = main.indexOf("function hlUnbound("), body = main.slice(i0, main.indexOf("\n}\n", i0) + 2);
    const run = (cmd, args, result) => { const got = []; new Function("require", "hyperliquid", body + "; hlUnbound(" + [cmd, args, result].map((x) => J(x)).join() + ");")(() => D, () => ({ forget: (id) => got.push(id) })); return got.join(); }, one = { env: ["hyperliquid_api_key", "hyperliquid_secret_key"] };
    ok("8 解除:機器真的拿掉了才丟私鑰;0、看不懂、平倉後解除都留著", run("credentials_remove", one, "credentials_remove=2") === "hyperliquid" && run("credentials_remove", { account: "hyperliquid__a2" }, "credentials_remove account=hyperliquid__a2; broker files left: x") === "hyperliquid__a2"
      && run("credentials_remove", one, "credentials_remove=0") === "" && run("credentials_remove", one, undefined) === "" && run("close_then_unbind", one, "close_then_unbind=started") === "" && run("credentials_remove", { account: "okx" }, "credentials_remove account=okx") === ""); }
  { const DAY = 86400000, R = rig(), none = { venues: { okx: { credentials: true } }, hl_addresses: { accounts: {} } }; seed(R, { d: ["4", "hyperliquid"] }); const n = () => Object.keys(R.keys()).length;
    await tick(R, none); R.clock += DAY + 1000; await tick(R, rep({ hyperliquid: "d" })); await tick(R, none); ok("8 中間列過一次:重新算一天", n() === 1);
    R.clock += DAY - 1000; await tick(R, none); ok("8 沒滿一天:留著", n() === 1); R.clock += 2000; await tick(R, none); ok("8 改綁別家、一天沒列它:清掉(不靠記憶體,重開 app 也算)", n() === 0); }
  { const DAY = 86400000, R = rig(), none = { venues: {}, hl_addresses: { accounts: {} } }; seed(R, { d: ["4", "hyperliquid"], e: ["5", "hyperliquid__a2"] }); await tick(R, none);
    const R2 = rig({ dir: R.dir }); R2.clock = R.clock + 2 * DAY; await tick(R2, none); ok("8 剛開 app 的第一份回報不算數", Object.keys(R2.keys()).length === 2); R2.clock += 11 * 60000; await tick(R2, none); ok("8 …開著十分鐘都沒列才清", !Object.keys(R2.keys()).length); }
  { const DAY = 86400000, keepAll = async (name, report) => { const R = rig(); seed(R, { d: ["4", "hyperliquid"], e: ["5", "hyperliquid__a2"], f: ["6"] }); for (let k = 0; k < 4; k++) { await tick(R, report); R.clock += DAY; } ok("8 不清:" + name, Object.keys(R.keys()).length === 3, Object.keys(R.keys())); };
    await keepAll("回報沒有地址那欄", { venues: {} }); await keepAll("讀不到回報", { error: "x", hl_addresses: { accounts: {} } }); await keepAll("沒有 venues", { hl_addresses: { accounts: {} } });
    await keepAll("單帳戶綁著、地址那欄卻沒列(公開紀錄不見了)", { venues: { hyperliquid: { credentials: true } }, hl_addresses: { accounts: {} } });
    await keepAll("加開的帳戶綁著、地址那欄卻沒列", { venues: {}, trade_accounts: [{ id: "hyperliquid__a2", bound: true }], hl_addresses: { accounts: {} } }); }

  // ── 6 ──
  { const R = rig(); let n = 0; R.api = () => (++n === 1 ? null : { status: 200, body: { pending_id: "c".repeat(32), network: "mainnet" } });
    const r = await R.connect({ env: "cloud", account: "hyperliquid__a2", lang: "en" });
    ok("6 雲端:不碰這台電腦的 daemon、開頁、沒回應就用同一顆 request_id 再問", r.code === "OK" && !R.order.length && R.posts.length === 2 && R.posts[0][0] === "/oauth/desktop/hyperliquid/connect" && R.posts[0][1].request_id === R.posts[1][1].request_id
      && R.opened[0] === "https://blave.org/agent/en/hyperliquid/connect?p=" + "c".repeat(32) + "&net=mainnet" && R.hl.reopen("cloud") && R.opened.length === 2, R.opened);
    { const Q = rig(), no = await Q.connect({ env: "cloud", guard: () => false }), none = await Q.connect({ env: "cloud", guard: undefined }), first = Q.posts.length; let k = 0; Q.api = () => null; const mid = await Q.connect({ env: "cloud", guard: () => ++k === 1 });
      ok("6 不是開框時那個人、那台主機(或沒帶)→ 一次都不送;第一次送出沒回應後才換的 → 不再問、照沒收到回應講,不說沒送出", no.code === "OWNER_CHANGED" && none.code === "OWNER_CHANGED" && first === 0 && Q.posts.length === 1 && mid.code !== "OWNER_CHANGED" && mid.code !== "OK", [no, none, first, Q.posts.length, mid]); }
    { const Q = rig(), C = (o) => Q.connect({ env: "cloud", host: () => 5, ...o }), MOVED = { status: 409, body: { error_code: "HOST_CHANGED" } }; Q.api = () => MOVED; const a = await C(); let k = 0; Q.api = () => (++k === 1 ? null : MOVED); const b = await C();
      ok("6 body 帶畫面以為的那台;api 說不是這台 → 沒送出(moved = 信封是舊的);第一次沒回應、重問才說換了 → 照沒收到回應講", Q.posts.every((x) => x[1].host_owner === 5) && Q.posts.length === 3 && a.code === "OWNER_CHANGED" && a.detail.moved === true && b.code !== "OWNER_CHANGED" && b.code !== "OK", [a, b, Q.posts.length]); }
    ok("6 body 只有契約那幾欄(不知道是哪一台就不帶 host_owner)", J(Object.keys(R.posts[0][1]).sort()) === J(["account", "app_secret", "lang", "request_id", "token"]));
    R.api = () => ({ status: 409, body: { error_code: "MACHINE_NOT_RUNNING", machine_state: "starting" } }); const x = await R.connect({ env: "cloud" }); ok("6 主機沒在跑:代號與狀態", x.code === "MACHINE_NOT_RUNNING" && x.detail.machineState === "starting" && R.hl.reopen("cloud") === false, x);
    R.api = () => ({ status: 400, body: { error_code: "BAD_COMMAND", error: "ACCOUNT_LIMIT" } }); ok("6 帳戶滿了:帶 refused", (await R.connect({ env: "cloud" })).detail.refused === "ACCOUNT_LIMIT"); }
  { const R = rig(); await R.connect(); await R.connect({ env: "cloud" }); R.status = () => R.store(); ok("6 中途改連雲端:這台電腦那條照樣接完", await R.phase("bound")); }

  // ── Blave 費(spec §6.3b):地址只送 api、只留在主行程;讀不到不當成沒同意 ──
  { const BF = { address: addr("d"), max_fee_rate: "0.02%" }, M1 = addr("e"), M2 = addr("f"), row = (account, main, ask, o) => ({ account, main, network: "mainnet", place: "local", approved: !ask, ask, ...o });
    const hl = { network: "mainnet", accounts: { hyperliquid: { agent: addr("a"), main: M1 } } }, F = (body, status) => { const R = rig(); R.report = { hl_addresses: hl }; R.api = () => ({ status: status || 200, body }); return R; };
    { const R = F({ accounts: [row("hyperliquid", M1, true), row("hyperliquid__a2", M2, false), row("hyperliquid__a3", M1, true)], builder_fee: BF }), r = await R.hl.fee({ env: "local" }); R.outs.push(r);
      ok("8 這台電腦:body 只有契約那幾欄,地址照回報原樣", R.posts[0][0] === "/oauth/desktop/hyperliquid/fee" && J(Object.keys(R.posts[0][1]).sort()) === J(["app_secret", "hl_addresses", "token"]) && J(R.posts[0][1].hl_addresses) === J(hl), R.posts);
      ok("8 回畫面:帳戶 id、問不問、哪幾個是同一個主錢包;沒有地址", J(r) === J({ on: true, accounts: [{ account: "hyperliquid", ask: true, g: 0 }, { account: "hyperliquid__a2", ask: false, g: 1 }, { account: "hyperliquid__a3", ask: true, g: 0 }] }) && !/0x/.test(J(r)), r);
      await R.hl.fee({ env: "local", fresh: true }); await R.hl.fee({ env: "local", fresh: "x" }); ok("8 fresh 只送布林 true", R.posts[1][1].fresh === true && !("fresh" in R.posts[2][1]));
      R.api = () => ({ status: 200, body: { ok: true } }); const d = await R.hl.feeDismiss({ env: "local", account: "hyperliquid__a2" }); ok("8 ✕:送那個帳戶的主地址,只有契約那幾欄", d === true && J(Object.keys(R.posts[3][1]).sort()) === J(["app_secret", "dismiss", "token"]) && R.posts[3][1].dismiss === M2, R.posts[3]);
      R.api = () => ({ status: 503, body: { error_code: "NOT_SAVED" } }); ok("8 ✕ 沒存成、不認得的帳戶、別的視角 → false,後兩種不送", (await R.hl.feeDismiss({ env: "local", account: "hyperliquid" })) === false && (await R.hl.feeDismiss({ env: "local", account: "hyperliquid__a9" })) === false && (await R.hl.feeDismiss({ env: "cloud", account: "hyperliquid" })) === false && R.posts.length === 5);
      const P = (o) => R.hl.feePage({ env: "local", account: "hyperliquid", lang: "zh", ...o }); await P({ ask: true }); R.clock += 1000; await P({ lang: "en" });
      ok("8 開授權頁:網址不帶地址、帶得出是哪個帳戶;每次開頁前都交一次地址", J(R.opened) === J(["https://blave.org/agent/zh/hyperliquid/connect?fee=1&net=mainnet&local=1&acct=hyperliquid&from=ask", "https://blave.org/agent/en/hyperliquid/connect?fee=1&net=mainnet&local=1&acct=hyperliquid"]) && R.posts.length === 7 && R.posts.slice(5).every((x) => !!x[1].hl_addresses), [R.opened, R.posts.length]);
      R.clock += 1000; R.api = () => null; await P(); ok("8 地址交不出去也照開", R.posts.length === 8 && R.opened.length === 3);
      { R.clock += 1000; let go = null; R.api = () => new Promise((r) => { go = r; }); const t0 = Date.now(), a = P(), b = await P(), c = await P({ env: "cloud" }), n = R.opened.length, a1 = await a, ms = Date.now() - t0;
        const d = await P(); R.clock += 999; const e = await P(); R.clock += 1; go({ status: 200, body: { accounts: [], builder_fee: BF } }); R.api = () => null; const f = await P();
        ok("8 api 一直不回:等到上限就先開,不多等;等的時候與剛開完那一下連按不多開一頁,之後照常", a1 === true && n === 3 && ms < 2000 && [b, c, d, e].every((x) => x === false) && f === true && R.opened.length === 5, [a1, b, c, d, e, f, n, ms, R.opened.length]); }
      R.clock += 1000;
      ok("8 帳戶 id 不合規、沒登入 → 不開", (await R.hl.feePage({ env: "local", account: "x&p=1", lang: "zh" })) === false && ((R.login = false), await R.hl.feePage({ env: "local", account: "hyperliquid", lang: "zh" })) === false && R.opened.length === 5); }
    { const R = F({ accounts: [row("hyperliquid", M1, true), row("hyperliquid__a3", M2, true)], builder_fee: BF }); await R.hl.fee({ env: "local" }); const goes = [], D = (id) => R.hl.feeDismiss({ env: "local", account: id }), spin = () => new Promise((r) => setTimeout(r, 5));
      R.api = () => new Promise((r) => goes.push(r)); const a = D("hyperliquid"), b = D("hyperliquid__a3"); await spin(); const n1 = R.posts.length; goes[0](null); await spin(); const n2 = R.posts.length; goes[1]({ status: 200, body: { ok: true } }); const got = [await a, await b];
      ok("8 連著關兩條:一個回來才送下一個,兩條都送到;前一條沒存成不擋後一條", n1 === 2 && n2 === 3 && J(R.posts.slice(1).map((x) => x[1].dismiss)) === J([M1, M2]) && J(got) === J([false, true]), [n1, n2, got]);
      const c = D("hyperliquid"), d = D("hyperliquid__a3"); await spin(); R.who = "z"; goes[2]({ status: 200, body: { ok: true } }); ok("8 排隊時換了人:後面那條不送", (await c) === true && (await d) === false && R.posts.length === 4, R.posts.length); }
    const nul = async (b, s) => (await F(b, s).hl.fee({ env: "local" })) === null, off = async (b) => J(await F(b).hl.fee({ env: "local" })) === J({ on: false, accounts: [] });
    ok("8 舊 api 404、限速、503、形狀不對、沒登入 → null", await nul({}, 404) && await nul({ accounts: [] }, 429) && await nul({ accounts: [] }, 503) && await nul({}) && await nul({ accounts: "x" }) && await (async () => { const R = F({ accounts: [], builder_fee: BF }); R.login = false; return (await R.hl.fee({ env: "local" })) === null && !R.posts.length; })() && await (async () => { const R = F(); R.api = () => null; return (await R.hl.fee({ env: "local" })) === null; })());
    ok("8 沒給收費地址與費率、費率跟畫面的字不同、地址不像地址 → 當收費沒開,帶了帳戶也不列", await off({ accounts: [] }) && await off({ accounts: [row("hyperliquid", M1, true)], builder_fee: { ...BF, max_fee_rate: "0.05%" } }) && await off({ accounts: [row("hyperliquid", M1, true)], builder_fee: { ...BF, address: "x" } }) && await off({ accounts: [row("hyperliquid", M1, true)] }));
    ok("8 收費開了、一個帳戶都還沒連:on 照給(連接框要先講)", J(await F({ accounts: [], builder_fee: BF }).hl.fee({ env: "local" })) === J({ on: true, accounts: [] }));
    { const R = F({ accounts: [row("hyperliquid", M1, false, { approved: false }), row("hyperliquid__a2", M2, false)], builder_fee: BF }), r = await R.hl.fee({ env: "local" });
      ok("8 api 開關關著(清單照給、ask 全是 false):一個都不請,授權頁照開得了", J(r) === J({ on: true, accounts: [{ account: "hyperliquid", ask: false, g: 0 }, { account: "hyperliquid__a2", ask: false, g: 1 }] })
        && await R.hl.feePage({ env: "local", account: "hyperliquid__a2", lang: "zh" }) !== false && /hyperliquid\/connect\?fee=1&.*acct=hyperliquid__a2/.test(R.opened[0]), [r, R.opened]); }
    ok("8 只收這個視角的;ask 不是 true 就不問", J((await F({ accounts: [row("hyperliquid", M1, true, { place: "cloud" }), row("hyperliquid__a2", M2, "yes")], builder_fee: BF }).hl.fee({ env: "local" })).accounts) === J([{ account: "hyperliquid__a2", ask: false, g: 0 }]));
    { const R = F({ accounts: [row("hyperliquid", M1, true, { place: "cloud", network: "testnet" })], builder_fee: BF }); const r = await R.hl.fee({ env: "cloud" }); await R.hl.feePage({ env: "cloud", account: "hyperliquid", lang: "zh" });
      ok("8 雲端:不帶這台電腦的地址;網址沒有 local、網路照 api", r.accounts.length === 1 && !("hl_addresses" in R.posts[0][1]) && R.opened[0] === "https://blave.org/agent/zh/hyperliquid/connect?fee=1&net=testnet&acct=hyperliquid", R.opened); }
  }

  // ── 7 ──
  { const all = J(rigs.map((R) => [R.posts, R.opened, R.logs, R.outs]));
    ok("7 送 api、開頁、log、回畫面的都沒有私鑰與密文", !/([1-9])\1{40}/.test(all.replace(/0x9{40}/g, "")) && !/sealed/.test(all.replace(/the sealed key did not open/g, "")));
    const src = fs.readFileSync(path.join(__dirname, "..", "shell", "hyperliquid_local.js"), "utf8"); ok("7 不依賴 electron", !/require\("electron"\)/.test(src)); }
  rigs.forEach((R) => fs.rmSync(R.dir, { recursive: true, force: true }));
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
