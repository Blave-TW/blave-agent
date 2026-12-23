"""Money put in a vault from a bound Hyperliquid account → one hl_vault_deposit event, P1 at the platform (spec
hyperliquid-trading v13 §9, Wei 12-21). Ledger rows are shaped as read off public accounts (mainnet, 2026-12-23).

  A lib.account_hyperliquid.vault_deposits: starts at Hyperliquid's own time; only vaultDeposit rows after the cursor;
    the cursor goes to the last row, whatever its type; a bad row hides nothing; failures raise
  B runtime/account_reader._hl_vault_watch: nothing on the first look, one event per look with deposits, never twice,
    every 5 minutes; a failed look or an unwritten event is made up for later; progress that cannot be written: not
    told; another main address starts over;
    no pause, no main address in the event
  C main(): bound accounts only, the state file goes with the account; the looks come after every file is written and
    reported, stop at the run's deadline, and one reader looks at a time

Run: cd blave-agent && .venv/bin/python tests/check_hl_vault_watch.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hl-vault-watch-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "lib", "strategies"):
    os.makedirs(os.path.join(WS, d))
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_HL_TESTNET"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
import account_reader as ar  # noqa: E402

ar.secret_imports.install(WS)
from lib import account_hyperliquid as A  # noqa: E402
from lib import hl_sign  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


MAIN, OTHER, HLP, THIEF = ("0x" + c * 20 for c in ("ab", "cd", "df", "66"))
ENV = {"HYPERLIQUID_API_KEY": MAIN.replace("ab", "AB", 1), "HYPERLIQUID_SECRET_KEY": "vault:0x" + "1a" * 20}
NOW_MS = 1_798_005_547_523
LEDGER, SENT = [], []
DOWN = None


def post(url, payload, timeout):
    SENT.append(payload)
    if DOWN is not None:
        raise DOWN
    if payload["type"] == "exchangeStatus":
        return {"specialStatuses": None, "time": NOW_MS}
    if payload["type"] == "userNonFundingLedgerUpdates":
        return LEDGER if not isinstance(LEDGER, list) else [r for r in LEDGER if not isinstance(r, dict)
                                                            or not isinstance(r.get("time"), int) or r["time"] >= payload["startTime"]]
    raise AssertionError(payload)


hl_sign._post_info = post


def row(ms, kind="vaultDeposit", **delta):
    d = {"type": kind, **({"vault": HLP, "usdc": "5.0"} if kind == "vaultDeposit" else {}), **delta}
    return {"time": NOW_MS + ms, "hash": "0x" + format(ms % 10 ** 6, "064x"), "delta": d}


# ── A the lib ──────────────────────────────────────────────────────────────────────────────────────────────────
check(A.vault_deposits(ENV) == ([], NOW_MS) and SENT == [{"type": "exchangeStatus"}],
      "A no cursor yet: starts at Hyperliquid's time, the ledger is not asked", SENT)
LEDGER = [row(-5), row(0), row(10, usdc="1000000.0"), row(20, "send", usdc="7"), row(30, "vaultWithdraw", vault=HLP),
          row(40, "vaultCreate", vault=THIEF, usdc="100"), row(50, "deposit", usdc="9")]
rows, cur = A.vault_deposits(ENV, NOW_MS)
check([(r["ts"], r["usdc"], r["vault"]) for r in rows] == [(NOW_MS + 10, 1000000.0, HLP)] and cur == NOW_MS + 50
      and SENT[-1] == {"type": "userNonFundingLedgerUpdates", "user": MAIN, "startTime": NOW_MS + 1},
      "A only vaultDeposit after the cursor; the cursor passes the last row", (rows, cur, SENT[-1]))
LEDGER = ["x", {"time": "1"}, {"time": NOW_MS + 5, "delta": None}, row(60, usdc="?"), row(61, usdc="NaN")]
rows, cur = A.vault_deposits(ENV, NOW_MS)
check([r["usdc"] for r in rows] == [None, None] and cur == NOW_MS + 61, "A bad rows are skipped; an unread amount still counts", rows)
LEDGER = []
check(A.vault_deposits(ENV, NOW_MS) == ([], NOW_MS), "A nothing new: the cursor stays")
for label, ledger, down in (("not a list", {"error": "x"}, None), ("not reached", [], TimeoutError("t"))):
    LEDGER, DOWN = ledger, down
    try:
        got = A.vault_deposits(ENV, NOW_MS)
    except A.HyperliquidError as e:
        got = e.code
    check(got in ("unreadable", "info_failed"), f"A the ledger {label} → an error, never no deposits", got)
LEDGER, DOWN = [], None

# ── B the watch ────────────────────────────────────────────────────────────────────────────────────────────────
T0 = 1_800_000_000


def events():
    try:
        with open(ar.events.EVENTS_PATH, encoding="utf-8") as f:
            return [json.loads(x) for x in f]
    except OSError:
        return []


LEDGER = [row(-1000)]
state = {}
ar._hl_vault_watch("hyperliquid", ENV, state, T0)
check(events() == [] and state["hyperliquid"]["cursor"] == NOW_MS, "B first look: older deposits are not told", (events(), state))
del SENT[:]
LEDGER = [row(-1000), row(10, usdc="5.0"), row(20, vault=THIEF, usdc="120.5")]
ar._hl_vault_watch("hyperliquid", ENV, state, T0 + 299)
check(SENT == [] and events() == [], "B not asked again within 5 minutes", SENT)
ar._hl_vault_watch("hyperliquid", ENV, state, T0 + 300)
ev = events()
check(len(ev) == 1 and ev[0]["type"] == "hl_vault_deposit" and ev[0]["ts"] == (NOW_MS + 20) // 1000
      and ev[0]["payload"] == {"venue": "hyperliquid", "count": 2, "usdc": 125.5, "vault": THIEF, "tx": row(20)["hash"]},
      "B two deposits: one event with the sum, the count and the larger one's vault and transaction", ev)
check(MAIN not in json.dumps(ev).lower() and "1a" * 20 not in json.dumps(ev), "B the event holds neither address of the user's")
check(not os.path.exists(os.path.join(WS, "state", "HALT")), "B it tells, it does not pause")
with open(ar.HL_VAULT_PATH, encoding="utf-8") as f:
    check(json.load(f) == state, "B the cursor is on disk as soon as the event is")
ar._hl_vault_watch("hyperliquid", ENV, state, T0 + 600)
check(len(events()) == 1, "B the same deposits are not told twice", events())

DOWN = TimeoutError("t")
LEDGER.append(row(400, usdc=None))
ar._hl_vault_watch("hyperliquid", ENV, state, T0 + 900)
DOWN = None
check(len(events()) == 1, "B Hyperliquid not reached: nothing told")
real, ar.events.append = ar.events.append, lambda *a, **k: None
ar._hl_vault_watch("hyperliquid", ENV, state, T0 + 1200)
ar.events.append = real
with open(ar.HL_VAULT_PATH, encoding="utf-8") as f:
    check(json.load(f) == state, "B the event not written: the progress on disk goes back too")
write, ar._write_hl_vault_state = ar._write_hl_vault_state, lambda st: False
for _ in range(3):
    ar._hl_vault_watch("hyperliquid", ENV, state, T0 + 1200)
ar._write_hl_vault_state = write
check(len(events()) == 1, "B the progress cannot be written: not told, instead of told every run", events()[1:])
ar._hl_vault_watch("hyperliquid", ENV, state, T0 + 1260)
check(len(events()) == 2 and events()[-1]["payload"]["usdc"] is None and events()[-1]["payload"]["count"] == 1,
      "B …nor the event written: the next look tells the deposit made meanwhile", events()[1:])

ar._hl_vault_watch("hyperliquid", {**ENV, "HYPERLIQUID_API_KEY": OTHER}, state, T0 + 1261)
check(state["hyperliquid"]["id"].endswith(OTHER) and state["hyperliquid"]["cursor"] == NOW_MS and len(events()) == 2,
      "B another main address under the same account: starts over", state)
state = {"hyperliquid__a2": {"id": A.get_account_id(ENV), "cursor": NOW_MS + 399, "checked_at": T0}}
ar._hl_vault_watch("hyperliquid__a2", ENV, state, T0 + 300, several=True)
check(events()[-1]["payload"].get("account") == "hyperliquid__a2" and events()[-1]["payload"]["venue"] == "hyperliquid",
      "B several accounts: the event names the account", events()[-1])
n = len(SENT)
ar._hl_vault_watch("hyperliquid", ENV, None, T0)
fn = A.vault_deposits
del A.vault_deposits
ar._hl_vault_watch("hyperliquid", ENV, {}, T0)
A.vault_deposits = fn
ar._hl_vault_watch("hyperliquid", {}, {}, T0)
check(len(SENT) == n, "B state file not readable now, an older lib, no address: nothing asked, nothing raised")

# ── C main() ───────────────────────────────────────────────────────────────────────────────────────────────────
ar._kick_portfolio_reporter = lambda: None
ar._read_budgeted = lambda vid, env, deadline, flow_state, key=None: {
    "ok": True, "equity": 1.0, "currency": "USDC", "accounts": None, "positions": [], "holdings": None, "error": None}
A.api_wallet_status = lambda env: {"agent_check": "ok", "valid_until": None}
dormant, ar.venue_traits.dormant = ar.venue_traits.dormant, lambda ws: frozenset()


def run(env_text):
    with open(os.path.join(WS, ".env"), "w") as fh:
        fh.write(env_text)
    del SENT[:]
    ar.main()
    with open(ar.HL_VAULT_PATH, encoding="utf-8") as fh:
        return json.load(fh)


ONE = f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:0x{'1a' * 20}\n"
os.remove(ar.HL_VAULT_PATH)
kept = run(ONE + f"HYPERLIQUID__A2_API_KEY={OTHER}\nHYPERLIQUID__A2_SECRET_KEY=vault:0x{'2b' * 20}\n")
check(set(kept) == {"hyperliquid", "hyperliquid__a2"} and len(SENT) == 2, "C each bound account has its own cursor", kept)
order, LIB = [], A.vault_deposits
A.vault_deposits = lambda env, cur: order.append(("look", os.path.exists(ar.OUT_PATH), os.path.exists(ar.HL_WALLET_PATH))) or ([], 1)
ar._kick_portfolio_reporter = lambda: order.append("report")
for p in (ar.OUT_PATH, ar.HL_WALLET_PATH, ar.HL_VAULT_PATH):
    os.path.exists(p) and os.remove(p)
run(ONE)
check(order == ["report", ("look", True, True)], "C account.json and the wallet state are written and reported before Hyperliquid is asked", order)
os.remove(ar.HL_VAULT_PATH)
clock, ar.time.monotonic = ar.time.monotonic, lambda: 100.0
del order[:]
ar._hl_vault_looks([("hyperliquid", ENV, False)], ["hyperliquid"], 100.0)
check(order == [], "C past the run's deadline: left to the next run", order)
ar._hl_vault_looks([("hyperliquid", ENV, False)], ["hyperliquid"], 100.1)
check(len(order) == 1, "C …time left: asked", order)
ar.time.monotonic = clock
os.remove(ar.HL_VAULT_PATH)
with ar._hl_vault_turn() as first:
    ar._hl_vault_looks([("hyperliquid", ENV, False)], ["hyperliquid"], None)
    check(first and len(order) == 1, "C another reader looking now (手動重測): this one leaves it", order)
ar._hl_vault_looks([("hyperliquid", ENV, False)], ["hyperliquid"], None)
check(len(order) == 2, "C …and it is free again afterwards", order)
A.vault_deposits, ar._kick_portfolio_reporter = LIB, lambda: None
kept = run("OKX_API_KEY=not-a-real-o\nOKX_SECRET_KEY=not-a-real-s\nOKX_PASSPHRASE=not-a-real-p\n")
check(kept == {} and SENT == [], "C unbound: its cursor goes, so a later bind starts at that moment", (kept, SENT))
ar.venue_traits.dormant = dormant
ar.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ()
kept = run(ONE)
check(kept == {} and SENT == [], "C locked (verified_modes empty, not on the list): never asked", (kept, SENT))

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
