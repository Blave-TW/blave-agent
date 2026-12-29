"""「暫停並關閉部位」 pressed again before the open: a 永豐 or 統一 close that has not reported may be queued to the open, so a
second one is not sent beside it; after the open the reconciler's claim settles it, and one that never got there can be
closed. In session 永豐 waits for the reconciler's next read of the account, 統一 for nothing, and 群益 is as it was.

The real manager/flatten.py, lib/portfolio, lib/<broker>_vault and reconciler; only lib/account_<broker>.py,
lib/order_<broker>.py and the session clock are fakes, on an account holding 5 lots. Self-contained, no network."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BROKERS = {"capital": ("TM2611", "TM2611", "capital_api_key=1\ncapital_password=2\n"),
           "sinopac": ("TMF", "TMFK6", "sinopac_api_key=1\nsinopac_secret_key=2\n"),
           "president": ("TMF", "TMFK6", "president_account=1\npresident_password=2\n")}
ACCOUNT = '''
import json, time
def get_positions(env, book_months=None):
    n = json.load(open("sim.json"))["size"]
    return [{{"symbol": "{symbol}", "side": "long", "size": n, "mark_price": 100.0}}] if n else []
def get_account_id(env):
    return "1"
def get_query_started_at():
    return time.time() + 100
def snapshot_caught_up():
    return True, 0.0, 0.0
'''
ORDER = '''
import json, re
CAPITAL_FUT_RE = re.compile(r"^(MTX|TX|TM)(\\d{{2}})(0[1-9]|1[0-2])$")
ROOTS = FUT_ROOTS = ("TXF", "MXF", "TMF")
class SessionClosed(RuntimeError):
    pass
class EntryDeferred(RuntimeError):
    pass
SnapshotNotSettled = OrderNotConfirmed = EntryDeferred
def last_order_at(productid=None):
    return 0.0
def snapshot_caught_up(productid=None):
    return True, 0.0, 0.0
def format_qty(env, symbol, qty, price=None):
    return str(qty)
def _close(qty):
    """mode: None = filled and reported (before the open: taken, no report, queued); nosend = no report, never got there;
    cancelled = no fill, and the broker said so; reduced = 統一 0001, not an end; unknown = it never answered;
    a code = 統一 took it (0000) and refused it later with that code; part = 2 filled and the broker said the rest is over,
    partopen = 2 filled and nothing of the rest yet; none = the order lib answered nothing at all."""
    st = json.load(open("sim.json"))
    st["sent"] += 1
    if st["mode"] is None and st["shut"]:
        st["queue"].append(float(qty))
    elif st["mode"] is None:
        st["size"] -= float(qty)
    elif st["mode"] in ("part", "partopen"):
        st["size"] -= 2.0
    json.dump(st, open("sim.json", "w"))
    try:
        from lib.{venue}_vault import mark_order_sent
        mark_order_sent()
    except ImportError:   # 統一 keeps its marker in the order lib
        pass
    if st["mode"] is None and not st["shut"]:
        return float(qty), "filled", "Filled"
    if st["mode"] == "unknown":
        return 0.0, "unknown", None
    if st["mode"] in ("part", "partopen"):
        return 2.0, "filled", {{"part": "Cancelled", "partopen": "PartFilled"}}[st["mode"]]
    return 0.0, "sent", {{"cancelled": "Cancelled", "reduced": "Reduced"}}.get(st["mode"], st["mode"] if str(st["mode"]).isdigit() else "Submitted")
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    got, status, broker = _close(qty)
    if json.load(open("sim.json"))["mode"] == "none":
        return None
    return {{"executed_qty": got, "avg_price": 100.0, "status": status, "broker_status": broker, "statuscode": {{"Submitted": "0000", "Cancelled": "0002", "Reduced": "0001"}}.get(broker, broker), "resolved_symbol": "{contract}"}}
'''
ENV = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
base = tempfile.mkdtemp(prefix="flat-sj-preopen-", dir=os.environ.get("SCRATCHPAD") or None)
ENV.update(BLAVE_AGENT_HOME=base, BLAVECLAW_HOME=base, BLAVE_CLOCK_PROBE="0", https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9")
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[-700:]}"))
    fails += 0 if ok else 1


def put(ws, rel, doc):
    os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
    with open(os.path.join(ws, rel), "w") as f:
        json.dump(doc, f)


def get(ws, rel):
    try:
        with open(os.path.join(ws, rel)) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def world(venue, mode, shut):
    symbol, contract, env = BROKERS[venue]
    ws = tempfile.mkdtemp(dir=base)
    for d in ("manager", "state"):
        os.makedirs(os.path.join(ws, d))
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager"))
    for kind, text in (("account", ACCOUNT), ("order", ORDER)):
        with open(os.path.join(ws, "lib", f"{kind}_{venue}.py"), "w") as f:
            f.write(text.format(symbol=symbol, contract=contract, venue=venue))
    with open(os.path.join(ws, "lib", "tw_clock.py"), "a", encoding="utf-8") as f:   # the hour is the case's, not this machine's
        f.write("\n\ndef queued_until(now=None):\n    import json\n"
                "    return time.time() + 600 if json.load(open('sim.json'))['shut'] else None\n")
    with open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8") as f:
        src = f.read()
    # 群益 closes only from a Windows logon, this machine passes for one; the park baseline is the fake's position
    for a, b in (("def _capital_order_identity_ok():\n", "def _capital_order_identity_ok():\n    return True\n"),
                 ('\nif __name__ == "__main__":', "\n_real_reconciler = _reconciler\ndef _reconciler():\n    r = _real_reconciler()\n"
                  f"    r._president_nets = r._capital_nets = r._sinopac_nets = lambda root=None: {{{contract!r}: float(json.load(open('sim.json'))['size'])}}\n"
                  "    return r\n\nif __name__ == \"__main__\":")):
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    with open(os.path.join(ws, "manager", "flatten.py"), "w", encoding="utf-8") as f:
        f.write(src)
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write("blave_api_key=x\n" + env)
    put(ws, "state/sinopac_futures_enabled.json", {"at": 1})
    put(ws, "manager/credentials.ui.json", {"ids": [venue]})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
        f"{venue}|TMF": {"size": 5.0, "qty": 5.0, "venue": venue, "symbol": "TMF", "ts": "2026-11-01T00:00:00"}}})
    put(ws, "sim.json", {"size": 5.0, "sent": 0, "mode": mode, "shut": shut, "queue": []})
    return ws


NETS = """
import json, sys, time
sys.path[:0] = ['.', 'manager']
import reconciler as r, lib.portfolio as p
def nets(root=None):
    n = json.load(open('sim.json'))['size']
    return {%r: float(n)} if n else {}
