"""Live Bitunix execution styles (下單方式) and fund flows — a REAL account, run by hand. Not part of
tests/_run_all.py.

The acceptance run for venue-onboarding §3 下單方式 ①–④, Limit ⑤ (orphan orders) and 讀取 ⑥ (flows) on
Bitunix. The orders go through the production chain in a scratch workspace: runtime
command_listener._cmd_execution (the `execution` command the web's 下單設定 sends) → manager/
portfolio_config.json → lib.portfolio.reconcile with manager/reconciler.py's own _get_positions_guarded /
place_order / _symbol_threshold → lib.execute (the chase / TWAP threads) → lib.venue_wiring →
lib/order_bitunix. Not covered: the web page → api → machine hop before that command (the same for every
venue). Read-only by default; the order steps need BOTH --trade and --confirm <today, UTC>, refuse to
start unless the account is bare (no position, open order or TP/SL on any symbol — exit 3), print the
plan and wait for "y". The key must be bound to no running Blave machine: that machine's reconciler would
trade on the same account while this runs.

    cd <a blave-agent checkout>
    ~/Desktop/blave/blave-agent/.venv/bin/python tests/live_bitunix_exec_verify.py --env ~/bitunix.env   (plan only)
    ... --env ~/bitunix.env --trade --confirm <today, UTC> [--only C,T,B,O] [--tries 3] [--twap-min 2]
    ... --env ~/bitunix.env --flows [--days 30]                                          (read-only)

STEPS, BTCUSDT, each the smallest amount that takes the path (PLAN prints the USDT):
  C  chase, both legs: a long of CHASE from flat, then back to flat. Each leg: one manager/orders.jsonl
     entry with execution "chase", the strategy among its contributors, the leg's reduce_only; the
     account's position equals Blave's book; state/execution/kick touched; the next round sends nothing.
     Maker: some post-only order of the leg filled (read back by orderId). None did (the 45 s window ran
     out and the rest went at market) → NOT MEASURED and C runs again, up to --tries.
  T  TWAP, one round each way: TWAP in --twap-min minutes from flat, then back to flat. manager/twap/ has
     the expected number of slice rows, none with an error, one summary not aborted, the last slice about
     (N-1) × duration / N after the first; the orders.jsonl entry says twap:<m>m; position = book; kick;
     the next round sends nothing.
  B  below the minimum, on TWAP: B1 a target under the entry gate, from flat: two rounds, no order sent,
     no order error, no notice. B2 a target over the gate but too small for two slices: exactly one
     market order and no TWAP slice, at most two notices, then back to flat the same way. B3 a chase
     under Bitunix's minimum: not reachable on BTCUSDT when the minimum order is under the entry gate
     (it is: 0.0001 BTC ≈ 6 USDT < 10) — NOT MEASURED with that reason.
  O  killed mid-chase, then restarted, in a fresh workspace: two decoy limit buys 10 % under the bid with
     clientIds that are this script's and not Blave's (bxe<hex>, bxerc<17 digits>); a child process starts
     a chase and is killed (SIGKILL, its own pid) the moment a Blave order (clientId rc + 18 digits)
     rests. A second child does what manager/reconciler.py's __main__ does at start: venue_wiring.
     sweep_orphan_orders, then _startup_reap. Pass: no Blave order rests, both decoys still rest, the
     sweep counted ≥ 1. The Blave order gone before the kill (filled first) is NOT MEASURED and O runs
     again, up to --tries. HALT after the restart is recorded only (the reap trips it: a killed execution
     may have filled).
  Between steps every position on the account is flash-closed by positionId and the raw list must read
  flat twice, and this run's resting orders are cancelled.
FLOWS (--flows, read-only, no order): get_flows over --days, the raw deposit / withdrawal rows with no
type filter (an inside transfer may show there; get_flows must leave it out), the futures and spot
wallets. Then it waits while you make one spot ↔ futures transfer in the app and reads again: the two
wallets must move by the same amount the opposite way, get_flows must not change. Each flow row is
shown with the app's fields to compare; you answer y / n per row. No row in the window: NOT MEASURED.

SAFETY: only fapi / openapi.bitunix.com are reachable; the only non-GETs are the order POST, the cancel
and the flash close (EXEC_WRITES; --flows: the two history pages only); every order POST must carry a
clientId that is Blave's (rc + 18 digits) or this script's decoy prefix, and qty × mark ≤ MAX_ORDER_USDT;
opening MARKET orders sent since the account last read flat may not pass the cap (1.5 × the largest planned
position, PLAN prints it), and before any opening order what is held plus what rests plus it may not
either (a chase re-posts its limit as the book moves, so limits are judged by what they could fill into)
— all checked in the transport before anything is sent. The position is read every round
and every 5 s while an executor runs; over the cap the run stops straight into CLEANUP (exit 4).
Once the cleanup starts no order POST goes out at all (flash close and cancels only), HALT is set in the
workspace and the executor threads are waited for. Telegram and the events channel are cut (the
workspace's own BLAVE_AGENT_HOME / BASE); notices are written to the log. The workspace holds a 0600 copy
of the key and is deleted at the end. Key values never reach the console or the log. Any exception (a
crash, Ctrl-C, SIGTERM / SIGHUP) is written as CRASH, the cleanup and END still run; once the cleanup
starts, Ctrl-C / SIGTERM / SIGHUP are ignored until END. Asleep, offline or killed with -9 it leaves
positions and orders — check the app.

A step whose setup cannot be confirmed is NOT MEASURED, never guessed. EXIT 0 does not mean measured:
the RESULT line lists every NOT MEASURED.
Exit: 0 all as expected, 3 not started, 4 a check failed, 5 not flat at the end, 6 crash.
"""
import argparse
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import live_bitunix_verify as base  # noqa: E402  hosts, ALLOWED_WRITES, raw reads, flatten, env file

SYMBOL = "BTCUSDT"
STRATEGY = "bxexec_probe"
DECOY_PREFIX = "bxe"
OWN_CID = re.compile(r"rc\d{18}$")  # lib/guard.OWN_CID_RE (tests/check_bitunix_exec_live.py keeps them equal)
MAX_ORDER_USDT = 30.0
CHECK_FAILED = 4
FAKE_ENV = "BITUNIX_EXEC_FAKE_STATE"
FAKE_KEY_PREFIX = "offline-fake"
WS_MARKER = ".blave-bitunix-exec-scratch"
PENDING = "/api/v1/futures/trade/get_pending_orders"
PLACE = "/api/v1/futures/trade/place_order"
# the only non-GET paths the order steps send: the chain's orders and cancels, this script's flash close
EXEC_WRITES = {PLACE, "/api/v1/futures/trade/cancel_orders", base.FLASH_CLOSE}
# --flows: the two fund-history pages (reads Bitunix serves as POSTs), nothing else
FLOW_PAGES = {"/api/spot/v1/deposit/page", "/api/spot/v1/withdraw_transfer/page"}
RESEND_CID = re.compile(r"rc\d{18}r\d+$")  # lib/order_bitunix's resend id before fix/bitunix-resend-cid
TPSL_LIST = "/api/v1/futures/tpsl/get_pending_orders"


