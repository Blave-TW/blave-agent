"""Minimal check: a 群益 close from 全部平倉 that did not report its whole fill is parked in the
reconciler's file (manager/flatten._capital_park_close → reconciler._capital_park), and the
reconciler settles it like its own sends (audit capital-fill-fix-r2 P2-1 / P3-3):
  - 'sent' / 0 (the overfill guard's answer, or no report) → a reduce leg with broker_ack;
  - the reconciler's next close and entry on that root wait; flatten's next press is held;
  - the account moved by the close → booked as a late fill; unchanged past the hold → cleared;
  - a short fill parks the rest; a full fill parks nothing (unless the root has a row);
  - the baseline is read once per root per run and moves with this run's fills;
  - any failure in the park never raises (the close is already out).
Run: cd blave-agent && .venv/bin/python tests/check_capital_flatten_park.py
"""
import json
import os
import sys
import tempfile
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO_ENV = os.path.join(ROOT, ".env")


def _no_repo_env(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes)):
        if os.path.abspath(os.fsdecode(args[0])) == _REPO_ENV:
            raise RuntimeError("test tried to open the repo .env")


sys.addaudithook(_no_repo_env)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "manager"))
import flatten  # noqa: E402  (chdir's to ROOT: moved off it right below, before anything writes)
os.chdir(tempfile.mkdtemp(prefix="capital-flat-park-", dir=os.environ.get("SCRATCHPAD") or None))
for d in ("state", "manager"):
    os.makedirs(d)
import lib.portfolio as portfolio  # noqa: E402
from lib import guard, tw_clock  # noqa: E402

tw_clock.queued_until = lambda now=None: None  # in session
tw_clock.close_hold = lambda now=None: None  # the broker takes closes (else flatten defers them)

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


rec = flatten._reconciler()
check(rec.CAPITAL_PENDING_PATH == flatten.CAPITAL_PENDING_PATH and rec is flatten._reconciler(),
      "the reconciler is loaded once and parks into flatten's path")
nets_calls = []
NETS = {"TM2611": 1.0}
rec._capital_nets = lambda root=None: nets_calls.append(root) or {c: v for c, v in NETS.items()}
booked = []
_late_fill_or_halt = rec._book_late_fill_or_halt
rec._book_late_fill_or_halt = lambda *a, **k: booked.append(a) or True
portfolio._booked_park_ids = lambda field="unconfirmed_park_id": set()
sent = []
import lib.order_capital as oc  # noqa: E402
oc.place_futures_market_order = lambda *a, **k: sent.append(a) or {"status": "filled", "fill_qty": 1.0}


def pending():
    return rec._pending_sent(rec.CAPITAL_PENDING_PATH)


def reset():
    flatten._CAP_BASE.clear()
    nets_calls.clear(); booked.clear(); sent.clear()
    if os.path.exists(rec.CAPITAL_PENDING_PATH):
        os.remove(rec.CAPITAL_PENDING_PATH)


SENT0 = {"status": "sent", "executed_qty": 0.0, "avg_price": 0.0, "resolved_symbol": "TM0000", "seq_no": "0000000000042"}

# 1. 'sent' / 0 → parked as a reduce leg the broker took
reset()
base = flatten._capital_base("TMF")
pid = flatten._capital_park_close("TMF", "long", 1, SENT0, base)
row = pending().get("TMF") or {}
leg = (row.get("legs") or [{}])[0]
check(isinstance(pid, str) and row.get("lots") == -1.0 and row.get("months_expected") == {"TM2611": 1.0}
      and leg.get("intent") == "reduce" and leg.get("broker_ack") is True and leg.get("seq_no") == "0000000000042",
      f"flatten's sent/0 close of 1 long → parked: -1 lot, reduce, broker_ack, baseline the pre-send read ({row})")

# 2. while parked: flatten's next press is held, the reconciler's close and entry wait
held, until = flatten._capital_close_queued("TMF")
check(held and until and until > time.time(), "flatten's next press on TMF is held by the park row")
check(rec._capital_place_order("TMF", -1, {"type": "futures_contracts"}, reduce_only=True) is False
      and rec._capital_place_order("TMF", 1, {"type": "futures_contracts"}) is False and not sent,
      "the reconciler sends neither a close nor an entry on TMF while the row is there (P3-3)")

# 3. settled by the claim
NETS = {"TM2611": 0.0}
rec._capital_claim_pending(time.time())
check(len(booked) == 1 and booked[0][3:5] == ("TM2611", -1.0) and "TMF" not in pending(),
      f"the account shows the close (1 → 0): booked as a late -1 in TM2611, row gone ({booked})")
