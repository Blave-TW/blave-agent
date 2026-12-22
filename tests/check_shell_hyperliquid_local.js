// Hyperliquid 連接,主行程這一側(shell/hyperliquid_local.js)+ daemon.js 的 hyperliquid_local 那道閘。
// 假 daemon 照 spec hyperliquid-trading §26.2-f 的形狀、假 api 照 §26.2-c。不起 Electron、不連網、不簽任何東西;私鑰是固定的假值。
//   1. 封裝:info／AAD／op 鍵名／上限跟 runtime/hyperliquid_connect.py 同一組(那支不在這棵樹上時講出來);換一把 secret 打不開
//   2. 這台電腦:keygen → /pending → 開簽章頁 → status store → 存好讀得回來 → 才送 stored → 回報 bound;存不了就不送 stored
//   3. 驗證碼關卡:帶碼重送沿用同一把;api 不收就不開頁
//   4. 拒收、過期、daemon 在 stored 之後重啟、連按兩次
//   5. 補交:一次啟動交一次;記錄收斂;丟掉的條件;私鑰不見要看得出來
//   6. 替雲端:同一顆 request_id 重問、碼照抄
//   7. 任何回給畫面的、寫 log 的、送 api 的都沒有私鑰
// 跑法:node tests/check_shell_hyperliquid_local.js
const fs = require("fs"), os = require("os"), path = require("path");
const H = require("../shell/hyperliquid_local"), D = require("../shell/daemon");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const J = JSON.stringify, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f) => { for (let i = 0; i < 400; i++) { if (f()) return true; await sleep(5); } return false; };
const SECRET = "s".repeat(64), addr = (c) => "0x" + c.repeat(40), key = (c) => "0x" + c.repeat(64);

