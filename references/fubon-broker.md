# Fubon (富邦期貨) Broker — Agent Reference

Use this document when a user asks to connect their Fubon futures account to Blave Agent.

**Status: open.** Desktop app, market orders, TXF / MXF / TMF. If a call still answers `code == "unverified"`, this version is
older: tell the user to update the app, and stop there. Never work around it with raw `fubon_neo` calls or `.env` lines.

- **Desktop app only** (Mac and Windows). Fubon takes connections from Taiwan IP addresses only, so a cloud machine cannot
  connect, nor can the user's computer abroad or behind a VPN. A strategy whose 下單設定 route is Fubon stays on this computer (`references/cloud-handoff.md`).
- **Futures only** (TXF / MXF / TMF). Blave never orders TW stocks.
- **Credentials never pass through the chat.** Never ask for, accept or write the API key, the national ID, the
  certificate password or the certificate file.
- **Never log in to Fubon yourself**: no `fubon_neo` import in a script. How many failed logins lock an account is not
  published.
- **Never remove the plain file named `log` at the workspace root**: `lib/fubon_worker.py` keeps it there so the SDK
  writes no log of its own. Never read or delete a folder of that name either; the app offers that step to the user.

---

## Supported Products

| Product | Symbol | Notes |
|---------|--------|-------|
| 台指期 TXF / 小台 MXF / 微台 TMF | `TXF` / `MXF` / `TMF` | 1 口 = 200 / 50 / 10 × index points (TWD). Market IOC through the worker. At most 10 lots in one order in the day session, 5 at night; Blave splits a larger one over rounds. |

**No stop orders at Fubon.** A strategy's stop is checked only when the strategy runs. It does nothing while the computer sleeps,
Blave is closed or trading is paused, and the position stays open. Say so before a strategy goes on Fubon and whenever the user
asks about stops, in their language: 「Blave 還不能在富邦掛停損單。電腦開著、Blave 在跑，策略的停損才會執行。」 / "Blave can't place stop
orders at Fubon yet. A strategy's stop runs only while the computer is on and Blave is running." Never say a stop is at Fubon.

---

## Step 1 — API key and certificate (the user, on Fubon's site)

All on `https://www.fbs.com.tw/TradeAPI/docs/key`: apply for the web certificate, export it (`.pfx` or `.p12`, the same format), create an API key.
The futures API statement is signed in the 富邦e點通 app: 交易功能 › 期權 › 線上簽署 › API 下單. It starts as 待審 (in review)
and works once it says 生效 (active); Fubon does not publish how long the review takes. Leave the key's IP
restriction blank: with one set, the key stops working when a home IP changes.

First time only: after signing, the user logs in once with Fubon's own test tool (Windows only). Access opens by 9:00
the next day. Their Fubon password goes into Fubon's tool only, never into Blave or the chat.

---

## Step 2 — The app's connect flow

Every step is the app's own command (`runtime/fubon_local.py`), pressed by the user. You run none of them.

1. The form: API key, national ID, certificate password (empty = the national ID), the `.pfx` / `.p12`. The certificate is opened
   on this computer first; one that does not open stores nothing and logs in nowhere.
2. The app installs the pinned SDK (`fubon-neo==2.5.0`). Never upgrade or reinstall it: the worker runs on that version
   alone.
3. 確認登入: one login and one account read. When it passes, the app goes straight on to start the worker.

`.env` holds stand-ins only, under `fubon_api_key`, `fubon_ca_password`, `fubon_person_id`, plus `fubon_ca_path`. Never edit
or add these lines: a `credentials` write of any `fubon_*` line is refused.

Progress is in `state/fubon_connect.json` (`setup`, `cert`, `probe`, `worker`). What `probe.state` means:

| `probe.state` | Meaning | What the user does |
|---|---|---|
| `ok` | logged in, one futures account read | nothing |
| `no_futures` | the login has no futures account | open one at Fubon, or use the key of the ID that has it |
| `multi_account` | more than one futures account | not supported yet |
| `not_signed` | the API statement is not signed, or signed and not active yet | look at API 下單 in 富邦e點通 (path in Step 1). 待審: wait. 生效: confirm the login again. Not signed: sign it there |
| `no_key` | Fubon finds no such API key | check the key at Fubon, or create one, then replace it in the app |
| `tested` | Fubon says the connection test passed and access opens the next day | confirm the login again the next day |
| `sdk_log` | a folder named `log` is at the workspace root | the app's own button removes it |
| `version` | another SDK version is installed | run the install step again in the app |
| `timeout` / `read` | no answer, or the account could not be read | try again later |
| `not_open` | Fubon is not open in this version | wait for an update |
| `no_credentials` | the app has not handed the credentials over | connect again in the app |
| `disk` | a file could not be written | free disk space |
| `unknown` | Fubon refused with a message Blave does not know | check the key and certificate, then confirm the login again |

---

## Orders

`place_futures_market_order(env, root, 'buy'|'sell', lots, intent, book_months=)` and `close_position_partial` in
`lib/order_fubon.py`. Orders are request files for `lib/fubon_worker.py`, the machine's one login; the app starts and
stops it. **Never start the worker yourself**: each start is a real login.

- The worker checks the pause, the restart stop, the account's own hold and the session before it reads the account and
  again right before it sends.
- Months, as with SinoPac: only the months the bot's book holds. A month the user opened in Fubon's app is never closed,
  added to or opened into. An entry is also refused while the account's net in that month is the other way.
