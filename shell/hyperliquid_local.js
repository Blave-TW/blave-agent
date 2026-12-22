/* Hyperliquid 連接(電腦版)— 主行程這一側;畫面在 renderer/trade.js 的連接框,機器端在 runtime/hyperliquid_connect.py。
   契約 spec hyperliquid-trading §26.2-f(這台電腦)、§26.2-c(api)。兩條:
   - 這台電腦:daemon 產生 API 錢包(keygen)→ 公開地址交 api 換 pending_id → 系統瀏覽器開簽章頁 → 每 10 秒問 daemon(status)
     → 確認過的私鑰封裝交回來(phase store)→ safeStorage 存好、讀得回來 → 才送 stored,daemon 這時才寫 .env。
     順序不能反:先寫 .env 而這裡沒存到,daemon 一重啟私鑰就沒了,出場單送不出去。
   - 替雲端主機:只打 api /oauth/desktop/hyperliquid/connect 拿 pending_id 開頁面,私鑰從頭到尾在主機上。
   私鑰只在這個行程的記憶體與 hyperliquid.bin(safeStorage)。回給畫面的只有代號與帳戶 id;不 log、不進埋點。
   不依賴 electron(tests/check_shell_hyperliquid_local.js 直接 require)。 */
const fs = require("fs"), path = require("path"), crypto = require("crypto");

const SEAL_INFO = "blave-hl-seal-v1", SEAL_AAD = "blave-hl-v1";   // = runtime/hyperliquid_connect._SEAL_INFO / _SEAL_AAD
const SEALED_MAX = 8, SEALED_MAX_CHARS = 4096;                    // = 同檔同名
const LOCAL_ENDPOINT = "/oauth/desktop/hyperliquid/pending", CLOUD_ENDPOINT = "/oauth/desktop/hyperliquid/connect";
const ADDR_RE = /^0x[0-9a-f]{40}$/, SECRET_RE = /^0x[0-9a-f]{64}$/, PID_RE = /^[A-Za-z0-9_-]{16,64}$/;
const ACCOUNT_RE = /^hyperliquid(?:__a[0-9]{1,3})?$/, B64_RE = /^[A-Za-z0-9+/]+={0,2}$/;
const POLL_MS = 10000;                 // = daemon 的 STATUS_EVERY_S:問得更密它也不會多查
const GIVE_UP_MS = 37 * 60 * 1000;     // daemon 35 分鐘(LAST_LOOK_S)後一定回 expired;多兩分鐘等它
const RESEND_EVERY_MS = 30000, UNBOUND_KEEP_MS = 24 * 3600 * 1000;
const REPORT_TRIES = 6;

// 簽章頁(web):網址只帶 pending_id 與網路;地址由 api 照登入的人給,頁面要登入同一個 Blave 帳號
const signUrl = (f) => "https://blave.org/agent/" + (f.lang === "zh" ? "zh" : "en") + "/hyperliquid/connect?p=" + encodeURIComponent(f.pid) + "&net=" + f.net;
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
  if (a.op === "keygen") return keys === "account,op,purpose" && (a.account === "new" || (typeof a.account === "string" && ACCOUNT_RE.test(a.account))) && a.purpose === "bind";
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

