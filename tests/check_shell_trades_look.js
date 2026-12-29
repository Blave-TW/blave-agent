// 進出場圖:有圖形的策略一次只講一筆。跑法:node tests/check_shell_trades_look.js
//   ① 這一筆的內容:出場的字、百分比、畫哪幾條線、台階、圖形名   ② 範圍與箭頭   ③ 畫布上真的畫了什麼(假的 canvas 記下來)
//   ④ 整張圖(假的 LWC 記下每一個呼叫):有圖形的那套換了什麼;沒有圖形的策略一個呼叫都沒變
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 1500))); if (!c) red++; };
const J = JSON.stringify;

/* 假的 DOM 與 LWC:只記呼叫,不畫 */
function world(src) {
  const log = [], charts = [];
  const node = () => { const kids = [], n = { style: {}, dataset: {}, children: kids, classList: { add() {}, remove() {}, toggle(k, v) { if (k === "is-onmark") log.push([k, v]); }, contains: () => false }, clientWidth: 700, clientHeight: 400, offsetHeight: 20, scrollTop: 0, textContent: "", hidden: false,
    appendChild(k) { kids.push(k); k.parentNode = n; return k; }, append(...a) { a.forEach((k) => n.appendChild(k)); }, insertBefore(k) { return n.appendChild(k); }, remove() {}, removeChild() {}, replaceWith(k) { const l = n.parentNode.children; l[l.indexOf(n)] = k; k.parentNode = n.parentNode; }, replaceChildren() { kids.length = 0; }, setAttribute(k, v) { n["@" + k] = v; }, getAttribute: (k) => n["@" + k], removeAttribute() {},
    addEventListener(t, f) { (n["on:" + t] = n["on:" + t] || []).push(f); }, removeEventListener() {}, getBoundingClientRect: () => ({ left: 0, top: 0, width: 700, height: 400 }), querySelector: () => null, querySelectorAll: () => [], closest: () => null, contains: () => true, scrollIntoView() {}, focus() {},
    getContext: () => new Proxy({ measureText: (s) => ({ width: s.length * 8 }) }, { get: (o, k) => (k in o ? o[k] : () => {}), set: () => true }) }; return n; };
  const document = { documentElement: Object.assign(node(), { lang: "en" }), createElement: node, createDocumentFragment: node, createTextNode: () => node(), body: node(), addEventListener() {}, removeEventListener() {}, fonts: { ready: Promise.resolve() } };
  const nameOf = (x) => (x && x.constructor && x.constructor.name) || typeof x;
  const LightweightCharts = {
    CandlestickSeries: "candles", LineSeries: "line", HistogramSeries: "hist",
    createChart(host, o) {
      const subs = [];
      const ts = { applyOptions: (x) => log.push(["time", x]), options: () => ({ barSpacing: ts.bar }), width: () => 600, bar: 6, setVisibleLogicalRange: (r) => { log.push(["range", r]); ts.r = r; }, getVisibleLogicalRange: () => ts.r || { from: 0, to: 100 }, getVisibleRange: () => ({ from: 0, to: 1e12 }),
        subscribeVisibleLogicalRangeChange: (f) => subs.push(f), unsubscribeVisibleLogicalRangeChange() {}, subscribeSizeChange() {}, timeToCoordinate: () => ts.x, x: 100, coordinateToLogical: () => 0, logicalToCoordinate: () => 0, timeToIndex: () => 0 };
      log.push(["chart", o]);
      const chart = { ts, subs, series: [], markers: [], timeScale: () => ts, applyOptions: (x) => log.push(["chart+", x]), priceScale: () => ({ applyOptions: (x) => { log.push(["scale", x]); if ("autoScale" in x) chart.auto = x.autoScale; }, options: () => ({ autoScale: chart.auto }), width: () => 60 }), auto: true, panes: () => [{ getHeight: () => 300, setStretchFactor() {}, attachPrimitive() {}, setHeight() {} }], addPane: () => ({}), remove() {},
        subscribeCrosshairMove: (f) => { chart.move = f; }, unsubscribeCrosshairMove() {}, subscribeClick: (f) => { chart.click = f; }, unsubscribeClick() {}, subscribeDblClick() {},
        addSeries(kind, o2) { const s = { kind, prims: [], data: [], setData: (d) => { s.data = d; log.push(["data", kind, d.length]); }, applyOptions: (x) => { log.push(["series+", kind, x]); Object.assign(s, x); }, options: () => ({}), attachPrimitive: (p) => { s.prims.push(p); log.push(["prim", kind, nameOf(p)]); }, priceToCoordinate: (v) => v, coordinateToPrice: (v) => v, createPriceLine: (x) => { log.push(["level", x]); return {}; }, priceScale: () => ({ applyOptions() {}, width: () => 60 }) };
          Object.assign(s, o2); log.push(["series", kind, o2]); chart.series.push(s); return s; } };
      charts.push(chart); return chart;
    },
    createTextWatermark: (p, o) => { log.push(["mark", o]); return { applyOptions() {}, detach() {} }; },
    createSeriesMarkers(s, m, o) { const c = charts[charts.length - 1]; log.push(["markers", m, o]); c.markers = m; return { setMarkers: (x) => { c.markers = x; log.push(["markers=", x]); } }; },
  };
  const sb = { window: { BlaveReport: {} }, document, LightweightCharts, console, setTimeout: () => 0, clearTimeout() {}, requestAnimationFrame: () => 0, cancelAnimationFrame() {}, devicePixelRatio: 1, t: (k, v) => k + (v && v.name ? "(" + v.name + ")" : ""), trackFeature() {},
    getComputedStyle: () => ({ fontFamily: "F", getPropertyValue: (k) => k }), ResizeObserver: class { observe() {} disconnect() {} unobserve() {} }, MutationObserver: class { observe() {} disconnect() {} }, matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }), Promise, Intl, performance: { now: () => 0 } };
  sb.window.addEventListener = sb.window.removeEventListener = () => {}; sb.window.matchMedia = sb.matchMedia; sb.window.devicePixelRatio = 1;
  vm.createContext(sb); vm.runInContext(src, sb);
  return { log, charts, BR: sb.window.BlaveReport, node };
}
const SRC = fs.readFileSync(path.join(R, "report-trades.js"), "utf8"), T = world(SRC).BR._tradesPure;

/* 100 根 K 棒:時間 1000…1099,價格 100 上下 */
const bar = (time, o = 100, h = 101, l = 99, c = 100) => ({ time, open: o, high: h, low: l, close: c });
const cs = Array.from({ length: 100 }, (_, k) => bar(1000 + k));
const buy = (ts, price, posAfter = 1, kind = "open") => ({ ts, price, delta: 1, posAfter, kind }), sell = (ts, price, posAfter = 0, kind = "close") => ({ ts, price, delta: -1, posAfter, kind });
const long = (a, b, p, q) => ({ points: b ? [buy(a, p), sell(b, q)] : [buy(a, p)], closed: !!b, partial: false });
const short = (a, b, p, q) => ({ points: [sell(a, p, -1, "open"), buy(b, q, 0, "close")], closed: true, partial: false });
const level = (name, pts, breaks) => ({ name, overlay: true, points: pts.map(([time, value]) => ({ time, value })), breaks: new Set(breaks || [pts[0][0]]) });
const flat = (a, b, v) => Array.from({ length: b - a + 1 }, (_, k) => [a + k, v]);
const fig = (shapes, figure) => T.sanitizePanes([Object.assign({ name: "Entry line", overlay: true, points: [[1000, 5], [1001, 5]], breaks: [1000], shapes }, figure === undefined ? {} : { figure })])[0];
const S1 = { at: 1049, lines: [[[1010, 102], [1049, 102]]] };
const at = (ts, b) => cs.map((c) => (c.time === ts ? b : c));
const view = (tr, panes, c = cs) => T.tradeView(tr, [fig([S1], "resistance"), ...panes], c);

