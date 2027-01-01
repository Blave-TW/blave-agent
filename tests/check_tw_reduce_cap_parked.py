"""A TW broker's account shorter than the bot's book while a close of unknown outcome is parked: the reconciler leaves
the book alone until that order is known, so its lots come off once (audit fix-028-close-followups, re-audit 3).

The real lib/portfolio.reconcile on a fake account, one process per case, no network."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, make, put  # noqa: E402

fails = 0
CODE = '''
import json, time
import lib.portfolio as p
from lib import unconfirmed as u
vid, account, target, parked, now = {vid!r}, {account}, {target}, {parked}, [time.time()]
sent = []
p.aggregate_portfolio = lambda *a, **k: {{"TMF": {{"side": "long", "size": float(target), "asset_spec": {{"type": "futures_contracts"}}, "exchange": vid, "contributors": []}}}} if target else {{}}
def place(symbol, diff, asset_spec=None, reduce_only=False, **kw):
    global account
    sent.append(diff); account += diff
    return {{"executed_qty": abs(diff), "avg_price": 100.0, "exchange": vid, "resolved_symbol": "TMFK6", "status": "filled"}}
def rounds(n):
    for _ in range(n):
        now[0] += 60; p.time.time = lambda: now[0]
        p.reconcile(lambda: {{"TMF": {{"side": "long", "size": float(account)}}}} if account else {{}}, place, threshold=1)
def book():
    return (p.ledger_positions(vid).get("TMF") or {{}}).get("qty") or 0.0
if parked:
    p.park_or_halt("TMF", vid, u.OrderOutcomeUnknown("no answer", venue=vid, venue_symbol="TMF", client_order_id="x"), -float(parked), True, sign=-1)
rounds({n})
waiting = [book(), account, list(sent)]
if parked:
    assert u.resolve("TMF", {filled}, 100.0)
rounds({n})
print(json.dumps([waiting, [book(), account, sent]]))
'''


def case(name, vid, account, target, parked, filled, want, n=3):
    global fails
    ws, now = make([]), (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write("blave_api_key=x\n" + {"president": "president_account=1\npresident_password=2\n",
                                       "capital": "capital_api_key=1\ncapital_password=2\n",
                                       "sinopac": "sinopac_api_key=1\nsinopac_secret_key=2\n",
                                       "fubon": "fubon_api_key=1\nfubon_ca_password=2\n"}[vid])
    put(ws, "state/sinopac_futures_enabled.json", {"at": 1})
    put(ws, "state/fubon_futures_enabled.json", {"at": 1})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, "manager/credentials.ui.json", {"ids": [vid]})
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
        f"{vid}|TMF": {"size": 5.0, "qty": 5.0, "venue": vid, "symbol": "TMF", "ts": now}}})   # a book without months is in the front month of its ts: an old one is settled
    r = subprocess.run([sys.executable, "-c", CODE.format(vid=vid, account=account, target=target, parked=parked, filled=filled, n=n)],
                       cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]
    ok = got == want
    print(("ok   " if ok else "FAIL ") + f"{vid}:{name}" + ("" if ok else f"  {got} != {want}"))
    fails += not ok


# want: [[book, account, orders sent] while parked, the same once the order is known]; the bot's book starts at 5
for vid in ("president", "capital", "sinopac", "fubon"):
    case("停放減 2 口其實成交,策略只減到 2:不多扣、不買回", vid, 3, 2, 2, 2, [[5, 3, []], [2, 2, [-1]]])
    case("停放減 2 口其實沒成交、用戶自己平掉 2 口:問清楚後才改帳本", vid, 3, 2, 2, 0, [[5, 3, []], [2, 2, [-1]]])
    case("停放減 5 口全成交,策略要空手:不送單、帳本 0", vid, 0, 0, 5, 5, [[5, 0, []], [0, 0, []]])
    case("停放減 2 口、帳戶已空,策略要空手:帳本留到問清楚", vid, 0, 0, 2, 2, [[5, 0, []], [0, 0, []]])
    case("沒有停放的單:照舊改成帳戶的口數", vid, 3, 2, 0, 0, [[2, 2, [-1]], [2, 2, [-1]]])

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
