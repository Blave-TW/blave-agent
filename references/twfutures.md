# 台灣期貨資料 — Taiwan Futures Data

> 期貨日行情由 [FinMind](https://finmindtrade.com) 提供。

---

## Option Large Traders (選擇權大額交易人)

Use `lib.data.fetch_twoption_large_traders` — do not hand-roll the request.

```python
from lib.data import fetch_twoption_large_traders

df = fetch_twoption_large_traders("TXO", "2025-01-01", "2025-05-30", hdrs)
# index: date (naive). Six rows per day: put_call ('call' / 'put') × contract_type
# ('week' / near month like '202505' / 'all').
# columns: option_id, name, put_call, contract_type,
#   {buy|sell}_{top5|top10}_trader_open_interest(_per)    top 5 / top 10 traders, contracts / % of market OI
#   {buy|sell}_{top5|top10}_specific_open_interest(_per)  the same for 特定法人
#   market_open_interest

all_c = df[df["contract_type"] == "all"]
pivot = all_c.groupby([all_c.index, "put_call"])["buy_top10_trader_open_interest"].sum().unstack()
large_trader_pc = pivot["put"] / pivot["call"]   # > 1 leans bearish
```

- `start` / `end` None = the whole history / up to today. One request, no local cache.
- The official put/call ratio is `fetch_twfutures_pcr` (below) — a ratio built from this table
  is a different number; say which one you used.
- Published after the close: in a strategy, use a day's rows from the next trading day on. There is
  no `FEED_TIMING` entry, so `align_feed` / `join_tw_flow` do not take this table.

---

## Futures Large Traders (期貨大額交易人)

```python
from lib.data import fetch_twfutures_large_traders

df = fetch_twfutures_large_traders("TX", "2025-01-01", "2025-05-30", hdrs)
# index: date (naive). Three rows per day by contract_type: 'week' (weekly contract),
# the near month ('202505'), 'all'. Columns as the option table above, with futures_id.

front = df[df["contract_type"].str.len() == 6]        # the near month
net_top5 = front["buy_top5_trader_open_interest"] - front["sell_top5_trader_open_interest"]

all_c = df[df["contract_type"] == "all"]
buy_share = all_c["buy_top10_trader_open_interest_per"]
```

- `futures_id`: `TX`, `MTX` (`TXF` / `MXF` map automatically). Stock futures have no
  large-trader data (the server answers 404).
- One request, no local cache.
- Published after the close: in a strategy, use a day's rows from the next trading day on. There is
  no `FEED_TIMING` entry, so `align_feed` / `join_tw_flow` do not take this table.

---

## Option Institutional Investors (選擇權三大法人)

```python
from lib.data import fetch_twoption_institutional

df = fetch_twoption_institutional("TXO", "2025-01-01", "2025-05-30", hdrs)
# index: date (naive). Six rows per day: call_put ('買權' / '賣權') × institutional_investors
# ('外資' / '投信' / '自營商').
# columns: option_id, call_put, institutional_investors,
#   long_/short_deal_volume, long_/short_deal_amount                         that day's trades
#   long_/short_open_interest_balance_volume, long_/short_open_interest_balance_amount   open interest

f = df[df["institutional_investors"] == "外資"]
calls = f[f["call_put"] == "買權"]
foreign_call_net_oi = (calls["long_open_interest_balance_volume"]
                       - calls["short_open_interest_balance_volume"])
```

- History from 2018-06. One request, no local cache.
- Published after the close: in a strategy, use a day's rows from the next trading day on. There is
  no `FEED_TIMING` entry, so `align_feed` / `join_tw_flow` do not take this table.

---

## Retail Long/Short Ratio (散戶多空比)

One trading day, or a series in one call:

```python
from lib.data import (fetch_twfutures_retail_long_short_ratio,
                      fetch_twfutures_retail_long_short_ratio_history)

r = fetch_twfutures_retail_long_short_ratio("MTX", hdrs)               # latest settled day
r = fetch_twfutures_retail_long_short_ratio("MTX", hdrs, date="2026-11-05")
# dict: date, futures_id, market_open_interest,
#   institutional_long_open_interest, institutional_short_open_interest,
#   retail_long_open_interest, retail_short_open_interest,
#   retail_long_short_ratio   percent; > 0 = retail net long

df = fetch_twfutures_retail_long_short_ratio_history("TMF", "2026-10-01", None, hdrs)
# DataFrame indexed by date, oldest first, same fields as the dict (OI columns in contracts)
```

- Formula: retail long = market OI − the three institutions' long OI; retail short = market OI
  − their short OI; ratio = (retail long − retail short) / market OI × 100. Market OI counts
  the regular-session rows of every contract month, spreads excluded.
- `futures_id`: `TX` (大台), `MTX` (小台), `TMF` (微台); `TXF` / `MXF` map. TMF has data from
  2024-07-29 (its listing day). A date with no data is a 404.
- **The three are different numbers — never compare one with another.** Retail holds a very
  different share of each contract (2026-11-06: TMF +47.14 %, MTX +17.37 %, TX +5.92 %). When the
  user says 散戶多空比 without naming a contract, the one Blave Studio's page shows is **TMF**;
  always name the contract next to the number.
- **For a series (a backtest, a chart) use `fetch_twfutures_retail_long_short_ratio_history`** —
  one request for the whole range. Never call the single-day function once per day. `start`
  None = the whole history (TX / MTX from 2018-06-05, TMF from 2024-07-29); a range with no
  settled day returns an empty frame, not an error. No local cache.
- Published after the close: in a strategy, use a day's value from the next trading day on.
  There is no `FEED_TIMING` entry, so `align_feed` does not take it.

---

## 期貨三大法人（TaiwanFuturesInstitutionalInvestors）

**In a strategy, attach it with `lib.data.join_tw_flow(df, 'futures_institutional', INTERVAL, START, END, hdrs, id='TX')`**
(one call: fetch + attach by publication time, columns `fut_*`) — copy the recipe in
`references/strategy-code.md` › *Taiwan daily flows*. Joining the frame below by date onto intraday
bars reads the evening's numbers in the morning and the backtest is refused.

**Use `lib.data.fetch_twfutures_institutional` — do not hand-roll the request.** It caches like the
`twmarket_*` daily series and pivots the endpoint's 3-rows-per-day layout into one row per date:

```python
from lib.data import fetch_twfutures_institutional

df = fetch_twfutures_institutional("TX", "2026-01-01", None, hdrs)   # None = up to today
# 12 float columns, 口數:
#   foreign_net_oi / investment_trust_net_oi / dealer_net_oi   未平倉淨口數(多 − 空)
#   {…}_long_oi / {…}_short_oi                                 未平倉多方 / 空方
#   {…}_net_deal                                               當日交易淨口數(買 − 賣)
foreign_net = df["foreign_net_oi"]          # 「外資期貨淨多單」
today_delta = df["foreign_net_oi"].diff().iloc[-1]
```

`futures_id`: `TX`（台指期）、`MTX`（小台）、`TMF`（微台 — its own series, the numbers differ from
`MTX`）; `TE` / `TF` are accepted by the endpoint but not verified. The execution-instrument names
`TXF` / `MXF` map to `TX` / `MTX`. Stock futures have no institutional data (server 404). Source TAIFEX; a day's rows appear after ~15:00 TWN, so a morning
brief on day D reads D-1's positions.

Raw endpoint layout (only if you need the amounts): `GET /studio/market/twfutures/institutional/{futures_id}`
→ 3 rows per day (自營商 / 投信 / 外資) with `long/short_deal_volume/amount`,
`long/short_open_interest_balance_volume/amount`.

---

## 法人持倉成本 (Institutional Carrying Cost)

Blave's estimate of the average cost of one institution's TAIEX-futures position, with its
unrealized / realized PnL — 「外資台指期成本在哪」「外資空單賠多少」 is one call. Never rebuild it
from `fetch_twfutures_institutional`.

```python
from lib.data import fetch_twfutures_carrying_cost

cc = fetch_twfutures_carrying_cost("foreign", None, None, hdrs)   # None = full history / up to today
# index: trading date. columns (float unless noted):
#   net_open_interest, net_open_interest_change   net OI (long − short) in TX-equivalent contracts
#   cost        weighted-average cost, index points (NaN when flat)
#   mark_price  TAIFEX's valuation of the position (settlement-price based)
#   txf_close   TX near-month day-session close
#   unrealized_pnl / realized_pnl / total_pnl     TWD (元)
#   cycle_start (Timestamp) — the settlement day that opened the current cycle
gap = cc["txf_close"].iloc[-1] - cc["cost"].iloc[-1]     # points above (+) / below (−) their cost
```

- `identity`: `'foreign'` / `'investment_trust'` / `'dealer'` (`外資` / `投信` / `自營商` accepted).
  `scope='all'` (default) = TX + MTX ÷ 4 + TMF ÷ 20 in 大台 contracts; `scope='tx'` = 大台 only
  (the basis most Taiwanese sites quote — say which one you used when you compare).
- **Method:** a weighted-average cost ledger. Adding uses that institution's own average trade
  price of the day (TAIFEX 交易契約金額 ÷ 口數 on the side it added); reducing books realized PnL at
  the opposite side's average and leaves the cost unchanged; a flip realizes the whole old position.
  **Every monthly settlement day (third Wednesday, next trading day if closed) starts a new cycle:
  cost resets to the mark, realized PnL to 0** — so `realized_pnl` is "this cycle", not lifetime,
  and the first rows of a cycle say little about where the position was really built.
- **Limits — say them when it matters:** an estimate from daily aggregates, not the institution's
  real fills; futures only (options hedges, especially dealers', are not in it); history from
  **2023-10-18** (TAIFEX keeps about three years). Source TAIFEX (三大法人-區分各期貨契約, 期貨每日交易行情).
- **Timing:** day D's row lands the next morning (Blave jobs 06:55 / 07:40 Taipei). In a
  strategy use `join_tw_flow(df, 'carrying_cost', INTERVAL, START, END, hdrs, id='foreign')`
  (columns `cc_*`); `FEED_TIMING['twfutures_carrying_cost']` = D+1 07:50. `df.attrs['stale']` True =
  the newest trading day's row is not in yet (normal from that afternoon to the next morning).
- No local cache — one request returns the whole history.

---

## Futures Daily Rows (期貨日行情, per contract month)

```python
from lib.data import fetch_twfutures_daily

raw = fetch_twfutures_daily("TX", "2025-01-01", "2025-05-30", hdrs)
# index: date (naive). Several rows per day: every contract month × trading_session
# ('position' = regular session, 'after_market' = evening session), plus calendar spreads.
# columns: futures_id, contract_date, open, max, min, close, spread, spread_per,
#          volume, settlement_price, open_interest, trading_session

day = fetch_twfutures_daily("TX", "2025-01-01", "2025-05-30", hdrs, aggregate=True)
# one row per date: contract_date (the near month used), open, high, low, close,
# settlement_price, volume, open_interest (both summed over all months), is_settlement_day
oi = day["open_interest"]
```

**Notes:**
- `futures_id`: `TX` (台指期), `MTX` (小台), `TMF`, `TE` (電子期), `TF` (金融期), or a stock
  futures id (`CDF`). `TXF` / `MXF` map to `TX` / `MTX`.
- `aggregate=True` takes prices from the nearest monthly contract still trading that day (the
  contract expiring that day is skipped, weeklies ignored) and sums volume and open interest
  over all months. A price of 0 (no trade that day) comes back as NaN there.
- Raw rows: `contract_date` with `/` is a calendar spread; `after_market` rows carry no open
  interest. Pass a `start` — the raw full history from 1998 is a large answer. No local cache.
- **Not a series to trade or backtest on.** Bars for a strategy come from
  `fetch_twfutures_ohlcv` (the continuous near-month series with the roll rule below); use
  this function for open interest, settlement prices and per-month detail.
- Published after the close: in a strategy, use a day's rows from the next trading day on. There is
  no `FEED_TIMING` entry, so `align_feed` / `join_tw_flow` do not take this table.
- `fetch_twfutures_ohlcv` also accepts Shioaji-style `R1` names (`TXFR1` → `TXF`, mapped in the lib only: the API endpoints take the bare `TXF`, `TXFR1` is a 400; strip `R1` before checking the `fetch_stock_futures_ohlcv_symbols` whitelist too). The series is the near-month continuous one under the roll rule below — Shioaji's live `R1` alias flips to the next month at 13:31 on settlement day, the series does not until 15:00. `R2` (next-month continuous) is not this data and is not mapped

---

## Live 1-minute tail (desktop, and 群益 / 永豐 cloud machines)

A live tick (`BLAVE_MODE=live`, not a scheduled report) of an intraday TXF / MXF / TMF strategy extends
the Blave series past its last bar from the first usable live feed, tried in order:

1. **TOUCHANCE (達錢)** — Windows desktop app only, once the user connected it on the data page
   (`references/touchance.md`);
2. **the bound broker's own feed** — 統一 (desktop), 群益 or 永豐 (desktop and cloud): `references/president-broker.md`
   / `references/capital-broker.md` / `references/sinopac-broker.md` › *Quote feed*;
3. **the Blave cache alone.**

Every feed is converted to the cache convention: `[ts_end_utc, o, h, l, c, v]`, labelled by the
minute's END, the closing-match bar and the settlement day's 13:31–14:59 dropped, only the series
month's own span. Blave always comes first: the delta fetch runs as usual, a feed only adds minutes
Blave does not have yet (the last minutes, or a hole inside the window), Blave's values win wherever
both have a minute, and no feed bar ever enters the parquet cache — backtests read exactly what a
cloud machine reads.

A feed is used only if all of these hold: its snapshot is `ok` and written within 90 s; its first bar
is not after Blave's last, and from there its rows have no hole of over 30 minutes a trade can print
(`gap`: rows kept across a stop — app closed Friday evening, opened Monday — miss part of a night; a
weekday holiday is not known here and reads as one); its median close is within 5 % of Blave's; **its closes match Blave's on at
least 60 % of the whole bars both have** (the overlap check — judged from 10 shared bars on, every
schema after the same resample; a whole-feed label shifted by one minute, or the wrong contract month,
fails it as `label_mismatch`); and, for TOUCHANCE only, its last bar is at most 90 s old in a minute a
trade can print (`lag`; 13:45–15:00 and 05:00–08:45 never count, nor the minutes before a session's
first bar can exist). That age is the snapshot's `raw_last_label` — the newest bar TOUCHANCE answered,
its volume-0 no-trade bars included — so a quiet minute is not `lag`, while a TOUCHANCE that stopped
answering still is. A feed that would be given up for a stale / failed snapshot or for `lag` on a day
Blave's trading calendar says is closed makes the tick "market closed" instead (one 3-second lookup,
unknown = a trading day). The night session before a long holiday trades as usual (TAIFEX ran it before
the 2021 and 2026 Lunar New Year closures).

**TOUCHANCE's conversion** (measured 12-03): `Date` + unpadded `Time` are **UTC** and name the bar's
END (`4600` = 00:46 UTC = the 08:46 Taipei first day bar). The night session (07:01–21:00 UTC) never
crosses a UTC midnight, so its `Date` is the UTC day it opened — not the Taipei calendar day (統一 and
群益 stamp that), not the trading day; rows are placed by absolute time only. The series month is
`president_contracts.series_contract` (`TC.F.TWF.FITX.<YYYYMM>`), never TOUCHANCE's HOT alias, so the
roll is the rule above. Prices are points, volume contracts, no divisor.

**TOUCHANCE chips** (up / down volume per bar, live book totals; desktop with TOUCHANCE only):
`references/touchance.md` › *Chips*. Not the same as Blave's `fetch_twfutures_bid_ask_vol`.

**Known differences:** TOUCHANCE also returns a bar for a minute with no trade (volume 0); the Blave
cache has no bar there, so those bars are dropped before the feed's rows are written (all 5 extra night
minutes in 3 days measured were such bars) — the live series and a later backtest see the same minutes.
TOUCHANCE answers the forming minute too; a bar is taken as closed 5 s after its END (it settled within
3.3 s measured). 統一's volume runs ~0.6 % above the cache (spread legs); the overlap check compares
closes only.

