// 富邦本機開通的主行程這一側(shell/fubon_local.js)+ daemon.js 的 fubon_local 那道閘 + 旗標。不起 Electron、不連網、不碰富邦。
//   0. 旗標:跟 runtime 的閘門同開同關;關著時 IPC 只註冊解除連接
//   1. 封裝:跟 runtime/fubon_local.open_sealed 同一組 info／AAD／格式;換一把 secret、別家的密文都打不開
//   2. 存:只經 safeStorage(假的那份)落地;欄位 null = 沿用存著的那一格;畫面拿不回任何值
//   3. bind 封包:api_key／person_id／ca_password／src;沒選檔、壞身分證不送
//   4. 步驟只收四個;會登入的兩步帶 expect;daemon 說 needs_secrets 才補交,30 秒內不重送
//   5. daemon.js:只有主行程(trusted)送得出,ops = runtime LOCAL_OPS;四行解得掉
//   6. 送上雲端:下單走富邦的策略擋下    7. 登入停住的通知:富邦自己的標題,內文照原因
// 跑法:node tests/check_shell_fubon_local.js
const fs = require("fs"), os = require("os"), path = require("path"), crypto = require("crypto");
const S = require("../shell/fubon_local");
const D = require("../shell/daemon");
const SHELL = path.join(__dirname, "..", "shell"), RT = path.join(__dirname, "..", "runtime");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };

