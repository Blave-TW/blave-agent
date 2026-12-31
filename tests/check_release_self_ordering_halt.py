"""lib/halt_release.release_self_ordering_halt (Wei 2026-12-15): the agent's one way to lift the machine's pause,
for the user's OWN order program. It lifts state/HALT and the restart stop only while nothing of Blave's
can trade after it, the pause is one the user set, and the audit line lands; any refusal changes nothing.

  A  a Blave amount (legacy amounts, an account's cell, an unreadable one) → refused, pause kept
  B  automatic pauses (reconciler, unbind, open order outcome, unreadable, account checks) → refused
  C  the user's pause, no amount, empty book → released, audited, gate gone, nothing started
  D  the machine-restart stop: alone, with the user's pause, with an automatic one, malformed
  E  Blave's own book still holds a position / reads the whole account → refused
  G  the audit line cannot be written → refused
  H  an account the user paused stays paused
  L  a turn whose message answers a form → refused; any other turn, or one that is over, as before
  K  AGENTS.md, references/lib.md and references/portfolio-steps.md name the exception and its script

No network, no process. Run: .venv/bin/python tests/check_release_self_ordering_halt.py
"""
import json
import os
import shutil
import subprocess
import sys
import re
import fcntl
import tempfile
from datetime import datetime, timezone
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = tempfile.mkdtemp(prefix="release-own-halt-")
os.chdir(BASE)
os.environ.pop("BLAVE_ACCOUNT", None)
os.environ.pop("BLAVE_FORM_ANSWER", None)

from lib import guard, halt_release  # noqa: E402


def _no_process(*a, **k):
    raise AssertionError("release_self_ordering_halt started a process")


_real_run, _real_popen = subprocess.run, subprocess.Popen
subprocess.Popen = subprocess.run = subprocess.call = _no_process

red = 0


def check(ok, name):
    global red
    print(("ok   " if ok else "FAIL ") + name)
    red += (not ok)


def write(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj))


USER_HALT = {"ts": "2026-12-15T00:00:00+00:00", "reason": "user request", "source": "web"}
RESTART = {"reason": "machine_restart", "at": 1, "down_from": 1, "down_to": 2, "stopped_at": 2}
case_n = 0


def case(halt=USER_HALT, amounts=None, config=None, restart=None, files=None):
    """A fresh workspace: manager/portfolio_config.json, state/HALT, the restart record, `files`."""
    global case_n
    case_n += 1
    os.chdir(BASE)
    d = os.path.join(BASE, f"c{case_n}")
    os.makedirs(d)
    os.chdir(d)
    guard._halt_flag = False
    write("manager/portfolio_config.json", config if config is not None
          else {"amounts": amounts if amounts is not None else {"btc_trend": 0, "eth_mr": 0},
                "exchanges": {"btc_trend": "binance", "eth_mr": "binance"}})
    if halt is not None:
        write("state/HALT", halt)
        if isinstance(halt, dict):   # as trip_halt leaves it
            guard.audit("halt_tripped", reason=halt.get("reason"), source=halt.get("source"))
    if restart is not None:
        write("state/reconciler_stopped.json", restart)
    for path, obj in (files or {}).items():
        write(path, obj)


def events():
    try:
        return [json.loads(l) for l in open("state/audit.jsonl")]
    except FileNotFoundError:
        return []


def attempt():
    """(released dict | None, refusal text | None)."""
    try:
        return halt_release.release_self_ordering_halt(), None
    except halt_release.HaltReleaseRefused as e:
        return None, str(e)


def snapshot():
    out = {}
    for path in ("state/HALT", "state/reconciler_stopped.json", "state/signal_gate.json"):
        try:
            out[path] = open(path).read()
        except FileNotFoundError:
            out[path] = None
    return out


def refused_cleanly(label, needle=None, restart=False):
    before = snapshot()
    out, why = attempt()
    evs = events()
    check(out is None and why and (needle is None or needle in why),
          f"{label}: refused ({(why or 'released')[:110]})")
    check(snapshot() == before and (before["state/HALT"] is not None or restart)
          and (not restart or before["state/reconciler_stopped.json"] is not None),
          f"{label}: the pause is still on, untouched")
    check(any(e["event"] == "halt_release_refused" and e.get("source") == halt_release.RELEASE_SOURCE for e in evs)
          and not any(e["event"] in ("halt_cleared", "halt_released") and e.get("source") == halt_release.RELEASE_SOURCE
                      for e in evs),
          f"{label}: the refusal is audited, nothing cleared")


# ── A: a Blave amount ────────────────────────────────────────────────────────
case(amounts={"btc_trend": 500, "eth_mr": 0})
refused_cleanly("A1 a strategy has 500", "btc_trend")
check(os.path.exists("state/HALT"), "A1 HALT kept")
case(config={"amounts": {"btc_trend": 0}, "exchanges": {"btc_trend": "binance"},
             "allocations": {"btc_trend": {"binance__a2": 200}}})
refused_cleanly("A2 0 on the legacy account, 200 on an added one", "btc_trend")
case(amounts={"btc_trend": "abc"})
refused_cleanly("A3 an amount that cannot be read", "could not be read")
case(amounts={"btc_trend": -50})
refused_cleanly("A4 a negative amount still trades", "btc_trend")
case(config={"amounts": {"btc_trend": 100}, "exchanges": {"btc_trend": "binance"},
             "allocations": {"btc_trend": {"binance__a2": -100}}})
refused_cleanly("A4b +100 here and -100 on an added account do not sum to 'no amount'", "btc_trend@binance__a2")
case(config={"account_value": 1000, "leverage": 1, "weights": {"btc_trend": 0.5}, "exchanges": {}})
refused_cleanly("A5 a pre-amounts config (weights × account value)", "btc_trend")
case(files={"manager/amounts.ui.json": {"amounts": {"btc_trend": 300}, "exchanges": {"btc_trend": "binance"}}})
refused_cleanly("A6 the UI mirror's amount wins over a 0 in portfolio_config.json", "btc_trend")

# ── L: a turn that answers a form (lib/guard.form_answer_refusal) ─────────────
case()
os.environ["BLAVE_FORM_ANSWER"] = str(os.getpid())
refused_cleanly("L1 the turn answers a form", "in their own words")
check("in their own words" in " ".join(halt_release.preview().get("refused") or ()), "L2 the dry run says the same")
os.environ["BLAVE_FORM_ANSWER"] = str(2 ** 22 + 1)   # past every platform's largest pid
out, why = attempt()
check(out and out["released"] == ["halt"], f"L3 a process left over from such a turn: released ({why})")
del os.environ["BLAVE_FORM_ANSWER"]
case()
out, why = attempt()
check(out and out["released"] == ["halt"], f"L4 any other turn: released ({why})")

# ── B: automatic pauses ──────────────────────────────────────────────────────
# Wei 12-15 ruling 13: every automatic pause and the agent's own emergency trip lift too (amounts 0, empty book,
# dry run first) — except an order whose outcome is unknown, an account waiting to be confirmed, an unfinished
# close-all. One case per kind the machine writes.
EN_UNVERIFIED = ("SinoPac TXF: an order with no fill report may not be booked. All trading paused, closes and "
                 "stops too. Check the TXF position in the SinoPac app, then press Start Trading.")
