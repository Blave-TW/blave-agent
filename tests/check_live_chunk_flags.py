"""An over-budget live `strategies` chunk loses backtest.trades (tier 1) and
backtest.daily_returns (tier 2). The web derives "has a backtest" from daily_returns when the
`has_backtest` boolean is absent, so the booleans must be set before stripping — otherwise every
strategy reads as never backtested and 策略組合 / 自動下單 show the 〔新增策略〕 cover.
Definition = api agent_strategies._summary_fields: a non-empty list. No network.

Run: cd blave-agent && .venv/bin/python tests/check_live_chunk_flags.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import strategy_reporter as sr  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def rows(strategies):
    chunk = json.loads(json.dumps(sr.live_chunk(strategies)))
    return chunk, {s["name"]: s for s in chunk["strategies"]}


LONG = [0.001] * 400_000   # ~2.8MB of JSON: over the budget until tier 2 drops it
STRATS = [
    {"name": "full", "backtest": {"daily_returns": LONG, "trades": [{"pnl": 1.0}], "candles": [1]}},
    {"name": "no_trades", "backtest": {"daily_returns": [0.01, -0.02], "trades": []}},
    {"name": "empty_series", "backtest": {"daily_returns": [], "trades": []}},
    {"name": "not_a_list", "backtest": {"daily_returns": {"a": 1}, "trades": "x"}},
    {"name": "no_series_key", "backtest": {"Total Return [%]": 1.0}},
    {"name": "backtest_null", "backtest": None},
    {"name": "no_backtest"},
]
WANT = {"full": (True, True), "no_trades": (True, False), "empty_series": (False, False),
        "not_a_list": (False, False), "no_series_key": (False, False),
        "backtest_null": (False, False), "no_backtest": (False, False)}

chunk, got = rows(STRATS)
check(len(json.dumps(chunk)) <= sr._LIVE_CHUNK_BUDGET, "the chunk was cut down to the budget")
check(all("daily_returns" not in (s.get("backtest") or {}) and "trades" not in (s.get("backtest") or {})
          for s in got.values()),
      "both tiers ran: no daily_returns, no trades left in any strategy")
for name, (bt, tr) in WANT.items():
    check(got[name].get("has_backtest") is bt, f"stripped chunk: {name} has_backtest is {bt}")
    check(got[name].get("has_trades") is tr, f"stripped chunk: {name} has_trades is {tr}")
check("has_backtest" not in STRATS[0] and STRATS[0]["backtest"]["daily_returns"] is LONG,
      "input strategies untouched")

_, small = rows([s for s in STRATS if s["name"] != "full"])
check("daily_returns" in small["no_trades"]["backtest"], "under budget: nothing stripped")
for name, (bt, tr) in WANT.items():
    if name != "full":
        check(small[name].get("has_backtest") is bt and small[name].get("has_trades") is tr,
              f"unstripped chunk: {name} carries the same booleans")

print("FAILED" if fails else "ALL OK")
sys.exit(1 if fails else 0)
