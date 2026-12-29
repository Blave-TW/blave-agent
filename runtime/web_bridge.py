"""
Web bridge: the website-chat counterpart to telegram_bridge.py. Long-polls the
Blave web-chat transport (api/openclaw/webchat.py) for messages the website
queued for this machine, and spawns one agent_turn.py per message with web
delivery (chunks POSTed back to /report, browser reads them over SSE).

Several conversations (sessions) at once (chat-sessions spec-c §3.4): the poll
loop only receives and files each message into its session's local FIFO; a
dispatcher starts turns while a machine-wide slot is free (turn_slots — the
tier's cap, shared with telegram_bridge, none under the memory floor), one at a
time per session, sessions in parallel. What cannot start is reported to the
api as `turn_state: queued` (the browser draws the queued row), `running` when
it starts, `done` when it ends. The FIFO lives on disk (state/web_queue.json):
a message is ACKed the moment it is filed — the api's 60s lease would
otherwise redeliver anything queued longer than that — and a bridge restart
resumes the queue in order.

Same trust model as the LLM proxy: this machine authenticates with its own
proxy-{ttyd_password} (BLAVE_PROXY_TOKEN), which the transport resolves to this
user's id — so /poll only ever yields this user's messages.

agent_turn.py is resolved relative to THIS file so a version deploy (symlink
swap, see updater.py) picks up the matching agent_turn.py on the next spawn.
"""
import base64
import collections
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

import atomic_file
import model_prefs
import command_listener
import portfolio_reporter
import strategy_reporter
import turn_slots
import turn_stop

BASE = os.environ.get("BLAVE_AGENT_BASE") or (
    r"C:\blave-agent" if os.name == "nt" else "/opt/blave-agent"
)
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))

API_BASE = os.environ.get("BLAVE_CHAT_API_BASE", "https://api.blave.org/openclaw/chat")
# lease=1: delivered messages stay recoverable server-side until we ACK at spawn —
# without it, a message claimed right before a release swap killed this process was
# gone forever (user watched「思考中」until the watchdog gave up; 07-28 實踩).
# att=2: this bridge files an `attachments` list; the api only sends 2+ files to a machine
# that declared it, and tells the user to send one at a time otherwise.
# wd=1: this bridge answers the `withdraw` control message; the api refuses /withdraw for
# a machine that did not declare it (an old bridge would discard it silently).
POLL_URL = f"{API_BASE}/poll?lease=1&att=2&wd=1"
ACK_URL = f"{API_BASE}/ack"
REPORT_URL = f"{API_BASE}/report"
PROXY_TOKEN = os.environ.get("BLAVE_PROXY_TOKEN", "")

AGENT_TURN_SCRIPT = os.environ.get("BLAVE_AGENT_TURN_SCRIPT", f"{_THIS_DIR}/agent_turn.py")
PYTHON_BIN = os.environ.get("BLAVE_AGENT_PYTHON") or (
    rf"{BASE}\venv\Scripts\python.exe" if os.name == "nt"
    else f"{BASE}/venv/bin/python3"
)
HEARTBEAT_PATH = os.environ.get("BLAVE_AGENT_WEB_HEARTBEAT", f"{BASE}/state/web_heartbeat")

# 附件落地位置——WORKSPACE 解析跟 agent_turn.py 一致,agent 的 cwd 就是 workspace,
# 訊息裡給相對路徑 tmp/inbound/... 它自己 Read 得到
WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", f"{BASE}/workspace")
INBOUND_DIR = f"{WORKSPACE}/tmp/inbound"
# a MultiCharts workspace holds broker account fields: only that tool reads it (= shell/attach.js NOTE_WSP)
WSP_READ = "請用 python3 -m lib.mc_import 讀，不要直接打開"
# 本地佇列落盤:{"v": 1, "queues": {session_id: [entry, ...]}}。附件在收件時就落到
# tmp/inbound、entry 只存檔名,所以這個檔永遠很小。
QUEUE_PATH = os.environ.get("BLAVE_AGENT_WEB_QUEUE", f"{BASE}/state/web_queue.json")
# Per-turn Stop flag files (turn_stop.ENV): created when the inbox `interrupt` for a
# running session arrives, removed when the turn ends.
STOP_DIR = f"{BASE}/state/turn_stop"

# 派工狀態。_lock 罩住 _queues / _running / _queued_at 三張表;_wake 由「收到新訊息」
# 「一輪結束」叫醒 dispatcher,DISPATCH_TICK 兜底(記憶體門檻幾秒後重試、排隊續命)。
_lock = threading.Lock()
_queues = {}      # session_id -> [entry, ...]  尚未開跑的訊息,同 session 嚴格序列
_running = {}     # session_id -> {"slot": path, "since": ts}  進行中的回合(取代舊的 _current_session)
_queued_at = {}   # session_id -> 上次回報 queued 的時刻
# 收過的 message_id(最近 SEEN_MAX 個):api 在 ack 沒送達時會於租約到期後重送同一則
_seen = collections.OrderedDict()
SEEN_MAX = 200
_wake = threading.Event()
DISPATCH_TICK = 5
# api 的 turnactive TTL 是 180s、靠 chunk 續命;排隊中的 session 沒有 chunk,所以每分鐘
# 重報一次 queued,否則清單上的「排隊中」會在三分鐘後自己消失。
QUEUED_REFRESH = 60