function rig(o = {}) {
  const dir = o.dir || fs.mkdtempSync(path.join(os.tmpdir(), "hl-local-"));
  const R = { dir, order: [], posts: [], opened: [], logs: [], outs: [], clock: 1e12, started: 1, n: 0, secret: SECRET, alive: true, report: {}, login: true, canSeal: true, failWrite: false,
    status: () => ({ phase: "pending" }), stored: () => ({ ok: true, result: { phase: "bound", account: "hyperliquid" } }), secrets: () => ({ ok: true, result: { secrets: 1, refused: 0 } }),
    api: (u, b) => ({ status: 200, body: b.pending_id ? { ok: true } : { pending_id: "p".repeat(32), network: "testnet" } }) };
  R.agent = () => addr("abcdef"[R.n - 1]); R.key = () => key(String(R.n));
  const host = {
    status: () => ({ alive: R.alive, startedAt: R.started, report: R.report }),
    sealHyperliquid: (x) => H.sealFor(R.secret, x), openHyperliquid: (b) => H.openFor(R.secret, b),
    send: async (cmd, a, opt) => {
      if (cmd !== "hyperliquid_local" || !opt || opt.trusted !== true || !D.argsOk(cmd, a, true)) throw new Error("daemon.js would refuse this: " + J(a));
      R.order.push(a.op);
      if (a.op === "keygen") { if (R.keygenErr) return { ok: false, error: R.keygenErr }; R.n++; R.kgAccount = a.account;
        return { ok: true, result: { phase: "pending", account: a.account, agent_address: R.agent(), agent_name: "blave-ab12-a", valid_until: 1e12 + 1, expires_in: 1800, network: "testnet", short: "ab12" } }; }
      if (a.op === "status") { const s = R.status(a.agent_address); return s.error ? { ok: false, error: s.error } : { ok: true, result: s }; }
      if (a.op === "stored") { R.fileAtStored = fs.existsSync(path.join(dir, "hyperliquid.bin")); return R.stored(a.agent_address); }
      R.handed = a.sealed.map((b) => H.openFor(R.secret, b)); return R.secrets(a);
    } };
  const enc = (v) => Buffer.from("X" + Buffer.from(v).toString("base64").split("").reverse().join(""));
  const hl = H.createHyperliquid({ userData: dir, apiBase: "https://api.test", pollMs: 1, now: () => R.clock, host: () => (R.noHost ? null : host),
    seal: { available: () => R.canSeal, encrypt: (v) => { if (R.failWrite) throw new Error("x"); return enc(v); }, decrypt: (b) => { if (R.noDecrypt) throw new Error("x"); return Buffer.from(b.toString().slice(1).split("").reverse().join(""), "base64").toString(); } },
    creds: () => (R.login ? { token: "tok", appSecret: "sec", who: "w" } : null), log: (m) => R.logs.push(m), open: (u) => R.opened.push(u),
    post: async (u, b) => { R.posts.push([u.replace("https://api.test", ""), b]); const r = R.api(u, b); if (!r) throw new Error("offline"); return r; } });
  R.hl = hl;
  R.connect = async (a) => { const r = await hl.connect({ env: "local", account: "new", lang: "zh", ...a }); R.outs.push(r); return r; };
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
    ok("1 四個 op 的鍵跟 runtime LOCAL_OPS 同一組", /LOCAL_OPS = \{"keygen": \{"op", "account", "purpose"\}, "status": \{"op", "agent_address"\},\s*"stored": \{"op", "agent_address"\}, "secrets": \{"op", "sealed"\}\}/.test(rt));
  }
  const kg = { op: "keygen", account: "new", purpose: "bind" };
  ok("1 daemon.js:只有主行程送得出;畫面那條與沒標 trusted 的都擋", D.MAIN_ONLY_COMMANDS.has("hyperliquid_local") && !D.UI_COMMANDS.has("hyperliquid_local") && D.argsOk("hyperliquid_local", kg, true) && !D.argsOk("hyperliquid_local", kg));
  ok("1 形狀不對擋:別家帳戶、撤銷、多一個鍵、大寫地址、空清單、九把、不是 base64", [{ ...kg, account: "binance" }, { ...kg, account: "hyperliquid__a1x" }, { ...kg, purpose: "revoke" }, { ...kg, x: 1 }, { op: "status", agent_address: addr("A") },
    { op: "stored" }, { op: "secrets", sealed: [] }, { op: "secrets", sealed: Array(9).fill(b) }, { op: "secrets", sealed: ["{}"] }, { op: "revoke" }].every((a) => !D.argsOk("hyperliquid_local", a, true)));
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
    R.status = () => R.store(); await R.connect({ account: "hyperliquid" }); await R.phase("bound");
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
  { const R = rig(); R.status = () => R.store(); R.stored = () => { R.status = () => ({ phase: "expired" }); return { ok: false, error: "UNKNOWN_RESULT" }; }; await R.connect(); await R.phase("expired");
    ok("4 stored 之後 daemon 不記得了:私鑰留著(可能已經綁好)", J(Object.keys(R.keys())) === J([addr("a")]) && R.keys()[addr("a")].account === null);
    R.report = { hl_addresses: { accounts: { hyperliquid: { main: addr("9"), agent: addr("a") } } } }; R.started = 2; await R.hl.resync({ alive: true, startedAt: 2, report: R.report });
    ok("4 回報列著它:認成綁好、補交過去", R.keys()[addr("a")].account === "hyperliquid" && J(R.handed) === J([{ agent: addr("a"), secret: key("1") }])); }
  { const R = rig(); R.report = { hl_addresses: { accounts: { hyperliquid__a2: { agent: addr("a") } } } }; R.status = () => ({ phase: "expired" }); await R.connect();
    ok("4 daemon 說過期、回報卻列著它 = 綁好了", await R.phase("bound") && R.hl.state().account === "hyperliquid__a2"); }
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
    R.hl.forgetWhenGone("hyperliquid"); await R.hl.resync(st()); ok("5 平倉後解除:回報還列著就留著", Object.keys(R.keys()).length === 1);
    await R.hl.resync(st({ report: { error: "x" } })); ok("5 讀不到回報:留著", Object.keys(R.keys()).length === 1);
    await R.hl.resync(st({ report: { venues: {} } })); ok("5 機器真的刪了才丟、檔案一起拿掉", !fs.existsSync(path.join(R.dir, "hyperliquid.bin")));
    await R.hl.resync(st()); await R.hl.resync(st()); ok("5 .env 綁著、這裡沒有私鑰:看得出是哪個帳戶,log 只記一次", J(R.hl.keyLost()) === J(["hyperliquid"]) && R.logs.filter((m) => /no stored key/.test(m)).length === 1); }
  { const R = rig(); R.status = () => R.store(); R.stored = () => ({ ok: true, result: { phase: "bound", account: "hyperliquid__a2" } }); await R.connect(); await R.phase("bound"); const id = R.hl.state().account, gone = (report) => R.hl.resync({ alive: true, startedAt: 7, report });
    R.hl.forgetWhenGone(id); await gone({ venues: {} }); ok("5 加出來的帳戶平倉後解除:回報沒有地址那欄就不丟", id === "hyperliquid__a2" && Object.keys(R.keys()).length === 1, id);
    await gone({ venues: {}, hl_addresses: { accounts: {} } }); ok("5 …地址那欄在、沒列它才丟", !Object.keys(R.keys()).length); }
  { const C = require("../shell/daemon").CLOSING_RE; ok("5 平倉後解除:只有真的開始平倉才掛著等", ["started", "already_running", "restart_stopped:started"].every((x) => C.test("close_then_unbind=" + x)) && ["held", "market_closed", "unsupported", "flatten_busy", "not_bound"].every((x) => !C.test("close_then_unbind=" + x))
    && /else if \(D\.CLOSING_RE\.test\(String\(result \|\| ""\)\)\) hyperliquid\(\)\.forgetWhenGone/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"))); }
  { const R = rig(); R.status = () => R.store(); await R.connect(); await R.phase("bound"); R.hl.forget("hyperliquid__a1"); ok("5 解除別的帳戶:不動這一把", Object.keys(R.keys()).length === 1); R.hl.forget("hyperliquid"); ok("5 解除這一個:丟掉", !Object.keys(R.keys()).length); }
  { const R = rig(); R.status = () => R.store(); await R.connect(); await R.phase("bound"); R.noDecrypt = true; const rep = { alive: true, startedAt: 9, report: { hl_addresses: { accounts: { hyperliquid: { agent: addr("a") } } } } };
    R.order.length = 0; await R.hl.resync(rep); ok("5 檔案在、解不開:不送、不刪、看得出來", !R.order.length && J(R.hl.keyLost()) === J(["hyperliquid"]) && fs.existsSync(path.join(R.dir, "hyperliquid.bin")));
    const before = fs.readFileSync(path.join(R.dir, "hyperliquid.bin")), aside = path.join(R.dir, "hyperliquid.bin.unreadable"); let n = 0; R.status = () => { if (++n === 4) R.noDecrypt = false; return R.store(); };
    await R.connect({ account: "hyperliquid" }); ok("5 重新連接:解不開的舊檔搬到旁邊,重試幾次都不蓋掉", await R.phase("bound") && fs.readFileSync(aside).equals(before) && J(Object.keys(R.keys())) === J([addr("b")])); }
  { const R = rig(); R.status = () => R.store(); R.stored = () => { R.status = () => ({ phase: "expired" }); return { ok: false, error: "UNKNOWN_RESULT" }; }; await R.connect(); await R.phase("expired"); await R.connect(); await R.phase("expired");
    R.clock += 25 * 3600000; const seen = { alive: true, startedAt: 3, report: { venues: {} } }; await R.hl.resync(seen); ok("5 沒綁成的:回報沒有地址那欄就不刪", R.keys()[addr("a")] !== undefined);
    seen.report.hl_addresses = { accounts: {} }; await R.hl.resync(seen); ok("5 沒綁成的:一天後、回報沒列它才丟", R.keys()[addr("a")] === undefined, Object.keys(R.keys())); }

  // ── 6 ──
  { const R = rig(); let n = 0; R.api = () => (++n === 1 ? null : { status: 200, body: { pending_id: "c".repeat(32), network: "mainnet" } });
    const r = await R.connect({ env: "cloud", account: "hyperliquid__a2", lang: "en" });
    ok("6 雲端:不碰這台電腦的 daemon、開頁、沒回應就用同一顆 request_id 再問", r.code === "OK" && !R.order.length && R.posts.length === 2 && R.posts[0][0] === "/oauth/desktop/hyperliquid/connect" && R.posts[0][1].request_id === R.posts[1][1].request_id
      && R.opened[0] === "https://blave.org/agent/en/hyperliquid/connect?p=" + "c".repeat(32) + "&net=mainnet" && R.hl.reopen("cloud") && R.opened.length === 2, R.opened);
    ok("6 body 只有契約那幾欄", J(Object.keys(R.posts[0][1]).sort()) === J(["account", "app_secret", "lang", "request_id", "token"]));
    R.api = () => ({ status: 409, body: { error_code: "MACHINE_NOT_RUNNING", machine_state: "starting" } }); const x = await R.connect({ env: "cloud" }); ok("6 主機沒在跑:代號與狀態", x.code === "MACHINE_NOT_RUNNING" && x.detail.machineState === "starting" && R.hl.reopen("cloud") === false, x);
    R.api = () => ({ status: 400, body: { error_code: "BAD_COMMAND", error: "ACCOUNT_LIMIT" } }); ok("6 帳戶滿了:帶 refused", (await R.connect({ env: "cloud" })).detail.refused === "ACCOUNT_LIMIT"); }
  { const R = rig(); await R.connect(); await R.connect({ env: "cloud" }); R.status = () => R.store(); ok("6 中途改連雲端:這台電腦那條照樣接完", await R.phase("bound")); }

  // ── 7 ──
  { const all = J(rigs.map((R) => [R.posts, R.opened, R.logs, R.outs]));
    ok("7 送 api、開頁、log、回畫面的都沒有私鑰與密文", !/([1-9])\1{40}/.test(all.replace(/0x9{40}/g, "")) && !/sealed/.test(all.replace(/the sealed key did not open/g, "")));
    const src = fs.readFileSync(path.join(__dirname, "..", "shell", "hyperliquid_local.js"), "utf8"); ok("7 不依賴 electron", !/require\("electron"\)/.test(src)); }
  rigs.forEach((R) => fs.rmSync(R.dir, { recursive: true, force: true }));
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
