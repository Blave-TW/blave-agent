"""全部平倉 stopped while an order was out (audit ma-ui-026 十六): what it sold is asked for before anything else is
sold, by the next press and by the reconciler; each account's flatten gets its own keys; no pass is left behind.

The real manager/flatten.py on fake exchanges (tests/_flatten_world.py), no network, no real order."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, ROOT, errs, get, left, make, press, put, sent  # noqa: E402

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


B, O, A2 = "binance", "okx", "okx__a2"
ALL = [B, O, A2]
PARK = "state/order_unconfirmed.json"


def mode(ws, a, **fields):
    put(ws, f"sim/{a}.json", {**{k: v for k, v in get(ws, f"sim/{a}.json").items() if k != "mode"}, **fields})


def book(ws, account):
    """What the account's process thinks the bot holds."""
    code = ("import json, lib.portfolio as p\n"
            f"print(json.dumps({{k: v.get('qty') for k, v in p.ledger_positions({account!r}).items() if v.get('qty')}}))")
    r = subprocess.run([sys.executable, "-c", code], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_ACCOUNT": account}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]


def reconcile_round(ws, account):
    """The reconciler's own round for one account, no strategy asking for a position: the orders it would send."""
    code = ("import json, logging, lib.portfolio as p\nsent = []\n"
            "def place(symbol, diff, asset_spec=None, reduce_only=False, **kw):\n"
            "    sent.append([symbol, diff]); return {'executed_qty': abs(diff) / 100.0, 'avg_price': 100.0}\n"
            f"import lib.account_{account.split('__')[0]} as acct\n"
            "p.reconcile(lambda: {r['symbol']: {'side': r['side'], 'size': r['size'] * 100.0} for r in acct.get_positions({})}, place, threshold=1)\n"
            "print(json.dumps(sent))")
    r = subprocess.run([sys.executable, "-c", code], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_ACCOUNT": account}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


def killed(m, **kw):
    """Three accounts each long 5, 1 of it the bot's; the first is stopped at its time limit in mode `m`."""
    ws = make(ALL, modes={B: {"mode": m, **kw}}, max_s=12, seed={B: 1, O: 1, A2: 1})
    r = press(ws)
    return ws, r


# ── ① filled, its answer never read: the next press ──
ws, r = killed("filled_no_answer")
check(r.returncode == 1 and left(ws, B) == 4 and [e.get("account") for e in errs(ws)] == [B] and left(ws, O) == left(ws, A2) == 4,
      "① (setup) 成交了、還沒記帳就被停掉:另外兩家照平,它有一列", (r.returncode, errs(ws), r.out[-400:]))
mode(ws, B)
r = press(ws)
fills = [ln for ln in open(os.path.join(ws, "manager/orders.jsonl")) if json.loads(ln).get("account") == B]
check(r.returncode == 0 and left(ws, B) == 4 and sent(ws, B) == 1 and get(ws, "state/last_flatten.json")["ok"] is True and book(ws, B) == {} and len(fills) == 1 and not get(ws, PARK),
      "① 再按一次整台:先查到那筆、只記一次帳,不再賣,用戶的 4 留著", (r.returncode, left(ws, B), sent(ws, B), book(ws, B), fills, get(ws, PARK), r.out[-500:]))

# ── ② …or 啟動下單 instead: the reconciler ──
ws, r = killed("filled_no_answer")
os.remove(os.path.join(ws, "state/HALT"))
mode(ws, B)
orders = reconcile_round(ws, B)
check(orders == [] and book(ws, B) == {} and left(ws, B) == 4 and reconcile_round(ws, B) == [], "② 改按啟動下單:對帳先查到那筆、記帳,不再送減倉單", (orders, book(ws, B)))
ws, r = killed("filled_no_answer", blind=True)
os.remove(os.path.join(ws, "state/HALT"))
check(reconcile_round(ws, B) == [] and reconcile_round(ws, O) == [] and get(ws, PARK), "② …還查不到時:不送;另一個沒編號的帳戶不碰它那筆", get(ws, PARK))

# ── ③ the exchange cannot say yet ──
ws, r = killed("filled_no_answer", blind=True)
mode(ws, B, blind=True)
r = press(ws)
rec = get(ws, "state/last_flatten.json")
check(left(ws, B) == 4 and sent(ws, B) == 1 and rec["ok"] is False and rec["accounts"][B]["ok"] is False and rec["accounts"][O]["ok"] is True and get(ws, PARK),
      "③ 還查不到那筆:不再賣、算沒平完,不影響別家", (left(ws, B), rec, errs(ws)))
mode(ws, B, blind=False)
r = press(ws)
check(r.returncode == 0 and left(ws, B) == 4 and book(ws, B) == {} and not get(ws, PARK), "③ …查得到之後再按:記帳、算平完", (r.returncode, left(ws, B), get(ws, PARK)))

# ── ④ stopped before anything left: nothing holds the symbol ──
ws, r = killed("slow_prep")
check(left(ws, B) == 5 and not get(ws, PARK), "④ 單還沒送出就被停掉:沒有留下結果不明的單", get(ws, PARK))
mode(ws, B)
r = press(ws)
check(r.returncode == 0 and left(ws, B) == 4 and sent(ws, B) == 1, "④ …再按一次照平", (r.returncode, left(ws, B), errs(ws)))

# ── ⑤ booked, stopped before the mark came off: booked once ──
DIE = [("manager/flatten.py", "            if vid == venue_traits.CAPITAL and isinstance(result, dict) and not lots_row:\n",
        "            if os.path.exists('sim/die'):\n                os._exit(9)\n            if vid == venue_traits.CAPITAL and isinstance(result, dict) and not lots_row:\n")]
ws = make(ALL, seed={B: 1, O: 1, A2: 1}, patch=DIE)
put(ws, "sim/die", 1)
press(ws, "--account", B)
os.remove(os.path.join(ws, "sim/die"))
r = press(ws, "--account", B)
check(r.returncode == 0 and left(ws, B) == 4 and sent(ws, B) == 1 and book(ws, B) == {} and not get(ws, PARK), "⑤ 記了帳、標記還沒拿掉就死:不重複記", (left(ws, B), book(ws, B), get(ws, PARK), errs(ws)))

ws = make(ALL, modes={B: {"mode": "sent_only"}}, seed={B: 1, O: 1, A2: 1}, patch=DIE)
put(ws, "sim/die", 1)
press(ws, "--account", B)
os.remove(os.path.join(ws, "sim/die"))
mode(ws, B)
r = press(ws, "--account", B)
check(r.returncode == 0 and left(ws, B) == 4 and sent(ws, B) == 1 and book(ws, B) == {} and not get(ws, PARK), "⑤ 交易所收了、還沒回報成交就死:之後查到的那筆照記", (left(ws, B), book(ws, B), get(ws, PARK), errs(ws)))

# ── ⑥ an added account's order of unknown outcome (the order lib names its venue, not the account) ──
ws = make(ALL, modes={A2: {"mode": "unknown", "blind": True}}, seed={B: 1, O: 1, A2: 1})
press(ws)
first = left(ws, A2)
r = press(ws)
check(first == 4 and left(ws, A2) == 4 and sent(ws, A2) == 1, "⑥ 新增的帳戶有一筆結果不明、還查不到:再按不再賣", (first, left(ws, A2), get(ws, f"state/accounts/{A2}/order_unconfirmed.json")))

# …and one that died after its fill: found, booked once, in the shape a normal close is booked in
ws = make(ALL, modes={A2: {"mode": "filled_then_died"}}, seed={B: 1, O: 1, A2: 1})
press(ws)
mode(ws, A2)
r = press(ws)
fills = [json.loads(ln) for ln in open(os.path.join(ws, "manager/orders.jsonl"))]
mine = [x for x in fills if x.get("account") == A2]
check(r.returncode == 0 and left(ws, A2) == 4 and sent(ws, A2) == 1 and book(ws, A2) == {} and len(mine) == 1 and mine[0]["exchange"] == O == mine[0]["legs"][0]["exchange"]
      and not get(ws, f"state/accounts/{A2}/order_unconfirmed.json"), "⑥ 新增的帳戶成交後被停掉:再按只記一次帳、不再賣", (r.returncode, left(ws, A2), book(ws, A2), mine, r.out[-400:]))

# ── ⑦ a plain close leaves no mark, and the file is written before the send ──
ws = make(ALL, seed={B: 1, O: 1, A2: 1}, patch=[("lib/order_binance.py", "    st = _st()\n    mode = st.get(\"mode\")", "    st = _st()\n    mode = st.get(\"mode\")\n    st['parked_before_gate'] = os.path.exists('state/order_unconfirmed.json')"),
                                                 ("lib/order_binance.py", "    st[\"sent\"] = ", "    st['parked_at_send'] = os.path.exists('state/order_unconfirmed.json')\n    st[\"sent\"] = ")])
r = press(ws)
st = get(ws, f"sim/{B}.json")
check(r.returncode == 0 and st["parked_at_send"] and not st["parked_before_gate"] and not get(ws, PARK) and not errs(ws), "⑦ 正常平倉:送出前一刻才寫標記,平完就沒有", (st, get(ws, PARK), errs(ws)))

# ── ⑧ every real order lib puts its own order id in the audit line before the send, under a name flatten reads ──
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "manager"))
tmp = tempfile.mkdtemp(prefix="flat-cid-")
with open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8") as f:
    src = f.read()