// ── ①
{ const st = level("Stop", flat(1050, 1069, 95)), tg = level("Target", flat(1050, 1069, 110)), hit = at(1069, bar(1069, 97, 98, 94, 96)), win = at(1069, bar(1069, 108, 111, 107, 109));
  const lose = view(long(1050, 1070, 100, 96), [st, tg], hit), up = view(long(1050, 1070, 90, 96), [st, tg], hit), goal = view(long(1050, 1070, 100, 109), [st, tg], win), none = view(long(1050, 1070, 100, 100.5), [st, tg]);
  ok("① 看出場訊號那根:碰到停損又賠 = 停損,碰到停損但賺 = 出場,碰到停利 = 停利,都沒有 = 出場", [lose, up, goal, none].map((v) => v.word).join() === "stop,exit,target,exit", J([lose, up, goal, none].map((v) => v.word)));
  ok("① 同一根兩個都碰到:算停損", view(long(1050, 1070, 100, 96), [st, tg], at(1069, bar(1069, 100, 111, 94, 96))).word === "stop");
  ok("① 百分比照成交價算、不含成本;做空反過來", Math.abs(lose.pct + 4) < 1e-9 && Math.abs(T.tradeView(short(1050, 1070, 100, 96), [fig([S1])], cs).pct - 4) < 1e-9);
  const sTg = level("Target", flat(1050, 1069, 90)), sSt = level("Stop", flat(1050, 1069, 105));
  ok("① 做空:碰到上面是停損、下面是停利", T.tradeView(short(1050, 1070, 100, 105), [fig([S1]), sTg, sSt], at(1069, bar(1069, 100, 106, 99, 105))).word === "stop" && T.tradeView(short(1050, 1070, 100, 90), [fig([S1]), sTg, sSt], at(1069, bar(1069, 95, 96, 89, 90))).word === "target");
  ok("① 碰到停利但下一根成交時是賠的:寫出場,做空一樣;剛好打平仍是停利", view(long(1050, 1070, 100, 99.5), [st, tg], win).word === "exit" && T.tradeView(short(1050, 1070, 100, 100.5), [fig([S1]), sTg, sSt], at(1069, bar(1069, 95, 96, 89, 90))).word === "exit" && view(long(1050, 1070, 100, 100), [st, tg], win).word === "target");
  // [成交(時間、增減、價格、之後的部位), 訊號那根] → 不是一進一出:只寫出場或持有中,不給百分比。加碼那筆頭尾價格比是 +10%,其實賠
  const many = (list, c, closed = true) => view({ points: list.map(([ts, delta, price, posAfter]) => ({ ts, delta, price, posAfter, kind: "x" })), closed, partial: false }, [st, tg], c), only = (v, word) => v.word === word && v.pct === null;
  ok("① 加碼:不給百分比,碰到停利也只寫出場;還沒出場寫持有中", only(many([[1050, 1, 100, 1], [1055, 3, 120, 4], [1070, -4, 110, 0]], win), "exit") && only(many([[1080, 1, 100, 1], [1085, 1, 90, 2]], cs, false), "open"));
  ok("① 減碼:一樣,碰到停損也不寫停損", only(many([[1050, 2, 100, 2], [1060, -1, 120, 1], [1070, -1, 96, 0]], hit), "exit") && only(many([[1080, 2, 100, 2], [1085, -1, 90, 1]], cs, false), "open"));
  ok("① 翻倉:一樣", only(many([[1050, 1, 100, 1], [1060, -2, 104, -1], [1070, 1, 96, 0]], hit), "exit") && only(many([[1080, 1, 100, 1], [1085, -2, 104, -1]], cs, false), "open"));
  const open = view(long(1090, 0, 100), []); ok("① 還沒出場:持有中,照最後一根收盤算", open.word === "open" && open.pct === 0 && !open.closed && open.b === 99);
  const now = Object.assign({}, S1, { at: 1050 }); ok("① 收盤當根就成交的:看出場那根", T.tradeView(long(1050, 1070, 100, 96), [fig([now]), st], at(1070, bar(1070, 97, 98, 94, 96))).word === "stop");
  const ex = level("Exit line", flat(1050, 1069, 97)), kinds = (v) => v.levels.map((l) => l.kind).join();
  ok("① 出場線與停損只留讓它出場的那條;還沒出場留離現價近的;停利都畫", kinds(view(long(1050, 1070, 100, 96), [ex, st, tg], hit)) === "target,stop" && kinds(view(long(1050, 1070, 100, 96), [ex, st], at(1069, bar(1069, 98, 99, 96, 96)))) === "exitLine"
    && kinds(view(long(1050, 1070, 100, 100), [ex, st])) === "exitLine" && kinds(view(long(1080, 0, 100), [level("Exit line", flat(1080, 1099, 97)), level("Stop", flat(1080, 1099, 90))])) === "exitLine" && kinds(view(long(1080, 0, 100), [level("Exit line", flat(1080, 1099, 80)), level("Stop", flat(1080, 1099, 90))])) === "stop");
  ok("① 沒有停損、停利那兩欄(舊回測):照樣有結果,只是叫出場", (() => { const v = view(long(1050, 1070, 100, 96), []); return v.word === "exit" && v.levels.length === 0 && Math.abs(v.pct + 4) < 1e-9; })());
  const p = (q) => T.levelPath(q, 1050, 1070, cs).map((x) => x.time + ":" + x.value).join(" ");
  ok("① 換價位接一段垂直線、延到出場那根;往下換也接", p(level("Stop", [...flat(1050, 1059, 95), ...flat(1060, 1069, 98)])) === "1050:95 1059:95 1060:95 1060:98 1069:98 1070:98" && p(level("Target", [...flat(1050, 1059, 98), ...flat(1060, 1069, 95)])).includes("1060:98 1060:95"), p(level("Stop", [...flat(1050, 1059, 95), ...flat(1060, 1069, 98)])));
  const pg = (pts, breaks) => T.levelPath(level("Exit line", pts, breaks), 1050, 1070, cs).map((x) => (x.gap ? "/" : "") + x.time + ":" + x.value).join(" "), rise = (a, b, v) => flat(a, b, 0).map(([time], k) => [time, v + k]);
  const two = pg([...rise(1050, 1052, 90), ...rise(1053, 1069, 80)], [1050, 1053]), mixed = pg([...flat(1050, 1055, 90), ...rise(1056, 1069, 80)], [1050, 1056]), one = pg([...rise(1050, 1052, 90), [1053, 70], ...rise(1054, 1069, 80)], [1050, 1053, 1054]);
  ok("① 斜的出場線換成另一條:斷開,不用直線接起來;只有一邊是斜的也斷;最後一段連到出場那根", two === "1050:90 1052:92 /1053:80 1069:96 1070:96" && mixed === "1050:90 1055:90 /1056:80 1069:93 1070:93", two + " | " + mixed);
  ok("① …只有一根 K 棒的那一段也畫一根寬", one === "1050:90 1052:92 /1053:70 1054:70 /1054:80 1069:95 1070:95", one);
  const hole = pg([...flat(1050, 1055, 90), ...flat(1060, 1069, 95)], [1050, 1060]), gone = pg(flat(1050, 1055, 90));
  ok("① 平的換價位照舊接階梯;中間有幾根沒有線就斷開,停在前面的不往後補", pg([...flat(1050, 1055, 90), ...flat(1056, 1069, 95)], [1050, 1056]) === "1050:90 1055:90 1056:90 1056:95 1069:95 1070:95" && hole === "1050:90 1055:90 /1060:95 1069:95 1070:95" && gone === "1050:90 1055:90", hole + " | " + gone);
  ok("① 還沒出場、出場線早就沒有了:畫停損那條", kinds(view(long(1080, 0, 100), [level("Exit line", flat(1080, 1085, 99)), level("Stop", flat(1080, 1099, 90))])) === "stop");
  ok("① 只畫這筆持倉期間的:別筆的點不進來", T.levelPath(level("Stop", [...flat(1000, 1010, 1), ...flat(1050, 1055, 95)], [1000, 1050]), 1050, 1070, cs).every((x) => x.value === 95) && T.levelPath(level("Stop", flat(1000, 1010, 1)), 1050, 1070, cs) === null);
  ok("① 進場早過載進來的 K 線:不標進場,也不給一個算錯的百分比", (() => { const v = T.tradeView({ points: [sell(1020, 100)], closed: true, partial: true }, [fig([S1])], cs); return !v.entered && v.exited && v.pct === null && v.side === 1; })()
    && (() => { const v = T.tradeView(long(900, 950, 1, 2), [fig([S1])], cs); return !v.entered && !v.exited && v.word === null; })());
}
{ const name = (figure, own) => T.figureName({ figure, own });
  ok("① 圖形名:用戶畫的那筆加「你畫的」,英文接在後面的小寫、專有名詞不動;前高前低不加", name("resistance", true) === "tr.fig.own(tr.fig.resistance)" && name("fib", true) === "tr.fig.own(tr.fig.fib)" && name("priorHigh", true) === "tr.fig.priorHigh" && name("flag", false) === "tr.fig.flag");
  { const off = (figure) => T.figureName({ figure, own: true, shape: { off: true } }), got = T.sanitizePanes([{ name: "Entry line", overlay: true, points: [[1, 1], [2, 2]], breaks: [], figure: "triangle", shapes: [{ at: 2, live: "break", off: true, lines: [[[1, 1], [2, 2]]] }, { at: 2, own: true, off: "yes", lines: [[[1, 1], [2, 2]]] }] }])[0].shapes;
    ok("① 是他畫的那一段、線卻差到看得出來:寫圖形名,不寫「你畫的」;只認 true", off("triangle") === "tr.fig.triangle" && off("channel") === "tr.fig.channel" && got[0].off === true && got[0].live === true && !("off" in got[1]), J(got)); }
  ok("① 標記:他標的那一筆是「你標記的位置」,別筆不寫字", name("mark", true) === "tr.fig.mark" && name("mark", false) === "");
  const mp = (o) => T.sanitizePanes([Object.assign({ name: "Marked bars", overlay: true, points: [[1050, 5]], breaks: [], figure: "mark", shapes: [{ at: 1049, own: true, lines: [[[1049, 103], [1049, 97]]] }] }, o)]);
  ok("① 標記那一欄只有一個點、甚至沒有點也收(沒有線,只有圖形);沒有圖形的線照舊要兩個點", mp({}).length === 1 && mp({ points: [] })[0].shapes.length === 1 && mp({ shapes: undefined }).length === 0);
  ok("① figure 只認表裡的;沒帶、認不得、亂填 → 進場線;沒有圖形的策略不多這一欄", fig([S1], "hsTop").figure === "hsTop" && [undefined, "x", 5, "constructor", "<b>"].every((v) => !("figure" in fig([S1], v))) && view(long(1050, 1070, 1, 1), []).figure === "resistance" && T.tradeView(long(1050, 1070, 1, 1), [fig([S1])], cs).figure === "none"
    && !("figure" in T.sanitizePanes([{ name: "MA", overlay: true, points: [[1, 1], [2, 2]], figure: "flag" }])[0]));
  const sx = { window: {} }; vm.createContext(sx); vm.runInContext(fs.readFileSync(path.join(R, "strings.js"), "utf8") + ";window.S=STRINGS", sx);
  const keys = [...(/const FIGURES = \[([^\]]*)\]/.exec(SRC)[1].matchAll(/"(\w+)"/g))].map((m) => m[1]);
  ok("① 每個圖形與每個字兩個語言都有", keys.length === 14 && ["en", "zh"].every((l) => [...keys, "none", "own"].every((k) => sx.window.S[l]["tr.fig." + k]) && ["entry", "exit", "stop", "target", "exitLine", "open"].every((k) => sx.window.S[l]["tr.mark." + k])));
}

