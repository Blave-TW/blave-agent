"""`amounts {if_idle: true}` (spec connect-autosave-2026-12-15 R1): the desktop's auto-save after
connecting an account. With a reconciler alive the save is refused RECONCILER_ALIVE and the
workspace is byte-for-byte unchanged; with none it saves as a plain save does.

  1. alive (a fresh heartbeat, then the presence test itself returning False) → RECONCILER_ALIVE,
     every file in the workspace unchanged — on a fresh machine and on one with a saved config.
  2. idle → saved, same amounts as a plain save.
  3. no if_idle / if_idle false with a reconciler alive → saved, as before.
  4. if_idle that is not a bool (1, 0, "true", None, [], {}) → refused, nothing written, even idle.
  5. several accounts: the old {amounts} shape with if_idle is still UPDATE_APP, alive or idle.
  6. desktop: the daemon's supervisor answers (idle_for_sure True saves, False refuses).
  7. the report carries amounts_if_idle: true.

Run: cd blave-agent && .venv/bin/python tests/check_amounts_if_idle.py
"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="amounts-if-idle-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies/btc_a", "strategies/eth_a", "lib"):
    os.makedirs(os.path.join(WS, d))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)
import command_listener as cl  # noqa: E402
import portfolio_reporter  # noqa: E402

fails = 0
CONFIG = os.path.join(WS, "manager", "portfolio_config.json")
MIRROR = os.path.join(WS, "manager", "amounts.ui.json")
HEARTBEAT = os.path.join(WS, "state", "heartbeat", "reconciler")
ALIVE_RE = re.compile(r"\bRECONCILER_ALIVE\b")


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


for n, sym in (("btc_a", "BTCUSDT"), ("eth_a", "ETHUSDT")):
    json.dump({"symbol": sym}, open(os.path.join(WS, "strategies", n, "stats.json"), "w"))
    open(os.path.join(WS, "strategies", n, "strategy.py"), "w").write(f'SYMBOL = "{sym}"\nINTERVAL = "1h"\n')
    json.dump({"symbol": sym, "position": 1}, open(os.path.join(WS, "strategies", n, "state.json"), "w"))
open(os.path.join(WS, "manager", "wait_for_bar.py"), "w").write("# present\n")
open(os.path.join(WS, ".env"), "w").write("PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\nPAPER_BOUND_TS=1\n")
for f in ("portfolio.py", "paper_data.py"):
    shutil.copy(os.path.join(ROOT, "lib", f), os.path.join(WS, "lib", f))
cl._sync_strategy_crons = lambda names: None
cl.reconciler_presence.unsupervised_reconciler_pids = lambda proc="/proc", all_=False, workspace=None: []
cl._unsupervised_reconciler_pids = lambda proc="/proc", all_=False: []
real_absent = cl.reconciler_absent


def tree():
    """Every file under the workspace (and the base dir around it) → sha256 of its bytes."""
    out = {}
    for d, _, files in os.walk(BASE):
        if "__pycache__" in d:
            continue
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, BASE)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def save(args):
    try:
        cl._cmd_amounts(args)
        return None
    except (ValueError, RuntimeError) as e:
        return str(e)


def amounts_on_disk():
    cfg = json.load(open(CONFIG)) if os.path.exists(CONFIG) else {}
    mir = json.load(open(MIRROR)) if os.path.exists(MIRROR) else {}
    return cfg.get("amounts"), mir.get("amounts")


def heartbeat(on):
    if on:
        os.makedirs(os.path.dirname(HEARTBEAT), exist_ok=True)
        open(HEARTBEAT, "w").write("beat\n")
    elif os.path.exists(HEARTBEAT):
        os.remove(HEARTBEAT)


# ── 1a. fresh machine, a live heartbeat: refused, nothing created ──
heartbeat(True)
check(real_absent() is False, "(a fresh heartbeat reads as a reconciler alive)")
before = tree()
err = save({"amounts": {"btc_a": 100}, "if_idle": True})
check(bool(err and ALIVE_RE.search(err)), f"1a fresh machine, reconciler alive → RECONCILER_ALIVE ({err})")
check(tree() == before and not os.path.exists(CONFIG) and not os.path.exists(MIRROR),
      "1a …no file created or changed anywhere in the workspace")
heartbeat(False)

# ── 2. idle: saves ──
err = save({"amounts": {"btc_a": 100}, "if_idle": True})
check(err is None and amounts_on_disk() == ({"btc_a": 100}, {"btc_a": 100}),
      f"2 no reconciler → if_idle saves, config and mirror both hold it ({err}, {amounts_on_disk()})")
err = save({"amounts": {"btc_a": 100, "eth_a": 50}})
check(err is None and amounts_on_disk()[0] == {"btc_a": 100, "eth_a": 50}, f"(plain save lands too: {err})")

# ── 1b. a saved config, reconciler alive two ways: refused, byte-for-byte unchanged ──
heartbeat(True)
before = tree()
err = save({"amounts": {"btc_a": 999}, "if_idle": True})
check(bool(err and ALIVE_RE.search(err)) and tree() == before,
      f"1b saved config + live heartbeat → RECONCILER_ALIVE, every file unchanged ({err})")
heartbeat(False)
cl.reconciler_absent = lambda: False
before = tree()
err = save({"amounts": {}, "if_idle": True})
check(bool(err and ALIVE_RE.search(err)) and tree() == before,
      f"1b presence test says alive, an emptying save → RECONCILER_ALIVE, every file unchanged ({err})")

# ── 3. no if_idle / false: unchanged behaviour with a reconciler alive ──
err = save({"amounts": {"btc_a": 101, "eth_a": 50}})
check(err is None and amounts_on_disk()[0] == {"btc_a": 101, "eth_a": 50},
      f"3 no if_idle, reconciler alive → saved as before ({err})")
err = save({"amounts": {"btc_a": 102, "eth_a": 50}, "if_idle": False})
check(err is None and amounts_on_disk()[0] == {"btc_a": 102, "eth_a": 50},
      f"3 if_idle false, reconciler alive → saved as before ({err})")

# ── 4. not a bool: refused, nothing written, even idle ──
cl.reconciler_absent = lambda: True
for bad in (1, 0, "true", None, [], {}):
    before = tree()
    err = save({"amounts": {"btc_a": 555}, "if_idle": bad})
    check(bool(err) and "if_idle" in err and not ALIVE_RE.search(err) and tree() == before,
          f"4 if_idle={bad!r} → refused, every file unchanged ({err})")

# ── 5. several accounts: UPDATE_APP still wins ──
real_multi = cl._multi_account
cl._multi_account = lambda: True
for alive in (False, True):
    cl.reconciler_absent = (lambda a=alive: not a)
    before = tree()
    err = save({"amounts": {"btc_a": 1}, "if_idle": True})
    check((err or "").startswith("UPDATE_APP") and tree() == before,
          f"5 several accounts, reconciler {'alive' if alive else 'idle'}: old shape + if_idle → UPDATE_APP ({(err or '')[:20]})")
cl._multi_account = real_multi

# ── 6. desktop: the supervisor decides ──
cl.reconciler_absent = real_absent
os.environ["BLAVE_AGENT_LOCAL"] = "1"


class Host:
    idle = True

    def idle_for_sure(self):
        return self.idle


real_host = cl._LOCAL_HOST
cl._LOCAL_HOST = Host()
cl._LOCAL_HOST.idle = False
before = tree()
err = save({"amounts": {"btc_a": 103, "eth_a": 50}, "if_idle": True})
check(bool(err and ALIVE_RE.search(err)) and tree() == before,
      f"6 desktop, supervisor not idle → RECONCILER_ALIVE, every file unchanged ({err})")
cl._LOCAL_HOST.idle = True
err = save({"amounts": {"btc_a": 103, "eth_a": 50}, "if_idle": True})
check(err is None and amounts_on_disk()[0] == {"btc_a": 103, "eth_a": 50},
      f"6 desktop, supervisor idle for sure → saved ({err})")
cl._LOCAL_HOST = real_host
os.environ.pop("BLAVE_AGENT_LOCAL", None)

# ── 8. cloud host (not local mode): a Type B joining through if_idle → TYPE_B_NEW, nothing written,
#       nothing kicked off; the same save without if_idle lands as before (spec connect-autosave §2-4) ──
B_RE = re.compile(r"^TYPE_B_NEW: 「typeb_x」")
os.makedirs(os.path.join(WS, "strategies", "typeb_x"))
open(os.path.join(WS, "strategies", "typeb_x", "strategy.py"), "w").write('SYMBOL = "SOLUSDT"\n# places its own orders\n')
kicked = []
real_popen = cl.subprocess.Popen
cl.subprocess.Popen = lambda argv, **kw: kicked.append(list(argv))
cl.reconciler_absent = lambda: True
base_amounts = amounts_on_disk()[0]
for label, amt in (("funded", 70), ("picked at 0", 0)):
    before = tree()
    err = save({"amounts": dict(base_amounts, typeb_x=amt), "if_idle": True})
    check(bool(err and B_RE.search(err)) and tree() == before and not kicked,
          f"8 if_idle, Type B joining {label} → TYPE_B_NEW, every file unchanged, nothing kicked off ({err})")
before = tree()
err = save({"amounts": dict(base_amounts, typeb_x=70, btc_a=base_amounts["btc_a"] + 1), "if_idle": True})
check(bool(err and B_RE.search(err)) and tree() == before, f"8 …mixed with an ordinary change: still refused whole ({err})")
err = save({"amounts": dict(base_amounts, btc_a=base_amounts["btc_a"] + 1), "if_idle": True})
check(err is None and amounts_on_disk()[0]["btc_a"] == base_amounts["btc_a"] + 1,
      f"8 if_idle changing only interval strategies → saved ({err})")
err = save({"amounts": dict(amounts_on_disk()[0], typeb_x=70)})
check(err is None and amounts_on_disk()[0].get("typeb_x") == 70 and any(a[-1] == "typeb_x" for a in kicked),
      f"8 no if_idle → the Type B saves and is kicked off as before ({err}, {kicked})")
err = save({"amounts": dict(amounts_on_disk()[0], typeb_x=0)})
before = tree()
err = save({"amounts": dict(amounts_on_disk()[0], typeb_x=60), "if_idle": True})
check(bool(err and B_RE.search(err)) and tree() == before,
      f"8 if_idle funding a Type B already in the portfolio at 0 (unfunded → funded) → TYPE_B_NEW, unchanged ({err})")
err = save({"amounts": dict(amounts_on_disk()[0], typeb_x=70)})
kicked.clear()
err = save({"amounts": dict(amounts_on_disk()[0], typeb_x=80), "if_idle": True})
check(err is None and amounts_on_disk()[0].get("typeb_x") == 80 and not kicked,
      f"8 if_idle raising an already-funded Type B → saved (not joining), nothing kicked off ({err})")
cl.subprocess.Popen = real_popen

# ── 7. capability flag ──
r = portfolio_reporter.build_report()
check(r.get("amounts_if_idle") is True, f"7 report carries amounts_if_idle: true ({r.get('amounts_if_idle')!r})")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