KEYS = re.search(r"(?m)^_CID_KEYS = \((.*)\)$", src)
KEYS = set(re.findall(r'"(\w+)"', KEYS.group(1))) if KEYS else set()
libs = {}
for name in sorted(os.listdir(os.path.join(ROOT, "lib"))):
    m = re.match(r"order_([a-z]+)\.py$", name)
    if m:
        with open(os.path.join(ROOT, "lib", name), encoding="utf-8") as f:
            libs[m.group(1)] = f.read()
missing = [v for v, t in libs.items() if 'guard.audit("order_attempt"' not in t]
check(not missing, "⑧ 每家的下單程式送出前都記 order_attempt(標記就寫在那一刻)", missing)
ids = {v: set(re.findall(r'"(\w+)"', re.search(r"(?ms)^_AUDIT(?:_PARAM)?_KEYS = \((.*?)\)$", t).group(1))) & KEYS
       for v, t in libs.items() if "def resolve_unknown_order" in t and v != "hyperliquid"}   # hyperliquid: tests/check_order_hyperliquid.py
check(len(ids) >= 8 and all(ids.values()), "⑧ …查得到單的每一家都帶著自己的單號", ids)

import requests  # noqa: E402
from lib import guard, order_binance, order_bybit, order_gateio, order_okx  # noqa: E402
os.chdir(tmp)
guard.check_account = lambda *a, **k: None
seen = {}


