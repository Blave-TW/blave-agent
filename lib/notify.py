"""
Telegram notification helper.

Reads bot token from $BLAVE_AGENT_HOME/openclaw.json.
Reads paired chat IDs from $BLAVE_AGENT_HOME/credentials/telegram-default-allowFrom.json.

Usage:
    from lib.notify import make_sender

    send = make_sender()          # broadcasts to all paired chat IDs
    send("Strategy started")      # text message
    send_photo = make_sender(photo=True)
    send_photo("/tmp/pnl.png")    # send image file
"""

import json
import os
import platform
import requests


# BLAVE_AGENT_HOME (舊名 BLAVECLAW_HOME 仍讀), not OPENCLAW_HOME — the openclaw product itself reads
# OPENCLAW_HOME as a home-directory override (state dir becomes
# $OPENCLAW_HOME/.openclaw), so reusing that name breaks the gateway.
#
# The unset-fallback differs by RUNTIME, not just OS: old BlaveClaw machines
# keep openclaw.json under /root/.openclaw; the newer Blave Agent runtime
# keeps the equivalent files under /opt/blave-agent — verified live on uid=1:
# neither /root/.openclaw nor the env var exist there, so an unconditional
# "/root/.openclaw" silently degraded every send_text() to a no-op log line.
# A Blave Agent machine is told by its runtime payload `<BASE>/current/`, the
# same test (and BLAVE_AGENT_BASE override) lib/events._resolve uses — not by
# openclaw.json, which only appears once Telegram is paired: an unpaired
# machine read as an old one and its cron lines pointed at a missing home.
def _default_agent_home():
    if platform.system() == "Windows":
        return r"C:\openclaw"
    base = os.environ.get("BLAVE_AGENT_BASE") or "/opt/blave-agent"
    if os.path.isdir(os.path.join(base, "current")):
        return base
    return "/root/.openclaw"


# 讀新名優先、舊名次之:runtime 過渡期兩個名字都會注入(agent_turn.py),
# 而既有機器 crontab 裡寫死的仍是舊名,兩邊都要接得住。
BLAVE_AGENT_HOME = (os.environ.get("BLAVE_AGENT_HOME")
                    or os.environ.get("BLAVECLAW_HOME")
                    or _default_agent_home())
_CONFIG_PATH = os.path.join(BLAVE_AGENT_HOME, "openclaw.json")
_ALLOW_FROM_PATH = os.path.join(BLAVE_AGENT_HOME, "credentials", "telegram-default-allowFrom.json")


def _load_config():
    if not os.path.exists(_CONFIG_PATH):
        raise FileNotFoundError(f"agent config not found: {_CONFIG_PATH}")
    with open(_CONFIG_PATH) as f:
        cfg = json.load(f)
    token = cfg["channels"]["telegram"]["botToken"]

    if not os.path.exists(_ALLOW_FROM_PATH):
        raise FileNotFoundError(
            "Telegram not paired — allowFrom file not found: "
            f"{_ALLOW_FROM_PATH}"
        )
    with open(_ALLOW_FROM_PATH) as f:
        allow = json.load(f)
    chat_ids = allow.get("allowFrom", [])
    if not chat_ids:
        raise KeyError(
            "Telegram not paired — allowFrom list is empty in "
            f"{_ALLOW_FROM_PATH}"
        )
    return token, chat_ids


# Telegram sendMessage hard limit. Messages longer than this are rejected
# with HTTP 400, so _send_text splits them into chunks first.
TELEGRAM_TEXT_LIMIT = 4096


def _check_response(resp, api):
    """Raise if the Telegram API rejected the call — a silently dropped
    notification is worse than a crashed strategy (uid 31755's news digest
    exceeded 4096 chars, got HTTP 400, and the script still reported Sent!)."""
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if not (resp.ok and body.get("ok")):
        desc = body.get("description") or resp.text[:200]
        raise RuntimeError(f"Telegram {api} failed (HTTP {resp.status_code}): {desc}")


