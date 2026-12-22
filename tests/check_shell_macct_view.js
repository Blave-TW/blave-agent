// 多帳戶畫面上的數字與字(設計稽核 ma-manage-design-review-2026-12-22):整支 trade.js 真的跑起來,讀畫出來的節點。
// 跑法:node tests/check_shell_macct_view.js
const { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify;
const byCls = (n, c) => n.all().filter((x) => x.cls.has(c));

(async () => {
  // 必修 1:總覽的總權益
  const V = (x) => ({ read_at: T0 / 1000, venues: x }), eq = (v, c) => ({ ok: true, equity: v, currency: c || "USDT" }), bad = { ok: false, error: "x" };
  const over = (env, venues, o) => {
    const ta = (id, x) => Object.assign({ id, name: { binance: "幣安", okx__a2: "主帳", okx__a3: "副帳" }[id], bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: venues[id] || null }, x || {});
    const w = world({ env, report: Object.assign({ account: V(venues), trade_accounts: [ta("okx__a2"), ta("binance"), ta("okx__a3")], venues: { binance: { credentials: true, pair: true, order: true, account: true } } }, (o || {}).report) });
    w.S.ov.curve = { code: "OK", curve: [{ ts: T0 / 1000 - 86400, equity: 5 }, { ts: T0 / 1000, equity: 6 }], today: { pnl: 7, start_equity: 100 } }; w.S.api.tradeEquity = () => new Promise(() => {}); w.S.scope = (o || {}).scope || null;
    w.run("trPaintOver")(); const box = w.$("tr-over"), st = byCls(box, "stat");
    return { sv: byCls(st[0], "sv")[0].textContent, sl: byCls(st[0], "sl")[0].textContent, day: byCls(st[1], "sv")[0].textContent, segs: byCls(st[0], "sg").map((x) => x.textContent), curve: byCls(box, "ov-canvas").length, tbl: byCls(box, "at").length };
  };
  for (const env of ["cloud", "local"]) {
    const all = { binance: eq(2000.5), okx__a2: eq(1000.5), okx__a3: eq(3000.5) };
    { const x = over(env, all); ok(env + " 必修 1:全部帳戶 → 總權益是每個帳戶加起來", x.sv === "6,001.50USDT" && !/eqExcl/.test(x.sl) && x.tbl === 1 && x.day === "+7.00USDT" && x.curve === 1, x); }
    { const x = over(env, all, { scope: "binance" }); ok(env + " 必修 1:看著一個帳戶 → 那個帳戶的;當日損益「—」、不畫曲線(都是整台的)", x.sv === "2,000.50USDT" && x.day === "—" && x.curve === 0, x); }
    { const x = over(env, { ...all, okx__a3: bad }); ok(env + " 必修 1:有帳戶讀不到 → 其他的加總,標籤後講不含哪一個", x.sv === "3,001.00USDT" && /macct\.eqExcl\{"name":"副帳"\}/.test(x.sl), x); }
    { const x = over(env, { binance: eq(2000.5), okx__a2: bad, okx__a3: bad }); ok(env + " 必修 1:兩個讀不到 → 講幾個", x.sv === "2,000.50USDT" && /macct\.eqExclN\{"n":2\}/.test(x.sl), x); }
    { const x = over(env, { ...all, okx__a3: bad }, { scope: "okx__a3" }); ok(env + " 必修 1:看著讀不到的帳戶 → 「—」,不拿別的帳戶的", x.sv === "—", x); }
    { const x = over(env, { binance: bad, okx__a2: bad, okx__a3: bad }); ok(env + " 必修 1:全部讀不到 → 「—」不是 0", x.sv === "—", x); }
    { const x = over(env, { ...all, okx__a3: eq(30000, "TWD") }); ok(env + " 必修 1:幣別不同 → 一種幣一段,不加在一起", J(x.segs) === J(["3,001.00USDT", "+30,000TWD"]), x); }
    { const x = over(env, { ...all, okx__a3: eq(0) }); ok(env + " 必修 1:讀得到、真的是 0 的帳戶不算讀不到", x.sv === "3,001.00USDT" && !/eqExcl/.test(x.sl), x); }
  }
  // 統一開通剛走完、還沒讀到(連接中,沒帶 waiting):台指期列沒有帳本寫「—」、不是 0;有帳本照帳本寫;表底不加字
  { const go = (last) => { const w = world({ env: "cloud", report: { trade_accounts: undefined, self_ledger: true, venues: { president: { credentials: true, pair: true, order: true, account: true } }, president_connect: { worker: { status: "ok", ok_at: T0 / 1000 - 60, at: T0 / 1000 - 60 } },
        account: { ok: false, read_at: T0 / 1000 - 5, venues: { president: { ok: false, error: "x" } } }, config: { amounts: { a: 2 }, exchanges: { a: "president" } }, states: { a: { symbol: "TXF", position: 1, market: "tw" } }, last_reconcile: last } });
      const box = w.run("poSigTable(trReport(), trReport().config.amounts, trReport().states, 'trade')"), tds = box.all().filter((n) => n.tagName === "TD").map((n) => n.textContent);
      return { wait: w.run("trVenueWait(trReport(), 'president')"), as: tds.slice(2, 4), foot: byCls(box, "cx-wait").length }; };
    const none = go(null), led = go({ ts: T0 / 1000 - 60, ledger: { TXF: { side: "long", size: 1 } } });
    ok("連接中、沒有帳本:台指期列帳上與差額「—」,表底不加字", none.wait === "connecting" && J(none.as) === J(["—", "—"]) && none.foot === 0, none);
    ok("連接中、有帳本:照帳本寫", /1/.test(led.as[0]) && led.as[1] !== "—" && led.foot === 0, led); }
  // 讀數只在 trade_accounts 時,那個帳戶的視圖也帶得到 waiting、retry_at、ever_ok
  { const w = world({ env: "local", report: { trade_accounts: [{ id: "binance", bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000 }, { id: "president", bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: { ok: false, ever_ok: true, waiting: "closed", retry_at: T0 / 1000 + 600 } }],
        venues: { president: { credentials: true, pair: true, order: true, account: true } }, president_connect: { worker: { status: "ok", ok_at: 1 } }, account: { read_at: T0 / 1000, venues: {} } } });
    ok("等開盤:狀態詞", w.row("president").w === "tr.wait.st", w.row("president"));
    { const row = w.row("president"); ok("等開盤:帳戶表第二行接「幾點自動連上」", /^tr\.wait\.at/.test(row.why), row); }
    ok("視圖裡的讀數帶 waiting、retry_at、ever_ok", J(w.run("trLensRun({ id: 'president' }, () => { const e = trLiveEntry(trReport(), 'president'); return [e.waiting, e.retry_at, e.ever_ok]; })")) === J(["closed", T0 / 1000 + 600, true])); }
  // 必修 3、13:帳戶表第二行;必修 8:整台啟動框「也會恢復」講是哪個帳戶、哪個商品(Wei 12-22)
  const un = (sym) => ({ halted: true, source: "reconciler", at: T0 / 1000 - 60, reason: "[order_unconfirmed_unparked]" + (sym ? " " + sym + ": 1 fill" : "") }), hang = { halted: true, source: "hang_watch", at: T0 / 1000 - 60 }, usr = { halted: true, source: "web", at: T0 / 1000 - 60 };
  const nokey = { account: { ok: false, error: "bad key" } };
  // 機器真的會寫的原句(lib/execute.py、lib/portfolio.py),改了這裡要一起改
  const auto = (source, reason) => ({ halted: true, source, at: T0 / 1000 - 60, reason });
  const died = (k) => auto("execute", `an order or async execution died mid-flight (${k}) — ledger may be missing fills; verify positions before resuming`), twap = auto("execute", "TWAP crashed mid-run for ETHUSDT — its fills may be missing from the ledger; verify positions before resuming"),
    nolog = auto("portfolio", "orders.jsonl write failed ([Errno 28] No space left on device) — the ledger just missed a real fill; verify positions before resuming"), hlGone = auto("portfolio", "Hyperliquid (okx__a2): API wallet no longer valid [hl_agent_gone]");
  { const lib = (f) => require("fs").readFileSync(require("path").join(__dirname, "..", "lib", f), "utf8").replace(/"\s*\n\s*f?"/g, "");
    ok("機器寫的原句還是這幾句", lib("execute.py").includes("an order or async execution died mid-flight ({labels}) — ledger may be missing fills") && lib("execute.py").includes("TWAP crashed mid-run for {symbol} — its fills") && lib("portfolio.py").includes("orders.jsonl write failed ({e}) — the ledger just missed")); }
  const why = (env, a2, whole) => world({ env, a2, report: whole ? { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } } : {} }).row("okx__a2").why;
  for (const env of ["cloud", "local"]) {
    const got = { sym: why(env, { halt: un("BTCUSDT") }), nosym: why(env, { halt: un("") }), hang: why(env, { halt: hang }), key: why(env, nokey), autoKey: why(env, { halt: un("BTCUSDT"), ...nokey }), userKey: why(env, { halt: usr, ...nokey }), user: why(env, { halt: usr }), nobind: why(env, { bound: false }), run: why(env, {}), whole: why(env, { halt: un("BTCUSDT") }, true), wholeKey: why(env, nokey, true) };
    ok(env + " 必修 3:結果不明、反覆卡住都是短句", got.sym === 'macct.why.unconf{"sym":"BTCUSDT"}' && got.nosym === "macct.why.unconfNosym" && got.hang === "macct.why.hang", got);
    { const w = (h) => why(env, { halt: h }), x = [w(died("BTCUSDT#market(market)")), w(died("BTCUSDT@spot#spot(twap), ETHUSDT#market(market)")), w(twap), w(nolog), w(hlGone)];
      ok(env + " R-1:送單中斷講是哪個標的可能已成交,帳本漏寫不帶標的;Hyperliquid 錢包失效不寫可能已成交", J(x) === J(['macct.why.unconf{"sym":"BTCUSDT"}', 'macct.why.unconf{"sym":"BTCUSDT, ETHUSDT"}', 'macct.why.unconf{"sym":"ETHUSDT"}', "macct.why.unconfNosym", ""]), x);
      const w2 = world({ env, a2: { name: "主帳", halt: died("BTCUSDT#market(market)") }, a3: { name: "副帳", halt: hlGone } }), li = w2.run("trAlsoResumes(trReport())").all().filter((n) => n.tagName === "LI").map((n) => n.textContent);
      ok(env + " R-1:整台啟動框同一句", J(li) === J(['主帳macct.why.unconf{"sym":"BTCUSDT"}', "副帳macct.st.auto"]), li); }
    ok(env + " 必修 13:讀不到帳講讀不到這把金鑰,蓋過可能已成交;自己停的一樣;沒綁金鑰、在跑、自己停著讀得到的不寫", got.key === "macct.why.key" && got.autoKey === "macct.why.key" && got.userKey === "macct.why.key" && !got.user && !got.nobind && !got.run, got);
    ok(env + " 必修 10:整台暫停時原因還在", got.whole === got.sym && got.wholeKey === "macct.why.key", got);
    { const w = world({ env, a2: { name: "主帳", halt: un("BTCUSDT") }, a3: { name: "副帳", halt: hang } }), box = w.run("trAlsoResumes(trReport())"), li = box.all().filter((n) => n.tagName === "LI").map((n) => n.textContent);
      ok(env + " 必修 8:整台啟動框寫出哪個帳戶、哪個商品可能已成交", J(li) === J(['主帳macct.why.unconf{"sym":"BTCUSDT"}', "副帳macct.why.hang"]), li); }
    { const w = world({ env, a2: { name: "主帳", halt: un("BTCUSDT"), ...nokey } }), li = w.run("trAlsoResumes(trReport())").all().filter((n) => n.tagName === "LI").map((n) => n.textContent);
      ok(env + " 必修 8:那個帳戶同時讀不到帳,框裡還是先講可能已成交", J(li) === J(['主帳macct.why.unconf{"sym":"BTCUSDT"}']), li); }
  }
  // 必修 6、7:看著一個帳戶時頁首只寫帳戶表那一列的詞;紅點只講看著的範圍
  const head = (env, a2, o) => { const w = world({ env, a2, a3: (o || {}).a3, report: (o || {}).report }); w.S.scope = (o || {}).all ? null : "okx__a2"; if ((o || {}).bare) w.run("__S").st.report.config.allocations.a = { binance: 5 };
    w.run("trPaintHead")(); const tg = w.$("tr-acct-trig"), word = w.run("trAcctRowView(TR.st, trAcctList(trReport()).find((x) => x.id === 'okx__a2')).word");
    return { word: w.run("trAcctWord")(word), top: w.$("tr-tb-txt").textContent, desc: w.$("tr-desc").hidden ? "" : w.$("tr-desc").textContent, dot: byCls(tg, "acct-dot").length, aria: tg.getAttribute("aria-label"), kids: tg.kids.map((n) => n.className), logo: byCls(tg, "acct-logo").map((n) => n.src).join() }; };
  for (const env of ["cloud", "local"]) {
    { const x = head(env, nokey), all = head(env, nokey, { all: 1 }), w = world({ env }); w.S.scope = "okx__a2"; w.run("trPaintAcctTrig")(); const rep = w.run("__S").st.report, tg = w.$("tr-acct-trig");
      const src0 = byCls(tg, "acct-logo").map((n) => n.src).join(), sig0 = tg.dataset.sig;
      ok(env + " 裁示 A:頂列選了帳戶,紅點、交易所的圖、名字依序;全部帳戶不放圖", J(x.kids) === J(["acct-dot", "acct-logo", "tx", "ct-cv"]) && x.logo === "img/venues/okx.png" && !all.logo && src0 === x.logo && /"okx"\]$/.test(sig0), [x.kids, all.kids, sig0]); }
    { const x = head(env, nokey); ok(env + " 必修 7:壞金鑰的帳戶 → 連接失敗,下面接讀不到這把金鑰;不接執行中、不重複", x.top === x.word && x.top === "cx.failShort" && x.desc === "macct.why.key", x); }
    { const x = head(env, { halt: hang }); ok(env + " 必修 7:自動暫停 → 頂列是已自動暫停,不是已暫停", x.top === "macct.st.auto" && x.desc === "tr.haltHangWatch", x); }
    { const x = head(env, { halt: un("BTCUSDT") }); ok(env + " §3.2:結果不明,帳戶自己那一句", x.top === "macct.st.auto" && x.desc === 'tr.haltUnconfirmedAcct{"sym":"BTCUSDT"}', x); }
    { const x = head(env, { halt: un("") }); ok(env + " §3.2:結果不明、沒標的", x.desc === "tr.haltUnconfirmedAcctNosym", x); }
    { const x = head(env, { halt: died("BTCUSDT#market(market)") }), y = head(env, { halt: nolog }), z = head(env, { halt: hlGone }); ok(env + " R-1:送單中斷、帳本漏寫的頁首也講可能已成交;Hyperliquid 照自己那句", x.desc === 'tr.haltUnconfirmedAcct{"sym":"BTCUSDT"}' && y.desc === "tr.haltUnconfirmedAcctNosym" && z.desc === "tr.hl.haltGone", [x, y, z]); }
    { const x = head(env, { halt: usr, ...nokey }); ok(env + " 必修 7+13:自己停著又讀不到帳", x.top === "tr.halted" && x.desc === "macct.why.key", x); }
    { const x = head(env, {}, { bare: true }); ok(env + " 必修 7:沒設金額 → 只寫未設金額,不寫執行中", x.top === "macct.st.noamt" && x.desc === "", x); }
    { const x = head(env, {}); ok(env + " 必修 7:在跑 → 運作中", x.top === "macct.st.run" && x.desc === "", x); }
    { const x = head(env, {}, { all: true, a3: nokey }); ok(env + " 必修 7:全部帳戶、帳戶層 → 頂列不寫執行中", x.top === "" && x.desc === "", x); }
    { const x = head(env, {}, { all: true, report: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } } }); ok(env + " 必修 7:整台停住照舊寫", x.top === "tr.halted", x); }
    { const a = head(env, {}, { all: true, a3: nokey }), b = head(env, {}, { a3: nokey }), c = head(env, nokey);
      ok(env + " 必修 6:全部帳戶時任一帳戶紅就亮、念幾個;看著好的那個不亮、只念名字;看著壞的那個才亮", a.dot === 1 && /^macct\.ariaN/.test(a.aria) && b.dot === 0 && /^macct\.ariaOne\{/.test(b.aria) && c.dot === 1 && /^macct\.ariaOne\{/.test(c.aria), [a, b, c]); }
  }
  // 必修 9、§3.2:事件列右欄的帳戶名;帶帳戶的結果不明用帳戶那句;送單時卡住跟同一次的自動暫停只列一列
  for (const env of ["cloud", "local"]) {
    const T1 = T0 / 1000, ev = (type, ts, data) => ({ type, ts: T1 - ts, data });
    const list = (evs, o) => { const w = world({ env, a2: (o || {}).a2 }); w.S.scope = (o || {}).scope || null; w.S.ov.ui = env === "cloud" ? evs : evs.map((e) => ({ type: e.type, ts: e.ts, ...e.data }));
      if ((o || {}).name) w.run("__S").st.report.trade_accounts.find((x) => x.id === "okx__a2").name = o.name;
      const r = w.run("trReport")(), v = (o || {}).scope ? w.run("trAcctLens")(r, o.scope) : r;
      const frag = w.run("trOvEvents")(v, false); return byCls(frag, "ev-row").map((x) => { const e = byCls(x, "ex")[0]; return { text: byCls(x, "body")[0].textContent, ex: e ? e.textContent : null, cls: e ? e.className : null, title: e ? e.title : null }; }); };
    const halt = (acct, more) => ({ source: "reconciler", reason: "[order_unconfirmed_unparked] BTCUSDT: x", ...(acct ? { account: acct } : {}), ...(more || {}) });
    { const x = list([ev("halt", 60, halt("okx__a2")), ev("halt", 90, halt("okx__a3", { account_name: "主帳" })), ev("halt", 600, halt(null))], { name: "OKX 副帳" });
      ok(env + " 必修 9:全部帳戶 → 右欄是帳戶名(事件帶的 → 清單 → 交易所),title 全名 · 交易所;整台的不寫", x.length === 3 && x[0].ex === "OKX 副帳" && /is-acct/.test(x[0].cls) && x[0].title === "OKX 副帳 · OKX" && x[1].ex === "主帳" && x[2].ex === null, x);
      ok(env + " §3.2:帶帳戶的用帳戶那句,整台的照舊", /tr\.ov\.evExecHangAcctNote\{/.test(x[0].text) && /tr\.ov\.evHaltUnconfirmedNote\{/.test(x[2].text), x); }
    // 從 trPaintOver 走進去(拿到的是整台的回報):看著一個帳戶只列它的與整台的
    { const w = world({ env }), S = w.S, D = [ev("halt", 60, halt("okx__a2")), ev("halt", 90, halt("okx__a3")), ev("halt", 600, halt(null))];
      S.ov.ui = env === "cloud" ? D : D.map((e) => ({ type: e.type, ts: e.ts, ...e.data })); S.ov.curve = { code: "OK", curve: [] }; S.ov.at = T0; S.api.tradeEquity = () => new Promise(() => {});
      w.run("trReport")().order_errors = [{ ts: T1 - 30, symbol: "ETHUSDT", error: "x", account: "okx__a3" }];
      w.run("trReport")().venues.okx = { credentials: true, pair: true, order: true, account: true };
      w.run("trReport")().orders = [{ ts: T1 - 60, symbol: "BTCUSDT", action: "BUY", exchange: "okx", account: "okx__a3", signed_diff: 10 }];
      const see = (id) => { S.scope = id; w.run("trPaintOver")(); const box = w.$("tr-over"); return { ex: byCls(box, "ev-row").map((x) => (byCls(x, "ex")[0] || {}).textContent || ""), fills: byCls(box, "ev-fills").length }; };
      const all = see(null), two = see("okx__a2"), three = see("okx__a3");
      ok(env + " 必修 9:總覽看著一個帳戶 → 別的帳戶的事件、下單失敗、成交筆數都不算進來,也不寫帳戶名;整台的照列", all.ex.length === 4 && all.ex.filter(Boolean).length === 3 && all.fills === 1 && J(two) === J({ ex: ["", ""], fills: 0 }) && J(three) === J({ ex: ["", "", ""], fills: 1 }), [all, two, three]); }
    { const x = list([ev("halt", 60, halt("okx__a2"))], { scope: "okx__a2" }); ok(env + " 必修 9:看著一個帳戶 → 不寫帳戶名", x.length >= 1 && x.every((y) => y.ex === null), x); }
    const hangEv = (sym, acct) => ev("execution_interrupted", 50, { cause: "hang", keys: sym, ...(acct ? { account: acct } : {}) });
    { const n = (evs) => list(evs).length;
      ok(env + " §3.2:同一次事故併成一列;別的帳戶、別的標的、隔太久的照列", n([hangEv("BTCUSDT", "okx__a2"), ev("halt", 60, halt("okx__a2"))]) === 1 && n([hangEv("BTCUSDT", "binance"), ev("halt", 60, halt("okx__a2"))]) === 2
        && n([hangEv("ETHUSDT", "okx__a2"), ev("halt", 60, halt("okx__a2"))]) === 2 && n([hangEv("BTCUSDT", "okx__a2"), ev("halt", 2000, halt("okx__a2"))]) === 2
        && n([hangEv("BTCUSDT", null), ev("halt", 60, halt(null))]) === 2); }
    { const x = list([hangEv("BTCUSDT#market(market)", "okx__a2"), ev("halt", 60, { source: "execute", reason: died("BTCUSDT#market(market)").reason, account: "okx__a2" })]); ok(env + " R-6:送單時卡住跟它掛的暫停是同一件,只列一列", x.length === 1, x); }
  }
  // 交易歷史:全部帳戶時最後一欄是帳戶名
  { const w = world({ env: "cloud" }), hist = () => { w.$("tr-hist").textContent = ""; w.S.sig = {}; w.S.tab = "hist"; const sc = w.run("trScopeTabAcct")(), p = w.run("trPaintHist"); if (sc) w.run("trLensRun")(sc, p, p); else p(); return byCls(w.$("tr-hist"), "ex").map((e) => e.textContent + "|" + e.className); };
    w.run("__S").st.report.trade_accounts.find((x) => x.id === "okx__a2").name = "OKX 副帳";
    w.run("__S").st.report.venues.okx = { credentials: true, pair: true, order: true, account: true };
    w.run("__S").st.report.orders = [{ ts: T0 / 1000 - 60, symbol: "BTCUSDT", action: "BUY", exchange: "okx", account: "okx__a2", signed_diff: 10 }, { ts: T0 / 1000 - 90, symbol: "BTCUSDT", action: "BUY", exchange: "binance", signed_diff: 10 }];
    const all = hist(); w.S.scope = "okx__a2"; const one = hist();
    ok("交易歷史:全部帳戶寫帳戶名,看著一個帳戶寫交易所", all.slice().sort().join() === "OKX 副帳|ex is-acct,binance|ex is-acct", [all, one]);
    ok("交易歷史:看著一個帳戶不寫帳戶名", one.length === 1 && one.every((x) => !/is-acct/.test(x)), one); }
  // 設計複審 R3:出入金表窄版(內容寬 ≤700,R7.1)每筆兩行,帳戶併進來源那一格;R6:選單每個帳戶列有交易所圖
  { const css = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), q = /@container ov-fl \(max-width: 700px\) \{\n([\s\S]*?)\n\}/.exec(css);
    ok("R3、R7.1:容器 700 切兩行、帳戶欄藏起來改由來源那一格帶、寬版帳戶名截斷", !!q && /"day type amt" "src src ed"/.test(q[1]) && /\.is-multi td\.src::before \{ content: attr\(data-acct\)/.test(q[1]) && /td:is\(\.acct, \.rest\) \{ display: none/.test(q[1]) && /\.ov-fl \{ container: ov-fl \/ inline-size;/.test(css) && /td\.acct \{ max-width: 10em;/.test(css)
      && /@container ov-fl \(min-width: 701px\) and \(max-width: 760px\) \{ \.ov-fl-tbl\.is-multi td\.acct \{ max-width: 8em; \} \}/.test(css) && !/ov-fl \(max-width: 600px\)/.test(css) && !/td\.src \{ width: 100%; max-width: 0;/.test(css));
    ok("R7.4:選單與頂列觸發器的交易所圖 16、選單最寬 420;帳戶表的圖照舊 20", /\.acct-mi :is\(\.acct-logo, \.acct-logo-gap\) \{ width: 16px; height: 16px; \}/.test(css) && /\.acct-trig \.acct-logo \{ width: 16px; height: 16px; \}/.test(css) && /\.acct-logo-gap, \.acct-logo \{ flex: none; width: 20px; height: 20px; \}/.test(css) && /\.acct-menu \{ min-width: 220px; max-width: 420px; \}/.test(css)); }
  // 必修 4、11:一張表一個格線(表頭與每列同一組欄)、鈕撐滿、整段不拆、點對齊第一行、熱區寬至少 44、「口」用一般字
  { const css = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), r = (sel) => { const m = new RegExp("(?:^|\\n)" + sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + " \\{([^}]*)\\}").exec(css); return m ? m[1].replace(/\s+/g, " ") : ""; };
    ok("必修 4:欄寬在 .at 一處,表頭、清單、每列都是 subgrid;鈕欄照最長的字", /grid-template-columns:[^;]*minmax\(112px, max-content\)/.test(r(".at")) && (css.match(/grid-template-columns: subgrid/g) || []).length >= 1 && /\.at-h,\s*\.at-l,\s*\.ar \{[^}]*grid-column: 1 \/ -1;[^}]*grid-template-columns: subgrid;/.test(css));
    ok("必修 4:鈕撐滿那一欄;支數整段不拆;點對齊狀態詞第一行", /display: grid/.test(r(".ar .c-act")) && /white-space: nowrap/.test(r(".ar :is(.n, .sg, .c-eq)")) && /align-items: start/.test(r(".ar .c-st")) && /margin-top: calc\(\(1lh - 6px\) \/ 2\)/.test(r(".ar .dot")));
    ok("必修 4:窄版清單不參與欄寬(最長的鈕不把整張表撐出畫面)", /@container acct-tbl \(max-width: 640px\)[^]*?\.at-l \{\s*display: block;\s*contain: inline-size;/.test(css));
    ok("必修 11:名字熱區寬至少 44", /width: max\(100% \+ var\(--space-8\), 44px\)/.test(r(".ar .nm::before"))); }
  { const w = world({ env: "cloud" }), segs = (xs) => { const n = w.run("trAcctMoneyNode")("x", xs); return byCls(n, "sg").map((g) => g.textContent + "/" + byCls(g, "mono").map((m) => m.textContent).join()); };
    ok("必修 11:「口」不進等寬字,一種單位一段", segs([{ n: "1", u: "口", lots: true }, { n: "900", u: "USDT", lots: false }]).join() === "1 口/1,900 USDT/900 USDT", segs([{ n: "1", u: "口", lots: true }])); }
  // 必修 §3.7:預設名——新增時就送、淡字就是它;預設名的帳戶表上不寫第二行、選單不重複交易所名
  { const w = world({ env: "cloud" }), L = w.run("__S").st.report, nm = (list, ven, more) => w.run("trAcctDefaultName")(Object.assign({ trade_accounts: list.map(([id, name]) => ({ id, bound: true, ...(name ? { name } : {}) })) }, more || {}), ven);
    ok("預設名:交易所名;已經有了接最小沒用掉的數字", [nm([["binance"]], "okx"), nm([["okx"]], "okx"), nm([["okx"], ["okx__a2"]], "okx"), nm([["okx"], ["okx__a2", "主帳"], ["okx__a3", "okx 2"]], "okx"),
      w.run("trAcctDefaultName")({ venues: { okx: { credentials: true, pair: true, order: true, account: true } } }, "okx")].join() === "OKX,OKX 2,OKX 3,OKX 3,OKX 2");
    L.trade_accounts.forEach((a) => { delete a.name; });
    const rows = w.run("trAcctTblRows")(L); ok("沒取名的兩個 OKX 分得開、都不寫第二行;自己取名的照寫", rows.map((x) => x.name + "/" + x.ven).join() === "Binance/,OKX/,OKX 2/", rows.map((x) => x.name + "/" + x.ven));
    L.trade_accounts.find((a) => a.id === "okx__a2").name = "副帳"; const r2 = w.run("trAcctTblRows")(L); ok("取了名的寫第二行", r2.some((x) => x.name === "副帳" && x.ven === "OKX"), r2.map((x) => x.name + "/" + x.ven));
    const src = w.src || require("./_macct_world.js").src;
    ok("新增帳戶:淡字是預設名,沒填就送它(這台電腦與雲端兩條)", /i\.placeholder = trAcctDefaultName\(/.test(src) && (src.match(/trAcctNameClean\(CXF\.acctName\) \|\| trAcctDefaultName\(/g) || []).length === 2 && !/macct\.namePh/.test(src)); }
  console.log(red ? "\n" + red + " FAIL" : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
