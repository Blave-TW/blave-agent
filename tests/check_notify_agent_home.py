"""Minimal check: lib/notify's unset-env fallback tells a Blave Agent machine by its runtime
payload (`<BASE>/current/`, the same test lib/events._resolve uses), not by openclaw.json —
that file only appears once Telegram is paired, so an unpaired machine read as an old
BlaveClaw one (spec blave-vs-general-fixes §6 8-1).

Asserts: BASE with current/ and no openclaw.json → BASE; BASE without current/ → /root/.openclaw;
BLAVE_AGENT_BASE is read like _resolve reads it; Windows stays C:\\openclaw.

Run: cd blave-agent && .venv/bin/python tests/check_notify_agent_home.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME"):
    os.environ.pop(k, None)

from lib import notify  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


base = Path(tempfile.mkdtemp(prefix="agent-base-"))
os.environ["BLAVE_AGENT_BASE"] = str(base)
real_system = notify.platform.system
notify.platform.system = lambda: "Linux"

check(notify._default_agent_home() == "/root/.openclaw", "no current/ under BASE → old BlaveClaw default")
(base / "current").mkdir()
check(not (base / "openclaw.json").exists() and notify._default_agent_home() == str(base),
      "current/ under BASE, Telegram never paired (no openclaw.json) → BASE")
notify.platform.system = lambda: "Windows"
check(notify._default_agent_home() == r"C:\openclaw", "Windows unchanged")
notify.platform.system = real_system

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
