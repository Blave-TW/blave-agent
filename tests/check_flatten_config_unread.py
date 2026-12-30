"""全部平倉 while manager/portfolio_config.json does not read (half a file, not an object, locked): the bot's own book is
closed as usual when something else vouches for it, the user's part is never sent, and what could not be told is said.

The real manager/flatten.py on fake exchanges (tests/_flatten_world.py), no network."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, errs, get, left, make, press, put, sent  # noqa: E402

B, O, A2 = "binance", "okx", "okx__a2"
CONFIG = "manager/portfolio_config.json"
HALF = '{"self_ledger": true, "excha'
BROKEN = {"半份": HALF, "空檔": "", "清單": '["a"]', "空清單": "[]", "null": "null", "鎖住": None}
SEEDED, AFTER, BEFORE = "2026-11-01T00:00:00", "2026-11-05T00:00:00", "2026-10-20T00:00:00"
ROUND = {"ts": AFTER, "own_only": True, "ledger": {}, "target": {}, "actual": {}, "orders": []}
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


def text(ws, rel, s, mode="w"):
    with open(os.path.join(ws, rel), mode, encoding="utf-8") as f:
        f.write(s)


def bought(ws, account, qty, venue=None):
    """The bot's own fill since the baseline."""
    text(ws, "manager/orders.jsonl", json.dumps({"ts": "2026-11-03T00:00:00", "symbol": "BTCUSDT", "exchange": venue or account, "account": account, "legs": [
        {"signed_diff": qty * 100.0, "signed_qty": float(qty)}]}) + "\n", "a")


def broken(ws, how):
    if how is None:
        os.chmod(os.path.join(ws, CONFIG), 0)
    else:
        text(ws, CONFIG, how)


def world(how=HALF, mark=False, last=ROUND, accounts=(B,), seed=True, **kw):
    """The bot bought 2 of each account's 5. mark = the baseline is the reconciler's own (else the runtime's first save)."""
    ws = make(list(accounts), **kw)
    put(ws, "manager/credentials.ui.json", {"ids": list(accounts)})
    put(ws, CONFIG, {"self_ledger": True, "exchanges": {}})
    if seed:
        put(ws, "manager/ledger_seed.json", {"seeded_at": SEEDED, "symbols": {}, **({"own_only_basis": 1} if mark else {})})
    for a in accounts:
        bought(ws, a, 2, a.split("__")[0])
        if last is not None:
            put(ws, f"manager/accounts/{a}/last_reconcile.json" if "__" in a else "manager/last_reconcile.json", last)
    if how != "good":
        broken(ws, how)
    return ws


def book(ws, account=B):
    code = f"import json, lib.portfolio as p\nprint(json.dumps({{k: v['qty'] for k, v in p.ledger_positions({account!r}).items() if v['qty']}}))"
    r = subprocess.run([sys.executable, "-c", code], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-500:]


def ok(ws):
    return get(ws, "state/last_flatten.json", {}).get("ok")


def said(ws):
    return [(e["symbol"], e["error"][:60]) for e in errs(ws)]


# how the pages, the desktop app and the notifications know the two sentences (all three languages)
NONE = ("close-all: 沒有平倉：讀不到下單", "close-all: 没有平仓：读不到下单", "close-all: Nothing was closed:")
MORE = ("close-all: 可能沒平完：讀不到下單", "close-all: 可能没平完：读不到下单", "close-all: May not be fully closed:")

# all three fit the 200 characters the file keeps, prefix and all
said_as = subprocess.run([sys.executable, "-c", "import json, manager.flatten as f; print(json.dumps(f._CONFIG_SAY))"], cwd=make([B]), env=ENV, capture_output=True, text=True)
SAY = json.loads(said_as.stdout.strip().splitlines()[-1]) if said_as.returncode == 0 else {}
check([[("close-all: " + s).startswith(w) and len("close-all: " + s) <= 200 for s, w in zip(SAY.get(k, {}).values(), starts)] for k, starts in (("none", NONE), ("more", MORE))]
      == [[True] * 3] * 2, "兩句三種語言的開頭與長度", said_as.stderr[-300:] or SAY)


def row(ws, starts):
    """The one row is the whole account's, of the kind printed as it is, and opens as the sentence meant."""
    e = errs(ws)[0]
    return e["symbol"] == "*" and e.get("kind") == "close_book_unclear" and e["error"].startswith(starts)


