"""Live Bitunix verification — a REAL account, run by hand. Not part of tests/_run_all.py.

What it measures is everything lib/order_bitunix.py and lib/account_bitunix.py take on faith
from Bitunix's docs, the official SDK and the ccxt pull request (venue-onboarding.md §3). It
verifies the account's CURRENT position mode only (R0 says which); switch the mode in the
Bitunix app and run it again for the other one. Read-only by default; the order steps need
BOTH --trade and --confirm <today's date, UTC>, refuse to start unless the account is bare (no
position, open order or TP/SL — exit 3 with the list), print the cost bound and wait for "y".

SAFETY: only fapi.bitunix.com / openapi.bitunix.com are reachable; a non-GET request outside
ALLOWED_WRITES is refused, and every order POST — through the lib or raw — must carry a clientId with PREFIX and qty × mark ≤ MAX_ORDER_USDT, checked in the
transport before it is sent; cleanup closes every leg on the traded symbol by positionId (flash
close, at most FLATTEN_TRIES rounds, re-reading each time), cancels this run's orders and every
TP/SL left there, and the exit code is 5 when the END line is not flat. Any exception in the steps
(a crash, Ctrl-C, SIGTERM / SIGHUP) is written as CRASH, still runs the cleanup and END, and exits 6;
the last line is always EXIT <code> — END also reads the raw
position list for every symbol, unfiltered. The start needs the account's ACTUAL leverage read
(get_leverage_margin_mode) and enough available margin for three minimum legs at it. The gate (account_bitunix
VERIFIED_MODES) is opened for this process only. Runs in a scratch directory (guard's state/ and
audit land there). Key values never reach the console or the log.

    .venv/bin/python tests/live_bitunix_verify.py --env ~/bitunix.env               (R0–R8)
    .venv/bin/python tests/live_bitunix_verify.py --env ... --noop-write            (+ R9)
    .venv/bin/python tests/live_bitunix_verify.py --env ... --trade --confirm 2026-11-30 [--only T1,T4] [--symbol ETHUSDT]

The env file holds BITUNIX_API_KEY / BITUNIX_SECRET_KEY (read + trade, no withdrawal) and must
be mode 0600. Linux test machine: run it as the service user (sudo -u blaveagent).

READ
  R0  position mode (position_mode endpoint + the account row's positionMode)
  R1  clock: the reply's Date header vs ours (the 60 s window)
  R2  equity: raw account row + get_equity — compare with the app (does `margin` include
      isolated margin? is `bonus` shown in the app's equity?)
  R3  positions: raw rows (includeSubAccounts false) + get_positions
  R4  holdings: raw spot account + get_holdings
  R5  flows: get_flows over 89 days + the raw deposit / withdrawal rows — check a withdrawal's
      amount vs fee, the time (UTC), and that a transfer to another user is NOT listed
  R6  open orders, open TP/SL, get_account_id
  R7  contract rules for BTC / ETH / SOL (the raw trading-pairs row printed: priceProtectScope,
      max order volumes, isApiSupported) and the minimum order's USDT
  R8  a bad secret's reply: code, classify()
  R9  (--noop-write) cancel a nonexistent order and a nonexistent TP/SL: proves the POST
      signature and records the "gone" codes
  R10 the public kline endpoint for the last 3 days of BTC 1h through lib.data's fetcher (no
      cache): bar count, first / last open time, the last close; a hole raises and is printed
ORDER (each the minimum size ≤ MAX_ORDER_USDT; everything closed at the end)
  T1  open the minimum long (place_market_order) → raw order detail: avgPrice present? fee?
  T2  resend T1's clientId raw — KNOWN (2026-11-29): Bitunix fills it again under a new orderId;
      then the raw position read and get_positions must agree (else exit 5)
  T3  over-close raw (held + one step, the lib's own side table) → refused / capped; a SHORT leg
      or a bigger LONG here means the side table is WRONG: everything is flash-closed, exit 4
  T4  close through close_position_partial → flat (read twice, 2 s apart); a leg left is exit 4
      (T3's refusal code, if any, is written down — a wrong side table shows up as a refusal)
  T5  short leg: open the minimum short — the raw position read and get_positions must agree
      (else exit 5) — then close it
  T6  limit layer: GTC buy 10% under the bid → open list → get_order → cancel_order →
      get_order → cancel again; a post-only far from the book rests; a crossing post-only →
      what comes back (status, code) — closed if it filled
  T7  TP/SL: open the minimum long → place_protective_orders 20% away → raw TP/SL list (any
      subAccountId field?) → close through the lib → is the position TP/SL gone by itself (raw
      list)? sweep_orphan_stops
  T11 (one-way accounts only) open the minimum long, a plain SELL of the minimum (no reduceOnly:
      expect flat), the same again (expect a minimum short); raw legs and get_positions checked
      after each step, anything else is exit 4
  T12 open the minimum long, place a position TP/SL, add the minimum again: do tpQty / slQty
      follow the position (recorded before / after; measured: they do not), then place_protective_orders
      again and read the quantity back (must equal the position), then close; runs alone with --only T12
  T13 open 2 × the minimum, place a position TP/SL, close one minimum reduce-only: does tpQty /
      slQty shrink with the position (recorded — the TP/SL is never triggered, the cleanup cancels it)
  Between every two steps the account is flattened by positionId and the raw position list over
  every symbol must read empty twice, or the run stops (exit 5).
  T9  a remainder under the minimum: open minimum + one step, close the minimum, close the
      one-step remainder — does Bitunix take a close under minTradeVolume? (the lib assumes yes)
  T8  chase / TWAP are run from the reconciler on the test machine, not here (venue-onboarding §3)
"""
import argparse
import json
import os
import signal
import stat
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

