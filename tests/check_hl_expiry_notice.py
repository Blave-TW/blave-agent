"""This computer's Hyperliquid API wallet about to expire → the same events a cloud machine's gets from the platform
(api openclaw/agent_overview.check_wallet_expiry, canon notifications broker_cert_expiring / _live).

  S  31 days, 7 days, expired (an hour after): one event each, never twice; a renewal starts over; nothing before
  L  _live from 7 days on when a strategy has money on that account: routes, weights, added accounts, no config
  A  several accounts: the event names its own; one account: no name
  G  expired and already paused for it ([hl_agent_gone]), or not asked since it expired: not told a second time
  F  the mark not written → not told; the event not written → told next time; a broken document → nothing, no error
  D  the desktop daemon calls it after the status is written; nothing of the cloud's runtime does

Run: cd blave-agent && .venv/bin/python tests/check_hl_expiry_notice.py
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hl-expiry-", dir=os.environ.get("SCRATCHPAD") or None)
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "state"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE})
sys.path[:0] = [os.path.join(ROOT, "runtime"), ROOT]
import local_daemon as ld  # noqa: E402
from lib import hl_sign  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


class Events:
    def __init__(self):
        self.rows, self.down = [], False

    def append(self, etype, payload=None, ts=None):
        if self.down:
            return None
        self.rows.append((etype, payload))
        return len(self.rows)


DAY = 86400
T0 = 1_800_000_000
MS = T0 * 1000
HL, A2 = "hyperliquid", "hyperliquid__a2"
MONEY = {"amounts": {"s1": 100.0}, "exchanges": {}}


def asked(check="ok", at=T0 + 999 * DAY, acct=HL):
    return {"venues": {acct: {"api_wallet": {"agent_check": check, "valid_until": None, "checked_at": at}}}}


def doc(until, cfg=MONEY, acct=HL, **more):
    return {"hl_addresses": {"accounts": {acct: {"main": "0x1", "agent": "0x2", "valid_until": until}}}, "config": cfg,
            "halt": {"halted": False}, "account": asked(acct=acct), **more}


def fresh():
    shutil.rmtree(os.path.join(WS, "state"))
    os.makedirs(os.path.join(WS, "state"))
    return Events()


def looks(ev, d, *days):
    """The stages told by looks `days` days after T0, in order."""
    n = len(ev.rows)
    for day in days:
        ld.hl_expiry_events(WS, d, ev, now=T0 + day * DAY)
    return [(t.replace("broker_cert_expiring", "") or "p2", p["stage"]) for t, p in ev.rows[n:]]


# ── S ──
ev, UNTIL = fresh(), MS + 180 * DAY * 1000
got = looks(ev, doc(UNTIL), 0, 148, 149, 149.01, 172, 173, 173.5, 179.99, 180.01, 180.05, 181, 182)
check(got == [("p2", "31d"), ("_live", "7d"), ("_live", "expired")],
      "S 31 days, 7 days and an hour past: one event each, whatever the number of looks", got)
check(ev.rows[0][1] == {"venue": HL, "not_after": UNTIL, "stage": "31d"}, "S the fields the platform's has", ev.rows[0])
got = looks(ev, doc(UNTIL + 180 * DAY * 1000), 182, 329, 330)
check(got == [("p2", "31d")], "S renewed: nothing until the new wallet's own 31 days", got)
ev = fresh()
check(looks(ev, doc(MS + 3 * DAY * 1000), 0, 0.1) == [("_live", "7d")], "S first seen with 3 days left: the 7-day one alone")
for label, bad in (("no expiry", None), ("a string", "x"), ("0", 0), ("true", True)):
    check(looks(fresh(), doc(bad), 0) == [], f"S expiry {label}: nothing")

# ── L ──
SOON = MS + 5 * DAY * 1000
for label, cfg, acct, want in (
        ("a strategy with no exchange set", MONEY, HL, "_live"),
        ("routed here", {"amounts": {"s1": 1}, "exchanges": {"s1": HL}}, HL, "_live"),
        ("routed elsewhere", {"amounts": {"s1": 1}, "exchanges": {"s1": "binance"}}, HL, "p2"),
        ("amount 0", {"amounts": {"s1": 0}}, HL, "p2"),
        ("weights only", {"weights": {"s1": 0.5}}, HL, "_live"),
        ("no amounts at all", {}, HL, "p2"),
        ("the config not read", None, HL, "_live"),
        ("an added account with money", {"amounts": {"s1": 0}, "allocations": {"s1": {A2: 50}}}, A2, "_live"),
        ("an added account without", {"amounts": {"s1": 100}, "allocations": {"s1": {A2: 0}}}, A2, "p2")):
    got = looks(fresh(), doc(SOON, cfg, acct), 0)
    check(got == [(want, "7d")], f"L {label} → {want}", got)

# ── A ──
two = doc(SOON, {"amounts": {"s1": 1}, "allocations": {"s1": {A2: 1}}}, trade_accounts=[{"id": HL}, {"id": A2}])
two["hl_addresses"]["accounts"][A2] = {"valid_until": SOON}
ev = fresh()
looks(ev, two, 0, 0.1)
check([p.get("account") for _, p in ev.rows] == [HL, A2], "A two accounts: one event each, naming it", ev.rows)
ev = fresh()
looks(ev, doc(SOON, trade_accounts=[{"id": HL}]), 0)
check("account" not in ev.rows[0][1], "A one account: no name", ev.rows)

# ── G ──
GONE = {"halted": True, "reason": f"Hyperliquid (hyperliquid): x {hl_sign.AGENT_GONE_TAG}"}
PAST = MS - 2 * 3600 * 1000
check(looks(fresh(), dict(doc(PAST), halt=GONE), 0) == [], "G expired, the machine paused for it already: nothing")
check(looks(fresh(), doc(PAST, trade_accounts=[{"id": HL, "halt": GONE}, {"id": A2}]), 0) == [], "G …that account's own pause")
got = looks(fresh(), doc(PAST, trade_accounts=[{"id": HL}, {"id": A2, "halt": GONE}]), 0)
check(got == [("_live", "expired")], "G …another account's pause: told", got)
got = looks(fresh(), dict(doc(PAST), halt={"halted": True, "reason": "3 strikes"}), 0)
check(got == [("_live", "expired")], "G …a pause for another reason: told", got)

# a computer opened days later: the first status comes before the reader asks, then its pause tells
for label, account in (("no answer yet", None), ("the last answer is from before it expired", asked(at=PAST // 1000 - 60)),
                       ("Hyperliquid not reached", asked("unknown")), ("refused, the pause not in this status yet", asked("gone"))):
    ev = fresh()
    got = looks(ev, doc(PAST, account=account), 0) + looks(ev, dict(doc(PAST, account=asked("gone")), halt=GONE), 0.01)
    check(got == [], f"G expired, {label}: left to that pause, one notice in all", got)
got = looks(fresh(), dict(doc(PAST, account=asked("gone")), halt={"halted": True, "reason": "by the user"}), 0)
check(got == [("_live", "expired")], "G …the user's own pause was on, so none came for the wallet: told", got)
check(looks(fresh(), doc(SOON, account=None), 0) == [("_live", "7d")], "G …before it expires no answer is needed")

# ── F ──
ev = fresh()
real, ld._write_json_atomic = ld._write_json_atomic, lambda path, d: (_ for _ in ()).throw(OSError("full"))
got = looks(ev, doc(SOON), 0, 0.1)
ld._write_json_atomic = real
check(got == [] and looks(ev, doc(SOON), 0.2) == [("_live", "7d")], "F the mark cannot be written: not told, told once it can", got)
ev = fresh()
ev.down = True
looks(ev, doc(SOON), 0)
ev.down = False
check(looks(ev, doc(SOON), 0.1, 0.2) == [("_live", "7d")], "F the event cannot be written: told next time, once", ev.rows)
with open(os.path.join(WS, ld.HL_EXPIRY_TOLD), "w") as fh:
    fh.write("{")
check(looks(ev, doc(SOON), 0.3, 0.4) == [("_live", "7d")], "F a broken mark file: told once more, and mended")
for d in ({"error": "ValueError"}, {}, {"hl_addresses": None}, {"hl_addresses": {"accounts": []}}, {"hl_addresses": {"accounts": {HL: None}}}):
    check(looks(fresh(), d, 0) == [], f"F {json.dumps(d)}: nothing, no error")

# ── D ──
src = {n: open(os.path.join(ROOT, "runtime", n), encoding="utf-8").read()
       for n in os.listdir(os.path.join(ROOT, "runtime")) if n.endswith(".py")}
check([n for n, s in src.items() if "broker_cert_expiring" in s] == ["local_daemon.py"], "D only the desktop daemon writes these events")
seen = []


class Fake:
    ws, events, status_path, _kinds_cache, started_at, version = WS, Events(), os.path.join(WS, "state", "s.json"), {}, 0, None
    secret, sched_restarts, _status_lock = "x", 0, __import__("threading").Lock()
    reporter = type("R", (), {"build_report": staticmethod(lambda: doc(SOON))})
    sup = type("S", (), {"info": lambda s: {}, "multi": lambda s: False})()
    cl = type("C", (), {"_ADD_PAUSED": {}, "__getattr__": lambda s, n: lambda *a: None})()
    pc = capl = spl = fbl = tcl = type("L", (), {"local_info": lambda s: None})()


ld.hl_expiry_events, real = lambda ws, d, ev: seen.append((os.path.exists(Fake.status_path), d.get("config"))), ld.hl_expiry_events
ld.Daemon.write_status(Fake())
ld.hl_expiry_events = real
check(seen == [(True, MONEY)], "D every status the daemon writes is looked at, after it is written", seen)

shutil.rmtree(BASE, ignore_errors=True)
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
