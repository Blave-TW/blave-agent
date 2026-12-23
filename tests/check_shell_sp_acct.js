// 策略頁頭在多帳戶時講的是策略組合正在看的那個帳戶,鈕動的也是它:整支 trade.js 真的跑起來(_macct_world),spView／spStart／spGoCheck／spHead 走原文。
//   選到的帳戶暫停、別的帳戶在跑 → 〔啟動下單〕只啟動那一個(以前按下去是整台的暫停框);整台暫停、重開停住 → 照舊走整台;單帳戶不變
// 跑法:node tests/check_shell_sp_acct.js
const fs = require("fs"), path = require("path"), { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, R = path.join(__dirname, "..", "shell", "renderer"), A2 = "okx__a2";
const po = fs.readFileSync(path.join(R, "portfolio.js"), "utf8"), ho = fs.readFileSync(path.join(R, "handoff.js"), "utf8");
const grab = (src, re) => { const m = re.exec(src); if (!m) throw new Error("找不到 " + re); return m[0]; };
const fn = (src, n) => grab(src, new RegExp("^(?:async )?function " + n + "\\([\\s\\S]*?\\n\\}", "m"));

function page(o) {
  o = o || {};
  const w = world({ env: o.env || "local", a2: o.a2, a3: o.a3, up: o.up, report: Object.assign({ can_wait_start: true, states: { btc: { symbol: "BTCUSDT", position: 1 } },
    config: { amounts: { btc: 500 }, exchanges: { btc: "binance" }, allocations: { btc: Object.assign({ binance: 500, [A2]: 200, okx__a3: 9 }, o.alloc) } } }, o.report) });
  if (o.single) { delete w.report.trade_accounts; delete w.report.venues[A2]; delete w.report.venues.okx__a3; delete w.report.config.allocations; }
  const put = (n, src) => w.run(`${n} = ${src}`);
  ["spView", "spViewAt", "spStart", "spGoCheck", "spStartClosed"].forEach((n) => put(n, fn(po, n)));
  put("spHead", fn(ho, "spHead")); put("SP_HEAD", grab(ho, /^const SP_HEAD = \{[\s\S]*?\n\};/m).replace(/^const SP_HEAD = |;$/g, "")); put("SP_ACCT_FAIL", grab(po, /^const SP_ACCT_FAIL = (\[.*?\]);/m).replace(/^const SP_ACCT_FAIL = |;$/g, ""));
  w.whole = []; w.feats = [];
  w.run("(o) => { trGoClick = o.go; trackFeature = o.feat; }")({ go: () => { w.whole.push("trGoClick"); return "start"; }, feat: (n) => w.feats.push(n) });
  w.run(`RP = RPC = { name: "btc", data: { stats: {} } }; SP_SAVED_MS = 1500; spMarket = () => "crypto"; spCxOn = () => false; spOffNote = () => null; xpIsTypeB = () => false; hoPaint = () => {};
    trKeyBad = () => ${!!o.keyBad}; trPresWip = trCapWip = trSpWip = () => null; trCloudListOk = () => true; presFirstGate = undefined; $("cx-scrim").hidden = $("ps-scrim").hidden = true;
    __S.view = ${J(o.view || "tr")}; __S.listLoaded = true; __S.poAcct = ${J(o.at === undefined ? A2 : o.at)}; __S.poNew = ${J(o.fresh || null)}; __S.list = [{ name: "btc", displayName: "btc", hasBacktest: true, symbol: "BTCUSDT", market: "swap", universe: [] }];`);
  w.run("(boxes) => { confirmBox = (b) => { boxes.push(b); delCtx = { box: b }; }; }")(w.boxes);
  w.v = () => w.run("spView")(o.env === "cloud");
  w.head = () => { const v = w.v(); return v.st + (v.btn ? ":" + v.btn.key + (v.btn.off ? ":off" : "") : ""); };
  w.go = () => { const v = w.v(); return w.run("trWith")(w.S, () => w.run("spStart")(v, w.$("rp-go"))); };
  return w;
}
const HALT = { halt: { halted: true, source: "user_macct_a", at: T0 / 1000 - 60 } };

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
    { const w = page({ env, report: { halt: { halted: true, source: "user_web", at: T0 / 1000 - 60 } } });
      ok(`${tag}:整台暫停 → 〔啟動下單〕走整台那顆`, w.head() === "start:tr.start" && w.v().acctAct === null, w.v());
      w.go(); ok(`${tag}:整台暫停按下去叫 trGoClick`, w.whole.length === 1 && w.boxes.length === 0, { whole: w.whole, n: w.boxes.length }); }
    { const w = page({ env, a2: { bound: false, account: { ok: false } } });
      ok(`${tag}:選到的帳戶金鑰解除 → 停用加一句,出口在設定`, w.head() === "fail:sp.btn:off" && w.v().note.go === "set", w.v()); }
    { const w = page({ env, a2: { account: { ok: false } }, report: { account: { ok: true, venues: { binance: { ok: true, equity: 10 }, [A2]: { ok: false, error: "x" }, okx__a3: { ok: true, equity: 30 } } } } });
      ok(`${tag}:選到的帳戶讀帳失敗、還在下單 → 記號照出,不藏起它在跑`, w.head() === "running", w.head());
      Object.assign(w.raw(A2), HALT);
      ok(`${tag}:讀帳失敗而且停著 → fail;程式還在跑就不講「下單程式沒在跑」`, w.head() === "fail:sp.btn:off" && w.v().note.key === "cx.failShort", [w.head(), w.v().note]);
      w.run("(id) => { __S.poAcct = id; }")("binance");
      ok(`${tag}:別的帳戶讀帳失敗不影響選到的`, w.head() === "running", w.head()); }
    { const w = page({ env, a2: { account_guard: { book_hold: { why: "rebind", ask: true } } } });
      ok(`${tag}:選到的帳戶要確認帳戶 → 〔確認帳戶〕`, w.head() === "acct:tr.acct.btn", w.head());
      w.go(); await w.tick(); ok(`${tag}:〔確認帳戶〕只問那一個`, w.whole.length === 0 && w.v().acctAct === "confirm", { whole: w.whole, v: w.v() }); }
    { const w = page({ env, a2: { account_guard: { book_hold: { why: "unread", ask: false } } } });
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
  console.log(red ? `\n${red} FAIL` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
