// 現貨少賣(designer spot-sold-less-unbind-copy-2026-12-28,兩題甲):
// ① 平倉並解除停在少賣時的框:只看機器的 only_sold_less,那列不寫「已平」、只有〔解除連接〕;還有別的錯照原本的框
// ② 事件列:unread(平倉那次讀不到錢包)換標題與句子。跑 trade.js 本尊(假 DOM),字取 strings.js
// Run: node tests/check_shell_spot_sold_less.js
const fs = require("fs"), path = require("path"), { world, src, T0 } = require("./_macct_world.js");
const STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
let red = 0; const J = JSON.stringify;
const eq = (name, got, want) => { const good = J(got) === J(want); if (!good) red++; console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : "\n  " + J(got) + "\n  " + J(want))); };
const DONE = T0 / 1000 - 600, HOLD = { venues: ["okx"], request_id: "u1", held: true, why: "error", at: DONE - 25 }, row = (key, less, unread, o) => ({ key, venue: "okx", side: "long", qty: 9, less, ...(unread === undefined ? {} : { unread }), ...o });
const LESS = "錢包裡的 ETH 變少過，Blave 少賣了 2 ETH。剩下的 Blave 不會賣，要賣就自己賣。", UNREAD = "Blave 的 2 ETH 沒有賣：先前讀不到錢包，分不出還在不在。要賣就自己到交易所賣。";
const STATE = "下單維持暫停，沒平的部位還在帳上。", REJOIN = "接回同一帳戶時算手動部位，策略可能重複開倉。";

function setup(lf, o = {}) {
  const w = world({ report: { trade_accounts: null, can_close_unbind: true, unbind_clears_book: true, halt: { halted: true, at: DONE - 30 }, config: { amounts: { a: 5 }, exchanges: { a: "okx" } }, venues: { okx: { credentials: true, pair: true, order: true, account: true } }, unbind_after_close: { ...HOLD, ...o.hold }, ...o.report,
    last_flatten: { request_id: "u1", started_at: DONE - 20, done_at: DONE, ok: false, closed: [], unclosed: [], unconfirmed: [], msg: "MACHINE SENTENCE", reply: null, ...lf } } }), lang = o.lang || "zh";
  w.S.__t = (k, v) => { if (!(k in STR[lang])) throw new Error("沒有這個 key: " + k); return STR[lang][k].replace(/\{(\w+)\}/g, (m, n) => (v && n in v ? v[n] : m)); };
  w.run(`LANG = ${J(lang)}; t = __S.__t;`);
  return w;
}
function box(lf, o = {}) {
  const w = setup(lf, o);
  w.S.ub = { id: "okx", rid: "u1", rows: o.rows || [], at: null, state: "run", sentAt: T0, ackAt: T0, lf: null, m: null, box: true, multi: false };
  w.run("trUbTick")();
  const b = w.boxes[w.boxes.length - 1], text = (x) => (typeof x === "string" ? x : x.textContent);
  return { w, b, title: b.title, ok: b.ok, alt: b.alt ? b.alt.label : null, lines: b.lines.map(text),
    rows: b.lead ? b.lead.querySelectorAll(".cf-row").map((r) => [r.kids[0].textContent, r.kids[1].textContent, r.kids[2] ? r.kids[2].textContent : "", r.cls.has("done"), !!r.kids[2] && r.kids[2].cls.has("bad")]) : [] };
}
const see = (x) => [x.title, x.rows, x.lines, x.ok, x.alt];