ZH_UNEXPLAINED = "群益 TXF 買 1 口沒回報成交，帳戶讀了 3 次都對不上（送單前 0 口、現在 1 口）。自動下單已全部暫停。"
ZH_OVERFILL = "永豐回報 TXF 成交 2 口，比送出的 1 口多。Blave 沒有記這筆。自動下單已全部暫停。"
EN_OVERFILL = "Capital reported 2 lots filled on TXF, 1 sent. Not booked. All trading paused, closes and stops too."
FB_OVERFILL = ("富邦回報 TMF 成交 2 口，比送出的 1 口多。Blave 沒有記這筆。自動下單已全部暫停。",
               "Fubon reported 2 lots filled on TMF, 1 sent. Not booked. All trading paused, closes and stops too.")
EN_LATE = "SinoPac TXF: a late 1-lot fill wasn't recorded. All trading paused, closes and stops too."
ZH_LATE = "永豐 TXF 有 1 口晚到的成交記不進帳本。自動下單已全部暫停。"
LIFTS = (   # (label, source, reason, extra fields)
    ("Z1 the exchange rejected the API key", "reconciler", "the exchange rejected the API key (binance -2015)", {}),
    ("Z2 position reads kept failing", "reconciler", "5 consecutive position-read errors the bot could not read", {}),
    ("Z3 the reconciler hung (hang watch)", "hang_watch", "reconciler hung 3 times within 1h — paused", {}),
    ("Z4 the agent's own emergency trip (source agent)", "agent", "failed orders x5", {}),
    ("Z5 the desktop agent's trip on the cloud machine (source desktop-agent)", "desktop-agent", "failed orders x5", {}),
    ("Z6 a close press that fell back to the whole machine (.env unreadable)", "web",
     "close binance__a2: .env unreadable — the whole machine is paused, nothing closed", {}),
    ("Z7 a strategy's own machine-wide trip (source = its name)", "btc_grid", "drawdown limit", {}),
    ("Z8 the user's pause carrying the close press's id", "web", "user request", {"close_id": "ca1", "already_halted": True}),
)
for label, source, reason, extra in LIFTS:
    case(halt={"ts": "t", "reason": reason, "source": source, **extra})
    out, why = attempt()
    check(out and out["released"] == ["halt"], f"{label}: released ({why})")
HELD = (    # (label, source, reason, extra fields, the refusal's words)
    ("Z9 an account waiting to be confirmed (runtime book hold)", "reconciler", "binance: account unconfirmed", {},
     "still unconfirmed"),
    ("Z10 an order with no fill report (reconciler, en)", "reconciler", EN_UNVERIFIED, {}, "still unconfirmed"),
    ("Z11 a parked send the account did not explain (zh)", "reconciler", ZH_UNEXPLAINED, {}, "still unconfirmed"),
    ("Z12 more lots reported than sent (zh)", "reconciler", ZH_OVERFILL, {}, "still unconfirmed"),
    ("Z13 more lots reported than sent (en)", "reconciler", EN_OVERFILL, {}, "still unconfirmed"),
    ("Z14 a late fill not recorded (en)", "reconciler", EN_LATE, {}, "still unconfirmed"),
    ("Z15 a late fill not recorded (zh)", "reconciler", ZH_LATE, {}, "still unconfirmed"),
    ("Z16 an order of unknown outcome parked by reconcile", "reconciler", "binance timeout", {"unconfirmed": {"symbol": "BTCUSDT"}},
     "outcome is unknown"),
    ("Z17 the user's pause with an unexplained park noted on it", "web", "user request", {"unexplained": [{"park_id": "p1"}]},
     "outcome is unknown"),
    ("Z17b the reconciler's own pause, the order named on it", "reconciler", ZH_UNEXPLAINED,
     {"park_mismatch": {"park_id": "p1", "venue": "capital", "symbol": "TXF"}}, "outcome is unknown"),
    ("Z18 positions differ after a Bitget account switch", "reconciler", "[bitget-mode] positions differ", {"mismatch": {"kind": "x"}},
     "account needs checking"),
    ("Z19 the same, from a guard without extra fields (words only)", "reconciler",
     "[bitget-mode] Bitget account switched to UTA; 1 position(s) differ from before the switch: BTC", {}, "still unconfirmed"),
    ("Z21 an execution died mid-flight", "execute", "an order or async execution died mid-flight (x)", {}, "fills may be missing"),
    ("Z22 a fill could not be written to the book", "portfolio", "orders.jsonl write failed (x)", {}, "could not be written"),
    ("Z23 a close's outcome is unknown (close_symbol)", "close_symbol", "close BTCUSDT: a close's outcome is unknown", {},
     "close's outcome is unknown"),
    ("Z24 a field this tool does not know", "web", "user request", {"something_new": 1}, "does not know"),
)
for label, source, reason, extra, words in HELD:
    case(halt={"ts": "t", "reason": reason, "source": source, **extra})
    refused_cleanly(label, words)
case(halt="{not json")
refused_cleanly("B6 an unreadable HALT", "cannot be read")
case(halt={"ts": "t", "reason": "close all positions", "source": "flatten"},
     files={"state/last_flatten.json": {"close_id": None, "done_at": None, "unconfirmed": []}})
refused_cleanly("B8 a close-all record with done_at null, no flatten running", "stopped part-way")
case(halt={"ts": "t", "reason": "close all positions", "source": "web", "close_id": "ca1", "closing": True},
     files={"state/last_flatten.json": {"close_id": "ca1", "done_at": 5.0, "unconfirmed": ["BTCUSDT"]}})
refused_cleanly("B8b a close-all that left closes of unknown outcome", "outcome is unknown")
case(halt={"ts": "t", "reason": "close all positions", "source": "web", "close_id": "ca2", "closing": True})
refused_cleanly("B8c a close-all whose outcome is not in yet", "not reported")
# the close-all read from its own record, whatever the HALT says (r2 audit, must-fix 1)
NOW_ISO = datetime.now(timezone.utc).isoformat()
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web", "close_id": "ca1", "already_halted": True},
     files={"state/last_flatten.json": {"close_id": "ca1", "started_at": time.time(), "done_at": None, "unconfirmed": []}})
refused_cleanly("B8d (a) paused first, then 暫停並關閉部位, its record done_at null", "stopped part-way")
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web", "close_id": "ca1", "already_halted": True},
     files={"state/last_flatten.json": {"close_id": "ca1", "started_at": time.time(), "done_at": time.time(),
                                        "unconfirmed": ["BTCUSDT"]}})
refused_cleanly("B8e (b) paused first, then a close-all that left a close of unknown outcome", "outcome is unknown")
case(halt=None, restart={**RESTART, "down_to": int(time.time()) - 60, "stopped_at": int(time.time()) - 50},
     files={"state/last_flatten.json": {"close_id": "ca7", "started_at": time.time(), "done_at": None, "unconfirmed": []}})
refused_cleanly("B8f (c) a close-all pressed during a restart stop, done_at null", "stopped part-way", restart=True)
case(halt=None, restart={**RESTART, "down_to": int(time.time()) - 60, "stopped_at": int(time.time()) - 50},
     files={"state/last_flatten.json": {"close_id": "ca7", "started_at": time.time(), "done_at": time.time(),
                                        "unconfirmed": ["TXF"]}})
