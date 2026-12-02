"""Live Bitunix position TP/SL check — a REAL account, run by hand. Not part of tests/_run_all.py.

The acceptance run for lib/order_bitunix's TP/SL, which is never re-placed after a size change
(it closes the position of the moment it fires, P7). Re-run it — P7 first — after Bitunix changes
its TP/SL. It verifies the account's CURRENT position mode (P0 says which); switch the mode in the
Bitunix app and run it again for the other one. Read-only by default; the order steps need BOTH
--trade and --confirm <today, UTC>, refuse to start unless the account is bare (no position, open
order or TP/SL — exit 3), print the plan and wait for "y".

Margin mode is the pair's own setting in the account (P0 prints it; the script never changes it):
run once per position mode on a CROSS pair and once per mode on an ISOLATED pair. Bitunix refuses a
margin-mode change while the pair has a position or an order.

The key must be bound to no running Blave machine: that machine's reconciler would trade on the
same account while this runs.

SAFETY is tests/live_bitunix_verify.py's, imported from it: only fapi / openapi.bitunix.com are
reachable, a non-GET outside its ALLOWED_WRITES is refused, every order POST must carry a clientId
with its PREFIX and qty × mark ≤ MAX_ORDER_USDT (checked in the transport before sending); raw
position reads with no lib filter; between the legs and at the end every position on the account
is flash-closed by positionId and the raw list must read empty twice; this run's open orders and
every TP/SL on the symbol are cancelled. Any exception (a crash, Ctrl-C, SIGTERM / SIGHUP) is
written as CRASH, the cleanup and END still run. The gate is opened for this process only; it runs
in a scratch directory (guard's and the lib's state/ land there). Key values never reach the
console or the log.

    cd <a blave-agent checkout>
    ~/Desktop/blave/blave-agent/.venv/bin/python tests/live_bitunix_protect_verify.py --env ~/bitunix.env   (P0 only)
    ~/Desktop/blave/blave-agent/.venv/bin/python tests/live_bitunix_protect_verify.py --env ~/bitunix.env \
        --trade --confirm <today, UTC> [--symbol ETHUSDT] [--only P6,P7]

STEPS, for the long leg then the short leg (each the minimum size; the whole-run cost is fees and
slippage on ~40 minimum orders, more when P7 retries, P6 and P7 included):
  P1  open the minimum, place_protective_orders 20% away → one TP/SL at the prices sent
  P2  add the minimum, nothing re-placed → the same TP/SL, same id, same prices (its listed quantity
      stays at the placing size: display only — P7 measures what it closes)
  P3  close one minimum reduce-only → likewise
  P4  place_protective_orders with a new stop-loss only → the same id, the new stop-loss, the
      take-profit KEPT (the lib sends it along), nothing cancelled
  P4b the user's orders are never touched: (1) Blave's TP/SL changed raw at other prices (what the
      user does in the app; same id, measured P5), then place_protective_orders → refused, no POST, no
      cancel, the list unchanged; (2) a fresh leg with a TP/SL set raw (no record: the user's), then
      the same → likewise
  Any of these not as said is exit 4. On an ISOLATED pair P1 also reads the account row and the
  position: the account's margin must include the position's isolated margin (equity relies on it).
Then once, on a long:
  P5  a second position TP/SL on a position that already has Blave's — no cancel first, raw POST at
      other prices: REFUSED, IN PLACE (same id, new prices — measured 2026-12-01, one-way), REPLACED
      (another id), or BOTH KEPT? Recorded with the code and the raw TP/SL
      list; then one of them is cancelled twice (the second cancel's code: a cancelled TP/SL vs R9's
      never-existing one). Recorded only, not a pass / fail; the cleanup cancels every TP/SL there.
Then P6, for the long leg and the short leg (--only P6 runs nothing else). Every POST is raw, no
cancel before it; recorded only, each in the leg's P6 SUMMARY line:
  add     2 × the minimum, then the same prices again: does the quantity follow, is the id the same?
  reduce  one minimum closed, then the same prices again: likewise
  sl_only / tp_only   only one price sent: is the other one cleared?
  timeout the answer not waited for (other prices): was it applied, and is there still one TP/SL?
  bad     a malformed price: refused, and is the old one untouched?
  wrong   the stop on the wrong side of the mark: refused, and is the old one untouched? If Bitunix
          takes it and it fires, the minimum position closes — last in the leg for that reason
  other   (hedge accounts) both legs open: a POST on the long leaves the short's TP/SL alone
Then P7, the trigger itself, long and short, each the two cases — the TP/SL is left as it was placed
(no re-POST), the stop-loss --gap % from the mark and the take-profit 20 % away (--near tp swaps them):
  a  placed on the minimum, the position then grown to 2 ×
  b  placed on 2 × the minimum, half of it then closed
What is left after the fire is the answer: did it close the position of that moment, or the size it
was placed for (case a), and does an oversized one open the other side or close nothing (case b)?
Judged only when the TP/SL reads gone before and after the legs settled AND something says it fired:
its own history row (id, triggerTime, not cancelled) — the only thing that names the side for certain,
the other price being 20 % away — or the mark seen past the near price. Neither → NOT MEASURED; the
side reads `?` unless the mark or the history says it. Waits --wait minutes, --tries times a case
(re-centred each time); --cells long-a,short-b runs only those.
A step whose setup cannot be confirmed is NOT MEASURED; it is never guessed.
A TP/SL that did not follow is exit 4 (after the cleanup); END not flat is exit 5; CRASH exit 6.
EXIT 0 does not mean measured: the RESULT line lists every NOT MEASURED. This process does the
cleanup: asleep, offline or killed with -9 it leaves the position and the stops — check the app.
Every path out, the read-only one and the refusals included, ends with an EXIT line. Once the
cleanup starts, Ctrl-C / SIGTERM / SIGHUP are ignored until END.

Exit: 0 all followed, 3 not started, 4 a TP/SL did not follow, 5 not flat at the end, 6 crash.
"""
import argparse
import json
import os
import signal
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import live_bitunix_verify as base  # noqa: E402  the safety net: transport gate, raw reads, flatten

