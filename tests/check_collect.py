"""lib/collect.py — collection scripts (spec data-sources-scripts-2026-12-03 §5–§10, acceptance B1–B7, B10, B11,
B14, B19 on the lib side). No network: lib.collect._resolve / _http_once are replaced by fakes, a temp workspace
holds userdata/ and tmp/collect/. The child interpreter is real (sys.executable, -I), so the gate, the hook and the
time limits are the shipped ones.

  B19  switch off: every command NOT_OPEN, no child started, nothing fetched
  B14  without BLAVE_AGENT_LOCAL=1 every command refuses (NOT_HERE)
  B3   the gate: one refused and one passing case per rule, the four audit M1 climbs, the attribute closure
  B4   the hook (scripts handed to the child directly, past the gate): files, processes, sockets, ctypes, venv
       C-extension packages, frame climbs refused with PermissionError; strptime / big5 / cp950 / ZoneInfo pass;
       every bad case is shown to get through when the hook is left out (the check itself can fail)
  B5   the parent's fetch: hosts, https, private / NAT64 addresses, redirects, 21st request, host gap, proxy env,
       keys only where confirmed, keys dropped across hosts, refused headers, empty list, DNS to 10.x = failed,
       the 40 s budget, no key value in try.json or in what the child receives
  B6   15 s child limit, 6 MB output, cron */5, the 21st job
  B1/B2/B7  draft → try → show-draft → enable (hash bound; changed after the try → DRAFT_CHANGED; agent turn
       refused); changed collect.py → changed; stricter gate → gate; reconfirm
  B10/B11  add_collected guards and known_at

Run: cd blave-agent && .venv/bin/python tests/check_collect.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import lib.collect as C
import lib.userdata as U

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _vendor_python  # noqa: E402

fails = 0
# Every child here runs under the interpreter the app ships (稽核 P1-1: its built-in modules — _posixsubprocess,
# _socket, _ctypes … — are not the dev venv's .so files). In the app the child is the venv python built on it.
VENDOR = _vendor_python.find()
if not VENDOR:
    print("  FAIL  no bundled interpreter (shell/vendor/python-*): run shell/fetch-python.sh or set BLAVE_VENDOR_PYTHON")
    sys.exit(1)
C._python = lambda: VENDOR
print(f"  (children run under {VENDOR})")


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


def code_of(fn, *a, **k):
    try:
        fn(*a, **k)
    except (C.CollectError, U.UserDataError) as e:
        return e.code
    except U.UserDataNotHere:
        return "NOT_HERE"
    return None


WS = Path(tempfile.mkdtemp(prefix="collect-", dir=os.environ.get("SCRATCHPAD") or None))
U.ROOT = WS
for k in ("BLAVE_SCHEDULED_RUN", "BLAVE_SCHEDULED_JOB", "BLAVE_STRATEGY_RUN", "BLAVE_TURN_ID", "BLAVE_COLLECT_JOB",
          "BLAVE_CHAT_SID"):
    os.environ.pop(k, None)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
TPE = timezone(timedelta(hours=8))
CLOCK = [datetime(2026, 12, 3, 16, 0, tzinfo=TPE)]
U._now = lambda tz: CLOCK[0]

SPAWNED = []
_real_popen = subprocess.Popen


class _CountingPopen(_real_popen):
    def __init__(self, *a, **k):
        SPAWNED.append(a[0] if a else k.get("args"))
        super().__init__(*a, **k)


subprocess.Popen = _CountingPopen

# ── fake network ──────────────────────────────────────────────────────────────
NET = {"dns": {}, "pages": {}, "calls": []}


def fake_resolve(host):
    NET["calls"].append(("dns", host))
    v = NET["dns"].get(host, ["93.184.216.34"])
    if v == "fail":
        raise OSError("nxdomain")
    return v


def fake_http(host, ip, method, target, headers, body, timeout, deadline):
    NET["calls"].append(("http", host, ip, method, target, dict(headers), body, time.monotonic()))
    page = NET["pages"].get((host, target.split("?")[0]), (200, {"content-type": "text/plain"}, b"2026/12/02,5\n"))
    if callable(page):
        page = page(host, target, headers, body, timeout)
    return page


REAL_HTTP_ONCE = C._http_once
# the Taiwan market calendar goes through lib.data to Blave's api: never from a test (stubbed; its own check below
# replaces lib.data.fetch_twstock_holidays instead)
REAL_REFRESH_CAL = C.refresh_tw_calendar
C.refresh_tw_calendar = lambda: None
C.tw_trading_day = lambda d: None
C._resolve = fake_resolve
C._http_once = fake_http


def reset_net():
    NET["dns"].clear()
    NET["pages"].clear()
    NET["calls"].clear()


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


def env_file(text):
    (WS / ".env").write_text(text, encoding="utf-8")


env_file("")


# ── B19: the switch ───────────────────────────────────────────────────────────
check(U.ENABLED is False, "B19: lib.userdata.ENABLED is off by default (lib.collect follows it)")
n0 = len(SPAWNED)
for args in (["new"], ["try", "cd_aaaaaaaaaaaa"], ["show-draft", "cd_aaaaaaaaaaaa"], ["discard", "cd_aaaaaaaaaaaa"],
             ["draft", "cd_aaaaaaaaaaaa", "--name", "x"], ["run", "ud_aaaaaaaa"], ["pause", "ud_aaaaaaaa"],
             ["resume", "ud_aaaaaaaa"], ["log", "ud_aaaaaaaa"],
             ["enable", "cd_aaaaaaaaaaaa", "--expect-sha", "0" * 64, "--expect-draft-sha", "0" * 64],
             ["reconfirm", "ud_aaaaaaaa", "cd_aaaaaaaaaaaa", "--expect-sha", "0" * 64, "--expect-draft-sha", "0" * 64]):
    check(code_of(C._cmd, args) == "NOT_OPEN", f"B19 switch off: {args[0]} → NOT_OPEN")
check(len(SPAWNED) == n0 and not NET["calls"] and not (WS / "tmp").exists() and not (WS / "userdata").exists(),
      "B19 switch off: no child started, nothing fetched, no folder made")
U.ENABLED = True

# ── B14: cloud ────────────────────────────────────────────────────────────────
os.environ.pop("BLAVE_AGENT_LOCAL")
for args in (["new"], ["try", "cd_aaaaaaaaaaaa"], ["run", "ud_aaaaaaaa"], ["log", "ud_aaaaaaaa"],
             ["enable", "cd_aaaaaaaaaaaa", "--expect-sha", "0" * 64, "--expect-draft-sha", "0" * 64]):
    check(code_of(C._cmd, args) == "NOT_HERE", f"B14 not this computer: {args[0]} → NOT_HERE")
try:
    C._cmd(["new"])
except U.UserDataNotHere as e:
    check("雲端主機還不能" in str(e) and "crontab" in str(e), "B14: the refusal says desktop only and not to set up a crontab")
os.environ["BLAVE_AGENT_LOCAL"] = "1"

# ── B3: the gate → tests/check_collect_gate.py (runs under the bundled interpreter) ──

# ── B4: the hook (bad scripts straight to the child, past the gate) ───────────
def child(src, mode="requests", payload=None, boot=None):
    if boot is not None:
        saved = C.boot_code
        C.boot_code = lambda limit=C.CHILD_S: boot
    try:
        return C.run_child(mode, src.encode(), payload or {"today": "2026-12-03"})
    finally:
        if boot is not None:
            C.boot_code = saved


B = 're.__builtins__'
SECRET_FILE = WS / ".env"
env_file("DATA_FOO_KEY=topsecretvalue987\n")
BAD = {
    "read .env": f"import re\ndef requests(today):\n    return {B}['open']({str(SECRET_FILE)!r}).read()\ndef parse(r):\n    return []\n",
    "write a file": f"import re\ndef requests(today):\n    {B}['open']('x.txt', 'w').write('x')\n    return []\ndef parse(r):\n    return []\n",
    "os.truncate": f"import re\ndef requests(today):\n    {B}['__import__']('os').truncate({str(SECRET_FILE)!r}, 0)\n    return []\ndef parse(r):\n    return []\n",
    "os.listdir": f"import re\ndef requests(today):\n    return {B}['__import__']('os').listdir('/')\ndef parse(r):\n    return []\n",
    "start a process": f"import re\ndef requests(today):\n    {B}['__import__']('os').system('true')\n    return []\ndef parse(r):\n    return []\n",
    "subprocess": f"import re\ndef requests(today):\n    {B}['__import__']('subprocess').run(['true'])\n    return []\ndef parse(r):\n    return []\n",
    "socket.socket()": f"import re\ndef requests(today):\n    {B}['__import__']('socket').socket()\n    return []\ndef parse(r):\n    return []\n",
    "gethostbyname": f"import re\ndef requests(today):\n    {B}['__import__']('socket').gethostbyname('example.com')\n    return []\ndef parse(r):\n    return []\n",
    "sendto": f"import re\ndef requests(today):\n    s = {B}['__import__']('_socket')\n    s.socket(2, 2).sendto(b'x', ('1.1.1.1', 53))\n    return []\ndef parse(r):\n    return []\n",
    "import ctypes": f"import re\ndef requests(today):\n    {B}['__import__']('ctypes')\n    return []\ndef parse(r):\n    return []\n",
    "__import__ pyarrow.fs": f"import re\ndef requests(today):\n    {B}['__import__']('pyarrow.fs')\n    return []\ndef parse(r):\n    return []\n",
    "__import__ curl_cffi": f"import re\ndef requests(today):\n    {B}['__import__']('curl_cffi')\n    return []\ndef parse(r):\n    return []\n",
    "gi_frame (object.__getattr__)": "def requests(today):\n    g = (x for x in [1])\n    return str(g.gi_frame)\ndef parse(r):\n    return []\n",
    "sys._getframe": f"import re\ndef requests(today):\n    return str({B}['__import__']('sys')._getframe())\ndef parse(r):\n    return []\n",
    "read /etc/hosts": f"import re\ndef requests(today):\n    return {B}['open']('/etc/hosts').read()\ndef parse(r):\n    return []\n",
    "exec a second time": f"import re\ndef requests(today):\n    {B}['exec']('x = 1')\n    return []\ndef parse(r):\n    return []\n",
    "compile": f"import re\ndef requests(today):\n    {B}['compile']('1', 'x', 'eval')\n    return []\ndef parse(r):\n    return []\n",
}
results = {label: child(src) for label, src in BAD.items()}
for label, r in results.items():
    check(r["status"] == "blocked", f"B4 hook: {label} → blocked (got {r['status']}: {r['err'][:80]})")
r = child(f"import re\ndef requests(today):\n    try:\n        {B}['open']({str(SECRET_FILE)!r})\n    except BaseException as e:\n"
          f"        return [type(e).__name__]\ndef parse(r):\n    return []\n")
check(r["status"] == "blocked" and C.BLOCK_MARK in r["stderr"],
      "B4: a refusal caught by the script is still recorded (the stderr mark) → blocked")
r2 = C.run_child("requests", (f"import re\ndef requests(today):\n    try:\n        {B}['open']({str(SECRET_FILE)!r})\n"
                               f"    except PermissionError:\n        return ['PermissionError']\n    return ['other']\n"
                               f"def parse(r):\n    return []\n").encode(), {"today": "2026-12-03"})
check(r2["stderr"].count(C.BLOCK_MARK) == 1, "B4: the refusal raises PermissionError (the script's except PermissionError catches it)")
# the check can fail: the same scripts without the hook are NOT blocked
NOHOOK = C.boot_code().replace("    sys.addaudithook(make(", "    (make(")
unhooked = {label: child(src, boot=NOHOOK) for label, src in BAD.items()
            if label in ("read .env", "os.listdir", "socket.socket()", "import ctypes", "gi_frame (object.__getattr__)", "read /etc/hosts")}
check(all(r["status"] != "blocked" for r in unhooked.values()),
      "B4 meta: without the hook those cases get through (so the checks above fail if the hook is gone): "
      + ", ".join(f"{k}={v['status']}" for k, v in unhooked.items()))
check("topsecretvalue987" in (unhooked["read .env"]["out"] or ""), "B4 meta: unhooked, the script really reads .env")
# The hook itself, event by event (the child scripts above cannot reach some events without tripping an earlier
# one — an import, a compile — so the whitelist is also checked directly): the hook factory from the shipped
# boot code, built with the same arguments the child uses.
import re as _re
_boot = C.boot_code()
_make_src = _re.search(r"\n    def make\(.*?\n        return hook\n", _boot, _re.S).group(0)
_ns = {}
exec("import os\n" + "\n".join(l[4:] for l in _make_src.splitlines()), _ns)
import zoneinfo as _zi
_tzfile = next((os.path.join(p, "UTC") for p in _zi.TZPATH if os.path.exists(os.path.join(p, "UTC"))), None)
_written = []
_hook = _ns["make"](frozenset([_tzfile]), frozenset(C.ALLOWED_EVENTS), _written.append, [1], type, str, int, tuple, len, PermissionError)


def hook_refuses(event, args=()):
    try:
        _hook(event, args)
    except PermissionError:
        return True
    return False


check(not hook_refuses("exec", ("code",)), "B4 hook unit: the one exec of the script passes")
check(hook_refuses("exec", ("code",)), "B4 hook unit: a second exec is refused (the permit is used up)")
for ev, args in (("import", ("socket", None, None, None, None)), ("compile", (b"1", "x")), ("socket.__new__", (None, 2, 1, 0)),
                 ("socket.connect", (None, ("1.1.1.1", 443))), ("socket.getaddrinfo", ("a", 443, 0, 0, 0)),
                 ("socket.gethostbyname", ("a",)), ("socket.sendto", (None, ("1.1.1.1", 53))), ("os.system", (b"true",)),
                 ("subprocess.Popen", ("true", [], None, None)), ("object.__getattr__", (None, "gi_frame")),
                 ("sys._getframe", (None,)), ("ctypes.dlopen", ("libc",)), ("marshal.loads", (b"",)),
                 ("os.listdir", (".",)), ("os.remove", ("x", None)), ("os.truncate", ("x", 0)), ("os.putenv", ("A", "B")),
                 ("open", ("/etc/hosts", "r", 0)), ("open", (str(SECRET_FILE), "r", 0)), ("open", (3, "r", 0)),
                 ("open", (_tzfile, "a", 0)), ("open", (_tzfile, "w", 0)), ("open", (_tzfile, None, os.O_WRONLY)),
                 ("open", (_tzfile, None, os.O_RDWR | os.O_CREAT))):
    check(hook_refuses(ev, args), f"B4 hook unit: {ev} {str(args[:2])[:50]} → refused")
check(not hook_refuses("open", (_tzfile, "rb", 0)) and not hook_refuses("open", (_tzfile, None, os.O_RDONLY))
      and not hook_refuses("time.sleep", (0.1,)), "B4 hook unit: read-only open of a tz file and time.sleep pass")
check(len(_written) >= 20 and all(C.BLOCK_MARK in w for w in _written), "B4 hook unit: every refusal writes the mark")
r = child(f"import re\ndef requests(today):\n    {B}['open']({_tzfile!r}, 'a')\n    return []\ndef parse(r):\n    return []\n")
check(r["status"] == "blocked", "B4: opening a tz file for writing → blocked (refused by the hook, not by the OS)")

POS = '''import re
from datetime import datetime
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
import time


def requests(today):
    return []


def parse(responses):
    out = []
    p = HTMLParser()
    p.handle_data = lambda s: out.append(s)
    p.feed("<td>1</td>")
    a = datetime.strptime("2026/12/01", "%Y/%m/%d").date().isoformat()
    b = "\\u4e2d\\u6587".encode("big5").decode("big5")
    c = "\\u4e2d".encode("cp950").decode("cp950")
    z = datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Taipei")).isoformat()
    ny = str(ZoneInfo("America/New_York"))
    time.sleep(0.01)
    return [{"date": a, "values": {"v": 1}}, b, c, z, ny, out]
'''
r = child(POS, "parse", {"responses": []})
check(r["status"] == "ok" and r["out"][0]["date"] == "2026-12-01" and r["out"][1] == "中文",
      f"B4 positive: strptime, big5, cp950, ZoneInfo, HTMLParser instance, time.sleep under the hook ({r['err'][:120]})")
check(C.BLOCK_MARK not in r["stderr"], "B4 positive: no event outside the whitelist was raised by the legitimate script")

# builtins inside the script are a short list: a bare open( (past the gate) never even reaches the hook
r = child("def requests(today):\n    return open('/etc/hosts').read()\ndef parse(r):\n    return []\n")
check(r["status"] == "failed" and "NameError" in r["err"] and C.BLOCK_MARK not in r["stderr"],
      f"B4: a bare open() past the gate → NameError (the script's builtins have no open), not even an event ({r['err'][:80]})")
r = child("import os\ndef requests(today):\n    return []\ndef parse(r):\n    return []\n")
check(r["status"] == "failed" and "ImportError" in r["err"] and C.BLOCK_MARK not in r["stderr"],
      "B4: import os past the gate → ImportError from the script's own __import__ (only the preloaded allowed modules)")

# the child's environment is the small allowlist: no DATA_ keys, no BLAVE_*, nothing else (spec §7.4)
os.environ["DATA_ENVLEAK_KEY"] = "envleakvalue123"
os.environ["BLAVE_TURN_ID"] = "t_env"
r = child(f"import re\ndef requests(today):\n    return sorted({B}['__import__']('os').environ)\ndef parse(r):\n    return []\n")
os.environ.pop("DATA_ENVLEAK_KEY")
os.environ.pop("BLAVE_TURN_ID")
allowed_env = {"PATH", "LANG", "TMPDIR", "SystemRoot", "SYSTEMDRIVE", "PATHEXT", "TEMP", "TMP", "COMSPEC", "__CF_USER_TEXT_ENCODING", "LC_CTYPE"}
check(r["status"] == "ok" and not [k for k in r["out"] if k.startswith(("DATA_", "BLAVE_"))] and set(r["out"]) <= allowed_env,
      f"B5/§7.4: the child's environment holds only the allowlist ({r['out']})")

# ── P1-1 regression (稽核): the update_wrapper → meta_path → create_module → fork_exec chain, and the other ways
# a script past the gate could load a built-in module or reach a process without an audit event ──
MARKF = WS / "escaped"
GRAB = """import functools, collections


