// 回測分頁權益圖的隨機投組範圍帶(designer 0126/random-band spec A 案):Type C 的 stats.json 帶 benchmark_band
// {p5,p25,p50,p75,p95}(權益倍數、長度 = daily_dates)時,p5–p95 填灰、中位數虛線、策略線最後畫;y 軸含 p5 / p95;
// 帶最厚不到 10px 收成只畫中位數;只有畫了帶才多圖例項。欄位缺 / 長度不符 / 非正數 → 畫面跟沒有帶時逐筆一樣。
// 不開 Electron:整支 report-backtest.js 跑在 vm 裡,假 DOM + 記錄每個 canvas 呼叫的假 context。
// 跑法:node tests/check_shell_bt_band.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 600))); if (!c) red++; };
const STR = vm.runInNewContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const STRINGS/m, "var STRINGS") + "\nSTRINGS");

const TOK = { "--color-primary": "#ff8a00", "--color-red": "#e5484d", "--border-hairline": "#2a3138", "--ink-3": "#818f97",
  "--color-greyDark": "#546168", "--chart-band": "#546168", "--color-greyMedium": "#818f97", "--surface-muted": "#1c2228", "--color-green": "#30a46c", "--font-mono": "MONO", "--font-sans": "SANS" };
const BAND_FILL = "rgba(84,97,104,0.55)";

class Node {
  constructor(tag) { this.tag = tag; this.className = ""; this.children = []; this.text = ""; this.attrs = {}; this.id = ""; this.type = ""; this.style = {}; }
  appendChild(n) { if (n.tag === "#frag") this.children.push(...n.children); else this.children.push(n); return n; }   // fragment 跟真 DOM 一樣攤平
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener() {}   // 月報酬熱圖的卡內橫捲淡出(scrollFade)掛 scroll 監聽;這支不測捲動
  get classList() { const n = this; return { add: (c) => { n.className = (n.className + " " + c).trim(); } }; }
  get textContent() { return this.text + this.children.map((c) => c.textContent).join(""); }
  set textContent(v) { this.children = []; this.text = v == null ? "" : String(v); }
}
const all = (n) => [n].concat(...n.children.map(all));
const byCls = (root, c) => all(root).filter((x) => x.className.split(/\s+/).includes(c));

function harness(size) {
  const calls = [];
  const canvasSize = { w: size ? size.w : 600, h: size ? size.h : 320 };
  const ctx = new Proxy({ measureText: (s) => ({ width: String(s).length * 6 }) }, {
    get: (o, k) => (k in o ? o[k] : (...a) => calls.push([k, ...a])),
    set: (o, k, v) => { calls.push(["=" + String(k), v]); return true; },
  });
  let roCb = null;
  const sb = {
    console, window: { devicePixelRatio: 1 },
    document: {
      documentElement: {},
      createDocumentFragment: () => new Node("#frag"),
      createTextNode: (s) => { const n = new Node("#text"); n.text = String(s); return n; },
      createElement(tag) {
        const n = new Node(tag);
        if (tag === "canvas") {
          Object.defineProperty(n, "clientWidth", { get: () => canvasSize.w });
          Object.defineProperty(n, "clientHeight", { get: () => canvasSize.h });
          n.getContext = () => ctx;
        }
        return n;
      },
    },
    getComputedStyle: () => ({ getPropertyValue: (k) => TOK[k] || "", fontFamily: "sans-serif" }),
    ResizeObserver: function (cb) { roCb = cb; this.observe = () => {}; this.disconnect = () => {}; },
    LANG: "zh",
    t: (k, vars) => { let s = STR.zh[k]; if (s === undefined) return "<<" + k + ">>"; Object.keys(vars || {}).forEach((v) => { s = s.split("{" + v + "}").join(vars[v]); }); return s; },
  };
  vm.createContext(sb);
  vm.runInContext(fs.readFileSync(path.join(R, "strategy_versions.js"), "utf8"), sb);   // window.blaveVersions:MCPT 那一列與分佈圖標題的 p 值格式
  vm.runInContext(fs.readFileSync(path.join(R, "report-backtest.js"), "utf8"), sb);
  return { R: sb.window.BlaveReport, calls, size: canvasSize, fireResize: () => roCb && roCb() };
}

// 跟真檔同型:Type C、日報酬 + 日期,帶是倍數(1.0 起)
const N = 120;
const dates = Array.from({ length: N }, (_, i) => new Date(Date.UTC(2024, 0, 1 + i)).toISOString().slice(0, 10));
const rets = Array.from({ length: N }, (_, i) => (i === 0 ? 0 : 0.004 + 0.01 * Math.sin(i / 7)));
const mk = (lo, hi) => {   // p50 = 1 → 1.3,p5 / p95 以 lo / hi 為終點比例往外張
  const p50 = dates.map((_, i) => 1 + 0.3 * (i / (N - 1)));
  const w = (k) => p50.map((v, i) => v * Math.pow(k, Math.sqrt(i / (N - 1))));
  return { p5: w(lo), p25: w(Math.sqrt(lo)), p50, p75: w(Math.sqrt(hi)), p95: w(hi) };
};
const WIDE = mk(0.3, 1.8), NARROW = mk(0.995, 1.005);
const base = { "benchmark_strategy_ret_pct": 95, "Total Return [%]": 50, daily_dates: dates, daily_returns: rets };

function render(stats, size) {
  const h = harness(size), box = new Node("div");
  h.R.renderBacktest(box, stats);
  const chart = byCls(box, "bt-canvas")[0], head = byCls(box, "bt-label")[0];
  return { h, box, chart, head, legend: () => head.children.map((c) => [c.className, c.textContent]) };
}
// 從呼叫紀錄找:某個 fill 當下的 fillStyle;某個 stroke 當下的 strokeStyle / lineWidth / dash
function scan(calls) {
  const st = { fillStyle: null, strokeStyle: null, lineWidth: null, dash: [] }, ev = [];
  calls.forEach((c, i) => {
    if (c[0][0] === "=") st[c[0].slice(1)] = c[1];
    else if (c[0] === "setLineDash") st.dash = c[1];
    else if (c[0] === "fill" || c[0] === "stroke" || c[0] === "fillText") ev.push({ i, op: c[0], text: c[1], fill: st.fillStyle, stroke: st.strokeStyle, lw: st.lineWidth, dash: JSON.stringify(st.dash) });
  });
  return ev;
}
const EQ_TOP = 12, EQ_H = 320 - 12 - 22 - 4 - Math.round((320 - 12 - 22 - 4) / 3.2);   // drawChart 的權益區幾何