reset()
NETS = {"TM2611": 1.0}
flatten._capital_park_close("TMF", "long", 1, SENT0, flatten._capital_base("TMF"))
rec._capital_claim_pending(time.time())
check("TMF" in pending() and not booked, "account unchanged inside the hold: kept (may sit queued to the open)")
rec._capital_claim_pending(time.time() + rec.QUEUED_HOLD_S + 60)
check("TMF" not in pending() and not booked, "account unchanged past the hold: cleared, nothing booked (the book keeps its lot)")

# 4. short and full fills
reset()
NETS = {"TM2611": 2.0}
flatten._capital_park_close("TMF", "long", 2, {"status": "filled", "executed_qty": 1.0, "resolved_symbol": "TM2611",
                                               "seq_no": "S2"}, flatten._capital_base("TMF"))
row = pending().get("TMF") or {}
check(row.get("lots") == -1.0 and row.get("months_expected") == {"TM2611": 1.0},
      f"close 2, 1 filled: the other lot parked against 2 - 1 ({row})")
reset()
r = flatten._capital_park_close("TMF", "short", 1, {"status": "filled", "executed_qty": 1.0, "resolved_symbol": "TM2611"},
                                flatten._capital_base("TMF"))
check(r is None and not os.path.exists(rec.CAPITAL_PENDING_PATH), "a full fill with no row parks nothing")

# 5. one baseline read per root per run, moved by this run's fills
reset()
NETS = {"TM2611": 1.0, "TM2612": 1.0}
b1 = flatten._capital_base("TMF")
flatten._capital_park_close("TMF", "long", 1, {"status": "filled", "executed_qty": 1.0, "resolved_symbol": "TM2611"}, b1)
b2 = flatten._capital_base("TMF")
check(nets_calls == ["TMF"] and b1 == {"TM2611": 1.0, "TM2612": 1.0} and b2 == {"TM2611": 0.0, "TM2612": 1.0},
      f"second close on TMF: baseline from the same read, moved by the first close's fill ({b1} → {b2})")

# 6. a failing park never raises
reset()
real = rec._capital_park
rec._capital_park = lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
try:
    r = flatten._capital_park_close("TMF", "long", 1, SENT0, None)
    ok = r is False
except Exception as e:
    ok = False
    r = e
rec._capital_park = real
check(ok, f"a park that raises returns False, the flatten goes on ({r})")
rec._capital_nets = lambda root=None: (_ for _ in ()).throw(RuntimeError("worker down"))
check(flatten._capital_base("TMF") is None, "a failed baseline read → None (the reconciler parks without one too)")

# 7. a row the account does not explain, under the user's stop (every 全部平倉 park sits under one):
# the user's HALT keeps its source and reason; the row goes beside it as an order_errors row (audit 0149 B-P2-1)
reset()
rec._capital_nets = lambda root=None: {c: v for c, v in NETS.items()}
NETS = {"TM2611": 2.0}
if os.path.exists("manager/order_errors.json"):
    os.remove("manager/order_errors.json")
guard.trip_halt("用戶按了全部平倉", "web")
ts0 = guard.halt_info()["ts"]
pid = flatten._capital_park_close("TMF", "long", 2, SENT0, flatten._capital_base("TMF"))
NETS = {"TM2611": 1.0}   # the user closed 1 lot by hand in the Capital app
for i in range(rec.PENDING_SENT_MAX_READS):
    rec._capital_claim_pending(time.time() + i)
info = guard.halt_info() or {}
errs = json.load(open("manager/order_errors.json")) if os.path.exists("manager/order_errors.json") else []
row = pending().get("TMF") or {}
check(info.get("source") == "web" and info.get("reason") == "用戶按了全部平倉" and info.get("ts") == ts0
      and [u.get("park_id") for u in info.get("unexplained") or []] == [pid]
      and "對不上" in info["unexplained"][0].get("reason", "") and info["unexplained"][0].get("venue") == "capital",
      f"three unexplained reads under the user's stop: source, reason and ts stay the user's; the park goes "
      f"into the HALT's unexplained list for the platform's halt P1 ({info})")
audit = [json.loads(ln) for ln in open("state/audit.jsonl", encoding="utf-8")
         if '"park_unexplained_under_halt"' in ln]