**Known limits:** a tick that alternates between a feed and Blave restarts the outage clock each time,
so an on-off outage may be written later than 5 minutes or not at all. A quiet stretch with no trade is not `lag`
(TOUCHANCE still answers volume-0 bars and their labels move `raw_last_label`, though the bars
themselves are dropped). Only a fallback that ends on
the Blave cache and lasts 5 minutes writes `tw_feed_fallback` to the event list (a row on the page, no message; `label_mismatch` and `lag` count; market
closed never does).

---

## TXF daily bars back to 1998 (desktop only)

**Roll rule of the continuous near-month series (TXF, MXF, stock futures; minute and daily
alike):** settlement day is the expiring month for the whole day — its day session ends with
the 13:30 bar, there are no 13:31–14:59 bars, and the next month starts with the 15:00 evening
session; the daily bar of settlement day is the expiring month's. Settlement is the 3rd
Wednesday, or the next trading day when that Wednesday is closed. No price adjustment.

`fetch_twfutures_ohlcv('TXF' | 'MXF' | 'TMF', '1d', start, end, headers)` on the desktop app
(`BLAVE_AGENT_LOCAL=1`) reaches back to **1998-07-21** with TAIFEX's own daily bars, no Blave data
needed (`fetch_txf_daily_public(start, end)` — 期貨每日交易行情). They come from the Blave CDN
(TAIFEX's own numbers; a cold 1998→today fetch takes seconds, cached under
`cache/twfutures_cdn/`). When the CDN cannot be reached the cached copy is served; with nothing
cached the call raises `TwPublicUnavailable` — there is no other key-free source of the history
(TAIFEX's website refuses programs, its open data holds the latest day only), so do not write a
scraper for it.
**A trading day's bar arrives the next morning, by ~07:50 Taipei** (Friday's on Saturday): a live
key-free `'1d'` strategy computes before the 08:45 open, not at 15:00 the same afternoon. With
Blave data the bar is in at ~13:46 the same day. A backtest that ran on the key-free bars has
`txf_daily_free: true` in `stats.json` (written by the runner; its fills are still at 15:00, so
live results will differ) — the app shows this on the backtest page.
- **No Blave data access this turn:** the whole frame is TAIFEX — `df.attrs['source']` = `TAIFEX`.
- **With Blave data:** the Blave series is unchanged (from 2011-01-03, the same bars a cloud
  machine trades on) and a `start` before that gets the TAIFEX bars in front of it, up to the
  bar before Blave's first — `df.attrs['source']` = `TAIFEX/Blave`. If TAIFEX cannot be reached
  the Blave series comes back alone with a printed ⚠️ line.
