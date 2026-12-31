"""A book row or a fill from before the machine had several accounts names no exchange: it is one account's, never each one's.

  A  全部平倉 (the real manager/flatten.py on fake exchanges, tests/_flatten_world.py)
  B  the reconciler's rounds: a strategy's exit and its entry (tests/_ledger_world.py)
  C  a settled park releases its own account's row only
  D  the old row goes once no account it may be on holds any: the reads follow_account takes, in each account's process
  E  the notice row ends with it, this account's only
No network. Run: .venv/bin/python tests/check_unplaced_rows.py
"""
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _ledger_world as w  # noqa: E402
from _flatten_world import ENV, ROOT, errs, get, left, make, press, put, sent  # noqa: E402

sys.path.insert(0, ROOT)
from lib import account_president, president_contracts as tw_contracts  # noqa: E402

B, O, A2, B2 = "binance", "okx", "okx__a2", "binance__a2"
SEEDED, ROWED, FILLED, LATER = "2026-11-01T00:00:00", "2026-11-02T00:00:00", "2026-11-03T00:00:00", "2026-11-04T00:00:00"
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


def fill(ws, qty, price=100.0, ts=FILLED, **who):
    with open(os.path.join(ws, "manager/orders.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": ts, "symbol": "BTCUSDT", **who, "legs": [{"signed_diff": qty * price, "signed_qty": float(qty)}]}) + "\n")


# ── A 全部平倉: each account holds 5, of which the unnamed record says 2 are the bot's ──
def flat(accounts, row=2.0, fills=(), since=None, gone=()):
    ws = make(list(accounts))
    put(ws, "manager/credentials.ui.json", {"ids": list(accounts)})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    seed = {"seeded_at": SEEDED, "own_only_basis": 1, "symbols": {}}
    if row is not None:
        seed["symbols"]["BTCUSDT"] = {"size": row * 100.0, "qty": row, "ts": ROWED}
    if since:
        seed["account_seeded_at"] = since
    put(ws, "manager/ledger_seed.json", seed)
    for qty, who in fills:
        fill(ws, qty, **who)
    for a in gone:
        put(ws, f"sim/{a}.json", {**get(ws, f"sim/{a}.json"), "positions": {}})
    r = press(ws)
    return ws, r


def held(ws, accounts):
    return [left(ws, a) for a in accounts]


def seen(ws, r, accounts):
    return held(ws, accounts), [(e.get("account"), e["symbol"], e["error"][:50]) for e in errs(ws)], get(ws, "state/last_flatten.json"), r.returncode, r.out[-400:]


def done(ws):
    return get(ws, "state/last_flatten.json", {}).get("ok")


for name, kw in (("一列基準", {}), ("一筆成交", {"row": None, "fills": ((2, {}),)}), ("歸零的基準之後一筆成交", {"row": 0.0, "fills": ((2, {}),)})):
    ws, r = flat((O, A2), **kw)
    check(held(ws, (O, A2)) == [3, 5] and sent(ws, A2) == 0 and done(ws) is True and not errs(ws),
          f"同一家兩個帳戶、沒寫交易所的{name}:只平原本帳戶的 2", seen(ws, r, (O, A2)))
ws, r = flat((O, A2), fills=((1, {"account": A2, "exchange": O}),))
check(held(ws, (O, A2)) == [3, 4] and done(ws) is True, "加開的帳戶自己有 1:各平各的", seen(ws, r, (O, A2)))
ws, r = flat((O, A2), since={O: LATER})
check(held(ws, (O, A2)) == [5, 5] and not errs(ws), "原本帳戶的基準比那一列晚:兩邊都不是 Blave 的,不平、也不用說", seen(ws, r, (O, A2)))

TWO = (B, O, A2)
for name, kw in (("一列基準", {}), ("一筆成交", {"row": None, "fills": ((2, {}),)})):
    ws, r = flat(TWO, **kw)
    check(held(ws, TWO) == [5, 5, 5] and done(ws) is False and r.returncode == 1
          and sorted((e.get("account") or e["exchange"], e["symbol"], e.get("kind")) for e in errs(ws)) == [(B, "BTCUSDT", "close_book_unclear"), (O, "BTCUSDT", "close_book_unclear")],
          f"兩家的原本帳戶、沒寫交易所的{name}、認不出是誰的:都不平,各寫一列,不算平完", seen(ws, r, TWO))
