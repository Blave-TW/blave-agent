"""Several accounts, the original one a TW broker (uid 29026, 12-21): `amounts {allocations}` judges each
(strategy, venue) route by its own dollars. A BTCUSDT strategy funded only on binance__a3 must save — its 0 on
the original 永豐 account is not a 永豐 order (runtime 1.1.198 refused it NOT_TXF); `exchanges` still names
永豐 for it (the reconciler's route). Wei 12-21: binance__a3 30 → 0 saves too (a cell on an added account at 0
is that account converging to flat). A member parked on the original account alone (no added-account cell, no
money) is still refused (BTCUSDT / Type C on 永豐); money on 永豐 is refused; a TXF strategy with money on a
crypto account is MARKET_VENUE. A refusal writes nothing.

Run: cd blave-agent && .venv/bin/python tests/check_alloc_legacy_route.py
"""
import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="alloc-legacy-route-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "lib"):
    os.makedirs(os.path.join(WS, d))
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS,
                   "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402

cl._sync_strategy_crons = lambda names: None
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
cl._portfolio_trading_supported = lambda: True
JUDGED = []
cl._venue_symbol_refusal = lambda name, venue, reads: JUDGED.append((name, venue))
cl._us_signal_refusal = lambda name, venue, reads: JUDGED.append((name, venue))

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def P(*a):
    return os.path.join(WS, *a)


def write(rel, doc):
    os.makedirs(os.path.dirname(P(rel)), exist_ok=True)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def read(rel):
    with open(P(rel), encoding="utf-8") as f:
        return json.load(f)


def digest():
    out = {}
    for f in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        try:
            with open(P(f), "rb") as fh:
                out[f] = hashlib.sha256(fh.read()).hexdigest()
        except FileNotFoundError:
            out[f] = None
    return out


for name, stats in (("ma", {"symbol": "BTCUSDT", "trades": 3}), ("tx", {"symbol": "TXF", "trades": 3}),
                    ("pc", {"benchmark_return": 0.1, "trades": 3})):
    write(f"strategies/{name}/stats.json", stats)
    write(f"strategies/{name}/strategy.py", f'STRATEGY_NAME = "{name}"\nINTERVAL = "1h"\n'
          + ('SYMBOL = "TXF"\nfrom lib.data import fetch_twfutures_ohlcv\n' if name == "tx" else ""))
write("manager/wait_for_bar.py", "# present\n")
write(".env", "blave_api_key=data\nsinopac_api_key=vault:x\nsinopac_secret_key=vault:s\n"
              "BINANCE__A3_API_KEY=b\nBINANCE__A3_SECRET_KEY=s\nBINGX__A4_API_KEY=g\nBINGX__A4_SECRET_KEY=s\n")
write("state/sinopac_futures_enabled.json", {"at": 1})
write("manager/accounts.json", {"v": 1, "next_seq": 5, "accounts": {
    a: {"venue": v, "name": a, "kind": "normal", "paths": "scoped" if "__a" in a else "legacy", "created_at": "t"}
    for a, v in (("sinopac", "sinopac"), ("binance__a3", "binance"), ("bingx__a4", "bingx"))}})
START = {"amounts": {"tx": 50000}, "exchanges": {"tx": "sinopac"},
         "allocations": {"tx": {"sinopac": 50000}}}

rows = cl._account_rows()
check({a for a, r in rows.items() if r.get("bound")} == {"sinopac", "binance__a3", "bingx__a4"} and cl._multi_account(),
      "premise: 29026's accounts — 永豐 the original one, binance__a3 and bingx__a4 added", rows)


def save(alloc, trades=True):
    write("manager/portfolio_config.json", START)
    write("manager/amounts.ui.json", START)
    del JUDGED[:]
    real = cl._sinopac_trades
    cl._sinopac_trades = lambda: trades
    try:
        return cl._cmd_amounts({"allocations": alloc})
    except Exception as e:
        return e
    finally:
        cl._sinopac_trades = real


