"""Minimal check: nothing tells the agent it may clear the machine-wide HALT, even when the user
asks — resuming is the user's own 啟動下單 (AGENTS.md › Deployment redline; spec
blave-vs-general-fixes §6 8-3). The order libs' refusal text, guard.clear_halt's docstring,
AGENTS.md › Kill Switch and references/lib.md › lib/guard.py all say so; clear_halt_for (the
per-strategy halt) is not touched. The one exception (Wei 12-15, trade-header-simplify spec 9 / 12):
the user's own program, through `python3 -m lib.halt_release` only — every one of the 14 machine-level
refusal texts names it, after the sentence that the user resumes. The one account-level text (an account's
own pause, guard._check_owner_halt) says instead that the tool does not lift it and the user starts that account.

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
EXCEPTION = "The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch)."
ACCOUNT = ("This is the account's own pause: lib.halt_release does not lift it — the user starts this account "
           "again on the 自動下單 page.")
OLD = re.compile(r"may\s+clear the halt|explicit user instruction", re.I)


def flat(src):
    """Adjacent string literals joined, so a sentence split across lines reads as one."""
    return re.sub(r"\"\s*\n\s*f?\"", "", src)


# every Halted( raise in lib/ — no fixed count, so a new order path (a new venue, a router) is held too
raising = {}
for p in sorted(glob.glob(os.path.join(ROOT, "lib", "*.py"))):
    src = flat(open(p, encoding="utf-8").read())
    for m in re.finditer(r"\bHalted\(", src):
        if "TEMPLATE" in p or src[max(0, m.start() - 6):m.start()] == "class ":
            continue
        raising.setdefault(os.path.relpath(p, ROOT), []).append(src[m.start():m.start() + 900].split("\n    )")[0])
check(len(raising) >= 13, f"found the Halted( raises in lib/ ({len(raising)} files) — an empty scan is a broken scan")
for rel, calls in raising.items():
    for c in calls:
        if "clear" not in c.lower() and "resume" not in c.lower():
            continue
        check(not OLD.search(c) and RESUME in c, f"{rel}: a Halted( that talks about clearing says only the user resumes")
        if c.startswith('Halted(\n        f"account {owner} is paused'):
            check(c.find(ACCOUNT) > c.find(RESUME) >= 0 and EXCEPTION not in c,
                  f"{rel}: the account-level text says the tool does not lift an account's pause, the user starts it")
        else:
            check(c.find(EXCEPTION) > c.find(RESUME) >= 0 and ACCOUNT not in c,
                  f"{rel}: …and then names the one exception, the user's own program through lib.halt_release")
n_resume = sum(c.count(RESUME) for calls in raising.values() for c in calls)
n_exception = sum(c.count(EXCEPTION) for calls in raising.values() for c in calls)
n_account = sum(c.count(ACCOUNT) for calls in raising.values() for c in calls)
check(n_resume == 15 and n_exception == 14 and n_account == 1,
      f"15 refusal texts say only the user resumes: 14 machine-level ones name the exception, the account-level "
      f"one says the tool does not lift it ({n_resume}, {n_exception}, {n_account})")
for p in sorted(glob.glob(os.path.join(ROOT, "lib", "*.py"))):
    rel = os.path.relpath(p, ROOT)
    check(not re.search(r"may\s+clear the halt", flat(open(p, encoding="utf-8").read()), re.I),
          f"{rel}: no 'may clear the halt' anywhere (docstrings and comments too)")

import lib.guard as guard  # noqa: E402
mod = guard.__doc__ or ""
check("啟動下單" in mod and "explicit user instruction" not in mod and "even when the user asks" in mod.replace("\n", " ")
      .replace("not even when the user asks it to", "even when the user asks"),
      "lib/guard.py module docstring: only the user's 啟動下單 clears it, not even when asked (clear_halt_for keeps its own rule)")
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
trap = [l for l in libmd.splitlines() if l.startswith("| `lib/guard.py` |")]
check(len(trap) == 1 and "even when the user asks" in trap[0] and "Clear only on explicit user instruction" not in trap[0],
      "references/lib.md › pitfalls: the lib/guard.py row says never clear it, even when asked")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
