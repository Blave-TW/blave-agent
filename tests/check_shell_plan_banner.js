// 方案狀態橫幅(shell/planbanner.js 主行程那一半 + shell/renderer/planbanner.js 畫面;設計 plan-notice-inapp-2026-12-01 做法 A)。
// 不起 Electron、不打真的 api:主行程那一半 post 是假的;畫面那一半整個檔在 vm 裡跑,DOM、window.blave、app.js 的幾支都是替身。
//   1. 主行程:打 /oauth/desktop/plan/banner、body 只有 token 與 app_secret;沒登入不打;404(舊 api)／401／429／5xx／連不上／形狀不對都是 ok:false;
//      節流(15 秒、force 2 秒)、在途換帳號不交出去、reset 之後重讀;回應只留畫面要的欄位
//   2. 每個 kind 的字與鈕(zh、en 用真的 strings.js),鈕的去處只看 action
//   3. 可關不可關、指紋、關了不再出、下一個門檻照出;過去的 grace_until;金額或時刻缺了、kind／action／level 不認得整則不畫
//   4. 畫面:讀不到維持原樣、付清收掉、兩個視角共用同一格、鈕按下去去哪(沒有一顆直接扣款)、埋點只送列舉值
//   5. 接線:IPC 只收自家頁面、憑證不出主行程、時機(啟動、回前景、登入登出、付款)、不輪詢、打包清單、字與網頁同一句
// 跑法:node tests/check_shell_plan_banner.js(旁邊有 web 樹或 BLAVE_WEB_DIR 指到它時另比對網頁的字;BLAVE_API_DIR 指 api 時另比對白名單)
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const rd = (p) => fs.readFileSync(path.join(SHELL, p), "utf8");
const { createPlanBanner, interpret, ENDPOINT, HOLD_MS, FORCE_MS } = require(path.join(SHELL, "planbanner.js"));
const T = require(path.join(SHELL, "telemetry.js"));
const SRC = rd("renderer/planbanner.js"), mainSrc = rd("main.js"), preload = rd("preload.js"), appSrc = rd("renderer/app.js"), html = rd("renderer/index.html"), css = rd("renderer/planbanner.css");
const J = JSON.stringify;
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + J(d))); if (!c) red++; };

/* ── 樣本(欄位照 api docs/notes/account-plan-banner.md;每一則都帶全部鍵)── */
// 時刻一律用台北時間講(UTC+8):樣本用 UTC 建,結果不看這台機器的時區
const NOW = Date.UTC(2026, 11, 1, 2, 0);   // 台北 12/01 10:00
const at = (mo, d, h, mi) => new Date(Date.UTC(2026, mo - 1, d, h - 8, mi || 0)).toISOString().replace(/\.\d{3}Z$/, "Z");
const base = (x) => Object.assign({ kind: "charge_failed", level: "P1", stage: "d1", action: "update_card", server: "stopped", has_card: true, amount_twd: 1440, next_tier: "linux_starter",
  next_cycle: "monthly", short_twd: null, reason_code: "DECLINED", fail_action: "replace_card", paid_until: at(12, 1, 9), server_runs_until: null, grace_until: at(12, 8, 9), ended_at: null,
  next_charge_source: null, no_auto_payment: null, restarts_on_payment: true }, x);
const S = {
  failStopped: base({}),
  failNoCard: base({ has_card: false, action: "pay_due_usdt", short_twd: 1440 }),
  failRunning: base({ server: "running", paid_until: at(12, 3, 9), grace_until: at(12, 10, 9) }),
  failNoSrv: base({ level: "P2", server: "none", amount_twd: 888 }),
  failNoSrvEarly: base({ level: "P2", server: "none", amount_twd: 888, paid_until: at(12, 3, 9) }),
  failOverdue: base({ stage: "final", action: "resume", grace_until: at(11, 30, 9) }),
  firstGrace: base({ kind: "first_period_grace", server: "running", server_runs_until: at(12, 8, 9), grace_until: at(12, 15, 9) }),
  firstGraceAct: base({ kind: "first_period_grace", stage: "grace", action: "activate", server: "running", server_runs_until: at(12, 8, 9), grace_until: at(12, 15, 9) }),
  firstGraceLate: base({ kind: "first_period_grace", server: "stopped", server_runs_until: at(11, 30, 9), grace_until: at(12, 7, 9) }),
  stoppedCancel: base({ kind: "stopped_cancelled", stage: "stopped", action: "resume" }),
  awaitAct: base({ kind: "awaiting_activation", stage: "stopped", action: "activate" }),
  deleteSoon: base({ kind: "delete_soon", stage: "final", action: "resume", grace_until: at(12, 2, 9) }),
  renew7: base({ kind: "renew_due", level: "P2", stage: "7d", action: "pay_next_usdt", server: "running", has_card: false, short_twd: 588, paid_until: at(12, 8, 9), grace_until: at(12, 15, 9) }),
  renew1: base({ kind: "renew_due", level: "P1", stage: "1d", action: "pay_next_usdt", server: "running", has_card: false, short_twd: 588, paid_until: at(12, 2, 9), grace_until: at(12, 9, 9) }),
  renewNoSrv: base({ kind: "renew_due", level: "P2", stage: "7d", action: "pay_next_usdt", server: "none", has_card: false, amount_twd: 888, short_twd: 300, paid_until: at(12, 8, 9) }),
  trialCard: base({ kind: "trial_ending", level: "P2", stage: "3d", action: "view_plan", server: "none", amount_twd: 888, paid_until: at(12, 4, 9), grace_until: null, next_charge_source: "card", no_auto_payment: false }),
  trialWallet: base({ kind: "trial_ending", level: "P2", stage: "1d", action: "view_plan", server: "none", amount_twd: 888, paid_until: at(12, 2, 9), grace_until: null, next_charge_source: "wallet", no_auto_payment: false }),
  trialNone: base({ kind: "trial_ending", level: "P1", stage: "3d", action: "view_plan", server: "none", has_card: false, amount_twd: 888, paid_until: at(12, 4, 9), grace_until: null, next_charge_source: "none", no_auto_payment: false }),
  trialManual: base({ kind: "trial_ending", level: "P2", stage: "3d", action: "view_plan", server: "none", amount_twd: 888, paid_until: at(12, 4, 9), grace_until: null, next_charge_source: "none", no_auto_payment: true }),
  terminated: base({ kind: "terminated", stage: "ended", action: "resume", server: "terminated", grace_until: null, ended_at: at(11, 28, 9) }),
  planEnded: base({ kind: "plan_ended", level: "P2", stage: "ended", action: "resume", server: "none", amount_twd: 888, grace_until: null, ended_at: at(11, 28, 9) }),
  planEndedAct: base({ kind: "plan_ended", level: "P2", stage: "ended", action: "activate", server: "none", amount_twd: 888, grace_until: null, ended_at: at(11, 28, 9) }),  // 主機狀態一律看 server:還沒到期就失敗、主機是用戶自己停的;到期後主機還在跑;試用寬限裡自己停機;到期前主機停著
  failEarlyStopped: base({ paid_until: at(12, 3, 9), grace_until: at(12, 10, 9) }),
  failDueRunning: base({ server: "running" }),
  firstGraceUserStopped: base({ kind: "first_period_grace", server: "stopped", server_runs_until: at(12, 8, 9), grace_until: at(12, 15, 9) }),
  renewStopped: base({ kind: "renew_due", level: "P2", stage: "7d", action: "pay_next_usdt", server: "stopped", has_card: false, short_twd: 588, paid_until: at(12, 8, 9), grace_until: at(12, 15, 9) }),
  cancelRunning: base({ kind: "stopped_cancelled", stage: "stopped", action: "resume", server: "running" }),
  failNoCardEarly: base({ has_card: false, action: "pay_due_usdt", short_twd: 1440, server: "running", paid_until: at(12, 3, 9), grace_until: at(12, 10, 9) }),
};

// 公開價目的手訂外幣價(plan.v3.fx):888 → 30 USD、Linux 基本合計 1,440 → 48 USD
const PV = { agent: { monthly_twd: 888, annual_twd: 8880 }, addons: [{ tier: "linux_starter", addon_monthly_twd: 552, total_monthly_twd: 1440 }],
  fx: { USD: { agent: { monthly: 30, annual: 300 }, addons: { linux_starter: { monthly: 18, annual: 216 } } } } };
