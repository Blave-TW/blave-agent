# Turn Events — `done.awaiting`, `done.kinds`, session `waiting`, `form`, `answers`, `auto_iter`

Contract between the runtime (`runtime/agent_turn.py`), the api (`openclaw/webchat.py`), the web
workspace and the desktop shell. Each layer reads only this file, never another layer's code. The
runtime side ships first (api, then web / desktop, follow the same contract).

## The `<await/>` marker (model → runtime)

- Written by the model on its own line at the very end of the reply body — after an
  `<export … />` marker. A turn that writes `<await/>` carries no `<suggest>` block. Rule text lives
  in the runtime prompt (`_AWAIT_RULE`); nothing here needs the agent's attention.
- Meaning: the turn ends needing the user's answer to continue — a clarification question,
  options the user must pick from, information only the user has. Not for reporting results,
  suggestion chips, or chit-chat.
- It is a **model-declared** signal: it can be missed or over-used. No surface may infer waiting
  from the reply text (trailing question marks, option lists) — only from the fields below.
- The runtime strips every `<await…>` form (`<await/>`, `<await />`, `<await></await>`) in every
  sink: web (`WebSink`), desktop (`LocalSink`), scheduled reports (`ReportSink`), Telegram
  (`TelegramSink`); the session store and `main()`'s stdout take the stripped text. Streaming deltas
  may carry it briefly, exactly like `<suggest>`; `text_replace` (web / desktop) and the final
  Telegram edit replace it. `tests/check_await_marker.py` enumerates the sinks.

## `error.code` on phone turns (desktop shell → api `/oauth/desktop/relay/report`)

A desktop phone turn adds five codes to the runtime's fault codes. The api accepts them on relay
namespaces only and drops any other code, so a client falls back to `message`. Clients key their
own copy off the code; `message` stays the redacted engine text.

| `code` | Meaning |
|---|---|
| `no_credit` | Blave AI turn, the engine reported `API Error: 402` |
| `auth_invalid` | Blave AI turn, the engine reported `API Error: 401` or `403` |
| `engine_signed_out` | The user's own Claude Code or Codex reported `401` / `403`, or Claude Code's `Not logged in`, `Login expired`, `OAuth token revoked`, `Invalid API key · Please run /login`, `Please run /login` (Codex: runtime code `needs_login`) |
| `usage_limit` | Claude Code's `You've hit your … limit · resets …`, or Codex's `You've hit your usage limit …` (the runtime's `error` carries `reason: "limit"`) |
| `engine_missing` | The turn ended with `AGENT_BIN_MISSING` or `AGENT_BIN_DOWNLOADING` in its stderr tail |

- These failures arrive from the engine as `text` followed by `error` (`not_started` / `partial`).
  The shell classifies in its main process, because a phone turn often has no window open: it holds
  back text that could still be one of the above, anchored at the start of a text segment (a segment
  restarts at each running `tool`), and releases it as soon as it cannot match.
- Matched text is never sent, not even followed by `text_replace`: the api's fold ignores
  `text_replace`, so the text would stay in the history and the push excerpt.
- The code replaces the code of the `error` that follows. If the turn has no `error`, the shell
  sends one and no `done`.
- These codes apply only to a turn that has not started a tool. Once a `tool` has started, the turn
  may already have changed something (an order placed), so the `error` carries `partial` instead and
  no reason code: `partial` wins over all five. The matched text is still not sent.