refused_cleanly("B8g a close-all after the restart stop that left a close of unknown outcome", "outcome is unknown",
                restart=True)
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web"},
     files={"state/accounts/binance__a2/last_flatten.json": {"close_id": None, "started_at": time.time(),
                                                            "done_at": None, "unconfirmed": []}})
refused_cleanly("B8h an account's close-all, done_at null", "stopped part-way")
# a flatten killed mid-run never writes done_at (manager/flatten.py writes it in `finally`) — r3 audit must-fix 1
DEAD = {"close_id": "ca9x", "started_at": time.time() - 86400 * 40, "done_at": None, "unconfirmed": []}
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web"}, files={"state/last_flatten.json": DEAD})
guard.audit("halt_cleared", source="web")                               # the user started trading since
guard.audit("halt_tripped", reason="user request", source="web")        # and paused again
out, why = attempt()
check(out and out["released"] == ["halt"],
      f"B8r a close-all killed 40 days ago, the user started trading since: history, lifts ({why})")
case(halt=None, files={"state/last_flatten.json": {**DEAD, "started_at": time.time() + 1}})
guard.audit("halt_cleared", source="web")
guard.audit("halt_tripped", reason="user request", source="web")
write("state/HALT", USER_HALT)
before = snapshot()
out, why = attempt()
check(out is None and "stopped part-way" in (why or "") and "outcome is unknown" not in (why or "").split("stopped")[0]
      and "still closing" not in (why or "") and "exchange" in (why or "") and snapshot() == before,
      f"B8s a close-all killed after the last start: refused, says it stopped part-way and to check the exchange ({why})")
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web", "close_id": "ca9x"},
     files={"state/last_flatten.json": DEAD})
guard.audit("halt_cleared", source="web")
guard.audit("halt_tripped", reason="user request", source="web")
refused_cleanly("B8t the HALT's own press, killed part-way, even if it began before the last start", "stopped part-way")
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web"},
     files={"state/last_flatten.json": {**DEAD, "started_at": time.time()}})
fh = open("state/flatten.lock", "a+b")
fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
before = snapshot()
out, why = attempt()
fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
fh.close()
check(out is None and "is running" in (why or "") and "stopped part-way" not in (why or "") and snapshot() == before,
      f"B8u done_at null with the flatten lock held: it is running, not dead ({why})")
OLD = {"close_id": "ca0", "started_at": time.time() - 86400 * 30, "done_at": time.time() - 86400 * 30,
       "unconfirmed": ["BTCUSDT"]}
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web"}, files={"state/last_flatten.json": OLD})
guard.audit("halt_cleared", source="web")                               # the user started trading since
guard.audit("halt_tripped", reason="user request", source="web")        # and paused again
out, why = attempt()
check(out and out["released"] == ["halt"],
      f"B8i a close-all from before the last start does not hold this pause ({why})")
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web"}, files={"state/last_flatten.json": OLD})
refused_cleanly("B8k …with no start since it (no machine-wide clear in the audit), it still counts", "outcome is unknown")
case(halt={"ts": NOW_ISO, "reason": "close all positions", "source": "flatten"},
     files={"state/last_flatten.json": {"close_id": None, "started_at": time.time() - 5, "done_at": time.time(),
                                        "unconfirmed": ["TXF"]}})
refused_cleanly("B8l flatten's own HALT, its run started a moment before the HALT's ts", "outcome is unknown")
case(halt=None, files={"state/last_flatten.json": {"close_id": "ca3", "started_at": time.time() + 1, "done_at": time.time() + 2,
                                                   "unconfirmed": ["TXF"]}})
guard.audit("halt_cleared", source="web")                                # the user started trading
guard.audit("halt_tripped", reason="user request", source="web")         # paused; then a close-all ran (later)
write("state/HALT", USER_HALT)
refused_cleanly("B8q a close-all run after the last start, under no close_id of the HALT's", "outcome is unknown")
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web"},
     files={"state/accounts/binance/HALT": {"ts": "t", "reason": "user request", "source": "web"},
            "state/accounts/binance/USER_PAUSE": "",
            "state/accounts/binance/last_flatten.json": {"close_id": None, "started_at": time.time(),
                                                         "done_at": time.time(), "unconfirmed": ["BTCUSDT"]}})
refused_cleanly("B8m the original account's own record on a machine with several (state/accounts/<legacy>/)",
                "outcome is unknown")
for lock, label in (("state/flatten.lock", "B8n the flatten lock is held (pressed, no record written yet)"),
                    ("state/flatten_all.lock", "B8o the machine-wide flatten lock is held"),
                    ("state/accounts/binance__a2/flatten.lock", "B8p an added account's flatten lock is held")):
    case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web", "close_id": "ca5", "already_halted": True},
         files={"state/accounts/binance__a2/.keep": ""} if "a2" in lock else None)
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    fh = open(lock, "a+b")
    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    refused_cleanly(label, "close-all is running")
    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    fh.close()
case(halt={"ts": NOW_ISO, "reason": "user request", "source": "web"},
     files={"state/last_flatten.json": {"close_id": None, "ok": True}})
out, why = attempt()
check(out and out["released"] == ["halt"], f"B8j a record from before done_at existed is a finished run ({why})")
case(files={"state/workspace_update_job.json": {"pid": 123, "started_at": time.time()}})
refused_cleanly("B20 a workspace update running (job)", "updating")
case()
lock_fh = open("state/workspace_update.lock", "a+b")
fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)   # manager/update_workspace.py mid-apply
refused_cleanly("B20c the update lock is held (the chat path's apply)", "updating")
fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
lock_fh.close()
out, why = attempt()
check(out and out["released"] == ["halt"], f"B20d the same lock file, free: no hold ({why})")
case(files={"state/execution/hold": ""})
refused_cleanly("B21 a workspace update swapping files (execution/hold)", "updating")
case(files={"state/unbind_after_close.json": {"env": [], "venue": "binance"}})
refused_cleanly("B22 a close-then-unbind closing positions", "close-then-unbind")
case(files={"state/unbind_after_close.json": {"env": [], "account": "binance__a2"}})
out, why = attempt()
check(out and out["released"] == ["halt"], f"B22b an account's close-then-unbind holds only that account ({why})")
case(files={"state/workspace_update_job.json": {"pid": 123, "started_at": time.time() - 7200}})
out, why = attempt()
check(out and out["released"] == ["halt"], f"B20b a job file from a run long dead does not hold ({why})")

# ── W: the pauses the user caused that Wei opened (12-15), still only with no amount and an empty book ──
for label, halt in (("W1 an unbind's pause", {"ts": "t", "reason": "exchange unbound (binance)", "source": "web"}),
                    ("W2 a rebind's pause", {"ts": "t", "reason": "venue rebind (paper evicted)", "source": "web"}),
                    ("W3 暫停並關閉部位, no closing field (M7)", {"ts": "t", "reason": "close all positions", "source": "web"}),
                    ("W4 flatten's own close-all", {"ts": "t", "reason": "close all positions", "source": "flatten"}),
                    ("W5 a close-all that finished", {"ts": "t", "reason": "close all positions", "source": "web",
                                                      "close_id": "ca9", "closing": True})):
    case(halt=halt, files={"state/last_flatten.json": {"close_id": "ca9", "done_at": 9.0, "unconfirmed": []}})
    out, why = attempt()
    check(out and out["released"] == ["halt"], f"{label}: released ({why})")
