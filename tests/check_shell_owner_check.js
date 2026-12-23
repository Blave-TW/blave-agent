// 送到雲端主機的指令都帶「開框那一刻是誰的哪一台」,對不上就不送、收框、看得到一句(安全稽核 r14 P1-1 複核;真錢)。
//   ① cloud.js:換人、換主機都認得出來;畫面 trade.js 是同一條算式  ② cloudcmd.js:輪到自己、POST 之前才比  ③ main.js cloud-send 接起來跑
//   ④ 畫面:暫停、全部平倉、啟動、解除、刪策略的框  ⑤ 主行程先看到換了  ⑥ 等回條時換了
//   存金額那幾個框與「存 A 的回覆晚到,不動 B」在 check_shell_save_account.js
// 跑法:node tests/check_shell_owner_check.js
const fs = require("fs"), path = require("path"), SH = path.join(__dirname, "..", "shell");
const { world, T0 } = require("./_macct_world.js"), CL = require(path.join(SH, "cloud.js")), CC = require(path.join(SH, "cloudcmd.js"));
let red = 0; const J = JSON.stringify, ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + J(info))); if (!c) red++; };
const TEAM = (uid) => ({ role: "member", owner_uid: uid, owner_name: "X", team_config_version: "ab" }), OWNER = { role: "owner", owner_uid: null, owner_name: null, team_config_version: "ab" };
const tick = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };

function mainWorld() {
  const m = { who: "a", team: null, posts: [], pushes: 0, gate: null };
  const creds = () => (m.who ? { token: "t" + m.who, appSecret: "s", who: m.who } : null);
  m.host = CL.createCloudHost({ apiBase: "", getCreds: creds, setTimer: () => 0, clearTimer() {}, onChange: () => { m.pushes++; }, post: async () => { if (m.stateGate) await m.stateGate; return { status: 200, body: { machine: { state: "running" }, portfolio: { config: {} }, portfolio_stale: false, strategies_summary: [], team_host: m.team } }; } });
  m.cmd = CC.createCloudCmd({ apiBase: "", getCreds: creds, setTimer: (f) => { f(); return 0; }, post: async (u, b) => { if (u.endsWith("/ack")) return { status: 200, body: { status: "done", ok: true, result: {} } }; m.posts.push([b.token, b.cmd]); if (m.gate) await m.gate; return { status: 200, body: { status: "queued", id: "q".repeat(32) } }; } });
  const src = fs.readFileSync(path.join(SH, "main.js"), "utf8"), i = src.indexOf("  const cloudDenied = {"), end = "  }, cloudDenied);\n", body = src.slice(i, src.indexOf(end, i) + end.length);
  let h = null; new Function("handle", "require", "cloudCmd", "cloudHost", "TEAM_ON", body)((_n, f) => { h = f; }, (x) => require(path.join(SH, x)), () => m.cmd, () => m.host, true);
  m.send = (cmd, args, own) => h(null, cmd, args || {}, null, null, own); m.key = () => CL.ownerKeyOf(m.host.snapshot());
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
  return { w, S: w.S, box, press, poll: async () => { w.run("ENV.cloudDirty = true; trPoll()"); await tick(); }, person: () => { w.st.cloud.epoch = 2; }, host: () => { w.st.cloud.team_host = o.team ? null : TEAM(5); },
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
  for (const [name, [o, open, cmds, stay]] of Object.entries(BOX)) {
    { const p = page(o), x = open(p); await p.poll(); const still = !!p.box() && !p.box().single; await p.press(x, stay);
      ok(name + ":沒換 → 框留著、照送,帶著是誰的", still && J(p.cmds()) === J(cmds) && p.w.sent.every((s) => s[5] === 1) && p.told() === "", [still, p.w.sent, p.told()]); }
    for (const [how, team] of [["person"], ["host"], ["host", TEAM(5)]]) for (const polled of [false, true]) {
      const p = page(Object.assign({ team }, o)), x = open(p), old = p.box(); p[how]();
      if (polled) await p.poll(); const shut = p.box() !== old, said = p.told(); if (polled) { x.onOk(); await tick(); } else await p.press(x, stay);
      const want = team ? "team.accessLost" : "macct.changed", now = p.told(); await p.poll();
      ok(name + ":" + (how === "person" ? "換了人" : team ? "失去團隊主機、換回自己的" : "換到團隊主機") + (polled ? "、輪詢過 → 框收掉、講沒送出;舊的鈕再按也不送" : "、還沒輪詢就按 → 不送、收框、講沒送出") + ",下一輪還看得到",
        p.w.sent.length === 0 && (!polled || (shut && said === want)) && now === want && p.told() === want && !p.S.pending && !Object.keys(p.S.pendBy || {}).length, [p.w.sent, shut, said, now, p.told(), p.S.pending]); }
  }
  // ── ⑤ 主行程先看到換了 ──
  for (const [name, [o, open, cmds, stay]] of Object.entries(BOX)) { let p = null; p = page(Object.assign({}, o, { reply: () => { p.person(); return { ok: false, error: "OWNER_CHANGED", kind: "undelivered" }; } })); const x = open(p); await p.press(x, stay); const now = p.told(); await p.poll();
    ok(name + ":畫面還不知道、主行程沒送 → 講沒送出,下一輪還看得到,過場收掉", J(p.cmds()) === J(cmds) && now === "macct.changed" && p.told() === "macct.changed" && !p.S.pending && !p.S.unbinding && !Object.keys(p.S.pendBy || {}).length && !p.w.run("CDEL.busy.size"), [p.cmds(), now, p.told(), p.S.pending]); }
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
  // 別的框開著:不蓋掉它,寫在頁首
  { const p = page(); p.w.run("trAskStop")(null); const x = p.box(); p.w.run("confirmBox")({ title: "other", lines: [], onOk() {} }); p.host(); x.onOk(); await tick(); await p.poll();
    ok("講的時候別的框開著 → 不蓋掉,寫在頁首", p.box().title === "other" && p.head() === "macct.changed" && p.w.sent.length === 0, [p.box().title, p.head()]); }
  // ── 換了主機:上一台的草稿、選到一半的下單方式都丟掉 ──
  { const p = page(); p.S.edits = { btc: 700 }; p.S.exec = { edit: "twap", err: null, raw: "7" }; await p.poll(); const kept = J(p.S.edits); p.host(); await p.poll();
    ok("沒換時草稿不動;換了主機就丟掉", kept === J({ btc: 700 }) && J(p.S.edits) === "{}" && p.S.exec.edit === null && p.S.exec.raw === null, [kept, p.S.edits, p.S.exec]); }
  done = true; console.log(red ? red + " FAIL" : "ALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
