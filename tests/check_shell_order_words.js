/* 下單方式沒做完(exec_style／exec_filled)、整筆平倉沒成功而部位還在(still_booked)、TWAP 自己當掉:事件列、部位表、系統通知不寫「交易所拒單」,也不叫他調高金額。
 * 一、是哪一種:畫面、主行程、api 三份逐格比(找不到 api 就跳過那一份)。
 * 二、畫面的字跑真的 trOrderWords;叫他自己去平那句只在系統通知。
 * 三、系統通知跑真的 p1Sync。
 * 列畫在哪裡:事件列在 check_shell_trade.js、部位表在 check_shell_own_positions.js。跑法:node tests/check_shell_order_words.js */
const fs = require("fs"), path = require("path"), { spawnSync } = require("child_process"), read = (...p) => fs.readFileSync(path.join(__dirname, "..", ...p), "utf8");
const main = read("shell", "main.js"), src = read("shell", "renderer", "trade.js"), TT = require("../shell/traytext.js"), J = JSON.stringify;
const STR = new Function(read("shell", "renderer", "strings.js") + "; return STRINGS;")();
let red = 0; const ok = (m, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + m); if (!c) { red++; if (got !== undefined) console.log("      " + J(got)); } };
const cut = (s, a, b) => { const i = s.indexOf(a), j = s.indexOf(b, i + a.length); if (i < 0 || j < 0) throw new Error("找不到 " + a); return s.slice(i, j); };
const fnOf = (n) => { const i = src.indexOf("\nfunction " + n + "(") + 1; if (!i) throw new Error("找不到 " + n); const line = src.slice(i, src.indexOf("\n", i)); return /\}\s*(\/\/.*)?$/.test(line) ? line : src.slice(i, src.indexOf("\n}\n", i) + 2); };
const vars = (s) => s.replace(/^(const|let) /gm, "var ");
var LANG = "zh", TR = { st: { alive: true, report: null }, list: [], env: "local" }, PAPER = "paper", CAPITAL = "capital", CX_VENUES = { okx: { label: "OKX" }, binance: { label: "Binance" } };
var t = (k, v) => { let s = STR[LANG][k]; if (s === undefined) throw new Error("沒有這個字 " + k); for (const x of Object.keys(v || {})) s = s.split("{" + x + "}").join(String(v[x])); return s; };
eval(vars(cut(src, "/* ── 純邏輯(", "/* ── 純邏輯到此")) + "\n" + vars(cut(src, "/* ── 視角純邏輯(", "/* ── 視角純邏輯到此")) + "\n" + vars(cut(src, "const TR_EV_P1 = [", "\nfunction trOvEvents(")) + "\n"
  + ["trVenueLabel", "trVenueKind", "trOrderErrText", "trBook", "trLivePositions", "trTwBroker", "trCcy", "trFmt"].map(fnOf).join("\n"));