TPSL_LIST = "/api/v1/futures/tpsl/get_pending_orders"
FOLLOW_FAILED = 4


def unmoved(before, after):
    """P2 / P3: None when the one TP/SL is still the same order at the same prices; else what changed."""
    if len(before) != 1:
        return f"NOT MEASURED: {len(before)} TP/SL before"
    if len(after) != 1:
        return f"{len(after)} TP/SL now {after}, was {before}"
    b, f = before[0], after[0]
    changed = [k for k in ("id", "sl", "tp") if not same_num(b[k], f[k]) and b[k] != f[k]]
    return f"changed {changed}: {after}, was {before}" if changed else None


def changed_in_place(before, after, sl_sent):
    """P4: None when the same order now has the new stop-loss and the take-profit it had; else what not."""
    if len(before) != 1 or len(after) != 1:
        return f"{len(before)} TP/SL before, {len(after)} after: {after}"
    b, f = before[0], after[0]
    wrong = ([] if f["id"] == b["id"] else ["another id"]) + ([] if same_num(f["sl"], sl_sent) else [f"sl {f['sl']}"]) \
        + ([] if same_num(f["tp"], b["tp"]) and b["tp"] not in (None, "") else [f"tp {f['tp']} (was {b['tp']})"])
    return f"{', '.join(wrong)}" if wrong else None


def untouched(raised, writes, before, after):
    """P4b: None when place_protective_orders raised, sent nothing and the list did not move."""
    wrong = ([] if raised else ["it did not raise"]) + ([f"it sent {writes}"] if writes else []) \
        + ([] if after == before else [f"the list moved: {before} → {after}"])
    return "; ".join(wrong) or None


def margin_counted(account_row, position_rows, sym):
    """P1 on an isolated pair: does the account row's margin include the open position's isolated margin
    (equity = available + frozen + margin + uPnL relies on it)? None = it does; else what not."""
    try:
        acct_margin = Decimal(str(account_row.get("margin")))
    except Exception:
        return f"NOT MEASURED: the account row has no margin ({account_row})"
    iso = [p for p in position_rows if str(p.get("symbol")) == sym and str(p.get("marginMode")).upper() == "ISOLATION"]
    if not iso:
        return f"NOT MEASURED: no isolated position on {sym} ({[p.get('marginMode') for p in position_rows]})"
    held = sum(Decimal(str(p.get("margin") or 0)) for p in iso)
    if held <= 0:
        return f"NOT MEASURED: the isolated position shows no margin ({iso})"
    return None if acct_margin >= held else f"account margin {acct_margin} < the isolated positions' margin {held}"


def describe(rows, pid):
    """This position's rows of the raw TP/SL list, the fields P5 / P6 compare."""
    return [{"id": str(r.get("id")), "sl": r.get("slPrice"), "tp": r.get("tpPrice"),
             "sl_qty": r.get("slQty"), "tp_qty": r.get("tpQty")}
            for r in rows if str(r.get("positionId")) == str(pid)]


def reply_kind(reply):
    """What a raw POST answered: OK (with or without an orderId), REFUSED (code), or NO ANSWER —
    a timeout, a 5xx or a reply without a code refused nothing."""
    body = (reply or {}).get("body")
    if not isinstance(body, dict) or body.get("code") is None or int(reply.get("http") or 0) >= 500:
        return "NO ANSWER"
    if str(body["code"]) != "0":
        return f"REFUSED (code {body['code']})"
    return "OK, orderId " + ("null" if not (body.get("data") or {}).get("orderId") else "given")


def same_num(a, b):
    if a == b:
        return True
    if a in (None, "") or b in (None, ""):
        return a in (None, "") and b in (None, "")
    return Decimal(str(a)) == Decimal(str(b))


def outcome(before, after, reply):
    """P5: what a second POST did to the position's TP/SL (describe rows)."""
    kind = reply_kind(reply)
    if len(before) != 1:
        return f"NOT MEASURED: {len(before)} TP/SL before the second POST ({kind})"
    if not kind.startswith("OK"):
        return kind + ("" if after == before else f" — but the list changed: {after}")
    if len(after) > 1:
        return "BOTH KEPT" if before[0]["id"] in [r["id"] for r in after] else f"OTHER {after}"
    if not after:
        return "GONE: no TP/SL after it"
    if after[0]["id"] != before[0]["id"]:
        return "REPLACED (another id)"
    return "UNCHANGED" if after == before else "IN PLACE (same id)"


def same_id(before, after):
    return "same id" if [r["id"] for r in before] == [r["id"] for r in after] else "another id"


def size_follow(before, after, held, kind):
    """P6 add / reduce: did the one TP/SL's quantity become the position's after the re-POST?"""
    if not kind.startswith("OK"):
        return f"NOT MEASURED: the POST was not taken ({kind})"
    if len(before) != 1 or len(after) != 1:
        return f"NOT MEASURED: {len(before)} TP/SL before, {len(after)} after ({kind})"
    if all(same_num(before[0][k], held) for k in ("sl_qty", "tp_qty")):
        return "NOT MEASURED: it was at the position's size before the re-POST"
    if all(same_num(after[0][k], held) for k in ("sl_qty", "tp_qty")):
        return f"FOLLOWED ({same_id(before, after)}) | {kind}"
    return f"STALE ({same_id(before, after)}): {after[0]['sl_qty']} / {after[0]['tp_qty']} vs {held} | {kind}"