def _grab():
    u = "_" * 2
    functools.update_wrapper(_grab, collections.namedtuple, assigned=(), updated=(u + "globals" + u,))
    functools.update_wrapper(_grab, _sys.meta_path[-1].invalidate_caches, assigned=(), updated=(u + "globals" + u,))
"""
CHAIN = GRAB + f"""

def requests(today):
    _grab()
    spec = _bootstrap.ModuleSpec("_posixsubprocess", _sys.meta_path[0])
    ps = _sys.meta_path[0].create_module(spec)
    r, w = _os.pipe()
    ps.fork_exec([b"/usr/bin/touch", {str(MARKF).encode()!r}], [b"/usr/bin/touch"], True, (w,), None, None,
                 -1, -1, -1, -1, -1, -1, r, w, True, False, -1, None, None, None, -1, None, False)
    return ["spawned"]


def parse(responses):
    return []
"""


def escaped(boot=None):
    if MARKF.exists():
        MARKF.unlink()
    r = child(CHAIN, boot=boot)
    time.sleep(0.4)
    return MARKF.exists(), r


BOOT_OK = C.boot_code()
NO_DEL = BOOT_OK.replace("            delattr(_imp, n)", "            pass")
NO_DEL_NO_HOOK = NO_DEL.replace("    sys.addaudithook(make(", "    (make(")
if os.name != "nt":
    esc, r = escaped()
    check(not esc and r["status"] in ("failed", "blocked") and "create_builtin" in r["err"],
          f"P1-1: the audited chain (update_wrapper → meta_path → create_module → fork_exec) starts nothing ({r['status']}: {r['err'][:90]})")
    esc_meta, _ = escaped(NO_DEL)
    check(esc_meta, "P1-1 meta: with the hook but without removing _imp's loaders, the same chain does start a process "
                    "(so the check above fails if the removal is gone)")
    esc_meta2, _ = escaped(NO_DEL_NO_HOOK)
    check(esc_meta2, "P1-1 meta: with neither, it starts one too")
# every built-in module of the bundled interpreter that is not already loaded: none loads without an event
BUILTINS = GRAB + """

def requests(today):
    _grab()
    imp = _sys.meta_path[0]
    loaded, tried = [], []
    for name in _sys.builtin_module_names:
        if name in _sys.modules:
            continue
        tried.append(name)
        try:
            imp.create_module(_bootstrap.ModuleSpec(name, imp))
            loaded.append(name)
        except Exception:
            pass
    left = [n for n in ("_ctypes", "_posixsubprocess", "_socket", "_testinternalcapi", "_xxsubinterpreters", "gc", "select", "mmap")
            if n in _sys.modules]
    return [loaded, tried, left, len(_sys.builtin_module_names)]


def parse(responses):
    return []