case(halt={"ts": "t", "reason": "exchange unbound (binance)", "source": "web"}, amounts={"btc_trend": 100})
refused_cleanly("W6 an unbind's pause with an amount still set", "btc_trend")
case(files={"state/venue_account.json": {"pending": {"venue": "binance"}}})
refused_cleanly("B9 an account change waiting to be confirmed", "waiting to be confirmed")
case(files={"state/venue_account.json": {"bind_reset": {"venue": "binance", "acked": False}}})
refused_cleanly("B10 an unacked bind reset", "waiting to be confirmed")
case(files={"state/order_unconfirmed.json": {"p1": {"key": "BTCUSDT"}}})
refused_cleanly("B11 a parked order", "outcome is unknown")
case(files={"state/execution/inflight/x1.json": {"id": "x1"}})
refused_cleanly("B12 an execution that did not finish", "did not finish")
case(files={"state/accounts/binance__a2/HALT": {"ts": "t", "reason": "key rejected", "source": "reconciler"}})
refused_cleanly("B13 an added account's automatic pause", "binance__a2")
case(files={"state/accounts/binance__a2/venue_account.json": {"book_hold": {"venue": "binance__a2"}}})
refused_cleanly("B14 an added account's book hold", "waiting to be confirmed")

# ── C: the user's pause, nothing of Blave's to trade → released ─────────────
case(files={"state/signal_gate.json": {"btc_trend": 1}})
out, why = attempt()
evs = events()[1:]   # [0] is the user's trip this case set up
check(out == {"released": ["halt"], "account_pauses_kept": []} and why is None, f"C1 released ({why})")
check(not os.path.exists("state/HALT"), "C1 HALT gone")
check(not os.path.exists("state/signal_gate.json"), "C1 the stale signal gate went with it (as the runtime's resume)")
names = [e["event"] for e in evs]
check(names[:1] == ["halt_release_requested"] and "halt_cleared" in names and names[-1] == "halt_released",
      f"C1 audit: requested before, cleared, released ({names})")
check(all(e.get("source") == halt_release.RELEASE_SOURCE for e in evs), "C1 every line names the agent's release")
check(evs and evs[0].get("halt") == USER_HALT, "C1 the requested line carries the pause it lifted")
check(not guard.halted(), "C1 this process is not halted either")


def order_passes():
    try:
        guard.check_restart_stop("entry", {"symbol": "BTCUSDT"})
        return True
    except guard.Halted:
        return False


check(order_passes(), "C1 the user's program's order now passes the order gate")
case(halt={"ts": "t", "reason": "user request", "source": "user"})
out, _ = attempt()
check(out and out["released"] == ["halt"], "C2 the agent's own trip_halt('user request', 'user') is the user's")
case(halt={**USER_HALT, "close_id": "ca1", "already_halted": True})
out, _ = attempt()
check(out and out["released"] == ["halt"], "C3 a pause a close press only marked is still the user's")
case(halt=None)
out, why = attempt()
check(out is None and "not paused" in (why or ""), "C4 nothing paused → refused")

# ── B (history): the HALT file keeps only the newest trip ────────────────────
case(halt=None)
guard.trip_halt(EN_UNVERIFIED, "reconciler")
guard.trip_halt("user request", "web")
refused_cleanly("B15 the user's 停 written over a pause with an order of unknown outcome", "earlier one")
case(halt=None)
guard.trip_halt("binance timeout", "reconciler", unconfirmed={"symbol": "BTCUSDT"})
guard.trip_halt("user request", "web")
refused_cleanly("B15b …over one that carried `unconfirmed` (its trip line names the field)", "earlier one")
check(any(e.get("fields") == ["unconfirmed"] for e in events() if e["event"] == "halt_tripped"),
      "B15b guard.trip_halt's audit line names the fields the HALT carried")
case(halt=None)
guard.trip_halt("user request", "web", unexplained=[{"park_id": "p1"}])   # a park noted on the user's pause
guard.trip_halt("user request", "web")                                    # rewritten by a second press: kept (lib/guard)
refused_cleanly("B15e a second press keeps the note on the HALT", "a parked order the account did not explain")
write("state/HALT", USER_HALT)                                            # by a guard from before that: gone
refused_cleanly("B15f the note is gone from the HALT, its trip line still names the field", "earlier one")
case(halt=None)
guard.trip_halt("failed orders x5", "agent")
guard.trip_halt("user request", "web")
out, why = attempt()
check(out and out["released"] == ["halt"], f"B15c the user's 停 over the agent's own emergency trip lifts (ruling 13) ({why})")
case(halt=None)
guard.trip_halt("the exchange rejected the API key (binance -2015)", "reconciler")
guard.trip_halt("user request", "web")
out, why = attempt()
check(out and out["released"] == ["halt"], f"B15d the user's 停 over a rejected-key pause lifts (ruling 13) ({why})")
case(halt=None)
guard.trip_halt("key rejected", "reconciler")
guard.clear_halt("web")
guard.trip_halt("user request", "web")
out, why = attempt()
check(out and out["released"] == ["halt"], f"B16 an automatic pause the user already started out of does not count ({why})")
case()
guard.audit("halt_annotated", park_id="p1", source="web")
refused_cleanly("B17 the machine annotated the user's pause (unexplained dropped since)", "halt_annotated")
case()
guard.audit("halt_cleared", source="account_promoted", account="binance__a2")
refused_cleanly("B17b an account's pause carried onto the machine's (no trip line for it)", "carried onto")
case(halt=None)
write("state/HALT", USER_HALT)
refused_cleanly("B18 a pause not in the audit log", "not in state/audit.jsonl")
case()
guard.audit("halt_tripped", reason="x", source="reconciler", account="binance__a2")
guard.audit("halt_tripped", reason="x", source="s1", scope="s1")
out, why = attempt()
check(out and out["released"] == ["halt"], f"B19 an account's or a strategy's own trip is not the machine's ({why})")

