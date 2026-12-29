// 只連一個帳戶時改連別家:統一、群益存在 userData 的那組帳密跟著丟(shell/main.js forgetReplaced;president_local／capital_local savedAt)。
//   綁上的那組:回報連著兩份都沒有它才丟;讀不到、還綁著、剛存好的不丟
//   還在連接的:統一存了帳密還沒選憑證、群益申請憑證到一半 → 不丟
// Run:  node tests/check_shell_tw_replaced.js
const fs = require("fs"), os = require("os"), path = require("path"), EventEmitter = require("events");
const D = require("../shell/daemon"), P = require("../shell/president_local"), L = require("../shell/capital_local");
let red = 0;
const ok = (name, cond, extra) => { console.log((cond ? "ok    " : "FAIL  ") + name + (cond || extra === undefined ? "" : "  " + JSON.stringify(extra))); if (!cond) red++; };

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "tw-replaced-")), T = 1800000000, SECRET = "a".repeat(64);
  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const i = src.indexOf("const REPLACED_AFTER_MS = "), body = src.slice(i, src.indexOf("\nfunction spSync()", i));
  const seal = { available: () => true, encrypt: (v) => Buffer.from("S" + Buffer.from(v).toString("base64")), decrypt: (b) => Buffer.from(String(b).slice(1), "base64").toString() };
  const none = { savedAt: () => null, forget: () => { throw new Error("not this one"); } };
  let answer = { ok: true, result: {} };
  const host = { send: async () => (typeof answer === "function" ? answer() : answer), sealPresident: (o) => P.sealFor(SECRET, o), sealCapital: (o) => L.sealFor(SECRET, o) };
  let n = 0, pick = null;
  const make = (dir) => ({ dir, president: P.createPresident({ userData: dir, home: dir, platform: "win32", seal, host: () => host, pickFile: async () => pick }),
    capital: L.createCapitalLocal({ userData: dir, platform: "win32", seal, host: () => host, pickFile: async () => pick, launchWaitMs: 5,
      run: async () => ({ rc: 0, out: "" }), spawnFn: () => { const c = new EventEmitter(); c.unref = () => {}; return c; }, fetchBuffer: async () => { throw new Error("offline"); } }) });
  // 一台連過 v 的電腦;start 再叫一次 = app 重開(記憶體裡的都沒了,檔還在)
  const rig = (v, win = true, dir = fs.mkdtempSync(path.join(tmp, v + n++))) => {
    const s = make(dir), bin = path.join(dir, v + ".bin"); let report = null;
    const run = new Function("require", "WIN", "president", "capitalLocal", "sinopac", "fubon", "_tradeHost", body + "; return replacedSync;")(
      () => D, win, () => s.president, () => s.capital, () => none, () => none, { status: () => ({ report }) });
    return { ...s, bin, at: (t) => fs.utimesSync(bin, t, t), there: () => fs.existsSync(bin), see: (r) => { report = r; run(); }, reopen: (w = win) => rig(v, w, dir),
      gone: (t) => { for (const x of [t, t + 5]) { report = { reported_at: x, venues: { okx: cred } }; run(); } } };
  };
  const cred = { credentials: true, pair: true, order: true, account: true }, late = T + 300;
  const cert = path.join(tmp, "c.pfx"); fs.writeFileSync(cert, "x");
  const ACCT = "70000011234";
  const bound = { president: async (r) => { r.president.saveCreds({ account: ACCT, password: "pw-1" }); pick = cert; await r.president.pickOther(); answer = { ok: true, result: { env: "live" } };
    return (await r.president.certUse({ source: "picked", caPassword: "ca-1" })).code; },
    capital: async (r) => { answer = { ok: true, result: {} }; return (await r.capital.connect({ id: "A123456789", pw: "pw-1" })).code; } };

  for (const v of ["president", "capital"]) {
    const on = async () => { const r = rig(v), c = await bound[v](r); if (c !== "OK") throw new Error(v + " " + c); r.at(T); return r; };
    const see = (r, t, more) => r.see({ reported_at: t, venues: { okx: cred }, ...more });
    let r = await on(); see(r, late); const one = r.there(); see(r, late); const same = r.there(); see(r, late + 5);
    ok(`1 ${v}:綁著別家的回報連著兩份才丟,同一份看兩次不算`, one && same && !r.there());
    r = await on(); see(r, T - 5); see(r, T + 1); see(r, T + 119); const kept = r.there(); see(r, T + 121); see(r, T + 126);
    ok(`1 ${v}:剛存好、回報還是綁之前的樣子 → 不丟;過了兩分鐘還沒有它才丟`, kept && !r.there());
    r = await on();
    [null, { reported_at: late, error: "x", venues: {} }, { reported_at: late }, { venues: {} }].forEach((x, k) => { r.see(x); if (x && x.reported_at) r.see({ ...x, reported_at: late + 5 + k }); });
    see(r, late + 20, { venues: {}, venues_unread: true }); see(r, late + 25, { venues: {}, venues_unread: true });
    ok(`1 ${v}:讀不到、沒有清單、沒有時間的回報都不算`, r.there());
    see(r, late + 26, { venues: {} }); see(r, late + 31, { venues: {} }); see(r, late + 32, { venues: { okx: { ...cred, pair: false } } }); see(r, late + 37, { venues: { okx: { ...cred, pair: false } } });
    see(r, late + 38, { venues: {} }); see(r, late + 39);
    ok(`1 ${v}:.env 不見(一家都沒有)、別家只填了一半 → 不算被換掉;看到別家綁好了才開始數`, r.there());
    [{ venues: { okx: cred, [v]: cred } }, { venues: { okx: cred, [v + "__a2"]: cred } }, { trade_accounts: [{ id: "okx", bound: true }, { id: v, bound: false }] }]
      .forEach((x, k) => { see(r, late + 40 + k * 20, x); see(r, late + 45 + k * 20, x); });
    ok(`1 ${v}:還綁著(原本的或新增的帳戶)→ 留著`, r.there());
    r = await on(); const again = r.reopen(); again.gone(late); ok(`1 ${v}:app 重開之後也丟得掉之前留下的`, !again.there());
    r = await on(); const mac = r.reopen(false); mac.gone(late); ok(`1 ${v}:不是 Windows → 不碰`, mac.there());
  }

  // 2. 統一:帳密在選憑證之前就先存
  let r = rig("president"); r.president.saveCreds({ account: ACCT, password: "pw-1" }); r.at(T); r.gone(late);
  const mid = r.there(), re = r.reopen(); re.gone(late + 60);
  ok("2 統一:第一次連、存了帳密去申請憑證 → 留著,app 重開也留著", mid && re.there());
  r = rig("president"); await bound.president(r); r = r.reopen(); r.president.saveCreds({ account: ACCT, password: "pw-2" }); r.at(T); r.gone(late); const typing = r.there();
  answer = { ok: true, result: {} }; pick = cert; await r.president.pickOther(); await r.president.certUse({ source: "picked", caPassword: "ca-2" }); r.at(T); r.gone(late + 60);
  ok("2 統一:重連時剛打的帳密,選憑證之前不丟;綁上之後照規則", typing && !r.there());
  r = rig("president"); await bound.president(r); r = r.reopen(); r.president.saveCreds({ account: "70000019999", password: "pw-2" }); r = r.reopen(); r.at(T); r.gone(late);
  ok("2 統一:換帳號打了一半沒做完、後來改連別家 → app 重開後丟掉兩組", !r.there());
  r = rig("president"); await bound.president(r); r.president.saveCreds({ account: ACCT, password: "pw-2" }); answer = { ok: false, error: "ValueError: PFX_PASSWORD: x" };
  await r.president.certUse({ source: "picked", caPassword: "bad" }); r.at(T); r.gone(late);
  ok("2 統一:換憑證沒成功、還原成原本那組之後 → 照規則", !r.there());
  r = rig("president"); await bound.president(r); r.at(T); let during = null; answer = () => { r.at(T); r.gone(late); during = r.there(); return { ok: true, result: {} }; };
  await r.president.certUse({ source: "picked", caPassword: "ca-2" }); ok("2 統一:憑證那一步還沒回來 → 不丟", during === true && r.there());

  // 3. 群益:forget 是關框,丟掉要走 unbound
  r = rig("capital"); await bound.capital(r); r.at(T); pick = cert; await r.capital.pickPfx(); r.gone(late); const open_ = r.there(); r.capital.forget(); r.gone(late + 60);
  ok("3 群益:連接框裡選了檔的時候不丟,關框之後再丟", open_ && !r.there());
  r = rig("capital"); await bound.capital(r); r.at(T); await r.capital.openWizard(); r.gone(late); const wiz = r.there(); r.capital.forget(); r.gone(late + 60);
  ok("3 群益:申請憑證到一半不丟,關框之後再丟", wiz && !r.there());
  r = rig("capital"); await bound.capital(r); r.at(T); during = null; answer = () => { r.at(T); r.gone(late); during = r.there(); return { ok: false, error: "ValueError: BUSY: x" }; };
  await r.capital.connect({ id: null, pw: "pw-2" }); ok("3 群益:換密碼還沒回來 → 不丟", during === true && r.there());
  ok("4 常駐程式起來就跑", /\n    \{ const tm = setInterval\(\(\) => startStep\("replaced", replacedSync\), 30000\)/.test(src));

  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(red ? `\n${red} FAILED` : "\nall passed");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack || e)); process.exit(1); });