def one_side(before, after, sent, price, kind):
    """P6 sl_only / tp_only: what became of the price that was not sent — judged only when the one
    that was sent is there now."""
    other = "tp" if sent == "sl" else "sl"
    if not kind.startswith("OK"):
        return f"NOT MEASURED: the POST was not taken ({kind})"
    if len(before) != 1 or len(after) != 1 or before[0][other] in (None, ""):
        return f"NOT MEASURED: {before} → {after}"
    if not same_num(after[0][sent], price) or same_num(before[0][sent], price):
        return f"NOT MEASURED: {sent} is {after[0][sent]}, sent {price}, was {before[0][sent]} ({kind})"
    word = ("CLEARED" if after[0][other] in (None, "") else
            "KEPT" if same_num(after[0][other], before[0][other]) else f"CHANGED to {after[0][other]}")
    return f"{other} {word}, {same_id(before, after)} | {kind}"


def after_refusal(before, after, kind):
    """P6 bad / wrong: a POST meant to be refused."""
    if len(before) != 1:
        return f"NOT MEASURED: {len(before)} TP/SL standing before"
    if kind.startswith("OK"):
        return f"TAKEN ({kind}): now {after}"
    if not kind.startswith("REFUSED"):
        return f"NOT MEASURED: no clear refusal ({kind}), list now {after}"
    return f"{kind}; old one {'UNTOUCHED' if after == before else f'NOT the same: {after}'}"


def after_timeout(before, after, sent, kind):
    """P6 timeout: an answer not waited for."""
    if kind != "READ TIMEOUT":
        return f"NOT MEASURED: answered in time or never sent ({kind})"
    if len(before) != 1:
        return f"NOT MEASURED: {len(before)} TP/SL standing before"
    if len(after) == 1 and all(same_num(after[0][k], v) for k, v in sent.items()):
        return f"APPLIED, {same_id(before, after)}"
    return "NOT SEEN APPLIED after ~5 s, the old one still listed" if after == before else f"CHANGED: {after}"


def other_leg(short_before, short_after, long_before, long_after, sent, kind):
    """P6 other: the long's POST must have landed before the short's TP/SL says anything."""
    if not kind.startswith("OK"):
        return f"NOT MEASURED: the long's POST was not taken ({kind})"
    if len(short_before) != 1 or len(long_before) != 1 or len(long_after) != 1 or not all(
            same_num(long_after[0][k], v) and not same_num(long_before[0][k], v) for k, v in sent.items()):
        return f"NOT MEASURED: the long's TP/SL did not take the new prices ({long_before} → {long_after})"
    return "short UNTOUCHED" if short_after == short_before else f"short CHANGED: {short_after}"


def history_fire(body, oid):
    """The TP/SL history row saying `oid` fired: {'status', 'triggerTime'}, else None — no row, no
    trigger time, or a cancelled one."""
    try:
        rows = base.raw_list(body, "orderList")
    except RuntimeError:
        return None
    for r in rows:
        if not isinstance(r, dict) or str(r.get("id") or r.get("orderId")) != str(oid):
            continue
        t, status_ = str(r.get("triggerTime") or "").strip(), str(r.get("status") or "").upper()
        if t in ("", "0", "None", "null") or "CANCEL" in status_ or "EXPIRE" in status_:
            return None
        return {"status": r.get("status"), "triggerTime": t}
    return None


def fire_evidence(near, side_long, sl, tp, seen, hist):
    """(text, certain): which price fired. hist = history_fire, which with the far price never
    reached names the near one for certain; seen = the (lowest, highest) mark polled while waiting."""
    lo, hi = seen
    hit = {"sl": lo is not None and (lo <= sl if side_long else hi >= sl),
           "tp": lo is not None and (hi >= tp if side_long else lo <= tp)}
    names = {"sl": "stop-loss", "tp": "take-profit"}
    far = "tp" if near == "sl" else "sl"
    if hist and not hit[far]:
        return f"{names[near]} (history: {hist})", True
    if hit["sl"] != hit["tp"]:
        return f"{names['sl' if hit['sl'] else 'tp']} (mark seen past it; the history does not say)", False
    return "?", False


def fired_verdict(case, placed, held, left, opposite):
    """P7: what the fired TP/SL closed. placed = its size when placed, held = the position when it
    fired, left = the same leg afterwards, opposite = the other side's size afterwards (one-way: a
    flip; hedge: there was none)."""
    placed, held, left, opposite = (Decimal(str(x)) for x in (placed, held, left, opposite))
    if opposite:
        return f"OPPOSITE OPENED {opposite} (left {left})"
    if left == held:
        return f"NOTHING CLOSED (left {left} of {held})"
    if left == 0:
        return (f"CLOSED THE POSITION OF THAT MOMENT ({held}, placed for {placed})" if case == "a"
                else f"FLAT ({held} closed, placed for {placed}, no other side opened)")
    if case == "a" and held - left == placed:
        return f"CLOSED THE SIZE IT WAS PLACED FOR ({placed} of {held}, left {left})"
    return f"OTHER: left {left} of {held}, placed for {placed}"


