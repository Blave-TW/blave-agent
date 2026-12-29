# SinoPac (永豐期貨) Broker — Agent Reference

Use this document when a user asks to connect their SinoPac account to Blave Agent.

- **Blave never places TW stock orders — not automatically, not on request (Step 5).** Never
  hand-write Shioaji stock order calls either.
- **SinoPac futures (TXF / MXF / TMF) trade only after the user connects through the platform's
  connect page** (Step 3). Where that page does not list SinoPac yet, it is not open for this user:
  say so, never work around it with raw Shioaji calls or `.env` lines.
- **Credentials never pass through the chat** (Step 3). Never ask for, accept or write the API key,
  the secret, the national ID, the certificate password or the `.pfx`.
- **Never log in to SinoPac yourself** — no `sj.Shioaji().login(...)` in a script, not even in
  simulation mode. Every login uses one of the person's 5 connections (Limits), and Shioaji prints
  the national ID while it logs in (lesson 10).

---

## Supported Products

| Product | Symbol | Notes |
|---------|--------|-------|
| 台指期 TXF / 小台 MXF / 微台 TMF | `TXF` / `MXF` / `TMF` | 1 口 = 200 / 50 / 10 × index points (TWD). Market IOC through the worker (Order Placement). |
| 台灣股票 Stocks | `2330` | Never ordered by Blave (Step 5). `lib/` has no SinoPac stock path. |

---

## Field-Verified Lessons

### Live stock account, 2026-07, Shioaji 1.5.4

The odd-lot stock path these came from was removed from `lib/` (2026-11-17); lessons 1–3, 5 and 7
apply to any Shioaji order.

The first live Taiwan-stock deployment lost **three rounds of orders to silent rejections** —
Shioaji's `place_order` does not raise on rejection; a dead order just sits with status `Failed`
or never leaves `PendingSubmit`. Each lesson below cost a real debugging round:

1. **Live or simulation is a login setting** (the connect flow's switch now, `SINOPAC_LIVE` in
   `.env` back then), and a wrong one is silent. In simulation the connection
   runs in simulation mode against a fake account whose holdings have nothing to do with the
   user's real account (the simulation account showed 24 fake positions worth $24.4M while the
   real account was empty; sell orders bounced with 「集保賣出餘股數不足」 against holdings that
   didn't exist). Never diagnose position mismatches before confirming which mode you're in.
2. **The CA certificate is activated AFTER `login()`.** Live orders before activation fail with
   `CA not activated for: <person_id>`. The libs activate it at connect time and fail loudly, so
   this surfaces before the first order, not as a rejected order.
3. **Enums, never strings.** An order built with the bare string `"MKT"` was silently rejected — it
   never entered the broker's system and sat unnoticed for 13 hours. Use the `sj.StockPriceType`,
   `sj.StockOrderLot`, `sj.FuturesPriceType`, `sj.FuturesOCType` and `sj.TimeInForce` enums.
4. **Share counts under 1000 MUST be odd-lot orders.** A Common-lot (整股) order's `quantity` is
   in 張 (1000-share board lots); submitting a share count (e.g. 66 shares of 2303) as a
   Common-lot order silently vanishes (`order_lot=sj.StockOrderLot.Odd`).
5. **Always confirm against order status, never trust `place_order`'s return.** Poll until the
   order is acknowledged (`Submitted`/`Filled`); `Failed`/`Cancelled`/`Inactive` means rejected —
   read `status.msg`. All three incidents above would have been caught by this check.
6. **Warning-flagged stocks (警示股)** may require pre-funded settlement (「警示股預收條件」) —
   surface the status message to the user instead of retrying.
7. **Orders placed outside market hours rest as `PendingSubmit`/`PreSubmitted` until the next
   session.** That is not a rejection — report it honestly rather than resubmitting.

### Real futures account, 2026-11-15, Shioaji 1.7.11 (Linux x86_64, macOS arm64, Windows Server 2022 x64)

A read-only run on a real futures account (login, certificate, account reads, logout — no order):

8. **`login()` has no `fetch_contract` any more.** The signature is
   `login(api_key, secret_key, subscribe_trade=True, receive_window=30000, force_refresh=False)`.
   Old code passing `fetch_contract=True` breaks. Contracts load by themselves after login
   (lesson 17).
9. **The `.pfx` downloaded from the API key page activates directly** with
   `activate_ca(ca_path, ca_passwd, person_id)` on all three platforms (the desktop app's bundled
   Python 3.12 on macOS and Windows) — no SinoPac desktop software is needed. The certificate
   password was the national ID.
