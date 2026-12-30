"""Minimal check: references/quick-type-a.md — the one page a plain Type A strategy is written from — still runs.

It is a second copy of the template and of the scan script, so it goes stale without a sound when lib moves on.
The three code blocks are cut out of the page and run as written, in a temp workspace on made-up bars (the copy of
lib/data.py ends with a stub for the one function every fetcher goes through; no network).

  1. start to finish on basic, on full with the user's version pinned, and on full unpinned with a worse last round:
     scan.json, wf.json and the version guide are there, the walk-forward is refused before finish, the unpinned
     finish puts the best round back; a plateau that changes nothing needs no guide to finish
  2. the header and the constants are TEMPLATE_A.py's, and FEE is lib.costs' default (swap, and the spot one named)
  3. lib/quality_check and runtime/strategy_transfer.check_name take the two files
  4. the OKX, OKX spot, BingX and Hyperliquid calls named in the comment fetch that venue's bars and lib.venue_wiring
     says so; a leftover fetch_kline says Binance. Bollinger 2.0 / 2.5, a z-score pair and two negative thresholds scan
     both ranges and walk forward; `scan.py wf 365 60` reaches the windows
  5. AGENTS.md and strategy-code.md point here with the same scope; the page keeps its size
  6. the checks above fail when the page is broken the way they are meant to catch

Run: cd blave-agent && .venv/bin/python tests/check_quick_type_a.py   (about 3 minutes)
"""
import ast
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "runtime")]
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_TURN_ID", "BLAVE_TURN_PID", "BLAVE_MODE", "BLAVE_QUIET"):
    os.environ.pop(k, None)

import strategy_transfer as T  # noqa: E402
from lib import quality_check  # noqa: E402
from lib.costs import default_fee  # noqa: E402

PAGE = (ROOT / "references" / "quick-type-a.md").read_text(encoding="utf-8")
BLOCKS = [b.split("```")[0] for b in PAGE.split("```python\n")[1:]]
NAME = "btc_sma_cross"
fails = 0


def check(cond, msg, detail=""):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg + ("" if cond or not detail else f"\n        → {str(detail)[-700:]}"), flush=True)
    fails += (not cond)


def sub(text, *pairs):
    for a, b in pairs:
        if a not in text:
            raise SystemExit(f"FAIL: the page no longer has the line this test edits: {a!r}")
        text = text.replace(a, b)
    return text


check(len(BLOCKS) == 3, "the page has its three python blocks (strategy.py, scan.py, version guide)", len(BLOCKS))
if len(BLOCKS) != 3:
    sys.exit(1)
STRATEGY, SCAN, GUIDE = BLOCKS

# ── the workspace ────────────────────────────────────────────────────────────
TMP = Path(tempfile.mkdtemp(prefix="quick-type-a-"))
WS, HOME, FETCHED = TMP / "ws", TMP / "home", TMP / "fetched.txt"
shutil.copytree(ROOT / "lib", WS / "lib", ignore=shutil.ignore_patterns("__pycache__"))
for d in (WS / "strategies", WS / "manager", WS / "state" / "iterate", HOME):
    d.mkdir(parents=True)
(WS / "manager" / "portfolio_config.json").write_text(json.dumps({"amounts": {}, "exchanges": {}}))
STUB = '''

# ── tests/check_quick_type_a.py: made-up bars instead of the network ──
def _stub_bars(prefix, params, fetch_raw_fn, start, end, *a, **k):
    with open(%r, "a", encoding="utf-8") as f:
        f.write(f"{prefix} {params.get('symbol')}\\n")
    idx = pd.date_range("2022-01-01", "2025-06-30 23:00", freq="h")
    n = np.arange(len(idx))
    r = np.random.default_rng(7).normal(0, .006, len(idx)) + .0016 * np.sin(n / 90) - .0012 * np.sin(n / 9)
    c = pd.Series(30000 * np.exp(np.cumsum(r - r.mean() + .00002)), index=idx)
    o = c.shift(1).fillna(c.iloc[0])
    df = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.001, "Low": np.minimum(o, c) * .999, "Close": c, "Volume": 1.0})
    df = df[df.index >= pd.Timestamp(start)]
    return df[df.index < pd.Timestamp(end) + pd.Timedelta(days=1)] if end else df


def _no_network(*a, **k):
    raise AssertionError("check_quick_type_a: a request left the stub")


_extend_cache_monthly, _retry_get = _stub_bars, _no_network
_hl_coin = lambda symbol: "BTC"
''' % str(FETCHED)
with open(WS / "lib" / "data.py", "a", encoding="utf-8") as f:
    f.write(STUB)
ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(HOME), "TMPDIR": str(TMP), "LANG": "en_US.UTF-8",
       "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "MPLBACKEND": "Agg", "MPLCONFIGDIR": str(TMP / "mpl"),
       "BLAVE_AGENT_HOME": str(HOME), "BLAVE_AGENT_BASE": str(HOME), "BLAVE_AGENT_WORKSPACE": str(WS),
       "BLAVE_KLINE_SOURCE": "binance"}
