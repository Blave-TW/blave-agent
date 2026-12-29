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
from _flatten_world import ACCOUNT, ENV, ORDER, ROOT, errs, get, left, make, press, put, sent  # noqa: E402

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


def account_env(ws, account):
    """As its reconciler runs: BLAVE_ACCOUNT only on a machine with several accounts."""
    several = len([x for x in os.listdir(os.path.join(ws, "sim")) if x.endswith(".json")]) > 1 and ws not in ws_out
    return {**ENV, "BLAVE_AGENT_WORKSPACE": ws, **({"BLAVE_ACCOUNT": account} if several else {})}


def book(ws, account):
    """What the account's process thinks the bot holds."""
    code = ("import json, lib.portfolio as p\n"
            f"print(json.dumps({{k: v.get('qty') for k, v in p.ledger_positions({account!r}).items() if v.get('qty')}}))")
    r = subprocess.run([sys.executable, "-c", code], cwd=ws, env=account_env(ws, account), capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]


def reconcile_round(ws, account):
    """The reconciler's own round for one account, no strategy asking for a position: the orders it would send."""
    code = ("import json, logging, lib.portfolio as p\nsent = []\n"
            "def place(symbol, diff, asset_spec=None, reduce_only=False, **kw):\n"
            "    sent.append([symbol, diff]); return {'executed_qty': abs(diff) / 100.0, 'avg_price': 100.0}\n"
            f"import lib.account_{account.split('__')[0]} as acct\n"
            f"lots = {account == 'president'}\n"
            "p.reconcile(lambda: {r['symbol']: {'side': r['side'], 'size': r['size'] * (1.0 if lots else 100.0)} for r in acct.get_positions({})}, place, threshold=1)\n"
            "print(json.dumps(sent))")
    r = subprocess.run([sys.executable, "-c", code], cwd=ws, env=account_env(ws, account), capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


def all_the_bots(m, tw=False, patch=None, **kw):
    """One exchange, everything on it the bot's (long 5): the close goes out in mode `m`. tw: 統一, a book in lots."""
    ws = make([B], modes={B: {"mode": m, **kw}}, seed={B: 5}, patch=patch)
    if tw:
        for kind, text in (("account", ACCOUNT), ("order", ORDER)):
            t = text.format(vid="president")
            with open(os.path.join(ws, "lib", f"{kind}_president.py"), "w") as f:
                f.write(t.split("def resolve_unknown_order")[0])   # no lookup by order id there
        with open(os.path.join(ws, ".env"), "w") as f:
            f.write("blave_api_key=x\npresident_account=1\npresident_password=2\n")
        put(ws, "sim/president.json", {"positions": {"TMF": {"side": "long", "size": 5}}, "mode": m, **kw})
        put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
            "president|TMF": {"size": 5.0, "qty": 5.0, "venue": "president", "symbol": "TMF", "ts": "2026-11-01T00:00:00"}}})
    ws_out[ws] = press(ws)
    return ws


ws_out = {}