check(row.get("halted") is True and not errs and len(audit) == 1 and audit[0].get("park_id") == pid
      and audit[0].get("halt_source") == "web" and "對不上" in audit[0].get("reason", ""),
      f"…the row is marked halted; no order_errors row (its copy says closes go on), audit with the park id ({errs}, {audit})")
rec._capital_claim_pending(time.time() + 10)
check(not os.path.exists("manager/order_errors.json")
      and sum('"park_unexplained_under_halt"' in ln for ln in open("state/audit.jsonl", encoding="utf-8")) == 1
      and len((guard.halt_info() or {}).get("unexplained") or []) == 1,
      "…and nothing more on the next round")
guard.clear_halt("test")
rec._capital_claim_pending(time.time() + 20)   # the user released it: the lots are theirs
check(not os.path.exists("manager/order_errors.json") and "TMF" not in pending(),
      "released: the row is dropped as the user's, no order_errors row to release into a 'did not fill' P3")
# no HALT on: the reconciler trips its own, as before
reset()
NETS = {"TM2611": 2.0}
flatten._capital_park_close("TMF", "long", 2, SENT0, flatten._capital_base("TMF"))
NETS = {"TM2611": 1.0}
for i in range(rec.PENDING_SENT_MAX_READS):
    rec._capital_claim_pending(time.time() + i)
info = guard.halt_info() or {}
check(info.get("source") == "reconciler" and "對不上" in info.get("reason", ""),
      f"no HALT on: three unexplained reads trip the reconciler's HALT ({info})")
check(info.get("park_mismatch") == {"park_id": rec._park_id("capital:TMF", pending()["TMF"]), "venue": "capital", "symbol": "TMF"}
      and "unexplained" not in info,
      f"…and it says which account and symbol, not in `unexplained` (the platform would raise a second P1) ({info})")

guard.clear_halt("test")

# 8. 統一's claim takes the same rule (_president_claim_pending → _park_unexplained)
pres_nets = {"TMFK6": 1.0}
rec._president_nets = lambda: dict(pres_nets)


def pres_rounds():
    json.dump({"TMFK6": {"root": "TMF", "productid": "TMFK6", "lots": -2.0, "net_expected": 2.0,
                         "legs": [{"at": 1.0, "lots": -2.0, "status": "sent"}], "reads": []}},
              open(rec.PENDING_SENT_PATH, "w"))
    for i in range(rec.PENDING_SENT_MAX_READS):
        rec._president_claim_pending(time.time() + 3 * rec.QUEUED_HOLD_S + i)
    return (rec._pending_sent(rec.PENDING_SENT_PATH).get("TMFK6") or {}).get("halted"), guard.halt_info() or {}


guard.trip_halt("用戶按了停止", "web")
halted_row, info = pres_rounds()
check(halted_row is True and info.get("source") == "web" and info.get("reason") == "用戶按了停止"
      and not os.path.exists("manager/order_errors.json")
      and [u.get("venue") for u in info.get("unexplained") or []] == ["president"],
      f"統一 under the user's stop: three unexplained reads keep the user's HALT, row halted, no row written ({info})")
guard.clear_halt("test")
halted_row, info = pres_rounds()
check(halted_row is True and info.get("source") == "reconciler" and "對不上" in info.get("reason", ""),
      f"統一 with no HALT on: the reconciler trips its own ({info})")
check(info.get("park_mismatch") == {"park_id": "TMFK6@1.0", "venue": "president", "symbol": "TMFK6"} and "unexplained" not in info,
      f"統一: which account and symbol, on the HALT itself ({info})")

# 9. the pause's own fields: a second order found under it, an account process, an account trip that rewrites its reason, an older guard
rec._park_unexplained("second", "TXF", "capital", "capital:TXF@2")
info = guard.halt_info() or {}
check((info.get("park_mismatch") or {}).get("symbol") == "TMFK6" and [u["park_id"] for u in info.get("unexplained") or []] == ["capital:TXF@2"],
      f"a second one under that pause goes to `unexplained` (its own P1); the first stays ({info})")
_first = info
rec._halt("account changed", "", retrip=True, notify=False)
info = guard.halt_info() or {}
check(info.get("reason") == "account changed" and "park_mismatch" not in info
      and [(u["park_id"], u["reason"][:3]) for u in info.get("unexplained") or []] == [("TMFK6@1.0", _first["reason"][:3]), ("capital:TXF@2", "sec")]
      and abs(info["unexplained"][0]["at"] - datetime.fromisoformat(_first["ts"]).timestamp()) < 1e-3,
      f"the reconciler rewrites the reason of its own pause: the mismatch moves to `unexplained` with its own time and words, the order found under it stays ({info})")
