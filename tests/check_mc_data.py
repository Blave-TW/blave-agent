"""lib/mc_data.py: 1-minute bars out of a MultiCharts database, read from its files while it may be being written.

The databases in tests/fixtures/mc_data are made up (gen.py). Pinned: columns looked up, never assumed; only committed
rows; two products of one name are asked about; a block whose place moved while reading is read again, never kept (its
place may hold another product by then); anything damaged is refused and named, in bounded time and memory; nothing is
filled in. Then the way into a backtest: fetch_mc_bars, the line the agent relays, the hash in stats.json.

Without pyppmd the blocks are opened by a stand-in that only knows the fixtures; the lines marked [codec] need the
real one and are reported as NOT RUN.

Run: python tests/check_mc_data.py
"""
import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import types
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "mc_data"
sys.path[:0] = [str(ROOT), str(FIX)]
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_TURN_ID", "BLAVE_STRATEGY_RUN", "BLAVE_SCHEDULED_RUN"):
    os.environ.pop(k, None)
os.environ["BLAVE_AGENT_LOCAL"] = "1"

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import blocks as B  # noqa: E402
from lib import mc_data as M  # noqa: E402

fails = 0
D1, D2 = date(2026, 1, 5), date(2026, 2, 4)
REAL = importlib.util.find_spec("pyppmd") is not None


