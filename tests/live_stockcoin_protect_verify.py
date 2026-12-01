"""Live StockCoin check for the stop re-size (lib/order_stockcoin.resize_protective_orders) — a REAL
account, run by hand. Not part of tests/_run_all.py.

Three things the re-size takes from the venue doc and has not read off a live key:
  Q1  the open STOP list carries clientOrderId and origQty (contracts) under those names, a stop
      this lib placed matches guard.OWN_CID_RE whole, and one placed in the StockCoin app does not
      (--app-stop: you place it when asked, the script reads it)
  Q2  a trigger sent back as the list answered it (the raw string) — accepted or -1134 "decimal too
      long"; and the lib's re-size (trigger through format_price) after the leg grew: accepted,
      read back at the new count
  Q3  a STOP for more contracts than the leg's `available` (a resting LIMIT close locks one):
      placement accepted? when it fires — filled in full, capped at available, or refused? The
      trigger goes a tick under the lowest of last / best bid (a sell STOP fires on the way down;
      one set above the price is read as "on the way up" and waits), and is moved up under the
      price every Q3_STEP_S until it fires or Q3_WAIT_S runs out.
  Q4  the same STOP for 3 on a leg of 2 with nothing locked (a leg partly closed after its stop)
  Q5  control: a STOP for exactly what is available fires and fills — without it Q3's refusal could
      have another cause
  Q1 also prints the leg's `available` while its 2-contract STOP is open: the re-size places for
      `available`, so a STOP counted as locking contracts (available 0, not 2) would make every
      re-size of a leg with a stop-loss and a take-profit fail.

BEFORE RUNNING: this key must not be bound to any running Blave machine (cloud or desktop), and no
reconciler of yours may trade it. The bare-account check only covers the start; a reconciler running
during the few minutes of the test may close the test position as an extra one or place orders into it.

Read-only by default (R: positions + open LIMIT / STOP lists, raw). The order steps need BOTH
--trade and --confirm <today's date, UTC>, refuse to start unless the account is bare (no
position, no open LIMIT / STOP — exit 3 with the list; zero-contract position rows are not
positions), print the cost bound and wait for "y".

SAFETY: only api.stockcoin.ai is reachable; a write other than POST / DELETE /futures/order is
refused; every order POST (market, limit, STOP — through the lib or raw) is checked in the
transport before it is sent: symbol = --symbol, quantity × multiplier × last ≤ MAX_ORDER_USDT and
≤ MAX_CONTRACTS contracts. Cleanup cancels every open LIMIT / STOP on the symbol and closes both
legs (at most FLATTEN_TRIES rounds, re-reading each time); END reads the raw positions and open
lists for every symbol, and the exit code is 5 when anything is left. Any exception (a crash,
Ctrl-C, SIGTERM / SIGHUP) is written as CRASH, still runs the cleanup and END, and exits 6. The last
line is always EXIT <code>. Runs in a scratch directory (guard's state/, the audit and the lib's
successor record land there). Key values never reach the console. The cleanup's closes are under the
same 3-contract cap (the test never holds more: 2 + 1); a second Ctrl-C during the cleanup stops it,
and END / exit 5 then says what is left.

    .venv/bin/python tests/live_stockcoin_protect_verify.py --env ~/stockcoin.env
    .venv/bin/python tests/live_stockcoin_protect_verify.py --env ~/stockcoin.env --probe-app-stops   # read-only
    .venv/bin/python tests/live_stockcoin_protect_verify.py --env ... --trade --confirm 2026-11-30 [--app-stop] [--symbol NVDAUSDT]

The env file holds STOCKCOIN_API_KEY / STOCKCOIN_SECRET_KEY (FUTURES key, withdrawal off), mode 0600.
Cost: three contracts of NVDA (≈ 0.0003 NVDA, cents) and their fees; Q3–Q5 each fire a stop a tick
under the price — up to three round trips of up to three contracts. Up to 30 minutes.
"""
import argparse
import json
import os
import signal
import stat
import sys
import tempfile
import time
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

