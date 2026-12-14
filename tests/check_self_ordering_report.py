"""The portfolio report carries `self_ordering` (spec trade-header-simplify-2026-12-14 §4 R3): whether any
strategy on the machine places its own orders. The web shows 解除暫停 only when it is true; the desktop's
cloud view reads the same field. The detector is the desktop's main.js stratSelfOrdering, ported: one case
list runs through both, so the two cannot drift.

Run: cd blave-agent && .venv/bin/python tests/check_self_ordering_report.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="self-ordering-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "state"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))

import portfolio_reporter as pr  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


CASES = [
    ("from lib.order_binance import place_order\n", True),
    ("import lib.execute\n", True),
    ("x = lib.order_okx.place(1)\n", True),
    ("from lib import data, execute\n", True),
    ("from lib import (\n    data,\n    order_bitget,\n)\n", True),
    ("from lib import data, \\\n    execute\n", True),
    ("# from lib.order_binance import place_order\nfrom lib import data\n", False),
    ("from lib import data\nfrom lib.strategy import run\n", False),
    ("from lib.executor_notes import x\n", False),
    ("import lib.orders\n", False),
    ("s = 'nothing here'\n", False),
    ("", False),
    ("x = 1\n中lib.execute.run()\n", True),   # \b 只認 ASCII(同 JS):中文字緊貼也算詞界
]

node = shutil.which("node")
main_js = open(os.path.join(ROOT, "shell", "main.js"), encoding="utf-8").read()
re_line = re.search(r"^const SELF_ORDER_RE = .*$", main_js, re.M)
fn = re.search(r"^function stratSelfOrdering\(code\) \{[\s\S]*?^\}", main_js, re.M)
check(bool(re_line and fn), "main.js still has SELF_ORDER_RE and stratSelfOrdering")
js_out = None
if node and re_line and fn:
    prog = (re_line.group(0) + "\n" + fn.group(0) + "\nconst cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
            "process.stdout.write(JSON.stringify(cases.map((c) => stratSelfOrdering(c))));\n")
    js_out = json.loads(subprocess.run([node, "-e", prog], input=json.dumps([c for c, _ in CASES]),
                                       capture_output=True, text=True, check=True).stdout)
check(js_out is not None, "node ran the desktop detector")
for i, (code, want) in enumerate(CASES):
    got = pr.self_ordering_code(code)
    check(got is want, f"case {i}: runtime {got} = expected {want}")
    if js_out is not None:
        check(js_out[i] is want, f"case {i}: desktop {js_out[i]} = expected {want}")


def put(name, files):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(d, exist_ok=True)
    for f, body in files.items():
        with open(os.path.join(d, f), "w", encoding="utf-8") as fh:
            fh.write(body)


try:
    check(pr.self_ordering_any() is False, "no strategies folder: False")
    put("trend", {"strategy.py": "from lib import data\n"})
    check(pr.self_ordering_any() is False, "a strategy that only reads data: False")
    put("trend", {"helpers.py": "from lib.order_binance import place_order\n"})
    check(pr.self_ordering_any() is True, "a helper file in the folder orders: True")
    put("trend", {"helpers.py": "import math\n" + " " * 40})
    check(pr.self_ordering_any() is False, "the helper rewritten without ordering: the cache follows the file")
    put("_scratch", {"strategy.py": "import lib.execute\n"})
    put("loose", {"helpers.py": "import lib.execute\n"})
    check(pr.self_ordering_any() is False, "a `_` folder and a folder without strategy.py do not count")
    put("own", {"strategy.py": "x = 1\n", "bad.py": "x = 2\n"})
    bad = os.path.join(WS, "strategies", "own", "bad.py")
    os.chmod(bad, 0)
    unreadable = not os.access(bad, os.R_OK)
    if unreadable:
        check(pr.self_ordering_any() is True, "a file that cannot be read counts as ordering")
    os.chmod(bad, 0o644)
    check(pr.self_ordering_any() is False, "readable again: False")
    src = open(os.path.join(ROOT, "runtime", "portfolio_reporter.py"), encoding="utf-8").read()
    check('"self_ordering": _self_ordering_safe(),' in src, "build_report writes self_ordering")
    orig = pr.self_ordering_any
    pr.self_ordering_any = lambda: (_ for _ in ()).throw(MemoryError())
    check(pr._self_ordering_safe() is None, "a failing check reports None (unknown), never breaks the report")
    pr.self_ordering_any = orig
    r = pr.build_report()
    check(r.get("self_ordering") is False, f"report field present ({r.get('self_ordering')!r})")
    put("own", {"strategy.py": "from lib.execute import run\n"})
    check(pr.build_report().get("self_ordering") is True, "report field turns True with an ordering strategy")
finally:
    shutil.rmtree(BASE, ignore_errors=True)

print("PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
