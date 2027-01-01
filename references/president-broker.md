# President Futures (統一期貨) Broker — Agent Reference

Use this document when a user asks to connect a President Futures (統一期貨) account. The
integration uses the broker's official **Unitrade API** (`pip install unitrade`).

Package docs: https://pfcec.github.io/unitrade/ · PyPI: https://pypi.org/project/unitrade/

**Status: open on the Windows desktop app since 0.1.18. On a Windows cloud machine it is usable
only once the web 自動下單 page lists 統一期貨 in its connect menu (the certificate is uploaded
from the user's own Windows PC — Step 2); until that page is live, send cloud users to the
desktop app instead of to a page that is not there.** The
shipped libs (`lib/order_president.py`, `lib/account_president.py`, `lib/president_worker.py`,
`lib/president_vault.py`) have placed and closed a live order on a real account (2026-10-02) and
run the broker's test host. The reconciler has a `president` block (`manager/reconciler.py`,
hand-wired like 群益), but it only trades a venue the platform's onboarding wrote (the desktop
connect menu's 統一 entry, or the web page's `president_*` commands on a cloud machine). A `.env`
written by hand (Step 4) is enough for the probe and test orders, not for the reconciler; do not
work around that. Everything marked *unverified* needs a live account.

---

## Supported Products

| Canonical symbol | Product | Point value (TWD) | Broker contract code |
|---|---|---|---|
| `TXF` | 台指期 大台 | 200 | `TXF` + month letter + year digit, e.g. `TXFJ6` = Oct 2026 |
| `MXF` | 小台 | 50 | `MXFJ6` |
| `TMF` | 微台 | 10 | `TMFJ6` |

Month letters are A–L for January–December; the digit is the last digit of the year. There is no
rolling alias like SinoPac's `TXFR1` or Capital's `TM0000` — see *Near month* below.

This covers the **domestic futures account** only. Unitrade also has overseas futures
(`api.ftrade` / `api.faccount`) and a stock quote feed; none of it is used here.

---

## Platform — v1 supports Windows only

- `unitrade` 1.0.0.7 ships wheels for Linux x86_64, macOS universal2 and Windows, **CPython 3.7 to
  3.14**. No Linux ARM wheel. Dependencies:
  `bitarray`, `requests`, `cryptography`, `numpy`.
- **v1 is Windows-only anyway, because of the certificate.** The `.pfx` is issued by 憑證e總管
  (https://pki.pscnet.com.tw/), which only runs on Windows 10 (Traditional Chinese) or later — no
  web or Mac version was found. A **new** certificate also needs the account holder to phone their
  broker rep or customer service ((02) 8172-4668) to have the application permission opened first.
  憑證e總管 does **not** work on Windows Server, which is what the cloud Blave Agent Windows machine
  runs — on a cloud machine the certificate gets there only one way: the user applies for or exports
  it on their own Windows PC and uploads the `.pfx` through the web 自動下單 page (see Step 2).
- Certificates expire after one year and are renewed with the same Windows tool.
- There is **no certificate-free simulation mode** — the test host needs the real certificate too.

---

## Step 1 — Ask the broker rep (one call, three things)

1. Open **API trading permission** on the futures account.
2. Open the **certificate application permission** (only if there is no `.pfx` yet).
3. Apply for an **API test account**. Also ask: the production URL, connection and order-rate
   limits, and whether production needs the machine's IP registered.

**Test host URL gotcha:** the activation mail writes the host as `test167.pfctrade.com`, but the
test hosts' TLS certificate only covers `*.testpfctrade.com`. The working URL is
**`https://test167.testpfctrade.com`** (substitute the number from the mail). The libs refuse any
other host until production is switched on (Step 4).

---

## Step 2 — The certificate (.pfx)

Ask the user:
> 你之前有沒有在這台電腦用過統一期貨的下單軟體、或申請過電腦憑證？

- **Yes:** it is usually at `C:\Users\<name>\PSCCA\PSC_<ID>_<expiry>.pfx`. The file name contains
  the user's national ID — never print, log or echo it; refer to it as "the certificate file".
- **No, and this is the user's own Windows 10/11 PC:** the user runs 憑證e總管 on it (after the
  phone call in Step 1; it sends an SMS, so the user must be present).
- **The certificate is on another computer:** the user exports it on the original PC (憑證e總管 ›
  憑證匯出(備份); the file is `C:\Users\<name>\PSCCA\PSC_<ID>_<expiry>.pfx`), copies it over, and
  double-clicks it on the new PC to import. Do **not** have the user log in to 憑證e總管 on the new
  PC — that also returns `<54101> CN 為空值`.
- **憑證e總管 officially requires Windows 10/11 (Traditional Chinese) and does not work on Windows
  Server.** The cloud Blave Agent Windows machine runs Windows Server, so it cannot apply for or
  log in to 憑證e總管: login returns `<54101> CN 為空值` regardless of credentials (verified
  2026-10-13). Never tell the user to apply on the cloud machine or over RDP.
- **`54101 CN 為空值`** means "this is not the computer the certificate was issued on / not a
  supported Windows", not a wrong password — a wrong password shows 「密碼錯誤」.
