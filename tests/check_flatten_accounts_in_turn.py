"""全部平倉 with accounts that share the legacy files (audit ma-ui-026 十五): those without a number are closed one after
another, whatever happened to the one before; every account left open is said; nothing is sent twice.

Runs the real manager/flatten.py on fake exchanges (sim/<account>.json), no network. FLATTEN_ROUNDS=20 repeats the
plain cases."""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="flat-turn-")
atexit.register(shutil.rmtree, BASE, True)
ROUNDS = int(os.environ.get("FLATTEN_ROUNDS") or 2)
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {detail}"))
    fails += 0 if ok else 1


ACCOUNT = '''
import json, os, time
def _path():
    a = os.environ.get("BLAVE_ACCOUNT") or ""
    return os.path.join("sim", (a if a.startswith("{vid}__") else "{vid}") + ".json")
def _st():
    return json.load(open(_path()))
def get_positions(env, book_months=None):
    st = _st()
    time.sleep(st.get("delay", 0))
    if st.get("mode") == "hang":
        time.sleep(300)
    if st.get("mode") == "die":
        os._exit(9)
    if st.get("mode") == "unread":
        raise RuntimeError("snapshot unreadable")
    if st.get("mode") == "raise":   # past every per-venue except: the whole run ends
        raise KeyboardInterrupt("boom")
    return [{{"symbol": s, "side": p["side"], "size": p["size"], "mark_price": 100.0}} for s, p in st["positions"].items() if p["size"] > 0]
def get_account_id(env):
    return _path()
def get_equity(env):
    return {{"total": 1000.0}}
'''
ORDER = '''
import json, os
from lib.account_{vid} import _path, _st
def format_qty(env, symbol, qty, price=None):
    return str(qty)
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    from lib import guard
    guard.check_restart_stop("reduce", {{"symbol": symbol}})
    st = _st()
    st["sent"] = st.get("sent", 0) + 1
    st["halted"] = guard.halted() or guard.restart_stopped()
    if st.get("mode") != "reject":
        st["positions"][symbol]["size"] -= float(qty)
    json.dump(st, open(_path(), "w"))
    if st.get("mode") == "reject":
        raise RuntimeError("rejected")
    return {{"executed_qty": float(qty), "avg_price": 100.0}}
'''
VENUES = ("binance", "okx", "bybit")
OLD = "".join(f"sinopac_{k}=old\n" for k in ("api_key", "secret_key"))
ENV = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
ENV.update(BLAVE_AGENT_HOME=BASE, BLAVECLAW_HOME=BASE, BLAVE_CLOCK_PROBE="0", https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9")
_n = [0]


def make(accounts, old=False, modes=None, max_s=None, seed=None, patch=None):
    """A workspace with these accounts bound, each long 5 BTCUSDT. modes = {account: sim fields}; seed = {venue: size}
    puts the bot's own book on; max_s = a short FLATTEN_ALL_MAX_S."""
    _n[0] += 1
    ws = os.path.join(BASE, f"ws{_n[0]}")
    for d in ("manager", "state", "sim"):
        os.makedirs(os.path.join(ws, d))
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
    for vid in VENUES:
        for kind, text in (("account", ACCOUNT), ("order", ORDER)):
            with open(os.path.join(ws, "lib", f"{kind}_{vid}.py"), "w") as f:
                f.write(text.format(vid=vid))
    with open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8") as f:
        src = f.read()
    if max_s:
        src, n = re.subn(r"(?m)^FLATTEN_ALL_MAX_S = \d+", f"FLATTEN_ALL_MAX_S = {max_s}", src)
        src, m = re.subn(r"(?m)^FLATTEN_RETRY_S = \d+", "FLATTEN_RETRY_S = 1", src)
        assert n == m == 1
    with open(os.path.join(ws, "manager", "flatten.py"), "w", encoding="utf-8") as f:
        f.write(src)
    for rel, a, b in patch or ():
        with open(os.path.join(ws, rel), encoding="utf-8") as f:
            t = f.read()
        assert t.count(a) == 1, (rel, a)
        with open(os.path.join(ws, rel), "w", encoding="utf-8") as f:
            f.write(t.replace(a, b))
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write("blave_api_key=x\n" + "".join(f"{a.upper()}_{k}=fake-{a}\n" for a in accounts for k in ("API_KEY", "SECRET_KEY")) + (OLD if old else ""))
    put(ws, "manager/portfolio_config.json", {"self_ledger": bool(seed), "exchanges": {}})
    if seed:
        put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
            f"{v}|BTCUSDT": {"size": n * 100.0, "qty": n, "venue": v, "symbol": "BTCUSDT", "ts": "2026-11-01T00:00:00"} for v, n in seed.items()}})
    for a in accounts:
        put(ws, f"sim/{a}.json", {"positions": {"BTCUSDT": {"side": "long", "size": 5}}, **((modes or {}).get(a) or {})})
    return ws