(async () => {
  const only = { only_sold_less: true, closed: ["ETHUSDT@spot"], left: [row("ETHUSDT@spot", 2, false)] };
  const plain = box(only);
  eq("只有少賣:自己的標題與那一句,列尾「沒有全賣」不是「已平」、一般色、不寫 0,只有〔解除連接〕;不印機器的 msg", see(plain), ["現貨沒有全賣，還沒解除連接", [["ETHUSDT", "", "沒有全賣", false, false]], [LESS], "解除連接", null]);
  plain.b.onOk(); await plain.w.tick();
  eq("…按下去只送解除,不再平一次", plain.w.cmds(), ["credentials_remove"]);
  eq("先前讀不到錢包:「沒有賣」那一組,不說變少過", see(box({ ...only, left: [row("ETHUSDT@spot", 2, true)] })), ["現貨沒有賣掉，還沒解除連接", [["ETHUSDT", "", "沒有賣", false, false]], [UNREAD], "解除連接", null]);
  eq("英文兩組", [see(box(only, { lang: "en" })), see(box({ ...only, left: [row("ETHUSDT@spot", 2, true)] }, { lang: "en" }))],
    [["Spot not fully sold. Still connected.", [["ETHUSDT", "", "Not fully sold", false, false]], ["Your wallet’s ETH had dropped, so Blave sold 2 ETH less. It won’t sell the rest. Sell it yourself if you want to."], "Disconnect", null],
      ["Spot not sold. Still connected.", [["ETHUSDT", "", "Not sold", false, false]], ["Blave’s 2 ETH wasn’t sold. It couldn’t read your wallet earlier, so it can’t tell if the coins are still there. To sell them, use the exchange."], "Disconnect", null]]);
  // 同一個幣的合約平掉了:兩列各寫各的;合約也會寫 left,不算少賣的現貨
  const swap = { sym: "ETHUSDT", v: 500, lots: false };
  const both = box({ ...only, closed: ["ETHUSDT", "ETHUSDT@spot"], left: [row("ETHUSDT@spot", 2, false), row("BTCUSDT", 0.1)] }, { rows: [swap] });
  eq("同一個幣的合約照寫「已平」,現貨那列另外寫;left 裡的合約不算", [both.rows.map((r) => [r[2], r[3]]), both.lines], [[["沒有全賣", false], ["已平", true]], [LESS]]);
  { const tags = (left, rows, lang) => box({ ...only, left }, { rows, lang }).b.lead.querySelectorAll(".cf-row").map((r) => [r.kids[0].textContent, r.kids[0].kids.filter((k) => k.cls && k.cls.has("mkt-tag")).map((k) => k.textContent).join()]);
    const eth = row("ETHUSDT@spot", 2, false), sol = row("SOLUSDT@spot", 30, false), s6 = ["AUSDT", "BUSDT", "CUSDT", "DUSDT", "FUSDT", "ETHUSDT"].map((sym) => ({ sym, v: 500, lots: false }));
    eq("同一個標的合約與現貨都在:只有現貨那列掛「現貨」小標,別的現貨不掛", tags([eth, sol], [swap]), [["ETHUSDT現貨", "現貨"], ["SOLUSDT", ""], ["ETHUSDT多", ""]]);
    eq("…英文;只有現貨不掛;合約那列收起來了照掛", [tags([eth], [swap], "en")[0][1], tags([eth], [])[0][1], tags([eth], s6)[0][1], tags([eth], s6).length], ["Spot", "", "現貨", 5]); }
  const three = [row("ETHUSDT@spot", 2, false), row("SOLUSDT@spot", 30, false), row("XRPUSDC@spot", 0.5, false)];
  eq("兩個幣以上併成一句,中文頓號、英文逗號加 and", [box({ ...only, left: three.slice(0, 2) }).lines, box({ ...only, left: three.slice(0, 2) }, { lang: "en" }).lines[0].slice(0, 72), box({ ...only, left: three }, { lang: "en" }).lines[0].slice(0, 90)],
    [["錢包裡的 ETH、SOL 變少過，Blave 少賣了 2 ETH、30 SOL。剩下的 Blave 不會賣，要賣就自己賣。"], "Your wallet’s ETH and SOL had dropped, so Blave sold 2 ETH and 30 SOL le", "Your wallet’s ETH, SOL, and XRP had dropped, so Blave sold 2 ETH, 30 SOL, and 0.5 XRP less"]);
  const mix = box({ ...only, left: [row("SOLUSDT@spot", 30, false), row("ETHUSDT@spot", 2, true)] });
  eq("兩種原因都有:各寫一句、各列各的,標題用「沒有全賣」", [mix.title, mix.rows.map((r) => r[2]), mix.lines], ["現貨沒有全賣，還沒解除連接", ["沒有全賣", "沒有賣"], [LESS.replace(/ETH/g, "SOL").replace("2 SOL", "30 SOL"), UNREAD]]);
  // 還有別的錯:原本的框與兩顆鈕;只多那一句,那列不寫「已平」
  const old = (title) => [title, "自己處理並解除", "重新平倉並解除"], brief = (x) => [x.title, x.ok, x.alt];
  const unnamed = box({ ...only, only_sold_less: undefined });
  eq("別的錯點不出標的(unclosed 是空的)、機器沒說只有少賣:原本的框", [brief(unnamed), unnamed.rows, unnamed.lines], [old("平倉沒有完成，還沒解除連接"), [["ETHUSDT", "", "沒有全賣", false, false]], [LESS, STATE, REJOIN]]);
  const other = box({ ...only, only_sold_less: undefined, unclosed: [{ key: "BTCUSDT", venue: "okx", why: "no_fill" }], left: [row("ETHUSDT@spot", 2, true)] }, { rows: [{ sym: "BTCUSDT", v: 500, lots: false }] });
  eq("別的標的沒平掉:標題只數它,少賣那列「沒有賣」、多那一句", [brief(other), other.rows.map((r) => [r[0].slice(0, 7), r[2], r[4]]), other.lines], [old("有 1 個部位沒平掉，還沒解除連接"), [["ETHUSDT", "沒有賣", false], ["BTCUSDT", "沒成交", true]], [UNREAD, STATE, REJOIN]]);
  eq("停住的原因是別次平倉的(unconfirmed、unclosed、resumed):不當只有少賣", ["unconfirmed", "unclosed", "resumed", undefined].map((why) => brief(box(only, { hold: { why } }))), Array(4).fill(old("平倉沒有完成，還沒解除連接")));
  eq("…有要自己平的帳戶、有沒平或未確認的單,也不算(同網頁 pfUbOnlyLess)", [box(only, { hold: { manual: ["capital"] } }), box({ ...only, unclosed: [{ key: "*", why: "unread" }] }), box({ ...only, unconfirmed: ["BTCUSDT"] })].map((x) => x.alt), Array(3).fill("重新平倉並解除"));
  { const x = box(only), u = (o) => x.w.run("trUbOnlyLess")({ ...x.w.S.ub, ...o }); eq("…別次平倉的結果、機器的等待紀錄不見了:不算", [!!u({}), u({ lf: { ...x.w.S.ub.lf, request_id: "u0" } }), u({ m: null })], [true, null, null]); }
  eq("沒有少賣:原本的框一個字都不變,也沒有多出來的列", see(box({ closed: ["BTCUSDT"], left: [row("BTCUSDT", 0.1)] }, { rows: [{ sym: "BTCUSDT", v: 500, lots: false }] })).map((x, i) => (i === 1 ? x.map((r) => [r[2], r[3]]) : x)),
    ["平倉沒有完成，還沒解除連接", [["已平", true]], [STATE, REJOIN], "自己處理並解除", "重新平倉並解除"]);
  // 停住之後按過啟動下單:可能又開了部位,機器停住的紀錄與那次的結果都還在
  { const iso = (s) => new Date(s * 1000).toISOString().replace("Z", ""), H = (at, o) => ({ halt: { halted: true, at, ...o } }), R = (at, gated) => ({ halt: { halted: false }, reconciler: { alive: false, stopped: { reason: "machine_restart", at, gated } } });
    const cases = [["那次的暫停還在(機器寫的是沒有時區的 UTC)", H(iso(DONE - 30)), true], ["啟動過", { halt: { halted: false } }, false], ["啟動過又暫停", H(DONE + 60), false], ["暫停沒有時間", H(null), false], ["讀不到暫停", { halt: null }, false],
      ["重開機停住,平倉前就停著", R(DONE - 100, true), true], ["啟動過,之後重開機停住", R(DONE + 60, true), false], ["重開機停住,但可能還在下單", R(DONE - 100, false), false], ["重開機停住,沒有時間", R(null, true), false]];
    eq("…" + cases.map((c) => c[0]).join("、"), cases.map(([, report]) => box(only, { report }).alt === null), cases.map((c) => c[2]));
    eq("…啟動過的框是原本那個、那一句照放", see(box(only, { report: { halt: { halted: false } } })).slice(2), [[LESS, "下單沒有暫停，沒平的部位還在帳上。", REJOIN], "自己處理並解除", "重新平倉並解除"]);
    eq("…平倉結果沒有做完的時間:原本的框", box({ ...only, done_at: null }).alt, "重新平倉並解除");
    const x = box(only); x.w.report.halt = { halted: false }; x.b.onOk(); await x.w.tick(); const y = x.w.boxes.pop();
    eq("…框開著的時候在別處啟動了:按下去不解除,換回原本的框;連點的第二下不算(confirmBox 的 armMs、dblGuard,兩顆鈕見 check_shell_boot_start ③)", [x.w.cmds(), y.title, !!y.alt, y.armMs, y.dblGuard], [[], "平倉沒有完成，還沒解除連接", true, 600, true]);
    { const z = box(only, { report: { halt: { halted: false } } }).b; eq("…直接開的原本那個框不用等", [z.armMs, z.dblGuard], [0, false]); }
    eq("比這次按下還早開始的結果是舊的:不拿來畫列與說明", see(box({ ...only, started_at: DONE - 40 })), ["平倉沒有完成，還沒解除連接", [], [STATE, REJOIN], "自己處理並解除", "重新平倉並解除"]); }
  // 重開 app:記憶體沒有那一筆,從回報接回來
  { const w = setup(only); w.run("trUbTick")(); w.run("trUbShow")(w.S); const b = w.boxes.pop();
    eq("重開 app 後從頁面點開:同一個框", [b.title, b.lines, b.alt || null], ["現貨沒有全賣，還沒解除連接", [LESS], null]); }
  { const at = src.indexOf("\nfunction trPaintSet("), paint = "(" + src.slice(at, src.indexOf("\n}\n", at) + 2) + ")";
    const held = [only, { ...only, only_sold_less: undefined }].map((lf) => { const { w, b } = box(lf); b.onCancel(); w.run(paint)(); return w.ids["tr-ub-held"] && w.ids["tr-ub-held"].textContent; });
    eq("關了框之後,設定分頁那一句跟框同一個標題", held, ["現貨沒有全賣，還沒解除連接", "平倉沒有完成，還沒解除連接"]); }
  // 多帳戶:等待紀錄與結果只在那個帳戶的列上,最上層沒有
  { const mk = (held, lf, halt = { halted: true, at: DONE - 30 }) => { const w = world({ a2: { unbind_after_close: { venues: ["okx__a2"], request_id: "u2", held, at: DONE - 25, ...(held ? { why: "error" } : {}) }, last_flatten: lf, halt } });
      w.S.__t = (k) => STR.zh[k]; w.S.ub = { id: "okx__a2", rid: "u2", rows: [], at: null, state: "run", sentAt: T0 - 120000, ackAt: T0 - 120000, lf: null, m: null, box: true, multi: true }; w.run("trUbTick")(); return w; };
    const wait = mk(false, null), res = { request_id: "u2", started_at: DONE - 20, done_at: DONE, ...only, unclosed: [], unconfirmed: [], left: [{ ...row("ETHUSDT@spot", 2, false), venue: "okx__a2" }] }, w = mk(true, res), b = w.boxes.pop();
    eq("多帳戶:還在平的不寫平倉失敗;停在少賣時同一個框,送的是那個帳戶", [wait.S.ub.state, w.S.ub.state, b.title, b.alt || null], ["run", "fail", "tr.ub.lessTitle", null]);
    b.onOk(); await w.tick(); eq("…只解除那個帳戶", w.cmds(), ["credentials_remove:okx__a2"]);
    eq("…那個帳戶啟動過:原本的框", mk(true, res, { halted: false }).boxes.pop().alt.label, "tr.ub.retryGo"); }
  // ② 事件列
  const say = (o, lang) => { const w = setup({}, { lang }), e = { ts: new Date(T0 - 60000).toISOString().replace("Z", ""), symbol: "ETHUSDT@spot", exchange: "okx", kind: "ledger_short", side: "long", qty: 2, unit: "base", mixed: false, paused: true, coin: "ETH", error: "機器那句", ...o };
    w.report.order_errors = [e]; w.S.ov = { ...(w.S.ov || {}), days: 30, ui: [], uiErr: false }; return w.run("(r) => trOvEvents(r)")(w.report).textContent; };
  const has = (s, ...x) => x.map((y) => s.includes(y));
  eq("事件列:先前讀不到錢包 → 「現貨沒有賣掉」與那一句;沒帶 unread(舊機器)照舊", [has(say({ unread: true }), "現貨沒有賣掉", UNREAD, "變少過"), has(say({}), "現貨沒有全賣", LESS, "沒有賣掉"), has(say({ unread: true }, "en"), "Spot not sold", "Blave’s 2 ETH wasn’t sold.")],
    [[true, true, false], [true, true, false], [true, true]]);
  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
