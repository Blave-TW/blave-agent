// 頂列:每個狀態的切換器記號與頂列那一個詞(canon agent-workspace/desktop.md › 暫停的狀態詞)。
// 規則:綠點只在真的能下單時亮;綠點分不出來才寫四個詞之一;有字就沒有綠點;紅短劃在狀態解除前都留著。
// 整支 trade.js 與 sinopac.js 的判斷式真的跑,讀畫出來的節點。跑法:node tests/check_shell_topbar.js
const fs = require("fs"), path = require("path");
const { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const SP = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "sinopac.js"), "utf8");
const cutF = (s, n) => { const i = s.search(new RegExp("^function " + n + "\\(", "m")); if (i < 0) throw new Error("sinopac.js 沒有 " + n); const e = s.indexOf("\n", i), one = s.slice(i, e); return /\}\s*$/.test(one) ? one : s.slice(i, s.indexOf("\n}\n", i) + 2); };
const OWN = { credentials: true, pair: true, order: true, account: true }, RAW = { credentials: true, pair: true, order: false, account: false }, NOW = T0 / 1000;

// 真的 fubon.js 判斷式(同上面永豐那三支)
const FB = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "fubon.js"), "utf8"), fbConnOf = (r) => (r && r.fubon_connect) || null;
const fbReal = (w) => { w.run("(c) => { fbConn = c; }")(fbConnOf); ["fbWip", "fbLoginStopped", "fbRetryAt"].forEach((n) => w.run("(f) => { " + n + " = f; }")(new Function("spSec", "fbConn", "fbEntry", "fbWip", "fbLoginStopped", cutF(FB, n) + "; return " + n + ";")((c, k) => (c && c[k]) || {}, fbConnOf, (r) => ((r.account || {}).venues || {}).fubon || null, (r) => w.run("fbWip")(r), (r) => w.run("fbLoginStopped")(r)))); };

/* 一個視角的假環境:單帳戶(v = 交易所)或多帳戶(o.multi)。o.st 蓋在狀態上(hlLost、lastExit、cloud…)、o.pending 是在途的指令 */
function mk(env, v, rep, o) {
  o = o || {};
  const one = { trade_accounts: undefined, venues: { [v]: OWN }, account: { read_at: NOW, venues: { [v]: { ok: true, equity: 10 } } }, last_reconcile: { ts: NOW - 60 },
    config: { amounts: { a: 5 }, exchanges: { a: v } }, daemon: env === "cloud" ? undefined : { reconciler: { wanted: true, running: true } } };
  const w = world({ env, report: Object.assign(o.multi ? {} : one, rep || {}), a2: o.a2, a3: o.a3, fubon: o.fubon });
  w.run("(x) => { spSec = (c, k) => (c && c[k]) || {}; TR_BAGS.cloud.env = 'cloud'; TR_BAGS.local.env = 'local'; }")();
  ["spWip", "spLoginStopped", "spRetryAt"].forEach((n) => w.run("(f) => { " + n + " = f; }")(new Function("SINOPAC", "spSec", "spWip", "spLoginStopped", cutF(SP, n) + "; return " + n + ";")("sinopac", (c, k) => (c && c[k]) || {}, (r) => w.run("spWip")(r), (r) => w.run("spLoginStopped")(r))));
  fbReal(w); Object.assign(w.st, { running: true }, o.st || {}); w.st.cloud = env === 'cloud' ? Object.assign(w.st.cloud, o.cloud || {}) : null; if (o.kind) w.run("(k) => { envCloudKind = () => k; }")(o.kind); if (o.pending) w.S.pending = o.pending;
  return w;
}
const EMPTY = { alive: true, running: true, report: null, cloud: { code: "OFFLINE" } };
/* 畫一次:回 { mark, top, title, aria, desc }。mark = 切換器那一格裡的記號(run／bad／busy／null) */
function paint(w, env, o) {
  o = o || {}; if (o.scope) w.S.scope = o.scope; if (o.view) w.S.view = o.view;
  w.run("(e, x) => { TR_BAGS[e === 'cloud' ? 'local' : 'cloud'].st = x; }")(env, EMPTY);
  w.$("ta").closest = () => w.$("ta-box"); w.run("trPaintVerdict = () => {}"); w.run("trPaintHead")(); w.run("envPaintLocalDots = envPaintSide = () => {}; envIcon = () => document.createElement('svg')"); w.run("envPaint")();
  const b = w.$("env-" + env), m = b.kids.filter((k) => k.tagName === "I")[0], has = (c) => !!m && m.cls.has(c), d = w.$("tr-desc");
  return { mark: !m ? null : has("run-dot") ? "run" : has("bad") ? "bad" : has("busy") ? "busy" : m.className, top: w.$("tr-tb-txt").textContent, title: b.title, aria: b.getAttribute("aria-label"), desc: d.hidden ? "" : d.textContent, ink: d.all().some((k) => k.cls.has("ink") && k.textContent === d.textContent) };
}
const see = (env, v, rep, o) => paint(mk(env, v, rep, o), env, o);

// ── 四種「在跑、但一張單都送不出去」:綠點不能亮 ──
const RETRY_SP = { sinopac_connect: { worker: { status: "ok", ok_at: NOW - 9000 }, login_retry: { since: NOW - 300, retry_at: NOW + 300 } }, account: { read_at: NOW, venues: { sinopac: { ok: false, ever_ok: true, waiting: "login_retry", retry_at: NOW + 300 } } } };
const RETRY_PR = { president_connect: { worker: { status: "ok", ok_at: NOW - 9000 } }, account: { read_at: NOW, venues: { president: { ok: false, ever_ok: true, waiting: "login_retry", retry_at: NOW + 300 } } } };
for (const env of ["local", "cloud"]) {
  ok(env + " 對照:在下單 → 綠點", see(env, "binance").mark === "run", see(env, "binance"));
  { const x = see(env, "binance", { config: { amounts: { a: 0 }, exchanges: { a: "binance" } } }); ok(env + " 沒設金額 → 不亮綠點", x.mark !== "run", x); }
  { const x = see(env, "sinopac", RETRY_SP); ok(env + " 永豐重試登入中 → 不亮綠點", x.mark !== "run", x); }
  { const x = see(env, "president", RETRY_PR); ok(env + " 統一重試登入中 → 不亮綠點", x.mark !== "run", x); }
}
{ const x = see("local", "hyperliquid", null, { st: { hlLost: ["hyperliquid"] } }); ok("local 找不到 Hyperliquid 私鑰(讀帳照樣成功)→ 不亮綠點", x.mark !== "run", x); }


// ── 逐態:切換器記號、頂列字、說明裡那個詞(原本的詞)、標題下那句 ──
const J = JSON.stringify, H = (source, x) => ({ halt: { halted: true, source, at: NOW - 60, ...(x || {}) } }), OFF = (wanted) => ({ daemon: { reconciler: { wanted, running: false } }, reconciler: { alive: false, heartbeat_at: null } });
const BAD = { account: { read_at: NOW, venues: { binance: { ok: false, error: "bad key" } } } }, STOP = (gated) => ({ reconciler: { alive: false, heartbeat_at: NOW - 900, stopped: { reason: "machine_restart", at: NOW - 600, gated } } });
const LONG = (venue) => ({ reconciler: { alive: true, heartbeat_at: NOW, outage: { venue, since: NOW - 3600, long: true } } }), Z = { config: { amounts: { a: 0 }, exchanges: { a: "binance" } } };
const DIED = { reconciler: { alive: false, heartbeat_at: NOW - 900 } }, BACK = { daemon: { reconciler: { wanted: false, running: false } }, ...DIED }, HELD = { last_reconcile: { ts: NOW - 60, ledger: { BTCUSDT: { size: 1, side: "long" } } } };
const SP_AT = (status, stop) => ({ sinopac_connect: { worker: { status, at: NOW - 30, error: status === "failed" ? "WORKER_FAILED" : null }, ...(stop ? { login_stop: { reason: "x", at: NOW - 60 } } : {}) }, account: { read_at: NOW, venues: { sinopac: { ok: false, error: "x" } } } });
const CAP_AT = (status) => ({ capital_connect: { worker: { status, at: NOW - 30 } }, account: { read_at: NOW, venues: { capital: { ok: false, error: "x" } } } });
const CAP_OFF = (error) => ({ capital_local_connect: { worker: { status: "failed", error, ok_at: NOW - 9000, wanted: false, at: NOW - 60 } }, account: { read_at: NOW, venues: { capital: { ok: false, error: "x" } } } });
// Hyperliquid 用主地址讀帳:API 錢包壞了,帳戶照樣讀得到
const HL_W = (agent_check, x) => ({ agent_check, valid_until: T0 + 9e9, checked_at: NOW - 600, ...(x || {}) }), HL = (w) => ({ account: { read_at: NOW, venues: { hyperliquid: { ok: true, equity: 10, api_wallet: w } } } });
const MAY = "tr.cloud.mayTrade", UNREAD = "tm.stUnknown", FAIL = "cx.failShort", NOT = "tr.s.notTrading", ALL = ["local", "cloud"], LATER = [], L = ["local"], C = ["cloud"];
const CFG = (kind, x) => ({ ts: "2026-12-29T01:00:00", symbol: "*", exchange: "binance", kind, error: kind === "settings_unread" ? "新倉先不送，平倉與停損照常。Blave 讀不到下單設定，請 agent 修好就會恢復。" : "什麼單都先不送，平倉與停損也不送。Blave 讀不到下單設定，請 agent 修好就會恢復。", ...(x || {}) });
const CASES = [
  ["在下單", ALL, "binance", null, {}, "run", "", "tr.autoOn"],
  ["在下單(模擬)", ALL, "paper", null, {}, "run", "", "tr.autoOn"],
  ["自己按的暫停", ALL, "binance", H("web"), {}, null, "", "tr.halted"],
  ["agent 按的暫停", ALL, "binance", H("agent"), {}, "bad", "", "env.st.agentPaused"],
  ["自動暫停", ALL, "binance", H("reconciler"), {}, "bad", "", "env.st.autoPaused"],
  ["主機重開後停著", C, "binance", STOP(true), {}, "bad", "", "tr.halted"],
  ["自己按暫停、之後主機才重開:還是自己按的那種", C, "binance", { ...STOP(true), ...H("web") }, {}, null, "", "tr.halted"],
  ["自動暫停、之後主機才重開", C, "binance", { ...STOP(true), ...H("reconciler") }, {}, "bad", "", "tr.halted"],
  ["主機重開沒確認停住、之後自己按了暫停", C, "binance", { ...STOP(false), ...H("web") }, {}, null, "", "tr.halted"],
  ["暫停檔沒寫來源:不當成自己按的", ALL, "binance", H(null), {}, "bad", "", "env.st.autoPaused"],
  ["暫停檔來源是空字串", ALL, "binance", H(""), {}, "bad", "", "env.st.autoPaused"],
  ["Blave 重開、還沒按啟動、有金額", L, "binance", BACK, {}, "bad", "", "tr.halted"],
  ["自己按暫停、之後才重開 Blave:還是自己按的那種", L, "binance", { ...BACK, ...H("web") }, {}, null, "", "tr.halted"],
  ["自動暫停、之後才重開 Blave", L, "binance", { ...BACK, ...H("reconciler") }, {}, "bad", "", "env.st.autoPaused"],
  ["Blave 重開、還沒按啟動、沒金額但有部位", L, "binance", { ...BACK, ...Z, ...HELD }, {}, "bad", "", "tr.halted"],
  ["Blave 重開、還沒按啟動、兩樣都沒有", L, "binance", { ...BACK, ...Z }, {}, null, "", "tr.notStarted"],
  ["尚未啟動", L, "binance", OFF(false), {}, null, "", "tr.notStarted"],
  ["尚未啟動(雲端,從沒有心跳)", C, "binance", { reconciler: { alive: false, heartbeat_at: null } }, {}, null, "", "tr.notStarted"],
  ["雲端下單程式自己停了", C, "binance", DIED, {}, "bad", NOT, "tr.s.died"],
  ["雲端下單程式自己停了、沒金額但有部位", C, "binance", { ...DIED, ...Z, ...HELD }, {}, "bad", NOT, "tr.s.died"],
  ["雲端下單程式沒在跑、沒金額也沒部位", C, "binance", { ...DIED, ...Z }, {}, null, "", "tr.notStarted"],
  ["雲端沒啟動過、沒金額、有策略照自己的排程在跑", C, "binance", { ...DIED, ...Z, own_schedule: ["g"] }, {}, null, "", "tr.ownRun"],
  ["雲端沒啟動過、有金額、也有照排程的策略", C, "binance", { reconciler: { alive: false, heartbeat_at: null }, own_schedule: ["g"] }, {}, null, "", "tr.notStarted"],
  ["雲端下單程式自己停了又連接失敗", C, "binance", { ...DIED, ...BAD }, {}, "bad", NOT, "tr.s.died"],
  ["雲端統一剛開通、下單程式還沒起來", C, "president", { ...DIED, president_connect: { worker: { status: "ok", ok_at: NOW - 20 } }, account: { read_at: NOW - 90, venues: {} } }, {}, null, "", "tr.presBooting"],
  ["從沒啟動過又連接失敗", L, "binance", { ...OFF(false), ...BAD }, {}, null, FAIL, "tr.notStarted"],
  ["永豐在跑、開通中(還沒讀到帳)", ALL, "sinopac", SP_AT("running"), {}, null, "", "cap.pending"],
  ["永豐在跑、重新開通失敗", ALL, "sinopac", SP_AT("failed"), {}, null, FAIL, FAIL],
  ["永豐在跑、因為登入停了開通失敗", ALL, "sinopac", SP_AT("failed", true), {}, "bad", NOT, "sp.st.stopped"],
  ["永豐在跑、開通中但登入停著", ALL, "sinopac", SP_AT("running", true), {}, "bad", NOT, "sp.st.stopped"],
  ["永豐在跑、開通中但帳讀得到", ALL, "sinopac", { ...SP_AT("running"), account: { read_at: NOW, venues: { sinopac: { ok: true, equity: 10 } } } }, {}, "run", "", "tr.autoOn"],
  ["雲端群益在跑、開通失敗", C, "capital", CAP_AT("failed"), {}, null, FAIL, FAIL],
  ["這台電腦群益登入停了", L, "capital", CAP_OFF("LOGIN_FAILED:PASSWORD"), {}, "bad", NOT, "tr.s.presStopped"],
  ["這台電腦群益下單程式起不來(不是登入)", L, "capital", CAP_OFF("WORKER_FAILED"), {}, null, FAIL, FAIL],
  ["雲端群益在跑、開通中", C, "capital", CAP_AT("running"), {}, null, "", "cap.pending"],
  ["統一在跑、因為登入停了開通失敗", ALL, "president", { president_connect: { worker: { status: "failed", error: "LOGIN_FAILED:X" }, login_stop: { at: NOW - 60 } }, account: { read_at: NOW, venues: { president: { ok: false, error: "x" } } } }, {}, "bad", NOT, "tr.s.presStopped"],
  ["送單後等快照:照常亮", ALL, "sinopac", { sinopac_connect: { worker: { status: "ok", ok_at: NOW - 9000 } }, account: { read_at: NOW, venues: { sinopac: { ok: false, ever_ok: true, equity: 10, error: { stage: "get_positions", type: "SnapshotLag", msg: "" } } } } }, {}, "run", "", "tr.autoOn"],
  ["設定檔是空的(還沒設金額)", ALL, "binance", { config: {} }, {}, null, "", "tr.runningZ"],
  ["設定檔壞掉、每輪跳過", ALL, "binance", { config: null }, {}, "bad", NOT, NOT],
  ["設定檔壞掉、照上次讀到的平倉", ALL, "binance", { config: null, order_errors: [CFG("settings_unread")] }, {}, "bad", "", "tr.head.cfgCloses"],
  ["設定檔壞掉、照上次讀到的平倉,又連接失敗", ALL, "binance", { ...BAD, config: null, order_errors: [CFG("settings_unread")] }, {}, "bad", FAIL, "tr.head.cfgCloses"],
  ["設定檔壞掉、API 錢包又不能用:平倉也送不出去,照舊先講", ALL, "hyperliquid", { ...HL(HL_W("gone")), config: null, order_errors: [CFG("settings_unread", { exchange: "hyperliquid" })] }, {}, "bad", NOT, "tr.hl.lostTitle"],
  ["設定檔壞掉、什麼都不送", ALL, "binance", { config: null, order_errors: [CFG("settings_unread", { released: true }), CFG("settings_unread_all")] }, {}, "bad", NOT, NOT],
  ["設定檔壞掉、那一列是上一次的(已解除)", ALL, "binance", { config: null, order_errors: [CFG("settings_unread", { released: true })] }, {}, "bad", NOT, NOT],
  ["沒設金額", ALL, "binance", Z, {}, null, "", "tr.runningZZero"],
  ["開通中", L, "president", { venues: { president: { credentials: true, pair: true, order: true, account: true } }, president_connect: { worker: { status: "running", at: NOW - 30 }, step: "x" }, ...OFF(false) }, {}, null, "", "cap.pending"],
  ["暫停中", ALL, "binance", null, { pending: { want: "halted", at: T0, until: T0 + 9e4 } }, "busy", "", null],
  ["啟動中", ALL, "binance", H("web"), { pending: { want: "running", at: T0, until: T0 + 9e4 } }, "busy", "", null],
  ["重開沒確認停住", C, "binance", STOP(false), {}, "bad", MAY, MAY],
  ["重開沒確認停住、回報又過舊:危險詞不降級", C, "binance", STOP(false), { cloud: { stale: true } }, "bad", MAY, MAY],
  ["統一登入停了", ALL, "president", { president_connect: { worker: { status: "ok", ok_at: NOW - 9000 }, login_stop: { at: NOW - 60 } } }, {}, "bad", NOT, "tr.s.presStopped"],
  ["永豐登入停了", ALL, "sinopac", { sinopac_connect: { worker: { status: "ok", ok_at: NOW - 9000 }, login_stop: { at: NOW - 60 } } }, {}, "bad", NOT, "sp.st.stopped"],
  ["永豐重試登入", ALL, "sinopac", RETRY_SP, {}, null, NOT, "sp.st.retry"],
  ["統一重試登入", ALL, "president", RETRY_PR, {}, null, NOT, "sp.st.retry"],
  ["找不到 Hyperliquid 私鑰", L, "hyperliquid", null, { st: { hlLost: ["hyperliquid"] } }, "bad", NOT, "tr.hl.lostTitle"],
  ...["gone", "main_key", "foreign", "plain"].map((k) => ["Hyperliquid API 錢包不能用(" + k + ")", ALL, "hyperliquid", HL(HL_W(k)), {}, "bad", NOT, "tr.hl.lostTitle"]),
  ["Hyperliquid API 錢包過期", ALL, "hyperliquid", HL(HL_W("ok", { valid_until: T0 - 1000 })), {}, "bad", NOT, "tr.hl.lostTitle"],
  ["Hyperliquid API 錢包快到期:還能下單", ALL, "hyperliquid", HL(HL_W("ok", { valid_until: T0 + 864e5 })), {}, "run", "", "tr.autoOn"],
  ["Hyperliquid API 錢包這次沒查到", ALL, "hyperliquid", HL(HL_W("unknown")), {}, "run", "", "tr.autoOn"],
  ["Hyperliquid API 錢包還沒查過", ALL, "hyperliquid", null, {}, "run", "", "tr.autoOn"],
  ["Hyperliquid API 錢包過期、自己按了暫停", ALL, "hyperliquid", { ...HL(HL_W("gone")), ...H("web") }, {}, null, "", "tr.halted"],
  ["Hyperliquid API 錢包過期、沒設金額也沒部位", ALL, "hyperliquid", { ...HL(HL_W("gone")), config: { amounts: { a: 0 }, exchanges: { a: "hyperliquid" } } }, {}, null, "", "tr.runningZZero"],
  ["讀不到帳戶滿 30 分", ALL, "binance", LONG("binance"), {}, "bad", NOT, NOT],
  ["讀不到帳戶滿 30 分(模擬)", ALL, "paper", LONG("paper"), {}, null, NOT, NOT],
  ["下單停了", L, "binance", OFF(true), {}, "bad", NOT, "tr.s.died"],
  ["下單停了又連接失敗", L, "binance", { ...OFF(true), ...BAD }, {}, "bad", NOT, "tr.s.died"],
  ["下單機沒有在跑", L, "binance", null, { st: { running: false, alive: false, lastExit: { code: 3, at: T0 } } }, "bad", NOT, "tr.hostShort"],
  ["下單機重試中", L, "binance", null, { st: { running: false, alive: false, lastExit: { code: 1, at: T0 - 1000 } } }, null, NOT, "tr.hostShort"],
  ["雲端主機已停機", C, "binance", null, { kind: "stopped" }, "bad", NOT, "side.stopped"],
  ["連接失敗", ALL, "binance", BAD, {}, null, FAIL, FAIL],
  ["自己暫停又連接失敗", ALL, "binance", { ...H("web"), ...BAD }, {}, null, FAIL, "tr.halted"],
  ["自動暫停又連接失敗:紅短劃留著", ALL, "binance", { ...H("reconciler"), ...BAD }, {}, "bad", FAIL, "env.st.autoPaused"],
  ["雲端連不上", C, "binance", null, { st: { alive: false }, cloud: { transient: true, last_ok_at: T0 - 6e5 } }, null, UNREAD, UNREAD],
  ["雲端回報過舊(alive 還是真的)", C, "binance", null, { cloud: { stale: true } }, null, UNREAD, UNREAD],
  ["雲端連不上超過一小時", C, "binance", null, { st: { alive: false }, cloud: { transient: true, last_ok_at: T0 - 72e5 } }, null, UNREAD, UNREAD],
  ["自動暫停後連不上:紅短劃留著", C, "binance", H("reconciler"), { st: { alive: false }, cloud: { transient: true, last_ok_at: T0 - 6e5 } }, "bad", UNREAD, "env.st.autoPaused"],
  ["等開盤:照常亮", ALL, "president", { president_connect: { worker: { status: "ok", ok_at: NOW - 9000 } }, account: { read_at: NOW, venues: { president: { ok: false, ever_ok: true, waiting: "closed" } } } }, {}, "run", "", "tr.autoOn"],
  ["開通走完、第一次還沒讀到帳", C, "president", { president_connect: { worker: { status: "ok", ok_at: NOW - 60 } }, account: { read_at: NOW - 90, venues: { president: { ok: false } } } }, {}, null, "", "cx.connecting"],
  ["沒連交易所", ALL, "binance", { venues: {}, account: null }, {}, null, "", null],
];
for (const [name, envs, v, rep, o, mark, top, word] of CASES) for (const env of envs) {
  const x = see(env, v, rep, o);
  ok(env + " " + name + " → " + (mark || "沒有記號") + "｜" + (top || "不寫"), x.mark === mark && x.top === top && (word === null || x.aria.indexOf(J(word).slice(1, -1)) >= 0), x);
  ok(env + " " + name + ":有字就沒有綠點;說明裡不出現沒講清楚的「執行中」", !(x.top && x.mark === "run") && (x.mark === "run" || x.aria.indexOf("tr.autoOn") < 0), x);
}
{ const x = see("cloud", "binance", null, { pending: { want: "halted", at: T0, until: T0 + 9e4 } }), y = see("local", "binance", null, { pending: { want: "halted", at: T0, until: T0 + 9e4 } });
  ok("在途的說明:雲端「送出中」、這台電腦「暫停中…」", /env\.st\.sending/.test(x.aria) && /tr\.stopping/.test(y.aria), [x, y]); }