ws, r = flat(TWO, fills=((1, {"account": O, "exchange": O}),))
check(held(ws, TWO) == [5, 2, 5] and done(ws) is True and not errs(ws), "成交紀錄只有其中一家:算那一家的 2+1", seen(ws, r, TWO))
ws, r = flat(TWO, fills=((1, {"account": O, "exchange": O}), (1, {"account": B, "exchange": B})))
check(held(ws, TWO) == [5, 5, 5] and done(ws) is False, "成交紀錄兩家都有:都不平", seen(ws, r, TWO))
ws, r = flat(TWO, fills=((1, {"account": A2, "exchange": O}),))
check(held(ws, TWO) == [5, 5, 4] and done(ws) is False, "成交紀錄只有加開的帳戶:原本兩家還是認不出來,加開的平自己的 1", seen(ws, r, TWO))
ws, r = flat((B, O), fills=((1, {"account": "bybit", "exchange": "bybit"}),))
check(held(ws, (B, O)) == [5, 5], "成交紀錄指到已經沒連的那一家:都不平", seen(ws, r, (B, O)))


# 統一、永豐: the real account lib on a snapshot, since it leaves out every contract month the book does not name
TW_ENV = {"president": "president_account=1\npresident_password=2\n", "sinopac": "sinopac_api_key=vault:k\nsinopac_secret_key=vault:s\n"}
TW_KEY = {"president": account_president.account_tag("1"), "sinopac": "vault:k"}   # the login each worker says its snapshot is of
TW_ORDER = """
import json
def last_order_at(productid=None):
    return 0
def format_qty(env, symbol, qty, price=None):
    return str(qty)
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None, user_close=False):
    from lib import president_contracts as c
    snap = json.load(open("state/{vid}_account.json"))
    keep = [r for r in c.bot_rows(snap["positions"], snap["listed"], None, {{symbol: book_months}})[0] if r["root"] == symbol]
    assert len(keep) == 1, keep
    for r in snap["positions"]:
        if r["productid"] == keep[0]["productid"]:
            r["net"] -= qty if direction == "long" else -qty
    snap["sent"] = snap.get("sent", 0) + 1
    json.dump(snap, open("state/{vid}_account.json", "w"))
    return {{"executed_qty": float(qty), "avg_price": 100.0, "status": "filled", "resolved_symbol": keep[0]["productid"]}}
"""


def tw(vid, held):
    """OKX, its added account and `vid`. The book: 1 TXF that names no exchange, 1 MXF of `vid`'s. `held`: [(root, months from the front one, lots)]"""
    ws, now = make([O, A2]), time.time()
    y, m = tw_contracts.month_of(tw_contracts.front_month("TXF"))
    code = lambda root, n: tw_contracts.prod_id(root, y + (m + n - 1) // 12, (m + n - 1) % 12 + 1)
    with open(os.path.join(ws, "lib", f"order_{vid}.py"), "w") as f:
        f.write(TW_ORDER.format(vid=vid))
    shutil.copy(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager"))
    with open(os.path.join(ws, ".env"), "a") as f:
        f.write(TW_ENV[vid])
    put(ws, "manager/credentials.ui.json", {"ids": [O, A2, vid]})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, "state/sinopac_futures_enabled.json", {"at": 1})
    put(ws, "manager/ledger_seed.json", {"seeded_at": SEEDED, "own_only_basis": 1, "symbols": {
        "TXF": {"size": 1.0, "qty": 1.0, "ts": ROWED}, f"{vid}|MXF": {"size": 1.0, "qty": 1.0, "venue": vid, "symbol": "MXF", "ts": ROWED}}})
    put(ws, f"state/{vid}_account.json", {"ok": True, "read_at": now + 60, "query_started_at": now + 60, "key_fp": TW_KEY[vid], "equity": 1.0,
        "listed": {}, "positions": [{"root": root, "productid": code(root, n), "net": lots} for root, n, lots in held]})
    return ws, press(ws)


def tw_seen(ws, vid):
    snap = get(ws, f"state/{vid}_account.json")
    on_hold = subprocess.run([sys.executable, "-c", f"import json, lib.portfolio as p; print(json.dumps(sorted(p.unplaced_symbols({vid!r}))))"], cwd=ws,
                             env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, "BLAVE_ACCOUNT": vid, "PYTHONPATH": "."}, capture_output=True, text=True)
    return ([r["net"] for r in snap["positions"]], snap.get("sent", 0), done(ws), sorted((e["exchange"], e["symbol"], e.get("kind")) for e in errs(ws)),
            json.loads(on_hold.stdout or "null") if on_hold.returncode == 0 else on_hold.stderr[-300:])


