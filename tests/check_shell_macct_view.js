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
  // 必修 3、13:帳戶表第二行;必修 8:整台啟動框「也會恢復」講是哪個帳戶、哪個商品(Wei 12-22)
  const un = (sym) => ({ halted: true, source: "reconciler", at: T0 / 1000 - 60, reason: "[order_unconfirmed_unparked]" + (sym ? " " + sym + ": 1 fill" : "") }), hang = { halted: true, source: "hang_watch", at: T0 / 1000 - 60 }, usr = { halted: true, source: "web", at: T0 / 1000 - 60 };
  const nokey = { account: { ok: false, error: "bad key" } };
  const why = (env, a2, whole) => world({ env, a2, report: whole ? { halt: { halted: true, source: "web", at: T0 / 1000 - 60 } } : {} }).row("okx__a2").why;
  for (const env of ["cloud", "local"]) {
    const got = { sym: why(env, { halt: un("BTCUSDT") }), nosym: why(env, { halt: un("") }), hang: why(env, { halt: hang }), key: why(env, nokey), autoKey: why(env, { halt: un("BTCUSDT"), ...nokey }), userKey: why(env, { halt: usr, ...nokey }), user: why(env, { halt: usr }), nobind: why(env, { bound: false }), run: why(env, {}), whole: why(env, { halt: un("BTCUSDT") }, true), wholeKey: why(env, nokey, true) };
    ok(env + " 必修 3:結果不明、反覆卡住都是短句", got.sym === 'macct.why.unconf{"sym":"BTCUSDT"}' && got.nosym === "macct.why.unconfNosym" && got.hang === "macct.why.hang", got);
    ok(env + " 必修 13:讀不到帳講讀不到這把金鑰,蓋過可能已成交;自己停的一樣;沒綁金鑰、在跑、自己停著讀得到的不寫", got.key === "macct.why.key" && got.autoKey === "macct.why.key" && got.userKey === "macct.why.key" && !got.user && !got.nobind && !got.run, got);
    ok(env + " 必修 10:整台暫停時原因還在", got.whole === got.sym && got.wholeKey === "macct.why.key", got);
    { const w = world({ env, a2: { name: "主帳", halt: un("BTCUSDT") }, a3: { name: "副帳", halt: hang } }), box = w.run("trAlsoResumes(trReport())"), li = box.all().filter((n) => n.tagName === "LI").map((n) => n.textContent);
      ok(env + " 必修 8:整台啟動框寫出哪個帳戶、哪個商品可能已成交", J(li) === J(['主帳macct.why.unconf{"sym":"BTCUSDT"}', "副帳macct.why.hang"]), li); }
    { const w = world({ env, a2: { name: "主帳", halt: un("BTCUSDT"), ...nokey } }), li = w.run("trAlsoResumes(trReport())").all().filter((n) => n.tagName === "LI").map((n) => n.textContent);
      ok(env + " 必修 8:那個帳戶同時讀不到帳,框裡還是先講可能已成交", J(li) === J(['主帳macct.why.unconf{"sym":"BTCUSDT"}']), li); }
  }
  console.log(red ? "\n" + red + " FAIL" : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