def _split_message(msg):
    """Split msg into chunks of at most TELEGRAM_TEXT_LIMIT chars,
    breaking on line boundaries where possible."""
    limit = TELEGRAM_TEXT_LIMIT
    if len(msg) <= limit:
        return [msg]
    chunks = []
    current = ""
    for line in msg.split("\n"):
        while len(line) > limit:  # single line longer than the limit: hard split
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = line if not current else current + "\n" + line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def make_sender(photo=False):
    """
    Returns a callable that broadcasts a Telegram message or photo
    to all paired chat IDs.

    photo=False → sender(text: str)
    photo=True  → sender(path: str)  (sends the image file at path)

    Raises RuntimeError if Telegram rejects the send. Text messages longer
    than TELEGRAM_TEXT_LIMIT are split into multiple messages automatically.

    Telegram UNCONFIGURED (web-only user who never paired a bot) degrades to
    a log-only sender instead of raising — strategies and daemons must run
    for web users too; their surface is the workspace page. Send rejections
    on a configured bot still raise (never fail silently).

    A signal_preview run (lib/guard.previewing) gets the same log-only sender: nothing
    has happened yet that a user should be told about.
    """
    try:
        if os.environ.get("BLAVE_SIGNAL_PREVIEW"):   # = lib/guard.SIGNAL_PREVIEW_ENV
            raise KeyError("signal preview: nothing is sent")
        token, chat_ids = _load_config()
    except (FileNotFoundError, KeyError) as e:
        import logging
        logging.warning(f"telegram notify unavailable ({e}) — log-only sender")
        if photo:
            def _log_photo(path):
                logging.warning(f"[notify-unavailable] photo not sent: {path}")
            return _log_photo

        def _log_text(msg):
            logging.warning(f"[notify-unavailable] {msg}")
        return _log_text

    if photo:
        def _send_photo(path: str) -> None:
            for chat_id in chat_ids:
                with open(path, "rb") as f:
                    resp = requests.post(
                        f"https://api.telegram.org/bot{token}/sendPhoto",
                        data={"chat_id": chat_id},
                        files={"photo": f},
                        timeout=30,
                    )
                _check_response(resp, "sendPhoto")
        return _send_photo
    else:
        def _send_text(msg: str) -> None:
            for chat_id in chat_ids:
                for chunk in _split_message(msg):
                    resp = requests.post(
                        f"https://api.telegram.org/bot{token}/sendMessage",
                        json={"chat_id": chat_id, "text": chunk},
                        timeout=30,
                    )
                    _check_response(resp, "sendMessage")
        return _send_text


def safe(send_fn, label="notify"):
    """Wrap a sender so a failed send is logged at WARNING (with Telegram's
    HTTP status / description) and swallowed; the wrapper returns True/False.

    For code where the notification is secondary to work that must still
    happen — a scheduled live strategy saving its state, a daemon writing a
    fill. When the send IS the task (a digest the agent reports as sent), use
    the raw sender so the failure surfaces (see _check_response)."""
    import logging

    def _send(arg):
        try:
            send_fn(arg)
            return True
        except Exception as e:
            logging.warning(f"[{label}] notification dropped ({e}): {str(arg)[:200]}")
            return False
    return _send


def report_photo_web(path, caption=None):
    """Blave Agent (web delivery): mirror an image into the workspace chat as a base64
    'image' chunk, so a backtest/param-scan chart shows up in the conversation. No-op
    when the web env isn't set (Telegram-only / openclaw machines) — this is called
    unconditionally next to the existing Telegram send, so it must never crash a run.
    The runtime (agent_turn, web delivery) provides these env vars."""
    url = os.environ.get("BLAVE_WEB_REPORT_URL")
    token = os.environ.get("BLAVE_WEB_REPORT_TOKEN")
    if not (url and token) or os.environ.get("BLAVE_SIGNAL_PREVIEW"):
        return
    try:
        import base64
        import mimetypes
        if os.path.getsize(path) > 3 * 1024 * 1024:  # don't push a huge file through chat
            return
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        chunk = {
            "type": "image",
            "mime": mimetypes.guess_type(path)[0] or "image/png",
            "b64": b64,
        }
        if caption:
            chunk["caption"] = caption
        sess = os.environ.get("BLAVE_WEB_SESSION")
        if sess:
            chunk["session_id"] = sess
        requests.post(url, json=chunk, headers={"x-api-key": f"proxy-{token}"}, timeout=30)
    except Exception as e:  # best-effort — a failed image push must not fail the strategy
        print(f"[notify] web photo push failed: {e}")


def send_text(msg: str) -> None:
    """Convenience: send a text message without constructing a sender."""
    make_sender()(msg)


def send_photo(path: str, caption: str = None) -> None:
    """Convenience: send a photo without constructing a sender.
    If caption is provided, sends it as a follow-up text message.
    """
    make_sender(photo=True)(path)
    if caption:
        send_text(caption)