ALLOWED_HOSTS = {"fapi.bitunix.com", "openapi.bitunix.com"}
PREFIX = "bxv"
MAX_ORDER_USDT = 30.0
CANDIDATES = ("BTCUSDT", "ETHUSDT", "SOLUSDT")


FLASH_CLOSE = "/api/v1/futures/trade/flash_close_position"
FLATTEN_TRIES = 3


def order_refusal(path, body, mark_of):
    """Why guarded_send refuses this order POST, or None: no clientId with PREFIX, or qty × mark
    over MAX_ORDER_USDT — every order this process sends, the raw ones (T2 / T3) included."""
    if not path.endswith("/trade/place_order"):
        return None
    if not str(body.get("clientId") or "").startswith(PREFIX):
        return "an order without this script's clientId prefix"
    try:
        usdt = float(body["qty"]) * mark_of(str(body["symbol"]))
    except Exception as e:
        return f"its notional cannot be read ({e})"
    if usdt > MAX_ORDER_USDT:
        return f"{body['qty']} {body['symbol']} ≈ {usdt:.2f} USDT is over {MAX_ORDER_USDT}"
    return None


# a position row's side, as this script reads it — its OWN table, not the lib's (the lib is what
# is being verified). Docs: LONG / SHORT; a live hedge long: "BUY" (2026-11-29). Only the verdicts
# below use it; closing never does (flatten goes by positionId whatever the side says).
SIDE_WORDS = {"LONG": "LONG", "BUY": "LONG", "SHORT": "SHORT", "SELL": "SHORT"}


def norm_side(side):
    """LONG / SHORT, or None for a value this script does not know."""
    return SIDE_WORDS.get(str(side or "").strip().upper())


def t3_verdict(before_long, after_legs):
    """After the over-close: the side table is wrong when a SHORT leg appeared or the LONG grew; a
    side this script cannot read is a stop too (it cannot tell)."""
    unknown = [s for s, _, _ in after_legs if norm_side(s) is None]
    if unknown:
        return f"a leg with an unknown side {unknown}"
    long_after = sum(float(q or 0) for s, q, _ in after_legs if norm_side(s) == "LONG")
    if any(norm_side(s) == "SHORT" for s, _, _ in after_legs):
        return "a SHORT leg appeared"
    if long_after > float(before_long) + 1e-12:
        return f"the LONG grew ({before_long} → {long_after})"
    return None


# the only non-GET paths this process may send: orders, cancels, TP/SL, flash close, and the two
# fund-history pages (reads Bitunix serves as POSTs)
ALLOWED_WRITES = {
    "/api/v1/futures/trade/place_order", "/api/v1/futures/trade/cancel_orders",
    "/api/v1/futures/trade/cancel_all_orders", "/api/v1/futures/tpsl/position/place_order",
    "/api/v1/futures/tpsl/cancel_order", FLASH_CLOSE,
    "/api/spot/v1/deposit/page", "/api/spot/v1/withdraw_transfer/page",
}


def request_refusal(method, path, body, mark_of):
    """Why the transport refuses this request, or None: a non-GET outside ALLOWED_WRITES (a
    transfer, a withdrawal, a leverage or mode change…), or an order order_refusal rejects."""
    if method == "GET":
        return None
    if path not in ALLOWED_WRITES:
        return f"{method} {path} is not one this script sends"
    return order_refusal(path, body, mark_of)


def make_guarded_send(real_send, mark_of):
    """requests' HTTPAdapter.send with the host allow-list and request_refusal in front."""
    def guarded_send(self, req, **kw):
        u = urlsplit(req.url)
        if u.hostname not in ALLOWED_HOSTS:
            raise RuntimeError(f"refused: request to {u.hostname}")
        why = request_refusal(req.method, u.path, json.loads(req.body or b"{}") if req.method != "GET" else {},
                              mark_of)
        if why:
            raise RuntimeError(f"refused before sending: {why}")
        return real_send(self, req, **kw)
    return guarded_send


def settled_legs(read_legs, pause):
    """The legs, read so a lagging position list cannot pass for flat: an empty read counts only
    when a second read after `pause` is empty too."""
    legs = read_legs()
    if legs:
        return legs
    pause()
    return read_legs()


def flatten(read_legs, flash_close, pause, tries=FLATTEN_TRIES):
    """Close every leg by its positionId (flash close — no side table involved), re-reading the
    legs (settled_legs) after a pause each time, at most `tries` rounds. Returns the legs still open."""
    legs = settled_legs(read_legs, pause)
    for _ in range(tries):
        if not legs:
            return []
        for _side, _qty, pid in legs:
            flash_close(pid)
        pause()
        legs = settled_legs(read_legs, pause)
    return legs