- **Cloud machine:** Blave only, from 2011-01-03. Intraday schemas have no key-free path anywhere.
- **MXF / TMF** read the same TX prices, and the TAIFEX part starts on that contract's own
  listing day: MXF 2001-04-09, TMF 2024-07-29 (so TMF with Blave data has no TAIFEX part).

**Backtest `START` of a `'1d'` strategy on the desktop defaults to the first bar this fetch
returns — TXF `1998-07-21`, MXF `2001-04-09`, with or without Blave data; TMF `2024-07-29`
without Blave data (with it `2011-01-03`: the Blave series is already the deeper one).**
`2011-01-03` is where the Blave series begins, not a default — it is the earliest `START` only
for intraday schemas and for `'1d'` on a cloud machine. A later `START` is a choice you state
with its reason; never write 「資料從 2011 年起」 for desktop TXF / MXF daily bars.

**Whenever `attrs['source']` names `TAIFEX`, any report or reply citing the bars carries
`資料來源:臺灣期貨交易所`** (en: `Source: Taiwan Futures Exchange`).

TAIFEX stitching: per trading date the lowest listed outright month with a day-session row
(weeklies and calendar spreads ignored) — the same settlement-day rule as above; the 盤後 row
TAIFEX dates to that business day opens the bar and widens high/low, the 一般 row closes it,
volume is both sessions. Where the TAIFEX bars differ from the Blave ones (measured 2024-08 →
2026-09, 515 common days, OHLC otherwise exact):
- **Evening session before a holiday** goes to the next trading day's bar (TAIFEX's own
  dating). Blave's shift rule puts it on a bar dated the holiday itself, so the Blave series
  has a bar on e.g. 2024-10-10 or 2026-02-12 and its next trading day opens with the day
  session; on the TAIFEX bars the next trading day opens with that evening's open.