class Left(BaseException):
    pass


def posts(lib, vid, call, sent_id):
    """The real lib up to the request: the id in the audit = the id in what was sent."""
    got = {}
    guard.on_order_attempt(lambda f: got.update(cid=next((f[k] for k in KEYS if f.get(k)), None)))

    def gone(*a, **k):
        raise Left(json.dumps([repr(a), repr(k)]))
    lib._send = gone
    try:
        call()
    except Left as e:
        return bool(got.get("cid")) and sent_id in got["cid"] and got["cid"] in str(e)
    return False


CID = "flat20261222150000123456"
real = {
    "binance": posts(order_binance, "binance", lambda: order_binance._request("POST", "/fapi/v1/order", {}, {"symbol": "BTCUSDT", "side": "SELL", "reduceOnly": "true", "newClientOrderId": order_binance._cid(CID)}), CID),
    "okx": posts(order_okx, "okx", lambda: order_okx._request("POST", "/api/v5/trade/order", {}, {"instId": "BTC-USDT-SWAP", "side": "sell", "reduceOnly": True, "ordType": "market", "clOrdId": CID}), CID),
    "bybit": posts(order_bybit, "bybit", lambda: order_bybit._request({}, "POST", "/v5/order/create", body={"category": "linear", "symbol": "BTCUSDT", "side": "Sell", "reduceOnly": True, "orderType": "Market", "orderLinkId": CID}), CID),
    "gateio": posts(order_gateio, "gateio", lambda: order_gateio._request("POST", "/futures/usdt/orders", {}, {"contract": "BTC_USDT", "size": -1, "reduce_only": True, "text": order_gateio._text(CID)}), CID),
}
guard.on_order_attempt(None)
check(all(real.values()), "⑧ …真的下單程式:標記的單號就是送出去的那一個", real)

