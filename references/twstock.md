# 台股資料 — Taiwan Stock Data

> 台股資料（三大法人、融資融券、股權分級、財報、月營收）由 [FinMind](https://finmindtrade.com) 提供；
> **Daily bars (`fetch_twstock_price` / `fetch_twstock_price_adj` and their `*_batch` twins) are the Taiwan Stock Exchange's and Taipei Exchange's own numbers and need no Blave key** — on every machine first from Blave's daily copy of the exchanges' files (Blave CDN), on the desktop else straight from the exchanges (next section; anything citing them carries the source line);
> 股票清單/基本資料（industry_code、listing_date）來自 TWSE/TPEx 官方公司資料，非 FinMind。

**⚠️ 一律優先用下面這些 `lib/data.py` 函式(不只是寫策略時,單純聊天問答也一樣),函式裡沒有的資料才去外面找。** `lib/data.py` 已經做好新鮮度、fallback、cache,手寫腳本沒有這層保護,拿到舊資料或直接崩潰都有可能。若 `lib/data.py` 的呼叫本身失敗,回報失敗,不要改用手寫腳本、更不要拿崩潰前的部分輸出當答案。

## 股票池（Universe）建立

用 `fetch_twstock_list(headers)`（見 `lib/data.py`）—— 回傳 DataFrame，index 為 `stock_id`，
欄位 `name`、`close`、`industry_code`、`listing_date`（`YYYY-MM-DD`）。涵蓋上市 + 上櫃全市場
（含 ETF，`industry_code`/`listing_date` 為 `None`）。基本資料一天更新一次，函式內建 1 天快取。

```python
df = fetch_twstock_list(headers)

# 全部普通股（排除 ETF / 無產業別的證券）
universe = df[df['industry_code'].notna()].index.tolist()

# 依產業別篩選（例如半導體 '24' + 電腦及周邊 '25'）
tech = df[df['industry_code'].isin(['24', '25'])].index.tolist()
```

`industry_code` 是 TWSE/TPEx 原始數字代碼（passthrough，不是解碼過的名稱）。常用代碼：
`15` 航運業、`17` 金融保險業、`22` 生技醫療業、`24` 半導體業、`25` 電腦及週邊設備業、
`26` 光電業、`27` 通信網路業、`28` 電子零組件業、`29` 電子通路業、`30` 資訊服務業、
`31` 其他電子業. Full 35-code map (listed and OTC share the codes): `TWSE_INDUSTRY_NAMES` / `twstock_industry_name(code)` in `lib/data.py`.

**⚠️ Universe 抽樣規則 — 必須分散產業**

台股代碼按產業群組排列（1xxx 水泥/食品、2xxx 紡織/化工/電子、9xxx 其他），直接取前 N 支會集中在少數產業。**回測 universe 必須依產業抽樣**，不得直接用 `[:100]` 截斷：

```python
from lib.data import fetch_twstock_list
from lib.strategy import twstock_universe_by_sector

df = fetch_twstock_list(headers)
universe = twstock_universe_by_sector(df, total=100)                      # every industry, ETFs out
tech = twstock_universe_by_sector(df, total=60, industries=['24', '25'])  # the user named industries
```

Equal draw per industry, the shortfall topped up at random; a fixed `seed` (default 42) gives the same ids from the same list. Run it once in a probe and paste the printed ids into `UNIVERSE` — the universe is a fixed list at backtest start, never drawn at import.

單支股票基本資料查詢用 `fetch_twstock_info(stock_id, headers)` —— 回傳
`{stock_id, name, close, industry_code, listing_date}` 或 `None`（查無此股）；內部直接查
`fetch_twstock_list` 的快取結果，不另外打 API。

---

## 台股日K — 原始 vs 還原價

| 函式 | 來源 | 何時使用 |
|---|---|---|
| `fetch_twstock_price(sid, start, end, hdrs)` | Blave CDN (TWSE `MI_INDEX` / TPEx `dailyQuotes`), else TWSE `STOCK_DAY` / TPEx `tradingStock` | **Charts, "how has it moved"** — actual market prices, what the user sees in a broker app; columns Open/High/Low/Close/Volume (shares; exact from the CDN, TPEx rounded to 1,000 on the `tradingStock` fallback) |
| `fetch_twstock_price_adj(sid, start, end, hdrs)` | same + the exchanges' price-continuity tables: 除權息 (TWSE `TWT49U` / TPEx `exDailyQ`), 減資 (`TWTAUU` / `revivt`), 變更面額 (`TWTB8U` / `pvChgRslt`), ETF 分割・反分割 (`TWTCAU` / `etfSplitRslt`, `etfRvsRslt`) | **Backtests** — backward-adjusted, returns comparable across those dates (factor = the table's 前收盤價 ÷ 參考價, from the event date on; the Blave adjusted series uses the same exchange events, so the two agree except on bars no exchange event reaches (mostly pre-2010 and 興櫃-era history, where Blave falls back to its dividend formula) and on an event day before 17:55, when Blave already carries the morning-listed event); columns Open/Close |

> 除權息後原始價格會向下跳空，還原價則平滑消除跳空，適合計算指標與回報。  
> 用戶問「台積電最近走勢怎樣」→ `fetch_twstock_price`；要跑 SMA 回測 → `fetch_twstock_price_adj`。

**Adjusted level.** On the CDN the factors accumulate from the stock's first CDN day (2010-01-04 at the earliest) whatever `start` is, so two runs with different starts get the same adjusted price on every day they share. The Blave endpoint accumulates from before 2010 (and through 興櫃 days the CDN does not carry), so its adjusted prices are on another level (2330 ≈ 0.77, 2317 ≈ 0.48, CDN ÷ Blave), and since each series is rounded to 2 decimals on its own level, a low-priced stock's daily returns differ too (up to ~0.4% a day). The chain never joins the two: a late CDN keeps its history and takes only the missing days from Blave, put on the CDN's level. Never carry an adjusted price level from one source to another (a stop price, a fixed price threshold) — work in returns or in the unadjusted price. An ex-date on a day the stock did not trade (a halt) takes effect on its next traded day on both sources. The exchange fallback path (no CDN) still accumulates from the window start.

**Free, no key.** The default chain, on every machine, is: **Blave CDN** → the Blave endpoint (a desktop without data access falls straight through, no wait) → on the desktop only (`BLAVE_AGENT_LOCAL=1`) the exchanges month by month → a third-party free source (last resort). The CDN is Blave's daily copy of the exchanges' whole-market closing files (TWSE `MI_INDEX`, TPEx `dailyQuotes`) plus their price-continuity tables, published at `download.blave.org/data/twstock/daily/v1/` around 17:55 Taipei once the exchanges' 17:30 final version is out, from 2010-01-04 on (delisted stocks included): one small file per stock, so five cold stocks take seconds, not the exchange path's ~10 minutes per listed stock. Between 17:35 and the CDN publication (or while the CDN is late) a call that needs today's bar takes just the missing final days from the exchange on the desktop (still short, or a cloud machine: just those days from the Blave endpoint, put on the CDN's adjustment level, so a backtest gives the same numbers whatever the hour; `df.attrs['tail_via'] == 'Blave'` marks it) — never a bar before its 17:35 final. `*_batch` is CDN-first too — per stock up to 40 ids (late days filled the same way), from the whole-market year files above that; the Blave batch takes the rest: ids the CDN does not list (興櫃, a listing newer than the manifest), a start before 2010-01-04, a CDN that is down; an id whose CDN frame is short of the latest final takes only the missing days from Blave, as above. Without Blave access the desktop goes on through the exchange chain for those; a cloud machine gets the access error. A start earlier than the cache is back-filled through the batch endpoint, 50 ids a request, never one request per id. A CDN-served frame (single or batch) that still stops before the latest final carries `df.attrs['asof']` (the day it is complete through) and a ⚠️ line; in a live tick it raises `FeedNotPublished` instead, so the strategy waits rather than trading on the older day. Ids the CDN chain hands to the key-free fallback stop at the latest final too (no 14:00 / 15:30 bar). Before 2010-01-04, an id the CDN does not list, or a CDN that is unreachable or switched off (its manifest says `enabled: false`) goes to the next source with a ⚠️ line. The exchange path: past months fetched once and cached, the current month re-fetched only after the next 17:35 final; TWSE one request per 3 s, TPEx one per second; TWSE has nothing before 2010-01-04; TPEx volume rounded to the thousand; a stock that moved from TPEx to TWSE has only its post-transfer months there (the CDN has both). **Before estimating a long run, check the source:** a cold exchange-path backfill is ~36 s per listed stock-year — only estimate that way when the CDN is not serving (a ⚠️ line names the fallback); if it exceeds ~25 minutes, tell the user how long and offer a shorter first run. **Any report or reply citing these numbers carries 「資料來源:臺灣證券交易所、證券櫃檯買賣中心」** (en: `Source: Taiwan Stock Exchange, Taipei Exchange`), whichever of the exchange sources answered — CDN or exchange path, the data is the exchanges' and naming them is the licence condition. **Cloud machines take the CDN first as well** — it is Blave's own `download.blave.org`, not an exchange site — and fall back to the Blave endpoint only, never to the exchanges or the third-party source: a late CDN takes the missing days from Blave, and Blave's holiday table (not an exchange probe) tells a late CDN from a closed day — a typhoon day included, once Blave adds it that evening or the next morning; `BLAVE_TWSTOCK_DAILY_SOURCE=cdn|public|blave` forces a chain either way (`public` = the old exchange → third-party source → Blave order). `df.attrs['source']` names the supplier (`TWSE` / `TPEx` / `Blave`, or the third-party source's own tag on the last-resort path; `df.attrs['via'] == 'Blave CDN'` when the CDN served it). Today's bar counts from 17:35 Taipei (`FEED_TIMING['twstock_price']`: TWSE 每日收盤行情 versions 14:00 / 15:30 / 17:30, third + 5 min).

