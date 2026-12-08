"""strategy_reporter._extract keeps each strategy file's parse while the file is unchanged (spec
agent-reporter-rescan-cpu-2026-12-08 change 3): web_bridge's watcher calls signature() every 3 seconds and
agent_turn after every tool step, and each call read and ast-parsed every strategy file.

  0 a warm _scan_sources parses nothing; a returned row is a copy (changing it does not change the next one)
  1 a rename the way lib/strategy.py does it (replace the file, put the old mtime back) with a name of the
    same byte length is seen at once: _scan_sources, scan() and the report marker carry the new name.
    POSIX: an in-place rewrite of the same size with the mtime put back is seen too (ctime)
  2 after a scan(), _scan_sources' rows carry no backtest; stats.json deleted → scan() has no backtest;
    source.json deleted → no source_marketplace_id
  3 a new strategy file stays hidden during the newborn grace and shows once it is past it
  4 a file whose mtime is not at least 2 s old, or is in the future, is read again every time
  5 a deleted strategy's parse leaves the cache
  6 the desktop app does not cache (its workspace may be on FAT/exFAT or a synced folder, where a
    same-length rename can keep every stamp): BLAVE_AGENT_LOCAL=1 at import, and agent_turn's local chat
    turn (which has no such env) switching it off

Run: cd blave-agent && .venv/bin/python tests/check_extract_cache.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="extract-cache-")
WS = os.path.join(BASE, "workspace")
for d in ("lib", "manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.environ.update(BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_STATE=os.path.join(BASE, "state"))
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import strategy_reporter as R  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


OLD = time.time() - 3600


def path(name):
    return os.path.join(WS, "strategies", name, "strategy.py")


def write(name, display, body="x = 1", mtime=OLD):
    os.makedirs(os.path.dirname(path(name)), exist_ok=True)
    with open(path(name), "w", encoding="utf-8") as f:
        f.write(f'STRATEGY_NAME = "{name}"\nDISPLAY_NAME = "{display}"\nMODE = "backtest"\n{body}\n')
    if mtime is not None:
        os.utime(path(name), (mtime, mtime))


def rows():
    return {s["name"]: s for s in R._scan_sources()}


parses = []
real_consts = R.strategy_consts


def counted(src):
    parses.append(1)
    return real_consts(src)


R.strategy_consts = counted

for n in ("alpha", "beta", "gamma"):
    write(n, f"{n} 一")
    os.makedirs(os.path.join(WS, "strategies", n), exist_ok=True)
with open(os.path.join(WS, "strategies", "beta", "stats.json"), "w") as f:
    json.dump({"symbol": "BTCUSDT", "daily_returns": [0.1]}, f)
with open(os.path.join(WS, "strategies", "gamma", "source.json"), "w") as f:
    json.dump({"marketplace_id": 42}, f)

# 0
first = rows()
parses.clear()
warm = rows()
check(parses == [] and warm == first, f"0 warm _scan_sources: nothing parsed ({len(parses)}), same rows")
warm["alpha"]["display_name"] = "mutated"
warm["alpha"]["backtest"] = {"ghost": 1}
again = rows()
check(again["alpha"]["display_name"] == "alpha 一" and "backtest" not in again["alpha"],
      "0 a returned row is a copy: changing it does not reach the next call")

# 1
st0 = os.stat(path("alpha"))
new = open(path("alpha"), encoding="utf-8").read().replace("alpha 一", "alpha 二")
tmp = path("alpha") + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    f.write(new)
os.replace(tmp, path("alpha"))
os.utime(path("alpha"), ns=(st0.st_atime_ns, st0.st_mtime_ns))
st1 = os.stat(path("alpha"))
check((st1.st_mtime_ns, st1.st_size) == (st0.st_mtime_ns, st0.st_size), "(fixture: same mtime and size after the rename)")
marker_before = R.strategy_marker(first["alpha"])
after = rows()
full = {s["name"]: s for s in R.scan()}
check(after["alpha"]["display_name"] == "alpha 二" and "alpha 二" in after["alpha"]["code"],
      "1 same-length rename (replace + old mtime back): _scan_sources has the new name at once")
check(full["alpha"]["display_name"] == "alpha 二" and R.strategy_marker(full["alpha"]) != marker_before,
      "1 …scan() too, and the report marker changed (it will be sent)")
if os.name != "nt":
    st0 = os.stat(path("alpha"))
    with open(path("alpha"), "r+", encoding="utf-8") as f:
        text = f.read()
        f.seek(0)
        f.write(text.replace("alpha 二", "alpha 三"))
    os.utime(path("alpha"), ns=(st0.st_atime_ns, st0.st_mtime_ns))
    st1 = os.stat(path("alpha"))
    check((st1.st_ino, st1.st_mtime_ns, st1.st_size) == (st0.st_ino, st0.st_mtime_ns, st0.st_size),
          "(fixture: same inode, mtime and size after the in-place rewrite)")
    check(rows()["alpha"]["display_name"] == "alpha 三", "1 in-place same-size rewrite with the mtime put back: seen (ctime)")

# 2
R.scan()
check(not any("backtest" in s for s in R._scan_sources()), "2 after scan(), _scan_sources' rows carry no backtest")
os.remove(os.path.join(WS, "strategies", "beta", "stats.json"))
check("backtest" not in {s["name"]: s for s in R.scan()}["beta"], "2 stats.json deleted: scan() has no backtest")
check(rows()["gamma"].get("source_marketplace_id") == 42, "(fixture: source.json read)")
os.remove(os.path.join(WS, "strategies", "gamma", "source.json"))
check("source_marketplace_id" not in rows()["gamma"] and "source_marketplace_id" not in R.scan()[2],
      "2 source.json deleted: no source_marketplace_id")

# 3
write("delta", "delta", mtime=None)
check("delta" not in rows(), "3 a new strategy file is hidden during the newborn grace")
past = time.time() - R._NEWBORN_GRACE_S - 5
os.utime(path("delta"), (past, past))
check("delta" in rows(), "3 …and shows once past it")

# 4
for label, mtime in (("old", OLD), ("young", time.time()), ("future", time.time() + 3600)):
    write("eps", "eps 一", mtime=mtime)
    R._extract(path("eps"), "eps")
    # an entry with the file's exact stamp but other content: what a same-stamp rewrite would leave
    R._extract_cache[path("eps")] = (R._source_stamp(os.stat(path("eps"))), "eps", {"display_name": "planted"})
    got = R._extract(path("eps"), "eps")["display_name"]
    if label == "old":
        check(got == "planted", "(fixture: an old file's entry is served from the cache)")
    else:
        check(got == "eps 一", f"4 {label} mtime: read again even with an entry of the same stamp")

# 5
shutil.rmtree(os.path.join(WS, "strategies", "gamma"))
rows()
check(not any("gamma" in p for p in R._extract_cache), "5 a deleted strategy's parse leaves the cache")

# 6
import importlib  # noqa: E402
os.environ["BLAVE_AGENT_LOCAL"] = "1"
R = importlib.reload(R)
os.environ.pop("BLAVE_AGENT_LOCAL")
R.strategy_consts = counted
write("zeta", "zeta 一")
for label in ("BLAVE_AGENT_LOCAL=1", "switched off by agent_turn"):
    R._extract(path("zeta"), "zeta")
    R._extract_cache[path("zeta")] = (R._source_stamp(os.stat(path("zeta"))), "zeta", {"display_name": "planted"})
    check(R._extract(path("zeta"), "zeta")["display_name"] == "zeta 一", f"6 {label}: never served from a cache")
    R = importlib.reload(R)
    R.strategy_consts = counted
    R._extract_cache_on = False
src = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()
check('sink = LocalSink(args.session_id)\n        strategy_reporter._extract_cache_on = False' in src,
      "6 agent_turn turns the cache off right where it builds the desktop's LocalSink")

shutil.rmtree(BASE, ignore_errors=True)
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
