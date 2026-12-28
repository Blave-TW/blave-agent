"""The chart that goes into the chat: a three-line heading on a temp copy (spec clarify-form-v2-2026-12-16 A).

  - line 2, four kinds: single symbol vs buy-and-hold on Sharpe (total return when a Sharpe is missing or it never
    traded), portfolio vs a named benchmark (BTCUSDT → BTC), portfolio vs random portfolios, no benchmark;
    whole percents, thousands separators, a real minus, −0.4 → 0%, −0.004 → 0.00; the widest one is not cut
  - line 1, five cases in order: closing rerun (PUSH_CHART) / untouched library install / new version /
    same-code rerun / no version number
  - language: BLAVE_UI_LANG zh / cn → Chinese, other → English, unset → Chinese; runtime ui_lang_env
  - the drawing: same pixel size with and without the heading, no missing glyph, an over-long code is cut
    with an ellipsis, a heading that fails to draw falls back to the plain title
  - a real backtest (Type A and C): pnl.png drawn without a heading, the pushed copy with one, outside the strategy
    folder, the same file to Telegram, removed afterwards; a muted rerun draws no second copy; a
    plotter that refuses headline= (half-updated lib) still pushes pnl.png

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_chart_headline.py
"""
import contextlib
import io
import json
import logging
import os
import re
import sys
import tempfile
import warnings
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_TURN_ID", "BLAVE_MODE", "BLAVE_QUIET", "BLAVE_PUSH_CHART", "BLAVE_UI_LANG"):
    os.environ.pop(k, None)

import numpy as np
import pandas as pd

import lib.analysis as analysis
import lib.notify as notify
import lib.runner as runner
import lib.strategy as strategy

runner.dotenv_values = lambda *a, **k: {}
fails = 0


def check(cond, msg, detail=""):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg + ("" if cond or not detail else f"  → {detail}"))
    fails += (not cond)


H = runner._chart_headline
A = {"Total Return [%]": 662.4, "Benchmark Return [%]": 819.2, "Sharpe Ratio": 0.8712, "Benchmark Sharpe Ratio": 0.8, "Trades": 48}
A_OLD = {"Total Return [%]": 126.4, "Benchmark Return [%]": 412.2, "Sharpe Ratio": 0.87}   # before Benchmark Sharpe Ratio existed

# ── line 2 ──
check(H(A, 1, "new", "breakout", zh=True) == ("第 1 版，還沒檢查完", "Sharpe 0.87，單純持有 0.80", "breakout"),
      "single symbol, zh: Sharpe vs buy-and-hold's Sharpe, three lines")
check(H(A, 1, "new", "breakout", zh=False)[:2] == ("v1, checks not finished", "Sharpe 0.87, buy and hold 0.80"), "…and in English")
check(H(A_OLD, 1, "new", "x", zh=True)[1] == "總報酬 126%，單純持有 412%"
      and H(A_OLD, 1, "new", "x", zh=False)[1] == "Return 126%, buy and hold 412%", "no Benchmark Sharpe Ratio (older file): the total return line")
check(all(H({**A, k: v}, 1, "new", "x", zh=True)[1] == "總報酬 662%，單純持有 819%"
          for k in ("Sharpe Ratio", "Benchmark Sharpe Ratio") for v in (None, float("nan"), float("inf"))),
      "either Sharpe None / NaN / inf: the total return line")
check(H({**A, "Sharpe Ratio": -1.234, "Benchmark Sharpe Ratio": -0.3}, 1, "new", "x", zh=True)[1] == "Sharpe −1.23，單純持有 −0.30",
      "negative Sharpe with U+2212, two decimals")
check(H({**A, "Sharpe Ratio": -0.004, "Benchmark Sharpe Ratio": -0.0049}, 1, "new", "x", zh=False)[1] == "Sharpe 0.00, buy and hold 0.00",
      "−0.004 is 0.00, not −0.00")