def seen(ws, r, account=B):
    return (left(ws, account), sent(ws, account), book(ws, account), ok(ws), r.returncode, said(ws), r.out[-500:])


ws = world("good")
r = press(ws)
check(left(ws, B) == 3 and book(ws) == {} and ok(ws) is True and not errs(ws), "設定檔好的:平 Blave 的 2,用戶的 3 留著", seen(ws, r))

# ── the book is vouched for: same result as with a good file, nothing to say ──
for name, how in BROKEN.items():
    if how is None and os.geteuid() == 0:   # root reads a locked file
        continue
    for mark in (False, True):
        ws = world(how, mark)
        r = press(ws)
        check(left(ws, B) == 3 and sent(ws, B) == 1 and book(ws) == {} and ok(ws) is True and r.returncode == 0 and not errs(ws),
              f"{name}、基準{'是對帳器記的' if mark else '是第一次存金額時記的'}、上一輪對過帳本:只平 Blave 的 2", seen(ws, r))

# ── the round itself, not a made-up record of one ──
ws = world("good", last=None)
code = ("import lib.portfolio as p, lib.account_binance as acct\n"
        "p.reconcile(lambda: {r['symbol']: {'side': r['side'], 'size': r['size'] * 100.0} for r in acct.get_positions({})}, lambda *a, **k: False, threshold=1)\n")
