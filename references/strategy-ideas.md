# Finding Strategy Ideas on the Web

Applies when the user wants strategy ideas from the web: the app's 「找靈感」 message (「在TradingView、網頁找 3 個…可以回測的策略點子」, "Find 3 backtestable … strategy ideas on …"), older apps' 「上網找點子」 message ("Search the web for 3 backtestable … strategy ideas"), 「幫我找靈感」, "what strategies could I try". Desktop: the built-in browser (`browser.md`; switched off = no web). Cloud: the engine's own web fetch, if the turn has one. The list below is where to start, so most turns need no search at all.

Also applies when the user asks for one strategy and gives no rules, indicator or data series — by market or symbol only, by style, investor or paper: *Looking up a method before building*.

## Flow

1. Pick **3–6 sites** from *Sources* that fit the type (A / C) and market asked for — never the whole list (12 full reads use up the 120k read budget). TradingView Source code comes out of the same budget: three scripts at up to 30,000 characters each plus the list pages' `part="links"` have to fit in it, so size each script with `part="meta"` (*TradingView community scripts*) rather than a `full` read.
2. `browser_open_many` those list pages → `browser_read(part="links")` on each (cheap) → pick candidates.
3. Open only the single pages you will read, and read every page you open (`browser.md` › *Standard flow*).
4. A topic none of the listed sites covers (e.g. funding rate): skip the generic blogs and search once right away, then open the best results. Otherwise no search. One search per turn at most.

## Looking up a method before building

The user asked for a strategy by market or symbol only (「幫我找台積電期貨的策略」), by type or style (value, momentum, mean reversion), by an investor's method (Graham, Buffett, Lynch) or from a study or paper, and gave no concrete rules, indicator or data series. 「再做一支」 / "another one" after a strategy counts too: keep that market and symbol, and look up a method different from the previous one. What you remember of a method is one version of it with the numbers guessed; published versions state the universe, thresholds and rebalance dates. So look first, then build from one of them.

