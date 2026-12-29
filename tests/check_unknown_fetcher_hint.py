"""Minimal check: a guessed alpha-fetcher name on lib.data fails with the list of real
fetchers + signatures + the lib.md section, on both the `from lib.data import x` path and
plain attribute access — instead of the bare `cannot import name` that sent the agent
through dir()/inspect/grep (2026-09-24 e2e, 7–8 steps per round). No network.

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_unknown_fetcher_hint.py
"""
import os
import sys
import inspect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")

import lib.data as D

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


def hint_of(fn):
    try:
        fn()
    except ImportError as e:
        return e
    return None


def _import_guess():
    from lib.data import fetch_alpha  # noqa: F401


e = hint_of(_import_guess)
check(isinstance(e, D.UnknownFetcher), f"from lib.data import fetch_alpha -> UnknownFetcher ({type(e).__name__})")
check(e is not None and "fetch_holder_concentration(symbol, interval, start, end, headers)" in str(e),
      "message carries fetch_holder_concentration( with its signature")
check(e is not None and "lib.md" in str(e), "message points at references/lib.md")
check(e is not None and all(n + "(" in str(e) for n in D._ALPHA_FETCHERS),
      "message lists every public alpha fetcher")

for guess in ("fetch_alphas", "get_alpha", "fetch_indicator", "fetch_holder_concentrations",
              "fetch_hc", "get_holder_concentration"):
    e = hint_of(lambda: getattr(D, guess))
    check(isinstance(e, D.UnknownFetcher) and "fetch_holder_concentration(" in str(e),
          f"lib.data.{guess} -> same hint")

check(callable(D.fetch_holder_concentration) and callable(D.fetch_kline),
      "real names untouched")
check(hasattr(D, "_fetch_alpha") and hasattr(D, "_fetch_alpha_raw"), "_fetch_alpha / _fetch_alpha_raw still there")
check(not hasattr(D, "nonexistent_thing") and not hasattr(D, "__not_a_dunder__"),
      "names that do not look like a fetcher keep the plain AttributeError (hasattr -> False)")

# the table the hint is built from must equal the set of functions that call _fetch_alpha
calling = {n for n, f in vars(D).items()
           if n.startswith("fetch_") and callable(f) and "_fetch_alpha(" in inspect.getsource(f)}
check(calling == set(D._ALPHA_FETCHERS),
      f"_ALPHA_FETCHERS == every fetch_* that calls _fetch_alpha (diff: {calling ^ set(D._ALPHA_FETCHERS)})")

# references/lib.md quick reference carries the same signatures
lib_md = open(os.path.join(ROOT, "references", "lib.md"), encoding="utf-8").read()
check("Alpha fetchers — quick reference" in lib_md, "lib.md has the quick-reference line")
missing = [n for n in D._ALPHA_FETCHERS
           if f"`{n}{inspect.signature(getattr(D, n))}`" not in lib_md]
check(not missing, f"lib.md quick reference matches live signatures (missing: {missing})")

# a function that lived in lib/data.py until an update replaced the file: the message ends with the
# backup that still has it (the events keep only the last 500 characters)
import shutil  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

ws = Path(tempfile.mkdtemp(prefix="unknown-fetcher-"))
real_file = D.__file__
D.__file__ = str(ws / "lib" / "data.py")
bk = ws / ".official-backup"


def backup(tag, body):
    (bk / tag / "lib").mkdir(parents=True)
    (bk / tag / "lib" / "data.py").write_text(body, encoding="utf-8")


def said(name):
    e = hint_of(lambda: getattr(D, name))
    return str(e) if isinstance(e, D.UnknownFetcher) else ""


try:
    plain = said("fetch_mine")
    check(plain.endswith(")") and ".official-backup" not in plain, "no .official-backup folder -> the message as before")
    MARK = ws / "ran"
    # both folder spellings (cloud, desktop); the VERSION in front sorts the other way round
    backup("2026-12-09-20261101T010203Z", "def fetch_mine(s):\n    return 1\n")
    backup("2026-11-01-2026-12-20T01_02_03.004Z", f"open({str(MARK)!r}, 'w')\ndef fetch_mine(s):\n    return 2\n")
    backup("2026-12-10-20261222T010203Z", "def fetch_mine_too(s):\n    pass\nx = 'def fetch_mine('\n")
    got = said("fetch_mine")
    path = ".official-backup/2026-11-01-2026-12-20T01_02_03.004Z/lib/data.py"
    check(path in got[-500:] and "new file under lib/" in got[-500:] and got.startswith(plain),
          f"in a backup -> the last 500 characters name the newest one that defines it and say where to move it ({got[-300:]!r})")
    check(not MARK.exists(), "the backup is read, not run")
    check(said("fetch_other") == plain.replace("fetch_mine", "fetch_other"), "in no backup -> the message as before")
    real_read = Path.read_text
    Path.read_text = lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("denied"))
    try:
        check(said("fetch_mine") == plain, "backup unreadable -> the message as before")
    finally:
        Path.read_text = real_read
finally:
    D.__file__ = real_file
    shutil.rmtree(ws)

print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
