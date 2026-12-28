"""lib/drawings.py `question` and `tell`: when is the user asked before a test, and does a test always follow.

  - drawings with one meaning are tested at once, drawings with two are asked about: written out one by one, and made up by
    the hundred (tests/_drawings_made.py), with the share of each kind of mistake printed and bounded
  - two questions at most; 「你決定」, none of the buttons, no answer read: each leads to a test the comparison accepts
  - a test the other way round than the user said only when they pick it; no short is offered where there is none
  - every word shown fits its button and reads as a sentence, in both languages

Run: cd blave-agent && .venv/bin/python tests/check_drawings_ask.py            (ASK_N=200: more of each kind)
"""
import collections
import contextlib
import io
import itertools
import os
import re
import sys
import tempfile

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from _drawings_made import LINES, MARKETS, SHAPES, Gen, zigzag
import lib.notify as LN
from lib import drawings as D

N = int(os.environ.get("ASK_N", 40))
PERP, STOCK = "BINANCE:BTCUSDT.P", "TWSE:2330"
TMP = tempfile.TemporaryDirectory(prefix="drawings-ask-")
D.DRAWN_DIR = os.path.join(TMP.name, "drawings")
D.show, LN.report_photo_web = (lambda *a, **k: None), (lambda *a, **k: None)
bad, seen = 0, {}


def t(name, ok, got=None):
    global bad
    bad += not ok
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else f"  got: {got!r}"), flush=True)


def ask(df, d, said="", asked=""):
    q = D.question(df, d, said, asked)
    if q["ask"]:
        seen[q["case"], d["kind"], tuple(o["zh"] for o in q["options"])] = q
    return q


# ── written out ───────────────────────────────────────────────────────────────
def path(*corners):
    """Bars that go from corner to corner, one unit high."""
    at, v = zip(*corners)
    c = np.interp(np.arange(at[-1] + 1), at, v)
    return pd.DataFrame({"Open": c, "High": c + 0.5, "Low": c - 0.5, "Close": c, "Volume": 1.0}, index=pd.date_range("2024-01-01", periods=len(c), freq="4h"))


def drew(df, kind, *pts, symbol=PERP, **more):
    last = len(df) - 1
    return {"kind": kind, "symbol": symbol, "interval": "4h", "tool": "x", "points": [{"time": str(df.index[min(i, last)]), "price": float(p), "bars_ahead": max(0, i - last)} for i, p in pts], **more}


run = ((0, 100), (40, 118), (60, 104), (80, 116), (100, 106), (120, 114), (140, 108))
under = path(*run, (150, 110))                                    # falling highs 118, 116, 114; rising lows 104, 106, 108; now 110
high, low = [(40, 118.5), (120, 114.5)], [(60, 103.5), (140, 107.5)]
flat = path((0, 100), (30, 120), (60, 100), (90, 120), (120, 100), (150, 120), (180, 100), (200, 110))
at_top = path((0, 100), (30, 120), (60, 100), (90, 120), (120, 104), (150, 120))
falls = path((0, 130), (40, 122), (60, 126), (100, 114), (120, 118), (160, 106), (180, 110), (190, 107))
over = path((0, 130), (40, 122), (60, 126), (100, 114), (120, 118), (160, 106), (190, 122))
tri = path((0, 90), (30, 120), (60, 90), (90, 112), (120, 98), (135, 104))
desc = path((0, 90), (30, 120), (60, 90), (90, 108), (120, 90), (132, 97))
asc = path((0, 95), (30, 120), (60, 92), (90, 120), (120, 106), (132, 112))
wedge = path((0, 95), (30, 110), (60, 98), (90, 118), (120, 111), (132, 114))
twice = path((0, 130), (30, 100), (50, 112), (70, 100), (100, 118))
top2 = path((0, 80), (30, 110), (50, 98), (70, 110), (100, 92))
back_forth = path((0, 100), (12, 110), (24, 96), (36, 108), (48, 95), (60, 109), (72, 94), (84, 107), (96, 95), (108, 98.5))      # through 102 again and again, now a little under it
gone_by = path((0, 100), (12, 110), (24, 96), (36, 108), (48, 95), (60, 109), (72, 94), (84, 107), (96, 95), (108, 96), (120, 80))      # …and then far under it
line = lambda df, pts, **k: drew(df, "trend", *pts, **k)
TRI = lambda df, up, lo, **k: drew(df, "triangle", *up, *lo, **k)
sym, dsc = TRI(tri, [(30, 120.5), (90, 112.5)], [(60, 89.5), (120, 97.5)]), TRI(desc, [(30, 120.5), (90, 108.5)], [(60, 89.5), (120, 89.5)])
up_, fall_ = TRI(asc, [(30, 120.5), (90, 120.5)], [(60, 91.5), (120, 105.5)]), line(falls, [(60, 126.5), (180, 110.5)])
bottom, top_ = drew(twice, "double", (30, 99.5), (50, 112.5), (70, 99.5)), drew(top2, "double", (30, 110.5), (50, 97.5), (70, 110.5))
long_box, short_box = drew(over, "box", (184, 118.8), (184, 112), (184, 130)), drew(falls, "box", (135, 113.3), (135, 119), (135, 100))
away = line(under, [(40, 120), (120, 124)])
mid_box = drew(under, "box", (110, 110), (110, 104), (110, 122))
rose, fell = path((0, 104), (30, 90), (60, 120), (75, 108)), path((0, 106), (30, 120), (60, 90), (75, 102))
fib_up, fib_down = drew(rose, "fib", (30, 89.5), (60, 120.5)), drew(fell, "fib", (30, 120.5), (60, 89.5))
box_, lvl = drew(flat, "zone", (30, 119), (180, 101)), drew(at_top, "level", (30, 120.3))

UNCLEAR = [("words", "words_side", falls, fall_, "support"), ("words", "words_side", falls, fall_, "long bounce"), ("words", "words_side", under, drew(under, "level", (60, 104)), "resistance"),
           ("words", "words_side", under, drew(under, "level", (40, 118)), "support"), ("words", "words_side", under, line(under, low), "resistance"), ("words", "words_side", under, line(under, low), "long break"),
           ("words", "words_dir", falls, fall_, "rising"), ("words", "words_dir", under, line(under, low), "falling break"),
           ("words", "words_box", over, long_box, "short"), ("words", "words_box", falls, short_box, "long"), ("words", "words_figure", twice, bottom, "short"), ("words", "words_figure", top2, top_, "long"),
           ("way", "triangle", tri, sym, ""), ("way", "triangle", tri, sym, "break"), ("way", "triangle", desc, dsc, ""), ("way", "zone", flat, box_, ""), ("way", "zone", flat, box_, "long"),
           ("way", "level", at_top, lvl, ""), ("way", "level", at_top, lvl, "short"), ("way", "level", at_top, line(at_top, [(30, 120.3), (149, 120.2)]), ""),
           ("way", "channel", flat, drew(flat, "channel", (30, 120.5), (150, 120.5), (60, 99.5), (180, 99.5)), ""), ("way", "through", flat, line(flat, [(10, 109), (190, 111)]), ""),
           ("way", "box", under, mid_box, ""), ("unlike", "unlike", under, away, ""), ("unlike", "unlike", under, away, "long break"),
           ("unlike", "unlike", twice, drew(twice, "double", (30, 109), (50, 112.5), (70, 95)), ""),
           ("way", "through", back_forth, drew(back_forth, "level", (30, 102)), ""), ("words", "words_side", gone_by, drew(gone_by, "level", (30, 102)), "support"), ("way", "through_zone", back_forth, drew(back_forth, "zone", (30, 101), (100, 103)), "long"),
           ("words", "words_side", falls, dict(fall_, symbol=STOCK), "short break"), ("words", "words_side", under, dict(line(under, low), symbol=STOCK), "short bounce"),
           ("words", "words_side", falls, dict(fall_, symbol=STOCK), "support"), ("way", "triangle", tri, dict(sym, symbol="NASDAQ:AAPL"), ""),
           ("words", "words_figure_fib", rose, fib_up, "short"), ("words", "words_dir_fib", rose, fib_up, "falling"), ("words", "words_dir_fib", fell, fib_down, "rising bounce"), ("words", "words_dir_fib", fell, dict(fib_down, symbol=STOCK), "rising")]
