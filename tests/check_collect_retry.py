"""A collection script whose source is late or down tries again the same day: the real scheduler in
runtime/command_listener.py and the real lib/collect.py run(), with a fake clock and a fake site (no network).
Only the parse() / requests() child runs in this process; tests/check_collect.py covers the real one.

Run: cd blave-agent && .venv/bin/python tests/check_collect_retry.py [name fragment]
Another version of either half: RETRY_LIB_TREE=<tree> RETRY_RUNTIME_TREE=<tree>. One half old = one try per slot, as before.
"""
import hashlib, json, os, sys, tempfile, time, types
from datetime import date, datetime, timedelta as TD, timezone
from pathlib import Path
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB, RT = (os.path.abspath(os.environ.get(k) or ROOT) for k in ("RETRY_LIB_TREE", "RETRY_RUNTIME_TREE"))
ONLY = sys.argv[1] if len(sys.argv) > 1 else ""
NEW_LIB = "BLAVE_COLLECT_SLOT" in open(LIB + "/lib/collect.py", encoding="utf-8").read()
NEW_RT = "BLAVE_COLLECT_SLOT" in open(RT + "/runtime/command_listener.py", encoding="utf-8").read()
BASE = tempfile.mkdtemp(prefix="retry-", dir=os.environ.get("SCRATCHPAD") or None)
WS = Path(BASE, "workspace"); (WS / "state").mkdir(parents=True); (WS / "lib").mkdir()
os.environ.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": str(WS),
                   "BLAVE_AGENT_STATE": BASE + "/state", "BLAVE_AGENT_DB": BASE + "/session.db", "BLAVE_AGENT_LOCAL": "1", "BLAVE_USER_DATA": "1"})
for k in list(os.environ):
    if k.startswith("BLAVE_COLLECT") or k in ("BLAVE_PROXY_TOKEN", "BLAVE_TURN_ID", "BLAVE_STRATEGY_RUN", "BLAVE_SCHEDULED_JOB"): os.environ.pop(k)
sys.path[:0] = [LIB, RT + "/runtime"]
sdk = types.ModuleType("claude_agent_sdk")
for n in ("ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage"): setattr(sdk, n, type(n, (), {}))
sdk.query = lambda **k: None; sys.modules["claude_agent_sdk"] = sdk
import lib.collect as C, lib.userdata as U, command_listener as cl  # noqa: E402

TPE = timezone(TD(hours=8)); NOW = [0.0]
def Y(s): return s if s[4] == "-" else "2026-" + s
def T(s): return datetime.fromisoformat(Y(s) + "+08:00").timestamp()
C._now_ts = lambda: int(NOW[0]); U._now = lambda tz: datetime.fromtimestamp(NOW[0], TPE).replace(microsecond=0); U.ROOT = WS
cl.time = types.SimpleNamespace(time=lambda: NOW[0], sleep=time.sleep, monotonic=time.monotonic, strftime=time.strftime, gmtime=time.gmtime)
if hasattr(C, "random"): C.random = types.SimpleNamespace(random=lambda: 0.0)
C.refresh_tw_calendar = lambda: None
CLOSED = set(); C.tw_trading_day = lambda d: d.weekday() < 5 and d not in CLOSED
C._resolve = lambda h: ["93.184.216.34"]; C._cafile = lambda: None; C.HOST_GAP_S = 0
SCRIPT = b'''from datetime import timedelta
def requests(today):
    return [{"method": "GET", "url": "https://x.example.com/d"}] * 2
def parse(responses):
    t = responses[0]["text"] or responses[1]["text"] or ""
    if "BROKEN" in t: raise ValueError("x")
    return [{"date": l.split(",")[0], "values": {"v": float(l.split(",")[1])}} for l in t.split()]
'''
SEEN = []                       # 腳本真的拿到什麼
def child(mode, raw, payload, limit=15):
    ns = {}; exec(raw, ns)
    try:
        if mode == "requests": out = ns["requests"](date.fromisoformat(payload["today"]))
        else: SEEN.append(payload["responses"]); out = ns["parse"](payload["responses"])
        return {"status": "ok", "out": out, "err": "", "stderr": ""}
    except Exception as e: return {"status": "failed", "out": None, "err": repr(e), "stderr": ""}
C.run_child = child
wk = lambda d: d.weekday() < 5 and d not in CLOSED
class Site:
    """pub(d) = d 那一列哪個時刻出現（None＝不會有）；at(now) 可以回 (狀態碼, 標頭) 蓋掉正常回應，或一串（兩個請求各一）。"""
    def __init__(s, pub=lambda d: datetime(d.year, d.month, d.day, 14, 55, tzinfo=TPE).timestamp(), at=lambda now: None, cov=wk, empty_until=None):
        s.pub, s.at, s.cov, s.hits, s.eu, s.val = pub, at, cov, 0, empty_until, {}
    def body(s):
        today = datetime.fromtimestamp(NOW[0], TPE).date(); out = []
        for k in range(12):
            d = today - TD(k)
            if s.cov(d) and s.pub(d) is not None and s.pub(d) <= NOW[0]: out.append(f"{d},{s.val.get(d, d.toordinal())}")
        return "" if s.eu and s.eu(today) and f"{today}," not in "\n".join(out) else "\n".join(out)
    def http(s, *a):
        s.hits += 1; r = s.at(NOW[0])
        if isinstance(r, list): r = r[(s.hits - 1) % 2]
        if r == "down": raise ConnectionError("x")
        if isinstance(r, str): return 200, {}, r.encode()
        return (r[0], r[1], b"") if r else (200, {}, s.body().encode())
SITE = [None]; C._http_once = lambda *a: SITE[0].http(*a)
RAN = []                        # (時刻, 觸發, 第幾次) 每一次真的起的執行
HOOK = [None]                   # 換掉那次執行（不留紀錄、自己寫檔案）
class Proc:
    pid = 0
    def wait(s, timeout=None): return 0
    def poll(s): return 0
def spawn(i, trig):
    env = cl._collect_env(i); RAN.append((datetime.fromtimestamp(NOW[0], TPE).strftime("%d %H:%M"), trig, env.get("BLAVE_COLLECT_TRY")))
    if HOOK[0] and HOOK[0](i, trig, env): return Proc()
    keep = {k: env[k] for k in ("BLAVE_COLLECT_JOB", "BLAVE_COLLECT_SLOT", "BLAVE_COLLECT_TRY") if k in env}
    os.environ.update(keep)
    try: C.run(i, trig)
    finally:
        for k in keep: os.environ.pop(k)
    return Proc()
cl._collect_spawn = spawn
def manual(i="ud_aaaaaaaa"):
    os.environ["BLAVE_COLLECT_JOB"] = i
    try: return C.run(i, "now")
    finally: os.environ.pop("BLAVE_COLLECT_JOB")
def restart():
    for x in ("_collect_next", "_collect_seen", "_collect_retry", "_collect_slot"):
        if hasattr(cl, x): getattr(cl, x).clear()
    del cl._collect_queue[:]
def tick():
    cl._fire_due_collects()
    while cl._collect_worker_on: time.sleep(0.0005)
def go(a, b, step=60):
    NOW[0] = T(a) if isinstance(a, str) else a; end = T(b) if isinstance(b, str) else b
    while NOW[0] <= end: tick(); NOW[0] += step
def runs(i="ud_aaaaaaaa"):
    p = WS / "userdata" / i / "runs.jsonl"; return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