function createHyperliquid({ userData, seal, host, post, apiBase, creds, open, now = Date.now, pollMs = POLL_MS, log = () => {} }) {
  const file = path.join(userData, "hyperliquid.bin");
  let flow = null, cloud = null, seq = 0, cloudSeq = 0, handedAt = null, triedAt = 0, lost = [];
  const gone = new Set();   // 平倉後解除:機器平完才自己刪,回報裡那個帳戶不見了才丟這裡存的

  // ── 存 ── { [agent]: { secret, account(還沒確認綁好 = null), at } }
  function load() {
    let raw; try { raw = fs.readFileSync(file); } catch (e) { return e && e.code === "ENOENT" ? { ok: true, keys: {} } : { ok: false, keys: {} }; }
    try {
      const d = JSON.parse(seal.decrypt(raw)), keys = {};
      if (d.kind !== "hyperliquid" || !d.keys || typeof d.keys !== "object") return { ok: false, keys: {} };
      Object.keys(d.keys).forEach((a) => { const v = d.keys[a]; if (ADDR_RE.test(a) && v && SECRET_RE.test(v.secret)) keys[a] = { secret: v.secret, account: ACCOUNT_RE.test(String(v.account)) ? v.account : null, at: Number(v.at) || 0 }; });
      return { ok: true, keys };
    } catch (_) { return { ok: false, keys: {} }; }
  }
  function save(keys) {
    if (!seal.available()) throw new Error("NO_SEAL");
    const tmp = file + ".tmp";
    fs.mkdirSync(userData, { recursive: true });
    fs.writeFileSync(tmp, seal.encrypt(JSON.stringify({ kind: "hyperliquid", v: 1, keys })), { mode: 0o600 });
    fs.renameSync(tmp, file);
  }
  /* 存一把並讀回來比對;讀得回來才算存好。舊檔解不開(鑰匙圈重設)時先搬到旁邊再存:裡面可能還有別的帳戶的,不直接蓋掉 */
  function keep(agent, secret) {
    try {
      const cur = load();
      if (!cur.ok && !fs.existsSync(file + ".unreadable")) fs.renameSync(file, file + ".unreadable");
      const was = cur.keys[agent];
      if (!was || was.secret !== secret) save({ ...cur.keys, [agent]: { secret, account: was ? was.account : null, at: now() } });
      const back = load();
      return back.ok && !!back.keys[agent] && back.keys[agent].secret === secret;
    } catch (_) { return false; }
  }
  // 綁好:這把記上帳戶,同一個帳戶的舊那把丟掉(續期)
  function markBound(agent, account) {
    const cur = load(); if (!cur.ok || !cur.keys[agent] || !ACCOUNT_RE.test(String(account))) return;
    const keys = {};
    Object.keys(cur.keys).forEach((a) => { if (a === agent) keys[a] = { ...cur.keys[a], account }; else if (cur.keys[a].account !== account) keys[a] = cur.keys[a]; });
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
  function forget(account) { gone.delete(account); dropKeys((_a, v) => v.account === account); }
  function forgetWhenGone(account) { if (ACCOUNT_RE.test(String(account))) gone.add(account); }

  // ── 送 ──
  async function send(op, extra, timeoutMs) {
    const h = host(); if (!h) return { ok: false, error: "DAEMON_DOWN" };
    try { return await h.send("hyperliquid_local", { op, ...extra }, { trusted: true, timeoutMs: timeoutMs || 45000 }); } catch (_) { return { ok: false, error: "UNKNOWN" }; }
  }
  async function api(endpoint, body) {
    const c = creds(); if (!c) return { status: 0, code: "NO_LOGIN", body: {} };
    let res = null; try { res = await post(apiBase + endpoint, { ...body, token: c.token, app_secret: c.appSecret }); } catch (_) { /* 連不上 */ }
    const b = res && res.body && typeof res.body === "object" ? res.body : {};
    return { status: (res && res.status) || 0, body: b, res, code: null };
  }
  /* api 的拒收 → { code, detail };雲端指令那一套(cloudcmd.interpret)認得的照它,這兩支多的三個自己認 */
  function refused(r) {
    if (r.code) return { code: r.code, detail: {} };
    if (r.status === 403 && r.body.error_code === "UNAVAILABLE") return { code: "UNAVAILABLE", detail: {} };
    const { interpret, teamRefusal } = require("./cloudcmd"), i = interpret(r.res);
    if (i.gate) return { code: i.code, detail: i.gate };
    const team = teamRefusal({ ok: false, error: i.code, lock: i.lock });
    return { code: i.code, detail: Object.assign({}, team ? { team } : {}, i.refused ? { refused: i.refused } : {}, i.machineState ? { machineState: i.machineState } : {}) };
  }
  const answer = (r) => (r.status === 200 && PID_RE.test(String(r.body.pending_id)) && (r.body.network === "mainnet" || r.body.network === "testnet")
    ? { pid: r.body.pending_id, net: r.body.network } : null);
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
    if (!creds()) return { code: "NO_LOGIN", detail: {} };
    let f = flow && flow.phase === "gate" && flow.account === account && flow.ack && now() - flow.madeAt < flow.ack.expires_in * 1000 ? flow : null;
    if (!f) {
      const mine = ++seq;
      flow = null;   // 同一個帳戶 daemon 只留一把;舊那條的輪詢看 seq 自己停
      const r = await send("keygen", { account, purpose: "bind" });
      if (mine !== seq) return { code: "REPLACED", detail: {} };
      if (!r || !r.ok) return { code: codeOf(r), detail: {} };
      if (!goodAck(r.result)) return { code: "UNKNOWN", detail: {} };
      f = flow = { account, ack: r.result, agent: r.result.agent_address, madeAt: now(), phase: "gate", code: null, pid: null, net: r.result.network, name: r.result.agent_name, bound: null };
    }
    f.lang = lang;
    const a = f.ack, hl = (report() || {}).hl_addresses, left = a.expires_in - Math.floor((now() - f.madeAt) / 1000);
    const body = { phase: "pending", account, purpose: "bind", agent_address: a.agent_address, agent_name: a.agent_name, valid_until: a.valid_until, network: a.network,
      expires_in: Math.max(1, left), lang };
    if (typeof a.short === "string") body.short = a.short;
    if (hl && typeof hl === "object") body.hl_addresses = hl;
    if (code) body.key_change_code = code;
    const r = await api(LOCAL_ENDPOINT, body), got = answer(r);
    if (f !== flow) return { code: "REPLACED", detail: {} };
    if (!got) return refused(r);
    if (got.net !== a.network) { flow = null; return { code: "NETWORK_MISMATCH", detail: {} }; }
    f.pid = got.pid; f.phase = "waiting"; f.polling = watch(f);
    page(f);
    return { code: "OK", detail: {} };
  }
  /* 一輪:問 daemon 現在怎樣;確認過就存、存好才送 stored。任何一步沒成就下一輪從 status 重來(daemon 會再給同一包) */
  async function step(f) {
    const r = await send("status", { agent_address: f.agent });
    if (f !== flow || !r || !r.ok || !r.result) return;   // 沒問到:下一輪再問
    let s = r.result;
    if (s.phase === "store") {
      const h = host(), o = h && typeof h.openHyperliquid === "function" ? h.openHyperliquid(s.sealed) : null;
      if (!o || o.agent !== f.agent) { log("hyperliquid: the sealed key did not open"); return; }
      if (!keep(o.agent, o.secret)) { log("hyperliquid: the key could not be stored on this computer"); return; }
      const d = await send("stored", { agent_address: f.agent });
      if (!d || !d.ok || !d.result) return;
      s = d.result;
    }
    // daemon 寫好 .env 之後、回條之前重啟過:它不記得這把,只回 expired。回報列著它 = 其實綁好了
    if (s.phase === "expired") { const at = listed(report())[f.agent]; if (at) s = { phase: "bound", account: at }; }
    if (s.phase === "bound") {
      f.bound = ACCOUNT_RE.test(String(s.account)) ? s.account : ACCOUNT_RE.test(f.account) ? f.account : listed(report())[f.agent] || "hyperliquid";
      markBound(f.agent, f.bound); end(f, "bound");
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
      if (f.phase === "waiting" && now() - f.madeAt > GIVE_UP_MS) end(f, "expired");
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
  async function connectCloud({ account, lang, code }) {
    if (!creds()) return { code: "NO_LOGIN", detail: {} };
    const mine = ++cloudSeq; cloud = null;
    const body = { request_id: crypto.randomBytes(16).toString("hex"), account, lang }; if (code) body.key_change_code = code;
    let r = await api(CLOUD_ENDPOINT, body);
    if (r.status === 0 && !r.code) r = await api(CLOUD_ENDPOINT, body);   // 沒收到回應:同一顆 request_id 再問一次,api 認得就回同一筆,不會多排一把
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
    try { return await (a.env === "local" ? connectLocal : connectCloud)({ account: a.account, lang: a.lang, code: a.code }); }
    finally { busy = false; }
  }
  // 〔重新打開〕:同一筆待簽,網址不變
  function reopen(env) { const f = env === "cloud" ? cloud : flow; if (!f || !f.pid || (env !== "cloud" && f.phase !== "waiting")) return false; page(f); return true; }
  // 這台電腦那一條走到哪(雲端的結果在簽章頁與主機回報)。畫面拿得到的只有這幾個(name = API 錢包的名字,被拒時講要撤哪一把):沒有地址、pending_id
  const state = () => (flow ? { phase: flow.phase === "gate" ? "idle" : flow.phase, code: flow.code, account: flow.bound, name: flow.name } : { phase: "idle", code: null, account: null });

  // ── daemon 重起後補交 ──
  // 回報的 hl_addresses.accounts → { agent: 帳戶 id }
  function listed(r) {
    const acc = r && r.hl_addresses && r.hl_addresses.accounts, out = {};
    if (acc && typeof acc === "object") Object.keys(acc).forEach((id) => { const a = acc[id] && acc[id].agent; if (ACCOUNT_RE.test(id) && ADDR_RE.test(String(a))) out[a] = id; });
    return out;
  }
  function settle(r) {
    const on = listed(r), cur = load();
    if (cur.ok) Object.keys(cur.keys).forEach((a) => { if (!cur.keys[a].account && on[a]) markBound(a, on[a]); });
    // 沒綁成的(簽了但存完就關 app):一天後、回報讀得到而且沒列它才丟
    if (r && r.hl_addresses) dropKeys((a, v) => !v.account && !on[a] && !(flow && flow.agent === a) && now() - v.at > UNBOUND_KEEP_MS);
    // 加出來的帳戶(__aN)不在 venues 裡,只有地址那欄看得出還在不在:那欄讀不到就不丟
    if (gone.size && r && r.venues && typeof r.venues === "object")
      for (const id of [...gone]) if ((r.hl_addresses || id === "hyperliquid") && !(r.venues[id] && r.venues[id].credentials) && Object.values(on).indexOf(id) < 0) forget(id);
    // .env 綁著、這裡卻交不出私鑰(鑰匙圈重設、檔案不見):那個帳戶的單一張都送不出去
    const have = load().keys, miss = Object.keys(on).filter((a) => !have[a]).map((a) => on[a]).sort();
    if (miss.length && miss.join() !== lost.join()) log("hyperliquid: no stored key for " + miss.join(", "));
    lost = miss;
  }
  /* 主行程 5 秒叫一次:st = daemon 宿主的 status()。daemon 每次起來都是空手,一次啟動交一次;沒送成 30 秒後再送 */
  async function resync(st) {
    if (!st || !st.alive) return null;
    settle(st.report);
    if (handedAt === st.startedAt || now() - triedAt < RESEND_EVERY_MS) return null;
    const cur = load(), h = host(), on = listed(st.report), agents = Object.keys(cur.keys);
    if (!agents.length || !h || typeof h.sealHyperliquid !== "function") return null;
    triedAt = now();
    agents.sort((x, y) => (on[y] ? 1 : 0) - (on[x] ? 1 : 0) || cur.keys[y].at - cur.keys[x].at);   // 綁著的先:一次最多八把
    const sealed = agents.slice(0, SEALED_MAX).map((a) => h.sealHyperliquid({ agent: a, secret: cur.keys[a].secret })).filter(Boolean);
    if (!sealed.length) return null;
    const started = st.startedAt, r = await send("secrets", { sealed });
    if (r && r.ok) handedAt = started;
    return r && r.ok ? { code: "OK" } : { code: codeOf(r) };
  }

  return { connect, reopen, state, resync, forget, forgetWhenGone, keyLost: () => lost.slice(), _load: load, _flow: () => flow };
}

module.exports = { createHyperliquid, argsOk, sealFor, openFor, codeOf, signUrl, ACCOUNT_RE, SEALED_MAX, SEAL_INFO, SEAL_AAD, LOCAL_ENDPOINT, CLOUD_ENDPOINT };