CLEAR = [(falls, fall_, ""), (falls, fall_, "long break"), (falls, fall_, "resistance falling"), (falls, fall_, "long retest"), (under, line(under, low), ""), (under, line(under, low), "support rising"),
         (under, line(under, low), "long bounce"), (under, line(under, low), "long retest"), (under, drew(under, "level", (40, 118)), "resistance"), (under, drew(under, "level", (40, 118)), ""),
         (at_top, lvl, "break"), (at_top, lvl, "support"), (flat, box_, "bounce"), (flat, drew(flat, "channel", (30, 120.5), (150, 120.5), (60, 99.5), (180, 99.5)), "break"),
         (asc, up_, ""), (tri, sym, "short"), (tri, sym, "long break"), (twice, bottom, ""), (twice, bottom, "long"), (top2, top_, ""), (top2, top_, "short break"),
         (back_forth, drew(back_forth, "level", (30, 102)), "resistance"), (back_forth, drew(back_forth, "level", (30, 102)), "support bounce"),
         (over, long_box, ""), (over, long_box, "long"), (falls, short_box, "short"), (under, mid_box, "break"),
         (rose, fib_up, ""), (rose, fib_up, "rising"), (rose, fib_up, "long falling"), (fell, fib_down, "falling"), (fell, fib_down, "short rising")]
for n, (key, case, df, d, said) in enumerate(UNCLEAR):
    q = ask(df, d, said)
    t(f"unclear {n + 1}: {case}, {d['kind']}, said {said!r} → asked", (q["ask"], q["case"]) == (key, case), (q["ask"], q["case"], q["zh"]))
for n, (df, d, said) in enumerate(CLEAR):
    q = ask(df, d, said)
    t(f"clear {n + 1}: {d['kind']}, said {said!r} → tested, nothing to add", q["ask"] is None and not q["notes"], (q["ask"], q["case"], q["zh"], q["notes"]))
t("a line through price, called a resistance: not that question again", ask(flat, line(flat, [(10, 109), (190, 111)]), "resistance break")["ask"] != "way")
t("at least 20 unclear ones", len(UNCLEAR) >= 20)

# ── the answers ───────────────────────────────────────────────────────────────
q = ask(falls, fall_, "support")
t("a sloped line read over price: the side they said is offered only when a line of that side can be drawn there", [o["said"] for o in q["options"]] == ["break resistance", None], q["options"])
t("…and is no default: it is not what they said", q["default"] is None, q)
for df, d, said, mine in ((falls, fall_, "rising", "falling"), (asc, line(asc, [(60, 91.5), (120, 105.5)]), "falling", "rising")):
    q = ask(df, d, said)
    t(f"a sloped line called {said} that is {mine}: no default either", q["case"] == "words_dir" and [bool(o["said"]) for o in q["options"]] == [True, False] and q["default"] is None and ask(df, d, q["options"][0]["said"], "words")["ask"] is None, q)
for df, d, said, mine in ((rose, fib_up, "falling", "rising"), (fell, fib_down, "rising", "falling")):
    q, down = ask(df, d, said), mine == "falling"
    t(f"a Fibonacci on the other move than said ({said}): asked once, no default, then tested as drawn; left to us → said", [o["said"] for o in q["options"]] == [mine, None] and q["default"] is None and (lambda z: (z["ask"], z["notes"]))(ask(df, d, mine, "words")) == (None, [])
      and D.calibrate(df, d, said=mine)["use"]["DOWN"] is down and ask(df, d, said, "words")["notes"][0][0] == f"你說的跟畫的不一樣，這次測的是這段{'下跌' if down else '上漲'}。" and ask(df, d, said, "decide")["notes"][0][0].startswith("你讓我決定"), q)
t("…said short as well: that is what is asked, and the move is not asked about after it", ask(rose, fib_up, "short falling")["case"] == "words_figure_fib" and (lambda z: (z["ask"], z["notes"]))(ask(rose, fib_up, "long falling", "words")) == (None, []))
q = ask(under, drew(under, "level", (40, 118)), "support")
t("a horizontal one: the side they said comes first, and is the default", [o["said"] for o in q["options"]] == ["bounce support", "break resistance", None] and q["default"] == 0, q["options"])
t("an old resistance price is over now, called a support: no contradiction, bought on the retest", (lambda q: q["ask"] is None and q["said"] == "retest")(ask(over, line(over, [(60, 126.5), (180, 110.5)]), "support")), ask(over, line(over, [(60, 126.5), (180, 110.5)]), "support"))
for df, d, said, mine in ((twice, bottom, "short", "long"), (top2, top_, "long", "short")):
    q = ask(df, d, said)
    t(f"said {said}, a figure that is {mine}: no default, and asked again when nothing was picked", q["default"] is None and [o["said"] for o in q["options"]] == [mine, None] and ask(df, d, said, "way unlike")["case"] == "words_figure", q)
    q = ask(df, d, said, "words")
    t("…said again: what do they mean, not the same question again", (q["ask"], q["case"], q["options"], q["default"], q["own"]) == ("words", "open", [], None, False) and q["zh"] == "那你想怎麼進場？一句話就好。", q)
    q = ask(df, d, said, "words open")
    t("…and again: no third question, and never the figure's own direction", (q["ask"], q["own"], q["said"]) == (None, True, said) and not q["notes"], q)
    t("…picked, or left to us → tested as drawn", ask(df, d, mine, "words")["ask"] is None and ask(df, d, said, "words decide")["said"] == mine and ask(df, d, said, "decide")["notes"])
for df, d, said in ((over, long_box, "short"), (falls, short_box, "long")):
    q = ask(df, d, said)
    use, own = D.calibrate(df, d, said=said)["use"], D.calibrate(df, d)["use"]
    t(f"a box the other way than said ({said}): theirs first and the default; turned over with the same two distances", q["default"] == 0 and q["options"][0]["said"] == said and use["DOWN"] is (said == "short") is not own["DOWN"] and use["OPTIONS"] == own["OPTIONS"], (q["options"], use, own))
    t("…once picked it is not asked, nor put down as open", (lambda q: (q["ask"], q["notes"]))(ask(df, d, said + " break", "words")) == (None, []), ask(df, d, said + " break", "words"))
q = ask(over, dict(long_box, symbol=STOCK), "short")
t("a stock, said short, a long box: what is left is the other way round, so no default", q["ask"] == "words" and q["default"] is None and [o["said"] for o in q["options"]] == ["long", None], q)
for d, df, said, left in ((dict(fall_, symbol=STOCK), falls, "short break", ["long break resistance", "long bounce support", None]), (dict(line(under, low), symbol=STOCK), under, "short bounce", ["long bounce support", "long break resistance", None])):
    q = ask(df, d, said)
    t(f"a stock, said {said}, a line that says something else: asked, only to buy and why, and nothing picked for them", [o["said"] for o in q["options"]] in (left, [left[0], None]) and q["default"] is None and q["zh"].startswith("台股和現貨在 Blave 只能做多。我讀到的線在價格")
      and "空" not in "".join(o["zh"] for o in q["options"]), q)
    t("…one of them picked → that is tested; left to us → the first of them, and it is said; kept to → what do they mean, then as they said", ask(df, d, left[0], "words")["ask"] is None and ask(df, d, said, "words decide")["said"] == left[0]
      and ask(df, d, said, "words decide")["notes"][0][0].startswith("你讓我決定") and ask(df, d, said, "words")["case"] == "open" and "short" in ask(df, d, said, "words open")["said"].split() and ask(df, d, said, "words open")["ask"] is None, ask(df, d, said, "words open"))