---

## Real-Time Quote (即時報價)

| Function | Endpoint | When to use |
|---|---|---|
| `fetch_twstock_quote(sid, headers)` | `/twstock/quote/<sid>` | Single stock — current price check before a trade decision, "what's it trading at right now" |
| `fetch_twstock_quote_batch(stock_ids, headers)` | `/twstock/quote` | Multiple stocks in one call (max 50) — checking several holdings at once |
| `fetch_twstock_quote_all(headers)` | `/twstock/quote/all` | The whole market (~2,800 rows) in ONE request — today's top movers, volume-ratio scans, any "which stocks right now" question |

The first two return a plain **dict** (or `{stock_id: dict}` for batch), not a DataFrame — there is
no date range to index on, only the current snapshot. `fetch_twstock_quote_all` returns a
**DataFrame indexed by `stock_id`** with the same fields as columns (never loop
`fetch_twstock_quote_batch` over the market — one `quote_all` call replaces ~56 of them).
Refreshes approximately every 10 seconds during market and post-market sessions; there is no
history endpoint variant.

```python
quote = fetch_twstock_quote('2330', headers)
# {'open': 2415.0, 'high': 2465.0, 'low': 2415.0, 'close': 2445.0,
#  'change_price': -20.0, 'change_rate': -0.81, 'average_price': 2432.58,
#  'volume': 4245, 'total_volume': 26403, 'amount': 10379025000, 'total_amount': 64227410000,
#  'yesterday_volume': 27390, 'buy_price': 2445.0, 'buy_volume': 17,
#  'sell_price': 2450.0, 'sell_volume': 11, 'volume_ratio': 0.96,
#  'quote_time': '2026-07-03 14:30:00', 'stock_id': '2330', 'tick_type': 2}

quotes = fetch_twstock_quote_batch(['2330', '2317'], headers)
# {'2330': {...}, '2317': {...}}
```

**Notes:**
- `buy_price`/`sell_price` are best bid/ask, not last-traded price — use `close` for last price.
- `tick_type`: `0` = indeterminate, `1` = sell-initiated (賣盤成交), `2` = buy-initiated (買盤成交).
- `quote_time` is a full timestamp (`YYYY-MM-DD HH:MM:SS`), unlike every other twstock
  function's `date`, which is a bare calendar day — don't treat it as a date-only field.
- No local caching by design — the server enforces a 10s Redis TTL, so calling this
  repeatedly in a loop is fine and will pick up fresh data every ~10s; do not add your own
  parquet/file cache on top, it would defeat the purpose.
- Do not use for backtesting — no history exists. Use `fetch_twstock_price`/`fetch_twstock_price_adj` instead.

---

## Minute-Line OHLCV（現股分線）— preferred

Use `fetch_twstock_ohlcv` / `fetch_twstock_ohlcv_symbols` in `lib/data.py` — do not
hand-roll requests (the lib layer adds retry, chunking, monthly parquet cache, and
OHLC sanity checks).

- `fetch_twstock_ohlcv(stock_id, schema, headers, start=None, end=None, adjust=False)` →
  DataFrame with Open/High/Low/Close/Volume, UTC index (Asia/Taipei for `1d`).
  `headers` is the third argument here, unlike the other kline fetchers; the usual
  order `(stock_id, schema, start, end, headers)` is accepted too.
  `schema`: `'1m'`/`'5m'`/`'15m'`/`'30m'`/`'60m'`/`'1d'`. **Volume is in lots (張),
  not shares.** Bars carry minute-START labels; the 13:30 Taipei bar is the closing
  auction. History from 2019-01. `adjust=True` returns forward-adjusted (後復權)
  OHLC — use for backtests spanning ex-dividend dates; same factor pipeline as
  `fetch_twstock_price_adj`, volume unchanged; the server returns 503 (fail-loud)
  if adjustment factors are unavailable, never silently raw prices.
- `fetch_twstock_ohlcv_symbols(headers)` → list of stock_ids that already have
  minute-line data server-side.

**Coverage.** The whole market is backfilled server-side from 2019-01; requesting an
earlier `start` is silently clamped to 2019-01-01. Ongoing tracking per stock:
intraday real-time bars + a daily official correction after market close. Only very
newly listed stocks are demand-driven: seeded on their first query and queued for
deep backfill, so that query may return only recent data — full history usually
lands by the next day. Empty past months are cached locally with a 24-hour TTL
(not permanently), so the cache self-heals once the server has the data.

```python
df = fetch_twstock_ohlcv('2330', '5m', headers, start='2025-01-01', end='2025-06-30')
```

---

## 1-minute bars — use `fetch_twstock_ohlcv`

The `/studio/market/twstock/kbar/{stock_id}` endpoint reads the same minute-line store as
`fetch_twstock_ohlcv`, 31 days per request, with no cache, chunking or `adjust`. There is no lib
wrapper for it on purpose: call `fetch_twstock_ohlcv(stock_id, '1m', headers, start=…, end=…)`
(section above) for 1-minute bars of any span.

---

## Stock news (個股新聞)

```python
from lib.data import fetch_twstock_news

news = fetch_twstock_news("2330", "2026-10-01", None, hdrs)   # 2026-10-01 to today
latest = fetch_twstock_news("2330", None, None, hdrs)          # start None = the last 7 days
# index: publication time (naive, Taipei); columns: stock_id, title, source, link
```

- Per-stock headlines with a link to the outlet's article; outlets vary, and one story can
  appear twice when two outlets ran it.
- The api serves at most 31 days per request; a longer span (at most a year per call) goes in 31-day windows inside the
  call. No local cache.
- Not `fetch_news`: that one is the licensed market headline feed (all markets, titles and
  times only, no link — filter it with `q="台積電"`). Use `fetch_twstock_news` for one stock's
  coverage with links, `fetch_news` for a market-wide scan.

---

## Market cap history (市值)

```python
from lib.data import fetch_twstock_market_value

mv = fetch_twstock_market_value("2330", "2020-01-01", None, hdrs)
# index: date (naive); one column market_value (NTD 元). History from 2004-01-01.
```

Cached one file per stock like `fetch_twstock_per`. For a ranking or a top-N pool use the
whole-market call below — never this one per stock across the market.

### Whole-market market-cap ranking (全市場市值排名)

`fetch_twstock_market_value_all(headers, top=None)` in `lib/data.py` returns the latest
market-cap ranking of the whole market in ONE call — use it whenever a question or a
screen is about market cap (前十大權值股, top-N pool by market cap). Never rebuild the
ranking from per-stock shares × price (that is ~2,000 calls and minutes of waiting).

