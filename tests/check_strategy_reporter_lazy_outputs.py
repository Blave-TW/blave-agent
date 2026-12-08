"""strategy_reporter.main() (the timer) parses stats.json / scan.json / wf.json only for the strategies it
sends (spec agent-reporter-rescan-cpu-2026-12-08 change 2). Markers never needed them; parsing every one on
every round cost 192 MB of JSON per tick on openclaw-59 for nothing.

The api is a fake transport that records each /one body and each manifest; the parsers are counted.
  1 nothing changed: every round still sends the manifest (the TTL refresh) and parses no output file
  2 a deployed strategy's stats.json rewritten (更新績效): it is sent with the new numbers, only it parsed
  3 a draft's stats.json rewritten: same; a code-only edit is sent complete too
  4 the api says `missing`: that strategy is re-sent complete, then the manifest again
  5 what the timer sends for a strategy serializes to the same string as scan()'s full entry with its
    images last (backtest, scan, wf, is_portfolio, type / market): the api keys `sig` (updated_at, the
    workspace's detail-cache drop) on a sha1 of json.dumps, so key order counts, not only content
  8 the same strategy sent by web_bridge's turn-end sync and then by the timer is the same string
  6 an image whose upload fails falls back to base64 sized against the strategy WITH its backtest:
    an image that only fits beside a strategy without its backtest is left out, not inlined
  7 web_bridge / agent_turn's scan() still carries every strategy's outputs

Run: cd blave-agent && .venv/bin/python tests/check_strategy_reporter_lazy_outputs.py
"""
import gzip
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="sr-lazy-")
WS = os.path.join(BASE, "workspace")
STATE = os.path.join(BASE, "state")
for d in ("lib", "manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.environ.update(BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_STATE=STATE,
                  BLAVE_PROXY_TOKEN="t")
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import strategy_reporter as R  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def write_strategy(name, mode="backtest", body="x = 1", stats=None, scan=None, wf=None, symbol="BTCUSDT"):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "strategy.py"), "w", encoding="utf-8") as f:
        f.write(f'# Type: A\nSTRATEGY_NAME = "{name}"\nDISPLAY_NAME = "名 {name}"\nMODE = "{mode}"\n'
                f'SYMBOL = "{symbol}"\nfrom lib.data import fetch_kline\n{body}\n')
    for fn, obj in (("stats.json", stats), ("scan.json", scan), ("wf.json", wf)):
        if obj is not None:
            with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
                json.dump(obj, f)


def bump(path, secs):
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + secs * 10 ** 9))


write_strategy("a_draft", stats={"symbol": "BTCUSDT", "Sharpe Ratio": 1.0, "daily_returns": [0.01, 0.02]},
               scan={"grid": [[1]]}, wf={"oos": [1]})
write_strategy("b_live", mode="live", stats={"symbol": "ETHUSDT", "Sharpe Ratio": 0.5, "daily_returns": [0.03]})
with open(os.path.join(WS, "strategies", "b_live", "pnl.png"), "wb") as f:
    f.write(b"\x89PNG" + b"\0" * 100)
write_strategy("c_portfolio", stats={"Sharpe Ratio": 2.0, "benchmark_ret": 1.0, "daily_returns": [0.0, 0.1]})
write_strategy("d_typeb")
bump(os.path.join(WS, "strategies", "d_typeb", "strategy.py"), -60)   # past the newborn grace
with open(os.path.join(WS, "state", "deployments.json"), "w") as f:
    json.dump({"c_portfolio": {"type": "wait_for_bar"}}, f)

ones, manifests = [], []
answer_missing = []


def fake_request(method, url, body, token, content_encoding=None, timeout=None):
    doc = json.loads(gzip.decompress(body)) if content_encoding == "gzip" and url.endswith(("/one", "/manifest")) else None
    if url.endswith("/one"):
        ones.append(doc["strategy"])
        return b'{"status": "ok"}'
    if url.endswith("/manifest"):
        manifests.append(doc)
        miss = list(answer_missing)
        answer_missing.clear()
        return json.dumps({"status": "ok", "missing": miss}).encode()
    return b'{"status": "ok"}'


R._chart_request = fake_request
R.put_image = lambda data, mime, token: ("h" * 64, False)

parsed = []
for fn in ("_read_backtest", "_read_scan", "_read_wf"):
    real = getattr(R, fn)

    def counted(name, _real=real, _fn=fn):
        parsed.append((_fn, name))
        return _real(name)
    setattr(R, fn, counted)


def tick():
    ones.clear()
    manifests.clear()
    parsed.clear()
    R.main()


def sent(name):
    return [s for s in ones if s["name"] == name]


def full(name):
    """scan()'s entry for one strategy, as web_bridge reads it (images are the timer's own key)."""
    saved = list(parsed)
    entry = next(s for s in R.scan() if s["name"] == name)
    parsed[:] = saved
    return entry


def same_body(s):
    """json.dumps of what was sent == json.dumps of scan()'s entry with the sent images last
    (the order web_bridge's turn-end sync sends: scan(), then attach_images)."""
    want = full(s["name"])
    if "images" in s:
        want["images"] = s["images"]
    return json.dumps(s) == json.dumps(want)


tick()
check(sorted(s["name"] for s in ones) == ["a_draft", "b_live", "c_portfolio", "d_typeb"] and len(manifests) == 1,
      "first round: every strategy sent once, one manifest")
