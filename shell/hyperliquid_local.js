/* Hyperliquid 連接(電腦版)— 主行程這一側;畫面在 renderer/trade.js 的連接框,機器端在 runtime/hyperliquid_connect.py。
   契約 spec hyperliquid-trading §26.2-f(這台電腦)、§26.2-c(api)。兩條:
   - 這台電腦:daemon 產生 API 錢包(keygen)→ 公開地址交 api 換 pending_id → 系統瀏覽器開簽章頁 → 每 10 秒問 daemon(status)
     → 確認過的私鑰封裝交回來(phase store)→ safeStorage 存好、讀得回來 → 才送 stored,daemon 這時才寫 .env。
     順序不能反:先寫 .env 而這裡沒存到,daemon 一重啟私鑰就沒了,出場單送不出去。
   - 替雲端主機:只打 api /oauth/desktop/hyperliquid/connect 拿 pending_id 開頁面,私鑰從頭到尾在主機上。
   私鑰只在這個行程的記憶體與 hyperliquid.bin(safeStorage)。回給畫面的只有代號與帳戶 id;不 log、不進埋點。
   Windows 的 safeStorage 是 DPAPI:同一個 Windows 使用者跑的程式(含本機 agent)都解得開,擋的是別的使用者與檔案被拷走,跟券商憑證同一級。沒在 Windows 實測。
   不依賴 electron(tests/check_shell_hyperliquid_local.js 直接 require)。 */
const fs = require("fs"), path = require("path"), crypto = require("crypto");

const SEAL_INFO = "blave-hl-seal-v1", SEAL_AAD = "blave-hl-v1";   // = runtime/hyperliquid_connect._SEAL_INFO / _SEAL_AAD
const SEALED_MAX = 8, SEALED_MAX_CHARS = 4096;                    // = 同檔同名
const LOCAL_ENDPOINT = "/oauth/desktop/hyperliquid/pending", CLOUD_ENDPOINT = "/oauth/desktop/hyperliquid/connect";
const FEE_ENDPOINT = "/oauth/desktop/hyperliquid/fee", FEE_RATE = "0.02%";   // Blave 費(spec §6.3b);畫面的字寫死 0.02%,api 給別的費率就當沒有
const FEE_WAIT_MS = 3000, FEE_AGAIN_MS = 1000;   // 開授權頁前等 api 收下地址最多這麼久;開了一頁之後這麼久內不再開第二頁
const ADDR_RE = /^0x[0-9a-f]{40}$/, SECRET_RE = /^0x[0-9a-f]{64}$/, PID_RE = /^[A-Za-z0-9_-]{16,64}$/;
const ACCOUNT_RE = /^hyperliquid(?:__a[0-9]{1,3})?$/, B64_RE = /^[A-Za-z0-9+/]+={0,2}$/;
const POLL_MS = 10000;                 // 只問本機 daemon;它自己每 STATUS_EVERY_S(30 秒)才問一次 Hyperliquid,中間直接回 pending
const GIVE_UP_MS = 37 * 60 * 1000;     // daemon 35 分鐘(LAST_LOOK_S)後一定回 expired;多兩分鐘等它
const RESEND_EVERY_MS = 30000;
const BROKEN_AFTER_MS = 30000, BROKEN_TRIES = 3;       // 解不開要連續這麼久、這麼多次才當成檔案真的壞掉
const RECOVER_EVERY_MS = 600000;                       // 搬走的那幾份多久再試一次
const STALE_MS = 24 * 3600 * 1000, STALE_SEEN_MS = 600000;   // 沒綁著的私鑰:一天沒列、而且這次開 app 看了十分鐘才清
const LOST_AFTER_MS = 90000;                           // 綁著的那把 daemon 起來這麼久還沒拿到 = 不見了(中間送過三次)
const BOUND_WAIT_MS = 120000;                          // 機器說綁好、沒說是哪個帳戶,或重啟後不記得:最多等這麼久看回報
const REPORT_TRIES = 6;