// ── 標題下那句 ──
// 下單設定讀不到、照上次讀到的平倉:切換器的說明跟標題下是同一句,後果用正文墨色、原因維持灰
{ const STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
  for (const env of ALL) for (const [lang, ink, why] of [["zh", "新倉先不送，平倉與停損照常", "讀不到下單設定"], ["en", "New entries are on hold, exits and stops still run", "Can't read your order settings"]]) {
    const w = mk(env, "binance", { config: null, order_errors: [CFG("settings_unread")] }); w.run("(f, l) => { t = f; LANG = l; }")((k, v) => String(STR[lang][k] === undefined ? k : STR[lang][k]).replace(/\{(\w+)\}/g, (m, n) => (v && v[n] != null ? v[n] : m)), lang);
    const x = paint(w, env), inks = w.$("tr-desc").all().filter((n) => n.cls.has("ink")).map((n) => n.textContent);
    ok(env + " " + lang + " 只平倉:標題下「" + ink + " · " + why + "」、墨色只到後果;切換器說明同一句", x.desc === ink + " · " + why && inks.join() === ink && x.aria.endsWith(" · " + x.desc) && x.title.indexOf(x.desc) >= 0 && x.top === "", [x, inks]); } }
for (const env of ALL) {
  const on = see(env, "binance"), user = see(env, "binance", H("web")), z = see(env, "binance", Z), auto = see(env, "binance", { halt: { halted: true, source: "reconciler", at: NOW - 60, holds_all: true } });
  ok(env + " 標題下:在下單不出字;自己暫停、自動暫停一定寫得到狀態詞;沒設金額整句", on.desc === "" && /tr\.halted|tr\.head\./.test(user.desc) && auto.desc !== "" && z.desc === "tr.runningZZero", [on, user, z, auto]);
  ok(env + " 上次對帳只在 title,不在 aria-label;頂列那句沒有虛線、不可聚焦", /tr\.head\.recTip/.test(on.title) && !/recTip/.test(on.aria) && !/recTip/.test(user.title), on);
  if (env === "cloud") { const x = see(env, "president", { president_connect: { worker: { status: "ok", ok_at: NOW - 60 } }, account: { read_at: NOW - 90, venues: { president: { ok: false } } } }); ok("標題下:第一次還沒讀到帳寫連接中,不寫執行中", x.desc === "cx.connecting", x); }
  const w = mk(env, "binance", Z); paint(w, env); const tx = w.$("tr-tb-txt"); ok(env + " 頂列字:沒有 tabindex、沒有 has-tip", tx.tabIndex === undefined && !tx.cls.has("has-tip"));
}

// 標題下那句要講得到同一件事:不能頂列寫沒有在下單、標題下空白或寫尚未啟動
for (const [n, env, v, rep, re] of [["雲端下單程式自己停了", "cloud", "binance", DIED, /^tr\.s\.died|^tr\.died/], ["永豐重新開通失敗", "cloud", "sinopac", SP_AT("failed"), /^cx\.failShort/], ["永豐開通中", "local", "sinopac", SP_AT("running"), /^cap\.pending/],
  ["雲端群益開通失敗", "cloud", "capital", CAP_AT("failed"), /^cx\.failShort/], ["永豐因為登入停了開通失敗", "local", "sinopac", SP_AT("failed", true), /^sp\.head\.stopped/], ["設定檔壞掉(雲端)", "cloud", "binance", { config: null }, /^tr\.head\.notTradingAll · tr\.head\.cfgRead$/], ["設定檔壞掉(這台電腦)", "local", "binance", { config: null }, /^tr\.head\.notTradingAll · tr\.head\.cfgRead$/],
  ["設定檔壞掉、照上次讀到的平倉(雲端)", "cloud", "binance", { config: null, order_errors: [CFG("settings_unread")] }, /^tr\.head\.cfgCloses$/], ["設定檔壞掉、照上次讀到的平倉(這台電腦)", "local", "binance", { config: null, order_errors: [CFG("settings_unread")] }, /^tr\.head\.cfgCloses$/],
  ["Hyperliquid API 錢包過期(雲端)", "cloud", "hyperliquid", HL(HL_W("gone")), /^tr\.hl\.haltGone$/], ["Hyperliquid 存的是主錢包私鑰(這台電腦)", "local", "hyperliquid", HL(HL_W("main_key")), /^tr\.hl\.haltMainKey$/], ["這台電腦群益登入停了", "local", "capital", CAP_OFF("LOGIN_FAILED:PASSWORD"), /^tr\.capStopped$/]]) {
  const x = see(env, v, rep); ok("標題下:" + n, re.test(x.desc), x); }

// ── 頁首〔繼續〕:台灣券商重新開通失敗才放;放了,設定那一列就不再放,狀態詞跟頁首同一個。永豐登入停了、開通走完的,這一列補一句原因,其他的不重講 ──
{ const T = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const PR = (w, stop) => ({ venues: { president: OWN }, president_connect: { worker: { status: "failed", at: NOW - 30, ...w }, ...(stop ? { login_stop: { at: NOW - 60 } } : {}) }, account: { read_at: NOW, venues: { president: { ok: false, error: "x" } } } });
  const SPOK = { sinopac_connect: { worker: { status: "ok", ok_at: NOW - 9000 }, login_stop: { at: NOW - 60 } } };
  const CAPC = (x, e) => ({ capital_connect: { probe: { state: "ok" }, worker: { status: "ok" }, ...x }, account: { read_at: NOW, venues: { capital: e || { ok: true, equity: 1 } } } });
  { // 頁首那句(designer capital-login-stopped §3.1、§8.1)與「連平倉停損也停」點名
    const say = (env, rep, halt) => { const w = mk(env, "capital", { ...rep, ...(halt ? H("web") : {}) }); const p = w.run("(r, s) => trStateParts(s, r)")(w.run("trReport")(), halt ? "halted" : "running"); return (p.head || p.lead || "") + "|" + (p.tail || p.why || "") + JSON.stringify(p); };
    const off = CAP_OFF("LOGIN_FAILED:PASSWORD"), stop = CAPC({ login_stop: { reason: "LOCKED", at: NOW - 60 } });
    ok("群益登入停了的頁首:這台電腦、雲端、停著各一句;主機沒回報、第一次開通中都不講停了",
      /tr\.capStopped"/.test(say("local", off)) && /tr\.capStoppedHalted"/.test(say("local", off, true)) && /tr\.capStoppedCloud"/.test(say("cloud", stop)) && /tr\.capStoppedCloud"/.test(say("cloud", stop, true))
      && [CAPC({}), CAPC({ login_stop: null }), CAPC({ login_stop: { reason: "PASSWORD", at: NOW }, worker: { status: "idle" }, probe: { state: "pw_wrong" } }, { ok: false, error: "x" })].every((x) => !/capStopped/.test(say("cloud", x)) && !/capStopped/.test(say("cloud", x, true))),
      [say("local", off), say("local", off, true), say("cloud", stop), say("cloud", stop, true)]); }
  for (const [n, env, v, rep, btn, st, rowGo] of [
    ["永豐登入停了、開通到一半", "local", "sinopac", SP_AT("failed", true), "cap.continue", "sp.st.stopped", 0], ["永豐登入停了、開通到一半(雲端)", "cloud", "sinopac", SP_AT("running", true), "cap.continue", "sp.st.stopped", 0],
    ["永豐只是最後一步失敗", "local", "sinopac", SP_AT("failed"), "cap.continue", FAIL, 0], ["永豐只是最後一步失敗(雲端)", "cloud", "sinopac", SP_AT("failed"), "cap.continue", FAIL, 0],
    ["永豐還在開通、沒失敗", "local", "sinopac", SP_AT("running"), null, "cap.pending", 1], ["永豐開通失敗、自己按了暫停", "local", "sinopac", { ...SP_AT("failed"), ...H("web") }, null, "cap.pending", 1], ["永豐登入停了、開通走完", "local", "sinopac", SPOK, "sp.relogin", "sp.st.stopped", 0],
    ["統一重新開通失敗", "local", "president", PR({ error: "LOGIN_FAILED:X" }), "cap.continue", FAIL, 0], ["統一登入停了、開通到一半", "local", "president", PR({ error: "LOGIN_FAILED:X" }, true), "cap.continue", "sp.st.stopped", 0],
    ["統一開通走完、下單程式起不來", "local", "president", PR({ error: "WORKER_FAILED", ok_at: NOW - 9000 }), "cap.continue", FAIL, 0], ["統一下單程式起不來、自己按了暫停", "local", "president", { ...PR({ error: "WORKER_FAILED", ok_at: NOW - 9000 }), ...H("web") }, null, FAIL, 1], ["統一開通走完、登入停了", "local", "president", PR({ error: "LOGIN_FAILED:X", ok_at: NOW - 9000 }), "tr.presRelogin", "tr.s.presStopped", 0],
    ["群益登入停了", "local", "capital", CAP_OFF("LOGIN_FAILED:PASSWORD"), "tr.presRelogin", "sp.st.stopped", 0], ["群益下單程式起不來", "local", "capital", CAP_OFF("WORKER_FAILED"), "cap.continue", FAIL, 0], ["群益登入停了、自己按了暫停", "local", "capital", { ...CAP_OFF("LOGIN_FAILED:PASSWORD"), ...H("web") }, "tr.presRelogin", "sp.st.stopped", 0],
    ["群益(雲端)登入停了:只有這台電腦放", "cloud", "capital", { capital_connect: { worker: { status: "failed" }, login_stop: { at: NOW - 60 } }, account: { read_at: NOW, venues: { capital: { ok: false, error: "x" } } } }, null, null, 1],
    // 雲端主機回報了 login_stop(CAPC):頁首講停了、這一列紅的,兩處都不放鈕(到網站);沒回報的照原本
    ["群益(雲端)登入停了、讀帳正常", "cloud", "capital", CAPC({ login_stop: { reason: "LOCKED", at: NOW - 60 } }), null, "sp.st.stopped", 0], ["群益(雲端)登入停了、重新確認失敗過", "cloud", "capital", CAPC({ login_stop: { reason: "LOCKED", at: NOW - 60 }, worker: { status: "failed" }, probe: { state: "pw_locked" } }, { ok: false, ever_ok: true, error: "x" }), null, "sp.st.stopped", 0],
    ["群益(雲端)沒停", "cloud", "capital", CAPC({ login_stop: null }), null, "cx.connected", 0], ["群益(雲端)主機沒回報這一欄", "cloud", "capital", CAPC({}), null, "cx.connected", 0],
    ["群益(雲端)沒停、讀帳失敗", "cloud", "capital", CAPC({ login_stop: null }, { ok: false, ever_ok: true, error: "x" }), null, FAIL, 0],
    ["統一(雲端):開通框在這裡打不開", "cloud", "president", PR({ error: "x" }), null, null, 0]]) {
    const w = mk(env, v, rep), opened = []; w.run("(f) => { presWip = f; }")((r) => w.run("trPresWip")(r, "president")); w.run("(f) => { cxModalOpen = f; }")((b, id) => opened.push(id)); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); paint(w, env);
    const b = w.ids["tr-pres-continue"], go = w.$("tr-go"); if (b) b.click();
    ok("頁首〔繼續〕:" + n + " → " + (btn || "不放"), btn ? !!b && b.textContent === btn && b.cls.has("btn-fill") && go.cls.has("btn-out") && !go.cls.has("btn-fill") && opened.join() === v : !b && go.cls.has("btn-fill"), [b && b.textContent, b && b.className, go.className, opened]);
    w.run("(f) => { trPaintSet = f; }")(w.run("(" + cutF(T, "trPaintSet") + ")")); w.run("trPaintSet")(); const li = w.$("tr-set").all().find((x) => x.cls.has("macct-row")), cs = li.all().find((x) => x.cls.has("macct-st"));
    if (/^群益\(雲端\)/.test(n)) ok("設定那一列:" + n + " → " + (/讀帳失敗$/.test(n) ? "有" : "沒有") + "〔重新測試〕", li.all().some((x) => x.id === "cx-retest") === /讀帳失敗$/.test(n));
    ok("設定那一列:" + n + " → " + (rowGo ? "鈕在這裡" : "不再放鈕") + (st ? "、" + st : ""), !!li.all().find((x) => ["pres-continue", "sp-continue", "cap-continue"].includes(x.id)) === !!rowGo && (!st || cs.textContent === st) && (rowGo || !btn || (li.all().filter((x) => x.tagName === "BUTTON").map((x) => x.id).join() === "tr-unbind" && (st === FAIL || w.$("tr-set").all().filter((x) => x.cls.has("plan-err")).length === (rep === SPOK ? 1 : 0)))), [cs.textContent, li.all().map((x) => x.id).filter(Boolean)]);
  } }

// ── API 錢包失效、找不到私鑰:設定那一列不能是綠點「已連接」;頁首那顆〔續期〕是實心,這一列照留自己的(單帳戶也一樣);停著的只有〔續期〕,沒有〔啟動下單〕 ──
{ const T = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  for (const env of ALL) for (const [n, rep, o, st, head] of [["錢包失效", HL(HL_W("gone")), {}, FAIL, "btn-fill"], ["錢包失效、自己按了暫停", { ...HL(HL_W("gone")), ...H("web") }, {}, FAIL, "btn-fill"], ["錢包失效、自動暫停", { ...HL(HL_W("gone")), ...H("reconciler", { reason: "[hl_agent_gone] x" }) }, {}, FAIL, "btn-fill"], ["錢包正常", HL(HL_W("ok")), {}, "cx.connected", null], ...(env === "local" ? [["找不到私鑰", null, { st: { hlLost: ["hyperliquid"] } }, FAIL, "btn-fill"]] : [])]) {
    const w = mk(env, "hyperliquid", rep, { cloud: { config_supports_hyperliquid: true }, ...o }); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); paint(w, env);
    const b = w.ids["tr-hl-go"], go = w.$("tr-go");
    w.run("(f) => { trPaintSet = f; }")(w.run("(" + cutF(T, "trPaintSet") + ")")); w.run("trPaintSet")(); const li = w.$("tr-set").all().find((x) => x.cls.has("macct-row")), cs = li.all().find((x) => x.cls.has("macct-st")), ids = li.all().map((x) => x.id).filter(Boolean);
    ok(env + " Hyperliquid " + n + ":設定那一列 " + st + (head ? "、頁首〔續期〕實心、這一列也有" : "、頁首不放"), cs.textContent === st && li.all().some((x) => x.cls.has("dot")) === (st !== FAIL) && !ids.includes("cx-retest") && ids.includes("hl-renew")
      && (head ? !!b && b.textContent.indexOf("cx.hl.renew") === 0 && b.cls.has(head) && go.cls.has("btn-out") && !go.cls.has("btn-fill") && go.hidden === !!(rep || {}).halt : !b), [cs.textContent, ids, b && b.className, go.className, go.hidden]); }
  // 頁首是外框〔續期〕(重開後停住、要先確認帳戶):這一列一樣留自己的
  for (const env of ALL) for (const [n, rep] of [["重開後停住", env === "cloud" ? { reconciler: { alive: false, heartbeat_at: NOW - 900, stopped: { reason: "machine_restart", at: NOW - 60 } } } : { reconciler: { alive: false, heartbeat_at: NOW - 900 }, daemon: { reconciler: { wanted: false, running: false } } }], ["要先確認帳戶", { ...H("web"), account_guard: { book_hold: { venue: "hyperliquid" } } }]]) {
    const w = mk(env, "hyperliquid", { ...HL(HL_W("gone")), ...rep }, { cloud: { config_supports_hyperliquid: true } }); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); paint(w, env); const b = w.ids["tr-hl-go"];
    w.run("(f) => { trPaintSet = f; }")(w.run("(" + cutF(T, "trPaintSet") + ")")); w.run("trPaintSet")(); const ids = w.$("tr-set").all().map((x) => x.id);
    ok(env + " Hyperliquid 錢包失效、" + n + ":頁首外框〔續期〕,設定那一列也有", !!b && b.cls.has("btn-out") && ids.includes("hl-renew"), [b && b.className, ids.filter(Boolean)]); } }

// ── 第一次接真實帳戶先暫停、放行之後(designer first-connect-pause-copy-2026-12-29):真的畫一次標題下那一行 ──
{ const FB = { halt: { halted: true, source: "web", reason: "first bind with self-ordering schedules (binance)", at: NOW - 60 }, reconciler: { alive: false, heartbeat_at: null } }, NONE = { config: { amounts: {} } }, d = (rep) => see("cloud", "binance", rep).desc, W = "tr.head.pausedAll · tr.head.bindWhy";
  const got = [d(FB), d({ ...FB, ...NONE }), d({ ...FB, ...Z }), d({ ...FB, ...NONE, workspace_version: "2026-11-30" })].map((x) => x.replace(/bindWhy /, "bindWhy"));
  ok("雲端第一次接帳戶先暫停:狀態句 · 為什麼,接按啟動下單／跟 agent 說／先更新主機;不出「還沒選策略」「要先設定金額」", J(got) === J([W + "tr.head.bindStart", W + "tr.head.bindAsk", W + "tr.head.bindAsk", W + "tr.head.bindUpd"]), got);
  const side = (rep) => { const w = mk("cloud", "binance", rep); paint(w, "cloud"); return [w.$("tr-noamt").hidden ? "" : w.$("tr-noamt").textContent, (w.$("tr-go") || { getAttribute() {} }).getAttribute("aria-describedby")]; };
  const own = { ...FB, halt: { ...FB.halt, reason: "" } }, s2 = [side({ ...FB, ...NONE }), side({ ...FB, ...Z })];
  ok("…鈕旁不並排缺的那一步(還沒選策略、金額都是 0),讀屏指到狀態句;別的暫停照出", s2.every((x) => x[0] === "" && x[1] === "tr-desc") && /^tr\.startOffNo/.test(side({ ...own, ...NONE })[0]), s2.concat([side({ ...own, ...NONE })]));
  const off = { reconciler: { alive: false, heartbeat_at: NOW - 900 } }, g2 = [["g"], null, []].map((own_schedule) => see("cloud", "binance", { ...off, ...Z, own_schedule })), base = see("cloud", "binance", { ...off, ...Z });
  ok("放行之後、沒金額:有照排程的策略 → 只寫 tr.ownRun;排程讀不到 → 空著,切換器也沒有「尚未啟動下單」;沒有 → 同以前", g2[0].desc === "tr.ownRun" && g2[1].desc === "" && !/tr\.notStarted/.test(g2[1].title + g2[1].aria + g2[0].title) && J(g2[2]) === J(base) && /tr\.notStarted/.test(base.title), g2.concat(base)); }
