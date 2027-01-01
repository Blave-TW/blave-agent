// 台灣四家券商在多帳戶時的主行程這一側(shell/daemon.js brokerAccount／argsOk、四支 *_local.js、main.js brokerUnbound)。
//   1. 換金鑰:多帳戶帶它自己的帳戶 id,一個帳戶照原本兩個鍵(舊機器認得的形狀);daemon 那道閘只在換金鑰那一步多收 account
//   2. 照帳戶解除:機器拿掉了就丟掉這裡存的那組;平倉後解除的,等回報裡那一家不見了才丟
// 不起 Electron、不連網。跑法:node tests/check_shell_tw_accounts.js
const fs = require("fs"), os = require("os"), path = require("path");
const D = require("../shell/daemon");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const J = JSON.stringify, T = { trusted: true };

(async () => {
  const acct = (id, bound) => ({ id, venue: D.acctVenue(id), bound: bound !== false }), cred = { credentials: true, pair: true };
  for (const v of ["sinopac", "president", "capital", "fubon"]) {
    const by = (r) => D.brokerAccount(r, v);
    ok(`1 ${v}:哪個帳戶是它的`, by({ trade_accounts: [acct("okx__a2"), acct(v)] }) === v && by({ trade_accounts: [acct("okx"), acct(v + "__a3")] }) === v + "__a3"
      && by({ trade_accounts: [acct("okx__a2"), acct(v, false), acct("binance")] }) === null && by({ venues: { [v]: cred } }) === null && by(null) === null
      && by({ venues: { [v]: cred }, config: { allocations: { s1: { [v]: 1 } } } }) === v && by({ venues: { okx: cred }, config: { allocations: { s1: { okx: 1 } } } }) === null);
  }
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tw-acct-")), home = path.join(dir, "home"), dl = path.join(home, "Downloads"); fs.mkdirSync(dl, { recursive: true });
  const pfx = path.join(dl, "c.pfx"); fs.writeFileSync(pfx, "x");
  const seal = { available: () => true, encrypt: (v) => Buffer.from(String(v)), decrypt: (b) => String(b) };
  let report = null; const sent = [];
  const host = { send: async (cmd, args) => { sent.push({ cmd, args }); return { ok: true, result: { cert: {} } }; }, brokerAccount: (v) => D.brokerAccount(report, v),
    sealSinopac: () => "QUJD", sealPresident: () => "QUJD", sealCapital: () => "QUJD", sealFubon: () => "QUJD" };
  const base = { userData: dir, home, seal, host: () => host, platform: "win32", pickFile: async () => pfx };
  const sp = require("../shell/sinopac_local").createSinopac(base), pr = require("../shell/president_local").createPresident(base), ca = require("../shell/capital_local").createCapitalLocal(base), fb = require("../shell/fubon_local").createFubon(base);
  await sp.pick(); pr.saveCreds({ account: "98000012345", password: "pw" }); await pr.pickOther(); await fb.pick();
  const go = {
    sinopac: ["bind", () => sp.bind({ apiKey: "not-a-real-key", secret: "not-a-real-secret", personId: "A123456789", caPassword: "" })],
    president: ["cert", () => pr.certUse({ caPassword: "c", source: "picked" })],
    capital: ["bind", () => ca.connect({ id: "A123456789", pw: "not-real" })],
    fubon: ["bind", () => fb.bind({ apiKey: "not-a-real-key", personId: "A123456789", caPassword: "" })],
  };
  for (const [v, [op, run]] of Object.entries(go)) {
    const one = async (r) => { report = r; sent.length = 0; const out = await run(); return { code: out.code, cmd: (sent[0] || {}).cmd, args: (sent[0] || {}).args }; };
    const many = await one({ trade_accounts: [acct("okx__a2"), acct(v)] }), single = await one({ venues: { [v]: cred } });
    ok(`1 ${v}:多帳戶換金鑰帶自己的帳戶;一個帳戶照原本的形狀`, J(many) === J({ code: "OK", cmd: v + "_local", args: { op, sealed: "QUJD", account: v } })
      && J(single.args) === J({ op, sealed: "QUJD" }), [many, single]);
    delete host.brokerAccount; const old = await one(null); host.brokerAccount = (x) => D.brokerAccount(report, x);
    ok(`1 ${v}:沒有這個函式的宿主照原本的形狀`, J(old.args) === J({ op, sealed: "QUJD" }), old);
    const g = (a) => D.argsOk(v + "_local", a, true), s = "QUJD", adds = v === "sinopac" || v === "fubon";   // 〔新增帳戶〕從這個框進來的只有永豐、富邦
    ok(`1 ${v}:daemon 那道閘——換金鑰多收自己的帳戶${adds ? ",新增收 new" : ",new 擋"},別家的、別的步驟、多的鍵都擋`, g({ op, sealed: s }) && g({ op, sealed: s, account: v }) && g({ op, sealed: s, account: v + "__a2" })
      && g({ op, sealed: s, account: "new" }) === adds && !g({ op, sealed: s, account: "new", x: 1 }) && !g({ op, account: "new" })
      && !["bind", "cert", "secrets", "setup", "probe", "host", "sim_test", "test_order", "start", "stop", "clear_log"].some((o) => o !== op && (g({ op: o, sealed: s, account: "new" }) || g({ op: o, account: "new" }) || g({ op: o, expect: "x", account: "new" })))
      && !g({ op, sealed: s, account: "okx" }) && !g({ op, sealed: s, account: v, x: 1 }) && !g({ op, sealed: s, x: 1 }) && !g({ op, account: v })
      && !g({ op: "secrets", sealed: s, account: v }) && g({ op: "secrets", sealed: s }));
  }
  fs.rmSync(dir, { recursive: true, force: true });

  const main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const fn = (name) => { const i = main.indexOf("function " + name + "("); return main.slice(i, main.indexOf("\n}\n", i) + 2); };
  const rig = () => {
    const got = [], f = (id, k) => () => ({ [k]: () => got.push(id) });
    const m = new Function("require", "sinopac", "president", "capitalLocal", "fubon", "const _forgetWhenGone = {};" + fn("forgetWhenGone") + fn("brokerUnbound") + "return { brokerUnbound, forgetWhenGone, waiting: () => Object.keys(_forgetWhenGone) };")(
      () => D, f("sinopac", "forget"), f("president", "forget"), f("capital", "unbound"), f("fubon", "forget"));
    return { ...m, got };
  };
  for (const v of ["sinopac", "president", "capital", "fubon"]) {
    const a = rig(); a.brokerUnbound("credentials_remove", { account: v }); const b = rig(); b.brokerUnbound("credentials_remove", { account: v + "__a3" });
    ok(`2 ${v}:照帳戶解除成功 → 丟掉存的那組,只丟它自己的`, J(a.got) === J([v]) && J(b.got) === J([v]) && !a.waiting().length, [a.got, b.got]);
    const c = rig(); c.brokerUnbound("close_then_unbind", { account: v, request_id: "r" }); const first = c.got.length; c.forgetWhenGone({ venues: { [v]: cred } }); const held = c.got.length;
    c.forgetWhenGone({ venues: {}, venues_unread: true }); ok(`2 ${v}:這一輪讀不到 .env(venues 是空的)→ 不當成解除,留著`, !c.got.length && c.waiting().length === 1, c.got);
    c.forgetWhenGone({ venues: { okx: cred } });
    ok(`2 ${v}:平倉後解除 → 回報裡還有它就留著,不見了才丟`, first === 0 && held === 0 && J(c.got) === J([v]) && !c.waiting().length, c.got);
    const d = rig(); d.brokerUnbound("close_then_unbind", { account: v }); d.brokerUnbound("credentials_remove", { account: v }); ok(`2 ${v}:停住之後改直接解除 → 丟一次、不再等`, J(d.got) === J([v]) && !d.waiting().length);
  }
  { const a = rig(); a.brokerUnbound("credentials_remove", { account: "okx__a2" }); a.brokerUnbound("credentials_remove", { env: ["sinopac_api_key"] }); a.brokerUnbound("close_then_unbind", { account: "okx" });
    ok("2 別的交易所、單帳戶的形狀:不動", !a.got.length && !a.waiting().length); }
  { const i = main.indexOf('ipcMain.handle("trade-send", ') + 'ipcMain.handle("trade-send", '.length, h = main.slice(i, main.indexOf("\n  });", i) + 4), got = []; let reply = { ok: true, result: "credentials_remove account=sinopac" };
    const run = new Function("fromOurPage", "tradeHost", "minGate", "startStep", "awakeSync", "hlUnbound", "brokerUnbound", "binanceLink", "venueReady", "tm", "uiPrefsPatch", "autostartAuto", "_tradeHost", "require", "let awakeStartAt = 0; return " + h)(
      () => true, () => ({ stopSeq: () => 0, send: async () => reply }), () => ({ ensureFresh: async () => {}, tradeAllowed: () => true }), () => {}, () => {}, () => {}, (c, a) => got.push([c, a.account]),
      () => ({ recheck() {} }), () => false, () => ({ track() {} }), () => {}, () => {}, null, (m) => require("../shell/" + m.slice(2)));
    await run({}, "credentials_remove", { account: "sinopac" }, null, null); await run({}, "close_then_unbind", { account: "sinopac" }, null, null);
    reply = { ok: false, error: "x" }; await run({}, "credentials_remove", { account: "sinopac" }, null, null); await new Promise((r) => setTimeout(r, 5));
    ok("2 trade-send 接上:機器說好才丟,沒解成不丟", J(got) === J([["credentials_remove", "sinopac"], ["close_then_unbind", "sinopac"]]), got); }
  console.log(red ? "FAILED " + red : "ALL PASS"); process.exit(red ? 1 : 0);
})();