```python
from lib.data import fetch_twstock_market_value_all

top10 = fetch_twstock_market_value_all(hdrs, top=10)
# columns: rank (1-based, market_value desc), stock_id, name, market_value (NTD 元, int),
#          market ("TWSE" 上市 / "TPEx" 上櫃), is_etf (bool)
top10.attrs["date"]                     # as-of publication date, 'YYYY-MM-DD'
top10.attrs["twse_ex_etf_market_value"] # 上市 ex-ETF market-cap total, NTD 元 int

# Index weight of a 上市 non-ETF stock (the denominator is whole-market even with top=10)
tsmc = top10.iloc[0]                    # 2330 — market "TWSE", not an ETF
share = tsmc["market_value"] / top10.attrs["twse_ex_etf_market_value"]

mv = fetch_twstock_market_value_all(hdrs)          # all ~2,400 rows
pool = mv[~mv["is_etf"]].head(300)["stock_id"].tolist()   # ETF-free market-cap top-300 universe
tpex_only = mv[mv["market"] == "TPEx"]                    # board filter, exact like is_etf
```

Notes:
- Universe = TWSE listed + TPEx OTC + ETFs; 興櫃 (emerging) excluded, ETNs have no data.
- **`is_etf` is the ETF flag** — filter with `mv[~mv["is_etf"]]`. Never by `stock_id` prefix
  (`"00"` is a market convention rather than a contract, and it misses REITs like `01010T`) and
  never by fetching a classification yourself: `is_etf` already IS that classification (FinMind
  `industry_category`) and is the same criterion the denominator uses, so a filtered pool and
  the denominator can never disagree. `is_etf` False means "not in the ETF set", **not**
  "confirmed not an ETF": a security FinMind publishes no category for (REIT `01010T`) is False
  and stays inside the denominator. `market` is a listing-board tag, not an ETF flag.
- **`rank` and `attrs["twse_ex_etf_market_value"]` are different universes.** `rank` is
  whole-market (上市 + 上櫃, ETFs included). The denominator covers 上市 only and excludes ETFs
  (FinMind `industry_category` in `{ETF, 上櫃ETF, 上櫃指數股票型基金(ETF)}`); REITs and
  preferred shares (特別股) are not excluded from it. So the ratio is an index weight
  (權值比重) only for a row whose `market` is `"TWSE"` and which is not an ETF — a TPEx or ETF
  row over this denominator is not a weight. Never describe a row's `rank` as a rank within
  that ex-ETF total.
- Updated once a day after the close (EOD); the server caches the ranking 30 min. Locally the
  FULL ranking is cached 1 hour as a single file and `top` is sliced locally, so repeat calls
  with different `top` are free within the hour. A cache hit that comes back without `market`,
  without `is_etf`, or without either `attrs` entry is discarded and refetched (whether `attrs`
  survive a parquet round-trip depends on the pandas version), so every field is always there.
- `top` must be an int in 1–3000 (validated locally, same range as the server); None = all.
- Errors: 404 = no recent data server-side; 503 = upstream rate limit (`_retry_get` retries
  503 with backoff, so a 503 that surfaces means the retries were exhausted).

---

### ETF holdings (0050 / 0051 持股)

台灣 50, 中型 100 and their ETFs' members ("0050 成分股", "台灣 50 有哪些") → `lib/tw_etf.py`, ONE call.
Blave itself has no index constituent list; the sector and theme lists (`fetch_twstock_sector_constituents`,
`fetch_twstock_theme_constituents`) are not 台灣 50 — never use them, or a market-cap top 50, as a stand-in.

```python
from lib.tw_etf import etf_holdings, HoldingsUnavailable

df = etf_holdings("0050")        # or "0051"
# columns: stock_id, name, weight (% of the fund), shares — largest weight first
df.attrs["as_of"]                # the issuer's trade date, 'YYYY-MM-DD'
df.attrs["source"]               # attribution line every reply or report citing it carries
```

- **It is the ETF's holdings today**, read from the issuer's public page (元大投信, `df.attrs["url"]`) — call it
  "0050 持股", not "台灣 50 指數成分", and give the date and the source line. Desktop app and the user's own cloud
  machine alike; nothing passes through Blave.
- **Only today's list exists.** A backtest over past years on it has survivorship bias (stocks that left the
  index are missing, ones that joined later are in from the start): use it only when the user accepts that, and
  say it in the reply with the backtest. Never present it as the historical list `references/strategy-code.md` ›
  *Lookahead Bias Warning* asks for.
- **A stock pool taken from today's list has the same bias** — `fetch_twstock_list` (and every pool sampled from it)
  holds only the companies listed now. A backtest on one says in the reply 「只含目前還在上市櫃的股票，結果可能偏高」.
