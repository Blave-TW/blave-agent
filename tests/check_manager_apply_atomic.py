"""manager.py --apply never leaves half a portfolio_config.json: a write that fails part-way (full disk, killed) keeps the
file as it was, and a value json cannot write is refused, never turned into text.

The real manager/manager.py on two made-up strategies in a temporary workspace, no network."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


# json.dump of the config: "half" = the disk fills after the first bytes; "object" = the config holds a value json has no word for
RUN = '''
import json, runpy, sys, types
sys.modules["scipy"], opt = types.ModuleType("scipy"), types.ModuleType("scipy.optimize")   # not every test python has it; equal weights never call it
sys.modules["scipy.optimize"], opt.minimize = opt, None
how, real = sys.argv.pop(1), json.dump
def dump(obj, f, **kw):
    if "portfolio_config" not in str(getattr(f, "name", "")):
        return real(obj, f, **kw)
    if how == "half":
        f.write(json.dumps(obj)[:40]); f.flush()
        raise OSError(28, "No space left on device")
    if how == "object":
        obj = {**obj, "leverage": object()}
    return real(obj, f, **kw)
json.dump = dump
sys.argv[0] = "manager/manager.py"
runpy.run_path("manager/manager.py", run_name="__main__")
'''
BEFORE = {"account_value": 1000, "weights": {"a": 1.0}, "exchanges": {"a": "binance"}, "amounts": {"a": 50}, "self_ledger": True}

with tempfile.TemporaryDirectory(prefix="mgr-apply-") as base:
    def run(how):
        ws = tempfile.mkdtemp(dir=base)
        shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(ws, "manager"))
        shutil.copy(os.path.join(ROOT, "manager", "manager.py"), os.path.join(ws, "manager"))
        for i, name in enumerate(("a", "b")):
            os.makedirs(os.path.join(ws, "strategies", name))
            days = {f"2026-{m:02d}-{d:02d}": ((d * (i + 3) + m) % 7 - 2.5) / 1000 for m in range(1, 8) for d in range(1, 29)}
            with open(os.path.join(ws, "strategies", name, "stats.json"), "w") as f:
                json.dump({"strategy": name, "symbol": "BTCUSDT", "daily_dates": list(days), "daily_returns": list(days.values()), "Sharpe Ratio": 1.0, "Max Drawdown [%]": -5.0}, f)
        path = os.path.join(ws, "manager", "portfolio_config.json")
        with open(path, "w") as f:
            json.dump(BEFORE, f)
        env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
        env.update(BLAVE_AGENT_HOME=ws, BLAVECLAW_HOME=ws, BLAVE_AGENT_WORKSPACE=ws, PYTHONPATH=ws)
        p = subprocess.run([sys.executable, "-c", RUN, how, "--allocator", "equal", "--apply"], cwd=ws, env=env, capture_output=True, text=True, timeout=300)
        with open(path) as f:
            text = f.read()
        try:
            return p, json.loads(text)
        except ValueError:
            return p, f"not JSON: {text!r}"

    p, cfg = run("whole")
    check(p.returncode == 0 and isinstance(cfg, dict) and set(cfg["weights"]) == {"a", "b"} and isinstance(cfg["leverage"], float)
          and cfg["amounts"] == BEFORE["amounts"] and cfg["self_ledger"] is True,
          "--apply writes the weights and keeps the rest", (p.returncode, cfg, p.stderr[-500:]))
    for how, why, msg in (("half", "No space left", "a write that fails part-way leaves the file as it was"),
                          ("object", "not JSON serializable", "a value json cannot write leaves the file as it was")):
        p, cfg = run(how)
        check(p.returncode != 0 and why in p.stderr and cfg == BEFORE, msg, (p.returncode, cfg, p.stderr[-300:]))

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