// …又全部連接失敗、下單程式在跑:只寫已暫停,不叫人按啟動下單;有一個讀得到就照舊
{ const FB = { halt: { halted: true, source: "web", reason: "first bind with self-ordering schedules (binance)", at: NOW - 60 }, reconciler: { alive: true, heartbeat_at: NOW } }, no = { ok: false, error: "bad key" }, yes = { ok: true, equity: 10 };
  const many = (a, b, config) => ({ ...FB, venues: { binance: OWN, okx__a2: OWN }, account: { read_at: NOW, venues: { binance: a, okx__a2: b } }, config: config || { amounts: { a: 5 }, exchanges: { a: "binance" }, allocations: { a: { binance: 5 } } },
    trade_accounts: [["binance", a], ["okx__a2", b]].map(([id, account]) => ({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account })) });
  const d = (rep) => see("cloud", "binance", rep).desc, got = [d(many(no, no)), d(many(no, no, { amounts: { a: 0 }, exchanges: { a: "binance" } })), d(many(no, yes))];
  ok("雲端第一次接帳戶先暫停、全部連接失敗:不講按啟動下單;有一個讀得到照講", !/bindStart|bindAsk|bindWhy/.test(got[0] + got[1]) && /tr\.head\.pausedAll/.test(got[0]) && /bindStart/.test(got[2]), got); }
// 選單列那一行跟頁首同一個判準(shell/traytext.js noAmounts = trNoAmounts):有沒有能下的金額,缺路由、多帳戶的 allocations 也看
{ const { cloudLine } = require("../shell/traytext.js"), off = { alive: false, heartbeat_at: null }, KEYS = { ...OWN }, OTHER = { okx: { credentials: false, pair: false, order: true, account: true } };
  const acc = (id, x) => ({ id, name: id, bound: true, halt: {}, alive: false, heartbeat_at: null, account: { ok: true }, ...(x || {}) }), many = (config, x) => ({ config, venues: { binance: KEYS, okx__a2: KEYS }, trade_accounts: [acc("binance"), acc("okx__a2", x)] });
  const cases = [["沒選策略", { config: { amounts: {} } }, true], ["金額是 0", Z, true], ["有金額", {}, false], ["讀不到設定", { config: null }, false],
    ["有金額、缺路由", { config: { amounts: { a: 5 }, exchanges: {} } }, true], ["有金額、路由是空的", { config: { amounts: { a: 5 }, exchanges: { a: "" } } }, true], ["路由指到沒有金鑰的那家", { venues: { binance: KEYS, ...OTHER }, config: { amounts: { a: 5 }, exchanges: { a: "okx" } } }, true],
    ["一支有路由、一支沒有", { config: { amounts: { a: 5, b: 0 }, exchanges: { a: "binance" } } }, true], ["路由大小寫、空白不同", { config: { amounts: { a: 5 }, exchanges: { a: " Binance" } } }, false], ["舊主機沒帶路由", { config: { amounts: { a: 5 } } }, false],
    ["多帳戶:金額只在加開的帳戶", many({ amounts: { a: 0 }, exchanges: {}, allocations: { a: { okx__a2: 5 } } }), false], ["多帳戶:沒有那一列,算原本那個帳戶", many({ amounts: { a: 5 }, exchanges: {}, allocations: {} }), false], ["多帳戶:格子都是 0", many({ amounts: { a: 5 }, exchanges: { a: "binance" }, allocations: { a: { binance: 0, okx__a2: 0 } } }), true],
    ["多帳戶:金額在已解除的帳戶", many({ amounts: { a: 0 }, exchanges: {}, allocations: { a: { okx__a2: 5 } } }, { bound: false }), true], ["多帳戶:金額在自己暫停的帳戶", many({ amounts: { a: 0 }, exchanges: {}, allocations: { a: { okx__a2: 5 } } }, H("web", { user: true })), false]];
  const bad = cases.map(([n, rep, none]) => { const w = mk("cloud", "binance", { reconciler: off, own_schedule: ["g"], ...rep }), say = (own) => { w.report.own_schedule = own; const l = cloudLine({ alive: true, report: w.report, cloud: { code: "OK", machine: { state: "running" } } }); return l && l.state; };
    return [n, none, w.run("trNoAmounts")(w.report), w.run("trOwnRun")(w.report), say(["g"]), say(null), say([])]; }).filter(([, none, z, own, a, b, c]) => J([z, own, a, b, c]) !== J(none ? [true, "run", "ownRun", null, "notStarted"] : [false, null, "notStarted", "notStarted", "notStarted"]));
  ok("雲端選單列跟頁首同一句:有照排程的策略、沒有能下的金額才寫(" + cases.length + " 種)", !bad.length, bad); }
// ── 單送不出去的那幾句:正文墨色(不靠字色以外的東西讀得到後果),而且一律折行 ──
for (const [n, env, v, rep, o] of [["永豐登入停了", "cloud", "sinopac", { sinopac_connect: { worker: { status: "ok", ok_at: NOW - 9000 }, login_stop: { at: NOW - 60 } } }], ["統一登入停了", "local", "president", { president_connect: { worker: { status: "ok", ok_at: NOW - 9000 }, login_stop: { at: NOW - 60 } } }], ["永豐開通到一半又停登入", "local", "sinopac", SP_AT("failed", true)],
  ["群益登入停了", "local", "capital", CAP_OFF("LOGIN_FAILED:PASSWORD")], ["API 錢包失效", "cloud", "hyperliquid", HL(HL_W("gone"))], ["找不到私鑰", "local", "hyperliquid", null, { st: { hlLost: ["hyperliquid"] } }], ["設定檔壞掉", "cloud", "binance", { config: null }], ["讀不到帳戶滿 30 分", "local", "binance", LONG("binance")]]) { const x = see(env, v, rep, o); ok("墨色:" + n, x.ink && x.desc !== "", x); }