def newest(i="ud_aaaaaaaa"): return max(r["date"] for r in U.read_rows(i))
def setup(freq="tdays", cron="0 15 * * 1-5", hist=10, day="12-29", lag=0, tw=True, i="ud_aaaaaaaa", cov=wk, script=SCRIPT, extra_runs=()):
    """hist＝之前真的抓到幾天（一天一列，lag 天後抓到）。"""
    restart(); d = WS / "userdata" / i; d.mkdir(parents=True, exist_ok=True)
    for f in d.iterdir(): f.unlink()
    (d / "meta.json").write_text(json.dumps({"id": i, "name": "t", "freq": freq, "kind": "script", "tz": "Asia/Taipei", "fields": [{"key": "v", "label": "v"}], "created_at": "2026-06-01T00:00:00+08:00"}))
    (d / "collect.py").write_bytes(script)
    (d / "job.json").write_text(json.dumps({"v": 1, "enabled": True, "schedule": {"cron": cron, "human": "x", "tz": "Asia/Taipei", **({"tw_days": True} if tw else {})}, "domains": ["x.example.com"],
                                            "keys": {}, "history": {"rule": "next_day", "publish": None}, "script_sha256": hashlib.sha256(script).hexdigest(), "confirmed_at": "2026-06-01T00:00:00+08:00", "updated_at": "2026-06-01T00:00:00+08:00"}))
    x, rows, k = date.fromisoformat(Y(day)), [], 0
    while len(rows) < hist:
        k += 1; q = x - TD(k)
        if cov(q) and k > lag: rows.append(q)
    rows = [{"date": str(q), "values": {"v": float(q.toordinal())}, "known_at": f"{q + TD(lag)}T15:00:10+08:00", "seq": n + 1, "src": "script", "assumed": False, "forced": False, "turn": None, "sid": None} for n, q in enumerate(sorted(rows))]
    (d / "rows.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (d / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ([{"started_at": int(T(day + "T15:00:05")) - 86400, "finished_at": int(T(day + "T15:00:09")) - 86400, "trigger": "sched", "status": "ok", "rows": 9, "added": 1, "revised": 0, "dropped": 0, "err": ""}] + list(extra_runs))))
    RAN.clear(); SEEN.clear(); HOOK[0] = None
def edit(i="ud_aaaaaaaa", **kv):
    p = WS / "userdata" / i / "job.json"; j = json.loads(p.read_text()); j.update(kv); p.write_text(json.dumps(j))
def hm(): return [r[0][3:] for r in RAN]
def pub(**late):
    """late: {"1229": "12-29T17:10"} 那天改在別的時刻公布。"""
    def f(d):
        v = late.get("d" + d.strftime("%m%d"), 0); return None if v is None else T(v) if v else datetime(d.year, d.month, d.day, 14, 55, tzinfo=TPE).timestamp()
    return f

fails, total = [], 0
def case(name, fn):
    global total
    if ONLY and ONLY not in name: return
    total += 1; CLOSED.clear()
    try: r = fn(); ok = r is True
    except Exception as e: r, ok = f"{type(e).__name__}: {e}", False
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"   → {r!r} {RAN[:9]}"))
    if not ok: fails.append(name)

