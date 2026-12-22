// 重開(電腦或 Blave)之後,統一、群益的 worker 還沒寫出新快照那一段(spec desktop-tw-broker-reboot-grace-2026-12-02):
// 帳戶列、頂列、失敗清單都不講串接失敗;寬限過了、登入失敗、worker 自己寫出的失敗照講;寬限過後不出 lib 的工程英文。
// 設定 › 帳戶那一列真的跑 trPaintSet(假 DOM),頂列真的跑 trStateParts;寬限秒數跟 runtime／lib／主行程的常數相加核對。
// 跑法:node tests/check_shell_tw_restart.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const ROOT = path.join(__dirname, ".."), read = (...p) => fs.readFileSync(path.join(ROOT, ...p), "utf8");
const trade = read("shell", "renderer", "trade.js"), pres = read("shell", "renderer", "president.js");
const STR = new Function(read("shell", "renderer", "strings.js") + "\nreturn STRINGS;")();
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const fn = (name) => { const i = trade.indexOf("\nfunction " + name + "("); if (i < 0) throw new Error("no " + name); return trade.slice(i, trade.indexOf("\n}\n", i) + 2); };
const line = (re) => { const m = re.exec(trade); if (!m) throw new Error("找不到 " + re); return m[0]; };

const node = (tag, cls, text) => ({ tag, className: cls || "", kids: [], text: text == null ? "" : String(text), dataset: {}, classList: { add() {} }, appendChild(c) { this.kids.push(c); return c; },
  append(...c) { this.kids.push(...c); }, addEventListener() {}, setAttribute() {}, contains: () => false, focus() {},
  get textContent() { return this.text + this.kids.map((k) => k.textContent).join(" "); }, set textContent(v) { this.text = v; this.kids = []; } });
