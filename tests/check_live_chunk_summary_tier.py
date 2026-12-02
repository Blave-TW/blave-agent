"""A live `strategies` chunk that is still over what the api's /report takes after both backtest
tiers (the weight is in `code` / `scan` / `wf`…, which those tiers never touch) used to go out as
is and the api answered 413: the web workspace got no list update at all. Now the rows the turn
did not touch shrink to summary rows, then all of them; when even that does not fit live_chunk
returns None and both callers send nothing.

A chunk the api takes today must not change: after both tiers anything up to
_LIVE_CHUNK_SEND_MAX goes out as full objects, even though it is over the 1.5MB tier budget.

The api cap is read from ../api (or BLAVE_API_DIR) openclaw/webchat.py when it is there, as in
check_handoff_dir_parity; otherwise that one check SKIPs and the pinned number below stands.
No network.

Run: cd blave-agent && .venv/bin/python tests/check_live_chunk_summary_tier.py
"""
import atexit
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
BASE = tempfile.mkdtemp(prefix="check-live-chunk-summary-")
atexit.register(shutil.rmtree, BASE, True)
WS = os.path.join(BASE, "workspace")
os.makedirs(WS)
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
sdk = types.ModuleType("claude_agent_sdk")
sdk.HookMatcher = lambda matcher=None, hooks=None: {"matcher": matcher, "hooks": hooks}
sys.modules["claude_agent_sdk"] = sdk
import agent_turn  # noqa: E402
import strategy_reporter as sr  # noqa: E402
import web_bridge  # noqa: E402

fails = 0
BUDGET = sr._LIVE_CHUNK_BUDGET
SEND_MAX = sr._LIVE_CHUNK_SEND_MAX
API_REPORT_BODY_MAX = 2 * 1024 * 1024   # api openclaw/webchat.py REPORT_BODY_MAX, 413 when `>`
SID = "s" * 64                          # api _session_belongs: session ids are at most 64 chars


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def size(chunk):
    return len(json.dumps(chunk))


def strat(i, code):
    s = {"name": f"s{i:02d}", "display_name": f"策略 {i}", "description": "d", "logic": "l",
         "status": "live" if i % 2 else "draft", "code": code, "is_portfolio": False,
         "type": "A", "market": "crypto", "source_marketplace_id": i,
         "backtest": {"symbol": "txf", "Generated At": 1700000000 + i, "Sharpe Ratio": 1.2,
                      "daily_returns": [0.01, -0.02], "daily_dates": ["2026-01-01", "2026-01-02"],
                      "trades": [{"pnl": 1.0}] if i % 3 else [], "candles": [1, 2]},
         "scan": {"generated_at": 1700000000, "grid": [[1.0] * 20] * 20},
         "wf": {"folds": [1, 2, 3]}, "versions": {"current": 1, "items": [{"n": 1}]},
         "perf": {"state": "idle"}, "transfer": {"state": "none"},
         "images": [{"file": "pnl.png", "b64": "x" * 10}]}
    if i % 2 == 0:
        s["renamable"] = True
    return s


def after_tiers(strategies, touched=None):
    """What both backtest tiers leave of `strategies` (this fixture's backtest keys), written
    out by hand rather than through live_chunk."""
    rows = []
    for s in strategies:
        r = {k: v for k, v in s.items() if k != "images"}
        r["has_backtest"] = bool(s["backtest"]["daily_returns"])
        r["has_trades"] = bool(s["backtest"]["trades"])
        r["backtest"] = {k: v for k, v in s["backtest"].items()
                         if k not in ("candles", "trades", "daily_returns", "daily_dates")}
        rows.append(r)
    chunk = {"type": "strategies", "strategies": rows}
    if touched is not None:
        chunk["touched"] = sorted(touched)
    return chunk


class FakeConn:
    """Stands in for the /report HTTP connection: keeps the exact bytes agent_turn sends."""
    bodies = []

    def request(self, method, path, body=None, headers=None):
        self.bodies.append(body)

    def getresponse(self):
        return types.SimpleNamespace(status=200, will_close=False, read=lambda: b"{}")