# ── ⑨ a broker the exchange lookup does not cover: parked as manual, booked in lots ──
os.makedirs("state", exist_ok=True)
import lib.portfolio as pf  # noqa: E402
import flatten  # noqa: E402
os.chdir(tmp)


class NoLookup:
    pass


guard.trip_halt("t", "flatten")
flatten._arm_mark("capital", NoLookup, "TMF", "TMF", -1, 2.0)
guard.audit("order_attempt", intent="reduce", symbol="TM0000", qty=2)
rows_ = pf._unconfirmed.load()
row = next(iter(rows_.values()), {})
check(row.get("manual") is True and row.get("key") == "TMF" and row.get("signed_diff") == -2.0, "⑨ 群益這類查不到單號的:標記成要人看過才放", rows_)
os.makedirs("manager", exist_ok=True)
flatten._MARK = None   # as after the kill
pf._unconfirmed.resolve("TMF", 2, 20000.0)
leg = json.loads(open("manager/orders.jsonl").read().splitlines()[-1])["legs"][0]
check(leg["signed_diff"] == -2.0 and leg["signed_qty"] == -2.0, "⑨ …用戶說成交了:照口數記帳,不是照金額", leg)


class Child:   # what _start_flatten hands each account's flatten
    lines = []

    def __init__(self, cmd, env=None, stdin=None):
        self.stdin = self

    def write(self, b):
        Child.lines.append(b.decode())

    def close(self):
        pass


with open(".env", "w") as f:
    f.write("blave_api_key=x\n")
flatten._SECRETS = ({"president_password": "a", "president_ca_password": "b", "live": True, "capital_api_key": "c", "capital_password": "d"}, 2)
real_popen, subprocess.Popen = subprocess.Popen, Child
try:
    for a in ("binance", "capital", "president"):
        flatten._start_flatten([], a, {})
finally:
    subprocess.Popen, flatten._SECRETS = real_popen, None
got = [[json.loads(x) for x in t.splitlines()] for t in Child.lines]
check(got == [[{}] * 2, [{"capital_api_key": "c", "capital_password": "d"}] * 2, [{"president_password": "a", "president_ca_password": "b", "live": True}] * 2],
      "⑩ 群益、統一的密碼也只給自己那個帳戶", got)
os.chdir(ROOT)

# ── ⑩ the desktop's credentials line: each account's flatten its own Hyperliquid key ──
ADDR = {"hyperliquid": "0x" + "a1" * 20, "hyperliquid__a2": "0x" + "b2" * 20, "hyperliquid__a3": "0x" + "c3" * 20}
KEY = {a: "0x" + str(i + 1) * 64 for i, a in enumerate(ADDR)}   # made up here; no real key
bad = []
for n in (2, 3):
    for _ in range(4):
        accts = list(ADDR)[:n]
        ws = make(accts)
        for kind in ("account", "order"):
            with open(os.path.join(ws, "lib", f"{kind}_bybit.py"), encoding="utf-8") as f:
                t = f.read().replace("bybit", "hyperliquid")
            if kind == "order":   # signs only with its own key, as lib/hl_sign
                t = t.replace("    st = _st()\n    mode", "    from lib import hl_sign\n    mine = env['HYPERLIQUID_SECRET_KEY'].split(':')[1].lower()\n    held = hl_sign._take_local_line()\n"
                              "    assert mine in held, 'not handed over'\n    st = _st()\n    st['held'] = sorted(held)\n    _save(st)\n    mode", 1)
            with open(os.path.join(ws, "lib", f"{kind}_hyperliquid.py"), "w", encoding="utf-8") as f:
                f.write(t)
        with open(os.path.join(ws, ".env"), "w") as f:
            f.write("blave_api_key=x\n" + "".join(f"{a.upper()}_API_KEY=0x{'d4' * 20}\n{a.upper()}_SECRET_KEY=vault:{ADDR[a]}\n" for a in accts))
        line = json.dumps({"hyperliquid": {ADDR[a]: KEY[a] for a in accts}, "president_password": "p-made-up"})
        env = {**ENV, "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_AGENT_LOCAL": "1", "BLAVE_HL_TESTNET": "1", "BLAVE_HL_STDIN": "1", "BLAVE_PRESIDENT_STDIN": "1"}
        r = subprocess.run([sys.executable, "manager/flatten.py", "--close-id", "ca1"], cwd=ws, env=env, input=(line + "\n") * 2, capture_output=True, text=True, timeout=120)
        out = r.stdout + r.stderr
        for d, _s, fs in os.walk(ws):
            for x in fs:
                if not x.endswith((".py", ".pyc")):
                    with open(os.path.join(d, x), encoding="utf-8", errors="replace") as f:
                        out += f.read()
        own = all(get(ws, f"sim/{a}.json").get("held") == [ADDR[a]] for a in accts)
        if r.returncode or any(left(ws, a) for a in accts) or not own or any(k in out for k in [*KEY.values(), "p-made-up"]):
            bad.append((n, r.returncode, {a: left(ws, a) for a in accts}, own, errs(ws), r.stderr[-600:]))
