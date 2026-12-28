"""A drawing read while a bar is still open is matched on the bars the backtest will have: the closed ones.

Fetchers drop the open bar for a strategy (`lib.data.closed_bars_only`), not for an agent that reads a drawing. Settings chosen
with a swing only that bar confirms draw another figure in the backtest. Every kind of drawing, its last turn 1 to 5 bars before
the open one, that bar just opened and about to close.

    python3 tests/check_drawings_open_bar.py
"""
import contextlib
import io
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from _drawings_made import LINES, MARKETS, SHAPES, Gen
from lib import drawings as D
from lib import notify as LN

N = 40                      # drawings of each kind
bad, clock = 0, D._now


def t(name, ok, got=None):
    global bad
    bad += not ok
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else f"  got: {got!r}"), flush=True)


def on(idx, places, last):
    """Points as they are read off a chart whose newest bar is `last`."""
    return [{"time": str(idx[min(i, last)]), "price": v, "bars_ahead": max(0, i - last)} for i, v in places]


plain = lambda c: (c["use"], c["like"], c["k"], c["drawn_at"], c["why"])
bites = 0
for kind in LINES + SHAPES:
    rng, made, tries, wrong, gone, lost = np.random.default_rng([11, sum(map(ord, kind))]), 0, 0, [], [], []
    gens = [Gen(df, rng, hand) for name, df in MARKETS.items() if "USDT" in name for hand in ("careful", "sloppy")]
    while made < N and tries < 60 * N:
        tries += 1
        g = gens[tries % len(gens)]
        got = g.make(kind)
        if got is None:
            continue
        d, m = got
        idx, shut = D._naive(g.df), m["last"] + made % 5       # the last closed bar: the turn is 1 to 5 bars before the open one
        if shut + 1 >= len(idx) or shut < 300:
            continue
        made += 1
        step, places = pd.Series(idx[shut - 98:shut + 2]).diff().median(), D._positions(idx, d["points"])
        if kind != "level" and made % 2:                       # an end drawn to the open bar itself
            at = max(range(len(places)), key=lambda n: places[n][0])
            places[at] = (shut + 1, places[at][1]) if all(i < shut + 1 for n, (i, _) in enumerate(places) if n != at) else places[at]
        full = g.df.iloc[:shut + 2]
        fresh = full.copy()
        fresh.iloc[-1, [fresh.columns.get_loc(c) for c in ("Open", "High", "Low", "Close")]] = full["Close"].iloc[-2]
        d = dict(d, symbol="BINANCE:BTCUSDT")
        D._now = lambda: idx[shut + 1] + step - pd.Timedelta(seconds=30)
        want = plain(D.calibrate(full.iloc[:-1], dict(d, points=on(idx, places, shut))))
        for bars, now in ((fresh, idx[shut + 1] + pd.Timedelta(seconds=5)), (full, idx[shut + 1] + step - pd.Timedelta(seconds=30)), (full, idx[shut + 1] + step + pd.Timedelta(seconds=30))):
            D._now = lambda now=now: now
            read = dict(d, points=on(idx, places, shut + 1))
            c = D.calibrate(bars, read)
            if plain(c) != want:
                wrong.append((plain(c), want))
            if c["why"] != want[4] or c["why"] == "anchor_outside_data" and min(i for i, _ in places) <= shut or not c["use"] and want[0]:
                gone.append(c["why"])
            if c["like"] == "same" and c["k"] and not D.redraws(bars.iloc[:-1], c, c["use"]["SWING_K"], c["use"]["LOOKBACK"]):
                lost.append(c["use"])
        D._now = lambda: idx[shut + 1] + 3 * step                      # that bar has closed: it counts
        bites += plain(D.calibrate(full, read)) != want
    t(f"{kind}: the same settings as from the closed bars, whatever the open one shows", made == N and not wrong, (made, len(wrong), wrong[:1]))
    t(f"{kind}: an end on the open bar is read, not lost", not gone, gone[:3])
    t(f"{kind}: called the same → the closed bars have it", not lost, lost[:2])
t("…and it matters: counted as a closed one, that bar gives other settings", bites >= 20, bites)

