"""Lines the user drew on TradingView: read a pasted drawing or a picture of the chart, and turn its idea into a rule
a backtest can run.
Tests: tests/check_drawings.py. How to use it: references/drawn-lines.md.

    python3 -m lib.drawings tmp/inbound/tradingview-drawing.json      # what was pasted, as JSON, and which bars lib has for it
    python3 -m lib.drawings --chart BINANCE:BTCUSDT 4h                # the same for a chart seen in a picture: which bars lib has
    python3 -m lib.drawings <file> --no-symbol                        # the fetcher it named says that symbol does not exist

A drawn line is hindsight: its second anchor is only a swing once later bars have turned, and the
person drew it after seeing them. So the pasted line itself is never backtested. `calibrate` measures
which swings the user picks; `swing_lines` / `channel_lines` redraw that kind of line on every bar from
confirmed swings only; `line_events` says when price broke, retested or bounced off it.
"""
import hashlib
import html
import json
import logging
import os
import re
import sys
import time

import numpy as np
import pandas as pd

MAX_CHARS = 2_000_000
MAX_DRAWINGS = 50
MAX_AHEAD = 1000      # bars a drawing may run past the last one; more is a misread position
MAX_POINTS = 40       # of one drawing: a brush stroke has hundreds
# TradingView's class name → (our kind, points it needs). Everything else is "other": its name and points, never guessed.
TOOLS = {
    "LineToolTrendLine": ("trend", 2), "LineToolRay": ("trend", 2), "LineToolExtended": ("trend", 2),
    "LineToolInfoLine": ("trend", 2), "LineToolTrendAngle": ("trend", 2),
    "LineToolHorzLine": ("level", 1), "LineToolHorzRay": ("level", 1),
    "LineToolRectangle": ("zone", 2),
    "LineToolParallelChannel": ("channel", 3), "LineToolFibRetracement": ("fib", 2),
    "LineToolTrianglePattern": ("triangle", 4),
    "LineToolVertLine": ("mark", 1), "LineToolArrowMarkUp": ("mark", 1), "LineToolArrowMarkDown": ("mark", 1),
    "LineToolHeadAndShoulders": ("shoulders", 7),
}
DRAWN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "drawings")
# what the user may call a drawing (`tell`'s `called`), and what one that was read is called: (zh, en)
CALLED = {"triangle": ("三角形", "triangle"), "wedge": ("楔形", "wedge"), "flag": ("旗形", "flag"), "channel": ("通道", "channel"), "double bottom": ("雙底", "double bottom"), "double top": ("雙頂", "double top"),
          "inverse head and shoulders": ("頭肩底", "inverse head and shoulders"), "head and shoulders": ("頭肩頂", "head and shoulders"), "rectangle": ("矩形", "rectangle"), "trend line": ("斜線", "sloped line"),
          "horizontal line": ("水平線", "horizontal line"), "fibonacci": ("斐波那契", "Fibonacci"), "box": ("多空單框", "position box")}
SAID = ("long", "short", "break", "retest", "bounce", "support", "resistance", "rising", "falling", "spot")
SHAPES = {"double": 3, "shoulders": 5, "flag": 3}       # figures given by their corners, left to right
POKE = 0.5            # how far a wick may poke through a drawn line, in usual bar heights
CHANNEL_OFF = 0.15    # how far the rule's edges may be from a drawn channel's, in channel widths
TURNS = (2, 3, 4, 5, 6, 8, 10, 13)         # how far price came back, in usual bar heights, for a turn to count: tried on a shape
SHAPE_OFF = 0.35      # a shape drawn on the bodies: how far a turn may stand from the rule's own, each as a share of its figure's height
SHAPE_LEVEL = 0.1     # …one bottom drawn lower than the other by more than this is the market's lower one too
PAST_TAIL = 12        # bars the chart shows after a figure the rule left: report-trades.js › PAST_TAIL
SHAPE_NEAR = 3        # …the bars around a drawn point its turn is looked for in, or a sixteenth of the drawing's length
WIDER = 2.5           # a figure whose turns lie this many times further apart than what was drawn is not the one they drew
SHAPE_LEAST = 0.4     # …and how much of the height of the rule's figure the drawn one has at least: less is another, smaller one
LIKE = 0.05           # how far the rule's line may be from a drawn one, at the worse end, to be called similar: of the picture's height (`_height`)
OFFSET_BARS = 1.5     # a line drawn clear of the swings is still like theirs up to this many usual bar heights away: past it any line would pass
OFFSET_MOST = 3.0     # up to here the rule still goes by their distance, the closest there is, but is not called similar
LEVEL_BARS = 0.5      # highs (lows) this close, in usual bar heights, are one level
RULE = {"RISING": None, "POKE": 0.0, "TOL_BARS": LEVEL_BARS, "PITCH": None, "WIDTH": None, "OFFSET": 0.0, "DOWN": False, "OPTIONS": {}}      # a constant `use` leaves out
FLAT, TILTED = 0.08, 0.20       # a line that moves less than this over its length, of the picture's height: level; up to the second: either
_NAME_RE = re.compile(r"LineTool[A-Za-z0-9]{1,40}")
_SYMBOL_RE = re.compile(r"[A-Za-z0-9_.!:\-/]{1,40}")
_INTERVAL_RE = re.compile(r"\d{0,4}[SDWMH]?")
_CLIP_RE = re.compile(r"data-tradingview-clip\s*=\s*(\"[^\"]*\"|'[^']*')", re.I)


# ── reading a pasted drawing ──────────────────────────────────────────────────
def interval_of(tv):
    """TradingView's resolution ("240", "D", "1W") as Blave's interval ("4h", "1d", "1w"); None when there is none."""
    m = re.fullmatch(r"(\d*)([SDWMH]?)", str(tv or "").upper())
    if not m or not (m[1] or m[2]):
        return None
    n = int(m[1] or 1)
    if n == 0:
        return None
    if m[2] == "":
        return f"{n // 1440}d" if n % 1440 == 0 else f"{n // 60}h" if n % 60 == 0 else f"{n}m"
    return {"S": None, "H": f"{n}h", "D": f"{n}d", "W": f"{n}w", "M": f"{n}M"}[m[2]]


def _num(v):
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    try:
        v = float(v)
    except OverflowError:
        return None
    return v if np.isfinite(v) else None


def _symbol(v):
    """"BINANCE:BTCUSDT", also from the adjusted form ={"symbol":"NASDAQ:AAPL","adjustment":"splits"}; else None."""
    if isinstance(v, str) and v.startswith("={"):
        try:
            v = json.loads(v[1:]).get("symbol")
        except (ValueError, RecursionError):
            return None
    return v if isinstance(v, str) and _SYMBOL_RE.fullmatch(v) else None


def _clip(text):
    text = text.strip()
    if len(text) > MAX_CHARS:
        raise ValueError("the pasted drawing is too large to be one")
    m = None if text.startswith("{") else _CLIP_RE.search(text)    # JSON is read as it is: a note in it cannot pose as the clip
    if m:
        text = html.unescape(m[1][1:-1])
    try:
        clip = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("this is not a drawing copied from TradingView") from None
    if not isinstance(clip, dict) or not isinstance(clip.get("sources"), list):
        raise ValueError("this is not a drawing copied from TradingView")
    return clip


def _in_time(pts):
    return sorted(pts, key=lambda p: (p["time"], p["bars_ahead"]))


def parse(text):
    """{"drawings": [...], "skipped": how many past MAX_DRAWINGS} from the pasted clip (the HTML or its JSON).
    `kind` "other" = no rule of its own here: its points come in the order they were drawn, thinned to MAX_POINTS.

    Only whitelisted fields come out: labels and notes on a chart are other people's free text and are
    dropped, never passed on to the agent.
    """
    clip = _clip(text)
    out = []
    for item in clip["sources"][:MAX_DRAWINGS]:
        src = item.get("source") if isinstance(item, dict) else None
        src = src if isinstance(src, dict) else item if isinstance(item, dict) else {}
        tool = src.get("type") if isinstance(src.get("type"), str) else ""
        tool = tool if _NAME_RE.fullmatch(tool) else "unknown"
        kind, need = TOOLS.get(tool, ("other", 0))
        state = src.get("state") if isinstance(src.get("state"), dict) else {}
        pts = []
        for p in src.get("points") if isinstance(src.get("points"), list) else []:
            t, price = (_num(p.get("time_t")), _num(p.get("price"))) if isinstance(p, dict) else (None, None)
            ahead = int(_num(p.get("offset")) or 0) if isinstance(p, dict) else 0
            if t is None or price is None or not 0 < t < 4e9 or ahead > MAX_AHEAD:
                if kind == "other":
                    continue
                pts = []
                break
            # offset = bars past the last one the chart had: time_t is that last bar, not the anchor
            pts.append({"time": pd.Timestamp(t, unit="s").strftime("%Y-%m-%d %H:%M"), "price": price,
                        "bars_ahead": ahead})
        if len(pts) < need:
            kind, pts = "other", []
        elif kind == "other":
            pts = [pts[i] for i in np.linspace(0, len(pts) - 1, min(len(pts), MAX_POINTS)).astype(int)] if pts else []
        elif kind == "triangle":         # corner to corner: every other one is on the same line
            pts = _in_time(pts[:4])
            pts = pts[::2] + pts[1::2]
        elif kind == "shoulders":        # its first and last point are where the neck line's sides start and end
            whole = _in_time(pts[:7])
            pts = whole[1:6]
        else:
            pts = _in_time(pts[:2]) + pts[2:need]
        iv = str(state.get("interval") or "").upper()
        out.append({"tool": tool, "kind": kind, "points": pts,
                    "symbol": _symbol(state.get("symbol")),
                    "interval": interval_of(iv) if _INTERVAL_RE.fullmatch(iv) else None, **({"drawn": whole} if kind == "shoulders" else {})})
    return {"drawings": out, "skipped": max(0, len(clip["sources"]) - MAX_DRAWINGS)}


# ── does lib have bars for it ─────────────────────────────────────────────────
# TradingView's exchange prefix → market. The only copy; a prefix that is not here is "other", never a guess.
PREFIXES = {
    "crypto": "BINANCE BINANCEUS BYBIT OKX BITGET BINGX KUCOIN COINBASE KRAKEN GATEIO GATE MEXC BITFINEX BITSTAMP HTX HUOBI "
              "BITMART BITMEX DERIBIT HYPERLIQUID PHEMEX BITHUMB UPBIT GEMINI CRYPTOCOM CRYPTO COINEX POLONIEX WHITEBIT BLOFIN",
    "us_stock": "NASDAQ NYSE AMEX BATS OTC",
    "tw_stock": "TWSE TPEX",
    "tw_futures": "TAIFEX",
    "hk_stock": "HKEX",
    "cn_stock": "SSE SZSE",
    "jp_stock": "TSE",
    "futures": "CME CME_MINI CBOT CBOT_MINI COMEX COMEX_MINI NYMEX NYMEX_MINI ICEUS ICEEUR EUREX SGX OSE",
    "forex": "FX FX_IDC OANDA FOREXCOM SAXO PEPPERSTONE ICMARKETS CAPITALCOM",
    "index": "TVC SP DJ INDEX HSI CRYPTOCAP",
}
_MARKET = {p: m for m, names in PREFIXES.items() for p in names.split()}
_CURRENCY = "USD|EUR|JPY|GBP|AUD|NZD|CAD|CHF|CNH|CNY|HKD|SGD|TWD|KRW|SEK|NOK|DKK|MXN|ZAR|TRY|PLN|CZK|HUF|THB|INR|ILS"
_PAIR_RE = re.compile(f"(?:{_CURRENCY}){{2}}")       # brokers also quote gold and indices under the same prefix
_GAP_INTERVALS = ("1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "1d", "1w")
_DAY = 1440
# (market, root) → fetcher and the bar lengths it returns, in minutes. root None = any symbol of that market.
_SOURCES = {
    ("crypto", None): [("fetch_kline", {1: "1min", 3: "3min", 5: "5min", 15: "15min", 30: "30min", 60: "1h", 120: "2h", 240: "4h", 360: "6h", 480: "8h", 720: "12h", _DAY: "1d"})],
    ("tw_stock", None): [("fetch_twstock_ohlcv", {1: "1m", 5: "5m", 15: "15m", 30: "30m", 60: "60m"}), ("fetch_twstock_price", {_DAY: "1d"})],
    ("tw_futures", None): [("fetch_twfutures_ohlcv", {1: "1m", 5: "5m", 15: "15m", 30: "30m", 60: "60m", _DAY: "1d"})],
    ("us_stock", None): [("fetch_usstock_price", {_DAY: "1d"})],
    ("forex", None): [("fetch_forex_price", {_DAY: "1d"})],
    ("index", "TAIEX"): [("fetch_twmarket_index", {_DAY: "1d"})],
    **{("futures", r): [("fetch_db_kline", {1: "ohlcv-1m", 60: "ohlcv-1h", _DAY: "ohlcv-1d"})] for r in ("CL", "GC", "BRN")},
}


def market_of(symbol):
    """"NASDAQ:AAPL" → "us_stock"; "other" when the prefix (or what it carries) is not known."""
    prefix, _, name = str(symbol or "").upper().partition(":")
    market = _MARKET.get(prefix, "other") if name else "other"
    if market == "tw_stock" and not name[:1].isdigit():
        return "index"
    if market == "forex" and not _PAIR_RE.fullmatch(name):
        return "other"
    return market


def _interval_minutes(interval):
    m = re.fullmatch(r"(\d+)([mhdwM])", interval or "")
    return int(m[1]) * {"m": 1, "h": 60, "d": _DAY, "w": 7 * _DAY, "M": 30 * _DAY}[m[2]] if m else None


def data_for(symbol, interval):
    """Which bars lib has for a drawing's symbol and interval.

    → {"fetch", "source_interval", "interval"} (source shorter than interval = resample it), or
      {"market", "interval", "why"}: "no_market" / "no_interval" / "no_symbol"; None when the drawing
      does not say its symbol or interval.
    """
    want = _interval_minutes(interval)
    if not symbol or not want:
        return None
    market = market_of(symbol)
    root = re.sub(r"\d*!$|[FGHJKMNQUVXZ]\d{1,4}$", "", str(symbol).upper().partition(":")[2])
    sources = _SOURCES.get((market, None)) or _SOURCES.get((market, root))
    if not sources:
        return {"market": market, "interval": interval, "why": "no_symbol" if any(m == market for m, _ in _SOURCES) else "no_market"}
    best = max(((mins, name, label) for name, bars in sources for mins, label in bars.items() if want % mins == 0), default=None)
    if best is None:
        return {"market": market, "interval": interval, "why": "no_interval"}
    return {"fetch": best[1], "source_interval": best[2], "interval": interval}


GAPS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "data_gaps.jsonl")
_GAPS_MAX_BYTES = 256 * 1024


def _note_gap(gap):
    """Desktop only: one line with the category, never the symbol. → True when it was written."""
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        return False
    return _append(GAPS_PATH, {"market": gap["market"],
                               "interval": gap["interval"] if gap["interval"] in _GAP_INTERVALS else "other", "why": gap["why"]})


def _append(path, row):
    row = {"ts": int(time.time() * 1000), **row}
    try:
        if os.path.exists(path) and os.path.getsize(path) > _GAPS_MAX_BYTES:
            return False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "ab") as f:      # O_NOFOLLOW: a symlinked file must not carry the line out of the workspace
            f.write((json.dumps(row, separators=(",", ":")) + "\n").encode("utf-8"))
        return True
    except OSError:
        return False


# ── a line read off a picture of the chart ────────────────────────────────────
class ReadAgain(ValueError):
    """What was read off the picture cannot be right: read it again. Not a fault of Blave (lib/error_report.py leaves it out)."""


BAR_PX = 3.0          # a candle narrower than this in the picture: 1.5 pixels of reading error put an end on another one
EDGE_PX = 20          # an end this near the chart's left or right edge may be cut off there; the gap before the price labels is about as wide


