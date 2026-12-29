"""機器側事件通道(config 側的 dual-write 入口)。

規格與分級在 `.claude/docs/notifications.md`;檔案格式、id 契約、輪替與 ack 的實作
在 runtime 的 `events.py`(機器上是 `<BASE>/current/events.py`)。**這裡刻意不重寫一份
append**:id 必須單調遞增、而且要比檔案現有最後一筆大(時鐘被 NTP 往回撥時新事件才不會
掉到平台的 ack 水位線底下、永遠送不出去)——那個契約只該有一份實作,兩份遲早會走鐘。

為什麼事件要落檔而不是機器自己送:機器自己判斷、自己發告警要送得出去,得同時滿足
「機器活著＋排程還在＋網路通＋Telegram 有配對」——那正是出事時最不可能同時成立的四件事,
而現役機隊將近一半根本沒配對 Telegram(那些通知今天靜默降級成一行 log)。事件先落檔,
由 reporter 每 2 分鐘搭既有回報送上平台,平台判斷級別、決定送哪些管道。

**只 append,永遠不改檔。** 輪替與截斷只有 reporter 做——它是唯一知道 ack 水位線的人。
兩邊都改檔的話,append 與重寫之間的競態會直接吃掉事件。

**兩個型別這裡絕對不要寫**:`halt` 與 `order_error`。它們已經由平台 diff 回報 payload
(`halt` 欄位、`order_errors` 陣列)產生,機器再寫一份就是同一件事落兩筆、P1 送兩則。

**冷卻交給平台,不要在這裡壓。** 呼叫端現有的 24h/6h stamp 是給 Telegram 那一半用的
(0.1.46 起 manager/ 的五個發送點只在 emit 落不了檔時才送那一半,見 canon §5 第 2 步);事件本身每次都送,由平台依級別去重(P2 同因 6 小時)。這正是
「機器只回報事實,平台判斷」——機器自己壓過一輪,平台就永遠看不到那些被壓掉的事實。
例外:P2 高頻呼叫點(如每 tick 都會到的 `ui_override`)在機器端自壓配額——平台的 6h
只壓 TG 出口,事件本體照吃 DAILY_EVENT_QUOTA;見 `lib/portfolio._ui_event_due`。
"""
import logging
import os
import re

_appender = None
_unavailable_logged = False


def _resolve():
    """runtime 的 events.append。找不到就 None(舊機沒有這支模組)。

    路徑跟 lib/notify 的 BLAVE_AGENT_HOME 解析同源:runtime 的 payload 解在
    `<BASE>/current/`,而 `<BASE>` 在 Blave Agent 機是 /opt/blave-agent、
    Windows 是 C:\\blave-agent。"""
    global _appender
    if _appender is not None:
        return _appender
    base = os.environ.get("BLAVE_AGENT_BASE")
    if not base:
        base = r"C:\blave-agent" if os.name == "nt" else "/opt/blave-agent"
    path = os.path.join(base, "current", "events.py")
    if not os.path.isfile(path):
        return None
    # 用檔案路徑載入,不是 `import events`:後者是裸模組名,workspace 或任何策略
    # 目錄只要有自己的 events.py / events/ 就會被先撈到,而且是安靜地撈錯——
    # 事件會寫到一個不存在的通道、誰都不會發現。
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("blave_runtime_events", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _appender = mod.append
        return _appender
    except Exception as e:
        logging.warning(f"[events] runtime events module unusable ({e})")
        return None


_SCOPED_RE = re.compile(r"^([a-z0-9]{2,20})__a[0-9]{1,3}$")


def _with_account(payload):
    """Several exchange accounts (spec multi-account-per-host v3 §9): `venue` is the exchange and
    `account` the account id. A process started for one account (BLAVE_ACCOUNT) stamps its own; an
    account id handed in as `venue` (an account process's book key) is split back. Nothing changes in
    a process for no account."""
    v = payload.get("venue")
    m = _SCOPED_RE.match(v) if isinstance(v, str) else None
    if m:
        payload = dict(payload, venue=m.group(1), account=payload.get("account") or v)
    acct = os.environ.get("BLAVE_ACCOUNT")
    if acct and not payload.get("account"):
        payload = dict(payload, account=acct)
    return payload


def emit(ev_type, **payload):
    """事件落檔。Best-effort:**永不 raise**——通知不能反過來炸掉下單或策略。

    舊機(runtime 沒有 events.py)一律 no-op,而且只記一次 log:dual-write 期間
    `lib/notify` 那一半照送,不會漏掉通知。

    payload 只送有值的欄位;平台端一律過白名單、截長度,多送的會被丟掉。"""
    global _unavailable_logged
    if os.environ.get("BLAVE_SIGNAL_PREVIEW"):   # 開框先算訊號(lib/guard.previewing):什麼都還沒發生,不通知
        return None
    try:
        append = _resolve()
        if append is None:
            if not _unavailable_logged:
                _unavailable_logged = True
                logging.info("[events] runtime events channel unavailable — "
                             "telegram-only on this machine")
            return None
        return append(ev_type, _with_account({k: v for k, v in payload.items() if v is not None}))
    except Exception as e:
        logging.warning(f"[events] emit {ev_type} failed: {e}")
        return None


def row_reported(written):
    """A row of manager/order_errors.json is the platform's to send: True once it is written, under the file's lock
    (lib.portfolio._record_order_error: 'unlocked' may be gone again), AND this machine has the runtime that reports the
    file (the same payload as the events). False = nobody else will say it, so the caller does."""
    return bool(written) and written != 'unlocked' and _resolve() is not None


def emit_target_stale(strategy, keys, age_s):
    """lib/portfolio: `strategy`'s target went stale — once per transition, not per round.

    Capped here, not left to the platform: a payload over its 4KB limit is dropped whole."""
    try:
        return emit("target_stale", strategy=str(strategy)[:64],
                    keys=[str(k)[:64] for k in keys][:20], age_s=int(round(float(age_s))))
    except Exception as e:
        logging.warning(f"[events] emit target_stale failed: {e}")
        return None
