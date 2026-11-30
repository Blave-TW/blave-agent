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
      placement accepted? when it fires — filled in full, capped at available, or refused?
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
    .venv/bin/python tests/live_stockcoin_protect_verify.py --env ... --trade --confirm 2026-11-30 [--app-stop] [--symbol NVDAUSDT]

The env file holds STOCKCOIN_API_KEY / STOCKCOIN_SECRET_KEY (FUTURES key, withdrawal off), mode 0600.
Cost: three contracts of NVDA (≈ 0.0003 NVDA, cents) and their fees; Q3 may fire a stop 0.05%
under the price — a round trip of up to three contracts.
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
Q3_WAIT_S = 180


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

    say("R positions", raw("GET", "/futures/positions"))
    say("R open LIMIT", raw("GET", "/futures/orders/open", {"orderType": "LIMIT"}))
    say("R open STOP", raw("GET", "/futures/orders/open", {"orderType": "STOP"}))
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
                  "orders": "≈ 10 (3 market, 1 limit, ≤ 5 STOP)"})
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
        if a.app_stop:
            input(f"Q1 now place a stop-loss in the StockCoin app on this {sym} long: 1 contract, trigger "
                  f"{px * 0.7:.2f}; press Enter when it shows in the app ")
            app = [r for r in stops() if str(r.get("orderId")) != prot["sl"]["algoId"]]
            say("Q1 raw app STOP", app)
            say("Q1 VERDICT app cid", [{"clientOrderId": r.get("clientOrderId"),
                                        "matches OWN_CID_RE (want False)": bool(guard.OWN_CID_RE.fullmatch(str(r.get("clientOrderId") or "")))}
                                       for r in app])
            for r in app:
                say("Q1 cancel app STOP", order._cancel_stop(env, sym, str(r["orderId"])))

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
        px = float(order._ticker(vsym).get("lastPrice"))
        big = raw("POST", "/futures/order", {"symbol": vsym, "side": "SELL_CLOSE", "orderType": "STOP",
                                             "priceType": "MARKET", "price": "0",
                                             "triggerPrice": order.format_price(env, sym, px * 0.9995, "SELL_CLOSE"),
                                             "quantity": "3", "clientOrderId": order._cid()})
        say("Q3 STOP for 3 with 2 available (placement)", big)
        if isinstance(big, dict) and big.get("orderId"):
            sid, t0 = str(big["orderId"]), time.time()
            while time.time() - t0 < Q3_WAIT_S and any(str(r.get("orderId")) == sid for r in stops()):
                time.sleep(5)
            fired = not any(str(r.get("orderId")) == sid for r in stops())
            say("Q3 STOP fired" if fired else f"Q3 STOP did not fire in {Q3_WAIT_S} s", sid)
            say("Q3 history", raw("GET", "/futures/orders/history", {"limit": 10}))
            say("Q3 VERDICT the fired STOP read back (status / executedQty: order_stockcoin._stop_fired takes "
                "FILLED or TRIGGER in status, or executedQty > 0, as fired)",
                raw("GET", "/futures/order", {"symbol": vsym, "orderId": sid, "orderType": "STOP"}))
            say("Q3 VERDICT positions after (3 → 0 = filled in full, → 1 = capped at available, 3 = refused)",
                raw("GET", "/futures/positions", {"symbol": vsym, "side": "LONG"}))
            say("Q3 LIMIT after (still resting? cancelled by the venue?)",
                raw("GET", "/futures/orders/open", {"orderType": "LIMIT", "symbol": vsym}))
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