- **Volume** includes calendar-spread legs (TAIFEX daily count): ~0.7 % above the Blave 1-minute
  sum on an ordinary day.
- Today's day-session row appears about an hour after 13:45; before that the day has no bar
  (the current month is re-asked from its last bar on every call).

---

## Stock Futures Batch Daily (個股期貨)

Taiwan individual stock futures (股票期貨) on listed common stocks (e.g. `CDF` → 2330 台積電). One stock can have both a standard (2,000 shares) and a mini (100 shares) contract; the count changes as TAIFEX lists and delists — read it from `fetch_stock_futures_list`, never hard-code it.

```python
from lib.data import fetch_stock_futures_batch_daily

batch = fetch_stock_futures_batch_daily(['CDF', 'DHF'], "2025-01-01", "2025-05-30", hdrs)
# dict {futures_id: DataFrame}, the raw fetch_twfutures_daily columns (above) with `date` as a
# 'YYYY-MM-DD' column on a RangeIndex instead of the index
```

**Notes:**
- **No Blave data needed on the desktop app** (`BLAVE_AGENT_LOCAL=1`): with no Blave data access this turn, `fetch_stock_futures_batch_daily` returns the same columns and dtypes from TAIFEX's own daily quotes (Blave CDN; a trading day arrives the next morning, by ~07:50 Taipei; `TwPublicUnavailable` when the CDN cannot serve and nothing is cached). Every frame's `attrs['source']` is `TAIFEX` — cite it with the TAIFEX attribution line in *TXF daily bars back to 1998*. A `-` cell in TAIFEX's file is `0` here, as in the Blave rows: filter `volume > 0` before using a price, and expect `max` / `min` of `0` on a session that traded at one price (`open` == `close`). Differences from the Blave rows: no calendar-spread rows (`contract_date` with `/`), a contract-month that traded only through spread legs has `open` / `close` `0` here (the Blave rows put the settlement price there), and a day appears once the CDN has published it (`attrs['asof']`). History from 2010-01-25; delisted 股票期貨 ids are there too. With Blave data, and on a cloud machine, it is the Blave endpoint as before.
- `fetch_twfutures_daily(futures_id, ...)` (*Futures Daily Rows* above) also works for any individual stock futures id, with Blave data only — `fetch_stock_futures_batch_daily` is the parallel/batch form (max 250 ids per call), matching `fetch_twstock_batch` for stocks, and the one to use without Blave data.
- **Daily OHLCV covers every listed stock future.** Intraday/minute bars (`fetch_twfutures_ohlcv(symbol, schema, ...)`) do NOT — that same function also accepts individual stock futures ids as `symbol`, but only `TXF` plus whichever ones currently have backfilled minute-line data (a dynamically-growing subset, nowhere near all of them). Passing an unsupported symbol gets a 400.
- **Check `fetch_stock_futures_ohlcv_symbols(hdrs)` first** to get the current list of symbols supported by `fetch_twfutures_ohlcv` — no need to trial-and-error against the 400:
```python
from lib.data import fetch_stock_futures_ohlcv_symbols, fetch_twfutures_ohlcv

symbols = fetch_stock_futures_ohlcv_symbols(hdrs)  # e.g. ['CDF', 'TXF', ...]
if 'CDF' in symbols:
    df = fetch_twfutures_ohlcv('CDF', '1m', "2025-01-01", "2025-01-31", hdrs)
```
- **Long-history intraday fetches are cheap** — for intraday spans >62 days, `fetch_twfutures_ohlcv` automatically switches to the server's 1m-parquet bulk export endpoint (`/studio/market/twfutures/ohlcv/<symbol>/export/<year>`, one request per calendar year, resampled locally to the requested schema) instead of chunked 28-day JSON fetches. Falls back to chunked fetches automatically if the export endpoint is unavailable. Fetching 100 symbols × multi-year 60m is a few hundred requests, not thousands.
- The direct JSON endpoint's per-request date-range caps are schema-scaled: `1d` 3,650 / `60m` 365 / `30m` 186 / `15m` 93 / `5m` 62 / `1m` 31 days. The lib's auto-chunking already respects these — only relevant when calling the API directly.

