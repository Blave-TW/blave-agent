# Strategy: 2317 Institutional Flow Z-Score Entry/Exit
# Type:     A (single symbol, signal-based)
# Signal:   Rolling WINDOW-day net buying of the three institutional investors (三大法人)
#           Z-score normalised over ZSCORE_WIN rolling window (contrarian long only)

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# ── Config ────────────────────────────────────────────────────────────────────
STRATEGY_NAME = "tw2317_inst_zscore"
SYMBOL        = "2317"
INTERVAL      = "1d"
START         = "2022-01-01"
END           = None
FEE           = 0.005          # 單邊(per side):Blave 台股預設 0.5%,已含手續費、證交稅、滑價(偏保守,references/trading-costs.md)

# Round starting values that show the shape, not a tuned result: scan.py is how to choose them
WINDOW     = 5
ZSCORE_WIN = 120
ENTRY_Z    = -1.0
EXIT_Z     =  0.5
WARMUP     = WINDOW + ZSCORE_WIN

# The one series that explains every entry/exit — shown as a sub-pane under the
# workspace trade chart (see references/plot-series.md)
PLOT_SERIES = {"Institutional Flow Z-Score": "zscore"}


# ── indicators ────────────────────────────────────────────────────────────────
def _add_indicators(df, window=WINDOW, zscore_win=ZSCORE_WIN):
    df = df.copy()
    # a day whose flow row never landed is NaN; the rolling sum skips it, it is not a zero-flow day
    raw         = df['inst_net'].rolling(window, min_periods=1).sum()
    roll_mean   = raw.rolling(zscore_win, min_periods=zscore_win // 2).mean()
    roll_std    = raw.rolling(zscore_win, min_periods=zscore_win // 2).std()
    df['zscore'] = (raw - roll_mean) / roll_std.replace(0.0, float('nan'))
    return df


# ── fetch_data ────────────────────────────────────────────────────────────────
def fetch_data(hdrs):
    from lib.data import fetch_twstock_price_adj_batch, fetch_twstock_institutional, align_feed

    print(f"Fetching price data for {SYMBOL}...")
    price_all = fetch_twstock_price_adj_batch([SYMBOL], START, END, hdrs)
    price_df  = price_all.get(SYMBOL)
    if price_df is None or price_df.empty:
        raise RuntimeError(f"No price data for {SYMBOL}")

    print("Fetching institutional flows...")
    flow = fetch_twstock_institutional(SYMBOL, START, END, hdrs)
    # 三大法人合計（股）：外資、投信、自營商（自行買賣＋避險）
    groups = ('foreign', 'trust', 'dealer_self', 'dealer_hedge')
    net = sum(flow[f'{g}_buy'] - flow[f'{g}_sell'] for g in groups).to_frame('inst_net')
    # 三大法人依「公布時間」接到 K 棒；上線時當日資料還沒進來就拒算，不拿前一天頂替
    # (references/strategy-code.md › External data)
    net = align_feed(price_df, net, 'twstock_institutional', INTERVAL, bar_tz='Asia/Taipei')
    return price_df.loc[net.index].join(net)


# ── compute_signals ───────────────────────────────────────────────────────────
# All four constants are kwargs so scan.py can sweep any pair while pinning the rest
def compute_signals(df, entry_z=ENTRY_Z, exit_z=EXIT_Z, window=WINDOW, zscore_win=ZSCORE_WIN):
    import numpy as np
    import pandas as pd

    df  = _add_indicators(df, window=window, zscore_win=zscore_win)
    z   = df['zscore'].values
    n   = len(z)
    pos = np.full(n, np.nan)

    in_long = False
    for i in range(n):
        if np.isnan(z[i]):
            continue
        if not in_long and z[i] < entry_z:
            in_long = True
        elif in_long and z[i] > exit_z:
            in_long = False
        pos[i] = 1.0 if in_long else 0.0

    return pd.Series(pos, index=df.index)


if __name__ == '__main__':
    from lib.runner import run
    run(locals(), fetch_data, compute_signals, send_telegram_fn=None)