- **`HoldingsUnavailable`** (issuer unreachable, its page changed, the answer does not look like that ETF's list):
  say it could not be fetched, then offer the market-cap ranking above as the fallback and say plainly it is not
  the ETF's list. Only 0050 and 0051 are covered (`ValueError` for any other code).

---

## Government bank trading (八大行庫買賣超)

```python
from lib.data import fetch_twstock_gov_bank

df = fetch_twstock_gov_bank("2330", "2025-01-01", "2025-01-31", hdrs)
# index: date (naive); one row per bank per day
# columns: stock_id, bank_name, buy / sell (shares 股), buy_amount / sell_amount (NTD 元)

net = df["buy"] - df["sell"]
daily_net = net.groupby(level="date").sum() / 1000   # the eight banks together, in 張 (lots)
bank_net = net.groupby(df["bank_name"]).sum()        # per bank over the span
```

- Only the eight banks' own rows come back — there is no total row; sum them.
- `start` None = the last 7 days. The api caps a request at 31 days and builds each day from the
  whole market, so a longer span (split into 31-day windows inside the call, at most a year per
  call — a longer one raises) is slow; ask only for the span you need. No local cache.
- Published after the close: in a strategy, use a day's rows from the next trading day on. There is
  no `FEED_TIMING` entry, so `align_feed` / `join_tw_flow` do not take this table.

---

## PE / PB / 殖利率

用 `fetch_twstock_per(stock_id, start, end, headers)`（見 `lib/data.py`）—— DatetimeIndex
（與價格／法人等 fetcher 對齊，可直接 reindex），欄位 `dividend_yield`、`PER`、`PBR`，
資料從 2005-10-01 起。

```python
from lib.data import fetch_twstock_per

per = fetch_twstock_per("2408", "2026-01-01", "2026-07-28", hdrs)
latest = per.iloc[-1]        # dividend_yield / PER / PBR
```

當日資料在盤後直接取自 TWSE／TPEx 官方報表；上櫃比上市晚幾小時發布，未發布時退回 FinMind
（會慢一天）。ETF 沒有 PE 資料——官方報表與 FinMind 都不含，回傳空 DataFrame。

多支股票（價值選股）用 `fetch_twstock_per_batch(stock_ids, start, end, headers)`，見下方 Batch 資料函式。

---

## Dividend Events (股利事件)

Per-stock dividend event history — cash/stock amounts plus record/announce/ex/pay dates.
Use `fetch_twstock_dividend(stock_id, start, end, headers)`; for many stocks use
`fetch_twstock_dividend_batch(stock_ids, start, end, headers)` → `{stock_id: DataFrame}`.

```python
from lib.data import fetch_twstock_dividend

div = fetch_twstock_dividend("2330", "2025-01-01", None, hdrs)
# columns: record_date, period, announce_date, cash_ex_date, stock_ex_date,
#          pay_date, cash, stock, stock_ratio   (RangeIndex — event rows, not a series)
upcoming = div[div["cash_ex_date"] > pd.Timestamp.now().strftime("%Y-%m-%d")]
```

Notes:
- `period` is an **opaque label** (`114年第3季`, `113`, `不適用`, …) — group/compare by
  string, never parse it into a Western year.
- Empty date fields are `''` (empty string), never NaN. An announced event whose ex date
  is not decided yet has `cash_ex_date == ''` — range queries still surface it (the
  filter falls back to `stock_ex_date`, then `record_date`).
- Zero-value rows (`cash == 0 and stock == 0`) are announced **no-distribution** decisions
  and are kept — do not treat them as missing data.
- Unknown / delisted ids and stocks with no dividend history return an empty DataFrame;
  batch omits them silently.
- Full history per stock is cached with a 1-day TTL and sliced locally — repeat calls
  with different ranges are free within the day.

---

## Securities lending trades (借券成交明細)

```python
from lib.data import fetch_twstock_lending

df = fetch_twstock_lending("2330", "2025-01-01", "2025-05-30", hdrs)
# index: date (naive); several rows per day
# columns: stock_id, transaction_type ('競價' / '議借'), volume (張), fee_rate (%), close,
#          original_return_date, original_lending_period (days)

daily_volume = df["volume"].groupby(level="date").sum()
by_type = df.groupby([df.index, "transaction_type"])["volume"].sum().unstack(fill_value=0)
w = df["volume"] * df["fee_rate"]
avg_fee = w.groupby(level="date").sum() / daily_volume   # volume-weighted fee rate
```

History from 2001-05; `start` / `end` None = the whole history / up to today. One request for any
span, no local cache.

- Published after the close: in a strategy, use a day's rows from the next trading day on. There is
  no `FEED_TIMING` entry, so `align_feed` / `join_tw_flow` do not take this table.

---

## Per-stock margin trading (個股融資融券)

One stock's daily 融資 / 融券 — balances, the day's buys and sells, limits. This is NOT the
whole-market total (`fetch_twmarket_margin`, next section): a question about one stock's
融資餘額 / 融資使用率 / 券資比 is answered here.

```python
import numpy as np
from lib.data import fetch_twstock_margin

m = fetch_twstock_margin('2330', '2024-01-01', None, hdrs)   # naive date index, one row per trading day
m['margin_util'] = m['margin_balance'] / m['margin_limit'].replace(0, np.nan)            # 融資使用率
m['short_margin_ratio'] = m['short_balance'] / m['margin_balance'].replace(0, np.nan)    # 券資比
```

API: `GET /studio/market/twstock/margin/<stock_id>`. **Every column is in lots (張), not shares.**

| Column | Meaning |
|---|---|
| `margin_buy` / `margin_sell` | 融資買進 / 賣出 |
| `margin_cash_repay` | 融資現金償還 |
| `margin_balance` / `margin_prev_balance` | 融資今日 / 前日餘額 |
| `margin_limit` | 融資限額 — the cap published on that row's date for the NEXT business day |
| `short_buy` / `short_sell` | 融券買進 / 賣出 |
| `short_cash_repay` | 融券現金償還 |
| `short_balance` / `short_prev_balance` | 融券今日 / 前日餘額 |
| `short_limit` | 融券限額 |
| `offset_loan_short` | 資券相抵 |

Notes:
- Take every figure of a ratio from the same row: `margin_limit` is re-published daily and changes over time.
- History depth is per stock, not one fixed date (`2330`: from 2001-01-05, observed). A deep-end
  question → one narrow probe (`references/lib.md` › *Data-depth discipline*), never a remembered date.
- Per-stock only, no `*_batch` variant: for many stocks, narrow the pool first (Whole-market
  Screening below) and call it on the narrowed pool only, one stock at a time.
- **A limit of 0 is real:** a stock under 停止融資／停止融券 (e.g. moved to 全額交割) keeps its daily row,
  with `margin_limit` / `short_limit` 0 and the old balance winding down — divide only with the
  zero replaced by NaN (as above), never let a 0 limit become `inf`.
- A stock that was never eligible for margin trading (a new listing in its first months, most
  創新板 stocks, some -KY / DR) has no rows at all: the fetch raises an HTTP 404. Leave it out of a
  margin universe; it is not a fetch to retry.
- Never sum it across stocks to get the market — `fetch_twmarket_margin` is the official total.
- In a strategy: `join_tw_flow(df, 'stock_margin', INTERVAL, START, END, hdrs, id='2330')` adds the
  columns prefixed `sm_` (`sm_margin_balance` …), attached by publication time (D 21:05 Taipei) —
  `references/strategy-code.md` › *Taiwan daily flows*.

---

## Market-wide data (大盤)

**In a strategy, attach 三大法人 / 融資融券 / 本益比 / PCR with `lib.data.join_tw_flow` (one call, by publication time) — `references/strategy-code.md` › *Taiwan daily flows*; many stocks at once (Type C) → `align_feed` in the same section. 融資融券 has two kinds there: `margin` = the whole market, `stock_margin` = one stock (previous section).**

Whole-market series — no `stock_id` dimension. Use these for index level, market breadth /
turnover, and market-wide institutional or margin flows; the per-stock functions
(`fetch_twstock_institutional`, `fetch_twstock_margin` above, …) answer a different question
and must not be summed as a substitute.

```python
from lib.data import (
    fetch_twmarket_index,          # (start, end, headers, index_id='TAIEX') → Open/High/Low/Close
    fetch_twmarket_turnover,       # (start, end, headers) → volume, value, trades
    fetch_twmarket_institutional,  # (start, end, headers) → foreign, investment_trust, dealer, total
    fetch_twmarket_margin,         # (start, end, headers) → margin/short balances
    fetch_twmarket_margin_maintenance,  # (start, end, headers) → maintenance_ratio (%)
)

taiex = fetch_twmarket_index("2024-01-01", "2026-07-28", hdrs)   # DatetimeIndex, daily
```

| Function | Columns | Units | Since |
|---|---|---|---|
| `fetch_twmarket_index` | `Open` `High` `Low` `Close` | index points | 1999-01-05 |
| `fetch_twmarket_turnover` | `volume` `value` `trades` | shares / TWD / count | 1990-01-04 |
| `fetch_twmarket_institutional` | `foreign` `investment_trust` `dealer` `total` | TWD, net (buy - sell) | 2004-04-07 |
| `fetch_twmarket_margin` | `margin_balance` `margin_balance_prev` `margin_balance_value` `short_balance` `short_balance_prev` | lots (張), except `margin_balance_value` in TWD | 2001-01-03 |
| `fetch_twmarket_margin_maintenance` | `maintenance_ratio` | percent (151.93 = 151.93 %), 上市 only | 2002-11-26 |

Notes:
- `TAIEX` is the only supported `index_id`; any other value returns 400. The index carries no
  volume column — market turnover comes from `fetch_twmarket_turnover`, keyed on the same dates.
- In `fetch_twmarket_institutional`, `foreign + investment_trust + dealer = total` on every day,
  as TWSE publishes it. 外資自營商 (foreign dealers' own account) is already inside 自營商, so it
  is part of `dealer` once and never part of `foreign` (`foreign` is 外資及陸資(不含外資自營商)).
  TWSE prints 外資自營商 as its own row only from 2017-12-18; before that there is one
  外資(及陸資) row, taken whole as `foreign` (in both this series and the key-free twin).
- `fetch_twmarket_margin_maintenance` (大盤融資維持率) covers 上市 only — there is no 上櫃 series; it is published after the close, so a strategy uses a day's value from the next trading day on (no `FEED_TIMING` entry).
- Margin balances here are whole-market; `margin_balance_value` is the only TWD column, the rest are lots. One stock's 融資融券 → `fetch_twstock_margin` (previous section).
- TXO put/call ratio is a futures/options dataset — see `fetch_twfutures_pcr` in
  `references/twfutures.md`, not here.
- TAIEX daily index dividend points (`fetch_twmarket_dividend_points` — realized +
  forward estimates, the correction term for TXF basis math) is documented in
  `references/twfutures.md` › Index Dividend Points, since its main consumer is
  futures fair-basis logic.
- **Key-free twins, desktop only:** `fetch_twmarket_{index,turnover,institutional,margin}_public(start, end)`
  and `fetch_twfutures_institutional_public('TX'|'MTX'|'TMF', start, end)` return the same columns
  and units straight from TWSE (`MI_5MINS_HIST`, `FMTQIK`, `BFI82U`, `MI_MARGN`) and TAIFEX's open
  data, never through a Blave server. **The TAIFEX one has no history:** its open data is the latest
  trading day alone (out the next morning), so the frame is only the unbroken run of days this
  computer has collected. A run that does not reach back to `start` raises `TwHistoryShort`
  (「資料不足」: the backtest stops, a live tick computes nothing and the position stays). Give the user
  the options (Blave data, or a strategy without this series); never move `start` later just to get past
  it — the indicators go empty and the position goes flat. `TwCalendarUnavailable` is a list that did not
  load: run again later. They run only on the user's own
  computer (`BLAVE_AGENT_LOCAL=1`; elsewhere they raise `TwPublicUnavailable`), one request every
  3 seconds to twse.com.tw; 三大法人 and 融資 cost one request per trading day on a
  cold cache. The key-free 三大法人 starts 2004-05-03 (ask from May 2004, not April). The TAIEX report
  templates use them when this turn has no Blave data access; prefer the Blave functions
  otherwise. Anything citing them carries the attribution line `資料來源:臺灣證券交易所網站`
  / `資料來源:臺灣期貨交易所(政府資料開放授權) https://data.gov.tw/license` (`df.attrs['source']` =
  `TWSE` / `TAIFEX`; keep the licence link) — the TWSE line claims no
  open-data licence: 三大法人 (BFI82U) is not in the TWSE set.

---

## Batch 資料函式

所有台股資料一律用 batch 函式（即使只有 1 支），回傳 `dict {stock_id: DataFrame}`，超過 50 支自動切塊：

A Type C strategy does not catch `lib.data.BatchIncomplete` and never goes on with its `.partial`: the backtest fails, and a live tick sends a fetch_error alert and retries on its own. Ids no source has (delisted, a wrong code) are simply absent from the dict — skip them with `.get(sid)` (as in `examples/tw100_foreign_zscore`).

```python
from lib.data import (
    fetch_twstock_price_adj_batch,              # (stock_ids, start, end, headers) → Open/Close
    fetch_twstock_price_batch,                  # (stock_ids, start, end, headers) → 原始日K OHLCV（含 High/Low）
    fetch_twstock_per_batch,                    # (stock_ids, start, end, headers) → dividend_yield/PER/PBR
    fetch_twstock_institutional_batch,          # (stock_ids, start, end, headers) → foreign_net（= foreign_buy − foreign_sell，單位是股，÷1000 才是張）及原始欄位
    fetch_twstock_shareholding_batch,           # (stock_ids, start, end, headers) → shareholders 欄
    fetch_twstock_foreign_shareholding_batch,   # (stock_ids, start, end, headers) → 外資持股比率/股數
    fetch_twstock_financials_batch,             # (stock_ids, headers, types=None) → 損益表 long format
    fetch_twstock_balance_sheet_batch,          # (stock_ids, headers, types=None) → 資產負債表 long format
    fetch_twstock_monthly_revenue_batch,        # (stock_ids, headers) → revenue, revenue_month, revenue_year
    fetch_twstock_ratios_batch,                 # (stock_ids, headers, start=None, end=None) → 財務比率寬表（roe_q / roe_ttm …，見 Financial ratios）
)
```

**Daily bars for a pool of more than a few dozen stocks: `fetch_twstock_wide(stock_ids, start, end, headers, fields=('Open', 'Close'), adjust=True)`** → `{field: DataFrame(date × stock_id)}` — the batch's numbers cell for cell, without one DataFrame per stock (the whole market from 2015: about 0.85 GB at the peak for Open + Close, the batch about 2.5 GB). `fields` from `Open`, `High`, `Low`, `Close`, `Volume` (shares), `Amount` (成交金額, TWD); `adjust=False` gives the raw prices (with `fetch_twstock_price_batch`'s invalid-bar drop). `Volume` / `Amount` are the exchange's numbers as they are — 0 on a listed day with no trade, never the previous day's — and NaN where the stock has no row (not listed yet, halted all day, delisted). Columns: the ids asked, in order, that have a row in the window. Same sources, `BatchIncomplete` and live refusal as the batch; ids the CDN does not list come through the batch chain (their `Volume` is then the batch's, `Amount` NaN — a ⚠️ line says so).

`fetch_twstock_foreign_shareholding_batch` 主要欄位：

| 欄位 | 說明 |
|---|---|
| `ForeignInvestmentSharesRatio` | 外資持股比率（%） |
| `ForeignInvestmentShares` | 外資持股股數 |
| `ForeignInvestmentRemainRatio` | 外資剩餘可投資比率（%） |
| `ForeignInvestmentRemainingShares` | 外資剩餘可投資股數 |
| `NumberOfSharesIssued` | 已發行股數 |

## Broker-branch flows (分點): discontinued from 2027-01-02

Works as before through 2027-01-01; from 2027-01-02 00:00 Taipei time it is not offered. From that moment
`fetch_twstock_broker_net`, `fetch_twstock_all_broker_net`, `fetch_twstock_branch_daily_net`,
`fetch_twstock_trader_flows`, `fetch_twstock_broker_search`, `join_tw_flow`'s `broker_total` /
`broker_branch` and `align_feed` / `feed_available_at` on any of them raise `FeedDiscontinued`.

- Before that day too, never write a new strategy on it, and tell a user whose strategy uses it that it
  stops on 2027-01-02.
- From that day, never scrape it from a website or read the old `cache/twstock_broker_*` files instead:
  those files stop where the feed stopped.
- From that day, an existing Type A / C strategy that asks for it is refused in every run, also when it
  catches the error. Live, the last target stays. While it is refused, stops the strategy computes from
  bars are not computed either; stop orders already resting on the exchange still work. Tell the user all of this
  without being asked: which strategy it is, that no signal manages its position any more, that the
  strategy's own stops are not running. Then ask whether to stop it or rebuild it on another feed.
- A Type B strategy schedules itself and places its own orders, so nothing refuses it: one that catches
  the error keeps ordering without the data. Read each Type B that uses these functions, tell the user,
  and stop it or rewrite it with their agreement.
- Never remove the call and let the rest trade on: that is a different strategy and needs its own
  backtest first.
- Closest feeds that remain: 三大法人 (`fetch_twstock_institutional`), 八大行庫 (`fetch_twstock_gov_bank`,
  short spans), 融資融券 (`fetch_twstock_margin`), 外資持股 (`fetch_twstock_foreign_shareholding_batch`).
  None of them says which branch traded.

---

## Whole-market Screening (全市場選股)

**Never fan out per-stock fetchers across many stocks (including your own ThreadPool)** — the
per-stock endpoints are rate-limited; ~300 stocks already push 429 backoff into minutes. The
batch functions above take 50 ids per request, ~40 requests for the whole market. From 400 ids
up, the daily price fetchers' recent days and a filing-day refresh of monthly revenue / ratios come
from one whole-market request per dataset instead — same frames, same cache.

Work as a funnel — narrow the pool first, then pull time series (measured on the uid=1 machine):

1. **Narrow the pool (seconds)**: `fetch_twstock_screener` (one POST: valuation, profitability,
   balance-sheet health, revenue / EPS growth, recent returns and institutional flows on the latest close, and can drop
   disposition / attention stocks — next section) or `fetch_twstock_market_value_all` (whole-market market-cap
   ranking in one call — THE first-layer filter for market-cap conditions: top-N pool, 前十大權值股;
   ETFs are in it, drop them with `~df["is_etf"]` and never by code prefix;
   `fetch_twstock_list` itself has no market-cap column), `fetch_twstock_list` (industry), `fetch_twstock_quote_all`
   (whole-market change/volume ratio, one request), `fetch_twstock_monthly_revenue_batch` /
   `fetch_twstock_per_batch` (fundamental / value conditions) → down to a few hundred stocks.
   Per-stock `fetch_twstock_market_value` history is for the already-narrowed pool only.
2. **Time-series conditions (~10–30s per 100 stocks)**: on the narrowed pool use
   `fetch_twstock_price_batch` (KD / breakout and other conditions needing High/Low),
   `fetch_twstock_price_adj_batch` (moving averages / returns),
   `fetch_twstock_institutional_batch` (consecutive institutional buying).
3. Pulling time series for the whole market without narrowing takes ~2–3 minutes per pass —
   only do this when the user explicitly asks for a full-market scan, and say up front how
   long it will take.

---

## Sector rotation (板塊輪動) and the screener

Blave data, any machine (cloud or desktop with data access). No local cache — each call is "now".

**Which breadth function:**
- `fetch_twstock_sector_overview(headers, window=20)` — the ~32 TWSE sector indices (類股指數):
  returns, relative strength vs TAIEX, rotation quadrant, institutional flows per sector.
- `fetch_twstock_sector_up_share(headers, days=365)` — daily % of those sector indices that
  closed up: a breadth history at the sector level. The denominator is the sectors with a change
  figure that day, so it can vary.
- `fetch_twstock_sector_constituents(slug, headers)` — a sector's five largest stocks.
- `fetch_tw_sector_breadth(headers)` / `fetch_tw_breadth_public()` — up / down **stock** counts
  per 產業別 for the latest session, from TWSE open data, **desktop only** (`references/lib.md`).
  On a cloud machine there are no stock counts; use the three above and say they count sectors,
  not stocks.

```python
from lib.data import (fetch_twstock_sector_overview, fetch_twstock_sector_up_share,
                      fetch_twstock_sector_constituents)

ov = fetch_twstock_sector_overview(hdrs, window=20)        # window 10 / 20 / 60 days
# index: slug ('semiconductor', 'shipping', …); columns: name, group ('elec' / 'fin' / 'trad'),
#   weight (% of mapped market cap), returns.d1 / .d5 / .d10 / .d20 / .d60 / .ytd (percent),
#   rs = 100 × (sector close ÷ its close `window` days ago) ÷ (TAIEX close ÷ its close `window`
#        days ago), so 100 = in line with TAIEX; momentum = 100 + the 5-day change in rs; both
#        clamped for the chart (`clamped` says when),
#   quadrant ('leading' / 'weakening' / 'improving' / 'lagging', from the unclamped values),
#   migration_days, tail, foreign / trust / dealer (that day's net buy, 億元, estimated),
#   foreign_win / trust_win / dealer_win (summed over `window`), foreign_win_prev, stats.*
ov.attrs["date"]          # as-of close
ov.attrs["concentration"]["top3_buy_share"]   # 0–1: top 3 sectors' share of foreign net buying
ov.attrs["summary"]       # up / down = sector counts; whole-market foreign_total / trust_total (億元)
                          # with streaks; margin_change (億元), margin_pctl
leaders = ov[ov["quadrant"] == "leading"].sort_values("returns.d5", ascending=False)

up = fetch_twstock_sector_up_share(hdrs, days=250)        # Series pct_up, percent, by date (≤ 730 days)

top5 = fetch_twstock_sector_constituents("semiconductor", hdrs)
# columns: stock_id, name, chg (percent), foreign (億元, estimated),
#   themes: [{'slug': 'ai', 'name': {'zh': …, 'en': …, 'cn': …}}, …] ([] = none, or the theme store is down)
# attrs: date, total
```

- Sector flows are estimates (each stock's net shares × that day's close, summed by sector);
  say so when quoting them. Constituents: only the top five by market cap come back, `attrs['total']`
  is the sector's full count.

### Screener (選股器)

One POST over Blave's nightly whole-market snapshot — the first call for any multi-condition
screen on fundamentals, valuation, returns or institutional flows:

```python
from lib.data import fetch_twstock_screener

df = fetch_twstock_screener(
    hdrs,
    filters=[
        {"indicator": "dividend_yield", "operator_id": 3, "value": 5},     # >= 5 %
        {"indicator": "per", "operator_id": 4, "value": 15},               # <= 15 倍
        {"indicator": "market_cap", "operator_id": 3, "value": 300},       # >= 300 億元
        {"indicator": "industry", "op": "not_in", "values": ["17"]},       # no 金融保險
        {"indicator": "exclude", "values": ["disposal", "notice"]},        # drop 處置股 / 注意股
    ],
    sort={"indicator": "dividend_yield", "dir": "desc"},
    limit=100,                                                              # 1–300
)
df.attrs["total"]   # matches before `limit`
df.attrs["as_of"]   # the snapshot's close
```

- `operator_id`: 1 `>`, 2 `<`, 3 `>=`, 4 `<=`; a stock with no value never matches.
- Numeric keys: `per`, `pbr`, `debt_to_equity`, `interest_coverage_ttm` (倍); `dividend_yield`,
  `roe_ttm`, `gross_margin_q`, `operating_margin_q`, `rev_yoy`, `eps_yoy_q`, `eps_yoy_std_8q`,
  `debt_ratio`, `current_ratio`, `ret_5d` / `ret_20d` / `ret_60d` (percent, returns
  dividend-adjusted); `eps_ttm`, `close` (元); `market_cap`, `turnover_20d`, `fcf_ttm`, `foreign_5d` /
  `_20d` / `_60d`, `trust_5d` / `_20d` / `_60d` (億元, flows estimated, positive = net buy).
- `eps_yoy_std_8q` = sample standard deviation of quarterly EPS YoY over the 8 quarters ending at
  `fin_quarter` (lower = steadier EPS growth; null if any quarter is missing). A near-zero base quarter makes it large.
  `debt_to_equity` is null when equity ≤ 0; `current_ratio` is null for most financials (banks, insurers,
  financial holding companies).
- Units: `current_ratio` and `debt_ratio` are percent (`current_ratio` 200 = 2×, so "current ratio above
  1.5" is `current_ratio >= 150`, never `>= 1.5`); `debt_to_equity` is a multiple (`<= 1` = liabilities
  no larger than equity).
- Set filters: `market` (`twse` / `tpex`), `industry` (產業別 codes, `TWSE_INDUSTRY_NAMES`),
  `theme` (concept-theme slugs), each with `op` `in` / `not_in`.
- Default universe is common stock; `include_types` adds `etf`, `etn`, `reit`, `preferred`, `dr`.
  Default sort: market cap, descending.
- Rows carry `fin_quarter` / `rev_month` (the filing each fundamental comes from) — quote them
  with the numbers. An unknown key or value is a 400 whose message names it: fix the condition,
  never drop it to make the call pass.
- It is a snapshot of the latest close: not for backtests (no history), and not a substitute for
  the time-series conditions in *Whole-market Screening* step 2.


---

## Concept themes (題材族群) and institutional breadth (法人買超族群)

Blave data, any machine. No local cache. A theme's `name` (and a member's `reason`) is a
`{'zh', 'en', 'cn'}` dict — show the one in the user's language (`name['zh']` for 繁中), never the
dict itself. A TWSE sector's `name` is a plain string.

```python
from lib.data import (fetch_twstock_theme_overview, fetch_twstock_theme_constituents,
                      fetch_twstock_theme_index, fetch_twstock_chip_breadth,
                      fetch_twstock_chip_breadth_constituents)

th = fetch_twstock_theme_overview(hdrs, window=20)          # window 10 / 20 / 60
# index: slug ('ai', 'memory', …); name {'zh','en','cn'}, count, returns.d1 … .d60 / .ytd (percent),
#   returns_backfill.* (True = that return reaches back before the list took effect),
#   foreign / trust / dealer (that day, 億元, estimated), foreign_win / trust_win / dealer_win,
#   foreign_win_ex_top, foreign_buy_members, top.stock_id / top.name / top.mv_share (%), top5,
#   stats.* — top, top5 and mv_share use market caps as of the list's effective date
th["name"].str["zh"]                                         # display names
th.attrs["date"], th.attrs["summary"]                        # as of; up / down theme counts, top / bottom

mem = fetch_twstock_theme_constituents("memory", hdrs)
# one row per member: stock_id, name, market, sector_slug, chg (%), foreign (億元), ret20 (%),
#   rev_yoy (%), roe (%), foreign_share_chg_20d (pp), disposal, delisted, also (other themes),
#   reason {'zh','en','cn'}, sources [{'date','kind','label': {'zh','en','cn'},'url'}]
mem.attrs["name"], mem.attrs["changes"]                      # name dict; added / removed vs last month

idx = fetch_twstock_theme_index("memory", hdrs, range="1y")  # '3m' / '1y' / '3y'
# index: date; value (equal weight, total return, 100 on attrs['base_date']), taiex / tpex (same
#   base), n, snapshot_ym, is_backfill

cb = fetch_twstock_chip_breadth("theme", hdrs, window=20, inst="foreign")   # scope 'theme' / 'sector'
# index: slug, ranked by inst; name, total, foreign.buy / .ratio (%) / .gap (pp vs market) / .rank,
#   trust.* the same; attrs as_of, baseline (the market's own share), excluded (groups too small)
who = fetch_twstock_chip_breadth_constituents("theme", "memory", hdrs, window=20)
# stock_id, name, market, foreign / trust ('buy' / 'sell' / 'flat'), market_cap (億元),
#   ret_20d (%), foreign_20d (億元), themes, disposal / notice
```

- Themes are Blave's own curated lists, revised monthly (`snapshot_ym`, `attrs['changes']`); they
  span 上市 and 上櫃. Say "Blave's list" when you quote membership.
- **Backfill is hindsight.** `fetch_twstock_theme_index` rows with `is_backfill` True (and a
  `returns_backfill` True return) are computed with a list chosen after the fact — survivorship
  bias. Never backtest on them, and say so when a chart or a return reaches into them.
- Chip breadth counts companies, not money: `foreign.ratio` = % of the group's counted companies
  (common stock only) the foreign investors net-bought over the window; `gap` compares it with the
  same share for the group's market (`attrs['baseline']` — 上市 only for `sector`, 上市 + 上櫃 for
  `theme`). A group can be mostly bought while its net flow is negative; quote both if you use both.
  Groups with fewer than `attrs['min_group']` companies are in `attrs['excluded']`, not ranked.