# ── D: the machine-restart stop ──────────────────────────────────────────────
case(halt=None, restart=RESTART)
out, why = attempt()
check(out == {"released": ["restart_stop"], "account_pauses_kept": []}, f"D1 restart stop alone released ({why})")
check(not os.path.exists("state/reconciler_stopped.json"), "D1 record gone")
check([e["event"] for e in events()] == ["halt_release_requested", "halt_released"], "D1 audited")
case(restart=RESTART)
out, why = attempt()
check(out and out["released"] == ["halt", "restart_stop"], f"D2 restart stop + the user's pause: both go, in the resume's order ({why})")
check(not os.path.exists("state/HALT") and not os.path.exists("state/reconciler_stopped.json"), "D2 no half state")
case(halt={"ts": "t", "reason": "binance: account unconfirmed", "source": "reconciler"}, restart=RESTART)
refused_cleanly("D3 restart stop + an account waiting to be confirmed", "still unconfirmed", restart=True)
check(os.path.exists("state/HALT") and os.path.exists("state/reconciler_stopped.json"), "D3 neither cleared")
case(halt=None, restart=RESTART, amounts={"btc_trend": 100})
refused_cleanly("D4 restart stop with a Blave amount", "btc_trend", restart=True)
case(halt=None, restart="{oops")
refused_cleanly("D5 an unreadable restart record", "not a plain machine restart", restart=True)
case(halt=None, restart={"reason": "update_hold", "at": 1})
refused_cleanly("D6 a stop record that is not a machine restart", "not a plain machine restart", restart=True)
case(halt=None, restart={"reason": "machine_restart", "at": 1})
refused_cleanly("D7 a restart record with no stop time", "no stop time", restart=True)
case(halt=None, restart=RESTART, files={"state/heartbeat/reconciler": ""})
refused_cleanly("D8 a reconciler beating now, since the restart stop", "running since", restart=True)
case(halt=None, restart=RESTART, files={"state/accounts/binance__a2/heartbeat/reconciler": ""})
refused_cleanly("D8b an added account's reconciler beating now", "binance__a2", restart=True)
case(halt=None, restart=RESTART, files={"state/heartbeat/reconciler": ""})
old = time.time() - 3600
os.utime("state/heartbeat/reconciler", (old, old))
out, why = attempt()
check(out and out["released"] == ["restart_stop"], f"D9 a beat after the stop but stale is no reconciler now ({why})")
check(order_passes(), "D9 the user's program's order passes the order gate")
case(halt=None, restart={k: v for k, v in RESTART.items() if k != "stopped_at"})
out, why = attempt()
check(out and out["released"] == ["restart_stop"],
      f"D10 a kill never confirmed (no stopped_at) and nothing beating: down_to is the stop, as the page reads it ({why})")

# ── E: Blave's own book ──────────────────────────────────────────────────────
case(files={"manager/orders.jsonl": json.dumps({
    "ts": "2026-12-01T00:00:00+00:00", "symbol": "BTCUSDT", "exchange": "binance",
    "legs": [{"signed_diff": 100.0, "signed_qty": 0.001}]}) + "\n"})
refused_cleanly("E1 every amount 0 but the book holds BTCUSDT (the reconciler would close it)", "BTCUSDT")
case(config={"amounts": {"btc_trend": 0}, "exchanges": {"btc_trend": "binance"}, "self_ledger": False})
refused_cleanly("E2 account-read mode (would close the user's own positions)", "self_ledger")
case(files={"manager/ledger_seed.json": {"seeded_at": "", "symbols": {}, "pending": {"binance|BTCUSDT|x": {"ts": "t"}}}})
refused_cleanly("E3 an order sent and not yet booked", "not yet booked")
case(files={"manager/orders.jsonl": json.dumps({
    "ts": "2026-12-01T00:00:00+00:00", "symbol": "BTCUSDT", "exchange": "binance",
    "legs": [{"signed_diff": 100.0, "signed_qty": 0.001}]}) + "\n",
    "manager/ledger_seed.json": {"seeded_at": "", "symbols": {},
                                 "venue_reset": {"binance": "2026-12-02T00:00:00"}}})
out, why = attempt()
check(out and out["released"] == ["halt"], f"E4 a fill from before the venue's book reset (unbind) is not Blave's any more ({why})")
case(files={"manager/orders.jsonl": json.dumps({
    "ts": "2026-12-01T00:00:00+00:00", "symbol": "ETHUSDT", "exchange": "okx",
    "legs": [{"signed_diff": 50.0, "signed_qty": 0.02}]}) + "\n",
    "manager/ledger_seed.json": {"seeded_at": "", "symbols": {},
                                 "venue_reset": {"binance": "2026-12-02T00:00:00"}}})
refused_cleanly("E5 another venue's book still holds ETHUSDT", "ETHUSDT")

# ── G: the audit line ────────────────────────────────────────────────────────
case()
real_audit = guard.audit
guard.audit = lambda event, **f: False if event == "halt_release_requested" else real_audit(event, **f)
out, why = attempt()
guard.audit = real_audit
check(out is None and "could not be written" in (why or "") and os.path.exists("state/HALT"),
      f"G1 the audit line cannot be written → refused, HALT kept ({why})")

# ── T: the pause changes between the checks and the release (M6) ──────────────
case()
real_audit = guard.audit


def swap_on_request(event, **f):
    if event == "halt_release_requested":   # a reconciler trips its own pause right now
        write("state/HALT", {"ts": "t2", "reason": "key rejected", "source": "reconciler"})
    return real_audit(event, **f)


guard.audit = swap_on_request
out, why = attempt()
guard.audit = real_audit
check(out is None and "changed while it was being checked" in (why or "")
      and json.load(open("state/HALT")).get("source") == "reconciler",
      f"T1 a pause set between the check and the release is re-read and kept ({why})")

# ── F: a file that cannot be changed mid-release ──────────────────────────────
import contextlib  # noqa: E402
import io  # noqa: E402
case()
os.chmod("state", 0o555)
out, why = attempt()
os.chmod("state", 0o755)
check(out is None and "already lifted: nothing" in (why or "") and os.path.exists("state/HALT")
      and any(e["event"] == "halt_release_failed" for e in events()),
      f"F1 the HALT cannot be removed: a refusal that says what was lifted, audited halt_release_failed ({why})")
real_release = halt_release.release_self_ordering_halt


def disk_gone():
    raise OSError(28, "No space left on device")


halt_release.release_self_ordering_halt = disk_gone
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = halt_release.main([])
halt_release.release_self_ordering_halt = real_release
check(rc == 1 and buf.getvalue().startswith("REFUSED: ") and halt_release.REFUSED_TAIL in buf.getvalue(),
      f"F2 any OSError reaching the CLI is one REFUSED line ({buf.getvalue().strip()[:80]})")

# ── L: a long audit log (no size cap) ────────────────────────────────────────
case()
line = (json.dumps({"ts": "2026-12-15T01:00:00+00:00", "event": "order_denied_halt", "symbol": "ETHUSDT",
                    "intent": "entry", "pad": "x" * 400}) + "\n").encode()