# sync_strategies 的序列化鎖:turn-end、command-applied、下面的變化偵測 thread
# 三個來源共用一把,兩份掃描+上報永遠不會交疊(同一份 stats.json 掃到一半)。
_sync_lock = threading.Lock()
# 最近一次 sync_strategies 實際起跑(拿到鎖、開掃)的時刻。watcher 用它清帳:
# 變動發生在這個時刻之前 → 那次 scan 已把變動收走,pending 的 dirty 不必再開一發
# (沒有這條,幾乎每個改策略的回合都會 turn-end + watcher 各 sync 一次,degraded
# 網路下兩份排隊最壞 ~180 秒 > watchdog STALE_THRESHOLD 120 秒——uid=32321
# 「turn-end chunk 沒送出去就被重啟」的復刻路徑)。並行之後 turn-end 也用同一條
# 去重:回合結束後若已有一次 sync 起跑,這輪的變動已被收走,不再開一發。
_last_sync_started = 0.0
# 同上,但只記「沒藏 newborn」的那幾次(turn-end)。turn-end 的去重只能被這種 sync 取代:
# 被一次藏 newborn 的 watcher/command sync 取代,剛結束那輪建的檔就會從側欄消失。
_last_full_sync_started = 0.0
_portfolio_lock = threading.Lock()
_last_portfolio_started = 0.0

# 一輪的硬上限。參數掃描是網格搜尋(每組都回測),600s 常常不夠——真正的煞車
# 是 agent_turn 自己的 max_budget_usd/max_turns,這裡只防永久卡死。
# 必須嚴格大於 agent_turn 給 Bash 工具的 30 分鐘上限(一支前景跑滿的回測 +
# 模型往返 + 摘要壓縮),否則照規則前景跑的大回測會在這裡被殺(2026-08-22 稽核)。
TURN_TIMEOUT = 2100
# 掃描期間 agent 跑一條長 bash,中間完全不會有 chunk;前端看門狗會誤判成
# 「機器死了」。每分鐘送一個 ping 讓它知道還活著(前端只用來重置計時,不顯示)。
PING_INTERVAL = 60
# 連續幾次 TLS 憑證驗證失敗就自我了斷,讓服務管理器重拉。Windows 冷機的 Schannel
# root store 只帶 ~33 張憑證、其餘 root 要等第一次 Schannel 驗證才下載,而 python
# 的 SSL context 在 process 啟動時就固定——first-boot 事後補進系統的 root,對已經
# 在跑的這個 process 永遠不可見,它會一路 CERTIFICATE_VERIFY_FAILED 到有人重啟
# (1.0.71 image 實測)。憑證以外的錯誤不算,計數歸零。
TLS_FAIL_LIMIT = 5

# 視圖代號的形狀。api 端(openclaw/webchat.py `_clamp_viewing_context`)已經剪過一次,
# 這裡再驗一次不是重複:runtime 5 分鐘自動全機隊更新、api 部署是手動的,新 runtime
# 完全可能在還沒部署剪裁的 api 上跑,而這個字串直接進 LLM prompt 也直接進 argv。
_VIEWING_VIEW_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


def poll_once():
    """One long-poll (blocks up to ~25s server-side). Returns the message list."""
    req = urllib.request.Request(POLL_URL, headers={"x-api-key": f"proxy-{PROXY_TOKEN}"})
    with urllib.request.urlopen(req, timeout=35) as resp:
        return json.loads(resp.read()).get("messages", [])


def ack_message(message_id):
    """Confirm we hold this message — the server drops its recovery lease.
    Called once it is filed in the on-disk queue (NOT at turn end: a mid-turn death
    must not replay a half-executed message; and NOT at spawn any more: a message
    queued locally for over the 60s lease would be redelivered and run twice).
    Best-effort: on failure we process anyway (worst case the lease expires and the
    message redelivers once — visible, unlike a lost one)."""
    if not message_id:
        return
    try:
        req = urllib.request.Request(
            ACK_URL, data=json.dumps({"message_ids": [message_id]}).encode(),
            headers={"Content-Type": "application/json",
                     "x-api-key": f"proxy-{PROXY_TOKEN}"},
        )
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:
        print(f"[web_bridge] ack failed for {message_id}: {e}", file=sys.stderr)


def sync_strategies(since=None, include_newborn=False):
    """Right after a turn (which is when the agent may have created/deployed a
    strategy), push the fresh list two ways: a live chunk on the chat stream so
    the open workspace updates the left rail instantly, and the cache so a page
    reload is fresh too. The timer (strategy_reporter) is only a slow fallback.

    序列化:三個呼叫源(turn-end / command-applied / 變化偵測 thread)共用
    _sync_lock,不讓兩份 scan+report 交疊。`since`(turn-end 用):這個時刻之後已經
    有一次 sync 起跑就略過——兩條回合前後腳結束時第二份只是重複上報。

    include_newborn(只有 turn-end 傳 True):回合結束了,這輪寫的檔不會再被改,不必
    再藏 15 秒;watcher / command 的時間點檔案可能正寫到一半,照藏。"""
    with _sync_lock:
        last = _last_full_sync_started if include_newborn else _last_sync_started
        if since is not None and last >= since:
            return
        _sync_strategies_locked(include_newborn)