- Flow figures (億元) are estimates: daily net shares × that day's close.
- All of these are built after the close: in a strategy use a day's numbers from the next trading
  day on (no `FEED_TIMING` entry; `align_feed` / `join_tw_flow` do not take them).
- Cite the institutional data with `attrs['sources']['institutional']` (chip breadth), in the
  user's language.

---

## 注意股／處置股 — attention and disposition stocks

Exchange announcements: 注意股 (attention, `kind='notice'` — unusual price / volume / turnover
flagged that day) and 處置股 (disposition, `kind='disposal'` — for a period the stock trades by
periodic call auction, e.g. one match every 2–20 minutes, and buyers must prepay in full).
Source: TWSE and TPEx announcements, served by Blave
(`GET /studio/market/twstock/alerts`). Cite it as 「資料來源：臺灣證券交易所、證券櫃檯買賣中心」.

```python
from lib.data import fetch_twstock_alerts, twstock_disposal_mask

today = fetch_twstock_alerts(hdrs)                                           # disposals in force today + notices announced today (a disposal announced today that starts tomorrow is NOT here)
disp  = fetch_twstock_alerts(hdrs, start='2026-10-13', end='2026-10-13', kind='disposal')  # in force that day
hist  = fetch_twstock_alerts(hdrs, start='2001-01-01', stock_id='2492', kind='disposal')    # one stock, whole history
mask  = twstock_disposal_mask(universe, close_df.index, hdrs)                # dates × stocks, True = under disposition
```