### Stock futures list and liquidity ranking

```python
from lib.data import fetch_stock_futures_list, fetch_stock_futures_liquidity_ranking

lst = fetch_stock_futures_list(hdrs)
# index: futures_id ('CDF'); columns: code, stock_id (underlying), stock_name, stock_full_name,
#   unit (shares per contract: 2000 standard / 100 mini), minute_line_enabled
tsmc = lst[lst["stock_id"] == "2330"]              # 2330 has a standard and a mini contract

rank = fetch_stock_futures_liquidity_ranking(hdrs)
# index: futures_id, best first; columns: rank, avg_volume, avg_open_interest
#   (contracts, mean of the last 20 trading days; regular session only — evening session and
#   calendar spreads out, weekly contracts in), the list columns, minute_line_enabled
liquid = rank[rank["unit"] == 2000].head(20)       # compare volumes within one unit only
```

- Use the list to map a stock to its futures id and to check `unit` before comparing lot
  counts — a mini contract's notional is 1/20 of a standard one. `minute_line_enabled` is the
  same coverage as `fetch_stock_futures_ohlcv_symbols`.
- The ranking is rebuilt after the close and cached server-side for an hour; a contract with no
  daily data is absent from it. Neither call is cached locally.
- Not the same as `fetch_stock_futures_ohlcv_symbols` (a plain list of ids that have intraday
  bars, `TXF` included).

