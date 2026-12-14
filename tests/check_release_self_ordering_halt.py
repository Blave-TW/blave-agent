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
  K  AGENTS.md, references/lib.md and references/portfolio-steps.md name the exception and its script

No network, no process. Run: .venv/bin/python tests/check_release_self_ordering_halt.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = tempfile.mkdtemp(prefix="release-own-halt-")
os.chdir(BASE)
os.environ.pop("BLAVE_ACCOUNT", None)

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

# ── B: automatic pauses ──────────────────────────────────────────────────────
case(halt={"ts": "t", "reason": "binance: account unconfirmed", "source": "reconciler"})
refused_cleanly("B1 the reconciler's pause", "automatic pause")
case(halt={"ts": "t", "reason": "exchange unbound (binance)", "source": "web"})
refused_cleanly("B2 the unbind's pause (source web, written by the machine)", "automatic pause")
case(halt={"ts": "t", "reason": "venue rebind (paper evicted)", "source": "web"})
refused_cleanly("B3 a rebind's pause", "automatic pause")
case(halt={**USER_HALT, "unexplained": [{"park_id": "p1"}]})
refused_cleanly("B4 the user's pause with an order of unknown outcome on it", "unexplained")
case(halt={"ts": "t", "reason": "orders.jsonl write failed", "source": "portfolio"})
refused_cleanly("B5 the book-write failure pause", "automatic pause")
case(halt="{not json")
refused_cleanly("B6 an unreadable HALT", "cannot be read")
case(halt={"ts": "t", "reason": "reconciler hung 3 times", "source": "hang_watch"})
refused_cleanly("B7 hang watch", "automatic pause")
case(halt={"ts": "t", "reason": "close all positions", "source": "flatten"})
refused_cleanly("B8 a close-all", "automatic pause")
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
guard.trip_halt("binance: API key rejected", "reconciler")
guard.trip_halt("user request", "web")
refused_cleanly("B15 the user's 停 written over an automatic pause", "earlier automatic pause")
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
refused_cleanly("D3 restart stop + an automatic pause", "automatic pause", restart=True)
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
check(r.returncode == 0 and json.loads(r.stdout.strip().splitlines()[-1]) == {"released": ["halt"], "account_pauses_kept": []}
      and not os.path.exists("state/HALT"), f"CLI2 released: exit 0, the result as JSON ({r.stdout.strip()[-80:]})")

# ── K: the rule text ─────────────────────────────────────────────────────────
os.chdir(BASE)


def read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


agents = read("AGENTS.md")
kill = agents[agents.index("## Kill Switch"):agents.index("\n## ", agents.index("## Kill Switch") + 1)]
check("Never clear it (`clear_halt`), even when the user asks" in kill and "python3 -m lib.halt_release" in kill
      and "explicitly" in kill,
      "K1 AGENTS.md › Kill Switch: still never clear_halt, the one exception named with its function")
red_line = [l for l in agents.splitlines() if l.startswith("**Deployment redline")]
check(len(red_line) == 1 and "never by you, even when asked" in red_line[0] and "Kill Switch" in red_line[0],
      "K2 AGENTS.md › Deployment redline: still the user's hands, points at the Kill Switch exception")
libmd = read("references", "lib.md")
check("python3 -m lib.halt_release" in libmd and "HaltReleaseRefused" in libmd,
      "K3 references/lib.md › lib/guard.py documents the function and its refusal")
trap = [l for l in libmd.splitlines() if l.startswith("| `lib/guard.py` |")]
check(len(trap) == 1 and "lib.halt_release" in trap[0], "K4 references/lib.md › pitfalls row names the one way")
steps = read("references", "portfolio-steps.md")
check("python3 -m lib.halt_release" in steps and "OWN" in steps, "K5 references/portfolio-steps.md names the exception")

shutil.rmtree(BASE, ignore_errors=True)
print("all checks passed" if not red else f"FAILED: {red}")
sys.exit(1 if red else 0)