ALLOWED_HOST = "api.stockcoin.ai"
ORDER_PATH = "/openapi/v1/futures/order"
MAX_ORDER_USDT = 5.0
MAX_CONTRACTS = 3
FLATTEN_TRIES = 3
Q3_WAIT_S = 600
Q3_STEP_S = 30
# Read-only probes for a stop placed in the StockCoin app (the open STOP list did not show one, 2026-11-30):
# orderType values the venue doc does not list are expected to answer -1116; a value that answers a list
# is where the app's stops live.
APP_STOP_TYPES = ("STOP_PROFIT_LOSS", "STOP_LOSS", "TAKE_PROFIT", "PROFIT_LOSS", "TPSL", "PLAN", "TRIGGER", "CONDITION")


def load_env(path):
    if os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        sys.exit(f"{path} is readable by others — chmod 600 it first")
    env = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    if not env.get("STOCKCOIN_API_KEY") or not env.get("STOCKCOIN_SECRET_KEY"):
        sys.exit("STOCKCOIN_API_KEY / STOCKCOIN_SECRET_KEY missing from the env file")
    return env


def held_rows(rows):
    """Position rows that hold something: the venue may answer a leg with position 0
    (account_stockcoin.get_positions skips those too). Anything not a list passes through (an error)."""
    if not isinstance(rows, list):
        return rows
    out = []
    for r in rows:
        try:
            if isinstance(r, dict) and Decimal(str(r.get("position") or 0)) == 0:
                continue
        except ArithmeticError:
            pass
        out.append(r)
    return out