def _with_future(idx):
    """idx and the bars still to come, so that a place right of the last bar has a number and a time. The fullest of
    the last four weeks, repeated: a market's closed hours stay out, as on the chart."""
    step, week, n = pd.Series(idx).diff().median(), pd.Timedelta(days=7), max(500, len(idx))
    if step < week and idx[-1] - idx[0] >= week:
        weeks = [idx[(idx > idx[-1] - (j + 1) * week) & (idx <= idx[-1] - j * week)] + j * week for j in range(4)]
        last = max(weeks, key=len)
        later = np.concatenate([(last + (j + 1) * week).to_numpy() for j in range(-(-n // len(last)))])
    else:
        later = [idx[-1] + step * (j + 1) for j in range(n)]
    return idx.append(pd.DatetimeIndex(later))


def _axis(pairs, name, need):
    pts = sorted({(float(p), float(v)) for p, v in pairs})
    if not np.isfinite(pts).all():
        raise ReadAgain(f"{name}: a label or its position is not a number")
    if len({p for p, _ in pts}) < need or len({v for _, v in pts}) < need:
        raise ReadAgain(f"{name}: at least {need} different labels are needed")
    return np.array([p for p, _ in pts]), np.array([v for _, v in pts])


def from_picture(df, kind, points, times, prices, symbol=None, interval=None, utc_offset=None, high=None, low=None,
                 tag_times=(), tag_prices=(), unchecked=False, drawn=(), chart=None):
    """A drawing, in the shape `parse` gives, from positions read off a picture of the user's chart.

    df         : bars of the chart's symbol and interval, from before the picture's left edge to now
    kind       : "trend", "level", "zone", "channel", "triangle", "fib", "box", "double", "shoulders", "flag" or "mark"; "figure" for any other shape
    points     : (x, y) in pixels: both ends of the line, two opposite corners of a rectangle, any one point of a level;
                 a channel or a triangle (wedges too): both ends of one line, then both ends of the other; "fib": where it starts and where it ends;
                 "box" (long / short position): its left edge at the entry price, then any point at the stop, at the target;
                 "double" (bottom or top): first turn, the turn between, second turn; "shoulders": left shoulder, neck, head, neck, right
                 shoulder, or all 7 points of TradingView's own tool; "flag" (pennant): foot of the pole, its tip, the last turn of the flag before the break;
                 "mark": one point for each vertical line, arrow or circle that marks a moment; a figure: its corners in the order drawn
    times      : (x, "2026-12-01") for two or more labels of the time axis, far apart; intraday "2026-12-01 08:00".
                 Labels right of the last bar are used only when fewer than two are left of it
    prices     : (y, price) for three or more labels of the price axis, far apart. Linear or logarithmic is worked out
    utc_offset : hours of the chart's clock (bottom right, UTC+8 → 8). Intraday bars need it, others ignore it
    high, low  : (x, y) of the tip of the highest and of the lowest candle in the picture. Both are looked up in df: a
                 month, a time zone, a symbol or a price scale that was misread puts them on bars with other prices.
    chart      : (x where the chart's own area begins, x where the column of price labels begins). A line that runs out of the picture
                 seems to end there: an end within EDGE_PX of either is refused. Not needed with tags, nor for a level, a rectangle or marks
    tag_times, tag_prices : what the coloured tags on the two axes say while the drawing is selected: one time and one
                 price for each of `points`, in any order. They are the drawing's exact values and replace what the
                 pixels give; they count as labels too, so `times` may be empty and `prices` needs one less for each
    drawn      : "double", "shoulders", "flag": every corner of what the user drew, left to right, the first and the last stroke included, when
                 there is more to it than `points`. Only the picture shows it (`show`), no rule reads it. A corner that cannot be read: leave it out
    unchecked  : True = `high` and `low` are not looked at, `chart` is. Only for a picture to ask the user about, never for a backtest
    A picture whose candles are narrower than BAR_PX is refused, `unchecked` or not, unless the tags say the times; a level or a rectangle goes by price alone.
    `checked` in the result is True when high and low were both given and agree. Not both → ReadAgain, unless `unchecked`, which is never `checked`:
    the tags say where the drawing is, not that these are the bars of the chart's symbol.
    Point times come out in UTC (`utc_offset` is kept in the result); `at` is the same moment on the chart's own clock,
    the one to say to the user. A point right of the last bar has that bar's `time` and `bars_ahead` = how many bars
    later; its `at` is the later moment. Raises ReadAgain (a ValueError) when the labels do not agree with each other or
    with the bars: read them again, never go on.
    """
    need = {"trend": 2, "level": 1, "zone": 2, "channel": 4, "triangle": 4, "fib": 2, "box": 3, **SHAPES, "mark": max(1, len(points)), "figure": max(2, len(points))}.get(kind)
    if not need:
        raise ValueError(f"kind must be 'trend', 'level', 'zone', 'channel', 'triangle', 'fib', 'box', 'double', 'shoulders', 'flag', 'mark' or 'figure', got {kind!r}")
    if len(points) < need:
        raise ReadAgain(f"a {kind} needs {need} point(s)")
    try:
        spots = np.array([*points, *drawn], float).reshape(-1, 2)
    except (TypeError, ValueError):
        spots = np.array([[np.nan, np.nan]])
    if not np.isfinite(spots).all():
        raise ReadAgain("a position is not a number: every point is (x, y) in pixels; a corner that cannot be read is left out of drawn=")
    if (spots < -8).any():       # a few pixels: a tip at the very edge is not read to the pixel
        raise ReadAgain("a position is outside the picture")
    if len(drawn) > MAX_POINTS:
        raise ReadAgain(f"{len(drawn)} corners in drawn=: only those where the stroke turns, {MAX_POINTS} at most")
    if len(points) == {"shoulders": 7, "double": 5}.get(kind):      # with a start and an end outside its turns, as TradingView's own tool has
        drawn, points = drawn or sorted(points), sorted(points)[1:-1]
    if kind in SHAPES and len(points) > need:
        raise ReadAgain(f"a {kind} is read by {need} turns, got {len(points)} points: those {need} in points, every corner that was drawn in drawn=")
    points = points[:need]
    drawn = _with_turns(drawn, points) if kind in SHAPES and drawn else []
    untagged = kind in ("channel", "triangle", "box", "mark", *SHAPES)
    if untagged and (tag_times or tag_prices):
        raise ReadAgain(f"a {kind} has fewer tags than points: leave tag_times and tag_prices out")
    if len(tag_times) not in (0, need) or len(tag_prices) not in (0, need):
        raise ReadAgain(f"tag_times and tag_prices: one for each point ({need}), or none")
    tags = dict(zip(sorted(range(need), key=lambda n: points[n]), sorted(tag_times, key=pd.Timestamp)))      # left to right
    worth = dict(zip(sorted(range(need), key=lambda n: -points[n][1]), sorted(map(float, tag_prices))))
    checked = high is not None and low is not None and not unchecked
    if not checked and not unchecked:
        raise ReadAgain("high and low are missing: read the tips of the highest and of the lowest candle in the picture, they are how a misread month and bars of another symbol are caught")
    if not tags and kind not in ("level", "zone", "mark"):      # `unchecked` too: they may say yes to a picture of an end that was cut off
        try:
            left, right = map(float, chart)
        except (TypeError, ValueError):
            raise ReadAgain("chart is missing: chart=(x where the chart's own area begins, x where the column of price labels begins)") from None
        at = spots[:, 0]
        if not left < right or at.min() < left - EDGE_PX or at.max() > right + EDGE_PX:
            raise ReadAgain("chart does not hold every point: its two x, or a point, are misread")
        if at.min() < left + EDGE_PX or at.max() > right - EDGE_PX:
            raise ReadAgain(f"OFF THE PICTURE: a point is right at the {'left' if at.min() < left + EDGE_PX else 'right'} edge of the chart, so the drawing may go on where it cannot be seen. "
                            f"Leave their chart as it is: ask them to zoom out{'' if untagged else ' or select the line'} (references/drawn-lines.md, step 4b). A ray that still "
                            "reaches the edge → two points on it well inside the picture")
    times = list(times) + [(points[n][0], v) for n, v in tags.items()]
    prices = list(prices) + [(points[n][1], v) for n, v in worth.items()]
    idx = _naive(df)
    cal = _with_future(idx)
    step = pd.Series(idx).diff().median()
    daily = step >= pd.Timedelta(days=1)
    if not daily and utc_offset is None:
        raise ReadAgain("utc_offset is missing: read the clock at the bottom right of the chart (UTC+8 -> 8)")
    shift = pd.Timedelta(hours=0 if daily else utc_offset)
    marks = []
    for x, label in times:
        t = pd.Timestamp(label) - shift
        if t < idx[0] - 7 * step:
            raise ReadAgain(f"the bars start at {idx[0]}, after the time label {label}: fetch more history")
        marks.append((x, int(cal.searchsorted(t))))     # by count: a chart leaves closed days out, a calendar does not
    past = [m for m in marks if m[1] < len(idx)]
    x, bar = _axis(past if len(set(past)) > 1 else marks, "time axis", 2)
    per, zero = np.polyfit(x, bar, 1)
    if per <= 0 or np.max(np.abs(per * x + zero - bar)) > max(1.5, 5 * per):       # 5 pixels, where a candle is narrower than that
        raise ReadAgain("the time labels do not fit these bars: a label misread, or bars of another symbol, interval or time zone")
    if per * BAR_PX > 1 and not tags and kind not in ("level", "zone"):       # those two go by price alone
        raise ReadAgain(f"TOO DENSE: a candle is {1 / per:.1f} pixels wide here, {BAR_PX:g} are needed to tell which one an end is on. Leave their "
                        "chart as it is: the user selects the drawing (its tags are exact), or copies it (references/drawn-lines.md, step 4b)")
    y, price = _axis(prices, "price axis", 3)
    fits = []
    for to, back in ((lambda v: v, lambda v: v),) + (((np.log, np.exp),) if price.min() > 0 else ()):
        c = np.polyfit(y, to(price), 1)
        fits.append((float(np.max(np.abs(back(np.polyval(c, y)) - price)) / np.ptp(price)), c, back))
    off, c, back = min(fits, key=lambda f: f[0])
    if c[0] >= 0 or off > 0.02:
        raise ReadAgain("the price labels do not lie on one scale: a label or its position is misread")
    to = np.log if back is np.exp else (lambda v: v)
    reach = max(1, int(np.ceil(5 * per)))            # bars that 5 pixels cover
    beside = []                                      # how many bars the candle found is from where its tip was read
    for tip, col, best in ((high, "High", np.argmax), (low, "Low", np.argmin)):
        if not checked:
            break
        i = int(round(per * tip[0] + zero))
        first = max(0, i - reach, int(np.ceil(zero)))         # none left of the picture's edge
        seen = df[col].to_numpy(float)[first:max(0, i + reach + 1)]
        there = lambda s: abs((to(s[best(s)]) - c[1]) / c[0] - tip[1]) <= 0.02 * np.ptp(y)
        # scrolled back, the picture may end right of the tip, and higher bars after it are not in it: fewer of them, down to the one read
        seen = next((s for s in (seen[:n] for n in range(len(seen), max(0, min(i - first, len(seen) - 1)), -1)) if there(s)), None)
        if seen is None:
            raise ReadAgain(f"the {'highest' if col == 'High' else 'lowest'} candle of the picture is not at that place in these bars: "
                             "the month, the clock, the symbol or a label is misread")
        beside.append(first + int(best(seen)) - per * tip[0] - zero)
    if len(beside) == 2 and beside[0] * beside[1] > 0 and abs(sum(beside)) > 2 * max(1, BAR_PX * per):      # both off the same way, by more than a bar
        raise ReadAgain("the highest and the lowest candle both sit beside where they were read: the clock (utc_offset, bottom right) or a time label is misread")
    pts = []
    if not np.isfinite(np.array([*points, *drawn, *(q for q in (high, low) if q is not None)], float)).all():
        raise ReadAgain("a position is not a number")
    if (back(np.polyval(c, spots[:, 1])) <= 0).any():
        raise ReadAgain("a position is outside the picture: no price there")
    for n, (px, py) in enumerate([*points, *drawn]):
        i = int(round(per * px + zero))
        if n in tags:
            tag = int(cal.searchsorted(pd.Timestamp(tags[n]) - shift))
            if abs(tag - i) > max(2, reach) + max(0, tag - len(idx)) / 10:       # a holiday to come can put the count off a little
                raise ReadAgain(f"the tag {tags[n]} is not where the time axis has it: a tag or a label is misread")
            i = tag
        if not 0 <= i < min(len(cal), len(idx) + MAX_AHEAD):
            raise ReadAgain("a point is left of the first bar: fetch more history" if i < 0 else "a point is too far right of the last bar")
        pts.append({"time": idx[min(i, len(idx) - 1)].strftime("%Y-%m-%d %H:%M"),
                    "price": worth[n] if n in worth else float(f"{float(back(np.polyval(c, py))):.6g}"),
                    "bars_ahead": max(0, i - len(idx) + 1), "at": (cal[i] + shift).strftime("%Y-%m-%d %H:%M")})
    pts, drawn = pts[:need], pts[need:]
    if kind not in ("figure", "box"):       # a box: entry, stop, target are told apart by their order
        pts = _in_time(pts) if kind in SHAPES or kind == "mark" else _in_time(pts[:2]) + _in_time(pts[2:])
    if kind in ("trend", "channel", "triangle", "fib") and any(a["time"] == b["time"] and a["bars_ahead"] == b["bars_ahead"] for a, b in zip(pts[::2], pts[1::2])):
        raise ReadAgain("both ends fall on the same bar")
    out = {"tool": "picture", "kind": kind, "points": pts, "symbol": _symbol(symbol), "interval": interval,
           "utc_offset": shift / pd.Timedelta(hours=1), "checked": checked, **({"drawn": _in_time(drawn)} if drawn else {})}
    out["say"] = say_line(out)
    if os.environ.get("BLAVE_TV_READ_LOG"):       # development builds of the desktop app: what was read, to compare with what was drawn
        _append(os.environ["BLAVE_TV_READ_LOG"], {k: out[k] for k in ("symbol", "interval", "kind", "points", "checked")})
    return out


def _with_turns(drawn, turns, near=8):
    """The corners as drawn, in pixels, with the turns the rule reads among them: one read twice, a few pixels apart, is the turn."""
    apart = [q for q in drawn if not any(abs(q[0] - x) <= near and abs(q[1] - y) <= near for x, y in turns)]
    return sorted([*apart, *turns]) if apart else []


def _money(v):
    return f"{v:,.10f}".rstrip("0").rstrip(".")


def _px(v):
    """A price to six figures, never 1.2e+06."""
    return _money(float(f"{v:.6g}"))


def _pct(v):
    """A distance in percent to two figures, never 4.1e+02."""
    return f"{v:.2g}" if v < 99.5 else f"{v:,.0f}"


def say_line(drawing):
    """What was read, as the sentence for the user: {"zh", "en"}. The drawing's own points on the chart's own clock,
    never the swings `calibrate` found."""
    off, pts, kind = drawing.get("utc_offset") or 0, drawing["points"], drawing["kind"]
    price = [_money(p["price"]) for p in pts]
    lo, hi = (_money(f(p["price"] for p in pts)) for f in (min, max))
    if kind == "level":
        return {"zh": f"我讀到的水平線：價位 {price[0]}。", "en": f"The horizontal line I read: {price[0]}."}
    if kind == "zone":
        return {"zh": f"我讀到的矩形：{lo} 到 {hi}。", "en": f"The rectangle I read: {lo} to {hi}."}
    if kind == "box":
        long = pts[2]["price"] > pts[0]["price"]
        return {"zh": f"我讀到的{'多' if long else '空'}單框：進場 {price[0]}，停損 {price[1]}，目標 {price[2]}。",
                "en": f"The {'long' if long else 'short'} position I read: entry {price[0]}, stop {price[1]}, target {price[2]}."}
    at = [pd.Timestamp(p["at"]) for p in pts]
    clock = any(t.hour or t.minute for t in at)
    year = len({t.year for t in at}) > 1
    day = [f"{t.year}/" * year + f"{t.month}/{t.day}" + f" {t:%H:%M}" * clock for t in at]
    zh, en = (f"（{'台北時間' if off == 8 else f'UTC{off:+g}'}）", f" ({'Taipei time' if off == 8 else f'UTC{off:+g}'})") if clock else ("", "")
    zh_at, en_at = ([f"{d} {w} {v}" for d, v in zip(day, price)] for w in ("的", "at"))
    if kind == "trend":
        return {"zh": f"我讀到的線：{zh_at[0]} 到 {zh_at[1]}{zh}。", "en": f"The line I read: {en_at[0]} to {en_at[1]}{en}."}
    if kind == "mark":
        return {"zh": f"我讀到 {len(at)} 個標記：{'、'.join(day)}{zh}。", "en": f"I read {len(at)} mark{'s' * (len(at) > 1)}: {', '.join(day)}{en}."}
    if kind in SHAPES:
        top = pts[1]["price"] < pts[0]["price"]          # the bearish ones start at a high
        if kind == "double":
            return {"zh": f"我讀到的雙{'頂' if top else '底'}：{zh_at[0]} 和 {zh_at[2]}，中間 {price[1]}{zh}。",
                    "en": f"The double {'top' if top else 'bottom'} I read: {en_at[0]} and {en_at[2]}, {price[1]} between them{en}."}
        if kind == "shoulders":
            return {"zh": f"我讀到的頭肩{'頂' if top else '底'}：左肩 {zh_at[0]}，頭 {zh_at[2]}，右肩 {zh_at[4]}{zh}。",
                    "en": f"The {'' if top else 'inverse '}head and shoulders I read: left shoulder {en_at[0]}, head {en_at[2]}, right shoulder {en_at[4]}{en}."}
        return {"zh": f"我讀到的旗形：旗桿 {zh_at[0]} 到 {zh_at[1]}，旗面到 {zh_at[2]}{zh}。",
                "en": f"The flag I read: pole {en_at[0]} to {en_at[1]}, the flag to {en_at[2]}{en}."}
    if kind == "fib":
        return {"zh": f"我讀到的斐波那契：{zh_at[0]} 到 {zh_at[1]}{zh}。", "en": f"The Fibonacci I read: {en_at[0]} to {en_at[1]}{en}."}
    if kind == "triangle":
        return {"zh": f"我讀到兩條收攏的線：一條 {zh_at[0]} 到 {zh_at[1]}，另一條 {zh_at[2]} 到 {zh_at[3]}{zh}。",
                "en": f"I read two lines closing in: one {en_at[0]} to {en_at[1]}, the other {en_at[2]} to {en_at[3]}{en}."}
    if kind == "channel" and len(pts) == 3:      # copied from TradingView: one edge, and a point of the other
        return {"zh": f"我讀到的通道：一邊 {zh_at[0]} 到 {zh_at[1]}，另一邊經過 {zh_at[2]}{zh}。",
                "en": f"The channel I read: one edge {en_at[0]} to {en_at[1]}, the other through {en_at[2]}{en}."}
    if kind == "channel":
        return {"zh": f"我讀到的通道：一邊 {zh_at[0]} 到 {zh_at[1]}，另一邊 {zh_at[2]} 到 {zh_at[3]}{zh}。",
                "en": f"The channel I read: one edge {en_at[0]} to {en_at[1]}, the other {en_at[2]} to {en_at[3]}{en}."}
    return {"zh": f"我讀到的圖形：{zh_at[0]} 到 {zh_at[-1]}，最高 {hi}，最低 {lo}{zh}。",
            "en": f"The shape I read: {en_at[0]} to {en_at[-1]}, high {hi}, low {lo}{en}."}


# ── what the user has to say before a test ────────────────────────────────────
AT_LINE = 1.0         # price this close to a line on the last bar, in usual bar heights, is at it: a break and a bounce are both still open
FAR_LINE = 5.0        # further than this from a level, one side of it only is likely: what they said is checked though price once ran through it
PAST_LINE = 0.5       # further than this it is over or under the line, for what the user said to be wrong
BOTH_SIDES = 0.35     # a line no two swings redraw, with at least this share of the closes on each side, runs through price
CROSSED = 3           # closes that went from one side of a level to the other so often in 200 bars: neither a support nor a resistance, unless price has turned there twice since
FLAT_CHANNEL = 0.15   # a channel that moves less than this part of its height is flat
ASK_MOST = 2          # questions about one drawing, then it is tested
ASKED = ("words", "way", "unlike", "marks", "open")      # what `asked` names: the questions already put; "open" = the second try, in their own words
SPOT_ONLY = ("tw_stock", "hk_stock", "cn_stock", "jp_stock")      # cannot be sold short; a US stock is traded on its perpetual, which can
# Every word the user reads about a question, all of it here: (zh, en).
ASK_TEXT = {
    "unlike": ("還是要測嗎？", "Test it anyway?"), "unlike_on": ("還是要測嗎？", "Test it anyway?"),      # …_on: their points are on turns already
    "unlike_figure": ("你標記的點不在明顯的高低點上。", "Your points are not on clear highs and lows."),
    "unlike_figure_on": ("照規則找不到你畫的這個{shape}。", "The rule can't find the {shape} you drew here."),      # their points are on turns
    "level": ("價格就在這條線上，你想什麼時候進場？", "Price is right on this line. When would you get in?"),
    "zone": ("價格還在框裡，你想什麼時候進場？", "Price is still inside the box. When would you get in?"),
    "channel": ("這個通道是平的，你想什麼時候進場？", "This channel is flat. When would you get in?"),
    "through": ("價格在這條線上下都走過，要當壓力還是支撐？", "Price has been on both sides of this line. Is it resistance or support?"),
    "through_zone": ("價格在這個框上下都走過，要當壓力還是支撐？", "Price has been on both sides of this box. Is it resistance or support?"),
    "triangle": ("這個三角形，你想測哪一邊？", "Which side of this triangle do you want to test?"),
    "box": ("進場是突破前高，還是拉回前低？", "Is your entry a break of the last high, or a dip to the last low?"),
    "box_short": ("進場是跌破前低，還是反彈到前高？", "Is your entry a break of the last low, or a rally to the last high?"),
    "words_side": ("你說{said}，但我讀到的線在價格{where}面，要怎麼測？", "You said {said}, but the line I read is {where} the price. How should I test it?"),
    "words_side_zone": ("你說{said}，但我讀到的框在價格{where}面，要怎麼測？", "You said {said}, but the box I read is {where} the price. How should I test it?"),
    "words_turned": ("我讀到的線在價格{where}面，要怎麼測？", "The line I read is {where} the price. How should I test it?"),      # follows `long_only`
    "words_turned_zone": ("我讀到的框在價格{where}面，要怎麼測？", "The box I read is {where} the price. How should I test it?"),
    "words_dir_channel": ("你說{said}，但我讀到的通道是{read}的，要用這個嗎？", "You said {said}, but the channel I read is {read}. Use this one?"),
    "words_dir_fib": ("你說{said}，但我讀到的是{read}段，要用這段嗎？", "You said {said}, but the move I read is {read}. Use this one?"),
    "words_dir": ("你說{said}，但我讀到的線是{read}的，要用這條嗎？", "You said {said}, but the line I read is {read}. Use this one?"),
    "words_box": ("你說{said}，但我讀到的是{shape}，要怎麼測？", "You said {said}, but I read {a_shape}. How should I test it?"),
    "words_figure": ("你說{said}，但{shape}是{read}的圖形，要怎麼測？", "You said {said}, but {a_shape} is a {read} setup. How should I test it?"),
    "words_figure_fib": ("你說{said}，但{shape}是用來{read}的，要怎麼測？", "You said {said}, but {a_shape} is used to go {read}. How should I test it?"),
    "words_no_short_fib": ("你說做多，但{shape}是用來做空的。你想什麼時候買？一句話就好。", "You said long, but {a_shape} is used to go short. When would you buy? One sentence is enough."),
    "words_no_short": ("你說做多，但{shape}是做空的圖形。你想什麼時候買？一句話就好。", "You said long, but {a_shape} is a short setup. When would you buy? One sentence is enough."),
    "long_only_cash": ("台股和現貨在 Blave 只能做多。", "Taiwan stocks and spot are long only in Blave."),      # opens the question, when they said short
    "long_only": ("這次只測做多。", "This test is long only."),
    # after an answer
    "redraw_line": ("好，兩端放在明顯的高點或低點上，畫好跟我說。", "OK. Put the ends on clear highs or lows, and tell me when it's done."),
    "redraw_figure": ("好，每個點放在明顯的高低點上，畫好跟我說。", "OK. Put each point on a clear high or low, and tell me when it's done."),
    "redraw_said": ("好，畫好跟我說。", "OK. Tell me when it's done."),
    "other_line": ("要用哪條？說大概的價位，或在圖上點選它再跟我說。", "Which line, then? Give me a rough price, or select it on the chart and tell me."),
    "other_one": ("要用哪個？說大概的價位，或在圖上點選它再跟我說。", "Which one, then? Give me a rough price, or select it on the chart and tell me."),
    "only_level": ("價位應該是多少？", "What price should it be?"),
    "only_zone": ("哪一邊不對？說價位就行。", "Which edge is off? A price is enough."),
    "only_channel": ("哪一點不對？說日期或價位就行。", "Which point is off? A date or price is enough."),
    "pasted_one": ("在圖上選取要用的那個，複製後貼過來。", "Select the one you want on the chart, copy it and paste it here."),
    "only_line": ("哪一端不對？說日期或價位就行。", "Which end is off? A date or price is enough."),
    "pasted_line": ("在圖上選取要用的線，複製後貼過來。", "Select the line you want on the chart, copy it and paste it here."),
    "open": ("那你想怎麼進場？一句話就好。", "How would you get in, then? One sentence is enough."),
    # in the reply
    "decided": ("你讓我決定，這次測的是{rule}。", "You left it to me, so I tested {rule}."),
    "unsettled": ("進場方式還沒確定，這次測的是{rule}。", "How to get in was still open, so I tested {rule}."),
    "mismatch": ("你說的跟畫的不一樣，這次測的是{rule}。", "What you said and what you drew don't match, so I tested {rule}."),
    "leans_down": ("{shape}通常看跌。", "{A_shape} is usually seen as bearish."),
    # `_cash`: a Taiwan stock or a spot chart. Not true of a chart that can be sold short and the user only buys
    "no_short_cash": ("台股和現貨在 Blave 只能做多，所以測的是突破上緣就做多。", "Taiwan stocks and spot are long only in Blave, so I tested going long on a break above."),
    "no_short": ("這次只測做多，所以測的是突破上緣就做多。", "This test is long only, so I tested going long on a break above."),
    "short_only_cash": ("台股和現貨在 Blave 只能做多，做空的結果僅供參考。", "Taiwan stocks and spot are long only in Blave, so the short result is for reference only."),
    "short_only": ("做空的結果僅供參考。", "The short result is for reference only."),
}
# A button → its words, the words of SAID it stands for (None: they draw or point again), and what was tested, for `decided`.
ASK_BUTTONS = {
    "closest": (("用最接近的線測", "Test the closest line"), "", ("最接近的線", "the closest line")),
    "closest_channel": (("用最接近的通道測", "Test the closest channel"), "", ("最接近的通道", "the closest channel")),
    "closest_move": (("用最接近的那段測", "Test the closest move"), "", ("最接近的那段", "the closest move")),
    "latest_moves": (("用最近的漲跌測", "Test the latest moves"), "", ("最近的漲跌", "the latest moves")),
    "anyway": (("照樣用這套規則測", "Test the rule anyway"), "", ("同一套規則", "the same rule")),
    "usual": (("測一般的{shape}", "Test a usual {shape}"), "", ("一般的{shape}", "the usual {shape}")),
    "usual_long": (("測一般的{shape}", "Test the usual pattern"), "", ("一般的{shape}", "the usual {shape}")),      # its name does not fit on a button
    "redraw": (("我重畫一條", "I'll redraw it"), None, None), "redraw_channel": (("我重畫一個", "I'll redraw it"), None, None),
    "redraw_figure": (("我重畫一次", "I'll redraw it"), None, None), "not_this": (("不是這條線", "Not this line"), None, None),
    "not_this_zone": (("不是這個框", "Not this box"), None, None), "not_this_channel": (("不是這個通道", "Not this channel"), None, None), "not_this_fib": (("不是這一段", "Not this move"), None, None),
    "break": (("突破這條線就買", "Buy a break above the line"), "break", ("突破這條線就買", "buying a break above the line")),
    "bounce": (("碰線反彈就買", "Buy a bounce off the line"), "bounce", ("碰線反彈就買", "buying a bounce off the line")),
    "edge_break": (("突破上緣就買", "Buy a break above the top"), "break", ("突破上緣就買", "buying a break above the top")),
    "edge_bounce": (("碰下緣反彈就買", "Buy a bounce off the bottom"), "bounce", ("碰下緣反彈就買", "buying a bounce off the bottom")),
    "resistance": (("當壓力，突破就買", "Resistance: buy the break"), "resistance break", ("把它當壓力，突破就買", "it as resistance: buying the break")),
    "support": (("當支撐，反彈就買", "Support: buy the bounce"), "support bounce", ("把它當支撐，反彈就買", "it as support: buying the bounce")),
    "up": (("突破上緣就做多", "Go long on a break above"), "long break", ("突破上緣就做多", "going long on a break above")),
    "down": (("跌破下緣就做空", "Go short on a break below"), "short break", ("跌破下緣就做空", "going short on a break below")),
    "falling": (("用這條下降的線", "Use this falling line"), "falling", ("這條下降的線", "this falling line")),
    "rising": (("用這條上升的線", "Use this rising line"), "rising", ("這條上升的線", "this rising line")),
    "falling_channel": (("用這個下降的通道", "Use this falling channel"), "falling", ("這個下降的通道", "this falling channel")),
    "rising_channel": (("用這個上升的通道", "Use this rising channel"), "rising", ("這個上升的通道", "this rising channel")),
    "falling_fib": (("用這段下跌", "Use this falling move"), "falling", ("這段下跌", "this falling move")),
    "rising_fib": (("用這段上漲", "Use this rising move"), "rising", ("這段上漲", "this rising move")),
    "said_short": (("照我說的做空", "Go short, as I said"), "short", ("你說的做空", "going short, as you said")),
    "said_long": (("照我說的做多", "Go long, as I said"), "long", ("你說的做多", "going long, as you said")),
    "drawn_long": (("照圖做多", "Go long, as drawn"), "long", ("圖上的做多", "going long, as drawn")),
    "drawn_short": (("照圖做空", "Go short, as drawn"), "short", ("圖上的做空", "going short, as drawn")),
    "box_break": (("突破前高就買", "Buy a break of the last high"), "break", ("突破前高就買", "buying a break of the last high")),
    "box_bounce": (("拉回前低就買", "Buy a dip to the last low"), "bounce", ("拉回前低就買", "buying a dip to the last low")),
    # they said short
    "short_break": (("跌破這條線就做空", "Short a break below the line"), "short break", ("跌破這條線就做空", "shorting a break below the line")),
    "short_bounce": (("碰線回落就做空", "Short a drop back from the line"), "short bounce", ("碰線回落就做空", "shorting a drop back from the line")),
    "short_edge_break": (("跌破下緣就做空", "Short a break below the bottom"), "short break", ("跌破下緣就做空", "shorting a break below the bottom")),
    "short_edge_bounce": (("碰上緣回落就做空", "Short a drop back from the top"), "short bounce", ("碰上緣回落就做空", "shorting a drop back from the top")),
    "short_resistance": (("當壓力，回落就做空", "Resistance: short the drop"), "resistance short bounce", ("把它當壓力，回落就做空", "it as resistance: shorting the drop back")),
    "short_support": (("當支撐，跌破就做空", "Support: short the break"), "support short break", ("把它當支撐，跌破就做空", "it as support: shorting the break")),
    "box_short_break": (("跌破前低就做空", "Short a break of the last low"), "short break", ("跌破前低就做空", "shorting a break of the last low")),
    "box_short_bounce": (("反彈到前高就做空", "Short a rally to the last high"), "short bounce", ("反彈到前高就做空", "shorting a rally to the last high")),
}
OTHER_NAME = "你說{called}，但我讀到的是{read}，照{tested}測。", "You called it {called}, but I read {read} and tested it as {tested}."
_WORDS = {"support": ("支撐", "support"), "resistance": ("壓力", "resistance"), "break": ("突破", "a break"), "retest": ("回踩", "a retest"), "bounce": ("反彈", "a bounce"), "down": ("跌破", "a break down"),
          "rising": ("上升", "rising"), "falling": ("下降", "falling"), "up_move": ("上漲", "rising"), "down_move": ("下跌", "falling"), "long": ("做多", "long"), "short": ("做空", "short"), "above": ("上", "above"), "below": ("下", "below")}
# (kind, does it point down) → its name, without an article
_FIGURE = {("box", False): ("多單框", "long position"), ("box", True): ("空單框", "short position"), ("double", False): ("雙底", "double bottom"), ("double", True): ("雙頂", "double top"),
           ("shoulders", False): ("頭肩底", "inverse head and shoulders"), ("shoulders", True): ("頭肩頂", "head and shoulders"), ("flag", False): ("多頭旗形", "bull flag"), ("flag", True): ("空頭旗形", "bear flag"),
           ("fib", False): ("上漲段的斐波那契", "Fibonacci on a rise"), ("fib", True): ("下跌段的斐波那契", "Fibonacci on a fall"), ("triangle", False): ("三角形", "triangle"), ("triangle", True): ("三角形", "triangle")}
_LEANS_DOWN = {(-1, 0): ("下降三角形", "descending triangle"), (1, 1): ("上升楔形", "rising wedge")}
_LEANS_UP = ((0, 1), (-1, -1))       # an ascending triangle, a falling wedge


def _fill(pair, **values):
    """(zh, en) with its {names} filled in, each from its own language. A `shape` brings `a_shape` and `A_shape`."""
    if "shape" in values:
        zh, en = values["shape"]
        a = f"{'an' if en[0] in 'aeiou' else 'a'} {en}"
        values = {**values, "a_shape": (zh, a), "A_shape": (zh, a[0].upper() + a[1:])}
    return tuple(text.format(**{k: v[n] if isinstance(v, tuple) else v for k, v in values.items()}) for n, text in enumerate(pair))


def no_short(drawing, said=""):
    """Can what was drawn on not be sold short: a stock, or spot because the user said so."""
    return market_of(drawing.get("symbol")) in SPOT_ONLY or "spot" in (said or "").split()


def _answered(words, button):
    """What `said` is once that button was picked: a way in replaces the one said before, a side or a direction the other one."""
    new = set((ASK_BUTTONS[button][1] or "").split())
    out = set(words)
    for group in ({"long", "short"}, {"rising", "falling"}, {"break", "retest", "bounce", "support", "resistance"}):
        out -= group if new & group else set()
    return out | new


def _in_order(words):
    return " ".join(q for q in SAID if q in words)


def _crossed(df, low, high):
    """Has price gone back and forth through a level, or a rectangle from `low` to `high`, without turning there since."""
    d, room = df.iloc[-200:], LEVEL_BARS * float(_usual(df)[-1])
    close, low, high = d["Close"].to_numpy(float), low - room, high + room
    at = np.flatnonzero((close > high) | (close < low))
    over = close[at] > high
    swaps = np.flatnonzero(over[1:] != over[:-1])
    if len(swaps) < CROSSED:
        return False
    x = d["Low" if over[-1] else "High"].to_numpy(float)[at[swaps[-1] + 1]:]
    turns = x[_peaks(-x if over[-1] else x, 3)]
    return int(np.sum((turns >= low) & (turns <= high))) < 2


def _where(df, drawing, found):
    """Where price is to what was drawn: through = it ran on both sides of it; over = the last Close above it (in price), past = clearly
    over or under it; at = it is at it now; far = a level it is far from; moves = how far it rises over its length, in heights of the picture (a channel: of itself); live = it reaches the last bars."""
    pos, last, close = _positions(_naive(df), drawing["points"]), len(df) - 1, df["Close"].to_numpy(float)
    prices, out = [p for _, p in pos], {"through": False, "moves": 0.0, "live": True}
    if drawing["kind"] == "trend":
        line = pos if pos[0][0] < pos[1][0] else [pos[0], (pos[0][0] + 1, pos[1][1])]
        n = np.arange(max(0, line[0][0]), min(last, line[1][0]) + 1)
        above = float(np.mean(close[n] > _on(line, n))) if len(n) else 0.0
        out.update(through=found["like"] != "same" and BOTH_SIDES < above < 1 - BOTH_SIDES, moves=(line[1][1] - line[0][1]) / _height(df, pos),
                   live=last - line[1][0] <= max(10, (line[1][0] - line[0][0]) / 4))
        prices = [float(_on(line, last))]
    elif drawing["kind"] == "channel":
        (low, high), at = _edges(pos), [i for i, _ in pos]
        out["moves"] = (low[1][1] - low[0][1]) / (low[1][0] - low[0][0]) * (max(at) - min(at)) / max(_channel_width(low, high), 1e-12)
    else:
        out["through"] = _crossed(df, min(prices), max(prices))
    beyond = max(min(prices) - close[-1], close[-1] - max(prices)) / max(float(_usual(df)[-1]), 1e-12)
    out.update(over=float(close[-1] - sum(prices) / len(prices)), past=bool(beyond > PAST_LINE), at=bool(beyond <= AT_LINE), far=drawing["kind"] in ("level", "zone") and bool(beyond > FAR_LINE))
    return out


def _plain_words(df, drawing, found, words):
    """`words` in the terms of the rule where they mean the same: a way in goes over a side that does not go with it ("support break" bought),  an old resistance price is over now is bought as a support on a retest, a retest
    of a support is a bounce off it, a box is entered on a break or a bounce."""
    if drawing["kind"] == "box":
        return words - {"retest"} | {"bounce"} if "retest" in words else words
    way = words - {"support", "resistance"}
    if _side_said(_in_order(way)) not in (None, _side_said(_in_order(words))):
        words = way
    if drawing["kind"] != "trend" or "short" in words:
        return words
    w, side = _where(df, drawing, found), found["use"]["SIDE"]
    if w["through"] or w["past"] and w["over"] < 0:
        return words
    if side == "high" and _side_said(_in_order(words)) == "low":
        return words - {"bounce", "support"} | {"retest"}
    if side == "low" and "retest" in words and "break" not in words:
        return words - {"retest", "resistance"} | {"bounce"}
    return words


def _ask_words(df, drawing, found, words, put=()):
    """What they said against what was read → (name of the text, its values, buttons, is there a default) or None."""
    kind, use = drawing["kind"], found["use"]
    if kind in ("box", *SHAPES, "fib"):
        down = bool(found["down"])
        said, drawn = ("long", "short") if down else ("short", "long")
        if kind == "fib" and not words & {"long", "short"} and words & {"rising", "falling"} == {"rising" if down else "falling"}:      # long or short said settles it
            read = "falling" if down else "rising"
            return "words_dir_fib", {"said": _WORDS["up_move" if down else "down_move"], "read": _WORDS["down_move" if down else "up_move"]}, [read + "_fib", "not_this_fib"], read + "_fib"
        if said not in words or drawn in words:
            return None
        own = ["said_" + said] if kind == "box" else []            # only a box can be turned over: its two distances stay as drawn
        return "words_box" if own else "words_figure" + "_fib" * (kind == "fib"), {"said": _WORDS[said], "read": _WORDS[drawn], "shape": _FIGURE[kind, down]}, [*own, "drawn_" + drawn, "redraw_figure"], "said_" + said
    if kind not in ("trend", "level", "zone", "channel"):
        return None
    w = _where(df, drawing, found)
    if kind in ("trend", "channel") and len(words & {"rising", "falling"}) == 1:
        said, read = ("rising", "falling") if "rising" in words else ("falling", "rising")
        if w["moves"] * (1 if said == "rising" else -1) < -FLAT:
            of = "_channel" if kind == "channel" else ""
            return "words_dir" + of, {"said": _WORDS[said], "read": _WORDS[read]}, [read + of, "not_this" + of], read + of
    want, over = _side_said(_in_order(words)), w["over"] > 0
    # a line under price is a support, one over it a resistance; a level is broken from either side, so only those two words can be wrong.
    # Price ran on both sides of it: either word fits, unless price is far from a level now and which of the two was not asked yet
    if kind == "channel" or not want or w["through"] and not (w["far"] and "way" not in put) or not w["past"] or (want == "high") != over or (kind != "trend" and not words & {"support", "resistance"}) or (kind == "trend" and use["SIDE"] == want):
        return None
    said = next(q for q in ("support", "resistance", "break", "retest", "bounce") if q in words)
    side = [("short_" if "short" in words else "") + q for q in (("resistance", "support") if want == "high" else ("support", "resistance"))]
    if kind == "trend" and calibrate(df, drawing, said=_in_order(_answered(words, side[0])))["like"] == "far":
        side = side[1:]                                            # no line of that side comes near the drawn one
    of = "_zone" if kind == "zone" else ""
    return "words_side" + of, {"said": _WORDS["down" if said == "break" and "short" in words else said], "where": _WORDS["below" if over else "above"]}, [*side, "not_this" + of], side[0]


def _ask_way(df, drawing, found, words):
    """Two ways in fit what was drawn about as well, and nothing said settles it → as `_ask_words` gives, or None."""
    kind, use, ways, sell = drawing["kind"], found["use"], words & {"break", "retest", "bounce"}, "short" in words and "long" not in words
    if kind == "triangle":
        return ("triangle", {}, ["up", "down"], "up") if tuple(use["OPTIONS"].get("slopes") or ()) not in _LEANS_UP and not words & {"long", "short"} else None
    if kind == "box":
        name = "box_short" if found["down"] else "box"
        return (name, {}, [name + "_break", name + "_bounce"], name + "_break") if not use["KIND"] else None
    if ways or words & {"support", "resistance"} or kind not in ("trend", "level", "zone", "channel"):
        return None
    w, pre, level = _where(df, drawing, found), "short_" * sell, kind in ("level", "zone")
    if w["through"] and not (level and w["at"]):
        case, names = "through_zone" if kind == "zone" else "through", ["resistance", "support"]
    elif kind == "channel":
        case, names = "channel", ["edge_bounce", "edge_break"] if abs(w["moves"]) <= FLAT_CHANNEL else []
    elif kind == "zone":
        case, names = "zone", ["edge_break", "edge_bounce"] if w["at"] else []
    else:                      # a sloped one: only a resistance price went over and is back at, to be broken again or to hold
        near = w["at"] and (kind == "level" or w["live"] and (abs(w["moves"]) <= FLAT or not sell and use["SIDE"] == "high" and w["over"] > 0))
        case, names = "level", ["break", "bounce"] if near else []
    return (case, {}, [pre + q for q in names], pre + names[0]) if names else None


def _ask_unlike(found):
    """The rule cannot draw what they drew → as `_ask_words` gives, or None. A level the rule does not go by now is not asked about: wherever
    it is drawn the rule goes by the newest one, so no answer would change the test."""
    kind = found["kind"]
    if found.get("like") != "far" or "now" in found or kind == "mark":
        return None
    if kind in _SHAPE:
        shape = _FIGURE[kind, bool(found["use"]["DOWN"])]
        names = ["usual" if len(ASK_BUTTONS["usual"][0][1].format(shape=shape[1])) <= 32 else "usual_long", "redraw_figure"]
        return "unlike_on" if found.get("on_turns") else "unlike", {"shape": shape}, names, names[0]
    names = [("closest_move" if "move" in found else "latest_moves") if kind == "fib" else "anyway" if found.get("gap_pct") is None else "closest_channel" if kind == "channel" else "closest",
             "redraw_figure" if kind == "fib" else "redraw_channel" if kind == "channel" else "redraw"]
    return "unlike", {}, names, names[0]


def _unlike_head(found):
    """What does not fit, said before the question: nothing in it says that it was tested."""
    if found["kind"] in _SHAPE:
        return _fill(ASK_TEXT["unlike_figure_on" if found.get("on_turns") else "unlike_figure"], shape=_FIGURE[found["kind"], bool(found["use"]["DOWN"])])
    return _fib_line(found, asks=True) if found["kind"] == "fib" else tuple(_like_lines(found)[1:])


def question(df, drawing, said="", asked=""):
    """Does the user have to say something before this drawing is tested? Decided here, never by the agent.

    df, drawing : as for `calibrate`
    said        : what the user said, words of SAID, "" = nothing
    asked       : the questions already put about it, words of ASKED, "" = none; "decide" with them = the user left it to us;
                  "exit" = a second line, only got out on: nothing is asked about it
    → {"ask"     : "words" = said and drawn do not agree, "way" = two ways in fit about as well, "unlike" = the rule cannot draw it, None = test it now,
       "case"    : the name of its text in ASK_TEXT, "zh", "en": the question,
       "options" : [{"zh", "en", "said"}], said = what `said` is after that answer, None = they draw or point again,
       "default" : which of them, None = there is none and 「好」 picks nothing: the first one is the other way round than they said,
       "said"    : the words to go on with, "notes": [(zh, en)] = what the reply says was settled without them; both for when ask is None,
       "own"     : True = they keep to a direction the figure does not have: tested by a rule of their own, on its points}
    ASK_MOST questions, then the default is taken and said. A direction against the user's own word is never taken unless they pick it or
    leave it to us: they are asked what they mean ("open", the same `ask`), and then it is tested their way."""
    df, drawing = _as_tested(df, drawing)
    words, put = set((said or "").split()), set((asked or "").split())
    if words - set(SAID) or put - {*ASKED, "decide", "exit"}:
        raise ValueError(f"said takes words of {' '.join(SAID)}, asked words of {' '.join(ASKED)} decide exit, got {said!r}, {asked!r}")
    left, sells, notes, market = "decide" in put, not no_short(drawing, said), [], market_of(drawing.get("symbol"))
    cash = "_cash" * (market == "tw_stock" or market == "crypto" and not str(drawing["symbol"]).upper().endswith(".P"))
    may = not left and len(put) < ASK_MOST
    out = {"ask": None, "case": None, "zh": "", "en": "", "options": [], "default": None, "said": _in_order(words), "notes": notes, "own": False}
    if drawing["kind"] in ("mark", "figure", "other") or "exit" in put:
        return out
    found = calibrate(df, drawing)
    if not found["use"] or found["why"] in ("off_the_bars", "anchor_outside_data"):
        return out
    words = _plain_words(df, drawing, found, words)
    for key in ("words", "way", "unlike"):
        now = found if key == "words" else calibrate(df, drawing, said=_in_order(words))
        got = {"words": lambda: _ask_words(df, drawing, now, words, put), "way": lambda: _ask_way(df, drawing, now, words), "unlike": lambda: _ask_unlike(now)}[key]()
        if not got:
            continue
        case, values, names, default = got
        every = [q for q in names if ASK_BUTTONS[q][1] is not None]
        # nothing can be sold short, and what they said is not what they drew: what is left is to buy
        turned = key == "words" and case.startswith("words_side") and not sells and "short" in words
        if turned:
            names = [q.removeprefix("short_") for q in names]
        names = [q for q in names if sells or "short" not in (ASK_BUTTONS[q][1] or "").split()]
        picks = [q for q in names if ASK_BUTTONS[q][1] is not None]
        after = lambda q: _in_order(_answered(words - {"short"} | {"long"} if turned and q in picks else words, q))
        against = turned or key == "words" and values["said"] in (_WORDS["long"], _WORDS["short"]) and default not in names
        if against and not picks:
            case, names = "words_no_short" + "_fib" * (drawing["kind"] == "fib"), []
        again = against and key in put
        if again:
            case, names = "open", []
        if not left and ("open" not in put if again else against or key not in put and may and len(names) > (key != "words")):
            text = _fill(ASK_TEXT[case.replace("side", "turned") if turned and not again else case], **values)
            if key == "unlike":
                head = _unlike_head(now)
                text = _join(head, text)
            elif turned and not again:
                text = _join(ASK_TEXT["long_only" + cash], text)
            other = case.startswith("words_dir") or case.startswith("words_side") and len(picks) == 1      # the one button is not what they said
            opts = [dict(zip(("zh", "en"), _fill(ASK_BUTTONS[q][0], **values)), said=after(q) if q in picks else None) for q in names]
            return {**out, "ask": key, "case": case, "zh": text[0], "en": text[1], "options": opts, "default": None if against or other else 0, "said": _in_order(words)}
        if again and not left and not turned:
            return {**out, "own": True}
        pick = (every if turned and not left else picks or every)[0]                 # `every`: they said short where nothing can be, tested as said and noted below
        rule = _fill(ASK_BUTTONS[pick][2], **values)
        if case == "triangle" and not sells:
            lean = _LEANS_DOWN.get(tuple(now["use"]["OPTIONS"]["slopes"]))
            notes += ([_fill(ASK_TEXT["leans_down"], shape=lean)] if lean else []) + [ASK_TEXT["no_short" + cash]]
        elif left and not (key == "unlike" and notes) or not left and key != "unlike" and after(pick) != _in_order(words):      # else they picked that one; how far off it is has a sentence of its own
            notes.append(_fill(ASK_TEXT["decided" if left else "mismatch" if key == "words" else "unsettled"], rule=rule))
        words = _plain_words(df, drawing, found, set(after(pick).split()))
    if not sells and ("short" in words and "long" not in words or drawing["kind"] in ("box", *SHAPES, "fib") and calibrate(df, drawing, said=_in_order(words))["use"]["DOWN"]):
        notes.append(ASK_TEXT["short_only" + cash])
    return {**out, "said": _in_order(words)}


def _entry(use, words, falls):
    """ENTRY of the strategy for a line or a channel: the way in they said, else the default of its side."""
    sell = "short" in words and "long" not in words
    if use["KIND"] == "channel":
        order = ("break", "bounce", "retest") if falls != sell else ("bounce", "break", "retest")
    else:
        order = ("break", "retest") if (use["SIDE"] == "high") != sell else ("bounce",)
        order += tuple(q for q in ("break", "retest", "bounce") if q not in order) if {"long", "short"} <= words else ()      # both ways: each line has a trade on either side
    return next((q for q in order if q in words), order[0])


def _question_lines(drawing, q, asked):
    """What `tell` prints for a question: its words, the buttons, and what to do with each answer."""
    kind = drawing["kind"]
    then = " ".join(dict.fromkeys([*(w for w in asked.split() if w != "decide"), q["ask"], *(["open"] if q["case"] == "open" else [])]))
    has = "each line below it a button, " + ("the first one the default" if q["default"] == 0 else "leave `default` out: 「好」 or \"ok\" picks nothing here, ask which one") if q["options"] else "no buttons"
    out = [f"ASK: no strategy file and no backtest in this turn. One question, word for word; {has}:", q["zh"], q["en"], *(f"- {o['zh']} / {o['en']}" for o in q["options"]), "Their answer → `tell` this same drawing again:"]
    out += [f'  {o["zh"]} → said="{o["said"]}", asked="{then}"' for o in q["options"] if o["said"] is not None]
    if q["ask"] == "way":
        out.append(f'  none of these → 「{ASK_TEXT["open"][0]}」 / "{ASK_TEXT["open"][1]}", end the turn, then said = what they answer, asked="{then} open"')
    else:
        one = "line" if kind in ("trend", "level") else "one"
        if q["case"].startswith(("words_side", "words_dir")):
            names = ["other_" + one, "only_" + ("line" if kind in ("trend", "fib") else kind)] if drawing.get("tool") == "picture" else ["pasted_" + one]
        elif q["case"] == "open":
            names = []
        else:
            names = ["redraw_said" if q["ask"] == "words" or q["case"] == "unlike_on" else "redraw_figure" if kind in _SHAPE else "redraw_line"]
        lead = {"other_" + one: "more of them on the chart: ", names[-1]: "just this one: "} if len(names) > 1 else {}
        if q["options"]:
            out.append("  " + q["options"][-1]["zh"] + ", none of these → " + "; ".join(f'{lead.get(n, "")}「{ASK_TEXT[n][0]}」 / "{ASK_TEXT[n][1]}"' for n in names) + f', end the turn, then `tell` the new reading with asked="{then}"')
    # a figure trades one way: a rule of theirs that goes the other is built from the same points like any other drawing
    own = '`tell(df, dict(line, kind="figure"), said=…)`, then *Any other drawing* with their rule' if kind in (*SHAPES, "fib") and q["ask"] == "words" else f'said = those words, asked="{then}"'
    return out + [f"  another rule in their own words → {own}", f'  「你決定」, "you decide" → said="{q["said"]}", asked="{then} decide"']


_now = lambda: pd.Timestamp(time.time(), unit="s")


def _as_tested(df, drawing):
    """→ (the bars, the drawing) as the backtest will have them: without the bar that is still open, a point of the drawing on it so many bars
    ahead of the last closed one, as the line runs on; a mark there is on the last closed one. The rule may not go by a swing that only the
    open bar confirms. Fetchers drop it for bars that never pause (`lib.data.closed_bars_only`), and hand the others out closed."""
    if df is None or len(df) < 4 or "read" in drawing:      # done before: within a minute of a close it would take the next bar too
        return df, drawing
    idx, market = _naive(df), market_of(drawing.get("symbol"))
    if not (market == "crypto" or market == "us_stock" and (idx[-600:].dayofweek == 6).any()):      # its perpetual trades on Sundays
        return df, drawing
    step = pd.Series(idx[-100:]).diff().median()
    n = len(idx) - 1
    if step >= pd.Timedelta(days=7) or idx[-1] + step <= _now() - pd.Timedelta(minutes=1):      # closed a moment ago: it was fetched before that
        return df, drawing
    last, points = str(idx[n - 1]), []
    for p, (i, _) in zip(drawing["points"], _positions(idx, drawing["points"])):
        ahead = i - n + 1 if pd.Timestamp(p["time"]) <= idx[-1] + step else 0      # a time long after these bars stays one: `calibrate` says so
        points.append(dict(p, time=last, bars_ahead=0 if drawing["kind"] == "mark" else ahead) if ahead > 0 else p)
    return df.iloc[:n], dict(drawing, points=points, read=drawing.get("read") or drawing["points"])


def tell(df, drawing, utc_offset=0, said=None, asked="", called=""):
    """The step between reading a drawing and building the strategy: sends it, on Blave's own candles, into the chat;
    prints the sentence that says what was read; → `calibrate`'s result.
    utc_offset : for a pasted line on intraday bars, the hours of the user's own clock; a picture brings its own.
    said       : what the user said about it, words of SAID: "long break"; "" = nothing. The backtest holds the strategy to it.
    asked      : the questions already put about it, as the last call printed them: "way", "way decide". See `question`.
    called     : what the user called it, one of CALLED; "" = by no name, or only 「線」 / "line".
    A drawing of kind "other" has no picture and no rule here: it is only written down, for the backtest."""
    from lib.notify import report_photo_web
    if called and called not in CALLED:
        raise ValueError(f"called is one of {', '.join(CALLED)}, or '' when the user gave it no name, got {called!r}")
    if said is not None and set(said.split()) - set(SAID):
        raise ValueError(f"said takes words of {' '.join(SAID)}, or '' when the user said nothing about it, got {said!r}")
    if no_short(drawing, said) and drawing["kind"] in ("other", "figure", "mark"):
        print("LONG ONLY: this cannot be sold short. Never offer a short, in a button or in words.")
    if drawing["kind"] == "other":
        found = {"kind": "other", "use": None, "like": None, "why": "no_rule"}
        print(_note_down(df, drawing, found, said))
        return found
    if drawing["kind"] in ("trend", "channel") and drawing.get("utc_offset") is None:
        drawing = dict(drawing, utc_offset=utc_offset)      # a pasted one: the dates `another` names are on the user's own clock
    seen, as_read = df, drawing              # the picture and the sentence about it show what is on their chart
    df, drawing = _as_tested(df, drawing)
    q = question(df, drawing, said, asked)
    if said is None:                         # nothing to ask before that is known
        q = {**q, "ask": None, "said": "", "notes": [], "own": False}
    if q["own"]:
        print("THEIR OWN RULE: the figure goes the other way than they keep saying. No more questions: *Any other drawing*, their rule on its points.")
        return tell(seen, dict(as_read, kind="figure"), utc_offset, said)
    found = calibrate(df, drawing, said=q["said"])
    if "say" not in as_read:
        idx, daily = _naive(seen), pd.Series(_naive(df)).diff().median() >= pd.Timedelta(days=1)
        cal, shift = _with_future(idx), 0 if daily else utc_offset
        pts = [dict(p, at=str((cal[min(i, len(cal) - 1)] if p["bars_ahead"] > 0 else pd.Timestamp(p["time"])) + pd.Timedelta(hours=shift)))
               for p, (i, _) in zip(as_read["points"], _positions(idx, as_read["points"]))]
        as_read = dict(as_read, points=pts, utc_offset=shift)
        as_read["say"], drawing = say_line(as_read), dict(drawing, utc_offset=shift)
    report_photo_web(show(seen, as_read))      # the line as it was read, not the swings the rule goes by
    print("The picture is in the chat. The one sentence about what was read, word for word (never the dates or prices of `anchors`):")
    print("\n".join(as_read["say"].values()))
    ask, told = q["ask"], "unlike" in asked.split()
    if found["kind"] == "mark" and found["why"] == "no_rule":
        more = _ask_lines(found, asked, not no_short(drawing, said))
        ask = "marks" if more[0].startswith("ASK") else None
    elif ask:
        more = _question_lines(drawing, q, asked) + [f'In each of these `tell` calls called="{called}" again.'] * bool(called)
    else:
        more = _like_lines(found, told) + (["The reply says this too, word for word:", *("".join(n[0] for n in q["notes"]), " ".join(n[1] for n in q["notes"]))] if q["notes"] else [])
    gone = None if ask or said is None or "exit" in asked.split() else _missed_break(df, drawing, found, q["said"])
    if gone:
        more += ["The reply says this too, word for word" + (", right after the sentence about the other line:" if found.get("another") else ":"), *gone]
    if not ask and (other := _other_name(found, called)):
        more += ["They called it something else. The SECOND paragraph of the reply, the one about the line you read, says this, word for word:", *other]
    if more:
        print("\n".join(more))
    if not ask and found["use"] and (no_short(drawing, said) or market_of(drawing.get("symbol")) == "us_stock") and (found["use"].get("DOWN") or "short" in q["said"].split() and "long" not in q["said"].split()):
        print('MARKET = "swap" for this backtest: with "spot" every short is cut to nothing.')
    if found["why"] not in ("off_the_bars", "anchor_outside_data", "not_a_box"):
        own = None if said is None else _in_order(set(said.split()) & set(q["said"].split()))
        name = _note_down(df, drawing, found, own, ask, q["said"], told, bool(gone))
        print("No DRAWING before they have answered: a backtest is refused." if ask else name)
        if not ask and found["use"] and "SIDE" in found["use"]:
            print(f'ENTRY = "{_entry(found["use"], set(q["said"].split()), found["rising"] is False)}"')
    return found


_CLOSING = {(0, 1): ("上升三角形", "ascending triangle"), (-1, 0): ("下降三角形", "descending triangle"), (-1, 1): ("對稱三角形", "symmetrical triangle"), (1, 1): ("上升楔形", "rising wedge"), (-1, -1): ("下降楔形", "falling wedge")}


def _other_name(found, called):
    """(zh, en) when the user calls the drawing one thing and another was read, tested as what was read; None when they agree."""
    kind, down = found["kind"], bool((found.get("use") or {}).get("DOWN"))
    if not called or not found.get("use"):
        return None
    read = None
    if kind == "triangle":
        slopes = tuple(found.get("drawn_way") or found["use"]["OPTIONS"].get("slopes") or ())          # what was read is the drawing, not the rule's figure
        name, read = "wedge" if slopes in ((1, 1), (-1, -1)) else "triangle", _CLOSING.get(slopes)
    else:
        name = {"double": "double top" if down else "double bottom", "shoulders": "head and shoulders" if down else "inverse head and shoulders", "zone": "rectangle",
                "trend": "trend line", "level": "horizontal line", "fib": "fibonacci"}.get(kind, kind)
    if name == called:
        return None
    a = lambda q: (q[0], f"{'an' if q[1][0] in 'aeiou' else 'a'} {q[1]}")
    return _fill(OTHER_NAME, called=a(CALLED[called]), read=a(read or CALLED[name]), tested=a(CALLED[name]))


def _name(drawing):
    points = [{k: p[k] for k in ("time", "price", "bars_ahead")} for p in drawing.get("read") or drawing["points"]]      # as read: the same drawing keeps its name when a bar closes
    return hashlib.sha256(json.dumps([drawing["kind"], drawing.get("symbol"), drawing.get("interval"), points], default=str).encode()).hexdigest()[:10]


def _note_down(df, drawing, found, said, ask=None, held=None, told=False, missed=False):
    """Keeps what was read for `compare`, on this machine only (state/ is never uploaded). → the line that names it.
    ask : the question the user has not answered yet; `compare` refuses a strategy built before that.
    held : the words the first version is held to, where some of them were settled without the user; said has only their own.
    told : they read how it differs from their drawing in the question, and chose to test it.
    missed : the reply says already why there was no entry on their breakout."""
    points = [{k: p[k] for k in ("time", "price", "bars_ahead")} for p in drawing["points"]]
    pos, close = _positions(_naive(df), points), df["Close"].to_numpy(float)
    apart = "now" in found or (found.get("use") or {}).get("OFFSET")       # the closest line it ever had says nothing here
    rec = {"kind": drawing["kind"], "symbol": drawing.get("symbol"), "interval": drawing.get("interval"), "points": points,
           "close": [float(close[min(max(i, 0), len(close) - 1)]) for i, _ in pos], "use": found.get("use"), "like": found.get("like"),
           "say": _like_lines({**found, "another": None})[1:] if found.get("like") == "far" else None, "off": None if apart else found.get("gap_pct"), "said": said,
           "last": str(_naive(df)[-1]), "near": found.get("near"), "elsewhere": "now" in found, "utc_offset": drawing.get("utc_offset"), "ask": ask, "held": held, "told": told, "missed": missed}
    name = _name(drawing)
    os.makedirs(DRAWN_DIR, exist_ok=True)
    path = os.path.join(DRAWN_DIR, name + ".json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v))
    os.replace(path + ".tmp", path)
    miss = "" if said is not None else "\nCall it again with said=… (what the user said about trading it, '' = nothing): without it the backtest is refused."
    return f'DRAWING = "{name}"      # goes into the strategy: the backtest compares its lines with the drawing' + miss


def noted(name):
    """What `tell` wrote down under this name, or None."""
    try:
        with open(os.path.join(DRAWN_DIR, os.path.basename(str(name)) + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def noted_lately(symbol, hours=24):
    """Name of the newest drawing read on this symbol in the last `hours`, or None."""
    try:
        files = sorted(((os.path.getmtime(p), p) for p in (os.path.join(DRAWN_DIR, n) for n in os.listdir(DRAWN_DIR) if n.endswith(".json"))), reverse=True)
    except OSError:
        return None
    plain = lambda v: re.sub(r"[^A-Z0-9]", "", re.sub(r"\.P$", "", str(v or "").upper().split(":")[-1]))
    for at, p in files:
        name = os.path.basename(p)[:-5]
        if time.time() - at > 3600 * hours:
            return None
        drawn = plain((noted(name) or {}).get("symbol"))
        if drawn and plain(symbol) and (drawn.startswith(plain(symbol)) or plain(symbol).startswith(drawn)):
            return name
    return None


def rule_lines(df, c):
    """(line under the lows, line over the highs) of a strategy with the constants `c`, named as in `use`."""
    c = {**RULE, **c}
    if c["KIND"] == "channel":
        return channel_lines(df, c["SIDE"], c["SWING_K"], c["LOOKBACK"], c["RISING"], c["POKE"], c["PITCH"], c["WIDTH"], c["OFFSET"])
    return tuple(swing_lines(df, s, c["SWING_K"], c["LOOKBACK"], c["KIND"], rising=c["RISING"] if s == c["SIDE"] else None, poke=c["POKE"],
                             pitch=c["PITCH"] or 0.0, tol_bars=c["TOL_BARS"], offset=c["OFFSET"] if s == c["SIDE"] else 0.0) for s in ("low", "high"))


def _limit(df, kind, pos):
    """How far, in price, a line or figure of the rule may be from the drawn one to count as like it: what `calibrate` holds each kind to."""
    if kind == "channel":
        low, high = (q if q[0][0] < q[1][0] else (q[0], (q[0][0] + 1, q[1][1])) for q in _edges(pos))
        return CHANNEL_OFF * abs(_channel_width(low, high))
    if kind == "triangle":
        low, high = _edges(pos)
        n = max(low[0][0], high[0][0])
        size = _on(high, n) - _on(low, n)
        return CHANNEL_OFF * max(0.0, min(size, high[0][1] - low[0][1]) if high[0][1] > low[0][1] else size)
    prices = [p for _, p in pos]
    if kind in SHAPES or kind == "fib":
        return CHANNEL_OFF * (max(prices) - min(prices))
    limit = LIKE * _height(df, pos)
    if kind in ("level", "zone"):
        limit = max(limit, (max(prices) - min(prices)) / 2, LEVEL_BARS * float(np.median((df["High"] - df["Low"]).iloc[max(0, len(df) - 1001):])))
    return limit


def _measure(df, kind, pos, c, side=None):
    """How far the lines of the constants `c` (their line on `side`) are from the drawn ones, measured as `_like` does.
    → (off, limit, (left, right)), in price."""
    limit, last = _limit(df, kind, pos), len(df) - 1
    a, e = max(0, min(i for i, _ in pos)), min(last, max(i for i, _ in pos))
    if kind in ("level", "zone"):
        ps = [p for _, p in pos]
        a, e, pos = max(0, last - 1000), last, [(0, sum(ps) / len(ps)), (1, sum(ps) / len(ps))]
    a = min(a, max(0, e - 2))
    n = np.arange(a, e + 1)
    low, high = (ln.iloc[:e + 61] for ln in rule_lines(df, c))      # as far on as `_like` looks: any later line may pass by chance
    drawn = _edges(pos) if kind == "channel" else [pos[:2]]
    drawn = [q if q[0][0] < q[1][0] else (q[0], (q[0][0] + 1, q[1][1])) for q in drawn]
    lines = [(low, high)] if kind == "channel" else [(high if (side or c["SIDE"]) == "high" else low,)]
    off, ends = _closest(list(zip(lines[0], [_on(q, n) + 0.0 * n for q in drawn])), a, e, c["SWING_K"] if c["KIND"] == "slope" and kind == "trend" else None)
    return off, limit, ends


def compare(df, position, c, rec, first=True, entry=True, quiet=False):
    """The strategy against the drawing it is built from, on the bars that were drawn over: where its lines run, which way it
    trades, what it waits for.
    df : the bars of the backtest with its own columns; position : what it holds; c : its constants; rec : `noted`'s.
    first : the first version for this drawing: it has to be the drawing. A later one may move away from it, and says so.
    entry : False = a second line, the one it gets out on: only how far the strategy's line on that side is from it.
    quiet : a restore runs it again: nothing is refused. Else a question of `tell` nobody answered refuses every version, not the first alone.
    → {"refuse": [what to put right], "say": (zh, en) for the reply, after the result, or None, "head": (zh, en) for the chart's heading,
    "compared": False when its lines could not be laid over the drawing, "another": "say" has that the entry line is another one by now,
    "unseen": `_unseen`'s "had" or "near" where nothing here says why the chart opens on another entry}"""
    refuse, open_, says, head, use, kind, another, spoke, unseen = [], [], [], None, rec.get("use"), rec["kind"], False, False, None
    c = {**RULE, **{k: v for k, v in c.items() if k in RULE or k in ("KIND", "SIDE", "ENTRY", "SWING_K", "LOOKBACK")}}
    unlike, moved = ("跟你畫的不太一樣", "not much like your drawing"), ("線不在你畫的價位", "line not at the price you drew")

    def done(compared=True, why=None):
        if why:
            says.insert(0, why)
        say = ("".join(q[0] for q in says), " ".join(q[1] for q in says)) if says else None
        return {"refuse": refuse if first else [] if quiet else open_, "say": say, "head": (head if compared else ("沒跟你畫的線比對", "not compared with your drawing")) if says or rec.get("told") else None, "compared": compared, "another": another and bool(says), "unseen": unseen}

    told = lambda say: None if rec.get("told") else say      # how the rule differs from the drawing was in the question they answered
    pos, close = _positions(_naive(df), rec["points"]), df["Close"].to_numpy(float)
    # bars adjusted for dividends run lower than the ones drawn on: the drawing moves with them. By the bar a point is counted from, `was` is its close
    pos = [(i, v * close[min(max(i - max(0, p["bars_ahead"]), 0), len(close) - 1)] / was) for (i, v), p, was in zip(pos, rec["points"], rec["close"])]
    at, idx, level = [pd.Timestamp(p["time"]) for p in rec["points"]], _naive(df), kind in ("level", "zone")
    end = idx[-1] + 5 * pd.Series(idx[-100:]).diff().median()        # the bar that was still open when it was drawn is dropped later
    outside = bool(pos) and not level and (min(i for i, _ in pos) < 0 or max(at) > end or min(at) > idx[-1])
    mid = max(abs(sum(p for _, p in pos) / len(pos)), 1e-12) if pos else 1.0
    pct = lambda ends: [None if v is None else 100 * v / mid for v in ends or (None, None)]

    bars = min(1000, len(df)) if level else None       # how many `_measure` looks at
    today = not (rec.get("last") and pd.Timestamp(rec["last"]) > end)      # a backtest that ends earlier says nothing about now

    def elsewhere(c, side, limit):
        """The sentence for a level whose rule goes by another line on the last bar, None when it is theirs (one kept at a
        distance from the newest swing has its own: `_offset_line`)."""
        if not today or not level or not _is_level(c) or c.get("OFFSET"):
            return None
        scale = pos[0][1] / (rec["points"][0]["price"] or 1.0) or 1.0
        price, near = sum(p for _, p in pos) / len(pos), max(limit, scale * (rec.get("near") or 0.0))
        v, on = _line_now(rule_lines(df, c)[side == "high"], price, near)
        if v is None:
            lately, on = _lately(df, price, near, {**c, "SIDE": side}, rec.get("utc_offset"))
            if lately:
                return lately
        return None if on else _elsewhere(v and v / scale, [p["price"] for p in rec["points"]], side)

    def later(c):
        """Said once, a later version need not repeat it: `_another_now`, or with no line on the last bar the one of the latest entry, which the
        chart opens on. Nothing where the rule had theirs: the chart opens there, and what it prints about that is enough."""
        if not first or not today or level:
            return None, None
        ids = rule_lines(df, c)[c["SIDE"] == "high"]["id"].to_numpy()
        if ids[-1] > 0:
            return _another_now(df, pos, kind, c, rec.get("utc_offset"))
        if theirs(df, position, c, rec)[0]:
            return None, None
        sign = np.sign(position.reindex(df.index).ffill().fillna(0.0).to_numpy(float))
        into = np.flatnonzero((not entry or (sign != 0) & (sign != np.append(0.0, sign[:-1]))) & (ids > 0))      # the exit line: any bar it had one
        got = _another_now(df, pos, kind, c, rec.get("utc_offset"), bar=int(into[-1]), entry=entry) if len(into) else (None, None)
        return got if got[0] else _none_now(kind)

    if not entry:
        if use and not outside and kind in ("trend", "level", "zone") and {"SIDE", "SWING_K", "LOOKBACK"} <= set(c) and c.get("KIND") in ("trend", "level", "slope"):
            gap, limit, ends = _measure(df, kind, pos, c, use["SIDE"])
            there = elsewhere(c, use["SIDE"], limit) or (later({**c, "SIDE": use["SIDE"]})[0] if gap <= limit else None)
            if there or gap > limit:
                zh, en = there or _far_line(pct(ends), level and _is_level(c), bars)
                says = [("出場那條線：" + zh, "For the exit line: " + en[0].lower() + en[1:])]
                head = ("出場線不在你畫的價位", "exit line not at the price you drew") if there else unlike
        return done()
    said, held = set((rec.get("said") or "").split()), position[position.notna() & (position != 0)]
    must = said if rec.get("held") is None else set(rec["held"].split())
    if rec.get("ask"):
        open_ = ["the user has not answered what `tell` asked: put the question and end the turn, or `tell` again with their answer in said and asked"]
        refuse += open_
    if rec.get("said") is None:
        refuse.append("`tell` was not told what the user said about trading it: call it again with said=…")
    for way, wrong, other in (("long", held < 0, "short"), ("short", held > 0, "long")):
        if way in must and other not in must and wrong.any():
            refuse.append(f"the user said {way}, this strategy also goes {other}" if way in said else f"it is tested {way}, this strategy also goes {other}")
        if way in said and other not in said and wrong.any():
            zh = {"long": "做多", "short": "做空"}
            says, head = [(f"你說要{zh[way]}，這一版也會{zh[other]}。", f"You said {way}; this version also goes {other}.")], ("跟你說的不一樣", "not what you said")
    ways, mode = said & {"break", "retest", "bounce"}, c.get("ENTRY")
    if c.get("KIND") in FIGURES:
        mode = FIGURES[c["KIND"]][1]
    due = must & {"break", "retest", "bounce"}
    if use and due and mode and mode not in due and not ways:
        refuse.append(f"ENTRY is {mode!r}, `tell` printed {' or '.join(sorted(due))}")
    if use and ways and mode and mode not in ways:
        word, want = {"break": ("突破", "a break"), "retest": ("回踩", "a retest"), "bounce": ("反彈", "a bounce")}, sorted(ways)[0]
        if c.get("KIND") not in FIGURES or str(c["KIND"]).startswith("box_"):      # another figure has one way in, the other is not built
            refuse.append(f"the user said {' '.join(sorted(ways))}, ENTRY is {mode!r}")
        says.append((f"你說的是{word[want][0]}進場，這一版測的是{word.get(mode, (mode,))[0]}進場。", f"You said {word[want][1]}; this version tests {word.get(mode, (mode, mode))[1]}."))
        head = "跟你說的不一樣", "not what you said"
    if not pos:
        return done()
    line = kind in ("trend", "level", "zone", "channel")
    free = {"DOWN"} if kind == "triangle" else {"KIND"} if use and use["KIND"] is None else set()      # the user's own answer
    new = [k for k, v in {**RULE, **(use or {})}.items() if use and k not in free and (line or k in ("KIND", "DOWN", "SWING_K", "LOOKBACK", "OPTIONS")) and _plain(c.get(k)) != _plain(v)]
    exact = "use exactly " + ", ".join(f"{k} = {v!r}" for k, v in (use or {}).items())
    if use and (not {"KIND", "SWING_K", "LOOKBACK"} <= set(c) or line and (c["KIND"] not in ("trend", "level", "slope", "channel") or "SIDE" not in c or level and not _is_level(c))):
        refuse.append("build it from examples/drawn_line/strategy.py: " + exact)
        return done(False, ("這一版換成另一種規則，沒有跟你畫的線比對。", "This version runs another kind of rule; it was not compared with your drawing."))
    if use:
        if line:
            own = rule_lines(df, c)
            own = [ln["line"] for ln in (own if c["KIND"] == "channel" else [own[c["SIDE"] == "high"]])]
        else:
            own = [figure(df, c["KIND"], c["SWING_K"], c["LOOKBACK"], c["DOWN"], **c["OPTIONS"])["line"]] if not new else []
        if (line or not new) and ("LINE" not in df or not any(np.allclose(df["LINE"].to_numpy(float), ln.to_numpy(float), rtol=1e-9, equal_nan=True) for ln in own)):
            refuse.append("the LINE column is not the line of its constants: keep `_rule` and PLOT_SERIES as the example has them")
    if outside:                                    # the period may be the user's own wish: never changed, never refused for it
        if new:
            refuse.append("not the settings that come closest to the drawing: " + exact)
        says += [tuple(rec["say"])] if not new and rec.get("like") == "far" and told(True) else []
        return done(False, ("這段回測期間沒有包含你畫的整段，所以沒有拿來比對。", "This backtest's period does not cover all of what you drew, so the two were not compared."))
    if use and line:
        gap, limit, ends = _measure(df, kind, pos, c)
        there = elsewhere(c, c["SIDE"], limit)
        best = _measure(df, kind, pos, use)[0] if new else gap
        if gap > max(limit, 1.05 * best):
            refuse.append(f"its line is {100 * gap / mid:.2g}% from the drawn one, the closest rule {100 * best / mid:.2g}%: {exact}")
        elif new and there and not elsewhere(use, use["SIDE"], limit):
            refuse.append(f"the line it goes by now is not the drawn one, the closest rule's is: {exact}")
        off = None
        if there and not rule_lines(df, c)[c["SIDE"] == "high"]["id"].iloc[-1] and theirs(df, position, c, rec)[0]:
            say = None                             # it has no level now, and the chart opens on theirs
        elif there:
            say, head = _join(there, _far_line(pct(ends), True, bars)) if gap > limit else there, head or moved
        elif not new and rec.get("like") == "far" and not (rec.get("elsewhere") and level and today):   # what `tell` measured and said holds
            say, off, head = told(tuple(rec["say"])), rec.get("off"), head or (moved if rec.get("elsewhere") else None)
            gone, title = later(c) if c.get("OFFSET") else (None, None)
            if gone:
                say, off, head = gone, None, title
        elif new and gap > limit:
            say, off = _far_line(pct(ends), level or c.get("PITCH") == 0, bars), round(100 * gap / mid, 1) if np.isfinite(gap) else None
        else:
            say, (gone, title) = told(_offset_line(c)) if new and abs(c["OFFSET"]) > OFFSET_BARS else None, later(c) if gap <= limit else (None, None)
            if gone:
                say, off, head = gone, None, head or title
        another, spoke = bool(say and (there or "另一" in say[0])), bool(say)
        if say:
            says.append(say)
        if say or off is not None or rec.get("told") and rec.get("like") == "far":
            head = head or (unlike if off is None else (f"線跟你畫的差 {off:g}%", f"line {off:g}% off your drawing"))
    elif use:
        if new:
            refuse.append("not the settings that come closest to the drawing: " + exact)
            return done(False, ("這一版改過圖形的設定，沒有再跟你畫的比對。", "This version changed the settings of the figure; it was not compared with your drawing again."))
        if rec.get("like") == "far":
            says += [tuple(rec["say"])] if told(True) else []
            head = head or unlike
    if use and today and not spoke and not rec.get("missed") and rec.get("like") in ("same", "similar"):
        try:      # `tell` said the rule draws theirs: when the chart has none of it, never without a word
            unseen = _unseen(df, position, c, rec) if theirs(df, position, c, rec)[0] is None else None
        except Exception as e:      # an extra: the comparison itself stands
            logging.warning("the user's own stretch not looked for: %s", e)
        if unseen == "never":
            if first and not line and rec["like"] == "same":      # of a similar one `tell` said it
                says.append(_usual_one(_fill(ASK_TEXT["unlike_figure_on"], shape=_FIGURE[kind, bool(use["DOWN"])]), kind, use))
                head = head or unlike
            unseen = None
    if not use:                                    # no line to lay beside it: did the rule act where they drew?
        a, e = min(i for i, _ in pos), max(i for i, _ in pos)
        e = min(len(df) - 1, e + max(3, (e - a) // 10))
        sign = np.sign(position.reindex(df.index).ffill().fillna(0.0).to_numpy(float))
        into = np.flatnonzero((sign != 0) & (sign != np.append(0, sign[:-1])))
        if e - a >= 3 and not ((into >= a) & (into <= e)).any():
            says.append(("你畫的那一段，這條規則一次都沒有進場。", "Where you drew it, this rule never got in."))
            head = head or unlike
    return done()


def _plain(v):
    """A constant as it compares: a tuple is the list JSON made of it. False and None are two rules."""
    return json.loads(json.dumps(v))


def _window(df, pos):
    """The bars `show` puts in the picture, first and one past the last."""
    first, last = min(i for i, _ in pos), max(i for i, _ in pos)
    room = max(20, (last - first) // 3)
    return max(0, first - room), min(len(df), max(last + room, first + 60))


def _height(df, pos):
    """Lowest to highest price in that picture: what distances from a drawn line are measured in."""
    part = df.iloc[slice(*_window(df, pos))]
    return max(float(part["High"].max() - part["Low"].min()), 1e-12)


def show(df, drawing, found=None, path=None):
    """Draw a drawing on Blave's own candles, for the user to confirm. → path of the PNG; the drawing itself is saved
    next to it as .json, for the turn after they say yes.

    found : `calibrate`'s result. When it has a `k`, the line shown is the one through the two swings it settled on,
            which is the one a backtest would use.
    """
    from lib.analysis import plot_candlestick
    from lib.chart_style import DATA_COLORS
    idx = _naive(df)
    pos = _positions(idx, drawing.get("drawn") if drawing["kind"] in SHAPES and drawing.get("drawn") else drawing["points"])      # every stroke the user drew
    at, price = [i for i, _ in pos], [v for _, v in pos]
    first, last = min(at), max(at)
    lo, hi = _window(df, pos)
    n = np.arange(lo, hi)
    if drawing["kind"] == "trend":
        (a, b), (pa, pb) = at, price
        if found and found.get("k"):
            a, b = (int(idx.searchsorted(pd.Timestamp(s["bar"]))) for s in found["anchors"])
            pa, pb = (df["High" if found["side"] == "high" else "Low"].iloc[i] for i in (a, b))
        lines = [np.where((n >= min(first, a)) & (n <= max(last, b)), pa + (pb - pa) * (n - a) / (b - a), np.nan)]
    elif drawing["kind"] in ("channel", "triangle"):
        if found and found.get("k") and drawing["kind"] == "channel":
            low, high = channel_lines(df, found["side"], found["k"], found["lookback"], found["rising"], found["poke"])
            i = int(idx.searchsorted(pd.Timestamp(found["drawn_at"])))
            edges = [((i, f["line"].iloc[i]), f["slope"].iloc[i]) for f in (low, high)]
        else:
            edges = [((a, pa), (pb - pa) / (b - a)) for (a, pa), (b, pb) in _edges(pos)]
        if len(edges) and drawing["kind"] == "triangle" and found and found.get("k"):
            at = [(int(idx.searchsorted(pd.Timestamp(s["bar"]))), s["price"]) for s in found["anchors"]]
            edges = [((a, pa), (pb - pa) / (b - a)) for (a, pa), (b, pb) in (at[:2], at[2:])]
        lines = [np.where((n >= first) & (n <= last), v + m * (n - i), np.nan) for (i, v), m in edges]
    elif drawing["kind"] == "mark":
        lines = [np.where(abs(n - i) <= max(2, len(n) // 60), p, np.nan) for i, p in pos]
    elif drawing["kind"] == "figure" or drawing["kind"] in SHAPES:
        lines = [np.where((n >= min(a, b)) & (n <= max(a, b)), pa + (pb - pa) * (n - a) / ((b - a) or 1), np.nan)
                 for a, b, pa, pb in zip(at, at[1:], price, price[1:])]
    else:
        if drawing["kind"] == "fib":         # the level that is traded, next to the two ends
            price.append(price[1] - (drawing.get("options") or {}).get("ratio", 0.618) * (price[1] - price[0]))
        lines = [np.full(len(n), p) for p in price]
    if path is None:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tmp", "inbound", f"drawn-line-{int(time.time() * 1000)}.png")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(drawing, f, ensure_ascii=False)
    title = " ".join(s for s in ((drawing.get("symbol") or "").rpartition(":")[2], drawing.get("interval")) if s)
    part = df.iloc[lo:hi][["Open", "High", "Low", "Close"]]
    part.index = idx[lo:hi] + pd.Timedelta(hours=drawing.get("utc_offset") or 0)      # the clock of the user's own chart
    return plot_candlestick(part, title=title, output_path=path, dates=True, extra_lines=[{"data": v, "color": DATA_COLORS[0], "lw": 2} for v in lines])


def _main(argv):
    args = [a for a in argv if a != "--no-symbol"]
    if len(args) == 3 and args[0] == "--chart":
        if not _symbol(args[1]) or not _interval_minutes(args[2]):
            sys.exit("❌ write the chart as BINANCE:BTCUSDT 4h (exchange:symbol, then 5m / 1h / 1d / 1w)")
        res = {"drawings": [{"symbol": args[1], "interval": args[2]}]}
    elif len(args) == 1:
        try:
            with open(args[0], encoding="utf-8") as f:
                res = parse(f.read(MAX_CHARS + 1))
        except (OSError, ValueError) as e:
            sys.exit(f"❌ {e}")
    else:
        sys.exit("usage: python3 -m lib.drawings <file the user pasted> | --chart <EXCHANGE:SYMBOL> <interval>  [--no-symbol]")
    noted = {}
    for d in res["drawings"]:
        got = data_for(d["symbol"], d["interval"])
        if got and "fetch" in got and len(args) != len(argv):
            got = {"market": market_of(d["symbol"]), "interval": d["interval"], "why": "no_symbol"}
        if got and "why" in got:
            key = (got["market"], got["interval"], got["why"])
            if key not in noted:
                noted[key] = _note_gap(got)
            # what the agent may tell the user: only a line that is on file and is also sent as usage statistics
            got["recorded"] = noted[key] and os.environ.get("BLAVE_USAGE_STATS") == "1"
        d["data"] = got
    print(json.dumps(res, ensure_ascii=False, indent=1))


# ── the rule: a line redrawn from confirmed swings only ───────────────────────
def _side(side):
    if side not in ("high", "low"):
        raise ValueError(f"side must be 'high' (a line over the highs) or 'low' (under the lows), got {side!r}")
    return 1.0 if side == "high" else -1.0


def _peaks(x, k):
    """Positions i where x[i] tops the k bars on each side. Known only at i + k."""
    s = pd.Series(x)
    before = s.shift(1).rolling(k).max().to_numpy()
    after = s[::-1].shift(1).rolling(k).max()[::-1].to_numpy()
    return np.flatnonzero((x > before) & (x >= after))


def _usual(df):
    """The usual height of a bar as known at each bar: the median of the last 100."""
    return (df["High"] - df["Low"]).rolling(100, min_periods=1).median().to_numpy(float)


def swing_lines(df, side, k=10, lookback=200, kind="trend", tol=0.005, touches=2, rising=None, poke=0.0, pitch=0.0, tol_bars=None, offset=0.0):
    """The line a chart reader would have on screen at each bar, drawn from swings confirmed by then.

    side     : "high" = over the highs (falling line / resistance), "low" = under the lows (rising line / support)
    k        : a swing tops (bottoms) the k bars on both sides, so it exists k bars after it happened
    lookback : how far back, in bars, the first anchor may be
    kind     : "trend" = through the newest swing and the earliest one before it that leaves no swing between
               them beyond the line; without `rising`, a falling line over highs or a rising one under lows
               "level" = horizontal, at `touches` or more swings within `tol` (0.005 = 0.5%) of each other;
               `tol_bars` = that distance in usual bar heights instead, the same on every interval
               "slope" = through the newest swing alone, as steep as the user drew it: `pitch`, in usual bar heights
               per bar, > 0 rising. 0 = the newest confirmed high (low) itself. `offset` = that line moved up (below 0: down)
               by so many usual bar heights, for a line drawn clear of the swings
    rising   : "trend" only: True / False = that direction on either side, e.g. a rising line over the highs
    poke     : "trend" only: a swing between may poke through by this many usual bar heights (POKE for a hand-drawn line)

    Columns: line, line_prev (the same line one bar earlier), slope (price per bar), a1, a2 (anchor bar
    positions), id (counts lines; 0 = none). Straight in price and in bars, like a TradingView line on a
    linear axis.
    """
    sign = _side(side)
    k, lookback = int(k), int(lookback)
    if k < 1 or lookback <= k:
        raise ValueError("k must be >= 1 and lookback > k")
    if kind not in ("trend", "level", "slope"):
        raise ValueError(f"kind must be 'trend', 'level' or 'slope', got {kind!r}")
    x = sign * df["High" if side == "high" else "Low"].to_numpy(float)
    n = len(x)
    away = -1.0 if rising is None else sign if rising else -sign      # the wanted slope of x
    usual = _usual(df)
    room = poke * usual + 1e-12 * np.abs(x)
    line, slope = np.full(n, np.nan), np.full(n, np.nan)
    a1, a2, ids = np.full(n, -1), np.full(n, -1), np.zeros(n, int)
    peaks = _peaks(x, k)
    born = peaks + k
    peaks, born = peaks[born < n], born[born < n]
    cur, num = None, 0          # cur = (first anchor, second anchor, price at second, slope)
    for j, i2 in enumerate(peaks):
        near = peaks[np.searchsorted(peaks, i2 - lookback):j]
        if kind == "trend":
            cur = None
            if len(near):
                s = (x[i2] - x[near]) / (i2 - near)
                # row = line from that swing, column = how far a swing after it is beyond the line
                over = np.triu(x[near] - x[i2] + s[:, None] * (i2 - near), 1)
                ok = np.flatnonzero((over.max(axis=1) <= room[born[j]]) & (s * away > 0))
                if len(ok):
                    cur = (near[ok[0]], i2, x[i2], s[ok[0]])
        elif kind == "slope":
            cur = (i2, i2, x[i2] + sign * offset * usual[born[j]], sign * pitch * usual[born[j]])
        else:
            hit = near[np.abs(x[near] - x[i2]) <= (tol * abs(x[i2]) if tol_bars is None else tol_bars * usual[born[j]])]
            if len(hit) + 1 >= touches:
                cur = (hit[0] if len(hit) else i2, i2, float(np.mean(np.append(x[hit], x[i2]))), 0.0)
            elif cur and i2 - cur[1] > lookback:
                cur = None
        if cur is None:
            continue
        if cur[1] == i2:
            num += 1
        end = born[j + 1] if j + 1 < len(born) else n
        bars = np.arange(born[j], end)
        line[bars] = cur[2] + cur[3] * (bars - cur[1])
        slope[bars], a1[bars], a2[bars], ids[bars] = cur[3], cur[0], cur[1], num
    return pd.DataFrame({"line": sign * line, "line_prev": sign * (line - slope), "slope": sign * slope,
                         "a1": a1, "a2": a2, "id": ids}, index=df.index)


def channel_lines(df, side, k=10, lookback=200, rising=None, poke=0.0, pitch=None, width=None, offset=0.0):
    """(low, high): the two edges of a channel at each bar, each a frame like swing_lines gives.

    pitch, width : the drawn slope and height, in usual bar heights, for a channel that runs along no two swings:
                   one edge through the newest swing on `side` (moved by `offset`), the other parallel that far away.

    One edge is the swing line on `side`; the other runs parallel through the farthest wick on the other side,
    from the first anchor to the bar the line was first known. That bar fixes the width: later wicks do not move it.
    """
    if pitch is not None:
        base = swing_lines(df, side, k, lookback, "slope", pitch=pitch, offset=offset)
        born = base["id"].ne(base["id"].shift()).to_numpy()
        gap = (width * pd.Series(_usual(df), index=df.index)).where(born).ffill()
        other = base.copy()
        other[["line", "line_prev"]] = base[["line", "line_prev"]].add(gap if side == "low" else -gap, axis=0)
        return (other, base) if side == "high" else (base, other)
    base = swing_lines(df, side, k, lookback, rising=rising, poke=poke)
    far = df["Low" if side == "high" else "High"].to_numpy(float)
    line, slope, a1, ids = (base[c].to_numpy() for c in ("line", "slope", "a1", "id"))
    first = np.flatnonzero((ids > 0) & (np.append(0, ids[:-1]) != ids))
    width = np.zeros(ids.max() + 1 if len(ids) else 1)
    for i in first:
        gap = far[a1[i]:i + 1] - (line[i] + slope[i] * np.arange(a1[i] - i, 1))
        width[ids[i]] = gap.min() if side == "high" else gap.max()
    other = base.copy()
    other[["line", "line_prev"]] = base[["line", "line_prev"]].add(width[ids], axis=0)
    return (other, base) if side == "high" else (base, other)


# ── figures: shapes read off the sequence of confirmed swings ─────────────────
# Each takes the swings known so far, oldest first: [(bar, +1 high / -1 low, price)], highs and lows alternating, and
# returns the line to trade, (bar, price, slope), with its stop, its goal and the bars it rests on — or None.
# Written for a long only: a short is the same figure on the bars turned upside down.
def _fib(zz, ratio=0.618, leg="whole"):
    """A pullback in the last rise, up to the newest high. leg "whole" = from the lowest low since a higher high,
    "last" = from the low just before it."""
    top, start = zz[-1], None
    if top[1] < 0:
        return None
    if leg == "last":
        start = zz[-2] if len(zz) > 1 else None
    for q in reversed(zz[:-1] if leg == "whole" else []):
        if q[2] >= top[2]:
            break
        if q[1] < 0 and (start is None or q[2] < start[2]):
            start = q
    if start is None or start[2] >= top[2]:
        return None
    return {"line": (top[0], top[2] - ratio * (top[2] - start[2]), 0.0), "stop": start[2], "goal": top[2], "at": (start[0], top[0])}


def _way(slope, bars, size):
    """-1 falling, 0 flat, 1 rising: flat = it moves less than 15% of the figure's size over its length."""
    return 0 if abs(slope) * bars < 0.15 * size else 1 if slope > 0 else -1


def _hull(q, room):
    """The lines through two of these highs (bar, price) that no later one is more than `room` over: arrays (first, second), by position.
    From each high the last one that can be joined, so the turns between them are passed over as an eye does."""
    n, x = np.array([i for i, _ in q], float), np.array([v for _, v in q], float)
    with np.errstate(divide="ignore", invalid="ignore"):
        run = n[None, :] - n[:, None]
        slope = np.where(run > 0, (x[None, :] - x[:, None]) / run, -np.inf)
        least = np.where(run > 0, (x[None, :] - x[:, None] - room) / run, -np.inf).max(axis=1)
    ok = slope >= least[:, None]
    ok &= run > 0
    first = np.flatnonzero(ok.any(axis=1))
    return first, len(q) - 1 - np.argmax(ok[first][:, ::-1], axis=1)


def _long_triangle(zz, room, slopes):
    """`_triangle` through any two highs and any two lows with nothing beyond the line since: the longest pair of lines there is."""
    highs, lows = ([(i, sign * v) for i, side, v in zz if side == sign] for sign in (1, -1))
    if min(len(highs), len(lows)) < 2:
        return None
    (h1, h2, a, up), (l1, l2, b, low) = (
        (i[p], i[q], v[q], (v[q] - v[p]) / (i[q] - i[p])) for i, v, (p, q) in ((np.array([z[0] for z in s]), np.array([z[1] for z in s]), _hull(s, room)) for s in (highs, lows)))
    h1, h2, a, up = (v[:, None] for v in (h1, h2, a, up))
    b, low, last = -b, -low, zz[-1][0]
    first, end = np.minimum(h1, l1), np.maximum(h2, l2)
    gap = lambda n: a + up * (n - h2) - b - low * (n - l2)
    size, left, span = gap(first), gap(last), end - first
    way = lambda m: np.where(np.abs(m) * span < 0.15 * size, 0, np.sign(m))
    # the shorter line runs along a fifth of the figure at least, and they lie over each other: else they are two lines
    ok = (size > 0) & (left > 0) & (gap(end) < 0.75 * size) & (np.minimum(h2 - h1, l2 - l1) * 5 >= span) & (np.maximum(h1, l1) < np.minimum(h2, l2))
    if slopes:
        ok &= (way(up) == slopes[0]) & (way(low) == slopes[1])
    if not ok.any():
        return None
    i, j = np.unravel_index(np.argmax(np.where(ok, (h2 - h1) + (l2 - l1), -1)), ok.shape)
    h1, h2, a, up = (v[i, 0] for v in (h1, h2, a, up))
    l1, l2, b, low = (v[j] for v in (l1, l2, b, low))
    return {"line": (int(h2), float(a), float(up)), "lower": (int(l2), float(b), float(low)), "stop": next(v for _, side, v in reversed(zz) if side < 0), "reach": float(size[i, j]),
            "at": (int(h1), int(h2), int(l1), int(l2)), "until": int(last + left[i, j] / (low - up)), "since": int(last) + 1}


def _triangle(zz, slopes=None, skip=None):
    """Two lines closing in, through the last two highs and the last two lows: triangles and wedges.
    slopes : (upper, lower) as `_way` names them, for one kind only — (0, 1) is an ascending triangle.
    skip : not the last two but any two, the turns between them on or inside the lines: how far one may be beyond, in price (`_records` sets it)."""
    if skip:
        return _long_triangle(zz, skip, slopes)
    if len(zz) < 4:
        return None
    (h1, h2), (l1, l2) = ([q for q in zz[-4:] if q[1] == s] for s in (1, -1))
    up, low = (h2[2] - h1[2]) / (h2[0] - h1[0]), (l2[2] - l1[2]) / (l2[0] - l1[0])
    gap = lambda n: h2[2] + up * (n - h2[0]) - l2[2] - low * (n - l2[0])
    first, last = zz[-4][0], zz[-1][0]
    size = gap(first)
    if size <= 0 or not 0 < gap(last) < 0.75 * size or (slopes and tuple(slopes) != (_way(up, last - first, size), _way(low, last - first, size))):
        return None
    return {"line": (h2[0], h2[2], up), "lower": (l2[0], l2[2], low), "stop": l2[2], "reach": size, "at": (h1[0], h2[0], l1[0], l2[0]),
            "until": int(last + gap(last) / (low - up))}


def _last(side):
    """The newest swing high (or low), traded at a stop and a goal so many usual bar heights from the entry's Close."""
    def shape(zz, stop_x, goal_x):
        return {"line": (zz[-1][0], zz[-1][2], 0.0), "stop_x": stop_x, "goal_x": goal_x, "at": (zz[-1][0],)} if zz[-1][1] == side else None
    return shape


def _double(zz, loose=False):
    """A double bottom: two lows at one level (15% of the height between them and the high in the middle), after a fall.
    loose, here and below = as unevenly as people still draw one."""
    if len(zz) < 3 or zz[-1][1] > 0:
        return None
    (i, _, a), (m, _, neck), (j, _, b) = zz[-3:]
    height = neck - min(a, b)
    if abs(a - b) > (0.3 if loose else 0.15) * height or (len(zz) > 3 and not loose and zz[-4][2] <= neck):
        return None
    return {"line": (m, neck, 0.0), "stop": min(a, b), "goal": neck + height, "at": (i, m, j), "turns": ((i, a), (m, neck), (j, b))}


def _shoulders(zz, loose=False):
    """An inverse head and shoulders: the lowest low between two higher ones of about one depth; the line is the neck."""
    if len(zz) < 5 or zz[-1][1] > 0:
        return None
    (i, _, left), (m, _, n1), (j, _, head), (o, _, n2), (e, _, right) = zz[-5:]
    slope = (n2 - n1) / (o - m)
    height = n1 + slope * (j - m) - head
    deep, uneven, tilt = (0.05, 0.6, 0.8) if loose else (0.2, 0.35, 0.5)
    if min(left, right) - head < deep * height or abs(left - right) > uneven * height or abs(n2 - n1) > tilt * height:
        return None
    return {"line": (o, n2, slope), "stop": right, "reach": height, "at": (i, m, j, o, e), "turns": ((i, left), (m, n1), (j, head), (o, n2), (e, right))}


def _flag(zz, loose=False):
    """A bull flag or pennant: one leg up (the pole), then two dips that keep over half of it under a line that does not rise."""
    if len(zz) < 5 or zz[-1][1] > 0:
        return None
    (i, _, foot), (m, _, top), (n, _, d1), (o, _, h2), (e, _, d2) = zz[-5:]
    pole = top - foot
    if h2 > top + 0.1 * loose * pole or min(d1, d2) < top - (0.65 if loose else 0.5) * pole or e - m > (4 if loose else 3) * max(m - i, 5):
        return None
    return {"line": (o, h2, (h2 - top) / (o - m)), "stop": d2, "reach": top - foot, "at": (i, m, e), "turns": ((i, foot), (m, top), (n, d1), (o, h2), (e, d2))}


FIGURES = {"fib": (_fib, "bounce"), "triangle": (_triangle, "break"), "double": (_double, "break"), "shoulders": (_shoulders, "break"),
           "flag": (_flag, "break"), "box_break": (_last(1), "break"), "box_bounce": (_last(-1), "bounce")}


def _flip(df):
    return pd.DataFrame({"High": -df["Low"], "Low": -df["High"], "Close": -df["Close"]}, index=df.index)


def _turns(df, size):
    """Turns by how far price came back, as an eye sees them: [(bar, +1 high / -1 low, price, bar it is known)]. A high is
    one once price is `size` usual bar heights under it."""
    hi, lo, back = df["High"].to_numpy(float), df["Low"].to_numpy(float), size * _usual(df)
    out, up, top, low = [], None, 0, 0
    for i in range(1, len(hi)):
        if hi[i] > hi[top]:
            top = i
        if lo[i] < lo[low]:
            low = i
        if up is not False and top < i and hi[top] - lo[i] > back[i]:
            out.append((top, 1, hi[top], i))
            up, low = False, i
        elif up is not True and low < i and hi[i] - lo[low] > back[i]:
            out.append((low, -1, lo[low], i))
            up, top = True, i
    return out


def _swings(df, k):
    """[(bar, +1 high / -1 low, price, bar it is known)] of the swings of `k`, in time order."""
    hi, lo = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    return sorted([(int(i), 1, hi[i], int(i) + k) for i in _peaks(hi, k)] + [(int(i), -1, lo[i], int(i) + k) for i in _peaks(-lo, k)])


def _records(df, shape, k, lookback, size=None, start=0, made=None, **opt):
    """[(bar it is known, what the shape returned)], in time order. size = the swings are `_turns` of it, not those of `k`.
    skip (a triangle) = every swing counts, two highs in a row too. start = nothing is looked for at swings before that bar;
    made = (`_swings`, `_usual`) of these bars, when there are many settings to try on them."""
    swings = _turns(df, size) if size else made[0] if made else _swings(df, k)
    zz, out, skip = [], [], opt.pop("skip", False)
    usual = POKE * (made[1] if made else _usual(df)) if skip else None
    for *q, born in swings:
        if born >= len(df):
            break
        if skip:
            zz = [z for z in zz if z[0] >= q[0] - lookback] + [q]
            got = shape(zz, skip=float(usual[born]) or 1e-12, **opt) if q[0] >= start else None
            if got:
                out.append((born, got))
            continue
        if zz and zz[-1][1] == q[1]:
            if (q[2] - zz[-1][2]) * q[1] <= 0:
                continue                 # a second high under the first says nothing new
            zz.pop()
        zz = [z for z in zz if z[0] >= q[0] - lookback] + [q]
        got = shape(zz, **opt)
        if got:
            out.append((born, got))
    return out


def figure(df, kind, k=10, lookback=200, down=False, **opt):
    """A figure of FIGURES at each bar, from swings confirmed by then. down = the bearish one.

    Columns: line, line_prev, slope, id as swing_lines gives; stop and goal = where a trade taken on that bar ends.
    One figure holds until the next one, `lookback` bars, or price past its stop or its goal.
    """
    return _figure(df, kind, k, lookback, down, **opt)[0]


def _figure(df, kind, k, lookback, down, **opt):
    """(`figure`'s frame, the place in the list of the record each bar goes by, -1 = none, that list)."""
    shape, _ = FIGURES[kind]
    if down and opt.get("slopes"):
        opt["slopes"] = tuple(-s for s in opt["slopes"][::-1])
    k, lookback = int(k), int(lookback)
    if k < 1 or lookback <= k:
        raise ValueError("k must be >= 1 and lookback > k")
    d = _flip(df) if down else df
    hi, lo, close, n = d["High"].to_numpy(float), d["Low"].to_numpy(float), d["Close"].to_numpy(float), len(d)
    usual = _usual(df)
    out = np.full((n, 4), np.nan)
    ids, num, which = np.zeros(n, int), 0, np.full(n, -1)
    recs, was, over = _records(d, shape, k, lookback, **opt), None, None
    for j, (born, f) in enumerate(recs):
        end = min(recs[j + 1][0] if j + 1 < len(recs) else n, born + lookback, f.get("until", n), n)
        since = f.get("since", max(f["at"]) + 1)
        if "since" in f and f["at"] == over:      # this very figure ended before: a new turn inside it does not bring it back
            continue
        gone = np.flatnonzero((lo[since:end] < f.get("stop", -np.inf)) | (hi[since:end] > f.get("goal", np.inf)))
        end = min(end, since + gone[0]) if len(gone) else end
        if len(gone):
            over = f["at"]
        num += "since" not in f or f["at"] != was
        was = f["at"]
        if end <= born:
            continue
        bars, (b, price, slope) = np.arange(born, end), f["line"]
        out[bars, 0], out[bars, 1] = price + slope * (bars - b), slope
        out[bars, 2] = f["stop"] if "stop" in f else close[bars] - f["stop_x"] * usual[bars]
        out[bars, 3] = f["goal"] if "goal" in f else out[bars, 0] + f["reach"] if "reach" in f else close[bars] + f["goal_x"] * usual[bars]
        ids[bars], which[bars] = num, j
    sign = -1.0 if down else 1.0
    return pd.DataFrame({"line": sign * out[:, 0], "line_prev": sign * (out[:, 0] - out[:, 1]), "slope": sign * out[:, 1],
                         "stop": sign * out[:, 2], "goal": sign * out[:, 3], "id": ids}, index=df.index), which, recs


def figure_events(df, fig, kind, down=False):
    """True on the bar a trade of this figure starts, decided on its Close."""
    mode = FIGURES[kind][1]
    return line_events(df, fig, "low" if (mode == "bounce") != down else "high", mode, tol=0.0) != 0


def conditions(df):
    """What price was doing at each bar, one True / False column each, from bars up to that one: what marks on a chart
    are compared by (`calibrate` on a "mark"), and what a strategy built from them trades."""
    o, h, l, c, usual = df["Open"], df["High"], df["Low"], df["Close"], _usual(df)
    top, bottom, mean = h.rolling(20).max().shift(1), l.rolling(20).min().shift(1), c.rolling(50).mean()
    move = c - c.shift(5)
    out = {"closes_over_20_bar_high": c > top, "closes_under_20_bar_low": c < bottom, "new_20_bar_low": l < bottom, "new_20_bar_high": h > top,
           "dips_under_20_bar_low_and_closes_back": (l < bottom) & (c > bottom), "pokes_over_20_bar_high_and_closes_back": (h > top) & (c < top),
           "fell_3_usual_bars_in_5": move <= -3 * usual, "rose_3_usual_bars_in_5": move >= 3 * usual,
           "big_up_bar": c - o >= 1.5 * usual, "big_down_bar": o - c >= 1.5 * usual,
           "crosses_over_50_bar_average": (c > mean) & (c.shift(1) <= mean.shift(1)), "crosses_under_50_bar_average": (c < mean) & (c.shift(1) >= mean.shift(1))}
    if "Volume" in df:
        out["volume_twice_usual"] = df["Volume"] >= 2 * df["Volume"].rolling(20).median().shift(1)
    return pd.DataFrame(out, index=df.index)


# conditions' columns in the words for the user
_SAY = {
    "closes_over_20_bar_high": ("收盤突破前 20 根高點", "a close above the last 20 bars' high"),
    "closes_under_20_bar_low": ("收盤跌破前 20 根低點", "a close below the last 20 bars' low"),
    "new_20_bar_low": ("創 20 根新低，影線也算", "a new 20-bar low, wicks count"), "new_20_bar_high": ("創 20 根新高，影線也算", "a new 20-bar high, wicks count"),
    "dips_under_20_bar_low_and_closes_back": ("跌破前 20 根低點又收回", "a dip below the last 20 bars' low that closes back above"),
    "pokes_over_20_bar_high_and_closes_back": ("突破前 20 根高點又掉回", "a poke above the last 20 bars' high that closes back below"),
    "fell_3_usual_bars_in_5": ("5 根內急跌", "a sharp drop within 5 bars"), "rose_3_usual_bars_in_5": ("5 根內急漲", "a sharp rise within 5 bars"),
    "big_up_bar": ("一根大漲", "one big up bar"), "big_down_bar": ("一根大跌", "one big down bar"),
    "crosses_over_50_bar_average": ("站上 50 根均線", "a cross above the 50-bar average"), "crosses_under_50_bar_average": ("跌破 50 根均線", "a cross below the 50-bar average"),
    "volume_twice_usual": ("成交量是平常兩倍", "twice the usual volume"),
}
# …and in English as a button, short enough to be drawn as one; the Chinese is the same. The 20 is the one of `conditions`
_MARK_BUTTON = {
    "closes_over_20_bar_high": "Close above the 20-bar high", "closes_under_20_bar_low": "Close below the 20-bar low",
    "new_20_bar_low": "New 20-bar low, wicks count", "new_20_bar_high": "New 20-bar high, wicks count",
    "dips_under_20_bar_low_and_closes_back": "Break 20-bar low, close back", "pokes_over_20_bar_high_and_closes_back": "Break 20-bar high, close back",
}
# When marks give a rule without asking the user: three marks or more, all of them share it, and at most one bar in ten
# has it. More common than that it trades all the time; with fewer marks, one of the 16 facts looked at often fits by
# accident (two marks: 16 * 0.1 ** 2 = 16%, three: 1.6%). That holds for separate marks only: marks within APART bars of
# each other count as one for what price did; an hour, a weekday, a day of the month needs three dates, weeks, months.
RARE, MIN_MARKS, APART = 0.10, 3, 20


def _facts(df, at, utc_offset=None):
    """What the marked bars have in common → {"facts", "rule", "ask"}. A fact: a condition met on the bar or next to it (a mark is put
    by hand) at half the marks or more, with how often it is met on any bar; several marks: the clock and the calendar too, on two
    dates, weeks or months at least. rule = the rarest one that all marks share, when it is rare enough and the marks are
    separate enough (RARE, MIN_MARKS, APART), or None; ask = there is none."""
    at = sorted(set(at))
    near = conditions(df).astype(float).rolling(3, center=True, min_periods=1).max()
    places = 1 + int((np.diff(at) > APART).sum())
    rows = [(name, int(col.iloc[at].sum()), float(col.mean()), _SAY[name], places) for name, col in near.items()]
    if len(at) > 1:
        t, day = df.index, df.index.normalize()
        clock = (("hour", t.hour, day, "{}", "{}"), ("weekday", t.weekday, day - pd.to_timedelta(t.weekday, unit="D"), "星期{}", "on a {}"),
                 ("day_of_month", t.day, t.year * 12 + t.month, "每月 {} 號", "on day {} of the month"))
        for name, v, period, zh, en in clock:
            most = int(pd.Series(v[at]).mode()[0])
            apart = len(set(period[at][v[at] == most]))
            if len(set(v)) > 1 and apart > 1:
                named = ("一二三四五六日"[most], ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[most]) if name == "weekday" else (most, most)
                if name == "hour":           # said on the user's own clock
                    off = utc_offset or 0
                    zone, h_ = (("台北時間", "Taipei time") if off == 8 else (f"UTC{off:+g}" if off else "UTC",) * 2), int((most + off) % 24)
                    named = f"{zone[0]} {h_} 點", f"at {h_}:00 {zone[1]}"
                rows.append((f"{name} == {most}", int((v[at] == most).sum()), float((v == most).mean()), (zh.format(named[0]), en.format(named[1])), apart))
    rows = sorted((r for r in rows if r[1] and r[1] * 2 >= len(at)), key=lambda r: (-r[1], r[2]))[:8]
    rule = next((r[0] for r in rows if r[1] == len(at) and r[4] >= MIN_MARKS and r[2] <= RARE), None)
    return {"facts": [{"fact": f, "marks": f"{n}/{len(at)}", "any_bar_pct": round(100 * p, 1), "zh": zh, "en": en} for f, n, p, (zh, en), _ in rows],
            "rule": rule, "ask": rule is None}


_MARKS_THEN = 'Their answer → `tell` these marks again with asked="marks", 「你決定」 → asked="marks decide": it gives the DRAWING.'


def _ask_lines(found, asked="", sells=True):
    """What `tell` prints for marks: the agent does not weigh the facts itself."""
    facts, put = found["facts"], set((asked or "").split())
    if found["ask"] and "decide" in put:
        rule = facts[0]["fact"] if facts else "closes_over_20_bar_high"
        said = (facts[0]["zh"], facts[0]["en"]) if facts else _SAY[rule]
        return [f"RULE: {rule}. Test it now, no question. The reply says this too, word for word:", *_fill(ASK_TEXT["decided"], rule=said)]
    if found["ask"] and "marks" in put:
        return ["ANSWERED: their pick, or their own words, is the rule. Test it now, no question."]
    many = facts[0]["marks"].split("/")[1] if facts else ""
    count = lambda f: f["marks"].split("/")[0]
    if not found["ask"]:
        f = next(q for q in facts if q["fact"] == found["rule"])
        return [f"RULE: {found['rule']}. Test it now, no question (arrows that point down: the last line here first). Say it with the count, word for word:",
                f"{many} 個標記裡有 {count(f)} 個：{f['zh']}（平常約 {f['any_bar_pct']}% 的 K 線會遇到）。", f"{count(f)} of {many} marks: {f['en']} (about {f['any_bar_pct']}% of all bars see it).",
                "The user did not say which side → long, and say so: 「你沒說方向，我先用做多測。」 / \"You did not say which side, so I tested buying.\""] + [
                "But arrows that point down, and no side said → no backtest yet, one question with a button for each: 「向下的箭頭，你想測做空還是做多？」 / \"Your arrows point down: test selling short or buying?\""] * sells
    pick = [f for f in facts if f["any_bar_pct"] <= 33][:3]
    if not pick:
        return ["ASK: no strategy file and no backtest in this turn. The marks have nothing in common that is rare. The question, word for word:",
                "這幾個位置，你是看到什麼才標記的？", "What did you see at these places?", _MARKS_THEN]
    lone, name = many == "1", lambda f: (f["zh"], _MARK_BUTTON.get(f["fact"], f["en"][0].upper() + f["en"][1:]))
    return ["ASK: no strategy file and no backtest in this turn. The marks are too few or too close together, or nothing rare holds at every one. One question, each line below it a button"
            + ("; one mark, so no count:" if lone else " (its count goes under the question):"), f"{'這個' if lone else '這些'}位置，你想測哪一種？", "Which of these do you want to test?"] + [
            f"- {name(f)[0]}" + f"｜{many} 個標記裡有 {count(f)} 個" * (not lone) + f" / {name(f)[1]}" + f" | {count(f)} of {many} marks" * (not lone) for f in pick] + [
            "Which condition each one is, for the strategy (20 bars, as the button says):", *(f"  {f['zh']} = {f['fact']}: {f['en']}" for f in pick), _MARKS_THEN]


_SHAPE = ("triangle", *SHAPES)


def _fib_line(found, asks=False):
    """How far a Fibonacci is from the move the rule takes; asks: before the test, so nothing on what was tested."""
    if "move" not in found:
        return ("你畫的那段沒有明顯的漲跌。", "There is no clear move where you drew it.") if asks else ("你畫的那段沒有明顯的漲跌，所以用每一段最近的漲跌測。", "There is no clear move where you drew it, so the test uses each latest move.")
    px = _px
    (p, q), r, own = found["move"], found["drawn_ratio"], found["use"]["OPTIONS"]["ratio"]
    by = [f"{_pct(100 * abs(v / was - 1))}%" for v, was in zip((p, q), found["drawn_move"])] if found.get("drawn_move") else None
    zh, en = f"你畫的兩端不在高低點上，最接近的一段是 {px(p)} 到 {px(q)}", f"Your ends are not on a high and a low; the closest move is {px(p)} to {px(q)}"
    if by:
        zh, en = zh + f"（起點差 {by[0]}，終點差 {by[1]}）", en + f" ({by[0]} off at the start, {by[1]} at the end)"
    if not asks:
        zh, en = zh + "，所以用這種段落測", en + ", so moves like that are tested"
        if own != r:
            zh, en = zh + f"；你的 {r:g} 落在它的 {own:g}，所以進場用 {own:g}", en + f"; your {r:g} is its {own:g}, so {own:g} is the entry"
    return zh + "。", en + "."


def _usual_one(head, kind, use):
    """`_unlike_head`'s sentence, and what was tested instead."""
    (zh, en), shape = head, _FIGURE[kind, bool(use["DOWN"])]
    return f"{zh[:-1]}，所以測的是一般的{shape[0]}。", f"{en[:-1]}, so I tested the usual {shape[1]}."


def _like_lines(found, told=False):
    """What `tell` prints on how close the rule's lines come to the drawn one: the agent does not judge that itself. told: the question
    they just answered said it."""
    like, kind, use, gap = found.get("like"), found["kind"], found.get("use") or {}, found.get("gap_pct")
    gone = ["ANOTHER LINE NOW: it drew theirs then, so test it. AFTER THE RESULT in the reply, word for word:", *found["another"]] if found.get("another") else []
    if like not in ("similar", "far"):
        return gone
    far = like == "far"
    if gone and use.get("OFFSET"):       # it says that the line is drawn clear of the swings, too
        return gone + (["NOT ALIKE: never call it 「類似」 / \"similar\", and say nothing more on how it differs."] if far else [])
    if far and told:
        return gone + ["NOT ALIKE: test it now, and never call it 「類似」 / \"similar\". The question they answered said how it differs: not again, the reply opens with the result."]
    if kind == "fib":
        zh, en = _fib_line(found)
    elif kind in _SHAPE:
        zh, en = _usual_one(_unlike_head(found), kind, use)
    else:
        level = use["KIND"] == "level" or use.get("PITCH") == 0
        name = (("水平壓力", "a horizontal resistance") if use["SIDE"] == "high" else ("水平支撐", "a horizontal support")) if level else ("類似的線", "a similar line")
        if "now" in found:
            zh, en = found.get("lately") or _elsewhere(found["now"], found["drawn"], use["SIDE"])
            if "gap_ends" in found:                # nor was it ever
                zh, en = _join((zh, en), _far_line(found["gap_ends"] or (None, None), level, found.get("gap_bars")))
        elif use.get("OFFSET"):
            zh, en = _offset_line(use)
        elif far:
            zh, en = _far_line(found.get("gap_ends") or (None, None), level)
        else:
            zh, en = f"我當成{name[0]}來測，規則的線跟你畫的最多差 {gap:g}%。", f"I tested it as {name[1]}; the rule's line is at most {gap:g}% from yours."
    return gone + [("NOT ALIKE: test it now, and never call it 「類似」 / \"similar\". AFTER THE RESULT in the reply, word for word:" if far else "SIMILAR. Say this too, word for word:"), zh, en]


def line_events(df, lines, side, mode="break", buffer=0.0, tol=0.003, within=20):
    """+1 where price gives a long, -1 a short, 0 otherwise; decided on the bar's Close.

    mode "break"  : first Close beyond the line by `buffer` (0.002 = 0.2%). Highs broken → +1, lows broken → -1
         "retest" : after a break, within `within` bars, price comes back to within `tol` of that same line and
                    closes on the new side; a Close back through it by more than `tol` cancels
         "bounce" : price comes to within `tol` of an unbroken line and closes back off it. Lows → +1, highs → -1
    """
    sign = _side(side)
    if mode not in ("break", "retest", "bounce"):
        raise ValueError(f"mode must be 'break', 'retest' or 'bounce', got {mode!r}")
    c = sign * df["Close"].to_numpy(float)
    toward = sign * df["High" if side == "high" else "Low"].to_numpy(float)    # the wick on the line's side
    back = sign * df["Low" if side == "high" else "High"].to_numpy(float)      # the wick on the far side, after a break
    L, slope = sign * lines["line"].to_numpy(float), sign * lines["slope"].to_numpy(float)
    ids = lines["id"].to_numpy()
    n = len(c)
    pad = np.abs(L)
    past = np.zeros(n, bool)
    has = ids > 0
    past[has] = c[has] > L[has] + buffer * pad[has]
    # broken so far, counted per line: a line already broken gives no second break and no bounce
    seen = pd.Series(past).groupby(ids).cumsum().to_numpy()
    out = np.zeros(n, int)
    if mode == "bounce":
        broke = pd.Series(np.where(has, c > L, False)).groupby(ids).cumsum().to_numpy()
        near = np.zeros(n, bool)
        near[has] = toward[has] >= L[has] - tol * pad[has]
        fresh = near & ~np.append(False, near[:-1])
        out[has & fresh & (broke == 0)] = -1
        return pd.Series((out * sign).astype(int), index=df.index)
    before = np.append(np.nan, c[:-1])
    first = past & (seen == 1) & (before <= sign * lines["line_prev"].to_numpy(float) + buffer * pad)
    if mode == "break":
        out[first] = 1
    else:
        for b in np.flatnonzero(first):
            for t in range(b + 1, min(b + 1 + int(within), n)):
                lvl = L[b] + slope[b] * (t - b)
                if c[t] < lvl - tol * abs(lvl):
                    break
                if back[t] <= lvl + tol * abs(lvl) and c[t] > lvl:
                    out[t] = 1
                    break
    return pd.Series((out * sign).astype(int), index=df.index)


# ── the chart: what the rule had drawn at each entry ──────────────────────────
def _outline(df, kind, f, down, t):
    """The lines a person would draw for this figure, up to bar t: [[(bar, price), ...], ...]."""
    s = -1.0 if down else 1.0
    on = lambda q, n: (int(n), s * (q[1] + q[2] * (n - q[0])))
    line, at = f["line"], f["at"]
    if kind == "triangle":
        return [[on(line, at[0]), on(line, t)], [on(f["lower"], at[2]), on(f["lower"], t)]]
    if kind == "fib":
        return [[(at[0], s * f["stop"]), (at[1], s * f["goal"])], [on(line, at[0]), on(line, t)]]
    if kind not in SHAPES:
        return [[on(line, at[0]), on(line, t)]]
    turns = [(int(i), s * v) for i, v in f["turns"]]
    if kind == "flag":                   # the pole, then both sides of the flag, as far as each other
        (n, low), (e, late) = turns[2], turns[4]
        return [turns[:2], [turns[1], on(line, t)], [turns[2], (int(t), late + (late - low) / (e - n) * (t - e))]]
    # down (up) into the first turn: from where price last was at the line the figure is traded at
    (i, _), (m, _) = f["turns"][:2]
    far = s * df["High" if s > 0 else "Low"].to_numpy(float)
    back = np.arange(max(0, i - 2 * (m - i)), i)
    over = back[far[back] >= line[1] + line[2] * (back - line[0])]
    return [([on(line, over[-1])] if len(over) else []) + turns + [on(line, t)], [on(line, m), on(line, t)]]


def _rests(kind, f, down):
    """The turns a figure rests on, [(bar, price)] left to right: those a user puts the points of one on, else its first and last, no price."""
    s = -1.0 if down else 1.0
    if kind == "fib":
        return [(int(f["at"][0]), s * f["stop"]), (int(f["at"][1]), s * f["goal"])]
    if kind in SHAPES:
        return [(int(i), s * v) for i, v in f["turns"] if i in f["at"]]
    return [(int(min(f["at"])), None), (int(max(f["at"])), None)]


def _drawn_there(df, c, rec):
    """The points the user drew (`noted`'s rec) on these bars, None = nothing to go by: another shape than the strategy's `c`, or no time these bars have."""
    use, kind = (rec or {}).get("use") or {}, c.get("KIND")
    if not rec or not rec.get("points") or use.get("KIND") != kind or (
            bool(use.get("DOWN")) != bool(c.get("DOWN")) if kind in FIGURES else None not in (use.get("SIDE"), c.get("SIDE")) and use["SIDE"] != c["SIDE"]):
        return None
    idx, close = _naive(df), df["Close"].to_numpy(float)
    try:
        pos, was = _positions(idx, rec["points"]), rec.get("close") or []
        there = [0 <= i < len(idx) and idx[i] == pd.Timestamp(p["time"]) for (i, _), p in zip(pos, rec["points"])]
    except (KeyError, TypeError, ValueError):       # an older note, with no time in it
        return None
    if max(i for i, _ in pos) < 0 or min(i for i, _ in pos) >= len(df):
        return None
    if rec["kind"] in ("trend", "channel", "triangle") and (len(pos) < 2 or any(q[0] == w[0] for q, w in zip(pos[::2], pos[1::2]))):
        return None                                  # most of it lies past these bars: no line left to lay one over
    if len(was) != len(pos):
        return pos
    # bars adjusted for dividends run lower than the ones drawn on; a point on a bar that is not here goes with the one next to it
    by = [(i, close[i] / v) for (i, _), v, ok in zip(pos, was, there) if ok and v]
    return [(i, p * min(by, key=lambda q: abs(q[0] - i))[1]) for i, p in pos] if by else pos


def _off_drawn(df, kind, pos, figure):
    """How far a figure of `entry_shapes` or `live_shape` is from the drawn one, in price, laid over it: to be held against `_limit`."""
    lines, turns = figure["lines"], figure["turns"]
    on = lambda q, n: _on(q, n) if q[1][0] > q[0][0] else q[0][1]
    if kind in ("level", "zone", "box"):
        price = pos[0][1] if kind == "box" else sum(p for _, p in pos) / len(pos)
        return abs(lines[-1][-1][1] - price)
    if kind in SHAPES or kind == "fib":
        if len(turns) != len(pos):
            return np.inf
        off = max(abs(v - p) for (_, v), (_, p) in zip(turns, pos))
        if kind == "fib":
            return off
        near = max(SHAPE_NEAR, (pos[-1][0] - pos[0][0]) // 16)       # drawn along the bodies: its turns are these when `calibrate` would say so
        return 0.0 if _on_candles(df, pos, near) and all(abs(q - i) <= near for (q, _), (i, _) in zip(turns, pos)) and _same_shape([p for _, p in pos], [v for _, v in turns]) else off
    drawn = _edges(pos) if kind in ("channel", "triangle") else [pos[:2]]
    if len(lines) != len(drawn):
        return np.inf
    lines = sorted(lines, key=lambda q: q[-1][1])
    return max(abs(on(q, n) - v) for q, d in zip(lines, drawn) for n, v in d)


def off_theirs(df, c, rec, figure):
    """Whether an edge of the rule's channel or triangle runs so far from the drawn one that the chart must not call it the user's: past LIKE of
    the height the two take up. `_limit` lets a wide figure be that far off near its tip. figure: one `theirs` found."""
    pos, kind = _drawn_there(df, c, rec), rec["kind"]
    if not pos or kind not in ("channel", "triangle"):
        return False
    prices = [p for _, p in pos] + [p for q in figure["lines"] for _, p in q]
    return bool(_off_drawn(df, kind, pos, {"lines": figure["lines"], "turns": None}) > LIKE * (max(prices) - min(prices)))


def own_shape(df, shapes, c, rec):
    """The place in `entry_shapes`'s list of the entry on the figure the user drew (`noted`'s rec), None = the rule did not get in on it: the
    one of the same shape, as near in price as `calibrate` asks of that kind, with the most of the drawing's time in it: half of it at least,
    unless it is a line, a channel or a triangle and price got there after its last point: the rule may have the same lines from later turns.
    A level is told by its price alone, the closest one: when it was clicked means nothing. The bars are those `calibrate` looks at."""
    pos = _drawn_there(df, c, rec)
    if not pos:
        return None
    kind, a, b, best = rec["kind"], min(i for i, _ in pos), max(i for i, _ in pos), []
    limit = _limit(df, kind, pos)
    last = int(_naive(df).searchsorted(pd.Timestamp(rec["last"]))) if rec.get("last") else b        # the bar it was drawn on
    seen = min(a, last) - 1000
    for n, q in enumerate(shapes):
        off, first = _off_drawn(df, kind, pos, q), min(p[0] for line in q["lines"] for p in line)
        if off > limit:
            continue
        if kind in ("level", "zone"):
            if q["at"] >= seen:
                best.append((round(off / limit, 6), max(0, first - b, a - q["at"]), n))
            continue
        over = min(b, q["at"]) - max(a, first)
        if (over >= 0.5 * (b - a) and over >= 0 or kind in ("trend", "channel", "triangle") and q["at"] > min(b, last)) and q["turns"][-1][0] - q["turns"][0][0] <= WIDER * (b - a):
            best.append((-over, off, n))
    return min(best)[2] if best else None


def _past_drawn(df, kind, pos, c, last, since=None, up=True):
    """Has price closed past an edge the user drew, by more than a usual bar, since the drawing's last point? last: the bar it was drawn on, None = not known.
    since: any close over the upper edge (up) or under the lower one after that bar instead, however little, but not at a turn a line was drawn on.
    The rule's own edges are not theirs: it goes by the wicks, and the sides of a flag spread."""
    t, prices = len(df) - 1, [p for _, p in pos]
    n = np.arange(max(0, min(t - 1, since if since is not None else last if kind in ("level", "zone") and last is not None else min(max(i for i, _ in pos), t if last is None else last)) + 1), t + 1)
    if since is not None and kind not in ("level", "zone"):      # a turn drawn on its body has closes past the line right beside it
        n = n[(n > max(i for i, _ in pos)) | np.all([abs(n - i) > SHAPE_NEAR for i, _ in pos], axis=0)]
    if kind in ("channel", "triangle"):
        a, b = (_on(q, n) for q in _edges(pos))
        low, high = np.minimum(a, b), np.maximum(a, b)              # past the tip they have crossed
    elif kind == "shoulders":
        neck, head = _on([pos[1], pos[3]], n), prices[2]
        low, high = (neck, head) if head > prices[1] else (head, neck)
    elif kind == "box":
        low, high = sorted((prices[0], prices[2 if c["KIND"] == "box_bounce" else 1]))
    else:
        low, high = (_on(pos, n),) * 2 if kind == "trend" else (min(prices), max(prices))
    if kind in ("trend", "level", "zone"):       # one side only
        low, high = (low, np.inf) if c["SIDE"] == "low" else (-np.inf, high)
    close, room = df["Close"].to_numpy(float)[n], _usual(df)[t] if since is None else 0.0
    over, under = close > high + room, close < low - room
    return bool((over | under if since is None else over if up else under).any())


def live_shape(df, position, c, rec, left=False):
    """The figure the rule has on the last bar, when it is the one the user drew (`noted`'s rec) and price is still inside it: no entry on it
    yet, no close beyond an edge. For the chart alone, like `entry_shapes`; it knows the bars up to the last one and nothing else.
    → {"at": last bar, "lines": as there, "waits": "break" | "bounce", "down": traded short,
    "others": it got in on another line since the user's drawing starts, or holds a position now, "crossed": price closed past the
    user's own line, or a level as the chart has it, the way the rule waits for ("bounce": it was at the line since the last turn)} or None.
    left: for `past_shape`, the rule has gone by another one since: price may have left it, but not the way a break is waited for."""
    c = {**RULE, "SIDE": None, "ENTRY": None, **{k: v for k, v in c.items() if k in RULE or k in ("KIND", "SIDE", "ENTRY", "SWING_K", "LOOKBACK")}}
    pos, kind, t, close = _drawn_there(df, c, rec), c["KIND"], len(df) - 1, df["Close"].to_numpy(float)
    if not pos:
        return None
    if kind in FIGURES:
        frame, which, recs = _figure(df, kind, c["SWING_K"], c["LOOKBACK"], c["DOWN"], **c["OPTIONS"])
        if which[t] < 0:
            return None
        f, waits, down = recs[which[t]][1], FIGURES[kind][1], bool(c["DOWN"])
        ids, line, turns, lines = frame["id"].to_numpy(), float(frame["line"].iloc[t]), _rests(kind, f, down), _outline(df, kind, f, down, t)
        if kind in ("double", "shoulders"):      # it has not come back to the neck yet
            lines[0][-1] = (t, float(close[t]))
        edges = lines[-2:] if kind in ("triangle", "flag") else lines[-1:]
        over = (waits == "break") != down        # the line it is traded at is over price
    else:
        rule = dict(zip(("low", "high"), rule_lines(df, c)))
        both = {name: q.iloc[t] for name, q in rule.items()}
        waits, down = "bounce" if c["ENTRY"] == "bounce" else "break", False
        side = "low" if waits == "bounce" else "high"
        if any(q["id"] <= 0 for q in both.values() if kind == "channel" or q is both[side]):
            return None
        ids = rule[side]["id"].to_numpy()
        line, turns, over = float(both[side]["line"]), [(int(both[side]["a1"]), None), (int(both[side]["a2"]), None)], side == "high"
        lines = [[(int(n), float(q["line"] + q["slope"] * (n - t))) for n in (q["a1"], t)] for name, q in both.items() if kind == "channel" or name == side]
        edges = lines
    own = float(df["LINE"].iloc[t])
    if not np.isfinite(own) or abs(own - line) > 1e-9 * abs(line):        # LINE is another rule's
        return None
    first, level = min(p[0] for q in lines for p in q), rec["kind"] in ("level", "zone")       # where on the time axis a level was clicked means nothing
    a, b = (first, t) if level else (max(0, min(i for i, _ in pos)), min(t, max(i for i, _ in pos)))
    sign = np.sign(position.reindex(df.index).ffill().fillna(0.0).to_numpy(float))
    into = np.flatnonzero((sign != 0) & (sign != np.append(0.0, sign[:-1])))
    if b - max(a, first) < 0.5 * (b - a) or not level and turns[-1][0] - turns[0][0] > WIDER * (max(i for i, _ in pos) - a) or (ids[into] == ids[t]).any():      # an entry on another line says nothing about this one
        return None
    if _off_drawn(df, rec["kind"], pos, {"lines": lines, "turns": turns}) > _limit(df, rec["kind"], pos):
        return None
    n = np.arange(turns[-1][0] + 1, t + 1)
    at = [_on(q, n) if q[1][0] > q[0][0] else np.full(len(n), q[0][1]) for q in edges]
    under = [v.sum() < sum(w.sum() for w in at) / 2 for v in at] if len(at) > 1 else [not over]
    if any((close[n] < v).any() if low else (close[n] > v).any() for v, low in zip(at, under) if not left or waits == "break" and low != over):
        return None
    if not left and _past_drawn(df, rec["kind"], pos, c, int(_naive(df).searchsorted(pd.Timestamp(rec["last"]))) if rec.get("last") else None):
        return None
    crossed = any(_past_drawn(df, rec["kind"], q, c, None, since=a, up=over) for q in ([pos, [(first, line)]] if kind == "level" else [pos]))
    if waits == "bounce":                        # it waits for price at the line: was it there since the last turn, whatever it closed at
        v = next(v for v, low in zip(at, under) if low != over)
        crossed = bool((df["High"].to_numpy(float)[n] >= v if over else df["Low"].to_numpy(float)[n] <= v)[n > max(turns[-1][0], 0 if level else b) + SHAPE_NEAR].any())
    return {"at": t, "lines": lines, "waits": waits, "down": down, "others": bool((into >= min(a, first)).any() or sign[t]), "crossed": crossed}


def past_shape(df, position, c, rec, most=12):
    """The figure the user drew as the rule last had it, when it had it, got no entry on it and has left it since: what `live_shape` gives on
    the last bar it stood, else None. For the chart alone: "at" is that bar, "crossed" and "others" are up to it."""
    c = {**RULE, "SIDE": None, "ENTRY": None, **{k: v for k, v in c.items() if k in RULE or k in ("KIND", "SIDE", "ENTRY", "SWING_K", "LOOKBACK")}}
    pos, kind = _drawn_there(df, c, rec), c["KIND"]
    if not pos:
        return None
    a, e = min(i for i, _ in pos), max(i for i, _ in pos)
    level, last = rec["kind"] in ("level", "zone"), int(_naive(df).searchsorted(pd.Timestamp(rec["last"]))) if rec.get("last") else e
    if kind in FIGURES:
        q, off = _figure(df, kind, c["SWING_K"], c["LOOKBACK"], c["DOWN"], **c["OPTIONS"])[0], None
        ids = q["id"].to_numpy()
    else:
        both = rule_lines(df, c)
        q = both[c["ENTRY"] != "bounce"]
        ids = np.unique(np.array([w["id"].to_numpy() for w in (both if kind == "channel" else [q])]).T, axis=0, return_inverse=True)[1].reshape(-1)
        line, slope = q["line"].to_numpy(float), q["slope"].to_numpy(float)
        near = [[(0, sum(p for _, p in pos) / len(pos))]] if level else _edges(pos) if kind == "channel" else [pos[:2]]
        off = lambda t: min(max(abs(line[t] + slope[t] * (0 if level else i - t) - p) for i, p in d) for d in near)
    known, room = q["id"].to_numpy() > 0, _limit(df, rec["kind"], pos)
    ends = np.flatnonzero(known[:-1] & (ids[:-1] != ids[1:]))      # the last bar each of them stood
    for t in map(int, ends[ends >= (min(a, last) - 1000 if level else a)][::-1]):
        if not level and min(t, e) - a < 0.5 * (e - a) or off and off(t) > room:
            continue
        got = live_shape(df.iloc[:t + 1], position.reindex(df.index).iloc[:t + 1], c, rec, left=True)
        if got:
            first = min(p[0] for w in got["lines"] for p in w)
            return got if level or min(t, e) - max(a, first) >= 0.5 * (e - a) else None
        most -= 1
        if not most:
            return None
    return None


def _unseen(df, position, c, rec):
    """For a rule that draws theirs (`tell`: the same, or similar) where `theirs` finds none of it in the backtest: "had" = it had that figure and
    got no entry on it, "near" = it got in on one as good as theirs, "never" = it had none, theirs was over the day the rule could know it. None = cannot tell."""
    c = {**RULE, "SIDE": None, "ENTRY": None, **{k: v for k, v in c.items() if k in RULE or k in ("KIND", "SIDE", "ENTRY", "SWING_K", "LOOKBACK")}}
    pos, kind = _drawn_there(df, c, rec), c["KIND"]
    if not pos:
        return None
    level = rec["kind"] in ("level", "zone")      # where on the time axis it was clicked means nothing: the one it goes by now
    a, room = len(df) - 1 if level else max(0, min(i for i, _ in pos)), _limit(df, rec["kind"], pos)
    if kind in FIGURES:
        frame, which, recs = _figure(df, kind, c["SWING_K"], c["LOOKBACK"], c["DOWN"], **c["OPTIONS"])
        ids = np.asarray(which) + 1
        shape = lambda t: {"lines": _outline(df, kind, recs[which[t]][1], bool(c["DOWN"]), t), "turns": _rests(kind, recs[which[t]][1], bool(c["DOWN"]))}
    else:
        both = rule_lines(df, c)
        rows = list(both) if kind == "channel" else [both[c["ENTRY"] != "bounce"]]
        ids = np.array([q["id"].to_numpy() for q in rows])
        ids = np.where((ids > 0).all(axis=0), np.unique(ids.T, axis=0, return_inverse=True)[1].reshape(-1) + 1, 0)
        shape = lambda t: {"lines": [[(int(n), float(q["line"].iloc[t] + q["slope"].iloc[t] * (n - t))) for n in (q["a1"].iloc[t], t)] for q in rows],
                           "turns": [(int(rows[0][s].iloc[t]), None) for s in ("a1", "a2")]}
    sign = np.sign(position.reindex(df.index).ffill().fillna(0.0).to_numpy(float))
    into = (sign != 0) & (sign != np.append(0.0, sign[:-1]))
    ends, got = np.flatnonzero((ids > 0) & (ids != np.append(ids[1:], 0))), None
    for t in map(int, ends[ends >= a]):
        if _off_drawn(df, rec["kind"], pos, shape(t)) <= room:
            if into[(ids == ids[t]) & (level | (np.arange(len(ids)) >= a))].any():
                return "near"
            got = "had"
    return got or "never"


def _near_theirs(df, c, rec, got, shapes):
    """Whether one of the entries (`entry_shapes`) the chart shows with the figure they left (`past_shape`'s) is on a line as good as the user's
    own: as near as `_limit` asks or one usual bar height, as in `_another_now`, at their points or from where both lines run to the entry. Its arrow would speak against "never entered on it"."""
    pos, kind = _drawn_there(df, c, rec), rec["kind"]
    limit, a, on = max(_limit(df, kind, pos), float(_usual(df)[got["at"]])), min(i for i, _ in pos), lambda q, n: _on(q, n) if q[1][0] > q[0][0] else q[0][1]
    start = min(a, min(p[0] for w in got["lines"] for p in w))
    drawn = _edges(pos) if kind in ("channel", "triangle") else [pos[:2]] if kind == "trend" else None
    for q in shapes:
        if not start <= q["at"] <= got["at"] + PAST_TAIL:
            continue
        if _off_drawn(df, kind, pos, q) <= limit:
            return True
        edges = sorted(q["lines"], key=lambda w: w[-1][1])
        if drawn and len(edges) == len(drawn) and all(max(abs(on(w, n) - _on(d, n)) for n in (max(w[0][0], min(d[0][0], d[-1][0])), q["at"])) <= limit for w, d in zip(edges, drawn)):
            return True
    return False


def theirs(df, position, c, rec, shapes=None):
    """Which figure of the rule is the one the user drew: ("own", its place in `entry_shapes`'s list), ("live", `live_shape`'s), ("past",
    `past_shape`'s) or (None, None). "past" comes with what is known today: "newer": the rule has had another one since, "near": `_near_theirs`. A rule that is not like the drawing has none: nothing of it is called theirs."""
    if rec and rec.get("like") == "far" and not rec.get("elsewhere"):      # elsewhere: a level it did have, and goes by another one now
        return None, None
    shapes = entry_shapes(df, position, c) if shapes is None else shapes
    if shapes is None:
        return None, None
    own = own_shape(df, shapes, c, rec) if shapes else None
    if own is not None:
        return "own", own
    for name, find in (("live", live_shape), ("past", past_shape)):
        got = find(df, position, c, rec)
        if got and name == "past":
            got = {**got, "newer": bool(np.isfinite(df["LINE"].to_numpy(float)[got["at"] + 1:]).any()), "near": _near_theirs(df, c, rec, got, shapes)}
        if got:
            return name, got
    return None, None


def _broken_at(df, line, slope, side, breaks, t, within=20):
    """The bar whose line a "retest" entered on bar t came back to: as `line_events` finds it."""
    sign, c, back = _side(side), df["Close"].to_numpy(float), df["Low" if side == "high" else "High"].to_numpy(float)
    for b in breaks[(breaks < t) & (breaks >= t - within)][::-1]:
        n = np.arange(b + 1, t + 1)
        lvl = line[b] + slope[b] * (n - b)
        near, past = 0.003 * np.abs(lvl), sign * (c[n] - lvl)
        if (past >= -near).all() and past[-1] > 0 and sign * (back[t] - lvl[-1]) <= near[-1]:
            return int(b)
    return None


def figure_name(c):
    """What the chart calls the figure of a strategy with these constants: a fixed key the app has the words for, never shown itself."""
    kind, down = c["KIND"], bool(c.get("DOWN"))
    if kind in ("box_break", "box_bounce"):
        return "priorHigh" if (kind == "box_break") != down else "priorLow"
    if kind in ("double", "shoulders"):
        return {"double": ("doubleBottom", "doubleTop"), "shoulders": ("hsBottom", "hsTop")}[kind][down]
    if _is_level(c):
        return "resistance" if c["SIDE"] == "high" else "support"
    return {"slope": "trend"}.get(kind, kind) if kind in ("trend", "slope", "channel", "triangle", "flag", "fib") else None


def entry_shapes(df, position, c):
    """What the rule had drawn at each entry, whole: from its first turn to the bar of the entry signal. For the chart alone, once the
    signals are there: it looks back over bars the line was not known on, so no signal may read it.
    df : with the strategy's own LINE column; position : what it holds; c : its constants.
    → [{"at": bar, "lines": [[(bar, price), ...], ...], "turns": [(bar, price), ...] it rests on}], oldest first. An entry where LINE is not the line of these constants has none;
    None = that goes for all of them, LINE is another rule's."""
    c = {**RULE, "SIDE": None, "ENTRY": None, **{k: v for k, v in c.items() if k in RULE or k in ("KIND", "SIDE", "ENTRY", "SWING_K", "LOOKBACK")}}
    sign = np.sign(position.reindex(df.index).ffill().fillna(0.0).to_numpy(float))
    into, own, out = np.flatnonzero((sign != 0) & (sign != np.append(0.0, sign[:-1]))), df["LINE"].to_numpy(float), []
    is_own = lambda line, t: np.isfinite(own[t]) and abs(own[t] - line[t]) <= 1e-9 * abs(line[t])
    known = lambda line: [int(t) for t in into if is_own(line, t)]
    if c["KIND"] in FIGURES:
        frame, which, recs = _figure(df, c["KIND"], c["SWING_K"], c["LOOKBACK"], c["DOWN"], **c["OPTIONS"])
        for t in known(frame["line"].to_numpy(float)):
            f = recs[which[t]][1]
            out.append({"at": t, "lines": _outline(df, c["KIND"], f, c["DOWN"], t), "turns": _rests(c["KIND"], f, c["DOWN"])})
        return out if out or not len(into) else None
    both = dict(zip(("low", "high"), rule_lines(df, c)))
    side = max(both, key=lambda q: len(known(both[q]["line"].to_numpy(float))))      # which one LINE is
    edges = [[q[k].to_numpy(float) for k in ("line", "slope", "a1")] for name, q in both.items() if name == side or c["KIND"] == "channel"]
    line, slope, newest = (both[side][k].to_numpy(float) for k in ("line", "slope", "a2"))
    breaks = np.flatnonzero(line_events(df, both[side], side, "break")) if c["ENTRY"] == "retest" else None
    for t in map(int, into):
        b = t if breaks is None else _broken_at(df, line, slope, side, breaks, t)      # the line it came back to may be gone by now
        if b is not None and is_own(line, b):
            out.append({"at": t, "lines": [[(int(n), float(v[b] + m[b] * (n - b))) for n in (a1[b], t)] for v, m, a1 in edges], "turns": [(int(edges[0][2][b]), None), (int(newest[b]), None)]})
    return out if out or not len(into) else None


# ── which swings does this user pick ──────────────────────────────────────────
def _naive(df):
    """Bar times comparable with TradingView's: UTC, except daily bars stamped at local midnight, which keep
    their own date (Taipei 2024-01-05 00:00 is not 01-04 16:00 — the bar would be taken for its neighbour)."""
    idx = df.index
    if idx.tz is None:
        return idx
    local = idx.tz_localize(None)
    return local if len(idx) and (local == local.normalize()).all() else idx.tz_convert("UTC").tz_localize(None)


def _strength(x, i, cap):
    """How many bars on each side x[i] tops (0 = not a swing)."""
    k = 0
    while k < cap and i - k - 1 >= 0 and i + k + 1 < len(x) and x[i] > x[i - k - 1] and x[i] >= x[i + k + 1]:
        k += 1
    return k


def _drawn_at(df, side, i1, i2, k, lookback, rising=None, poke=0.0):
    """Bar position where swing_lines first has the line through i1 and i2, or None. Looks only at the bars that decide it."""
    if i2 + k >= len(df) or i2 <= i1:
        return None
    a = max(0, i2 - lookback - k - 100)      # 100: the bars `_usual` looks back
    last = swing_lines(df.iloc[a:i2 + k + 1], side, k, lookback, rising=rising, poke=poke).iloc[-1]
    return i2 + k if last["id"] > 0 and last["a1"] + a == i1 and last["a2"] + a == i2 else None


def _settings(df, side, i1, i2, top, least=1, fits=None):
    """{"k", "lookback", "drawn_at", "rising", "poke"} of the rule that draws the line through i1 and i2, or None.
    Largest k first: the fewest lines, so the closest to "only the obvious swings". `fits` = one more check on them."""
    x = df["High" if side == "high" else "Low"].to_numpy(float)
    rising = bool(x[i2] > x[i1])
    for k in range(top, least - 1, -1):
        for poke in (0.0, POKE):
            for lookback in dict.fromkeys(max(k + 1, int(np.ceil((i2 - i1) * f))) for f in (1.5, 1.25, 1.0)):
                at = _drawn_at(df, side, i1, i2, k, lookback, rising, poke)
                got = {"k": k, "lookback": lookback, "drawn_at": at, "rising": rising, "poke": poke}
                if at is not None and (fits is None or fits(got)):
                    return got
    return None


def _touched(df, side, pos, reach, cap, loose=0.0, fits=None):
    """The two swings a hand-drawn line really runs along, for a line whose ends were dropped past them.

    → (i1, i2, strength1, strength2, settings) or None. Both wicks within half a bar's usual range of the
    line, or within `loose` (a price: a channel is judged by its width); at least half the drawn length apart
    (a third when it runs past the last bar); price did not close beyond the line between them; and the rule
    redraws it. The most obvious pair wins.
    """
    (a, pa), (b, pb) = pos
    if b - a < 4:
        return None
    x, close, sign = df["High" if side == "high" else "Low"].to_numpy(float), df["Close"].to_numpy(float), _side(side)
    lo, hi = max(0, a - reach), min(len(x), b + reach + 1)
    at = pa + (pb - pa) * (np.arange(lo, hi) - a) / (b - a)
    usual = float(np.median(df["High"].to_numpy(float)[lo:hi] - df["Low"].to_numpy(float)[lo:hi]))
    near = lo + np.flatnonzero(np.abs(x[lo:hi] - at) <= max(usual / 2, loose))
    st = {int(i): _strength(sign * x, int(i), cap) for i in near}
    # swings under 5 bars are noise: a line that happens to pass near two of them runs along nothing
    on = [i for i in st if st[i] >= 5]
    # measured: half keeps wrong lines out; a line run on into the future has a longer tail, a third finds more of those
    apart = (b - a) / 2 if b < len(x) else (len(x) - 1 - a) / 3
    past = sign * (close[lo:hi] - at) > POKE * usual
    pairs = [(i, j) for i in on for j in on if j - i >= apart and x[i] != x[j] and not past[i - lo:j - lo].any()]
    for i, j in sorted(pairs, key=lambda q: (-min(st[q[0]], st[q[1]]), q[0] - q[1]))[:10]:
        found = _settings(df, side, i, j, min(st[i], st[j]), 5, fits)
        if found:
            return i, j, st[i], st[j], found
    return None


def join(df, a, b):
    """Two trend lines that belong together → one drawing for `calibrate` and `show`: a "channel" when they are close
    to parallel, a "triangle" when they close in on each other. ValueError when they are just two lines. df: as for `calibrate`."""
    if a["kind"] != "trend" or b["kind"] != "trend" or (a["symbol"], a["interval"]) != (b["symbol"], b["interval"]):
        raise ValueError("join takes two trend lines of the same symbol and interval")
    out = dict(a, tool="two lines", kind="channel", points=a["points"] + b["points"])
    t, v = zip(*_positions(_naive(df), out["points"]))       # by bar: every point past the last bar carries that bar's time
    if t[0] == t[1] or t[2] == t[3]:
        raise ValueError("one of the lines has both ends on the same bar")
    gap = lambda q: v[2] + (v[3] - v[2]) * (q - t[2]) / (t[3] - t[2]) - v[0] - (v[1] - v[0]) * (q - t[0]) / (t[1] - t[0])
    first, last = gap(min(t)), gap(max(t))
    if first * last > 0 and max(abs(first), abs(last)) <= 1.35 * min(abs(first), abs(last)):
        return out
    left, right = gap(max(t[0], t[2])), gap(min(t[1], t[3]))       # where both were drawn; the tips may cross a little
    if max(t[0], t[2]) < min(t[1], t[3]) and (0 < right / left < 0.75 or -0.3 < right / left <= 0):
        return dict(out, kind="triangle")
    raise ValueError("the two lines neither run parallel nor close in on each other: they are two lines")


def _positions(idx, points):
    """[(bar position, price)]; -1 or less = before the first bar, len(idx) or more = after the last one."""
    return [(int(idx.searchsorted(pd.Timestamp(p["time"]), side="right")) - 1 + max(0, p["bars_ahead"]), p["price"]) for p in points]


def _edges(pos):
    """A channel's points → its two lines, the lower one first. Three points: a line, and any point of the parallel one."""
    (a, pa), (b, pb) = pos[:2]
    if len(pos) == 3:
        off = pos[2][1] - pa - (pb - pa) * (pos[2][0] - a) / (b - a)
        lines = [pos[:2], [(a, pa + off), (b, pb + off)]]
    else:
        lines = [pos[:2], pos[2:]]
    return sorted(lines, key=lambda q: q[0][1] + (q[1][1] - q[0][1]) * (a - q[0][0]) / (q[1][0] - q[0][0]))


def _on(q, n):
    """Price at bar n of the line through q's two points."""
    return q[0][1] + (q[1][1] - q[0][1]) * (n - q[0][0]) / (q[1][0] - q[0][0])


def _channel_width(low, high):
    return min(_on(high, n) - _on(low, n) for n in (min(low[0][0], high[0][0]), max(low[1][0], high[1][0])))


def _channel_off(df, pos, side, got):
    """How far the two edges the rule draws with these settings are from the drawn ones, in channel widths."""
    low, high = _edges(pos)
    at, a = got["drawn_at"], max(0, got["drawn_at"] - got["lookback"] - 2 * got["k"] - 100)
    now = [f.iloc[-1] for f in channel_lines(df.iloc[a:at + 1], side, got["k"], got["lookback"], got["rising"], got["poke"])]
    return max(abs(f["line"] + f["slope"] * (n - at) - _on(q, n)) for f, q in zip(now, (low, high)) for n, _ in q) / _channel_width(low, high)


def _fit_channel(df, pos, reach, cap, res):
    """calibrate's part for a channel: the swings one edge runs along, then the parallel edge the rule puts opposite."""
    low, high = _edges(pos)
    width = _channel_width(low, high)
    if width <= 0:
        res["why"] = "not_a_channel"
        return

    for side in ("low", "high") if low[1][1] > low[0][1] else ("high", "low"):
        hit = _touched(df, side, low if side == "low" else high, reach, cap, 0.1 * width, lambda got: _channel_off(df, pos, side, got) <= CHANNEL_OFF)
        if hit:
            i1, i2, s1, s2, got = hit
            x = df["High" if side == "high" else "Low"].to_numpy(float)
            res.update(got, side=side, drawn_at=str(_naive(df)[got["drawn_at"]]), width_off_pct=round(float(100 * _channel_off(df, pos, side, got)), 1),
                       anchors=[{"bar": str(_naive(df)[q]), "price": float(x[q]), "strength": n} for q, n in ((i1, s1), (i2, s2))])
            return
    n = np.arange(max(0, min(i for i, _ in pos)), min(len(df), max(i for i, _ in pos) + 1))
    inside = (df["High"].to_numpy(float)[n] >= _on(low, n)) & (df["Low"].to_numpy(float)[n] <= _on(high, n))
    res["side"], res["rising"] = "low" if low[1][1] >= low[0][1] else "high", bool(low[1][1] > low[0][1])
    res["why"] = "not_swings" if inside.any() else "off_the_bars"


def _on_turns(df, pos, reach):
    """Is every drawn point on a turn of price: so the rule's figure being another one is not for where they were put."""
    room, hi, lo = POKE * float(_usual(df)[min(len(df) - 1, max(i for i, _ in pos))]), df["High"].to_numpy(float), df["Low"].to_numpy(float)
    turns = [(i, x[i]) for x, at in ((hi, _peaks(hi, 3)), (lo, _peaks(-lo, 3))) for i in at]
    return all(any(abs(q - i) <= reach and abs(v - p) <= room for q, v in turns) for i, p in pos)


def _fit_triangle(df, pos, reach, cap, res, sell=False):
    """calibrate's part for a triangle: the largest k whose two lines run where the drawn ones do. First through the last two highs and
    lows, then passing over the turns in between (`skip`), then turns by size, which is only a similar one. One the rule has while it
    stands comes before one that was over the day it was known (`_held`); sell: traded short, so over at another price."""
    low, high = _edges(pos)
    a, b = min(i for i, _ in pos), max(i for i, _ in pos)
    size, bars = _on(high, max(low[0][0], high[0][0])) - _on(low, max(low[0][0], high[0][0])), b - a
    size = min(size, high[0][1] - low[0][1]) if high[0][1] > low[0][1] else size      # one that leans has two heights: the stricter
    if size <= 0:
        res["why"] = "not_a_triangle"
        return
    res["down"] = False
    res["options"] = {"slopes": tuple(_way((q[1][1] - q[0][1]) / (q[1][0] - q[0][0]), bars, size) for q in (high, low))}
    lookback = int(1.5 * bars) + reach + 1
    near, best, drawn_way, made = max(reach, bars // 10), None, res["options"]["slopes"], {}
    res["drawn_way"] = drawn_way
    backs = [min(lookback, int(q * bars) + reach + 1) for q in (1.5, 1.15, 1)]       # a shorter one sees less of what was there before the figure
    tries = [(k, None, lookback, {}) for k in range(min(cap, lookback - 1), 2, -1)] + [(k, None, back, {"skip": True, "slopes": way}) for way in (drawn_way, None) for back in dict.fromkeys(backs) for k in (30, 20, 15, 10, 8, 6, 5, 4, 3) if k < min(back, cap + 1)]
    for k, turn, back, opt in tries + [(10, q, lookback, {}) for q in TURNS]:
        if best and best[0][0] is False and (turn or not any(best[0][1:3])):
            break
        # turns by size need a run-up to be the ones of the whole history, a usual bar height its 100 bars
        shift = max(0, a - (400 if turn else lookback + 100 if opt else bars // 2 + cap))
        part = df.iloc[shift:min(len(df), b + cap + 1)]
        if opt and k not in made:
            made[k] = _swings(part, k), _usual(part)
        for born, f in _records(part, _triangle, k, back, turn, *((max(0, a + bars // 2 - shift), made[k]) if opt else ()), **opt):
            at = [i + shift for i in f["at"]]
            if min(at) < a - near or max(at) > b + near:
                continue
            off = max(abs(p + m * (n - i - shift) - _on(q, n)) for (i, p, m), q in ((f["line"], high), (f["lower"], low)) for n, _ in q) / size
            # the strategy looks for one kind of triangle, so the kind has to be that of the lines that were matched
            way = tuple(_way(q[2], max(at) - min(at), f["reach"]) for q in (f["line"], f["lower"]))
            rank = (off > CHANNEL_OFF, way != drawn_way, bool(turn), (-k if not turn else off) if off <= CHANNEL_OFF else off)
            if best is None or rank < best[0]:
                px = [float(df["High" if i < 2 else "Low"].iloc[q]) for i, q in enumerate(at)]
                got = dict(k=k, lookback=back, drawn_at=str(_naive(df)[born + shift]), options={"slopes": way, **({"skip": True} if opt else {}), **({"size": turn} if turn else {})},
                           anchors=[{"bar": str(_naive(df)[q]), "price": v} for q, v in zip(at, px)])
                if off > CHANNEL_OFF or turn:
                    best = rank, off, got
                elif _figure_at(df, {**res, **got}, k, back) is not None:
                    rank = (*rank[:2], not _held(df, {**res, **got}, k, back, sell), rank[3])
                    best = (rank, off, got) if best is None or rank < best[0] else best
    if best and best[1] <= CHANNEL_OFF and "size" not in best[2]["options"]:
        res.update(best[2])
        return
    res["off"], res["on_turns"] = best and best[1], _on_turns(df, pos, reach)
    if best and best[1] <= CHANNEL_OFF:
        res.update(off_k=10, off_lookback=lookback, options=best[2]["options"])
    else:
        res["options"]["skip"] = True             # the usual one: passes over the turns in between, as people do
    n = slice(max(0, a), min(len(df), b + 1))
    res["why"] = "not_swings" if df["Low"].iloc[n].min() <= max(p for _, p in pos) and df["High"].iloc[n].max() >= min(p for _, p in pos) else "off_the_bars"


def _fit_box(df, pos, res):
    """calibrate's part for a position box: how far its stop and target are, and what price was doing where it starts."""
    (i, entry), (_, stop), (_, goal) = pos
    if (goal - entry) * (entry - stop) <= 0:
        res["why"] = "not_a_box"
        return
    if not df["Low"].iloc[max(0, i - 1):i + 2].min() <= entry <= df["High"].iloc[max(0, i - 1):i + 2].max():
        res["why"] = "off_the_bars"
        return
    down = goal < entry
    d, sign = (_flip(df) if down else df).iloc[max(0, i - 200):i + 1], -1.0 if down else 1.0
    usual = float(_usual(df)[i])
    hi, lo = d["High"].to_numpy(float), d["Low"].to_numpy(float)
    known = [q[-1:] for q in (_peaks(hi[:-1], 5), _peaks(-lo[:-1], 5))]
    over = (sign * entry - hi[known[0][0]]) / usual if len(known[0]) else -np.inf
    above = (sign * entry - lo[known[1][0]]) / usual if len(known[1]) else np.inf
    # at or past the last high = a breakout; within a bar and a half of the last low = a pullback bought; else the user says
    res["down"], res["entry"] = down, "break" if over >= -0.5 else "bounce" if -0.5 <= above <= 1.5 else None
    res["options"] = {"stop_x": round(abs(entry - stop) / usual, 2), "goal_x": round(abs(goal - entry) / usual, 2)}


def _fit_figure(df, pos, reach, cap, res):
    """calibrate's part for a figure of FIGURES: the largest k whose own figure rests on the drawn points."""
    a, b = pos[0][0], pos[-1][0]
    size = max(p for _, p in pos) - min(p for _, p in pos)
    res["down"] = down = pos[1][1] < pos[0][1]           # the bullish ones all start at a low
    idx, d = _naive(df), _flip(df) if down else df
    near, far = max(reach, (b - a) // 10), 0.1 * size
    lookback = int(1.5 * (b - a)) + near + 1
    first = max(0, a - lookback - cap)
    part = d.iloc[first:min(len(d), b + near + cap + 1)]
    ends = [(g * df[c].to_numpy(float), g) for g, c in ((1, "High"), (-1, "Low"))]
    top = min(max((_strength(x, q, cap) for x, g in ends for q in range(max(0, i - near), min(len(df), i + near + 1)) if abs(g * x[q] - p) <= far), default=0)
              for i, p in pos)                # no swing near a drawn point is clearer than this, so no larger k can match
    for k in range(min(top, lookback - 1), 2, -1):
        for born, f in _records(part, FIGURES[res["kind"]][0], k, lookback):
            at = [i + first for i in f["at"]]
            px = [df["High" if (i % 2 == 1) != down else "Low"].iloc[q] for i, q in enumerate(at)]
            if len(at) == len(pos) and all(abs(q - i) <= near and abs(v - p) <= far for q, v, (i, p) in zip(at, px, pos)):
                res.update(k=k, lookback=lookback, drawn_at=str(idx[born + first]), anchors=[{"bar": str(idx[q]), "price": float(v)} for q, v in zip(at, px)])
                return
    if res["kind"] in SHAPES and _fit_by_shape(df, pos, max(reach, SHAPE_NEAR, (b - a) // 16), cap, lookback, res):
        return
    away = []
    shape, long = FIGURES[res["kind"]][0], d.iloc[max(0, first - 400):min(len(d), b + near + cap + 1)]
    for k, turn, loose in [(k, turn, loose) for loose in ((False, True) if res["kind"] in SHAPES else (False,)) for k, turn in [(3, None), (5, None), (10, None), *((10, q) for q in TURNS)]]:
        if loose and any(not q[0] for q in away):
            break
        for _, f in _records(long, shape, k, lookback, turn, **({"loose": True} if loose else {})) if k < lookback else []:
            at = [q + max(0, first - 400) for q in f["at"]]
            if len(at) == len(pos) and at[0] <= b and at[-1] >= a:
                gap = max(abs(df["High" if (i % 2 == 1) != down else "Low"].iloc[q] - p) for i, (q, (_, p)) in enumerate(zip(at, pos))) / size
                if res["kind"] == "shoulders":     # the neck is what is traded: over all of the drawing, not only at its two turns
                    (i2, v, m), g = f["line"], -1 if down else 1
                    gap = max(gap, *(abs(g * (v + m * (n - i2 - max(0, first - 400))) - _on((pos[1], pos[3]), n)) / size for n in (a, b)))
                late = max(abs(q - i) for q, (i, _) in zip(at, pos))
                away.append((gap > CHANNEL_OFF, late if gap <= CHANNEL_OFF else gap, gap, turn or 0, k, loose))
    if away:
        _, _, res["off"], turn, res["off_k"], loose = min(away)
        res["options"] = {**({"size": turn} if turn else {}), **({"loose": True} if loose else {})}
    res["off_lookback"], res["on_turns"] = lookback, _on_turns(df, pos, reach)
    n = slice(max(0, a), min(len(df), b + 1))
    off = max(p for _, p in pos) < df["Low"].iloc[n].min() or min(p for _, p in pos) > df["High"].iloc[n].max()
    res["why"] = "off_the_bars" if off else "not_swings"


def _on_candles(df, pos, near):
    """Is each drawn point on the candles, at most `near` bars off?"""
    hi, lo = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    room = POKE * float(_usual(df)[min(len(df) - 1, pos[-1][0])])
    by = [slice(max(0, i - near), i + near + 1) for i, _ in pos]
    return all(len(lo[q]) and lo[q].min() - room <= p <= hi[q].max() + room for q, (_, p) in zip(by, pos))


def _same_shape(drawn, turns):
    """Do the drawn corners stand to each other in height as the figure's turns do?"""
    mine, its = ((np.asarray(v, float) - min(v)) / max(max(v) - min(v), 1e-12) for v in (drawn, turns))
    if max(drawn) - min(drawn) < SHAPE_LEAST * (max(turns) - min(turns)) or np.abs(its - mine).max() > SHAPE_OFF:
        return False
    # not: the lower bottom drawn on one side, the market's on the other
    return not any((mine[a] - mine[b]) * (its[a] - its[b]) < 0 and abs(mine[a] - mine[b]) > SHAPE_LEVEL for a in range(len(turns)) for b in range(a + 2, len(turns), 2))


def _fit_by_shape(df, pos, near, cap, lookback, res):
    """A double, head and shoulders or flag drawn along the bodies, as people do, not from wick to wick: the rule's own figure is that one
    when each drawn point is on the candles, has a turn of it within `near` bars, and the drawn turns stand to each other in height as those do.
    → True and `res` filled in (`moved`), or False."""
    down, idx = res["down"], _naive(df)
    d, part, prices = _flip(df) if down else df, slice(max(0, pos[0][0] - lookback - cap - 400), pos[-1][0] + near + cap + 1), [p for _, p in pos]
    if not _on_candles(df, pos, near):
        return False
    hi, lo = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    rows = d.iloc[part]
    made = {k: (_swings(rows, k), None) for k in range(3, min(cap, lookback - 1) + 1)}
    fits = []
    for opt, ks in (({}, True), ({}, False), ({"loose": True}, True), ({"loose": True}, False)):
        for k, turn in [(k, None) for k in sorted(made, reverse=True)] if ks else [(10, q) for q in TURNS]:
            if k >= lookback:
                continue
            for born, f in _records(rows, FIGURES[res["kind"]][0], k, lookback, turn, made=None if turn else made[k], **opt):
                at = [q + part.start for q in f["at"]]
                if any(abs(q - i) > near for q, (i, _) in zip(at, pos)):
                    continue
                px = [float((hi if (i % 2 == 1) != down else lo)[q]) for i, q in enumerate(at)]
                if not _same_shape(prices, px):
                    continue
                fits.append((bool(opt), born + part.start, len(fits), {"k": k, "lookback": lookback, "drawn_at": str(idx[born + part.start]), "moved": True,
                             "options": {**({"size": turn} if turn else {}), **opt}, "anchors": [{"bar": str(idx[q]), "price": v} for q, v in zip(at, px)]}))
    for *_, got in sorted(fits, key=lambda q: q[:3]):      # the one that knows it first: a later one is there after the breakout the user drew it for
        if _figure_at(df, {**res, **got}, got["k"], lookback) is not None:
            res.update(got)
            return True
    return False


# ── no two swings redraw it: the closest rule there is, or a question ─────────
def _closest(edges, a, e, k=None):
    """`_gap`'s first number, with how far that line is over (+) or under (-) the drawn one at its left and right end."""
    ids = edges[0][0]["id"].to_numpy()
    since, last, off, ends = (*((a, len(ids) - 1) if k is None else (e, min(e + k, len(ids) - 1))), np.inf, None)
    for i in set(ids[since:last + 1]) - {0}:
        q = since + int(np.flatnonzero(ids[since:last + 1] == i)[0])
        gaps = [[ln["line"].iat[q] + ln["slope"].iat[q] * (n - q) - v for n, v in ((a, drawn[0]), (e, drawn[-1]))] for ln, drawn in edges]
        worst = max(gaps, key=lambda g: max(map(abs, g)))
        if max(map(abs, worst)) < off:
            off, ends = max(map(abs, worst)), tuple(map(float, worst))
    return float(off), ends


def _line_now(ln, price, near):
    """The price a level's rule goes by on the last bar (None = no line), and whether that is the drawn level."""
    v = float(ln["line"].iloc[-1]) if ln["id"].iloc[-1] else None
    return v, v is not None and abs(v - price) <= near


def _lately(df, price, near, c, utc_offset=0):
    """A level whose rule has no line on the last bar: → (the sentence for the last line it had or None, whether that one was theirs).
    (None, False) = it never had one."""
    ln = rule_lines(df, c)[c["SIDE"] == "high"]
    had = np.flatnonzero(ln["id"].to_numpy() > 0)
    if not len(had):
        return None, False
    bar = int(had[-1])
    if abs(float(ln["line"].iloc[bar]) - price) <= near:
        return None, True
    say = _another_now(df, [(bar - 1, price), (bar, price)], "level", c, utc_offset, bar=bar)[0]
    return say, say is None


def _elsewhere(now, drawn, side):
    """A level's rule goes by the newest line, and that is not the drawn one: the sentence for the reply, after the result."""
    px = _px
    own = [px(v) for v in sorted({min(drawn), max(drawn)})]
    zh_, en_ = ("水平壓力", "horizontal resistance") if side == "high" else ("水平支撐", "horizontal support")
    zh, en = f"你畫在 {' 到 '.join(own)}，", f"You drew it at {' to '.join(own)}, but the rule"
    if now is None:
        return zh + f"但規則現在找不到{zh_}。", en + f" finds no {en_} right now."
    return (zh + f"規則現在用的{zh_}卻在 {px(now)}。規則只看最近形成的那條，不會固定用你畫的價位。",
            en + f"'s {en_} is now at {px(now)}. The rule only follows the newest one and won't stay at your price.")


def _none_now(kind):
    """The rule had no line like theirs to trade, and has none on the last bar: as `_another_now` gives."""
    word = ("通道", "channel") if kind == "channel" else ("線", "line")
    return ((f"規則在最近的走勢裡找不到你畫的這種{word[0]}。", f"The rule finds no {word[1]} like yours in the latest price action."),
            (f"規則現在找不到這種{word[0]}", f"the rule finds no such {word[1]} now"))


def _another_now(df, pos, kind, c, utc_offset=0, bar=None, entry=False):
    """A sloped line or a channel whose rule goes by another one on the last bar, though it drew theirs when they did: the sentence for
    the reply, after the result, and the words for the chart's heading, else (None, None), also when it has none there. pos: the drawn
    points as `_positions` gives them; c: the constants. bar: look there instead; entry: it is the one of the latest entry."""
    now, today = bar is None, _naive(df)[-1]
    df = df if now else df.iloc[:bar + 1]
    last, first = len(df) - 1, max(0, len(df) - 2 * c["LOOKBACK"] - 4 * c["SWING_K"] - 200)      # more than any line of the last bar rests on
    drawn = _edges(pos) if kind == "channel" else [pos[:2] if pos[0][0] < pos[1][0] else [pos[0], (pos[0][0] + 1, pos[1][1])]]
    own = rule_lines(df.iloc[first:], c)
    side = c["SIDE"] == "high"
    own = own if kind == "channel" else [own[side]]
    main = own[side if kind == "channel" else 0].iloc[-1]
    was = [float(_on(q, last)) for q in drawn]
    near = CHANNEL_OFF * abs(_channel_width(*drawn)) if kind == "channel" else LIKE * _height(df, pos)
    apart = [float(ln["line"].iloc[-1]) - v for ln, v in zip(own, was)]
    if main["id"] and max(map(abs, apart)) <= max(near, float(_usual(df)[-1])):
        return None, None
    word = ("通道", "channel") if kind == "channel" else ("線", "line")
    end = max(i for i, _ in pos)
    live = last - end <= max(10, (end - min(i for i, _ in pos)) / 4)      # theirs still means something today
    if not main["id"]:
        return None, None
    idx = _naive(df)
    at = [idx[first + int(main[q])] + (pd.Timedelta(hours=utc_offset or 0) if idx[-1] - idx[-2] < pd.Timedelta(days=1) else pd.Timedelta(0)) for q in ("a1", "a2")]
    clock, year = any(t.hour or t.minute for t in at), at[0].year != today.year
    day = list(dict.fromkeys(f"{t.year}/" * year + f"{t.month}/{t.day}" + f" {t:%H:%M}" * clock for t in at))
    n = max(range(len(apart)), key=lambda q: abs(apart[q]))
    far, up = _pct(100 * abs(apart[n]) / max(abs(was[n]), 1e-12)), apart[n] > 0
    edge = (("下緣", "上緣")[n], ("its bottom ", "its top ")[n]) if kind == "channel" else ("", "")
    other = "個通道" if kind == "channel" else "條線"
    of = ("高點", "highs" if len(day) > 1 else "high") if side else ("低點", "lows" if len(day) > 1 else "low")
    clear = c.get("OFFSET") or 0       # drawn clear of the swings: so is this one, by as much
    when = ("現在", "The rule now uses") if now else ("上次進場", "The rule's last entry used") if entry else ("上次", "The rule last used")
    zh = f"規則{when[0]}用的是另一{other}：從 {' 和 '.join(day)} 的{of[0]}{'上面一點' if clear > 0 else '下面一點' if clear else ''}畫的"
    en = f"{when[1]} another {word[1]}, drawn {'just above' if clear > 0 else 'just below' if clear else 'from'} the {of[1]} of {' and '.join(day)}"
    if live and now and min(was) > 0:
        zh, en = zh + f"，{edge[0]}比你畫的{'高' if up else '低'} {far}%", en + f", {edge[1]}{far}% {'above' if up else 'below'} yours"
    return ((f"{zh}。規則只看最近的高低點，不會固定用你畫的那{other[0]}。", f"{en}. {'It' if now else 'The rule'} follows the latest highs and lows, not the {word[1]} you drew."),
            (f"規則{when[0]}用另一{other}", f"t{when[1][1:]} another {word[1]}"))


def _missed_break(df, drawing, found, said):
    """The breakout they drew has happened, price stayed beyond the line, and the rule had no entry on it: (zh, en) for the reply, else None.
    Only for a rule that enters on a break; said: the words it is tested with."""
    kind, use, words = drawing["kind"], found.get("use"), set((said or "").split())
    if kind not in _THIS or not use or found["like"] != "same" and (kind == "triangle" or found["like"] != "similar"):      # else what the reply opens with has the reason
        return None
    c, last, close = {**RULE, **use}, len(df) - 1, df["Close"].to_numpy(float)
    sell = bool(use["DOWN"]) if kind == "triangle" else "short" in words and "long" not in words
    if kind != "triangle" and _entry(use, words, found["rising"] is False) != "break":
        return None
    pos, sign = _positions(_naive(df), drawing["points"]), -1 if sell else 1
    if kind in ("level", "zone"):                 # where on the time axis it was clicked means nothing
        price = (min if sell else max)(p for _, p in pos)
        line, a, end = [(0, price), (1, price)], max(0, last - 200), last
    else:
        line = _edges(pos)[0 if sell else 1] if kind != "trend" else pos[:2]
        line = line if line[0][0] < line[1][0] else [line[0], (line[0][0] + 1, line[1][1])]
        a, b = min(i for i, _ in pos), max(i for i, _ in pos)
        turns = [int(_naive(df).searchsorted(pd.Timestamp(q["bar"]))) for q in found["anchors"]] if found["k"] else []
        end, a = min(last, 2 * b - a) if kind == "triangle" else last, max(turns) if turns else (a + b) // 2
    n = np.arange(max(0, a), end + 1)
    past = sign * (close[n] - _on(line, n))
    crossed = n[1:][(past[1:] > 0) & (past[:-1] <= 0)]
    usual = _usual(df)
    held = [i for i in crossed if sign * (close[min(i + 5, last)] - _on(line, min(i + 5, last))) >= usual[i]]
    if kind != "triangle":                        # crossed again and again: the last time, and price has not come back
        held = [i for i in held if i == crossed[-1] and past[-1] > 0]
    if not held:
        return None
    i = held[0]
    if kind == "triangle":
        own = figure(df, kind, c["SWING_K"], c["LOOKBACK"], sell, **c["OPTIONS"])
        ev = figure_events(df, own, kind, sell)
    else:
        own = rule_lines(df, c)[0 if sell else 1]
        ev = line_events(df, own, "low" if sell else "high") == sign
    if ev.to_numpy()[n[0] + 1 if kind not in ("level", "zone") else max(0, i - 3):i + 21].any():
        return None
    if np.nanmin(np.append(np.abs(own["line"].to_numpy()[i - 1:i + 1] - _on(line, np.array([i - 1, i]))), np.inf)) <= max(1.5 * usual[i], float(np.ptp([p for _, p in pos])) if kind == "zone" else 0.0):
        return None                               # it had their line then, and took it as broken before
    return _missed_said(kind, sell)


def _missed_said(kind, sell):
    zh, en = _THIS[kind]
    return f"圖上那次{'跌破' if sell else '突破'}沒有進場，因為規則當下認不出{zh}。", f"There was no entry on that {'breakdown' if sell else 'breakout'} because the rule didn't recognize {en} at the time."


_THIS = {"triangle": ("這個三角形", "this triangle"), "trend": ("這條線", "this line"), "channel": ("這個通道", "this channel"), "level": ("這條水平線", "this horizontal line"), "zone": ("這個框", "this box")}


def _is_level(c):
    """Do these constants make a horizontal line at the newest highs (lows)?"""
    return c.get("KIND") == "level" or c.get("KIND") == "slope" and not c.get("PITCH")


def _join(a, b):
    """Two (zh, en) sentences as one."""
    return a[0] + b[0], f"{a[1]} {b[1]}"


def _offset_line(c):
    """The line was drawn clear of the swings and the rule keeps that distance. Where it goes by another line, `_another_now` says so instead."""
    up, tilt, (zh, en) = c["OFFSET"] > 0, bool(c.get("PITCH")), ("高", "high") if c["SIDE"] == "high" else ("低", "low")
    return (f"你的線畫在{zh}點{'上' if up else '下'}面一點，規則照這個距離{'和斜度' * tilt}畫。出現新的{zh}點，線就跟著移。",
            f"Your line sits just {'above' if up else 'below'} the {en}s, and the rule keeps that gap{' and slope' * tilt}. Each new {en} moves the line.")


def _side_said(said):
    """The side whose lines give the way in the user asked for (long: a break of the highs, a bounce off the lows), None = left open."""
    words = set((said or "").split())
    if ("support" in words) != ("resistance" in words):
        return "low" if "support" in words else "high"
    over = bool(words & {"break", "retest"})
    if over == ("bounce" in words) or {"long", "short"} <= words:
        return None
    return "high" if over == ("short" not in words) else "low"


def _far_line(ends, level, bars=None):
    """Where the rule's closest line runs away from the drawn one, in percent of the price: the sentence for the reply, after the result.
    bars : a level or rectangle is looked for in so many of the last bars, whenever it was drawn."""
    if ends[0] is None:
        return "你畫的那一段，規則畫不出線來。", "The rule has no line where you drew yours."
    if level:
        v = max(ends, key=abs)
        if bars:
            return (f"最近 {bars:,} 根 K 棒裡，規則最接近的水平線也比你畫的{'高' if v > 0 else '低'} {_pct(abs(v))}%。",
                    f"In the last {bars:,} bars, the rule's closest horizontal line was still {_pct(abs(v))}% {'above' if v > 0 else 'below'} yours.")
        return (f"你畫線那陣子，規則最接近的水平線比你畫的{'高' if v > 0 else '低'} {_pct(abs(v))}%。",
                f"Around the time you drew it, the rule's closest horizontal line was {_pct(abs(v))}% {'above' if v > 0 else 'below'} yours.")
    zh = [f"{at}端{'高' if v > 0 else '低'} {_pct(abs(v))}%" for at, v in zip("左右", ends)]
    en = [f"{_pct(abs(v))}% too {'high' if v > 0 else 'low'} at the {at} end" for at, v in zip(("left", "right"), ends)]
    return f"規則畫得最接近的線跟你畫的差很多：{zh[0]}，{zh[1]}。", f"The rule's closest line is far from yours: {en[0]}, {en[1]}."


def _gap(edges, a, e, near, k=None):
    """How far a rule's lines are from the drawn ones. edges: [(lines, drawn price at each bar of a..e)].
    → (off, kept): the closest line it had from the first drawn bar on (k: that stood at the
    drawn end or up to k bars later, when the last swing before it is known), carried straight over the drawn bars: its
    distance at the worse end; and on how many of those bars the line of the day was within `near` of the drawn one."""
    off = _closest(edges, a, e, k)[0]
    d = np.max([np.abs(ln["line"].to_numpy()[a:e + 1] - drawn) for ln, drawn in edges], axis=0)
    return float(off), int(np.sum(d <= near))          # no line that day = NaN = not near


def _like(df, drawing, res, back=200, said=None):
    """calibrate's part for a line, a level or a channel that no two swings redraw, and for a nearly level line: `use` = the
    settings whose lines come closest to the drawn one, picked by distance alone, never by a backtest. A level's rule goes by
    the newest line there is: settings that stand on the drawn one now come first, on the other side of price too."""
    pos, level = _positions(_naive(df), drawing["points"]), res["kind"] in ("level", "zone")
    side, channel, height = res["side"], res["kind"] == "channel", _height(df, pos)
    want = None if channel else _side_said(said)
    if want and want != side and not level:          # the user's word for it goes over the side it was read on
        side = res["side"] = want
        res.update(k=None, anchors=[], drawn_at=None, moved=False, why=res["why"] or "not_swings")
    e = min(max(i for i, _ in pos), len(df) - 1)
    a = max(0, min(min(i for i, _ in pos), e))
    if level:                                  # where a level was clicked means nothing; the latest bars that turned there count
        side, e = want or side, len(df) - 1
        a = max(0, e - back)
        pos = [(a, res["price"]), (e, res["price"])]
    if e - a < 2:
        a = max(0, e - 2)
    first = max(0, a - (1000 if level else 400))
    part = df.iloc[first:e + 61]
    hi, lo = (part[c].to_numpy(float) for c in ("High", "Low"))
    a, e, n = a - first, e - first, np.arange(a - first, e - first + 1)
    lines = [[(i - first, v) for i, v in q] for q in (_edges(pos) if channel else [pos[:2]])]
    lines = [q if q[0][0] < q[1][0] else [q[0], (q[0][0] + 1, q[1][1])] for q in lines]
    drawn = [_on(q, n) + 0.0 * n for q in lines]
    usual = max(float(np.median((hi - lo)[a:e + 1])), 1e-12)
    pitch = float(f"{np.mean([(q[1][1] - q[0][1]) / (q[1][0] - q[0][0]) for q in lines]) / usual:.4g}")
    near, moves, tries, bar = LIKE * height, abs(drawn[0][-1] - drawn[0][0]) / height, [], res.get("tol_bars", LEVEL_BARS)
    if channel:
        width = float(f"{_channel_width(*lines) / usual:.4g}")
        near = CHANNEL_OFF * width * usual
    elif level:
        near = max(near, bar * usual)
    flat = not channel and moves <= FLAT
    pitches = [0.0] if flat or res["k"] else [pitch, 0.0] if moves <= TILTED and not channel else [pitch]
    if res["k"]:                               # its own rule, to beat
        own = swing_lines(part, side, res["k"], res["lookback"], rising=res["rising"], poke=res["poke"])
        own_off = _gap([(own, drawn[0])], a, e, near, res["k"])[0]
    ps = [p["price"] for p in drawing["points"]]
    on = max(LIKE * height, (max(ps) - min(ps)) / 2, LEVEL_BARS * usual)      # standing on a rectangle = inside it
    now = lambda ln: (_line_now(ln, res["price"], on),) if level else ()
    # a level that only the other side ever turned at (an old support, price now under it) is a level of that side
    for s in ("low", "high") if channel else (side, {"high": "low", "low": "high"}[side]) if flat and not want else (side,):
        if s != side and not channel and any(q[1] <= near and (not level or q[5][1]) for q in tries):
            break
        x, sign, own = hi if s == "high" else lo, _side(s), drawn[-1 if s == "high" else 0]
        seen = np.arange(len(x)) if level else n      # an old swing is still the newest one of its size
        ks = {5, 10} | {_strength(sign * x, int(q), 60) for q in seen[np.abs(x[seen] - (res["price"] if level else own)) <= near]}
        for k in sorted(q for q in ks if q >= 5):
            if channel:
                use = {"KIND": "channel", "SIDE": s, "PITCH": pitch, "WIDTH": width}
                tries.append((1, *_gap(list(zip(channel_lines(part, s, k, 200, pitch=pitch, width=width), drawn)), a, e, near), k, use))
                continue
            if level:                          # turned there twice; else once, the newest high (low) itself
                ln = swing_lines(part, s, k, 200, "level", tol_bars=bar)
                tries.append((0, *_gap([(ln, own)], a, e, near), k, {"KIND": "level", "SIDE": s, "TOL_BARS": bar}, *now(ln)))
            for m in pitches:
                ln = swing_lines(part, s, k, 200, "slope", pitch=m)
                tries.append((1, *_gap([(ln, own)], a, e, near, None if level else k), k, {"KIND": "slope", "SIDE": s, "PITCH": m}, *now(ln)))
    best = min(tries, key=lambda q: q[1])
    fits = [q for q in tries if q[1] <= near and (level or q[4].get("PITCH") == best[4].get("PITCH"))]
    if res["k"] and not (fits and (flat or best[1] < own_off)):
        return
    if not fits and level and back < 1000 < len(df):
        return _like(df, drawing, res, 1000, said)
    if not fits:                               # drawn clear of every swing: as far from the newest one as they drew it
        for s in ("low", "high") if channel else (side,):
            for k in (10, 5):
                ln = (channel_lines(part, s, k, 200, pitch=0.0, width=width)[s == "high"] if channel else swing_lines(part, s, k, 200, "slope"))
                own, q = drawn[-1 if s == "high" else 0], int(np.argmax(ln["id"].to_numpy()[e:] > 0)) + e
                if not ln["id"].iat[q]:
                    continue
                since = int(np.flatnonzero(ln["id"].to_numpy() == ln["id"].iat[q])[0])
                per, m, at = float(_usual(part)[since]), (own[-1] - own[0]) / (e - a), int(ln["a2"].iat[q])
                move = {"PITCH": 0.0 if flat else float(f"{m / per:.4g}"), "OFFSET": float(f"{((own[0] + own[-1]) / 2 if flat else own[-1] + m * (at - e)) / per - ln['line'].iat[q] / per:.4g}")}
                if channel:
                    move["WIDTH"] = float(f"{_channel_width(*lines) / per:.4g}")
                    edges = list(zip(channel_lines(part, s, k, 200, pitch=move["PITCH"], width=move["WIDTH"], offset=move["OFFSET"]), drawn))
                else:
                    edges = [(swing_lines(part, s, k, 200, "slope", pitch=move["PITCH"], offset=move["OFFSET"]), own)]
                tries.append((2, *_gap(edges, a, e, near, k), k, {"KIND": "channel" if channel else "slope", "SIDE": s, **move}, *now(edges[0][0])))
        fits = sorted((q for q in tries if q[0] == 2 and q[1] <= near and abs(q[4]["OFFSET"]) <= OFFSET_MOST), key=lambda q: abs(q[4]["OFFSET"]))[:1]
    if fits:                                   # the one that stays the user's line for longest
        best = min(fits, key=lambda q: (level and not q[5][1], level and q[4]["SIDE"] != side, q[0], -q[2], abs(q[3] - 10)))
    _, off, _, k, use, *stands = best
    res.update(like="similar" if fits and abs(use.get("OFFSET", 0.0)) <= OFFSET_BARS else "far", side=use["SIDE"], use={**use, "SWING_K": k, "LOOKBACK": 200})
    if level:
        res["near"] = on
        lately, own = _lately(part, res["price"], on, {**RULE, **res["use"]}, drawing.get("utc_offset")) if stands[0][0] is None else (None, False)
        if not stands[0][1] and not own:       # own: theirs was the last one, and none has formed since
            res.update(like="far", now=stands[0][0], drawn=ps, **({"lately": lately} if lately else {}))
    if not fits:
        both = rule_lines(part, res["use"])
        ends = _closest(list(zip(both, drawn)) if channel else [(both[use["SIDE"] == "high"], drawn[0])], a, e, k if use["KIND"] == "slope" and not level else None)[1]
        mid = max(abs(float(np.mean(drawn))), 1e-12)
        res["gap_ends"] = ends and [100 * v / mid for v in ends]
        if level:
            res["gap_bars"] = min(back, e - a + 1)
    if np.isfinite(off):
        res.update(gap_pct=round(100 * off / max(abs(float(np.mean(drawn))), 1e-12), 2), gap_height_pct=round(100 * off / height))


def _like_fib(df, drawing, res):
    """calibrate's part for a Fibonacci whose ends are not on two swings: the confirmed move whose two prices are closest
    to the drawn ones. An end run on to the right says nothing about time, so moves are compared by price. The level that
    is traded should be the drawn one: when it is not, the ratio is worked out anew on that move."""
    (a, pa), (b, pb) = _positions(_naive(df), drawing["points"])
    down, ratio = res["down"], (drawing.get("options") or {}).get("ratio", 0.618)
    e = min(b, len(df) - 1)
    first, span = max(0, a - 400), max(e - a, 20)
    part = df.iloc[first:e + 61]
    d, sign = (_flip(part), -1.0) if down else (part, 1.0)
    a, e, start, end = a - first, e - first, sign * pa, sign * pb
    size, level = end - start, end - ratio * (end - start)
    found, stays, tries = [], {}, []
    for k, turn in [(q, None) for q in (3, 5, 10, 15, 20, 30)] + [(10, q) for q in TURNS]:
        for leg in ("last", "whole"):
            for born, f in _records(d, _fib, k, 200, turn, leg=leg):
                if f["at"][1] >= a - span // 10 and f["at"][0] <= e:
                    found.append((max(abs(f["stop"] - start), abs(f["goal"] - end)) / size, k, turn, leg, f))
    if min((q[0] for q in found if not q[2]), default=9) <= CHANNEL_OFF:      # swings of k do: the same rule as for every other one
        found = [q for q in found if not q[2]]
    for off, k, turn, leg, f in found:
        if off > min(q[0] for q in found) + 1e-9:         # the same move by several k: the one that keeps it for longest
            continue
        move = f["goal"] - f["stop"]
        own = ratio if abs(f["goal"] - ratio * move - level) <= 0.1 * size else round(float((f["goal"] - level) / move), 2)
        own = own if 0.236 <= own <= 0.786 else ratio     # TradingView's own levels run from 0.236 to 0.786
        lookback = max(int(1.5 * (f["at"][1] - f["at"][0])), int(1.5 * span), k + 1)
        opt = {"ratio": own, "leg": leg, **({"size": turn} if turn else {})}
        if (k, turn, leg, own) not in stays:
            stays[k, turn, leg, own] = figure(part, "fib", k, lookback, down, **opt)[["stop", "goal"]].to_numpy()[a:e + k + 1]
        held = int(np.sum(np.all(np.abs(sign * stays[k, turn, leg, own] - [f["stop"], f["goal"]]) <= 1e-9 * abs(level), axis=1)))
        if held:                         # else, with this lookback, the rule never drew it
            off = max(off, abs(f["goal"] - own * move - level) / size)
            tries.append((-held, abs(k - 10), leg != "last", off, k, lookback, opt, f))
    lookback = max(20, int(1.5 * (e - a)))
    if not tries:
        res.update(like="far", use={"KIND": "fib", "DOWN": down, "SWING_K": 10, "LOOKBACK": lookback, "OPTIONS": {"ratio": ratio, "leg": "last"}})
        return
    _, _, _, off, k, lookback, opt, f = min(tries, key=lambda q: q[:4])
    res.update(like="similar" if off <= CHANNEL_OFF else "far", drawn_ratio=ratio, drawn_move=[float(pa), float(pb)], move=[float(sign * f["stop"]), float(sign * f["goal"])],
               use={"KIND": "fib", "DOWN": down, "SWING_K": k, "LOOKBACK": lookback, "OPTIONS": opt})


def calibrate(df, drawing, reach=2, cap=60, said=None):
    """Check a parsed drawing against the bars; for a trend line, find the settings that redraw it.

    df : bars of the drawing's own symbol AND interval, not adjusted for dividends (a TradingView chart is not).
    → dict: side, anchors (bar, price, how far off that bar's wick, swing strength), and `k` / `lookback` /
      `rising` / `poke` with `drawn_at` = the first bar the rule had this same line. `moved` = the ends of the drawing were not on
      usable swings, so the anchors are the two swings the line runs along; `ends_off_pct` = how far the ends as
      drawn were from the bars. `interval_differs` = df's bars are not the drawing's interval. `k` is None when no setting redraws it;
      `why` names the check that failed: "off_the_bars" (nowhere near price: wrong data), "anchor_outside_data",
      "no_rule" (a figure or marks: references/drawn-lines.md › Any other drawing; marks come with `facts`, `rule` and `ask` = the user has to say first), "crossed" (price closed, or a swing went, beyond the line), "not_swings" (it touches no two clear swings); `side` and `rising` are
      then those of the line as drawn. A level or zone has no anchors to match: it gets `tol` and touch counts.
      A channel: `side` = the edge that was matched, `width_off_pct` = how far the rule's edges are from the drawn ones.
      `use` = the constants for examples/drawn_line/strategy.py, None when the data has to be fixed first. `k` is the
      largest swing that redraws the line, often too rare to test; `use` takes 10 when 10 redraws it too (SHAPES: the smallest from 3 up that does).
      `use_from` = the first bar the line stood with them.
      `like`: "same" = the rule redraws this very drawing. Else `use` is the rule that comes closest to it, "similar" when it is
      within LIKE (a shape: CHANNEL_OFF of its size), "far" when it is not; `gap_pct` = how far, in percent of the price.
      "far" too: a line more than OFFSET_BARS clear of the swings, and a level the rule does not go by now (`now` = the price it
      goes by instead, None = none, `lately` the sentence for the last one it had; only there when it is another one). said: as for `tell`, a level's side goes by it.
      A line that is level to the eye goes by the newest high (low) alone, drawn level.
      The bar that is still open is left out (`_as_tested`): the backtest has none.
      `another` = (zh, en), a sloped line or a channel the rule did draw and has left since: which one it goes by on the last bar.
    """
    df, drawing = _as_tested(df, drawing)
    res = _rule_for(df, drawing, reach, cap, said)
    if res["kind"] in ("trend", "channel") and res["use"] and (res["like"] in ("same", "similar") or res["use"].get("OFFSET")):
        res["another"] = _another_now(df, _positions(_naive(df), drawing["points"]), res["kind"], {**RULE, **res["use"]}, drawing.get("utc_offset"))[0]
    return res


def _rule_for(df, drawing, reach, cap, said):
    """`calibrate`, all but what the rule does on the last bar."""
    if drawing["kind"] not in ("trend", "level", "zone", "channel", "box", "mark", "figure", *FIGURES):
        raise ValueError(f"no rule to fit a drawing of kind {drawing['kind']!r}: see references/drawn-lines.md › Any other drawing")
    words = set((said or "").split())
    if drawing["kind"] == "box" and len(words & {"long", "short"}) == 1:
        entry, stop, goal = drawing["points"]
        if (goal["price"] > entry["price"]) != ("long" in words):     # the other way than drawn, because they say so: the same two distances
            drawing = dict(drawing, points=[entry, *(dict(p, price=2 * entry["price"] - p["price"]) for p in (stop, goal))])
    res = _calibrate(df, drawing, reach, cap, "short" in words and "long" not in words)
    res["use"] = res["use_from"] = res["like"] = res["gap_pct"] = None
    if res["kind"] in ("level", "zone", "trend", "channel"):
        if res["why"] in ("crossed", "not_swings") or (res["side"] and not res["why"] and (not res["k"] or res["kind"] == "trend")):
            _like(df, drawing, res, said=said)
            if res["use"]:
                return res
    elif res["kind"] == "fib" and res["why"] == "not_swings":
        _like_fib(df, drawing, res)
        return res
    use = {"KIND": res["kind"], "SIDE": res["side"], "RISING": res["rising"], "POKE": res["poke"], "SWING_K": 10}
    res["like"] = "same" if res["k"] else None
    if res["kind"] == "box":
        if "options" in res:             # entry None: neither a breakout nor a pullback, so KIND is the user's answer
            way = next((q for q in ("break", "bounce") if q in words), res["entry"])
            res["use"] = {"KIND": way and "box_" + way, "DOWN": res["down"], "SWING_K": 10, "LOOKBACK": 200, "OPTIONS": res["options"]}
    elif res["kind"] in FIGURES:
        if res["k"] or res["why"] == "not_swings":
            at = sorted(i for i, _ in _positions(_naive(df), drawing["points"]))
            k = res["k"]
            if res["kind"] in SHAPES:        # rare: the smallest swings that still draw the user's own, for enough trades
                k = next((q for q in range(3, k) if redraws(df, res, q, res["lookback"])), k) if k else 5
            down = res["down"] or res["kind"] == "triangle" and "short" in words and "long" not in words
            if res["kind"] not in SHAPES and (not k or k > 10 and redraws(df, res, 10, res["lookback"])
                                              and (res["kind"] != "triangle" or _held(df, res, 10, res["lookback"], down) or not _held(df, res, k, res["lookback"], down))):
                k = 10
            res["use"] = {"KIND": res["kind"], "DOWN": down, "SWING_K": k,
                          "LOOKBACK": res["lookback"] or max(20, int(1.5 * (min(at[-1], len(df) - 1) - at[0]))), "OPTIONS": drawing.get("options") or res.get("options") or {}}
            if res["k"]:
                res["use_from"] = str(_naive(df)[_figure_at(df, res, k, res["lookback"])])
            else:
                off = res.get("off")
                res["like"] = "similar" if off is not None and off <= CHANNEL_OFF else "far"
                if res["like"] == "similar":
                    res["use"].update(SWING_K=res["off_k"], LOOKBACK=res["off_lookback"], OPTIONS=res.get("options") or {})
                else:
                    res["use"]["OPTIONS"] = {q: v for q, v in res["use"]["OPTIONS"].items() if q not in ("size", "loose")}
    elif res["k"]:
        idx = _naive(df)
        i1, i2 = (int(idx.searchsorted(pd.Timestamp(a["bar"]))) for a in res["anchors"])
        ten = {**res, "k": 10, "drawn_at": i2 + 10}
        k = 10 if res["k"] > 10 and redraws(df, res, 10, res["lookback"]) else res["k"]
        if k != res["k"] and res["kind"] == "channel" and _channel_off(df, _positions(idx, drawing["points"]), res["side"], ten) > CHANNEL_OFF:
            k = res["k"]                 # the width is set the day the line is known: a smaller swing can give another channel
        res["use"], res["use_from"] = {**use, "SWING_K": k, "LOOKBACK": res["lookback"]}, str(idx[i2 + k])
    return res


def _calibrate(df, drawing, reach, cap, sell=False):
    idx = _naive(df)
    hi, lo = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    res = {"kind": drawing["kind"], "side": None, "anchors": [], "k": None, "lookback": None, "drawn_at": None, "rising": None, "poke": 0.0,
           "moved": False, "ends_off_pct": None, "interval_differs": False, "why": None}
    if len(df) < 3:
        res["why"] = "anchor_outside_data"
        return res
    try:
        want = pd.Timedelta(drawing.get("interval") or "")
        res["interval_differs"] = bool(abs(pd.Series(idx).diff().median() / want - 1) > 0.05)
    except (ValueError, ZeroDivisionError):
        pass                             # no interval in the clip, or months: nothing to compare with
    if drawing["kind"] in ("level", "zone"):       # prices only: where on the time axis it was clicked means nothing
        ps = [p["price"] for p in drawing["points"]]
        price = sum(ps) / len(ps)
        base = max(abs(price), 1e-12)
        usual = max(float(_usual(df)[-1]), 1e-12)
        wide = max(LEVEL_BARS, (max(ps) - min(ps)) / 2 / usual)
        res["price"], res["tol"], res["tol_bars"] = price, wide * usual / base, float(f"{wide:.4g}")
        res["touch_highs"] = int(np.sum(np.abs(hi[_peaks(hi, 10)] - price) <= res["tol"] * base))
        res["touch_lows"] = int(np.sum(np.abs(lo[_peaks(-lo, 10)] - price) <= res["tol"] * base))
        res["side"] = "high" if df["Close"].iloc[-1] < price else "low"
        seen = slice(max(0, min(i for i, _ in _positions(idx, drawing["points"])) - 200), None)
        top, bottom = (hi[seen], lo[seen]) if len(hi[seen]) else (hi, lo)
        top, bottom = top.max(), bottom.min()
        # no chart of these bars would have it on screen. 200 bars of 5 minutes span 2%, of a day 60%
        if min(ps) > top + min(max(top - bottom, top / 10), top / 2) or max(ps) < bottom - min(max(top - bottom, bottom / 10), top / 4):
            res["why"] = "off_the_bars"
        return res
    if drawing["kind"] == "mark":
        at = [i for i, _ in _positions(idx, drawing["points"]) if 0 <= i < len(df)]
        res["why"] = "no_rule" if at else "anchor_outside_data"
        res.update(_facts(df.set_axis(idx), at, drawing.get("utc_offset")) if at else {"facts": [], "rule": None, "ask": True})
        return res
    if drawing["kind"] == "figure":
        res["why"] = "no_rule"           # a shape says nothing by itself: what it means comes from the user
        return res
    pos = _positions(idx, drawing["points"])
    if drawing["kind"] == "box":         # its right side is usually ahead of the last bar: only the entry has to be on the bars
        pos = [(min(i, len(df) - 1), v) for i, v in pos]
    late = max(pd.Timestamp(p["time"]) for p in drawing["points"]) > idx[-1] + (idx[-1] - idx[-2])
    if late or min(i for i, _ in pos) < 0 or min(i for i, _ in pos) >= len(df):
        res["why"] = "anchor_outside_data"
        return res
    if drawing["kind"] == "box":
        _fit_box(df, pos, res)
        return res
    if drawing["kind"] != "trend":
        if drawing["kind"] == "triangle":
            _fit_triangle(df, pos, reach, cap, res, sell)
        else:
            (_fit_channel if drawing["kind"] == "channel" else _fit_figure)(df, pos, reach, cap, res)
        return res
    ahead = pos[1][0] >= len(df)         # drawn on into the empty space on the right, as most live lines are

    def fit(sign, x):
        found = []
        for i, price in pos:
            i = min(i, len(x) - 1)
            near = range(max(0, i - reach), min(len(x), i + reach + 1))
            j = max(near, key=lambda q: (_strength(sign * x, q, cap), -abs(q - i)))
            found.append((j, abs(x[j] - price) / max(abs(price), 1e-12), _strength(sign * x, j, cap)))
        return found
    sides = {"high": fit(1.0, hi), "low": fit(-1.0, lo)}
    side = min(sides, key=lambda s: sum(d for _, d, _ in sides[s]))
    res["side"] = side
    res["anchors"] = [{"bar": str(idx[j]), "price": pr, "off_wick_pct": round(100 * d, 3), "strength": st}
                      for (j, d, st), (_, pr) in zip(sides[side], pos)]
    (i1, d1, s1), (i2, d2, s2) = sides[side]
    res["ends_off_pct"] = [round(float(100 * d), 2) for d in (d1, d2)]
    x = hi if side == "high" else lo
    a, b = pos[0][0], min(pos[1][0], len(df) - 1) + 1
    half = float(np.median(hi[a:b] - lo[a:b])) / 2 / max(abs(pos[0][1]), 1e-12) if b > a else 0.0
    if ahead:
        pass
    elif max(d1, d2) > min(half, 0.01):       # half a usual bar, and never more than 1%
        res["why"] = "off_the_bars"      # wrong symbol, venue or interval, adjusted prices — or not on swings
    elif min(s1, s2) < 5 or i2 <= i1:
        res["why"], res["rising"] = "not_swings", bool(pos[1][1] > pos[0][1])
    else:
        found = _settings(df, side, i1, i2, min(s1, s2), 5)
        if found:
            res.update(found, drawn_at=str(idx[found["drawn_at"]]))
            return res
        res["why"], res["rising"] = "crossed", bool(pos[1][1] > pos[0][1])      # another swing pokes through: the rule would have used that one
    # by hand, without the magnet, an end lands past the swing it was drawn over: go by what the line touches
    alt = {s: hit for s in sides if (hit := _touched(df, s, pos, reach, cap))}
    if alt:
        side = max(alt, key=lambda s: alt[s][4]["k"])
        i1, i2, s1, s2, found = alt[side]
        x = hi if side == "high" else lo
        res.update(found, side=side, drawn_at=str(idx[found["drawn_at"]]), moved=True, why=None,
                   anchors=[{"bar": str(idx[q]), "price": float(x[q]), "off_wick_pct": 0.0, "strength": n} for q, n in ((i1, s1), (i2, s2))])
    elif res["why"] in (None, "off_the_bars"):      # the ends hang in the air, as drawn ends do: judge the part over the bars
        (a, pa), (b, pb) = pos
        n = np.arange(a, min(b + 1, len(df)))
        at, close = pa + (pb - pa) * (n - a) / max(b - a, 1), df["Close"].to_numpy(float)[n]
        room = POKE * float(np.median(hi[n] - lo[n]))
        over = close > at
        res["side"], res["rising"] = "low" if over.mean() > 0.5 else "high", bool(pb > pa)
        res["anchors"], res["ends_off_pct"] = [], None
        # pulled out of one high into the air, its end a few bars past that high, is on the chart all the same
        far, m = max(3 * room, LIKE * _height(df, pos)), np.arange(max(0, a - 10), min(b + 11, len(df)))
        along = pa + (pb - pa) * (m - a) / max(b - a, 1)
        if ((lo[m] - far <= along) & (along <= hi[m] + far)).any():
            res["why"] = "crossed" if (np.abs(close - at)[over != (res["side"] == "low")] > room).any() else "not_swings"
        else:
            res["why"] = "off_the_bars"
    return res


def _figure_at(df, found, k, lookback):
    """Bar position where the figure on calibrate's anchors is first known with these settings, or None."""
    idx = _naive(df)
    want = tuple(int(idx.searchsorted(pd.Timestamp(a["bar"]))) for a in found["anchors"])
    opt = found.get("options") or {}
    skip = found["kind"] == "triangle" and opt.get("skip")      # chosen among those of its own slopes, known some turns later
    opt = {"skip": True, "slopes": opt.get("slopes")} if skip else {q: opt[q] for q in ("size", "loose") if q in opt} if found["kind"] in SHAPES else {}
    # turns by size go by all the bars before them
    first = 0 if opt.get("size") else max(0, min(want) - int(lookback) - 2 * int(k) - 100 * bool(skip))
    part = df.iloc[first:max(want) + (int(lookback) if skip or opt.get("size") else int(k)) + 1]
    for born, f in _records(_flip(part) if found["down"] else part, FIGURES[found["kind"]][0], int(k), int(lookback), **opt):
        if tuple(i + first for i in f["at"]) == want:
            return born + first
    return None


def _held(df, found, k, lookback, down=False):
    """Has the rule with these settings the triangle on calibrate's anchors on any bar? Price can end one before its last turn is known."""
    want = sorted(int(_naive(df).searchsorted(pd.Timestamp(a["bar"]))) for a in found["anchors"])
    first = max(0, want[0] - int(lookback) - 2 * int(k) - 100)
    _, which, recs = _figure(df.iloc[first:want[-1] + 2 * int(lookback)], "triangle", k, lookback, down, **found["options"])
    return any(sorted(i + first for i in recs[j][1]["at"]) == want for j in set(which[which >= 0].tolist()))


def redraws(df, found, swing_k, lookback):
    """Would the rule with these settings still draw the user's trend line (a channel: the edge that was matched)? `found` = calibrate's result with a `k`."""
    if not found.get("k"):
        raise ValueError("calibrate found no settings for this drawing, so there is no line to compare with")
    if found["kind"] in FIGURES:
        return _figure_at(df, found, swing_k, lookback) is not None
    i1, i2 = (int(_naive(df).searchsorted(pd.Timestamp(a["bar"]))) for a in found["anchors"])
    return _drawn_at(df, found["side"], i1, i2, int(swing_k), int(lookback), found["rising"], found["poke"]) is not None


if __name__ == "__main__":
    _main(sys.argv[1:])