- On the desktop the runtime's `error` may also carry `reason` (`limit`, `credit`, `plan`, `model`,
  `network`, `http4xx`, `wall_clock`) and `detail` (the engine's own message, up to 2,000 characters, not redacted).
  Both stay on this computer: the shell removes them before anything is relayed.
- Desktop only, never relayed: `engine_error` (`text`) follows a `text` that is the engine's own error
  message rather than a reply, and `done` carries `stopped: "time"` when the turn hit the 35-minute limit
  after it had already said something. A turn that hit it without a word ends with `error`, `code` `partial`,
  `reason` `wall_clock`.
- A bring-your-own API key turn (`apikey`) carries no code: its 401 / 402 are the provider's, not
  Blave's balance.
- `message_failed` is separate: that message never ran.

## `done` chunk (runtime → api `/report`; desktop stdout line)

```json
{"type": "done", "session_id": "<sid>", "awaiting": true, "kinds": {"backtest": 1, "files": 3, "unknown": 2}}
```

- `awaiting` — always present. `true` only when the marker was present **and** the turn was not
  stopped by the user. A failed turn sends `error`, not `done` (unchanged).
- `kinds` — always present. Count of tool calls per `kind` this turn, same vocabulary as the `tool`
  chunk's `kind` (`unknown` included). Counts only: no command, path, object or text. Purpose: measure
  the `unknown` share of the status-line classifier without reading transcripts. The api may log it as
  a metric event; no surface displays it.
- Both fields are additive: an older api or web ignores them.
- Before `done`, the runtime may send one more `text` after the last block, immediately followed by a
  `text_replace` (web / desktop): a marker-carrying block written before the last tool calls, put back
  in front of a short closing line that only points "above". A surface that honours `text_replace`
  shows that block first; a fold that ignores it keeps both, closing line first.

## `card` chunk (runtime → desktop stdout line only)

```json
{"type": "card", "session_id": "<sid>", "id": "data-access", "code": "denied" | "err005" | "err007"}
```

- The runtime reads the output of shell tools (`Bash` / `PowerShell` / `TaskOutput` / `BashOutput`;
  Codex `command_execution`'s `aggregated_output`), last 64 KB per result, and only when the shell set
  `BLAVE_DATA_ACCESS` (`agent_turn.data_access_hit`). File-reading tools never count, so reading
  `lib/data.py` does not trigger it. Cloud machines and a user's own `.env` key never set the flag.
  - `denied` — flag `0` and a `DataAccessError:` traceback line or `lib/data._NO_ACCESS_MSG`.
  - `err005` / `err007` — flag `1` and an api 403 body as `lib/data` prints it in a chat turn
    (`403 Client Error … — {"error_code":"ERR007",…` or `HTTP 403: {"error_code":"ERR005",…`). A bare
    `ERR007` in a document does not count.
- At most one per turn, sent right before `done`; `err005` beats `err007` beats `denied`. Not sent on
  a failed turn (`error`) or a turn the user stopped.
- The desktop shell draws the data card from it; the model's `<blave-card:data-access/>` marker stays
  as the fallback for older runtimes. An older shell ignores the type. The phone relay does not forward
  it (`relay.js` `TURN_TYPES`).

## Desktop first run: `--first-run` turns and the `first_run_none` chunk (runtime → desktop stdout line only)

- The desktop shell passes `--first-run=official:<id>` / `web:<market>` / `scratch:<market>` only on the
  new-install conversation, until a local strategy has a backtest. Only `LocalSink` reads it; an odd value
  is ignored. Rules: `agent_turn.first_run_rule`.
- On a `web:*` turn the data-access card is not sent and the `<blave-card:data-access/>` marker is removed.
- When the web search found no usable idea, the model writes `<first-run-none/>` on its own line. The
  runtime always removes it from the text; on a `web:*` turn that was not stopped and drew no answer
  buttons it sends, right before `done`:

```json
{"type": "first_run_none", "session_id": "<sid>"}
```

- The desktop shell draws two buttons under the reply: search again (same sentence, `web:<market>`) and
  build from scratch (`scratch:<market>`). An older shell ignores the type. The phone relay does not
  forward it.

### Making it the user's own: `first_change`, `--first-change`, `first_compare`

- When a first-run turn produced its first backtest (read from this turn's iterate ledger and the version
  index, not from the reply), the runtime sends two concrete changes right before `done`, with
  `awaiting: false`. For an official strategy the labels come from `agent_turn.FIRST_CHANGES` (an id
  outside the table sends nothing); for a web idea they are the two lines the model wrote in `<answers>`.
  `strategy` and `version` are the backtest they start from:

```json
{"type": "first_change", "src": "official:102", "strategy": "<folder>", "version": 1, "items": ["…", "…"], "session_id": "<sid>"}
```

- Pressing one sends its label as the user's message with `--first-change=<src>:<1|2>`. Only `LocalSink`
  reads the flag; an odd value, an id outside the table or an original that is no longer on this computer
  is ignored and the turn runs as a normal one. Rules: `agent_turn.first_change_rule` (one change, one
  backtest, the result stays even when it is worse; an official original is never edited).
- The official original is held for that turn (`agent_turn.FirstBaseGuard`): its folder is closed to the edit
  tools, and at the end of the turn any of its `.py` files this turn's own tool calls changed is put back to what
  it was when the turn started. A change that cannot be told apart from the user's own is left as it is.
- When that turn backtested exactly one new version, the runtime sends it before `done`. Not sent when the
  original's code changed during the turn, or when `strategy.py` is no longer the code of that version:

```json
{"type": "first_compare", "src": "official:102", "n": 1, "strategy": "<folder>", "version": 1, "session_id": "<sid>"}
```

- The desktop shell compares the two version files over the dates both cover and writes the sentence itself
  (`shell/firstrun.js` `compareOf`); two versions whose code differs only in its text (name, `DESCRIPTION`,
  `VERSION_NOTE`, `LOGIC`, comments) get no card. An older shell ignores both types; the phone relay does not forward them.

## `error.code` `no_credit` (runtime fault code)

- A turn that started no tool and hit the Blave AI proxy's 402 (`API Error: 402`,
  `api_error_status` 402, or `INSUFFICIENT_CREDIT`) carries `code: "no_credit"`; it used to be
  `not_started`. Web draws the card / top-up card from the code; an older web falls back to `message`.
  A turn that already ran a tool still carries `partial`.
- The api forwards it to web only once `no_credit` is in `openclaw/webchat.py` `FAULT_CODES`; until
  then `/report` drops the code and web shows `message`.

## api (`openclaw/webchat.py`) — to follow

- `/report` rebuilds `done` from validated fields only: `{"type": "done", "session_id": …,
  "awaiting": bool}`; `kinds` keys must be in `TOOL_KINDS`, values small non-negative ints, otherwise
  the field is dropped (never forwarded raw).
- `awaiting is True` → `hset(<session hash>, "waiting", <ts>)`; otherwise `hdel`. Stored on the
  session hash, **not** on turnactive (turnactive is deleted when the turn is done).
- `/send` into that session → `hdel waiting`. Deleting the session deletes the hash.
- `_publish_session_meta` gets an op `"waiting"` with `{"waiting": bool}` so every open tab updates.
- `/sessions` items gain `"waiting": bool` next to `{id, title, last_activity, created_at, state}`.
  `state` is unchanged (whether a turn is running); `waiting` is independent of it; never add it to
  `TURN_STATE_REPORTS`.

## web / desktop — to follow

- Conversation list shows "waiting for you · {time}" only when `waiting` is true (from the list
  payload or a `session_meta` op); the header hint counts them. Never derived from text.
- Row meta priority (design canon): replying > waiting for you > queued > done, unseen > draft > time.
- Desktop shell reads `awaiting` from the `done` line on stdout and keeps its own per-conversation
  store; the api fields above do not apply to it.

## The `<form>` block and `form` chunk (clarify form, agent-written)

- Written by the model when this turn's rule (`_FORM_RULE`, attached on every turn a person is in —
  web, desktop, phone, Telegram; not scheduled, not the desktop first-run turn) asks for it: the user
  wants a new strategy and has not said how it enters and exits. The agent picks the questions and
  options. Shape: a one-sentence body, then `<form>` alone on a line, lines starting with `?`
  (question) and `-` (option, the first one is the agent's recommendation), `</form>` alone on a
  line, then `<await/>`; no `<suggest>`. The last complete block in a reply counts.
- Parsing, dropping and the text version are in `runtime/form_ask.py`; `tests/form_ask_vectors.json`
  pins every result and the api history fold runs the same file. In order:
  1. Strip and skip blank lines; drop paired `**` `__` and backticks; drop a trailing `？` `：` from
     questions. Any other line (numbering, a sentence, JSON) → no card, the block is pasted as written
     (`form_bad: shape`).
  2. A question whose text or any option asks about orders, amounts, purchases, card binding, keys
     (`money`) or stopping a running strategy, closing current positions, lifting a halt (`stop`) is
     dropped whole; the question and each option are also read together. Exit rules (a time or a market
     condition) stay. All dropped → no card, no text version, the body ends with a fixed sentence
     (`form_bad: gone`); some dropped → the rest is drawn (`form_bad: act`).
  3. Limits: 1–5 questions, 2–6 options (surfaces add 「其他，自己描述」 as the last one), question 1–40
     and option 1–32 code points, no characters nobody sees (`HIDDEN` in `form_ask.py`: Cc, Cf, default
     ignorables, U+2800; the same table is `hidden` in the vectors; U+FE0F, the emoji-style selector, is
     shown as written and removed before comparing), no duplicates after NFKC + lower-case + collapsed
     spaces. Out of limits → text version (`form_bad: count` / `len` / `char` / `dup`).
- Card or text: the card is drawn only when the surface passed `--form-ask` (desktop) or
  `context.form_ask: true` (web; `web_bridge` takes the value `true` itself). Everything else —
  Telegram, phone turns, a web page that sends only the old `clarify_form`, a stopped turn, the turn
  right after a form (`form_bad: again`) — gets the text version after the body:

```
標的
- QQQ（建議）
- SPY

回「好」就照建議，或直接打字。
```

  English when the questions have no Chinese: ` (recommended)` and `Reply "OK" to use the
  recommended ones, or just type.` The pasted-as-written fallback has no last line.

```json
{"type": "form", "session_id": "<sid>", "id": "ask",
 "questions": [
   {"q": "標的", "options": ["QQQ", "SPY"]},
   {"q": "怎麼進出場", "options": ["站上長期均線才持有", "跌深了才買"]}
 ]}
```

- No keys: order is identity, `options[0]` is the recommendation. A drawn form forces
  `done.awaiting = true` and no `suggestions` chunk follows.
- Order on the wire: `text_replace` → `export` → `form` → `handoff` → `answers` → `suggestions` → `done`.
  Not sent when the turn was stopped or failed.
- History (session store, api history, phone): the body plus the text version, never the card.
- The sentence a submitted form sends: one `題目：答案` line per question (full-width colon when the
  question has Chinese, `: ` otherwise); typed text with line breaks starts on the next line. The next
  turn gets the answer rule instead of `_FORM_RULE`; after a stop, a resend that starts with a
  question and a colon still counts (`session_meta.form_ask`).
- `done.form_bad` — the first reason this turn's form is not a clean card: `shape` / `gone` / `act` /
  `count` / `len` / `char` / `dup` / `again`. Absent when the form is clean, there is no form, or the
  turn was stopped. The desktop shell logs `clarify_bad` from it; the api drops it when it rebuilds
  `done` (nothing else reads it yet).
- Old runtimes still send `{"id": "txf_backtest", "questions": [{"key", "options", "value", …}]}`;
  the api keeps accepting that shape until the fleet has moved, and new surfaces draw both.
- Ship order: api first (an old api refuses the new chunk whole, so the card never shows), then web,
  then the runtime.

### api (`openclaw/webchat.py`)

- `_clean_turn_text` runs the same steps on the raw text deltas (it never sees `text_replace`):
  block → body + text version, or pasted block, or fixed sentence; meta sentence dropped; linear scan.
- `/report` rebuilds `form` from validated fields only. New shape: `id` `ask`; 1–5 questions; `q`
  1–40, each option 1–32 code points; 2–6 options; no `HIDDEN` character; no duplicates (same
  normalisation as above). Old shape: `id` `[a-z_]{1,24}`; `key` `[a-z_]{1,16}`; 1–7 `options` `[a-z0-9_]{1,16}`;
  `value` in `options`; `note` only `nodata` / `nodata_signed_out`; `years` keys `[a-z0-9_]{1,16}`,
  values ints 1900–2100. Any field out of shape → `400 invalid form chunk`, nothing published. No
  `session_id` → dropped like every per-turn chunk. The desktop relay does not carry it.

## The `<answers>` block and `answers` chunk (answer buttons)

- Written by the model only when this turn's rule (`_ANSWERS_RULE`, attached per turn when the surface
  passes `--answer-buttons`) asks for it: one question, 2–4 mutually exclusive answers. Shape: the body is
  the question alone, then `<answers default="N">` with one option per line, then `<await/>`; no
  `<suggest>`, no `<form>`. Options are never numbered; `default` (1-based) is the option the agent
  recommends, preselected on screen (Wei 11-20). Never for orders, starting or resuming trading, going live,
  amounts, purchases, card binding or charges (rule text only; surfaces cannot tell).
