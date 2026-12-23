"""Hyperliquid's API wallet, asked by the account reader every 30 minutes (spec hyperliquid-trading v9 §3.5, §9;
Wei 2026-12-14: a refused wallet stops only that account, P1, the machine's other accounts trade on).

  ① one account: ok → nothing stops, the answer is kept and not asked again within 30 minutes, asked again after;
     gone / main_key / foreign / plain (v12) → state/HALT (source portfolio, the hl tag in the reason, no key value);
     asking fails (unknown, or the lib raises) → nothing stops and nothing is kept: the next run asks;
     a pause already on (the user's) is left as it was
  ② several accounts: hyperliquid__a2 refused → state/accounts/hyperliquid__a2/HALT only — no machine HALT, no
     other account's; the original account refused → state/accounts/hyperliquid/HALT only
  ③ main(): the reader puts `api_wallet` on each Hyperliquid account's entry and keeps the answers in
     manager/hl_wallet_check.json; a machine with no Hyperliquid writes no such file; a locked Hyperliquid
     (verified_modes empty) is never read, so never asked

Run: cd blave-agent && .venv/bin/python tests/check_hl_wallet_check.py
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hl-wallet-check-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "lib", "strategies"):
    os.makedirs(os.path.join(WS, d))
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
import account_reader as ar  # noqa: E402

ar.secret_imports.install(WS)
from lib import account_hyperliquid as A  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def P(*a):
    return os.path.join(WS, *a)


def halt(path="state/HALT"):
    try:
        with open(P(path)) as fh:
            return json.load(fh)
    except OSError:
        return None


def reset(env_text):
    shutil.rmtree(P("state"))
    os.makedirs(P("state"))
    with open(P(".env"), "w") as fh:
        fh.write(env_text)


ASKED = []


def answer(value):
    def fake(env):
        ASKED.append(env.get("HYPERLIQUID_API_KEY"))
        if isinstance(value, Exception):
            raise value
        return dict(value)
    A.api_wallet_status = fake


SECRET = "0x" + "5" * 64
ONE = f"HYPERLIQUID_API_KEY=0x{'ab' * 20}\nHYPERLIQUID_SECRET_KEY={SECRET}\n"
ENV1 = {"HYPERLIQUID_API_KEY": "0x" + "ab" * 20, "HYPERLIQUID_SECRET_KEY": SECRET}
T0 = 1_800_000_000

# ── ① one account ──────────────────────────────────────────────────────────────────────────────────────────────
reset(ONE)
state = {}
answer({"agent_check": "ok", "valid_until": 1790000000000})
r = ar._hl_wallet("hyperliquid", ENV1, state, T0)
check(r == {"agent_check": "ok", "valid_until": 1790000000000, "checked_at": T0} and halt() is None
      and state["hyperliquid"] == r, "① ok: nothing stops, the answer is kept", (r, halt()))
del ASKED[:]
ar._hl_wallet("hyperliquid", ENV1, state, T0 + 1799)
check(ASKED == [], "① …not asked again within 30 minutes", ASKED)
ar._hl_wallet("hyperliquid", ENV1, state, T0 + 1800)
check(len(ASKED) == 1, "① …asked again after 30 minutes", ASKED)

for status, tag in (("gone", "[hl_agent_gone]"), ("main_key", "[hl_main_key]"), ("foreign", "[hl_agent_foreign]"),
                    ("plain", "[hl_key_plain]")):
    reset(ONE)
    state = {}
    answer({"agent_check": status, "valid_until": None})
    r = ar._hl_wallet("hyperliquid", ENV1, state, T0)
    h = halt()
    check(r["agent_check"] == status and isinstance(h, dict) and h.get("source") == "portfolio"
          and h.get("reason", "").endswith(tag) and SECRET[2:] not in json.dumps(h) and "account" not in h,
          f"① {status}: the machine's HALT (its only account), source portfolio, reason ends {tag}, no key, no extra field", h)
    from lib import guard
    check(guard._halt_flag is False and os.environ.get("BLAVE_ACCOUNT") is None,
          f"① {status}: …this reader process is not left halted or tagged with the account")

for label, value in (("unknown", {"agent_check": "unknown", "valid_until": None}), ("the lib raises", RuntimeError("x")),
                     ("a word we do not know", {"agent_check": "weird"})):
    reset(ONE)
    state = {}
    answer(value)
    r = ar._hl_wallet("hyperliquid", ENV1, state, T0)
    check(r["agent_check"] == "unknown" and halt() is None and "hyperliquid" not in state,
          f"① {label}: nothing stops, nothing kept (asked again next run)", (r, state))

reset(ONE)
with open(P("state", "HALT"), "w") as fh:
    json.dump({"ts": "x", "reason": "user stop", "source": "web"}, fh)
answer({"agent_check": "gone", "valid_until": None})
ar._hl_wallet("hyperliquid", ENV1, {}, T0)
check(halt() == {"ts": "x", "reason": "user stop", "source": "web"}, "① a pause already on stays as it was", halt())

# renewed or reconnected: the answer kept is the old API wallet's (audit hl-web-026: up to 30 minutes of 已失效 after a
# renewal that went through)
OLD, NEW = "0x" + "1a" * 20, "0x" + "2b" * 20


def marked(agent):
    return {**ENV1, "HYPERLIQUID_SECRET_KEY": "vault:" + agent}


reset(ONE)
state = {}
answer({"agent_check": "gone", "valid_until": None})
r = ar._hl_wallet("hyperliquid", marked(OLD), state, T0)
check(set(r) == {"agent_check", "valid_until", "checked_at"}, "① the address stays out of the report", r)
del ASKED[:]
again = ar._hl_wallet("hyperliquid", marked(OLD), state, T0 + 60)
check(ASKED == [] and again == r, "① the same API wallet within 30 minutes: the kept answer, not asked", (again, ASKED))
answer(TimeoutError("t"))
r = ar._hl_wallet("hyperliquid", marked(NEW), state, T0 + 60)
check(r["agent_check"] == "unknown", "① renewed, Hyperliquid not reached: unknown, never the old wallet's answer", r)
answer({"agent_check": "ok", "valid_until": 1815000000000})
r = ar._hl_wallet("hyperliquid", marked(NEW), state, T0 + 120)
check(r == {"agent_check": "ok", "valid_until": 1815000000000, "checked_at": T0 + 120},
      "① …asked on the next run: the new wallet's state and expiry at once", r)
del ASKED[:]
ar._hl_wallet("hyperliquid", marked(NEW), state, T0 + 180)
check(ASKED == [], "① …then kept for 30 minutes as before", ASKED)
state = {"hyperliquid": {"agent_check": "gone", "valid_until": None, "checked_at": T0}}   # a file from before this
ar._hl_wallet("hyperliquid", marked(NEW), state, T0 + 60)
check(len(ASKED) == 1, "① an answer kept without its address is asked again once", ASKED)

# a pause that could not be written: the refusal is not kept, so the next run asks again and trips it then (W1)
reset(ONE)
from lib import guard  # noqa: E402
real_trip = guard.trip_halt
guard.trip_halt = lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
state = {}
answer({"agent_check": "gone", "valid_until": None})
ar._hl_wallet("hyperliquid", ENV1, state, T0)
guard.trip_halt = real_trip
check("hyperliquid" not in state and halt() is None, "① the pause could not be written: the refusal is not kept", state)
del ASKED[:]
ar._hl_wallet("hyperliquid", ENV1, state, T0 + 60)
check(len(ASKED) == 1 and (halt() or {}).get("source") == "portfolio" and "hyperliquid" in state,
      "① …the next run (well inside 30 minutes) asks again and trips the pause", (ASKED, halt()))

# ── ② several accounts ─────────────────────────────────────────────────────────────────────────────────────────
TWO = ONE + f"HYPERLIQUID__A2_API_KEY=0x{'cd' * 20}\nHYPERLIQUID__A2_SECRET_KEY=0x{'6' * 64}\n"
ENV2 = {"HYPERLIQUID_API_KEY": "0x" + "cd" * 20, "HYPERLIQUID_SECRET_KEY": "0x" + "6" * 64}
reset(TWO)
answer({"agent_check": "gone", "valid_until": None})
ar._hl_wallet("hyperliquid__a2", ENV2, {}, T0)
check(halt() is None and (halt("state/accounts/hyperliquid__a2/HALT") or {}).get("source") == "portfolio"
      and halt("state/accounts/hyperliquid/HALT") is None,
      "② hyperliquid__a2 refused: only its own pause — no machine HALT, the original account trades on",
      (halt(), halt("state/accounts/hyperliquid__a2/HALT"), halt("state/accounts/hyperliquid/HALT")))
reset(TWO)
ar._hl_wallet("hyperliquid", ENV1, {}, T0)
check(halt() is None and (halt("state/accounts/hyperliquid/HALT") or {}).get("reason", "").endswith("[hl_agent_gone]")
      and halt("state/accounts/hyperliquid__a2/HALT") is None,
      "② the original account refused on a machine with several: only state/accounts/hyperliquid/HALT")
check(os.environ.get("BLAVE_ACCOUNT") is None, "② this process is left with no BLAVE_ACCOUNT")

# ── ③ main() ────────────────────────────────────────────────────────────────────────────────────────────────────
ar._kick_portfolio_reporter = lambda: None
A.vault_deposits = lambda env, since_ms=None: ([], 1)   # its own test: check_hl_vault_watch
ar._read_budgeted = lambda vid, env, deadline, flow_state, key=None: {
    "ok": True, "equity": 1.0, "currency": "USDC", "accounts": None, "positions": [], "holdings": None, "error": None}
real_dormant = ar.venue_traits.dormant
ar.venue_traits.dormant = lambda ws: frozenset()
reset(TWO)
answer({"agent_check": "ok", "valid_until": 5})
del ASKED[:]
ar.main()
out = json.load(open(P("manager", "account.json")))["venues"]
kept = json.load(open(P("manager", "hl_wallet_check.json")))
check(out["hyperliquid"]["api_wallet"]["agent_check"] == "ok" and out["hyperliquid__a2"]["api_wallet"]["valid_until"] == 5
      and set(kept) == {"hyperliquid", "hyperliquid__a2"} and sorted(ASKED) == ["0x" + "ab" * 20, "0x" + "cd" * 20],
      "③ main(): each Hyperliquid account asked with its own keys, api_wallet on its entry, answers kept",
      (out, kept, ASKED))
del ASKED[:]
ar.main()
check(ASKED == [], "③ …the next run within 30 minutes does not ask", ASKED)
os.remove(P("manager", "hl_wallet_check.json"))
reset("OKX_API_KEY=not-a-real-o\nOKX_SECRET_KEY=not-a-real-s\nOKX_PASSPHRASE=not-a-real-p\n")
ar.main()
check(not os.path.exists(P("manager", "hl_wallet_check.json")) and ASKED == [],
      "③ a machine with no Hyperliquid writes no wallet file and asks nothing")
ar.venue_traits.dormant = real_dormant
ar.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ()
reset(ONE)
ar.main()
check(ASKED == [] and "hyperliquid" not in json.load(open(P("manager", "account.json")))["venues"],
      "③ locked (verified_modes empty): never read, never asked", ASKED)

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
