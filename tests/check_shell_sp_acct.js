// 策略頁頭在多帳戶時講的是策略組合正在看的那個帳戶,鈕動的也是它:整支 trade.js 真的跑起來(_macct_world),spView／spStart／spGoCheck／spHead 走原文。
//   選到的帳戶暫停、別的帳戶在跑 → 〔啟動下單〕只啟動那一個(以前按下去是整台的暫停框);整台暫停、重開停住 → 照舊走整台;單帳戶不變
// 跑法:node tests/check_shell_sp_acct.js
const fs = require("fs"), path = require("path"), { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, R = path.join(__dirname, "..", "shell", "renderer"), A2 = "okx__a2";
const po = fs.readFileSync(path.join(R, "portfolio.js"), "utf8"), ho = fs.readFileSync(path.join(R, "handoff.js"), "utf8");
/* 下面都是抽函式來跑:檔案裡任何一處語法壞掉,整頁就不會動,這裡先整份解析一次 */
for (const f of fs.readdirSync(R).filter((x) => x.endsWith(".js"))) { let bad = ""; try { new (require("vm").Script)(fs.readFileSync(path.join(R, f), "utf8")); } catch (e) { bad = String(e); } if (bad) ok(f + " 整份解析得過", false, bad); }
const grab = (src, re) => { const m = re.exec(src); if (!m) throw new Error("找不到 " + re); return m[0]; };
const fn = (src, n) => grab(src, new RegExp("^(?:async )?function " + n + "\\([\\s\\S]*?\\n\\}", "m"));

function page(o) {
  o = o || {};
  const w = world({ env: o.env || "local", a2: o.a2, a3: o.a3, up: o.up, report: Object.assign({ can_wait_start: true, states: { btc: { symbol: "BTCUSDT", position: 1 } },
    config: { amounts: { btc: 500 }, exchanges: { btc: "binance" }, allocations: { btc: Object.assign({ binance: 500, [A2]: 200, okx__a3: 9 }, o.alloc) } } }, o.report) });
  if (o.single) { delete w.report.trade_accounts; delete w.report.venues[A2]; delete w.report.venues.okx__a3; delete w.report.config.allocations; }
  const put = (n, src) => w.run(`${n} = ${src}`);
  ["spView", "spViewAt", "trAcctIdle", "spStart", "spGoCheck", "spStartClosed"].forEach((n) => put(n, fn(po, n)));
  put("spHead", fn(ho, "spHead")); put("SP_HEAD", grab(ho, /^const SP_HEAD = \{[\s\S]*?\n\};/m).replace(/^const SP_HEAD = |;$/g, "")); put("SP_ACCT_ON", grab(po, /^const SP_ACCT_ON = (\[.*?\]);/m).replace(/^const SP_ACCT_ON = |;$/g, "")); put("SP_ACCT_FAIL", grab(po, /^const SP_ACCT_FAIL = (\[.*?\]);/m).replace(/^const SP_ACCT_FAIL = |;$/g, ""));
  w.whole = []; w.feats = [];
  w.run("(o) => { trGoClick = o.go; trackFeature = o.feat; }")({ go: () => { w.whole.push("trGoClick"); return "start"; }, feat: (n) => w.feats.push(n) });
  w.run(`RP = RPC = { name: "btc", data: { stats: {} } }; SP_SAVED_MS = 1500; spMarket = () => "crypto"; spCxOn = () => false; spOffNote = () => null; xpIsTypeB = () => false; hoPaint = () => {};
    trKeyBad = () => ${!!o.keyBad}; ${o.real ? "" : "trPresWip = trCapWip = trSpWip = () => null;"} trCloudListOk = () => true; presFirstGate = undefined; $("cx-scrim").hidden = $("ps-scrim").hidden = true;
    __S.view = ${J(o.view || "tr")}; __S.listLoaded = true; __S.poAcct = ${J(o.at === undefined ? A2 : o.at)}; __S.poNew = ${J(o.fresh || null)}; __S.list = [{ name: "btc", displayName: "btc", hasBacktest: true, symbol: "BTCUSDT", market: "swap", universe: [] }];`);
  w.run("(boxes) => { confirmBox = (b) => { boxes.push(b); delCtx = { box: b }; }; }")(w.boxes);
  w.v = () => w.run("spView")(o.env === "cloud");
  w.head = () => { const v = w.v(); return v.st + (v.btn ? ":" + v.btn.key + (v.btn.off ? ":off" : "") : ""); };
  w.go = () => { const v = w.v(); return w.run("trWith")(w.S, () => w.run("spStart")(v, w.$("rp-go"))); };
  return w;
}
const HALT = { halt: { halted: true, source: "user_macct_a", at: T0 / 1000 - 60 } };

const UHALT = { halt: Object.assign({ user: true }, HALT.halt) };   // 用戶自己按停的:整台啟動帶不起來

(async () => {
  for (const env of ["local", "cloud"]) {
    const tag = env === "cloud" ? "雲端" : "電腦";
    { const w = page({ env, a2: HALT });
      ok(`${tag}:選到的帳戶暫停、別的在跑 → 〔啟動下單〕,不是「自動下單中」`, w.head() === "start:tr.start", w.head());
      w.go(); await w.tick();
      ok(`${tag}:按下去只開那個帳戶的啟動框,不碰整台`, w.whole.length === 0 && w.boxes.length === 1 && /okx__a2/.test(J([w.boxes[0].title, w.boxes[0].ok, w.boxes[0].body, w.$("del-title").textContent])), { whole: w.whole, box: w.boxes.map((b) => [b.title, b.ok, b.body]) });
      w.run("(id) => { __S.poAcct = id; }")("binance");
      ok(`${tag}:換選在跑的那個 → 「自動下單中」`, w.head() === "running", w.head()); }
    { const w = page({ env });
      ok(`${tag}:都在跑 → 「自動下單中」(以前多帳戶一律讀不到)`, w.head() === "running", w.head());
      w.report.config.allocations.btc[A2] = 0;
      ok(`${tag}:這個帳戶沒配這支(別的有配)→ 〔自動下單〕,鈕跟存進去的是同一個帳戶`, w.head() === "add:sp.btn" && w.v().acct === A2, w.v()); }
    /* 真的按下去:spGo → spAmt → spToPo → poAdd → 策略組合,看那個帳戶的表有沒有這支;eth 只有選到的帳戶有(整機的 amounts 沒列到),不能被當成要移出 */
    for (const [name, alloc] of [["btc", { [A2]: 0 }], ["btc", { [A2]: undefined }], ["sol", {}]]) { const w = page({ env }), al = w.report.config.allocations; Object.assign(al.btc, alloc); if (name === "btc" && alloc[A2] === undefined) delete al.btc[A2]; al.eth = { [A2]: 70 };
      ["spGo", "spAmt", "spToPo", "poAdd"].forEach((n) => w.run(`${n} = ${fn(po, n)}`));
      w.run(`__S.list.push({ name: "eth", displayName: "eth", hasBacktest: true, symbol: "ETHUSDT" }, { name: "sol", displayName: "sol", hasBacktest: true, symbol: "SOLUSDT" }); RP.name = ${J(name)}; __S.edits = {}; __S.raw = {}; trPickOff = () => false; trLoadStrategies = async () => {}; poOpen = async () => { TR.view = "po"; }; $("po-cfg").querySelectorAll = () => []; $("po-h").focus = () => {};`);
      const v = w.v(); await w.run("spGo")({ disabled: false, dataset: { act: "amt", name } }); await w.tick();
      const names = w.run("trWith")(w.S, () => w.run("trNames()"));
      ok(`${tag}:按〔自動下單〕加進選到的那個帳戶的表,它原本的策略還在(${name === "sol" ? "哪個帳戶都沒有這支" : alloc[A2] === undefined ? "分欄沒有這個帳戶" : "0"})`, v.st === "add" && w.S.view === "po" && w.run("trWith")(w.S, () => w.run("trPoAcct(trReport())")) === A2 && names.includes(name) && names.includes("btc") && names.includes("eth"), { v: v.st, view: w.S.view, names }); }
    { const w = page({ env, a2: HALT }), whole = w.S.st; w.run("trWith")(w.S, () => w.run("trLensRun")({ id: A2 }, () => { w.inLens = w.head(); }));
      ok(`${tag}:在帳戶範圍的框裡重畫頁頭,算出來一樣`, w.inLens === "start:tr.start" && w.S.st === whole, w.inLens); }
    { const w = page({ env: "local", a2: HALT, up: false }); w.raw(A2).account = { ok: false }; w.report.account.venues[A2] = { ok: false, error: "x" };
      ok("讀帳失敗、下單程式也沒在跑 → 講「下單程式沒在跑」", w.v().st === "fail" && w.v().note.key === "cx.failStopped", w.v()); }
    { const w = page({ env, report: { halt: { halted: true, source: "user_web", at: T0 / 1000 - 60 } } });
      ok(`${tag}:整台暫停 → 〔啟動下單〕走整台那顆`, w.head() === "start:tr.start" && w.v().acctAct === null, w.v());
      w.go(); ok(`${tag}:整台暫停按下去叫 trGoClick`, w.whole.length === 1 && w.boxes.length === 0, { whole: w.whole, n: w.boxes.length }); }
    /* 頁頭講的是哪個帳戶、別的帳戶有沒有在跑這支(designer sp-head-account §1、§2) */
    { const say = (o) => { const w = page(Object.assign({ env, a3: { bound: false, account: { ok: false } } }, o)), v = w.v(); return [v.st, v.acctName, v.other]; }, B = { alloc: { [A2]: 0 } };
      const x = say(B), y = say(Object.assign({ at: "binance" }, B)), z = say({ a2: HALT }), all = say({ report: { halt: { halted: true, source: "user_web", at: T0 / 1000 - 60 } } }), one = say({ single: true, at: null });
      ok(`${tag}:策略在 A 跑、選到 B → B 的名字、〔自動下單〕、說明下一行講別的帳戶正在用這支`, x[0] === "add" && x[1] && x[1] !== y[1] && /sp\.otherOne|正在用這支|is trading/.test(x[2]) && x[2].includes(y[1]), [x, y]);
      ok(`${tag}:…選回 A → A 的名字、「自動下單中」,不出那句`, y[0] === "running" && y[2] === null, y);
      ok(`${tag}:B 自己暫停、A 在跑 → 〔啟動下單〕寫 B;整台暫停 → 寫「全部帳戶」、不出那句`, z[0] === "start" && z[1] === x[1] && !!z[2] && all[0] === "start" && all[1] !== x[1] && /macct\.all|全部帳戶|All Accounts/.test(all[1]) && all[2] === null, [z, all]);
      ok(`${tag}:單帳戶都不寫`, !one[1] && !one[2], one); }
    { const w = page({ env, a2: UHALT, report: { halt: { halted: true, source: "user_web", at: T0 / 1000 - 60 } } });
      ok(`${tag}:整台暫停、選到的帳戶是用戶自己按停的(整台啟動帶不起來)→ 不給〔啟動下單〕,給到自動下單頁的出口`, w.head() === "toAuto:wc.goTrade" && w.v().btn.act === "tr", w.v());
      w.run("(id) => { __S.poAcct = id; }")("binance");
      ok(`${tag}:…換選帶得起來的帳戶 → 照舊〔啟動下單〕走整台`, w.head() === "start:tr.start", w.head()); }
    for (const [why, report] of [["指令通道掛了", { command_listener: { alive: false } }], ["重開後還沒確認停住", { reconciler: { alive: true, heartbeat_at: T0 / 1000, stopped: { reason: "machine_restart", gated: false } } }]]) {
      const w = page({ env, a2: UHALT, report }); ok(`${tag}:選到的帳戶自己暫停、${why} → 不出整台的〔暫停下單〕`, !/tr\.stop/.test(w.head()) && ["toAuto", "unread"].includes(w.v().st), [w.head(), w.run("trWith")(w.S, () => w.run("trGoView(envHeadState(__S.st, Date.now()), trReport(), null, Date.now()).key"))]); }
    { const w = page({ env, a2: { bound: false, account: { ok: false } } });
      ok(`${tag}:選到的帳戶金鑰解除 → 停用加一句,出口在設定`, w.head() === "fail:sp.btn:off" && w.v().note.go === "set", w.v()); }
    { const w = page({ env, a2: { account: { ok: false } }, report: { account: { ok: true, venues: { binance: { ok: true, equity: 10 }, [A2]: { ok: false, error: "x" }, okx__a3: { ok: true, equity: 30 } } } } });
      ok(`${tag}:選到的帳戶讀帳失敗、還在下單 → 記號照出,不藏起它在跑`, w.head() === "running", w.head());
      Object.assign(w.raw(A2), HALT);
      ok(`${tag}:讀帳失敗而且停著 → fail;程式還在跑就不講「下單程式沒在跑」`, w.head() === "fail:sp.btn:off" && w.v().note.key === "sp.fail", [w.head(), w.v().note]);
      w.run("(id) => { __S.poAcct = id; }")("binance");
      ok(`${tag}:別的帳戶讀帳失敗不影響選到的`, w.head() === "running", w.head()); }
    { const w = page({ env, a2: Object.assign({ account_guard: { book_hold: { why: "rebind", ask: true } } }, HALT) });
      ok(`${tag}:選到的帳戶要確認帳戶 → 〔確認帳戶〕`, w.head() === "acct:tr.acct.btn", w.head());
      w.go(); await w.tick(); ok(`${tag}:〔確認帳戶〕只問那一個`, w.whole.length === 0 && w.v().acctAct === "confirm", { whole: w.whole, v: w.v() }); }
    { const w = page({ env, a2: Object.assign({ account_guard: { book_hold: { why: "unread", ask: false } } }, HALT) });
      ok(`${tag}:要確認但還沒問題可問 → 停用,不給按了沒反應的鈕`, w.head() === "unread:sp.btn:off", w.head()); }
    { const w = page({ env, a2: HALT }); w.run("() => { trUbGateAcct = () => true; }")();
      ok(`${tag}:正在平倉後解除的帳戶 → 停用,不給啟動`, w.head() === "unread:sp.btn:off", w.head()); }
    { const w = page({ env, at: "okx__a9", fresh: "okx__a9" });
      ok(`${tag}:剛新增、回報還沒帶到 → 讀不到,不給〔連接帳戶〕`, w.head() === "unread:sp.btn:off", w.head()); }
    ok(`${tag}:在自動下單頁或策略組合頁算出來一樣`, page({ env, a2: HALT, view: "po" }).head() === page({ env, a2: HALT, view: "tr" }).head() && page({ env, view: "po", alloc: { [A2]: 0 } }).head() === page({ env, view: "tr", alloc: { [A2]: 0 } }).head());
    { const w = page({ env, single: true, at: null });
      ok(`${tag}:單帳戶照舊(沒有帳戶欄、走整台)`, w.head() === "running" && w.v().acct === undefined, w.v()); }
  }
  { const w = page({ keyBad: true });
    ok("幣安金鑰檢查沒過不拖別家帳戶下水", w.head() === "running", w.head()); }
  { const w = page({ a2: HALT }); w.S.spGo = { name: "btc", at: T0, chain: true }; w.$("rp").hidden = false;
    w.run("spGoCheck")(w.S);
    ok("接著開啟動框:選到的帳戶暫停中不自動開(別的帳戶在跑也一樣)", w.S.spGo === null && w.boxes.length === 0 && w.whole.length === 0, { g: w.S.spGo, n: w.boxes.length }); }
  /* 放不下時先縮帳戶名(到 48);動作槽自己一列時不縮(designer sp-head-account §8-3) */
  { const src = fs.readFileSync(path.join(R, "portfolio.js"), "utf8"), body = src.slice(src.indexOf("function spAcctFit() {"), src.indexOf("if (typeof ResizeObserver", src.indexOf("function spAcctFit() {")));
    const fit = (top, over) => { const x = { style: { maxWidth: "48px" }, parentElement: { getBoundingClientRect: () => ({ top }) }, getBoundingClientRect: () => ({ width: 160 }) };
      new Function("document", "$", body + "spAcctFit();")({ querySelector: () => x }, () => ({ scrollWidth: 200 + over, clientWidth: 200, getBoundingClientRect: () => ({ bottom: 32 }) })); return x.style.maxWidth; };
    const got = [fit(0, 40), fit(0, 400), fit(0, 0), fit(32, 40), fit(60, 400)];
    ok("帳戶名:同一列放不下先縮它(最少 48),放得下不動;動作槽自己一列不縮", J(got) === J(["120px", "48px", "", "", ""]), got); }
  /* 帳戶表那一份 fixture 逐列跑:「自動下單中」跟策略組合頁那個記號同一個判準;按得下去的鈕,帳戶那一層都接得住(不會按了沒反應);
     sp = 頁頭落在哪一態,網頁 tests/check_sp_acct.js 讀同一份(sp_web 是只有網頁不同的那幾列) */
  { const FX = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "macct_row_states.json"), "utf8"), (k, v) => { const m = typeof v === "string" && /^now([+-]\d+)$/.exec(v); return m ? T0 / 1000 + Number(m[1]) : v; });
    const bad = [], sino = fs.readFileSync(path.join(R, "sinopac.js"), "utf8"), SINO = [["spSec", grab(sino, /^const spSec = (.*);$/m).replace(/^const spSec = |;$/g, "")]].concat(["spWip", "spLoginStopped", "spRetryAt"].map((n) => [n, (() => { const i = sino.indexOf("function " + n + "("), e = sino.indexOf("\n", i), one = sino.slice(i, e); return /\}\s*$/.test(one) ? one : fn(sino, n); })()]));
    FX.forEach((row) => {
      const al = row.report.config.allocations, name = Object.keys(al).find((n) => al[n][row.account_id] > 0) || "s1", w = page({ env: row.desk_only ? "local" : "cloud", at: row.account_id, real: true });
      Object.keys(w.report).forEach((k) => { delete w.report[k]; }); Object.assign(w.report, row.report, row.desk_only || {});
      w.run(`RP.name = ${J(name)}; __S.list = [{ name: "s1", displayName: "s1", hasBacktest: true, symbol: "BTCUSDT" }, { name: "s2", displayName: "s2", hasBacktest: true, symbol: "TXF" }];`);
      SINO.forEach(([n, s]) => w.run(`${n} = ${s}`));
      const v = w.v(), fires = w.run("trWith")(w.S, () => w.run("trPoFires()")), layer = w.run("trWith")(w.S, () => w.run("trScopeLayer(trReport())")), now = w.run("trWith")(w.S, () => w.run(`trAcctActNow(trAcctList(trReport()).find((a) => a.id === ${J(row.account_id)}), true)`));
      const why = [];
      if (process.env.SHOW) console.log([row.name, "act=" + now, "fires=" + fires, "layer=" + layer, "sp=" + v.st, "d=" + (v.btn && !v.btn.off ? v.btn.act : "-")].join(" | "));
      if (v.st === "running" ? !fires : fires && !["add", "setup", "unread", "noTrade"].includes(v.st)) why.push("記號 " + v.st + " fires=" + fires);
      if (v.btn && !v.btn.off && v.btn.act === "go" && layer && v.acctAct !== now) why.push("按了沒反應 " + v.acctAct + " " + now);
      if (v.st !== row.sp) why.push("sp " + v.st + " want " + row.sp);
      if (why.length) bad.push(row.name + ":" + why.join(","));
    });
    ok("帳戶表 fixture 逐列(" + FX.length + "):記號、按得下去的鈕、落在哪一態", !bad.length, bad); }
  console.log(red ? `\n${red} FAIL` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
