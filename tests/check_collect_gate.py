"""lib/collect.py's static gate (spec data-sources-scripts §7.2, acceptance B3), run under the interpreter the desktop app
ships (shell/vendor/python-*): the gate walks real module objects, and the closure check below must see the same
modules the child will have (稽核 P1-1: the bundled 3.12 differs from a dev venv). Started with any other python, it
re-runs itself under the bundled one; no bundled interpreter here = red (fetch it with shell/fetch-python.sh, or set
BLAVE_VENDOR_PYTHON).

Run: cd blave-agent && .venv/bin/python tests/check_collect_gate.py
"""
import os
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import _vendor_python  # noqa: E402

VENDOR = _vendor_python.find()
if not VENDOR:
    print("  FAIL  no bundled interpreter (shell/vendor/python-*): run shell/fetch-python.sh or set BLAVE_VENDOR_PYTHON")
    sys.exit(1)
if os.path.realpath(sys.executable) != os.path.realpath(VENDOR) and not os.environ.get("_BLAVE_GATE_CHILD"):
    sys.exit(subprocess.run([VENDOR, "-I", os.path.abspath(__file__)], env={**os.environ, "_BLAVE_GATE_CHILD": "1"}).returncode)
sys.path.insert(0, ROOT)
import lib.collect as C  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


print(f"  (python {sys.version.split()[0]} at {sys.executable})")
GOOD = b'''import csv, re, json
from io import StringIO
from datetime import date, datetime, timedelta

BASE = "https://www.taifex.com.tw/data"


def requests(today):
    return [{"method": "GET", "url": BASE, "params": {"d": today.isoformat()}}]


def parse(responses):
    rows = []
    for r in csv.reader(StringIO(responses[0]["text"] or "")):
        if len(r) < 2:
            continue
        d = datetime.strptime(r[0], "%Y/%m/%d").date()
        rows.append({"date": d.isoformat(), "values": {"net_oi": float(r[1].replace(",", ""))}})
    return rows
'''
DOMS = ["www.taifex.com.tw"]

# ── B3: the gate ──────────────────────────────────────────────────────────────


def gate(src, doms=DOMS, keys=()):
    return C.gate(src.encode() if isinstance(src, str) else src, doms, keys)