check(H({**A, "Sharpe Ratio": 0.0}, 1, "new", "x", zh=True)[1] == "Sharpe 0.00，單純持有 0.80", "a measured 0.0 is a value, not a missing one")
check(H({**A, "Total Return [%]": 0.0, "Sharpe Ratio": 0.0, "Trades": 0}, 1, "new", "x", zh=True)[1] == "總報酬 0%，單純持有 819%",
      "never traded: the total return line, not a Sharpe of 0.00")
C_BH = {"Total Return [%]": 126.0, "Sharpe Ratio": 1.1, "Trades": 30, "benchmark_bh": {"ret_pct": 410.4, "symbol": "0050", "sharpe_ratio": 0.9}}
check(H(C_BH, 2, "plain", "rot", zh=True)[1] == "總報酬 126%，單純持有 0050 410%", "portfolio vs a named benchmark: total return, its Sharpes stay out")
check(H({"Total Return [%]": 5, "benchmark_bh": {"ret_pct": 7, "symbol": "BTCUSDT"}}, 2, "plain", "x", zh=False)[1]
      == "Return 5%, buy and hold BTC 7%", "BTCUSDT is written BTC")
C_RND = {"Total Return [%]": 126.0, "Sharpe Ratio": 1.1, "Trades": 30, "benchmark_strategy_ret_pct": 62.3, "benchmark_strategy_sharpe_pct": 70.0}
check(H(C_RND, 1, "new", "rot", zh=True)[1] == "總報酬 126%，贏過 62% 的隨機組合"
      and H(C_RND, 1, "new", "rot", zh=False)[1] == "Return 126%, beat 62% of random portfolios", "portfolio vs random portfolios")
check(H({"Total Return [%]": 126.0}, 1, "new", "x", zh=True)[1] == "總報酬 126%", "no benchmark: the return alone")
check(H({"Total Return [%]": 3.0, "Benchmark Return [%]": None}, 1, "new", "x", zh=True)[1] == "總報酬 3%",
      "single symbol whose benchmark is None: the return alone")
check(H({"Total Return [%]": 1.0, "benchmark_bh": None}, 1, "new", "x", zh=True)[1] == "總報酬 1%",
      "portfolio with benchmark_bh None and no random benchmark: the return alone")
check(H({"Total Return [%]": 12345.4, "Benchmark Return [%]": 123456.0}, 1, "new", "x", zh=True)[1]
      == "總報酬 12,345%，單純持有 123,456%", "thousands separators")
check(H({"Total Return [%]": -36.6, "Benchmark Return [%]": -0.4}, 1, "new", "x", zh=True)[1]
      == "總報酬 −37%，單純持有 0%", "negative with U+2212; −0.4 rounds to 0%, not −0%")
check(H({"Total Return [%]": None}, 1, "new", "x", zh=True) == ("第 1 版，還沒檢查完", None, "x"), "no return: no line 2")

# ── line 1 ──
check([H(A, 4, st, "x", zh=True)[0] for st in ("kept", "new", "plain", None)] == ["留下第 4 版", "第 4 版，還沒檢查完", "第 4 版", None]
      and H(A, 4, "kept", "x", zh=False)[0] == "Kept v4" and H(A, 4, "plain", "x", zh=False)[0] == "v4",
      "first-line wording, both languages")
check(H(A, None, "new", "x", zh=True)[0] is None, "no version number → no first line")

WS = Path(tempfile.mkdtemp(prefix="chart-head-"))
os.chdir(WS)
runner._REPO_ROOT = WS
strategy._REPO_ROOT = WS
NAME = "headcheck"
SRC = WS / "strategies" / NAME / "strategy.py"
SRC.parent.mkdir(parents=True)
(WS / "manager").mkdir()
(WS / "manager" / "portfolio_config.json").write_text(json.dumps({"amounts": {}, "exchanges": {}}))

