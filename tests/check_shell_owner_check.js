// 送到雲端主機的指令都帶「開框那一刻是誰的哪一台」,對不上就不送、收框、看得到一句(安全稽核 r14 P1-1 複核;真錢)。
//   ① cloud.js:換人、換主機都認得出來;畫面 trade.js 是同一條算式  ② cloudcmd.js:輪到自己、POST 之前才比  ③ main.js cloud-send 接起來跑
//   ④ 畫面:暫停、全部平倉、啟動、解除、刪策略的框  ⑤ 主行程先看到換了  ⑥ 等回條時換了
//   ②b 主行程帶著「以為是哪一台」送,api 說換了(HOST_CHANGED)→ 沒送出,等新的信封才交給畫面
//   ⑦ 連交易所(一般、Hyperliquid、群益、永豐)、送上雲端／拉回、出入金:主行程每一條都比  ⑧ 連接框、送上雲端的框、出入金小框:換了就收
//   存金額那幾個框與「存 A 的回覆晚到,不動 B」在 check_shell_save_account.js
// 跑法:node tests/check_shell_owner_check.js
const fs = require("fs"), path = require("path"), SH = path.join(__dirname, "..", "shell");
const { world, T0 } = require("./_macct_world.js"), CL = require(path.join(SH, "cloud.js")), CC = require(path.join(SH, "cloudcmd.js"));
let red = 0; const J = JSON.stringify, ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + J(info))); if (!c) red++; };
const TEAM = (uid) => ({ role: "member", owner_uid: uid, owner_name: "X", team_config_version: "ab" }), OWNER = { role: "owner", owner_uid: null, owner_name: null, team_config_version: "ab" };
const tick = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };

function mainWorld() {
  const m = { who: "a", team: null, real: undefined, hosts: [], posts: [], urls: [], pushes: 0, gate: null };
  const creds = () => (m.who ? { token: "t" + m.who, appSecret: "s", who: m.who } : null);
  m.host = CL.createCloudHost({ apiBase: "", getCreds: creds, setTimer: () => 0, clearTimer() {}, onChange: () => { m.pushes++; }, post: async (u, b) => { m.urls.push(u); if (/flow/.test(u)) { m.hosts.push(b.host_owner); if (m.real !== undefined && b.host_owner !== m.real) { m.team = m.next; return { status: 409, body: { error_code: "HOST_CHANGED" } }; } } if (m.stateGate) await m.stateGate; return { status: 200, body: { machine: { state: "running" }, portfolio: { config: {} }, portfolio_stale: false, strategies_summary: [], team_host: m.team } }; } });
  m.cmd = CC.createCloudCmd({ apiBase: "", getCreds: creds, setTimer: (f) => { f(); return 0; }, post: async (u, b) => { if (u.endsWith("/ack")) return { status: 200, body: { status: "done", ok: true, result: {} } }; m.hosts.push(b.host_owner); if (m.real !== undefined && b.host_owner !== undefined && b.host_owner !== m.real) { m.team = m.next; return { status: 409, body: { error_code: "HOST_CHANGED" } }; } m.posts.push([b.token, b.cmd]); if (m.gate) await m.gate; return { status: 200, body: { status: "queued", id: "q".repeat(32) } }; } });
  // main.js 的原文:比對那一個送出口 + 每一條會送到雲端主機的 handle。檔案、對話框、策略檔、Hyperliquid 的網路那一段用假的
  const src = fs.readFileSync(path.join(SH, "main.js"), "utf8"), cut = (a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i); if (i < 0 || j < 0) throw new Error("main.js 找不到 " + a); return src.slice(i, j + b.length); };
  const body = [cut("function cloudConnectArgs(", "\n}\n"), cut("  const lostOwner = ", "\n  };\n"), cut('  handle("flow-write"', "\n"), cut("  const cloudDenied = {", "  }, cloudDenied);\n"), cut('  handle("transfer-up", ', "}, xfDenied);\n"), cut('  handle("transfer-down"', "}, xfDenied);\n"),
    cut('  handle("cloud-connect"', "}, cxDenied);\n"), cut("    const spCloud = () =>", 'handle("sinopac-cloud-step", (_e, name, owner) => spCloud().step(String(name || ""), owner), spDenied);\n'), cut('  handle("hl-connect"', "}, hlDenied);\n"), cut("  const capital = () =>", 'handle("capital-unbind", (_e, owner) => capital().unbind(owner), capDenied);\n')].join("\n");
  const h = {}, denied = { ok: false, code: "NOT_ALLOWED" }, xfer = { up: (d) => d.send("strategy_import", {}, null, {}), down: (d) => d.send("strategy_export", {}, null, {}) };
  const env = { handle: (n, f) => { h[n] = f; }, require: (x) => (x === "./transfer" ? xfer : require(path.join(SH, x))), cloudCmd: () => m.cmd, cloudHost: () => m.host, TEAM_ON: true, xfDenied: denied, cxDenied: denied, spDenied: denied, hlDenied: denied, capDenied: denied, _spCloud: null, _capital: null,
    cloudHandoffOn: () => true, xfName: () => true, xfUsesUserData: () => false, WS: "/none", tm: () => ({ track() {} }), stratDataSources: () => [], tradeHost: () => ({}), clearBookArg: () => ({}), siteLang: () => "zh", hlOpen: () => true,
    hyperliquid: () => ({ connect: async (a) => { if (a.env !== "cloud" || a.guard()) { m.posts.push(["hl", a.env]); return { code: "OK" }; } return { code: "OWNER_CHANGED" }; } }),
    app: { getPath: () => "/d" }, BrowserWindow: { getAllWindows: () => [null] }, dialog: { showOpenDialog: async () => ({ canceled: false, filePaths: ["/d/a.pfx"] }) }, path, fs: { statSync: () => ({ size: 5 }), readFileSync: () => Buffer.from("PFXv1") } };
  new Function(...Object.keys(env), body.replace("const capDenied = { code: \"NOT_ALLOWED\" };", ""))(...Object.values(env));
  m.call = (name, ...a) => h[name](null, ...a);
  m.send = (cmd, args, own) => m.call("cloud-send", cmd, args || {}, null, null, own); m.key = () => CL.ownerKeyOf(m.host.snapshot());
  return m;
}
// 畫面:單帳戶(multi = 三個帳戶)。看得到的那一句 = 「知道了」框或頁首
function page(o) {
  o = o || {};
  const cfg = o.multi ? { amounts: { btc: 500 }, exchanges: { btc: "binance" }, allocations: { btc: { binance: 500, okx__a2: 200, okx__a3: 9 } } } : { amounts: { btc: 500 }, exchanges: { btc: "binance" } };
  const w = world({ env: "cloud", hold: o.hold, reply: o.reply, report: { can_wait_start: true, config: cfg, states: { btc: { symbol: "BTCUSDT", position: 1 } }, halt: o.halted ? { halted: true, source: "web" } : {} } });
  if (!o.multi) { delete w.report.trade_accounts; delete w.report.venues.okx__a2; delete w.report.venues.okx__a3; }
  Object.assign(w.st.cloud, { code: "OK", epoch: 1, team_host: o.team || null });
  w.run(`__S.listLoaded = true; __S.epoch = trOwnerEp(__S); __S.list = [{ name: "btc", displayName: "btc", symbol: "BTCUSDT", market: "swap", universe: [] }]; presFirstGate = undefined; trPresWip = trCapWip = trSpWip = () => null; trCloudListOk = () => true; $("cx-scrim").hidden = $("ps-scrim").hidden = true;
    delClose = () => { const c = delCtx; delCtx = null; $("del-scrim").hidden = true; if (c && c.onCancel && !c.acted) c.onCancel(); };
    confirmBox = (b) => { delCtx = { box: b, owned: b.owned, onCancel: b.onCancel, stay: b.stay }; $("del-scrim").hidden = false; }`);
  const box = () => { const c = w.run("delCtx"); return c && c.box; };
  // 同真的共用框:stay 的框按了不收,其他先收再叫;alt.stay 同
  const press = async (x, stay) => { const c = w.run("delCtx"); if (!stay) { c.acted = true; w.run("delClose()"); } x.onOk(); await tick(); };
  return { w, S: w.S, box, press, poll: async () => { w.run("ENV.cloudDirty = true; trPoll()"); await tick(); }, person: () => { w.st.cloud.epoch = 2; }, other: () => { w.st.cloud.team_host = TEAM(6); }, host: () => { w.st.cloud.team_host = o.team ? null : TEAM(5); },
    told: () => { const b = box(); return b && b.single ? b.lines.join() : ""; }, head: () => w.S.alertText, cmds: () => w.sent.map((x) => x[0]) };
}