q = ask(tri, dict(sym, symbol="NASDAQ:AAPL"))
t("a US stock is traded on its perpetual: both ways are offered", [o["said"] for o in q["options"]] == ["long break", "short break"], q)
q = ask(back_forth, drew(back_forth, "level", (30, 102)))
t("a price gone through again and again: resistance or support, and neither answer is asked about again", [o["said"] for o in q["options"]] == ["break resistance", "bounce support"] and all(ask(back_forth, drew(back_forth, "level", (30, 102)), o["said"], "way")["ask"] is None for o in q["options"]), q)
far_ = drew(gone_by, "level", (30, 102))
t("…far under it now: called a support it is asked about, a resistance it is not; not again once that was answered; close by the word goes", ask(gone_by, far_, "resistance")["ask"] is None and all(ask(gone_by, far_, w, "way")["ask"] is None for w in ("support", "resistance"))
  and ask(back_forth, drew(back_forth, "level", (30, 102)), "support")["ask"] is None and all(ask(gone_by, far_, o["said"], "words")["ask"] is None for o in ask(gone_by, far_, "support")["options"] if o["said"]), ask(gone_by, far_, "support"))
q = ask(top2, dict(top_, symbol=STOCK), "long")
t("a stock, said long, a double top: an open question, no button", q["ask"] == "words" and q["options"] == [] and q["default"] is None and "你想什麼時候買" in q["zh"], q)
for d, df, lean in ((sym, tri, None), (dsc, desc, "下降三角形通常看跌。"), (TRI(wedge, [(30, 110.5), (90, 118.5)], [(60, 97.5), (120, 110.5)]), wedge, "上升楔形通常看跌。")):
    for spot in (dict(d, symbol=STOCK), d):
        q = ask(df, spot, "" if spot is not d else "spot")
        said = "".join(n[0] for n in q["notes"])
        t(f"a triangle where nothing can be sold short ({lean or 'no lean'}, {spot['symbol']}): tested upwards, and said so", q["ask"] is None and "long" in q["said"].split() and "做多" in said and (not lean or said.startswith(lean)), q)
t("…drawn on a perpetual the same ones are asked about", all(ask(df, d)["case"] == "triangle" for df, d in ((tri, sym), (desc, dsc))))
q = ask(tri, sym)
t("the way down picked → the bearish one is built", D.calibrate(tri, sym, said=q["options"][1]["said"])["use"]["DOWN"] is True and D.calibrate(tri, sym, said=q["options"][0]["said"])["use"]["DOWN"] is False)


def err(f):
    try:
        f()
    except ValueError:
        return True
    return False


t("the line it gets out on: nothing is asked about it, nothing added", (lambda q: (q["ask"], q["notes"]))(ask(at_top, lvl, "", "exit")) == (None, []))
t("words outside the lists are an error, never a guess", err(lambda: D.question(tri, sym, "breakout")) and err(lambda: D.question(tri, sym, "", "triangle")))

# ── `tell` over several turns ─────────────────────────────────────────────────
def tell(df, d, said="", asked=""):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        found = D.tell(df, d, said=said, asked=asked)
    return found, out.getvalue()


name = lambda out: (re.search(r'DRAWING = "(\w+)"', out) or [None, None])[1]
_, first = tell(tri, sym)
t("asked: the question, its buttons, what each answer leads to, and no DRAWING", "ASK: no strategy file" in first and "- 突破上緣就做多 / Go long on a break above" in first and 'said="long break", asked="way"' in first and 'asked="way decide"' in first and name(first) is None, first)
_, again = tell(tri, sym)
t("read again without an answer: the same question, never a default the user was not asked about", "ASK" in again and name(again) is None and D.noted(D._name(sym))["ask"] == "way", again)
_, answer = tell(tri, sym, said="long break")
t("an answer that went in without `asked`: tested, not asked again", "ASK" not in answer and name(answer), answer)
_, left = tell(at_top, lvl, asked="way decide")
rec, still = D.noted(name(left)), pd.Series(0.0, index=at_top.index)
own_ = {**D.RULE, **D.calibrate(at_top, lvl, said="break")["use"], "ENTRY": "retest"}
lined = at_top.assign(LINE=D.rule_lines(at_top, own_)[1]["line"])
t("what we settled is never put in the user's mouth: a later version is not told 「你說的是突破」, the first is still held to it", rec["said"] == "" and rec["held"] == "break" and not D.compare(lined, still, own_, rec, first=False)["say"]
  and any("`tell` printed break" in w for w in D.compare(lined, still, own_, rec)["refuse"]) and "你說的是突破" in D.compare(lined, still, own_, {**rec, "said": "break"}, first=False)["say"][0], (rec["said"], rec["held"]))
_, only = tell(at_top, dict(lvl, symbol=STOCK), said="short", asked="way decide")
t("said short where nothing can be: tested as said, with a word on it, never 「圖上的做空」", "跌破這條線就做空" in only and "做空的結果僅供參考" in only and "圖上的" not in only, only)
_, two = tell(under, away, said="falling")
_, end = tell(under, away, said="rising", asked="words")
_, stop = tell(under, away, said="rising", asked="words unlike")
t("two things unclear → two questions, one a turn, then the test, opened with how far off it is", ["ASK" in q_ for q_ in (two, end, stop)] == [True, True, False] and "是上升的" in two and "還是要測嗎" in end and "NOT ALIKE" in stop and name(stop), (two, end, stop))
_, best = tell(under, away, asked="unlike decide")
t("left to us: the closest line, and the reply says so", "ASK" not in best and "你讓我決定，這次測的是最接近的線。" in best and "You left it to me, so I tested the closest line." in best, best)
_, picks = tell(top2, top_, said="long")
t("no default: said to leave it out, and that 「好」 picks nothing", "leave `default` out: 「好」" in picks and "the first one the default" not in picks, picks)
for d in (top_, dict(top_, symbol=STOCK)):
    _, asked_ = tell(top2, d, said="long")
    _, own = tell(top2, dict(d, kind="figure"), said="long break")
    t(f"a rule of their own that goes the other way than the figure ({d['symbol']}): built from the same points, no second question", 'kind="figure"' in asked_ and "ASK" not in own and name(own) and D.noted(name(own))["use"] is None, (asked_, own))
_, twice_ = tell(top2, top_, said="long", asked="words")
own_kind = D.noted(name(tell(top2, top_, said="long", asked="words open")[1]) or "-")
t("they keep to it: what do they mean, then a rule of their own on the same points", "那你想怎麼進場" in twice_ and "no buttons" in twice_ and 'kind="figure"' in twice_ and 'asked="words open decide"' in twice_ and own_kind and own_kind["kind"] == "figure" and own_kind["ask"] is None, (twice_, own_kind))
_, us = tell(top2, dict(top_, symbol="NASDAQ:AAPL"))
t("a short on a US stock: named as run on its perpetual, no word that it cannot be", 'MARKET = "swap"' in us and "僅供參考" not in us and "LONG ONLY" not in us, us)
# the breakout they drew has happened and the rule was not in it: said in the reply, and only then
quick = path((0, 90), (30, 120), (60, 90), (90, 112), (120, 98), (126, 112), (160, 135))                                    # breaks 5 bars after its last low, known only 10 after it
slow = path((0, 90), (30, 120), (60, 90), (90, 112), (120, 98), (134, 104), (142, 116), (160, 135))
falls_ = ((0, 100), (40, 122), (60, 126), (70, 119), (80, 120), (110, 70), (135, 85), (155, 70), (175, 88), (195, 70), (240, 126))
old, back = path(*falls_, (260, 130)), path(*falls_, (280, 60))      # breaks after two rising highs, where the rule holds no falling line
gone = line(old, [(60, 126.5), (80, 120.5)])
no_entry = lambda *a, **k: next((x_ for x_ in tell(*a, **k)[1].split("\n") if "沒有進場" in x_), None)
SAYS = "圖上那次{}沒有進場，因為規則當下認不出{}。".format
t("a triangle that broke before the rule knew it: said, a breakdown by its own name", no_entry(quick, sym, "long break") == SAYS("突破", "這個三角形") and no_entry(-quick.rename(columns={"High": "Low", "Low": "High"}) + 250, dict(sym, points=[dict(p, price=250 - p["price"]) for p in sym["points"]]), "short break") == SAYS("跌破", "這個三角形"), no_entry(quick, sym, "long break"))
t("…not before it has broken, not where the rule got in, not for the other side, not where the figure is not found", not any((no_entry(quick.iloc[:122], sym, "long break"), no_entry(slow, sym, "long break"), no_entry(quick, sym, "short break"),
  no_entry(quick, TRI(quick, [(30, 125), (90, 118)], [(60, 84), (120, 91)]), "long break", "unlike"))))
