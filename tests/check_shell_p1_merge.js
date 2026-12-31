/* 電腦版系統通知的則數(main.js P1_MERGE、P1_FEW;Wei 12-27)。
 * 一、一輪裡同一種系統通知太多就併成一則(main.js P1_MERGE、p1Merge;Wei 12-27):同一個標題(含帳戶名,不含標的)超過 5 個標的或策略,前 4 個照跳、其餘一則。
 *    級別不同的分開數;標題自己帶標的的(CoinW 先不下單、恢復下單)也併。一則跳壞了其他的照跳,跳成了才記成講過。
 * 二、少講的兩種:電腦睡醒一週一則;好幾支策略沒有新 K 棒,收齊一分鐘、一則寫在一起。
 * 跑真的 p1Sync,字取畫面交給主行程的那一份;算的是真的 show() 出來的。跑法:node tests/check_shell_p1_merge.js */
const fs = require("fs"), path = require("path"), read = (...p) => fs.readFileSync(path.join(__dirname, "..", ...p), "utf8");
const main = read("shell", "main.js"), trade = read("shell", "renderer", "trade.js"), pre = read("shell", "preload.js"), TT = require("../shell/traytext.js"), J = JSON.stringify;
const STR = new Function(read("shell", "renderer", "strings.js") + "; return STRINGS;")();
let red = 0; const t = (m, ok, why) => { console.log((ok ? "PASS  " : "FAIL  ") + m); if (!ok) { red++; if (why !== undefined) console.log("      " + J(why)); } };
const NOW = 1_800_000_000, FB = new Function("return {" + main.slice(main.indexOf("  ev_order_error:"), main.indexOf("\n  pauseLocal:")) + "\n}")();
const LAB = (lang) => { const L = { ...FB, notifPrefixLocal: STR[lang]["tm.notifPrefixLocal"], withStrat: STR[lang]["tm.evWithStrat"], stratOne: STR[lang]["tr.ov.evStratOne"], stratTwo: STR[lang]["tr.ov.evStratTwo"], stratMany: STR[lang]["tr.ov.evStratMany"], side_long: STR[lang]["tm.sideLong"] };
  for (const m of trade.matchAll(/\b((?:ev_|more_|stop_)\w+): t\("([^"]+)"(?:, (?:PN|\{ \.\.\.PN, n: "\{count\}" \}))?\)/g)) L[m[1]] = STR[lang][m[2]].replace("{n}", m[0].includes("count") ? "{count}" : "{n}"); return L; };
// 一台外殼:see(事件, 拒單列, 秒) 回這一輪真的跳出來的;restart = 重開 app(紀錄檔留著)
const shell = (lang = "zh", accts) => { let out = [], now = NOW, evs = [], rows = [], on = true; const clicks = [], fail = { make: null, show: null, rem: false, seen: [], reminded: [] }, bar = {}, disk = { v: J({ id: 0, halt: 0, err: NOW - 600, unx: [], rem: {} }) };   // bar = 機器端 state/bar_wait/ 裡的檔,一支策略一個(字串或物件)
  const N = Object.assign(function (x) { const h = {}; if (fail.make && fail.make.test(x.title)) throw new Error("make"); return { on(k, f) { h[k] = f; }, show() { fail.seen.push(JSON.parse(disk.v).id); if (fail.show && fail.show.test(x.title)) throw new Error("show"); out.push({ ...x, click: h.click }); } }; }, { isSupported: () => on });
  class T extends Date { static now() { return now * 1000; } }
  const make = () => new Function("Notification", "tmLabels", "uiLang", "TT", "Date", "rep", "disk", "require", "clicks", "remNotify", "bar", `
    const _tradeHost = { status: () => ({ alive: true, report: rep() }) }, app = { getPath: () => "/x" }, BrowserWindow = {}, WS = "/ws", path = { join: (...a) => a.join("/"), basename: (x) => x.split("/").pop() }, fs = { existsSync: (f) => /^\\/ws\\/state\\/bar_wait\\//.test(f) && f.split("/").pop() in bar, readFileSync: (f) => { const b = /^\\/ws\\/state\\/bar_wait\\/(.+)\\.json$/.exec(f); if (!b) return disk.v; if (!(b[1] in bar)) throw Object.assign(new Error("no"), { code: "ENOENT" }); return typeof bar[b[1]] === "string" ? bar[b[1]] : JSON.stringify(bar[b[1]]); }, writeFileSync: (_f, s) => { disk.v = s; } };
    const venueName = TT.venueLabel, tradePaperOnly = () => false, tradeHasHl = () => false, showMain = () => { clicks.push("main"); }, draftMainWin = () => ({ webContents: { send: (c) => clicks.push(c) } }), p1StratLabel = null, console = { error() {} };
    const remLabelsIn = () => false;
    ${main.slice(main.indexOf("const P1_TYPES"), main.indexOf("\n/* 重複提醒那三則的字"))}
    ${/const remVenue = [\s\S]*?;\n/.exec(main)[0]}
    return { sync: p1Sync, badge: () => p1Badge, alive: () => p1Alive.size, take: noticeClickTake };`)(N, LAB(lang), lang, TT, T, () => ({ halt: { halted: false }, events: evs, order_errors: rows, ...(accts ? { trade_accounts: accts } : {}) }), disk, (m) => require(m === "./daemon" ? "../shell/daemon.js" : m), clicks, (e) => { if (fail.rem) throw new Error("rem"); fail.reminded.push(e.type); }, bar);
  let app = make(); return { see: (e, r = [], dt = 0) => { evs = e; rows = r; now += dt; out = []; app.sync(); return out; }, restart: () => { app = make(); }, clock: () => now, back: (s) => { now -= s; }, support: (v) => { on = v; }, app: () => app, clicks, fail, disk, bar }; };
let id = 0; const ev = (type, payload) => ({ id: ++id, ts: NOW - 2, type, payload });
const miss = (n, o) => Array.from({ length: n }, (_, i) => ev("protect_not_resized", { venue: "okx", symbol: "S" + i + "USDT", side: "long", reason: "missing", price: "1", qty: "1 S", ...o }));
const stk = (n, o) => Array.from({ length: n }, (_, i) => ev("execution_stuck", { strategy: "st_" + i, ...o }));   // 一支策略一則、不帶標的的那種
const ti = (l) => l.map((x) => x.title.replace(/^[^：:]*[：:] ?/, "")), H = "部位目前沒有停損", MS = (n) => H + " · 還有 " + n + " 個標的";

{ const five = shell().see(miss(5)), six = shell().see(miss(6)), w = shell(), many = w.see(miss(20));
  t("5 個不併:每個標的各一則", J(ti(five)) === J([0, 1, 2, 3, 4].map((i) => H + " · S" + i + "USDT")), ti(five));
  t("6 個併:前 4 個照跳,最後一則寫還有 2 個;20 個寫還有 16 個", J(ti(six)) === J([0, 1, 2, 3].map((i) => H + " · S" + i + "USDT").concat(MS(2))) && many.length === 5 && ti(many)[4] === MS(16) && many[4].body === "到自動下單看是哪些標的。", [ti(six), many[4]]);
  t("…開頭照舊講是這台電腦;Dock 數字照 20 個算,沒跳的不留著", many[4].title === "這台電腦：" + MS(16) && w.app().badge() === 20 && w.app().alive() === 5, [many[4].title, w.app().badge(), w.app().alive()]);
  const en = shell("en").see(miss(20)), eg = shell("en").see(stk(7));
  t("…英文", /: .* · 16 more symbols$/.test(en[4].title) && en[4].body === "See which ones in Auto Trading." && / · 3 more strategies$/.test(eg[4].title) && eg[4].body === "See which ones in Auto Trading.", [en[4], eg[4]]); }
{ const s = ti(shell().see(stk(7))), h = s[0];
  t("一支策略一則的那種寫幾支策略", s.length === 5 && s[4] === h + " · 還有 3 支策略" && shell().see(stk(7))[4].body === "到自動下單看是哪些策略。", s);
  const mix = [], a = miss(6), b = stk(6); for (let i = 0; i < 6; i++) mix.push(a[i], b[i]); const m = ti(shell().see(mix));
  t("兩種混在一起:各自數、各自併", m.length === 10 && m[8] === MS(2) && m[9] === h + " · 還有 2 支策略", m);
  t("…各 5 個、合起來 10 個都不併", shell().see([...miss(5), ...stk(5)]).length === 10);
  const back = (n, o) => miss(n, { reason: "restored", ...o }), kinds = ti(shell().see([...miss(3), ...back(3)])), each = ti(shell().see([...miss(6), ...back(7)]));
  t("同一型、標題不同的各算各的:沒有停損 3 個加已補掛上 3 個不併;6 個與 7 個各併各的", kinds.length === 6 && each.length === 10 && each[8] === MS(2) && each[9] === "停損停利已補掛上 · 還有 3 個標的", [kinds, each]);
  const two = shell().see([...miss(5), ...miss(1, { symbol: "S0USDT", side: "short" })]); t("同一個標的多空兩則算一個標的:5 個標的 6 則不併", two.length === 6, ti(two)); }
{ const AC = [{ id: "okx", name: "主力" }, { id: "okx__a2", name: "波段" }], A = { account: "okx" }, B = { account: "okx__a2" }, s = ti(shell("zh", AC).see([...miss(4, A), ...miss(4, B)])), m = ti(shell("zh", AC).see([...miss(6, A), ...miss(3, B)]));
  t("標題含帳戶名的各算各的:兩個帳戶各 4 個不併;一個 6 個、一個 3 個只併前一個", s.length === 8 && m.length === 8 && m[7] === H + " · 主力 · 還有 2 個標的" && m.filter((x) => x.includes("波段")).length === 3, [s, m]); }
{ const w = shell(), e = miss(8), a = w.see(e), b = w.see(e, [], 5), c = w.see(e, [], 70); w.restart(); const d = w.see(e, [], 5);
  t("併掉的也算講過:下一輪、過了一分鐘、重開 app 都不再跳", a.length === 5 && !b.length && !c.length && !d.length, [a, b, c, d].map((x) => x.length));
  t("…之後新的一個照跳,不接著算", ti(w.see([...e, ...miss(1, { symbol: "NEWUSDT" })], [], 60)).join() === H + " · NEWUSDT"); }
{ const iso = new Date((NOW - 3) * 1000).toISOString().replace("Z", ""), R = (kind, i, o) => ({ ts: iso, kind, symbol: "TXF" + i, exchange: "sinopac", error: "x", park_id: "p" + i, lots: 2, side: "long", ...o });
  for (const k of ["close_seen_filled", "close_quota_out"]) { const l = shell().see([], Array.from({ length: 8 }, (_, i) => R(k, i))); t(k + ":每一筆都要叫,8 筆就 8 則", l.length === 8 && !ti(l).some((x) => /還有/.test(x)), ti(l)); }
  const l = shell().see([], Array.from({ length: 8 }, (_, i) => ({ ts: iso, symbol: "C" + i + "USDT", exchange: "okx", error: "[order_reject:x" + i + "] boom" + i }))); t("狀態檔那邊來的(拒單)也併", l.length === 5 && / · 還有 4 個標的$/.test(ti(l)[4]), ti(l)); }

// 級別不同的分開數:同一個標題,一般級 6 個、最高級 1 個排在最後,最高級那個照樣點名
{ const lo = (n) => miss(n, { venue: "coinw", reason: "failed", change: "up" }), hi = (n, o) => miss(n, { venue: "coinw", reason: "stops_alike", ...o }), w = shell(), a = ti(w.see([...lo(6), ...hi(1, { symbol: "ZUSDT" })])), h = a[0].replace(" · S0USDT", ""), b = ti(shell().see([...lo(6), ...hi(6)]));
  t("同標題不同級:一般級併它自己的,最高級照跳", J(a) === J([0, 1, 2, 3].map((i) => h + " · S" + i + "USDT").concat(h + " · ZUSDT", h + " · 還有 2 個標的")) && w.app().badge() === 1, [a, w.app().badge()]);
  t("…兩級都超過 5 個:各併各的", b.length === 10 && b.filter((x) => x === h + " · 還有 2 個標的").length === 2, b); }
// 標題自己帶標的的那兩種:超過 5 個標的一樣併,併的那句拿掉標的
{ const iso = (s) => new Date(s * 1000).toISOString().replace("Z", ""), U = (n, o) => Array.from({ length: n }, (_, i) => ({ kind: "stop_records_unread", symbol: "H" + i + "USDT", exchange: "coinw", side: "long", since: iso(NOW - 400), waits: "exit", ts: iso(NOW - 4), error: "x", ...o }));
  const back = (n) => [...U(n, { released: true, released_at: iso(NOW - 2), filled: false }), ...U(n, { kind: "stop_records_read", since: undefined, waits: undefined, side: undefined, ts: iso(NOW - 2) })], HT = "先不下單，出場也不會送", BT = "恢復下單", names = (l, tail) => l.every((x) => new RegExp("^H\\dUSDT " + tail + "$").test(x)) && new Set(l).size === l.length;
  const w = shell(), a = ti(w.see([], U(6))), b = ti(w.see([], back(6), 5)), v = shell(), c = ti(v.see([], U(5))), d = ti(v.see([], back(5), 5)), en = ti(shell("en").see([], U(20)));
  t("CoinW 先不下單:5 個標的各一則,6 個前 4 個照跳、其餘一則", c.length === 5 && names(c, HT) && a.length === 5 && names(a.slice(0, 4), HT) && a[4] === HT + " · 還有 2 個標的", [a, c]);
  t("…恢復下單也一樣", d.length === 5 && names(d, BT) && b.length === 5 && names(b.slice(0, 4), BT) && b[4] === BT + " · 還有 2 個標的", [b, d]);
  t("…英文句首大寫", en.length === 5 && en[4] === "On hold, exits included · 16 more symbols", en); }
// 一則跳壞了:其他的照跳,壞的那則下一輪再試,跳成了才算講過
{ const S = (i) => H + " · S" + i + "USDT", redo = (w) => JSON.parse(w.disk.v).redo;
  for (const how of ["make", "show"]) { const w = shell(), e = miss(3); w.fail[how] = /S1USDT/; const a = ti(w.see(e)); w.fail[how] = null; const b = ti(w.see(e, [], 5)), c = w.see(e, [], 5);
    t("組字或 show 丟例外(" + how + "):別的照跳,下一輪補那一則、只補一次,Dock 數字不重算", J([a, b, c]) === J([[S(0), S(2)], [S(1)], []]) && w.app().badge() === 3 && !redo(w).length, [a, b, c, w.app().badge()]); }
  const r = shell(), e = miss(2); r.fail.show = /S0USDT/; r.see(e); r.restart(); r.fail.show = null; const back = ti(r.see(e, [], 5)); t("…中間重開 app 也補得到", J(back) === J([S(0)]), back);
  const o = shell(), k = miss(2); o.see(k); t("…水位線跳完才存", J(o.fail.seen) === "[0,0]" && JSON.parse(o.disk.v).id === k[1].id, o.fail.seen);
  const z = shell(), f = miss(2); z.fail.make = /S0USDT/; const first = ti(z.see(f)), rest = []; for (let i = 0; i < 12; i++) rest.push(...z.see(f, [], 5)); const left = redo(z); z.fail.make = null; t("…一直壞的試滿 10 次就放掉,不擋別的", J(first) === J([S(1)]) && !rest.length && !left.length && !z.see(f, [], 5).length, [first, rest, left]);
  const y = shell(), h = miss(2); y.fail.show = /S0USDT/; y.see(h); y.see(h, [], 600); y.restart(); y.fail.show = null; const in15 = redo(y).length, gone = y.see(h, [], 301); t("…第一次沒跳成到現在超過 15 分鐘的放掉(從第一次算,不是上一次)", in15 === 1 && !gone.length && !redo(y).length, [in15, gone, redo(y)]);
  const y2 = shell(); y2.fail.show = /S0USDT/; y2.see(h); y2.restart(); y2.fail.show = null; t("…剛好 15 分鐘的照補", J(ti(y2.see(h, [], 900))) === J([S(0)]));
  const m = shell(), g = miss(7); m.fail.show = /還有/; const four = ti(m.see(g)); m.fail.show = null; const three = ti(m.see(g, [], 5)); t("…併成一則的那則壞了:併掉的那幾個下一輪補", J([four, three]) === J([[0, 1, 2, 3].map(S), [4, 5, 6].map(S)]), [four, three]);
  const n = shell(); n.disk.v = J({ ...JSON.parse(n.disk.v), redo: [{ e: { type: "unreach_back", payload: {} }, n: 1, rem: true, at: NOW }, { e: null, n: 1, at: NOW }, "x"] }); n.fail.rem = true; const also = ti(n.see(miss(1))), kept = redo(n); n.fail.rem = false; n.see([], [], 5);
  t("…重複提醒那幾則一樣:壞了不擋別的,下一輪再試", J(also) === J([S(0)]) && kept.length === 1 && kept[0].n === 2 && kept[0].rem === true && J(n.fail.reminded) === '["unreach_back"]' && !redo(n).length, [also, kept, n.fail.reminded]); }

// 停損那一型的標題:每種情形用自己那一句(同 api notify._pick_title),不是都寫「沒跟上部位數量」。併的時候照標題分,標題錯了會把不同的事併在一起
{ const T1 = (o) => ti(shell().see(miss(1, { venue: "coinw", stop_kind: "sl", stop_qty: "1 BTC", ...o })))[0].replace(" · S0USDT", ""), want = [[{}, H], [{ unsure: true }, "部位可能沒有停損"], [{ unsure: true, paused: true }, "部位可能沒有停損"], [{ reason: "restored" }, "停損停利已補掛上"], [{ reason: "rejected" }, "停損停利單觸發後被拒絕"], [{ reason: "locked_full" }, "部位全被鎖住，停損停利可能無效"],
    [{ reason: "stop_short" }, "部位有一部分沒有停損"], [{ reason: "stop_short", change: "unfilled", price: "50,000", qty: "1 BTC" }, "平倉沒成功，部位還在"], [{ reason: "missing", past: true }, H], [{ reason: "took_yours" }, "停損平到你自己的部位"], [{ reason: "stop_stuck" }, "停損撤不掉，要你自己撤"], [{ reason: "stops_alike", count: 2 }, "有 2 張一樣的停損"], [{ reason: "failed", change: "up", venue: "okx" }, "停損停利單沒跟上部位數量"], [{ reason: "partial", venue: "okx" }, "停損停利單沒跟上部位數量"]];
  const got = want.map(([o]) => T1(o)); t("停損的標題照情形選(" + want.length + " 種)", J(got) === J(want.map((x) => x[1])), got); }

// 策略執行失敗只叫一種:期貨三大法人天數不夠、手上有真錢部位(機器帶 short_held)
{ const HT = STR.zh["tr.ov.evHistoryShort"], HN = STR.zh["tr.ov.evHistoryShortNote"], F = (s, o) => ev("strategy_failed", { strategy: s, exit_code: null, error: "lib.data.TwHistoryShort: x", ...o }), w = shell();
  const l = w.see([F("a", { short_held: true }), F("a"), F("b", { short_held: true }), F("c", { error: "KeyError: 'x'" })]);
  t("天數不夠而手上有部位:每支一則,字是事件列那組、內文點名策略、不亮 Dock;沒帶的與別的錯誤不叫", J(ti(l)) === J([HT, HT]) && J(l.map((x) => x.body)) === J(["策略「a」：" + HN, "策略「b」：" + HN]) && w.app().badge() === 0, l);
  { const old = (told, o) => { const x = shell(); x.see([]); if (told) x.bar["a.short_told"] = 1; const e = F("a", { short_held: true, ...o }), a = x.see([e], [], 3600), b = x.see([e], [], 5); x.restart(); return [a.length, b.length, x.see([e], [], 100).length]; };
    t("…寫下後電腦就睡著、一小時後才看到:記號還在(還不夠)照跳一次;那支跑成功過(記號刪了)、沒帶 short_held 的不跳", J([old(1), old(0), old(1, { short_held: undefined })]) === J([[1, 0, 0], [0, 0, 0], [0, 0, 0]]), [old(1), old(0), old(1, { short_held: undefined })]);
    const py = read("manager", "wait_for_bar.py"); t("…機器端的記號就是這個檔,跑成功就刪", /return Path\(f"\{STATE_DIR\}\/\{name\}\.short_told"\)/.test(py) && /_short_told\(name\)\.unlink\(\)/.test(py)); }
  const en = shell("en").see([F("a", { short_held: true })]); t("…英文", en.length === 1 && en[0].title.endsWith(STR.en["tr.ov.evHistoryShort"]) && en[0].body.endsWith(STR.en["tr.ov.evHistoryShortNote"]), en); }

// 二、少講的兩種
{ let i = 5000; const at = (w, type, payload, dt = 5) => { const s = w.clock() + dt; return ti(w.see([{ id: ++i, ts: s - 1, type, payload }], [], dt)); }, WEEK = 7 * 86400, woke = (w, dt) => at(w, "machine_woke", { minutes: 480, held: false }, dt);
  const w = shell(), a = woke(w), b = woke(w, 86400), b2 = woke(w, 5 * 86400); w.restart(); const c = woke(w, 3600), d = woke(w, 86400);
  t("電腦睡醒:一週最多一則,重開 app 不重算;滿一週再講", a.length === 1 && !b.length && !b2.length && !c.length && d.length === 1 && w.app().badge() === 0, [a, b, b2, c, d]);
  const x = shell(); woke(x); const e = woke(x, WEEK - 1), f = woke(x, 1); t("…差一秒不講、滿了才講", !e.length && f.length === 1, [e, f]);
  const z = shell(); woke(z, WEEK); z.back(WEEK); z.restart(); t("…時鐘往回調過(上次講的時間在未來):照講", woke(z).length === 1);
  const o = shell(); o.support(false); woke(o); o.support(true); t("…系統當時跳不出通知的不算講過", woke(o).length === 1); }
{ let i = 9000; const H = STR.zh["tr.ov.evDataGap"], N = STR.zh["tm.evDataGapNote"], one = (s, w, o) => ({ id: ++i, ts: w.clock(), type: "data_gap_exposed", payload: { strategy: s, keys: ["x"], minutes: 30, ...o } });
  const go = (w, ss, dt = 5, o) => w.see(ss.map((s) => one(s, w, o)).map((e) => ({ ...e, ts: e.ts + dt })), [], dt), idle = (w, dt = 60) => w.see([], [], dt);
  const w = shell(), r = [go(w, ["a"]), go(w, ["b", "c"]), go(w, ["d"], 10), go(w, ["e"], 10)], g = idle(w, 35), late = idle(w);
  t("五支策略分四輪回報:收齊一分鐘,一則寫在一起(標題沒有標的,內文講是哪幾支);Dock 只加 1", r.every((l) => !l.length) && J(ti(g)) === J([H]) && g[0].body === "「a」等 5 支策略：" + N && !late.length && w.app().badge() === 1, [r, g, late]);
  const again = [go(w, ["f"], 600), idle(w)], third = [go(w, ["a"], 600), idle(w)];
  t("…之後別的策略才停,或同一支恢復後又停:照跳(帳上有部位,不看講過沒有;同 api)", again[1].length === 1 && again[1][0].body === "策略「f」：" + N && third[1].length === 1 && third[1][0].body === "策略「a」：" + N, [again, third]);
  const u = shell(), u0 = go(u, ["a", "b", "a"]); u.restart(); const u1 = idle(u); u.restart(); const u2 = idle(u);
  t("…收到一半重開 app:照樣一則、兩支都在(重複回報的只寫一次),之後不重跳", !u0.length && u1.length === 1 && u1[0].body === "策略「a」、「b」：" + N && !u2.length, [u0, u1, u2]);
  // 收到一半電腦睡著或 app 關了,超過 15 分鐘才回來:先等那支策略再抓過一輪。gap = 機器端寫的那幾欄(gap_seen_at 是不帶時區的 UTC)
  const utc = (s) => new Date(s * 1000).toISOString().replace("Z", "000"), gap = (seen, alert = seen) => ({ gap_alert_at: alert, gap_seen_at: utc(seen) }), away = (ss, dt) => { const x = shell(); go(x, ss); for (const s of ss) x.bar[s] = gap(x.clock()); x.restart(); return [x, idle(x, dt)]; };
  { const [x, x1] = away(["a"], 3 * 86400), x2 = idle(x, 5); x.bar.a = { gap_alert_at: null, gap_seen_at: null }; const x3 = idle(x, 5), x4 = idle(x, 60);
    t("…隔超過 15 分鐘才回來:策略還沒抓過就先不跳;抓過、接上了就不跳", ![x1, x2, x3, x4].some((l) => l.length) && !JSON.parse(x.disk.v).few.gap.late.length, [x1, x2, x3, x4]); }
  { const [x, x1] = away(["a", "b", "c"], 1200); x.bar.a = gap(x.clock()); const x2 = idle(x, 5); x.bar.b = { gap_alert_at: null }; const x3 = idle(x, 5); x.bar.c = gap(x.clock()); const x4 = idle(x, 5); x.restart(); const x5 = idle(x, 50), x6 = idle(x);
    t("…抓過一輪還是沒有的照跳:重新收齊、寫在一則,接上的那支不寫;只跳一次", ![x1, x2, x3, x4, x6].some((l) => l.length) && x5.length === 1 && x5[0].body === "策略「a」、「c」：" + N, [x1, x2, x3, x4, x5, x6]); }
  { const x = shell(); go(x, ["a"]); x.bar.a = gap(x.clock()); const x1 = idle(x, 900); t("…剛好 15 分鐘的照舊跳一次", x1.length === 1 && x1[0].body === "策略「a」：" + N, x1); }
  { const [x] = away(["a", "壞", "沒"], 1200); x.bar["壞"] = "{"; delete x.bar["沒"]; const x1 = idle(x, 120), held = JSON.parse(x.disk.v).few.gap.late.map((l) => l[0]); for (const s of ["a", "壞"]) x.bar[s] = gap(x.clock()); idle(x, 5); const x2 = idle(x);
    t("…紀錄讀不出來的先等著,沒有紀錄的不跳(機器端會重新報)", !x1.length && J(held) === J(["a", "壞"]) && x2.length === 1 && x2[0].body === "策略「a」、「壞」：" + N, [x1, held, x2]); }
  { const [x] = away(["a"], 1200); x.bar.a = gap(x.clock() + 1); const x1 = [idle(x, 3 * 86400), idle(x)]; x.bar.a = { gap_alert_at: null }; const x2 = [idle(x, 5), idle(x)]; t("…抓過之後又睡著很久:那一輪不算,再等一輪", ![...x1, ...x2].some((l) => l.length), [x1, x2]); }
  { const [x] = away(["a"], 1200), y1 = go(x, ["b"]), y2 = idle(x); t("…回來那時別的策略剛停:那支照原本的收,不跟著等", !y1.length && y2.length === 1 && y2[0].body === "策略「b」：" + N, [y1, y2]);
    const z = shell(); go(z, ["a"]); z.bar.a = gap(z.clock()); const z1 = go(z, ["b"], 1200), z2 = idle(z); t("…同一輪一起讀到也一樣;機器端的紀錄還沒寫進檔的那支不會被當成接上了", !z1.length && z2.length === 1 && z2[0].body === "策略「b」：" + N, [z1, z2]);
    const v = shell(); go(v, ["a"]); v.bar.a = { gap_alert_at: null }; const v1 = go(v, ["a"], 1200), v2 = idle(v); t("…同一支又報一次:照新的算", !v1.length && v2.length === 1 && v2[0].body === "策略「a」：" + N, [v1, v2]);
    const [u3] = away(["a"], 1200), u4 = go(u3, ["a"]), u5 = idle(u3); u3.bar.a = gap(u3.clock()); const u6 = [idle(u3, 5), idle(u3)]; t("…只講一次,先前等著的那筆不再講", !u4.length && u5.length === 1 && !u6.some((l) => l.length), [u4, u5, u6]); }
  { const py = read("manager", "wait_for_bar.py"); t("…機器端寫的就是這個位置、這兩欄;接上了兩欄一起清掉", /^STATE_DIR = "state\/bar_wait"$/m.test(py) && /path = f"\{STATE_DIR\}\/\{name\}\.json"/.test(py) && /state\["gap_seen_at"\] = datetime\.now\(timezone\.utc\)\.replace\(tzinfo=None\)\.isoformat\(\)/.test(py) && /state\["gap_alert_at"\] = time\.time\(\)/.test(py) && /def _gap_closed\(state\):\n    state\["gap_since"\] = state\["gap_alert_at"\] = state\["gap_seen_at"\] = None/.test(py)); }
  { const x = shell(); go(x, ["a/b"]); const x1 = idle(x, 1200), x2 = idle(x); t("…名字不能當檔名、查不到的照跳", !x1.length && x2.length === 1, [x1, x2]); }
  { const [x] = away(["a"], 1200); x.back(5 * 86400); x.bar.a = gap(x.clock()); idle(x, 5); x.bar.a = gap(x.clock() + 100); idle(x, 100); const x1 = idle(x); t("…中間時鐘往回調過:照樣等得到", x1.length === 1, x1); }
  const k = shell(), mix = k.see([one("a", k), ...miss(1)]); t("…別的通知不用等", J(ti(mix)) === J(["部位目前沒有停損 · S0USDT"]), ti(mix)); }

// 點下去
{ const w = shell(), l = w.see(miss(6)); l[4].click(); const at = w.app().take(), again = w.app().take(); const one = shell(), k = one.see(miss(6)); k[0].click();
  t("點併成一則的那種:叫出視窗、送事件、留待辦,拿一次就沒了;其他的照舊只叫出視窗", J(w.clicks) === '["main","notice-click"]' && at > 0 && again === 0 && J(one.clicks) === '["main"]' && one.app().take() === 0, [w.clicks, at, again, one.clicks]);
  t("…兩條線接好:只收自家頁面(handle)、preload、開場也拿一次", /\n  handle\("notice-click-take", \(\) => noticeClickTake\(\), 0\);/.test(main) && /onNoticeClick: \(fn\) => ipcRenderer\.on\("notice-click", \(\) => fn\(\)\)/.test(pre) && /noticeClickTake: \(\) => ipcRenderer\.invoke\("notice-click-take"\)/.test(pre) && /onNoticeClick\(\(\) => trNoticeTake\(\)\);\n  trNoticeTake\(\);/.test(trade)); }
(async () => { const i = trade.indexOf("async function trNoticeTake("), body = trade.slice(i, trade.indexOf("\n}\n", i) + 2);
  const go = async (o) => { const log = []; await new Function("TRP", "window", "ENV", "envSwitchGuarded", "TR", "trSetScope", "brYield", "trOpen", body + "; return trNoticeTake();")({ started: o.started !== false }, { blave: { noticeClickTake: async () => { log.push("take"); return o.at; } } }, { cur: o.env || "local" }, (e) => { log.push("env " + e); return o.can !== false; }, { scope: o.scope || null }, (x) => log.push("scope " + x), () => log.push("yield"), async (x) => log.push("open " + x)); return log.join(","); };
  t("畫面:開這台電腦的總覽、看全部帳戶;在雲端先切回來,切不過去就不動;蓋著的圖表先收;沒有待辦不動;畫面沒就緒不拿走", J([await go({ at: 1 }), await go({ at: 1, scope: "okx" }), await go({ at: 1, env: "cloud" }), await go({ at: 1, env: "cloud", can: false }), await go({ at: 0 }), await go({ at: 1, started: false })])
    === J(["take,yield,open over", "take,yield,scope null,open over", "take,env local,yield,open over", "take,env local", "take", ""]));
  console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0); })();