// ── readBand ──
{
  const { R } = harness(), rb = R._bt.readBand;
  const good = rb({ daily_dates: dates, benchmark_band: WIDE });
  ok("readBand:五條都合法 → 收下並 ×100(對齊權益 100 起算)", !!good && good.p50[0] === 100 && Math.abs(good.p95[N - 1] - 130 * 1.8) < 1e-9);
  const drop = (k) => { const b = { ...WIDE }; delete b[k]; return b; };
  const bad = [
    ["沒有 benchmark_band", { daily_dates: dates }],
    ["benchmark_band 是 null", { daily_dates: dates, benchmark_band: null }],
    ["缺 p25(沒用到的那條也要在)", { daily_dates: dates, benchmark_band: drop("p25") }],
    ["p95 少一點", { daily_dates: dates, benchmark_band: { ...WIDE, p95: WIDE.p95.slice(1) } }],
    ["p5 有 NaN", { daily_dates: dates, benchmark_band: { ...WIDE, p5: WIDE.p5.map((v, i) => (i === 50 ? NaN : v)) } }],
    ["p50 有 0", { daily_dates: dates, benchmark_band: { ...WIDE, p50: WIDE.p50.map((v, i) => (i === 9 ? 0 : v)) } }],
    ["p75 有負數", { daily_dates: dates, benchmark_band: { ...WIDE, p75: WIDE.p75.map((v, i) => (i === 9 ? -1 : v)) } }],
    ["p5 有字串數字", { daily_dates: dates, benchmark_band: { ...WIDE, p5: WIDE.p5.map((v, i) => (i === 2 ? "1.0" : v)) } }],
    ["p95 不是陣列", { daily_dates: dates, benchmark_band: { ...WIDE, p95: { 0: 1 } } }],
    ["沒有 daily_dates", { benchmark_band: WIDE }],
  ];
  const leak = bad.filter(([, s]) => rb(s) !== null).map(([n]) => n);
  ok("readBand:" + bad.length + " 種壞輸入一律 null(整組不畫)", leak.length === 0, leak.join("、"));
}

// ── buildSeries:帶跟權益同一組索引 ──
{
  const { R } = harness();
  const d2 = dates.map((d, i) => (i === 3 ? null : d));
  const s = R._bt.buildSeries({ daily_dates: d2, daily_returns: rets, benchmark_band: WIDE });
  ok("buildSeries:跳過非字串日期時帶也跳過同一天(第 3 點對到原本第 4 天)",
    !!s.band && s.band.p5.length === s.equity.length && s.equity.length === N - 1 && s.band.p50[3] === WIDE.p50[4] * 100 && s.band.p95[2] === WIDE.p95[2] * 100);
  ok("buildSeries:沒有帶 → series.band 是 null", R._bt.buildSeries(base).band === null);
}

// ── 寬帶:畫帶 + 中位數 + 圖層順序 + y 範圍 + 圖例 ──
{
  const r = render({ ...base, benchmark_band: WIDE });
  const ev = scan(r.h.calls);
  const fills = ev.filter((e) => e.op === "fill" && e.fill === BAND_FILL);
  const med = ev.filter((e) => e.op === "stroke" && e.stroke === TOK["--color-greyMedium"] && e.lw === 1.2 && e.dash === "[4,4]");
  const eq = ev.filter((e) => e.op === "stroke" && e.stroke === TOK["--color-primary"] && e.lw === 2);
  const grid = ev.filter((e) => e.op === "stroke" && e.stroke === TOK["--border-hairline"]);
  ok("寬帶:帶填一次(--chart-band @ 0.55)、中位數虛線 [4,4] 1.2px greyMedium 一條、策略線一條", fills.length === 1 && med.length === 1 && eq.length === 1, JSON.stringify([fills.length, med.length, eq.length]));
  ok("圖層:權益區格線 → 帶 → 中位數 → 策略線", fills.length && med.length && eq.length && grid.length && grid[0].i < fills[0].i && fills[0].i < med[0].i && med[0].i < eq[0].i);
  // 帶那條 path:fill 之前、上一個 beginPath 之後的所有 lineTo
  const fi = fills[0] ? fills[0].i : 0;
  let bp = fi; while (bp > 0 && r.h.calls[bp][0] !== "beginPath") bp--;
  const ys = r.h.calls.slice(bp, fi).filter((c) => c[0] === "lineTo").map((c) => c[2]);
  ok("y 範圍含 p5 / p95:帶的每一點都落在權益區內(沒被裁)", ys.length === 2 * N && ys.every((y) => y >= EQ_TOP - 1e-6 && y <= EQ_TOP + EQ_H + 1e-6), ys.length + " 點 " + Math.min(...ys).toFixed(1) + "–" + Math.max(...ys).toFixed(1));
  ok("y 範圍含 p5:策略最低沒低過 1×,但 p5 到 0.3× → 0.5× 刻度畫出來", ev.some((e) => e.op === "fillText" && e.text === "0.5×"));
  ok("圖例:權益 → 隨機 p5–p95 → 隨機中位數 → 回撤", JSON.stringify(r.legend()) === JSON.stringify([["bt-legend", "權益"], ["bt-legend band", "隨機 p5–p95" + STR.zh["bt.tip.band"]], ["bt-legend med", "隨機中位數"], ["bt-legend dd", "回撤"]]), JSON.stringify(r.legend()));
  const item = r.head.children[1], btn = item.children[0], tip = item.children[1];
  ok("帶那一項的說明:button.mp-tip(鍵盤可聚焦)+ role=tooltip 泡泡,aria-describedby 對到", btn && btn.tag === "button" && btn.className === "mp-tip" && tip.className === "tip" && tip.getAttribute("role") === "tooltip" && btn.getAttribute("aria-describedby") === tip.id && !!tip.id);
  ok("canvas aria-label 換成含隨機投組範圍那句", r.chart.getAttribute("aria-label") === STR.zh["bt.chartAriaBand"]);
  const kept = r.head.children.slice();
  r.h.fireResize();
  ok("同一個收合狀態再 resize 一次:圖例節點不重建", r.head.children.length === kept.length && r.head.children.every((c, i) => c === kept[i]));
}