function world(lang) {
  const set = node("div"), ctx = { Date, Object, Array, String, Number, Math, JSON, isFinite, Set, Map, SINOPAC_LOCAL_ON: true, CAPL_LOCAL_ON: true, CAPITAL: "capital", PAPER: "paper", BINANCE: "binance",
    spWip: () => false, spLoginStopped: () => false, spRetryAt: () => null, presWip: (r) => ctx.trPresWip(r, "president"), CXF: { bn: null },
    TR: { env: "local", st: null, cx: { retest: false, err: "" }, sending: {}, unbinding: null, ub: null }, CX_VENUES: {}, cxRetest() {}, trUnbind() {}, $: () => set, document: { activeElement: null }, window: { blave: { platform: "win32" } },
    t: (k, v) => { const s = STR[lang][k]; if (s === undefined) return k; return s.replace(/\{(\w+)\}/g, (_, n) => (v && v[n] != null ? v[n] : "")); },
    trEl: node, trSec: (x) => x, trEnvNames: () => [], trShould: () => true, trExecStored: () => null, trExecSection() {}, trErrToken: () => null, envHeadState: () => "dead", trKeyBad: () => false,
    trNoAmounts: () => true, cxFailWord: () => "FAIL", trRecRunning: () => false, trDeadKind: () => "off", trStamp: () => "", trFailStopped: () => true, trVenueId: () => ctx.VID, trReport: () => ctx.TR.st.report,
    trCtproSection() {}, trAcctRowsSig: () => "", trAcctRows: () => null, trAcctHead: () => node("div"), trAcctAddErr: () => null, trAcctLogo: () => node("span"), trSetList: () => false, trHlSig: () => null, trHlLost: () => [], trHlRow: () => null };   // CTPro 送單那一區另由 tests/check_shell_ctpro.js 驗;多帳戶清單另由 tests/check_shell_multi_account.js 驗
  vm.createContext(ctx);
  const pure = trade.slice(trade.indexOf("/* ── 純邏輯("), trade.indexOf("/* ── 純邏輯到此"));
  const stubs = {}; for (const k of ["trExecStored", "trRecRunning", "trDeadKind", "trFailStopped", "trNoAmounts"]) stubs[k] = ctx[k];
  vm.runInContext(pure.replace(/^const /gm, "var "), ctx); Object.assign(ctx, stubs);
  vm.runInContext(fn("trVenueLabel") + fn("trPaintSet") + fn("trStateParts") + fn("trLeadCut"), ctx);
  ctx.row = (id, r, env) => { ctx.VID = id; ctx.TR.env = env || "local"; ctx.TR.st = { alive: true, report: r }; ctx.trPaintSet(); return set.textContent; };
  ctx.head = (r) => { ctx.TR.env = "local"; ctx.TR.st = { alive: true, report: r }; return ctx.trStateParts("dead"); };
  return ctx;
}
{ // 設定那一列的重畫條件(trShould 的那串):少一個值,畫面就停在舊狀態而沒有人發現。一次只動一個,其他都一樣
  const w = world("zh"), r = { venues: { okx: { credentials: true, pair: true, order: true, account: true } }, account: { venues: { okx: { ok: false, error: "x" } } } };
  const sig = (hl, wait, line) => { let d; Object.assign(w, { trHlSig: () => hl, trVenueWait: () => wait, trWaitLine: () => line, trShould: (k, b, x) => { d = JSON.stringify(x); return false; } }); w.row("okx", r); return d; };
  const base = sig(null, "wait", null);
  ok("重畫條件:值都一樣就不重畫", base === sig(null, "wait", null));
  ok("重畫條件有 Hyperliquid 錢包狀態(trHlSig)", base !== sig("lost", "wait", null));
  ok("重畫條件有等待種類(等開盤 → 重試登入)", base !== sig(null, "retry", null));
  ok("重畫條件有等開盤那一行(幾點自動連上)", base !== sig(null, "wait", "08:30 自動連上") && sig(null, "wait", "08:30") !== sig(null, "wait", "14:45"));
}
const zh = world("zh"), en = world("en"), NOW = Date.now(), S = Math.floor(NOW / 1000);
const B = {
  president: { sec: "president_connect", loc: "president_local", boot: "TR_PRES_BOOT_MS", raw: "president snapshot stale (470s old) — 統一期貨 worker down?", miss: "president snapshot missing — is the 統一期貨 worker (lib/president_worker.py) running?" },
  capital: { sec: "capital_local_connect", loc: "capital_local", boot: "TR_CAPL_BOOT_MS", raw: "capital snapshot stale (470s old) — blave-agent-capital service down?", miss: "capital snapshot missing — is the blave-agent-capital service running?" },
};
// 重現截圖那一份回報:worker ok、ok_at 幾天前;帳戶讀取比 worker 起來晚(補交憑證那道指令一定會多讀一次),讀到舊快照
const rep = (id, over = {}) => { const b = B[id], o = Object.assign({ running: true, started: S - 30, msg: b.raw, worker: {} }, over);
  return { venues: { [id]: { credentials: true, pair: true, order: true, account: true } }, reconciler: {}, halt: {},
    account: { read_at: S - 5, venues: { [id]: { ok: false, error: { stage: "get_equity", type: "RuntimeError", msg: o.msg } } } },
    [b.sec]: { worker: Object.assign({ status: "ok", ok_at: S - 4 * 86400, at: S - 4 * 86400, wanted: true }, o.worker) },
    [b.loc]: { secrets: true, worker_running: o.running, worker_started_at: o.running ? o.started : null } }; };
const calm = (id, r) => { const a = zh.row(id, r), h = zh.head(r); return a.includes(STR.zh["cx.connecting"]) && !a.includes(STR.zh["cx.failShort"]) && !/snapshot|stale|missing|get_equity/.test(a) && zh.trFailedIds(r).length === 0 && h.bad !== true && h.lead === STR.zh["tr.presBooting"] ? null : { a, h, f: zh.trFailedIds(r) }; };
const fails = (id, r) => { const a = zh.row(id, r), h = zh.head(r); return a.includes(STR.zh["cx.failShort"]) && zh.trFailedIds(r).join() === id && h.bad === true ? null : { a, h, f: zh.trFailedIds(r) }; };

