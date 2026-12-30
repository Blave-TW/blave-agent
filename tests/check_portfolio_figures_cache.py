"""portfolio_reporter's per-strategy figures (策略管理: annualised return / vol, Sharpe, MDD) are cached on
disk, not only in the process (spec agent-reporter-rescan-cpu-2026-12-08 change 1). The timer, the .path unit
and account_reader's kick each start a new process; with an in-process cache only, every one of them parsed
every stats.json (192 MB on openclaw-59) for four numbers per strategy.

A fresh process is simulated with importlib.reload (the module dict starts empty again).
  1 a fresh process parses no unchanged stats.json, and its rows equal the cold run's (ran_at included)
  2 a rewritten stats.json (a backtest, a restore's re-run, 更新績效) is parsed again and its new figures
    are reported; the others are still not parsed
  3 a deleted strategy leaves the report and the cache file
  4 a cache file that is garbage, has a malformed entry, is missing, or cannot be read or written: the
    figures are still right and main() still reports
  5 main() reports on every run, including one where nothing changed (the report is the machine's heartbeat)

Run: cd blave-agent && .venv/bin/python tests/check_portfolio_figures_cache.py
"""
import importlib
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="figures-cache-")
WS = os.path.join(BASE, "workspace")
STATE = os.path.join(BASE, "state")
for d in ("lib", "manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.environ.update(BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_STATE=STATE,
                  BLAVE_PROXY_TOKEN="t")
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import strategy_reporter as sr  # noqa: E402
import portfolio_reporter as pr  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def stats(name, rets, mtime):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "stats.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"daily_returns": rets, "daily_dates": [f"2024-01-{i + 1:02d}" for i in range(len(rets))],
                   "Sharpe Ratio": 1.5, "Max Drawdown [%]": -10.0}, f)
    os.utime(p, (mtime, mtime))


T = 1_700_000_000
for i in range(5):
    stats(f"s{i}", [0.01 * (i + 1), -0.005, 0.002], T + i)

parsed = []


def fresh():
    """A new reporter process: the module re-imported, its figures parser counted."""
    global pr
    pr = importlib.reload(pr)
    pr.scheduled_strategies = pr.own_schedule = lambda: []   # no real crontab from a test
    real = pr._strategy_figures

    def counted(name, path):
        parsed.append(name)
        return real(name, path)
    pr._strategy_figures = counted
    parsed.clear()


def rows():
    return {r["name"]: r for r in pr._manager_strategies()}


fresh()
cold = rows()
check(sorted(parsed) == [f"s{i}" for i in range(5)] and len(cold) == 5, "cold: every stats.json parsed once")
check(all(cold[f"s{i}"]["ran_at"] == T + i for i in range(5)), "ran_at is each stats.json's mtime")
parsed.clear()
rows()
check(parsed == [], "same process, nothing changed: nothing parsed")

# 1
fresh()
warm = rows()
check(parsed == [], f"fresh process, nothing changed: no stats.json parsed (parsed {len(parsed)})")
check(warm == cold, "…and its rows equal the cold run's, ran_at included")

# 2
stats("s2", [0.05, 0.04, 0.03, 0.02], T + 100)
fresh()
after = rows()
check(parsed == ["s2"], f"a rewritten stats.json is parsed again, only that one ({parsed})")
check(after["s2"]["days"] == 4 and after["s2"]["ann_return_pct"] != cold["s2"]["ann_return_pct"]
      and after["s2"]["ran_at"] == T + 100, "…and its new figures and ran_at are reported")
# same size, same mtime second, new content: the stamp is nanoseconds and size, not whole seconds
p2 = os.path.join(WS, "strategies", "s2", "stats.json")
size = os.path.getsize(p2)
stats("s2", [0.06, 0.04, 0.03, 0.02], T + 100)
os.utime(p2, ns=((T + 100) * 10 ** 9 + 7, (T + 100) * 10 ** 9 + 7))
check(os.path.getsize(p2) == size, "(fixture: the rewrite kept the size)")
fresh()
again = rows()
check(parsed == ["s2"] and again["s2"]["ann_return_pct"] != after["s2"]["ann_return_pct"],
      "a rewrite inside the same second with the same size is still parsed again")

# 3
shutil.rmtree(os.path.join(WS, "strategies", "s4"))
fresh()
gone = rows()
cache_file = pr._figures_cache_path()
on_disk = json.load(open(cache_file, encoding="utf-8"))
check("s4" not in gone and not any(k.endswith(os.path.join("s4", "stats.json")) for k in on_disk),
      "a deleted strategy leaves the report and the cache file")
check(len(on_disk) == 4, f"the cache file holds the four that remain ({len(on_disk)})")

# 4
want = rows()
for label, setup in (
        ("garbage", lambda: open(cache_file, "w").write("{not json")),
        ("a list, not an object", lambda: open(cache_file, "w").write("[1, 2]")),
        ("missing", lambda: os.remove(cache_file)),
        ("malformed entries", lambda: open(cache_file, "w").write(json.dumps(
            {k: ([1, 2] if i % 2 else ["x", None, {"name": "evil"}]) for i, k in enumerate(on_disk)}))),
        ("entries that are not figures", lambda: open(cache_file, "w").write(json.dumps(
            {k: [v[0], v[1], "bogus" if i % 2 else [1]] for i, (k, v) in enumerate(on_disk.items())})))):
    setup()
    fresh()
    got = rows()
    check(got == want and sorted(parsed) == sorted(want), f"cache file {label}: every one parsed, rows right")
    fresh()
    rows()
    check(parsed == [], f"cache file {label}: the next process reads the rewritten cache")

os.remove(cache_file)
os.makedirs(cache_file)   # cannot be read or replaced
fresh()
check(rows() == want, "cache file unreadable and unwritable: rows right")

sent = []
pr.report = lambda payload, token=None: sent.append(payload) or '{"acked_through": 0, "status": "ok"}'
pr.main()
check(len(sent) == 1 and len(sent[0]["manager"]["strategies"]) == 4,
      "…and main() still reports, with the figures")
shutil.rmtree(cache_file)

# 5
for n in range(2):
    fresh()
    sent.clear()
    pr.report = lambda payload, token=None: sent.append(payload) or '{"acked_through": 0, "status": "ok"}'
    pr.main()
    check(len(sent) == 1 and len(sent[0]["manager"]["strategies"]) == 4,
          f"run {n + 1}: main() reports with the figures" + (" (nothing changed since the last run)" if n else ""))
check(parsed == [], "…the second without parsing any stats.json")

src = open(os.path.join(ROOT, "runtime", "portfolio_reporter.py"), encoding="utf-8").read()
check('row["ran_at"] = int(st.st_mtime)' in src, "ran_at still read from the stat, never from the cache")

shutil.rmtree(BASE, ignore_errors=True)
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