if NEW_LIB and NEW_RT:
    LATE = dict(d1229="12-29T17:10")
    # ── 還沒公布 ──
    def a():
        setup(); SITE[0] = Site(pub(**LATE)); go("12-29T14:58", "12-29T23:59"); r = runs()
        return hm() == ["15:00", "15:15", "15:45", "16:45", "17:45"] and newest() == "2026-12-29" and len(r) == 2 and r[-1]["status"] == "ok" and r[-1]["tries"] == 4 and "next_at" not in r[-1] and "why" not in r[-1] or (hm(), r[-1])
    case("晚兩小時公布：15 分、30 分、之後每小時再抓，抓到就停；一格一筆", a)
    def a():
        setup(); SITE[0] = Site(pub(**LATE)); go("12-29T14:58", "12-29T23:59")
        x = [r for r in U.read_rows("ud_aaaaaaaa") if r["date"] == "2026-12-29"]
        return len(x) == 1 and x[0]["known_at"] == "2026-12-29T17:45:00+08:00" and x[0]["assumed"] is False or x
    case("known_at 是真的抓到的那個時刻，不回填成 15:00", a)
    def a():
        setup(); SITE[0] = Site(); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00"] and "why" not in runs()[-1] or hm()
    case("準時公布：只抓一次", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T23:59"); r = runs()[-1]
        return len(RAN) == 8 and r["why"] == "late" and r["status"] == "ok" and "next_at" not in r and len(runs()) == 2 or (hm(), r)
    case("整天沒公布：連第一次最多 8 次，然後今天就停", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None, d1230=None, d1231=None)); go("12-29T14:58", "12-31T23:59"); x = [sum(r[0][:2] == d for r in RAN) for d in ("29", "30", "31")]; setup(cron="0 9 * * 1-5"); go("12-29T09:00", "12-30T23:59"); return x == [8, 2, 2] and sum(r[0][:2] == "30" for r in RAN) == 2 or (x, RAN)
    case("前一天放棄過：之後每天只多試一次", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None, d1230="12-30T14:55", d1231=None)); go("12-29T14:58", "12-31T23:59"); return [sum(r[0][:2] == d for r in RAN) for d in ("29", "30", "31")] == [8, 1, 8] or RAN
    case("隔天正常之後，又恢復完整的次數", a)
    def a():
        setup(cron="0 9,15 * * 1-5"); SITE[0] = Site(pub(d1229=None, d1230=None)); go("12-29T08:58", "12-30T23:59"); x = [sum(r[0][:2] == d for r in RAN) for d in ("29", "30")]; return x == [9, 3] or RAN
    case("一天兩次、前一天放棄過：早上那格不會讓它忘記，最後一格只多試一次", a)
    def a():
        setup(cron="0 20 * * 1-5"); SITE[0] = Site(pub(d1229=None)); go("12-29T19:58", "12-30T03:00"); x = [r[0] for r in RAN if r[2]]; return x == ["29 " + t for t in ("20:00", "20:15", "20:45", "21:45", "22:45", "23:45")] and "next_at" not in runs()[-1] or RAN
    case("不跨台北午夜", a)
    def a():
        setup(cron="0 9,15 * * 1-5"); SITE[0] = Site(); go("12-29T08:58", "12-29T23:59"); return hm() == ["09:00", "15:00"] and all("tries" not in r for r in runs()[:2]) and runs()[1]["slot"] == int(T("12-29T09:00")) or (hm(), runs())
    case("當天後面還有一格：這格不重試（早上本來就還沒有，不算晚）", a)
    def a():
        setup(); SITE[0] = Site(pub(**LATE), empty_until=lambda d: str(d) == "2026-12-29"); go("12-29T14:58", "12-29T23:59")
        return hm()[-1] == "17:45" and runs()[-1]["status"] == "ok" and len(runs()) == 2 or (hm(), runs()[-1])
    case("公布前網站回空的：一樣再試，抓到後那一筆變成 ok", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: (404, {}) if n < T("12-29T15:30") else None); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00", "15:15", "15:45"] or hm()
    case("當天的檔還沒有（404）：當成還沒公布", a)

    # ── 該有哪一天 ──
    for n, want in ((0, 1), (4, 1), (5, 8), (9, 8), (10, 8)):
        def a(n=n, want=want):
            setup(hist=n); SITE[0] = Site(pub(d1229=None), cov=lambda d: wk(d) and str(d) >= ("2026-12-29" if not n else "2026-12-01")); 
            go("12-29T14:58", "12-29T23:59"); return len(RAN) == want or len(RAN)
        case(f"真的抓到過 {n} 天：{'不判斷、不重試' if want == 1 else '會重試'}", a)
    def a():
        setup(hist=10); p = WS / "userdata/ud_aaaaaaaa/rows.jsonl"; p.write_text(p.read_text().replace('"assumed": false', '"assumed": true')); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T23:59"); return len(RAN) == 1 or len(RAN)
    case("剛啟用、一次補進來的舊資料不算數：不判斷", a)
    def a():
        t1 = lambda d: T(f"{d + TD(3 if d.weekday() == 4 else 1):%m-%d}T08:00"); setup(lag=0)
        rows = [r for r in U.read_rows("ud_aaaaaaaa")][:-1]
        for r in rows: x = date.fromisoformat(r["date"]); r["known_at"] = f"{x + TD(3 if x.weekday() == 4 else 1)}T15:00:10+08:00"
        (WS / "userdata/ud_aaaaaaaa/rows.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows)); SITE[0] = Site(t1); go("12-29T14:58", "12-30T23:59"); return len(RAN) == 2 or RAN
    case("本來就是隔天才公布（T+1）：不會每天白等", a)
    def a():
        setup(freq="daily", cron="0 15 * * *", tw=False); SITE[0] = Site(); go("12-29T14:58", "12-30T00:01"); RAN.clear(); setup(freq="daily", cron="0 15 * * *", tw=False, day="12-26"); go("12-26T14:58", "12-27T23:59"); return len(RAN) == 2 or RAN
    case("標成每天、其實週末不更新：週末不等", a)
    def a():
        CLOSED.update({date(2026, 12, 28), date(2026, 12, 29)}); setup(); (WS / "userdata/.tw_closed.json").write_text(json.dumps({"years": [2026], "closed": ["2026-12-28", "2026-12-29"]})); SITE[0] = Site(); go("12-29T14:58", "12-29T23:59")
        n = len(runs()); (WS / "userdata/.tw_closed.json").unlink(); return hm() == ["15:00"] and n == 1 or (hm(), n)
    case("行事曆已知休市、前一天也休市：跳過、不留紀錄、不重試", a)
    # 休市的第一天照跑：隔天早上才抓前一天的腳本，只有這一次機會拿到封關那天
    LNY = {date(2027, 2, d) for d in (2, 3, 4, 5, 8, 9, 10)}       # 2027 年 2/1 封關、2/11 開紅盤
    class Pages(Site):
        """一天一頁、只問最近 5 個平日。"""
        def body(s):
            t = datetime.fromtimestamp(NOW[0], TPE).date(); ds = [t - TD(k) for k in range(9) if (t - TD(k)).weekday() < 5][:5]
            return "\n".join(f"{d},{d.toordinal()}" for d in ds if s.cov(d) and s.pub(d) <= NOW[0])
    morning = lambda d: T(f"{d + TD(1)}T06:00")                     # 隔天早上才公布
    def shut(days, known=None):
        CLOSED.update(days); (WS / "userdata").mkdir(exist_ok=True); (WS / "userdata/.tw_closed.json").write_text(json.dumps({"years": [2026, 2027], "closed": sorted(map(str, days if known is None else known))}))
    on = lambda: [f"{datetime.fromtimestamp(r['started_at'], TPE):%m-%d %H:%M}" for r in runs()[1:]]
    def a():
        shut(LNY); setup(cron="0 8 * * 1-5", day="2027-02-01", lag=1); SITE[0] = Pages(morning); go("2027-02-01T07:58", "2027-02-12T09:00")
        got = {r["date"] for r in U.read_rows("ud_aaaaaaaa")}
        return on() == ["02-01 08:00", "02-02 08:00", "02-11 08:00", "02-12 08:00"] and {"2027-01-29", "2027-02-01", "2027-02-11"} <= got and len(RAN) == 10 or (on(), sorted(got)[-4:], RAN)
    case("春節：封關隔天照跑，封關那天的數字不會少；連假其他天跳過，開盤那天不會為它再試", a)
    def a():
        shut(LNY); setup(day="2027-02-01"); SITE[0] = Site(); go("2027-02-01T14:58", "2027-02-10T23:59"); x = on(), len(RAN)
        setup(day="2027-02-01"); SITE[0] = Site(at=lambda n: "down" if n > T("2027-02-02T00:00") else None); go("2027-02-01T14:58", "2027-02-02T23:59"); y = hm() if runs()[-1]["status"] == "failed" else runs()[-1]
        return x == (["02-01 15:00", "02-02 15:00"], 8) and y == ["15:00", "15:00", "15:05", "15:20", "16:05"] or (x, y)
    case("春節：當天就抓到的，封關隔天只多跑一次、不等新的一列；那天連不上才再試", a)
    def a():
        out = []
        for last, shut_days, end, want in (("2027-02-05", {date(2027, 2, d) for d in (8, 9, 10, 11, 12)}, "2027-02-15", ["02-05 08:00", "02-08 08:00", "02-15 08:00"]),
                                           ("2027-03-05", {date(2027, 3, 8)}, "2027-03-09", ["03-05 08:00", "03-08 08:00", "03-09 08:00"])):
            CLOSED.clear(); shut(shut_days); setup(cron="0 8 * * 1-5", day=last, lag=1); SITE[0] = Pages(lambda d: T(f"{d + TD(3 if d.weekday() == 4 else 1)}T06:00")); go(last + "T07:58", end + "T09:00")
            out.append(on() == want and last in {r["date"] for r in U.read_rows("ud_aaaaaaaa")} and len(RAN) == sum((date.fromisoformat(last) + TD(k)).weekday() < 5 for k in range((date.fromisoformat(end) - date.fromisoformat(last)).days + 1)) or (on(), RAN))
        return out == [True, True] or out
    case("週五封關、週一起休：週一照跑、週二起跳過，週五那列不會少；只休週一一天也照跑一次", a)
    st = lambda: [r["status"] + ("（休市）" if r.get("shut") else "") for r in runs()[1:]]
    class Today(Site):
        def body(s): t = datetime.fromtimestamp(NOW[0], TPE).date(); return f"{t},{t.toordinal()}" if s.cov(t) else ""
    def a():
        shut(LNY); setup(day="2027-02-01"); SITE[0] = Today(); go("2027-02-01T14:58", "2027-02-11T23:59"); x = st(), len(RAN)
        setup(day="2027-02-01"); SITE[0] = Today(cov=lambda d: wk(d) and d.day != 1); go("2027-02-01T14:58", "2027-02-11T14:58"); y = st()
        return (x, y) == ((["ok", "empty（休市）", "ok"], 9), ["empty", "empty（休市）"]) or (x, y, RAN)
    case("春節：只問今天的腳本，封關隔天抓空的那一格記成休市", a)
    def a():
        out = []
        for start in ("08:00", "08:30"):          # 08:30：當天才打開
            shut(LNY); setup(cron="0 8 * * 1-5", day="2027-02-02", lag=1); p = WS / "userdata/ud_aaaaaaaa/rows.jsonl"; p.write_text("".join(l + "\n" for l in p.read_text().splitlines() if "2027-02-01" not in l))
            SITE[0] = Pages(lambda d: T("2027-02-02T08:40") if d == date(2027, 2, 1) else morning(d)); go(f"2027-02-02T{start}", "2027-02-02T23:59"); x = hm(), runs()[-1]["status"]; RAN.clear(); go("2027-02-03T07:58", "2027-02-11T23:59")
            out.append((x, "2027-02-01" in {r["date"] for r in U.read_rows("ud_aaaaaaaa")}, [r[0] for r in RAN][-1], len(RAN)))
        return out == [((["08:00", "08:15", "08:45"], "ok"), True, "11 08:00", 7), ((["08:30", "08:45"], "ok"), True, "11 08:00", 7)] or out
    case("春節：封關那天的數字晚 40 分鐘才出：封關隔天照平常再試，補得到，開盤那天只抓一次", a)
    def a():
        class Page(Site):
            """只問昨天那一頁。"""
            def body(s): d = datetime.fromtimestamp(NOW[0], TPE).date() - TD(1); return f"{d},{d.toordinal()}" if s.cov(d) and s.pub(d) <= NOW[0] else ""
        out = []
        for at in ("2027-02-02T08:40", "2027-02-20T00:00"):
            shut(LNY); setup(cron="0 8 * * 1-5", day="2027-02-01", lag=1); SITE[0] = Page(lambda d: T(at) if d == date(2027, 2, 1) else morning(d)); NOW[0] = T("2027-02-02T07:58"); tick(); RAN.clear(); go("2027-02-02T07:59", "2027-02-02T08:01"); w = runs()[-1]; go("2027-02-02T08:02", "2027-02-02T23:59")
            out.append((w["status"], "next_at" in w, len(RAN), st()[1:]))
        return out == [("empty", True, 3, ["ok（休市）"]), ("empty", True, 8, ["empty（休市）"])] or out
    case("春節：封關隔天抓空、還會再試：抓到變 ok，試到最後還是空的仍是休市那格", a)
    def a():
        class Page(Site):
            def body(s): return ""
        def opens(times, gap, first, before):
            for k in range(times): restart(); go(T(first) + k * gap * 60, T(first) + (k + 1) * gap * 60 - 60)
            return len(RAN) - before
        shut(LNY); setup(day="2027-02-01"); SITE[0] = Today(); go("2027-02-01T14:58", "2027-02-01T15:02"); x = opens(20, 25, "2027-02-02T15:00", len(RAN)); RAN.clear(); x2 = opens(20, 25, "2027-02-03T15:00", 0)
        setup(cron="0 8 * * 1-5", day="2027-02-01", lag=1); SITE[0] = Page(); y = opens(20, 30, "2027-02-02T08:00", 0)
        setup(cron="0 8 * * 1-5", day="2027-02-01", lag=1); z = opens(6, 120, "2027-02-02T08:00", 0)
        return (x, x2, y, z) == (1, 1, 3, 5) or (x, x2, y, z)
    case("春節：休市那天一直重開，不會每次都再抓", a)
    def a():
        shut(LNY); setup(day="2027-02-02"); SITE[0] = Site(); go("2027-02-04T16:00", "2027-02-04T23:59"); x = len(RAN), runs()[-1]["status"]
        setup(cron="0 9,15 * * 1-5", day="2027-02-02"); SITE[0] = Today(); go("2027-02-02T08:58", "2027-02-02T23:59"); return (x, len(RAN), st()) == ((1, "ok"), 2, ["empty（休市）"] * 2) or (x, RAN, runs())
    case("春節中間才打開：補抓一次、不等新的一列；一天兩格的，封關隔天空的兩格都記成休市", a)
    def a():
        setup(day="12-25"); SITE[0] = Today(); go("12-25T14:50", "12-25T14:58"); NOW[0] = T("12-26T10:00"); tick(); return st() == ["empty"] or runs()
    case("週五有開市但睡過、週六醒來抓空：照平常的一格記", a)
    def a():
        shut({date(2027, 1, 1)}, known=[]); setup(day="2027-01-01"); SITE[0] = Site(); go("2027-01-01T14:58", "2027-01-01T23:59"); return len(RAN) == 1 and runs()[-1]["status"] == "ok" or RAN
    case("元旦：休市檔還停在去年，也不會整天等", a)
    def a():
        shut(LNY); setup(day="2027-02-02"); SITE[0] = Site(); NOW[0] = T("2027-02-02T15:00"); os.environ["BLAVE_COLLECT_JOB"] = "ud_aaaaaaaa"
        try: r = C.run("ud_aaaaaaaa", "sched")
        finally: os.environ.pop("BLAVE_COLLECT_JOB")
        return r == {"skipped": "market_closed"} or r
    case("舊 runtime（沒說是哪一格）：封關隔天照舊跳過", a)
    if (WS / "userdata/.tw_closed.json").exists(): (WS / "userdata/.tw_closed.json").unlink()
    def a():
        CLOSED.add(date(2026, 12, 29)); td = C.tw_trading_day; C.tw_trading_day = lambda d: d.weekday() < 5; setup(); SITE[0] = Site(); go("12-29T14:58", "12-30T23:59"); C.tw_trading_day = td; CLOSED.clear()
        return [sum(r[0][:2] == d for r in RAN) for d in ("29", "30")] == [8, 1] and runs()[1]["status"] == "ok" or RAN
    case("颱風假、行事曆還沒寫到：最多白抓 7 次，隔天照常，不變紅", a)
    def a():
        setup(); s = SITE[0] = Site(pub(**LATE)); s.val[date(2026, 12, 28)] = 5; go("12-29T14:58", "12-29T23:59"); return hm()[-1] == "17:45" and runs()[-1]["revised"] == 1 and runs()[-1]["added"] == 1 or (hm(), runs()[-1])
    case("只有舊值被修正、今天那列沒來：照樣算還沒公布；一筆裡新增與修正都加總", a)
    def a():
        setup(freq="weekly", cron="0 15 * * 2", tw=False); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T23:59"); x = len(RAN); setup(freq="none", cron="0 15 * * *", tw=False); go("12-29T14:58", "12-29T23:59"); return (x, len(RAN)) == (1, 1) or (x, len(RAN))
    case("每週、不定期：不判斷晚不晚", a)
    def a():
        setup(freq="weekly", cron="0 15 * * 2", tw=False); SITE[0] = Site(at=lambda n: "down"); go("12-29T14:58", "12-29T23:59"); x = len(RAN); setup(hist=0); SITE[0] = Site(at=lambda n: "down"); go("12-29T14:58", "12-29T23:59"); return (x, len(RAN)) == (4, 4) or (x, len(RAN))
    case("抓失敗的重試不看頻率、天數：每週的、剛啟用的也試 3 次", a)
    def a():
        ds = [date(2026, 12, x) for x in (14, 15, 16, 17, 18, 21, 22, 23, 24, 25)]; nxt = lambda d: d + TD(3 if d.weekday() == 4 else 1)
        f = lambda slow: C.due_day([{"date": str(d), "seq": n, "assumed": False, "known_at": f"{nxt(d) if n >= 10 - slow else d}T15:00:00+08:00"} for n, d in enumerate(ds)], "tdays", date(2026, 12, 29))
        return [str(f(k))[8:] for k in (0, 5, 6, 10)] == ["29", "29", "28", "28"] or [f(k) for k in (0, 5, 6, 10)]
    case("來源改成隔天公布：最近 10 次過半變慢之後就不再等", a)

    # ── 抓失敗、被擋 ──
    def a():
        setup(); SITE[0] = Site(at=lambda n: "down"); go("12-29T14:58", "12-29T23:59"); r = runs(); return hm() == ["15:00", "15:05", "15:20", "16:05"] and len(r) == 2 and r[-1]["status"] == "failed" or (hm(), len(r))
    case("連不上：5、15、45 分鐘各再試一次；三次重試仍是一筆失敗", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: (502, {}) if n < T("12-29T15:10") else None); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00", "15:05", "15:20"] and runs()[-1]["status"] == "ok" or hm()
    case("網站 5xx：恢復後抓到就停", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: "BROKEN" if n < T("12-29T15:10") else None); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00", "15:05", "15:20"] or hm()
    case("回維護頁、解析失敗：再試", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: (403, {})); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00"] or hm()
    case("403：今天不再試", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: (429, {})); go("12-29T14:58", "12-29T23:59"); x = hm(); setup(); SITE[0] = Site(at=lambda n: (429, {"retry-after": "7200"}) if n < T("12-29T16:00") else None); go("12-29T14:58", "12-29T23:59")
        return (x, hm()) == (["15:00", "16:00"], ["15:00", "17:00"]) or (x, hm())
    case("429：沒寫多久就一小時、寫了就照等，只多試一次", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: (429, {"retry-after": "86400"})); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00"] and C._retry_after("Tue, 29 Dec 2026 08:00:00 GMT", int(T("12-29T15:00"))) == 3600 and C._retry_after("soon") is None or hm()
    case("429 要等到明天：今天不試；Retry-After 寫日期也看得懂", a)
    def a():
        setup(); SITE[0] = Site(pub(**LATE), at=lambda n: [None, (429, {"retry-after": "5400"})]); go("12-29T14:58", "12-29T23:59"); x = hm(); setup(); SITE[0] = Site(pub(**LATE), at=lambda n: [None, (403, {})]); go("12-29T14:58", "12-29T23:59")
        return (x, hm()) == (["15:00", "16:30"], ["15:00"]) or (x, hm())
    case("兩個請求只有一個被擋、另一個回舊資料：照被擋處理，不當成還沒公布", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: [None, (503, {"retry-after": "60"})]); go("12-29T14:58", "12-29T15:02"); return all(set(r) == {"status", "text", "error"} for r in SEEN[0]) or SEEN[0]
    case("Retry-After 不交給腳本", a)
    def a():
        setup(); SITE[0] = Site(pub(**LATE), at=lambda n: "down" if T("12-29T15:40") < n < T("12-29T16:00") else None); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00", "15:15", "15:45", "16:45", "17:45"] and runs()[-1]["status"] == "ok" or hm()
    case("等的途中網站斷一次：不把前面成功的那筆改成失敗，照原本的節奏等", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None), at=lambda n: "down" if n > T("12-29T15:40") else None); go("12-29T14:58", "12-29T23:59"); return runs()[-1]["status"] == "ok" and len(runs()) == 2 or runs()[-1]
    case("一格裡先成功後失敗：那一格仍是 ok", a)
    def a():
        setup(); edit(script_sha256="0" * 64); SITE[0] = Site(); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00"] and runs()[-1]["status"] == "changed" or hm()
    case("腳本跟確認過的不同：不重試", a)
    def a():
        s = SCRIPT.replace(b"return [{\"method\"", b"return 1 / 0 or [{\"method\""); setup(script=s); SITE[0] = Site(); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00"] or hm()
    case("腳本自己壞（還沒連網就錯）：不重試", a)

    # ── 時間與次數由 runtime 把關 ──
    def says(**kv):
        def h(i, trig, env):
            p = WS / "userdata" / i / "runs.jsonl"; s = env.get("BLAVE_COLLECT_SLOT")
            p.write_text(p.read_text() + json.dumps({"started_at": int(NOW[0]), "finished_at": int(NOW[0]), "trigger": "sched", "status": "ok", "slot": int(s), "tries": int(env.get("BLAVE_COLLECT_TRY") or 0), **{k: v() if callable(v) else v for k, v in kv.items()}}) + "\n"); return True
        return h
    def a():
        setup(); HOOK[0] = says(next_at=lambda: int(NOW[0]) + 1); go("12-29T14:58", "12-30T14:00"); return len(RAN) == 8 and [r[2] for r in RAN] == [str(n) for n in range(8)] or RAN
    case("紀錄檔寫一直要再試：最多 7 次，不會更多", a)
    def a():
        setup(); HOOK[0] = says(next_at=lambda: int(NOW[0]) - 99999); go("12-29T14:58", "12-29T23:59", step=20); t = [int(x[:2]) * 60 + int(x[3:]) for x in hm()]; return min(b - a for a, b in zip(t, t[1:])) >= 4 or hm()
    case("紀錄檔寫馬上再試：每次至少隔 4 分鐘", a)
    def a():
        setup(); HOOK[0] = says(next_at=int(T("12-30T03:00"))); go("12-29T14:58", "12-30T14:00"); x = len(RAN); setup(); HOOK[0] = says(next_at="x"); go("12-29T14:58", "12-29T23:59"); y = len(RAN); setup(); HOOK[0] = says(next_at=lambda: int(NOW[0]) + 60, slot=1); go("12-29T14:58", "12-29T23:59"); return (x, y, len(RAN)) == (1, 1, 1) or (x, y, len(RAN))
    case("紀錄檔寫明天、寫亂碼、寫別格的：不理", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T15:05"); HOOK[0] = lambda *x: True; go("12-29T15:06", "12-29T23:59"); return hm() == ["15:00", "15:15"] or hm()
    case("那次執行沒留紀錄（被砍、搶不到鎖）：不會每分鐘重跑", a)

    def a():
        s = int(T("12-29T15:00")); setup(extra_runs=[{"slot": s, "status": ["x"], "tries": "y", "why": 3, "next_at": {}, "added": "z", "started_at": s - 9}, {"slot": s - 86400, "why": ["late"]}]); (WS / "userdata/ud_aaaaaaaa/runs.jsonl").open("a").write("null\n[1]\n{bad\n")
        SITE[0] = Site(pub(**LATE)); cl._collect_seen.add("ud_aaaaaaaa"); go("12-29T14:59", "12-29T23:59")
        r = json.loads((WS / "userdata/ud_aaaaaaaa/runs.jsonl").read_text().splitlines()[-1]); return hm() == ["15:00"] and r["status"] == "ok" and r["started_at"] == s and "next_at" not in r or (hm(), r)
    case("紀錄檔有看不懂的行：照跑、照記一筆，只是不重試", a)
    def a():
        setup(cron="0 * * * *", freq="daily", tw=False); (WS / "userdata/ud_aaaaaaaa/runs.jsonl").write_text(json.dumps({"started_at": 1}) + "\n"); rr = cl._report_runner_mod(); real, k = rr.cron_next, [0]
        def count(*x): k[0] += 1; return real(*x)
        rr.cron_next = count; SITE[0] = Site()
        try: NOW[0] = T("12-29T14:30"); tick()
        finally: rr.cron_next = real
        return len(RAN) == 1 and k[0] < 250 or (len(RAN), k[0])
    case("紀錄檔寫 1970 年：不會一格一格走 56 年，卡住排程", a)
    def a():
        setup(); real = U._zone; import zoneinfo; z = zoneinfo.ZoneInfo
        def none(*x): raise zoneinfo.ZoneInfoNotFoundError("no tzdata")
        zoneinfo.ZoneInfo = none; SITE[0] = Site(pub(**LATE))
        try: HOOK[0] = None; NOW[0] = T("12-29T15:00"); os.environ.update({"BLAVE_COLLECT_JOB": "ud_aaaaaaaa", "BLAVE_COLLECT_SLOT": str(int(NOW[0])), "BLAVE_COLLECT_TRY": "0"}); C.run("ud_aaaaaaaa", "sched")
        finally:
            zoneinfo.ZoneInfo = z; [os.environ.pop(x, None) for x in ("BLAVE_COLLECT_JOB", "BLAVE_COLLECT_SLOT", "BLAVE_COLLECT_TRY")]
        return runs()[-1].get("next_at") == int(T("12-29T15:15")) or runs()[-1]
    case("Windows 沒有時區資料庫：照台北算", a)

    # ── 第 1 輪稽核補的 ──
    def days(cron, at, a="12-14", b="12-31", hist=lambda: None):
        """每天抓幾次。at＝(時,分) 固定在這個時刻公布。"""
        setup(cron=cron, day=a); hist(); SITE[0] = Site(lambda d: datetime(d.year, d.month, d.day, *at, tzinfo=TPE).timestamp()); go(a + "T07:58", b + "T23:59")
        return [sum(r[0][:2] == f"{d:02d}" for r in RAN) for d in range(int(a[3:]), int(b[3:]) + 1) if date(2026, 12, d).weekday() < 5]
    def evening():
        p = WS / "userdata/ud_aaaaaaaa/rows.jsonl"; p.write_text(p.read_text().replace("T15:00:10", "T20:00:10"))
    for name, cron, at, h in (("15:00 改到 17:00", "0 15 * * 1-5", (17, 0), lambda: None), ("15:00 改到 20:40", "0 15 * * 1-5", (20, 40), lambda: None),
                              ("排 09:00、14:30 才出，之前都晚上才開電腦", "0 9 * * 1-5", (14, 30), evening), ("排 09:30、14:50 才出", "30 9 * * 1-5", (14, 50), evening), ("排 08:00、13:30 才出", "0 8 * * 1-5", (13, 30), evening)):
        def a(cron=cron, at=at, h=h): x = days(cron, at, hist=h); return len(x) == 14 and x[0] > 4 and max(x[1:]) <= 5 and newest() == "2026-12-31" or x
        case(f"公布時間往後改（{name}）：第二天起每天最多 5 次", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229="12-29T20:40", d1230="12-30T15:10")); go("12-29T14:58", "12-30T23:59"); return hm()[-2:] == ["15:00", "15:15"] or RAN
    case("只晚一天：隔天的第一次重試仍是 15 分鐘後，不會晚拿到", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229="12-29T20:40", d1230=None)); go("12-29T14:58", "12-30T23:59"); x = hm()[8:]; return x[:5] == ["15:00", "15:15", "17:53", "20:30", "21:30"] or RAN
    case("昨天 20:45 才抓到：今天 15:15 沒有，中間 17:53 看一次，再等到 20:30", a)
    for how, late, close in (("來源晚到 20:40", "12-03T20:40", None), ("來源準時、電腦 15:05 闔上到 21:00", None, ("12-03T15:05", "12-03T21:00"))):
        def a(late=late, close=close):
            setup(day="12-02"); SITE[0] = Site(lambda d: T(late) if late and d.day == 3 else datetime(d.year, d.month, d.day, 15, 40, tzinfo=TPE).timestamp())
            go("12-02T14:58", close[0] if close else "12-14T23:59")
            if close: go(close[1], "12-14T23:59")
            last = {}
            for t, _g, _n in RAN: last[t[:2]] = t[3:]
            got = [last[f"{d:02d}"] for d in (2, 3, 4, 7, 8, 9, 10, 11, 14)]         # 12-04 起是晚拿到之後的第 1、2、3… 個交易日
            return got[0] == "15:45" and got[1] >= "20:40" and max(got[4:]) <= "16:00" or got
        case(f"只晚拿到一天（{how}）：第三個交易日起回到平常的時間", a)
    def a():
        out = []
        for cron, a0, early in (("0 * * * *", "12-29T21:58", ["22:00", "23:00", "23:05"]), ("0 9,15 * * *", "12-29T08:58", ["09:00", "15:00", "15:05"])):
            setup(cron=cron, freq="daily", tw=False, cov=lambda d: True); (WS / "userdata/ud_aaaaaaaa/runs.jsonl").write_text(json.dumps({"started_at": int(T(a0)) - 60, "finished_at": int(T(a0)) - 50, "trigger": "sched", "status": "ok"}) + "\n")
            down = T("12-29T" + early[1]); SITE[0] = Site(lambda d: datetime(d.year, d.month, d.day, tzinfo=TPE).timestamp(), at=lambda n: "down" if down <= n < down + 180 else None, cov=lambda d: True); go(a0, "12-29T23:59")
            out.append((hm(), early, runs()[-1]["status"], SITE[0].hits))
        return all(h == e and s == "ok" and k == 6 for h, e, s, k in out) or out
    case("今天早一點那格抓到過、最後一格斷線：照樣再試（每小時、一天兩次）", a)
    def a():
        out = []
        for at in ((403, {}), (400, {}), [None, (403, {})]):
            setup(); SITE[0] = Site(pub(d1229=None), at=lambda n: at if n > T("12-29T15:10") else None); go("12-29T14:58", "12-29T23:59"); r = runs()[-1]; out.append((hm(), r["status"], r.get("tries"), r.get("why"), "next_at" in r))
        return out == [(["15:00", "15:15"], "ok", 1, "late", False)] * 3 or out
    case("等的途中被 403、400 擋：不再試，紀錄仍寫著沒等到，埋點才不會算成救回", a)
    def a():
        s = int(T("12-28T09:00")); setup(extra_runs=[{"started_at": s, "finished_at": s + 11 * 3600, "trigger": "sched", "status": "ok", "slot": s, "tries": 5}]); SITE[0] = Site(pub(**LATE)); go("12-29T14:58", "12-29T23:59"); return hm()[-1] == "17:45" or hm()
    case("排程從 09:00 改成 15:00：上一格晚了 11 小時，加過去會過午夜，就不拿來用", a)
    def a():
        setup(); HOOK[0] = lambda i, t, e: (WS / "userdata" / i / "runs.jsonl").write_text(json.dumps({"slot": int(T("12-29T15:00")), "tries": 0, "next_at": int(T("12-29T15:15"))}) + "\n" + " " * 1100000) or True; go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00"] or hm()
    case("紀錄檔大過 1 MB：當沒有", a)
    def a():
        try: cl._collect_read("/dev/null" if os.name != "nt" else BASE)
        except (ValueError, OSError): return True
        return "照讀"
    case("不是一般檔（例如裝置檔）：不讀", a)
    def a():
        reads = []; real = cl._collect_answer; cl._collect_answer = lambda *x: (reads.append(cl._collect_lock.locked()), real(*x))[1]; setup(); SITE[0] = Site(pub(**LATE)); go("12-29T14:58", "12-29T15:20"); cl._collect_answer = real; return bool(reads) and not any(reads) and hm() == ["15:00", "15:15"] or (reads, hm())
    case("跑完讀紀錄檔時不拿著鎖", a)
    def a():
        CLOSED.add(date(2026, 12, 25)); setup(day="12-24"); s = SITE[0] = Site(); go("12-24T14:50", "12-24T14:58"); NOW[0] = T("12-28T10:00"); tick(); return newest() == "2026-12-24" and len(RAN) == 1 or (RAN, newest(), s.hits)
    case("週四睡、週五休市、週一 10:00 醒：照樣補抓", a)
    MIX = SCRIPT.replace(b't = responses', b't = "BROKEN" if responses[0]["status"] == 404 else responses')
    def a():
        setup(script=MIX); SITE[0] = Site(at=lambda n: [(404, {}), None] if n < T("12-29T17:10") else None); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00", "15:15", "15:45", "16:45", "17:45"] and runs()[-1]["status"] == "ok" or hm()
    case("一天一個網址：今天那頁 404、前幾天有、解析出錯：算還沒公布，照等", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: "down" if T("12-29T17:40") < n < T("12-29T18:00") else (404, {}) if n < T("12-29T18:30") else None); go("12-29T14:58", "12-29T23:59"); return hm()[-1] == "18:45" and runs()[-1]["status"] == "ok" or hm()
    case("每次都 404、中間斷線一次：照原節奏等到公布", a)
    def a():
        out = []
        for codes in ([(400, {}), (404, {})], (400, {}), (408, {})): setup(script=MIX); SITE[0] = Site(at=lambda n: codes); go("12-29T14:58", "12-29T23:59"); out.append(len(RAN))
        setup(hist=0, script=MIX); SITE[0] = Site(at=lambda n: [(404, {}), None]); go("12-29T14:58", "12-29T23:59"); out.append(len(RAN)); return out == [1, 1, 4, 1] or out
    case("其他 4xx：不試（408 是逾時，照抓失敗試）；剛啟用、判不出晚不晚時的 404：不試", a)
    def a():
        s = SCRIPT.replace(b'"url": "https://x.example.com/d"}', b'"url": "https://x.example.com/d", "params": {"k": "{{DATA_X_KEY}}"}}'); setup(script=s); edit(keys={"DATA_X_KEY": ["x.example.com"]}); SITE[0] = Site(); go("12-29T14:58", "12-29T23:59"); r = runs()[-1]
        return hm() == ["15:00"] and r.get("missing_keys") == ["DATA_X_KEY"] and "next_at" not in r or (hm(), r)
    case("缺金鑰：不試", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: (302, {"location": "https://evil.example.org/"})); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00"] and runs()[-1]["status"] == "blocked" or (hm(), runs()[-1])
    case("抓到一半被轉去沒確認的網域：不試", a)
    def a():
        setup(); real = C.cycle; C.cycle = lambda *x, **k: {"status": "timeout", "err": "x", "rows": {}, "dropped": 0, "log": [], "stderr": "", "missing": []}
        try: go("12-29T14:58", "12-29T23:59")
        finally: C.cycle = real
        x = hm(); setup(); ex, hs = os._exit, C.RUN_HARD_S; os._exit, C.RUN_HARD_S = (lambda c: None), 0.05
        C.cycle = lambda *x, **k: (time.sleep(0.3), {"status": "ok", "err": "", "rows": {}, "dropped": 0, "log": [], "stderr": "", "missing": []})[1]
        try: go("12-29T14:58", "12-29T15:01")
        finally: C.cycle, os._exit, C.RUN_HARD_S = real, ex, hs
        r = runs()[-1]; return x == ["15:00", "15:05", "15:20", "16:05"] and (r["status"], r.get("why"), r.get("tries"), r["next_at"]) == ("timeout", "fail", 0, int(T("12-29T15:05"))) or (x, r)
    case("整次超過時間（自己停的、被收掉的）：照抓失敗再試", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: (503, {"retry-after": "7200"}) if n < T("12-29T16:00") else None); go("12-29T14:58", "12-29T23:59"); return hm() == ["15:00", "17:00"] or hm()
    case("503 有寫多久後再來：照等", a)
    def a():
        C.random.random = lambda: 1.0; out = []
        try:
            for at in (None, "down", (429, {})): setup(); SITE[0] = Site(pub(d1229=None), at=lambda n: at); go("12-29T14:58", "12-29T16:15"); out.append(hm()[1])
        finally: C.random.random = lambda: 0.0
        return out == ["15:25", "15:08", "16:10"] or out
    case("隨機多加的分鐘：還沒公布最多 10、抓失敗最多 3、429 最多 10", a)
    def a():
        thu, fri, mon = date(2026, 12, 24), date(2026, 12, 25), date(2026, 12, 28); r = lambda d, k, n, **o: {"date": str(d), "seq": n, "assumed": False, "known_at": f"{k}T15:00:00+08:00", **o}
        same = [r(date(2026, 12, d), date(2026, 12, d), d) for d in (14, 15, 16, 17, 18, 21)]; fix = [r(date(2026, 12, d), date(2026, 12, d + 3), d + 50) for d in (14, 15, 16, 17, 18, 21)]
        nxt = [r(date(2026, 12, d), date(2026, 12, e), d) for d, e in ((16, 17), (17, 21), (21, 22), (22, 23), (23, 24))]     # 12-18 當休市
        return C._tdays(thu, mon, {fri}) == 1 and C.due_day(nxt, "tdays", mon, {fri, date(2026, 12, 18)}) == thu and C.due_day(same + fix, "tdays", date(2026, 12, 22)) == date(2026, 12, 22) or (C.due_day(nxt, "tdays", mon, {fri}), C.due_day(same + fix, "tdays", date(2026, 12, 22)))
    case("算平常慢幾天：扣掉休市日；看第一版的時間，不看修正那版", a)
    def a():
        setup(freq="weekly", cron="0 15 * * 2", tw=False); s = SITE[0] = Site(at=lambda n: "down" if n < T("12-29T15:02") else None); go("12-29T14:58", "12-29T15:02"); manual(); h = s.hits; go("12-29T15:03", "12-29T23:59"); return hm() == ["15:00", "15:05"] and s.hits == h and runs()[-1]["trigger"] == "now" or (hm(), s.hits, h)
    case("每週的：失敗後用戶自己抓到，後面那次不連網", a)
    def a():
        setup(day="12-30"); SITE[0] = Site(pub(d1229=None, d1230=None)); NOW[0] = T("12-30T00:05"); os.environ.update({"BLAVE_COLLECT_JOB": "ud_aaaaaaaa", "BLAVE_COLLECT_SLOT": str(int(T("12-29T23:50"))), "BLAVE_COLLECT_TRY": "0"})
        try: C.run("ud_aaaaaaaa", "sched")
        finally: [os.environ.pop(x, None) for x in ("BLAVE_COLLECT_JOB", "BLAVE_COLLECT_SLOT", "BLAVE_COLLECT_TRY")]
        return runs()[-1]["slot"] == int(T("12-29T23:50")) and "tries" not in runs()[-1] and "next_at" not in runs()[-1] or runs()[-1]
    case("排隊排過午夜：照跑，不接著試；紀錄照樣寫是哪一格", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T15:05"); cl._collect_worker_on = True; cl._collect_queue.append(("ud_aaaaaaaa", "sched")); NOW[0] = T("12-29T15:15"); cl._fire_due_collects(); q = len(cl._collect_queue); cl._collect_worker_on = False; del cl._collect_queue[:]; return q == 1 or q
    case("同一支已經在排隊：不重複排", a)
    def a():
        class Busy(Proc):
            def wait(s, timeout=None): return 3
        setup(); SITE[0] = Site(pub(**LATE)); real = cl._collect_spawn; busy = ["12-29T15:15"]
        def sp(i, t):
            if NOW[0] in [T(x) for x in busy]: RAN.append(("29 " + busy[0][6:], t, None)); return Busy()
            return real(i, t)
        cl._collect_spawn = sp
        try: go("12-29T14:58", "12-29T23:59"); x = hm(); busy[0] = "12-29T15:00"; setup(); go("12-29T14:58", "12-29T23:59")
        finally: cl._collect_spawn = real
        return x[:3] == ["15:00", "15:15", "15:19"] and x[-1] == "17:19" or (x, hm())
    case("用戶按〔現在跑一次〕剛好撞上：4 分鐘後再試，不會整天停掉", a)

    def a():
        setup(); p = WS / "userdata/ud_aaaaaaaa/rows.jsonl"; p.unlink(); p.mkdir(); SITE[0] = Site(at=lambda n: "down"); go("12-29T14:58", "12-29T23:59"); r = runs(); p.rmdir(); return len(r) == 2 and r[-1]["status"] == "failed" or (hm(), r[-1])
    case("資料檔讀不到、網站又連不上：照樣記一筆失敗", a)
    def a():
        s = int(T("12-29T15:00")); setup(extra_runs=[{"started_at": s, "finished_at": s + 4, "trigger": "sched", "status": "ok", "slot": s, "tries": 0, "next_at": "x"}]); SITE[0] = Site(); go("12-29T15:05", "12-29T15:10"); left = dict(cl._collect_retry); go("12-29T15:11", "12-30T15:01"); return [r[0] for r in RAN] == ["30 15:00"] and not left or (RAN, left)
    case("重開後讀到亂碼的下次時間：不試，隔天那格照跑", a)
    def a():
        setup(); SITE[0] = Site(); real = cl._collect_answer
        def boom(*x): raise RuntimeError("x")
        cl._collect_answer = boom; done = []
        try:
            NOW[0] = T("12-29T14:59"); cl._fire_due_collects(); NOW[0] = T("12-29T15:00"); cl._fire_due_collects(); [time.sleep(0.01) for _ in range(300) if cl._collect_worker_on]; done = cl._collect_worker_on
        finally: cl._collect_answer = real; cl._collect_worker_on = False
        return done is False or "收集從此停掉"
    case("看要不要再試時出錯：只是不試，之後的收集照跑", a)

    # ── 重開、睡醒、手動、改設定 ──
    def a():
        setup(); SITE[0] = Site(pub(**LATE)); go("12-29T14:58", "12-29T15:05"); NOW[0] = T("12-29T17:30"); tick(); tick(); return hm() == ["15:00", "17:30"] and newest() == "2026-12-29" or hm()
    case("睡到 17:30 才醒：馬上補試一次", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229="12-30T09:00")); go("12-29T14:58", "12-29T15:05"); go("12-30T09:30", "12-30T14:59"); return len(RAN) == 1 or RAN
    case("睡過午夜：那一格作廢，等今天的格子", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T15:05"); restart(); go("12-29T15:10", "12-29T23:59"); x = hm(); restart(); go("12-29T23:50", "12-29T23:58"); return x == ["15:00", "15:15"] and len(RAN) == 2 or (x, hm())
    case("重開 app：等中的那格照原時間再試一次就停；再重開也不再試", a)
    def a():
        setup(); SITE[0] = Site(pub(**LATE)); go("12-29T14:58", "12-29T15:05"); restart(); go("12-29T17:30", "12-29T18:00"); return hm() == ["15:00", "17:31"] and newest() == "2026-12-29" or hm()
    case("關掉、17:30 才再開：馬上補試一次", a)
    def a():
        setup(); SITE[0] = Site(pub(**LATE)); go("12-29T16:00", "12-29T23:59"); return [(r[0][3:], r[1]) for r in RAN] == [("16:00", "catchup"), ("16:15", "sched"), ("16:45", "sched"), ("17:45", "sched")] or RAN
    case("15:00 沒開著、16:00 才開：當天的補抓也會接著等", a)
    def a():
        setup(); SITE[0] = Site(pub(**LATE)); go("12-29T14:58", "12-29T17:15"); manual(); go("12-29T17:16", "12-29T23:59"); h = SITE[0].hits; return hm()[-1] == "17:45" and len(RAN) == 5 and runs()[-1]["trigger"] == "now" and h == 2 * 5 or (hm(), h)
    case("用戶自己按〔現在跑一次〕抓到了：後面那次不連網、不多一筆", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229="12-29T17:40")); go("12-29T14:58", "12-29T17:15"); manual(); go("12-29T17:16", "12-29T23:59"); return hm()[-1] == "17:45" and newest() == "2026-12-29" and runs()[-1]["trigger"] == "sched" or hm()
    case("自己按、還是沒有：原本排的照舊，不多算次數", a)
    for what, kv in (("暫停", {"enabled": False}), ("改時間", {"schedule": {"cron": "0 16 * * 1-5", "human": "x", "tz": "Asia/Taipei"}}), ("重新確認", {"updated_at": "2026-12-29T15:05:00+08:00"})):
        def a(kv=kv):
            setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T15:05"); edit(**kv); go("12-29T15:06", "12-29T15:29"); edit(enabled=True) if "enabled" in kv else None; go("12-29T15:30", "12-29T15:59"); return hm() == ["15:00"] or hm()
        case(f"{what}：等中的那格作廢", a)
    for what, off in (("暫停又繼續", {"enabled": False, "updated_at": "2026-12-29T15:06:00+08:00"}), ("重新確認", {})):
        def a(off=off):
            setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T15:05"); edit(**off); go("12-29T15:06", "12-29T15:07"); edit(enabled=True, updated_at="2026-12-29T15:08:00+08:00")
            restart(); go("12-29T15:08", "12-29T23:59"); return hm() == ["15:00"] or hm()
        case(f"等的時候{what}，同一天再重開 app：作廢的那次不撿回來", a)
    def a():
        setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-29T15:05"); edit(enabled=False, updated_at="2026-12-29T15:06:00+08:00"); restart(); go("12-29T15:07", "12-29T15:08")
        edit(enabled=True, updated_at="2026-12-29T15:09:00+08:00"); go("12-29T15:09", "12-29T23:59"); return hm() == ["15:00"] or hm()
    case("暫停著重開 app、再按繼續：作廢的那次不撿回來", a)
    for what, kv, then in (("改時間", {"schedule": {"cron": "0 18 * * 1-5", "human": "x", "tz": "Asia/Taipei"}}, ["18:00", "18:15"]), ("重新確認", {}, [])):
        def a(kv=kv, then=then):
            setup(); SITE[0] = Site(pub(d1229=None))
            def h(i, t, e): HOOK[0] = None; edit(updated_at="2026-12-29T15:00:00+08:00", **kv); cl._fire_due_collects()
            HOOK[0] = h; go("12-29T14:58", "12-29T18:20"); return hm() == ["15:00"] + then or hm()
        case(f"正在跑的時候{what}：跑完不再等", a)
    for what, kv, then in (("重新確認", {}, ["15:15", "15:45"]), ("改時間", {"schedule": {"cron": "0 18 * * 1-5", "human": "x", "tz": "Asia/Taipei"}}, [])):
        def a(kv=kv, then=then):
            setup(i="ud_bbbbbbbb"); setup(); SITE[0] = Site(pub(d1229=None)); ran = []
            def h(i, t, e):
                if not ran: edit("ud_aaaaaaaa" if i == "ud_bbbbbbbb" else "ud_bbbbbbbb", updated_at="2026-12-29T15:00:00+08:00", **kv)
                ran.append((i, f"{datetime.fromtimestamp(NOW[0], TPE):%H:%M}"))
            HOOK[0] = h; go("12-29T14:58", "12-29T16:00"); two = ran[1][0]; r = runs(two); mine = [t for i, t in ran if i == two]; import shutil; shutil.rmtree(WS / "userdata/ud_bbbbbbbb")
            return mine == ["15:00"] + then and any("tries" in x for x in r) == bool(then) or (ran, r)
        case(f"排隊時{what}：{'跑的是新的那份，照樣等' if not kv else '那次跑完不等'}", a)
    def a():
        setup(); setup(i="ud_bbbbbbbb", cron="16 15 * * 1-5"); SITE[0] = Site(pub(d1229=None)); order = []; HOOK[0] = lambda i, t, e: order.append(i); go("12-29T14:58", "12-29T15:02"); 
        cl._collect_retry["ud_aaaaaaaa"] = {"cron": "0 15 * * 1-5", "version": "2026-06-01T00:00:00+08:00", "slot": int(T("12-29T15:00")), "n": 1, "at": int(T("12-29T15:16"))}; order.clear(); go("12-29T15:03", "12-29T15:16"); import shutil; shutil.rmtree(WS / "userdata/ud_bbbbbbbb"); return order == ["ud_bbbbbbbb", "ud_aaaaaaaa"] or order
    case("同一分鐘：排定的先跑，重試排後面", a)

    # ── 週五睡過、週六醒 ──
    def a():
        setup(day="12-25"); SITE[0] = Site(); go("12-25T14:50", "12-25T14:58"); NOW[0] = T("12-26T10:00"); tick(); return [r[:2] for r in RAN] == [("26 10:00", "sched")] and newest() == "2026-12-25" and RAN[0][2] is None or (RAN, newest())
    case("週五 15:00 睡過、週六才醒：照週五判休不休市，補抓到週五那列；不接著重試", a)
    def a():
        CLOSED.update({date(2026, 12, 24), date(2026, 12, 25)}); setup(day="12-25"); SITE[0] = Site(); go("12-25T14:50", "12-25T14:58"); NOW[0] = T("12-26T10:00"); tick(); return len(runs()) == 1 or runs()
    case("週四、週五都休市：週六醒來照樣跳過", a)
    def a():
        CLOSED.add(date(2026, 12, 25)); setup(cron="0 8 * * 1-5", day="12-25", lag=1); SITE[0] = Pages(morning); go("12-25T07:50", "12-25T07:58"); NOW[0] = T("12-26T10:00"); tick(); return newest() == "2026-12-24" and len(RAN) == 1 and "next_at" not in runs()[-1] or (RAN, newest())
    case("只休週五一天、隔天早上才抓前一天的：週六醒來補抓到週四那列", a)
    def a():
        CLOSED.update({date(2026, 12, 24), date(2026, 12, 25)}); setup(day="12-23"); SITE[0] = Site(); go("12-23T14:58", "12-23T15:05"); s = SITE[0].hits; NOW[0] = T("12-28T10:00"); tick(); x = SITE[0].hits > s
        CLOSED.clear(); CLOSED.add(date(2026, 12, 24)); setup(day="12-25"); SITE[0] = Site(); go("12-25T14:50", "12-25T14:58"); s = SITE[0].hits; NOW[0] = T("12-26T10:00"); tick(); return x and SITE[0].hits > s and newest() == "2026-12-25" or (x, newest(), RAN)
    case("連休後今天有開市、或那一格有開市：睡醒照樣補抓", a)
    def a():
        CLOSED.clear(); CLOSED.add(date(2026, 12, 25)); setup(day="12-24"); SITE[0] = Site(); go("12-24T14:50", "12-24T14:58"); NOW[0] = T("12-26T10:00"); tick(); go("12-26T10:01", "12-26T23:59")
        return ([r[0] for r in RAN], newest(), len(runs()), "next_at" in runs()[-1]) == (["26 10:00"], "2026-12-24", 2, False) or (RAN, newest(), runs())
    case("週四有開市但睡過、週五休市、週六才醒：補抓一次到週四那列，不接著重試", a)
else:
    # ── 新舊版混用：行為跟現在一樣 ──
    def a():
        setup(); SITE[0] = Site(pub(d1229=None)); go("12-29T14:58", "12-30T15:30"); return len(RAN) == 2 and all(set(r) == {"started_at", "finished_at", "trigger", "status", "rows", "added", "revised", "dropped", "err"} for r in runs()) and len(runs()) == 3 or (RAN, runs()[-1])
    case(f"混用（lib {'新' if NEW_LIB else '舊'}、runtime {'新' if NEW_RT else '舊'}）：一格一次、紀錄欄位跟現在一樣", a)
    def a():
        setup(); SITE[0] = Site(at=lambda n: "down"); go("12-29T14:58", "12-31T15:30"); return [r["status"] for r in runs()][-3:] == ["failed"] * 3 and len(RAN) == 3 or RAN
    case(f"混用（lib {'新' if NEW_LIB else '舊'}、runtime {'新' if NEW_RT else '舊'}）：失敗照舊一格一筆", a)
import shutil
shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{total - len(fails)}/{total}"); sys.exit(1 if fails or not total else 0)
