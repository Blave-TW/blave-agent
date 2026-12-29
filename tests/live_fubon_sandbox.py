"""富邦期貨 on 富邦's own TEST environment (no real money) — run by hand, never by the suite. It drives the real worker loop
and lib/order_fubon against it with one of the public test accounts, whose id, certificate and password 富邦 hands out
with the test environment's download page.

  python tests/live_fubon_sandbox.py --id <test id> --cert <its .pfx>   (asks for the password; needs fubon-neo 2.5.0)

In session only. 1 lot of MXF near month (TMF is not listed there): login → account → New → Close → the account
again. The address below is the only one it can reach; the worker reads neither it nor any switch to it.
"""
import argparse, getpass, os, sys, tempfile, threading, time

URL = "wss://neoapitest.fbs.com.tw/TASP/XCPXWS"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

ap = argparse.ArgumentParser()
ap.add_argument("--id", required=True)
ap.add_argument("--cert", required=True)
args = ap.parse_args()
args.cert = os.path.abspath(args.cert)
password = getpass.getpass("test password: ")
TMP = tempfile.mkdtemp(prefix="fubon-sandbox-")
os.chdir(TMP)  # the SDK writes in the cwd; lib/guard's records are relative paths
os.makedirs("state")
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP

from lib import account_fubon as acc, events, fubon_vault as vault, fubon_worker as w, order_fubon as fut  # noqa: E402

STATE = os.path.join(TMP, "state")
for mod in (w, fut, vault, acc):
    for name, value in list(vars(mod).items()):
        if isinstance(value, str) and value.startswith(os.path.join(ROOT, "state")):
            setattr(mod, name, STATE + value[len(os.path.join(ROOT, "state")):])
w.WORKSPACE, w.SDK_LOG_PATH, acc._ENV = TMP, os.path.join(TMP, "log"), os.path.join(TMP, ".env")
fut.FUTURES_VERIFIED = acc.VERIFIED = w.TRADES = True
events.emit = lambda kind, **kw: print("event", kind, kw)
KEY = vault.bound_env("sandbox", args.id)["fubon_api_key"]
with open(acc._ENV, "w") as f:
    f.write(f"fubon_api_key={KEY}\n")
w._KEY_FP = KEY
w.remember_secrets(args.id, password)


def wait_account(what, after=0.0):
    last = "the read is still older than the last send"
    for _ in range(120):
        try:
            got = acc.position_rows()
            if acc.get_query_started_at() >= after:
                print(what, got)
                return got
        except RuntimeError as e:
            last = str(e)
        time.sleep(1)
    raise SystemExit(f"{what}: no account read — {last}")


def send(action, intent):
    try:
        r = fut.place_futures_market_order({}, "MXF", action, 1, intent, confirm_timeout=60)
    except Exception as e:  # noqa: BLE001
        r = f"{type(e).__name__}: {e}"
    print(intent, action, r)
    return isinstance(r, dict) and r["status"] == "filled"


with w.quiet_sdk():
    sdk, _k = w._sdk()
    s = w.open_session(lambda: sdk.FubonSDK(30, 2, url=URL), lambda a: a.login(args.id, password, args.cert, password))
    loop = threading.Thread(target=lambda: print("worker loop ended:", w._run(s, KEY, {"since": None, "announced_at": None})))
    loop.start()
    try:
        before = {r["productid"]: r["net"] for r in wait_account("held before") if r["root"] == "MXF"}
        side = "sell" if any(n < 0 for n in before.values()) else "buy"  # never against what the shared account holds
        if send(side, "entry"):
            send("buy" if side == "sell" else "sell", "reduce")
        print("equity", acc.get_equity({}))
        wait_account("held after", vault.settled_at())
    finally:
        w._STOP.set()
        loop.join(30)
        w.close_session(s)
print("`log` is still a file:", os.path.isfile(w.SDK_LOG_PATH), "· left in the folder:", sorted(os.listdir(TMP)), "·", TMP)
sys.stdout.flush()
os._exit(0)