// 簽章頁(web):網址只帶 pending_id 與網路;地址由 api 照登入的人給,頁面要登入同一個 Blave 帳號
const signUrl = (f) => "https://blave.org/agent/" + (f.lang === "zh" ? "zh" : "en") + "/hyperliquid/connect?p=" + encodeURIComponent(f.pid) + "&net=" + f.net;
// 同一頁的另一個入口:沒有待簽列,只管 Blave 費的同意與撤銷。網址一樣不帶地址;acct = 帳戶 id,頁面先畫那一個;from=ask = 從總覽那條邀請來的
const feeUrl = (f) => "https://blave.org/agent/" + (f.lang === "zh" ? "zh" : "en") + "/hyperliquid/connect?fee=1&net=" + f.net + (f.local ? "&local=1" : "") + "&acct=" + f.account + (f.ask ? "&from=ask" : "");
const deriveKey = (secret) => crypto.createHmac("sha256", secret).update(SEAL_INFO).digest();
function sealFor(secret, obj) {
  const nonce = crypto.randomBytes(12), c = crypto.createCipheriv("aes-256-gcm", deriveKey(secret), nonce);
  c.setAAD(Buffer.from(SEAL_AAD));
  const ct = Buffer.concat([c.update(JSON.stringify(obj), "utf8"), c.final()]);
  return Buffer.concat([nonce, ct, c.getAuthTag()]).toString("base64");
}
/* daemon 封的那一包 → { agent, secret };形狀不對、別家的密文、換過 secret 都是 null(原因不外傳) */
function openFor(secret, blob) {
  try {
    if (typeof blob !== "string" || blob.length > SEALED_MAX_CHARS) return null;
    const raw = Buffer.from(blob, "base64");
    const d = crypto.createDecipheriv("aes-256-gcm", deriveKey(secret), raw.subarray(0, 12), { authTagLength: 16 });
    d.setAAD(Buffer.from(SEAL_AAD)); d.setAuthTag(raw.subarray(raw.length - 16));
    const o = JSON.parse(Buffer.concat([d.update(raw.subarray(12, raw.length - 16)), d.final()]).toString("utf8"));
    return o && ADDR_RE.test(o.agent) && SECRET_RE.test(o.secret) ? { agent: o.agent, secret: o.secret } : null;
  } catch (_) { return null; }
}

/* daemon.js argsOk 用:四個 op 各自剛好那幾個鍵(= runtime LOCAL_OPS)。電腦版不送 purpose revoke(daemon 與 api 都拒收) */
function argsOk(a) {
  const keys = Object.keys(a).sort().join();
  if (a.op === "keygen") return a.purpose === "bind" && (a.account === "new" ? keys === "account,can_add,op,purpose" && typeof a.can_add === "boolean" : keys === "account,op,purpose" && typeof a.account === "string" && ACCOUNT_RE.test(a.account));
  if (a.op === "status" || a.op === "stored") return keys === "agent_address,op" && typeof a.agent_address === "string" && ADDR_RE.test(a.agent_address);
  if (a.op === "secrets") return keys === "op,sealed" && Array.isArray(a.sealed) && a.sealed.length >= 1 && a.sealed.length <= SEALED_MAX
    && a.sealed.every((b) => typeof b === "string" && b.length <= SEALED_MAX_CHARS && B64_RE.test(b));
  return false;
}
// "ValueError: SINGLE_ONLY: …" → SINGLE_ONLY;daemon.js 自己的代號(DAEMON_DOWN、TIMEOUT…)原樣;其他 = UNKNOWN。原句不外傳
function codeOf(r) {
  const e = String((r && r.error) || ""), m = /^(?:[A-Za-z]+: )?([A-Z][A-Z0-9_]{2,40})(?::|$)/.exec(e);
  return m ? m[1] : "UNKNOWN";
}