10. **Shioaji prints the national ID itself** — its session log line ("Session Property
    modification ok … /PYAPI/<ID>/") goes to stdout. Never paste raw Shioaji output into the chat or
    a report.
11. Account shapes: the login's futures account has `account_type` `F` and `signed=True` once the
    signing and simulation test passed (Step 2); `api.futopt_account` is the same account.
    `margin(account)` carries `equity`, `available_margin`, `risk_indicator`;
    `list_positions(account)` works; `get_ca_expiretime(person_id)` returns a datetime (the
    certificate's expiry); `usage()` returns `connections` / `bytes` / `limit_bytes` (one login =
    one connection).
12. **The Windows console is not UTF-8**: printing Chinese raised `UnicodeEncodeError`.
13. **A process that exits without `api.logout()` never exits** — Shioaji's session threads keep it
    alive. Log out in a `finally`, on signals and at shutdown.
14. Not measured on 11-15: any order (see lessons 15–16).

### Real futures orders, measured 2026-11-16 (M0-b, Linux x86_64, Shioaji 1.7.11, day session)

One TMF lot bought and closed with market IOC orders on a real account, run by the account owner:

15. **TAIFEX takes `MKT` + `IOC`.** `TMFK6` 1 lot market IOC buy → `OrderStatus.Filled`, deal 1;
    the market IOC sell that closed it → `Filled`, deal 1. The `MKP` + `IOC` fallback after a
    rejected `MKT` was not exercised.
16. **The position read lags the fill.** `list_positions` right after the buy was `Filled` still
    returned `[]`. Never read an empty position right after an order as flat: a fill is the order's
    deals, and a position read counts only once it started `ORDER_SETTLE_S` after the last send
    (`lib/sinopac_vault`, 20 s; lesson 22). The `[]` after the close was confirmed flat in the
    SinoPac app.
17. **Contracts load in the background after `login()`.** Calling `fetch_contracts()` then raised
    `ShioajiTimeoutError: exclusive access lost (concurrent API call started)` (twice; not caused by
    `subscribe_trade=True`). Never call it.
18. **Contracts v2.** `api.Contracts` and `api.Contracts.Futures.TMF` are deprecated, and
    `Contracts.status` does not exist at runtime although the type stubs list it. Use
    `api.contracts.futures("TMF")`: base objects with `code` and `delivery_date`. It raises until the
    background load is done, so poll it with a bounded wait. `api.contracts.info(base)` only when a
    base has no `delivery_date`.
19. **Month codes are root + month letter + last digit of the year** (`A` = January). The TMF list on
    11-16: `TMFK6` (delivers 11-18), `TMFL6`, `TMFA7`, `TMFC7`, `TMFF7`, `TMFI7`. `TMFR1` / `TMFR2` are
    continuous contracts and cannot be ordered.
20. **`sj.Order()` is deprecated: futures orders are `sj.FuturesOrder(action, price, quantity,
    price_type, time_in_force, octype, custom_field, account)`** (the keyword set read from the
    installed 1.7.11).
21. **`shioaji.log` appears in the working directory** and may carry the national ID (it was not
    read; the SDK's own session line on stdout does carry it). Never read or paste it. Importing `shioaji` alone creates it (reproduced on macOS
    11-16). `SJ_LOG_PATH` is the file the SDK opens instead: the null device leaves no file
    (macOS, import only — Linux, Windows and a logged-in session with it set are not measured), and
    a path it cannot open falls back to stdout.

### Real futures orders through Blave, measured 2026-11-23 (macOS arm64 desktop, Shioaji 1.7.11, day session)

One TMF lot bought and closed by the reconciler on a real account (the account owner pressed every
button; Blave takes no hand-typed order, so the buy was a strategy holding 1 lot, the close was
pause-and-close):

22. **Buy and close, each `MKT` + `IOC`, each sent once.** `TMF` 202612 1 lot new → `Filled` at
    36,760; the close → `Filled` at 36,748. Two sends, two fills, no resend; `MKT` was not refused, so
    the `MKP` fallback was not exercised. The position showed in the snapshot ≤ about 20 s after the
    buy's exchange time, and the flat book ≤ about 20 s after the close's — that includes the
    worker's own wait (the snapshot is held until `ORDER_SETTLE_S`, 20 s, after the send), so the
    real lag is not measured. `ORDER_SETTLE_S` stays 20 s (the runbook's 30 s is void). The second
    live entry (desktop on macOS, night session) timed it with a probe since removed: 3.2 s from the
    send to the position showing (n = 1; `ORDER_SETTLE_MEASURED_S`). `ORDER_SETTLE_S` (20 s) stays
    at least twice the largest sample.
23. **`update_status(account, trade=…)` is refused.** Every fill logged `ShioajiValueError: Cannot
    specify both account and trade`: 1.7.11 takes one or the other. The worker refreshes one order
    with `update_status(trade=trade)`.
24. **A wrong API secret is `BadRequestError`, not an auth error.** Login with a mistyped secret
    raised `BadRequestError: StatusCode: 400, Detail: key: <the API key> not match signature.` —
    read as `KEY`. The text carries the API key in full: every 永豐 error the worker writes (state
    files, its log, the order response) goes through `sinopac_worker._sanitize`, which masks the
    keys, the national ID and the futures account number.

How the libs answer these (tested with a faked SDK): `lib/order_sinopac.py` never logs in and never
imports `shioaji`; `lib/sinopac_worker.py` runs on 1.7.11 only (any other
version is refused before a login), logs in with `subscribe_trade=True` (the SDK default, passed
explicitly; order status is read by `update_status` polling, no order callback; `False` is not
measured), waits up to 60 s for the contract list
(a list still loading fails reads, not the login), orders through `sj.FuturesOrder` on a contracts v2
base, writes the last-order marker before every send and holds its own position reads until
`ORDER_SETTLE_S` after it, routes fds 1/2 through an ID mask (`sinopac_worker.quiet_sdk`), forces
`SJ_LOG_PATH` to the null device before every `shioaji` import, writes the console as UTF-8, and logs
out on exit, `SIGTERM` and `SIGBREAK`.

---

## Step 0 — Which account

- Futures account (期貨) → what Blave trades.
- Stock account (證券) → Blave never orders TW stocks (Step 5).
- Most users have both under one login; the API key decides which accounts it reaches (Step 1).

---

## Step 1 — API key and certificate (the user, on SinoPac's site)

All on one page: **https://www.sinotrade.com.tw/newweb/PythonAPIKey/** (SinoPac's website login).

1. Create an API key. Tick the **futures account** and **all four permissions**: 行情／資料, 帳務,
   交易, 正式環境. The Secret Key is shown only once — the user keeps it until the connect page asks
   for it.
2. No IP restriction on a desktop (a home IP changes, and the key then stops working). On a cloud
   machine only with a fixed IP.
3. On the same page, download the certificate (`.pfx`). Its password defaults to the national ID.

The old e-MANAGER developer center (`eservice.sinotrade.com.tw`) is not where keys are made any
more — never send the user there.

---

## Step 2 — Signing and the simulation test (once per person)

SinoPac lets an API key trade only after both:

1. **Signing**: the user signs the API terms at SinoPac's sign center — **futures are signed
   separately from stocks**. Signing must come before the test, or the test does not count.
2. **A simulation test report**: one login and one order in simulation mode, futures tested
   separately from stocks. Accepted **Mon–Fri 08:00–20:00 Taipei; 18:00–20:00 only from a Taiwan
   IP** (a cloud machine is outside Taiwan: 08:00–18:00 only). Review takes about 5 minutes; then
   the account reads `signed=True` (lesson 11).

The user signs; the platform's connect flow will run the simulation test for them. Never run it
yourself from the chat. `signed=False` means "not signed yet or still in review", never a wrong
password.

---

## Step 3 — Credentials reach the machine through the platform only

- The key, secret, certificate, certificate password and national ID go through the platform's
  encrypted connect page, never through the chat. A key pasted into the chat is refused
  (`lib/venue.py`).
- The connect page is the app's 連接帳戶 (desktop app, or the cloud machine's page in it). Where
  it does not list SinoPac yet, tell the user SinoPac futures are not open for them yet — never
  write `.env` lines for them.
- Never read, print or echo these values, and never open the `.pfx`.
- The values never sit in `.env`. The connect flow stores them like 統一's (`lib/sinopac_vault`):
  `.env` holds `vault:` placeholders under the locked names `sinopac_api_key`,
  `sinopac_secret_key`, `sinopac_ca_passwd`, `sinopac_person_id`, plus `sinopac_ca_path`.
  Never edit or add these lines: a `credentials` write of any `sinopac_*` line outside the connect
  flow is refused, plain values start no worker, and a `SINOPAC_LIVE` line is ignored — production
  is the connect flow's switch.

---

## Step 4 — Install

The platform installs the SDK, pinned: `pip install shioaji==1.7.11`. Never upgrade or reinstall it
yourself: the futures worker runs on 1.7.11 only.

---

## Step 5 — Wire into Portfolio

**TW stocks are never traded automatically and never ordered by you — on SinoPac or any other
broker.** Blave places orders only through strategies, and the reconciler does not take TW stocks:
never route a stock strategy to `"sinopac"`, and never write a script that places Shioaji stock
orders (the odd-lot path that once did is gone from `lib/`). A stock strategy going to a real
account: point the user to 策略組合 to see the strategy's holdings and place those orders themselves
in their broker's app.

**Futures are not routable yet:** do not route a futures strategy to `"sinopac"` until this
document says SinoPac futures are available.

---

## Trading Hours

| Market | Hours (Taipei) |
|--------|----------------|
| 台灣股票 | 09:00 – 13:30 (Mon–Fri) |
| 台指期 day session | 08:45 – 13:45 (Mon–Fri) |
| 台指期 night session | 15:00 – 05:00 (Mon–Fri) |

---

## Order Placement

### Stocks — not placed by the agent

See Step 5. `lib/order_sinopac.py` has no stock functions.

### Futures — through the lib

`place_futures_market_order(env, root, 'buy'|'sell', lots, intent)` and `close_position_partial`
in `lib/order_sinopac.py` (full API in `references/lib.md`), real-account runs 2026-11-23. A
workspace whose `lib/venue_traits.py` lacks `"futures"` for SinoPac refuses with
`code == "unverified"` and sends nothing (an older workspace: update it).

- Orders do not log in: they are request files for `lib/sinopac_worker.py`, the machine's one
  Shioaji login. The platform starts and stops it while SinoPac is bound (cloud:
  `blave-agent-sinopac.timer`; desktop: the app's daemon). **Never start the worker yourself** —
  each start is a real login.
  A cloud update restarts it (`manager/update_workspace.py`, at a safe moment) when a file it imports
  changes; the desktop app starts a fresh one after its own update.
- Market `IOC`, sent to a specific month (the held month for an add or a close, else the near
  month), never to `TXFR1`. `book_months=` (the months the bot's book holds; the reconciler and
  the close-all both send it) limits that to the bot's own months: a month the user opened in the SinoPac
  app is never closed, added to or opened into, and an entry is refused while the user holds the
  near month itself. A `MKT` order the broker rejects with no fill is sent once more as
  `MKP` + `IOC`; nothing else is retried.
- An order inside `ORDER_SETTLE_S` of the previous send, with too little time left to wait it out,
  raises `SnapshotNotSettled` and sends nothing (lesson 16) — try again next round, never resend
  in a loop.
- Nothing goes out while the machine is paused (`state/HALT`) or stopped after a restart, except
  the user's own close. Entries wait outside the regular session and while this machine's clock is
  off (`lib/tw_clock`); closes are not held by that gate.
- A worker login that got no answer (timeout, connection, network down, SinoPac maintenance, 451)
  is retried by itself and never stops: 1, 2, 4, 8 and 10 minutes apart, then every 30 minutes, at
  least 10 minutes after a 451; a worker restarted after a crash waits the same spacing. Trading on
  SinoPac skips those rounds, and the user is told 25 minutes in, at
  30 minutes, then every 2 hours. Any other failed login (key, certificate, not signed, no futures account)
  stops SinoPac only — no HALT — and the user is told once; only the user's
  confirmed login on the platform restarts it.
- A session that goes after a good login logs in again by itself: an expired token at once (the
  token lasts about a day and SinoPac does not renew it), the connection not re-established within
  2 minutes, any other read failing for 30 minutes (SinoPac's maintenance, taken as 05:00–06:00 Taiwan
  time each day — measured on one night, to be confirmed with SinoPac). The worker
  restarts and logs in on the same spacing as above. While SinoPac is in maintenance or reconnecting,
  trading on it skips those rounds without pausing the machine, and the user is told 25 minutes into
  the outage, at 30 minutes, then every 2 hours — re-logins do not restart that clock. An order
  meanwhile is refused with the error — nothing is sent. After every login the account is shown again only
  once two reads 30 seconds apart agree. Do not restart the worker by hand for this.
- No broker-side stop or take-profit: Shioaji's touch-price order runs in the client process, so
  `place_stop_order` refuses. No limit layer: a chase setting degrades to market, loudly.
- Outcomes: `'filled'` (book `fill_qty`, never a later position read), `'sent'` (no fill seen in
  time — never resend), `OrderNotConfirmed` (may have filled — never resend; from
  `close_position_partial` it comes back as status `'unknown'`). The reconciler parks `'sent'` and
  unknown sends and settles them from a later position read; you never do this by hand. An entry SinoPac never
  answered, or reported only in part without ending it, holds the symbol's entries 16 minutes from its send, through a pause and a start too, unless the account shows it filled; closes go on. A close SinoPac never
  answered, or reported only in part without ending it, holds the next automatic close 2 minutes (plus the 20 s a position read may lag):
  a fill in that time is booked and nothing is sent again, and with none the signal sends what is left. One it took and reported
  nothing of holds it 16 minutes. The 2 minutes are the same on all four Taiwan futures brokers. The user's own close is not held by the 2 minutes
  once a read shows the account unmoved. A close after Start Trading waits for an account read begun since the start, at most 3 minutes
  (`references/manager.md`). A close three reads
  do not explain trips HALT, and the lots its month did move by are booked as that close (never past flat; months the
  bot's book does not hold are left out as the user's). What that close still lacks stays parked while trading is
  paused, and is booked if the account then moves by exactly that. A move that an entry and a close parked together
  add up to is read as one of them filled in part: the same HALT, the move is booked, and what is left of both is still
  waited for. An order left without a result after such a pause is released as `unsure`, never as not filled. While a
  close is parked, flatten sends no second one: sent before the open, until that open plus 20 s (an
  `order_errors` row, reason `queued`, with `open` and `until`; reason `ended` when the parked one
  is over with no fill, `no_record` when the park record is unreadable); in session, until the reconciler has
  read the account after it and seen it unmoved, one minute at most (reason `snapshot_lag`); with the park record
  unreadable, 16 minutes after that send at most (reason `queued` with `until`).
- SinoPac documents no "market closed" code. A refusal SinoPac itself gave to an order that was
  sent, while the weekly session table says the market is shut, raises `SessionClosed` with
  `from_broker` True (its message is SinoPac's own text); the close-all page shows it as closed
  market.
  The worker's own refusals (nothing to close, expired, paused) are never read that way, and read
  "not sent by Blave", never "SinoPac refused".

---

## Account reads

`lib/account_sinopac.py` reads the worker's snapshot (`state/sinopac_account.json`) and
never logs in: equity (`margin().equity`, TWD), positions in lots per root with their month, the
broker's listed months. There is **no `get_flows`**: Shioaji has no deposit / withdrawal history
query (`margin()` carries only the day's total), so the platform flags an equity jump as 資金異動,
as for 群益 and 統一. Position reads raise `SnapshotLag` while the snapshot's read started less than
`ORDER_SETTLE_S` after this machine's last send (lesson 16): the position is unknown, not flat.

The worker reads on a schedule, not every minute: 永豐 closes the API of an account with more than
1,000 account queries (`margin`, `list_positions`) in a day (the broker's rule, 12-19; not in the
published limits below). In session it reads positions every 5 minutes while anything is held,
parked or just sent (15 minutes otherwise) and margin every 15 (30) minutes; one read when a held close's 2 (or 16) minutes are over, one read 20 s after
every send; one before each session (its login) and one after the day close and at 06:30 after the
night close. Outside trading windows it is logged out and the snapshot carries the last read
(`maintenance: closed`). Every call is counted per Taipei day (`state/sinopac_query_count.json`, the
snapshot's `queries`): at 700 the reads slow to every 15 minutes, at 900 they stop (the reads a close needs go on, to 1,000) and new entries
are refused (closes still go), from 990 only a close's own reads are made, at 1,000 nothing is
called: no close goes until the next Taipei day. A close whose result is not in by then (`order_errors` row, kind `close_quota_out`, with
`lots` and `park_id`; once a day for each, none while trading is paused or for a close the user pressed) is not looked up or sent again before midnight Taiwan time: the user
checks the order in the SinoPac app and, if it did not fill, closes those lots there before midnight. After midnight a read begun 20 s
or more into the day settles it: closed by then, nothing is sent; still open, the signal sends it again. Do not send that close yourself meanwhile.

---

## Quote feed

On a live (not simulation) account the worker's own login also feeds the live tick of intraday TXF / MXF / TMF
strategies (`lib/sinopac_quote.py`; how a tick uses it: `references/twfutures.md` › *Live 1-minute tail*). It
writes `state/sinopac_bars_TXF_1m.json`, the same snapshot contract as 統一's and 群益's. Never start, poll or
re-subscribe it yourself, and never add another quote login: every Shioaji client of the national id counts
against the 5 connections.

- A new feed on every day / night window login (none for the post-close read window); the logout waits until the
  session's closing bar is out (≤ 30 s past 13:45 / 05:00).
- One Tick subscription (v1) to the TXF **month contract** the series is on (`president_contracts.series_contract`),
  never `TXFR1`: R1 flips months at 13:31 on settlement day, the series at 15:00. The next month is subscribed at
  14:30 on settlement day. Trial-match ticks (`simtrade`) never count.
- One `kbars` call after each subscription or gap fills it (the first one the rolling window, 2 calendar days);
  never a poll. Each kind is capped per Taipei day in `state/sinopac_quote_calls.json` (kbars 10, subscribe 12,
  unsubscribe 12); a cap reached means no call, not a retry. `kbars` waits for a pending order request.
- Bars follow the Blave series' own convention (the api builds it from the same SDK): labelled by the minute's
  END; a trade in the closing minute (13:45, 05:00, and 13:30 on the contract's settlement day) belongs to the
  bar that ends at the bell; the minute in progress when the subscription starts comes from `kbars`, never from
  half its ticks.
- The snapshot is `ok` only while its rows have no hole. Not `ok`: the window or a gap not filled yet
  (`QUOTE_BACKFILL`), no trade for 3 minutes in a trading minute (`QUOTE_SILENT`), account reads failing or the
  session down (`QUOTE_SESSION`), a dropped tick or a day-session minute the ticks skipped, a subscribe or kbars
  error. A subscribe refused for no quote right is `QUOTE_NOT_ENABLED` (setup: the user's rep enables it), never
  retried that login. A `kbars` answer missing a minute a
  trade was seen in is not a fill. A gap that cannot be filled drops every row before it. A tick that reads a
  snapshot that is not `ok` uses the Blave series alone.
- A subscription that brought trades and then went quiet is re-subscribed at once, then after 6, 15, 30 and 60
  minutes (a trade resets the spacing); one that never brought a trade (a holiday) is left alone.
- Unmeasured on a real account: whether `subscribe` / `kbars` take the contracts v2 base, the tick's `code` for a
  month contract, how soon `kbars` returns a minute that just closed, and whether 永豐 counts subscriptions
  against the daily limit.

---

## Limits (shared by every connection of one national ID)

| Item | Limit |
|------|-------|
| Connections | 5 — every `login()` is one |
| Logins | 1000 per day |
| Subscriptions | 200 |
| Market data queries (snapshots / ticks / kbars …) | 50 per 10 s; intraday at most 10 `ticks` and 270 `kbars` |
| Account queries (`margin`, `list_positions` …) | 25 per 5 s |
| Order calls (`place_order`, `update_status`, `cancel_order` …) | 250 per 10 s |
| Daily traffic (futures) | 500 MB with no API fill in 30 days; 2 GB for 1–1000 TXF or 4000 MXF lots; 10 GB above; resets 08:00 on trading days |
| Over a limit | traffic: market queries return empty; rate: blocked for one minute; repeated or under load: the IP and the ID may be suspended — retrying `login()` meanwhile does not lift it and may extend it |
| Clock | `login(receive_window=30000)`: a clock off by more than 30 s fails the login |

Sources: https://sinotrade.github.io/tutor/limit/ and https://sinotrade.github.io/zh/tutor/limit/

**Notes:**
- A failed login is never retried in a loop (the suspension above): the worker retries only a login
  that got no answer, spaced out to every 30 minutes (Order Placement); anything else stops it.
- `TXFR1` always points to the near month; Shioaji flips it to the next month at 13:31 on
  settlement day, while the backtest series (`fetch_twfutures_ohlcv`) stays on the expiring month
  until the 15:00 session.
- System clock must be accurate — NTP sync fixes login timeouts.

---

## Verification Checklist for Agent

There is nothing to verify by logging in yourself. Once the user has connected on the platform:
1. Read the account through `lib/account_sinopac.py` (equity, positions) — no login.
2. A read error saying the login is being retried: it retries by itself — wait, never start the
   worker. Not running, stale or stopped: tell the user to confirm the login on
   the platform. Never start the worker.
3. TW stock orders are never placed by Blave (Step 5).
