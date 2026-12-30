"""The settings do not read while a strategy moves to another contract, or before the book's baseline: lib/portfolio.reconcile by the last
settings read, on Blave's own book of a paper account.

Closing the old contract by itself would leave the strategy with none, so both stay as they are; what another strategy has on the
same contract still goes out. The baseline is not written by settings that may be old.

Run: cd blave-agent && .venv/bin/python tests/check_config_unread_rollover.py
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE", "BLAVE_ACCOUNT"):
    os.environ.pop(k, None)
os.chdir(tempfile.mkdtemp(prefix="config-unread-roll-"))
OFF, real = [0.0], time.time
time.time = lambda: real() + OFF[0]

from lib import guard, portfolio  # noqa: E402

CONFIG = "manager/portfolio_config.json"
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail!r}"))
    fails += 0 if cond else 1


def save(path, doc):
    with open(path, "w") as f:
        json.dump(doc, f)


def signal(name, sym, pos):
    os.makedirs(f"strategies/{name}", exist_ok=True)
    with open(f"strategies/{name}/strategy.py", "w") as f:
        f.write(f'SYMBOL = "{sym}"\nINTERVAL = "1h"\n')
    save(f"strategies/{name}/state.json", {"symbol": sym, "position": pos})


def spec(root):
    return {"type": "futures_contracts", "contract_value": portfolio.TXF_FAMILY_CONTRACT_VALUE[root], "currency": "TWD", "lot_size": 1}


class World:
    """lots = {strategy: (symbol, lots)}; held = what the user has on the account already."""

    def __init__(self, held=None, own=True, **lots):
        for d in ("manager", "strategies", "state"):
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
        OFF[0] += 1000
        portfolio._config.update(text=None, since=None, seen=None, over=False, used=False, sends=None) if hasattr(portfolio, "_config") else None
        getattr(portfolio, "keep_last_config", lambda: None)()
        self.held, self.calls = dict(held or {}), []
        for n, (sym, _) in lots.items():
            signal(n, sym, 1)
        self.cfg = {"self_ledger": own, "amounts": {n: q for n, (_, q) in lots.items()}, "exchanges": {n: "paper" for n in lots},
                    "asset_specs": {n: spec(sym) for n, (sym, _) in lots.items()}}
        save(CONFIG, self.cfg)

    def positions(self):
        return {k: {"side": "long" if v > 0 else "short", "size": abs(v), "unit": "contracts", "exchange": "paper"} for k, v in self.held.items() if v}

    def place(self, symbol, signed_diff, asset_spec, reduce_only=False):
        self.calls.append((symbol, round(signed_diff, 4)))
        self.held[symbol] = self.held.get(symbol, 0) + signed_diff
        return {"executed_qty": abs(signed_diff), "avg_price": 20000.0, "exchange": "paper"}

    def round(self):
        del self.calls[:]
        try:
            portfolio.reconcile(self.positions, self.place)
        except ValueError as e:   # the file, before the fix
            return f"{type(e).__name__}"
        return list(self.calls)

    def settle(self):
        for _ in range(4):
            self.round()

    def rolls(self, name="a", to="TMF", lots=20):
        """The user moved `name` to `to`: what runtime _cmd_amounts writes at the save."""
        self.cfg["amounts"][name], self.cfg["asset_specs"][name], self.cfg["contracts"] = lots, spec(to), {name: to}
        save(CONFIG, self.cfg)
        save(portfolio._ROLLOVER_PATH, {name: {"from": "TXF", "to": to, "at": "t0"}})
        portfolio.load_portfolio_config()

    def breaks(self):
        with open(CONFIG, "w") as f:
            f.write('{"amounts": {"a')
        for _ in range(4):
            try:
                portfolio.load_portfolio_config()
            except ValueError:
                pass
            OFF[0] += 41

    def mends(self):
        save(CONFIG, self.cfg)


w = World(a=("TXF", 1))
w.settle()
check(w.held == {"TXF": 1}, "(one lot on TXF)", w.held)
w.rolls()
w.breaks()
got = [w.round() for _ in range(3)]
check(got == [[], [], []] and w.held == {"TXF": 1}, "halfway through a change of contract: neither is touched", (got, w.held))
w.mends()
w.settle()
check(w.held == {"TXF": 0, "TMF": 20}, "it goes on once the file reads: the old one closed, then the new one", w.held)

w = World(a=("TXF", 1))
w.settle()
w.rolls()
sees = w.positions
w.positions = lambda: (sees(), w.breaks())[0]   # the round began on a good file: its two minutes are over before the leg goes
got = w.round()
w.positions = sees
check(got == [] and w.round() == [] and w.held == {"TXF": 1}, "…that breaks in the middle of the round: the old one is not closed by itself", (got, w.held))

w = World(a=("TXF", 1), b=("TXF", 2))
w.settle()
check(w.held == {"TXF": 3}, "(1 and 2 on TXF)", w.held)
w.rolls()
w.breaks()
signal("b", "TXF", 0)
got = [w.round() for _ in range(3)]
check(got == [[("TXF", -2.0)], [], []] and w.held == {"TXF": 1}, "the other strategy on the old contract goes out, the moving one's lot stays", (got, w.held))
w.mends()
w.settle()
check(w.held == {"TXF": 0, "TMF": 20}, "then that one is moved", w.held)

w = World(a=("TXF", 1), c=("TMF", 5))
w.settle()
w.rolls()
w.breaks()
signal("c", "TMF", 0)
got = [w.round() for _ in range(2)]
check(got == [[("TMF", -5.0)], []] and w.held == {"TXF": 1, "TMF": 0}, "…and one on the new contract", (got, w.held))

w = World(a=("TXF", 1), b=("MXF", 1))
w.settle()
w.rolls()
with open(portfolio._ROLLOVER_PATH, "w") as f:
    f.write("{half")
w.breaks()
signal("b", "MXF", 0)
got = [w.round() for _ in range(2)]
check(got == [[], []] and w.held == {"TXF": 1, "MXF": 1}, "which contracts are moving does not read either: none of the three goes", (got, w.held))

# the user's own lots
w = World(a=("TXF", 1))
w.settle()
w.held["TXF"] += 2
check(w.held == {"TXF": 3}, "(the user's 2 and Blave's 1)", w.held)
w.breaks()
signal("a", "TXF", 0)
got = [w.round(), w.round()]
check(got == [[("TXF", -1.0)], []] and w.held == {"TXF": 2}, "only Blave's lot is closed", (got, w.held))

# before the baseline
w = World(held={"TXF": 2}, a=("TXF", 1))
portfolio.load_portfolio_config()
w.breaks()
got = [w.round(), w.round()]
check(got == [[], []] and not os.path.exists("manager/ledger_seed.json"), "no baseline yet: none is written, nothing is sent", (got, os.listdir("manager")))
snap = json.load(open("manager/last_reconcile.json")) if os.path.exists("manager/last_reconcile.json") else {}
check((snap.get("needs_baseline") or {}).get("reason") == "config_unread", "the round says what it waits for", snap.get("needs_baseline"))
check(getattr(portfolio, "config_round", lambda: None)() == (True, "nothing"), "and that nothing goes", None)
w.mends()
w.settle()
check(os.path.exists("manager/ledger_seed.json") and w.held == {"TXF": 2}, "the file reads: written, one of the 2 is the strategy's, as at any baseline", w.held)

# not on its own book
w = World(own=False, a=("TXF", 1))
w.settle()
w.breaks()
signal("a", "TXF", 0)
got = [w.round(), w.round()]
check(got == [[], []] and w.held == {"TXF": 1}, "self_ledger false: not even the exit", (got, w.held))

# paused: as ever
w = World(a=("TXF", 1), b=("TXF", 1))
w.settle()
w.rolls()
w.breaks()
signal("b", "TXF", 0)
guard.trip_halt("test", "test")
got = [w.round(), w.round()]
guard.clear_halt("test")
guard._halt_flag = False
check(got == [[], []] and w.held == {"TXF": 2}, "paused: nothing", (got, w.held))

print(f"\n{fails} FAILED" if fails else "\nall ok")
sys.exit(1 if fails else 0)
