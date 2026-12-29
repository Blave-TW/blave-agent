"""The chart of a strategy built from a drawing: at every entry the whole figure the rule had by then, and nothing of it for a signal to read.

Run: cd blave-agent && .venv/bin/python tests/check_drawn_chart.py
"""
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from _drawings_made import MARKETS
import lib.runner as R
from lib import drawings as D

bad = 0


def t(name, ok, got=None):
    global bad
    bad += not ok
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else f"  got: {got!r}"), flush=True)


def strategy(**constants):
    """examples/drawn_line/strategy.py with these constants."""
    spec = importlib.util.spec_from_file_location("drawn_line_example", os.path.join(ROOT, "examples", "drawn_line", "strategy.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    vars(m).update(DRAWING="0123456789", **constants)
    m._add_indicators.__defaults__ = m.SWING_K, m.LOOKBACK          # bound when the file was read
    m.compute_signals.__defaults__ = m.SWING_K, m.LOOKBACK, m.STOP_BARS
    return m


FIG = lambda kind, k, back, down=False, **opt: dict(KIND=kind, SWING_K=k, LOOKBACK=back, DOWN=down, OPTIONS=opt)
# name → (constants, how many lines an entry has)
KINDS = {"ascending triangle": (FIG("triangle", 5, 120, slopes=(0, 1), skip=True), 2), "triangle, short": (FIG("triangle", 5, 120, True), 2), "falling wedge": (FIG("triangle", 5, 120, slopes=(-1, -1)), 2),
         "double bottom": (FIG("double", 4, 90, loose=True), 2), "double top": (FIG("double", 4, 90, True), 2), "double bottom, turns by size": (FIG("double", 10, 90, size=3, loose=True), 2),
         "head and shoulders": (FIG("shoulders", 3, 120, True, loose=True), 2), "bull flag": (FIG("flag", 3, 90, loose=True), 3), "Fibonacci": (FIG("fib", 5, 120, ratio=0.618), 2),
         "Fibonacci, short": (FIG("fib", 5, 120, True, ratio=0.618), 2),
         "box": (FIG("box_break", 5, 120, stop_x=2, goal_x=4), 1),
         "falling line, break": (dict(KIND="trend", SIDE="high", ENTRY="break", SWING_K=5, LOOKBACK=120), 1), "falling line, retest": (dict(KIND="trend", SIDE="high", ENTRY="retest", SWING_K=5, LOOKBACK=120), 1),
         "rising line, bounce": (dict(KIND="trend", SIDE="low", ENTRY="bounce", SWING_K=5, LOOKBACK=120), 1), "level": (dict(KIND="level", SIDE="high", ENTRY="break", SWING_K=5, LOOKBACK=120), 1),
         "newest high": (dict(KIND="slope", SIDE="high", ENTRY="break", SWING_K=5, LOOKBACK=120, PITCH=0.0), 1),
         "channel, bounce": (dict(KIND="channel", SIDE="low", ENTRY="bounce", SWING_K=5, LOOKBACK=120), 2), "channel, break": (dict(KIND="channel", SIDE="high", ENTRY="break", SWING_K=5, LOOKBACK=120), 2)}
bars = [g.iloc[-3000:] for g in MARKETS.values()]
for name, (c, count) in KINDS.items():
    entries, at_line, starts, back_only, whole, causal, blind = 0, [], [], [], [], [], []
    for raw in bars:
        m = strategy(**c)
        df = m._add_indicators(raw)
        pos = m.compute_signals(df)
        blind.append(pos.equals(m.compute_signals(df.assign(**{q: np.nan for q in df.columns if q not in raw.columns}))))
        cut = len(raw) - 211
        part = m._add_indicators(raw.iloc[:cut])
        causal.append(np.allclose(part[[q for q in part if q not in raw]].astype(float), df[list(part)].iloc[:cut][[q for q in part if q not in raw]].astype(float), equal_nan=True))
        got = D.entry_shapes(df, pos, vars(m)) or []
        sign = np.sign(pos.to_numpy())
        into = np.flatnonzero((sign != 0) & (sign != np.append(0, sign[:-1])))
        entries += len(into)
        whole.append([q["at"] for q in got] == list(into))
        hi, lo = raw["High"].to_numpy(), raw["Low"].to_numpy()
        for q in got:
            first = [p for line in q["lines"] for p in line if p[0] == q["at"]]
            at_line.append(len(q["lines"]) == count and any(abs(p[1] - df["LINE"].iat[q["at"]]) <= 1e-9 * abs(p[1]) for p in first) or c["ENTRY" if "ENTRY" in c else "KIND"] == "retest")
            back_only.append(all(a[0] <= b[0] for line in q["lines"] for a, b in zip(line, line[1:])) and max(p[0] for line in q["lines"] for p in line) == q["at"])
            tips = [q["lines"][0][-2]] if c["KIND"] in ("double", "shoulders") else [line[0] for line in q["lines"]][:2 if c["KIND"] in ("channel", "triangle") else 1]
            room = 1e-9 * tips[0][1] if c["KIND"] in ("triangle", "trend", "channel", "fib", *D.SHAPES) else 1.0 * D._usual(raw)[tips[0][0]]
            on_turn = [min(abs(p - hi[n]), abs(p - lo[n])) <= room for n, p in tips]
            starts.append(any(on_turn) if c["KIND"] == "channel" else all(on_turn))       # a channel: its other edge runs through one further on
    t(f"{name}: every entry has its figure, {count} line(s), up to the bar of the entry and never past it", entries > 5 and all(whole) and all(at_line) and all(back_only), (entries, whole, at_line.count(False), back_only.count(False)))
    t(f"{name}: it starts on a turn of price", all(starts), starts.count(False))
    t(f"{name}: no column of the strategy knows more than its bar did, and no signal reads one", all(causal) and all(blind), (causal, blind))

# the stop a line gets out at, for the chart alone: the signals are those of the rule without that column, to the bar
for name, (c, _) in KINDS.items():
    same, right, why = [], [], []
    for raw in bars:
        for stop_bars in (10, 4):
            m = strategy(**c, STOP_BARS=stop_bars)
            m._hold.__defaults__, m._stop.__defaults__, m._rule.__defaults__ = (stop_bars,), (stop_bars,), (stop_bars,)
            df = m._add_indicators(raw)
            pos, (entry, leave, _) = m.compute_signals(df).to_numpy(), m._rule(raw, m.SWING_K, m.LOOKBACK)
            e, out, low, state, stop, was, stops = entry.to_numpy(bool), leave.to_numpy(bool), raw["Low"].to_numpy(), 0.0, np.nan, [], []
            for n in range(len(raw)):                          # the rule by hand, bar by bar
                stops.append(stop if state else np.nan)
                if e[n]:
                    state = -1.0 if c["KIND"] in D.FIGURES and m.DOWN else 1.0
                elif out[n] or c["KIND"] not in D.FIGURES and low[n] <= stop:
                    state = 0.0
                if e[n]:
                    stop = low[n - stop_bars + 1:n + 1].min()
                was.append(state)
            same.append(np.array_equal(pos, was) and np.array_equal(pos, m.compute_signals(df.assign(STOP=0.0)).to_numpy()) and np.array_equal(pos, m.compute_signals(raw).to_numpy()))
            if c["KIND"] in D.FIGURES:
                continue
            right.append(np.array_equal(df["STOP"].to_numpy(), stops, equal_nan=True))
            left = np.flatnonzero((np.append(0.0, pos[:-1]) != 0) & (pos == 0))
            why.append(all(low[n] <= df["STOP"].iat[n] or out[n] for n in left) and any(low[n] <= df["STOP"].iat[n] for n in left))
    t(f"{name}: signals to the bar as before", all(same) and len(same) == 2 * len(bars), same.count(False))
    if right:
        t(f"{name}: Stop = the lowest Low up to the entry signal, on the bars held and no other; every exit has its reason on the chart", all(right) and all(why), (right.count(False), why.count(False)))

NAMES = {"ascending triangle": "triangle", "triangle, short": "triangle", "falling wedge": "triangle", "double bottom": "doubleBottom", "double top": "doubleTop", "double bottom, turns by size": "doubleBottom", "head and shoulders": "hsTop",
         "bull flag": "flag", "Fibonacci": "fib", "Fibonacci, short": "fib", "box": "priorHigh", "falling line, break": "trend", "falling line, retest": "trend", "rising line, bounce": "trend", "level": "resistance", "newest high": "resistance",
         "channel, bounce": "channel", "channel, break": "channel"}
t("the key of the figure's name, for every kind", {q: D.figure_name(vars(strategy(**c))) for q, (c, _) in KINDS.items()} == NAMES and [D.figure_name(q) for q in (
  dict(KIND="level", SIDE="low"), dict(KIND="slope", SIDE="high", PITCH=0.1), dict(KIND="shoulders", DOWN=False), dict(KIND="box_break", DOWN=True), dict(KIND="box_bounce", DOWN=False), dict(KIND="box_bounce", DOWN=True), dict(KIND="?"))]
  == ["support", "trend", "hsBottom", "priorLow", "priorLow", "priorHigh", None], {q: D.figure_name(vars(strategy(**c))) for q, (c, _) in KINDS.items()})
m = strategy(**KINDS["level"][0])
df = m._add_indicators(bars[0])
named = R._build_panes(m.PLOT_SERIES, df, shapes=[], figure=R._figure_name(vars(m)))
t("stats.json: the key is on the pane of the LINE column alone, the Stop pane is there with its breaks; a strategy without a DRAWING has no key",
  [(p["name"], p.get("figure")) for p in named] == [("Entry line", "resistance"), ("Exit line", None), ("Stop", None)] and named[-1]["breaks"] and len(named[-1]["points"]) == int(df["STOP"].notna().sum())
  and R._figure_name({**vars(m), "DRAWING": None}) is None and "figure" not in R._build_panes(m.PLOT_SERIES, df, figure="resistance")[0], [(p["name"], p.get("figure")) for p in named])

# what goes into stats.json and chart/
m = strategy(**KINDS["ascending triangle"][0])
raw = bars[0]
df = m._add_indicators(raw)
pos = m.compute_signals(df)
shapes = R._entry_shapes(vars(m), df, pos)
panes = {p["name"]: p for p in R._build_panes(m.PLOT_SERIES, df, shapes=shapes)}
t("stats.json: on the pane of the LINE column, and on no other", "shapes" in panes["Entry line"] and all("shapes" not in p for q, p in panes.items() if q != "Entry line") and panes["Entry line"]["shapes"] == shapes, panes.keys())
times = set(R._index_ts(raw.index))
t("…on the time axis of the candles, sorted, plain JSON", all(q[0] in times for g in shapes for line in g["lines"] for q in line) and [g["at"] for g in shapes] == sorted(g["at"] for g in shapes) and json.loads(json.dumps(shapes)) == shapes)
t("…nothing else about the pane is new", {k: v for k, v in panes["Entry line"].items() if k != "shapes"} == R._build_panes(m.PLOT_SERIES, df)[0])
late = raw.index[len(raw) // 2]
t("…those before the bars that are kept are left out", all(g["at"] >= late.timestamp() for g in R._build_panes(m.PLOT_SERIES, df.loc[late:], shapes=shapes)[0]["shapes"]))
t("a strategy without a DRAWING, or whose LINE is another rule's: as before, no such field", R._entry_shapes({**vars(m), "DRAWING": None}, df, pos) is None and R._entry_shapes(vars(m), df.assign(LINE=df["LINE"] * 1.01), pos) is None
  and all("shapes" not in p for p in R._build_panes(m.PLOT_SERIES, df)))
t("never in the market: the field is there and empty, so nothing is drawn", R._entry_shapes(vars(m), df, pos * 0) == [] and R._build_panes(m.PLOT_SERIES, df, shapes=[])[0]["shapes"] == [])
# the entry on the figure the user drew: marked, so that the chart opens there
def drawn_on(q, c, at=None, off=(0.0,) * 5, index=None, ahead=0):
    """The points a user puts on this figure (`entry_shapes`'s), in the order the tool has them; at = (first, last bar) instead of its turns; off = moved up by, in price."""
    idx, (a, b) = raw.index if index is None else index, at or (q["turns"][0][0], q["turns"][-1][0])
    on = lambda line, n: line[0][1] + (line[-1][1] - line[0][1]) * (n - line[0][0]) / max(1, line[-1][0] - line[0][0])
    if c["KIND"] in (*D.SHAPES, "fib"):
        ps = q["turns"]
    elif c["KIND"] in ("level", "slope", "box_break"):
        ps = [(b, on(q["lines"][0], b))] * (3 if c["KIND"] == "box_break" else 1)
    else:
        ps = [(n, on(line, n + ahead * (n == len(idx) - 1))) for line in q["lines"] for n in (a, b)]
    return [{"time": str(idx[n]), "price": float(v) + d, "bars_ahead": ahead if n == len(idx) - 1 else 0} for (n, v), d in zip(ps, off)]


KIND_OF = {"slope": "level", "box_break": "box"}          # what the user drew, for a rule that is named otherwise
note_of = lambda c, points, **more: {"kind": KIND_OF.get(c["KIND"], c["KIND"]), "use": {k: c[k] for k in ("KIND", "SIDE", "DOWN") if k in c}, "points": points, **more}
TRI = KINDS["ascending triangle"][0]
own = lambda c=None, **rec: D.own_shape(df, D.entry_shapes(df, pos, vars(m)), {**vars(m), **(c or {})}, note_of(TRI, rec.get("points")) if rec else None)
bar = lambda i, price=1.0: {"time": str(raw.index[i]), "price": float(price), "bars_ahead": 0}
listed = D.entry_shapes(df, pos, vars(m))
spans = [(min(p[0] for line in q["lines"] for p in line), q["at"]) for q in listed]
t("drawn over an entry's own figure: that entry is the one, not the latest", [own(points=drawn_on(q, TRI)) for q in listed] == list(range(len(listed))) and len(listed) > 1, len(listed))
gap = next(i for i in range(300, len(raw) - 60) if all(min(b, i + 40) - max(a, i) < 20 for a, b in spans))
quiet = [bar(gap, raw["High"].iloc[gap]), bar(gap + 40, raw["High"].iloc[gap]), bar(gap, raw["Low"].iloc[gap]), bar(gap + 40, raw["Low"].iloc[gap] * 1.001)]
first_ = drawn_on(listed[0], TRI)
t("no entry there → none: over a quiet stretch, before the first bar, after the last one, nothing kept, no time in it, another shape, the other way", [own(points=quiet), own(points=[{**q, "time": "1990-01-01"} for q in first_]),
  own(points=[{**q, "time": "2090-01-01"} for q in first_]), own(), own(points=[]), own({"KIND": "double"}, points=first_), own({"DOWN": True}, points=first_)] == [None] * 7)
# drawn from one part of a figure in the middle of it: half of it is still theirs, an eighth never
parts = {}
for k, q in enumerate(listed):
    a, b = q["turns"][0][0], q["turns"][-1][0]
    for n in (1, 2, 4, 8):
        w = (b - a) // n
        parts.setdefault(n, []).append(own(points=drawn_on(q, TRI, (a + (b - a - w) // 2, a + (b - a - w) // 2 + w))) == k)
t("a figure far wider than what was drawn is not theirs", all(parts[1]) and all(parts[2]) and not any(parts[4] + parts[8]), {n: v.count(True) for n, v in parts.items()})
near_ = float(raw["Close"].iloc[100])
wide = [{"at": 120, "lines": [[(10, near_), (120, near_)]], "turns": [(10, None), (110, None)]}]
t("…a level is one point wide: not held to that; a line is theirs on the side they drew it only", D.own_shape(df, wide, {"KIND": "level", "SIDE": "high"}, note_of({"KIND": "level", "SIDE": "high"}, [bar(100, near_)])) == 0
  and [D.own_shape(df, wide, {"KIND": "trend", "SIDE": q}, note_of({"KIND": "trend", "SIDE": "high"}, [bar(10, near_), bar(110, near_)])) for q in ("high", "low")] == [0, None])
flat_ = lambda price, at: {"at": at, "lines": [[(at - 40, price), (at, price)]], "turns": [(at - 40, None), (at - 5, None)]}
LEVEL = {"KIND": "level", "SIDE": "high"}
clicked = lambda shapes, i, price, kind="level": D.own_shape(df, shapes, LEVEL, {**note_of(LEVEL, [bar(i, price)] if kind == "level" else [bar(i, price * 0.9999), bar(i + 9, price * 1.0001)]), "kind": kind, "last": str(raw.index[1600])})
t("a level or a box: the price decides, then the time it was clicked; not one from before the bars `calibrate` looks at, nor one at another price", [[clicked(q, 1300, near_, kind) for kind in ("level", "zone")] for q in (
  [flat_(near_ * 1.2, 1310), flat_(near_, 1500)], [flat_(near_, 900), flat_(near_, 1200), flat_(near_, 1590)], [flat_(near_, 250)], [flat_(near_ * 1.2, 1310), flat_(near_ * 0.8, 1300)])] == [[1, 1], [1, 1], [None, None], [None, None]])
high_ = {"KIND": "trend", "SIDE": "high"}
again = lambda at: [{"at": at, "lines": [[(at - 50, near_), (at, near_)]], "turns": [(at - 50, None), (at - 20, None)]}]
theirs_ = [D.own_shape(df, again(at), high_, note_of(high_, [bar(100, near_), bar(230, near_)], last=str(raw.index[250]))) for at in (260, 300, 225)]
t("a line price got through after it was drawn is theirs, though the rule has it from later turns; a short one in the middle of the drawing is not", theirs_ == [0, 0, None], theirs_)
DBL = {"KIND": "double", "SIDE": None, "DOWN": False}
w_ = lambda i: [(i, near_ * 0.9), (i + 30, near_), (i + 60, near_ * 0.9)]
two_ = lambda i: {"at": i + 80, "lines": [[*w_(i), (i + 80, near_)], [(i + 30, near_), (i + 80, near_)]], "turns": w_(i)}
twins = [D.own_shape(df, q, DBL, note_of(DBL, [bar(n, v) for n, v in w_(100)], last=str(raw.index[170]))) for q in ([two_(100), two_(400)], [two_(400)])]
t("a double bottom is the one drawn, never a later one at the same prices", twins == [0, None], twins)
split = {**note_of(TRI, [{**q, "price": q["price"] * 2} for q in first_]), "close": [2 * float(df["Close"][q["time"]]) for q in first_]}
t("…drawn before a split halved the prices: still theirs", D.own_shape(df, listed, vars(m), split) == 0 and D.own_shape(df, listed, vars(m), {**split, "close": None}) is None)

# of the figures of the same stretch, the one at the price they drew it: 0 opened further from the drawing than `calibrate` lets that kind be
def apart(c, points, q):
    """(how far, how far it may be) of the figure from the drawing, worked out here from the corners alone."""
    p, last = [v["price"] for v in points], q["lines"][0][-1]
    if c["KIND"] in ("level", "slope", "box_break"):
        return abs(last[1] - p[0]), None
    x = [raw.index.get_loc(pd.Timestamp(v["time"])) for v in points]
    if c["KIND"] in (*D.SHAPES, "fib"):
        plain = max(abs(v - w) for (_, v), w in zip(q["turns"], p)), 0.15 * (max(p) - min(p))
        near = max(3, (x[-1] - x[0]) // 16)          # drawn along the bodies: each point on the candles at its turn will do
        poke = 0.5 * float(D._usual(raw)[x[-1]])
        if c["KIND"] != "fib" and all(abs(n - i) <= near and raw["Low"].iloc[max(0, i - near):i + near + 1].min() - poke <= w <= raw["High"].iloc[max(0, i - near):i + near + 1].max() + poke for (n, _), i, w in zip(q["turns"], x, p)):
            bodies.append(plain[0] > plain[1])
            return 0.0, 1.0
        return plain
    fit = [np.polyfit(*zip(*line), 1) for line in sorted(q["lines"], key=lambda line: line[-1][1])]
    mine = [(x[n:n + 2], p[n:n + 2]) for n in range(0, len(p), 2)]
    mine.sort(key=lambda v: v[1][-1])
    return max(abs(np.polyval(f, n) - v) for f, (xs, ps) in zip(fit, mine) for n, v in zip(xs, ps)), None


rng = np.random.default_rng(7)
# the same markets upside down as well: enough entries of the rarer figures
upside = [g.assign(Open=1e6 / g["Open"], High=1e6 / g["Low"], Low=1e6 / g["High"], Close=1e6 / g["Close"]) for g in bars]
for name, (c, _) in KINDS.items():
    tried, theirs, wrong, closest, moved_wrong, figures, bodies, elsewhere = 0, 0, 0, [], 0, 0, [], []
    for raw in bars + upside:
        m = strategy(**c)
        df = m._add_indicators(raw)
        pos = m.compute_signals(df)
        listed = D.entry_shapes(df, pos, vars(m)) or []
        c_ = {"SIDE": m.SIDE, **c} if c["KIND"] not in D.FIGURES else c
        for q in listed[::max(1, len(listed) // 6)]:
            figures += 1
            at0 = drawn_on(q, c_)
            room = D._limit(df, KIND_OF.get(c["KIND"], c["KIND"]), D._positions(D._naive(df), at0))
            for up in (0.8 * rng.uniform(-1, 1), 0.8 * rng.uniform(-1, 1), rng.choice([-1, 1]) * rng.uniform(1.5, 6)):          # by hand; and the same drawing, clearly higher or lower
                points = drawn_on(q, c_, off=(up * room,) * 5)
                rec = note_of(c_, points, last=str(raw.index[min(len(raw) - 1, q["at"] + 3)]))
                n = D.own_shape(df, listed, vars(m), rec)
                off, most = apart(c_, points, listed[n]) if n is not None else (0.0, None)
                bad_one = off > 1.0001 * (D._limit(df, rec["kind"], D._positions(D._naive(df), points)) if most is None else most)
                if abs(up) > 1:
                    moved_wrong += bad_one
                    continue
                tried, theirs, wrong = tried + 1, theirs + (n is not None and (listed[n]["at"] == q["at"] or abs(listed[n]["lines"][0][-1][1] - q["lines"][0][-1][1]) <= room)), wrong + bad_one
                if rec["kind"] == "level" and n is not None:
                    there = [abs(v["lines"][0][-1][1] - points[0]["price"]) for v in listed if v["at"] >= q["at"] - 1000]
                    closest.append(off <= min(there) * 1.0001 + 1e-9)
            if KIND_OF.get(c["KIND"], c["KIND"]) == "level":       # its price, clicked over the line of another entry, at another price
                p = q["lines"][0][-1][1]
                for w in [w for w in listed if abs(w["at"] - q["at"]) < 900 and abs(w["lines"][0][-1][1] - p) > 2 * room and not w["lines"][0][0][0] <= q["at"] <= w["at"]][:3]:
                    for kind in ("level", "zone"):
                        there = [{"time": str(raw.index[(w["lines"][0][0][0] + w["at"]) // 2]), "price": p + d, "bars_ahead": 0} for d in ((0,) if kind == "level" else (-room / 9, room / 9))]
                        n = D.own_shape(df, listed, vars(m), {**note_of(c_, there), "kind": kind, "last": str(raw.index[max(q["at"], w["at"])])})
                        elsewhere.append(n is not None and abs(listed[n]["lines"][0][-1][1] - p) <= 1e-9 * p)
    t(f"{name}: {figures} figures, drawn {tried} times by hand and {figures} times clearly higher or lower; 0 opened at another price than drawn", figures >= 50 and wrong == moved_wrong == 0 and theirs >= 0.95 * tried and all(closest), (figures, tried, theirs, wrong, moved_wrong, closest.count(False)))
    if elsewhere:
        t(f"{name}: a line or a box clicked over an entry at another price, {len(elsewhere)} times: always the one at its price", all(elsewhere) and len(elsewhere) >= 50, (len(elsewhere), elsewhere.count(False)))
    if bodies:
        print(f"        along the bodies: {len(bodies)} let in by the candles at each turn, {sum(bodies)} of them with a turn further off than 0.15 of the height")
m, raw = strategy(**TRI), bars[0]
df = m._add_indicators(raw)
pos = m.compute_signals(df)
kept_noted = D.noted
try:
    D.noted = lambda name: note_of(TRI, first_)
    marked = R._entry_shapes(vars(m), df, pos)
    D.noted = lambda name: {"kind": "triangle", "use": {"KIND": "triangle"}, "points": [{"price": 1.0, "bars_ahead": 0}] * 2}
    broken = R._entry_shapes(vars(m), df, pos)
    D.noted = lambda name: {"use": "?", "points": 7}
    torn = R._entry_shapes(vars(m), df, pos)
finally:
    D.noted = kept_noted
t("stats.json: one entry at most is marked, the rest of it is the same; a note with no times in it marks none", [q.get("own") for q in marked].count(True) == 1 and [{k: v for k, v in q.items() if k != "own"} for q in marked] == shapes and broken == shapes and torn == shapes, broken if broken is None else len(broken))
# an edge the rule draws elsewhere, still like theirs (`_limit`) but off to the eye: marked theirs, and the chart is told not to write "yours"
flags_, wide_, now_ = [], 0, D.entry_shapes(df, pos, vars(m))
try:
    for k_, q_ in enumerate(now_):
        drew_ = drawn_on(q_, TRI, index=D._naive(df))
        spot_ = D._drawn_there(df, vars(m), note_of(TRI, drew_))
        tall_, most_ = (lambda w: max(w) - min(w))([p for _, p in spot_] + [p for w in q_["lines"] for _, p in w]), D._limit(df, "triangle", spot_)
        if D.LIKE * tall_ > 0.7 * most_:      # what is off to the eye is another figure already
            continue
        wide_ += 1
        for by in (0.0, 0.5 * D.LIKE * tall_, 0.9 * most_):
            D.noted = lambda name: note_of(TRI, [{**w, "price": w["price"] - by * (n == 3)} for n, w in enumerate(drew_)])
            flags_.append((by > D.LIKE * tall_, [(n, w.get("off")) for n, w in enumerate(R._entry_shapes(vars(m), df, pos)) if w.get("own") or w.get("off")] == [(k_, True if by > D.LIKE * tall_ else None)]))
finally:
    D.noted = kept_noted
t("…an edge that differs from the drawn one to the eye: still their stretch, and says so ('off'); a small one is not", wide_ >= 2 and all(ok for _, ok in flags_), (wide_, len(now_), [i for i, (_, ok) in enumerate(flags_) if not ok]))
t("…only of two edges: a line within `_limit` keeps the name", not D.off_theirs(df, {"KIND": "trend", "SIDE": "high"}, note_of({"KIND": "trend", "SIDE": "high"}, [bar(10, near_), bar(110, near_)]), {"lines": [[(10, near_ * 1.02), (120, near_ * 1.02)]]}))
# the stretch the user drew has no entry because price is still inside the figure: the figure as the rule has it now
LIVE = {"ascending triangle": "break", "triangle, short": "break down", "double bottom": "break", "head and shoulders": "break down", "bull flag": "break", "falling line, break": "break", "channel, break": "break",
        "level": "break", "rising line, bounce": "bounce", "Fibonacci": "bounce", "Fibonacci, short": "bounce down"}
for name, waits in LIVE.items():
    c = {"SIDE": "high", "ENTRY": "break", **KINDS[name][0]}
    m, seen, found, inside, after, same, other_way, past = strategy(**c), 0, 0, [], [], [], [], {True: [], False: []}
    for raw in bars if c["KIND"] in D.SHAPES else bars[:1]:
        whole_df = m._add_indicators(raw)
        whole_pos = m.compute_signals(whole_df)
        signs = np.sign(whole_pos.to_numpy())
        into = np.flatnonzero((signs != 0) & (signs != np.append(0, signs[:-1])))
        for at in into[::max(1, len(into) // 25)]:
            shape = D.entry_shapes(whole_df.iloc[:at + 1], whole_pos.iloc[:at + 1], vars(m))[-1]
            cut = whole_df.iloc[:at]                     # the bar before the entry: nothing has happened yet
            rec = note_of(c, drawn_on({**shape, "lines": [[(min(i, at - 1), v) for i, v in q] for q in shape["lines"]]}, c, None if c["KIND"] in ("level", "fib", *D.SHAPES) else (shape["turns"][0][0], at - 1), index=cut.index, ahead=4))
            got = D.live_shape(cut, whole_pos.iloc[:at], vars(m), rec)
            seen += 1
            if not got:
                continue
            found, good = found + 1, (cut, whole_pos.iloc[:at], rec)
            inside.append(got["at"] == at - 1 == max(p[0] for q in got["lines"] for p in q) and got["waits"] + (" down" if got["down"] else "") == waits)
            later = D.live_shape(whole_df.iloc[:at + 1], whole_pos.iloc[:at + 1], vars(m), rec)
            after.append(later is None)
            if waits == "break" and len(got["lines"]) > 1 and c["KIND"] in ("triangle", "flag", "channel"):      # the last bar closes under the lower edge, over the stop
                low, stop = min(q[-1][1] for q in got["lines"]), D.figure(cut, c["KIND"], m.SWING_K, m.LOOKBACK, False, **m.OPTIONS)["stop"].iloc[-1] if c["KIND"] in D.FIGURES else 0.0
                if stop < low * 0.9995 and cut["LINE_ID"].iloc[-1] == cut["LINE_ID"].iloc[-2]:       # else that bar still sets how wide a channel is
                    gone = cut.copy()
                    gone.iloc[-1, [gone.columns.get_loc(q) for q in ("Low", "Close")]] = (max(stop, low * 0.999) + low) / 2
                    other_way.append(D.live_shape(gone, whole_pos.iloc[:at], vars(m), rec) is None)
            if c["KIND"] in D.SHAPES:        # their neck (the tip of the pole) is nearer than the rule's: closed past it by 1.5 usual bars, by half a one
                s_, closes = -1 if got["down"] else 1, cut["Close"].to_numpy()[shape["turns"][-1][0] + 1:]
                for by, over in ((1.5, True), (0.5, False)):
                    neck = s_ * (s_ * closes).max() - s_ * by * D._usual(cut)[-1] if len(closes) else np.nan
                    near = {**rec, "points": [{**p, "price": float(neck)} if n in (1, 3) else p for n, p in enumerate(rec["points"])]}
                    spots = D._positions(D._naive(cut), near["points"])
                    if s_ * (rec["points"][1]["price"] - neck) > 0 and D._off_drawn(cut, c["KIND"], spots, {"lines": got["lines"], "turns": shape["turns"]}) <= D._limit(cut, c["KIND"], spots):
                        past[over].append((D.live_shape(cut, whole_pos.iloc[:at], vars(m), near) is None) == over)
            far = {**rec, "points": [{**p, "price": p["price"] * 1.5} for p in rec["points"]]}
            same.append(D.live_shape(cut, whole_pos.iloc[:at], vars(m), far) is None)
    t(f"{name}, still open: found on the bar before its entry, up to that bar; gone once it got in; not for a drawing at another price", found >= max(3, seen // 4) and all(inside) and all(after) and all(same),
      (found, seen, inside.count(False), after.count(False), same.count(False)))
    if other_way:
        t(f"{name}: closed out of the other side → not open any more", all(other_way), (other_way.count(False), len(other_way)))
    if c["KIND"] in D.SHAPES:
        t(f"{name}: price closed past the edge the user drew by more than a usual bar, not yet past the rule's → not called unbroken; by half a bar it still is", len(past[True]) >= 5 and len(past[False]) >= 5 and all(past[True] + past[False]), {q: (len(v), v.count(False)) for q, v in past.items()})
    if name == "ascending triangle":
        try:
            D.noted = lambda _: good[2]
            marked = R._entry_shapes(vars(m), *good[:2])
        finally:
            D.noted = kept_noted
        t("stats.json: it comes last, marked with what it waits for, the entries before it as they were", marked[-1]["live"] == "break" and marked[-1]["at"] == int(good[0].index[-1].timestamp()) and not any("live" in q or "own" in q for q in marked[:-1]) and marked[:-1] == R._entry_shapes(vars(m), *good[:2]), marked[-1])
# the exit line on the chart: one price is under already gets nobody out, the next one is drawn when it is there
for raw in bars[:3]:
    m = strategy(KIND="trend", SIDE="high", ENTRY="break", SWING_K=5, LOOKBACK=100)
    shown, low = m._add_indicators(raw), D.rule_lines(raw, {**D.RULE, "KIND": "trend", "SIDE": "high", "SWING_K": 5, "LOOKBACK": 100})[0]
    want, dead, gone, held_ = np.full(len(raw), np.nan), set(), 0, m.compute_signals(raw).shift(1).fillna(0).to_numpy() != 0
    out_ = (D.line_events(raw, low, "low", "break") < 0).to_numpy()
    for n, (close_, v, i) in enumerate(zip(raw["Close"], low["line"], low["id"])):      # bar by bar, by hand
        if held_[n] and i > 0:
            gone += i in dead or close_ < v and not out_[n]
            want[n] = np.nan if i in dead or close_ < v and not out_[n] else v
        if i > 0 and close_ < v:
            dead.add(i)
    ends_ = np.flatnonzero(out_ & held_)
    on_ = shown["EXIT"].notna().to_numpy() & ~out_
    t("exit line: price is over it for as long as it is drawn, and closes under it on the bar it gets out on", on_.sum() > 50 and (raw["Close"].to_numpy()[on_] >= shown["EXIT"].to_numpy()[on_]).all()
      and (raw["Close"].to_numpy()[ends_] < shown["EXIT"].to_numpy()[ends_]).all() and np.array_equal(shown["EXIT"].to_numpy()[ends_], low["line"].to_numpy()[ends_]), (int(on_.sum()), len(ends_)))
    t("exit line: not on the chart once price closed under it, there on the bar that gets out", gone > 20 and len(ends_) > 5 and np.array_equal(shown["EXIT"].to_numpy(), want, equal_nan=True) and shown["EXIT"].notna().to_numpy()[ends_].all(), (gone, len(ends_)))

# an entry on another line while the user's was being drawn: the chart stays on theirs; one on their own line: it is not open any more
for name in ("level", "falling line, break", "ascending triangle", "double bottom"):
    c, kept_, gone_, none_, over_ = {"SIDE": "high", "ENTRY": "break", **KINDS[name][0]}, [], [], [], {True: [], False: []}
    for raw in bars:
        m = strategy(**c)
        whole_df = m._add_indicators(raw)
        whole_pos = m.compute_signals(whole_df)
        ids, signs = whole_df["LINE_ID"].to_numpy(), np.sign(whole_pos.to_numpy())
        for at in np.flatnonzero((signs != 0) & (signs != np.append(0, signs[:-1]))):
            shape, cut = D.entry_shapes(whole_df.iloc[:at + 1], whole_pos.iloc[:at + 1], vars(m))[-1], whole_df.iloc[:at]
            rec = note_of(c, drawn_on({**shape, "lines": [[(min(i, at - 1), v) for i, v in q] for q in shape["lines"]]}, c, None if c["KIND"] in ("level", *D.SHAPES) else (shape["turns"][0][0], at - 1), index=cut.index, ahead=4))
            flat = whole_pos.iloc[:at] * 0
            alone = D.live_shape(cut, flat, vars(m), rec)
            if not alone:
                continue
            none_.append(alone["others"])
            since = min(p[0] for q in alone["lines"] for p in q)
            if name in ("level", "falling line, break"):      # price closed past their line in between, by a fifth of a bar
                mine, on_chart = [(cut.index.get_loc(pd.Timestamp(p["time"])) + p["bars_ahead"], p["price"]) for p in rec["points"]], alone["lines"][0]
                height = lambda q, n: q[0][1] + (q[-1][1] - q[0][1]) * (n - q[0][0]) / max(q[-1][0] - q[0][0], 1)
                lines_ = [mine, on_chart] if name == "level" else [mine]
                from_, close_ = since if name == "level" else mine[0][0], cut["Close"].to_numpy(float)
                beside = lambda n: name != "level" and n <= mine[-1][0] and any(abs(n - i) <= 3 for i, _ in mine)
                over_[False].append(alone["crossed"] == any(close_[n] > height(q, n) for q in lines_ for n in range(from_ + 1, at) if not beside(n)))
                for spot in [n for n in range(from_ + 2, shape["turns"][-1][0]) if n not in [i for i, _ in mine]][::9]:      # beside a turn that was drawn: of that turn
                    bent = cut.copy()
                    bent.iloc[spot, bent.columns.get_loc("Close")] = max(height(q, spot) for q in lines_) + 0.2 * D._usual(cut)[-1]
                    over_[True].append(D.live_shape(bent, flat, vars(m), rec) == {**alone, "crossed": alone["crossed"] or not beside(spot)})
            for theirs in (False, True):
                spots = [n for n in range(since + 1, at) if (ids[n] == ids[at - 1]) == theirs and ids[n] > 0]
                if spots:
                    held_ = flat.copy()
                    held_.iloc[spots[len(spots) // 2]] = 1.0
                    got = D.live_shape(cut, held_, vars(m), rec)
                    (gone_ if theirs else kept_).append(got is None if theirs else got == {**alone, "others": True})
    t(f"{name}: an entry on another line meanwhile → still on theirs, and marked; on the same one → not open; none at all → not marked", len(kept_) >= 5 and len(gone_) >= 5 and all(kept_) and all(gone_) and not any(none_),
      (len(kept_), kept_.count(False), len(gone_), gone_.count(False), none_.count(True)))
    if over_[True]:
        t(f"{name}: price closed past the drawn line in between → still on theirs, and marked; never past it → not marked", min(map(len, over_.values())) >= 5 and all(over_[True] + over_[False]), {q: (len(v), v.count(False)) for q, v in over_.items()})
# a rule that waits for price at the line: price there after the drawing is told, price away from it is not
c, away_, there_ = {"SIDE": "low", "ENTRY": "bounce", **KINDS["rising line, bounce"][0]}, [], []
for raw in bars:
    m = strategy(**c)
    whole_df = m._add_indicators(raw)
    whole_pos = m.compute_signals(whole_df)
    signs = np.sign(whole_pos.to_numpy())
    for at in np.flatnonzero((signs != 0) & (signs != np.append(0, signs[:-1]))):
        shape, cut = D.entry_shapes(whole_df.iloc[:at + 1], whole_pos.iloc[:at + 1], vars(m))[-1], whole_df.iloc[:at]
        turn = shape["turns"][-1][0]
        rec = note_of(c, [bar(i, D._on([shape["lines"][0][0], shape["lines"][0][-1]], i)) for i in (shape["turns"][0][0], turn)], last=str(raw.index[turn + 1]))
        got = D.live_shape(cut, whole_pos.iloc[:at] * 0, vars(m), rec)
        if not got or at - turn < 8:
            continue
        line_ = lambda n: D._on([got["lines"][0][0], got["lines"][0][-1]], n)
        away_.append(got["crossed"] == any(raw["Low"].iloc[n] <= line_(n) for n in range(turn + 4, at)))
        bent = cut.copy()
        bent.iloc[at - 2, bent.columns.get_loc("Low")] = line_(at - 2) - 1e-9 * line_(at - 2)
        again = D.live_shape(bent, whole_pos.iloc[:at] * 0, vars(m), rec)
        if again:                                # a low there may be a new turn, and another line
            there_.append(again["crossed"])
t("a rule that waits for price at the line: marked when price was there after the last turn, not before", len(away_) >= 5 and len(there_) >= 5 and all(away_ + there_), (len(away_), away_.count(False), len(there_), there_.count(False)))
# the rule had their figure, got no entry on it and has left it: found at its last bar. Not where it got in, nor for a rule that is not like theirs
for name in ("falling line, break", "rising line, bounce", "level", "channel, break", "ascending triangle", "double bottom"):
    c, had, not_, in_time, far_, newer_, near_ = {"SIDE": "high", "ENTRY": "break", **KINDS[name][0]}, [], [], [], [], [], []
    for raw in bars:
        m = strategy(**c)
        whole_df = m._add_indicators(raw)
        whole_pos = m.compute_signals(whole_df)
        ids, signs = whole_df["LINE_ID"].to_numpy(), np.sign(whole_pos.to_numpy())
        into = np.flatnonzero((signs != 0) & (signs != np.append(0, signs[:-1])))
        stood = [n for n in np.flatnonzero((ids[:-1] > 0) & (ids[:-1] != ids[1:])) if n > 400]
        for at in stood[::max(1, len(stood) // 25)]:
            fake = whole_pos.iloc[:at + 1] * 0.0
            fake.iloc[-1] = 1.0
            shape = (D.entry_shapes(whole_df.iloc[:at + 1], fake, vars(m)) or [None])[0]
            if not shape:
                continue
            rec = note_of(c, drawn_on(shape, c, None if c["KIND"] in ("level", *D.SHAPES) else (shape["turns"][0][0], shape["turns"][-1][0]), index=raw.index[:at + 1]), last=str(raw.index[at]))
            which, got = D.theirs(whole_df, whole_pos, vars(m), rec)
            if which != "past":
                continue
            same = lambda n: ids[n] == ids[got["at"]]
            had.append(not any(same(n) for n in into) and not same(min(got["at"] + 1, len(ids) - 1)) and got["at"] < len(ids) - 1)
            then = D.past_shape(whole_df.iloc[:got["at"] + 2], whole_pos.iloc[:got["at"] + 2], vars(m), rec)
            in_time.append(then == {k: got[k] for k in then} and set(got) - set(then) == {"newer", "near"})
            newer_.append(got["newer"] == bool((ids[got["at"] + 1:] > 0).any()))
            # with no line at all after it, and with an entry in the 12 bars after it on the same line as it is, or moved far off
            gone_ = whole_df.copy()
            gone_.iloc[got["at"] + 1:, gone_.columns.get_indexer(["LINE", "LINE_ID"])] = [np.nan, 0]
            newer_.append(D.theirs(gone_, whole_pos.iloc[:got["at"] + 1].reindex(whole_df.index).fillna(0.0), vars(m), rec)[1]["newer"] is False)
            moved_ = lambda by, on_: [{"at": got["at"] + on_, "lines": [[(i, v + by) for i, v in w] for w in shape["lines"]], "turns": [(i - 100 * bool(by), v and v + by) for i, v in shape["turns"]]}]
            near_.append([D._near_theirs(whole_df, vars(m), rec, got, moved_(by, on_)) for by, on_ in ((0.0, 1), (0.0, D.PAST_TAIL), (0.0, D.PAST_TAIL + 1), (0.5 * float(raw["Close"].iloc[got["at"]]), 1))])
            not_.append(D.theirs(whole_df, whole_pos, vars(m), {**rec, "like": "far"}) == (None, None))
            far_.append(D.past_shape(whole_df, whole_pos, vars(m), {**rec, "points": [{**p, "price": p["price"] * 1.5} for p in rec["points"]]}) != got)
    t(f"{name}, left without an entry: the last bar the rule had it, as it was known then; none of its entries is on it; a rule not like the drawing has none", len(had) >= 5 and all(had + not_ + in_time + far_), (len(had), had.count(False), not_.count(False), in_time.count(False), far_.count(False)))
    t(f"{name}: …whether the rule has had another line since is known, and none is said to when there is none", all(newer_), (len(newer_), newer_.count(False)))
    t(f"{name}: …an entry on almost the same line, up to the last bar the chart shows, is told from one on another", all(q == [True, True, False, False] for q in near_), [q for q in near_ if q != [True, True, False, False]][:4])
H4 = 14400
candles_ = [[n * H4, 1, 1, 1, 1, None] for n in range(1, 101)]
say = lambda at=50, first=1, fills=(21, 51), interval="4h", old=20, **mark: R._chart_opens_on([{"at": old * H4}, {"at": at * H4, **mark}], [{"ts": n * H4} for n in fills], candles_[first - 1:], interval)
BACK = "價格還沒再碰到你畫的線，所以還沒有進場。\n  Price hasn't come back to the line you drew yet, so there's no entry there."
ZH, EN = "你畫的這一段還沒突破，所以還沒有進場。", "The pattern you drew hasn't broken out yet, so there's no entry there."
t("backtest output: the sentence only while the figure is open and waits for a break", ZH in say(live="break") and EN in say(live="break") and "還沒跌破" in say(live="break down") and all("你畫的" not in q for q in (say(own=True), say())) and all(BACK in q and "word for word" in q and "還沒突破" not in q and "broken out" not in q for q in (say(live="bounce"), say(live="bounce down")))
  and "never say this one is theirs, nor that theirs has not broken out" in say())
t("…not when it got in on another line meanwhile, or holds a position: the chart shows that entry", all("你畫的" not in q and "drew hasn't" not in q and "opens on the stretch the user drew" in q and "on other lines of the rule" in q for q in (say(live=w, others=True) for w in ("break", "break down", "bounce"))), say(live="break", others=True))
t("…nor when price closed past the line in between: the agent gets the facts", all("你畫的" not in q and "drew hasn't" not in q and ("was at" if "was at" in q else "closed past") + " their line in between" in q and "is not broken yet" not in q for q in (say(live=w, crossed=True, **more) for w in ("break", "break down", "bounce") for more in ({}, {"others": True})))
  and "other lines" not in say(live="break", crossed=True) and "other lines" in say(live="break", crossed=True, others=True), say(live="break", crossed=True))
local = lambda n: time.strftime("%Y-%m-%d %H:%M", time.localtime(n * H4))
t("…by when it was filled, in local time; a daily one by its date alone", f"filled {local(51)} (UTC" in say(own=True) and f"filled {local(51)} (UTC" in say() and "filled 1970-01-09." in say(own=True, interval="1d"), say(own=True, interval="1d"))
LEFT = "規則用過你畫的這一段，但沒有照它進場，後來換成新的了。"
HALF, HALF_EN = "規則用過你畫的這一段，但沒有照它進場。", "The rule had the pattern you drew, but never entered on it."
left_ = {(w, k): say(live=w, past=True, newer=True, **{q: True for q in k}) for w in ("break", "break down", "bounce") for k in ((), ("others",), ("crossed",), ("others", "crossed"))}
t("…the one it had and left: up to its own bar, one sentence, never that it is still open; price got there while it may have been in another trade → the facts alone",
  all(f"opens on the stretch the user drew, up to {local(50)}" in q and "還沒" not in q and "yet" not in q and (LEFT in q) == (len(k) < 2) for (_, k), q in left_.items()), left_)
none_since = {k: say(live="break", past=True, **{q: True for q in k}) for k in ((), ("others",), ("crossed",), ("others", "crossed"))}
t("…no line since: never that it went on to a newer one, to the user or the agent", all("換成新的" not in q and "newer" not in q and (HALF in q and HALF_EN in q) == (len(k) < 2) for k, q in none_since.items()), none_since)
near_ = [say(live="break", past=True, near=True, **{q: True for q in k}) for k in ((), ("newer",), ("others", "newer"), ("others", "crossed", "newer"))]
t("…it got in on almost the same line: nothing to say, and the agent is told why", all("沒有照它進場" not in q and "never entered" not in q and "THE REPLY SAYS" not in q and "never say that it did not get in there" in q for q in near_), near_)
twice_ = R._chart_opens_on([{"at": 20 * H4}, {"at": 50 * H4, "live": "break", "past": True, "newer": True}], [{"ts": 21 * H4}], candles_, "4h", True)
t("…the reply opened with the other line: not said again at its end", HALF in twice_ and HALF_EN in twice_ and "後來換成" not in twice_, twice_)
t("…a box, a rectangle or a Fibonacci is no line: said without one", all("你畫的線" not in say(live="bounce", of=q) and "price" in say(live="bounce", of=q).lower() for q in ("box", "zone", "fib")) and BACK in say(live="bounce", of="trend"))
older = say(old=60, at=10, fills=(11, 61), first=30, own=True)
t("…only what the chart holds: an entry of theirs before its first bar → the latest one, and says why; one on the last bar is not filled yet", "opens on the latest entry, filled " + local(61) in older and "earlier than what the chart holds" in older and "你畫的" not in older
  and "not filled yet" in say(at=100, fills=(21,), own=True) and "opens on the latest entry" in say(at=10, first=30, fills=(21, 51), old=50, live="break"), older)
none_ = {w: R._chart_opens_on([{"at": 1, "live": w}], [], candles_, "4h") for w in ("break", "break down", "bounce down", None)}
t("…no trades: no chart to speak of, what is still open is said all the same", all("no trade chart" in q and "opens on" not in q for q in none_.values()) and ZH in none_["break"] and "還沒跌破" in none_["break down"] and BACK in none_["bounce down"] and "你畫的" not in none_[None] and R._chart_opens_on([], [{"ts": H4}], candles_, "4h") is not None, none_)

# marks: a stroke over the bar of each entry signal, theirs over the bar they marked
raw_ = bars[0].iloc[:600]
held = lambda *spans: pd.Series([1.0 if any(a <= n < b for a, b in spans) else 0.0 for n in range(600)], index=raw_.index)
def mark_at(*at_, pos_, plot=None, df_=raw_):
    kept_noted = D.noted
    try:
        D.noted = lambda _: {"kind": "mark", "points": [{"time": str(raw_.index[i]), "price": 1.0, "bars_ahead": 0} for i in at_]}
        got = R._entry_shapes({"DRAWING": "0123456789"}, raw_, pos_)
        return got, R._build_panes(plot, df_, shapes=got, figure=R._figure_name({"DRAWING": "0123456789"}))
    finally:
        D.noted = kept_noted
at_ = lambda i: int(raw_.index[i].timestamp())
got_, panes_ = mark_at(300, pos_=held((100, 110), (299, 300), (301, 320), (400, 420)))
t("marks: one stroke per entry, on its signal's bar; at the bar they marked one entry is theirs, two as near: the earlier", [q["at"] for q in got_] == [at_(i) for i in (100, 299, 301, 400)] and [q["lines"][0][0][0] for q in got_] == [at_(i) for i in (100, 300, 301, 400)]
  and [bool(q.get("own")) for q in got_] == [False, True, False, False] and not any("live" in q for q in got_), got_)
t("…each stroke covers its bar, high to low", all(q["lines"][0][0][1] >= raw_["High"].iloc[i] > raw_["Low"].iloc[i] >= q["lines"][0][1][1] for q, i in zip(got_, (100, 300, 301, 400))))
t("…a pane of its own, one point so that nothing draws a line of it, with and without the strategy's own", len(panes_) == 1 and len(panes_[0]["points"]) == 1 and panes_[0]["figure"] == "mark" and panes_[0]["shapes"] == got_
  and [p["name"] for p in mark_at(300, pos_=held((299, 310)), plot={"MA": ("Close", {"overlay": True})})[1]] == ["MA", "Marked bars"] and len(mark_at(300, pos_=held((299, 310)), plot={str(n): ("Close", {}) for n in range(4)})[1]) == 4)
miss_, in_ = mark_at(200, 300, pos_=held((100, 110)))[0], mark_at(300, pos_=held((290, 310)))[0]
t("…no entry there: their newest mark comes last; held from an earlier entry is said", miss_[-1]["at"] == at_(300) and miss_[-1]["live"] == "mark" and "others" not in miss_[-1] and in_[-1].get("others") is True, (miss_[-1], in_[-1]))
down_ = mark_at(200, pos_=-held((100, 110)))[0]
t("…a rule that only sells short: said, for the chart to write the name over the bar; one that does both is as a long one", down_[-1]["live"] == "mark down" and mark_at(200, pos_=held((100, 110)) - held((120, 130)))[0][-1]["live"] == "mark" and "opens on the bar the user marked" in R._chart_opens_on(down_, [{"ts": at_(101)}], R._build_candles(raw_), "4h"), down_[-1])
t("…bars before the ones kept are left out; none left → no pane; every other strategy as before", mark_at(300, pos_=held((100, 110), (299, 310)), df_=raw_.iloc[250:])[1][0]["shapes"][0]["at"] == at_(299) and mark_at(300, pos_=held((299, 310)), df_=raw_.iloc[400:])[1] == [] and R._build_panes(None, raw_) == [])
trades_, c_ = [{"ts": at_(i)} for i in (101, 300, 302, 401)], R._build_candles(raw_)
says_ = [R._chart_opens_on(q, trades_, c_, "4h") for q in (got_, miss_, in_)]
zero_ = R._chart_opens_on(miss_, [], c_, "4h")
t("…no trades at all: no chart to speak of, nothing about a figure the rule has", "no trade chart" in zero_ and "has the figure" not in zero_ and "did not get in there" in zero_, zero_)
t("…what the chart opens on, in words: their bar, with the entry there or without; no sentence of its own for the reply", all("opens on the bar the user marked" in q and "THE REPLY SAYS THIS TOO" not in q for q in says_) and "the rule's entry there, filled" in says_[0] and "did not get in there." in says_[1] and "in a trade from an earlier entry" in says_[2], says_)

line_ = R._for_the_reply(-63.81, 55.99, "2021-01-04", "2026-12-28", 250), R._for_the_reply(5.4, -0.2, "2021-01-04", "2026-12-28", 12)
t("for the reply: whole percents, both dates; how many trades only when there are few", "2021/1/4 to 2026/12/28, lost 64%, buy-and-hold made 56%;" in line_[0] and "250" not in line_[0] and "." not in line_[0].split(";")[0] and "made 5%" in line_[1] and "lost 0%" not in line_[1] and '"only 12 round trips"' in line_[1] and "照你標記的位置測" in R._for_the_reply(5, 4, "2021-01-04", "2026-12-28", 40, True) and "標記的位置" not in line_[0], line_)
tail_ = re.findall(r"(?m)^  const PAST_TAIL = (\d+);", open(os.path.join(ROOT, "shell", "renderer", "report-trades.js"), encoding="utf-8").read())
t("the bars shown after a figure the rule left: as many here as in the chart", tail_ == [str(D.PAST_TAIL)], (tail_, D.PAST_TAIL))
later_ = R._for_the_reply(5, 4, "2021-01-04", "2026-12-28", 40, later=True)
t("for the reply: a version made after the drawn one goes by the guide's own part, which has the Sharpe", "After Iterating" in later_ and "After Iterating" not in line_[0] and "After *Iterating*" in open(os.path.join(ROOT, "references", "drawn-lines.md"), encoding="utf-8").read(), later_)
out, keep = Path(tempfile.mkdtemp(prefix="drawn-chart-")), R.CHART_CHUNK_BARS
try:
    R.CHART_CHUNK_BARS = 700
    man = R._write_chart_dir(out, df, R._build_candles(df, max_count=None), R._build_panes(m.PLOT_SERIES, df, max_points=None, shapes=shapes), [], "X", "4h")
    got = [json.loads((out / "chart" / f"chunk-{q['id']}.json").read_text())["panes"][0]["shapes"] for q in man["chunks"]]
    t("chart/: each piece carries the entries of its own bars, none twice, none lost", len(got) > 2 and [g for part in got for g in part] == shapes, [len(g) for g in got])
finally:
    R.CHART_CHUNK_BARS = keep
    shutil.rmtree(out)
print("ok" if not bad else "FAILED", bad)
sys.exit(1 if bad else 0)
