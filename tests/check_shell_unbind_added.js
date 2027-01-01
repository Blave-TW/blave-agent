// 平倉並解除一個加開的帳戶時,框什麼時候算解除完成。台灣四家期貨商的加開帳戶在回報 venues 裡是交易所名(capital),帳戶代號是 capital__a2;
// 加密交易所兩邊都是帳戶代號。跑 trade.js 本尊(假 DOM)。宿主那一半在 check_shell_daemon.js
// Run: node tests/check_shell_unbind_added.js
const { world, T0 } = require("./_macct_world.js");
let red = 0; const J = JSON.stringify;
const eq = (name, got, want) => { const good = J(got) === J(want); if (!good) red++; console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : "\n  " + J(got) + "\n  " + J(want))); };
const on = { credentials: true, pair: true, order: true, account: true }, SEC = T0 / 1000, TW = ["president", "capital", "sinopac", "fubon"];
const row = (id) => ({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: SEC, account: { ok: true } });
// b 這家的加開帳戶與一個 Binance;venues 的鍵 = key(台灣四家是交易所名)
function setup(id, key, env, o = {}) {
  const w = world({ env, ...o, report: { can_close_unbind: true, txf_session: { open: true }, venues: { binance: on, [key]: on }, trade_accounts: [row("binance"), row(id)],
    account: { read_at: SEC, venues: { binance: { ok: true, equity: 10, positions: {} }, [id]: { ok: true, equity: 20, positions: {} } } },
    config: { amounts: { a: 5 }, exchanges: { a: "binance" }, allocations: { a: { binance: 5, [id]: 5 } } }, daemon: {} } });
  w.run("delClose = () => { __S.closed = (__S.closed || 0) + 1; }"); w.closed = () => w.S.closed || 0;
  w.me = () => w.report.trade_accounts.find((x) => x.id === id);
  w.wait = (held, why) => { w.me().unbind_after_close = { venues: [id], request_id: w.S.ub ? w.S.ub.rid : "u1", held, at: SEC, ...(why ? { why } : {}) }; };
  w.gone = () => { delete w.report.venues[key]; w.report.trade_accounts = w.report.trade_accounts.filter((x) => x.id !== id); };
  w.look = () => { w.run("trUbTick")(); return [w.S.ub && w.S.ub.state, w.closed()]; };
  return w;
}
const press = async (w, id) => { const p = w.run("trUbClose")(w.S, id, [{ sym: "TMF", v: 1, lots: true }], null, false); await w.tick(); return p; };
const last = (w) => (w.boxes[w.boxes.length - 1] || {}).title;