---

## Option Put/Call Ratio (TaiwanOptionPutCallRatio)

Official TAIFEX daily put/call open-interest ratio (OI-based PCR), one row per day.

```python
from lib.data import fetch_twfutures_pcr

df = fetch_twfutures_pcr("2024-01-01", "2024-12-31", hdrs)
# index: date (daily, trading days only)
# column: pcr (買賣權未平倉量比率%, float)
```

**Notes:**
- Day D's row lands the next morning (`FEED_TIMING['twfutures_pcr']` = D+1 07:50 Taipei).
- This is the official PCR endpoint (`/studio/market/twfutures/option/pcr`). It is NOT the same as the `put/call` ratio computed by hand from `fetch_twoption_large_traders` / `fetch_twoption_institutional` above. Use this function when you need the official value — do not recompute it.
- `pcr > 100` (ratio > 1.0) tends to be bearish, `< 100` bullish, but in practice read the relative level and trend rather than an absolute threshold.

---

## Index Dividend Points (指數每日除息點數)

Daily dividend points removed from TAIEX by constituent ex-dividend events — realized
history (from 2003) plus forward estimates to today+120. **The correction term for any
TXF basis (正逆價差) logic: raw `futures - spot` reads as a deep discount through the
ex-dividend season (June-Sept) and is NOT a bearish signal — subtract the remaining
dividend points first.**