# price may end a triangle before its last turn is known: settings that only ever know it dead give a backtest without it
rng, seen, dead = np.random.default_rng(5), 0, []
gens = [Gen(df, rng, hand) for name, df in MARKETS.items() if "USDT" in name for hand in ("careful", "sloppy")]
for tries in range(6000):
    got = gens[tries % len(gens)].make(("triangle", "triangle_turns")[tries % 2])
    if got is None:
        continue
    df = gens[tries % len(gens)].df.iloc[:got[1]["last"] + 4 + tries % 4]
    c = D.calibrate(df, got[0])
    if c["like"] == "same":
        seen += 1
        dead += [] if D._held(df, c, c["use"]["SWING_K"], c["use"]["LOOKBACK"]) else [tries]
    if seen == 250:
        break
t("triangle: called the same → the rule has it while it stands, 97 in 100 (88 when that was not looked at)", seen == 250 and len(dead) <= 7, (seen, len(dead)))

df = MARKETS["BTCUSDT 4h"].iloc[-400:]
idx = D._naive(df)
step = pd.Series(idx[-100:]).diff().median()
line = {"tool": "picture", "kind": "trend", "symbol": "BINANCE:BTCUSDT", "interval": None, "points": on(idx, [(300, 1.0), (399, 2.0)], 399)}
D._now = lambda: idx[-1] + step / 2
bars, cut = D._as_tested(df, line)
t("the end on the open bar is one bar past the last closed one", len(bars) == 399 and cut["points"][1] == {"time": str(idx[398]), "price": 2.0, "bars_ahead": 1} and cut["points"][0] == line["points"][0], cut["points"])
t("done twice it is the same", D._as_tested(bars, cut)[1]["points"] == cut["points"] and len(D._as_tested(bars, cut)[0]) == 399)
LN.report_photo_web, D.show, notes, note = (lambda *a, **k: None), (lambda *a, **k: "x.png"), [], D._note_down
D._note_down = lambda bars, d, found, *a, **k: notes.append((len(bars), d["points"], found["use"])) or "DRAWING"
whole = {"tool": "picture", "kind": "trend", "symbol": "BINANCE:BTCUSDT", "interval": None,
         "points": on(idx, [(a, float(df["High"].iloc[a])) for a in (340, 399)], 399)}
for late in (5, 59, 61, step.total_seconds() - 5):
    D._now = lambda: idx[-1] + pd.Timedelta(seconds=late)
    with contextlib.redirect_stdout(io.StringIO()):
        D.tell(df, whole, said="long break")
    D._now = lambda: idx[-1] + step / 2
    t(f"tell, {late:g} s into a bar: that one bar is left out, once, for all of it", notes[-1][0] == 399 and notes[-1][1][1]["bars_ahead"] == 1 and notes[-1][1][1]["time"] == str(idx[398])
      and notes[-1][2] == D.calibrate(df.iloc[:-1], dict(whole, points=on(idx, [(a, float(df["High"].iloc[a])) for a in (340, 399)], 398)), said="long break")["use"], notes[-1])
D._note_down = note
D._now = lambda: idx[-1] + step / 2
mark = D._as_tested(df, dict(line, kind="mark"))[1]["points"][1]
t("a place marked on the open bar is on the last closed one", mark == {"time": str(idx[398]), "price": 2.0, "bars_ahead": 0}, mark)
far = D._as_tested(df, dict(line, points=[line["points"][0], {"time": str(idx[-1] + 50 * step), "price": 2.0, "bars_ahead": 0}]))[1]["points"][1]
t("a time long after these bars is still one", far["time"] == str(idx[-1] + 50 * step), far)
name = D._name(line)
D._now = lambda: idx[-1] + 2 * step
t("the same drawing keeps its name when the bar has closed", name == D._name(cut) == D._name(D._as_tested(df, line)[1]))
D._now = lambda: idx[-1] + step / 2
for symbol, kept in (("TWSE:2330", 400), ("TAIFEX:TXF1!", 400), ("NASDAQ:AAPL", 400 if not (idx.dayofweek == 6).any() else 399), (None, 400)):
    t(f"{symbol}: bars that pause come closed, nothing is cut", len(D._as_tested(df, dict(line, symbol=symbol))[0]) == kept)
D._now = clock
print("ok" if not bad else "FAILED", bad)
sys.exit(1 if bad else 0)