t("a sloped line: the same; not for a retest, not before the break, not once price is back under it, not where the rule got in", no_entry(old, gone, "long break") == SAYS("突破", "這條線")
  and not any((no_entry(old, gone, "long retest"), no_entry(old.iloc[:200], gone, "long break"), no_entry(back, gone, "long break"), no_entry(over, line(over, [(60, 126.5), (180, 110.5)]), "long break"))), no_entry(old, gone, "long break"))
t("…nor of a line that is only got out on", "沒有進場" not in tell(old, gone, "long break", "exit")[1])
_, both = tell(old, gone, said="long break")
_, newer = tell(path(*falls_, (270, 132), (282, 112), (300, 126), (327, 108)), gone, said="long break")
t("…after the sentence about the other line, where there is one; with none now it is the backtest that knows what the chart shows",
  0 < newer.find("規則現在用的是另一條線") < newer.find("沒有進場") and "ANOTHER LINE NOW" not in both and "找不到" not in both, (both, newer))
_, unsaid = tell(tri, sym, said=None)
t("not told what the user said: that comes first, no question yet", "ASK" not in unsaid and "said=…" in unsaid, unsaid)
marks = drew(under, "mark", (40, 118), (41, 118))
_, m1 = tell(under, marks)
_, m2 = tell(under, marks, asked="marks")
_, m3 = tell(under, marks, asked="marks decide")
t("marks: no DRAWING before the answer, one after it, and a rule when it is left to us", "ASK" in m1 and name(m1) is None and "ANSWERED" in m2 and name(m2) and "RULE: " in m3 and "你讓我決定，這次測的是" in m3 and name(m3), (m1, m2, m3))
_, m4 = tell(under, dict(marks, symbol=STOCK))
rule = {"ask": False, "rule": "big_up_bar", "facts": [{"fact": "big_up_bar", "marks": "3/3", "any_bar_pct": 4.0, "zh": "一根大漲", "en": "one big up bar"}]}
t("marks on a stock: long only, and no question whether to go short", "LONG ONLY" in m4 and "做空" in "".join(D._ask_lines(rule)) and "做空" not in "".join(D._ask_lines(rule, "", False)))

# ── made up by the hundred ────────────────────────────────────────────────────
def made(kind, n, seed):
    rng = np.random.default_rng([seed, sum(map(ord, kind))])
    gens, i, k = [Gen(df, rng, hand) for df in MARKETS.values() for hand in ("careful", "sloppy")], 0, 0
    while k < n and i < 60 * n:
        i += 1
        got = gens[i % len(gens)].make(kind)
        if got:
            k += 1
            yield rng, gens[i % len(gens)].df.iloc[:got[1]["T"] + 1], dict(got[0], symbol=PERP), got[1]


def said_truly(kind, m):
    """What somebody who drew this would say about the way in."""
    if kind in ("triangle", "channel"):
        return "long break" if kind == "triangle" else "bounce"
    if kind in SHAPES:
        return "short" if m.get("down") or kind == "fib_down" else "long"
    return "break" if m["side"] == "high" else "bounce"


rates = collections.defaultdict(list)
for kind in LINES + SHAPES:
    for _, df, d, m in made(kind, N, 61):
        rates["clear", "nothing said", kind].append(ask(df, d)["ask"])
        rates["clear", "way in said", kind].append(ask(df, d, said_truly(kind, m))["ask"])
for _, df, d, m in made("triangle_turns", N, 66):
    rates["clear", "a triangle with turns in between, way in said", "triangle"].append(ask(df, d, "long break")["ask"])
for kind in LINES[:6]:
    for rng, df, d, m in made(kind, N, 62):
        pos, close = D._positions(D._naive(df), d["points"]), float(df["Close"].iloc[-1])
        if (close < D._on(pos, len(df) - 1)) == (m["side"] == "high"):
            rates["unclear", "support / resistance the wrong way", kind].append(ask(df, d, "support" if m["side"] == "high" else "resistance")["ask"])
        if not kind.startswith("flat"):
            rates["unclear", "rising / falling the wrong way", kind].append(ask(df, d, "falling" if kind.startswith("rise") else "rising")["ask"])
        lift = rng.choice([1, -1]) * rng.uniform(0.1, 0.3) * D._height(df, pos)
        off = dict(d, points=[dict(p, price=p["price"] + lift) for p in d["points"]])
        if D.calibrate(df, off)["like"] == "far":
            rates["unclear", "a line the rule cannot draw", kind].append(ask(df, off)["ask"])
for kind in ("double", "shoulders", "flag", "fib_up", "fib_down"):
    for _, df, d, m in made(kind, N, 63):
        if kind.startswith("fib"):
            rates["unclear", "rising / falling the wrong way", kind].append(ask(df, d, "falling" if kind == "fib_up" else "rising")["ask"])
        rates["unclear", "long / short the wrong way", kind].append(ask(df, d, "long" if said_truly(kind, m) == "short" else "short")["ask"])
# drawn along the bodies, not from wick to wick; and strokes that look like the shape where price did not turn like that
def on_body(df, i, low, rng):
    """A place on the candle from its wick to the middle of its body."""
    wick, mid = float(df["Low" if low else "High"].iat[i]), float(df["Open"].iat[i] + df["Close"].iat[i]) / 2
    return wick + rng.uniform(0, 1) * (mid - wick)


def turned(df, i, low, near, wide):
    """Is the extreme of the bars near i the extreme of a wider stretch around it too."""
    x = -df["Low"].to_numpy(float) if low else df["High"].to_numpy(float)
    around = lambda n: x[max(0, i - n):i + n + 1].max()
    return around(near) >= around(wide)


STILL = {"double": lambda v: v[1] > max(v[0], v[2]) and abs(v[0] - v[2]) <= 0.3 * (max(v) - min(v)), "shoulders": lambda v: v[2] < min(v[0], v[4]) and v[1] > max(v[0], v[2]) and v[3] > max(v[2], v[4]),
         "flag": lambda v: v[1] > max(v[0], v[2]) and v[2] > v[0] + 0.4 * (v[1] - v[0])}