// ── ②
{ const V = (a, b, start) => ({ shape: start === undefined ? null : {}, a, b, start: start === undefined ? a : start }), r = T.viewRange(V(4000, 4010, 3900), 672);
  ok("② 圖形起點往左 5%(至少 5 根),出場那根右邊正好 72px", r.from === 3894 && Math.abs(((r.to - 4010) * 672) / (r.to - r.from) - 72) < 1e-6, J(r));
  const s = T.viewRange(V(4000, 4003, 3990), 672), l = T.viewRange(V(1000, 9000, 900), 672), n = T.viewRange(V(4000, 4003), 672), e = T.viewRange(V(5, 9, 0), 672);
  ok("② 短的至少 60 根;抱再久也整筆都在;沒有圖形的從進場前 30 根;靠最左邊的補右邊", s.from === 3943 && l.from <= 900 && l.to > 9000 && n.from <= 3970 && e.from <= 0 && e.to - e.from > 60, J([s, l, n, e]));
  const R = [20, 24]; ok("② 太密才收:平均每個不到下限就收,回到上限才出;一個都沒有不算密", T.roomShown(true, 600, 30, R) && !T.roomShown(true, 600, 31, R) && !T.roomShown(false, 600, 26, R) && T.roomShown(false, 600, 25, R) && T.roomShown(false, 600, 0, R));
  { const g = (a, at, o) => Object.assign({ at, lines: [[{ time: a, value: 1 }, { time: at, value: 1 }]] }, o), P = [{ shapes: [g(1001, 1004), g(1010, 1019), g(1040, 1049), g(1090, 1099, { live: "break" })] }], ts = [long(1005, 1008, 1, 1), long(1020, 1030, 1, 1), long(1035, 1037, 1, 1), long(1050, 1070, 1, 1), Object.assign(long(1080, 1090, 1, 1), { partial: true })];
    const past = T.pastShapes(ts, P, cs), in_ = (a, b) => T.pastIn(past, 10, a, b).map((q) => q.idx).join();
    ok("② 每一筆的進場圖形:跟一筆一筆找的結果一樣,沒有圖形的、接手的、還沒突破的都不算", J(past.map((q) => [q.idx, q.at, q.from])) === "[[0,1005,1001],[1,1020,1010],[3,1050,1040]]" && ts.every((tr, i) => (T.shapeOf(tr, P, cs) || {}).lines === (past.find((q) => q.idx === i) || {}).lines), J(past));
    ok("② 畫面裡的那幾筆:線頭在畫面外、進場在畫面裡,或反過來都算,完全在外面的不算", in_(1000, 1099) === "0,1,3" && in_(1012, 1015) === "1" && in_(1025, 1035) === "" && in_(1019, 1040) === "1,3" && in_(1051, 1099) === "", J([in_(1012, 1015), in_(1025, 1035), in_(1019, 1040), in_(1051, 1099)])); }
  const tracks = [long(1005, 1008, 1, 1), long(1020, 1030, 1, 1), long(1050, 1070, 1, 1), long(1080, 1090, 1, 1)], v = T.tradeView(tracks[2], [fig([S1])], cs), mk = T.buildMarkers(tracks, cs, "x"), got = (rest) => T.tradeMarkers(mk, tracks, v, cs, rest, { ink: "I", rest: "R" }).map((m) => m.time + m.color + m.size).join();
  ok("② 這筆的兩個箭頭原色、大小 1,永遠在;別筆淡、0.6,落在圖形起點到出場之間的不畫", got(true) === "1005R0.6,1008R0.6,1050I1,1070I1,1080R0.6,1090R0.6" && got(false) === "1050I1,1070I1", got(true));
  const lv = T.liveView(fig([{ at: 1099, live: "break", lines: [[[1010, 102], [1099, 102]]] }]).shapes[0], [fig([S1])], cs), lg = (rest) => T.tradeMarkers(mk, tracks, lv, cs, rest, { ink: "I", rest: "R" }).map((m) => m.time + m.color + m.size).join();
  ok("② 停在還沒突破的圖形:那一段裡的別筆箭頭也畫,全部是淡的;太密一樣收", lg(true) === [1005, 1008, 1020, 1030, 1050, 1070, 1080, 1090].map((x) => x + "R0.6").join() && lg(false) === "", lg(true));
  { const at = (n) => T.liveView(fig([{ at: n, live: "break", past: true, lines: [[[1010, 102], [n, 102]]] }]).shapes[0], [fig([S1])], cs), left = at(1040), r = T.viewRange(left, 1000);
    ok("② 規則用過、沒進場就換掉的那一段:停在它自己那裡(多看 12 根),不是拉到最後一根;還在的照舊到最後一根", left.b === 52 && left.live && left.own && r.to < 60 + 5 && at(1099).b === 99 && at(1095).b === 99, J([left.b, r, at(1099).b])); }
  ok("② 價格範圍:圖形與這筆的每條線都算", J(T.viewPrices(view(long(1050, 1070, 1, 1), [level("Stop", flat(1050, 1069, 90)), level("Target", flat(1050, 1069, 130))]))) === J({ minValue: 90, maxValue: 130 }));
}