# ── pure judgements (tests/check_bitunix_exec_live.py feeds them every shape) ──

def order_refusal(path, body, mark_of):
    """Why the transport refuses this order POST, or None: a clientId that is neither Blave's nor a
    decoy, or qty × mark over MAX_ORDER_USDT."""
    if not path.endswith("/trade/place_order"):
        return None
    cid = str(body.get("clientId") or "")
    if RESEND_CID.search(cid):
        return (f"a resent order whose clientId {cid!r} the orphan sweep cannot see (this checkout's "
                f"lib/order_bitunix predates fix/bitunix-resend-cid) — not a chase failure")
    if not (OWN_CID.search(cid) or cid.startswith(DECOY_PREFIX)):
        return f"an order whose clientId {cid!r} is neither Blave's nor this script's"
    try:
        usdt = float(body["qty"]) * mark_of(str(body["symbol"]))
    except Exception as e:
        return f"its notional cannot be read ({e})"
    if usdt > MAX_ORDER_USDT:
        return f"{body['qty']} {body['symbol']} ≈ {usdt:.2f} USDT is over {MAX_ORDER_USDT}"
    return None


def opening(body):
    """An order that can add exposure: not reduce-only (one-way) and not a CLOSE (hedge)."""
    return not body.get("reduceOnly") and str(body.get("tradeSide") or "OPEN").upper() != "CLOSE"


def request_refusal(method, path, body, mark_of, orders_closed=False, read_only=False, opened=0.0, cap=None,
                    exposure=None):
    """Why the transport refuses this request, or None. For an opening order under a cap: opened = the
    MARKET opening notional sent since the account last read flat (they always fill, so the sum is a
    sum of exposure); exposure = what the account holds plus its resting opening orders right now (a
    callable, read only here). A post-only limit is not added to `opened`: the chase cancels and
    re-posts it as the book moves, and it adds exposure only once filled — which `exposure` reads."""
    if method == "GET":
        return None
    if read_only:
        return None if path in FLOW_PAGES else f"{method} {path}: --flows sends nothing but the two history pages"
    if path not in EXEC_WRITES:
        return f"{method} {path} is not one this script sends"
    if orders_closed and path == PLACE:
        return "the cleanup has started: no order goes out"
    why = order_refusal(path, body, mark_of)
    if why or path != PLACE or cap is None or not opening(body):
        return why
    usdt = float(body["qty"]) * mark_of(str(body["symbol"]))
    if str(body.get("orderType")).upper() == "MARKET" and opened + usdt > cap:
        return (f"opening {usdt:.2f} USDT more at market would make {opened + usdt:.2f} since the last flat, "
                f"over the cap {cap:.2f}")
    try:
        now = float(exposure()) if callable(exposure) else float(exposure or 0)
    except Exception as e:
        return f"the exposure before an opening order could not be read ({e})"
    if now + usdt > cap:
        return f"held + resting {now:.2f} USDT and {usdt:.2f} more is over the cap {cap:.2f}"
    return None


class ExposureStop(Exception):
    """The position read past the cap: the run goes straight to CLEANUP."""


def exposure_check(held_qty, mark, cap):
    usdt = abs(held_qty) * mark
    return None if usdt <= cap else f"the account holds {usdt:.2f} USDT notional, over the cap {cap:.2f}"


def plan_amounts(lot_usd, gate, min_slice, cap=MAX_ORDER_USDT):
    """{'chase', 'twap', 'b1', 'b2'} in USDT, or a str saying why the sizes do not fit the cap.
    chase: over the gate and two lots; twap: two slices of the venue's minimum slice and a bit; b1 half
    the gate; b2 over the gate, under two slices."""
    chase = round(max(1.2 * gate, 2 * lot_usd), 2)
    twap = round(2.1 * min_slice, 2)
    b2 = round(1.2 * gate, 2)
    if chase > cap or twap / 2 > cap or b2 > cap:
        return f"sizes over {cap} USDT an order (chase {chase}, TWAP slice {twap / 2}, below-min {b2})"
    if not (gate <= b2 < 2 * min_slice):
        return f"no below-minimum TWAP size: gate {gate}, two slices {2 * min_slice}"
    return {"chase": chase, "twap": twap, "b1": round(0.5 * gate, 2), "b2": b2}


