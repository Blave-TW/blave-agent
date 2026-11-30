"""Data a strategy may use (spec agent-no-synthetic-klines-deployable §4.1, §4.4, §6; acceptance 1, 4, 5).

Drives the real lib/runner.run() in backtest mode in a temp workspace, no network. Fetchers that stand in
for lib are compiled under lib/data.py's own file name into lib.data's namespace, so they are what the
runner takes for official lib code; a strategy's own replacement is compiled anywhere else.

  ⚠️ No lib data + bt_flagged no_source, the backtest still runs and writes stats.json:
    pure random bars; lib raises and the except builds bars; lib returns an empty frame; R3 (the strategy
    swaps lib.data.fetch_kline before run); R3b (a private lib.data function, a fetcher defined in another
    lib/ module); R3c (made-up bars through txf_settlement_mask / align_feed); R6 (importlib.reload(lib.data))
  not flagged: lib only; BatchIncomplete degraded to its .partial; a quote fetcher returning a number;
    aliases (`fetch_kline as get_k`, functools.partial, a helper module in the strategy's folder, `import lib.data as D2`)
  the failed call's _Raised record stays: the look-ahead replay raises the same exception
  ⚠️ Data check + bt_flagged nomatch (acceptance 4): R5 (lib called, random bars traded), CSV prices mixed in,
    Heikin-Ashi as the trading price, one Type C symbol replaced; not flagged: lib bars, resample(last) and ffill
    of lib bars, a fetch_twstock_wide Type C (dict key), a fetch_kline_batch Type C (symbol keys), a per-symbol
    fetch_kline loop; the comparison's time and peak memory on a 1M-bar Type A and a 300-symbol Type C
  live mode (acceptance 5): the same random strategy prints nothing and flags nothing
  lib.iterate.flag_backtest: into this turn's ledger only (no turn, an unread ledger: nothing), capped, known values

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_no_lib_data.py
"""
import contextlib
import functools
import importlib
import io
import json
import os
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.pop("BLAVE_TURN_ID", None)

import numpy as np
import pandas as pd

import lib.data as D
import lib.iterate as IT
import lib.runner as runner
import lib.strategy as S

runner.dotenv_values = lambda *a, **k: {}

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


WS = Path(tempfile.mkdtemp(prefix="no-lib-data-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(WS)
runner._REPO_ROOT = WS
S._REPO_ROOT = WS
os.environ["BLAVE_MODE"] = "backtest"

rng = np.random.default_rng(5)
N = 600
IDX = pd.date_range("2025-01-01", periods=N, freq="1h")
close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, N)))
BARS = pd.DataFrame({"Open": close * (1 + rng.normal(0, 0.001, N)), "High": close * 1.01,
                     "Low": close * 0.99, "Close": close, "Volume": 1.0}, index=IDX)
SYMS = ["AAAUSDT", "BBBUSDT", "CCCUSDT"]
WIDE = {s: BARS.assign(Close=BARS["Close"] * (1 + i), Open=BARS["Open"] * (1 + i)) for i, s in enumerate(SYMS)}
STATE = {"bars": BARS, "raise": None}


def official(src):
    """Define a function into lib.data as if lib/data.py defined it (module lib.data, that file name)."""
    exec(compile(src, D.__file__, "exec"), vars(D))


FAKES = '''
def fetch_kline(symbol, interval, start, end, headers, max_retries=6):
    e = _NLD_STATE["raise"]
    if e is not None:
        raise e
    return (_NLD_WIDE.get(symbol) if symbol in _NLD_WIDE else _NLD_STATE["bars"]).copy()

def fetch_kline_batch(symbols, interval, start, end, headers):
    return {s: fetch_kline(s, interval, start, end, headers) for s in symbols}   # composite, like _binance_batch

def fetch_twstock_wide(stock_ids, start, end, headers, fields=('Open', 'Close'), adjust=True):
    return {f: pd.DataFrame({s: _NLD_WIDE[s][f] for s in stock_ids}) for f in fields}

def fetch_twstock_quote(stock_id, headers):
    return 612.0

def _nld_private(headers):
    return _NLD_STATE["bars"].copy()
'''


def install():
    vars(D).update(_NLD_STATE=STATE, _NLD_WIDE=WIDE)
    official(FAKES)


install()
check(runner._official_fetcher(D.fetch_kline) and not runner._official_fetcher(lambda: None),
      "test fakes count as official lib/data.py code; a lambda here does not")
