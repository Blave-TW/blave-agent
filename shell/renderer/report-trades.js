/* window.BlaveReport.renderTrades(container, stats) — 策略報告的「進出場」分頁。
 *
 * 從雲端工作頁(web/app/main/templates/agent/workspace.html 的 renderExecChart /
 * buildPositionTracks / buildExecMarkers / buildExecList)移植,資料轉換的規則
 * 一條不改,兩邊看同一支策略才會是同一張圖。差別只有三個:
 *   1. 先畫 stats.json 的尾端,往左拉再從完整歷史分塊補(同網頁);沒有「舊策略改從 K 線源補」與自動更新那兩層。
 *   2. 顏色在建圖當下從 tokens.css 讀(LWC 吃顏色字串,讀不到 CSS 變數)。
 *   3. 沒有全螢幕鈕、blave.org 浮水印(這一版的核准範圍沒有)。
 *
 * stats.json 是機器端策略碼的產物,一律當未信任輸入逐欄防禦:缺欄位、型別不對
 * 都不能丟例外——Type C(投資組合)本來就沒有 candles / trades。 */
(function () {
  "use strict";

  // ───────────────────────── 純資料轉換(不碰 DOM,scratchpad 的 node 腳本直接驗)

  // [[ts 秒, o, h, l, c, volume], …] → LWC 的 candle 物件。LWC 要求時間嚴格遞增,
  // 亂序或重複會直接丟例外,所以排序+去重在這裡做完,不指望上游
  function sanitizeCandles(raw) {
    if (!Array.isArray(raw)) return [];
    const out = [];
    raw.forEach(function (row) {
      // 雲端版要求 6 欄;volume 這裡用不到,只要 OHLC 在就收(舊 runner 可能沒有 volume)
      if (!Array.isArray(row) || row.length < 5) return;
      const ts = row[0];
      if (!Number.isInteger(ts)) return;
      for (let i = 1; i <= 4; i++) {
        if (typeof row[i] !== "number" || !isFinite(row[i])) return;
      }
      out.push({ time: ts, open: row[1], high: row[2], low: row[3], close: row[4] });
    });
    out.sort(function (a, b) {
      return a.time - b.time;
    });
    return out.filter(function (c, i) {
      return i === 0 || c.time !== out[i - 1].time;
    });
  }

  function sanitizeTrades(raw) {
    if (!Array.isArray(raw)) return [];
    return raw
      .filter(function (tr) {
        return (
          tr &&
          typeof tr.ts === "number" &&
          isFinite(tr.ts) &&
          typeof tr.price === "number" &&
          isFinite(tr.price) &&
          tr.price > 0 &&
          typeof tr.delta === "number" &&
          isFinite(tr.delta) &&
          tr.delta !== 0 &&
          (tr.direction === "buy" || tr.direction === "sell")
        );
      })
      .sort(function (a, b) {
        return a.ts - b.ts;
      });
  }

  // 上限照雲端版:最多 4 條線(= 類別色階長度,同圖的線才保證不同色)。
  // 點數上限不照抄 20,000——那是雲端內嵌視窗的大小;這裡 candles 整包都在,
  // 指標線砍到 20,000 點會比 K 線短一截
  const MAX_PANES = 4;
  // least:一條線至少要幾點。單獨畫要兩點;往左補的一塊是接到既有的線上,一點也要
  function sanitizePanes(raw, least) {
    if (!Array.isArray(raw)) return [];
    const out = [];
    raw.forEach(function (p) {
      if (out.length >= MAX_PANES) return;
      if (!p || typeof p !== "object") return;
      if (typeof p.name !== "string" || !p.name.trim()) return;
      if (!Array.isArray(p.points)) return;
      const pts = [];
      p.points.forEach(function (pt) {
        if (!Array.isArray(pt) || pt.length < 2) return;
        if (typeof pt[0] !== "number" || !isFinite(pt[0])) return;
        if (typeof pt[1] !== "number" || !isFinite(pt[1])) return;
        pts.push({ time: pt[0], value: pt[1] });
      });
      pts.sort(function (a, b) {
        return a.time - b.time;
      });
      const dedup = pts.filter(function (c, i) {
        return i === 0 || c.time !== pts[i - 1].time;
      });
      const shapes = sanitizeShapes(p.shapes);
      if (dedup.length < (shapes ? 0 : least || 2)) return;   // 標記類那一欄只有圖形,沒有線(lib/runner _mark_pane)
      const levels = [];
      if (Array.isArray(p.levels)) {
        p.levels.forEach(function (lv) {
          if (levels.length >= 4) return;
          if (!lv || typeof lv.value !== "number" || !isFinite(lv.value)) return;
          levels.push(lv.value);
        });
      }
      const line = {
        name: p.name.trim().slice(0, 64),
        overlay: p.overlay === true,
        pane: typeof p.pane === "string" ? p.pane.trim().slice(0, 32) : "",
        points: dedup,
        levels: levels,
      };
      // 一段一段的線(lib/runner PLOT_SERIES 的 piece):每一段第一個點的時間。沒帶就是照舊的一條連續線
      if (Array.isArray(p.breaks)) line.breaks = new Set(p.breaks.filter(function (x) { return typeof x === "number" && isFinite(x); }));
      if (shapes) { line.shapes = shapes; line.breaks = line.breaks || new Set(); }
      if (shapes && FIGURES.indexOf(p.figure) >= 0) line.figure = p.figure;
      out.push(line);
    });
    return out;
  }

  // 畫線策略(lib/runner 的 shapes):每次進場時規則畫出來的整個圖形,[{ at: 進場訊號那根, lines: [[{time, value}, …], …] }],依時間排。
  // 有這一欄的線只畫這些(沒進場的那幾段不上圖);壞的一筆丟掉;空的也算有(還沒進場過,什麼都不畫)
  // 圖形叫什麼(那條線的 figure 欄):只認這幾個,字在 tr.fig.*;沒帶(舊回測)或認不得 → 「進場線」
  const FIG_KEY = "tr.fig.", MARK_KEY = "tr.mark.";   // 每一個都有字由 tests/check_shell_trades_look.js 管
  const FIGURES = ["resistance", "support", "trend", "channel", "triangle", "flag", "doubleBottom", "doubleTop", "hsBottom", "hsTop", "fib", "priorHigh", "priorLow", "mark"];
  // 上限遠高於 lib/drawings 會產的(最多 3 條線、一條 7 個點;stats.json 留 2000 筆,往左補的每塊也有自己的):超過就當沒有圖形、照原本的線畫
  const SHAPE_MAX = { shapes: 20000, lines: 8, points: 64 };
  function sanitizeShapes(raw) {
    if (!Array.isArray(raw) || raw.length > SHAPE_MAX.shapes) return null;
    if (raw.some(function (g) { return g && Array.isArray(g.lines) && (g.lines.length > SHAPE_MAX.lines || g.lines.some(function (l) { return Array.isArray(l) && l.length > SHAPE_MAX.points; })); })) return null;
    const num = function (x) { return typeof x === "number" && isFinite(x); };
    const out = [];
    raw.forEach(function (g) {
      if (!g || !num(g.at) || !Array.isArray(g.lines)) return;
      const lines = g.lines.filter(function (l) {
        return Array.isArray(l) && l.length > 1 && l.every(function (q, i) { return Array.isArray(q) && num(q[0]) && num(q[1]) && (!i || q[0] >= l[i - 1][0]); });
      }).map(function (l) { return l.map(function (q) { return { time: q[0], value: q[1] }; }); });
      if (!lines.length) return;
      const shape = { at: g.at, lines: lines };
      if (g.own === true) shape.own = true;
      if (g.off === true) shape.off = true;   // 是他畫的那一段,但線跟他畫的差到看得出來
      if (typeof g.live === "string") { shape.live = true; if (/ down$/.test(g.live)) shape.down = true; }
      out.push(shape);
    });
    out.sort(function (a, b) { return a.at - b.at; });
    return out;
  }

  // 一條線 → 幾段 [{time, value}, …],段與段之間不連。段內走直線的點只留兩端:一段畫一筆,不是一根 K 棒一筆
  function linePieces(points, breaks) {
    const out = [];
    let cur = null, from = 0;   // from:目前這條直線從 cur 的第幾個原始點起算
    points.forEach(function (p, i) {
      if (!cur || (breaks && breaks.has(p.time))) { cur = [p]; out.push(cur); from = i; return; }
      if (cur.length > 1) {
        const a = points[from], step = (points[i - 1].value - a.value) / (i - 1 - from);
        if (Math.abs(a.value + step * (i - from) - p.value) <= 2e-6 + 1e-7 * Math.abs(p.value)) { cur[cur.length - 1] = p; return; }
        from = i - 1;
      }
      cur.push(p);
    });
    return out;
  }

  // pane 分配(保序):overlay 恆疊主圖(0);帶分組 id 的同 id 進同一個子面板;
  // 其餘各開一個。Map 不是 plain object——id 是未信任字串,plain object 的查表
  // 會沿原型鏈命中 "constructor" 之類的 key
  function assignPanes(panes) {
    const byId = new Map();
    let cursor = 0;
    const index = panes.map(function (p) {
      if (p.overlay) return 0;
      if (p.pane) {
        if (!byId.has(p.pane)) byId.set(p.pane, ++cursor);
        return byId.get(p.pane);
      }
      return ++cursor;
    });
    return { index: index, subCount: cursor };
  }

  function startPosition(stats) {
    const v = stats && stats.trades_start_position;
    if (typeof v === "number" && isFinite(v)) return { value: v, known: true };
    return { value: 0, known: false };
  }

  // 每筆成交分類:開倉(0→非0)/平倉(→0)/翻向(符號改變)/其餘=調倉,
  // 並切成一段一段部位(0 → 非 0 → … → 0),點一列時圖要框住的就是「這一段」。
  // 事件後部位兩種來源不混用:每筆都帶 position 就直接採用(4dp,真平倉是字面 0);
  // 任一筆缺就整條退回 cumsum——4dp delta 的量化殘差遠大於歸零閾值,混用會讓
  // 連續權重策略永遠判不到 0
  function buildTracks(trades, start) {
    const hasPositions = trades.every(function (tr) {
      return typeof tr.position === "number" && isFinite(tr.position);
    });
    const tracks = [];
    let cur = null;
    let anyClose = false;
    // partial:這段從非 0(或未知)部位接手——進場成本不在紀錄裡,只在開新段時採用
    function push(tr, after, kind, partial) {
      if (!cur) cur = { points: [], closed: false, partial: partial };
      cur.points.push({
        ts: tr.ts,
        price: tr.price,
        direction: tr.direction,
        delta: tr.delta,
        posAfter: after,
        kind: kind,
      });
      if (after === 0) {
        anyClose = true;
        cur.closed = true;
        tracks.push(cur);
        cur = null;
      }
    }
    if (hasPositions) {
      // 起點未知(null)時開倉/翻向推不定 → 調倉;但 after === 0 必是平倉
      let prev = start.known ? start.value : null;
      trades.forEach(function (tr) {
        const after = tr.position;
        let kind;
        if (after === 0) kind = "close";
        else if (prev === null) kind = "adjust";
        else if (prev === 0) kind = "open";
        else if (prev > 0 !== after > 0) kind = "flip";
        else kind = "adjust";
        push(tr, after, kind, prev !== 0);
        prev = after;
      });
    } else {
      // 「視為 0」用相對閾值:上萬筆微調的浮點殘渣不該被當成持倉
      let scan = start.value;
      let maxAbs = Math.abs(scan);
      trades.forEach(function (tr) {
        scan += tr.delta;
        if (Math.abs(scan) > maxAbs) maxAbs = Math.abs(scan);
      });
      const eps = maxAbs > 0 ? maxAbs * 1e-6 : 1e-9;
      const isZero = function (x) {
        return Math.abs(x) <= eps;
      };
      let pos = start.value;
      trades.forEach(function (tr) {
        const before = pos;
        pos += tr.delta;
        if (isZero(pos)) pos = 0; // 收殘渣,漂移不積到下一段
        let kind;
        if (isZero(before) && pos !== 0) kind = "open";
        else if (!isZero(before) && pos === 0) kind = "close";
        else if (!isZero(before) && pos !== 0 && before > 0 !== pos > 0) kind = "flip";
        else kind = "adjust";
        push(tr, pos, kind, !isZero(before));
      });
    }
    if (cur) tracks.push(cur);
    // cumsum 路徑、起點未知、全程沒回過 0:「從 0 起算」沒被任何一次歸零驗證過,
    // 標出來的開倉/翻向很可能是截斷造出的假事件 → 全退回調倉,不編造
    if (!hasPositions && !start.known && !anyClose) {
      tracks.forEach(function (track) {
        track.points.forEach(function (p) {
          p.kind = "adjust";
        });
      });
    }
    return tracks;
  }

  // 成交時間對齊到「這根之前(含)最新一根」K 棒——marker 的 time 必須是 series
  // 裡真的存在的時間點。回測成交理論上落在棒界,但不假設
  function snapIndex(ts, candles) {
    let lo = 0;
    let hi = candles.length - 1;
    let ans = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (candles[mid].time <= ts) {
        ans = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    return ans;
  }

  // 買=K 棒下方朝上、賣=上方朝下;方向由形狀+位置承擔,顏色買賣同一個墨色
  // (雲端版拍板:綠紅箭頭疊在同色 K 棒上難讀)。第一根 K 棒之前的事件不上圖
  // ——snap 會把它們全堆到第一根,比不畫更誤導;清單照列
  // id 帶段與點的索引:同一根 K 棒常有好幾筆,按時間對不回是哪一列
  function pointId(ti, pi) {
    return "p" + ti + "_" + pi;
  }
  function buildMarkers(tracks, candles, color) {
    const out = [];
    if (!candles.length) return out;
    tracks.forEach(function (track, ti) {
      track.points.forEach(function (p, pi) {
        if (p.ts < candles[0].time) return;
        const isBuy = p.direction === "buy";
        out.push({
          time: candles[snapIndex(p.ts, candles)].time,
          position: isBuy ? "belowBar" : "aboveBar",
          color: color,
          shape: isBuy ? "arrowUp" : "arrowDown",
          size: 1,
          id: pointId(ti, pi),
        });
      });
    });
    out.sort(function (a, b) {
      return a.time - b.time;
    });
    return out;
  }

  // 倉位連線:每個部位一條線,進場點 → 出場點,中間加減碼不串(全事件串起在高頻
  // 策略上比訊號還吵)。win = 這個部位最終賺賠;未平倉不畫——還沒做完的交易沒有
  // 終點。track 是「0 → … → 0」一整段、翻向不切段,線要的卻是「一個方向的部位」,
  // 所以沿翻向點再切:舊部位的終點 = 新部位的起點 = 翻向那筆,兩條線自然相接。
  // 翻向那筆的 delta 拆兩半算損益:先把舊部位沖到 0(−before),剩下的(= posAfter)
  // 是新部位的起始成本。partial(從非 0 部位接手,進場成本不在紀錄裡)的第一個部位
  // 不畫;翻向之後起點已知,照畫。兩端落在同一根 K 棒的畫不成線段,略過;起點在
  // 第一根 K 棒之前的與 marker 同規則不上圖(snap 到首根會畫出假斜線)
  function buildSegments(tracks, candles) {
    const segs = [];
    if (!candles.length) return segs;
    function pushSeg(from, toTs, toPrice, pnl) {
      if (from.ts < candles[0].time) return;
      const t0 = candles[snapIndex(from.ts, candles)].time;
      const t1 = candles[snapIndex(toTs, candles)].time;
      if (t1 <= t0) return;
      segs.push({ t0: t0, p0: from.price, t1: t1, p1: toPrice, win: pnl >= 0 });
    }
    tracks.forEach(function (track) {
      let start = null;
      let cash = 0;
      let known = !track.partial;
      track.points.forEach(function (p) {
        const before = p.posAfter - p.delta;
        if (p.kind === "flip" || p.posAfter === 0) {
          cash += -before * p.price;
          if (start && known) pushSeg(start, p.ts, p.price, -cash);
          start = p.kind === "flip" ? p : null;
          cash = p.kind === "flip" ? p.posAfter * p.price : 0;
          known = true;
          return;
        }
        if (!start) start = p;
        cash += p.delta * p.price;
      });
    });
    return segs;
  }

  // 清單列:新的在上(使用者最想看的是最近發生什麼)
  function buildRows(tracks) {
    const rows = [];
    tracks.forEach(function (track, ti) {
      track.points.forEach(function (p, pi) {
        rows.push({ track: track, trackIdx: ti, point: p, id: pointId(ti, pi) });
      });
    });
    rows.sort(function (a, b) {
      return b.point.ts - a.point.ts;
    });
    return rows;
  }

  // 一段部位的 K 棒索引:進場 → 出場,未平倉的延伸到最後一根
  function trackSpan(track, candles) {
    let from = Infinity;
    let to = -Infinity;
    track.points.forEach(function (p) {
      const i = snapIndex(p.ts, candles);
      if (i < from) from = i;
      if (i > to) to = i;
    });
    if (!track.closed) to = candles.length - 1;
    return { from: from, to: to };
  }
  // 點一列要框住的 K 棒索引範圍:整段部位(進場→出場),未平倉的延伸到最後一根。
  // 雲端版是貼邊的 setVisibleRange;這裡兩側各留一點,不然進出場那兩根的箭頭
  // 正好壓在圖的邊緣被裁掉
  function trackBarRange(track, candles) {
    const s = trackSpan(track, candles);
    const pad = Math.max(5, Math.round((s.to - s.from) * 0.15));
    return { from: s.from - pad, to: s.to + pad };
  }

  // 點一筆要看的範圍(實機 10-18:一直在場、每天微調的策略整段就是 2021–2026,框整段等於縮到看不見):
  // 這段部位框起來不比現在的視野(viewBars 根)寬 → 照舊框整段、墊整段灰帶、同段的列一起亮;
  // 比視野寬 → 以這一筆為中心看 MIN_BARS 根、灰帶只墊這一根、清單只亮這一列
  function pickView(track, candles, ts, viewBars) {
    const whole = trackBarRange(track, candles);
    if (whole.to - whole.from <= Math.max(MIN_BARS, viewBars || 0)) {
      const s = trackSpan(track, candles);
      return { range: whole, band: s, whole: true };
    }
    const i = snapIndex(ts, candles);
    return { range: clampRange(i - MIN_BARS / 2, MIN_BARS, candles.length - 1), band: { from: i, to: i }, whole: false };
  }

  // 這段部位進場時畫的圖形;沒有(或比載進來的 K 線還早)→ null。訊號那根的下一根才成交,收盤成交的是同一根
  function shapeOf(track, panes, candles) {
    const ts = track.points[0].ts;
    if (!candles.length || track.partial || ts < candles[0].time) return null;
    const entry = snapIndex(ts, candles);
    let found = null;
    panes.forEach(function (p) {
      (p.shapes || []).forEach(function (g) {
        if (!g.live && g.at <= ts && g.at >= candles[0].time && entry - snapIndex(g.at, candles) <= 1) found = g;
      });
    });
    return found;
  }
  function shapeStart(g, candles) {
    return g.lines.reduce(function (a, l) { return Math.min(a, l[0].time < candles[0].time ? 0 : snapIndex(l[0].time, candles)); }, Infinity);
  }
  /* 每一筆的進場圖形,依時間排:[{ idx, at, from, shape, lines }](idx = tracks 的第幾筆,from = 最早的線頭)。
     同 shapeOf 的對法,只是先把圖形照「第幾根」編好:一萬筆不能逐筆掃全部圖形 */
  function pastShapes(tracks, panes, candles) {
    const at = new Map(), out = [];
    if (!candles.length) return out;
    panes.forEach(function (p) {
      (p.shapes || []).forEach(function (g) { if (!g.live && g.at >= candles[0].time) at.set(snapIndex(g.at, candles), g); });
    });
    tracks.forEach(function (track, idx) {
      const ts = track.points[0].ts;
      if (track.partial || ts < candles[0].time) return;
      const i = snapIndex(ts, candles), near = [at.get(i), at.get(i - 1)].find(function (g) { return g && g.at <= ts; });
      if (near) out.push({ idx: idx, at: ts, from: near.lines.reduce(function (m, l) { return Math.min(m, l[0].time); }, Infinity), shape: near, lines: near.lines });
    });
    return out;
  }
  // past 裡跟 [from, to] 這段時間有交集的那幾筆;span = 最長的一筆(線頭到進場),靠它不用從頭找
  function pastIn(past, span, from, to) {
    let lo = 0, hi = past.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (past[mid].at < from) lo = mid + 1;
      else hi = mid;
    }
    const out = [];
    for (let i = lo; i < past.length && past[i].at - span <= to; i++) if (past[i].from <= to) out.push(past[i]);
    return out;
  }
  // ── 有圖形的策略:一次講一筆,別筆只留淡的進場圖形與箭頭。橘線 = 為什麼進場,藍灰線 = 為什麼出場,結果寫在出場箭頭旁
  // 出場那幾條認名字(examples/drawn_line 的 PLOT_SERIES);別的線不歸這裡管
  const LEVELS = { "Exit line": "exitLine", Target: "target", Stop: "stop" };
  const isLevel = function (p) { return p.overlay && Object.prototype.hasOwnProperty.call(LEVELS, p.name); };

  // 這筆持倉期間的那條線 → 折線的點:換價位的那根接一段垂直線,最後一個價位延到出場那根。停損停利只有平的,任何變動都是換價位;出場線可以是斜的:有一邊是斜的,換線就斷開(gap = 從這點另起一筆),接起來像價格沒碰到卻跳上去。
  // 中間有幾根沒有線(收盤到過它的另一側)也斷開,不補平
  function levelPath(pane, t0, t1, candles) {
    const pts = pane.points.filter(function (p) { return p.time >= t0 && p.time <= t1; });
    if (!pts.length) return null;
    const cuts = new Set(pane.breaks);
    if (LEVELS[pane.name] !== "exitLine") pts.forEach(function (p, i) { if (i && p.value !== pts[i - 1].value) cuts.add(p.time); });
    const out = [], pieces = linePieces(pts, cuts), sloped = function (p) { return p[p.length - 1].value !== p[0].value; };
    const next = function (from, to) { return snapIndex(to, candles) - snapIndex(from, candles) <= 1; };
    pieces.forEach(function (piece, k) {
      const end = out[out.length - 1], cut = end && (sloped(pieces[k - 1]) || sloped(piece) || !next(end.time, piece[0].time));
      if (cut && pieces[k - 1].length === 1) out.push({ time: candles[snapIndex(end.time, candles) + 1].time, value: end.value });   // 只有一根的也畫一根寬
      if (end && !cut) out.push({ time: piece[0].time, value: end.value });
      out.push.apply(out, cut ? [Object.assign({ gap: true }, piece[0])].concat(piece.slice(1)) : piece);
    });
    if (out[out.length - 1].time < t1 && next(out[out.length - 1].time, t1)) out.push({ time: t1, value: out[out.length - 1].value });
    return out;
  }

  // 一筆進出場要畫的全部。a、b = 進場、出場那根(還沒出場 = 最後一根)的索引
  function tradeView(track, panes, candles) {
    const first = track.points[0], end = track.points[track.points.length - 1];
    const a = snapIndex(first.ts, candles), b = track.closed ? snapIndex(end.ts, candles) : candles.length - 1;
    const shape = shapeOf(track, panes, candles);
    const side = (track.partial ? first.posAfter - first.delta : first.posAfter) < 0 ? -1 : 1;
    const v = { track: track, a: a, b: b, closed: track.closed, entered: !track.partial && first.ts >= candles[0].time, side: side, shape: shape, figure: figureOf(panes), own: !!shape && !!shape.own,
      exited: track.closed && end.ts >= candles[0].time, start: shape ? shapeStart(shape, candles) : a, levels: [], word: track.closed ? "exit" : "open", pct: null };
    if (track.closed && !v.exited) return Object.assign(v, { word: null });   // 整筆都比載進來的 K 線早
    const px = track.closed ? end.price : candles[b].close;
    // 剛好一進一出(還沒出場 = 只有一筆進場)才講賺賠與停損停利:加碼、減碼、翻倉的頭尾兩個價格比不出這一筆賺還是賠
    const simple = !track.partial && track.points.length === (track.closed ? 2 : 1);
    if (simple) v.pct = (px / first.price - 1) * side * 100;
    const by = {};
    panes.forEach(function (p) {
      const path = isLevel(p) ? levelPath(p, candles[a].time, candles[b].time, candles) : null;
      if (path) by[LEVELS[p.name]] = { kind: LEVELS[p.name], path: path };
    });
    let hit = null;
    if (track.closed) {
      // 看出場訊號那根碰到什麼:訊號的下一根才成交;收盤成交的(圖形的 at 就是進場那根)是同一根
      const bar = candles[Math.max(a, b - (shape && snapIndex(shape.at, candles) === a ? 0 : 1))];
      const at = function (kind) { return by[kind] ? valueAt(by[kind].path, bar.time) : null; };
      const stop = at("stop"), goal = at("target"), line = at("exitLine");
      if (stop !== null && (side > 0 ? bar.low <= stop : bar.high >= stop)) hit = "stop";
      else if (goal !== null && (side > 0 ? bar.high >= goal : bar.low <= goal)) hit = "target";
      else if (line !== null && (side > 0 ? bar.close < line : bar.close > line)) hit = "exitLine";
      if (simple && hit === "target" && v.pct >= 0) v.word = "target";   // 碰到停利、下一根成交時已經跑掉而賠的,不叫停利
      else if (simple && hit === "stop" && v.pct < 0) v.word = "stop";   // 停損已經墊高、賺著出場的不叫停損
    }
    if (by.stop && by.exitLine) {   // 兩條都畫會分岔:留讓它出場的那條;還沒出場留離現價近的
      const off = function (l) { const q = l.path[l.path.length - 1]; return q.time < candles[b].time ? Infinity : Math.abs(q.value - px); };
      delete by[(track.closed ? hit === "stop" : off(by.stop) <= off(by.exitLine)) ? "exitLine" : "stop"];
    }
    v.levels = ["target", "stop", "exitLine"].filter(function (k) { return by[k]; }).map(function (k) { return by[k]; });
    return v;
  }
  function valueAt(path, time) {
    let k = 0;
    while (k < path.length - 1 && path[k + 1].time <= time) k++;
    const p = path[k], q = path[k + 1];
    return p.time > time ? null : q && q.time > p.time ? p.value + ((q.value - p.value) * (time - p.time)) / (q.time - p.time) : p.value;
  }
  // 還沒突破的圖形(live):只有圖形與它的名字;那就是用戶畫的那一段。規則用過、沒進場就換掉的,停在它最後那根再過去一點
  function liveView(g, panes, candles) {
    const last = Math.min(candles.length - 1, snapIndex(g.at, candles) + PAST_TAIL);
    return { live: true, track: null, a: last, b: last, closed: false, entered: false, exited: false, side: g.down ? -1 : 1, shape: g, figure: figureOf(panes), own: true, start: shapeStart(g, candles), levels: [], word: null, pct: null };
  }
  const PAST_TAIL = 12;   // 看得到規則換掉它之後價格往哪走
  function figureOf(panes) {
    const p = panes.find(function (x) { return x.shapes; });
    return (p && p.figure) || "none";
  }
  // 這筆畫出來的每一條線的最低與最高價:價格軸要裝得下
  function viewPrices(v) {
    let lo = Infinity, hi = -Infinity;
    (v.shape ? v.shape.lines : []).concat(v.levels.map(function (l) { return l.path; })).forEach(function (l) {
      l.forEach(function (p) { lo = Math.min(lo, p.value); hi = Math.max(hi, p.value); });
    });
    return hi >= lo ? { minValue: lo, maxValue: hi } : null;
  }
  // 看這一筆的範圍:圖形起點往左留一點、至少 VIEW_BARS 根,出場那根右邊留 VIEW_ROOM px 給結果那幾個字;整筆都看得到。離第一根太近就補在右邊
  const VIEW_BARS = 60;
  const VIEW_ROOM = 72;
  function viewRange(v, plotWidth) {
    const w = plotWidth > VIEW_ROOM * 2 ? plotWidth : 600, start = v.shape ? v.start : v.a - 30;
    const from = Math.max(LEFT_PAD, Math.min(start - Math.max(5, Math.round((v.b - start) * 0.05)), v.b - VIEW_BARS));
    const n = Math.max(v.b - from, VIEW_BARS);
    return { from: from, to: from + n + (VIEW_ROOM * n) / (w - VIEW_ROOM) };
  }
  // 兩個範圍在畫面上是不是同一個(左右都差不到 2px):點亮著的列時用來認圖有沒有被拖走或縮放
  function sameRange(r, home, plotWidth) {
    const near = (2 * (home.to - home.from)) / plotWidth;
    return !!r && Math.abs(r.from - home.from) <= near && Math.abs(r.to - home.to) <= near;
  }
  // 圖上的箭頭:這筆的進場與出場,加上別筆的(淡、小;別筆的線見 _pastNow)。別筆落在這筆的圖形起點到出場之間的不畫,要看就點清單;
  // 停在還沒突破的圖形時沒有「這筆」,那一段裡的別筆照畫
  // 太密才收,看畫面裡平均每一個佔多寬:先收線、再收箭頭。[不到這麼寬就收, 回到這麼寬才再出現(卡在邊界上縮放不會閃)]
  const PAST_ROOM = [20, 24];   // 每一筆的圖形
  const REST_ROOM = [8, 10];   // 每一個箭頭
  function roomShown(wasOn, width, count, room) { return width / Math.max(1, count) >= room[wasOn ? 0 : 1]; }
  function inOwnSpan(v, candles, time) { return !v.live && time >= candles[v.start].time && (!v.closed || time <= candles[v.b].time); }
  function tradeMarkers(markers, tracks, v, candles, rest, colors) {
    const me = tracks.indexOf(v.track), mine = {};
    if (v.entered) mine[pointId(me, 0)] = 1;
    if (v.exited) mine[pointId(me, v.track.points.length - 1)] = 1;
    return markers.filter(function (m) { return mine[m.id] || (rest && !inOwnSpan(v, candles, m.time)); })
      .map(function (m) { return Object.assign({}, m, mine[m.id] ? { color: colors.ink, size: 1 } : { color: colors.rest, size: 0.6 }); });
  }
  // 用戶畫的那一段還沒進場、規則現在認得的圖形(live,最多一個):一打開先看它,沒有進出場箭頭,也不屬於哪一筆。
  // 最後一根才出訊號、還沒成交的那次(own)也一樣
  function liveShape(tracks, panes, candles) {
    if (!candles.length) return null;
    const last = candles[candles.length - 1].time;
    let found = null;
    panes.forEach(function (p) {
      (p.shapes || []).forEach(function (g) {
        const waiting = g.own && g.at === last && !pastShapes(tracks, panes, candles).some(function (q) { return q.shape === g; });
        if ((g.live && g.at >= candles[0].time) || waiting) found = g;
      });
    });
    return found;
  }
  // 沒有 live 的時候一打開停在哪次進場:用戶自己畫的那一段(own);規則在那裡沒進場、或還沒載到 → 最近一次有圖形的。沒有圖形的策略回 null,照 initialRange
  function openingTrack(tracks, panes, candles) {
    const all = pastShapes(tracks, panes, candles), own = all.filter(function (q) { return q.shape.own; }), q = own.length ? own[own.length - 1] : all[all.length - 1];
    return q ? tracks[q.idx] : null;
  }

  // 這段部位的損益 = Σ賣出金額 − Σ買進金額(同雲端 buildPositionTracks / finalizeOpenTrack):
  // 未平倉的用最後一根收盤價算浮動;partial 的進場成本不在紀錄裡,不給數字
  function trackPnl(track, lastClose) {
    if (track.partial) return null;
    let cash = 0;
    track.points.forEach(function (p) {
      cash += p.delta * p.price;
    });
    if (track.closed) return -cash;
    if (typeof lastClose !== "number" || !isFinite(lastClose)) return null;
    return track.points[track.points.length - 1].posAfter * lastClose - cash;
  }

  // 一打開的範圍(陣列索引),框的是「收進來的成交」,不是整段 K 線(設計稿 trades-tab-range 裁定一～三):
  //  - 名額:從最新一段往回收,收到箭頭平均間距會小於 MARK_GAP 為止。間距用「成交實際佔的寬度」算
  //    (圖寬扣掉兩側留白換成的像素),不拿全寬算。按筆數不按天數;首根 K 棒之前的點不上圖、不佔名額;
  //    最新那一段自己就裝不下(連續調倉、從不歸零)時改逐筆往回數
  //  - 左緣:最早收進來那筆再留 4%,不跨過沒收進來的那根箭頭,也不早於首根(前面的空白交給地圖)
  //  - 右緣:有未平倉部位、或尾端空檔不比成交跨度長 → 最後一根 + RIGHT_PAD(要看得到現在的價格);
  //    否則最後一筆 + 15%(早就空手的策略,箭頭才不會全擠在左緣)
  //  - 最少 MIN_BARS 根優先(稀疏策略不被放大到 K 棒太粗):不足時往兩側補(可以是小數根),不超出資料範圍
  //  - 沒有任何成交落在圖上 → 最近 MIN_BARS 根
  const MARK_GAP = 24;
  const MIN_BARS = 130;
  const RIGHT_PAD = 4; // 右緣多留幾根,未平倉部位與最後的價格不貼邊
  const LEFT_PAD = -2; // 首根左邊留一點空,首根的箭頭不被圖邊裁掉
  function rangeForCap(tracks, candles, cap) {
    const last = candles.length - 1;
    const first = candles[0].time;
    let used = 0;
    let from = null; // 收進來最早那根箭頭
    let newest = null; // 最新一根箭頭
    let older = null; // 沒收進來的最新一根箭頭
    for (let k = tracks.length - 1; k >= 0 && older === null; k--) {
      const pts = tracks[k].points.filter(function (p) {
        return p.ts >= first;
      });
      if (!pts.length) continue;
      if (newest === null) newest = snapIndex(pts[pts.length - 1].ts, candles);
      if (used + pts.length > cap) {
        if (from === null) {
          from = snapIndex(pts[pts.length - cap].ts, candles);
          older = snapIndex(pts[pts.length - cap - 1].ts, candles);
        } else {
          older = snapIndex(pts[pts.length - 1].ts, candles);
        }
        break;
      }
      used += pts.length;
      from = snapIndex(pts[0].ts, candles);
    }
    if (from === null) return null;
    const span = newest - from;
    const flat = tracks[tracks.length - 1].closed;
    const to = flat && last - newest > span ? newest + Math.max(5, Math.round(span * 0.15)) : last + RIGHT_PAD;
    let left = from - Math.max(5, Math.round((to - from) * 0.04));
    // 停在沒收進來那根與最早收進來那根的中間:兩根緊鄰時 +1 會讓最早那顆箭頭貼在圖邊被裁一半(同網頁 execFrameTrades)
    // 名額邊界剛好切在同一根 K 棒的兩筆之間(older 跟 from 同一根):分不開,留半根讓那根的箭頭不貼邊
    if (older !== null) left = older >= from ? from - 0.5 : Math.min(from, Math.max(left, older + 0.5));
    return { from: Math.max(LEFT_PAD, left), to: to, span: span };
  }
  function initialRange(tracks, candles, plotWidth) {
    const last = candles.length - 1;
    const fallback = { from: Math.max(0, last + 1 - MIN_BARS), to: last + RIGHT_PAD };
    if (last < 0 || !(plotWidth > 0)) return fallback;
    // 留白多寬要等範圍框出來才知道:先用全寬的名額框一次,用框出來的留白重算名額,
    // 名額只減不增,收斂為止
    let cap = Math.max(4, Math.floor(plotWidth / MARK_GAP));
    let r = rangeForCap(tracks, candles, cap);
    if (!r) return fallback;
    for (;;) {
      const fit = Math.max(4, Math.floor((plotWidth * r.span) / (r.to - r.from) / MARK_GAP));
      if (fit >= cap) break;
      cap = fit;
      r = rangeForCap(tracks, candles, cap);
    }
    let from = r.from;
    let to = r.to;
    const lo = LEFT_PAD;
    const hi = last + RIGHT_PAD;
    if (to - from < MIN_BARS) {
      if (hi - lo <= MIN_BARS) return { from: lo, to: hi };
      const need = MIN_BARS - (to - from);
      from -= need / 2;
      to += need / 2;
      if (from < lo) {
        to += lo - from;
        from = lo;
      }
      if (to > hi) {
        from -= to - hi;
        to = hi;
      }
    }
    return { from: from, to: to };
  }

  // 交易地圖拖曳/點擊/方向鍵後的範圍:寬度不變,夾在整段回測(含兩側留白)裡
  function clampRange(from, span, last) {
    const lo = LEFT_PAD;
    const hi = last + RIGHT_PAD;
    if (span >= hi - lo) return { from: lo, to: lo + span };
    const f = Math.min(Math.max(from, lo), hi - span);
    return { from: f, to: f + span };
  }

  // 地圖上每段部位一條:a..b 是 K 棒索引;tone 決定顏色(損益推不出來的跟未平倉同色)
  function mapBars(tracks, candles) {
    const out = [];
    if (!candles.length) return out;
    tracks.forEach(function (track) {
      if (track.points[track.points.length - 1].ts < candles[0].time) return;
      const s = trackSpan(track, candles);
      const pnl = track.pnl;
      const tone = !track.closed || typeof pnl !== "number" ? "none" : pnl >= 0 ? "win" : "loss";
      out.push({ a: s.from, b: s.to, tone: tone });
    });
    return out;
  }

  // 游標附近最近的箭頭(LWC 沒有回 hoveredObjectId 時的退路:縮到一根 K 棒不到 1px 時
  // 指不中箭頭本體)。markers 依時間排序;dxOf 回水平像素距離,隨時間單調,超過 tol 就停;
  // okOf 是垂直方向的條件
  function nearestMarker(markers, t, dxOf, okOf, tol) {
    let lo = 0;
    let hi = markers.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (markers[mid].time < t) lo = mid + 1;
      else hi = mid;
    }
    let best = null;
    let bd = tol;
    function scan(i) {
      const d = dxOf(markers[i]);
      if (!(d <= tol)) return false;
      if ((best === null || d < bd) && okOf(markers[i])) {
        bd = d;
        best = markers[i];
      }
      return true;
    }
    for (let i = lo; i < markers.length && scan(i); i++);
    for (let i = lo - 1; i >= 0 && scan(i); i--);
    return best;
  }

  // ───────────────────────── 往左補(同網頁 execWatchEarlier / execArmChunkLoader / execMergeChunks)
  // stats.json 的 candles 只有尾端 ≤ 20,000 根(5 分線約 69 天);完整歷史是 runner 的 chart/ 分塊(manifest + chunk-<id>,
  // 每塊 20,000 根、id 0 最早)。拉到離最早已載那根 EARLIER_NEAR 根以內、視窗停住 EARLIER_SETTLE_MS 才補,
  // 一次由近到遠最多 EARLIER_BATCH 塊;失敗冷卻、連續失敗到上限就停。分線(K 棒 < 5 分)最多載到 SUB5_MAX_BARS 根
  // (網頁實測 50 萬根還順,再往上筆電會卡)。數字全照網頁
  const EARLIER_NEAR = 200;
  const EARLIER_SETTLE_MS = 250;
  const EARLIER_BATCH = 6;
  const EARLIER_RETRY_MS = 5000;
  const EARLIER_MAX_FAILS = 3;
  const SUB5_MAX_BARS = 500000;

  // manifest 逐欄防禦(機器端寫的):chunk 缺 id/t0/t1 或非數字就丟;一塊都不剩 = 當沒有 manifest
  function sanitizeManifest(raw) {
    if (!raw || typeof raw !== "object" || !Array.isArray(raw.chunks)) return null;
    const chunks = [];
    raw.chunks.forEach(function (c) {
      if (!c || typeof c !== "object") return;
      if (!Number.isInteger(c.id) || c.id < 0) return;
      if (typeof c.t0 !== "number" || !isFinite(c.t0)) return;
      if (typeof c.t1 !== "number" || !isFinite(c.t1)) return;
      chunks.push({ id: c.id, t0: c.t0, t1: c.t1, bars: Number.isInteger(c.bars) && c.bars > 0 ? c.bars : 0 });
    });
    if (!chunks.length) return null;
    return { hash: typeof raw.hash === "string" ? raw.hash : "", chunks: chunks, truncated: raw.truncated === true };
  }

  // 還沒載、且含有最早已載那根之前資料的塊,由近到遠挑到根數 ≥ needBars 或到批次上限;分線另受 SUB5_MAX_BARS 限
  function pendingChunks(manifest, loaded, firstTime) {
    return manifest.chunks.filter(function (c) {
      return !loaded.has(c.id) && c.t0 < firstTime;
    });
  }
  function nextChunks(manifest, loaded, firstTime, needBars, total, sub5) {
    const cands = pendingChunks(manifest, loaded, firstTime).sort(function (a, b) {
      return b.id - a.id;
    });
    const picked = [];
    let bars = 0;
    for (let i = 0; i < cands.length && picked.length < EARLIER_BATCH; i++) {
      if (picked.length && bars >= needBars) break;
      if (picked.length && sub5 && total >= SUB5_MAX_BARS) break;
      picked.push(cands[i]);
      bars += cands[i].bars;
      total += cands[i].bars;
    }
    return picked;
  }

  // 可視左緣離最早已載那根(logical 索引 firstIdx)夠近 → 該補了
  function nearLeftEdge(rangeFrom, firstIdx) {
    return rangeFrom - firstIdx <= EARLIER_NEAR;
  }

  function sortUniqByTime(points) {
    points.sort(function (a, b) {
      return a.time - b.time;
    });
    return points.filter(function (p, i) {
      return i === 0 || p.time !== points[i - 1].time;
    });
  }

  // 一批塊 → 要接到前面的東西:candles 只取最早已載那根之前的(塊彼此不該重疊,跨塊仍排序去重);
  // panes 依 name+pane 對齊既有的線、只取那條線首點之前的點(對不上的略過,子面板結構不動);
  // trades 只收 ts 沒出現過的——同一批裡同一個 ts 的多筆照收(同一根 K 棒可以有好幾筆)
  function mergeOlder(firstTime, panes, knownTs, datas) {
    let older = [];
    const paneOlder = panes.map(function () {
      return [];
    });
    const paneBreaks = panes.map(function () {
      return [];
    });
    const paneShapes = panes.map(function () {
      return [];
    });
    const fresh = [];
    datas.forEach(function (data) {
      older = older.concat(
        sanitizeCandles(data && data.candles).filter(function (c) {
          return c.time < firstTime;
        })
      );
      sanitizePanes(data && data.panes, 1).forEach(function (p) {
        panes.forEach(function (mine, i) {
          if (mine.name !== p.name || mine.pane !== p.pane) return;
          const cut = mine.points.length ? mine.points[0].time : 0;
          paneOlder[i] = paneOlder[i].concat(
            p.points.filter(function (pt) {
              return pt.time < cut;
            })
          );
          if (p.breaks) p.breaks.forEach(function (x) { if (x < cut) paneBreaks[i].push(x); });
          if (p.shapes && mine.shapes) p.shapes.forEach(function (g) { if (!mine.shapes.length || g.at < mine.shapes[0].at) paneShapes[i].push(g); });
        });
      });
      sanitizeTrades(data && data.trades).forEach(function (tr) {
        if (!knownTs.has(tr.ts)) fresh.push(tr);
      });
    });
    return {
      older: sortUniqByTime(older),
      paneOlder: paneOlder.map(function (pts) {
        return pts.length ? sortUniqByTime(pts) : pts;
      }),
      paneBreaks: paneBreaks,
      paneShapes: paneShapes.map(function (list) {
        return list.sort(function (a, b) { return a.at - b.at; });
      }),
      trades: fresh,
    };
  }

  // 全部成交 = 補來的 ∪ stats.json 尾端(尾端為準)。起點部位:沒補到更早成交 → stats 的 trades_start_position;
  // 補到且已載到最早一塊(歷史沒被截掉)→ 從 0 起算;補了但還沒到頭 → 未知(第一筆推不定 → 調倉,同截斷語意)
  function mergedTrades(tail, tailStart, extra, fromStart) {
    if (!extra.length) return { trades: tail, start: tailStart };
    const all = extra.concat(tail).sort(function (a, b) {
      return a.ts - b.ts;
    });
    return { trades: all, start: { value: 0, known: !!fromStart } };
  }

  // 箭頭疊成一片時收起來,倉位連線照畫。量的是「可見箭頭的平均間距」(繪圖區寬 ÷ 可見箭頭數),不是 K 棒間距:
  // 多年小時線全縮時 K 棒遠不到 1px,但整段只有幾十筆的話箭頭其實分得開,那正是用戶想看全貌的時候。
  // < 4px 收、≥ 6px 才再出,中間維持原狀——卡在邊界上縮放不會一直閃
  const MARK_HIDE_GAP = 4;
  const MARK_SHOW_GAP = 6;
  function marksShown(wasOn, plotWidth, visibleCount) {
    const gap = visibleCount > 0 ? plotWidth / visibleCount : Infinity;
    return wasOn ? gap >= MARK_HIDE_GAP : gap >= MARK_SHOW_GAP;
  }
  // markers 依時間排序(buildMarkers):落在 [t0, t1] 的筆數,兩次二分
  function countMarkersIn(markers, t0, t1) {
    const lower = function (t, strict) {
      let lo = 0;
      let hi = markers.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (strict ? markers[mid].time <= t : markers[mid].time < t) lo = mid + 1;
        else hi = mid;
      }
      return lo;
    };
    return t1 < t0 ? 0 : lower(t1, true) - lower(t0, false);
  }
  // 分線上限給人看的數字:系統的精簡記數(zh 50萬、en 500K),zh 的數字與單位之間補空格(canon 中英數混排)
  function fmtBarCap(n, lang) {
    const zh = /^zh/.test(lang || "");
    const s = new Intl.NumberFormat(zh ? "zh-Hant" : "en-US", { notation: "compact" }).format(n);
    return zh ? s.replace(/(\d)(?=[^\d.,\s])/, "$1 ") : s;
  }

  // ───────────────────────── 格式

  function pad2(n) {
    return String(n).padStart(2, "0");
  }
  // canon › Copy:時間 = MM/DD HH:mm(本地時間,跟時間軸同一個時區)。
  // 回測清單常跨好幾年,只印月日會分不出是哪一年——只要有任何一筆不在今年,
  // 整張清單(與十字線)一律帶年份;全在今年才用短格式。整欄同一種格式,欄寬才齊
  // 日線以上(dateOnly)只印日期。日 K 的 ts 是「那一天的午夜」,但兩種寫法並存:UTC 午夜(加密日 K;美股與
  // fetch_twstock_price 是無時區日期,lib/runner .timestamp() 當 UTC)與台北午夜(fetch_twstock_ohlcv / fetch_twfutures_ohlcv 的
  // 1d 帶 Asia/Taipei)。固定用 UTC+8 取日期兩種都落在同一天(00:00 / 08:00);照本地時間印會多一個假的時間,UTC 以西還會退一天,
  // 純 UTC 則把台北午夜那種印成前一天
  const DAY_TZ_SHIFT = 8 * 3600;
  function fmtTime(ts, withYear, dateOnly) {
    if (dateOnly) {
      const u = new Date((ts + DAY_TZ_SHIFT) * 1000);
      const ymd = pad2(u.getUTCMonth() + 1) + "/" + pad2(u.getUTCDate());
      return withYear ? u.getUTCFullYear() + "/" + ymd : ymd;
    }
    const d = new Date(ts * 1000);
    const md = pad2(d.getMonth() + 1) + "/" + pad2(d.getDate()) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
    return withYear ? d.getFullYear() + "/" + md : md;
  }
  // 回測的 INTERVAL(stats.interval)一根 ≥ 1 天 → 進出場時間只印日期。認得 m / min / h / d / w / M(月);認不得就照舊印到分鐘
  const IVL_SEC = { m: 60, min: 60, h: 3600, d: 86400, w: 604800, M: 2592000 };
  function intervalSec(interval) {
    const m = /^(\d{1,4})\s*(min|m|h|d|w|M)$/.exec(String(interval || "").trim().replace(/[HDW]$/, (c) => c.toLowerCase()));
    return m ? Number(m[1]) * IVL_SEC[m[2]] : null;
  }
  function isDailyOrAbove(interval) {
    const sec = intervalSec(interval);
    return sec !== null && sec >= 86400;
  }
  function needsYear(trades, nowMs) {
    const y = new Date(nowMs).getFullYear();
    return trades.some(function (tr) {
      return new Date(tr.ts * 1000).getFullYear() !== y;
    });
  }
  // 價格小數位跟著量級走(同雲端版共用圖表設定的 priceFormatter),清單與右軸同一套
  function fmtPrice(v) {
    const n = Number(v);
    if (!isFinite(n)) return String(v);
    if (n >= 1000) return n.toLocaleString("en-US", { maximumFractionDigits: 2 });
    if (n >= 1) return n.toLocaleString("en-US", { maximumFractionDigits: 4 });
    if (n >= 0.01) return n.toLocaleString("en-US", { maximumFractionDigits: 6 });
    // 雲端版這一支是 Number(toPrecision(4)).toLocaleString():toLocaleString 預設最多
    // 3 位小數,0.000123 會印成 "0"。這裡直接要 4 位有效數字
    return n.toLocaleString("en-US", { maximumSignificantDigits: 4 });
  }
  // 損益金額(同雲端 fmtAmount):四捨五入到整數、不掛幣別——計價單位跟著標的走,這裡拿不到
  function fmtAmount(v) {
    return (v < 0 ? "\u2212" : "") + Math.abs(Math.round(v)).toLocaleString("en-US");
  }

  // ───────────────────────── 畫面

  // 上一次建的圖。換策略時 container 被清空重用,但 LWC 的 canvas、它內建的
  // ResizeObserver、我們等尺寸用的那顆都還活著——不先釋放就是漏
  let live = null;
  if (window.addEventListener) window.addEventListener("blave:theme", function () {
    if (live && live.retheme) live.retheme();
  });
  function dispose() {
    if (!live) return;
    if (live.cancelSized) live.cancelSized();
    if (live.cancelMap) live.cancelMap();
    if (live.cancelEarlier) live.cancelEarlier();
    try {
      live.chart.remove();
    } catch (e) {
      /* 節點已經被外面清掉時 remove 可能抱怨,要的只是釋放 */
    }
    live = null;
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }
  // 類別色階 --color-data-2..4 還沒進 tokens.css(已回報要加)。補上之前退到
  // 現有的墨階 token,不在這裡寫死顏色;補上之後這個 fallback 自動失效
  const LINE_TOKENS = [
    ["--color-data-1", "--color-primary"],
    ["--color-data-2", "--ink-2"],
    ["--color-data-3", "--ink-3"],
    ["--color-data-4", "--ink"],
  ];
  function lineColor(i) {
    const pair = LINE_TOKENS[i % LINE_TOKENS.length];
    return token(pair[0]) || token(pair[1]);
  }

  // 與 LWC 內建 tick 格式同一張表(TickMarkType:0 年/1 月/2 日/3 時分/4 時分秒)。
  // LWC 預設軸標印的是 UTC 牆上時間,但清單與十字線是本地時間——同一根 K 棒差一個
  // 時區。照它的表重印,只把時區換成本地;粒度仍由 LWC 決定
  const TICK_FORMATS = [
    { year: "numeric" },
    { month: "short" },
    { day: "numeric" },
    { hour12: false, hour: "2-digit", minute: "2-digit" },
    { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" },
  ];

  const MAIN_STRETCH = 7; // 主:子 = 7:2(雲端版實測後的比例)
  const SUB_STRETCH = 2;
  const LABEL_SIZE = 11;
  const LABEL_TOP_GAP = 8;
  const LEVEL_GAP = 14;   // 副圖門檻標籤在右軸槽裡彼此最少隔 14px(QA 0159 R4-1)
  const LEVEL_EDGE = 8;   // 標籤半高:離 pane 上下緣至少這麼遠,不被切掉

  /* 門檻標籤的 y:照價位排好,撞到(< LEVEL_GAP)就往下推,超出底緣再整串往上推回;一律夾在 pane 內。
     ys 是 priceToCoordinate 的結果(可能是 null = 不在畫面);回同順序的 y(null 照舊 null) */
  function spreadLevels(ys, height) {
    const idx = ys.map(function (y, i) { return [y, i]; }).filter(function (p) { return p[0] !== null && isFinite(p[0]); });
    idx.sort(function (a, b) { return a[0] - b[0]; });
    const lo = LEVEL_EDGE, hi = Math.max(lo, height - LEVEL_EDGE), out = ys.map(function () { return null; });
    const pos = idx.map(function (p) { return Math.min(hi, Math.max(lo, p[0])); });
    for (let k = 1; k < pos.length; k++) if (pos[k] - pos[k - 1] < LEVEL_GAP) pos[k] = pos[k - 1] + LEVEL_GAP;
    if (pos.length && pos[pos.length - 1] > hi) {
      pos[pos.length - 1] = hi;
      for (let k = pos.length - 2; k >= 0; k--) if (pos[k + 1] - pos[k] < LEVEL_GAP) pos[k] = pos[k + 1] - LEVEL_GAP;
    }
    idx.forEach(function (p, k) { out[p[1]] = pos[k]; });
    return out;
  }
  /* 副圖門檻標籤:LWC 的價格線軸標不會互相讓開,改由這個 primitive 供軸標(位置自己算、撞到就推開),價格線本身不出軸標。
     字色跟虛線同色、底是卡面色 */
  function LevelLabels(levels, colors) {
    this._levels = levels;
    this._colors = colors;
    this._series = null;
  }
  LevelLabels.prototype.attached = function (p) { this._series = p.series; };
  LevelLabels.prototype.detached = function () { this._series = null; };
  LevelLabels.prototype.priceAxisViews = function () {
    const s = this._series, c = this._colors;
    if (!s) return [];
    const pane = typeof s.getPane === "function" ? s.getPane() : null, h = pane && pane.getHeight ? pane.getHeight() : 0;
    if (!(h > 0)) return [];
    const ys = spreadLevels(this._levels.map(function (v) { return s.priceToCoordinate(v); }), h);
    const views = [];
    this._levels.forEach(function (v, i) {
      const y = ys[i];
      if (y === null) return;
      views.push({ coordinate: function () { return y; }, text: function () { return fmtPrice(v); }, textColor: function () { return c.text; },
        backColor: function () { return c.back; }, visible: function () { return true; }, tickVisible: function () { return true; } });
    });
    return views;
  };
  // 十字線讀數的數值:跟右軸同一套位數,負號用 U+2212
  function fmtRead(v) { return (v < 0 ? "\u2212" : "") + fmtPrice(Math.abs(v)); }

  // 連線的畫法:LWC Series Primitive 掛在 K 線 series 上,一個 canvas pass 畫完全部
  // 段(雲端版試過每段一條 LineSeries:上千段就卡、一萬段頁面掛掉)。每幀只把與
  // 可視範圍有交集的段換算成座標。虛線底下先墊一層卡面色實線(寬 4)、主虛線(寬 2)
  // 疊上——同色 K 棒上才切得出邊界。先全部墊底、再全部主線,翻向接點上後一段的
  // 墊底才不會蓋掉前一段的端點。段端點時間都已 snap 到 K 棒,timeToCoordinate 精確
  // 命中;價格走 K 線的 price scale,縮放/平移都跟著 K 棒
  const SEG_HALO_W = 4;
  const SEG_LINE_W = 2;
  function SegmentsPrimitive(segs, colors) {
    const self = this;
    this._segs = segs;
    this._colors = colors;
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
    this._band = null; // 選中那段部位的 K 棒時間 { t0, t1 };null = 沒選
    this._renderer = {
      draw: function (target) {
        self._draw(target);
      },
    };
    this._view = {
      renderer: function () {
        return self._renderer;
      },
    };
    const bandRenderer = {
      draw: function (target) {
        self._drawBand(target);
      },
    };
    // 灰帶墊在 K 棒底下:疊在上面會把 K 棒的紅綠洗淡
    this._bandView = {
      zOrder: function () {
        return "bottom";
      },
      renderer: function () {
        return bandRenderer;
      },
    };
  }
  SegmentsPrimitive.prototype.attached = function (params) {
    this._chart = params.chart;
    this._series = params.series;
    this._requestUpdate = params.requestUpdate;
  };
  SegmentsPrimitive.prototype.detached = function () {
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
  };
  SegmentsPrimitive.prototype.paneViews = function () {
    return [this._bandView, this._view];
  };
  SegmentsPrimitive.prototype.setSegs = function (segs) {
    this._segs = segs;
    if (this._requestUpdate) this._requestUpdate();
  };
  SegmentsPrimitive.prototype.setBand = function (band) {
    this._band = band;
    if (this._requestUpdate) this._requestUpdate();
  };
  SegmentsPrimitive.prototype._drawBand = function (target) {
    const band = this._band;
    const chart = this._chart;
    if (!band || !chart) return;
    const timeScale = chart.timeScale();
    const x0 = timeScale.timeToCoordinate(band.t0);
    const x1 = timeScale.timeToCoordinate(band.t1);
    if (x0 === null || x1 === null) return;
    // 兩端各外擴半根,頭尾那兩根 K 棒整根都在帶裡
    const half = Math.max(1, timeScale.options().barSpacing / 2);
    const fill = this._colors.band;
    target.useBitmapCoordinateSpace(function (scope) {
      const hr = scope.horizontalPixelRatio;
      scope.context.fillStyle = fill;
      scope.context.fillRect((x0 - half) * hr, 0, (x1 - x0 + 2 * half) * hr, scope.bitmapSize.height);
    });
  };
  SegmentsPrimitive.prototype._draw = function (target) {
    const chart = this._chart;
    const series = this._series;
    const segs = this._segs;
    const colors = this._colors;
    if (!chart || !series || !segs.length) return;
    const timeScale = chart.timeScale();
    target.useBitmapCoordinateSpace(function (scope) {
      const ctx = scope.context;
      const hr = scope.horizontalPixelRatio;
      const vr = scope.verticalPixelRatio;
      const width = scope.bitmapSize.width;
      const win = [];
      const loss = [];
      for (let i = 0; i < segs.length; i++) {
        const sg = segs[i];
        const x0 = timeScale.timeToCoordinate(sg.t0);
        const x1 = timeScale.timeToCoordinate(sg.t1);
        if (x0 === null || x1 === null) continue;
        if (x1 * hr < 0 || x0 * hr > width) continue; // t0 < t1 恆成立:整段在可視範圍外
        const y0 = series.priceToCoordinate(sg.p0);
        const y1 = series.priceToCoordinate(sg.p1);
        if (y0 === null || y1 === null) continue;
        (sg.win ? win : loss).push(x0 * hr, y0 * vr, x1 * hr, y1 * vr);
      }
      if (!win.length && !loss.length) return;
      function strokeAll(coords) {
        if (!coords.length) return;
        ctx.beginPath();
        for (let i = 0; i < coords.length; i += 4) {
          ctx.moveTo(coords[i], coords[i + 1]);
          ctx.lineTo(coords[i + 2], coords[i + 3]);
        }
        ctx.stroke();
      }
      ctx.save();
      ctx.lineCap = "butt";
      ctx.lineJoin = "round";
      ctx.lineWidth = SEG_HALO_W * vr;
      ctx.setLineDash([]);
      ctx.strokeStyle = colors.halo;
      strokeAll(win);
      strokeAll(loss);
      const w = SEG_LINE_W * vr;
      ctx.lineWidth = w;
      ctx.setLineDash([2 * w, 2 * w]);
      ctx.strokeStyle = colors.win;
      strokeAll(win);
      ctx.strokeStyle = colors.loss;
      strokeAll(loss);
      ctx.restore();
    });
  };

  // 一段一段的線:一個 canvas pass 畫完全部的段(每段一條 LineSeries 上千段就卡;逐點換透明色在縮到最小、LWC 合併資料時會又連起來)。
  function PiecesPrimitive(line, color) {
    const self = this;
    this._color = color;
    const renderer = { draw: function (target) { self._stroke(target, self._pieces, self._color, 2); } };
    this._views = [{ zOrder: function () { return "normal"; }, renderer: function () { return renderer; } }];
    this.setLine(line);
  }
  PiecesPrimitive.prototype.attached = function (p) { this._chart = p.chart; this._series = p.series; this._requestUpdate = p.requestUpdate; };
  PiecesPrimitive.prototype.detached = function () { this._chart = this._series = this._requestUpdate = null; };
  PiecesPrimitive.prototype.paneViews = function () { return this._views; };
  PiecesPrimitive.prototype.setLine = function (line) {
    this._pieces = linePieces(line.points, line.breaks);
    if (this._requestUpdate) this._requestUpdate();
  };
  PiecesPrimitive.prototype._stroke = function (target, pieces, color, w) {
    const series = this._series;
    if (!this._chart || !series || !pieces.length) return;
    const ts = this._chart.timeScale();
    target.useBitmapCoordinateSpace(function (scope) {
      const ctx = scope.context, hr = scope.horizontalPixelRatio, vr = scope.verticalPixelRatio, width = scope.bitmapSize.width;
      ctx.save();
      ctx.beginPath();
      pieces.forEach(function (pts) {
        const x0 = ts.timeToCoordinate(pts[0].time), x1 = ts.timeToCoordinate(pts[pts.length - 1].time);
        if (x0 === null || x1 === null || x1 * hr < 0 || x0 * hr > width) return;
        const half = pts.length < 2 ? ts.options().barSpacing / 2 : 0; // 只活一根 K 棒的線:畫那一根寬
        pts.forEach(function (p, i) {
          const x = i ? ts.timeToCoordinate(p.time) : x0 - half, y = series.priceToCoordinate(p.value);
          if (x === null || y === null) return;
          if (i) ctx.lineTo(x * hr, y * vr); else ctx.moveTo(x * hr, y * vr);
          if (half) ctx.lineTo((x0 + half) * hr, y * vr);
        });
      });
      ctx.lineWidth = w * vr;
      ctx.lineJoin = "round";
      ctx.strokeStyle = color;
      ctx.stroke();
      ctx.restore();
    });
  };

  // 拉遠才收線與線名(下面兩個寬度):本來就短的那筆,照它自己的範圍看時不算拉遠
  // 有圖形的策略那一筆的線與字。線在 K 棒上面、箭頭在線上面、字在最上面:線(under)與字(over)是兩個 primitive,箭頭夾在中間掛
  const LINES_MIN = 40;    // 這筆(圖形起點到出場)在圖上不到這麼寬:線與「進場」收掉,只留兩個箭頭與結果
  const NAMES_MIN = 160;   // 不到這麼寬:線名收掉
  const ARROW_W = 12;      // 箭頭約這麼寬:抱沒幾根的那條線短到被進出場兩個箭頭蓋住,就不寫名字
  const PAST_W = 1;        // 別筆的圖形:細、不描邊、不寫字
  const PAST_HIT = 6;      // 點得到淡線的距離
  const LABEL_STEP = 14;   // 兩個字左右重疊時上下至少隔這麼遠
  function TradeArt(chart, series, candles, colors) {
    const self = this;
    this._chart = chart;
    this._series = series;
    this._candles = candles;
    this.colors = colors;
    this.view = null;
    this._updates = [];
    const layer = function (draw, first) {
      const renderer = { draw: function (target) { target.useMediaCoordinateSpace(function (scope) { if (first) first.call(self, scope.context); const p = self._place(); if (p) draw.call(self, scope.context, scope.mediaSize, p); }); } };
      const views = [{ zOrder: function () { return "top"; }, renderer: function () { return renderer; } }];
      return { attached: function (a) { self._updates.push(a.requestUpdate); }, detached: function () { self._updates = []; }, paneViews: function () { return views; } };
    };
    this.past = [];        // 每一筆的進場圖形(pastShapes);畫面裡、不是現在看的那筆的,畫淡線
    this.pastSpan = 0;
    this.pastOn = false;
    this.under = layer(this._lines, this._past);
    this.over = layer(this._labels);
  }
  TradeArt.prototype.show = function (view) { this.view = view; this.redraw(); };
  TradeArt.prototype.redraw = function () { this._updates.forEach(function (f) { f(); }); };
  // 圖形的起點可能比載進來的第一根早:照 K 棒間隔往左推,線才不會整條不見
  TradeArt.prototype._x = function (time) {
    const ts = this._chart.timeScale(), c = this._candles, x = ts.timeToCoordinate(time);
    if (x !== null || c.length < 2 || time >= c[0].time) return x;
    const x0 = ts.timeToCoordinate(c[0].time);
    return x0 === null ? null : x0 - ((c[0].time - time) / (c[1].time - c[0].time)) * ts.options().barSpacing;
  };
  TradeArt.prototype.setPast = function (past) {
    this.past = past;
    this.pastSpan = past.reduce(function (m, g) { return Math.max(m, g.at - g.from); }, 0);
    this.redraw();
  };
  // 畫面裡別筆的圖形。跟現在看的這段重疊的整條不畫(會被當成這段的),看箭頭或清單;標記只有一根短線,別筆的箭頭就在旁邊,也不畫。
  // 只算畫面裡的,一萬筆也只掃看得到的那幾筆
  TradeArt.prototype._pastNow = function () {
    const r = this.pastOn && this.view ? this._chart.timeScale().getVisibleRange() : null;
    if (!r) return [];
    const v = this.view, c = this._candles;
    if (v.figure === "mark") return [];
    return pastIn(this.past, this.pastSpan, r.from, r.to).filter(function (g) { return !besideOwn(v, c, g); });
  };
  function besideOwn(v, candles, g) { return g.at >= candles[v.start].time && g.from <= candles[v.b].time; }
  TradeArt.prototype._xy = function (line) {
    const self = this, xy = line.map(function (q) { return [self._x(q.time), self._series.priceToCoordinate(q.value)]; });
    return xy.some(function (q) { return q[0] === null || q[1] === null; }) ? null : xy;
  };
  TradeArt.prototype._past = function (ctx) {
    const self = this, list = this._pastNow();
    if (!list.length) return;
    ctx.save();
    ctx.strokeStyle = this.colors.why;
    ctx.lineWidth = PAST_W;
    ctx.lineJoin = "round";
    ctx.beginPath();
    list.forEach(function (g) {
      g.lines.forEach(function (l) { (self._xy(l) || []).forEach(function (q, i) { if (i) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); }); });
    });
    ctx.stroke();
    ctx.restore();
  };
  function haloText(ctx, text, x, y, color, card) {
    ctx.strokeStyle = card;
    ctx.lineWidth = 4;
    ctx.strokeText(text, x, y);
    ctx.fillStyle = color;
    ctx.fillText(text, x, y);
  }
  // 點到這幾條線的距離(px)
  TradeArt.prototype._dist = function (lines, x, y) {
    const self = this;
    return lines.reduce(function (m, l) {
      (self._xy(l) || []).forEach(function (b, i, xy) {
        if (!i) return;
        const a = xy[i - 1], dx = b[0] - a[0], dy = b[1] - a[1], k = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy || 1)));
        m = Math.min(m, Math.hypot(a[0] + k * dx - x, a[1] + k * dy - y));
      });
      return m;
    }, Infinity);
  };
  // 游標底下是哪一筆的圖形(tracks 的第幾筆);都不夠近、或點到的是還沒突破的那個 = -1。一樣近(共用同一條線):現在看的這筆 → 較早的那筆
  TradeArt.prototype.pastAt = function (x, y) {
    const self = this, p = this._place(), v = this.view, own = p && p.lines && v.shape ? this._dist(v.shape.lines, x, y) : Infinity;
    let best = -1, near = PAST_HIT;
    if (own < near) {
      near = own;
      best = v.track ? this.past.reduce(function (m, g) { return g.at === v.track.points[0].ts ? g.idx : m; }, -1) : -1;
    }
    this._pastNow().forEach(function (g) {
      const d = self._dist(g.lines, x, y);
      if (d < near) { near = d; best = g.idx; }
    });
    return best;
  };
  // 這筆在圖上的左右兩端;整筆在畫面外就什麼都不畫
  TradeArt.prototype._place = function () {
    const v = this.view, self = this;
    if (!v) return null;
    const right = this._x(this._candles[v.b].time);
    const left = v.shape ? v.shape.lines.reduce(function (m, l) { const x = self._x(l[0].time); return x === null ? m : Math.min(m, x); }, Infinity) : this._x(this._candles[v.a].time);
    if (right === null || left === null || !isFinite(left) || right < 0 || left > this._chart.timeScale().width()) return null;
    const w = this._chart.timeScale().width(), home = viewRange(v, w), full = (0.95 * w * (v.b - v.start)) / (home.to - home.from);
    return { v: v, left: left, right: right, lines: this.pastOn || right - left >= Math.min(LINES_MIN, full), entry: right - left >= Math.min(LINES_MIN, full), names: right - left >= Math.min(NAMES_MIN, full) };
  };
  TradeArt.prototype._lines = function (ctx, size, p) {
    if (!p.lines) return;
    const self = this, c = this.colors;
    const draw = function (points, color) {
      const xy = self._xy(points);
      if (!xy) return;
      ctx.beginPath();
      xy.forEach(function (q, i) { if (i && !points[i].gap) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); });
      [[c.card, 4], [color, 2]].forEach(function (w) { ctx.strokeStyle = w[0]; ctx.lineWidth = w[1]; ctx.stroke(); });
    };
    ctx.save();
    ctx.lineJoin = "round";
    ctx.lineCap = "butt";
    p.v.levels.forEach(function (l) { draw(l.path, c.out); });
    if (p.v.shape) p.v.shape.lines.forEach(function (l) { draw(l, c.why); });
    ctx.restore();
  };
  // 放字的順序 = 誰先佔位:進場 → 出場 → 圖形名 → 停利、停損、出場線。後放的撞到先放的就往外側推
  TradeArt.prototype._labels = function (ctx, size, p) {
    const self = this, v = p.v, c = this.colors, candles = this._candles, up = v.side > 0, taken = [];
    const bold = "600 12px " + c.font, plain = "12px " + c.font;
    const y = function (price) { return self._series.priceToCoordinate(price); };
    const widthOf = function (str, font) { ctx.font = font; return ctx.measureText(str).width; };
    const wide = function (parts) { return parts.reduce(function (sum, q) { return sum + widthOf(q[0], q[2]); }, 0); };
    const inside = function (at) { return Math.min(Math.max(at, 10), size.height - 10); };
    const over = function (b, x, w, at) { return x < b.x + b.w + 4 && x + w + 4 > b.x && Math.abs(at - b.y) < b.gap; };
    const put = function (parts, x, at, dir) {   // parts = [[字, 顏色, 字體], …] 接著寫
      const w = wide(parts);
      let to = at;
      for (let k = 0; k < 6; k++) {
        const hit = taken.find(function (b) { return over(b, x, w, to); });
        if (!hit) break;
        to = hit.y + dir * hit.gap;
      }
      to = inside(to);
      taken.push({ x: x, y: to, w: w, gap: LABEL_STEP });
      parts.forEach(function (q) {
        ctx.font = q[2];
        haloText(ctx, q[0], x, to, q[1], c.card);
        x += ctx.measureText(q[0]).width;
      });
    };
    ctx.save();
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    const off = Math.min(Math.max(this._chart.timeScale().options().barSpacing, 12), 30) + 12;   // 箭頭的高(LWC 跟著 K 棒寬變)再加一點空
    const xe = this._x(candles[v.a].time), xx = p.right, on = function (x) { return x !== null && x >= 0 && x <= size.width; };
    const arrow = function (x, bar, above) { return { x: x - ARROW_W / 2, y: above ? y(bar.high) - off / 2 : y(bar.low) + off / 2, w: ARROW_W, gap: off / 2 + LABEL_STEP / 2 }; };
    const out = v.exited && on(xx) ? arrow(xx, candles[v.b], up) : null;
    let end = null;   // 結果:出場(或現在)旁邊那幾個字
    if (v.word && on(xx)) {
      const bar = candles[v.b], gap = v.exited ? off : LABEL_STEP, parts = [[t(MARK_KEY + v.word), c.ink, bold]];
      if (v.pct !== null) parts.push([" " + fmtPct(v.pct), v.pct >= 0 ? c.win : c.loss, bold]);
      const w = wide(parts), base = up ? y(bar.high) - gap : y(bar.low) + gap;
      // 字蓋到的那幾根比出場那根還突出:往右寫和往左寫挑推得少的那邊,推到它們外面;要推超過三行就照原位
      const sides = [xx - 8, xx + 4 - w].map(function (left) {
        const x = Math.max(4, Math.min(left, size.width - w - 4));
        let at = base;
        [1, -1].forEach(function (step) {
          for (let k = v.b + step; candles[k]; k += step) {
            const near = self._x(candles[k].time);
            if (near === null || near < x - 2 || near > x + w + 2) break;
            at = up ? Math.min(at, y(candles[k].high) - LABEL_STEP / 2 - 2) : Math.max(at, y(candles[k].low) + LABEL_STEP / 2 + 2);
          }
        });
        return { x: x, at: at, push: Math.abs(at - base) };
      });
      const to = sides[1].push < sides[0].push ? sides[1] : sides[0], far = to.push > 3 * LABEL_STEP;
      end = { parts: parts, x: far ? sides[0].x : to.x, y: inside(far ? base : to.at), w: w, gap: LABEL_STEP };
    }
    if (v.entered && p.entry && on(xe)) {
      const parts = [[t("tr.mark.entry"), c.ink, bold]], x = xe - 6, at = inside(up ? y(candles[v.a].low) + off : y(candles[v.a].high) - off);
      // 會碰到出場箭頭或結果:不寫「進場」,箭頭還在;結果先
      if (![out, end].some(function (b) { return b && over(b, x, wide(parts), at); })) put(parts, x, at, up ? 1 : -1);
    }
    // 箭頭也佔位,後放的字不蓋上去(進場、出場兩個字各自貼著自己的箭頭放,所以在自己的字之後才佔)
    if (v.entered && on(xe)) taken.push(arrow(xe, candles[v.a], !up));
    if (end) put(end.parts, end.x, end.y, up ? -1 : 1);
    if (out) taken.push(out);
    if (p.names) {
      if (v.shape) {
        const l = namedLine(v);
        const xy = l.map(function (q) { return [self._x(q.time), y(q.value)]; });
        let k = 0;
        while (k < xy.length - 1 && xy[k + 1][0] < 4) k++;   // 線頭捲出左邊:名字跟著線還看得到的那一頭;整條都捲出去就沒有名字
        const cut = xy[k][0] < 4, h = xy[k], q = xy[k + 1];
        const head = !cut ? h : q ? [4, h[1] + ((q[1] - h[1]) * (4 - h[0])) / (q[0] - h[0])] : null;
        const bar = candles[snapIndex(l[0].time, candles)], above = l[0].value >= (bar.high + bar.low) / 2;
        const name = figureName(v);
        // 標記:寫在短線靠進場的那一端,跟「進場」切齊,往外讓
        if (v.figure === "mark") {
          const ends = xy.map(function (e) { return e[1]; }), x = xy[0][0];
          if (name && on(x)) put([[name, c.name, plain]], Math.max(4, Math.min(x - 6, size.width - widthOf(name, plain) - 4)), up ? Math.max.apply(null, ends) + 11 : Math.min.apply(null, ends) - 11, up ? 1 : -1);
        } else if (name && head && head[0] <= size.width) {
          const free = cut ? head[1] : above ? Math.min(head[1], y(bar.high)) : Math.max(head[1], y(bar.low)), left = head[0] - widthOf(name, plain) - 6;
          // 讓開那根 K 棒要離線太遠:改貼在線的左端
          if (Math.abs(free - head[1]) > 2 * LABEL_STEP && left >= 4) put([[name, c.name, plain]], left, head[1], above ? -1 : 1);
          else put([[name, c.name, plain]], head[0], free + (above ? -11 : 11), above ? -1 : 1);
        }
      }
      v.levels.forEach(function (l) {
        // 出場線可能一開始就在價格的另一側(通道的對邊、已經被站上的線):照它在哪一側放,字才貼著線
        const x = self._x(l.path[0].time), bar = candles[v.a], above = l.kind === "exitLine" ? l.path[0].value >= (bar.high + bar.low) / 2 : (l.kind === "target") === up;
        if (on(x) && xx - x >= ARROW_W * 2) put([[t(MARK_KEY + l.kind), c.name, plain]], x, y(l.path[0].value) + (above ? -11 : 11), above ? -1 : 1);
      });
    }
    ctx.restore();
  };
  // 圖形名寫在哪條線的線頭:做多取起點最高的、做空最低的,線才不會往字上走。
  // 斐波那契取整段那條(線頭在漲跌的起點,外側是空的);通道往上斜取下緣、往下斜取上緣
  function namedLine(v) {
    const lines = v.shape.lines, first = lines[0], slope = first[first.length - 1].value - first[0].value;
    if (v.figure === "fib") return first;
    const dir = v.figure === "channel" ? -slope : v.side;
    return lines.reduce(function (best, q) { return (q[0].value - best[0].value) * dir > 0 ? q : best; });
  }
  function fmtPct(v) { return (v < 0 ? "\u2212" : "+") + Math.abs(v).toFixed(2) + "%"; }
  // 用戶自己畫的那一筆(還沒突破的也是)前面加「你畫的」;前高、前低是規則找的,跟他畫的差得看得出來的(off)是規則的線,都不加
  function figureName(v) {
    if (v.figure === "mark" && !v.own) return "";   // 別筆的標記只有線,不寫字
    const name = t(FIG_KEY + v.figure);
    if (!v.own || (v.shape && v.shape.off) || v.figure === "mark" || v.figure === "priorHigh" || v.figure === "priorLow") return name;
    return t("tr.fig.own", { name: v.figure === "fib" ? name : name.charAt(0).toLowerCase() + name.slice(1) });
  }

  /* 十字線讀數(QA 0159 R4-1;spec p3-0160 §8):每個 pane 左上一行,主圖寫日期與 O／H／L／C,副圖寫該根的指標值(名稱在上一行的浮水印)。
     放在 pane 裡、不另出浮動框;游標離開圖就收。都是 textContent */
  function buildReadouts(host, chart, series, panes, paneLines, assign, members, dateOnly) {
    const card = host.parentNode;
    if (!card) return null;
    const main = el("div", "tr-read");
    main.hidden = true;
    card.appendChild(main);
    const subs = [];
    members.forEach(function (list, paneIndex) {
      const d = el("div", "tr-read");
      d.hidden = true;
      card.appendChild(d);
      const lines = [];
      panes.forEach(function (p, i) { if (!p.overlay && assign.index[i] === paneIndex) lines.push({ name: p.name, line: paneLines[i] }); });
      subs.push({ el: d, pane: paneIndex, lines: lines, below: LABEL_TOP_GAP + Math.ceil(LABEL_SIZE * 1.2) * list.length + 2 });
    });
    function hide() { main.hidden = true; subs.forEach(function (x) { x.el.hidden = true; }); }
    chart.subscribeCrosshairMove(function (param) {
      if (!param || param.time === undefined || !param.point || !param.seriesData) { hide(); return; }
      const bar = param.seriesData.get(series);
      if (bar && typeof bar.open === "number") {
        main.textContent = fmtTime(param.time, true, dateOnly) + "  O " + fmtPrice(bar.open) + "  H " + fmtPrice(bar.high) + "  L " + fmtPrice(bar.low) + "  C " + fmtPrice(bar.close);
        main.hidden = false;
      } else main.hidden = true;
      const all = chart.panes();
      subs.forEach(function (x) {
        let top = 0;
        for (let k = 0; k < x.pane && k < all.length; k++) top += all[k].getHeight() + 1;   // 1 = pane 分隔線
        const vals = x.lines.map(function (m) { const d = param.seriesData.get(m.line); return d && typeof d.value === "number" ? (x.lines.length > 1 ? m.name + " " : "") + fmtRead(d.value) : null; })
          .filter(function (v) { return v !== null; });
        x.el.hidden = !vals.length;
        if (vals.length) { x.el.textContent = vals.join("  "); x.el.style.top = top + x.below + "px"; }
      });
    });
    return { hide: hide };
  }

  function buildChart(host, candles, tracks, panes, dateOnly) {
    const LWC = LightweightCharts;
    const lang = document.documentElement.lang || "en";
    const inkMuted = token("--ink-3");
    const chart = LWC.createChart(host, {
      // autoSize = LWC 內建 ResizeObserver 追容器尺寸;chart.remove() 時一起釋放
      autoSize: true,
      layout: {
        textColor: inkMuted,
        background: { type: "solid", color: token("--surface-card") },
        // 子面板分隔線:LWC 的預設是給亮底用的淺灰,在暗卡面上是一條白線。
        // hover 是蓋在拖曳把手那一條帶上的填色,用卡面的提亮填色(canon › Terminal › Cards)
        panes: { separatorColor: token("--border-hairline"), separatorHoverColor: token("--surface-muted") },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        borderVisible: false, // 容器無外框,軸邊線一起關,不然圖內還留一圈線
        tickMarkFormatter: function (time, type) {
          if (typeof time !== "number") return null;
          const f = TICK_FORMATS[type];
          return f ? new Date(time * 1000).toLocaleString(lang, f) : null;
        },
      },
      rightPriceScale: { borderVisible: false },
      // 十字線:時間軸上也出日期標籤(QA 0159 R4-1);每個 pane 左上另有一行讀數(readouts)
      crosshair: { vertLine: { labelVisible: true }, horzLine: { labelVisible: true } },
      localization: {
        timeFormatter: function (time) {
          return typeof time === "number" ? fmtTime(time, true, dateOnly) : String(time);
        },
        priceFormatter: fmtPrice,
      },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
    });
    // 從這裡開始任何一步丟例外都要把 chart 收掉,不然 canvas 與 observer 留在外面
    try {
      const up = token("--color-green");
      const down = token("--color-red");
      const series = chart.addSeries(LWC.CandlestickSeries, {
        upColor: up,
        downColor: down,
        borderVisible: false,
        wickUpColor: up,
        wickDownColor: down,
      });
      series.setData(candles);

      const assign = assignPanes(panes);
      const priceLines = []; // 換主題時改色(retheme)
      const watermarks = [];
      const members = new Map(); // 子面板 index → [{name, color}],畫面板標籤用
      const paneLines = [];
      const levelLabels = [];
      const pieceLines = []; // 與 panes 同序;一條連續線的是 null
      const shaped = panes.some(function (p) { return p.shapes; });
      panes.forEach(function (p, i) {
        const paneIndex = assign.index[i];
        const color = lineColor(i);
        const line = chart.addSeries(
          LWC.LineSeries,
          { color: color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false },
          paneIndex
        );
        line.setData(p.points);
        paneLines.push(line);
        let pieces = null;
        if (p.breaks) {
          line.applyOptions({ lineVisible: false, crosshairMarkerVisible: false });
          if (!(shaped && (p.shapes || isLevel(p)))) {   // 有圖形的策略:圖形與出場那幾條由 TradeArt 只畫一筆
            pieces = new PiecesPrimitive(p, color);
            line.attachPrimitive(pieces);
          }
        }
        pieceLines.push(pieces);
        // 有圖形的策略:價格軸照 K 棒與現在看的那一筆(掛在 K 線上),各次進場的線不撐開它
        if (shaped && p.overlay) line.applyOptions({ autoscaleInfoProvider: function () { return null; } });
        // 門檻水平線(如 RSI 30/70):中性虛線+右軸數值,不做進/出語意配色。軸標交給 LevelLabels(會互相讓開)
        p.levels.forEach(function (value) {
          priceLines.push(line.createPriceLine({
            price: value,
            color: inkMuted,
            lineWidth: 1,
            lineStyle: LWC.LineStyle.Dashed,
            axisLabelVisible: false,
            title: "",
          }));
        });
        if (p.levels.length) {
          const ll = new LevelLabels(p.levels.slice(), { text: inkMuted, back: token("--surface-card") });
          line.attachPrimitive(ll);
          levelLabels.push(ll);
        }
        if (!p.overlay) {
          if (!members.has(paneIndex)) members.set(paneIndex, []);
          members.get(paneIndex).push({ name: p.name, color: color });
        }
      });
      // 子面板標籤:LWC 的 pane 沒有原生標題,用 canvas 文字浮水印——未信任的
      // name 不進 HTML。首行空白是頂部間距(text watermark 沒有 padding 選項)
      members.forEach(function (list, paneIndex) {
        const linesOf = function (muted) {
          const lines = [{ text: " ", color: "transparent", fontSize: LABEL_SIZE, lineHeight: LABEL_TOP_GAP }];
          list.forEach(function (m) {
            lines.push({ text: m.name, color: list.length > 1 ? m.color : muted, fontSize: LABEL_SIZE });
          });
          return lines;
        };
        const wm = LWC.createTextWatermark(chart.panes()[paneIndex], { horzAlign: "left", vertAlign: "top", lines: linesOf(inkMuted) });
        watermarks.push({ wm: wm, linesOf: linesOf });
      });
      if (assign.subCount) {
        const all = chart.panes();
        all[0].setStretchFactor(MAIN_STRETCH);
        for (let k = 1; k <= assign.subCount && k < all.length; k++) all[k].setStretchFactor(SUB_STRETCH);
      }

      const markers = buildMarkers(tracks, candles, token("--ink"));
      const artColors = function () {
        return { ink: token("--ink"), name: token("--ink-2"), rest: token("--ink-3"), card: token("--surface-card"), why: token("--color-data-1"), out: token("--color-data-2"),
          win: token("--color-greenBlack"), loss: token("--color-redBlack"), font: getComputedStyle(host).fontFamily };
      };
      const art = shaped ? new TradeArt(chart, series, candles, artColors()) : null;
      if (art) series.attachPrimitive(art.under);
      const markersApi = art ? LWC.createSeriesMarkers(series, [], { zOrder: "top" }) : LWC.createSeriesMarkers(series, markers);
      if (art) series.attachPrimitive(art.over);
      // 賺綠賠紅(箭頭刻意不上紅綠,賺賠由這條線承擔)
      const segments = new SegmentsPrimitive(art ? [] : buildSegments(tracks, candles), {
        halo: token("--surface-card"),
        win: up,
        loss: down,
        band: token("--surface-muted"),
      });
      series.attachPrimitive(segments);

      // 指標線的點可能落在 K 線範圍外(warmup),共用時間軸的 logical 索引會位移:
      // 陣列索引 → logical 一律加這個位移,不假設 logical == 陣列索引
      const base = function () {
        const b = chart.timeScale().timeToIndex(candles[0].time, true);
        return b === null || b === undefined ? 0 : b;
      };
      const setRange = function (r) {
        const b = base();
        chart.timeScale().setVisibleLogicalRange({ from: b + r.from, to: b + r.to });
      };
      const getRange = function () {
        const r = chart.timeScale().getVisibleLogicalRange();
        if (!r) return null;
        const b = base();
        return { from: r.from - b, to: r.to - b };
      };
      // 初始視野見 initialRange。第一次呼叫時圖多半還沒量到寬度(→ 退回最近 130 根),
      // whenSized 會在量到之後再套一次
      if (art) {
        chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.12, bottom: 0.1 } });
        series.applyOptions({
          priceLineVisible: false,   // 橫過整張圖的現價線看起來像用戶畫的一條水平線
          lastValueVisible: false,
          // 價格軸裝得下這筆畫出來的每一條線;這筆不在畫面裡、或 K 棒擠成一片時只照 K 棒,不然會被壓成一條
          autoscaleInfoProvider: function (original) {
            const base = original(), v = art.view, add = v && viewPrices(v);
            if (!base || !base.priceRange || !add || chart.timeScale().options().barSpacing < 1 || !art._place()) return base;
            return Object.assign({}, base, { priceRange: { minValue: Math.min(base.priceRange.minValue, add.minValue), maxValue: Math.max(base.priceRange.maxValue, add.maxValue) } });
          },
        });
      }
      const applyInitialView = function () {
        let w = chart.timeScale().width();
        if (!(w > 0)) w = host.clientWidth - chart.priceScale("right").width();
        // 最後一筆早在載進來的 K 線之前(那筆整筆不在圖上):看最近那一段
        const v = art && art.view, off = v && v.closed && !v.exited;
        setRange(v && !off ? viewRange(v, w) : initialRange(tracks, candles, w));
      };
      // 縮放下限放寬到整段歷史裝得進一屏(預設 0.5px/根,幾千根就卡住;要在套初始範圍之前,
      // 不然「整段」會被夾回預設下限);enableConflation:縮到每根不到 1px 時自動合併著畫
      // fixLeftEdge:不讓圖拖出第一根左邊的空白(還有更早的分塊時,拉到這裡就是往左補的時機)
      chart.timeScale().applyOptions({ minBarSpacing: 0.002, enableConflation: true, fixLeftEdge: true });
      if (art) {   // 一打開看哪一筆:還沒突破的圖形 → 用戶自己畫的那筆 → 最近有圖形的 → 最近一筆
        const g = liveShape(tracks, panes, candles), track = g ? null : openingTrack(tracks, panes, candles) || tracks[tracks.length - 1];
        art.view = g ? liveView(g, panes, candles) : tradeView(track, panes, candles);
      }
      applyInitialView();
      // 換主題:只改色、不重建(視野、選取、地圖位置都留著)。紅綠與類別色亮暗同值,不用動
      const retheme = function () {
        const muted = token("--ink-3");
        const card = token("--surface-card");
        chart.applyOptions({
          layout: {
            textColor: muted,
            background: { type: "solid", color: card },
            panes: { separatorColor: token("--border-hairline"), separatorHoverColor: token("--surface-muted") },
          },
        });
        priceLines.forEach(function (pl) {
          pl.applyOptions({ color: muted });
        });
        levelLabels.forEach(function (ll) {
          ll._colors.text = muted;
          ll._colors.back = card;
        });
        watermarks.forEach(function (w) {
          w.wm.applyOptions({ lines: w.linesOf(muted) });
        });
        segments._colors.halo = card;
        segments._colors.band = token("--surface-muted");
        if (segments._requestUpdate) segments._requestUpdate();
        if (art) {
          art.colors = artColors();
          art.redraw();
        }
      };
      const readouts = buildReadouts(host, chart, series, panes, paneLines, assign, members, dateOnly);
      return {
        retheme: retheme,
        readouts: readouts,
        chart: chart,
        series: series,
        segments: segments,
        markers: markers,
        markersApi: markersApi,
        panes: panes,
        paneLines: paneLines,
        pieceLines: pieceLines,
        art: art,
        base: base,
        setRange: setRange,
        getRange: getRange,
        applyInitialView: applyInitialView,
      };
    } catch (e) {
      chart.remove();
      throw e;
    }
  }

  // 建圖當下初始視野可能套不住:容器 0 寬(分頁還沒排版),或容器有寬、但 autoSize
  // 的圖要等它自己的 ResizeObserver 第一次回呼才有內部寬度。所以不看 clientWidth,
  // 一律等第一次量到寬度再補套一次——observer 依建立順序回呼,LWC 的那顆先建,
  // 輪到這顆時圖已經有尺寸。只補一次(使用者還來不及操作,不會蓋掉他的縮放)。
  // 回傳取消函式
  const SIZED_GIVE_UP_MS = 60000;
  function whenSized(host, fn) {
    if (typeof ResizeObserver !== "function") return null;
    let ro = null;
    let giveUp = 0;
    const cancel = function () {
      clearTimeout(giveUp);
      if (ro) ro.disconnect();
    };
    giveUp = setTimeout(cancel, SIZED_GIVE_UP_MS);
    ro = new ResizeObserver(function () {
      if (!host.clientWidth) return;
      cancel();
      fn();
    });
    ro.observe(host);
    return cancel;
  }

  // 交易地圖:圖正下方一條整段回測的縮圖(設計稿 trades-tab-range 方案三)。每段部位一條
  // (賺綠賠紅、推不出損益的灰),外框是圖現在看的範圍;拖外框平移、點空白處移過去、
  // ←/→ 每次半個範圍。範圍只到已載的 K 棒;拖到最左就觸發往左補(renderTrades 的 checkEarlier),補完地圖跟著變長
  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }
  // S.candles 往左補時原地變長、S.bars 整批換:這裡每次都現讀,不在建的當下抓死
  function buildMap(wrap, built, S, dateOnly) {
    const lastOf = function () {
      return S.candles.length - 1;
    };
    const palette = function () {
      return {
        rail: token("--surface-muted"),
        frame: token("--ink"),
        win: token("--color-green"),
        loss: token("--color-red"),
        none: token("--ink-3"),
      };
    };
    const colors = palette();
    const cv = document.createElement("canvas");
    wrap.appendChild(cv);
    wrap.tabIndex = 0;
    wrap.setAttribute("role", "slider");
    wrap.setAttribute("aria-label", t("tr.mapAria"));
    wrap.setAttribute("aria-valuemin", "0");
    const at = function (i) {
      return S.candles[Math.max(0, Math.min(lastOf(), Math.round(i)))].time;
    };
    let raf = 0;
    function draw() {
      raf = 0;
      const w = cv.clientWidth;
      const h = cv.clientHeight;
      if (!w || !h) return;
      const dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
        cv.width = Math.round(w * dpr);
        cv.height = Math.round(h * dpr);
      }
      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const last = lastOf();
      const bars = S.bars;
      wrap.setAttribute("aria-valuemax", String(last));
      const x = function (i) {
        return (i / last) * w;
      };
      ctx.fillStyle = colors.rail;
      roundRect(ctx, 0, 6, w, h - 12, 4);
      ctx.fill();
      // 同色的一次 fill:上萬段也只有三次繪製
      ["none", "loss", "win"].forEach(function (tone) {
        ctx.beginPath();
        bars.forEach(function (b) {
          if (b.tone === tone) ctx.rect(x(b.a), 10, Math.max(2, x(b.b) - x(b.a)), h - 20);
        });
        ctx.fillStyle = colors[tone];
        ctx.fill();
      });
      const r = built.getRange();
      if (!r) return;
      const a = Math.max(0, x(r.from));
      const b = Math.min(w, x(r.to));
      ctx.strokeStyle = colors.frame;
      ctx.lineWidth = 1.5;
      roundRect(ctx, Math.min(a, w - 6) + 0.75, 1.75, Math.max(6, b - a) - 1.5, h - 3.5, 4);
      ctx.stroke();
      wrap.setAttribute("aria-valuenow", String(Math.max(0, Math.min(last, Math.round((r.from + r.to) / 2)))));
      wrap.setAttribute("aria-valuetext", fmtTime(at(r.from), true, dateOnly) + " – " + fmtTime(at(r.to), true, dateOnly));
    }
    function schedule() {
      if (!raf) raf = requestAnimationFrame(draw);
    }
    function barAt(e) {
      const rc = cv.getBoundingClientRect();
      return rc.width ? ((e.clientX - rc.left) / rc.width) * lastOf() : 0;
    }
    let drag = null;
    wrap.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      const r = built.getRange();
      if (!r) return;
      const span = r.to - r.from;
      const b = barAt(e);
      let from = r.from;
      if (b < r.from || b > r.to) {
        const c = clampRange(b - span / 2, span, lastOf());
        built.setRange(c);
        from = c.from;
      }
      // 點空白處 = 範圍移過去了,當下就記;在外框裡按下去要真的拖出位移才記
      const jumped = from !== r.from;
      drag = { off: b - from, span: span, from: from, sent: jumped };
      wrap.setPointerCapture(e.pointerId);
      wrap.focus({ preventScroll: true });
      e.preventDefault();
      if (jumped) trackFeature("trades_map_move");
    });
    wrap.addEventListener("pointermove", function (e) {
      if (!drag) return;
      const next = clampRange(barAt(e) - drag.off, drag.span, lastOf());
      built.setRange(next);
      if (!drag.sent && next.from !== drag.from) {
        drag.sent = true;
        trackFeature("trades_map_move");
      }
    });
    const endDrag = function () {
      drag = null;
    };
    wrap.addEventListener("pointerup", endDrag);
    wrap.addEventListener("pointercancel", endDrag);
    wrap.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      const r = built.getRange();
      if (!r) return;
      e.preventDefault();
      const span = r.to - r.from;
      const step = (e.key === "ArrowLeft" ? -0.5 : 0.5) * span;
      built.setRange(clampRange(r.from + step, span, lastOf()));
      trackFeature("trades_map_move");
    });
    built.chart.timeScale().subscribeVisibleLogicalRangeChange(schedule);
    let ro = null;
    if (typeof ResizeObserver === "function") {
      ro = new ResizeObserver(schedule);
      ro.observe(cv);
    }
    const onTheme = function () {
      Object.assign(colors, palette());
      schedule();
    };
    window.addEventListener("blave:theme", onTheme);
    schedule();
    return {
      redraw: schedule,
      cancel: function () {
        if (raf) cancelAnimationFrame(raf);
        if (ro) ro.disconnect();
        window.removeEventListener("blave:theme", onTheme);
      },
    };
  }

  // 清單可達上萬筆,一次全塞 DOM 首繪會卡;捲近底部再補下一批
  const CHUNK = 500;
  // 清單列的 tooltip:這段部位的損益(文字同雲端 buildExecList)
  function rowTip(track) {
    if (track.partial) return t("tr.tip.partial");
    // 沒有 K 棒時未平倉段算不出浮動損益:只講還持有,不給數字
    if (typeof track.pnl !== "number") return t("tr.tip.openNoPx");
    const key = (track.closed ? "tr.tip.closed" : "tr.tip.open") + (track.pnl >= 0 ? "Win" : "Loss");
    return t(key, { n: fmtAmount(Math.abs(track.pnl)) });
  }

  // 回傳控制器:圖那邊選段、hover 箭頭、點箭頭要回頭操作清單。列是分批長出來的,
  // 選中狀態記在這裡,新長出來的列照狀態上 class
  function buildList(listEl, rows, withYear, dateOnly, onPick) {
    const kindKey = { open: "tr.kind.open", close: "tr.kind.close", flip: "tr.kind.flip" };
    const indexOf = new Map(); // point id → rows 索引
    rows.forEach(function (r, i) {
      indexOf.set(r.id, i);
    });
    const els = new Map(); // point id → 已長出來的列
    let selTrack = -1;
    let currentId = null;
    let selOnly = false;
    let hotEl = null;
    const isSel = function (entry) {
      return selOnly ? entry.id === currentId : entry.trackIdx === selTrack;
    };
    function buildRow(entry) {
      const p = entry.point;
      const isBuy = p.direction === "buy";
      // 真的 button:鍵盤走得到、Enter/Space 會觸發,不必自己補 role 與 keydown
      const row = el("button", "tr-row");
      row.type = "button";
      row.appendChild(el("span", "tr-ts", fmtTime(p.ts, withYear, dateOnly)));
      // 兩組:窄框時固定折成「方向+數量 種類」一行、「價格 … 部位」一行(report-trades.css 的 container query);寬框兩組攤平成一行
      const l1 = el("span", "tr-l1"), l2 = el("span", "tr-l2");
      l1.appendChild(
        el("span", isBuy ? "tr-side is-buy" : "tr-side is-sell", t(isBuy ? "tr.buy" : "tr.sell") + " " + Math.abs(p.delta).toFixed(4))
      );
      // 種類小標只掛方向性事件;調倉列不加,整片同向微調裡才一眼挑得出開平倉
      if (kindKey[p.kind]) l1.appendChild(el("span", "tr-kind", t(kindKey[p.kind])));
      l2.appendChild(el("span", "tr-px", fmtPrice(p.price)));
      l2.appendChild(el("span", "tr-pos", t("tr.position", { n: p.posAfter.toFixed(4) })));
      row.append(l1, l2);
      row.title = rowTip(entry.track);
      if (isSel(entry)) row.classList.add("is-sel");
      if (entry.id === currentId) row.setAttribute("aria-current", "true");
      row.addEventListener("click", function () {
        onPick(entry.trackIdx, entry.id, false);
      });
      els.set(entry.id, row);
      return row;
    }
    let next = 0;
    function renderChunk() {
      const frag = document.createDocumentFragment();
      const end = Math.min(next + CHUNK, rows.length);
      for (; next < end; next++) frag.appendChild(buildRow(rows[next]));
      listEl.appendChild(frag);
    }
    renderChunk();
    if (next < rows.length) {
      listEl.addEventListener("scroll", function () {
        if (next >= rows.length) return;
        if (listEl.scrollTop + listEl.clientHeight >= listEl.scrollHeight - 200) renderChunk();
      });
    }
    return {
      pick: onPick,
      // trackIdx = -1 取消選取;id = 被點的那一筆(aria-current 只掛它,同段其他列只是一起亮)
      // onlyRow:這段太長、只亮點的那一列(pickView whole false)
      select: function (trackIdx, id, onlyRow) {
        selTrack = trackIdx;
        currentId = trackIdx < 0 ? null : id;
        selOnly = !!onlyRow;
        els.forEach(function (row, rid) {
          row.classList.toggle("is-sel", isSel(rows[indexOf.get(rid)]));
          if (rid === currentId) row.setAttribute("aria-current", "true");
          else row.removeAttribute("aria-current");
        });
      },
      // 圖上 hover 到的箭頭對應的列;還沒長出來的列不為了 hover 去長(滑鼠一路掃過會把上萬列全長出來)
      hot: function (id) {
        const row = id ? els.get(id) || null : null;
        if (row === hotEl) return;
        if (hotEl) hotEl.classList.remove("is-hot");
        hotEl = row;
        if (row) row.classList.add("is-hot");
      },
      // 點箭頭:長到那一列為止,只在它不在視野裡時才捲
      // 捲到看得見;給了 mate(同一筆的另一頭)就兩列一起露出來,清單太矮放不下兩列時只顧 id
      reveal: function (id, mate) {
        const i = indexOf.get(id);
        if (i === undefined) return;
        const j = mate !== undefined && indexOf.has(mate) ? indexOf.get(mate) : i;
        while (next <= Math.max(i, j)) renderChunk();
        const L = listEl.getBoundingClientRect();
        const a = els.get(id).getBoundingClientRect(), b = els.get(j === i ? id : mate).getBoundingClientRect();
        const both = Math.max(a.bottom, b.bottom) - Math.min(a.top, b.top) <= L.height;
        const top = both ? Math.min(a.top, b.top) : a.top, bottom = both ? Math.max(a.bottom, b.bottom) : a.bottom;
        if (top < L.top || bottom > L.bottom) listEl.scrollTop += top - L.top - (L.height - (bottom - top)) / 2;
      },
    };
  }

  // opts.chart(選填)= 完整歷史分塊的來源:{ manifest() → Promise<{ code, manifest }>, chunk(id, hash) → Promise<{ code, data }> }。
  // 這台電腦讀 strategies/<name>/chart/、雲端打 /cloud/chart_data,由 app.js 依視角給;沒給就只畫 stats.json 那一段
  function renderTrades(container, stats, opts) {
    dispose();
    container.textContent = "";
    const tailTrades = sanitizeTrades(stats && stats.trades);
    if (!tailTrades.length) {
      container.appendChild(el("div", "pf-state", t("tr.empty")));   // 組合策略(Type C)到不了這裡:沒有逐筆時整個分頁不出(app.js rpShowTab)
      return;
    }
    const candles = sanitizeCandles(stats.candles);
    const dateOnly = isDailyOrAbove(stats.interval);
    const ivl = intervalSec(stats.interval);
    const sub5 = ivl !== null && ivl < 300;
    // 往左補時會變的東西都在這裡:candles 原地往前長(各處 closure 抓的是同一個陣列),成交、tracks、箭頭、地圖條整批重算;
    // 圖、地圖、清單一律現讀
    const S = {
      candles: candles,
      tailTrades: tailTrades,
      tailStart: startPosition(stats),
      extraTrades: [],
      manifest: null,
      loaded: new Set(),
      trades: tailTrades,
      tracks: [],
      markers: [],
      byId: new Map(),
      bars: [],
      marksOn: true,
      shown: null, // 有圖形的策略:圖上現在真的有的箭頭(這筆的兩個+別筆的)
      list: null,
    };
    function retrack() {
      const fromStart = !!S.manifest && !S.manifest.truncated && S.loaded.has(0);
      const m = mergedTrades(S.tailTrades, S.tailStart, S.extraTrades, fromStart);
      const lastClose = candles.length ? candles[candles.length - 1].close : null;
      S.trades = m.trades;
      S.tracks = buildTracks(m.trades, m.start);
      S.tracks.forEach(function (track) {
        track.pnl = trackPnl(track, lastClose);
      });
      S.bars = mapBars(S.tracks, candles);
    }
    function indexMarkers() {
      S.byId = new Map();
      S.markers.forEach(function (m) {
        S.byId.set(m.id, m);
      });
    }
    retrack();

    const root = el("div", "tr-root");
    container.appendChild(root);

    let built = null;
    let host = null;
    let map = null;
    let moreEl = null;
    // 箭頭陣列往左補時整批換、收起時不上圖:改色要對 S.markers 做,不是 buildChart 當下那份
    function retheme() {
      if (!built) return;
      built.retheme();
      if (built.art) {
        showMarks();
        return;
      }
      const ink = token("--ink");
      S.markers.forEach(function (m) {
        m.color = ink;
      });
      built.markersApi.setMarkers(S.marksOn ? S.markers : []);
    }
    // 有圖形的策略的箭頭:跟著現在看的那一筆與 K 棒寬度換
    let restOn = false;
    function indexPast() {
      built.art.setPast(pastShapes(S.tracks, built.panes, candles));
    }
    function showMarks() {
      S.shown = tradeMarkers(S.markers, S.tracks, built.art.view, candles, restOn, built.art.colors);
      built.markersApi.setMarkers(S.shown);
    }
    if (candles.length) {
      // 圖與交易地圖同一張卡;LWC 的 autoSize 量的是 host,地圖不能塞進 host 裡
      const card = el("div", "tr-card");
      host = el("div", "tr-chart");
      card.appendChild(host);
      moreEl = el("div", "tr-more");
      moreEl.setAttribute("role", "status");
      moreEl.hidden = true;
      card.appendChild(moreEl);
      root.appendChild(card);
      try {
        if (typeof LightweightCharts === "undefined") throw new Error("LWC_MISSING");
        built = buildChart(host, candles, S.tracks, sanitizePanes(stats.panes), dateOnly);
        S.markers = built.markers;
        indexMarkers();
        live = { chart: built.chart, retheme: retheme, cancelSized: whenSized(host, built.applyInitialView) };
        if (candles.length > 1) {
          const wrap = el("div", "tr-map");
          // buildChart 已在卡尾掛上十字線讀數;地圖要緊接在圖(與 tr-more)後面
          card.insertBefore(wrap, moreEl.nextSibling);
          map = buildMap(wrap, built, S, dateOnly);
          live.cancelMap = map.cancel;
        }
      } catch (e) {
        // 圖壞了清單還是有用:不讓一個 LWC 例外把整個分頁變成空白
        console.error("[report-trades]", e);
        dispose();
        built = null;
        map = null;
        card.textContent = "";
        card.classList.add("is-error");
        card.appendChild(el("div", "pf-state", t("tr.chartError")));
      }
    }

    const head = el("div", "tr-head");
    head.appendChild(el("span", "tr-label", t("tr.list")));
    const countEl = el("span", "tr-count", t("tr.count", { n: S.trades.length }));
    head.appendChild(countEl);
    root.appendChild(head);

    let listEl = el("div", "tr-list");
    root.appendChild(listEl);
    let selected = null;
    // 有圖形的策略:永遠有一筆在看(或還沒突破的圖形),點別筆就換過去
    function plotWidth() {
      const w = built.chart.timeScale().width();
      return w > 0 ? w : host.clientWidth;
    }
    function lightRows() {   // 清單亮現在看的那筆
      const v = built.art.view, i = v.track ? S.tracks.indexOf(v.track) : -1;
      S.list.select(i, i < 0 ? null : pointId(i, 0));
      if (i >= 0) S.list.reveal(pointId(i, 0));
    }
    function showHome() {   // 現在看的那筆(或圖形)的範圍;價格軸被手動拉過也放回自動
      built.chart.priceScale("right").applyOptions({ autoScale: true });
      built.setRange(viewRange(built.art.view, plotWidth()));
    }
    function atHome() {
      return built.chart.priceScale("right").options().autoScale !== false && sameRange(built.getRange(), viewRange(built.art.view, plotWidth()), plotWidth());
    }
    function pickTrade(trackIdx, id, fromChart) {
      const track = S.tracks[trackIdx], last = track.points.length - 1;
      if (built.art.view.track === track) {   // 再點亮著的那一筆:拖走了就帶回來;就在這裡、又有還沒突破的圖形 → 回到那個圖形
        const live = liveShape(S.tracks, built.panes, candles);
        if (!atHome()) showHome();
        else if (live) {
          built.art.show(liveView(live, built.panes, candles));
          S.list.select(-1);
          showMarks();
          showHome();
        }
        return;
      }
      trackFeature(fromChart ? "trades_mark_pick" : "trades_row_pick");
      built.art.show(tradeView(track, built.panes, candles));
      S.list.select(trackIdx, id);
      if (fromChart) S.list.reveal(id, pointId(trackIdx, id === pointId(trackIdx, 0) ? last : 0));
      showMarks();
      showHome();
    }
    // 點列與點箭頭同一件事:圖框住那段部位(太長就只看這一筆附近,pickView)、墊灰帶、亮列;再點同一段(長段是同一筆)就取消(範圍不動)
    function pick(trackIdx, id, fromChart) {
      const track = S.tracks[trackIdx];
      if (!track) return;
      if (built && built.art) {
        pickTrade(trackIdx, id, fromChart);
        return;
      }
      const pi = Number(/_(\d+)$/.exec(id)[1]);
      const cur = built ? built.getRange() : null;
      const v = candles.length ? pickView(track, candles, track.points[pi].ts, cur ? cur.to - cur.from : 0) : { whole: true };
      const key = v.whole ? "t" + trackIdx : id;
      if (key === selected) {
        selected = null;
        S.list.select(-1);
        if (built) built.segments.setBand(null);
        return;
      }
      selected = key;
      S.list.select(trackIdx, id, !v.whole);
      if (fromChart) S.list.reveal(id);
      trackFeature(fromChart ? "trades_mark_pick" : "trades_row_pick");
      if (!built) return;
      built.segments.setBand({ t0: candles[v.band.from].time, t1: candles[v.band.to].time });
      built.setRange(v.range);
    }
    // 清單換到全新容器再重建:buildList 的分批捲動 listener 掛在容器上,重用舊節點會讓上一輪的 listener 把過期的列補回來
    function mountList() {
      if (S.list) {
        const fresh = el("div", "tr-list");
        listEl.replaceWith(fresh);
        listEl = fresh;
      }
      S.list = buildList(listEl, buildRows(S.tracks), needsYear(S.trades, Date.now()), dateOnly, pick);
    }
    mountList();
    if (!built) return;
    if (built.art) {
      indexPast();
      showMarks();
      lightRows();
    }
    wireChartToList(built, host, S);

    const ts = built.chart.timeScale();
    function visibleMarkers() {
      const r = built.getRange();
      if (!r || !candles.length) return 0;
      const last = candles.length - 1;
      const a = Math.max(0, Math.min(last, Math.ceil(r.from)));
      const b = Math.max(0, Math.min(last, Math.floor(r.to)));
      return countMarkersIn(S.markers, candles[a].time, candles[b].time);
    }
    function applyMarks() {
      const w = ts.width();
      if (!(w > 0)) return; // 還沒量到寬度:不判,等第一次真的有範圍
      if (built.art) {
        const past = built.art.past, r = ts.getVisibleRange(), n = r ? pastIn(past, 0, r.from, r.to).length : 0, lines = roomShown(built.art.pastOn, w, n, PAST_ROOM);
        if (lines !== built.art.pastOn) {
          built.art.pastOn = lines;
          built.art.redraw();
        }
        const rest = roomShown(restOn, w, visibleMarkers(), REST_ROOM);
        if (rest === restOn && S.shown) return;
        restOn = rest;
        showMarks();
        return;
      }
      const on = marksShown(S.marksOn, w, visibleMarkers());
      if (on === S.marksOn) return;
      S.marksOn = on;
      built.markersApi.setMarkers(on ? S.markers : []);
      if (!on) {
        S.list.hot(null);
        host.classList.remove("is-onmark");
      }
    }
    applyMarks();

    const src = opts && opts.chart;
    const mine = live;
    const E = { user: false, busy: false, done: !src, fails: 0, coolUntil: 0, timer: 0 };
    // fixLeftEdge 只在還能往左補時開(拉到最左就是補的時機);補不了或補完就關,第一根可以拖到空白處、它的箭頭不被圖邊切掉
    const releaseLeftEdge = function () {
      ts.applyOptions({ fixLeftEdge: false });
    };
    if (!src) releaseLeftEdge();
    live.cancelEarlier = function () {
      clearTimeout(E.timer);
    };
    const stale = function () {
      return live !== mine;
    };
    ts.subscribeVisibleLogicalRangeChange(function () {
      applyMarks();
      if (!E.done) scheduleEarlier();
    });
    if (!src) return;

    function setMore(text) {
      moreEl.textContent = text || "";
      moreEl.hidden = !text;
    }
    function exhaust() {
      E.done = true;
      releaseLeftEdge();
      if (sub5 && candles.length >= SUB5_MAX_BARS && S.manifest && pendingChunks(S.manifest, S.loaded, candles[0].time).length) {
        setMore(t("tr.historyCapped", { n: fmtBarCap(SUB5_MAX_BARS, document.documentElement.lang) }));
      } else if (S.manifest && S.manifest.truncated) setMore(t("tr.historyTruncated"));
    }
    function failedOnce() {
      E.fails += 1;
      if (E.fails >= EARLIER_MAX_FAILS) exhaust();
      else E.coolUntil = Date.now() + EARLIER_RETRY_MS;
    }
    function scheduleEarlier() {
      clearTimeout(E.timer);
      E.timer = setTimeout(checkEarlier, EARLIER_SETTLE_MS);
    }
    function checkEarlier() {
      if (!E.user || E.busy || E.done || !S.manifest || stale() || Date.now() < E.coolUntil) return;
      const range = ts.getVisibleLogicalRange();
      if (!range) return;
      // panes 的 warmup 點可能早於第一根 K 棒,logical 0 不一定是 candles[0]
      let first = ts.timeToIndex(candles[0].time, true);
      if (first === null || first === undefined) first = 0;
      if (!nearLeftEdge(range.from, first)) return;
      if (sub5 && candles.length >= SUB5_MAX_BARS) {
        exhaust();
        return;
      }
      loadEarlier(Math.max(1, first - range.from + EARLIER_NEAR));
    }
    // LWC 沒有 prepend:setData 整串,再用 timeToIndex 量出原第一根的位移,把原本看著的範圍移回去(畫面不跳)。
    // enableConflation 開著時對既有 series 再 setData 會丟 "Value is null"(LWC 5.2.1,網頁 execReplaceData 的實測):換資料前先關
    function prepend(older, paneOlder, paneBreaks, paneShapes) {
      const firstTime = candles[0].time;
      const range = ts.getVisibleLogicalRange();
      const before = ts.timeToIndex(firstTime, true);
      ts.applyOptions({ enableConflation: false });
      try {
        if (older.length) {
          const merged = older.concat(candles);
          for (let i = 0; i < merged.length; i++) candles[i] = merged[i];
          built.series.setData(candles);
        }
        paneOlder.forEach(function (pts, i) {
          if (!pts.length && !paneShapes[i].length) return;
          built.panes[i].points = pts.concat(built.panes[i].points);
          built.paneLines[i].setData(built.panes[i].points);
          if (!built.panes[i].breaks) return;
          paneBreaks[i].forEach(function (x) { built.panes[i].breaks.add(x); });
          if (built.panes[i].shapes) built.panes[i].shapes = paneShapes[i].concat(built.panes[i].shapes);
          if (built.pieceLines[i]) built.pieceLines[i].setLine(built.panes[i]);
        });
      } finally {
        ts.applyOptions({ enableConflation: true });
      }
      const after = ts.timeToIndex(firstTime, true);
      if (range) {
        const shift = before !== null && before !== undefined && after !== null && after !== undefined ? after - before : older.length;
        ts.setVisibleLogicalRange({ from: range.from + shift, to: range.to + shift });
      }
    }
    // 這一批合進來:K 線與指標線往前接、成交併進來,tracks / 箭頭 / 連線 / 地圖 / 清單 / 筆數整批重算。
    // 就算沒帶新成交也重算:第一根 K 棒之前「不上圖」的事件要以新的第一根重判。清單重建,選取一併清掉
    function mergeChunks(chunks, datas) {
      const known = new Set();
      S.tailTrades.concat(S.extraTrades).forEach(function (tr) {
        known.add(tr.ts);
      });
      const m = mergeOlder(candles[0].time, built.panes, known, datas);
      if (mine.cancelSized) mine.cancelSized(); // 晚到的初始視野不能蓋掉剛移回去的範圍
      prepend(m.older, m.paneOlder, m.paneBreaks, m.paneShapes);
      if (m.trades.length) {
        S.extraTrades = S.extraTrades.concat(m.trades).sort(function (a, b) {
          return a.ts - b.ts;
        });
      }
      chunks.forEach(function (c) {
        S.loaded.add(c.id);
      });
      retrack();
      S.markers = buildMarkers(S.tracks, candles, token("--ink"));
      indexMarkers();
      if (built.art) {   // 索引都位移了:還是原本那一筆(照最後一筆成交認),範圍不動
        const old = built.art.view, end = old.live ? null : old.track.points[old.track.points.length - 1].ts;
        const same = S.tracks.find(function (tr) { return tr.points.some(function (q) { return q.ts === end; }); }) || S.tracks[S.tracks.length - 1];
        built.art.show(old.live ? liveView(old.shape, built.panes, candles) : tradeView(same, built.panes, candles));
        indexPast();
        showMarks();
      } else {
        built.markersApi.setMarkers(S.marksOn ? S.markers : []);
        built.segments.setSegs(buildSegments(S.tracks, candles));
        built.segments.setBand(null);
      }
      selected = null;
      mountList();
      if (built.art) lightRows();
      countEl.textContent = t("tr.count", { n: S.trades.length });
      if (map) map.redraw();
    }
    // 塊必須相接著合:某塊失敗,比它更遠的成功塊也先丟(不然中間留洞,之後那塊全部早於新的第一根、永遠合不進去)
    function loadEarlier(needBars) {
      const chunks = nextChunks(S.manifest, S.loaded, candles[0].time, needBars, candles.length, sub5);
      if (!chunks.length) {
        exhaust();
        return;
      }
      E.busy = true;
      setMore(t("tr.loadEarlier"));
      const hash = S.manifest.hash;
      Promise.all(
        chunks.map(function (c) {
          return Promise.resolve()
            .then(function () {
              return src.chunk(c.id, hash);
            })
            .then(
              function (r) {
                if (r && r.code === "STALE") return "stale";
                return r && r.code === "OK" && r.data && typeof r.data === "object" ? r.data : null;
              },
              function () {
                return null;
              }
            );
        })
      ).then(function (results) {
        if (stale()) return;
        E.busy = false;
        setMore("");
        // 回測重跑把整包分塊換掉了:手上的接不上現在的尾端,停在這裡(重新打開這支就是新的一包)
        if (results.indexOf("stale") >= 0) {
          exhaust();
          return;
        }
        const okChunks = [];
        const datas = [];
        let bad = false;
        results.forEach(function (r, i) {
          if (bad || !r) {
            bad = true;
            return;
          }
          okChunks.push(chunks[i]);
          datas.push(r);
        });
        let merged = false;
        if (datas.length) {
          try {
            mergeChunks(okChunks, datas);
            merged = true;
            E.fails = 0;
          } catch (e) {
            console.error("[report-trades] earlier", e);
            bad = true;
          }
        }
        if (bad) failedOnce();
        if (merged) scheduleEarlier();
      });
    }

    // 一打開的範圍(左緣可能正好在第一根)不觸發:補完畫面會位移一次,等於一打開就跳一下。在圖、地圖或清單上動過才開始判
    function arm() {
      if (E.user) return;
      E.user = true;
      scheduleEarlier();
    }
    ["pointerdown", "wheel", "touchstart", "keydown"].forEach(function (ev) {
      root.addEventListener(ev, arm, { capture: true, passive: true });
    });
    Promise.resolve()
      .then(function () {
        return src.manifest();
      })
      .then(
        function (r) {
          if (stale()) return;
          const m = r && r.code === "OK" ? sanitizeManifest(r.manifest) : null;
          if (!m) {
            E.done = true;
            releaseLeftEdge();
            return;
          }
          S.manifest = m;
          checkEarlier(); // 等回應時可能已經拉到左緣,不必等他再拉一次
        },
        function () {
          E.done = true;
          releaseLeftEdge();
        }
      );
  }

  // 圖 → 表:hover 箭頭亮對應的列,點箭頭等於點那一列。先認 LWC 的 hoveredObjectId(箭頭本體);
  // 沒中再找游標水平 6px 內、垂直落在箭頭那一側的最近一個。箭頭收起來(marksShown)時兩件事都不做——畫面上沒有可指的東西
  const HIT_PX = 6;
  const HIT_PX_TRADE = 12;   // 有圖形的策略:淡箭頭是換筆的入口,熱區 24px 寬
  const HIT_Y = 30;
  function wireChartToList(built, host, S) {
    const ts = built.chart.timeScale();
    function markerAt(param) {
      if (!S.marksOn || !param.point || param.paneIndex !== 0) return null;
      if (param.hoveredObjectId && S.byId.has(param.hoveredObjectId)) return S.byId.get(param.hoveredObjectId);
      if (typeof param.logical !== "number") return null;
      const candles = S.candles;
      const idx = Math.max(0, Math.min(candles.length - 1, Math.round(param.logical - built.base())));
      const px = param.point.x;
      const py = param.point.y;
      const hit = nearestMarker(
        built.art ? S.shown : S.markers,
        candles[idx].time,
        function (m) {
          const x = ts.timeToCoordinate(m.time);
          return x === null ? Infinity : Math.abs(x - px);
        },
        function (m) {
          const c = candles[snapIndex(m.time, candles)];
          const y = built.series.priceToCoordinate(m.position === "aboveBar" ? c.high : c.low);
          if (y === null) return false;
          return m.position === "aboveBar" ? py <= y + 2 && py >= y - HIT_Y : py >= y - 2 && py <= y + HIT_Y;
        },
        built.art ? HIT_PX_TRADE : HIT_PX
      );
      if (hit || !built.art) return hit;
      const past = built.art.pastAt(px, py);   // 沒點到箭頭:圖形的線也算,別筆的淡線是換筆的入口
      return past < 0 ? null : S.byId.get(pointId(past, 0)) || null;
    }
    built.chart.subscribeCrosshairMove(function (param) {
      const m = markerAt(param);
      S.list.hot(m ? m.id : null);
      host.classList.toggle("is-onmark", !!m);
    });
    built.chart.subscribeClick(function (param) {
      const m = markerAt(param);
      if (!m) return;
      const parts = /^p(\d+)_\d+$/.exec(m.id);
      if (parts) S.list.pick(Number(parts[1]), m.id, true);
    });
  }

  window.BlaveReport = window.BlaveReport || {};
  window.BlaveReport.renderTrades = renderTrades;
  // 純函式另外掛出來,只為了讓 node 腳本能不靠 DOM 直接驗;app 本身不用
  window.BlaveReport._tradesPure = {
    sanitizeCandles: sanitizeCandles,
    sanitizeTrades: sanitizeTrades,
    sanitizePanes: sanitizePanes,
    linePieces: linePieces,
    shapeOf: shapeOf,
    levelPath: levelPath,
    tradeView: tradeView,
    liveView: liveView,
    viewPrices: viewPrices,
    viewRange: viewRange,
    sameRange: sameRange,
    roomShown: roomShown,
    pastShapes: pastShapes,
    pastIn: pastIn,
    tradeMarkers: tradeMarkers,
    TradeArt: TradeArt,
    figureName: figureName,
    openingTrack: openingTrack,
    liveShape: liveShape,
    PiecesPrimitive: PiecesPrimitive,
    assignPanes: assignPanes,
    startPosition: startPosition,
    buildTracks: buildTracks,
    buildMarkers: buildMarkers,
    buildRows: buildRows,
    buildSegments: buildSegments,
    trackBarRange: trackBarRange,
    pickView: pickView,
    trackSpan: trackSpan,
    trackPnl: trackPnl,
    initialRange: initialRange,
    clampRange: clampRange,
    mapBars: mapBars,
    nearestMarker: nearestMarker,
    sanitizeManifest: sanitizeManifest,
    pendingChunks: pendingChunks,
    nextChunks: nextChunks,
    nearLeftEdge: nearLeftEdge,
    mergeOlder: mergeOlder,
    mergedTrades: mergedTrades,
    marksShown: marksShown,
    countMarkersIn: countMarkersIn,
    fmtBarCap: fmtBarCap,
    SUB5_MAX_BARS: SUB5_MAX_BARS,
    intervalSec: intervalSec,
    fmtAmount: fmtAmount,
    fmtTime: fmtTime,
    isDailyOrAbove: isDailyOrAbove,
    needsYear: needsYear,
    fmtPrice: fmtPrice,
  };
})();
