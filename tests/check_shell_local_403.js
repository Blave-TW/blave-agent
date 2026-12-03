// 本機 Claude 回 403 不講成「沒有登入」(spec desktop-local-claude-403-copy-2026-12-02)。
// app.js 的 classifyFault／turnFailOf／authFailSrc／addFault／localLoginFlow 照原文切出來配假卡跑;不起 Electron、不跑 CLI。
// 跑法:node tests/check_shell_local_403.js
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const app = fs.readFileSync(path.join(R, "app.js"), "utf8");
const STR = new Function(fs.readFileSync(path.join(R, "strings.js"), "utf8") + "; return STRINGS;")();
let red = 0; const t = (n, ok, info) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || info === undefined ? "" : "  " + JSON.stringify(info))); if (!ok) red++; };
const grab = (re, name) => { const m = app.match(re); if (!m) { console.log("FAIL  找不到 " + name); process.exit(1); } return m[0]; };
const fnOf = (name) => grab(new RegExp("^(?:async )?function " + name + "\\([^)]*\\) \\{[\\s\\S]*?\\n\\}", "m"), name);
const oneLine = (name) => grab(new RegExp("^function " + name + "\\(.*$", "m"), name);

const PIECES = [oneLine("localAuthFault"), oneLine("sysLz"), fnOf("classifyFault"), fnOf("turnFailOf"), fnOf("authFailSrc"), fnOf("addFault"), fnOf("localLoginFlow")].join("\n");
const mk = (cur, loginResult) => {
  const cards = [];
  const env = new Function("window", "t", "cmdLine", "resendState", "trackEvent", "trackFeature", "faultCard", "akFault", "agentLoginRun",
    "let cur = " + JSON.stringify(cur) + ", turnModel = null, turnCap = false, loginPending = null, oauthPending = false, turnFaultEl = null, turnOwn = null, turnRec = { cards: [] };\n" +
    "const LOCAL_FAULTS = [], MP = { models: [] }, NO_MODEL_RE = /^$x/;\nconst limitMatch = () => null, blaveLoginFlow = () => {}, creditFlow = () => {};\n" + PIECES +
    "\nreturn { classifyFault, turnFailOf, authFailSrc, addFault, setKf: (v) => { turnRec = { cards: [], kf: v }; } };")(
    { blave: { cancelAgentLogin: () => true } }, (k, v) => k + (v && v.name ? ":" + v.name : ""), () => "CMD", (c, ok) => ({ calm: true, text: ok() }),
    () => {}, () => {}, () => { const c = { el: {}, cur: null, set(o) { this.cur = o; } }; cards.push(c); return c; },
    (text) => (/^API Error: 40[13]/.test(text) ? { ak: true } : null), () => Promise.resolve(loginResult || { ok: false, cancelled: false, busy: false }));
  return { env, cards };
};

const R403 = 'API Error: 403 {"error":{"type":"forbidden","message":"Request not allowed"}}';
const { env: C } = mk("claude");

// ── 分類 ──
for (const [x, why] of [[R403, "開頭 API Error: 403"], ["Failed to authenticate. API Error: 403 forbidden", "帶 Failed to authenticate. 前綴"], [R403 + " · Please run /login", "帶 · Please run /login 尾巴(issue #10776 的原文)"]]) {
  const f = C.classifyFault(x);
  t("本機 Claude 403(" + why + ")→ 本機 fault、status 403", f && f.flow === "local" && f.kind === "claude" && f.status === 403, f);
  t("…turnFailOf 照舊 auth", C.turnFailOf(f, x) === "auth");
}
t("…authFailSrc 照舊回 403(埋點值不變)", C.authFailSrc(R403) === "403" && C.authFailSrc("Failed to authenticate. API Error: 403 x") === "403");
for (const x of ["API Error: 401 {\"type\":\"error\"}", "Not logged in · Please run /login", "Failed to authenticate. API Error: 401 x"]) {
  const f = C.classifyFault(x);
  t("本機 Claude「" + x.slice(0, 24) + "」→ 本機 fault、沒有 status(舊句)", f && f.flow === "local" && f.kind === "claude" && !("status" in f), f);
}
t("回覆裡提到 403(沒錨在開頭)不算", C.classifyFault("你的交易所回 API Error: 403,要檢查白名單") === null && C.classifyFault("API Error: 4031") === null);
t("接 Blave AI 的 403 → 照舊 flow blave", (() => { const f = mk("blave").env.classifyFault(R403); return f && f.flow === "blave" && !("status" in f); })());
t("自帶金鑰 → 照舊走 akFault", mk("apikey").env.classifyFault(R403).ak === true);
t("Codex 的 403 這次不動(照舊沒登入那張)", (() => { const f = mk("codex").env.classifyFault(R403); return f && f.flow === "local" && f.kind === "codex" && !("status" in f); })());