def _sync_strategies_locked(include_newborn=False):
    global _last_sync_started, _last_full_sync_started
    _last_sync_started = time.time()
    if include_newborn:
        _last_full_sync_started = _last_sync_started
    try:
        strategies = strategy_reporter.scan(include_newborn)
    except Exception as e:
        print(f"[web_bridge] strategy scan failed: {e}", file=sys.stderr)
        return
    # 順序重要:先寫快取(含圖)、再推 live chunk。瀏覽器收到 chunk 後幾秒會
    # refetch 快取補圖——倒過來的話 refetch 會跟快取寫入競速,輸了圖就不出現
    # (實測撲空過)。
    # cache: WITH images(這條走 8000 端點,沒有串流的 2MB 上限)。回合中產生
    # 的圖表因此在回合結束當下就進快取,不用等 2 分鐘的 timer。
    try:
        sigs = strategy_reporter.attach_images(strategies)
        # record=False: this process and the timer's oneshot both report, and they share
        # the "what has the api already got" ledgers with no lock between them. The
        # long-lived one sends but does not write them (see strategy_reporter._send_one);
        # the cost is the timer re-sending these once within two minutes.
        strategy_reporter.report_cache(strategies, token=PROXY_TOKEN, image_sigs=sigs,
                                       record=False)
    except Exception as e:
        print(f"[web_bridge] strategies cache update failed: {e}", file=sys.stderr)
    # live: goes through the SSE stream the browser already has open (2MB /report cap
    # — live_chunk drops images and, when needed, the heavy backtest arrays; the browser
    # refetches the full cache a few seconds after this chunk).
    chunk = strategy_reporter.live_chunk(strategies)
    if chunk is None:
        print("[web_bridge] strategies chunk over the /report cap, not sent", file=sys.stderr)
        return
    chunk = json.dumps(chunk).encode()
    req = urllib.request.Request(
        REPORT_URL, data=chunk,
        headers={"Content-Type": "application/json", "x-api-key": f"proxy-{PROXY_TOKEN}"},
    )
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        print(f"[web_bridge] strategies chunk push failed: {e}", file=sys.stderr)


def sync_portfolio(since=None):
    """Same idea for the 投資組合 view: a turn is the only thing that changes
    weights / members / capital, and waiting for the 2-minute timer leaves the
    user reading pre-turn numbers long enough to redo the operation. Cache only,
    no stream chunk — that view refetches the cache itself after a turn, and its
    payload (per-allocator backtest series) does not belong on the 2MB-capped
    /report. Same lock + `since` dedup as sync_strategies now that turns end in
    parallel."""
    global _last_portfolio_started
    with _portfolio_lock:
        if since is not None and _last_portfolio_started >= since:
            return
        _last_portfolio_started = time.time()
        try:
            portfolio_reporter.report(portfolio_reporter.build_report(reporter="web_bridge"), token=PROXY_TOKEN)
        except Exception as e:
            print(f"[web_bridge] portfolio report failed: {e}", file=sys.stderr)


def _post_chunk(chunk, log=False):
    """Best-effort POST of one chunk to the web-chat transport."""
    try:
        req = urllib.request.Request(
            REPORT_URL, data=json.dumps(chunk).encode(),
            headers={"Content-Type": "application/json",
                     "x-api-key": f"proxy-{PROXY_TOKEN}"},
        )
        body = urllib.request.urlopen(req, timeout=5).read()
        if log:
            print(f"[web_bridge] chunk {chunk['type']} → {body[:60]}", file=sys.stderr)
    except Exception as e:
        if log:
            print(f"[web_bridge] chunk {chunk['type']} FAILED: {e}", file=sys.stderr)


def report_turn_aborted(session_id, message=None):
    """Tell the browser the in-flight turn died, so the UI stops spinning. Called
    on SIGTERM (systemd stop/restart — e.g. a release swap) and on the turn
    timeout; without it the user just watches 「思考中」forever with no reply
    and no error."""
    _post_chunk({"type": "error", "session_id": session_id,
                 "message": message or "這輪處理被中斷了（機器剛更新或重啟），請再問一次。"},
                log=True)
    _post_chunk({"type": "done", "session_id": session_id}, log=True)


# 撞名時 `<秒>_` 前綴最多往後試幾秒;同一秒進來好幾個同名檔(多檔、連續重傳)時才會用到
SAVE_PREFIX_TRIES = 5


def save_attachment(attachment):
    """把 /send 帶來的 inline base64 附件落地,回傳最終檔名(相對 tmp/inbound/);
    失敗回 None。VM 端不盲信 api——檔名再消毒一次、decode 失敗當接收失敗。
    `[` `]` 換成 `_`:檔名會包進給 agent 的 [用戶傳了檔案：…] 那行,`]` 會提早收尾。"""
    try:
        name = "".join(
            c for c in os.path.basename(str(attachment.get("name") or "")) if ord(c) >= 32
        ).replace("[", "_").replace("]", "_")
        if not name or name in (".", ".."):
            raise ValueError("empty attachment name")
        data = base64.b64decode(attachment.get("data") or "", validate=True)
        os.makedirs(INBOUND_DIR, exist_ok=True)
        path = os.path.join(INBOUND_DIR, name)
        if os.path.lexists(path):
            now = int(time.time())
            for i in range(SAVE_PREFIX_TRIES):
                prefixed = f"{now + i}_{name}"
                path = os.path.join(INBOUND_DIR, prefixed)
                if not os.path.lexists(path):
                    name = prefixed
                    break
            else:
                raise FileExistsError(f"{name}: every prefixed name taken")
        with atomic_file.replacing(path, "wb") as f:
            f.write(data)
        return name
    except Exception as e:
        print(f"[web_bridge] attachment save failed: {e}", file=sys.stderr)
        return None


# Who sent the turn (spec mobile-agent-chat-mvp §2.8): the api writes context.origin itself
# ("web" from the work page, "app" from the phone). Anything else — an old api that sends
# nothing, a value we do not know — counts as web.
TURN_ORIGINS = ("web", "app")


MAIN_MARKETS = ("crypto", "twstock", "txf", "usstock")


def turn_origin(value):
    return value if value in TURN_ORIGINS else "web"


