"""全部平倉 on a Taiwan futures broker while manager/portfolio_config.json does not read: Blave's own lots are closed, the user's stay, by the
same order as with a good file. The notice of such a file sends the user to that button (lib/portfolio._closes_by_hand), but not on a
cloud machine's 群益, where the page has none.

The real manager/flatten.py on the fake brokers of tests/_flatten_tw_parked_book.py, no network."""
import json
import os
import runpy
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
g = runpy.run_path(os.path.join(HERE, "_flatten_tw_parked_book.py"), init_globals={"ONLY": None})
sys.path.insert(0, HERE)
from _flatten_world import errs, get, press, put  # noqa: E402

BROKERS, world, book, run = g["BROKERS"], g["world"], g["book"], g["run"]
CONFIG, HALF = "manager/portfolio_config.json", '{"self_ledger": true, "excha'
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:700]}"))
    fails += 0 if ok else 1


def machine(vid, how, last=True):
    """Blave's 2 lots and the user's 1; the reconciler's last round was on that book."""
    ws = world(vid, 2, 3)
    now = datetime.utcnow()
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():   # a book with no months is in the front month of its ts: an old one is settled
        r["ts"] = (now - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, "manager/credentials.ui.json", {"ids": [vid]})
    if last:
        put(ws, "manager/last_reconcile.json", {"ts": now.isoformat(), "own_only": True, "ledger": {}, "target": {}, "actual": {}, "orders": []})
    if how != "good":
        with open(os.path.join(ws, CONFIG), "w") as f:
            f.write(how)
    return ws


def closed(vid, how):
    ws = machine(vid, how)
    r = press(ws)
    sim = get(ws, f"sim/{vid}.json")
    return ([p["size"] for p in sim["positions"].values()], sim.get("sent"), book(ws, vid), get(ws, "state/last_flatten.json", {}).get("ok"),
            [e["error"][:60] for e in errs(ws)], r.returncode), r.out[-600:]


for vid in BROKERS:
    (good, _), (half, out) = closed(vid, "good"), closed(vid, HALF)
    check(good == ([1], 1, {}, True, [], 0), f"{vid}:設定檔好的,平 Blave 的 2 口,用戶的 1 口留著", good)
    check(half == good, f"{vid}:設定檔半份,跟好的一模一樣", (half, out))
    ws = machine(vid, HALF)
    code = f"print(json.dumps(p._closes_by_hand({vid!r})))"
    got = [run(ws, vid, code), run(ws, vid, code, {"BLAVE_AGENT_LOCAL": "1"})]
    check(got == [vid == "capital", False], f"{vid}:叫不叫用戶自己平,[雲端, 電腦版]", got)
    os.remove(os.path.join(ws, "manager/ledger_seed.json"))
    check(run(ws, vid, code, {"BLAVE_AGENT_LOCAL": "1"}) is True, f"{vid}:帳本沒有基準,那顆鈕平不掉:自己平", None)

# ── the user's own lot is of another month: the month the calendar would name, so a close that forgot the book's months takes theirs ──
# 群益 is left out: it reads every month at once (tests/_flatten_tw_parked_book.py)
def ahead(days):
    d = datetime.utcnow() + timedelta(days=days)
    return f"{d:%Y-%m}", f"TMF{chr(64 + d.month)}{d.year % 10}"


(FRONT, _), (OURS, CONTRACT) = ahead(30), ahead(62)
BY_MONTH = f"""

def contract_month(code):
    return {OURS!r}


def get_positions(env, book_months=None):   # as the real ones: a dict, the book's months only; not told = the calendar's
    months = {{{FRONT!r}}} if book_months is None or book_months.get("TMF", ()) is None else set(book_months.get("TMF", ()))
    n = sum(p["size"] for s, p in _st()["positions"].items() if {{"TMF": {OURS!r}, "FRONT": {FRONT!r}}}[s] in months)
    return {{"TMF": {{"side": "long", "size": n}}}} if n else {{}}
"""
CLOSE_MONTH = f"""

_close = close_position_partial
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    return _close(env, "TMF" if {OURS!r} in (book_months or ()) else "FRONT", direction, qty, client_order_id)
"""


def other_month(vid, how):
    """Blave's 2 and the user's 1 of the later month, the user's 1 of the front month."""
    was, BROKERS[vid] = BROKERS[vid], (CONTRACT, *BROKERS[vid][1:])
    try:
        ws = machine(vid, "good")
    finally:
        BROKERS[vid] = was
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():
        r["months"] = {OURS: 2.0}
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, f"sim/{vid}.json", {"positions": {"FRONT": {"side": "long", "size": 1}, "TMF": {"side": "long", "size": 3}}})
    for kind, more in (("account", BY_MONTH), ("order", CLOSE_MONTH)):
        with open(os.path.join(ws, "lib", f"{kind}_{vid}.py"), "a") as f:
            f.write(more)
    if how != "good":
        with open(os.path.join(ws, CONFIG), "w") as f:
            f.write(how)
    r = press(ws)
    sim = get(ws, f"sim/{vid}.json")
    return ({s: p["size"] for s, p in sim["positions"].items()}, sim.get("sent"), book(ws, vid), get(ws, "state/last_flatten.json", {}).get("ok"),
            [e["error"][:60] for e in errs(ws)], r.returncode), r.out[-600:]


for vid in BROKERS:
    if vid == "capital":
        continue
    (good, out), (half, out2) = other_month(vid, "good"), other_month(vid, HALF)
    check(good == ({"FRONT": 1, "TMF": 1}, 1, {}, True, [], 0), f"{vid}:用戶另有近月 1 口,設定檔好的,只平 Blave 那個月的 2 口", (good, out))
    check(half == good, f"{vid}:用戶另有近月 1 口,設定檔半份,一樣不碰", (half, out2))

print(f"\n{fails} FAILED" if fails else "\nall ok")
sys.exit(1 if fails else 0)