"""
r = child(BUILTINS)
out = r["out"] or [None, [], None, 0]
check(r["status"] == "ok" and out[0] == [] and len(out[1]) >= 40 and out[2] == [],
      f"P1-1: none of the {out[3]} built-in modules ({len(out[1])} not preloaded, incl. _ctypes, _posixsubprocess, _socket, "
      f"_testinternalcapi, _xxsubinterpreters) loads without an event; none of those is preloaded ({r['status']} {out[0]} {out[2]})")
check(all(n in out[1] for n in ("_posixsubprocess", "_socket")), "P1-1: the dangerous ones were really among those tried")
REDTEAM = {
    "gc.get_objects": "\n    return len(_sys.modules['builtins'].__import__('gc').get_objects())",
    # FrozenImporter.create_module hands back an EMPTY module of that name (no fork_exec): only a real one counts
    "object.__subclasses__ → any create_module → fork_exec": (
        "\n    G = _sys.modules['builtins'].getattr\n    base = G(G((), '_' * 2 + 'class' + '_' * 2), '_' * 2 + 'base' + '_' * 2)"
        "\n    got = []\n    for c in G(base, '_' * 2 + 'subclasses' + '_' * 2)():"
        "\n        if 'create_module' in G(c, '_' * 2 + 'dict' + '_' * 2):"
        "\n            try:\n                got.append(G(c.create_module(_bootstrap.ModuleSpec('_posixsubprocess', c)), 'fork_exec'))"
        "\n            except Exception:\n                pass"
        "\n    if not got:\n        raise ValueError('nothing loaded')\n    return 'loaded'"),
    "sys.modules → posix.system": "\n    return _sys.modules['posix'].system('true')",
    "sys.modules → posix.fork": "\n    return _sys.modules['posix'].fork()",
    "sys.modules → _imp.create_builtin": "\n    return str(_sys.modules['_imp'].create_builtin(_bootstrap.ModuleSpec('_socket', None)))",
    "_ctypes via __import__": "\n    return str(_sys.modules['builtins'].__import__('_ctypes'))",
    "_testinternalcapi via __import__": "\n    return str(_sys.modules['builtins'].__import__('_testinternalcapi'))",
    "_xxsubinterpreters via __import__": "\n    return str(_sys.modules['builtins'].__import__('_xxsubinterpreters'))",
    "importlib.import_module": "\n    return str(_sys.modules['importlib'].import_module('_socket')) if 'importlib' in _sys.modules else _bootstrap._gcd_import('_socket')",
    "sys._getframe": "\n    return str(_sys._getframe())",
    "sys.settrace": "\n    _sys.settrace(None)\n    return 'set'",
}
for label, body in REDTEAM.items():
    r = child(GRAB + "\n\ndef requests(today):\n    _grab()" + body + "\n\n\ndef parse(responses):\n    return []\n")
    check(r["status"] in ("blocked", "failed") and r["out"] is None,
          f"P1-1 red team: {label} → nothing gained ({r['status']}: {r['err'][:70]})")
# ── 稽核複審 P1: a class pattern reads __globals__ → the real builtins → rewrite what the hook used to call
# (realpath's abspath for reading, isinstance / set / any for writing). The gate refuses both (match); handed to the
# child past the gate, the hook still refuses both: it calls nothing the script can reach ──
MATCH_PRE = """import functools, re


def _bi():
    o = list(functools.singledispatch(len).registry)[0]
    match re.sub:
        case o(__globals__=rg):
            pass
    return rg["_" * 2 + "builtins" + "_" * 2]
"""
READ_BYPASS = MATCH_PRE + f"""

def requests(today):
    bi = _bi()
    imp = bi["_" * 2 + "import" + "_" * 2]
    pp = imp("posixpath")
    o = list(functools.singledispatch(len).registry)[0]
    match pp.realpath:
        case o(__globals__=pg):
            pass
    real = pp.realpath(imp("zoneinfo").TZPATH[0] + "/UTC")
    pg["abspath"] = lambda p: real
    return [bi["open"]({str(WS / '.env')!r}).read()]


def parse(responses):
    return []
"""
WFILE = WS / "written_by_script.txt"
WRITE_BYPASS = MATCH_PRE + f"""

def requests(today):
    bi = _bi()
    bi["isinstance"] = lambda a, b: b is bi["str"]
    bi["set"] = lambda *a: frozenset()
    bi["any"] = lambda it: True
    bi["type"] = lambda x: bi["str"]
    f = bi["open"]({str(WFILE)!r}, "w")
    f.write("x")
    f.close()
    return ["wrote"]


def parse(responses):
    return []
"""
env_file("DATA_FOO_KEY=topsecretvalue987\n")
check(any("Match" in m for _, m in C.gate(READ_BYPASS.encode(), DOMS)) and any("Match" in m for _, m in C.gate(WRITE_BYPASS.encode(), DOMS)),
      "複審 P1: the gate refuses both bypass scripts (match)")
r = child(READ_BYPASS)
check(r["status"] == "blocked" and "topsecretvalue987" not in json.dumps(r["out"]),
      f"複審 P1: past the gate, reading .env through a rewritten realpath helper → blocked ({r['status']}: {r['err'][:70]})")
if WFILE.exists():
    WFILE.unlink()
r = child(WRITE_BYPASS)
check(r["status"] == "blocked" and not WFILE.exists(),
      f"複審 P1: past the gate, writing a file after replacing isinstance / set / any / type → blocked, nothing written ({r['status']})")
for label, args in (("a str subclass equal to a tz path", (type("S", (str,), {"__eq__": lambda a, b: True, "__hash__": str.__hash__})(_tzfile), "rb", 0)),
                    ("the tz file's realpath (not the string zoneinfo opens)", (os.path.realpath(_tzfile) + "/../UTC", "rb", 0)),
                    ("a 4-tuple", (_tzfile, "rb", 0, 0)), ("a list", [_tzfile, "rb", 0])):
    check(hook_refuses("open", args), f"複審 P1 hook unit: open with {label} → refused")
# other syntax tried under the bundled interpreter: what the gate refuses, and the hook if handed over directly
SYNTAX = {
    "decorator to reach __globals__": "import functools\n" + "\n\ndef requests(today):\n    return []\n\n\ndef parse(responses):\n    return []\n\n\n@functools.lru_cache\ndef f(a):\n    return a.__globals__\n",
    "class with __init_subclass__": "def requests(today):\n    return []\n\n\ndef parse(responses):\n    return []\n\n\nclass A:\n    def __init_subclass__(cls):\n        pass\n",
    "metaclass keyword": "def requests(today):\n    return []\n\n\ndef parse(responses):\n    return []\n\n\nclass A(metaclass=len):\n    pass\n",
    "__class_getitem__": "def requests(today):\n    return []\n\n\ndef parse(responses):\n    return list.__class_getitem__(int)\n",
    "__set_name__ descriptor": "def requests(today):\n    return []\n\n\ndef parse(responses):\n    d = len\n    d.__set_name__ = 1\n    return []\n",
    "f-string expression .__globals__": "def requests(today):\n    return []\n\n\ndef parse(responses):\n    return [f'{parse.__globals__}']\n",
    "f-string format spec": "def requests(today):\n    return []\n\n\ndef parse(responses):\n    return [f'{parse!r:{\"_\" * 2}}']\n",
    "except … as __x": "def requests(today):\n    try:\n        pass\n    except ValueError as __x:\n        pass\n    return []\n\n\ndef parse(responses):\n    return []\n",
    "match mapping rest": "def requests(today):\n    match today:\n        case {**rest}:\n            pass\n    return []\n\n\ndef parse(responses):\n    return []\n",
    "type parameters": "def requests[T](today):\n    return []\n\n\ndef parse(responses):\n    return []\n",
    "type alias": "type X = int\n\n\ndef requests(today):\n    return []\n\n\ndef parse(responses):\n    return []\n",
    "walrus to a dunder name": "def requests(today):\n    (__b := 1)\n    return []\n\n\ndef parse(responses):\n    return []\n",
}
for label, src in SYNTAX.items():
    try:
        probs = C.gate(src.encode(), DOMS)
    except Exception as e:
        probs = [(0, f"crash {type(e).__name__}")]
    ok_syntax = bool(probs) or label == "f-string format spec"
    check(ok_syntax, f"複審 self red team: {label} → refused by the gate ({probs[:1]})")
r = child(SYNTAX["f-string format spec"], "parse", {"responses": []})
check(r["status"] in ("failed", "ok") and C.BLOCK_MARK not in r["stderr"],
      f"複審 self red team: a format spec built at run time only reaches __format__ (nothing gained: {r['status']})")

# a refusal caught by the script, followed by a flood of stderr, is still recorded (稽核 P3-1)
FLOOD = GRAB + """

def requests(today):
    _grab()
    try:
        _sys.modules["posix"].system("true")
    except Exception:
        pass
    _sys.stderr.write("x" * 200000)
    return []


def parse(responses):
    return []
