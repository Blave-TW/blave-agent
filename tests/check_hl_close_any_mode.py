"""The Hyperliquid account leaves the mode Blave trades while Blave holds a position there (its website moves an account
that never chose one to Unified; audit hl-unified-after-connect-2026-12-23): nothing new is opened, everything held can
still be closed. Whole rounds of the real reconciler read + lib.portfolio.reconcile + lib.execute + lib.order_hyperliquid,
and the real manager/flatten.py, on a fake exchange (hyperliquid_fake). No network, no key.

In Unified, Portfolio Margin and dexAbstraction:
  C1  a strategy goes flat / holds less → reduce-only orders, account and book agree; the user's own part stays
  C2  the same under 分批下單 (TWAP) and 限價追價
  C3  long → short: the long is closed, the short is not opened; the refusal is written for the user, exits never wait
  C4  one coin's refused entry stops neither another coin's close in the same round nor a close of its own later
  C5  暫停並關閉部位: every Blave position closed, the book at zero, the user's own part left
      The user holds the other side of a coin (the account nets): Blave's exit there is a plain order, and goes out too,
      in a round and in 暫停並關閉部位
  C6  a refused entry is tried again at every heartbeat, however long it lasts, and not in the rounds between; the user
      is told once. Then Manual: opened at the next heartbeat. The same under 分批下單 / 限價追價: no execution started, no notice of its own per round
And:
  T1  the mode changes in the middle of a TWAP: it stops at once, with one reason
  L1  the refusal's words: three languages × what the mode is, whole within the 200 characters kept, never the raw value
  R1  the one automatic resend asks the mode again for an entry, not for a close or a netted restore
  S1  disabled / default: entries, closes and the reversal as before; an entry asks the mode, a close does not
  S2  the mode cannot be read: no entry, the close goes out
  S3  locked here (verified_modes empty): no read, no close, nothing signed
  S4  what the account page shows: positions in every mode; Unified's equity is the USDC total, Portfolio Margin has
      none and says why

Run: cd blave-agent && .venv/bin/python tests/check_hl_close_any_mode.py
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="hl-any-mode-", dir=os.environ.get("SCRATCHPAD") or None)
atexit.register(shutil.rmtree, WS, True)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
os.environ["BLAVE_HL_TESTNET"] = "1"
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT", "BLAVE_TURN_INTERRUPT_FILE", "BLAVE_TURN_ID", "BLAVE_TURN_PID"):
    os.environ.pop(k, None)
for d in ("manager", "state"):
    os.makedirs(os.path.join(WS, d), exist_ok=True)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests"), os.path.join(ROOT, "runtime")]


def _no_real_env(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")


sys.addaudithook(_no_real_env)
os.chdir(WS)

import hyperliquid_fake as hf  # noqa: E402
import lib.account_hyperliquid as acct  # noqa: E402
import lib.events as events  # noqa: E402
import lib.order_hyperliquid as hl  # noqa: E402
from lib import execute, guard, hl_sign, portfolio, stock_perps, unconfirmed, venue_wiring  # noqa: E402

with open(".env", "w") as fh:
    fh.write("".join(f"{k}={v}\n" for k, v in hf.ENV.items()))
from manager import flatten, reconciler  # noqa: E402  (both chdir to ROOT)

os.chdir(WS)
import account_reader as reader  # noqa: E402

stock_perps.binance_class = lambda sym: "COIN"
venue_wiring.instrument_gate = lambda *a, **k: None
venue_wiring.read_env = reconciler._read_env = flatten._read_env = lambda path=".env": dict(hf.ENV)
venue_wiring.detect_venue = lambda env: "hyperliquid"
execute._FILL_READ_GAPS_S = (0.01, 0.01, 0.01)
execute._CHASE_POLL_S, execute._CHASE_TIMEOUT_S = 0.02, 3.0
_sleep = time.sleep
execute.time = type("T", (), {"time": staticmethod(time.time), "monotonic": staticmethod(time.monotonic),
                              "sleep": staticmethod(lambda s: _sleep(min(s, 0.02)))})
_wait = threading.Event.wait   # a TWAP waits a minute between slices on its stop event
threading.Event.wait = lambda self, timeout=None: _wait(self, min(timeout, 0.02) if timeout else timeout)
notes, LATER = [], [0]
execute._notify_fn = notes.append
reconciler.send_telegram = notes.append
events.emit = lambda ev, **kw: True
portfolio._backoff_clock = lambda: time.time() + LATER[0]
flatten._kick_reconciler = lambda: None
OTHERS = ("unifiedAccount", "portfolioMargin", "dexAbstraction")
WORDS = "Account Type"
NAMES = {"unifiedAccount": "現在是 Unified 模式", "portfolioMargin": "現在是 Portfolio Margin 模式", "dexAbstraction": "不是 Manual 模式"}
fails = 0


def check(ok, name, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"), flush=True)
    fails += 0 if ok else 1


def target(style="market", **usd):
    """What each strategy wants, one per coin: ETH=100 long $100, ETH=-100 short, ETH=0 flat."""
    amounts = {}
    for coin, want in usd.items():
        os.makedirs(f"strategies/{coin.lower()}", exist_ok=True)
        with open(f"strategies/{coin.lower()}/state.json", "w") as f:
            json.dump({"symbol": f"{coin}USDT", "position": (want > 0) - (want < 0), "market": "swap",
                       "updated_at": int(time.time())}, f)
        amounts[coin.lower()] = abs(want) or 100
    execution = {"type": style, "duration_min": 5} if style == "twap" else {"type": style}
    with open("manager/portfolio_config.json", "w") as f:
        json.dump({"self_ledger": True, "amounts": amounts, "exchanges": {k: "hyperliquid" for k in amounts},
                   "execution_default": execution}, f)


def rounds(n=1):
    for _ in range(n):
        try:
            portfolio.reconcile(get_positions_fn=reconciler._get_positions_guarded, place_order_fn=execute.dispatch_order,
                                threshold=10, send_telegram_fn=notes.append)
        except Exception as e:  # noqa: BLE001 — a round the read failed: the test counts what did not happen
            notes.append(f"round failed: {e!r}")
        for r in list(execute._inflight.values()):
            r["thread"].join(60)


def desk(mode="disabled", own=0.0, **usd):
    """A fresh account in Manual with the positions the strategies want, `own` = the user's own ETH beside them; then
    the account is in `mode`."""
    guard.clear_halt("test")
    LATER[0] = 0
    for path in ("manager/order_errors.json", "manager/orders.jsonl", unconfirmed.PATH, portfolio.REJECT_BACKOFF_PATH,
                 "state/last_flatten.json", hl.SENT_PATH, portfolio._BOOK_CHECK_PATH):
        if os.path.exists(path):
            os.remove(path)
    portfolio._book_check = None
    with open("manager/ledger_seed.json", "w") as f:
        json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}}, f)
    v = hf.Venue()
    hf.install(v, hl, acct, hl_sign)
    v.pos["ETH"] = own
    target(**usd)
    rounds()
    v.on_order = lambda oid, coin: v.fill(oid)
    v.had = {c: held(v, c) for c in v.coins}
    v.mode = mode
    v.info_calls.clear()
    v.exchange.clear()
    notes.clear()
    return v


launched = []   # the executions started in the background
_launch = execute._launch
execute._launch = lambda key, style, *a, **k: launched.append(style.split(":")[0]) or _launch(key, style, *a, **k)


def held(v, coin="ETH"):
    return round(float(v.pos.get(coin) or 0), 6)


def book(coin="ETH"):
    row = portfolio.ledger_positions().get(f"{coin}USDT") or {}
    return round(abs(float(row.get("qty") or 0)) * (-1 if row.get("side") == "short" else 1), 6)


def wires(v):
    """(coin, buy, reduce-only) of every order sent."""
    return [(v.coins[w["a"]], w["b"], w["r"]) for b in v.sent() for w in b["action"]["orders"]]


def errors():
    try:
        with open("manager/order_errors.json") as f:
            return json.load(f)
    except OSError:
        return []


def asked(v, kind):
    return sum(q["type"] == kind for q in v.info_calls)


def refused(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return e
    return None


for mode in OTHERS:
    # C1
    v = desk(mode, own=0.5, ETH=100)
    bot = book()
    target(ETH=0)
    rounds()
    check(bot > 0 and v.had["ETH"] == round(0.5 + bot, 6) and held(v) == 0.5 and book() == 0
          and wires(v) == [("ETH", False, True)] and not errors(),
          f"C1 {mode}, flat: Blave's {bot} closed in one reduce-only order, the user's 0.5 stays", (held(v), book(), wires(v), errors(), notes))
    v = desk(mode, ETH=100)
    target(ETH=40)
    rounds()
    check(0 < held(v) < v.had["ETH"] and held(v) == book() and wires(v) == [("ETH", False, True)] and not errors(),
          f"C1 {mode}, less: {v.had['ETH']} → {held(v)}", (held(v), book(), wires(v), errors(), notes))
    v = desk(mode, ETH=-100)
    target(ETH=0)
    rounds()
    check(v.had["ETH"] < 0 and held(v) == 0 == book() and wires(v) == [("ETH", True, True)], f"C1 {mode}: a short closed", (held(v), wires(v), notes))

    # C2
    for style in ("twap", "chase"):
        v = desk(mode, own=0.5, ETH=100)
        target(style, ETH=0)
        rounds(3)
        check(held(v) == 0.5 and book() == 0 and wires(v) and all(w[2] for w in wires(v)), f"C2 {mode}, {style}: out, reduce-only",
              (held(v), book(), wires(v), errors(), notes))

    # C3
    v = desk(mode, ETH=100)
    target(ETH=-100)
    rounds()
    row = errors()
    check(v.had["ETH"] > 0 and held(v) == 0 == book() and wires(v) == [("ETH", False, True)] and len(row) == 1
          and row[0]["symbol"] == "ETHUSDT" and NAMES[mode] in row[0]["error"] and row[0]["error"].endswith("才會再開新倉。"),
          f"C3 {mode}, long → short: closed, nothing opened, the reason written whole", (held(v), book(), wires(v), row, notes))
    launched.clear()

    # C6
    for style in ("market", "twap", "chase"):
        v = desk(mode, ETH=0)
        target(style, ETH=100)
        quiet = []
        for n in range(8):
            LATER[0] = n * 300   # the reconciler's heartbeat
            rounds()
            LATER[0] += 200      # a strategy's signal file woke it in between
            rounds()
            quiet.append(len(notes))
        rows = errors()
        check(not v.sent() and not guard.halted() and quiet == [0, 0, 1, 1, 1, 1, 1, 1] and NAMES[mode] in notes[0] and not launched
              and len(rows) == 2 and [bool(e.get("silent")) for e in rows] == [True, False] and rows[1]["count"] == 8
              and 0 < rows[1]["next_retry_at"] - time.time() - 7 * 300 <= 240 and asked(v, "userAbstraction") == 8,
              f"C6 {mode}, {style}: eight heartbeats, eight tries, one notice at the third, no try in between",
              (quiet, notes, rows, launched, asked(v, "userAbstraction")))
        v.mode = "disabled"
        rounds()
        waiting, LATER[0] = held(v), 8 * 300
        rounds()
        check(waiting == 0 and held(v) == book() > 0 and not any(w[2] for w in wires(v)) and launched == ([style] if style == "twap" else []),
              f"C6 {mode} → Manual, {style}: opened at the next heartbeat", (held(v), book(), wires(v), launched, errors()))
        launched.clear()

    # C4
    v = desk(mode, ETH=100, BTC=0, SOL=100)
    target(ETH=0, BTC=300, SOL=250)
    rounds()
    check(held(v) == 0 == book() and held(v, "BTC") == 0 and held(v, "SOL") == v.had["SOL"] > 0 and wires(v) == [("ETH", False, True)]
          and sorted(e["symbol"] for e in errors()) == ["BTCUSDT", "SOLUSDT"],
          f"C4 {mode}: two entries refused, the third coin's close goes out in the same round", (v.pos, wires(v), errors()))
    rounds(4)
    target(ETH=0, BTC=300, SOL=0)
    rounds()
    check(held(v, "SOL") == 0 == book("SOL") and len(v.sent()) == 2, f"C4 {mode}: SOL's refused entry does not hold back its close",
          (v.pos, wires(v), errors()))

    # C5
    v = desk(mode, own=0.5, ETH=100, BTC=-300, SOL=100)
    had = dict(v.had)
    done = flatten.flatten()
    if flatten._LOCK:
        flatten._LOCK.close()
        flatten._LOCK = None
    check(done and had["BTC"] < 0 and had["SOL"] > 0 and (held(v), held(v, "BTC"), held(v, "SOL")) == (0.5, 0, 0)
          and [book(c) for c in v.coins] == [0, 0, 0] and len(v.sent()) == 3 and all(w[2] for w in wires(v)) and guard.halted()
          and not errors(), f"C5 {mode}, 暫停並關閉部位: three positions closed, the user's 0.5 stays, paused",
          (done, v.pos, wires(v), errors(), notes))

    for how in ("a round", "暫停並關閉部位"):
        v = desk(mode, own=-0.5, ETH=100)
        was = v.had["ETH"]
        target(ETH=0)
        if how == "a round":
            rounds()   # the netting is believed on a second read, a while after the first
            seen = {k: {**r, "first": r["first"] - portfolio._ACCOUNT_SHORT_MIN_S - 1} for k, r in portfolio._load_account_short().items()}
            portfolio._save_account_short(seen)
            rounds()
        else:
            flatten.flatten()
            flatten._LOCK.close()
            flatten._LOCK = None
        check(was == -0.46 and held(v) == -0.5 and book() == 0 and wires(v) == [("ETH", False, False)] and not errors(),
              f"C5 {mode}, {how}, the user short beside Blave's long: the user's short is whole again", (was, held(v), book(), wires(v), errors(), notes))

    # S4
    v = desk(mode, ETH=100)
    page = reader.read_venue("hyperliquid", dict(hf.ENV))
    if mode == "unifiedAccount":
        check(page["ok"] and page["equity"] == 300 and page["accounts"] == {"unified": 300} and page["positions"], f"S4 {mode}: equity and positions shown", page)
    else:
        check(page["equity"] is None and page["error"]["stage"] == "get_equity" and page["holdings"] is None,
              f"S4 {mode}: no equity rather than a wrong one, and why", page)
        check(page["ok"] and page["currency"] == "USDC" and list(page["positions"]) == ["ETHUSDT"]
              and page["positions"]["ETHUSDT"]["side"] == "long", f"S4 {mode}: the positions are shown all the same", page)
        whole, acct._state = acct._state, lambda env: (_ for _ in ()).throw(acct.HyperliquidError("x", "info_failed"))
        page = reader.read_venue("hyperliquid", dict(hf.ENV))
        acct._state = whole
        check(not page["ok"] and page["positions"] is None, f"S4 {mode}: the positions not read either → a failed read, never flat", page)
        asked_mode, acct.account_mode = acct.account_mode, lambda env: (_ for _ in ()).throw(acct.HyperliquidError("x", "info_failed"))
        page = reader.read_venue("hyperliquid", dict(hf.ENV))
        acct.account_mode = asked_mode
        check(not page["ok"] and page["error"]["stage"] == "get_equity" and page["positions"] is None,
              f"S4 {mode}: the mode itself not read → a failed read as before", page)

# T1
v = desk(ETH=0)
target("twap", ETH=100)
place = v.place
v.place = lambda w: (place(w), len(v.sent()) == 2 and setattr(v, "mode", "unifiedAccount"))[0]
rounds()
was = held(v), len(v.sent()), asked(v, "userAbstraction")
check(was[:2] == (book(), 2) and was[0] > 0 and was[2] == 4 and not notes, "T1 the mode changes after two of five slices: the third is refused and the rest not tried; nothing said yet",
      (was, book(), notes))
rounds()
check(len(v.sent()) == 2 and [WORDS in r["error"] for r in errors()] == [True], "T1 …the next round is refused before a slice: the reason is a row", (len(v.sent()), errors()))
target("twap", ETH=0)
rounds(3)
check(held(v) == 0 == book(), "T1 …what was bought is closed", (held(v), book(), notes))

# L1
for lang, name, other in (("zh", "現在是 {} 模式", "不是 Manual 模式"), ("cn", "现在是 {} 模式", "不是 Manual 模式"), ("en", "is in {} mode", "isn't in Manual mode")):
    with open("state/reply_lang", "w") as f:
        f.write(lang)
    for raw, words in (("unifiedAccount", name.format("Unified")), ("portfolioMargin", name.format("Portfolio Margin")),
                       ("dexAbstraction", other), ("someNewMode", other)):
        v = desk(ETH=0)
        v.mode = raw
        text = str(refused(lambda: hl.check_entry(dict(hf.ENV))))
        check(words in text and raw not in text and "{" not in text and "[" not in text and len(text) <= 200 and WORDS in text, f"L1 {lang} {raw}: {text}")
os.remove("state/reply_lang")

# S1
for mode in ("disabled", "default"):
    v = desk(mode, ETH=100)
    target(ETH=0)
    rounds()
    closes = asked(v, "userAbstraction")
    target(ETH=100)
    rounds()
    opens = asked(v, "userAbstraction") - closes
    target(ETH=-100)
    rounds()
    check(held(v) == book() < 0 and wires(v) == [("ETH", False, True), ("ETH", True, False), ("ETH", False, True), ("ETH", False, False)]
          and (closes, opens) == (0, 1) and not errors(), f"S1 {mode}: out, in, reversed; only an entry asks the mode",
          (v.pos, wires(v), closes, opens, errors(), notes))

# S2
v = desk(ETH=100, BTC=0)
v.http["userAbstraction"] = [TimeoutError("t")] * 9
target(ETH=0, BTC=300)
rounds()
check(held(v) == 0 == book() and held(v, "BTC") == 0 and [e["symbol"] for e in errors()] == ["BTCUSDT"] and WORDS not in errors()[0]["error"],
      "S2 the mode not readable: the close goes out, the entry does not, and is not blamed on the mode", (v.pos, wires(v), errors()))

# S3
v = desk(ETH=100)
v.signed.clear()
acct.VERIFIED_MODES = frozenset()
got = [refused(lambda: acct.get_positions(dict(hf.ENV))), refused(lambda: hl.close_position_partial(dict(hf.ENV), "ETHUSDT", "long", 0.01)),
       refused(lambda: hl.place_limit_order(dict(hf.ENV), "ETHUSDT", "long", 0.01, 2600, reduce_only=True)),
       refused(lambda: hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.01))]
check(all(got) and not v.signed and not v.info_calls and WORDS not in "".join(map(str, got)), "S3 locked: refused before anything is asked or signed", got)

# a limit close by itself, and nothing left to close
v = desk("unifiedAccount", ETH=100)
r = hl.place_limit_order(dict(hf.ENV), "ETHUSDT", "long", v.had["ETH"], 2400, reduce_only=True)
check(r and r["order_id"] and wires(v) == [("ETH", False, True)] and held(v) == 0, "a limit close in Unified: sent, reduce-only", (r, wires(v)))
check(hl.close_position_partial(dict(hf.ENV), "ETHUSDT", "long", 0.01) is False and len(v.sent()) == 1, "nothing held → False, nothing sent")
check(refused(lambda: hl.place_limit_order(dict(hf.ENV), "ETHUSDT", "long", 0.05, 2400)) is not None and len(v.sent()) == 1, "a limit entry in Unified: refused")

# R1 the first send got no answer and is proven not to have landed; the mode changed in between
for label, send, goes in (("an entry", lambda: hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.05), False),
                          ("a limit entry", lambda: hl.place_limit_order(dict(hf.ENV), "ETHUSDT", "long", 0.05, 2400), False),
                          ("a close", lambda: hl.close_position_partial(dict(hf.ENV), "ETHUSDT", "long", 0.04), True),
                          ("a netted restore", None, True)):
    v = desk(ETH=100)
    v.script = ["drop"]
    real = hl._noop_verdict
    hl._noop_verdict = lambda *a: (real(*a), setattr(v, "mode", "unifiedAccount"))[0]
    try:
        if send:
            got = refused(send)
        else:
            with guard.netted_restore("ETHUSDT", "short", 0.02, "test"):
                got = refused(lambda: hl.place_market_order(dict(hf.ENV), "ETHUSDT", "short", 0.02))
    finally:
        hl._noop_verdict = real
    check(v.mode == "unifiedAccount" and len(v.sent()) == (1 if goes else 0) and (got is None if goes else WORDS in str(got)) and not hl._sent_load(),
          f"R1 the resend of {label} after the mode changed: {'sent' if goes else 'refused, nothing left behind'}", (got, wires(v), hl._sent_load()))

v = desk("unifiedAccount", ETH=0)
with guard.netted_restore("ETHUSDT", "long", 0.02, "test"):
    got = [refused(lambda: hl.place_market_order(dict(hf.ENV), *a)) for a in (("ETHUSDT", "long", 0.05), ("ETHUSDT", "short", 0.02), ("BTCUSDT", "long", 0.02))]
    first = hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", 0.02)
    got += [refused(lambda: hl.place_market_order(dict(hf.ENV), "ETHUSDT", "long", q)) for q in (0.02, 0.01, 0.05)]
    got += [refused(lambda: hl.place_limit_order(dict(hf.ENV), "ETHUSDT", "long", 0.02, 2400))]
check(all(got) and first and len(v.sent()) == 1, "an open netted restore lets one order through: no other size, side, coin or limit order, and not the same one twice", (got, first))

print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
