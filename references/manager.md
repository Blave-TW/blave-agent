# Manager & Reconciler

## Files

- `manager/management_backtest.py` — portfolio walk-forward backtest
- `manager/manager.py` — portfolio optimizer
- `manager/reconciler.py` — position reconciler (polling loop)
- `manager/stop_strategy.py` / `manager/close_symbol.py` — stop one strategy / close one coin (see *Stopping one strategy / closing one coin*)
- **Several exchange accounts on one machine** (ids `binance`, `binance__a2`; a cloud machine or the desktop app): one reconciler per account (`manager/reconciler.py --account <id>`, started by `start_reconciler.sh` on a cloud machine, by the app's daemon on the desktop), each with its own book, files (`state/accounts/<id>/`, `manager/accounts/<id>/`) and pause (`state/accounts/<id>/HALT`); `state/HALT` still stops every account. `manager/flatten.py` without `--account` closes every account (one flatten per account) and pauses the whole machine; `--account <id>` closes that account only. `close_symbol.py --account <id>` uses that account's keys and book (no key names); `stop_strategy.py --flatten --account <id>` the same. A reconciler started without `--account` on such a machine refuses to start (exit 78). Each account's close result is `state/accounts/<id>/last_flatten.json`; the machine-wide one (`state/last_flatten.json`) lists each account's closed and left keys under `accounts`. `healthcheck.py` watches each added account's reconciler (`reconciler[<id>]`). 啟動下單 while the 自動下單 page shows one account starts that account only, also when the whole machine is stopped: each of the others is left with a pause of its own and waits for its own 啟動下單; it is refused while positions are being closed. An older app or page has one 啟動下單 for the whole machine: it lifts `state/HALT` and each account's automatic pause; an account the user paused stays paused until its own start on the 自動下單 page, and a Hyperliquid account whose API wallet is known not to sign (expired, not authorized, the main wallet's key, a key in plain text) stays paused until the user renews or changes it there — never clear one yourself. An added account is not paused (runtime 1.1.200+): once amounts are saved for it, it trades on its next round; the exceptions are 永豐 (a cloud machine or the desktop app) and 富邦 (the desktop app only) added beside other accounts: when its connecting finishes that account alone is paused (source `account_added`), and no order goes to that broker — a strategy with its own schedule included — until the user presses 啟動下單 for that account on the 自動下單 page (an older page's 啟動下單 for the whole machine starts it too). On the desktop app the same goes for a 富邦 or 永豐 whose connecting was still unfinished when another account was added beside it. The other accounts keep trading; changing its password or certificate later does not pause it. A second paper account written into `.env` by hand gets no reconciler (the original ones keep running; the platform is told) — add accounts from the 自動下單 page only. 永豐, 富邦 (desktop app only), 群益 and 統一 (the last two on Windows only) take one account each per machine, and their orders go out only from that account's own reconciler: another account's process — or a script of yours started for one — is refused (`order_denied_account_mismatch`). `state/accounts_runtime_missing` on disk means this machine is not running every account: `reason` `runtime` or `unset` is an older app or runtime (some or all accounts are not trading) — on the desktop app, ask the user to update the app; `venue` lists accounts this machine cannot run (a broker this OS cannot run, a second one-per-machine account written by hand) — tell the user, an update does not change it. Never start a reconciler yourself.
- `manager/portfolio_config.json` — gitignored; written by manager.py; also contains `"exchanges"` dict (see below)
  - **No `portfolio_config.json` at all (amounts never saved) = the reconciler is read-only:** it reads and reports positions and sends no order, closes included (`lib/portfolio.reconcile`). `manager/flatten.py` (the web 暫停並全部平倉 button, and the HALT flatten) is not scoped by it, but it closes only the bot's own book (see *self_ledger*) — never the user's manual positions (spot: min(book quantity, wallet); see the spot-fee caveat there). Setting amounts to 0 closes the bot's own positions — that saves a config.

**CRITICAL — `manager/` holds platform scripts and their own output.** All output (portfolio_config.json, pnl.png, stats.json) is written by the scripts themselves. Never create a `manager/manager/` or any other nested folder — it breaks path resolution in all three scripts. Never delete any file in `manager/` when removing strategies.

What may be added and edited in here is a closed list:

- **`manager/executors/<name>.py`** — a custom execution style, the only new file this directory takes (`references/lib.md` › *Custom executors*; the loader in `lib/execute.py` reads exactly that path).
- **`manager/reconciler.py` and `manager/flatten.py` — read-only for you** (the runtime refuses the edit; only a Blave update changes them). Supported venues are auto-wired; a venue Blave does not support yet needs Blave to ship code (`references/exchange-connect.md` rule 7).
- **`manager/manager.py` and `manager/management_backtest.py` — never.** A new weighting method, including a variant of the built-in optimiser, is a new `allocators/<name>/allocator.py` (`references/allocator-code.md` › *Never edit the built-in*).

## management_backtest.py

Simulates the manager's dynamic allocation day by day (strictly out-of-sample). Compares against random static portfolios as benchmark. Run BEFORE going live to validate combined portfolio performance.

```
python3 manager/management_backtest.py [--lookback 365] [--random-n 1000]
```

When the user asks to backtest the portfolio / combined strategies, use THIS script — not individual strategy backtests.

## manager.py

Reads all `strategies/*/stats.json` (daily_returns) and computes portfolio weights with the chosen method — by default `equal`, every strategy the same share. Writes weights + leverage to `manager/portfolio_config.json` — **only with `--apply`**.

```
python3 manager/manager.py --members a,b,c --allocator equal            # dry-run
python3 manager/manager.py --members a,b,c --allocator equal --apply    # write config
```

`--target-vol`: sets target annual volatility; computes `leverage = target_vol / ann_vol`, where `ann_vol` is realized over the **trailing 90 days only** (`VOL_WINDOW`) — volatility clusters, so a regime from years back must not dilute what leverage is safe today. Sharpe and the walk-forward still use the full history; the proposal reports the days actually used as `vol_window_days`. A weighted strategy whose backtest has no data inside that window looks risk-free, which understates `ann_vol` and overstates the leverage derived from it — the script prints a `WARNING:` naming the strategy and how many days are missing. **Re-run those backtests before sizing anything on that leverage.** **Omit it and the config's own `target_vol_pct` is used** — passing a value overwrites that setting on `--apply`. A user asking to change target volatility, leverage or position size is asking for 部位大小 on the page (*Position sizing on the page*), not this flag: live positions follow `amounts`, so `--target-vol … --apply` would change nothing they trade on. This target and the `leverage` it yields are a reference figure in the proposal. They are not what the user set on the page and they do not size live positions (`amounts` does).

**Name the method explicitly on `--apply`.** Omitting `--allocator` resolves to the method the live config was applied with (a config with no `allocator`, or a null one, means `slope` — it predates `equal`); only a portfolio that has never been applied falls to the default. That keeps a bare re-run from silently re-weighting live positions, but the command reads clearer when the method is spelled out.

`--allocator <name>`: the weighting method — a built-in (`equal`, the default when the flag is omitted, `slope`, or `sharpe` — maximum portfolio Sharpe, equal weight when nothing in the window has a positive mean) or `allocators/<name>/allocator.py`. `management_backtest.py` takes the same flag and writes its output to `allocators/<name>/` so each method keeps its own `stats.json` + `pnl.png`. Contract, validation rules, and the create → backtest → dry-run → apply workflow: **`references/allocator-code.md`**. The `--apply` confirmation rule below applies identically to allocator runs.

**Members with different history — the backtest clips, the proposal fills.** The members rarely start and stop together, and the two scripts handle that differently on purpose.

`management_backtest.py` clips its **whole run** — fitting window included — to the **overlap**, the days every member has data. Outside the overlap a "portfolio" is one or two live members plus dead capital in the legs that do not exist yet, so the curve there measures which member is oldest, not the weighting method: 32321's six members spanned 4576 days on the union but only 1306 together, and 78% of that headline was a single strategy, diluted. `stats.json` records `member_spans` (each member's first/last backtest day) and `overlap` (`start`/`end`/`eval_days`, now the same period as `start`/`end`), and the stdout says how many days were dropped and which member set each bound. Nothing is filled, so there is no `absent_fill_annual_pct` / `absent_days` in a backtest result. Two ways it refuses (both exit 3, reason on the last stderr line): the members share **no** day → `no overlapping days: …` (re-run the stale member or drop one; shrinking the window cannot help), or the overlap is not longer than `--lookback` → the usual `insufficient history: N days <= lookback L`, which the page turns into 「改跑 N 天」. The page's own pre-check still bounds by the **union**, deliberately: `blave-agent` updates are user-initiated, so a page that pre-blocked on the overlap would lock out every machine still running the old union backtest. It therefore under-blocks, and the machine's exit 3 supplies the truth.

`manager.py` cannot clip — a member that joined 60 days ago still has to be sized today — so it proposes from the last `lookback` days of the **union**, and a day a strategy had **no data at all** is charged `ABSENT_FILL_ANNUAL` (−2%/yr) *while the method fits*, counted as 0 everywhere the numbers are reported. Filling with 0 on both sides is what produced the old failure: the built-in methods maximise a ratio, an absent leg adds neither return nor variance, so its weight cancels out of the objective and the optimiser allocated to strategies with no history at random, redrawing every day. The charge is proportional to how much of the window is missing, so it decays as a young strategy accumulates days — and, being small, it barely dents a leg that has merely gone stale for a few weeks. The proposal records `absent_fill_annual_pct` and prints the missing days per member. Non-trading days are not absent: every strategy is resampled to calendar days with an explicit 0. Check: `python3 manager/check_absent_fill.py`. The one proposal field that clips instead is `port_returns` (below): a drawdown measured on one-leg-short days comes out too shallow.

`random_benchmark` carries one beats% per headline metric — `managed_beats_pct_total_return`, `managed_beats_pct_sharpe`, `managed_beats_pct_max_drawdown` — each the share of the random static-weight portfolios (same members, same days, unlevered) that did strictly worse on that metric; for max drawdown, worse means a deeper drawdown. Check: `python3 manager/check_beats_pct.py`. Every beats% is a **reference figure, not a verdict**: measured on real data, re-running it on a different sub-period moves it by tens of points, so never present it as a pass/fail bar.