def told(ws, key, qty):
    """The user read the position and the agent books it (lib/unconfirmed.resolve)."""
    r = subprocess.run([sys.executable, "-c", f"from lib import unconfirmed as u\nu.resolve({key!r}, {qty}, 100.0)"], cwd=ws,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return r.returncode == 0 or r.stderr[-400:]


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

# …and when all of it was the bot's: the account reads empty, and the book row stays until the order is known
for m in ("unknown", "filled_then_died"):
    ws = all_the_bots(m, blind=True)
    mode(ws, B, blind=True)
    r = press(ws)
    kept, said = book(ws, B), r.returncode == 1 and get(ws, "state/last_flatten.json")["ok"] is False
    os.remove(os.path.join(ws, "state/HALT"))
    waiting = reconcile_round(ws, B)
    mode(ws, B, blind=False)
    orders = [reconcile_round(ws, B) for _ in range(2)]
    check(left(ws, B) == 0 and said and waiting == [] and orders == [[], []] and book(ws, B) == {} and not get(ws, PARK),
          f"① 部位全是 Blave 的、帳戶已空、那筆還查不到({m}):再按之後才查到,帳本回到 0,不送反向單", (left(ws, B), kept, waiting, orders, book(ws, B)))
    check(kept == {"BTCUSDT": 5.0}, f"① …還沒查到之前帳本不歸零({m})", kept)
ws = make(ALL, modes={A2: {"mode": "unknown", "blind": True}}, seed={B: 5, O: 5, A2: 5})   # several accounts, all of it the bot's
press(ws)
r = press(ws)
kept = book(ws, A2)
for f in ("state/HALT", f"state/accounts/{A2}/HALT"):
    if os.path.exists(os.path.join(ws, f)):
        os.remove(os.path.join(ws, f))
mode(ws, A2, blind=False)
orders = [reconcile_round(ws, A2) for _ in range(2)]
check(left(ws, A2) == 0 and r.returncode == 1 and kept == {"BTCUSDT": 5.0} and orders == [[], []] and book(ws, A2) == book(ws, B) == book(ws, O) == {}, "① 多個帳戶、全是 Blave 的:同樣不歸零、之後不送反向單,別家照歸零", (kept, orders, book(ws, A2), book(ws, B)))
for m in ("unknown", "filled_then_died"):
    ws = all_the_bots(m, tw=True)
    first = get(ws, "sim/president.json")
    put(ws, "sim/president.json", {k: v for k, v in first.items() if k != "mode"})
    r = press(ws)
    kept = book(ws, "president")
    ok = told(ws, "TMF", 5)
    os.remove(os.path.join(ws, "state/HALT"))
    orders = [reconcile_round(ws, "president") for _ in range(2)]
    check(first["positions"]["TMF"]["size"] == 0 and r.returncode == 1 and kept == {"TMF": 5.0} and ok is True and orders == [[], []] and book(ws, "president") == {} and not get(ws, PARK),
          f"① 統一(口數、查不到單號)同樣情形({m}):用戶說成交 5 口後帳本 0,不送買單", (first, kept, ok, orders, book(ws, "president"), errs(ws), r.out[-300:]))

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
DIE = [("manager/flatten.py", "            if venue_of(vid) == venue_traits.CAPITAL and isinstance(result, dict) and not lots_row:\n",
        "            if os.path.exists('sim/die'):\n                os._exit(9)\n            if venue_of(vid) == venue_traits.CAPITAL and isinstance(result, dict) and not lots_row:\n")]
ws = make(ALL, seed={B: 1, O: 1, A2: 1}, patch=DIE)
put(ws, "sim/die", 1)
press(ws, "--account", B)
os.remove(os.path.join(ws, "sim/die"))
os.remove(os.path.join(ws, f"state/accounts/{B}/HALT"))   # finished by the reconciler: a second press would empty the book over a double booking
marked, orders = get(ws, PARK), reconcile_round(ws, B)
check(marked and orders == [] and left(ws, B) == 4 and sent(ws, B) == 1 and book(ws, B) == {} and not get(ws, PARK), "⑤ 記了帳、標記還沒拿掉就死:不重複記", (marked, orders, book(ws, B), get(ws, PARK)))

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

# …and Windows refuses to delete the file while another process reads it
BUSY = [("manager/flatten.py", "import importlib\nimport inspect\n", "import importlib\nimport inspect\n_rm, _no = os.remove, [%d]\ndef _busy(path, *a, **k):\n"
         "    if str(path).endswith('order_unconfirmed.json') and _no[0] > 0:\n        _no[0] -= 1\n        raise PermissionError(13, 'in use')\n    return _rm(path, *a, **k)\nos.remove = _busy\n")]
with open(os.path.join(ROOT, "lib", "winreplace.py"), encoding="utf-8") as f:
    line = re.search(r"(?m)^REPLACE_RETRY_DELAYS = .*$", f.read()).group(0)
WAITS = [("lib/winreplace.py", line, "REPLACE_RETRY_DELAYS = (0.01, 0.01, 0.01)")]   # Windows': none elsewhere
for tw, a, key in ((False, B, "BTCUSDT"), (True, "president", "TMF")):
    name = "統一" if tw else "加密"
    ws = all_the_bots(None, tw=tw, patch=[(f, x, y % 3) for f, x, y in BUSY] + WAITS)
    check(ws_out[ws].returncode == 0 and not errs(ws) and not get(ws, PARK) and book(ws, a) == {}, f"⑦ 刪標記時檔案正被讀一下:重試就刪掉,照樣算平完({name})", (errs(ws), get(ws, PARK)))
    ws = all_the_bots(None, tw=tw, patch=[(f, x, y % 999) for f, x, y in BUSY])
    ws2 = all_the_bots(None, tw=tw, patch=[(f, x, y % 1) for f, x, y in BUSY])   # no retry in the lib: the end of the close tries again
    check(ws_out[ws2].returncode == 0 and not get(ws2, PARK), f"⑦ …平倉結束前再試一次({name})", get(ws2, PARK))
    stuck, last = get(ws, PARK), get(ws, "state/last_flatten.json")
    check(stuck and ws_out[ws].returncode == 0 and last["ok"] is True and not last["unconfirmed"] and not errs(ws), f"⑦ 一直刪不掉、那筆已經記帳:不說成結果不明,算平完({name})", (stuck, last, errs(ws)))
    os.remove(os.path.join(ws, "state/HALT"))
    check(reconcile_round(ws, a) == [] and book(ws, a) == {} and not get(ws, PARK), f"⑦ …下一輪對帳自己拿掉,不扣住那個標的({name})", (get(ws, PARK), book(ws, a)))

ws = all_the_bots("reject", patch=[(f, x, y % 999) for f, x, y in BUSY])
check(get(ws, PARK) and [e for e in errs(ws) if e.get("kind") == "order_unconfirmed"] and get(ws, "state/last_flatten.json")["ok"] is False, "⑦ 被拒的那筆標記刪不掉:沒記過帳、標的還扣著,照寫一列", (get(ws, PARK), errs(ws)))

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
       for v, t in libs.items() if "def resolve_unknown_order" in t and v not in ("hyperliquid", "coinw")}   # these add it by themselves: tests/check_order_hyperliquid.py, check_coinw_lib.py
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
# an order sent again under a new id (Hyperliquid: the first proven not to have landed): one mark, the new one's
class Lookup:
    resolve_unknown_order = None