def put(ws, rel, doc):
    os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
    with open(os.path.join(ws, rel), "w") as f:
        json.dump(doc, f)


def get(ws, rel, default=None):
    try:
        with open(os.path.join(ws, rel)) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def press(ws, *argv, wait=True, env=None):
    p = subprocess.Popen([sys.executable, "manager/flatten.py", *(argv or ("--close-id", "ca1"))], cwd=ws, env={**ENV, **(env or {}), "BLAVE_AGENT_WORKSPACE": ws,
                         **({"BLAVE_ACCOUNT": argv[argv.index("--account") + 1]} if "--account" in argv else {})}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if not wait:
        return p
    p.out = p.communicate(timeout=120)[0]
    return p


def left(ws, a):
    return get(ws, f"sim/{a}.json")["positions"]["BTCUSDT"]["size"]


def sent(ws, a):
    return get(ws, f"sim/{a}.json").get("sent", 0)


def errs(ws):
    return get(ws, "manager/order_errors.json", [])


def rows(ws):
    return sorted((r.get("account"), r.get("exchange")) for r in errs(ws) if r["symbol"] == "*" and r["error"].startswith("close-all:"))


# ── every mix of accounts: all closed, each sent once, nothing said ──
B, O, Y = VENUES
for name, accts, old in (("兩家,沒新增帳戶", [B, O], False), ("兩家,沒新增帳戶、有永豐舊金鑰", [B, O], True), ("一家+新增的", [B, "okx__a2"], False),
                         ("一家+新增的+舊金鑰", [B, "okx__a2"], True), ("兩家+新增的", [B, O, "binance__a2"], False),
                         ("兩家+新增的+舊金鑰", [B, O, "binance__a2"], True), ("三家+新增的+舊金鑰", [B, O, Y, "okx__a2"], True), ("只有新增的", ["binance__a2", "okx__a3"], False)):
    bad = []
    for _ in range(ROUNDS):
        ws = make(accts, old)
        r = press(ws)
        rec = get(ws, "state/last_flatten.json", {})
        if not (r.returncode == 0 and rec.get("ok") is True and rec.get("done_at") and not errs(ws) and all(
                left(ws, a) == 0 and sent(ws, a) == 1 and get(ws, f"sim/{a}.json")["halted"] for a in accts)):
            bad.append((r.returncode, {a: (left(ws, a), sent(ws, a)) for a in accts}, rec, errs(ws), r.out[-400:]))
        shutil.rmtree(ws)
    check(not bad, f"① {name}:{ROUNDS} 次都平掉、各送一次單、先停下單、沒有錯誤列", bad[:1])

# ── the one before fails, hangs or dies: the next is closed, the open one is said once ──
for mode, max_s in (("reject", None), ("unread", None), ("raise", None), ("die", None), ("hang", 16)):
    ws = make([B, O, Y, "okx__a2"], modes={B: {"mode": mode}}, max_s=max_s)
    t0 = time.time()
    r = press(ws)
    took, rec = time.time() - t0, get(ws, "state/last_flatten.json", {})
    check(r.returncode == 1 and left(ws, B) == 5 and all(left(ws, a) == 0 and sent(ws, a) == 1 for a in (O, Y, "okx__a2"))
          and rec.get("ok") is False and rec.get("done_at") and [r_.get("account") for r_ in errs(ws)] == [B] and (not max_s or took < max_s + 4),
          f"② 第一家 {mode}:後面幾家照平,只有它一列錯誤", (r.returncode, took, rec, errs(ws), r.out[-500:]))
ws = make([B, O, "okx__a2"], modes={"okx__a2": {"delay": 14}}, max_s=8)   # nobody waits behind it: not killed, the run still ends
t0 = time.time()
r = press(ws)   # (reads its output to the end, so it comes back only after that flatten too: the record has the time)
rec, said = get(ws, "state/last_flatten.json", {}), errs(ws)
took = (rec.get("done_at") or 1e12) - rec["started_at"]
while left(ws, "okx__a2") and time.time() - t0 < 40:
    time.sleep(0.5)
check(r.returncode == 1 and took < 12 and rec.get("done_at") and rec["ok"] is False and [e.get("account") for e in said] == ["okx__a2"]
      and left(ws, B) == left(ws, O) == left(ws, "okx__a2") == 0 and sent(ws, "okx__a2") == 1,
      "② 新增的帳戶到上限還沒平完:整台照時間結束、寫它一列,它自己繼續平完", (r.returncode, took, rec, said))
ws = make([B, O], modes={B: {"mode": "reject"}, O: {"mode": "reject"}})
r = press(ws)
check(r.returncode == 1 and len(errs(ws)) == 2 and get(ws, "state/last_flatten.json")["ok"] is False and not os.path.isdir(os.path.join(ws, "state/accounts")),
      "② 一般綁兩家(沒新增帳戶):一支程序平,被拒各一列,跟以前一樣", (r.returncode, errs(ws)))

# ── the user starts trading again while the second one waits ──
for who, flat in (("整台", False), ("只有第一家", True)):
    ws = make([B, O, "okx__a2"], modes={B: {"delay": 3}})
    p = press(ws, wait=False)
    end = time.time() + 20
    while not (get(ws, f"state/accounts/{B}/last_flatten.json") or {}).get("started_at") and time.time() < end:
        time.sleep(0.05)
    if flat:   # as the listener starts one account: the others get their own pause first
        put(ws, f"state/accounts/{O}/HALT", {"ts": "2026-12-22T00:00:00+00:00", "reason": "close all positions", "source": "web"})
    os.remove(os.path.join(ws, "state/HALT"))
    p.communicate(timeout=60)
    check((left(ws, O) == 0) is flat and [e.get("account") for e in errs(ws)] == ([] if flat else [O])
          and (flat or not os.path.exists(os.path.join(ws, f"state/accounts/{O}/HALT"))),
          f"② 等的時候用戶又啟動{who}:第二家{'還停著,照平' if flat else '不平、不再被停住,寫一列'}", (left(ws, O), errs(ws)))

# ── all fail at the same instant: order_errors.json is written over by one another, none may be missing ──
bad = []
for _ in range(max(4, ROUNDS)):
    ws = make([B, "binance__a2", "okx__a3", "bybit__a4"], modes={a: {"mode": "unread"} for a in (B, "binance__a2", "okx__a3", "bybit__a4")})
    press(ws)
    if sorted({a for a, _x in rows(ws)}) != [B, "binance__a2", "bybit__a4", "okx__a3"] or len(errs(ws)) != 4:
        bad.append(errs(ws))
check(not bad, "③ 四個帳戶同時失敗:每個帳戶都有一列、只有一列", bad[:1])
FIVE = [B, O, Y, "binance__a2", "okx__a3"]
ws = make(FIVE, modes={a: {"mode": "reject", "positions": {x: {"side": "long", "size": 1} for x in ("BTCUSDT", "ETHUSDT", "SOLUSDT")}} for a in FIVE})
press(ws)
check(sorted(e.get("account") for e in errs(ws)) == sorted(FIVE), "③ 五個帳戶各錯三筆、檔案只留五列:每個帳戶還是留得到一列", errs(ws))

# ── an account's own flatten is running when the whole machine is pressed ──
for who, others in ((B, [O, "okx__a2"]), ("okx__a2", [B, O])):
    for mode, flat in (({"delay": 3}, True), ({"delay": 3, "mode": "reject"}, False)):
        ws = make([B, O, "okx__a2"], modes={who: mode})
        own = press(ws, "--account", who, "--close-id", "ca0", wait=False)
        end = time.time() + 20
        while not (get(ws, f"state/accounts/{who}/last_flatten.json") or {}).get("started_at") and time.time() < end:
            time.sleep(0.05)
        r = press(ws)
        own.communicate(timeout=60)
        rec = get(ws, "state/last_flatten.json", {})
        check(sent(ws, who) == 1 and all(left(ws, a) == 0 and sent(ws, a) == 1 for a in others) and rec.get("ok") is flat
              and [e.get("account") for e in errs(ws)] == ([] if flat else [who]) and r.returncode == (0 if flat else 1),
              f"④ {who} 自己正在平(後來{'平掉' if flat else '被拒'}):等它的結果,不再送一次,{'不寫錯誤' if flat else '只有它自己那一列'}",
              (r.returncode, rec, errs(ws), r.out[-500:]))
ws = make([B, O, "okx__a2"], max_s=14)   # …one that died mid-run still says it is running
put(ws, f"state/accounts/{O}/last_flatten.json", {"started_at": time.time() - 5, "done_at": None, "ok": None})
r = press(ws)
check(r.returncode == 0 and left(ws, O) == 0 and not errs(ws), "④ 上次平到一半死掉、紀錄還寫著在跑:照平", (r.returncode, errs(ws), r.out[-400:]))

# ── the legacy files two accounts share: the book, the parked orders, the pause, the one-time pass ──
ws = make([B, O, "okx__a2"], seed={B: 1, O: 2, "okx__a2": 3})
with open(os.path.join(ws, "manager/orders.jsonl"), "w") as f:   # each bought one more since the seed
    for a, v in ((B, B), (O, O), ("okx__a2", O)):
        f.write(json.dumps({"ts": "2026-12-01T00:00:00", "symbol": "BTCUSDT", "exchange": v, "account": a,
                            "legs": [{"signed_diff": 100.0, "signed_qty": 1.0}]}) + "\n")
r = press(ws)
seed = get(ws, "manager/ledger_seed.json")["symbols"]
check(r.returncode == 0 and (left(ws, B), left(ws, O), left(ws, "okx__a2")) == (3, 2, 1) and not errs(ws)
      and all(seed[f"{v}|BTCUSDT"]["qty"] == 0 for v in (B, O, "okx__a2")), "⑤ 帳本:各家只平自己那份,用戶的留著", ([left(ws, a) for a in (B, O, "okx__a2")], r.returncode, seed, errs(ws), r.out[-500:]))
ws = make([B, O, "okx__a2"], seed={B: 1, O: 2, "okx__a2": 3}, modes={B: {"mode": "reject"}})
r = press(ws)
seed = get(ws, "manager/ledger_seed.json")["symbols"]
check(seed[f"{B}|BTCUSDT"]["qty"] == 1 and seed[f"{O}|BTCUSDT"]["qty"] == 0 and left(ws, O) == 3, "⑤ …第一家被拒:它的帳本不動,第二家照平", (seed, errs(ws)))
PARK = {"key": "ETHUSDT", "venue": B, "venue_symbol": "ETHUSDT", "order_id": "1", "signed_diff": -100.0, "reduce_only": True, "parked_at": time.time(), "ts": "2026-12-22T00:00:00"}
ws = make([B, O, "okx__a2"])
put(ws, "state/order_unconfirmed.json", {"p1": PARK})
r = press(ws)
rec = get(ws, "state/last_flatten.json")
check(rec["accounts"][O]["ok"] is True and rec["accounts"]["okx__a2"]["ok"] is True and rec["accounts"][B]["ok"] is False and left(ws, O) == 0
      and [e.get("account") for e in errs(ws)] == [B] and "p1" in get(ws, "state/order_unconfirmed.json"),
      "⑤ 第一家有一筆結果不明的單:只算它的,第二家算平完", (rec, errs(ws)))
SHORT = [("manager/flatten.py", "return 2 * (15.0 + float(LATE_REPORT_S))", "return 3.0")]
for name, original, blamed in (("知道是哪家在交易", O, [O]), ("不知道是哪家", None, [B, O])):
    ws = make([B, O, "okx__a2"], patch=SHORT)
    if original:
        put(ws, "manager/accounts.json", {"accounts": {original: {"name": "x", "kind": "normal"}}})
    put(ws, "state/execution/inflight/ETHUSDT_market.json", {"key": "ETHUSDT#market", "style": "market", "signed_diff": 10.0, "started_ts": "2026-12-22T00:00:00+00:00"})
    r = press(ws)
    rec = get(ws, "state/last_flatten.json")
    check(sorted(a for a, x in rec["accounts"].items() if not x["ok"]) == blamed and sorted({e.get("account") for e in errs(ws)}) == blamed
          and not any(left(ws, a) for a in (B, O, "okx__a2")) and rec["done_at"] - rec["started_at"] < 4 * len(blamed) + 2,
          f"⑤ 有一筆還在送的單卡住、{name}:只算到、只等到 {blamed},部位都平掉", (rec, errs(ws)))
ws = make([B, O, "okx__a2"], modes={B: {"delay": 4}}, patch=[("lib/guard.py", "CLOSE_ALL_PASS_TTL_S = 120", "CLOSE_ALL_PASS_TTL_S = 2")])
put(ws, "state/restart_stopped.json", {"at": time.time()})
sys.path.insert(0, ROOT)
from lib import guard  # noqa: E402
os.replace(os.path.join(ws, "state/restart_stopped.json"), os.path.join(ws, guard.RESTART_STOP_PATH))
put(ws, guard.CLOSE_ALL_PASS_PATH, {"ts": time.time()})
r = press(ws)
check(r.returncode == 0 and not any(left(ws, a) for a in (B, O, "okx__a2")) and not errs(ws) and not os.path.exists(os.path.join(ws, "state/HALT")),
      "⑤ 主機重開後:第一家平得比通行的期限久,第二家照樣拿得到自己的通行", (r.returncode, errs(ws), r.out[-500:]))
r = press(ws)
check(r.returncode == 1 and "machine restarted" in errs(ws)[-1]["error"], "⑤ …通行只有一次", (r.returncode, errs(ws)))
ws = make([B, O, "okx__a2"], modes={B: {"mode": "reject"}})
put(ws, f"state/accounts/{B}/HALT", {"ts": "2026-12-22T00:00:00+00:00", "reason": "own pause", "source": "web"})
r = press(ws)
check(get(ws, f"state/accounts/{B}/HALT")["reason"] == "own pause" and not os.path.exists(os.path.join(ws, f"state/accounts/{O}/HALT")) and left(ws, O) == 0,
      "⑤ 第一家自己的暫停不動、也不算到第二家", errs(ws))

# ── from an agent turn, while another conversation is placing an order ──
ws = make([B, O, "okx__a2"], patch=[("lib/guard.py", "TURN_MONEY_WAIT_S = 90", "TURN_MONEY_WAIT_S = 2")])
TURN = {"BLAVE_TURN_INTERRUPT_FILE": os.path.join(ws, "state", "turn-b")}
busy = subprocess.Popen([sys.executable, "-c", "import time\nfrom lib import guard\nguard.hold_turn_money()\nprint('held', flush=True)\ntime.sleep(60)"],
                        cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_TURN_INTERRUPT_FILE": os.path.join(ws, "state", "turn-a")}, stdout=subprocess.PIPE, text=True)
busy.stdout.readline()
t0 = time.time()
r = press(ws, env=TURN)
check(r.returncode == 1 and len(errs(ws)) == 1 and "Another conversation" in errs(ws)[0]["error"] and time.time() - t0 < 5
      and all(left(ws, a) == 5 for a in (B, O, "okx__a2")) and os.path.exists(os.path.join(ws, "state/HALT")),
      "⑤ 對話裡叫的平倉、別的對話正在下單:只等一次、只有一列、下單先停著", (r.returncode, time.time() - t0, errs(ws)))
busy.kill()
busy.wait()
r = press(ws, env=TURN)
check(r.returncode == 0 and len(errs(ws)) == 1 and not any(left(ws, a) for a in (B, O, "okx__a2")), "⑤ …那個對話結束後再叫:全部平掉", (r.returncode, errs(ws), r.out[-400:]))

# ── a run that falls over still leaves a result and a row ──
for name, accts in (("單一帳戶", [B]), ("多帳戶", [B, O, "okx__a2"])):
    ws = make(accts)
    with open(os.path.join(ws, ".env"), "ab") as f:
        f.write(b"# \xa5\xc3\xc2\xd7\xff\n")
    r = press(ws)
    rec = get(ws, "state/last_flatten.json", {})
    check(r.returncode == 1 and rec.get("ok") is False and rec.get("done_at") and rec.get("close_id") == "ca1" and len(errs(ws)) == 1
          and os.path.exists(os.path.join(ws, "state/HALT")), f"⑥ {name}、.env 不是 UTF-8:有結果、一列錯誤、停著", (r.returncode, rec, errs(ws), r.out[-300:]))
ws = make([B], modes={B: {"mode": "raise"}})
r = press(ws)
rec = get(ws, "state/last_flatten.json", {})
check(rec.get("ok") is False and rec.get("done_at") and len(errs(ws)) == 1 and errs(ws)[0]["symbol"] == "*", "⑥ 單一帳戶平到一半出例外:有結果、一列錯誤", (rec, errs(ws)))

# ── the limit: shorter than what the pages give a close before they call it unfinished ──
with open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8") as f:
    max_s = int(re.search(r"(?m)^FLATTEN_ALL_MAX_S = (\d+)", f.read()).group(1))
with open(os.path.join(ROOT, "shell", "renderer", "trade.js"), encoding="utf-8") as f:
    page = re.search(r"const TR_STALE_MS = (\d+) \* 60 \* 1000", f.read())
check(page and max_s + 30 <= int(page.group(1)) * 60, "⑦ 整台的上限比電腦版等平倉結果的時間短", (max_s, page and page.group(0)))
with open(os.path.join(ROOT, "lib", "guard.py"), encoding="utf-8") as f:
    turn_wait = int(re.search(r"(?m)^TURN_MONEY_WAIT_S = (\d+)", f.read()).group(1))
with open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8") as f:
    told = int(re.search(r"`manager/flatten\.py`: at least (\d+) ms", f.read()).group(1)) / 1000
check(turn_wait + 90 + 3 * 25 < told - 15, "⑦ 對話裡平三個沒有編號的帳戶,最壞的等待也在規則給的時間內", (turn_wait, told))
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