def push_via_agent_turn(strategies, touched=None):
    """agent_turn._maybe_push_strategies through a real WebSink; returns the bytes it POSTed."""
    FakeConn.bodies = []
    sr.scan = lambda *a, **k: strategies
    agent_turn._maybe_push_strategies(agent_turn.WebSink("http://report.test/report", "t", SID),
                                      "sig-old", touched=touched)
    return FakeConn.bodies


sr_scan, sr_sig = sr.scan, sr.signature
sr_attach, sr_cache = sr.attach_images, sr.report_cache
at_conn, wb_urlopen = agent_turn._report_connection, web_bridge.urllib.request.urlopen
sr.signature = lambda *a, **k: "sig-new"
agent_turn._report_connection = lambda url, timeout: (FakeConn(), "/report")

try:
    # -- the threshold itself --
    check(BUDGET < SEND_MAX <= API_REPORT_BODY_MAX - len(', "session_id": ""') - len(SID),
          "send max: above the 1.5MB tier budget, below the api cap minus the session_id agent_turn adds")
    api_dir = os.environ.get("BLAVE_API_DIR") or os.path.join(os.path.dirname(ROOT), "api")
    webchat = os.path.join(api_dir, "openclaw", "webchat.py")
    if os.path.exists(webchat):
        m = re.search(r"^REPORT_BODY_MAX = ([\d *]+?)\s*(#|$)",
                      open(webchat, encoding="utf-8").read(), re.M)
        api_cap = eval(m.group(1), {"__builtins__": {}}) if m else None
        check(api_cap == API_REPORT_BODY_MAX, f"api REPORT_BODY_MAX is still {API_REPORT_BODY_MAX} ({api_cap})")
    else:
        print("SKIP api REPORT_BODY_MAX parity: api not beside this repo (set BLAVE_API_DIR)")
    probe = {"a": "策略" * 10}
    check(size(probe) == len(json.dumps(probe).encode()),
          "json.dumps escapes non-ASCII, so its length is the byte length the callers send")

    CODE = "策略" * 15_000          # 30k Chinese chars = 180KB once json.dumps escapes them
    BIG = [strat(i, CODE) for i in range(48)]
    before = copy.deepcopy(BIG)

    # -- over the api cap after both backtest tiers, nothing touched: every row a summary --
    check(size(after_tiers(BIG)) > 2 * 1024 * 1024,
          "fixture: the two backtest tiers alone leave it over the api's 2MB cap")

    chunk = sr.live_chunk(BIG)
    rows = chunk["strategies"]
    check(size(chunk) <= BUDGET, "all summaries: within the budget")
    check([r["name"] for r in rows] == [s["name"] for s in BIG], "all summaries: every strategy still listed, same order")
    check(all(r["has_backtest"] is True for r in rows), "all summaries: has_backtest kept on every row")
    check(all(r["has_trades"] is bool(s["backtest"]["trades"]) for r, s in zip(rows, BIG)),
          "all summaries: has_trades kept on every row")
    check(all("code" not in r and "backtest" not in r and "scan" not in r for r in rows),
          "all summaries: no `code` (the web reads a row without it as a summary), no backtest / scan")
    check(all(r.get("symbol") == "txf" and r.get("source_marketplace_id") == s["source_marketplace_id"]
              and r.get("status") == s["status"] and r.get("display_name") == s["display_name"]
              and r.get("is_portfolio") is False and r.get("market") == "crypto" and r.get("type") == "A"
              and r.get("renamable") == s.get("renamable")
              for r, s in zip(rows, BIG)),
          "all summaries: symbol lifted from backtest; the list fields the web reads are kept")
    check(BIG == before, "input strategies untouched")

    # -- the exact summary row: every listed key the row has, absent keys left out --
    full = dict(strat(90, CODE), name="full", display_name="完整", type="C", market_hint="tw_stock",
                renamable=True, is_portfolio=True, source_marketplace_id=7)
    full.pop("market")
    sparse = {"name": "sparse", "status": "draft", "code": CODE,
              "backtest": {"daily_returns": [], "trades": [{"pnl": 1.0}]}}
    by = {r["name"]: r for r in sr.live_chunk(BIG + [full, sparse])["strategies"]}
    check(by["full"] == {"name": "full", "display_name": "完整", "status": "draft", "is_portfolio": True,
                         "renamable": True, "type": "C", "market_hint": "tw_stock",
                         "source_marketplace_id": 7, "symbol": "txf",
                         "has_backtest": True, "has_trades": False},
          "summary row: renamable / type / market_hint / is_portfolio / source_marketplace_id carried over")
    check(by["sparse"] == {"name": "sparse", "status": "draft", "has_backtest": False, "has_trades": True},
          "summary row: keys the strategy lacks are left out, not sent as null")

    # -- the turn touched two: those stay full objects, the rest become summaries --
    chunk = sr.live_chunk(BIG, touched={"s03", "s07", "not_a_strategy"})
    by = {r["name"]: r for r in chunk["strategies"]}
    check(size(chunk) <= BUDGET, "touched kept: within the budget")
    check(chunk["touched"] == ["not_a_strategy", "s03", "s07"], "touched kept: the touched list still rides along")
    check(all(by[n]["code"] == CODE and by[n]["scan"] == BIG[0]["scan"] and by[n]["versions"] == BIG[0]["versions"]
              and by[n]["backtest"]["Generated At"] == 1700000000 + int(n[1:]) for n in ("s03", "s07")),
          "touched kept: touched rows keep code / scan / versions / backtest metrics")
    check(all("code" not in r for n, r in by.items() if n not in ("s03", "s07")) and len(by) == 48,
          "touched kept: every other row is a summary")
    check(all(r["has_backtest"] is True and isinstance(r["has_trades"], bool) for r in by.values()),
          "touched kept: both booleans on every row")
    check(BIG == before, "input strategies untouched (touched run)")

    # -- the touched rows alone are over the api cap: they shrink too --
    chunk = sr.live_chunk(BIG, touched={s["name"] for s in BIG})
    check(size(chunk) <= BUDGET and all("code" not in r and r["has_backtest"] is True for r in chunk["strategies"]),
          "all touched: falls through to all summaries, within the budget")

    # -- summaries that still do not fit: nothing to send --
    huge = [dict(strat(i, "x"), display_name="n" * 220_000) for i in range(10)]
    check(size({"type": "strategies", "strategies": [sr._summary_row(dict(s, has_backtest=True, has_trades=True))
                                                     for s in huge]}) > SEND_MAX,
          "fixture: even the summary rows of `huge` are over the send max")
    check(sr.live_chunk(huge) is None, "summaries over the send max: live_chunk returns None")
    roomy = [dict(strat(i, CODE), display_name="n" * 180_000) for i in range(10)]
    roomy[0]["code"] = "x" * 500_000
    for touched in (None, {"s00"}):   # with s00 touched, step 3 is still over and step 4 runs
        chunk = sr.live_chunk(roomy, touched=touched)
        check(chunk is not None and BUDGET < size(chunk) <= SEND_MAX
              and all("code" not in r for r in chunk["strategies"]),
              f"summaries over the budget but under the send max, touched={touched}: sent as summaries, not dropped")

    # -- under the budget: not one field lost --
    small = [strat(i, "print(1)\n") for i in range(5)]
    small_before = copy.deepcopy(small)
    chunk = sr.live_chunk(small)
    want = [dict({k: v for k, v in s.items() if k != "images"}, has_backtest=True,
                 has_trades=bool(s["backtest"]["trades"])) for s in small]
    check(chunk == {"type": "strategies", "strategies": want}, "under budget: rows equal the input plus the two booleans")
    check(small == small_before, "input strategies untouched (under budget)")

    # -- over the 1.5MB budget, under the api cap after both tiers: full objects, as before --
    MID_CODE = "策略" * 12_500       # 25k Chinese chars = 150KB escaped; 12 of them ≈ 1.8MB
    MID = [strat(i, MID_CODE) for i in range(12)]
    mid_want = after_tiers(MID)
    check(BUDGET < size(mid_want) <= SEND_MAX and size(mid_want) > 1.7 * 1024 * 1024,
          f"fixture: after both tiers the chunk is between the budget and the send max ({size(mid_want)} bytes)")
    check(sr.live_chunk(MID) == mid_want, "1.5–2MB: the chunk is both tiers' output, every row a full object")
    check(sr.live_chunk(MID, touched={"s01"}) == after_tiers(MID, {"s01"}),
          "1.5–2MB, one touched: still every row a full object, untouched ones included")
    sent = push_via_agent_turn(MID, touched={"s01"})
    got = json.loads(sent[0]) if len(sent) == 1 else {}
    check(len(got.get("strategies", [])) == 12 and all(r.get("code") == MID_CODE for r in got["strategies"]),
          "1.5–2MB via agent_turn: 12 of 12 rows sent with code")

    # -- the audit's 1.95MB / 13 strategies: the api takes it today, so it stays full --
    MID13 = [strat(i, "策略" * 12_900) for i in range(13)]
    check(size(after_tiers(MID13)) > 1.95 * 1024 * 1024, f"fixture: 13 strategies, {size(after_tiers(MID13))} bytes after both tiers")
    check(sr.live_chunk(MID13, touched={"s01"}) == after_tiers(MID13, {"s01"}),
          "1.95MB / 13, one touched: 13 of 13 rows full objects")

    # -- right at the send max vs one byte over --
    pad = SEND_MAX - size(mid_want)
    AT = copy.deepcopy(MID)
    AT[5]["code"] = MID_CODE + "x" * pad    # ASCII: one byte per char in the chunk
    at_want = after_tiers(AT)
    check(size(at_want) == SEND_MAX, "fixture: after both tiers exactly the send max")
    check(sr.live_chunk(AT) == at_want, "at the send max: sent as full objects")
    sent = push_via_agent_turn(AT)
    check(len(sent) == 1 and len(sent[0]) <= API_REPORT_BODY_MAX
          and all("code" in r for r in json.loads(sent[0])["strategies"]),
          f"at the send max: the body agent_turn POSTs with a 64-char session_id is within the api cap "
          f"({len(sent[0]) if sent else None} bytes)")
    OVER = copy.deepcopy(AT)
    OVER[5]["code"] += "x"
    chunk = sr.live_chunk(OVER, touched={"s05"})
    check(size(after_tiers(OVER)) == SEND_MAX + 1 and size(chunk) <= SEND_MAX
          and [r["name"] for r in chunk["strategies"] if "code" in r] == ["s05"],
          "one byte over the send max: untouched rows become summaries, the touched one stays full")

    # -- both callers send nothing on None --
    class Sink:
        sent = []

        def _send(self, chunk):
            self.sent.append(chunk)

    sr.scan = lambda *a, **k: huge
    got = agent_turn._maybe_push_strategies(Sink(), "sig-old")
    check(Sink.sent == [] and got == "sig-new", "agent_turn: None chunk is not sent, the signature is adopted")
    sr.scan = lambda *a, **k: small
    agent_turn._maybe_push_strategies(Sink(), "sig-old", touched={"s01"})
    check(len(Sink.sent) == 1 and Sink.sent[0]["type"] == "strategies", "agent_turn: a fitting chunk is still sent")

    events = []
    sr.attach_images = lambda s: {}
    sr.report_cache = lambda strategies, **k: events.append(("cache", [s["name"] for s in strategies]))
    web_bridge.urllib.request.urlopen = lambda req, timeout=None: events.append(("post", req.data)) or (_ for _ in ()).throw(OSError("no network"))
    sr.scan = lambda *a, **k: huge
    web_bridge._sync_strategies_locked()
    check(events == [("cache", [s["name"] for s in huge])],
          "web_bridge: None chunk is not posted, the cache is still written")
    events.clear()
    sr.scan = lambda *a, **k: BIG
    web_bridge._sync_strategies_locked()
    check([e[0] for e in events] == ["cache", "post"] and len(events[1][1]) <= BUDGET,
          "web_bridge: an over-cap inventory writes the cache, then posts a body within the budget")
    events.clear()
    sr.scan = lambda *a, **k: MID
    web_bridge._sync_strategies_locked()
    check([e[0] for e in events] == ["cache", "post"] and events[1][1] == json.dumps(mid_want).encode(),
          "web_bridge 1.5–2MB: posts both tiers' output, every row a full object")
finally:
    sr.scan, sr.signature = sr_scan, sr_sig
    sr.attach_images, sr.report_cache = sr_attach, sr_cache
    agent_turn._report_connection, web_bridge.urllib.request.urlopen = at_conn, wb_urlopen

print("FAILED" if fails else "ALL OK")
sys.exit(1 if fails else 0)
