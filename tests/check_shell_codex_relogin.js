// Codex token 失效(uid 34832:憑證檔在、refresh token 已作廢)的出路只有一條:連結偵測照舊看憑證檔算已登入,
// 第一則訊息 runtime 回 needs_login → 工作頁畫〔登入 Codex〕卡 → 按下去走 `codex login`。這支把那條鏈從 renderer 一路釘到主行程。
// renderer 那半用 app.js 原文切出來跑(假卡、假 window.blave),主行程那半看原文;`codex login` 真的 spawn 見 check_shell_codex_login.js 5。
// 跑法:node tests/check_shell_codex_relogin.js
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell");
const app = fs.readFileSync(path.join(SHELL, "renderer", "app.js"), "utf8");
const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
const preload = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8");
let red = 0; const t = (n, ok, info) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || info === undefined ? "" : "  " + JSON.stringify(info))); if (!ok) red++; };
const grab = (s, re, name) => { const m = s.match(re); if (!m) { console.log("FAIL  找不到 " + name); process.exit(1); } return m[0]; };
const fnOf = (s, name) => grab(s, new RegExp("^(?:async )?function " + name + "\\([^)]*\\) \\{[\\s\\S]*?\\n\\}", "m"), name);
const oneLine = (s, name) => grab(s, new RegExp("^function " + name + "\\(.*$", "m"), name);

const NEEDS = grab(app, /^\s*if \(c\.code === "needs_login" && !turnFaulted\) \{.*\}$/m, "needs_login 那一行").trim();
const PIECES = [oneLine(app, "localAuthFault"), oneLine(app, "sysLz"), fnOf(app, "addFault"), fnOf(app, "localLoginFlow"), fnOf(app, "agentLoginRun")].join("\n");

(async () => {
  const calls = [], cards = [], events = [];
  let loginResult = { ok: true, cancelled: false, code: 0, cantRun: false };
  const card = { el: {}, cur: null, set(o) { this.cur = o; } };
  const env = new Function("window", "t", "cmdLine", "resendState", "trackEvent", "trackFeature", "faultCard",
    "let loginPending = null, oauthPending = false, loginSpawned = null, turnFaultEl = null, turnFaulted = false, turnFail = null;\n" +
    "let turnOwn = null, turnRec = { cards: [] };\n" +   // addFault 把卡綁這一輪的記錄、記下畫過既有專屬卡(spec desktop-turn-failed §4.1)
    "const LOCAL_FAULTS = [], LOGIN_OPENED_MS = 1;\nconst blaveLoginFlow = () => {}, creditFlow = () => {};\n" + PIECES +
    "\nreturn { onEvent: (c) => { " + NEEDS + " }, state: () => ({ turnFaulted, turnFail, loginPending, faults: LOCAL_FAULTS.length }) };")(
    { blave: { agentLogin: (kind) => { calls.push(kind); return Promise.resolve(loginResult); }, cancelAgentLogin: () => true } },
    (k, v) => k + (v && v.name ? ":" + v.name : ""), () => null, (c, ok) => ({ calm: true, text: ok() }),
    (n, p) => events.push([n, p]), (n) => events.push([n]), () => { cards.push(card); return card; });

  env.onEvent({ type: "error", code: "needs_login", message: "Your access token could not be refreshed. Please log out and sign in again." });
  t("needs_login → 一張本機登入卡,turn_failed 記 auth", cards.length === 1 && env.state().turnFaulted && env.state().turnFail === "auth" && env.state().faults === 1, env.state());
  t("…卡上的鈕是〔登入 Codex〕(fault.localAuthBtn,name=Codex)", card.cur && card.cur.label === "fault.localAuthBtn:Codex" && typeof card.cur.on === "function", card.cur);
  if (card.cur && typeof card.cur.on === "function") await card.cur.on();
  t("…按下去 → window.blave.agentLogin(\"codex\")(主行程跑 codex login)", calls.length === 1 && calls[0] === "codex", calls);
  t("…登入成功 → 卡換成登入好了、除名、記 codex_login_ok", card.cur.calm === true && card.cur.text === "login.ok:Codex" && env.state().faults === 0 && events.some((e) => e[0] === "codex_login_ok") && env.state().loginPending === null, { card: card.cur, events });
  env.onEvent({ type: "error", code: "needs_login" });
  t("同一輪第二則 needs_login 不再畫一張", cards.length === 1);

  // 主行程那半:IPC 名字對得上、codex 跑的是 `login`
  t("preload:agentLogin 打 agent-login", /agentLogin: \(kind\) => ipcRenderer\.invoke\("agent-login", kind\)/.test(preload));
  t("main:agent-login 交給 agentLogin(kind)", /handle\("agent-login", \(e, kind\) => agentLogin\(String\(kind \|\| ""\)/.test(main));
  const al = fnOf(main, "agentLogin");
  t("main:agentLogin 的 codex 跑 [\"login\"]、路徑是偵測到的隨包那顆", /cmdWrap\(bin, kind === "claude" \? \["auth", "login"\] : \["login"\]\)/.test(al) && /d\.codex\.path/.test(al));
  // 連結偵測不打網路驗 token(稽核 codex-relogin-2026-11-28 B-1):cloud list 沒有 Codex 自己的 401 復原,又會替只用 Claude 的人輪替 refresh token
  t("main:偵測不跑 codex cloud／不驗 token,憑證檔在就算已登入", !/\["cloud", "list"/.test(fnOf(main, "detectAgentsRaw")) && /out\.codex\.via = "pkg"; out\.codex\.loggedIn = true;/.test(main));

  console.log(red ? red + " 紅" : "ALL PASS");
  process.exit(red ? 1 : 0);
})();
