// Blave 登入等 31 分鐘(授權頁網址帶的 exp 是 30 分鐘),等待中其他操作不能壞掉(spec desktop-login-timeout §2、§3、§4)。
//   主行程:真的跑 main.js 的 startOAuth(假時鐘、假瀏覽器、真的本機接收端);畫面:真的跑 app.js 的 blaveGoNow / connectNow 等
// 跑法:node tests/check_shell_login_wait.js
const fs = require("fs"), path = require("path"), http = require("http"), net = require("net"), crypto = require("crypto");
const SH = path.join(__dirname, "..", "shell"), read = (f) => fs.readFileSync(path.join(SH, f), "utf8");
const main = read("main.js"), app = read("renderer/app.js"), ak = read("renderer/apikey.js");
const cut = (src, name) => { const i = src.search(new RegExp("^(?:async )?function " + name + "\\(", "m")); if (i < 0) throw new Error("找不到 " + name); return /^[^\n]*\}\n/.test(src.slice(i)) ? src.slice(i, src.indexOf("\n", i)) : src.slice(i, src.indexOf("\n}", i) + 2); };
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
let done = false; process.on("exit", (c) => { if (!done && !c) { console.log("FAIL  跑到一半沒有人結束等待(取消不到)"); process.exitCode = 1; } });   // 等不到的 promise 會讓 node 安靜地回 0
setTimeout(() => { done = true; console.log("FAIL  60 秒還沒跑完:有一段等不到(接收端沒關、登入沒結束)"); process.exit(1); }, 60000).unref();   // 真時鐘:本機接收端還開著時 node 不會自己結束
const tick = () => new Promise((r) => setImmediate(r)), MIN = 60000;

