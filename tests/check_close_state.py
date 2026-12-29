"""One failed close is told once, and "nothing of Blave's here" is told apart from "cannot tell" (lib/close_state).

① never_ordered: only when the order log, the book's baseline, parked, in-flight and sent-unbooked orders are all
   empty; each one alone, one that does not read, another account's rows, `self_ledger: false`
①b the report's `close_state` (runtime/portfolio_reporter) agrees on all of them, says "check" where the account's
   book_check.json names a symbol, or beside an empty book an order is still out or spot is held, and "blocked" only for a recent read the exchange refused
② manager/flatten.py on a venue whose positions do not read: exactly one row, the venue still left open; a book that
   holds something keeps the "no baseline" row
③ state() with a key the exchange refuses: blocked, not "nothing", while an old record that names no exchange may be
   this account's (two accounts, nobody can say whose; it is out of the book then)

The real lib and manager/flatten.py on the fake exchanges of tests/_flatten_world.py; no network.
Run: cd blave-agent && .venv/bin/python tests/check_close_state.py
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ENV, ROOT, errs, get, left, make, press, put, sent  # noqa: E402

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


def ask(ws, expr, account=None):
    r = subprocess.run([sys.executable, "-c", f"import json, lib.close_state as c\nprint(json.dumps({expr}))"], cwd=ws,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, **({"BLAVE_ACCOUNT": account} if account else {})},
                       capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


def fresh(modes=None, accounts=("binance",)):
    ws = make(list(accounts), modes=modes)
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    return ws


def text(ws, rel, s):
    os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
    with open(os.path.join(ws, rel), "w", encoding="utf-8") as f:
        f.write(s)


SEED = {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1}
ROW = {"size": 500.0, "qty": 5, "venue": "binance", "symbol": "BTCUSDT", "ts": "2026-11-01T00:00:00"}
LINE = json.dumps({"action": "BUY", "symbol": "BTCUSDT", "exchange": "binance"}) + "\n"

# ── ① ──
SEEN = []
ws = fresh()
check(ask(ws, "c.never_ordered()") is True, "① a machine that never sent an order", ask(ws, "c.never_ordered()"))
put(ws, "manager/ledger_seed.json", {**SEED, "symbols": {}})
text(ws, "manager/orders.jsonl", "\n")
check(ask(ws, "c.never_ordered()") is True, "① …an empty baseline and an empty log are still nothing")
put(ws, "state/book_check.json", {"beside": {}, "beside_at": 5, "rows": {}, "lines": []})
check(ask(ws, "c.never_ordered()") is True, "① …nor is a fill note with no symbol in it", ask(ws, "c.never_ordered()"))
SEEN.append((ws, "nothing sent", True))
for name, rel, body in (
        ("a line in the order log", "manager/orders.jsonl", LINE),
        ("an order log that does not parse", "manager/orders.jsonl", "{torn\n"),
        ("a row in the baseline", "manager/ledger_seed.json", json.dumps({**SEED, "symbols": {"binance|BTCUSDT": ROW}})),
        ("a symbol waiting for its baseline", "manager/ledger_seed.json", json.dumps({**SEED, "symbols": {}, "pending": {"BTCUSDT": 5}})),
        ("a baseline that does not parse", "manager/ledger_seed.json", "{torn"),
        ("a parked order", "state/order_unconfirmed.json", json.dumps({"p1": {"venue": "binance", "key": "BTCUSDT"}})),
        ("a parked file that does not parse", "state/order_unconfirmed.json", "{torn"),
        ("a fill the order log could not take", "state/book_check.json", json.dumps({"beside": None, "rows": {
            "BTCUSDT": {"own": 0, "left": 5, "px": 1.0, "at": 1, "found": 1}}, "lines": []})),
        ("a noted fill whose row is not whole", "state/book_check.json", json.dumps({"rows": {"BTCUSDT": {}}})),
        ("a fill note that does not parse", "state/book_check.json", "{torn"),
        ("a fill note that is not an object", "state/book_check.json", "[1]"),
        ("an order in flight", "state/execution/inflight/o1.json", json.dumps({"key": "BTCUSDT"})),
        ("a broker order sent and not booked", "state/capital_pending_sent.json", json.dumps({"r1": {}})),
        ("a 富邦 order sent and not booked", "state/fubon_pending_sent.json", json.dumps({"r1": {}})),
        # what the park file could not take waits beside it (lib/president_vault.park_side, unparked_files)
        *((f"a {who} order {what}", f"state/{who}_pending_sent.json{tail}", json.dumps({"TMF": {"venue": who, "legs": []}}))
          for who in ("president", "capital", "sinopac", "fubon")
          for what, tail in (("beside its park file", ".unsaved"), ("in a small file of its own", ".1766700000000000-77.unparked"))),
        *((f"{rel} holding {body}", f"state/{rel}", body) for rel in ("order_unconfirmed.json", "capital_pending_sent.json",
                                                                      "capital_pending_sent.json.unsaved") for body in ("[]", "null")),
        ("the whole-account mode", "manager/portfolio_config.json", json.dumps({"self_ledger": False}))):
    ws = fresh()
    text(ws, rel, body)
    got = ask(ws, "c.never_ordered()")
    check(got is False, f"① not nothing: {name}", got)
    SEEN.append((ws, name, name != "the whole-account mode"))
ws = SEVERAL = fresh(accounts=("binance", "binance__a2"))
text(ws, "manager/orders.jsonl", json.dumps({**json.loads(LINE), "account": "binance__a2"}) + "\n")
check(ask(ws, "c.never_ordered()", "binance") is True and ask(ws, "c.never_ordered()", "binance__a2") is False,
      "① another account's orders are not this one's",
      (ask(ws, "c.never_ordered()", "binance"), ask(ws, "c.never_ordered()", "binance__a2")))

# ── ①b the report's own copy (runtime/portfolio_reporter, no workspace import) answers the same on every one of them ──
HINT = ("import json, sys\nsys.path.insert(0, %r)\nimport portfolio_reporter as r\nr._accounts_platform = lambda: True\n"
        "print(json.dumps(r.close_state(r.venues(), json.loads(sys.argv[1]))))" % os.path.join(ROOT, "runtime"))


def hint(ws, own=True):
    r = subprocess.run([sys.executable, "-c", HINT, json.dumps(own)], cwd=ws, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws},
                       capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-900:]


NOTED = ("a fill the order log could not take", "a noted fill whose row is not whole")
for ws, name, own in SEEN:
    a, b = ask(ws, "c.never_ordered()"), hint(ws, own)
    check(b == ({"binance": "nothing"} if a is True else {"binance": "check"} if name in NOTED else {}),
          f"①b the report agrees: {name}", (a, b))
ws = SEVERAL
check(hint(ws) == {"binance": "nothing"}, "①b …and by account id with several", hint(ws))
REFUSED = "[order_reject:key_permission] the exchange takes no order from this account"
for name, msg, age, want in (("a refused key", REFUSED, 0, {"binance": "blocked"}),
                             ("a read too old to say", REFUSED, 3600, {}),
                             ("a timeout", "read timed out", 0, {}),
                             ("the tag further in is another sentence", "x " + REFUSED, 0, {})):
    ws = fresh()
    text(ws, "manager/orders.jsonl", LINE)
    put(ws, "manager/account.json", {"read_at": int(time.time()) - age, "venues": {"binance": {
        "ok": False, "error": {"stage": "get_equity", "type": "E", "msg": msg}}}})
    check(hint(ws) == want, f"①b the last read: {name}", hint(ws))
FILL = {"beside": None, "rows": {"BTCUSDT": {"own": 0, "left": 5, "px": 1.0, "at": 1, "found": 1}}, "lines": []}
for name, note, refused, want in (("a noted fill, a key that reads", FILL, False, {"binance": "check"}),
                                  ("a noted fill goes before a refused key", FILL, True, {"binance": "check"}),
                                  ("a note with no symbol left in it", {**FILL, "rows": {}}, False, {}),
                                  ("…and a refused key", {**FILL, "rows": {}}, True, {"binance": "blocked"})):
    ws = fresh()
    text(ws, "manager/orders.jsonl", LINE)
    put(ws, "state/book_check.json", note)
    if refused:
        put(ws, "manager/account.json", {"read_at": int(time.time()), "venues": {"binance": {
            "ok": False, "error": {"stage": "get_equity", "type": "E", "msg": REFUSED}}}})
    check(hint(ws) == want, f"①b {name}: {want}", hint(ws))
for name, log, refused, want in (("a refused key and a log line that does not read", LINE + "{torn\n", True, {"binance": "check"}),
                                 ("…a line that is no row", LINE + "5\n", True, {"binance": "check"}),
                                 ("…a key that reads", LINE + "{torn\n", False, {})):
    ws = fresh()
    text(ws, "manager/orders.jsonl", log)
    if refused:
        put(ws, "manager/account.json", {"read_at": int(time.time()), "venues": {"binance": {
            "ok": False, "error": {"stage": "get_equity", "type": "E", "msg": REFUSED}}}})
    check(hint(ws) == want, f"①b {name}: {want}", hint(ws))
put(ws, "state/book_check.json", FILL)
check(hint(ws, False) == {}, "①b …and nothing at all on a machine that closes the whole account", hint(ws, False))
ws = fresh(accounts=("binance", "binance__a2"))
text(ws, "manager/orders.jsonl", LINE + json.dumps({**json.loads(LINE), "account": "binance__a2"}) + "\n")
put(ws, "state/accounts/binance__a2/book_check.json", FILL)
check(hint(ws) == {"binance__a2": "check"}, "①b a fill noted for an added account is that account's only", hint(ws))

# an order still out beside a book that reads empty
OUT = {"a parked order": ("state/order_unconfirmed.json", {"p1": {"venue": "binance", "key": "BTCUSDT"}}),
       "an order in flight": ("state/execution/inflight/BTCUSDT.json", {"key": "BTCUSDT"}),
       "its own broker's order, sent and not booked": ("state/capital_pending_sent.json", {"r1": {}})}
HELD = {"BTCUSDT": {"size": 500.0, "side": "long"}}


def with_order_out(rel, doc, ledger, refused=False, who="binance", own=True):
    ws = fresh(accounts=(who,))
    text(ws, "manager/orders.jsonl", LINE)
    put(ws, "manager/last_reconcile.json", {"ts": "2026-12-24T00:00:00", "orders": [], "ledger": ledger})
    put(ws, rel, doc)
    if refused:
        put(ws, "manager/account.json", {"read_at": int(time.time()), "venues": {who: {
            "ok": False, "error": {"stage": "get_equity", "type": "E", "msg": REFUSED}}}})
    return hint(ws, own)


for name, (rel, doc) in OUT.items():
    who = "capital" if "broker" in name else "binance"
    got = with_order_out(rel, doc, {}, who=who)
    check(got == {who: "check"}, f"①b an empty book and {name}: check", got)
    got = with_order_out(rel, doc, {"BTCUSDT": {"size": 0}}, who=who)
    check(got == {who: "check"}, f"①b …a row of size 0 is no position: {name}", got)
    got = with_order_out(rel, doc, HELD, who=who)
    check(got == {}, f"①b a book with a position and {name}: the box as before", got)
for who in ("president", "capital", "sinopac", "fubon"):
    main = f"state/{who}_pending_sent.json"
    for what, tail in (("beside its park file", ".unsaved"), ("in a small file of its own", ".1766700000000000-77.unparked")):
        got = with_order_out(main + tail, {"TMF": {"venue": who, "legs": []}}, {}, who=who), \
            with_order_out(main + tail, {"TMF": {"venue": who, "legs": []}}, HELD, who=who)
        check(got == ({who: "check"}, {}), f"①b a {who} order {what}: check over an empty book", got)
    check(with_order_out(main + ".unsaved", {}, {}, who=who) == {}, f"①b …a side file of {who}'s with nothing in it")
got = with_order_out("state/capital_pending_sent.json.1-2.unparked", {"key": "TMF"}, {}, who="president")
check(got == {}, "①b …another broker's is not this account's", got)
for name in ("a parked order", "an order in flight"):
    got = with_order_out(*OUT[name], {}, refused=True), with_order_out(*OUT[name], HELD, refused=True)
    check(got == ({"binance": "check"}, {"binance": "blocked"}), f"①b a refused key and {name}: check only over an empty book", got)
got = with_order_out(*OUT["its own broker's order, sent and not booked"], {})
check(got == {}, "①b another broker's order is not this account's", got)
for rel in ("state/order_unconfirmed.json", "state/binance_pending_sent.json"):
    got = with_order_out(rel, {}, {})
    check(got == {}, f"①b {rel} with nothing in it", got)
ws = fresh(accounts=("binance", "binance__a2"))
text(ws, "manager/orders.jsonl", LINE + json.dumps({**json.loads(LINE), "account": "binance__a2"}) + "\n")
put(ws, "manager/last_reconcile.json", {"orders": [], "ledger": {}})
put(ws, "manager/accounts/binance__a2/last_reconcile.json", {"orders": [], "ledger": {}})
put(ws, "state/accounts/binance__a2/order_unconfirmed.json", OUT["a parked order"][1])
check(hint(ws) == {"binance__a2": "check"}, "①b an added account's parked order is that account's only", hint(ws))

for body in ("{torn", "[]", "null"):
    ws = fresh()
    text(ws, "manager/orders.jsonl", LINE)
    text(ws, "state/order_unconfirmed.json", body)
    put(ws, "manager/last_reconcile.json", {"orders": [], "ledger": {}})
    got = [hint(ws)]
    put(ws, "manager/last_reconcile.json", {"orders": [], "ledger": HELD})
    got.append(hint(ws))
    check(got == [{"binance": "check"}, {}], f"①b a parked file that does not read ({body}): check only over an empty book", got)
    for who in ("capital", "president", "sinopac", "fubon"):
        ws = fresh(accounts=(who,))
        text(ws, "manager/orders.jsonl", LINE)
        text(ws, f"state/{who}_pending_sent.json", body)
        got = []
        for ledger in ({}, HELD):
            put(ws, "manager/last_reconcile.json", {"orders": [], "ledger": ledger})
            got.append(hint(ws))
        check(got == [{who: "check"}, {}], f"①b …the broker's own file, {who} ({body}): the same", got)

# spot of the bot's own: the page counts no spot row, the close sells it
SPOT = {"ETHUSDT@spot": {"size": 300.0, "qty": 0.1, "side": "long"}}
for name, ledger, own, refused, want in (
        ("only spot", SPOT, True, False, {"binance": "check"}),
        ("only spot, a refused key", SPOT, True, True, {"binance": "check"}),
        ("only spot, on a machine that closes the whole account", SPOT, False, False, {}),
        ("spot beside a position: the box as before", {**SPOT, **HELD}, True, False, {}),
        ("a spot row of size 0", {"ETHUSDT@spot": {"size": 0}}, True, False, {})):
    got = with_order_out("state/order_unconfirmed.json", {}, ledger, refused=refused, own=own)
    check(got == want, f"①b {name}: {want}", got)

# ── ② ──
ARGS = ("--venues", "binance", "--request-id", "r1")
ws = fresh(modes={"binance": {"mode": "unread"}})
press(ws, *ARGS)
lf = get(ws, "state/last_flatten.json", {})
check(len(errs(ws)) == 1 and "snapshot unreadable" in errs(ws)[0]["error"],
      "② positions that do not read, nothing ever ordered: one row, with the reason", errs(ws))
check(lf.get("ok") is False and [(u["venue"], u["key"]) for u in lf.get("unclosed", [])] == [("binance", "*")],
      "② …and the venue is still left open: the unbind waiting on it is held", lf)
ws = fresh(modes={"binance": {"mode": "unread"}})
text(ws, "manager/orders.jsonl", LINE)
p = press(ws, *ARGS)
said = [r["error"] for r in errs(ws)]
check(len(said) == 2 and sum("no ledger baseline yet" in s for s in said) == 1,
      "② a machine that did send an order keeps the baseline row beside it", said or p.out[-900:])
ws = fresh()
press(ws, "--venues", "okx", "--request-id", "r1")
check([r["exchange"] for r in errs(ws)] == ["okx"] and "not read here" in errs(ws)[0]["error"],
      "② a venue nobody read, with no reason on record, still says so", errs(ws))
check(left(ws, "binance") == 5 and sent(ws, "binance") == 0, "② nothing was sent")

# ── ③ ──
def refused_with(doc_row, accounts=("binance", "okx")):
    ws = make(list(accounts), patch=[("lib/account_binance.py", 'return {"total": 1000.0}', f"raise RuntimeError({REFUSED!r})")])
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    text(ws, "manager/orders.jsonl", json.dumps({"ts": "2026-10-01T00:00:00", "action": "BUY", "symbol": "BTCUSDT", "exchange": "binance"}) + "\n")
    put(ws, "manager/ledger_seed.json", {**SEED, "symbols": doc_row})
    return ask(ws, "c.state('binance', {})", account="binance" if len(accounts) > 1 else None)


UNNAMED = {"ETHUSDT": {**ROW, "symbol": "ETHUSDT", "venue": None}}
got = [refused_with({}), refused_with(UNNAMED), refused_with(UNNAMED, ("binance",)), refused_with({"binance|BTCUSDT": ROW})]
check(got == ["nothing", "blocked", "blocked", "blocked"],
      "③ a refused key: nothing here, a record nobody can place, the same with one account, a position in the book", got)

# the page's hint for the same records: check, so that it asks the machine instead of taking an empty book for no positions
# a refused key over an empty book: nothing to close, unless an order sent waits beside its broker's park file
def refused_beside(name=None, body="{}"):
    ws = make(["binance"], patch=[("lib/account_binance.py", 'return {"total": 1000.0}', f"raise RuntimeError({REFUSED!r})")])
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, "manager/ledger_seed.json", {**SEED, "symbols": {"binance|BTCUSDT": {**ROW, "size": 0, "qty": 0}}})
    if name:
        text(ws, f"state/{name}", body)
    return ask(ws, "c.state('binance', {})")


PARKED = json.dumps({"TMF": {"venue": "capital", "legs": [{"at": 5}]}})
got = [refused_beside(), refused_beside("capital_pending_sent.json.unsaved", PARKED),
       refused_beside("capital_pending_sent.json.1766700000000000-77.unparked", PARKED), refused_beside("capital_pending_sent.json", "[]")]
check(got == ["nothing", "blocked", "blocked", "blocked"], "③ …an order beside its broker's park file: may hold, not nothing", got)
# a side file left with only the mark of a row that is gone: the close reads it as no order, the report still asks (docstring of _broker_parked)
ws = fresh()
text(ws, "state/capital_pending_sent.json.unsaved", json.dumps({"TMF": {"settled": 5}}))
got = (ask(ws, "c.never_ordered()"), hint(ws))
check(got == (True, {}), "①b a side file holding only a settled mark: the report does not say nothing", got)


def hint_refused(accounts, seed=None, log=LINE):
    ws = fresh(accounts=accounts)
    text(ws, "manager/orders.jsonl", log)
    if seed:
        put(ws, "manager/ledger_seed.json", {**SEED, **seed})
    put(ws, "manager/account.json", {"read_at": int(time.time()), "venues": {"binance": {
        "ok": False, "error": {"stage": "get_equity", "type": "E", "msg": REFUSED}}}})
    return hint(ws).get("binance")


TWO, NO_NAME = ("binance", "okx"), LINE + json.dumps({"ts": "2026-12-01T00:00:00", "action": "BUY", "symbol": "ETHUSDT"}) + "\n"
for name, args, want in (
        ("a baseline row that names no exchange, two accounts", (TWO, {"symbols": UNNAMED}), "check"),
        ("a fill that names no exchange, two accounts", (TWO, {"symbols": {}}, NO_NAME), "check"),
        ("…one account: it is that account's", (("binance",), {"symbols": UNNAMED}, NO_NAME), "blocked"),
        ("…one account and one added to it: the same", (("binance", "binance__a2"), {"symbols": UNNAMED}, NO_NAME), "blocked"),
        ("…from before this account's own baseline", (TWO, {"symbols": UNNAMED, "account_seeded_at": {"binance": "2026-12-05T00:00:00"}}, NO_NAME), "blocked"),
        ("…back at zero: its fills may still be this account's", (TWO, {"symbols": {"ETHUSDT": {**UNNAMED["ETHUSDT"], "size": 0, "qty": 0}}}), "check"),
        ("every record names its exchange, two accounts", (TWO, {"symbols": {}}), "blocked")):
    got = hint_refused(*args)
    check(got == want, f"③ the hint, a refused key and {name}: {want}", got)

print("ALL PASS" if not fails else f"{fails} FAIL")
sys.exit(1 if fails else 0)