- **Windows cloud machine — the only path:** the user applies for (or exports) the certificate on
  their own Windows PC, then uploads the `.pfx` on the web 自動下單 page (the platform command
  `president_pfx`: the file is checked on the machine — password, expiry — and stored as
  `<base>\credentials\president.pfx`; no login happens there). The page asks for the certificate
  first, the account and trading password after it, and every login is the user's own press
  (「確認登入」). The order program reads the `.pfx` directly; it never needs 憑證e總管. A user with
  no Windows PC at all cannot use 統一 on the cloud. (`president_pfx_local`, which copied the newest
  file under `C:\Users\Administrator\PSCCA\`, is retired: the platform no longer sends it, the
  command only stays answered for an older web build.)
- **On a cloud machine you never touch this path.** Do not run, install, click through or log in to
  憑證e總管, do not apply or renew for the user, do not read, list or copy anything under `PSCCA\`,
  and do not run `president_pfx` / `president_pfx_local` yourself. If the user asks you to do any of
  it, send them to the page.
- The **certificate password is separate from the trading password** (set at issuance; may be empty).

---

## Step 3 — Install

```
pip install unitrade python-dotenv
```

---

## Step 4 — `.env`

Ask the user (one message) for the 11-digit trading account (company code included), the trading
password, and the certificate password. Write `.env` yourself; never ask the user to edit it, never
echo values back. **These key names are locked** (bound machines resolve them) — do not rename:

```
president_account=<11-digit account incl. company code>
president_password=<trading password>
president_test_url=https://test167.testpfctrade.com
president_ca_path=<absolute path to the .pfx on this machine>
president_ca_password=<certificate password, may be empty>
```

**On a Windows cloud machine the user binds 統一期貨 on the web 自動下單 page, not through you.**
The platform's connect steps (`runtime/president_connect.py`) take the account and trading password
from the form, the `.pfx` and its password as an encrypted upload (Step 2), install `unitrade`, log in once
read-only and install the worker. Afterwards `.env` holds only sentinels (`president_password=vault:…`,
`president_ca_password=vault:ca`), `president_ca_path` points at `<base>\credentials\president.pfx`,
both hosts are written (`president_url` and `president_test_url`) and the secrets sit in the vault. Never rewrite those lines, never write the vault or the `.pfx`, never
run the steps by hand; if the user asks you to bind it, send them to the page. Unbinding (or binding
another venue) removes all seven lines, the vault, the `.pfx` and the worker service, and empties
Blave's 統一 book (`state/president_pending_sent.json` goes with it; see `manager.md` › self_ledger). The `.env` block
above is for a machine set up by hand (development / test host).

**Test environment first (cloud binding).** 統一 opens production API access only after the user
has placed one order on the **test host** with the test account their broker rep mailed (same
trading password, same certificate) and reported it to the rep. So a newly bound account starts in
the test environment (`"live": false` in the vault); the connect page then walks:
`president_host {"url": <the address from the mail>}` (the platform turns `test167.pfctrade.com`
into `https://test167.testpfctrade.com`) → login on the test host → `president_test_order` (one
TMF near-month market IOC buy; the test host answers `0000` and never fills; if a fill ever
arrives, one close-only IOC sell follows) → the page shows the order time and order number for the
user to read to the rep → when the rep says production is open, `president_host {"env": "live"}`
→ login on `viploginm` → `president_finish`. No certificate re-upload at the switch. While in the
test environment the worker service is removed and its snapshot deleted, so no strategy trades;
the worker is installed only after a login passed on the production host. A rebind of the same
account keeps its environment; a new account starts in test. Only two hosts are accepted by this
flow: `test167(.test)pfctrade.com` and `viploginm.pfctrade.com`.

**A password change on the user's own computer** (the desktop app's 「改交易密碼」 / "Change Password"), same account, already connected
on production: the machine logs in once and brings the order program back by itself, with the box
closed or open. A login that fails is not retried; the account row says the login stopped and the user
presses 「重新登入」. A pause that was on stays on. Quitting Blave half way: it goes on at the next start.

A failed login on the test host stops logins exactly like one on production (one stop per machine).
Whether 統一 itself counts test-host failures toward the account's three wrong logins is
unconfirmed — treat it as if it does.

Production, only after the broker's production mail AND the user's explicit go-ahead, is switched
on by the platform's 統一期貨 connect flow (`president_host {"env": "live"}`) — it writes
`"live": true` into `<base>/credentials/president_vault.json`. **You cannot switch it on:** never
write that file, never run `runtime/president_test_order.py` or the connect steps yourself, and a
`PRESIDENT_LIVE` line in `.env` is refused (the libs raise rather than log in). The production host
in `.env`:

```
president_url=https://viploginm.pfctrade.com
```

Once production is on, only the two production login hosts are accepted —
`https://viploginm.pfctrade.com` and `https://viploginb.pfctrade.com` (both verified to log in with
a matching TLS certificate, 2026-10-02). The broker's production mail for this account says
**「本申請僅開放內外期 API 下單權限」** — futures order permission only (no stock trading through it).
Until then the libs only accept a `*.testpfctrade.com` host, and a login whose server reports it
is not a test server is refused. The libs read `.env` themselves (one parser: BOM tolerated, one
pair of surrounding quotes removed, nothing else interpreted) — a mapping passed by a caller is
ignored.

**A failed login stops — nothing retries by itself.** 統一 locks an account after three wrong
logins. ANY failed login (password, certificate, a refusal the libs can't classify; a timeout
on the second in a row) writes `state/president_login_stop.json` with its class; from then on every login on
this machine — worker, orders, a flatten — is refused locally as `STOPPED` without contacting the
broker, the worker exits and is not restarted, and the reconciler skips 統一 legs (one log line a
round, no order_error per leg). Only the user's **「確認登入」** on the connect page (the platform's
probe, `lib/president_worker.py --once`) tries again — one real login per press — and a login that
passes removes the stop. Never delete that file, never run `--once` or any login on your own
initiative: every try counts toward 統一's three. If the account is locked, the user asks their
broker rep to unlock it, then presses 「確認登入」. A `.pfx` this identity cannot read is refused as
`CERT` without contacting the broker (the SDK sends the password before it opens the certificate).
Login errors come back as a class only (`PASSWORD`, `CERT`, `CERT_MISMATCH`, `UNKNOWN`, `TIMEOUT`,
`MAINTENANCE`; `STOPPED` for a login refused locally) — for display; every class stops the same
way. The broker's own text for a certificate that is not this account's contains the national id,
so it is never passed on. No login is attempted in 05:30–05:50 (that is not a failure), and
「確認登入」 answers `MAINTENANCE` in 06:00–07:30 too: that login passes but the account cannot be read.