// ── ③
{ const C = { ink: "ink", name: "name", card: "card", why: "why", out: "out", win: "win", loss: "loss", font: "F" };
  const run = (v, bar = 5, scroll = 0, candles = cs, set) => {
    const strokes = [], texts = [];
    const ctx = { save() {}, restore() {}, beginPath() { this.p = []; this.m = []; }, moveTo(x, y) { this.m.push(this.p.length); this.p.push([x, y]); }, lineTo(x, y) { this.p.push([x, y]); }, stroke() { strokes.push({ c: this.strokeStyle, w: this.lineWidth, p: this.p.slice(), moves: this.m.slice() }); }, measureText: (s) => ({ width: [...s].length * 6 }),
      strokeText(s) { texts.push("halo"); }, fillText(s, x, y) { texts.push({ s, x, y, c: this.fillStyle, f: this.font }); } };
    const art = new T.TradeArt({ timeScale: () => ({ options: () => ({ barSpacing: bar }), width: () => 600, timeToCoordinate: (x) => (x < 1000 || x > 1099 ? null : (x - 1000) * bar - scroll), getVisibleRange: () => ({ from: 1000, to: 1099 }) }) }, { priceToCoordinate: (p) => 500 - p * 2 }, candles, C);
    art.view = v; if (set) set(art); const target = { useMediaCoordinateSpace: (f) => f({ context: ctx, mediaSize: { width: 600, height: 400 } }) };
    [art.under, art.over].forEach((q) => q.paneViews().forEach((w) => { if (w.zOrder() !== "top") throw new Error("layer"); w.renderer().draw(target); }));
    return { art, strokes, texts: texts.filter((x) => x !== "halo"), halos: texts.filter((x) => x === "halo").length };
  };
  const line2 = (p) => 500 - p * 2;
  const st = level("Stop", flat(1050, 1069, 95)), tg = level("Target", flat(1050, 1069, 110)), v = view(long(1050, 1070, 100, 96), [st, tg], at(1069, bar(1069, 97, 98, 94, 96))), a = run(v), say = (x) => x.texts.map((q) => q.s).join("|");
  { const e = run(view(long(1050, 1070, 100, 96), [level("Exit line", [[1050, 90], [1051, 91], ...flat(1052, 1069, 0).map(([x], k) => [x, 80 + k])], [1050, 1052])])).strokes.find((q) => q.c === "out"), jumps = new Set(e.moves);
    ok("③ 斜的出場線換線:另起一筆,兩段之間沒有連起來", e.moves.length === 2 && e.p[jumps.size ? e.moves[1] : 0][0] === 260, J(e)); }
  { const m = run(view(long(1050, 1070, 100, 96), []), 5), far = cs.map((c) => (c.time === 1040 ? bar(1040, 101, 130, 60, 129) : c)), w = run(T.tradeView(long(1050, 1070, 100, 96), [fig([{ at: 1049, lines: [[[1040, 90], [1049, 90]]] }], "resistance")], far), 8, 0, far), name = w.texts.find((q) => q.s === "tr.fig.resistance");
    ok("③ 線頭在一根很長的 K 棒裡:名字貼在線的左端,不掉到 K 棒外面", name.y === 500 - 90 * 2 && name.x === 320 - 17 * 6 - 6 && m.texts.find((q) => q.s === "tr.fig.resistance").x === 50, J(name)); }
  // 標記:名字在短線靠進場的那一端
  { const stroke = (n, o) => fig([Object.assign({ at: 1049, own: true, lines: [[[n, 106], [n, 94]]] }, o)], "mark"), at2 = (q, s) => q.texts.find((x) => x.s === s), M = "tr.fig.mark", E = "tr.mark.entry";
    const lo = run(T.tradeView(long(1050, 1070, 100, 96), [stroke(1050)], cs), 10, 300), sh = run(T.tradeView(short(1050, 1070, 100, 96), [stroke(1050)], cs), 10, 300);
    ok("③ 標記:跟「進場」切齊、接在它外側,做多在下、做空在上;不在結果那一側", at2(lo, M).x === at2(lo, E).x && at2(lo, M).y >= at2(lo, E).y + 14 && at2(sh, M).x === at2(sh, E).x && at2(sh, M).y <= at2(sh, E).y - 14, J([lo.texts, sh.texts]));
    const lv = (o) => at2(run(T.liveView(stroke(1050, Object.assign({ live: "mark", own: undefined }, o)).shapes[0], [stroke(1050)], cs), 15, 550), M), a = lv({}), b = lv({ live: "mark down" });
    ok("③ …還沒進場:貼著短線那一端,同一條規則", a.x === 194 && a.y === line2(94) + 11 && b.x === 194 && b.y === line2(106) - 11, J([a, b]));
    const none = run(T.tradeView(long(1050, 1062, 100, 100.5), [stroke(1050)], cs), 14, 500), n = at2(none, M); ok("③ …不蓋到進場箭頭", n && n.x === 194 && n.y > line2(99) + 24, J(none.texts));
    const edge = at2(run(T.tradeView(long(1080, 0, 100), [fig([{ at: 1079, own: true, lines: [[[1080, 106], [1080, 94]]] }], "mark")], cs), 12, 400), M); ok("③ …貼著右緣時往左推,留 4px", edge.x + M.length * 6 <= 596.001, J(edge)); }
  ok("③ 線:圖形橘、出場那幾條藍灰,都是 2px,底下先描 4px 卡面色", J(a.strokes.map((q) => q.c + q.w)) === J(["card4", "out2", "card4", "out2", "card4", "why2"]), J(a.strokes.map((q) => q.c + q.w)));
  ok("③ 字:進場、停損與賠的顏色、圖形名、停利、停損;每個字都有描邊", say(a) === "tr.mark.entry|tr.mark.stop| \u22124.00%|tr.fig.resistance|tr.mark.target|tr.mark.stop" && a.halos === a.texts.length && a.texts[2].c === "loss" && a.texts[1].f.startsWith("600 12px") && a.texts[3].c === "name", say(a));
  const y = Object.fromEntries(a.texts.map((q, i) => [i + q.s, q.y])), line = (p) => 500 - p * 2;
  ok("③ 做多:進場寫在下面、結果在上面、停利名在線上面、停損名在線下面", y["0tr.mark.entry"] > line(99) && y["1tr.mark.stop"] < line(101) && y["4tr.mark.target"] < line(110) && y["5tr.mark.stop"] > line(95), J(y));
  const boxes = a.texts.map((q) => ({ ...q, w: [...q.s].length * 6 })).filter((q) => !/%/.test(q.s));
  ok("③ 字不互相疊", boxes.every((p, i) => boxes.every((q, k) => k <= i || p.x + p.w <= q.x || q.x + q.w <= p.x || Math.abs(p.y - q.y) >= 14)), J(boxes));
  ok("③ 賺的那句用賺的顏色;還沒出場寫持有中", run(view(long(1050, 1070, 90, 96), [st])).texts.find((q) => /%/.test(q.s)).c === "win" && say(run(view(long(1080, 0, 100), []))).includes("tr.mark.open"));
  const mid = run(v, 2.5), far = run(v, 0.5);
  ok("③ 拉遠:不到 160px 收線名,不到 40px 線與「進場」也收,結果永遠在", say(mid) === "tr.mark.entry|tr.mark.stop| \u22124.00%" && mid.strokes.length === 6 && say(far) === "tr.mark.stop| \u22124.00%" && far.strokes.length === 0, J([say(mid), say(far)]));
  { const both = run(v, 0.5, 0, cs, (q) => { q.pastOn = true; }); ok("③ 別筆的線還在,這筆的線就不收;「進場」照收", both.strokes.length === 6 && say(both) === say(far), J([both.strokes.length, say(both)])); }
  // 一萬筆:畫的時候只換算畫面裡的那幾筆
  { let seen = 0; const many = Array.from({ length: 10000 }, (_, i) => ({ idx: i, at: i * 10 + 5, from: i * 10, lines: [[{ time: i * 10, value: 90 }, { get time() { seen++; return i * 10 + 5; }, value: 90 }]] }));
    const o = run(v, 5, 0, cs, (q) => { q.setPast(many); q.pastOn = true; }); ok("③ 一萬筆只畫畫面裡的", seen > 0 && seen <= 12 && o.strokes.length === 7, seen); o.art.pastAt(10, 320); ok("③ 一萬筆找游標底下那筆也只看畫面裡的", seen <= 24, seen); }
  // 圖形起點到出場只有 12 根:照它自己的範圍看(每根約 9px)不到 160px,不算拉遠,線名照寫;真的拉遠才收
  const few = view(long(1055, 1062, 100, 96), [level("Stop", flat(1055, 1061, 95)), level("Target", flat(1055, 1061, 110))]); few.shape = { ...few.shape, lines: [[{ time: 1050, value: 105 }, { time: 1055, value: 105 }]] }; few.start = 1050 - 1000;
  const home = 600 / (T.viewRange(few, 600).to - T.viewRange(few, 600).from);
  ok("③ 本來就短的那筆:打開就有線名,拉遠一樣會收", home * 12 < 160 && say(run(few, home, home * 40)).includes("tr.fig.resistance|tr.mark.target|tr.mark.stop") && !say(run(few, home * 0.8, 100)).includes("tr.fig."), J([home, say(run(few, home, home * 40)), say(run(few, home * 0.8, 100))]));
  // 結果那幾個字蓋得到的 K 棒:推到它們外面;兩邊挑推得少的;推太遠就留在原位
  { const res = (q) => q.texts.find((x) => /^tr\.mark\.(stop|exit|target)$/.test(x.s)), base = (high) => 500 - high * 2 - 24;
    const world = (left, right, step) => { const cs3 = Array.from({ length: 120 }, (_, i) => { const n = 1000 + i, h = n < 1062 ? left : n > 1062 ? right : 110; return bar(n, h - 2, h, h - 6, h - 3); });
      const r = run(T.tradeView(long(1040, 1062, 100, 106), [fig([S1]), level("Stop", flat(1040, 1061, 80))], cs3), step || 10, 300, cs3); return { y: res(r).y, x: res(r).x, r }; };
    const free = world(105, 105), right = world(105, 125), both = world(121, 118), high = world(160, 160);
    ok("③ 結果不壓在旁邊的 K 棒上:右邊高就寫到左邊、兩邊都高就推到較矮那邊外面", free.y === base(110) && right.y === base(110) && right.x < free.x && both.x === free.x && both.y < base(110) && both.y + 7 <= 500 - 118 * 2, J([free.y, free.x, right.y, right.x, both.y, both.x]));
    ok("③ …要推超過三行就留在箭頭旁", high.y === base(110) && high.x === free.x, J([high.y, high.x])); }
  // 抱沒幾根又跌下去出場:「進場」剛好落在出場箭頭與結果旁邊。碰得到就不寫「進場」,結果留在原位;拉近、碰不到就寫
  { const cs2 = at(1062, bar(1062, 80, 81, 78, 79)), o = T.tradeView(long(1055, 1062, 100, 79), [fig([S1]), level("Stop", flat(1055, 1061, 80))], cs2); o.shape = few.shape; o.start = 50;
    const tight = run(o, 5, 0, cs2, (q) => { q.pastOn = false; }), wideOut = run(o, 12, 400, cs2), res = (q) => q.texts.find((x) => x.s === "tr.mark." + o.word), has = (q) => say(q).includes("tr.mark.entry");
    const alone = run({ ...o, entered: false }, 5, 0, cs2, (q) => { q.pastOn = false; });
    ok("③ 「進場」會碰到出場箭頭或結果就不寫,結果的位置不變;碰不到照寫", !has(tight) && has(wideOut) && res(tight).y === res(alone).y && res(tight).x === res(alone).x, J([say(tight), say(wideOut), res(tight), res(alone)]));
    const edge = run(o, 5, -280, cs2), e = res(edge); ok("③ 結果靠右緣被往左推時不蓋進場箭頭,往外側讓開", e.x < 555 && 314 - e.y >= 19 && !has(edge), J([e.x, e.y]));
    const lower = at(1062, bar(1062, 85, 86, 78, 79)), arrowOnly = run(Object.assign({}, o), 5, 0, lower); ok("③ 只碰到出場箭頭、沒碰到結果,也不寫", !has(arrowOnly), say(arrowOnly)); }
  const lineAt = (p, dir = 1) => { const q = run(view((dir > 0 ? long : short)(1050, 1070, 100, 96), [level("Exit line", flat(1050, 1069, p))])).texts.find((x) => x.s === "tr.mark.exitLine"); return q.y - line(p); };
  ok("③ 出場線的名字貼著線:線在進場價下面寫在線下、在上面寫在線上,做空也一樣", lineAt(80) === 11 && lineAt(130) === -11 && lineAt(130, -1) === -11 && lineAt(80, -1) === 11, J([lineAt(80), lineAt(130), lineAt(130, -1), lineAt(80, -1)]));
  // 圖形名放在哪條線的線頭:[圖形, 進場方向, 兩條線, 該貼哪條、在上還是在下]
  // 別筆的線:細、不描邊、不寫字,畫在這筆的線底下;進場落在這筆裡面的不畫;關掉就沒有
  { const f = (idx, a, at2, p) => ({ idx, at: at2, from: a, lines: [[{ time: a, value: p }, { time: at2, value: p }]] }), past = [f(0, 1000, 1005, 90), f(2, 1040, 1060, 91), f(3, 1075, 1085, 92)];
    const draw = (on, sc) => { const o = run(v, 5, sc || 0, cs, (q) => { q.setPast(past); q.pastOn = on; }); return o; }, on = draw(true), off = draw(false);
    ok("③ 別筆只有一次細線、不描邊,在這筆的線之前畫;不多寫任何字", on.strokes.length === off.strokes.length + 1 && on.strokes[0].w === 1 && on.strokes[0].c === "why" && J(on.strokes[0].p) === J([[0, 320], [25, 320], [375, 316], [425, 316]]) && say(on) === say(off), J(on.strokes[0]));
    const gone = draw(true, 400); ok("③ 這筆捲出畫面,別筆的線照畫", gone.strokes.length === 1 && gone.texts.length === 0, J(gone));
    const at3 = (x, y) => on.art.pastAt(x, y); ok("③ 點淡線認得是哪一筆:6px 內算,太遠、或線已經收掉都不算", at3(12, 325) === 0 && at3(400, 311) === 3 && at3(12, 330) === -1 && at3(200, 318) === -1 && off.art.pastAt(12, 320) === -1, J([at3(12, 325), at3(400, 311), at3(12, 330), at3(200, 318)])); }
  { const f = (idx, a, at2) => ({ idx, at: at2, from: a, lines: [[{ time: a, value: 90 }, { time: at2, value: 90 }]] }), o = run(v, 5, 0, cs, (q) => { q.setPast([f(0, 1000, 1002), f(1, 1000, 1008), f(3, 1000, 1090)]); q.pastOn = true; }).art;
    ok("③ 幾筆共用同一條線:重疊的那段是較早的那筆,往後只有較晚的有線的那段是較晚的;整條穿過現在這筆的不算", o.pastAt(5, 320) === 0 && o.pastAt(30, 322) === 1 && o.pastAt(300, 320) === -1 && o.pastAt(10, 326) === -1, J([o.pastAt(5, 320), o.pastAt(30, 322), o.pastAt(300, 320)])); }
  // 較晚的一筆,線從現在這筆(圖形 1010 起、進場 1050、出場 1070)裡面開始:沒有字,會被當成這筆的 → 不畫也點不到,箭頭還在;出場之後才開始的照畫
  { const own = (p2, o) => run(o || v, 5, 0, cs, (q) => { q.setPast([{ idx: 4, at: 1050, from: 1010, lines: v.shape.lines }, { idx: 5, at: 1090, from: 1010, lines: [[{ time: 1010, value: p2 }, { time: 1090, value: p2 }]] }]); q.pastOn = true; }).art, same = own(102), nearBy = own(101), y = 500 - 102 * 2;
    const live = own(102, Object.assign({}, v, { track: null, live: true, entered: false, exited: false, closed: false, levels: [], word: null, pct: null }));
    ok("③ 點自己那條線是這筆;較晚那筆疊在上面的線不畫,點它的位置也不會換過去", same.pastAt(200, y) === 4 && same.pastAt(200, y + 5) === 4 && same.pastAt(420, y) === -1 && nearBy.pastAt(200, y + 2) === 4 && nearBy.pastAt(420, y + 2) === -1, J([same.pastAt(200, y), same.pastAt(420, y), nearBy.pastAt(200, y + 2), nearBy.pastAt(420, y + 2)]));
    const thin = (from) => run(v, 5, 0, cs, (q) => { q.setPast([{ idx: 5, at: 1090, from, lines: [[{ time: from, value: 91 }, { time: 1090, value: 91 }]] }]); q.pastOn = true; }).strokes.filter((q) => q.w === 1).length;
    ok("③ …線從圖形裡、持倉中、出場那根開始的都不畫;出場之後才開始的畫", J([1010, 1030, 1060, 1070, 1071].map(thin)) === "[0,0,0,0,1]", J([1010, 1030, 1060, 1070, 1071].map(thin))); }
  { const mk = run(T.tradeView(long(1050, 1070, 100, 96), [fig([{ at: 1049, own: true, lines: [[[1050, 106], [1050, 94]]] }], "mark")], cs), 5, 0, cs, (q) => { q.setPast([{ idx: 0, at: 1005, from: 1005, lines: [[{ time: 1005, value: 106 }, { time: 1005, value: 94 }]] }]); q.pastOn = true; });
    ok("③ 標記:只畫他標的那根,別筆的短線不畫(箭頭就在旁邊)", mk.strokes.length === 2 && mk.strokes.every((q) => q.w !== 1) && mk.art.pastAt(25, 300) === -1, J(mk.strokes));
    const own = (p2, o) => run(o || v, 5, 0, cs, (q) => { q.setPast([{ idx: 4, at: 1050, from: 1010, lines: v.shape.lines }, { idx: 5, at: 1090, from: 1010, lines: [[{ time: 1010, value: p2 }, { time: 1090, value: p2 }]] }]); q.pastOn = true; }).art, y = 500 - 102 * 2, live = own(102, Object.assign({}, v, { track: null, live: true, entered: false, exited: false, closed: false, levels: [], word: null, pct: null }));
    ok("③ 停在還沒突破的圖形:點它自己的線不會換到別筆", live.pastAt(200, y) === -1, live.pastAt(200, y)); }
  const nameAt = (figure, tr, lines) => { const w = T.tradeView(tr, [fig([{ at: 1049, lines }], figure)], cs); return run(w).texts.find((q) => q.s === "tr.fig." + figure).y; }, seg = (p, q) => [[1010, p], [1049, q]], L0 = long(1050, 1070, 100, 104), S0 = short(1050, 1070, 100, 96);
  ok("③ 斐波那契的名字在整段那條的起點外側,不壓在線上:做多在底下、做空在上面", nameAt("fib", L0, [seg(80, 130), seg(105, 105)]) === line(80) + 11 && nameAt("fib", S0, [seg(120, 70), seg(95, 95)]) === line(120) - 11, J([nameAt("fib", L0, [seg(80, 130), seg(105, 105)]), nameAt("fib", S0, [seg(120, 70), seg(95, 95)])]));
  ok("③ 通道往上斜寫在下緣底下、往下斜寫在上緣上面,做多做空都一樣", [L0, S0].every((q) => nameAt("channel", q, [seg(80, 100), seg(110, 130)]) === line(80) + 11 && nameAt("channel", q, [seg(80, 60), seg(110, 90)]) === line(110) - 11));
  ok("③ 其他圖形:做多取起點最高的那條、做空取最低的", nameAt("triangle", L0, [seg(80, 95), seg(110, 105)]) === line(110) - 11 && nameAt("triangle", S0, [seg(80, 95), seg(110, 105)]) === line(80) + 11);
  ok("③ 整筆捲出畫面:什麼都不畫", run(v, 5, 400).texts.length === 0 && run(v, 5, 400).strokes.length === 0);
  const cut = run(v, 5, 100); ok("③ 線頭捲出左邊:圖形名跟到線還看得到的那一頭;整條線都捲出去就沒有名字", cut.texts.find((q) => q.s === "tr.fig.resistance").x === 4 && !say(run(v, 5, 260)).includes("tr.fig.") , J(cut.texts));
  const right = run(T.tradeView(long(1050, 1099, 100, 96), [fig([S1])], cs), 6); ok("③ 結果貼著右緣時往左推,留 4px", (() => { const r = right.texts.find((q) => /%/.test(q.s)); return r.x + r.s.length * 6 <= 596.001; })(), J(right.texts));
  const quick = run(view(long(1050, 1052, 100, 96), [level("Stop", flat(1050, 1051, 95)), level("Target", flat(1050, 1051, 110))]), 5);
  ok("③ 只抱兩根:那條線短到被箭頭蓋住,不寫名字", !say(quick).includes("tr.mark.target") && quick.texts.filter((q) => q.s === "tr.mark.stop").length === 0, say(quick));
  const lv = run(T.liveView(fig([{ at: 1099, live: "break", lines: [[[1010, 102], [1099, 102]]] }]).shapes[0], [fig([S1], "flag")], cs)); ok("③ 還沒突破的圖形:只有線與名字,名字是「你畫的」", say(lv) === "tr.fig.own(tr.fig.flag)" && J(lv.strokes.map((q) => q.c)) === J(["card", "why"]), say(lv));
  // 還沒突破:跟那一段重疊的別筆線整條不畫、不寫線名、點不到(箭頭還在:② 與 ④);不重疊的照舊
  { const lines = (from, at2, p, q) => [[{ time: from, value: p }, { time: at2, value: q === undefined ? p : q }]], live2 = (o) => T.liveView(fig([Object.assign({ at: 1099, live: "break", lines: [[[1010, 102], [1099, 102]]] }, o)]).shapes[0], [fig([S1], "flag")], cs);
    const beside = (view, ...list) => run(view, 5, 0, cs, (q) => { q.setPast(list.map(([from, at2, p, w], k) => ({ idx: k + 2, at: at2, from, lines: lines(from, at2, p, w) }))); q.pastOn = true; }), thin = (o) => o.strokes.filter((q) => q.w === 1).flatMap((q) => q.p);
    const over = beside(live2(), [1020, 1060, 91], [1010, 1070, 102, 91], [1000, 1012, 91]);
    ok("③ 停在還沒突破的圖形:跟那一段重疊的別筆線不畫、不寫線名、點不到,只剩用戶那條與它的名字", thin(over).length === 0 && over.strokes.length === 2 && say(over) === "tr.fig.own(tr.fig.flag)" && [[200, 318], [300, 318], [20, 318]].every(([x, y]) => over.art.pastAt(x, y) === -1), J([over.strokes, over.texts]));
    const left = beside(live2({ at: 1040, past: true, lines: [[[1010, 102], [1040, 102]]] }), [1000, 1006, 91], [1060, 1080, 91], [1045, 1080, 92]);
    ok("③ …不重疊的(那一段之前、之後)照畫,細線、不寫字、點得到", J(thin(left).map((q) => q[0])) === "[0,30,300,400]" && say(left) === "tr.fig.own(tr.fig.flag)" && left.art.pastAt(15, 318) === 2 && left.art.pastAt(350, 318) === 3 && left.art.pastAt(350, 316) === 3, J([left.strokes, left.texts])); }
  const old = run(T.tradeView(long(1020, 1070, 100, 101), [fig([{ at: 1019, lines: [[[980, 102], [1019, 102]]] }])], cs)); ok("③ 圖形起點比載進來的 K 線早:線往左推出去,名字留在看得到的那一頭", old.strokes[1].p[0][0] === -100 && old.texts.some((q) => q.s === "tr.fig.none" && q.x === 4), J(old));
}

