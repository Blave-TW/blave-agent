"""Collection scripts on the cloud machine (spec data-sources-scripts-2026-12-03 §5.4; 0.1.72 test: the cloud agent
fetched the site with curl instead). The program refuses (lib.collect, tests/check_collect.py B14); the rule every
turn loads (AGENTS.md, the system prompt on both machines) says the same sentence and forbids standing in for it.

Run: cd blave-agent && .venv/bin/python tests/check_collect_cloud_rule.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


src = open(os.path.join(ROOT, "lib", "collect.py"), encoding="utf-8").read()
msg = re.search(r'^LOCAL_ONLY_MSG = "([^"(]+?)\s*\(', src, re.M)
sentence = msg.group(1).strip() if msg else None
agents = open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8").read()
line = next((l for l in agents.splitlines() if l.startswith("- `userdata/`")), "")
check(bool(sentence) and "「" + sentence + "」" in line,
      f"AGENTS.md userdata line carries lib.collect's own cloud refusal word for word ({sentence})")
check("BLAVE_AGENT_LOCAL" in line and "`curl`" in line and "crontab" in line,
      "…and forbids fetching the site yourself on the cloud machine (curl, script, crontab)")
ref = open(os.path.join(ROOT, "references", "collect-scripts.md"), encoding="utf-8").read()
check(sentence and sentence in ref and "do not fetch the site yourself" in ref,
      "references/collect-scripts.md says the same and forbids standing in for the script")
check('if os.environ.get("BLAVE_AGENT_LOCAL") != "1":\n        raise U.UserDataNotHere(LOCAL_ONLY_MSG)' in src,
      "the program refuses on the cloud machine too (lib.collect._open_guard)")
print(f"\n{'PASS' if not fails else f'FAIL ({fails})'}")
sys.exit(1 if fails else 0)