POSITIONS = "/api/v1/futures/position/get_pending_positions"


def raw_legs(body):
    """(side as Bitunix wrote it, qty, positionId) of every non-zero row in a raw pending-positions
    reply — no filter of any kind (a lib filter once dropped the main account's own rows), and the
    side is NOT interpreted here: cleanup closes by positionId whatever it says. A reply that is
    not a successful list raises: it cannot prove flat."""
    if not isinstance(body, dict) or str(body.get("code")) != "0" or not isinstance(body.get("data"), list):
        raise RuntimeError(f"positions reply unreadable: {str(body)[:160]}")
    return [(p.get("side"), p.get("qty"), p.get("positionId")) for p in body["data"]
            if isinstance(p, dict) and float(p.get("qty") or 0) != 0]


def raw_list(body, key=None):
    """The rows of a raw reply (data, or data[key]); not a successful reply → raise."""
    if not isinstance(body, dict) or str(body.get("code")) != "0":
        raise RuntimeError(f"reply unreadable: {str(body)[:160]}")
    data = body.get("data")
    if key and isinstance(data, dict):
        data = data.get(key)
    if not isinstance(data, list):
        raise RuntimeError(f"reply has no list: {str(body)[:160]}")
    return data


def reject_code(reply):
    """The venue's error code of a raw reply ({'http', 'body'}), None when it succeeded."""
    body = (reply or {}).get("body") if isinstance(reply, dict) else None
    if not isinstance(body, dict):
        return (reply or {}).get("error", "no reply") if isinstance(reply, dict) else "no reply"
    return None if str(body.get("code")) == "0" else str(body.get("code"))


def t4_verdict(legs_after):
    """After T4's close the account must be flat (a side table that made T3 refuse can also make
    the close miss): a leg left is a stop."""
    return f"legs still open after the close: {legs_after}" if legs_after else None


def not_bare(positions_body, orders_body, tpsl_body):
    """{kind: rows} of whatever the account holds, read raw over every symbol — the same reads as
    END, no lib filter. Empty dict = bare."""
    found = {"positions": raw_legs(positions_body), "orders": raw_list(orders_body, "orderList"),
             "tpsl": raw_list(tpsl_body, "orderList")}  # a list, or {orderList} (lib/order_bitunix reads both)
    return {k: v for k, v in found.items() if v}


def positions_disagree(raw, lib_rows):
    """Why get_positions does not match the raw legs, or None: every raw leg must be in the lib's
    rows with the same size (this script's SIDE_WORDS ↔ long/short); a side it cannot read is a
    disagreement."""
    unknown = [s for s, _, _ in raw if norm_side(s) is None]
    if unknown:
        return f"raw legs with an unknown side {unknown}"
    want = sorted((norm_side(s).lower(), round(float(q), 12)) for s, q, _ in raw)
    got = sorted((r["side"], round(float(r["size"]), 12)) for r in lib_rows)
    return None if want == got else f"raw legs {want} vs get_positions {got}"


def plan_leverage(data):
    """The leverage the margin check uses: the smaller of longLeverage / shortLeverage (they can
    differ — measured 50 / 20), else `leverage`, else None (the check then refuses)."""
    sides = []
    for k in ("longLeverage", "shortLeverage"):
        try:
            sides.append(float(data.get(k)))
        except (TypeError, ValueError):
            pass
    return min(sides) if sides else data.get("leverage")


def margin_check(notional, leverage, available, legs_at_once=3):
    """Why the run cannot start, or None: `legs_at_once` minimum orders open together need
    notional / leverage each, at the account's ACTUAL leverage (never a default)."""
    try:
        lev = float(leverage)
    except (TypeError, ValueError):
        return f"leverage unreadable ({leverage!r})"
    if lev <= 0:
        return f"leverage unreadable ({leverage!r})"
    need = notional * legs_at_once / lev
    return None if float(available) >= need * 1.5 else f"needs ~{need * 1.5:.2f} USDT available at {lev:g}×, has {available}"


CRASH_CODE = 6  # the steps ended on an exception (the log's CRASH line); cleanup and END still ran


def pick_symbols(arg):
    """--symbol: one of CANDIDATES (else exit); none given = CANDIDATES in order."""
    if not arg:
        return list(CANDIDATES)
    s = str(arg).strip().upper()
    if s not in CANDIDATES:
        raise SystemExit(f"--symbol must be one of {', '.join(CANDIDATES)}")
    return [s]


def legs_match(legs, want):
    """None when the raw legs are exactly `want` ({'LONG': qty, 'SHORT': qty}, {} = flat), read with
    this script's own side table; else what differs (an unknown side always differs)."""
    got = {}
    for s, q, _ in legs:
        side = norm_side(s)
        if side is None:
            return f"a leg with an unknown side {s!r}"
        got[side] = round(got.get(side, 0.0) + float(q or 0), 12)
    want = {k: round(float(v), 12) for k, v in want.items()}
    return None if got == want else f"legs {got} vs expected {want}"


