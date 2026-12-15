"""The runtime's per-turn words for the agent's one HALT release (Wei 12-15, trade-header-simplify spec 9 / 12).

  O  _order_state: with every amount 0 the page has no 「啟動下單」, so the line says where Blave's start is
     (策略組合) and, on a workspace that has lib/halt_release.py, that the user's own program goes through it;
     with an amount it still says the user presses 啟動下單; an old workspace is never pointed at the module
  A  build_prompt's red-line anchor names lib.halt_release (dry run first, stop when refused) only when the
     workspace has it
  M  mcp_rule: still never clear a HALT on the cloud machine, but for the one release cloud-handoff.md names

No network. Run: .venv/bin/python tests/check_runtime_halt_release_text.py
"""
import os
import shutil
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="halt-release-text-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "state"))
os.makedirs(os.path.join(WS, "lib"))
shutil.copy(os.path.join(ROOT, "lib", "guard.py"), os.path.join(WS, "lib", "guard.py"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE})
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.modules.setdefault("claude_agent_sdk", types.ModuleType("claude_agent_sdk"))
import agent_turn  # noqa: E402

red = 0


def check(ok, name, got=""):
    global red
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({got})"))
    red += not ok


def touch(rel, text="{}"):
    path = os.path.join(WS, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def rm(rel):
    try:
        os.remove(os.path.join(WS, rel))
    except FileNotFoundError:
        pass


RELEASE = os.path.join("lib", "halt_release.py")

# ── O ──
touch("state/HALT")
line = agent_turn._order_state(WS, [])
check("頁面上沒有「啟動下單」" in line and "策略組合" in line and "halt_release" not in line,
      "O1 paused, every amount 0, old workspace: no 啟動下單 on the page, Blave's start is 策略組合; no module named", line)
touch(RELEASE, "")
line = agent_turn._order_state(WS, [])
check(line.startswith("已暫停(什麼單都不送") and "lib.halt_release" in line and "Kill Switch" in line,
      "O2 …with lib/halt_release.py: the user's own program goes through it", line)
line = agent_turn._order_state(WS, ["btc"])
check(line.endswith("要恢復由用戶按「啟動下單」)") and "halt_release" not in line,
      "O3 paused with an amount: the user presses 啟動下單, as before", line)
line = agent_turn._order_state(WS, None)
check("要恢復由用戶按「啟動下單」" in line and "halt_release" not in line, "O4 amounts unreadable: as before", line)
rm("state/HALT")
touch("state/reconciler_stopped.json")
line = agent_turn._order_state(WS, [])
check(line.startswith("已停止(機器或 Blave 重開後停住;") and "lib.halt_release" in line,
      "O5 restart stop, every amount 0: no 啟動下單 either; the release is named", line)
check(agent_turn._order_state(WS, ["btc"]) == "已停止(機器或 Blave 重開後停住,等用戶按「啟動下單」)",
      "O6 restart stop with an amount: unchanged")
rm("state/reconciler_stopped.json")

# ── A ──
agent_turn.WORKSPACE = WS
anchor = lambda: next(l for l in agent_turn.build_prompt("", [], "hi").split("\n") if l.startswith("[紅線:部署"))  # noqa: E731
a = anchor()
check("lib.halt_release" in a and "--dry-run" in a and "被拒就停" in a and "急停(HALT)例外可做" in a
      and "自動暫停與你自己的急停也算" in a,
      "A1 the anchor names the release, dry run first, stop when refused", a)
rm(RELEASE)
a = anchor()
check("halt_release" not in a and a.startswith("[紅線:部署/金額/綁定/恢復交易一律指引用戶親手操作"),
      "A2 an old workspace's anchor is as before", a)

# ── M ──
r = agent_turn.mcp_rule(True)
check("never clear a HALT except the one release that reference names" in r.replace("\n", " ")
      and "clearing, resuming or starting is never yours, but for that one release" in r
      and "the HALT trip and release" in r, "M1 the cloud rule opens the one release only", r[:200])

shutil.rmtree(BASE, ignore_errors=True)
print("all ok" if not red else f"FAILED: {red}")
sys.exit(1 if red else 0)