if os.name == "nt":
    ENV.update({k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP") if k in os.environ})


def go(*args, turn=None):
    env = {**ENV, **({"BLAVE_TURN_ID": turn, "BLAVE_TURN_PID": str(os.getpid())} if turn else {})}
    r = subprocess.run([sys.executable, *args], cwd=WS, env=env, capture_output=True, text=True, encoding="utf-8", timeout=600)
    return r.returncode, r.stdout + r.stderr


def put(name, strategy, scan=SCAN):
    d = WS / "strategies" / name
    d.mkdir()
    (d / "strategy.py").write_text(sub(strategy, (f'"{NAME}"', f'"{name}"')) if name != NAME else strategy, encoding="utf-8")
    (d / "scan.py").write_text(scan, encoding="utf-8")
    return d


def open_turn(tid, tier):
    """The turn ledger the runtime writes: without it, or with an id of another shape, lib counts a basic turn."""
    now = time.time()
    (WS / "state" / "iterate" / f"{tid}.json").write_text(json.dumps({
        "v": 1, "turn": tid, "tier": tier, "started": now, "user_asked": False, "pid": str(os.getpid()), "strategies": [],
        "deadline": now + 1800 if tier == "full" else None, "max_rounds": 1 if tier == "basic" else 10}))


def items(d):
    return json.loads((d / "versions" / "index.json").read_text())


# ── 1. the page start to finish ──────────────────────────────────────────────
def walk(name, tid, tier, pin=False, worse=False):
    tag = f"{tier}{' pinned' if pin else ''}"
    d, py = put(name, STRATEGY), f"strategies/{name}/strategy.py"
    open_turn(tid, tier)
    run = lambda *a: go(*a, turn=tid)  # noqa: E731
    finish = ("-c", f"from lib.iterate import finish; finish('{name}')")
    if pin:
        rc, out = run("-m", "lib.iterate", "pin", name)
        check(rc == 0 and "Pinned" in out, f"{tag}: pin", out)
    rc, out = run(py)
    check(rc == 0 and f"round 0/{1 if tier == 'basic' else 10} ({tier})" in out, f"{tag}: strategy.py backtests, round 0", out)
    rc, out = run(*finish)
    check(rc != 0 and "No parameter scan" in out, f"{tag}: finish before the scan is refused (step 3 comes first)", out)
    rc, out = run(f"strategies/{name}/scan.py")
    m = re.search(r"plateau SMA_FAST=(\d+) SMA_SLOW=(\d+) .*interior=(\w+)", out)
    check(rc == 0 and m and (d / "scan.json").is_file() and (d / "heatmap.png").is_file(), f"{tag}: scan.py writes scan.json and the heatmap", out)
    if not m:
        return
    fast, slow = m.group(1), m.group(2)
    if (fast, slow) == ("45", "100"):   # the made-up bars must leave something to change
        fast = "50"
    src = (d / "strategy.py").read_text(encoding="utf-8")
    src = sub(src, ("SMA_FAST = 45", f"SMA_FAST = {fast}"), ("SMA_SLOW = 100", f"SMA_SLOW = {slow}"), ("45 根", f"{fast} 根"),
              ("100 根", f"{slow} 根"), ('VERSION_NOTE  = ""', 'VERSION_NOTE  = "改用穩健參數"'))
    (d / "strategy.py").write_text(src, encoding="utf-8")
    rc, out = run("-c", sub(GUIDE, ("<name>", name), ("快線從 45 根改成 55 根", f"快線改成 {fast} 根")))
    check(rc == 0, f"{tag}: the version guide block runs", out)
    (d / "stats.json").unlink()
    rc, out = run(py)
    n = len(items(d)["items"])
    v2 = d / "versions" / "v2.json"
    guide = v2.is_file() and len(json.loads(v2.read_text(encoding="utf-8")).get("guide") or []) == 1
    check(rc == 0 and n == 2 and "round 1/" in out and guide, f"{tag}: the new values are version 2, with its guide", (out, items(d)))
    if worse:
        rc, out = run(f"strategies/{name}/scan.py", "wf")
        check(rc != 0 and "still being iterated" in out and not (d / "wf.json").exists(), f"{tag}: the walk-forward before finish is refused", out)
        src = sub(src, ("] = 1.0", "] = 0.0  #"), ("df['SMA_S']] = 0.0\n", "df['SMA_S']] = 1.0\n"), ("改用穩健參數", "改成反著做"))
        (d / "strategy.py").write_text(src, encoding="utf-8")
        rc, out = run("-c", sub(GUIDE, ("<name>", name), ("快線從 45 根改成 55 根", "改成反著做"), ("趨勢看得更長，訊號變少。", "快線在慢線之下才進場。")))
        (d / "stats.json").unlink()
        rc, out = run(py)
        check(rc == 0 and "round 2/10" in out and ("not better" in out or "not eligible" in out), f"{tag}: a worse round 2 is counted and not kept", out)
    before = json.loads((d / "iterate.json").read_text())["open"]
    rc, out = run(*finish)
    cur = items(d)["current"]
    want = 1 if pin else before["best"] if tier == "full" else 2
    check(rc == 0 and cur == want and (not worse or cur != 3), f"{tag}: finish closes with version {want} current", (cur, out))
    rc, out = run(f"strategies/{name}/scan.py", "wf")
    check(rc == 0 and (d / "wf.json").is_file(), f"{tag}: after finish, scan.py wf writes wf.json", out)


walk(NAME, "00000000000000a1", "basic")
walk("sma_full_pinned", "00000000000000b2", "full", pin=True)
walk("sma_full", "00000000000000c3", "full", worse=True)

d = put("sma_same", STRATEGY)
tid = "00000000000000d4"
open_turn(tid, "basic")
got = [go(*a, turn=tid) for a in (("strategies/sma_same/strategy.py",), ("strategies/sma_same/scan.py",),
                                  ("-c", "from lib.iterate import finish; finish('sma_same')"))]
check(all(rc == 0 for rc, _ in got) and len(items(d)["items"]) == 1 and json.loads((d / "iterate.json").read_text())["open"] is None,
      "the plateau is what the file has: steps 4 and 5 skipped, no guide written, finish still closes", got[-1][1])


# ── 2. the same file as TEMPLATE_A.py ────────────────────────────────────────
TEMPLATE = (ROOT / "strategies" / "TEMPLATE_A.py").read_text(encoding="utf-8")
PARAMS = {"SMA_FAST", "SMA_SLOW", "WARMUP"}


def shape(src):
    tree = ast.parse(src)
    names = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    return (re.findall(r"(?m)^# (Type|Symbol|Market|Interval):", src), names - PARAMS, {n.name for n in tree.body if isinstance(n, ast.FunctionDef)})


def const(src, name):
    return next(ast.literal_eval(n.value) for n in ast.parse(src).body if isinstance(n, ast.Assign) and n.targets[0].id == name)


check(shape(STRATEGY) == shape(TEMPLATE), "header lines, constants and functions are TEMPLATE_A.py's", (shape(STRATEGY), shape(TEMPLATE)))
spot = re.search(r"spot (0\.\d+)", STRATEGY)
check(const(STRATEGY, "FEE") == default_fee("BTCUSDT", "swap") and spot and float(spot.group(1)) == default_fee("BTCUSDT", "spot"),
      "FEE and the spot fee in its comment are lib.costs' defaults")
check(const(STRATEGY, "END") is None and const(STRATEGY, "STRATEGY_NAME") == NAME, "END = None; STRATEGY_NAME is one literal")


# ── 3. quality check and transfer ────────────────────────────────────────────
found = quality_check.check(str(WS / "strategies" / NAME / "strategy.py"))
check(quality_check.verdict("edit", found) == "clean", "lib/quality_check: clean", found)


def packed(name, text):
    raw = text.encode("utf-8")
    return {"f": name, "sha256": hashlib.sha256(raw).hexdigest(), "b64": base64.b64encode(raw).decode()}


check(T.check_name(T.decode_files([packed("strategy.py", STRATEGY), packed("scan.py", SCAN)]), NAME) == NAME,
      "strategy_transfer.check_name takes strategy.py with scan.py beside it")


# ── 4. other venues' bars, other kinds of constants ──────────────────────────
def comment_call(fn):
    m = re.search(rf"(?m)^    #\s+\S+\s+({fn}\(.*?\))(?:\s|$)", STRATEGY)
    if not m:
        raise SystemExit(f"FAIL: the page's comment no longer spells out {fn}(…)")
    return m.group(1)


def on_venue(fn, *more, leftover=False):
    return sub(STRATEGY, ("from lib.data import fetch_kline\n", f"from lib.data import {'fetch_kline, ' if leftover else ''}{fn}\n"),
               ("fetch_kline(SYMBOL, INTERVAL, START, END, hdrs)", comment_call(fn)), ('"2022-01-01"', '"2024-01-01"'), *more)


def venue_of(name):
    rc, out = go("-c", f"from lib.venue_wiring import kline_venue; print('venue=' + kline_venue([{{'strategy': '{name}'}}]))")
    m = re.search(r"venue=(\w+)", out)
    return m.group(1) if m else out


SPOT = (('MARKET   = "swap"', 'MARKET   = "spot"'), ("FEE      = 0.001 ", "FEE      = 0.0015 "))
for name, src, venue, series in (("v_okx", on_venue("fetch_okx_kline"), "okx", "okx_kline BTC-USDT-SWAP"),
                                 ("v_okx_spot", on_venue("fetch_okx_kline", *SPOT), "okx", "okx_kline BTC-USDT"),
                                 ("v_bingx", on_venue("fetch_bingx_kline"), "bingx", "bingx_kline BTC-USDT"),
                                 ("v_hl", on_venue("fetch_hyperliquid_kline"), "hyperliquid", "hyperliquid_kline BTCUSDT")):
    put(name, src)
    FETCHED.write_text("")
    a, b = go(f"strategies/{name}/strategy.py"), go(f"strategies/{name}/scan.py")
    asked = set(FETCHED.read_text().split("\n")) - {""}
    check(a[0] == b[0] == 0 and asked == {series} and venue_of(name) == venue,
          f"{name}: the call in the comment backtests and scans on {venue}'s own bars", (asked, venue_of(name), a[1], b[1]))
put("v_leftover", on_venue("fetch_okx_kline", leftover=True))
check(venue_of("v_leftover") == "binance", "a fetch_kline left in the import: read as Binance bars, as the comment warns")


def bollinger(mult):
    return (sub(STRATEGY, ("SMA_FAST = 45", "BB_LEN = 20"), ("SMA_SLOW = 100", f"BB_MULT = {mult}"), ("max(SMA_FAST, SMA_SLOW)", "BB_LEN"),
                ("fast=SMA_FAST, slow=SMA_SLOW", "fast=BB_LEN, slow=BB_MULT"),
                ("df['Close'].rolling(slow).mean()", "df['Close'].rolling(fast).mean() - slow * df['Close'].rolling(fast).std()"),
                ("df['SMA_F'] > df['SMA_S']", "df['Close'] < df['SMA_S']"), ("df['SMA_F'] < df['SMA_S']", "df['Close'] > df['SMA_F']")),
            sub(SCAN, ("'SMA_FAST', 'SMA_SLOW'", "'BB_LEN', 'BB_MULT'"), ("(5, 95), (20, 200)", "(10, 50), (1.0, 3.0)"),
                ("ROW_INT, COL_INT = True, True", "ROW_INT, COL_INT = True, False"),
                ("ROW_FLOOR, COL_FLOOR = 2, 2", "ROW_FLOOR, COL_FLOOR = 2, 0.5"), ("lambda r, c: r < c ", "lambda r, c: True ")))


def zscore(z_in, z_out):
    return (sub(STRATEGY, ("SMA_FAST = 45", f"Z_IN = {z_in}"), ("SMA_SLOW = 100", f"Z_OUT = {z_out}"), ("max(SMA_FAST, SMA_SLOW)", "50"),
                ("fast=SMA_FAST, slow=SMA_SLOW", "fast=Z_IN, slow=Z_OUT"),
                ("df['SMA_F'] = df['Close'].rolling(fast).mean()",
                 "df['SMA_F'] = (df['Close'] - df['Close'].rolling(50).mean()) / df['Close'].rolling(50).std()"),
                ("df['Close'].rolling(slow).mean()", "0.0"), ("df['SMA_F'] > df['SMA_S']", "df['SMA_F'] < fast"),
                ("df['SMA_F'] < df['SMA_S']", "df['SMA_F'] > slow")),
            sub(SCAN, ("'SMA_FAST', 'SMA_SLOW'", "'Z_IN', 'Z_OUT'"), ("(5, 95), (20, 200)", "(-3, -1), (-2, 1)"),
                ("ROW_INT, COL_INT = True, True", "ROW_INT, COL_INT = False, False"),
                ("ROW_FLOOR, COL_FLOOR = 2, 2", "ROW_FLOOR, COL_FLOOR = None, None")))


def scan_covers(name, scan_src):
    """scan.py runs and its two axes reach both ends of their ranges."""
    rc, out = go(f"strategies/{name}/scan.py")
    path = WS / "strategies" / name / "scan.json"
    if rc or not path.is_file():
        return False, out
    doc = json.loads(path.read_text())
    spans = ast.literal_eval("[" + re.search(r"ROW_SPAN, COL_SPAN = (.*?)\s*#", scan_src).group(1) + "]")
    axes = (doc["row_vals"], doc["col_vals"])
    return all(a[0] <= lo and a[-1] >= hi for a, (lo, hi) in zip(axes, spans)), (axes, spans)


for name, (src, scan) in (("k_bb20", bollinger(2.0)), ("k_bb25", bollinger(2.5)), ("k_z", zscore(-1.5, -0.5)), ("k_zneg", zscore(-3, -2))):
    d = put(name, sub(src, ('"2022-01-01"', '"2023-06-01"')), scan)
    rc, out = go(f"strategies/{name}/strategy.py")
    ok, detail = scan_covers(name, scan)
    check(rc == 0 and ok, f"{name}: backtests, and the scan covers both ranges", (detail, out))
    rc, out = go(f"strategies/{name}/scan.py", "wf", "365", "60")
    wf = json.loads((d / "wf.json").read_text()) if (d / "wf.json").is_file() else {}
    check(rc == 0 and (wf.get("lookback_days"), wf.get("step_days")) == (365, 60), f"{name}: scan.py wf 365 60 runs with those windows", out)


# ── 5. who points here ───────────────────────────────────────────────────────
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
CODE = (ROOT / "references" / "strategy-code.md").read_text(encoding="utf-8")
here = [next((ln for ln in t.splitlines() if "references/quick-type-a.md" in ln), "") for t in (AGENTS, CODE)]
start = CODE.split("## Start here", 1)[1].split("\n## ", 1)[0]
check(all(here) and here[1] in start, "AGENTS.md and strategy-code.md › Start here point to the page", here)
SCOPE = ("a new", "price", "crypto", "two number constants", "no stop")
intro = PAGE.split("\n\n")[1].lower()
check(all(w in t.lower() for t in here + [intro] for w in SCOPE) and all("one direction" in t for t in here) and "long-only or short-only" in intro,
      "the three name the same scope: new, price only, crypto, one direction, two number constants, no stop")
check("run its `scan.py wf`" in (ROOT / "references" / "lib.md").read_text(encoding="utf-8"), "lib.md › Walk-forward workflow says such a strategy has no wf.py")
check(len(PAGE) <= 10500, f"the page is {len(PAGE)} characters, at most 10,500")


# ── 6. the checks do catch it ────────────────────────────────────────────────
put("x_scan_fetch", on_venue("fetch_okx_kline"), sub(SCAN, ("df   = s.fetch_data(hdrs)", "from lib.data import fetch_kline\ndf   = s._add_indicators(fetch_kline(s.SYMBOL, s.INTERVAL, s.START, s.END, hdrs))")))
check(venue_of("x_scan_fetch") == "binance", "broken on purpose: scan.py fetching with fetch_kline again → no longer the venue's own bars")
src, scan = bollinger(2.5)
scan = sub(scan, ("integer=COL_INT, floor=COL_FLOOR)", "integer=ROW_INT, floor=ROW_FLOOR)"))
put("x_shared_axis", sub(src, ('"2022-01-01"', '"2024-01-01"')), scan)
check(not scan_covers("x_shared_axis", scan)[0], "broken on purpose: both axes on one setting → the 2.5 band no longer scans")
check(shape(sub(STRATEGY, ("INTERVAL = \"1h\"\n", "PERIOD = \"1h\"\n"))) != shape(TEMPLATE), "broken on purpose: a constant renamed → not the template's")

shutil.rmtree(TMP, ignore_errors=True)
print("\nALL PASS" if not fails else f"\n{fails} FAIL")
sys.exit(1 if fails else 0)