with open(guard.AUDIT_PATH, "ab") as f:
    f.write(line * ((33 << 20) // len(line) + 1))
check(os.path.getsize(guard.AUDIT_PATH) > 33 << 20, "L1 the audit log is over 32 MB after the user's pause")
t0 = time.time()
out, why = attempt()
check(out and out["released"] == ["halt"], f"L1 the user's pause is still found past 32 MB of refused orders ({why})")
check(time.time() - t0 < 30, f"L1 …in reasonable time ({time.time() - t0:.1f}s)")
case(halt=None)
guard.trip_halt(EN_UNVERIFIED, "reconciler")
guard.trip_halt("user request", "web")
with open(guard.AUDIT_PATH, "ab") as f:
    f.write(line * ((33 << 20) // len(line) + 1))
refused_cleanly("L2 an order of unknown outcome under the user's pause, 33 MB further back", "earlier one")

# ── H: an account the user paused ────────────────────────────────────────────
case(files={"state/accounts/binance__a2/HALT": {"ts": "t", "reason": "user request", "source": "web"},
            "state/accounts/binance__a2/USER_PAUSE": "",
            "state/accounts/binance__a2/signal_gate.json": {"x": 1},
            "state/accounts/okx__a3/signal_gate.json": {"x": 1}})
out, why = attempt()
check(out == {"released": ["halt"], "account_pauses_kept": ["binance__a2"]}, f"H1 machine released, account kept ({why})")
check(os.path.exists("state/accounts/binance__a2/HALT"), "H1 the account's own pause stays")
check(os.path.exists("state/accounts/binance__a2/signal_gate.json")
      and not os.path.exists("state/accounts/okx__a3/signal_gate.json"),
      "H1 gates: kept on the paused account, gone on the trading one (as the runtime's resume)")
case()
os.environ["BLAVE_ACCOUNT"] = "binance__a2"
refused_cleanly("H2 run from an account's process", "BLAVE_ACCOUNT")
os.environ.pop("BLAVE_ACCOUNT")

# ── R: after a release, Blave's reconciler sends nothing and adopts nothing ──
# The users this is for have mostly never let Blave trade: no ledger seed. reconcile's first rounds
# on such a book write its baseline (_auto_baseline); with every amount 0 nothing may be bought, sold
# or taken into Blave's book — the user's own position stays theirs.
import dotenv  # noqa: E402
dotenv.dotenv_values = lambda *a, **k: {}   # never the repo's .env
from lib import portfolio, stock_perps  # noqa: E402
stock_perps.binance_class = lambda sym: "COIN"
USER_POS = {"BTCUSDT": {"side": "long", "size": 300.0, "exchange": "binance"},
            "ETHUSDT": {"side": "short", "size": 80.0, "exchange": "binance"}}


def place_never(*a, **k):
    raise AssertionError(f"reconcile placed an order after the release: {a} {k}")


for label, config in (("R1 config saved, every amount 0", None), ("R2 no portfolio_config.json at all", "none")):
    case()
    if config == "none":
        os.remove("manager/portfolio_config.json")
    out, why = attempt()
    try:
        for _ in range(4):   # the baseline waits for two rounds that saw the same positions
            portfolio.reconcile(get_positions_fn=lambda: {k: dict(v) for k, v in USER_POS.items()},
                                place_order_fn=place_never, threshold=10)
        sent = None
    except AssertionError as e:
        sent = str(e)
    book = {v: portfolio.ledger_book(v) for v in ("binance", None)}
    check(out and sent is None and not any(book.values()),
          f"{label}: released, then 4 reconcile rounds send nothing and Blave's book stays empty "
          f"({why or ''}{sent or ''} {book})")
    check(not os.path.exists("state/HALT"), f"{label}: …and nothing re-paused the machine")

# ── CLI: what the agent runs ─────────────────────────────────────────────────
subprocess.Popen, subprocess.run = _real_popen, _real_run   # every in-process case above is done
env = {**os.environ, "PYTHONPATH": ROOT}
case(amounts={"btc_trend": 100})
r = _real_run([sys.executable, "-m", "lib.halt_release"], capture_output=True, text=True, env=env)
check(r.returncode == 1 and r.stdout.startswith("REFUSED: ") and "btc_trend" in r.stdout and os.path.exists("state/HALT"),
      f"CLI1 refused: exit 1, REFUSED: <reasons>, HALT kept ({r.stdout.strip()[:80]} {r.stderr.strip()[-80:]})")
case()
r = _real_run([sys.executable, "-m", "lib.halt_release"], capture_output=True, text=True, env=env)
last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
check(r.returncode == 0 and last.startswith("RELEASED: ")
      and json.loads(last[len("RELEASED: "):]) == {"released": ["halt"], "account_pauses_kept": []}
      and not os.path.exists("state/HALT"), f"CLI2 released: exit 0, the result as JSON ({r.stdout.strip()[-80:]})")
check("Tell the user this reason and stop; never edit anything under state/ to get past it." in
      _real_run([sys.executable, "-m", "lib.halt_release"], capture_output=True, text=True, env=env).stdout,
      "CLI3 every REFUSED line ends with the fixed stop sentence")
case(files={"state/deployments.json": {"reconciler": {"type": "daemon"}, "my_grid_bot": {"type": "cron"},
                                       "my_worker": {"type": "daemon"}, "sinopac_worker": {"type": "daemon"},
                                       "president_worker": {"type": "daemon"}, "eth_ac": {"type": "wait_for_bar"},
                                       "eth_monitor": {"type": "daemon"}, "btc_trend": {"type": "schedule"},
                                       "capital_worker": {"type": "daemon"}}})
guard.audit("order_denied_halt", symbol="ETHUSDT", intent="entry")
guard.audit("order_denied_halt", symbol="ETHUSDT", intent="entry")
r = _real_run([sys.executable, "-m", "lib.halt_release", "--dry-run"], capture_output=True, text=True, env=env)
line = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
pv = json.loads(line.split(": ", 1)[1]) if line.startswith("WOULD RELEASE") else {}
check(r.returncode == 0 and os.path.exists("state/HALT")
      and [x["name"] for x in pv.get("programs", [])] == ["eth_monitor", "my_grid_bot", "my_worker"]
      and pv.get("pause") == {"reason": "user request", "source": "web", "at": USER_HALT["ts"]}
      and pv.get("refused_orders_since_pause") == {"ETHUSDT": 2} and pv.get("would_release") == ["halt"]
      and "without another 啟動下單" in pv.get("also", ""),
      f"CLI4 --dry-run lists the programs that order again (not Blave's own), what was refused, changes nothing ({line[:160]})")
check(not any(e["event"].startswith("halt_release") for e in events()), "CLI4 a dry run writes no release line")
case(amounts={"btc_trend": 5})
r = _real_run([sys.executable, "-m", "lib.halt_release", "--dry-run"], capture_output=True, text=True, env=env)
check(r.returncode == 1 and r.stdout.startswith("REFUSED: ") and os.path.exists("state/HALT"),
      f"CLI5 --dry-run refuses the same way ({r.stdout.strip()[:80]})")
case()
os.chmod("state", 0o555)   # the HALT cannot be removed: one REFUSED line, never a traceback
r = _real_run([sys.executable, "-m", "lib.halt_release"], capture_output=True, text=True, env=env)
os.chmod("state", 0o755)
check(r.returncode == 1 and r.stdout.startswith("REFUSED: ") and "Traceback" not in r.stdout + r.stderr,
      f"CLI6 an OSError mid-release is one REFUSED line ({r.stdout.strip()[:100]} {r.stderr.strip()[-100:]})")

# ── S: every trip_halt in lib/ manager/ runtime/ is classed — lifts, refused by its words / fields, or refused by
# the state file it leaves (venue_account.json, a park). A new call site turns this red until it is classed here.
import ast  # noqa: E402
import glob  # noqa: E402
import warnings  # noqa: E402
TEXT, STATE, LIFT = "text", "state", "lift"
SITES = {   # (file, source, reason expression, keyword fields) → (class, sample reasons for TEXT / LIFT)
    ("lib/account_bitget.py", "'reconciler'", "reason", ("mismatch",)): (TEXT, ["x"]),
    ("lib/account_bitget.py", "'reconciler'", "reason", ()): (TEXT, ["[m] 1 position(s) differ from before the switch: BTC"]),
    ("lib/execute.py", "'execute'", "f'an order or async execution died mid-flight ({labels}) — ledger may be missing fills; "
     "verify positions before resuming'", ()): (TEXT, ["an order died"]),
    ("lib/execute.py", "'execute'", "f'TWAP crashed mid-run for {symbol} — its fills may be missing from the ledger; "
     "verify positions before resuming'", ()): (TEXT, ["TWAP crashed"]),
    ("lib/execute.py", "'reconciler'", "f'{UNPARKED_TAG} {symbol}: chase order {oid} outcome unknown and not parked — check the "
     "position, tell the agent what filled'[:200]", ()):
        (TEXT, ["[order_unconfirmed_unparked] BTCUSDT: chase order 1 outcome unknown and not parked"]),
    ("lib/portfolio.py", "'reconciler'", "reason[:200]", ("unconfirmed",)): (TEXT, ["binance timeout"]),
    # a line of orders.jsonl that cannot be read; a strategy whose state cannot be read and is held nowhere; a fill
    # whose quantity is not a number, in a half-updated workspace
    ("lib/portfolio.py", "'reconciler'", "_BAD_LINE_REASON[_machine_lang()]", ()):
        (TEXT, ["成交紀錄有一行讀不懂", "One line of the fill log can't be read"]),
    # book_account_confirm: the answer found another account (an added account's pause leaves no bind_reset: its words refuse)
    ("lib/portfolio.py", "'reconciler'", "account_changed_reason(venue)", ()):
        (TEXT, ["another binance account is bound — Blave's binance book was reset"]),
    ("lib/portfolio.py", "'reconciler'", "_unplaced_reason(unplaced)", ()): (TEXT, ["策略 x 的 state.json 讀不懂", "Strategy x: its"]),
    ("lib/portfolio.py", "'reconciler'", "f'{msg} — check the position, tell the agent what filled'[:200]", ()):
        (TEXT, ["the fill's executed_qty is not a number"]),
    ("lib/execute.py", "'execute'", "f'{symbol}: {msg} — check the position, tell the agent what filled'[:200]", ()):
        (TEXT, ["BTCUSDT: twap: the fill's vwap is not a number"]),
    ("lib/portfolio.py", "'portfolio'", "f'orders.jsonl write failed ({e}) — the ledger just missed a real fill; verify "
     "positions before resuming'", ()): (TEXT, ["orders.jsonl write failed"]),
    # Hyperliquid API wallet gone / a main key / a foreign agent (spec hyperliquid v10 §3.5): source portfolio is held,
    # the user renews or reconnects in Settings first
    ("runtime/account_reader.py", "'portfolio'", "f'Hyperliquid ({acct}): {msg} {tag}'", ()):
        (TEXT, ["Hyperliquid (hyperliquid__a2): API wallet gone [hl_agent_gone]"]),
    # the same pause tripped by lib/order_hyperliquid when hl_sign refuses the key at signing time (spec v13 §26.2 a)
    ("lib/order_hyperliquid.py", "'portfolio'", "reason", ()):
        (TEXT, ["Hyperliquid (hyperliquid__a2): API wallet gone [hl_agent_gone]", "Hyperliquid: main key [hl_main_key]"]),
    ("manager/close_symbol.py", "'close_symbol'", "f\"{tag} {sym}: a close's outcome is unknown and Blave cannot track it — "
     "check the position, tell the agent what filled\"[:200]", ("unconfirmed",)): (TEXT, ["x"]),
    ("manager/flatten.py", "'flatten'", "'close all positions'", ()): (LIFT, ["close all positions"]),
    ("manager/reconciler.py", "'reconciler'", "msg", ()): (TEXT, [ZH_UNEXPLAINED, ZH_OVERFILL, EN_OVERFILL, *FB_OVERFILL, ZH_LATE, EN_LATE]),
    ("manager/reconciler.py", "'reconciler'", "msg", ("park_mismatch",)): (TEXT, [ZH_UNEXPLAINED]),
    ("manager/reconciler.py", "'reconciler'", "reason", ("**keep",)): (LIFT, [   # _halt: key rejected, read errors —
        "the exchange rejected the API key (binance -2015)",                   # its account trips leave
        "5 consecutive position-read errors the bot could not read"]),         # venue_account.json pending / book_hold
    ("manager/reconciler.py", "'reconciler'", "_unverified_words(venue, 'TXF/MXF/TMF' if what == '?' else what)", ()):
        (TEXT, [EN_UNVERIFIED, "永豐 TXF 有一筆沒回報成交，Blave 確認不了它記帳了沒。"]),
    ("manager/reconciler.py", "'reconciler'", "_unverified_words(venue, pid)", ()): (TEXT, [EN_UNVERIFIED]),
    ("runtime/command_listener.py", "'web'", "args.get('reason') or 'user request'", ()): (LIFT, ["user request", "phone"]),
    ("runtime/command_listener.py", "'reconciler'", "hold.get('reason') or f\"{hold['venue']}: account unconfirmed\"", ()):
        (STATE, ["state/venue_account.json book_hold"]),
    ("runtime/command_listener.py", "'reconciler'", "reason", ()): (STATE, ["state/venue_account.json bind_reset"]),
    ("runtime/command_listener.py", "hang_watch.HALT_SOURCE", "hang_watch.HALT_REASON", ()): (LIFT, ["reconciler hung"]),
    ("runtime/command_listener.py", "'web'", "f\"exchange unbound ({'/'.join(sorted(dropped_ids))})\"", ()):
        (LIFT, ["exchange unbound (binance)"]),
    ("runtime/command_listener.py", "'web'", "f'exchange unbound ({venue_traits.CAPITAL})'", ()):
        (LIFT, ["exchange unbound (capital)"]),
    ("runtime/command_listener.py", "'web'", "'close all positions'", ()): (LIFT, ["close all positions"]),
    ("runtime/command_listener.py", "'web'", "f'close {acct}: .env unreadable — the whole machine is paused, nothing closed'", ()):
        (LIFT, ["close binance__a2: .env unreadable — the whole machine is paused, nothing closed"]),
    ("runtime/command_listener.py", "'web'", "f\"venue rebind ({'/'.join(sorted(evicted_ids))} evicted)\"", ()):
        (LIFT, ["venue rebind (paper evicted)"]),
    ("runtime/command_listener.py", "'web'", "f'{FIRST_BIND_REASON} ({venue})'", ()):
        (LIFT, ["first bind with self-ordering schedules (okx)"]),
    ("runtime/local_daemon.py", "hang_watch.HALT_SOURCE", "hang_watch.HALT_REASON", ()): (LIFT, ["reconciler hung"]),
}
COUNTS = {("manager/reconciler.py", "'reconciler'", "msg", ()): 5, ("manager/flatten.py", "'flatten'", "'close all positions'", ()): 2}
FIELDS_OF = {"mismatch": ["mismatch"], "unconfirmed": ["unconfirmed"], "**keep": []}
from collections import Counter  # noqa: E402
seen = Counter()
for path in sorted(sum((glob.glob(os.path.join(ROOT, d, "*.py")) for d in ("lib", "manager", "runtime")), [])):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(open(path, encoding="utf-8").read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and (getattr(n.func, "attr", None) or getattr(n.func, "id", None)) == "trip_halt" \
                and len(n.args) >= 2:
            kws = tuple(k.arg or "**" + ast.unparse(k.value) for k in n.keywords)
            seen[(os.path.relpath(path, ROOT), ast.unparse(n.args[1]), ast.unparse(n.args[0]), kws)] += 1
want = Counter({k: COUNTS.get(k, 1) for k in SITES})
check(seen == want, f"S1 every trip_halt call site is classed, counted ({sorted((seen - want) + (want - seen))})")
# the reconciler's own words, from its own functions (a reworded text turns this red, not a stale sample)
os.environ["BLAVE_AGENT_HOME"] = BASE
from manager import reconciler as rec  # noqa: E402
from lib import venue_traits  # noqa: E402
real = []
for lang in ("zh", "en"):
    rec._en = (lambda lang=lang: lang == "en")
    real += [rec._unverified_words(venue_traits.SINOPAC, "TXF"),
             rec._halt_words("群益", "群益 app ", "TXF", 1, 3, "0 口", "1 口")]
from lib import portfolio as _lib_pf  # noqa: E402
real.append(_lib_pf.account_changed_reason("fubon"))
for text in real:
    check(halt_release._pause_refusal({"ts": "t", "source": "reconciler", "reason": text}) is not None,
          f"S3 the reconciler's own outcome-unknown words are refused ({text[:50]!r})")
for text in ("1 consecutive position-read errors the bot could not classify (last: x)",
             "the exchange rejected the API key / permission (binance -2015)"):
    check(halt_release._pause_refusal({"ts": "t", "source": "reconciler", "reason": text}) is None,
          f"S4 the two reconciler reasons that lift ({text[:50]!r})")
check(halt_release._pause_refusal({"ts": "t", "source": "reconciler", "reason": "a new reason nobody classed"}) is not None,
      "S5 any other reconciler reason is refused (a list of what lifts, not of what does not)")
for (rel, src, _expr, kws), (kind, samples) in SITES.items():
    source = {"hang_watch.HALT_SOURCE": "hang_watch"}.get(src, src.strip("'"))
    fields = sum((FIELDS_OF.get(k, [k]) for k in kws), [])
    if kind == STATE:
        continue   # refused by the file it writes: B9 / B10 / B14 / Z9
    for sample in samples:
        info = {"ts": "t", "source": source, "reason": sample, **{f: 1 for f in fields}}
        held = halt_release._pause_refusal(info) is not None
        check(held == (kind == TEXT), f"S2 {rel} {source} {sample[:40]!r}: {'refused' if kind == TEXT else 'lifts'}")

# ── W: the Hyperliquid API-wallet pause (runtime/account_reader, source portfolio): refused with its own words,
# never "a fill could not be written" — on the machine's own pause and under a later user pause (Wei 12-17)
from lib import hl_sign  # noqa: E402
check(set(halt_release._HL_WALLET_WORDS) == {hl_sign.AGENT_GONE_TAG, hl_sign.MAIN_KEY_TAG, hl_sign.AGENT_FOREIGN_TAG,
                                             hl_sign.KEY_PLAIN_TAG},
      "W1 the four tags are lib/hl_sign's")
for tag, msg in ((hl_sign.AGENT_GONE_TAG, hl_sign.AGENT_GONE_MSG), (hl_sign.MAIN_KEY_TAG, hl_sign.MAIN_KEY_MSG),
                 (hl_sign.AGENT_FOREIGN_TAG, hl_sign.AGENT_FOREIGN_MSG), (hl_sign.KEY_PLAIN_TAG, hl_sign.KEY_PLAIN_MSG)):
    reason = f"Hyperliquid (hyperliquid__a12): {msg} {tag}"
    why = halt_release._pause_refusal({"ts": "t", "source": "portfolio", "reason": reason})
    button = {hl_sign.AGENT_GONE_TAG: "the user presses Renew in Settings",
              hl_sign.MAIN_KEY_TAG: "presses Change Wallet in Settings"}.get(tag, "presses Reconnect in Settings")
    check(why is not None and "Hyperliquid" in why and button in why and "fill" not in why,
          f"W2 {tag}: refused, says the wallet and the button to press, not a missing fill ({why})")
_gone = {"ts": "t", "source": "portfolio", "reason": "Hyperliquid (x): y [hl_agent_gone]"}
check(halt_release._pause_refusal({**_gone, "told": True}) == halt_release._pause_refusal(_gone), "`told` (runtime _pause_dead_wallets) changes nothing: the wallet's own words")
check("fill could not be written" in (halt_release._pause_refusal(
    {"ts": "t", "source": "portfolio", "reason": "orders.jsonl write failed (x) — the ledger just missed a real fill"}) or ""),
      "W3 the ledger-write pause keeps its words")
case(halt=USER_HALT)
guard.audit("halt_tripped", source="portfolio", reason=f"Hyperliquid (hyperliquid): {hl_sign.AGENT_GONE_MSG} {hl_sign.AGENT_GONE_TAG}")
guard.audit("halt_tripped", source="web", reason="user request")
r = _real_run([sys.executable, "-m", "lib.halt_release", "--dry-run"], capture_output=True, text=True, env=env)
check(r.returncode == 1 and "earlier one" in r.stdout and "API wallet" in r.stdout and "fill" not in r.stdout,
      f"W4 a user pause over the wallet pause: refused for the wallet, not a missing fill ({r.stdout.strip()[:160]})")

# ── K: the rule text ─────────────────────────────────────────────────────────
os.chdir(BASE)


def read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


agents = read("AGENTS.md")
kill = agents[agents.index("## Kill Switch"):agents.index("\n## ", agents.index("## Kill Switch") + 1)]
check("Never clear it (`clear_halt`), even when the user asks" in kill and "python3 -m lib.halt_release --dry-run" in kill
      and "explicitly" in kill and "orders again" in kill and "without 啟動下單" in kill
      and "Audit (what was really sent): `state/audit.jsonl`" in kill,
      "K1 AGENTS.md › Kill Switch: still never clear_halt, the one exception named with its function")
red_line = [l for l in agents.splitlines() if l.startswith("**Deployment redline")]
check(len(red_line) == 1 and "never by you, even when asked" in red_line[0] and "Kill Switch" in red_line[0]
      and "Your own emergency trip: source `'agent'`." in kill,
      "K2 AGENTS.md › Deployment redline: still the user's hands, points at the Kill Switch exception")
libmd = read("references", "lib.md")
check("python3 -m lib.halt_release" in libmd and "HaltReleaseRefused" in libmd,
      "K3 references/lib.md › lib/guard.py documents the function and its refusal")
trap = [l for l in libmd.splitlines() if l.startswith("| `lib/guard.py` |")]
check(len(trap) == 1 and "lib.halt_release" in trap[0], "K4 references/lib.md › pitfalls row names the one way")
handoff = read("references", "cloud-handoff.md")
check("`No module named lib.halt_release` → that machine's workspace is too old" in handoff
      and "python3 -m lib.halt_release --dry-run" in handoff,
      "K6 cloud-handoff.md: the release over SSH, and what an old cloud workspace answers")
steps = read("references", "portfolio-steps.md")
check("python3 -m lib.halt_release" in steps and "OWN" in steps, "K5 references/portfolio-steps.md names the exception")

shutil.rmtree(BASE, ignore_errors=True)
print("all checks passed" if not red else f"FAILED: {red}")
sys.exit(1 if red else 0)
