"""A strategy built from a drawing is compared with it before any result is written (lib.runner._against_drawing,
lib.drawings.compare). Real backtests of examples/drawn_line on fixture bars in a temp workspace, no network:

  - built with the constants `tell` gave → a result; other constants, another way in, short where the user said long,
    a LINE column that is not the rule's, no DRAWING → refused, no stats.json; another DRAWING starts over
  - a period that starts after the drawing is the user's: runs, says the two were not compared
  - the closest rule is still far off → a result, the opening sentence printed, the distance in the chart's heading
  - a later version may move away, and says so; a library install and a quiet re-run are never refused
  - a freehand shape: says when the rule never got in where it was drawn; bars adjusted for dividends change nothing

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_drawn_compare.py
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_TURN_ID", "BLAVE_QUIET", "BLAVE_PUSH_CHART"):
    os.environ.pop(k, None)
os.environ["BLAVE_MODE"] = "backtest"

import numpy as np
import pandas as pd

import lib.drawings as D
import lib.notify as notify
import lib.runner as runner
import lib.strategy as strategy

WS = Path(tempfile.mkdtemp(prefix="drawn-"))
cwd = os.getcwd()
os.chdir(WS)
runner._REPO_ROOT = strategy._REPO_ROOT = WS
runner.dotenv_values = lambda *a, **k: {}
os.environ[runner.SKIP_MCPT_ENV] = "1"
D.DRAWN_DIR = str(WS / "state" / "drawings")
notify.report_photo_web = lambda *a, **k: None
D.show = lambda *a, **k: None
heads = []
_head = runner._chart_headline
runner._chart_headline = lambda *a, **k: heads.append(_head(*a, **k)) or heads[-1]
fails = 0


def check(cond, msg, detail=""):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg + ("" if cond or not detail else f"  -> {detail}"))
    fails += (not cond)


bars = pd.read_csv(os.path.join(ROOT, "tests", "fixtures", "drawn_lines_bars.csv.gz"), comment="#", index_col=0, parse_dates=True)
BARS = next(iter(dict(list(bars.groupby("market"))).values())).drop(columns="market").iloc[:1500]
SRC = Path(ROOT, "examples", "drawn_line", "strategy.py").read_text(encoding="utf-8")


def tell(points, kind="trend", said="", bars=BARS, asked=""):
    """(what tell gave, the name it printed)"""
    d = {"kind": kind, "symbol": "BINANCE:BTCUSDT.P", "interval": "4h",
         "points": [{"time": str(bars.index[i]), "price": float(p), "bars_ahead": 0} for i, p in points]}
    with contextlib.redirect_stdout(io.StringIO()) as out:
        found = D.tell(bars, d, said=said, asked=asked)
    name = re.search(r'DRAWING = "(\w+)"', out.getvalue())
    return found, name and name[1], out.getvalue()


def backtest(name, bars=BARS, src=SRC, note="照你畫的方式", **const):
    """→ (refusal or None, stdout, whether stats.json was written)"""
    for k, v in {"STRATEGY_NAME": name, "VERSION_NOTE": note, **const}.items():
        src, n = re.subn(rf"(?m)^{k}(\s*)= .*$", lambda m: f"{k}{m[1]}= {v!r}", src)
        assert n == 1, k
    p = WS / "strategies" / name / "strategy.py"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(src, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    refused, stats = None, p.parent / "stats.json"
    was = stats.stat().st_mtime_ns if stats.exists() else None
    with contextlib.redirect_stdout(io.StringIO()) as out:
        try:
            runner.run(vars(mod), lambda hdrs: mod._add_indicators(bars.copy()), mod.compute_signals)
        except SystemExit as e:
            refused = str(e)
    return refused, out.getvalue(), stats.exists() and stats.stat().st_mtime_ns != was


# a line through two swing highs the rule finds itself, and the same one drawn far off
ln = D.swing_lines(BARS, "high", 10, 120)
at = next(i for i in range(900, len(BARS)) if ln["id"].iat[i] and ln["a2"].iat[i] - ln["a1"].iat[i] > 25)
a1, a2 = int(ln["a1"].iat[at]), int(ln["a2"].iat[at])
ends = [(a1, BARS["High"].iat[a1]), (a2, BARS["High"].iat[a2])]
found, name, said = tell(ends, said="long break")
use = found["use"]
check(found["like"] in ("same", "similar") and name and use["SIDE"] == "high", "a line on two highs is matched, and named for the strategy", said)
check(D.noted(name)["said"] == "long break" and D.noted_lately("BTCUSDT") == name and D.noted_lately("ETHUSDT") is None, "it is written down, found again by its symbol")

refused, out, wrote = backtest("as_drawn", DRAWING=name, **use)
check(refused is None and wrote and found["another"] and found["another"][0] in said.split("AFTER THE RESULT", 1)[1] and found["another"][0] in out.split("AFTER THE RESULT", 1)[1],
      "built with those constants: a result; the rule drew that line then and goes by another now, which the reply says after the result, from `tell` on", refused or out[-300:])
check(re.match(r"規則現在用的是另一條線：從 [\d/]+ (和 [\d/]+ )?的高點畫的。規則只看", found["another"][0]) and heads[-1][0].endswith("規則現在用另一條線"), "…which one it is, and in the chart's heading", (found["another"], heads[-1:]))
check("後來換成新的了" not in out and "FOR THE REPLY" in out and "After Iterating" not in out, "…said once, not again at the end; the first version's reply has its own numbers", out[-900:])
refused, out, wrote = backtest("as_drawn", DRAWING=name, **use)
check("FOR THE REPLY" in out and "After Iterating" in out, "…from the second version on, the reply after iterating has other ones", out[-900:])
check(refused is None and wrote and "NOT LIKE" not in out, "…said once: the next version does not repeat it", refused or out[-300:])
refused, out, wrote = backtest("as_drawn_then", bars=BARS.iloc[:a2 + 11], DRAWING=name, **use)
check(refused is None and wrote and "NOT LIKE" not in out, "a period that ends while it still is their line: no word about a difference", refused or out[-300:])

far_k = dict(use, KIND="slope", PITCH=0.4 if ends[1][1] < ends[0][1] else -0.4)      # the other way, and steep
off, limit, _ = D._measure(BARS, "trend", [(i, float(p)) for i, p in ends], far_k)
refused, out, wrote = backtest("other_line", DRAWING=name, **far_k)
check((off > limit) == bool(refused) and off > limit and not wrote and "use exactly" in (refused or "") and f"SWING_K = {use['SWING_K']}" in refused,
      "other constants whose line is somewhere else: refused, with the ones to use", (off, limit, refused))
refused, _, wrote = backtest("retest", DRAWING=name, ENTRY="retest", **use)
check(refused and "ENTRY is 'retest'" in refused and not wrote, "the user said break, the strategy waits for a retest: refused", refused)
short = SRC.replace("pos = np.where(entry, -1.0 if KIND in FIGURES and DOWN else 1.0,", "pos = np.where(entry, -1.0,")
assert short != SRC
refused, _, wrote = backtest("short", src=short, DRAWING=name, **use)
check(refused and "the user said long" in refused and not wrote, "the user said long, the strategy goes short: refused", refused)
moved = SRC.replace('{"LINE": line["line"],', '{"LINE": line["line"] * 1.02,')
assert moved != SRC
refused, _, wrote = backtest("other_column", src=moved, DRAWING=name, **use)
check(refused and "LINE column" in refused and not wrote, "the chart shows another line than the rule's: refused", refused)
refused, _, wrote = backtest("no_name", **use)
check(refused and name in refused and not wrote, "built from a drawing, no DRAWING: refused, the last one read is named", refused)
refused, _, wrote = backtest("no_name_no_note", note="", **use)
check(refused and not wrote, "…without the note too, while a drawing was read today", refused)
refused, _, wrote = backtest("none_but_noted", DRAWING="none", **use)
check(refused and not wrote, '…and "none" does not go with a note that says it is what they drew', refused)
refused, out, wrote = backtest("from_words", note="", DRAWING="none", **use)
check(refused is None and wrote and "NOT COMPARED" in out and "今天讀過一條這個標的的線" in out, '"none" while a line on this symbol was read today: tested, and the reply has to say it was not compared', refused or out[-300:])
refused, _, wrote = backtest("made_up", DRAWING="my line", **use)
check(refused and not wrote, "a name `tell` never gives: refused", refused)
refused, out, wrote = backtest("moved_here", DRAWING="0123456789", **use)
check(refused is None and wrote and "not compared" in out, "a strategy brought from another machine, though a line on this symbol was read here today: runs, and says it was not compared", refused)
src = SRC
for k, v in {"STRATEGY_NAME": "picked", "VERSION_NOTE": "照你畫的方式"}.items():
    src = re.sub(rf"(?m)^{k}(\s*)= .*$", lambda m: f"{k}{m[1]}= {v!r}", src)
runner.LIBRARY_PICKS = WS / "state" / "library_picks.json"
runner.LIBRARY_PICKS.write_text(json.dumps({hashlib.sha256(src.encode()).hexdigest(): {"id": 7, "at": time.time() * 1000}}))
refused, _, wrote = backtest("picked")
check(refused is None and wrote and (WS / "strategies" / "picked" / "source.json").exists(), "a library strategy downloaded by the app, before its source.json is there: runs, and is still claimed", refused)
heads.clear()
refused, out, wrote = backtest("too_late", bars=BARS.iloc[a1 + 5:], DRAWING=name, **use)
check(refused is None and wrote and "NOT COMPARED" in out and "AFTER THE RESULT" in out and "這段回測期間沒有包含你畫的整段" in out and heads and "沒跟你畫的線比對" in (heads[0][0] or ""),
      "a period that starts after the drawing: runs, and the reply and the heading say the two were not compared", (refused, heads, out[-300:]))
refused, _, wrote = backtest("too_late_other", bars=BARS.iloc[a1 + 5:], DRAWING=name, **{**use, "SWING_K": use["SWING_K"] + 3})
check(refused and "START" not in refused and not wrote, "…the closest settings are asked for all the same, never another period", refused)
unsaid = tell([(a1, ends[0][1] * 1.0001), ends[1]], said=None)
refused, _, wrote = backtest("unsaid", DRAWING=unsaid[1], **(unsaid[0]["use"] or use))
check("said=" in unsaid[2] and refused and "said=" in refused and not wrote, "tell without what the user said: asks for it, and the backtest is refused", refused)

shutil.move(D.DRAWN_DIR, D.DRAWN_DIR + ".away")
refused, _, wrote = backtest("never_told", note="", **use)
check(refused and "DRAWING" in refused and not wrote, "`tell` never called, no note, nothing written down: refused all the same", refused)
refused, out, wrote = backtest("only_words", note="", DRAWING="none", **use)
check(refused is None and wrote and "NOT COMPARED" not in out, '"none" and nothing read today: a line rule asked for in words, no word about a drawing', refused or out[-300:])
bare = re.sub(r"(?m)^DRAWING .*\n", "", SRC)
assert bare != SRC
refused, out, wrote = backtest("before_drawing", src=bare, **use)
check(refused is None and wrote and "no DRAWING" in out, "a strategy written before there was a DRAWING, copied to a new machine: runs, with a hint", refused or out[-300:])
shutil.move(D.DRAWN_DIR + ".away", D.DRAWN_DIR)
refused, out, wrote = backtest("line_dropped", src=bare, **use)
check(refused is None and wrote and "今天讀過一條這個標的的線" in out, "no DRAWING in the file and a line read today: runs, the reply has to say it was not compared", refused or out[-300:])

# a falling line under the lows is not the rising one the example draws by default
fl = next(q for q in (D.swing_lines(BARS, "low", 10, 120, rising=False),) if q["id"].any())
hits = [i for i in range(300, len(BARS)) if fl["id"].iat[i] and fl["id"].iat[i] != fl["id"].iat[i - 1] and fl["a2"].iat[i] - fl["a1"].iat[i] > 25]
for i in hits:
    ends2 = [(int(fl[c].iat[i]), BARS["Low"].iat[int(fl[c].iat[i])]) for c in ("a1", "a2")]
    f2, name2, _ = tell(ends2, said="")
    if f2["like"] == "same" and f2["use"]["RISING"] is False:
        break
f2, name2, _ = tell(ends2, said="")
check(f2["use"]["RISING"] is False and f2["use"]["SIDE"] == "low", "a falling line under the lows is read as one", f2["use"])
refused, _, wrote = backtest("falling", DRAWING=name2, ENTRY="bounce", **f2["use"])
check(refused is None and wrote, "…built with RISING = False: a result", refused)
refused, _, wrote = backtest("falling_left_out", DRAWING=name2, ENTRY="bounce", **{k: v for k, v in f2["use"].items() if k != "RISING"})
check(refused and "RISING = False" in refused and not wrote, "…with RISING left out, the rule draws rising lines: refused", refused)
refused, _, wrote = backtest("moved_offset", DRAWING=name, **{**use, "KIND": "slope", "PITCH": 0.0, "OFFSET": 9.0})
check(refused and not wrote, "a constant `use` does not name, changed: refused", refused)

# two lines, in on one and out on the other
at2 = next(i for i in range(at, len(BARS)) if (D.swing_lines(BARS, "low", use["SWING_K"], use["LOOKBACK"])["id"].iat[i]))
low = D.swing_lines(BARS, "low", use["SWING_K"], use["LOOKBACK"])
exit_ = [(int(low["a1"].iat[at2]), BARS["Low"].iat[int(low["a1"].iat[at2])]), (int(low["a2"].iat[at2]), BARS["Low"].iat[int(low["a2"].iat[at2])])]
second = tell(exit_, said="", asked="exit")[1]
refused, out, wrote = backtest("two_lines", DRAWING=[name, second], **use)
check(refused is None and wrote and "出場那條線" not in out and "規則畫" not in out, "a line to get in on and one to get out on, both the rule's: no word about a difference, but for where the first runs now", refused or out[-400:])
away = tell([(i, p * 0.8) for i, p in exit_], said="", asked="exit")[1]
refused, out, wrote = backtest("two_lines_off", DRAWING=[name, away or second], **use)
check(not away or (refused is None and wrote and "出場那條線" in out), "…the second far from the rule's: said, never refused", refused or out[-400:])

# later versions may move away: they say so
refused, out, wrote = backtest("as_drawn", DRAWING=name, **far_k)
check(refused is None and wrote and "AFTER THE RESULT" in out and "規則畫" in out, "a later version with another line: a result, and the sentence that says so", refused or out[-300:])
refused, out, wrote = backtest("as_drawn", DRAWING=name, ENTRY="retest", **use)
check(refused is None and wrote and "NOT LIKE" in out and "你說的是突破進場，這一版測的是回踩進場。" in out, "…waiting for a retest where the user said break: runs, and says so", refused or out[-300:])
refused, out, wrote = backtest("as_drawn", src=short, DRAWING=name, **use)
check(refused is None and wrote and "你說要做多，這一版也會做空。" in out, "…going short where the user said long: runs, and says so", refused or out[-300:])
refused, out, wrote = backtest("as_drawn", DRAWING=name, **{**use, "KIND": "fib", "OPTIONS": {}})
check(refused is None and wrote and "NOT COMPARED" in out and "換成另一種規則" in out, "…another kind of rule altogether: runs, not compared, and says so", refused or out[-300:])
refused, _, wrote = backtest("as_drawn", DRAWING=name2, **far_k)
check(refused and not wrote, "another drawing in the same strategy: held to it like a first version", refused)
refused, _, wrote = backtest("as_drawn", DRAWING=name2, ENTRY="bounce", **f2["use"])
check(refused is None and wrote, "…built with its settings: a result", refused)
refused, out, wrote = backtest("as_drawn", DRAWING=name2, ENTRY="bounce", **{**f2["use"], "SWING_K": f2["use"]["SWING_K"] + 9})
check(refused is None and wrote, "…and from then on later versions may move away again", refused)
refused, _, wrote = backtest("as_drawn", DRAWING=None, **use)
check(refused and not wrote, "DRAWING taken out of a strategy that had one: refused", refused)
real = D._measure
def broken(*a, **k):
    raise KeyError("x")
D._measure = broken
refused, _, wrote = backtest("cannot", DRAWING=name, **use)
check(refused and "could not be compared" in refused and not wrote, "a first version whose comparison breaks: refused, never compared is not done", refused)
refused, out, wrote = backtest("as_drawn", DRAWING=name2, ENTRY="bounce", **f2["use"])
check(refused is None and wrote and "這一版沒有跟你畫的線比對。" in out, "…a later one runs and says it was not compared", refused or out[-300:])
D._measure = real
# a second line added to a strategy: the first is not held to its settings again
own_change = {**use, "SWING_K": use["SWING_K"] + 9}
check(backtest("two_lines", DRAWING=name, **use)[2] and backtest("two_lines", DRAWING=name, **own_change)[2], "a later version with the user's own change")
refused, _, wrote = backtest("two_lines", DRAWING=[name, name2], **own_change)
check(refused is None and wrote, "…then an exit line is added: the change they made stays", refused)
# the sentence that the two were not compared comes before anything else it has to say
refused, out, wrote = backtest("two_lines", bars=BARS.iloc[a1 + 5:], src=short, DRAWING=[name, name2], **use)
told = out.split("AFTER THE RESULT in the reply, word for word:\n")[-1].strip()
check(refused is None and told.startswith("這段回測期間沒有包含你畫的整段") and "這一版也會做空" in told, "…not compared and going the wrong way: not compared comes first", refused or told[:200] + " … " + out[:400])
refused, _, wrote = backtest("late_other_line", bars=BARS.iloc[a1 + 5:], src=moved, DRAWING=name, **use)
check(refused and "LINE column" in refused and not wrote, "a period after the drawing: the rule still has to be the one of its constants", refused)
(WS / "strategies" / "installed").mkdir(parents=True)
(WS / "strategies" / "installed" / "source.json").write_text('{"marketplace_id": 1}')
refused, _, wrote = backtest("installed", **use)
check(refused is None and wrote, "a library install is its author's drawing: never refused", refused)
os.environ["BLAVE_QUIET"] = "1"
refused, out, wrote = backtest("quiet", DRAWING=name, **far_k)
del os.environ["BLAVE_QUIET"]
check(refused is None and wrote and "AFTER THE RESULT" not in out, "a quiet re-run refuses nothing and says nothing", refused)

# the same bars adjusted for dividends: the drawing moves with them
adj = BARS.copy()
adj[["Open", "High", "Low", "Close"]] *= 0.7
refused, _, wrote = backtest("adjusted", bars=adj, DRAWING=name, **use)
check(refused is None and wrote, "bars 30% lower all along (dividends): the same line, no refusal", refused)

# drawn far from every swing: tested, and the reply opens with it
height = D._height(BARS, [(a1, ends[0][1]), (a2, ends[1][1])])
got = None
for mult in (0.12, 0.2, 0.3, 0.45, 0.6):
    for lean in (1, -1):
        got = tell([(a1, ends[0][1] + mult * height), (a2, ends[1][1] + mult * height * (1 - lean))], said="", asked="words way")
        if got[0]["like"] == "far" and not got[0]["use"].get("OFFSET"):
            break
    if got[0]["like"] == "far" and not got[0]["use"].get("OFFSET"):
        break
found, far_name, said = got
check(found["like"] == "far" and "AFTER THE RESULT" in said, "a line no rule comes near is said to be far", (found["like"], found["why"], said))
far_line = D.noted(far_name)["say"]
pending = tell([(D._positions(BARS.index, D.noted(far_name)["points"])[n][0], D.noted(far_name)["points"][n]["price"]) for n in (0, 1)], said="")
check("ASK: no strategy file" in pending[2] and pending[1] is None and D.noted(far_name)["ask"], "…the user is asked before it is tested", pending)
const = dict(DRAWING=far_name, ENTRY="break" if found["use"]["SIDE"] == "high" else "bounce", **found["use"])
refused, _, wrote = backtest("not_answered", note="最接近的畫法", **const)
check(refused and "has not answered" in refused and not wrote, "…a backtest before they have answered: refused, no result", refused)
for name_, more in (("no_constant", {"src": bare}), ("no_drawing", {"note": "", "DRAWING": "none"})):
    refused, _, wrote = backtest(name_, **more, **use)
    check(refused is None and wrote, f"…a strategy that is not for that drawing runs meanwhile, as before ({name_})", refused)
check(tell([(D._positions(BARS.index, D.noted(far_name)["points"])[n][0], D.noted(far_name)["points"][n]["price"]) for n in (0, 1)], said="", asked="words way unlike")[1] == far_name, "…answered: the same name, now for the strategy", far_name)
heads.clear()
again = tell([(D._positions(BARS.index, D.noted(name)["points"])[n][0], D.noted(name)["points"][n]["price"]) for n in (0, 1)], said="rising")
v_ = dict(DRAWING=name, **use)
refused, _, wrote = backtest("as_drawn_then", **v_)
check("ASK" in again[2] and refused and refused.count("   - ") == 1 and "has not answered" in refused and not wrote, "a later version, and a new question about the same drawing: refused too, for that alone", (again[2], refused))
os.environ["BLAVE_QUIET"] = "1"
refused, _, wrote = backtest("as_drawn_then", **v_)
del os.environ["BLAVE_QUIET"]
check(refused is None and wrote, "…a quiet re-run is not", refused)
for name_, more in (("before_drawing", {"src": bare}), ("from_words", {"note": "", "DRAWING": "none"})):
    refused, _, wrote = backtest(name_, **more, **use)
    check(refused is None and wrote, f"…nor a later version of a strategy without that drawing ({name_})", refused)
check(D.compare(BARS, pd.Series(0.0, index=BARS.index), {**D.RULE, **use}, {**D.noted(name), "ask": "words"}, first=False, entry=False)["refuse"] == [], "…nor the line it gets out on")
tell([(D._positions(BARS.index, D.noted(name)["points"])[n][0], D.noted(name)["points"][n]["price"]) for n in (0, 1)], said="long break")
check(backtest("as_drawn_then", **v_)[2], "…answered: it runs")
heads.clear()
far_at = [(D._positions(BARS.index, [p])[0][0], p["price"]) for p in D.noted(far_name)["points"]]
tell(far_at, said="", asked="words way")         # asked twice about other things: not about this
refused, out, wrote = backtest("far", note="最接近的畫法", DRAWING=far_name, ENTRY="break" if found["use"]["SIDE"] == "high" else "bounce", **found["use"])
line = far_line[0]
check(refused is None and wrote and "AFTER THE RESULT" in out and line in out and re.search(r"端|水平線|畫不出", line), "…tested all the same, and the backtest prints the sentence to open with", (refused, line))
check(heads and "跟你畫的" in (heads[0][0] or ""), "…and the chart's heading says it too", heads)
_, _, said = tell(far_at, said="", asked="words way unlike")
heads.clear()
refused, out, wrote = backtest("far_told", note="最接近的畫法", DRAWING=far_name, ENTRY="break" if found["use"]["SIDE"] == "high" else "bounce", **found["use"])
check("NOT ALIKE" in said and line not in said and refused is None and wrote and line not in out and heads and "跟你畫的" in (heads[0][0] or ""),
      "the question they answered said how it differs: not said again, the chart's heading still does", (said, out[-400:], heads))

# a horizontal line the rule only used to go by: said first, with both prices; a period that ends inside the drawing
low = D.swing_lines(BARS, "low", 10, 200, "slope")["line"]
was = float(low[low.notna()].iloc[len(low[low.notna()]) // 2])
lv, lv_name, said = tell([(a1, was)], kind="level", said="long bounce")
refused, out, wrote = backtest("level", DRAWING=lv_name, ENTRY="bounce" if lv["use"]["SIDE"] == "low" else "break", **lv["use"])
check(refused is None and wrote and (lv["like"] == "similar") == ("不會固定用你畫的價位" not in said and "找不到" not in said) == ("NOT LIKE" not in out), "a level: the backtest says what `tell` said about where the rule is now", (lv, refused, out[-300:]))
moved_on = BARS.copy()
moved_on[["Open", "High", "Low", "Close"]] = moved_on[["Open", "High", "Low", "Close"]].to_numpy() * np.linspace(1, 1.6, len(BARS))[:, None]
rec = {**D.noted(lv_name), "like": "similar", "say": None}
own = {**D.RULE, **lv["use"], "ENTRY": "bounce"}
flat = D.compare(moved_on.assign(LINE=D.rule_lines(moved_on, own)[lv["use"]["SIDE"] == "high"]["line"]), pd.Series(0.0, index=moved_on.index), own, {**rec, "close": [float(moved_on["Close"].iloc[a1])]})
check(flat["say"] and flat["say"][0].startswith("你畫在 ") and flat["head"] == ("線不在你畫的價位", "line not at the price you drew"), "…called similar once, and the rule has moved on since: said too, in the heading as well", flat)
out_ = D.compare(moved_on, pd.Series(0.0, index=moved_on.index), own, {**rec, "close": [float(moved_on["Close"].iloc[a1])]}, entry=False)
check(out_["say"] and out_["say"][0].startswith("出場那條線：你畫在 ") and out_["head"] == ("出場線不在你畫的價位", "exit line not at the price you drew"), "…the line it gets out on: named so in both", out_)
check(out_["another"] is False, "…that is about the exit: the end of the reply still says what the entry line did", out_)
here, here_name, _ = tell([(a1, float(low.iloc[-1]))], kind="level", said="long bounce")
own = {**D.RULE, **here["use"], "ENTRY": "bounce"}
lined = BARS.assign(LINE=D.rule_lines(BARS, own)[here["use"]["SIDE"] == "high"]["line"])
still = pd.Series(0.0, index=BARS.index)
stale = {**D.noted(here_name), "like": "far", "elsewhere": True, "say": ["你畫在 1，規則現在用的水平支撐卻在 2。", "-"]}
check(here["like"] == "similar" and D.compare(lined, still, own, stale)["say"] is None, "it went by another line when the drawing was read, by theirs now: the old sentence is not repeated", (here, D.compare(lined, still, own, stale)))
tilted = D.compare(lined, still, {**own, "KIND": "trend"}, D.noted(here_name), first=False)
check(not tilted["compared"] and "水平" not in tilted["say"][0], "a horizontal line, a later version with a trend line: nothing about a horizontal one", tilted)
refused, out, wrote = backtest("ends_inside", bars=BARS.iloc[:a2 - 8], DRAWING=name, **use)
check(refused is None and wrote and "這段回測期間沒有包含你畫的整段" in out, "a period that ends before the drawing does: runs, not compared", refused or out[-300:])
refused, out, wrote = backtest("one_bar_short", bars=BARS.iloc[:a2 - 1], DRAWING=name, **use)
check("沒有包含" not in out, "…a bar or two short, the one still open when it was read: not for that", refused or out[-300:])
code = SRC.replace("DRAWING       = None", 'DRAWING       = [\n    "aaaaaaaaaa",      # in\n    "bbbbbbbbbb",\n]')
assert code != SRC
from lib.strategy import load_index, versions_dir
at_ = versions_dir("two_lines") / f"v{int(load_index('two_lines')['current'])}.json"
kept = at_.read_text(encoding="utf-8")
at_.write_text(json.dumps({**json.loads(kept), "code": code}), encoding="utf-8")
check(runner._drawing_before("two_lines") == ["aaaaaaaaaa", "bbbbbbbbbb"], "a DRAWING written over several lines is read", runner._drawing_before("two_lines"))
at_.write_text(kept, encoding="utf-8")

# a freehand stroke has no line: did the rule act there?
stroke = tell([(500, 1.0), (520, 0.9), (540, 1.0)], kind="other", said="long")[1]
idx = BARS.index
hold = lambda a, b: pd.Series(np.where((np.arange(len(idx)) >= a) & (np.arange(len(idx)) < b), 1.0, 0.0), index=idx)
cmp = lambda pos: D.compare(BARS, pos, {}, D.noted(stroke))
check(cmp(hold(530, 560)) == {"refuse": [], "say": None, "head": None, "compared": True, "another": False, "unseen": None}, "a rule that got in where they drew: nothing to say", cmp(hold(530, 560)))
check(cmp(hold(700, 720))["say"] and cmp(-hold(530, 560))["refuse"], "one that never got in there says so; the wrong way round is refused")
check(cmp(hold(700, 720))["head"] == ("跟你畫的不太一樣", "not much like your drawing"), "…under the heading that is not about a price", cmp(hold(700, 720)))

os.chdir(cwd)
shutil.rmtree(WS, ignore_errors=True)
# `tell` called it the same, the backtest has none of it: the chart opens elsewhere, never without a word
sys.path.insert(0, os.path.join(ROOT, "tests"))
from _drawings_made import MARKETS, Gen


def unseen(kinds, want, seed=5, most=1500):
    """The first made-up drawing the rule is the same as and `compare` finds `want` for: (its bars, the drawing's name, constants, `tell`'s text)."""
    rng = np.random.default_rng(seed)
    gens = [Gen(df, rng, hand) for market, df in MARKETS.items() if "USDT" in market for hand in ("careful", "sloppy")]
    for n in range(most):
        got = gens[n % len(gens)].make(kinds[n % len(kinds)])
        if got is None:
            continue
        df = gens[n % len(gens)].df.iloc[:got[1]["last"] + 4 + n % 4]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            f = D.tell(df, dict(got[0], symbol="BINANCE:BTCUSDT.P"), said="long break")
        name = re.search(r'DRAWING = "(\w+)"', out.getvalue())
        if f["like"] != "same" or not name:
            continue
        ex = importlib.util.module_from_spec(spec := importlib.util.spec_from_file_location("ex_unseen", os.path.join(ROOT, "examples", "drawn_line", "strategy.py")))
        spec.loader.exec_module(ex)
        vars(ex).update(f["use"], ENTRY="break")
        x = ex._add_indicators(df, ex.SWING_K, ex.LOOKBACK)
        s = ex.compute_signals(x, swing_k=ex.SWING_K, lookback=ex.LOOKBACK)
        if (s != 0).any() and D.theirs(x, s, vars(ex), D.noted(name[1]))[0] is None and D._unseen(x, s, vars(ex), D.noted(name[1])) == want and "圖上那次" not in out.getvalue():
            return df, name[1], f["use"], out.getvalue()


for want, zh in (("never", "照規則找不到你畫的這個三角形，所以測的是一般的三角形。"), ("had", "規則用過你畫的這一段，但沒有照它進場。")):
    got = unseen(("triangle", "triangle_turns"), want)
    check(got is not None, f"a drawing of the kind that was silent: {want}")
    df, name, use, said = got
    refused, out, wrote = backtest("unseen_" + want, bars=df, DRAWING=name, **use)
    check(refused is None and wrote and "opens on the latest" in out and out.count(zh) == 1 and zh not in said, f"{want}: the reply is given the sentence, once", refused or out[-1500:])
    check(("AFTER THE RESULT" in out) == (want == "never"), f"{want}: …where it belongs", out[-1500:])
rec = D.noted(name)
D._unseen, was = (lambda *a: 1 / 0), D._unseen
refused, out, wrote = backtest("unseen_broken", bars=df, DRAWING=name, **use)
D._unseen = was
check(refused is None and wrote and "opens on the latest" in out, "it could not be looked for: the backtest still stands", refused or out[-600:])

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