for vid in TW_ENV:
    ws, r = tw(vid, [("TXF", 0, 2), ("MXF", 0, 2)])
    check(tw_seen(ws, vid) == ([2, 1], 1, False, [(vid, "TXF", "close_book_unclear")], ["TXF"]) and r.returncode == 1,
          f"{vid}:台指期的舊紀錄認不出是誰的、帳上有:不平、寫一列、不算平完、紀錄留著;自己的小台照平", (tw_seen(ws, vid), get(ws, "state/last_flatten.json"), errs(ws), r.out[-900:]))
    ws, r = tw(vid, [("MXF", 0, 2)])
    check(tw_seen(ws, vid) == ([1], 1, True, [], []), f"{vid}:帳上沒有台指期:算平完,不寫列,紀錄歸零", (tw_seen(ws, vid), errs(ws), r.out[-900:]))
    ws, r = tw(vid, [("TXF", 2, 2), ("MXF", 0, 2)])
    check(tw_seen(ws, vid) == ([2, 1], 1, True, [], []), f"{vid}:帳上只有遠月的台指期(Blave 不做那個月份):是用戶的,不動,算平完", (tw_seen(ws, vid), errs(ws), r.out[-900:]))


# ── B the reconciler ──
def rounds(accounts, target, row=True, log=(), holds=None, n=3):
    """{account: what its reconciler did}. The strategy's targets are 100 (original) / 300 (added), or flat."""
    seed = {"seeded_at": SEEDED, "own_only_basis": 1, "symbols": {"BTCUSDT": {"size": 100.0, "qty": 0.001, "ts": ROWED}} if row else {}}
    ws = w.make(accounts=accounts, seed=seed)
    w.put(ws, "strategies/good/state.json", {"symbol": "BTCUSDT", "position": target})
    for a, usd in (holds or {}).items():
        w.put(ws, f"acct_{a}.json", usd)
    for who in log:
        fill(ws, 0.001, w.PX, **who)
    out = {a: w.rounds(ws, a, n) for a in accounts}
    said = json.loads(w.raw(ws, "manager/order_errors.json") or b"[]")
    return out, [(e.get("account"), e["error"][:30]) for e in said if e["symbol"] == "BTCUSDT"]


for name, kw in (("基準", {}), ("成交", {"row": False, "log": ({},)})):
    out, said = rounds((B, B2), 0, holds={B: 500.0, B2: 500.0}, **kw)
    check(out[B]["sent"] == [-100.0] and out[B2]["sent"] == [] and out[B2]["book"] == {} and not said,
          f"策略出場、沒寫交易所的{name}:只有原本帳戶平 100", (out, said))
    out, said = rounds((B, B2), 1, holds={B: 100.0}, **kw)
    check(out[B]["sent"] == [] and out[B2]["sent"] == [300.0] and not said, f"策略做多、沒寫交易所的{name}:原本帳戶不再買,加開的買滿自己的 300", (out, said))
for target, name in ((0, "出場"), (1, "做多")):
    out, said = rounds((B, O), target, holds={B: 500.0, O: 500.0})
    check(out[B]["sent"] == [] and out[O]["sent"] == [] and not any(out[B]["result"] + out[O]["result"]) and len(said) == 2,
          f"兩家的原本帳戶、認不出是誰的、策略{name}:三輪都不買不賣,各說一次", (out, said))
out, said = rounds((B, O), 0, log=({"account": B, "exchange": B},), holds={B: 500.0, O: 500.0})
check(out[B]["sent"] == [-200.0] and out[O]["sent"] == [] and not said, "成交紀錄只有其中一家:那一家平 100+100,另一家不動", (out, said))
ws = w.make(accounts=(B,), seed={"seeded_at": SEEDED, "own_only_basis": 1, "symbols": {"BTCUSDT": {"size": 100.0, "qty": 0.001, "ts": ROWED}}})
w.put(ws, "strategies/good/state.json", {"symbol": "BTCUSDT", "position": 0})
w.put(ws, f"acct_{B}.json", 500.0)
got = w.rounds(ws, None, 2)
check(got["sent"] == [-100.0], "只有一個帳戶的機器:照舊平", got)