def run_agent_turn(session_id, message, viewing_strategy=None, viewing_tab=None,
                   attachment_names=None, viewing_view=None,
                   ui_lang=None, stop_file=None, suggest_mode=None, origin="web", form_ask=False,
                   main_market=None, answer_buttons=False):
    """Spawn one agent_turn.py and wait for it. The turn's slot is kept fresh by the
    keep_fresh thread (every slot in _running), not by this loop."""
    # 有任一張圖的輪由 resolve() 覆寫成 Claude(DeepSeek 相容端點不支援 image block)
    model = model_prefs.resolve(session_id, attachment_names)
    cmd = [
        PYTHON_BIN, AGENT_TURN_SCRIPT,
        f"--model={model}",
        "--delivery=web",
        f"--report-url={REPORT_URL}",
        # report token (== proxy token) is read from the inherited BLAVE_PROXY_TOKEN
        # env, not passed on argv (argv is visible in `ps`).
    ]
    if viewing_strategy:
        cmd.append(f"--viewing-strategy={viewing_strategy}")
    if viewing_tab in ("code", "data"):
        cmd.append(f"--viewing-tab={viewing_tab}")
    if isinstance(viewing_view, str) and _VIEWING_VIEW_RE.fullmatch(viewing_view):
        cmd.append(f"--viewing-view={viewing_view}")
    # 頁面 <lang>;白名單外當沒送(同 viewing_view:新 runtime 可能跑在還沒部署 clamp 的 api 上)
    if ui_lang in strategy_reporter.REPLY_LANGS:
        cmd.append(f"--ui-lang={ui_lang}")
    # 工作頁這一輪畫不畫建議;normal 與怪值都不帶(= runtime 預設),argparse 的 choices 才不會整輪 exit 2
    if suggest_mode in ("reduced", "off"):
        cmd.append(f"--suggest-mode={suggest_mode}")
    # 主要市場;all 與怪值不帶(api 送出前已用帳號值補過,這裡只防瀏覽器塞怪值)
    if main_market in MAIN_MARKETS:
        cmd.append(f"--main-market={main_market}")
    # 頁面畫得出 agent 出題的卡;只認 True 本身(context 是瀏覽器給的)。舊頁面只帶 clarify_form:不畫卡,runtime 接文字版
    if form_ask is True:
        cmd.append("--form-ask")
    # 頁面畫得出答案鈕;同上只認 True
    if answer_buttons is True:
        cmd.append("--answer-buttons")
    # `--` terminates options so a message starting with '-' (or literally '--help')
    # is taken as the positional arg, not parsed as a flag (which would silently
    # print help + exit 0 and the user would get nothing back).
    cmd += ["--", session_id, message]
    # origin goes by env, not argv: the desktop ships its own runtime, and a new flag would make an
    # older agent_turn's argparse exit 2. agent_turn only logs it.
    env = {**os.environ, "BLAVE_TURN_ORIGIN": turn_origin(origin)}
    if stop_file:
        env[turn_stop.ENV] = stop_file
    proc = subprocess.Popen(cmd, env=env)
    deadline = time.time() + TURN_TIMEOUT
    next_ping = time.time() + PING_INTERVAL
    while proc.poll() is None:
        time.sleep(1)
        now = time.time()
        # 心跳不在這裡跳了:回合現在跑在 worker thread,poll 迴圈沒有被擋住,由它每圈
        # 自己 touch;名額檔由 keep_fresh thread 負責。
        if now >= next_ping:
            _post_chunk({"type": "ping", "session_id": session_id})
            next_ping = now + PING_INTERVAL
        if now >= deadline:
            print(f"[web_bridge] agent_turn exceeded {TURN_TIMEOUT}s — killing",
                  file=sys.stderr)
            proc.kill()
            proc.wait(timeout=10)
            report_turn_aborted(
                session_id,
                "這輪跑太久被中止了（超過 30 分鐘）。可以把任務拆小一點再試，"
                "例如縮小掃描範圍或減少參數組合。",
            )
            return False
    if proc.returncode != 0:
        print(f"[web_bridge] agent_turn failed (exit {proc.returncode})", file=sys.stderr)
        return False
    return True


def touch_heartbeat():
    """寫不進去只印一行就算了,絕不讓例外往上竄:碟滿(workspace 跟 heartbeat
    同一顆)或 Windows 上 AV 暫時鎖檔時拋 OSError,例外會打死整個 poll 迴圈——
    on_term 是 signal handler 不會跑(瀏覽器卡在「思考中」)。心跳寫不進去本來就
    該由 watchdog 處理(它會照常判 stale 然後重啟),不該由對話陪葬。語意是「poll
    迴圈還活著」——只有那個迴圈 touch 它;回合與 sync 都在別的 thread,不代跳。"""
    try:
        os.makedirs(os.path.dirname(HEARTBEAT_PATH), exist_ok=True)
        with open(HEARTBEAT_PATH, "w") as f:
            f.write(str(time.time()))
    except OSError as e:
        print(f"[web_bridge] heartbeat write failed: {e}", file=sys.stderr)


def on_term(signum=None, frame=None):
    """systemd stop/restart (release swap, reboot…) while turns are running: tell
    the browser about each one before we go, or those conversations spin on
    「思考中」forever. Queued messages get no notice — they are on disk and resume
    in order when the bridge comes back.

    No _lock here: this runs in the main thread, which may be inside `with _lock:`
    (_ingest persisting the queue) when the signal lands — a non-reentrant lock would
    wait forever and systemd's SIGKILL would arrive with no notice sent. list() of a
    dict is one C call under the GIL, so the snapshot is still consistent."""
    sids = list(_running)
    for sid in sids:
        print(f"[web_bridge] SIGTERM mid-turn ({sid}) — telling the browser",
              file=sys.stderr)
        report_turn_aborted(sid)
    sys.exit(0)


# ── 佇列落盤 / 收件 / 派工 ────────────────────────────────────────────────────