check(runner._counted_fetchers() is not None and "fetch_kline" in runner._counted_fetchers()
      and "align_feed" not in runner._counted_fetchers() and "price_at" not in runner._counted_fetchers()
      and all(n.startswith("fetch_") for n in runner._counted_fetchers()),
      "counted = quality_check's public lists, fetch_* only (align_feed / price_at are not)")
FLAGS = []
REAL_FLAG = runner._flag_backtest
runner._flag_backtest = FLAGS.append


def backtest(name, fetch, compute=None, cfg=None, **extra):
    config = cfg if cfg is not None else {}
    config.update({"STRATEGY_NAME": name, "SYMBOL": "SYN", "INTERVAL": "1h", "START": "2025-01-01",
                   "FEE": 0.0005, "MCPT": False, **extra})
    compute = compute or (lambda df: (df["Close"] > df["Close"].rolling(20).mean()).astype(float))
    del FLAGS[:]
    out, refused = io.StringIO(), None
    with contextlib.redirect_stdout(out):
        try:
            runner.run(config, fetch, compute, send_telegram_fn=None)
        except SystemExit as e:
            refused = str(e)
    return refused, out.getvalue(), (WS / "strategies" / name / "stats.json").exists(), list(FLAGS)


def lib_bars(hdrs):
    return D.fetch_kline("SYN", "1h", "2025-01-01", None, hdrs)


def expect(name, fetch, flagged, compute=None, cfg=None):
    refused, out, stats, flags = backtest(name, fetch, compute, cfg)
    warned = "⚠️ No lib data" in out
    check(refused is None and stats and warned is flagged and (flags == ["no_source"]) is flagged
          and (flagged or "no_source" not in flags),
          f"{name}: {'warns + no_source' if flagged else 'no warning, no flag'}, runs and writes stats.json"
          + ("" if refused is None else f" — refused {refused[:80]!r}") + f" (flags {flags})")


def random_bars(hdrs):
    r = np.random.default_rng(1)
    c = 100 * np.exp(np.cumsum(r.normal(0, 0.01, N)))
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1.0}, index=IDX)


# ── §4.1 what counts ──────────────────────────────────────────────────────────────
expect("lib_only", lib_bars, False)
expect("pure_random", random_bars, True)


def except_fallback(hdrs):
    STATE["raise"] = RuntimeError("upstream down")
    try:
        return lib_bars(hdrs)
    except RuntimeError:
        return random_bars(hdrs)
    finally:
        STATE["raise"] = None


expect("raise_then_fake", except_fallback, True)


def partial_only(hdrs):
    STATE["raise"] = D.BatchIncomplete("1 of 2 ids failed", {"SYN": BARS.copy()}, ["XXX"])
    try:
        return lib_bars(hdrs)
    except D.BatchIncomplete as e:
        return e.partial["SYN"]
    finally:
        STATE["raise"] = None


expect("batch_partial", partial_only, False)   # an origin measurement only: the strategy should not catch it (references/lib.md)


def empty_then_fake(hdrs):
    STATE["bars"] = BARS.iloc[:0]
    try:
        got = lib_bars(hdrs)
    finally:
        STATE["bars"] = BARS
    return got if len(got) else random_bars(hdrs)


expect("lib_empty", empty_then_fake, True)


def quote_and_fake(hdrs):
    q = D.fetch_twstock_quote("2330", hdrs)
    return random_bars(hdrs) * (q / q)


expect("quote_scalar", quote_and_fake, False)

# R3: the strategy swaps lib.data.fetch_kline for its own before run()
real_fk = D.fetch_kline
D.fetch_kline = lambda symbol, interval, start, end, headers, max_retries=6: random_bars(headers)
try:
    expect("r3_swapped", lib_bars, True)
finally:
    D.fetch_kline = real_fk
expect("r3b_private", lambda h: D._nld_private(h), True)
mod = type(sys)("lib.nld_mydata")
exec(compile("def fetch_kline(*a, **k):\n    return BARS.copy()\n", str(WS / "lib" / "nld_mydata.py"), "exec"),
     vars(mod).update(BARS=BARS) or vars(mod))
expect("r3b_own_lib_module", lambda h: mod.fetch_kline("SYN", "1h", "2025-01-01", None, h), True)


def r3c(hdrs):
    bars = random_bars(hdrs)
    bars["settle"] = D.txf_settlement_mask(bars.index)
    feed = pd.DataFrame({"alpha": np.arange(30.0)}, index=pd.date_range("2025-01-01", periods=30, freq="1D"))
    return bars.join(D.align_feed(bars, feed, "funding_rate", "1h", bar_tz="UTC"))


