// 開框先算訊號(signal_preview):哪一種訊號、什麼時候問主機、補齊單怎麼用、送 resume 前怎麼等到真的那份。
// 跑法:node tests/check_shell_start_sig.js。同一份行為的網頁版:blave web tests/check_start_sig.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const S0 = path.join(__dirname, "..", "shell"), trade = fs.readFileSync(path.join(S0, "renderer", "trade.js"), "utf8"), main = fs.readFileSync(path.join(S0, "main.js"), "utf8");
const D = require(path.join(S0, "daemon.js")), J = JSON.stringify;
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + J(d))); if (!c) red++; };
const cut = (a, b) => { const i = trade.indexOf(a), j = trade.indexOf(b, i); if (i < 0 || j < 0) throw new Error("切不到 " + a); return trade.slice(i, j); };
const src = cut("const TR_SIG_OK_S", "// 還沒存過、這台主機不會先算的那種") + cut("async function trSigSettle", "// 重畫要不要換");
let NOW = 1_800_000_000_000; const T = NOW / 1000;
class FD extends Date { static now() { return NOW; } }
function world(report, o) {
  const x = o || {}, sent = [];
  const S = { env: "local", st: { report: Object.assign({ can_preview_signal: true, reported_at: T, config: { amounts: {} }, states: {}, backtest_previews: {} }, report) },
    api: { tradeSend: (cmd, args) => { sent.push([cmd, args]); return Promise.resolve(x.reply || { ok: true, result: { queued: args.names } }); },
      tradeStatus: async () => { NOW += 2000; if (x.tick) x.tick(S.st.report); return S.st; } } };
  const env = { TR: S, S, Date: FD, Promise, Object, Number, Array, setTimeout: (f) => setTimeout(f, 0), ENV: {}, TR_START_WAIT_MS: 60000, TR_START_POLL_MS: 2000,
    trAllocNames: (c) => Object.keys(Object.assign({}, c.amounts, c.allocations)), trNoSignalYet: (n) => !!(x.none || {})[n], trPvOf: (r, n) => (r.backtest_previews[n] || {}).st || null,
    trWith: (_S, f) => f(), trBurstBump: () => null, trSameOwner: () => !x.moved, trStopSeq: () => (x.stopped ? 1 : 0), trAllocCol: (c, id) => (c.allocations || {})[id] || {}, trAcctLegacy: () => null,
    trCatchSame: (a, b) => J(a) === J(b) };
  vm.createContext(env); vm.runInContext(src, env);
  return { S, r: S.st.report, sent, f: (n) => vm.runInContext(n, env) };
}
const LIVE = { symbol: "BTCUSDT", position: 1, updated_at: 5 }, PV = { latest: true, st: { symbol: "BTCUSDT", position: 1 } };
const item = (status, more) => ({ items: { a: Object.assign({ status, at: T - 30 }, more) } });
(async () => {
  { const kind = (rep, o) => { const w = world(rep, o); return w.f("trSigKind")(w.r, "a"); };
    const saved = { config: { amounts: { a: 100 } } }, pvs = { backtest_previews: { a: PV } };
    ok("存過、排程算過 → live", kind(Object.assign({ states: { a: LIVE } }, saved)) === "live");
    ok("沒存過、states 留著很久以前那份:主機會先算時不當訊號", kind({ states: { a: LIVE } }) === "late");
    ok("舊主機(不會先算):states 有就照舊用;沒有 → 存過 null、沒存過 late", J([kind({ can_preview_signal: false, states: { a: LIVE } }), kind(Object.assign({ can_preview_signal: false }, saved)), kind({ can_preview_signal: false })]) === J(["live", null, "late"]));
    ok("排隊、執行中 → run", J([kind({ signal_preview: item("queued") }), kind({ signal_preview: item("running") })]) === J(["run", "run"]));
    ok("算好、最新那根、10 分鐘內 → ok", kind(Object.assign({ signal_preview: item("ok") }, pvs)) === "ok");
    ok("算好但超過 10 分鐘／不是最新那根／沒有預覽 → 不用", J([kind(Object.assign({ signal_preview: item("ok", { at: T - 601 }) }, pvs)), kind({ signal_preview: item("ok"), backtest_previews: { a: Object.assign({}, PV, { latest: false }) } }), kind({ signal_preview: item("ok") })]) === J(["late", "late", "late"]));
    ok("算不出來 DATA/TIMEOUT/EXIT → fail;別的代碼不點名", J(["DATA", "TIMEOUT", "EXIT", "BUSY"].map((err) => kind({ signal_preview: item("failed", { err }) }))) === J(["fail", "fail", "fail", "late"]));
    ok("回報的名字是原型鏈上的字不算", world({ signal_preview: { items: {} } }).f("trSigItem")({ can_preview_signal: true, signal_preview: { items: {} } }, "constructor") === null); }
  { const w = world({ states: { live1: LIVE }, config: { amounts: { live1: 1 } } });
    w.f("trSigAsk")(w.S, ["a", "a", "live1", "bad name", "../x"]); await 0; await 0;
    ok("問主機:只問還沒有訊號、名字合規、不重複的,一次一則", J(w.sent) === J([["signal_preview", { names: ["a"] }]]), w.sent);
    w.f("trSigAsk")(w.S, ["a"]); await 0; ok("一分鐘內不重問", w.sent.length === 1);
    w.S.sigAsk.a.off = true; w.f("trSigAsk")(w.S, ["a"], true); await 0; await 0; ok("按〔重新整理〕才再問", w.sent.length === 2);
    const w2 = world({}); w2.f("trSigAsk")(w2.S, Array.from({ length: 25 }, (_, i) => "s" + i)); await 0; await 0; ok("一次最多 20 支", w2.sent[0][1].names.length === 20);
    const w3 = world({ can_preview_signal: false }); w3.f("trSigAsk")(w3.S, ["a"]); await 0; ok("舊主機不送", w3.sent.length === 0);
    const w4 = world({}, { reply: { ok: false } }); w4.f("trSigAsk")(w4.S, ["a"]); const before = w4.f("trSigKind")(w4.r, "a"); await new Promise((x) => setTimeout(x, 5));
    ok("送不成就不等(run → late),不丟例外", before === "run" && w4.f("trSigKind")(w4.r, "a") === "late");
    const w5 = world({}, { reply: { ok: true, result: { skipped: { a: "busy" } } } }); w5.f("trSigAsk")(w5.S, ["a"]); await new Promise((x) => setTimeout(x, 5)); ok("機器跳過的那支也不等", w5.f("trSigKind")(w5.r, "a") === "late"); }
  { const w = world({ signal_preview: item("ok"), backtest_previews: { a: PV } }), m = w.f("trSigMix")(w.r, { a: 100 }), l = w.f("trSigMix")(w.r, { a: 100 }, true);
    ok("補齊單:先算好的補進 states、記在 used、不改回報", !m.hold && J(m.used) === J(["a"]) && m.states.a === PV.st && !w.r.states.a, m);
    ok("只收真的那份(送補齊前那次核對):先算的不算數,單列不出來", l.hold && !l.used.length && !l.states.a, l);
    const e = world({ config: { amounts: { a: 1 } } }), p = e.f("trSigMix")(e.r, { a: 1 }); ok("存過、等排程:不擋(點名那支照舊由單自己講)", !p.hold && !p.used.length);
    const z = world({}); ok("金額 0 的不擋", !z.f("trSigMix")(z.r, { a: 0 }).hold); }
  { const plan = { k: "+BTC" }, base = () => ({ signal_preview: item("ok"), backtest_previews: { a: PV } });
    const run = async (o, tick, live) => { const w = world(base(), Object.assign({ tick }, o)); const start = NOW;
      const end = await w.f("trSigSettle")(w.S, Object.assign({ acct: null, used: ["a"], had: {}, plan, live: live || (() => plan), open: () => !(o || {}).shut, owner: 1, seq: 0 }, (o || {}).st)); return [end, NOW - start]; };
    const land = (r) => { r.states.a = LIVE; };
    ok("真的訊號出來、單一樣 → same", (await run({}, land))[0] === "same");
    ok("單不一樣 → changed(不送補齊)", (await run({}, land, () => ({ k: "-BTC" })))[0] === "changed");
    const late = await run({}, null); ok("一分鐘還沒出來 → late", late[0] === "late" && late[1] >= 60000, late);
    ok("留著的舊檔(updated_at 沒變)不算出來了", (await run({ st: { had: { a: 5 } } }, land))[0] === "late");
    ok("舊檔沒有 updated_at、也沒變 → 不算;換了就算", J([(await run({ st: { had: { a: undefined } } }, (r) => { r.states.a = { symbol: "B" }; }))[0], (await run({ st: { had: { a: undefined } } }, land))[0]]) === J(["late", "same"]));
    ok("帳戶範圍:金額還沒落地就再等", J([(await run({ st: { acct: { id: "okx__a2" } } }, land))[0], (await run({ st: { acct: { id: "okx__a2" } } }, (r) => { land(r); r.config = { allocations: { okx__a2: { a: 100 } } }; }))[0]]) === J(["late", "same"]));
    ok("先用 0 存一次的那種(zero):金額本來就是 0,不等它落地", (await run({ st: { acct: { id: "okx__a2" }, zero: true } }, land))[0] === "same");
    ok("關框 → closed;換人、又按了暫停 → gone", J([(await run({ shut: true }, land))[0], (await run({ moved: true }, land))[0], (await run({ stopped: true }, land))[0]]) === J(["closed", "gone", "gone"])); }
  { const A = (a) => D.argsOk("signal_preview", a);
    ok("這台電腦的白名單:剛好 names、1–20 支、不重複、名字合規", D.UI_COMMANDS.has("signal_preview") && A({ names: ["a", "b-1"] }) && !A({}) && !A({ names: [] }) && !A({ names: "a" }) && !A({ names: ["a", "a"] }) && !A({ names: ["../x"] }) && !A({ names: ["a"], x: 1 }) && !A({ names: Array.from({ length: 21 }, (_, i) => "s" + i) }));
    ok("雲端:兩份清單都有", /const ENV_CLOUD_CMDS = \[[^\]]*"signal_preview"/.test(trade) && /const CLOUD_SHIPPED = \[[^\]]*"signal_preview"/.test(main)); }
  console.log(red ? red + " FAIL" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
