// 統一本機開通的主行程這一側(shell/president_local.js)+ daemon.js 的 president_local 那道閘。不起 Electron、不連網、不碰統一。
//   1. 封裝:sealFor 用 daemon secret 衍生的 AES-GCM,換一把 secret 打不開;密文裡找不到明文
//   2. 存:帳密只經 safeStorage(假的那份)落地,檔裡沒有明文;壞帳號 / 有換行的密碼不存;換帳號就丟掉舊的憑證密碼
//   3. 找憑證:只看 PSCCA 那一層的 .pfx(子資料夾、連結、別的副檔名不算),回給畫面的只有張數 / 到期日 / 時間,沒有檔名
//   4. 選好憑證:送 president_local cert,封包裡是存著的帳密 + 這次的憑證密碼 + 那張的路徑、live=true;成功才存憑證密碼
//   5. daemon 剛起來(secrets=false)才補交,30 秒內不重送;.env 沒綁統一不送
//   6. 憑證e總管:指紋認得、或簽章 Valid 且主體四欄全等才開,啟動時檔案還被驗證行程握著;別家、沒簽、逾時、驗不了 → HASH;
//      錯誤頁、跳出統一網域、太大 → DOWNLOAD;不是 Windows 不做
//   7. daemon.js:president_local 只有主行程(trusted)送得出,形狀不對擋;renderer 解得了統一的五行
//   8. 部位口數;測試段 host(信上網址 / 切正式)與存下的環境、test_order
// 跑法:node tests/check_shell_president_local.js
const fs = require("fs"), os = require("os"), path = require("path"), crypto = require("crypto");
const P = require("../shell/president_local");
const D = require("../shell/daemon");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "pres-local-")), ud = path.join(tmp, "ud"), home = path.join(tmp, "home");
  fs.mkdirSync(path.join(home, "PSCCA", "sub"), { recursive: true });
  const SECRET = "a".repeat(64);
  // 1. 封裝
  const open = (blob, secret) => {
    const raw = Buffer.from(blob, "base64"), key = crypto.createHmac("sha256", secret).update("president-local-seal-v1").digest();
    const d = crypto.createDecipheriv("aes-256-gcm", key, raw.subarray(0, 12)); d.setAAD(Buffer.from("president-local-v1"));
    d.setAuthTag(raw.subarray(raw.length - 16));
    return JSON.parse(Buffer.concat([d.update(raw.subarray(12, raw.length - 16)), d.final()]).toString("utf8"));
  };
  const blob = P.sealFor(SECRET, { password: "trade-pw-123" });
  ok("1 封裝:同一把 secret 打得開", open(blob, SECRET).password === "trade-pw-123");
  let other = null; try { open(blob, "b".repeat(64)); } catch (_) { other = "refused"; }
  ok("1 換一把 secret 打不開", other === "refused");
  ok("1 密文裡沒有明文", !Buffer.from(blob, "base64").toString("latin1").includes("trade-pw-123"));

  // 2. 存
  const fakeSeal = { available: () => true, encrypt: (v) => Buffer.from("SEALED:" + Buffer.from(v).toString("base64")), decrypt: (b) => Buffer.from(String(b).slice(7), "base64").toString() };
  const sent = [];
  let reply = { ok: true, result: { cert: { not_after: "2027-09-30T00:00:00Z" } } };
  const host = { send: async (cmd, args, o) => { sent.push({ cmd, args, o }); return reply; }, sealPresident: (obj) => P.sealFor(SECRET, obj) };
  const opened = [];
  let pickRet = null;
  const pres = P.createPresident({ userData: ud, home, platform: "win32", seal: fakeSeal, host: () => host, pickFile: async () => pickRet,
    openExternal: (u) => opened.push(u) });
  ok("2 壞帳號不存", pres.saveCreds({ account: "1234", password: "x" }).code === "BAD_ACCOUNT" && !fs.existsSync(path.join(ud, "president.bin")));
  ok("2 有換行的密碼不存", pres.saveCreds({ account: "70000011234", password: "a\nb" }).code === "BAD_PW");
  ok("2 存:只經 safeStorage", pres.saveCreds({ account: "70000011234", password: "trade-pw-123" }).code === "OK"
    && !fs.readFileSync(path.join(ud, "president.bin"), "utf8").includes("trade-pw-123"));
  ok("2 新帳號從測試環境開始(live=false)", pres._load().live === false);
  ok("2 畫面拿得到的只有帳號與狀態", JSON.stringify(pres.info()) === JSON.stringify({ saved: true, account: "70000011234", certSaved: false, rebindNeeded: true, windows: true, pickedOther: false }));
  const noSeal = P.createPresident({ userData: path.join(tmp, "ud2"), home, platform: "win32", seal: { available: () => false }, host: () => host, pickFile: async () => null });
  ok("2 加密儲存不能用 → NO_SEAL,不落地", noSeal.saveCreds({ account: "70000011234", password: "x" }).code === "NO_SEAL" && !fs.existsSync(path.join(tmp, "ud2", "president.bin")));

  // 3. 找憑證
  const name1 = "PSC_A123456789_20270930.pfx", name2 = "PSC_A123456789_20260101.pfx";
  fs.writeFileSync(path.join(home, "PSCCA", name2), "old"); fs.utimesSync(path.join(home, "PSCCA", name2), new Date(2000, 1, 1), new Date(2000, 1, 1));
  fs.writeFileSync(path.join(home, "PSCCA", name1), "new");
  fs.writeFileSync(path.join(home, "PSCCA", "readme.txt"), "x"); fs.writeFileSync(path.join(home, "PSCCA", "sub", "deep.pfx"), "x");
  try { fs.symlinkSync(path.join(home, "PSCCA", name1), path.join(home, "PSCCA", "link.pfx")); } catch (_) { }
  const sc = pres.scan();
  ok("3 只算那一層的 .pfx(子資料夾、連結、別的副檔名不算)", sc.code === "OK" && sc.found === 2, sc);
  ok("3 最新那張的到期日(讀檔名尾的 8 碼)", sc.expiry === "2027/09/30", sc);
  ok("3 回給畫面的沒有檔名", !JSON.stringify(sc).includes("A123456789") && !JSON.stringify(sc).includes(".pfx"));
  ok("3 檔名不像日期 → 不講到期日", P.expiryFromName("PSC_x_20271340.pfx") === null && P.expiryFromName("x.pfx") === null);
  const mac = P.createPresident({ userData: ud, home, platform: "darwin", seal: fakeSeal, host: () => host, pickFile: async () => null });
  ok("3 不是 Windows → NOT_WINDOWS", mac.scan().code === "NOT_WINDOWS");

  // 4. 選好憑證
  const r4 = await pres.certUse({ caPassword: "ca-pw", source: "found" });
  const c4 = sent[sent.length - 1], b4 = open(c4.args.sealed, SECRET);
  ok("4 送 president_local cert(主行程那條)", r4.code === "OK" && c4.cmd === "president_local" && c4.args.op === "cert" && c4.o.trusted === true);
  ok("4 封包:存著的帳密 + 這次的憑證密碼 + 最新那張的路徑 + 存著的環境(新帳號 = 測試)", b4.account === "70000011234" && b4.password === "trade-pw-123" && b4.ca_password === "ca-pw"
    && b4.src === path.join(home, "PSCCA", name1) && b4.live === false, Object.assign({}, b4, { password: "•" }));
  ok("4 指令本身沒有明文", !JSON.stringify(c4.args).includes("trade-pw-123") && !JSON.stringify(c4.args).includes("A123456789"));
  ok("4 成功才存憑證密碼", pres.info().certSaved === true && pres._load().ca_password === "ca-pw");
  reply = { ok: false, error: "ValueError: PFX_PASSWORD: the certificate password does not open this file" };
  const r4b = await pres.certUse({ caPassword: "nope", source: "found" });
  ok("4 失敗回機器的代號,存著的憑證密碼不變", r4b.code === "PFX_PASSWORD" && pres._load().ca_password === "ca-pw", r4b);
  reply = { ok: true, result: {} };
  await pres.certUse({ caPassword: null, source: "found" });
  ok("4 null = 沿用存著的憑證密碼(改交易密碼後重綁)", open(sent[sent.length - 1].args.sealed, SECRET).ca_password === "ca-pw");
  pickRet = path.join(tmp, "elsewhere", "mine.pfx");
  ok("4 選別的檔案:路徑只留在主行程", (await pres.pickOther()).code === "OK" && pres.info().pickedOther === true);
  await pres.certUse({ caPassword: "ca-pw", source: "picked" });
  ok("4 …送出的是那一張", open(sent[sent.length - 1].args.sealed, SECRET).src === pickRet);
  pickRet = "relative.pfx";
  ok("4 相對路徑 / 不是 .pfx 不收", (await pres.pickOther()).code === "BAD_FILE");
  pres.saveCreds({ account: "70000099999", password: "p2" });
  ok("4 換帳號:舊的憑證密碼丟掉(要重選憑證)", pres._load().ca_password === undefined);
  pres.saveCreds({ account: "70000011234", password: "trade-pw-123" });
  reply = { ok: true, result: {} }; await pres.certUse({ caPassword: "ca-pw", source: "found" });
  reply = { ok: false, error: "UNKNOWN_RESULT" };
  ok("4 長步驟 daemon 收走了、回條還沒來 → SENT(畫面看狀態)", (await pres.step("probe")).code === "SENT");
  reply = { ok: true, result: {} };
  await pres.step("probe", { afterUnlock: true });
  { const a = sent[sent.length - 1].args, ex = open(a.expect, SECRET);
    // runtime 的統一 probe 早就不收 after_unlock(CHANGELOG 1.1.1xx 拿掉);登入步驟改帶 expect:封好的存著那組帳號與交易密碼,daemon 比對自己手上的
    ok("4 probe 只帶 op 與 expect(不再帶 after_unlock);expect 打開是存著的帳號與交易密碼", JSON.stringify(Object.keys(a).sort()) === JSON.stringify(["expect", "op"])
      && a.op === "probe" && ex.account === "70000011234" && ex.password === "trade-pw-123", a); }
  for (const op of ["test_order", "start"]) { await pres.step(op); const a = sent[sent.length - 1].args;
    ok(`4 ${op} 也帶 expect`, a.op === op && open(a.expect, SECRET).account === "70000011234"); }
  for (const o of [{ env: "live" }, { url: "test167.pfctrade.com" }]) { await pres.step("host", o); const a = sent[sent.length - 1].args;
    ok(`4 host ${JSON.stringify(o)} 會在新環境登入一次:也帶 expect,env／url 照帶`, a.op === "host" && (a.env === o.env || a.url === o.url) && open(a.expect, SECRET).account === "70000011234"
      && JSON.stringify(Object.keys(a).sort()) === JSON.stringify(["expect", "op", Object.keys(o)[0]].sort()), a); }
  ok("4 host 參數不對 → BAD_ARGS(先驗參數,不封帳密)", (await pres.step("host", {})).code === "BAD_ARGS");
  await pres.step("stop"); ok("4 stop 不帶 expect", !("expect" in sent[sent.length - 1].args));
  { const py = fs.readFileSync(path.join(__dirname, "..", "runtime", "president_connect.py"), "utf8"), js = fs.readFileSync(path.join(__dirname, "..", "shell", "president_local.js"), "utf8");
    const pyOps = (/^_LOGIN_OPS = \(([^)]*)\)/m.exec(py) || [])[1], jsOps = (/^const LOGIN_OPS = \[([^\]]*)\];/m.exec(js) || [])[1];
    const norm = (x) => String(x || "").match(/"(\w+)"/g).map((q) => q.slice(1, -1)).sort().join();
    ok("4 主行程 LOGIN_OPS = runtime _LOGIN_OPS(probe、test_order、start、host)", !!pyOps && !!jsOps && norm(pyOps) === norm(jsOps) && norm(jsOps) === "host,probe,start,test_order", { pyOps, jsOps }); }
  ok("4 step 不收 cert / secrets / 亂的名字", (await pres.step("cert")).code === "BAD_ARGS" && (await pres.step("secrets")).code === "BAD_ARGS" && (await pres.step("rm")).code === "BAD_ARGS");

  // 5. 補交
  const n0 = sent.length, rep = (secrets, bound) => ({ president_local: { secrets }, venues: bound ? { president: { credentials: true } } : {} });
  await pres.resync(rep(true, true)); await pres.resync(rep(false, false));
  ok("5 已經有了 / .env 沒綁統一 → 不送", sent.length === n0);
  await pres.resync(rep(false, true));
  const s5 = sent[sent.length - 1];
  ok("5 daemon 空手 → 補交 secrets(封裝)", sent.length === n0 + 1 && s5.args.op === "secrets" && open(s5.args.sealed, SECRET).password === "trade-pw-123");
  await pres.resync(rep(false, true));
  ok("5 30 秒內不重送", sent.length === n0 + 1);

  // 5b. 換金鑰:兩組都留到確定為止——換不成還原成原本那組,回條沒來、app 中途關掉的由 daemon 說 .env 綁的是哪一組
  { const O = { account: "70000011234", password: "old-pw" }, N = { account: "70000011234", password: "new-pw" }, OKR = { ok: true, result: { env: "live" } }, NO = (c) => ({ ok: false, error: "ValueError: " + c + ": x" });
    let k = 0, clock = Date.now(), answer = OKR, out = [];
    const h5 = { send: async (cmd, a) => { out.push(a); return typeof answer === "function" ? answer(a) : answer; }, sealPresident: (o) => P.sealFor(SECRET, o) };
    const pwOf = (a) => open(a.sealed || a.expect, SECRET).password, caOf = (a) => open(a.sealed, SECRET).ca_password, held = (p) => { const d = p._load(); return [d.account, d.password, d.ca_password, d.live === true, !!d.prev, d.sealed_ca !== undefined]; };
    const J = JSON.stringify, OLD = J(["70000011234", "old-pw", "ca-old", true, false, false]), NEW = J(["70000011234", "new-pw", "ca-old", true, false, false]);
    const fresh = async () => { answer = OKR; const p = P.createPresident({ userData: path.join(tmp, "swap" + k++), home, platform: "win32", seal: fakeSeal, host: () => h5, pickFile: async () => null, now: () => clock });
      p.saveCreds(O); await p.certUse({ caPassword: "ca-old", source: "found" }); out = []; return p; };
    const report = (secrets) => ({ president_local: { secrets }, venues: { president: { credentials: true } } });
    let p = await fresh();
    ok("5b (前提)綁好的那一組", J(held(p)) === OLD, held(p));
    p.saveCreds(N); await p.certUse({ caPassword: null, source: "found" });
    ok("5b 換成了:留新的、舊的丟掉;交出去的封包請機器自己接著做(resume)", J(held(p)) === NEW && open(out[0].sealed, SECRET).resume === true, held(p));
    for (const c of ["PFX_PASSWORD", "UPDATE_APP", "BUSY"]) { p = await fresh(); p.saveCreds(N); answer = NO(c); const r = await p.certUse({ caPassword: null, source: "found" });
      ok(`5b 沒換成(${c}):存著的還原成原本那組,代號照回`, r.code === c && J(held(p)) === OLD, [r, held(p)]); }
    p = await fresh(); p.saveCreds({ account: "70000099999", password: "p2" }); answer = NO("PFX_PASSWORD"); await p.certUse({ caPassword: "x", source: "found" });
    ok("5b 連帳號一起換、沒換成:整組還原(帳號、憑證密碼、環境)", J(held(p)) === OLD, held(p));
    p = await fresh(); answer = NO("PFX_PASSWORD"); await p.certUse({ caPassword: "ca-x", source: "found" });
    ok("5b 只換憑證、沒換成:憑證密碼還是原本的", J(held(p)) === OLD, held(p));
    const half = async () => { const q = await fresh(); q.saveCreds(N); answer = { ok: false, error: "UNKNOWN_RESULT" }; const r = await q.certUse({ caPassword: null, source: "found" }); clock += 60000; out = []; return [q, r]; };
    { const [q, r] = await half(); ok("5b 回條沒來(SENT):兩組都留著", r.code === "SENT" && q._load().password === "new-pw" && q._load().prev.password === "old-pw", q._load() && Object.keys(q._load()));
      answer = OKR; await q.resync(report(true)); ok("5b …daemon 收了新的那組 → 留新的(它手上已經有帳密也要問)", out.map(pwOf).join() === "new-pw" && J(held(q)) === NEW, [out.length, held(q)]); }
    { const [q] = await half(); answer = (a) => (pwOf(a) === "new-pw" ? NO("REBOUND") : OKR); await q.resync(report(false));
      ok("5b …daemon 說 .env 綁的不是新的 → 交原本那組,收了就還原", out.map(pwOf).join() === "new-pw,old-pw" && J(held(q)) === OLD, [out.map(pwOf), held(q)]); }
    { const [q] = await half(); answer = NO("BUSY"); await q.resync(report(true)); const n = out.length; clock += 60000; answer = OKR; await q.resync(report(true));
      ok("5b …daemon 還在做那一步(BUSY):不定案,下一輪再問", n === 1 && out.length === 2 && J(held(q)) === NEW, [n, out.length, held(q)]); }
    { const [q] = await half(); answer = NO("SECRETS_STALE"); const r = await q.step("probe");
      ok("5b …登入時 daemon 說手上不是這組 → 還原成原本那組", r.code === "SECRETS_STALE" && J(held(q)) === OLD, [r, held(q)]); }
    { const [q] = await half(); q.saveCreds({ account: "70000011234", password: "third-pw" }); answer = NO("PFX_PASSWORD"); await q.certUse({ caPassword: null, source: "found" }); clock += 60000; out = [];
      answer = (a) => (pwOf(a) === "new-pw" ? OKR : NO("REBOUND")); await q.resync(report(true));
      ok("5b …沒確定時又換一次、那次沒換成:第一次那組還是沒確定,照樣問得到、留得住", out.map(pwOf).join() === "new-pw" && J(held(q)) === NEW, [out.map(pwOf), held(q)]); }
    { const [q] = await half(); out = []; await q.resync({ president_local: { secrets: true }, president_connect: { busy: "president_local:cert" }, venues: { president: { credentials: true } } });
      ok("5b …回報還寫著在做那一步:不問(舊的 runtime 不會回 BUSY)", out.length === 0 && !!q._load().prev, out.length); }
    { const q = await fresh(); answer = { ok: false, error: "UNKNOWN_RESULT" }; await q.certUse({ caPassword: "ca-new", source: "found" }); clock += 60000; out = [];
      answer = (a) => (caOf(a) === "ca-new" ? NO("REBOUND") : OKR); await q.resync(report(false));
      ok("5b 只換憑證、回條沒來:憑證密碼也問兩組,收了哪一組就留哪一組", out.map(caOf).join() === "ca-new,ca-old" && J(held(q)) === OLD, [out.map(caOf), held(q)]); }
  }

  // 6. 憑證e總管
  { const https = require("https"), { EventEmitter } = require("events"), realGet = https.get;
    const H = (x) => crypto.createHash("sha256").update(x).digest("hex").toUpperCase(), exe = path.join(ud, "president", "TCEM.exe");
    // 12-23 在 win-test-7 讀到的主體原文
    const REAL = "CN=TAIWAN-CA INC., O=TAIWAN-CA INC., STREET=\"10 F., No. 85, Yanping S. Rd., Zhongzheng Dist.\", L=Taipei, S=Taipei, C=TW, OID.1.3.6.1.4.1.311.60.2.1.3=TW, SERIALNUMBER=70759028, OID.2.5.4.15=Private Organization";
    // ps = 假的 PowerShell 這一次怎麼回;holding = 它還握著檔;ran = 執行了哪個檔、那時是不是還握著、內容是不是驗的那份
    let ps, holding = null, ran = [], psEnv = null, exeMode = "ok", kills = 0;
    const spawnFn = (file, argv, o) => {
      const c = new EventEmitter(); c.unref = () => {};
      if (!/powershell\.exe$/i.test(file)) {
        ran.push({ file, argv, o, held: holding !== null && holding === H(fs.readFileSync(file)) });
        if (exeMode === "ok") c.pid = 7; else setImmediate(() => c.emit("error", new Error("EACCES")));
        return c;
      }
      psEnv = { file, argv, o };
      if (ps.mode === "throw") throw new Error("EPERM");
      c.pid = 8; c.stdout = new EventEmitter();
      const exit = () => { holding = null; c.emit("exit", 1); c.emit("close", 1); };
      c.kill = (sig) => { if (sig === 0) return holding !== null; kills++; setImmediate(exit); return true; };
      setImmediate(() => {
        if (ps.mode === "error") { c.emit("error", new Error("ENOENT")); return; }
        if (ps.mode === "exit") { exit(); return; }
        if (ps.mode === "silent") return;
        holding = H(fs.readFileSync(o.env.BLAVE_TCEM));
        const h = ps.hash ? ps.hash.toUpperCase() : holding;
        if (ps.mode === "dead") holding = null;   // 印完就死、Node 還沒收到 exit
        c.stdout.emit("data", Buffer.from("H|" + h.slice(0, 20)));   // 輸出會被切在一半
        c.stdout.emit("data", Buffer.from(h.slice(20) + "\r\n"));
        if (ps.mode === "hang") return;
        if (ps.mode === "halfway") { exit(); return; }
        c.stdout.emit("data", Buffer.from("S|" + ps.status + "|" + Buffer.from(ps.subject || "").toString("base64") + "\r\n"));
      });
      return c;
    };
    const U1 = "https://download.pscnet.com.tw/download/ap/em/index.php", U2 = "https://www.pscnet.com.tw/upload/pscnet/file/x.exe";
    let routes = {}; const body = Buffer.from("MZ-new-official"), asked = [];
    https.get = (url, o, cb) => {
      asked.push(String(url));
      const req = new EventEmitter(); req.destroy = (e) => { if (e) setImmediate(() => req.emit("error", e)); };
      const r = routes[String(url)] || { status: 404 };
      setImmediate(() => { const res = new EventEmitter(); res.statusCode = r.status; res.headers = r.location ? { location: r.location } : {}; res.resume = () => {}; cb(res);
        if (r.status === 200) { res.emit("data", r.body); res.emit("end"); } });
      return req;
    };
    const good = { [U1]: { status: 301, location: U2 }, [U2]: { status: 200, body } };
    // fetchBuffer 不注入:走真的 fetchbuf(網域限制、錯誤頁、上限都在那一層)
    const mk = (over) => P.createPresident(Object.assign({ userData: ud, home, platform: "win32", seal: fakeSeal, host: () => host, pickFile: async () => null, spawnFn,
      openExternal: (u) => opened.push(u), systemRoot: "C:\\Windows", verifyMs: 60 }, over || {}));
    const go = async (p, rt, over) => { ps = p; routes = rt || good; ran = []; psEnv = null; kills = 0; asked.length = 0; opened.length = 0; return (await mk(over).openTcem()).code; };
    const wipe = () => fs.rmSync(path.join(ud, "president"), { recursive: true, force: true });
    const settle = () => new Promise((r) => setTimeout(r, 10));

    ok("6 新檔不在指紋清單、簽章 Valid 而且是 TWCA → 開", (await go({ status: "Valid", subject: REAL })) === "OK" && ran.length === 1 && ran[0].file === exe && !opened.length, ran);
    ok("6 啟動那一刻還握著檔,握的就是要執行的那份;啟動完才放", ran[0].held === true && (await settle(), holding === null) && kills > 0);
    ok("6 一般權限、不等它、檔名不含 setup / install", ran[0].argv.length === 0 && ran[0].o.detached === true && !/setup|install/i.test(path.basename(exe)));
    ok("6 PowerShell 走 System32 絕對路徑;路徑只走環境變數,不拼進腳本", psEnv.file === "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
      && psEnv.o.env.BLAVE_TCEM === exe && psEnv.argv[psEnv.argv.length - 1] === P.PS_HOLD && !psEnv.argv.join(" ").includes(ud));
    ok("6 腳本:開檔不分享寫入與刪除、先握檔才驗、握的時間比驗證上限長", P.PS_HOLD.indexOf("[IO.File]::Open($env:BLAVE_TCEM, 'Open', 'Read', 'Read')") > 0
      && P.PS_HOLD.indexOf("[IO.File]::Open(") < P.PS_HOLD.indexOf("Get-AuthenticodeSignature -LiteralPath $env:BLAVE_TCEM")
      && P.PS_HOLD.indexOf("Get-AuthenticodeSignature") < P.PS_HOLD.indexOf("::Sleep(") && P.PS_HOLD.indexOf("::Sleep(") < P.PS_HOLD.indexOf("$f.Close()")
      && Number(/::Sleep\((\d+)\)/.exec(P.PS_HOLD)[1]) > P.TCEM_VERIFY_MS && !P.PS_HOLD.includes('"'));
    ok("6 已下載的那份再驗一次才開,不重新下載", (await go({ status: "Valid", subject: REAL })) === "OK" && asked.length === 0 && psEnv !== null && ran[0].held);
    fs.writeFileSync(exe, "MZ-swapped");
    { let n = 0; const flip = (f, a, o) => { ps = /powershell/i.test(f) && n++ === 0 ? { status: "HashMismatch", subject: REAL } : { status: "Valid", subject: REAL }; return spawnFn(f, a, o); };
      ok("6 已下載的那份驗不過 → 重新下載、再驗、才開", (await go({}, good, { spawnFn: flip })) === "OK" && asked.length === 2 && fs.readFileSync(exe).equals(body) && ran[0].held); }

    const bad = async (name, p) => { wipe(); const r = await go(p);
      ok("6 " + name + " → 不執行、HASH、開憑證中心", r === "HASH" && ran.length === 0 && opened.length === 1 && opened[0] === P.CERT_CENTER_URL, { r, ran }); await settle(); };
    for (const st of ["NotSigned", "HashMismatch", "NotTrusted", "UnknownError", ""]) await bad("主體對但 Status = " + (st || "空的"), { status: st, subject: REAL });
    await bad("Valid 但別家公司", { status: "Valid", subject: "CN=Evil Corp, O=Evil Corp, C=TW, SERIALNUMBER=12345678" });
    await bad("Valid 但沒有主體", { status: "Valid", subject: "" });
    for (const [k, from, to] of [["CN", "CN=TAIWAN-CA INC.", "CN=TAIWAN-CA INC. Ltd"], ["O", "O=TAIWAN-CA INC.", "O=Evil Corp"], ["C", ", C=TW", ", C=US"], ["統編", "=70759028", "=707590281"]])
      await bad("Valid、CN 或 O 含 TAIWAN-CA INC. 但" + k + "不同", { status: "Valid", subject: REAL.replace(from, to) });
    ok("6 驗過、不是官方的那份不留在磁碟上", !fs.existsSync(exe));
    await bad("驗證逾時", { mode: "hang" });
    ok("6 驗證逾時:PowerShell 停掉了", kills > 0 && holding === null);
    await bad("PowerShell 起不來(同步丟例外)", { mode: "throw" });
    await bad("PowerShell 起不來(error 事件)", { mode: "error" });
    await bad("驗證程式自己結束、沒有結果", { mode: "exit" });
    await bad("算完雜湊、簽章還沒驗就結束", { mode: "halfway" });
    await bad("一個字都沒印、逾時", { mode: "silent" });
    await bad("簽章驗過、但啟動前 PowerShell 已經死了(沒人握著檔)", { mode: "dead", status: "Valid", subject: REAL });
    ok("6 驗不了的那份也不留在磁碟上(下次才會重抓)", !fs.existsSync(exe));
    // 已下載的那份打不開(防毒鎖住、權限壞掉):刪掉重抓一次
    { fs.mkdirSync(path.dirname(exe), { recursive: true }); fs.writeFileSync(exe, "MZ-locked"); fs.chmodSync(exe, 0);
      let n = 0; const flip = (f, a, o) => { ps = /powershell/i.test(f) && n++ === 0 ? { mode: "exit" } : { status: "Valid", subject: REAL }; return spawnFn(f, a, o); };
      ok("6 已下載的那份打不開 → 刪掉重抓、驗過才開", (await go({}, good, { spawnFn: flip })) === "OK" && asked.length === 2 && fs.readFileSync(exe).equals(body) && ran[0].held);
      wipe(); fs.mkdirSync(path.dirname(exe), { recursive: true }); fs.writeFileSync(exe, "MZ-locked");
      ok("6 重抓只抓一次:還是驗不了 → HASH", (await go({ mode: "exit" })) === "HASH" && asked.length === 2 && !ran.length); }
    // 統一換掉的舊版:簽章有效也不開,重新下載
    { const old = "8257065bb11b409c11427298f7980059027becb44cabc3860eb0fcbafdfbbd5b"; fs.mkdirSync(path.dirname(exe), { recursive: true }); fs.writeFileSync(exe, "MZ-old");
      let n = 0; const flip = (f, a, o) => { if (/powershell/i.test(f)) ps = n++ === 0 ? { hash: old, status: "Valid", subject: REAL } : { status: "Valid", subject: REAL }; return spawnFn(f, a, o); };
      ok("6 本機是換掉的舊版(簽章有效)→ 重新下載、開新的", (await go({}, good, { spawnFn: flip })) === "OK" && asked.length === 2 && ran.length === 1 && fs.readFileSync(exe).equals(body));
      await bad("下載到的就是換掉的舊版", { hash: old, status: "Valid", subject: REAL }); }

    ok("6 主體逐欄全等:原文過;引號裡的逗號不切", P.tcemSignerOk(REAL) && P.parseDn(REAL).find((x) => x[0] === "STREET")[1] === "10 F., No. 85, Yanping S. Rd., Zhongzheng Dist.");
    for (const [name, dn] of [
      ["正確的值藏在別欄的引號裡", 'CN=Evil Corp, STREET="x, CN=TAIWAN-CA INC., O=TAIWAN-CA INC., C=TW, SERIALNUMBER=70759028, y", O=Evil Corp, C=TW'],
      ["引號裡還有兩個引號", 'CN="a"", CN=TAIWAN-CA INC., O=TAIWAN-CA INC., C=TW, SERIALNUMBER=70759028"'],
      ["同一欄出現兩次", REAL + ", O=Evil Corp"], ["少了 C(OID 那欄的 TW 不算)", REAL.replace(", C=TW", "")], ["少了統編", REAL.replace(", SERIALNUMBER=70759028", "")],
      ["多值欄位", REAL.replace("CN=TAIWAN-CA INC., O=", "CN=TAIWAN-CA INC. + O=")], ["引號沒收尾", REAL + ', X="abc'], ["尾巴多一段", REAL + ", "], ["大小寫不同", REAL.replace("O=TAIWAN-CA INC.", "O=Taiwan-CA Inc.")], ["空的", ""], ["null", null]])
      ok("6 主體:" + name + " → 不認", P.tcemSignerOk(dn) === false);

    const dl = async (name, rt) => { wipe(); const r = await go({ status: "Valid", subject: REAL }, rt);
      ok("6 " + name + " → DOWNLOAD、開憑證中心、不落地不執行", r === "DOWNLOAD" && !ran.length && psEnv === null && opened[0] === P.CERT_CENTER_URL && !fs.existsSync(exe), { r }); };
    await dl("500 錯誤頁", { [U1]: { status: 500 } });
    await dl("回 200 的錯誤頁(不是執行檔)", { [U1]: { status: 200, body: Buffer.from("<html>Internal error</html>") } });
    await dl("空的回應", { [U1]: { status: 200, body: Buffer.alloc(0) } });
    await dl("跳出統一的網域", { [U1]: { status: 301, location: "https://evil.example/x.exe" }, "https://evil.example/x.exe": { status: 200, body } });
    await dl("長得像的網域", { [U1]: { status: 301, location: "https://pscnet.com.tw.evil.io/x.exe" }, "https://pscnet.com.tw.evil.io/x.exe": { status: 200, body } });
    await dl("跳到 http", { [U1]: { status: 301, location: "http://www.pscnet.com.tw/x.exe" }, "http://www.pscnet.com.tw/x.exe": { status: 200, body } });
    await dl("超過 32 MB", { [U1]: { status: 200, body: Buffer.alloc(32 * 1024 * 1024 + 1, "MZ") } });
    ok("6 下一版大過 8 MB 也下載得到", (await go({ status: "Valid", subject: REAL }, { [U1]: { status: 200, body: Buffer.alloc(9 * 1024 * 1024, "MZ") } })) === "OK");

    ok("6 認得的指紋:只有 12-11 那版;換掉的舊版列在 TCEM_OLD", JSON.stringify(P.TCEM_HASHES) === JSON.stringify(["d14f0870b2d47c4a709f2e7c907e41579bcf57d96dec4a2441de745a2f6cf347"])
      && JSON.stringify(P.TCEM_OLD) === JSON.stringify(["8257065bb11b409c11427298f7980059027becb44cabc3860eb0fcbafdfbbd5b"]));
    wipe(); P.TCEM_HASHES.push(H(body).toLowerCase());
    ok("6 指紋認得 → 不等簽章就開,一樣握著檔啟動", (await go({ mode: "hang" })) === "OK" && ran[0].held === true);
    for (const [name, mode] of [["PowerShell 起不來(同步丟例外)", "throw"], ["PowerShell 起不來(error 事件)", "error"], ["PowerShell 自己結束", "exit"], ["一個字都沒印、逾時", "silent"], ["印完就死", "dead"]])
      { wipe(); ok("6 指紋認得、" + name + " → 主行程自己算雜湊,照開", (await go({ mode })) === "OK" && ran.length === 1 && !opened.length && asked.length === 2); await settle(); }
    ok("6 指紋認得、驗不了:已下載的那份照開,不重抓", (await go({ mode: "throw" })) === "OK" && asked.length === 0);
    wipe(); ok("6 驗完了說不是:指紋在清單裡也不看(只有驗不了才自己算)", (await go({ hash: "ab".repeat(32), status: "NotSigned" })) === "HASH" && !ran.length);
    P.TCEM_HASHES.pop(); wipe();
    exeMode = "blocked"; ok("6 防毒或 AppLocker 擋下啟動(沒有 pid)→ START、不開憑證中心", (await go({ status: "Valid", subject: REAL })) === "START" && !opened.length); exeMode = "ok";
    { const p = mk(); ps = { status: "Valid", subject: REAL }; const two = await Promise.all([p.openTcem(), p.openTcem()]); ok("6 連按兩下只開一個", two.map((x) => x.code).join() === "OK,BUSY"); }
    https.get = realGet; }
  ok("6 不是 Windows 不做", (await mac.openTcem()).code === "NOT_WINDOWS");

  // 7. daemon.js
  ok("7 president_local 是主行程限定(renderer 送不出)", D.MAIN_ONLY_COMMANDS.has("president_local") && !D.UI_COMMANDS.has("president_local"));
  const sealed = P.sealFor(SECRET, { a: 1 });
  // 0.1.57:probe／start 這類會登入的步驟必帶 expect(封好的存檔帳密);統一的 after_unlock 早在 runtime 拿掉,這裡也不再收
  ok("7 形狀:cert / secrets 帶密文;會登入的步驟帶 expect 密文、不收 after_unlock;其他只有 op", D.argsOk("president_local", { op: "cert", sealed }, true)
    && D.argsOk("president_local", { op: "probe", expect: sealed }, true) && D.argsOk("president_local", { op: "start", expect: sealed }, true)
    && !D.argsOk("president_local", { op: "probe", after_unlock: true }, true) && !D.argsOk("president_local", { op: "start" }, true)
    && !D.argsOk("president_local", { op: "cert" }, true) && !D.argsOk("president_local", { op: "cert", sealed: "not base64!" }, true)
    && !D.argsOk("president_local", { op: "probe", after_unlock: false }, true) && !D.argsOk("president_local", { op: "start", expect: sealed, x: 1 }, true)
    && D.argsOk("president_local", { op: "setup" }, true) && !D.argsOk("president_local", { op: "rm" }, true));
  ok("7 renderer 解得了統一的六行(安全方向)", D.argsOk("credentials_remove", { env: D.PRESIDENT_ENV.map((k) => k.toLowerCase()) }, false));
  { const src = fs.readFileSync(path.join(__dirname, "..", "runtime", "president_connect.py"), "utf8");
    const be = src.slice(src.indexOf("def _bound_env("), src.indexOf("def local_bind_gate("));
    const keys = [...be.matchAll(/"(president_[a-z_]+)"|(_ACCOUNT|_SECRET|_CA_PW)\b/g)].map((m) => m[1] || { _ACCOUNT: "president_account", _SECRET: "president_password", _CA_PW: "president_ca_password" }[m[2]]);
    ok("7 解綁清單 = runtime 綁定時寫的每一行(S4:不留 PRESIDENT_TEST_URL)", [...new Set(keys)].sort().join() === D.PRESIDENT_ENV.map((k) => k.toLowerCase()).sort().join(), [...new Set(keys)]); }
  ok("7 renderer 寫不了統一(綁定只走 cert 步)", !D.argsOk("credentials", { env: { PRESIDENT_ACCOUNT: "70000011234" } }, false)
    && !D.argsOk("credentials", { env: { PRESIDENT_ACCOUNT: "70000011234" } }, true));
  const dh = D.createDaemonHost({ python: "py", script: "x", base: tmp, workspace: tmp, env: {}, spawnFn: () => { throw new Error("no"); } });
  ok("7 daemon 沒在跑 → 沒有封裝金鑰", dh.sealPresident({ a: 1 }) === null);

  // 8.
  ok("8 部位口數:size > 0 才算", P.heldLots({ account: { venues: { president: { positions: { TMF: { size: 1 }, TXF: { size: 2 }, MXF: { size: 0 } } } } } }) === 3
    && P.heldLots({}) === 0 && P.heldLots(null) === 0
    && P.heldLots({ account: { venues: { president: { positions: { TMF: { size: 1 } } }, capital: { positions: { TMF: { size: 2 }, MXF: { size: 0 } } } } } }, "capital") === 2);
  { // 結束攔截 / 防睡眠:讀不到時用最後一次讀成功的口數、標成不確定;沒綁 = 0
    const B = { credentials: true, pair: true, order: true, account: true }, memo = {}, J = JSON.stringify;
    const rep = (acc) => ({ venues: { capital: B }, account: { venues: { capital: acc } } });
    const a = P.twHeld(rep({ ok: true, positions: { TMF: { size: 2 } } }), "capital", memo);
    const b = P.twHeld(rep({ ok: false, positions: null, error: "stale" }), "capital", memo);
    const c = P.twHeld({ error: "build failed" }, "capital", memo);
    const d = P.twHeld(null, "capital", memo);
    const e = P.twHeld({ venues: {}, account: null }, "capital", memo);
    const f = P.twHeld({ error: "x" }, "capital", memo);
    const m2 = {}, g = P.twHeld({ venues: { capital: B }, account: null }, "capital", m2);
    const h = P.twHeld(rep({ ok: true, positions: {} }), "capital", {});
    const i = P.twHeld(rep({ ok: false, positions: { TMF: { size: 9 } }, error: "later step" }), "capital", { bound: true, lots: 1 });
    ok("8 twHeld:讀到 2 口;讀不到 / 狀態檔壞 / 沒報告 → 沿用 2 口、不確定;解綁 → 0 且確定;之後狀態檔壞也不再當綁著;綁了從沒讀到 → 0 口不確定;讀到空 → 0 確定;ok:false 帶著半份 positions 也不算讀到",
      J(a) === J({ lots: 2, known: true }) && J(b) === J({ lots: 2, known: false }) && J(c) === J({ lots: 2, known: false }) && J(d) === J({ lots: 2, known: false })
      && J(e) === J({ lots: 0, known: true }) && J(f) === J({ lots: 0, known: true }) && J(g) === J({ lots: 0, known: false }) && J(h) === J({ lots: 0, known: true })
      && J(i) === J({ lots: 1, known: false }));
    const never = rep({ ok: false, positions: null, error: "no snapshot", ever_ok: false });
    ok("8 twHeld:從沒讀成功過(ever_ok:false)且沒記過口數 → 0 口確定(開通放棄 / 300、307 擋住不防睡眠、不攔);記過口數照保守;ever_ok:true 或沒這欄照保守",
      J(P.twHeld(never, "capital", {})) === J({ lots: 0, known: true })
      && J(P.twHeld(never, "capital", { bound: true, lots: 2 })) === J({ lots: 2, known: false })
      && J(P.twHeld(rep({ ok: false, positions: null, ever_ok: true }), "capital", {})) === J({ lots: 0, known: false })
      && J(P.twHeld(rep({ ok: false, positions: null }), "capital", {})) === J({ lots: 0, known: false }));
    // spec desktop-halt-silent D3／D4(12-15 06:00 那道 tw_held 沒擋):空讀、.env 讀不到、讀取器那份舊了,都當讀不到
    const NOW = Date.UTC(2026, 11, 14, 22, 0), sec = NOW / 1000;
    const pr = (acc, extra = {}, readAt = sec - 30) => ({ venues: { president: B }, account: { read_at: readAt, venues: { president: acc } }, ...extra });
    const m3 = { bound: true, lots: 1 };
    ok("D3 統一回查無資料、對帳器的帳本有部位(positions_untrusted)→ 沿用最後的口數、不確定;記憶不被這份空讀洗成 0",
      J(P.twHeld(pr({ ok: true, positions: {}, positions_no_data: true, positions_untrusted: true }), "president", m3, NOW)) === J({ lots: 1, known: false }) && m3.lots === 1);
    const m5 = { bound: true, lots: 2 };
    ok("D3 策略平倉後(上一次讀到 2 口、帳本已歸零)券商回查無資料 → 0 口確定、記憶跟著歸零,不會卡著擋更新與睡眠",
      J(P.twHeld(pr({ ok: true, positions: {}, positions_no_data: true }), "president", m5, NOW)) === J({ lots: 0, known: true }) && m5.lots === 0);
    ok("D3 反面:查無資料但帳本沒部位(真的空手)→ 0 口確定,不會每天擋更新、擋睡眠、每次結束都跳框",
      J(P.twHeld(pr({ ok: true, positions: {}, positions_no_data: true }), "president", { bound: true, lots: 0 }, NOW)) === J({ lots: 0, known: true }));
    const m4 = { bound: true, lots: 2 };
    ok("D4 .env 在、這一輪讀不到(venues_unread,venues 是空的)→ 沿用、不確定,不清「看過綁著」;之後讀到照常",
      J(P.twHeld({ venues: {}, venues_unread: true, account: null }, "president", m4, NOW)) === J({ lots: 2, known: false }) && m4.bound === true
      && J(P.twHeld(pr({ ok: true, positions: { TXF: { size: 1 } } }), "president", m4, NOW)) === J({ lots: 1, known: true }));
    ok("D4 反面:沒有 .env(venues 空、沒有 venues_unread)= 真的沒綁 → 0 口確定、清記憶;沒看過綁著時 .env 讀不到也是 0 確定",
      J(P.twHeld({ venues: {}, account: null }, "president", m4, NOW)) === J({ lots: 0, known: true }) && m4.bound === false
      && J(P.twHeld({ venues: {}, venues_unread: true, account: null }, "president", {}, NOW)) === J({ lots: 0, known: true }));
    ok("D4 帳戶讀取器那份超過 " + P.TW_READ_STALE_S + " 秒沒更新 → 舊的 ok:true 不算讀到;剛好 " + P.TW_READ_STALE_S + " 秒還算",
      J(P.twHeld(pr({ ok: true, positions: {} }, {}, sec - P.TW_READ_STALE_S - 1), "president", { bound: true, lots: 3 }, NOW)) === J({ lots: 3, known: false })
      && J(P.twHeld(pr({ ok: true, positions: {} }, {}, sec - P.TW_READ_STALE_S), "president", { bound: true, lots: 3 }, NOW)) === J({ lots: 0, known: true }));
    ok("06:00 統一在帳務維護(worker 沿用收盤前那份、ok:true、讀取器照常每分鐘一輪)、空手 → 0 口確定,排程照常放行",
      J(P.twHeld(pr({ ok: true, positions: {}, positions_no_data: false }), "president", {}, Date.UTC(2026, 11, 14, 22, 0))) === J({ lots: 0, known: true })); }
  reply = { ok: false, error: "UNKNOWN_RESULT" };
  await pres.step("host", { url: "test167.pfctrade.com" });
  ok("8 測試主機:信上的網址原樣交給 daemon(它判是不是那兩台),記住在測試環境", sent[sent.length - 1].args.url === "test167.pfctrade.com" && Object.keys(sent[sent.length - 1].args).sort().join() === "expect,op,url" && pres._load().live === false);
  await pres.step("host", { env: "live" });
  ok("8 營業員說開好了 = host live,存下正式;之後補交的 bundle 帶 live", sent[sent.length - 1].args.env === "live" && Object.keys(sent[sent.length - 1].args).sort().join() === "env,expect,op" && pres._load().live === true
    && open(P.sealFor(SECRET, { live: pres._load().live }), SECRET).live === true);
  reply = { ok: false, error: "ValueError: HOST_NOT_ALLOWED: not a 統一 login host" };
  const before8 = pres._load().live;
  ok("8 不是那兩台 → daemon 的代號,存的環境不動", (await pres.step("host", { url: "evil.example.com" })).code === "HOST_NOT_ALLOWED" && pres._load().live === before8);
  ok("8 host 沒給 env / url → BAD_ARGS(不送)", (await pres.step("host", {})).code === "BAD_ARGS");
  { const X = "c2VhbGVk";   // 形狀對的密文(base64)
    ok("8 daemon.js:host 只收 env 或一個網址,外加 expect;會登入的四步沒有 expect 一律不收;stop／setup 只有 op",
      D.argsOk("president_local", { op: "host", env: "live", expect: X }, true) && D.argsOk("president_local", { op: "host", url: "x", expect: X }, true)
      && !D.argsOk("president_local", { op: "host", env: "live" }, true) && !D.argsOk("president_local", { op: "host", env: "prod", expect: X }, true)
      && !D.argsOk("president_local", { op: "host", env: "live", url: "x", expect: X }, true)
      && ["probe", "test_order", "start"].every((op) => D.argsOk("president_local", { op, expect: X }, true) && !D.argsOk("president_local", { op }, true)
        && !D.argsOk("president_local", { op, expect: "not base64!" }, true) && !D.argsOk("president_local", { op, expect: X, after_unlock: true }, true))
      && D.argsOk("president_local", { op: "stop" }, true) && !D.argsOk("president_local", { op: "stop", expect: X }, true)); }
    // 主行程真的送出去的形狀過得了 daemon.js 的閘(上一輪假 daemon 沒驗到這層,真 app 會被 BAD_ARGS 擋掉)
    ok("8 主行程每一個會登入的步驟送出的 args,都過得了 daemon.js argsOk", sent.filter((x) => ["probe", "test_order", "start", "host"].indexOf(x.args.op) >= 0).length >= 6
      && sent.filter((x) => ["probe", "test_order", "start", "host"].indexOf(x.args.op) >= 0).every((x) => D.argsOk("president_local", x.args, true)),
      sent.filter((x) => !D.argsOk("president_local", x.args, true)).map((x) => Object.keys(x.args)));
  ok("8 forget:存的帳密刪掉", pres.forget() && !fs.existsSync(path.join(ud, "president.bin")) && pres.info().saved === false);

  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(red ? `\n${red} 紅` : "\n全綠"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
