# Strategy: drawn trend line, redrawn on every bar
# Type:     A (single symbol, signal-based)
# Symbol:   BTCUSDT
# Interval: 4h
# Logic:    the kind of line the user drew on TradingView (references/drawn-lines.md), rebuilt from
#           confirmed swings only; long when price breaks the falling line over the highs

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# ── Config ────────────────────────────────────────────────────────────────────
STRATEGY_NAME = "drawn_line"
DISPLAY_NAME  = "BTC 下降趨勢線突破"
DESCRIPTION   = "照你畫的下降趨勢線，收盤站上去就做多，跌破上升趨勢線或停損就出場。"
VERSION_NOTE  = ""
LOGIC = """
entry: 前後各 10 根內最高的兩個高點連成下降線，收盤站上這條線做多
exit: 收盤跌破低點連成的上升線
stop: 進場訊號那根往回 10 根 K 線的最低點
"""
SYMBOL        = "BTCUSDT"
MARKET        = "swap"
INTERVAL      = "4h"
START         = "2021-01-01"
END           = None
FEE           = 0.001             # per side: Blave crypto perp default, fees + slippage included (references/trading-costs.md)

DRAWING       = None              # what `tell` printed, the backtest compares with that drawing and refuses None; "none" = the line was only described in words
# from lib.drawings.calibrate on the pasted line — never typed in by eye
SWING_K       = 10                # a swing tops / bottoms this many bars on both sides
LOOKBACK      = 120               # bars back the first anchor may be
# what the user means by the line — asked, or the default in references/drawn-lines.md
SIDE          = "high"            # "high" = line over the highs, "low" = line under the lows
ENTRY         = "break"           # long only: "high" → "break" | "retest"; "low" → "bounce"; a channel → any of them
KIND          = "trend"           # "trend" | "slope" (through the newest swing alone, as steep as drawn) | "level" (horizontal line, rectangle) | "channel" | a figure: "fib", "triangle", "double", "shoulders", "flag", "box_break", "box_bounce"
DOWN          = False             # a figure only: calibrate's DOWN. True = the bearish one, traded short
OPTIONS       = {}                # a figure only: calibrate's OPTIONS, e.g. fib {"ratio": 0.5}
RISING        = None              # calibrate's rising. None = falling over the highs, rising under the lows
POKE          = 0.0               # calibrate's poke: usual bar heights a wick may poke through the line
TOL_BARS      = 0.5               # "level": swings this close, in usual bar heights, are one level — calibrate's tol_bars
PITCH         = None              # calibrate's pitch: the drawn slope in usual bar heights per bar, 0 = flat ("slope", and a "channel" that has one)
WIDTH         = None              # a channel with a PITCH: its height in usual bar heights
OFFSET        = 0.0               # calibrate's offset: the line moved up so many usual bar heights from its swing ("slope", a "channel" with a PITCH)
STOP_BARS     = 10                # stop = lowest Low of this many bars up to the entry signal
WARMUP        = 20                # nothing can be drawn sooner; one number, so every drawing counts from the same day

# the lines the rule goes by, each redraw a line of its own; one this drawing has no use for has no column and is left out.
# At each entry the runner puts the whole figure on the chart, from its first turn on, worked out from LINE and the constants above
PLOT_SERIES = {"Entry line": ("LINE", {"overlay": True, "piece": "LINE_ID"}), "Exit line": ("EXIT", {"overlay": True, "piece": "EXIT_ID"}),
               "Target": ("GOAL", {"overlay": True, "piece": "TRADE"}), "Stop": ("STOP", {"overlay": True, "piece": "TRADE"})}


# ── indicators ────────────────────────────────────────────────────────────────
def _opened(df, entry, top, bottom):
    """The entry signals that open a position: one that comes while it is held leaves its stop and target where they are.
    `top`, `bottom`: the prices that end it, as they are on the bar of its signal; NaN = no such price."""
    import numpy as np, pandas as pd
    high, low, top, bottom = (x.to_numpy(float) for x in (df["High"], df["Low"], top, bottom))
    out, free = np.zeros(len(df), bool), 0
    for i in np.flatnonzero(entry):
        if i < free:                               # a new signal on the very bar that reaches one goes on, with its own
            continue
        out[i], free, step = True, i + 1, 256      # looked for piece by piece: to the last bar each time takes minutes on 1m bars
        while free < len(df):
            hit = (low[free:free + step] <= bottom[i]) | (high[free:free + step] >= top[i])
            if hit.any():
                free += int(hit.argmax())
                break
            free, step = free + len(hit), step * 2
    return pd.Series(out, index=df.index)