# ── C a settled park ──
def released(account):
    ws = make([O, A2])
    put(ws, "manager/order_errors.json", [{"symbol": "BTCUSDT", "exchange": O, "error": "x", "park_id": "77", "ts": FILLED, **a} for a in ({}, {"account": O}, {"account": A2})])
    r = subprocess.run([sys.executable, "-c", "import lib.portfolio as p; p.mark_park_released('77', True)"], cwd=ws, capture_output=True, text=True,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, **({"BLAVE_ACCOUNT": account} if account else {})})
    return [bool(e.get("released")) for e in errs(ws)] if r.returncode == 0 else r.stderr[-400:]


for account, want in ((None, [True, True, False]), (O, [True, True, False]), (A2, [False, False, True])):
    got = released(account)
    check(got == want, f"兩個帳戶的停放單同一個單號、{account or '沒寫帳戶的行程'}查到結果:只改自己那列", got)

# ── D it settles by itself ──
SIDED = """
import lib.venue_wiring as vw
plain, mode = positions, {"read": True, "net": None, "months": None}
def positions():
    out, v = plain(), acct()
    vw.READ_SIDES.clear()
    if mode["read"]:
        rows = {} if not v else {"BTCUSDT": {"long" if v > 0 else "short": abs(v) / PX}}
        vw.READ_SIDES.update(at=time.time(), rows={"BTCUSDT": mode["net"]} if mode["net"] else rows)
    if mode["months"]: pf._MANUAL_READ[A] = {"BTCUSDT": mode["months"]}
    return out if not mode["net"] else {}
rounds.__globals__["positions"] = positions
vw.position_margin = lambda venue=None: None
def errors(): return [{k: e.get(k) for k in ("account", "kind", "error", "released", "silent", "symbol")} for e in json.load(open("manager/order_errors.json"))] if os.path.exists("manager/order_errors.json") else []
def ours(): return sorted(e["account"] for e in errors() if e["kind"] == "book_unplaced" and not e["released"])
"""


def world(target=1, holds=None, env=None, symbol="BTCUSDT", accounts=(B, O)):
    ws = w.make(accounts=accounts, seed={"seeded_at": SEEDED, "own_only_basis": 1, "symbols": {symbol: {"size": 100.0, "qty": 0.001, "ts": ROWED}}})
    w.put(ws, "strategies/good/state.json", {"symbol": "BTCUSDT", "position": target})
    for a, usd in (holds or {}).items():
        w.put(ws, f"acct_{a}.json", usd)
    return ws


def go(ws, account, code):
    r = w.run(ws, account, SIDED + code + "\nresult = {'x': globals().get('result'), 'held': sorted(pf.unplaced_symbols()), 'ours': ours()}")
    return {**r["result"], "sent": r["sent"], "book": r["book"]}


def rests(ws, *accounts):
    return [go(ws, a, "")["held"] for a in accounts or (B, O)]


HELD, FREE = ["BTCUSDT"], []
ws = world(holds={B: 100.0})
got = [go(ws, B, "rounds(3, 70)"), go(ws, O, "rounds(3, 90)")]
check(got[0]["ours"] == [B] and got[1]["held"] == HELD and rests(ws) == [HELD, HELD] and not got[0]["sent"] + got[1]["sent"],
      "一個帳戶還有、另一個讀了三次都沒有:兩邊都留著、都不送單", got)
got = go(ws, B, "move(-100.0); rounds(1, 70); a = sorted(pf.unplaced_symbols()); rounds(1, 70); b = sorted(pf.unplaced_symbols()); "
                "rounds(1, 70); c = sorted(pf.unplaced_symbols()); rounds(3, 70); result = [a, b, c, errors()]")