One exception: a `TIMEOUT` (unreachable, refused connection, read timeout, a login hanging past
30 s) writes no stop the first time in a row — the worker tries once more 5 minutes later, an order
fails that round and the next round's login is the retry. The second `TIMEOUT` in a row stops like
any failure; any login that passes resets the count (`state/president_login_timeouts.json`, one
per machine). A timeout may have delivered the password, so automatic logins can spend at most two
of 統一's three tries before stopping; the third stays with the user's 「確認登入」, where a
`TIMEOUT` stops at once. An `UNKNOWN` stop keeps the broker's text (sanitized) as `detail` in the
stop file — local only, the platform gets the class.

**When the worker holds a session.** Only inside a trading window, Mon–Fri Taipei: 08:30–14:00
(day session 08:45–13:45) and 14:45–05:15 (night 15:00–05:00, Friday's runs into Saturday). Each
window opens with one fresh login at 08:30 / 14:45; outside it the worker is logged out and keeps
the last read as the snapshot (`maintenance`: `closed`, or the broker window). On a machine connected
outside a window the first snapshot is the 「確認登入」 reading (`state/president_probe.json`, production
host, read after the last close): no extra login, replaced by a real read when the next window opens.
No session crosses
統一's maintenance: on 2026-11-05 one held across 06:00–07:30 went stale and its 07:30 re-login was
refused (`UNKNOWN`). Inside a window a read that fails gets one fresh login; if that read fails too,
the worker backs off and writes `error_class` into the snapshot — `transient` for a refused query or a
lost link (the reconciler skips the round, no HALT), `unknown` for anything else (the round fails, no
HALT either). While logged out with
nothing to carry, or while a TIMEOUT waits for its retry, the snapshot carries `waiting` and
`retry_at` (epoch seconds of the next login; `account_president.waiting_info()`), and the
reconciler skips the round (no failed-read count, no HALT). Every login on the machine — worker,
orders, 「確認登入」 — takes one OS lock first and re-reads the stop and the TIMEOUT count inside it,
so two logins never run at once (`BUSY` if the lock is not free in time; no stop). Logins per weekday:
2 scheduled, +1 per TIMEOUT retry or dropped session, +1 per order (the order lib's own short
session); none on weekends.

**No order outside those windows.** `lib/order_president.place_futures_market_order` refuses every
order (entry or close, reconciler, 全部平倉 or a script) outside the same windows with
`SessionClosed` (a `PresidentError`; audit `order_denied_session`), before it claims the contract or
logs in: the broker takes no order then, and a refused login stops every later one. An entry reads
the machine's clock; a close reads the clock checked against the api's (`lib/tw_clock`), the
machine's when that has no sample.
The reconciler goes further for closes (`lib/tw_clock.close_hold`, 群益 too): while the broker takes
no order at all — 13:45–14:51, 05:00–08:31, weekends — a close waits without an error row and the
loop wakes at 14:51 / 08:31, one minute into the pre-open, where a close is taken and queued to the
open (the market is shut meanwhile, so waiting adds no risk). A flip's entry waits with it. With
no usable clock sample (`lib/tw_clock`: none; two that disagree by more than 60 s; a lone one more
than 60 s off until a second reply confirms it — the gate asks the api right then), or a clock more
than an hour off, closes wait on the machine's own clock (up to 15 minutes past each close, so a fast clock never holds a stop near
13:45); a clock hours off can hold one in the session, so it is said once per spell, under HALT too
(P1 `tw_clock_unchecked`; more than an hour off also pauses new positions). A clock 60 s to an
hour off writes one P1 row (`clock_skew_hold`: new positions paused, closes go on the corrected
clock); moving between the two bands is a new row. Holidays and typhoon closures are not known here: the broker refuses those.
Known limit: the 統一 worker (`lib/president_worker`) logs in and reads by the machine's own clock, so on a skewed clock a close's fill shows only once that clock's window opens. 全部平倉
(暫停並關閉部位, and the close before an unbind) sends the TW futures close whatever the time: the
lib's trading window does not apply to it (`user_close`; a strategy's close still waits for the
window). If 統一 refuses it (9876 / 9901 / 9902, or the login itself off hours — that writes no login
stop), that is a failure: one order_errors row (`[order_reject:market_closed]`), the position stays
open, and nothing resends it at the open. After 暫停並關閉部位 HALT stays (no stop). After 平倉並解除
the keys stay and nothing is unbound; if trading was not paused before that press and every position
left is such a refusal, the pause that press set is lifted and strategies trade on (Wei 11-16) — the user closes it in the session (in 統一's own app). Tell the user exactly that; never say
it closes at the open. Sent in the pre-open, 統一 may queue it to the open — accepted. A close an
older lib deferred to the open (`state/paper_tw_close.json`) is dropped at the first round, never
sent, with one failure row per symbol (in a round with no readable book, every symbol is said).

While stopped nothing goes out on 統一, closes included: the reconciler skips the whole round
(no HALT, no order_error) until the login is confirmed, then converges to the current target once.
The stop raises one P1 `venue_login_blocked` (`lib/president_vault.notify_stopped`; class and held
rows only), never for a failed 「確認登入」; a running worker exits at its next tick when an order's
login wrote the stop.

---

## Step 5 — Verify (read-only)

Do not hand-write a login script. Run the worker once:

```
python lib/president_worker.py --once
```

It logs in, reads margin and positions once, writes `state/president_probe.json`, logs out and
exits 0 (ok) / 2 (failed, with the error in the file). `equity` is 權益數; `margin_error` is set
when the broker had no margin row.

The long-running form (`python lib/president_worker.py`, no flag) is the machine's one standing
login and writes `state/president_account.json` every 60 s for `lib/account_president.py`. On a
Windows machine `python lib/president_worker.py --install` makes it the NSSM service
`blave-agent-president` (LocalSystem, auto start, log `state/president_worker.log`, registered in
`state/deployments.json` for the health check) and waits for its first snapshot (exit 4: the market is
closed and there is nothing to carry — the service stays and logs in at the next window); `--uninstall`
removes it. Run it with the same `python` that `pip install unitrade` went into. It refuses on the
desktop app (`BLAVE_AGENT_LOCAL=1`): there the agent runs as the user, and a LocalSystem service
running agent-writable files would hand it SYSTEM. On a cloud machine the agent's shell already
runs as LocalSystem, so the service adds no privilege.

---

## Step 6 — Orders

Use `lib/order_president.py` (full contract in `references/lib.md`):

```python
from lib import order_president

# the first argument is kept for the interface; credentials come from .env
r = order_president.place_futures_market_order({}, "TMF", "buy", 1, "entry", client_tag="t1")
print(r["status"], r["symbol"], r["fill_qty"], r["ack"])
```

- Market IOC, quantity in 口. Entries send `opencloseflag=""` (the broker decides); closes send
  `"1"` (close only) and are checked against the worker snapshot first — the held row must be on the
  other side and at least as large, and the worker's read must have **started** at least 20 s
  (`president_vault.ORDER_SETTLE_S`; live 10-02 the broker's position showed the fill 12.0 s and
  10.9 s after the send) after that contract's last send — or they are refused without reaching the
  broker. The check and a send marker are taken under one machine-wide OS lock
  (`state/president_send.lock`; released by the OS if its holder dies), so two processes
  (reconciler, 全部平倉, a script) cannot both pass it; the marker is written again right before the
  order goes out, so a slow login (up to 30 s) cannot eat the margin. Expect a close right after another order to be refused for ~20–22 s; retry, never force.
- `status='filled'` only on a real match; `status='sent'` means no fill was seen in time;
  `status='unknown'` means the broker answered a status code the SDK does not define — none of
  them is resubmitted; check the position first. The reconciler parks the unfilled lots of its own
  sends and of flatten's closes (`state/president_pending_sent.json`) and claims them from the next caught-up snapshot: account
  net moved by exactly those lots → booked (`late_fill_adopted`); unchanged → dropped; three
  distinct snapshots fitting neither (on the third, a move by just the last parked order's lots that
  leaves the contract flat is booked as that one's) → HALT, its reason the user's P1. For a parked close, the lots
  that contract did move by are booked then (at most what was sent, the book never past flat; audit
  `mismatch_booked`): the reason names what the book holds now, and the rest of the account is the user's. If it was the
  user who closed by hand, the bot's lots are left to them, and a signal still in buys again after Start
  Trading. What that close still lacks (at most what the book holds) stays parked while trading is paused
  (`rest: true` in the park file): the account moving by those lots books them too, moving the same way by another
  number books what it moved by (at most the rest; fewer lots only after 3 reads), and Start Trading
  with the account unmoved drops it. A close after Start Trading waits for an account read begun since the start, at most 3 minutes
  (`references/manager.md`). Until 16 minutes after the send, flatten sends no close beside it (reason `queued`).
  An entry whose outcome 統一 has not told (no reply, its send raised in the SDK, `STAR`, `0000`, `0001`, `0003` with lots missing, a code the SDK does not
  define) is dropped as not filled only 16 minutes after its send, through a pause and a start too: it may still fill, and sent
  again it would be bought twice. One 統一 ended (`0002`, `9876`, `99xx`) is dropped at the next read.
  A close 統一 never answered (no reply, its send raised in the SDK, `STAR`, a code the SDK does not define) or reported only in part
  holds the next automatic close 2 minutes (plus the 20 s a position read may lag), whoever's lots are there; the user's own close does not wait for it
  unless lots of theirs are in that contract.
  No entry for that root goes out while lots are parked. Closes still do, with two more exceptions. With lots of the user's own in
  that contract, another close waits for the claim (16 minutes at most, about 2 for one never answered; flatten: reason `queued` with `until`; the
  reconciler: audit `close_waits_for_report`).
  Beside a close sent before the open that is not reported yet, another waits for that open plus 20 s (flatten writes an `order_errors` row, reason `queued`,
  with `open` and `until`; reason `ended` when the parked one is over with no fill, `no_record` when the park
  record is unreadable). If the park record cannot be saved after a send,
  the row goes to the park file's side file (`<park file>.unsaved`) and HALT is tripped; a restart
  reads it back, and the next save the park file takes merges it in and removes the side file. Until
  the claim settles that row (its fill booked, or cleared as not filled), pressing Start Trading
  while the park file still refuses it trips HALT again; once it is settled, trading goes on even if
  the park file still refuses. Never delete either file by hand. If the side file is refused too (a
  full disk), the row is kept in the reconciler process only and a restart forgets it.
  **A side file that cannot be read has no way out in the app.** If the side file
  (`state/president_pending_sent.json.unsaved`) exists but cannot be opened, does not parse as a
  JSON object, or holds an entry that is not itself a JSON object (`null`, a number, a string),
  every press of Start Trading is followed by HALT again in the next reconciler round — closes and
  stops are not sent either — and doing what the pause reason says (check the position, press Start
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
  that empties the bot's book as well.
  An entry that is parked for up to 16 minutes (no answer, taken but not reported, filled in part, a code
  the SDK does not define) writes one `manager/order_errors.json` row, kind `order_unconfirmed` with
  `entry_waits`, as 群益's and 永豐's do: the user is told not to trade that symbol until the outcome is
  known. Entries in a row that no broker answer came for (same account and symbol; `state/entries_unanswered.json`) keep a row each,
  but the 2nd is `silent`, the 3rd has `streak`, then one in 24 hours has; any answer or fill starts the count again. One the broker ended (canceled, refused) writes none.
  A parked close of the reconciler's writes one too, with `reduce_only` (on such a row of all four Taiwan brokers), `close_waits` while the next
  close waits for it and `close_waits_short` when that is about 2 minutes: until the result is in, tell the user not to trade that symbol.
  Those with `close_waits_short` (no answer, a code nobody defines, a component error, filled in part) go again about every 3 minutes, and
  the ones in a row with no answer at all are counted too, apart from the entries: from the 2nd on each has `streak`, and from the 3rd on
  all but one an hour are `silent` as well (on the pages only). The position may still be open then: tell the user to press Pause Trading
  before closing it in the broker's app. A close the broker took, refused, canceled or filled (a part counts), one found filled, an entry
  that filled, trading started since the user was last told, or an hour without one sent starts the count again.
  Entries and closes both return the broker's
  `ack` (first status code) and `statuscode` (last).
- Every order is blocked while `state/HALT` is set; a reduce passes only inside the user's explicit close (`manager/flatten.py`).

### Near month

- Contracts settle at **13:30 Taipei on the third Wednesday** of their month. The backtest's
  `TXFR1` series (`fetch_twfutures_ohlcv`) keeps the expiring month through its 13:30 close that
  day — no 13:31–14:59 bars — and its first new-month bar is the 15:00 evening session.
- **Which held rows count** (`lib/president_contracts.py`; the worker records the broker's contract
  list each tick for this):
  - **with a book** (the reconciler, its orders and 全部平倉 pass `book_months` — the contract
    months the self_ledger book recorded from each fill's `resolved_symbol`, see
    `references/manager.md` § Contract months): the bot's months are exactly the months its book
    holds. A held month the book does not record is the user's, whatever the calendar says — a far
    month the user opened becomes the front month after a settlement and is still theirs. With the
    book flat on a root, no row of that root is the bot's;
  - **without a book** (no baseline yet, a platform reader, an agent script calling the lib with
    just a root): the bot's months are the **front month** (next to settle) and the **computed
    entry month** — they differ between the roll (15:00 the day before) and the 13:30 settlement;
  - a month **past its settlement time that the broker's list, read, no longer carries** is
    **settled residue**: treated as not held, never closed (it was cash-settled), only logged;
  - a month of the bot's past its settlement time while the broker's list **could not be read**
    fails the read as a transient (`ListUnknown`): the reconciler skips the round and nothing is
    guessed — guessing "settled" would open the next month beside a holiday-postponed one that
    still trades (a month the book does not hold never fails the read);
  - a month past its settlement time that the broker **still lists** (a holiday-postponed
    settlement, or a list that has not dropped it yet) still counts as held;
  - **any other month** (a far month the user opened in the app) is **left out of every read**
    and logged once: Blave never adds to, closes or sums a month it does not trade, and it does
    not stop the bot's own months — of that root or any other — from being read, traded or closed
    by 全部平倉. It is the user's position; the user closes it in the app.
- **Entry** → if the bot holds a month of that root, the entry is added to **that month** (never two
  months at once). With nothing held: from **15:00 the day before settlement** (the night session that opens the settlement
  day's trading date) new positions go to the next month; before that, to the current one. A
  position opened in the expiring contract inside that window would be cash-settled at 13:30 and
  re-opened by the reconciler in the next month — two extra round trips. The backtest's `TXFR1`
  stays on the expiring contract through its 13:30 close (first new-month bar 15:00); live, new entries differ
  from it only by the calendar spread's move over those ≤22h30m. **Exception:** if the account still
  holds the expiring month of that root inside the window, an entry (an addition) goes to the
  expiring month too, so two months are never held at once; it settles with the rest at 13:30.
  Every entry waits (`EntryDeferred`, not an error — the reconciler books the close of a flip and
  opens next round) until the worker snapshot has caught up with the last order, since the held
  month is read from it. The contract must appear in
  `get_domestic_contracts(root, "F")`; if it does not, the order is refused — never a guess.
- **Reduce / close** → the `productid` of the position row being closed (worker snapshot), never a
  re-derived month: after a roll the near month is no longer the contract that is held. A root open
  in two months is refused; close each by its month code.
- **Close vs entry is decided by the book, never by the broker's net.** `reconcile()` splits a
  flip into a reduce_only close (capped at the account by `hand_wired_reduce_cap`, so a lot
  the user holds in the same month is never closed as the bot's) and an entry; the reconciler's
  統一 block sends a reduce_only leg as a close and anything else as an entry. The entry right
  after a flip's close usually reads a snapshot from before that close → `EntryDeferred`, sent
  next round, no 下單失敗.
- **Settlement is a book event** (`lib/portfolio.settle_expired_months`, every round): a book
  month past its settlement time that the account no longer holds and the list no longer carries,
  read so twice ≥5 s apart, is dropped from the book (audit `ledger_settled`, no notification) and
  the target re-enters in the month trading now, once the strategy has computed on the settlement
  day's bar (`references/manager.md` § Contract months). Still listed = postponed, kept; list unread =
  nothing decided that round. The account guard does not count a row whose every month is past
  its settlement time as an empty read, so a settlement never trips the "positions read back
  empty" HALT.
- **Known gap — same-month netting:** a futures account nets one contract. If the user holds the
  opposite side in the month the bot enters, the bot's entry closes the user's lots at the broker
  and nothing records it (futures have no `netted_qty` yet), so the bot's exit does not hand them
  back (`tests/check_capital_ledger_paths.py` M2, known bug). **Say it to the user in plain words**
  before a 統一 futures strategy goes live, and whenever they mention trading the same contract by
  hand: the bot cannot tell its lots from theirs inside one contract month; keep manual positions in
  another month or another root (MXF / TMF), never the opposite side in the month the bot trades.
  The same gap reaches the parked-order claim (above): it compares the raw net of that one
  contract, so a manual order in the same contract while lots are parked is misread — a hand
  +1 is adopted as the bot's fill (and later closed by it), a hand −1 next to a real bot fill
  reads as "not filled" and the entry is sent again, a hand close beside a parked close is booked as the bot's. Other months and roots are unaffected.
- **One account, two machines** (cloud + desktop on the same 統一 account): safe only when they
  trade **different roots** (TXF vs MXF vs TMF — separate contracts, separate books). On the same
  root the two books net at the broker: no order ever exceeds what the account holds, but one
  machine's entry silently closes the other's lots, or one book adopts the other's, and both
  strategies sit on positions that do not exist.
- **Unverified on a real settlement day** (the next is 2026-10-21): what `get_domestic_contracts`
  lists between 13:30 and the night session (the worker caches it 5 minutes), and holiday-shifted
  settlements on the live broker (replayed in `tests/check_capital_ledger_paths.py` H1 2026-02 /
  H2 2023-01 with a frozen clock only).

---

## Field-Verified Lessons (test host, 2026-09-30)

1. **Test host URL** — `https://test167.testpfctrade.com`, not the `pfctrade.com` host in the mail.
2. **`get_margin` needs the currency `"NTT"`.** With `""` it answers `查無資料!` — on the test host
   and on the live account alike; `get_margin(actno, "NTT")` returns the data, and `.data` is a
   **single `DMargin` object, not a list** (the libs take both). Fields: `optequity` / `twdoptequity`
   權益數, `ordcexcess` 可動用, `iamt` 原始保證金, `mamt` 維持保證金, `dwamt` 當日出入金,
   `night_session_*` (the night-session versions), `update_date` / `update_time` (`YYYYMMDD` /
   `HHMMSS` on the day session; **unverified whether `update_date` is the calendar day or the
   trading day during the night session 00:00–05:00** — compare the snapshot's `margin_updated`
   string with the machine clock once during a night session and record it here; until then
   `president_worker.margin_epoch` drops a value more than 12 h from the clock). **Live account,
   2026-10-02: `optequity` matched the broker's app** (read layer ① passed). `dwamt` may be the way
   to a `get_flows` someday — unverified until a day with a real deposit/withdrawal.
   `get_accounts()` returns one 7-digit account; `get_position(actno, "", "")` returns one
   row per product + month (`product`, `month` `202610`, `productid` `MXFJ6`, `ot_qty_b` /
   `ot_qty_s`, `current_buy_open_position` / `current_sell_open_position`,
   `open_buy_position_average_cost`, `floating_pnl`, `product_base_number`). The test account comes
   preloaded with 1 long MXF.
   **An account with no positions answers `get_position` with `ok=False` `查無資料!`** (a user's
   「確認登入」 failed on it, 2026-11-19). `read_account` takes that as an empty list only when the same
   snapshot's margin shows nothing open (margin also `查無資料!`, or `iamt` and `mamt` both 0 / None) and
   marks the snapshot `positions_no_data: true`; margin in use, a failed margin read, or any other error
   text still fails the read. `manager/flatten.py` never books such an empty read as flat while the bot's
   book holds 統一 rows.
3. **The open interest is `current_buy_open_position` / `current_sell_open_position`, not `ot_qty`.**
   Live account, 2026-10-02: an MXFJ6 row read `ot_qty_b=3`, `current_buy_open_position=2`, and the
   broker's app showed **2**. The libs reconcile on `current_*`; `ot_qty` is kept in the snapshot
   as `debug_ot_net` only.
4. **`issend=True` is not acceptance.** `order()` returns `issend` + `seq`; acceptance is the
   `on_reply` for that `seq` with `statuscode == '0000'` (委託成功). Observed: a TMF 1-lot market IOC
   got its 0000 reply at once, `nomatchqty=1`, and never filled (the test host does not match).
   Status codes — source: unitrade 1.0.0.7 `trade/dlogic` (`DLogic.*_CODE`); the official docs
   have no table: 0000 委託成功, 0001 減量成功 (not terminal), 0002 刪單成功, 0003 部份成交,
   **0004 完全成交**, 0006 改價成功; rejections 9999 (SDK error reply), ERR1/2/3/5 (委託傳送失敗 /
   尚未開盤 / 驗章失敗 / 已收盤) and server 99xx (the official dtrade page's example: 9902
   `TTO0002:尚未開始接收委託或者不接受此種委託`; live 11-10: 9901 `TTO0001:交易時間已結束`). Also a
   rejection: **9876 `FUT0083:該商品交易時間已結束`** (live 11-10, a close after the day close).
   9876 and 9901 mean the market is shut (a holiday or a typhoon included — the clock knows only
   the weekly hours): `SessionClosed` with `from_broker`; close-all reports it as a failed close
   (the position stays), and the reconciler tries a strategy's leg again only at the next session — 9876 (one product, e.g. the
   expiring month after a settlement day's 13:30) holds only that contract, 9901 all of 統一 — with one
   order_errors row (kind `broker_session_closed`) for the leg that did not fill.
   9868 `FUF0092 無足夠口數留倉平倉` is the over-close refusal (`[order_reject:reduce_only_rejected]`).
   **Live, 10-02: the first reply to a market IOC was
   already 0004** — the order filled before an 0000 was seen — so success is any of
   0000/0001/0003/0004/0006, not 0000 alone. Any other code: not a success, not a rejection —
   `status='unknown'`, audited, never resent. A logout that fails after the send is only logged: the result stands.
5. **Fills come from `on_match`, which carries no `seq`.** Correlate through the `orderno` of the
   `on_reply` for your `seq`. `on_reply` hands over the SAME object on every update — copy fields in
   the callback.
6. **An unfilled IOC's cancel report has never been observed.** The lib treats "no fill within the
   timeout" as unfilled (`status='sent'`) and never resends.
7. **Recovering orders after a restart does not work on the test host.** `query_reply` and
   `query_match` returned 0 rows for all five parameter shapes tried (empty, network-id range,
   9-digit and 6-digit time ranges, both), even right after an accepted order. Do not build on
   them until a live account shows rows. `count` must be an int — `""` is an HTTP 400.
8. **`get_unliquidation` fails on the test host** (connection error). The libs do not use it.
9. **A process that skips `logout()` never exits** — the SDK starts non-daemon threads at login,
   failed logins included (measured: no logout → hung until killed; logout → exits in 0.5 s). Every
   login path is `try/finally: logout()`, and the login has a 30 s hard timeout.
10. **Two concurrent logins on one account both stay up** (worker + order session measured side by
    side for 50 s). Production limits are unknown — ask the rep.
11. **The SDK writes its own logs to `<cwd>/logs/<date>/*.txt`** with the login URL, login id,
    account, every order — and on a certificate/signing failure the national id and the
    certificate's subject. The libs pin that to `<base>/credentials/president_logs/` (next to the
    vault; removed on unbind — an older lib wrote `state/president_logs/`). **Never read, `cat`,
    grep or upload anything under either**; to diagnose, use the worker's probe file and the lib's
    error classes.
12. **Windows gotchas** — Python on Windows has no time-zone database (`ZoneInfo("Asia/Taipei")`
    raises without the `tzdata` package; the libs use a fixed UTC+8); a `.env` written by
    PowerShell 5 `Set-Content -Encoding UTF8` starts with a BOM, which hides the first key from a
    plain parser (the libs strip it).
13. The SDK's disconnect callback is spelled **`on_disonnected`** — setting `on_disconnected` does
    nothing.
14. **`opencloseflag "1"` (close only) guards nothing on the test host.** A 1-lot MXF sell against
    the preloaded long and a 1-lot TMF buy with **no TMF position** were both answered 0000
    (委託成功, `opencloseflag '1'` echoed back); neither filled, positions unchanged. Whether
    production refuses a close with nothing to close is unverified — the snapshot check in the lib is
    the guard that is known to work.
15. `statuscode 0001` is 減量成功 (a quantity reduction), not a cancel — only 0002 ends an order early.
16. A certificate that is not the account's comes back from the SDK as `":!! " + national id + the
    certificate's subject` — the libs classify it `CERT_MISMATCH` and never pass the text on.

---

## Quote feed (live 1-minute bars)

The worker's login also feeds the live tick (`lib/president_quote.py`, a daemon thread in
`lib/president_worker.py`; `--once` never starts it). Every 12 s inside a trading session
(08:40–13:50 and 14:55–05:05 Taipei, weekdays plus the early hours that end a weekday's night)
it asks `api.dquote.get_history_bardata("1K", start, end, "1", <contract>, 100)` for the **TXF**
series contract (`president_contracts.series_contract`: the expiring month all settlement day, the
next month from 15:00 — the Blave cache's roll, neither `front_month` nor `computed_near`; TXF only —
MXF / TMF strategies read the TXF series like their backtests, and every extra root is one more
call per round against an unmeasured server cap) and writes `state/president_bars_TXF_1m.json`:
`root`, `productid`, `written_at`, `ok`, `error`, `earliest`, `latest`, `paged_back_to`, `rows` =
`[ts, open, high, low, close, volume]` (ts = UTC epoch of the minute's END, the cache's convention),
a rolling window of the last 4 calendar days (a Monday still reaches Friday, Blave's last bar until its 17:00 run). A contract contributes only the bars from the moment
it became the series month (the previous month's settlement-day 15:00): after a roll the new
month's own settlement-day 08:45–13:44 is never fetched into the series, and a bar whose END label
is still ahead of the clock is dropped. Outside a session, and inside the worker's maintenance
windows, the snapshot is re-stamped every round with `paused: closed|login|account` (rows kept) so
a tick reads "no session", not "feed stale". `get_history_bardata` is one `requests.get` on its own
HTTP client, so the thread shares the account thread's login without touching its clients; a
failed poll only lands in `ok` / `error` next to the last good rows and never stops the worker.

**What the broker gives (measured 2026-10-08, night session, live account):**
- quotes need `auth_dquote` on the login (`api._usersettings.auth_dquote`); with it off the
  snapshot says `ok: false, error: QUOTE_NOT_ENABLED` and the tick reads the Blave cache as before;
- `get_history_bardata` is an HTTP GET (not the quote TCP), ≤100 bars and a span ≤100 minutes per
  call, ~0.3 s, no per-minute cap hit in 20+ calls in a row; `count` takes the first N from `start`;
  a closed-market span answers `ok=False` 查無資料 — an empty page here, the walk goes on and stops
  after 4 empty pages in a row inside the feed windows (a weekday holiday); a page wholly outside them
  (a weekend, 05:05–08:40, 13:50–14:55) is not asked at all; a walk stopped by any other error is
  finished on the next polls (`resume` in the snapshot); `"5K"` is not an interval (answers 1-minute bars), only
  `"1K"` is used;
- a bar's `date` `YYYYMMDD` + `time` `HHMMSS` is the minute's START in Taipei wall clock; the night
  session's `date` is the calendar day (verified 15:00–24:00; 00:00–05:00 assumed the same — the
  conversion is by absolute time, so either reading gives the same UTC label); the forming minute
  is not returned; the server is <1 s behind;
- one extra closing-match bar per session (start 13:45:00 day, 05:00:00 night; 13:30:00 on the
  expiring month's settlement day) the Blave series does not have — dropped. The cache's day
  session is the 08:46…13:45 END labels, the night session 15:01…05:00.

**Alignment with the Blave cache (口徑 A, accepted):** OHLC match except the open, which differs
by 1–6 points now and then; volume is systematically ~0.6 % higher (calendar-spread legs,
presumably; the cache counts outright contracts only). Acceptance when the feed is compared bar by
bar against `/studio/market/twfutures/ohlcv/TXF/1m` over a full day and night session: OHLC within
6 points on ≥95 % of bars, volume ratio 1.000–1.010. What a strategy sees: 1-minute price signals
drift at most marginally; a volume indicator sees a ~+0.6 % step where the broker's bars begin.

**How the tick uses it (`lib/data.fetch_twfutures_ohlcv`, intraday schemas, only when
`BLAVE_MODE=live`, `BLAVE_AGENT_LOCAL=1`, not a scheduled run, and `BLAVE_TW_BROKER=president` —
the desktop daemon passes the hand-wired venue to every live tick, `command_listener._tw_broker_flag`):** the Blave series is fetched as always (cache + delta); then, if the snapshot is `ok`,
written within 90 s, its earliest bar is not later than Blave's last bar, its rows run on from there without
a hole (over 30 trading minutes without a row — rows kept across a stop: `gap`) and it passes the price-level and
overlap checks (`references/twfutures.md` › *Live 1-minute tail*; TOUCHANCE, when connected, is tried first), the broker's bars fill
the minutes Blave does not have (its last minutes, and any hole inside the window) — Blave's values
win wherever both have the minute. Otherwise the tick is Blave alone; a snapshot that cannot be read
at all (a bad field) is the same, never a failed tick. Either way `state/twfutures_live_source.json`
records `source` (`president` / `blave`), `reason` (`no_file`, `stale`, `not_enabled`,
`not_ok:<error>`, `empty`, `no_overlap`, `gap`, `price_mismatch`, `label_mismatch`, `paused`, `error:<Type>`), `at`, `root`, `traded`,
`schema`, `added`, `last_bar`; the desktop's trade page shows it as one line (`paused` reads as
the normal line — no session is not a fallback). Schemas above 1m are resampled from the broker's
minutes the way the server does, whole bins only — a bin counts as whole when its last minute is
in the rows or had passed at the snapshot's `written_at` (not the wall clock), and the first bin is
dropped unless the rows start on its first label or on a session's opening bar. The broker's bars
never enter the parquet cache — a backtest reads exactly what a cloud machine reads. MXF / TMF
strategies read the TXF series and the TXF snapshot, as their backtests did.

**Unverified:** how deep 1K history goes (`paged_back_to` in a snapshot records how far a backfill
got — read it off a machine after a session); the `date` of 00:00–05:00 bars; whether a page's
`start` / `end` are inclusive (the walk asks from a minute before the span and overlaps a bar in
steady state, so either way loses nothing — confirm once on a machine); the quote server's
per-minute cap under a 12 s poll over a whole session (grep the worker log for 超過每分鐘限制);
a real settlement day (2026-10-21: the snapshot must stop at the 13:30 label and start `TXFK6`
with the 15:01 label).

---

## Limits & Gotchas

- **No broker attribution** — 統一 is the broker itself; `note` (≤10 chars) is only a label.
- **No client order id** at the broker — duplicates are blocked locally (`client_tag`, once per day,
  recorded once the broker took the send; a process killed between the send and the record leaves
  the tag reusable).
- **One root in two contract months fails the position read** (a long J6 and a short K6 would add up
  to "flat"); the user closes one month in the 統一 app.
- **No native stop / take-profit** — order types are L / M / P only; `place_stop_order` raises.
- **No deposit / withdrawal query** — the platform flags equity jumps as 資金異動 (same as 群益).
- **Per-minute query/order caps** come from the server at login (`dtrade_limit_counts`,
  `daccount_limit_counts`); over the cap the SDK answers `超過每分鐘限制!` without a network call.
  The worker skips that tick and keeps the last snapshot.
- **Maintenance (Taipei, 統一's published schedule — PFCEC/unitrade `說明/系統維護時程與時間格式說明.md`):**
  login 05:30–05:50 daily; account queries 06:00–07:30; domestic futures trading 07:00–07:27
  (weekends Sat 07:00 – Mon 07:27). The worker does not query inside these windows and does not report them as
  a disconnect; it holds no session outside 08:30–14:00 / 14:45–05:15 (see Step 4).
- **Trading hours:** day 08:45–13:45, night 15:00–05:00 (Mon–Fri).

---

## Verification Checklist for Agent

1. Windows machine; `pip install unitrade python-dotenv` succeeded.
2. `.env` has the five locked keys; `president_test_url` is `https://testNNN.testpfctrade.com`.
3. `python lib/president_worker.py --once` exits 0; the probe lists the positions and equity.
4. One test order through `order_president.place_futures_market_order({}, "TMF", "buy", 1,
   "entry")` returns `ack == '0000'` (the test host will not fill it). The user reports the test to
   the broker rep and waits for the production mail. (On a cloud machine bound through the web page
   the page places this order itself — `president_test_order` — not you.)
5. Production (switched on by the binding flow + `president_url`) only with the user's explicit go-ahead;
   repeat 3–4 there with the smallest order (TMF 1 lot) and confirm equity matches the broker's app.

Status (2026-10-02, live account):
- Read layer: login on both production hosts ✓; equity (`optequity`) matches the app ✓ (①);
  positions match the app on `current_*` ✓.
- **First live round trip, 12:42 Taipei, TMF 1 lot through the shipped lib** (the user's existing
  MXF position untouched): buy TMFJ6 filled at 48716, ack 0004, 6.3 s from the call to the
  confirmed fill; the broker's position showed it **12.0 s** after the send marker; close (sell, `"1"`)
  filled at 48712, 5.2 s; position flat **10.9 s** after the marker; the worker snapshot caught up
  6.0 s after each. (`ORDER_SETTLE_S` raised from 10 to 20 s on these numbers.)

Trading-layer checklist (`venue-onboarding.md` §3):
| item | state |
|---|---|
| confirmed fills reported (not intent), single market IOC buy + close | ✓ live 10-02 |
| close-only (`"1"`) close of a held position, snapshot-checked | ✓ live 10-02 |
| HALT blocks every order (closes only in the user's explicit close); restart gate; audit trail | ✓ tests (no live HALT run) |
| unit = 口, canonical TXF/MXF/TMF ↔ month code | ✓ live (TMFJ6) |
| IOC not filled → cancel report | ✗ never observed |
| partial fills | ✗ not seen |
| order recovery after a restart (`query_reply` / `query_match`) | ✗ 0 rows on the test host, untried live |
| settlement day (10-21) and holiday-shifted settlement | ✗ |
| production `"1"` with nothing to close | ✗ untried (test host accepts it) |
| the broker's text for a wrong password | ✗ |
| `dwamt` as a deposit/withdrawal source | ✗ needs a day with a real flow |
| limit layer / execution styles | not shipped (chase falls back to market) |

## Still unverified

Margin fields other than `optequity` against the app; `dwamt` as a flow source; whether production refuses a close-only (`"1"`) order with nothing to close; the broker's text for a
wrong password (so `PASSWORD` is classified from it, not counted as `UNKNOWN`);
partial fills and the IOC-cancel report; order recovery after a restart (`query_reply` /
`query_match`); behaviour on a real settlement day and on holiday-shifted settlements; production
connection/rate limits and IP registration; the worker's behaviour across weekends, and when 統一
takes logins again after the account window (one data point, 2026-11-05: a session read through
05:30–05:50, went stale across 06:00–07:30, and a login at 07:30 was refused as `UNKNOWN`); whether 統一
counts a timed-out login toward its three.