expect("r3c_transforms", r3c, True)

# aliases: other names for the official fetcher still count (pass-through wrapper, nothing recorded)
cfg = {"get_k": D.fetch_kline}
expect("alias_as", lambda h: cfg["get_k"]("SYN", "1h", "2025-01-01", None, h), False, cfg=cfg)
cfg = {"k1h": functools.partial(D.fetch_kline, "SYN", "1h")}
expect("alias_partial", lambda h: cfg["k1h"]("2025-01-01", None, h), False, cfg=cfg)
check(isinstance(cfg["k1h"], functools.partial) and cfg["k1h"].func is D.fetch_kline,
      "alias_partial: the strategy's partial is put back after the fetch")
helper_dir = WS / "strategies" / "alias_helper"
helper_dir.mkdir(parents=True, exist_ok=True)
(helper_dir / "nld_helpers.py").write_text(
    "from lib.data import fetch_kline\n\ndef bars(h):\n    return fetch_kline('SYN', '1h', '2025-01-01', None, h)\n")
sys.path.insert(0, str(helper_dir))
helpers = importlib.import_module("nld_helpers")
expect("alias_helper", lambda h: helpers.bars(h), False)
check(helpers.fetch_kline is D.fetch_kline, "alias_helper: the helper module's global is put back")
import lib.data as D2  # noqa: E402
expect("alias_module", lambda h: D2.fetch_kline("SYN", "1h", "2025-01-01", None, h), False)

# audit M1: the counting wrapper must not change what is recorded. An alias / partial / helper pointing at a
# composite fetcher (fetch_kline_batch calls fetch_kline in the same thread) records the inner call at depth 0,
# exactly as with no counting wrapper at all, and the look-ahead check still replays fetch_data
helper2 = WS / "strategies" / "alias_batch_helper"
helper2.mkdir(parents=True, exist_ok=True)
(helper2 / "nld_batch_helpers.py").write_text(
    "from lib.data import fetch_kline_batch\n\ndef bars(h):\n    return fetch_kline_batch(['AAAUSDT'], '1h', '2025-01-01', None, h)\n")
sys.path.insert(0, str(helper2))
batch_helpers = importlib.import_module("nld_batch_helpers")
FORMS = {
    "as": ({"kb": D.fetch_kline_batch}, lambda c: c["kb"](["AAAUSDT"], "1h", "2025-01-01", None, {})),
    "partial": ({"kb": functools.partial(D.fetch_kline_batch, ["AAAUSDT"])}, lambda c: c["kb"]("1h", "2025-01-01", None, {})),
    "helper": ({"STRATEGY_NAME": "alias_batch_helper"}, lambda c: batch_helpers.bars({})),
}
for form, (base, call) in FORMS.items():
    keys = {}
    for counted in (True, False):
        c = dict(base, STRATEGY_NAME=base.get("STRATEGY_NAME", "alias_batch"))
        r = runner._FetchRecorder(c)
        if not counted:
            r._swap_aliases = lambda originals, counter: []
        with r.recording():
            call(c)
        keys[counted] = sorted(r.records)
        if counted:
            got = r.got_lib
    check(keys[True] == keys[False] and keys[True] and got,
          f"alias ({form}) to a composite fetcher: records the same as without the counting wrapper, and counts ({keys[True]})")
cfg = {"kb": D.fetch_kline_batch}
_, out, _, flags = backtest("alias_batch_scope", lambda h: cfg["kb"](["AAAUSDT"], "1h", "2025-01-01", None, h)["AAAUSDT"], cfg=cfg)
check("fetch_data + compute_signals" in out and not flags,
      "alias to a composite fetcher: the look-ahead check still replays fetch_data + compute_signals, nothing flagged")

# the failed call is still recorded: the look-ahead replay raises the same exception
rec = runner._FetchRecorder({"STRATEGY_NAME": "x"})
STATE["raise"] = KeyError("gone")
with rec.recording():
    try:
        D.fetch_kline("SYN", "1h", "2025-01-01", None, {})
    except KeyError:
        pass
STATE["raise"] = None
replayed = None
with rec.replaying(None):
    try:
        D.fetch_kline("SYN", "1h", "2025-01-01", None, {})
    except KeyError as e:
        replayed = e
check(isinstance(replayed, KeyError) and not rec.got_lib and any(isinstance(v, runner._Raised) for v in rec.records.values()),
      "a raised lib call: _Raised stays in the record, the replay raises it again, it does not count")

# ── §4.4 trading prices vs the lib closes this run fetched ───────────────────────