for (const id of Object.keys(B)) {
  const b = B[id], bootS = () => Math.ceil(zh[b.boot] / 1000), g = (n, bad) => ok(`${id}:${n}`, !bad, bad);
  g("重開 30 秒、舊快照、ok_at 幾天前 → 連接中…,頂列「下單程式啟動中…」,失敗清單沒有它", calm(id, rep(id)));
  g("沒有快照(missing)同樣算啟動中", calm(id, rep(id, { msg: b.miss })));
  g("worker 還沒起:從畫面載入算", calm(id, rep(id, { running: false })));
  const old = rep(id); delete old[b.loc].worker_started_at;
  g("舊 runtime 不帶 worker_started_at:也從畫面載入算", calm(id, old));
  { const booting = id === "president" ? zh.trPresBooting : zh.trCaplBooting || (() => false), off = rep(id, { running: false }), edge = rep(id, { started: S - 3600 });
    ok(`${id}:從畫面載入算的也會到期`, booting(off, zh.TR_SP_T0 + zh[b.boot] - 1) && !booting(off, zh.TR_SP_T0 + zh[b.boot]));
    ok(`${id}:寬限的邊界(起來的時間 + ${b.boot})`, booting(edge, (S - 3600) * 1000 + zh[b.boot] - 1) && !booting(edge, (S - 3600) * 1000 + zh[b.boot])); }
  const late = rep(id, { started: S - bootS() - 5 });
  g("寬限過了:照舊串接失敗", fails(id, late));
  g("worker 明確失敗(LOGIN_FAILED)不走寬限", (() => { const r = rep(id, { worker: { status: "failed", error: "LOGIN_FAILED:PASSWORD", wanted: false } }); return zh.trFailedIds(r).join() === id && zh.head(r).bad === true && !zh.row(id, r).includes(STR.zh["cx.connecting"]) ? null : { f: zh.trFailedIds(r), h: zh.head(r), a: zh.row(id, r) }; })());
  g("補交時起不來(status failed、wanted 還是 true)不走寬限", fails(id, rep(id, { worker: { status: "failed", error: "WORKER_FAILED" } })));
  g("用戶停掉的(wanted false)不走寬限", fails(id, rep(id, { worker: { wanted: false } })));
  g("worker 自己寫出的失敗照講(不是舊快照)", fails(id, rep(id, { msg: `${id} worker error: RuntimeError: x` })));
  const cloud = rep(id); delete cloud[b.loc];
  g("雲端那份沒有 *_local:不走寬限", zh.trFailedIds(cloud).join() === id ? null : zh.trFailedIds(cloud));
  for (const [lang, w, name] of [["zh", zh, id === "president" ? "統一期貨" : "群益期貨"], ["en", en, id === "president" ? "President Futures" : "Capital Futures"]]) for (const msg of [b.raw, b.miss]) {
    const r = rep(id, { started: S - bootS() - 5, msg }), here = w.row(id, r), there = w.row(id, r, "cloud"), say = (k) => w.t(k, { name });
    ok(`D ${id} ${lang}:過了寬限 / 雲端都是白話那一句,不出工程英文`, STR[lang]["tr.acct.twDown"] && here.includes(say("tr.acct.twDown")) && there.includes(say("tr.acct.twDownCloud"))
      && ![here, there].some((x) => /snapshot|stale|missing|get_equity|service|worker|\{name\}/.test(x)), { here, there }); }
  ok(`${id}:寬限只在這台電腦視角,雲端那一列照講失敗`, (() => { const x = zh.row(id, rep(id), "cloud"); return x.includes(STR.zh["cx.failShort"]) && !x.includes(STR.zh["cx.connecting"]); })());
  // 停掉了(status failed):重開不會把它起來(secrets 只認 wanted + ok),出口是同一列的〔繼續〕
  for (const [lang, w] of [["zh", zh], ["en", en]]) {
    const name = w.t(id === "president" ? "pres.venue" : "cap.venue"), say = (k) => (STR[lang][k] || "(沒有這句)").replace("{name}", name);
    const stop = rep(id, { worker: { status: "failed", error: "WORKER_FAILED" } }), here = w.row(id, stop), there = w.row(id, stop, "cloud");
    ok(`停掉 ${id} ${lang}:講已停止、按鈕真的在那一列、句子裡就是那顆鈕的字,不叫人重開`, here.includes(say("tr.acct.twStopped")) && !here.includes(say("tr.acct.twDown"))
      && here.replace(say("tr.acct.twStopped"), "").includes(STR[lang]["cap.continue"]) && say("tr.acct.twStopped").includes(STR[lang]["cap.continue"]), here);
    ok(`停掉 ${id} ${lang}:雲端視角照舊講主機那一句`, there.includes(say("tr.acct.twDownCloud")) && !there.includes(say("tr.acct.twStopped")), there);
    const login = w.row(id, rep(id, { worker: { status: "failed", error: "LOGIN_FAILED:PASSWORD", wanted: false } }));
    ok(`停掉 ${id} ${lang}:登入失敗——統一走 presLogin,群益講已停止`, id === "president" ? login.includes(STR[lang]["cx.presStopped"]) && !login.includes(say("tr.acct.twStopped")) : login.includes(say("tr.acct.twStopped")), login);
    if (id === "capital") { w.CAPL_LOCAL_ON = false; const off = w.row(id, stop); w.CAPL_LOCAL_ON = true;
      ok(`停掉 capital ${lang}:沒有〔繼續〕(CAPL_LOCAL_ON 關)就不叫人按`, !off.includes(say("tr.acct.twStopped")) && off.includes(say("tr.acct.twDown")), off); } }
  { const r = rep(id, { started: S - bootS() - 5, msg: "boom" }); ok(`D ${id}:別的錯誤照原句`, /boom/.test(zh.row(id, r)), zh.row(id, r)); }
}
// lib 的原文改字,外殼要跟著認
for (const id of Object.keys(B)) { const src = read("lib", `account_${id}.py`); ok(`lib/account_${id} 的原文還是 TR_TW_DOWN_RE 認的那兩句`, src.includes(`"${id} snapshot missing`) && src.includes(`"${id} snapshot stale (`)
  && zh.TR_TW_DOWN_RE && [B[id].raw, B[id].miss].every((m) => zh.TR_TW_DOWN_RE.test(m))); }