| Table | From |
|---|---|
| TWSE disposals, TWSE notices | 2001-01 |
| TPEx notices | 2002-02 |
| TPEx disposals | 2003-09 (2002-02 – 2003-08 exist only as a static page and are not included) |

**Rows.** One row per announcement; index = `date`, the **announcement day** (repeats — several
stocks a day). `start` / `end` = the disposal period, both days included (NaT on notices).
`count` = the exchange's cumulative count. `condition` = the trigger as published (disposal:
「連續三次」, 「連續3個營業日」…; notice: the clauses cited, 「第一款、第五款」). `measure` =
disposal type (第一次處置 / 第二次處置 / 再次處置 / 人工管制撮合 / 收足五成款券 …; empty on early
TPEx rows → None). `reason` = full announcement text. `close` / `pe` = closing price and P/E on
the announcement (NaN on every TWSE disposal). `stock_id` covers warrants, ETFs and convertible
bonds too (`037060` is a warrant).

**`match_minutes`** (Int64) = the N of 「約每N分鐘撮合一次」 read from the text; `<NA>` when the
text names none — every TWSE disposal before ~2011 (the text is blank), and measures that are not
periodic matching. The minutes follow the rules of the day (TPEx 5 / 20 → 2 from 2026-08-10);
never assume a value.