n = 600
idx = pd.date_range("2024-01-01", periods=n, freq="h")
close = pd.Series(100 + np.cumsum(np.sin(np.arange(n) / 7.0) + 0.05), index=idx)
DF = pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * 0.999, "Close": close, "Volume": 1.0}, index=idx)
SIG = pd.Series(np.where(np.arange(n) % 40 < 20, 1.0, 0.0), index=idx)

draws, pushes, tg = [], [], []
_real_plot = runner.plot_pnl


def spy_plot(*a, **k):
    draws.append((k.get("output_path"), k.get("headline")))
    return _real_plot(*a, **k)


runner.plot_pnl = spy_plot
notify.report_photo_web = lambda path, caption=None: pushes.append((path, Path(path).is_file()))
notify.send_photo = lambda path, caption=None: tg.append(path)


def backtest(code, env=None):
    SRC.write_text(code, encoding="utf-8")
    saved = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    draws.clear(), pushes.clear(), tg.clear()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            runner.run({"STRATEGY_NAME": NAME, "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01",
                        "FEE": 0.0005, "MCPT": False, "__file__": str(SRC)},
                       lambda hdrs: DF, lambda d: SIG, send_telegram_fn=lambda m: None)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


saved_png = str(SRC.parent / "pnl.png")
backtest("# v1\nMCPT = False\n")
check(len(draws) == 2 and draws[0] == (saved_png, None), "pnl.png is drawn first, with no heading (plain title kept)", draws)
push = draws[1][0] if len(draws) == 2 else ""
_st = json.loads((SRC.parent / "stats.json").read_text(encoding="utf-8"))
want_line = f"Sharpe {_st['Sharpe Ratio']:.2f}，單純持有 {_st['Benchmark Sharpe Ratio']:.2f}".replace("-", "−")
check(len(draws) == 2 and Path(push).name == "pnl.png" and Path(push).parent != SRC.parent
      and draws[1][1] == ("第 1 版，還沒檢查完", want_line, NAME) and re.fullmatch(r"Sharpe −?\d+\.\d\d，單純持有 −?\d+\.\d\d", want_line), "first backtest: the pushed copy is a temp pnl.png with 「第 1 版，還沒檢查完」", draws)
check(pushes == [(push, True)] and tg == [push] and not Path(push).parent.exists(),
      "the chat and Telegram get that same copy; its folder is gone after the run", (pushes, tg))

backtest("# v1\nMCPT = False\n")
check(len(draws) == 2 and draws[1][1][0] == "第 1 版", "same code again: 「第 1 版」, no check status", draws)
backtest("# v2\nMCPT = False\n")
check(len(draws) == 2 and draws[1][1][0] == "第 2 版，還沒檢查完", "edited code: a new version, 「第 2 版，還沒檢查完」", draws)
backtest("# v2\nMCPT = False\n", {"BLAVE_UI_LANG": "en"})
check(len(draws) == 2 and draws[1][1][0] == "v2" and re.fullmatch(r"Sharpe −?\d+\.\d\d, buy and hold −?\d+\.\d\d", draws[1][1][1]), "BLAVE_UI_LANG=en → English", draws)
backtest("# v2\nMCPT = False\n", {"BLAVE_UI_LANG": "cn"})
check(len(draws) == 2 and draws[1][1][0] == "第 2 版", "BLAVE_UI_LANG=cn → Chinese", draws)

backtest("# v2\nMCPT = False\n", {"BLAVE_QUIET": "1", "BLAVE_MODE": "backtest"})
check(len(draws) == 1 and draws[0] == (saved_png, None) and pushes == [] and tg == [],
      "a muted rerun (restore button): pnl.png only, no second drawing, nothing pushed", draws)