- Open and close are always named (`New` / `Close`), never left to the broker.
- Fubon's position row has two lot counts. The real lots lie between them, so a close is cut to the smaller one right
  before it goes and `lots` in the answer says what went. More to close than held is no count: the account is not read.
- `CloseRefused`: the position is gone, is the other way round, or none of it can be closed (the user's own close may be
  resting). Nothing was sent. Relay its words and ask the user to look in Fubon's app; do not send it another way.
- `'filled'`: book `fill_qty`. With `broker_status` `'unknown'` or a number, the rest of the order may still have filled.
  `'sent'`: no fill seen, never resend. `OrderNotConfirmed`: may have filled, never resend.
- An order inside `ORDER_SETTLE_S` (20 s) of the previous send raises `SnapshotNotSettled` and sends nothing: try again
  next round, never in a loop.
- Market orders only: `place_stop_order` refuses, and with a limit-chase setting an entry is still one market order.
- A login that got no answer is retried by itself: 1, 2, 4, 8 and 10 minutes apart, then every 30 minutes. Any other failed
  login stops Fubon only, and the user is told once; only their confirmed login in the app restarts it. One exception:
  a message Blave does not know, on credentials that have logged in before, is tried twice more first.

### How the reconciler and 全部平倉 use it

`manager/reconciler.py`'s 富邦 block, `manager/flatten.py`, parked sends in `state/fubon_pending_sent.json` (never edit or
delete it). As with SinoPac, except:

- **One order holds `max_lots()` at most** (10 in the day session, 5 at night or on a clock not checked). A round sends that
  many and the next rounds the rest; a flip's entry waits for the last of the close. 全部平倉 sends one order after
  another, each filled whole before the next, stops at the first that is not, and says how many lots are left.
- **An entry of unknown outcome** holds the symbol's entries 16 minutes, whatever the account shows meanwhile, unless the
  account shows it filled.
- **A close never answered, reported only in part, or with an order number and an end that could not be read (the line dropped, or `broker_status` is `unknown`)**, holds the next automatic close 2 minutes (plus the 20 s a position read may
  lag), as on the other brokers. With no fill by then, what is left is sent again. The user's own close goes once a read shows the account
  unmoved, unless lots of theirs are in that month.
- **A close Fubon took and reported nothing of** holds the next close only until a read shows the account unmoved (20 s or more), so a stop is
  not late by 16 minutes. Each stays parked for 16 minutes of its own, on a flat account too; when one of several with as many
  lots fills, the first sent is booked, so what is left waits the longest. With lots of the user's own in that month it holds the
  full 16 minutes: a second fill would be theirs.
- **Before the open** (08:30–08:45, 14:50–15:00) the bot's own close waits for the open. One the user presses is sent at once; a
  refusal is told as a shut market.
- **What a lost order did** is read from Fubon's order list by the order's own numbers once the login is back
  (`state/fubon_sent.json`; never edit or delete it). A list that does not read is not an order that is not in it: that one
  stays parked. After 16 minutes without a result the user is told once, and the symbol's entries and closes stay on hold.
- An order that ended without a whole fill (`broker_status` `Cancelled` / `Failed`) holds nothing and writes no row.

### Error codes

Measured on Fubon's test environment, 2026-12-23. None of these refusals has been seen on a real account.

| Code | Fubon's words | Read as |
|---|---|---|
| `8481301` | 超過客戶可平倉口數 | refused: nothing (or less) to close. The next round reads the position again |
| `8481308` | 有足額反向部位不可新倉 | refused: the account holds the other side |
| `8481001` | 交易時間已結束 | the market is shut |
| `8481771` / `8481772` | 本時段不接收預約單 | the market is shut when the session table agrees, else a plain failure |
| `8481324` | over the lots one market order may hold | refused |
| `8481402`, `Symbol Name error` | the month cannot be traded | refused; no more entries into that month until the next login |
| `8481715` | the price is not valid | refused |

Any other message is looked up in the order list first; an order that is not there and has no known code is **unknown**,
never "refused". So is an order that has ended while its lot count is blank in the list and no fill report gave one: blank
is never 0. On the test environment every canceled order (status 30) listed 0. **Not measured:** whether a refused order
(status 90) lists a count or a blank, there or on a real account. Until it is, one that lists a blank and came without a
code from this table reads as unknown.

---

## Account reads

`lib/account_fubon.py` reads the worker's snapshot (`state/fubon_account.json`) and never logs in: equity (TWD), positions in
lots per root with their month, the listed months. In session the worker reads positions every minute and margin every
5 minutes, and once more after the lots change. An empty position list with no margin in use, where there were lots and no
order that closed them, is not taken for a flat account for the first 25 minutes. Unreadable for 25 minutes in session, the
user is told, while paused too if Blave still holds lots. There is **no `get_flows`**: the margin query carries only the day's totals, so the platform flags an equity jump
as 資金異動, as for the other Taiwan brokers. Position reads raise `SnapshotLag` while the snapshot's read started less than
`ORDER_SETTLE_S` after this machine's last send: the position is unknown, not flat.

After a login the account is shown only once two reads 30 seconds apart agree.

---

## Limits (Fubon's documentation)

| Item | Limit |
|------|-------|
| Connections | 10, shared with the user's own tools |
| Logins | 1,000 a day, stocks and futures together |
| Orders | 50 per second |
| Account queries | 5 per second |
