// 為了更新要重開時,daemon.js send() 那道閘(spec win-update-after-shutdown-2026-12-25 A5-3):
//   還沒回覆的指令算「沒做完」(暫停不算);換版中只放行暫停與平倉,平倉照送並通知「這次不換版」;交給安裝程式之後平倉也不收;
//   啟動成功後要等狀態檔反映。真的 createDaemonHost,假的子行程與假的 ack 檔;不起 Python、不碰 ~/Blave。
// 跑法:node tests/check_shell_update_gate.js
const fs = require("fs"), os = require("os"), path = require("path"), EventEmitter = require("events");
const { createDaemonHost } = require("../shell/daemon.js");
let red = 0; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const DIRS = []; process.on("exit", () => { for (const d of DIRS) fs.rmSync(d, { recursive: true, force: true }); });
function rig({ start = true } = {}) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "blave-gate-")), ws = path.join(base, "ws"); DIRS.push(base);
  const dir = path.join(ws, "state", "local_cmd"), o = { gate: null, acts: [], sent: [], refused: 0, base, ws };
  const child = new EventEmitter(); child.stdin = Object.assign(new EventEmitter(), { write() {}, end() {} }); child.stderr = new EventEmitter(); child.kill = () => child.emit("exit", 0, null);
  o.host = createDaemonHost({ python: "x", script: "x", base, workspace: ws, env: {}, spawnFn: () => child, updateGate: () => o.gate, onAct: (cmd, args) => { o.args = args; o.acts.push(cmd); return () => o.sent.push(cmd); }, onCloseRefused: (cmd, args) => { o.refused++; o.refusedArgs = args; } });
  if (start) o.host.start();
  // 佇列裡現在有哪些指令;答其中一個
  o.queue = () => { try { return fs.readdirSync(path.join(dir, "in")).filter((f) => /\.json$/.test(f)).map((f) => JSON.parse(JSON.parse(fs.readFileSync(path.join(dir, "in", f), "utf8")).body)); } catch (_) { return []; } };
  o.ack = async (cmd, result = "ok", ok = true) => { const c = o.queue().find((x) => x.cmd === cmd); fs.unlinkSync(path.join(dir, "in", c.id + ".json")); fs.writeFileSync(path.join(dir, "ack", c.id + ".json"), JSON.stringify(ok ? { ok, result } : { ok, error: result })); await sleep(220); };
  o.report = (r) => fs.writeFileSync(path.join(ws, "state", "local_status.json"), JSON.stringify(r));
  o.child = child;
  return o;
}
const nowS = () => Math.floor(Date.now() / 1000);
(async () => {
  for (const [cmd, args] of [["amounts", { amounts: { a: 1 } }], ["resume", {}], ["close_all", {}]]) {
    const r = rig(), before = r.host.pending(), p = r.host.send(cmd, args), during = r.host.pending();
    await r.ack(cmd, "refused", false); await p;
    t(cmd + ":進門就算沒做完,回覆後(這裡是被拒)才放掉", before === false && during === true && r.host.pending() === false); }
  { const r = rig(), p = r.host.send("halt", {}), during = r.host.pending(); await r.ack("halt"); await p;
    t("暫停不算在內,也不取消換版", during === false && r.host.pending() === false && !r.acts.length); }
  { const r = rig(); for (const [cmd, args] of [["amounts", { amounts: { a: 1 } }], ["resume", {}], ["resume_wait", {}], ["close_all", {}]]) { const p = r.host.send(cmd, args); await r.ack(cmd, "refused", false); await p; }
    t("平常送啟動、平倉也會通知(剛開 app 那一則更新提示靠它取消),存金額不會", r.acts.join() === "resume,resume_wait,close_all", r.acts); }
  { const r = rig(), bad = await r.host.send("amounts", { x: 1 }), no = await r.host.send("delete_strategy", {});
    t("形狀不對、不在白名單的照舊回原本的代碼,不留在計數裡", bad.error === "BAD_ARGS" && no.error === "NOT_ALLOWED" && r.host.pending() === false); }
  { const r = rig(), a = r.host.send("amounts", { amounts: { a: 1 } }), b = r.host.send("resume", {}); await r.ack("amounts"); await a; const one = r.host.pending(); await r.ack("resume", "refused", false); await b;
    t("兩個指令同時在路上:一個回來還算沒做完,兩個都回來才放", one === true && r.host.pending() === false); }

  // ── 「真的送到了」才叫 ──
  for (const cmd of ["close_all", "resume"]) {
    const down = rig({ start: false }), d = await down.host.send(cmd, {});
    const late = rig(), p = late.host.send(cmd, {}, { timeoutMs: 200 }), before = late.sent.length, l = await p;
    const ok = rig(), q = ok.host.send(cmd, {}), wait = ok.sent.length; await ok.ack(cmd); await q;
    t(cmd + ":背景程式沒起來、逾時收回來都不算送到;回覆了才算", d.error === "DAEMON_DOWN" && !down.sent.length && l.error === "TIMEOUT" && before === 0 && !late.sent.length && wait === 0 && ok.sent.join() === cmd, [d, down.sent, l, late.sent, ok.sent]); }
  { const r = rig(), p = r.host.send("close_all", {}, { timeoutMs: 200 }), c = r.queue()[0]; fs.unlinkSync(path.join(r.ws, "state", "local_cmd", "in", c.id + ".json")); const res = await p;
    t("被收走但沒回覆:可能做了,算送到", res.error === "UNKNOWN_RESULT" && r.sent.join() === "close_all", [res, r.sent]); }

  // ── 換版中 ──
  const REST = [["resume", {}], ["resume_wait", {}], ["restart_reconciler", {}], ["credentials", { env: { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper" } }], ["amounts", { amounts: { a: 1 } }], ["credentials_remove", { env: ["OKX_API_KEY"] }], ["retest_accounts", {}]];
  for (const gate of ["hold", "shut"]) {
    const r = rig(); r.gate = gate;
    const got = []; for (const [cmd, args] of REST) got.push((await r.host.send(cmd, args)).error);
    const trusted = (await r.host.send("credentials", { env: { OKX_API_KEY: "k-123456", OKX_SECRET_KEY: "s-123456", OKX_PASSPHRASE: "p" } }, { trusted: true })).error, rules = (await r.host.send("preferences_set", { rules: [] }, { trusted: true })).error;
    t(gate + ":啟動、補啟動、換金鑰、存金額等一律回 APP_UPDATING,主行程自己送的也一樣;一個指令檔都沒寫、不算平倉", got.concat(trusted, rules).every((e) => e === "APP_UPDATING") && r.queue().length === 0 && !r.acts.length && r.host.pending() === false, [got, trusted, rules]);
    const h = r.host.send("halt", { reason: "x" }); const wrote = r.queue().map((c) => c.cmd).join(); await r.ack("halt");
    t(gate + ":暫停放行", wrote === "halt" && (await h).ok === true && !r.acts.length); }
  for (const [cmd, args] of [["close_all", {}], ["close_then_unbind", { env: ["OKX_API_KEY"] }]]) {
    const r = rig(); r.gate = "hold"; const p = r.host.send(cmd, args);
    t("hold:" + cmd + " 照送、當場通知這次不換版、算沒做完", r.acts.join() === cmd && r.queue().map((c) => c.cmd).join() === cmd && r.host.pending() === true); await r.ack(cmd); await p;
    const s = rig(); s.gate = "shut"; const res = await s.host.send(cmd, args);
    t("shut:" + cmd + " 不收(APP_UPDATING),沒寫指令檔、只通知「平倉沒收」", s.refused === 1 && s.refusedArgs === args && r.args === args && r.refused === 0 && res.error === "APP_UPDATING" && s.queue().length === 0 && !s.acts.length && !s.host.status().closing); }
  { const r = rig(); r.gate = "hold"; const res = await r.host.send("close_all", { nope: 1 });
    t("hold:形狀不對的平倉不算平倉(不會把換版取消掉)", res.error === "BAD_ARGS" && !r.acts.length); }
  { const r = rig(); const p = r.host.send("resume", {}); r.gate = "hold"; await r.ack("resume"); const res = await p;
    t("已經送出去的照等回覆,不因為之後才變成換版中而改答案", res.ok === true); }
  { // main.js trade-send 等版本閘那幾秒在 send() 前面:等完才進 send(),看的是那一刻的閘
    const r = rig(), gated = async () => { await sleep(5); return r.host.send("resume", {}); }, p = gated(); r.gate = "hold";
    t("等版本閘那段才變成換版中:啟動一樣被擋", (await p).error === "APP_UPDATING" && r.queue().length === 0); }

  // ── 啟動成功後要等狀態檔反映 ──
  const launch = async (cmd = "resume", args = {}) => { const r = rig(), p = r.host.send(cmd, args); await r.ack(cmd); await p; return r; };
  const D = (x) => ({ daemon: { heartbeat_at: nowS(), reconciler: { running: false, wanted: false }, ...x } });
  { const r = await launch(), none = r.host.pending(); r.report(D()); const old = r.host.pending(); r.report(D({ reconciler: { running: false, wanted: true } })); const up = r.host.pending();
    t("啟動回 ok:還沒有狀態檔、或狀態檔還說沒在跑 → 算沒做完;說要它跑(wanted)→ 放掉(之後由「在下單」那道擋)", none === true && old === true && up === false); }
  { const r = await launch(); r.report({ ...D({ reconciler: { running: true, wanted: true } }), halt: { halted: true } }); const held = r.host.pending(); r.report({ ...D({ reconciler: { running: true, wanted: true } }), halt: { halted: false } });
    t("狀態檔還掛著上一刻的暫停(「在下單」那道會當成沒在下單)→ 還算沒做完;暫停不見了才放", held === true && r.host.pending() === false); }
  { const r = await launch("resume", { accounts: ["okx__a2"] }); r.report(D({ reconcilers: { okx: { running: false, wanted: false }, okx__a2: { running: true, wanted: true } } }));
    t("多帳戶:任一支在跑就算反映了", r.host.pending() === false); }
  { const r = await launch("restart_reconciler"); r.report(D()); const wait = r.host.pending(); r.report(D({ heartbeat_at: nowS() + 31 }));
    t("起來就停、沒真的啟動的:心跳比回覆晚 30 秒還說沒在跑 → 放掉,不會永遠擋著", wait === true && r.host.pending() === false); }
  { const r = rig(), p = r.host.send("resume", {}, { timeoutMs: 300 }); for (const c of r.queue()) fs.unlinkSync(path.join(r.ws, "state", "local_cmd", "in", c.id + ".json")); const res = await p, wait = r.host.pending(); r.report(D({ heartbeat_at: nowS() + 31 }));
    t("啟動被收走、逾時沒回覆:可能正在起來,照樣算沒做完;心跳說沒起來才放", res.error === "UNKNOWN_RESULT" && wait === true && r.host.pending() === false, res); }
  { const r = await launch(); r.child.emit("exit", 1, null); t("常駐程式不在了:沒有東西會起來,放掉", r.host.pending() === false); await r.host.stop(); }

  // ── 畫面怎麼說 ──
  const R = (f) => fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", f), "utf8"), tr = R("trade.js");
  const cut = (s, head) => { const i = s.indexOf(head); if (i < 0) throw new Error("找不到 " + head); return s.slice(i, s.indexOf("\n}\n", i) + 2); };
  const E = { ok: false, error: "APP_UPDATING" }, W = { unx: false };
  const say = new Function("W", "const window = { blave: { platform: 'win32' } }, t = (k, v) => k + (v ? ':' + JSON.stringify(v) : ''), TR = { env: 'local', haltNot: 0 }, TR_BAGS = { local: { st: { alive: true } }, cloud: {} }, CXF = { venue: 'okx' }, trVenueLabel = (x) => x, trRejectCode = () => null, trWholeReport = () => ({}), trAnyUnx = () => W.unx;\n"
    + /const TR_UNDELIVERED = [^\n]*\n/.exec(tr)[0] + ["function trErrorKind(", "function trKindOf(", "function trSendError(", "function cxSendFail(", "function cxSendFailText(", "function trStopUnx("].map((h) => cut(tr, h)).join("\n") + "\nreturn { trErrorKind, trSendError, cxSendFail, cxSendFailText, trStopUnx };")(W);
  t("啟動、存金額、解除連接、存下單方式:講「這次沒有送出」,不印代碼;算沒送出(不留過場、不叫人等)", ["start", "save", "unbind", "retest", undefined].every((k) => say.trSendError(E, k, "local") === "tr.updating") && say.trErrorKind("APP_UPDATING") === "undelivered");
  const close = say.trSendError(E, "stop", "local"); W.unx = true; const p = { cmd: "close_all", at: 1 };
  t("平倉:講平倉沒有送出;整台平倉而且有帳戶對不上時換成不叫他再按的那句,只平一個帳戶的不換", close === "tr.updatingClose" && say.trStopUnx(p, close) === "tr.updatingCloseUnx" && say.trStopUnx({ ...p, acct: "okx" }, close) === close);
  t("連接帳戶的框(兩條不經過 trSendError 的)也講這句", say.cxSendFail(E) === "tr.updating" && say.cxSendFailText({ code: "SEND_FAILED", detail: { error: "APP_UPDATING" } }) === "tr.updating");
  t("解除連接先平倉:用平倉那句(kind stop)", /const away = trNotOwner\(res\) \|\| \(res && \(res\.error === "TEAM_HOST_ACCESS_LOST" \|\| res\.error === "APP_UPDATING"\)\);/.test(tr));
  t("自己查表出句的框(統一、永豐、群益、富邦、達錢、Hyperliquid)與組合最佳化也認得這個代碼", ["president.js", "sinopac.js", "capital_local.js", "fubon.js"].every((f) => /APP_UPDATING: "tr\.updating"/.test(R(f))) && /APP_UPDATING: "tr\.updating", DAEMON_DOWN: "cx\.down"/.test(tr) && /code === "APP_UPDATING" \? "tr\.updating"/.test(R("touchance.js")) && /e === "APP_UPDATING" \? t\("tr\.updating"\)/.test(R("portfolio.js")));
  t("設定頁那句:Windows 用 up.sch.lead.win、Mac 照舊那句", /if \(window\.blave\.platform === "win32"\) \{ const tip = \$\("set-upsch-tip"\);[^\n]*"up\.sch\.lead\.win"/.test(R("app.js")) && /id="set-upsch-tip" role="tooltip" data-i18n="up\.sch\.lead"/.test(R("index.html")));
  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