(async () => {
  // 0. 旗標
  const mainSrc = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), tradeSrc = fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8");
  const mf = /^const FUBON_LOCAL_ON = (true|false);$/m.exec(mainSrc), tf = /^const FUBON_LOCAL_ON = (true|false);$/m.exec(tradeSrc);
  ok("0 main.js 與 trade.js 的旗標同值;畫面還沒有它之前,主行程是關的", !!mf && (tf ? mf[1] === tf[1] : mf[1] === "false"), [mf && mf[1], tf && tf[1]]);
  { const gm = /^_FUBON_READ = (True|False)$/m.exec(fs.readFileSync(path.join(RT, "venue_traits.py"), "utf8"));
    ok("0 旗標跟 runtime 的可讀開關(venue_traits _FUBON_READ)同開同關;能不能下單是另一個(_FUBON_MODES)", !!gm && !!mf && (mf[1] === "true") === (gm[1] === "True"), gm && gm[1]); }
  { const i = mainSrc.indexOf("  if (FUBON_LOCAL_ON) {\n    const fbDenied"), j = mainSrc.indexOf("\n  }\n", i);
    const inside = i >= 0 && j > i ? mainSrc.slice(i, j) : "", all = [...mainSrc.matchAll(/handle\("(fubon-[a-z-]+)"/g)].map((m) => m[1]);
    ok("0 fubon-* IPC 除了解除連接都在旗標裡註冊", all.length === 6 && all.filter((n) => n !== "fubon-unbind").every((n) => inside.includes('handle("' + n + '"'))
      && !inside.includes('handle("fubon-unbind"'), all);
    const pre = [...fs.readFileSync(path.join(SHELL, "preload.js"), "utf8").matchAll(/invoke\("(fubon-[a-z-]+)"/g)].map((m) => m[1]);
    ok("0 preload 的六支對得上", JSON.stringify(pre.sort()) === JSON.stringify(all.slice().sort()), pre);
    ok("0 補交輪詢也看旗標", /if \(FUBON_LOCAL_ON\) \{ const tm = setInterval\(\(\) => startStep\("fubon", fbSync\), 5000\)/.test(mainSrc)); }
  { const msg = (l) => { const m = /msgid "priv\.c\.feat\.27"\nmsgstr "([^"]+)"/.exec(fs.readFileSync(path.join(SHELL, "i18n", l + ".po"), "utf8")); return m && m[1]; }, on = !!mf && mf[1] === "true";
    ok("0 隱私清單第 27 條:四家通用不點名;旗標翻開時要換成有「沒過的原因類別」那句(字在 .po 的註解)", msg("zh") === (on ? "連接期貨商時，記哪一家、走到哪一步、沒過的原因類別，不含帳號、密碼與憑證" : "連接期貨商時，記哪一家、走到哪一步，不含帳號、密碼與憑證")
      && msg("en") === (on ? "Connecting a futures broker: which one, which step, and why it failed, never account, password or certificate" : "Connecting a futures broker: which one and which step you reached, never account, password or certificate")
      && /\["feat", (2[7-9]|[3-9]\d)\]/.test(fs.readFileSync(path.join(SHELL, "renderer", "app.js"), "utf8")), [on, msg("zh"), msg("en")]); }
  ok("0 打包清單有 fubon_local.js", /"fubon_local\.js"/.test(fs.readFileSync(path.join(SHELL, "electron-builder.config.js"), "utf8")));
  ok("0 富邦的網域整個不給 agent 的瀏覽器", ["fbs.com.tw", "fubon.com"].every((h) => require("../shell/browser/policy").BROKERS.includes(h)));

  // 1. 封裝(= runtime/fubon_local.py 的常數)
  const rt = fs.readFileSync(path.join(RT, "fubon_local.py"), "utf8");
  const pyOps = /^LOCAL_OPS = \(([^)]*)\)/m.exec(rt), pyInfo = /^_SEAL_INFO = b"([^"]+)"/m.exec(rt), pyAad = /^_SEAL_AAD = b"([^"]+)"/m.exec(rt);
  ok("1 info／AAD 跟 runtime 同一組", !!pyInfo && !!pyAad && pyInfo[1] === "fubon-local-seal-v1" && pyAad[1] === "fubon-local-v1");
  ok("1 ops 跟 runtime LOCAL_OPS 同一組、同順序", !!pyOps && JSON.stringify([...pyOps[1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1])) === JSON.stringify(S.OPS), pyOps && pyOps[1]);
  const SECRET = "s".repeat(64);
  const open = (blob, secret) => {
    const raw = Buffer.from(blob, "base64"), key = crypto.createHmac("sha256", secret).update("fubon-local-seal-v1").digest();
    const d = crypto.createDecipheriv("aes-256-gcm", key, raw.subarray(0, 12)); d.setAAD(Buffer.from("fubon-local-v1"));
    d.setAuthTag(raw.subarray(raw.length - 16));
    return JSON.parse(Buffer.concat([d.update(raw.subarray(12, raw.length - 16)), d.final()]).toString("utf8"));
  };
  const blob = S.sealFor(SECRET, { api_key: "not-a-real-key" });
  ok("1 同一把 secret 打得開", open(blob, SECRET).api_key === "not-a-real-key");
  let other = null; try { open(blob, "t".repeat(64)); } catch (_) { other = "refused"; }
  ok("1 換一把 secret 打不開", other === "refused");
  const theirs = ["president_local", "sinopac_local"].map((m) => { try { open(require("../shell/" + m).sealFor(SECRET, { a: 1 }), SECRET); return "opened"; } catch (_) { return "refused"; } });
  ok("1 統一、永豐的密文在這裡打不開", theirs.join() === "refused,refused");
  ok("1 密文裡沒有明文", !Buffer.from(blob, "base64").toString("latin1").includes("not-a-real-key"));

  // 2–4. 主行程
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "fb-local-")), ud = path.join(tmp, "ud");
  const pfx = path.join(tmp, "Downloads", "A123456789.pfx"); fs.mkdirSync(path.dirname(pfx), { recursive: true }); fs.writeFileSync(pfx, "not a real pfx");
  const fakeSeal = { available: () => true, encrypt: (v) => Buffer.from("SEALED:" + Buffer.from(v).toString("base64")), decrypt: (b) => Buffer.from(String(b).slice(7), "base64").toString() };
  const sent = []; let reply = { ok: true, result: { cert: { not_after: "2028-10-15T15:59:59Z" } } }, now = 1000000;
  const host = { send: async (cmd, args, o) => { sent.push({ cmd, args, o }); return reply; }, sealFubon: (obj) => S.sealFor(SECRET, obj) };
  let pickRet = pfx;
  const sp = S.createFubon({ userData: ud, seal: fakeSeal, host: () => host, pickFile: async () => pickRet, now: () => now });
  const K = "not-a-real-api-key", ID = "A123456789";
  ok("3 沒選檔不送", (await sp.bind({ apiKey: K, personId: ID, caPassword: "" })).code === "NO_PFX" && sent.length === 0);
  pickRet = path.join(tmp, "x.txt");
  ok("3 選到的不是憑證檔 → PFX_INVALID", (await sp.pick()).code === "PFX_INVALID");
  // Mac 匯出的是 .p12;副檔名大小寫都收,選了之後送出去的就是那個檔
  for (const name of ["A123456789.p12", "B.P12", "C.PFX"]) {
    const f = path.join(tmp, "Downloads", name), box = S.createFubon({ userData: path.join(tmp, "ud-" + name), seal: fakeSeal, host: () => host, pickFile: async () => f }); fs.writeFileSync(f, "x");
    const picked = await box.pick(), bound = await box.bind({ apiKey: K, personId: ID, caPassword: "" }), last = sent.pop();
    ok("3 " + name + " 選得到,送出後存起來", picked.code === "OK" && bound.code === "OK" && box.info().saved === true && open(last.args.sealed, SECRET).src === f, [picked, bound]);
  }
  for (const name of ["A.p12.txt", "Ap12", "A.p7b"]) { pickRet = path.join(tmp, "Downloads", name); fs.writeFileSync(pickRet, "x"); ok("3 " + name + " 不收", (await sp.pick()).code === "PFX_INVALID"); }
  const mainJs = fs.readFileSync(path.join(__dirname, "../shell/main.js"), "utf8"), at = mainJs.indexOf('require("./fubon_local").createFubon(');
  ok("3 開檔框兩種副檔名都能選", at > 0 && /extensions: \["pfx", "p12"\]/.test(mainJs.slice(at, mainJs.indexOf("return _fubon;", at))));
  pickRet = null;
  ok("3 取消 → CANCELED", (await sp.pick()).code === "CANCELED");
  pickRet = pfx;
  ok("3 選 .pfx → OK,畫面只知道選了", (await sp.pick()).code === "OK" && JSON.stringify(sp.info()) === JSON.stringify({ saved: false, picked: true, caSeparate: false }));
  ok("3 壞身分證不送", (await sp.bind({ apiKey: K, personId: "A12345", caPassword: "" })).code === "BAD_ID" && sent.length === 0);
  ok("3 金鑰帶空白不送", (await sp.bind({ apiKey: "a b", personId: ID, caPassword: "" })).code === "BAD_KEY" && sent.length === 0);
  reply = { ok: false, error: "Refused: PFX_PASSWORD: the certificate password does not open this file" };
  const bad = await sp.bind({ apiKey: K, personId: "a123456789", caPassword: "" });
  ok("2 機器打不開憑證 → PFX_PASSWORD,什麼都沒存", bad.code === "PFX_PASSWORD" && !fs.existsSync(path.join(ud, "fubon.bin")));
  const b0 = open(sent[0].args.sealed, SECRET);
  ok("3 bind 封包:身分證轉大寫、一格 = ca_password \"\"、src 是選的那個檔;只有主行程送(trusted)",
    sent[0].cmd === "fubon_local" && sent[0].args.op === "bind" && Object.keys(sent[0].args).sort().join() === "op,sealed" && sent[0].o.trusted === true
    && JSON.stringify(b0) === JSON.stringify({ api_key: K, person_id: ID, ca_password: "", src: pfx }), b0);
  reply = { ok: true, result: { cert: { not_after: "2028-10-15T15:59:59Z" } } };
  const good = await sp.bind({ apiKey: K, personId: ID, caPassword: "" });
  ok("2 過了才存、回到期日", good.code === "OK" && good.notAfter === "2028-10-15T15:59:59Z" && fs.existsSync(path.join(ud, "fubon.bin")));
  const disk = fs.readFileSync(path.join(ud, "fubon.bin"), "utf8");
  ok("2 檔裡沒有明文", !disk.includes(K) && !disk.includes(ID));
  ok("2 畫面拿得到的沒有值", JSON.stringify(sp.info()) === JSON.stringify({ saved: true, picked: true, caSeparate: false }));
  sent.length = 0;
  await sp.bind({ apiKey: "not-a-real-key-2", personId: null, caPassword: null });
  const b1 = open(sent[0].args.sealed, SECRET);
  ok("2 〔改金鑰〕:身分證與憑證密碼 null = 沿用存著的", b1.person_id === ID && b1.ca_password === "" && b1.api_key === "not-a-real-key-2" && sp._load().api_key === "not-a-real-key-2");
  ok("3 〔改金鑰〕這一包帶著這次選的檔", b1.src === pfx);
  sp.closeBox(); sent.length = 0;
  ok("2 關框丟掉這次選的檔,存著的那組不動", sp.info().picked === false && sp.info().saved === true);
  await sp.bind({ apiKey: "not-a-real-key-3", personId: null, caPassword: null });
  ok("3 沒選檔、存過 → bind 不帶 src(機器沿用存著的那張,不必重選)", sent.length === 1 && !("src" in open(sent[0].args.sealed, SECRET)));
  reply = { ok: false, error: "Refused: NO_CERT: no certificate stored on this computer — choose the certificate file" };
  ok("3 機器上沒有那張 → NO_CERT", (await sp.bind({ apiKey: K, personId: null, caPassword: null })).code === "NO_CERT");
  reply = { ok: false, error: "Refused: PFX_EXPIRED: not_after 2026-01-31T15:59:59Z" };
  ok("3 過期:回條的日期帶回畫面", JSON.stringify(await sp.bind({ apiKey: K, personId: null, caPassword: null })) === JSON.stringify({ code: "PFX_EXPIRED", notAfter: "2026-01-31T15:59:59Z" }));
  reply = { ok: true, result: { cert: { not_after: "2028-10-15T15:59:59Z" } } };

  // 3b. 〔新增帳戶〕
  { const ud2 = path.join(tmp, "ud-add"), at = { own: null }, h2 = Object.assign({ brokerAccount: () => at.own }, host), s2 = S.createFubon({ userData: ud2, seal: fakeSeal, host: () => h2, pickFile: async () => pfx });
    const go = async (o) => { sent.length = 0; await s2.pick(); const r = await s2.bind(Object.assign({ apiKey: K, personId: ID, caPassword: "" }, o)); return [r, sent[0].args.account]; };
    reply = { ok: true, result: { cert: { not_after: "2028-10-15T15:59:59Z" }, account: "fubon__a2" } };
    const [r1, a1] = await go({ add: true });
    ok("3 〔新增帳戶〕:帶 account \"new\",回條的帳戶 id 帶回畫面", a1 === "new" && r1.code === "OK" && r1.account === "fubon__a2" && Object.keys(sent[0].args).sort().join() === "account,op,sealed", [r1, a1]);
    ok("3 一般連接、add 不是 true:不帶 account", (await go({}))[1] === undefined && (await go({ add: "new" }))[1] === undefined && (await go({ add: 1 }))[1] === undefined);
    at.own = "fubon__a2"; const [, a2] = await go({ add: true });
    ok("3 上一次其實加好了(回條沒等到)再按一次:照它自己的帳戶送,不再加一個", a2 === "fubon__a2", a2);
    at.own = null; reply = { ok: false, error: "Refused: ONE_PER_MACHINE: fubon__a2" };
    ok("3 被拒收:只回代號", JSON.stringify((await go({ add: true }))[0]) === JSON.stringify({ code: "ONE_PER_MACHINE" }));
    reply = { ok: true, result: { cert: { not_after: "2028-10-15T15:59:59Z" } } };
    ok("3 主行程只認 true", /add: !!a && a\.add === true \}\)/.test(mainSrc.slice(mainSrc.indexOf('handle("fubon-bind"'), mainSrc.indexOf('handle("fubon-step"')))); }

  // 4. 步驟與補交
  sent.length = 0; reply = { ok: false, error: "UNKNOWN_RESULT" };
  ok("4 長步驟回條等不到 = SENT;會登入的步驟帶 expect = 存著的那組", (await sp.step("probe")).code === "SENT" && sent[0].args.op === "probe"
    && JSON.stringify(Object.keys(sent[0].args).sort()) === JSON.stringify(["expect", "op"])
    && JSON.stringify(open(sent[0].args.expect, SECRET)) === JSON.stringify({ api_key: "not-a-real-key-3", person_id: ID, ca_password: "" }));
  sent.length = 0; await sp.step("setup");
  ok("4 setup 不登入、不帶 expect", JSON.stringify(sent[0].args) === JSON.stringify({ op: "setup" }));
  ok("4 LOGIN_OPS = probe／start(= runtime _LOGIN_OPS)", JSON.stringify(S.LOGIN_OPS) === JSON.stringify(["probe", "start"])
    && /^_LOGIN_OPS = \("probe", "start"\)$/m.test(fs.readFileSync(path.join(RT, "fubon_local.py"), "utf8")));
  sent.length = 0; await sp.step("probe");
  ok("4 bind／secrets／stop 不走 step", (await sp.step("bind")).code === "BAD_ARGS" && (await sp.step("secrets")).code === "BAD_ARGS" && (await sp.step("stop")).code === "BAD_ARGS" && sent.length === 1);
  reply = { ok: false, error: "Refused: WORKER_RUNNING: the 富邦 worker is logged in" };
  ok("4 機器的錯只回代號", JSON.stringify(await sp.step("probe")) === JSON.stringify({ code: "WORKER_RUNNING" }));
  sent.length = 0; reply = { ok: true, result: { secrets: "ok" } };
  const rep = (needs) => ({ fubon_local: { secrets: !needs, needs_secrets: needs, worker_running: false } });
  ok("4 needs_secrets false / 舊 runtime 沒那一欄 → 不補交", (await sp.resync(rep(false))) === null && (await sp.resync({ venues: { fubon: { credentials: true } } })) === null
    && (await sp.resync({ fubon_local: { secrets: false } })) === null && sent.length === 0);
  const r1 = await sp.resync(rep(true));
  ok("4 daemon 剛起來 → 補交 secrets(沒有 src)", r1 && r1.code === "OK" && sent[0].args.op === "secrets" && !("src" in open(sent[0].args.sealed, SECRET)));
  ok("4 30 秒內不重送", (await sp.resync(rep(true))) === null && sent.length === 1);
  now += 30000;
  ok("4 30 秒後再送", (await sp.resync(rep(true))) !== null && sent.length === 2);
  sp.forget();
  ok("2 forget 刪掉存的那組", !fs.existsSync(path.join(ud, "fubon.bin")) && sp.info().saved === false);
  const noSeal = S.createFubon({ userData: path.join(tmp, "ud2"), seal: { available: () => false }, host: () => host, pickFile: async () => pfx });
  await noSeal.pick();
  ok("2 加密儲存不能用 → NO_SEAL,不送不存", (await noSeal.bind({ apiKey: K, personId: ID, caPassword: "" })).code === "NO_SEAL" && !fs.existsSync(path.join(tmp, "ud2", "fubon.bin")));

  // 4b. 只連一個帳戶時改連別家(main.js forgetReplaced):存著的那組跟著丟;永豐同一支函式
  { const i = mainSrc.indexOf("const REPLACED_AFTER_MS = "), body = mainSrc.slice(i, mainSrc.indexOf("\nfunction spSync()", i));
    const seal = fakeSeal, T = 1800000000;
    const mk = { fubon: (d) => S.createFubon({ userData: d, seal, host: () => null, pickFile: async () => pfx }),
      sinopac: (d) => require("../shell/sinopac_local").createSinopac({ userData: d, seal, host: () => null, pickFile: async () => pfx }) };
    for (const v of ["fubon", "sinopac"]) {
      const cred = { credentials: true, pair: true, order: true, account: true };
      const rig = () => { const d = fs.mkdtempSync(path.join(tmp, v + "-")), bin = path.join(d, v + ".bin"), store = mk[v](d);
        const save = (at) => { fs.writeFileSync(bin, "x"); fs.utimesSync(bin, at, at); };
        const stores = { fubon: mk.fubon(d), sinopac: mk.sinopac(d), [v]: store }; let report = null;
        const m = new Function("require", "sinopac", "fubon", "WIN", "_tradeHost", body + "; return { replacedSync, forgetReplaced };")(() => D, () => stores.sinopac, () => stores.fubon, false, { status: () => ({ report }) });
        save(T); return { store, save, there: () => fs.existsSync(bin), see: (r) => { report = r; m.replacedSync(); } }; };
      const gone = (at, more) => ({ reported_at: at, venues: { okx: cred }, ...more });
      const a = rig(); a.see(gone(T + 300)); const one = a.there(); a.see(gone(T + 300)); const same = a.there(); a.see(gone(T + 305));
      ok(`4b ${v}:綁著別家的回報連著兩份才丟,同一份看兩次不算`, one && same && !a.there());
      const b = rig(); b.see(gone(T - 5)); b.see(gone(T + 1)); b.see(gone(T + 119)); const kept = b.there(); b.see(gone(T + 121)); b.see(gone(T + 126));
      ok(`4b ${v}:剛存好、回報還是綁之前的樣子 → 不丟;過了兩分鐘還沒有它才丟`, kept && !b.there());
      const c = rig(); c.see(gone(T + 300)); c.save(T + 302); c.see(gone(T + 305)); c.see(gone(T + 310)); ok(`4b ${v}:中間又存了一次 → 重新算`, c.there());
      const e = rig(), n = T + 300;
      [null, { reported_at: n, error: "x" }, { reported_at: n, venues: {}, error: "x" }, { reported_at: n }, gone(n, { venues: {}, venues_unread: true }), { venues: {} }].forEach((r, k) => { e.see(r); if (r && r.reported_at) e.see({ ...r, reported_at: n + 5 + k }); });
      ok(`4b ${v}:讀不到、沒有清單、沒有時間的回報都不算`, e.there());
      { const h = rig(), half = { okx: { ...cred, pair: false } }; [{}, {}, half, half, {}].forEach((x, k) => h.see(gone(n + k * 5, { venues: x }))); h.see(gone(n + 40));
        ok(`4b ${v}:.env 不見(一家都沒有)、別家只填了一半 → 不算被換掉;看到別家綁好了才開始數`, h.there()); }
      const f = rig(); [{ [v]: cred }, { [v + "__a2"]: cred }].forEach((x, k) => { f.see(gone(n + k * 20, { venues: { okx: cred, ...x } })); f.see(gone(n + k * 20 + 5, { venues: { okx: cred, ...x } })); });
      f.see(gone(n + 60, { trade_accounts: [{ id: "okx", bound: true }, { id: v + "__a2", bound: true }] })); f.see(gone(n + 65, { trade_accounts: [{ id: v, bound: false }] }));
      ok(`4b ${v}:還綁著(原本的或新增的帳戶)→ 留著`, f.there());
      f.see(gone(n + 70)); f.see(gone(n + 75, { venues: { [v]: cred } })); f.see(gone(n + 80)); ok(`4b ${v}:不見了一份又回來 → 重新數`, f.there());
      const g = rig(); await g.store.pick(); g.see(gone(n)); g.see(gone(n + 5)); const open_ = g.there(); g.store.closeBox(); g.see(gone(n + 10)); g.see(gone(n + 15));
      ok(`4b ${v}:連接框裡剛選好檔的時候不清,關框之後再清`, open_ && !g.there()); }
    ok("4b 常駐程式起來就跑,不看旗標", /\n    \{ const tm = setInterval\(\(\) => startStep\("replaced", replacedSync\), 30000\)/.test(mainSrc)); }

  // 5. daemon.js
  const sealed = S.sealFor(SECRET, { a: 1 });
  ok("5 fubon_local 只有主行程送得出", D.MAIN_ONLY_COMMANDS.has("fubon_local") && !D.UI_COMMANDS.has("fubon_local"));
  ok("5 bind／secrets 帶密文才收;其餘只收 {op}", D.argsOk("fubon_local", { op: "bind", sealed }, true) === true && D.argsOk("fubon_local", { op: "secrets", sealed }, true) === true
    && ["setup", "clear_log", "stop"].every((op) => D.argsOk("fubon_local", { op }, true) === true)
    && ["probe", "start"].every((op) => D.argsOk("fubon_local", { op, expect: sealed }, true) === true && D.argsOk("fubon_local", { op }, true) === false
      && D.argsOk("fubon_local", { op, expect: "not base64!" }, true) === false)
    && D.argsOk("fubon_local", { op: "bind" }, true) === false && D.argsOk("fubon_local", { op: "probe", x: 1 }, true) === false
    && D.argsOk("fubon_local", { op: "nope" }, true) === false && D.argsOk("fubon_local", { op: "bind", sealed: "not base64!" }, true) === false);
  { const b = (account, op) => D.argsOk("fubon_local", { op: op || "bind", sealed, account }, true);
    ok("5 存金鑰那一步帶帳戶:只收 \"new\" 與富邦自己的 id,一個字不差", b("new") === true && b("fubon") === true && b("fubon__a2") === true
      && ["New", "NEW", "new ", " new", "", "new__a2", "okx", "okx__a2", "fubon__A2", "../x", ["new"], { a: 1 }, null, true, 1].every((x) => b(x) === false));
    ok("5 …別的步驟、多一個鍵、不是主行程送的:不收", b("new", "secrets") === false && D.argsOk("fubon_local", { op: "start", expect: sealed, account: "new" }, true) === false && D.argsOk("fubon_local", { op: "setup", account: "new" }, true) === false
      && D.argsOk("fubon_local", { op: "bind", sealed, account: "new", name: "x" }, true) === false && !D.UI_COMMANDS.has("fubon_local"));
    const other = (cmd, op) => ["new", cmd.split("_")[0]].map((account) => D.argsOk(cmd, { op, sealed, account }, true)).join();
    ok("5 …還不能從〔新增帳戶〕加的券商(群益、統一):換金鑰照收,\"new\" 不收", other("capital_local", "bind") === "false,true" && other("president_local", "cert") === "false,true", [other("capital_local", "bind"), other("president_local", "cert")]); }
  ok("5 解除連接:機器寫的四行都拿得掉", D.argsOk("credentials_remove", { env: D.FUBON_ENV.map((k) => k.toLowerCase()) }) === true && D.FUBON_ENV.length === 4);
  const svc = fs.readFileSync(path.join(RT, "fubon_service.py"), "utf8"), be = /def bound_env[\s\S]*?return \{([\s\S]*?)\}\n/.exec(svc);
  const names = be ? [...be[1].matchAll(/"(fubon_[a-z_]+)"/g)].map((m) => m[1].toUpperCase()).sort() : [];
  ok("5 FUBON_ENV = runtime fubon_service.bound_env 寫的那幾行", JSON.stringify(names) === JSON.stringify(D.FUBON_ENV.slice().sort()), names);
  // 6. 送上雲端:下單走富邦的擋下(主行程的兩道:開框前、真的送之前)
  { const cut = (a, b) => { const i = mainSrc.indexOf(a), j = mainSrc.indexOf(b, i); return i >= 0 && j > i ? mainSrc.slice(i, j) : ""; };
    const ws = path.join(tmp, "ws"); fs.mkdirSync(path.join(ws, "manager"), { recursive: true });
    const cfg = path.join(ws, "manager", "portfolio_config.json"), H = {}; let uses = false, sentUp = 0;
    const src = cut("function routedTo(name)", "\n/* 還原的背景重跑") + "\n" + cut("  const xfDenied = {", "  // 用到這台電腦的手動資料") + cut("  const xfUserDataRefusal", '  handle("transfer-down"');
    new Function("require", "fs", "path", "WS", "handle", "cloudHandoffOn", "xfUsesUserData", "ownedSend", "stratDataSources", "tm", "cloudHost", src)(
      (m) => (m === "./transfer" ? { NAME_RE: /^[A-Za-z0-9_-]{1,64}$/, up: async () => { sentUp++; return { ok: false }; } } : m === "./daemon" ? D : m === "./cloudcmd" ? { REQUEST_ID_RE: /^x$/ } : {}),
      fs, path, ws, (n, f) => { H[n] = f; }, () => true, () => uses, () => null, () => [], () => ({ track() {} }), () => ({ start() {}, refresh: async () => {} }));
    const chk = H["transfer-up-check"], up = H["transfer-up"], put = (o) => fs.writeFileSync(cfg, typeof o === "string" ? o : JSON.stringify(o));
    ok("6 沒設過下單 → 不擋", chk(null, "txf_a").ok === true);
    put({ exchanges: { txf_a: "fubon", txf_b: "sinopac", txf_c: "fubon__a2", btc: "okx" } });
    ok("6 走富邦的(含新增的那個帳戶)開框前就擋,代號 USES_LOCAL_BROKER", ["txf_a", "txf_c"].every((n) => { const r = chk(null, n); return r.ok === false && r.error === "USES_LOCAL_BROKER" && r.kind === "local"; }));
    ok("6 框開著才改成富邦的,送之前也擋、什麼都沒送", (await up(null, "txf_a", null, null, null)).error === "USES_LOCAL_BROKER" && sentUp === 0);
    ok("6 別家不擋", ["txf_b", "btc", "nope", "constructor"].every((n) => chk(null, n).ok === true) && (await up(null, "txf_b", null, null, null)).ok === false && sentUp === 1);
    // 多帳戶:錢放在哪幾個帳戶看 allocations;exchanges 只記原本那個帳戶
    put({ exchanges: { a: "okx", b: "", c: "fubon", d: "fubon", e: "okx", f: "fubon", g: "okx" }, amounts: { a: 0, b: 0, c: 0, d: 50, e: 100, f: 0, g: 100 },
      allocations: { a: { okx: 0, fubon__a2: 100 }, b: { fubon__a2: 1 }, c: { okx__a2: 100 }, d: { fubon: 50, okx__a2: 100 }, e: { okx: 100, fubon__a2: 0 }, f: { fubon: 0, okx__a2: 0 }, g: null } });
    const blocked = (n) => chk(null, n).error === "USES_LOCAL_BROKER";
    ok("6 多帳戶:錢有放在富邦的擋(新增的帳戶、原本的帳戶、跟別家一起);都沒放錢的照 exchanges", ["a", "b", "d", "f"].every(blocked), ["a", "b", "d", "f"].filter((n) => !blocked(n)));
    ok("6 多帳戶:錢只放在別家的不擋(富邦那格是 0 也不擋)", ["c", "e", "g"].every((n) => chk(null, n).ok === true), ["c", "e", "g"].filter(blocked));
    uses = true; ok("6 手動資料那句照舊、排前面", chk(null, "txf_a").error === "USES_USERDATA"); uses = false;
    put("{ half"); ok("6 設定檔讀不懂 → 不擋(搬的是策略檔,雲端那邊沒有路由)", chk(null, "txf_a").ok === true); }
  // 7. 登入停住的通知:標題是富邦的;內文照原因各一句,跟不提券商的通用句、跟彼此都不同
  { const src = (n) => fs.readFileSync(path.join(__dirname, "..", "lib", n), "utf8"), w = src("fubon_worker.py");
    const why = new Set([...w.matchAll(/raise LoginError\([^\n]*(?:\n[^\n]*)?"([A-Z_]+)"\)/g)].map((m) => m[1]).concat([...w.matchAll(/_login_stopped\([^\n]*, "([A-Z_]+)"\)/g)].map((m) => m[1]), ["UNKNOWN"]));
    const a = mainSrc.indexOf("let tmLabels = {"), lab = new Function("MENU_EN", "WIN", mainSrc.slice(a, mainSrc.indexOf(" };\n", a) + 3) + " return tmLabels;")({}, false), N = "ev_venue_login_blocked_fubon_n_";
    ok("7 worker 停住的每一種原因都在 tmLabels 裡(畫面交來的字只收表上有的鍵,少一個那句就到不了通知)", why.size === 9 && [...why].every((k) => lab[N + k])
      && Object.keys(lab).filter((k) => k.indexOf(N) === 0).length === why.size, [...why]);
    const said = [...why].map((k) => lab[N + k]);
    ok("7 內文每一種都不同、都不是通用句、不提別家", new Set(said).size === why.size && said.every((x) => x !== lab.ev_venue_login_blocked_n && /Press Sign In Again on the auto-trading page\.$/.test(x) && !/President|SinoPac|Capital/.test(x)));
    const pick = /\n      : fubon \? (tmLabels\[[^\n]+)\n/.exec(mainSrc), note = pick && new Function("tmLabels", "e", "return " + pick[1]);
    ok("7 照事件的 reason 取內文;沒帶、沒列到的當原因不明", !!note && [...why].every((k) => note(lab, { payload: { reason: k } }) === lab[N + k]) && note(lab, { payload: {} }) === lab[N + "UNKNOWN"] && note(lab, { payload: { reason: "X" } }) === lab[N + "UNKNOWN"]);
    ok("7 標題", /^Fubon/.test(lab.ev_venue_login_blocked_fubon) && /: capital \? "_capital" : fubon \? "_fubon"/.test(mainSrc));
    const rv = /^const remVenue = ([\s\S]*?);\n/m.exec(mainSrc);
    ok("7 重複提醒的 {venue} 寫短名", !!rv && new Function("tmLabels", "TT", "return " + rv[1])({ brokerFubon: "富邦" }, require("../shell/traytext"))("fubon") === "富邦"); }
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