check(not bad, "⑩ 電腦版 2、3 個 Hyperliquid 帳戶各 4 次:全部平掉、各拿自己的金鑰,金鑰不在任何檔或輸出裡", bad[:1])

# ── ⑪ passes, the time limit, a start in the last second ──
ws = make(ALL, max_s=6)
import fcntl  # noqa: E402
hold = open(os.path.join(ws, "state/flatten.lock"), "a+")
fcntl.flock(hold, fcntl.LOCK_EX)
put(ws, guard.RESTART_STOP_PATH, {"at": time.time()})
put(ws, guard.CLOSE_ALL_PASS_PATH, {"ts": time.time()})
r = press(ws)
hold.close()
check(left(ws, A2) == 0 and left(ws, B) == 5 and not any(os.path.exists(os.path.join(ws, f"state/accounts/{a}/close_all_pass.json")) for a in ALL),
      "⑪ 主機重開後、鎖一直被占著:沒用掉的通行結束時刪掉", ([a for a in ALL if os.path.exists(os.path.join(ws, f"state/accounts/{a}/close_all_pass.json"))], r.out[-300:]))
ws = make(ALL, patch=[("manager/flatten.py", "    _take_secrets()\n    results = {}", "    _take_secrets()\n    started -= 9999   # slept through its time\n    results = {}")])
r = press(ws)
check(all(left(ws, a) == 5 and sent(ws, a) == 0 for a in ALL) and sorted(e.get("account") for e in errs(ws)) == ALL and get(ws, "state/last_flatten.json")["done_at"],
      "⑪ 電腦睡過了整段時間:不再起新的,每家一列", ({a: left(ws, a) for a in ALL}, errs(ws)))
ws = make(ALL, patch=[("manager/flatten.py", "        return subprocess.Popen(cmd, env=env)", "        if account == 'okx' and os.path.exists('state/HALT'):\n            os.remove('state/HALT')   # 啟動下單, just now\n        return subprocess.Popen(cmd, env=env)")])
r = press(ws)
check(left(ws, O) == 5 and [e.get("account") for e in errs(ws)] == [O] and not os.path.exists(os.path.join(ws, "state/HALT")) and not os.path.exists(os.path.join(ws, f"state/accounts/{O}/HALT")),
      "⑪ 下一家正要起來的那一秒按啟動:不平、不再被停住,寫一列", (left(ws, O), errs(ws)))
with open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8") as f:
    told = re.search(r"(\d+) ms on a machine with several exchange accounts", f.read())
check(told and int(told.group(1)) / 1000 >= int(re.search(r"(?m)^FLATTEN_ALL_MAX_S = (\d+)", src).group(1)) + guard.TURN_MONEY_WAIT_S + 15, "⑪ 對話規則給多帳戶平倉的時間夠整台跑完", told)