def expected_slices(usd, duration_min, min_slice):
    """lib.execute.dispatch_order's slice count."""
    return int(min(duration_min, abs(usd) // min_slice))


def entry_check(entries, style, reduce_only):
    """One orders.jsonl entry for the leg, with that execution style, the strategy among its
    contributors, the reduce_only flag, a fill price, not failed. None = so."""
    if len(entries) != 1:
        return f"{len(entries)} orders.jsonl entries for the leg: {entries}"
    e = entries[0]
    leg = (e.get("legs") or [{}])[0]
    wrong = []
    if style is None:
        if e.get("execution") not in (None, "market"):
            wrong.append(f"execution {e.get('execution')!r}, expected market")
    elif e.get("execution") != style:
        wrong.append(f"execution {e.get('execution')!r}, expected {style!r}")
    if STRATEGY not in json.dumps(e.get("contributors")):
        wrong.append(f"contributors {e.get('contributors')}")
    if bool(leg.get("reduce_only")) != reduce_only:
        wrong.append(f"reduce_only {leg.get('reduce_only')}")
    if not float(leg.get("fill_price") or 0) > 0:
        wrong.append(f"no fill price {leg}")
    if e.get("failed"):
        wrong.append("marked failed (a residual left)")
    return "; ".join(wrong) or None


def book_check(held, book, step):
    """The account's net position equals Blave's book (within a tenth of a step)."""
    return None if abs(held - book) <= step / 10 else f"account {held} vs book {book}"


def maker_check(limit_rows):
    """limit_rows = the leg's post-only orders read back [(orderId, tradeQty)]. None = one filled."""
    if not limit_rows:
        return "NOT MEASURED: no post-only order went out"
    filled = sum(float(q or 0) for _, q in limit_rows)
    return None if filled > 0 else (f"NOT MEASURED: none of {len(limit_rows)} post-only orders filled — "
                                    f"the whole leg went at market after the window")


def twap_check(slices, summaries, n, duration_min):
    """The TWAP log rows written during the leg."""
    wrong = []
    if len(slices) != n or any(s.get("of_n") != n for s in slices):
        wrong.append(f"{len(slices)} slices (of_n {[s.get('of_n') for s in slices]}), expected {n}")
    errs = [s.get("error") for s in slices if s.get("error")]
    if errs:
        wrong.append(f"slice errors {errs}")
    if len(summaries) != 1 or summaries[0].get("aborted"):
        wrong.append(f"summaries {summaries}")
    if n > 1 and len(slices) == n and not errs:
        want = (n - 1) * duration_min * 60 / n
        span = float(slices[-1].get("elapsed_s") or 0) - float(slices[0].get("elapsed_s") or 0)
        if abs(span - want) > max(5.0, 0.25 * want):
            wrong.append(f"first to last slice {span:.1f} s, expected ~{want:.0f} s")
    return "; ".join(wrong) or None


def orphan_check(blave_left, decoys_before, decoys_after, swept):
    """After the restart: no Blave order rests, every decoy still does, the sweep counted one."""
    wrong = []
    if blave_left:
        wrong.append(f"Blave orders still resting {blave_left}")
    gone = sorted(set(decoys_before) - set(decoys_after))
    if gone:
        wrong.append(f"the sweep cancelled orders that are not Blave's {gone}")
    if not isinstance(swept, int) or swept < 1:
        wrong.append(f"the sweep reported {swept!r}")
    return "; ".join(wrong) or None


def wallet_move(before, after):
    """(futures Δ, spot USDT Δ, verdict): a transfer moves both the same amount the opposite way."""
    df = round(after["futures"] - before["futures"], 6)
    ds = round(after["spot_usdt"] - before["spot_usdt"], 6)
    if abs(df) < 1e-6 and abs(ds) < 1e-6:
        return df, ds, "NOT MEASURED: neither wallet moved"
    return df, ds, None if abs(df + ds) <= 0.01 else f"futures {df:+} and spot {ds:+} do not cancel out"


# ── the run ──────────────────────────────────────────────────────────────────

def _redactor(secrets):
    def red(s):
        for v in secrets:
            if v:
                s = s.replace(v, "***")
        return s
    return red


class Say:
    def __init__(self, log, red):
        self.log, self.red = log, red

    def __call__(self, tag, x):
        s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
        line = self.red(f"[{tag}] {s}")
        try:
            self.log.write(line + "\n")
            self.log.flush()
        except (OSError, ValueError):
            pass  # a full disk must not stop the cleanup
        try:
            print(line, flush=True)
        except (BrokenPipeError, OSError):
            pass


def make_workspace(env):
    ws = os.path.realpath(tempfile.mkdtemp(prefix="bitunix-exec-live-"))
    open(os.path.join(ws, WS_MARKER), "w").close()
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(os.path.join(ws, "manager"))
    shutil.copy2(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager", "reconciler.py"))
    for d in (f"strategies/{STRATEGY}", "state"):
        os.makedirs(os.path.join(ws, d))
    fd = os.open(os.path.join(ws, ".env"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"BITUNIX_API_KEY={env['BITUNIX_API_KEY']}\nBITUNIX_SECRET_KEY={env['BITUNIX_SECRET_KEY']}\n")
    return ws


def remove_workspace(ws):
    if ws and os.path.isfile(os.path.join(ws, WS_MARKER)):
        shutil.rmtree(ws, ignore_errors=True)


def fake_mode(env):
    """The offline fake (tests/bitunix_fake.py) when FAKE_ENV names its state file — only with a fake key,
    and a fake key never reaches the real exchange."""
    path = os.environ.get(FAKE_ENV)
    is_fake_key = str(env.get("BITUNIX_API_KEY", "")).startswith(FAKE_KEY_PREFIX)
    if path and not is_fake_key:
        sys.exit(f"{FAKE_ENV} is set but the key is a real one — unset it for a real run")
    if is_fake_key and not path:
        sys.exit("an offline-fake key without the fake exchange — this is not a real key")
    if path:
        import bitunix_fake
        bitunix_fake.install(path)
    return path


class Chain:
    """The scratch workspace's modules, loaded the way a machine loads them, with the transport gate."""

    def __init__(self, ws, env, say, record=None):
        self.ws, self.env, self.say = ws, env, say
        for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
            os.environ[k] = ws  # Telegram config, the events channel and the runtime all resolve inside it
        os.chdir(ws)
        sys.path.insert(0, ws)
        import requests
        self.gate = {"orders_closed": False, "read_only": False, "opened": 0.0, "cap": None}
        self.watch = None  # called every round and while an executor runs: raises ExposureStop
        self.sent = record if record is not None else []
        real_send = requests.adapters.HTTPAdapter.send
        chain = self

        def guarded_send(adapter, req, **kw):
            u = urlsplit(req.url)
            if u.hostname not in base.ALLOWED_HOSTS:
                raise RuntimeError(f"refused: request to {u.hostname}")
            body = json.loads(req.body or b"{}") if req.method != "GET" else {}
            g = chain.gate
            why = request_refusal(req.method, u.path, body, chain.mark, g["orders_closed"], g["read_only"],
                                  g["opened"], g["cap"], chain.exposure_now)
            if why:
                raise RuntimeError(f"refused before sending: {why}")
            if u.path == PLACE and opening(body) and str(body.get("orderType")).upper() == "MARKET":
                g["opened"] += float(body["qty"]) * chain.mark(str(body["symbol"]))
            r = real_send(adapter, req, **kw)
            if req.method != "GET":
                try:
                    reply = r.json()
                except ValueError:
                    reply = {"http": r.status_code}
                chain.sent.append({"t": time.time(), "path": u.path, "body": body, "reply": reply})
            return r
        requests.adapters.HTTPAdapter.send = guarded_send
        from lib import account_bitunix, execute, guard, order_bitunix, portfolio, venue_wiring
        for m in (account_bitunix, order_bitunix, execute, portfolio, venue_wiring, guard):
            if not os.path.realpath(m.__file__).startswith(ws + os.sep):
                raise RuntimeError(f"{m.__name__} loaded from {m.__file__}, not the scratch workspace")
        self.acct, self.order, self.ex, self.pf, self.vw, self.guard = (
            account_bitunix, order_bitunix, execute, portfolio, venue_wiring, guard)
        if os.environ.get(FAKE_ENV):
            import bitunix_fake
            bitunix_fake.speed_up(execute)
        self.notes = []

        def note(msg):
            self.notes.append((time.time(), str(msg)))
            say("notice", str(msg))
        execute._notify_fn = note
        portfolio._notify_best_effort = note
        import importlib
        self.rec = importlib.import_module("manager.reconciler")
        self.rec._raw_send = note
        if hasattr(self.rec, "_tg_deliver"):
            self.rec.send_telegram = self.rec._tg_deliver
        self.note = note

    def mark(self, sym):
        return float(self.order.get_mark_price(self.env, sym))

    def exposure_now(self):
        """USDT notional held on SYMBOL (both legs, gross) plus its resting opening orders, read raw now."""
        legs = base.raw_legs(self.acct.send(self.env, "GET", base.POSITIONS,
                                            {"symbol": SYMBOL, "includeSubAccounts": False}).json())
        rows = base.raw_list(self.acct.send(self.env, "GET", PENDING, {"symbol": SYMBOL, "limit": 100}).json(),
                             "orderList")
        resting = sum(float(r.get("qty") or 0) * float(r.get("price") or 0) for r in rows if opening(r))
        return sum(abs(float(q)) for _, q, _ in legs) * self.mark(SYMBOL) + resting

    def command_listener(self):
        sys.path.append(os.path.join(ROOT, "runtime"))
        import command_listener as cl
        if os.path.realpath(cl.WORKSPACE) != self.ws:
            raise RuntimeError(f"command_listener points at {cl.WORKSPACE}")
        return cl

    def set_execution(self, spec):
        return self.command_listener()._cmd_execution({"execution_default": spec})

    def set_target(self, usd, amount):
        """The strategy's target: long `usd` (> 0), short (< 0) or flat (0, sized `amount` like a signal off)."""
        path = "manager/portfolio_config.json"
        try:
            cfg = json.load(open(path))
        except (OSError, ValueError):
            cfg = {}
        cfg["amounts"] = {STRATEGY: abs(usd) if usd else amount}
        cfg["exchanges"] = {STRATEGY: "bitunix"}
        with open(path + ".tmp", "w") as f:
            json.dump(cfg, f, indent=2)
        os.replace(path + ".tmp", path)
        self.ex.save_state(STRATEGY, {"symbol": SYMBOL, "position": 0 if not usd else (1 if usd > 0 else -1),
                                      "market": "swap", "updated_at": int(time.time())})
        self.rec._min_order_gate.clear()

    def one_round(self):
        try:
            return self.pf.reconcile(get_positions_fn=self.rec._get_positions_guarded,
                                     place_order_fn=self.rec.place_order, threshold=self.rec._symbol_threshold,
                                     send_telegram_fn=self.note) or []
        except self.rec.ReadSkipped as e:
            self.say("round skipped", str(e))
            return []

    def running(self):
        return [k for k, r in self.ex._inflight.items() if r["thread"].is_alive()]

    def wait_executors(self, timeout):
        deadline, seen = time.time() + timeout, 0.0
        while self.running() and time.time() < deadline:
            time.sleep(0.5)
            if self.watch and time.time() - seen >= 5:
                seen = time.time()
                self.watch()
        return not self.running()

    def order_posts(self):
        return [s for s in self.sent if s["path"].endswith("/trade/place_order")]

    def settle(self, timeout, max_rounds=5):
        """Rounds until one sends nothing and starts nothing (the reconciler's force_next / kick loop).
        Returns (rounds run, the last round's order POSTs — 0 = converged, or None when an executor
        outlived `timeout`)."""
        last = None
        for i in range(max_rounds):
            posts, logged = len(self.order_posts()), len(orders_log())
            got = self.one_round()
            if self.watch:
                self.watch()
            started = bool(self.running())
            if not self.wait_executors(timeout):
                return i + 1, None
            last = len(self.order_posts()) - posts
            if not got and not started and not last and len(orders_log()) == logged:
                return i + 1, 0
        return max_rounds, last


def orders_log():
    try:
        return [json.loads(x) for x in open("manager/orders.jsonl") if x.strip()]
    except OSError:
        return []


def order_errors():
    try:
        return json.load(open("manager/order_errors.json"))
    except (OSError, ValueError):
        return []


def twap_rows(key, since_iso):
    try:
        rows = [json.loads(x) for x in open(f"manager/twap/{key}.jsonl") if x.strip()]
    except OSError:
        rows = []
    rows = [r for r in rows if str(r.get("ts")) >= since_iso]
    return [r for r in rows if r.get("type") == "slice"], [r for r in rows if r.get("type") == "summary"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--trade", action="store_true")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--log", default="")
    ap.add_argument("--only", default="", help="C, T, B, O, comma-separated: skip the rest")
    ap.add_argument("--tries", type=int, default=3, help="C and O: tries when the setup is NOT MEASURED (1-5)")
    ap.add_argument("--twap-min", type=int, default=2, help="T: TWAP duration, minutes (2-5: one minute is one slice, i.e. a market order)")
    ap.add_argument("--flows", action="store_true", help="read-only: get_flows and the wallets around a transfer")
    ap.add_argument("--days", type=int, default=30, help="--flows: days back (1-89)")
    ap.add_argument("--internal", default="", help=argparse.SUPPRESS)
    ap.add_argument("--workspace", default="", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.internal:
        return child_main(a)
    a.only = {x.strip().upper() for x in a.only.split(",") if x.strip()}
    if a.only - {"C", "T", "B", "O"} or not (1 <= a.tries <= 5 and 2 <= a.twap_min <= 5 and 1 <= a.days <= 89):
        sys.exit("--only takes C, T, B, O; --tries 1-5; --twap-min 2-5; --days 1-89")
    env_path = os.path.abspath(a.env)
    env = base.load_env(env_path)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if a.trade and a.confirm != today:
        sys.exit(f"--trade needs --confirm {today} (today, UTC) — and Wei's go-ahead")
    if a.trade and a.flows:
        sys.exit("--flows is read-only: run it without --trade")
    for k in [k for k in os.environ if k.endswith(("_API_KEY", "_SECRET_KEY", "_API_SECRET", "_PASSPHRASE"))]:
        sys.exit(f"{k} is set in this shell — open a clean one (the workspace reads only its own .env)")
    fake = fake_mode(env)
    kind = "flows" if a.flows else "exec"
    log_path = os.path.abspath(a.log or os.path.expanduser(
        f"~/bitunix-{kind}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"))
    log = open(log_path, "a", encoding="utf-8")
    red = _redactor((env["BITUNIX_API_KEY"], env["BITUNIX_SECRET_KEY"]))
    say = Say(log, red)
    print(f"log: {log_path}", flush=True)
    if fake:
        say("OFFLINE", "fake exchange (tests/bitunix_fake.py): nothing below is a measurement")
    handler = logging.StreamHandler(log)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    handler.addFilter(lambda r: setattr(r, "msg", red(r.getMessage())) or setattr(r, "args", ()) or True)
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    state = {"exit": False, "ws": None}
    try:
        code = (_flows if a.flows else _run)(a, env, env_path, say, state)
    except BaseException as e:  # noqa: B036 — before any order: written down, EXIT still printed
        say("CRASH", {"error": f"{type(e).__name__}: {e}"})
        code = base.CRASH_CODE
    finally:
        remove_workspace(state["ws"])
    if not state["exit"]:
        say("EXIT", code)
    return code


def _preflight(ch, say):
    """(rules, mark, plan dict) or an int exit code."""
    env, acct, order, raw = ch.env, ch.acct, ch.order, raw_reader(ch)
    mode = acct.position_mode(env)
    say("X0 mode", {"mode": mode, "raw": raw("GET", "/api/v1/futures/account/position_mode")})
    try:
        busy = base.not_bare(raw("GET", base.POSITIONS, {"includeSubAccounts": False}).get("body"),
                             raw("GET", PENDING, {"limit": 100}).get("body"),
                             raw("GET", TPSL_LIST, {"limit": 100}).get("body"))
    except Exception as e:
        busy = {"unreadable": str(e)}
    if busy:
        say("STOP", {"account not bare (raw, every symbol)": busy})
        return 3
    rules = order.get_contract_rules(env, SYMBOL)
    mark = ch.mark(SYMBOL)
    lot_usd = rules["min_qty"] * mark
    gate = float(ch.rec._symbol_threshold(SYMBOL))
    min_slice = float(ch.ex._venue_min_slice_usd(SYMBOL))
    sizes = plan_amounts(lot_usd, gate, min_slice)
    lev_reply = raw("GET", "/api/v1/futures/account/get_leverage_margin_mode", {"symbol": SYMBOL, "marginCoin": "USDT"})
    data = (lev_reply.get("body") or {}).get("data") or {}
    if isinstance(data, list):
        data = data[0] if data else {}
    leverage = base.plan_leverage(data)
    margin_mode = str(data.get("marginMode") or "").upper() or "UNREAD"
    available = acct.account_row(env).get("available")
    say("X0 rules", {"symbol": SYMBOL, "min_qty": rules["min_qty"], "mark": mark, "lot_usd": round(lot_usd, 2),
                     "entry_gate": gate, "min_slice": min_slice, "margin_mode": margin_mode, "leverage": leverage,
                     "available": available})
    if isinstance(sizes, str):
        say("STOP", sizes)
        return 3
    if margin_mode not in ("CROSS", "ISOLATION"):
        say("STOP", f"the margin mode of {SYMBOL} could not be read ({margin_mode}) — the worst case is unknown")
        return 3
    why = base.margin_check(sizes["twap"], leverage, available, legs_at_once=2)
    if why:
        say("STOP", why)
        return 3
    return rules, mark, sizes, margin_mode, leverage, available


def raw_reader(ch):
    def raw(method, path, params=None, host=None):
        try:
            r = ch.acct.send(ch.env, method, path, params or {}, **({"host": host} if host else {}))
            return {"http": r.status_code, "body": r.json()}
        except Exception as e:
            return {"error": str(e), "body": None}
    return raw


def _run(a, env, env_path, say, state):
    ws = state["ws"] = make_workspace(env)
    ch = Chain(ws, env, say)
    raw = raw_reader(ch)
    pre = _preflight(ch, say)
    if isinstance(pre, int):
        return pre
    rules, mark, sizes, margin_mode, leverage, available = pre
    steps = sorted(a.only) if a.only else ["C", "T", "B", "O"]
    volume = (2 * sizes["chase"] * a.tries * ("C" in steps) + 2 * sizes["twap"] * ("T" in steps)
              + 2 * sizes["b2"] * ("B" in steps) + 2 * sizes["chase"] * a.tries * ("O" in steps))
    lot_usd = rules["min_qty"] * mark
    biggest = max(sizes["twap"] if "T" in steps else 0, sizes["chase"] + (2 * lot_usd if "O" in steps else 0),
                  sizes["b2"])
    cap = round(1.5 * biggest, 2)
    ch.gate["cap"] = cap
    say("PLAN", {"symbol": SYMBOL, "steps": steps, "usdt": sizes, "twap_min": a.twap_min, "tries": a.tries,
                 "workspace": ws,
                 "bound": (f"enforced: ≤ {MAX_ORDER_USDT} USDT an order; ≤ {cap} USDT of opening market orders sent "
                           f"since the account last read flat, and before every opening order held + resting + it "
                           f"≤ {cap} (refused in the transport past either); the position is read every "
                           f"round and every 5 s while an executor runs — over {cap} USDT notional stops the run into "
                           f"CLEANUP. Planned: the largest position ≈ {biggest:.2f} USDT (O counts its two decoys)"),
                 "fees_and_slippage": f"~{volume * 0.001:.2f} USDT at most (≈ {volume:.0f} USDT traded × 0.1 %)",
                 "worst_case": (f"CROSS margin: what can be held is ≤ {cap} USDT notional (enforced above); a 10 % BTC "
                                f"move against it costs ≤ {cap / 10:.2f} USDT. A liquidation, which needs a move of "
                                f"~{100 / float(leverage):.0f} % at {leverage}× while this runs, takes from the whole "
                                f"futures wallet (~{available} USDT), not only this position"
                                if margin_mode == "CROSS" else
                                f"ISOLATED margin: ≤ {cap / float(leverage):.2f} USDT of margin at {leverage}× for ≤ {cap} "
                                f"USDT held; a 10 % move costs ≤ {cap / 10:.2f} USDT"),
                 "decoys": "O rests two minimum limit buys 10 % under the bid; a 10 % drop fills them (cleanup closes)",
                 "time": f"~{6 + 2 * a.twap_min + 2 * a.tries} min",
                 "note": "the key must be bound to no running Blave machine"})
    if not a.trade:
        return 0
    if input("type y to place real orders: ").strip() != "y":
        return 0

    status = {"code": 0}
    unmeasured = []

    def verdict(tag, wrong, detail=None):
        say(tag, {"ok": wrong is None, "detail": detail} if wrong is None else {"ok": False, "why": wrong,
                                                                                  "detail": detail})
        if wrong is None:
            return True
        if "NOT MEASURED" in wrong:
            unmeasured.append(f"{tag}: {wrong}")
        else:
            status["code"] = CHECK_FAILED
            say("NOT AS EXPECTED", f"{tag}: {wrong}")
        return False

    def all_legs():
        return base.raw_legs(raw("GET", base.POSITIONS, {"includeSubAccounts": False}).get("body"))

    def net_held():
        legs = base.settled_legs(lambda: base.raw_legs(raw("GET", base.POSITIONS, {"symbol": SYMBOL,
                                                                                     "includeSubAccounts": False})
                                                       .get("body")), lambda: time.sleep(2))
        return sum(float(q) * (1 if base.norm_side(s) == "LONG" else -1) for s, q, _ in legs)

    def book_qty():
        return float((ch.pf.ledger_book("bitunix").get(SYMBOL) or {}).get("qty") or 0)

    def cancel_own():
        try:
            rows = base.raw_list(raw("GET", PENDING, {"symbol": SYMBOL, "limit": 100}).get("body"), "orderList")
        except RuntimeError as e:
            say("cancel own orders", f"unreadable: {e}")
            return
        for r in rows:
            cid = str(r.get("clientId") or "")
            if OWN_CID.search(cid) or cid.startswith(DECOY_PREFIX):
                say("cancel", raw("POST", "/api/v1/futures/trade/cancel_orders",
                                  {"symbol": SYMBOL, "orderList": [{"orderId": str(r.get("orderId"))}]}))

    def flash(pid):
        say("flash close", raw("POST", base.FLASH_CLOSE, {"positionId": pid}))

    def clean(label):
        left = base.between_steps(all_legs, flash, cancel_own, lambda: time.sleep(2))
        if left:
            say("STOP", f"{label}: the account is not flat ({left})")
            status["code"] = 5
        else:
            ch.gate["opened"] = 0.0  # read flat twice: the opening budget starts again
        return not left

    def watch():
        try:
            held = net_held()
        except Exception as e:
            raise ExposureStop(f"the position could not be read ({e})")
        why = exposure_check(held, ch.mark(SYMBOL), cap)
        if why:
            raise ExposureStop(why)

    def leg(tag, usd, reduce_only, style, timeout):
        """One target change through the chain; the checks every style shares. Returns the new entries."""
        logged, posts0, t0 = len(orders_log()), len(ch.order_posts()), time.time()
        ch.set_target(usd, sizes["chase"])
        rounds, last = ch.settle(timeout)
        entries = [e for e in orders_log()[logged:] if e.get("symbol") == SYMBOL]
        verdict(f"{tag} entry", entry_check(entries, style, reduce_only), entries)
        held, book = net_held(), book_qty()
        verdict(f"{tag} position = book", book_check(held, book, float(rules["step"])), {"held": held, "book": book})
        try:
            kicked = os.path.getmtime("state/execution/kick") >= t0 - 1
        except OSError:
            kicked = False
        if style is not None:
            verdict(f"{tag} kick", None if kicked else "state/execution/kick not touched")
        verdict(f"{tag} converged", None if last == 0 else
                (f"an executor still ran after {timeout} s" if last is None else f"the last round sent {last} orders"),
                {"rounds": rounds, "order_posts": len(ch.order_posts()) - posts0})
        return entries, posts0

    def post_only_rows(posts0):
        rows = []
        for s in ch.order_posts()[posts0:]:
            if s["body"].get("effect") != "POST_ONLY":
                continue
            oid = ((s["reply"] or {}).get("data") or {}).get("orderId")
            d = raw("GET", "/api/v1/futures/trade/get_order_detail", {"orderId": oid}).get("body") or {}
            rows.append((oid, (d.get("data") or {}).get("tradeQty")))
        return rows

    def step_c():
        ch.set_execution({"type": "chase"})
        for t in range(1, a.tries + 1):
            if not clean(f"before C try {t}"):
                return
            makers = []
            for tag, usd, red_ in ((f"C{t} entry", sizes["chase"], False), (f"C{t} exit", 0, True)):
                _, posts0 = leg(tag, usd, red_, "chase", 45 + 120)
                rows = post_only_rows(posts0)
                m = maker_check(rows)
                say(f"{tag} maker", {"post_only": rows, "result": m or "MAKER FILL MEASURED"})
                makers.append(m)
            if not any(makers):
                return
            say("C", f"try {t}: a leg had no maker fill — {'again' if t < a.tries else 'no tries left'}")
        for m in makers:
            if m:
                unmeasured.append(f"C maker: {m}")

    def step_t():
        if not clean("before T"):
            return
        ch.set_execution({"type": "twap", "duration_min": a.twap_min})
        min_slice = float(ch.ex._venue_min_slice_usd(SYMBOL))
        for tag, usd, red_, key in (("T entry", sizes["twap"], False, "btcusdt_long"),
                                    ("T exit", 0, True, "btcusdt_short")):
            since = datetime.now(timezone.utc).isoformat()
            entries, _ = leg(tag, usd, red_, f"twap:{a.twap_min}m", a.twap_min * 60 + 120)
            diff = abs(float(entries[0].get("signed_diff") or 0)) if len(entries) == 1 else abs(usd)
            n = expected_slices(diff, a.twap_min, min_slice)
            slices, summaries = twap_rows(key, since)
            ran = a.twap_min
            if os.environ.get(FAKE_ENV):  # the fake runs TWAP on a shorter clock
                ran = float((summaries[0] if summaries else {}).get("duration_min") or a.twap_min)
            verdict(f"{tag} slices", twap_check(slices, summaries, n, ran),
                    {"expected": n, "slices": slices, "summary": summaries})

    def step_b():
        if not clean("before B"):
            return
        ch.set_execution({"type": "twap", "duration_min": a.twap_min})
        posts0, errs0, notes0 = len(ch.order_posts()), len(order_errors()), len(ch.notes)
        ch.set_target(sizes["b1"], sizes["b1"])
        for _ in range(2):
            ch.one_round()
            ch.wait_executors(30)
        sent, errs, notes = len(ch.order_posts()) - posts0, len(order_errors()) - errs0, len(ch.notes) - notes0
        verdict("B1 under the gate: nothing", None if not (sent or errs or notes) and abs(net_held()) == 0 else
                f"{sent} orders, {errs} order errors, {notes} notices, held {net_held()}",
                {"target": sizes["b1"]})
        for tag, usd, red_, key in (("B2 entry", sizes["b2"], False, "btcusdt_long"),
                                    ("B2 exit", 0, True, "btcusdt_short")):
            since = datetime.now(timezone.utc).isoformat()
            notes0 = len(ch.notes)
            _, posts0 = leg(tag, usd, red_, None, 60)
            posts = ch.order_posts()[posts0:]
            slices, _ = twap_rows(key, since)
            types = [p["body"].get("orderType") for p in posts]
            verdict(f"{tag} one market order, no slices",
                    None if types == ["MARKET"] and not slices and len(ch.notes) - notes0 <= 2 else
                    f"orders {types}, {len(slices)} TWAP slices, {len(ch.notes) - notes0} notices",
                    {"target": usd})
        lot_usd = rules["min_qty"] * ch.mark(SYMBOL)
        gate = float(ch.rec._symbol_threshold(SYMBOL))
        unmeasured.append("B3 chase under the minimum: " + (
            f"NOT MEASURED: not reachable — the minimum order ({lot_usd:.2f} USDT) is under the entry gate ({gate})"
            if lot_usd < gate else "NOT MEASURED: this script does not set it up"))
        say("B3", unmeasured[-1])

    def step_o():
        for t in range(1, a.tries + 1):
            if not clean(f"before O try {t}"):
                return
            out = orphan_try(t)
            if out == "done":
                earlier = [x for x in unmeasured if x.startswith("O") and not x.startswith(f"O{t}")]
                for x in earlier:
                    unmeasured.remove(x)
                if earlier:
                    say("O", f"measured on try {t}; tries before it were not: {earlier}")
            if out != "again":
                return
        unmeasured.append(f"O: NOT MEASURED in {a.tries} tries (the Blave order never rested at the kill)")

    def orphan_try(t):
        tag = f"O{t}"
        bid = ch.order.get_bbo(env, SYMBOL)["bid"]
        cids = [DECOY_PREFIX + uuid.uuid4().hex[:20], DECOY_PREFIX + "rc" + str(time.time_ns())[-17:]]
        decoys = {}
        for cid in cids:
            got = None
            try:
                got = ch.order.place_limit_order(env, SYMBOL, "long", rules["min_qty"], bid * 0.9,
                                                 client_order_id=cid, post_only=True)
            except Exception as e:
                say(f"{tag} decoy", {"cid": cid, "error": str(e)})
            if isinstance(got, dict) and got.get("status") == "open":
                decoys[got["order_id"]] = cid
        resting = pending_ids()
        say(f"{tag} decoys", {"placed": decoys, "resting": resting})
        if set(decoys) - set(resting) or len(decoys) != 2:
            unmeasured.append(f"{tag}: NOT MEASURED: the two decoys are not both resting")
            return "stop"
        ws2 = make_workspace(env)
        try:
            return orphan_kill_restart(tag, ws2, decoys)
        finally:
            remove_workspace(ws2)

    def pending_ids():
        try:
            rows = base.raw_list(raw("GET", PENDING, {"symbol": SYMBOL, "limit": 100}).get("body"), "orderList")
        except RuntimeError:
            return None
        return {str(r.get("orderId")): str(r.get("clientId") or "") for r in rows}

    def blave_resting():
        ids = pending_ids()
        return None if ids is None else {o: c for o, c in ids.items() if OWN_CID.search(c)}

    def child(action, ws2):
        cmd = [sys.executable, os.path.abspath(__file__), "--internal", action, "--workspace", ws2, "--env", env_path]
        out = open(os.path.join(ws2, f"{action}.out"), "w")
        p = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, cwd=ws2,
                             env=dict(os.environ, BX_CHASE_USD=str(sizes["chase"]), BX_CAP=str(cap)))
        return p, out

    def child_result(ws2, action):
        try:
            text = open(os.path.join(ws2, f"{action}.out"), encoding="utf-8").read()
        except OSError:
            text = ""
        logging.info(f"[child {action}]\n{text[-6000:]}")
        lines = [x for x in text.splitlines() if x.startswith("RESULT ")]
        return json.loads(lines[-1][7:]) if lines else {"error": f"no RESULT from {action}: {text[-300:]}"}

    def orphan_kill_restart(tag, ws2, decoys):
        p, out = child("orphan", ws2)
        seen, deadline = None, time.time() + 60
        try:
            while time.time() < deadline and p.poll() is None:
                ids = blave_resting()
                if ids:
                    seen = ids
                    os.kill(p.pid, signal.SIGKILL)
                    break
                time.sleep(0.3)
        finally:
            if p.poll() is None and not seen:
                os.kill(p.pid, signal.SIGKILL)
            p.wait(timeout=30)
            out.close()
        say(f"{tag} child", {"killed_with_resting": seen, "exit": p.returncode, "result": child_result(ws2, "orphan")})
        if not seen:
            unmeasured.append(f"{tag}: NOT MEASURED: no Blave order rested within 60 s")
            return "again"
        still = []
        for _ in range(2):
            time.sleep(2)
            still.append(blave_resting() or {})
        say(f"{tag} after the kill", {"blave_resting": still})
        if any(set(seen) - set(s) for s in still):
            say(f"{tag}", "NOT MEASURED this try: the Blave order did not stay resting after the kill (filled first?)")
            return "again"
        p2, out2 = child("restart", ws2)
        try:
            p2.wait(timeout=180)
        finally:
            if p2.poll() is None:  # a timeout, Ctrl-C or SIGTERM here: the restart child goes too
                os.kill(p2.pid, signal.SIGKILL)
                p2.wait(timeout=30)
            out2.close()
        res = child_result(ws2, "restart")
        after = []
        for _ in range(2):
            time.sleep(2)
            after.append(pending_ids())
        if any(x is None for x in after):
            verdict(f"{tag} restart swept only Blave's", "NOT MEASURED: the open orders could not be read", res)
            return "stop"
        blave_left = sorted({o for x in after for o, c in x.items() if OWN_CID.search(c)})
        decoys_after = [o for o in decoys if all(o in x for x in after)]
        verdict(f"{tag} restart swept only Blave's", orphan_check(blave_left, list(decoys), decoys_after,
                                                                 res.get("swept")),
                {"restart": res, "orphan": seen, "decoys": decoys, "open_after": after})
        say(f"{tag} HALT after the restart (recorded)", {"halted": res.get("halted"), "halt": res.get("halt")})
        return "done"

    def _signal(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, _signal)
    try:
        ch.watch = watch
        ch.set_target(0, sizes["chase"])
        ch.one_round()  # the book's baseline: the account is bare, Blave owns nothing
        for s, fn in (("C", step_c), ("T", step_t), ("B", step_b), ("O", step_o)):
            if s in steps and status["code"] != 5:
                fn()
    except ExposureStop as e:
        say("STOP", f"exposure: {e} — straight to CLEANUP")
        say("NOT AS EXPECTED", f"exposure: {e}")
        status["code"] = CHECK_FAILED
    except BaseException as e:  # noqa: B036 — a crash, Ctrl-C, SIGTERM / SIGHUP: written down, then cleanup
        say("CRASH", {"error": f"{type(e).__name__}: {e}"})
        if status["code"] == 0:
            status["code"] = base.CRASH_CODE
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", None)):
            if sig is not None:
                signal.signal(sig, signal.SIG_IGN)
        say("CLEANUP", "running — Ctrl-C is ignored until END; no order goes out from here")
        ch.gate["orders_closed"] = True
        ch.watch = None
        try:
            ch.guard.trip_halt("live_bitunix_exec_verify cleanup", "live-test")
        except Exception as e:
            say("CLEANUP", f"HALT not set: {e}")
        for r in list(ch.ex._inflight.values()):
            r["stop"].set()
        if not ch.wait_executors(90):
            say("CLEANUP", f"executor threads still alive: {ch.running()}")

        def flat():
            try:
                left = base.flatten(all_legs, flash, lambda: time.sleep(2))
                if left:
                    say("CLEANUP", f"legs still open after {base.FLATTEN_TRIES} rounds: {left} — close them in the app")
            except Exception as e:
                say("CLEANUP", f"legs not closed: {e} — close them in the app")
        flat()
        cancel_own()
        flat()
        end = {}
        for k, read in (("legs", lambda: base.settled_legs(all_legs, lambda: time.sleep(2))),
                        ("open", lambda: base.raw_list(raw("GET", PENDING, {"limit": 100}).get("body"), "orderList")),
                        ("tpsl", lambda: base.raw_list(raw("GET", TPSL_LIST, {"limit": 100}).get("body"), "orderList"))):
            try:
                end[k] = read()
            except Exception as e:
                end[k] = [f"unreadable: {e}"]
        say("END", end)
        if base.end_code(end):
            status["code"] = 5
        say("RESULT", {"not_measured": unmeasured})
        say("REMINDER", "if this machine slept, went offline or the process was killed, a position or an order may "
                        "be left — check the Bitunix app: no position, no order, no TP/SL (App 確認沒有部位、掛單、停損停利)")
        say("EXIT", status["code"])
        state["exit"] = True
    return status["code"]


# ── children (O): a chase that gets killed, and the restart ──────────────────

def child_main(a):
    ws = os.path.realpath(a.workspace)
    if not os.path.isfile(os.path.join(ws, WS_MARKER)):
        print("RESULT " + json.dumps({"error": "not a scratch workspace of this script"}))
        return 2
    env = base.load_env(os.path.join(ws, ".env"))
    red = _redactor((env["BITUNIX_API_KEY"], env["BITUNIX_SECRET_KEY"]))
    fake_mode(env)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, force=True,
                        format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger().addFilter(lambda r: setattr(r, "msg", red(r.getMessage())) or setattr(r, "args", ()) or True)

    def say(tag, x):
        print(red(f"[{tag}] {x}"), flush=True)

    ch = Chain(ws, env, say)
    ch.gate["cap"] = float(os.environ.get("BX_CAP") or 0) or None
    if ch.gate["cap"] is None:
        print("RESULT " + json.dumps({"error": "no BX_CAP from the parent"}))
        return 2
    if a.internal == "orphan":
        usd = float(os.environ.get("BX_CHASE_USD") or 0)
        ch.set_execution({"type": "chase"})
        ch.set_target(0, usd)
        ch.one_round()  # baseline
        ch.set_target(usd, usd)
        got = ch.one_round()
        print("RESULT " + json.dumps({"dispatched": ch.running(), "orders": len(got)}), flush=True)
        time.sleep(300)  # the chase thread works until the parent kills this process
        return 0
    if a.internal == "restart":
        swept = ch.vw.sweep_orphan_orders()
        reaped = ch.rec._startup_reap()
        halt = None
        try:
            halt = json.load(open("state/HALT"))
        except (OSError, ValueError):
            pass
        print("RESULT " + red(json.dumps({"swept": swept, "reaped": reaped, "halted": ch.guard.halted(),
                                          "halt": halt}, default=str)), flush=True)
        return 0
    print("RESULT " + json.dumps({"error": f"unknown action {a.internal}"}))
    return 2


# ── flows (read-only) ────────────────────────────────────────────────────────

def _flows(a, env, env_path, say, state):
    ws = state["ws"] = make_workspace(env)
    ch = Chain(ws, env, say)
    ch.gate["read_only"] = True  # GET and the two history pages only
    acct = ch.acct
    since = int(time.time()) - a.days * 86400

    def wallets():
        row = acct.account_row(env)
        spot = acct._spot_holdings(env, price=False)
        return {"futures": round(acct._wallet(row), 6),
                "spot_usdt": round(sum(h["amount"] for h in spot if h["asset"] == "USDT"), 6),
                "spot": {h["asset"]: h["amount"] for h in spot}, "futures_row": row}

    def raw_rows():
        out = {}
        for kind in ("deposit", "withdraw"):
            try:
                out[kind] = acct._flow_page(env, kind, {"startTime": since * 1000,
                                                        "endTime": int(time.time()) * 1000 + 999, "limit": 100})
            except Exception as e:
                out[kind] = f"unreadable: {e}"
        return out

    def show(flows):
        for i, f in enumerate(flows, 1):
            t = datetime.fromtimestamp(f["ts"], timezone.utc)
            say(f"F{i}", {"utc": t.strftime("%Y-%m-%d %H:%M:%S"), "local": t.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
                          "direction": f["direction"], "currency": f["currency"], "amount": f["amount"],
                          "txid": f["txid"]})

    before = wallets()
    flows = acct.get_flows(env, since)
    say("G0 wallets", {k: v for k, v in before.items() if k != "futures_row"})
    say("G0 raw history (no type filter; inside transfers may show here)", raw_rows())
    say("G0 get_flows", {"rows": len(flows), "since_utc": datetime.fromtimestamp(since, timezone.utc).isoformat()})
    show(flows)
    unmeasured, status = [], {"code": 0}
    answer = input("Make ONE spot ↔ futures transfer in the Bitunix app now, then press Enter "
                   "(type skip to skip the transfer check): ").strip().lower()
    if answer != "skip":
        time.sleep(3)
        after = wallets()
        flows2 = acct.get_flows(env, since)
        df, ds, why = wallet_move(before, after)
        say("G1 wallets after the transfer", {"futures_delta": df, "spot_usdt_delta": ds,
                                              "after": {k: v for k, v in after.items() if k != "futures_row"}})
        if why and "NOT MEASURED" in why:
            unmeasured.append(f"G1 transfer: {why}")
        elif why:
            status["code"] = CHECK_FAILED
        say("G1 transfer moved both wallets", {"ok": why is None, "why": why})
        same = flows2 == flows
        say("G1 get_flows unchanged by the transfer", {"ok": same, "before": len(flows), "after": len(flows2)})
        if not same:
            status["code"] = CHECK_FAILED
            show(flows2)
            flows = flows2
    else:
        unmeasured.append("G1 transfer: NOT MEASURED (skipped)")
    if not flows:
        unmeasured.append(f"G2 flows: NOT MEASURED: no on-chain deposit or withdrawal in the last {a.days} days")
    for i, f in enumerate(flows, 1):
        ok = input(f"F{i}: {f['direction']} {f['amount']} {f['currency']} — the same row in the app "
                   f"(time, amount incl. fee for a withdrawal, coin)? y/n: ").strip().lower()
        say(f"G2 F{i} matches the app", {"answer": ok})
        if ok != "y":
            status["code"] = CHECK_FAILED
    say("RESULT", {"not_measured": unmeasured})
    say("EXIT", status["code"])
    state["exit"] = True
    return status["code"]


if __name__ == "__main__":
    sys.exit(main())