- The runtime keeps the last complete block (`_ANSWERS_BLOCK_RE`) and strips every block plus an
  unclosed tail (`_ANSWERS_OPEN_TAIL_RE`) in every sink. Leading `-•*‧·` and blank lines are dropped;
  nothing is cut or padded. A `default` past the last option is dropped (the options stay).
- Valid = the turn has `<await/>`, no `form` chunk, was not stopped, the surface passed the flag, and
  the lines are 2–`ANS_MAX_ITEMS` (4), each 1–`ANS_MAX_CHARS` (32) code points (`Array.from`), no
  control or format characters (Unicode Cc/Cf), no duplicates. Valid → the chunk is sent and no `suggestions` chunk follows.
  Anything else → no chunk, and the options are appended to the reply as a plain `- ` list, the default
  one tagged 「（建議）」 / " (recommended)" (the rule keeps them out of the body, so they must not vanish).
  `TelegramSink` always appends the list.
- History: the session store (desktop reload, phone relay, next turn's context) gets the reply plus
  the same plain list even when the chunk was sent; the buttons live in memory only.
- Surfaces: desktop shell passes `--answer-buttons` except on phone turns; web sends
  `context.answer_buttons: true`, the api forwards it untouched, `web_bridge` passes the flag only when
  the value is `true` itself. Telegram never. Without the flag the model keeps a plain list with the
  recommended option marked (`AGENTS.md` › Response Style).
- The two limits and both regexes are the same on runtime, desktop and web
  (`tests/check_web_desktop_parity.js`). Streaming deltas may carry a half block; surfaces hide it
  (desktop `LIVE_TAIL_TAGS` / `ANS_OPEN_TAIL`).

```json
{"type": "answers", "session_id": "<sid>", "items": ["重跑回測", "先不要"], "default": 1}
```

- `default` is optional; surfaces that do not know it draw the group without a preselected option.

### api (`openclaw/webchat.py`)

- `_clean_turn_text` turns the last complete `<answers>` block into the same plain list (other blocks
  and an unclosed tail are dropped), so web reloads and the phone see the options.
- `/report` rebuilds `answers` from validated fields only with the same limits; `default` kept only when
  it is an int within the list; anything else out of shape → `400 invalid answers chunk`, nothing
  published. The desktop relay does not carry it.
- Ship order: api first (an un-updated api forwards the raw block into history and drops the chunk).

## `auto_iter` chunk (auto-iterate session end; telemetry only)

```json
{"type": "auto_iter", "session_id": "<sid>", "done": "full.good", "rounds": "4_6", "scanned": 1, "pinned": 0}
```

- Sent by the runtime right before `done`, once per auto-iterate session the turn ran (`lib/iterate.py`),
  after the runtime closed any session still open (`python -m lib.iterate close-turn`). A session with only its
  baseline backtest and no parameter scan is closed without a line. Not on scheduled turns, not on Telegram.
- A stopped turn (`user`) is closed as it stands — no revert, no quiet rerun — and the runtime sends `ping`
  every second while the close runs (the desktop shell kills a runtime silent for 5 s after Stop). A pinned
  session (`lib.iterate pin`) is the exception: round 0's code and `current` come back without a rerun, one
  line of kind `iterate_pin_restore` goes into `state/version_events.jsonl` (a pin that could not be kept writes kind
  `iterate_pin_missed` instead), and every entry on close-turn's JSON line (still a list) carries `"pinned": 0|1` and `"scanned": 0|1`,
  a restored one also `"name"` and `"restored": <n>`. Only runtime 1.1.198 on reruns those and tells the next turn:
  before it the stopped turn's assistant row is stored after the close, so the next turn's `since` drops the line,
  and nothing reruns; older runtimes send the chunk as before.
- `done` = `<tier>.<stop>`: tier `basic` | `full`; stop `good` | `cap` | `time` | `steps` | `credit` | `user` |
  `fault` | `done`. `rounds` = logic rounds after round 0, bucketed `0` | `1` | `2_3` | `4_6` | `7_10`.
- `scanned` (a parameter scan ran this turn, before or inside the session) and `pinned` (`lib.iterate pin`): `0` | `1`,
  both optional (an older workspace lib prints no `scanned`). api: a bad value drops that field only.
- Desktop: the shell's main process records `auto_iter_done {r}` and `auto_iter_rounds {n}` and does not pass it
  to the window. The phone relay does not carry it.
- api `/report`: values outside the two lists → `400 invalid auto_iter chunk`; otherwise one `agent_event`
  (`auto_iter_done`, excluded from the workspace timeline), never published, never in history. Ship order: api
  first (an un-updated api answers 400 for an unknown chunk type, which the runtime only logs).

## Status-line phases (`kind`) — notes for the phase table

- `live_tick` is its own phase ("running a strategy"): running a strategy that is in the 下單設定
  is a real live tick, never a backtest. Phase tables must not fold it into "running a backtest".
- `python3 manager/management_backtest.py …` (portfolio backtest) → `backtest` (no object).
- A wrapper that runs `strategies/<x>/strategy.py` — `python3 tmp/bt.py`, `sh tmp/run.sh`,
  `python -c` / heredoc — → `backtest`, or `live_tick` by the same rule as a direct run
  (`BLAVE_MODE` on the command line or inside the script wins; otherwise membership in the 下單設定).
