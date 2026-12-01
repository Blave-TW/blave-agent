"""A live `strategies` chunk that is still over the budget after both backtest tiers (the weight
is in `code` / `scan` / `wf`…, which those tiers never touch) used to go out as is and the api's
2MB /report cap answered 413: the web workspace got no list update at all. Now the rows the turn
did not touch shrink to summary rows, then all of them; when even that does not fit live_chunk
returns None and both callers send nothing. No network.

Run: cd blave-agent && .venv/bin/python tests/check_live_chunk_summary_tier.py
"""
import atexit
import copy
import json
import os
import shutil
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
BASE = tempfile.mkdtemp(prefix="check-live-chunk-summary-")
atexit.register(shutil.rmtree, BASE, True)
WS = os.path.join(BASE, "workspace")
os.makedirs(WS)
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
sdk = types.ModuleType("claude_agent_sdk")
sdk.HookMatcher = lambda matcher=None, hooks=None: {"matcher": matcher, "hooks": hooks}
sys.modules["claude_agent_sdk"] = sdk
import agent_turn  # noqa: E402
import strategy_reporter as sr  # noqa: E402
import web_bridge  # noqa: E402

fails = 0
BUDGET = sr._LIVE_CHUNK_BUDGET


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def size(chunk):
    return len(json.dumps(chunk))


def strat(i, code):
    return {"name": f"s{i:02d}", "display_name": f"策略 {i}", "description": "d", "logic": "l",
            "status": "live" if i % 2 else "draft", "code": code, "is_portfolio": False,
            "type": "A", "market": "crypto", "source_marketplace_id": i,
            "backtest": {"symbol": "txf", "Generated At": 1700000000 + i, "Sharpe Ratio": 1.2,
                         "daily_returns": [0.01, -0.02], "daily_dates": ["2026-01-01", "2026-01-02"],
                         "trades": [{"pnl": 1.0}] if i % 3 else [], "candles": [1, 2]},
            "scan": {"generated_at": 1700000000, "grid": [[1.0] * 20] * 20},
            "wf": {"folds": [1, 2, 3]}, "versions": {"current": 1, "items": [{"n": 1}]},
            "perf": {"state": "idle"}, "transfer": {"state": "none"},
            "images": [{"file": "pnl.png", "b64": "x" * 10}]}


CODE = "策略" * 15_000          # 30k Chinese chars = 180KB once json.dumps escapes them
BIG = [strat(i, CODE) for i in range(48)]
before = copy.deepcopy(BIG)

# -- over the budget after both backtest tiers, nothing touched: every row a summary --
tier2 = [{k: v for k, v in s.items() if k != "images"} for s in BIG]
for s in tier2:
    s["backtest"] = {k: v for k, v in s["backtest"].items()
                     if k not in ("candles", "trades", "daily_returns", "daily_dates")}
check(size({"type": "strategies", "strategies": tier2}) > 2 * 1024 * 1024,
      "fixture: the two backtest tiers alone leave it over the api's 2MB cap")

chunk = sr.live_chunk(BIG)
rows = chunk["strategies"]
check(size(chunk) <= BUDGET, "all summaries: within the budget")
check([r["name"] for r in rows] == [s["name"] for s in BIG], "all summaries: every strategy still listed, same order")
check(all(r["has_backtest"] is True for r in rows), "all summaries: has_backtest kept on every row")
check(all(r["has_trades"] is bool(s["backtest"]["trades"]) for r, s in zip(rows, BIG)),
      "all summaries: has_trades kept on every row")
check(all("code" not in r and "backtest" not in r and "scan" not in r for r in rows),
      "all summaries: no `code` (the web reads a row without it as a summary), no backtest / scan")
check(all(r["symbol"] == "txf" and r["source_marketplace_id"] == s["source_marketplace_id"]
          and r["status"] == s["status"] and r["display_name"] == s["display_name"]
          and r["is_portfolio"] is False and r["market"] == "crypto"
          for r, s in zip(rows, BIG)),
      "all summaries: symbol lifted from backtest; the list fields the web reads are kept")
