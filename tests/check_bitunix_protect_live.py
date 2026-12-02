"""tests/live_bitunix_protect_verify.py's judgements and safety net — no network.

The script is the real-account acceptance run for Bitunix's position TP/SL (P1–P7); here only its
pure functions are fed every reply shape, so that nothing uncertain is ever printed as measured.

Run: cd blave-agent && .venv/bin/python tests/check_bitunix_protect_live.py
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


spec = importlib.util.spec_from_file_location("live_bp", os.path.join(ROOT, "tests", "live_bitunix_protect_verify.py"))
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
ROW0 = {"id": "1", "sl": "50", "tp": "70", "sl_qty": "0.0001", "tp_qty": "0.0001"}
check(live.unmoved([ROW0], [{**ROW0, "sl_qty": "0.0002"}]) is None and live.unmoved([ROW0], [dict(ROW0)]) is None,
      "P2 / P3: the same order at the same prices passes, whatever its listed quantity")
check(all(live.unmoved([ROW0], f) for f in ([], [{**ROW0, "id": "2"}], [{**ROW0, "sl": "49"}], [{**ROW0, "tp": None}],
                                            [ROW0, {**ROW0, "id": "2"}]))
      and live.unmoved([], [ROW0]).startswith("NOT MEASURED"),
      "P2 / P3: gone, another id, another price, a price cleared or a second one does not; nothing before is NOT MEASURED")
check(live.untouched(True, [], [ROW0], [ROW0]) is None
      and all(live.untouched(r, w, [ROW0], f) for r, w, f in ((False, [], [ROW0]), (True, [("POST", "x")], [ROW0]),
                                                           (True, [("CANCEL", "1")], [ROW0]), (True, [], []),
                                                           (True, [], [{**ROW0, "sl": "49"}]))),
      "P4b: passes only when the lib raised, sent nothing (no POST, no cancel) and the list stayed")
ISO = {"symbol": "BTCUSDT", "marginMode": "ISOLATION", "margin": "0.3"}
check(live.margin_counted({"margin": "0.3"}, [ISO], "BTCUSDT") is None
      and live.margin_counted({"margin": "0.1"}, [ISO], "BTCUSDT").startswith("account margin")
      and all(live.margin_counted(r, p, "BTCUSDT").startswith("NOT MEASURED") for r, p in (
          ({}, [ISO]), ({"margin": "0.3"}, []), ({"margin": "0.3"}, [{**ISO, "marginMode": "CROSS"}]),
          ({"margin": "0.3"}, [{**ISO, "margin": "0"}]))),
      "P1 isolated: the account margin must cover the isolated position's margin; nothing to compare is NOT MEASURED")
check(live.changed_in_place([ROW0], [{**ROW0, "sl": "49"}], "49") is None,
      "P4: same id, the new stop-loss, the take-profit kept")
check(all(live.changed_in_place([ROW0], f, "49") for f in ([{**ROW0, "sl": "49", "tp": None}], [{**ROW0, "sl": "49", "id": "2"}],
                                                          [ROW0], [], [{**ROW0, "sl": "49"}, ROW0])),
      "P4: the take-profit cleared, another id, the old stop-loss, none or two fails")
ROW = {"id": "1", "sl": "50", "tp": "70", "sl_qty": "0.0001", "tp_qty": "0.0001"}
OK_, NULL = {"http": 200, "body": {"code": 0, "data": {"orderId": "9"}}}, {"http": 200, "body": {"code": 0, "data": {"orderId": None}}}
check([live.reply_kind(r) for r in (OK_, NULL, {"http": 200, "body": {"code": 30001}}, {"error": "timed out"},
                                    {"http": 502, "body": {"code": 1}}, {"http": 200, "body": "x"}, None)]
      == ["OK, orderId given", "OK, orderId null", "REFUSED (code 30001)"] + ["NO ANSWER"] * 4,
      "P6: a timeout / 5xx / unreadable reply is NO ANSWER, never REFUSED")
REF, NOANS = {"http": 200, "body": {"code": 30001}}, {"error": "t"}
check([live.outcome(b_, f, r).split(" (")[0].split(":")[0] for b_, f, r in (
    ([ROW], [{**ROW, "sl": "51"}], NULL), ([ROW], [ROW], NULL), ([ROW], [{**ROW, "id": "2"}], OK_),
    ([ROW], [ROW, {**ROW, "id": "2"}], OK_), ([ROW], [ROW], REF), ([ROW], [ROW], NOANS), ([ROW], [], OK_),
    ([], [ROW], OK_), ([], [ROW], REF))]
    == ["IN PLACE", "UNCHANGED", "REPLACED", "BOTH KEPT", "REFUSED", "NO ANSWER", "GONE", "NOT MEASURED", "NOT MEASURED"],
    "P5 outcomes told apart; no first TP/SL standing → NOT MEASURED, never BOTH KEPT")
TWO, K = {**ROW, "sl_qty": "0.0002", "tp_qty": "0.0002"}, "OK, orderId null"
check([live.size_follow([ROW], f, h, k).split(":")[0].split(" |")[0] for f, h, k in (
    ([TWO], "0.0002", K), ([{**TWO, "id": "2"}], "0.0002", K), ([ROW], "0.0002", K), ([{**TWO, "tp_qty": "0.0001"}], "0.0002", K),
    ([], "0.0002", K), ([ROW, TWO], "0.0002", K), ([ROW], "0.0001", K), ([ROW], "0.0002", "REFUSED (code 1)"),
    ([TWO], "0.0002", "NO ANSWER"), ([TWO], "0.0002", "READ TIMEOUT"))]
    == ["FOLLOWED (same id)", "FOLLOWED (another id)", "STALE (same id)", "STALE (same id)"] + ["NOT MEASURED"] * 6,
    "P6 add / reduce: FOLLOWED / STALE only for a POST that was taken")
check([live.one_side([ROW], [f], "sl", "51", k).split(",")[0].split(":")[0] for f, k in (
    ({**ROW, "sl": "51", "tp": None}, K), ({**ROW, "sl": "51"}, K), ({**ROW, "sl": "51", "tp": "71"}, K), (ROW, K),
    (ROW, "REFUSED (code 1)"), ({**ROW, "sl": "51"}, "NO ANSWER"), ({**ROW, "sl": "52"}, K))]
    == ["tp CLEARED", "tp KEPT", "tp CHANGED to 71"] + ["NOT MEASURED"] * 4
    and live.one_side([{**ROW, "sl": "51"}], [{**ROW, "sl": "51"}], "sl", "51", K).startswith("NOT MEASURED"),
    "P6 one side sent: KEPT only when the sent price is there now and the POST was taken")
check([live.after_refusal(b_, f, k).split(";")[0].split(" (")[0].split(":")[0] for b_, f, k in (
    ([ROW], [ROW], "REFUSED (code 1)"), ([ROW], [ROW], K), ([ROW], [ROW], "NO ANSWER"), ([], [], "REFUSED (code 1)"))]
    == ["REFUSED", "TAKEN", "NOT MEASURED", "NOT MEASURED"], "P6 bad / wrong: UNTOUCHED only after a clear refusal")
check([live.after_timeout(b_, f, {"sl": "51", "tp": "71"}, k).split(",")[0].split(" after")[0].split(":")[0] for b_, f, k in (
    ([ROW], [{**ROW, "sl": "51", "tp": "71"}], "READ TIMEOUT"), ([ROW], [ROW], "READ TIMEOUT"), ([], [], "READ TIMEOUT"),
    ([ROW], [ROW], "REFUSED (code 1)"), ([ROW], [ROW], "NO ANSWER"), ([ROW], [], "READ TIMEOUT"))]
    == ["APPLIED", "NOT SEEN APPLIED", "NOT MEASURED", "NOT MEASURED", "NOT MEASURED", "CHANGED"],
    "P6 timeout: nothing standing, or not a read timeout → NOT MEASURED")
NEW = {**ROW, "sl": "51", "tp": "71"}
check([live.other_leg([ROW], sa, [ROW], la, {"sl": "51", "tp": "71"}, k).split(":")[0] for sa, la, k in (
    ([ROW], [NEW], K), ([NEW], [NEW], K), ([ROW], [ROW], K), ([ROW], [ROW], "REFUSED (code 1)"), ([ROW], [NEW], "NO ANSWER"))]
    == ["short UNTOUCHED", "short CHANGED", "NOT MEASURED", "NOT MEASURED", "NOT MEASURED"],
    "P6 other: says nothing about the short unless the long's POST landed")
H = lambda **r: {"code": 0, "data": {"orderList": [{"id": "9", **r}]}}
check([bool(live.history_fire(b_, "9")) for b_ in (
    H(triggerTime=1764570000000, status="TRIGGERED"), H(triggerTime=0, status="X"), H(status="X"), H(triggerTime=5, status="CANCELED"),
    {"code": 0, "data": {"orderList": [{"id": "8", "triggerTime": 5}]}}, {"code": 1}, None, {"code": 0, "data": {}})]
    == [True] + [False] * 7, "P7 history: only our own row with a trigger time, not cancelled")
HIT = {"status": "X", "triggerTime": "5"}
check([live.fire_evidence(n, lng, sl, tp, seen, h) for n, lng, sl, tp, seen, h in (
    ("sl", True, 99, 120, (99.5, 101), None), ("sl", True, 99, 120, (None, None), None), ("sl", True, 99, 120, (98.9, 101), None),
    ("sl", False, 101, 80, (99, 101.2), None), ("sl", True, 99, 99.5, (98, 100), HIT))]
    == [("?", False), ("?", False), ("stop-loss (mark seen past it; the history does not say)", False),
        ("stop-loss (mark seen past it; the history does not say)", False), ("?", False)]
    and live.fire_evidence("sl", True, 99, 120, (99.5, 101), HIT)[1] is True
    and live.fire_evidence("tp", True, 80, 101, (99.5, 100.5), HIT)[0].startswith("take-profit (history"),
    "P7 side: the history row names it, the mark past a price suggests it, anything else is ?")
check([live.fired_verdict(*x).split(" (")[0] for x in (
    ("a", 0.0001, 0.0002, 0, 0), ("a", 0.0001, 0.0002, "0.0001", 0), ("a", 0.0001, 0.0002, "0.0002", 0),
    ("b", 0.0002, 0.0001, 0, 0), ("b", 0.0002, 0.0001, 0, "0.0001"), ("b", 0.0002, 0.0001, "0.0001", 0))]
    == ["CLOSED THE POSITION OF THAT MOMENT", "CLOSED THE SIZE IT WAS PLACED FOR", "NOTHING CLOSED", "FLAT",
        "OPPOSITE OPENED 0.0001", "NOTHING CLOSED"], "P7: what is left says what the fire closed")
check(live.parse_only("") == set() and live.parse_only("p6, P7") == {"P6", "P7"}, "--only takes P6, P7 or both")
try:
    live.parse_only("P5")
    check(False, "--only refuses another step")
except SystemExit:
    check(True, "--only refuses another step")
src_live = open(os.path.join(ROOT, "tests", "live_bitunix_protect_verify.py"), encoding="utf-8").read()
check("base.make_guarded_send(" in src_live and "base.not_bare(" in src_live and "base.flatten(" in src_live
      and src_live.index("finally:") < src_live.index("base.flatten(")
      and "        flat()\n        cancel_rest()\n        flat()" in src_live and src_live.index('say("REMINDER"') < src_live.index('say("EXIT", status') and "--confirm" in src_live
      and "no running Blave machine" in src_live and "resize_protection" not in src_live,
      "live script: the base script's transport gate, bare check, flatten-cancel-flatten in finally; no re-size pass")

print(f"\n{'ALL OK' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