/* ── 主行程 ── */
function mainEnv() {
  const E = { now: Date.UTC(2026, 11, 30), timers: [], opened: [], posts: [], saved: [], cleared: 0, tokenGate: null, acct: async () => null };
  const setTimeout = (f, ms) => { const x = { f, at: E.now + ms, on: true }; E.timers.push(x); return x; }, clearTimeout = (x) => { if (x) x.on = false; };
  E.advance = (ms) => { E.now += ms; E.timers.filter((x) => x.on && x.at <= E.now).forEach((x) => { x.on = false; x.f(); }); };
  const rot = { settle: async () => {}, pause() {}, reset() {}, noteLogin() {} }, rel = { isOn: () => false, isVisible: () => false, authLost: () => false, signOut: async () => {}, tick: async () => {} };
  const ctx = { http, crypto, setTimeout, clearTimeout, Date: { now: () => E.now }, URL, URLSearchParams, Promise, console: { log() {} }, String, Math, Error,
    API_BASE: "api", WEB_BASE: "https://web", CLIENT_ID: "c", HEADLESS: true, LOGIN_ACCT_WAIT_MS: 3000, b64url: (b) => b.toString("base64url"), deviceLabel: () => "Mac",
    app: { isPackaged: true }, shell: { openExternal: (u) => E.opened.push(u) }, rotator: () => rot, relay: () => rel, mobileView: () => ({ signOut: async () => {} }),
    postJSON: async (u, b) => { E.posts.push([u, b]); if (u.endsWith("/token")) { if (E.tokenGate) await E.tokenGate; return { status: 200, body: { access_token: "new" } }; } return { status: 200, body: {} }; },
    loadToken: () => E.saved[E.saved.length - 1] || null, saveToken: (x) => { E.saved.push(x); return true; }, clearToken: () => { E.cleared++; E.saved.length = 0; },
    connStore: () => ({ reseal() {} }), tm: () => ({ track() {} }), clearDataKey() {}, saveDataKey() {}, clearAppSecret() {}, saveAppSecret() {}, _cloud: null, _cloudCmd: null, _capital: null, _mcp: null, _balance: null, lastAcct: null, libCache: null,
    planBannerStale() {}, accountStatus: () => E.acct(), loginFocus: () => "none" };
  const head = main.match(/^let pendingOAuth = null;[^]*?^const OAUTH_WAIT_MS[^\n]*$/m)[0];
  Object.assign(E, new Function("ctx", "with (ctx) { " + head + "\n" + ["cancelOAuth", "dropOAuth", "reopenOAuth", "startOAuth", "signOutBlave"].map((n) => cut(main, n)).join("\n") + "\nreturn { cancelOAuth, reopenOAuth, startOAuth, signOutBlave }; }")(ctx));
  E.start = (blave) => { const p = E.startOAuth("zh", blave).then((v) => ({ v }), (e) => ({ e: e.message })); return p; };
  E.until = async (f) => { for (let i = 0; i < 2000 && !f(); i++) await tick(); if (!f()) throw new Error("等不到"); };
  E.q = () => new URL(E.opened[E.opened.length - 1]).searchParams;
  E.back = (qs) => new Promise((r) => { const q = E.q(); http.get(q.get("redirect_uri") + "?" + new URLSearchParams({ state: q.get("state"), ...qs }), (x) => { x.resume(); x.on("end", () => r(x.statusCode)); }).on("error", (e) => r(e.code)); });
  return E;
}
/* ── 畫面 ── */
function uiEnv(o) {
  const E = { cur: null, hasToken: false, hint: null, ws: [], saved: [], kinds: [], cancelled: 0, reopened: 0, turn: false, acct: 0, mkt: 0, ...o };
  E.gate = new Promise((res, rej) => { E.res = res; E.rej = rej; });
  const el = { textContent: "cn.blave.use", dataset: { mode: "try" }, isConnected: true, focus() {}, querySelectorAll: () => [] };
  E.b = el;
  const src = `let cur = E.cur, hasToken = E.hasToken, acct = null, balLast = null, planErr = null, oauthPending = false, oauthFrom = null, planLoginBusy = false, acctOutBusy = false, loginPending = null; const MDL = { connecting: null }, AK = { form: null };
    const document = { activeElement: null, querySelectorAll: () => [] }, LANG = "zh", t = (k) => k, $ = () => ({}), noop = () => {};
    const window = { blave: { hasBlaveToken: async () => false, saveConnection: async (c) => { E.saved.push(c.kind); if (E.saveGate) await E.saveGate; return true; }, cancelOAuth: () => { E.cancelled++; if (E.cancelWorks !== false) E.rej(new Error("Error invoking remote method 'start-oauth': Error: OAUTH_CANCELLED")); }, signOutBlave: async () => ({ revoked: true }) } };
    const oauthStart = () => { oauthFrom = cur; return E.gate; }, oauthAgain = async () => { E.reopened++; return true; }, connectLock = (k) => { MDL.connecting = k; }, setHint = (h) => { E.hint = h && h.text; }, waitChanged = noop, trackFeature = noop, trackEvent = (n, p) => { if (n === "connect_failed") E.kinds.push(p.kind); };
    const libInvalidate = noop, teamReset = noop, rptInvalidate = noop, sideCvPaint = noop, acctPaintAcct = noop, acctCheck = async () => { E.acct++; }, balLoad = noop, paintBlaveBtn = noop, detect = noop, planPaint = noop, enterWorkspace = (k) => { cur = k; E.ws.push(k); }, busyOn = () => E.turn;
    const mktBack = () => { E.mkt++; return true; }, sysLz = (f) => f(), resendState = () => ({}), acctPrecheck = noop, mpInit = (k) => { E.mp = k; };
    ${app.match(/^const oauthCode = [^\n]*\nconst oauthFailKind = [^\n]*$/m)[0]}
    ${["blaveMoved", "blaveGo", "blaveGoNow", "connectNow", "planLogin", "planSignIn", "planRelogin", "blaveLoginFlow"].map((n) => cut(app, n)).join("\n")}
    return { blaveGo, blaveGoNow, connectNow, planLogin, planSignIn, planRelogin, blaveLoginFlow, get: () => ({ cur, hasToken, oauthPending, planLoginBusy }), set: (k, v) => { if (k === "akBusy") AK.form = { busy: true, where: "cn" }; } };`;
  Object.assign(E, new Function("E", src)(E));
  E.settle = async () => { for (let i = 0; i < 10; i++) await tick(); };
  return E;
}