subprocess.run([sys.executable, "-c", code], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
last = get(ws, "manager/last_reconcile.json", {})
for f in ("manager/order_errors.json",):
    if os.path.exists(os.path.join(ws, f)):
        os.remove(os.path.join(ws, f))
broken(ws, HALF)
r = press(ws)
check(last.get("own_only") is True and left(ws, B) == 3 and book(ws) == {} and ok(ws) is True and not errs(ws), "對帳器真的跑過一輪、之後設定檔才壞:只平 Blave 的 2", (last, seen(ws, r)))

# ── the baseline's own mark is enough to close by; that the machine is on its own book is not known, so it is said ──
for name, last in (("沒有上一輪的紀錄", None), ("上一輪是整個帳戶都管的", {k: v for k, v in ROUND.items() if k not in ("own_only", "ledger")})):
    ws = world(mark=True, last=last)
    r = press(ws)
    check(left(ws, B) == 3 and book(ws) == {} and ok(ws) is False and len(errs(ws)) == 1 and row(ws, MORE),
          f"{name}、基準有記號:平 Blave 的 2,寫一列請用戶核對、不算平完", seen(ws, r))

# ── nothing vouches for the book: nothing is sent, and the reason is said ──
for name, kw in (("沒有基準", {"seed": False}), ("沒有上一輪的紀錄", {"last": None}),
                 ("上一輪比基準早", {"last": {**ROUND, "ts": BEFORE}}),
                 ("上一輪還在等基準", {"last": {**ROUND, "needs_baseline": {"reason": "confirming"}}}),
                 ("上一輪是整個帳戶都管的", {"last": {k: v for k, v in ROUND.items() if k != "own_only"}}),
                 ("上一輪沒讀到帳本", {"last": {k: v for k, v in ROUND.items() if k != "ledger"}}),
                 ("上一輪的紀錄是清單", {"last": [1]})):
    ws = world(**kw)
    r = press(ws)
    check(left(ws, B) == 5 and sent(ws, B) == 0 and ok(ws) is False and r.returncode == 1 and len(errs(ws)) == 1
          and row(ws, NONE) and not any(w in errs(ws)[0]["error"] for w in ("baseline", "stopped")), f"{name}:一張都不送,寫一列說為什麼", seen(ws, r))
# ── whose row it is: one account bound is named (a paper account's is told apart from real money by it) ──
for accounts, want in (((B,), B), (("paper",), "paper"), ((B, O), "*")):
    for kw, starts in (({"last": None}, NONE), ({"last": None, "mark": True}, MORE)):
        ws = world(accounts=accounts, **kw)
        r = press(ws)
        check([e["exchange"] for e in errs(ws)] == [want] and row(ws, starts), f"那一列寫的是哪個帳戶,綁 {'、'.join(accounts)}:{want}", (errs(ws), r.out[-500:]))
ws = world()
text(ws, "manager/last_reconcile.json", '{"ts": "2026-11-05T00:0')
r = press(ws)
check(left(ws, B) == 5 and ok(ws) is False and len(errs(ws)) == 1 and "stopped" not in errs(ws)[0]["error"], "上一輪的紀錄也只剩半份:一張都不送", seen(ws, r))
ws = world()
put(ws, "manager/ledger_seed.json", {**get(ws, "manager/ledger_seed.json"), "venue_reset": {B: "2026-11-06T00:00:00"}})
bought(ws, B, 2)
r = press(ws)
check(left(ws, B) == 5 and ok(ws) is False and len(errs(ws)) == 1 and "stopped" not in errs(ws)[0]["error"], "上一輪之後帳本重新開始過(換了帳戶):一張都不送", seen(ws, r))

# ── close-and-unbind waits on ok: never flat on a machine that may trade the whole account ──
for name, last, flat in (("上一輪對過帳本", ROUND, True), ("不知道是不是整個帳戶都管", None, False)):
    ws = world(mark=True, last=last)
    r = press(ws, "--venues", B, "--request-id", "r1")
    check(left(ws, B) == 3 and get(ws, "state/last_flatten.json")["request_id"] == "r1" and ok(ws) is flat, f"平倉後解除,{name}:{'算平完' if flat else '不算平完'}", seen(ws, r))

# ── two exchanges in one process, every strategy but one on the second: 全部平倉 closes Blave's part on both, one named on that one ──
for only, left_o in (((), 3), ((B,), 5)):
    ws = world("good", accounts=(B, O), mark=True)
    put(ws, CONFIG, {"self_ledger": True, "exchanges": {"a1": ["okx"], "b1": O, "c1": O}})
    r = press(ws, *(("--venues", *only) if only else ()))
    check((left(ws, B), left(ws, O), book(ws), ok(ws)) == (3, left_o, {}, True), f"兩家都連著,{'只平 ' + only[0] if only else '全部平倉'}:各平 Blave 的 2", seen(ws, r))

# ── the account does not hold what the book says / holds more ──
ws = world()
put(ws, f"sim/{B}.json", {"positions": {"BTCUSDT": {"side": "long", "size": 1}}})
r = press(ws)
check(left(ws, B) == 0 and sent(ws, B) == 1, "帳戶只剩 1:只平 1,不多送", seen(ws, r))
ws = world()
put(ws, f"sim/{B}.json", {"positions": {"BTCUSDT": {"side": "short", "size": 4}}})
r = press(ws)
check(left(ws, B) == 4 and sent(ws, B) == 0, "帳戶是用戶自己的反向部位:不碰", seen(ws, r))

# ── several accounts: each by its own book and its own last round ──
ws = world(accounts=(B, O, A2))
r = press(ws)
check([left(ws, a) for a in (B, O, A2)] == [3, 3, 3] and not errs(ws) and r.returncode == 0, "三個帳戶:各平自己的 2", ([left(ws, a) for a in (B, O, A2)], said(ws), r.out[-500:]))
ws = world(accounts=(B, O, A2))
os.remove(os.path.join(ws, f"manager/accounts/{A2}/last_reconcile.json"))
r = press(ws)
check([left(ws, a) for a in (B, O, A2)] == [3, 3, 5] and [e.get("account") for e in errs(ws)] == [A2], "其中一個沒有上一輪的紀錄:只有它不平、只有它一列",
      ([left(ws, a) for a in (B, O, A2)], errs(ws), r.out[-500:]))


# ── a book row from before books were per venue names none ──
def old_row(how, accounts, ui=None, fills=(), last=ROUND, mark=False, since=None, no_disk=False):
    ws = world("good", mark, last=last, accounts=accounts)
    os.remove(os.path.join(ws, "manager/orders.jsonl"))
    for a in fills:
        bought(ws, a, 1)
    seed = {**get(ws, "manager/ledger_seed.json"), "symbols": {"BTCUSDT": {"size": 200.0, "qty": 2.0, "ts": "2026-11-02T00:00:00"}}}
    put(ws, "manager/ledger_seed.json", {**seed, **({"account_seeded_at": since} if since else {})})
    if ui:
        put(ws, "manager/amounts.ui.json", {"amounts": {n: 1 for n in ui}, "exchanges": ui})
        put(ws, CONFIG, {"self_ledger": True, "exchanges": ui})
    if how != "good":
        broken(ws, how)
    if no_disk:
        text(ws, "lib/portfolio.py", "\n\ndef _save_ledger_seed(seed):\n    raise OSError(28, 'No space left on device')\n", "a")
    r = press(ws)
    return ws, r, [left(ws, a) for a in accounts]


T3, OKX2 = (B, O, "bybit"), (O, A2)
for name, accounts, kw in (("三家、說不出是哪一家", T3, {}), ("三家、成交紀錄只指向一家、可是讀不到路由", T3, {"fills": (O,)}),
                           ("三家、只有基準的記號", T3, {"last": None, "mark": True}), ("三家、認領寫不進硬碟", T3, {"ui": {"s": O}, "no_disk": True})):
    ws, r, held = old_row(HALF, accounts, **kw)
    check(held == [5] * 3 and ok(ws) is False and r.returncode == 1 and len(errs(ws)) == 1 and row(ws, NONE), f"帳本有一列沒寫交易所,{name}:一張都不送,寫一列說為什麼", (held, seen(ws, r)))
ws, r, held = old_row(HALF, OKX2)
check(held == [5, 5] and ok(ws) is False and sorted(e.get("account") for e in errs(ws)) == [O, A2] and all("沒有平倉：讀不到下單" in e["error"] for e in errs(ws)),   # a row lost to the other account's write comes back at the end, quoted
      "帳本有一列沒寫交易所,同一家兩個帳戶:一張都不送,各寫一列", (held, seen(ws, r, O)))
ws, r, held = old_row(HALF, OKX2, since={A2: "2026-11-04T00:00:00"})
check(held == [5, 5] and [e.get("account") for e in errs(ws)] == [O], "帳本有一列沒寫交易所,其中一個帳戶的基準比它晚:只有另一個說不出來", (held, seen(ws, r, O)))
ws, r, held = old_row(HALF, (B,))
check(held == [3] and ok(ws) is True and not errs(ws), "帳本有一列沒寫交易所、只綁一家:就是那一家的,照平", (held, seen(ws, r)))
for how in ("good", HALF):
    ws, r, held = old_row(how, T3, ui={"s": O}, fills=(O,))
    check(held == [5, 2, 5] and ok(ws) is True and not errs(ws), f"帳本有一列沒寫交易所、頁面存過路由、成交紀錄只有 OKX({'設定檔好的' if how == 'good' else '半份'}):只平 OKX 的 3", (held, seen(ws, r)))


# ── a line of the order log is lost: what the book may miss is checked as with a good file ──
def lost_line(how, **kw):
    ws = world(how, **kw)
    text(ws, "manager/orders.jsonl", '{"ts": "2026-11-04T00:00:00", "action": "BUY", "symbol": "BTCUSDT", "leg\n', "a")
    r = press(ws)
    return left(ws, B), sent(ws, B), ok(ws), [(e["symbol"], e["exchange"], e.get("kind")) for e in errs(ws)]


want = lost_line("good")
check(want[0] == 5 and want[3] == [("BTCUSDT", B, "close_book_unclear")], "成交紀錄少一筆、設定檔好的:分不出來就不平", want)
got = lost_line(HALF)
check(got == want, "成交紀錄少一筆、設定檔半份:一樣不平、說一樣的話", (got, want))


def venue(how, accounts=(B,), ids=None, ui=None, env_extra=""):
    """The exchange a process for no account reads the book of."""
    ws = make(list(accounts))
    if ids is not None:
        put(ws, "manager/credentials.ui.json", {"ids": ids})
    if ui is not None:
        put(ws, "manager/amounts.ui.json", {"amounts": {n: 1 for n in ui}, "exchanges": ui})
        put(ws, CONFIG, {"exchanges": ui})
    text(ws, ".env", env_extra, "a")
    if how != "good":
        broken(ws, how)
    r = subprocess.run([sys.executable, "-c", "import lib.portfolio as p; print(p.book_venue())"], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else r.stderr[-500:]


PRES = "president_account=1\npresident_password=2\n"
for name, kw, want in (("一家", {"ids": [B]}, B), ("一家、沒有綁定清單", {}, B), ("台灣券商", {"accounts": (), "ids": ["president"], "env_extra": PRES}, "president"),
                       ("台灣券商、沒有綁定清單", {"accounts": (), "env_extra": PRES}, "None"),
                       ("兩家、頁面存過路由", {"accounts": (B, O), "ids": [B, O], "ui": {"s": O}}, O),
                       ("券商跟交易所一起、路由是交易所", {"ids": ["president", B], "ui": {"s": B}, "env_extra": PRES}, "president")):
    got = [venue(how, **kw) for how in ("good", HALF)]
    check(got == [want, want], f"讀哪一家的帳本,{name}:設定檔壞掉時跟好的一樣", got)
check(venue(HALF, accounts=(B, O), ids=[B, O]) == "None", "兩家、哪裡都沒有路由:不猜", venue(HALF, accounts=(B, O), ids=[B, O]))

# ── a TW broker: which contract months are the bot's ──
def months(how, last=ROUND):
    ws = make([])
    put(ws, "manager/credentials.ui.json", {"ids": ["president"]})
    text(ws, ".env", PRES, "a")
    put(ws, CONFIG, {"self_ledger": True, "exchanges": {}})
    put(ws, "manager/ledger_seed.json", {"seeded_at": SEEDED, "symbols": {}})
    put(ws, "manager/last_reconcile.json", last)
    text(ws, "manager/orders.jsonl", json.dumps({"ts": "2026-11-03T00:00:00", "symbol": "TMF", "exchange": "president", "legs": [
        {"signed_diff": 2.0, "signed_qty": 2.0, "resolved_symbol": "TMFA7"}]}) + "\n")
    if how != "good":
        broken(ws, how)
    code = "import json, lib.portfolio as p\nprint(json.dumps({k: v and sorted(v) for k, v in p.book_months('president').items()} if p.book_months('president') is not None else None))"
    r = subprocess.run([sys.executable, "-c", code], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-500:]


good = months("good")
check(isinstance(good, dict) and good.get("TMF"), "台指期、設定檔好的:帳本說得出是哪個月", good)
check(months(HALF) == good, "台指期、設定檔半份:一樣說得出,不改用行事曆猜", (months(HALF), good))
check(months(HALF, last=[1]) is None, "台指期、沒有東西證明帳本可信:照舊不說", months(HALF, last=[1]))

# ── the notice of an unreadable file names the 全部平倉 button only where it closes (lib/portfolio._closes_by_hand) ──
def by_hand(ws, account=None):
    r = subprocess.run([sys.executable, "-c", "import json, lib.portfolio as p; print(json.dumps(p._closes_by_hand(p.book_venue())))"], cwd=ws,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, **({"BLAVE_ACCOUNT": account} if account else {})}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-300:]


WHOLE = {k: v for k, v in ROUND.items() if k != "own_only"}
for accounts in ((B,), (B, O, A2)):
    for name, kw, closes in (("上一輪對過帳本", {}, True), ("沒有上一輪、基準有記號", {"last": None, "mark": True}, True), ("上一輪是整個帳戶都管的、基準有記號", {"last": WHOLE, "mark": True}, True),
                             ("沒有上一輪", {"last": None}, False), ("上一輪是整個帳戶都管的", {"last": WHOLE}, False), ("沒有基準", {"seed": False}, False)):
        ws = world(accounts=accounts, **kw)
        ask = [by_hand(ws, a if len(accounts) > 1 else None) for a in accounts]
        press(ws)
        held = [left(ws, a) for a in accounts]
        check(ask == [not closes] * len(accounts) and held == [3 if closes else 5] * len(accounts), f"{name}、{len(accounts)} 個帳戶:叫不叫自己平,跟按下去的結果同一套", (ask, held, said(ws)))
for name, accounts, closes in (("三家", T3, False), ("只綁一家", (B,), True)):
    ws = world(accounts=accounts)
    os.remove(os.path.join(ws, "manager/orders.jsonl"))
    put(ws, "manager/ledger_seed.json", {**get(ws, "manager/ledger_seed.json"), "symbols": {"BTCUSDT": {"size": 200.0, "qty": 2.0, "ts": "2026-11-02T00:00:00"}}})
    had = get(ws, "manager/ledger_seed.json")
    ask = by_hand(ws)
    check(ask is True and get(ws, "manager/ledger_seed.json") == had, f"帳本有一列沒寫交易所,{name}:叫用戶自己平,問的時候不改帳本", ask)
    press(ws)
    check((left(ws, B) == 3) is closes, "…那顆鈕按下去" + ("平得掉(偏向安全的那一句)" if closes else "真的不平"), said(ws))

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