def _load_queue():
    try:
        data = atomic_file.load_json(QUEUE_PATH, encoding="utf-8")
        queues = data.get("queues") if isinstance(data, dict) else None
        if not isinstance(queues, dict):
            return {}
        return {sid: [e for e in q if isinstance(e, dict)]
                for sid, q in queues.items() if isinstance(q, list) and q}
    except OSError:
        return {}
    except ValueError as e:
        # Unreadable JSON: keep the file for forensics instead of overwriting it on the
        # next _persist_queue — those were ACKed messages the api will never resend.
        bad = f"{QUEUE_PATH}.bad-{int(time.time())}"
        print(f"[web_bridge] queue file unreadable ({e}) — moved to {bad}", file=sys.stderr)
        try:
            os.replace(QUEUE_PATH, bad)
        except OSError as e2:
            print(f"[web_bridge] could not move queue file aside: {e2}", file=sys.stderr)
        return {}


def _persist_queue():
    """Caller holds _lock. Atomic (tmp + replace): a restart must never read half a
    file. Failure is logged and the queue lives on in memory — the message was
    already ACKed, and not running it is worse than losing it on a crash."""
    try:
        os.makedirs(os.path.dirname(QUEUE_PATH), exist_ok=True)
        with atomic_file.replacing(QUEUE_PATH, encoding="utf-8") as f:
            json.dump({"v": 1, "queues": {s: q for s, q in _queues.items() if q}}, f)
    except OSError as e:
        print(f"[web_bridge] queue persist failed: {e}", file=sys.stderr)


_last_pending_seq = 0


