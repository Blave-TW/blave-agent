/* window.BlaveReport.renderBacktest(container, stats) — 報告頁「回測」分頁。
 *
 * 移植自雲端工作頁(web/.../agent/workspace.html 的 buildBtMeta / buildEquity /
 * renderBtChart / buildBtHeatmap),視覺語言照抄、不自創。差別只有一個:雲端的 bt
 * 經 api 轉過一手,這裡直接吃機器上的 stats.json,所以**每個欄位都當成可能不在**
 * ——Type C(投資組合)的形狀跟 Type A 不同,缺了就那一塊不畫,不丟例外。
 *
 * stats.json 是 agent 寫出來的檔,不是我們的程式寫的:一律型別檢查後才用,
 * 文字只進 textContent。
 */
(function () {
  "use strict";

  const MINUS = "−"; // canon › Copy:負號用 U+2212,不用連字號(寬度跟 + 對不齊)
  const DASH = "—";  // 缺值

  const isNum = (v) => typeof v === "number" && isFinite(v);

  // ---------------------------------------------------------------- 純計算

  /* 單日報酬超過 ±100% 不是行情,是髒資料。留著它會把累乘炸掉、連帶把圖的
   * 刻度拉到看不見正常區段,所以當 0(雲端同一條規則)。 */
  function sanitizeDailyReturn(r) {
    return isNum(r) && Math.abs(r) <= 1 ? r : 0;
  }

  /* 權益與回撤一次算完:兩條線必須出自同一個累乘、同一組索引,
   * 畫在共用時間軸上才不可能錯位。equity 以 100 起算,drawdown 是 ≤0 的百分比。 */
  function buildSeries(stats) {
    const dates = Array.isArray(stats && stats.daily_dates) ? stats.daily_dates : [];
    const rets = Array.isArray(stats && stats.daily_returns) ? stats.daily_returns : [];
    const n = Math.min(dates.length, rets.length);
    const out = { dates: [], equity: [], drawdown: [], band: null, bh: null };
    // 帶與買進持有基準線跟權益走同一組索引:跳過的日期它們也跳過,第 i 點才會是同一天
    const raw = readBand(stats);
    const band = raw ? { p5: [], p50: [], p95: [] } : null;
    const rawBh = readBh(stats);
    const bh = rawBh ? [] : null;
    out.bhSym = rawBh ? bhSym(stats) : null;
    let cum = 1;
    let peak = 1;
    for (let i = 0; i < n; i++) {
      cum *= 1 + sanitizeDailyReturn(rets[i]);
      if (cum > peak) peak = cum;
      if (typeof dates[i] !== "string") continue; // 報酬照樣累進去,只是這天不落點
      out.dates.push(dates[i]);
      out.equity.push(100 * cum);
      out.drawdown.push(100 * (cum / peak - 1));
      if (band) { band.p5.push(raw.p5[i]); band.p50.push(raw.p50[i]); band.p95.push(raw.p95[i]); }
      if (bh) bh.push(rawBh[i]);
    }
    out.band = band;
    out.bh = bh;
    return out;
  }

  /* 月報酬 = 當月 (1+r) 累乘 − 1。回傳 { "YYYY-MM": pct },沒有任何合法日期回 null。
   * 雲端版另外要求「至少一個完整月」才畫;桌面版的回測常常只跑幾週,
   * 那條閘門會讓熱圖整塊消失,所以這裡只要求有資料。 */
  function buildMonthly(stats) {
    const dates = Array.isArray(stats && stats.daily_dates) ? stats.daily_dates : [];
    const rets = Array.isArray(stats && stats.daily_returns) ? stats.daily_returns : [];
    const n = Math.min(dates.length, rets.length);
    const growth = {};
    let any = false;
    for (let i = 0; i < n; i++) {
      const d = dates[i];
      if (typeof d !== "string" || !/^\d{4}-(0[1-9]|1[0-2])-\d{2}/.test(d)) continue;
      const ym = d.slice(0, 7);
      if (!(ym in growth)) growth[ym] = 1;
      growth[ym] *= 1 + sanitizeDailyReturn(rets[i]);
      any = true;
    }
    if (!any) return null;
    const out = {};
    Object.keys(growth).forEach(function (ym) { out[ym] = 100 * (growth[ym] - 1); });
    return out;
  }

  /* 年度合計 = 把該年「有資料的月」複利起來。缺的月跳過、不當 0——
   * 當 0 在數學上一樣,但語意上是在宣稱那個月有交易而且打平。 */
  function buildYearly(monthly) {
    const g = {};
    Object.keys(monthly).forEach(function (ym) {
      const y = ym.slice(0, 4);
      g[y] = (y in g ? g[y] : 1) * (1 + monthly[ym] / 100);
    });
    const out = {};
    Object.keys(g).forEach(function (y) { out[y] = 100 * (g[y] - 1); });
    return out;
  }

  /* 以下三個 stats.json 沒有,照雲端工作頁的算法由 daily_returns 推(不自己挑常數):
   * 日序列是 calendar-daily(非交易日補 0),所以年化一律 365,不分商品。 */

  // 日勝率:分母只算報酬 ≠ 0 的天——持平與空倉日不算輸贏,算進去會把低頻策略的勝率壓到沒意義
  function dailyWinRate(rets) {
    if (!Array.isArray(rets)) return null;
    let wins = 0, nonzero = 0;
    for (let i = 0; i < rets.length; i++) {
      if (!isNum(rets[i])) continue;
      if (rets[i] > 0) wins++;
      if (rets[i] !== 0) nonzero++;
    }
    return nonzero ? (100 * wins) / nonzero : null;
  }

  // 年化波動率:樣本標準差(ddof=1)× √365;不到 30 個點的標準差不值得印出來
  function annualVol(rets) {
    if (!Array.isArray(rets)) return null;
    const xs = rets.filter(isNum);
    const n = xs.length;
    if (n < 30) return null;
    let mean = 0;
    for (let i = 0; i < n; i++) mean += xs[i];
    mean /= n;
    let ss = 0;
    for (let i = 0; i < n; i++) ss += (xs[i] - mean) * (xs[i] - mean);
    return Math.sqrt(ss / (n - 1)) * Math.sqrt(365) * 100;
  }

  // 用正則拆年月日再 Date.UTC:new Date("YYYY-MM-DD") 的時區解讀會讓天數差一天
  function parseDay(s) {
    const m = typeof s === "string" && /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null;
  }

  /* 年化報酬:Type C 的 stats 自帶 `Ann. Return [%]` 就用它;Type A 沒有,
   * 由總報酬與回測天數推——(1 + 總報酬)^(365.25/天數) − 1,同 lib compute_stats(成交測試「現行」那列)。
   * 起點取 daily_dates 第一天(資料真正開始那天):Type A 的 start 是設定的 START,標的晚上市時早於第一根 K,
   * 拿它算會把沒資料的日子也攤進去、年化偏低(QA 0158 P2-2)。沒有 daily_dates 才用 start;
   * 算不出天數退回 daily_dates 的筆數。總報酬 ≤ −100% 時底數不為正,回 null。 */
  function annualReturn(stats) {
    const given = stats["Ann. Return [%]"];
    if (isNum(given)) return given;
    const tr = stats["Total Return [%]"];
    if (!isNum(tr)) return null;
    const d0 = Array.isArray(stats.daily_dates) && stats.daily_dates.length ? parseDay(stats.daily_dates[0]) : null;
    const s = d0 !== null ? d0 : parseDay(stats.start), e = parseDay(stats.end);
    let days = s !== null && e !== null ? Math.round((e - s) / 86400000) : null;
    if (!(days > 0)) days = Array.isArray(stats.daily_dates) ? stats.daily_dates.length : 0;
    const base = 1 + tr / 100;
    if (!(days > 0) || !(base > 0)) return null;
    const ann = (Math.pow(base, 365.25 / days) - 1) * 100;
    return isFinite(ann) ? ann : null;
  }

  /* MCPT 兩欄都在且合理才算有跑。沒跑的策略整列不出現(雲端同):
   * 「—」的意思是該有而沒有,而 MCPT 是選跑的檢定,沒跑不是缺值。 */
  function readMcpt(stats) {
    const p = stats && stats["MCPT p-value"];
    if (!isNum(p) || p < 0 || p > 1) return null;
    const n = stats["MCPT Permutations"];
    // 策略版本只存 p(canon strategy-versions §4):時光機餵進來的 stats 帶 __noPerm,p 照出、次數換不帶 n 的句子
    if (!Number.isInteger(n) || n < 1) return stats.__noPerm === true ? { p: p, n: null } : null;
    return { p: p, n: n };
  }

  /* "MCPT Distribution":{edges[k+1] 遞增, counts[k] 非負整數, actual}。任何一項不合
   * 就整塊不畫——舊回測沒這欄也走這裡。bin 上限是防 agent 寫出幾萬個 bin 把畫面拖死。 */
  const MCPT_MAX_BINS = 200;
  function readMcptDist(stats) {
    const d = stats && stats["MCPT Distribution"];
    if (!d || typeof d !== "object") return null;
    const edges = d.edges, counts = d.counts;
    if (!Array.isArray(edges) || !Array.isArray(counts)) return null;
    if (counts.length < 1 || counts.length > MCPT_MAX_BINS || edges.length !== counts.length + 1) return null;
    if (!isNum(d.actual)) return null;
    for (let i = 0; i < edges.length; i++) {
      if (!isNum(edges[i]) || (i > 0 && edges[i] <= edges[i - 1])) return null;
    }
    for (let i = 0; i < counts.length; i++) {
      if (!Number.isInteger(counts[i]) || counts[i] < 0) return null;
    }
    return { edges: edges, counts: counts, actual: d.actual };
  }

  /* Type C 的隨機投組範圍帶:五條都要是跟 daily_dates 等長的正數陣列,任一條不合整組不要——
   * 半套的帶會畫出一段斷掉的灰。值是權益倍數(1.0 起),×100 對齊 buildSeries 的 100 起算。
   * 回傳的仍以 daily_dates 為索引;對到圖上的哪一天由 buildSeries 決定。 */
  const BAND_KEYS = ["p5", "p25", "p50", "p75", "p95"];
  function readBand(stats) {
    if (hasBh(stats)) return null; // 台股／加密／美股 Type C 改比買進持有,有這個鍵就不讀隨機帶
    const b = stats && stats.benchmark_band;
    const dates = stats && stats.daily_dates;
    if (!b || typeof b !== "object" || !Array.isArray(dates)) return null;
    const out = {};
    for (let k = 0; k < BAND_KEYS.length; k++) {
      const a = b[BAND_KEYS[k]];
      if (!Array.isArray(a) || a.length !== dates.length) return null;
      for (let i = 0; i < a.length; i++) if (!isNum(a[i]) || a[i] <= 0) return null;
      out[BAND_KEYS[k]] = a.map(function (v) { return v * 100; });
    }
    return out;
  }

  /* 台股／加密／美股 Type C 的基準是單一標的買進持有(0050、BTCUSDT、SPY):只看鍵在不在——
   * 值是 null(抓不到基準)也是新版,不能退回隨機投組那套。series 同 readBand 的契約(倍數、
   * 與 daily_dates 等長、全為正),不合就不畫線,統計列的數字照出。 */
  function hasBh(stats) {
    return !!stats && typeof stats === "object" && "benchmark_bh" in stats;
  }
  // 畫面上的代號:BTCUSDT 寫 BTC;null(抓不到,不知道是哪一檔)回 null
  function bhSym(stats) {
    const b = hasBh(stats) ? stats.benchmark_bh : null;
    const s = b && typeof b === "object" && typeof b.symbol === "string" ? b.symbol.trim() : "";
    return s ? s.replace(/USDT$/, "") : null;
  }
  function readBh(stats) {
    const b = hasBh(stats) ? stats.benchmark_bh : null;
    const dates = stats && stats.daily_dates;
    if (!b || typeof b !== "object" || !Array.isArray(b.series) || !Array.isArray(dates)) return null;
    if (b.series.length !== dates.length) return null;
    for (let i = 0; i < b.series.length; i++) if (!isNum(b.series[i]) || b.series[i] <= 0) return null;
    return b.series.map(function (v) { return v * 100; });
  }

  // 軸刻度:1/2/5 × 10^k 的步距,目標 ~target 格
  function niceStep(span, target) {
    if (!(span > 0)) return 1;
    const raw = span / target;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const f = raw / mag;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * mag;
  }

  // ---------------------------------------------------------------- 格式

  function fmtSignedPct(v, dp) {
    if (!isNum(v)) return null;
    const d = dp === undefined ? 2 : dp;
    const abs = Math.abs(v).toFixed(d);
    // 四捨五入後是 0 就不帶號:「−0.00%」讀起來像虧了
    const sign = Number(abs) === 0 ? "" : v > 0 ? "+" : MINUS;
    return sign + abs + "%";
  }
  function fmtFixed(v, dp) {
    if (!isNum(v)) return null;
    const s = Math.abs(v).toFixed(dp === undefined ? 2 : dp);
    return (v < 0 && Number(s) !== 0 ? MINUS : "") + s;
  }

  // 譯文裡不翻的代號包 .mono,其餘留 sans
  function monoToken(text, tok) {
    const frag = document.createDocumentFragment();
    text.split(tok).forEach(function (part, i) {
      if (i) frag.appendChild(el("span", "mono", tok));
      if (part) frag.appendChild(document.createTextNode(part));
    });
    return frag;
  }

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  // canvas 讀不到 CSS 變數:畫的當下現讀,token 改了不必動這支
  function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }
  // 熱圖格的淡色階:token 沒有紅綠的淡階,用 token 色 + alpha 現算(雲端同做法)
  function rgbaToken(name, a) {
    const h = token(name).replace("#", "");
    if (!/^[0-9a-fA-F]{6}$/.test(h)) return "";
    const v = parseInt(h, 16);
    return "rgba(" + ((v >> 16) & 255) + "," + ((v >> 8) & 255) + "," + (v & 255) + "," + a + ")";
  }

  // ---------------------------------------------------------------- 1. meta

  function buildMeta(stats) {
    // 數值片段進 .mono;「交易成本」這種要翻譯的字留在 sans——漢字不進 mono(canon › Type)
    const parts = [];
    const mono = (text, cls) => el("span", "mono" + (cls ? " " + cls : ""), text);
    if (typeof stats.symbol === "string" && stats.symbol) {
      const symEl = mono(stats.symbol, "bt-sym");
      if (typeof trTwMetaFill === "function") trTwMetaFill(symEl, stats.symbol);   // 電腦版:台股寫名字;分享頁與 PDF 沒有名字表,留代號
      parts.push([symEl]);
    }
    if (typeof stats.interval === "string" && stats.interval) parts.push([mono(stats.interval)]);
    const start = typeof stats.start === "string" && stats.start ? stats.start : null;
    const end = typeof stats.end === "string" && stats.end ? stats.end : null;
    if (start || end) parts.push([mono((start || DASH) + " \u2192 " + (end || DASH))]);
    // 費率:讀 fee [%];舊的投資組合(Type C)stats.json 只有小數的 fee(runner 後來才補 fee [%],舊檔不會重跑)——
    // 讀不到就畫「交易成本 —」,旁邊又寫著總交易成本,兩個數字互相打臉(設計稽核 005 第 1 條)
    const fee = fmtFixed(isNum(stats["fee [%]"]) ? stats["fee [%]"] : isNum(stats.fee) ? stats.fee * 100 : null);
    // 帶說明的標籤:.mp-tip 按鈕緊接著泡泡 .tip(相鄰才會出)
    const tips = [];
    const tipped = function (label, text) {
      const id = "bt-tip-" + ++tipSeq, lab = el("button", "mp-tip", label), bubble = el("span", "tip", text);
      lab.type = "button"; lab.setAttribute("aria-describedby", id);
      bubble.id = id; bubble.setAttribute("role", "tooltip");
      tips.push([lab, bubble]);
      return [lab, bubble];
    };
    // 用戶看到「0.01%」會以為只是券商手續費:標籤掛說明,講這個比例含手續費、稅、滑價、每邊扣一次(lib/costs.py)
    if (fee !== null) parts.push(tipped(t("bt.fee"), t("bt.tip.fee", { fee: fee })).concat(mono(fee + "%")));
    // 這份回測用的是隔天早上才到的免費台指期日線(lib/runner.py 寫的):看當時用的,不看現在有沒有 Blave 資料
    if (stats.txf_daily_free === true) parts.push(tipped(t("bt.late"), t("bt.tip.late")));
    if (!parts.length) return null;
    // 每個直接子節點都是一組(.mgrp):標籤跟值綁在一起,折行只在組與組之間;組間的「·」由 CSS 畫(report-backtest.css),
    // 折到行首時被裁掉,行尾不留孤點(同 web IOS1)——不要再插獨立的分隔節點
    const meta = el("div", "bt-meta");
    parts.forEach(function (nodes) {
      const group = el("span", "mgrp");
      nodes.forEach(function (nd) { group.appendChild(nd); });
      meta.appendChild(group);
    });
    // 泡泡的定位基準是 .bt-meta 本身(report-backtest.css:那一組不定位),預設貼容器左緣,永遠在 overflow-x: clip 的範圍內。
    // 要出現的那一刻(滑過／focus)才挪到標籤上方,左右夾在容器裡;不靠排版時機
    tips.forEach(function (x) {
      const lab = x[0], tip = x[1];
      const place = function () {
        const m = meta.getBoundingClientRect(), b = lab.getBoundingClientRect();
        if (!m.width) return;
        tip.style.left = Math.max(0, Math.min(b.left - m.left, m.width - Math.min(260, m.width))) + "px";
        tip.style.bottom = (m.bottom - b.top + 6) + "px";
      };
      lab.addEventListener("mouseenter", place);
      lab.addEventListener("focus", place);
    });
    return meta;
  }

  // ---------------------------------------------------------------- 2. 三組條列

  let tipSeq = 0;

  /* tearsheet 慣例(雲端 buildBtStats 同構):報酬 / 風險 / 交易三組,左標籤右數字。
   * 總報酬是這一頁的主角,字大一階;不另外做 hero 區塊。 */
  function buildMetrics(stats) {
    const rets = Array.isArray(stats.daily_returns) ? stats.daily_returns : null;
    const pct1 = (v) => (isNum(v) ? v.toFixed(1) + "%" : null);
    // 每個指標的標籤都帶一句白話說明(Wei):定義照 lib/analysis.py 與 lib/runner.py 的算法寫,
    // 不是教科書版——例如 Omega 這裡是「賺的總和 ÷ 賠的總和」、交易次數是「部位變動的次數」。
    const tip = (v, key) => Object.assign(v, { tip: t(key) });
    const signed = (v) => ({ text: fmtSignedPct(v), tone: isNum(v) && v > 0 ? "pos" : isNum(v) && v < 0 ? "neg" : "" });
    const plain = (text) => ({ text: text, tone: "" });

    /* 基準報酬是比較對象、不是這支策略的損益,所以不上紅綠——上了會讀成
     * 「策略也賺了這麼多」。只有 Type C 有這一列:買進持有,或隨機投組的百分位。
     * 兩個鍵都沒有(Type A 有多有空,跟單純持有比不出高下;舊檔;舊版本)就整列不出。 */
    const rank = stats["benchmark_strategy_ret_pct"];
    const bhRet = hasBh(stats) && stats.benchmark_bh && typeof stats.benchmark_bh === "object" ? stats.benchmark_bh.ret_pct : null;
    const sym = bhSym(stats);
    // 「含配息」只對還原價(adjusted)成立;BTC 是未調整的永續價格,另一句
    const bhTip = !isNum(bhRet) || !sym ? "bt.tip.benchmarkBhNa"
      : stats.benchmark_bh.adjusted === false ? "bt.tip.benchmarkBhRaw" : "bt.tip.benchmarkBhAdj";
    // as_of:這次刷新抓不到基準價格、沿用上次的數字(lib/runner._previous_bh),報酬只算到那天
    const asOf = bhTip !== "bt.tip.benchmarkBhNa" && /^\d{4}-\d{2}-\d{2}$/.test(String(stats.benchmark_bh.as_of)) ? stats.benchmark_bh.as_of : "";
    const sep = typeof LANG === "string" && LANG === "zh" ? "" : " ";
    const bhTipText = t(bhTip, { sym: sym || "" }) + (asOf ? sep + t("bt.tip.benchmarkBhAsOf", { date: asOf }) : "");
    const bench = hasBh(stats) ? Object.assign(plain(fmtSignedPct(bhRet)), { tip: bhTipText })
      : "benchmark_strategy_ret_pct" in stats
        ? tip(isNum(rank) ? { text: t("bt.benchmarkRank", { n: String(Math.round(rank)) }), tone: "", prose: true } : plain(null), "bt.tip.benchmarkRank")
        : null;
    // 投組的 meta 列沒有單一標的,比較對象直接寫在標籤上;代號包 .mono(canon › Type)
    const benchLabel = sym ? monoToken(t("bt.benchmarkBh", { sym: sym }), sym) : t("bt.benchmark");

    const fees = fmtFixed(stats["Total Fees Paid [%]"]);
    const n = stats["Trades"];
    const groups = [
      [t("bt.grpReturns"), [
        [t("bt.totalReturn"), tip(Object.assign(signed(stats["Total Return [%]"]), { hero: true }), "bt.tip.totalReturn")],
        [t("bt.annReturn"), tip(signed(annualReturn(stats)), "bt.tip.annReturn")],
        ...(bench ? [[benchLabel, bench]] : []),
        [t("bt.annVol"), tip(plain(pct1(annualVol(rets))), "bt.tip.annVol")],
      ]],
      [t("bt.grpRisk"), [
        [t("bt.maxDrawdown"), tip(signed(stats["Max Drawdown [%]"]), "bt.tip.maxDrawdown")],
        [t("bt.sharpe"), tip(plain(fmtFixed(stats["Sharpe Ratio"])), "bt.tip.sharpe")],
        [t("bt.sortino"), tip(plain(fmtFixed(stats["Sortino Ratio"])), "bt.tip.sortino")],
        [t("bt.omega"), tip(plain(fmtFixed(stats["Omega Ratio"])), "bt.tip.omega")],
      ]],
      [t("bt.grpTrading"), [
        [t("bt.trades"), tip(plain(isNum(n) ? String(Math.round(n)) : null), "bt.tip.trades")],
        [t("bt.winRate"), tip(plain(pct1(dailyWinRate(rets))), "bt.tip.winRate")],
        [t("bt.totalFees"), tip(plain(fees === null ? null : fees + "%"), "bt.tip.totalFees")],
      ]],
    ];

    /* p 值單看是一個沒學過統計就讀不懂的數字,所以判讀一定要跟著它走——
     * 目前放在標籤的 tooltip(hover 與鍵盤 focus 都會出)。`sig` 留在列資料上:
     * 之後若要把「顯著 / 未達顯著」印回畫面,從這裡接,不必重寫判讀。
     * 沒過門檻不上紅:紅只留給虧損,「分不出實力或運氣」不是虧。 */
    const mcpt = readMcpt(stats);
    if (mcpt) {
      const VER = window.blaveVersions, sig = mcpt.p < VER.MCPT_ALPHA;
      // 白話講次數不講百分比:同一句裡的門檻是小數,p 換成 % 讀者對不起來。次數算不準(缺 n、n > 10,000)就不講次數
      const k = VER.mcptBeat(mcpt.p, mcpt.n);
      groups[1][1].push([t("bt.mcpt"), {
        text: VER.fmt("mcpt_p", mcpt.p),
        tone: sig ? "pos" : "",
        sig: sig,
        tip: k === null ? t(sig ? "ver.mcptTipSigNoN" : "ver.mcptTipNsNoN")
          : t(k === 0 ? "bt.mcptTipZero" : sig ? "bt.mcptTipSig" : "bt.mcptTipNs", { n: mcpt.n.toLocaleString("en-US"), k: String(k) }),
      }]);
    }

    const cols = el("div", "bt-cols");
    groups.forEach(function (g) {
      const col = el("div", "bt-col");
      col.appendChild(el("div", "bt-group", g[0]));
      g[1].forEach(function (r) {
        const v = r[1];
        const row = el("div", "bt-mrow");
        const mk = el("div", "bt-mk");
        if (v.tip) {
          // 觸發點與泡泡直接用 app.css 現成的 .mp-tip / .tip(相鄰兄弟選擇器帶顯示),不另寫一份
          const id = "bt-tip-" + ++tipSeq;
          const btn = el("button", "mp-tip", typeof r[0] === "string" ? r[0] : null);
          if (typeof r[0] !== "string") btn.appendChild(r[0]);
          btn.type = "button";
          btn.setAttribute("aria-describedby", id);
          const bubble = el("span", "tip", v.tip);
          bubble.id = id;
          bubble.setAttribute("role", "tooltip");
          mk.appendChild(btn);
          mk.appendChild(bubble);
        } else if (typeof r[0] === "string") {
          mk.textContent = r[0];
        } else {
          mk.appendChild(r[0]);
        }
        const cls = v.text === null ? " na" : (v.tone ? " " + v.tone : "") + (v.hero ? " hero" : "") + (v.prose ? " prose" : " mono");
        row.appendChild(mk);
        row.appendChild(el("div", "bt-mv" + cls, v.text === null ? DASH : v.text));
        col.appendChild(row);
      });
      cols.appendChild(col);
    });
    return cols;
  }

  // ---------------------------------------------------------------- 3. 權益 + 回撤

  const EQ_MULTS = [0.1, 0.2, 0.5, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500];
  const DD_STEPS = [0.5, 1, 2, 5, 10, 20, 25, 50];
  /* 帶在圖上最厚處不到這個像素數就不填色、只畫中位數:2px 策略線加 1.2px 虛線本身就佔掉約 4px,
   * 再薄看起來是一條粗線不是範圍。用像素不用比例——canvas 高固定,拉寬不會讓判定來回跳。 */
  const BAND_NARROW_PX = 10;

  /* 一張 canvas、上下兩區、共用同一個 xAt:兩張圖各畫各的遲早會在某個寬度差一個像素。 */
  function drawChart(canvas, series) {
    const W = canvas.clientWidth;
    const H = canvas.clientHeight;
    const n = series.equity.length;
    if (!W || !H || n < 2) return; // 分頁藏著的時候量到 0,等 ResizeObserver 再叫
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    ctx.font = "12px " + token("--font-mono");   // 刻度與日期全是數字:canon canvas 字 12px、數字讀 --font-mono

    const cLine = token("--color-primary"); // 同雲端版:權益線是這張圖唯一的品牌色
    const cDown = token("--color-red");
    const cGrid = token("--border-hairline");
    const cText = token("--ink-3");

    const band = series.band;
    const bh = series.bh;
    let min = 100, max = 100; // 100 = 損益兩平,永遠留在視野內
    for (let i = 0; i < n; i++) {
      if (series.equity[i] < min) min = series.equity[i];
      if (series.equity[i] > max) max = series.equity[i];
      // p5 / p95 也要進視野,不然寬帶被裁掉看起來像 bug
      if (band) { if (band.p5[i] < min) min = band.p5[i]; if (band.p95[i] > max) max = band.p95[i]; }
      // 買進持有基準是第二條權益曲線,不是水平參考線:被裁掉會像 bug
      if (bh) { if (bh[i] < min) min = bh[i]; if (bh[i] > max) max = bh[i]; }
    }
    if (!(min > 0) || min === max) { min = Math.max(min * 0.9, 1e-6); max = max * 1.1 || 1; }
    const eqTicks = EQ_MULTS.filter(function (m) { return m * 100 >= min && m * 100 <= max; })
      .map(function (m) { return { v: m * 100, base: m === 1, text: (m < 1 ? m.toFixed(1) : String(m)) + "×" }; });
    let minV = 0;
    for (let i = 0; i < n; i++) if (series.drawdown[i] < minV) minV = series.drawdown[i];
    if (minV === 0) minV = -1; // 全程沒回撤:留一個真刻度,不要 0/0
    const ddLo = minV * 1.06;
    let step = DD_STEPS[DD_STEPS.length - 1];
    for (let i = 0; i < DD_STEPS.length; i++) {
      if (-ddLo / DD_STEPS[i] <= 4) { step = DD_STEPS[i]; break; }
    }
    const ddTicks = [];
    for (let v = 0, k = 0; v >= ddLo - 1e-9 && k < 24; v -= step, k++) { // 24:髒資料也不會畫到當機
      const a = Math.abs(v);
      ddTicks.push({ v: v, text: v === 0 ? "0%" : MINUS + (a % 1 ? a.toFixed(1) : String(a)) + "%" });
    }
    // 左邊界 = 最寬刻度字 + 10,下限 38、上限三分之一寬(同 report-wf.js 量字的做法)
    const labelW = eqTicks.concat(ddTicks).reduce(function (w, t) { return Math.max(w, ctx.measureText(t.text).width); }, 0);
    const padL = Math.min(Math.max(38, Math.ceil(labelW) + 10), Math.floor(W / 3)), padR = 10, padT = 12, padB = 22, gap = 4;
    const plotW = W - padL - padR;
    const xAt = (i) => padL + (plotW * i) / (n - 1);
    const availH = H - padT - padB - gap;
    const ddH = Math.max(1, Math.round(availH / 3.2)); // 權益是主角,回撤條 ≤ 它的一半
    const eqH = availH - ddH;
    const eqTop = padT;
    const ddTop = eqTop + eqH + gap;

    function hline(y, dashed) {
      ctx.strokeStyle = cGrid;
      ctx.lineWidth = 1;
      ctx.setLineDash(dashed ? [3, 3] : []);
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(W - padR, y);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    function ylabel(text, y) {
      ctx.fillStyle = cText;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(text, padL - 6, y);
    }
    function path(vals, yOf) {
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        if (i === 0) ctx.moveTo(xAt(i), yOf(vals[i]));
        else ctx.lineTo(xAt(i), yOf(vals[i]));
      }
    }

    // ---- 權益(對數軸:+100% 與 −50% 在圖上等距,才不會把後段的波動誇大)----
    let lo = Math.log(min), hi = Math.log(max);
    const pad = (hi - lo) * 0.06 || 0.1;
    lo -= pad; hi += pad;
    const yEq = (v) => eqTop + eqH * (1 - (Math.log(Math.max(v, 1e-6)) - lo) / (hi - lo));
    // 對數軸的相鄰刻度(2× 與 3×)在矮圖上只差幾 px:離已畫的刻度不到一個字高,線與字都不畫(每條格線都標得出值);1× 先排、一定留
    const eqShown = [];
    eqTicks.slice().sort(function (a, b) { return (b.base ? 1 : 0) - (a.base ? 1 : 0); }).forEach(function (t) {
      const y = yEq(t.v);
      if (eqShown.some(function (y0) { return Math.abs(y - y0) < 12; })) return;
      eqShown.push(y);
      hline(y, t.base);
      ylabel(t.text, y);
    });
    let narrow = false;
    if (band) {
      let thick = 0;
      for (let i = 0; i < n; i++) thick = Math.max(thick, yEq(band.p5[i]) - yEq(band.p95[i]));
      narrow = thick < BAND_NARROW_PX;
      if (!narrow) {
        ctx.beginPath();
        for (let i = 0; i < n; i++) ctx.lineTo(xAt(i), yEq(band.p95[i]));
        for (let i = n - 1; i >= 0; i--) ctx.lineTo(xAt(i), yEq(band.p5[i]));
        ctx.closePath();
        ctx.fillStyle = rgbaToken("--chart-band", 0.55);
        ctx.fill();
      }
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = token("--color-greyMedium");
      ctx.lineWidth = 1.2;
      path(band.p50, yEq);
      ctx.stroke();
      ctx.restore();
    }
    // 買進持有基準跟隨機中位數同一套「比較基準 = 灰虛線」(兩者不會同圖);策略線照樣最後畫
    if (bh) {
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = token("--color-greyMedium");
      ctx.lineWidth = 1.2;
      path(bh, yEq);
      ctx.stroke();
      ctx.restore();
    }
    ctx.strokeStyle = cLine;
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    path(series.equity, yEq);
    ctx.stroke();

    // ---- 回撤(線性 %,0 貼上緣往下掛)----
    const yDd = (v) => ddTop + ddH * (v / ddLo);
    ddTicks.forEach(function (t) {
      hline(yDd(t.v), t.v === 0);
      ylabel(t.text, yDd(t.v));
    });
    ctx.beginPath();
    ctx.moveTo(xAt(0), yDd(0));
    for (let i = 0; i < n; i++) ctx.lineTo(xAt(i), yDd(series.drawdown[i]));
    ctx.lineTo(xAt(n - 1), yDd(0));
    ctx.closePath();
    ctx.save();
    ctx.globalAlpha = 0.18;
    ctx.fillStyle = cDown;
    ctx.fill();
    ctx.restore();
    ctx.strokeStyle = cDown;
    ctx.lineWidth = 1.5;
    path(series.drawdown, yDd);
    ctx.stroke();

    // ---- 共用時間軸:頭/中/尾;窄到三個日期會相撞時只留頭尾 ----
    const idx = W < 300 ? [0, n - 1] : [0, Math.floor((n - 1) / 2), n - 1];
    ctx.fillStyle = cText;
    ctx.textBaseline = "alphabetic";
    idx.forEach(function (i) {
      ctx.textAlign = i === 0 ? "left" : i === n - 1 ? "right" : "center";
      ctx.fillText(series.dates[i].slice(0, 10), xAt(i), H - 6);
    });
    return { narrow: narrow };
  }

  // 圖例項帶說明:沿用指標標籤的 .mp-tip / .tip(hover 與鍵盤 focus 都會出)
  function legendItem(cls, text, tip) {
    const item = el("span", "bt-legend" + (cls ? " " + cls : ""));
    if (!tip) { if (typeof text === "string") item.textContent = text; else item.appendChild(text); return item; }
    const id = "bt-tip-" + ++tipSeq;
    const btn = el("button", "mp-tip", text);
    btn.type = "button";
    btn.setAttribute("aria-describedby", id);
    const bubble = el("span", "tip", tip);
    bubble.id = id;
    bubble.setAttribute("role", "tooltip");
    item.appendChild(btn);
    item.appendChild(bubble);
    return item;
  }

  /* 收不收合要畫過才知道(看像素厚度),所以隨機那幾項由 redraw 依 drawChart 的結果換;
   * 沒有帶就永遠是「權益 / 回撤」兩項,跟加帶之前一樣。 */
  function setLegend(head, band, narrow, bh, sym) {
    head.textContent = "";
    head.appendChild(legendItem("", t("bt.equity")));
    if (band && narrow) {
      head.appendChild(legendItem("med", t("bt.legendMedian"), t("bt.tip.bandNarrow")));
    } else if (band) {
      head.appendChild(legendItem("band", t("bt.legendBand"), t("bt.tip.band")));
      head.appendChild(legendItem("med", t("bt.legendMedian")));
    }
    if (bh && sym) head.appendChild(legendItem("bh", monoToken(t("bt.benchmarkBh", { sym: sym }), sym))); // 說明只放統計列,這裡不掛 tooltip
    head.appendChild(legendItem("dd", t("bt.drawdown")));
  }

  function buildChart(series) {
    const wrap = el("div", "bt-block");
    const head = el("div", "bt-label");
    setLegend(head, null, false, series.bh, series.bhSym);
    wrap.appendChild(head);
    const frame = el("div", "bt-frame");
    const canvas = el("canvas", "bt-canvas");
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", series.bh && series.bhSym ? t("bt.chartAriaBh", { sym: series.bhSym })
      : t(series.band ? "bt.chartAriaBand" : "bt.chartAria"));
    frame.appendChild(canvas);
    wrap.appendChild(frame);
    return { node: wrap, canvas: canvas, head: head, narrow: null };
  }

  // ---------------------------------------------------------------- 4. 月報酬熱圖

  /* 深淺 = |v| / cap。月格與年度欄各用各的 cap:年度報酬天生比單月大,
   * 共用一個 cap 會把整片月格洗成同一個淡色。 */
  function heatBg(v, cap) {
    const a = cap > 0 ? Math.min(Math.abs(v) / cap, 1) : 0;
    if (a < 0.06) return "var(--surface-muted)"; // 接近 0:中性,不硬分紅綠;留成變數,換主題時格子自己跟著換
    return rgbaToken(v >= 0 ? "--color-green" : "--color-red", +(0.1 + a * 0.45).toFixed(2));
  }
  // 格子窄,印帶號整數、不帶「%」——單位寫在標題「月報酬（%）」一次(Wei 11-20:省下的字寬留給內距,1280 整年放得下又不貼邊);
  // 要兩位小數與 % 的人看 title
  function fmtHeat(v) {
    const r = Math.round(Math.abs(v));
    return (r === 0 ? "" : v > 0 ? "+" : MINUS) + r;
  }

  /* 熱圖幾何(0.1.57 驗收 S5／0.1.58 驗收):每一欄照實際量到的最長格字給寬,不估 ch——估寬會在預設 1280 寬也逼出橫捲。
   * 量法:canvas measureText,字級 12px(canon 表格數值下限)、字體取 body 的;數字一律換成「0」量(格子用 tabular-nums,
   * 每個數字寬同「0」),各欄用原值、整張表的寬最後才取一次整(各欄各自進位,12 欄最多多算 11px,1280 量到多 1px 就要捲,設計稽核 0158 M5);
   * 月格與年度格的欄寬含左右內距(HEAT_CELL_PAD),兩位數的月報酬在預設 1280 寬的中欄(內容寬約 510)放得下、字不貼邊;
   * 次像素的誤差由 CSS 的 overflow: visible 吸收,不截字。月格 400、年度格 700、表頭 500(同 CSS)。
   * 量不到(沒有 canvas)退回估寬:每字 0.75em。measure(s, weight) 給測試換量法。
   * 回 { col, yr, head, table }(px):月欄、年度欄、列標欄的內容寬(右內距 4 另加)、整張表的最小寬(含 15 道 2px 格距) */
  // HEAT_CELL_PAD:月格與年度格左右各留的內距(同 CSS .bt-heat td 的 --space-2),算進欄寬——字永遠不貼色塊邊
  const HEAT_FONT_PX = 12, HEAT_GAP = 2, HEAT_HEAD_PAD = 4, HEAT_CELL_PAD = 2;
  function heatGeom(monthLabels, yearLabels, years, measure) {
    let ctx = null;
    if (!measure) { try { ctx = document.createElement("canvas").getContext("2d"); } catch (_) { ctx = null; } }
    const fam = measure ? "" : (getComputedStyle(document.body || document.documentElement).fontFamily) || "sans-serif";
    const w = function (s, weight) {
      const z = String(s).replace(/[0-9]/g, "0");
      if (measure) return measure(z, weight);
      if (!ctx || typeof ctx.measureText !== "function") return z.length * HEAT_FONT_PX * 0.75;
      ctx.font = weight + " " + HEAT_FONT_PX + "px " + fam;
      return ctx.measureText(z).width;
    };
    const max = function (list, weight) { return list.reduce(function (m, s) { return Math.max(m, w(s, weight)); }, 0); };
    const col = Math.max(max(monthLabels, 400), w("00", 500)) + 2 * HEAT_CELL_PAD;
    const yr = Math.max(max(yearLabels, 700), w(t("bt.year"), 500)) + 2 * HEAT_CELL_PAD;
    const head = max(years, 500);
    return { col: col, yr: yr, head: head, table: Math.ceil(head + HEAT_HEAD_PAD + 12 * col + yr + 15 * HEAT_GAP) };
  }

  /* 表比 frame 寬多少才捲(設計稽核 0158 S7):差 HEAT_SNAP_PX 以內就把表的最小寬降 HEAT_SNAP_PX(heatSnapMin)、收進 frame——12 欄各縮不到 1px,
   * 只吃掉一點格內距,字不截(overflow visible);不收的話 Windows 常駐捲軸會冒出一條只捲 1–幾 px 的捲軸(en 1024 量到差 1px,
   * Windows 字寬再寬一點也落在這裡)。超過才真的捲,而且一開始捲到最右,最新月份貼在全年欄左邊。回 "none" | "fit" | "scroll" */
  const HEAT_SNAP_PX = 8;
  // 收回時的最小寬:量到的寬減 HEAT_SNAP_PX 的固定像素,不是 100%——中欄之後再拖窄,表仍有下限、照樣出捲軸,
  // 數字不會擠在一起、12 月也不會鑽到全年欄底下(稽核 0158)
  function heatSnapMin(tableW) { return Math.max(0, tableW - HEAT_SNAP_PX); }
  function heatFit(scrollW, clientW) {
    const d = scrollW - clientW;
    return !(d > 0) ? "none" : d <= HEAT_SNAP_PX ? "fit" : "scroll";
  }

  function buildHeatmap(stats) {
    const monthly = buildMonthly(stats);
    if (!monthly) return null;
    const yearly = buildYearly(monthly);
    const years = Object.keys(yearly).sort();
    let cap = 0, ycap = 0;
    Object.keys(monthly).forEach(function (k) { cap = Math.max(cap, Math.abs(monthly[k])); });
    years.forEach(function (y) { ycap = Math.max(ycap, Math.abs(yearly[y])); });
    const g = heatGeom(Object.keys(monthly).map(function (k) { return fmtHeat(monthly[k]); }), years.map(function (y) { return fmtHeat(yearly[y]); }), years);

    const wrap = el("div", "bt-block");
    wrap.appendChild(el("div", "bt-label", t("bt.monthly")));
    const frame = el("div", "bt-frame bt-heat-frame");
    const table = el("table", "bt-heat");
    // 欄寬照實際量到的最長格字(heatGeom):不夠寬就 frame 橫捲,一個數字都不截;夠寬(預設 1280 的中欄)整年放得下、不捲
    table.style.minWidth = g.table + "px";
    const thead = el("thead");
    const hr = el("tr");
    const corner = el("th");
    corner.scope = "col";
    corner.style.width = g.head + "px";
    hr.appendChild(corner);
    for (let m = 1; m <= 12; m++) {
      const th = el("th", "", (m < 10 ? "0" : "") + m);
      th.scope = "col";
      hr.appendChild(th);
    }
    const yth = el("th", "yr", t("bt.year"));
    yth.scope = "col";
    yth.style.width = g.yr + "px";
    hr.appendChild(yth);
    thead.appendChild(hr);
    table.appendChild(thead);

    const tbody = el("tbody");
    function heatCell(v, c, cls) {
      const td = el("td", cls || "");
      if (isNum(v)) {
        const bg = heatBg(v, c);
        // 年度欄是釘住的:半透明的熱色要疊在不透明的底上,底下捲過去的月份才不會透出來
        td.style.background = cls === "yr" ? "linear-gradient(" + bg + ", " + bg + "), var(--bg-body)" : bg;
        td.textContent = fmtHeat(v);
        td.title = fmtSignedPct(v);
      }
      return td;
    }
    years.forEach(function (y) {
      const tr = el("tr");
      const th = el("th", "", y);
      th.scope = "row";
      tr.appendChild(th);
      for (let m = 1; m <= 12; m++) tr.appendChild(heatCell(monthly[y + "-" + (m < 10 ? "0" : "") + m], cap));
      tr.appendChild(heatCell(yearly[y], ycap, "yr"));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    frame.appendChild(table);
    // 淡出讓開釘在右邊的年度欄(年度欄寬 + 欄距 + frame 右內距與框線):被蓋住的是年度欄左邊的月份
    wrap.appendChild(scrollFade(frame, t("bt.monthly"), function () { return g.yr + 2 + 16 + 1; }));
    // 要橫捲時一開始就捲到最右:最新的月份緊貼在釘住的年度欄左邊,不在它底下(0.1.58 驗收:11 月被年度欄壓住、12 月看不到)。
    // 年度欄是最後一欄,捲到底時它就在原位,任何月份都不會被它蓋住
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(function () {
      const how = heatFit(frame.scrollWidth, frame.clientWidth);
      if (how === "fit") table.style.minWidth = heatSnapMin(g.table) + "px";
      else if (how === "scroll") frame.scrollLeft = frame.scrollWidth;
    });
    return wrap;
  }

  // ---------------------------------------------------------------- 5. MCPT 分佈

  /* 直方圖 = 把進出場隨機打亂 N 次得到的 Sharpe 分佈;虛線 = 這支策略實際的 Sharpe。
   * 線右邊剩多少面積就是 p 值——這張圖的用處是讓人「看見」p 值,不是再給一個數字。
   * 幾何照雲端 report_blocks.js 的 histogram block(bin 間 2px 縫、線落在分佈外時延軸)。 */
  function drawMcpt(canvas, dist, labels) {
    const W = canvas.clientWidth;
    const H = canvas.clientHeight;
    if (!W || !H) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    // canon canvas 字 12px:刻度是數字讀 --font-mono;單位、實際值標籤與 Sharpe 是字(zh 有漢字,mono 沒有 CJK)讀 --font-sans,逐個標籤切
    const fMono = "12px " + token("--font-mono"), fSans = "12px " + token("--font-sans");

    const cBar = token("--color-primary"); // 單一分佈 = 一個序列,用主序列色;不用漲跌色
    /* 實際值的線用中性虛線、不用紅:p < 0.05 時線落在右尾是「好結果」,紅會被讀成虧 */
    const cRef = token("--ink-3");
    const cGrid = token("--border-hairline");
    const cText = token("--ink-3");
    const cInk = token("--ink-2");

    const n = dist.counts.length;
    let maxC = 0;
    for (let i = 0; i < n; i++) if (dist.counts[i] > maxC) maxC = dist.counts[i];
    const yStep = Math.max(1, niceStep(maxC || 1, 4)); // 次數是整數,步距不小於 1
    const yMax = Math.max(yStep, Math.ceil(maxC / yStep) * yStep);
    const yTicks = [];
    for (let c = 0, k = 0; c <= yMax + 1e-9 && k < 12; c += yStep, k++) yTicks.push(c);
    // 左邊界 = 最寬次數刻度 + 10,下限 38、上限三分之一寬(同權益圖);右邊讓出 x 軸單位的寬度:單位跟刻度同一列,不讓的話會壓到最後一個刻度(雲端 xUnitPad)
    ctx.font = fMono;
    const labelW = yTicks.reduce(function (w, c) { return Math.max(w, ctx.measureText(String(Math.round(c))).width); }, 0);
    const padL = Math.min(Math.max(38, Math.ceil(labelW) + 10), Math.floor(W / 3)), padT = 34, padB = 22;   // 34:軸頂單位(基線 12)與實際值標籤(基線 padT − 6)隔開約 4px
    ctx.font = fSans;
    const padR = 10 + Math.ceil(ctx.measureText(labels.xUnit).width) + 8;
    const lo = Math.min(dist.edges[0], dist.actual);
    const hi = Math.max(dist.edges[n], dist.actual);
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const bottom = padT + plotH;
    const xAt = (v) => padL + ((v - lo) / (hi - lo || 1)) * plotW;
    const yAt = (c) => bottom - (c / yMax) * plotH;

    // ---- y 格線 + 次數刻度;單位標在軸頂 ----
    ctx.lineWidth = 1;
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    ctx.font = fMono;
    yTicks.forEach(function (c) {
      ctx.strokeStyle = cGrid;
      ctx.beginPath();
      ctx.moveTo(padL, yAt(c));
      ctx.lineTo(W - padR, yAt(c));
      ctx.stroke();
      ctx.fillStyle = cText;
      ctx.fillText(String(Math.round(c)), padL - 6, yAt(c));
    });
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = cText;
    ctx.font = fSans;
    ctx.fillText(labels.unit, 0, 12);   // 基線 = 字級:12px 的字頂才不被畫布上緣切掉

    // ---- bars ----
    ctx.fillStyle = cBar;
    for (let i = 0; i < n; i++) {
      const bx = xAt(dist.edges[i]);
      const bw = Math.max(1, xAt(dist.edges[i + 1]) - bx - 2);
      const h = (dist.counts[i] / yMax) * plotH;
      if (h > 0) ctx.fillRect(bx, bottom - h, bw, h);
    }

    // ---- 實際值 ----
    const rx = xAt(dist.actual);
    ctx.strokeStyle = cRef;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(rx, padT);
    ctx.lineTo(rx, bottom);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = cInk;
    ctx.textBaseline = "alphabetic";
    // 標籤置中在線上,但貼邊時會伸出畫布:夾回來
    const tw = ctx.measureText(labels.actual).width;
    ctx.textAlign = "left";
    ctx.fillText(labels.actual, Math.min(Math.max(rx - tw / 2, padL), W - tw), padT - 6);

    // ---- x 刻度(Sharpe);窄欄少放幾個,不然數字相撞 ----
    const xStep = niceStep(hi - lo, W < 420 ? 4 : 7);
    const dp = xStep >= 1 ? 0 : xStep >= 0.1 ? 1 : 2;
    ctx.fillStyle = cText;
    ctx.textAlign = "center";
    ctx.font = fMono;
    for (let v = Math.ceil(lo / xStep) * xStep, k = 0; v <= hi + 1e-9 && k < 24; v += xStep, k++) {
      const r = Math.abs(v) < xStep / 1e6 ? 0 : v; // 浮點累加出來的 −0.0
      ctx.fillText((r < 0 ? MINUS : "") + Math.abs(r).toFixed(dp), xAt(r), H - 6);
    }
    ctx.textAlign = "right";
    ctx.font = fSans;
    ctx.fillText(labels.xUnit, W, H - 6);
  }

  /* 樣板裡的 {數字} 包進 .mono——數字與漢字不共用字體(雲端 fillTpl 同做法) */
  function fillMono(node, tpl, vars) {
    String(tpl).split(/(\{\w+\})/).forEach(function (part) {
      const m = /^\{(\w+)\}$/.exec(part);
      if (m && m[1] in vars) node.appendChild(el("span", "mono", vars[m[1]]));
      else if (part) node.appendChild(document.createTextNode(part));
    });
    return node;
  }

  // p 值或次數缺一,標題那句就寫不出來 → 整塊不畫(跟 MCPT 那一列同一條規矩)
  function buildMcptDist(stats) {
    const dist = readMcptDist(stats);
    const m = readMcpt(stats);
    if (!dist || !m || m.n === null) return null;
    const wrap = el("div", "bt-block");
    const head = el("div", "bt-label bt-label-prose");
    // p < 0.001 寫「p < 0.001」不寫「p = <0.001」;數字仍包在 .mono 裡
    const tiny = m.p < 0.001, VER = window.blaveVersions;
    fillMono(head, tiny ? t("bt.mcptDistTitle").replace(/=\s*\{p\}/, "< {p}") : t("bt.mcptDistTitle"),
             { n: m.n.toLocaleString("en-US"), p: tiny ? "0.001" : VER.fmt("mcpt_p", m.p) });
    wrap.appendChild(head);
    const frame = el("div", "bt-frame");
    const canvas = el("canvas", "bt-canvas bt-canvas-mcpt");
    const actual = t("bt.mcptDistActual", { v: fmtFixed(dist.actual) });
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", head.textContent + " \u00b7 " + actual);
    frame.appendChild(canvas);
    wrap.appendChild(frame);
    return { node: wrap, canvas: canvas, dist: dist,
             labels: { actual: actual, unit: t("bt.mcptDistUnit"), xUnit: "Sharpe" } };
  }

  // ---------------------------------------------------------------- 入口

  /* 上一次的 observer 綁在 container 上帶著走:換策略重畫時舊的要斷掉,
   * 不然每看一支策略就多一個 observer 在重畫已經不在畫面上的 canvas。 */
  const observers = new WeakMap();
  // 換主題:canvas 不吃 CSS 變數,每個 container 最近一次的 redraw 再跑一次(container 是固定的分頁節點,不會越積越多)
  const redraws = new Map();
  if (window.addEventListener) window.addEventListener("blave:theme", function () {
    redraws.forEach(function (fn, c) { if (c.isConnected) fn(); else redraws.delete(c); });
  });

  function renderBacktest(container, stats) {
    const prev = observers.get(container);
    if (prev) { prev.disconnect(); observers.delete(container); }
    redraws.delete(container);
    container.textContent = "";
    if (!stats || typeof stats !== "object") {
      container.appendChild(el("div", "bt-empty", t("bt.empty")));
      return;
    }
    const root = el("div", "bt");
    // 每一塊各自 try:stats.json 是 agent 寫的,一塊壞掉不該拖垮整頁
    function section(fn) {
      try {
        const node = fn();
        if (node) root.appendChild(node);
      } catch (e) {
        console.warn("[backtest]", e);
      }
    }
    section(function () { return buildMeta(stats); });
    section(function () { return buildMetrics(stats); });

    let chart = null;
    let series = null;
    section(function () {
      series = buildSeries(stats);
      if (series.equity.length < 2) return null;
      chart = buildChart(series);
      return chart.node;
    });
    section(function () { return buildHeatmap(stats); });
    let mcptChart = null;
    section(function () {
      mcptChart = buildMcptDist(stats);
      return mcptChart && mcptChart.node;
    });
    container.appendChild(root);

    if (chart || mcptChart) {
      // 兩張圖各自 try:一張畫壞不該讓另一張跟著空白
      const redraw = function () {
        if (chart) try {
          const g = drawChart(chart.canvas, series);
          // ResizeObserver 每一下都會進來;圖例只在收合狀態真的變了才重建
          if (g && series.band && g.narrow !== chart.narrow) {
            chart.narrow = g.narrow;
            setLegend(chart.head, series.band, g.narrow, series.bh, series.bhSym);
          }
        } catch (e) { console.warn("[backtest]", e); }
        if (mcptChart) try { drawMcpt(mcptChart.canvas, mcptChart.dist, mcptChart.labels); } catch (e) { console.warn("[backtest]", e); }
      };
      if (typeof ResizeObserver === "function") {
        // 觀察 container 而不是 canvas:分頁從 hidden 切回來時 container 的尺寸從 0 變回來,
        // 這一下就是第一次真正畫的時機。兩張圖共用這一個 observer
        const ro = new ResizeObserver(redraw);
        ro.observe(container);
        observers.set(container, ro);
      }
      redraws.set(container, redraw);
      redraw();
    }
  }

  /* 卡內橫捲(canon tables.md;spec p3-0160 #12):frame 包進一個定位層,右緣 24px 從透明淡到底色、不擋滑鼠;
     可捲的寬度不到 24px 不出,捲到底收掉。真的溢出時 frame 才可聚焦、是 region(左右鍵捲),名稱用分頁名。
     inset() = 淡出右緣離 frame 外框右緣的 px(月報酬熱圖要讓開釘在右邊的年度欄)。回傳包好的那一層,呼叫端拿它取代 frame 放進版面 */
  const SCROLL_FADE_PX = 24;
  function scrollFade(frame, label, inset) {
    const host = el("div", "x-fade-host"), fade = el("div", "x-fade");
    fade.setAttribute("aria-hidden", "true");
    fade.hidden = true;
    if (inset) fade.classList.add("mid");   // 不貼 frame 右緣:不跟著圓角
    host.appendChild(frame); host.appendChild(fade);
    function sync() {
      const span = frame.scrollWidth - frame.clientWidth;
      const over = span > 1;
      fade.hidden = span < SCROLL_FADE_PX || frame.scrollLeft >= span - 1;
      if (!fade.hidden) fade.style.right = (inset ? inset() : 1) + "px";
      if (over) { frame.tabIndex = 0; frame.setAttribute("role", "region"); frame.setAttribute("aria-label", label); }
      else { frame.removeAttribute("tabindex"); frame.removeAttribute("role"); frame.removeAttribute("aria-label"); }
    }
    frame.addEventListener("scroll", sync, { passive: true });
    if (typeof ResizeObserver === "function") { const ro = new ResizeObserver(sync); ro.observe(frame); if (frame.firstElementChild) ro.observe(frame.firstElementChild); }
    return host;
  }

  window.BlaveReport = window.BlaveReport || {};
  window.BlaveReport.scrollFade = scrollFade;
  window.BlaveReport.renderBacktest = renderBacktest;
  window.BlaveReport.buildMeta = buildMeta;   // 參數掃描分頁的 meta 列沿用同一行(report-robust.js 經 opts.buildMeta 拿,不直接讀這裡)
  window.BlaveReport.fmtSignedPct = fmtSignedPct;   // 聊天結果卡的年化 / 最大回撤(renderer/results.js):跟回測頁同一支格式
  window.BlaveReport.fmtFixed = fmtFixed;   // 結果卡的 Sharpe(不帶 %、不帶正號)
  // 純計算函式掛出來給一次性的核對腳本用;畫面不靠這個
  window.BlaveReport._bt = {
    heatGeom: heatGeom, fmtHeat: fmtHeat, heatFit: heatFit, heatSnapMin: heatSnapMin,
    buildSeries: buildSeries, buildMonthly: buildMonthly, buildYearly: buildYearly,
    readMcpt: readMcpt, fmtSignedPct: fmtSignedPct,
    readMcptDist: readMcptDist, readBand: readBand, readBh: readBh, annualReturn: annualReturn, annualVol: annualVol, dailyWinRate: dailyWinRate,
  };
})();
