"""`amounts {allocations, wait_account}` (spec multi-account-manage-2026-12-21 §4.2): the money a save adds to one
account waits for the next signal. The rule under test: amounts never land without that account's signal gate — a
gate that cannot be written, a strategy with no signal to wait from, or a bad account refuses the save whole.
No network, no real order; the reconcilers' half is tests/check_multi_account_replay.py ⑬.

Run: cd blave-agent && .venv/bin/python tests/check_wait_account.py
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="wait-account-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
shutil.copy(os.path.join(ROOT, "manager", "wait_for_bar.py"), os.path.join(WS, "manager"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402
import portfolio_reporter as pr  # noqa: E402

cl._sync_strategy_crons = lambda names: None
cl._venue_symbol_refusal = lambda *a: None
cl._stale_backtest_refusal = lambda *a: None
cl._portfolio_trading_supported = lambda: True
cl.WAIT_GATE_SETTLE_S = 0.01
real_caps = pr.runtime_caps
pr.runtime_caps = lambda: {"accounts": 1}
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def P(rel):
    return os.path.join(WS, rel)


def write(rel, doc):
    os.makedirs(os.path.dirname(P(rel)), exist_ok=True)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def read(rel):
    try:
        with open(P(rel), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def tree():
    """Every file of the workspace the save may touch, byte for byte (locks and logs aside)."""
    out = {}
    for top in ("manager", "state", "strategies"):
        for d, _, files in os.walk(P(top)):
            for n in files:
                if not n.endswith((".lock", ".log")) and "wait_for_bar" not in n:
                    out[os.path.relpath(os.path.join(d, n), WS)] = open(os.path.join(d, n), "rb").read()
    return out


def member(name, pos=1, **state):
    write(f"strategies/{name}/strategy.py", "# Type: A\nSYMBOL = 'BTCUSDT'\nINTERVAL = '1h'\n")
    write(f"strategies/{name}/state.json", {"symbol": "BTCUSDT", "position": pos, **state})


def gate(acct):
    return read(f"state/accounts/{acct}/signal_gate.json") if "__a" in acct else read("state/signal_gate.json")


A2, A3 = "binance__a2", "okx__a3"


def reset(saved=None, ran=()):
    """A machine with binance, A2 and A3 bound; s1 trades 300 on binance. `ran` = accounts whose reconciler has run."""
    for d in ("manager", "state", "strategies"):
        for n in os.listdir(P(d)):
            if n != "wait_for_bar.py":
                shutil.rmtree(P(f"{d}/{n}")) if os.path.isdir(P(f"{d}/{n}")) else os.remove(P(f"{d}/{n}"))
    write(".env", "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\nBINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n"
                  "OKX__A3_API_KEY=k3\nOKX__A3_SECRET_KEY=s3\nOKX__A3_PASSPHRASE=p3\n")
    member("s1")
    saved = saved or {"s1": {"binance": 300}}
    doc = {"amounts": {n: r.get("binance", 0) for n, r in saved.items()}, "exchanges": {n: "binance" for n in saved},
           "allocations": saved}
    write("manager/portfolio_config.json", doc)
    write("manager/amounts.ui.json", doc)
    for a in ran:
        write("state/heartbeat/reconciler" if "__a" not in a else f"state/accounts/{a}/heartbeat/reconciler", "")


def save(alloc, wait=A2, **more):
    try:
        return cl.dispatch({"cmd": "amounts", "args": {"allocations": alloc, **({"wait_account": wait} if wait else {}), **more}})
    except Exception as e:
        return e


def cells():
    return (read("manager/amounts.ui.json") or {}).get("allocations"), (read("manager/portfolio_config.json") or {}).get("allocations")


NEW = {"s1": {"binance": 300, A2: 100}}

# ── A the save: gate first, then the amounts ──
reset(ran=("binance", A3))
order = []
real_gate, real_save = cl._write_wait_gate, cl._save_amounts_all_or_nothing
cl._write_wait_gate = lambda *a: (order.append(("gate", cells()[0])), real_gate(*a))[1]
cl._save_amounts_all_or_nothing = lambda *a: (order.append(("save", gate(A2))), real_save(*a))[1]
r = save(NEW)
cl._write_wait_gate, cl._save_amounts_all_or_nothing = real_gate, real_save
check(isinstance(r, dict) and r.get("wait_account") == A2 and r.get("waiting") == ["s1"] and cells() == (NEW, NEW),
      "A1 saved; the ack names what waits", (r, cells()))
check(order == [("gate", {"s1": {"binance": 300}}), ("save", {"s1": 1.0})],
      "A1 the gate is on disk before the amounts are", order)
check(gate(A2) == {"s1": 1.0} and gate("binance") is None and gate(A3) is None, "A1 only that account's gate")
reset({"s1": {"binance": 300}, "s2": {"binance": 0}}, ran=("binance", A2, A3))
member("s2", -0.5)
write(f"state/accounts/{A3}/signal_gate.json", {"s1": 1.0})
write("state/signal_gate.json", {"s1": 1.0})
r = save({"s1": {"binance": 300, A3: 50}, "s2": {"binance": 0, A2: 100}})
check(isinstance(r, dict) and gate(A2) == {"s2": -0.5},
      "A2 a strategy newly funded on the whole machine keeps the gate this save wrote (the cleanup skips it)", (r, gate(A2)))
check(gate(A3) == {"s1": 1.0} and gate("binance") == {"s1": 1.0}, "A2 …the other accounts' gates as they were")
reset()
write("strategies/s1/state.json", {"weights": {"BTCUSDT": 1}, "rebalance_at": 1700000000})
check(isinstance(save(NEW), dict) and gate(A2) == {"s1": 1700000000.0}, "A3 a portfolio waits for its next rebalance", gate(A2))
reset({"s1": {"binance": 300, A2: 100}}, ran=("binance", A2))
check(isinstance(save({"s1": {"binance": 500, A2: 100}}, "binance"), dict) and gate("binance") == {"s1": 1.0} and gate(A2) is None,
      "A4 the original account can wait too (state/signal_gate.json)", (gate("binance"), gate(A2)))

# ── B refused: nothing changes ──
def refused(tag, code, alloc=NEW, wait=A2, **more):
    before = tree()
    r = save(alloc, wait, **more)
    check(isinstance(r, Exception) and str(r).startswith(code) and tree() == before, f"B {tag}: {code}, nothing changed",
          (r, [k for k in set(before) | set(tree()) if before.get(k) != tree().get(k)]))


reset()
refused("no such account", "NO_ACCOUNT", wait="binance__a9")
refused("a malformed id", "bad account", wait="../x")
refused("not a string", "bad account", wait=5)
refused("null", "bad account", alloc=NEW, wait=None, wait_account=None)
refused("no cell in allocations", "bad wait_account", wait=A3)
refused("with if_idle", "wait_account goes with allocations", if_idle=True)
before = tree()
r = None
try:
    cl.dispatch({"cmd": "amounts", "args": {"amounts": {"s1": 1}, "wait_account": A2}})
except ValueError as e:
    r = e
check(str(r).startswith("wait_account goes with allocations") and tree() == before, "B the one-account shape: refused, not ignored", r)
pr.runtime_caps = lambda: None
refused("a machine that takes no account", "WAIT_ACCOUNT_UNSUPPORTED")
pr.runtime_caps = lambda: {"accounts": 1}
real_sg = pr._workspace_has_signal_gate
pr._workspace_has_signal_gate = lambda: False
refused("a lib without the gate", "WAIT_ACCOUNT_UNSUPPORTED")
check(pr.can_wait_account() is False, "B …and the report's can_wait_account is false")
pr._workspace_has_signal_gate = real_sg
check(pr.can_wait_account() is True, "B can_wait_account true on this lib")
os.remove(P("strategies/s1/state.json"))
refused("no state.json yet", "NO_SIGNAL_YET: 「s1」")
member("s1", float("nan"))
refused("a position that is not a number", "NO_SIGNAL_YET: 「s1」")
write("strategies/s1/state.json", "{half")
refused("a state.json that cannot be parsed", "SAVE_FAILED")
member("s1")
write("strategies/s1/strategy.py", "# Type: B\nSYMBOL = 'BTCUSDT'\n")
refused("a Type B", "WAIT_TYPE_B: 「s1」")
reset()
member("s2")
os.utime(P("strategies/s2/state.json"), (time.time() - 7200,) * 2)
JOIN = {"s1": {"binance": 300}, "s2": {"binance": 0, A2: 100}}
refused("a joining strategy whose state is from before it left", "NO_SIGNAL_YET: 「s2」", JOIN)
# the way out the refusal names: a 0 save makes it a member, its first run gives the signal
r = save({"s1": {"binance": 300}, "s2": {"binance": 0, A2: 0}}, None)
check(isinstance(r, dict) and not os.path.exists(P("strategies/s2/state.json")), "B …saved at 0 it is a member, the old state aside", r)
refused("…still computing", "NO_SIGNAL_YET: 「s2」", JOIN)
member("s2")
check(isinstance(save(JOIN), dict) and gate(A2) == {"s2": 1.0}, "B …once it has run, the same save waits", gate(A2))
write(".env", "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\n")
one = {"amounts": {"s1": 300}, "exchanges": {"s1": "binance"}}
write("manager/amounts.ui.json", one)
write("manager/portfolio_config.json", one)
refused("a machine with one account", "NOT_MULTI_ACCOUNT", {"s1": {"binance": 400}}, "binance")

# ── C the gate and the amounts, one failing ──
real_replacing = cl.atomic_file.replacing


def fail_on(name):
    def replacing(path, *a, **k):
        if str(path).endswith(name):
            raise PermissionError(13, "held")
        return real_replacing(path, *a, **k)
    return replacing


for had in (None, {"s1": -1.0, "s0": 1.0}):
    reset()
    if had:
        write(f"state/accounts/{A2}/signal_gate.json", had)
    cl.atomic_file.replacing = fail_on("signal_gate.json")
    refused(f"the gate cannot be written (before: {had})", "SAVE_FAILED")
    for name in ("amounts.ui.json", "portfolio_config.json"):
        cl.atomic_file.replacing = fail_on(name)
        refused(f"{name} cannot be written after the gate (before: {had}): the gate is put back", "SAVE_FAILED")
    cl.atomic_file.replacing = real_replacing
# ours written, then the read-back fails: nothing was saved, so nothing may be left waiting
for had in ({"s0": 1.0}, {"s1": -1.0, "s0": 1.0}):
    reset(ran=("binance", A2))
    write(f"state/accounts/{A2}/signal_gate.json", had)
    real_load, reads = cl.atomic_file.load_json, []

    def second_read_fails(path, *a, **k):
        if str(path).endswith("signal_gate.json"):
            reads.append(gate(A2))
            if len(reads) > 1:
                raise PermissionError(13, "held")
        return real_load(path, *a, **k)

    cl.atomic_file.load_json = second_read_fails
    refused(f"the gate cannot be read back (before: {had})", "SAVE_FAILED")
    cl.atomic_file.load_json = real_load
    check(len(reads) == 2 and reads[1].get("s1") == 1.0 and gate(A2) == had,
          f"C …it had been written, and is back as it was (before: {had})", (reads, gate(A2)))
reset()
write(f"state/accounts/{A2}", "a file where the folder goes")
refused("the account's folder cannot be made", "SAVE_FAILED")
reset()
real_retire = cl._retire_prejoin_signals


def retire_fails(joining):
    raise RuntimeError("SAVE_FAILED: test")


cl._retire_prejoin_signals = retire_fails
refused("a refusal after the gate", "SAVE_FAILED")
cl._retire_prejoin_signals = real_retire
reset()


def half(path, cfg, *a):   # the new amounts landed and could not be rolled back
    write("manager/amounts.ui.json", {"amounts": cfg["amounts"], "exchanges": cfg["exchanges"], "allocations": cfg["allocations"]})
    raise RuntimeError("SAVE_FAILED: test")


cl._save_amounts_all_or_nothing = half
r = save(NEW)
cl._save_amounts_all_or_nothing = real_save
check(isinstance(r, RuntimeError) and gate(A2) == {"s1": 1.0}, "C the new amounts are on disk after all: the gate stays", (r, gate(A2)))
# the reconciler lifting another entry (a read, then a write) lands on ours
reset(ran=("binance", A2))
write(f"state/accounts/{A2}/signal_gate.json", {"s0": 1.0})
real_sleep, clobbered = time.sleep, []


def clobber(s):
    if not clobbered:
        clobbered.append(1)
        write(f"state/accounts/{A2}/signal_gate.json", {})
    real_sleep(0)


cl.time.sleep = clobber
r = save(NEW)
cl.time.sleep = real_sleep
check(clobbered and isinstance(r, dict) and gate(A2) == {"s1": 1.0}, "C a reconciler's write over the gate: written again", (r, gate(A2)))

# ── D sent twice, raised, lowered, residue ──
reset(ran=("binance", A3))
save(NEW)
r = save(NEW)
check(isinstance(r, dict) and gate(A2) == {"s1": 1.0} and cells()[0] == NEW, "D1 sent twice before the account has run: the same", (r, gate(A2)))
write(f"state/accounts/{A2}/heartbeat/reconciler", "")
write(f"state/accounts/{A2}/signal_gate.json", {})   # the signal changed since: lifted, the account trades it
r = save(NEW)
check(isinstance(r, dict) and r.get("waiting") == [] and gate(A2) == {}, "D2 sent again after it entered: not held back again", (r, gate(A2)))
r = save({"s1": {"binance": 300, A2: 150}})
check(r.get("waiting") == ["s1"] and gate(A2) == {"s1": 1.0}, "D3 raised: the addition waits", (r, gate(A2)))
write(f"state/accounts/{A2}/signal_gate.json", {})
r = save({"s1": {"binance": 300, A2: 50}})
check(r.get("waiting") == [] and gate(A2) == {}, "D4 lowered: not gated, it reduces", (r, gate(A2)))
reset(ran=("binance", A2))
write(f"state/accounts/{A2}/signal_gate.json", {"s1": -1.0})   # left by a machine-wide 等新訊號 before s1 had money here
save(NEW)
check(gate(A2) == {"s1": 1.0}, "D5 a leftover entry is recorded anew (its old direction would lift at once)", gate(A2))
reset({"s1": {"binance": 300, A2: 100}})
r = save({"s1": {"binance": 300, A2: 100}})
check(r.get("waiting") == ["s1"] and gate(A2) == {"s1": 1.0}, "D6 saved before the account's first run, then saved to wait: it waits", (r, gate(A2)))
reset(ran=("binance", A2))
r = save({"s1": {"binance": 300, A2: 0}})
check(isinstance(r, dict) and r.get("waiting") == [] and gate(A2) is None, "D7 a 0 cell: saved, nothing to wait", (r, gate(A2)))
save(NEW)
r = save(NEW, None)
check(gate(A2) == {"s1": 1.0} and "waiting" not in r, "D8 a later save without wait_account keeps the wait", (r, gate(A2)))

# ── E a paused account, and the start that follows ──
for tag, path in (("the account paused", f"state/accounts/{A2}/HALT"), ("the machine paused", "state/HALT")):
    reset()
    write(path, {"source": "web", "reason": "user"})
    r = save(NEW)
    check(isinstance(r, dict) and gate(A2) == {"s1": 1.0} and os.path.exists(P(path)), f"E {tag}: saved, waiting, still paused", r)
reset()
write(f"state/accounts/{A2}/HALT", {"source": "web", "reason": "user"})
save(NEW)
cl.dispatch({"cmd": "resume_wait", "args": {"accounts": [A2]}})
check(gate(A2) == {"s1": 1.0} and not os.path.exists(P(f"state/accounts/{A2}/HALT")), "E started to wait: still waiting", gate(A2))
cl.dispatch({"cmd": "resume", "args": {"accounts": [A2]}})
check(gate(A2) is None, "E 啟動並補齊部位 later is the user's newer choice: the wait ends")

# ── F the desktop's daemon (local mode) takes the same command ──
reset()
os.environ["BLAVE_AGENT_LOCAL"] = "1"
r = save(NEW)
os.environ.pop("BLAVE_AGENT_LOCAL")
check(isinstance(r, dict) and gate(A2) == {"s1": 1.0} and cells()[0] == NEW, "F local mode: the same save", r)

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