# ── ⑬ an account's time is over: nothing new leaves, an order already out is booked, nothing of it stays running ──
ws = make(ALL, modes={B: {"mode": "slow_prep", "prep": 6.3}}, max_s=12, seed={B: 1, O: 1, A2: 1})
r = press(ws)
check(sent(ws, B) == 0 and left(ws, B) == 5 and not get(ws, PARK) and left(ws, O) == 4 and B in [e.get("account") for e in errs(ws)], "⑬ 時間到才要送的單不送,輪到下一家", (sent(ws, B), errs(ws), r.out[-500:]))
ws = make(ALL, modes={B: {"mode": "slow_answer", "answer": 8.5}}, max_s=14, seed={B: 1, O: 1, A2: 1})
r = press(ws)
check(sent(ws, B) == 1 and left(ws, B) == 4 and book(ws, B) == {} and not get(ws, PARK) and left(ws, O) == 4 and r.returncode == 0,
      "⑬ 時間到時送出去的那筆:等它回覆、記好帳才換下一家", (r.returncode, left(ws, B), book(ws, B), get(ws, PARK), errs(ws)))
ws = make([B], modes={B: {"mode": "slow_prep", "prep": 0}}, seed={B: 1})
press(ws, "--account", B, env={"BLAVE_FLATTEN_UNTIL": "1"})
check(os.path.exists(os.path.join(ws, f"sim/{B}.json.pid")) and sent(ws, B) == 0 and left(ws, B) == 5 and not get(ws, PARK) and "is over" in str(errs(ws)), "⑬ 走到送單前一刻才發現時間過了:不送、寫一列", (sent(ws, B), errs(ws)))
# Windows' venv launcher, acted out: a parent that only waits for the real python, and a taskkill
tools = tempfile.mkdtemp(prefix="flat-tk-")
with open(os.path.join(tools, "taskkill"), "w") as f:
    f.write('#!/bin/sh\n# /T /F /PID <pid>\nt() { for c in $(pgrep -P "$1"); do t "$c"; done; kill -9 "$1"; }\nt "$4"\n')
os.chmod(os.path.join(tools, "taskkill"), 0o755)
ws = make(ALL, modes={B: {"mode": "slow_prep"}}, max_s=12, seed={B: 1, O: 1, A2: 1},
          patch=[("manager/flatten.py", "    cmd = [sys.executable, os.path.abspath(__file__)", "    cmd = ['/bin/sh', '-c', '\"$0\" \"$@\"; exit $?', sys.executable, os.path.abspath(__file__)"),
                 ("lib/collect.py", "        if os.name == \"nt\":\n            subprocess.run([\"taskkill\"", "        if True:\n            subprocess.run([\"taskkill\"")])
r = press(ws, env={"PATH": tools + os.pathsep + os.environ["PATH"]})
with open(os.path.join(ws, f"sim/{B}.json.pid")) as f:
    pid = int(f.read())
time.sleep(0.5)
try:
    os.kill(pid, 0)
    alive = True
    os.kill(pid, 9)
except ProcessLookupError:
    alive = False
check(not alive and left(ws, O) == 4 and left(ws, B) == 5, "⑬ python 是啟動器時,真正平倉的那個也停掉,鎖放開、下一家照平", (alive, left(ws, O), errs(ws), r.out[-500:]))

# ── ⑫ the pages do not show an order going out right now as unknown; one left behind they do ──
sys.path.insert(0, os.path.join(ROOT, "runtime"))
d = tempfile.mkdtemp(prefix="flat-rep-")
code = ("import json, sys, time\nsys.path.insert(0, 'runtime')\nimport portfolio_reporter as pr\n"
        f"d = {d!r}\n"
        "def w(age, **k):\n    json.dump({'cid:x': {'key': 'BTCUSDT', 'parked_at': time.time() - age, **k}}, open(d + '/order_unconfirmed.json', 'w'))\n    return len(pr._order_unconfirmed(d))\n"
        "print(w(1, sending=True), w(120, sending=True), w(1))")
r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**ENV, "BLAVE_AGENT_WORKSPACE": d}, capture_output=True, text=True)
check(r.stdout.split() == ["0", "1", "1"], "⑫ 頁面:正在送的那一刻不寫結果不明,留下來的才寫", (r.stdout, r.stderr[-300:]))

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