SHELL = "def requests(today):\n    return []\n\n\ndef parse(responses):\n    return []\n"
check(gate(GOOD) == [], "B3: a script using only csv, re, json passes")
check(gate(SHELL) == [], "B3: the two functions alone pass")
REFUSED = {
    "import os": "import os\n" + SHELL,
    "import urllib": "import urllib\n" + SHELL,
    "import string (M1)": "import string\n" + SHELL,
    "import statistics (M1)": "import statistics\n" + SHELL,
    "from io import BytesIO": "from io import BytesIO\n" + SHELL,
    "open(": SHELL + "x = 1\n\n\ndef f(a):\n    return open(a)\n",
    "getattr(": SHELL + "\n\ndef f(a):\n    return getattr(a, 'x')\n",
    ".getattr": "import re\n" + SHELL + "\n\ndef f(a):\n    return re.enum.bltns.getattr\n",
    "__class__": SHELL + "\n\ndef f(a):\n    return a.__class__\n",
    "from x import *": "from json import *\n" + SHELL,
    "class": SHELL + "\n\nclass P:\n    pass\n",
    "class inside a function": SHELL + "\n\ndef f(a):\n    class P:\n        pass\n    return P\n",
    "lambda yield-free generator .cr_frame": SHELL + "\n\ndef f(a):\n    return a.cr_frame\n",
    "yield": SHELL + "\n\ndef f(a):\n    yield a\n",
    "string with __": SHELL + "\n\ndef f(a):\n    return a['__globals__']\n",
    "f-string with __": SHELL + "\n\ndef f(a):\n    return f'__{a}'\n",
    "module alias m = re": "import re\n" + SHELL + "\n\ndef f(a):\n    m = re\n    return m\n",
    "module as argument": "import re\n" + SHELL + "\n\ndef f(a):\n    return len(re)\n",
    "import re as r": "import re as r\n" + SHELL,
    "host not in domains": SHELL + "\nU = 'https://evil.example.com/x'\n",
    "http://": SHELL + "\nU = 'http://www.taifex.com.tw/x'\n",
    "requests missing": "def parse(responses):\n    return []\n",
    "parse missing": "def requests(today):\n    return []\n",
    "two arguments": "def requests(today, x):\n    return []\n\n\ndef parse(responses):\n    return []\n",
    "M1 re.enum.bltns.getattr": "import re\n" + SHELL + "\n\ndef f(a):\n    g = re.enum.bltns\n    return g\n",
    "M1 collections.abc.sys.modules": "import collections\n" + SHELL + "\n\ndef f(a):\n    return collections.abc.sys.modules['os']\n",
    "M1 gi_frame.f_builtins": SHELL + "\n\ndef f(a):\n    return (x for x in [1]).gi_frame.f_builtins['open']\n",
    "M1 Formatter().get_field": "import json\n" + SHELL + "\n\ndef f(a):\n    return json.decoder\n",
    "M1 get_field attribute": SHELL + "\n\ndef f(a):\n    return a.get_field('0.x', [], {})\n",
    "str.format": SHELL + "\n\ndef f(a):\n    return '{0.x}'.format(a)\n",
    "global": SHELL + "\nX = 1\n\n\ndef f(a):\n    global X\n    return X\n",
    "async def": SHELL + "\n\nasync def f(a):\n    return a\n",
    "top-level call": SHELL + "\nX = len('a')\n",
    "import inside a function": SHELL + "\n\ndef f(a):\n    import json\n    return json\n",
    "__builtins__ name": SHELL + "\n\ndef f(a):\n    return __builtins__\n",
    "lambda .tb_frame": SHELL + "\n\ndef f(a):\n    return a.tb_frame\n",
    "from datetime import sys-like module": "from html import parser\n" + SHELL,
    # 稽核 P1-1: a function's module globals copied in by attribute name, the dunder built at run time
    "P1 functools.update_wrapper": "import functools, collections\n" + SHELL + "\n\ndef f(a):\n    u = '_' * 2\n    functools.update_wrapper(f, collections.namedtuple, assigned=(), updated=(u + 'globals' + u,))\n    return f\n",
    "P1 from functools import wraps": "from functools import wraps\n" + SHELL,
    "P1 from functools import update_wrapper": "from functools import update_wrapper\n" + SHELL,
    "P1 .meta_path": SHELL + "\n\ndef f(a):\n    return a.meta_path[0]\n",
}
for label, src in REFUSED.items():
    check(bool(gate(src)), f"B3 refused: {label}")
check(bool(gate(GOOD, keys=["SuperSecretValue123"])) is False, "B3: key literal rule passes a script without the value")
check(bool(gate(SHELL + "\nK = 'SuperSecretValue123'\n", keys=["SuperSecretValue123"])),
      "B3 refused: a .env DATA_ value written as a literal")
check(all("SuperSecretValue123" not in m for _, m in gate(SHELL + "\nK = 'SuperSecretValue123'\n", keys=["SuperSecretValue123"])),
      "B3: the refusal never repeats the key value")
PASSING = {
    "html.parser declared submodule": "import html.parser\n" + SHELL + "\n\ndef f(a):\n    p = html.parser.HTMLParser()\n    return p\n",
    "from html.parser import HTMLParser": "from html.parser import HTMLParser\n" + SHELL,
    "from io import StringIO": "from io import StringIO\n" + SHELL,
    "datetime.datetime.strptime": "import datetime\n" + SHELL + "\n\ndef f(a):\n    return datetime.datetime.strptime(a, '%Y')\n",
    "builtin format()": SHELL + "\n\ndef f(a):\n    return format(a, ',')\n",
    "f-string": SHELL + "\n\ndef f(a):\n    return f'{a:,}'\n",
    "url on a confirmed host": SHELL + "\nU = 'https://www.taifex.com.tw/x?y=1'\n",
    "_private local name": SHELL + "\n\ndef f(a):\n    _x = a\n    return _x\n",
}
for label, src in PASSING.items():
    check(gate(src) == [], f"B3 passes: {label}" + (f" — {gate(src)}" if gate(src) else ""))
