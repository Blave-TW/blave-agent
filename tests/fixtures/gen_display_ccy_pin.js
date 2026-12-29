// 金額幣別 PIN 的期望值產生器:用 int/023 基底 4d8bbac4 的舊 code(git show)跑 tests/check_shell_display_ccy_amounts.js 與
// check_shell_mg_fund_unit.js 同一組輸入,寫 tests/fixtures/display_ccy_pin_4d8bbac4.json。兩支測試的 world 與輸入照抄原文切出來,
// 改了測試的 PIN_GRID 或正當改了 §17-1 那六支函式時重跑一次。跑法:node tests/fixtures/gen_display_ccy_pin.js
const fs = require("fs"), path = require("path"), vm = require("vm"), { execFileSync } = require("child_process"), crypto = require("crypto");
const REPO = path.join(__dirname, "..", ".."), T = path.join(REPO, "tests");
const show = (f) => execFileSync("git", ["-C", REPO, "show", "4d8bbac4:" + f], { encoding: "utf8", maxBuffer: 64 << 20 });
const oldT = show("shell/renderer/trade.js"), oldP = show("shell/renderer/portfolio.js");
// amounts test 的前置(world、bag、rep…)照抄原文:切到「const C = world(src);」之前
const A = fs.readFileSync(path.join(T, "check_shell_display_ccy_amounts.js"), "utf8");
const pre = A.slice(A.indexOf("const R = "), A.indexOf("const C = world(src);")).replace(/__dirname/g, JSON.stringify(T));
const grid = A.slice(A.indexOf("const PIN_GRID = {"), A.indexOf("/* ── §4.1 會下單的列"));
const out = {};
new Function("require", "fs", "path", "vm", "oldT", "out", pre + "\n" + grid + `
  const O = world(oldT);
  const zone = (n) => ({ a: "lots", b: "USDT", c: "TWD", d: "USDC", u: "?" })[n], ref = (n, v) => (n === "a" ? (v ? v * 4000 : 0) : v), noq = (n, v) => (n === "a" ? (v ? null : 0) : v);
  out.equityMult = [];
  PIN_GRID.AMS.forEach((am) => PIN_GRID.FX.forEach((fx) => PIN_GRID.VEN.forEach(([v, a]) => [true, false].forEach((ptw) => [ref, noq].forEach((m) => [10000, null, 0].forEach((eq) => {
    O.Z = zone; O.M = m;
    out.equityMult.push(vm.runInContext("trEquityMult(" + J(am) + ", Z, M, " + J(v) + ", " + J(a) + ", " + J(eq) + ", " + J(fx) + ", " + J(ptw) + ")", O)); }))))));
  const pick = (venues, am, ex) => { O.TR_BAGS.cloud.st.cloud = { fx_rates: { USDT: 1, TWD: 32 } }; const TT = bag(rep(venues, ex || Object.fromEntries(Object.keys(am).map((k) => [k, venues[0]]))), L); TT.st.report.config.amounts = am;
    TT.st.report.account = { venues: Object.fromEntries(venues.map((v) => [v, { ok: true, equity: 10000, total: 10000, currency: v === "capital" ? "TWD" : "USDT" }])) }; O.TR = TT;
    return vm.runInContext("(function () { const p = trPlanTotal(trStored()); return [p.x, p.mult, p.eq]; })()", O); };
  out.planMult = PIN_GRID.PLAN.map(([v, am, ex]) => pick(v, am, ex));
`)(require, fs, path, vm, oldT, out);
// mg test 的 world 照抄原文,舊 portfolio.js 多切舊的 mpsCcy／mpsFundCcy／mgSzCcy
const M = fs.readFileSync(path.join(T, "check_shell_mg_fund_unit.js"), "utf8");
const mpre = M.slice(M.indexOf("const R = "), M.indexOf("/* ── §7-4 預設幣")).replace(/__dirname/g, JSON.stringify(T))
  .replace('"mgApply", "mgFocusBack"];', '"mgApply", "mgFocusBack", "mpsCcy", "mpsFundCcy", "mgSzCcy", "mgSzFundCcy", "mgLegacyCcy", "mgFundCcyFreeze"];');
new Function("require", "fs", "path", "vm", "oldP", "out", mpre + `
  const WS = [{ btc: 1 }, { btc: 0.6, eth: 0.4 }, { tw: 1 }, { txf: 1 }, { tw: 0.4, txf: 0.6 }, { btc: 0.5, tw: 0.5 }, { btc: 0.3, sol: 0.3, tw: 0.2, txf: 0.2 }, { sol: 0.5, tw: 0.5 }];
  const FX = [{ USD: 1, USDT: 1, USDC: 0.999, TWD: 32 }, null], cases = [];
  WS.forEach((ws) => ["USDT", "USDC", "TWD"].forEach((ccy) => FX.forEach((fx) => [1000, 123456.78, 3000000].forEach((fund) => cases.push({ ws, ccy, fx, fund })))));
  out.payload = cases.map((x) => run(world(oldP, { Z, prop: P(x.ws), sizing: { fund: x.fund, fundCcy: x.ccy }, st: { fx: x.fx } }), "JSON.stringify(mpsAmountsPayload(mpsRows()))"));
  out.payloadUsd = run(world(oldP, { Z, prop: P({ btc: 0.5, eth: 0.5 }), sizing: { fund: 11000, fundCcy: "USD" }, st: { fx: { USD: 1, USDT: 1, TWD: 32 } } }), "JSON.stringify(mpsAmountsPayload(mpsRows()))");
  { const co = world(oldP, { Z, prop: P({ btc: 0.5, tw: 0.5 }), sizing: { fund: 5000 }, st: { base: "TWD" } }); run(co, "mgFundCcyFreeze(TR, mgBag())");
    out.legacy4 = [co.G.sizing.fundCcy, run(co, "JSON.stringify(mpsAmountsPayload(mpsRows()))")]; }
`)(require, fs, path, vm, oldP, out);
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("no " + n); };
const sha = (x) => crypto.createHash("sha256").update(x).digest("hex");
out.bodies = Object.fromEntries([["trSendAmounts", oldT], ["trAmountsToSend", oldT], ["trCurrentAmounts", oldT], ["mpsAmountsPayload", oldP], ["mpsConv", oldP], ["mpsSizingClean", oldP]].map(([n, s]) => [n, sha(cutF(s, n))]));
out.source = "int/023 4d8bbac4 shell/renderer/trade.js、portfolio.js(舊 code 跑 tests/check_shell_display_ccy_amounts.js 與 check_shell_mg_fund_unit.js 同一組輸入)";
fs.writeFileSync(path.join(T, "fixtures", "display_ccy_pin_4d8bbac4.json"), JSON.stringify(out) + "\n");
console.log("wrote", out.equityMult.length, out.planMult.length, out.payload.length, Object.keys(out.bodies).length);