def check(ok, what, got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ") + what + ("" if ok else f"  → {str(got)[:400]}"))
    fails += not ok


def raises(kind, fn, *a, **k):
    try:
        fn(*a, **k)
    except kind as e:
        return str(e) or type(e).__name__
    return None


tmp = tempfile.TemporaryDirectory()
T = Path(tmp.name)
M.STORE = T / "mcdata"


def db(name):
    d = T / name
    d.mkdir(exist_ok=True)
    for f in ("FBPORTFOLIO", "TSSTORAGE"):
        with gzip.open(FIX / f"{name}.{f}.gz") as g, open(d / f"{f}.GDB", "wb") as o:
            shutil.copyfileobj(g, o)
    return str(d)


PLAIN, CHANGED = db("plain"), db("changed")
if not REAL:   # knows a packed block by its first 40 bytes + length: enough to test everything around the codec
    KNOWN = {B.head(s, n): (s, n, p) for s, n, p in ((D1, 30, 100), (D2, 9000, 200), (D1, 9000, 1000), (D2, 1000, 2000), (D1, 400, 1100),
                                                    (D2, 700, 1200), (D1, 300, 1600), (D2, 300, 1700))}
    seen = {}

    class Dec:
        def __init__(self, order, mem):
            assert (order, mem) == (6, 4 << 20)

        def decode(self, data, size):
            for n, body in seen.items():
                if n == hashlib.sha256(data).digest():
                    return body
            raise ValueError("stand-in: unknown block")

    class Enc(Dec):
        def encode(self, body):
            return next(k for k, v in PACKED.items() if v == body)

        def flush(self, endmark):
            return b""

    PACKED = {}
    sys.modules["pyppmd"] = types.SimpleNamespace(Ppmd7Decoder=Dec, Ppmd7Encoder=Enc)

print("directory")
g = M.Gdb(PLAIN + "/TSSTORAGE.GDB")
ids, fmts = g.layout("BLOB_DATA")
check(ids == {"SYMBOL_ID": 0, "DATA_KEY": 1, "START": 2, "DATA": 3} and g.ps == 8192, "plain: columns and page size", ids)
g.close()
g = M.Gdb(CHANGED + "/TSSTORAGE.GDB")
ids, fmts = g.layout("BLOB_DATA")
check(ids == {"DATA": 0, "START": 1, "SYMBOL_ID": 3, "DATA_KEY": 4} and len(fmts) == 3 and g.ps == 4096, "a dropped column leaves a gap and is not an error", ids)
check(len(g._tips) == 2, "more transactions than one status page holds", len(g._tips))
rows = {(M._int(s), M._int(k), str(date(1858, 11, 17) + timedelta(M._int(d)))): q for s, k, d, q, _ in g.rows("BLOB_DATA", ("SYMBOL_ID", "DATA_KEY", "START", "DATA"))}
check(g.unsure and {k[0] for k in rows} == {1, 2, 10, 11, 12, 16, 17}, "deleted, rolled back and never committed rows are not there", sorted(rows))
check(g.blob("BLOB_DATA", rows[1, 999, str(D1)]) == b"0123456789abcdef" * 330000, "a blob over two levels of pages, byte for byte")
check(rows[2, 1, str(D1)] is None, "a null column is None")
real_committed = M.Gdb.committed
M.Gdb.committed, g.unsure = lambda self, tx: True, set()
check(15 in {M._int(r[0]) for r in g.rows("BLOB_DATA", ("SYMBOL_ID",))}, "…and the file does hold uncommitted work: the check above is not empty")
M.Gdb.committed = real_committed
check([(p["id"], p["symbol"], p["blocks"]) for p in M.products(CHANGED)] == [(10, "TWO", 2), (11, "SAME", 1), (12, "SAME", 1), (16, "中文商品", 1), (17, "BROKEN", 2)],
      "products with 1-minute bars only, names in UTF-8", M.products(CHANGED))


def packed(folder, sid, start):
    c, _, bl = M.catalog(folder)
    try:
        return c.blob("BLOB_DATA", bl[sid][start][0])
    finally:
        c.close()


if not REAL:
    for folder, sid, start, n, price in ((PLAIN, 7, D1, 30, 100), (PLAIN, 7, D2, 9000, 200), (CHANGED, 10, D1, 9000, 1000), (CHANGED, 10, D2, 1000, 2000),
                                         (CHANGED, 11, D1, 400, 1100), (CHANGED, 12, D2, 700, 1200), (CHANGED, 16, D1, 300, 1600), (CHANGED, 17, D2, 300, 1700)):
        raw = packed(folder, sid, start)[40:]
        PACKED[raw] = B.content(start, n, price)
        seen[hashlib.sha256(raw).digest()] = PACKED[raw]


def expect(start, n, price):
    c = np.array([price + i * 7 % 5 for i in range(n)], dtype=float)
    return pd.DataFrame({"Open": c, "High": c + 2, "Low": c - 2, "Close": c + 1, "Volume": np.array([1 + i % 9 for i in range(n)], dtype="int64")},
                        index=pd.date_range(f"{start} 00:01", periods=n, freq="min", unit="ns", name="time"))


def same(df, *parts):
    want = pd.concat([expect(*p) for p in parts])
    return (df.index == want.index).all() if len(df) != len(want) else df.index.equals(want.index) and all(np.array_equal(df[c], want[c]) for c in M.COLUMNS)


print("bars")
df, refused = M.read(PLAIN, 7)
check(same(df, (D1, 30, 100), (D2, 9000, 200)) and not refused, "a block inside its row's page and one over many pages, every value", refused)
df, refused = M.read(CHANGED, 10)
check(same(df, (D1, 9000, 1000), (D2, 1000, 2000)) and not refused, "the replaced block is the committed one, not the first, the rolled back or the open one", (df.head(2), refused))
df, refused = M.read(CHANGED, 17)
check(same(df, (D2, 300, 1700)) and [r[0] for r in refused] == [str(D1)], "a damaged block is named, the rest is read, nothing is filled in", refused)
raw = bytearray(Path(PLAIN, "TSSTORAGE.GDB").read_bytes())
raw[62:64] = struct.pack("<H", 1)
(T / "older").mkdir()
(T / "older" / "tsstorage.gdb").write_bytes(raw)
shutil.copy(PLAIN + "/FBPORTFOLIO.GDB", T / "older" / "FbPortfolio.gdb")
check(len(M.read(str(T / "older"), 7)[0]) == 9030, "file version 11.1 as well as 11.2, any case in the file names")

print("read while it is written")
real_catalog = M.catalog


def script(*steps):
    """catalog() gives the next step's change to the directory each time it is called; the last one stays."""
    calls = {"n": 0}

    def fake(folder):
        c, names, bl = real_catalog(folder)
        bl = {k: dict(v) for k, v in bl.items()}
        steps[min(calls["n"], len(steps) - 1)](bl)
        calls["n"] += 1
        return c, names, bl
    return fake, calls


keep = lambda bl: None


def reused(bl):            # product 11's place in the directory points at 16's block: same start day, other bars
    bl[11][D1] = (bl[16][D1][0], bl[11][D1][1])


M.catalog, calls = script(reused, keep)
df, refused = M.read(CHANGED, 11)
check(same(df, (D1, 400, 1100)) and not refused and calls["n"] >= 3, "the place moved during the pass: thrown away and read again, not another product's bars", (df.head(2), refused))


def newer(bl):             # same place, another transaction: rewritten in place
    bl[11][D1] = (bl[11][D1][0], bl[11][D1][1] + 1)


M.catalog, calls = script(keep, newer, newer)
df, refused = M.read(CHANGED, 11)
check(len(df) == 400 and not refused and calls["n"] >= 3, "same place, another transaction: read again", calls)
M.catalog, calls = script(lambda bl: bl[10].pop(D2), keep)
check(same(M.read(CHANGED, 10)[0], (D1, 9000, 1000), (D2, 1000, 2000)), "a block missing from the first look only is not missed")
flip = {"n": 0}


def always(bl):
    flip["n"] += 1
    bl[11][D1] = (bl[11][D1][0], flip["n"])


M.catalog, calls = script(always)
df, refused = M.read(CHANGED, 11, passes=6)
check(df.empty and refused == [[str(D1), "kept changing"]] and calls["n"] <= 8, "a block that never stops changing: said, not returned", refused)
M.catalog = real_catalog

g = M.Gdb(CHANGED + "/TSSTORAGE.GDB")
real_page, scan = M.Gdb.page, {"late": False}


def late_commit(self, n, typ):
    b = real_page(self, n, typ)
    return b[:20] + b"\xff" * (len(b) - 20) if typ == M.T_TIP and scan["late"] else b


M.Gdb.page = late_commit
it = g.rows("BLOB_DATA", ("SYMBOL_ID",))
first = next(it)
scan["late"] = True
check(raises(M.Torn, lambda: list(it)) == "committed during the scan", "a transaction that commits during the scan: the whole look is taken again")
M.Gdb.page = real_page
g.close()

print("damaged files")
good = Path(CHANGED, "TSSTORAGE.GDB").read_bytes()
bad_dir = T / "bad"
bad_dir.mkdir()
shutil.copy(CHANGED + "/FBPORTFOLIO.GDB", bad_dir)


def broken(change):
    b = bytearray(good)
    new = change(b)
    b = b if new is None else new
    (bad_dir / "TSSTORAGE.GDB").write_bytes(b)
    t = time.time()
    try:
        c, _, bl = M.catalog(str(bad_dir))
        c.close()
        out = []
        for sid in bl:
            df_, ref = M.read(str(bad_dir), sid, passes=6)
            out.append((sid, len(df_), ref))
    except M.McDataError as e:
        out = str(e)
    return out, time.time() - t


root_at = struct.unpack_from("<i", good, 20)[0] * 4096
for what, change in (("not a database", lambda b: b"hello" * 99), ("empty", lambda b: b""), ("another file version", lambda b: b.__setitem__(slice(18, 20), struct.pack("<H", 11))),
                     ("locked for a backup", lambda b: b.__setitem__(slice(42, 44), struct.pack("<H", struct.unpack_from("<H", b, 42)[0] | 0x400))),
                     ("page chain in a circle", lambda b: b.__setitem__(slice(root_at + 20, root_at + 24), b[20:24])), ("cut in half", lambda b: b[:len(b) // 2])):
    out, s = broken(change)
    check(isinstance(out, str) and s < 20, f"refused: {what}", (out, s))
check(raises(M.McDataError, M.catalog, str(T / "nowhere")) and raises(M.McDataError, M.catalog, str(M.STORE.parent)), "no folder, no database: said")
rng, wrong = np.random.default_rng(3), []
truth = {sid: M.read(CHANGED, sid)[0] for sid in (10, 11, 12, 16)}
g = M.Gdb(CHANGED + "/TSSTORAGE.GDB")
spots = [p * 4096 for p in list(g._data_pages(g.rel["BLOB_DATA"])) + g._tips]
g.close()
limit = time.time() + 40
tried = 0
while tried < 60 and time.time() < limit:
    b = bytearray(good)
    for at in rng.choice(spots, 1):
        for _ in range(3):
            b[int(at) + int(rng.integers(0, 4096))] ^= int(rng.integers(1, 256))
    (bad_dir / "TSSTORAGE.GDB").write_bytes(b)
    tried += 1
    try:
        c, _, bl = M.catalog(str(bad_dir))
    except M.McDataError:
        continue
    for sid, at in bl.items():
        for start, (quad, _) in at.items():
            try:
                k = M.decode(c.blob("BLOB_DATA", quad), start)
            except Exception:
                continue
            if sid in truth and len(k) and not any(len(k) == len(p) and np.array_equal(k["Close"], p["Close"]) for t in truth.values() for _, p in t.groupby(t.index >= pd.Timestamp(D2))):
                wrong.append((sid, start))
    c.close()
check(not wrong and tried >= 20, f"{tried} files with changed bytes: every block that is still read holds real bars", wrong[:3])

print("one block")
start_ = B.head(D1, 300)
for what, blob in (("a changed header", start_[:9] + b"\1" + start_[10:]), ("more rows than 30 days", B.head(D1, 43202)), ("no rows", B.head(D1, 0)), ("cut off", start_[:20])):
    check(raises(ValueError, M.decode, blob + b"xx" if what != "cut off" else blob, D1), f"refused: {what}")
if REAL:
    for what, blob in (("one byte missing at the end", B.block(D1, 300, 5)[:-1]), ("one more byte at the end", B.block(D1, 300, 5) + b"\0"), ("another month", B.block(date(2026, 4, 5), 300, 5)),
                       ("times that do not go forward", B.block(D1, 300, 5, step=0)), ("a huge step", B.block(D1, 300, 5, step=2 ** 62)), ("an infinite price", B.block(D1, 300, float("inf")))):
        check(raises(ValueError, M.decode, blob, D1), f"[codec] refused: {what}")
    full = B.block(D1, 43000, 5)
    check(len(M.decode(full, D1)) == 43000 and all(raises(Exception, M.decode, full[:40 + int(k)] + bytes([full[40 + int(k)] ^ 255]) + full[41 + int(k):], D1)
                                                   for k in rng.integers(0, len(full) - 40, 25)), "[codec] a full block; a changed byte anywhere is caught")
else:
    print("  NOT RUN  [codec] pyppmd is not installed here: opening a real block, a block cut by one byte, a full 30-day block")

print("into mcdata/")
M._child = lambda args: json.loads(json.dumps({"products": M.products(args[1])} if args[0] == "list" else M._one(args[1], int(args[2]), args[3])))
r = M.import_products(CHANGED, ["TWO", "SAME", "#16", "TW", "BROKEN", "TWO"])
check([p["symbol"] for p in r["products"]] == ["TWO", "中文商品", "BROKEN"] and r["products"][0]["bars"] == 10000 and "days" not in r["products"][0], "imported once each", r)
check(r["products"][2]["refused"] == [[str(D1), r["products"][2]["refused"][0][1]]], "a refused block is in the answer")
nr = {x["symbol"]: x for x in r["not_read"]}
check([c["id"] for c in nr["SAME"]["candidates"]] == [11, 12] and nr["TW"]["similar"] == ["TWO"], "a name used twice is asked about, an unknown one gets the nearest", nr)
check(sorted(os.listdir(M.STORE)) == ["10.json", "10.parquet", "16.json", "16.parquet", "17.json", "17.parquet"], "two files a product, no leftovers", os.listdir(M.STORE))
import lib.data as D  # noqa: E402

df = D.fetch_mc_bars("TWO")
check(same(df, (D1, 9000, 1000), (D2, 1000, 2000)) and list(df.columns) == M.COLUMNS and df.attrs["mc_hash"] == r["products"][0]["hash"] and df.attrs["source"] == "MULTICHARTS",
      "fetch_mc_bars gives back the same bars")
check(D.fetch_mc_bars("#16").attrs["symbol"] == "中文商品" and D.fetch_mc_bars("BROKEN").attrs["refused"][0][0] == str(D1), "by id; refused blocks in attrs")
check("import 'TWF.X'" in (raises(M.McDataError, D.fetch_mc_bars, "TWF.X") or ""), "not imported: the message gives the command")
keep_ = (M.STORE / "10.parquet").read_bytes()
shutil.copy(M.STORE / "16.parquet", M.STORE / "10.parquet")
check("does not match" in (raises(M.McDataError, D.fetch_mc_bars, "TWO") or ""), "a file that is not the one read: refused")
(M.STORE / "10.parquet").write_bytes(keep_)
os.environ["BLAVE_AGENT_LOCAL"] = "0"
check(raises(M.McDataError, D.fetch_mc_bars, "TWO") == M.LOCAL_ONLY, "not on the user's own computer: refused, files or not")
os.environ["BLAVE_AGENT_LOCAL"] = "1"


def cli(*args, **env):
    r_ = subprocess.run([sys.executable, "-m", "lib.mc_data", *args], cwd=ROOT, capture_output=True, env={**os.environ, **env})
    return r_.returncode, json.loads(r_.stdout.decode("utf-8")) if r_.stdout else r_.stderr[-300:]


rc, out = cli("list", "--db", CHANGED)
check(rc == 0 and [p["symbol"] for p in out["products"]][:1] == ["TWO"], "the command, in its own process", (rc, out))
for why, env in (("cloud", {"BLAVE_AGENT_LOCAL": ""}), ("a strategy run", {"BLAVE_STRATEGY_RUN": "1"}), ("a scheduled run", {"BLAVE_SCHEDULED_RUN": "1"})):
    rc, out = cli("list", "--db", CHANGED, **env)
    check(rc == 2 and "error" in out, f"refused: {why}", out)
rc, out = cli("list", "--db", str(T / "nowhere"))
check(rc == 2 and "no MultiCharts database" in out["error"], "no database there: said", out)
real_prefix, mod = sys.prefix, sys.modules.pop("pyppmd", None)
sys.modules["pyppmd"], sys.prefix = None, str(T)
a = raises(M.McDataError, M.need_codec)
(T / ".blave-pins.txt").write_text("pandas==1\npyppmd==1.3.3\n")
b = raises(M.McDataError, M.need_codec)
check((a, b) == (M.OLD_APP, M.NO_CODEC), "package missing: an app that does not know it, or one that has not installed it yet", (a, b))
sys.prefix = real_prefix
sys.modules.pop("pyppmd")
if mod:
    sys.modules["pyppmd"] = mod

print("what the bars look like")
idx = pd.DatetimeIndex([])
for d in pd.bdate_range("2026-03-02", "2026-04-10"):
    if str(d.date()) in ("2026-03-10", "2026-03-11"):
        continue
    idx = idx.append(pd.date_range(d + pd.Timedelta("8h46min"), d + pd.Timedelta("13h45min"), freq="min"))
    if d >= pd.Timestamp("2026-03-16"):
        idx = idx.append(pd.date_range(d + pd.Timedelta("15h1min"), d + pd.Timedelta("29h"), freq="min"))
idx = pd.DatetimeIndex(idx - pd.Timedelta("8h"), name="time")
bars = pd.DataFrame({c: np.arange(len(idx), dtype=float) + 1 for c in M.COLUMNS}, index=idx)
tpe = idx + pd.Timedelta("8h")
thin = bars[~((tpe.strftime("%Y-%m-%d") == "2026-03-19") & (tpe.hour >= 10) & (tpe.hour < 14))].copy()
hol = (thin.index + pd.Timedelta("8h")).strftime("%Y-%m-%d") == "2026-03-05"
thin.loc[hol] = 7.0
c = M.inspect(thin, {date(2026, 3, 10)})
check(c["weekdays_without_bars"] == ["2026-03-10–2026-03-11"] and c["missing_but_other_products_have"] == ["2026-03-10"], "missing days, and those another product has", c)
check(c["sessions"]["day"] == {"usual_bars": 300, "days_under_half": ["2026-03-19"]} and c["sessions"]["night"]["days_under_half"] == [], "a day with few bars", c["sessions"])
check(c["night_from"] == "2026-03-16" and c["one_price_all_session"] == ["2026-03-05"] and "running_total" not in c, "first full night; a holiday filled with one price", c)
sess = (tpe - pd.Timedelta("15h")).date
tot = pd.DataFrame({k: bars.groupby([sess, (tpe.hour >= 8) & (tpe.hour < 14)]).cumcount().astype(float) + 1 for k in M.COLUMNS}, index=idx)
tot.loc[tot.index[2000], M.COLUMNS] = 0.0
c = M.inspect(tot)
check("running_total" in c and c["running_total_falls_on"] == [str((tpe[2000] - pd.Timedelta("1min")).date())], "a running total, and the day it drops", c)

print("in a backtest")
import lib.quality_check as Q  # noqa: E402
import lib.runner as R  # noqa: E402
import lib.strategy as S  # noqa: E402

R.platform_env = lambda: {}
WS = T / "ws"
WS.mkdir()
mc_all = D.fetch_mc_bars("TWO")
px = pd.DataFrame({c: np.random.default_rng(1).normal(0, 1, len(mc_all)).cumsum() + 5000 for c in ("Open", "High", "Low", "Close")}, index=mc_all.index)
ns = {"PX": px}
exec(compile("def fetch_twfutures_ohlcv(symbol, interval, *a, **k):\n    return PX.copy()\n", R._LIB_DATA_FILE, "exec"), ns)
ns["fetch_twfutures_ohlcv"].__module__ = "lib.data"
real_fetch, D.fetch_twfutures_ohlcv = D.fetch_twfutures_ohlcv, ns["fetch_twfutures_ohlcv"]


def run(name, fetch, compute=None):
    (WS / "strategies" / name).mkdir(parents=True, exist_ok=True)
    (WS / "strategies" / name / "strategy.py").write_text("x = 1\n")
    cfg = {"STRATEGY_NAME": name, "SYMBOL": "SYN", "INTERVAL": "1m", "FEE": 0.0001, "START": "2026-01-05", "MCPT": False,
           "compute_signals": compute or (lambda d: (d["mc"].diff() > 0).astype(float) if "mc" in d else (d["Close"].diff() > 0).astype(float)), "fetch_data": fetch}
    out, back = io.StringIO(), os.getcwd()
    R._REPO_ROOT = S._REPO_ROOT = WS
    os.chdir(WS)
    os.environ["BLAVE_MODE"] = "backtest"
    try:
        with contextlib.redirect_stdout(out):
            R.run(cfg, cfg["fetch_data"], cfg["compute_signals"])
    finally:   # the root stays in the scratch folder: restored, the run leaves strategies/<name>/versions in the repo
        os.chdir(back)
    p = WS / "strategies" / name / "stats.json"
    return out.getvalue(), json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def price_and_signal(h):
    d = D.fetch_twfutures_ohlcv("TXF", "1m", None, None, h)
    d["mc"] = D.fetch_mc_bars("TWO")["Close"].reindex(d.index)
    return d


out, st = run("signal", price_and_signal)
check(R.MC_LINE.split("{")[0] in out and R.MC_PRICE_LINE not in out and R.NOMATCH_LINE not in out and R.NO_LIB_DATA_LINE not in out, "Blave prices, MultiCharts signal: one line, no warning", out[-900:])
check(st.get("mc_data") == {"products": [{"symbol": "TWO", "id": 10, "hash": r["products"][0]["hash"], "read_at": r["products"][0]["read_at"], "refused": 0}], "trading_prices": False},
      "the hash of the data is in stats.json", st.get("mc_data"))
out, st = run("price", lambda h: D.fetch_mc_bars("BROKEN"))
check(R.MC_PRICE_LINE in out and "1 blocks could not be read" in out and R.NO_LIB_DATA_LINE not in out and st["mc_data"]["trading_prices"] is True, "MultiCharts prices: said, refused blocks counted, not taken for made-up data", out[-900:])


def price_mc_signal_lib(h):
    d = D.fetch_mc_bars("TWO")
    d["mc"] = D.fetch_twfutures_ohlcv("TXF", "1m", None, None, h)["Close"].reindex(d.index)
    return d


out, st = run("both", price_mc_signal_lib)
check(R.MC_PRICE_LINE in out and R.NOMATCH_LINE not in out and st["mc_data"]["trading_prices"] is True, "MultiCharts prices with a Blave signal: still said", out[-900:])
out, st = run("none", lambda h: D.fetch_twfutures_ohlcv("TXF", "1m", None, None, h))
check("MultiCharts" not in out and "mc_data" not in st and D._mc_used is None, "no MultiCharts data: no line, no field")
D.fetch_twfutures_ohlcv = real_fetch
for what, code in (("a path into mcdata/", "import pandas as pd\nd = pd.read_parquet('mcdata/10.parquet')\n"), ("the module", "from lib import mc_data\n"), ("the module by name", "import lib.mc_data as m\n")):
    import ast
    check(any("fetch_mc_bars" in f["msg"] for f in Q._check_userdata_write(ast.parse(code))), f"a strategy file with {what} is refused")
import ast  # noqa: E402

check(not Q._check_userdata_write(ast.parse("from lib.data import fetch_mc_bars\nd = fetch_mc_bars('TWF.TA')\n")), "fetch_mc_bars itself is fine")
check(not Q._check_userdata_write(ast.parse("df['mc_data'] = a.mc_data\nfrom sims import mc_data\n")), "something else called mc_data is fine")
check("fetch_mc_bars" not in D.FEED_TIMING, "not an align_feed source: 1-minute END labels would be read one minute early")

P, X = {"products": [{"id": 1, "refused": []}], "not_read": []}, {"symbol": "x", "error": "no 1-minute bars under this name"}
got = [M.outcome("import", o) for o in (P, {**P, "not_read": [X]}, {"products": [], "not_read": [X]}, {"products": [{"id": 1, "refused": [{}]}], "not_read": []},
                                        {**P, "not_read": [{"id": 2, "error": "no block could be read"}]}, {"error": M.OLD_APP}, {"error": M.LOCAL_ONLY})]
check(got == ["ok", "ok", None, "refused", "refused", "refused", None], "what one import counts as", got)
real_child, M._child = M._child, lambda args: {"products": [{"symbol": "A", "id": 7}]} if args[0] == "list" else {"error": "too many blocks"}
real_need, M.need_codec = M.need_codec, lambda: None
got = M.import_products("x", ["A", "typo"])
M._child, M.need_codec = real_child, real_need
check(M.outcome("import", got) == "refused" and [p.get("id") for p in got["not_read"]] == [7, None], "a product that stopped the reader is a refusal, a name that matched nothing is not", got)
_, out = cli("list", "--db", os.path.join(T, "nowhere"), BLAVE_AGENT_LOCAL="1")
check(M.outcome("list", out) == "none" and M.outcome("list", {"products": []}) is None and M.outcome("list", {"error": "locked"}) == "refused", "no database = none; a list that worked counts as nothing yet", out)

tmp.cleanup()
print("FAILED" if fails else "ok" if REAL else "ok (codec lines not run)")
sys.exit(1 if fails else 0)
