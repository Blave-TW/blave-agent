"""
Records a strategy_failed event when a strategy's cron run crashes (non-zero exit); the platform
sends the Telegram for it. Only when the event cannot land (an old runtime with no event channel)
does this send the Telegram itself.
CLI form is called only by manager/run_strategy.sh; alert() is also called
directly by manager/wait_for_bar.py's cross-platform launcher (no bash/shell
in between there, so it calls the Python function instead of the CLI).

Cooldown: at most one alert per strategy per COOLDOWN_HOURS, so a strategy
stuck crashing every cron tick doesn't spam Telegram forever. The failure is
still appended to strategies/<name>/strategy.log on every crash regardless
(by the caller — run_strategy.sh does its own append; wait_for_bar.py does
its own too).
"""
import json
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

COOLDOWN_HOURS = 24
MAX_OUTPUT_CHARS = 1500


def alert(strategy_name, exit_code, output, transient=False, short_held=False):
    # transient = the caller knows this failure is a source that did not answer this round
    # (wait_for_bar: UsStockUnavailable) — the "will repeat until fixed" line would be false.
    # short_held: wait_for_bar._alert_failed_run — the desktop shell pops one system notice for this row.
    # Returns True when the event landed.
    # 事件落檔在冷卻檢查「之前」——冷卻(24h)是給 Telegram 那一半用的,平台會自己
    # 依級別去重(P2 同因 6 小時)。機器先壓過一輪,平台就永遠看不到那些事實。
    # exit_code 從 argv 進來是字串,平台的欄位白名單要數值,轉不動就不送那一格。
    landed = None
    try:
        from lib.events import emit
        try:
            _code = int(exit_code)
        except (TypeError, ValueError):
            _code = None
        landed = emit("strategy_failed", strategy=strategy_name, exit_code=_code,
                      error=str(output)[-500:], transient=bool(transient),
                      **({"short_held": True} if short_held else {}))
    except Exception:
        pass
    # 落檔了就由平台送(P2,同一個 bot、同一批 chat);這裡再送是同一件事兩則(canon notifications §5 第 2 步)。
    # 落不了檔(舊 runtime 沒有事件通道)才自己送
    if landed:
        return True

    state_path = f"strategies/{strategy_name}/failure_alert_state.json"
    now = time.time()
    if os.path.exists(state_path):
        try:
            last = json.load(open(state_path)).get("last_alert_ts", 0)
        except Exception:
            last = 0
        if now - last < COOLDOWN_HOURS * 3600:
            return False

    tail = str(output)[-MAX_OUTPUT_CHARS:]
    outlook = ("The data source did not answer this time; the position is left as it is and "
               "the next run tries again automatically." if transient else
               "The same error will likely repeat on every run until it is fixed.")
    try:
        from lib.strategy_names import label
        shown = label(strategy_name)
    except Exception:
        shown = strategy_name
    msg = (
        f"⚠️ Strategy {shown} failed (exit={exit_code})\n"
        f"The schedule will keep firing, but this run did not complete — no orders "
        f"or signals were produced. {outlook}\n\n{tail}"
    )

    try:
        from lib.notify import send_text
        send_text(msg)
    except Exception as e:  # best-effort — the alerter itself must never crash the cron job
        logging.warning(f"[alert_failure] notification dropped ({e})")

    json.dump({"last_alert_ts": now}, open(state_path, "w"))
    return False


def main():
    if len(sys.argv) < 4:
        return
    strategy_name, exit_code, output = sys.argv[1], sys.argv[2], sys.argv[3]
    alert(strategy_name, exit_code, output)


if __name__ == "__main__":
    main()