guard.clear_halt("test")
os.environ["BLAVE_ACCOUNT"] = "capital__a3"
try:
    rec._park_unexplained("m", "TMF", "capital", "capital:TMF@3")
finally:
    del os.environ["BLAVE_ACCOUNT"]
info = guard.halt_info() or {}
check(info.get("park_mismatch") == {"park_id": "capital:TMF@3", "venue": "capital", "symbol": "TMF", "account": "capital__a3"},
      f"a process of one account names it ({info})")
guard.clear_halt("test")
_trip = guard.trip_halt
guard.trip_halt = lambda reason, source: _trip(reason, source)
try:
    rec._park_unexplained("m", "TMF", "capital", "capital:TMF@4")
finally:
    guard.trip_halt = _trip
check((guard.halt_info() or {}).get("reason") == "m", "a guard from before trip_halt took fields: paused all the same")
guard.clear_halt("test")
guard.clear_halt("test")

# 10. the account was already paused on its own: its process notes the order on that account's file, state/HALT stays off, and the
#     report's trade_accounts[].halt carries it in the shape the whole machine's halt has
os.environ.setdefault("BLAVE_AGENT_WORKSPACE", os.getcwd())
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import portfolio_reporter as pr  # noqa: E402
pr.WORKSPACE_STATE = os.path.join(os.getcwd(), "state")
_ap = guard.account_halt_path("capital__a3")
os.makedirs(os.path.dirname(_ap), exist_ok=True)
_paused = {"ts": "2026-12-23T10:00:00", "reason": "用戶按了停止", "source": "web"}
with open(_ap, "w") as f:
    json.dump(_paused, f)
_before = pr._account_halt("capital__a3", True)
os.environ["BLAVE_ACCOUNT"] = "capital__a3"
try:
    rec._park_unexplained("m" * 300, "TMF", "capital", "capital:TMF@5")
finally:
    del os.environ["BLAVE_ACCOUNT"]
_after, _whole_off = pr._account_halt("capital__a3", True), not os.path.exists(guard.HALT_PATH)
with open(_ap) as f:
    _rows = json.load(f)["unexplained"]
os.remove(_ap)
with open(guard.HALT_PATH, "w") as f:
    json.dump({**_paused, "unexplained": _rows}, f)
_whole = pr.halt_state(hb=1, last={})
os.remove(guard.HALT_PATH)
_u = _after.pop("unexplained", None)
check(_whole_off and "unexplained" not in _before and _after == _before and _u == _whole.get("unexplained")
      and [(u["park_id"], u["venue"], u["symbol"], len(u["reason"])) for u in _u or []] == [("capital:TMF@5", "capital", "TMF", 200)],
      f"an account paused by the user, then an order its account does not explain: the report says so on that account, the rest unchanged ({_u})")

# the same rewrite on one account's own pause (its HALT, not state/HALT)
from lib import accounts  # noqa: E402
_multi, accounts.multi_account = accounts.multi_account, lambda: True
os.environ["BLAVE_ACCOUNT"] = "capital__a3"
try:
    rec._park_unexplained("first", "TMF", "capital", "capital:TMF@6")
    rec._park_unexplained("second", "TXF", "capital", "capital:TXF@7")
    rec._halt("account changed", "", retrip=True, notify=False)
    _acct, _whole_off = pr._account_halt("capital__a3", True), not os.path.exists(guard.HALT_PATH)
    guard.clear_halt("test", account="capital__a3")
finally:
    del os.environ["BLAVE_ACCOUNT"]
    accounts.multi_account = _multi
check(_whole_off and _acct.get("reason") == "account changed" and "park_mismatch" not in _acct
      and [(u["park_id"], u["reason"], u.get("account")) for u in _acct.get("unexplained") or []] == [("capital:TMF@6", "first", "capital__a3"), ("capital:TXF@7", "second", "capital__a3")],
      f"one account's pause rewritten by its reconciler keeps both orders, in the report too ({_acct})")

# 11. whoever trips a HALT over one already on: what is still to be checked stays on it, what belonged to that press does not
#     (audit fix-028-mismatch-fields question 4)
import close_symbol  # noqa: E402
from lib import unconfirmed  # noqa: E402
_unknown = unconfirmed.OrderOutcomeUnknown("no answer", venue="okx", venue_symbol="BTC-USDT-SWAP")


def _raises(fn):
    try:
        fn()
    except PermissionError:
        pass


def _refused(*a, **k):
    raise PermissionError("locked")