backtest("# v2\nMCPT = False\n", {"BLAVE_QUIET": "1", "BLAVE_MODE": "backtest", "BLAVE_PUSH_CHART": "1"})
check(len(draws) == 2 and draws[1][1][0] == "留下第 2 版" and len(pushes) == 1,
      "the closing rerun (BLAVE_PUSH_CHART=1): 「留下第 2 版」", draws)

# untouched library install: source.json, and every version is this code
(SRC.parent / "source.json").write_text('{"marketplace_id": 7}')
backtest("# v2\nMCPT = False\n")
check(draws[1][1][0] == "第 2 版", "source.json but other versions differ: a plain re-run, 「第 2 版」", draws)
LIB = "libpick"
LSRC = WS / "strategies" / LIB / "strategy.py"
LSRC.parent.mkdir(parents=True)
code = b"# lib\nMCPT = False\n"
LSRC.write_bytes(code)
_chs = runner._chart_version_state
check(_chs(LIB, LSRC.parent, code, 1, 0) == "new", "library pick before source.json: its first backtest is new")
(LSRC.parent / "source.json").write_text('{"marketplace_id": 7}')
vd = strategy.versions_dir(LIB)
os.makedirs(vd, exist_ok=True)
(Path(vd) / "index.json").write_text(json.dumps({"v": 1, "counter": 1, "current": 1,
                                                 "items": [{"n": 1, "code_hash": strategy.code_hash(code)}]}))
check(_chs(LIB, LSRC.parent, code, 1, 0) == "plain", "untouched library install (source.json, all versions this code): no check status")
check(_chs(LIB, LSRC.parent, b"# edited\n", 2, 1) == "new", "library install edited: the new version says 還沒檢查完")
_drawn = lambda note: b"from lib.drawings import swing_lines\n" + f"VERSION_NOTE = {note}\n".encode()
check([_chs("drawn", LSRC.parent.parent / "drawn", _drawn(n), 4, 3) for n in ('"照你畫的方式"', '"As drawn"  # x', "'照你畫的方式'", '"類似的畫法"', '"Similar to what you drew"', '"最接近的畫法"', '"The closest rule to what you drew"',
      '"照你畫的形狀，跌幅取一半"', '"照你畫的形狀，漲幅取一半"', '"The shape you drew, half the drop"', '"The shape you drew, half the rise"')] == ["plain"] * 11
      and _chs("drawn", LSRC.parent.parent / "drawn", 'import pandas as pd\nVERSION_NOTE = "照你畫的方式"\n'.encode(), 4, 3) == "plain",
      "a user's drawing tested as drawn, an arrow or a freehand stroke without lib.drawings too: one backtest and done, the heading does not say more checks are coming")
check([_chs("drawn", LSRC.parent.parent / "drawn", c, 4, 3) for c in (_drawn('"照你畫的方式，加 200 根均線"'), _drawn('"照你畫的形狀，跌幅取一半，加 200 根均線"'), _drawn('""'), '# VERSION_NOTE = "照你畫的方式"\n'.encode())] == ["new"] * 4,
      "…a version with anything added, no note, or only a comment: still 還沒檢查完")
os.environ["BLAVE_PUSH_CHART"] = "1"
check(_chs(LIB, LSRC.parent, code, 1, 0) == "kept", "the closing rerun wins over the library rule")
os.environ.pop("BLAVE_PUSH_CHART")
check(_chs(LIB, LSRC.parent, code, None, 0) is None and _chs(LIB, LSRC.parent, code, 3, None) == "plain",
      "no version → None; counter unreadable → no check status")

# index.json unreadable but blobs stored: the counter cannot be told → no check status (audit P3-1)
vi = Path(strategy.versions_dir(NAME)) / "index.json"
good = vi.read_bytes()
vi.write_text("{broken")
check(runner._version_counter(NAME) is None, "unreadable index beside v*.json → counter None (heading writes no check status)")
vi.write_bytes(good)
check(runner._version_counter("nosuch") == 0 and runner._version_counter(NAME) == json.loads(good)["counter"],
      "no versions yet → 0; a readable index → its counter")

