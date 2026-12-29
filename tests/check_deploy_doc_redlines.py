"""Minimal check: references/ never tells the agent to do what the deployment redline forbids
(spec blave-vs-general-fixes §6 8-2, 8-4, 8-5).

  - no Type A/C schedule line to write: no `wait_for_bar.py <name>` crontab / schtasks entry;
  - no step that edits portfolio_config.json or places orders to align positions;
  - the 「只想收訊號」 ask has no hand-made schedule, said in the Type A / C flow;
  - manager/healthcheck.py is never installed and 「排程停了會通知你」 is never promised;
  - the Type A `Signal:` Telegram message is described as it is today.

Run: cd blave-agent && .venv/bin/python tests/check_deploy_doc_redlines.py
"""
import glob
import os
import re
import sys

ROOT = os.environ.get("BLAVE_DOC_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


docs = {os.path.relpath(p, ROOT): open(p, encoding="utf-8").read()
        for p in sorted(glob.glob(os.path.join(ROOT, "references", "*.md"))) + [os.path.join(ROOT, "AGENTS.md")]}
dep = docs.get(os.path.join("references", "deployment.md"), "")

hits = [f"{n}:{i + 1}" for n, t in docs.items() for i, l in enumerate(t.splitlines())
        if re.search(r"wait_for_bar\.py\s*<name>", l) and re.search(r"\* \* \* \*|schtasks", l)]
check(not hits, f"no Type A/C crontab / schtasks line to copy: {hits}")
hits = [f"{n}:{i + 1}" for n, t in docs.items() for i, l in enumerate(t.splitlines())
        if re.search(r"healthcheck\.py", l) and re.search(r"\*/30|schtasks /create", l)]
check(not hits, f"no healthcheck schedule line to copy: {hits}")
check("Align positions?" not in dep and "place orders for any difference" not in dep,
      "deployment.md: no 'align positions' step that places orders")
check("update portfolio_config.json" not in dep and "confirm portfolio_config.json settings" not in dep,
      "deployment.md: no step that edits portfolio_config.json")
flow = dep[dep.find("## Type A (Signal Strategy)"):dep.find("## Editing a FUNDED")]
check("**Never, even when asked:**" in flow and "portfolio_config.json" in flow and "Only signals, no money yet" in flow
      and "never hand-write a schedule" in flow, "Type A / C flow: the never-list and the signals-only answer")
promise = [f"{n}:{i + 1}" for n, t in docs.items() for i, l in enumerate(t.splitlines())
           if "排程停了會通知你" in l and not re.search(r"\bnever\b", l, re.I)]
check(not promise, f"「排程停了會通知你」 only appears as something never to say: {promise}")
check("**not installed on any machine** and you never install it" in dep, "deployment.md › Deployment Healthcheck: never installed")
check("`Signal: BUY|SELL|SHORT|COVER @ <price>`" in flow and "a resize of the same position sends none" in flow
      and "Type C sends none" in flow and "not a promise" in flow, "the Type A Signal: message is described as it is today")
check("**With an amount set: nothing.**" in flow and "**With no amount (only signals):**" in flow
      and "There is no setting that brings these messages back" in flow, "…and who gets it: only a strategy with no amount")

hc = [f"{n}:{i + 1}" for n, t in docs.items() for i, l in enumerate(t.splitlines())
      if re.search(r"health[- ]?check", l, re.I) and re.search(r"added only when|when the user (then )?asks for it", l)]
check(not hc, f"no route installs the health check on the user's ask: {hc}")
ex = [f"{n}:{i + 1}" for n, t in docs.items() for i, l in enumerate(t.splitlines())
      if re.search(r"(manually add|you must .{0,40}add|set|write)[^.]{0,60}`\"?exchanges\"?`", l, re.I) and not re.search(r"\bnever\b", l, re.I)]
check(not ex, f"no step tells the agent to write `exchanges` (the venue binding is the user's): {ex}")
check("can only schedule Type B" in dep and "Type A/C strategy has no way to go live there" in dep,
      "deployment.md: an old BlaveClaw machine schedules Type B only")
check("Fields you may write after the user confirms" in flow and "`exchanges`" in flow,
      "deployment.md: the never-list names amounts / exchanges / start-ordering fields and the allowed ones")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