// 寬限秒數 = 常數相加(拿掉任何一項、或有人改了常數,這裡會紅)
const num = (src, re) => { const m = re.exec(src); return m ? Number(m[1]) : NaN; };
{ const main = read("shell", "main.js"), vault = read("lib", "president_vault.py"), pc = read("runtime", "president_connect.py"), capl = read("runtime", "capital_local.py"), ld = read("runtime", "local_daemon.py");
  const poll = num(main, /startStep\("president", presSync\), (\d+)\)/) / 1000, login = num(vault, /^LOGIN_TIMEOUT_S = (\d+)/m), lm = /^LOGIN_LOCK_WAIT_S = (\d+) \* LOGIN_TIMEOUT_S \+ (\d+)/m.exec(vault), lock = lm ? lm[1] * login + Number(lm[2]) : NaN;
  const probe = num(pc, /^PROBE_TIMEOUT_S = (\d+)/m), start = num(capl, /^START_TIMEOUT_S = (\d+)/m);
  const acc = ld.slice(ld.indexOf("def _account_loop"), ld.indexOf("def _clock_loop")), sup = ld.slice(ld.indexOf("def _supervise_loop")), kick = num(acc, /self\.stop\.wait\((\d+)\)/), tick = num(sup, /self\.stop\.wait\((\d+)\)/);
  const readS = probe - lock - login, wantP = poll + lock + login + readS + tick + kick, wantC = poll + start + tick + kick;
  ok("TR_PRES_BOOT_MS = 補交 + 登入鎖 + 登入 + 讀帳 + tick + kick", readS > 0 && zh.TR_PRES_BOOT_MS === wantP * 1000, { poll, lock, login, readS, tick, kick, wantP, got: zh.TR_PRES_BOOT_MS });
  // 讀帳那一項是「上限減前兩項」,總和不會因登入變長而動:註解寫的每一項也要跟常數一樣,登入變長這裡才會紅
  ok("trade.js 註解的算式每一項 = 現行常數", trade.includes(`補交憑證 ${poll} ＋ 登入鎖 LOGIN_LOCK_WAIT_S ${lock}(`) && trade.includes(`登入 LOGIN_TIMEOUT_S ${login}\n   ＋ 讀帳 ${readS}(= runtime PROBE_TIMEOUT_S ${probe} `)
    && trade.includes(`START_TIMEOUT_S ${start}(`), { poll, lock, login, readS, probe, start });
  ok("TR_CAPL_BOOT_MS = 補交 + START_TIMEOUT_S + tick + kick", zh.TR_CAPL_BOOT_MS === wantC * 1000, { wantC, got: zh.TR_CAPL_BOOT_MS });
  ok("鎖的持有者最久 2×登入 < 鎖的等待(BUSY 不必多留一圈);快照過舊的門檻比限流一分鐘長", 2 * login < lock && ["president", "capital"].every((x) => num(read("lib", `account_${x}.py`), /^_STALE_S = (\d+)/m) > 60));
  ok("president.js PRES_EQ_WAIT_MS = TR_PRES_BOOT_MS", num(pres, /^const PRES_EQ_WAIT_MS = (\d+)/m) === zh.TR_PRES_BOOT_MS); }