for s in ones:
    check(same_body(s), f"5 {s['name']}: what the timer sent serializes like scan()'s full entry, images last")
check(any(s.get("images") for s in ones), "(fixture: a strategy with an image was sent)")
check(any(s["name"] == "c_portfolio" and s.get("is_portfolio") is True and s.get("type") for s in ones),
      "5 c_portfolio carries is_portfolio and type, judged from its backtest")

# 1
for n in range(2):
    tick()
    check(ones == [] and len(manifests) == 1, f"1 round {n + 2}, nothing changed: no strategy sent, the manifest sent")
    check(parsed == [], f"1 round {n + 2}: no stats/scan/wf parsed ({len(parsed)})")
check(sorted(manifests[0]["names"]) == ["a_draft", "b_live", "c_portfolio", "d_typeb"],
      "1 the manifest still names every strategy")

# 2
for name in ("b_live", "c_portfolio"):
    p = os.path.join(WS, "strategies", name, "stats.json")
    doc = json.load(open(p))
    doc["Sharpe Ratio"] = 9.25
    json.dump(doc, open(p, "w"))
    bump(p, 5)
tick()
check(sorted(s["name"] for s in ones) == ["b_live", "c_portfolio"]
      and all(s["backtest"]["Sharpe Ratio"] == 9.25 for s in ones),
      "2 deployed strategies' refreshed stats.json are sent with the new numbers")
check({n for _fn, n in parsed} == {"b_live", "c_portfolio"}, f"2 only those two parsed ({sorted(set(parsed))})")
check(all(same_body(s) for s in ones), "2 …and sent complete (same serialized string)")

# 3
p = os.path.join(WS, "strategies", "a_draft", "stats.json")
json.dump({"symbol": "BTCUSDT", "Sharpe Ratio": 3.5, "daily_returns": [0.5]}, open(p, "w"))
bump(p, 5)
tick()
check([s["name"] for s in ones] == ["a_draft"] and ones[0]["backtest"]["Sharpe Ratio"] == 3.5
      and ones[0]["scan"] == {"grid": [[1]]} and ones[0]["wf"] == {"oos": [1]},
      "3 a draft's rewritten stats.json: sent with the new backtest, its scan and wf")
write_strategy("a_draft", body="x = 2")
tick()
check([s["name"] for s in ones] == ["a_draft"] and "x = 2" in ones[0]["code"] and ones[0]["backtest"]["Sharpe Ratio"] == 3.5,
      "3 a code-only edit is sent, with its backtest")

# 4
answer_missing.append("d_typeb")
answer_missing.append("b_live")
tick()
check(sorted(s["name"] for s in ones) == ["b_live", "d_typeb"] and len(manifests) == 2,
      "4 api says missing: those re-sent, then the manifest again")
check(all(same_body(s) for s in ones) and sent("b_live")[0]["backtest"]["Sharpe Ratio"] == 9.25,
      "4 …complete, backtest included (same serialized string)")

# 6
d = os.path.join(WS, "strategies", "a_draft")
with open(os.path.join(d, "pnl.png"), "wb") as f:
    f.write(b"\x89PNG" + b"\0" * 30_000)
p = os.path.join(d, "stats.json")
json.dump({"symbol": "BTCUSDT", "Sharpe Ratio": 3.5, "daily_returns": [0.5], "pad": "x" * 60_000}, open(p, "w"))
bump(p, 10)
R.put_image = lambda data, mime, token: (None, False)   # the upload fails: base64 fallback
real_max = R._STRATEGY_STORE_MAX_BYTES
R._STRATEGY_STORE_MAX_BYTES = 70_000   # the image fits beside the code, not beside the backtest too
tick()
R._STRATEGY_STORE_MAX_BYTES = real_max
R.put_image = lambda data, mime, token: ("h" * 64, False)
row = sent("a_draft")
check(row and row[0]["backtest"].get("pad") and not any("b64" in i for i in row[0].get("images") or []),
      "6 an image that does not fit beside the backtest is left out, not inlined")

# 7
everything = {s["name"]: s for s in R.scan()}
check(all("backtest" in everything[n] for n in ("a_draft", "b_live", "c_portfolio"))
      and everything["a_draft"].get("scan") and everything["a_draft"].get("wf")
      and all("is_portfolio" in s for s in everything.values()),
      "7 scan() (web_bridge, agent_turn) still carries every strategy's outputs")

# 8
with open(os.path.join(WS, "strategies", "b_live", "pnl.png"), "wb") as f:
    f.write(b"\x89PNG" + b"\1" * 200)
bump(os.path.join(WS, "strategies", "b_live", "pnl.png"), 30)
ones.clear()
turn_end = R.scan()
R.report_cache(turn_end, image_sigs=R.attach_images(turn_end), record=False)
by_bridge = sent("b_live")
tick()
by_timer = sent("b_live")
check(len(by_bridge) == 1 and len(by_timer) == 1 and by_bridge[0].get("images"),
      "(fixture: both paths sent b_live with its new image)")
check(by_bridge and by_timer and json.dumps(by_bridge[0]) == json.dumps(by_timer[0]),
      "8 web_bridge's turn-end sync and the timer send b_live as the same serialized string")

shutil.rmtree(BASE, ignore_errors=True)
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