r._president_nets = r._capital_nets = r._sinopac_nets = nets
"""


def opened(ws, venue):
    """The open and 20 seconds more: what was queued has filled, the parked legs are that much older."""
    st = get(ws, "sim.json")
    put(ws, "sim.json", {**st, "size": st["size"] - sum(st["queue"]), "queue": [], "mode": None, "shut": False})
    path = f"state/{venue}_pending_sent.json"
    rows = get(ws, path) or {}
    for row in rows.values():
        for leg in row["legs"]:
            leg["at"] -= 1300
            if leg.get("queued_until"):
                leg["queued_until"] -= 1300
    put(ws, path, rows)
    last = get(ws, 'state/last_flatten.json') or {}   # 群益's own hold is carried there
    put(ws, 'state/last_flatten.json', {**last, "capital_hold_until": {k: v - 1300 for k, v in (last.get("capital_hold_until") or {}).items()}})


def claim(ws, venue):
    """The reconciler's claim on a read after the open: [account, orders sent, the bot's book, rows still parked]."""
    r = run(ws, ["-c", NETS % BROKERS[venue][1] + f"r._{venue}_claim_pending(time.time() + 1)\n"
                 "st = json.load(open('sim.json'))\n"
                 f"print(json.dumps([st['size'], st['sent'], {{k: v['qty'] for k, v in p.ledger_positions({venue!r}).items() if v.get('qty')}}, "
                 f"sorted(json.load(open('state/{venue}_pending_sent.json')))]))"])
    return json.loads(r.stdout.splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]


def run(ws, argv):
    return subprocess.run([sys.executable, *argv], cwd=ws, capture_output=True, text=True, timeout=150, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws})


def press(ws, n):
    return run(ws, ["manager/flatten.py", "--close-id", f"c{n}"])


def sent(ws):
    return get(ws, "sim.json")["sent"]


def said(ws, kind, reason, text, **want):
    """The newest row: its kind, reason, sentence, and the open / until it was given (None: absent)."""
    row = (get(ws, "manager/order_errors.json") or [{}])[-1]
    hm = lambda t: time.strftime("%H:%M", time.gmtime(t + 8 * 3600))
    full = "close-all: " + text.format(open=hm(row.get("open") or 0), at=hm(row.get("until") or 0))
    ok = (row.get("kind"), row.get("reason"), row.get("error"), row.get("symbols")) == (kind, reason, full, "TMF")
    for k in ("open", "until", "accepted"):
        ok = ok and (row.get(k) is None if want.get(k) is None else want[k](row.get(k)))
    return ok, row


def row_has(ws, k):
    return (get(ws, "manager/order_errors.json") or [{}])[-1].get(k) is not None


def soon(lo, hi):
    """A whole minute between lo and hi seconds from now."""
    return lambda t: isinstance(t, int) and t % 60 == 0 and lo <= t - time.time() <= hi


OPEN = {"open": soon(530, 610)}   # the fake open is 10 minutes off, shown to the minute it falls in
NAME = {"capital": "群益", "sinopac": "永豐", "president": "統一"}


def first(ws, venue, accepted):
    head = "{b}已收到平倉單，{{open}} 開盤後才知道有沒有成交。" if accepted else "平倉單已送出，{{open}} 開盤後才知道{b}有沒有成交。"
    ok, row = said(ws, "close_unconfirmed", "wait_open", head.format(b=NAME[venue]) + "{at} 前不要再按，也不要自己平倉。", **OPEN,
                   until=AT[venue], accepted=lambda x: x is accepted)
    return ok, f"{venue}:開盤前第一次,{'券商收下' if accepted else '券商沒回覆'}:開盤時間與可以再按的時間", row


AT = {"capital": soon(950, 1025), "sinopac": soon(610, 685), "president": soon(610, 685)}   # 群益: 16 minutes from the send is the later
for venue in BROKERS:
    ws = world(venue, None, True)
    press(ws, 1)
    check(*first(ws, venue, True))
    r = press(ws, 2)
    n = sent(ws)
    check(*[(ok, f"{venue}:第二次說沒有再送、在等開盤、幾點後再按", row) for ok, row in [said(
        ws, "manual_close_required", "queued", f"這次沒有再送：{NAME[venue]}上一筆平倉還在等開盤。{{at}} 前不要自己平倉，之後部位還在，再到{NAME[venue]} app 平掉。", **OPEN, until=AT[venue])]][0])
    opened(ws, venue)
    got = claim(ws, venue)
    check(n == 1 and r.returncode == 1 and got == [0.0, 1, {}, []], f"{venue}:開盤前按兩次,只送一張;開盤後部位 0、帳本 0", (n, r.returncode, got))

    ws = world(venue, "nosend", True)
    press(ws, 1)
    press(ws, 2)
    n = sent(ws)
    opened(ws, venue)
    r = press(ws, 3)
    got = claim(ws, venue)
    check(n == 1 and r.returncode == 0 and got == [0.0, 2, {}, []], f"{venue}:第一張其實沒送到,開盤後再按平得掉、帳本 0", (n, r.returncode, got, get(ws, "manager/order_errors.json")))

    ws = world(venue, None, False)
    r = press(ws, 1)
    check(r.returncode == 0 and get(ws, "sim.json")["size"] == 0 and sent(ws) == 1 and not get(ws, f"state/{venue}_pending_sent.json"),
          f"{venue}:盤中平倉照舊", (r.returncode, get(ws, "sim.json")))

ws = world("president", "nosend", False)
press(ws, 1)
ok, row = said(ws, "close_unconfirmed", "no_report", "統一還沒回報平倉有沒有成交。到統一 app 看過委託再平。")
check(ok, "president:盤中沒回報:一分鐘後再按", row)
put(ws, "sim.json", {**get(ws, "sim.json"), "mode": None})
r = press(ws, 2)
check(r.returncode == 0 and sent(ws) == 2 and get(ws, "sim.json")["size"] == 0, "president:盤中沒回報,再按照送", (r.returncode, get(ws, "sim.json")))

# 永豐 in session: held until the reconciler has read the account after the send
for read in (True, False):
    ws = world("sinopac", "nosend", False)
    press(ws, 1)
    ok, row = said(ws, "close_unconfirmed", "no_report", "永豐還沒回報平倉有沒有成交。到永豐 app 看過委託再平。")
    check(ok, "sinopac:盤中沒回報:一分鐘後再按", row)
    put(ws, "sim.json", {**get(ws, "sim.json"), "mode": None})
    r = press(ws, 2)
    ok, row = said(ws, "manual_close_required", "snapshot_lag", "沒替永豐平倉：還沒讀到最新的部位。到永豐 app 看過委託再平。")
    check(ok and r.returncode == 1 and sent(ws) == 1, "sinopac:盤中沒回報,馬上再按先不送", (r.returncode, get(ws, "sim.json"), row))
    if read:
        got = claim(ws, "sinopac")
        check(got == [5.0, 1, {"TMF": 5.0}, ["TMF"]], "sinopac:對帳讀過、部位沒變,那筆還停著", got)
    else:   # no reconciler: only the time passes
        rows = get(ws, "state/sinopac_pending_sent.json")
        rows["TMF"]["legs"][0]["at"] -= 61
        put(ws, "state/sinopac_pending_sent.json", rows)
    r = press(ws, 3)
    check(r.returncode == 0 and sent(ws) == 2 and get(ws, "sim.json")["size"] == 0,
          f"sinopac:{'對帳讀過、部位沒變' if read else '沒有對帳在跑,滿 1 分鐘'},再按就平", (r.returncode, get(ws, "sim.json"), get(ws, "manager/order_errors.json")))

ws = world("sinopac", "nosend", False)   # a second unreported close: the read before it says nothing about it
press(ws, 1)
claim(ws, "sinopac")
time.sleep(1.1)
press(ws, 2)
press(ws, 3)
check(sent(ws) == 2, "sinopac:第二張也沒回報,要等它之後的那次讀數", get(ws, "sim.json"))

ws = world("capital", "nosend", False)
press(ws, 1)
ok, row = said(ws, "close_unconfirmed", "no_report", "群益還沒回報平倉有沒有成交。到群益 app 看過委託再平。", until=soon(950, 1025))
check(ok, "capital:盤中沒回報:幾點後再按", row)
press(ws, 2)
ok, row = said(ws, "manual_close_required", "queued", "沒替群益平倉：上一筆單的結果還沒確定。到群益 app 看過委託再平。", until=soon(950, 1025))
check(ok and sent(ws) == 1, "capital:盤中再按,照舊那句", (get(ws, "sim.json"), row))

def left(ws, venue, filled=0.0):
    """The reconciler reads the account a while after the send, `filled` more lots gone: the newest row then."""
    st = get(ws, "sim.json")
    put(ws, "sim.json", {**st, "size": st["size"] - filled})
    r = run(ws, ["-c", NETS % BROKERS[venue][1] + f"for i in range(3): r._{venue}_claim_pending(time.time() + 2000 + i)\n"])
    return get(ws, "manager/order_errors.json")[-1] if r.returncode == 0 else r.stderr[-600:]


for venue in BROKERS:   # 群益 never says that the rest is over: here only for the row
    ws = world(venue, "part", False)
    press(ws, 1)
    ok, row = said(ws, "close_unconfirmed", "no_report", f"平倉單只成交一部分，其餘部位還在。到{NAME[venue]} app 平掉。")
    check(ok and [row.get(k) for k in ("part_filled", "still_open", "close_waits_short", "unparked")] == [True, True, None, None]
          and 0 <= row["still_open_at"] / 1000 - datetime.fromisoformat(row["ts"] + "+00:00").timestamp() < 1 and row.get("park_id"),
          f"{venue}:券商說結束、只成交一部分:一開始就說其餘部位還在、到 app 平掉,不說還沒回報", row)
    put(ws, "state/kept.json", get(ws, "manager/order_errors.json"))
    after = left(ws, venue)
    check([after.get(k) for k in ("still_open", "still_open_at")] == [True, row["still_open_at"]], f"{venue}:…對帳讀過、沒再成交:照舊,不變成新的一件", after)
    put(ws, "manager/order_errors.json", get(ws, "state/kept.json"))
    run(ws, ["-c", f"import sys\nsys.path[:0] = ['.']\nimport lib.portfolio as p\np.mark_park_released({row.get('park_id')!r}, False, unsure=True)"])
    after = get(ws, "manager/order_errors.json")[-1]
    check([after.get(k) for k in ("unsure", "still_open", "still_open_at")] == [True, None, None] and after["error"].endswith("看過委託再平。"),
          f"{venue}:…不知道其餘的有沒有成交:不叫他去平", after)
    ws = world(venue, "part", False)
    press(ws, 1)
    after = left(ws, venue, 3.0)
    check(after.get("kind") == "close_unconfirmed" and "still_open" not in after and "still_open_at" not in after
          and after["error"] == f"close-all: {NAME[venue]}平倉已成交一部分，其餘還沒回報。到{NAME[venue]} app 看過委託再平。", f"{venue}:…其餘的後來也成交了:不再叫他去平,字也換掉", after)

for venue in BROKERS:
    ws = world(venue, "partopen", False)
    press(ws, 1)
    until = {"until": soon(950, 1025)} if venue == "capital" else {}
    ok, row = said(ws, "close_unconfirmed", "no_report", f"{NAME[venue]}平倉已成交一部分，其餘還沒回報。查到結果前（盤中約 2 分鐘）不要自己買賣這個標的，之後部位還在，再到{NAME[venue]} app 平掉。",
                   **{k: v for k, v in until.items() if row_has(ws, k)})
    check(ok and [row.get(k) for k in ("part_filled", "still_open", "close_waits_short")] == [True, None, True], f"{venue}:已成交一部分、其餘還沒回報:等 2 分鐘,不叫他先平", row)
    ws = world(venue, "none", False)
    press(ws, 1)
    row = get(ws, "manager/order_errors.json")[-1]
    check([row.get(k) for k in ("kind", "reason", "symbols", "part_filled", "still_open")] == ["close_unconfirmed", "no_report", "TMF", None, None]
          and row["error"] == f"close-all: {NAME[venue]}還沒回報平倉有沒有成交。到{NAME[venue]} app 看過委託再平。", f"{venue}:下單程式什麼都沒回:說還沒回報,不說被拒", row)

for venue in ("sinopac", "president"):   # the broker never answered: the same wait, the sentence does not say it has the order
    ws = world(venue, "unknown", True)
    press(ws, 1)
    check(*first(ws, venue, False))
    press(ws, 2)
    check(sent(ws) == 1, f"{venue}:開盤前沒收到回覆的那張也扣住第二張", get(ws, "sim.json"))

# in session: only a close the broker never answered, once the park record has it, is known to take about 2 minutes (the pages say so)
for venue, mode, shut, bad, want in (("sinopac", "unknown", False, False, True), ("sinopac", "nosend", False, False, None), ("sinopac", "unknown", False, True, None),
                                     ("sinopac", "unknown", True, False, None), ("president", "unknown", False, False, True),
                                     ("capital", "unknown", False, False, True), ("capital", "nosend", False, False, None)):
    ws = world(venue, mode, shut)
    if bad:
        os.makedirs(os.path.join(ws, "state"), exist_ok=True)
        with open(os.path.join(ws, "state", f"{venue}_pending_sent.json"), "w") as f:
            f.write("{")
    press(ws, 1)
    row = (get(ws, "manager/order_errors.json") or [{}])[-1]
    check(sent(ws) == 1 and row.get("kind") == "close_unconfirmed" and row.get("close_waits_short") is want and (isinstance(row.get("park_id"), str) or bad),
          f"{venue}:{'開盤前' if shut else '盤中'}平倉{'沒收到回覆' if mode == 'unknown' else '已收單、沒回報'}{'、停放檔讀不到' if bad else ''}:{'帶' if want else '不帶'} close_waits_short", (sent(ws), row))
    zh = {"sinopac": "永豐", "president": "統一", "capital": "群益"}[venue]
    soon_known = f"close-all: {zh}還沒回報平倉有沒有成交。查到結果前（盤中約 2 分鐘）不要自己買賣這個標的，之後部位還在，再到{zh} app 平掉。"
    check((row.get("error") == soon_known) is bool(want) and (not want or "看過委託再平" not in row["error"]),
          f"{venue}:{'帶' if want else '不帶'} close_waits_short 的那列{'請他查到結果前不要自己買賣' if want else '不寫 2 分鐘'}", row)

ws = world("sinopac", None, True)   # this machine's clock is 4 minutes fast: the times told are the real ones
with open(os.path.join(ws, "lib", "tw_clock.py"), "a", encoding="utf-8") as f:
    f.write("\n\ndef skew(now=None):\n    return 240\n")
press(ws, 1)
row = get(ws, "manager/order_errors.json")[-1]
check(soon(290, 370)(row.get("open")) and soon(370, 445)(row.get("until")), "sinopac:電腦的鐘快 4 分鐘,列上寫的是實際時間", row)

for venue in ("sinopac", "president"):
    ws = world(venue, "cancelled", True)
    press(ws, 1)
    plain, row = said(ws, "manual_close_required", "no_fill", f"{NAME[venue]}這筆平倉沒有成交，部位還在。{{open}} 開盤後到{NAME[venue]} app 平掉。", **OPEN, until=AT[venue])
    check(plain, f"{venue}:開盤前第一次按、券商馬上回報沒有成交:說沒成交、幾點後再按", row)
    put(ws, "sim.json", {**get(ws, "sim.json"), "mode": None})
    press(ws, 2)
    n = sent(ws)
    ok, row = said(ws, "manual_close_required", "ended", f"這次沒有再送：{NAME[venue]}上一筆平倉沒有成交，部位還在。{{open}} 開盤後到{NAME[venue]} app 平掉。", **OPEN, until=AT[venue])
    check(ok, f"{venue}:…再按時說上一筆沒有成交、幾點後再按", row)
    opened(ws, venue)
    press(ws, 3)
    got = claim(ws, venue)
    check(plain and n == 1 and got == [0.0, 2, {}, []], f"{venue}:開盤前那張券商回刪單,一樣等到開盤再送(停放的那列開盤前不會清掉),帳本 0", (plain, n, got))

for venue in ("sinopac", "president"):
    ws = world(venue, "cancelled", False)
    press(ws, 1)
    ok, row = said(ws, "manual_close_required", "no_fill", f"{NAME[venue]}這筆平倉沒有成交，部位還在。到{NAME[venue]} app 平掉。")
    put(ws, "sim.json", {**get(ws, "sim.json"), "mode": None})
    r = press(ws, 2)
    check(ok and r.returncode == 0 and sent(ws) == 2 and get(ws, "sim.json")["size"] == 0, f"{venue}:盤中券商馬上回報沒有成交:說沒成交、再按就送", (row, r.returncode, get(ws, "sim.json")))

for code, shut in (("9876", True), ("9902", True), ("9902", False)):   # taken, then refused: nothing is out (audit fix-028-final P3-1)
    ws = world("president", code, shut)
    press(ws, 1)
    n = sent(ws)
    plain, row = said(ws, "manual_close_required", "no_fill", "統一這筆平倉沒有成交，部位還在。" + ("{open} 開盤後到統一 app 平掉。" if shut else "到統一 app 平掉。"),
                      **({**OPEN, "until": AT["president"]} if shut else {}))
    check(plain and n == 1, f"president:先收單、後來回 {code}({'開盤前' if shut else '盤中'}):說沒成交,不說已收到平倉單", (n, row))
    if shut:
        press(ws, 2)
        ok, row = said(ws, "manual_close_required", "ended", "這次沒有再送：統一上一筆平倉沒有成交，部位還在。{open} 開盤後到統一 app 平掉。", **OPEN, until=AT["president"])
        check(ok and sent(ws) == 1, f"president:…{code} 後開盤前再按:說上一筆沒有成交,照舊不送第二張", (sent(ws), row))

for code in ("9868", "9861", "9999"):   # too few lots held (another close may be out), not documented, unreadable: never "no fill"
    ws = world("president", code, True)
    press(ws, 1)
    ok, msg, row = first(ws, "president", True)
    check(ok, f"{msg}({code})", row)

ws = world("president", "reduced", True)   # 0001: the broker has not said it is over
press(ws, 1)
check(*first(ws, "president", True))

for venue, shut, want in (("sinopac", True, 0), ("sinopac", False, 1), ("president", True, 0), ("president", False, 1), ("capital", True, 0), ("capital", False, 1), ("capital", None, 0)):
    ws = world(venue, None, shut)
    if shut is None:   # 群益 took an order 3 minutes ago: a close, for all that is known
        put(ws, "state/capital_last_order_at", time.time() - 180)
    with open(os.path.join(ws, f"state/{venue}_pending_sent.json"), "w") as f:
        f.write("{")
    press(ws, 1)
    check(sent(ws) == want, f"{venue}:停放檔讀不到,{'開盤前先不送' if shut else '盤中照送' if want else '盤中 3 分鐘前送過單:先不送'}", (get(ws, "sim.json"), get(ws, "manager/order_errors.json")))
    if shut:
        ok, row = said(ws, "manual_close_required", "no_record", f"沒替{NAME[venue]}平倉：讀不到先前的下單紀錄。{{at}} 前不要自己平倉，之後部位還在，再到{NAME[venue]} app 平掉。",
                       **OPEN, until=soon(610, 685))
        check(ok, f"{venue}:…說紀錄讀不到、幾點後再按,不說上一筆在等", row)
    elif not want:
        ok, row = said(ws, "manual_close_required", "queued", "沒替群益平倉：上一筆單的結果還沒確定。到群益 app 看過委託再平。", until=soon(720, 845))
        check(ok, "capital:…盤中讀不到,照舊那句,帶幾點後再按", row)

ws = world("capital", None, True)   # the file cannot be read, and an earlier flatten's own hold ends later than the open's
with open(os.path.join(ws, "state/capital_pending_sent.json"), "w") as f:
    f.write("{")
put(ws, "state/last_flatten.json", {"capital_hold_until": {"TMF": time.time() + 1500}})
press(ws, 1)
ok, row = said(ws, "manual_close_required", "no_record", "沒替群益平倉：讀不到先前的下單紀錄。{at} 前不要自己平倉，之後部位還在，再到群益 app 平掉。", **OPEN, until=soon(1480, 1565))
check(ok and sent(ws) == 0, "capital:…上一次平倉自己記的時間更晚:寫晚的那個(稽核 fix-028-final P3-2)", (sent(ws), row))

shutil.rmtree(base, True)
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