**Range semantics** (same as the api): a disposal is returned when its PERIOD overlaps
`start`–`end`, a notice when its announcement day is inside it — so
`start=end=D, kind='disposal'` is "under disposition on D". No `start` / `end` → today; no `end`
→ today; no `start` → 2001 with `stock_id`, else `end` − 365 days. Whole-market ranges over 366
days are split per calendar year for you; finished years are cached for good, the current year
for 1 hour. With `stock_id` it is one request for the stock's whole history (cached 1 hour).
A disposal can overlap the next one for the same stock (a 第二次處置 announced inside the first).

**Updates.** Blave's store refreshes at 17:45, 21:30 and 07:00 Taipei. The exchanges announce
after the close; a TPEx evening announcement may only arrive in the 07:00 run. `FEED_TIMING`
(`'twstock_alerts'`) takes an announcement as known from 07:30 the next day.

### Backtest: drop disposed stocks from the universe

A disposal is announced after the close of the day before its period starts and is in force
from the next trading day. `twstock_disposal_mask` turns the announcements into "under
disposition on day D" — knowable before D's open, so it carries no look-ahead:

```python
def fetch_data(hdrs):
    from lib.data import fetch_twstock_price_adj_batch, twstock_disposal_mask
    px = fetch_twstock_price_adj_batch(UNIVERSE, START, END, hdrs)
    close_df = pd.DataFrame({s: df['Close'] for s, df in px.items()}).sort_index()
    open_df  = pd.DataFrame({s: df['Open'] for s, df in px.items()}).reindex(close_df.index)
    disposed = twstock_disposal_mask(close_df.columns, close_df.index, hdrs)
    return close_df, open_df, disposed

def compute_signals(data):
    close_df, open_df, disposed = data
    score = close_df.pct_change(20).where(~disposed)          # a disposed stock is not ranked
    ...
    w[disposed.to_numpy()] = 0.0                              # held into a disposal → exit next open
```

- `weights[disposed] = 0` exits at the next open, so the first disposal day is still held. Avoiding
  that day too would need the announcement at the previous bar's close, which it is not —
  **never `disposed.shift(-1)`**.