def expect_nomatch(name, fetch, flagged, compute=None):
    refused, out, stats, flags = backtest(name, fetch, compute)
    hit = "⚠️ Data check: some trading prices" in out
    check(refused is None and stats and hit is flagged and ("nomatch" in flags) is flagged and "no_source" not in flags,
          f"{name}: {'nomatch flagged' if flagged else 'no nomatch'}, runs and writes stats.json (flags {flags})"
          + ("" if refused is None else f" — refused {refused[:120]!r}") + ("" if stats else " — no stats.json"))


def r5(hdrs):
    lib_bars(hdrs)
    return random_bars(hdrs)


expect_nomatch("r5_lib_then_random", r5, True)


def csv_mixed(hdrs):
    df = lib_bars(hdrs)
    csv = pd.Series(np.linspace(50, 60, N), index=IDX)   # the user's file, by date
    late = df.index >= IDX[-150]
    df.loc[late, "Close"] = csv[df.index[late]].values
    return df


expect_nomatch("csv_mixed", csv_mixed, True)


def heikin(hdrs):
    df = lib_bars(hdrs)
    df["Close"] = (df["Open"] + df["High"] + df["Low"] + df["Close"]) / 4
    return df


expect_nomatch("heikin_ashi", heikin, True)
expect_nomatch("lib_plain", lib_bars, False)


def resampled(hdrs):
    df = lib_bars(hdrs)
    out = df.resample("4h", label="right", closed="left").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    return out.reindex(pd.date_range(out.index[0], out.index[-1], freq="4h")).ffill()


expect_nomatch("resample_last_ffill", resampled, False)


def type_c(prices):
    w = np.full((len(prices), len(prices.columns)), 1.0 / len(prices.columns))
    return w, pd.concat({"close": prices, "open": prices}, axis=1)


def wide_c(hdrs):
    return D.fetch_twstock_wide(SYMS, "2025-01-01", None, hdrs)


expect_nomatch("typec_twstock_wide", wide_c, False, compute=lambda d: type_c(d["Close"]))
expect_nomatch("typec_kline_batch", lambda h: D.fetch_kline_batch(SYMS, "1h", "2025-01-01", None, h), False,
               compute=lambda d: type_c(pd.DataFrame({s: d[s]["Close"] for s in SYMS})))


def loop_c(hdrs):
    out = {}
    for i, s in enumerate(SYMS):
        STATE["bars"] = WIDE[s]
        out[s] = D.fetch_kline(s, "1h", "2025-01-01", None, hdrs)
    STATE["bars"] = BARS
    return out


expect_nomatch("typec_kline_loop", loop_c, False, compute=lambda d: type_c(pd.DataFrame({s: d[s]["Close"] for s in SYMS})))


def c_swapped(d):
    p = pd.DataFrame({s: d[s]["Close"] for s in SYMS})
    p["BBBUSDT"] = np.linspace(10, 20, len(p))
    return type_c(p)


expect_nomatch("typec_one_symbol_replaced", lambda h: D.fetch_kline_batch(SYMS, "1h", "2025-01-01", None, h), True,
               compute=c_swapped)

# cost: the comparison itself on the largest shapes (1M bars Type A; 300 symbols × 5,000 bars Type C)
for label, shape in (("Type A, 1,000,000 bars", "A"), ("Type C, 300 symbols × 5,000 bars", "C")):
    r = runner._FetchRecorder({"STRATEGY_NAME": "big"})
    if shape == "A":
        n = 1_000_000
        c = 100 * np.exp(np.cumsum(np.random.default_rng(2).normal(0, 1e-4, n)))
        big = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c}, index=pd.date_range("2020-01-01", periods=n, freq="1min"))
        r.records["k"] = big.copy()
        r.lib_calls.append(("k", "SYN", None))
        data, result = big, pd.Series(1.0, index=big.index)
    else:
        n, syms = 5000, [f"S{i:03d}USDT" for i in range(300)]
        idx = pd.date_range("2020-01-01", periods=n, freq="1h")
        frames = {s: pd.DataFrame({"Close": 100 + np.random.default_rng(i).normal(0, 1, n).cumsum()}, index=idx)
                  for i, s in enumerate(syms)}
        r.records["k"] = {s: f.copy() for s, f in frames.items()}
        r.lib_calls.append(("k", None, None))
        data, result = None, type_c(pd.DataFrame({s: f["Close"] for s, f in frames.items()}))
    tracemalloc.start()
    t0 = time.monotonic()
    off = runner._prices_off_lib(r, data, result)
    took = time.monotonic() - t0
    peak = tracemalloc.get_traced_memory()[1] / 1e6
    tracemalloc.stop()
    print(f"        cost {label}: {took:.2f}s, peak {peak:.0f} MB")
    check(off is False and took < 2.0 and peak < 200, f"nomatch cost on {label}: under 2 s and 200 MB, no false flag")