check(got["x"][:2] == [HELD, HELD], "用戶平掉後第一、二次讀到沒有:還不歸零", got)
check(got["x"][2] == HELD and got["held"] == FREE, "第三次、還不到三分鐘:不歸零;滿了才歸零", got)
got = [got, go(ws, O, "rounds(1, 70)")]
check(rests(ws) == [FREE, FREE] and not got[-1]["ours"] and not any(g["sent"] for g in got), "兩邊都確認沒有:各自歸零、那一列收掉;策略還做多也不買,等新訊號", (got, rests(ws)))
w.put(ws, "strategies/good/state.json", {"symbol": "BTCUSDT", "position": 0}); go(ws, B, "rounds(2, 70)")
w.put(ws, "strategies/good/state.json", {"symbol": "BTCUSDT", "position": 1})
got = go(ws, B, "rounds(2, 70)")
check(got["sent"] == [100.0], "出場後的新訊號:照常買", got)


def both(code_b, code_o="rounds(3, 90)", **kw):
    """O reads none three times first, then B does `code_b`: is it still held in B?"""
    ws = world(**kw)
    return go(ws, O, code_o), go(ws, B, code_b), ws


got = both("rounds(3, 90)")
check(got[1]["held"] == FREE and got[0]["held"] == HELD, "兩邊都三次、滿三分鐘:後到的那邊當輪歸零", got)
check(go(got[2], O, "rounds(1, 5)")["held"] == FREE, "先到的那邊下一輪也歸零,不用等對方再讀", got)
got = both("rounds(1, 200)")
check(got[1]["held"] == HELD, "只讀到一次沒有:不歸零", got)
got = both("rounds(4, 40)")
check(got[1]["held"] == HELD, "四次、不滿三分鐘:不歸零", got)
got = both("rounds(2, 200)")
check(got[1]["held"] == HELD, "超過三分鐘、只有兩次:不歸零", got)
got = both("rounds(2, 90); mode['read'] = False; rounds(4, 90); result = sorted(pf.unplaced_symbols()); mode['read'] = True; rounds(1, 90)")
check(got[1]["x"] == HELD and got[1]["held"] == FREE, "中間讀不到的不算一次,讀得到了才補滿", got)
got = both("rounds(2, 90); mode['read'] = False; later(1000); mode['read'] = True; rounds(1, 0)")
check(got[1]["held"] == HELD, "中間斷了十五分鐘以上:重算", got)
got = both("rounds(2, 90); later(1000)")
got = [go(got[2], O, "rounds(3, 90)"), go(got[2], B, "rounds(1, 0)"), go(got[2], B, "rounds(3, 90)")]
check([g["held"] for g in got] == [HELD, HELD, FREE], "同上,另一個帳戶剛確認過:也重算,讀滿才歸零", got)
got = both("rounds(2, 90); move(50.0); rounds(1, 90); move(-50.0); rounds(2, 90)")
check(got[1]["held"] == HELD, "中間又有部位:重算", got)
got = both("move(-50.0); rounds(4, 90)")
check(got[1]["held"] == HELD, "反方向有部位:不算沒有", got)
got = both("mode['net'] = {'long': 0.001, 'short': 0.001}; rounds(4, 90)")
check(got[1]["held"] == HELD, "多空各一份、淨額是零:不算沒有", got)
got = both("mode['months'] = {'202701': 1.0, '202702': -1.0}; rounds(4, 90)")
check(got[1]["held"] == HELD, "帳本沒有的月份還有口數:不算沒有", got)
got = both("vw.position_margin = lambda venue=None: 'some'; rounds(4, 90); result = sorted(pf.unplaced_symbols()); rounds(8, 90)")
check(got[1]["x"] == HELD, "帳戶全空、保證金卻還有:三分鐘不算", got)
got = both("rounds(1, 1000); rounds(2, 90)")
check(got[1]["held"] == HELD, "另一個帳戶的確認已經過了十五分鐘:不歸零", got)
got = both("rounds(1, 90)")
check(got[1]["held"] == HELD, "另一邊讀了三次,這邊重新啟動後只有一次:不拿對方的當自己的", got)
got = both("pf._follow_wait = lambda *a: False; rounds(4, 90)")
check(got[1]["held"] == HELD, "「等新訊號」存不下來:不歸零", got)
ws = world(symbol="BTCUSDT@spot", target=0)
got = [go(ws, a, "rounds(4, 90)") for a in (O, B, O)]
check([g["held"] for g in got] == [["BTCUSDT@spot"]] * 3, "現貨:不會自己恢復", got)