// ── ④
{ const N = 300, ts = (k) => 3600 * (k + 1), candles = Array.from({ length: N }, (_, k) => [ts(k), 100, 101, 99, 100, 1]);
  const tr = (k, d, p, pos) => ({ ts: ts(k), price: p, delta: d, direction: d > 0 ? "buy" : "sell", position: pos });
  const trades = [tr(50, 1, 100, 1), tr(60, -1, 104, 0), tr(150, 1, 100, 1), tr(170, -1, 97, 0), tr(250, 1, 100, 1), tr(255, -1, 101, 0)];
  const pts = (a, b, v) => Array.from({ length: b - a }, (_, k) => [ts(a + k), v]);
  const S = (k, o) => Object.assign({ at: ts(k - 1), lines: [[[ts(k - 40), 102], [ts(k - 1), 102]]] }, o);
  const stats = (shapes) => ({ interval: "1h", trades, trades_start_position: 0, candles, panes: [Object.assign({ name: "Entry line", overlay: true, points: pts(10, 49, 102), breaks: [ts(10)] }, shapes ? { shapes, figure: "resistance" } : {}),
    { name: "Stop", overlay: true, points: [...pts(50, 60, 95), ...pts(150, 170, 95)], breaks: [ts(50), ts(150)] }, { name: "MA", overlay: true, points: pts(0, N, 100) }, { name: "RSI", overlay: false, points: pts(0, N, 50) }] });
  const open = (shapes) => { const w = world(SRC), box = w.node(); w.BR.renderTrades(box, stats(shapes)); return Object.assign(w, { box, chart: w.charts[0], of: (k) => w.log.filter((q) => q[0] === k) }); };
  const plain = open(null), prims = (w) => w.of("prim").map((q) => q[1] + ":" + q[2]).join();
  ok("④ 沒有圖形的策略照舊:箭頭全部同色同大小、沒有指定層級、賺賠虛線與每條線都在、軸上最新價與邊距不動", J(plain.of("markers")[0][2]) === undefined && plain.of("markers")[0][1].length === 6 && plain.chart.markers.length === 6 && plain.chart.markers.every((m) => m.color === "--ink" && m.size === plain.chart.markers[0].size)
    && prims(plain) === "line:PiecesPrimitive,line:PiecesPrimitive,candles:SegmentsPrimitive" && !J(plain.log).includes("lastValueVisible\":false,\"auto") && !("autoscaleInfoProvider" in plain.chart.series[0]) && plain.of("scale").every((q) => J(q[1].scaleMargins) !== J({ top: 0.12, bottom: 0.1 })), prims(plain) + J(plain.of("scale")));
  const w = open([S(50), S(150, { own: true }), S(250)]), c = w.chart;
  ok("④ 有圖形:別筆的線與賺賠虛線都不掛,箭頭在最上層,線在箭頭下、字在箭頭上", prims(w) === "candles:Object,candles:Object,candles:SegmentsPrimitive" && J(w.of("markers")[0][2]) === J({ zOrder: "top" }) && w.log.findIndex((q) => q[0] === "prim" && q[2] === "Object") < w.log.findIndex((q) => q[0] === "markers") && w.log.map((q) => q[0] + (q[2] === "Object" ? "O" : "")).lastIndexOf("primO") > w.log.findIndex((q) => q[0] === "markers"), prims(w));
  const mine = () => c.markers.filter((m) => m.size === 1).map((m) => m.time / 3600 - 1).join(), rng = () => { const r = w.of("range"); return r[r.length - 1][1]; };
  ok("④ 一打開就是用戶畫的那筆,兩個箭頭原色,軸上沒有最新價", mine() === "150,170" && c.series[0].lastValueVisible === false && c.series[0].priceLineVisible === false, mine());
  const p0 = c.series[0].autoscaleInfoProvider(() => ({ priceRange: { minValue: 99, maxValue: 101 } }));
  ok("④ 價格軸裝得下這筆的每條線;擠成一片、或這筆捲出畫面時只照 K 棒", J(p0.priceRange) === J({ minValue: 95, maxValue: 102 }) && (() => { c.ts.bar = 0.5; const own = () => J(c.series[0].autoscaleInfoProvider(() => ({ priceRange: { minValue: 99, maxValue: 101 } })).priceRange) === J({ minValue: 99, maxValue: 101 }), tight = own(); c.ts.bar = 6; c.ts.x = -50; const away = own(); c.ts.x = 100; return tight && away && !own(); })(), J(p0));
  const all = (n, f, out = []) => { if (f(n)) out.push(n); (n.children || []).forEach((k) => all(k, f, out)); return out; }, rows = all(w.box, (n) => /tr-row/.test(n.className || "")), n0 = w.of("range").length;
  const click = (i) => (rows[i]["on:click"] || (rows[i].onclick ? [rows[i].onclick] : [])).forEach((f) => f({ target: rows[i], currentTarget: rows[i] }));
  if (rows.length === 6 && rows[2]["on:click"]) {
    const home = rng(); click(2); ok("④ 圖就在這一筆、沒有還沒突破的圖形:再點不變", mine() === "150,170" && w.of("range").length === n0);
    c.ts.r = { from: home.from + 30, to: home.to + 30 }; click(2); ok("④ 拖走之後再點亮著的列:帶回來,還是這一筆", mine() === "150,170" && w.of("range").length === n0 + 1 && J(rng()) === J(home));
    c.ts.r = { from: home.from - 40, to: home.to }; click(3); ok("④ 縮放過、點的是同一筆的另一列:一樣帶回來", w.of("range").length === n0 + 2 && J(rng()) === J(home));
    c.auto = false; click(2); ok("④ 價格軸被手動拉過:也算,放回自動", w.of("range").length === n0 + 3 && c.auto === true);
    c.ts.r = { from: home.from + 30, to: home.to + 30 }; c.click({ point: { x: 100, y: 0 }, paneIndex: 0, hoveredObjectId: "p1_0" }); ok("④ 點這筆自己的箭頭:同一套", J(rng()) === J(home) && w.of("range").length === n0 + 4 && mine() === "150,170");
    c.click({ point: { x: 9999, y: 9999 }, paneIndex: 0, logical: 0 }); ok("④ 點空白:不變", w.of("range").length === n0 + 4 && mine() === "150,170");
    // 清單:列高 50、看得到 120;從圖上換到最早那筆
    const list = all(w.box, (n) => n.className === "tr-list")[0], H = 120; list.getBoundingClientRect = () => ({ top: 0, bottom: H, height: H });
    rows.forEach((r, i) => { r.getBoundingClientRect = () => ({ top: i * 50 - list.scrollTop, bottom: i * 50 + 50 - list.scrollTop, height: 50 }); }); list.scrollTop = 0;
    const seen = (i) => { const r = rows[i].getBoundingClientRect(); return r.top >= 0 && r.bottom <= H; };
    c.click({ point: { x: 100, y: 0 }, paneIndex: 0, hoveredObjectId: "p0_0" }); ok("④ 從圖上點箭頭換筆:進場與出場兩列都露出來", mine() === "50,60" && seen(4) && seen(5), list.scrollTop);
    list.scrollTop = 0; click(2); c.click({ point: { x: 100, y: 0 }, paneIndex: 0, hoveredObjectId: "p0_1" }); ok("④ …點的是出場箭頭也一樣", seen(4) && seen(5), list.scrollTop); click(2);
    click(4); ok("④ 點別筆就換過去,範圍跟著走", mine() === "50,60" && rng().to < 200, mine());
  } else ok("④ 清單的列點得到", false, rows.length + " " + J(Object.keys(rows[0] || {})));
  { const o = open([S(50, { lines: [[[ts(10), 500], [ts(49), 500]]] }), S(150, { own: true })]), big = () => o.chart.markers.filter((m) => m.size === 1).map((m) => m.time / 3600 - 1).join(), at0 = big(), hit = (y) => o.chart.click({ point: { x: 100, y }, paneIndex: 0, logical: 0 });
    hit(600); const same = big(), over = (y) => { o.chart.move({ point: { x: 100, y }, paneIndex: 0, logical: 0 }); return o.of("is-onmark").pop()[1]; }, hover = [over(600), over(500)]; hit(500);
    ok("④ 別筆的線:滑上去跟箭頭一樣認得,點了換成那一筆;空白處都不變", at0 === "150,170" && same === at0 && J(hover) === "[false,true]" && big() === "50,60", J([at0, same, hover, big()])); }
  const l = open([S(50), S(150), { at: ts(N - 1), live: "break", lines: [[[ts(260), 105], [ts(N - 1), 105]]] }]);
  const none = () => l.chart.markers.every((m) => m.size === 0.6), rs = all(l.box, (n) => /tr-row/.test(n.className || "")), tap = (i) => rs[i]["on:click"].forEach((f) => f({ target: rs[i], currentTarget: rs[i] })), last = () => J(l.of("range").pop()[1]), lit = [];
  ok("④ 還沒突破:停在那個圖形,沒有任何一筆是原色", none(), J(l.chart.markers));
  rs.forEach((r, i) => { r.classList = { add() { lit[i] = 1; }, remove() { lit[i] = 0; }, toggle: (k, on) => { if (k === "is-sel") lit[i] = on ? 1 : 0; }, contains: () => !!lit[i] }; });
  const start = last(); tap(2); const there = !none() && last() !== start && lit[2] === 1; l.chart.ts.r = { from: 0, to: 50 }; tap(2); const back = !none() && last() !== start; tap(2);
  ok("④ 有還沒突破的圖形:點一筆換過去,拖走再點先帶回那一筆,就在那一筆再點才回到圖形、清單都不亮", there && back && none() && last() === start && !lit.some(Boolean), J([there, back, none(), last(), start, lit]));
  // 用戶畫的那一段裡,規則從別條線進場:有一筆已經出場、一筆還抱著
  { const s = stats([S(50), S(250), S(280), { at: ts(N - 1), live: "break", lines: [[[ts(200), 105], [ts(N - 1), 105]]] }]); s.trades = trades.concat([tr(280, 1, 100, 1)]);
    const w2 = world(SRC), box = w2.node(); w2.BR.renderTrades(box, s); const c2 = w2.charts[0], home0 = () => J(w2.log.filter((q) => q[0] === "range").pop()[1]), X = (c2.ts.timeToCoordinate = (t) => t / 1800);
    c2.series[0].priceToCoordinate = (p) => (110 - p) * 20;
    const at = (size) => c2.markers.filter((m) => m.size === size).map((m) => m.time / 3600 - 1).join(), hit = (p) => c2.click(Object.assign({ paneIndex: 0, logical: 0 }, p)), rows2 = all(box, (n) => /tr-row/.test(n.className || "")), row = (i) => rows2[i]["on:click"].forEach((f) => f({ target: rows2[i], currentTarget: rows2[i] }));
    const home2 = home0(), isHome = () => at(1) === "" && at(0.6) === "50,60,150,170,250,255,280" && home0() === home2, arrow = (id) => hit({ point: { x: 1, y: 0 }, hoveredObjectId: id }), line = (k, y) => hit({ point: { x: X(ts(k)), y } });
    const got = [isHome()], step = (go, want) => { go(); got.push(want === "home" ? isHome() : at(1) === want); };
    ok("④ 還沒突破、那一段裡有別筆:箭頭都在,還抱著的那筆也在", got[0], J([at(1), at(0.6)]));
    step(() => arrow("p2_0"), "250,255"); step(() => arrow("p2_0"), "home"); step(() => arrow("p3_0"), "280"); step(() => row(0), "home");
    step(() => line(245, 160), "home"); step(() => line(245, 100), "home");
    ok("④ …點它的箭頭換過去,再點同一筆的箭頭或列就回到用戶那段;它的線沒有畫、點那裡不變,點用戶那條線也不變", got.every(Boolean), J(got)); }
  // 最後一筆在載進來的 K 線之前:那筆不在圖上,打開看最近 130 根(跟沒有圖形的策略一樣)
  { const early = Object.assign(stats([S(50)]), { trades: [tr(-30, 1, 100, 1), tr(-20, -1, 104, 0)].map((q) => Object.assign(q, { ts: 3600 * 0.5 + q.ts / 1e6 })) }), run = (s) => { const w = world(SRC); w.BR.renderTrades(w.node(), s); return w.log.filter((q) => q[0] === "range")[0][1]; };
    const r = run(early); ok("④ 最後一筆比載進來的 K 線早:打開看最近 130 根", r.from === N - 130 && r.to > N - 1 && J(r) === J(run(Object.assign({}, early, { panes: [] }))), J(r)); }
}
// ── ⑤ 往左補完舊資料:還看著同一筆(索引全部位移),還沒突破的圖形也還在
(async () => {
  const N = 300, OLD = 200, ts = (k) => 3600 * (k + 1 + OLD), bars = (a, b) => Array.from({ length: b - a }, (_, k) => [ts(a + k), 100, 101, 99, 100, 1]);
  const tr = (k, d, p, pos) => ({ ts: ts(k), price: p, delta: d, direction: d > 0 ? "buy" : "sell", position: pos }), S = (k, o) => Object.assign({ at: ts(k - 1), lines: [[[ts(k - 40), 102], [ts(k - 1), 102]]] }, o);
  const linePane = (shapes, a, b) => ({ name: "Entry line", overlay: true, points: Array.from({ length: b - a }, (_, k) => [ts(a + k), 102]), breaks: [ts(a)], shapes, figure: "resistance" });
  const go = async (shapes, pane = linePane, old = S(-150)) => {
    const w = world(SRC), box = w.node(), trades = [tr(50, 1, 100, 1), tr(60, -1, 104, 0), tr(150, 1, 100, 1), tr(170, -1, 97, 0)], older = [tr(-150, 1, 100, 1), tr(-140, -1, 104, 0)];
    const chunk = { candles: bars(-OLD, 0), trades: older, trades_start_position: 0, panes: [pane([old], -OLD, 0)] };
    let asked = 0; w.BR.renderTrades(box, { interval: "1h", trades, trades_start_position: 0, candles: bars(0, N), panes: [pane(shapes, 0, N)] },
      { chart: { manifest: async () => ({ code: "OK", manifest: { hash: "h", chunks: [{ id: 0, t0: ts(-OLD), t1: ts(-1), bars: OLD }] } }), chunk: async () => { asked++; return { code: "OK", data: chunk }; } } });
    const c = w.charts[0], find = (n, f, out = []) => { if (f(n)) out.push(n); (n.children || []).forEach((k) => find(k, f, out)); return out; };
    return { w, c, asked: () => asked, rows: () => { const lists = find(box, (n) => n.className === "tr-list"); return find(lists[lists.length - 1], (n) => /tr-row/.test(n.className || "")); }, mine: () => c.markers.filter((m) => m.size === 1).map((m) => m.time / 3600 - 1 - OLD).join(),
      left: async () => { c.ts.r = { from: 0, to: 50 }; find(box, (n) => n.className === "tr-root")[0]["on:pointerdown"].forEach((f) => f()); for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); } };
  };
  const a = await go([S(50), S(150, { own: true })]), before = a.mine(); await a.left();
  ok("⑤ 往左補完舊資料:還是同一筆,箭頭還在原來的時間", before === "150,170" && a.asked() === 1 && a.c.series[0].data.length === N + OLD && a.mine() === "150,170", J([before, a.asked(), a.c.series[0].data.length, a.mine()]));
  // 補進來的舊資料讓每一筆的編號位移:點淡線要換到線畫的那一筆,補進來的舊筆也點得到
  { const X = a.c.ts.timeToCoordinate = (t) => (t - ts(-OLD)) / 1800, find = (k) => { a.c.click({ point: { x: X(ts(k)), y: 102 }, paneIndex: 0, logical: 0 }); return a.mine(); }, got = [find(30), find(-170), find(130)];
    ok("⑤ 往左補完再點淡線:換到對的那筆", J(got) === J(["50,60", "-150,-140", "150,170"]), J(got)); }
  // 標記類:那一欄只有一個點,舊的那幾塊一個點都沒有
  { const M = (k, o) => Object.assign({ at: ts(k - 1), lines: [[[ts(k - 1), 103], [ts(k - 1), 97]]] }, o), marks = (shapes, a) => ({ name: "Marked bars", overlay: true, points: a < 0 ? [] : [[ts(149), 103]], breaks: [], shapes, figure: "mark" });
    const m = await go([M(50, { own: true }), M(150)], marks, M(-150)), first = m.mine(); await m.left(); const same = m.mine(); m.c.ts.timeToCoordinate = (t) => (t - ts(-OLD)) / 1800; m.c.click({ point: { x: (ts(-151) - ts(-OLD)) / 1800, y: 100 }, paneIndex: 0, logical: 0 });
    ok("⑤ 標記類:先停在他標記的那一筆;往左補完還在,補進來的那筆點得到", first === "50,60" && same === "50,60" && m.mine() === "-150,-140", J([first, same, m.mine()])); }
  const b = await go([S(50), S(150), { at: ts(N - 1), live: "break", lines: [[[ts(260), 105], [ts(N - 1), 105]]] }]), none = b.mine(); await b.left();
  const kept = b.mine() === "" && b.c.markers.length > 4, tap = (i) => { const r = b.rows()[i]; r["on:click"].forEach((f) => f({ target: r, currentTarget: r })); };
  tap(0); const moved = b.mine(); tap(0);
  ok("⑤ …停在還沒突破的圖形也留著;看過別筆之後再點一次還回得去", none === "" && b.asked() === 1 && kept && moved === "150,170" && b.mine() === "", J([none, b.asked(), kept, moved, b.mine()]));
console.log(red ? `\n${red} 項失敗` : "\n全部通過"); process.exit(red ? 1 : 0);
})();
