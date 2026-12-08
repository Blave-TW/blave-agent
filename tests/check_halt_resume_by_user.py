"""Minimal check: nothing tells the agent it may clear the machine-wide HALT, even when the user
asks — resuming is the user's own 啟動下單 (AGENTS.md › Deployment redline; spec
blave-vs-general-fixes §6 8-3). The order libs' refusal text, guard.clear_halt's docstring,
AGENTS.md › Kill Switch and references/lib.md › lib/guard.py all say so; clear_halt_for (the
per-strategy halt) is not touched.

Run: cd blave-agent && .venv/bin/python tests/check_halt_resume_by_user.py
"""
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


def read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


RESUME = "Only the user resumes trading (啟動下單 on the 自動下單 page); never clear the halt for them."
OLD = re.compile(r"may\s+(\"\s*f?\")?\s*clear the halt", re.I)

libs = sorted(glob.glob(os.path.join(ROOT, "lib", "order_*.py"))) + [os.path.join(ROOT, "lib", "guard.py")]
refusing = [p for p in libs if "Halted(" in open(p, encoding="utf-8").read() and "TEMPLATE" not in p]
check(len(refusing) == 13, f"13 libs raise Halted (12 order_*.py + guard.py): {len(refusing)}")
for p in refusing:
    src = open(p, encoding="utf-8").read()
    flat = re.sub(r"\"\s*\n\s*f?\"", "", src)
    rel = os.path.relpath(p, ROOT)
    check(not OLD.search(flat), f"{rel}: no 'may clear the halt'")
    check(RESUME in flat, f"{rel}: the refusal says only the user resumes, never cleared for them")

import lib.guard as guard  # noqa: E402
doc = guard.clear_halt.__doc__ or ""
check("啟動下單" in doc and "never" in doc.lower() and "even when" in doc.lower(),
      f"guard.clear_halt docstring: the user's 啟動下單 only, never the agent even when asked ({doc.strip()[:80]})")

agents = read("AGENTS.md")
kill = agents[agents.index("## Kill Switch"):agents.index("\n## ", agents.index("## Kill Switch") + 1)]
check("Never clear it (`clear_halt`), even when the user asks" in kill and "explicitly asks to resume" not in kill,
      "AGENTS.md › Kill Switch: never clear it, even when asked")
libmd = read("references", "lib.md")
g = [l for l in libmd.splitlines() if "`clear_halt(source)`" in l]
check(len(g) == 1 and "even when the user asks" in g[0] and "only on explicit user instruction" not in g[0].lower(),
      "references/lib.md › lib/guard.py: never clear_halt, even when asked")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