// ── 窄帶:收成中位數 ──
{
  const r = render({ ...base, benchmark_band: NARROW });
  const ev = scan(r.h.calls);
  ok("窄帶(最厚 < 10px):不填帶,只畫中位數虛線", !ev.some((e) => e.op === "fill" && e.fill === BAND_FILL) && ev.filter((e) => e.op === "stroke" && e.dash === "[4,4]" && e.lw === 1.2).length === 1);
  ok("窄帶圖例:權益 → 隨機中位數(說明換窄帶那句)→ 回撤;不再寫「≈等權」", !/等權|equal weight/.test(JSON.stringify(r.legend()) + STR.en["bt.tip.bandNarrow"]) && JSON.stringify(r.legend()) === JSON.stringify([["bt-legend", "權益"], ["bt-legend med", "隨機中位數" + STR.zh["bt.tip.bandNarrow"]], ["bt-legend dd", "回撤"]]), JSON.stringify(r.legend()));
  // 門檻:二分出「剛好開始畫帶」的寬度,量那張圖帶的最厚處 → 應該剛好 ≥ 10px(用像素判定,不用比例)
  const bandYs = (calls) => { const fi = calls.findIndex((c) => c[0] === "fill" && calls.slice(0, calls.indexOf(c)).reverse().find((x) => x[0] === "=fillStyle")[1] === BAND_FILL);
    if (fi < 0) return null; let bp = fi; while (calls[bp][0] !== "beginPath") bp--; return calls.slice(bp, fi).filter((c) => c[0] === "lineTo").map((c) => c[2]); };
  let lo = 0.9, hi = 0.9999;   // lo 畫帶、hi 收合
  for (let k = 0; k < 40; k++) { const m = (lo + hi) / 2; if (bandYs(render({ ...base, benchmark_band: mk(m, 1 / m) }).h.calls)) lo = m; else hi = m; }
  const ys = bandYs(render({ ...base, benchmark_band: mk(lo, 1 / lo) }).h.calls) || [];
  let thick = 0; for (let i = 0; i < N; i++) thick = Math.max(thick, ys[2 * N - 1 - i] - ys[i]);
  ok("門檻:剛好畫帶的那張,帶最厚 = 10px(差 < 0.01);再窄一點就收合", ys.length === 2 * N && thick >= 10 && thick < 10.01 && !bandYs(render({ ...base, benchmark_band: mk(hi, 1 / hi) }).h.calls), thick.toFixed(4));
  const sw = render({ ...base, benchmark_band: NARROW }, { w: 1600, h: 320 });
  ok("拉寬到 1600:收合判定不變(canvas 高固定)", !scan(sw.h.calls).some((e) => e.op === "fill" && e.fill === BAND_FILL) && sw.head.children.length === 3);
}

// ── 沒有帶 / 帶壞掉:畫面逐筆跟沒有帶一樣 ──
{
  const plain = render(base);
  const sig = JSON.stringify(plain.h.calls);
  ok("沒有帶:圖例兩項、aria 原句、沒有灰填色也沒有 [4,4] 虛線", JSON.stringify(plain.legend()) === JSON.stringify([["bt-legend", "權益"], ["bt-legend dd", "回撤"]])
    && plain.chart.getAttribute("aria-label") === STR.zh["bt.chartAria"] && !scan(plain.h.calls).some((e) => e.fill === BAND_FILL || e.dash === "[4,4]"));
  const broken = [
    { ...WIDE, p95: WIDE.p95.slice(2) }, { ...WIDE, p5: WIDE.p5.map((v, i) => (i ? v : Infinity)) }, { p5: WIDE.p5, p50: WIDE.p50, p95: WIDE.p95 }, "x", [],
  ];
  const diff = broken.map((b, i) => [i, render({ ...base, benchmark_band: b })]).filter(([, r]) => JSON.stringify(r.h.calls) !== sig || r.head.children.length !== 2 || r.chart.getAttribute("aria-label") !== STR.zh["bt.chartAria"]).map(([i]) => i);
  ok("帶壞掉的 " + broken.length + " 種:canvas 呼叫逐筆等於沒有帶、圖例兩項、aria 原句", diff.length === 0, diff.join(","));
}

// ── 分頁藏著時第一次量到 0:圖例先兩項,真的畫了才換 ──
{
  const r = render({ ...base, benchmark_band: WIDE }, { w: 0, h: 0 });
  const before = r.head.children.length;
  r.h.size.w = 600; r.h.size.h = 320; r.h.fireResize();
  ok("藏著的分頁:畫之前圖例兩項,切回來畫了之後四項", before === 2 && r.head.children.length === 4, before + " → " + r.head.children.length);
}

// ── CSS 色票與字串 ──
{
  const css = fs.readFileSync(path.join(R, "report-backtest.css"), "utf8");
  ok("CSS:帶色票 10×10 radius-micro、--chart-band 55%(與圖同);中位數與 0050 共用一條色票規則 14px 2px 虛線 greyMedium;圖例可折行",
    /\.bt-legend\.band::before \{[^}]*width: 10px;[^}]*height: 10px;[^}]*var\(--radius-micro\)[^}]*color-mix\(in srgb, var\(--chart-band\) 55%, transparent\)/.test(css)
    && /\.bt-legend\.med::before,\n\.bt-legend\.bh::before \{[^}]*width: 14px;[^}]*border-top: 2px dashed var\(--color-greyMedium\)/.test(css)
    && /\.bt-label \{[^}]*flex-wrap: wrap;/.test(css) && /\.bt-legend \{ position: relative;/.test(css));
  const keys = ["bt.legendBand", "bt.legendMedian", "bt.tip.band", "bt.tip.bandNarrow", "bt.chartAriaBand"];
  ok("五個新字串兩語都有;舊的 bt.legendMedianNarrow 兩語都不在", keys.every((k) => STR.zh[k] && STR.en[k]) && !("bt.legendMedianNarrow" in STR.zh) && !("bt.legendMedianNarrow" in STR.en));
  ok("圖例字照 spec 逐字", STR.zh["bt.legendBand"] === "隨機 p5–p95" && STR.zh["bt.legendMedian"] === "隨機中位數" && STR.zh["bt.tip.bandNarrow"] === "隨機投組的範圍太窄，只畫中位數。"
    && STR.en["bt.legendBand"] === "Random p5–p95" && STR.en["bt.legendMedian"] === "Random median" );
}