def _pending_ids(session_id):
    """Caller holds _lock. The ids still waiting in this session's queue — sent on every
    turn_state so the api can tell a reloaded page how many are lined up — and the
    snapshot's `pending_seq`. Chunks are POSTed outside the lock from several threads,
    so they can land out of order; the api keeps only the newest seq. Wall-clock based
    so a restarted bridge does not start below what the api already holds."""
    global _last_pending_seq
    _last_pending_seq = max(_last_pending_seq + 1, time.time_ns() // 1000)
    ids = [e.get("message_id") for e in _queues.get(session_id, []) if e.get("message_id")]
    return ids, _last_pending_seq


def _turn_state(session_id, state, **extra):
    with _lock:
        pending, seq = _pending_ids(session_id)
    _post_chunk({"type": "turn_state", "session_id": session_id, "state": state,
                 "pending_ids": pending, "pending_seq": seq, **extra},
                log=state != "running")


def _cancel_queued(session_id):
    """Withdraw a session's not-yet-started messages (Stop pressed while queued).
    A running turn is left alone here — _stop_running handles it. Returns the entries
    withdrawn (empty when nothing was)."""
    with _lock:
        if session_id in _running:
            return []
        dropped = _queues.pop(session_id, None)
        _queued_at.pop(session_id, None)
        if dropped:
            _persist_queue()
    return dropped or []


def _withdraw(session_id, target_id):
    """Withdraw ONE queued message, leaving the running turn and the rest of the queue
    alone. `running` when it has already started: nothing is stopped, the page offers
    Stop instead."""
    with _lock:
        if (_running.get(session_id) or {}).get("message_id") == target_id:
            result = "running"
        else:
            q = _queues.get(session_id) or []
            idx = next((i for i, e in enumerate(q) if e.get("message_id") == target_id), None)
            if idx is None:
                result = "not_found"
            else:
                q.pop(idx)
                if not q:
                    _queues.pop(session_id, None)
                    _queued_at.pop(session_id, None)
                _persist_queue()
                result = "withdrawn"
        pending, seq = _pending_ids(session_id)
        idle = session_id not in _running and not pending
    _post_chunk({"type": "withdraw_result", "session_id": session_id, "message_id": target_id,
                 "result": result, "pending_ids": pending, "pending_seq": seq}, log=True)
    if result == "withdrawn" and idle:
        # nothing left running or waiting: end the api's `queued` now, not at its TTL
        _turn_state(session_id, "cancelled", message_ids=[target_id])


def _stop_running(session_id):
    """Stop pressed on a running turn: create its flag file. turn_stop inside agent_turn
    sees it within a tick and kills the tool in flight — the /report piggyback alone
    waits for the next chunk, which a long backtest never sends."""
    with _lock:
        path = (_running.get(session_id) or {}).get("stop_file")
    if not path:
        return
    try:
        os.makedirs(STOP_DIR, exist_ok=True)
        open(path, "w").close()
    except OSError as e:
        print(f"[web_bridge] could not write stop flag for {session_id}: {e}", file=sys.stderr)


def _clear_stop_flags():
    """Startup: nothing is running yet, so every flag in STOP_DIR is left over (a turn
    that ended between _stop_running reading the path and creating the file, or a
    bridge killed mid-turn)."""
    try:
        names = os.listdir(STOP_DIR)
    except OSError:
        return
    for name in names:
        try:
            os.remove(os.path.join(STOP_DIR, name))
        except OSError:
            pass


def _ingest(m):
    """One inbox message → local queue (user_message) or control action. ACKs at the
    end, after the queue is on disk: from here the local FIFO is responsible, the
    api's lease only covers the window between claiming and filing."""
    mid = m.get("message_id")
    mtype = m.get("type")
    session_id = m.get("session_id") or ""
    if mtype == "interrupt":
        dropped = _cancel_queued(session_id) if session_id else []
        if dropped:
            _turn_state(session_id, "cancelled",
                        message_ids=[e["message_id"] for e in dropped if e.get("message_id")])
        elif session_id:
            _stop_running(session_id)
        ack_message(mid)
        return
    if mtype == "withdraw":
        target = m.get("target_id")
        if session_id and isinstance(target, str) and target:
            _withdraw(session_id, target)
        ack_message(mid)
        return
    if mtype != "user_message":
        ack_message(mid)  # discarding — release the lease
        return
    content = m.get("content") or ""
    # 2 個以上走 `attachments`(api 只送給 poll 帶 att=2 的 bridge),1 個照舊 `attachment`。
    # 清單形狀不對也不丟:每個壞元素算一個接收失敗,讓 agent 告訴用戶。
    files = m.get("attachments")
    if files is None:
        files = [m["attachment"]] if isinstance(m.get("attachment"), dict) else []
    elif not isinstance(files, list):
        files = [None]
    if not session_id or (not content and not files):
        ack_message(mid)
        return
    if mid and _already_have(mid):
        # The api redelivers a message whose ack never landed (failed POST, or killed
        # between persisting and acking) once its 60s lease runs out. Running it again
        # would be a duplicate turn; ack again so the lease is finally released.
        print(f"[web_bridge] duplicate delivery of {mid} dropped", file=sys.stderr)
        ack_message(mid)
        return
    attachment_names, notes = [], []
    for f in files:
        saved = save_attachment(f) if isinstance(f, dict) else None
        if saved:
            attachment_names.append(saved)
            note = f"[用戶傳了檔案：tmp/inbound/{saved}，請先讀取檔案內容再回應]"
            if saved.lower().endswith(".wsp"):
                note = f"[用戶傳了檔案：tmp/inbound/{saved}，{WSP_READ}]"
        else:
            # 接收失敗也照常跑 turn——讓 agent 告知用戶重傳,不准靜默吞掉
            note = "[用戶附了一個檔案但接收失敗，請告知用戶重傳]"
        notes.append(note)
    if notes:
        content = "\n".join([content] * bool(content) + notes)
    ctx = m.get("context") if isinstance(m.get("context"), dict) else {}
    entry = {
        "message_id": mid,
        "session_id": session_id,
        "content": content,
        "attachment_names": attachment_names,
        "viewing_strategy": ctx.get("viewing_strategy"),
        "viewing_tab": ctx.get("viewing_tab"),
        "viewing_view": ctx.get("viewing_view"),
        "ui_lang": ctx.get("ui_lang"),
        "suggest_mode": ctx.get("suggest_mode"),
        "main_market": ctx.get("main_market"),
        "form_ask": ctx.get("form_ask") is True,
        "answer_buttons": ctx.get("answer_buttons") is True,
        "origin": turn_origin(ctx.get("origin")),
        "ts": m.get("timestamp") or int(time.time() * 1000),
    }
    behind = None
    with _lock:
        if mid and mid in _seen:   # a redelivery that raced us through the attachment save
            dup = True
        else:
            dup = False
            # Lining up behind a turn or another waiting message: the dispatcher will not
            # report this session for up to QUEUED_REFRESH, so the new count goes now.
            behind = "running" if session_id in _running else (
                "queued" if _queues.get(session_id) else None)
            _queues.setdefault(session_id, []).append(entry)
            _remember(mid)
            _persist_queue()
            if behind == "queued":
                _queued_at[session_id] = time.time()
    ack_message(mid)
    if dup:
        print(f"[web_bridge] duplicate delivery of {mid} dropped", file=sys.stderr)
    elif behind:
        _turn_state(session_id, behind)


def _entry_attachment_names(entry):
    """Queue entries filed before 1.1.124 carry `attachment_name` (one string or None);
    web_queue.json can still hold them across the update that swapped this bridge in."""
    names = entry.get("attachment_names")
    if isinstance(names, list):
        return [n for n in names if isinstance(n, str)]
    name = entry.get("attachment_name")
    return [name] if isinstance(name, str) and name else []


def _remember(mid):
    """Caller holds _lock. Bounded: SEEN_MAX newest ids; the queue and the running
    turns are checked directly in _already_have, so the bound never lets a message
    that is still pending slip through."""
    if not mid:
        return
    _seen[mid] = None
    _seen.move_to_end(mid)
    while len(_seen) > SEEN_MAX:
        _seen.popitem(last=False)


def _already_have(mid):
    with _lock:
        if mid in _seen:
            return True
        if any(r.get("message_id") == mid for r in _running.values()):
            return True
        return any(e.get("message_id") == mid for q in _queues.values() for e in q)


def _worker(session_id, entry, slot):
    """One turn, on its own thread. Ends with the turn-end syncs the sequential loop
    used to run inline (portfolio first — the browser refetches it 3s after done,
    the strategies refetch waits for the chunk below)."""
    turn_end = None
    with _lock:
        stop_file = (_running.get(session_id) or {}).get("stop_file")
    try:
        # the id tells the api which queued message just started; it writes that one into
        # history now, so a reply never lands above the question it answers
        _turn_state(session_id, "running", running_id=entry.get("message_id"))
        run_agent_turn(session_id, entry.get("content") or "",
                       viewing_strategy=entry.get("viewing_strategy"),
                       viewing_tab=entry.get("viewing_tab"),
                       attachment_names=_entry_attachment_names(entry),
                       viewing_view=entry.get("viewing_view"),
                       ui_lang=entry.get("ui_lang"), stop_file=stop_file,
                       suggest_mode=entry.get("suggest_mode"),
                       form_ask=entry.get("form_ask"),
                       answer_buttons=entry.get("answer_buttons"),
                       main_market=entry.get("main_market"),
                       origin=turn_origin(entry.get("origin")))
    except Exception as e:
        print(f"[web_bridge] turn {session_id} crashed before/at spawn: {e}", file=sys.stderr)
        report_turn_aborted(session_id)
    finally:
        turn_slots.release(slot)
        if stop_file:
            try:
                os.remove(stop_file)
            except OSError:
                pass
        with _lock:
            more = bool(_queues.get(session_id))
            if more:
                _queued_at[session_id] = time.time()
        turn_end = time.time()
        # Report BEFORE leaving _running: while this session is registered the
        # dispatcher cannot start its next message, so that turn's `running` can never
        # land between this `done` (which clears the api's turnactive) and `queued`.
        _turn_state(session_id, "done")
        # Re-read: a withdraw landing while `done` was in flight may have emptied the
        # queue, and it cannot end the turn itself while this session is in _running.
        with _lock:
            more = bool(_queues.get(session_id))
        if more:
            _turn_state(session_id, "queued")   # honest: the next one is not running yet
        with _lock:
            _running.pop(session_id, None)
            emptied = more and not _queues.get(session_id)
        if emptied:
            # withdrawn between that `queued` and here: end it now, not at the api's TTL
            _turn_state(session_id, "cancelled", message_ids=[])
        _wake.set()
    sync_portfolio(since=turn_end)
    sync_strategies(since=turn_end, include_newborn=True)


def _dispatch():
    """Start whatever can start: sessions with a pending message and no turn in
    flight, oldest pending first, while turn_slots hands out a slot. Sessions left
    waiting are reported queued (first time at once, then every QUEUED_REFRESH so
    the api's flag does not expire)."""
    now = time.time()
    to_report = []
    with _lock:
        pending = sorted((s for s, q in _queues.items() if q and s not in _running),
                         key=lambda s: _queues[s][0].get("ts") or 0)
        for sid in pending:
            slot = turn_slots.acquire(sid, turn_origin(_queues[sid][0].get("origin")))
            if slot is None:
                break
            entry = _queues[sid].pop(0)
            if not _queues[sid]:
                del _queues[sid]
            # stop_file minted here, before the thread starts: a Stop landing before the
            # spawn is already on disk when agent_turn looks for the first time
            _running[sid] = {"slot": slot, "since": now, "message_id": entry.get("message_id"),
                             "stop_file": os.path.join(STOP_DIR, uuid.uuid4().hex)}
            _queued_at.pop(sid, None)
            _persist_queue()
            try:
                threading.Thread(target=_worker, args=(sid, entry, slot), daemon=True,
                                 name=f"turn-{sid}").start()
            except Exception as e:   # RuntimeError "can't start new thread" (box out of
                # threads/memory): the entry is already off the queue and disk, the session
                # registered, the slot taken — undo all three or the message is lost and
                # the session stuck running forever.
                print(f"[web_bridge] cannot start turn thread for {sid}: {e}", file=sys.stderr)
                _queues.setdefault(sid, []).insert(0, entry)
                _running.pop(sid, None)
                turn_slots.release(slot)
                _persist_queue()
                break
        for sid in pending:
            if sid not in _running and now - _queued_at.get(sid, 0) >= QUEUED_REFRESH:
                _queued_at[sid] = now
                to_report.append(sid)
    for sid in to_report:   # network outside the lock — the poll thread must not wait on it
        _turn_state(sid, "queued")


def _running_slots():
    """Slots of every registered turn — what keep_fresh touches. A slot stays held
    until _worker drops the session from _running, whatever the turn is blocked on."""
    return [r.get("slot") for r in list(_running.values())]


def _resume_queue():
    """Restart: the on-disk queue comes back in its original order and every waiting
    session is told `queued` once more (the api's flag may have expired meanwhile);
    the dispatcher then starts whatever can start."""
    with _lock:
        _queues.update(_load_queue())
        sids = list(_queues)
        for sid in sids:
            _queued_at[sid] = time.time()
            for e in _queues[sid]:
                _remember(e.get("message_id"))
    for sid in sids:
        _turn_state(sid, "queued")


def _dispatch_loop():
    while True:
        _wake.wait(DISPATCH_TICK)
        _wake.clear()
        try:
            _dispatch()
        except Exception as e:
            try:
                print(f"[web_bridge] dispatch failed: {e}", file=sys.stderr)
            except Exception:
                pass


# ── 變化偵測 thread(治本:不等 reporter 的 2 分鐘 timer)──────────────────────
# reporter 的 timer 每 2 分鐘一班,回測寫入若卡在兩班之間、或撞上寫一半的半套
# 狀態,workspace 最壞要等 ~2.5 分鐘才長出資料。這條 thread 每 3 秒用
# strategy_reporter.signature() 比一次指紋(策略檔沒變時毫秒級,_extract_cache;行程剛起或
# 大量檔案剛改時要重讀重 parse,174 支約 0.5 秒;live 策略它是 existence-only,
# per-bar 重寫零觸發——這是選它、不另造偵測的理由),內容一停穩就立刻 sync,
# 把延遲從分鐘壓到十幾秒。timer 保留當更慢資產(如 chart export)的兜底。
_WATCH_POLL_S = 3
# 指紋要「連續穩定」這麼久才開火:>實測 stats.json→pnl.png 的 7 秒 gap,免得在
# 回測寫到一半(stats 有了、圖還沒)就上報。更慢的 chart export 交給下一發或 timer。
_WATCH_STABLE_S = 10
# 全域最小開火間隔:參數掃描的連環回測會讓指紋每幾秒變一次,靠這個 + stable 窗
# 自然 coalesce 成一發,不會每輪回測都上報一次。
_WATCH_MIN_INTERVAL_S = 15


def _strategy_change_watcher():
    """See the block comment above. daemon thread,失敗只印不倒。"""
    last_fp = None
    dirty_since = None   # 指紋最後一次變動的時刻;None = 沒有待處理的變動
    last_fire = 0.0
    while True:
        # 整圈 try/except 續命:這條 thread 無聲死掉 = 偵測退化回 2 分鐘 timer,
        # 而它會死的路徑偏偏都很無聊(stderr 管道斷掉讓 print 自己拋 OSError)。
        # except 裡的 print 再包一層——報告失敗的那行也可能就是斷掉的管道。
        try:
            time.sleep(_WATCH_POLL_S)
            fp = strategy_reporter.signature()
            now = time.time()
            if last_fp is None:
                last_fp = fp     # 第一筆當基準,不開火
                continue
            if fp != last_fp:
                last_fp = fp
                dirty_since = now  # 重啟 stable 窗——連環回測會一直重置,天然 coalesce
                continue
            # 這一拍指紋沒變
            if dirty_since is None:
                continue           # 沒有待處理變動
            if dirty_since < _last_sync_started:
                # 這筆變動發生在最近一次 sync 起跑之前——那次 scan(turn-end 或
                # 上一發 watcher)已把它收走,再開一發只是重複上報+佔鎖
                dirty_since = None
                continue
            if now - dirty_since < _WATCH_STABLE_S:
                continue           # 還沒穩夠久
            if now - last_fire < _WATCH_MIN_INTERVAL_S:
                continue           # 太頻繁:保留 dirty_since,冷卻後下一拍補跑(pending)
            # 任一回合進行中不搶跑:turn-end 自己會 sync,這裡跑只是重複又要搶鎖。保留
            # dirty_since,回合結束後由上面的 _last_sync_started 檢查決定要不要補
            # (turn-end 的 scan 起跑晚於這筆變動就直接清帳)。
            if _running:
                continue
            sync_strategies()
            last_fire = now
            dirty_since = None     # 開火完清帳,等下一次變動
        except Exception as e:
            try:
                print(f"[web_bridge] strategy watcher iteration failed: {e}",
                      file=sys.stderr)
            except Exception:
                pass


def main():
    if not PROXY_TOKEN:
        print("[web_bridge] BLAVE_PROXY_TOKEN not set; exiting", file=sys.stderr)
        sys.exit(1)
    # this process takes the user's keys (command_listener's credentials): lib only through the finder, never
    # the workspace on sys.path (audit 2026-11-19 M1; local_daemon._workspace_lib)
    import secret_imports
    secret_imports.install(WORKSPACE)

    signal.signal(signal.SIGTERM, on_term)
    if os.name == "nt":
        # A Windows service stop NEVER delivers SIGTERM. NSSM's default stop
        # method sends a console Ctrl-C, escalating to Ctrl-Break — Python
        # surfaces those as SIGINT / SIGBREAK. Without these the mid-turn notice
        # below never fires on Windows and the browser spins on 「思考中」 through
        # every release swap (the exact symptom this handler exists to prevent).
        signal.signal(signal.SIGINT, on_term)
        sigbreak = getattr(signal, "SIGBREAK", None)
        if sigbreak is not None:
            signal.signal(sigbreak, on_term)
    # Commands (stop/start trading, membership, exchange keys) run on their own
    # thread: a stop that waits on anything else is not a stop. Daemon thread — it
    # must never keep the bridge alive on shutdown.
    def on_command_applied():
        # Both views, every command: delete_strategy changes the left rail, the
        # rest change the portfolio, and switching on cmd here would just be a
        # second copy of the handler table to keep in sync. Commands are rare
        # user actions, and attach_images' signature file already skips
        # re-uploading unchanged images.
        sync_portfolio()
        sync_strategies()

    threading.Thread(
        target=command_listener.run,
        # on_progress: portfolio only — the backtest watcher pushes it every
        # 10s, and the full push would rescan every stats.json each time
        kwargs={"on_applied": on_command_applied, "on_progress": sync_portfolio},
        daemon=True,
        name="command-listener",
    ).start()

    # 變化偵測 thread:回測一寫完就 sync,不等 2 分鐘 timer(治本)
    threading.Thread(
        target=_strategy_change_watcher,
        daemon=True,
        name="strategy-change-watcher",
    ).start()

    _clear_stop_flags()
    try:   # before anything trades: manager/start_reconciler.sh reads it (portfolio_reporter.write_runtime_caps)
        portfolio_reporter.write_runtime_caps(getattr(command_listener, "ACCOUNTS_CAPS", 0))
    except Exception as e:
        print(f"[web_bridge] runtime caps not written: {type(e).__name__}: {e}", file=sys.stderr)
    _resume_queue()
    threading.Thread(target=turn_slots.keep_fresh, args=(_running_slots,), daemon=True,
                     name="turn-slot-keeper").start()
    threading.Thread(target=_dispatch_loop, daemon=True, name="turn-dispatcher").start()
    _wake.set()

    print("[web_bridge] starting poll loop", file=sys.stderr)
    tls_failures = 0
    while True:
        # 心跳語意=「這個 poll 迴圈還活著」。回合與 sync 都在別的 thread,迴圈本身
        # 不再被擋住,每圈 touch 一次就夠(poll 最長 35s,watchdog 門檻 120s)。
        touch_heartbeat()
        try:
            messages = poll_once()
        except Exception as e:
            print(f"[web_bridge] poll error: {e}", file=sys.stderr)
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                tls_failures += 1
                if tls_failures >= TLS_FAIL_LIMIT:
                    print(f"[web_bridge] {tls_failures} consecutive TLS verify failures "
                          f"— exiting so a restart picks up a refreshed root store",
                          file=sys.stderr)
                    sys.exit(1)
            else:
                tls_failures = 0
            time.sleep(5)
            continue
        tls_failures = 0
        for m in messages:
            _ingest(m)
        if messages:
            _wake.set()


if __name__ == "__main__":
    main()