- The mask fetches whole-market disposals once (per calendar year, from the first date's year),
  never per stock; an id with no disposal is all False.
- `start` / `end` are the announced period. A market holiday or a trading suspension inside it
  extends the real end; the data does not record that extension.
- Need notices as a signal (e.g. 「注意股次數」)? Pivot `fetch_twstock_alerts(..., kind='notice')`
  to one row per announcement day and attach it with `align_feed(..., 'twstock_alerts', ...)` —
  never join on `date`.

---

## Financial ratios (財務比率)

Ready-made quarterly ratios, computed by Blave from the three statements — use these before
deriving a ratio by hand (the hand-made ROE below uses period-end equity; this one uses the
average, so do not mix the two).

```python
from lib.data import fetch_twstock_ratios, fetch_twstock_ratios_batch

r   = fetch_twstock_ratios('2330', hdrs)                              # one stock, whole history
rat = fetch_twstock_ratios_batch(universe, hdrs, start='2020-01-01')  # {sid: df}, 50 ids per request, chunked for you
roe = pd.DataFrame({sid: df['roe_ttm'] for sid, df in rat.items()})   # dates × stocks
```

API: `GET /studio/market/twstock/ratios/<stock_id>` and `GET /studio/market/twstock/batch/ratios`.
Wide frame, index = **quarter end**, history from 2013-03-31. `start` / `end` only cut the
returned rows (the cache holds the whole history, 30-day TTL, refreshed when a filing falls due).

| Columns | Unit |
|---|---|
| `gross_margin`, `operating_margin`, `pretax_margin`, `net_margin`, `opex_ratio`, `roe`, `roa` — each `_q` and `_ttm` | % (already ×100) |
| `revenue_yoy`, `revenue_qoq`, `operating_income_yoy`, `net_income_yoy`, `eps_yoy` — each `_q` and `_ttm` | % (already ×100) |
| `eps`, `revenue_per_share`, `fcf_per_share` — each `_q` and `_ttm` | TWD per share |
| `fcf_q`, `fcf_ttm` | TWD, raw amount (not thousands) |
| `interest_coverage`, `receivable_turnover`, `inventory_turnover`, `asset_turnover`, `cfo_to_net_income` — each `_q` and `_ttm` | times |
| `debt_ratio`, `current_ratio`, `quick_ratio` (period end, no suffix) | % (already ×100 — 245.76 means 2.46×) |
| `equity_multiplier` (period end, no suffix) | times |

`_q` = the quarter alone; `_ttm` = the trailing four quarters summed, NaN when any of the four
is missing.

Definitions that differ between data vendors — state them when you report a number:

- **Single-quarter ROE / ROA are not annualised**; the denominator is the average of the
  previous and the current quarter-end balance. `roe_ttm` / `roa_ttm` (TTM net income ÷ the
  average of the balance four quarters back and now) are the annual figures. Net income is
  total net income (`IncomeAfterTaxes`), equity is total equity.
- **Turnover**: `_q` = the quarter's flow ÷ average of previous and current quarter-end balance
  (not annualised); `_ttm` = four-quarter flow ÷ average of the balance four quarters back and
  now. Receivables include related-party receivables.
- **Growth** = (now − base) ÷ |base| × 100; a base of 0 → NaN. `_ttm` growth compares TTM with
  the TTM a year (`*_yoy_ttm`) or a quarter (`revenue_qoq_ttm`) earlier.
- **Per-share columns** use shares = parent-company net income ÷ EPS (the filing's own weighted
  share count, right for any par value), taken from the quarter with the largest |EPS| of the
  last four; all four under 0.1 → NaN.
- **Interest coverage** = (pre-tax income + interest) ÷ interest, interest from the cash flow
  statement's `InterestExpense`; NaN unless interest > 0.
- **Quick ratio** = (current assets − inventories − prepayments) ÷ current liabilities.
- **Free cash flow** = operating cash flow − |capex| (`PropertyAndPlantAndEquipment`),
  single-quarter values (the cash flow statement itself is year-to-date).
- **ROE** is NaN when average equity ≤ 0, `equity_multiplier` when period-end equity ≤ 0,
  `cfo_to_net_income` when net income ≤ 0.

**NaN, never 0.** A missing line item or a zero denominator is NaN — rank with `dropna()`, do
not `fillna(0)`. Financial-sector issuers lack many lines, so whole columns are NaN for them:
`gross_margin`, `operating_margin`, `receivable_turnover`, `inventory_turnover` for every
financial issuer checked; financial holdings also `current_ratio` / `quick_ratio` /
`operating_income_yoy`; banks, securities firms and insurers file no `Revenue`, so every
revenue-based column (margins, `opex_ratio`, `revenue_*`, `asset_turnover`) is NaN too. There is
no sector switch — it follows each filing, so test for NaN instead of assuming a list. `roe`,
`roa`, `eps`, `debt_ratio`, `equity_multiplier` are the columns that work across sectors.

**No statements:** an ETF or any code without financial statements raises
`requests.HTTPError` (404) from `fetch_twstock_ratios` and is simply absent from the
`fetch_twstock_ratios_batch` result — tell the user the code has no financial statements.

**Not here:** PER / PBR / dividend yield → `fetch_twstock_per_batch`; monthly-revenue YoY / MoM
→ `fetch_twstock_monthly_revenue_batch`.

**Lookahead:** a row is stamped with the quarter end but is public only from the dates in
*Lookahead Bias — 財報可用日期* below. Attach it with `align_feed(df, ratios_wide,
'twstock_ratios', INTERVAL, bar_tz='Asia/Taipei')` (`'twstock_financials_finance'` for
financial-sector issuers) — never join on the date. The store keeps the latest version of each
quarter: a restated filing replaces the earlier numbers.

---

## 財報因子計算

財報資料為 long format，先 pivot 再計算：

```python
fin_all = fetch_twstock_financials_batch(universe, hdrs)     # {sid: df}
bs_all  = fetch_twstock_balance_sheet_batch(universe, hdrs)
rev_all = fetch_twstock_monthly_revenue_batch(universe, hdrs)

for sid in universe:
    fin = fin_all[sid].pivot_table(index='date', columns='type', values='value', aggfunc='last')
    bs  = bs_all[sid].pivot_table(index='date', columns='type', values='value', aggfunc='last')
    rev = rev_all[sid]

    roe          = fin['IncomeAfterTaxes'] / bs['Equity']    # ROE
    gross_margin = fin['GrossProfit'] / fin['Revenue']       # 毛利率
    eps_yoy      = fin['EPS'].pct_change(4)                  # EPS YoY（同季比）
    rev_yoy      = rev['revenue'].pct_change(12)             # 月營收 YoY
```

Whole market and only a few items needed → pass `types=` (the balance sheet is ~110 items per
stock, most of the download): `fetch_twstock_balance_sheet_batch(universe, hdrs, types=['Equity'])`.
Only those `type` rows come back; the full frame's cache is untouched. At most 50 names per
call; an empty list raises `ValueError` (pass `None` for every item).

損益表 key types：`Revenue`、`GrossProfit`、`OperatingIncome`、`IncomeAfterTaxes`、`EPS`

資產負債表 key types：`TotalAssets`、`Equity`

### Cash-flow statement (現金流量表)

Ready-made free cash flow per quarter / TTM is in `fetch_twstock_ratios` (`fcf_*`, Financial
ratios above) — use that first. The raw statement, one stock at a time (no `*_batch` variant):

```python
from lib.data import fetch_twstock_cashflow

cf  = fetch_twstock_cashflow('2330', hdrs)      # long format: index = quarter end, type / value / origin_name
ytd = cf.pivot_table(index='date', columns='type', values='value', aggfunc='last')
cfo = ytd['CashFlowsFromOperatingActivities']
prev = cfo.reindex(cfo.index - pd.offsets.QuarterEnd(1)).values   # the row three months earlier, NaN if missing
cfo_q = cfo.where(cfo.index.month == 3, cfo - prev)                # YTD → single quarter (Q1 as is)
```

API: `GET /studio/market/twstock/cashflow/<stock_id>`; history from 2013; values in **TWD (元, full
amount, not thousands)** — the same numbers `fcf_*` is computed from; cache refreshed when a
filing falls due (attach with `align_feed` source `'twstock_cashflow'`, after pivoting).

- **Flow items are year-to-date cumulative, as filed in Taiwan:** the `03-31` row is Q1, `06-30`
  is Q1+Q2, `09-30` Q1–Q3, `12-31` the full year. One quarter = the row minus the same year's row
  three months earlier (Q1 as is); a missing earlier row → NaN, never the YTD figure. The snippet
  above does exactly that.
- Balances (`CashBalancesBeginningOfPeriod` = start of the YEAR, `CashBalancesEndOfPeriod` =
  quarter end) are point-in-time — never difference them.
- Filter on `type`, not `origin_name` (the same item's label changes between years). The item
  set varies by company and year; treat the returned `type`s as the list.

Key types: `CashFlowsFromOperatingActivities` 營業活動、`CashProvidedByInvestingActivities` 投資活動、
`CashFlowsProvidedFromFinancingActivities` 籌資活動、`PropertyAndPlantAndEquipment` 取得不動產廠房及設備
(capex, negative)、`Depreciation` / `AmortizationExpense`、`CashBalancesIncrease`、
`CashBalancesBeginningOfPeriod` / `CashBalancesEndOfPeriod`

---

## Lookahead Bias — 財報可用日期

| 季別 | 財報公告截止日 | 策略可用日 |
|------|-------------|-----------|
| Q1（1–3月） | 5/15 | 5/16 起 |
| Q2（4–6月） | 8/14 | 8/15 起 |
| Q3（7–9月） | 11/14 | 11/15 起 |
| Q4（10–12月） | 翌年 3/31 | 翌年 4/1 起 |

金融控股·銀行·證券·期貨·保險 listed issuers file Q2 by **8/31** (usable 9/1; 公開發行公司財務報告及營運情形公告申報特殊適用範圍辦法 §3(3)); 保險業 monthly revenue is due the **15th** from 2026 revenue (§3(5)). Blave serves a filing from 08:00 the usable day. Attach statements / revenue with `lib.data.align_feed` (`'twstock_financials'`, `'twstock_ratios'`, `'twstock_financials_finance'`, `'twstock_monthly_revenue'`, `'twstock_monthly_revenue_insurance'`) instead of shifting dates by hand — `references/strategy-code.md` › *External data*.
