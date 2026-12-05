"""The report says which strategies need their backtest rerun (spec retention-p1-2026-12-04 §4) and whether
the workspace releases reduces while waiting for a new signal (§2.2).

stale_backtest: portfolio_reporter lists the strategies whose strategy.py is not the code of a stored version —
the one comparison command_listener._stale_backtest_refusal makes on save (strategy_reporter.backtest_stale).
Every fixture is judged by both and they must agree; the pages only read the list (no second copy in JS).
  stale: code edited after v1; edited after v2 while the index still has v1 and v2
  not stale: v1 as backtested; DISPLAY_NAME-only edit; restored to an older stored version; a renaming lib with
    the blob's code (name-blind); never versioned; unreadable index; index without hashes
  Type B (no INTERVAL) with an index: the save does not judge it; the list may (a Type B never gets an index
    from lib — only a hand-made one), so it is left out of the parity loop
can_wait_reduce: keyed on lib/portfolio.py's WAIT_REDUCE_MIN_SHRINK (the 10% rule that also writes wait_position /
  wait_amount into the snapshot); absent → false, unreadable → false. build_report carries both keys.

Run: cd blave-agent && .venv/bin/python tests/check_stale_backtest_report.py
"""
import json
import os
import shutil
import sys
import tempfile
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="stale-backtest-report-")
WS = os.path.join(BASE, "workspace")
for d in ("lib", "manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
with open(os.path.join(WS, "manager", "wait_for_bar.py"), "w") as f:
    f.write("# present\n")
with open(os.path.join(WS, "lib", "strategy.py"), "w") as f:
    f.write("# lib stand-in\n")
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import strategy_reporter as sr  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
import command_listener as cl  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def src(name, body="x = 1", display="名字", interval='INTERVAL = "1h"\n'):
    return textwrap.dedent(f'''\
        # Type:     A
        STRATEGY_NAME = "{name}"
        DISPLAY_NAME = "{display}"
        SYMBOL = "BTCUSDT"
        ''') + interval + body + "\n"


def write(name, text):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "strategy.py"), "w", encoding="utf-8") as f:
        f.write(text)


def version(name, n, code, current=None, items=None, blob_hash=True, raw=False):
    vd = os.path.join(WS, "strategies", name, "versions")
    os.makedirs(vd, exist_ok=True)
    h = (sr.raw_code_hash if raw else sr.code_hash)(code.encode("utf-8"))
    with open(os.path.join(vd, f"v{n}.json"), "w", encoding="utf-8") as f:
        json.dump({"code": code, **({"code_hash": h} if blob_hash else {})}, f)
    p = os.path.join(vd, "index.json")
    idx = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"items": []}
    idx["items"] = items if items is not None else idx["items"] + [{"n": n, "code_hash": h}]
    idx["current"] = current if current is not None else n
    with open(p, "w", encoding="utf-8") as f:
        json.dump(idx, f)


# stale: edited after v1
write("s_edit", src("s_edit"))
version("s_edit", 1, src("s_edit"))
write("s_edit", src("s_edit", "x = 2"))
# stale: v1, v2 stored, file now a third code
write("s_two", src("s_two"))
version("s_two", 1, src("s_two"))
version("s_two", 2, src("s_two", "x = 2"))
write("s_two", src("s_two", "x = 3"))
# fine: as backtested
write("s_ok", src("s_ok"))
version("s_ok", 1, src("s_ok"))
# fine: DISPLAY_NAME-only edit
write("s_name", src("s_name"))
version("s_name", 1, src("s_name"))
write("s_name", src("s_name", display="改名"))
# fine: restored to v1 while v2 exists
write("s_back", src("s_back"))
version("s_back", 1, src("s_back"))
version("s_back", 2, src("s_back", "x = 2"))
write("s_back", src("s_back"))
# fine: the index has no hashes but the current blob's code matches (only the blob is read)
write("s_blob", src("s_blob"))
version("s_blob", 1, src("s_blob"), items=[{"n": 1}])
# stale: the index has no hashes, the current blob's code differs
write("s_blobx", src("s_blobx"))
version("s_blobx", 1, src("s_blobx"), items=[{"n": 1}])
write("s_blobx", src("s_blobx", "x = 9"))
# not judged: no hash anywhere
write("s_nohash", src("s_nohash", "x = 5"))
version("s_nohash", 1, src("s_nohash"), items=[{"n": 1}], blob_hash=False)
os.remove(os.path.join(WS, "strategies", "s_nohash", "versions", "v1.json"))
# stale: the index's stamps exist but the current version's blob is gone (still judged on the stamps)
write("s_noblob", src("s_noblob"))
version("s_noblob", 1, src("s_noblob"))
os.remove(os.path.join(WS, "strategies", "s_noblob", "versions", "v1.json"))
write("s_noblob", src("s_noblob", "x = 7"))
# not judged: never versioned, unreadable index
write("s_never", src("s_never"))
write("s_broken", src("s_broken"))
os.makedirs(os.path.join(WS, "strategies", "s_broken", "versions"))
with open(os.path.join(WS, "strategies", "s_broken", "versions", "index.json"), "w") as f:
    f.write("{not json")