(async () => {
  { const E = mainEnv(); const p = E.start(); await E.until(() => E.opened.length);
    ok("授權網址帶 exp = 現在 + 30 分鐘(秒)", E.q().get("exp") === String(E.now / 1000 + 1800), E.q().get("exp"));
    E.advance(29 * MIN); await E.back({ code: "k" }); const r = await p;
    ok("第 29 分鐘回來:登入成功", r.v && r.v.ok === true && E.saved.join() === "new", r);
    ok("exp 不進送給 api 的內容", !JSON.stringify(E.posts).includes("exp\"")); }
  { const E = mainEnv(); const p = E.start(); await E.until(() => E.opened.length); let done = false; p.then(() => { done = true; });
    E.advance(30 * MIN + 59000); await tick(); ok("30 分 59 秒:app 還在等(比網頁晚關)", done === false);
    E.advance(1000); const r = await p; ok("滿 31 分鐘:逾時,接收端關了、reopenOAuth 不再重開舊頁", r.e === "OAUTH_TIMEOUT" && E.reopenOAuth() === false && (await E.back({ code: "k" })) === "ECONNREFUSED", r); }
  { const E = mainEnv(); const p = E.start(); await E.until(() => E.opened.length); const u = E.opened[0]; E.reopenOAuth();
    ok("重開授權頁:同一個網址(exp 不會跟著往後延)", E.opened.length === 2 && E.opened[1] === u);
    await E.signOutBlave(); const r = await p; ok("等待中登出:先取消登入", r.e === "OAUTH_CANCELLED" && E.saved.length === 0 && E.posts.length === 0, r); }
  { const E = mainEnv(); const p = E.start(); await E.until(() => E.opened.length); let done = false; p.then(() => { done = true; }); const q0 = E.q();
    E.advance(30 * MIN + 1000); const re = E.reopenOAuth(); await E.until(() => E.opened.length === 2); const q1 = E.q();
    ok("§2.3 重開時 exp 已過:結束那次、換一個新的授權頁(新的 state、接收端、期限),畫面照等", re === true && !done && q1.get("state") !== q0.get("state") && q1.get("redirect_uri") !== q0.get("redirect_uri") && q1.get("exp") === String(E.now / 1000 + 1800), [re, done]);
    E.advance(29 * MIN); await E.back({ code: "k" }); const r = await p; ok("…新的那頁 29 分鐘回來:登入成功", r.v && r.v.ok === true, r); }
  { const E = mainEnv(); const p = E.start(); await E.until(() => E.opened.length); let ended = false; p.then(() => { ended = true; });
    const a = await E.back({ state: "x".repeat(22), code: "k" }), b = await E.back({ state: "x".repeat(22), error: "access_denied" }); await tick(); const still = !ended;
    const c = still ? await E.back({ code: "k" }) : null, r = await p;
    ok("別人打來的 callback(state 不對):回 404、繼續等,真的那次照樣成功", a === 404 && b === 404 && still && c === 204 && r.v && r.v.ok === true, [a, b, still, c, r]); }
  { const E = mainEnv(); const p1 = E.start(); await E.until(() => E.opened.length); const q = E.q(), port = Number(new URL(q.get("redirect_uri")).port);
    const s = net.connect(port, "127.0.0.1"); s.on("error", () => {}); s.write("GET /callback?code=k&state=" + q.get("state") + " HTTP/1.1\r\nHost: x\r\n"); await new Promise((r) => setTimeout(r, 50));   // 送到一半:舊接收端關了也還會收完這一個
    const p2 = E.start(); await E.until(() => E.opened.length === 2); const closed = new Promise((r) => s.on("close", r)); s.write("Connection: close\r\n\r\n"); s.resume(); await closed;
    ok("舊接收端晚到的 callback 只動自己那次:新的登入還在等", (await p1).e === "OAUTH_CANCELLED" && E.reopenOAuth() === true && E.opened[2] === E.opened[1], E.opened.length); E.cancelOAuth(); await p2; }
  { const E = mainEnv(); const p = E.start(); await E.until(() => E.opened.length); const port = Number(new URL(E.q().get("redirect_uri")).port);
    const st = await new Promise((r) => http.get({ host: "127.0.0.1", port, path: "//" }, (x) => { x.resume(); x.on("end", () => r(x.statusCode)); }).on("error", (e) => r(e.code)));
    await E.back({ code: "k" }); const r = await p; ok("怪網址(GET //):回 400、不丟例外,登入照等", st === 400 && r.v && r.v.ok === true, [st, r]); }
  { const E = mainEnv(); let go; E.tokenGate = new Promise((r) => { go = r; }); const p = E.start(); await E.until(() => E.opened.length); await E.back({ code: "k" }); await E.until(() => E.posts.length);
    await E.signOutBlave(); go(); const r = await p; await tick();
    ok("授權回來、正在換 token 時登出:新 token 不存、撤掉", r.e === "OAUTH_CANCELLED" && E.saved.length === 0 && E.posts.some(([u, b]) => u.endsWith("/revoke") && b.token === "new"), [r, E.posts]); }
  { const E = mainEnv(); let go; E.acct = () => new Promise((r) => { go = r; }); const p = E.start(true); await E.until(() => E.opened.length); await E.back({ code: "k" }); await E.until(() => go);
    await E.signOutBlave(); go(null); const r = await p; ok("token 存好、還沒回到畫面時登出:不回報登入成功,本機 token 清掉", r.e === "OAUTH_CANCELLED" && E.saved.length === 0, r); }

  const run = async (o, mid) => { const E = uiEnv(o); const p = E.blaveGoNow(E.b); await E.settle(); await mid(E); await p; await E.settle(); return E; };
  { const E = await run({}, (E) => E.res({}));
    ok("沒換過 AI:登入回來照舊換成 Blave AI", E.get().cur === "blave" && E.saved.join() === "blave" && E.ws.join() === "blave", E.saved); }
  { const E = await run({}, async (E) => { await E.connectNow("codex", { path: "/x" }); E.waiting = E.get().oauthPending; E.n = E.cancelled; E.res({}); });
    ok("§2.1 等待中連上 Codex:登入不取消、照等", E.n === 0 && E.waiting === true, [E.n, E.waiting]); }
  { const E = await run({}, async (E) => { await E.connectNow("claude", { path: "/x" }); E.res({}); });
    ok("§2.2 等待期間才換成 Claude:回來只留登入,AI 不換、不進場、查一次帳號", E.get().cur === "claude" && E.get().hasToken && E.saved.join() === "claude" && E.ws.join() === "claude" && E.acct === 1 && E.hint === null, [E.get(), E.saved, E.ws]); }
  { const E = await run({ cur: "claude" }, (E) => E.res({}));
    ok("§2.2 按之前就連著 Claude、按〔用 Blave AI〕:回來照樣換成 Blave AI", E.get().cur === "blave" && E.saved.join() === "blave" && E.ws.join() === "blave", [E.get(), E.saved]); }
  { const E = await run({ cur: "claude" }, async (E) => { await E.connectNow("codex", { path: "/x" }); E.res({}); });
    ok("§2.2 原本連著 Claude、等待中改成 Codex:不換", E.get().cur === "codex" && E.saved.join() === "codex", E.saved); }
  { const E = await run({}, async (E) => { await E.connectNow("codex", { path: "/x" }); E.turn = true; E.res({}); });
    ok("等待中連 Codex 並開始一輪,授權才回來:AI 不變、回合不斷", E.get().cur === "codex" && E.get().hasToken && E.saved.join() === "codex" && E.ws.join() === "codex"); }
  { const E = await run({ cur: "codex" }, (E) => { E.turn = true; E.res({}); });
    ok("§2.2 原本就連著 Codex、等待中開了回合:不換、不打斷", E.get().cur === "codex" && E.saved.length === 0 && E.get().hasToken, E.saved); }
  { const E = await run({}, async (E) => { await E.connectNow("codex", { path: "/x" }); E.rej(new Error("OAUTH_TIMEOUT")); });
    ok("連上 Codex 之後登入才逾時:不退 Codex 的第二步,講逾時、鈕放開", E.mkt === 0 && E.hint === "OAUTH_TIMEOUT" && !E.get().oauthPending, [E.mkt, E.hint]); }
  { let go; const E = await run({}, async (E) => { E.saveGate = new Promise((r) => { go = r; }); E.c = E.connectNow("claude", { path: "/x" }); E.res({}); await E.settle(); go(); await E.c; });
    ok("正在連 Claude 的那一刻授權回來:不搶", E.get().cur === "claude" && E.saved.join() === "claude", E.saved); }
  { const E = await run({}, (E) => { E.set("akBusy"); E.res({}); }); ok("連結畫面的 API 金鑰正在驗證:不搶", E.saved.length === 0 && E.ws.length === 0); }
  ok("§2.1 用 API 金鑰連上也不取消", !/cancelOAuth/.test(ak) && !/cancelOAuth/.test(cut(app, "connectNow") + cut(app, "enterWorkspace")));

  const card = () => ({ set(s) { this.s = s; } });
  const FLOWS = { blaveGoNow: (E) => E.blaveGoNow(E.b), planLogin: (E) => E.planLogin(), planRelogin: (E) => E.planRelogin(), blaveLoginFlow: (E) => { const c = card(); E.blaveLoginFlow(c); return c.s.on(); } };
  for (const [n, f] of Object.entries(FLOWS)) {
    const got = [];
    for (const m of ["OAUTH_TIMEOUT", "OAUTH_DENIED", "OAUTH_CANCELLED", "TOKEN_EXCHANGE_FAILED"]) { const E = uiEnv(); const p = f(E); await E.settle(); E.rej(new Error("Error invoking remote method 'start-oauth': Error: " + m)); await p; got.push(E.kinds.join("+")); }
    ok("埋點 connect_failed:" + n + " 四種失敗各送一次、分得開", got.join() === "blave_timeout,blave_denied,blave_cancel,blave_oauth", got);
  }
  for (const n of ["planLogin", "planRelogin", "blaveLoginFlow", "planSignIn"]) {
    const E = uiEnv(); const p = E.blaveGoNow(E.b); await E.settle();
    if (n === "planSignIn") await E.planSignIn({ textContent: "cn.blave.btn", dataset: {}, isConnected: true }); else await FLOWS[n](E);
    ok("等待中按別的登入鈕(" + n + "):重開同一頁,不取消、不另開一次", E.reopened === 1 && E.cancelled === 0 && E.get().oauthPending); E.res({}); await p;
  }

  for (const [n, f] of [["blaveGo", (E, b) => E.blaveGo(b)], ["planSignIn", (E, b) => E.planSignIn(b)]]) {
    const E = uiEnv(); const p = E.blaveGoNow(E.b); await E.settle();
    await f(E, { textContent: "cn.blave.btn", dataset: {}, isConnected: true }); const a = [E.reopened, E.cancelled];
    await f(E, { textContent: "oauth.cancel", dataset: {}, isConnected: true });
    ok("§2.3 " + n + ":字還是登入 → 重開授權頁;字已經是取消 → 取消", a.join() === "1,0" && E.reopened === 1 && E.cancelled === 1, [a, E.reopened, E.cancelled]);
    E.res({}); await p;
  }
  { const E = uiEnv(); const p = E.planLogin(); await E.settle(); E.planLogin(); ok("§2.3 帳號與方案那顆(等待中就是「取消」):再按是取消", E.cancelled === 1 && E.reopened === 0); E.res({}); await p; }
  { // §5 每一個入口都按得到取消:不管哪條路開始、連著哪個 AI、登入過沒有,設定 › 模型接入 Blave 那一列都是〔取消等待〕而且沒被鎖
    const M = new Function("codexPkgRow", "authUnknown", "whyState", cut(app, "mdlOptions") + "\nreturn mdlOptions;")(() => null, () => false, () => null), bad = [];
    for (const c of [null, "blave", "claude", "codex", "apikey"]) for (const tok of [false, true]) for (const login of [null, "claude"]) { const o = M({}, c, tok, { oauth: true, login }, null, null)[0]; if (o.kind !== "blave" || o.act !== "oauth.cancel") bad.push([c, tok, login]); }
    ok("§5 任何入口開始的登入,設定 › 模型接入都按得到取消", !bad.length && /b\.disabled = waiting && o\.act !== "login\.cancel" && o\.act !== "oauth\.cancel"/.test(cut(app, "mdlPaint")) && /if \(o\.act === "oauth\.cancel"\) return window\.blave\.cancelOAuth\(\);/.test(cut(app, "mdlAct")), bad); }
  ok("等 Blave 登入時設定 › 模型接入與額度用完的框不鎖(只有等本機登入才鎖)", /const waiting = !!pend\.login;/.test(cut(app, "mdlPaint")) && /const waiting = !!loginPending;/.test(cut(app, "laiPaint")));

  { // 額度用完那個框
    class N { constructor(tag) { this.tag = tag; this.dataset = {}; this.kids = []; this._t = ""; this.h = {}; } set textContent(v) { this._t = v; this.kids = []; } get textContent() { return this._t + this.kids.map((k) => k.textContent).join(""); } append(...k) { this.kids.push(...k); } setAttribute() {} addEventListener(e, f) { this.h[e] = f; } focus() { doc.activeElement = this; } contains(x) { return x === this || this.kids.some((k) => k.contains(x)); } }
    const w = new N("p"), doc = { activeElement: null, createElement: (x) => new N(x) }, S = { on: true, n: 0, lang: "" };
    const paint = new Function("$", "document", "t", "S", "window", "with (S) { " + cut(app, "laiWaitPaint").replace(/oauthPending/g, "S.on") + "\nreturn laiWaitPaint; }")(() => w, doc, (k) => S.lang + k, S, { blave: { cancelOAuth: () => { S.n++; } } });
    paint(); const b = w.kids.find((k) => k.tag === "button"); b.h.click(); paint();
    ok("額度用完的框:等待中有〔取消等待〕,按了取消;重畫不重建", w.textContent === "lai.waitoauth.cancel" && S.n === 1 && w.kids.includes(b));
    S.lang = "en:"; paint(); ok("…切語言會重畫", w.textContent === "en:lai.waiten:oauth.cancel"); S.lang = ""; paint(); w.kids.find((k) => k.tag === "button").focus();
    S.on = false; ok("…等待結束那一行收掉,焦點交還", paint() === true && w.kids.length === 0);
    ok("…接在 laiPaint 裡、框裡有那一行", /const freed = laiWaitPaint\(\);/.test(app) && read("renderer/index.html").includes('<p class="cn-wait" id="lai-wait" role="status"></p>')); }
  { const st = read("renderer/strings.js"); ok("逾時那句講 30 分鐘,沒有舊的 5 分鐘", st.includes("授權逾時（30 分鐘）。") && st.includes("Authorization timed out (30 minutes).") && !/授權逾時（5|timed out \(5 minutes/.test(st)); }
  done = true; console.log(red ? red + " 項沒過" : "全過"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