def tpsl_qty(body):
    """[(tpQty, slQty)] of the raw TP/SL list (a list or {orderList})."""
    return [(r.get("tpQty"), r.get("slQty")) for r in raw_list(body, "orderList") if isinstance(r, dict)]


def between_steps(read_all_legs, flash_close, cancel_rest, pause):
    """Between two test steps: close every leg by positionId (flatten), cancel what rests, then the
    raw position list over every symbol must read empty twice (settled_legs). Returns the legs left
    ([] = the next step may start). One step's leftover leg once netted the next step's entry away
    (T11 → T12, 2026-11-29)."""
    left = flatten(read_all_legs, flash_close, pause)
    cancel_rest()
    return left or settled_legs(read_all_legs, pause)


def tpsl_follows(tpsl, legs):
    """T13's record: 'shrank' when every TP/SL quantity equals the held size, 'stayed larger' when
    one is bigger (a stop sized for more than is held), 'no TP/SL' / 'flat' otherwise."""
    held = round(sum(float(q or 0) for _, q, _ in legs), 12)
    if not tpsl:
        return "no TP/SL"
    if not held:
        return "flat"
    qtys = [round(float(q), 12) for pair in tpsl for q in pair if q not in (None, "")]
    if qtys and all(q == held for q in qtys):
        return "shrank"
    if any(q > held for q in qtys):
        return "stayed larger"
    return f"other {qtys} vs {held}"


def end_code(state):
    """0 when the run ends flat with nothing resting, else 5 (the log's END line says what is left)."""
    return 0 if not any(state.values()) else 5