// ── 台股 Type C:0050 買進持有(designer typec-0050-benchmark-2026-10-20 A 版)──
{
  const SER = dates.map((_, i) => 1 + 0.9 * (i / (N - 1)));   // 終點 1.9×,比策略高
  const bhOf = (extra) => ({ kind: "0050_bh", symbol: "0050", adjusted: true, fee_pct: 0, ret_pct: 61.75, cagr_pct: 9, mdd_pct: -20, series: SER, ...(extra || {}) });
  const tw = (bh, extra) => ({ "Total Return [%]": 50, daily_dates: dates, daily_returns: rets, benchmark_bh: bh, ...(extra || {}) });
  const { R: RR } = harness();
  const rbh = RR._bt.readBh;
  ok("readBh:合法 → ×100", (() => { const v = rbh(tw(bhOf())); return !!v && v.length === N && v[0] === 100 && Math.abs(v[N - 1] - 190) < 1e-9; })());
  const noSer = bhOf(); delete noSer.series;
  const badBh = [["null", tw(null)], ["沒有 series", tw(noSer)], ["series 少一點", tw(bhOf({ series: SER.slice(1) }))], ["series 多一點", tw(bhOf({ series: SER.concat([2]) }))],
    ["有 NaN", tw(bhOf({ series: SER.map((v, i) => (i === 5 ? NaN : v)) }))], ["有 0", tw(bhOf({ series: SER.map((v, i) => (i === 5 ? 0 : v)) }))],
    ["有字串", tw(bhOf({ series: SER.map((v, i) => (i === 5 ? "1" : v)) }))], ["沒有鍵", { daily_dates: dates, daily_returns: rets }]];
  const leak = badBh.filter(([, st]) => rbh(st) !== null).map(([n]) => n);
  ok("readBh:" + badBh.length + " 種壞輸入一律 null(不畫線)", leak.length === 0, leak.join("、"));
  ok("有 benchmark_bh 鍵(含 null)就不讀隨機帶", RR._bt.readBand(tw(bhOf(), { benchmark_band: WIDE })) === null && RR._bt.readBand(tw(null, { benchmark_band: WIDE })) === null);
  const d2 = dates.map((d, i) => (i === 3 ? null : d));
  const s2 = RR._bt.buildSeries(tw(bhOf(), { daily_dates: d2 }));
  ok("buildSeries:跳過非字串日期時 0050 也跳過同一天", !!s2.bh && s2.bh.length === s2.equity.length && s2.bh[3] === SER[4] * 100);

  const mrow = (box) => byCls(box, "bt-mrow").find((r) => /0050|BTC|SPY|基準報酬/.test(r.children[0].textContent));
  const tipOf = (key, sym) => STR.zh[key].split("{sym}").join(sym);
  const r = render(tw(bhOf()));
  const ev = scan(r.h.calls);
  const dash = ev.filter((e) => e.op === "stroke" && e.stroke === TOK["--color-greyMedium"] && e.lw === 1.2 && e.dash === "[4,4]");
  const eq = ev.filter((e) => e.op === "stroke" && e.stroke === TOK["--color-primary"] && e.lw === 2);
  const grid = ev.filter((e) => e.op === "stroke" && e.stroke === TOK["--border-hairline"]);
  ok("0050:一條 greyMedium 1.2px [4,4] 虛線、不填色,圖層 格線 → 0050 → 策略線",
    dash.length === 1 && !ev.some((e) => e.op === "fill" && e.fill === BAND_FILL) && grid[0].i < dash[0].i && dash[0].i < eq[0].i, JSON.stringify([dash.length, eq.length]));
  let bp = dash[0] ? dash[0].i : 0; while (bp > 0 && r.h.calls[bp][0] !== "beginPath") bp--;
  const ys = r.h.calls.slice(bp, dash[0] ? dash[0].i : 0).filter((c) => c[0] === "lineTo" || c[0] === "moveTo").map((c) => c[2]);
  ok("0050:y 範圍含它(1.9× 也在權益區內)", ys.length === N && ys.every((y) => y >= EQ_TOP - 1e-6 && y <= EQ_TOP + EQ_H + 1e-6), ys.length + " 點");
  ok("0050 圖例:權益 → 0050 持有(不掛 tooltip)→ 回撤", JSON.stringify(r.legend()) === JSON.stringify([["bt-legend", "權益"], ["bt-legend bh", "0050 持有"], ["bt-legend dd", "回撤"]]), JSON.stringify(r.legend()));
  ok("0050 圖例:代號 0050 包 .mono(同統計列)", byCls(r.head, "bt-legend").filter((c) => / bh$/.test(c.className)).some((c) => byCls(c, "mono").some((m) => m.textContent === "0050")));
  ok("0050:canvas aria 用 0050 那句", r.chart.getAttribute("aria-label") === "回測期間的權益曲線、0050 持有與回撤");
  const row = mrow(r.box), btn = row && row.children[0].children[0];
  ok("統計列:標籤 0050 持有、0050 包 .mono、值 +61.75% 中性色",
    !!btn && btn.children[0].className === "mono" && btn.children[0].textContent === "0050" && btn.textContent === "0050 持有"
    && row.children[1].textContent === "+61.75%" && !/pos|neg/.test(row.children[1].className), row && JSON.stringify([btn && btn.textContent, btn && btn.children.map((c) => c.className + ":" + c.textContent), row.children[1].textContent, row.children[1].className]));
  ok("統計列 tooltip:還原價那句", row && row.children[0].children[1].textContent === tipOf("bt.tip.benchmarkBhAdj", "0050")
    && row.children[0].children[1].textContent.includes("還原價"));
  r.h.fireResize();
  ok("resize 之後圖例照樣三項", r.head.children.length === 3);

  const rn = render(tw(null));
  const rowN = mrow(rn.box);
  ok("benchmark_bh = null(不知道是哪一檔):標籤寫基準報酬、值「—」(na)、tooltip 換原因句、不畫線、圖例兩項",
    rowN && rowN.children[0].children[0].textContent === "基準報酬" && rowN.children[1].textContent === "—" && / na/.test(rowN.children[1].className)
    && rowN.children[0].children[1].textContent === STR.zh["bt.tip.benchmarkBhNa"]
    && !scan(rn.h.calls).some((e) => e.dash === "[4,4]") && rn.head.children.length === 2 && rn.chart.getAttribute("aria-label") === STR.zh["bt.chartAria"]);
  const rs = render(tw(noSer));
  const rowS = mrow(rs.box);
  ok("沒有 series:數字照出、正常 tooltip、不畫線、圖例兩項",
    rowS && rowS.children[1].textContent === "+61.75%" && rowS.children[0].children[1].textContent === tipOf("bt.tip.benchmarkBhAdj", "0050")
    && !scan(rs.h.calls).some((e) => e.dash === "[4,4]") && rs.head.children.length === 2);
  const ro = render({ ...base, benchmark_band: WIDE });
  const rowO = mrow(ro.box);
  ok("舊台股 / 加密 Type C(只有隨機帶):基準報酬 + 隨機投組句、照畫帶",
    rowO && rowO.children[0].children[0].textContent === "基準報酬" && rowO.children[1].textContent === "贏過 95% 隨機投組"
    && rowO.children[0].children[1].textContent === STR.zh["bt.tip.benchmarkRank"] && scan(ro.h.calls).some((e) => e.op === "fill" && e.fill === BAND_FILL));
  // Type A 有多有空,不跟單純持有比:兩個鍵(benchmark_bh、benchmark_strategy_ret_pct)都沒有就整列不出(designer typea-benchmark-tab-spec-2026-12-24 §1)
  const colOf = (box) => byCls(box, "bt-col")[0], labels = (box) => byCls(colOf(box), "bt-mrow").map((r) => r.children[0].children[0].textContent);
  const RETS = ["總報酬", "年化報酬", "年化波動率"];
  const ra = render({ "Benchmark Return [%]": 12.3, "Benchmark Sharpe Ratio": 0.7, "Total Return [%]": 50, daily_dates: dates, daily_returns: rets });
  ok("Type A:沒有基準報酬那列,報酬那組剛好三列", !mrow(ra.box) && JSON.stringify(labels(ra.box)) === JSON.stringify(RETS), JSON.stringify(labels(ra.box)));
  const rv = render({ "Total Return [%]": 50, daily_dates: dates, daily_returns: rets });
  ok("舊檔、舊版本(什麼基準都沒存):一樣不出,不畫「—」", !mrow(rv.box) && JSON.stringify(labels(rv.box)) === JSON.stringify(RETS), JSON.stringify(labels(rv.box)));
  ok("Type C 照出四列(benchmark_bh 是 null 也算)", [r, rn, ro].every((x) => labels(x.box).length === 4 && !!mrow(x.box)));
  const rx = mrow(render({ ...base, benchmark_strategy_ret_pct: null, "Benchmark Return [%]": 12.3 }).box);
  ok("隨機投組比的百分位不是數字:照出「—」、說明是隨機投組那句", rx && rx.children[0].children[0].textContent === "基準報酬" && rx.children[1].textContent === "—"
    && rx.children[0].children[1].textContent === STR.zh["bt.tip.benchmarkRank"]);
  // 加密 Type C:BTCUSDT 顯示 BTC、tooltip 是未調整那句(不寫含配息);美股 SPY 是還原價那句
  const rb = render(tw(bhOf({ kind: "BTC_bh", symbol: "BTCUSDT", adjusted: false })));
  const rowB = mrow(rb.box), btnB = rowB && rowB.children[0].children[0];
  ok("BTC:統計列標籤 BTC 持有、BTC 包 .mono、tooltip 未調整那句(沒有含配息)",
    !!btnB && btnB.textContent === "BTC 持有" && btnB.children[0].className === "mono" && btnB.children[0].textContent === "BTC"
    && rowB.children[0].children[1].textContent === tipOf("bt.tip.benchmarkBhRaw", "BTC") && !rowB.children[0].children[1].textContent.includes("配息"),
    rowB && rowB.children[0].textContent);
  ok("BTC:圖例 BTC 持有、aria 用 BTC", JSON.stringify(rb.legend()) === JSON.stringify([["bt-legend", "權益"], ["bt-legend bh", "BTC 持有"], ["bt-legend dd", "回撤"]])
    && rb.chart.getAttribute("aria-label") === "回測期間的權益曲線、BTC 持有與回撤", JSON.stringify(rb.legend()));
  const rsp = render(tw(bhOf({ kind: "SPY_bh", symbol: "SPY", adjusted: true })));
  const rowP = mrow(rsp.box);
  ok("SPY:統計列標籤 SPY 持有、tooltip 還原價那句",
    rowP && rowP.children[0].children[0].textContent === "SPY 持有" && rowP.children[0].children[1].textContent === tipOf("bt.tip.benchmarkBhAdj", "SPY")
    && JSON.stringify(rsp.legend()[1]) === JSON.stringify(["bt-legend bh", "SPY 持有"]), rowP && rowP.children[0].textContent);
  const rAs = render(tw(bhOf({ kind: "BTC_bh", symbol: "BTCUSDT", adjusted: false, as_of: "2024-04-20" })));
  const rowAs = mrow(rAs.box);
  ok("沿用上次的基準(as_of):tooltip 在原句後接「基準截至 2024-04-20」",
    rowAs && rowAs.children[0].children[1].textContent === tipOf("bt.tip.benchmarkBhRaw", "BTC") + STR.zh["bt.tip.benchmarkBhAsOf"].split("{date}").join("2024-04-20"),
    rowAs && rowAs.children[0].children[1].textContent);
  const rAsBad = render(tw(bhOf({ as_of: "<b>x</b>" })));
  ok("as_of 不是 YYYY-MM-DD:不接那句", mrow(rAsBad.box).children[0].children[1].textContent === tipOf("bt.tip.benchmarkBhAdj", "0050"));
  ok("as_of 那句兩語都有、{date} 在、zh 開頭是「基準只算到」(v029 文案密度 D7)",
    STR.zh["bt.tip.benchmarkBhAsOf"].startsWith("基準只算到 {date}") && STR.en["bt.tip.benchmarkBhAsOf"].startsWith("Benchmark runs only to {date}"));
  const k5 = ["bt.benchmarkBh", "bt.chartAriaBh", "bt.tip.benchmarkBhAdj", "bt.tip.benchmarkBhRaw", "bt.tip.benchmarkBhNa"];
  ok("五個字串兩語都有,{sym} 在該在的地方", k5.every((k) => STR.zh[k] && STR.en[k] && (k === "bt.tip.benchmarkBhNa" ? !STR.en[k].includes("{sym}") : STR.en[k].includes("{sym}") && STR.zh[k].includes("{sym}"))));
  ok("字串照定稿逐字", STR.zh["bt.benchmarkBh"] === "{sym} 持有" && STR.en["bt.benchmarkBh"] === "{sym} buy & hold"
    && STR.en["bt.chartAriaBh"] === "Equity curve, {sym} buy & hold and drawdown over the backtest period"
    && STR.zh["bt.tip.benchmarkBhNa"] === "這次回測抓不到買進持有基準的價格可比。"
    && STR.zh["bt.tip.benchmarkBhAdj"].includes("還原價") && !STR.zh["bt.tip.benchmarkBhRaw"].includes("還原")
    && STR.en["bt.tip.benchmarkBhAdj"].includes("dividend") && !STR.en["bt.tip.benchmarkBhRaw"].includes("dividend"));
  const tok = fs.readFileSync(path.join(R, "tokens.css"), "utf8");
  ok("tokens.css:--chart-band 亮 #818f97、暗 greyDark", /:root \{[\s\S]*--chart-band: #818f97;[\s\S]*\[data-theme="dark"\] \{[\s\S]*--chart-band: var\(--color-greyDark\);/.test(tok));
}

// ── 月熱圖欄寬(0.1.57 驗收 S5:900 寬時「+21%」被截成「+2…」)──
// 欄寬照最長的格字撐、放不下就橫捲;字級守 canon type 的表格數值 12px 下限
{
  const heat = (r) => all(r.box).find((x) => x.tag === "table" && x.className === "bt-heat");
  // 2024-01 有一天 +100%(單日上限,sanitizeDailyReturn):那個月的格字是 5 字(「+1xx%」),年度合計更長
  const big = render({ ...base, daily_returns: rets.map((v, i) => (i === 5 ? 1 : v)) });
  const tb = heat(big), yth = tb && all(tb).find((x) => x.tag === "th" && x.className === "yr");
  // 0.1.58 驗收:欄寬改成照量到的字寬(heatGeom),表的最小寬、列標欄、年度欄都寫成 px;harness 的假 canvas 每字 6px
  { const G = big.h.R._bt.heatGeom, corner = all(tb).find((x) => x.tag === "th" && !x.className);
    const labels = []; all(tb).forEach((x) => { if (x.tag === "td" && x.className === "" && x.text) labels.push(x.text); });
    const ylabels = all(tb).filter((x) => x.tag === "td" && x.className === "yr" && x.text).map((x) => x.text);
    const g = G(labels, ylabels, ["2024"], (z) => z.length * 6);
    ok("表的最小寬、列標欄、年度欄 = heatGeom 量到的 px(不再是 ch 估寬、不再有 460 地板)", !!tb && tb.style.minWidth === g.table + "px" && corner && corner.style.width === g.head + "px"
      && yth && yth.style.width === g.yr + "px" && !/ch\b|max\(/.test(tb.style.minWidth), [tb && tb.style.minWidth, g]); }
  // 寬度情境(視窗寬 → 中欄 frame 的內容寬,0.1.58 驗收量到:1280 → 542−32 = 510;1024 → 446−32 = 414;900 → 350−32 = 318)。
  // 字寬照 12px 系統字估:數字與 +／− 7.6、% 10.3、漢字 12;粗體 ×1.06
  { const G = big.h.R._bt.heatGeom;
    const cw = (ch) => (/[0-9+−-]/.test(ch) ? 7.6 : ch === "%" ? 10.3 : /[\u3400-\u9fff]/.test(ch) ? 12 : 7);
    const M = (z, weight) => Array.from(z).reduce((a, ch) => a + cw(ch), 0) * (weight >= 700 ? 1.06 : 1);
    // Wei 11-20:格子不帶「%」(單位寫在標題「月報酬（%）」),省下的字寬留給左右各 2px 的內距
    const typical = ["+21", "−20", "+8", "−3", "+12", "", "+1", "−9", "+15", "−11", "+4", "−18"], g2 = G(typical, ["−21"], ["2025"], M);
    ok("1280:兩位數的月報酬整年放得下(表最小寬 ≤ 510),不橫捲", g2.table <= 510, JSON.stringify(g2));
    ok("每一欄都 ≥ 該欄最長的字＋左右各 2px 內距(不截字、不貼邊):月欄 ≥「−20」、全年欄 ≥ 粗體「−21」與「全年」,同一條規則;列標欄 ≥「2025」",
      g2.col >= M("−00", 400) + 4 && g2.yr >= M("−00", 700) + 4 && g2.yr >= M("全年", 500) + 4 && g2.head >= M("0000", 500), JSON.stringify(g2));
    const g3 = G(typical.concat(["+128"]), ["+172"], ["2025"], M);
    ok("三位數月報酬(+128):欄跟著變寬、仍留內距;1024 這種窄寬度改成橫捲(表 > 414)", g3.col >= M("+000", 400) + 4 && g3.col > g2.col && g3.table > 414, JSON.stringify(g3));
    { const F = big.h.R._bt.fmtHeat, src = fs.readFileSync(path.join(R, "report-backtest.js"), "utf8");
      ok("格子的字:帶號整數、不帶「%」(0 不帶號);title 照舊是帶 % 的完整數字;標題「月報酬（%）」／「Monthly returns (%)」",
        F(21.4) === "+21" && F(-20.2) === "\u221220" && F(0.2) === "0" && !/%/.test(F(5)) && /td\.title = fmtSignedPct\(v\);/.test(src)
        && STR.zh["bt.monthly"] === "月報酬（%）" && STR.en["bt.monthly"] === "Monthly returns (%)"); }
    // 設計稽核 0158 M5:各欄用原值、整張表最後才取一次整(各欄各自進位會多算,1280 量到多 1px 就要捲)
    ok("表寬 = 各欄原值相加後只取一次整(不是各欄各自進位)", g2.table === Math.ceil(g2.head + 4 + 12 * g2.col + g2.yr + 30) && g2.table < Math.ceil(g2.head) + 4 + 12 * Math.ceil(g2.col) + Math.ceil(g2.yr) + 30 + 1, JSON.stringify(g2));
    ok("量法:數字一律換成「0」量(tabular-nums)、字級 12px", /replace\(\/\[0-9\]\/g, "0"\)/.test(fs.readFileSync(path.join(R, "report-backtest.js"), "utf8")) && /HEAT_FONT_PX = 12/.test(fs.readFileSync(path.join(R, "report-backtest.js"), "utf8"))); }
  { const src = fs.readFileSync(path.join(R, "report-backtest.js"), "utf8");
    // 設計稽核 0158 S7:en 1024 量到表比 frame 寬 1px(scrollWidth 447／clientWidth 446)→ Windows 冒出只捲 1px 的捲軸。
    // 差 8px 以內收回 frame 寬(min-width 100%),超過才捲到最右;不會有「只捲幾個像素」的情況
    { const H = big.h.R._bt.heatFit;
      ok("heatFit:不超出 → none;en 1024 差 1px、差 8px(Windows 字寬再寬一點)→ fit;差 9px 以上 → scroll(真的捲)",
        H(446, 446) === "none" && H(440, 446) === "none" && H(447, 446) === "fit" && H(454, 446) === "fit" && H(455, 446) === "scroll" && H(612, 542) === "scroll", [H(447, 446), H(455, 446)]);
      ok("fit 時把表的最小寬降成「量到的寬 − 8px」(固定像素,不是 100%);scroll 時一開始捲到最右(最新月份貼在全年欄左邊)",
        /if \(how === "fit"\) table\.style\.minWidth = heatSnapMin\(g\.table\) \+ "px";\n\s*else if \(how === "scroll"\) frame\.scrollLeft = frame\.scrollWidth;/.test(src)
        && /const HEAT_SNAP_PX = 8;/.test(src) && !/minWidth = "100%"/.test(src)); }
    // 稽核 0158:收回之後再把中欄拖窄——表要有下限、照樣出捲軸,月欄不能縮到比字窄(數字相撞、12 月鑽到全年欄底下)。
    // 模型:fixed layout 的表寬 = max(最小寬, frame 內容寬);月欄 = (表寬 − 列標欄 − 4 − 全年欄 − 30) / 12
    { const G = big.h.R._bt.heatGeom, S = big.h.R._bt.heatSnapMin, H = big.h.R._bt.heatFit;
      const cw = (ch) => (/[0-9+−-]/.test(ch) ? 7.6 : /[\u3400-\u9fff]/.test(ch) ? 12 : 7), M = (z, wt) => Array.from(z).reduce((a, ch) => a + cw(ch), 0) * (wt >= 700 ? 1.06 : 1);
      const g = G(["+21", "−20", "+8", "−3", "+12", "", "+1", "−9", "+15", "−11", "+4", "−18"], ["−21"], ["2025"], M);
      const frame0 = g.table - 1;   // 差 1px(en 1024 那種)
      const min = H(g.table, frame0) === "fit" ? S(g.table) : g.table;
      const colAt = (W) => (Math.max(min, W) - g.head - 4 - g.yr - 30) / 12;
      ok("收回後當下:表寬 ≤ frame,不捲", Math.max(min, frame0) <= frame0 + 0.5 && min === g.table - 8, JSON.stringify({ min, frame0 }));
      const frame1 = frame0 - 60;   // 之後中欄被拖窄 60px
      ok("收回後再拖窄 60px:表寬停在下限、比 frame 寬 → 出捲軸(真的捲,不是幾個像素)", Math.max(min, frame1) - frame1 > 8, Math.max(min, frame1) - frame1);
      ok("…月欄寬停在下限:≥ 量到的欄寬 − 1px,而且 ≥ 最長的字(不相撞、12 月不鑽到全年欄底下)", colAt(frame1) >= g.col - 1 && colAt(frame1) >= M("−00", 400) && colAt(frame1) === colAt(frame0 - 400), [colAt(frame1), g.col]); }
  }
  // 設計稽核 0158 S4:最小視窗 1024 時表比 frame 寬,年度欄釘在右邊;熱色疊在不透明的底上,捲過去的月份不透出來
  { const yrTd = all(tb).find((x) => x.tag === "td" && x.className === "yr" && x.text);
    ok("年度格的底:熱色疊在 var(--bg-body) 上(linear-gradient 兩層)", !!yrTd && /^linear-gradient\((.+), \1\), var\(--bg-body\)$/.test(yrTd.style.background), yrTd && yrTd.style.background); }
  const css = fs.readFileSync(path.join(R, "report-backtest.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  const heatRules = [...css.matchAll(/(^|\n)(\.bt-heat[^{]*)\{([^}]*)\}/g)];
  { const yr = (heatRules.find((m) => m[2].trim() === ".bt-heat .yr") || [])[3] || "";
    ok("年度欄 sticky right 0、z-index 1、box-shadow 左補格距右補 frame 內距;表頭年度格底是 --bg-body", /position: sticky;/.test(yr) && /right: 0;/.test(yr) && /z-index: 1;/.test(yr)
      && /calc\(var\(--space-2\) \* -1\) 0 0 var\(--bg-body\)/.test(yr) && /calc\(var\(--space-16\) \+ var\(--space-4\)\) 0 0 var\(--bg-body\)/.test(yr)
      && heatRules.some((m) => /th\.yr/.test(m[2]) && /background: var\(--bg-body\);/.test(m[3])), yr); }
  { const td = (heatRules.find((m) => m[2].trim() === ".bt-heat td") || [])[3] || "";
    ok("月格不用「…」截字:overflow visible、沒有 text-overflow ellipsis;左右內距 --space-2(數字不貼色塊邊)", /overflow: visible;/.test(td) && !/text-overflow/.test(td) && /padding: 0 var\(--space-2\);/.test(td), td); }
  { const th = (heatRules.find((m) => m[2].trim() === ".bt-heat th") || [])[3] || "", sticky = (heatRules.find((m) => /\.bt-heat tbody th,/.test(m[2])) || [])[3] || "";
    ok("表頭格內距歸零(瀏覽器預設 1px 會讓表比算的寬,M5);年份欄陰影第一層只蓋 2px 格距(S6,不蓋第一個月格的圓角)", /padding: 0;/.test(th)
      && /var\(--space-2\) 0 0 var\(--bg-body\)/.test(sticky) && !/var\(--space-4\) 0 0 var\(--bg-body\)/.test(sticky), [th, sticky]); }
  ok("熱圖字級:table 12px,th／td 不再寫比 12 小的字", /font-size: 12px;/.test((heatRules.find((m) => m[2].trim() === ".bt-heat") || [])[3] || "")
    && heatRules.every((m) => !/font-size: (\d|1[01])px/.test(m[3])), heatRules.map((m) => m[2].trim() + " " + (m[3].match(/font-size: [^;]+/) || [""])[0]).join(";"));
}

// canvas 字 12px、數字讀 --font-mono(canon type.md canvas):左邊界跟著最寬的刻度字走;權益刻度太擠時線與字都不畫,1× 一定留
// 每張圖各畫一段(開頭都 clearRect);hline = moveTo(padL, y) 緊接 lineTo(W − padR, y)
const segs = (calls) => { const out = []; calls.forEach((c) => { if (c[0] === "clearRect") out.push([]); if (out.length) out[out.length - 1].push(c); }); return out; };
const withFont = (seg) => { let f = null; return seg.map((c) => { if (c[0] === "=font") f = c[1]; return { c, f }; }); };
const hlines = (seg, x0, x1) => seg.filter((c, i) => c[0] === "moveTo" && c[1] === x0 && seg[i + 1] && seg[i + 1][0] === "lineTo" && seg[i + 1][1] === x1 && seg[i + 1][2] === c[2]).map((c) => c[2]);
{
  const deepRets = dates.map((_, i) => (i === 0 ? 0 : i === 100 ? -0.96 : 0.05 + 0.12 * Math.sin(i / 11)));   // 第 100 天 −96%:回撤刻度到 −100%,比固定 38 寬
  const { h } = render({ ...base, daily_returns: deepRets });
  const seg = segs(h.calls).find((g) => g.some((c) => c[0] === "fillText" && c[1] === "1×")) || [];
  const texts = withFont(seg).filter((x) => x.c[0] === "fillText");
  const labs = texts.map((x) => x.c).filter((c) => /[×%]$/.test(c[1]));
  const eq = labs.filter((c) => /×$/.test(c[1])), zero = labs.find((c) => c[1] === "0%");
  const wide = labs.reduce((m, c) => Math.max(m, c[1].length * 6), 0), padL = Math.max(38, wide + 10);
  const eqGrid = hlines(seg, padL, 600 - 10).filter((y) => zero && y < zero[3]);
  const ys = eq.map((c) => c[3]).sort((a, b) => a - b), gaps = ys.slice(1).map((y, i) => y - ys[i]);
  ok("權益圖:每個字都是 12px --font-mono(刻度與日期全是數字)", texts.length > 0 && texts.every((x) => x.f === "12px MONO"), JSON.stringify(texts.map((x) => [x.c[1], x.f])));
  ok("刻度字右對齊在 padL − 6、左緣 ≥ 0(padL 跟著最寬的字)", labs.length > 0 && labs.every((c) => c[2] === padL - 6 && c[2] - c[1].length * 6 >= 0), JSON.stringify(labs.map((c) => [c[1], c[2]])));
  ok("權益刻度字兩兩相距 ≥ 12px、1× 有畫;擠掉的刻度線也不畫(權益區格線數 = 刻度字數)", eq.some((c) => c[1] === "1×") && gaps.every((g) => g >= 12) && eqGrid.length === eq.length && !eq.some((c) => c[1] === "3×"),
    JSON.stringify({ eq: eq.map((c) => [c[1], Math.round(c[3])]), eqGrid: eqGrid.length }));
}
{ // 1× 被擠到:先跌到 0.4× 再漲到 10⁵×,0.5×、1×、2× 彼此不到 12px → 留 1×、兩邊的省略
  const rets = dates.map((_, i) => (i === 0 ? 0 : i <= 30 ? Math.pow(0.4, 1 / 30) - 1 : Math.pow(1e5 / 0.4, 1 / (N - 31)) - 1));
  const { h } = render({ ...base, daily_returns: rets });
  const seg = segs(h.calls).find((g) => g.some((c) => c[0] === "fillText" && /×$/.test(c[1]))) || [];
  const eq = seg.filter((c) => c[0] === "fillText" && /×$/.test(c[1])).map((c) => c[1]);
  ok("1× 跟 0.5×、2× 擠在一起時留 1×,另外兩個省略", eq.includes("1×") && !eq.includes("0.5×") && !eq.includes("2×"), eq.join(" "));
}
{ // MCPT 分佈圖:字 12px;次數刻度 mono、單位與實際值標籤與 Sharpe 是字讀 sans;左邊界放得下五位數次數;單位與實際值標籤上下隔開
  const counts = Array.from({ length: 30 }, (_, i) => (i === 14 ? 12000 : 200 + i));
  const edges = Array.from({ length: 31 }, (_, i) => -1.5 + i * 0.1);
  const { h } = render({ ...base, "MCPT p-value": 0.012, "MCPT Permutations": 20000, "MCPT Distribution": { edges, counts, actual: 0.7 } });
  const seg = segs(h.calls).find((g) => g.some((c) => c[0] === "fillText" && c[1] === "次")) || [];
  const texts = withFont(seg).filter((x) => x.c[0] === "fillText");
  const num = texts.filter((x) => /^[−\d.]+$/.test(x.c[1])), word = texts.filter((x) => !/^[−\d.]+$/.test(x.c[1]));
  const unit = texts.find((x) => x.c[1] === "次"), act = texts.find((x) => /^實際 Sharpe/.test(x.c[1]));
  const yLabs = num.filter((x) => x.c[2] === num[0].c[2] && /^\d+$/.test(x.c[1])).map((x) => x.c), widest = yLabs.reduce((m, c) => Math.max(m, c[1].length * 6), 0);
  ok("MCPT:數字 12px --font-mono、單位/實際值/Sharpe 12px --font-sans", num.length > 4 && num.every((x) => x.f === "12px MONO") && word.length === 3 && word.every((x) => x.f === "12px SANS"),
    JSON.stringify(texts.map((x) => [x.c[1], x.f])));
  ok("MCPT:次數刻度右對齊在 padL − 6、左緣 ≥ 0(五位數次數放得下)", yLabs.some((c) => c[1].length >= 5) && yLabs.every((c) => c[2] === Math.max(38, widest + 10) - 6 && c[2] - c[1].length * 6 >= 0), JSON.stringify(yLabs.map((c) => [c[1], c[2]])));
  ok("MCPT:單位基線 ≥ 字級(字頂不切)、實際值標籤基線比單位低 ≥ 16(一個字高加 4)", !!unit && !!act && unit.c[3] >= 12 && act.c[3] - unit.c[3] >= 16, JSON.stringify([unit && unit.c[3], act && act.c[3]]));
}

console.log(red ? "\n" + red + " FAILED" : "\nALL PASS");
process.exit(red ? 1 : 0);