listed = set(pr.stale_backtests())
want = {"s_edit", "s_two", "s_blobx", "s_noblob"}
check(listed == want, f"the report lists exactly the edited ones ({sorted(listed)})")
names = ["s_edit", "s_two", "s_ok", "s_name", "s_back", "s_blob", "s_blobx", "s_noblob", "s_nohash", "s_never", "s_broken"]
for n in names:
    refused = cl._stale_backtest_refusal(n) is not None
    check(refused == (n in listed), f"{n}: save refusal ({refused}) and the report ({n in listed}) agree")

# a renaming lib: the stored code is compared name-blind (the blob, not the index stamp)
write("s_flip", src("s_flip", display="新名"))
version("s_flip", 1, src("s_flip"), items=[{"n": 1, "code_hash": "0000000000000000"}], raw=True)
check("s_flip" in pr.stale_backtests(), "a lib that does not rename: a DISPLAY_NAME change reads as an edit (cached)")
with open(os.path.join(WS, "lib", "strategy.py"), "a") as f:
    f.write("STRATEGY_RENAME = 1\n")
sr._lib_restore_cache.clear()
check("s_flip" not in pr.stale_backtests(),
      "…the lib turns renaming: the cached answer is dropped without the strategy's files changing (audit rel-0172 B-4)")
write("s_ren", src("s_ren", display="新名"))
version("s_ren", 1, src("s_ren"), items=[{"n": 1, "code_hash": "0000000000000000"}], raw=True)   # an older lib stamped the raw bytes
check("s_ren" not in pr.stale_backtests() and cl._stale_backtest_refusal("s_ren") is None,
      "renaming lib: a DISPLAY_NAME change against the blob's code is not stale (both sides)")

# the list follows the file: fix the code → it drops out on the next report (cache keyed on the files)
write("s_edit", src("s_edit"))
check("s_edit" not in pr.stale_backtests(), "s_edit restored to its v1 code drops out of the list")
write("s_edit", src("s_edit", "x = 4"))
check("s_edit" in pr.stale_backtests(), "…and comes back when edited again")

# can_wait_reduce
pf = os.path.join(WS, "lib", "portfolio.py")
check(pr._workspace_can_wait_reduce() is False, "no lib/portfolio.py → can_wait_reduce false")
with open(pf, "wb") as f:
    f.write("# signal_gate 舊版\n".encode("utf-8"))
check(pr._workspace_can_wait_reduce() is False, "a gate-only lib (no 10% rule) → false")
with open(pf, "wb") as f:
    f.write("# 等新訊號\nWAIT_REDUCE_MIN_SHRINK = 0.10\n".encode("utf-8"))
check(pr._workspace_can_wait_reduce() is True, "lib with WAIT_REDUCE_MIN_SHRINK → true")

with open(os.path.join(ROOT, "runtime", "portfolio_reporter.py"), encoding="utf-8") as f:
    text = f.read()
check('"can_wait_reduce": _workspace_can_wait_reduce()' in text and '"stale_backtest": stale_backtests()' in text,
      "build_report carries can_wait_reduce and stale_backtest")

shutil.rmtree(BASE, ignore_errors=True)
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
