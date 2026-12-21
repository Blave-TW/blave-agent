# TOUCHANCE (達錢) as the live quote tail

TOUCHANCE is a quote and trading application some users run on their own Windows computer. On the
**Windows desktop app only**, Blave can read its 1-minute TXF bars as the first source of the live
TXF tail. This is quotes only.

## Three rules

- **Live tail only.** It extends the live tick's TXF series past the Blave cache's last bar,
  ahead of the bound broker's own feed (統一 / 群益). Backtests, reports and research always use
  Blave's price bars: TOUCHANCE's price history is never backfilled. (Its up / down volume split is — see *Chips*.)
- **Connecting is the user's step in the app.** When the user wants TOUCHANCE, send them to the
  data page: 新增資料 → 即時行情 → 達錢 TOUCHANCE → 連接達錢. The app runs three checks (TOUCHANCE
  open and signed in, a latest bar, a bar-by-bar comparison with Blave); the third never blocks.
  Mac and cloud machines cannot connect: TOUCHANCE is Windows only, and Blave only reaches the
  TOUCHANCE on the same computer (127.0.0.1).
- **Never write code that talks to TOUCHANCE's ZMQ service yourself** — not for quotes, not for
  a test, not to "check the connection". Only `lib/touchance_quote.py` may; it allows seven quote
  requests and nothing else. Your own code has no such allow-list and could send an order.

## Order and fallback

Each live tick tries, in order: TOUCHANCE → the bound broker's feed → the Blave cache. A source is
used when its snapshot is fresh and `ok`, joins Blave's last bar, has Blave's price level, passes the
overlap check (`references/twfutures.md` › *Live 1-minute tail*) and, for TOUCHANCE, its last bar
is at most 90 s old in a trading minute. Otherwise the next source is tried; the next tick decides
again (it switches back as soon as TOUCHANCE is usable). Outside the sessions, and on a closed day
by Blave's trading calendar, the tick is "market closed", not a fallback.

The outcome is `state/twfutures_live_source.json`: `source` (`touchance` / `president` / `capital` /
`blave`), `reason` (why the first source was not used), `broker`, `tc` (true when TOUCHANCE was
tried), `broker_reason` (the broker's reason when the tick fell back to Blave), `match` (each
source's overlap match rate).

## Chips (籌碼)

`fetch_twfutures_touchance_chips(start, end)` (`references/lib.md`) reads what the worker stored per minute
(`state/touchance_chips_TXF/<UTC day>.json`), joinable with `fetch_twfutures_ohlcv('TXF', '1m', …)`:

- **Up / down volume** (`up_volume`, `down_volume`, `unch_volume`, `up_tick`, `down_tick`): from each TOUCHANCE
  1-minute bar; minutes with no trade have no row. **Full history** back to TOUCHANCE's first day (2016-10) is
  filled in the background from the first connect, at any hour (the live tail is always served first; if the live
  feed fails or stalls while it runs, it waits for the market's closed hours until that session ends); until it is done the
  coverage attrs below say how far it got. It reads
  TOUCHANCE's continuous near-month `TC.F.TWF.FITX.HOT` (measured 12-03: 1K with the up / down split every day
  from 2016-10-03, rolling after the settlement day's 13:30 close like Blave's series); a day it does not answer
  is stitched from the month contracts. The bare `TC.F.TWF.FITX` is not the near month (no night session) and is
  never used. Days the computer was off are filled in when it is back on.
  **Read the coverage before a backtest:** `attrs['covered_from']` / `attrs['covered_to']` (UTC days the history
  covers), `attrs['gaps']` (weekdays inside with no data yet) and `attrs['history_complete']` (True only when it
  reached 2016-10 with no gap). A span before `covered_from` or over a gap has no up / down data — say so, never
  fill it. `start=None` reads only the last 365 days; pass `start='2016-10-01'` for the whole history. **The split is TOUCHANCE's own definition and has not been compared with Blave's
  內外盤 (`fetch_twfutures_bid_ask_vol`).** Say so whenever you use or report it; never mix the two.
- **Book totals** (`total_bid_count`, `total_bid_volume`, `total_ask_count`, `total_ask_volume`): the resting buy /
  sell orders (count and contracts) TOUCHANCE pushes live, kept as the minute's last value. **There is no history:
  the data starts the day this computer connected TOUCHANCE** (TOUCHANCE's history requests carry no such field). A backtest over an earlier span has NaN there —
  say so, do not fill it. The totals restart at every session open; use the `total_*_delta` columns (or the
  `session` column) for per-minute changes.
- Nothing else from TOUCHANCE is stored: no depth, no buy / sell flag, no open interest.

## Codes (what the trade page's live-quote line means)

| `reason` | Meaning | What the user can do |
|---|---|---|
| `not_ok:TC_NOT_RUNNING` | TOUCHANCE not open, or open but not signed in | Open TOUCHANCE and sign in |
| `not_ok:TC_LOGIN_REFUSED` | TOUCHANCE refused Blave's session | Report it from the data page (〔回報問題〕) |
| `not_ok:TC_NO_QUOTE` | The account answered no 1K bars: no Python API plan, or it expired | Enable the plan with TOUCHANCE |
| `not_ok:TC_DOWN` | The link dropped, or TOUCHANCE answered no 1-minute bar at all for 3½ minutes in a trading minute (two minutes with no trade never trigger it); the worker reconnects by itself (5 → 60 s; after a stall it opens a new session, at most once every five minutes) | Nothing; it comes back |
| `stale` | The worker has not written for over 90 s (stopped or stuck) | Re-check on the data page |
| `lag` | Linked, but TOUCHANCE's newest 1-minute bar (volume-0 no-trade bars included, `raw_last_label`) is over 90 s old in a trading minute | If it persists, re-check |
| `label_mismatch` | Its bars do not match Blave's over the overlap (labels or month off) | Report it; the tick uses the broker or Blave meanwhile |
| `gap` | Its rows have a hole of over 30 trading minutes after Blave's last bar (kept across a stop, e.g. Friday evening to Monday) | Nothing; it joins again once Blave's bars pass the hole (after 17:00) |
| `no_file` | Never written (not connected yet, or the TOUCHANCE component is not installed) | Connect on the data page; restart Blave if the component failed |
| `paused` | Market closed | Nothing |

`state/touchance_connect.json` (the report's `touchance_connect`) has the connect checks
(`check.alive` / `quote` / `match`, `match_rate`) and the worker's status (`worker.status`:
`ok` / `closed` / `error` with `error` / `failed` with `TC_NO_LIB`). It holds codes and numbers only.
A long outage that ends on the Blave cache sends one `tw_feed_fallback` with `venue=touchance` to the
desktop's event row.
