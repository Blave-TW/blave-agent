"""Minimal check: lib/tw_etf.etf_holdings reads the issuer's current holdings for 0050 / 0051 and
refuses an answer that does not look like one (spec blave-vs-general-fixes §3). No network:
requests.get answers with a synthetic body shaped like the issuer's.

Asserts: rows come back largest weight first with stock_id / name / weight / shares, attrs carry
the trade date, the source line and the page URL; an empty answer (issuer page changed, wrong
code), a short list, duplicate ids or weights that do not add up raise HoldingsUnavailable; a code
other than 0050 / 0051 is a ValueError before any request.

Run: cd blave-agent && .venv/bin/python tests/check_tw_etf_holdings.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import requests  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


def body(n, total=99.6, dup=False, date="20261207", markcd="0050"):
    w = [total / n] * n
    rows = [{"code": f"{1101 + i}", "name": f"股{i}", "ename": None, "weights": round(w[i], 4), "qty": 1000.0 * (i + 1)}
            for i in range(n)]
    rows[0]["weights"] += 5
    rows[1]["weights"] -= 5
    if dup:
        rows[2]["code"] = rows[3]["code"]
    return {"PCF": {"markcd": markcd, "trandate": date}, "FundWeights": {"StockWeights": rows}}


class _Resp:
    def __init__(self, data):
        self._d, self.status_code = data, 200

    def json(self):
        return self._d

    def raise_for_status(self):
        pass


answer = {"data": body(50)}
calls = []


def _fake_get(url, params=None, timeout=None, **kw):
    calls.append((url, dict(params or {})))
    return _Resp(answer["data"])


requests.get = _fake_get
try:
    from lib import tw_etf
except ImportError as e:
    check(False, f"lib/tw_etf.py imports ({e})")
    print(f"FAILED: {fails}")
    sys.exit(1)
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402
CACHE = Path(tempfile.mkdtemp(prefix="tw-etf-"))
tw_etf._CACHE = CACHE   # never the workspace cache/

df = tw_etf.etf_holdings("0050")
check(list(df.columns) == ["stock_id", "name", "weight", "shares"], f"columns: {list(df.columns)}")
check(len(df) == 50 and df["weight"].is_monotonic_decreasing and df.iloc[0]["stock_id"] == "1101",
      "50 rows, largest weight first")
check(df.attrs.get("as_of") == "2026-12-07" and df.attrs.get("etf") == "0050", f"attrs as_of / etf: {df.attrs}")
check("元大投信" in (df.attrs.get("source") or "") and "yuantaetfs.com" in (df.attrs.get("url") or ""),
      "attrs carry the source line and the issuer's page")
check(calls and calls[-1][1].get("ticker") == "0050", f"asks the issuer for that ETF: {calls[-1:]}")

n = len(calls)
check(len(tw_etf.etf_holdings("0050")) == 50 and len(calls) == n, "same Taipei day again: served from the day's cache, no request")
answer["data"] = body(100, markcd="0051")
check(len(tw_etf.etf_holdings("0051")) == 100, "0051: 100 rows")
for f in CACHE.iterdir():
    f.unlink()   # the cases below must reach the issuer

for label, data in (("empty answer (wrong code / page changed)", {"PCF": None, "FundWeights": None}),
                    ("short list", body(20)),
                    ("duplicate stock ids", body(50, dup=True)),
                    ("weights that do not add up", body(50, total=40.0)),
                    ("no trade date", body(50, date=None)),
                    ("another fund answering (0056 is 50 rows too)", body(50, markcd="0056")),
                    ("a maintenance page answering a list", []),
                    ("a maintenance page answering a string", "error"),
                    ("rows that are not objects", {"PCF": {"markcd": "0050", "trandate": "20261207"},
                                                   "FundWeights": {"StockWeights": ["x"] * 50}})):
    answer["data"] = data
    try:
        tw_etf.etf_holdings("0050")
        check(False, f"{label} → HoldingsUnavailable")
    except tw_etf.HoldingsUnavailable:
        check(True, f"{label} → HoldingsUnavailable")

n = len(calls)
try:
    tw_etf.etf_holdings("0056")
    check(False, "0056 → ValueError")
except ValueError:
    check(len(calls) == n, "a code other than 0050 / 0051 → ValueError, no request")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