// 一、是哪一種
{ const P1 = new Function(cut(main, "const P1_CLOSE_STAR_RE = ", "\n") + "\n" + cut(main, "function p1WordCase(", "\nfunction p1WontSay(") + "\nreturn p1WordCase;")(), rows = [];
  for (const exec_style of [undefined, "chase", "twap", "custom", "market", "toString", 5]) for (const exec_filled of [undefined, true, false, "yes"]) for (const still_booked of [undefined, "refused", "skipped", "part", true])
    for (const x of [{}, { unseen: true }, { close_all: true }]) rows.push(JSON.parse(J({ symbol: "BTCUSDT", exchange: "okx", error: "x", exec_style, exec_filled, still_booked, ...x })));
  const a = rows.map(trWordCase), b = rows.map(P1), want = (e) => trWordCase(e);
  ok("畫面與主行程判得一樣(" + rows.length + " 格),認不得的值照舊", J(a) === J(b) && want({ exec_style: "market", exec_filled: true }) === null && want({ still_booked: "part" }) === null && want({}) === null, rows.filter((_, i) => a[i] !== b[i]));
  ok("still_booked 先於 exec_style;別種列(帶 kind)、全部平倉那列不算", want({ still_booked: "refused", exec_style: "chase", exec_filled: false }) === "refused" && [{ kind: "exit_leftover" }, { error: "close-all: x" }, { error: "[order_reject:below_min_size] close-all: x" }]
    .every((x) => want({ error: "x", still_booked: "refused", ...x }) === null && P1({ error: "x", still_booked: "refused", ...x }) === null));
  // 用戶自己掛的平倉單佔住張數(CoinW):全部平倉時被擋的那列(close-all:)也算;api 那份還不認得這個值,先只比畫面與主行程
  { const O = { symbol: "BTCUSDT", exchange: "coinw", error: "x", still_booked: "occupied" }, r2 = [{}, { error: "close-all: x" }, { exec_style: "chase", exec_filled: false }, { kind: "exit_leftover" }, { unseen: true }, { close_all: true }, { reason: "resumed", error: "close-all: x" }].map((x) => ({ ...O, ...x }));
    ok("佔住張數的平倉:畫面與主行程判得一樣", J(r2.map((e) => trWordCase(e))) === J(["occupied", "occupied", "occupied", null, null, null, null]) && J(r2.map((e) => trWordCase(e))) === J(r2.map(P1)), [r2.map((e) => trWordCase(e)), r2.map(P1)]);
    const r4 = r2.map((e) => ({ ...e, still_booked: "settling" }));
    ok("…交易所一直在結算的也是", J(r4.map((e) => trWordCase(e))) === J(["settling", "settling", "settling", null, null, null, null]) && J(r4.map((e) => trWordCase(e))) === J(r4.map(P1)), [r4.map((e) => trWordCase(e)), r4.map(P1)]); }
  { const O = { symbol: "BTCUSDT", exchange: "kucoin", error: "x" }, r5 = [{ still_booked: "region" }, { still_booked: "region", error: "close-all: x" }, { still_booked: "region", reason: "resumed", error: "close-all: x" }, { still_booked: "region", unseen: true },
      { leg: "reduce", wont_clear: "region" }, { leg: "entry", wont_clear: "region" }, { leg: "entry", entries_held: "region" }, { leg: "entry", entries_held: "region", exec_style: "chase", exec_filled: true }, { leg: "reduce", entries_held: "region" }, { leg: "entry", entries_held: "x" }, { leg: "entry", entries_held: "region", kind: "exit_leftover" }].map((x) => ({ ...O, ...x }));
    ok("因地區限制不收單:畫面與主行程判得一樣", J(r5.map((e) => trWordCase(e))) === J(["region", "region", null, null, "wont", null, "held", "held", null, null, null]) && J(r5.map((e) => trWordCase(e))) === J(r5.map(P1)), [r5.map((e) => trWordCase(e)), r5.map(P1)]); }
  const regionRows = ["region", "x", undefined].flatMap((v) => [["entry", "still_booked"], ["reduce", "still_booked"], ["reduce", "wont_clear"], ["entry", "entries_held"]].flatMap(([leg, k]) => [undefined, "chase"].map((exec_style) => JSON.parse(J({ symbol: "BTCUSDT", exchange: "kucoin", error: "x", leg, [k]: v, exec_style, exec_filled: exec_style && false })))));
  const wontRows = [];   // 給 api 比的(那邊用欄位認全部平倉與別種列,也還不認得佔住張數)
  // 平倉送不出去、不會自己好(wont_clear):太小、佔住張數、讀不到部位、有成交過、TWAP 當掉的先;進場列、認不得的值照舊
  { const W = { symbol: "BTCUSDT", exchange: "okx", error: "x", leg: "reduce" }, r3 = [];
    for (const wont_clear of [undefined, "key", "symbol", "reduce", "mode", "custom", "toString", true]) for (const leg of ["reduce", "entry", undefined]) for (const exec_style of [undefined, "chase", "twap", "custom", "market"]) for (const exec_filled of [undefined, true, false])
      for (const x of [{}, { unseen: true }, { still_booked: "refused" }, { still_booked: "occupied" }, { kind: "ledger_short" }, { error: "close-all: x" }]) r3.push(JSON.parse(J({ ...W, wont_clear, leg, exec_style, exec_filled, ...x })));
    wontRows.push(...r3.filter((e) => e.leg === "reduce" && !e.kind && e.error === "x" && e.still_booked !== "occupied"));
    const a3 = r3.map(trWordCase), b3 = r3.map(P1), c3 = (o) => trWordCase({ ...W, ...o });
    ok("平倉送不出去:畫面與主行程判得一樣(" + r3.length + " 格)", J(a3) === J(b3), r3.filter((_, i) => a3[i] !== b3[i]).slice(0, 3));
    ok("…五種都認得;沒帶、認不得、進場列照舊", ["key", "symbol", "reduce", "mode", "custom"].every((k) => c3({ wont_clear: k, ...(k === "custom" ? { exec_filled: false } : {}) }) === "wont" && c3({ wont_clear: k, exec_style: "chase", exec_filled: false }) === "wont" && c3({ wont_clear: k, exec_style: "chase" }) === null && c3({ wont_clear: k, leg: "entry" }) === null) && [undefined, "x", "toString", true].every((k) => c3({ wont_clear: k }) === null));
    ok("…讀不到部位、太小、佔住張數、有成交過、TWAP 當掉、全部平倉的先", J([{ unseen: true }, { still_booked: "refused" }, { still_booked: "occupied" }, { exec_style: "chase", exec_filled: true }, { exec_style: "twap" }, { error: "close-all: x" }].map((x) => c3({ wont_clear: "key", ...x }))) === J([null, "refused", "occupied", "filled", "lost", null])); }
  const py = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py");
  if (!fs.existsSync(py) || !/^def still_booked\(/m.test(fs.readFileSync(py, "utf8"))) console.log("SKIP  api 端比對(需要 monorepo 版面或 BLAVE_API_DIR,而且那份 api 認得 still_booked)");
  else { const all = rows.concat(/^def wont_clear\(/m.test(fs.readFileSync(py, "utf8")) ? wontRows : [], /^def entries_held\(/m.test(fs.readFileSync(py, "utf8")) ? regionRows : []), r = spawnSync("python3", ["-I", "-c", `
import ast, json, re, sys
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read()); ns = {"re": re}
names = {"_EXEC_STYLES", "_STILL_BOOKED_WHY", "still_booked", "exec_failed", "_twap_symbol", "wont_clear", "_wont_kind", "_WONT_CLEAR_WHY", "_REGION_WHY", "_REGION_OUT", "entries_held", "_ENTRIES_HELD"}
body = [n for n in tree.body if getattr(n, "name", None) in names or isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in names]
exec(compile(ast.Module(body=body, type_ignores=[]), "notify", "exec"), ns)
out = []
for d in json.load(sys.stdin):
    try: out.append(ns["still_booked"]("order_error", d) or ("wont_clear" in ns and ns["wont_clear"]("order_error", d) and "wont") or ("entries_held" in ns and ns["entries_held"]("order_error", d) and "held") or ns["exec_failed"]("order_error", d))
    except TypeError: out.append("TypeError")
print(json.dumps(out))`, py], { input: J(all), encoding: "utf8" }), c = JSON.parse(r.stdout || "null"), w = all.map(trWordCase);
    ok("api 判得一樣(" + all.length + " 格)", J(w) === J(c), c ? all.map((e, i) => [e, w[i], c[i]]).filter((x) => x[1] !== x[2]).slice(0, 5) : r.stderr); } }

// 二、畫面的字
const now = Date.now(), iso = (min) => new Date(now - min * 60000).toISOString().replace("Z", "");
const rep = (o) => ({ venues: { okx: { credentials: true, pair: true, order: true, account: true } }, self_ledger: true, reconciler: { alive: true }, halt: { halted: false }, orders: [],
  last_reconcile: { ts: iso(1), target: {}, actual: { BTCUSDT: { side: "long", size: 60 }, "ETHUSDT@spot": { side: "long", size: 60 } }, ledger: { BTCUSDT: { side: "long", size: 50 }, "ETHUSDT@spot": { side: "long", size: 50 } } }, ...o });
const HALT = { halt: { halted: true, source: "web", freeze: true } }, row = (o) => ({ ts: iso(3), symbol: "BTCUSDT", exchange: "okx", error: "bad price", ...o });
const say = (o, r, table) => { const x = rep(r); TR.st.report = x; const w = trOrderWords(x, row(o), table); return w && w.head + "|" + w.note; };
const FIL = { exec_style: "chase", exec_filled: true }, NONE = { exec_style: "custom", exec_filled: false }, LOST = { exec_style: "twap" }, REF = { still_booked: "refused" };
{ const got = [say(FIL), say(FIL, HALT), say(NONE), say(NONE, HALT), say({ ...LOST, exec_filled: false }), say({})];
  ok("沒做完:標題寫哪一種,附註寫有沒有成交、會不會再送;停著不說會再送", J(got) === J(["限價追價沒做完|已經有成交，還差的下一輪會照訊號再送。", "限價追價沒做完|已經有成交。", "自訂下單沒做完|這次沒有成交，5 分鐘內會照訊號再送。", "自訂下單沒做完|這次沒有成交。", "TWAP 沒做完|這次沒有成交，5 分鐘內會照訊號再送。", null]), got); }
{ const CUT = "TWAP 中斷，已暫停下單|平倉與停損也不執行。成交可能沒記進帳本。先核對交易所部位跟工作頁是否一致，再按「啟動下單」。", OLD = t("tr.ov.evExecInterrupted") + "|" + t("tr.ov.evExecInterruptedNote");
  const got = [say(LOST, HALT), say(LOST, HALT, true), say(LOST, {}, true), say({ ...LOST, account: "okx__a2" }, HALT)];
  ok("TWAP 不知道成交多少 = 自己當掉:講中斷、已暫停;已經再啟動的部位表那一行、只停一個帳戶的照原本那句", J(got) === J([CUT, CUT, OLD, OLD]), got);
  const ev = (d) => { const x = trEventText("execution_interrupted", d, null, null, now); return [x[0] + "|" + x[1], x[4]]; };
  ok("…execution_interrupted 只認「標的(twap)」:一組字、代號另外寫;別種中斷、卡住、帶帳戶的照原句", J(ev({ keys: "BTCUSDT@spot(twap)" })) === J([CUT, "BTCUSDT"]) && [{ keys: "BTCUSDT#market(market)" }, { keys: "BTCUSDT(twap), ETHUSDT(twap)" }, { keys: "BTCUSDT(twap)", account: "okx" }].every((d) => ev(d)[0] === OLD) && !ev({ keys: "BTCUSDT(twap)", cause: "hang" })[0].includes("TWAP"), ev({ keys: "BTCUSDT(twap)" })); }
const OUT = "急著出場，就到 OKX app 只平掉 Blave 那一份。", SPOT = "先別自己賣，Blave 可能會再賣一次。", H = "平倉沒成功，部位還在|";
const SREF = { ...REF, symbol: "ETHUSDT@spot" };
{ const only = H + "交易所說數量太小。", AGAIN1 = "Blave 每輪會再試。", got = [say(REF), say({ still_booked: "skipped" }), say(REF, HALT), say(SREF), say(SREF, HALT), say({ ...SREF, exchange: "paper" })];
  ok("平倉沒成功:寫原因、會再試;現貨多一句先別自己賣,停著不說會再試,模擬不叫他別賣", J(got) === J([only + AGAIN1, H + "這筆單沒有成立。" + AGAIN1, only, only + "Blave 每輪會再試。" + SPOT, only + SPOT, only + "Blave 每輪會再試。"]), got);
  // 他照通知平掉 Blave 那 50 之後帳戶剩自己的:少的、反方向的、比帳本大的。帳本還沒跟上
  const lr = (o) => ({ last_reconcile: { ...rep().last_reconcile, ...o } }), own = [["long", 10], ["short", 10], ["long", 100]].map(([side, size]) => lr({ actual: { BTCUSDT: { side, size } } }));
  const mine = own.flatMap((o) => [say(REF, o), say(REF, o, true), say(REF, { ...o, ...HALT }, true)]);
  ok("帳戶剩他自己的(同方向、反方向、比帳本大):事件列與部位表都不叫他去平;停著只寫原因", mine.length === 9 && mine.every((x, i) => x === (i % 3 === 2 ? only : only + AGAIN1)), mine);
  const old = [say(REF, lr({ actual: {} })), say({ ...REF, ts: iso(600), last_at: iso(20) }), say(REF, { orders: [{ ts: iso(2), symbol: "BTCUSDT", exchange: "okx", legs: [{ executed_qty: 1 }] }] })];
  ok("合約:帳戶已經沒有、好一陣子沒再試、之後成交過,只寫原因", old.every((x) => x === only), old);
  const fill = (min, o) => ({ orders: [{ ts: iso(min), symbol: "ETHUSDT@spot", exchange: "okx", legs: [{ executed_qty: 1 }], ...o }] });
  const gone = [say(SREF, lr({ actual: {} })), say(SREF, lr({ ledger: {} })), say(SREF, lr({ actual: {} }), true), say({ ...SREF, ts: iso(600), last_at: iso(20) }), say(SREF, fill(2))];
  ok("現貨:帳戶或 Blave 的紀錄已經沒有、好一陣子沒再試、之後成交過,只寫原因", gone.every((x) => x === only), gone);
  ok("…一直在試的舊列、之前的成交、別的標的的成交照講", [say({ ...SREF, ts: iso(600), last_at: iso(2) }), say(SREF, fill(9)), say(SREF, fill(2, { symbol: "BTCUSDT" }))].every((x) => x.endsWith(SPOT))); }
{ const O = { still_booked: "occupied" }, ALL = { ...O, error: "close-all: x" }, B = "你掛的平倉單佔住了張數。", DO = B + "到 OKX app 撤掉，Blave 下一輪就會平。", OFF = B + "到 OKX app 撤掉，但 Blave 不會接著平。", old = { ts: iso(600), last_at: iso(20) };
  const gone = { last_reconcile: { ...rep().last_reconcile, actual: {} } }, fill = { orders: [{ ts: iso(1), symbol: "BTCUSDT", exchange: "okx", legs: [{ executed_qty: 1 }] }] };
  const got = [say(O), say(O, {}, true), say(O, HALT), say(ALL, HALT), say({ ...ALL, ...old }, HALT), say({ ...O, ...old }, {}, true), say(O, gone), say(ALL, { ...gone, ...HALT }), say(O, fill), say({ ...O, ...old }), say(ALL)];
  { const SET = { still_booked: "settling", exchange: "kucoin" }, W = "KuCoin 正在結算，暫時不收單。", all = { ...SET, error: "close-all: x" }, fk = { orders: [{ ...fill.orders[0], exchange: "kucoin" }] };
    const s = [say(all, HALT), say(all, HALT, true), say(SET), say(all, { ...gone, ...HALT }), say(all, fk), say({ ...all, ...old }, HALT)];
    ok("交易所一直在結算:過幾分鐘再平一次;部位不在了、平掉過、舊的那列只留第一句", J(s) === J([W + "過幾分鐘再平一次。", W + "過幾分鐘再平一次。", W + "過幾分鐘再平一次。", W, W, W].map((x) => H + x)), s);
    const S = "這筆單沒有成立。", tab = (o, r) => { const x = rep(r); TR.st.report = x; const w = trOrderWords(x, row({ ...all, ...o }), true); return [w.head + "|" + w.note, w.act]; };
    const past = [tab({ ts: iso(16) }, HALT), tab({ ts: iso(600), error: "x" }), tab({ ts: "?" }, HALT), tab({ ts: iso(600), last_at: iso(16) }, { ...gone, ...HALT })], now2 = [tab({ ts: iso(14) }, HALT), tab({ ts: iso(600), last_at: iso(14) }, HALT)];
    ok("…部位表那一行看最後一次失敗(last_at):15 分鐘內照寫結算,超過或讀不出時間就換成一般那句,不說會再試;部位還在就照舊標紅", J(past) === J([[H + S, true], [H + S, true], [H + S, true], [H + S, false]]) && J(now2) === J([[H + W + "過幾分鐘再平一次。", true], [H + W + "過幾分鐘再平一次。", true]]), [past, now2]); }
  { const W = "KuCoin 因地區限制不收單。", R = { still_booked: "region", exchange: "kucoin", error: "close-all: x" }, E = { leg: "entry", entries_held: "region", exchange: "kucoin", exec_style: "chase", exec_filled: false }, L = { leg: "reduce", wont_clear: "region", closes: "all", exchange: "kucoin" };
    const act = (r) => { const x = rep(r); TR.st.report = x; return trOrderWords(x, row(R), true).act; }, note = (() => { const x = rep(), e = row({ ...E, error: "[order_reject:region_blocked] x" }); TR.st.report = x; return trOrderWordNote(trOrderWords(x, e), e, false, true); })();
    const s = [say(R, HALT), say(E), say(E, HALT), say(L), say(L, HALT), say({ ...L, closes: "part" }), say(L, gone), note], AG = "Blave 每輪會再試。", HE = "Blave 會隔一陣子再試，收單就恢復。";
    ok("因地區限制不收單:平倉、減碼、新倉各寫各的,停著不說會再試;部位還在的平倉標紅", J(s) === J([H + W, "新倉先不送|" + W + HE, "新倉先不送|" + W, H + W + AG, H + W, "減碼沒成功，部位還在|" + W + AG, H + W, W + HE]) && act(HALT) === true && act({ ...gone, ...HALT }) === false, s); }
  ok("用戶自己掛的平倉單佔住張數:叫他撤掉,停著、全部平倉的不說下一輪會平;部位不在了、平掉過、沒再試的舊列、已經再啟動的全部平倉只留第一句", J(got) === J([DO, DO, OFF, OFF, OFF, DO, B, B, B, B, B].map((x) => H + x)), got);
  const at = (exchange) => say({ ...O, exchange }, {}, true);
  ok("…寫的是那一列的交易所;加開的帳戶也寫交易所名,認不得的不寫別家的名字", J(["coinw", "kucoin", "kucoin__a2"].map(at)) === J(["CoinW", "KuCoin", "KuCoin"].map((v) => H + DO.replace("OKX", v))) && !/CoinW|\{/.test(at("mybroker")), ["coinw", "kucoin", "kucoin__a2", "mybroker"].map(at)); }
{ const line = (o, lev) => { const x = rep(), e = row(o); TR.st.report = x; return trOrderWordsLine(trOrderWords(x, e, true), e, lev); }, MIN = "[order_reject:below_min_size] x";
  const got = [line(FIL), line({ ...NONE, error: "[order_reject:insufficient_margin] x" }, true), line({ ...REF, error: MIN }), line({ ...FIL, error: MIN })];
  ok("部位表那一行:沒做完的接原因;認得的原因不重講「沒有下單」;平倉沒成功的不叫他調高金額", got[0] === "限價追價沒做完：Bad price。已經有成交，還差的下一輪會照訊號再送。" && got[1] === "自訂下單沒做完：保證金不夠。這次沒有成交，5 分鐘內會照訊號再送。" && got[2] === "平倉沒成功，部位還在：交易所說數量太小。Blave 每輪會再試。" && got[3].startsWith("限價追價沒做完：這次調整量低於") && !got.some((x) => /沒有下單|。。/.test(x)), got);
  LANG = "en"; const en = [line(SREF), line({ ...FIL, error: "bad price." })]; LANG = "zh";
  ok("…英文", J(en) === J(["Close didn’t go through, position still open: The exchange said the size is too small. Blave retries every round. Don’t sell it yourself yet, because Blave may sell again.", "Limit chase didn’t finish: Bad price. Some of it filled. Anything still missing is sent next round, per the signal."]), en); }
{ const note = (o) => { const x = rep(), e = row(o); TR.st.report = x; return trOrderWordNote(trOrderWords(x, e), e, false, true); }, MR = "[order_reject:insufficient_margin] x", N0 = "這次沒有成交，5 分鐘內會照訊號再送。";
  const got = [note({ ...NONE, leg: "entry", error: MR }), note(NONE), note({ ...REF, error: MR })];
  ok("事件列的附註:認得的原因寫在前面、帶上怎麼修,認不得的原文不寫;平倉沒成功的不接", got[0] === "保證金不夠。調低金額、補入資金，或到 OKX 調高這個合約的槓桿（有上限）。" + N0 && got[1] === N0 && got[2].startsWith("交易所說數量太小。") && !got[2].includes("保證金"), got); }

// 平倉送不出去、不會自己好(wont_clear;字照 §7)。事件列與部位表:原因、怎麼處理、會不會再試,合約不叫他自己去平。帳戶模式的字從字串表拿(xw.wcMode、wcOkxDo、wcBitgetDo)
CX_VENUES.bitget = { label: "Bitget" }; CX_VENUES.bitunix = { label: "Bitunix" };
const WC = (k, o) => ({ leg: "reduce", wont_clear: k, closes: "all", ...(k === "custom" ? { exec_style: "custom", exec_filled: false } : {}), ...o }), AGAIN = "Blave 每輪會再試。", STAY = ["mode", "custom"];
const WHY = { key: "這把金鑰不能下單。", symbol: "交易所說這個標的現在不能交易。", reduce: "交易所說能平的數量不夠。", mode: STR.zh["xw.wcMode"].replace("{venue}", "OKX"), custom: "自訂下單的程式出錯，這次沒有成交。" }, KS = Object.keys(WHY);
const DO = { key: "到 OKX 打開交易權限。", symbol: "", reduce: "可能是你平過一部分，或自己掛了平倉單。你掛的單，到 OKX app 撤掉。", mode: STR.zh["xw.wcOkxDo"], custom: "請 agent 修，修好 Blave 就會再平。" };
{ const want = (k, off) => H + WHY[k] + (k === "custom" && off ? "請 agent 修。" : DO[k]) + (off || STAY.includes(k) ? "" : AGAIN);
  const bad = KS.filter((k) => say(WC(k)) !== want(k) || say(WC(k), {}, true) !== want(k) || say(WC(k), HALT) !== want(k, true) || say(WC(k, NONE)) !== want(k));
  ok("平倉送不出去:五種原因各寫各的;停著、帳戶模式、自訂程式不說會再試;下單方式一張都沒成交的也這樣寫", !bad.length, bad.map((k) => [say(WC(k)), want(k)]));
  const old = [[{ ts: iso(600), last_at: iso(20) }, {}], [{}, { last_reconcile: { ...rep().last_reconcile, actual: {} } }], [{}, { orders: [{ ts: iso(1), symbol: "BTCUSDT", exchange: "okx", legs: [{ executed_qty: 1 }] }] }]];
  ok("…好一陣子沒再試、部位不在了、之後成交過:只寫原因", KS.every((k) => old.every(([o, r]) => say(WC(k, o), r) === H + WHY[k])));
  const part = say(WC("key", { closes: "part" })), none = say(WC("key", { closes: undefined }));
  ok("…只減一部分換標題;不知道是不是整筆照平倉寫", part === "減碼沒成功，部位還在|" + WHY.key + DO.key + AGAIN && none === want("key"), [part, none]);
  ok("…現貨多寫先別自己賣,模擬不寫", say({ ...WC("symbol"), symbol: "ETHUSDT@spot" }) === H + WHY.symbol + AGAIN + SPOT && !say({ ...WC("custom"), symbol: "ETHUSDT@spot", exchange: "paper" }).includes(SPOT));
  const fl = [say({ ...FIL, ...WC("key") }), say(WC("symbol", FIL), HALT), say(WC("custom", { exec_filled: true })), say({ ...FIL, ...WC("key"), ts: iso(600), last_at: iso(20) })], F1 = "限價追價沒做完|已經有成交，還差的下一輪會照訊號再送。";
  ok("…已經有成交:標題照沒做完,原因接在後面,舊列不帶怎麼處理;自訂程式出錯不加", J(fl) === J([F1 + WHY.key + DO.key, "限價追價沒做完|已經有成交。" + WHY.symbol, "自訂下單沒做完|已經有成交，還差的下一輪會照訊號再送。", F1 + WHY.key]), fl);
  const V = (ex, k, r) => say(WC(k, { exchange: ex }), r), M = (n) => H + STR.zh["xw.wcMode"].replace("{venue}", n);
  ok("…帳戶模式不合照交易所寫,不寫會再試;別家只寫原因", V("bitget", "mode") === M("Bitget") + STR.zh["xw.wcBitgetDo"] && V("bitunix", "mode") === M("Bitunix"), [V("bitget", "mode"), V("bitunix", "mode")]);
  const hl = [undefined, { agent_check: "foreign" }, { agent_check: "main_key" }].map((w) => V("hyperliquid", "key", { account: { venues: { hyperliquid: { ok: true, ...(w ? { api_wallet: { valid_until: null, checked_at: now / 1000 - 5, ...w } } : {}) } } } }));
  ok("…Hyperliquid 寫 API 錢包,鈕名同設定裡那一顆", J(hl) === J(["cx.hl.renew", "cx.hl.reconnect", "cx.hl.change"].map((k) => H + "API 錢包不能下單。到「自動下單 › 設定」按「" + STR.zh[k] + "」。" + AGAIN)), hl);
  const odd = ["mine", "paper", "capital", "", undefined].flatMap((ex) => KS.map((k) => V(ex, k)));
  // 只減倉第一次被拒:機器不帶 wont_clear(停損可能剛好先成交),照原本那句,不說部位還在
  const once = { leg: "reduce", closes: "all", silent: true, count: 1, error: "[order_reject:reduce_only_rejected] x" }, on = [once, { ...once, exec_style: "chase", exec_filled: false }].map((o) => { const x = rep(), e = row(o); TR.st.report = x; const w = trOrderWords(x, e); return w ? w.head + "|" + trOrderWordNote(w, e, false, true) : trOrderErrText("BTCUSDT", e.error, e); });
  ok("…只減倉只被拒一次:不說部位還在", /只減倉/.test(on[0]) && on[1].startsWith("限價追價沒做完|") && !/部位還在/.test(on.join()), on);
  ok("…模擬帳戶不叫他去交易所", KS.map((k) => V("paper", k)).every((x, i) => x.startsWith(H) && !/到 |app/.test(x.replace(STR.zh["xw.wcCustomDo"], ""))) && V("paper", "key") === H + WHY.key + AGAIN, KS.map((k) => V("paper", k)));
  ok("…不認得的交易所不留空格子", !odd.some((x) => /[{}]|undefined|null|到  /.test(x)), odd); }

// 三、系統通知
{ const NOW = 1_800_000_000, FB = new Function("return {" + cut(main, "  ev_order_error:", "\n  pauseLocal:") + "\n}")();
  const lab = (lang) => { LANG = lang; const o = trOrderWordLabels(); LANG = "zh"; return { ...FB, ...o, ev_order_error: STR[lang]["tr.ov.evErr"], notifPrefixLocal: STR[lang]["tm.notifPrefixLocal"], withStrat: STR[lang]["tm.evWithStrat"], stratOne: STR[lang]["tr.ov.evStratOne"], stratTwo: "x", stratMany: "x" }; };
  const at = (s) => new Date((NOW - s) * 1000).toISOString().replace("Z", "");
  const show = (o, r, lang = "zh", labels) => { const out = [], rows = o.type ? [] : [{ ts: at(3), symbol: "BTCUSDT", exchange: "okx", error: "x", ...o }], evs = o.type ? [{ id: 5, ts: NOW - 2, ...o }] : [];
    const N = Object.assign(function (x) { return { on() {}, show() { out.push(x.title.replace(/^[^：:]*[：:] ?/, "") + "|" + x.body); } }; }, { isSupported: () => true }), T = class extends Date { static now() { return NOW * 1000; } };
    new Function("Notification", "tmLabels", "uiLang", "TT", "Date", "rep", "require", `const _tradeHost = { status: () => ({ alive: true, report: rep }) }, app = { getPath: () => "/x" }, BrowserWindow = {}, path = { join: () => "f" }, fs = { readFileSync: () => '{"id":0,"halt":0,"err":1799999000,"unx":[],"rem":{}}', writeFileSync() {} };
      const venueName = TT.venueLabel, tradePaperOnly = () => false, tradeHasHl = () => false, showMain = () => {}, p1StratLabel = null, console = { error(...a) { throw a[a.length - 1]; } }, remLabelsIn = () => false, remNotify = () => {};
      ${cut(main, "const P1_TYPES", "\n/* 重複提醒那三則的字")}\n${/const remVenue = [\s\S]*?;\n/.exec(main)[0]}\np1Sync();`)(N, labels || lab(lang), lang, TT, T, { halt: { halted: false }, events: evs, order_errors: rows, ...r }, (m) => require(m === "./daemon" ? "../shell/daemon.js" : m)); return out; };
  const S = { strategies: ["a"] }, HT = { halt: { halted: true, at: at(9000), source: "web" } }, CUT = "TWAP 中斷，已暫停下單 · BTCUSDT|平倉與停損也不執行。成交可能沒記進帳本。先核對交易所部位跟工作頁是否一致，再按「啟動下單」。";
  const got = [show({ ...FIL, ...S }), show(NONE), show(NONE, HT), show({ ...REF, ...S, leg: "reduce", since: at(900), count: 3 }), show(REF, HT), show({ ...REF, symbol: "ETHUSDT@spot" })].map((x) => x.join("\n")), want = ["限價追價沒做完 · BTCUSDT|策略「a」：已經有成交，還差的下一輪會照訊號再送。",
    "自訂下單沒做完 · BTCUSDT|這次沒有成交，部位跟策略想要的不一樣。5 分鐘內會照訊號再送。一直這樣，就請 agent 檢查這個下單方式。", "自訂下單沒做完 · BTCUSDT|這次沒有成交，部位跟策略想要的不一樣。一直這樣，就請 agent 檢查這個下單方式。",
    "平倉沒成功，部位還在 · BTCUSDT|策略「a」：交易所說數量太小。Blave 每輪會再試。" + OUT, "平倉沒成功，部位還在 · BTCUSDT|交易所說數量太小。" + OUT, "平倉沒成功，部位還在 · ETHUSDT|交易所說數量太小。Blave 每輪會再試。" + SPOT];
  ok("系統通知:沒做完、平倉沒成功各自的標題與內文", J(got) === J(want), got.filter((x, i) => x !== want[i]));
  const OCC = { still_booked: "occupied" }, oc = [show(OCC), show(OCC, HT), show({ ...OCC, error: "close-all: x" }), show({ ...OCC, exchange: "paper" }), show({ ...OCC, silent: true })].map((x) => x.join()), OB = "平倉沒成功，部位還在 · BTCUSDT|你掛的平倉單佔住了張數。到 OKX app 撤掉，";
  ok("…用戶自己掛的平倉單佔住張數", J(oc) === J([OB + "Blave 下一輪就會平。", OB + "但 Blave 不會接著平。", OB + "但 Blave 不會接著平。", "", ""]), oc);
  { const s = [show({ still_booked: "settling", exchange: "kucoin", error: "close-all: x" }, HT), show({ still_booked: "settling", exchange: "kucoin", error: "close-all: x" }, HT, "en")].map((x) => x.join());
    ok("…交易所一直在結算", J(s) === J(["平倉沒成功，部位還在 · BTCUSDT|KuCoin 正在結算，暫時不收單。過幾分鐘再平一次。", "Close didn’t go through, position still open · BTCUSDT|KuCoin is settling and isn’t taking orders. Close it again in a few minutes."]), s); }
  { const K = { exchange: "kucoin" }, R = { ...K, still_booked: "region", error: "close-all: x" }, L = { ...K, leg: "reduce", wont_clear: "region", closes: "all" }, E = { ...K, leg: "entry", entries_held: "region", exec_style: "twap", exec_filled: false }, W = "KuCoin 因地區限制不收單。", GO = "請自己到 KuCoin app 平倉，只平掉 Blave 那一份。", TILL = "Blave 每輪會再試，你平掉後就不會再送。", HB = "平倉沒成功，部位還在 · BTCUSDT|" + W;
    const s = [show(R, HT), show(L), show(L, HT), show({ ...L, closes: "part" }), show(E), show(E, HT), show({ ...E, reminder: true }), show(E, {}, "zh", { ...lab("zh"), xw_region: "" }), show(L, {}, "en"), show(E, {}, "en"), show({ ...R, whole: true }, HT), show({ ...R, whole: true }, HT, "en"), show({ ...R, whole: "x" }, HT), show({ ...L, closes: undefined })].map((x) => x.join());
    ok("…因地區限制不收單:平倉叫他自己到那邊平,只平 Blave 那一份;新倉講整家先不送、不寫標的", J(s.slice(0, 7)) === J([HB + GO, HB + GO + TILL, HB + GO, "減碼沒成功，部位還在 · BTCUSDT|" + W + "Blave 每輪會再試。", "新倉先不送|" + W + "Blave 會隔一陣子再試，收單就恢復。", "新倉先不送|" + W, ""]) && s[7].startsWith("下單失敗 · ")
      && J(s.slice(8)) === J(["Close didn’t go through, position still open · BTCUSDT|KuCoin isn’t taking orders because of a region restriction. Close it yourself in the KuCoin app, Blave’s part only. Blave retries every round and stops once you’ve closed it.", "New entries are on hold|KuCoin isn’t taking orders because of a region restriction. Blave tries again from time to time and resumes once orders go through.",
        HB + "請自己到 KuCoin app 平倉。", "Close didn’t go through, position still open · BTCUSDT|KuCoin isn’t taking orders because of a region restriction. Close it yourself in the KuCoin app.", HB + GO, HB + "Blave 每輪會再試。"]), s);
    const err = (exchange) => trOrderErrText("BTCUSDT", "[order_reject:region_blocked] x", { exchange }); LANG = "zh"; const zh = [err("kucoin"), err("kucoin__a2")]; LANG = "en"; const en = err("kucoin"); LANG = "zh";
    ok("…拒單那一句寫得出是哪一家", J(zh) === J(Array(2).fill("BTCUSDT 沒有下單：KuCoin 因地區限制不收單。")) && en === "BTCUSDT not placed: KuCoin isn’t taking orders because of a region restriction.", [zh, en]); }
  { const by = ["coinw", "kucoin", "kucoin__a2"].map((exchange) => show({ ...OCC, exchange }).join()), want = ["CoinW", "KuCoin", "KuCoin"].map((v) => OB.replace("OKX", v) + "Blave 下一輪就會平。"); ok("…寫的是那一列的交易所", J(by) === J(want), by); }
  { const wc = (k, o, r, l) => show({ ...WC(k), ...o }, r, l).join("\n"), HD = "平倉沒成功，部位還在 · BTCUSDT|", MD = WHY.mode + OUT + DO.mode;   // 帳戶模式要部位平掉才換得了:怎麼處理放最後
    const want = { key: HD + WHY.key + DO.key + AGAIN + OUT, symbol: HD + WHY.symbol + AGAIN + OUT + "那裡也不能平，就等交易所恢復或結算。", reduce: HD + WHY.reduce + DO.reduce + AGAIN + OUT, mode: HD + MD, custom: HD + WHY.custom + DO.custom + OUT };
    ok("平倉送不出去:五種原因的通知", KS.every((k) => wc(k) === want[k]), KS.map((k) => wc(k)).filter((x, i) => x !== want[KS[i]]));
    ok("…停著不說會再試,自訂程式只叫他請 agent 修", KS.every((k) => wc(k, {}, HT) === (k === "custom" ? want[k].replace(DO.custom, "請 agent 修。") : want[k].replace(AGAIN, ""))), KS.map((k) => wc(k, {}, HT)));
    const pt = KS.map((k) => wc(k, { closes: "part" })), un = KS.map((k) => wc(k, { closes: undefined }));
    ok("…只減一部分、不知道是不是整筆:不叫他去平掉整份", pt.every((x, i) => x.startsWith("減碼沒成功，部位還在 · BTCUSDT|" + WHY[KS[i]])) && un.every((x) => x.startsWith(HD)) && !pt.concat(un).some((x) => /急著出場|那裡也不能平/.test(x)), pt);
    const sp = wc("symbol", { symbol: "ETHUSDT@spot" }), tw = show({ ...WC("symbol"), symbol: "TXF", exchange: "fubon" }, {}, "zh", { ...lab("zh"), brokerFubon: STR.zh["tr.ov.brokerFubon"] }).join(), bg = wc("mode", { exchange: "bitget" });
    ok("…現貨、台灣期貨商、Bitget 帳戶模式", sp === "平倉沒成功，部位還在 · ETHUSDT|" + WHY.symbol + AGAIN + SPOT && tw.endsWith("|" + WHY.symbol + AGAIN + "要平倉，到富邦 app 看過委託再平。那裡也不能平，就等交易所恢復或結算。") && bg === HD + STR.zh["xw.wcMode"].replace("{venue}", "Bitget") + OUT.replace("OKX", "Bitget") + STR.zh["xw.wcBitgetDo"], [sp, tw, bg]);
    ok("…有成交過、讀不到部位、進場、認不得的值各照自己的", wc("key", FIL) === "限價追價沒做完 · BTCUSDT|已經有成交，還差的下一輪會照訊號再送。" + WHY.key + DO.key && wc("key", { unseen: true }) === show({ unseen: true, leg: "reduce" }).join() && !wc("key", { unseen: true }).includes("金鑰") && wc("x").startsWith("下單失敗 · ") && wc("key", { leg: "entry" }).startsWith("下單失敗 · "), [wc("key", FIL), wc("key", { unseen: true })]);
    ok("…還沒到通知點、24 小時提醒、模擬帳戶不叫;畫面還沒交這幾句照舊那則", [{ silent: true }, { reminder: true }, { exchange: "paper" }].every((x) => !show({ ...WC("key"), ...x }).length) && show(WC("key"), {}, "zh", { ...lab("zh"), xw_wcKey: "" })[0].startsWith("下單失敗 · "));
    const two = { trade_accounts: [{ id: "okx", venue: "okx", name: "主力" }, { id: "okx__a2", venue: "okx", name: "波段" }] }, many = (list) => show({}, { ...two, order_errors: list.map((o, i) => ({ ts: at(20 - i), symbol: "BTCUSDT", exchange: "okx", error: "x", since: at(30), count: 1, ...WC("key"), ...o })) });
    const each = many([{}, { symbol: "ETHUSDT" }, { account: "okx__a2" }, { wont_clear: "symbol" }, { closes: "all" }]), pa = many([{ closes: "part" }, {}]), six = many([..."ABCDEF"].map((c, i) => ({ symbol: c + "USDT", wont_clear: KS[i % 4] })));
    ok("…每個標的、帳戶、原因各跳一則,先減碼、再全平也各一則,同一件一分鐘內只叫一次;超過 5 個標的併成一則", each.length === 4 && pa.length === 2 && six.length === 5 && /2 more symbols/.test(six[4]), [each, six]);
    const en = [wc("symbol", {}, {}, "en"), wc("reduce", { closes: "part" }, {}, "en"), wc("mode", { exchange: "bitget" }, {}, "en")];
    ok("…英文", J(en) === J(["Close didn’t go through, position still open · BTCUSDT|The exchange says this symbol can’t be traded right now. Blave retries every round. To exit now, close only Blave’s part in the OKX app. If it won’t close there either, wait for trading to resume or for the exchange to settle it.",
      "Reduce didn’t go through, position still open · BTCUSDT|The exchange says there isn’t enough left to close. You may have closed part of it, or have your own closing order open. Cancel that order in the OKX app. Blave retries every round.",
      "Close didn’t go through, position still open · BTCUSDT|" + STR.en["xw.wcMode"].replace("{venue}", "Bitget") + " To exit now, close only Blave’s part in the Bitget app. " + STR.en["xw.wcBitgetDo"]]), en); }
  // 機器只在事件寫不成時才改寫這一列(lib/execute._tell_failed),同一次不會兩種都有
  const two = [show({ ...LOST }, HT), show({ type: "execution_interrupted", payload: { keys: "BTCUSDT(twap)" } })];
  ok("TWAP 自己當掉:事件與機器改寫的那列是同一則", two.every((x) => J(x) === J([CUT])), two);
  const accts = { trade_accounts: [{ id: "okx", name: "主力" }, { id: "okx__a2", name: "波段" }] }, ac = [show({ ...LOST, account: "okx__a2" }, accts), show({ type: "execution_interrupted", payload: { keys: "BTCUSDT(twap)", account: "okx__a2" } }, accts)];
  ok("…只停一個帳戶的用帳戶版,兩種來源一樣", ac[0].length === 1 && J(ac[0]) === J(ac[1]) && !/TWAP/.test(ac[0][0]) && /波段/.test(ac[0][0]), ac);
  ok("還沒到通知點(silent)、24 小時提醒、模擬帳戶照舊不叫;沒帶欄位、認不得的值照舊是下單失敗", [REF, LOST, FIL].every((c) => [{ silent: true }, { reminder: true }, { exchange: "paper" }].every((x) => !show({ ...c, ...x }).length)) && [{}, { still_booked: "part" }, { exec_style: "x", exec_filled: true }].every((x) => show(x)[0].startsWith("下單失敗 · BTCUSDT|")));
  ok("畫面還沒交字:照舊那則,不出空白", show(REF, {}, "zh", { ...lab("zh"), xw_booked: "" })[0].startsWith("下單失敗 · "));
  ok("英文", show(REF, {}, "en")[0] === "Close didn’t go through, position still open · BTCUSDT|The exchange said the size is too small. Blave retries every round. To exit now, close only Blave’s part in the OKX app.", show(REF, {}, "en")); }
console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