_book, portfolio.book_late_fill = portfolio.book_late_fill, _refused
_share, close_symbol._book_share = close_symbol._book_share, _refused
_claim_book, rec._book_late_fill_or_halt = rec._book_late_fill_or_halt, _late_fill_or_halt
_mine = {"reason": "核對", "source": "reconciler", "ts": "2026-12-23T10:00:00+00:00", "closing": True, "close_id": "ca1", "already_halted": True, "told": True,
         "park_mismatch": {"park_id": "capital:TMF@8", "venue": "capital", "symbol": "TMF"}}
_note = {"park_id": "capital:TXF@9", "venue": "capital", "symbol": "TXF", "at": 5.0, "reason": "先前那筆"}
_at = datetime.fromisoformat(_mine["ts"]).timestamp()
for name, trip in (("a late fill the book refuses", lambda: _raises(lambda: rec._book_late_fill_or_halt("統一", "TXF", "president", "TXFL6", 1, "TXFL6@1"))),
                   ("booked or not is unknown", lambda: rec._halt_unknown_booked("TXF", "TXFL6", {"legs": [{"at": 1}]}, "president")),
                   ("park_or_halt", lambda: portfolio.park_or_halt("BTCUSDT", "okx", _unknown, -5.0, True)),
                   ("close_symbol", lambda: close_symbol._park_close(type("C", (), {"venue": "okx"}), "BTCUSDT", "long", 1.0, _unknown)),
                   ("the user's 暫停", lambda: guard.trip_halt("user request", "web"))):
    with open(guard.HALT_PATH, "w") as f:
        json.dump({**_mine, "unexplained": [_note]}, f)
    trip()
    info = guard.halt_info() or {}
    check(info.get("reason") not in (None, "核對") and "park_mismatch" not in info and not {"closing", "close_id", "already_halted", "told"} & set(info)
          and info.get("unexplained") == [{**_mine["park_mismatch"], "at": _at, "reason": "核對"}, _note],
          f"{name}: the pause is rewritten, both orders still to be checked stay on it with their own time and words ({info})")
    line = [json.loads(ln) for ln in open(guard.AUDIT_PATH, encoding="utf-8") if '"halt_tripped"' in ln][-1]
    check("unexplained" in line.get("fields", []), f"…and the audit line names it: lib/halt_release refuses by it ({line})")
rec._book_late_fill_or_halt, portfolio.book_late_fill, close_symbol._book_share = _claim_book, _book, _share
for name, old in (("junk", "{"), ("a list", "[]"), ("junk fields", json.dumps({"unexplained": "x", "park_mismatch": "y", "ts": 5})), ("a junk time", json.dumps({**_mine, "ts": "?"}))):
    with open(guard.HALT_PATH, "w") as f:
        f.write(old)
    guard.trip_halt("user request", "web")
    info = guard.halt_info() or {}
    check(info.get("reason") == "user request" and [u["at"] for u in info.get("unexplained", [])] == ([None] if name == "a junk time" else []),
          f"the old file is {name}: halted all the same ({info})")
with open(guard.HALT_PATH, "w") as f:
    json.dump({**_mine, "unexplained": [dict(_note, park_id=f"p{i}") for i in range(5)]}, f)
guard.trip_halt("x" * 10, "reconciler", unexplained=[_note])
check(guard.halt_info()["unexplained"] == [_note], "the caller's own list is kept as given")
guard.clear_halt("test")

# 12. lib/guard.annotate_halt: never creates a HALT, one entry per park id, newest five
check(guard.annotate_halt({"park_id": "x"}) is False and not os.path.exists(guard.HALT_PATH),
      "annotate_halt with no HALT on: False, no HALT created")
guard.trip_halt("用戶按了停止", "web")
guard.annotate_halt({"park_id": "same", "at": 1})
guard.annotate_halt({"park_id": "same", "at": 2})
dup = guard.halt_info().get("unexplained")
check(len(dup) == 1 and dup[0]["at"] == 2, f"annotate_halt: the same park id twice keeps one entry, the newer ({dup})")
guard.trip_halt("用戶按了停止", "web")
for i in range(7):
    guard.annotate_halt({"park_id": f"p{i % 6}", "at": i})
ids = [u["park_id"] for u in guard.halt_info().get("unexplained")]
check(ids == ["p2", "p3", "p4", "p5", "p0"] and guard.halt_info()["source"] == "web",
      f"annotate_halt: a park id again moves to the end, newest five kept, source untouched ({ids})")
guard.clear_halt("test")
print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
