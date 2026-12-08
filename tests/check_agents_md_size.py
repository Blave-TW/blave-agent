"""Minimal check: AGENTS.md does not grow past its size cap (spec blave-vs-general-fixes §2).

The whole file goes into the system prompt every turn on the Blave runtime (the user's credit on
Blave AI) and is longer than a BYO client's single tool output, so every added sentence costs on
both sides. The cap is the size when the check landed (UTF-8 decoded characters); it only stops
new growth, it never asks the file to shrink.

Run: cd blave-agent && .venv/bin/python tests/check_agents_md_size.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAP = 41603   # characters; raising it needs Wei's OK, with the reason in the commit message

n = len(open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8").read())
if n > CAP:
    print(f"  FAIL  AGENTS.md is {n} characters, over the cap of {CAP} by {n - CAP}.\n"
          "        Two ways out:\n"
          "        1. Move as many characters out into references/ (AGENTS.md keeps the trigger and a pointer).\n"
          "           Never move: a sentence a test pins; a sentence carrying a prohibition (never / NEVER / 不);\n"
          "           a section name or bold sentence lead that `git grep -E \"AGENTS\\.md`? ?(›|§)\"` points back to.\n"
          "        2. Raise CAP in this file — only with Wei's OK, the reason written in the commit message.")
    sys.exit(1)
print(f"  PASS  AGENTS.md {n} characters ≤ cap {CAP} ({CAP - n} left)")