# half-updated lib: a plotter that refuses headline= → pnl.png goes out as before
runner.plot_pnl = lambda *a, **k: (_ for _ in ()).throw(TypeError("headline")) if "headline" in k else _real_plot(*a, **k)
logging.disable(logging.WARNING)
backtest("# v2\nMCPT = False\n")
logging.disable(logging.NOTSET)
check(pushes == [(saved_png, True)] and tg == [saved_png], "heading copy fails → the saved pnl.png is pushed, run not failed", pushes)
runner.plot_pnl = _real_plot

# Type C: a portfolio against a named benchmark (0050), same temp-copy path
CN = 300
CIDX = pd.bdate_range("2023-01-02", periods=CN)
CCLOSE = pd.DataFrame(100 * np.exp(np.cumsum(np.random.default_rng(11).normal(0.0006, 0.012, (CN, 3)), axis=0)),
                      index=CIDX, columns=["2330", "2317", "2454"])
COPEN = CCLOSE.shift(1).fillna(CCLOSE.iloc[0])
_b_idx = pd.bdate_range("2022-12-01", "2025-12-31")
_bench = pd.Series(np.linspace(100, 150, len(_b_idx)), index=_b_idx)
runner._pick_benchmark = lambda *a, **k: ("0050", "0050_bh", True, lambda s, e: _bench[s:e])
_real_plot_c = runner.plot_pnl_portfolio


def spy_plot_c(*a, **k):
    draws.append((k.get("output_path"), k.get("headline")))
    return _real_plot_c(*a, **k)


runner.plot_pnl_portfolio = spy_plot_c
TC = WS / "strategies" / "tchead" / "strategy.py"
TC.parent.mkdir(parents=True)
TC.write_text("# c0\n", encoding="utf-8")
draws.clear(), pushes.clear(), tg.clear()
with contextlib.redirect_stdout(io.StringIO()):
    runner.run({"STRATEGY_NAME": "tchead", "INTERVAL": "1d", "START": "2023-01-02", "FEE": 0.001, "WARMUP": 20,
                "__file__": str(TC)}, lambda h: (CCLOSE.copy(), COPEN.copy()),
               lambda d: (np.full(d[0].shape, 1 / 3), pd.concat({"close": d[0], "open": d[1]}, axis=1)),
               send_telegram_fn=lambda m: None)
runner.plot_pnl_portfolio = _real_plot_c
cpush = draws[1][0] if len(draws) == 2 else ""
check(len(draws) == 2 and draws[0] == (str(TC.parent / "pnl.png"), None) and draws[1][1][0] == "第 1 版，還沒檢查完"
      and "，單純持有 0050 " in (draws[1][1][1] or ""), "Type C: pnl.png plain, the pushed copy says 單純持有 0050", draws)
check(pushes == [(cpush, True)] and tg == [cpush] and Path(cpush).parent != TC.parent and not Path(cpush).parent.exists(),
      "Type C: chat and Telegram get the temp copy, removed afterwards", (pushes, tg))

# ── the drawing ──
plt = analysis._plt()
cum = np.cumprod(1 + np.r_[0, np.diff(close.values) / close.values[:-1]] * SIG.values)
res = {"cum": cum, "position": SIG.values}
d = Path(tempfile.mkdtemp(prefix="chart-draw-"))
with warnings.catch_warnings(record=True) as w, contextlib.redirect_stdout(io.StringIO()):
    warnings.simplefilter("always")
    analysis.plot_pnl(DF, res, title="breakout", output_path=str(d / "plain.png"))
    analysis.plot_pnl(DF, res, title="breakout", output_path=str(d / "head.png"),
                      headline=("第 12 版，還沒檢查完", "總報酬 −12,345%，單純持有 123,456%", "很長的策略" * 40))
    analysis.plot_pnl_portfolio(pd.Series(SIG.values * 0.001, index=idx), DF[["Close"]], title="rot", output_path=str(d / "c0.png"))
    analysis.plot_pnl_portfolio(pd.Series(SIG.values * 0.001, index=idx), DF[["Close"]], title="rot", output_path=str(d / "c1.png"),
                                headline=(None, "Return 5%, beat 62% of random portfolios", "rot"))
