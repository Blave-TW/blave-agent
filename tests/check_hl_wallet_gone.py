"""The API wallet goes (expired, replaced) while this process still counts it as verified: Hyperliquid's "does not
exist" is asked about once more, and only a confirmed one pauses the account. It used to go on being refused, exits
too, until the 30-minute reader. No network, no key: a fake exchange (hyperliquid_fake) and a fake userRole.

  G1  confirmed gone → HALT with [hl_agent_gone]; an entry, a close, a cancel and a parked order's noop alike.
      The order's own refusal still reaches the caller, sent once, nothing left in the sent file
  G2  userRole still says it is this account's (one mistaken answer) → no HALT; the next order goes out
  G3  userRole cannot be read → no HALT; the next refusal asks again
  G4  .env already names another wallet (renewed meanwhile), or does not read → no HALT
  G5  any other refusal asks nothing
  G6  a confirmed one takes back the process's earlier pass

Run: cd blave-agent && .venv/bin/python tests/check_hl_wallet_gone.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="hl-wallet-gone-", dir=os.environ.get("SCRATCHPAD") or None)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
os.environ["BLAVE_HL_TESTNET"] = "1"
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT"):
    os.environ.pop(k, None)
for d in ("manager", "state"):
    os.makedirs(os.path.join(WS, d), exist_ok=True)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]


def _no_real_env(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")


sys.addaudithook(_no_real_env)
os.chdir(WS)

import hyperliquid_fake as hf  # noqa: E402
import lib.account_hyperliquid as acct  # noqa: E402
import lib.events as events  # noqa: E402
import lib.order_hyperliquid as hl  # noqa: E402
from lib import guard, hl_sign  # noqa: E402

events.emit = lambda ev, **kw: True
hl_sign.ENV_PATH = os.path.join(WS, ".env")
fails = 0
NOT_EXIST = f"User or API Wallet {hf.AGENT} does not exist."
OK, GONE = {"role": "agent", "data": {"user": hf.MAIN}}, {"role": "missing"}


def check(ok, name):
    global fails
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    fails += 0 if ok else 1


def desk(role, bound=hf.AGENT, says=NOT_EXIST):
    """The account with its wallet refused; `role` = what userRole answers, `bound` = the wallet .env names."""
    guard.clear_halt("test")
    if os.path.exists(hl.SENT_PATH):
        os.remove(hl.SENT_PATH)
    if bound:
        with open(hl_sign.ENV_PATH, "w") as f:
            f.write(f"HYPERLIQUID_API_KEY={hf.MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{bound}\n")
    elif os.path.exists(hl_sign.ENV_PATH):
        os.remove(hl_sign.ENV_PATH)
    v = hf.Venue()
    hf.install(v, hl, acct, hl_sign)
    v.pos["ETH"] = 0.5
    v.asked, v.refused, v.says = [], [], says
    real = v.post

    def post(path, body, timeout=None):
        if path == "/exchange" and v.says:
            v.refused.append(body["action"]["type"])
            return {"status": "err", "response": v.says}
        return real(path, body, timeout)

    def info(url, payload, timeout):
        v.asked.append(payload)
        if isinstance(role, Exception):
            raise role
        return role
    hl._post, hl_sign._post_info = post, info
    return v


def attempt(fn):
    try:
        return fn()
    except Exception as e:
        return e


def entry():
    return hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.1)


def reason():
    return json.load(open(guard.halt_file())).get("reason", "") if os.path.exists(guard.halt_file()) else ""


def sent_file():
    return json.load(open(hl.SENT_PATH)) if os.path.exists(hl.SENT_PATH) else {}


ROLE_ASK = [{"type": "userRole", "user": hf.AGENT}]
for name, fn, kind in (("an entry", entry, "order"),
                       ("a close", lambda: hl.close_position_partial(dict(hf.ENV), "ETHUSDT", "long", 0.2), "order"),
                       ("a cancel", lambda: hl.cancel_order(dict(hf.ENV), "ETHUSDT", order_id="101"), "cancel")):
    v = desk(GONE)
    got = attempt(fn)
    check(reason().endswith(hl_sign.AGENT_GONE_TAG) and v.asked == ROLE_ASK and v.refused == [kind]
          and isinstance(got, hl.HyperliquidOrderError) and NOT_EXIST in str(got) and not sent_file(),
          f"G1 {name}: {reason()[-60:]!r}, asked {len(v.asked)}, sent {v.refused}, {got!r:.120}")
v = desk(GONE)
got = attempt(lambda: hl._noop(dict(hf.ENV), 123, "ETH"))
check(reason().endswith(hl_sign.AGENT_GONE_TAG) and got == "other", f"G1 a noop: {reason()[-60:]!r}, {got!r}")

v = desk(OK)
got = attempt(entry)
v.says = None
again = attempt(entry)
check(isinstance(got, hl.HyperliquidOrderError) and not reason() and v.asked == ROLE_ASK
      and isinstance(again, dict) and v.pos["ETH"] == 0.6, f"G2 mistaken once: {reason()!r}, {got!r:.90}, then {again!r:.90}")

v = desk(TimeoutError("timed out"))
attempt(entry)
quiet = not reason()
hl_sign._post_info = lambda *a: GONE
attempt(entry)
check(quiet and reason().endswith(hl_sign.AGENT_GONE_TAG), f"G3 not readable, then gone: {quiet}, {reason()[-60:]!r}")

for name, bound in (("renewed", hf.AGENT2), (".env does not read", None)):
    v = desk(GONE, bound)
    got = attempt(entry)
    check(not reason() and v.asked == ROLE_ASK and isinstance(got, hl.HyperliquidOrderError), f"G4 {name}: {reason()!r}")

v = desk(GONE, says="Insufficient margin to place order. asset=1")
attempt(entry)
check(not v.asked and not reason() and v.refused == ["order"], f"G5 another refusal: asked {v.asked}, {reason()!r}")

v = desk(GONE)
hl_sign._verified.add(("a pass", hf.MAIN, False))
attempt(entry)
check(not hl_sign._verified, "G6 the earlier pass is taken back")

print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