check(BIG == before, "input strategies untouched")

# -- the turn touched two: those stay full objects, the rest become summaries --
chunk = sr.live_chunk(BIG, touched={"s03", "s07", "not_a_strategy"})
by = {r["name"]: r for r in chunk["strategies"]}
check(size(chunk) <= BUDGET, "touched kept: within the budget")
check(chunk["touched"] == ["not_a_strategy", "s03", "s07"], "touched kept: the touched list still rides along")
check(all(by[n]["code"] == CODE and by[n]["scan"] == BIG[0]["scan"] and by[n]["versions"] == BIG[0]["versions"]
          and by[n]["backtest"]["Generated At"] == 1700000000 + int(n[1:]) for n in ("s03", "s07")),
      "touched kept: touched rows keep code / scan / versions / backtest metrics")
check(all("code" not in r for n, r in by.items() if n not in ("s03", "s07")) and len(by) == 48,
      "touched kept: every other row is a summary")
check(all(r["has_backtest"] is True and isinstance(r["has_trades"], bool) for r in by.values()),
      "touched kept: both booleans on every row")
check(BIG == before, "input strategies untouched (touched run)")

# -- the touched rows alone are over the budget: they shrink too --
chunk = sr.live_chunk(BIG, touched={s["name"] for s in BIG})
check(size(chunk) <= BUDGET and all("code" not in r and r["has_backtest"] is True for r in chunk["strategies"]),
      "all touched: falls through to all summaries, within the budget")

# -- summaries that still do not fit: nothing to send --
huge = [dict(strat(i, "x"), display_name="n" * 200_000) for i in range(10)]
check(sr.live_chunk(huge) is None, "summaries over the budget: live_chunk returns None")

# -- under the budget: not one field lost --
small = [strat(i, "print(1)\n") for i in range(5)]
small_before = copy.deepcopy(small)
chunk = sr.live_chunk(small)
want = [dict({k: v for k, v in s.items() if k != "images"}, has_backtest=True,
             has_trades=bool(s["backtest"]["trades"])) for s in small]
check(chunk == {"type": "strategies", "strategies": want}, "under budget: rows equal the input plus the two booleans")
check(small == small_before, "input strategies untouched (under budget)")

# -- both callers send nothing on None --
class Sink:
    sent = []

    def _send(self, chunk):
        self.sent.append(chunk)


sr_scan, sr_sig = sr.scan, sr.signature
try:
    sr.signature = lambda *a, **k: "sig-new"
    sr.scan = lambda *a, **k: huge
    got = agent_turn._maybe_push_strategies(Sink(), "sig-old")
    check(Sink.sent == [] and got == "sig-new", "agent_turn: None chunk is not sent, the signature is adopted")
    sr.scan = lambda *a, **k: small
    agent_turn._maybe_push_strategies(Sink(), "sig-old", touched={"s01"})
    check(len(Sink.sent) == 1 and Sink.sent[0]["type"] == "strategies", "agent_turn: a fitting chunk is still sent")

    posted = []
    sr.attach_images = lambda s: {}
    sr.report_cache = lambda *a, **k: None
    web_bridge.urllib.request.urlopen = lambda req, timeout=None: posted.append(req) or (_ for _ in ()).throw(OSError("no network"))
    sr.scan = lambda *a, **k: huge
    web_bridge._sync_strategies_locked()
    check(posted == [], "web_bridge: None chunk is not posted")
    sr.scan = lambda *a, **k: BIG
    web_bridge._sync_strategies_locked()
    check(len(posted) == 1 and len(posted[0].data) <= BUDGET, "web_bridge: an over-budget inventory posts a body within the budget")
finally:
    sr.scan, sr.signature = sr_scan, sr_sig

print("FAILED" if fails else "ALL OK")
sys.exit(1 if fails else 0)