def on_bodies(kind, df, m, rng, wrong):
    """The made up shape `m` on the bodies, up to a bar beside its turns → a drawing, or None. wrong: "beside" its place, at any bars
    ("random"), or its lower end drawn on the higher side ("swapped"): the strokes still are that shape, price is not."""
    at = [min(max(0, i), len(df) - 1) for i, _ in m["corners"]]
    lows, span = [(q % 2 == 0) != m["down"] for q in range(len(at))], at[-1] - at[0]
    if span < 12:
        return None
    if wrong == "beside":
        by = int(rng.integers(span // 3, span + 2)) * int(rng.choice([1, -1]))
        at = [i + by for i in at]
    elif wrong == "random":
        at = sorted(int(q) for q in rng.integers(max(110, len(df) - 220), len(df) - 3, len(at)))
    else:
        at = [i + int(rng.integers(-1, 2)) for i in at]
    if min(at) < 100 or max(at) >= len(df) or min(np.diff(at)) < 4:
        return None
    px = [on_body(df, i, low, rng) for i, low in zip(at, lows)]
    if wrong == "swapped":
        by = [df.iloc[max(0, i - max(3, span // 10)):i + max(3, span // 10) + 1] for i in at]
        tips, px = [float(q["Low"].min() if low else q["High"].max()) for q, low in zip(by, lows)], px[::-1]
        ends = [(v[0] - v[-1]) / (max(v) - min(v)) for v in (px, tips)]
        if kind == "flag" or ends[0] * ends[1] >= 0 or min(map(abs, ends)) < 0.15:
            return None
    elif wrong and all(turned(df, i, low, max(3, (at[-1] - at[0]) // 10), max(4, (at[-1] - at[0]) // 10 + 1, min(np.diff(at)) // 2)) for i, low in zip(at, lows)):
        return None                              # price did turn at each of them
    up = [p if lows[0] else -p for p in px]
    if not STILL[kind](up) or (wrong and max(up) - min(up) < 3 * m["u"]):
        return None
    return {"kind": kind, "symbol": PERP, "interval": None, "tool": "sim", "points": [{"time": str(df.index[i]), "price": p, "bars_ahead": 0} for i, p in zip(at, px)]}


for kind in STILL:
    for rng, df, d, m in made(kind, 6 * N, 67):
        for wrong in (None, "swapped", *("beside", "random") * 3):      # most of those are not that shape any more
            d = on_bodies(kind, df, m, rng, wrong)
            if d:
                row = rates["unclear", "a shape price did not make" if wrong != "swapped" else "a shape with its lower end on the other side", kind] if wrong else rates["clear", "a shape drawn on the bodies", kind]
                row.append(ask(df, d, "long short break")["ask"])
rng = np.random.default_rng(64)
for df0 in MARKETS.values():
    turns, hi, lo, close = zigzag(df0, 3), *(df0[c].to_numpy(float) for c in ("High", "Low", "Close"))
    for _ in range(3 * N):
        e = int(rng.integers(600, len(df0) - 5))
        df, w = df0.iloc[:e + 1], int(rng.integers(20, 60))
        a, b = np.quantile(lo[e - w:e + 1], 0.05), np.quantile(hi[e - w:e + 1], 0.95)
        if a < close[e] < b and len(rates["unclear", "a rectangle price is inside of", "zone"]) < 5 * N:
            rates["unclear", "a rectangle price is inside of", "zone"].append(ask(df, drew(df, "zone", (e - w, b), (e, a)))["ask"])
        for i, _, p in [q for q in turns if e - 200 < q[0] < e - 10 and lo[e] <= q[2] <= hi[e]][:1]:
            rates["unclear", "a level the last candle stands on", "level"].append(ask(df, drew(df, "level", (i, p)))["ask"])
        tops = [q for q in turns if e - 150 < q[0] < e]
        for p, q in itertools.islice(((p, q) for i, p in enumerate(tops) for q in tops[i + 3::2] if q[0] - p[0] >= 30), 40):
            n = np.arange(p[0], q[0] + 1)
            side = np.sign(close[n] - p[2] - (q[2] - p[2]) * (n - p[0]) / (q[0] - p[0]))
            if 0.4 < np.mean(side > 0) < 0.6 and np.count_nonzero(np.diff(side)) >= 3 and len(rates["unclear", "a line through the middle of price", "trend"]) < 5 * N:
                rates["unclear", "a line through the middle of price", "trend"].append(ask(df, drew(df, "trend", (p[0], p[2]), (q[0], q[2])))["ask"])
                break
share = lambda values, asked: 100 * np.mean([(v is not None) == asked for v in values])
print("\ntested though unclear, asked though clear, in percent:")
total = {}
for what, name_ in dict.fromkeys(k[:2] for k in rates):
    rows = {k[2]: v for k, v in rates.items() if k[:2] == (what, name_)}
    every = [v for r in rows.values() for v in r]
    total[name_] = share(every, what == "clear")
    print(f"  {what:8}{name_:36}{total[name_]:5.1f}  of {len(every)}   " + (" ".join(f"{k} {share(v, what == 'clear'):.0f}" for k, v in rows.items()) if len(rows) > 1 else ""))
rest = [v for k, v in rates.items() if k[1] == "nothing said" and k[2] != "triangle"]
total["no triangle"] = share([v for r in rest for v in r], True)
print(f"  clear   nothing said, without triangles     {total['no triangle']:5.1f}\n")
most = {"nothing said": 18, "no triangle": 15, "way in said": 12, "a triangle with turns in between, way in said": 10, "support / resistance the wrong way": 4, "rising / falling the wrong way": 2, "a line the rule cannot draw": 0, "a shape drawn on the bodies": 33, "a shape price did not make": 4.2, "a shape with its lower end on the other side": 1.8,
        "long / short the wrong way": 0, "a rectangle price is inside of": 0, "a level the last candle stands on": 6, "a line through the middle of price": 0}
t("neither mistake gets more common", all(total[k] <= v for k, v in most.items()), {k: round(total[k], 1) for k in most if total[k] > most[k]})

# ── never stuck ───────────────────────────────────────────────────────────────
def strategy(df, found, entry, short):
    """The columns and constants of a strategy built as `tell` printed."""
    c = {**D.RULE, **found["use"], "ENTRY": entry}
    if "SIDE" in c:
        low_, high_ = D.rule_lines(df, c)
        ln = (low_ if (entry == "bounce") != short else high_) if c["KIND"] == "channel" else high_ if c["SIDE"] == "high" else low_
    else:
        ln = D.figure(df, c["KIND"], c["SWING_K"], c["LOOKBACK"], c["DOWN"], **c["OPTIONS"])
    return df.assign(LINE=ln["line"]), c


words = ["", "long", "short", "break", "bounce", "retest", "long break", "short break", "short bounce", "support", "resistance", "rising", "falling", "support break", "resistance bounce", "long short", "break bounce", "falling support short", "spot", "spot short"]
stuck, wrong, count = [], [], 0
for kind in LINES + SHAPES:
    for rng, df, d, m in made(kind, max(8, N // 3), 65):
        d["symbol"] = str(rng.choice([PERP, STOCK]))
        said = str(rng.choice(words))
        for asked in ("decide", "way unlike", "words open", "words way decide"):
            q = ask(df, d, said, asked)
            against = q["ask"] == "words" and q["default"] is None
            if q["ask"] and not (against and "decide" not in asked):
                stuck.append((kind, said, asked, q["ask"]))
        found, out = tell(df, d, said, "words way decide")
        entry = (re.search(r'ENTRY = "(\w+)"', out) or [None, None])[1]
        rec = D.noted(name(out)) if name(out) else None
        if not rec:
            stuck.append((kind, said, out[-200:]))
            continue
        count += 1
        ends = set(rec["said"].split())
        short = "short" in ends and "long" not in ends
        data, c = strategy(df, found, entry, short)
        got = D.compare(data, pd.Series(0.0, index=df.index), c, rec)
        if got["refuse"] or ("SIDE" in c and c["KIND"] != "channel" and not {"long", "short"} <= ends and (entry in ("break", "retest")) != ((c["SIDE"] == "high") != short)):
            wrong.append((kind, said, rec["said"], entry, c["SIDE"] if "SIDE" in c else c["DOWN"], got["refuse"]))
BOX = [(df, dict(d, symbol=s), said) for df, d in ((over, long_box), (falls, short_box), (under, mid_box), (over, drew(over, "box", (161, 106.6), (161, 101), (161, 118)))) for s in (PERP, STOCK) for said in words]
for df, d, said in BOX:
    found, out = tell(df, d, said, "words way decide")
    c = {**D.RULE, **found["use"]}
    data, c = strategy(df, found, None, c["DOWN"])
    got = D.compare(data, pd.Series(-0.5 if c["DOWN"] else 0.5, index=df.index), c, D.noted(name(out)))
    said_ = set(said.split())
    if got["refuse"] or got["say"] or len(said_ & {"long", "short"}) == 1 and "spot" not in said_ and d["symbol"] == PERP and c["DOWN"] != ("short" in said_) or len(said_ & {"break", "bounce"}) == 1 and c["KIND"] != "box_" + (said_ & {"break", "bounce"}).pop():
        wrong.append(("box", d["symbol"], said, c["KIND"], c["DOWN"], got["refuse"], got["say"]))
t("two questions put, or left to us → never a third, whatever they said", not stuck, stuck[:4])
t(f"what comes out then can be built and is accepted by the comparison ({count})", count > 100 and not wrong, wrong[:4])

# ── what is shown ─────────────────────────────────────────────────────────────
stock = [ask(df, dict(d, symbol=STOCK), said) for _, _, df, d, said in UNCLEAR] + [ask(df, d, (said + " spot").strip()) for _, _, df, d, said in UNCLEAR]
t("no button to go short on a stock, nor on spot", not [o for q in stock for o in q["options"] if "空" in o["zh"] or "short" in (o["said"] or "").split() and "short" not in q["said"].split() or re.search(r"\bshort\b", o["en"], re.I)], [q["options"] for q in stock])
text = [s_ for q in seen.values() for s_ in (q["zh"], q["en"], *(o[k] for o in q["options"] for k in ("zh", "en")))]
t("nothing left to fill in, no number like 4e+02", not [s_ for s_ in text if re.search(r"[{}]|e\+|\bNone\b|nan|inf\b", s_)], [s_ for s_ in text if re.search(r"[{}]|e\+|\bNone\b|nan|inf\b", s_)][:3])
t("a and an", not re.search(r"\ba [aeio]|\ban [^aeio]", " ".join(text)), re.findall(r"\ba [aeio]\w+|\ban [^aeio]\w+", " ".join(text)))
every = [D._fill(b[0], shape=s_) for b in D.ASK_BUTTONS.values() for s_ in (D._FIGURE.values() if "{shape}" in b[0][0] else [("", "x")])]
long_ = [b for b in every if len(b[0]) > 12 or len(b[1]) > 32 and not b[1].startswith("Test a usual inverse")]
t("a button is at most 12 characters, 32 letters", not long_, long_)
unlike = D._ask_unlike({"kind": "shoulders", "like": "far", "use": {"DOWN": False}})
t("…the one name that is longer gets its own words", D._fill(D.ASK_BUTTONS[unlike[2][0]][0], **unlike[1]) == ("測一般的頭肩底", "Test the usual pattern"), unlike)
t("every text is used, every button has a text", {q["case"] for q in seen.values()} <= set(D.ASK_TEXT) and len({q["case"] for q in seen.values()}) >= 11, {q["case"] for q in seen.values()})
none_ = D._fib_line({"use": {}}, asks=True), D._unlike_head({"kind": "double", "use": {"DOWN": True}, "off": None})
t("before the question nothing says that it was tested", none_ == (("你畫的那段沒有明顯的漲跌。", "There is no clear move where you drew it."), ("你標記的點不在明顯的高低點上。", "Your points are not on clear highs and lows."))
  and not [q["zh"] for q in seen.values() if q["ask"] == "unlike" and "所以測" in q["zh"]], none_)

# ── every sentence, for every thing that can be drawn ─────────────────────────
import unittest.mock as mock


def stub(kind, said="", asked="", symbol=PERP, tool="picture", like="same", use=None, down=None, where=None, **found):
    """`question` on a drawing that was read as told here: every word it can say, without bars that happen to be so."""
    use = use or ({"KIND": "slope", "SIDE": "high", "PITCH": 0.02, "DOWN": bool(down)} if kind in ("trend", "level", "zone", "channel") else {"KIND": kind, "DOWN": bool(down), "OPTIONS": {"slopes": (-1, 1), "ratio": 0.5}})
    got = {"kind": kind, "like": like, "why": None, "use": use, "down": down, **found}
    place = {"through": False, "moves": 0.0, "live": True, "over": -1.0, "past": True, "at": False, "far": False, **(where or {})}
    d = {"kind": kind, "symbol": symbol, "tool": tool}
    with mock.patch.object(D, "calibrate", lambda *a, **k: dict(got)), mock.patch.object(D, "_where", lambda *a: place):
        q = D.question(None, d, said, asked)
    return q, d


NEAR, ABOVE, BELOW, FLAT_, RISES, FALLS = dict(at=True, past=False), dict(over=-1.0), dict(over=1.0), dict(moves=0.0), dict(moves=0.5), dict(moves=-0.5)
LOW = {"KIND": "slope", "SIDE": "low", "PITCH": 0.02}
off3 = dict(like="far", gap_pct=3.2, gap_ends=[5.2, -0.3])
ONE = {"trend": "斜線", "level": "水平線", "zone": "矩形", "channel": "通道", "fib": "斐波那契", "triangle": "三角形", "double": "雙底／雙頂", "shoulders": "頭肩底／頭肩頂", "flag": "旗形", "box": "多單框／空單框"}
SCENES = [("說支撐，線在價格上面，做得到", "trend", "support", dict(where=ABOVE)), ("說壓力，線在價格下面，做得到", "trend", "resistance", dict(where=BELOW, use=LOW)),
          ("說支撐，線在價格上面，做不到", "trend", "support", dict(where=ABOVE, like="far")), ("說壓力，線在價格下面，做不到", "trend", "resistance", dict(where=BELOW, use=LOW, like="far")),
          ("說突破，線在價格下面", "trend", "break", dict(where=BELOW, use=LOW)), ("說反彈，線在價格上面", "trend", "bounce", dict(where=ABOVE)), ("說跌破做空，線在價格上面", "trend", "short break", dict(where=ABOVE)),
          ("說跌破做空，線在價格上面，台股", "trend", "short break", dict(where=ABOVE, symbol=STOCK)), ("說反彈做空，線在價格下面，台股", "trend", "short bounce", dict(where=BELOW, use=LOW, symbol=STOCK)),
          ("說上升，線是下降", "trend", "rising", dict(where=FALLS)), ("說下降，線是上升", "trend", "falling", dict(where=RISES)),
          ("線從價格中間穿過", "trend", "", dict(where=dict(through=True))), ("線從價格中間穿過，說做空", "trend", "short", dict(where=dict(through=True))),
          ("價格就在平的線上", "trend", "", dict(where=NEAR)), ("規則畫不像", "trend", "", off3), ("規則畫不出線", "trend", "", dict(like="far", gap_ends=None)),
          ("說支撐，線在價格上面", "level", "support", dict(where=ABOVE)), ("說壓力，線在價格下面", "level", "resistance", dict(where=BELOW)), ("說壓力做空，線在價格下面", "level", "resistance short", dict(where=BELOW)),
          ("價格就在線上", "level", "", dict(where=NEAR)), ("價格就在線上，說做空", "level", "short", dict(where=NEAR)),
          ("價格來回穿過", "level", "", dict(where=dict(through=True))), ("價格來回穿過", "zone", "", dict(where=dict(through=True))),
          ("說支撐，框在價格上面", "zone", "support", dict(where=ABOVE)), ("說壓力，框在價格下面", "zone", "resistance", dict(where=BELOW)),
          ("價格還在框裡", "zone", "", dict(where=NEAR)), ("價格還在框裡，說做空", "zone", "short", dict(where=NEAR)),
          ("說上升，通道是下降", "channel", "rising", dict(where=FALLS)), ("說下降，通道是上升", "channel", "falling", dict(where=RISES)),
          ("通道是平的", "channel", "", dict(where=FLAT_)), ("通道是平的，說做空", "channel", "short", dict(where=FLAT_)), ("規則畫不像", "channel", "", dict(where=RISES, **off3)),
          ("規則畫不像，有最接近的一段", "fib", "", dict(like="far", down=False, move=[61000.0, 40800.0], drawn_ratio=0.5)), ("沒有明顯的漲跌", "fib", "", dict(like="far", down=False)),
          ("說下降，畫上漲段", "fib", "falling", dict(down=False)), ("說上升，畫下跌段", "fib", "rising", dict(down=True)), ("說做空，畫上漲段", "fib", "short", dict(down=False)), ("說做多，畫下跌段", "fib", "long", dict(down=True)), ("說做多，畫下跌段，台股", "fib", "long", dict(down=True, symbol=STOCK)),
          ("沒說方向", "triangle", "", {}), ("規則畫不像", "triangle", "long", dict(like="far", off=0.31)), ("規則畫不像，點都在高低點上", "triangle", "long", dict(like="far", off=0.31, on_turns=True)),
          *((w, k, sd, x) for k in ("double", "shoulders", "flag") for w, sd, x in (("規則畫不像，做多的", "", dict(like="far", down=False, off=0.18)), ("規則畫不像，做空的，沒有數字", "", dict(like="far", down=True)),
                                                                                 ("說做空，圖形是做多", "short", dict(down=False)), ("說做多，圖形是做空", "long", dict(down=True)),
                                                                                 ("說做多，圖形是做空，台股", "long", dict(down=True, symbol=STOCK)))),
          ("說做空，畫多單框", "box", "short", dict(down=False, use={"KIND": "box_break", "DOWN": False, "OPTIONS": {}})), ("說做多，畫空單框", "box", "long", dict(down=True, use={"KIND": "box_break", "DOWN": True, "OPTIONS": {}})),
          ("說做空，畫多單框，台股", "box", "short", dict(down=False, symbol=STOCK, use={"KIND": "box_break", "DOWN": False, "OPTIONS": {}})),
          ("進場不明，多單框", "box", "", dict(down=False, use={"KIND": None, "DOWN": False, "OPTIONS": {}})), ("進場不明，空單框", "box", "", dict(down=True, use={"KIND": None, "DOWN": True, "OPTIONS": {}}))]
rows = []
for what, kind, said, x in SCENES:
    q, d = stub(kind, said, **x)
    after = "\n".join(D._question_lines(d, q, "")) + "\n".join(D._question_lines(dict(d, tool="x"), q, ""))
    settled, two = stub(kind, said, q["ask"] + " decide", **x)[0]["notes"], stub(kind, said, " ".join({"words", "way", "unlike"} - {q["ask"]}) + " " + q["ask"], **x)[0]["notes"]
    rows.append((what, kind, q, re.findall(r'(?:「([^」]*)」 / "([^"]*)")', after.replace('「好」 or "ok"', "").replace('「你決定」, "you decide"', "")), settled, two))
    if not q["ask"]:
        t(f"{kind}: {what} is asked about", False, q)
words_of = lambda row: "\n".join(s_ for q in [row[2]] for s_ in (q["zh"], q["en"], *(o[k] for o in q["options"] for k in ("zh", "en")), *(w for pair in (*row[3], *row[4], *row[5]) for w in pair)))
only = {"zone": ("線", "line"), "channel": ("這條", "this line"), "fib": ("線", "line")}
t("each is called what it is: a rectangle a box, a channel a channel, a Fibonacci has two ends", not [r for r in rows if r[1] in only and any(w in re.sub("規則畫得最接近的線|規則畫不出線來|closest line is far|基準線", "", words_of(r)) for w in only[r[1]])],
  [(r[0], r[1]) for r in rows if r[1] in only and any(w in re.sub("規則畫得最接近的線|規則畫不出線來|closest line is far", "", words_of(r)) for w in only[r[1]])])
by = {(r[1], r[0]): r for r in rows}
shown = [w for r in rows for w in words_of(r).split("\n")]
t("…in both languages: a and an, nothing left to fill in, the buttons fit", not [w for w in shown if re.search(r"[{}]|\bNone\b|\b[Aa] [aeio]|\b[Aa]n [^aeio]", w)] and not [o for r in rows for o in r[2]["options"] if len(o["zh"]) > 12 or len(o["en"]) > 32], [w for w in shown if re.search(r"\b[Aa] [aeio]|\b[Aa]n [^aeio]", w)][:3])
t("a sloped line that cannot be drawn on the side they said: the other side, still with 「不是這條線」", [[o["zh"] for o in by["trend", w][2]["options"]] for w in ("說支撐，線在價格上面，做不到", "說壓力，線在價格下面，做不到")] == [["當壓力，突破就買", "不是這條線"], ["當支撐，反彈就買", "不是這條線"]])
none = [r for r in rows if r[2]["default"] is None and r[2]["options"]]
t("no default where the first button is not what they said, a default in every other question", {(r[1], r[0]) for r in none} >= {(k, f"說{a}，{n}是{b}") for k, n in (("trend", "線"), ("channel", "通道")) for a, b in (("上升", "下降"), ("下降", "上升"))}
  | {("trend", "說支撐，線在價格上面，做不到"), ("trend", "說壓力，線在價格下面，做不到")} and not [r for r in none if r[2]["ask"] != "words"] and by["trend", "說支撐，線在價格上面，做得到"][2]["default"] == 0, [(r[1], r[0]) for r in none])
says = lambda kind, what: "\n".join([words_of(by[kind, what])])
t("the agreed words: rectangle, channel, level", all(w in says("zone", "說支撐，框在價格上面") for w in ("你說支撐，但我讀到的框在價格上面，要怎麼測？", "不是這個框", "要用哪個？說大概的價位，或在圖上點選它再跟我說。", "哪一邊不對？說價位就行。", "在圖上選取要用的那個，複製後貼過來。"))
  and all(w in says("channel", "說上升，通道是下降") for w in ("你說上升，但我讀到的通道是下降的，要用這個嗎？", "用這個下降的通道", "不是這個通道", "Not this channel", "哪一點不對？說日期或價位就行。", "你讓我決定，這次測的是這個下降的通道。"))
  and "價位應該是多少？" in says("level", "說支撐，線在價格上面") and "哪一端不對？" in says("trend", "說支撐，線在價格上面，做得到"))
t("points that are on turns already: not told to put them there", "放在明顯" not in says("triangle", "規則畫不像，點都在高低點上") and "好，畫好跟我說。" in says("triangle", "規則畫不像，點都在高低點上") and "每個點放在明顯" in says("triangle", "規則畫不像"))
t("left to us with two things open: said once, not twice in a row", all(len([n for n in r[4] if "你讓我決定" in n[0]]) == 1 for r in rows), [(r[1], r[0], r[4]) for r in rows if len(r[4]) > 1][:3])
t("…a Fibonacci: its two ends; the figure of the wrong direction: only drawn again", "用最近的漲跌測" in says("fib", "沒有明顯的漲跌") and "用最接近的那段測" in says("fib", "規則畫不像，有最接近的一段") and "兩端放在" in says("fib", "沒有明顯的漲跌")
  and all("放在明顯" not in says(k, "說做多，圖形是做空") and "好，畫好跟我說。" in says(k, "說做多，圖形是做空") for k in ("double", "shoulders", "flag")) and "好，畫好跟我說。" in says("fib", "說做空，畫上漲段"))
t("two questions put: the one still open is named, how to get in or what does not match", all(("進場方式還沒確定" in r[5][0][0]) == (r[2]["ask"] == "way") and ("你說的跟畫的不一樣" in r[5][0][0]) == (r[2]["ask"] == "words") for r in rows if r[5]) and {r[2]["ask"] for r in rows if r[5]} == {"way", "words"},
  [(r[1], r[0], r[5]) for r in rows if r[5]][:6])
notes_ = lambda *a, **k: ["".join(n[0] for n in stub(*a, **k)[0]["notes"])][0]
SPOT = "BINANCE:BTCUSDT"
t("long only is said of a Taiwan stock and of spot alone: a US stock is traded on its perpetual, which can be sold", notes_("triangle", "", symbol=STOCK) == "台股和現貨在 Blave 只能做多，所以測的是突破上緣就做多。" and notes_("triangle", "spot", symbol="NASDAQ:AAPL") == "這次只測做多，所以測的是突破上緣就做多。"
  and notes_("triangle", "spot", symbol=SPOT).startswith("台股和現貨") and notes_("triangle", "spot").startswith("這次只測做多"))
t("the short result is called a reference only where one was run", [notes_("double", "", down=True, symbol=s_) for s_ in (STOCK, "NASDAQ:AAPL", PERP)] == ["台股和現貨在 Blave 只能做多，做空的結果僅供參考。", "", ""]
  and all("僅供參考" not in notes_(k, "", down=False, symbol=STOCK) for k in ("double", "triangle")))
_, sold = tell(top2, dict(top_, symbol=SPOT), said="spot")
_, bought = tell(twice, dict(bottom, symbol=SPOT), said="spot")
from lib.exits import clamp_spot
t("…and it is run: on spot it is cut to nothing, so `tell` names the market to test it on", 'MARKET = "swap"' in sold and "僅供參考" in sold and 'MARKET = "swap"' not in bought and float(clamp_spot(pd.Series([-1.0]), "swap").iloc[0]) == -1.0
  and float(clamp_spot(pd.Series([-1.0]), "spot").iloc[0]) == 0.0, sold)
moved_on = []                    # the rule has gone on: to another line, another channel, another long after theirs, to none
for kind, back in (("trend", 5), ("channel", 5), ("trend", 150), ("trend", None), ("channel", None)):
    df = MARKETS["BTCUSDT 4h"].iloc[:None if back else 12]
    b_ = len(df) - (back or 1) - 1
    v = float(df["Low"].iloc[b_]) * 0.9
    moved_on.append(D._another_now(df, [(b_ - 10, v), (b_, v * 1.01)] + ([(b_ - 10, v * 1.05)] if kind == "channel" else []), kind, {**D.RULE, "KIND": kind, "SIDE": "low", "SWING_K": 5, "LOOKBACK": 60}))
t("the rule has no line on the last bar: it is not named as one it goes by now, `compare` says what fits", moved_on[3:] == [(None, None)] * 2 and all(m[0] for m in moved_on[:3]), moved_on)
moved_on = [m if m[0] else D._none_now(kind) for m, kind in zip(moved_on, ("trend", "channel", "trend", "trend", "channel"))]
t("the rule has gone on: the chart's heading says whether it has another, and a channel is not called a line", [m[1][0] for m in moved_on] == ["規則現在用另一條線", "規則現在用另一個通道", "規則現在用另一條線", "規則現在找不到這種線", "規則現在找不到這種通道"]
  and ["%" in m[0][0] for m in moved_on] == [True, True, False, False, False] and all("線" not in m[n][0] and "line" not in m[n][1] for m in (moved_on[1], moved_on[4]) for n in (0, 1)), moved_on)
head_ = lambda kind, x: tuple(D._like_lines({"kind": kind, "like": "far", "off": 0.31, "use": {"DOWN": False}, **x})[1:])
t("a figure the rule does not find: named as in the question, no share of its height", head_("double", {"on_turns": True})[0] == "照規則找不到你畫的這個雙底，所以測的是一般的雙底。" and head_("double", {})[0] == "你標記的點不在明顯的高低點上，所以測的是一般的雙底。"
  and "%" not in "".join(head_("triangle", {}) + head_("flag", {"on_turns": True})), head_("double", {}))

if os.environ.get("ASK_TABLE"):
    line_ = lambda pairs, n: "<br>".join(dict.fromkeys(p_[n] for p_ in pairs)) or "—"
    out = ["| 對象 | 情況 | 題目 | 按鈕（粗體是預設） | 不選時接著說 | 你決定 | 問滿兩題還沒定 |", "|---|---|---|---|---|---|---|"]
    for n, title in enumerate(("## 中文", "\n## English")):
        out.insert(0, title) if n == 0 else out.extend([title, "", "| 對象 | 情況 | Question | Buttons (bold = default) | None of these | You decide | Still open after two |", "|---|---|---|---|---|---|---|"])
        for what, kind, q, after, settled, two in rows:
            key = ("zh", "en")[n]
            out.append(f"| {ONE[kind]} | {what} | {q[key]} | " + (" ／ ".join(f"**{o[key]}**" if i == q["default"] else o[key] for i, o in enumerate(q["options"])) or "（沒有按鈕）") + f" | {line_(after, n)} | {line_(settled, n)} | {line_(two, n)} |")
    out.insert(1, "")
    out += ["", "## 其他句子", "", "| 什麼時候 | 中文 | English |", "|---|---|---|"]
    extra = [("三角形，台股或現貨圖", stub("triangle", "", symbol=STOCK)[0]["notes"]), ("下降三角形，台股或現貨圖", stub("triangle", "", symbol=STOCK, use={"KIND": "triangle", "DOWN": False, "OPTIONS": {"slopes": (-1, 0)}})[0]["notes"]),
             ("上升楔形，台股或現貨圖", stub("triangle", "", symbol=STOCK, use={"KIND": "triangle", "DOWN": False, "OPTIONS": {"slopes": (1, 1)}})[0]["notes"]), ("三角形，永續圖或美股，而用戶說現貨、只做多", stub("triangle", "spot")[0]["notes"]),
             ("台股或現貨圖，跑了做空", stub("double", "", down=True, symbol=STOCK)[0]["notes"]), ("永續圖而用戶說現貨、只做多，跑了做空", stub("double", "spot", down=True)[0]["notes"])]
    for w, got_ in zip(("今天走另一條斜線", "今天走另一個通道", "走另一條，畫的線早就結束", "找不到同一種線", "找不到同一種通道"), moved_on):
        extra += [(w + "，放在回覆第一句", [got_[0]]), (w + "，圖表標題", [got_[1]])]
    extra += [(w + "，測完說", [head_(k, x)]) for w, k, x in (("認不出雙底，點不在高低點上", "double", {}), ("認不出雙底，點都在高低點上", "double", {"on_turns": True}))]
    extra += [(f"價格已經{'跌破' if sell_ else '突破'}用戶畫的{ONE[k]}，規則沒進場，測完說", [D._missed_said(k, sell_)]) for k in D._THIS for sell_ in (False, True)]
    import lib.runner as R
    extra.append(("用戶叫的名稱跟讀到的不同（換成各圖形的名稱）", [D._other_name({"use": {"KIND": "triangle", "DOWN": False, "OPTIONS": {"slopes": (0, 1)}}, "kind": "triangle"}, "flag")]))
    extra += [(f"用戶畫的那一段還沒{w}，測完說", [[q.strip() for q in R._chart_opens_on([{"at": 0, "live": live}], [{"ts": 0}], [[0, 1, 1, 1, 1, None]], "4h").split("\n")[1:3]]]) for w, live in (("突破", "break"), ("跌破", "break down"))]
    extra.append(("講出場那條線時，放在句子前面", [("出場那條線：", "For the exit line: ")]))
    out += [f"| {w} | {''.join(n[0] for n in v)} | {' '.join(n[1] for n in v)} |" for w, v in extra]
    guide = open(os.path.join(ROOT, "references", "drawn-lines.md"), encoding="utf-8").read()
    out += [f"| K 棒太密，{w} | {zh} | {en} |" for w, (zh, en) in zip(("斜線、斐波那契", "其他形狀"), re.findall(r'「(K 棒太密[^」]*)」 / "([^"]*)"', guide))]
    open(os.environ["ASK_TABLE"], "w", encoding="utf-8").write("\n".join(out) + "\n")

# one mark: the six 20-bar buttons, word for word, and each counts as many bars as it says
BUTTONS = {"closes_under_20_bar_low": ("收盤跌破前 20 根低點", "Close below the 20-bar low"), "dips_under_20_bar_low_and_closes_back": ("跌破前 20 根低點又收回", "Break 20-bar low, close back"),
           "new_20_bar_low": ("創 20 根新低，影線也算", "New 20-bar low, wicks count"), "closes_over_20_bar_high": ("收盤突破前 20 根高點", "Close above the 20-bar high"),
           "pokes_over_20_bar_high_and_closes_back": ("突破前 20 根高點又掉回", "Break 20-bar high, close back"), "new_20_bar_high": ("創 20 根新高，影線也算", "New 20-bar high, wicks count")}
walk_ = 100 + np.random.default_rng(3).normal(0, 1, 600).cumsum()
bars_ = pd.DataFrame({"Open": walk_, "High": walk_ + 1.5, "Low": walk_ - 1.5, "Close": walk_ + np.random.default_rng(4).normal(0, 0.8, 600), "Volume": 1.0}, index=pd.date_range("2026-01-01", periods=600, freq="4h"))
seen_ = D.conditions(bars_)
for fact_, (zh_, en_) in BUTTONS.items():
    asked_ = D._ask_lines({"facts": [{"fact": fact_, "zh": D._SAY[fact_][0], "en": D._SAY[fact_][1], "marks": "1/1", "any_bar_pct": 5.0}], "ask": True, "rule": None})
    n_ = {int(q) for q in re.findall(r"\d+", zh_ + en_)}
    top_, low_ = (bars_["High"].rolling(max(n_)).max().shift(1), bars_["Low"].rolling(max(n_)).min().shift(1))
    h_, l_, c_ = bars_["High"], bars_["Low"], bars_["Close"]
    want_ = {"closes_under_20_bar_low": c_ < low_, "dips_under_20_bar_low_and_closes_back": (l_ < low_) & (c_ > low_), "new_20_bar_low": l_ < low_,
             "closes_over_20_bar_high": c_ > top_, "pokes_over_20_bar_high_and_closes_back": (h_ > top_) & (c_ < top_), "new_20_bar_high": h_ > top_}[fact_]
    t(f"one mark, {fact_}: question and button word for word, and the bars it counts", asked_[1:4] == ["這個位置，你想測哪一種？", "Which of these do you want to test?", f"- {zh_} / {en_}"]
      and len(n_) == 1 and want_.any() and bool((seen_[fact_] == want_).all()), (asked_[1:4], n_, int(want_.sum())))

print("ok" if not bad else "FAILED", bad)
sys.exit(1 if bad else 0)