for trades in (True, False):
    tag = "永豐 trades" if trades else "永豐 dormant"
    for label, alloc in (("only binance__a3", {"ma": {"binance__a3": 30}}),
                         ("永豐 0, binance__a3 30", {"ma": {"sinopac": 0, "binance__a3": 30}}),
                         ("every account sent, 永豐 0", {"ma": {"sinopac": 0, "binance__a3": 30, "bingx__a4": 0},
                                                        "tx": {"sinopac": 50000, "binance__a3": 0, "bingx__a4": 0}})):
        r = save(alloc, trades)
        cfg = read("manager/portfolio_config.json")
        check(isinstance(r, dict) and cfg["amounts"]["ma"] == 0.0 and cfg["exchanges"]["ma"] == "sinopac"
              and cfg["allocations"]["ma"]["binance__a3"] == 30.0,
              f"29026 ({tag}): BTCUSDT {label} saves; amounts 0 and exchanges 永豐 for it (shape as 1.1.198)",
              (r, cfg.get("amounts"), cfg.get("exchanges"), cfg.get("allocations")))
        check(("ma", "sinopac") not in JUDGED and ("ma", "binance") in JUDGED,
              f"29026 ({tag}): {label} — the venue checks see binance, not 永豐", JUDGED)

REFUSED = [
    ("BTCUSDT with money on 永豐", {"ma": {"sinopac": 1}}, "NOT_TXF"),
    ("BTCUSDT with money on 永豐 and binance__a3", {"ma": {"sinopac": 1, "binance__a3": 30}}, "NOT_TXF"),
    ("BTCUSDT parked, no cell", {"ma": {}}, "NOT_TXF"),
    ("BTCUSDT parked on 永豐 alone at 0", {"ma": {"sinopac": 0}}, "NOT_TXF"),
    ("Type C parked, no cell", {"pc": {}}, "NOT_TXF"),
    ("Type C parked on 永豐 alone at 0", {"pc": {"sinopac": 0}}, "NOT_TXF"),
    ("TXF with money on binance__a3", {"tx": {"sinopac": 0, "binance__a3": 30}}, "MARKET_VENUE"),
]
for label, alloc, code in REFUSED:
    write("manager/portfolio_config.json", START)
    write("manager/amounts.ui.json", START)
    before = digest()
    r = save(alloc)
    check(isinstance(r, ValueError) and str(r).startswith(code) and digest() == before,
          f"refused {code}, nothing written: {label}", (r, digest() == before))

for label, alloc in (("BTCUSDT with a 0 cell on binance__a3", {"ma": {"binance__a3": 0}}),
                     ("BTCUSDT with every cell 0", {"ma": {"sinopac": 0, "binance__a3": 0, "bingx__a4": 0}}),
                     ("Type C with a 0 cell on binance__a3", {"pc": {"binance__a3": 0}})):
    r = save(alloc)
    check(isinstance(r, dict), f"a cell on an added account, all 0 (converging to flat there): saves — {label}", r)

START = {"amounts": {"ma": 0, "tx": 50000}, "exchanges": {"ma": "sinopac", "tx": "sinopac"},
         "allocations": {"ma": {"sinopac": 0, "binance__a3": 30}, "tx": {"sinopac": 50000}}}
r = save({"ma": {"sinopac": 0, "binance__a3": 0}, "tx": {"sinopac": 50000}})
cfg = read("manager/portfolio_config.json")
sys.path.insert(0, WS)
from lib import portfolio  # noqa: E402
mine, legacy_side = portfolio.account_config(cfg, "binance__a3"), portfolio.account_config(cfg, "sinopac")
check(isinstance(r, dict) and cfg["allocations"]["ma"].get("binance__a3") == 0.0
      and mine.get("amounts") == {"ma": 0.0} and mine.get("exchanges") == {"ma": "binance"}
      and legacy_side["amounts"].get("ma") == 0.0,
      "Wei 12-21: binance__a3 30 → 0 saves; binance__a3's reconciler keeps ma as a member at 0 on binance "
      "(converges to flat), 永豐's at 0 (no row)", (r, cfg.get("allocations"), mine.get("amounts"), mine.get("exchanges")))