ok("墨色只給送不出去的:重試登入中、連接失敗、自己暫停照舊", [see("local", "sinopac", RETRY_SP), see("cloud", "binance", BAD), see("cloud", "binance", H("web"))].every((x) => !x.ink && x.desc !== ""));
{ const R = path.join(__dirname, "..", "shell", "renderer"), html = fs.readFileSync(path.join(R, "index.html"), "utf8"), js = fs.readFileSync(path.join(R, "trade.js"), "utf8"), css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  ok("標題下那句常駐折行,沒有哪一態拿掉", /<div class="main-head-desc wrap" id="tr-desc"><\/div>/.test(html) && !/desc\.classList\.(toggle|remove)\("wrap"/.test(js) && !/\$\("tr-desc"\)\.className/.test(js));
  // 真的畫一次:帶著 .wrap 進去,每一態畫完都還在(沒設金額的各種停法、尚未啟動、下單中、送不出去)
  const Z = { config: { amounts: {} } }, off = { reconciler: { alive: false, stopped: { reason: "machine_restart", at: 1 } } }, lost = [["沒設金額、主機重開", { ...Z, ...off }], ["沒設金額、自動暫停", { ...Z, ...H("reconciler") }], ["沒連交易所、主機重開", { ...Z, ...off, venues: {} }], ["沒設金額、Blave 重開", { ...Z, reconciler: { alive: false, heartbeat_at: 100 }, daemon: { reconciler: { running: false, wanted: false } } }], ["沒設金額、在跑", Z], ["尚未啟動", { ...Z, reconciler: { alive: false, heartbeat_at: null }, daemon: { reconciler: { running: false, wanted: false } } }], ["在跑", null], ["設定檔壞掉", { config: null }]]
    .filter(([, rep]) => ALL.some((env) => { const w = mk(env, "binance", rep), d = w.$("tr-desc"); d.classList.add("wrap"); paint(w, env); return !d.cls.has("wrap"); })).map((x) => x[0]);
  ok("標題下那句畫完還是折行(行為):" + (lost.join("、") || "每一態"), !lost.length);
  ok("頁首的鈕:字不折行,一列放不下就上下疊", /\.main-head \.act > button \{ white-space: nowrap; \}/.test(css) && /\.main-head \.act \{[^}]*flex-wrap: wrap;/.test(css) && /\.act > button \{ flex: 1 1 0; min-width: max-content; \}/.test(css));
  ok("頂列放不下先收記號:字先佔位,記號折到看不見的第二列", /\.tb-say \{[^}]*height: 18px; overflow: hidden; display: flex; flex-flow: row-reverse wrap;/.test(css) && /\.tb-say \.mode \{ order: 1; \}/.test(css)); }

// ── 多帳戶、整台送不出單:指令通道通或斷都一樣。雲端的回報沒有 daemon 那一格 ──
for (const env of ALL) for (const up of [true, false]) {
  const M = (ids, x, rep) => { const w = mk(env, "", null, { multi: true }), r = w.report; r.trade_accounts = ids.map((id) => ({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: { ok: true }, ...((x || {})[id] || {}) }));
    r.venues = Object.fromEntries(ids.map((id) => [id, /__/.test(id) ? RAW : OWN])); r.account = { read_at: NOW, venues: Object.fromEntries(ids.map((id) => [id, { ok: true, equity: 10 }])) }; r.config = { amounts: { a: 5 }, exchanges: { a: ids[0] }, allocations: { a: Object.fromEntries(ids.map((id) => [id, 5])) } };
    r.command_listener = { alive: up }; if (env === "cloud") delete r.daemon; else r.daemon = { reconcilers: Object.fromEntries(ids.map((id) => [id, { wanted: true, running: true }])), restart_account: true }; Object.assign(r, rep || {}); return w; };
  const n = env + (up ? "" : "、指令通道斷線") + " 多帳戶,", B2 = ["binance", "okx__a2"], HA = ["hyperliquid", "hyperliquid__a2"], off = (source) => ({ halt: { halted: true, source, at: NOW - 60, ...(source === "web" ? { user: true } : {}) } });
  const wal = (w, list) => { for (const [id, k] of list) w.report.account.venues[id].api_wallet = HL_W(k); return w; }, P = (w) => paint(w, env);
  { const x = P(M(B2, { binance: off("reconciler"), okx__a2: off("reconciler") })); ok(n + "每個都自動暫停 → 紅短劃", x.mark === "bad" && x.top === "", x); }
  for (const s of ["reconciler", "agent", null]) { const x = P(M(B2, { binance: off("web"), okx__a2: off(s) })); ok(n + "都停著、其中一個是 " + s + " → 紅短劃", x.mark === "bad" && x.top === "", x); }
  { const x = P(M(B2, { binance: off("web"), okx__a2: off("web") })); ok(n + "都是自己按的 → 沒有記號", x.mark === null && x.top === "" && /tr\.halted/.test(x.aria), x); }
  { const x = P(M(B2)); ok(n + "對照:都在下單 → 綠點", x.mark === "run", x); }
  { const x = P(wal(M(HA), [["hyperliquid", "gone"], ["hyperliquid__a2", "main_key"]])); ok(n + "Hyperliquid 錢包全壞、機器還沒暫停 → 紅短劃", x.mark === "bad", x); }
  { const x = P(wal(M(HA), [["hyperliquid", "gone"], ["hyperliquid__a2", "ok"]])); ok(n + "只壞一個 → 綠點", x.mark === "run", x); }
  if (up) { const x = paint(wal(M(HA), [["hyperliquid", "ok"], ["hyperliquid__a2", "gone"]]), env, { scope: "hyperliquid__a2" }); ok(n + "看著錢包失效的那個帳戶:標題下那句是墨色", x.ink && x.desc.indexOf("macct.why.hlGone") >= 0, x); }
  { const x = P(wal(M(["hyperliquid", "okx__a2"], { okx__a2: off("web") }), [["hyperliquid", "gone"]])); ok(n + "錢包壞了一個、另一個自己停著 → 紅短劃", x.mark === "bad", x); }
  // 一個自動暫停、其餘連接失敗或沒設金額:照自動暫停
  { const x = P(M(B2, { binance: { account: { ok: false, error: "bad key" } }, okx__a2: off("reconciler") }, { account: { read_at: NOW, venues: { binance: { ok: false, error: "bad key" }, okx__a2: { ok: true, equity: 1 } } } })); ok(n + "一個自動暫停、另一個連接失敗 → 紅短劃、不寫字", x.mark === "bad" && x.top === "", x); }
  { const x = P(M(B2, { okx__a2: off("reconciler") }, { config: { amounts: { a: 5 }, exchanges: { a: "okx__a2" }, allocations: { a: { okx__a2: 5 } } } })); ok(n + "一個自動暫停、另一個沒設金額 → 紅短劃、不寫字", x.mark === "bad" && x.top === "", x); }
  { const x = P(M(B2, { okx__a2: off("web") }, { config: { amounts: { a: 5 }, exchanges: { a: "okx__a2" }, allocations: { a: { okx__a2: 5 } } } })); ok(n + "一個自己停著、另一個沒設金額 → 沒有記號", x.mark === null, x); }
  // 群益登入停了、上一次讀帳還是成功的那一小段
  if (env === "local") { const x = P(M(["capital", "okx__a2"], { okx__a2: off("web") }, { capital_local_connect: CAP_OFF("LOGIN_FAILED:PASSWORD").capital_local_connect })); ok(n + "只有群益在下單、登入停了、讀帳還是好的 → 紅短劃", x.mark === "bad", x);
    const w = M(["capital", "okx__a2"], {}, { capital_local_connect: CAP_OFF("LOGIN_FAILED:PASSWORD").capital_local_connect }), v = w.run("trAcctRowView")(w.S.st, w.run("trAcctList")(w.report)[0]);
    ok(n + "群益那一列:連接失敗、紅、列尾〔重新登入〕,還在跑所以頁首留〔暫停下單〕", v.word === "fail" && v.dot === "red" && (!up || (v.act === "relogin" && v.headAct === "pause")), v); }
  // 指令通道也斷了、下單程式死了:不能因為每個帳戶都停著就變成沒有記號
  if (!up) { const x = P(M(B2, { binance: off("web"), okx__a2: off("web") }, { reconciler: { alive: false, heartbeat_at: NOW - 9000 }, ...(env === "local" ? { daemon: { reconciler: { wanted: true, running: false }, reconcilers: { binance: { wanted: true, running: false }, okx__a2: { wanted: true, running: false } } } } : {}) })); ok(n + "都是自己按的、但下單程式死了 → 紅短劃", x.mark === "bad" && /tr\.s\.died/.test(x.aria), x); }
}
// 到期日過了就是過了,答案舊了也一樣;「已失效」「沒過期」的舊答案照舊當沒查到
for (const env of ALL) { const old = { checked_at: NOW - 90000 }, m = (w) => see(env, "hyperliquid", HL(w)).mark;
  ok(env + " API 錢包的答案超過一天:到期日過了 → 紅短劃;沒過、寫已失效的、時間在未來的 → 當沒查到", m(HL_W("ok", { ...old, valid_until: T0 - 1000 })) === "bad" && m(HL_W("ok", old)) === "run" && m(HL_W("gone", old)) === "run" && m(HL_W("gone", { checked_at: NOW + 60 })) === "run", [m(HL_W("ok", { ...old, valid_until: T0 - 1000 })), m(HL_W("ok", old)), m(HL_W("gone", old))]); }

// ── 紅短劃:看過也不消;另一邊也是;狀態解除才消 ──
{ const w = mk("cloud", "binance", H("reconciler")), M = () => { w.run("envPaint")(); const k = w.$("env-cloud").kids.filter((n) => n.tagName === "I")[0]; return k ? k.className : ""; };
  const a = paint(w, "cloud").mark, b = M(); w.run("() => { ENV.cur = 'local'; }")(); const c = M(); w.run("() => { ENV.cur = 'cloud'; }")(); const d = M(); w.report.halt = {}; const e = M();
  ok("紅短劃:看著、切走、切回來都在;解除了才換成綠點", a === "bad" && [b, c, d].every((x) => /bad/.test(x)) && /run-dot/.test(e), [a, b, c, d, e]); }

// ── 播報:狀態一變講一次,在跑與自己按的暫停也講;沒變不講;剛打開不講 ──
{ const w = mk("cloud", "binance", null), said = []; w.run("(f) => { srSay = f; }")((x) => said.push(x)); w.S.view = "po";
  const P = () => { w.run("envPaint")(); return said.splice(0); };
  w.$("ta").closest = () => w.$("ta-box"); w.run("envPaintLocalDots = envPaintSide = () => {}; envIcon = () => document.createElement('svg')"); w.run("(x) => { TR_BAGS.local.st = x; }")(EMPTY);
  const a = P(), b = P(); w.report.halt = H("web").halt; const c = P(), d = P(); w.report.halt = {}; const e = P();
  ok("播報:第一次讀到在跑不講、沒變不講;自己按的暫停講一次;恢復在跑講一次", !a.length && !b.length && c.length === 1 && /tr\.halted/.test(c[0]) && !d.length && e.length === 1 && /tr\.autoOn/.test(e[0]), [a, b, c, d, e]);
  w.S.view = "tr"; w.report.halt = H("web").halt; ok("自動下單頁開著:標題下那句會講,切換器不重複", !P().length); }

// ── 兩格各看各的:眼前是雲端時,這台電腦那一格照樣認得找不到私鑰 ──
{ const w = mk("cloud", "binance", null), lo = mk("local", "hyperliquid", null, { st: { hlLost: ["hyperliquid"] } }); w.run("(x) => { TR_BAGS.local.st = x; }")(lo.st);
  w.$("ta").closest = () => w.$("ta-box"); w.run("envPaintLocalDots = envPaintSide = () => {}; envIcon = () => document.createElement('svg')"); w.run("envPaint")();
  const m = (e) => w.$("env-" + e).kids.filter((n) => n.tagName === "I").map((n) => n.className).join();
  ok("看著雲端:這台電腦單帳戶找不到私鑰 → 紅短劃,雲端照樣綠點", m("local") === "dot bad" && /run-dot/.test(m("cloud")), [m("local"), m("cloud")]);
  const mu = mk("local", "", null, { multi: true, st: { hlLost: ["hyperliquid", "hyperliquid__a2"] } }), T = mu.report; T.trade_accounts = [["hyperliquid"], ["hyperliquid__a2"]].map(([id]) => ({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: { ok: true } }));
  T.venues = { hyperliquid: OWN, hyperliquid__a2: RAW }; T.account = { read_at: NOW, venues: { hyperliquid: { ok: true }, hyperliquid__a2: { ok: true } } }; T.config.allocations = { a: { hyperliquid: 5, hyperliquid__a2: 5 } }; T.daemon.reconcilers = { hyperliquid: { wanted: true, running: true }, hyperliquid__a2: { wanted: true, running: true } };
  w.run("(x) => { TR_BAGS.local.st = x; }")(mu.st); w.run("envPaint")(); ok("看著雲端:這台電腦兩個帳戶都找不到私鑰 → 紅短劃", m("local") === "dot bad", m("local"));
  mu.st.hlLost = ["hyperliquid__a2"]; w.run("envPaint")(); ok("…只有一個找不到、另一個照常下單 → 綠點", /run-dot/.test(m("local")), m("local")); }

// ── 多帳戶:綠點是整台的;選到的帳戶有自己的記號 ──
const NOKEY = { account: { ok: false, error: "bad key" } };
const trig = (env, o, sel, view) => { const w = mk(env, "", o.rep, { multi: true, ...o }), x = paint(w, env, { view: view || "tr", scope: view === "po" ? null : sel }); if (view === "po") { w.S.poAcct = sel; w.run("trPaintHead")(); x.top = w.$("tr-tb-txt").textContent; }
  const b = w.$("tr-acct-trig"), d = b.kids.filter((k) => k.cls && k.cls.has("acct-dot"))[0]; return { ...x, dot: !d ? null : d.cls.has("run") ? "run" : d.cls.has("hollow") ? "hollow" : "bad", first: b.kids[0].className, label: b.getAttribute("aria-label"), tip: b.title }; };
for (const env of ALL) {
  { const x = trig(env, {}, null); ok(env + " 全部帳戶、都在下單:綠點、不寫字、觸發器沒有記號", x.mark === "run" && x.top === "" && x.dot === null, x); }
  { const x = trig(env, { a2: NOKEY }, null); ok(env + " 全部帳戶、一個連接失敗:整台還在下單 → 綠點、不寫字、觸發器紅短劃", x.mark === "run" && x.top === "" && x.dot === "bad", x); }
  for (const [src, m] of [[null, "bad"], ["web", null]]) { const mine = { halt: { halted: true, source: "web", at: NOW - 60, user: true } }, w = mk(env, "", null, { multi: true, a2: { halt: { halted: true, source: src, at: null, reason: null, user: src === "web" } }, a3: mine });
    w.report.trade_accounts.filter((a) => a.id !== "okx__a2").forEach((a) => Object.assign(a, mine)); const x = paint(w, env); ok(env + (src ? " 每個帳戶都是自己按的暫停:切換器沒有記號" : " 每個帳戶都停著、其中一個讀不到是誰按的:切換器紅短劃"), x.mark === m && x.top === "", x); }
  for (const view of ["tr", "po"]) {
    const S = (o, sel) => trig(env, o, sel || "okx__a2", view), n = env + (view === "po" ? " 策略組合" : " 自動下單") + " 選了帳戶,";
    { const x = S({}); ok(n + "在下單:綠點在帳戶名最前面、不寫字、讀屏念帳戶表的詞、title 有上次對帳的位置", x.dot === "run" && x.top === "" && /acct-dot/.test(x.first) && /^macct\.ariaOne\{.*，macct\.st\.run$/.test(x.label), x); }
    { const x = S({ a2: { halt: { halted: true, source: "web", at: NOW - 60 } } }); ok(n + "自己暫停:空心圈、不寫字;切換器照樣是整台的綠點", x.dot === "hollow" && x.top === "" && x.mark === "run" && /tr\.halted$/.test(x.label), x); if (view === "tr") ok(n + "標題下寫得到已暫停", /tr\.halted|tr\.head/.test(x.desc), x); }
    { const x = S({ a2: { halt: { halted: true, source: "reconciler", at: NOW - 60 } } }); ok(n + "自動暫停:紅短劃、不寫字", x.dot === "bad" && x.top === "" && /macct\.st\.auto$/.test(x.label), x); }
    { const h = { halted: true, source: null, at: null, reason: null }, x = S({ a2: { halt: h } }), y = S({ a2: { halt: { ...h, user: true, user_paused: true } } });
      ok(n + "帳戶的暫停檔讀不到是誰按的:紅短劃、不寫字;有自己按的標記就是空心圈", x.dot === "bad" && x.top === "" && y.dot === "hollow" && y.top === "", [x, y]); }
    { const x = S({ a2: NOKEY }); ok(n + "連接失敗:紅短劃、連接失敗", x.dot === "bad" && x.top === FAIL, x); }
    for (const [src, dot] of [["web", "hollow"], ["reconciler", "bad"]]) { const x = S({ a2: { ...NOKEY, halt: { halted: true, source: src, at: NOW - 60 } } }); ok(n + (src === "web" ? "自己暫停" : "自動暫停") + "又連接失敗:記號不變、寫連接失敗", x.dot === dot && x.top === FAIL, x); }
    { const x = S({ a2: { ...NOKEY, alive: false, heartbeat_at: NOW - 900 }, rep: env === "local" ? { daemon: { reconcilers: { binance: { wanted: true, running: true }, okx__a2: { wanted: true, running: false }, okx__a3: { wanted: true, running: true } }, restart_account: true } } : { daemon: undefined } }); ok(n + "下單停了又連接失敗:紅短劃、沒有在下單", x.dot === "bad" && x.top === NOT, x); }
    { const x = S({ rep: { config: null } }); ok(n + "設定檔壞掉:整台都沒有在下單,切換器與帳戶都不放綠點", x.top === NOT && x.mark === "bad" && x.dot !== "run" && (view === "po" || /^tr\.head\.notTradingAll · tr\.head\.cfgRead$/.test(x.desc)), x); }
    { const E = (k, a) => CFG(k, { exchange: a.split("__")[0], account: a }), x = S({ rep: { config: null, order_errors: ["binance", "okx__a2", "okx__a3"].map((a) => E("settings_unread", a)) } }), y = S({ rep: { config: null, order_errors: [E("settings_unread", "binance"), E("settings_unread_all", "okx__a2")] } });
      ok(n + "設定檔壞掉、每個帳戶都照上次讀到的平倉:不亮綠點、不寫沒有在下單、標題下寫原句;有一個什麼都不送,整台照舊寫", x.top === "" && x.mark === "bad" && x.dot !== "run" && x.aria.indexOf("tr.head.cfgCloses") >= 0 && (view === "po" || x.desc === "tr.head.cfgCloses") && y.top === NOT && y.mark === "bad", [x, y]); }
    { const x = S({ a2: { outage: { long: true, since: NOW - 3600 } } }); ok(n + "讀不到滿 30 分:紅短劃、沒有在下單", x.dot === "bad" && x.top === NOT, x); }
    { const id = "hyperliquid__a2", hl = (w) => { const e = { ok: true, equity: 20, api_wallet: w }; return S({ rep: { trade_accounts: ["binance", id].map((k) => ({ id: k, name: k, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: { ok: true } })), venues: { binance: OWN, [id]: RAW }, account: { ok: true, read_at: NOW, venues: { binance: { ok: true, equity: 10 }, [id]: e } },
        config: { amounts: { a: 5 }, exchanges: { a: "binance" }, allocations: { a: { binance: 5, [id]: 5 } } }, daemon: env === "local" ? { reconcilers: { binance: { wanted: true, running: true }, [id]: { wanted: true, running: true } }, restart_account: true } : undefined } }, id); };
      for (const k of ["gone", "main_key", "foreign", "plain"]) { const x = hl(HL_W(k)); ok(n + "Hyperliquid API 錢包不能用(" + k + "):紅短劃、沒有在下單;另一個帳戶照常,切換器綠點", x.dot === "bad" && x.top === NOT && x.mark === "run" && (view === "po" || /^cx\.failShort · (macct\.why\.hl|tr\.hl\.)/.test(x.desc)), x); }
      const y = hl(HL_W("unknown")); ok(n + "Hyperliquid API 錢包這次沒查到:照常綠點", y.dot === "run" && y.top === "", y); }
    if (env === "local") { const x = S({ st: { hlLost: ["okx__a2"] } }); ok(n + "找不到私鑰:紅短劃、沒有在下單(列上叫連接失敗)", x.dot === "bad" && x.top === NOT, x); }
    if (env === "cloud") { const x = S({ st: { alive: false }, cloud: { transient: true, last_ok_at: T0 - 6e5 } }); ok(n + "連不上:讀不到狀態,切換器與帳戶都不放綠點", x.top === UNREAD && x.mark === null && x.dot === null, x); }
  }
  { const w = mk(env, "", null, { multi: true }), r = w.report; ["binance", "okx__a2", "okx__a3"].forEach((id) => { r.trade_accounts.find((a) => a.id === id).halt = { halted: true, source: "reconciler", at: NOW - 60 }; });
    const x = paint(w, env); ok(env + " 每個帳戶都自動暫停 → 紅短劃,不跟自己按的一樣", x.mark === "bad" && x.top === "", x);
    r.trade_accounts.forEach((a) => { a.halt.source = "web"; }); const y = paint(w, env); ok(env + " 每個帳戶都是自己按的暫停 → 沒有記號", y.mark === null && y.top === "", y);
    const back = env === "local" ? { reconciler: { alive: false, heartbeat_at: NOW - 900 }, daemon: { reconciler: { wanted: false, running: false }, reconcilers: { binance: { wanted: false, running: false }, okx__a2: { wanted: false, running: false }, okx__a3: { wanted: false, running: false } }, restart_account: true } } : { ...STOP(true), daemon: undefined };
    Object.assign(r, back); r.trade_accounts.forEach((a) => { a.alive = false; a.heartbeat_at = NOW - 900; }); if (env === "local") r.last_reconcile = { ts: NOW - 60 }; const z = paint(w, env); ok(env + " 每個帳戶都是自己按的暫停、之後才重開 → 還是沒有記號", z.mark === null && z.top === "" && /tr\.halted/.test(z.aria), z);
    r.trade_accounts[1].halt.source = "reconciler"; const q = paint(w, env); ok(env + " …其中一個是自動暫停 → 紅短劃", q.mark === "bad", q);
    r.trade_accounts[1].halt = {}; const u = paint(w, env); ok(env + " …其中一個沒有暫停、是被重開停下來的 → 紅短劃", u.mark === "bad", u); }
}
// 重試登入:一個帳戶在重試、別的照常 → 整台綠點;唯一在下單的帳戶在重試 → 不亮
for (const env of ALL) {
  const two = (other) => { const w = mk(env, "", { president_connect: { worker: { status: "ok", ok_at: NOW - 9000 } } }, { multi: true }), r = w.report, wait = { ok: false, ever_ok: true, waiting: "login_retry", retry_at: NOW + 300 };
    r.trade_accounts = [{ id: "president", name: "統一", bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: wait }, { id: "okx", name: "OKX", bound: true, halt: other, alive: true, heartbeat_at: NOW, account: { ok: true } }];
    r.venues = { president: OWN, okx: OWN }; r.account = { read_at: NOW, venues: { president: wait, okx: { ok: true, equity: 5 } } }; r.config = { amounts: { a: 5 }, exchanges: { a: "president" }, allocations: { a: { president: 5, okx: 5 } } };
    r.daemon = { reconcilers: { president: { wanted: true, running: true }, okx: { wanted: true, running: true } }, restart_account: true }; return w; };
  const a = paint(two({}), env), b = paint(two({ halted: true, source: "web", at: NOW - 60 }), env), w = two({}); w.S.scope = "president"; const c = paint(w, env);
  ok(env + " 統一在重試、OKX 照常 → 綠點;OKX 也停著 → 不亮", a.mark === "run" && b.mark !== "run", [a, b]);
  if (env === "cloud") { const first = (other) => { const w = two(other); w.report.president_connect.worker.ok_at = NOW - 60; const e = { ok: false }; w.report.trade_accounts[0].account = e; w.report.account.venues.president = e; return w; };
    const d = paint(first({ halted: true, source: "web", at: NOW - 60 }), env), f = paint(first({}), env), g = first({}); g.S.scope = "president"; const h = paint(g, env);
    ok(env + " 唯一沒暫停的帳戶還在連接中 → 不亮、說明寫連接中;別的帳戶在下單 → 綠點;選到它是空心圈、標題下寫連接中", d.mark === null && d.top === "" && /cx\.connecting/.test(d.aria) && f.mark === "run" && g.$("tr-acct-trig").kids[0].cls.has("hollow") && h.desc === "cx.connecting", [d, f, h]); }
  ok(env + " 選到在重試的統一:空心圈、沒有在下單", c.top === NOT && w.$("tr-acct-trig").kids[0].cls.has("hollow"), c);
}

// 這台電腦的群益登入停了、OKX 照常:整台綠點;選到群益是紅短劃、沒有在下單。起不來(不是登入)的只寫連接失敗
for (const [err, top] of [["LOGIN_FAILED:PASSWORD", NOT], ["WORKER_FAILED", FAIL]]) {
  const e = { ok: false, error: "x" }, w = mk("local", "", { capital_local_connect: CAP_OFF(err).capital_local_connect }, { multi: true }), r = w.report;
  r.trade_accounts = [{ id: "capital", name: "群益", bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: e }, { id: "okx", name: "OKX", bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: { ok: true } }];
  r.venues = { capital: OWN, okx: OWN }; r.account = { read_at: NOW, venues: { capital: e, okx: { ok: true, equity: 5 } } }; r.config = { amounts: { a: 5 }, exchanges: { a: "capital" }, allocations: { a: { capital: 5, okx: 5 } } };
  r.daemon = { reconcilers: { capital: { wanted: true, running: true }, okx: { wanted: true, running: true } }, restart_account: true }; w.S.scope = "capital"; const x = paint(w, "local");
  ok("local 多帳戶、群益 " + err + " → 帳戶紅短劃、" + top + ",整台照樣綠點", x.top === top && x.mark === "run" && !["run", "hollow"].some((c) => w.$("tr-acct-trig").kids[0].cls.has(c)), [x, w.$("tr-acct-trig").kids[0].className]);
}

// 等開盤的帳戶:跟切換器、單帳戶同一個記號(綠點);沒設金額的照舊空心圈,也不讓整台亮
for (const env of ALL) for (const amt of [5, 0]) {
  const w = mk(env, "", { president_connect: { worker: { status: "ok", ok_at: NOW - 9000 } } }, { multi: true }), r = w.report, e = { ok: false, ever_ok: true, waiting: "closed" };
  r.trade_accounts = [{ id: "president", name: "統一", bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: e }, { id: "okx", name: "OKX", bound: true, halt: { halted: true, source: "web", at: NOW - 60 }, alive: true, heartbeat_at: NOW, account: { ok: true } }];
  r.venues = { president: OWN, okx: OWN }; r.account = { read_at: NOW, venues: { president: e, okx: { ok: true, equity: 5 } } }; r.config = { amounts: { a: 5 }, exchanges: { a: "president" }, allocations: { a: { president: amt, okx: 5 } } };
  r.daemon = env === "local" ? { reconcilers: { president: { wanted: true, running: true }, okx: { wanted: true, running: true } }, restart_account: true } : undefined; r.last_reconcile = null; w.S.scope = "president";
  const x = paint(w, env), d = w.$("tr-acct-trig").kids[0];
  ok(env + (amt ? " 等開盤的帳戶:綠點、不寫字、整台綠點" : " 等開盤、沒設金額的帳戶:空心圈,整台也不亮"), x.top === "" && (amt ? d.cls.has("run") && x.mark === "run" : d.cls.has("hollow") && x.mark !== "run"), [x, d.className]);
}

// ── 多帳戶的台灣券商:登入停了、下單程式起不來,上一次讀到的帳還是好的。別的帳戶在下單就是綠點,只剩它就不能亮 ──
const TWM = (env, id, rep, other, o) => { const w = mk(env, "", rep, { multi: true, ...o }), r = w.report, e = { ok: true, equity: 10 };
  r.trade_accounts = [{ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: e }, { id: "okx", name: "OKX", bound: true, halt: other || {}, alive: true, heartbeat_at: NOW, account: { ok: true } }];
  r.venues = { [id]: OWN, okx: OWN }; r.account = { read_at: NOW, venues: { [id]: e, okx: { ok: true, equity: 5 } } }; r.config = { amounts: { a: 5 }, exchanges: { a: id }, allocations: { a: { [id]: 5, okx: 5 } } };
  r.daemon = env === "local" ? { reconcilers: { [id]: { wanted: true, running: true }, okx: { wanted: true, running: true } }, restart_account: true } : undefined; return w; };
const SELF = { halted: true, source: "web", at: NOW - 60, user: true }, okW = { status: "ok", ok_at: NOW - 9000 };
const FAILW = (id, error, x) => ({ [id === "capital" ? "capital_local_connect" : id + "_connect"]: { worker: { status: "failed", error, ok_at: NOW - 9000, at: NOW - 60, ...(x || {}) } } });
for (const [n, env, id, rep, bad] of [["永豐登入停了", "local", "sinopac", { sinopac_connect: { worker: okW, login_stop: { at: NOW - 60 } } }, "bad"], ["永豐登入停了", "cloud", "sinopac", { sinopac_connect: { worker: okW, login_stop: { at: NOW - 60 } } }, "bad"],
  ["統一登入停了", "local", "president", FAILW("president", "LOGIN_FAILED:PASSWORD"), "bad"], ["統一登入停了", "cloud", "president", { president_connect: { worker: okW, login_stop: { at: NOW - 60 } } }, "bad"], ["群益登入停了", "local", "capital", FAILW("capital", "LOGIN_FAILED:PASSWORD"), "bad"],
  ["統一下單程式起不來", "local", "president", FAILW("president", "WORKER_FAILED", { wanted: false }), null], ["群益下單程式起不來", "local", "capital", FAILW("capital", "SNAPSHOT_TIMEOUT", { wanted: false }), null], ["永豐下單程式起不來", "local", "sinopac", FAILW("sinopac", "WORKER_FAILED"), null]]) {
  const a = paint(TWM(env, id, rep), env), b = paint(TWM(env, id, rep, SELF), env);
  ok(env + " 多帳戶、" + n + "、讀到的帳還是好的:別的帳戶在下單 → 綠點、不寫字;只剩它 → 不亮" + (bad ? "、紅短劃" : ""), a.mark === "run" && a.top === "" && b.mark !== "run" && (!bad || b.mark === bad), [a, b]); }
for (const env of ALL) for (const other of [null, SELF]) { const outage = { venue: "sinopac", since: NOW - 3600, long: true }, w = TWM(env, "sinopac", { reconciler: { alive: true, heartbeat_at: NOW, outage } }, other); w.report.trade_accounts[0].outage = outage; const x = paint(w, env);
  ok(env + " 多帳戶、一個帳戶讀不到滿 30 分:別的帳戶" + (other ? "停著 → 紅短劃" : "在下單 → 綠點,不整台講沒有在下單"), other ? x.mark === "bad" : x.mark === "run" && x.top === "", x); }
// 模擬帳戶讀不到滿 30 分:沒有紅短劃(單帳戶本來就是);真錢的照給
for (const env of ALL) { const go = (id) => { const outage = { venue: id, since: NOW - 3600, long: true }, w = TWM(env, id, { reconciler: { alive: true, heartbeat_at: NOW, outage } }, SELF); w.report.trade_accounts[0].outage = outage; return paint(w, env).mark; }, got = [go("paper"), go("binance")]; ok(env + " 多帳戶、別的停著、一個讀不到滿 30 分:模擬帳戶沒有紅短劃、真錢有", J(got) === J([null, "bad"]), got); }
// 雲端一時讀不到新狀態(不是帳戶層)、一家登入停了或讀不到、別的帳戶在下單:標題下不拿一家的事講整台
for (const [n, id, rep] of [["永豐登入停了", "sinopac", { sinopac_connect: { worker: okW, login_stop: { at: NOW - 60 } } }], ["統一登入停了", "president", { president_connect: { worker: okW, login_stop: { at: NOW - 60 } } }], ["讀不到滿 30 分", "binance", { reconciler: { alive: true, heartbeat_at: NOW, outage: { venue: "binance", since: NOW - 3600, long: true } } }]]) {
  const w = TWM("cloud", id, rep); w.S.st = Object.assign({}, w.S.st, { alive: false, cloud: { transient: true, last_ok_at: T0 - 6e4 } }); const x = paint(w, "cloud"); ok("cloud 一時讀不到、多帳戶、" + n + ":標題下不講整台沒有在下單", !/presStopped|sp\.st\.stopped|sp\.head|notTrading|tr\.readFail/.test(x.desc), x); }
// 單帳戶:下單程式起不來、上一次讀到的帳還是好的 → 跟下一次讀不到時同一個樣子(連接失敗、這台電腦放〔繼續〕)
for (const id of ["president", "capital", "sinopac", "fubon"]) for (const error of ["WORKER_FAILED", "SNAPSHOT_TIMEOUT"]) {
  const one = (x, at) => { const w = mk("local", id, { ...FAILW(id, error, x), account: { read_at: at, venues: { [id]: { ok: true, equity: 10 } } } }); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); const p = paint(w, "local"), c = w.ids["tr-pres-continue"]; return [p.mark, p.top, p.desc, c ? c.textContent : null].join(); };
  const want = [null, FAIL, FAIL, "cap.continue"].join();
  ok("local " + id + " 下單程式起不來(" + error + ")、上一次讀到的帳還是好的 → 不亮綠點、連接失敗、〔繼續〕", one({ wanted: false }, NOW) === want && one({}, NOW) === want, [one({ wanted: false }, NOW), one({}, NOW)]);
  ok("local " + id + " …失敗之後很久又讀到帳(下單程式自己連上了)→ 照常", one({ at: NOW - 900 }, NOW).split(",")[0] === "run", one({ at: NOW - 900 }, NOW)); }

// ── 看著一個帳戶的右上角;指令通道斷線時句子與鈕照平常,送不出去的停用 ──
const headOf = (env, o) => { const w = mk(env, "", o.rep, { multi: true, a2: o.a2, a3: o.a3, st: o.st }), r = w.report; r.command_listener = { alive: o.up !== false }; if (env === "cloud") delete r.daemon; if (o.others) r.trade_accounts.filter((a) => a.id !== "okx__a2").forEach((a) => Object.assign(a, o.others));
  if (o.a2 && o.a2.account) r.account.venues.okx__a2 = o.a2.account; Object.assign(r.account, { read_at: NOW }); if (o.pend) w.S.pendBy = { okx__a2: o.pend }; if (o.retest) w.S.cx = { ...(w.S.cx || {}), retest: true };
  w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go", type: "button" })); w.$("tr-go").addEventListener("click", () => w.run("trGoClick")(w.$("tr-go")));
  const x = paint(w, env, { scope: o.all ? null : "okx__a2" }), hit = []; w.run("(f) => { trAcctPause = (b, a) => f('pause:' + a.id); trAcctStart = (b, a) => f('start:' + a.id); trAcctKeyOpen = (b, a) => f('rekey:' + a.id); cxRetest = () => f('retest'); cxModalOpen = (b, v) => f('cx:' + v); trAskStop = () => f('stopAll'); trAskStart = () => f('startAll'); }")((k) => hit.push(k));
  const bs = w.$("tr-act").kids.filter((k) => k.tagName === "BUTTON"), txt = bs.map((b) => b.textContent + (b.cls.has("btn-fill") ? "*" : "") + (b.disabled || b.attrs["aria-disabled"] === "true" ? "(停)" : ""));
  bs.forEach((b) => { if (!b.disabled) b.click(); }); return Object.defineProperty({ desc: x.desc, btns: txt.join(" "), hit: hit.join(" "), title: (bs[bs.length - 1] || {}).title || "", mark: x.mark }, "w", { value: w }); };
const NK = { account: { ok: false, error: "bad key" } };
for (const env of ALL) {
  { const x = headOf(env, { a2: NK }); ok(env + " 看著連接失敗、沒停著的帳戶:〔換金鑰〕實心在左、〔暫停下單〕外框在右,兩顆都按得下去", x.btns === "cx.changeKey* tr.stopKeep" && x.hit === "rekey:okx__a2 pause:okx__a2", x); }
  { const x = headOf(env, { a2: { ...NK, halt: SELF } }); ok(env + " …已經停著 → 只有出口", x.btns === "cx.changeKey*" && x.hit === "rekey:okx__a2", x); }
  { const x = headOf(env, { a2: { ...NK, bound: false } }); ok(env + " …金鑰已解除、沒有東西可停 → 只有出口", x.btns === "cx.changeKey*", x); }
  { const x = headOf(env, { a2: NK, pend: { want: "halted", cmd: "halt", until: T0 + 6e4 } }); ok(env + " …暫停正在送:右邊那顆停用,出口照樣按得下去", x.btns === "cx.changeKey* tr.stopping(停)" && x.hit === "rekey:okx__a2", x); }
  { const x = headOf(env, {}); ok(env + " 對照:在下單的帳戶只有〔暫停下單〕", x.btns === "tr.stopKeep" && x.hit === "pause:okx__a2", x); }
  { const w = headOf(env, { a2: NK }).w; w.S.alertText = "x"; w.S.alertSrc = "cmd"; w.S.alertWant = "halted"; w.S.alertPress = { cmd: "halt" }; const a = w.run("trHeadAlert")(w.S), b = w.run("trWholeSay")(w.S, "okx__a2", false); ok(env + " 整台暫停沒成:看著連接失敗的帳戶,頁首那顆〔暫停下單〕旁要講得到;列尾是出口,列上不講", !!a && !b, [a, b]); }
  // 永豐:登入停了給〔重新登入〕＋〔暫停下單〕;停著(登入停了排在暫停前面)只有出口;開通沒走完、有金額也留〔暫停下單〕(其他情形在下面那一段)
  { const go = (rep, halt) => { const w = TWM(env, "sinopac", rep); w.report.trade_accounts[0].halt = halt || {}; w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); paint(w, env, { scope: "sinopac" }); return w.$("tr-act").kids.filter((k) => k.tagName === "BUTTON").map((b) => b.textContent + (b.cls.has("btn-fill") ? "*" : "")).join(" "); }, stop = { sinopac_connect: { worker: okW, login_stop: { at: NOW - 60 } } };
    const got = [go(stop), go(stop, SELF), go({ sinopac_connect: { worker: { status: "running", at: NOW - 30 } } })]; ok(env + " 看著永豐:登入停了 → 〔重新登入〕＋〔暫停下單〕;停著 → 只有〔重新登入〕;開通沒走完、有金額 → 〔繼續〕＋〔暫停下單〕", J(got) === J(["tr.presRelogin* tr.stopKeep", "tr.presRelogin*", "cap.continue* tr.stopKeep"]), got); }
  // Hyperliquid 錢包壞了:出口只有一顆〔續期〕,停著的也是
  { const id = "hyperliquid__a2", go = (halt, up) => { const e = { ok: true, equity: 20, api_wallet: HL_W("gone") }, w = mk(env, "", { trade_accounts: ["binance", id].map((k) => ({ id: k, name: k, bound: true, halt: k === id && halt ? halt : {}, alive: true, heartbeat_at: NOW, account: { ok: true } })), venues: { binance: OWN, [id]: RAW }, account: { ok: true, read_at: NOW, venues: { binance: { ok: true, equity: 10 }, [id]: e } },
      config: { amounts: { a: 5 }, exchanges: { a: "binance" }, allocations: { a: { binance: 5, [id]: 5 } } }, command_listener: { alive: up }, daemon: env === "local" ? { reconcilers: { binance: { wanted: true, running: true }, [id]: { wanted: true, running: true } }, restart_account: true } : undefined }, { multi: true, cloud: { config_supports_hyperliquid: true } });
      const hit = []; w.run("(f) => { cxHlOpen = (b, a) => f(a.id); trAcctPause = () => f('pause'); }")((k) => hit.push(k)); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); w.$("tr-go").addEventListener("click", () => w.run("trGoClick")(w.$("tr-go"))); paint(w, env, { scope: id });
      const bs = w.$("tr-act").kids.filter((k) => k.tagName === "BUTTON"); bs.forEach((b) => { if (!b.disabled) b.click(); }); return bs.map((b) => b.textContent.replace(/\{.*/, "") + (b.cls.has("btn-fill") ? "*" : "")).join(" ") + "|" + hit.join(); };
    const got = [go(null, true), go(SELF, true), go(null, false)]; ok(env + " 看著 Hyperliquid 錢包失效的帳戶:〔續期〕只有一顆、實心在左,〔暫停下單〕在右;停著的只有〔續期〕;通道斷線時〔續期〕照按", got[0] === "cx.hl.renew* tr.stopKeep|" + id + ",pause" && got[1] === "cx.hl.renew*|" + id && got[2] === "cx.hl.renew* tr.stopKeep|" + id + (env === "cloud" ? ",pause" : ""), got); }
  // 通道斷線:每一種帳戶狀態,標題下跟通道正常時同一句,鈕也同一組
  const auto = { halted: true, source: "reconciler", at: NOW - 60, holds_all: true }, off = env === "cloud" ? "" : "(停)", why = env === "cloud" ? "tr.cloud.cmdUnavailable" : "tr.cmdUnavailable";
  for (const [n, a2] of [["在下單", {}], ["自己停著", { halt: SELF }], ["自動暫停(停損也不執行)", { halt: auto }], ["連接失敗", NK], ["連接失敗又停著", { ...NK, halt: SELF }]]) {
    const up = headOf(env, { a2 }), dn = headOf(env, { a2, up: false }), want = up.btns.replace(/tr\.stopKeep/, "tr.stopKeep" + off).replace(/tr\.start\*/, "tr.start*(停)");
    ok(env + " 指令通道斷線、看著" + n + "的帳戶:句子一樣,〔啟動下單〕停用、〔暫停下單〕" + (off ? "停用" : "留著能按") + ",出口照按", dn.desc === up.desc && dn.btns === want && !/start:/.test(dn.hit) && (env === "cloud" || !/pause:/.test(dn.hit)) && (dn.btns.indexOf("(停)") < 0 || dn.title === why), [up, dn].map((x) => [x.desc, x.btns, x.hit, x.title])); }
  { const all = (h) => headOf(env, { a2: { halt: h }, others: { halt: h }, up: false, all: true }), a = all(auto), b = all(SELF);
    ok(env + " 指令通道斷線、全部帳戶都停著:只寫「已暫停」,不接後果;〔啟動下單〕停用", [a, b].every((x) => x.desc === "tr.halted" && x.btns === "tr.start*(停)" && x.hit === "" && x.title === why), [a, b].map((x) => [x.desc, x.btns, x.hit, x.title])); }
  { const x = headOf(env, { a2: { halt: auto }, up: false, all: true }); ok(env + " 指令通道斷線、全部帳戶有一個沒停:不寫,〔暫停下單〕" + (off ? "停用" : "留著能按"), x.desc === "" && x.btns.replace("*", "") === "tr.stop" + off && x.hit === (off ? "" : "stopAll"), [x.desc, x.btns, x.hit]); }
  { const x = headOf(env, { a2: { halt: auto }, others: { halt: auto }, all: true }); ok(env + " 對照:通道通著、全部帳戶 → 標題下與右上角都空(在帳戶表)", x.desc === "" && x.btns === "", [x.desc, x.btns]); }
  // 其他都停了,只剩一個:從沒起來過、剛新增停著、解除連接(回報還寫在跑)的不算,整台停了,右上角要有〔啟動下單〕——通知就是叫人按這顆。
  // 沒有監督者那一格(雲端)看回報;這台電腦那格寫在跑就是在跑
  { const GONE = { alive: false, heartbeat_at: NOW - 5000 }, NEVER = { alive: false, heartbeat_at: null, starting: false, halt: {} }, HOLD = { account_guard: { book_hold: { venue: "okx" } } };
    const go = (a2, up, cells) => headOf(env, { rep: { reconciler: GONE, ...(cells ? { daemon: { reconcilers: cells } } : {}) }, a2, others: { ...GONE, halt: {} }, all: true, up }).btns, cell = (on, w) => ({ binance: { running: false, wanted: true }, okx__a2: { running: on, wanted: w !== false } });
    if (env === "cloud") {
      const both = (a2) => [go(a2, true), go(a2, false)], T = [["從沒起來過", NEVER], ["剛新增停著", { ...NEVER, halt: { halted: true, source: "account_added", user: false } }], ["解除連接、回報還寫在跑", { bound: false }], ["也停了", GONE]].map(([n, a]) => [n, ...both(a)]);
      ok("cloud 其他都停了,剩下的" + T.map((x) => x[0]).join("、") + ":〔啟動下單〕,斷線時同一顆、停用", T.every((x) => x[1] === "tr.start*" && x[2] === "tr.start*(停)"), T);
      const U = [["還在跑", {}], ["在等它起來", { ...NEVER, starting: true }], ["舊回報沒帶 alive", { alive: undefined, heartbeat_at: undefined }], ["自己停著但程式活著", { halt: SELF }], ["在問帳本", HOLD]].map(([n, a]) => [n, ...both(a)]);
      ok("cloud 剩下的還在跑或在等它起來:右上角空(在帳戶表);斷線時有一個沒停才給〔暫停下單〕,停著、在問帳本的照平常那顆、停用", U.every((x) => x[1] === "") && U.slice(0, 3).every((x) => x[2].replace("*", "") === "tr.stop") && U.slice(3).every((x) => x[2] === "tr.start*(停)"), U); }
    else { const L = [go(NEVER, true, cell(false)), go({}, true, cell(false)), go({ bound: false }, true, cell(true)), go(NEVER, true, cell(true))];
      ok("local 有監督者那一格的照那一格:都沒在跑 →〔啟動下單〕;那支在跑 → 右上角空", J(L) === J(["tr.start*", "tr.start*", "", ""]), L); } }
  // 主機的回報斷了(舊回報,或這台電腦連不上雲端)、原本那個帳戶停了:帳戶表沒有鈕,別的帳戶還在下單就要按得到〔暫停下單〕
  if (env === "cloud") { const GONE = { alive: false, heartbeat_at: NOW - 5000 }, H1 = 3600e3;
    const go = (a2, how, ago, up, scope) => { const w = mk(env, "", { reconciler: GONE, command_listener: { alive: up !== false } }, { multi: true, a2, st: { alive: false }, cloud: how === "old" ? { stale: true, reported_at: NOW - ago / 1000 } : { transient: "OFFLINE", stale: true, last_ok_at: T0 - ago } }), r = w.report;
      delete r.daemon; if (how === "old") r.reported_at = NOW - ago / 1000; r.trade_accounts.filter((a) => a.id !== "okx__a2").forEach((a) => Object.assign(a, GONE, { halt: {} }));
      w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go", type: "button" })); w.$("tr-go").addEventListener("click", () => w.run("trGoClick")(w.$("tr-go")));
      const x = paint(w, env, { scope: scope || null }), hit = []; w.run("(f) => { trAskStop = () => f('stopAll'); trAskStart = () => f('startAll'); trAcctPause = trAcctStart = (b, a) => f(a.id); }")((k) => hit.push(k));
      const bs = w.$("tr-act").kids.filter((k) => k.tagName === "BUTTON"); bs.forEach((b) => { if (!b.disabled) b.click(); }); return [bs.map((b) => b.textContent.replace(/\{.*/, "") + (b.disabled ? "(停)" : "")).join(" "), hit.join(), x.desc, x.mark]; };
    const WAYS = [["old", 20 * 60e3], ["old", 59 * 60e3], ["net", 10 * 60e3]], each = (a2, up, scope) => WAYS.map(([h, ago]) => go(a2, h, ago, up, scope));
    const T = [each({}), each({}, false), each({}, true, "okx__a2"), each({ account: { ok: false, error: "bad key" } }), each({ outage: { long: true } })].flat();
    ok("cloud 回報斷了、原本那個帳戶停了、別的帳戶還在下單(連接失敗、很久沒下單也算):〔暫停下單〕按得到、停的是整台,通道斷線、看著那個帳戶也一樣;不寫停了、不亮綠點", T.every((x) => x[0] === "tr.stop" && x[1] === "stopAll" && !/tr\.died/.test(x[2]) && /tr\.cloud\.stale/.test(x[2]) && x[3] !== "run"), T);
    const N = [{ halt: SELF }, { bound: false }, { alive: false, heartbeat_at: null, starting: false }, GONE, { account_guard: { book_hold: { venue: "okx" } } }].map((a) => each(a)).flat();
    ok("cloud …別的帳戶停著、已解除連接、沒起來過、也停了、在問帳本:沒有〔暫停下單〕,照原本那顆;主機超過 15 分鐘沒有回報的停用", N.every((x, i) => x[0] === (i % 3 === 2 ? "tr.start" : "tr.start(停)") && x[1] === (i % 3 === 2 ? "startAll" : "") && /tr\.died/.test(x[2])), N);
    const O = [go({}, "old", 2 * H1), go({}, "net", 2 * H1), go({}, "old", 2 * H1, false), go({}, "old", 2 * H1, true, "okx__a2"), go({ halt: SELF }, "old", 2 * H1)];
    ok("cloud …超過 1 小時:不說在不在下單,〔暫停下單〕留著、停的是整台,不出現〔啟動下單〕", O.every((x) => x[0] === "tr.stop" && x[1] === "stopAll" && /^tr\.cloud\.unknown/.test(x[2]) && x[3] !== "run"), O);
    const solo = (rep, how, ago) => { const w = mk(env, "binance", rep, { st: { alive: false }, cloud: how === "old" ? { stale: true, reported_at: NOW - ago / 1000 } : { transient: "OFFLINE", stale: true, last_ok_at: T0 - ago } }); w.report.reported_at = NOW - ago / 1000;
      w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go", type: "button" })); w.$("tr-go").addEventListener("click", () => w.run("trGoClick")(w.$("tr-go"))); const x = paint(w, env), hit = []; w.run("(f) => { trAskStop = () => f('stop'); trAskStart = () => f('start'); }")((k) => hit.push(k)); if (w.$("tr-go")) w.$("tr-go").click(); return [w.$("tr-act").kids.filter((k) => k.tagName === "BUTTON" && !k.hidden).map((b) => b.textContent.replace(/\{.*/, "") + (b.disabled ? "(停)" : "")).join(" "), hit.join(), x.desc]; };
    const S1 = [["old", 20 * 60e3], ["old", 2 * H1], ["net", 2 * H1]].map(([h, a]) => solo({}, h, a)).concat([solo({ halt: SELF }, "old", 2 * H1)]);
    ok("cloud 單帳戶、回報斷了:在跑的 20 分鐘、2 小時都按得到〔暫停下單〕;超過 1 小時標題不說在不在下單", S1.every((x) => x[0] === "tr.stop" && x[1] === "stop") && S1.slice(1).every((x) => /^tr\.cloud\.unknown/.test(x[2])), S1);
    const none = solo({ venues: {}, account: {} }, "old", 2 * H1); ok("cloud …上一份回報就沒連交易所:不放鈕", none[0] === "" && none[1] === "", none); }
  // 主機的回報斷了、每個連著的帳戶都各自停著(整台沒有按暫停):寫「已暫停 · 最後更新」,有一個沒停才寫執行中;鈕照舊是整台的〔暫停下單〕
  if (env === "cloud") { const AUTO = { halted: true, source: "reconciler", at: NOW - 60, holds_all: true }, H1 = 3600e3;
    const go = (a, b, how, ago, x) => { x = x || {}; const w = mk(env, "", x.rep, { multi: true, a2: b, st: { alive: false }, cloud: how === "old" ? { stale: true, reported_at: NOW - ago / 1000 } : { transient: "OFFLINE", stale: true, last_ok_at: T0 - ago } }), r = w.report;
      delete r.daemon; r.command_listener = { alive: true }; if (how === "old") r.reported_at = NOW - ago / 1000; r.trade_accounts.filter((k) => k.id !== "okx__a2").forEach((k) => Object.assign(k, a)); if (x.pend) w.S.pending = x.pend;
      w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go", type: "button" })); const p = paint(w, env, { scope: x.scope || null }), d = w.$("tr-desc"); return [p.desc, d.title, w.$("tr-act").kids.filter((k) => k.tagName === "BUTTON" && !k.hidden).map((k) => k.textContent.replace(/\{.*/, "")).join(" "), p.mark]; };
    const WAYS = [["old", 20 * 60e3], ["old", 59 * 60e3], ["net", 10 * 60e3]], P = { halt: SELF }, all = (a, b, x) => WAYS.map(([h, ago]) => go(a, b, h, ago, x)), said = /^tr\.halted · tr\.cloud\.stale[^·]*$/;
    const T = [all(P, P), all(P, { halt: AUTO }), all(P, { bound: false }), all(P, P, { scope: "okx__a2" }), all(P, P, { rep: { config: { amounts: { a: 0 }, exchanges: { a: "binance" } } } })].flat();
    ok("cloud 回報斷了、每個帳戶都各自停著(自己按的、自動停的;已解除連接的不算):已暫停 · 最後更新,提示同一句,不接後果;鈕是〔暫停下單〕、不亮綠點", T.every((x) => said.test(x[0]) && x[1] === x[0] && x[2] === "tr.stop" && x[3] !== "run"), T);
    const F = all({ halt: SELF, ...NK }, { halt: SELF, ...NK }); ok("cloud …每個帳戶都連接失敗又停著:前面的連接失敗照留", F.every((x) => x[0].indexOf("cx.failShort · tr.halted · tr.cloud.stale") === 0), F);
    const N = all(P, {}).concat(all({}, {})); ok("cloud …有一個沒停:照舊寫執行中", N.every((x) => /^tr\.autoOn · /.test(x[1]) && x[2] === "tr.stop"), N);
    const O = [go(P, P, "old", 2 * H1), go(P, P, "net", 2 * H1)]; ok("cloud …超過 1 小時:照舊寫讀不到主機狀態", O.every((x) => /^tr\.cloud\.unknown/.test(x[0]) && !/tr\.halted/.test(x[0])), O);
    const G = go(P, P, "old", 10 * 60e3, { pend: { want: "running", cmd: "resume", at: T0 - 1000, until: T0 + 9e5 } }); ok("cloud …啟動在途:照舊寫啟動中", /^tr\.starting/.test(G[0]), G); }
  /* 主機整台斷線、全部都停著:最後那份回報的通道還寫著通。回報超過 15 分鐘(手上那份的年紀,連不上雲端的時間也算)就擋啟動,主機回來才不會自己開始下單;
     剛開機的從看到它開起來算、沒有回報時間的不擋;已經按下去的照按下那一刻 */
  const quiet = async () => { const M = 60, go = (multi, age, cloud, rep) => { const h = { halt: SELF }, w = mk("cloud", "binance", multi ? {} : { ...h, ...(rep || {}) }, { multi, st: { alive: age <= 15 * M && !(cloud || {}).transient }, cloud: { stale: age > 15 * M, reported_at: age === null ? null : NOW - age, ...(cloud || {}) } }), r = w.report;
      if (multi) r.halt = SELF; delete r.daemon; if (age !== null) r.reported_at = NOW - age; w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go", type: "button" })); return w; };
    const head = (w, scope) => { paint(w, "cloud", { scope: scope || null }); const g = w.$("tr-go"), hit = []; w.run("(f) => { trAskStart = () => f('start'); trAskStop = () => f('stop'); trAskAccount = () => f('confirm'); }")((k) => hit.push(k)); if (g) w.run("trGoClick")(g); return g ? [g.textContent, !!g.disabled, g.disabled ? g.title : "", hit.join()] : null; };
    const OFF = J(["tr.start", true, "tr.cloud.cmdUnavailable", ""]), ON = J(["tr.start", false, "", "start"]);
    for (const multi of [true, false]) {
      const off = [go(multi, 16 * M), go(multi, 59 * M), go(multi, 6 * M, { transient: "OFFLINE", stale: true, last_ok_at: T0 - 10 * M * 1000 }), go(multi, 16 * M, { up_at: T0 - 16 * M * 1000 })].map((w) => J(head(w)));
      ok("cloud " + (multi ? "多" : "單") + "帳戶全部停著、回報超過 15 分鐘:〔啟動下單〕停用、按了不開框,字同指令通道斷線", off.every((x) => x === OFF), off);
      const on = [go(multi, 16 * M, { up_at: T0 - M * 1000 })].concat(multi ? [] : [go(false, 14 * M), go(false, null)]).map((w) => J(head(w)));
      ok("cloud …剛開機" + (multi ? "" : "、14 分鐘、沒有回報時間") + ":照常按得到", on.every((x) => x === ON), on); }
    { const w = go(false, 16 * M, null, { account_guard: { book_hold: { venue: "binance" } } }), g = head(w); ok("cloud 要確認帳戶、回報超過 15 分鐘:停用,按了不開框", g[1] === true && g[3] === "", g); }
    { const send = async (age, cmd, slot) => { const w = go(false, age); if (slot) w.S.pending = slot; const x = await w.run("trSend")(w.S, cmd, {}); return [w.cmds().join(), x && x.error]; };
      const got = [await send(16 * M, "resume"), await send(16 * M, "resume_wait"), await send(16 * M, "book_account_confirm"), await send(16 * M, "halt"), await send(14 * M, "resume"), await send(16 * M, "resume", { want: "running", at: T0 - 2 * M * 1000, until: T0 + 9e5 }), await send(16 * M, "resume", { want: "running", at: T0 - 1000, until: T0 + 9e5 })];
      ok("cloud 回報超過 15 分鐘:開著的框、別頁按的啟動與答帳戶都不送,暫停照送;按下去時還沒超過的照送", got.slice(0, 3).concat([got[6]]).every((x) => x[0] === "" && x[1] === "CHANNEL_DOWN") && got[3][0] === "halt" && got[4][0] === "resume" && got[5][0] === "resume", got); }
    { const w = mk("local", "binance", { halt: SELF, reported_at: NOW - 3600 }); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go", type: "button" })); paint(w, "local"); ok("local 不看雲端的回報年紀", w.$("tr-go").disabled === false, w.$("tr-go").title); } };
  if (env === "cloud") LATER.push(quiet);
  // 要先答帳戶的:答完在跑的那個會接著下單,通道斷線時同〔啟動下單〕停用;句子照平常
  { const hold = { account_guard: { book_hold: { venue: "okx" } } }, up = headOf(env, { a2: hold }), dn = headOf(env, { a2: hold, up: false }); ok(env + " 指令通道斷線、看著要確認帳戶的帳戶:句子一樣,〔確認帳戶〕停用", up.btns === "tr.acct.btn*" && dn.desc === up.desc && dn.btns === "tr.acct.btn*(停)" && dn.title === why, [up, dn]); }
  { const w = mk(env, "binance", { ...H("web"), account_guard: { book_hold: { venue: "binance" } }, command_listener: { alive: false } }); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); paint(w, env); const g = w.$("tr-go"); let n = 0; w.run("(f) => { trAskAccount = f; }")(() => n++); w.run("trGoClick")(g);
    ok(env + " 單帳戶要確認帳戶、指令通道斷線:停用,按了也不開框", g.disabled === true && n === 0 && g.title === why, [g.textContent, g.disabled, n, g.title]); }
  // 單帳戶停著、通道斷線
  { const w = mk(env, "binance", { ...H("web"), command_listener: { alive: false } }); w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); paint(w, env); const g = w.$("tr-go"); let n = 0; w.run("(f) => { trAskStart = f; }")(() => n++); w.run("trGoClick")(g);
    ok(env + " 單帳戶停著、指令通道斷線:〔啟動下單〕停用,按了也不開框", g.textContent === "tr.start" && g.disabled === true && n === 0 && g.title === why, [g.textContent, g.disabled, n, g.title]); }
}
{ const x = headOf("local", { a2: { ...NK, id: "okx__a2" }, retest: true }); ok("出口在忙時〔暫停下單〕照樣按得下去", /tr\.stopKeep$/.test(x.btns) && /pause:okx__a2/.test(x.hit), x); }
// 雲端一時讀不到新狀態、每個帳戶都是自動暫停:記號還是紅短劃,不能因為讀不到就沒有記號
{ const h = { halt: { halted: true, source: "reconciler", at: NOW - 60 } }, see2 = (x) => { const w = mk("cloud", "", null, { multi: true, st: { alive: false }, cloud: { transient: true, last_ok_at: T0 - 6e5 } }); w.report.trade_accounts.forEach((a) => Object.assign(a, x)); delete w.report.daemon; return paint(w, "cloud"); };
  const a = see2(h), b = see2({ halt: SELF }); ok("cloud 一時讀不到、每個帳戶都自動暫停 → 紅短劃;都是自己按的 → 沒有記號", a.mark === "bad" && b.mark === null, [a, b]); }

// ── 開通沒走完:有金額或帳上有部位就留〔暫停下單〕,兩樣都沒有才只有〔繼續〕;單帳戶、多帳戶同一個條件 ──
const btnsOf = (w) => w.$("tr-act").kids.filter((k) => k.tagName === "BUTTON" && !k.hidden).map((b) => b.textContent.replace(/\{.*/, "") + (b.cls.has("btn-fill") ? "*" : "") + (b.disabled ? "(停)" : "")).join(" ");
const goBtn = (w) => { w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); return w; };
const WIP = { sinopac: { sinopac_connect: { worker: { status: "running", at: NOW - 30 } } }, president: { president_connect: { worker: { status: "running", at: NOW - 30 } } }, capital: { capital_local_connect: { worker: { status: "running", at: NOW - 30 } } }, fubon: { fubon_connect: { worker: { status: "running", at: NOW - 30 } } } };
const PARK = { order_unconfirmed: { TXF: { side: "BUY" } } }, BOTH = "cap.continue* tr.stopKeep", ONLY = "cap.continue*";
for (const [env, id] of [["local", "sinopac"], ["cloud", "sinopac"], ["local", "president"], ["local", "capital"], ["local", "fubon"]]) {
  const go = (amt, x) => { const w = goBtn(TWM(env, id, WIP[id])); w.report.config.allocations.a[id] = amt; Object.assign(w.report.trade_accounts[0], x || {}); paint(w, env, { scope: id }); return btnsOf(w); };
  const got = [go(5), go(0), go(0, HELD), go(0, PARK), go(5, { halt: SELF }), go(5, { bound: false })];
  ok(env + " 多帳戶、看著 " + id + " 開通沒走完:有金額、有部位、有還沒查到結果的單 → 〔繼續〕＋〔暫停下單〕;都沒有、停著、金鑰解除了 → 沒有〔暫停下單〕", J(got.slice(0, 5)) === J([BOTH, ONLY, BOTH, BOTH, ONLY]) && !/stop/.test(got[5]), got);
}
for (const id of ["sinopac", "president", "capital", "fubon"]) for (const run of [false, true]) {   // run:對帳程式已經在跑、重新開通最後一步失敗(還在開通、沒失敗的〔繼續〕留在設定那一列,上面測過)
  const BOTH1 = "cap.continue* tr.stop", key = Object.keys(WIP[id])[0], wip = run ? { [key]: { worker: { status: "failed", error: "LOGIN_FAILED:X", at: NOW - 30 } } } : WIP[id];
  const one = (amt, x) => goBtn(mk("local", id, { ...wip, account: { read_at: NOW, venues: { [id]: { ok: false, error: "x" } } }, config: { amounts: { a: amt }, exchanges: { a: id } }, ...(run ? {} : OFF(false)), ...(x || {}) }));
  const go = (amt, x) => { const w = one(amt, x); paint(w, "local"); return btnsOf(w); }, got = [go(5), go(0), go(0, HELD), go(0, PARK)];
  ok("local 單帳戶 " + id + " 開通沒走完" + (run ? "、對帳程式在跑" : "") + ":同一個條件", J(got) === J([BOTH1, ONLY, BOTH1, BOTH1]), got);
  if (!run) ok("local 單帳戶 " + id + " …已經停著 → 只有〔繼續〕", go(5, H("web")) === ONLY, go(5, H("web")));
  { const w = one(5, { command_listener: { alive: false } }); paint(w, "local"); ok("local 單帳戶 " + id + " …指令通道斷線:〔暫停下單〕停用、〔繼續〕照按" + (run ? "(在跑)" : ""), btnsOf(w) === BOTH1 + "(停)" && (w.$("tr-go") || {}).title === "tr.cmdUnavailable", [btnsOf(w), (w.$("tr-go") || {}).title]); }
}
// 按得下去、送得出去、主機停好就收掉(不能等到逾時才說沒送到)
const setupPause = async () => { for (const flat of [false, true]) {
  const w = mk("local", "president", { ...WIP.president, config: { amounts: { a: 5 }, exchanges: { a: "president" } }, ...OFF(false) }); paint(w, "local"); const b = w.$("tr-go"), adv = (ms) => { w.st.cloud = {}; w.adv(ms); w.st.cloud = null; }; b.click(); const x = w.boxes[w.boxes.length - 1]; (flat ? x.alt : x).onOk(); await w.tick(); paint(w, "local");
  const mid = btnsOf(w); adv(5000); w.report.reported_at = w.now() / 1000; w.report.halt = { halted: true, source: "web", at: w.now() / 1000 }; w.run("trPendingCheck")(); paint(w, "local"); const end = [btnsOf(w), !!w.S.pending, w.S.alertText || ""]; adv(9e5); w.run("trPendingCheck")();
  ok("local 單帳戶開通沒走完,按" + (flat ? "暫停並平倉" : "暫停") + ":送出一次、途中停用、主機停好就收掉、之後不說沒送到", J(w.cmds()) === J([flat ? "close_all" : "halt"]) && mid === "cap.continue* tr.stopping(停)" && J(end) === J([ONLY, false, ""]) && !w.S.alertText, [w.cmds(), mid, end, w.S.alertText]); } };
{ const w = TWM("local", "sinopac", WIP.sinopac); w.S.alertText = "x"; w.S.alertSrc = "cmd"; w.S.alertWant = "halted"; w.S.alertPress = { cmd: "halt" }; const go = (amt) => { w.report.config.allocations.a.sinopac = amt; return !!w.run("trWholeSay")(w.S, "sinopac", true, true); }, got = [go(5), go(0)];
  ok("整台暫停沒成:看著開通沒走完的帳戶,頁首有〔暫停下單〕才講那一句", J(got) === "[true,false]", got); }

// ── 單帳戶 Hyperliquid 錢包確定不能用又停著:只有〔續期〕;不確定、換好了、要先確認帳戶的照舊 ──
for (const env of ALL) { const go = (w0, x) => { const w = goBtn(mk(env, "hyperliquid", { ...HL(w0), ...H("web"), ...(x || {}) }, { cloud: { config_supports_hyperliquid: true } })); paint(w, env); return btnsOf(w); };
  const got = [go(HL_W("gone")), go(HL_W("gone"), { account_guard: { book_hold: { venue: "hyperliquid" } } }), go(HL_W("ok")), go(HL_W("unknown")), go(HL_W("ok"), H("reconciler", { reason: "[hl_agent_gone] x" })), go(HL_W("gone"), { halt: { halted: false } })];
  ok(env + " Hyperliquid 停著:錢包失效 → 只有〔續期〕;要先確認帳戶的兩顆都在;正常、還沒查到、換好錢包還沒啟動 → 〔啟動下單〕;沒停著 → 〔續期〕＋〔暫停下單〕", J(got) === J(["cx.hl.renew*", "cx.hl.renew tr.acct.btn*", "tr.start*", "tr.start*", "tr.start*", "cx.hl.renew* tr.stop"]), got); }

// ── 指令通道斷線:〔重新測試〕要主機現在回答,每一處都停用、提示同〔啟動下單〕(定稿 topbar §17.5)──
for (const env of ALL) {
  const why = env === "cloud" ? "tr.cloud.cmdUnavailable" : "tr.cmdUnavailable", T = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const set = (w) => { w.run("(f) => { trPaintSet = f; }")(w.run("(" + cutF(T, "trPaintSet") + ")")); w.run("trPaintSet")(); return w.$("tr-set").all().filter((x) => x.tagName === "BUTTON"); }, st = (b) => b && [b.textContent, !!b.disabled || b.getAttribute("aria-disabled") === "true", b.title || ""];
  const many = (up, halt) => { const w = goBtn(TWM(env, "binance", {})), a = w.report.trade_accounts[0], e = { ok: false, error: "x" }; a.account = e; a.halt = halt || {}; w.report.account.venues.binance = e; w.report.command_listener = { alive: up }; return w; };
  const head = (up, halt) => { const w = many(up, halt), hit = []; w.$("tr-go").addEventListener("click", () => w.run("trGoClick")(w.$("tr-go"))); paint(w, env, { scope: "binance" }); w.run("(f) => { cxRetest = f; }")(() => hit.push(1)); const b = w.$("tr-act").kids.find((k) => k.tagName === "BUTTON" && k.textContent === "cx.retest"); if (b && !b.disabled) b.click(); return [st(b), hit.length]; };
  const on = ["cx.retest", false, ""], off = ["cx.retest", true, why];
  { const got = [head(true), head(true, SELF), head(false), head(false, SELF)]; ok(env + " 看著連接失敗的帳戶(在跑、停著):頁首〔重新測試〕斷線時停用、按不動,通著照舊", J(got) === J([[on, 1], [on, 1], [off, 0], [off, 0]]), got); }
  const row = (up) => { const w = many(up); paint(w, env); return st(set(w).find((b) => b.id === "macct-rt-binance")); }, solo = (up) => { const w = mk(env, "binance", { account: { read_at: NOW, venues: { binance: { ok: false, error: "x" } } }, command_listener: { alive: up } }); paint(w, env); return st(set(w).find((b) => b.id === "cx-retest")); };
  { const got = [row(true), row(false), solo(true), solo(false)]; ok(env + " 設定:多帳戶清單那一列、單帳戶那一列的〔重新測試〕,斷線時停用", J(got) === J([on, off, on, off]), got); }
  { const w = many(true); paint(w, env); const a = w.row("binance").act; w.report.command_listener.alive = false; const b = w.row("binance").act; ok(env + " 帳戶表列尾:通著是〔重新測試〕,斷線時整欄沒有鈕", a === "retest" && b === "none", [a, b]); }
}
// 畫面還沒重畫就斷線:按下去也不送
const retestCut = async () => { for (const env of ALL) { const w = mk(env, "binance", { command_listener: { alive: false } }), go = async () => { w.run("cxRetest")(); await w.tick(); return w.cmds().join(); }, cut = await go(); w.report.command_listener.alive = true; const on = await go(); ok(env + " 斷線時按〔重新測試〕不送指令;通了照送", cut === "" && on === "retest_accounts", [cut, on]); } };

// ── 錢包確定不能用(看讀數,不看停單原因;定稿 topbar §13)──
const HLK = [["gone", "Gone"], ["main_key", "MainKey"], ["foreign", "Foreign"], ["plain", "Plain"]], FZ = (o) => ({ halt: { halted: true, source: "web", at: NOW - 60, ...o } });
for (const env of ALL) {
  const one = (w0, rep, st) => { const w = mk(env, "hyperliquid", { ...HL(w0), ...rep }); w.report.can_flatten = true; (env === "cloud" ? w.st.cloud : w.st).config_supports_hyperliquid = true; goBtn(w); const p = paint(w, env); return Object.assign(w, { p }); };
  for (const [k, K] of HLK) { const w = one(HL_W(k), FZ({}), null), f = one(HL_W(k), FZ({ freeze: true }), null); ok(env + " 自己暫停、錢包 " + k + ":不寫平倉停損照常,寫那一種自己的句子", [w, f].every((x) => x.p.desc === "tr.halted · tr.hl.halt" + K), [w.p.desc, f.p.desc]); }
  { const g = one(HL_W("ok"), FZ({})), u = one(HL_W("unknown"), FZ({})), z = one(HL_W("gone"), { ...FZ({}), config: { amounts: { a: 0 }, exchanges: { a: "hyperliquid" } } }); ok(env + " 自己暫停、錢包是好的或還沒查到:照舊", g.p.desc === "tr.head.pausedKeep" && u.p.desc === "tr.head.pausedKeep" && !/pausedKeep|tr\.haltReason/.test(z.p.desc), [g.p.desc, u.p.desc, z.p.desc]); }
  if (env === "local") { const l = (hl) => { const w = one(HL_W("ok"), FZ({}), null); w.st.hlLost = hl; return paint(w, env).desc; }; ok("自己暫停、這台電腦找不到錢包私鑰:一樣寫送不出去;沒有這件事照舊", l(["hyperliquid"]) === "tr.halted · tr.hl.haltLost" && l([]) === "tr.head.pausedKeep", [l(["hyperliquid"]), l([])]); }
  // 暫停框
  const box = (w, acct) => { if (acct) w.run("(id) => trAcctPause(null, trAcctList(trReport(), (v) => v).find((x) => x.id === id))")(acct); else w.run("trAskStop")(null); return w.boxes[w.boxes.length - 1]; };
  { const b = box(one(HL_W("gone"))), g = box(one(HL_W("ok"))), f = box(one(HL_W("gone"), { halt: { halted: false, freeze: true } })); ok(env + " 單帳戶、錢包失效的暫停框:第一句換成送不出去,沒有〔暫停並關閉部位〕;好的照舊", [b, f].every((x) => x.lines[0] === "tr.hl.haltGone" && x.alt === null && !/stopChoice|stopTip/.test(J(x.lines))) && !!g.alt && !/haltGone/.test(J(g.lines)), [b, f, g].map((x) => [x.lines, !!x.alt])); }
  const two = (agent, rep, o) => { const w = goBtn(TWM(env, "binance", rep || {})), h = w.report.trade_accounts[1]; Object.assign(h, { id: "hyperliquid__a2", venue: "hyperliquid", name: "HL", halt: {}, account: { ok: true, equity: 10, api_wallet: HL_W(agent) } }, o || {}); w.report.account.venues.hyperliquid__a2 = h.account; delete w.report.account.venues.okx__a2; w.report.config.allocations.a = { binance: 5, hyperliquid__a2: 5 }; w.report.can_flatten = true; w.report.self_ledger = true; (env === "cloud" ? w.st.cloud : w.st).config_supports_hyperliquid = true; return w; };
  { const w = two("gone"), a = box(w, "hyperliquid__a2"), all = box(w), ok2 = box(w, "binance"), g = box(two("ok")); ok(env + " 多帳戶:只有壞掉那個帳戶的框換句、收掉平倉;整台的字與鈕留著,最後加那一句;別的帳戶照舊",
    a.lines[0] === "tr.hl.haltGone" && a.alt === null && !!all.alt && all.lines[all.lines.length - 1] === "tr.hl.haltGone" && J(all.lines.slice(0, -1)) === J(g.lines) && !!ok2.alt && !/haltGone/.test(J(ok2.lines)), [a, all, ok2, g].map((x) => [x.lines, !!x.alt])); }
  // 框開著時斷線:讀到回報就換成只有暫停的那一版,通道回來不換回來;這台電腦沒有通道這回事
  for (const acct of [null, "okx"]) { const w = goBtn(TWM(env, "binance", {})); w.report.can_flatten = true; w.report.command_listener = { alive: true }; w.run("(f) => { confirmBox = f; }")((b) => { w.boxes.push(b); w.run("(c) => { delCtx = c; }")({}); });
    const n0 = w.boxes.length; box(w, acct); const tick = () => { w.run("trStopBoxCut")(); return w.boxes.length - n0; }, up = tick(); w.report.command_listener.alive = false; const cut = tick(), last = w.boxes[w.boxes.length - 1]; w.report.command_listener.alive = true; const back = tick();
    ok(env + (acct ? " 帳戶" : " 整台") + "的暫停框開著時斷線:原地換成沒有〔暫停並關閉部位〕的", up === 1 && (env === "cloud" ? cut === 2 && back === 2 && last.alt === null && last.title === w.boxes[n0].title : cut === 1 && back === 1 && !!last.alt), [up, cut, back, last.lines, !!last.alt]);
    if (env === "cloud") { w.report.command_listener.alive = true; box(w, acct); const n = w.boxes.length; w.run("(c) => { delCtx = c; }")(null); w.report.command_listener.alive = false; w.run("trStopBoxCut")(); ok("cloud 框已經關了:斷線不會自己開框", w.boxes.length === n, w.boxes.length - n); } }
  // 重開後停住:那句叫人按〔啟動下單〕,錢包失效也要留著那顆
  { const o = env === "cloud" ? STOP(true) : { reconciler: { alive: false, heartbeat_at: NOW - 900 }, daemon: { reconciler: { wanted: false, running: false } } }, a = one(HL_W("gone"), o), got = [[a.p.desc, btnsOf(a)]];
    if (env === "cloud") for (const sc of ["hyperliquid__a2", null]) { const m = two("gone", o), p = paint(m, env, { scope: sc }); if (!sc) m.S.scope = null; got.push([p.desc, btnsOf(m)]); }
    if (env === "local") { const m = two("gone", { reconciler: { alive: false, heartbeat_at: NOW - 900 } }); m.report.daemon = { restart_account: true, reconciler: { wanted: false, running: false }, reconcilers: Object.fromEntries(m.report.trade_accounts.map((a) => [a.id, { wanted: false, running: false }])) }; m.report.trade_accounts.forEach((a) => Object.assign(a, { alive: false, heartbeat_at: NOW - 900 })); for (const sc of ["hyperliquid__a2", null]) { const p = paint(m, env, { scope: sc }); if (!sc) m.S.scope = null; got.push([p.desc, btnsOf(m)]); } }
    if (env === "cloud") { const m = two("ok", o), u = two("gone", STOP(false)); for (const w of [m, u]) { paint(w, env, { scope: null }); w.S.scope = null; } ok("cloud 重開、看全部帳戶:錢包是好的,或沒確認停住(可能還在下單):頁首沒有〔續期〕", [m, u].every((w) => !/renew/.test(btnsOf(w))), [btnsOf(m), btnsOf(u)]);
      const q = two("gone", { ...o, account_guard: { book_hold: { venue: "binance" } } }); q.report.trade_accounts[0].account_guard = { book_hold: { venue: "binance" } }; paint(q, env, { scope: null }); q.S.scope = null; ok("cloud 重開、看全部帳戶、要先確認帳戶:〔續期〕外框,主鈕照舊", /^cx\.hl\.renew [^*]+\*$/.test(btnsOf(q)), btnsOf(q)); }
    ok(env + " 重開後停住、錢包失效:〔啟動下單〕照留(實心),〔續期〕退描邊" + ";看著那個帳戶、看全部帳戶也是", got.every(([d, b]) => b === "cx.hl.renew tr.start*" && /tr\.(cloud\.)?restartStopped/.test(d)), got); }
  // 到期照伺服器的鐘(雲端):這台快一小時、離到期 30 分鐘不算失效;慢一小時、過期 30 分鐘就是失效;斷線後時間真的過了照樣失效。這台電腦的回報照這台的鐘
  { const H = 36e5, HM = H / 2, at = (off, until, wait, many) => { const w = many ? two("gone", FZ({})) : one(HL_W("ok"), FZ({}), null), host = T0 - off, id = many ? "hyperliquid__a2" : "hyperliquid", aw = { agent_check: "ok", valid_until: host + until, checked_at: host / 1000 - 600 };
      w.report.account.venues[id].api_wallet = aw; w.report.reported_at = host / 1000 - 5; if (env === "cloud") Object.assign(w.st.cloud, { server_time: host / 1000, reported_at: host / 1000 - 5, last_ok_at: T0 - (wait || 0), fetched_at: T0 });
      const R = w.report, ids = [R, ...(many ? [w.run("trAcctLens")(R, id)] : []), w.run("trHeard")(Object.assign({}, w.st)).report].map((r) => w.run("trHlBad")(r, id)); return J([...new Set(ids)]); };
    const fast = [at(H, HM), at(H, HM, 0, 1)], late = [at(H, HM, HM + 6e4), at(H, HM, HM + 6e4, 1)], slow = [at(-H, -HM), at(-H, -HM, 0, 1)], same = [at(0, HM), at(0, -HM)], G = J(["gone"]), N = J([null]);
    ok(env + " 這台電腦的鐘不準:" + (env === "cloud" ? "錢包到期照伺服器的鐘,帳戶視圖與斷線那份也是" : "這台的回報照這台的鐘"), env === "cloud" ? J([fast, late, slow, same]) === J([[N, N], [G, G], [G, G], [N, G]]) : J([fast[0], same]) === J([G, [N, G]]), [fast, late, slow, same]); }
  // 整台是用戶自己停的
  { const w = two("gone", {}, FZ({})), p = paint(w, env, { scope: "hyperliquid__a2" }); ok(env + " 只有它自己停著、錢包失效:同一句、同一顆鈕、同一個記號", p.desc === "tr.halted · macct.why.hlGone" && btnsOf(w) === "cx.hl.renew*" && w.run("trTopView")().mark === "bad", [p.desc, btnsOf(w), w.run("trTopView")().mark]); }
  { const at = (agent, scope, rep) => { const w = two(agent, { ...FZ({}), ...rep }), p = paint(w, env, { scope }); if (!scope) w.S.scope = null; return [p.desc, btnsOf(w), w.run("trTopView")().mark]; };
    const all = at("gone", null), hl = at("gone", "hyperliquid__a2"), other = at("gone", "binance"), good = at("ok", "hyperliquid__a2");
    ok(env + " 整台自己停、看全部帳戶:錢包失效的那個算進「連平倉停損也停」", /macct\.head\.pausedSome\{"name":"HL"\}/.test(all[0]) && all[1] === "cx.hl.renew tr.start*" && at("ok", null)[0] === "tr.head.pausedKeep" && at("ok", null)[1] === "tr.start*", [all, at("ok", null)]);
    // 全部帳戶:外框〔續期〕＋實心〔啟動下單〕。停單原因是另一個已經換好的錢包也一樣;不只一個壞的給帳戶表的第一個
    { const w = two("gone", FZ({ source: "reconciler", reason: "Hyperliquid (hyperliquid__a9): [hl_agent_gone] x" })); w.report.trade_accounts.push({ ...w.report.trade_accounts[1], id: "hyperliquid__a9", name: "HL9", halt: {}, account: { ok: true, equity: 10, api_wallet: HL_W("ok") } }); w.report.account.venues.hyperliquid__a9 = w.report.trade_accounts[w.report.trade_accounts.length - 1].account; w.S.scope = null; paint(w, env, { scope: null }); w.S.scope = null;
      const id = () => (w.run("trHlHead")("halted") || {}).id; const a = id(); w.report.trade_accounts[w.report.trade_accounts.length - 1].account.api_wallet = HL_W("gone"); w.report.halt.reason = ""; const b = id();
      ok(env + " 整台停著、看全部帳戶:〔續期〕給還壞著的那個,不只一個給表上第一個", a === "hyperliquid__a2" && b === "hyperliquid__a2", [a, b]); }
    ok(env + " 整台自己停、看著錢包失效的帳戶:只有實心〔續期〕,紅短劃,寫 API 錢包已失效", hl[0] === "tr.halted · macct.why.hlGone" && hl[1] === "cx.hl.renew*" && hl[2] === "bad", hl);
    { const w = two("gone", FZ({})); w.report.config.allocations.a = { binance: 10 }; const p = paint(w, env, {}), b = box(w); ok(env + " 整台自己停、錢包失效的帳戶沒有金額也沒有部位:不算,照舊寫平倉停損照常", p.desc === "tr.head.pausedKeep" && !/haltGone/.test(J(b.lines)), [p.desc, b.lines]); }
    ok(env + " 整台自己停、看著別的帳戶或錢包是好的:〔啟動下單〕照留", other[1] === "tr.start*" && good[1] === "tr.start*" && good[2] !== "bad", [other, good]); }
  if (env === "local") { const w = one(HL_W("ok"), {}, null); w.st.hlLost = ["hyperliquid"]; const run = paint(w, env).desc, b = box(w); ok("找不到錢包私鑰:還在跑的頁首照舊那句,暫停框寫得出是 Hyperliquid", run === "tr.hl.lostHead" && b.lines[0] === "tr.hl.haltLost" && b.alt === null, [run, b.lines, !!b.alt]); }
  // 它的下單程式沒在跑、錢包又失效:〔續期〕退外框,實心的只有〔啟動下單〕;還在跑的照舊〔續期〕實心
  { const at = (agent, dead, wanted) => { const w = two(agent), a = w.report.trade_accounts[1]; if (env === "local") w.report.daemon.reconcilers.hyperliquid__a2 = { wanted: !dead || !!wanted, running: !dead }; else delete w.report.daemon; if (dead) Object.assign(a, { alive: false, heartbeat_at: NOW - 7200 }); paint(w, env, { scope: "hyperliquid__a2" }); return btnsOf(w); };
    const got = [at("gone", true), at("gone", true, true), at("gone", false), at("ok", true)], dead = env === "cloud" ? "cx.hl.renew*" : "cx.hl.renew tr.start*";
    ok(env + " 看著下單程式沒在跑、錢包又失效的帳戶:" + (env === "cloud" ? "沒有能按的啟動,只有實心〔續期〕" : "外框〔續期〕＋實心〔啟動下單〕"), J(got) === J([dead, dead, "cx.hl.renew* tr.stopKeep", env === "cloud" ? "" : "tr.start*"]), got); }
  // 總覽事件列:現在還停著的那一次,錢包不能用就換成錢包那句;以前的暫停、別的帳戶自己的暫停照舊
  { const KEEP = "tr.ov.evHaltNote", GONE = "tr.hl.haltGone", at = NOW - 60, HLT = { halted: true, source: "web", at, reason: "user request" };
    const ev = (acct, ts, x) => (env === "cloud" ? { ts: ts || at, type: "halt", data: { source: "web", reason: "user request", ...(acct ? { account: acct } : {}), ...(x || {}) } } : { ts: ts || at, type: "halt", ...(acct ? { account: acct } : {}), ...(x || {}) });
    const see = (w, ui) => { w.S.scope = null; w.S.ov = { ...(w.S.ov || {}), days: 30, ui, uiErr: false }; const rows = w.run("(r) => trOvEvents(r)")(w.report).all().filter((n) => n.cls.has("ev-row")).map((n) => n.textContent).filter((x) => /evHalt|haltGone|haltLost/.test(x)); return rows.map((x) => (/tr\.hl\.halt(Gone|Lost)/.exec(x) || [])[0] || (x.indexOf(KEEP) >= 0 ? KEEP : "")).join(); };
    const single = [see(one(HL_W("gone"), { halt: HLT }), [ev()]), see(one(HL_W("gone"), { halt: HLT }), []), see(one(HL_W("gone"), { halt: HLT }), [ev("", NOW - 9000)]).split(",").sort().join(), see(one(HL_W("ok"), { halt: HLT }), [ev()]), see(one(HL_W("ok"), { halt: HLT }), []), see(one(HL_W("gone"), { halt: { ...HLT, freeze: true } }), [ev()])];
    ok(env + " 事件列、單帳戶:停著、錢包失效 → 錢包那句(有沒有事件都是);以前那次、錢包好的照舊;凍結的照舊只留標題", J(single) === J([GONE, GONE, [GONE, KEEP].sort().join(), KEEP, KEEP, ""]), single);
    const own = (id, x) => { const w = two("gone"); w.report.trade_accounts.find((a) => a.id === id).halt = HLT; return see(w, [ev(id, 0, x)]); }, all = (agent) => see(two(agent, { halt: HLT }), [ev()]);
    const many = [own("hyperliquid__a2"), own("binance"), all("gone"), all("ok")]; ok(env + " 事件列、多帳戶:錢包壞掉的那個帳戶、整台的暫停換句;別的帳戶自己的暫停照舊", J(many) === J([GONE, KEEP, GONE, KEEP]), many);
    if (env === "local") { const w = one(HL_W("ok"), { halt: HLT }, null); w.st.hlLost = ["hyperliquid"]; ok("事件列:這台電腦找不到私鑰也換句", see(w, [ev()]) === "tr.hl.haltLost", see(w, [ev()])); } }
}
// ── 下單設定讀回來了:事件那一列改成「讀不到下單設定 — 已恢復」、一般字;四個條件少一個就照舊寫機器那句(兩種 kind、兩個表面同一套) ──
for (const env of ALL) {
  const rows = (rep, o) => { const w = o && o.many ? TWM(env, "binance", rep) : mk(env, "binance", rep); if (o && o.scope) w.S.scope = o.scope; w.S.ov = { ...(w.S.ov || {}), days: 3650, ui: [], uiErr: false };
    return w.run("(r, a) => trOvEvents(a ? trAcctLens(r, a) : r)")(w.report, o && o.scope).all().filter((n) => n.cls.has("ev-row")).map((n) => n.all().find((k) => k.cls.has("body"))).filter((b) => /下單設定|cfgRead/.test(b.textContent)).map((b) => b.textContent + (b.kids[0].cls.has("err") ? "|紅" : "")); };
  const DONE = "tr.head.cfgRead — tr.ov.evRecovered", REL = { released: true, released_at: "2026-12-29T02:00:00" }, past = (l) => l.length > 0 && l.every((x) => x === DONE), says = (l) => l.length > 0 && l.every((x) => /讀不到下單設定，/.test(x));
  for (const k of ["settings_unread", "settings_unread_all"]) {
    const other = k === "settings_unread" ? "settings_unread_all" : "settings_unread", c = [rows({ order_errors: [CFG(k, REL)] }), rows({ order_errors: [CFG(k)] }), rows({ order_errors: [CFG(k, { ...REL, account_removed: true })] }), rows({ config: null, order_errors: [CFG(k, REL)] })];
    ok(env + " " + k + ":讀回來了 → 已恢復、一般字;沒解除、帳戶拿掉了、設定現在還讀不到 → 照舊", past(c[0]) && c.slice(1).every(says) && /\|紅$/.test(c[1][0]) === (k === "settings_unread_all"), c);
    const again = [k, other].map((x) => rows({ order_errors: [CFG(k, REL), CFG(x, { ts: "2026-12-29T03:00:00" })] })); ok(env + " " + k + ":同一個帳戶還有沒解除的(同一種、另一種)→ 兩列都照舊", again.every((l) => l.length === 2 && says(l)), again);
    const E = (a, x) => CFG(k, { exchange: a.split("__")[0], account: a, ...x }), rep = { order_errors: [E("binance", REL), E("okx")] }, all = rows(rep, { many: true }), own = ["binance", "okx"].map((scope) => rows(rep, { many: true, scope }));
    ok(env + " " + k + ":多帳戶各看各的,別的帳戶沒好不影響", all.length === 2 && all.filter((x) => x === DONE).length === 1 && past(own[0]) && own[0].length === 1 && says(own[1]) && own[1].length === 1, [all, own]);
    const old = rows({ order_errors: [CFG(k, { ...REL, account: undefined }), CFG(k, { account: "binance", ts: "2026-12-29T03:00:00" })] }); ok(env + " " + k + ":沒寫帳戶的舊列認交易所", old.length === 2 && says(old), old); }
  { const w = mk(env, "binance", { order_errors: [CFG("settings_unread", REL)] }), sigs = []; w.S.ov = { ...(w.S.ov || {}), days: 3650, ui: [], uiErr: false, curve: {}, at: Date.now() }; w.S.over = true; w.run("(f) => { trShould = f; }")((k, b, d) => { if (k === "over") sigs.push(JSON.stringify(d)); return false; });
    w.run("trPaintOver")(); w.report.config = null; w.run("trPaintOver")(); ok(env + " 只有設定讀不讀得到變了:總覽也會重畫", sigs.length === 2 && sigs[0] !== sigs[1], sigs.length); }
}
// 通道斷線、看著全部帳戶,整台早就停了:跟通道正常時同一句、同一顆鈕(停用),不能什麼都不寫
for (const env of ALL) for (const [n, x, down] of [...(env === "cloud" ? [["主機重開後停住", STOP(true), false]] : []), ["整台自己按了暫停", H("web"), false], ["每個帳戶的下單程式都沒在跑", DIED, true]]) {
  const go = (alive) => { const w = goBtn(TWM(env, "binance", x)); w.report.command_listener = { alive }; if (down) { w.report.trade_accounts.forEach((a) => Object.assign(a, { alive: false, heartbeat_at: NOW - 900 })); if (env === "local") Object.values(w.report.daemon.reconcilers).forEach((i) => { i.running = false; }); } const p = paint(w, env); return [p.desc, btnsOf(w)]; }, up = go(true), dn = go(false);
  ok(env + " 全部帳戶、" + n + "、通道斷線:句子一樣,〔啟動下單〕還在、停用", up[0] !== "" && dn[0] === up[0] && /^tr\.start/.test(up[1]) && dn[1] === up[1] + "(停)", [up, dn]); }
// ── 下單暫停中、期貨商登入又停了(設計 capital-login-stopped §9.2):主鈕換成〔重新登入〕(看雲端的統一、群益不放鈕),登入修好〔啟動下單〕才回來 ──
{ const T = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"), TT = require("../shell/traytext.js");
  const okw = { status: "ok", ok_at: NOW - 9000 }, stop = { login_stop: { reason: "UNKNOWN", at: null } };
  const HELD = { local: { capital: CAP_OFF("LOGIN_FAILED:unknown"), president: { president_connect: { worker: okw, ...stop } }, sinopac: { sinopac_connect: { worker: okw, ...stop } }, fubon: { fubon_connect: { worker: okw, ...stop }, fubon_local: {} } },
    cloud: { capital: { capital_connect: { worker: { status: "ok" }, probe: { state: "ok" }, ...stop } }, president: { president_connect: { worker: okw, ...stop } }, sinopac: { sinopac_connect: { worker: okw, ...stop } } } };
  const FIX = { capital_local_connect: { worker: okw }, capital_connect: { worker: { status: "ok" }, probe: { state: "ok" }, login_stop: null }, president_connect: { worker: okw }, sinopac_connect: { worker: okw }, fubon_connect: { worker: okw } };
  const V = (id) => (id === "sinopac" || id === "fubon" ? "sp.relogin" : "tr.presRelogin");
  // cxModalOpen 換成記帳
  const make = (env, id, rep, o) => { const w = mk(env, id, rep, { ...o, fubon: true }); w.opened = []; w.run("(f) => { cxModalOpen = f; }")((b, x) => w.opened.push(x)); return w; };
  const head = (w, env, o) => { if (!w.ids["tr-go"]) w.$("tr-act").appendChild(Object.assign(new w.El("button"), { id: "tr-go" })); const p = paint(w, env, o); const go = w.ids["tr-go"], x = w.ids["tr-pres-continue"] || w.ids["tr-acct-exit"]; return { desc: p.desc, go: go && !go.hidden ? go.textContent : null, off: go ? go.disabled : null, exit: x ? x.textContent : null, fill: !!go && go.cls.has("btn-fill"), venue: x ? x.dataset.venue || x.dataset.scope : null }; };
  for (const env of ALL) for (const id of Object.keys(HELD[env])) for (const read of [true, false]) {
    const btn = env === "local" || id === "sinopac" ? V(id) : null, n = env + " " + id + (read ? "" : "、讀帳失敗"), acc = { account: { read_at: NOW, venues: { [id]: read ? { ok: true, equity: 10 } : { ok: false, ever_ok: true, error: "x" } } } };
    const w = make(env, id, { ...HELD[env][id], ...acc, ...H("web") }), h = head(w, env);
    ok("單帳戶停著、登入停了:" + n + " → " + (btn ? "只有〔重新登入〕" : "沒有鈕"), h.go === null && h.exit === btn && (!btn || h.venue === id) && /tr\.halted/.test(h.desc) && /[sS]topped(?:Halted|Cloud)/.test(h.desc) && !/pausedKeep/.test(h.desc), h);
    const ex = w.ids["tr-pres-continue"]; if (ex) ex.click(); ok("…按下去只開那一家的框,什麼指令都不送:" + n, J(w.opened) === J(btn ? [id] : []) && !w.sent.length, [w.opened, w.sent]);
    // 沒設金額也先修好登入:沒有〔到策略組合設定〕
    { const z = make(env, id, { ...HELD[env][id], ...acc, ...H("web"), config: { amounts: { a: 0 }, exchanges: { a: id } } }), hz = head(z, env); ok("…沒設金額也一樣:" + n, hz.go === null && hz.exit === btn && !z.ids["tr-go-cfg"], hz); }
    // 多帳戶、看著那個帳戶
    { const m = make(env, "", { ...HELD[env][id], ...acc }, { multi: true }), r = m.report; r.trade_accounts = [id, "okx__a2"].map((x) => ({ id: x, venue: x.replace(/__.*/, ""), name: x, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: { ok: x === id ? read : true } })); r.trade_accounts[0].halt = { halted: true, source: "web", user: true, at: NOW - 60 };
      r.venues = { [id]: OWN, okx__a2: RAW }; r.account.venues.okx__a2 = { ok: true, equity: 1 }; r.config = { amounts: { a: 5 }, exchanges: { a: id }, allocations: { a: { [id]: 5, okx__a2: 5 } } }; if (env === "cloud") delete r.daemon; else r.daemon = { reconcilers: { [id]: { wanted: true, running: true }, okx__a2: { wanted: true, running: true } }, restart_account: true };
      const x = head(m, env, { scope: id }), row = m.run("trAcctRowView")(m.S.st, m.run("trAcctList")(r)[0]);
      ok("多帳戶看著停著的那個帳戶:" + n + " → " + (btn ? "〔重新登入〕" : "沒有鈕") + ",列尾同一顆", (btn ? x.go === "tr.presRelogin" : x.go === null) && x.exit === null && row.act === (btn ? "relogin" : "none") && row.headAct === row.act, [x, row]);
      if (btn) { m.ids["tr-go"].click(); m.run("trGoClick")(m.ids["tr-go"]); } ok("…按下去只開那一家的框:" + n, J(m.opened) === J(btn ? [id] : []) && !m.sent.length, [m.opened, m.sent]);
      // 這個帳戶沒設金額也一樣:先修好登入,不叫人去設金額
      { const z = make(env, "", null, { multi: true }); Object.keys(z.report).forEach((k) => { delete z.report[k]; }); Object.assign(z.report, JSON.parse(J(r)), { config: { amounts: { a: 5 }, exchanges: { a: id }, allocations: { a: { [id]: 0, okx__a2: 5 } } } }); const y = z.run("trAcctRowView")(z.S.st, z.run("trAcctList")(z.report)[0]);
        ok("…那個帳戶沒設金額也一樣:" + n, y.act === row.act && y.headAct === row.headAct, y); }
      // 沒停著、還在跑:〔暫停下單〕留著,旁邊沒有空的鈕
      r.trade_accounts[0].halt = {}; const run = make(env, "", null, { multi: true }); Object.keys(run.report).forEach((k) => { delete run.report[k]; }); Object.assign(run.report, JSON.parse(J(r))); const y = head(run, env, { scope: id });
      ok("…沒停著時〔暫停下單〕照留" + (btn ? "、旁邊〔重新登入〕" : "、旁邊不出沒有字的鈕") + ":" + n, (y.go === "tr.stopKeep" || !read) && y.exit === (btn && y.go === "tr.stopKeep" ? "tr.presRelogin" : null), y);
      // 整台停著、看全部帳戶:〔啟動下單〕照舊;句子點名那個帳戶,不講平倉停損照常、也不講一家的事
      Object.assign(r, H("web")); const all = make(env, "", null, { multi: true }); Object.keys(all.report).forEach((k) => { delete all.report[k]; }); Object.assign(all.report, JSON.parse(J(r))); const a = head(all, env, { scope: null });
      const said = all.run("trStateJoin(trStateParts('halted'))"); ok("全部帳戶停著:" + n + " → 點名、不講平倉停損照常,〔啟動下單〕還在", /macct\.head\.pausedSome/.test(said) && !/pausedKeep|[sS]topped(?:Halted|Cloud)/.test(said) && /^tr\.start/.test(a.go) && a.exit === null, [said, a]);
      all.st.report = all.run("trAcctLens")(all.report, id); const lens = all.run("trStateJoin(trStateParts('halted'))"); ok("…看著那個帳戶才講登入停了:" + n, /[sS]topped(?:Halted|Cloud)/.test(lens) && !/pausedKeep/.test(lens), lens); }
    // 走一輪:登入停了 → 按暫停 → 登入修好 → 啟動
    if (read) { const u = make(env, id, { ...HELD[env][id], ...acc }), h1 = head(u, env); u.report.halt = H("web").halt; const h2 = head(u, env);
      Object.keys(FIX).forEach((k) => { if (k in u.report) u.report[k] = FIX[k]; }); const h3 = head(u, env); const did = u.run("trGoClick")(u.ids["tr-go"]);
      ok("走一輪(登入停了 → 暫停 → 修好 → 啟動):" + n, /^tr\.stop/.test(h1.go) && h2.go === null && h2.exit === btn && h3.go === "tr.start" && h3.fill && !h3.off && h3.exit === null && did === "start" && !u.sent.length, [h1, h2, h3, did, u.sent]);
      // 收掉主鈕:焦點在它身上才交給標題,之後每次重畫不再搶
      const q = make(env, id, { ...HELD[env][id], ...acc }), had = [], doc = q.run("document"); q.$("tr-h").focus = () => { had.push(1); doc.activeElement = q.$("tr-h"); }; head(q, env); q.report.halt = H("web").halt; doc.activeElement = q.ids["tr-go"]; head(q, env); const one = had.length; head(q, env); doc.activeElement = null; head(q, env);
      ok("…主鈕收掉時焦點交給標題,只有那一次:" + n, one === 1 && had.length === 1, [one, had.length]); }
    // 照舊的幾種:重開後停住、要先確認帳戶、重開沒確認停住
    if (read) for (const [k, x, want] of [...(env === "cloud" ? [["主機重開後停住", { ...STOP(true), ...H("web") }, "tr.start"], ["重開沒確認停住", { ...STOP(false), ...H("web") }, "tr.stop"]] : [["Blave 重開後停住", { ...BACK, ...H("web") }, "tr.start"]]), ["要先確認帳戶", { ...H("web"), account_guard: { book_hold: { venue: id } } }, "tr.acct.btn"]]) {
      const s = make(env, id, { ...HELD[env][id], ...acc, ...x }), hs = head(s, env); ok("照舊:" + n + "、" + k + " → " + want, (hs.go || "").indexOf(want) === 0 && hs.exit === null, hs); }
    // 設定那一列:頁首有鈕就不重複;狀態詞跟頁首同一件事
    { const s = make(env, id, { ...HELD[env][id], ...acc, ...H("web") }); head(s, env); s.run("(f) => { trPaintSet = f; }")(s.run("(" + cutF(T, "trPaintSet") + ")")); s.run("trPaintSet")(); const li = s.$("tr-set").all().find((x) => x.cls.has("macct-row")), ids = li.all().map((x) => x.id).filter(Boolean);
      ok("設定那一列:" + n + " → 沒有第二顆〔重新登入〕" + (btn ? "、沒有〔重新測試〕,狀態詞寫登入停了" : ""), !ids.some((x) => /-continue$/.test(x)) && (!btn || (!ids.includes("cx-retest") && /sp\.st\.stopped|tr\.s\.presStopped/.test(li.all().find((x) => x.cls.has("macct-st")).textContent))), ids); }
  }
  // 事件列:看雲端指到網站(設計 §9.1),這台電腦照舊到自動下單;台灣券商的 app 名用「永豐 app」那種短名
  { const say = (env, rep, venue, reason) => { const w = make(env, venue, rep), x = w.run("trEventText")("venue_login_blocked", { venue, reason }); return J(x && x.slice(0, 2)); }, C = HELD.cloud, bare = { capital_connect: { worker: { status: "ok" }, probe: { state: "ok" } } }, has = (s, k) => s.includes('"tr.ov.' + k + '"');
    const got = [["cloud", C.president, "president", "TIMEOUT", "evPresStoppedNoteCloud"], ["local", HELD.local.president, "president", "TIMEOUT", "evPresStoppedNote"], ["cloud", C.capital, "capital", "PASSWORD", "evCapStoppedNoteCloud"], ["cloud", bare, "capital", "PASSWORD", "evCapStoppedNoteCloud"], ["local", HELD.local.capital, "capital", "PASSWORD", "evCapStoppedNote"],
      ["cloud", C.capital, "capital", "LOCKED", "evCapLockedNoteCloud"], ["cloud", bare, "capital", "LOCKED", "evCapLockedNoteOld"], ["local", HELD.local.capital, "capital", "LOCKED", "evCapLockedNote"]].map(([e, r, v, why, k]) => [has(say(e, r, v, why), k), k, say(e, r, v, why)]);
    ok("登入停了的事件列:看雲端叫人到網站、這台電腦到自動下單", got.every((x) => x[0]), got.filter((x) => !x[0]));
    const app = ["sinopac", "fubon", "sinopac__a2", "president", "capital", "okx"].map((x) => mk("local", "sinopac").run("trUbApp")(x)); ok("叫人去看的 app:四家券商都用短名", J(app.slice(0, 3)) === J([app[0], app[1], app[0]]) && !/venue/.test(J(app.slice(0, 5))) && app[0] !== app[1] && app[5] === "OKX", app);
    const STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), full = ["sinopac", "fubon"].map((id) => { const x = mk("local", "sinopac"); x.run("(f) => { t = f; }")((k, v) => String(STR.zh[k] === undefined ? k : STR.zh[k]).replace(/\{(\w+)\}/g, (m, n) => (v && v[n] != null ? v[n] : m))); x.run("LANG = 'zh'"); return x.run("trEntryStreak")({ streak: 3, exchange: id }); });
    ok("連續沒有確認收單那句寫「永豐 app」「富邦 app」", J(full) === J(["永豐", "富邦"].map((b) => "連續 3 次沒有確認收單，到" + b + " app 看委託。Blave 還會再送單，先不要自己買賣這個標的。")), full); }
  // 舊主機沒有回報 login_stop:分不出停了沒,照舊〔啟動下單〕
  { const h = head(make("cloud", "capital", { capital_connect: { worker: { status: "ok" }, probe: { state: "ok" } }, ...H("web") }), "cloud"); ok("舊主機沒回報 login_stop:照舊〔啟動下單〕", h.go === "tr.start" && h.exit === null, h); }
  // 系統匣:同一批回報,停的是哪一家跟頁首同一個判斷
  { const off = []; let hit = 0; const reps = CASES.flatMap(([n, envs, v, rep, o]) => envs.map((e) => [n, e, v, rep, o])).concat(ALL.flatMap((e) => Object.keys(HELD[e]).flatMap((id) => [[e + id, e, id, HELD[e][id], {}], [e + id + " 修好", e, id, Object.fromEntries(Object.keys(HELD[e][id]).filter((k) => FIX[k]).map((k) => [k, FIX[k]])), {}]])));
    for (const st of ["ok", "failed", "running", "idle"]) for (const error of ["LOGIN_FAILED:x", "WORKER_FAILED"]) for (const ok_at of [undefined, NOW - 9]) for (const ls of [undefined, null, { at: null }]) for (const pb of ["ok", "failed"]) for (const v of ["capital", "president", "sinopac"]) for (const e of ALL) reps.push([J([v, e, st, error, ok_at, ls, pb]), e, v, { [v === "capital" && e === "local" ? "capital_local_connect" : v + "_connect"]: { worker: { status: st, error, ok_at }, probe: { status: pb, state: pb }, ...(ls === undefined ? {} : { login_stop: ls }) }, ...(v === "sinopac" && e === "local" ? { sinopac_local: {} } : {}) }, {}]);
    for (const [n, e, v, rep, o] of reps) { const w = make(e, v, rep, o), r = w.report; if (!r || !r.venues) continue;
      const want = w.run("(r) => trVenueIds(r).find((x) => trTwLoginHeld(r, x) || (x !== 'capital' && r[x + '_connect'] && r[x + '_connect'].login_stop)) || null")(r), got = TT.loginStopped(r); if (want) hit++; if (want !== got) off.push(n + " " + e + ":" + got + " ≠ " + want); }
    ok("系統匣認得的登入停了 = 頁首(" + reps.length + " 份回報,停了 " + hit + ")", hit > 20 && !off.length, off.slice(0, 5)); }
}
// 通道斷線、看著帳戶 B:真的按到底,送出去的只有 B;出口的框真的開;開著的啟動框、確認帳戶框什麼都不送
const deafPress = async () => {
  const ONE1 = { trade_accounts: null, can_multi_account: false, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } };
  const W = (o) => { const w = mk("cloud", "", o.rep, { multi: true, a2: o.a2 }); w.report.command_listener = { alive: !!o.later }; delete w.report.daemon; const sc = o.scope === undefined ? "okx__a2" : o.scope; w.S.scope = sc; goBtn(w); w.$("tr-go").addEventListener("click", () => w.run("trGoClick")(w.$("tr-go"))); paint(w, "cloud", { scope: sc }); return w; };
  for (const [n, a2] of [["在下單", {}], ["連接失敗", NK]]) { const w = W({ a2 }); w.report.can_flatten = true; w.$("tr-go").click(); const b = w.boxes[w.boxes.length - 1]; if (b) b.onOk(); await w.tick();
    ok("cloud 通道斷線、看著" + n + "的帳戶,按到底:只送那個帳戶的暫停", J(w.cmds()) === J(["halt:okx__a2"]), w.cmds());
    ok("cloud 通道斷線、看著" + n + "的帳戶:框裡沒有〔暫停並關閉部位〕,也不提", !!b && b.alt === null && J(b.lines) === J(["macct.stopLead"]), b && [b.alt, b.lines]); }
  for (const [n, rep, all] of [["單帳戶", ONE1], ["全部帳戶", {}, 1], ["原本那個帳戶的下單程式停了、別的還在下單", DIED, 1]]) { const w = W({ rep, scope: null }); w.report.can_flatten = true; const go = w.$("tr-go"), key = go.textContent.replace(/\{.*/, ""); go.click(); const b = w.boxes[w.boxes.length - 1]; if (b) b.onOk(); await w.tick();
    ok("cloud 通道斷線、" + n + ":〔暫停下單〕按得到,只送整台的暫停,沒有平倉那顆", key === "tr.stop" && !!b && b.alt === null && J(w.cmds()) === J(["halt"]) && J(b.lines) === J(["macct.stopLead"]), [key, b && [b.alt, b.lines], w.cmds()]); }
  for (const [n, id, rep, a2] of [["換金鑰", "okx__a2", {}, NK], ["續期", "hyperliquid__a2", {}, {}]]) { const w = W({ a2, rep }); if (id !== "okx__a2") { w.report.trade_accounts[1] = { id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: { ok: true, equity: 20, api_wallet: HL_W("gone") } }; w.report.venues[id] = RAW; w.report.account.venues[id] = w.report.trade_accounts[1].account; w.report.config.allocations.a[id] = 5; w.st.cloud.config_supports_hyperliquid = true; paint(w, "cloud", { scope: id }); }
    w.$("cx-scrim").hidden = true; const x = w.$("tr-acct-exit"); let e = null; try { x.click(); } catch (er) { e = er.message; } ok("cloud 通道斷線:〔" + n + "〕按下去框真的開,停在那個帳戶", !!x && w.$("cx-scrim").hidden === false && w.run("CXF").acct && w.run("CXF").acct.a.id === id && !w.sent.length, [e, x && x.textContent, w.$("cx-scrim").hidden, w.sent]); }
  // 雲端的統一在電腦版沒有確認登入的框:不放那顆(永豐兩個視角都有框)
  for (const [v, want] of [["sinopac", ["sinopac"]], ["president", []]]) { const w = W({ rep: { venues: { [v]: OWN, okx__a2: OWN }, [v + "_connect"]: { worker: okW, login_stop: { at: NOW - 60 } } } }), got = []; w.report.trade_accounts[0].id = w.report.trade_accounts[0].venue = v; w.run("(f) => { cxModalOpen = f; }")((b, x) => got.push(x)); w.report.account.venues[v] = { ok: true, equity: 1 }; paint(w, "cloud", { scope: v }); const x = w.ids["tr-acct-exit"]; if (x) x.click(); ok("cloud 通道斷線、" + v + ":" + (want.length ? "〔重新登入〕按下去開那一家的框" : "不放〔重新登入〕,也沒有空的鈕"), J(got) === J(want) && !!x === !!want.length, [x && x.textContent, got]); }
  // 開框時通道還通,按下去之前斷了
  const later = (o) => { const w = W({ later: true, ...o }); return w; }, cut = (w) => { w.report.command_listener.alive = false; };
  for (const [n, o, to, title] of [["一個帳戶", { a2: {} }, "halt:okx__a2", "macct.pauseTitle"], ["全部帳戶", { a2: {}, scope: null }, "halt", "macct.stopAllTitle"], ["單帳戶", { rep: ONE1, scope: null }, "halt", "tr.stop"]]) {
    const is = (b) => String(b.title).replace(/\{.*/, "").trim() === title, open = () => { const w = later(o); w.report.can_flatten = true; if (n === "全部帳戶") w.run("trAskStop")(null); else w.$("tr-go").click(); return [w, w.boxes[w.boxes.length - 1]]; };
    { const [w, b] = open(); cut(w); b.onOk(); await w.tick(); ok("cloud 開著暫停框時斷線、" + n + ":〔暫停下單〕照樣送,只送該送的", J(w.cmds()) === J([to]) && is(b), [w.cmds(), b.title]); }
    { const [w, b] = open(); cut(w); b.alt.onOk(); await w.tick(); const c = w.boxes[w.boxes.length - 1], none = w.cmds(); c.onOk(); await w.tick(); ok("cloud 開著暫停框時斷線、" + n + ":〔暫停並關閉部位〕不送,換成只有暫停的框、對象不變;再按才送暫停", c !== b && !none.length && c.alt === null && is(c) && J(w.cmds()) === J([to]), [none, c.title, !!c.alt, w.cmds()]); }
    { const [w, b] = open(); b.alt.onOk(); await w.tick(); ok("cloud 通道通著、" + n + ":〔暫停並關閉部位〕照舊送", J(w.cmds()) === J([to.replace("halt", "close_all")]), w.cmds()); } }
  // 看著全部帳戶:沒停的那個帳戶不管自己是什麼狀態,原本那個在跑、停著或下單程式停了,整台的〔暫停下單〕都要在
  { const hl = { id: "hyperliquid__a2", venue: "hyperliquid", account: { ok: true, equity: 20, api_wallet: HL_W("gone") } }, RED = (type) => ({ ok: false, ever_ok: true, error: { stage: "get_equity", type, msg: "x" } }), SP = { id: "sinopac", venue: "sinopac" };
    for (const [n, a2, rep, is] of [["連接失敗", { account: RED("AuthError") }, null, "fail"], ["30 分鐘沒下單", { outage: { long: true, since: NOW - 3600 }, account: RED("Timeout") }, null, "unreach"], ["Hyperliquid 錢包失效", hl, null, "fail"],
      ["永豐登入停了", SP, { sinopac_connect: { worker: okW, login_stop: { at: NOW - 60 } } }, "fail"], ["永豐開通沒走完、有金額", SP, { sinopac_connect: { phase: "failed", worker: { state: "off" } } }, "setup"]])
      for (const [m, first] of [["在跑", {}], ["已暫停", { halt: SELF }], ["下單程式停了", { alive: false, heartbeat_at: NOW - 7200 }]]) {
        const w = later({ a2: {}, scope: null }), x = w.report.trade_accounts[1]; w.report.trade_accounts.length = 2; delete w.report.venues[x.id]; delete w.report.account.venues[x.id]; Object.assign(x, a2); Object.assign(w.report.trade_accounts[0], first); if (first.alive === false) w.report.reconciler = { alive: false, heartbeat_at: NOW - 7200 };
        w.report.venues[x.id] = OWN; w.report.account.venues[x.id] = x.account; w.report.config.allocations.a = { binance: 5, [x.id]: 5 }; Object.assign(w.report, rep || {}); w.st.cloud.config_supports_hyperliquid = true; cut(w); paint(w, "cloud", { scope: null });
        const go = w.$("tr-go"), word = w.run("(id) => trAcctRowView(TR.st, trAcctList(trReport(), (v) => v).find((k) => k.id === id)).word")(x.id); ok("cloud 通道斷線、看著全部帳戶,原本那個" + m + "、另一個" + n + ":有一顆能按的〔暫停下單〕", word === is && !!go && /^tr\.stop/.test(go.textContent) && !go.disabled && !go.hidden, [word, go && go.textContent, go && go.disabled, btnsOf(w)]); } }
  { const w = later({ a2: { halt: SELF } }); w.S.reqFor = {}; w.$("del-scrim").hidden = false; cut(w); let said = ""; await w.run("trSaveStart")(w.S, { sending: { a: 9 }, cmd: "resume_wait", how: "h", acct: null, redraw: (x) => { said = x.err; } }); await w.tick(); said = said || w.S.alertText;
    ok("cloud 開著啟動框時斷線:金額與啟動都不送、講得出原因、不留在啟動中", !w.sent.length && said === "tr.cloud.cmdUnavailable" && !w.S.pending, [w.cmds(), said, w.S.pending]); }
  for (const off of [true, false]) { const w = later({ a2: {} }); w.S.reqFor = {}; w.run("(x) => { delCtx = x; }")({}); if (off) cut(w); const p = w.saveStart("okx__a2"); await w.tick(); ok("cloud 開著〔儲存並啟動〕的框" + (off ? "時斷線:金額與啟動都不送、框裡講得出原因" : ",對照:通道通著會送金額"), off ? !w.sent.length && w.S.__redraw === "tr.cloud.cmdUnavailable" : w.cmds()[0] === "amounts", [w.cmds(), w.S.__redraw]); void p; }
  for (const acct of [null, "okx__a2"]) { const w = later({ rep: acct ? {} : { trade_accounts: undefined, account_guard: { book_hold: { venue: "binance" } }, ...H("web") }, a2: acct ? { account_guard: { book_hold: { venue: "okx" } } } : {} }); w.run("(id) => (id ? trAcctConfirm(null, trAcctList(trReport(), (v) => v).find((x) => x.id === id)) : trAskAccount(null))")(acct); const b = w.boxes[w.boxes.length - 1]; cut(w); if (b) b.onOk(); await w.tick();
    ok("cloud 開著確認帳戶的框時斷線(" + (acct ? "一個帳戶" : "單帳戶") + "):什麼都不送、講得出原因", !!b && !w.sent.length && /cmdUnavailable/.test(acct ? (w.S.acctErrs.okx__a2 || {}).text : w.S.alertText), [!!b, w.cmds(), w.S.acctErrs, w.S.alertText]); }
};

// ── 點的外圈:綠點與紅短劃對卡面色 ≥ 3:1(用 tokens.css 的值算,四格同一個圈) ──
{ const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), tok = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "tokens.css"), "utf8");
  ok("外圈是 --surface-card,選中格沒有另一條蓋掉", /\.envsw \.run-dot, \.envsw \.dot \{[^}]*box-shadow: 0 0 0 2px var\(--surface-card\);/.test(css) && !/aria-pressed="true"\] \.(run-dot|dot) \{/.test(css) && !/\.tb-txt\.has-tip/.test(css));
  ok("切換器的綠點不閃(最淡時對比不到 2);灰點照閃,策略列不動;帳戶鈕的綠點同一個外圈,跟名字只隔鈕自己的間距", /\.envsw \.run-dot\.live \{ animation: none; \}/.test(css) && /\n\.run-dot\.live \{ [^}]*animation: trRunPulse/.test(css)
    && /\.acct-dot\.run \{ box-shadow: 0 0 0 2px var\(--surface-card\); \}/.test(css) && /\.acct-trig \.acct-dot \{ margin-right: 0; \}/.test(css));
  const dk = tok.search(/\[data-theme="dark"\]\s*\{/), blk = (d) => { const m = {}; for (const [, k, v] of (d ? tok : tok.slice(0, dk)).matchAll(/(--[\w-]+):\s*([^;]+);/g)) m[k] = v.trim(); return m; };
  const val = (m, k) => { let v = m[k]; for (let i = 0; i < 9 && /^var\(/.test(v); i++) v = m[v.slice(4, -1).trim()]; return v; };
  const lum = (h) => { const f = h.length === 4 ? h.replace(/[^#]/g, "$&$&") : h; const q = [1, 3, 5].map((i) => parseInt(f.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)); return 0.2126 * q[0] + 0.7152 * q[1] + 0.0722 * q[2]; };
  const con = (d, a) => { const m = blk(d), x = [lum(val(m, a)), lum(val(m, "--surface-card"))].sort((p, q) => q - p); return +((x[0] + 0.05) / (x[1] + 0.05)).toFixed(2); };
  const got = [con(false, "--color-green"), con(false, "--color-red"), con(true, "--color-green"), con(true, "--color-red"), con(false, "--ink-3"), con(true, "--ink-3")]; ok("對比:淺色綠／紅、深色綠／紅、空心圈淺／深 都 ≥ 3", got.every((x) => x >= 3), got); console.log("      對比 " + got.join("、")); }

setupPause().then(deafPress).then(retestCut).then(() => LATER.reduce((p, f) => p.then(f), Promise.resolve())).catch((e) => ok("開通沒走完的暫停跑得完", false, String(e && e.stack))).then(() => { console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0); });
