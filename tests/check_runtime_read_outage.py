"""The runtime's new report fields for 讀不到帳戶 (spec desktop-halt-silent-2026-12-15): runtime only, so it runs
on main's lib too (the runtime ships before the lib: blave-agent-update-channels).

1. portfolio_reporter.read_outage: state/reconciler_outage.json → reconciler.outage / trade_accounts[].outage
   {since, last, venue, kind, minutes, long}; long from 30 minutes; a record older than the reconciler keeps
   (1 h) or one that does not parse → None. An added account reads its own folder.
2. halt_state: a HALT left by the old three-strikes rule (reason "N consecutive position-read errors …") carries
   kind "read" and the venue; any other HALT carries neither.
3. venues(): .env there but unreadable → {} as before, and build_report says venues_unread.
4. account_reader: 統一's 查無資料 empty read carries positions_no_data, and positions_untrusted when the bot's
   book holds rows there (or cannot be read).

Run: cd blave-agent && python3 tests/check_runtime_read_outage.py
"""
import json, os, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="runtime-read-outage-")
os.makedirs(os.path.join(TMP, "state"), exist_ok=True)
os.makedirs(os.path.join(TMP, "manager"), exist_ok=True)
os.chdir(TMP)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP
os.environ["BLAVE_AGENT_WORKSPACE"] = TMP
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "runtime"))

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


import portfolio_reporter as reporter  # noqa: E402

STATE = os.path.join(TMP, "state")
T0 = 1_796_000_000.0


def outage(doc, folder=STATE):
    with open(os.path.join(folder, "reconciler_outage.json"), "w") as f:
        json.dump(doc, f)


# ── 1. read_outage ────────────────────────────────────────────────────────────
check(reporter.read_outage(STATE, now=T0) is None, "no outage file → None (reads are fine)")
outage({"since": T0, "last": T0 + 1700, "venue": "president", "announced": False, "kind": "unknown"})
ro = reporter.read_outage(STATE, now=T0 + 29 * 60)
check(ro == {"since": int(T0), "last": int(T0 + 1700), "venue": "president", "kind": "unknown", "minutes": 29,
             "long": False}, "29 min: the record, not long", ro)
ro = reporter.read_outage(STATE, now=T0 + 30 * 60)
check(ro and ro["long"] is True and ro["minutes"] == 30, "30 min: long — the pages stop saying 執行中", ro)
check(reporter.READ_OUTAGE_LONG_S == 1800 and reporter.READ_OUTAGE_STALE_S == 3600,
      "thresholds = the reconciler's UNREACHABLE_EVENT_AFTER_S / OUTAGE_STALE_S")
check(reporter.read_outage(STATE, now=T0 + 1700 + 3601) is None,
      "a record whose last failure is over an hour old (the reconciler is gone) → None")
outage({"since": T0, "last": T0 + 60, "venue": "okx"})
check(reporter.read_outage(STATE, now=T0 + 120)["kind"] == "transient", "a record from before the kind field → transient")
for bad in ({"since": "x"}, {"last": T0}, [], {"since": float("nan")}):
    outage(bad)
    check(reporter.read_outage(STATE, now=T0) is None, f"unreadable record {bad!r} → None")
with open(os.path.join(STATE, "reconciler_outage.json"), "w") as f:
    f.write("{")
check(reporter.read_outage(STATE, now=T0) is None, "a half-written file → None")
os.remove(os.path.join(STATE, "reconciler_outage.json"))
acct = os.path.join(STATE, "accounts", "binance__a2")
os.makedirs(acct, exist_ok=True)
outage({"since": T0, "last": T0 + 1900, "venue": "binance", "announced": True, "kind": "transient"}, acct)
ro = reporter.read_outage(reporter._account_state("binance__a2"), now=T0 + 1900)
check(ro and ro["long"] is True and ro["venue"] == "binance", "an added account's own outage file is read", ro)
src = open(os.path.join(ROOT, "runtime", "portfolio_reporter.py"), encoding="utf-8").read()
check('"outage": read_outage(),' in src and '"outage": read_outage(st),' in src,
      "build_report puts it under reconciler and under each trade_accounts row")