# 稽核 runtime-1199 P3-4: the web's uncheck drops only that account's cell (pfAllocMerge); a row that carried the
# original account's 0 is left {sinopac: 0} — saved, and every save after it too
START = {"amounts": {"ma": 0, "tx": 50000}, "exchanges": {"ma": "sinopac", "tx": "sinopac"},
         "allocations": {"ma": {"sinopac": 0, "binance__a3": 30}, "tx": {"sinopac": 50000}}}
r = save({"ma": {"sinopac": 0}, "tx": {"sinopac": 50000}})
cfg = read("manager/portfolio_config.json")
check(isinstance(r, dict) and cfg["allocations"].get("ma") == {"sinopac": 0.0} and cfg["exchanges"].get("ma") == "sinopac",
      "unchecked off binance__a3, {sinopac: 0} left: saves (P3-4)", (r, cfg.get("allocations")))
START = cfg
r = save({"ma": {"sinopac": 0}, "tx": {"sinopac": 50000, "binance__a3": 0}})
check(isinstance(r, dict), "…and the next save with it still there saves (not locked out)", r)
r = save({"tx": {"sinopac": 50000}})
cfg = read("manager/portfolio_config.json")
check(isinstance(r, dict) and "ma" not in cfg["amounts"], "…unchecked on 永豐 too: it leaves the portfolio", (r, cfg.get("amounts")))
START = {"amounts": {"ma": 0, "tx": 50000}, "exchanges": {"ma": "binance", "tx": "sinopac"},
         "allocations": {"ma": {"sinopac": 0}, "tx": {"sinopac": 50000}}}
r = save({"ma": {"sinopac": 0}, "tx": {"sinopac": 50000}})
check(isinstance(r, ValueError) and str(r).startswith("NOT_TXF"),
      "a member saved on another route, now on 永豐 at 0 alone: NOT_TXF (joining 永豐)", r)
START = {"amounts": {"tx": 50000}, "exchanges": {"tx": "sinopac"}, "allocations": {"tx": {"sinopac": 50000}}}

r = save({"tx": {"sinopac": 0, "binance__a3": 0, "bingx__a4": 0}, "ma": {"binance__a3": 30}})
cfg = read("manager/portfolio_config.json")
check(isinstance(r, dict) and cfg["exchanges"].get("tx") == "sinopac" and cfg["amounts"].get("tx") == 0.0,
      "TXF moved to 0 on 永豐: saves, its 永豐 route stays in exchanges (the reconciler flattens it there)",
      (r, cfg.get("exchanges"), cfg.get("amounts")))

write(".env", "blave_api_key=data\nBINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\nsinopac_api_key=vault:x\n"
              "sinopac_secret_key=vault:s\n")
write("manager/accounts.json", {"v": 1, "next_seq": 5, "accounts": {
    a: {"venue": v, "name": a, "kind": "normal", "paths": "scoped" if "__a" in a else "legacy", "created_at": "t"}
    for a, v in (("binance", "binance"), ("sinopac__a2", "sinopac"))}})
rows = cl._account_rows()
check({a for a, rr in rows.items() if rr.get("bound")} == {"binance", "sinopac__a2"},
      "premise: binance the original account, 永豐 added as sinopac__a2", rows)
START = {"amounts": {"ma": 30}, "exchanges": {"ma": "binance"}, "allocations": {"ma": {"sinopac__a2": 0}}}
r = save({"ma": {"binance": 30, "sinopac__a2": 0}})
check(isinstance(r, dict) and ("ma", "sinopac") not in JUDGED,
      "a 0 cell on the added 永豐 account of a BTCUSDT funded on the original binance: saves", (r, JUDGED))
r = save({"ma": {"binance": 0, "sinopac__a2": 1}})
check(isinstance(r, ValueError) and str(r).startswith("NOT_TXF"), "…money on the added 永豐 account: NOT_TXF", r)
r = save({"ma": {"binance": 0, "sinopac__a2": 0}})
check(isinstance(r, ValueError) and str(r).startswith("NOT_TXF"), "…parked, 0 on both: NOT_TXF (every route judged)", r)

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