(async () => {
  // 部位清單:富邦(含加開的)寫商品名,帶月份的後面留代碼;別家照舊寫代號。沒平掉的那幾列(機器點名、沒有口數)也一樣
  { const L = [{ sym: "TXF", v: 1, lots: true }, { sym: "MXF", v: 2, lots: true }, { sym: "TMFA7", v: null, lots: false }];
    const w = setup("fubon__a2", "fubon", "local"), names = (id) => w.run("trUbList")(id, L, null, null).all().filter((x) => x.tagName === "DT").map((x) => [x.textContent.replace(/tr\.rel\.long$/, ""), x.cls.has("mono")]);
    w.report.trade_accounts.push(row("fubon"), row("sinopac__a3"));
    const prod = [["tr.txfProd.txf", false], ["tr.txfProd.mxf", false], ["tr.txfProd.tmf（TMFA7）", false]], code = [["TXF", true], ["MXF", true], ["TMFA7", true]];
    eq("解除連接的部位清單:富邦寫大台、小台、微台,別家寫代號", [names("fubon__a2"), names("fubon"), names("sinopac__a3")], [prod, prod, code]); }
  for (const env of ["local", "cloud"]) for (const b of TW) {
    const id = b + "__a2", n = env + " " + id + ":";
    { const w = setup(id, b, env, { reply: () => ({ ok: true, result: "close_then_unbind=started" }) }); await press(w, id); const got = [w.look()];
      w.wait(false); got.push(w.look()); w.wait(true, "unclosed"); const at = w.boxes.length; got.push(w.look()); got.push(w.boxes.length - at); w.look(); got.push(w.look());
      eq(n + "平倉中框留著,平倉失敗換成失敗的框、之後也留著", got, [["run", 0], ["run", 0], ["fail", 0], 1, ["fail", 0]]);
      w.gone(); eq(n + "真的不在了才收掉", w.look(), [null, 1]); }
    { const w = setup(id, b, env, { reply: () => ({ ok: true, result: "close_then_unbind=started" }) }); await press(w, id); w.wait(false); w.look();
      w.report.venues = {}; w.report.venues_unread = true; const a = w.look(); w.report.trade_accounts = null; w.adv(200000); const c = w.look();
      eq(n + "讀不到設定的那幾輪不收框,也不當成失敗", [a, c], [["run", 0], ["run", 0]]); }
    // 回條還沒到之前畫面已經重畫過:機器說平不了時,原因照樣出現
    for (const say of ["flatten_busy", "key_rejected", "market_closed", "unconfirmed"]) {
      const w = setup(id, b, env, { hold: ["close_then_unbind"] }); press(w, id); await w.tick(); const mid = w.look(), before = last(w);
      w.held[0].go({ ok: true, result: "close_then_unbind=" + say }); await w.tick();
      const told = say === "flatten_busy" ? (w.S.acctErrs || {})[id] !== undefined || /tr\.ub\.busy/.test(J(w.S)) : say === "unconfirmed" ? !!w.S.ub && w.S.ub.ackAt > 0 : last(w) !== before;
      eq(n + "機器回 " + say + " → 框沒有先收掉,原因看得到", [mid, told], [["run", 0], true]); }
  }
  // 加密交易所:原本那個帳戶還連著,不算這個帳戶還在
  for (const env of ["local", "cloud"]) { const id = "okx__a2", w = setup(id, id, env, { reply: () => ({ ok: true, result: "close_then_unbind=started" }) });
    w.report.venues.okx = on; w.report.trade_accounts.push(row("okx")); await press(w, id); const a = w.look(); w.gone(); eq(env + " okx__a2:它自己不在了就收掉,原本的 okx 還連著也一樣", [a, w.look()], [["run", 0], [null, 1]]); }
  // 帳戶的框開著時這台變回一個帳戶,或它已經不在:按下不送(送出前重讀才看到的也一樣),框收掉、講一句;沒變的照送
  for (const env of ["local", "cloud"]) { const bad = [], id = "okx__a2", SEEN = ["credentials_remove", "close_then_unbind", "halt", "close_all"], cut = (w) => { w.report.trade_accounts = null; delete w.report.config.allocations; };
    const MOVE = { same: () => {}, gone: (w) => w.gone(), single: (w) => { cut(w); w.report.venues = { binance: on }; }, other: (w) => { w.gone(); w.report.venues.okx = on; w.report.trade_accounts.push(row("okx")); }, left: (w) => { cut(w); w.report.venues = { okx: on }; } };
    for (const id0 of ["okx__a2", "okx"]) for (const [how, move] of Object.entries(MOVE)) for (const late of [false, true]) for (const act of ["keep", "close", "pause", "pauseClose"]) { if (id0 === "okx" && how === "other") continue;
      const w = setup(id0, id0, env, {}), S = w.S, isStop = /^pause/.test(act); w.report.can_flatten = true; if (act === "close") w.me().account = w.report.account.venues[id0] = { ok: false, error: "x" };   // 讀不到部位:框有兩顆,〔平倉並解除〕也在
      w.$("del-scrim").hidden = false; S.tab = id0 === "okx" ? "set" : "over"; const n = w.boxes.length; if (isStop) w.run("trAcctPause")(null, { id: id0, name: "x", venue: "okx" }); else w.run("trUnbind")(null, id0); const b = w.boxes[n]; if (!b) { bad.push([id0, how, act, "沒有框"]); continue; }
      const was = S.api.tradeStatus; if (late) S.api.tradeStatus = async () => { move(w); return was(); }; else move(w);
      const go = act === "keep" || act === "pause" ? b.onOk : b.alt && b.alt.onOk; if (!go) { bad.push([id0, how, act, "沒有這顆", b.title]); continue; }
      go(); await w.tick(); await w.tick(); const sent = w.sent.filter((x) => SEEN.includes(x[0])), told = S.alertText || "", told2 = ((S.acctErrs || {})[""] || {}).text || "";
      const stay = how === "same" || (isStop && late) || (isStop && how === "left" && id0 === "okx");   // 暫停不等重讀:帶著帳戶送,機器自己認;剩下的就是它自己的照送
      if (stay ? sent.length !== 1 || sent[0][1].account !== id0 || told : sent.length || !/macct\.(changed|rej\.gone)/.test(S.tab === "set" ? told2 : told) || (S.tab === "set" ? told : told2) || S.unbinding || S.ub) bad.push([id0, how, late, act, sent, told, !!S.unbinding, !!S.ub]); }
    eq(env + " 框開著時帳戶不在了、或變回一個帳戶:暫停、平倉、解除都不送到剩下的那個", bad, []); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + e.stack); process.exit(1); });
