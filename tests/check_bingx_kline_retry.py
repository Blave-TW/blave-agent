"""BingX kline: 100410 (rate limit) / 100500 come back as HTTP 200 with the code in the body, so
_retry_get's backoff never sees them — one used to fail the whole fetch and drop every page
already read (desktop error report ab7179aa). The page is now retried after 2 / 4 / 8 s.

Fakes requests.get and time.sleep, so it runs offline and instantly:
  ① 100410 once, then a page → rows come back, two GETs, one 2 s wait;
  ② 100410 on every try → BingXBusy after 4 GETs (waits 2, 4, 8), error_report.record() is None;
  ③ any other non-zero code → RuntimeError on the first GET, as before.

Run: cd blave-agent && .venv/bin/python tests/check_bingx_kline_retry.py
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import requests  # noqa: E402
from lib import data  # noqa: E402
from lib import error_report as E  # noqa: E402

fails = []


def t(name, ok, got=None):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or got is None else f"  → {got!r}"))
    if not ok:
        fails.append(name)


def resp(body):
    r = requests.Response()
    r.status_code, r._content, r.url = 200, json.dumps(body).encode(), 'https://open-api.bingx.com/x'
    return r


BAR = {'time': 1735689600000, 'open': '1', 'high': '2', 'low': '0.5', 'close': '1.5', 'volume': '10'}
real_get, real_sleep = data.requests.get, data.time.sleep


def run(bodies):
    calls, waits = [], []

    def fake_get(url, **kw):
        calls.append(kw.get('params'))
        return resp(bodies[min(len(calls) - 1, len(bodies) - 1)])

    data.requests.get, data.time.sleep = fake_get, waits.append
    try:
        return data._fetch_bingx_kline_raw('BTC-USDT', '1h', '2025-01-01', '2025-01-02'), calls, waits
    except Exception as e:  # noqa: BLE001
        return e, calls, waits
    finally:
        data.requests.get, data.time.sleep = real_get, real_sleep


busy = {'code': 100410, 'msg': 'rate limited'}
got, calls, waits = run([busy, {'code': 0, 'data': [BAR]}, {'code': 0, 'data': []}])
t("① 100410 then a page → rows", hasattr(got, 'empty') and len(got) == 1, got)
t("① the same page is asked again", len(calls) >= 2 and calls[0] == calls[1], calls[:2])
t("① one 2 s wait", waits == [2], waits)

got, calls, waits = run([busy])
t("② 100410 every time → BingXBusy", isinstance(got, data.BingXBusy), got)
t("② 4 GETs, waits 2 / 4 / 8", len(calls) == 4 and waits == [2, 4, 8], (len(calls), waits))
t("② record() returns None", isinstance(got, Exception) and E.record(got, got.__traceback__) is None)

got, calls, waits = run([{'code': 100500, 'msg': 'internal'}, {'code': 0, 'data': [BAR]}, {'code': 0, 'data': []}])
t("②b 100500 is retried too", hasattr(got, 'empty') and len(got) == 1 and waits == [2], (got, waits))

got, calls, waits = run([{'code': 109400, 'msg': 'invalid symbol'}])
t("③ another code → RuntimeError at once, not BingXBusy",
  type(got) is RuntimeError and 'code=109400' in str(got) and len(calls) == 1 and waits == [], got)

# ④ desktop error report da3b2e54: a dashless SYMBOL went to BingX and came back 109400. The public
#    entry now refuses it before any GET (and before the cache), naming the dashed form and where a
#    stock / commodity's API symbol is read; a dashed symbol is sent as given.
real_cache = data._extend_cache_monthly
sent = []


def fake_get_ok(url, **kw):
    sent.append(kw.get('params', {}).get('symbol'))
    return resp({'code': 0, 'data': [BAR]} if len(sent) == 1 else {'code': 0, 'data': []})


data.requests.get, data.time.sleep = fake_get_ok, lambda s: None
data._extend_cache_monthly = lambda kind, key, fetch, start, end: fetch(start, end)
try:
    try:
        data.fetch_bingx_kline('BTCUSDT', '4h', '2025-01-01', '2025-01-02')
        got = None
    except ValueError as e:
        got = str(e)
    t("④ 'BTCUSDT' → ValueError naming 'BTC-USDT' and the contract list, 0 GETs",
      got is not None and "'BTC-USDT'" in got and '/openApi/swap/v3/quote/contracts' in got
      and 'NVDA' in got and not sent, (got, sent))
    for sym in ('BTC-USDT', 'NCCOGOLD2USD-USDT'):
        sent.clear()
        try:
            data.fetch_bingx_kline(sym, '1h', '2025-01-01', '2025-01-02')
            err = None
        except Exception as e:  # noqa: BLE001
            err = e
        t(f"④ {sym!r} → sent to BingX as given", err is None and sent and set(sent) == {sym}, (err, sent))
finally:
    data.requests.get, data.time.sleep, data._extend_cache_monthly = real_get, real_sleep, real_cache

print("ALL PASS" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