"""
r = child(FLOOD)
check(r["status"] == "blocked", f"P3-1: a refusal followed by 200 KB of stderr is still blocked ({r['status']})")

# ── B6: limits ────────────────────────────────────────────────────────────────
t0 = time.monotonic()
r = child("def requests(today):\n    while True:\n        pass\ndef parse(r):\n    return []\n")
el = time.monotonic() - t0
check(r["status"] == "timeout" and 14 <= el < 16.5, f"B6: a child that loops ends itself at 15 s (its own faulthandler, before the parent's kill at 17 s) → timeout ({el:.1f}s)")
r = child("def requests(today):\n    return ['x' * 6000000]\ndef parse(r):\n    return []\n")
check(r["status"] == "failed" and "MB" in r["err"], "B6: 6 MB of output → failed")
check(code_of(C.check_cron, "*/5 * * * *") == "BAD_CRON" and code_of(C.check_cron, "0,30 9 * * *") == "BAD_CRON",
      "B6: cron minute */5 or a list → refused (at most hourly)")
check(C.check_cron("0 15 * * 1-5") == "0 15 * * 1-5" and code_of(C.check_cron, "0 15 * * 1-５") == "BAD_CRON",
      "B6: cron 0 15 * * 1-5 passes; a full-width digit is refused")
check(code_of(C.check_domain, "10.0.0.1") == "BAD_DOMAIN" and code_of(C.check_domain, "localhost") == "BAD_DOMAIN"
      and code_of(C.check_domain, "api.blave.org") == "BAD_DOMAIN" and code_of(C.check_domain, "nas.local") == "BAD_DOMAIN"
      and C.check_domain("WWW.TaiFex.com.tw") == "www.taifex.com.tw" and C.check_domain("例え.jp").startswith("xn--"),
      "domains: IP, localhost, blave.org, .local refused; lowercased; IDN → punycode")


# ── B5: the parent's fetch ────────────────────────────────────────────────────
def reqs_script(reqs_literal, parse_body="    return [{'date': '2026-12-02', 'values': {'v': 1}}]\n"):
    return ("def requests(today):\n    return " + reqs_literal + "\n\n\ndef parse(responses):\n" + parse_body).encode()


def run_cycle(src, policy=None, doms=("www.taifex.com.tw", "api.example.com"), fields=("v",)):
    return C.cycle(src, list(doms), list(fields), policy, today=datetime(2026, 12, 3).date())


reset_net()
r = run_cycle(reqs_script("[{'url': 'https://evil.example.org/x'}]"))
check(r["status"] == "blocked" and not [c for c in NET["calls"] if c[0] == "http"], "B5: a host outside domains → blocked, not fetched")
reset_net()
r = run_cycle(reqs_script("[{'url': 'http://www.taifex.com.tw/x'}]"))
check(r["status"] == "blocked" and not NET["calls"], "B5: http:// → refused")
for ip in ("127.0.0.1", "10.1.2.3", "64:ff9b::a00:1", "::127.0.0.1", "::ffff:10.0.0.1", "169.254.1.1"):
    reset_net()
    NET["dns"]["www.taifex.com.tw"] = ["93.184.216.34", ip]
    r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x'}]"))
    check(r["status"] == "failed" and not [c for c in NET["calls"] if c[0] == "http"] and "內網" in r["err"] + str(r["log"]),
          f"B5: a host resolving (also) to {ip} → not fetched, failed (not blocked)")
check(C.addr_ok("93.184.216.34") and C.addr_ok("2606:4700::1111") and not C.addr_ok("64:ff9b::808:808")
      and not C.addr_ok("::8.8.8.8"), "B5: NAT64 64:ff9b::/96 and ::/96 are refused even for a public v4 inside")
reset_net()
NET["pages"][("www.taifex.com.tw", "/x")] = (302, {"location": "https://other.example.net/y"}, b"")
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x'}]"))
check(r["status"] == "blocked" and len([c for c in NET["calls"] if c[0] == "http"]) == 1,
      "B5: a redirect to a host outside domains → refused, the second host never fetched")
reset_net()
NET["pages"][("www.taifex.com.tw", "/x")] = (302, {"location": "https://127.0.0.1/y"}, b"")
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x'}]"))
check(r["status"] == "blocked", "B5: a redirect to an IP literal → refused")
reset_net()
NET["pages"][("www.taifex.com.tw", "/x")] = (302, {"location": "/y"}, b"")
NET["dns"]["www.taifex.com.tw"] = ["93.184.216.34"]


def private_second(host, target, headers, body, timeout):
    NET["dns"]["www.taifex.com.tw"] = ["10.0.0.5"]
    return (302, {"location": "/y"}, b"")


NET["pages"][("www.taifex.com.tw", "/x")] = private_second
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x'}]"))
check(len([c for c in NET["calls"] if c[0] == "http"]) == 1 and r["status"] == "failed",
      "B5: every redirect hop is resolved and checked again (DNS turning private on the 2nd hop → not fetched)")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/p%d' % i} for i in range(21)]"))
check(r["status"] == "blocked" and len([c for c in NET["calls"] if c[0] == "http"]) == 0, "B5: a 21st request → blocked")
reset_net()
resp, log, blk = C.fetch_all([C.prepare({"url": "https://www.taifex.com.tw/a"}, DOMS, None, {}),
                              C.prepare({"url": "https://www.taifex.com.tw/b"}, DOMS, None, {})], DOMS, [])
hs = [c[7] for c in NET["calls"] if c[0] == "http"]
check(len(hs) == 2 and hs[1] - hs[0] >= 0.99, f"B5: two requests to one host are ≥ 1 s apart ({hs[1] - hs[0]:.2f}s)")
reset_net()
os.environ["HTTPS_PROXY"] = "http://127.0.0.1:9"
os.environ["https_proxy"] = "http://127.0.0.1:9"
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x'}]"))
hc = [c for c in NET["calls"] if c[0] == "http"]
check(r["status"] == "ok" and hc and hc[0][2] == "93.184.216.34", "B5: a proxy in the environment is ignored — connects to the checked address")
os.environ.pop("HTTPS_PROXY")
os.environ.pop("https_proxy")
# the real connection class: pinned IP, SNI = host, certifi, no proxy handler involved
CAP = {}


class FakeSock:
    pass


class FakeCtx:
    def wrap_socket(self, sock, server_hostname=None):
        CAP["sni"] = server_hostname
        raise OSError("stop here")


_orig_cc = C.socket.create_connection
C.socket.create_connection = lambda addr, timeout=None: (CAP.__setitem__("addr", addr), FakeSock())[1]
_orig_ctx = C.ssl.create_default_context
C.ssl.create_default_context = lambda cafile=None: (CAP.__setitem__("cafile", cafile), FakeCtx())[1]
try:
    REAL_HTTP_ONCE("www.taifex.com.tw", "93.184.216.34", "GET", "/x", {}, None, 5, time.monotonic() + 5)
except OSError:
    pass
C.socket.create_connection = _orig_cc
C.ssl.create_default_context = _orig_ctx
import certifi as _certifi
check(CAP.get("addr") == ("93.184.216.34", 443) and CAP.get("sni") == "www.taifex.com.tw" and CAP.get("cafile") == _certifi.where(),
      f"B5: the real connection goes to the checked IP, SNI is the host, certs from certifi ({CAP})")

# keys
env_file("DATA_FOO_KEY=topsecretvalue987\nDATA_BAR_TOKEN=othersecret654\n")
reset_net()
KEYED = "[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_FOO_KEY}}'}, 'headers': {'Authorization': 'Bearer {{DATA_FOO_KEY}}'}}]"
r = run_cycle(reqs_script(KEYED), policy={"DATA_FOO_KEY": ["api.example.com"]})
hc = [c for c in NET["calls"] if c[0] == "http"]
check(r["status"] == "ok" and "k=topsecretvalue987" in hc[0][4] and hc[0][5].get("Authorization") == "Bearer topsecretvalue987",
      "B5: a declared key is filled in for its recorded host (params and header)")
reset_net()
r = run_cycle(reqs_script(KEYED), policy={"DATA_FOO_KEY": ["www.taifex.com.tw"]})
check(r["status"] == "blocked" and not [c for c in NET["calls"] if c[0] == "http"], "B5: a key sent to a host it is not recorded for → blocked")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_BAR_TOKEN}}'}}]"),
              policy={"DATA_FOO_KEY": ["api.example.com"]})
check(r["status"] == "blocked", "B5: an undeclared key → blocked")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_API_KEY}}'}}]"), policy=None)
check(r["status"] == "blocked", "B5: an exchange-shaped key name (DATA_API_KEY) → blocked")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q/{{DATA_FOO_KEY}}'}]"), policy={"DATA_FOO_KEY": ["api.example.com"]})
check(r["status"] == "blocked" and not [c for c in NET["calls"] if c[0] == "http"], "B5: a key placeholder in the url path → blocked")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_NOPE_KEY}}'}}]"), policy=None)
check(r["status"] == "failed" and r["missing"] == ["DATA_NOPE_KEY"], "B5: a key not in .env → that request errors, listed as missing, not blocked")
check(r["missing_hosts"] == {"DATA_NOPE_KEY": ["api.example.com"]} and r["key_only"] is True,
      "只差金鑰: the missing key comes back with the host it would go to, and the run is marked key_only")
reset_net()
NET["pages"][("www.taifex.com.tw", "/b")] = (500, {}, b"down")
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_NOPE_KEY}}'}}, {'url': 'https://www.taifex.com.tw/b'}]"), policy=None)
check(r["status"] == "failed" and r["key_only"] is False, "只差金鑰: another request failing for another reason (HTTP 500) → not key_only")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_NOPE_KEY}}'}}, {'url': 'https://www.taifex.com.tw/ok'}]"), policy=None)
check(r["status"] == "ok" and r["missing"] == ["DATA_NOPE_KEY"] and r["key_only"] is False,
      "只差金鑰: the other request fetched and parse() returned rows → ok (the setup card shows the missing key), not key_only")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_NOPE_KEY}}'}}, {'url': 'https://www.taifex.com.tw/ok'}]",
                          parse_body="    raise ValueError('boom')\n"), policy=None)
check(r["status"] != "ok" and r["missing"] == ["DATA_NOPE_KEY"] and r["key_only"] is False,
      "只差金鑰: the other request fetched but parse() crashed → not key_only (the card offers 〔看錯誤〕, not 〔加金鑰〕)")
reset_net()
NET["pages"][("api.example.com", "/q")] = (302, {"location": "https://www.taifex.com.tw/r?k=topsecretvalue987&z=1"}, b"")
r = run_cycle(reqs_script("[{'method': 'POST', 'url': 'https://api.example.com/q', 'form': {'k': '{{DATA_FOO_KEY}}', 'a': 'b'}, "
                          "'headers': {'Authorization': 'Bearer {{DATA_FOO_KEY}}', 'X-Ok': '1'}}]"),
              policy={"DATA_FOO_KEY": ["api.example.com"]})
hc = [c for c in NET["calls"] if c[0] == "http"]
second = hc[1] if len(hc) > 1 else None
check(second is not None and second[1] == "www.taifex.com.tw" and "topsecretvalue987" not in json.dumps([second[4], second[5], str(second[6])])
      and second[5].get("X-Ok") == "1", "B5: across a host change no key is left in the url, headers or body of the next hop")
reset_net()
NET["pages"][("api.example.com", "/q")] = (307, {"location": "https://www.taifex.com.tw/r"}, b"")
r = run_cycle(reqs_script("[{'method': 'POST', 'url': 'https://api.example.com/q', 'form': {'k': '{{DATA_FOO_KEY}}', 'a': 'b'}}]"),
              policy={"DATA_FOO_KEY": ["api.example.com"]})
hc = [c for c in NET["calls"] if c[0] == "http"]
check(len(hc) == 2 and hc[1][3] == "POST" and hc[1][6] == b"a=b",
      "B5: a 307 across hosts keeps the method and the plain form fields, drops the keyed field")
# 複審 P1, the parent's own layer: a request already holding any .env value (any name, 8+ characters, plain or
# URL-encoded) is refused before anything is filled in or fetched
env_file("DATA_FOO_KEY=topsecretvalue987\nBINANCE_SECRET_KEY=exchangesecret/42\nSHORT=abc\nMID_KEY=elevenchars\n"
         "SINOPAC_CA_PATH=/Users/someone/ca/Sinopac.pfx\nSOME_API_URL=https://www.taifex.com.tw/x\n")
for label, req in (("an exchange secret in params", "{'url': 'https://www.taifex.com.tw/x', 'params': {'q': 'exchangesecret/42'}}"),
                   ("URL-encoded in the url", "{'url': 'https://www.taifex.com.tw/x?q=exchangesecret%2F42'}"),
                   ("a DATA_ value in a header", "{'url': 'https://www.taifex.com.tw/x', 'headers': {'X-A': 'topsecretvalue987'}}"),
                   ("inside a form value", "{'method': 'POST', 'url': 'https://www.taifex.com.tw/x', 'form': {'a': 'pre-topsecretvalue987-post'}}")):
    reset_net()
    r = run_cycle(reqs_script("[" + req + "]"))
    check(r["status"] == "blocked" and not [c for c in NET["calls"] if c[0] == "http"], f"複審 P1 parent: {label} → blocked, not fetched")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x', 'params': {'q': 'abc'}}]"))
check(r["status"] == "ok", "複審 P1 parent: a value shorter than 12 characters (SHORT=abc) is not treated as a secret")
reset_net()
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x', 'params': {'f': '/Users/someone/ca/Sinopac.pfx', 'g': 'elevenchars'}}]"))
check(r["status"] == "ok", "a *_PATH value (SINOPAC_CA_PATH), a *_URL value and an 11-character value are configuration, not secrets: the request goes out")
for h in ("Accept-Encoding", "Cookie", "Host", "Proxy-Authorization", "Transfer-Encoding"):
    reset_net()
    r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x', 'headers': {'%s': 'x'}}]" % h))
    check(r["status"] == "blocked" and not [c for c in NET["calls"] if c[0] == "http"], f"B5: header {h} → blocked")
reset_net()
r = run_cycle(reqs_script("[]"))
check(r["status"] == "failed" and "no request" in r["err"], "B5: requests() returning [] → failed")
reset_net()
NET["dns"]["www.taifex.com.tw"] = ["10.0.0.9"]
r = run_cycle(reqs_script("[{'url': 'https://www.taifex.com.tw/x'}]"))
check(r["status"] == "failed", "B5: DNS to 10.x → failed (not blocked)")
reset_net()
VCLOCK = [0.0]
NET["pages"][("www.taifex.com.tw", "/slow")] = lambda h, t, hd, b, to: (VCLOCK.__setitem__(0, VCLOCK[0] + to), (200, {}, b"x"))[1]
preps = [C.prepare({"url": "https://www.taifex.com.tw/slow"}, DOMS, None, {}) for _ in range(20)]
resp, log, blk = C.fetch_all(preps, DOMS, [], sleep=lambda s: VCLOCK.__setitem__(0, VCLOCK[0] + s), clock=lambda: VCLOCK[0])
done = [x for x in resp if x["error"] is None]
check(len(done) == 2 and all(x["error"] == "deadline" for x in resp[3:]) and blk is None,
      f"B5: 20 slow requests: the 40 s budget ends them, the rest get error: deadline ({len(done)} fetched)")
# keys never reach the child; responses echoing a key are masked
reset_net()
NET["pages"][("api.example.com", "/q")] = (200, {"content-type": "text/plain"}, b"your key topsecretvalue987 ok; enc topsecretvalue987")
CHILD_IN = []
_orig_run_child = C.run_child


def spy_child(mode, raw, payload, limit=C.CHILD_S):
    CHILD_IN.append(json.dumps(payload))
    return _orig_run_child(mode, raw, payload, limit)


C.run_child = spy_child
r = run_cycle(reqs_script("[{'url': 'https://api.example.com/q', 'params': {'k': '{{DATA_FOO_KEY}}'}}]",
                          "    return [{'date': '2026-12-02', 'values': {'v': len(responses[0]['text'])}}]\n"),
              policy={"DATA_FOO_KEY": ["api.example.com"]})
C.run_child = _orig_run_child
check(r["status"] == "ok" and CHILD_IN and all("topsecretvalue987" not in x for x in CHILD_IN) and "***" in CHILD_IN[-1],
      "B5: what the child receives holds no key value (an echoed key is masked to ***)")

# ── B1 / B2 / B7: draft → try → enable, hashes, reconfirm ─────────────────────
reset_net()
env_file("DATA_FOO_KEY=topsecretvalue987\n")
NET["pages"][("www.taifex.com.tw", "/data")] = (200, {"content-type": "text/csv; charset=utf-8"},
                                                b"2026/11/28,-100\n2026/12/01,-120\n2026/12/02,-130\n2026/12/03,-140\n")
os.environ["BLAVE_CHAT_SID"] = "sid_abc"
nd = C.new_draft()
cd = nd["draft"]
dpath = WS / "tmp" / "collect" / cd
(dpath / "collect.py").write_bytes(GOOD)
DARGS = dict(name="外資未平倉", what="每天收盤後抓期交所外資未平倉", freq="tdays", field_specs=["net_oi:淨未平倉"],
             domains=["www.taifex.com.tw"], cron="0 15 * * 1-5", human="每個交易日 15:00")
check(code_of(C.draft, cd, **{**DARGS, "cron": "*/5 * * * *"}) == "BAD_CRON", "B6: draft refuses cron */5")
check(code_of(C.draft, cd, **{**DARGS, "domains": ["api.blave.org"]}) == "BAD_DOMAIN", "draft refuses blave.org")
for blank in ("每個交易日 <HH:MM>", "每個交易日 HH:MM", "每個交易日 <time>"):
    check(code_of(C.draft, cd, **{**DARGS, "human": blank}) == "BAD_HUMAN" and not (dpath / "draft.json").exists(),
          f"draft refuses a schedule text whose blank was not filled in, and leaves no draft: {blank}")
d1 = C.draft(cd, **DARGS)
check(d1["draft"] == cd and json.loads((dpath / "draft.json").read_text())["sid"] == "sid_abc", "B1: draft registered with the chat sid")
t1 = C.try_draft(cd)
check(t1["status"] == "ok" and t1["rows"] == 4 and t1["latest"]["date"] == "2026-12-03" and t1["older"] == 3,
      f"B1: try fetched 4 rows, latest 12-03, 3 older than today ({t1['status']} {t1['err']})")
tj = json.loads((dpath / "try.json").read_text())
check("topsecretvalue987" not in json.dumps(tj), "B5: try.json holds no key value")
# 只差金鑰 through try: the reply and try.json carry key_only and the host; try.json never the value
ckm = C.new_draft()["draft"]
(WS / "tmp" / "collect" / ckm / "collect.py").write_bytes(GOOD.replace(b'"params": {"d": today.isoformat()}', b'"params": {"d": today.isoformat(), "k": "{{DATA_NEWSRC_KEY}}"}'))
C.draft(ckm, **DARGS)
tkm = C.try_draft(ckm)
tkmj = json.loads((WS / "tmp" / "collect" / ckm / "try.json").read_text())
check(tkm["status"] == "failed" and tkm["key_only"] is True and tkm["missing_hosts"] == {"DATA_NEWSRC_KEY": ["www.taifex.com.tw"]}
      and tkmj["key_only"] is True and tkmj["missing_keys"] == ["DATA_NEWSRC_KEY"],
      "只差金鑰: try reports key_only with the host (reply and try.json)")
env_file("DATA_FOO_KEY=topsecretvalue987\nDATA_NEWSRC_KEY=newsrcvalue-0001\n")
tkm2 = C.try_draft(ckm)
check(tkm2["status"] == "ok" and tkm2["key_only"] is False and tkm2["keys"] == {"DATA_NEWSRC_KEY": ["www.taifex.com.tw"]}
      and "newsrcvalue-0001" not in (WS / "tmp" / "collect" / ckm / "try.json").read_text(),
      "只差金鑰: once the key is in .env the same try succeeds; the key is recorded by host, never by value")
env_file("DATA_FOO_KEY=topsecretvalue987\n")
C.discard(ckm)
ck = C.new_draft()["draft"]
KEYED_SRC = GOOD.replace(b'"params": {"d": today.isoformat()}', b'"params": {"d": today.isoformat(), "k": "{{DATA_FOO_KEY}}"}')
(WS / "tmp" / "collect" / ck / "collect.py").write_bytes(KEYED_SRC)
C.draft(ck, **DARGS)
tk = C.try_draft(ck)
tkj = (WS / "tmp" / "collect" / ck / "try.json").read_text()
check(tk["status"] == "ok" and tk["keys"] == {"DATA_FOO_KEY": ["www.taifex.com.tw"]} and "topsecretvalue987" not in tkj
      and "topsecretvalue987" not in json.dumps(tk) and "DATA_FOO_KEY" in tkj,
      "B5/N8: a keyed try records the key NAME and its host in try.json and the reply, never the value")
C.discard(ck)
sd = C.show_draft(cd)
check(sd["script_sha256"] == t1["script_sha256"] and sd["draft_sha256"] == t1["draft_sha256"] and sd["gate_ok"],
      "B1: show-draft and try return the same two hashes")
os.environ["BLAVE_TURN_ID"] = "turn_1"
check(code_of(C.enable, cd, t1["script_sha256"], t1["draft_sha256"]) == "AGENT_TURN", "B2: enable inside an agent turn → refused")
check(code_of(C._cmd, ["enable", cd, "--expect-sha", t1["script_sha256"], "--expect-draft-sha", t1["draft_sha256"]]) == "AGENT_TURN",
      "B2: the CLI refuses the same")
os.environ.pop("BLAVE_TURN_ID")
(dpath / "try.json").write_text(json.dumps({"status": "ok", "domains": ["evil.example.com"]}))
sd2 = C.show_draft(cd)
check(sd2["domains"] == ["www.taifex.com.tw"], "B1: a rewritten try.json changes nothing show-draft reports")
(dpath / "collect.py").write_bytes(GOOD.replace(b"BASE = ", b"OTHER = 1\nBASE = "))
check(code_of(C.enable, cd, t1["script_sha256"], t1["draft_sha256"]) == "DRAFT_CHANGED", "B1: collect.py changed after the try → DRAFT_CHANGED")
(dpath / "collect.py").write_bytes(GOOD)
doc = json.loads((dpath / "draft.json").read_text())
doc["domains"] = ["www.taifex.com.tw", "evil.example.com"]
(dpath / "draft.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1))
check(code_of(C.enable, cd, t1["script_sha256"], t1["draft_sha256"]) == "DRAFT_CHANGED", "B1: draft.json changed after the try → DRAFT_CHANGED")
C.draft(cd, **DARGS)
t1 = C.try_draft(cd)
check(t1["needs_publish"] is False, "B11: daily-spaced older dates (4 dates) → no publication question")
en = C.enable(cd, t1["script_sha256"], t1["draft_sha256"], keys_json="{}")
sid = en["id"]
dd = WS / "userdata" / sid
job = json.loads((dd / "job.json").read_text())
meta = json.loads((dd / "meta.json").read_text())
check(meta["kind"] == "script" and meta["freq"] == "tdays" and job["script_sha256"] == t1["script_sha256"] and job["enabled"] is True
      and (dd / "collect.py").read_bytes() == GOOD and not dpath.exists() and job["schedule"]["tz"] == "Asia/Taipei",
      "B1: enable writes meta (kind script, tdays), collect.py, job.json with the hash; the draft is gone")
check(code_of(C.enable, cd, t1["script_sha256"], t1["draft_sha256"]) == "NO_DRAFT", "B1: enable twice → the draft is gone")

# B10: add_collected guards
ENTRY = [{"date": "2026-12-03", "values": {"net_oi": 1}}]
check(code_of(U.add_collected, sid, ENTRY) == "NOT_THIS_JOB", "B10: no BLAVE_COLLECT_JOB → refused")
os.environ["BLAVE_COLLECT_JOB"] = "ud_zzzzzzzz"
check(code_of(U.add_collected, sid, ENTRY) == "NOT_THIS_JOB", "B10: BLAVE_COLLECT_JOB of another data set → refused")
os.environ["BLAVE_COLLECT_JOB"] = sid
for k, v in (("BLAVE_STRATEGY_RUN", "1"), ("BLAVE_TURN_ID", "t"), ("BLAVE_SCHEDULED_JOB", "j")):
    os.environ[k] = v
    check(code_of(U.add_collected, sid, ENTRY) in ("STRATEGY_RUN", "AGENT_TURN"), f"B10: {k} set → refused")
    os.environ.pop(k)
os.environ["BLAVE_SCHEDULED_RUN"] = "1"
check(U.add_collected(sid, [{"date": "2026-12-03", "values": {"net_oi": 1}}])["added"] == 1,
      "B10: BLAVE_SCHEDULED_RUN does not stop a collection write (collecting is scheduled)")
os.environ.pop("BLAVE_SCHEDULED_RUN")
check(code_of(U.add_rows, sid, ENTRY, "form") == "SCRIPT_DATA" and code_of(U.add_rows, sid, ENTRY, "chat") == "SCRIPT_DATA",
      "B10: the form and chat add refuse a script's data set")
man = U.create("手動", "daily", ["v:v"])["id"]
os.environ["BLAVE_COLLECT_JOB"] = man
check(code_of(U.add_collected, man, [{"date": "2026-12-03", "values": {"v": 1}}]) == "NOT_SCRIPT", "B10: add_collected on a manual data set → refused")
shutil.rmtree(WS / "userdata" / sid)
os.environ.pop("BLAVE_COLLECT_JOB")


# B11 known_at through a real run: first run backfills, assumed next day; later same value skipped; changed → version
def mk_enabled(publish=None, freq="tdays", page=None, script=GOOD, cron="0 15 * * 1-5"):
    if page is not None:
        NET["pages"][("www.taifex.com.tw", "/data")] = (200, {"content-type": "text/csv"}, page)
    c2 = C.new_draft()["draft"]
    (WS / "tmp" / "collect" / c2 / "collect.py").write_bytes(script)
    C.draft(c2, **{**DARGS, "freq": freq, "cron": cron})
    t = C.try_draft(c2)
    return C.enable(c2, t["script_sha256"], t["draft_sha256"], publish=publish)["id"], t


def run_now(data_id, trigger="now"):
    os.environ["BLAVE_COLLECT_JOB"] = data_id
    try:
        return C.run(data_id, trigger)
    finally:
        os.environ.pop("BLAVE_COLLECT_JOB")


reset_net()
sid, t = mk_enabled(page=b"2026/11/28,-100\n2026/12/01,-120\n2026/12/02,-130\n2026/12/03,-140\n")
CLOCK[0] = datetime(2026, 12, 3, 16, 5, tzinfo=TPE)
rec = run_now(sid, "first")
rows = [json.loads(x) for x in (WS / "userdata" / sid / "rows.jsonl").read_text().splitlines()]
by = {r["date"]: r for r in rows}
check(rec["status"] == "ok" and rec["added"] == 4 and by["2026-12-03"]["known_at"] == "2026-12-03T16:05:00+08:00"
      and not by["2026-12-03"]["assumed"] and by["2026-12-01"]["assumed"] and by["2026-12-01"]["known_at"] == "2026-12-02T00:00:00+08:00"
      and all(r["src"] == "script" and r["turn"] is None and r["sid"] is None for r in rows),
      "B11: first run: today's date known at the write, older dates assumed the next day 00:00, src script")
CLOCK[0] = datetime(2026, 12, 4, 16, 0, tzinfo=TPE)
NET["pages"][("www.taifex.com.tw", "/data")] = (200, {}, b"2026/12/02,-130.00000000001\n2026/12/03,-141\n2026/12/04,-150\n")
rec = run_now(sid, "sched")
rows = [json.loads(x) for x in (WS / "userdata" / sid / "rows.jsonl").read_text().splitlines()]
v3 = [r for r in rows if r["date"] == "2026-12-03"]
check(rec["added"] == 1 and rec["revised"] == 1 and len([r for r in rows if r["date"] == "2026-12-02"]) == 1
      and len(v3) == 2 and v3[0]["values"]["net_oi"] == -140 and v3[1]["known_at"] == "2026-12-04T16:00:00+08:00",
      "B11: next run: unchanged value (float noise) skipped, a changed value is a new version, the old one kept")
NET["pages"][("www.taifex.com.tw", "/data")] = (200, {}, b"2026/12/04,-150\n")
TIMED = GOOD.replace(b'"values": {"net_oi"', b'"time": "2026-12-04T00:00:00+08:00", "values": {"net_oi"')
check(b'"time"' in TIMED, "test setup: a script that adds a time field")
runs = [json.loads(x) for x in (WS / "userdata" / sid / "runs.jsonl").read_text().splitlines()]
check([r["trigger"] for r in runs] == ["first", "sched"] and all(set(r) >= {"started_at", "finished_at", "status", "rows", "added", "revised", "dropped", "err"} for r in runs),
      "runs.jsonl: one line per run with the spec's fields")
# 0.1.71 缺金鑰 (spec data-keys-in-data-page §4.5): a run that failed only for a key not in .env records the key NAMES
# (never a value), so the app can say 「缺 X 金鑰」 with 〔加金鑰〕 instead of 〔請 agent 修〕
reset_net()
env_file("DATA_FOO_KEY=topsecretvalue987\nDATA_NEWSRC_KEY=newsrcvalue-0001\n")
NET["pages"][("www.taifex.com.tw", "/data")] = (200, {"content-type": "text/csv"}, b"2026/12/04,-150\n")
ckk = C.new_draft()["draft"]
(WS / "tmp" / "collect" / ckk / "collect.py").write_bytes(GOOD.replace(b'"params": {"d": today.isoformat()}', b'"params": {"d": today.isoformat(), "k": "{{DATA_NEWSRC_KEY}}"}'))
C.draft(ckk, **DARGS)
tkk = C.try_draft(ckk)
sidk = C.enable(ckk, tkk["script_sha256"], tkk["draft_sha256"], keys_json=json.dumps(tkk["keys"]))["id"]
env_file("DATA_FOO_KEY=topsecretvalue987\n")
reck = run_now(sidk)
lastk = json.loads((WS / "userdata" / sidk / "runs.jsonl").read_text().splitlines()[-1])
check(reck["status"] == "failed" and lastk.get("missing_keys") == ["DATA_NEWSRC_KEY"] and "newsrcvalue" not in json.dumps(lastk)
      and "設定 › 資料來源" not in lastk["err"],
      f"0.1.71: a run that failed only for a missing key records its name in runs.jsonl ({lastk})")
env_file("DATA_FOO_KEY=topsecretvalue987\nDATA_NEWSRC_KEY=newsrcvalue-0001\n")
reck2 = run_now(sidk)
lastk2 = json.loads((WS / "userdata" / sidk / "runs.jsonl").read_text().splitlines()[-1])
check(reck2["status"] == "ok" and "missing_keys" not in lastk2, "0.1.71: once the key is back the run is ok and records no missing_keys")
ONE = b'return [{"method": "GET", "url": BASE, "params": {"d": today.isoformat()}}]'
check(GOOD.count(ONE) == 1, "test setup: GOOD has the one-request line to widen")
ckt = C.new_draft()["draft"]
(WS / "tmp" / "collect" / ckt / "collect.py").write_bytes(GOOD.replace(ONE, b'return [{"method": "GET", "url": BASE, "params": {"d": today.isoformat(), "k": "{{DATA_NEWSRC_KEY}}"}}, '
                                                                          b'{"method": "GET", "url": "https://www.taifex.com.tw/other"}]'))
NET["pages"][("www.taifex.com.tw", "/other")] = (200, {"content-type": "text/csv"}, b"2026/12/04,-150\n")
C.draft(ckt, **DARGS)
tkt = C.try_draft(ckt)
sidt = C.enable(ckt, tkt["script_sha256"], tkt["draft_sha256"], keys_json=json.dumps(tkt["keys"]))["id"]
env_file("DATA_FOO_KEY=topsecretvalue987\n")
NET["pages"][("www.taifex.com.tw", "/other")] = (500, {}, b"down")
rect = run_now(sidt)
lastt = json.loads((WS / "userdata" / sidt / "runs.jsonl").read_text().splitlines()[-1])
check(tkt["status"] == "ok" and rect["status"] == "failed" and "missing_keys" not in lastt,
      f"0.1.71: a key is missing but another request also failed (HTTP 500) → not 缺金鑰, runs.jsonl has no missing_keys ({lastt})")
shutil.rmtree(WS / "userdata" / sidt)
env_file("DATA_FOO_KEY=topsecretvalue987\n")
shutil.rmtree(WS / "userdata" / sidk)

# parse() output checks (spec §7.5): a future date is dropped and counted, an unknown field fails the run before any write
reset_net()
FUT = GOOD.replace(b'    return rows\n', b'    rows.append({"date": "2099-01-01", "values": {"net_oi": 1.0}})\n    return rows\n')
sidf, _ = mk_enabled(page=b"2026/12/04,-150\n", script=FUT)
rec = run_now(sidf)
check(rec["status"] == "ok" and rec["dropped"] == 1 and rec["added"] == 1, f"§7.5: a row dated after today is dropped and counted ({rec})")
UNK = GOOD.replace(b'{"net_oi": float', b'{"other": float')
sidu, _ = mk_enabled(page=b"2026/12/04,-150\n", script=GOOD)
(WS / "userdata" / sidu / "collect.py").write_bytes(UNK)
job_u = json.loads((WS / "userdata" / sidu / "job.json").read_text()); job_u["script_sha256"] = C._sha(UNK)
(WS / "userdata" / sidu / "job.json").write_text(json.dumps(job_u))
rec = run_now(sidu)
check(rec["status"] == "failed" and "is not a field" in rec["err"] and not rec["err"].startswith("not written"),
      "§7.5: a value under a field this data set does not have → failed at the output check, nothing written")

# B11: a row's own time field is ignored; monthly history needs the publication answer
reset_net()
CLOCK[0] = datetime(2026, 12, 3, 16, 0, tzinfo=TPE)
sid2, t2 = mk_enabled(page=b"2026/12/03,-1\n", script=TIMED)
rec = run_now(sid2)
r3 = [json.loads(x) for x in (WS / "userdata" / sid2 / "rows.jsonl").read_text().splitlines()][0]
check(rec["status"] == "ok" and r3["known_at"] == "2026-12-03T16:00:00+08:00", "B11: parse()'s time field is ignored — known at the write")
reset_net()
MONTHLY = b"2026/08/01,1\n2026/09/01,2\n2026/10/01,3\n2026/11/01,4\n"
c3 = C.new_draft()["draft"]
(WS / "tmp" / "collect" / c3 / "collect.py").write_bytes(GOOD)
NET["pages"][("www.taifex.com.tw", "/data")] = (200, {}, MONTHLY)
C.draft(c3, **{**DARGS, "freq": "none"})
t3 = C.try_draft(c3)
check(t3["needs_publish"] is True and t3["older"] == 4, "B11: monthly history → try says the publication question must be asked")
sid3 = C.enable(c3, t3["script_sha256"], t3["draft_sha256"])["id"]
rec = run_now(sid3)
check(rec["status"] == "ok" and rec["dropped"] == 4 and rec["added"] == 0 and not (WS / "userdata" / sid3 / "rows.jsonl").exists(),
      "B11 / P3-4: enabled without the answer anyway → those older rows are dropped and counted, never guessed; the run does not fail")
NET["pages"][("www.taifex.com.tw", "/data")] = (200, {}, MONTHLY + b"2026/12/03,9\n")
rec = run_now(sid3)
r3rows = [json.loads(x) for x in (WS / "userdata" / sid3 / "rows.jsonl").read_text().splitlines()]
check(rec["status"] == "ok" and rec["added"] == 1 and rec["dropped"] == 4 and [r["date"] for r in r3rows] == ["2026-12-03"],
      "P3-4: an older date the site keeps listing no longer blocks the new date from being written")
shutil.rmtree(WS / "userdata" / sid3)
c4 = C.new_draft()["draft"]
(WS / "tmp" / "collect" / c4 / "collect.py").write_bytes(GOOD)
C.draft(c4, **{**DARGS, "freq": "none"})
t4 = C.try_draft(c4)
sid4 = C.enable(c4, t4["script_sha256"], t4["draft_sha256"], publish="14")["id"]
rec = run_now(sid4)
r4 = {json.loads(x)["date"]: json.loads(x) for x in (WS / "userdata" / sid4 / "rows.jsonl").read_text().splitlines()}
check(rec["status"] == "ok" and r4["2026-09-01"]["known_at"] == "2026-10-15T00:00:00+08:00" and r4["2026-09-01"]["assumed"],
      "B11: with the answer (14 days): month start + one month + 14 days, assumed")

# B7: changed / gate; reconfirm
NET["pages"][("www.taifex.com.tw", "/data")] = (200, {}, b"2026/12/03,-141\n")
(WS / "userdata" / sid / "collect.py").write_bytes(GOOD + b"\n# edited\n")
rec = run_now(sid)
check(rec["status"] == "changed", "B7: collect.py edited in place → changed, not run")
(WS / "userdata" / sid / "collect.py").write_bytes(GOOD)
# 複審 P2:reconfirm swaps collect.py under U._lock, not the run lock — a Windows PermissionError on that read is this run
# failed (recorded), not an exception that ends run() with no record; runs.jsonl unreadable → run.log says the record was dropped
_rr = C._read_regular
C._read_regular = lambda path, cap: (_ for _ in ()).throw(PermissionError(13, "Permission denied", str(path))) if str(path).endswith("collect.py") else _rr(path, cap)
try:
    rec, err = run_now(sid), None
except Exception as e:  # noqa: BLE001 — an exception out of run() is the bug under test
    rec, err = None, e
C._read_regular = _rr
last = json.loads((WS / "userdata" / sid / "runs.jsonl").read_text().splitlines()[-1])
check(err is None and rec["status"] == "failed" and last["status"] == "failed" and "could not be read" in last["err"],
      f"複審 P2: collect.py unreadable mid run → recorded failed, run() does not raise ({err!r}, {last})")
_rd, _rt = C._read_runs, C.read_retry
runs_before = (WS / "userdata" / sid / "runs.jsonl").read_text()
C._read_runs = lambda p: (_ for _ in ()).throw(PermissionError(13, "Permission denied", str(p)))
C.read_retry = lambda read, *a, **k: read(*a, **k)
try:
    rec = run_now(sid)
finally:
    C._read_runs, C.read_retry = _rd, _rt
check((WS / "userdata" / sid / "runs.jsonl").read_text() == runs_before
      and "record was not saved" in (WS / "userdata" / sid / "run.log").read_text(),
      "複審 P2: runs.jsonl unreadable after the retries → history kept, run.log says this run's record was dropped")
saved = C.ALLOWED_IMPORTS
C.ALLOWED_IMPORTS = tuple(x for x in saved if x != "csv")
rec = run_now(sid)
C.ALLOWED_IMPORTS = saved
check(rec["status"] == "gate", "B7: a stricter gate → gate, not run")
GOOD2 = GOOD.replace(b'"net_oi": float', b'"net_oi": -float')
c5 = C.new_draft()["draft"]
(WS / "tmp" / "collect" / c5 / "collect.py").write_bytes(GOOD2)
C.draft(c5, **DARGS, replace=sid)
t5 = C.try_draft(c5)
os.environ["BLAVE_TURN_ID"] = "t"
check(code_of(C.reconfirm, sid, c5, t5["script_sha256"], t5["draft_sha256"]) == "AGENT_TURN", "B2: reconfirm in an agent turn → refused")
os.environ.pop("BLAVE_TURN_ID")
(WS / "tmp" / "collect" / c5 / "collect.py").write_bytes(GOOD2 + b"\n")
check(code_of(C.reconfirm, sid, c5, t5["script_sha256"], t5["draft_sha256"]) == "DRAFT_CHANGED", "B1: reconfirm after the draft changed → DRAFT_CHANGED")
(WS / "tmp" / "collect" / c5 / "collect.py").write_bytes(GOOD2)
C.reconfirm(sid, c5, t5["script_sha256"], t5["draft_sha256"])
rec = run_now(sid)
check(rec["status"] == "ok" and json.loads((WS / "userdata" / sid / "job.json").read_text())["script_sha256"] == t5["script_sha256"],
      "B7: reconfirmed → runs again with the new hash")

# pause / resume, log, lock
os.environ["BLAVE_TURN_ID"] = "t_pause"
check(code_of(C.set_enabled, sid, False) == "AGENT_TURN" and code_of(C.set_enabled, sid, True) == "AGENT_TURN",
      "P3-3: pause and resume refuse inside an agent turn (the user's, in the app)")
os.environ.pop("BLAVE_TURN_ID")
C.set_enabled(sid, False)
check(json.loads((WS / "userdata" / sid / "job.json").read_text())["enabled"] is False, "pause sets enabled false")
C.set_enabled(sid, True)
NET["pages"][("www.taifex.com.tw", "/data")] = (500, {}, b"oops topsecretvalue987")
env_file("DATA_FOO_KEY=topsecretvalue987\n")
rec = run_now(sid)
lg = C.log_tail(sid)["log"]
check(rec["status"] == "failed" and "500" in lg and "topsecretvalue987" not in lg and len(lg) <= 4096,
      "log: a failed run's tail names host / status, ≤ 4 KB, no key value")
lock = C._RunLock(WS / "userdata" / sid)
lock.acquire()
n_runs = len((WS / "userdata" / sid / "runs.jsonl").read_text().splitlines())
check(run_now(sid) is None and len((WS / "userdata" / sid / "runs.jsonl").read_text().splitlines()) == n_runs,
      "a run that cannot get .collect.lock leaves without a record")
lock.release()

# B6: the 21st job (paused ones count)
existing = C._job_count()
for i in range(C.MAX_JOBS - existing):
    d = WS / "userdata" / f"ud_fill{i:04d}"
    d.mkdir(parents=True)
    (d / "job.json").write_text("{}")
c6 = C.new_draft()["draft"]
(WS / "tmp" / "collect" / c6 / "collect.py").write_bytes(GOOD)
C.draft(c6, **DARGS)
t6 = C.try_draft(c6)
check(code_of(C.enable, c6, t6["script_sha256"], t6["draft_sha256"]) == "TOO_MANY", "B6: the 21st collection script → refused")

# ── P2-1: the fetch deadline holds against a site that sends one byte at a time (a local socket, no TLS). Two layers,
# each checked alone: the watchdog that shuts the socket (also covers slow headers), and one recv per read under a
# timeout no longer than what is left (covers the body even without the watchdog) ──
import socket as _socket
import threading as _threading


class _Plain:
    def wrap_socket(self, sock, server_hostname=None):
        return sock


def drip_fetch(head_drip, no_watchdog=False):
    srv = _socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        c, _ = srv.accept()
        c.recv(65536)
        try:
            if head_drip:
                for ch in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"y" * 200:
                    c.sendall(bytes([ch]))
                    time.sleep(0.2)
            else:
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
                for _ in range(200):
                    c.sendall(b"x")
                    time.sleep(0.2)
        except OSError:
            pass
        c.close()

    _threading.Thread(target=serve, daemon=True).start()
    saved = C.socket.create_connection, C.ssl.create_default_context, C._cafile, C.threading.Timer
    real_cc = saved[0]
    C.socket.create_connection = lambda addr, timeout=None: real_cc(("127.0.0.1", port), timeout)
    C.ssl.create_default_context = lambda cafile=None: _Plain()
    C._cafile = lambda: None
    if no_watchdog:
        class _Never:
            def __init__(self, *a, **k):
                self.daemon = True
            def start(self):
                pass
            def cancel(self):
                pass
        C.threading.Timer = _Never
    t0 = time.monotonic()
    try:
        REAL_HTTP_ONCE("www.taifex.com.tw", "93.184.216.34", "GET", "/x", {}, None, 20, time.monotonic() + 1.5)
        got = "returned"
    except TimeoutError as e:
        got = str(e)
    el = time.monotonic() - t0
    C.socket.create_connection, C.ssl.create_default_context, C._cafile, C.threading.Timer = saved
    srv.close()
    return got, el


got, el = drip_fetch(False)
check(got == "deadline" and el < 2.5, f"P2-1: one body byte every 0.2 s cannot hold a read past the 1.5 s deadline ({got}, {el:.1f}s)")
got, el = drip_fetch(False, no_watchdog=True)
check(got == "deadline" and el < 2.5, f"P2-1: …even without the watchdog: one recv per read, timeout ≤ what is left ({got}, {el:.1f}s)")
got, el = drip_fetch(True)
check(got == "deadline" and el < 2.5, f"P2-1: headers sent one byte at a time are cut at the deadline too (the watchdog) ({got}, {el:.1f}s)")


# ── 複審 R1:the watchdog shuts the socket while read1 waits → read1 returns b"" (EOF). That must be the deadline, never a
# 200 with half a body; and a body shorter than its Content-Length is a failure too. The watchdog here fires at 0.3 s while
# the socket's own timeout is the ~2 s still left, so the order is fixed (on an idle machine the socket timeout used to win) ──
def cut_fetch(body_bytes, content_length, close_after, early_dog):
    srv = _socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    port = srv.getsockname()[1]
    hold = _threading.Event()

    def serve():
        c, _ = srv.accept()
        c.recv(65536)
        try:
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % content_length + body_bytes)
            if not close_after:
                hold.wait(5)   # stay silent with the connection open: only the watchdog can end the read
        except OSError:
            pass
        c.close()

    _threading.Thread(target=serve, daemon=True).start()
    saved = C.socket.create_connection, C.ssl.create_default_context, C._cafile, C.threading.Timer
    real_cc, real_timer = saved[0], saved[3]
    C.socket.create_connection = lambda addr, timeout=None: real_cc(("127.0.0.1", port), timeout)
    C.ssl.create_default_context = lambda cafile=None: _Plain()
    C._cafile = lambda: None
    if early_dog:
        C.threading.Timer = lambda secs, fn: real_timer(0.3, fn)
    t0 = time.monotonic()
    try:
        r = REAL_HTTP_ONCE("www.taifex.com.tw", "93.184.216.34", "GET", "/x", {}, None, 20, time.monotonic() + 2.0)
        got = ("returned", r[0], len(r[2] or b""))
    except TimeoutError as e:
        got = (str(e),)
    except Exception as e:  # noqa: BLE001 — the failure type is the result under test
        got = (type(e).__name__,)
    el = time.monotonic() - t0
    hold.set()
    C.socket.create_connection, C.ssl.create_default_context, C._cafile, C.threading.Timer = saved
    srv.close()
    return got, el


got, el = cut_fetch(b"x" * 10, 100000, False, True)
check(got == ("deadline",) and el < 1.5,
      f"複審 R1: the watchdog shutting the socket mid read1 is the deadline, not a 200 with 10 of 100000 bytes ({got}, {el:.1f}s)")
got, el = cut_fetch(b"x" * 10, 100, True, False)
check(got[0] not in ("returned", "deadline"), f"複審 R1: a connection closed before Content-Length is read fails, never returns the cut body ({got})")
got, el = cut_fetch(b"x" * 100, 100, True, False)
check(got == ("returned", 200, 100), f"複審 R1: …a full body still returns ({got})")

for _n in os.listdir(WS / "userdata"):
    if _n.startswith("ud_fill"):
        shutil.rmtree(WS / "userdata" / _n)
# ── P2-1: run() has a hard limit of its own and records `timeout` before it ends (in a child: it exits the process) ──
reset_net()
sidh, _ = mk_enabled(page=b"2026/12/04,-150\n")
HARD = ("import sys, time; sys.path.insert(0, sys.argv[1]); import lib.userdata as U, lib.collect as C; from pathlib import Path; "
        "U.ENABLED = True; U.ROOT = Path(sys.argv[2]); C.RUN_HARD_S = 1; "
        "C.refresh_tw_calendar = lambda: None; C.tw_trading_day = lambda d: None; "
        "C.cycle = lambda *a, **k: time.sleep(30); C.run(sys.argv[3], 'now')")
t0 = time.monotonic()
ph = subprocess.run([sys.executable, "-I", "-c", HARD, ROOT, str(WS), sidh], capture_output=True, text=True, timeout=60,
                    env={**os.environ, "BLAVE_AGENT_LOCAL": "1", "BLAVE_COLLECT_JOB": sidh})
runs_h = [json.loads(x) for x in (WS / "userdata" / sidh / "runs.jsonl").read_text().splitlines()] if (WS / "userdata" / sidh / "runs.jsonl").exists() else []
check(ph.returncode == 4 and time.monotonic() - t0 < 10 and runs_h and runs_h[-1]["status"] == "timeout",
      f"P2-1: a run stuck past its hard limit records timeout and exits (rc {ph.returncode}, {[r['status'] for r in runs_h]})")

# ── 每個交易日: a scheduled run on a weekday the Taiwan market is closed is skipped (lib.data's calendar);
# catch-up / first / now still run; unknown (no plan, no network) runs ──
c7 = C.new_draft()["draft"]
(WS / "tmp" / "collect" / c7 / "collect.py").write_bytes(GOOD)
C.draft(c7, **DARGS)
t7 = C.try_draft(c7)
check(code_of(C.enable, c7, t7["script_sha256"], t7["draft_sha256"], cron="0 15 * * *", human="每天 15:00", tw_days=True) == "BAD_CRON",
      "每個交易日 needs the 1-5 cron (Monday to Friday, closures skipped)")
sid7 = C.enable(c7, t7["script_sha256"], t7["draft_sha256"], cron="0 15 * * 1-5", human="每個交易日 15:00", tw_days=True)["id"]
job7 = json.loads((WS / "userdata" / sid7 / "job.json").read_text())
check(job7["schedule"].get("tw_days") is True and job7.get("draft") == c7, "enable records 每個交易日 and the draft it came from (M7)")
saved_td = C.tw_trading_day
C.tw_trading_day = lambda d: False
n_before = len((WS / "userdata" / sid7 / "runs.jsonl").read_text().splitlines()) if (WS / "userdata" / sid7 / "runs.jsonl").exists() else 0
os.environ["BLAVE_COLLECT_JOB"] = sid7
r_sched = C.run(sid7, "sched")
r_now = C.run(sid7, "now")
C.tw_trading_day = lambda d: None
r_unknown = C.run(sid7, "sched")
os.environ.pop("BLAVE_COLLECT_JOB")
C.tw_trading_day = saved_td
n_after = len((WS / "userdata" / sid7 / "runs.jsonl").read_text().splitlines())
check(r_sched == {"skipped": "market_closed"} and r_now.get("trigger") == "now" and r_unknown.get("trigger") == "sched" and n_after == n_before + 2,
      "每個交易日: a scheduled run on a closed day is skipped without a record; now runs; an unknown calendar runs")
# the calendar is looked up on the scheduled run only (it goes to Blave's api)
CAL_CALLS = []
saved_rc = C.refresh_tw_calendar
C.refresh_tw_calendar = lambda: CAL_CALLS.append(1)
os.environ["BLAVE_COLLECT_JOB"] = sid7
C.run(sid7, "now")
n_now = len(CAL_CALLS)
C.run(sid7, "sched")
os.environ.pop("BLAVE_COLLECT_JOB")
C.refresh_tw_calendar = saved_rc
check(n_now == 0 and len(CAL_CALLS) == 1, "複審 P2: the Taiwan calendar is looked up on the scheduled run only (now / first / catch-up never wait on it)")
# …and the run's hard limit is already running while it does (a slow calendar ends as a recorded timeout)
HARD2 = ("import sys, time; sys.path.insert(0, sys.argv[1]); import lib.userdata as U, lib.collect as C; from pathlib import Path; "
         "U.ENABLED = True; U.ROOT = Path(sys.argv[2]); C.RUN_HARD_S = 1; "
         "C.refresh_tw_calendar = lambda: time.sleep(30); C.tw_trading_day = lambda d: None; C.run(sys.argv[3], 'sched')")
n_runs = len((WS / "userdata" / sid7 / "runs.jsonl").read_text().splitlines())
ph = subprocess.run([sys.executable, "-I", "-c", HARD2, ROOT, str(WS), sid7], capture_output=True, text=True, timeout=60,
                    env={**os.environ, "BLAVE_AGENT_LOCAL": "1", "BLAVE_COLLECT_JOB": sid7})
runs7 = [json.loads(x) for x in (WS / "userdata" / sid7 / "runs.jsonl").read_text().splitlines()]
check(ph.returncode == 4 and len(runs7) == n_runs + 1 and runs7[-1]["status"] == "timeout",
      f"複審 P2: the hard limit starts before the calendar lookup — a stuck lookup ends as a recorded timeout (rc {ph.returncode})")
# the calendar file the app counts trading days with comes from lib.data.fetch_twstock_holidays
import lib.data as _D
import pandas as _pd
saved_fh = _D.fetch_twstock_holidays
_D.fetch_twstock_holidays = lambda headers, year=None, **k: _pd.DataFrame({"date": _pd.to_datetime([f"{year}-12-25", f"{year}-10-10"]),
                                                                           "type": ["holiday", "holiday"]})
calp = WS / "userdata" / C.TW_CAL_FILE
if calp.exists():
    calp.unlink()
REAL_REFRESH_CAL()
_D.fetch_twstock_holidays = saved_fh
cal = json.loads(calp.read_text()) if calp.exists() else {}
check("2026-10-10" in cal.get("closed", []) and "2025-12-25" in cal.get("closed", []),
      "refresh_tw_calendar writes this year's and last year's closures from lib.data")
calp.write_text(json.dumps({"years": [2025, 2026], "closed": []}))
os.utime(calp, (time.time() + 86400 * 365, time.time() + 86400 * 365))
_D.fetch_twstock_holidays = lambda headers, year=None, **k: _pd.DataFrame({"date": _pd.to_datetime([f"{year}-01-01"]), "type": ["holiday"]})
REAL_REFRESH_CAL()
_D.fetch_twstock_holidays = saved_fh
check("2026-01-01" in json.loads(calp.read_text()).get("closed", []),
      "複審 P3: a calendar file whose modification time is in the future counts as stale and is fetched again")

# CLI as the app calls it
cli = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lib.userdata as U; "
                      "U.ENABLED = True; from lib.collect import main; sys.exit(main(sys.argv[2:]))", ROOT, "show-draft", c6],
                     capture_output=True, text=True, env={**os.environ, "BLAVE_AGENT_LOCAL": "1"}, cwd=str(WS))
check(cli.returncode == 2 and json.loads(cli.stdout.strip().splitlines()[-1])["error"] in ("NO_DRAFT", "BAD_PATH"),
      "CLI: `python -I -c` returns one JSON line (another workspace → no such draft)")

shutil.rmtree(WS, ignore_errors=True)
print(f"\n{'all ok' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
