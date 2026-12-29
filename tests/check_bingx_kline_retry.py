"""BingX kline: 100410 (rate limit) / 100500 come back as HTTP 200 with the code in the body, so
_retry_get's backoff never sees them — one used to fail the whole fetch and drop every page
already read (desktop error report ab7179aa). The page is now retried after 2 / 4 / 8 s.

Fakes requests.get and time.sleep, so it runs offline and instantly:
  ① 100410 once, then a page → rows come back, two GETs, one 2 s wait;
  ② 100410 on every try → BingXBusy after 4 GETs (waits 2, 4, 8), error_report.record() is None;
  ③ any other non-zero code → RuntimeError on the first GET, as before;
  ⑤ manager/wait_for_bar.py, BingXBusy while checking the bar → the strategy_failed alert is
    transient, its last line names BingX (not US stocks) and says the position is held,
    last_processed_bar unmoved; a plain RuntimeError is not transient; on an older lib/data.py
    without BingXBusy the US-stock half still answers.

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

# ⑤ the real _tick with the freshness probe raising
import importlib.util  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

WS = Path(tempfile.mkdtemp(prefix="bingx-busy-"))
os.chdir(WS)
(WS / "manager").mkdir()
(WS / "strategies" / "bx").mkdir(parents=True)
(WS / "strategies" / "bx" / "strategy.py").write_text(
    'STRATEGY_NAME = "bx"\nINTERVAL = "1h"\nSYMBOL = "BTCUSDT"\nfrom lib.data import fetch_bingx_kline\n\n'
    'def fetch_data(headers):\n    return fetch_bingx_kline("BTC-USDT", "1h", "2026-06-01", None)\n')
spec = importlib.util.spec_from_file_location("wfb_bx", os.path.join(ROOT, "manager", "wait_for_bar.py"))
wfb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wfb)
alerts, runs = [], []
wfb._alert_failure = lambda: type("A", (), {"alert": staticmethod(lambda n, code, out, **kw: alerts.append((n, code, out, kw)))})
wfb._run_strategy_protected = lambda name: runs.append(name) or True
LAST = "2026-06-01T00:00:00"
st_file = WS / "state" / "bar_wait" / "bx.json"
st_file.parent.mkdir(parents=True)


def tick(exc):
    alerts.clear(), runs.clear()
    st_file.write_text(json.dumps({**wfb._default_state(), "last_processed_bar": LAST}))

    def probe(mod, expected):
        raise exc

    wfb._check_freshness = probe
    wfb._tick("bx")
    return json.loads(st_file.read_text())


st = tick(data.BingXBusy("BingX kline BTC-USDT 1h: still code=100410 (rate limited) after 3 retries"))
tail = alerts[0][2][-500:].splitlines()[-1] if alerts else ""
t("⑤ BingXBusy → one fetch_error alert, transient", len(alerts) == 1 and alerts[0][1] == "fetch_error"
  and alerts[0][3] == {"transient": True}, alerts)
t("⑤ its last line names BingX, not US stocks, and says the position is held",
  "BingX" in tail and "美股" not in tail and "部位維持原樣，稍後自動再試。" in tail, tail)
t("⑤ nothing ran, last_processed_bar unmoved, the failed attempt is stamped",
  runs == [] and st["last_processed_bar"] == LAST and bool(st["last_attempt_failed_at"]), st)
st = tick(RuntimeError("BingX kline BTC-USDT 1h: code=109400 invalid symbol"))
t("⑤ a plain RuntimeError is not transient and promises no retry",
  len(alerts) == 1 and alerts[0][3] == {"transient": False} and "稍後自動再試" not in alerts[0][2], alerts)
real_busy = data.BingXBusy
del data.BingXBusy
try:
    us = wfb._source_did_not_answer(data.UsStockUnavailable("NVDA: no bars"))
    other = wfb._source_did_not_answer(RuntimeError("x"))
finally:
    data.BingXBusy = real_busy
t("⑤ an older lib/data.py without BingXBusy: US stocks still judged, anything else None",
  us is not None and "美股" in us and other is None, (us, other))

print("ALL PASS" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