# ── 2. a legacy read HALT in fields ───────────────────────────────────────────
HALT = os.path.join(STATE, "HALT")
for reason, venue in (("3 consecutive position-read errors the bot could not classify (last: president None: "
                       "president worker error: RuntimeError: get_position failed: <html>503</html>)", "president"),
                      ("3 consecutive position-read errors the bot could not classify (last: ? RuntimeError: x)", None),
                      ("4 consecutive position-read errors the bot could not classify (last: binance__a2 -1021: x)",
                       "binance__a2")):
    with open(HALT, "w") as f:
        json.dump({"reason": reason, "source": "reconciler", "ts": "2026-12-11T11:53:00+08:00"}, f)
    h = reporter.halt_state()
    check(h["halted"] and h.get("kind") == "read" and h.get("venue") == venue, f"legacy read HALT → kind read, venue {venue}", h)
for reason in ("the exchange rejected the API key / permission (okx 50111)", "user request", None):
    with open(HALT, "w") as f:
        json.dump({"reason": reason, "source": "reconciler"}, f)
    h = reporter.halt_state()
    check("kind" not in h and "venue" not in h, f"any other HALT carries neither: {reason!r}", h)
os.remove(HALT)

# ── 3. .env unreadable ────────────────────────────────────────────────────────
envp = os.path.join(TMP, ".env")
check(reporter.venues() == {} and reporter._venues_unread is False, "no .env = nothing bound, not 'unread'")
with open(envp, "w") as f:
    f.write("OKX_API_KEY=k\nOKX_SECRET_KEY=s\n")
_real_read = reporter._read_lines
reporter._read_lines = lambda path: (_ for _ in ()).throw(PermissionError(13, "locked"))
reporter.atomic_file.REPLACE_RETRY_DELAYS = ()
check(reporter.venues() == {} and reporter._venues_unread is True, ".env there but unreadable → {} as before, flag set")
reporter._read_lines = _real_read
check("okx" in reporter.venues() and reporter._venues_unread is False, "…readable again → venues back, flag cleared")
check('**({"venues_unread": True} if vens_unread else {}),' in src and "vens_unread = _venues_unread" in src,
      "build_report reports it next to venues, captured right after its own venues() call")
os.remove(envp)

# ── 4. account_reader: 統一's 查無資料 ────────────────────────────────────────
import account_reader  # noqa: E402
import lib.portfolio as _pf  # noqa: E402
from lib import account_president as ap  # noqa: E402

SNAP = os.path.join(STATE, "president_account.json")
ap._SNAPSHOT = SNAP
ROW = {"root": "TXF", "productid": "TXFL6", "month": "202612", "net": -1, "avg_cost_buy": 0.0,
       "avg_cost_sell": 23000.0, "floating_pnl": 0.0, "point_value": 200}


def snap(**over):
    doc = {"ok": True, "equity": 100000.0, "margin_error": None, "positions": [dict(ROW)],
           "positions_no_data": False, "listed": {"TXF": ["TXFL6", "TXFA7"]}, "read_at": time.time()}
    doc.update(over)
    with open(SNAP, "w", encoding="utf-8") as f:
        json.dump(doc, f)


BOOK = {}
_pf.ledger_positions = lambda venue=None: dict(BOOK)
snap(positions=[], positions_no_data=True)
e1 = account_reader.read_venue("president", {})
check(e1["ok"] and e1["positions"] == {} and e1.get("positions_no_data") is True and "positions_untrusted" not in e1,
      "查無資料 with an empty book → an empty read it trusts, flagged positions_no_data", e1)
BOOK["TXF"] = {"side": "short", "size": 1.0}
e2 = account_reader.read_venue("president", {})
check(e2["ok"] and e2.get("positions_untrusted") is True, "…the bot's book holds TXF → positions_untrusted", e2)
BOOK.clear()
with open(os.path.join(TMP, "manager", "last_reconcile.json"), "w") as f:
    json.dump({"actual": {"TXF": {"side": "short", "size": 1.0, "exchange": "president"}}}, f)
check("positions_untrusted" not in account_reader.read_venue("president", {}),
      "…the per-account last_reconcile.json is not read (book half only: a last good read would stay stuck "
      "after the bot closes)")
_pf.ledger_positions = lambda venue=None: (_ for _ in ()).throw(OSError("locked"))
check(account_reader.read_venue("president", {}).get("positions_untrusted") is True,
      "…a book that cannot be read counts as held (same as the reconciler)")
snap()
e4 = account_reader.read_venue("president", {})
check(e4["ok"] and e4["positions"] and "positions_no_data" not in e4 and "positions_untrusted" not in e4,
      "a normal read carries neither flag", e4)

print("\ncheck_runtime_read_outage: " + ("PASS" if not fails else f"FAILED ({fails})"))
sys.exit(1 if fails else 0)
