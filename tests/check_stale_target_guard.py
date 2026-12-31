"""A funded Type A/C member whose scheduled tick keeps failing leaves state.json at its last good
target. lib/portfolio holds that member's OWN share of the key: it may shrink toward 0 (reduce,
close, a flip's close half), never grow or open the other side; the other members on the key trade
as computed. Stale = state/bar_wait/<name>.json last_attempt_failed_at newer than state.json and
at most TARGET_STALE_RECENT_S old (a failing strategy fails again every few minutes; one failure
at the start of a data gap must not cover the whole gap — that recency only gates going stale: a
held member is released only by state.json written after its last failure), and state.json older than
max(TARGET_STALE_BARS × INTERVAL, TARGET_STALE_FLOOR_S), + TARGET_STALE_WEEKEND_S for daily bars
of a market that closes (not a crypto-only strategy). The held share is fixed when the member goes
stale (state/stale_share.json, from the previous round's other targets) and only shrinks after
that. Type B (no INTERVAL) is not judged.

Run: cd blave-agent && .venv/bin/python tests/check_stale_target_guard.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="stale-target-"))

from lib import portfolio  # noqa: E402

fails = 0
NOW = time.time()
H, D = 3600, 86400


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def setup(members, self_ledger):
    """members: {name: (state, interval|None, state_age_s, failed_ago_s|None[, opts])};
    opts: src (extra strategy.py lines), amount, spec."""
    for d in ("manager", "strategies", "state"):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs("manager")
    os.makedirs("state/bar_wait")
    cfg = {"self_ledger": self_ledger, "amounts": {}, "exchanges": {}, "asset_specs": {}}
    for name, (state, interval, age, failed_ago, *opts) in members.items():
        opts = opts[0] if opts else {}
        os.makedirs(f"strategies/{name}")
        with open(f"strategies/{name}/strategy.py", "w") as f:
            f.write((f'INTERVAL = "{interval}"\n' if interval else "# Type:     B (screener)\n")
                    + opts.get("src", ""))
        put_state(name, state, age, failed_ago)
        cfg["amounts"][name] = opts.get("amount", 100)
        cfg["exchanges"][name] = "paper"
        if opts.get("spec"):
            cfg["asset_specs"][name] = opts["spec"]
    json.dump(cfg, open("manager/portfolio_config.json", "w"))


def put_state(name, state, age, failed_ago):
    path = f"strategies/{name}/state.json"
    json.dump(state, open(path, "w"))
    os.utime(path, (time.time() - age, time.time() - age))
    json.dump({"last_processed_bar": None,
               "last_attempt_failed_at": None if failed_ago is None else time.time() - failed_ago},
              open(f"state/bar_wait/{name}.json", "w"))


class Venue:
    def __init__(self, held, fill=1.0):
        self.held, self.calls, self.fill, self.down = dict(held), [], fill, False

    def positions(self):
        return {k: {"side": "long" if v > 0 else "short", "size": abs(v)} for k, v in self.held.items() if v}

    def place(self, symbol, signed_diff, asset_spec, reduce_only=False):
        self.calls.append((symbol, signed_diff, reduce_only))
        if self.down:
            raise RuntimeError("venue rejected the order")
        done = signed_diff * self.fill
        self.held[symbol] = self.held.get(symbol, 0) + done
        return {"executed_qty": abs(done), "avg_price": 1.0}


_real = {n: getattr(portfolio, n) for n in ("book_ready", "claim_unvenued_rows", "resolve_pending",
                                            "_report_ledger_adoption", "settle_expired_months",
                                            "ledger_positions", "book_venue", "drift_band")}


def mode(v, self_ledger):
    for n, f in _real.items():
        setattr(portfolio, n, f)
    portfolio.drift_band = lambda symbol: portfolio._DRIFT_BAND_FLOOR  # no kline fetch
    if self_ledger:
        portfolio.book_ready = lambda cfg=None: True
        portfolio.claim_unvenued_rows = lambda venue=None: None
        portfolio.resolve_pending = lambda t, a, c: set()
        portfolio._report_ledger_adoption = lambda: None
        portfolio.settle_expired_months = lambda actual, venue=None, now=None: None
        portfolio.book_venue = lambda: "paper"
        portfolio.ledger_positions = lambda venue=None: {k: dict(r) for k, r in v.positions().items()}


def run(members, held, self_ledger):
    setup(members, self_ledger)
    v = Venue(held)
    mode(v, self_ledger)
    portfolio.reconcile(v.positions, v.place)
    return v


LONG = {"symbol": "BTCUSDT", "position": 1}
FLAT = {"symbol": "BTCUSDT", "position": 0}
SHORT = {"symbol": "BTCUSDT", "position": -1}
ETH = {"symbol": "ETHUSDT", "position": 1}
FAILING = (3 * H, 60)  # a 1h target 3h old, the last tick failed a minute ago


def last_order():
    try:
        return json.loads(open("manager/orders.jsonl").read().strip().splitlines()[-1])
    except (OSError, IndexError, ValueError):
        return None


for self_ledger in (False, True):
    tag = "[ledger]" if self_ledger else "[account]"
    v = run({"s": (LONG, "1h", *FAILING)}, {}, self_ledger)
    check(v.calls == [], f"{tag} stale long, nothing held: its share is not bought ({v.calls})")
    snap = json.load(open("manager/last_reconcile.json"))
    row = snap["target"]["BTCUSDT"]
    check(row.get("stale_target") == ["s"] and row.get("stale_held") == 0 and row.get("size") == 0,
          f"{tag} the snapshot names the stale member and shows what is held ({row})")
    v = run({"s": (LONG, "1h", *FAILING)}, {"BTCUSDT": 40}, self_ledger)
    check(v.calls == [], f"{tag} stale: no top-up of a held position ({v.calls})")
    v = run({"s": (FLAT, "1h", *FAILING)}, {"BTCUSDT": 100}, self_ledger)
    check(v.calls == [("BTCUSDT", -100, True)], f"{tag} stale flat target: the close still goes ({v.calls})")
    v = run({"s": (SHORT, "1h", *FAILING)}, {"BTCUSDT": 100}, self_ledger)
    lo = last_order() or {}
    check(v.calls == [("BTCUSDT", -100, True)] and not lo.get("failed"),
          f"{tag} stale flip: the long closes, no short opens, the close is not logged failed "
          f"({v.calls}, failed={lo.get('failed')})")
    v = run({"s": ({"symbol": "BTCUSDT", "position": 0.5}, "1h", *FAILING)}, {"BTCUSDT": 100}, self_ledger)
    check(v.calls == [("BTCUSDT", -50, True)], f"{tag} stale: a reduce goes ({v.calls})")
    # the other members on the key
    v = run({"s": (FLAT, "1h", *FAILING), "f": (LONG, "1h", 60, None)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} shared key, stale member flat, fresh member long: the fresh entry goes ({v.calls})")
    v = run({"s": (LONG, "1h", *FAILING), "f": (LONG, "1h", 60, None)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} shared key, both long: only the fresh member's 100 is bought, not the stale 100 ({v.calls})")
    v = run({"s": (LONG, "1h", *FAILING), "f": (FLAT, "1h", 60, None)}, {"BTCUSDT": 200}, self_ledger)
    check(v.calls == [("BTCUSDT", -100, True)],
          f"{tag} shared key, book above the stale share: it trims to the stale 100 ({v.calls})")
    v = run({"s": (LONG, "1h", *FAILING), "g": (ETH, "1h", 60, None)}, {}, self_ledger)
    check(v.calls == [("ETHUSDT", 100, False)], f"{tag} another key is untouched ({v.calls})")
    # the share is fixed when the member goes stale (the previous round's other targets); the
    # other members' changes after that are theirs (audit 0f48172 A / B / three rounds)
    def rounds(steps, held, fill=1.0):
        """steps: [(s_state, s_stale, f_state)] — one reconcile each; returns per-round calls."""
        setup({"s": (LONG, "1h", 60, None), "f": (FLAT, "1h", 60, None)}, self_ledger)
        v = Venue(held, fill)
        mode(v, self_ledger)
        out = []
        for s_state, s_stale, f_state in steps:
            put_state("s", s_state, *(FAILING if s_stale else (60, None)))
            put_state("f", f_state, 60, None)
            del v.calls[:]
            portfolio.reconcile(v.positions, v.place)
            out.append(list(v.calls))
        return v, out

    v, r = rounds([(LONG, False, FLAT), (LONG, True, LONG)], {"BTCUSDT": 100})
    check(r == [[], [("BTCUSDT", 100, False)]] and v.held["BTCUSDT"] == 200,
          f"{tag} A: s held 100 then went stale, f enters 100: f's 100 is bought ({r})")
    v, r = rounds([(LONG, False, FLAT), (LONG, True, LONG), (LONG, True, LONG)], {"BTCUSDT": 100}, 0.5)
    check(r[1] == [("BTCUSDT", 100, False)] and r[2] == [("BTCUSDT", 50, False)],
          f"{tag} B: f's entry half-filled: the rest is bought next round ({r})")
    v, r = rounds([(LONG, False, FLAT), (LONG, True, FLAT), (LONG, True, LONG), (LONG, True, FLAT)],
                  {"BTCUSDT": 50})
    check(r[0] == [("BTCUSDT", 50, False)], f"{tag} three rounds: s fresh tops up to 100 ({r[0]})")
    v, r = rounds([(LONG, True, FLAT), (LONG, True, LONG), (LONG, True, FLAT)], {"BTCUSDT": 50})
    check(r == [[], [("BTCUSDT", 100, False)], [("BTCUSDT", -100, True)]] and v.held["BTCUSDT"] == 50,
          f"{tag} three rounds: s stale holding 50 (wants 100), f in then out: f buys 100, sells "
          f"100, s stays at 50 ({r}, held {v.held})")
    v, r = rounds([(LONG, False, FLAT), (LONG, True, FLAT), (LONG, True, FLAT)], {"BTCUSDT": 100})
    v.held["BTCUSDT"] = 30  # a hand close of most of it
    for _ in range(2):
        portfolio.reconcile(v.positions, v.place)
    check(v.held["BTCUSDT"] == 30 and v.calls == [],
          f"{tag} a hand close shrinks the held share and it never comes back ({v.calls})")
    anchors = json.load(open("state/stale_share.json"))
    check(anchors.get("BTCUSDT", {}).get("share") == 30,
          f"{tag} the shrunk share is on disk ({anchors})")
    lines = [x for x in open("state/audit.jsonl") if '"stale_share_held"' in x]
    check(len(lines) == 2, f"{tag} stale_share_held written only when the share changes ({len(lines)} lines)")
    put_state("s", LONG, 60, None)
    portfolio.reconcile(v.positions, v.place)
    check(v.calls[-1:] == [("BTCUSDT", 70, False)] and "BTCUSDT" not in json.load(open("state/stale_share.json")),
          f"{tag} fresh again: the anchor is cleared and s trades its target ({v.calls})")
    # lowering the stale member's amount shrinks its share; raising it back does not regrow it
    v, r = rounds([(LONG, False, FLAT), (LONG, True, FLAT)], {"BTCUSDT": 100})
    cfg = json.load(open("manager/portfolio_config.json"))
    for amount, want in ((50, [("BTCUSDT", -50, True)]), (100, [])):
        cfg["amounts"]["s"] = amount
        json.dump(cfg, open("manager/portfolio_config.json", "w"))
        del v.calls[:]
        portfolio.reconcile(v.positions, v.place)
        check(v.calls == want, f"{tag} stale, amount set to {amount}: {want} ({v.calls})")
    # a round where another hold takes the key out of the target keeps the recorded share
    v, r = rounds([(LONG, False, FLAT), (LONG, True, FLAT)], {"BTCUSDT": 100})
    v.held["BTCUSDT"] = 50  # a hand close: the share shrinks to 50
    portfolio.reconcile(v.positions, v.place)
    json.dump({"s": 1.0}, open("state/signal_gate.json", "w"))
    portfolio.reconcile(v.positions, v.place)
    v.held["BTCUSDT"] = 100  # bought by hand while the key was held
    os.remove("state/signal_gate.json")
    del v.calls[:]
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [("BTCUSDT", -50, True)],
          f"{tag} a gated round keeps the share at 50 (not re-fixed at 100) ({v.calls})")
    # a second member going stale on the key: a residual of a failed exit is not added to the share
    setup({"s": (LONG, "1h", *FAILING), "s2": (FLAT, "1h", 60, None), "f": (LONG, "1h", 60, None)},
          self_ledger)
    json.dump({"target": {"BTCUSDT": {"contributors": [
        {"strategy": "s", "contribution": 100}, {"strategy": "s2", "contribution": 0},
        {"strategy": "f", "contribution": 100}]}}}, open("manager/last_reconcile.json", "w"))
    v = Venue({"BTCUSDT": 150})
    mode(v, self_ledger)
    portfolio.reconcile(v.positions, v.place)
    put_state("f", FLAT, 60, None)
    v.down = True
    portfolio.reconcile(v.positions, v.place)  # f's exit is rejected: 100 left on the book
    v.down = False
    put_state("s2", FLAT, *FAILING)
    del v.calls[:]
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [("BTCUSDT", -100, True)] and v.held["BTCUSDT"] == 50,
          f"{tag} s2 goes stale too: the share stays 50, f's leftover 100 is sold ({v.calls})")
    # an unreadable record keeps the last shares this process knew
    v, r = rounds([(LONG, False, FLAT), (LONG, True, FLAT)], {"BTCUSDT": 100})
    v.held["BTCUSDT"] = 50
    portfolio.reconcile(v.positions, v.place)
    v.held["BTCUSDT"] = 100
    open("state/stale_share.json", "w").write("{broken")
    del v.calls[:]
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [("BTCUSDT", -50, True)], f"{tag} corrupt record: the last known share 50 holds ({v.calls})")
    # whole lots and spot
    lots = {"type": "futures_contracts", "contract_value": 1, "currency": "USD", "lot_size": 1}
    # 11-04 (統一, real money): s +6.09 lots goes stale beside f −1.09, book +5. The share was
    # bounded by the whole key's book every round, so it sold a lot a round to 0 and one past it
    setup({"s": (LONG, "1h", 60, None, {"amount": 6.09, "spec": lots}),
           "f": (SHORT, "1h", 60, None, {"amount": 1.09, "spec": lots})}, self_ledger)
    v = Venue({"BTCUSDT": 5})
    mode(v, self_ledger)
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [], f"{tag} 6.09 beside −1.09 on a book of 5: nothing to do ({v.calls})")
    put_state("s", LONG, *FAILING)
    for _ in range(6):
        portfolio.reconcile(v.positions, v.place)
    check(v.calls == [] and v.held["BTCUSDT"] == 5,
          f"{tag} s stale beside f's short: held at 5 over six rounds, nothing sold ({v.calls}, {v.held})")
    v.held["BTCUSDT"] = 3  # the user closes 2 by hand
    for _ in range(3):
        portfolio.reconcile(v.positions, v.place)
    check(v.calls == [] and v.held["BTCUSDT"] == 3
          and abs(json.load(open("state/stale_share.json"))["BTCUSDT"]["share"] - 4.09) < 1e-9,
          f"{tag} a hand close of 2: the share follows it down to 4.09 and is not bought back ({v.calls})")
    put_state("f", FLAT, 60, None)
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [("BTCUSDT", 1, False)] and v.held["BTCUSDT"] == 4,
          f"{tag} f exits its short: f's lot is bought back, s stays at its 4.09 ({v.calls})")
    del v.calls[:]
    for _ in range(3):
        portfolio.reconcile(v.positions, v.place)
    check(v.calls == [], f"{tag} …and nothing after ({v.calls})")
    # 11-04 17:38: s's last failure ages past TARGET_STALE_RECENT_S while s still has not computed.
    # Releasing on that bought the 15:00 target back; the hold now stays until state.json is
    # written after the failure — through a hand close and two days without a signal
    setup({"s": (LONG, "1h", 60, None, {"amount": 6.09, "spec": lots}),
           "f": (SHORT, "1h", 60, None, {"amount": 1.09, "spec": lots})}, self_ledger)
    v = Venue({"BTCUSDT": 5})
    mode(v, self_ledger)
    portfolio.reconcile(v.positions, v.place)
    put_state("s", LONG, *FAILING)
    for _ in range(2):
        portfolio.reconcile(v.positions, v.place)
    v.held["BTCUSDT"] = 3  # the user closes 2 by hand
    for _ in range(2):
        portfolio.reconcile(v.positions, v.place)
    put_state("s", LONG, 3 * H + 2 * H, portfolio.TARGET_STALE_RECENT_S + 60)
    for _ in range(3):
        portfolio.reconcile(v.positions, v.place)
    check(v.calls == [] and v.held["BTCUSDT"] == 3,
          f"{tag} failure older than TARGET_STALE_RECENT_S, no new signal: still held, the hand close "
          f"is not bought back ({v.calls})")
    put_state("s", LONG, 3 * D, 2 * D)
    for _ in range(3):
        portfolio.reconcile(v.positions, v.place)
    check(v.calls == [] and v.held["BTCUSDT"] == 3 and "BTCUSDT" in json.load(open("state/stale_share.json")),
          f"{tag} two days without a signal: still held, nothing sent, no error ({v.calls})")
    put_state("s", LONG, 60, 2 * D)  # s computes again: state.json newer than its last failure
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [("BTCUSDT", 2, False)] and "BTCUSDT" not in json.load(open("state/stale_share.json")),
          f"{tag} s computes (state.json after the failure): released, trades its target ({v.calls})")
    v = run({"s": (LONG, "1h", *FAILING, {"amount": 1, "spec": lots}),
             "f": ({"symbol": "BTCUSDT", "position": 0.6}, "1h", 60, None, {"amount": 1, "spec": lots})},
            {}, self_ledger)
    check(v.calls == [("BTCUSDT", 1, False)], f"{tag} lots: the target is rounded to whole lots ({v.calls})")
    spot = {"src": 'MARKET = "spot"\n'}
    v = run({"s": (FLAT, "1h", *FAILING, spot), "f": (SHORT, "1h", 60, None, spot)}, {}, self_ledger)
    check(v.calls == [], f"{tag} spot: a net short target is flat, nothing sold ({v.calls})")
    # not stale
    v = run({"s": (LONG, "1h", 30 * 60, None)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)], f"{tag} fresh target, no failure: entry ({v.calls})")
    v = run({"s": (LONG, "1h", 3 * H, None)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} old target, no failure (data stall / closed market): entry ({v.calls})")
    v = run({"s": (LONG, "1h", 3 * H, 4 * H)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} failure older than the target (a later run wrote it): entry ({v.calls})")
    v = run({"s": (LONG, "1h", 10 * H, 9 * H)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} one failure 9h ago, target 10h old (a gap began with one error): entry ({v.calls})")
    v = run({"s": (LONG, "1h", 3 * H, 2 * H)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} TAIFEX night-to-day gap: night bar 3h ago, one error 2h ago: entry ({v.calls})")
    v = run({"s": (LONG, "1h", 3 * H, 50 * 60)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} last failure 50 min ago (past the recency window): entry ({v.calls})")
    v = run({"m": (LONG, "5m", 40 * 60, 44 * 60)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} 5m: a run wrote the target after the last failure: entry ({v.calls})")
    v = run({"m": (LONG, "5m", 40 * 60, 60)}, {}, self_ledger)
    check(v.calls == [], f"{tag} 5m failing for 40 min: its share is held ({v.calls})")
    v = run({"m": (LONG, "5m", 20 * 60, 60)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} 5m strategy 20 min after a failure: inside the 30-min floor, entry ({v.calls})")
    v = run({"b": (LONG, None, 3 * D, 60)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)], f"{tag} Type B (no INTERVAL) is not judged ({v.calls})")
    us = {"symbol": "SPY", "position": 1}
    us_src = {"src": "from lib.data import fetch_usstock_price\n"}
    v = run({"us": (us, "1d", 2.5 * D, 300, us_src)}, {}, self_ledger)
    check(v.calls == [("SPY", 100, False)],
          f"{tag} US daily on Monday (Friday's bar, 2.5 days), one error 5 min ago: entry ({v.calls})")
    v = run({"us": (us, "1d", 5 * D, 300, us_src)}, {}, self_ledger)
    check(v.calls == [], f"{tag} US daily failing for 5 days: its share is held ({v.calls})")
    v = run({"cd": (LONG, "1d", 2.5 * D, 300, {"src": "from lib.data import fetch_kline\n"})}, {},
            self_ledger)
    check(v.calls == [], f"{tag} crypto daily trades 7 days: no weekend allowance, 2.5 days failing "
          f"is stale ({v.calls})")
    tpl = {"src": "def fetch_data(hdrs):\n    from lib.data import fetch_okx_kline\n"
                  "    return fetch_okx_kline(SYMBOL, INTERVAL, START, END)\n"}
    v = run({"ct": (LONG, "1d", 2.5 * D, 300, tpl)}, {}, self_ledger)
    check(v.calls == [], f"{tag} templated crypto daily (its own def fetch_data is no fetcher): "
          f"no weekend allowance, stale ({v.calls})")
    mixed = {"src": "from lib.data import fetch_kline, fetch_twstock_price\n"}
    v = run({"mx": (LONG, "1d", 2.5 * D, 300, mixed)}, {}, self_ledger)
    check(v.calls == [("BTCUSDT", 100, False)],
          f"{tag} a daily strategy that also reads a TW price keeps the weekend allowance ({v.calls})")
    tc = {"type": "portfolio", "weights": {"BTCUSDT": 0.5, "ETHUSDT": 0.5}, "rebalance_at": 0}
    v = run({"c": (tc, "1h", *FAILING)}, {"ETHUSDT": 80}, self_ledger)
    check(v.calls == [("ETHUSDT", -30, True)],
          f"{tag} Type C stale: no BTC bought, ETH trims to its weight ({v.calls})")
    # TW stocks on paper also wait for the session (_paper_tw_closed_keys), so judged on the flag
    tw = {"symbol": "2330", "position": 1}
    for age, failed, want, what in ((3 * D, None, None, "over a weekend (3 days, no failure)"),
                                    (30 * H, 60, None, "one failed day (30h < 2 bars)"),
                                    (3 * D, 60, None, "Monday after a weekend, one error a minute ago"),
                                    (5 * D, 60, ["tw"], "failing for 5 days")):
        setup({"tw": (tw, "1d", age, failed)}, self_ledger)
        row = portfolio.aggregate_portfolio().get("2330@spot") or {}
        check(row.get("stale_target") == want, f"{tag} TW daily {what}: stale_target={row.get('stale_target')}")
    # HALT: the fresh member's entry is a HALT denial, not a stale one
    setup({"s": (LONG, "1h", *FAILING), "f": (LONG, "1h", 60, None)}, self_ledger)
    v = Venue({})
    mode(v, self_ledger)
    portfolio.guard.trip_halt("user request", "web")
    portfolio.reconcile(v.positions, v.place)
    audit = [json.loads(x) for x in open("state/audit.jsonl")]
    denied = [x for x in audit if x["event"] == "order_denied_halt"]
    check(v.calls == [] and len(denied) == 1 and denied[0]["signed_diff"] == 100,
          f"{tag} under HALT nothing goes and the fresh entry is counted as a HALT denial ({denied})")
    portfolio.guard.clear_halt("test")
    portfolio.guard._halt_flag = False

# the target_stale event: once when a member goes stale, not every round
from lib import events  # noqa: E402
sent = []
events.emit = lambda ev_type, **payload: sent.append((ev_type, payload))
portfolio._stale_targets_logged.clear()
setup({"s": (LONG, "1h", *FAILING)}, False)
v = Venue({})
mode(v, False)
for _ in range(3):
    portfolio.reconcile(v.positions, v.place)
ev = [p for t, p in sent if t == "target_stale"]
check(len(ev) == 1 and ev[0]["strategy"] == "s" and ev[0]["keys"] == ["BTCUSDT"]
      and isinstance(ev[0]["age_s"], int), f"target_stale emitted once with list keys ({ev})")

# a record the disk refused is still cleared once nothing is stale
if os.path.exists("state/stale_share.json"):
    os.remove("state/stale_share.json")
portfolio._stale_share_unsaved = {"BTCUSDT": {"names": ["s"], "share": 50.0}}
put_state("s", LONG, 60, None)
portfolio.reconcile(v.positions, v.place)
check(portfolio._stale_share_book() == {}, f"unsaved record cleared on recovery ({portfolio._stale_share_book()})")

# a contract rollover in progress is left as computed (holding the share on the new contract
# would close it)
row = {"side": "long", "size": 1, "exchange": "capital", "asset_spec": None, "market": "swap",
       "gated": False, "stale_target": ["s"],
       "contributors": [{"strategy": "s", "position": 1, "amount": 1, "contribution": 1}]}
check(portfolio._stale_share_targets({"TMF": row}, {}, {"TMF"})["TMF"]["size"] == 1,
      "rollover root: the stale share is not held")
check(portfolio._stale_share_targets({"TMF": row}, {}, set())["TMF"]["size"] == 0,
      "no rollover: the stale share is held at the book (0)")
setup({"x": (LONG, "1h", 3 * H, None)}, False)
open("state/bar_wait/x.json", "w").write("{not json")
check(portfolio._stale_target_age("x") is None, "unreadable bar_wait file: not stale")
check(portfolio._stale_target_age("missing") is None, "no state / no bar_wait file: not stale")

# a target computed on data already behind (a prime: FinMind's 17:00 backfill with the night open,
# a fresh deploy during an outage) is dated by its newest bar's close, not by state.json's mtime
def put_computed(name, state, age, bar_ago, computed_lag=1, pending=True, failed_ago=None, iv=H,
                 behind=True, at=None, end_ago=None):
    """state.json written `age` s before `at` (now) by a wait_for_bar run that finished computed_lag s
    later, on a newest bar whose label is bar_ago s before the write; behind = that run was a prime."""
    path = f"strategies/{name}/state.json"
    json.dump(state, open(path, "w"))
    w = (time.time() if at is None else at) - age
    os.utime(path, (w, w))
    bar_label = datetime.utcfromtimestamp(w - bar_ago).isoformat()
    json.dump({"last_processed_bar": None, "computed_bar": bar_label, "computed_at": w + computed_lag,
               "computed_behind": behind,
               "computed_end": None if end_ago is None else w - end_ago,
               "pending_since": datetime.utcfromtimestamp(w - 60).isoformat() if pending else None,
               "last_attempt_failed_at": None if failed_ago is None else time.time() - failed_ago},
              open(f"state/bar_wait/{name}.json", "w"))


import calendar  # noqa: E402
from datetime import datetime  # noqa: E402
age = portfolio._stale_target_age
setup({"c": (LONG, "1h", 60, None)}, False)
put_computed("c", LONG, 60, 4 * H)
check(age("c") is not None and age("c") > 2 * H,
      f"1h target written a minute ago on a 4h-old bar, its bar still pending: stale at once ({age('c')})")
put_computed("c", LONG, 60, 4 * H, pending=False)
check(age("c") is None, "…the same, nothing pending and no failure: not stale (no proof the bar is late)")
put_computed("c", LONG, 60, 4 * H, pending=False, failed_ago=30)
check(age("c") is not None, "…not pending, but data_missing_at / a failure since: stale")
put_computed("c", LONG, 60, H + 10)
check(age("c") is None, "a normal run (newest bar just closed): not stale while pending")
put_computed("c", LONG, 60, 2 * H)
check(age("c") is None, "a prime one bar behind (inside 2 bars): not stale")
put_computed("c", LONG, 60, 4 * H, computed_lag=-120)
check(age("c") is None, "state.json written after that run (an agent's hand run): dated by its mtime as before")
put_computed("c", LONG, 60, 4 * H, computed_lag=-6)
check(age("c") is None, "state.json written 6 s after that run finished: not that run's (the 5 s tolerance), old rule")
put_computed("c", LONG, 60, 4 * H, behind=False)
check(age("c") is None, "a ready run (computed_behind False) while the next bar is pending: old rule, not stale")


def src_setup(name, iv, src):
    setup({name: (LONG, iv, 60, None, {"src": src})}, False)


# B1 (audit 12-21): an ordinary run while the next bar is pending must not count as a failure
src_setup("cme", "1h", 'from lib.data import fetch_db_kline, fetch_kline\n'
                       'def fetch_data(h):\n    return fetch_db_kline("ES", "1h"), fetch_kline("BTCUSDT", "1h")\n')
put_computed("cme", LONG, 13 * H, H + 10, behind=False)   # Friday 21:00Z bar run at its close + 10 s; Saturday 10:00Z, pending
check(age("cme") is None, "CME + crypto 1h over a weekend, last run a ready one, bar pending: not stale")
src_setup("tws", "1m", 'from lib.data import fetch_twstock_ohlcv\n'
                       'def fetch_data(h):\n    return fetch_twstock_ohlcv("2330", "1m", None, h)\n')
put_computed("tws", LONG, 8, 243070 - 8, behind=False)   # Friday 13:29 bar, Monday 09:01:10, first bar 8 s late
check(age("tws") is None, "TWSE 1m, Monday's first bar 8 s late after a ready run on Friday's: not stale")
# M4: a bar whose close is after the write (TWSE / TAIFEX daily) keeps state.json's own date
src_setup("d1", "1d", "")
put_computed("d1", LONG, 5 * D, -2 * H, failed_ago=30)   # label 2 h after the write → close a day later
check(age("d1") is not None, "daily, failing for 5 days, its bar's close after the write: dated by the mtime, stale")

# the target case on TAIFEX session time (_tw_fut_open_s): a prime at 17:05 Taipei on the 13:45 bar
TXF_SRC = 'SYMBOL = "TMF"\nfrom lib.data import fetch_twfutures_ohlcv\n' \
          'def fetch_data(h):\n    return fetch_twfutures_ohlcv(SYMBOL, "1m", "2026-12-01", None, h)\n'
T1705 = calendar.timegm((2026, 12, 22, 9, 5, 0))   # 12-22 17:05 Taipei
for iv, label_ago in (("1m", 3 * H + 20 * 60 + 60), ("5m", 3 * H + 25 * 60), ("1h", 4 * H + 5 * 60),
                      ("2h", 5 * H + 5 * 60)):
    src_setup("tx", iv, TXF_SRC)
    put_computed("tx", LONG, 60, label_ago, at=T1705 + 60)
    got = portfolio._stale_target_age("tx", now=T1705 + 60)
    bar = portfolio._bar_seconds("tx")
    want = portfolio._tw_fut_open_s(T1705 - label_ago + bar, T1705 + 60)
    check(got is not None and abs(got - want) < 2 and got > portfolio.TARGET_STALE_FLOOR_S,
          f"TXF {iv} prime at 17:05 on the 13:45 data: stale at once, age in session time ({got} ≈ {want})")
src_setup("tx", "1m", TXF_SRC)
put_computed("tx", LONG, 60, 7 * 60, at=T1705 + 60)
check(portfolio._stale_target_age("tx", now=T1705 + 60) is None,
      "TXF 1m prime one bar behind past the grace (a few minutes): not stale")
json.dump({"computed_bar": datetime.utcfromtimestamp(time.time() - 5 * H).isoformat(),
           "pending_since": datetime.utcfromtimestamp(time.time() - 5 * H).isoformat()},
          open("state/bar_wait/c.json", "w"))
check(age("c") is None, "no computed_at (an older wait_for_bar): the old rule")
# end to end through reconcile: the stale prime's long is not bought, a flat one still closes
for self_ledger in (False, True):
    tag = "[ledger]" if self_ledger else "[account]"
    setup({"c": (LONG, "1h", 60, None)}, self_ledger)
    put_computed("c", LONG, 60, 4 * H)
    v = Venue({})
    mode(v, self_ledger)
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [], f"{tag} prime on a 4h-old bar says long, nothing held: not bought ({v.calls})")
    setup({"c": (FLAT, "1h", 60, None)}, self_ledger)
    put_computed("c", FLAT, 60, 4 * H)
    v = Venue({"BTCUSDT": 100})
    mode(v, self_ledger)
    portfolio.reconcile(v.positions, v.place)
    check(v.calls == [("BTCUSDT", -100, True)], f"{tag} …says flat with 100 held: the close goes ({v.calls})")

# 4h TXF on the real path (audit round 2, R1): at 17:05 the expected bar is 12:00 (12:00–16:00, with the
# 15:00–16:00 night hour); Blave's backfilled minutes stop at 13:45, the bar's label is reached, and it
# used to read as ready — the night traded on that signal. Now wait_for_bar._tw_data_behind makes it a
# prime (computed_behind) and the target is held; a normal day (live minutes) still runs as ready.
import importlib.util  # noqa: E402
import types  # noqa: E402
from datetime import timedelta  # noqa: E402
import pandas as pd  # noqa: E402
import lib.data as ld  # noqa: E402

wspec = importlib.util.spec_from_file_location("wfb_stale", os.path.join(ROOT, "manager", "wait_for_bar.py"))
wfb = importlib.util.module_from_spec(wspec)
wspec.loader.exec_module(wfb)
TPE8 = timedelta(hours=8)
CLK = {"at": None}


def U(d, h, mi=0):   # 2026-12-<d> Taipei → naive UTC
    return datetime(2026, 12, d, h, mi) - TPE8


class _Clk(datetime):
    @classmethod
    def now(cls, tz=None):
        return CLK["at"].replace(tzinfo=tz) if tz else CLK["at"]


class _LibClk(_Clk):   # lib.data's monthly cache: December stays the current month whatever day this runs on
    @classmethod
    def utcnow(cls):
        return CLK["at"]


wfb.datetime = _Clk
wfb.time = types.SimpleNamespace(time=lambda: calendar.timegm(CLK["at"].timetuple()), monotonic=lambda: 0.0,
                                 sleep=lambda s: None)
wfb._tw_holiday = lambda day, unknown=False: False
wfb._alert_stale = lambda *a, **k: None
wfb._track_gap = lambda *a, **k: None
VIS = {}


def minutes_of(day):   # 1m END labels (naive UTC) of the night opening the day before + the day session
    d0 = datetime(2026, 12, day)
    prev = d0 - timedelta(days=3 if d0.weekday() == 0 else 1)
    night = [prev + timedelta(hours=15, minutes=1) + i * timedelta(minutes=1) for i in range(14 * 60)]
    dayb = [d0 + timedelta(hours=8, minutes=46) + i * timedelta(minutes=1) for i in range(300)]
    return [x - TPE8 for x in night + dayb]


def feed(outage):
    """Every 1m bar of 12-11..12-15 plus 12-15's night; visible 5 s after its close, or — under the
    outage — the night into 12-15 and 12-15's day only at 17:05 (FinMind) and 12-15's night never."""
    VIS.clear()
    for day in (11, 14, 15):
        for lab in minutes_of(day):
            late = outage and lab >= U(14, 15, 1)
            VIS[lab] = U(15, 17, 5) if late else lab + timedelta(seconds=5)
    for lab in [U(15, 15, 1) + i * timedelta(minutes=1) for i in range(14 * 60)]:
        if not outage:
            VIS[lab] = lab + timedelta(seconds=5)


def fake_raw(symbol, schema, s, e, headers):
    now = CLK["at"]
    labs = sorted(x for x in VIS if VIS[x] <= now and pd.Timestamp(s) <= x)
    if not labs:
        return pd.DataFrame()
    df = pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": 1.0, "Volume": 1.0},
                      index=pd.DatetimeIndex(labs, tz="UTC"))
    rule = {"60m": "60min"}[schema]
    out = df.resample(rule).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last",
                                 "Volume": "sum"}).dropna(subset=["Open"])
    return out[(out.index + pd.Timedelta(rule)) <= pd.Timestamp(now, tz="UTC")]


ld._fetch_twfutures_raw_smart = fake_raw
ld.datetime = _LibClk
RUNS = []


def fake_run(name):
    RUNS.append(CLK["at"])
    path = f"strategies/{name}/state.json"
    json.dump(LONG, open(path, "w"))
    t = calendar.timegm(CLK["at"].timetuple())
    os.utime(path, (t, t))
    return True


wfb._run_strategy_protected = fake_run


def drive4(start, end):
    t = start
    while t < end:
        CLK["at"] = t + timedelta(seconds=10)
        wfb._tick("t4")
        t += timedelta(minutes=1)
    return wfb._load_state("t4")


for outage in (True, False):
    setup({"t4": (LONG, "4h", 60, None, {"src": 'SYMBOL = "TMF"\nfrom lib.data import fetch_twfutures_ohlcv\n'
                                                'def fetch_data(h):\n    return fetch_twfutures_ohlcv(SYMBOL, "60m", '
                                                '"2026-12-08", None, h)\n'})}, False)
    ld._CACHE_DIR = __import__("pathlib").Path(tempfile.mkdtemp(prefix="t4-cache-"))
    feed(outage)
    del RUNS[:]
    st = drive4(U(15, 11, 50), U(15, 17, 7))
    at = calendar.timegm(CLK["at"].timetuple())
    held = portfolio._stale_target_age("t4", now=at)
    if outage:
        check(st.get("computed_behind") is True and st.get("last_processed_bar") != U(15, 12).isoformat()
              and held is not None and RUNS and RUNS[-1] >= U(15, 17, 5),
              f"4h TXF at 17:05, Blave's minutes to 13:45: the 12:00 bar is a prime, held ({held}, runs "
              f"{[str(r + TPE8)[5:16] for r in RUNS]}, last_processed {st.get('last_processed_bar')})")
    else:
        check(st.get("computed_behind") is False and st.get("last_processed_bar") == U(15, 12).isoformat()
              and held is None and any(U(15, 16) <= r < U(15, 16, 2) for r in RUNS),
              f"4h TXF on a normal day: the 12:00 bar runs ready at 16:00, not held ({held}, runs "
              f"{[str(r + TPE8)[5:16] for r in RUNS]})")
CLK["at"] = U(15, 17, 6)
ld._tw_bars["end"] = calendar.timegm(U(15, 14).timetuple())
check(not wfb._tw_data_behind(U(15, 12), timedelta(hours=4), U(15, 16, 3), lambda d: False),
      "_tw_data_behind: data to 14:00 but polled inside the grace after the bar's close (16:03): the old reading")
ld._tw_bars["end"] = calendar.timegm(U(15, 14).timetuple())
check(wfb._tw_data_behind(U(15, 12), timedelta(hours=4), U(15, 17, 5), lambda d: False)
      and not wfb._tw_data_behind(U(15, 8), timedelta(hours=4), U(15, 17, 5), lambda d: False),
      "_tw_data_behind: data ending 14:00 lacks the 12:00 bar's night hour (60 > 30); the 08:00 bar is whole")
ld._tw_bars["end"] = calendar.timegm(U(15, 15, 35).timetuple())
check(not wfb._tw_data_behind(U(15, 12), timedelta(hours=4), U(15, 17, 5), lambda d: False),
      "_tw_data_behind: data to 15:35 (25 session minutes short): not behind")

# M21: tw_bars_end is a bar's END (60m bins: label + 1h; 1m: the END label itself). On a normal day a 4h
# strategy on 60m bars polled late (16:06, the machine woke) sees data to 16:00: not behind
feed(False)
ld._CACHE_DIR = __import__("pathlib").Path(tempfile.mkdtemp(prefix="t4-cache-"))
CLK["at"] = U(15, 16, 6)
ld._tw_bars_reset()
ld.fetch_twfutures_ohlcv("TMF", "60m", "2026-12-08", None, {})
end60 = ld._tw_bars_end_at()
check(end60 == calendar.timegm(U(15, 16).timetuple()),
      f"M21 60m: the newest bar labelled 15:00 ends 16:00 ({end60 and pd.Timestamp(end60, unit="s") + TPE8})")
check(not wfb._tw_data_behind(U(15, 12), timedelta(hours=4), U(15, 16, 6), lambda d: False),
      "M21 4h on 60m, normal day, polled at 16:06 with data to 16:00: not behind")
real_raw = ld._fetch_twfutures_raw_smart


def raw_1m(symbol, schema, s, e, headers):
    labs = sorted(x for x in VIS if VIS[x] <= CLK["at"] and pd.Timestamp(s) <= x)
    return pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": 1.0, "Volume": 1.0},
                        index=pd.DatetimeIndex(labs, tz="UTC"))


ld._fetch_twfutures_raw_smart = raw_1m
ld._tw_bars_reset()
ld.fetch_twfutures_ohlcv("TMF", "1m", "2026-12-14", None, {})
ld._fetch_twfutures_raw_smart = real_raw
check(ld._tw_bars_end_at() == calendar.timegm(U(15, 16, 6).timetuple()) - 60,
      "M21 1m: END labels — the newest (16:05) is its own END")

# M22: a daily TXF strategy reading 60m bars is never judged by _tw_data_behind (`not daily`): at 08:10
# after the outage day its 08:00 bar (UTC day) has data only to 13:45 the day before — still ready
setup({"t1d": (LONG, "1d", 60, None, {"src": 'SYMBOL = "TMF"\nfrom lib.data import fetch_twfutures_ohlcv\n'
                                              'def fetch_data(h):\n    return fetch_twfutures_ohlcv(SYMBOL, "60m", '
                                              '"2026-12-08", None, h)\n'})}, False)
ld._CACHE_DIR = __import__("pathlib").Path(tempfile.mkdtemp(prefix="t1d-cache-"))
feed(True)
CLK["at"] = U(16, 8, 10)
wfb._tick("t1d")
st = wfb._load_state("t1d")
check(st.get("computed_behind") is False and st.get("last_processed_bar"),
      f"M22 daily on 60m after the outage day: ready as before, no prime ({st.get('computed_behind')}, "
      f"{st.get('last_processed_bar')})")

# D1: a daily target from a prime carrying computed_end (13:45 the day before the write) keeps its label's
# day: six days into a closure it is not held
src_setup("d6", "1d", TXF_SRC)
W = calendar.timegm((2027, 2, 4, 9, 0, 0))   # 2027-02-04 17:00 Taipei
put_computed("d6", LONG, 6 * D, 9 * H, end_ago=3 * H + 15 * 60, at=W + 6 * D)
check(portfolio._stale_target_age("d6", now=W + 6 * D) is None,
      "D1 daily, primed with computed_end, the 6th day of a closure: dated by its label's day, not held")

print(f"\n{fails} FAILED" if fails else "\nall ok")
sys.exit(1 if fails else 0)