ws = world(holds={B: 100.0})
got = [go(ws, B, "rounds(2, 5); result = errors()"), go(ws, B, "rounds(1, 5); result = errors()"), go(ws, O, "rounds(2, 5); result = errors()")]
check(len(got[0]["x"]) == 1 and len(got[1]["x"]) == 1 and got[1]["x"][0]["kind"] == "book_unplaced", "有部位的那個帳戶一列,重新啟動不再多一列", got)
check(got[2]["ours"] == [B], "帳戶沒有、也沒有策略要交易它:不寫", got)

# ── E its row ends with it, whatever settled it: this account's only (B and O are both original accounts) ──
def rows(ws):
    return [(e["account"], bool(e.get("released")), bool(e.get("silent"))) for e in errs(ws) if e.get("kind") == "book_unplaced"]


def told(target=0):
    """Both accounts hold some, both have their row. No strategy in: a fill of B's own would name whose the old row is."""
    ws = world(target, holds={B: 100.0, O: 100.0})
    go(ws, B, "rounds(1, 5)"), go(ws, O, "rounds(1, 5)")
    return ws


BOTH, ONE = [(B, False, False), (O, False, False)], [(B, True, False), (O, False, False)]
ws = told()
check(rows(ws) == BOTH, "兩個帳戶都有部位:各一列、都不是靜音的", rows(ws))
go(ws, B, "rounds(1, 5)"), go(ws, O, "rounds(1, 5)")
check(rows(ws) == BOTH, "還分不出來:兩列都留著,重新啟動也不多一列", rows(ws))
for how, code in (("全部平倉歸零", "pf.zero_ledger_symbols(['BTCUSDT'], A)"), ("重開帳本", "pf.reset_venue_book(A, 'unbound')"),
                  ("重做基準", "s = pf._load_ledger_seed(); s['account_seeded_at']['okx'] = s['seeded_at']; "
                              "pf._save_ledger_seed(pf._with_baseline(s, A, {}, {}, pf.datetime.utcnow().isoformat()))")):
    ws = told()
    got = go(ws, B, f"{code}; rounds(3, 5)")
    check(got["held"] == FREE and rows(ws) == ONE, f"{how}:自己那列標已解除,另一個帳戶那列不動", (got, rows(ws)))
    go(ws, O, "rounds(2, 5)")
    check(rows(ws) == ONE, f"{how}:另一個帳戶還分不出來,它那列照留", rows(ws))
ws = told(1)
fill(ws, 0.0, exchange=B, account=B)
got = [go(ws, B, "rounds(1, 5)"), go(ws, O, "rounds(1, 5)")]
check([g["held"] for g in got] == [FREE, FREE] and rows(ws) == [(B, True, False), (O, True, False)], "成交紀錄認得出是誰的:兩邊都收掉", (got, rows(ws)))
ws = world(0, holds={B: 100.0})
got = go(ws, B, "rounds(1, 5); real = pf.unplaced_symbols; pf.unplaced_symbols = lambda *a: set(); rounds(1, 5); a = ours(); "
                "pf.unplaced_symbols = real; rounds(2, 5); result = a")
check(got["x"] == [] and rows(ws) == [(B, True, False), (B, False, False)], "同一個行程裡又變回分不出來:再寫一列,不是靜音的", (got, rows(ws)))
ws = told()
cfg = get(ws, "manager/portfolio_config.json")
w.put(ws, "manager/portfolio_config.json", {**cfg, "self_ledger": False})
go(ws, B, "rounds(1, 5)")
check(rows(ws) == ONE, "改成照整個帳戶對帳:自己那列收掉", rows(ws))
got = go(ws, B, "result = [[k, ''.join(v), v[1]] for k, v in pf._UNPLACED_SAY.items()]")["x"]
check(all(len(t) <= 200 and t.endswith(last) for _, t, last in got) and got[0][1].startswith("先不買不賣：") and [last for *_, last in got] == ["每個帳戶都沒有這個標的，就會恢復。", "每个账户都没有这个标的，就会恢复。", " It resumes once no account holds this symbol."] and got[2][1].startswith("On hold: "), "三語都在 200 字內,標題切得出來", got)

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