Flags both scripts share (these are what the workspace's 投資組合 page drives; the agent can use them too):

- `--members a,b,c` — restrict to those strategies (directory names under `strategies/`). Unknown name → exit 2, nothing written.
- `--params-json '{"k": v}'` — override an allocator's `PARAMS` for this run (declared keys only). `slope` and `sharpe` declare `lookback` (they fit on that window); `equal` declares nothing — it has no window, and the walk-forward treats every day as out of sample for it. `--target-vol` is not a method knob at all: it only sets the `leverage` field of the proposal. The user sizes the portfolio on the page instead — see *Position sizing on the page*.
- `manager.py --json PATH` — also write the dry-run proposal as JSON (weights, sharpe, leverage, `history_days`…). `port_returns` is `{start, end, days, r}` — the unlevered daily return of the proposed weights, calendar-daily from `start`, clipped to the days every member with weight > 0 has data (unlike `sharpe`/`ann_vol_pct`; a zero-weight member never sets the span); `null` when that span is shorter than `VOL_WINDOW` (90 days) or the held members never overlap. The page sizes leverage by max drawdown from it. Check: `python3 manager/check_port_returns.py`. `management_backtest.py --progress PATH` — write `{day, total}` during the walk-forward. `stats.json` additionally carries `members`, `params`, `managed_cum`, `member_spans`, `overlap` (`start`/`end`/`eval_days`) and `random_benchmark.band` + `band_start` (per-day p5/p50/p95 cumulative %).
- Exit codes: 2 = bad input (reason is the last stderr line); `management_backtest.py` exits 3 when the members share no day at all, or share fewer days than `--lookback` needs.

The page writes `manager/proposal.json`, `manager/mgmt_job.json`, `manager/mgmt_progress.json` — never edit or delete them by hand.

**manager.py never touches `account_value`.** It only writes `weights` and `leverage`. Live positions are sized by `amounts` (`lib/portfolio.strategy_amounts`); `account_value * leverage * weight` is only the fallback for a config that has never saved `amounts`. Changing `account_value` is therefore a separate, explicit action that only matters for such a legacy config; once `amounts` exists, the user changes capital on the page (*Position sizing on the page*). There is intentionally no `--account` flag — updating weights must not be able to resize live positions.

**`--apply` flag — protects live trading.** Default is dry-run: weights are computed and printed but `portfolio_config.json` is untouched, so a research run can never silently change the weights the live reconciler is trading on. The optimiser is seeded (`np.random.seed(42)`), so the `--apply` re-run produces exactly the weights shown in the dry-run (same stats.json inputs).

Required workflow:
1. Run `python3 manager/manager.py` (no `--apply`) and show the user the proposed weights.
2. Ask for explicit confirmation that these weights should go live.
3. Only after the user confirms, re-run the SAME command with `--apply` appended.
4. Never pass `--apply` on the first run, and never assume confirmation from context.

## Position sizing on the page

Two separate choices, both the user's:

- **How to split** — 管理方法 (`equal`, `slope`, `sharpe` or a custom allocator). This sets the weights.
- **How big** — 部位大小, the button in the 權重分配 block on 策略組合 › 優化. The user enters 投入資金 and picks one of three:
  - 目標波動: target ÷ the proposal's `ann_vol_pct` (trailing 90 days). `ann_vol_pct` is 0 when every weighted strategy's returns in that window are flat (no position, or a stale backtest with no data there); the page then says 「這份結果算不出目標波動，換一個方法」 — re-run those backtests or pick another method. A portfolio of one strategy is not a problem in itself: that strategy's own volatility is used.
  - 最大回撤: leverage solved from `port_returns`; unavailable when the target would need a very high leverage or `port_returns` is null (under 90 days of overlap)
  - 固定槓桿: the multiple the user typed

Each row's amount = 投入資金 × implied leverage × weight (台指期 converts to lots). 確定 only changes the page; 套用金額 writes `amounts` to the machine. There is no default target. 30% is only the CLI default for `target_vol_pct`.

When the user asks about leverage or target volatility:

- Never say the target is fixed, not adjustable, or an account-level setting, and never say leverage cannot be set by hand.
- Never run `--target-vol … --apply` or hand-edit `target_vol_pct` / `leverage` to honor a sizing request; send the user to 部位大小 and 套用金額.
- The values typed into 部位大小 are not in the workspace; you cannot read them. Do not read `target_vol_pct` or `leverage` from `portfolio_config.json` or the proposal as what the user chose. What the user actually applied is `amounts`.
- To change it: 策略組合 › 優化 → 跑優化 → 部位大小 → 確定 → 套用金額. Applying amounts is the user's own action (`references/portfolio-steps.md`); walk them through it, do not write `amounts` yourself. The mobile app has no 部位大小; point the user to the web or desktop app.

## portfolio_config.json — Exchange Routing

`manager.py` writes `weights` and `leverage`. The `"exchanges"` dict is the venue binding — the user's own hands (AGENTS.md › Deployment redline): it is written when the user binds a venue and saves 下單設定 on the 自動下單 page, never by you, even when asked (one repair: a `BAD_ROUTE` refusal, below); to move a strategy to another exchange, walk the user through `references/portfolio-steps.md`. What it looks like, for reading only:

```json
{
  "account_value": 10000,
  "leverage": 1.2,
  "weights":   { "btc_ti_long": 0.5, "btc_ti_short": 0.5 },
  "exchanges": { "btc_ti_long": "okx", "btc_ti_short": "okx" }
}
```

- Exchange routing is **not** in the strategy file — strategy files have no `EXCHANGE` field.
- Strategies missing from `"exchanges"` are silently skipped by the reconciler.
- A label naming an exchange with no key pair in `.env` is stale (a rebind that could not clear it). 啟動下單 is refused `NEEDS_ROUTING`, and `lib/venue_wiring.route_gate` refuses every new entry on it — in `order_errors`, told to the user like any refused order — while closes still go out on the bound exchange; strategies on one symbol are one order, so one stale label among them holds the entries of all; a flip therefore closes and stays flat. A label naming another exchange that is bound here as well, or, where a Taiwan broker trades (President, Capital, SinoPac, Fubon), anything but that broker (`lib/venue_wiring.route_elsewhere`), is told at the first round, then every 24 h: no entry and no add for any strategy on the symbol; closes and shrinks go out on the exchange this machine trades on, where the position is (`order_errors` row `route_held: "entry"`). Closes and stops are held too (`route_held: "elsewhere"`) when every strategy on the symbol has such a label (where no Taiwan broker trades, a stale one does not count as one) and either a Taiwan broker trades here or the config says `"self_ledger": false`. `route_old_linked` on the row says what lifts it. `false`: the old exchange is gone, and the user saves 下單設定 once. `true`: both are connected here and a save keeps the route (`runtime/save_routing.plan`), so tell them saving again does not lift it, and change nothing yourself; the notice (「先別解除連接，請 agent 帶你處理」, "Don't disconnect yet") sends them to you for the way out, which is the one for two ids under `BAD_ROUTE` below, closing first. `route_old_held` lists what Blave's book holds on the old exchange: no exit, by signal or by stop of the program, goes there while this machine trades on the other; only 全部平倉 closes it, or the user in that exchange's app. Do not edit the label.
- Two exchanges connected in one process: it trades on the one most strategies name. As many on each: the one where Blave's book holds a position; both or neither, the first by name (with `"self_ledger": false`, the one it last filled on). When `manager/ledger_seed.json` or `manager/orders.jsonl` cannot be read at that moment, no order of any strategy goes out (row `route_held: "all"`, `route_held_why: "book_unreadable"`), and from the third round in a row the user is told: 「Blave 讀不到帳本，分不出部位在哪一家」, "Blave can't read its ledger". No route is broken; change nothing in the config, and do not delete or rewrite either file; a file that was only locked reads again and the next round goes on by itself. A `ledger_seed.json` that does not parse, or with `"self_ledger": false` a broken line after the last fill in `orders.jsonl`, stays so: the user does steps 2 and 3 of the list for two ids below (全部平倉 may close nothing without the book), and with one exchange left the reconciler takes a new baseline itself.
- `portfolio_config.json` itself does not read (not JSON, not an object, no permission), row `settings_unread` or `settings_unread_all`: the user cannot save over it, so they are told to ask you. For the first 2 minutes no round runs. Then a reconciler that had read it goes by what it last read: exits and reductions of Blave's own part only, no entry, no baseline, a contract change halfway stays as it is. One started since, one without a baseline and one with `"self_ledger": false` send nothing. Repair the file, do not replace it: keep every key and value that can still be read, and fix only the syntax or the permission (owner and mode of the files beside it). Values that are gone: `manager/amounts.ui.json` has the last saved `amounts` and `exchanges`; ask the user for the rest, never guess an amount. Do not restart the reconciler first, it would forget the last settings. A round runs as soon as the file reads.
- `BAD_ROUTE` (啟動下單 or a save refused; the page says to ask you to fix it): a value in `portfolio_config.json` › `"exchanges"` is not a string (a list, dict, number or boolean), and a save is refused too until it is gone. Read `manager/credentials.ui.json` › `ids` first; what you may do depends on it. `binance__a2` is a second account on `binance`, not another exchange.
  - **An id with `__a<N>` in the list, at most one without:** delete nothing, disconnect nothing. The user saves once in 策略組合: with several accounts a save writes every route again.
  - **Two or more ids without `__a<N>`:** change nothing — a save could move the strategy to the other exchange. Also when no entry in the file is broken. The page cannot pick which exchange to disconnect: 「設定」›「解除連接」 removes every one on the web, and on the desktop the one it shows, the first by name. The user, in this order:
    1. **全部平倉.** It closes what Blave opened on both exchanges and leaves the user's own positions. Stops Blave placed may still rest there, and one that closes the whole position would close theirs: they cancel those in the exchange's app. If they do not want to close, say first what is left: nothing here closes the position on the exchange that is disconnected, its stop stays, the page no longer shows it, and 解除連接 empties Blave's record of every exchange it removes, so after 啟動下單 a strategy still in its signal opens again on top.
    2. **「設定」›「解除連接」**, then read `ids` again. Only the exchange they use left: go on. Otherwise again until none is left, then they connect the one they use.
    3. **Save the amounts once in 策略組合, then 啟動下單** (trading was paused by step 2). 「等新訊號」 opens nothing until a strategy signals anew.
    On a cloud machine, a key of the exchange they use that they paste in the chat (`lib.venue.bind`, AGENTS.md › Exchange API Keys) does step 2 at once: the other exchange is disconnected, the record of the one they use is kept, trading pauses. Never ask for a key in the chat.
  - **No id, no such file, or it cannot be read:** change nothing, and never ask them to disconnect: it may be the only exchange they have. Ask the user to connect the exchange they trade on once more on the 自動下單 page (換金鑰 when it shows as connected; 改交易密碼 for 統一 and 群益), with the same account; that writes the list, then read it again. Say first: with one account, another exchange's keys still on the machine are removed, which pauses trading; a 模擬帳戶 may start over.
  - **One id, without `__a<N>`:** the one edit of `"exchanges"` you may make, and only when `manager/credentials.ui.json` › `ids` lists exactly one exchange: delete the entries whose value is not a string and not null. No `manager/amounts.ui.json`, or one that cannot be read or lacks the `amounts` / `exchanges` objects: only while trading is paused (`state/HALT` exists), because until the save neither entries nor exits of that symbol go out. Never write a venue id there, change or delete a string value, or touch `manager/amounts.ui.json` or `amounts`. Then tell the user which strategies they were, that the next save sends them to that one exchange (at once if trading is running), and to check the amounts in 策略組合 before saving; if trading is paused they press 啟動下單 themselves. No such entry in the file: change nothing; the user saves once.
- **A `BAD_ROUTE` value while trading runs, no `manager/amounts.ui.json`:** one exchange connected — as a stale label above. More than one, in the list or (no readable list) with keys in `.env` — that strategy's symbols are neither opened nor closed, and with `"self_ledger": false`, or when no other strategy's route names the exchange in use, no order of any strategy goes out. The user is told at once and every 24 h (「交易所設定壞了，分不出要送去哪一家」, "exchange setting … is broken"; the reconciler log says `BAD_ROUTE`): what to do is the list above. Send them to the exchange for the positions meanwhile.
- The same strategy is pointed at a different exchange by the user rebinding it on the page — never by editing this file.
- Valid values: any string the `place_order()` implementation in `reconciler.py` recognises (e.g. `"okx"`, `"taifex"`).

## reconciler.py

Polls every 5 seconds; only reconciles when a strategy's `state.json` mtime changes (plus `state/execution/kick`, touched when an async execution completes). `get_positions()` and `place_order()` route through `lib/venue_wiring.py` (the Taiwan brokers through their own blocks) — Blave's code, read-only for you. `lib/portfolio.py` contains `reconcile()` logic; applies `leverage` from portfolio_config.

**Execution styles:** on auto-wired official venues, `place_order()` routes through `lib.execute.dispatch_order`, which reads the portfolio-wide `portfolio_config["execution_default"]` (one 市價/TWAP/chase/custom setting for every order — see `references/lib.md` › *Execution styles*). TWAP/custom run in a background thread; while one is in flight for a symbol, further legs for that symbol return `False` (deferred) and the residual gap re-reconciles after completion. An entry in flight is stopped once nothing wants it any more, with or without an order for the symbol that round: its strategies went flat, were removed, set to 0 or moved to another account or exchange, or the symbol's total is 0 or the other way. What it filled is booked and the next round closes it. A strategy whose state cannot be read, or a symbol waiting for a signal, stops nothing (`lib.portfolio._entry_over`). An execution past its deadline is told to stop every round, order or not. Hand-wired venues (TW brokers) bypass this entirely.

**Wiring exchange order libraries (required, not optional):** `get_positions()` and `place_order()` must call into a `lib/order_*.py` helper — never remain as `raise NotImplementedError`. When writing a new order library, immediately update `reconciler.py` to import and call it in the same session.

**Auto-halt on exchange disconnect:** `reconciler.py` wraps `get_positions()` in `_get_positions_guarded()`, which classifies every failed read with the bound venue's `lib/account_<venue>.classify(exc)` (shared floor: `lib/venue_errors.py`) — body error code first, HTTP status as fallback, tables taken from each venue's official error-code docs (never from ccxt's maps, which disagree with the docs):
- **TRANSIENT** — venue busy / down / rate-limited, timeouts, connection errors, HTTP 408/429/502/503/504. The round is skipped (no orders at all). After 30 minutes of continuous failure the machine emits `exchange_unreachable` (with `kind`; the platform notifies the user as P1, paper as P2) and again every 2 hours while it lasts (`UNREACHABLE_REPEAT_S`), with the running minutes; when reads come back after that, `exchange_recovered` — only once that read has passed the account guard below (a guard that trips sends its HALT instead). It never halts: a 15-minute OKX `50001`/`50013` spell used to halt a live account until the user noticed, four days later.
- **CREDENTIAL** — key invalid / revoked / expired, IP or permission refused, HTTP 401. HALT at once; only the user can fix a key. The platform tells the user; the reconciler sends its own Telegram only for a HALT the platform may not see: tripped within a minute of a resume, or replacing its own earlier HALT with another reason.
- **UNKNOWN** — everything else, including clock-skew codes, paper errors and Capital worker errors other than a lost link (Capital `1000`/`1041`/`1108`/`1109` from SKCOM's manual, or a query whose reply never came, are TRANSIENT; `300`/`307` stop only Capital, as President's failed login does). The query timeout is the worker's own marker, not a broker code, and a fault a restart does not fix lands there too — so a Capital outage never halts. President's worker writes `error_class` into its snapshot (where the read failed, never the broker's text): a refused query or a lost link after a fresh login is TRANSIENT, as are a missing or stale snapshot. An UNKNOWN round fails (no orders at all) and the reads go on; it never halts — a gateway's 503 page that three strikes could not classify once halted a President account for four days. Each one is logged with venue, exception class and code; grow a venue's table only from a code seen there AND documented by the venue.

TRANSIENT and UNKNOWN failures share one outage clock (`state/reconciler_outage.json`): 30 minutes in, `exchange_unreachable`, and the status report's `reconciler.outage.long` turns true — the desktop app stops saying the bot is running. If the event cannot be written, the reconciler sends its own Telegram instead (same 30 minutes / 2 hours) and tries the event again next round. The first good read ends it and still goes through the account guard below before anything trades.

Any other error that stops a round (a broken settings file, a fault in Blave's own code) has no platform event: the reconciler sends its own Telegram the first time, at 6 hours, at 24 hours, then once a day while it lasts (`state/reconciler_round_error.json`, kept across a restart). An hour without such a round, or a 啟動下單, starts the count again.

A good read ends the outage. `CapitalCacheLagError` (capital's Read-Your-Writes guard, `_capital_check_snapshot_caught_up`) is TRANSIENT, retried on the next poll instead of the 5-minute heartbeat, and neither opens an outage nor re-arms the account guard below. A venue lib without `classify` gets only the agnostic floor (network errors and HTTP status). Never catch-and-return `{}` in `get_positions()` — the classifier can only judge exceptions it sees.

**Account guard** (what "halt on any failure" used to protect): an empty positions read after the key moved to another account makes `reconcile()` re-buy the whole target. So at three moments — reconciler start (the web's start-trading button restarts it), the first good read after any failed read, and any change of the venue credentials in `.env` (compared as an in-memory hash, never stored) — the read must pass before anything trades that round: (a) previous actual (`manager/last_reconcile.json`) non-empty AND current target non-empty AND this read empty → HALT, but only on the 3rd such read in a row, 60 s or more after the first (`empty_seen` in `state/venue_account.json`, kept across a restart; dropped by a non-empty read, a HALT, a reset, another venue, a key change, or 15 minutes without an empty read) — each earlier one skips the round (no orders, the snapshot untouched) and is read again 30 s later, and an entry already running as slices or a limit chase sends no further order (a resting one is cancelled; the next good round places what is missing) while a running close goes on; (b) every crypto venue: the exchange account id differs from the one the bot's book was built on → that venue's book is reset first, then HALT (paper: the reset only — a paper rebind is always the user's own act); an id that cannot be read after a key change, with the bot's book open there → HALT and hold (see *Which account a book belongs to* under self_ledger). A trip is stored as `pending` in `state/venue_account.json` and the reconciler places nothing — reduce legs included — while HALT stands; clearing HALT resumes, and never brings an old account's book back. The reconciler never clears a HALT; only the user resumes.

**An account that reads empty has two rules, by when it happens.** (1) At the three moments above, while a strategy still wants a position: three reads in a row, 60 s or more after the first, then everything stops (HALT, P1) and the user is asked whether this is the right account; nothing comes off the book. (2) In any other round: three reads over about 3 minutes, then what the book held is taken off it, the strategies behind it wait for a new signal, trading goes on and the user gets one row (`ledger_short`, P2; see self_ledger). They never run in the same round: a round skipped by (1) reaches neither the book nor an order, and nothing is taken off while (1) is still counting. If the user starts trading after (1) and the account is still empty, (2) then takes the positions off the book about 3 minutes later and says so: two notices, one event.

**「等新訊號」 (`resume_wait`, `state/signal_gate.json`):** a waiting strategy's key gets no catch-up order. A file that is there but cannot be read does not say who waits: the reconciler sends nothing for the account, and after 120 s of it closes only (a stop may be among them), entries still held until it reads (audit `signal_gate_unreadable`; once closes go, one row in `manager/order_errors.json`, kind `signal_gate_unread`); either start button writes it again. 全部平倉 and `close_symbol.py` do not read it. The gate lifts for good when the signal changes direction (0 included). Until then only reduces go out, never an add or a flip, judged on the book the round diffs against: a gated strategy that shrank since the start — its signal at least 10% under the value recorded at the start (`WAIT_REDUCE_MIN_SHRINK`; compared with the start, not the last round), or its amount lowered below the amount at the start (`state/signal_gate_amounts.json`) — reduces the key toward the target and the gate stays; more exposure than at the start (signal or amount) waits and holds the key. The reduce is kept per waiting strategy (`state/signal_gate_books.json`): each one may release its own shrink since its start (start amount × recorded signal → amount × signal now), less what was already released for it; the key's cap is the sum. What filled is booked to the strategies with room left (this round's own fills at once; a later fall of the book too, a growth never), so a shrink released once never goes out again, whatever the book or the other members do. When a strategy's start is re-recorded (its amount at a new reconciler process or under HALT, its signal at another 啟動，等新訊號), its part held stays: only its shrink after that is released, and a shrink it had not released by then counts as used (Wei 12-06); the other strategies keep theirs. A release that fills late (async, a late fill) is still booked to its strategy even if that strategy is back within 10% or reads NaN by then. If several waiting strategies have a release still out, each counts a late fill as its own — sells less, never twice. Any fall of the book that is not this round's own fill (a late or async fill, a hand cut) is booked once in total to this round's room, whether or not its order went out; each strategy that still has an earlier release out also books the fall less what it already took through this round's room, up to that earlier release. Known limit: the snapshot written in the round that released does not yet count that round's own fill, so the save dialog opened before the next round may show that reduce again; the next round does not send it. Known limits, both only ever selling less: in account-read mode a cut the user makes by hand is booked as released to the waiting strategies that still had room this round (once in total, shared among them), and each strategy with an earlier release still out books it again for itself; and a release that fills late can be booked to another waiting strategy whose room was held this round, which then sells less until the key stops waiting. Known limit (account-read mode only, `self_ledger: false`): the book there is quantity × mark price, so a price drop is booked as released and never given back — a strategy may then release less than its shrink. If the file is unreadable it is kept as `signal_gate_books.json.corrupt-<time>` (each one kept) and every key waiting then releases nothing more until it stops waiting; if it cannot be read for a moment (locked) that round releases nothing and the record stays; a malformed entry does that to its own key only. To recover such a key now, press 啟動並補齊部位 (it stops waiting and trades to the target); the next 啟動，等新訊號 starts it clean: another strategy's own reduce on a waiting key is NOT released, and another waiting strategy's surplus (an amount lowered while stopped) is not chased; a key whose gated strategies have not shrunk holds as is, whatever the others do. The start amounts start over in a new reconciler process (啟動下單 restarts it) and under HALT, so an amount changed while stopped is never chased. Anything else holding the key holds it as is (a NaN signal, an unrouted member, a Type C gate, a first-signal wait, a member whose state.json or amount cannot be read). Log: `signal-gated (waiting for a new signal)` names held keys, `its signal shrank — reduces` the reducing ones. The snapshot's target row carries `wait_reduce: true`; a waiting contributor carries `wait_position` and `wait_amount` (its start). On a machine with several exchange accounts the amounts save can start the wait too (`amounts {allocations, wait_account}`): only what that save raises on that account waits, in the account's own `state/accounts/<id>/signal_gate.json`; the other accounts trade the save at once.

**A rejected order is not re-sent every round** (`lib/portfolio._RejectBackoff`, `state/execution/reject_backoff.json`). Keyed by exchange + symbol + leg (entry / reduce) + reason (digits ignored). An entry leg the venue refused waits 5 min, 15 min, 1 h, then 6 h each time (`stock_agreement`, `region_blocked`: never over 1 h); while it waits its `manager/order_errors.json` row carries `next_retry_at` (epoch seconds) and the log says `held — rejected for the same reason`. A reason without an `[order_reject:<kind>]` token is sent 3 rounds in a row before the wait starts. Reduce / close legs, `key_permission` and `market_closed` never wait. An exception with a true `no_backoff` (Hyperliquid in an account mode Blave does not trade: the user changes it back there) waits 4 min each time, from the first, and never longer. The wait ends at once when the user saves order settings, presses 啟動下單 (any round under HALT), binds a new key (`.env` rewritten) or switches exchange, when the target turns around or the leg is no longer wanted, and when the leg goes through; a new reason starts at step one. The user is told only once a key has failed 3 times in a row — the first time when a close or stop-loss cannot go out for something that does not clear by itself (`lib/portfolio._told_at`, all four execution styles alike; the row's `wont_clear` says which: `key` the key may not trade, `symbol` the exchange itself says the symbol is halted or delisted — a list or price that came back without it, or a halt the venue calls temporary, is not that — `reduce` a reduce-only refusal (told the second time in a row; the third on CoinW while a closing order of the user's own holds the contracts, or its open orders cannot be read), `mode` an account mode the exchange or Blave does not take, `custom` a `custom` program's own error, `region` KuCoin takes no order from where it was sent; a reason nobody recognises is not one of them, nor is a close the account shows no position for, `unseen`) — once more 24 h after that (how long, how many times; both rows carry `since` and `count`, the second `reminder`), then not again until the reason changes or the leg goes through. An entry leg counts per reason; a reduce / close leg counts every failure whatever the reason and is told once per reason not told yet (one of those told the first time: once per kind, whatever its words). An entry refused for the region holds the entries of every symbol on that exchange, told the first time on one row (`entries_held`: `region`), and not again within the hour after an order of it filled (once a day at most while it comes and goes); closes and stops are still sent every round. The one market order TWAP sends for its remainder (slices under the venue minimum) is counted here too, an entry's by the next round; a TWAP whose slices all fail is one failure, with the venue's own answer (`no slices filled` when there is none). A close's row also says `closes`: `all` of the position or `part` of it. A row with `exec_style` (`chase` / `twap` / `custom`) is an execution that did not finish, not necessarily an order the venue refused; `exec_filled` says whether some of it filled (not there = not known). It is counted and its row written as it ends, not by the next round, and told as a refused order is (the rows before that carry `silent`): one recognised reason after another is a new one, a text nobody recognises is not. The next entry is not held back; a TWAP that crashed is told at once. What filled is in the book and the next round sends the rest, unless trading is paused; a `custom` one that keeps coming back is a fault in `manager/executors/`. One case is not told that way, whatever the style: a close called too small that filled nothing (see `still_booked`) is counted like any refused order, told at the third in a row, and its row has neither field. At most 5 notices go out per 5 minutes (the file keeps 5 rows; silent rows are dropped first) — the rest are told at their next failure. Rows written before the notice carry `silent`. The count survives a restart; a key with no failure for 24 h is forgotten and counts from zero. An entry in the file with a value that cannot be (a retry time beyond 6 h, a time in the future) is dropped and the leg sent. When a user asks why an order is not being retried, read `next_retry_at` and the reason; if they want it sent now, saving the order settings does that.

**Qty precision (most common cause of rejected orders):** before placing any order, the order library must know the symbol's qty step, min qty, and min notional — fetch them from the exchange and cache at startup:

| Exchange | Endpoint | Fields |
|---|---|---|
| Binance futures | `GET /fapi/v1/exchangeInfo` | `LOT_SIZE.stepSize`, `LOT_SIZE.minQty`, `MIN_NOTIONAL` |
| Binance spot | `GET /api/v3/exchangeInfo` | same filter names |
| OKX | `GET /api/v5/public/instruments?instType=SWAP` | `lotSz`, `minSz`, `ctVal` |
| Bybit | `GET /v5/market/instruments-info?category=linear` | `lotSizeFilter.qtyStep`, `lotSizeFilter.minOrderQty` |

Floor the qty to the step with `Decimal` — never float arithmetic:

```python
from decimal import Decimal, ROUND_DOWN
qty = Decimal(str(raw_qty)).quantize(Decimal(step_str), rounding=ROUND_DOWN)
params['quantity'] = format(qty, 'f')   # plain string — never 1e-05 notation
```

After flooring: if qty < min qty or `qty * price` < min notional → `return False` (skip, no phantom-trade notification). Never guess precision from memory — read it from the exchange API or the relevant `skills/blave-quant/references/` file.

**The order lib floors; the auto-wiring decides the lot count.** `lib/venue_wiring.py` sizes every leg to a whole lot BEFORE it reaches `format_qty`, so the floor above is a safety net, not the sizing rule: reduce legs CEIL and cap at the position (`_reduce_qty`), entry legs ROUND half-up (`_entry_qty`). Entries used to inherit the floor, which strands the sub-lot remainder forever whenever an allocation is only a few lots wide — measured 2026-09-08 on uid 32321, `$289` on BTC perps is 3.7 lots of ~`$78`, so a `$227` target floored to `$157` and left a `$70` gap that was over reconcile's `$10` `THRESHOLD` but under one lot: every round re-dispatched an order the venue could never accept, and the gap could not shrink because the next fillable size was a whole lot away. Rounding lands the position on the nearest grid point, so the leftover is at most half a lot — and the leftover is converged by the PER-SYMBOL **entry** gate, not by the flat `THRESHOLD` (half a BTC lot is ~`$39`, well over `10`: on its own the next round would ceil-sell a whole lot back and the one after would buy it again — real fills, real fees, every 300s). `manager/reconciler.py::_symbol_threshold` gates ENTRY legs at `max(THRESHOLD, venue minimum)`, so a leftover under one lot is never bought back; PARTIAL reduce legs (a shrink that leaves some of the position) at `max(THRESHOLD, half a lot)` — the entry gate alone only shut one direction (measured 2026-09-09 on uid 32321, 3 lots vs a `$227` target: a `$10` mark drift over target was ceil-sold as a whole `$79` lot by `_reduce_qty`, the flat gate let it through, and the `$69` gap was bought straight back — 442 real fills). Half a lot converges on its own (after a ceil-sell the gap is `ceil(x) - x`, i.e. < 1 lot < the 1.05-lot entry gate) and is the only safe scale: a reduce gate of ONE lot would make a position of exactly one lot impossible to close or flip (the P0 the flat rule was itself the fix for), so it must never be raised to a lot or given a stale-mark buffer on top. A leg that takes the WHOLE position off — target flat (`0`, or the strategy removed), or the close leg of a flip — is gated at the flat `THRESHOLD` instead (`lib/portfolio.py::_close_threshold`; the reconciler's `.close` lowers it to `THRESHOLD` − half a lot while a lot is under 2×`THRESHOLD`, because an entry rounds half-up to whole lots and so the bot itself can open a position under `THRESHOLD` — one Gate.io / OKX BTC contract, ~`$8.4`, from a `$10` gap — which a flat gate would never let it close; the close still sells only the book's quantity): under `self_ledger` the diff is the book's COST while half a lot is priced at the mark, so a one-lot position that more than doubled (N lots: mark/entry > 2N) was under the gate forever — the signal said flat and no order went out. A full close leaves no ceil remainder and nothing buys it back (no entry leg at target 0; a flip's entry leg keeps the 1.05-lot gate), so the churn above cannot restart; on an account-read book nothing changes, a swap position being whole lots; and dust under `THRESHOLD` is still never sent. The snapshot row's `usd` is the gate that was applied (flat for such a row); `entry_usd` / `reduce_usd` stay the symbol's two side gates. Every recorded row also carries `close_usd` (that flat gate): a reader colouring a LIVE diff uses `min(side gate, close_usd)` when a position is held and the target is flat or on the other side (`act != 0 and (tgt == 0 or tgt * act < 0)`), and the plain side gate otherwise — with `reduce_usd` alone it paints "won't trade" on a close that does go out. A partial reduce after a large move is still judged cost-against-mark — known, and deliberately left on the half-lot gate. Spot / lot-based rows / a failed lookup stay on the flat `THRESHOLD`. The snapshot's `gates` records the reduce side too, with `side: "reduce"` (entry rows carry no `side`), and every recorded row now carries BOTH sides as `entry_usd` / `reduce_usd` — a reader colours a LIVE diff, whose sign can have flipped since that round, so one side alone had it colouring a buy-back against the reduce gate. `usd` (the side that round used) and `diff` are unchanged for the hand-written callers. The trade-off is deliberate: a position can sit under half a lot OVER its target (`$289` allocated, up to ~`$313` held on BTC), the same round-half-up capital lots have always used.

```
bash manager/start_reconciler.sh
```

Run via `start_reconciler.sh` (Linux) / `start_reconciler_windows.ps1` (Windows) — never `reconciler.py` directly — the wrapper restarts it on a crash and sends a Telegram alert only when it keeps exiting (the third exit within an hour, then at most one an hour). Starting it sends nothing. Determine the OS first per `AGENTS.md`.

**Before starting the reconciler (or triggering a manual reconcile):** always show the user the pending order summary from `aggregate_portfolio()` + `compute_diff()` and ask for explicit confirmation. Only proceed if the user confirms.

---

## self_ledger — diffing against the bot's own book instead of the exchange

**Problem this solves:** on a single-account setup, `get_positions()` reads the
account's REAL position — which on the same account as the user's own manual
trading includes whatever they opened by hand. `reconcile()` then reads that
manual position as "already have it" and trades against it (scales it up or
sells it down toward target). `self_ledger` fixes this not by reading the
account differently, but by not reading it AT ALL for diffing — the bot tracks
what IT has bought/sold from its own order log (`manager/orders.jsonl`) and
diffs target against that running total instead. A position opened outside
this process never enters the ledger, so it can never be touched.

**Every machine runs on it** (Wei 2026-09-23: the reconciler never touches a
position it did not open). `lib.portfolio.own_positions_only(config)` is true
for every config except one that explicitly says `"self_ledger": false` — an
account-read opt-out nothing in Blave writes; never set it yourself. Ownership
is decided by the book (what the bot actually filled), never by the symbol: a
manual long on a symbol a strategy trades — at amount 0 or more — is not the
bot's. Spot too: the wallet is one pool, and the bot sells only its book's
quantity of it (a spot book row without a quantity is never sold). A removed
strategy's position that IS in the book still closes. The
runtime also writes a fresh-start `manager/ledger_seed.json` when it creates a
machine's first `portfolio_config.json` and the machine has never filled on a
real venue (paper fills don't count).

**Which account a book belongs to.** Each venue's book records the exchange
account it was built on — the exchange's own id (`lib/account_<venue>.
get_account_id`: Binance spot `/api/v3/account` `uid`, OKX `/api/v5/account/
config` `uid`, Bybit `/v5/user/query-api` `userID`, BingX `/openApi/account/
v1/uid`, Gate.io `/api/v4/account/detail` `user_id`, paper the ledger's
`created_ts`), never the key — in the seed's `venue_account`. Every bind
reads it with the keys just written and records it (runtime
`_bind_book_accounts`; paper exempt); an id that cannot be read never refuses
the bind — the key's fingerprint is recorded instead, and a verified id is
never replaced by a fingerprint-only record.
`lib.portfolio.book_account_check` compares it at bind, at the reconciler's
start, on every credentials change, and in close-all before it sells anything:
- same id → the book is kept. A rotated key on the same account keeps it.
- unbind → when the page sends `clear_book: true` (it told the user), that
  venue's book is emptied the moment its keys leave `.env` (`credentials_remove`,
  close-then-unbind; runtime → `lib.portfolio.reset_venue_book`); without the
  flag (an older page) the book is kept. Binding another venue over it never
  empties it, flag or not: seed `venue_reset`, its
  `venue_account` and migration `pending` dropped, its parked unconfirmed
  orders released, 統一/群益/永豐/富邦 `*_pending_sent.json` with its `.unsaved`, `.filled` and `.unparked` files deleted, and the last
  snapshot (`manager/last_reconcile.json`) removed. Whatever stays on the
  account is the user's — bound back, even to the same account, those
  positions are manual and a strategy may open its own on top. Other venues'
  rows and fills, `seeded_at` and `own_only_basis` are untouched; never
  delete or rewrite `manager/ledger_seed.json` to do this by hand. Every
  read-modify-write of the seed holds `state/ledger_seed.lock`
  (`lib.portfolio._seed_lock`). Cleanup the reset could not finish (a locked
  file, an unreadable park file) is owed in `state/venue_reset_todo.json` and
  retried whenever that venue's book is read. A parked order or a late fill
  sent before the venue's `venue_reset` is never booked, whether or not its
  record was deleted.
- another id → that venue's book restarts empty at once (seed `venue_reset`),
  before anything reads it — binding over the old account, or unbind → another
  venue → back with another account, alike. On a real venue the machine also
  HALTs (source `reconciler`) with the reason that Blave no longer manages its
  positions on the previous account (`lib.portfolio.account_changed_reason`).
  That HALT is the notice: the platform's `halt` P1 event carries the reason
  to the page, email and Telegram, so no machine Telegram is sent beside it.
  Found at bind, the runtime HALTs at once (reported right after the command)
  and leaves `bind_reset` for the reconciler, which turns it into its own
  pending trip; if the user already pressed 啟動下單 the bind's HALT was the
  notice and nothing more is sent. Nothing is sent to the new account until
  啟動下單; that HALT-clear resumes from the empty book, it confirms nothing
  about the old one.
- the two cannot be matched (the new key's id unreadable, or the book was
  recorded under a key whose id was unreadable) → decided without asking only
  when nothing rides on it: the same key as the last read (one key opens one
  account), or no open row in that venue's book. Otherwise nothing trades on
  that venue — the reconciler HALTs once and holds every round (a
  network-class error holds silently for at most 10 minutes / 3 rounds, then
  asks like an unreadable id); close-all closes nothing there and says why;
  the report's `account_guard.book_hold` {venue, reason, since} asks the user,
  and runtime `book_account_confirm {venue, same}` answers: same → the book is
  kept under the new key; different → it restarts empty (what the bot held
  there is the user's). An answer acts only while that question is being
  asked — a stale or replayed one returns `nothing_to_confirm` and writes
  nothing. Once the exchange reads the id it decides, whatever the answer: the
  same account → `book_hold` goes at the next round, close-all or answer, also
  with no reconciler running; another one → the reset and the HALT above.
  Neither answer trades; both are idempotent and audited; every answer kicks the reconciler
  so a stale question clears within a poll; the HALT stays for 啟動下單, and a
  start pressed while the question is open changes nothing (`held:`).
- while a venue is held (`book_hold`, or an account-changed trip awaiting
  啟動下單) NO Blave order reaches it — entries, closes and protective orders
  are refused at every order lib's gate (`lib.guard.check_account_hold`; paper
  is never held), and a running TWAP / chase stops before its next child
  order, its fills booked.
  That is what the report's `halt.holds_all: true` means. Orders already
  resting on the exchange (SL/TP) are the exchange's.
- `state/venue_account.json` (an added account's: `state/accounts/<id>/venue_account.json`)
  that cannot be read holds the same way — every order to that venue refused, 群益 and
  統一 included — and nothing rewrites it on its own (`lib.halt_release` refuses too).
  Never edit, replace or delete it yourself, and never send the user a command for it:
  tell them orders on that exchange are held because a Blave state file is damaged and
  to send it as an issue report (desktop app: 送出問題), so Blave support restores it.
- capital (群益) reads no id: not checked.

**One-way accounts: netted entries.** On a one-way (net) account an entry
opposite a position already there nets into it. The entry records how much
netted (`netted_qty` on the leg → the book row's `netted`; `owed` = the part an exit still gives back: 0 once an entry
netted less than all of itself or a reduce-only close filled — the account was on the bot's side, so what shows on the
other side later the user opened). Exiting such a
share is a PLAIN order of at most `owed` — which restores the
user's position — and only when the account shows none of the bot's side and
some of the other, the venue's mode reads one-way (`venue_wiring.
_net_position_mode`; unreadable → never), and two reads in a row agree
(`venue_wiring._netted_exit`; a read that shows the bot's side in between starts over).
When the account shows NEITHER side, that may be the read: `lib/portfolio.follow_account` takes the row off only by the reads an empty
account takes (three over about 3 minutes, also while other symbols read fine; a read that FAILS in between starts them over) — one is enough where the exchange reported that the bot's own close filled
all the account had shown (`note_closed_out`: not a fill of unknown size, a part, or an answer that never came); the exit goes out reduce-only every minute meanwhile, and what
comes off after an exit that did not fill says to check (`ledger_short` with `check`). That is looked at only once the last round's diff
wanted the whole row closed: with the strategy still in, an account at 0 is what an equal offset looks like. A book row with no recorded netted amount (the
user closed the bot's position by hand and opened their own opposite one) takes
the reduce-only path and, confirmed, the write-off — never an order that grows
the user's position. On Hyperliquid (the venues with the `netted_writeoff` trait) a share worth less than the $10 it takes in one order cannot be given back: when it is the whole
row, the venue refused it for that alone and the price read, it comes off the book (`lib/portfolio.write_off_netted`), nothing is traded, and the
user is told once that their own position stays that much smaller (row kind `netted_writeoff`: `side` = the user's, `qty`, `min`); anything not
read → the row stays. A row whose close is under the reconcile threshold — by what it COST — is judged by what it is worth now, only once the
strategy's target is flat: from the venue's minimum up (`min_notional`, or `min_qty` at the price now) what is owed is given back by the usual plain
order (`venue_wiring.netted_worth_giving`), under it as above without sending one. Where the account shows neither side it comes off the book on
every venue, by the three reads, said once. So is a small row whose entry went past the user's position, once only the user's side
shows: nothing is sent, it comes off the book, and the row is `ledger_short` (`venue_wiring.settle_netted_small`) — on every one-way venue when it is worth the venue's
minimum order now, on Hyperliquid when it is worth less too; the price not read → the row stays. Any other share under the minimum stays on every other venue, as before. Close-all does the same.
What an exit does not give back stays that way: when the bot's share was as large as the user's opposite position or larger, the account
shows the bot's side or nothing, the exit closes only what is there, and no order re-opens the user's part. When the rest leaves the book
the user is told once (`lib/portfolio.tells_netted_left`, every one-way venue; close-all and `manager/close_symbol.py` too), with the same
row kind and no `min`. Where the account shows the user's side, that much of theirs is there: only the rest is told that way, and
what the bot lost beside it as `ledger_short` (all of it when that side does not read). Do not add an order that restores it (Wei 12-24). Close-all (it holds the HALT close pass) restores a netted share the same way under HALT:
`lib.guard.netted_restore` opens a pass for that one order — this thread only,
the named symbol and direction, at most the recorded quantity; each order lib's
`place_market_order` arms it with its own order and the HALT gate spends it
(the restart stop still blocks it). TWAP / custom / chase (limit) entries
record it too; a chase reads the netted room once, before its first fill.
An entry does not go out while that read fails, or shows nothing on a side where the round's own read showed the
user's (`venue_wiring._netted_room` → None, audit `entry_waits_other_side_unread`): what it offset would be on no record and
be given back to nobody. The next round tries again, about a minute later; a TWAP stops where it is, with no market order for the rest.
The same while the user's side is there and the position mode does not read (an order lib with no mode to read: nothing is recorded, as
before), and while the WHOLE account reads empty after a read that showed the user's side: that takes the three reads over about 3 minutes
an empty account takes, a failed one starting them over (`lib/portfolio._users_before`, `users` in state/book_check.json, kept over a
restart). Exits and stops never wait for this, and an account that never showed the user on that side is not affected.

**Partial closes.** A close the venue only partly fills (OKX returns
canceled-with-fill) is not a close: close-all and `close_symbol.py` compare
`executed_qty` with the size asked, keep the unfilled rest in the book, and
report 「未平完」.

**The book is per venue.** Every book row and every fill belongs to one venue
(`orders.jsonl` `exchange`; seed rows keyed `<venue>|<symbol>`); the reconciler
reads and writes the book of the venue it trades on
(`lib.portfolio.book_venue()`), and close-all closes each bound venue's own
share on that venue only. A position on another venue — or on this venue before
a strategy was rerouted here — is never this venue's book: rerouting paper →
Binance starts Binance's book at zero, it does not sell the user's Binance
coins. Seed rows without a venue (an old `--absorb`) are claimed the first time
the new lib reads them: with one venue bound, for it; with several, for the
venue every logged fill of that symbol names — the current route is not
evidence. No fill, or fills on two venues: the row is parked as `?|SYMBOL`, no
venue's book reads it (that position is left alone everywhere), and one order
error says so — reseed to hand it back.

**No baseline yet** (a machine from before the rule, or a lost seed): the
reconciler writes one itself (`lib.portfolio._auto_baseline`, Wei 2026-09-23).
Per symbol, the bot owns `min(|account|, |target|)` when the two are on the
SAME side; the rest is the user's. The bot owns nothing of a symbol no funded
strategy trades (a removed strategy's leftover included), of a flat target,
or of an account on the other side of its target (a short under a long target
is the user's; the bot buys its target from zero — on a one-way account the
exchange nets that buy against the user's short). How much of the quantity:
up to 1.5× the target's notional (`_ADOPT_WHOLE_RATIO`) the WHOLE account
quantity is the bot's (a profitable bot position is worth more than its
target); above that, the target's proportion of it (spot: of the wallet's
coins), FLOORED in base units to the venue step (`venue_wiring._lot_base`;
`format_qty` is only the minimum gate — OKX and Gate.io return contracts), and
the rest is the user's. The adopted cost is never above the target, so nothing
in this rule ever sells.
It waits (read-only round, `needs_baseline: {"reason": …}` in the snapshot)
until its inputs can be trusted: `unconfigured` (no amounts saved yet),
`state_unreadable` (a funded strategy's `state.json` is half-written),
`confirming` (two rounds in a row must see the same positions — an empty or
short read would make the bot's own positions the user's for good), `error` (a
quantity read threw), `inflight` (a TWAP / chase is running). A strategy whose
state has no `symbol` (a Type C portfolio) is skipped, as aggregation skips it.
A strategy whose `state.json` won't parse but whose coin is known
(`stats.json` `symbol`, or `SYMBOL` in `strategy.py`) holds only that coin: the
baseline is written for everything else, the coin sits in the seed's `pending`
(kept out of both sides of the diff; snapshot `baseline_pending`) and is decided
by the same rule once the state reads again — the bot's own position is adopted,
never bought twice. A non-transient wait (`state_unreadable` for a strategy
whose coin is unknown, `error`, `qty_mismatch`) that lasts 3 rounds and 10
minutes stops waiting: what can be read is decided as above, what
can't is left to the user — one audit line (`fallback`, `left_to_user`) and one
order error say which. The baseline is
marked `own_only_basis: 1`; a `seeded_at` without that mark (a newer runtime's
unbind reset beside an older lib, an old hand-run seed) is not a baseline and
the machine migrates. What was adopted is one `ledger_baseline` line in
`state/audit.jsonl` — show it when the user asks what the bot considers its
own. If the user says the split is wrong, reseed by hand (below).

**One seed file, every account's baseline.** `manager/ledger_seed.json` is shared by the
machine's exchange accounts; writing one account's baseline replaces that account's rows only.
`account_seeded_at` `{account: ts}` is where such an account's book starts; an account not in it
starts at `seeded_at`. A machine with one account has `seeded_at` only. If the file is lost or does
not parse, the first account to run sets it aside as `ledger_seed.json.corrupt`, writes its own
baseline and lists the other accounts that ever filled in `awaiting_baseline`: each takes its own (it
adopts what it holds, never buys it again) and leaves the list; until then its book is not read at
all and close-all says so. A venue bound beside that no reconciler runs for stays on it until
`manager/seed_ledger.py --account <id>`. An account that never filled has nothing of the bot's: it starts at zero. A file that is only locked is never replaced: the
round sends nothing and reads it again; after 10 minutes one order error says so (check the file's
owner and permissions — never delete the file).

**A member without its first signal.** A funded, routed strategy in `amounts` with no
`state.json` yet (it just joined — the runtime moved its old one to `state.json.prejoin` — or
it has never computed) leaves what it replaces on the book until it writes one: swapping a
strategy for a new version on the same coin no longer closes the position one round and buys
it back the next. Each key it will trade is anchored on its first trusted round (even one
another gate holds) from the previous round's snapshot: what is held is the shares there of the
members that no longer contribute (taken out of `amounts`, set to 0, or waiting for their own
first signal again), each bounded by what the book holds now beyond the others' share — a
target that never reached the book (entry denied under HALT, a rejected order, a hand close) is
not kept, and a signal-gated leaver keeps what the book has left. In account-read mode
(`self_ledger` off) the book also moves by hand and with the mark, so each round what is held
shrinks (never grows) to what the book has beyond the others' share as of the previous round — a
neighbour's stop after a hand close or a mark drop sells what it would without the wait. Inside
the window the key's target is the others' target now + what is held, clamped into [book now, the
others' target now] and into [book now, the same round's target without the wait]: no round sends
more than that round would without it, and never the other way. So a neighbour's reduction — a stop included, even one between the save and
the first round — trades at once; a neighbour's add (a new entry, a bigger amount, a mark-driven
top-up) is netted against what is held and goes out when the window closes. A member still
funded that drops the key (a Type C weights dict without it) is its own exit, not a departure. A
member that has had a share of the key is never a newcomer: if it is waiting again, its next
signal trades as soon as it has one. Two or more newcomers on one key swap together: one that has
computed stays out of the target until the last of them has (or timed out), as far as that bound
allows. A newcomer routed to another exchange than the book's / the leavers' holds nothing — the
old position is on an account its exits never reach, so it closes as without the wait. A baseline
wait or a pending baseline holds the key as is on both sides and nothing is anchored — the same as
without the wait. So if the key is pending in the save round, the wait does nothing for that
save: the first round it no longer is anchors on the save round's snapshot, which no longer lists
the leavers, and their part closes that round, as it would without the wait; another gate (signal
gate, unrouted member) holds it as is on both sides while it lasts, anchored all the same. Its keys: `SYMBOL` (or `stats.json` `symbol`), else a literal `UNIVERSE = [...]`
(comments ignored), else its `backtest_state.json` assets; none known = nothing frozen
(`first_signal_wait_no_keys` audit line). The wait is at most one bar of its `INTERVAL` and
never longer than `lib.portfolio.FIRST_SIGNAL_WAIT_MAX_S` (2 h), counted from the first round
that saw it without a state (`state/first_signal_wait.json`; a re-save does not restart it, a
start that is not a time at or before now counts from now). Past that it reconciles as before —
no state, no contribution — so an exit is never parked behind a strategy that never computes
(`first_signal_wait_expired`); a fault in this wait reconciles the round without it
(`first_signal_wait_error`). The snapshot row carries `awaiting: {strategy: until_epoch}`,
`frozen` (what is held, written even while another gate holds the key), and `cohort`
(newcomers already computed, still held back); the audit lines `first_signal_wait` / `…_expired` answer "why didn't it move".
Under HALT nothing is sent, inside or past the window — only a close the user asks for
(全部平倉 / 平倉) goes out; once HALT is cleared, a key past its window reconciles as above.

**A stale target's share can only shrink.** A funded Type A/C member is stale when its scheduled
run keeps failing: `state/bar_wait/<name>.json` `last_attempt_failed_at` is newer than its
`state.json` and at most `TARGET_STALE_RECENT_S` (45 min) old, and that `state.json` is older than
`TARGET_STALE_BARS` bars of its `INTERVAL` (at least `TARGET_STALE_FLOOR_S`, plus
`TARGET_STALE_WEEKEND_S` for daily and longer bars unless every fetcher it names is a crypto
kline). It is also stale when its last `state.json` came from a prime on data already behind
(`computed_behind` in that file — the expected bar not in, e.g. Blave's 台指期 minutes landing at
17:00 with the night session open; for 台指期 also a bar across the session break whose data stops
over 30 session minutes before its close, e.g. a 4h bar labelled 12:00 at 17:05 with data to 13:45): that target is dated by its newest bar's close and, while the
expected bar is still missing, counts as just failed; an intraday 台指期 strategy is then stale
past `TARGET_STALE_FLOOR_S` of session time whatever its `INTERVAL`. One error at the start of a closed market or a late bar stops counting after the recency
window; the one case left by design is a single error while the next bar is still missing on a
target already past the age limit (after a long holiday), held for at most that window. Type B is
not judged by age (an unreadable state.json is, whatever the type — next paragraph). In the round a key's member goes stale, its share is fixed at what the book holds
beyond the other members' targets of the PREVIOUS round (`state/stale_share.json`, kept across
restarts); after that the share only shrinks — toward the member's own target, and toward the
whole key's book when that is smaller (a hand close, a partial fill, a mark drop) — and never
grows back or opens the other side. When the stale set on a key changes (a second member goes
stale, one recovers), the share is fixed again but never above the old share plus the joiners'
previous-round targets minus the leavers', so a leftover on the book (a failed exit) is not
handed to it. With no previous snapshot (the first round after install, an unreadable
`manager/last_reconcile.json`) this round's other targets stand in, so a member changing its
target in that same round moves the share by that change (never past the stale member's own
target). An unreadable `state/stale_share.json` keeps the shares this
reconciler last knew (none after a restart: fixed again as above). In account-read mode
(`self_ledger: false`) a mark drop shrinks the share with the book and it is not bought back —
accepted: the direction is less exposure. The other members on the key trade their targets as
computed, so nobody is locked into a position. The record is cleared once no member on the key is stale. A
contract rollover in progress is left as computed (holding the share on the new contract would
close it). The snapshot row carries `stale_target: [strategy]` and `stale_held` (the share kept);
audit lines `target_stale` / `target_fresh` / `stale_share_held` (when the share is fixed or
shrinks); a `target_stale` event (P2) goes to the platform once when a member goes stale. It lifts by itself on the first successful run on the expected bar (a prime on old data does not
lift it). Fix the failing run (its `strategy_failed` alert carries the error), or — for a prime on
old data — wait for the bars to come in (`bar_stale` / `data_gap_exposed` say they are late) — never
hand-write a `state.json` to make it trade.

**A member whose `state.json` or amount cannot be read is held the same way** (`lib/portfolio._unreadable_members`). Unreadable: the file cannot be read after the retry, does not parse, is empty, is not an object, or has a field of the wrong type (`symbol` not text, `position` or a Type C weight not a number; a NaN `position` stays a NaN signal, a missing `symbol` stays skipped). Or its amount (in an account's process, its `allocations` cell) is not a number ≥ 0 — it is never read as 0; but with such an amount and a readable flat signal (position 0, every weight 0) the target is 0 whatever the amount, so it closes. Such a funded, routed member keeps the share it had, whatever its type and whatever the file's age: on every key it contributed to in the previous snapshot it contributes that same value, marked stale, so its share only shrinks and the other members on the key trade. A key only its SYMBOL / UNIVERSE / backtest preview or its open contract rollover names holds what the book has there beyond the others' targets this round (same side, at most the book). Its contract rollover never finishes while it is unreadable: the old contract is not closed, the new one not entered. With a previous snapshot that gives it no share and no other key, it is skipped (logged). Before the baseline is written, the baseline's own wait decides its coins (see the migration above), no HALT. With no previous snapshot (a new install, an unreadable `manager/last_reconcile.json`) and no key to go by, where it holds cannot be told: on a book that has its baseline (or in account-read mode) the reconciler HALTs (the account's own HALT on a machine with several accounts) with a reason naming the strategy — never over a HALT already on — and the snapshot carries `unreadable_unplaced`, so the rounds after HALT again until the file is fixed. Unfunded (amount 0, or not a member of this account): skipped with one log line, nothing held, nothing told; at amount 0 its position closes as ever. Unrouted: the unrouted hold, as before. The snapshot row carries `stale_target`, `stale_held` and `state_unreadable: [strategy]` or `amount_unreadable: [strategy]`; its contributor row `unreadable: "state"` / `"amount"`. The `target_stale` event (P2) goes out once it has stayed unreadable `STATE_UNREADABLE_NOTIFY_ROUNDS` (3) rounds in a row and at least a minute since it first read unreadable (`STATE_UNREADABLE_NOTIFY_S`) — a file locked for a moment is not news; audit `target_stale` carries `cause: state_unreadable` / `amount_unreadable`, and `target_fresh` `why: readable` follows when it reads again. It lifts in the first round the file reads again, and that round follows the signal it reads. The live tick mends a file that does not parse, is empty or is not an object: `lib.execute.load_state` reads it as none, so the tick computes this bar's signal and writes it back. A field of the wrong type is mended the same way. Should the tick still not mend it, the agent fixes or deletes that `state.json` — the member then waits for its first signal like a new one (at most `FIRST_SIGNAL_WAIT_MAX_S`, 2 h) and is reconciled without it after that. Never hand-write one.

**A spot row without a quantity** (a seed from before quantities, a fill with
no `executed_qty`) is written off the first time the reconciler builds the
book: one order error saying so, one `ledger_writeoff` audit line, the coins
stay in the wallet as the user's, and the strategy trades from zero — it never
blocks the next entry and is never sold.

**Reseeding the baseline by hand (the user says the adopted split is wrong)
— read every step; the wrong seed mode trades the user's own money:**
1. **Close the BOT's own part first** (let the reconciler close it with the
   strategies' amounts at 0, or confirm the bot is already flat). The user's
   own manual positions stay — that is the point. Why required: the
   fresh-start seed below treats everything on the account as the USER's; a
   live bot position at seed time becomes the user's, and the bot then
   re-buys its full target ON TOP of it — doubled exposure.
2. `python3 manager/seed_ledger.py` — ONE TIME, default (fresh-start) mode.
   On a machine with several exchange accounts add `--account <id>` (the ids in
   `manager/accounts.json`; without it the script refuses): only that account's
   book is replaced, the others keep theirs. A seed file that cannot be read is
   never written over — the script refuses; the reconciler replaces a broken one
   within two rounds, run it again then.
   The bot's book starts at ZERO and everything currently on the account is
   the user's. This is the correct mode for the feature's target user (holds
   manual positions, wants the bot to leave them alone).
   `--absorb` (adopt the account's current positions as bot-owned) is ONLY
   for migrating a bot-only account with no manual positions mixed in — on a
   mixed account it adopts the user's manual positions into the bot's book
   and the bot will later trade them away. **When unsure, never --absorb.**
3. No flag to set and no reconciler restart needed — the next round reads
   the baseline.

**The book is QUANTITY and COST, never one number** (`lib/portfolio.py` —
`ledger_book()`). Per symbol the bot keeps `cost` (signed USD: what its fills
were worth when they happened) and `qty` (signed base units it bought):
- *Whether to trade* compares the target with `cost`. The mark is not in that
  comparison, so a held position never trades because the price moved — **fixed
  quantity: what was bought is held until the signal changes** (account-read
  mode, by contrast, rebalances to a fixed notional — softened only by the
  drift band, see *`asset_specs[strategy]["type"]`* further down).
- *How much* a reduce leg sells is the same SHARE of the coins:
  `qty × |diff| ÷ |cost|`; a close is the whole `qty`. Never `USD ÷ mark` — that
  was the old book (cost only), and measured on paper a close 20% above entry
  stranded 16.7% of the position, a close 20% below left a phantom long that
  re-sent a dead reduce leg every round, and beside a manual holding it sold
  the user's coins.
- Where the cap `min(book qty, what the account holds on that side)` holds —
  never more than the bot bought, never more than is there: swap reduce legs
  sized by `lib/venue_wiring.py` (market, TWAP slices, chase re-posts, custom
  executors), spot sells through the wiring (market, TWAP, chase) and both
  halves of `manager/flatten.py`. A spot book row WITHOUT a quantity (legacy)
  is never sold — the reconciler writes it off once (see *A spot row without a
  quantity*), close-all skips it and says why (the wallet is one pool of the
  bot's and the user's coins, and spot has no reduce-only side to stop at the
  bot's share). Where
  the cap does NOT hold:
  - a legacy SWAP row (below) — `USD ÷ mark`, capped at the whole account side;
  - a hand-wired `place_order` — sized however it was written;
  - `manager/close_symbol.py --share all` — the user said to close the whole
    position on that symbol and side, their own part included. The bot's part
    comes off the book first, the rest is in no book. When the book holds the
    other side, all of it was the user's: the bot's row stays, and the next
    rounds settle it with the account and tell the user. Without `--share all`
    it never closes more than the bot's;
  - a spot buy's fee paid in the coin itself is booked net: the book holds
    what arrived (`lib/venue_wiring.spot_book_qty` — `executed_qty` stays the
    venue's pre-fee fill), so a full close sells exactly the bot's coins. A fee
    paid in BNB / the quote leaves the coin whole, and a fee split across
    assets (BNB ran out mid-order) is taken per fill. Where the order query
    has no fee, the fills are read (Binance `myTrades`; Bybit's order row
    carries `cumExecFee`). BingX has neither: booked 0.2% under the fill and
    flagged (`spot_fee_unknown` in `state/audit.jsonl`) — the bot may leave that
    sliver behind, never the user's. Spot + the book is not verified on a real
    account yet.
  - the `"self_ledger": false` opt-out — the whole account (and the whole
    managed spot inventory) is the bot's.
- An add grows both numbers from the exchange-confirmed fill (`executed_qty`,
  `executed_qty × fill_price`); a reduce shrinks `cost` by the share of `qty`
  sold (average cost), so both reach zero together. A flip closes the whole
  `qty`, then opens the new side.
- Fills carry `signed_qty` in `manager/orders.jsonl` legs (self_ledger on only;
  `signed_diff` stays the fill's notional for the web trade history).
- Sizing lives in `lib/venue_wiring.py` (`_book_row` / `_book_reduce_qty`),
  which reads the book itself — so TWAP slices, chase re-posts and the market
  path all size the same way, and `manager/reconciler.py` needs no change. **A hand-wired `place_order` (a venue without official libs) does
  not get this sizing**: its book stays truthful if it returns `executed_qty`,
  but it converts USD however it was written to.
- Reduce legs ROUND to the nearest lot (entries already do). Flooring left a
  0.5–1 lot remainder that passed the half-lot reduce gate and then floored to
  nothing, every round.

**A whole close of the bot's own perp row goes whatever it cost.** Strategy out, removed, or flipped: the reconcile threshold is
for entries and for taking part of a position off. It still holds for a row without a recorded quantity, spot, and
`"self_ledger": false`. Up to $10 it is one market order in every execution style.

**What is left after a close that can never be sold is written off**
(`lib.portfolio.apply_ledger_writeoff`: the symbol's row is zeroed, one
`ledger_writeoff` line in `state/audit.jsonl` with the quantity and reason, a
WARNING in the log — no order). When it is too small for the exchange to take (under one lot, or refused as below the
minimum) and the account still shows $10 or more on that side, the user is told first, once, with the `exit_leftover` row
below; less than that is not told, unless a stop Blave placed still stands (`rest` = `stops`). A row that cannot be written,
or an account that does not read, keeps the book as it is until the next round. Spot is written off without one. Only on a leg that takes the
book to FLAT, and only for: a remainder under one lot; a close the venue
refuses (or the order lib skips) as below its minimum, when what was sent is worth no more than twice that minimum, or $10, at the price now
(`lib/venue_wiring._too_small`; no price, no rule read: not written off) and was not cut down by an account read short of the
book that nothing has confirmed yet; a quantity the account no longer holds (the user
closed it by hand, a liquidation took it). That last reason rests on an account
read, and ONE read is not believed: a venue can answer successfully and wrong.
The first read short of the book is only noted (`state/ledger_account_short.json`)
and the leg goes out as if the read had failed — an empty read sends the
reduce-only order at the book's quantity and lets the venue fill or refuse it
(a refusal is one ordinary order error); a non-empty short read sells what is
there. A second short read at least 5 s later, with no contradicting read in
between and none missing for 15 min, confirms it and the row is written off
(`short_first` / `short_last` in the audit line). A side that reads 0 on a symbol
`follow_account` looks at (below) is not written off here: that rule decides, by its own reads. A TWAP,
chase or custom execution that meets such a read sends that one order, stops without a word if it does not
fill, and the next round takes over. While unconfirmed, a flip
does NOT open its new side — the next round settles it. Not written off: a partial fill —
that is a real position and the next round retries it. Why not keep it: a row
that cannot be sold re-sends a dead reduce leg forever and, worse, reads as
"already in" at the next entry signal, so the strategy silently sits out. A close called too small that is not written off stays on the book and is sent again every round, counted as any refused
exit in all four execution styles: told at the third in a row, then once more after 24 h. Its row carries `still_booked`
(`refused` = the exchange says it is too small, `skipped` = the order lib sent none): the position is still open, and raising the strategy's
amount does not close it. A part refused as too small, a whole that really is, or a close while the account does not read, has no `still_booked`. A
partial reduce whose share rounds to zero lots is skipped without any venue
call and without touching the book. When the user asks why the book and the
account differ by a fraction of a lot, read `state/audit.jsonl`.

**A book from before the quantity book** needs no migration step and the
update does not trade: nothing is rewritten, the book is a replay of the same
two files. Legs without `signed_qty` move `cost` by `signed_diff` exactly as
they always did (so the book after the update equals the book before it) and
give `qty` from their exchange-confirmed `executed_qty`. What the replay
decides is written ONCE to `manager/ledger_migration.json` (+ a
`ledger_adopted` audit line) — show it to the user when they ask what changed:
- `mode: "qty"` — quantity known; closes are exact from now on.
- `phantom_cost_dropped` — the old book still showed USD for a position whose
  coins were all sold (the phantom long above); dropped.
- `stranded_qty_not_adopted` — the old book was flat but the replay shows coins
  the old close left on the account. NOT adopted: the bot stopped counting
  them then, and selling them now could sell what the user regards as theirs.
  Tell the user the amount; closing it is their call.
- `mode: "legacy"` — the quantity cannot be known (a `seed_ledger.py --absorb`
  row from an older build, a fill with no `executed_qty`, or qty and cost on
  opposite sides because the old close oversold). Never estimated. A legacy
  row keeps the OLD arithmetic and the old `USD ÷ mark` sizing — including its
  exposure to the three bugs above — until it is next flat, or until reconcile
  closes it (any fill on its closing leg, or the account holding none of it,
  writes the row off). After that the symbol is a quantity row. There is no
  safe shortcut to end a legacy row sooner: `manager/close_symbol.py` cannot
  tell whose a legacy row is, so it asks, and `--share all` closes the
  account's WHOLE position on that symbol — if the user holds any of it
  themselves (the usual reason a row went legacy), that sells their coins. Let
  the row close on its own signal, or tell the user what it is and let them
  decide.
`seed_ledger.py --absorb` now records the account's base quantity
(`lib.venue_wiring.auto_position_qty`), and prints a warning for any row it
could not read one for.

**Drift:** `ledger_positions()[sym]["qty"]` and `auto_position_qty()[sym]` are
both base units — compare them directly, no price in between. Nothing does
yet; `manager/last_reconcile.json["ledger"]` now carries `qty` per row.

**Workspace update ⇒ reconciler restart (REQUIRED, audit #3):** the reconciler
imports `lib/portfolio.py` once at process start — updating the workspace
files does NOT reload a running daemon. The runtime's `can_wait_start`
capability probes the file on DISK, so after a workspace update the web can
offer 「等新訊號才進場」 while the in-memory reconciler still runs the old
code with no gate support: the gate gets written, HALT clears, and the old
loop catches up at market against the user's explicit choice. Whenever
`lib/` or `manager/` files are updated on a machine, restart the reconciler
in the same session — if it is running; never start a stopped one — through
its supervisor (*Linux — check for the systemd unit FIRST* / *Windows — NSSM
service* below; `tmux kill-session` does not stop a systemd-supervised daemon)
before telling the user anything is enabled. `references/updating.md` carries
this as a step of every update. Also why a daemon that tripped its own HALT
needs the restart once: builds before `guard.release_memory_halt` keep that
HALT in memory after the web resume removes the file.

**No replay without a baseline:** `reconcile()` never falls back to summing
the whole orders.jsonl history (a plausible-looking but wrong book on any
machine with prior trading) — see *No baseline yet* above.

**What changes, exactly** (`lib/portfolio.py`): `reconcile()` still calls the
real `get_positions_fn()` (kept for the `manager/last_reconcile.json` snapshot,
and `manager/reconciler.py`'s own disconnect/auto-halt wrapper around it is
untouched) — but when `self_ledger` is on, `compute_diff()` and every
downstream flip/reduce-only decision in the per-order loop are computed
against `lib.portfolio.ledger_positions()` instead (its `size` is the book's
COST). `ledger_positions()` replays `ledger_seed.json`'s baseline plus every
`manager/orders.jsonl` entry logged after the seed's timestamp — nothing else. `manager/reconciler.py` itself
needs NO changes; the branch lives entirely in `lib/portfolio.py` and is
config-gated per account.

**What this does NOT solve:** the ledger can drift from the real account
(continued manual trading on the same symbol after the seed) — `self_ledger`
only guarantees the bot never treats someone else's position as its own, not
that the ledger and the real account always agree. There is currently no
drift alert; `manager/last_reconcile.json["ledger"]` vs `["actual"]` is
written every round for a future workspace view to compare, but nothing reads
it yet. Margin/liquidation risk checks (not yet built into `reconcile()`)
must always read the real `get_positions()`/`get_equity()` — never the
ledger, which only knows what the bot itself did.

**Ledger-integrity hardening (2026-08-20, audit P1 batch):** the known ways a
fill could silently go missing from the book now fail loud instead:
- async executions (TWAP/chase/custom) write a durable marker under
  `state/execution/inflight/`; a marker found at reconciler STARTUP means a
  previous process died mid-execution — under `self_ledger` that trips HALT
  with a "verify positions before resuming" message (`lib.execute.
  reap_dead_inflight`, wired in `manager/reconciler.py` startup) instead of
  silently re-buying fills the log never received;
- a failed `manager/orders.jsonl` append under `self_ledger` trips HALT (the
  file IS the book there; in account-read mode it stays best-effort). A write that stopped
  halfway is taken back; a tail left without its newline is ended before the next line goes in;
- a line of `manager/orders.jsonl` that cannot be read, since this account's baseline, may be a
  fill the book misses: HALT, once per line and account (audit `order_log_unreadable`, the lines
  answered in `state/order_log_bad_lines.json`, an added account's under `state/accounts/<id>/`).
  The user compares the positions, then presses 啟動下單. Before anything is sent, the book takes the
  missed fill from the account (audit `ledger_fill_restored`): what it holds, less what it held beside
  the book before that order (`state/book_check.json`, noted every round). What cannot be told from the
  user's own holds that symbol's entries, one row in `manager/order_errors.json` (audit
  `entry_held_book_unclear`, the row's `kind` is `book_unclear`); closes of what the book has still go out. It ends when the signal exits, the account no longer
  holds more than the book, or that symbol's book restarts. A signal that exits with lots still there: one row of
  `kind: position_left_open` (a notice goes out) — Blave does not close them; the user closes what is not theirs. Never edit or delete the line. A fill the
  failed append above took back whole is put right the same way. 全部平倉 pressed meanwhile puts the book
  right first and closes that; a symbol whose own part cannot be told is not closed, one row says so.
  Limits: when nothing was noted before that order (an update, over 6 h off) a missed exit is sent again
  after the start; a fill put back forgets what it had netted into the user's opposite position;
- a fill reported with a quantity that is not a finite number (NaN, inf, text) — from
  `place_order`, a TWAP / chase / custom slice or its finish, `close_symbol`, `flatten` — is
  never booked as read: the order is parked as manual (no ids to look it up by) and HALT is
  tripped (the account's own on a machine with several), so its symbol stays held after
  啟動下單 until `unconfirmed.resolve()` books what the user read off the venue. A parked
  order read back with such a number stays parked; `resolve()`, `book_unconfirmed` and a late
  fill refuse one. A fill price that is not a number is booked as no price (the amount sent,
  or the mark). `orders.jsonl` takes no leg with a non-finite number — the append refuses it
  like a failed write — and an order whose size is not a finite number is never sent (logged,
  audit `order_size_not_finite`);
- a 統一 / 群益 / 永豐 / 富邦 park file that cannot be read: entries wait until it reads, and a close waits for one sent before it
  that may still fill, as it does for a parked one — 16 minutes after that send at most, or the open plus 20 s for one
  sent before it (統一: only with the user's own lots in that contract). The reconciler goes by what the file held when it
  last read and what it could not add since; after a restart, by the last order sent to that broker. Once the file reads,
  the sends it could not take go back into it before anything else (`manager/reconciler._parked`), each once, and are
  settled like any parked order. Until then each is a small file beside it (`<park file>.<sent>-<pid>.unparked`: that
  order's number, send time, lots, contract, broker status and the lots the account held before it), so a restart puts
  it back too, and one that close-all sent; while one is there the park record counts as unreadable. Close-all goes by
  the same small files and the same 16 minutes (row `manual_close_required`, reason `queued` with `until`; before the
  open `no_record`). Never delete, edit or move one. Before a second close goes, both read the account: one contract
  month the book holds short by what the unreported close asked for, or by more, = it filled, and those lots are not sent
  again; another month is the user's. Close-all compares the same way while the park file reads and the claim has not run
  (no row, not a failure: the claim books them). Three claims in a row that do not get `<park file>.lock` = a park file that
  does not read. The time of the last send not to be read either: when the park files and that marker were last written. That is
  kept in `<park file>.filled` (contract, lots, send times), so a restart and close-all go by it whatever the user trades
  there afterwards; once the park file reads, the claim books those lots by it and deletes it. One `close_seen_filled` row
  per order, noted as said once the row is written, asks the user to check it and, if it did not fill, to close that many lots; it is released when the lots are booked.
  Lots the user closed by hand in that number read the same. `.filled` refused by the disk: this process remembers and
  tries again each round, any other goes by the account alone (short by that much or more). An account that cannot be read, or
  a send with no account read before it, leaves it as before: the close goes. Gaps, all with the user's own lots in the same
  month: that one; `.filled` refused, then a restart after the user bought there or traded a second month; and a small file
  that could not be written either (a full disk) with a restart before the park file reads (an entry that filled is bought
  again). The row in
  `manager/order_errors.json` asks the user to check the order at the broker;
- a 統一 / 群益 / 永豐 / 富邦 send whose park record (`state/*_pending_sent.json`) cannot be saved: the row
  goes to the park file's side file (`<park file>.unsaved`) and HALT is tripped; a restart reads it
  back, and the next save the park file takes merges it in and removes the side file. Until the
  claim settles that row (its fill booked, or cleared as not filled), pressing Start Trading while
  the park file still refuses it trips HALT again; once it is settled, trading goes on even if the
  park file still refuses. Never delete either file by hand. If the side file is refused too (a full
  disk), the row is kept in the reconciler process only and a restart forgets it.
  **A side file that cannot be read has no way out in the app.** If a side file
  (`state/*_pending_sent.json.unsaved`) exists but cannot be opened, does not parse as a JSON
  object, or holds an entry that is not itself a JSON object (`null`, a number, a string), every
  press of Start Trading is followed by HALT again in the next reconciler round — closes and stops
  are not sent either — and doing what the pause reason says (check the position, press Start
  trading) only repeats it. This is not something the user did wrong. Confirm it read-only before
  saying so: `state/HALT` has `source` `reconciler` and the "no fill report, may not be booked"
  reason — naming `TXF/MXF/TMF` when the file does not read at all, the bad entry's own key when one
  entry is not an object; `state/audit.jsonl` shows `halt_tripped` again after each `halt_cleared`;
  the side file is there and fails `json.load`, or loads with an entry that is not an object; the
  reconciler log has a line naming the side file itself, `….unsaved does not parse (…) while … is
  held outside the park file — HALT`. Do not go by the reason alone: a pause that was already on
  keeps its own source and reason, so this one may only appear after the user has pressed Start
  trading once, and with a bad entry it reads exactly like the ordinary case. The side file and the
  log line are what settle it: the ordinary case (a side file that loads and holds only rows and
  marks) logs `park file not saved … is held outside it — HALT` and ends when the claim settles the
  row; a park file that does not read names the park file in that line, not `.unsaved`, and ends
  when it reads again. A file another program holds for a moment clears by itself — look again after
  a minute before concluding. Where that log is: on the desktop app, `state/reconciler.log` (`.1`
  beside it is the one before); on a cloud Linux machine, the output of the
  `blave-agent-reconciler.service` unit, or the `reconciler` tmux session on a machine without the
  unit; a cloud Windows machine keeps no reconciler log (the `blaveclaw-reconciler` service has no
  output file) — there, go by the side file and `state/audit.jsonl`. Then tell the user that while
  this lasts Blave sends nothing on any venue — no entry, no close, no stop — so they must watch and
  handle their positions in the broker's own app, and ask them to write to info@blave.org to have it
  cleared. Never delete, edit or move the side file or the park file yourself (they may hold a send
  that filled: removed, it goes out again), and never suggest unbinding the broker to get past it —
  that empties the bot's book as well;
- `manager/seed_ledger.py` REFUSES to seed while any execution is in flight
  (seeding mid-execution double-counts its fills);
- `manager/flatten.py` waits up to 30s after tripping HALT for in-flight
  executions to drain before closing, and records a visible order error for
  any that outlive the wait;
- a chase execution that CRASHES now records its real fills from the finally
  block (same pattern as custom executors); a TWAP that crashes mid-run can't
  recover its fill total, so under `self_ledger` it trips HALT instead, told
  by the `execution_interrupted` event alone (no order_errors row beside it);
- `lib/guard.trip_halt` sets an in-memory flag before its file write, so a
  FULL DISK (the fleet's measured failure mode — it fails the orders.jsonl
  append and the HALT write together) still halts the reconciler process even
  when `state/HALT` can't land; `reap_dead_inflight` exits the process
  outright when the halt can't persist, keeping its markers for the next boot
  to retry (halt/notify first, marker cleanup last).

**Hang watch (desktop 0.1.58):** `manager/reconciler.py` writes `state/heartbeat/reconciler_progress`
(its pid) at startup and touches it around every order leg, position read and per-symbol lookup.
The runtime kills a reconciler whose stamp has not moved for 240 s and the supervisor starts the
next one; the third kill within an hour first trips HALT (source `hang_watch`). Never delete the
stamp, `state/execution/hang_kill.json` or `hang_kills.json`, and never restart the reconciler
yourself because of them. A marker left by a killed leg pauses trading like any other
`execution_interrupted`.

**Capital (群益) / lot-based rows:** the book needs no case of its own there —
a capital-routed leg's `signed_diff` and `executed_qty` are both LOTS (see
*`amounts` semantics* below), so `qty` equals `cost`, the share sold IS the lot
count, and the hand-wired capital path places exactly the orders it did before
the quantity book (pinned in `tests/check_self_ledger_qty.py`). Not yet live-tested on a capital account — verify on the first
real capital `self_ledger` deployment.

**A position the user closed by hand after a close-all that failed** cannot be seen as a short read when they hold
their own of the same symbol (the account still holds as much as the book). When 全部平倉 leaves a swap or TW futures position
open, what the account holds beside the book is noted (`state/hand_close.json` `watch.own`; a venue it could not read is
noted at the first read under the pause). While trading stays paused, whatever the account loses on that side comes off
the book, at most all of it (the account down to that amount): two reads at least 60 s apart, by the smaller loss of the
two, a part at the same average cost (`lib/portfolio.settle_hand_closes`, audit `ledger_writeoff`, "closed by hand after a
close-all …", `partial` and `left` on a part), and the report's `halt.book_changes` lists it for the start dialog. The user
may have closed their own lots instead; that cannot be told apart, and the rule takes them as the bot's. A liquidation or a
broker's forced close looks the same. The book is left alone when:
- the account could not be read, or came back between the two reads;
- it is spot (below), or an order of the bot's is still parked on the symbol;
- the account held less than the book when the close failed (netted against the user's opposite position);
- only a part is gone and the book is in more than one contract month, its month is a guess, or its entry netted into the
  user's opposite position: which lots they were is not known;
- a swap lost under 0.5% of the bot's quantity: some venues' sizes are worked out from the value.

Spot (`SYM@spot`, against the wallet) has the same note, paused or started, until the book is flat; it is made before any row tells
the user to sell. It only caps sales: a strategy's exit, 全部平倉 and unbinding sell at most the wallet less `own`
(`lib/portfolio.bots_coins`). The book is not written down before that, so nothing is bought back. `own` goes up when the user buys,
also after they sold the bot's, and down only when they sold all of the bot's and some of their own. The wallet did not read at the
close-all: what the last round saw beside the book is theirs, if no older than 15 minutes; else none is sold. An order of unknown outcome out at the
close-all: `own` is the most it can be until that is known. Selling less than the book is said once, when the book is flat (kind
`ledger_short`, `qty` = how much less, `coin`), if the coins left are worth selling, also when just the user's own are left. Where
those may still be the bot's (the user held as many of their own, or some went and came back), the close-all's result is `ok: false`
with the symbol in `left` (`less` = how much less, `unread` = as the wallet did not read earlier), and `only_sold_less: true` when
nothing else went wrong: a retry sells none of it. The `ledger_short` row has `unread: true` too: the coins may all still be
there, and the user is told that, not that the wallet got smaller. A note that cannot be read sells nothing. An old row with no
quantity is not sold either (kind `close_book_unclear`, `reason: no_quantity`, `coin`).

On CoinW, whether a stop closed those lots is asked first. While its lists cannot be read the symbol sends nothing, exits included, with no
time limit; after 5 minutes one row of `kind: stop_records_unread` says so (again every 6 hours), and `stop_records_read` when it goes again
(`_tell_stops_unread`).

**全部平倉 pressed before such a loss is confirmed, or before any round has read it,** goes by the
same rule: what is gone was the bot's, so it closes the book less that. A loss no round has read is read again first (5, 11 and 19 s
later, for every symbol and exchange together; at a TW broker, whose worker reads no sooner than 20 s after it is asked, as soon as a
new snapshot is there, up to 30 s; an agent turn only in the time it has left), and two reads in a
row must show the same. CoinW stops are back on while it waits. It needs what the user holds to be known since the bot's last entry
(below). Within 60 s of an entry no read has agreed with yet, the exchange may still show the size from before it. What does not
clear up in those reads is **not closed**, its book and stops stay, what the user was known to hold is kept for the next press, and one row per exchange says so (kind `manual_close_required`, `reason: snapshot_lag`,
`symbols`): have the user check the position on the exchange, and close all again after a minute if the bot's is still there. Later
than those 60 s, after an entry sent in slices, or where the lots cannot be told apart, it closes the book's quantity as ever.
After a close of less than the book the exchange is read once more: if it shows more than was to be left, the book keeps the rest and
the row says it was not all closed. If it was the user's own that went, that much of the
bot's stays on the account, so the user is told as the reconciler would have (kind `ledger_short`: `qty` = what was not closed,
`rest`, `close_all: true` = they asked for it closed and a position is open: it is sent as the most urgent level), and the result (`state/last_flatten.json`) has the symbol in `closed`, as its book is empty, and in `left`:
`[{key, venue, side, qty, less}]`, `qty` = what the account still holds on that side, the user's own in it; `less` = what was not
closed. No `left` = nothing to say. `settled` there = 群益 lots of a month that has settled, which need no close (`capital-broker.md`). A second 全部平倉 after one that failed does not say it: the user was asked to close it there. After one that was **not
closed** as above, was not all closed by that last read, or whose close of the rest did not go through, nobody told them the position had got smaller: the same row says it, once, whichever comes
first — 全部平倉 pressed again, or the reconciler taking it off the book, paused or started (`left` on that row = what the book keeps).

A file there but not to be read is never written over, and sends nothing for 2 minutes. Then the closes and stops of the
symbols it did not have when it last read go again; entries, and every order of the symbols it had, wait until it reads (one
row, kind `hand_close_unread`, with those `symbols` if any). That list is kept in `state/hand_close_last.json` with the time
it stopped reading, so a restart neither forgets it nor starts the 2 minutes over. Not known which symbols it had — neither
file reads, or it was written or a close-all ran since that read: nothing is sent, exits and stops included, and from the
second round in a row one row says so (kind `order_records_unread`, the same for `state/order_unconfirmed.json`). Both come
again every 2 hours (`hand_close_unread` without symbols once), released once it reads. 全部平倉 still closes nothing while
it does not read. A broken one is set aside as
`state/hand_close.json.corrupt-<time>` and nothing counts as noted (kind `hand_close_broken`, with something in the book):
the book may then count lots the user already closed. You cannot correct one symbol's book: never edit the seed or reseed
for it; have the user pause trading and write to info@blave.org. A correction that cannot be saved (disk full) holds
every order of that symbol until it can.

If trading starts before this is settled, that symbol sends nothing, adds included, until a read made after the start (2
minutes at most; 15 once one read showed lots gone); two reads 5 s apart settle it then. 全部平倉 pressed again closes only
what is left of the bot's. For a 群益 book whose month is a guess the user's own is noted by the reconciler's first read
under the pause, not by 全部平倉.

**Anything else the account loses on the bot's side without an order of the bot's** — the user closed it on the exchange, a
liquidation, a stop the exchange triggered — comes off the book too, at most all of it and never more than the book held at
the last look (`lib/portfolio.follow_account`, every round, paused or not; what the user holds beside the book is kept in
`state/book_check.json` `follow`; what they held as the bot's last market entry went out, in `entry` there, until a read shows both).
One read 10 s or more after the fill that shows both is enough: what goes after that is the bot's. When the reads after an entry
show less than both, though no less than the book, twice at least 60 s apart, it is not known whether the user's or the new lots
went: the book stays (if less than the book is left, what is missing comes off), and one row asks the user to check (kind
`ledger_short_unsure`). After an add, what went beyond the lots just added comes off the book as ever; only when no more than those went does the book stay and the user get asked.
A read begun less than 10 s after the fill does not count, as it may show what was there before it; after an add, what is below
the size before the add does count. What the user opens and closes between two
reads only shows as the difference. Two reads at least 60 s apart, by the smaller loss of the two; when the whole account
reads empty, three reads over about 3 minutes. Between them the symbol's entries wait and its exits leave out what may be
gone. A row or a fill from before the machine had several accounts names no exchange; where more than one of its first
accounts may own it (`lib/portfolio.unplaced_symbols`), none of them buys, sells or closes that symbol, one row of `kind:
book_unplaced` says so. It ends by the same reads (three over about 3 minutes, a failed read counts for nothing), once every
account it may be on holds none on either side: audit `ledger_unplaced_settled`, and a strategy that is in waits for a new
signal. It stays while an account holds any, the user's own too; a spot symbol does not end by itself. Where the exchange's margin field was checked on a real account (`position_margin` in its account lib: Bitunix), an
account that reads empty is also asked what margin its positions hold. 0: as above. More than 0: something is still there, so
the reads start over. Not known (the call failed, the field is blank): it waits. Either way no longer than 15 minutes, then
the loss comes off the book and the row says to check on the exchange (`check`; on every venue also when an exit went out
and did not fill, or a stop of Blave's still stands with no position to it — only while that side reads 0; with it `own` = `yes` / `no` /
`unknown`, whether the user had their own there when it last read, which picks what the row tells them to close). The exception to exits waiting is
a crypto swap venue when the account shows none of that symbol's side (it alone, or the whole account):
that may be the read, so an exit goes out at once at the book's quantity as one reduce-only market order (whatever the
execution style), and the exchange fills it or refuses. A fill is booked like any other and only the rest can still come
off. A refusal, or an order that fills nothing, is no failed order and says nothing to the user — unless the margin is more
than 0 or not known, or the symbol is one whose lots cannot be told apart (below): then it counts as a failed close and the
third in a row is told (`unseen` on its row; the count starts over once the loss is off the book). The exit goes again after a
minute (after three on a margin not known: every 3 minutes) until the loss is off the book (audit `exit_on_zero_read_refused`; when it is that symbol alone, the loss is confirmed after that same minute, so mostly nothing is sent a second time): "nothing to reduce" is also what an open order in
the way is answered. A refusal the order lib knows for something else (key, margin) is a failed order as always. An exit that first
appears in the round the last read lands goes out before the book is touched; one that appears after it finds nothing left to close. Bitget, Bitunix, CoinW, Hyperliquid and
StockCoin read the position again before a close, so there nothing leaves while that read is empty too. The cost: if the user
closed the bot's part, still holds their own, and the account happens to read 0 just then, the exit closes theirs. 群益 and 統一
have no reduce-only order: their exits wait. Then every strategy behind that side waits for a new signal (`state/signal_gate.json`; Type C: its next rebalance), so
it is **not bought again**, and one row says so (kind `ledger_short`: `qty` off the book, `left`, `unit`, `mixed` = the
account still holds more than the book on that side, `rest`). While trading is paused the book is corrected and listed in
`halt.book_changes`, and nobody is made to wait: the user picks at the start. They may have closed their own lots instead;
that cannot be told apart, and the rule takes them as the bot's — if so, the bot's lots are still on the account and theirs
to handle, and 「補齊部位」 would buy them once more.

A symbol with an entry no book counts (a Type B strategy, one you send through `lib/order_*.py`, the user's own script on it;
noted in `state/side_orders.jsonl` as it leaves, or in `state/side_orders.d/` when that file takes nothing) is **not taken off the book**: whose lots went cannot be told, so the user
gets one row a day at most (kind `ledger_short_unsure`) and checks. So send those through the order libs, never by a raw
request. The same goes for a symbol whose account and book already differed at the first round after the update and that
Blave had ordered before. US stock perps go out under the exchange's own names on BingX, Bybit and Bitget; while the lists that
give the book's name cannot be read, such an order may be any symbol but a coin, and those count as not told apart (a loss
confirmed in that time stays on the book for good). 群益's orders name the near month (`TM0000`), not whose they were: one from before
the update does not count, an entry another program sends since does.

**The exception, at the four TW futures brokers: lots that go while trading is paused come off the book on such a symbol too.** The
order libs send nothing under a pause, so the user closed them, as we ask them to. That is any loss confirmed while trading is
paused, and after a start any loss that shows before the account was read once at what it held before (`agreed` in `state/book_check.json` `follow`,
against the last start of the machine or of that account). Without a pause, or once such a read is in, the rule above stands: the
book stays, the user is told, and the strategy's exit still sells the book's lots — so tell a user who wants to close by hand to
pause first. A program of the user's that closed its own lots between the last read and the pause is taken for the bot's
(永豐 reads every 5 to 15 minutes, the others about every minute). There is no command that ends this. It ends by itself once the account is seen holding exactly
what the book does — for a side order, with none sent today or yesterday (UTC), as one may still rest unfilled — and the
next side order starts it again. When the strategy exits such a symbol and the account shows none of that side, the close goes
out every minute all the same; after 15 minutes of nothing but zeros the symbol leaves the book (audit `ledger_writeoff`) and the user is told to check (`ledger_short` with `check`). The rule leaves the book alone, saying nothing, for spot, while an order of the bot's on the
symbol is parked or running (what the user closed while a TWAP or a chase bought as much is not found), when the read failed or is older than the last fill booked, for an entry that netted into the
user's opposite position unless the strategy is out and the account shows neither side (*One-way accounts* above), for part of a book in several contract months, and under 0.5% of what is held. Lots gone before
the first two reads that agree are not found when the user holds as many of their own.

**After an exit Blave neither closes nor cancels what is left.** When a close takes a symbol's side to 0 on the book (not
a settlement, a write-off (one too small to close says it itself, above), a hand close or a `manager/close_symbol.py` close) and the account still holds that side, or a stop-loss / take-profit Blave placed
there still stands (`lib/venue_wiring.own_stops_standing`; by a read 10 s or more after the last fill, as an exchange may show the old position for a moment, and said even if trading was paused in those seconds; not known on Bybit and BingX, where only the position is spoken
of), one row tells the user to handle it (kind `exit_leftover`, `rest` = `both` / `position` / `stops`; on the `ledger_short`
row itself when the loss took the book to 0). Once per symbol and side until the account is seen holding no more than the
book. Not on a symbol above whose lots cannot be told apart: what is left may be a Type B strategy's, still running. Never cancel or close it for them unasked.
Off the book because the account showed none of it (`follow_account`, an order's own read, or 全部平倉, which empties the book of what it could not see), and within a day the account shows that much
again beside the book and what was known as the user's: the user is told once to check (kind `ledger_back`, `rest` = `stops` when one of Blave's still
stands). It may have been open all along or be the user's new position, so do not say a read was wrong; the book stays as it is, and nothing is sent.
Not at the TW brokers. A read that shows a smaller position first ends it, and so does one that shows none of it beside another symbol, from 15 minutes after
it left the book.

**Hand-wired reduce legs (群益, 統一) are capped at the account**
(`lib/portfolio.py::hand_wired_reduce_cap`, inside `reconcile()` so a hand-edited reconciler
gets it too). 群益 orders go out with `sNewClose=2` (auto new/close), which never refuses a sell
larger than the long held — the rest OPENS a short; 統一 refuses it locally and the book was
never corrected. So a close never sends more than the account holds in that round's read
(the months the book holds, see below), and lots the account is already short of the book
(closed by hand) count as part of the reduce: book 3, account 2, target 1 sends 1, not 2. An
account read short of the book goes through the same `note_account_short` two-read
confirmation as the crypto wiring, with one difference: an unconfirmed empty read sends NOTHING
(crypto sends the book's quantity and lets the venue's reduce-only refuse it). A confirmed short
on a full close writes the rest off (`apply_ledger_writeoff`); on a partial reduce the book is
brought down to what the account holds before the send (audit `ledger_writeoff` with
`partial: true`). A flip's entry leg waits for that confirmation (`account_short_pending`).
On all four TW futures brokers a close after Start Trading goes only by an account read begun at least 20 s after it,
however long ago that was: the user may have closed by hand while trading was paused, and an older read still shows those
lots. It waits at most 3 minutes from when it was first held (anew after the signal came back, or another start), then
goes by the read there is, so that a stop is not held for a broker that does not answer; each
round whose own read fails in between puts it off by up to 5 more minutes. Entries do not wait (`_start_close_held`; `tests/check_tw_start_after_hand_close.py`).

What that rebase trusts is two things, and only two: the two reads, and the contract months
lining up. The account's months of that root (the read row's, plus the months the venue read
left out as the user's — the reconciler hands them to `lib.portfolio.note_manual_read`) must
meet the book's. An account that holds the root only in months the book does not hold is not a
manual close but a read the book cannot be corrected from (a month the venue lib misjudged, a
snapshot behind): nothing is sent, nothing rebased, one `order_error` asks for a human (audit
`ledger_month_mismatch`; `tests/check_capital_ledger_paths.py` A6). A read that is wrong in the
SAME month — fewer lots than are really there, twice in a row — cannot be told from a manual
close and IS rebased to; the reconciler's `snapshot_caught_up` gate keeps a post-order snapshot
out, so that needs the broker's own position feed to lag. `follow_account` (above) looks first, and
its 60 s hold; the 5 s of this rule are left for the symbols it does not look at. Known, accepted:
- one wrong short read makes a partial reduce send that many lots fewer and converge a round
  later (book 3, real 3, one read of 2, target 1: sends 1, then 1 next round — a full close is
  not affected);
- the user closing ALL by hand while the signal only reduces part way: the book comes down to 0 and
  the bot does **not** re-enter until a new signal. Pinned in `tests/check_capital_ledger_paths.py`
  (A7), which drives `reconcile()` with the daemon's own `_get_positions_guarded` / `place_order`.

**Contract months (hand-wired TW futures: 群益, 統一).** A book row also records which contract
month its lots are in (`ledger_positions()` rows carry `months`: `{'2026-10': 2.0}`), taken from
each fill leg's `resolved_symbol` through the venue account lib's `contract_month()`; crypto rows
have no months and are unchanged. A lot with no recorded month (a fill from before
`resolved_symbol`, a seed row) goes into the front month at its timestamp and the row carries
`months_guess` — a guessed month is never used to call another month the user's. What the months
decide:
- **Ownership.** With a book, only the months it holds are the bot's: the reconciler's read of
  either venue leaves every other month out (audit `manual_month_excluded`; P2 candidate, no
  `notifications.md` event type yet) — a far month the user opened stays theirs after it becomes
  the front month, and it no longer nets the bot's own month away. No book (no baseline, a guessed
  month) → the old rule (群益: every month netted; 統一: the calendar).
- **Close vs entry** is the book's split (reconcile), never re-done against the broker's net in
  the venue block; 統一 closes go to the book's month (`book_months` into `lib/order_president`,
  also from `manager/flatten.py`).
- **Settlement is a book event, not a mismatch** (`settle_expired_months`, every round, signal
  changed or not): a book month past its settlement time (third Wednesday 13:30 Taipei) that the
  account no longer holds — and, on 統一, that the broker's contract list no longer carries (list
  unread → nothing decided) — read so twice ≥5 s apart, leaves the book (audit `ledger_settled`,
  no notification) and the target re-enters in the month trading now — but not on a target from before
  the settlement: a strategy that has not computed on the settlement day's bar yet is held (entries and
  adds wait, reduces and closes go) until the round after it does (`_settle_held`, audit `settle_hold`;
  the snapshot row carries `wake_hold: [strategy]`). Daily bars on free data get there the next morning,
  so a strategy with no settlement exit is in again from 08:45, not the same afternoon. Do not re-run a
  strategy or write a `state.json` to hurry it. Still held past that time =
  a holiday-postponed settlement, kept. A guessed month counts only when the account holds nothing
  of that root. The account guard skips a previous-round row whose every month is past its
  settlement time, so a settlement — after a failed read or a restart too — never trips the
  "positions read back empty" HALT.
- **Known gap:** an entry that nets into the user's opposite lots in the same month is not
  recorded (no `netted_qty` for futures), so the exit does not hand them back. Two machines on one
  account trading the same root net into each other the same way (see
  `references/president-broker.md`).
- **Known gap (all four TW futures brokers):** while the result of a close is not known, only the account's
  net lots tell. A trade of the user's own in the same symbol meanwhile, for lots that cancel out, is read as the
  close's result. And with the record of sent orders unreadable and the reconciler restarted at the same time, a
  close goes again after 16 minutes without knowing what the first one filled. The user should not trade
  that symbol until the result is in: every `order_unconfirmed` row of theirs for a close has `reduce_only`, and says so. The same after
  a close-all whose row (`close_unconfirmed`, reason `no_report`) has `close_waits_short`: about 2 minutes in session, and only a
  position still there after that is closed in the broker's app. Never tell the user to close it there before the result is in.

**Fixed (2026-08-20, audit P0-2):** `reconcile()` used to log the leg's
PRE-rounding `sub_diff`, not what actually filled — on capital this drifted
the ledger by up to half a lot every round, permanently (crypto was thought to
be immune because "its rounding is far below `threshold`" — wrong, and measured
so on 2026-09-08: one BTC perp lot is ~`$78`, nearly 8× the `$10` threshold).
It now prefers the exchange-confirmed `executed_qty`
when `place_order_fn` returns one — lots directly for `futures_contracts`/
capital rows, `executed_qty × fill_price` (base currency → account currency)
otherwise — falling back to `sub_diff` only when `executed_qty` is absent.
Matches the FIX protocol convention (CumQty, not OrderQty, is the field
position-keeping is built on) and what `lib.execute._finish()` already did
for the async TWAP/chase/custom path — the synchronous path was the outlier.
Also matches `web/`'s own preference (`agent/workspace.html`'s 交易歷史
rendering already prefers `Σ legs' executed_qty×fill_price` over `signed_diff`
when available) — this fix makes the field it falls back to more accurate,
it does not change what the frontend computes.

**The flatten (全部平倉) interaction — read this before wiring self_ledger to
anything live.** What `manager/flatten.py` closes depends on `self_ledger`
(matching the 3Commas/Cryptohopper panic semantics the 暫停下單 dialog was
modeled on): on every machine (own positions only — every config without
an explicit `"self_ledger": false`) it closes ONLY the bot's own ledger
positions (`lib.portfolio.ledger_positions`) — a manually-opened position
self_ledger was never told about is untouched even by this button, and each
close is the book's `qty` capped at what the account actually holds on that
side (a legacy swap row still converts its USD at the mark). Spot is
book-scoped the same way: each `SYM@spot` book row sells min(book quantity,
wallet), a spot row without a quantity is not sold (it says why), and the
user's coins of the same kind are left in the wallet. If the ledger is
unreadable, or there is no baseline yet, on the panic path, swap AND spot
closes are skipped loudly rather than silently widening scope to the
whole account — the failure mode must never close the manual positions the
feature exists to protect. When `portfolio_config.json` itself does not read,
which rule the machine is on is told by the reconciler's last round
(`last_reconcile.json`: own positions only, by this very book) — closed as
above — or by the baseline's own mark: the book is closed and a row asks the
user to check for anything left. Neither: nothing is sent, and the row says
so. The account is never closed whole on a config that does not read. With the explicit `"self_ledger": false` opt-out
it closes every open position on the account — under the old alignment logic
the whole account is the bot's world.

Either way `flatten()` logs its closes to `manager/orders.jsonl` the same as
any other order (`_append_reconciler_log`), and without more,
`ledger_positions()` would sum them in as if they were an ordinary bot trade —
driving the ledger to a phantom position (worst on an OFF-mode machine that
later switches ON: closing a 2000 manual long the bot never held reads back as
the bot now being 2000 short). The next `self_ledger` reconcile round would
then try to "correct" that phantom position — right after the user asked to
close everything.

`flatten()` fixes this itself: it tracks every symbol it actually closed
(including sub-minimum dust left behind — still "as flat as it gets") and
calls `lib.portfolio.zero_ledger_symbols(closed_symbols)` once at the end,
resetting exactly those symbols' ledger baseline to flat, timestamped now.
A symbol with a close of unknown outcome (`lib/unconfirmed`, or a TW broker's
`state/*_pending_sent.json`) keeps its row until
that outcome is known; a close sent before a symbol's row was zeroed is never
booked on top of the zero.
From before `flatten()` reads a TW broker's book until its result is on disk, the reconciler claims none of
that broker's parked orders (`lib/portfolio.close_all_lock_path`): an entry that fills in between is booked
after the zero, and its notice says once that this close-all did not close it (`after_close_all`). One claimed
before that read is closed by the same run, so its notice does not say so.
A close-all that was killed names no broker in `state/last_flatten.json` (`venues` empty, `done_at` null, nobody
on its lock): an entry sent before it that fills later is told the same way, at whichever broker.
Every other symbol's seed and accumulated history is untouched — this is a
per-symbol operation (`manager/ledger_seed.json` stores a `{'size', 'qty',
'ts'}` row per symbol — `size` is the USD cost, the name predates `qty` — not
one global timestamp), unlike the whole-account
`seed_ledger()`. The call is unconditional (runs even when `self_ledger` is
currently off) — harmless, and correct the moment the account switches it on
later. Same fix pattern as MultiCharts' "Strategy Positions Tab Mismatch"
handling (its own strategy-position-vs-broker-position architecture has the
identical gap after a manual "Flatten Everything") — MultiCharts leaves the
resync as a manual step the trader must remember to run; this is one call
built into `flatten()` itself instead.

## Additional Rules

**Before running `manager/manager.py` for weight optimisation:** strategy files always keep `END = None` (see strategy-code.md › END and WARMUP), so there is nothing to edit — but re-run any member whose backtest is stale first, or the optimiser fits on an outdated tail.

**Deleting a strategy:** delete only its own directory (e.g. `strategies/btc_kd_long/`). Never touch `manager/`.

### Today's PnL — the same number the 自動下單 page shows

When the user asks 「今天賺賠多少」 / "today's PnL", answer with the page's 當日損益, so the reply and the screen agree. It is an account figure, not a per-strategy one:

`當日損益 = whole-account equity now − today's baseline − net deposits since the baseline`

- **Desktop app** — the baseline comes from `state/equity_history.jsonl` (one row per connected account per clock hour while the app is open: `ts`, `venue`, `equity`, `basis`, `bound`, `account_since`; `venue` is the account id, e.g. `binance` or `binance__a2`). Work out one account at a time, the one the user asked about, and say which it is. Use only that account's rows, after the last `reset` row that has no `venue` or has this account's (a `reset` with another account's `venue` does not touch it), with the same `bound`, `basis` and `account_since` as that account's newest row (`account_since` changes when the keys start to open another exchange account; rows without it count as one value of their own, so never join them with rows that have it). Baseline = the last row before today's local midnight when it is at most 12 hours older than midnight, otherwise the first row of today; neither → there is no 當日損益 to report, say so. "Now" = the account's total equity read through `lib/account_<venue>.get_equity` (the sum of `accounts` when it has one, else `equity`).
  - Deposits and withdrawals: Binance, BingX, OKX and Gate.io list theirs in `manager/account.json` › `venues.<account id>.flows` (`ts` in seconds, `direction` in / out, `currency`, `amount`). Go through the account's rows from the baseline to now, one step at a time; in each step subtract the flows with `ts` after the earlier row and up to the later one. USDT, USDC, BUSD, FDUSD and USD count 1:1.
  - What is left of a step is more than 10% of the earlier row and more than 500 in the account's currency → money moved that is not trading, or the market moved that far in one step: today's 當日損益 cannot be given, the page shows 「—」 too. Same when a flow is in another coin (BTC), or the currency changed between rows. Say it cannot be worked out today and why; do not give the unadjusted difference. Other venues have no usable flow list: a deposit there above that size gives 「—」, a smaller one is counted as profit — say so when the user mentions one.
  - The simulated account has no deposits: now − baseline, however large.
- **Cloud machine** — the page's figure comes from the platform's hourly snapshots, which are not on the machine. Give the figure you can compute and name its basis.
- **Menu bar line of the desktop app (Windows: system tray)** — counts real accounts only, each currency added up by itself. A real account that cannot be worked out is named there as left out; when none can be, no figure is shown. The simulated account's figure appears there only when no real account is connected. Its cloud line is one total for the whole machine, so it shows no figure while a real and the simulated account are both connected there, nor for the rest of the day (Taipei) after a switch from the simulated account to a real one. The page's all-accounts 當日損益 counts the same accounts, in one currency, and shows 「—」 when any real account cannot be worked out; the total equity beside it still includes the simulated account.
- **Any other basis is named in the same sentence**: 「自上線以來 −66.56（以 100,000 起算）；今天的當日損益是 −49.37」. PnL since going live, per-strategy PnL from the ledger and unrealized PnL of open positions are different numbers — never call one of them "today". The screen's figure uses the app's latest account reading and yours the moment you ran the call, so the two can differ by what prices moved in between; say that when the user points at a gap.

### Stopping one strategy / closing one coin

When the user asks to stop ONE running strategy (and optionally close its position) — not everything, which is the HALT kill switch — do not hand-write a script or `grep -v` the crontab. Both tools print everything they read and did; relay that output. A turn whose message is a form's answer is refused by both (exit 2) and by `lib.halt_release` (exit 1): ask the user to say it in their own words in the message box.

```
python3 manager/stop_strategy.py <name> [--also <registry-name> ...] \
    [--flatten --venue <venue> --account <account id> --symbol <SYM> --side long|short [--share blave|all]]
python3 manager/close_symbol.py --venue <venue> --account <account id> --symbol <SYM> --side long|short \
    [--share blave|all] [--dry-run]
```

**How much is closed.** Run it WITHOUT `--share` unless the user's own words already say how much:
- No `--share`: what Blave opened, and only when that is all the account holds on that side. Otherwise nothing is touched and it exits 5 with a question. Put the question to the user in plain text (no form, no buttons) and end the turn.
- `--share blave`: the user said to close only Blave's part. Their own orders and stops stay. When the whole position is Blave's it is closed as without `--share`: every open order on the symbol is cancelled, the user's own limit orders too.
- `--share all`: the user said to close all of it, their own part included.

Never choose `--share` for the user. `--share all` is refused in the turn that asked. When the question offered two choices, a bare 「好」/ "ok" picks neither: ask once more. When it offered only closing all of it, 「好」 is a yes.
A line starting with `SAY zh:` / `SAY en:` / `SAY cn:` (Simplified Chinese; not every message has one) is the wording for the user: relay the one in their language as it is, numbers included, and add no guess about whose the position is.

- `stop_strategy.py` removes every schedule line that runs `<name>` or an `--also` name (`run_strategy.sh <name>`, `wait_for_bar.py <name>`, and any line referencing `strategies/<name>/`, monitors included), waits up to ~90s for their python/bash processes to finish, kills survivors, optionally closes the position through `close_symbol`, then removes every name from `state/deployments.json` and verifies nothing is left. Pass `--also` for registry entries under another name (e.g. a daemon `xrp_v2_monitor` for strategy `xrp_5x_v2`) — look in `state/deployments.json` first, otherwise the healthcheck keeps alerting on the leftover. Strategy files and `state.json` are kept; the global HALT is not tripped, but scoped halts `state/HALT_<scope>` are — code that checks `lib.guard.halted_for` stays blocked. Scopes = the directory name + every literal slug the strategy's `.py` files pass to `halted_for` / `trip_halt_for` / `halt_info_for` / `clear_halt_for` or set as `STRATEGY_SLUG` + each `--halt-scope <slug>` (repeatable; use it when the code builds the slug at runtime). `--also` names get none. A scope whose file already exists is kept untouched (its reason/ts may be the strategy's own breaker); each scope is printed. If the crontab write fails, the halts stay written, nothing else is done, and the exit code is 1. To re-enable a stopped strategy (only on the user's explicit request): `ls state/HALT_*`, clear every halt belonging to that strategy with `clear_halt_for('<scope>', 'user')`, then re-deploy per `references/deployment.md`.
- With `--flatten`, every check that can refuse — keys, conflicts, a read-only look at the exchange (hedge mode, key works) — runs BEFORE any schedule is touched. If the close itself then fails, the strategy stays stopped and unregistered and the exit code is 1: tell the user the position is still open. `--flatten` that finds no position still lists any open or conditional orders left on the symbol — tell the user.
- A 下單設定 portfolio member (any type picked on the web, as `<name>` or `--also`) is refused: the user removes it on the web 自動下單 page. Windows machines are refused: remove the scheduled tasks by hand and tell the user.
- `close_symbol.py` is for perps (`@spot` is refused; `-SWAP` suffixes are accepted). A TW broker is refused too. It waits briefly for in-flight executions on the symbol, then prints the key name in use, demo on/off, equity, the position, open and conditional orders. If the account, Blave's book or the open orders cannot be read at this point, nothing is changed. No position on that side → nothing is sent and orders are left alone (they are listed). A symbol that also holds an opposite-side position (hedge mode) is refused. Run `--dry-run` first when unsure which account holds the position.
  - All of it Blave's (no `--share`, or `--share blave`): the symbol's open orders are cancelled, the user's own too, the position is read again, closed reduce-only, and its stops are cancelled only once the account shows none of it left. If it cannot be read again, or grew, nothing is sent and the stops still stand.
  - `--share blave`: a reduce-only order of Blave's quantity. Then only the stops Blave placed are cancelled, where they can be told from the user's; elsewhere none are, and it says how many are left.
  - `--share all`: that symbol's orders are cancelled first, stops included, then all of it is closed. Any later failure prints `OPEN and UNPROTECTED` — tell the user immediately that the position has no stop left. If the position re-read fails, the pre-cancel size is closed reduce-only.
  - While an order of Blave's on the symbol is on its way, only `--share all` goes on. A strategy picked in 下單設定 that trades the symbol refuses all three (*Conflict check*).
  - One close of a symbol runs at a time. A second one waits up to 20 s and then reads the position and the book again; past that, or while `manager/flatten.py` is running, it sends nothing, whatever `--share`, and exits 2 (1 when the symbol's open orders were cancelled before that, which it says). Relay its `SAY` lines and do not run it again in a loop. When it cannot tell whether another close is running (its lock file cannot be used), only `--share all` goes on; otherwise it exits 2 with nothing sent: relay its `SAY` line, and do not say that a close is running.
- Which account: `--account <id>`, the account's id: the exchange (`bingx`) for the original one, `bingx__a2` for an added one (`--venue` stays `bingx`). It uses that account's keys and its book. The simulated account takes neither `--account` nor key names.
  - Only for a key of a strategy's own that is no connected account's (read the strategy's code to find it), pass the `.env` NAMES instead: `--key-name BINGX_API_KEY_XRP_V2 --secret-name BINGX_SECRET_KEY_XRP_V2` (OKX also `--passphrase-name <N>`). A missing name refuses and lists the credential names in `.env` (never values), and nothing falls back to another key.
  - Never pass an added account's names (`BINGX__A2_API_KEY`): refused with exit 2, nothing closed. Run it again with the `--account` it names.
  - A demo account needs `--demo-name` as well, else the close goes to the LIVE endpoints. With `--account` it is always the plain `BINGX_DEMO`, for an added account too.
- Conflict check (heuristic): refused when another live strategy — a schedule line or a running python/bash process references it, or it is a portfolio member with a cell for this account, 0 included — has code or config files (`.py`, `.json` such as `params.json`, `.yaml`/`.yml`, `.toml`, `.txt`, `.env`/`.ini`/`.cfg`/`.conf` — not `.csv` or logs) that mention the symbol on the same key. Same key = the key name appears; for the venue's plain key, either the plain name appears, or no other key name of the venue appears but the files name the venue (`order_<venue>` or the venue word). The venue's own names are the original account's: on an added account (`binance__a2`) a strategy conflicts when its files or its command line name that account, and a member without an exchange in the config always counts. The output lists every strategy it scanned. Tell the user which strategies conflict and stop them first if they agree.
- Exit codes (same for both): 0 done and verified (sub-minimum dust may remain — printed); 1 a step failed or something is left — incl. a cancel/close failure, a venue lib that could not list/cancel its conditional orders, an unverifiable result, or (stop) leftover schedule lines/processes/registry entries; 2 refused, or something could not be read before anything changed; 5 nothing changed (for `stop_strategy.py` the strategy still runs): ask the user the question it printed, then run it again with their `--share`. If `stop_strategy.py` had stopped the strategy before the position changed, it exits 1 and says so: ask, then run `close_symbol.py`; 3 (`stop_strategy.py` only) no schedule line, process or registry entry matched any name — nothing changed; if the user still wants the coin closed, run `close_symbol.py` instead; 4 no position on that side — nothing sent (for `stop_strategy.py`: stopped and verified, nothing to close).

**Hand-editing `portfolio_config.json`:** only the fields this manual or `references/lib.md` tells you to edit, and never in place — a file that is not valid JSON stops every order, exits included, and refuses every save. Write a copy, read it back, then swap it in:

```python
from lib.winreplace import atomic_replace, load_json
import json
path = 'manager/portfolio_config.json'
cfg = load_json(path)                  # read right before the edit
cfg['account_value'] = 25000           # the one field
with open(path + '.new', 'w') as f:
    json.dump(cfg, f, indent=2)
assert isinstance(load_json(path + '.new'), dict)
atomic_replace(path + '.new', path)
```

If `load_json` already fails, the file is broken: repair the syntax only, in the `.new` copy, and keep every field as it was. Never rebuild it from memory or from `amounts.ui.json`. If a field cannot be recovered, stop and tell the user.

**Changing `account_value` (capital):** only for a config that has never saved `amounts` (with `amounts`, capital is the user's 部位大小 on the page — see *Position sizing on the page*). Edit `portfolio_config.json["account_value"]` by hand (as above) — the ONLY way, and only when the user explicitly asks to change capital (never as a side effect of a weight update). Procedure: (1) the value is total account equity in the account currency (USD) — use the real figure, never a placeholder like 10000; (2) editing resizes every live position, so show the user the old → new value and get explicit confirmation BEFORE writing, same as `--apply`; (3) no restart needed — the reconciler re-reads the file on its next poll. `manager.py` never writes this field.

**Order-qty UNITS pitfall (measured live 2026-08, sCode 51008):** the order libs'
`place_market_order` / `close_position_partial` take **BASE-currency qty** (ETH, SOL…)
and convert to contracts internally. Never pass `format_qty`'s return onward — it is a
CONTRACT count, and re-converting divides by ctVal twice: invisible on SOL (ctVal=1),
10× oversized on ETH (ctVal=0.1). Use `format_qty` as the min-size gate only. Partial
reduces go through `close_position_partial`, not `close_position` (full close, no qty).

**OKX `get_positions()` pitfall:** OKX positions API returns `ctVal` as `None` for some instrument types. Do NOT compute notional as `pos * markPx * ctVal` — use the `notionalUsd` field directly instead. Zero notional causes the position to be ignored and reconciliation skipped.

**Account library — create `lib/account_{exchange}.py`:** To read equity/positions for an exchange, copy `lib/account_TEMPLATE.py` to `lib/account_{exchange}.py` and implement `get_equity(env)` and `get_positions(env)`. Position symbols follow the canonical dashless-uppercase contract (see `references/lib.md` § Exchange account libraries) — this also applies to a hand-wired reconciler `get_positions()`. Platform readers discover the file by its exact name — keep the naming convention. API keys go in `.env` (e.g. `OKX_API_KEY`, `OKX_SECRET_KEY`, `OKX_PASSPHRASE` — match the casing already used for that exchange's keys elsewhere in `.env`). Before writing, read the relevant skill reference under `skills/blave-quant/references/` for the correct balance and position endpoints.

**BingX is already wired — `lib/account_bingx.py` ships implemented, no template copy needed.** Covers the SWAP (perp/futures) account only, via `/openApi/swap/v3/user/balance` and `/openApi/swap/v2/user/positions`. BingX keeps fund/spot/swap as three separate accounts with no auto-transfer (see `skills/blave-quant/references/bingx-api-reference.md`) — if the user's capital is in the spot or fund account, `get_equity()` will under-report; extend it rather than writing a second file.

**`portfolio_config.json["messages"]`** — Telegram message templates for reconciler and watchdog. Keys: `order_error`, `watchdog_restart`. Placeholders: `{symbol}`, `{error}`, `{code}`. `order_error` is used only when the platform cannot send the notice (a machine with no event channel, or the row could not be written). `order_buy`, `order_sell`, `order_close_long` and `order_close_short` in an older config do nothing: a fill sends no message.

**Always start the reconciler via the watchdog wrapper**, not `reconciler.py` directly and never with `nohup &`. A `nohup &` process is not killed when the turn ends — it keeps running unsupervised: no heartbeat-driven restart, nothing wakes you when it dies, and neither the Stop button nor quitting the app reaches it; and a second reconciler started next turn trades against the first.

**If `state/reconciler_stopped.json` exists, do not start the reconciler at all** — not with `systemctl`, `nssm` or tmux — **and never delete that file yourself.** One exception: the restart after a workspace update (`references/updating.md` §2) still restarts a *running* reconciler, because the updated one reads the file and sends nothing — that restart is what replaces an old program that ignored it. The machine restarted and trading stays stopped until the user presses 啟動下單 (Start Trading) on the Auto trading page; while the file exists the reconciler skips every round and every `lib/order_*` call refuses the order with `guard.Halted` (`lib.guard.check_restart_stop`) — entries, closes, SL/TP alike, from the reconciler, TWAP/chase slices, Type B strategies and your own scripts; only cancels, leverage changes and a paper `reset_account` pass. The one exception is the platform's `close_all` command (the page's 暫停並關閉部位, Pause and Close Positions): it closes positions through a one-time pass handed to `manager/flatten.py`, and the machine stays stopped afterwards — running `flatten.py` yourself closes nothing. The stopped page has no close button: if the user wants to be flat before resuming, tell them to close positions at the exchange (啟動下單 resumes trading, it does not close). Type B runs are skipped by `manager/run_strategy.sh` (logged, exit 0, heartbeat untouched) and the healthcheck treats their stale runs as the pause. Known behaviour: a stop-loss/take-profit is refused too, so if the record lands between an `open_position` entry fill and its SL/TP (a window of seconds right after boot), that position has no stop until 啟動下單 — stops already resting on the exchange are unaffected. Tell the user to press 啟動下單 instead; do not retry or work around the refusal.

**Linux — check for the systemd unit FIRST, tmux only as fallback:**
```
systemctl is-active blave-agent-reconciler.service
```
- If the command reports `active` (or the unit file exists at all — check with
  `systemctl cat blave-agent-reconciler.service`), the reconciler is supervised by
  systemd. Control it ONLY through systemd:
  start/restart: `sudo -n systemctl restart blave-agent-reconciler.service`
  stop: `sudo -n systemctl stop blave-agent-reconciler.service`
  **Never** start a tmux session while the unit is active, and **never** assume
  `tmux kill-session` stopped trading on such a machine — the systemd daemon keeps
  placing orders, and a tmux daemon started alongside it doubles every order.
- Only when the unit file does not exist (older machines) use the tmux session:
```
tmux new-session -d -s reconciler 'cd $BLAVE_AGENT_HOME/workspace && bash manager/start_reconciler.sh'
```
(resolve `$BLAVE_AGENT_HOME` first — same env var as `references/deployment.md`'s cron entries; when unset the default is runtime-dependent — `/root/.openclaw` on old BlaveClaw machines, `/opt/blave-agent` on Blave Agent machines — resolve it per that doc's layout signal, never assume one path)
To check status: `tmux attach -t reconciler`. To stop: `tmux kill-session -t reconciler`.
Note: the systemd unit deliberately has no `[Install]` section — the reconciler must
NOT auto-start on reboot; the user re-enables trading explicitly after a reboot.

**Windows — NSSM service:**
```
nssm install blaveclaw-reconciler powershell.exe "-ExecutionPolicy Bypass -File %BLAVE_AGENT_HOME%\workspace\manager\start_reconciler_windows.ps1"
nssm set blaveclaw-reconciler AppDirectory %BLAVE_AGENT_HOME%\workspace
nssm set blaveclaw-reconciler Start SERVICE_DEMAND_START
nssm start blaveclaw-reconciler
```
(`%BLAVE_AGENT_HOME%` — resolve the actual env var on this machine before running these commands, don't type the literal placeholder; defaults to `C:\openclaw` if unset)
To check status: `nssm status blaveclaw-reconciler`. To stop: `nssm stop blaveclaw-reconciler`.
Note: `SERVICE_DEMAND_START` is required, never `SERVICE_AUTO_START` — same policy as the
Linux unit above: the reconciler must NOT auto-start on reboot; the user re-enables trading
explicitly. Crash recovery while the service is running is NSSM's AppExit restart, which is
independent of the start type.

**President (統一期貨) is hand-wired like Capital below** (`_president_get_positions` / `_president_place_order`, keyed by the strategy SYMBOL, lots, worker snapshot + Read-Your-Writes via `lib/order_president`'s send marker); a flip goes out as a close (`opencloseflag "1"`, the held contract) and — only once that close is confirmed filled and HALT is clear — an entry into the near month. Details: `references/president-broker.md`.

**Capital (群益) reconciler wiring is hand-wired in `manager/reconciler.py`, not auto-wired.**
`lib.venue_wiring` deliberately excludes `"capital"` (`auto_wire: False` in `lib/venue_traits.py`) because its data shape differs
from every crypto venue — LOTS not account-currency notional, `buy`/`sell` not `long`/`short`, and
the order alias (`TM0000`) differs from the resolved contract code every position/report actually
carries (`TM2608`). `get_positions()`/`place_order()` in `reconciler.py` each contain a capital-only
branch (`_hand_wired_routed()` — the TW broker the bind manifest `manager/credentials.ui.json` lists, else the one a
strategy routes to, so a 下單設定 emptied to close everything still reads that broker — / `venue_traits.has(exchange,
'hand_wired')`, dispatched through `_HAND_WIRED`) that:
- reads `lib.account_capital.get_positions()` — already lots, `buy`/`sell` — and translates
  `buy`→`long` / `sell`→`short`, size unchanged (**lots, not TWD notional** — see *`amounts`
  semantics* below)
- round-half-up's the target/actual lot diff to a whole lot (`math.floor(raw_lots + 0.5)`, not
  Python's `round()` — that does banker's rounding, which rounds a `0.5` tie down; a diff below
  0.5 lot rounds to 0 and places nothing. reconcile()'s account-currency gate — per symbol,
  `max(THRESHOLD, that instrument's venue minimum)` on ENTRY legs and `max(THRESHOLD, half a
  lot)` on REDUCE legs, see `_symbol_threshold` — is crypto-notional scale and meaningless at lot count, so `lib.portfolio.compute_diff` skips it
  entirely for `futures_contracts` rows; this round-half-up is the only gate on capital) and calls
  `lib.order_capital.place_futures_market_order()` with the near-month alias
  (`TX00`/`MTX00`/`TM0000`)
- receives a diff that is already whole lots: `lib.portfolio.aggregate_portfolio` rounds every
  native-unit row's NETTED target half-up (all strategies on the key summed first, then
  rounded once — two strategies at 0.3 lot are 1 lot, not 0 + 0), so a whole-lot position
  diffs to a whole number. Rounding only the diff bought 1 lot on a 0.5 target, read -0.5
  the next round and sold it back — a round trip every round. The diff rounding above is
  then an identity, kept for hand-written `place_order_fn` callers
- is scoped to `asset_specs[strategy]["type"] == "futures_contracts"` only — a capital strategy
  configured as `"tw_stock"` (securities) raises loudly; TW stocks are never auto-traded, so that path will not be wired

Every other machine (crypto exchanges — the overwhelming majority of the fleet) falls straight
through to the existing auto-wire (`auto_get_positions()` / `lib.execute.dispatch_order`),
untouched — the capital branches only activate when `portfolio_config.json["exchanges"]` actually
routes a strategy to `"capital"`.

`contract_value` and the alias↔resolved-contract-prefix mapping (`TX00`→`TX`/200,
`MTX00`→`MTX`/50, `TM0000`→`TM`/10) are a fixed table in `reconciler.py`
(`_CAPITAL_FUTURES_SPEC`), not user config — only the `TM0000`→`TM2608` prefix is live-verified
(2026-08-14); confirm `TX00`/`MTX00` on the first live TXF/MXF order and update the comment.
`contract_value` in that table is no longer read by any code path (see *`amounts` semantics*
below) — kept only as a documentation mirror of `capital-broker.md` Step 8's `asset_specs`.

**`asset_specs[strategy]["type"]` — the unit a symbol is reconciled in.** Three values
(`lib/portfolio.py`: `asset_type` / `native_units`):
- `notional` — the default when the key is absent (every existing crypto config): `amounts` is
  account currency, `actual` is size × mark. The mark moves `actual`, so this path carries the
  drift band below.
- `futures_contracts` — lots (capital TW futures): `amounts` IS a lot count, no price anywhere in
  the chain (state.json `position` × `amounts[strategy]` = target lots; `_capital_get_positions()`
  reads lots; `_capital_place_order()` diffs lots).
- `shares` — a share count (TW whole/odd lots, US equities): `amounts` IS shares, `actual` is
  shares held, diffs are shares. **Type and `compute_diff` routing only for now** — no broker
  order path ships for it; a `shares` row reaching a crypto auto-wire is refused loudly.

The paper venue trades both native types as lots too (`lib/order_paper.place_contract_market_order`
via `lib/venue_wiring._paper_contract_order`): round-half-up to a whole lot, under half a lot
places nothing, reduce legs cap at the held lots, PnL = lots × `contract_value` × Δprice, and the
account row comes back with `unit: "contracts"` and `size` in lots — so a paper TXF position
never drifts with the index, and a removed strategy's close-on-removal is judged in lots in both
account-read and `self_ledger` mode (the book row inherits the venue read's unit). A hand-wired
venue (群益, 統一) reports no unit: there the book row takes the book's venue instead, so
`native_units` judges the same close-on-removal in lots by trait and it goes out as the venue's
close leg (verified on 統一 2026-10-08, 1 lot TMF; gate: `check_capital_ledger_paths` Z). Leverage on
paper counts lots × `margin` (TAIFEX initial margin) separately from notional positions, and at
1× — the margin must be covered by equity, as at a broker (notional keeps its 10×).
`contract_value` and `margin` must be in the spec (the platform writes TXF/MXF/TMF specs with
both); a spec missing either is refused as an order error, never valued at a guess. A notional
paper position opened before the spec existed is closed whole by the first reduce leg.

Principle: **reconcile in the market's native unit; convert money to quantity once, at entry.**
`futures_contracts` and `shares` never see the account-currency gates or the drift band; a new
market gets a native-unit type, never another notional path — the notional path is what
`self_ledger`'s quantity book exists to replace.

`strategy_amounts()` returns `portfolio_config.json["amounts"]` verbatim; the type above is what
the number means.

**Execution contract — `portfolio_config.json["contracts"]` (TXF / MXF / TMF).** The three index
futures run on one series (`lib/data.fetch_twfutures_ohlcv` maps MXF/TMF to TXF bars), so a
TXF-family strategy's `SYMBOL` only picks the contract it trades. `"contracts": {"txf_trend": "TMF"}`
trades that strategy as TMF without touching the strategy: same signal, no new backtest, no new
version. `lib/portfolio.execution_symbol(name, symbol, config)` is the one strategy→book-key mapping
(aggregate, `_strategy_key`, `removed_asset_specs`); a non-family symbol or a value outside the
three is ignored. Rules:
- Written only by the 下單設定 save (runtime `_cmd_amounts`, together with `amounts` in one atomic
  save — the lot count means nothing without its contract) and UI-authoritative like `amounts`:
  `manager/amounts.ui.json` carries its own `contracts` and wins. **Never edit it by hand** — a
  wrong contract is a 4×–20× exposure error. A mirror WITHOUT the key keeps the config's (an older
  runtime's mirror); only entries that differ from `SYMBOL` are stored.
- `amounts` stays lots of the contract traded (1 TXF = 4 MXF = 20 TMF in exposure). The page
  converts when the user switches; the machine stores what it is sent.
- Switching while holding = a rollover the reconciler does by itself: the old contract's net
  target drops by this strategy's share (other strategies on it keep theirs — a close only when the
  net target reaches 0), the new contract gets the strategy's lots. Reduces run before entries.
  The save records the rollover in `state/contract_rollover.json` (`{strategy: {from, to, at}}`,
  runtime-written; never edit it): **only that record's NEW contract gets no entry while its OLD
  contract still has something to close** — more than its target, or any of it on the other side
  (a flip) — judged off the book at the round's start BEFORE the signal-gate / pending filters, so
  an old contract held as is (another strategy on it waits, a NaN signal) keeps the new one waiting
  too. Every other contract and strategy trades as usual. A record is finished when this round's
  config already trades the strategy where `to` says (a round that read the config before the save
  never finishes it), the old contract has nothing left to close, it is not in the seed's
  `pending`, and the book is not waiting on its baseline; the lib then writes the record's `id` to
  `state/contract_rollover_done.json` (`contract_rollover_done` in `state/audit.jsonl`) — one writer
  per file, the runtime never touches the done file and the lib never rewrites the records. While
  it waits: `entry_held_rollover` lines, and `last_reconcile.json` carries `rollovers: [{strategy,
  from, to, since, state: closing|waiting_gate|waiting_pending}]`. Record rules: a second switch
  while open keeps `from` and moves `to`; switching back to `from` drops it; an unchanged save
  leaves it; unpicking keeps it with `to: null` (nothing to open, still closing) — and unpicking a
  strategy that traded an override records `{from: that contract, to: null}` — so re-picking and
  switching starts from where the lots are; it survives restarts (state file, re-judged every
  round). An unreadable record or done file: the lib holds every family entry while any family
  contract has something to close, and the runtime refuses a save that would change a record
  (`CONTRACT_RECORD_UNREADABLE`; an amount-0 save still goes through).
- HALT and a rollover: HALT sends nothing, so neither contract trades while it is on — not the
  rollover, not any strategy's exit. The snapshot counts each open rollover's strategy on its OLD
  contract (its amount × position valued over cv_to / cv_from, at least 1 lot per strategy when
  non-zero; each key summed, then whole lots, the old contract's target kept between its normal
  target and its book), so the orders it lists are the ones 啟動下單 would send. `rollovers[].state`
  reads `halted`; 啟動下單 lifts HALT and the rollover runs close-first. If the old contract expires
  while halted it settles at the final settlement price (`settle_expired_months` still runs in a
  halted round — only sends stop), and the new contract waits for 啟動下單. A start that keeps HALT (restart_reconciler,
  boot) behaves the same. An unreadable record holds every family leg under HALT and shows
  `state: record_unreadable`. An unpicked rollover (`to` null) is a plain close.
- A switch on settlement day closes nothing at market for the expiring month: that row settles
  at the final settlement price (`settle_expired_months`), and the new contract's entry waits
  until the old book row is gone.
- The close of the contract switched away from is valued with that contract's own
  `contract_value` (`TXF_FAMILY_CONTRACT_VALUE`), not the strategy's new spec — paper refuses a
  fill whose value differs from the held one. Paper prices TMF/MXF off the TXF 1m series.
- A switch keeps the exposure: the new lots must be what some exposure behind the old lots
  converts to (half-up, at least 1 lot) — else `CONTRACT_EXPOSURE_MISMATCH`. Switching and resizing
  are two saves.
- The save is refused (nothing written) with `CONTRACT_NEEDS_UPDATE` (any change needs a running
  reconciler whose `last_reconcile.json` has `caps: ["contract_override"]`, or a reconciler PROVABLY
  absent — `command_listener.reconciler_absent`: no `manager/reconciler.py` in the process list,
  `state/reconciler.pid`'s lock free, no fresh `state/execution/hold`; desktop: the daemon's
  supervisor idle — with the lib on disk carrying the marker; a stale heartbeat whose process may
  still be there is refused, and every start the runtime makes refuses while a funded switch is in
  force and the lib on disk lacks the marker; a funded switch already in force is refused only on positive
  evidence of old code), `CONTRACT_EXPOSURE_MISMATCH`, `CONTRACT_HALTED` (HALT set and the code
  that trades cannot freeze a rollover — an older lib), `CONTRACT_GATED` (a strategy on either contract waits for a new
  signal), `CONTRACT_PARKED` (統一 / 群益 / 永豐 / 富邦 lots parked on either contract, or a park file unreadable; when all that is
  parked is the `rest` of a close booked in part, `CONTRACT_HALTED`: only 啟動下單 ends it) —
  the last three whenever the new amount is above 0 —, `NOT_TXF_FAMILY`, `CONTRACT_TYPE`
  (Type B/C), `BAD_CONTRACT`.
  A `CONTRACT_PARKED` that waiting does not end: the park file's name says whose it is
  (`state/president_pending_sent.json` 統一, `capital_…` 群益, `sinopac_…` 永豐, `fubon_…` 富邦, each with its
  `.unsaved` side file). If that broker is not in the `ids` of `manager/credentials.ui.json`, the
  file is left from a broker that is no longer connected (an older page's disconnect, or another
  venue bound over it); the reconciler only settles the parked rows of the broker it reads, so this
  one stays. Both ways out start with the user connecting that broker again (AGENTS.md § Broker
  Onboarding; it replaces a broker connected now and pauses trading). Then either the reconciler
  settles the row on its next account read — after a disconnect it stays stopped until the user
  presses 啟動下單 — or the user disconnects that broker again on the 自動下單 page (desktop 0.1.48
  or later, or the web), which deletes the file and empties the bot's book for that broker. The
  second way is only for a broker that is not in `ids`: for one that is, never suggest unbinding
  to get past a parked row. Never delete the file yourself.

**Drift band (`notional` rows, `self_ledger` off).** Target is a fixed notional and `actual` is
size × mark, so a held position reads as a gap every heartbeat and the reconciler trades the
unrealised P&L — measured 2026-09-21 (uid 29026, 20,000 paper, signal unchanged): 34 fills in
4h44m, 0 with the book on. `lib/portfolio.compute_diff` therefore also gates a SAME-SIDE
adjustment at `max(5%, min(2 × 30-day daily σ, 20%)) × |target|` (`drift_band`; σ from
`lib/data.fetch_kline` 1d bars with today's forming bar dropped, cached one day in
`state/drift_band.json`, the 5% floor alone when it cannot be had). It never applies to a whole-position close — target flat, strategy
removed, or a flip's close leg — nor to native-unit rows. Two things to tell a user on this
path: the position may sit up to the band away from its target, and a same-side signal change
smaller than the band (a vol-scaled 1.0 → 1.03) is indistinguishable from drift and is also left
alone. The snapshot's `gates` row carries `band_usd` when it applied (`usd` already includes it).
Gate: `tests/check_drift_band.py`.

This was a same-day refactor away from a lots→TWD-notional→lots round trip (aggregate at save
time, convert back at order time) that priced BOTH conversions off `_txf_index_price()` — a ~1min
TXF close fetched fresh each time. Because the state.json snapshot and the reconciler poll happen
at different instants, the two price reads rarely matched, so the round trip introduced spurious
rounding drift with no economic meaning: a strategy with a constant signal (e.g.
`tmf_always_hold`, always emits `position=1`) should store exactly 1 lot forever, but the old path
could round it to 0 or 2 lots depending purely on how much the index moved between save and
execution. Storing/comparing lots directly removes the round trip and the drift with it —
`_txf_index_price()` no longer exists in `reconciler.py`.

**Consequence for `lib.portfolio.compute_diff`:** its `threshold` param (account-currency scale,
default 10) would otherwise swallow every capital order, since lot diffs are single/low-double
digits — `compute_diff` now skips `threshold` for any row where `asset_spec["type"] ==
"futures_contracts"` OR either side's `exchange == "capital"` (the latter covers a close-on-removal
row, which has no `asset_spec` because the strategy no longer appears in `target`).

**Consequence for `web/`:** the workspace's "交易所部位" (`buildPositionsSection` in
`agent/workspace.html`) renders target/actual/diff through `paintVenueMoney()` with a currency
suffix and a hardcoded `Math.abs(d) >= 10` highlight threshold — both currency-scale conventions.
For a capital-routed row this now displays a lot count formatted as money (e.g. "2 TWD" for 2
lots) and the order-eligible highlight no longer lines up with the real 0.5-lot gate. The 下單設定
amounts-input table (`pfClientTargets`, same file, lines ~3199-3339) was already updated same-day
to treat capital amounts as lots — this is the live-positions table's matching update, not yet
done; flagged for frontend-engineer.

**Capital (群益) broker exception:** NSSM services default to running as `LocalSystem`. Capital's
`SKCOM.dll` binds the certificate to the Windows identity that issued it (always `Administrator`
on Blave Agent machines — see `references/capital-broker.md` Step 2), so a service running as
`LocalSystem` fails `SKCenterLib_Login` with error 602 even though the cert is correctly installed.
If any portfolio in `portfolio_config.json["exchanges"]` uses `"capital"`, set the service identity
to Administrator before starting it:
```
nssm set blaveclaw-reconciler ObjectName .\Administrator "<Administrator password>"
```
Read the password from `C:\blave-agent\credentials\rdp_password.txt` on the machine itself
(`C:\openclaw\credentials\rdp_password.txt` on BlaveClaw machines; agent has local read access —
no need to ask the user, they'd only be repeating what's already on their own
「遠端桌面連線」dashboard card). Never change this password — the dashboard serves the
platform-stored copy, so a local reset locks the user out. No certificate export/import needed — this replaces the old
POC guidance about moving the cert to a different account store.

**After starting the reconciler, register it for health monitoring** — add to `state/deployments.json` (create the file if missing):
```json
{"reconciler": {"type": "daemon", "expect_every_minutes": 5,
                "registered_at": "<UTC now, %Y-%m-%dT%H:%M:%S>"}}
```
The reconciler touches `state/heartbeat/reconciler` on every poll loop. `manager/healthcheck.py` is not installed (`references/deployment.md` › Deployment Healthcheck), so a stale heartbeat alerts no one — never tell the user it does.

**Trace the full calculation chain before flagging an inconsistency.** If `state.json` shows a non-zero position but a field in `portfolio_config.json` (e.g. `weight=0`) seems contradictory, read `lib/portfolio.py` first. In a legacy config without `amounts`, `contribution = account_value * leverage * weight * position` — a zero weight zeroes out the contribution by design; with `amounts`, a strategy's size is its `amounts` entry. Do not report a bug until you have followed every variable through the aggregation logic.