function createHyperliquid({ userData, seal, host, post, apiBase, creds, appVersion = null, open, canAdd = async () => false, now = Date.now, pollMs = POLL_MS, feeWaitMs = FEE_WAIT_MS, log = () => {} }) {
  const file = path.join(userData, "hyperliquid.bin");
  let flow = null, cloud = null, seq = 0, cloudSeq = 0;
  let hand = { started: null, took: new Set(), tries: new Map(), at: -Infinity }, handing = false;   // 這次啟動的 daemon 收下了哪幾把
  let recovered = { started: null, at: 0 };
  const miss = new Map(), lost = new Map(), unlisted = new Map();   // agent → 從什麼時候開始沒交到 / { id } 不見了 / 這次開 app 從什麼時候開始沒列它

  // ── 存 ── { [agent]: { secret, account(還沒確認綁好 = null), at, off?(從什麼時候起回報沒列它) } }
  // 私鑰只有這一份:讀不到、這次解不開都不動原檔;真的壞掉(broken)才另存,而且不蓋掉之前另存的
  let bad = null;   // 連續解不開 { since, n, corrupt }
  function parse(raw) {
    let text; try { text = seal.decrypt(raw); } catch (_) { return { why: "locked" }; }
    try {
      const d = JSON.parse(text), keys = {};
      if (d.kind !== "hyperliquid" || !d.keys || typeof d.keys !== "object") return { why: "corrupt" };
      Object.keys(d.keys).forEach((a) => { const v = d.keys[a]; if (ADDR_RE.test(a) && v && SECRET_RE.test(v.secret)) keys[a] = { secret: v.secret, account: ACCOUNT_RE.test(String(v.account)) ? v.account : null, at: Number(v.at) || 0, ...(Number(v.off) > 0 ? { off: Number(v.off) } : {}) }; });
      return { keys };
    } catch (_) { return { why: "corrupt" }; }
  }
  function load() {
    let raw; try { raw = fs.readFileSync(file); } catch (e) { if (e && e.code === "ENOENT") { bad = null; return { ok: true, keys: {} }; } return { ok: false, keys: {} }; }
    const p = parse(raw);
    if (p.keys) { bad = null; return { ok: true, keys: p.keys }; }
    bad = { since: bad ? bad.since : now(), n: (bad ? bad.n : 0) + 1, corrupt: p.why === "corrupt" };
    return { ok: false, keys: {} };
  }
  // 檔案真的壞掉:解得開但內容不對;或連續解不開,而加密儲存本身是好的(現封現解一次)。讀檔失敗不算
  function broken() {
    if (!bad || (!bad.corrupt && (bad.n < BROKEN_TRIES || now() - bad.since < BROKEN_AFTER_MS))) return false;
    try { return seal.available() && seal.decrypt(seal.encrypt("probe")) === "probe"; } catch (_) { return false; }
  }
  const asides = () => { try { return fs.readdirSync(userData).filter((f) => f.startsWith(path.basename(file) + ".unreadable")).map((f) => path.join(userData, f)); } catch (_) { return []; } };
  function asideName() { const base = file + ".unreadable-" + now(); let f = base; for (let i = 1; fs.existsSync(f); i++) f = base + "-" + i; return f; }
  function toDisk(f, flags, data) { const fd = fs.openSync(f, flags, 0o600); try { if (data) for (let i = 0; i < data.length;) i += fs.writeSync(fd, data, i); fs.fsyncSync(fd); } finally { fs.closeSync(fd); } }
  // aside = 舊檔壞了,另存再換:新的先寫好,寫不下去時舊檔還在原位
  function save(keys, aside) {
    if (!seal.available()) throw new Error("NO_SEAL");
    const tmp = file + ".tmp";
    fs.mkdirSync(userData, { recursive: true });
    toDisk(tmp, "w", seal.encrypt(JSON.stringify({ kind: "hyperliquid", v: 1, keys })));
    if (aside) fs.renameSync(file, asideName());
    fs.renameSync(tmp, file);
    if (process.platform !== "win32") try { toDisk(userData, "r"); } catch (_) { /* 有的檔案系統不給對資料夾做 */ }
  }
  // 存一把並讀回來比對;讀得回來才算存好。舊檔這次讀不到就不存(下一輪再試):裡面還有別的帳戶的
  function keep(agent, secret) {
    try {
      const cur = load();
      if (!cur.ok && !broken()) return false;
      const was = cur.keys[agent];
      if (!was || was.secret !== secret) save({ ...cur.keys, [agent]: { secret, account: was ? was.account : null, at: now() } }, !cur.ok);
      const back = load();
      return back.ok && !!back.keys[agent] && back.keys[agent].secret === secret;
    } catch (_) { return false; }
  }
  // 搬走的那幾份再試一次:解得開就把主檔沒有的合回來,讀回來都在才拿掉那一份
  function recover() {
    for (const f of asides()) {
      let p; try { p = parse(fs.readFileSync(f)); } catch (_) { continue; }
      const cur = load(); if (!p.keys || !cur.ok) continue;
      const add = Object.keys(p.keys).filter((a) => !cur.keys[a]);
      try {
        if (add.length) save({ ...Object.fromEntries(add.map((a) => [a, { ...p.keys[a], off: undefined }])), ...cur.keys });
        const back = load(); if (back.ok && Object.keys(p.keys).every((a) => back.keys[a])) fs.unlinkSync(f);
      } catch (_) { /* 留著,下次再試 */ }
    }
  }
  // 綁好:這把記上帳戶,同一個帳戶的舊那把丟掉(續期)。回報說舊那把其實是別的帳戶綁著的就留
  function markBound(agent, account, on) {
    const cur = load(); if (!cur.ok || !cur.keys[agent] || !ACCOUNT_RE.test(String(account))) return;
    const keys = {};
    Object.keys(cur.keys).forEach((a) => { if (a === agent) keys[a] = { ...cur.keys[a], account, off: undefined }; else if (cur.keys[a].account !== account || (on[a] && on[a] !== account)) keys[a] = cur.keys[a]; });
    try { save(keys); } catch (_) { /* 舊那把多留著:daemon 照 .env 標記只收對得上的 */ }
  }
  function dropKeys(pred) {
    const cur = load(); if (!cur.ok) return;
    const left = {}; let n = 0;
    Object.keys(cur.keys).forEach((a) => { if (pred(a, cur.keys[a])) n++; else left[a] = cur.keys[a]; });
    if (!n) return;
    try { if (Object.keys(left).length) save(left); else fs.unlinkSync(file); } catch (_) { /* 留著的打不進 daemon */ }
  }
  /* 解除綁定(機器上的已經拿掉):account = 帳戶 id */
  function forget(account) { lost.forEach((id, a) => { if (id === account) lost.delete(a); }); dropKeys((_a, v) => v.account === account); }

  // ── 送 ──
  async function send(op, extra, timeoutMs) {
    const h = host(); if (!h) return { ok: false, error: "DAEMON_DOWN" };
    try { return await h.send("hyperliquid_local", { op, ...extra }, { trusted: true, timeoutMs: timeoutMs || 45000 }); } catch (_) { return { ok: false, error: "UNKNOWN" }; }
  }
  async function api(endpoint, body) {
    const c = creds(); if (!c) return { status: 0, code: "NO_LOGIN", body: {} };
    let res = null; try { res = await post(apiBase + endpoint, { ...body, token: c.token, app_secret: c.appSecret, ...(appVersion ? { app_version: appVersion } : {}) }); } catch (_) { /* 連不上 */ }
    const b = res && res.body && typeof res.body === "object" ? res.body : {};
    return { status: (res && res.status) || 0, body: b, res, code: null };
  }
  /* api 的拒收 → { code, detail };雲端指令那一套(cloudcmd.interpret)認得的照它,這兩支多的三個自己認 */
  function refused(r) {
    if (r.code) return { code: r.code, detail: {} };
    if (r.status === 403 && r.body.error_code === "UNAVAILABLE") return { code: "UNAVAILABLE", detail: {} };
    if (r.status === 409 && r.body.error_code === "OTHER_ACCOUNT_BOUND") return { code: "OTHER_ACCOUNT_BOUND", detail: /^[a-z0-9]{2,20}$/.test(String(r.body.venue)) ? { venue: r.body.venue } : {} };
    const { interpret, teamRefusal } = require("./cloudcmd"), i = interpret(r.res);
    if (i.gate) return { code: i.code, detail: i.gate };
    const team = teamRefusal({ ok: false, error: i.code, lock: i.lock });
    return { code: i.code, detail: Object.assign({}, team ? { team } : {}, i.refused ? { refused: i.refused } : {}, i.moved ? { moved: true } : {}, i.machineState ? { machineState: i.machineState } : {}) };
  }
  const answer = (r) => (r.status === 200 && PID_RE.test(String(r.body.pending_id)) && (r.body.network === "mainnet" || r.body.network === "testnet")
    ? { pid: r.body.pending_id, net: r.body.network } : null);
  const started = () => { const h = host(); try { return h ? h.status().startedAt : null; } catch (_) { return null; } };
  const report = () => { const h = host(); try { return (h && h.status().report) || null; } catch (_) { return null; } };
  const page = (f) => open(signUrl(f));
  const end = (f, phase, code) => { f.phase = phase; f.code = code || null; f.ack = null; };

  // ── 這台電腦 ──
  function goodAck(a) {
    return !!a && a.phase === "pending" && ADDR_RE.test(String(a.agent_address)) && typeof a.agent_name === "string" && !!a.agent_name
      && Number.isInteger(a.valid_until) && Number.isInteger(a.expires_in) && (a.network === "mainnet" || a.network === "testnet");
  }
  /* 沒過驗證碼關卡的那一把還在 daemon 手上:帶碼重送沿用它,不再產生一把 */
  async function connectLocal({ account, lang, code }) {
    if (!seal.available()) return { code: "NO_SEAL", detail: {} };   // keygen 之前就擋:存不了的不產生
    if (!load().ok && !broken()) return { code: "STORE_UNREADABLE", detail: {} };   // 存著別的帳戶私鑰的檔這次讀不到:簽了也存不進去
    if (!creds()) return { code: "NO_LOGIN", detail: {} };
    let f = flow && flow.phase === "gate" && flow.account === account && flow.ack && now() - flow.madeAt < flow.ack.expires_in * 1000 ? flow : null;
    if (!f) {
      const mine = ++seq;
      flow = null;   // 同一個帳戶 daemon 只留一把;舊那條的輪詢看 seq 自己停
      // 新增:帶上 api 的本機新增帳戶名單(account_status.can_add_local),已經綁著別的而且不是 true 時 daemon 回 SINGLE_ONLY;問不到(null)當不是
      const can = account === "new" ? await canAdd().catch(() => null) : null;
      const args = account === "new" ? { account, purpose: "bind", can_add: can === true } : { account, purpose: "bind" };
      if (mine !== seq) return { code: "REPLACED", detail: {} };
      // 名單沒問到、又連著模擬:連上是加在旁邊還是取代它,這時講不準,不往下走
      const venues = (report() || {}).venues || {};
      if (account === "new" && can === null && venues.paper && venues.paper.credentials) return { code: "OFFLINE", detail: {} };
      const r = await send("keygen", args);
      if (mine !== seq) return { code: "REPLACED", detail: {} };
      if (!r || !r.ok) { const c = codeOf(r); return { code: c === "SINGLE_ONLY" && can === null ? "OFFLINE" : c, detail: {} }; }   // 名單沒問到:原因是連不上,不是只能連一個
      if (!goodAck(r.result)) return { code: "UNKNOWN", detail: {} };
      f = flow = { account, ack: r.result, agent: r.result.agent_address, madeAt: now(), phase: "gate", code: null, pid: null, net: r.result.network, name: r.result.agent_name, bound: null };
    }
    f.lang = lang;
    const a = f.ack, hl = (report() || {}).hl_addresses, left = a.expires_in - Math.floor((now() - f.madeAt) / 1000);
    const body = { phase: "pending", account, purpose: "bind", agent_address: a.agent_address, agent_name: a.agent_name, valid_until: a.valid_until, network: a.network,
      expires_in: Math.max(1, left), lang };
    if (typeof a.short === "string") body.short = a.short;
    if (hl && typeof hl === "object") body.hl_addresses = hl;
    if (a.renew_any_mode === true) body.renew_any_mode = true;   // 續期:哪一種帳戶模式都收(runtime hyperliquid_connect),簽章頁照它放行
    if (code) body.key_change_code = code;
    const r = await api(LOCAL_ENDPOINT, body), got = answer(r);
    if (f !== flow) return { code: "REPLACED", detail: {} };
    if (!got) return refused(r);
    if (got.net !== a.network) { flow = null; return { code: "NETWORK_MISMATCH", detail: {} }; }
    f.pid = got.pid; f.phase = "waiting"; f.polling = watch(f);
    page(f);
    return { code: "OK", detail: {} };
  }
  // 綁好了收尾。沒說是哪個帳戶就不猜:猜錯會把別的帳戶的私鑰當成舊的丟掉。等回報列出來,等不到也收尾,由 settle 補記
  function settleBound(f, account) {
    const on = listed(report()), at = account || on[f.agent] || null;
    if (!f.boundAt) f.boundAt = now();
    if (!at && now() - f.boundAt < BOUND_WAIT_MS) return;
    f.bound = at; miss.clear(); lost.forEach((id, a) => { if (id === at || a === f.agent) lost.delete(a); });
    if (at) markBound(f.agent, at, on);
    end(f, "bound");
  }
  /* 一輪:問 daemon 現在怎樣;確認過就存、存好才送 stored。任何一步沒成就下一輪從 status 重來(daemon 會再給同一包) */
  async function step(f) {
    const run = started(), r = await send("status", { agent_address: f.agent });
    if (f !== flow || !r || !r.ok || !r.result) return;   // 沒問到:下一輪再問
    let s = r.result;
    if (s.phase === "store") {
      const h = host(), o = h && typeof h.openHyperliquid === "function" ? h.openHyperliquid(s.sealed) : null;
      if (!o || o.agent !== f.agent) { log("hyperliquid: the sealed key did not open"); return; }
      if (!keep(o.agent, o.secret)) { log("hyperliquid: the key could not be stored on this computer"); return; }
      f.sentAt = now();
      const d = await send("stored", { agent_address: f.agent });
      if (!d || !d.ok || !d.result) return;
      s = d.result;
    }
    // daemon 寫好 .env 之後、回條之前重啟過:它不記得這把,只回 expired。回報列著它(或它先前說過綁好)= 其實綁好了,
    // 但它手上沒有私鑰:這裡不記成交過,由 resync 補交
    if (s.phase === "expired" && (f.boundAt || listed(report())[f.agent])) return settleBound(f, null);
    // 交過 stored 的那把可能已經綁好、只是重啟後的回報還沒來:先等,不馬上說過期
    if (s.phase === "expired" && f.sentAt) { if (!f.goneAt) f.goneAt = now(); if (now() - f.goneAt < BOUND_WAIT_MS) return; }
    if (s.phase === "bound") {
      if (run !== null && run === started()) handed(run).took.add(f.agent);   // 這支 daemon 手上就有這一把
      settleBound(f, ACCOUNT_RE.test(String(s.account)) ? s.account : null);
    } else if (s.phase === "refused") {
      dropKeys((a, v) => a === f.agent && !v.account);
      end(f, "refused", typeof s.code === "string" && /^[A-Z_]{3,40}$/.test(s.code) ? s.code : "UNKNOWN");
    } else if (s.phase === "expired") end(f, "expired");   // 存過的不刪:見 settle
  }
  async function watch(f) {
    while (f === flow && f.phase === "waiting") {
      await new Promise((r) => { const tm = setTimeout(r, pollMs); if (tm.unref) tm.unref(); });
      if (f !== flow) return;
      await step(f);
      if (f.phase === "waiting" && f.boundAt) settleBound(f, null);   // 說過綁好之後問不到了也要收尾
      if (f.phase === "waiting" && !f.boundAt && now() - f.madeAt > GIVE_UP_MS + (f.goneAt ? BOUND_WAIT_MS : 0)) end(f, "expired");
    }
    if (["bound", "refused", "expired"].indexOf(f.phase) < 0) return;
    const body = Object.assign({ phase: f.phase, pending_id: f.pid, account: f.account, agent_address: f.agent }, f.phase === "refused" ? { code: f.code } : {});
    for (let i = 0; i < REPORT_TRIES; i++) {   // 簽章頁等這一則才收尾;4xx 再送也一樣
      const r = await api(LOCAL_ENDPOINT, body);
      if (r.status === 200 || (r.status >= 400 && r.status < 500 && r.status !== 429)) return;
      await new Promise((ok) => { const tm = setTimeout(ok, pollMs); if (tm.unref) tm.unref(); });
    }
  }

  // ── 替雲端主機 ──
  // host:畫面以為在操作哪一台(cloud.js hostClaim)。guard:按下時那一份還是不是現在這個人、這台主機(main.js 帶 cloud.js isOwner)。第一次送之前不符 = 沒送;重問之前不符 = 不再問,照沒收到回應講(第一次可能到了)
  async function connectCloud({ account, lang, code, guard, host: seen }) {
    if (!creds()) return { code: "NO_LOGIN", detail: {} };
    const moved = () => !guard || !guard();
    if (moved()) return { code: "OWNER_CHANGED", detail: {} };
    const mine = ++cloudSeq; cloud = null;
    const body = { request_id: crypto.randomBytes(16).toString("hex"), account, lang }; if (code) body.key_change_code = code;
    const h = seen ? seen() : null; if (h != null) body.host_owner = h;
    let r = await api(CLOUD_ENDPOINT, body);
    if (r.status === 0 && !r.code && !moved()) { const again = await api(CLOUD_ENDPOINT, body); if (again.body.error_code !== "HOST_CHANGED") r = again; }   // 沒收到回應:同一顆 request_id 再問一次,api 認得就回同一筆,不會多排一把;重問才說主機換了,同樣照沒收到回應講
    if (mine !== cloudSeq) return { code: "REPLACED", detail: {} };
    const got = answer(r);
    if (!got) return refused(r);
    cloud = { pid: got.pid, net: got.net, lang };
    page(cloud);
    return { code: "OK", detail: {} };
  }

  let busy = false;
  async function connect(a) {
    if (!a || (a.env !== "local" && a.env !== "cloud") || !(a.account === "new" || ACCOUNT_RE.test(String(a.account)))) return { code: "BAD_ARGS", detail: {} };
    if (busy) return { code: "BUSY", detail: {} };
    busy = true;
    try { return await (a.env === "local" ? connectLocal : connectCloud)({ account: a.account, lang: a.lang, code: a.code, guard: a.guard, host: a.host }); }
    finally { busy = false; }
  }
  // 〔打開授權頁〕:同一筆待簽,網址不變
  function reopen(env) { const f = env === "cloud" ? cloud : flow; if (!f || !f.pid || (env !== "cloud" && f.phase !== "waiting")) return false; page(f); return true; }
  // 這台電腦那一條走到哪(雲端的結果在簽章頁與主機回報)。畫面拿得到的只有這幾個(name = API 錢包的名字,被拒時講要撤哪一把):沒有地址、pending_id
  const state = () => (flow ? { phase: flow.phase === "gate" ? "idle" : flow.phase, code: flow.code, account: flow.bound, name: flow.name } : { phase: "idle", code: null, account: null });

  // ── Blave 費(spec §6.3b)──
  // 上一次讀到的,照視角各一份:{ who, rows: { 帳戶 id: { main, net } } }。地址只留在這裡
  const feeSeen = { local: null, cloud: null };
  const feeOf = (env) => { const c = creds(), s = feeSeen[env]; return c && s && s.who === c.who ? s : null; };
  /* 問 api 收費地址與費率、哪些帳戶要請他同意。回 { on, accounts: [{ account, ask, g }] }(g 相同 = 同一個主錢包);on 不等於
     api 的開關開著:開關只決定要不要先同意、要不要請,關著時清單照給、ask 全是 false。沒登入、連不上、舊 api、怪形狀 = null,畫面當沒有這件事,不當成沒同意 */
  async function fee({ env, fresh }) {
    const c = creds(), hl = env === "local" ? (report() || {}).hl_addresses : null;
    if (!c || (env !== "local" && env !== "cloud")) return null;
    const mine = !!hl && typeof hl === "object";
    const r = await api(FEE_ENDPOINT, Object.assign({}, mine ? { hl_addresses: hl } : {}, fresh === true ? { fresh: true } : {})), now2 = creds();
    if (r.status !== 200 || !Array.isArray(r.body.accounts) || !now2 || now2.who !== c.who) return null;
    const b = r.body.builder_fee, on = !!b && typeof b === "object" && ADDR_RE.test(String(b.address)) && b.max_fee_rate === FEE_RATE, rows = {}, mains = [], accounts = [];
    if (on) r.body.accounts.forEach((a) => {
      if (!a || a.place !== env || !ACCOUNT_RE.test(String(a.account)) || !ADDR_RE.test(String(a.main)) || rows[a.account]) return;
      rows[a.account] = { main: a.main, net: a.network === "testnet" ? "testnet" : "mainnet" };
      if (mains.indexOf(a.main) < 0) mains.push(a.main);
      accounts.push({ account: a.account, ask: a.ask === true, g: mains.indexOf(a.main) });
    });
    feeSeen[env] = { who: c.who, rows };
    return { on, accounts };
  }
  /* 〔Blave 費授權〕:開簽章頁。簽章頁靠 api 記著的地址認這台電腦的錢包,所以每次開頁前都交一次(別台電腦可能交過別的)。
     最多等 feeWaitMs;交不出去、等不到也照開,頁面自己會講。等的時候與剛開完那一下再按不算,回 false */
  let paging = false, pagedAt = -Infinity;
  async function feePage({ env, account, ask, lang }) {
    if ((env !== "local" && env !== "cloud") || !ACCOUNT_RE.test(String(account)) || !creds()) return false;
    if (paging || Math.abs(now() - pagedAt) < FEE_AGAIN_MS) return false;
    const local = env === "local";
    if (local) {
      let tm = null; paging = true;
      try { await Promise.race([fee({ env }).catch(() => null), new Promise((ok) => { tm = setTimeout(ok, feeWaitMs); })]); } finally { clearTimeout(tm); paging = false; }
    }
    const row = (feeOf(env) || { rows: {} }).rows[account], net = row ? row.net : local && ((report() || {}).hl_addresses || {}).network === "testnet" ? "testnet" : "mainnet";
    pagedAt = now(); open(feeUrl({ lang, net, local, account, ask: ask === true })); return true;
  }
  // 邀請上的 ✕:照主錢包記,網頁也不再出。false = 沒存到,下次開 app 再出。api 是讀出來、加一筆、寫回去,所以連著關兩條時一個回來才送下一個
  let feeQueue = Promise.resolve();
  async function feeDismiss({ env, account }) {
    const seen = feeOf(env), row = seen && seen.rows[account]; if (!row) return false;
    const mine = feeQueue.then(async () => {
      const c = creds(); if (!c || c.who !== seen.who) return false;   // 排隊時換了人:不記到別人名下
      const r = await api(FEE_ENDPOINT, { dismiss: row.main });
      return r.status === 200 && r.body.ok === true;
    });
    feeQueue = mine.catch(() => {}); return mine;
  }

  // ── daemon 重起後補交 ──
  // 回報的 hl_addresses.accounts → { agent: 帳戶 id }
  function listed(r) {
    const acc = r && r.hl_addresses && r.hl_addresses.accounts, out = {};
    if (acc && typeof acc === "object") Object.keys(acc).forEach((id) => { const a = acc[id] && acc[id].agent; if (ACCOUNT_RE.test(id) && ADDR_RE.test(String(a))) out[a] = id; });
    return out;
  }
  // 回報說綁著的 Hyperliquid 帳戶(venues 是原本那個,加出來的在 trade_accounts)
  function boundIds(r) {
    const out = r.venues.hyperliquid && r.venues.hyperliquid.credentials ? ["hyperliquid"] : [];
    (Array.isArray(r.trade_accounts) ? r.trade_accounts : []).forEach((a) => { if (a && a.bound && ACCOUNT_RE.test(String(a.id))) out.push(a.id); });
    return out;
  }
  function settle(r) {
    const on = listed(r), cur = load(); if (!cur.ok) return;
    Object.keys(cur.keys).forEach((a) => { if (on[a] && cur.keys[a].account !== on[a]) markBound(a, on[a], on); });
    /* 沒綁著的私鑰(沒綁成、改綁別家、解除時這裡沒收到回覆):一條規則清。寧可多留:回報要讀得到地址與帳戶,
       而且綁著的每個帳戶都列得出地址(公開紀錄不見時列不出來),連續一天沒列它 */
    const sure = !!r && !r.error && !!r.hl_addresses && !!r.hl_addresses.accounts && !!r.venues && typeof r.venues === "object"
      && boundIds(r).every((id) => Object.values(on).indexOf(id) >= 0);
    const have = load(), t = now(); let dirty = false; if (!have.ok) return;
    Object.keys(have.keys).forEach((a) => {
      const v = have.keys[a];
      if (on[a] || !sure || (flow && flow.agent === a && flow.phase === "waiting")) { unlisted.delete(a); if (v.off) { delete v.off; dirty = true; } return; }
      if (!unlisted.has(a)) unlisted.set(a, t);
      if (!v.off) { v.off = t; dirty = true; }
    });
    if (dirty) try { save(have.keys); } catch (_) { return; }
    dropKeys((a, v) => !!v.off && t - v.off > STALE_MS && unlisted.has(a) && t - unlisted.get(a) > STALE_SEEN_MS);
  }
  const handed = (run) => { if (hand.started !== run) { hand = { started: run, took: new Set(), tries: new Map(), at: -Infinity }; miss.clear(); } return hand; };
  /* .env 綁著、這次啟動的 daemon 一直沒拿到私鑰(這裡沒有、解不開、它不收都算):那個帳戶的單一張都送不出去 */
  function watchLost(on, h) {
    lost.forEach((_id, a) => { if (!on[a] || h.took.has(a)) lost.delete(a); });
    Object.keys(on).forEach((a) => {
      if (h.took.has(a)) { miss.delete(a); return; }
      if (!miss.has(a)) miss.set(a, now());
      if (now() - miss.get(a) < LOST_AFTER_MS || lost.has(a)) return;
      lost.set(a, on[a]); log("hyperliquid: the engine has no key for " + on[a]);
    });
  }
  /* 主行程 5 秒叫一次:st = daemon 宿主的 status()。daemon 每次起來都是空手,收下的不再送(每收一次它會重啟對帳器);
     沒收下的 30 秒後一把一把重送。沒綁著的它本來就會拒,三次就停 */
  async function resync(st) {
    if (!st || !st.alive || handing) return null;
    const mine = handed(st.startedAt), h = host();
    if (recovered.started !== st.startedAt || now() - recovered.at > RECOVER_EVERY_MS) { recovered = { started: st.startedAt, at: now() }; recover(); }
    settle(st.report);
    const on = listed(st.report); watchLost(on, mine);
    if (now() - mine.at < RESEND_EVERY_MS || !h || typeof h.sealHyperliquid !== "function") return null;
    const keys = load().keys, due = Object.keys(keys).filter((a) => !mine.took.has(a) && (on[a] || (mine.tries.get(a) || 0) < 3)).sort((x, y) => keys[y].at - keys[x].at);
    if (!due.length) return null;
    const batches = [];
    for (const group of [due.filter((a) => on[a]), due.filter((a) => !on[a])]) {
      const fresh = group.filter((a) => !mine.tries.has(a));
      for (let i = 0; i < fresh.length; i += SEALED_MAX) batches.push(fresh.slice(i, i + SEALED_MAX));
      group.filter((a) => mine.tries.has(a)).forEach((a) => batches.push([a]));
    }
    mine.at = now(); handing = true; let code = "OK";
    try {
      for (const b of batches) {
        const sealed = b.map((a) => h.sealHyperliquid({ agent: a, secret: keys[a].secret })).filter(Boolean);
        if (sealed.length !== b.length) return { code: "DAEMON_DOWN" };
        const r = await send("secrets", { sealed });
        if (hand !== mine) return null;   // 中間 daemon 又重起:下一輪從頭
        b.forEach((a) => mine.tries.set(a, (mine.tries.get(a) || 0) + 1));
        if (r && r.ok && r.result && r.result.secrets === b.length) b.forEach((a) => mine.took.add(a));
        else if (code === "OK" && (!r || !r.ok)) code = codeOf(r); else if (code === "OK" && b.some((a) => on[a])) code = "REFUSED";
      }
    } finally { handing = false; }
    watchLost(on, mine);
    return { code };
  }

  return { connect, reopen, state, fee, feePage, feeDismiss, resync, forget, keyLost: () => [...new Set(lost.values())].sort(), _load: load, _save: save, _flow: () => flow };
}

module.exports = { createHyperliquid, argsOk, sealFor, openFor, codeOf, signUrl, feeUrl, ACCOUNT_RE, SEALED_MAX, SEAL_INFO, SEAL_AAD, LOCAL_ENDPOINT, CLOUD_ENDPOINT, FEE_ENDPOINT };
