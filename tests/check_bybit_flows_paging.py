"""Bybit deposit / withdraw records past the first page: requests rewrites %2D and %7E in a cursor
on the way out, so the cursor has to be signed as it leaves — or page 2 answers 10004, which reads
as a rejected key. No network, no keys: a fake Bybit that checks the signature over the query really
sent; the real account_bybit.get_flows.

Run: cd blave-agent && .venv/bin/python tests/check_bybit_flows_paging.py
"""
import hashlib
import hmac
import os
import sys
import time
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _guard(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")
    if event == "socket.connect":
        raise PermissionError("no network in this test")


sys.addaudithook(_guard)

import requests  # noqa: E402
import lib.account_bybit as ab  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


ENV = {"BYBIT_API_KEY": "k", "BYBIT_SECRET_KEY": "s"}
NOW = int(time.time())
N = 120             # records of each kind: three pages of 50
CURSOR = [None]     # the cursor's shape; {} = the row the next page starts at


class Resp:
    status_code = 200

    def __init__(self, result, code=0):
        self._body = {"retCode": code, "retMsg": "x", "result": result}

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


def bybit(method, url, headers=None, data=None, timeout=None):
    u = urlparse(requests.Request(method, url).prepare().url)   # as requests puts it on the wire
    signed = headers["X-BAPI-TIMESTAMP"] + "k" + headers["X-BAPI-RECV-WINDOW"] + u.query
    if headers["X-BAPI-SIGN"] != hmac.new(b"s", signed.encode(), hashlib.sha256).hexdigest():
        return Resp({}, code=10004)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    size, at = int(q["limit"]), int(q["cursor"].split("@")[1]) if "cursor" in q else 0
    row = ((lambda i: {"status": 3, "successAt": str((NOW - 600) * 1000), "txID": f"in{i}"}) if "deposit" in u.path else
           (lambda i: {"status": "success", "updateTime": str((NOW - 600) * 1000), "txID": f"out{i}", "withdrawFee": "1"}))
    return Resp({"rows": [dict(row(i), coin="USDT", amount="10") for i in range(at, min(at + size, N))],
                 "nextPageCursor": CURSOR[0].format(at + size) if at + size < N else ""})


requests.request = bybit
want = {f"in{i}": ("in", 10.0) for i in range(N)} | {f"out{i}": ("out", 11.0) for i in range(N)}
for name, CURSOR[0] in (("plain", "p@{}"), ("%2D", "a%2Db%40{}"), ("%7E", "a%7Eb%40{}"),
                        ("%3A, %2C and %3D", "id%3A1%2C2%3D%3D%40{}"), ("not encoded", "id:1,2==@{}")):
    try:
        got = ab.get_flows(ENV, NOW - 86400)
    except Exception as e:
        got = e
    check(isinstance(got, list) and len(got) == len(want)
          and {f["txid"]: (f["direction"], f["amount"]) for f in got} == want,
          f"cursor {name}: every deposit and withdrawal, each once ({got if isinstance(got, Exception) else len(got)})")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
