"""全部平倉 pressed again while a close's outcome is unknown and the account already reads empty: the book row stays until
the order is known, so its fill is taken off once (audit fix-028-close-followups P1-1).

The real manager/flatten.py and the reconciler's round on fake exchanges (tests/_flatten_world.py), no network."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, errs, get, left, make, press, put, sent  # noqa: E402

B, O, A2 = "binance", "okx", "okx__a2"
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:700]}"))
    fails += 0 if ok else 1


def run(ws, account, code):
    """As the account's reconciler runs: BLAVE_ACCOUNT only on a machine with several accounts."""
    several = len([x for x in os.listdir(os.path.join(ws, "sim")) if x.endswith(".json")]) > 1
    r = subprocess.run([sys.executable, "-c", code], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, **({"BLAVE_ACCOUNT": account} if several else {})},
                       capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-700:]


def book(ws, account):
    return run(ws, account, "import json, lib.portfolio as p\n"
               f"print(json.dumps({{k: v.get('qty') for k, v in p.ledger_positions({account!r}).items() if v.get('qty')}}))")


def reconcile_round(ws, account):
    """One round, no strategy asking for a position: the orders it would send."""
    return run(ws, account, "import json, lib.portfolio as p\nsent = []\n"
               "def place(symbol, diff, asset_spec=None, reduce_only=False, **kw):\n"
               "    sent.append([symbol, diff]); return {'executed_qty': abs(diff) / 100.0, 'avg_price': 100.0}\n"
               f"import lib.account_{account.split('__')[0]} as acct\n"
               "p.reconcile(lambda: {r['symbol']: {'side': r['side'], 'size': r['size'] * 100.0} for r in acct.get_positions({})}, place, threshold=1)\n"
               "print(json.dumps(sent))")


for name, accts, who in (("一個帳戶", [B], B), ("多個帳戶、沒編號的", [B, O, A2], B), ("多個帳戶、新增的", [B, O, A2], A2)):
    for mine in (0, 3):   # the user's own short on the symbol, next to nothing of the bot's
        # all 5 are the bot's; the close filled, the exchange gave no answer and cannot say yet
        ws = make(accts, modes={who: {"mode": "unknown", "blind": True}}, seed={a: 5 for a in accts})
        press(ws)
        st = get(ws, f"sim/{who}.json")
        st.pop("mode")
        if mine:
            st["positions"]["BTCUSDT"] = {"side": "short", "size": mine}
        put(ws, f"sim/{who}.json", st)
        r = press(ws)
        kept, said = book(ws, who), r.returncode == 1 and get(ws, "state/last_flatten.json")["ok"] is False
        for f in ("state/HALT", f"state/accounts/{who}/HALT"):
            if os.path.exists(os.path.join(ws, f)):
                os.remove(os.path.join(ws, f))
        waiting = reconcile_round(ws, who)
        put(ws, f"sim/{who}.json", {**st, "blind": False})
        orders = [reconcile_round(ws, who) for _ in range(2)]
        label = name + (f"、用戶自己有空單 {mine}" if mine else "")
        check(kept == {"BTCUSDT": 5.0} and said, f"{label}:還沒查到之前帳本不歸零、回報沒平完", (kept, said, errs(ws)))
        check(waiting == [] and orders == [[], []] and book(ws, who) == {} and sent(ws, who) == 1 and left(ws, who) == mine,
              f"{label}:查到之後帳本回到 0,啟動下單不送反向單", (waiting, orders, book(ws, who), sent(ws, who), left(ws, who)))
        check(all(book(ws, a) == {} and left(ws, a) == 0 for a in accts if a != who), f"{label}:其他帳戶照平、照歸零", {a: book(ws, a) for a in accts})

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
