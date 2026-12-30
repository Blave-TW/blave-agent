# Quick path: a plain Type A strategy

A NEW strategy on one crypto symbol, long-only or short-only, entry and exit rules on price or an indicator you compute from it, two number constants (an indicator's length counts as one), no stop. This page holds what such a strategy needs from *Start here*, *Steps*, *Naming & description*, *Version guide*, *Parameter scan workflow* and *Walk-forward workflow*: do not open `strategy-code.md`, `lib.md`, `TEMPLATE_A.py`, `lib/` or `examples/` for these.

**Leave this page for `strategy-code.md` › *Start here* when any of these holds:** another market (Taiwan stocks or futures, US stocks, forex, CME / NYMEX futures); a price file or online source from the user, other external data, a Blave indicator; both long and short; a stop, take-profit, time stop or cooldown; sizing or scaling in; one constant, or three and more (RSI length + 30 + 70 is three); code the user points to; an existing strategy, or one in the order settings.

Name taken? `test -e strategies/<name>/stats.json || test -e strategies/<name>/versions/index.json` succeeds → pick another name; only a `strategy.py` never backtested → carry on in it and say so. Send commands that do not depend on each other in one step. Every run below: Bash `timeout` 1800000, in the foreground.

## 1. Write `strategies/<name>/strategy.py` (the Write tool creates the folder)

```python
# Type:     A (single symbol, signal-based)
# Symbol:   BTCUSDT
# Market:   swap
# Interval: 1h

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

STRATEGY_NAME = "btc_sma_cross"            # = folder name; no parameter values in it
DISPLAY_NAME  = "BTC 均線交叉"              # user's language, what it trades + does; none of 、；：「」;:
DESCRIPTION   = "快線在慢線之上做多，跌回慢線之下出場"   # one plain sentence, full-width punctuation
VERSION_NOTE  = ""                         # what changed since the last backtest
LOGIC = """
entry: 45 根均線在 100 根均線之上
exit: 45 根均線跌到 100 根均線之下
"""
SYMBOL   = "BTCUSDT"                       # the name the ordering exchange lists, no dash
MARKET   = "swap"                          # "swap" | "spot"
INTERVAL = "1h"
START    = "2022-01-01"
END      = None
FEE      = 0.001                           # per side, slippage included: crypto perp default; spot 0.0015. Others: trading-costs.md

SMA_FAST = 45
SMA_SLOW = 100
WARMUP   = max(SMA_FAST, SMA_SLOW) + 1     # longest window + 1; an indicator of an indicator: add the windows
PLOT_SERIES = {"快線": ("SMA_F", {"overlay": True}), "慢線": ("SMA_S", {"overlay": True})}   # the 1-2 columns that explain the trades; oscillator: {"overlay": False}


def _add_indicators(df, fast=SMA_FAST, slow=SMA_SLOW):
    df = df.copy()
    df['SMA_F'] = df['Close'].rolling(fast).mean()     # "previous N bars" high/low: .rolling(N).max().shift(1)
    df['SMA_S'] = df['Close'].rolling(slow).mean()
    return df


def fetch_data(hdrs):
    from lib.data import fetch_kline
    # Orders on one of these → its own bars, no hdrs. Replace fetch_kline in the import above too: one leftover
    # fetch_kline keeps the strategy on Binance bars and its live entries are refused.
    #   OKX          fetch_okx_kline(SYMBOL, INTERVAL, START, END, market=MARKET)
    #   BingX        fetch_bingx_kline('BTC-USDT', INTERVAL, START, END)      (swap only; dash here only)
    #   Hyperliquid  fetch_hyperliquid_kline(SYMBOL, INTERVAL, START, END)    (last 5,000 bars)
    return _add_indicators(fetch_kline(SYMBOL, INTERVAL, START, END, hdrs))


def compute_signals(df, fast=SMA_FAST, slow=SMA_SLOW):   # 1 long, -1 short (swap only), 0 flat, nan hold
    import pandas as pd, numpy as np
    df = _add_indicators(df, fast, slow)
    signal = pd.Series(np.nan, index=df.index)
    signal[df['SMA_F'] > df['SMA_S']] = 1.0
    signal[df['SMA_F'] < df['SMA_S']] = 0.0
    if MARKET == "spot":
        signal = signal.clip(lower=0.0)
    return signal


if __name__ == '__main__':
    from lib.runner import run
    from lib.notify import make_sender
    run(locals(), fetch_data, compute_signals, make_sender())
```

## 2. Write `strategies/<name>/scan.py` in the same step (not when the user said only backtest)

Set the lines marked `<-`. `python3 strategies/<name>/scan.py` scans; `… scan.py wf` runs the walk-forward on the same starting axes; `… scan.py wf 365 60` (both numbers, or neither) when the user's message asks for the walk-forward with those training and step days.

```python
import sys, warnings
warnings.filterwarnings('ignore', category=FutureWarning)
from pathlib import Path
HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent.parent), str(HERE)]
from dotenv import dotenv_values
from lib.costs import fee_of
from lib.param_scan import nice_grid, scan_until_interior, write_scan, plot_heatmap
from lib.walk_forward import run_walk_forward
import strategy as s

ROW, COL = 'SMA_FAST', 'SMA_SLOW'          # <- constant names
ROW_KW, COL_KW = 'fast', 'slow'            # <- compute_signals argument names
ROW_SPAN, COL_SPAN = (5, 95), (20, 200)    # <- scan ranges; 10 values each
ROW_INT, COL_INT = True, True              # <- True: whole bars; False: a multiple (2.0 std too), z-score or %
ROW_FLOOR, COL_FLOOR = 2, 2                # <- lowest legal value of each; None: no limit
ok = lambda r, c: r < c                    # <- legal pairs; any pair: lambda r, c: True

env  = dotenv_values()
hdrs = {'api-key': env.get('blave_api_key', ''), 'secret-key': env.get('blave_secret_key', '')}
df   = s.fetch_data(hdrs)                   # the strategy's own bars, never a second fetch here
cur  = (getattr(s, ROW), getattr(s, COL))
rows = nice_grid(*ROW_SPAN, n=10, current=cur[0], integer=ROW_INT, floor=ROW_FLOOR)
cols = nice_grid(*COL_SPAN, n=10, current=cur[1], integer=COL_INT, floor=COL_FLOOR)
# an indicator of an indicator: replace max with sum in warm
warm = lambda rv, cv: int(max([s.WARMUP - 1] + (list(rv) if ROW_INT else []) + (list(cv) if COL_INT else []))) + 1

if sys.argv[1:2] == ['wf']:
    asked = dict(lookback_days=int(sys.argv[2]), step_days=int(sys.argv[3]), max_seconds=None) if len(sys.argv) == 4 else {}
    run_walk_forward(df, s.compute_signals, rows, cols, output_dir=str(HERE), row_param=ROW, col_param=COL,
                     row_kw=ROW_KW, col_kw=COL_KW, fee=fee_of(s), valid_fn=ok, warmup=warm, current=cur, **asked)
    sys.exit()

r = scan_until_interior(df, s.compute_signals, rows, cols, row_param=ROW_KW, col_param=COL_KW, fee=fee_of(s),
                        warmup=warm, valid_fn=ok, current=cur, row_floor=ROW_FLOOR, col_floor=COL_FLOOR)
grid, rv, cv = r['grid'], r['row_vals'], r['col_vals']
print(f"plateau {ROW}={r['best_row']} {COL}={r['best_col']} neighbourhood Sharpe {r['best_sharpe']:.3f}, own {grid[r['best_idx']]:.3f}; "
      f"highest cell {grid[grid == grid].max():.3f}; interior={r['interior']} stop={r['stop']} evaluated={r['evaluated']}")
write_scan(grid, rv, cv, r['nbr_mean'], r['best_idx'], output_dir=str(HERE), row_param=ROW, col_param=COL, fee=fee_of(s),
           start=s.START, end=df.index[-1].strftime('%Y-%m-%d'), current=cur, evaluated=r['evaluated'])
plot_heatmap(grid, rv, cv, best_idx=r['best_idx'], row_label=ROW, col_label=COL,
             title=f'{s.STRATEGY_NAME} Sharpe grid', output_path=str(HERE / 'heatmap.png'))
```

## 3. Run, in this order

The user said only backtest → write and run `strategy.py` only, then report. The look-ahead check refused it → fix the cause and run it once more; refused again → report that. 0 trades → stop there and report.

1. The user gave the rules (AGENTS.md › *Iteration Brakes* says when): `python3 -m lib.iterate pin <name>`.
2. `python3 strategies/<name>/strategy.py`
3. `python3 strategies/<name>/scan.py`. The reply names the plateau and the highest cell, and recommends the plateau.
   - `interior=False`, or the plateau is the values already in the file → keep the constants, skip 4 and 5, go to 6.
   - An error → do what its message says (often a line marked `<-`) and run it again; no cell traded → widen the ranges and run it again. Still failing → step 7 is `finish('<name>', skip_scan='failed')`, and the reply gives the real reason. Would take over ~5 minutes → `skip_scan='slow'`.
4. Set the plateau values in `strategy.py`, and every text that states the number: `DESCRIPTION`, `LOGIC`, `DISPLAY_NAME`, header, `VERSION_NOTE`.
5. Version guide (after the last edit: a later edit voids it; refused twice → go on without it), then `rm -f strategies/<name>/stats.json` and the one backtest of the new values:
```python
from lib.strategy import version_changes, write_guide
name = "<name>"
c = version_changes(name)["changes"]            # each {"del","add","lines","old_lines"}; print it when the edit is not just two constants
write_guide(name, [{"title": "快線從 45 根改成 55 根", "body": "趨勢看得更長，訊號變少。",   # title ≤20 字, what changed; body ≤2 short sentences, what it does, never a result
                    "lines": [x for k in c for x in k["lines"]], "old_lines": [x for k in c for x in k["old_lines"]]}])
```
6. **Full tier only, while the `Iteration:` line says `good enough: no`** (also when 4 and 5 were skipped): more rounds as AGENTS.md › *Iteration Brakes* › *Full* says, each one edit, its own version guide, one backtest. Every try goes through `strategy.py`, never a side script. No `Iteration:` line (your own agent over SSH) → keep to the limits in AGENTS.md yourself. Keep the two constants and the argument names, so `scan.py wf` still runs. A round that adds a stop: read *Exits* in `strategy-code.md` first.
7. `python3 -c "from lib.iterate import finish; finish('<name>')"`
8. `python3 strategies/<name>/scan.py wf`. Too little data for 3 runs → skip it and say so in one sentence, never shorten the window yourself. It prints `thinned` or `skipped` → the sentence for it is in `lib.md` › *Time limit*.

`Benchmark Sharpe Ratio` is only in `stats.json`: `grep '"Benchmark Sharpe Ratio' strategies/<name>/stats.json`. The reply follows AGENTS.md › *Iteration Brakes*.