def _rule(df, swing_k, lookback, stop_bars=STOP_BARS):
    """(entry signal, bars that get out, columns for the chart). The chart shows what the signal reads, nothing else."""
    from lib.drawings import FIGURES, figure, figure_events, line_events, rule_lines

    def fixed(price):                              # a target or stop stays where it was on the bar of the entry signal; none there = none
        return price.where(entry).groupby(entry.cumsum()).ffill().shift(1)

    if KIND in FIGURES:                            # its own entry, stop and goal
        line = figure(df, KIND, swing_k, lookback, DOWN, **OPTIONS)
        entry = _opened(df, figure_events(df, line, KIND, DOWN), *(line[c] for c in (("stop", "goal") if DOWN else ("goal", "stop"))))
        stop, goal = fixed(line["stop"]), fixed(line["goal"])
        leave = (df["High"] >= stop) | (df["Low"] <= goal) if DOWN else (df["Low"] <= stop) | (df["High"] >= goal)
        cols = {"GOAL": goal, "STOP": stop}
    else:
        if ENTRY not in (("break", "retest", "bounce") if KIND == "channel" else ("break", "retest") if SIDE == "high" else ("bounce",)):
            raise ValueError(f"{SIDE} / {ENTRY} gives only short signals; this strategy is long only")
        low, high = rule_lines(df, dict(KIND=KIND, SIDE=SIDE, SWING_K=swing_k, LOOKBACK=lookback, RISING=RISING, POKE=POKE,
                                        TOL_BARS=TOL_BARS, PITCH=PITCH, WIDTH=WIDTH, OFFSET=OFFSET))
        line, side = (low, "low") if ENTRY == "bounce" else (high, "high")
        entry = line_events(df, line, side, ENTRY) > 0
        cols = {}
        if KIND != "channel":
            leave = line_events(df, low, "low", "break") < 0
            if ENTRY != "bounce":                  # a line price is under already gets nobody out: it is not on the chart, the next one is
                gone = (df["Close"] < low["line"]).groupby(low["id"]).cumsum() - leave
                cols = {"EXIT": low["line"].where(gone == 0), "EXIT_ID": low["id"]}
        elif ENTRY == "bounce":                     # buy the lower edge, sell the upper one, out on a close below
            leave = (df["Close"] < low["line"]) | (df["High"] >= high["line"])
            cols = {"EXIT": high["line"], "EXIT_ID": high["id"]}
        else:                                      # out of the top: one channel height further
            goal = 2 * high["line"] - low["line"]
            entry = _opened(df, entry, goal, df["Low"].rolling(stop_bars).min())
            goal = fixed(goal)
            leave = df["High"] >= goal
            cols = {"GOAL": goal}
    return entry, leave, {"LINE": line["line"], "LINE_ID": line["id"], "TRADE": entry.cumsum().shift(1), **cols}


def _stop(df, entry, stop_bars=STOP_BARS):
    return df["Low"].rolling(stop_bars).min().where(entry).ffill().shift(1)


def _hold(df, entry, leave, stop_bars=STOP_BARS):
    import numpy as np, pandas as pd
    from lib.drawings import FIGURES
    if KIND not in FIGURES:
        # a new signal after a stop enters again: references/strategy-code.md › Exits, "Re-enter on the next same-side signal"
        leave = leave | (df["Low"] <= _stop(df, entry, stop_bars))
    pos = np.where(entry, -1.0 if KIND in FIGURES and DOWN else 1.0, np.where(leave, 0.0, np.nan))
    return pd.Series(pos, index=df.index).ffill().fillna(0.0)


def _add_indicators(df, swing_k=SWING_K, lookback=LOOKBACK):
    from lib.drawings import FIGURES
    entry, leave, cols = _rule(df, swing_k, lookback)
    if KIND not in FIGURES:
        cols["STOP"] = _stop(df, entry)            # for the chart: the one `_hold` gets out at
    held = _hold(df, entry, leave).shift(1).fillna(0) != 0
    return df.assign(**{c: v.where(held) if c in ("GOAL", "STOP", "EXIT") else v for c, v in cols.items()})


# ── fetch_data ────────────────────────────────────────────────────────────────
def fetch_data(hdrs):
    from lib.data import fetch_kline
    df = fetch_kline(SYMBOL, INTERVAL, START, END, hdrs)
    return _add_indicators(df)


# ── compute_signals ───────────────────────────────────────────────────────────
def compute_signals(df, swing_k=SWING_K, lookback=LOOKBACK, stop_bars=STOP_BARS):
    entry, leave, _ = _rule(df, swing_k, lookback, stop_bars)
    return _hold(df, entry, leave, stop_bars)


if __name__ == '__main__':
    from lib.runner import run
    from lib.notify import make_sender
    run(locals(), fetch_data, compute_signals, make_sender())