// ── 畫卡 ──
{ const { env, cards } = mk("claude");
  env.addFault(env.classifyFault(R403));
  const c = cards[0];
  t("403 卡:新句子＋〔重新登入〕鈕", c.cur.text === "fault.local403:Claude Code" && c.cur.label === "fault.local403Btn:Claude Code" && typeof c.cur.on === "function", c.cur);
  t("…換語言重畫(sysLz)照樣是 403 句", c.cur.__mk && c.cur.__mk().text === "fault.local403:Claude Code");
  const p = c.cur.on();
  t("…按下去等待中:句子不變、鈕換取消", c.cur.text === "fault.local403:Claude Code" && c.cur.label === "login.cancel", c.cur);
  p.then(() => t("…登入沒完成:login.failed＋重試", c.cur.text === "login.failed:Claude Code" && c.cur.label === "login.retry", c.cur)).then(() => {
    const k = mk("claude"); k.env.setKf(true); k.env.addFault(k.env.classifyFault(R403));
    t("跑到一半才 403:沒有跑完那句", k.cards[0].cur.text === "fault.local403Part:Claude Code", k.cards[0].cur);
    const o = mk("claude"); o.env.addFault(o.env.classifyFault("API Error: 401 x"));
    t("401 卡照舊:沒有登入那句、〔登入〕鈕", o.cards[0].cur.text === "fault.localAuth:Claude Code" && o.cards[0].cur.label === "fault.localAuthBtn:Claude Code", o.cards[0].cur);

    // ── 字串 ──
    const KEYS = ["fault.local403", "fault.local403Part", "fault.local403Btn"];
    t("兩語都有三個 key、都帶 {name}", ["en", "zh"].every((l) => KEYS.every((key) => typeof STR[l][key] === "string" && STR[l][key].includes("{name}"))));
    t("403 句不說沒有登入", ["fault.local403", "fault.local403Part"].every((key) => !/沒有登入|沒登入/.test(STR.zh[key] || "沒有登入") && !/n[’']t signed in|not (signed|logged) in/i.test(STR.en[key] || "not signed in")));
    const FINAL = { zh: ["{name} 拒絕了這次請求，這一輪沒有跑。", "{name} 拒絕了這次請求，這一輪沒有跑完。", "重新登入 {name}"],
      en: ["{name} rejected the request, so this turn didn’t run.", "{name} rejected the request, so this turn didn’t finish.", "Sign In to {name} Again"] };
    t("三句逐字是設計師定稿(designer local-403-copy-2026-12-03)", ["zh", "en"].every((l) => KEYS.every((key, i) => STR[l][key] === FINAL[l][i])), KEYS.map((key) => [STR.zh[key], STR.en[key]]));
    t("403 兩句跟沒登入那兩句不同字", STR.zh["fault.local403"] !== STR.zh["fault.localAuth"] && STR.en["fault.local403Part"] !== STR.en["fault.localAuthPart"]);
    console.log(red ? "\n" + red + " FAIL" : "\nALL PASS"); process.exit(red ? 1 : 0);
  });
}