/* ── 畫面那一半的替身 ── */
function node(tag) {
  const n = { tagName: tag, className: "", children: [], attrs: {}, listeners: {}, hidden: false, parent: null, _text: null,
    setAttribute(k, v) { n.attrs[k] = String(v); }, getAttribute: (k) => (k in n.attrs ? n.attrs[k] : null),
    appendChild(c) { if (c && typeof c === "object") c.parent = n; n.children.push(c); return c; },
    append(...cs) { cs.forEach((c) => n.appendChild(typeof c === "string" ? { text: c } : c)); },
    addEventListener(ev, fn) { n.listeners[ev] = fn; }, click() { n.listeners.click(); },
    contains(x) { for (let p = x; p; p = p.parent) if (p === n) return true; return false; },
    focus() { n.doc.activeElement = n; },
    get textContent() { return (n._text || "") + n.children.map((c) => (c.text != null ? c.text : c.textContent)).join(""); },
    set textContent(v) { n.children.forEach((c) => { if (c && c.tagName) c.parent = null; }); n.children = []; n._text = v; },
    get offsetParent() { return n.shownInLayout === false ? null : {}; },
  };
  return n;
}
const find = (n, pred, out = []) => { (n.children || []).forEach((c) => { if (c.tagName) { if (pred(c)) out.push(c); find(c, pred, out); } }); return out; };
const byCls = (n, cls) => find(n, (c) => (" " + c.className + " ").includes(" " + cls + " "));
const cut = (src, re, what) => { const m = src.match(re); if (!m) throw new Error("切不出 " + what); return m[0]; };
const p3Src = rd("renderer/planv3.js");
const STAMP = [cut(p3Src, /^function p3Hand\(twd\) \{[\s\S]*?\n\}/m, "p3Hand"), cut(p3Src, /^function p3FxHand\(twd\) \{.*$/m, "p3FxHand"), "function p3Pv() { return __PV; }", cut(appSrc, /^const TPE_FMT = .*$/m, "TPE_FMT"), cut(appSrc, /^function tpeParts\(ms\) \{.*$/m, "tpeParts"), cut(appSrc, /^const billWebUrl = .*$/m, "billWebUrl")].join("\n");

function screen(o) {
  o = o || {};
  const doc = { activeElement: null, documentElement: {} }, mk = (tag) => { const n = node(tag); n.doc = doc; return n; };
  doc.createElement = mk; doc.createElementNS = (_ns, tag) => mk(tag); doc.createTextNode = (s) => ({ text: String(s) });
  const els = { "pbn-stack": mk("div"), ta: mk("textarea") }; els["pbn-stack"].hidden = true;
  const ev = [], went = [], store = {}, handlers = {};
  let reply = o.reply || (() => ({ ok: false }));
  const calls = [];
  // 畫面那一半的「現在」釘在 NOW:樣本的期限都照 NOW 寫,讀真的時鐘會隨日子過去換一則(failNoCardEarly 12/03 09:00 後變已到期)
  const FixedDate = class extends Date { constructor(...a) { if (a.length) super(...a); else super(NOW); } static now() { return NOW; } };
  const sb = { console, document: doc, JSON, Date: FixedDate, Number, Math, Object, String, Array, isFinite, isNaN, Promise, Intl, Map, __PV: o.pv === undefined ? PV : o.pv,
    window: { blave: { planBanner: (force) => { calls.push(force); return Promise.resolve().then(() => reply(calls.length)); },
      onWindowActive: (fn) => { handlers.active = fn; }, onPlanBannerStale: (fn) => { handlers.stale = fn; }, openExternal: (u) => went.push("ext:" + u) } },
    $: (id) => els[id] || null,
    lsGet: (k) => (k in store ? store[k] : null), lsSet: (k, v) => { if (o.lsBroken) return; store[k] = String(v); },
    trackEvent: (name, props) => ev.push(name + ":" + J(props)),
    planOpen: () => went.push("settings"), planHostGo: () => went.push("host"), p3OpenAgent: (_b, _n, from) => went.push("box:" + from), p3Live: () => o.p3 !== false,
    libExtIcon: () => { const s = mk("svg"); s.className = "ic ext"; return s; } };
  vm.createContext(sb);
  vm.runInContext(rd("renderer/strings.js") + "\n" + rd("renderer/i18n.js") + "\n" + STAMP + "\nsetLang(" + J(o.lang || "zh") + ");\n" + SRC
    + "\nthis.__ = { setPv: (v) => { __PV = v; }, pbnView, pbnCopy, pbnExit, pbnParts, pbnWhen, pbnPaint, pbnRefresh, pbnSeen, pbnDismissed, PBN, PBN_KINDS, PBN_ACTIONS, PBN_GA_KIND, PBN_GA_STAGE, PBN_LS_KEY, setLang, t };", sb);
  const M = sb.__, host = els["pbn-stack"];
  const text = (v) => ({ title: M.pbnParts(v.title, NOW).map((x) => x.text).join(""), body: v.body.map((p) => M.pbnParts(p, NOW).map((x) => x.text).join("")).join(o.lang === "en" ? " " : ""), btn: M.t("pbn." + v.label) });
  return { M, host, els, ev, went, store, handlers, calls, doc, text, setReply: (f) => { reply = f; }, box: () => byCls(host, "nb")[0] || null,
    drawn: () => { const b = byCls(host, "nb")[0]; return b ? { title: byCls(b, "nb-title")[0].textContent, body: byCls(b, "nb-body")[0].textContent, btn: byCls(b, "nb-act")[0].textContent,
      crit: / nb-crit/.test(" " + b.className), role: b.attrs.role, x: byCls(b, "nb-x").length === 1, dot: byCls(b, "nb-dot").length === 1, ext: byCls(b, "ext").length === 1 } : null; } };
}
const settle = () => new Promise((r) => setTimeout(r, 5));

(async () => {
  /* ── 1. 主行程 ── */
  const mk = (reply, o) => { const sent = []; let creds = o && "creds" in o ? o.creds : { token: "acct-A", appSecret: "appsec-A" }, tm = 1000;
    const h = createPlanBanner({ apiBase: "https://api.test", post: async (u, b) => { sent.push([u, b]); return reply(sent.length); }, getCreds: () => creds, now: () => tm });
    return { h, sent, tick: (ms) => { tm += ms; }, creds: (c) => { creds = c; } }; };
  { const m = mk(() => ({ status: 200, body: { active: S.failStopped } })), r = await m.h.read(false);
    ok("打 /oauth/desktop/plan/banner,body 只有 token 與 app_secret", m.sent.length === 1 && m.sent[0][0] === "https://api.test/oauth/desktop/plan/banner" && ENDPOINT === "/oauth/desktop/plan/banner"
      && J(m.sent[0][1]) === '{"token":"acct-A","app_secret":"appsec-A"}', m.sent);
    ok("200:ok 真、active 只留畫面要的欄位(reason_code、fail_action、next_tier 不過 IPC)", r.ok === true && r.active.kind === "charge_failed" && r.active.amount_twd === 1440 && r.active.grace_until === S.failStopped.grace_until
      && J(Object.keys(r.active).sort()) === J(["action", "amount_twd", "ended_at", "grace_until", "has_card", "kind", "level", "next_charge_source", "no_auto_payment", "paid_until", "restarts_on_payment", "server", "server_runs_until", "short_twd", "stage"]), r);
    await m.h.read(false); m.tick(HOLD_MS - 1); await m.h.read(false);
    ok("15 秒內重複讀用上一次的答案(回前景連續觸發不重打)", m.sent.length === 1 && HOLD_MS === 15000);
    await m.h.read(true);
    ok("force(付款回程、登入切換):2 秒外就重讀", m.sent.length === 2 && FORCE_MS === 2000);
    await m.h.read(true); m.tick(FORCE_MS + 1); await m.h.read(true);
    ok("force 2 秒內連打也只算一次", m.sent.length === 3); }
  ok("{active: null}(付清了、沒事的人):ok 真、active null", J(interpret({ status: 200, body: { active: null } })) === '{"ok":true,"active":null}');
  { const bad = [["404(舊 api 還沒有這支)", { status: 404, body: "<html>Not Found</html>" }], ["401", { status: 401, body: { error_code: "INVALID_CREDENTIALS" } }], ["429", { status: 429, body: { error_code: "ERR429" } }],
      ["503", { status: 503, body: {} }], ["200 但沒有 active 鍵", { status: 200, body: { ok: true } }], ["200 但 body 是陣列", { status: 200, body: [] }], ["null", null]];
    ok("讀不到一律 ok:false:" + bad.map((b) => b[0]).join("、"), bad.every((b) => J(interpret(b[1])) === '{"ok":false}'), bad.map((b) => interpret(b[1])));
    const m = mk(() => { throw new Error("ETIMEDOUT"); });
    ok("逾時／連不上(post 丟例外):ok:false,不炸", J(await m.h.read(false)) === '{"ok":false}');
    const m2 = mk(() => ({ status: 429, body: {} })); await m2.h.read(false); await m2.h.read(false);
    ok("讀不到也算一次答案:429 之後 15 秒內不再打", m2.sent.length === 1); }
  ok("active 的形狀不對(kind 不是字、是陣列):當沒有這一則;型別不對的欄位變 null", interpret({ status: 200, body: { active: { kind: 5 } } }).active === null && interpret({ status: 200, body: { active: [] } }).active === null
    && (() => { const a = interpret({ status: 200, body: { active: base({ amount_twd: "1440", grace_until: "<img src=x>", short_twd: -3, server: "a b", has_card: "yes", paid_until: "2026-12-01 09:00" }) } }).active;
      return a.amount_twd === null && a.grace_until === null && a.short_twd === null && a.server === null && a.has_card === false && a.paid_until === null; })());
  { const m = mk(() => ({ status: 200, body: { active: S.failStopped } }), { creds: null }), a = await m.h.read(true);
    m.creds({ token: "acct-A", appSecret: "" }); const b = await m.h.read(true);
    ok("沒登入、舊登入沒有 app_secret:不發請求,回 active null(畫面把上一個帳號的收掉)", m.sent.length === 0 && J(a) === '{"ok":true,"active":null}' && J(b) === '{"ok":true,"active":null}'); }
  { let release; const m = mk(() => new Promise((r) => { release = () => r({ status: 200, body: { active: S.failStopped } }); }));
    const p = m.h.read(false), q = m.h.read(false); m.creds({ token: "acct-B", appSecret: "appsec-B" }); release();
    ok("在途時換了帳號:上一個帳號的不交給畫面;同時兩次讀只發一個請求", J(await p) === '{"ok":false}' && J(await q) === '{"ok":false}' && m.sent.length === 1); }
  { let n = 0, release; const m = mk(() => (++n === 1 ? new Promise((r) => { release = () => r({ status: 200, body: { active: S.failStopped } }); }) : { status: 200, body: { active: null } }));
    const old = m.h.read(false); m.h.reset(); const fresh = await m.h.read(true); release(); await old; const again = await m.h.read(false);
    ok("reset()(登入登出、付款):丟掉上一份、重讀;reset 前發的那一筆晚到也不蓋掉新的", m.sent.length === 2 && fresh.active === null && again.active === null, [fresh, again]); }

  /* ── 2. 每個 kind 的字與鈕 ── */
  const zh = screen({ lang: "zh" }), en = screen({ lang: "en" });
  const V = (s, a, now) => s.M.pbnView(a, now || NOW, true);
  const N = (x) => J(x).replace(/ /g, " ");   // 金額與幣別之間是不斷行空格:比字時當一般空格,另有一條專門釘它
  const Z = (a, now) => zh.text(V(zh, a, now)), E = (a, now) => en.text(V(en, a, now));
  const same = (name, got, want) => ok(name, N(got) === N(want), got);
  same("扣款失敗、到期後被方案停機(有卡):標題掛「主機已停機」、多寫部位、付清就復機", Z(S.failStopped), { title: "扣款失敗，主機已停機", body: "交易所上的部位不會自動平倉。12/08 09:00 前付清 1,440 TWD 就復機，逾期終止主機、清除策略與資料。", btn: "更新付款方式" });
  same("…en 同網頁那一句(machine／terminated;刷卡那一筆寫 TWD,接手訂價的換算括號)", E(S.failStopped), { title: "Payment Failed, Machine Stopped", body: "Positions on the exchange stay open. Pay 1,440 TWD (about 48 USD) by 12/08 09:00 to restart the machine, or it's terminated, erasing strategies and data.", btn: "Update Payment Method" });
  for (const r of [false, undefined, "true"]) same("付清不會自動開機、舊 api 沒有這一欄(restarts_on_payment " + r + "):期限與金額照講,不說復機",
    [Z(base({ restarts_on_payment: r })), E(base({ restarts_on_payment: r })).body], [{ title: "扣款失敗，主機已停機", body: "交易所上的部位不會自動平倉。12/08 09:00 前付清 1,440 TWD，逾期終止主機、清除策略與資料。", btn: "更新付款方式" },
      "Positions on the exchange stay open. Pay 1,440 TWD (about 48 USD) by 12/08 09:00, or the machine is terminated, erasing strategies and data."]);
  ok("主行程只認布林 true", ["true", 1, null].every((v) => interpret({ status: 200, body: { active: base({ restarts_on_payment: v }) } }).active.restarts_on_payment === false) && interpret({ status: 200, body: { active: base({}) } }).active.restarts_on_payment === true);
  same("沒卡、已到期:標題換「到期未付」、鈕「用 USDT 付清」", Z(S.failNoCard), { title: "方案到期未付，主機已停機", body: "交易所上的部位不會自動平倉。12/08 09:00 前付清 1,440 TWD 就復機，逾期終止主機、清除策略與資料。", btn: "用 USDT 付清" });
  same("沒卡、還沒到期:鈕是「用 USDT 儲值」(網站方案卡這時沒有付清那顆)", [Z(S.failNoCardEarly).btn, E(S.failNoCardEarly).btn, Z(S.failNoCardEarly).title], ["用 USDT 儲值", "Top Up with USDT", "扣款失敗"]);
  same("還沒到期就失敗、主機在跑:到期前付清主機照跑,再講逾期停機與終止時刻", Z(S.failRunning), { title: "扣款失敗", body: "12/03 09:00 前付清 1,440 TWD，主機照跑。逾期停機，12/10 09:00 終止主機。", btn: "更新付款方式" });
  same("還沒到期就失敗、主機是用戶自己停的:標題不掛「主機已停機」、不說復機,部位句照 server 出", Z(S.failEarlyStopped), { title: "扣款失敗", body: "主機停機中，交易所上的部位不會自動平倉。12/10 09:00 前付清 1,440 TWD，逾期終止主機、清除策略與資料。", btn: "更新付款方式" });
  same("…試用寬限還沒過 server_runs_until、主機自己停著:同一句「主機停機中」", [Z(S.firstGraceUserStopped).body, E(S.firstGraceUserStopped).body], ["主機停機中，交易所上的部位不會自動平倉。12/15 09:00 前付清 1,440 TWD，逾期終止主機、清除策略與資料。", "The machine is stopped, and positions on the exchange stay open. Pay 1,440 TWD (about 48 USD) by 12/15 09:00, or the machine is terminated, erasing strategies and data."]);
  same("到期後主機還在跑:不說復機、沒有部位句", Z(S.failDueRunning), { title: "扣款失敗", body: "12/08 09:00 前付清 1,440 TWD，逾期終止主機、清除策略與資料。", btn: "更新付款方式" });
  same("沒主機、已到期(只用電腦版):Blave 資料已暫停;沒有部位句", Z(S.failNoSrv), { title: "扣款失敗，Blave 資料已暫停", body: "12/08 09:00 前沒付清 888 TWD，方案就結束。", btn: "更新付款方式" });
  same("…en", E(S.failNoSrv), { title: "Payment Failed, Blave Data Paused", body: "Pay 888 TWD (about 30 USD) by 12/08 09:00, or the plan ends.", btn: "Update Payment Method" });
  same("沒主機、還沒到期:標題只寫扣款失敗", Z(S.failNoSrvEarly).title, "扣款失敗");
  same("試用第一期寬限(主機照跑)", Z(S.firstGrace), { title: "第一期扣款失敗", body: "12/08 09:00 前付清 1,440 TWD，主機照跑。逾期停機，12/15 09:00 終止主機。", btn: "更新付款方式" });
  same("…待開通那一種:鈕〔開通方案〕", Z(S.firstGraceAct), { title: "方案待開通", body: "12/08 09:00 前付第一期 1,440 TWD，主機照跑。逾期停機，12/15 09:00 終止主機。", btn: "開通方案" });
  same("…server_runs_until 已過、被方案停機:標題掛上「主機已停機」", Z(S.firstGraceLate), { title: "第一期扣款失敗，主機已停機", body: "交易所上的部位不會自動平倉。12/07 09:00 前付清 1,440 TWD，逾期終止主機、清除策略與資料。", btn: "更新付款方式" });
  same("…還在 server_runs_until 之前、主機是用戶自己停的:標題不掛", Z(S.firstGraceUserStopped).title, "第一期扣款失敗");
  ok("…名下沒主機的試用寬限不畫(後端到不了)", ["none", "terminated"].every((sv) => V(zh, Object.assign({}, S.firstGrace, { server: sv })) === null));
  same("取消後到期停機", Z(S.stoppedCancel), { title: "方案已到期，主機已停機", body: "交易所上的部位不會自動平倉。12/08 09:00 前付 1,440 TWD 恢復方案，逾期終止主機、清除策略與資料。", btn: "恢復方案" });
  same("…主機還在跑:標題只寫已到期", Z(S.cancelRunning).title, "方案已到期");
  same("待開通停機:鈕〔開通並開機〕", Z(S.awaitAct), { title: "方案待開通，主機已停機", body: "交易所上的部位不會自動平倉。12/08 09:00 前付第一期 1,440 TWD 開通，逾期終止主機、清除策略與資料。", btn: "開通並開機" });
  same("…en 的鈕寫 Machine", E(S.awaitAct).btn, "Start Plan and Machine");
  same("終止前 24 小時", Z(S.deleteSoon), { title: "24 小時內終止主機", body: "策略與資料 12/02 09:00 永久清除。付 1,440 TWD 恢復方案就能保留。", btn: "恢復方案" });
  same("沒綁卡到期前 7 天", Z(S.renew7), { title: "方案 12/08 09:00 到期，錢包還差 588 TWD", body: "沒付下一期 1,440 TWD 就停機，策略停止。", btn: "用 USDT 付下一期" });
  same("…en:錢包差額寫 USD(÷ 顯示匯率、進位到 0.1)", E(S.renew7), { title: "Plan Due 12/08 09:00, Balance Short by 19.6 USD", body: "Without the next 1,440 TWD (about 48 USD), the machine stops and strategies halt.", btn: "Pay Next Period in USDT" });
  same("到期前 1 天:多寫部位", Z(S.renew1).body, "沒付下一期 1,440 TWD 就停機，策略停止。交易所上的部位不會自動平倉。");
  same("到期前、主機停著:不說「就停機」,講逾期終止", [Z(S.renewStopped).body, E(S.renewStopped).body], ["沒付下一期 1,440 TWD，逾期會終止主機、清除策略與資料。", "Unless the next 1,440 TWD (about 48 USD) is paid, the machine is terminated, erasing strategies and data."]);
  { const noHand = screen({ lang: "en", pv: { agent: { monthly_twd: 999 }, addons: [], fx: { USD: { agent: { monthly: 30 }, addons: {} } } } }), none = screen({ lang: "en", pv: null });
    const body = (sc) => sc.text(sc.M.pbnView(S.failNoSrv, NOW, true)).body;
    same("手訂價表上沒有這個金額、或讀不到公開價目:不接換算括號(不退回 ÷ 匯率);zh 一律沒有括號", [body(noHand), body(none), /about|約/.test(J(Z(S.failStopped)))], ["Pay 888 TWD by 12/08 09:00, or the plan ends.", "Pay 888 TWD by 12/08 09:00, or the plan ends.", false]);
    ok("外語面幣別用 main 上的那幾支(fxWallet、p3FxHand),沒有自己另算一份", /k\[1\] === "fx"\) return \{ text: p3FxHand\(v\.p\)/.test(SRC) && /fxWallet\(v\.s, true\)/.test(SRC) && !/pbnShort|lib\.fxRate/.test(SRC)); }
  same("到期前、沒主機:講 Blave 資料", Z(S.renewNoSrv).body, "沒付下一期 888 TWD，Blave 資料就暫停。");
  same("試用到期前(刷卡)", Z(S.trialCard), { title: "試用 12/04 09:00 到期", body: "到期時刷卡扣第一期 888 TWD，到期前取消不收費。", btn: "看方案" });
  same("…錢包／沒卡又不夠／不自動扣", [Z(S.trialWallet).body, Z(S.trialNone).body, Z(S.trialManual).body], ["到期時從錢包扣第一期 888 TWD，到期前取消不收費。", "沒有綁卡，錢包也不夠付第一期 888 TWD。到期會扣款失敗。", "到期不會自動扣款，付第一期 888 TWD 才會繼續。"]);
  same("已終止", [Z(S.terminated), E(S.terminated)], [{ title: "主機已於 11/28 09:00 終止", body: "策略與資料已清除，方案已結束。", btn: "恢復方案" }, { title: "Machine Terminated 11/28 09:00", body: "Strategies and data were erased, and the plan has ended.", btn: "Resume Plan" }]);
  same("方案已結束(沒主機)", Z(S.planEnded), { title: "方案已於 11/28 09:00 結束", body: "Blave 資料已暫停。", btn: "恢復方案" });
  // 期限一律台北時間(Wei 裁):同一個數字不看這台電腦的時區;跨年帶年
  same("時刻固定台北:UTC 12/07 17:00 = 台北 12/08 01:00;UTC 午夜前後的日期照台北翻", [zh.M.pbnWhen(Date.UTC(2026, 11, 7, 17, 0), NOW), zh.M.pbnWhen(Date.UTC(2026, 11, 7, 15, 59), NOW), zh.M.pbnWhen(Date.UTC(2026, 11, 7, 16, 0), NOW)], ["12/08 01:00", "12/07 23:59", "12/08 00:00"]);
  same("跨年帶年(年也照台北算)", [zh.M.pbnWhen(Date.UTC(2026, 11, 31, 16, 30), NOW), zh.M.pbnWhen(Date.UTC(2025, 11, 28, 1, 0), NOW), zh.M.pbnWhen(Date.UTC(2026, 11, 31, 15, 30), NOW)], ["2027/01/01 00:30", "2025/12/28 09:00", "12/31 23:30"]);
  ok("時刻不讀本機時區:畫面那一半沒有 getHours／getDate／trStamp", !/getHours|getDate\(|getMonth|trStamp|toLocaleTimeString/.test(SRC) && /timeZone: "Asia\/Taipei"/.test(appSrc));
  { const all = Object.keys(S).map((k) => [k, V(zh, S[k]), V(en, S[k])]);
    ok("每個樣本 zh、en 都畫得出來;九個 kind 都有樣本", all.every((r) => r[1] && r[2]) && zh.M.PBN_KINDS.every((k) => Object.values(S).some((a) => a.kind === k)) && zh.M.PBN_KINDS.length === 9, all.filter((r) => !r[1] || !r[2]).map((r) => r[0]));
    const texts = all.map((r) => J(zh.text(r[1])) + J(en.text(r[2]))).join("\n"), btns = all.map((r) => zh.text(r[1]).btn + "|" + en.text(r[2]).btn).join("\n");
    ok("對外寫「終止主機」不寫刪除;en 用 terminated 不用 deleted;不寫「剩 N 天」;不出現 {佔位}、NaN、undefined", !/刪除|delet|剩 ?\d+ ?天|\d+ days? left|\{\w+\}|NaN|undefined|null/i.test(texts), texts.match(/刪除|delet|剩 ?\d+ ?天|\{\w+\}|NaN|undefined|null/i));
    ok("鈕上不寫金額", !/\d/.test(btns), btns);
    ok("金額與幣別之間是不斷行空格(1,440 TWD、19.6 USD 不從中間斷)", !/\d (TWD|USD)/.test(texts) && /1,440 TWD/.test(texts) && /19\.6 USD/.test(texts));
    same("部位那一句照 server:主機停著(終止前 24 小時與期限已過那兩則除外),以及名下有主機的到期前 1 天", all.filter((r) => /部位不會自動平倉/.test(zh.text(r[1]).body)).map((r) => r[0]),
      ["failStopped", "failNoCard", "firstGraceLate", "stoppedCancel", "awaitAct", "renew1", "failEarlyStopped", "firstGraceUserStopped"]);
    same("「…，主機已停機」的標題只在方案把主機停掉時用", all.filter((r) => /，主機已停機$/.test(zh.text(r[1]).title)).map((r) => r[0]), ["failStopped", "failNoCard", "firstGraceLate", "stoppedCancel", "awaitAct"]);
    same("「就復機」只在扣款失敗、到期後被停機那一種", all.filter((r) => /就復機/.test(zh.text(r[1]).body)).map((r) => r[0]), ["failStopped", "failNoCard"]); }
  // 鈕的去處只看 action(同一個 action 落在哪裡看 server)
  { const go = (a, p3) => zh.M.pbnExit(a, NOW, p3 !== false).go;
    same("update_card → 網站綁卡那一格;pay_due_usdt 已到期 → 付清(帶 pay_due)、還沒到期或試用寬限 → 方案卡;pay_next_usdt → 付下一期;view_plan → 設定 › 帳號與方案",
      [go(S.failStopped), go(S.failNoCard), go(S.failNoCardEarly), go(Object.assign({}, S.firstGraceLate, { action: "pay_due_usdt" })), go(S.renew7), go(S.trialCard)], ["card", "due", "plan", "plan", "next", "settings"]);
    same("resume／activate:主機停著 → 網站雲端主機頁的主機卡", [go(S.stoppedCancel), go(S.deleteSoon), go(S.awaitAct), go(S.failOverdue)], ["host", "host", "host", "host"]);
    same("resume、方案已結束沒主機 → Agent 方案框;付款框沒開(舊 api)退回網站;activate 與主機還在的 → 網站方案卡", [go(S.terminated), go(S.planEnded), go(S.planEnded, false), go(S.planEndedAct), go(S.firstGraceAct), go(S.cancelRunning)],
      ["box", "box", "plan", "plan", "plan", "plan"]);
    ok("六個 action 都有去處;不認得的沒有", zh.M.PBN_ACTIONS.length === 6 && zh.M.PBN_ACTIONS.every((x) => !!zh.M.pbnExit(base({ action: x }), NOW, true)) && zh.M.pbnExit(base({ action: "charge_now" }), NOW, true) === null);
    ok("去處不自己推:同一個狀態換了 action 就換鈕字與去處", zh.text(V(zh, base({ action: "pay_due_usdt" }))).btn === "用 USDT 付清" && go(base({ action: "pay_due_usdt" })) === "due" && zh.text(V(zh, base({ action: "resume" }))).btn === "恢復方案"); }

  /* ── 3. 可關不可關、指紋、過去的時刻、缺值 ── */
  { const d = (a) => V(zh, a).dismissible;
    ok("P2 可關;P1 不可關", d(S.failNoSrv) && d(S.renew7) && d(S.trialCard) && d(S.planEnded) && !d(S.failStopped) && !d(S.firstGrace) && !d(S.awaitAct) && !d(S.renew1) && !d(S.trialNone));
    ok("例外:stopped_cancelled、terminated(P1)可關;delete_soon 不可關", d(S.stoppedCancel) && d(S.terminated) && !d(S.deleteSoon));
    same("指紋 = kind + stage + paid_until", V(zh, S.renew7).fp, "plan|renew_due|7d|" + S.renew7.paid_until);
    ok("門檻或期別變了就是另一則", V(zh, S.renew7).fp !== V(zh, Object.assign({}, S.renew7, { stage: "1d" })).fp && V(zh, S.renew7).fp !== V(zh, Object.assign({}, S.renew7, { paid_until: at(12, 9, 9) })).fp
      && V(zh, S.renew7).fp === V(zh, Object.assign({}, S.renew7, { short_twd: 12, amount_twd: 2000 })).fp); }
  same("過去的 grace_until(charge_failed＋resume:方案已失效、主機還在):「主機即將終止」、講期限已過與還付得了的那一條,不出負數", Z(S.failOverdue),
    { title: "主機即將終止", body: "11/30 09:00 的期限已過，策略與資料隨時會清除。付 1,440 TWD 恢復方案就能保留。", btn: "恢復方案" });
  same("…終止前 24 小時那一則過了時刻也一樣", Z(Object.assign({}, S.deleteSoon, { grace_until: at(12, 1, 9) })).title, "主機即將終止");
  { const miss = [["金額缺了", base({ amount_twd: null })], ["金額是 0", base({ amount_twd: 0 })], ["grace_until 缺了", base({ grace_until: null })], ["已終止沒有 ended_at", Object.assign({}, S.terminated, { ended_at: null })],
      ["到期前沒有 short_twd", Object.assign({}, S.renew7, { short_twd: null })], ["試用不知道從哪扣", Object.assign({}, S.trialCard, { next_charge_source: null })], ["kind 不認得", base({ kind: "card_expiring" })],
      ["action 不認得", base({ action: "charge_now" })], ["level 不認得", base({ level: "P3" })], ["server 不認得", base({ server: "paused" })], ["server 缺了", base({ server: null })], ["null", null], ["不是物件", "x"]];
    ok("整則不畫:" + miss.map((m) => m[0]).join("、"), miss.every((m) => V(zh, m[1]) === null && V(en, m[1]) === null), miss.filter((m) => V(zh, m[1]) !== null).map((m) => m[0])); }
  // 跟網頁那一支逐格對:同一批輸入,標題與內文的句子、鈕字、可不可關、指紋、去處都要一樣(參照面;有 web 樹才比)
  { const webJs = path.join(process.env.BLAVE_WEB_DIR || path.join(__dirname, "..", "..", "web"), "app", "static", "js", "agent", "plan_banner.js");
    if (!fs.existsSync(webJs)) console.log("SKIP  與網頁 plan_banner.js 逐格對(需要有方案狀態橫幅的 web 樹:../web 或 BLAVE_WEB_DIR)");
    else { const T = new Proxy({}, { get: (_o, k) => (typeof k === "string" ? k : undefined) }), w = { PLAN_BANNER_CFG: { T, billingUrl: "B", launchUrl: "L", htmlLang: "en", api: "", sep: "" } };
      const wsb = { window: w, Intl, Date, JSON, Object, String, Number, isFinite, isNaN, document: { addEventListener() {} }, localStorage: { getItem: () => null, setItem() {} }, console, setTimeout, clearTimeout };
      vm.createContext(wsb); vm.runInContext(fs.readFileSync(webJs, "utf8"), wsb);
      const key = (k) => (/^t[A-Z]/.test(k) ? "t." : "b.") + (/^[tb][A-Z]/.test(k) ? k[1].toLowerCase() + k.slice(2) : k), btn = (k) => "btn." + k[3].toLowerCase() + k.slice(4);
      const goOf = (wv, a) => (/#box_instance$/.test(wv.href) ? "host" : /#agent-card$/.test(wv.href) ? "card" : /pay_due=1#agent-plan$/.test(wv.href) ? "due" : /pay_next=1#agent-plan$/.test(wv.href) ? "next"
        : a.action === "view_plan" ? "settings" : a.action === "resume" && (a.kind === "terminated" || a.kind === "plan_ended") ? "box" : "plan");
      const shape = (v) => (v ? J([v.title, v.body, v.label, v.go, v.dismissible, v.crit, v.fp]) : "null");
      let n = 0; const bad = [];
      for (const kind of zh.M.PBN_KINDS.concat(["nope"])) for (const server of ["running", "starting", "stopped", "terminated", "none", "odd"]) for (const action of zh.M.PBN_ACTIONS) for (const level of ["P1", "P2"])
        for (const [paid, grace, runs] of [[at(12, 3, 9), at(12, 10, 9), null], [at(11, 30, 9), at(12, 7, 9), null], [at(11, 20, 9), at(11, 30, 9), null], [at(11, 30, 9), at(12, 14, 9), at(12, 7, 9)], [at(11, 20, 9), at(12, 7, 9), at(11, 30, 9)]])
          for (const has_card of [true, false]) for (const stage of ["1d", "d4"]) for (const src of ["card", "none"]) for (const restarts of [true, false]) {
            const a = base({ restarts_on_payment: restarts, kind, server, action, level, stage, has_card, paid_until: paid, grace_until: grace, server_runs_until: runs, ended_at: at(11, 28, 9), short_twd: 588, next_charge_source: src, no_auto_payment: false });
            const wv = wsb.window.PlanBanner.view(a, NOW), mine = zh.M.pbnView(a, NOW, true);
            const want = wv ? J([[key(wv.title[0]), wv.title[1]], wv.body.map((b) => [key(b[0]), b[1]]), btn(wv.label), goOf(wv, a), wv.dismissible, wv.crit, wv.fp]) : "null";
            n++; if (shape(mine) !== want && bad.length < 5) bad.push([kind, server, action, restarts, paid, grace, runs, want, shape(mine)]); }
      ok("與網頁 plan_banner.js 的 view() 逐格相同(" + n + " 組輸入:kind × server × action × 級別 × 時刻 × 有沒有卡)", n > 20000 && bad.length === 0, bad); } }

  /* ── 4. 畫面 ── */
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.failNoSrv }) });
    await settle();
    ok("啟動讀一次(不 force),畫出來;這一格本來是藏著的", s.calls.length === 1 && s.calls[0] === false && s.host.hidden === false && s.drawn().title === "扣款失敗，Blave 資料已暫停", s.drawn());
    ok("P2:role=status、沒有紅點、有關閉鈕;外開網站的鈕帶外連箭頭", s.drawn().role === "status" && !s.drawn().crit && !s.drawn().dot && s.drawn().x && s.drawn().ext);
    ok("曝光送一次,只有列舉值", J(s.ev) === J(['pbn_shown:{"kind":"charge_failed","stage":"d1","level":"P2","action":"update_card"}']), s.ev);
    s.M.pbnPaint(); s.handlers.active(true); await settle();
    ok("回前景再讀一次;同一則不重畫(讀屏不重念)、曝光不重送", s.calls.length === 2 && s.calls[1] === false && s.ev.length === 1 && s.box() !== null);
    const before = s.box();
    s.setReply(() => ({ ok: false })); s.handlers.active(true); await settle();
    ok("讀不到(失敗、逾時、404):已經畫著的維持原樣", s.box() === before);
    byCls(s.box(), "nb-act")[0].click();
    ok("按鈕:外開網站 帳戶 › 方案與付款 的卡那一格,記一次點擊;沒有打任何付款的 IPC", J(s.went) === J(["ext:https://blave.org/landing/zh/setting?tab=billing&from=desktop#agent-card"]) && s.ev[1] === 'pbn_click:{"kind":"charge_failed","stage":"d1","level":"P2","action":"update_card"}', [s.went, s.ev]);
    s.els["pbn-stack"].doc.activeElement = byCls(s.box(), "nb-x")[0];
    byCls(s.box(), "nb-x")[0].click();
    ok("關閉:收掉、記一次、指紋存本機、焦點回輸入框", s.host.hidden === true && s.box() === null && s.ev[2] === 'pbn_close:{"kind":"charge_failed","stage":"d1","level":"P2","action":"update_card"}'
      && Object.keys(JSON.parse(s.store[s.M.PBN_LS_KEY])).join() === "plan|charge_failed|d1|" + S.failNoSrv.paid_until && s.doc.activeElement === s.els.ta, [s.ev, s.store]);
    s.setReply(() => ({ ok: true, active: S.failNoSrv })); s.handlers.stale(); await settle();
    ok("關掉的那一則不再出(重讀也不出)", s.host.hidden === true && s.calls[s.calls.length - 1] === true);
    s.setReply(() => ({ ok: true, active: Object.assign({}, S.failNoSrv, { stage: "final" }) })); s.handlers.stale(); await settle();
    ok("進到下一個門檻再出一次", s.host.hidden === false && s.drawn().title === "扣款失敗，Blave 資料已暫停" && s.ev.filter((e) => /^pbn_shown/.test(e)).length === 2);
    s.setReply(() => ({ ok: true, active: null })); s.handlers.stale(); await settle();
    ok("付清了(active null):下一次讀取就收掉", s.host.hidden === true && s.box() === null); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: false }) }); await settle();
    ok("第一次就讀不到(舊 api 404、沒網路):不畫、不出錯誤、不送埋點", s.host.hidden === true && s.box() === null && s.ev.length === 0);
    s.setReply(() => { throw new Error("ipc"); }); s.handlers.active(true); await settle();
    ok("IPC 丟例外也不炸", s.host.hidden === true); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.failStopped }) }); await settle();
    ok("P1:role=alert、紅點、沒有關閉鈕", s.drawn().role === "alert" && s.drawn().crit && s.drawn().dot && !s.drawn().x);
    s.setReply(() => ({ ok: true, active: null })); s.handlers.stale(); await settle();
    ok("登出(主行程回 active null):收掉", s.host.hidden === true); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.terminated }) }); await settle();
    ok("已終止:P1 但可關;〔恢復方案〕開電腦版的 Agent 方案框(不帶外連箭頭)", s.drawn().crit && s.drawn().x && !s.drawn().ext);
    byCls(s.box(), "nb-act")[0].click(); ok("…按下去開框(框內確認金額才付),不外開", J(s.went) === J(["box:banner"]));
    byCls(s.box(), "nb-x")[0].click(); s.handlers.stale(); await settle();
    ok("…關了不再出", s.host.hidden === true); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.stoppedCancel }) }); await settle();
    byCls(s.box(), "nb-act")[0].click(); ok("主機停著的〔恢復方案〕:外開網站雲端主機頁的主機卡(既有 planHostGo)", J(s.went) === J(["host"])); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.trialCard }) }); await settle();
    byCls(s.box(), "nb-act")[0].click(); ok("〔看方案〕:開設定 › 帳號與方案(app 內)", J(s.went) === J(["settings"]) && !s.drawn().ext); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.renew7 }) }); await settle();
    byCls(s.box(), "nb-act")[0].click(); ok("〔用 USDT 付下一期〕:外開網站付下一期那一格", J(s.went) === J(["ext:https://blave.org/landing/zh/setting?tab=billing&from=desktop&pay_next=1#agent-plan"]));
    s.M.setLang("en"); s.M.pbnPaint();
    ok("換語言重畫", s.drawn().title === "Plan Due 12/08 09:00, Balance Short by 19.6\u00a0USD" && /\(about\u00a048\u00a0USD\)/.test(s.drawn().body) && s.drawn().btn === "Pay Next Period in USDT", s.drawn()); }
  { const p2 = S.trialCard, p1 = Object.assign({}, S.trialCard, { level: "P1", next_charge_source: "none", has_card: false });
    const s = screen({ lang: "zh", reply: () => ({ ok: true, active: p2 }) }); await settle();
    byCls(s.box(), "nb-x")[0].click(); s.setReply(() => ({ ok: true, active: p1 })); s.handlers.stale(); await settle();
    ok("關過的 P2 不藏同指紋的 P1(試用到期前錢包被用掉,升成不可關):照畫", s.M.pbnView(p1, NOW, true).fp === s.M.pbnView(p2, NOW, true).fp && s.host.hidden === false && s.drawn().crit && !s.drawn().x, s.drawn()); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.failNoCard }) }); await settle();
    byCls(s.box(), "nb-act")[0].click(); ok("〔用 USDT 付清〕:外開網站方案卡、帶 pay_due=1", J(s.went) === J(["ext:https://blave.org/landing/zh/setting?tab=billing&from=desktop&pay_due=1#agent-plan"]), s.went); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.failNoCardEarly }) }); await settle();
    s.handlers.active(true); await settle(); const before = s.calls.slice();
    byCls(s.box(), "nb-act")[0].click(); s.handlers.active(true); await settle(); s.handlers.active(true); await settle();
    ok("外開網站去付款後,回前景那一次強制重讀(不等 15 秒節流),只那一次;〔重新付款〕也標", before[before.length - 1] === false && J(s.calls.slice(before.length)) === "[true,false]"
      && /function planRepay\(\) \{ trackFeature\("plan_repay"\); if \(typeof pbnAway === "function"\) pbnAway\(\);/.test(appSrc), s.calls);
    ok("〔用 USDT 儲值〕:只到方案卡,不帶 pay_due", J(s.went) === J(["ext:https://blave.org/landing/zh/setting?tab=billing&from=desktop#agent-plan"]), s.went); }
  { const s = screen({ lang: "en", pv: null, reply: () => ({ ok: true, active: S.failNoSrv }) }); await settle();
    const b0 = s.drawn().body; s.M.setPv(PV); s.M.pbnPaint(); const b1 = s.drawn().body, n1 = s.ev.length; s.M.pbnPaint();
    ok("公開價目晚到:先畫沒有括號,價目到了補畫出括號;同一份不再重畫、曝光不重送;pubLoad 讀到價目會叫 pbnPaint", !/about/.test(b0) && /888\u00a0TWD \(about\u00a030\u00a0USD\)/.test(b1) && s.ev.length === n1 && s.ev.filter((e) => /^pbn_shown/.test(e)).length === 1
      && /pub = r; pubAt = Date\.now\(\); if \(typeof pbnPaint === "function"\) pbnPaint\(\); \}/.test(appSrc), [b0, b1]);
    const z = screen({ lang: "zh", pv: null, reply: () => ({ ok: true, active: S.failNoSrv }) }); await settle();
    const zb = z.box(); z.M.setPv(PV); z.M.pbnPaint();
    ok("…zh 不受影響:價目到了字不變、不重畫", z.box() === zb && !/約|about/.test(z.drawn().body)); }
  { const s = screen({ lang: "zh", reply: () => ({ ok: true, active: S.failNoSrv }) }); s.host.shownInLayout = false; await settle();
    ok("對話欄收起時不算曝光", s.box() !== null && s.ev.length === 0);
    s.host.shownInLayout = true; s.M.pbnSeen(); s.M.pbnSeen();
    ok("…展開後補一次", s.ev.length === 1); }
  { const s = screen({ lang: "zh", lsBroken: true, reply: () => ({ ok: true, active: S.failNoSrv }) }); await settle();
    byCls(s.box(), "nb-x")[0].click();
    ok("localStorage 寫不進去:這次照記一次關閉,不炸", s.ev.some((e) => /^pbn_close/.test(e))); }
  { const s = screen({ lang: "zh" }); s.store[s.M.PBN_LS_KEY] = J({ old: NOW - 401 * 86400e3, bad: "x", keep: NOW - 86400e3 });
    ok("關閉紀錄 400 天後清掉;壞掉的值不算", !s.M.pbnDismissed("old") && !s.M.pbnDismissed("bad") && s.M.pbnDismissed("keep"));
    s.store[s.M.PBN_LS_KEY] = "{oops"; ok("紀錄整個壞掉:當沒關過", !s.M.pbnDismissed("keep")); }
  // 埋點值域
  { const P = T.EVENTS.pbn_shown;
    ok("pbn_shown／pbn_click／pbn_close:名字 ≤16 字、同一份值域、每個值 ≤16 字、每日一次、畫面送", ["pbn_shown", "pbn_click", "pbn_close"].every((e) => e.length <= 16 && J(T.EVENTS[e]) === J(P) && T.FROM_RENDERER.includes(e)
      && new RegExp('const DAILY = \\[[^\\]]*"' + e + '"').test(rd("telemetry.js"))) && J(Object.keys(P)) === J(["kind", "stage", "level", "action"]) && Object.values(P).every((l) => l.every((v) => v.length <= 16)));
    ok("值域對得上:九個 kind 的代號、stage(不在表上記 other)、level、action", J(zh.M.PBN_KINDS.map((k) => zh.M.PBN_GA_KIND[k])) === J(P.kind) && J(zh.M.PBN_GA_STAGE.concat(["other"])) === J(P.stage) && J(P.level) === J(["P1", "P2"]) && J(zh.M.PBN_ACTIONS) === J(P.action));
    const ga = Object.values(S).map((a) => V(zh, a).ga).concat([V(zh, base({ stage: "d99" })).ga]);
    ok("每個樣本送出去的四個值都在列舉內;沒看過的 stage 記 other", ga.every((g) => Object.keys(P).every((k) => P[k].includes(g[k]))) && ga[ga.length - 1].stage === "other", ga);
    ok("埋點不帶金額、時刻、指紋", !/amount|twd|until|ended|fp\b/.test((SRC.match(/trackEvent\([^)]*\)/g) || []).join("")) && (SRC.match(/trackEvent\("pbn_/g) || []).length === 3);
    ok("Agent 方案框的來源多一個 banner(plan_box.from)", T.EVENTS.plan_box.from.includes("banner") && /p3OpenAgent\(btn, null, "banner"\)/.test(SRC)); }

  /* ── 5. 接線 ── */
  ok("主行程:plan-banner 只收自家頁面(handle 守 fromOurPage),別的 frame 拿到 ok:false;force 只認 true", /handle\("plan-banner", \(_e, force\) => planBannerHost\(\)\.read\(force === true\), \{ ok: false \}\);/.test(mainSrc));
  ok("主行程:憑證用 blaveCreds、走 postJSON(20 秒逾時);畫面那一半碰不到 token 與 app_secret", /createPlanBanner\(\{ apiBase: API_BASE, post: \(u, b\) => postJSON\(u, b\), getCreds: blaveCreds \}\)/.test(mainSrc) && !/token|app_secret|appSecret/i.test(SRC));
  { const stale = (mainSrc.match(/planBannerStale\(\)/g) || []).length;
    ok("主行程:登入、登出、付款送出或回程(planV3 onMoney)、策略庫一步開通與綁卡即購買的回程,各叫畫面重讀一次(舊的 planStart 在 0.1.67 已刪)", stale === 6 && /planBannerStale\(\);                \/\/ 一步開通可能同時開了方案/.test(mainSrc)
      && /if \(_balance\) _balance\.reset\(\); planBannerStale\(\); \}   \/\/ 錢包、試用額度、方案都可能變了/.test(mainSrc) && /if \(_balance\) _balance\.reset\(\);   \/\/ 上一個帳號的餘額\n  planBannerStale\(\);/.test(mainSrc) && /if \(_balance\) _balance\.reset\(\);     \/\/ 餘額也是\n  planBannerStale\(\);/.test(mainSrc)
      && /onMoney: \(\) => \{ lastAcct = null; if \(_balance\) _balance\.reset\(\); planBannerStale\(\); \}/.test(mainSrc), stale);
    ok("…只送給自家頁面", /function planBannerStale\(\) \{\n  if \(_planBanner\) _planBanner\.reset\(\);\n  for \(const w of BrowserWindow\.getAllWindows\(\)\) if \(!w\.isDestroyed\(\) && isOurPageUrl\(w\.webContents\.getURL\(\)\)\) w\.webContents\.send\("plan-banner-stale"\);\n\}/.test(mainSrc)); }
  ok("preload:planBanner(force) 與 onPlanBannerStale", /planBanner: \(force\) => ipcRenderer\.invoke\("plan-banner", force === true\),/.test(preload) && /onPlanBannerStale: \(fn\) => ipcRenderer\.on\("plan-banner-stale", \(\) => fn\(\)\),/.test(preload));
  ok("不輪詢:畫面與主行程那兩個檔都沒有計時器", !/setInterval|setTimeout/.test(SRC) && !/setInterval|setTimeout/.test(rd("planbanner.js")));
  ok("時機:載入讀一次、回前景(window-active)、主行程說可能變了(force)", /^pbnRefresh\(false\);$/m.test(SRC) && /onWindowActive\(\(on\) => \{ if \(!on\) return; const force = PBN\.away === true; PBN\.away = false; pbnRefresh\(force\)/.test(SRC) && /onPlanBannerStale\(\(\) => pbnRefresh\(true\)\)/.test(SRC));
  ok("兩個視角共用:那一格在對話欄(.chat-body 裡、對話捲動區前面),不在中欄;畫不畫不看視角", /<div class="chat-body">[\s\S]*<div class="nb-stack" id="pbn-stack" hidden><\/div>\s*<div class="chat-scroll" id="chat-scroll">/.test(html)
    && !/ENV\b|envGated|data-env|TR\.env/.test(SRC) && !/data-env/.test(css));
  ok("index.html 載了 planbanner.css 與 planbanner.js(排在 planv3.js 後面);打包清單有主行程那一支", /<link rel="stylesheet" href="planbanner\.css">/.test(html) && /<script src="planv3\.js"><\/script>\n<script src="planbanner\.js"><\/script>/.test(html)
    && /"balance\.js", "planbanner\.js", "planv3\.js"/.test(rd("electron-builder.config.js")));
  ok("換語言、帳號狀態回來(付款框開了沒)、對話欄展開:各補一次重畫或曝光", /if \(typeof pbnPaint === "function"\) pbnPaint\(\);   \/\/ 對話欄頂的方案狀態橫幅/.test(appSrc) && /function p3AcctSync\(s\) \{\n  if \(typeof pbnPaint === "function"\) pbnPaint\(\);/.test(rd("renderer/planv3.js"))
    && /if \(key === "chat" && !off && typeof pbnSeen === "function"\) pbnSeen\(\);/.test(appSrc));
  // 落點、時區、用詞跟舊的方案提示對齊(設計師與 Wei 裁:重複的提示都留,只要這三件一致)
  ok("〔重新付款〕(資料卡、設定、策略庫、雲端視角共用 planRepay)與橫幅同一頁:帳戶 › 方案與付款的方案卡", /^const billWebUrl = \(tail\) => "https:\/\/blave\.org\/landing\/" \+ LANG \+ "\/setting\?tab=billing&from=desktop" \+ tail;$/m.test(appSrc)
    && /^function planRepay\(\) \{ trackFeature\("plan_repay"\); if \(typeof pbnAway === "function"\) pbnAway\(\); window\.blave\.openExternal\(billWebUrl\("#agent-plan"\)\); \}$/m.test(appSrc) && /window\.blave\.openExternal\(billWebUrl\(/.test(SRC));
  { const planDate = new Function("LANG", "tpeParts", "return " + cut(appSrc, /^function planDate\(iso, tpe\) \{[\s\S]*?\n\}/m, "planDate")), tp = new Function(cut(appSrc, /^const TPE_FMT = .*$/m, "TPE_FMT") + "\n" + cut(appSrc, /^function tpeParts\(ms\) \{.*$/m, "tpeParts") + "\nreturn tpeParts;")();
    const iso = "2026-12-07T17:00:00Z";   // 台北 12/08 01:00
    ok("終止主機那一天(planVars 的 gu:設定頁與中欄停機句)照台北時間取月日,同橫幅的數字", planDate("zh", tp)(iso, true) === "12 月 8 日" && planDate("en", tp)(iso, true) === "Dec 8"
      && /gu: pl\.grace_until \? planDate\(pl\.grace_until, true\) : ""/.test(appSrc), [planDate("zh", tp)(iso, true), planDate("en", tp)(iso, true)]); }
  { const p3Md = new Function("return " + cut(p3Src, /^function p3Md\(iso\) \{.*$/m, "p3Md"))(), p3Ymd = new Function("p3Md", "return " + cut(p3Src, /^function p3Ymd\(iso\) \{.*$/m, "p3Ymd"))(p3Md);
    const planDate = new Function("LANG", "tpeParts", "return " + cut(appSrc, /^function planDate\(iso, tpe\) \{[\s\S]*?\n\}/m, "planDate")), tp = new Function(cut(appSrc, /^const TPE_FMT = .*$/m, "TPE_FMT") + "\n" + cut(appSrc, /^function tpeParts\(ms\) \{.*$/m, "tpeParts") + "\nreturn tpeParts;")();
    const isos = ["2026-12-07T17:00:00Z", "2026-12-07T15:59:00Z", "2026-12-31T16:30:00Z", "2026-03-01T00:00:00Z"];
    ok("付款框的日期(planv3.js p3Md／p3Ymd)也照台北,跟 planDate 同一天(這台機器的時區是 " + Intl.DateTimeFormat().resolvedOptions().timeZone + ")", J(isos.map(p3Md)) === J(["12/08", "12/07", "01/01", "03/01"]) && p3Ymd(isos[2]) === "2027/01/01" && p3Md("x") === "" && p3Ymd("x") === ""
      && isos.every((i) => { const m = p3Md(i).split("/").map(Number); return planDate("zh", tp)(i, true) === m[0] + " 月 " + m[1] + " 日"; }) && !/getMonth|getDate\(|getFullYear/.test(cut(p3Src, /^function p3Md\(iso\) \{.*$/m, "p3Md") + cut(p3Src, /^function p3Ymd\(iso\) \{.*$/m, "p3Ymd")), isos.map(p3Md)); }
  { const po = (l) => { const o = {}; for (const m of rd("i18n/" + l + ".po").matchAll(/^msgid "([^"]+)"\nmsgstr "((?:[^"\\]|\\.)*)"$/gm)) o[m[1]] = m[2]; return o; }, Z = po("zh"), E = po("en");
    const K = ["pv.f.running.fail", "pv.f.running.trialCancel", "pv.f.running.await", "tr.cloud.stoppedEnded2NoNum", "pv.d.endedNoNum", "tr.cloud.stoppedPlan2", "tr.cloud.stoppedPlan2NoNum", "tr.cloud.stoppedEnded2", "pv.d.stopped.m", "pv.d.stopped.mNoNum", "pv.d.ended", "pv.f.running.cancel", "pv.f.running.trialCancelNoNum"];
    ok("方案制的停機與取消那十三句改講終止主機(zh 不寫刪除、en 不寫 deleted);名詞不動", K.every((k) => /終止/.test(Z[k]) && !/刪除/.test(Z[k]) && /terminated/.test(E[k]) && !/delet/.test(E[k])), K.filter((k) => !/終止/.test(Z[k]) || /delet/.test(E[k])));
    ok("舊制餘額那幾句不動(照舊寫刪除);「每天會重試一次」不動", ["pv.d.stopped", "tr.cloud.stoppedBody2", "tr.cloud.stoppedBody02"].every((k) => /刪除/.test(Z[k])) && /^每天會重試一次。/.test(Z["pv.d.stopped.m"])); }
  ok("P1 紅點落在標題首行中線(標題折行時不浮到中間)", /\.nb-title \{ display: flex; align-items: flex-start;/.test(css) && /\.nb-dot \{ [^}]*margin-top: 6px;/.test(css));
  ok("planVars 的 u(paid_until)、d(trial_free_until)也照台北:同一句的 {u} 與 {gu} 同一個時區", /d: left > 0 \? planDate\(pl\.trial_free_until, true\)/.test(appSrc) && /u: pl\.paid_until \? planDate\(pl\.paid_until, true\)/.test(appSrc) && !/planDate\([^,()]+\)/.test(appSrc.replace(/function planDate\(iso, tpe\)/, "")));
  ok("標題裡的數字不用等寬字、.mono 不拆行", /\.nb \.mono \{ white-space: nowrap; \}/.test(css) && /\.nb-title \.mono \{ font-family: inherit; \}/.test(css));
  ok("樣式只用 token:沒有寫死的色碼與毫秒;[hidden] 蓋得住 flex", !/#[0-9a-fA-F]{3,8}\b|\d+ms|rgba?\(/.test(css) && /\.nb-stack\[hidden\] \{ display: none; \}/.test(css) && /\.nb-crit \.nb-title \{ color: var\(--color-redText\); \}/.test(css));
  ok("字:.po 沒有寫死自家價格數字(金額都走 {p}／{s})", ["zh", "en"].every((l) => (rd("i18n/" + l + ".po").match(/^msgid "pbn\.[^"]+"\nmsgstr "[^"]*"$/gm) || []).every((m) => !/\b(888|1,?440|8,?880)\b/.test(m))));
  // 字與網頁同一句(參照面;cross-surface-parity)
  { const webDir = process.env.BLAVE_WEB_DIR || path.join(__dirname, "..", "..", "web"), poOf = (f) => { const out = {}; const re = /^msgid "([^"]+)"\nmsgstr "((?:[^"\\]|\\.)*)"$/gm; let m; const s = fs.readFileSync(f, "utf8"); while ((m = re.exec(s))) out[m[1]] = m[2]; return out; };
    const pairs = [...rd("i18n/zh.po").matchAll(/^# web (\w+)\nmsgid "(pbn\.[^"]+)"$/gm)].map((m) => [m[2], m[1]]);
    ok("每個 pbn.* 字串都標了對照的網頁 msgid(49 條),zh、en 都有", pairs.length === 49 && ["zh", "en"].every((l) => { const mine = poOf(path.join(SHELL, "i18n", l + ".po")); return pairs.every((p) => typeof mine[p[0]] === "string" && mine[p[0]]); }), pairs.length);
    const webPo = (l) => path.join(webDir, "app", "translations", l, "LC_MESSAGES", "messages.po");
    if (!fs.existsSync(webPo("zh")) || !("pbn_t_fail" in poOf(webPo("zh")))) console.log("SKIP  網頁字串比對(需要有方案狀態橫幅的 web 樹:../web 或 BLAVE_WEB_DIR)");
    else for (const l of ["zh", "en"]) { const mine = poOf(path.join(SHELL, "i18n", l + ".po")), web = poOf(webPo(l)), diff = pairs.filter((p) => mine[p[0]] !== web[p[1]]);
      ok(l + ":每一句與網頁 " + l + " 逐字相同", diff.length === 0, diff.map((p) => p[0])); } }
  // api 白名單(出貨順序 api 先;還沒上就紅)
  { const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy)) console.log("SKIP  api 白名單比對(需要 ../api 或 BLAVE_API_DIR)");
    else { const api = fs.readFileSync(apiPy, "utf8"), tup = (l) => "(" + l.map((v) => '"' + v + '"').join(", ") + (l.length === 1 ? "," : "") + ")", P = T.EVENTS.pbn_shown;
      ok("api desktop_telemetry:EVENTS 有 pbn_shown／pbn_click／pbn_close(prop = kind、同一份值、不是 once),EXTRA_PROPS 有 stage／level／action——api 還沒上就紅,出貨順序 api 先",
        ["pbn_shown", "pbn_click", "pbn_close"].every((e) => api.includes('"' + e + '": {"props": {"kind": ' + tup(P.kind) + '}, "once": False}') && api.includes('"' + e + '": {"stage": ' + tup(P.stage) + ', "level": ' + tup(P.level) + ', "action": ' + tup(P.action) + "}")));
      ok("api desktop_telemetry:plan_box 的 from 收 banner(tuple 裡任何位置;0.1.70 後面接了資料頁的 ud)", /"plan_box": \{"props": \{"from": \([^)]*"banner"[,)]/.test(api)); } }

  console.log(red ? "\n" + red + " 紅" : "\nALL PASS");
  process.exit(red ? 1 : 0);
})();