# ── live mode: nothing printed, nothing flagged (acceptance 5) ───────────────────
os.environ["BLAVE_MODE"] = "live"
try:
    refused, out, _, flags = backtest("live_random", random_bars)
finally:
    os.environ["BLAVE_MODE"] = "backtest"
check(refused is None and "No lib data" not in out and "Data check" not in out and flags == [],
      f"live tick of a random-bar strategy: no SystemExit, no warning, no flag ({refused!r}, {flags})")

# ── lib.iterate.flag_backtest → the turn ledger ──────────────────────────────────
TID = "ab" * 8
led_path = WS / "state" / "iterate" / f"{TID}.json"
led_path.parent.mkdir(parents=True, exist_ok=True)
led_path.write_text(json.dumps({"v": 1, "turn": TID, "tier": "full", "max_rounds": 10, "deadline": None, "strategies": []}))
IT.flag_backtest("no_source")
check("flags" not in json.loads(led_path.read_text()), "flag_backtest outside a turn (no BLAVE_TURN_ID): nothing written")
os.environ["BLAVE_TURN_ID"] = TID
try:
    for w in ["no_source", "nomatch", "evil"] + ["nomatch"] * 30:
        IT.flag_backtest(w)
    flags = json.loads(led_path.read_text()).get("flags")
    os.environ["BLAVE_TURN_ID"] = "cd" * 8   # a turn id with no ledger: unread, fail closed
    IT.flag_backtest("no_source")
finally:
    os.environ.pop("BLAVE_TURN_ID", None)
check(flags == ["no_source", "nomatch"] + ["nomatch"] * (IT.BT_FLAGS_MAX - 2) and not (led_path.parent / ("cd" * 8 + ".json")).exists(),
      f"flag_backtest: known values only, at most {IT.BT_FLAGS_MAX}, an unread turn writes nothing")
TID2 = "ef" * 8
led2 = WS / "state" / "iterate" / f"{TID2}.json"
led2.write_text(json.dumps({"v": 1, "turn": TID2, "tier": "full", "max_rounds": 10, "deadline": None, "strategies": []}))
runner._flag_backtest = REAL_FLAG
os.environ["BLAVE_TURN_ID"] = TID2
try:
    backtest("turn_random", random_bars)
finally:
    os.environ.pop("BLAVE_TURN_ID", None)
    runner._flag_backtest = FLAGS.append
check(json.loads(led2.read_text()).get("flags") == ["no_source"],
      "runner → lib.iterate: a backtest inside a turn records no_source in that turn's ledger")

# the ledger's read-modify-write is locked: backtests of one turn in parallel processes lose no entry (audit)
import subprocess  # noqa: E402
TID3 = "77" * 8
led3 = WS / "state" / "iterate" / f"{TID3}.json"
led3.write_text(json.dumps({"v": 1, "turn": TID3, "tier": "full", "max_rounds": 10, "deadline": None, "strategies": []}))
writer = ("import sys, lib.strategy as S, lib.iterate as IT\nS._REPO_ROOT = __import__('pathlib').Path(sys.argv[1])\n"
          "t = IT.turn()\nfor i in range(15):\n    IT._ledger_add(t, sys.argv[2] + str(i))\n    IT.flag_backtest('nomatch') if i < 2 else None\n")
procs = [subprocess.Popen([sys.executable, "-c", writer, str(WS), f"s{k}_"], cwd=ROOT,
                          env={**os.environ, "BLAVE_TURN_ID": TID3, "PYTHONPATH": ROOT}) for k in range(6)]
rcs = [p.wait(timeout=120) for p in procs]
led_now = json.loads(led3.read_text())
check(rcs == [0] * 6 and len(led_now["strategies"]) == 90 and len(led_now["flags"]) == 12,
      f"six processes writing one turn's ledger at once: every strategy and flag kept ({len(led_now['strategies'])}, {len(led_now.get('flags', []))})")

# R6 last: the reload replaces lib.data's classes for the rest of the process
importlib.reload(D)
install()


def r6(hdrs):
    importlib.reload(D)
    install()
    return D.fetch_kline("SYN", "1h", "2025-01-01", None, hdrs)


expect("r6_reload", r6, True)

print("all checks passed" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