def order_refusal(method, url, body, vsym, last_of, mult):
    """Why this request may not leave the machine, or None."""
    u = urlsplit(url)
    if u.hostname != ALLOWED_HOST:
        return f"request to {u.hostname}"
    if method == "GET":
        return None
    if u.path != ORDER_PATH or method not in ("POST", "DELETE"):
        return f"{method} {u.path} is not an order call"
    if method == "DELETE":
        return None
    if body.get("symbol") != vsym:
        return f"order on {body.get('symbol')}, this run trades {vsym} only"
    n = int(body.get("quantity") or 0)
    usdt = n * mult * last_of()
    if n > MAX_CONTRACTS or usdt > MAX_ORDER_USDT:
        return f"{n} contracts ≈ {usdt:.4f} USDT is over {MAX_CONTRACTS} / {MAX_ORDER_USDT}"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--trade", action="store_true")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--app-stop", action="store_true")
    ap.add_argument("--probe-app-stops", action="store_true",
                    help="read-only: with a stop you placed in the StockCoin app resting, try every read that may list it")
    ap.add_argument("--symbol", default="NVDAUSDT")
    a = ap.parse_args()
    env = load_env(os.path.abspath(a.env))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if a.trade and a.confirm != today:
        sys.exit(f"--trade needs --confirm {today} (today, UTC) — and Wei's go-ahead in the conversation")
    secrets = (env["STOCKCOIN_API_KEY"], env["STOCKCOIN_SECRET_KEY"])

    def say(tag, x):
        s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
        for v in secrets:
            s = s.replace(v, "***")
        print(f"[{tag}] {s}", flush=True)

    os.chdir(tempfile.mkdtemp(prefix="stockcoin-protect-"))
    import requests
    from lib import account_stockcoin as acct, guard, order_stockcoin as order

    sym = a.symbol.upper()
    vsym = order.venue_symbol(sym)
    mult = float(acct.multiplier(vsym))
    last = {"px": None}

    def last_of():
        if last["px"] is None:
            last["px"] = float(order._ticker(vsym).get("lastPrice") or 0)
        return last["px"]

    real_send = requests.adapters.HTTPAdapter.send

    def guarded_send(self, req, **kw):
        body = dict(parse_qsl(req.body if isinstance(req.body, str) else (req.body or b"").decode()))
        why = order_refusal(req.method.upper(), req.url, body, vsym, last_of, mult)
        if why:
            raise RuntimeError(f"refused before sending: {why}")
        return real_send(self, req, **kw)

    requests.adapters.HTTPAdapter.send = guarded_send

    def raw(method, path, params=None):
        try:
            return order._send(method, path, env, params or {}, retries=1)
        except Exception as e:
            return {"error": str(e), "code": getattr(e, "code", None)}

    def stops():
        return raw("GET", "/futures/orders/open", {"orderType": "STOP", "symbol": vsym})

    def probe_app_stops(tag):
        """Read-only: every read that might list a stop placed in the StockCoin app."""
        pos = raw("GET", "/futures/positions")
        say(f"{tag} positions (every field: a stop / profit price here = the app's position TP/SL is readable)", pos)
        say(f"{tag} VERDICT position vs available with the app TP/SL set (equal = it locks nothing; the re-size "
            f"places for available, so a lower available would shrink Blave's stops)",
            [{"symbol": r.get("symbol"), "side": r.get("side"), "position": r.get("position"), "available": r.get("available")}
             for r in (pos if isinstance(pos, list) else []) if isinstance(r, dict)])
        say(f"{tag} open STOP, all symbols, limit 500", raw("GET", "/futures/orders/open", {"orderType": "STOP", "limit": 500}))
        say(f"{tag} open STOP, {vsym}", raw("GET", "/futures/orders/open", {"orderType": "STOP", "symbol": vsym, "limit": 500}))
        say(f"{tag} open, no orderType", raw("GET", "/futures/orders/open", {"symbol": vsym, "limit": 500}))
        say(f"{tag} history STOP", raw("GET", "/futures/orders/history", {"orderType": "STOP", "limit": 50}))
        for ot in APP_STOP_TYPES:
            say(f"{tag} open orderType={ot} (-1116 = not a type)", raw("GET", "/futures/orders/open", {"orderType": ot, "limit": 50}))

    say("R positions", raw("GET", "/futures/positions"))
    say("R open LIMIT", raw("GET", "/futures/orders/open", {"orderType": "LIMIT"}))
    say("R open STOP", raw("GET", "/futures/orders/open", {"orderType": "STOP"}))
    if a.probe_app_stops:
        input("PROBE set a stop-loss / take-profit in the StockCoin app on a position you hold (the position TP/SL "
              "the app offers), then press Enter — nothing is placed or cancelled by this script ")
        probe_app_stops("PROBE")
        say("PROBE VERDICT", "a list above with your app stop in it = Blave can read app stops there; "
                             "none = the API does not show them")
        say("EXIT", 0)
        return 0
    if not a.trade:
        say("EXIT", 0)
        return 0

    bare = {"positions": held_rows(raw("GET", "/futures/positions")),
            "limit": raw("GET", "/futures/orders/open", {"orderType": "LIMIT"}),
            "stop": raw("GET", "/futures/orders/open", {"orderType": "STOP"})}
    if any(bare[k] for k in bare) or any(isinstance(v, dict) and v.get("error") for v in bare.values()):
        say("STOP not bare (or unreadable) — close / cancel these first", bare)
        say("EXIT", 3)
        return 3
    say("BOUND", {"symbol": sym, "last": last_of(), "per_order": f"≤ {MAX_CONTRACTS} contracts, ≤ {MAX_ORDER_USDT} USDT",
                  "orders": f"≈ 12 (≤ 6 market, 1 limit) + up to {3 * (Q3_WAIT_S // Q3_STEP_S) + 4} STOP, ≤ 3 of them fire"})
    if input("this key is on no running Blave machine and no reconciler trades it — type y to place real orders: ").strip() != "y":
        say("EXIT", 0)
        return 0

    def _signal(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, _signal)

    status = {"code": 0}
    try:
        # ── Q1 ──
        say("Q1 open 2 long", order.place_market_order(env, sym, "long", 2 * mult))
        px = last_of()
        prot = order.place_protective_orders(env, sym, "long", sl_price=px * 0.8)
        rows = stops()
        say("Q1 raw open STOP", rows)
        mine = [r for r in rows if isinstance(r, dict) and str(r.get("orderId")) == prot["sl"]["algoId"]]
        r0 = mine[0] if mine else {}
        avail = [{"position": p.get("position"), "available": p.get("available")}
                 for p in raw("GET", "/futures/positions", {"symbol": vsym, "side": "LONG"}) or [] if isinstance(p, dict)]
        say("Q1 VERDICT available with the 2-contract STOP open (want 2; 0 = a STOP locks contracts, the re-size "
            "must then place for position minus LIMIT locks, not available)", avail)
        say("Q1 VERDICT fields", {"clientOrderId present": "clientOrderId" in r0, "origQty present": "origQty" in r0,
                                  "origQty": r0.get("origQty"), "want origQty": "2",
                                  "lib cid matches OWN_CID_RE": bool(guard.OWN_CID_RE.fullmatch(str(r0.get("clientOrderId") or "")))})
        seen = input(f"Q1 does the StockCoin app list this script's stop (2 contracts, trigger {r0.get('triggerPrice')})? "
                     f"y / n: ").strip().lower()
        say("Q1 VERDICT the app shows an API-placed stop", seen)
        if a.app_stop:
            input(f"Q1 now place a stop-loss in the StockCoin app on this {sym} long: 1 contract, trigger "
                  f"{px * 0.7:.2f}; press Enter when it shows in the app ")
            probe_app_stops("Q1 app")
            app = [r for r in stops() if str(r.get("orderId")) != prot["sl"]["algoId"]]
            say("Q1 raw app STOP", app)
            say("Q1 VERDICT app cid", [{"clientOrderId": r.get("clientOrderId"),
                                        "matches OWN_CID_RE (want False)": bool(guard.OWN_CID_RE.fullmatch(str(r.get("clientOrderId") or "")))}
                                       for r in app])
            for r in app:
                say("Q1 cancel app STOP", order._cancel_stop(env, sym, str(r["orderId"])))
            if not app:
                input("Q1 the API does not list the app stop, so this script cannot cancel it: cancel it in the app "
                      "now (it must not fire during the next steps), then press Enter ")

        # ── Q2 ──
        listed = str(r0.get("triggerPrice"))
        say("Q2 listed triggerPrice string", listed)
        echo = raw("POST", "/futures/order", {"symbol": vsym, "side": "SELL_CLOSE", "orderType": "STOP",
                                              "priceType": "MARKET", "price": "0", "triggerPrice": listed,
                                              "quantity": "1", "clientOrderId": order._cid()})
        say("Q2 VERDICT raw string sent back (-1134 = must go through format_price)", echo)
        if isinstance(echo, dict) and echo.get("orderId"):
            say("Q2 cancel echo", order._cancel_stop(env, sym, str(echo["orderId"])))
        say("Q2 add 1 long", order.place_market_order(env, sym, "long", mult))
        try:
            res = order.resize_protective_orders(env, sym, "long", was_qty=2 * mult)
            say("Q2 resize", res)
        except Exception as e:
            say("Q2 resize FAILED", str(e))
        rows = stops()
        say("Q2 raw open STOP after resize", rows)
        say("Q2 VERDICT", {"own stops": [(r.get("triggerPrice"), r.get("origQty")) for r in rows
                                         if guard.OWN_CID_RE.fullmatch(str(r.get("clientOrderId") or ""))],
                           "want": "one stop at origQty 3", "successors": order._successors()})
        for r in rows:
            order._cancel_stop(env, sym, str(r["orderId"]))

        # ── Q3 ──
        lim = order.place_limit_order(env, sym, "long", mult, px * 1.2, reduce_only=True)
        say("Q3 resting LIMIT close 1 (+20%)", lim)
        say("Q3 positions (want position 3, available 2)", raw("GET", "/futures/positions", {"symbol": vsym, "side": "LONG"}))
        def under_price():
            """A tick under the lowest of last and best bid: a sell STOP the venue reads as 'on the way down'."""
            ref = {"last": float(order._ticker(vsym).get("lastPrice") or 0), "bid": order.get_bbo(env, sym)["bid"]}
            tick = 10 ** -order._decimals(vsym)
            return order.format_price(env, sym, min(v for v in ref.values() if v > 0) - tick, "BUY"), ref

        def leg():
            return raw("GET", "/futures/positions", {"symbol": vsym, "side": "LONG"})

        def fire(tag, qty):
            """One STOP for qty contracts, moved under the price until it leaves the open list; its end, raw."""
            sid, t0 = None, time.time()
            while time.time() - t0 < Q3_WAIT_S:
                trig, ref = under_price()
                if sid and order._cancel_stop(env, sym, sid)["status"] == "order_not_found":
                    break   # it triggered between the last read and this cancel
                placed = raw("POST", "/futures/order", {
                    "symbol": vsym, "side": "SELL_CLOSE", "orderType": "STOP", "priceType": "MARKET", "price": "0",
                    "triggerPrice": trig, "quantity": str(qty), "clientOrderId": order._cid()})
                say(f"{tag} STOP for {qty} (placement)", {"trigger": trig, "reference": ref, "reply": placed})
                if not (isinstance(placed, dict) and placed.get("orderId")):
                    return
                sid, t1 = str(placed["orderId"]), time.time()
                while time.time() - t1 < Q3_STEP_S and any(str(r.get("orderId")) == sid for r in stops()):
                    time.sleep(5)
                if not any(str(r.get("orderId")) == sid for r in stops()):
                    break
            if any(str(r.get("orderId")) == sid for r in stops()):
                say(f"{tag} did not trigger in {Q3_WAIT_S} s — cancelled", order._cancel_stop(env, sym, sid))
            time.sleep(2)
            say(f"{tag} VERDICT the STOP's row afterwards, every field (status, executedQty, any reject reason)",
                raw("GET", "/futures/order", {"symbol": vsym, "orderId": sid, "orderType": "STOP"}))
            say(f"{tag} STOP history rows", raw("GET", "/futures/orders/history", {"orderType": "STOP", "symbol": vsym, "limit": 3}))
            say(f"{tag} LIMIT history rows (an order the STOP sent?)", raw("GET", "/futures/orders/history", {"symbol": vsym, "limit": 3}))
            say(f"{tag} fills, every field (side words: the re-size counts BUY_OPEN / SELL_CLOSE …; time; startTime obeyed?)",
                raw("GET", "/futures/trades", {"symbol": vsym, "startTime": int(t0 * 1000), "limit": 20}))
            say(f"{tag} position afterwards", leg())

        fire("Q3 over available (position 3, available 2)", 3)
        # ── Q4 / Q5: is "more than available" what gets it refused? ──
        for r in raw("GET", "/futures/orders/open", {"orderType": "LIMIT", "symbol": vsym}) or []:
            raw("DELETE", "/futures/order", {"symbol": vsym, "orderId": r["orderId"], "orderType": "LIMIT"})
        held = int(order._leg_held(env, vsym, "long"))
        say("Q4 contracts held before it (want 3)", held)
        if held > 2:
            say("Q4 close down to 2", order.close_position_partial(env, sym, "long", (held - 2) * mult))
        elif held < 2:
            say("Q4 open up to 2", order.place_market_order(env, sym, "long", (2 - held) * mult))
        say("Q4 position (want 2 / available 2, no LIMIT)", leg())
        fire("Q4 over the position, nothing locked (a partly closed leg)", 3)
        held = int(order._leg_held(env, vsym, "long"))
        if held < 2:
            say("Q5 open up to 2", order.place_market_order(env, sym, "long", (2 - held) * mult))
        fire("Q5 control: exactly available (want FILLED, position 0)", 2)
    except BaseException as e:
        say("CRASH", f"{type(e).__name__}: {e}")
        status["code"] = 6
    finally:
        for _ in range(FLATTEN_TRIES):
            try:
                for t in ("LIMIT", "STOP"):
                    for r in raw("GET", "/futures/orders/open", {"orderType": t, "symbol": vsym}) or []:
                        raw("DELETE", "/futures/order", {"symbol": vsym, "orderId": r["orderId"], "orderType": t})
                for side in ("long", "short"):
                    held = order._leg_held(env, vsym, side)
                    if held > 0:
                        order.close_position_partial(env, sym, side, float(held) * mult)
            except Exception as e:
                say("CLEANUP error", str(e))
            time.sleep(2)
            left = {"positions": held_rows(raw("GET", "/futures/positions")),
                    "limit": raw("GET", "/futures/orders/open", {"orderType": "LIMIT"}),
                    "stop": raw("GET", "/futures/orders/open", {"orderType": "STOP"})}
            if not any(left.values()):
                break
        say("END (want all empty)", left)
        if any(left.values()) and status["code"] == 0:
            status["code"] = 5
        say("EXIT", status["code"])
    return status["code"]


if __name__ == "__main__":
    sys.exit(main())
