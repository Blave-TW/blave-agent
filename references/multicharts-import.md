# Moving a MultiCharts strategy to Blave

For 「把我的 MultiCharts 策略搬過來」, a folder of workspaces, or a `.wsp` / `.el` / `.pla` file. The other direction
(Blave → MultiCharts) is `references/multicharts-powerlanguage.md`; its mapping table and trap list apply here read
backwards and are not repeated.

**Read first, ask later.** Never ask for an export, a paste or a symbol list before you looked for it yourself.
**Never open a `.wsp` yourself** — it holds broker account fields; `lib.mc_import` leaves them out. Never write your
own reader for a workspace, the MultiCharts database or a live MultiCharts connection.

## Flow

1. **Find.** A folder or file from the user → `python3 -m lib.mc_import scan <path>…`. Nothing given, desktop →
   `python3 -m lib.mc_import find`, list the workspaces, ask which. On the web or a Mac there is no MultiCharts to
   look at: work from the attached files.
2. **Source.** `python3 -m lib.mc_import code <id>…` (ids from `scan`; `--src DIR` when MultiCharts keeps its source
   elsewhere, `--from FILE` for a `.pla` / XML export). Read **every** file it copied: each strategy on the chart
   and every function they call, each at the path in its own `read`.
3. **One message, the whole inventory.** A row per chart: strategies, symbol and interval, inputs, source found or
   not, where the data will come from. Same strategy, same inputs → one row. `data_order: "unclear"` → say you cannot
   tell which symbol is Data2 and ask. Up to 3 strategies: go on and do all of them. 4 or more: ask which.
4. **Data.** All symbols of all chosen charts, once each, in one `import` (below).
5. **One strategy at a time:** say the differences you already see (*Before writing*), write `strategy.py`, backtest.
   Inputs as they are in the workspace; no scan, no tuning unless asked.
6. **Report each one:** the backtest's own sentence, what differs from the original and what data was missing.
   After the last one, the closing words of *Going live*, once.

Two strategies on one chart are one position in MultiCharts (a switch such as `s_Switch` can hold the other's orders
back): move them together or say what the missing one did.

**No source → no strategy.** `missing`, `unread: "password"`, or a `.sef` (it holds no source): say it cannot be read
and stop there for that one. **Never make rules up from a strategy's name.** Ask once, for everything at the same time:
PowerLanguage Editor › File › Export, select all of them, tick 「選取相關函數」, export type PLA.

## Which data

| The product | Trading prices | Signal | Automated trading |
|---|---|---|---|
| Blave has it, the rules use price only | Blave | Blave | yes, usual rules |
| Blave has it, the rules also need a series Blave lacks | Blave | MultiCharts | no |
| Blave does not have it | MultiCharts | MultiCharts | no |

- Check the first row before anything else: it needs Blave data access and, to trade, a supported broker.
- `TWF.FITX…` is 大台 → `SYMBOL = 'TXF'`; 小台 → `'MXF'`, 微台 → `'TMF'`. All three are backtested on the TXF series
  (`references/lib.md`).
- Rows 2 and 3, desktop on Windows only: `python3 -m lib.mc_data list`, then `python3 -m lib.mc_data import '<symbol>' …`
  → `mcdata/`; the strategy reads `lib.data.fetch_mc_bars('<symbol>')`, 1-minute bars with END labels in naive UTC,
  the same index as `fetch_twfutures_ohlcv('TXF', '1m', …)`: join with `.reindex(df.index)`, never `align_feed`.
  Never `read_csv` / `read_parquet` a MultiCharts file in a strategy.
- `candidates` in the answer = two products share the name: show the spans, ask once, import `'#<id>'`.
- Read `check` before using the bars and tell the user what matters: missing weekdays (holidays are among them),
  sessions with few bars, `night_from`, days holding one price, `running_total` (use the change per bar), `refused`
  blocks. Never fill a hole. Running totals of trades (買賣成筆) with night bars only from 21:31 are normal.
- The last hours may not be in the database yet. Tested with MultiCharts 15; another version either reads or refuses.
- Report rows 2 and 3 with the line `run()` prints (`ℹ️ MultiCharts data: …`), and for row 3 also: contract rolls are
  still in the prices, fee and benchmark are the ones written in the file.
- **They cannot trade automatically**, paper included: the history does not update itself. Asked to → say
  「這支策略用到 MultiCharts 的歷史資料，不會自動更新，只能回測。」 and stop; no polling script, no exported file.
- No desktop, or the database cannot be read → one request for all symbols: QuoteManager › Export › ASCII, 1 minute;
  then it is a file the user gave you (`references/strategy-code.md` › *Data a strategy may use*).

## Minutes: cut the bars as MultiCharts does

MultiCharts cuts a TXF chart from each session's open (08:45, 15:00) and labels a bar at its END. lib's own 5m, 15m,
30m and 60m bars are cut on the clock and each holds a different minute: the same rule gives other signals. So for
**any TXF minute chart**, whatever its interval, run on 1-minute bars and decide on `session_bars`:

```python
INTERVAL = '1m'
CHART_MINUTES = 60          # the MultiCharts chart

def fetch_data(hdrs):
    from lib.data import fetch_twfutures_ohlcv
    return fetch_twfutures_ohlcv(SYMBOL, '1m', START, END, hdrs)

def compute_signals(df, length=20, stop_points=50):
    from lib.data import txf_settlement_mask
    from lib.exits import apply_exits
    from lib.strategy import on_minutes, session_bars
    bar = session_bars(df, CHART_MINUTES)
    want = (bar['Close'] > bar['Close'].rolling(length).mean()).astype(float)     # the original's rule, per chart bar
    signal = on_minutes(want, df).ffill().fillna(0.0)                             # takes effect when the bar has closed
    signal = apply_exits(signal, df, stop_dist=stop_points, trigger='intrabar')
    settle = txf_settlement_mask(df.index)
    signal[settle] = 0.0
    return signal, settle
```

- A signal set on a chart bar fills at the next minute's Open = the next chart bar's Open = `next bar at market`.
- Data2, Data3: `session_bars` on that series too, then the same bar's value. A series with no bar there keeps its last.
- `max_bars` and `cooldown_bars` now count minutes: 5 bars of a 60-minute chart = 300.
- Never `resample`; never lib's 5m–60m bars for a moved minute strategy. Daily charts use `'1d'`.
- `Time = 1330` in the code is the bar's END in Taipei: `bar.index + 8h`. `Date` is year − 1900: `1260825` = 2026-08-25.

## Before writing: three classes

| Class | What the source has | Do |
|---|---|---|
| moves as is | one traded product, decides on the closed bar, `next bar at market` | translate |
| moves with a change | `SetStopLoss` / `SetProfitTarget` / trailing, `next bar at X stop / limit`, `this bar on close`, `SetExitOnClose`, a fixed number of contracts | **say the change first**, then do it |
| does not move | `IntrabarOrderGeneration` / `intrabar: true` (orders inside a bar), adding on the way up, adding to a short, exits of part of a position, a DLL, global variables | say which and why; offer to move the rest |

`uses` in the answer of `code` is a hint from the text, not a verdict: read the code.

The changes, in fixed words:
- **Stop, target, trailing** → `lib.exits.apply_exits(…, trigger='intrabar')`: touched in one minute, out at the next
  minute's Open, not at the level itself. Amounts in currency become points: ÷ 200 for 大台, ÷ 50 小台, ÷ 10 微台, and ÷
  the number of contracts when the amount is for the whole position. After a stop MultiCharts buys again on the next
  chart bar when the entry condition still holds; `apply_exits` waits for a new signal. The entry is such a state →
  `cooldown_bars=CHART_MINUTES` is the closest, and say so.
- **Breakout or limit entry** (`Buy next bar at X stop`): the order lives for one chart bar. Put X on the minutes
  (`on_minutes(level, df).ffill()`, `inf` when the bar places no order), enter the minute after High ≥ X (a limit: Low ≤ X).
- **Flat at the close** (`SetExitOnClose`, `Time >= 1344`): the last minute that still has a next one to fill in.
- **Adding on dips to a long** → `lib.strategy.ladder_position` (`references/strategy-code.md`).
- **Contracts**: not in the code; the user sets the amount or contracts on the 自動下單 page.

Look for these every time, and put what you cannot reproduce in the report: other strategies on the chart; functions
with rules of their own; skipped days; a typed-in list of dates (`fixed_date`: it stops working after its last date);
settlement day exits; orders outside trading hours; `BarsSinceEntry`, `EntryPrice` in conditions.

**Check a translation:** ask for the trade list exported from MultiCharts and compare direction and time of each entry
and exit. With stops or limits compare which bar triggered, not the price.

## Going live

The move ends at a finished backtest. The user decides whether it goes live: never set an amount, never press or
suggest 啟動下單 before they ask. After the whole batch is reported, say this once, in the user's language. zh:

「搬好了，先停在回測，沒有下單。」
- some can only be backtested: 「這幾支只能回測，MultiCharts 的歷史資料不會自動更新：{names}。」 (only one moved: 「這支」, no name)
- some can trade: 「要上線，先在 MultiCharts 關掉自動交易、平掉部位。再到 Blave 設金額、按「啟動下單」。」, then as its own
  paragraph 「兩邊都留著，同一個帳戶會有兩份部位。」

en:

"The move is done and stops at the backtest. Nothing is trading."
- some can only be backtested: "These are backtest-only, because MultiCharts history doesn’t update itself: {names}."
- some can trade: "To go live, turn off auto trading in MultiCharts, then close its position. After that, set an amount in
  Blave and press Start Trading.", then "Leave both on and the same account holds two positions."

None can trade → leave the last two out. Everything else is `references/deployment.md`.