from PIL import Image
sz = {f: Image.open(d / f).size for f in ("plain.png", "head.png", "c0.png", "c1.png")}
check(sz["plain.png"] == sz["head.png"] and sz["c0.png"] == sz["c1.png"], "same pixel size with and without the heading", sz)
missing = [str(x.message) for x in w if "missing from" in str(x.message) or "Glyph" in str(x.message)]
check(not missing, "no glyph missing (CJK, −, …, ，)", missing[:3])

# the saved file, at the dpi it is saved at: the heading's ink stays clear of the right edge
for nm, long_code in (("ascii", "breakout_" + "x" * 200), ("cjk", "很長的策略代號" * 30)):
    with contextlib.redirect_stdout(io.StringIO()):
        analysis.plot_pnl(DF, res, title="t", output_path=str(d / f"long_{nm}.png"), headline=("第 1 版", "總報酬 1%", long_code))
    px = np.asarray(Image.open(d / f"long_{nm}.png").convert("L"))
    head_in = 2 * analysis._HEADLINE_PAD_IN + sum(st[0] * analysis._HEADLINE_LEAD / 72 for st in analysis.HEADLINE_STYLE)
    band = px[: int(px.shape[0] * head_in / 8)]   # the heading, above the plot (plot_pnl is 8 inches tall)
    cols = np.where((band < 200).any(axis=0))[0]
    check(cols.size and cols.max() < px.shape[1] - 10, f"long {nm} code: the saved heading ends ≥ 10px inside the right edge",
          (int(cols.max()) if cols.size else None, px.shape[1]))

# the bold first line has a bold Chinese face to resolve to (designer clarify-a-chart-font: Heiti TC has none)
from matplotlib import font_manager as fm
chain = {w: [(str(f), getattr(f, "face_index", 0)) for f in fm.fontManager._find_fonts_by_props(
    fm.FontProperties(family=analysis.CJK_FONTS, weight=w))] for w in ("normal", "bold")}
cjk = {w: next((f for f in c if "PingFang" in f[0] or "NotoSansCJK" in f[0].replace(" ", "") or "JhengHei" in f[0].replace(" ", "")
                or "msjh" in f[0].lower()), None) for w, c in chain.items()}
if None in cjk.values() and sys.platform != "darwin":   # every Mac has PingFang TC: missing there = the list lost it
    print("  SKIP  bold Chinese face: none of PingFang TC / Noto Sans CJK / JhengHei on this machine", chain["normal"][:3])
else:
    check(cjk["bold"] != cjk["normal"], "bold and normal resolve to different Chinese faces (path, face index)", cjk)
check(chain["normal"][0][0] != chain["bold"][0][0] or "Noto" in chain["normal"][0][0],
      "digits and the minus come from Arial / Noto (Latin face first), bold has its own file", [c[0] for c in chain.values()])

fig, ax = plt.subplots(figsize=(14, 8))
analysis._draw_headline(fig, ax, ("第 1 版", "總報酬 1%", "x" * 400))
r = fig.canvas.get_renderer()
last = fig.texts[-1]
check(len(fig.texts) == 3 and last.get_text().endswith("…") and last.get_window_extent(r).x1 < fig.get_size_inches()[0] * fig.dpi,
      "an over-long code is cut with an ellipsis inside the figure", last.get_text()[-5:])
check([t.get_fontsize() for t in fig.texts] == [40, 40, 20] and fig.texts[0].get_fontweight() == "bold"
      and abs(fig.texts[0].get_position()[0] - ax.get_position().x0) < 1e-9, "40 bold / 40 / 20, flush with the plot's left edge")