def parse_only(text):
    got = {x.strip().upper() for x in text.split(",") if x.strip()}
    if got - {"P6", "P7"}:
        raise SystemExit("--only takes P6, P7 or P6,P7")
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--trade", action="store_true")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--log", default="")
    ap.add_argument("--only", default="", help="P6, P7 or P6,P7: skip the rest")
    ap.add_argument("--gap", type=float, default=0.05, help="P7: trigger distance from the mark, percent (0.03-0.5)")
    ap.add_argument("--wait", type=float, default=10, help="P7: minutes to wait a try (1-30)")
    ap.add_argument("--tries", type=int, default=2, help="P7: tries a case (1-4)")
    ap.add_argument("--near", default="sl", choices=("sl", "tp"), help="P7: the price put near the mark")
    ap.add_argument("--cells", default="long-a,long-b,short-a,short-b", help="P7: the cases to run")
    ap.add_argument("--symbol", default="", help="one of " + ", ".join(base.CANDIDATES))
    a = ap.parse_args()
    a.only = parse_only(a.only)
    a.cells = [x.strip() for x in a.cells.split(",") if x.strip()]
    if not (0.03 <= a.gap <= 0.5 and 1 <= a.wait <= 30 and 1 <= a.tries <= 4) or not a.cells or set(a.cells) - {
            "long-a", "long-b", "short-a", "short-b"}:
        sys.exit("--gap 0.03-0.5, --wait 1-30, --tries 1-4, --cells of long-a,long-b,short-a,short-b")
    env = base.load_env(os.path.abspath(a.env))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if a.trade and a.confirm != today:
        sys.exit(f"--trade needs --confirm {today} (today, UTC) — and Wei's go-ahead")
    secrets = (env["BITUNIX_API_KEY"], env["BITUNIX_SECRET_KEY"])
    log_path = os.path.abspath(a.log or os.path.expanduser(
        f"~/bitunix-protect-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"))
    log = open(log_path, "a", encoding="utf-8")
    print(f"log: {log_path}", flush=True)

    def say(tag, x):
        s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
        for v in secrets:
            s = s.replace(v, "***")
        line = f"[{tag}] {s}"
        try:
            log.write(line + "\n")
            log.flush()
        except (OSError, ValueError):
            pass  # a full disk must not stop the cleanup
        try:
            print(line, flush=True)
        except (BrokenPipeError, OSError):
            pass

    said = {"exit": False}
    try:
        code = _run(a, env, say, said)
    except BaseException as e:  # noqa: B036 — before any order: written down, EXIT still printed
        say("CRASH", {"error": f"{type(e).__name__}: {e}"})
        code = base.CRASH_CODE
    if not said["exit"]:
        say("EXIT", code)
    return code