- **Not for:** the user already gave the rules; they only want an existing strategy backtested, its numbers or a parameter changed; they only want to see data; a named indicator or data series counts ("RSI on TSMC", "a strategy from funding rate"; plain prices or candles do not); the user picked one of the ideas you listed (you already read its source); the same rules moved to another symbol or interval; the user linked a page or pasted code → work from that one, search for nothing else; the user said not to go online; a turn whose rule has you ask first (a form) → only ask; the answer is then judged like any other message, unless this turn's rule says otherwise; rounds 2 and later of the automatic iteration. "Backtest Graham's stock picks" names a method, not an existing strategy, so it still looks first. Rules given but naming an indicator or term you do not recognise → still look up who publishes it first (`AGENTS.md` › Data Sources).
- **Where:** desktop: the built-in browser; cloud: WebSearch and WebFetch on every engine, DeepSeek included. Desktop browser switched off (no web by any route, `browser.md`) or a cloud turn with no web tool at all: write the strategy from the method as you know it; the reply says plainly that this one was not checked on the web, and gives no source list. When only a market or symbol was given and nothing was looked up, one clause after the benchmark sentence is enough: it was not checked on the web and the rules are your own choice. That clause replaces the "say it first" sentence of the no-web block and of `browser.md`, and you offer no way to turn the browser on.
- **Flow:**
  1. Search once first (desktop: `browser_search`), naming the method and the market (e.g. `Graham defensive investor criteria`, `Piotroski F-score rules`, or the method's local name for TW stocks) — investor and paper methods rarely sit on a list page. For stock selection, factors and value, add one or two pages from *Stock selection, factors, value* below. Only a market or symbol given: search the product in the user's language plus "策略 回測" / "trading strategy backtest" (e.g. 台積電期貨 策略 回測), and open one list page from Sources for that market. Nothing on that exact product: take rules written for its underlying or for the index future of the same market, and say so.
  2. Open 2–4 pages, the original over a summary (the paper, the investor's own criteria, a write-up that states every threshold), and read each one you open — on the desktop, the same 120k read budget and *Standard flow* as `browser.md`.
  3. Take **one** rule set: the one whose data passes the *Fit check* and that states the most numbers. A threshold the source leaves out, you set and say so. Never blend several pages into a rule set none of them used. None fits the data you have: take the closest version Blave data can test (another market, or a proxy you name), and the reply says which substitute rules you used and why; never swap markets silently.
  4. Build and run it as usual (`strategy-code.md`). No pick step: the user asked for a strategy, not a menu.
  5. Search unavailable: open one or two list pages from *Sources* for that market instead. Still nothing usable, or nothing after one search and 4 pages, or the browser is busy: stop looking and write the strategy yourself. The lookup never ends the turn without a strategy and never becomes a question from you to the user (the search engine's own robot check is handed over by `browser_search` as usual).
- **Reply:** the first sentence stays the benchmark comparison (`AGENTS.md` › *Reporting a backtest*); the next one names the pages you used (title and URL) and the rule set you took, plus any threshold you set yourself. E.g. "Rules from TEJ's Dreman contrarian article (Quantpedia's book-to-market page read too), backtested on Blave data: P/E and yield filters, then at least 3 of 5 quality points, rebalanced quarterly; the article gives no holding count, so I set 20." A return the source reports is quoted only as that source's backtest, with its market and period — never as Blave's result or what this strategy will make; the numbers that count are this run's. When the automatic iteration kept a version that differs from the source, say what was changed; the source is then the starting point, not the rule set.

## Sources

**Type A — single-symbol signals**

| Market | URL | Use |
|---|---|---|
| Crypto / any | `https://www.tradingview.com/scripts/?script_type=strategies` | Recent popular open-source strategies (*TradingView* below) |
| Crypto / any | `https://www.tradingview.com/scripts/editors-picks/?script_type=strategies` | Editors' picks |
| Crypto / any | `https://www.tradingview.com/scripts/<keyword>/?script_type=strategies` (e.g. `momentum`) | First choice when there is a topic |
| Crypto | `https://github.com/freqtrade/freqtrade-strategies` | Open-source crypto strategies, code readable |
| Crypto | `https://jesse.trade/strategies` | Community strategies with past performance |
| Any | `https://github.com/je-suis-tm/quant-trading` | Dozens of classic strategies in Python (A and C) |
| Any | `https://www.quantconnect.com/forum/discussions/1/` | Forum threads, often with code |
| Any | `https://www.mql5.com/en/articles` | EA articles with complete entry/exit rules (mostly FX; rules carry over) |
| Any | `https://blog.quantinsti.com/`, `https://robotwealth.com/blog/` | Tutorials with backtests |
| Crypto / any | `https://www.reddit.com/r/algotradingcrypto/top/?t=month`, `https://www.reddit.com/r/algotrading/top/?t=month` | Leads only, never the source |
| TW stocks / TAIFEX | `https://www.xq.com.tw/xstrader/` | XQ's blog: TW stock and index-futures strategy / screener scripts |

**Type C — multi-symbol weights / factors**

| Market | URL | Use |
|---|---|---|
| Any | `https://quantpedia.com/screener`, `https://quantpedia.com/blog/` | Academic strategy encyclopedia (the list is short, open single entries); blog has new analyses |
| Any | `https://quantocracy.com/` | Quant blog aggregator, fastest for new posts |
| Any | `https://paperswithbacktest.com/strategies` | Paper strategies sorted by Sharpe (the site says that sort flatters) |
| Any | `https://cssanalytics.wordpress.com/` | Allocation and risk-parity weighting |
| Any | `https://www.aqr.com/Insights/Research`, `https://www.robeco.com/en-int/insights` | Factor research (value, momentum, quality, low vol) to carry over to TW stocks or crypto |
| Any | `https://www.quantconnect.com/research/` | Research posts with code |
| Any | `https://arxiv.org/list/q-fin.PM/recent` (also `q-fin.ST`, `q-fin.TR`) | Papers; extract the rules yourself |
| Any | `https://www.nber.org/papers?page=1&perPage=50`, `https://www.cxoadvisory.com/`, `https://www.reddit.com/r/quant/top/?t=month` | Leads only (CXO is mostly paywalled: titles) |
| Crypto | `https://www.binance.com/en/research`, `https://www.galaxy.com/insights/research`, `https://www.21shares.com/en-us/insights`, `https://research.glassnode.com/` | Narrative-heavy, leads only; Glassnode ideas mostly need on-chain data Blave lacks (*Fit check*) |
| TW stocks | `https://finlab.finance/blog` | TW quant strategies with backtests |
| TW stocks | `https://statementdog.com/blog` | Fundamentals-based picks (revenue, margin, ROE) — matches Blave's financial data |
| TW stocks | `https://blog.fugle.tw/`, `https://www.stockfeel.com.tw/`, `https://www.cmoney.tw/notes/?cid=22814`, `https://uanalyze.com.tw/articles` | Stock / sector / chip analysis, leads only |
| TW stocks | `https://rich01.com/`, `https://www.cmoney.tw/learn/`, `https://www.pocket.tw/school/` | Beginner methods; coarse rules, add the numbers |

**Stock selection, factors, value — also an investor's or a paper's method** (FinLab and StatementDog above fit here too)

| Market | URL | Use |
|---|---|---|
| TW stocks | `https://www.tejwin.com/insight-category/tquant-lab/` | TEJ's TQuant Lab articles: named investors' methods and factor screens tested on TW stocks with the rules in full (e.g. the Dreman contrarian article: P/E, yield and market-cap filters, a five-point quality score, quarterly rebalance dates) |
| Any | `https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html` → a factor's *Details* page (e.g. `…/Data_Library/det_form_btm.html`) | How the academic factors (value, size, momentum, profitability, investment) are built: sort variable, breakpoints, formation month. US data; carry the rules over |
| Any | `https://quantpedia.com/strategies/<name>` (e.g. `value-book-to-market-factor`) | One strategy per page; the free *Simple trading strategy* block gives universe, sort and rebalance, often without percentile cutoffs |

## TradingView community scripts

- Use the `/scripts/` URLs above — **never the chart's Indicators dialog** (its community rows have no refs; you cannot click them).
- The list is already recent-popular and open-source. More: `https://www.tradingview.com/scripts/page-2/?script_type=strategies`, `page-3` … — never scroll the page. Past page 42 it sends you back to page 1. There is no all-time ranking on the web; do not look for one.
- **When a TradingView list has a script that fits, at least one delivered idea comes from it** (not only from sources that are cheaper to read).
- **Desktop (the `browser_*` tools are attached): every TradingView script you deliver has its Source code read before you write.** Descriptions leave out filters, exits and default parameters, so the user would pick on rules the script does not have. Choose from the list and the descriptions as before; open Source code only for the ones you will deliver: `browser_snapshot` → click `tab "Source code"` → `browser_read(part="meta")` for the size → `browser_read`. On a page you already know you will deliver, click before the first read.
- **Size varies from a few thousand to over 100k characters — check `total_chars` before reading the code.** After the click, `browser_read(part="meta")` returns `total_chars` for the whole page (description and code) at a cost of a few hundred characters; finding out with a `full` read costs up to 12,000, and that comes out of the budget even for a script you then skip. 30,000 or less: read it. Over 30,000: `browser_close` this page and take the next fitting TradingView script in the list, sized the same way — do not deliver it unread or swap in another site. Only when the list has no fitting script left may you keep one unread: write the idea from the description and say on that idea that only its description was read.
- **Use what you read.** Each idea's one-sentence logic and its caveats follow the code; where the description and the code disagree (a filter, an exit or a default parameter the description does not mention), that is a caveat. After the click the description may not be in the chunk you read; compare with whatever of it you did read, the list entry included, and do not spend reads just to find it. The reply still carries no code and nothing goes into `strategies/` until the user picks one (`strategy-code.md` › *Building from code the user points to*).
- Protected / invite-only: say the code is not readable and work from the description (`strategy-code.md`).
- Cloud and Telegram (no `browser_*` tools): the code loads only when the tab is clicked, so only descriptions can be read; the opening sentence says so, never that the code was read.
- Clicked the tab and still no code: `browser.md` › *Standard flow* (open it before you say it cannot be read), then say on that idea that only its description was read.

## Output

This reply exists so the user can pick one — the chat column is narrow and a reply longer than one phone screen goes unread. So it carries only what the pick needs:

- When this turn has the `idea_save` tool: before you write the reply, call it once for each idea you are about to deliver, then close your tabs. The reply is written after that, in one go. No such tool → skip this.
- One opening sentence for what every idea shares (whether Blave data is needed, that you read only the page or also the code). Never repeat it per idea.
- Per idea: its logic in one plain sentence; at most two caveats that would change the pick (tested only on another market, too few trades, parameters the source leaves out); the source URL on a line of its own — the script or article page itself, never a list page or a site name. An idea found on several sites cites the original one.
- Exact entry / exit / stop rules wait until the user picks one or asks for them.
- End with the idea you recommend and a one-clause reason. When this turn's rule gives answer buttons, they carry the ideas (each idea's short name, the recommended one as the default) and you do not ask for a number; otherwise say that replying with its number starts the backtest.

Reply in the user's language; the example below is the shape, not the wording.

<example>
All three use only public Binance klines, no Blave data; I read each TradingView script's code, not just its page.
1. First-4-hour fake breakout. Price breaks out of the UTC 0–4 range and closes back inside, so enter the other way. The author tested it only on gold; the code also exits after 12 bars, which the page does not mention.
https://www.tradingview.com/script/…
2. Bollinger squeeze breakout (ETH). Volatility contracts, then expands; follow the direction. The page shows only 11 trades, and two parameters are left for us to fill in.
https://jesse.trade/strategies/…
3. …
I'd test 1 first: its rules are the most complete and need no extra parameters. Reply with a number to start the backtest.
</example>

## After the user picks one

The user takes a new strategy you found and listed in this conversation: an answer button, its number, its name, 「下一個」 / "the next one". Build and backtest it; the automatic iteration runs as usual (one that picks Taiwan stocks stops at its first backtest and asks: `references/strategy-code.md` › *Taiwan stock picking: first version*).

- **No `lib.iterate pin`:** the rules are the source's, not the user's, so a better round may become current. Pin only when the user adds a condition of their own to the pick (another interval or symbol, long only, a number), links a page, pastes code, or states rules, an indicator or a data series. With 「幫我優化」 never.
- **An improvement you suggested for a strategy the user already has is not this case**, picked the same way (「第 2 個」): it is their strategy → `lib.iterate pin` as before, and none of the rules below apply. Except going on after a first Taiwan stock-picking version (「繼續改」): no pin.
- **The reply follows the version number `finish` prints.** Never call it the best version. First sentence: that version against its benchmark. Next sentence: which version holds the source's original rules, its Sharpe, and what was changed since. The version kept is the source's own → leave that second sentence out.
- **Call them the source's rules**, never "your rules" / 「你給的規則」. A number you added, or one from the user's preference file (e.g. a 30% volatility target) → say who set it.

## Fit check

Every rule's data must exist in `lib/data.py` (crypto: Binance USDT-M klines, funding, OI, Blave indicators, liquidations `fetch_liquidation`, Fear & Greed `fetch_fear_greed`, CME COT `fetch_cme_cot` — long/short ratio `fetch_long_short_ratio_coin` and CVD `fetch_cvd_coin` hold only 7 days, too short to backtest, while Binance spot vs perp CVD `fetch_cvd_spot_perp` goes back to 2021 and can be backtested; TW stocks: adjusted prices, institutional flows, PER, dividends, monthly revenue, financial ratios, shareholding, margin trading `fetch_twstock_margin` / market-wide `fetch_twmarket_margin`, attention / disposition stocks `fetch_twstock_alerts`; TAIFEX incl. put/call ratio `fetch_twfutures_pcr`; US stocks / ETFs `fetch_usstock_price`). Not there (on-chain) → pick another idea; never deliver one that cannot be backtested.

## Dead or hijacked site

A listed site that opens as something else — gambling, parked domain, 404, a robot check — is skipped with one sentence in the reply; do not read its content.