def load_env(path):
    if os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        sys.exit(f"{path} is readable by others — chmod 600 it first")
    env = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    if not env.get("BITUNIX_API_KEY") or not env.get("BITUNIX_SECRET_KEY"):
        sys.exit("BITUNIX_API_KEY / BITUNIX_SECRET_KEY missing from the env file")
    return env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--trade", action="store_true")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--noop-write", action="store_true")
    ap.add_argument("--log", default="")
    ap.add_argument("--symbol", default="", help="one of " + ", ".join(CANDIDATES) + " (default: the first that fits)")
    a = ap.parse_args()
    env = load_env(os.path.abspath(a.env))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if a.trade and a.confirm != today:
        sys.exit(f"--trade needs --confirm {today} (today, UTC) — and Wei's go-ahead")
    only = {s.strip().upper() for s in a.only.split(",") if s.strip()}
    secrets = (env["BITUNIX_API_KEY"], env["BITUNIX_SECRET_KEY"])
    log_path = os.path.abspath(a.log or os.path.expanduser(
        f"~/bitunix-verify-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"))
    log = open(log_path, "a", encoding="utf-8")
    print(f"log: {log_path}", flush=True)

    def say(tag, x):
        s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
        for v in secrets:
            s = s.replace(v, "***")
        line = f"[{tag}] {s}"
        log.write(line + "\n")  # the log first: a dead terminal must not stop the cleanup's lines
        log.flush()
        try:
            print(line, flush=True)
        except (BrokenPipeError, OSError):
            pass

    os.chdir(tempfile.mkdtemp(prefix="bitunix-live-"))
    import requests
    real_send = requests.adapters.HTTPAdapter.send

    requests.adapters.HTTPAdapter.send = make_guarded_send(real_send, lambda s: order.get_mark_price(env, s))
    from lib import account_bitunix as acct
    acct.VERIFIED_MODES = frozenset({acct.ONE_WAY, acct.HEDGE})  # this process only, until R0 reads the mode
    from lib import order_bitunix as order

    def raw(method, path, params=None, host=acct.FUTURES_HOST):
        try:
            r = acct.send(env, method, path, params or {}, host=host)
            return {"http": r.status_code, "body": r.json()}
        except Exception as e:
            return {"error": str(e), "code": getattr(e, "code", None)}

    def want(step):
        return not only or step in only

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
    if want("R0"):
        say("R0", {"mode": mode, "position_mode": raw("GET", "/api/v1/futures/account/position_mode"),
                   "account": raw("GET", "/api/v1/futures/account", {"marginCoin": "USDT"})})
    if want("R1"):
        r = acct.send(env, "GET", "/api/v1/futures/account", {"marginCoin": "USDT"})
        say("R1", {"date_header": r.headers.get("Date"), "ours_utc": datetime.now(timezone.utc).isoformat()})
    if want("R2"):
        attempt("R2 get_equity", lambda: acct.get_equity(env))
    if want("R3"):
        say("R3 raw", raw("GET", "/api/v1/futures/position/get_pending_positions", {"includeSubAccounts": False}))
        attempt("R3 get_positions", lambda: acct.get_positions(env))
    if want("R4"):
        say("R4 raw", raw("GET", "/api/spot/v1/user/account", host=acct.SPOT_HOST))
        attempt("R4 get_holdings", lambda: acct.get_holdings(env))
    if want("R5"):
        since = int(time.time()) - 89 * 86400
        for path in ("/api/spot/v1/deposit/page", "/api/spot/v1/withdraw_transfer/page"):
            say(f"R5 raw {path}", raw("POST", path, {"startTime": since * 1000, "limit": 100}, host=acct.SPOT_HOST))
        attempt("R5 get_flows", lambda: acct.get_flows(env, since))
    if want("R6"):
        attempt("R6 open orders", lambda: order.get_open_orders(env))
        attempt("R6 open TP/SL", lambda: order.get_open_algo_orders(env))
        attempt("R6 account id", lambda: acct.get_account_id(env))
    if want("R7"):
        for s in CANDIDATES[:3]:
            say(f"R7 raw pair {s} (priceProtectScope, maxMarketOrderVolume, isApiSupported…)",
                attempt(f"R7 raw {s}", lambda s=s: order._pair(s)))
            rules = attempt(f"R7 rules {s}", lambda s=s: order.get_contract_rules(env, s))
            if rules:
                attempt(f"R7 min order {s}", lambda s=s, rules=rules:
                        {"usdt": rules["min_qty"] * order.get_mark_price(env, s)})
    if want("R8"):
        bad = dict(env, BITUNIX_SECRET_KEY="0" * len(env["BITUNIX_SECRET_KEY"]))
        attempt("R8 bad secret", lambda: acct.account_row(bad))
    if a.noop_write and want("R9"):
        say("R9 cancel nonexistent order", raw("POST", "/api/v1/futures/trade/cancel_orders",
                                               {"symbol": "BTCUSDT", "orderList": [{"orderId": "1"}]}))
        say("R9 cancel nonexistent TP/SL", raw("POST", "/api/v1/futures/tpsl/cancel_order",
                                               {"symbol": "BTCUSDT", "orderId": "1"}))
    if want("R10"):
        # the public kline endpoint, no cache: page shape, open-time labels, holes (lib/data)
        from lib import data as D
        try:
            start = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d")
            df = D._fetch_bitunix_kline_raw("BTCUSDT", "1h", start, None)
            say("R10 klines", {"bars": len(df), "first": str(df.index[0]) if len(df) else None,
                               "last": str(df.index[-1]) if len(df) else None,
                               "last_close": float(df["Close"].iloc[-1]) if len(df) else None})
        except Exception as e:
            say("R10 klines", {"error": str(e)})
    if not a.trade:
        return 0

    # ── orders ───────────────────────────────────────────────────────────────
    try:
        busy = not_bare((raw("GET", POSITIONS, {"includeSubAccounts": False}) or {}).get("body"),
                        (raw("GET", "/api/v1/futures/trade/get_pending_orders", {"limit": 100}) or {}).get("body"),
                        (raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"limit": 100}) or {}).get("body"))
    except Exception as e:
        busy = {"unreadable": str(e)}
    if busy:
        say("STOP", {"account not bare (raw, every symbol)": busy})
        return 3
    sym = rules = None
    for s in pick_symbols(a.symbol):
        r = order.get_contract_rules(env, s)
        # T2 may fill a second minimum: the close after it must still fit the cap
        if r["min_qty"] * order.get_mark_price(env, s) * 3 <= MAX_ORDER_USDT:
            sym, rules = s, r
            break
    if not sym:
        say("STOP", f"no candidate's minimum fits {MAX_ORDER_USDT} USDT (×3) — {a.symbol or 'any'}")
        return 3
    qty = rules["min_qty"]
    mark = order.get_mark_price(env, sym)
    lev_reply = raw("GET", "/api/v1/futures/account/get_leverage_margin_mode", {"symbol": sym, "marginCoin": "USDT"})
    say("PLAN leverage (raw)", lev_reply)
    data = ((lev_reply.get("body") or {}).get("data") or {}) if isinstance(lev_reply, dict) else {}
    if isinstance(data, list):
        data = data[0] if data else {}
    leverage = plan_leverage(data)
    available = acct.account_row(env).get("available")
    say("PLAN", {"mode": mode, "symbol": sym, "qty": qty, "notional": qty * mark, "leverage": leverage,
                 "available": available,
                 "bound": f"≤ {MAX_ORDER_USDT} USDT notional per order, fees + slippage on ~14 orders",
                 "worst_case": f"CROSS margin: a liquidation can take the whole futures wallet, ~{available} USDT"})
    why = margin_check(qty * mark, leverage, available)
    if why:
        say("STOP", why)
        return 3
    if input("type y to place real orders: ").strip() != "y":
        return 0

    def cid():
        return PREFIX + uuid.uuid4().hex[:20]

    def capped(q):
        if q * order.get_mark_price(env, sym) > MAX_ORDER_USDT:
            raise RuntimeError(f"refused: {q} {sym} is over {MAX_ORDER_USDT} USDT")
        return q

    def legs():
        # straight off the venue, no lib filter: the account was bare at the start
        return raw_legs((raw("GET", POSITIONS, {"symbol": sym, "includeSubAccounts": False}) or {}).get("body"))

    status = {"code": 0}

    def all_legs():
        return raw_legs((raw("GET", POSITIONS, {"includeSubAccounts": False}) or {}).get("body"))

    def cancel_rest():
        for o in attempt("cancel own open orders", lambda: order.get_open_orders(env, sym)) or []:
            if str(o.get("client_order_id") or "").startswith(PREFIX):
                attempt("cancel", lambda o=o: order.cancel_order(env, sym, o["order_id"]))
        for o in attempt("cancel TP/SL", lambda: order.get_open_algo_orders(env, sym)) or []:
            attempt("cancel TP/SL", lambda o=o: order.cancel_algo_order(env, sym, o["order_id"]))

    def between(label):
        """True = stop the run (code 5): the account is not flat before the next step."""
        left = between_steps(all_legs, lambda pid: say(f"{label}: flash close", raw("POST", FLASH_CLOSE,
                                                                                  {"positionId": pid})),
                             cancel_rest, lambda: time.sleep(2))
        if left:
            say("STOP", f"{label}: the account is not flat ({left}) — the next step would net against it")
            status["code"] = 5
            return True
        return False

    def _signal(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, _signal)
    try:
        if want("T1") or want("T2") or want("T3") or want("T4"):
            c1 = cid()
            t1 = attempt("T1 open long", lambda: order.place_market_order(env, sym, "long", capped(qty),
                                                                          client_order_id=c1))
            if t1:
                say("T1 raw detail", raw("GET", "/api/v1/futures/trade/get_order_detail", {"orderId": t1["order_id"]}))
            if want("T2") and t1:
                body = order.order_body(sym, "long", order.format_qty(env, sym, qty), False, mode)
                body.update({"orderType": "MARKET", "clientId": c1})
                # known fact (2026-11-29): Bitunix does NOT refuse a reused clientId — this fills a
                # second minimum under a new orderId; recorded, the lib never relies on the clientId
                say("T2 resend clientId (expected: filled again)", raw("POST", "/api/v1/futures/trade/place_order", body))
                time.sleep(1)
                t2_raw = legs()
                t2_lib = attempt("T2 get_positions", lambda: [p for p in acct.get_positions(env) if p["symbol"] == sym])
                say("T2 legs after (raw)", t2_raw)
                wrong = positions_disagree(t2_raw, t2_lib or [])
                if wrong:
                    say("STOP", f"T2: get_positions does not match the venue — {wrong}")
                    status["code"] = 5
                    return 5
            if want("T3") and t1:
                pid, held = order._leg(env, sym, "long")
                over = format(Decimal(str(held)) + Decimal(rules["step"]), "f")
                body = order.order_body(sym, "long", over, True, mode, pid)
                body.update({"orderType": "MARKET", "clientId": cid()})
                t3 = raw("POST", "/api/v1/futures/trade/place_order", body)
                say("T3 over-close", t3)
                code = reject_code(t3)
                if code:
                    # a refusal is the likeliest face of a wrong side table: written down, and T4 below
                    # must still end flat or the run stops
                    say("T3 refused", {"code": code, "note": "check against the side table before trusting a close"})
                time.sleep(1)
                after = legs()
                time.sleep(2)
                again = legs()
                say("T3 legs after (1 s, 3 s)", [after, again])
                wrong = t3_verdict(held, after) or t3_verdict(held, again)
                if wrong:
                    say("STOP", f"T3: {wrong} — the side table is wrong; everything is closed by positionId "
                                f"(flash close) and the run stops")
                    status["code"] = 4
                    return 4
            if want("T4"):
                held = float(order._held(env, sym, "long"))
                if held:
                    attempt("T4 close", lambda: order.close_position_partial(env, sym, "long", capped(held),
                                                                              client_order_id=cid()))
                after4 = settled_legs(legs, lambda: time.sleep(2))
                say("T4 legs after", after4)
                wrong = t4_verdict(after4)
                if wrong:
                    say("STOP", f"T4: {wrong} — everything is closed by positionId (flash close) and the run stops")
                    status["code"] = 4
                    return 4
        if between("before T5"):
            return status["code"]
        if want("T5"):
            attempt("T5 open short", lambda: order.place_market_order(env, sym, "short", capped(qty),
                                                                      client_order_id=cid()))
            time.sleep(1)
            t5_raw = legs()
            t5_lib = attempt("T5 get_positions", lambda: [p for p in acct.get_positions(env) if p["symbol"] == sym])
            say("T5 legs (raw)", t5_raw)
            wrong = positions_disagree(t5_raw, t5_lib or [])
            if wrong:
                say("STOP", f"T5: get_positions does not match the venue — {wrong}")
                status["code"] = 5
                return 5
            attempt("T5 close short", lambda: order.close_position_partial(env, sym, "short", capped(qty),
                                                                           client_order_id=cid()))
            say("T5 legs after", legs())
        if between("before T6"):
            return status["code"]
        if want("T6"):
            bbo = order.get_bbo(env, sym)
            say("T6 bbo", bbo)
            lo = attempt("T6 GTC far", lambda: order.place_limit_order(env, sym, "long", capped(qty), bbo["bid"] * 0.9,
                                                                       client_order_id=cid()))
            if lo:
                attempt("T6 open list", lambda: [o for o in order.get_open_orders(env, sym)
                                                 if o["order_id"] == lo["order_id"]])
                attempt("T6 get_order", lambda: order.get_order(env, sym, lo["order_id"]))
                attempt("T6 cancel", lambda: order.cancel_order(env, sym, lo["order_id"]))
                attempt("T6 get_order after", lambda: order.get_order(env, sym, lo["order_id"]))
                say("T6 cancel again raw", raw("POST", "/api/v1/futures/trade/cancel_orders",
                                               {"symbol": sym, "orderList": [{"orderId": lo["order_id"]}]}))
            po = attempt("T6 post-only far", lambda: order.place_limit_order(
                env, sym, "long", capped(qty), bbo["bid"] * 0.9, client_order_id=cid(), post_only=True))
            if po and po.get("order_id"):
                # read back twice and find it in the open orders: far from the book it must rest
                for wait in (0.5, 2):
                    time.sleep(wait)
                    attempt(f"T6 post-only far get_order (+{wait}s)", lambda: order.get_order(env, sym, po["order_id"]))
                rests = attempt("T6 post-only far in open orders", lambda: [
                    o for o in order.get_open_orders(env, sym) if o["order_id"] == po["order_id"]])
                if not rests:
                    say("T6 post-only far", "NOT resting in the open orders — a far post-only should rest")
                attempt("T6 cancel post-only", lambda: order.cancel_order(env, sym, po["order_id"]))
            cross = attempt("T6 post-only crossing", lambda: order.place_limit_order(
                env, sym, "long", capped(qty), bbo["ask"] * 1.002, client_order_id=cid(), post_only=True))
            if cross and cross.get("order_id"):
                for wait in (0.5, 2):
                    time.sleep(wait)
                    say(f"T6 crossing raw (+{wait}s)", raw("GET", "/api/v1/futures/trade/get_order_detail",
                                                          {"orderId": cross["order_id"]}))
        if between("before T9"):
            return status["code"]
        if want("T9"):
            # a remainder under minTradeVolume (the minimum OPENING amount): does Bitunix take its close?
            step = Decimal(rules["step"])
            if Decimal(str(qty)) <= step:
                say("T9", f"skipped: {sym}'s minimum {qty} is one step — no remainder under it can exist")
            else:
                attempt("T9 open min + step", lambda: order.place_market_order(
                    env, sym, "long", capped(float(Decimal(str(qty)) + step)), client_order_id=cid()))
                attempt("T9 close min", lambda: order.close_position_partial(env, sym, "long", capped(qty),
                                                                             client_order_id=cid()))
                say("T9 legs (the remainder)", legs())
                attempt("T9 close the remainder", lambda: order.close_position_partial(
                    env, sym, "long", float(step), client_order_id=cid()))
                say("T9 legs after", legs())
        if between("before T11"):
            return status["code"]
        if want("T11"):
            # one-way only: does a plain SELL (no reduceOnly) net the long away, then open a short?
            if mode != acct.ONE_WAY:
                say("T11", f"skipped: the account is {mode}; T11 runs on a one-way account")
            else:
                def step11(label, fn, want_legs):
                    attempt(label, fn)
                    time.sleep(1)
                    got = legs()
                    lib_rows = attempt(f"{label} get_positions",
                                       lambda: [p for p in acct.get_positions(env) if p["symbol"] == sym])
                    say(f"{label} legs (raw)", got)
                    return legs_match(got, want_legs) or positions_disagree(got, lib_rows or [])

                def sell_plain():
                    body = order.order_body(sym, "short", order.format_qty(env, sym, qty), False, mode)
                    body.update({"orderType": "MARKET", "clientId": cid()})
                    return raw("POST", "/api/v1/futures/trade/place_order", body)

                for label, fn, want_legs in (
                        ("T11 open long", lambda: order.place_market_order(env, sym, "long", capped(qty),
                                                                            client_order_id=cid()), {"LONG": qty}),
                        ("T11 plain SELL (expect flat)", sell_plain, {}),
                        ("T11 plain SELL again (expect a short)", sell_plain, {"SHORT": qty})):
                    wrong = step11(label, fn, want_legs)
                    if wrong:
                        say("STOP", f"{label}: {wrong}")
                        status["code"] = 4
                        return 4
        if between("before T12"):
            return status["code"]
        if want("T12"):
            # does a position TP/SL follow the position's size? (docs: it closes the whole position)
            attempt("T12 open long", lambda: order.place_market_order(env, sym, "long", capped(qty),
                                                                      client_order_id=cid()))
            m12 = order.get_mark_price(env, sym)
            attempt("T12 protect", lambda: order.place_protective_orders(env, sym, "long", sl_price=m12 * 0.8,
                                                                         tp_price=m12 * 1.2))
            before = (raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"symbol": sym}) or {}).get("body")
            attempt("T12 add to the long", lambda: order.place_market_order(env, sym, "long", capped(qty),
                                                                            client_order_id=cid()))
            time.sleep(1)
            after = (raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"symbol": sym}) or {}).get("body")
            say("T12 TP/SL (tpQty, slQty) before / after the add", attempt("T12 qty", lambda: {
                "before": tpsl_qty(before), "after": tpsl_qty(after), "legs": legs()}))
            # measured 2026-11-29: the quantity stays at the old size; the lib re-sizes on a re-place
            attempt("T12 re-protect after the add", lambda: order.place_protective_orders(
                env, sym, "long", sl_price=m12 * 0.8, tp_price=m12 * 1.2))
            again12 = (raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"symbol": sym}) or {}).get("body")
            say("T12 TP/SL after the re-place", attempt("T12 qty again", lambda: {
                "tpsl": tpsl_qty(again12), "legs": legs()}))
            held12 = float(order._held(env, sym, "long"))
            if held12:
                attempt("T12 close", lambda: order.close_position_partial(env, sym, "long", capped(held12),
                                                                          client_order_id=cid()))
        if between("before T13"):
            return status["code"]
        if want("T13"):
            # does a position TP/SL shrink when part of the position is closed? Recorded only: the
            # TP/SL is never triggered (no waiting for the price) and is cancelled by the cleanup
            two = float(Decimal(str(qty)) * 2)
            attempt("T13 open 2 × minimum", lambda: order.place_market_order(env, sym, "long", capped(two),
                                                                             client_order_id=cid()))
            m13 = order.get_mark_price(env, sym)
            attempt("T13 protect", lambda: order.place_protective_orders(env, sym, "long", sl_price=m13 * 0.8,
                                                                         tp_price=m13 * 1.2))
            b13 = (raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"symbol": sym}) or {}).get("body")
            attempt("T13 reduce-only close of one minimum", lambda: order.close_position_partial(
                env, sym, "long", capped(qty), client_order_id=cid()))
            time.sleep(1)
            a13 = (raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"symbol": sym}) or {}).get("body")
            say("T13 TP/SL (tpQty, slQty) before / after the partial close", attempt("T13 qty", lambda: {
                "before": tpsl_qty(b13), "after": tpsl_qty(a13), "legs": legs(),
                "verdict": tpsl_follows(tpsl_qty(a13), legs())}))
        if between("before T7"):
            return status["code"]
        if want("T7"):
            attempt("T7 open long", lambda: order.place_market_order(env, sym, "long", capped(qty),
                                                                     client_order_id=cid()))
            m = order.get_mark_price(env, sym)
            attempt("T7 protect", lambda: order.place_protective_orders(env, sym, "long", sl_price=m * 0.8,
                                                                        tp_price=m * 1.2))
            say("T7 raw TP/SL", raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"symbol": sym}))
            attempt("T7 close", lambda: order.close_position_partial(env, sym, "long",
                                                                     capped(float(order._held(env, sym, "long"))),
                                                                     client_order_id=cid()))
            time.sleep(2)
            say("T7 raw TP/SL after close", raw("GET", "/api/v1/futures/tpsl/get_pending_orders", {"symbol": sym}))
            attempt("T7 sweep", lambda: order.sweep_orphan_stops(env))
    except BaseException as e:  # noqa: B036 — a crash, Ctrl-C, SIGTERM / SIGHUP: written down, then cleanup
        say("CRASH", {"error": f"{type(e).__name__}: {e}"})
        if status["code"] == 0:
            status["code"] = CRASH_CODE
    finally:
        # the account was bare at the start: everything on the traded symbol is this run's
        try:
            left = flatten(legs, lambda pid: say("CLEANUP flash close", raw("POST", FLASH_CLOSE, {"positionId": pid})),
                           lambda: time.sleep(2))
            if left:
                say("CLEANUP", f"legs still open after {FLATTEN_TRIES} rounds: {left} — close them in the app")
        except Exception as e:
            say("CLEANUP", f"legs not closed: {e} — close them in the app")
        for o in attempt("CLEANUP open orders", lambda: order.get_open_orders(env, sym)) or []:
            if str(o.get("client_order_id") or "").startswith(PREFIX):
                attempt("CLEANUP cancel", lambda o=o: order.cancel_order(env, sym, o["order_id"]))
        for o in attempt("CLEANUP TP/SL", lambda: order.get_open_algo_orders(env, sym)) or []:
            attempt("CLEANUP cancel TP/SL", lambda o=o: order.cancel_algo_order(env, sym, o["order_id"]))
        state = {}
        for k, read in (("legs", lambda: settled_legs(legs, lambda: time.sleep(2))),
                        ("open", lambda: order.get_open_orders(env, sym)),
                        ("tpsl", lambda: order.get_open_algo_orders(env, sym))):
            try:
                state[k] = read()
            except Exception as e:
                state[k] = [f"unreadable: {e}"]  # not proof of flat: exit 5
        try:
            state["raw_all_symbols"] = raw_legs((raw("GET", POSITIONS, {"includeSubAccounts": False}) or {}).get("body"))
        except Exception as e:
            state["raw_all_symbols"] = [f"unreadable: {e}"]
        say("END", state)
        if status["code"] == 0:
            status["code"] = end_code(state)
        say("EXIT", status["code"])
    return status["code"]


if __name__ == "__main__":
    sys.exit(main())