let done = false; process.on("exit", (c) => { if (!done && !c) { console.log("FAIL  沒跑完(在等一個不會回來的指令)"); process.exitCode = 1; } });
(async () => {
  // ── ① ──
  { const p = page(), k = p.w.run("trOwnerKey"), T = [{ epoch: 0, team_host: null }, { epoch: 3 }, { epoch: 3, team_host: OWNER }, { epoch: 3, team_host: TEAM(5) }, { epoch: 3, team_host: TEAM(null) }];
    ok("畫面與主行程算出同一個值;單人主機、自己是擁有者 = epoch 原值", T.every((c) => k(c) === CL.ownerKeyOf(c)) && k(T[0]) === 0 && k(T[1]) === 3 && k(T[2]) === 3 && J(T.slice(3).map(k)) === J(["3|u5", "3|u"]), T.map(k)); }
  { const m = mainWorld(); await m.host.refresh(true); const own = m.key(), n = m.pushes; m.team = OWNER; await m.host.refresh(true); const same = m.host.isOwner(own); m.team = TEAM(5); await m.host.refresh(true); const t5 = m.key(), pushed = m.pushes > n; m.team = TEAM(6); await m.host.refresh(true); const t6 = m.host.isOwner(t5); m.team = null; await m.host.refresh(true); const back = m.host.isOwner(own), old = m.host.isOwner(t5);
    m.who = "b"; const swapped = m.host.isOwner(own); await m.host.refresh(true); const after = m.host.isOwner(own); m.who = null; const unread = m.host.isOwner(m.key());
    ok("主行程:開關自己的團隊照舊;換到團隊主機、換一台團隊主機、換回來都分得出來,而且馬上推給畫面", same && t5 !== own && pushed && !t6 && back && !old, [same, own, t5, pushed, t6, back, old]);
    ok("主行程:鑰匙圈已經是另一個人、信封還沒換 → 不是;換完 → 不是;鑰匙圈讀不到不算換人;沒帶 → 不是", !swapped && !after && unread && !m.host.isOwner(undefined) && !m.host.isOwner(null), [swapped, after, unread]); }
  // ── ② ③ ──
  { const m = mainWorld(); await m.host.refresh(true); const own = m.key(), a = await m.send("halt", {}, own);
    ok("cloud-send:沒換 → 照送", a.ok === true && J(m.posts) === J([["ta", "halt"]]), [a, m.posts]);
    m.who = "b"; const b = await m.send("close_all", {}, own);
    ok("cloud-send 那一小段空檔:新登入已存好、畫面還沒收到 → 不送,而且主行程馬上丟掉上一個人的狀態", b.ok === false && b.error === "OWNER_CHANGED" && b.kind === "undelivered" && m.posts.length === 1 && m.host.snapshot().epoch !== own, [b, m.posts]);
    await tick(); m.team = TEAM(5); await m.host.refresh(true); const t5 = m.key(); m.team = null; await m.host.refresh(true); const c = await m.send("amounts", { amounts: { a: 1 } }, t5), d = await m.send("resume", {}, undefined);
    ok("cloud-send:主機換了、或沒帶是誰的 → 不送", c.error === "OWNER_CHANGED" && d.error === "OWNER_CHANGED" && m.posts.length === 1, [c, d, m.posts]); }
  { const m = mainWorld(); let go; await m.host.refresh(true); const own = m.key(); m.gate = new Promise((r) => { go = r; }); const a = m.send("amounts", { amounts: { a: 1 } }, own); await tick(); const b = m.send("resume", {}, own); await tick(); m.team = TEAM(5); await m.host.refresh(true); m.gate = null; go(); const r = [await a, await b];
    ok("排在前一則後面時主機換了 → 輪到它才比,不送", r[0].ok && r[1].error === "OWNER_CHANGED" && m.posts.length === 1, [r, m.posts]); }
  // ── ②b:信封還沒換、伺服器上已經換了。m.real = api 現在解析出來的那台,m.next = 下一份信封的 team_host ──
  // 送成功後主行程自己會重讀一次,等它回來再換主機
  { const m = mainWorld(); await m.send("halt", {}, m.key()); await m.host.refresh(true); await m.send("halt", {}, m.key()); await tick(); m.team = OWNER; await m.host.refresh(true); await m.send("halt", {}, m.key()); await tick(); m.team = TEAM(5); await m.host.refresh(true); await m.send("halt", {}, m.key()); await tick(); m.team = TEAM(null); await m.host.refresh(true); const r = await m.send("halt", {}, m.key());
    ok("帶的是畫面以為的那台:還沒有信封不帶;自己的、自己開的團隊 = self;團隊主機 = 擁有者 uid;擁有者讀不到不帶、暫停照送", J(m.hosts) === J([undefined, "self", "self", 5, undefined]) && r.ok, m.hosts); }
  for (const cmd of ["halt", "close_all", "amounts", "resume"]) for (const [name, from, real, next, key] of [["自己 → 團隊主機", null, 5, TEAM(5), "1|u5"], ["團隊主機 → 自己", TEAM(5), "self", null, 1]]) { const m = mainWorld(); m.team = from; await m.host.refresh(true); m.real = real; m.next = next; const r = await m.send(cmd, cmd === "amounts" ? { amounts: { a: 1 } } : {}, m.key()), after = String(m.key()).split("|")[1];
    ok(cmd + "," + name + ":沒送到現在那台,回 OWNER_CHANGED;交回畫面時信封已經是新的", r.error === "OWNER_CHANGED" && r.kind === "undelivered" && m.posts.length === 0 && after === String(key).split("|")[1], [r, m.posts, after]); }
  { const m = mainWorld(); await m.host.refresh(true); m.real = 5; m.next = TEAM(5); const r = await m.call("flow-write", "cloud", "unmark", { venue: "president", day: "2026-12-10" }, m.key());
    ok("出入金同一套", r.ok === false && r.code === "OWNER_CHANGED" && J(m.hosts) === J(["self"]) && /\|u5$/.test(m.key()), [r, m.hosts, m.key()]); }
  { const m = mainWorld(); await m.host.refresh(true); m.real = 5; m.next = TEAM(5); m.stateGate = new Promise(() => {}); const t0 = Date.now(), r = await m.send("halt", {}, m.key()), ms = Date.now() - t0;
    ok("新的信封一直不來 → 最多等 3 秒就講,不讓沒送出的暫停卡著", r.error === "OWNER_CHANGED" && ms >= 2900 && ms < 6000, [r, ms]); }
  { const pre = fs.readFileSync(path.join(SH, "preload.js"), "utf8"), app = fs.readFileSync(path.join(SH, "renderer", "app.js"), "utf8"), ver = fs.readFileSync(path.join(SH, "renderer", "versions.js"), "utf8");
    ok("preload 帶過去;直接叫 cloudSend 的更新雲端主機也帶;還原版本的框記得是誰的", /cloudSend: \(cmd, args, requestId, configVersion, owner\) => ipcRenderer\.invoke\("cloud-send", cmd, args, requestId, configVersion, owner\)/.test(pre) && (app.match(/cloudSend\(/g) || []).length === 1 && /cloudSend\("workspace_update", \{\}, null, null, trOwnerKey\(c\)\)/.test(app) && /opener, onCancel, owned \};/.test(app) && /side === "cloud" \? trOwned\(box\) : box/.test(ver));
    const p = page(), got = [], api = p.w.run("envApi")("cloud", { cloudStatus: async () => p.w.st, cloudSend: async (...a) => { got.push(a); return { ok: true }; } }); await api.tradeStatus(); await api.tradeSend("retest_accounts", {}); await api.tradeSend("halt", {}, null, null, undefined, "1|u9");
    ok("envApi:沒指定 = 畫面手上這一份;有指定照指定的", got[0][4] === 1 && got[1][4] === "1|u9", got); }
  // ── ④ ──
  const BOX = {
    "暫停": [{}, (p) => { p.w.run("trAskStop")(null); return p.box(); }, ["halt"]],
    "全部平倉": [{}, (p) => { p.w.run("trAskStop")(null); return p.box().alt; }, ["close_all"]],
    "啟動": [{ halted: true }, (p) => { p.w.run("trAskStart")(null); return p.box().choices.find((x) => x.id === "wait"); }, ["resume_wait"], true],
    "這個帳戶的暫停": [{ multi: true }, (p) => { p.w.run("trAskStop")(null, p.w.A("okx__a2")); return p.box(); }, ["halt"]],
    "這個帳戶的全部平倉": [{ multi: true }, (p) => { p.w.run("trAskStop")(null, p.w.A("okx__a2")); return p.box().alt; }, ["close_all"]],
    "這個帳戶的啟動": [{ multi: true, halted: true }, (p) => { p.w.run("trAcctStart")(null, p.w.A("okx__a2")); return p.box().choices.find((x) => x.id === "wait"); }, ["resume_wait"], true],
    "解除": [{}, (p) => { p.w.run("trUnbind")(null); return p.box(); }, ["credentials_remove"]],
    "刪策略": [{}, (p) => { p.S.st.report.config.amounts = {}; p.S.st.report.config.exchanges = {}; p.w.run("cdelAsk")({ name: "btc", displayName: "btc" }, null); return p.box(); }, ["delete_strategy"]],
  };
  // 換了人 / 自己的 → 團隊的 / 團隊的 → 自己的 / 團隊的 → 另一個團隊的。暫停與平倉多講一句原本那台可能還在下單
  const HOWS = [["person"], ["host"], ["host", TEAM(5)], ["other", TEAM(5)]], stops = (name) => /暫停|平倉/.test(name);
  const SAY = (how, team, stop) => (how === "person" ? "own.signin" + (stop ? "Stop" : "") : team ? (stop ? "own.teamStop" : "team.accessLost") : "own.host" + (stop ? "Stop" : ""));
  const CHG = (how, team) => (how === "person" ? "換了人" : how === "other" ? "換到另一個團隊的主機" : team ? "失去團隊主機、換回自己的" : "換到團隊主機");
  for (const [name, [o, open, cmds, stay]] of Object.entries(BOX)) {
    { const p = page(o), x = open(p); await p.poll(); const still = !!p.box() && !p.box().single; await p.press(x, stay);
      ok(name + ":沒換 → 框留著、照送,帶著是誰的", still && J(p.cmds()) === J(cmds) && p.w.sent.every((s) => s[5] === 1) && p.told() === "", [still, p.w.sent, p.told()]); }
    for (const [how, team] of HOWS) for (const polled of [false, true]) {
      const p = page(Object.assign({ team }, o)), x = open(p), old = p.box(); p[how]();
      if (polled) await p.poll(); const shut = p.box() !== old, said = p.told(); if (polled) { x.onOk(); await tick(); } else await p.press(x, stay);
      const want = SAY(how, team, stops(name)), now = p.told(); await p.poll();
      ok(name + ":" + CHG(how, team) + (polled ? "、輪詢過 → 框收掉、講沒送出;舊的鈕再按也不送" : "、還沒輪詢就按 → 不送、收框、講沒送出") + ",下一輪還看得到",
        p.w.sent.length === 0 && (!polled || (shut && said === want)) && now === want && p.told() === want && !p.S.pending && !Object.keys(p.S.pendBy || {}).length, [p.w.sent, shut, said, now, p.told(), p.S.pending]); }
  }
  // ── ⑤ 主行程先看到換了。啟動的框按了還開著,重讀又沒換(框不收)→ 那一句退到頁首(trOwnerTell)──
  for (const [name, [o, open, cmds, stay]] of Object.entries(BOX)) for (const seen of [true, false]) { let p = null; p = page(Object.assign({}, o, { reply: () => { if (seen) p.person(); return { ok: false, error: "OWNER_CHANGED", kind: "undelivered" }; } })); const x = open(p); await p.press(x, stay); const said = () => (stay && !seen ? p.head() : p.told()), now = said(), want = (seen ? "own.signin" : "own.any") + (stops(name) ? "Stop" : ""); await p.poll();
    ok(name + ":畫面還不知道、主行程沒送" + (seen ? "" : ",重讀還是原本那一份 → 兩種都講") + " → 講沒送出,下一輪還看得到,過場收掉", J(p.cmds()) === J(cmds) && now === want && said() === want && !p.S.pending && !p.S.unbinding && !Object.keys(p.S.pendBy || {}).length && !p.w.run("CDEL.busy.size"), [p.cmds(), now, p.told(), p.S.pending]); }
  // ── ⑥ 等回條時換了 ──
  { const p = page({ hold: ["close_all"] }); p.w.run("trAskStop")(null); await p.press(p.box().alt); p.host(); await p.poll(); const quiet = p.told(); p.w.held[0].go({ ok: false, error: "UNKNOWN_RESULT", kind: "unknown", requestId: "RID-A" }); await tick(); const ids = J(p.S.reqIds);
    p.w.run("trAskStop")(null); p.press(p.box().alt); await tick(); const s = p.w.sent[1];
    ok("全部平倉在途時換了主機 → 舊的編號不留;新主機的平倉是新的一則、不會被當重複", quiet === "" && ids === "{}" && !!s && s[2] === null && s[5] === "1|u5", [quiet, ids, p.w.sent]);
    const p2 = page({ hold: ["close_all"] }); p2.w.run("trAskStop")(null); await p2.press(p2.box().alt); p2.host(); await p2.poll(); p2.w.run("trAskStop")(null); p2.press(p2.box().alt); await tick(); p2.w.held[0].go({ ok: true, result: {} }); await tick(); const flying = Object.keys(p2.S.sending); p2.w.held[1].go(); await tick();
    ok("…舊主機那一趟晚回來,不會把新主機在途的那一趟放掉", J(flying) === J(["close_all"]) && p2.w.sent.length === 2 && !Object.keys(p2.S.sending).length, [flying, p2.cmds()]); }
  { let n = 0, p = null; p = page({ reply: (cmd) => { if (cmd === "halt" && !n++) { p.host(); return { ok: true, duplicate: true, result: {} }; } return { ok: false, error: "OWNER_CHANGED", kind: "undelivered" }; } }); p.w.run("trAskStop")(null); await p.press(p.box());
    ok("暫停被當重複、補送那一則也帶開框時的,不拿現在的", p.w.sent.length === 2 && p.w.sent.every((s) => s[5] === 1), p.w.sent); }
  { const p = page({ hold: ["amounts"], halted: true }); p.w.run("trSaveStart")(p.S, { sending: { btc: 500 }, cmd: "resume_wait", how: "h", redraw() {} }); await tick(); p.host(); p.w.held[0].go(); await tick(); await p.poll();
    ok("沿用金額啟動:存金額在途時換了主機 → 啟動不送", J(p.cmds()) === J(["amounts"]) && !p.S.pending, [p.cmds(), p.S.pending]); }
  { const p = page({ hold: ["close_then_unbind"] }); p.w.run("trUbClose")(p.S, "binance", [], null, false); await tick(); const running = p.box().title === "tr.ub.runTitle"; p.host(); await p.poll();
    ok("平倉並解除已經送出、框在等 → 換了主機就收框,不說沒送出", running && !p.box() && p.S.ub === null && p.head() === "", [running, p.box() && p.box().lines, p.S.ub, p.head()]); }
  for (const seen of [true, false]) { let p = null; p = page({ reply: () => { if (seen) p.host(); return { ok: false, error: "OWNER_CHANGED", kind: "undelivered" }; } }); await p.w.run("trUbClose")(p.S, "binance", [], null, false); await tick(); const now = p.told() || p.head();
    ok("平倉並解除,主行程沒送" + (seen ? "" : "(分不出是哪一種)") + " → 「平倉中」的框收掉、講原本那台可能還在下單", now === (seen ? "own.hostStop" : "own.anyStop") && (!p.box() || p.box().single) && p.S.ub === null, [now, p.box() && p.box().title, p.S.ub]); }
  { const p = page(), E = (e, kind) => p.w.run("trSendError")({ error: e, kind: "undelivered" }, kind, "cloud");
    const say = () => ["stop", "save", "start"].map((k) => E("TEAM_HOST_ACCESS_LOST", k)), own = say(); p.w.st.cloud.team_host_unread = true; const odd = say(); p.w.st.cloud.team_host_unread = false; const e0 = p.w.st.cloud.epoch; p.w.st.cloud.epoch = null; const none = say(); p.w.st.cloud.epoch = e0; p.w.st.cloud.code = "UNAUTHORIZED"; const bad = say(); p.w.st.cloud.code = "OK"; p.host();
    ok("失去團隊存取:畫面已經是他自己那台 → 講這裡只能暫停、其他去網頁,不叫他找建立者", J(own) === J(["own.selfStop", "own.selfSave", "own.self"]), own);
    ok("…讀不到是誰的主機(看不懂團隊那一欄、還沒有信封、這一輪沒讀到)→ 用分不出是哪一種的句子,不當成自己那台", J(odd) === J(["own.anyStop", "own.anySave", "own.any"]) && J(none) === J(odd) && J(bad) === J(odd) && CL.hostClaimOf({ code: "UNAUTHORIZED", epoch: 1 }) === null, [odd, none, bad]);
    { const LOST = () => ({ ok: false, error: "TEAM_HOST_ACCESS_LOST", kind: "undelivered" }), ub = async (o, id, f) => { const q = page(Object.assign({ reply: LOST }, o)); if (f) f(q); await q.w.run("trUbClose")(q.S, id, [], null, false); await tick(); return o.multi ? (q.S.acctErrs[id] || {}).text : q.head(); };
      const acct = (id) => (q) => { q.w.report.trade_accounts.find((a) => a.id === id).halt = { halted: true, source: "web" }; }, old = (q) => { q.w.st.alive = false; };
      const got = [await ub({}, "binance"), await ub({ halted: true }, "binance"), await ub({ halted: true }, "binance", old), await ub({ multi: true }, "okx__a2"), await ub({ multi: true }, "okx__a2", acct("okx__a2")), await ub({ multi: true }, "okx__a2", acct("okx__a3")), await ub({ multi: true, halted: true }, "okx__a2"), await ub({ halted: true, team: TEAM(5) }, "binance")];
      ok("平倉並解除被擋:自己那台、或只解除的那個帳戶已暫停 → 不講可能還在下單;沒暫停、暫停的是別的帳戶、回報是舊的 → 照講;還是團隊主機照舊", J(got) === J(["own.selfStop", "own.self", "own.selfStop", "own.selfStop", "own.self", "own.selfStop", "own.self", "own.teamStop"]), got);
      const cl = []; for (const halted of [false, true]) { const c = page({ reply: LOST, halted }); c.w.run("trAskStop")(null); await c.press(c.box().alt); cl.push([c.cmds().join(), c.head()]); }
      ok("…「暫停並關閉部位」同一個判法", J(cl) === J([["close_all", "own.selfStop"], ["close_all", "own.self"]]), cl); }
    ok("只拿得到代號時:暫停與平倉、存金額、其他各一句(畫面還是團隊主機)", J([E("OWNER_CHANGED", "stop"), E("OWNER_CHANGED", "save"), E("OWNER_CHANGED", "connect"), E("TEAM_HOST_ACCESS_LOST", "stop"), E("TEAM_HOST_ACCESS_LOST", "start")]) === J(["own.anyStop", "own.anySave", "own.any", "own.teamStop", "team.accessLost"])); }
  // 失去團隊存取的人停自己那台(api own_host):機器確認停了,頁首才講停的是哪一台
  { const OWN = { ok: true, result: {}, ownHost: true }, head = (p) => { p.w.run("trPaintHeadText()"); return p.w.$("tr-desc").textContent; }, stopped = (p) => { p.w.report.halt = { halted: true, source: "web", at: new Date(p.w.now() + 1000).toISOString() }; };
    const run = async (o, acct, reply) => { const p = page(Object.assign({}, o, { reply: () => reply })); p.w.run("trAskStop")(null, acct ? p.w.A(acct) : undefined); await p.press(p.box()); await p.poll(); const early = head(p);
      if (acct) p.w.report.trade_accounts.find((x) => x.id === acct).halt = { halted: true, source: "web", at: new Date(p.w.now() + 1000).toISOString() }; else stopped(p); p.w.adv(5000); p.w.st.cloud.reported_at = p.w.now() / 1000; await p.poll(); const said = head(p); return { p, early, said }; };
    const a = await run({}, null, OWN); ok("暫停自己那台:還沒確認停了不講;停了頁首講「自己的停了、團隊的沒停」,不跳框、不是紅字", !/own\.self/.test(a.early) && /own\.selfPaused$/.test(a.said) && !a.p.box() && a.p.head() === "" && J(a.p.cmds()) === J(["halt"]), [a.early, a.said, a.p.head()]);
    a.p.w.report.halt = {}; await a.p.poll(); ok("…後來又在下單了 → 那一句收掉", !/own\.self/.test(head(a.p)), head(a.p));
    const b = await run({}, null, { ok: true, result: {} }); ok("平常暫停自己的主機 → 不出那一句", !/own\.self/.test(b.said), b.said);
    const u = await run({}, null, { ok: false, error: "UNKNOWN_RESULT", kind: "unknown", ownHost: true }); ok("回條沒等到、回報說停了 → 一樣講", /own\.selfPaused$/.test(u.said), u.said);
    const c = await run({ multi: true }, "okx__a2", OWN); ok("只停一個帳戶 → 講是自己那台的哪個帳戶,不講整台停了", !/own\.self/.test(c.early) && /own\.selfPausedAcct/.test(c.said) && c.said.includes("okx__a2"), [c.early, c.said]);
    const d = await run({}, null, OWN); d.p.host(); await d.p.poll(); ok("…接著畫面換到團隊主機 → 那一句不留在別台上", !/own\.self/.test(head(d.p)) && !d.p.S.ownPaused, head(d.p));
    const q = page({ hold: ["halt"] }); q.w.run("trAskStop")(null); q.press(q.box()); await tick(); q.host(); await q.poll(); q.w.held[0].go(OWN); await tick(); stopped(q); await q.poll(); ok("等回條時畫面換到團隊主機、那台剛好也停著 → 不講停的是自己那台", !/own\.self/.test(head(q)), head(q)); }
  { const C = require(path.join(SH, "cloudcmd.js")), Q = (b) => C.interpret({ status: 200, body: Object.assign({ status: "queued", id: "a".repeat(32) }, b) });
    ok("api 的 own_host 只認 true;沒帶就沒有這一欄", Q({ own_host: true }).ownHost === true && !("ownHost" in Q({ own_host: 1 })) && !("ownHost" in Q({})), [Q({ own_host: true }), Q({})]);
    ok("host_owner:看不懂團隊那一欄不可以講 self(講了就停得到自己那台)", CL.hostClaimOf({ code: "OK", team_host: null, team_host_unread: true }) === null && CL.hostClaimOf({ code: "OK", team_host: null, team_host_unread: false }) === "self" && CL.hostClaimOf(null) === null
      && CL.interpret({ status: 200, body: { machine: { state: "running" }, team_host: { role: "??" } } }).team_host_unread === true && CL.interpret({ status: 200, body: { machine: { state: "running" } } }).team_host_unread === false); }
  // 別的框開著:不蓋掉它,寫在頁首
  { const p = page(); p.w.run("trAskStop")(null); const x = p.box(); p.w.run("confirmBox")({ title: "other", lines: [], onOk() {} }); p.host(); x.onOk(); await tick(); await p.poll();
    ok("講的時候別的框開著 → 不蓋掉,寫在頁首", p.box().title === "other" && p.head() === "own.hostStop" && p.w.sent.length === 0, [p.box().title, p.head()]); }
  // ── ⑦ 其他會送到雲端主機的每一條 ──
  { const K = "k".repeat(24), CH = { "連交易所": ["cloud-connect", [{ venue: "okx", apiKey: K, secret: K, passphrase: "pass" }]], "Hyperliquid": ["hl-connect"], "群益存帳密": ["capital-creds", [{ id: "A123456789", pw: "pw1234" }]], "群益的一步": ["capital-step", ["setup"]], "群益匯憑證": ["capital-upload", ["pw"], "capital-pick"], "群益解除": ["capital-unbind", []],
      "永豐送憑證": ["sinopac-cloud-upload", [{ apiKey: K, secret: K, personId: "A123456789", caPassword: "" }], "sinopac-cloud-pick"], "永豐的一步": ["sinopac-cloud-step", ["probe"]], "送上雲端": ["transfer-up", ["btc", null, null]], "拉回這台電腦": ["transfer-down", ["btc", null]], "出入金": ["flow-write", ["cloud", "unmark", { venue: "president", day: "2026-12-10" }]] };
    const go = (m, [ch, a, pick], own) => (pick ? m.call(pick) : Promise.resolve()).then(() => (ch === "hl-connect" ? m.call(ch, { env: "cloud", account: "new", owner: own }) : m.call(ch, ...a, own)));
    const hits = (m) => m.posts.length + m.urls.filter((u) => /flow/.test(u)).length, lost = (r) => [r.code, r.error, r.detail && r.detail.error].includes("OWNER_CHANGED");
    for (const [name, c] of Object.entries(CH)) { const m = mainWorld(); await m.host.refresh(true); const own = m.key(), a = await go(m, c, own), n = hits(m); m.team = TEAM(5); await m.host.refresh(true); const b = await go(m, c, own), t5 = m.key(); m.who = "b"; const d = await go(m, c, t5), e = await go(m, c, undefined); await tick(); const left = m.host.snapshot().epoch;
      ok(name + ":同一個人、同一台才送;換了主機、鑰匙圈換了人、沒帶 → 一次都不送、回 OWNER_CHANGED,而且馬上丟掉上一份", n > 0 && !lost(a) && hits(m) === n && [b, d, e].every(lost) && left !== Number(String(t5).split("|")[0]), [n, hits(m), a, b, d, e]); }
    { const m = mainWorld(); await m.host.refresh(true); const own = m.key(); let n = 0; const real = m.host.isOwner; m.host.isOwner = (k) => ++n < 2 && real(k); await m.call("sinopac-cloud-pick"); const { publicKey } = require("crypto").generateKeyPairSync("rsa", { modulusLength: 2048 }), spki = publicKey.export({ type: "spki", format: "der" }).toString("base64");
      const post = m.cmd.send; m.cmd.send = async (cmd, args, sx, o) => { const r = await post(cmd, args, sx, o); return r.ok && cmd === "sinopac_pfx_key" ? { ok: true, result: { key_id: "0".repeat(32), alg: "RSA-OAEP-256+A256GCM", spki } } : r; };
      const r = await m.call("sinopac-cloud-upload", { apiKey: K, secret: K, personId: "A123456789", caPassword: "" }, own); ok("永豐:拿完公鑰才換主機 → 憑證那一包不送", J(m.posts.map((x) => x[1])) === J(["sinopac_pfx_key"]) && lost(r), [m.posts, r]); }
    { const m = mainWorld(); await m.host.refresh(true); await m.call("flow-write", "local", "unmark", {}, undefined); await m.call("hl-connect", { env: "local", account: "new" }); ok("這台電腦那一邊不比", J(m.posts) === J([["hl", "local"]]), m.posts); }
    const pre = fs.readFileSync(path.join(SH, "preload.js"), "utf8"), rd = (f) => fs.readFileSync(path.join(SH, "renderer", f), "utf8"), cap = rd("capital.js"), sp = rd("sinopac.js");
    ok("preload 每一條都把是誰的哪一台帶過去", ["flow-write", "transfer-up", "transfer-down", "cloud-connect", "capital-creds", "capital-step", "capital-upload", "capital-unbind", "sinopac-cloud-upload", "sinopac-cloud-step"].every((c) => new RegExp('\\(([^)\\n]*, )?owner\\) => ipcRenderer\\.invoke\\("' + c + '"[^\\n]*owner\\)').test(pre)) && /invoke\("hl-connect", [^\n]*owner: a && a\.owner/.test(pre));
    ok("群益、永豐送的每一步都帶開框時那一台(不是現在的)", /capitalCreds\([^\n]*, own\);/.test(cap) && /capitalStep\(name, own\)/.test(cap) && /capitalUpload\(CAP\.ppw, own\)/.test(cap) && /capitalUnbind\(own\)/.test(cap) && /sinopacCloudUpload\([^\n]*, own\);/.test(sp) && /sinopacCloudStep\(name, own\)/.test(sp)
      && (cap.match(/own = CXF\.own/g) || []).length === 3 && (sp.match(/own = CXF\.own/g) || []).length === 2); }
  // ── ⑧ 連接框、送上雲端的框、出入金小框 ──
  const cx = (o) => { const p = page(o); p.S.st.report.venues = {}; p.calls = []; p.gate = null; p.reply = { ok: true, code: "OK", detail: {} }; p.shut = [];
    p.w.run("window").blave.cloudConnect = async (a, own) => { p.calls.push([a.venue, own]); if (p.gate) await p.gate; if (p.during) p.during(); return p.reply; };
    p.w.run('trClosed => { cxModalPaint = () => {}; capForget = presForget = caplForget = spForget = () => {}; const real = cxModalClose; cxModalClose = (x) => { trClosed.push(x); real(x); }; cxModalOpen(null); $("cx-title").textContent = "cx.title"; CXF.venue = "okx"; CXF.apiKey = CXF.secret = CXF.passphrase = "k"; }')(p.shut);
    p.open = () => !p.w.$("cx-scrim").hidden; p.go = async () => { const r = p.w.run("cxConnectCloud")(); await tick(); return r; }; return p; };
  { const p = cx(); await p.poll(); const still = p.open(); await p.go(); ok("連接框:沒換 → 框留著、送出去帶著是誰的,成功才關框", still && J(p.calls) === J([["okx", 1]]) && !p.open() && J(p.shut) === J([true]) && p.told() === "", [still, p.calls, p.shut, p.told()]); }
  for (const [how, team] of HOWS) { const p = cx({ team }); p[how](); await p.poll(); const now = p.told(); await p.poll();
    ok("連接框開著:" + CHG(how, team) + " → 收框、填到一半的金鑰清掉、講沒送出,下一輪還看得到", !p.open() && p.w.run("CXF.apiKey + CXF.secret") === "" && now === SAY(how, team) && p.told() === now && p.box().title === "cx.title" && !p.calls.length && J(p.shut) === J([false]), [p.open(), now, p.told(), p.shut]); }
  for (const seen of [true, false]) { const p = cx(); p.reply = { ok: false, code: "UNDELIVERED", detail: { error: "OWNER_CHANGED", kind: "undelivered" } }; p.during = () => { if (seen) p.host(); }; await p.go(); const now = p.told(); await p.poll();
    ok("連接框按了、主行程沒送" + (seen ? "" : ",重讀還是原本那一份") + " → 收框、講一句", !p.open() && now === (seen ? "own.host" : "own.any") && p.told() === now && J(p.shut) === J([false]), [p.open(), now, p.told(), p.shut]); }
  for (const lost of [true, false]) { const p = cx(); let go; p.gate = new Promise((r) => { go = r; }); p.reply = lost ? { ok: false, code: "UNDELIVERED", detail: { error: "OWNER_CHANGED", kind: "undelivered" } } : { ok: true, code: "OK", detail: {} }; p.w.run("cxConnectCloud")(); await tick(); p.person(); await p.poll(); const quiet = !p.open() && p.told() === "";
    p.w.run("cxModalOpen")(null); go(); await tick(); const mine = p.open();
    ok("連接框送出後還在等時換了人 → 框先收、不說沒送出;" + (lost ? "主行程說沒送,才講" : "舊的那一趟成功,不把新開的框當成連上了、不記到新的這個人"), quiet && mine && p.S.cxSaved == null && (lost ? (p.told() || p.head()) === "own.signin" : p.told() === "" && p.head() === "") && J(p.shut) === J([false]), [quiet, mine, p.S.cxSaved, p.told(), p.head(), p.shut]); }
  for (const polled of [false, true]) { const p = page(); let ran = 0; p.w.run("ENV").cur = "local"; p.w.run("confirmBox")(p.w.run("trOwned")({ title: "ho", lines: [], ownAny: true, onOk: () => { ran++; } })); const x = p.box(); p.host(); if (polled) await p.poll(); else await p.press(x);
    ok("人在這台電腦那一邊,送上雲端的框開著時換了主機" + (polled ? "、輪詢過" : "、還沒輪詢就按") + " → 不送、收框,看得到一句", ran === 0 && p.told() === "own.host" && p.box().title === "ho" && p.box().env === undefined, [ran, p.told(), p.box()]); }
  for (const busy of [false, true]) { const p = page(); let gone = 0; p.w.run("document").removeEventListener = () => {}; p.w.run("(x) => { trFlPopSt = x; }")({ S: p.S, own: 1, title: "tr.fl.title", busy, el: { remove: () => { gone++; }, isConnected: true }, anchor: null }); await p.poll(); const still = gone === 0; p.person(); await p.poll();
    ok("出入金小框開著時換了人 → 收掉" + (busy ? ",已經送出的不說沒送出" : "、講一句"), still && gone === 1 && p.told() === (busy ? "" : "own.signin"), [still, gone, p.told()]); }
  { const ho = fs.readFileSync(path.join(SH, "renderer", "handoff.js"), "utf8"), tr = fs.readFileSync(path.join(SH, "renderer", "trade.js"), "utf8");
    ok("送上雲端／拉回:記開框那一刻的,按確認時帶下去;出入金小框記開的那一刻", /const own = trOwnerEp\(TR_BAGS\.cloud\);\n  confirmBox\(trOwned\(\{\n[^\n]*ownAny: true,/.test(ho) && /hoRun\(dir, id, to, tb === "B", [^\n]*, own\);/.test(ho) && /trFlPopSt = \{ el, anchor, fk, S, own: trOwnerEp\(S\),/.test(tr) && /flowSend\(op, \{ [^\n]* \}, st\.own\)/.test(tr)); }
  // ── 換了主機:上一台的草稿、選到一半的下單方式都丟掉 ──
  { const p = page(); p.S.edits = { btc: 700 }; p.S.exec = { edit: "twap", err: null, raw: "7" }; await p.poll(); const kept = J(p.S.edits); p.host(); await p.poll();
    ok("沒換時草稿不動;換了主機就丟掉", kept === J({ btc: 700 }) && J(p.S.edits) === "{}" && p.S.exec.edit === null && p.S.exec.raw === null, [kept, p.S.edits, p.S.exec]); }
  done = true; console.log(red ? red + " FAIL" : "ALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