flatten._arm_mark("hyperliquid", Lookup, "ETHUSDT", "ETHUSDT", -1, 2.0)
guard.audit("order_attempt", intent="reduce", client_order_id="first")
guard.audit("hl_resend", intent="reduce", client_order_id="second")
mine = [e["client_order_id"] for e in pf._unconfirmed.load().values() if e["key"] == "ETHUSDT"]
flatten._drop_mark()
check(mine == ["second"] and not [e for e in pf._unconfirmed.load().values() if e["key"] == "ETHUSDT"], "⑨ 換單號重送:只留新單號的標記,舊的拿掉,平完都沒有", mine)
# a close parked before the book row was last set is in that row already, whoever set it (write-off, close_symbol)
json.dump({"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {}}, open("manager/ledger_seed.json", "w"))
for key, reduce_only, want in (("SOLUSDT", True, {}), ("ADAUSDT", False, {"ADAUSDT": ("short", 5.0)})):
    u = pf._unconfirmed
    pid = u.park(key, u.OrderOutcomeUnknown("x", venue="binance", venue_symbol=key, client_order_id=f"c-{key}"), -500.0, reduce_only, sign=-1)
    pf.zero_ledger_symbols({key}, venue="binance")
    pf._settle_parked(query=lambda e: (5.0, 100.0) if e["key"] == key else None)
    got = {k: (v.get("side"), v.get("qty")) for k, v in pf.ledger_positions("binance").items() if k == key and v.get("qty")}
    check(got == want and pid not in u.load(), f"⑨ 帳本歸零之後才查到更早送的單:{'平倉單不再扣一次' if reduce_only else '開倉單照記'}", got)
# a close that could not be parked at once (close-all held the file) and is parked after close-all zeroed the book
u, real_park = pf._unconfirmed, pf._unconfirmed.park
u.park = lambda *a, **k: (_ for _ in ()).throw(TimeoutError("held"))
pf.park_or_halt("DOTUSDT", "binance", u.OrderOutcomeUnknown("x", venue="binance", venue_symbol="DOTUSDT", client_order_id="c-DOT"), -200.0, True, sign=-1)
u.park = real_park
pf.zero_ledger_symbols({"DOTUSDT"}, venue="binance")
waiting = pf._retry_parks()
parked = [e["key"] for e in u.load().values() if e["key"] == "DOTUSDT"]
pf._settle_parked(query=lambda e: (2.0, 100.0) if e["key"] == "DOTUSDT" else None)
got = {k: v.get("qty") for k, v in pf.ledger_positions("binance").items() if k == "DOTUSDT" and v.get("qty")}
check(waiting == set() and parked == ["DOTUSDT"] and got == {}, "⑨ 平倉單歸零之後才停放得進去:時間照當時送的,不再扣,帳本留在 0", (waiting, parked, got))
# …but a row re-based to what is left (one contract month settled) still holds what the close sold
u = pf._unconfirmed
pid = u.park("TMF", u.OrderOutcomeUnknown("x", venue="president", venue_symbol="TMF"), -2.0, True, sign=-1, manual=True)
pf._rebase_ledger_symbol("TMF", "president", None, qty=3)
u.resolve("TMF", 2, 20000.0, park_id=pid)
got = pf.ledger_positions("president")["TMF"]
check((got["side"], got["qty"]) == ("long", 1.0), "⑨ 帳本改成剩下的 3 口(別的月份結算)之後,更早送的 2 口平倉照扣", got)
# another account's row: only a bound account's. A hand-wired venue in the shared file is this account's to ask about
os.environ["BLAVE_ACCOUNT"] = "okx"
with open(".env", "w") as f:
    f.write("blave_api_key=x\nOKX_API_KEY=a\nOKX_SECRET_KEY=b\nBINANCE_API_KEY=a\nBINANCE_SECRET_KEY=b\n")
got = [pf._other_accounts_park({"venue": v}) for v in ("binance", "okx", "mexc", None)]
del os.environ["BLAVE_ACCOUNT"]
check(got == [True, False, False, False], "⑨ 別的帳戶的在途單只認有綁定的帳戶", got)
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
for n, net in ((2, "1"), (3, "1"), (2, None), (3, None)):   # None = mainnet, open on the desktop from 0.2.8
    for _ in range(4 if net else 1):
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
        env = {**ENV, "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_AGENT_LOCAL": "1", **({"BLAVE_HL_TESTNET": net} if net else {}), "BLAVE_HL_STDIN": "1", "BLAVE_PRESIDENT_STDIN": "1"}
        r = subprocess.run([sys.executable, "manager/flatten.py", "--close-id", "ca1"], cwd=ws, env=env, input=(line + "\n") * 2, capture_output=True, text=True, timeout=120)
        out = r.stdout + r.stderr
        for d, _s, fs in os.walk(ws):
            for x in fs:
                if not x.endswith((".py", ".pyc")):
                    with open(os.path.join(d, x), encoding="utf-8", errors="replace") as f:
                        out += f.read()
        own = all(get(ws, f"sim/{a}.json").get("held") == [ADDR[a]] for a in accts)
        if r.returncode or any(left(ws, a) for a in accts) or not own or any(k in out for k in [*KEY.values(), "p-made-up"]):
            bad.append((n, net, r.returncode, {a: left(ws, a) for a in accts}, own, errs(ws), r.stderr[-600:]))
check(not bad, "⑩ 電腦版 2、3 個 Hyperliquid 帳戶(測試網各 4 次、主網各 1 次):全部平掉、各拿自己的金鑰,金鑰不在任何檔或輸出裡", bad[:1])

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
os.chdir(tmp)
guard._relayed.clear()
for a in (B, O):   # two passes handed out and not used; the user pressed again for the second
    os.makedirs(f"state/accounts/{a}", exist_ok=True)
    json.dump({"ts": 5.0 if a == B else 9.0}, open(f"state/accounts/{a}/close_all_pass.json", "w"))
    guard._relayed[a] = 5.0
guard.revoke_relayed_passes()
kept = [a for a in (B, O) if os.path.exists(f"state/accounts/{a}/close_all_pass.json")]
os.chdir(ROOT)
check(kept == [O], "⑪ 只刪自己發的那張,用戶後來按的留著", kept)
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
# Windows' venv launcher, acted out: a parent that only waits for the real python, and ends with it (the launcher's job)
ws = make(ALL, modes={B: {"mode": "slow_prep"}}, max_s=12, seed={B: 1, O: 1, A2: 1},
          patch=[("manager/flatten.py", "    cmd = [sys.executable, os.path.abspath(__file__)", "    cmd = ['/bin/sh', '-c', '\"$0\" \"$@\"; exit $?', sys.executable, os.path.abspath(__file__)"),
                 ("manager/flatten.py", 'if __name__ == "__main__":\n', 'if __name__ == "__main__":\n    if "--account" in sys.argv:\n        import threading\n        def _job(up=os.getppid()):\n'
                  '            while os.getppid() == up:\n                time.sleep(0.05)\n            os._exit(1)\n        threading.Thread(target=_job, daemon=True).start()\n')])
r = press(ws)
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

DENY = "\n\ndef _denied(self):\n    raise PermissionError(5, 'Access is denied')\n\n\nimport subprocess as _sp\n_sp.Popen.kill = _denied\n"
ws = make(ALL, modes={B: {"mode": "slow_prep"}}, max_s=36, seed={B: 1, O: 1, A2: 1},
          patch=[("manager/flatten.py", "FLATTEN_RETRY_S = 1\n", "FLATTEN_RETRY_S = 1" + DENY)])
r = press(ws, wait=False)   # not read to the end: the one still running holds its output open
try:
    over = r.wait(timeout=60) is not None
except subprocess.TimeoutExpired:   # it waits for a process nobody stopped
    over = False
with open(os.path.join(ws, f"sim/{B}.json.pid")) as f:
    pid = int(f.read())
try:
    os.kill(pid, 9)
    alive = True
except ProcessLookupError:
    alive = False
why = [e["error"] for e in errs(ws) if e.get("account") == B and e["symbol"] == "*"]
r.communicate(timeout=60)
check(alive and over and left(ws, A2) == 4 and sent(ws, B) == 0 and len(why) == 1 and "could not be stopped" in why[0] and get(ws, "state/last_flatten.json")["done_at"],
      "⑬ 停不掉的那一支:不無限等它,整台照樣收尾,那一家寫明還沒停", (alive, over, left(ws, A2), sent(ws, B), errs(ws)))
check(over and sent(ws, O) == 0 and left(ws, O) == 5 and [(e["symbol"], "another close was still running" in e["error"]) for e in errs(ws) if e.get("account") == O] == [("*", True)],
      "⑬ …它還抓著沒編號帳戶共用的那把鎖:下一個沒編號的不送單、部位留著、寫一列", (over, sent(ws, O), left(ws, O), errs(ws)))

# ── ⑭ one process, several venues: the TW brokers after the exchanges ──
got = flatten._venues({"CAPITAL_API_KEY": "a", "president_account": "1", "OKX_API_KEY": "a", "BINANCE_API_KEY": "a", "STOCKCOIN_API_KEY": "a"})
check(got == ["binance", "okx", "stockcoin", "capital", "president"], "⑭ 沒新增帳戶、綁好幾家:台灣券商最後平", got)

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