// 休市／登入逾時、還沒讀到帳戶(帳戶讀數的 waiting):帳戶列與頁首平靜,不講串接失敗、不給換金鑰;停掉的、開通中的、登入停了的不算
{ const spjs = read("shell", "renderer", "sinopac.js"), grab = (n) => { const i = spjs.indexOf("\nfunction " + n + "("), a = spjs.indexOf("\n}\n", i), b = spjs.indexOf("\n", i + 1), one = spjs.slice(i, b); return one.trimEnd().endsWith("}") ? one : spjs.slice(i, a + 2); };
  const T0 = Date.parse("2026-12-23T14:20:00+08:00"), at = (s) => Date.parse(s + "+08:00") / 1000;
  class FD extends Date { constructor(...a) { a.length ? super(...a) : super(T0); } static now() { return T0; } }
  const mk = (lang, state) => { const w = world(lang); w.Date = FD; w.envHeadState = () => state || "running"; w.trNoAmounts = () => false; w.LANG = lang; w.t = (k, v) => { let x = STR[lang][k] === undefined ? k : STR[lang][k]; for (const n in v || {}) x = x.split("{" + n + "}").join(v[n]); return x; };   // 同 i18n.js:沒給的 {x} 留著
    w.envHeadWord = () => "tr.halted"; w.trHeadSimple = () => null; w.trHaltReasonText = () => ""; w.trHeadBtn = () => ({}); w.trScopeAcct = () => null; w.trRestartKind = () => null; w.presHeldLots = () => 0; w.spAcctErrKey = () => null; w.TR.env = "local";
    vm.runInContext(["spTpe", "spHm", "spWhen"].map(grab).join("\n"), w); w.h = (r, env) => { w.TR.env = env || "local"; w.TR.st = { alive: true, report: r }; return w.trStateParts(state || "running"); }; return w; };
  const R = (v, o, wk) => ({ venues: { [v]: { credentials: true, pair: true, order: true, account: true } }, reconciler: { alive: true }, halt: {}, account: { read_at: T0 / 1000 - 5, venues: { [v]: Object.assign({ ok: false, error: { stage: "get_equity", type: "RuntimeError", msg: "raw english" } }, o) } },
    [v + "_connect"]: { worker: Object.assign({ status: "ok", ok_at: 1, at: 1, wanted: true }, wk) } });
  const z = mk("zh"), e2 = mk("en"), hz = mk("zh", "halted"), today = at("2026-12-23T14:45:00"), tomorrow = at("2026-12-24T08:30:00");
  for (const w of ["closed", "login", "account"]) { const r = R("president", { waiting: w, retry_at: today }), a = z.row("president", r), h = z.h(r);
    ok(`統一 ${w}:帳戶列「等開盤」,不講失敗、沒有工程英文、留著解除連接`, a.includes("等開盤") && !a.includes(STR.zh["cx.failShort"]) && !/raw english|retry/.test(a) && z.trFailedIds(r).length === 0 && a.includes(STR.zh["tr.unbind"]) && !a.includes(STR.zh["cx.changeKey"]) && !a.includes(STR.zh["cx.retest"]), a);
    ok(`統一 ${w}:頁首「執行中」接「14:45 自動連上」,不是失敗;帳戶列不重複那一句`, h.top === STR.zh["tr.s.on"] && /14:45 自動連上$/.test(h.tail) && h.bad === false && !a.includes("自動連上"), { h, a }); }
  { const r = R("president", { waiting: "closed", retry_at: tomorrow }); ok("不同天:時刻帶日期", /12\/24|12 月 24/.test(z.h(r).tail) && /08:30/.test(z.h(r).tail) && /08:30/.test(e2.h(r).tail) && /Next connection: /.test(e2.h(r).tail), [z.h(r).tail, e2.h(r).tail]); }
  { const past = z.h(R("president", { waiting: "closed", retry_at: T0 / 1000 - 1 })).tail, none = z.h(R("president", { waiting: "closed" })).tail; ok("沒有時刻(舊 lib)或已過:「開盤前自動連上…」,不寫過去的時間", past === none && /開盤前自動連上/.test(past), [past, none]); }
  { const r = R("president", { waiting: "closed", retry_at: today }), a = hz.row("president", r); ok("已暫停(頁首沒在講):帳戶列自己講那一句", a.includes("等開盤") && a.includes("14:45 自動連上"), a); }
  { const r = R("president", { waiting: "login_retry", retry_at: today }), a = z.row("president", r), h = z.h(r);
    ok("登入逾時等下一次:帳戶列「重試登入中」、頁首講幾點再試與單先停", a.includes(STR.zh["sp.st.retry"]) && !a.includes("等開盤") && !a.includes(STR.zh["cx.failShort"]) && h.top === STR.zh["sp.st.retry"] && /14:45/.test(h.tail) && /新單與平倉先停/.test(h.tail), { a, h }); }
  { const r = R("sinopac", { waiting: "closed" }), a = z.row("sinopac", r); ok("永豐休市:「等開盤」、開盤前自動連上", a.includes("等開盤") && /開盤前自動連上/.test(z.h(r).tail) && z.trFailedIds(r).length === 0, { a, h: z.h(r) });
    const l = R("sinopac", { waiting: "login" }); ok("永豐的 login 是登入中,不是休市:不寫「等開盤」", !z.row("sinopac", l).includes("等開盤") && z.trWaitLine(l, "sinopac") === null); }
  { const st = R("president", { waiting: "closed", retry_at: today }, { status: "failed", error: "MARKET_CLOSED", at: 2 }), wip = R("president", { waiting: "closed", retry_at: today }, { status: "failed", error: "MARKET_CLOSED", ok_at: null });
    ok("最後一步回 MARKET_CLOSED、下單程式已停:不寫會自動連上(沒有人會去連)", [st, wip].every((r) => z.trVenueWait(r, "president") === null && !z.row("president", r).includes("等開盤") && !/自動連上/.test(z.h(r).tail)), [z.h(st), z.row("president", st)]);
    const lg = R("president", { waiting: "login_retry", retry_at: today }, { status: "failed", error: "LOGIN_FAILED:PASSWORD" }); ok("登入停了的:照舊講登入已停止", z.h(lg).top === STR.zh["tr.s.presStopped"] && z.trVenueWait(lg, "president") === null); }
  { const r = R("binance", { waiting: "closed" }); ok("別家帶 waiting 不認:照舊失敗", z.trVenueWait(r, "binance") === null && z.trFailedIds(r).join() === "binance");
    const x = R("president", {}); ok("統一真的讀帳失敗(沒有 waiting):照舊串接失敗", z.trFailedIds(x).join() === "president" && z.h(x).bad === true);
    const ok2 = R("president", { ok: true, equity: 1, waiting: "closed", retry_at: today }); ok("有沿用讀數(ok):照舊已連接,不寫等開盤", z.trVenueWait(ok2, "president") === null && !/自動連上/.test(z.h(ok2).tail)); }
}
console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