plt.close(fig)
fig, ax = plt.subplots(figsize=(14, 8))
analysis._draw_headline(fig, ax, (None, "總報酬 1%", "x"))
check(len(fig.texts) == 2, "no first line → two lines")
plt.close(fig)

# two-digit negative Sharpes on both sides, wider than any real run
W = {**A, "Sharpe Ratio": -12.34, "Benchmark Sharpe Ratio": -12.34}
for zh in (True, False):
    want = H(W, 123, "new", "x", zh=zh)
    fig, ax = plt.subplots(figsize=(14, 8))
    analysis._draw_headline(fig, ax, want)
    check([t.get_text() for t in fig.texts] == list(want), f"widest Sharpe line {'zh' if zh else 'en'}: drawn whole, not cut", [t.get_text() for t in fig.texts])
    plt.close(fig)

_real_draw = analysis._draw_headline
analysis._draw_headline = lambda *a: (_ for _ in ()).throw(RuntimeError("font"))
titles = []
_set_title = plt.Axes.set_title
plt.Axes.set_title = lambda self, s, *a, **k: (titles.append(s), _set_title(self, s, *a, **k))[1]
logging.disable(logging.WARNING)
with contextlib.redirect_stdout(io.StringIO()):
    analysis.plot_pnl(DF, res, title="breakout", output_path=str(d / "fb.png"), headline=("a", "b", "c"))
logging.disable(logging.NOTSET)
plt.Axes.set_title = _set_title
analysis._draw_headline = _real_draw
check((d / "fb.png").stat().st_size > 0 and titles == ["breakout"], "heading fails to draw → the plain title, chart still saved", titles)

# ── language ──
for v, want in ((None, True), ("", True), ("zh", True), ("cn", True), ("en", False), ("ja", False)):
    if v is None:
        os.environ.pop("BLAVE_UI_LANG", None)
    else:
        os.environ["BLAVE_UI_LANG"] = v
    check(runner._chart_zh() is want, f"BLAVE_UI_LANG={v!r} → {'Chinese' if want else 'English'}")
os.environ.pop("BLAVE_UI_LANG", None)

sys.path.insert(0, os.path.join(ROOT, "runtime"))
import types
_rt = tempfile.mkdtemp(prefix="chart-head-rt-")
os.makedirs(os.path.join(_rt, "workspace", "state"))
os.environ.update({"BLAVE_AGENT_BASE": _rt, "BLAVE_AGENT_WORKSPACE": os.path.join(_rt, "workspace"), "BLAVE_AGENT_HOME": _rt})
sys.modules.setdefault("claude_agent_sdk", types.ModuleType("claude_agent_sdk"))
try:
    import agent_turn
    u = agent_turn.ui_lang_env
    check([u("hi", "zh"), u("hi", "cn"), u("你好", "en"), u("你好", "ja"), u("幫我做一支策略", None), u("make a strategy", None),
           u("幫我做", "custom:Deutsch"), u(None, None)] == ["zh", "zh", "en", "en", "zh", "en", "zh", "en"],
          "runtime ui_lang_env: a language code wins (zh/cn → zh, else en); unset or custom → the user's words")
    turn_src = Path(ROOT, "runtime", "agent_turn.py").read_text(encoding="utf-8")
    i = turn_src.index('turn_env["BLAVE_UI_LANG"] = ui_lang_env(lang_msg, reply_lang)')
    check(turn_src.rfind("\n    if isinstance(sink, WebSink)", 0, i) < turn_src.rfind('turn_env["BLAVE_TURN_ID"] = turn_id', 0, i),
          "BLAVE_UI_LANG is set for every sink (next to BLAVE_TURN_ID), not only the cloud's photo env")
except ImportError as e:
    check(False, "runtime agent_turn importable", e)

print()
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