```python
from lib.data import fetch_twmarket_dividend_points

dp = fetch_twmarket_dividend_points("2026-01-01", None, hdrs)
# index: date (daily; future weekdays zero-filled)
# columns: points (index points), estimated (False = realized, True = forecast)

# fair basis at date t for settlement date T:
remaining = dp[(dp.index > t) & (dp.index <= T) & dp["estimated"]]["points"].sum()
fair_basis = futures_price - (spot_index - remaining)
```

**Notes:**
- `estimated=False` rows are exact (derived from the total-return vs price index spread);
  non-ex days are ~0. `estimated=True` rows combine announced dividends with a last-year
  template for periods not yet announced.
- **More than ~2 weeks before settlement the estimated sum is partly template-based**
  (last year's dates/amounts shifted forward) — treat fair basis as a band, not a point.
  The fetcher prints a warning when the API reports a degraded (under-covered) estimate.
- The realized leg updates ~17:00 Taipei each trading day. The fetcher caches the full
  series with a 1-hour TTL (deliberately not month-file cached — forecasts change daily).

---

## Bid/Ask Volume (TaiwanFuturesBidAskVolume)

TXF 1-minute bid/ask volume aggregated from tick data, including both day and night sessions. History from 2018-02-22 — an earlier `start` is clamped to it. Max 31 days per request — the lib auto-chunks.

```python
from lib.data import fetch_twfutures_bid_ask_vol

df = fetch_twfutures_bid_ask_vol("2024-01-01", "2024-03-31", hdrs)
# index: UTC time (1-minute bars)
# columns: bid_vol (內盤, seller-initiated), ask_vol (外盤, buyer-initiated), total_vol (incl. unclassified)
```

**Notes:**
- bid_vol = 內盤 (seller-initiated / 主動賣), ask_vol = 外盤 (buyer-initiated / 主動買). `ask_vol - bid_vol` is the net aggressive-buy pressure.
- Includes both day (08:45–13:45 TWN) and night (15:00–next day 05:00 TWN) sessions.
- Settlement day follows the bars' roll rule: no rows start between 13:30 and 14:59 (the expiring month has stopped trading; the next month enters with the 15:00 session). The fetcher applies this on return, so months cached before the server-side rebuild need no re-fetch — the cache folder stays `twfutures_bav_TXF`.
- One request and one cache file per month — no need to split manually; a cold fetch that is cut short resumes with the months it lacks. A month the server does not answer raises after two tries (about 2 minutes) — run the same call again.