# 稽核複審 P1: every identifier stored as a plain str in the AST is checked, not only Name / Attribute / arg / keyword.
# Checked with the node-type ban switched off, so each field rule stands on its own (3.12 ASDL identifier fields).
saved_nodes = C.BAD_NODES
C.BAD_NODES = ()
FIELDS = {
    "MatchClass.kwd_attrs": "def requests(today):\n    match today:\n        case C(__globals__=g):\n            pass\n    return []\n",
    "MatchClass.kwd_attrs (frame prefix)": "def requests(today):\n    match today:\n        case C(gi_frame=g):\n            pass\n    return []\n",
    "MatchAs.name": "def requests(today):\n    match today:\n        case __g:\n            pass\n    return []\n",
    "MatchStar.name": "def requests(today):\n    match today:\n        case [*__g]:\n            pass\n    return []\n",
    "MatchMapping.rest": "def requests(today):\n    match today:\n        case {**__g}:\n            pass\n    return []\n",
    "ExceptHandler.name": "def requests(today):\n    try:\n        pass\n    except ValueError as __e:\n        pass\n    return []\n",
    "TypeVar.name": "def requests[__T](today):\n    return []\n",
    "ParamSpec.name": "def requests[**__P](today):\n    return []\n",
    "TypeVarTuple.name": "def requests[*__Ts](today):\n    return []\n",
    "Global.names": "def requests(today):\n    global __g\n    return []\n",
    "FunctionDef.name": "def requests(today):\n    def __f():\n        pass\n    return []\n",
    "alias.asname": "from datetime import date as __d\n",
}
for label, src in FIELDS.items():
    probs = gate(src + "\n\ndef parse(responses):\n    return []\n")
    want = label.split(" ")[0]
    check(any(want in m for _, m in probs), f"複審 P1 identifier field {label} → refused on its own ({probs[:1]})")
C.BAD_NODES = saved_nodes
for label, src in (("match statement", "def requests(today):\n    match today:\n        case 1:\n            pass\n    return []\n"),
                   ("type parameter", "def requests[T](today):\n    return []\n"),
                   ("type alias", "type X = int\n\n\ndef requests(today):\n    return []\n")):
    probs = gate(src + "\n\ndef parse(responses):\n    return []\n")
    check(any("is not allowed (no class" in m for _, m in probs), f"複審 P1: a {label} with harmless names is refused as syntax ({probs[:1]})")
check(gate("def requests(today):\n    try:\n        pass\n    except ValueError as e:\n        pass\n    return []\n\n\ndef parse(responses):\n    return []\n") == [],
      "a plain except … as e still passes")
probs = gate("import os\n" + SHELL)
check(probs and probs[0][0] == 1 and "import os" in probs[0][1], "B3: a refusal names the line and the rule")

# The closure (§7.2): walking only names the gate lets through — no underscore, no blacklisted name, no
# frame-object prefix, never a module except a declared submodule — from every allowed module and every name
# they export, nothing reaches sys / builtins / os / types / codecs / importlib / socket. A Python upgrade
# that adds such a path turns this red first.
import importlib as _il

FORBIDDEN = {"sys", "builtins", "os", "types", "codecs", "importlib", "socket", "posix", "nt", "subprocess", "ctypes",
             "io", "_io", "marshal", "pickle", "gc", "inspect"}
seen, frontier, reached = set(), [], []
for name in C.ALLOWED_IMPORTS:
    m = _il.import_module(name)
    frontier.append((name, m))
for mod, names in C.FROM_ONLY.items():
    for n in names:
        frontier.append((f"{mod}.{n}", getattr(_il.import_module(mod), n)))
for depth in range(5):
    nxt = []
    for path, obj in frontier:
        if id(obj) in seen:
            continue
        seen.add(id(obj))
        try:
            attrs = dir(obj)
        except Exception:
            continue
        for a in attrs:
            if C._bad_name(a, attr=True):
                continue
            try:
                v = getattr(obj, a)
            except Exception:
                continue
            p = f"{path}.{a}"
            if isinstance(v, types.ModuleType):
                if p in C.DECLARED_SUBMODULES or (path == "html" and a == "parser"):
                    nxt.append((p, v))
                    continue
                reached.append((path, a, v.__name__))
                continue
            nxt.append((p, v))
    frontier = nxt
# a module reached from a module root directly (re.enum) is a static chain the gate refuses; one reached through
# a non-module object (a class, a function) would be a dynamic path the gate cannot see
dyn = [f"{p}.{a}" for p, a, n in reached if p not in C.ALLOWED_IMPORTS]
check(not dyn, f"B3 closure: no module is reachable through a non-module object ({dyn[:3]})")
check(not [x for x in reached if x[0] not in C.ALLOWED_IMPORTS and x[2].split(".")[0] in FORBIDDEN],
      "B3 closure: sys / builtins / os / types / codecs / importlib / socket unreachable without a refused module chain")
check(len(seen) > 500, f"B3 closure: the walk covered the allowed modules ({len(seen)} objects, {sys.version.split()[0]})")



print(f"\n{'all ok' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