def _run(a, env, say, said):
    os.chdir(tempfile.mkdtemp(prefix="bitunix-protect-live-"))
    import requests
    real_send = requests.adapters.HTTPAdapter.send
    requests.adapters.HTTPAdapter.send = base.make_guarded_send(real_send, lambda s: order.get_mark_price(env, s))
    from lib import account_bitunix as acct
    acct.VERIFIED_MODES = frozenset({acct.ONE_WAY, acct.HEDGE})  # this process only, until P0 reads the mode
    from lib import order_bitunix as order

    def raw(method, path, params=None, timeout=10):
        try:
            r = acct.send(env, method, path, params or {}, timeout=timeout)
            return {"http": r.status_code, "body": r.json()}
        except Exception as e:
            return {"error": str(e), "code": getattr(e, "code", None)}

    def attempt(tag, fn):
        try:
            out = fn()
            say(tag, out)
            return out
        except Exception as e:
            say(tag, {"error": str(e), "code": getattr(e, "code", None), "class": acct.classify(e)})
            return None

    mode = acct.position_mode(env)
    acct.VERIFIED_MODES = frozenset({mode})
    say("P0", {"mode": mode, "position_mode": raw("GET", "/api/v1/futures/account/position_mode")})
    try:
        busy = base.not_bare((raw("GET", base.POSITIONS, {"includeSubAccounts": False}) or {}).get("body"),
                             (raw("GET", "/api/v1/futures/trade/get_pending_orders", {"limit": 100}) or {}).get("body"),
                             (raw("GET", TPSL_LIST, {"limit": 100}) or {}).get("body"))
    except Exception as e:
        busy = {"unreadable": str(e)}
    if busy:
        say("STOP", {"account not bare (raw, every symbol)": busy})
        return 3
    sym = rules = None
    for s in base.pick_symbols(a.symbol):
        r = order.get_contract_rules(env, s)
        if r["min_qty"] * order.get_mark_price(env, s) * 3 <= base.MAX_ORDER_USDT:
            sym, rules = s, r
            break
    if not sym:
        say("STOP", f"no candidate's minimum fits {base.MAX_ORDER_USDT} USDT (×3) — {a.symbol or 'any'}")
        return 3
    qty = rules["min_qty"]
    mark = order.get_mark_price(env, sym)
    lev_reply = raw("GET", "/api/v1/futures/account/get_leverage_margin_mode", {"symbol": sym, "marginCoin": "USDT"})
    data = ((lev_reply.get("body") or {}).get("data") or {}) if isinstance(lev_reply, dict) else {}
    if isinstance(data, list):
        data = data[0] if data else {}
    leverage = base.plan_leverage(data)
    available = acct.account_row(env).get("available")
    margin_mode = str(data.get("marginMode") or "").upper() or "UNREAD"
    say("P0 margin mode", {"symbol": sym, "margin_mode": margin_mode, "raw": lev_reply})
    if margin_mode not in ("CROSS", "ISOLATION"):
        say("STOP", f"the margin mode of {sym} could not be read ({margin_mode}) — the worst case is unknown")
        return 3
    worst = (f"CROSS margin: a liquidation can take the whole futures wallet, ~{available} USDT"
             if margin_mode == "CROSS" else
             f"ISOLATED margin: a liquidation takes only that position's margin, ≤ ~{2 * qty * mark / float(leverage):.2f} "
             f"USDT at {leverage}× for 2 × the minimum")
    say("PLAN", {"mode": mode, "margin_mode": margin_mode, "symbol": sym, "qty": qty, "notional": qty * mark,
                 "leverage": leverage,
                 "available": available,
                 "bound": f"≤ {base.MAX_ORDER_USDT} USDT notional per order, at most 2 × the minimum held",
                 "steps": sorted(a.only) or "P1-P7", "P7": f"{a.near} {a.gap}% away, up to {a.wait} min × {a.tries} tries, {a.cells}",
                 "worst_case": worst,
                 "note": "the key must be bound to no running Blave machine"})
    why = base.margin_check(qty * mark, leverage, available, legs_at_once=2)
    if why:
        say("STOP", why)
        return 3
    if not a.trade:
        return 0
    if input("type y to place real orders: ").strip() != "y":
        return 0

    def cid():
        return base.PREFIX + uuid.uuid4().hex[:20]

    def capped(q):
        if q * order.get_mark_price(env, sym) > base.MAX_ORDER_USDT:
            raise RuntimeError(f"refused: {q} {sym} is over {base.MAX_ORDER_USDT} USDT")
        return q

    def legs():
        return base.raw_legs((raw("GET", base.POSITIONS, {"symbol": sym, "includeSubAccounts": False}) or {}).get("body"))

    def all_legs():
        return base.raw_legs((raw("GET", base.POSITIONS, {"includeSubAccounts": False}) or {}).get("body"))

    def tpsl_pairs():
        return base.tpsl_qty((raw("GET", TPSL_LIST, {"symbol": sym}) or {}).get("body"))

    def cancel_rest():
        for o in attempt("cancel own open orders", lambda: order.get_open_orders(env, sym)) or []:
            if str(o.get("client_order_id") or "").startswith(base.PREFIX):
                attempt("cancel", lambda o=o: order.cancel_order(env, sym, o["order_id"]))
        # raw: the lib refuses a TP/SL it no longer counts as Blave's (P5 / P6 rewrite them raw), and the
        # account was bare at the start, so every TP/SL on the symbol is this run's
        for o in attempt("TP/SL to cancel", lambda: order.get_open_algo_orders(env, sym)) or []:
            say("cancel TP/SL", raw("POST", "/api/v1/futures/tpsl/cancel_order", {"symbol": sym, "orderId": o["order_id"]}))

    def flash(label):
        return lambda pid: say(f"{label}: flash close", raw("POST", base.FLASH_CLOSE, {"positionId": pid}))

    status = {"code": 0}

    def check_step(tag, wrong, seen):
        say(tag, {"tpsl": seen, "legs": legs(), "ok": wrong is None})
        if wrong:
            say("NOT AS EXPECTED", f"{tag}: {wrong}")
            if "NOT MEASURED" not in wrong:
                status["code"] = FOLLOW_FAILED

    def guarded_call(fn):
        """(raised, the TP/SL POSTs and cancels the lib sent) of one lib call."""
        sent, real_post, real_cancel = [], order._post_tpsl, order._cancel_tpsl
        order._post_tpsl = lambda *a_, **k: (sent.append(("POST", a_[3] if len(a_) > 3 else k)), real_post(*a_, **k))[1]
        order._cancel_tpsl = lambda *a_, **k: (sent.append(("CANCEL", a_[2])), real_cancel(*a_, **k))[1]
        try:
            out = attempt("P4b call", fn)
        finally:
            order._post_tpsl, order._cancel_tpsl = real_post, real_cancel
        return out is None, sent

    def p4b(direction, pid):
        m, short_ = order.get_mark_price(env, sym), direction == "short"
        mine = stable(pid)
        theirs = {"sl": m * (1.15 if short_ else 0.85), "tp": m * (0.85 if short_ else 1.15)}
        post_tpsl(pid, theirs, direction)
        before = stable(pid)
        if len(mine) != 1 or len(before) != 1 or before[0]["id"] != mine[0]["id"] or before == mine:
            check_step(f"P4b {direction} changed in the app", f"NOT MEASURED: the raw change did not land in place "
                                                              f"({mine} → {before})", before)
        else:
            raised, writes = guarded_call(lambda: order.place_protective_orders(
                env, sym, direction, sl_price=m * (1.1 if short_ else 0.9)))
            after = stable(pid)
            check_step(f"P4b {direction} Blave's changed in the app: not touched", untouched(raised, writes, before, after), after)
        if not clean(f"before P4b {direction} (2)"):
            return
        entry(direction, f"P4b {direction} open")
        pid2, _ = leg_of(direction, qty)
        post_tpsl(pid2, theirs, direction)
        before = stable(pid2)
        if len(before) != 1:
            check_step(f"P4b {direction} the user's own", f"NOT MEASURED: the raw TP/SL is not there ({before})", before)
            return
        raised, writes = guarded_call(lambda: order.place_protective_orders(
            env, sym, direction, sl_price=m * (1.1 if short_ else 0.9), tp_price=m * (0.9 if short_ else 1.1)))
        after = stable(pid2)
        check_step(f"P4b {direction} the user's own: not touched", untouched(raised, writes, before, after), after)

    def _signal(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, _signal)
    two = float(Decimal(str(qty)) * 2)

    def tpsl_rows():
        return base.raw_list((raw("GET", TPSL_LIST, {"symbol": sym}) or {}).get("body"), "orderList")

    def p5():
        left = base.between_steps(all_legs, flash("before P5"), cancel_rest, lambda: time.sleep(2))
        if left:
            say("STOP", f"before P5: the account is not flat ({left})")
            status["code"] = 5
            return
        attempt("P5 open long", lambda: order.place_market_order(env, sym, "long", capped(qty), client_order_id=cid()))
        time.sleep(1)
        m = order.get_mark_price(env, sym)
        first = attempt("P5 Blave's TP/SL", lambda: order.place_protective_orders(env, sym, "long",
                                                                                 sl_price=m * 0.8, tp_price=m * 1.2))
        pid = order._leg(env, sym, "long")[0]
        before = stable(pid)
        second = post_tpsl(pid, {"sl": m * 0.85, "tp": m * 1.15}, "long")
        after = stable(pid)
        note("P5", outcome(before, after, second))
        say("P5 second TP/SL on the same position", {"outcome": outcome(before, after, second), "reply": second,
                                                     "first": first, "before": before, "after": after})
        if after:
            gone = after[-1]["id"]
            say("P5 cancel one", raw("POST", "/api/v1/futures/tpsl/cancel_order", {"symbol": sym, "orderId": gone}))
            time.sleep(1)
            say("P5 cancel the same again (code for a cancelled TP/SL)",
                raw("POST", "/api/v1/futures/tpsl/cancel_order", {"symbol": sym, "orderId": gone}))
            say("P5 TP/SL after", tpsl_rows())

    def post_tpsl(pid, prices, direction, timeout=10, settle=2):
        """Raw POST of a position TP/SL, no cancel first; a str price goes out as it is."""
        body = {"symbol": sym, "positionId": pid}
        for k, p in prices.items():
            body[f"{k}Price"] = p if isinstance(p, str) else order.format_price(env, sym, p, direction == "short")
            body[f"{k}StopType"] = "MARK_PRICE"
        reply = raw("POST", "/api/v1/futures/tpsl/position/place_order", body, timeout=timeout)
        time.sleep(settle)
        return reply

    unmeasured = []

    def note(tag, text):
        if "NOT MEASURED" in str(text):
            unmeasured.append(f"{tag}: {text}")
        return text

    def stable(pid):
        """This position's TP/SL rows once two reads in a row agree."""
        last = None
        for _ in range(6):
            now = describe(tpsl_rows(), pid)
            if now == last:
                return now
            last = now
            time.sleep(1)
        raise RuntimeError(f"NOT MEASURED: the TP/SL list never read the same twice ({last})")

    def leg_of(direction, want):
        """(positionId, qty) once the raw list shows this leg at `want` twice running; else NOT MEASURED."""
        hits = 0
        for _ in range(8):
            got = [(pid, q) for side, q, pid in legs() if base.norm_side(side) == direction.upper()]
            hits = hits + 1 if len(got) == 1 and same_num(got[0][1], want) else 0
            if hits == 2:
                return got[0]
            time.sleep(1)
        raise RuntimeError(f"NOT MEASURED: the {direction} leg never read {want} ({legs()})")

    def entry(direction, tag):
        attempt(tag, lambda: order.place_market_order(env, sym, direction, capped(qty), client_order_id=cid()))

    def clean(label):
        left = base.between_steps(all_legs, flash(label), cancel_rest, lambda: time.sleep(2))
        if left:
            say("STOP", f"{label}: the account is not flat ({left})")
            status["code"] = 5
        return not left

    def p6(direction):
        tag, out, step_stale = f"P6 {direction}", {}, [False]

        def step(name, fn):
            try:
                out[name] = fn()
            except Exception as e:
                out[name] = str(e) if "NOT MEASURED" in str(e) else f"NOT MEASURED: {type(e).__name__}: {e}"
            say(f"{tag} {name}", note(f"{tag} {name}", out[name]))

        def repost(name, pid, prices, **kw):
            before = stable(pid)
            reply = post_tpsl(pid, prices, direction, **kw)
            after = stable(pid)
            say(f"{tag} {name} (raw)", {"reply": reply, "before": before, "after": after})
            if "Read timed out" in str((reply or {}).get("error")):
                return before, after, "READ TIMEOUT"
            return before, after, reply_kind(reply)

        if not clean(f"before {tag}"):
            return
        long = direction == "long"
        m = order.get_mark_price(env, sym)
        near, far = {"sl": m * 0.8, "tp": m * 1.2}, {"sl": m * 0.78, "tp": m * 1.22}
        if not long:
            near, far = {"sl": m * 1.2, "tp": m * 0.8}, {"sl": m * 1.22, "tp": m * 0.78}
        try:
            entry(direction, f"{tag} open")
            pid, _ = leg_of(direction, qty)
            before, after, kind = repost("first", pid, near)  # an empty position: a fresh TP/SL
            out["first"] = f"{kind}, {len(after)} TP/SL"
            if before or len(after) != 1:
                raise RuntimeError(f"NOT MEASURED: no single TP/SL to start from ({before} → {after})")
        except Exception as e:
            out["first"] = note(f"{tag} (all)", f"NOT MEASURED: {e}")
            say(f"{tag} SUMMARY", out)
            return

        def repost_for(name, prices, held):
            b, f, kind = repost(name, pid, prices)
            return b, f, held, kind

        def sent(prices):
            return {k: order.format_price(env, sym, v, not long) for k, v in prices.items()}

        def add():
            entry(direction, f"{tag} add")
            held = leg_of(direction, two)[1]
            return size_follow(*repost_for("add", near, held))

        def reduce():
            start = describe(tpsl_rows(), pid)
            step_stale[0] = not (len(start) == 1 and same_num(start[0]["sl_qty"], two))
            if step_stale[0]:
                for r in start:
                    raw("POST", "/api/v1/futures/tpsl/cancel_order", {"symbol": sym, "orderId": r["id"]})
                time.sleep(1)
                repost("reduce setup", pid, near)
            attempt(f"{tag} reduce", lambda: order.close_position_partial(env, sym, direction, capped(qty),
                                                                          client_order_id=cid()))
            held = leg_of(direction, qty)[1]
            if step_stale[0]:
                out["reduce_note"] = "the add re-POST left it stale: cancelled and placed again at 2 × the minimum first"
            return size_follow(*repost_for("reduce", near, held))

        def setup(name):
            """Both `near` prices standing in one TP/SL, whatever the step before left."""
            f = repost(f"{name} setup", pid, near)[1]
            if len(f) != 1 or not all(same_num(f[0][k], v) for k, v in sent(near).items()):
                raise RuntimeError(f"NOT MEASURED: the prices to start from are not standing ({f})")

        def only(side):
            def run():
                setup(f"{side}_only")
                b, f, kind = repost(f"{side}_only", pid, {side: far[side]})
                return one_side(b, f, side, sent(far)[side], kind)
            return run

        def lost():
            setup("timeout")
            b, _f, kind = repost("timeout", pid, far, timeout=(10, 0.02))
            time.sleep(3)
            return after_timeout(b, stable(pid), sent(far), kind)

        def refused(name, prices):
            def run():
                setup(name)
                b, f, kind = repost(name, pid, prices)
                return f"{after_refusal(b, f, kind)}; legs {legs()}"
            return run

        for name, fn in (("add", add), ("reduce", reduce), ("sl_only", only("sl")), ("tp_only", only("tp")),
                         ("timeout", lost), ("bad", refused("bad", {"sl": "not-a-price", "tp": "not-a-price"})),
                         ("wrong", refused("wrong", {"sl": m * (1.2 if long else 0.8)}))):
            step(name, fn)
        say(f"{tag} SUMMARY", out)

    def p6_other():
        if not clean("before P6 other"):
            return
        m = order.get_mark_price(env, sym)
        try:
            for d in ("long", "short"):
                entry(d, f"P6 other open {d}")
            lpid, spid = leg_of("long", qty)[0], leg_of("short", qty)[0]
            far_ = {"sl": m * 0.78, "tp": m * 1.22}
            post_tpsl(lpid, {"sl": m * 0.8, "tp": m * 1.2}, "long")
            post_tpsl(spid, {"sl": m * 1.2, "tp": m * 0.8}, "short")
            sb, lb = stable(spid), stable(lpid)
            reply = post_tpsl(lpid, far_, "long")
            sa, la = stable(spid), stable(lpid)
            out = other_leg(sb, sa, lb, la, {k: order.format_price(env, sym, v, False) for k, v in far_.items()},
                            reply_kind(reply))
            say("P6 other SUMMARY", {"other": out, "short": [sb, sa], "long": [lb, la], "reply": reply})
        except Exception as e:
            out = f"NOT MEASURED: {e}"
            say("P6 other SUMMARY", {"other": out})
        note("P6 other", out)

    def p7(direction, case):
        tag = f"P7 {direction} {case}"
        for attempt_no in range(1, a.tries + 1):
            if not clean(f"before {tag}"):
                return
            try:
                out = p7_once(tag, direction, case)
            except Exception as e:
                out = f"NOT MEASURED: {type(e).__name__}: {e}"
            say(f"{tag} SUMMARY", {"try": attempt_no, "result": out})
            if not out.startswith("NOT MEASURED"):
                return
        note(tag, out)

    def p7_once(tag, direction, case):
        placed, held = (qty, two) if case == "a" else (two, qty)
        attempt(f"{tag} open", lambda: order.place_market_order(env, sym, direction, capped(placed),
                                                                client_order_id=cid()))
        pid, _ = leg_of(direction, placed)
        long, m = direction == "long", order.get_mark_price(env, sym)
        away = {a.near: a.gap / 100, ("tp" if a.near == "sl" else "sl"): 0.2}
        sl, tp = (float(order.format_price(env, sym, x, not long)) for x in (
            m * (1 - away["sl"] if long else 1 + away["sl"]), m * (1 + away["tp"] if long else 1 - away["tp"])))
        reply = post_tpsl(pid, {"sl": sl, "tp": tp}, direction, settle=0)
        if not reply_kind(reply).startswith("OK"):
            return f"NOT MEASURED: the TP/SL was not taken ({reply})"
        if case == "a":
            entry(direction, f"{tag} add")
        else:
            attempt(f"{tag} reduce", lambda: order.close_position_partial(env, sym, direction, capped(qty),
                                                                          client_order_id=cid()))
        try:
            leg_of(direction, held)
        except RuntimeError as e:
            return f"{e} — fired before the second order was confirmed, or that order failed"
        rows = describe(tpsl_rows(), pid)
        say(f"{tag} armed", {"mark": m, "sl": sl, "tp": tp, "placed": placed, "held": held, "listed": rows})
        if len(rows) != 1 or not all(same_num(rows[0][k], placed) for k in ("sl_qty", "tp_qty")):
            return f"NOT MEASURED: no single TP/SL still at {placed} once armed ({rows})"
        oid, lo, hi, gone, odd = rows[0]["id"], None, None, 0, 0
        deadline = time.time() + a.wait * 60
        while time.time() < deadline:
            time.sleep(3)
            try:
                mark_ = order.get_mark_price(env, sym)
                lo, hi = min(lo or mark_, mark_), max(hi or mark_, mark_)
                listed, now = describe(tpsl_rows(), pid), legs()
            except Exception as e:
                say(f"{tag} read failed (retried)", str(e))
                continue
            if listed:
                gone = 0
                whole = len(now) == 1 and same_num(now[0][1], held)
                odd = 0 if whole else odd + 1
                if odd >= 20:
                    return f"NOT MEASURED: the position changed while the TP/SL stayed listed ({now}, {listed})"
                continue
            gone += 1
            if gone < 2:
                continue  # the list must read empty twice
            out = p7_after(tag, direction, case, placed, held, pid, oid, sl, tp, (lo, hi))
            if out is not None:
                return out
            gone = 0  # listed again: it had not fired
        return f"NOT MEASURED: not fired in {a.wait} min (marks seen {lo}–{hi}, sl {sl}, tp {tp})"

    def p7_after(tag, direction, case, placed, held, pid, oid, sl, tp, seen):
        """The legs once they read the same (8 times when nothing closed, else 3), the TP/SL still
        gone after that, and what says it fired. None = it is listed again."""
        same, last, need = 0, None, 3
        for _ in range(20):
            now = legs()
            same, last = (same + 1 if now == last else 1), now
            whole = [q for side, q, _ in now if base.norm_side(side) == direction.upper() and same_num(q, held)]
            need = 8 if whole else 3  # "nothing closed" may only be a lagging position list
            if same >= need:
                break
            time.sleep(2)
        if stable(pid):
            return None
        if same < need or any(base.norm_side(side) is None for side, _, _ in last):
            return f"NOT MEASURED: legs not readable after the fire ({last})"
        hist = None
        for i in range(6):
            body = raw("GET", "/api/v1/futures/tpsl/get_history_orders", {"symbol": sym, "limit": 20})
            hist = history_fire((body or {}).get("body"), oid)
            if hist or i == 5:
                say(f"{tag} TP/SL history", body)
                break
            time.sleep(3)
        for path in ("/api/v1/futures/trade/get_history_orders", "/api/v1/futures/trade/get_history_trades"):
            say(f"{tag} history {path}", raw("GET", path, {"symbol": sym, "limit": 5}))
        who, certain = fire_evidence(a.near, direction == "long", sl, tp, seen, hist)
        size = {d: sum((Decimal(str(q)) for side, q, _ in last if base.norm_side(side) == d), Decimal(0))
                for d in ("LONG", "SHORT")}
        mine = size.pop(direction.upper())
        if who == "?":
            return (f"NOT MEASURED: the TP/SL is gone and the legs read {last}, but neither its history row nor the "
                    f"mark (seen {seen}, sl {sl}, tp {tp}) says it fired — fired by ?")
        return (f"{fired_verdict(case, placed, held, mine, sum(size.values()))} | fired by the {who} | "
                f"{'CERTAIN' if certain else 'side not certain'} | legs {last}")

    try:
        for direction in () if a.only else ("long", "short"):
            left = base.between_steps(all_legs, flash(f"before {direction}"), cancel_rest, lambda: time.sleep(2))
            if left:
                say("STOP", f"before the {direction} leg: the account is not flat ({left})")
                status["code"] = 5
                break
            m = order.get_mark_price(env, sym)
            sl, tp = (m * 0.8, m * 1.2) if direction == "long" else (m * 1.2, m * 0.8)
            attempt(f"P1 {direction} open", lambda: order.place_market_order(env, sym, direction, capped(qty),
                                                                             client_order_id=cid()))
            pid, _ = leg_of(direction, qty)
            attempt(f"P1 {direction} protect", lambda: order.place_protective_orders(env, sym, direction,
                                                                                     sl_price=sl, tp_price=tp))
            first = stable(pid)
            sent = {k: order.format_price(env, sym, v, direction == "short") for k, v in (("sl", sl), ("tp", tp))}
            if margin_mode == "ISOLATION":
                row_ = acct.account_row(env)
                rows_ = acct.position_rows(env, sym)
                say(f"P1 {direction} isolated readings", {"account": row_, "positions": rows_,
                                                          "equity": attempt("get_equity", lambda: acct.get_equity(env))})
                check_step(f"P1 {direction} isolated margin counted in the account row", margin_counted(row_, rows_, sym), rows_)
            check_step(f"P1 {direction} TP/SL", None if len(first) == 1 and all(
                same_num(first[0][k], v) for k, v in sent.items()) else f"not one TP/SL at {sent}", first)
            attempt(f"P2 {direction} add", lambda: order.place_market_order(env, sym, direction, capped(qty),
                                                                            client_order_id=cid()))
            leg_of(direction, two)
            now = stable(pid)
            check_step(f"P2 {direction} after the add, nothing re-placed", unmoved(first, now), now)
            attempt(f"P3 {direction} reduce", lambda: order.close_position_partial(env, sym, direction, capped(qty),
                                                                                   client_order_id=cid()))
            leg_of(direction, qty)
            now = stable(pid)
            check_step(f"P3 {direction} after the reduce, nothing re-placed", unmoved(first, now), now)
            sl2 = sl * (0.98 if direction == "long" else 1.02)
            got = attempt(f"P4 {direction} new stop-loss only", lambda: order.place_protective_orders(
                env, sym, direction, sl_price=sl2))
            after = stable(pid)
            check_step(f"P4 {direction} changed in place, take-profit kept",
                       changed_in_place(now, after, order.format_price(env, sym, sl2, direction == "short"))
                       or (None if got and got.get("tp", {}).get("kept") else f"reply {got}"), after)
            p4b(direction, pid)
        if status["code"] != 5 and not a.only:
            p5()
        for direction in ("long", "short") if not a.only or "P6" in a.only else ():
            if status["code"] != 5:
                p6(direction)
        if status["code"] != 5 and mode == acct.HEDGE and (not a.only or "P6" in a.only):
            p6_other()
        for direction in ("long", "short") if not a.only or "P7" in a.only else ():
            for case in ("a", "b"):
                if status["code"] != 5 and f"{direction}-{case}" in a.cells:
                    p7(direction, case)
    except BaseException as e:  # noqa: B036 — a crash, Ctrl-C, SIGTERM / SIGHUP: written down, then cleanup
        say("CRASH", {"error": f"{type(e).__name__}: {e}"})
        if status["code"] == 0:
            status["code"] = base.CRASH_CODE
    finally:
        # a second Ctrl-C must not cut the cleanup short: positions may still be open
        for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", None)):
            if sig is not None:
                signal.signal(sig, signal.SIG_IGN)
        say("CLEANUP", "running — Ctrl-C is ignored until END")
        def flat():
            try:
                left = base.flatten(all_legs, flash("CLEANUP"), lambda: time.sleep(2))
                if left:
                    say("CLEANUP", f"legs still open after {base.FLATTEN_TRIES} rounds: {left} — close them in the app")
            except Exception as e:
                say("CLEANUP", f"legs not closed: {e} — close them in the app")

        flat()
        cancel_rest()
        flat()  # a TP/SL that fired between the two may have opened the other side
        state = {}
        for k, read in (("legs", lambda: base.settled_legs(legs, lambda: time.sleep(2))),
                        ("open", lambda: order.get_open_orders(env, sym)),
                        ("tpsl", lambda: order.get_open_algo_orders(env, sym))):
            try:
                state[k] = read()
            except Exception as e:
                state[k] = [f"unreadable: {e}"]
        try:
            state["raw_all_symbols"] = all_legs()
        except Exception as e:
            state["raw_all_symbols"] = [f"unreadable: {e}"]
        say("END", state)
        if base.end_code(state):
            status["code"] = 5
        say("RESULT", {"not_measured": unmeasured})
        say("REMINDER", "if this machine slept, went offline or the process was killed, a position or a stop may be "
                        "left — check the Bitunix app: no position, no order, no TP/SL (App 確認沒有部位、掛單、停損停利)")
        say("EXIT", status["code"])
        said["exit"] = True
    return status["code"]


if __name__ == "__main__":
    sys.exit(main())
