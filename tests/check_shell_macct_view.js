// 多帳戶畫面上的數字與字(設計稽核 ma-manage-design-review-2026-12-22):整支 trade.js 真的跑起來,讀畫出來的節點。
// 跑法:node tests/check_shell_macct_view.js
const { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify;
const byCls = (n, c) => n.all().filter((x) => x.cls.has(c));
// 真的回報:加開帳戶的 order / account 一律 false(runtime portfolio_reporter.venues 找的是 lib/order_okx__a2.py)
const RAW = { credentials: true, pair: true, order: false, account: false }, OWN = { credentials: true, pair: true, order: true, account: true }, ADDED = { okx__a2: RAW, okx__a3: RAW };

(async () => {
  const V = (x) => ({ read_at: T0 / 1000, venues: x });
  // 帳戶對不上時平倉沒做成的列(designer close-rows-review §1):整張部位表真的畫,只停一個帳戶只換它的;整台暫停時那一家的每個帳戶都換,別家照一般句。還在下單的帳戶照舊不掛
  { const at = T0 / 1000, SY = { sinopac: "TMF", sinopac__a2: "MXF", capital: "TXF" }, M = { halted: true, at: new Date(T0 - 60000).toISOString(), source: "web", unexplained: [{ park_id: "sinopac:MXF@1", venue: "sinopac", symbol: "MXF", at: at - 50, reason: "x" }] };
    const E = (id, x) => ({ ts: new Date(T0 - 40000).toISOString(), exchange: id.replace(/__a2$/, ""), ...(id.endsWith("__a2") ? { account: id } : {}), symbol: SY[id], symbols: SY[id], error: "close-all: x", ...x }), NR = { kind: "close_unconfirmed", reason: "no_report" };
    const P = (id) => ({ [SY[id]]: { side: "long", size: 2, exchange: id } }), ids = Object.keys(SY);
    const rep = (top, second) => ({ halt: top, venues: { sinopac: OWN, capital: OWN }, account: V(Object.fromEntries(ids.map((id) => [id, { ok: true, equity: 1, currency: "TWD", positions: P(id) }]))), states: Object.fromEntries(ids.map((id, i) => ["s" + i, { symbol: SY[id], position: 1, market: "swap", updated_at: at }])),
      config: { self_ledger: true, amounts: {}, exchanges: {}, allocations: Object.fromEntries(ids.map((id, i) => ["s" + i, { [id]: 2 }])) }, daemon: { reconcilers: Object.fromEntries(ids.map((id) => [id, { wanted: true, running: true }])), restart_account: true },
      trade_accounts: ids.map((id) => ({ id, name: id, venue: id.replace(/__a2$/, ""), bound: true, halt: id === "sinopac__a2" && second ? second : { halted: false }, alive: true, heartbeat_at: at, account: { ok: true, positions: P(id) }, last_reconcile: { ts: at, target: P(id), actual: P(id), ledger: P(id), orders: [] } })),
      order_errors: [E("sinopac", NR), E("sinopac__a2", NR), E("capital", { kind: "manual_close_required", reason: "snapshot_lag" })] });
    const see = (env, r, scope) => { const w = world({ env, report: rep(...r) }); w.S.scope = scope || null; w.S.tab = "pos"; w.S.list = ids.map((_, i) => ({ name: "s" + i, displayName: "s" + i, symbol: SY[ids[i]] })); const go = w.run("trPaintTab"); scope ? w.run("trLensRun")({ id: scope }, go) : go(); return byCls(w.$("tr-pos"), "pf-note").map((n) => n.textContent.replace(/^[\d: ]+/, "")).filter((x) => /tr\.ov\.ev/.test(x)).sort(); };
    const has = (g, ...re) => g.length === re.length && re.every((x) => g.some((y) => x.test(y))), HERE = /evUnxNoReport.*evUnxCheck/, OTHER = /tr\.ov\.evManualCloseLag/;
    for (const env of ["cloud", "local"]) {
      const g = { all: see(env, [M]), a2: see(env, [M], "sinopac__a2"), cap: see(env, [M], "capital"), one: see(env, [{ halted: false }, M]), oneA2: see(env, [{ halted: false }, M], "sinopac__a2"), oneA1: see(env, [{ halted: false }, M], "sinopac") };
      ok(env + " 對不上、整台暫停:那一家兩個帳戶的列都換句,別家照一般句;各帳戶視圖同一句", has(g.all, HERE, HERE, OTHER) && has(g.a2, HERE) && has(g.cap, OTHER), g);
      ok(env + " 對不上、只停一個帳戶:只有它的列、換句;別的帳戶不掛", has(g.one, HERE) && has(g.oneA2, HERE) && has(g.oneA1), g);
    } }
  // 必修 1:總覽的總權益
  const eq = (v, c) => ({ ok: true, equity: v, currency: c || "USDT" }), bad = { ok: false, error: "x" };
  const over = (env, venues, o) => {
    const ta = (id, x) => Object.assign({ id, name: { binance: "幣安", okx__a2: "主帳", okx__a3: "副帳" }[id], bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: venues[id] || null }, x || {});
    const w = world({ env, report: Object.assign({ account: V(venues), trade_accounts: [ta("okx__a2"), ta("binance"), ta("okx__a3")], venues: { binance: { credentials: true, pair: true, order: true, account: true }, ...ADDED } }, (o || {}).report) });
    w.S.ov.curve = { code: "OK", curve: [{ ts: T0 / 1000 - 86400, equity: 5 }, { ts: T0 / 1000, equity: 6 }], today: { pnl: 7, start_equity: 100 }, ...(env === "local" ? { venue: (o || {}).scope || "binance", currency: "USDT", accounts: Object.keys(venues).map((id) => ({ id, currency: "USDT", today: { pnl: 2, start_equity: 50 }, total: 2 })) } : {}) }; w.S.ov.total = 2; w.S.api.tradeEquity = () => new Promise(() => {}); w.S.scope = (o || {}).scope || null;
    w.run("trPaintOver")(); const box = w.$("tr-over"), st = byCls(box, "stat");
    return { sv: byCls(st[0], "sv")[0].textContent, sl: byCls(st[0], "sl")[0].textContent, day: st[1] ? byCls(st[1], "sv")[0].textContent : null, segs: byCls(st[0], "sg").map((x) => x.textContent), brk: byCls(st[0], "bk").map((x) => x.textContent), curve: byCls(box, "ov-canvas").length, tbl: byCls(box, "at").length };
  };
  for (const env of ["cloud", "local"]) {
    const all = { binance: eq(2000.5), okx__a2: eq(1000.5), okx__a3: eq(3000.5) };
    { const x = over(env, all); ok(env + " 必修 1:全部帳戶 → 總權益是每個帳戶加起來;當日損益:雲端是整台的,這台電腦是每個帳戶加起來;曲線只有雲端畫(這台電腦一個帳戶一份;check_shell_ov_total.js)", x.sv === "6,001.50USDT" && !/eqExcl/.test(x.sl) && x.tbl === 1 && (env === "cloud" ? x.day === "+7.00USDT" && x.curve === 1 : x.day === "+6.00USDT" && x.curve === 0), x); }
    { const x = over(env, all, { scope: "binance" }), y = over(env, all, { scope: "okx__a2" }); ok(env + " 必修 1:看著一個帳戶 → 那個帳戶的;這台電腦每個帳戶都有自己的當日損益與曲線,雲端(整台的)整格不放、曲線不畫", x.sv === "2,000.50USDT" && y.sv === "1,000.50USDT" && [x, y].every((z) => (env === "local" ? z.day === "+7.00USDT" && z.curve === 1 : z.day === null && z.curve === 0)), [x, y]); }
    { const x = over(env, { ...all, okx__a3: bad }); ok(env + " 必修 1:有帳戶讀不到 → 其他的加總,標籤後講不含哪一個", x.sv === "3,001.00USDT" && /macct\.eqExcl\{"name":"副帳"\}/.test(x.sl), x); }
    { const x = over(env, { binance: eq(2000.5), okx__a2: bad, okx__a3: bad }); ok(env + " 必修 1:兩個讀不到 → 講幾個", x.sv === "2,000.50USDT" && /macct\.eqExclN\{"n":2\}/.test(x.sl), x); }
    { const x = over(env, { ...all, okx__a3: bad }, { scope: "okx__a3" }); ok(env + " 必修 1:看著讀不到的帳戶 → 「—」,不拿別的帳戶的", x.sv === "—", x); }
    { const x = over(env, { binance: bad, okx__a2: bad, okx__a3: bad }); ok(env + " 必修 1:全部讀不到 → 「—」不是 0", x.sv === "—", x); }
    { const x = over(env, { ...all, okx__a3: eq(30000, "TWD") }); ok(env + " 必修 1:幣別不同 → 一個數字;沒有匯率寫「—」、列各幣,不加在一起", x.sv === "—USDT" && /tr\.ov\.noRate/.test(x.sl) && J(x.brk) === J(["3,001.00 USDT", "30,000 TWD"]), x); }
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
    return { word: w.run("trAcctWord")(word), top: w.$("tr-tb-txt").textContent, desc: w.$("tr-desc").hidden ? "" : w.$("tr-desc").textContent, dot: byCls(tg, "acct-dot").map((n) => n.className.replace("acct-dot", "").trim() || "bad").join(), aria: tg.getAttribute("aria-label"), kids: tg.kids.map((n) => n.className), logo: byCls(tg, "acct-logo").map((n) => n.src).join() }; };
  for (const env of ["cloud", "local"]) {
    { const x = head(env, nokey), all = head(env, nokey, { all: 1 }), w = world({ env }); w.S.scope = "okx__a2"; w.run("trPaintAcctTrig")(); const rep = w.run("__S").st.report, tg = w.$("tr-acct-trig");
      const src0 = byCls(tg, "acct-logo").map((n) => n.src).join(), sig0 = tg.dataset.sig;
      ok(env + " 裁示 A:頂列選了帳戶,記號、交易所的圖、名字依序;全部帳戶不放圖", J(x.kids) === J(["acct-dot", "acct-logo", "tx", "ct-cv"]) && x.logo === "img/venues/okx.png" && !all.logo && src0 === x.logo && /"okx"\]$/.test(sig0), [x.kids, all.kids, sig0]); }
    { const x = head(env, nokey); ok(env + " 必修 7:壞金鑰的帳戶 → 連接失敗,下面接讀不到這把金鑰;不接執行中、不重複", x.top === x.word && x.top === "cx.failShort" && x.dot === "bad" && x.desc === "cx.failShort · macct.why.key", x); }
    { const x = head(env, { halt: hang }); ok(env + " 必修 7:自動暫停 → 頂列紅短劃、不寫字;標題下與讀屏是已自動暫停,不是已暫停", x.top === "" && x.dot === "bad" && x.desc === "macct.st.auto · tr.haltHangWatch" && /，macct\.st\.auto$/.test(x.aria), x); }
    { const x = head(env, { halt: un("BTCUSDT") }); ok(env + " §3.2:結果不明,帳戶自己那一句", x.top === "" && x.dot === "bad" && x.desc === 'macct.st.auto · tr.haltUnconfirmedAcct{"sym":"BTCUSDT"}', x); }
    { const x = head(env, { halt: un("") }); ok(env + " §3.2:結果不明、沒標的", x.desc === "macct.st.auto · tr.haltUnconfirmedAcctNosym", x); }
    { const x = head(env, { halt: died("BTCUSDT#market(market)") }), y = head(env, { halt: nolog }), z = head(env, { halt: hlGone }); ok(env + " R-1:送單中斷、帳本漏寫的頁首也講可能已成交;Hyperliquid 照自己那句", x.desc === 'macct.st.auto · tr.haltUnconfirmedAcct{"sym":"BTCUSDT"}' && y.desc === "macct.st.auto · tr.haltUnconfirmedAcctNosym" && z.desc === "macct.st.auto · tr.hl.haltGone", [x, y, z]); }
    { const x = head(env, { halt: usr, ...nokey }); ok(env + " 必修 7+13:自己停著又讀不到帳:空心圈,頂列寫連接失敗,標題下寫已暫停與原因", x.top === "cx.failShort" && x.dot === "hollow" && x.desc === "tr.halted · macct.why.key", x); }
    { const x = head(env, {}, { bare: true }); ok(env + " 必修 7:沒設金額 → 空心圈,標題下只寫未設金額,不寫執行中", x.top === "" && x.dot === "hollow" && x.desc === "macct.st.noamt", x); }
    { const x = head(env, {}); ok(env + " 必修 7:在跑 → 綠點、不寫字,讀屏念運作中", x.top === "" && x.dot === "run" && x.desc === "" && /，macct\.st\.run$/.test(x.aria), x); }
    { const x = head(env, {}, { all: true, a3: nokey }); ok(env + " 必修 7:全部帳戶、帳戶層 → 頂列不寫執行中", x.top === "" && x.desc === "", x); }
    { const x = head(env, {}, { all: true, report: { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } } }); ok(env + " 必修 7:整台停住:頂列不寫、標題下整句", x.top === "" && x.desc === "tr.head.pausedKeep", x); }
    { const a = head(env, {}, { all: true, a3: nokey }), b = head(env, {}, { a3: nokey }), c = head(env, nokey);
      ok(env + " 必修 6:全部帳戶時任一帳戶紅就亮、念幾個;看著好的那個是綠點;看著壞的那個才是紅短劃,都不念幾個", a.dot === "bad" && /^macct\.ariaN/.test(a.aria) && b.dot === "run" && /^macct\.ariaOne\{/.test(b.aria) && c.dot === "bad" && /^macct\.ariaOne\{/.test(c.aria), [a, b, c]); }
  }
  // 必修 9、§3.2:事件列右欄的帳戶名;帶帳戶的結果不明用帳戶那句;送單時卡住跟同一次的自動暫停只列一列
  for (const env of ["cloud", "local"]) {
    const T1 = T0 / 1000, ev = (type, ts, data) => ({ type, ts: T1 - ts, data });
    const list = (evs, o) => { const w = world({ env, a2: (o || {}).a2 }); w.S.scope = (o || {}).scope || null; w.S.ov.ui = env === "cloud" ? evs : evs.map((e) => ({ type: e.type, ts: e.ts, ...e.data }));
      if ((o || {}).name) w.run("__S").st.report.trade_accounts.find((x) => x.id === "okx__a2").name = o.name;
      const r = w.run("trReport")(), v = (o || {}).scope ? w.run("trAcctLens")(r, o.scope) : r;
      const frag = w.run("trOvEvents")(v, false); return byCls(frag, "ev-row").map((x) => { const e = byCls(x, "ex")[0]; return { text: byCls(x, "body")[0].textContent, ex: e ? e.textContent : null, cls: e ? e.className : null, title: e ? e.title : null }; }); };
    // 還在下單時發現對不上、機器自己掛的暫停(halt.park_mismatch):那則暫停寫「部位對不上」,一列就好;啟動之後認不出來,照舊寫已自動暫停
    { const pm = (id) => ({ park_id: "president:x@" + id, venue: "president", symbol: "TMFK6" }), H = (id, o) => ({ halted: true, at: T1 - 60, source: "reconciler", reason: "機器那句 " + id, park_mismatch: pm(id), ...o });
      const run = (evs, set, scope) => { const w = world({ env }); w.S.scope = scope || null; w.S.ov.ui = env === "cloud" ? evs : []; set(w.run("__S").st.report); const r = w.run("trReport")(), frag = w.run("trOvEvents")(scope ? w.run("trAcctLens")(r, scope) : r, false);
        return byCls(frag, "ev-row").map((x) => { const e = byCls(x, "ex")[0]; return [byCls(x, "body")[0].textContent, e ? e.textContent : null]; }); };
      const say = (x) => /tr\.ov\.evHaltUnexplained TMFK6 .*tr\.ov\.evHaltUnexplainedNote\{/.test(x[0]), E = (id, acct) => ev("halt", 60, { source: "reconciler", reason: "機器那句 " + id, ...(acct ? { account: acct } : {}) });
      const whole = run([E("w")], (r) => { r.halt = H("w"); }), acct = run([E("a", "okx__a2")], (r) => { r.trade_accounts.find((x) => x.id === "okx__a2").halt = H("a"); });
      ok(env + " 機器自己掛的對不上:整台的一列、不再多一列已自動暫停", whole.length === 1 && say(whole[0]) && whole[0][1] === null, whole);
      ok(env + " …只停一個帳戶:全部帳戶也看得到,右欄是那個帳戶", acct.length === 1 && say(acct[0]) && acct[0][1] !== null, acct);
      const both = run([E("w")], (r) => { r.halt = H("w", { unexplained: [{ ...pm("u"), symbol: "TXFK6", at: T1 - 30, reason: "另一筆" }] }); });
      ok(env + " …跟 unexplained 同時有:兩列", both.length === 2 && both.some(say) && both.some((x) => /TXFK6/.test(x[0])), both);
      const same = (r) => ["okx__a2", "okx__a3"].forEach((id, i) => { r.trade_accounts.find((x) => x.id === id).halt = { halted: true, at: T1 - 60 - i, source: "web", unexplained: [{ ...pm("same"), at: T1 - 30 - i, reason: "x" }] }; }), U = (acct) => ev("halt", 30, { source: "reconciler", unexplained: true, ...pm("same"), ...(acct ? { account: acct } : {}) }), unx = (x) => x.filter(say);
      const two = unx(run([], same)), one = unx(run([U("okx__a2")], same)), any = unx(run([U(null)], same));
      ok(env + " …兩個帳戶同一個 id:各一列;平台講過其中一個,另一個照列;平台沒說是哪一個就不重複", two.length === 2 && two[0][1] !== two[1][1] && one.length === 2 && one[0][1] !== one[1][1] && any.length === (env === "cloud" ? 1 : 2), [two, one, any]);
      { const rows = (scope) => { const w = world({ env }), x = (id, o) => ({ kind: "order_unconfirmed", inflight_id: "BTCUSDT_market", symbol: "BTCUSDT", exchange: "okx", account: id, error: "x", ts: T1 - 90, close_all: true, ...o }); w.S.scope = scope; w.S.ov.ui = []; const r = w.run("trReport")(); r.order_errors = [x("okx__a2"), x("okx__a3", { released: true, released_at: T1 - 30, filled: true })];
          return byCls(w.run("trOvEvents")(r, false), "ev-row").map((k) => [/Released/.test(byCls(k, "body")[0].textContent), (byCls(k, "ex")[0] || {}).textContent || ""]); }, all = rows(null), a2 = rows("okx__a2"), a3 = rows("okx__a3");
        ok(env + " 兩個帳戶同一張單號結果不明:全部帳戶兩列、各寫各的帳戶;看著還沒解除的那個,它的列還在", all.length === 2 && all[0][1] !== all[1][1] && all.filter((k) => k[0]).length === 1 && J(a2) === J([[false, ""]]) && J(a3) === J([[true, ""]]), [all, a2, a3]); }
      if (env === "cloud") { const later = run([E("w")], () => {}); ok("…啟動之後照舊", later.length === 1 && /tr\.ov\.evHaltAuto/.test(later[0][0]), later); } }
    const halt = (acct, more) => ({ source: "reconciler", reason: "[order_unconfirmed_unparked] BTCUSDT: x", ...(acct ? { account: acct } : {}), ...(more || {}) });
    { const x = list([ev("halt", 60, halt("okx__a2")), ev("halt", 90, halt("okx__a3", { account_name: "主帳" })), ev("halt", 600, halt(null))], { name: "OKX 副帳" });
      ok(env + " 必修 9:全部帳戶 → 右欄是帳戶名(事件帶的 → 清單 → 交易所),title 全名 · 交易所;整台的不寫", x.length === 3 && x[0].ex === "OKX 副帳" && /is-acct/.test(x[0].cls) && x[0].title === "OKX 副帳 · OKX" && x[1].ex === "主帳" && x[2].ex === null, x);
      ok(env + " §3.2:帶帳戶的用帳戶那句,整台的照舊", /tr\.ov\.evExecHangAcctNote\{/.test(x[0].text) && /tr\.ov\.evHaltUnconfirmedNote\{/.test(x[2].text), x); }
    // 從 trPaintOver 走進去(拿到的是整台的回報):看著一個帳戶只列它的與整台的
    { const w = world({ env }), S = w.S, D = [ev("halt", 60, halt("okx__a2")), ev("halt", 90, halt("okx__a3")), ev("halt", 600, halt(null))];
      S.ov.ui = env === "cloud" ? D : D.map((e) => ({ type: e.type, ts: e.ts, ...e.data })); S.ov.curve = { code: "OK", curve: [] }; S.ov.at = T0; S.api.tradeEquity = () => new Promise(() => {});
      w.run("trReport")().order_errors = [{ ts: T1 - 30, symbol: "ETHUSDT", error: "x", account: "okx__a3" }];
      w.run("trReport")().orders = [{ ts: T1 - 60, symbol: "BTCUSDT", action: "BUY", exchange: "okx", account: "okx__a3", signed_diff: 10 }];
      const see = (id) => { S.scope = id; w.run("trPaintOver")(); const box = w.$("tr-over"); return { ex: byCls(box, "ev-row").map((x) => (byCls(x, "ex")[0] || {}).textContent || ""), fills: byCls(box, "ev-fills").length }; };
      const all = see(null), two = see("okx__a2"), three = see("okx__a3");
      ok(env + " 必修 9:總覽看著一個帳戶 → 別的帳戶的事件、下單失敗、成交筆數都不算進來,也不寫帳戶名;整台的照列", all.ex.length === 4 && all.ex.filter(Boolean).length === 3 && all.fills === 1 && J(two) === J({ ex: ["", ""], fills: 0 }) && J(three) === J({ ex: ["", "", ""], fills: 1 }), [all, two, three]); }
    // 平倉過期那列:別的都沒變,只有某個帳戶停了沒有、或回報滿 2 分鐘變了,總覽也要重畫(兩種檢視)
    if (env === "cloud") for (const scope of [null, "okx__a2"]) { const w = world({ env }), S = w.S, r = w.run("trReport")(), a2 = r.trade_accounts.find((x) => x.id === "okx__a2");
      S.scope = scope; S.ov.ui = [ev("command_expired", 600, { commands: ["close_all"], account: "okx__a2", account_name: "副帳" })]; S.ov.curve = { code: "OK", curve: [] }; S.ov.at = T0; S.api.tradeEquity = () => new Promise(() => {}); r.halt = { halted: false };
      const see = (halted, rep) => { a2.halt = { halted }; S.st.cloud = Object.assign({}, S.st.cloud, { reported_at: T1 - rep }); w.run("trPaintOver")(); return byCls(w.$("tr-over"), "ev-row").map((x) => /evExpPausedNote/.test(byCls(x, "body")[0].textContent)); };
      const got = [see(true, 0), see(false, 0), see(true, 0), see(false, 590), see(false, 0)];
      ok("平倉過期那列" + (scope ? "(看著那個帳戶)" : "") + ":停了沒有、回報跨過 2 分鐘,都會重畫", J(got) === J([[true], [false], [true], [true], [false]]), got); }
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
    w.run("__S").st.report.orders = [{ ts: T0 / 1000 - 60, symbol: "BTCUSDT", action: "BUY", exchange: "okx", account: "okx__a2", signed_diff: 10 }, { ts: T0 / 1000 - 90, symbol: "BTCUSDT", action: "BUY", exchange: "binance", signed_diff: 10 }];
    const all = hist(); w.S.scope = "okx__a2"; const one = hist();
    ok("交易歷史:全部帳戶寫帳戶名,看著一個帳戶寫交易所", all.slice().sort().join() === "OKX 副帳|ex is-acct,binance|ex is-acct", [all, one]);
    ok("交易歷史:看著一個帳戶不寫帳戶名", one.length === 1 && one.every((x) => !/is-acct/.test(x)), one); }
  // 「全部帳戶」要看得到每一個帳戶(= 網頁 pfAllView、pfGroupedByAcct):部位照帳戶分組併成一張表、資產一個帳戶一組,交易歷史與「成交 N 筆」不漏加開帳戶
  { const T1 = T0 / 1000, long = (size, x) => Object.assign({ side: "long", size, mark_price: 100, entry_price: 99, unrealized_pnl: size / 100, margin: size / 5, leverage: 5 }, x || {});
    const live = (size, o) => Object.assign({ ok: true, equity: size * 10, currency: "USDT", positions: { BTCUSDT: long(size) }, holdings: [{ asset: "USDT", amount: size, usdt_value: size }] }, o || {}), DEAD = { ok: false, error: { stage: "get_equity", msg: "bad key" } };
    const book = (size, sym) => ({ ts: T1 - 20, ledger: { [sym || "BTCUSDT"]: { side: "long", size } } }), buy = (sec, ex, acct, x) => Object.assign({ ts: T1 - sec, symbol: "BTCUSDT", action: "BUY", exchange: ex, signed_diff: 10, asset_spec: null, account: acct }, x || {});
    const fleet = (env, defs, o) => { const vs = {}, rows = {}, al = {}, st = (o || {}).states || { a: { symbol: "BTCUSDT", position: 1, market: "swap" } };
      const ta = defs.map((d) => { const added = /__a\d+$/.test(d.id); vs[d.id] = added ? RAW : OWN; rows[d.id] = d.live; al[d.id] = d.amt;
        return { id: d.id, name: d.name, bound: true, halt: d.halt || {}, alive: true, heartbeat_at: T1, account: d.live, last_reconcile: d.book }; });
      const first = defs[0], w = world({ env, report: Object.assign({ self_ledger: true, venues: vs, account: { ok: true, read_at: T1 - 30, venues: rows }, trade_accounts: ta, last_reconcile: first.book, states: st, order_errors: [],
        orders: (o || {}).orders || [], config: { amounts: Object.keys(st).reduce((m, n) => Object.assign(m, { [n]: first.amt }), {}), exchanges: {}, allocations: (o || {}).alloc || { a: al } } }, (o || {}).report) });
      w.S.list = Object.keys(st).map((n) => ({ name: n, displayName: n })); w.S.listLoaded = true; return w; };
    const show = (w, tab, scope) => { const box = w.$("tr-" + tab); box.textContent = ""; w.S.sig = {}; w.S.tab = tab; w.S.scope = scope || null; const sc = w.run("trScopeTabAcct")(), p = w.run("trPaintTab"); if (sc) w.run("trLensRun")(sc, p, p); else p(); return box; };
    // 一列一個字串;組標題前面加 #(名字|交易所|狀態|右邊那段)
    const lines = (box) => box.all().filter((n) => n.tagName === "TR").map((n) => (byCls(n, "acct-grp-h").length ? "#" + title(byCls(n, "acct-grp-h")[0]) : n.kids.map((c) => c.textContent).join("|")));
    const title = (h) => ["nm", "sub", "st", "sum"].map((c) => (byCls(h, c)[0] || { textContent: "" }).textContent).join("|");
    const A = (id, name, amt, x) => Object.assign({ id, name, amt, live: live(amt), book: book(amt) }, x || {});
    const three = () => [A("binance", "Binance", 500), A("okx__a2", "主帳", 1500), A("okx__a3", "副帳", 800)];
    for (const env of ["cloud", "local"]) {
      { const w = fleet(env, three()), x = lines(show(w, "pos")), box = w.$("tr-pos"), rows = x.filter((l) => /^BTCUSDT/.test(l));
        ok(env + " 部位、全部帳戶:三個帳戶各一組,同一個標的在每個帳戶底下各列一次、寫自己的目標與帳上;一張表、一列表頭", J(x.filter((l) => l[0] === "#").map((l) => l.split("|")[0])) === J(["#Binance", "#主帳", "#副帳"])
          && J(rows.map((l) => l.split("|").slice(1))) === J([["+500", "+500", "0"], ["+1,500", "+1,500", "0"], ["+800", "+800", "0"]]) && box.all().filter((n) => n.tagName === "TABLE").length === 1 && box.all().filter((n) => n.tagName === "THEAD").length === 1
          && byCls(box, "po-det").length === 3 && byCls(box, "label").length === 1, x);
        ok(env + " 部位、全部帳戶:交易所寫在名字後面,跟名字同名不寫;合計在組標題右邊、各算各的", J(x.filter((l) => l[0] === "#").map((l) => l.split("|")[1])) === J(["", "OKX", "OKX"]) && x.filter((l) => l[0] === "#").every((l, i) => l.split("|")[3].includes(["500", "1,500", "800"][i])), x); }
      { const w = fleet(env, three()), x = lines(show(w, "pos", "okx__a2")); ok(env + " 部位、看著一個帳戶:照舊只有它的,沒有組標題", x.filter((l) => /^BTCUSDT/.test(l)).join() === "BTCUSDTtr.mkt.swap|+1,500|+1,500|0" && !x.some((l) => l[0] === "#"), x); }
      { const w = fleet(env, [A("binance", "Binance", 500), A("binance__a2", "幣安二", 700)]), x = lines(show(w, "pos")); ok(env + " 部位:同一家加開的帳戶也分得開", J(x.filter((l) => /^(#|BTC)/.test(l)).map((l) => l.split("|").slice(0, 3).join("|"))) === J(["#Binance||", "BTCUSDTtr.mkt.swap|+500|+500", "#幣安二|Binance|", "BTCUSDTtr.mkt.swap|+700|+700"]), x); }
      { const w = fleet(env, three()), box = show(w, "assets"), heads = byCls(box, "acct-grp-h").map(title), h = lines(box).filter((l) => !/^tr\.col/.test(l));
        ok(env + " 資產、全部帳戶:每個帳戶自己的淨值與持幣", J(heads) === J(["Binance|||tr.equity5,000.00USDT", "主帳|OKX||tr.equity15,000.00USDT", "副帳|OKX||tr.equity8,000.00USDT"]) && J(h) === J(["USDT|500|500.00USDT", "USDT|1,500|1,500.00USDT", "USDT|800|800.00USDT"]), [heads, h]); }
      // 小標跟網頁一樣:只有台股庫存 → 持股;混著幣、或沒寫是哪個錢包 → 持幣。全部帳戶各組看自己的,單帳戶也是
      { const tw = [{ asset: "2330", amount: 1, usdt_value: 5, wallet: "securities" }], w = fleet(env, [A("binance", "Binance", 500), A("okx__a2", "主帳", 1500, { live: live(1500, { holdings: tw }) }), A("okx__a3", "副帳", 800, { live: live(800, { holdings: tw.concat([{ asset: "USDT", amount: 1, usdt_value: 1 }]) }) })]);
        const caps = (box, id) => byCls(box, "pf-wallets-cap").concat(byCls(box, "label")).map((n) => n.textContent).filter((x) => /holdings/.test(x)).join(), one = ["binance", "okx__a2", "okx__a3"].map((id) => caps(show(w, "assets", id))), all = caps(show(w, "assets"));
        ok(env + " 資產:只有台股庫存寫「持股」,其他寫「持幣」", all === "tr.holdings,tr.holdingsTw,tr.holdings" && J(one) === J(["tr.holdings", "tr.holdingsTw", "tr.holdings"]), [all, one]); }
      // 有的帳戶有持幣、有的沒有:不併表。每組由上往下:名字與淨值 → 錢包分佈 → 「持幣」小標 → 自己的表(自己的欄名);沒持幣的不出「持幣」;捲動框只包那張表
      { const accts = { funding: 0, spot: 10, swap: 90 }, w = fleet(env, [A("binance", "Binance", 500, { live: live(500, { holdings: [], accounts: accts }) }), A("okx__a2", "主帳", 1500, { live: live(1500, { accounts: accts }) }), A("okx__a3", "副帳", 800, { live: live(800, { holdings: [], accounts: accts }) })]), box = show(w, "assets");
        const part = (n) => (n.className.includes("acct-grp-h") ? "名字" : n.className.includes("pf-wallets-cap") ? n.textContent : n.className === "pf-wallets" ? "錢包" : n.className === "pf-scroll" ? "表" : n.className);
        const order = box.kids.map((g) => (g.className.includes("acct-grp") ? g.kids.map(part).join(">") : g.textContent)), scrolls = byCls(box, "pf-scroll");
        ok(env + " 資產、全部帳戶:不併表,最上面沒有「帳戶」小標,欄名跟著自己的持幣表,錢包列不在捲動框裡", J(order) === J(["名字>tr.acctBreakdown>錢包", "名字>tr.acctBreakdown>錢包>tr.holdings>表", "名字>tr.acctBreakdown>錢包"]) && scrolls.length === 1 && byCls(scrolls[0], "pf-wallet-row").length === 0 && byCls(scrolls[0], "acct-grp-h").length === 0 && scrolls[0].all().filter((n) => n.tagName === "THEAD").length === 1, order); }
      { const w = fleet(env, three(), { orders: [buy(60, "okx", "okx__a3"), buy(70, "okx", "okx__a2"), buy(80, "binance", "binance"), buy(90, "paper", "paper"), buy(95, "okx", "okx__a2", { fill_state: "unfilled" })] });
        const ex = (s) => byCls(show(w, "hist", s), "ex").map((e) => e.textContent); w.S.ov.curve = { code: "OK", curve: [] }; w.S.ov.at = T0; w.S.api.tradeEquity = () => new Promise(() => {});
        const all = ex(null), a2 = ex("okx__a2"), fills = (s) => (/"n":(\d+)|^(\d+)/.exec(byCls(show(w, "over", s), "ev-fills").map((n) => byCls(n, "mono").map((m) => m.textContent).join()).join()) || [])[2];
        ok(env + " 交易歷史、全部帳戶:每個帳戶的單都在、寫帳戶名;不在清單上的(之前的模擬)照舊不列", J(all.slice().sort()) === J(["Binance", "主帳", "主帳", "副帳"].sort()) && a2.length === 2, [all, a2]);
        ok(env + " 總覽「成交 N 筆」= 交易歷史那一組,沒成交的不算;看著一個帳戶只算它的", fills(null) === "3" && fills("okx__a2") === "1", [fills(null), fills("okx__a2")]); }
      // 讀不到的帳戶:名字與狀態留著,數字寫「—」,不當 0、不漏掉;別的帳戶照常
      { const gone = [A("binance", "Binance", 500), A("okx__a2", "主帳", 1500), A("okx__a3", "副帳", 800, { live: DEAD, book: null })], w = fleet(env, gone), x = lines(show(w, "pos")), stale = byCls(w.$("tr-pos"), "is-stale"), heads = byCls(show(w, "assets"), "acct-grp-h").map(title);
        ok(env + " 讀不到的帳戶:部位的帳上、差額「—」,標題寫連接失敗;別的帳戶照常", J(x.filter((l) => /^BTCUSDT/.test(l)).map((l) => l.split("|").slice(1).join())) === J(["+500,+500,0", "+1,500,+1,500,0", "+800,—,—"]) && x.some((l) => /^#副帳\|OKX\|cx\.failShort\|/.test(l)) && stale.length === 1, x);
        ok(env + " 讀不到的帳戶:資產寫「—」不是 0,標題寫連接失敗", J(heads) === J(["Binance|||tr.equity5,000.00USDT", "主帳|OKX||tr.equity15,000.00USDT", "副帳|OKX|cx.failShort|tr.equity—"]), heads); }
      { const w = fleet(env, [A("binance", "Binance", 500), A("okx__a2", "主帳", 1500, { live: DEAD, book: null, halt: { halted: true, source: "web", at: T1 - 60 } })]), heads = byCls(show(w, "assets"), "acct-grp-h").map(title); ok(env + " 自己停著又讀不到的帳戶:「—」旁邊也講讀不到", heads[1] === "主帳|OKX|cx.failShort|tr.equity—", heads); }
      { const w = fleet(env, three()); delete w.report.account.venues.okx__a3; w.report.trade_accounts[2].account = null; w.report.trade_accounts[2].last_reconcile = null; w.report.trade_accounts[2].alive = false; w.report.trade_accounts[2].heartbeat_at = null;
        const heads = byCls(show(w, "assets"), "acct-grp-h").map(title); ok(env + " 還沒讀過帳的帳戶:組標題還在、淨值「—」", heads.length === 3 && /^副帳\|OKX\|.*\|tr\.equity—$/.test(heads[2]), heads); }
      // 讀帳成功、還沒對過帳(剛新增):帳上原本就有的部位照列、寫讀到的數字;策略要的那一列還沒有帳本,寫「—」
      { const eth = { positions: { BTCUSDT: long(800), ETHUSDT: long(2000) } }, mk = (amt, x) => fleet(env, [A("binance", "Binance", 500), A("okx__a3", "副帳", amt, Object.assign({ live: live(800, eth), book: null }, x))]);
        const rows = (w, s) => lines(show(w, "pos", s)).filter((l) => /USDT(tr|\|)/.test(l) && !/^#|\|\+500\|\+500/.test(l)), want = ["BTCUSDTtr.mkt.swap|+800|—|—", "ETHUSDTtr.mkt.swaptr.unmanagedTag|—|+2,000|—"], w = mk(800), got = [rows(w, "okx__a3"), rows(w)];
        ok(env + " 還沒對過帳的帳戶:讀得到的策略外部位照列、帳上寫讀到的數字(看著它、全部帳戶都一樣)", J(got) === J([want, want]), got);
        const none = mk(0), g0 = [rows(none, "okx__a3"), rows(none)]; ok(env + " 還沒對過帳、也沒分到金額:策略外的部位照列,不是空的", g0.every((l) => l.some((x) => x === want[1])), g0);
        // 對過帳、現在讀不到:帳上「—」,不寫快照裡的舊數字
        const old = mk(800, { live: DEAD, book: Object.assign(book(800), { ts: T1 - 5, actual: { BTCUSDT: long(800), ETHUSDT: long(2000) } }) }), g1 = [rows(old, "okx__a3"), rows(old)];
        ok(env + " 對過帳、現在讀不到的帳戶:策略外的帳上也寫「—」", g1.every((l) => J(l) === J([want[0], "ETHUSDTtr.mkt.swaptr.unmanagedTag|—|—|—"])), g1); }
      // 台幣帳戶(口數)跟 USDT 帳戶並列:欄頭不掛單位,每組自己寫;交易歷史每一筆照自己帳戶的幣
      { const TX = { ok: true, equity: 486200, currency: "TWD", positions: { TMF: { side: "long", size: 1 } }, holdings: [] };
        const w = fleet(env, [{ id: "capital", name: "群益", amt: 1, live: TX, book: book(1, "TMF") }, A("okx__a2", "主帳", 1500, { live: Object.assign(live(1500), { currency: "USD" }) })], { states: { t: { symbol: "TMF", position: 1, market: "tw" }, a: { symbol: "BTCUSDT", position: 1, market: "swap" } }, alloc: { t: { capital: 1 }, a: { okx__a2: 1500 } },
          report: { capital_connect: { worker: { status: "ok", ok_at: T1 - 60 } } }, orders: [buy(60, "okx", "okx__a2"), buy(70, "capital", "capital", { symbol: "TMF", signed_diff: 1, asset_spec: { type: "futures_contracts" } })] });
        const box = show(w, "pos"), x = lines(box), th = box.all().filter((n) => n.tagName === "TH").map((n) => n.textContent), log = show(w, "hist"), amt = byCls(log, "amt").map((n) => n.textContent), note = byCls(log, "unit-note").map((n) => n.textContent);
        ok(env + " 口數與 USDT 混著:欄頭不掛第一個帳戶的單位,單位寫在各組自己那一列", !/tr\.colUnit/.test(th[1]) && x.indexOf("tr.grpLots") > x.findIndex((l) => /^#群益/.test(l)) && x.indexOf("USDT") > x.findIndex((l) => /^#主帳/.test(l)), [th, x]);
        const own = lines(show(w, "pos", "okx__a2")), dust = w.report.account.venues.okx__a2.positions; ok(env + " 沒分到這個帳戶、也沒有部位的策略不列", x.filter((l) => /^BTCUSDT/.test(l)).length === 1 && x.filter((l) => /txfProd/.test(l)).length === 1 && !own.some((l) => /txfProd/.test(l)) && own.some((l) => /^BTCUSDT/.test(l)), [x, own]);
        w.report.config.allocations.b = { capital: 5 }; w.report.config.amounts.b = 5; w.report.states.b = { symbol: "ETHUSDT", position: 1, market: "swap" }; dust.ETHUSDT = long(40); w.report.trade_accounts[1].last_reconcile.ledger.ETHUSDT = { side: "long", size: 40 };
        const eth = lines(show(w, "pos", "okx__a2")).filter((l) => /^ETHUSDT/.test(l)); ok(env + " 沒分到這個帳戶但帳本上還有部位的照列,目標 0", eth.length === 1 && /^ETHUSDTtr\.mkt\.swap\|0\|\+40\|.40$/.test(eth[0]), eth);
        ok(env + " 交易歷史:OKX 的單寫 OKX 帳戶的幣(USD,lib/account_okx.py),不寫第一個帳戶的 TWD", amt.some((s) => /10USD$/.test(s)) && !amt.some((s) => /TWD/.test(s)) && note.length === 0 && byCls(log, "multi-ccy").length === 1, [amt, note]);
        { const all = w.report.orders; w.report.orders = all.filter((o) => o.exchange === "okx"); const one = show(w, "hist"); ok(env + " 交易歷史:只有一種幣、沒有口數單 → 幣別照舊只寫在表下那一行(跟口數單混著時寫在每一列,上一條)", byCls(one, "multi-ccy").length === 0 && J(byCls(one, "unit-note").map((n) => n.textContent)) === J(['tr.unitNote{"c":"USD"}']), byCls(one, "unit-note").map((n) => n.textContent)); w.report.orders = all; }
        w.report.orders.push(buy(80, "bybit", "bybit__a3")); w.report.trade_accounts.push({ id: "bybit__a3", name: "三", bound: true, halt: {}, alive: true, heartbeat_at: T1, account: { ok: true, equity: 1, currency: "USDT" } }); w.report.account.venues.bybit__a3 = { ok: true, equity: 1, currency: "USDT" };
        const two = show(w, "hist"); ok(env + " 交易歷史:兩種幣時各寫各的,表下不寫單一的金額單位", J(byCls(two, "amt").map((n) => n.textContent).sort()) === J(["10USD", "10USDT", "1tr.lotUnit"]) && byCls(two, "unit-note").length === 0 && byCls(two, "multi-ccy").length === 1, byCls(two, "amt").map((n) => n.textContent)); }
      // 舊回報、只有一個帳戶、清單還沒帶:照舊的畫法,沒有分組
      { const one = (o) => { const w = fleet(env, [A("binance", "Binance", 500)], o); return w; }, plain = one(), old = one(), late = fleet(env, three()); old.report.trade_accounts = undefined; delete old.report.config.allocations; late.report.trade_accounts = undefined;
        const none = [plain, old, late].map((w) => ["pos", "assets"].map((k) => byCls(show(w, k), "acct-grp-h").length + "/" + w.$("tr-" + k).kids.length)); ok(env + " 只有一個帳戶、舊回報、清單還沒帶:不分組", none.every((x) => x.every((y) => /^0\/[1-9]/.test(y))), none); }
    } }
  // 設定 › 下單方式:寫的要跟機器送的一樣(lib/execute.py:台灣期貨一律市價,其他照整台那一個設定)。加開的 id 照回報(<交易所>__aN),不先轉好
  for (const env of ["cloud", "local"]) for (const tw of ["capital", "president"]) {
    const RUN = (id) => (typeof id === "string" ? { id, bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: { ok: true } } : id), ids = (l) => Object.fromEntries(l.filter((a) => a.bound !== false).map((a) => [a.id, /__a/.test(a.id) ? RAW : OWN]));
    const mk = (list, eff, scope) => { const ta = list.map(RUN), w = world({ env, report: { venues: ids(ta), account: { ok: true, venues: Object.fromEntries(ta.map((a) => [a.id, { ok: true, equity: 1 }])) }, trade_accounts: list.length > 1 || /__a/.test(ta[0].id) ? ta : undefined, execution_effective: eff, config: { amounts: { a: 5 }, exchanges: { a: ta[0].id } } } });
      w.S.scope = scope || null; return w; };
    const sec = (...a) => { const w = mk(...a), card = new w.El("div"); w.run("trExecSection")(card, w.run("trReport()"), w.run("trVenueId()"));
      const sel = card.all().find((n) => n.tagName === "SELECT"), inp = card.all().find((n) => n.tagName === "INPUT"), said = card.all().some((n) => n.textContent === "tr.exec.market" && /\btr-tipb\b/.test(n.className));
      return [sel ? sel.value + (sel.disabled ? " off" : "") + (sel.all().some((n) => n.value === "custom-ask") ? " ask" : "") : said ? "plain" : null, (inp || {}).value || null, byCls(card, "tr-exec-note").map((n) => n.textContent).join()]; };
    const T30 = { type: "twap", duration_min: 30 }, CH = { type: "chase" }, NOTE = "tr.exec.tw", PLAIN = ["plain", null, ""], mix = [tw, "okx__a2"], add = ["binance", tw + "__a2"], gone = (id) => ({ id, bound: false, halt: {} });
    const same = (name, got, want) => ok(env + " 下單方式、" + tw + ":" + name, J(got) === J(want), got);
    same("跟加密並存、全部帳戶寫存的值、可以改,下面照留台灣期貨那一句", [sec(mix, T30), sec(mix, CH), sec(mix, { type: "market" })], [["twap ask", "30", NOTE], ["chase ask", null, NOTE], ["market ask", null, NOTE]]);
    same("原本加密、加開的是期貨商也一樣;模擬照加密", [sec(add, T30), sec(["paper", tw + "__a2"], CH), sec(["paper", tw], CH)], [["twap ask", "30", NOTE], ["chase ask", null, NOTE], ["chase ask", null, NOTE]]);
    same("看著加密帳戶寫存的值、沒有那一句;看著期貨商寫文字「市價」、不畫選單", [sec(mix, T30, "okx__a2"), sec(mix, T30, tw), sec(add, T30, "binance"), sec(add, T30, tw + "__a2")], [["twap ask", "30", ""], PLAIN, ["twap ask", "30", ""], PLAIN]);
    same("全部是台灣期貨(含只剩加開的那個)寫文字「市價」", [sec([tw], T30), sec([tw, tw + "__a2"], T30), sec([tw + "__a2"], T30)], [PLAIN, PLAIN, PLAIN]);
    same("解除了的帳戶不算", [sec([gone("binance"), tw + "__a2"], T30), sec(["binance", gone(tw + "__a2")], T30)], [PLAIN, ["twap ask", "30", ""]]);
    same("單一加密帳戶照舊", [sec(["okx"], T30)], [["twap ask", "30", ""]]);
    // 整個設定分頁真的畫:第二張卡的標題只在多帳戶、改得動時出;第一張卡的「帳戶」照舊
    const TJ = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"), at = TJ.indexOf("\nfunction trPaintSet("), paintSet = "(" + TJ.slice(at, TJ.indexOf("\n}\n", at) + 2) + ")";
    const heads = (...a) => { const w = mk(...a); if (w.S.exec && a[3]) a[3](w); w.S.sig = {}; w.run("(f) => { trPaintSet = f; }")(w.run(paintSet)); w.run("trPaintSet")(); const gs = byCls(w.$("tr-set"), "pfs-grp"); return gs.map((g) => (g.kids[0].cls.has("pfs-head") ? g.kids[0].kids[0].tagName + " " + g.kids[0].kids[0].textContent : "-")).join(); };
    const ACC = "H6 tr.account", BOTH = ACC + ",H6 macct.all", ONE = ACC + ",-";
    same("第二張卡的標題:全部帳戶、看著加密帳戶 → 有;送出中照留", [heads(mix, T30), heads(mix, T30, "okx__a2"), heads(add, T30, "binance"), heads(["binance", "okx__a2"], T30, "okx__a2"), heads(mix, T30, null, (w) => { w.S.sending = { execution: true }; })], [BOTH, BOTH, BOTH, BOTH, BOTH]);
    same("第二張卡的標題:看著期貨商、全部是期貨商、單一帳戶、設定讀不到 → 沒有", [heads(mix, T30, tw), heads([tw, tw + "__a2"], T30), heads([tw], T30), heads(["okx"], T30), heads(mix, T30, null, (w) => { w.report.config = null; })], [ONE, ONE, ONE, ONE, ONE]);
  }
  // 期貨商帳上的個股期、選擇權也是口數:部位表的「策略外」與解除連接框四家各一次;合計不變,不掛名目
  for (const tw of ["capital", "president", "sinopac", "fubon"]) {
    const P = (size, more) => Object.assign({ side: "long", size, unrealized_pnl: 10, margin: 100 }, more), READ = { ok: true, equity: 1000, currency: "TWD" }, last = { ts: new Date(T0).toISOString().replace("Z", ""), actual: {}, target: {}, orders: [], gates: {}, ledger: { TXF: { side: "long", size: 1 } } };
    const mk = (positions, more, extraV) => { const w = world({ env: "local", fubon: true, report: { venues: Object.assign({ [tw]: OWN }, more ? { binance: OWN } : {}), self_ledger: extraV !== "acct", last_reconcile: last, trade_accounts: undefined, daemon: {}, states: { a: { symbol: "TXF", position: 1 } }, account: { ok: true, read_at: T0 / 1000 + 1, venues: Object.assign({ [tw]: Object.assign({ positions }, READ) }, more ? { binance: { ok: true, equity: 10, currency: "USDT", positions: more } } : {}) }, config: { amounts: { a: 1 }, exchanges: { a: tw } } } }); return w; };
    const OUT = { TXF: P(1), CDFA7: P(5), TXO22000J6: P(2) }, table = (w) => w.run("poSigTable(trReport(), trReport().config.amounts, trReport().states, 'trade')"), rowOf = (b, sym) => { const tr = b.all().find((n) => n.tagName === "TR" && n.kids[0] && n.kids[0].textContent.startsWith(sym)); return tr && [tr.kids[0].textContent, tr.kids[2].textContent, tr.kids[2].title || ""]; };
    const b = table(mk(OUT)), foot = (x) => byCls(x, "po-foot").map((n) => n.textContent).join(), grp = b.all().filter((n) => n.cls.has("grp-l")).map((n) => n.textContent);
    ok(tw + ":部位表的個股期、選擇權寫口數、標期貨,跟台指期同一區,不掛名目", J([rowOf(b, "CDFA7"), rowOf(b, "TXO22000J6")]) === J([["CDFA7tr.mkt.futtr.unmanagedTag", "+5", ""], ["TXO22000J6tr.mkt.futtr.unmanagedTag", "+2", ""]]) && !grp.length && /tr\.lotsUnit/.test(b.all().find((n) => n.tagName === "THEAD").textContent), [rowOf(b, "CDFA7"), rowOf(b, "TXO22000J6"), grp]);
    ok(tw + ":表底合計照舊(三列相加)", foot(b).includes('po.dUpnl{"v":"+30"}') && foot(b).includes('po.dMargin{"v":"300"}'), foot(b));
    const m = table(mk(OUT, { TXNUSDT: P(500) })); ok(tw + " 跟加密所並存:加密那一列照舊寫金額、在自己那一區", J([rowOf(m, "TXNUSDT"), rowOf(m, "CDFA7")]) === J([["TXNUSDTtr.mkt.swaptr.unmanagedTag", "+500", ""], ["CDFA7tr.mkt.futtr.unmanagedTag", "+5", ""]]) && J(m.all().filter((n) => n.cls.has("grp-l")).map((n) => n.textContent)) === J(["USDT", "tr.grpLots"]), [rowOf(m, "TXNUSDT"), m.all().filter((n) => n.cls.has("grp-l")).map((n) => n.textContent)]);
    const box = (id, w) => { const p = w.run("trUbPositions")(w.run("trReport()"), id), dl = w.run("trUbList")(id, p.rows, p.at, null); return dl.all().filter((n) => n.tagName === "DD").map((n) => [n.textContent, n.title || ""]); };
    const ub = box(tw, mk(OUT, null, "acct")), mix = box("binance", mk(OUT, { TXNUSDT: P(500) }, "acct"));
    ok(tw + ":解除連接框每一列都寫口數;加密所那一框照舊寫金額", J(ub) === J([["1tr.lotUnit", ""], ["5tr.lotsUnit", ""], ["2tr.lotsUnit", ""]]) && mix.length === 1 && /^500/.test(mix[0][0]) && !/lot/.test(mix[0][0]), [ub, mix]);
  }
  // 設計複審 R3:出入金表窄版(內容寬 ≤700,R7.1)每筆兩行,帳戶併進來源那一格;R6:選單每個帳戶列有交易所圖
  { const css = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), q = /@container ov-fl \(max-width: 700px\) \{\n([\s\S]*?)\n\}/.exec(css);
    ok("R3、R7.1:容器 700 切兩行、帳戶欄藏起來改由來源那一格帶、寬版帳戶名截斷", !!q && /"day type amt" "src src ed"/.test(q[1]) && /\.is-multi td\.src::before \{ content: attr\(data-acct\)/.test(q[1]) && /td:is\(\.acct, \.rest\) \{ display: none/.test(q[1]) && /\.ov-fl \{ container: ov-fl \/ inline-size;/.test(css) && /td\.acct \{ max-width: 10em;/.test(css)
      && /@container ov-fl \(min-width: 701px\) and \(max-width: 760px\) \{ \.ov-fl-tbl\.is-multi td\.acct \{ max-width: 8em; \} \}/.test(css) && !/ov-fl \(max-width: 600px\)/.test(css) && !/td\.src \{ width: 100%; max-width: 0;/.test(css));
    ok("R7.4:選單與頂列觸發器的交易所圖 16、選單最寬 420;帳戶表的圖照舊 20", /\.acct-mi :is\(\.acct-logo, \.acct-logo-gap\) \{ width: 16px; height: 16px; \}/.test(css) && /\.acct-trig \.acct-logo \{ width: 16px; height: 16px; \}/.test(css) && /\.acct-logo-gap, \.acct-logo \{ flex: none; width: 20px; height: 20px; \}/.test(css) && /\.acct-menu \{ min-width: 220px; max-width: 420px; \}/.test(css)); }
  // 模擬帳戶也有圖(Blave 記號,同網頁),設定頁那一列左邊才不會空一格;名單上每一家的圖檔都在
  { const w = world({ env: "local" }), fs = require("fs"), dir = require("path").join(__dirname, "..", "shell", "renderer"), ids = w.run("TR_ACCT_LOGO"), of = (v) => { const n = w.run("trAcctLogo")(v); return n.className === "acct-logo" ? n.src : null; };
    ok("模擬帳戶放 Blave 記號、名單上每家的圖檔都在;不認得的留空位", of("paper") === "img/venues/paper.svg" && ids.every((v) => of(v) && fs.existsSync(require("path").join(dir, of(v)))) && of("mybroker") === null, ids.map(of));
    // 連接框列得出的每一家(兩個視角、兩個平台的台灣期貨;開關關著的不算)都要有圖,不然連上後名字左邊空一格
    const listed = [...new Set([...w.run('["local", "cloud"].flatMap((e) => cxVenuesFor(e))'), ...w.run('["win32", "darwin"].flatMap((p) => ["local", "cloud"].flatMap((e) => cxTwTiles(e, p) || [])).map((x) => x[0])')])], bare = listed.filter((v) => !of(v));
    ok("連接框列得出的每一家都在圖的名單上(" + listed.length + " 家)", listed.length >= 13 && listed.includes("coinw") && listed.includes("capital") && !bare.length, "沒有圖:" + bare.join("、")); }
  // 必修 4、11:一張表一個格線(表頭與每列同一組欄)、鈕撐滿、整段不拆、點對齊第一行、熱區寬至少 44、「口」用一般字
  { const css = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), r = (sel) => { const m = new RegExp("(?:^|\\n)" + sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + " \\{([^}]*)\\}").exec(css); return m ? m[1].replace(/\s+/g, " ") : ""; };
    // 帳戶清單改版(designer acct-list-mockup-2026-12-23 › B):寬是表格、窄是左右兩行,門檻中文 544(設計審查 12-23 A1)、其他語言 660;其他語言 439 以下金額到狀態下面
    const cq = (q) => { const i = css.indexOf("@container acct-tbl (" + q + ")"); return i < 0 ? "" : css.slice(i, css.indexOf("\n}", i)).replace(/\s+/g, " "); };
    ok("必修 4:欄寬在 .at-t 一處(容器是外層 .at),表頭、清單、每列都是 subgrid;鈕欄照最長的字", /container: acct-tbl \/ inline-size/.test(r(".at")) && !/grid/.test(r(".at")) && /grid-template-columns:[^;]*fit-content\(45%\) minmax\(80px, max-content\)/.test(r(".at-t")) && /\.at-h,\s*\.at-l,\s*\.ar \{[^}]*grid-column: 1 \/ -1;[^}]*grid-template-columns: subgrid;/.test(css));
    ok("必修 4:鈕撐滿那一欄;金額整段不拆;點對齊狀態詞第一行", /display: grid/.test(r(".ar .c-act")) && /white-space: nowrap/.test(r(".ar :is(.sg, .c-eq)")) && /align-items: start/.test(r(".ar .c-st")) && /margin-top: calc\(\(1lh - 6px\) \/ 2\)/.test(r(".ar .dot")));
    ok("改版:中文 544、其他語言 660 起用表格,欄寬那條以外兩處規則逐條相同;每列 52", (() => { const Z = ":is(:lang(zh), :lang(cn))", cols = /\.at-t \{[^}]*\} /, za = cq("min-width: 544px").split(Z).join("").replace("544", "660"), a = za.replace(cols, ""), zb = cq("min-width: 660px"), b = zb.replace(cols, ""); return b.length > 200 && za !== a && zb !== b && a === b && cq("min-width: 544px").includes(Z) && /\.ar \{ min-height: 52px;/.test(b) && /\.ar \.c-amt \.k \{[^}]*clip-path: inset\(50%\)/.test(b); })());
    ok("A1:中文表格名稱、狀態兩欄最小 104;欄距 544 起 12、600 起 16", /\.at-t:is\(:lang\(zh\), :lang\(cn\)\) \{ grid-template-columns: minmax\(104px, 1\.3fr\) minmax\(104px, 1\.5fr\) [^;]*; column-gap: var\(--space-12\);/.test(cq("min-width: 544px")) && /\.at-t:is\(:lang\(zh\), :lang\(cn\)\) \{ column-gap: var\(--space-16\);/.test(cq("min-width: 600px")));
    ok("A2:失敗句自己一行、從名稱欄拉到最右:兩行版第 3、表格第 2、金額或鈕換行時再往下", /grid-area: 3 \/ 2 \/ 4 \/ -1/.test(r(".ar .err")) && /\.err \{ grid-row: 2;/.test(cq("min-width: 544px")) && /\.err \{ grid-row: 4;/.test(cq("max-width: 439px")) && /\.err \{ grid-row: 4;/.test(cq("max-width: 349px")) && /\.c-act \{ grid-area: 5 \/ 2;/.test(cq("max-width: 349px")));
    ok("A3:轉圈時環 13 與間距 4 從左右內距扣回來,鈕寬不變", /width: 13px/.test(r(".at-go .spin16")) && /gap: var\(--space-4\); padding: 0 calc\(var\(--space-12\) - \(13px \+ var\(--space-4\)\) \/ 2\);/.test(r(".at-go:has(> .spin16)")));
    ok("改版:其他語言 439 以下金額到狀態下面、寫出欄名,中文不動", (() => { const q = cq("max-width: 439px"), rows = q.match(/\.(at-t|at-h|ar)[^{]*\{/g) || []; return rows.length === 6 && rows.every((x) => x.includes(":not(:lang(zh), :lang(cn))")) && /\.money \{ grid-area: 3 \/ 2;/.test(q) && /\.c-eq \.k \{ position: static;/.test(q); })());
    ok("改版:鈕外觀每個寬度都是 32、熱區 -7;表頭沒有線", /min-height: 32px/.test(r(".at-go")) && (css.match(/\.at-go \{/g) || []).length === 1 && (css.match(/\.at-go::before \{/g) || []).length === 1 && /inset: -7px/.test(r(".at-go::before")) && !/box-shadow|border/.test(r(".at-h")));
    ok("帳戶名的熱區補到 44 就停,換行的長名字不壓到上下列(同網頁)", /inset: min\(0px, \(100% - 44px\) \/ 2\) auto min\(0px, \(100% - 44px\) \/ 2\)/.test(r(".ar .nm::before")));
    ok("R7.17 第 11 條:帳戶名放不下就換行、不截斷", /white-space: normal; overflow-wrap: anywhere;/.test(r(".ar .nm .tx")) && !/ellipsis|nowrap|hidden/.test(r(".ar .nm .tx")));
    ok("必修 11:名字熱區寬至少 44", /width: max\(100% \+ var\(--space-8\), 44px\)/.test(r(".ar .nm::before"))); }
  { const w = world({ env: "cloud" }), segs = (xs) => { const n = w.run("trAcctMoneyNode")("x", xs); return byCls(n, "sg").map((g) => g.textContent + "/" + byCls(g, "mono").map((m) => m.textContent).join()); };
    ok("必修 11:「口」不進等寬字,一種單位一段", segs([{ n: "1", u: "口", lots: true }, { n: "900", u: "USDT", lots: false }]).join() === "1 口/1,900 USDT/900 USDT", segs([{ n: "1", u: "口", lots: true }])); }
  // 讀不到滿 30 分的帳戶:那一列講「讀不到這個帳戶」,帳戶頁頁首跟只接一個帳戶時同一句、寫它自己的交易所
  { const NOW = T0 / 1000, OUT = (venue, min) => ({ since: NOW - min * 60, last: NOW - 5, venue, kind: "transient", minutes: min, long: min >= 30 }), VS = V({ binance: eq(1), okx__a2: bad, okx__a3: eq(3) });
    const ZH = new Function(require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS.zh;")(), words = (w) => w.run("(f) => { t = f; }")((k, v) => String(k in ZH ? ZH[k] : k).replace(/\{(\w+)\}/g, (m, n) => (v && n in v ? v[n] : m)));
    const see = (env, a2, top, up) => { const w = world({ env, up, report: { account: VS, venues: { binance: OWN, ...ADDED }, ...(top || {}) }, a2: { account: bad, ...a2 } }); words(w); const S = w.S, row = w.row("okx__a2"), other = w.row("okx__a3"), r = S.st.report;
      S.scope = "okx__a2"; S.st = { ...S.st, report: w.run("trAcctLens")(r, "okx__a2"), whole: S.st }; const p = w.run("(s) => { const p = trHeadParts(s, null); return [p.top, trStateJoin(p), !!p.on, !!p.ink]; }")(w.run("trExecState")(S.st)); return { row: [row.w, row.why, row.dot, row.act].join(), other: other.why, head: p }; };
    // 對照:同一家、只接一個帳戶
    const solo = (env, venue) => { const w = world({ env, report: { trade_accounts: undefined, daemon: { reconciler: { running: true } }, venues: { [venue]: OWN }, account: V({ [venue]: bad }), reconciler: { alive: true, heartbeat_at: NOW, outage: OUT(venue, 40) }, config: { amounts: { a: 5 }, exchanges: { a: venue } } } }); words(w); return w.run("(s) => { const p = trHeadParts(s, null); return [p.top, trStateJoin(p), !!p.on, !!p.ink]; }")("running"); };
    for (const env of ["local", "cloud"]) { const a = see(env, { outage: OUT("okx__a2", 40) }), s = solo(env, "okx");
      ok(env + " 讀不到滿 30 分:那一列寫「沒有在下單 · 讀不到這個帳戶」,別的帳戶不寫", a.row === "沒有在下單,讀不到這個帳戶,red,none" && a.other === "", a);
      ok(env + " …頁首跟只接一個帳戶時同一句,交易所名照那個帳戶自己的", J(a.head) === J(s) && J(s) === J(["沒有在下單", "沒有在下單，停損也不執行 · 讀不到 OKX 帳戶，重試中", false, true]), [a.head, s]);
      const top = see(env, { outage: OUT("okx__a2", 40) }, { reconciler: { alive: true, heartbeat_at: NOW, outage: OUT("binance", 90) } }); ok(env + " …原本那個帳戶也讀不到:不拿它的交易所名", J(top.head) === J(s), top);
      const short = see(env, { outage: OUT("okx__a2", 10) }), dead = see(env, { outage: null, alive: false, account: eq(2) }, env === "cloud" ? { daemon: undefined } : {}, false), held = see(env, { outage: OUT("okx__a2", 40), halt: { halted: true, source: "web" }, account: eq(2) });
      ok(env + " …不滿 30 分、下單程式停了、停著的:不寫這句", [short, dead, held].every((x) => !x.row.includes("讀不到這個帳戶") && !/停損也不執行|重試中/.test(x.head[1])) && dead.row.startsWith("沒有在下單,,red"), [short, dead, held]); } }
  // 必修 §3.7:預設名——新增時就送、淡字就是它;預設名的帳戶表上不寫第二行、選單不重複交易所名
  { const w = world({ env: "cloud" }), L = w.run("__S").st.report, nm = (list, ven, more) => w.run("trAcctDefaultName")(Object.assign({ trade_accounts: list.map(([id, name]) => ({ id, bound: true, ...(name ? { name } : {}) })) }, more || {}), ven);
    ok("預設名:交易所名;已經有了接最小沒用掉的數字", [nm([["binance"]], "okx"), nm([["okx"]], "okx"), nm([["okx"], ["okx__a2"]], "okx"), nm([["okx"], ["okx__a2", "主帳"], ["okx__a3", "okx 2"]], "okx"),
      w.run("trAcctDefaultName")({ venues: { okx: { credentials: true, pair: true, order: true, account: true } } }, "okx")].join() === "OKX,OKX 2,OKX 3,OKX 3,OKX 2");
    L.trade_accounts.forEach((a) => { delete a.name; });
    const rows = w.run("trAcctTblRows")(L); ok("沒取名的兩個 OKX 分得開、都不寫第二行;自己取名的照寫", rows.map((x) => x.name + "/" + x.ven).join() === "Binance/,OKX/,OKX 2/", rows.map((x) => x.name + "/" + x.ven));
    L.trade_accounts.find((a) => a.id === "okx__a2").name = "副帳"; const r2 = w.run("trAcctTblRows")(L); ok("取了名的寫第二行", r2.some((x) => x.name === "副帳" && x.ven === "OKX"), r2.map((x) => x.name + "/" + x.ven));
    const src = w.src || require("./_macct_world.js").src;
    ok("新增帳戶:淡字是預設名,沒填就送它(這台電腦與雲端兩條)", /i\.placeholder = trAcctDefaultName\(/.test(src) && (src.match(/trAcctNameClean\(CXF\.acctName\) \|\| trAcctDefaultName\(/g) || []).length === 2 && !/macct\.namePh/.test(src)); }
  // 選了一個帳戶後切分頁:點下去那一輪就是那個帳戶的,不等下一次輪詢(真的 trWire 的點擊、鍵盤、trSetScope、trPaint 一路跑)
  { const NAME = { binance: "示範幣安", okx__a2: "示範歐易", okx__a3: "示範副帳" }, SY = { binance: "BTCUSDT", okx__a2: "ETHUSDT", okx__a3: "SOLUSDT" }, ids = Object.keys(NAME), at = T0 / 1000;
    const P = (id) => ({ [SY[id]]: { side: "long", size: 5, qty: 1, exchange: id } }), L = (id) => ({ ok: true, equity: 100, currency: "USDT", positions: P(id), holdings: [{ asset: "H" + SY[id], amount: 1, usd: 1 }] });
    const row = (id) => ({ id, name: NAME[id], venue: id.replace(/__a\d+$/, ""), bound: true, halt: {}, alive: true, heartbeat_at: at, account: L(id), last_reconcile: { ts: at, target: P(id), actual: P(id), ledger: P(id), orders: [] } });
    const order = (id) => ({ ts: new Date(T0 - 60000).toISOString(), action: "BUY", symbol: SY[id], signed_diff: 5, exchange: id.replace(/__a\d+$/, ""), account: id, contributors: [{ strategy: "a", position: 1, amount: 5, contribution: 5 }] });
    const make = (env) => { const w = world({ env, report: { self_ledger: true, venues: { binance: OWN, okx__a2: RAW, okx__a3: RAW }, account: V(Object.fromEntries(ids.map((id) => [id, L(id)]))), trade_accounts: ids.map(row), orders: ids.map(order), order_errors: [], last_reconcile: row("binance").last_reconcile } });
      const src = require("./_macct_world.js").src, i = src.indexOf("function trPaint() {"), tabs = w.$("tr-tabs"); w.run("trPaint = " + src.slice(i, src.indexOf("\n}\n", i) + 2)); w.run("envPaint = () => true");
      w.btn = {}; ["over", "pos", "assets", "hist", "set"].forEach((k) => { const b = new w.El("button"); b.cls.add("main-tab"); b.dataset.tab = k; b.closest = () => b; tabs.appendChild(b); w.btn[k] = b; });
      w.S.list = [{ name: "a", displayName: "a" }]; w.S.listLoaded = true; w.S.landed = true; w.run("MutationObserver = ResizeObserver = class { observe() {} }"); w.run("trWire")();
      w.press = (k) => { tabs.on.click.forEach((f) => f({ target: w.btn[k] })); return w.see(k); }; w.key = (key, k) => { tabs.on.keydown.forEach((f) => f({ key, preventDefault() {} })); return w.see(k); };
      w.see = (k) => { const s = w.$("tr-" + k).textContent; return ids.filter((id) => s.includes(SY[id])).join(); }; w.pick = (id) => w.run("trSetScope")(id); return w; };
    const ALL = ids.join(), T3 = ["pos", "hist", "assets"], seq = (w) => T3.map((k) => w.press(k));
    for (const env of ["cloud", "local"]) {
      const w = make(env), g = {}; g.all = seq(w); w.press("over"); w.pick("binance"); g.one = seq(w); g.head = w.run("trScopeHeadAcct")().id; g.back = seq(w);
      w.pick("okx__a2"); g.here = w.see("assets"); g.two = seq(w); w.press("over"); g.key = [w.key("ArrowRight", "pos"), w.S.tab]; w.pick(null); g.none = seq(w);
      ok(env + " 切分頁:點下去那一輪就照選的帳戶(部位、交易歷史、資產;換帳戶、換回全部、鍵盤切都是)", [g.all, g.none].every((x) => x.every((y) => y === ALL)) && [g.one, g.back].every((x) => x.every((y) => y === "binance")) && g.head === "binance" && g.here === "okx__a2" && g.two.every((y) => y === "okx__a2") && g.key.join() === "okx__a2,pos", g);
      const x = make(env), d = {}; x.pick("okx__a2"); d.one = seq(x); x.report.trade_accounts = x.report.trade_accounts.filter((a) => a.id !== "okx__a2"); delete x.report.venues.okx__a2; delete x.report.account.venues.okx__a2;
      d.gone = [x.press("pos"), x.press("assets")]; x.press("hist"); d.hist = x.$("tr-hist").textContent.includes("SOLUSDT") && x.$("tr-hist").textContent.includes("BTCUSDT"); d.scope = x.S.scope;
      ok(env + " …選的帳戶已經不在清單:點下去就是全部帳戶", d.one.every((y) => y === "okx__a2") && d.gone.every((y) => y === "binance,okx__a3") && d.hist && d.scope === null, d);
      const z = make(env), e = {}; z.pick("binance"); z.press("hist"); z.press("pos"); z.S.sig.pos = null; let done; z.run("trLoadEvents = () => new Promise((r) => { __done = r; })"); z.S.ov.uiAt = z.S.ov.uiTry = 0; z.S.ov.uiReq = null; z.run("trCloseEvLoad")(); done = z.run("__done"); if (done) done(); await z.tick(); e.pos = z.see("pos"); e.ran = typeof done;
      ok(env + " …部位表的事件載到後補畫,照樣只有選的帳戶", e.ran === "function" && e.pos === "binance", e);
    } }
  console.log(red ? "\n" + red + " FAIL" : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
