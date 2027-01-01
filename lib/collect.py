"""Collection scripts (資料頁 › 收集腳本, desktop only) — a script the agent writes that Blave runs on a
schedule to fill one user data set. Spec .claude/output/specs/data-sources-scripts-2026-12-03.md.

Execution model (S1): the script is two pure functions, `requests(today)` and `parse(responses)`, run
in a child interpreter that has no network, no keys and almost no environment. This process (the
parent, trusted lib code) fetches the pages itself: https only, only the hosts the user confirmed,
every resolved address public, redirects re-checked, no system proxy, certifi, a 40 s fetch budget.
Keys go in as "{{DATA_<SOURCE>_<FIELD>}}" placeholders that only this process fills in, and only for
the hosts job.json records for that key.

Not a sandbox (Wei 12-03, spec §7.1): the static gate stops mistakes and copied code, not an author
who means to get around it; the audit hook in the child is the one runtime layer, and Python's own
documentation says hooks can be bypassed. With the hook in place the child has nothing to send and no
way to send it; without it, it is ordinary user code, like a strategy.

Files: userdata/<id>/{collect.py, job.json, runs.jsonl, run.log, .collect.lock} next to lib.userdata's
meta.json / rows.jsonl. Drafts: tmp/collect/cd_<12>/{collect.py, draft.json, try.json}.

CLI (the agent: `python3 -m lib.collect …`; the desktop app: `python -I -c` with the workspace on
sys.path) — one JSON object on stdout; exit 0 done, 2 refused, 3 another run holds the lock:
  new                                                    a fresh draft folder for collect.py
  draft <cd_…> --name N --what W --freq daily|tdays|weekly|none --field key:label [--field …]
        --domain HOST [--domain …] --cron "M H * * 1-5" --human TEXT [--replace ud_…]
  try <cd_…>                                             gate + one full run, nothing written to userdata/
  show-draft <cd_…>
  discard <cd_…>
  enable <cd_…> --expect-sha A --expect-draft-sha B [--name N] [--cron C --human H] [--publish P] [--keys JSON]
  reconfirm <ud_…> <cd_…> --expect-sha A --expect-draft-sha B [--cron C --human H] [--publish P] [--keys JSON]
  run <ud_…> [--trigger sched|catchup|first|now]
  pause <ud_…> | resume <ud_…> | log <ud_…>
"""
import ast
import hashlib
import http.client
import ipaddress
import json
import os
import random
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import date as _date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urljoin, urlsplit

import lib.userdata as U
from lib.winreplace import atomic_replace, read_retry

TZ = "Asia/Taipei"
DRAFT_RE = re.compile(r"^cd_[a-z0-9]{12}$")
KEY_RE = re.compile(r"^DATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})$")
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]{1,80})\s*\}\}")
VENUE_SUFFIX = ("_API_KEY", "_SECRET_KEY", "_PASSWORD", "_PASSPHRASE")
TRIGGERS = ("sched", "catchup", "first", "now")
STATUSES = ("ok", "empty", "failed", "timeout", "blocked", "changed", "gate")

MAX_SCRIPT = 64 * 1024
MAX_REQUESTS = 20
MAX_RESPONSE = 5 * 1024 * 1024
MAX_OUTPUT = 5 * 1024 * 1024
MAX_OUT_ROWS = 50_000
MAX_DOMAINS = 5
MAX_JOBS = 20
MAX_WHAT = 200
MAX_HUMAN = 40
MAX_KV = 50
MAX_STR = 2048
RUNS_KEEP = 50
LOG_CAP = 64 * 1024
LOG_TAIL = 4 * 1024
ERR_CAP = 200
DRAFT_KEEP_S = 7 * 24 * 3600
# same-day retry: minutes from the end of one try to the next (runtime/command_listener.py COLLECT_RETRY_* caps it again)
RETRY_WAITS = {"late": (15, 30, 60, 60, 60, 60, 60), "fail": (5, 15, 45), "limit": (60,)}
RETRY_JITTER = {"late": 10, "fail": 3, "limit": 10}   # plus 0..n random minutes
RETRY_ONCE_MIN = 345      # the last scheduled day never got its row: one late look only
RETRY_MAX = 7
LAG_KEEP, LAG_NEED = 10, 5   # the usual delay is read off the last 10 rows collected live; under 5 = cannot tell
CHILD_S = 15             # the child's own faulthandler limit, per pass
CHILD_GRACE_S = 2        # then the parent kills the tree
FETCH_BUDGET_S = 40      # all requests of one run (spec §7.3, N7)
REQUEST_S = 20
RUN_S = 75               # the whole parent run
RUN_HARD_S = 80          # past this the run records `timeout` and exits (under the app's 90 s, the runtime's 180 s)
TW_CAL_FILE = ".tw_closed.json"   # userdata/: Taiwan market closures for the app's 「每個交易日」 staleness (lib.data calendar)
TW_CAL_MAX_AGE_S = 12 * 3600
HOST_GAP_S = 1.0
MAX_REDIRECTS = 3
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
BAD_HEADERS = {"host", "cookie", "content-length", "transfer-encoding", "connection", "te", "upgrade", "accept-encoding"}
HEADER_NAME_RE = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64}$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
NET64 = ipaddress.ip_network("64:ff9b::/96")
NET_COMPAT = ipaddress.ip_network("::/96")
BLOCK_MARK = "BLAVE_COLLECT_BLOCKED"
ERROR_MARK = "BLAVE_COLLECT_ERROR"
LOCAL_ONLY_MSG = "收集腳本這版只能在你的電腦上用，雲端主機還不能。 (collection scripts run only on the user's own computer in this version — do not set up a crontab or anything else instead)"
TURN_MSG = "只有用戶在 app 裡按「啟用」才會啟用 (only the user enables a collection script, in the app — reply with what it fetched and ask them to press 啟用)"

# ── the gate's lists (spec §6.2, §7.2) ─────────────────────────────────────────

ALLOWED_IMPORTS = ("json", "re", "math", "datetime", "time", "decimal", "csv", "html", "html.parser",
                   "collections", "itertools", "functools", "zoneinfo")
FROM_ONLY = {"io": ("StringIO",)}
DECLARED_SUBMODULES = {"html.parser"}
BAD_NAMES = {"open", "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals",
             "vars", "dir", "input", "breakpoint", "help", "memoryview", "type", "object", "super", "mro", "modules",
             "bltns", "sys", "builtins", "get_field", "format_map", "format",
             # copy one function's module globals into another by attribute name (稽核 P1-1: functools.update_wrapper with a
             # runtime-built "__globals__" put _sys / _imp in the script's globals); meta_path reaches the import machinery
             "update_wrapper", "wraps", "meta_path"}
BAD_NAME_ONLY_ATTR = {"format"}          # the builtin format() is fine; str.format crawls attributes
BAD_PREFIXES = ("_", "f_", "gi_", "cr_", "ag_", "tb_", "co_")
BAD_NODES = (ast.ClassDef, ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom, ast.Await, ast.AsyncFunctionDef,
             ast.AsyncFor, ast.AsyncWith) + tuple(
    getattr(ast, n) for n in ("Match", "TypeAlias", "TypeVar", "ParamSpec", "TypeVarTuple") if hasattr(ast, n))
# 稽核複審 P1: a class pattern (case C(__globals__=x)) reads any attribute through a plain-string AST field. Every field
# that holds an identifier as a str is checked, whatever the node — not only Name / Attribute / arg / keyword. Attribute
# names (the attribute rule: no leading _, no frame prefixes) vs bound names (the name rule); a str field that is NOT an
# identifier is listed here explicitly, so a new kind of field in a later Python is checked by default (fail-closed).
_ATTR_FIELDS = {("Attribute", "attr"), ("MatchClass", "kwd_attrs")}
_NOT_IDENT_FIELDS = {("Constant", "value"), ("Constant", "kind"), ("TypeIgnore", "tag")}
URL_RE = re.compile(r"(?i)\b(https?)://([^/\s\"'?#\\]+)")

# Events the child's hook lets through besides the open() of the tz database and the one exec of the
# script: every one listed here was seen from a legitimate parsing script (tests/check_collect.py
# runs them and turns red on anything new).
ALLOWED_EVENTS = ("time.sleep",)


# The modules a script may import, loaded here by static imports (stdlib only) so the gate can walk the real objects.
# No import by computed name in this file: it is frozen secret code (runtime/secret_code.py), and
# tests/check_secret_code_graph.py follows every import it makes.
import collections as _g_collections, csv as _g_csv, datetime as _g_datetime, decimal as _g_decimal  # noqa: E402,F401
import functools as _g_functools, html as _g_html, html.parser as _g_html_parser, io as _g_io  # noqa: E402,F401
import itertools as _g_itertools, math as _g_math, zoneinfo as _g_zoneinfo  # noqa: E402,F401
_GATE_MODULES = {n: sys.modules[n] for n in ALLOWED_IMPORTS + tuple(FROM_ONLY)}


class CollectError(ValueError):
    def __init__(self, code, msg):
        self.code = code
        super().__init__(msg)


def _err(code, msg):
    raise CollectError(code, msg)


# ── guards ─────────────────────────────────────────────────────────────────────

def _open_guard():
    """Master switch first (spec §7.6): off = nothing runs, nothing is fetched, nothing is recorded."""
    if not U.ENABLED:
        _err("NOT_OPEN", U.NOT_OPEN_MSG)
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        raise U.UserDataNotHere(LOCAL_ONLY_MSG)


def _user_guard():
    """enable / reconfirm: the app's own call, never an agent turn (agent turns carry BLAVE_TURN_ID; the
    agent has a shell and can unset it — this is a record and a stop to misuse, not proof, spec §5.3)."""
    if os.environ.get("BLAVE_TURN_ID"):
        _err("AGENT_TURN", TURN_MSG)
    if os.environ.get("BLAVE_SCHEDULED_RUN") == "1" or os.environ.get("BLAVE_SCHEDULED_JOB") or \
            os.environ.get("BLAVE_STRATEGY_RUN") == "1":
        _err("SCHEDULED", "refused inside a scheduled or strategy run")


# ── small helpers ──────────────────────────────────────────────────────────────

def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _now_ts():
    return int(time.time())


def _today():
    return U._now(TZ).date()


def _clean(s, cap):
    s = CTRL_RE.sub(" ", str(s))
    return s if len(s) <= cap else s[:cap - 1] + "…"


def _write_text(path, text):
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    atomic_replace(tmp, path)


def _write_bytes(path, b):
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with open(tmp, "wb") as f:
        f.write(b)
        f.flush()
        os.fsync(f.fileno())
    atomic_replace(tmp, path)


def _read_regular(path, cap):
    """Bytes of a regular file (no symlink), at most cap; over → TOO_BIG."""
    if os.path.islink(path) or not os.path.isfile(path):
        _err("NO_FILE", f"{os.path.basename(str(path))} is missing or not a regular file")
    with open(path, "rb") as f:
        b = f.read(cap + 1)
    if len(b) > cap:
        _err("TOO_BIG", f"{os.path.basename(str(path))} is over {cap // 1024} KB")
    return b


def _read_env():
    with open(U.ROOT / ".env", encoding="utf-8") as f:
        return f.read(1024 * 1024)


def _env_text():
    """The workspace .env ('' when there is none). command_listener replaces it: a Windows PermissionError
    mid-swap waits the window out (read_retry); still unreadable → OSError."""
    try:
        return read_retry(_read_env)
    except FileNotFoundError:
        return ""


def _env_keys():
    """DATA_ keys in the workspace .env → {name: value}. Read here (the parent) only; the child never
    sees them."""
    out = {}
    try:
        lines = _env_text().splitlines()
    except OSError:
        return out
    for line in lines:
        s = line.strip()
        if s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip().strip("'\"")
        if KEY_RE.match(k) and v:
            out[k] = v
    return out


def _env_values():
    """Every value in the workspace .env (any name: exchange keys too; not *_PATH / *_URL), 12 characters or longer, with their URL-encoded
    forms — a request holding one is refused (稽核複審 P1, the parent's own layer: a script that read .env some other
    way still cannot have Blave carry it out). .env still unreadable after the retries → OSError: the caller fails the
    run rather than send with an empty list."""
    out = set()
    lines = _env_text().splitlines()
    for line in lines:
        k, sep, v = line.strip().partition("=")
        v = v.strip().strip("'\"")
        name = k.strip()
        # a path or a URL is configuration, not a secret (SINOPAC_CA_PATH=/Users/… would refuse every request)
        if sep and not name.startswith("#") and not name.upper().endswith(("_PATH", "_URL")) and len(v) >= 12:
            out.update({v, quote(v, safe=""), quote_plus(v)})
    return sorted(out, key=len, reverse=True)


def key_name_ok(name):
    """A data-source key name the app's form could have written (shell/datasrc.js): DATA_<SRC>_<FIELD>,
    the source not starting with DATA, and never exchange-shaped (DATA_API_KEY reads as the key of an
    exchange called DATA)."""
    m = KEY_RE.match(name or "")
    if not m or m.group(1).startswith("DATA"):
        return False
    suf = next((s for s in VENUE_SUFFIX if name.endswith(s)), None)
    return not (suf and not name[:-len(suf)].startswith("DATA_"))


def _mask_forms(values):
    forms = set()
    for v in values:
        if len(v) >= 4:
            forms.update({v, quote(v, safe=""), quote_plus(v)})
    return sorted(forms, key=len, reverse=True)


def mask(text, forms):
    for f in forms:
        if f:
            text = text.replace(f, "***")
    return text


# ── cron / domains / draft fields ──────────────────────────────────────────────

_CRON_FIELD = re.compile(r"^[0-9*,/-]+$")
_CRON_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def check_cron(expr):
    """5 numeric fields; the minute field one number = at most hourly (same rule as report-schedules §2)."""
    if not isinstance(expr, str) or not expr.isascii():
        _err("BAD_CRON", "the schedule is 5 cron fields")
    parts = expr.split()
    if len(parts) != 5 or not all(_CRON_FIELD.match(p) for p in parts):
        _err("BAD_CRON", "the schedule is 5 cron fields of digits, * , / -")
    if not re.fullmatch(r"\d{1,2}", parts[0]) or int(parts[0]) > 59:
        _err("BAD_CRON", "the minute field is one number (at most once an hour)")
    for p, (lo, hi) in zip(parts, _CRON_RANGES):
        for piece in p.split(","):
            base, _, step = piece.partition("/")
            if step and (not step.isdigit() or int(step) < 1):
                _err("BAD_CRON", f"bad step in {p!r}")
            if base == "*":
                continue
            a, _, b = base.partition("-")
            if not a.isdigit() or (b and not b.isdigit()):
                _err("BAD_CRON", f"bad field {p!r}")
            if not lo <= int(a) <= hi or (b and not int(a) <= int(b) <= hi):
                _err("BAD_CRON", f"field {p!r} is out of range")
    return " ".join(parts)


def check_domain(host):
    if not isinstance(host, str):
        _err("BAD_DOMAIN", "a domain is a host name")
    h = host.strip().rstrip(".").lower()
    try:
        h = h.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        _err("BAD_DOMAIN", f"{_clean(host, 60)!r} is not a host name")
    try:
        ipaddress.ip_address(h.strip("[]"))
        _err("BAD_DOMAIN", f"{h}: an IP address, not a host name")
    except ValueError:
        pass
    if len(h) > 253 or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", h):
        _err("BAD_DOMAIN", f"{_clean(host, 60)!r} is not a full host name (like www.example.gov.tw)")
    if h == "localhost" or h.endswith((".local", ".internal", ".localhost")):
        _err("BAD_DOMAIN", f"{h}: not a public site")
    if h == "blave.org" or h.endswith(".blave.org"):
        _err("BAD_DOMAIN", "Blave's own data is read by strategies through lib.data, not by a collection script")
    return h


def check_domains(hosts):
    out = []
    for h in hosts or []:
        h = check_domain(h)
        if h not in out:
            out.append(h)
    if not 1 <= len(out) <= MAX_DOMAINS:
        _err("BAD_DOMAIN", f"1–{MAX_DOMAINS} domains")
    return out


def check_keys(keys, domains):
    """job.keys = {key name: [host, …]} — where each key may be sent (spec §4, N4)."""
    if keys is None:
        return {}
    if not isinstance(keys, dict) or len(keys) > 16:
        _err("BAD_KEYS", "keys is {DATA_X_Y: [host, …]}")
    out = {}
    for name, hosts in keys.items():
        if not key_name_ok(name):
            _err("BAD_KEYS", f"{_clean(name, 60)!r} is not a data-source key name")
        if not isinstance(hosts, list) or not hosts or any(h not in domains for h in hosts):
            _err("BAD_KEYS", f"{name}: hosts must be among the confirmed domains")
        out[name] = sorted(set(hosts))
    return out


def _check_human(s):
    return U._clean_text(s, MAX_HUMAN, "human")


def _check_what(s):
    return U._clean_text(s, MAX_WHAT, "what")


def _check_publish(p):
    if p is None:
        return None
    U.parse_publish(p)
    return str(p)


# ── the static gate (spec §7.2) ────────────────────────────────────────────────

def _const_expr(node):
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_const_expr(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return all(k is not None and _const_expr(k) for k in node.keys) and all(_const_expr(v) for v in node.values)
    if isinstance(node, ast.UnaryOp):
        return _const_expr(node.operand)
    if isinstance(node, ast.BinOp):
        return _const_expr(node.left) and _const_expr(node.right)
    return False


def _bad_name(name, attr=False):
    if name in BAD_NAMES and (attr or name not in BAD_NAME_ONLY_ATTR):
        return True
    return attr and name.startswith(BAD_PREFIXES) or (not attr and "__" in name)


def gate(raw, domains, key_values=()):
    """Problems as [(line, rule)] — empty = passes. Whitelist, fail-closed. Stops mistakes and copied code;
    an author who means to get around it can (spec §7.1)."""
    probs = []

    def bad(node, msg):
        probs.append((getattr(node, "lineno", 0) or 0, msg))

    if len(raw) > MAX_SCRIPT:
        return [(0, f"collect.py is over {MAX_SCRIPT // 1024} KB")]
    try:
        src = raw.decode("utf-8")
    except UnicodeDecodeError:
        return [(0, "collect.py is not UTF-8")]
    try:
        tree = ast.parse(src, "collect.py")
    except (SyntaxError, ValueError) as e:
        return [(getattr(e, "lineno", 0) or 0, f"not valid Python ({type(e).__name__})")]
    modules, objects, funcs = {}, {}, {}
    top_imports = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_imports.add(id(node))
            for a in node.names:
                if a.name not in ALLOWED_IMPORTS:
                    bad(node, f"import {a.name}: not allowed (only {', '.join(ALLOWED_IMPORTS)}; from io import StringIO)")
                elif a.asname:
                    bad(node, f"import {a.name} as {a.asname}: a module is never renamed")
                else:
                    root = a.name.split(".")[0]
                    modules[root] = _GATE_MODULES[root]
        elif isinstance(node, ast.ImportFrom):
            top_imports.add(id(node))
            mod = node.module or ""
            if node.level or (mod not in ALLOWED_IMPORTS and mod not in FROM_ONLY):
                bad(node, f"from {mod or '.'} import …: not allowed")
                continue
            m = _GATE_MODULES[mod]
            for a in node.names:
                if a.name == "*":
                    bad(node, f"from {mod} import *: name what you use")
                    continue
                if mod in FROM_ONLY and a.name not in FROM_ONLY[mod]:
                    bad(node, f"from {mod} import {a.name}: only {', '.join(FROM_ONLY[mod])}")
                    continue
                if _bad_name(a.name, attr=True) or (a.asname and _bad_name(a.asname)):
                    bad(node, f"from {mod} import {a.name}: not allowed")
                    continue
                obj = getattr(m, a.name, None)
                if obj is None or isinstance(obj, types.ModuleType):
                    bad(node, f"from {mod} import {a.name}: import names that are not modules")
                    continue
                objects[a.asname or a.name] = obj
        elif isinstance(node, ast.FunctionDef):
            funcs[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and _const_expr(node.value):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if not all(isinstance(t, ast.Name) for t in targets):
                bad(node, "a top-level constant is NAME = literal")
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            pass
        else:
            bad(node, "the top level holds only imports, constants (NAME = literal) and def")

    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    hosts_ok = set(domains or ())
    for node in ast.walk(tree):
        cls = type(node).__name__
        for field, value in ast.iter_fields(node):
            if field == "type_comment" or (cls, field) in _NOT_IDENT_FIELDS:
                continue
            for v in (value if isinstance(value, list) else [value]):
                if not isinstance(v, str):
                    continue
                attr = (cls, field) in _ATTR_FIELDS
                parts = v.split(".") if (cls, field) in (("ImportFrom", "module"), ("alias", "name")) else [v]
                if any(_bad_name(x, attr=attr) or (not attr and "__" in x) for x in parts if x != "*"):
                    bad(node, f"{cls}.{field} {_clean(v, 40)!r}: not allowed")
    for node in ast.walk(tree):
        if isinstance(node, BAD_NODES):
            bad(node, f"{type(node).__name__} is not allowed (no class, global, nonlocal, yield, async, match, type parameters)")
        elif isinstance(node, (ast.Import, ast.ImportFrom)) and id(node) not in top_imports:
            bad(node, "imports go at the top of the file")
        elif isinstance(node, ast.Name):
            if _bad_name(node.id):
                bad(node, f"{node.id}: not allowed")
            elif node.id in modules:
                p = parents.get(id(node))
                if not (isinstance(node.ctx, ast.Load) and isinstance(p, ast.Attribute) and p.value is node):
                    bad(node, f"module {node.id} is used only as {node.id}.<name> (no alias, argument or container)")
            elif node.id in objects and not isinstance(node.ctx, ast.Load):
                bad(node, f"{node.id} is an imported name — do not rebind it")
        elif isinstance(node, ast.arg):
            if _bad_name(node.arg) or node.arg in modules:
                bad(node, f"argument {node.arg}: not allowed")
        elif isinstance(node, ast.FunctionDef):
            if _bad_name(node.name) or node.name in modules:
                bad(node, f"def {node.name}: not allowed")
        elif isinstance(node, ast.Attribute):
            if _bad_name(node.attr, attr=True):
                bad(node, f".{node.attr}: not allowed")
            p = parents.get(id(node))
            if not (isinstance(p, ast.Attribute) and p.value is node):
                _gate_chain(node, modules, objects, bad)
        elif isinstance(node, ast.keyword):
            if node.arg is not None and "__" in node.arg:
                bad(node, f"{node.arg}=: not allowed")
        elif isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            s = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
            if "__" in s:
                bad(node, "a string holding __ is not allowed")
            for scheme, netloc in URL_RE.findall(s):
                host = (urlsplit(f"{scheme}://{netloc}").hostname or "").lower()
                if scheme.lower() != "https":
                    bad(node, f"{scheme}:// — only https:// pages can be fetched")
                elif host not in hosts_ok:
                    bad(node, f"{host or netloc}: not among the confirmed domains ({', '.join(sorted(hosts_ok)) or 'none'})")
            for v in key_values:
                if (len(v) >= 8 and v in s) or s == v:
                    bad(node, "holds the value of a key from .env — put the {{DATA_<SOURCE>_<FIELD>}} placeholder in params / form / headers")
                    break
    for name in ("requests", "parse"):
        f = funcs.get(name)
        if f is None:
            probs.append((0, f"def {name}(…) is missing"))
            continue
        a = f.args
        if len(a.args) != 1 or a.posonlyargs or a.vararg or a.kwonlyargs or a.kwarg or a.defaults:
            bad(f, f"def {name} takes exactly one argument")
    probs.sort()
    return probs


def _gate_chain(node, modules, objects, bad):
    """A.b.c rooted at an imported module or name: walk the real objects segment by segment; any segment
    that is a module (other than a declared submodule like html.parser) is refused (audit M1:
    re.enum.bltns.getattr, collections.abc.sys.modules)."""
    parts = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if not isinstance(cur, ast.Name):
        return
    root = cur.id
    if root in modules:
        obj, path = modules[root], root
    elif root in objects:
        obj, path = objects[root], root
    else:
        return
    for p in reversed(parts):
        if _bad_name(p, attr=True):
            return   # already reported
        try:
            obj = getattr(obj, p)
        except Exception:
            bad(node, f"{path}.{p}: no such name")
            return
        path += "." + p
        if isinstance(obj, types.ModuleType) and path not in DECLARED_SUBMODULES:
            bad(node, f"{path}: reaches a module — use only the names the allowed modules define")
            return


def gate_or_raise(raw, domains, key_values=()):
    probs = gate(raw, domains, key_values)
    if probs:
        _err("GATE", "; ".join(f"line {n}: {m}" if n else m for n, m in probs[:8]))


# ── the child (spec §7.4) ──────────────────────────────────────────────────────

# Runs as `python -I -c BOOT requests|parse`, the script and its one input on stdin. Order (audit M2):
# read stdin → preload everything a legitimate script lazily imports → compile → install the hook →
# exec the code object once (a one-shot permit) → call the one function → one JSON line on stdout.
# After the hook: no import, exec or compile; open() read-only under the tz database; nothing else
# outside ALLOWED_EVENTS. A refusal writes BLOCK_MARK to stderr and raises PermissionError.
BOOT = r'''
import faulthandler
faulthandler.dump_traceback_later(%(limit)d, exit=True)


def _boot():
    import sys, json, os, codecs
    mode = sys.argv[1]
    req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    import _strptime, re, math, datetime, time, decimal, csv, html, html.parser, html.entities, collections
    import collections.abc, itertools, functools, zoneinfo, io, encodings, unicodedata, stringprep, locale, calendar
    for c in ("utf_8", "big5", "cp950", "big5hkscs", "gbk", "gb18030", "latin_1", "cp1252", "shift_jis", "idna", "ascii", "utf_16", "utf_8_sig"):
        codecs.lookup(c)
    zoneinfo.ZoneInfo("Asia/Taipei")
    datetime.datetime.strptime("2026-01-02 03:04", "%%Y-%%m-%%d %%H:%%M").strftime("%%Y")
    sys.dont_write_bytecode = True
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    except Exception:
        pass
    allowed_mods = %(mods)r
    mods = {n: sys.modules[n] for n in allowed_mods + ("io",)}
    from_only = %(from_only)r
    # every time zone file, as the exact path string zoneinfo opens it with (os.path.join(TZPATH entry, key)); the hook
    # only looks a str up in this set (稽核複審 P1: a script that reaches real builtins can rewrite realpath's helpers)
    tzfiles = set()
    for p in zoneinfo.TZPATH:
        for dp, dn, fn in os.walk(p):
            for f in fn:
                tzfiles.add(os.path.join(dp, f))
    tzfiles = frozenset(tzfiles)
    code = compile(req.pop("script"), "collect.py", "exec")
    arg = datetime.date.fromisoformat(req["today"]) if mode == "requests" else req["responses"]
    del req

    inner = {n: sys.modules[n] for n in sys.modules if n == "_strptime" or n.startswith("encodings.")}

    def _imp(name, globals=None, locals=None, fromlist=(), level=0):
        if level == 0 and name in inner:   # what C code imports lazily (datetime.strptime, codecs): preloaded above
            return inner[name]
        if level == 0 and name in mods and (name not in from_only or (fromlist and all(f in from_only[name] for f in fromlist))):
            return mods[name] if fromlist else mods[name.split(".")[0]]
        raise ImportError("import " + str(name)[:40] + " is not allowed")

    import builtins as _b
    safe = {k: getattr(_b, k) for k in %(builtins)r if hasattr(_b, k)}
    safe["__import__"] = _imp
    g = {"__builtins__": safe, "__name__": "collect"}

    # The hook calls nothing the script could rewrite (稽核複審 P1): every builtin it needs is bound into the closure
    # here, types are compared with `is`, strings only checked for membership in frozensets built above, no stdlib
    # function is called. A script that reached the real builtins dict and replaced isinstance / set / any / realpath
    # used to turn a refusal into a pass.
    def make(tzfiles, allowed, write, permit, _type, _str, _int, _tuple, _len, _refuse):
        def hook(event, args):
            if event in allowed:
                return
            if event == "exec" and permit:
                permit.pop()
                return
            if event == "open" and _type(args) is _tuple and _len(args) == 3:
                path, mode, flags = args
                if _type(path) is _str and path in tzfiles and (
                        (_type(mode) is _str and (mode == "r" or mode == "rb" or mode == "rt"))
                        or (mode is None and _type(flags) is _int and flags & %(wflags)d == 0)):
                    return
            ev = event[:60] if _type(event) is _str else "?"
            write("\n%(mark)s " + ev + "\n")
            raise _refuse("blocked: " + ev)
        return hook

    # Loading a module without an audit event (稽核 P1-1): _imp.create_builtin (BuiltinImporter.create_module) raises no
    # "import" event, and the bundled interpreter has _posixsubprocess, _socket, _ctypes … built in. Everything a legitimate
    # script needs is loaded above; importlib looks these names up on _imp at call time, so removing them cuts every loader.
    import _imp
    for n in ("create_builtin", "create_dynamic", "exec_builtin", "exec_dynamic", "init_frozen", "get_frozen_object"):
        if hasattr(_imp, n):
            delattr(_imp, n)
    del _imp, n
    sys.addaudithook(make(tzfiles, frozenset(%(events)r), sys.stderr.write, [1], type, str, int, tuple, len, PermissionError))
    del make
    try:
        exec(code, g)
        fn = g.get(mode)
        if not callable(fn):
            raise TypeError(mode + "() is missing")
        out = fn(arg)
        line = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    except BaseException as e:
        lines = []
        tb = e.__traceback__
        while tb is not None:
            lines.append(tb.tb_lineno)
            tb = tb.tb_next
        msg = (type(e).__name__ + ": " + str(e))[:300].replace("\n", " ")
        sys.stderr.write("\n%(err)s " + msg + " (collect.py lines " + " > ".join(str(n) for n in lines[1:6]) + ")\n")
        sys.stderr.flush()
        os._exit(1)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()
    os._exit(0)


_boot()
'''

SAFE_BUILTINS = ("abs", "all", "any", "ascii", "bin", "bool", "bytearray", "bytes", "callable", "chr", "complex",
                 "dict", "divmod", "enumerate", "filter", "float", "frozenset", "hash", "hex", "int", "isinstance",
                 "issubclass", "iter", "len", "list", "map", "max", "min", "next", "oct", "ord", "pow", "print",
                 "range", "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum", "tuple", "zip",
                 "None", "True", "False", "Exception", "ValueError", "KeyError", "IndexError", "TypeError",
                 "ZeroDivisionError", "AttributeError", "StopIteration", "ArithmeticError", "LookupError",
                 "OverflowError", "UnicodeError", "UnicodeDecodeError", "UnicodeEncodeError", "RuntimeError",
                 "NotImplementedError", "NotImplemented", "Ellipsis")


def boot_code(limit=CHILD_S):
    return BOOT % {"limit": limit, "mods": ALLOWED_IMPORTS, "from_only": FROM_ONLY, "builtins": SAFE_BUILTINS,
                   "events": ALLOWED_EVENTS, "mark": BLOCK_MARK, "err": ERROR_MARK,
                   "wflags": os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND}


def _child_env():
    """A small allowlist (spec §7.4): no BLAVE_*, no DATA_*, no cloud credentials."""
    if os.name == "nt":
        names = ("SystemRoot", "SYSTEMDRIVE", "PATH", "PATHEXT", "TEMP", "TMP", "COMSPEC", "LANG")
        up = {k.upper(): v for k, v in os.environ.items()}
        return {k: up[k.upper()] for k in names if k.upper() in up}
    return {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}


def _kill_tree(proc):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.killpg(proc.pid, 9)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def _python():
    return sys.executable


def run_child(mode, raw, payload, limit=CHILD_S):
    """→ {"out": parsed JSON | None, "status": ok|timeout|blocked|failed, "err": str, "stderr": tail}."""
    work = tempfile.mkdtemp(prefix="blave-collect-")
    data = json.dumps({"script": raw.decode("utf-8"), **payload}, ensure_ascii=False).encode("utf-8")
    kw = {"cwd": work, "env": _child_env(), "stdin": subprocess.PIPE, "stdout": subprocess.PIPE,
          "stderr": subprocess.PIPE}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kw["start_new_session"] = True
    out_buf, err_buf, over, blocked_ev = bytearray(), bytearray(), [], []
    t0 = time.monotonic()
    try:
        proc = subprocess.Popen([_python(), "-I", "-c", boot_code(limit), mode], **kw)
    except OSError as e:
        shutil.rmtree(work, ignore_errors=True)
        return {"out": None, "status": "failed", "err": f"could not start python ({type(e).__name__})", "stderr": ""}

    def pump_out():
        while True:
            b = proc.stdout.read(65536)
            if not b:
                return
            out_buf.extend(b)
            if len(out_buf) > MAX_OUTPUT + 1024:
                over.append(1)
                _kill_tree(proc)
                return

    mark = BLOCK_MARK.encode()

    def pump_err():
        # look for the refusal mark before trimming (a chunk boundary can split it: the previous tail is searched with it),
        # so a script that writes a lot to stderr after a refusal cannot push the mark out (稽核 P3-1)
        while True:
            b = proc.stderr.read(65536)
            if not b:
                return
            if not blocked_ev and mark in bytes(err_buf[-len(mark):]) + b:
                tail = (bytes(err_buf[-len(mark):]) + b).split(mark, 1)[1]
                blocked_ev.append(tail[:80].decode("utf-8", "replace").strip().split("\n", 1)[0][:60])
            err_buf.extend(b)
            if len(err_buf) > LOG_CAP:
                del err_buf[:len(err_buf) - LOG_CAP]

    threads = [threading.Thread(target=pump_out, daemon=True), threading.Thread(target=pump_err, daemon=True)]
    for t in threads:
        t.start()
    try:
        proc.stdin.write(data)
        proc.stdin.close()
    except OSError:
        pass
    killed = False
    try:
        proc.wait(timeout=limit + CHILD_GRACE_S)
    except subprocess.TimeoutExpired:
        killed = True
        _kill_tree(proc)
        proc.wait()
    for t in threads:
        t.join(5)
    shutil.rmtree(work, ignore_errors=True)
    elapsed = time.monotonic() - t0
    err = err_buf.decode("utf-8", "replace")
    if blocked_ev or BLOCK_MARK in err:
        ev = blocked_ev[0] if blocked_ev else err.split(BLOCK_MARK, 1)[1].strip().split("\n", 1)[0][:60]
        return {"out": None, "status": "blocked", "err": f"the script tried something not allowed ({ev})", "stderr": err}
    if killed or ("Timeout (" in err and elapsed >= limit - 1):
        return {"out": None, "status": "timeout", "err": f"{mode}() ran over {limit} s", "stderr": err}
    if over:
        return {"out": None, "status": "failed", "err": f"{mode}() returned over {MAX_OUTPUT // (1024 * 1024)} MB", "stderr": err}
    if proc.returncode != 0:
        msg = err.split(ERROR_MARK, 1)[1].strip().split("\n", 1)[0] if ERROR_MARK in err else f"exit code {proc.returncode}"
        return {"out": None, "status": "failed", "err": f"{mode}() failed: {msg}", "stderr": err}
    lines = bytes(out_buf).decode("utf-8", "replace").strip().splitlines()
    try:
        out = json.loads(lines[-1]) if lines else None
    except ValueError:
        out = None
    if out is None and not (lines and lines[-1] == "null"):
        return {"out": None, "status": "failed", "err": f"{mode}() printed no JSON result", "stderr": err}
    return {"out": out, "status": "ok", "err": "", "stderr": err}


# ── the parent's fetch (spec §7.3) ─────────────────────────────────────────────

class Blocked(Exception):
    """A request the script listed that breaks the rules — the run is `blocked`."""


class Failed(Exception):
    """A request that could not be made for a reason outside the script (DNS to a private address,
    a missing key) — that request gets an error, the run is not `blocked`."""


def _resolve(host):
    return [i[4][0] for i in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]


def addr_ok(ip):
    try:
        a = ipaddress.ip_address(str(ip).split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6:
        if a in NET64 or a in NET_COMPAT:
            return False
        if a.ipv4_mapped is not None:
            return a.ipv4_mapped.is_global
    return a.is_global


def _cafile():
    """certifi only (spec §7.3); the bundled interpreter has no system store to fall back on."""
    try:
        import certifi
        return certifi.where()
    except Exception as e:
        raise ssl.SSLError(f"no certificate bundle ({type(e).__name__})")


class _PinnedHTTPS(http.client.HTTPSConnection):
    """Connects to the address that was checked, never re-resolving; SNI and Host stay the host name."""

    def __init__(self, host, ip, timeout, context):
        super().__init__(host, 443, timeout=timeout, context=context)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _http_once(host, ip, method, target, headers, body, timeout, deadline):
    """One HTTPS exchange → (status, {header: value}, body bytes | None if over MAX_RESPONSE).
    The fetch deadline is real (稽核 P2-1): a watchdog shuts the socket when it passes (a site sending one byte at a time
    cannot hold a read past it), and every read is one recv (read1) under a timeout no longer than what is left."""
    ctx = ssl.create_default_context(cafile=_cafile())
    conn = _PinnedHTTPS(host, ip, timeout, ctx)
    expired = []

    def _abort():
        expired.append(1)
        sock = conn.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    dog = threading.Timer(max(0.0, deadline - time.monotonic()), _abort)
    dog.daemon = True
    dog.start()
    try:
        conn.request(method, target, body=body, headers=headers)
        resp = conn.getresponse()
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        buf = bytearray()
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or expired:
                raise TimeoutError("deadline")
            if conn.sock is not None:
                conn.sock.settimeout(max(0.05, min(REQUEST_S, left)))
            chunk = resp.read1(65536)
            if not chunk:
                # EOF. The watchdog's shutdown also reads as EOF (複審 R1): that is the deadline, never a cut 200;
                # and http.client's read1 does not raise IncompleteRead when Content-Length was not reached
                if expired:
                    raise TimeoutError("deadline")
                if resp.length:
                    raise http.client.IncompleteRead(bytes(buf), resp.length)
                break
            buf.extend(chunk)
            if len(buf) > MAX_RESPONSE:
                return resp.status, hdrs, None
        return resp.status, hdrs, bytes(buf)
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        if expired or deadline - time.monotonic() <= 0:
            raise TimeoutError("deadline")
        raise
    finally:
        dog.cancel()
        conn.close()


def _decode(body, ctype):
    m = re.search(r"charset=[\"']?([A-Za-z0-9._-]{1,40})", ctype or "")
    if m:
        try:
            return body.decode(m.group(1)).lstrip("﻿")
        except (LookupError, UnicodeDecodeError):
            pass
    for enc in ("utf-8", "cp950"):
        try:
            return body.decode(enc).lstrip("﻿")
        except UnicodeDecodeError:
            continue
    return body.decode("utf-8", "replace").lstrip("﻿")


def _str_map(v, what):
    if v is None:
        return {}
    if not isinstance(v, dict) or len(v) > MAX_KV:
        raise Failed(f"{what} is a map of up to {MAX_KV} strings")
    out = {}
    for k, x in v.items():
        if not isinstance(k, str) or not isinstance(x, str) or len(k) > 256 or len(x) > MAX_STR:
            raise Failed(f"{what}: names and values are strings")
        if CTRL_RE.search(k) or CTRL_RE.search(x):
            raise Failed(f"{what}: control characters are not allowed")
        out[k] = x
    return out


def _check_url(url, domains):
    """→ (host, path, query) or raises Blocked (the rules) / Failed (malformed)."""
    if not isinstance(url, str) or not url or len(url) > MAX_STR:
        raise Failed("url is a string")
    if re.search(r"[\s\\\x00-\x1f\x7f]", url):
        raise Blocked("url holds whitespace, a backslash or a control character")
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise Failed("url is not readable")
    if u.scheme.lower() != "https":
        raise Blocked("only https:// can be fetched")
    if u.username is not None or u.password is not None or "@" in u.netloc:
        raise Blocked("url carries a user name or password")
    if port not in (None, 443):
        raise Blocked("only port 443")
    host = (u.hostname or "").lower()
    try:
        ipaddress.ip_address(host)
        raise Blocked("an IP address, not a host name")
    except ValueError:
        pass
    if host not in domains:
        raise Blocked(f"{host or '?'} is not a confirmed domain")
    if PLACEHOLDER_RE.search(url):
        raise Blocked("a key placeholder goes in params, form or headers — never in the url")
    return host, u.path or "/", u.query


def _fill(text, host, policy, env, used, missing):
    """Replace {{DATA_…}} placeholders. policy None = try (any valid key, recorded by host); else job.keys."""
    def one(m):
        name = m.group(1)
        if not key_name_ok(name):
            raise Blocked(f"{name[:40]} is not a data-source key name")
        if policy is not None and host not in policy.get(name, ()):
            raise Blocked(f"key {name} is not confirmed for {host}")
        if name not in env:
            missing.setdefault(name, set()).add(host)   # the host it would go to: the app's 加金鑰 box says so
            raise Failed(f"key {name} is not set up (資料頁的金鑰)")
        used.setdefault(name, set()).add(host)
        return env[name]
    return PLACEHOLDER_RE.sub(one, text)


def prepare(req, domains, policy, env, secrets_out=()):
    """One request from requests() → a prepared dict, or raises Blocked / Failed. Keys are filled in
    here, in this process's memory only. secrets_out = _env_values(): a request already holding one is refused."""
    if not isinstance(req, dict) or set(req) - {"method", "url", "params", "form", "headers"}:
        raise Failed("a request is {method, url, params, form, headers}")
    if secrets_out:
        flat = [req.get("url")] + [x for k in ("params", "form", "headers") if isinstance(req.get(k), dict)
                                   for kv in req[k].items() for x in kv]
        if any(isinstance(x, str) and any(v in x for v in secrets_out) for x in flat):
            raise Blocked("the request holds a value from .env")
    method = req.get("method", "GET")
    if method not in ("GET", "POST"):
        raise Blocked("method is GET or POST")
    host, path, query = _check_url(req.get("url"), domains)
    params, form, headers = _str_map(req.get("params"), "params"), _str_map(req.get("form"), "form"), _str_map(req.get("headers"), "headers")
    if form and method != "POST":
        raise Failed("form goes with POST")
    for name in headers:
        low = name.lower()
        if not HEADER_NAME_RE.match(name):
            raise Blocked("a header name is not a token")
        if low in BAD_HEADERS or low.startswith("proxy-"):
            raise Blocked(f"header {name} is not allowed")
    used, missing = {}, {}
    keyed = {"params": set(), "form": set(), "headers": set()}
    out = {}
    errors = []
    for where, m in (("params", params), ("form", form), ("headers", headers)):
        filled = {}
        for k, v in m.items():
            if PLACEHOLDER_RE.search(k):
                raise Blocked("a key placeholder goes in a value, not a name")
            try:
                nv = _fill(v, host, policy, env, used, missing)
            except Failed as e:
                errors.append(str(e))
                continue
            if nv != v:
                keyed[where].add(k)
            filled[k] = nv
        out[where] = filled
    if errors:
        e = Failed(errors[0])
        e.missing = {k: sorted(v) for k, v in missing.items()}
        raise e
    qs = parse_qsl(query, keep_blank_values=True) + list(out["params"].items())
    return {"method": method, "host": host, "path": path, "query": urlencode(qs), "params": out["params"],
            "form": out["form"], "headers": out["headers"], "keyed": keyed, "used": used,
            "shape": {"method": method, "host": host, "path": path,
                      "keys": sorted({(w, k, PLACEHOLDER_RE.search(src[k]).group(1))
                                      for w, src in (("params", params), ("form", form), ("headers", headers))
                                      for k in keyed[w]})}}


def _redirect(p, location, status, secret_values):
    """The next hop of a redirect, re-checked by the caller. Changing host drops every keyed header,
    form field and query parameter (urllib would carry Authorization along, N4)."""
    cur = f"https://{p['host']}{p['path']}" + (f"?{p['query']}" if p["query"] else "")
    nxt = urljoin(cur, location)
    q = dict(p)
    q["url"] = nxt
    if status in (301, 302, 303) and p["method"] == "POST" or status == 303:
        q["method"], q["form"] = "GET", {}
    host_now = (urlsplit(nxt).hostname or "").lower()
    if host_now != p["host"]:
        q["headers"] = {k: v for k, v in p["headers"].items() if k not in p["keyed"]["headers"]}
        q["form"] = {k: v for k, v in q["form"].items() if k not in p["keyed"]["form"]}
        q["drop_secrets"] = True
    return q


def _retry_after(v, now=None):
    """A Retry-After header (seconds or an HTTP date) → seconds from now, None when absent or unreadable."""
    v = (v or "").strip()
    if re.fullmatch(r"\d{1,7}", v):
        return int(v)
    try:
        from email.utils import parsedate_to_datetime
        return max(0, int(parsedate_to_datetime(v).timestamp() - (_now_ts() if now is None else now)))
    except (TypeError, ValueError, OverflowError):
        return None


def fetch_all(prepared, domains, secret_values, budget=FETCH_BUDGET_S, sleep=time.sleep, clock=time.monotonic):
    """Fetch each prepared request in order (None = refused before, gets its error from the caller).
    → (responses, log lines, blocked reason | None)."""
    start = clock()
    deadline = start + budget
    last_at = {}
    responses, log, blocked = [], [], None
    for p in prepared:
        if isinstance(p, dict) and "error" in p:
            responses.append({"status": 0, "text": None, "error": p["error"]})
            continue
        cur = p
        res = None
        for hop in range(MAX_REDIRECTS + 1):
            left = deadline - clock()
            if left <= 0:
                res = {"status": 0, "text": None, "error": "deadline"}
                log.append(f"{cur['method']} {cur['host']}{cur['path']} → deadline")
                break
            host = cur["host"]
            gap = HOST_GAP_S - (clock() - last_at[host]) if host in last_at else 0
            if gap > 0:
                if gap >= left:
                    res = {"status": 0, "text": None, "error": "deadline"}
                    break
                sleep(gap)
            last_at[host] = clock()
            try:
                ips = _resolve(host)
            except OSError:
                res = {"status": 0, "text": None, "error": f"{host} could not be resolved"}
                log.append(f"{cur['method']} {host}{cur['path']} → DNS failed")
                break
            if not ips or not all(addr_ok(ip) for ip in ips):
                res = {"status": 0, "text": None, "error": f"{host} 解析到內網位址"}
                log.append(f"{cur['method']} {host}{cur['path']} → resolves to a private address")
                break
            body = urlencode(list(cur["form"].items())).encode() if cur["method"] == "POST" else None
            headers = {"User-Agent": USER_AGENT, "Accept": "*/*", **cur["headers"]}
            if body is not None and not any(k.lower() == "content-type" for k in headers):
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            target = cur["path"] + (f"?{cur['query']}" if cur["query"] else "")
            try:
                left = deadline - clock()
                status, hdrs, data = _http_once(host, ips[0], cur["method"], target, headers, body,
                                                max(0.1, min(REQUEST_S, left)), deadline)
            except TimeoutError:
                res = {"status": 0, "text": None, "error": "deadline" if deadline - clock() <= 0 else "timed out"}
                log.append(f"{cur['method']} {host}{cur['path']} → timed out")
                break
            except (OSError, http.client.HTTPException, ssl.SSLError) as e:
                res = {"status": 0, "text": None, "error": f"connection failed ({type(e).__name__})"}
                log.append(f"{cur['method']} {host}{cur['path']} → {type(e).__name__}")
                break
            log.append(f"{cur['method']} {host}{cur['path']} → {status}")
            if status in (301, 302, 303, 307, 308) and hdrs.get("location"):
                if hop == MAX_REDIRECTS:
                    res = {"status": status, "text": None, "error": "too many redirects"}
                    break
                nxt = _redirect(cur, hdrs["location"], status, secret_values)
                try:
                    h2, p2, q2 = _check_url(nxt["url"], domains)
                except Blocked as e:
                    blocked = blocked or f"redirect: {e}"
                    res = {"status": status, "text": None, "error": f"redirect refused: {e}"}
                    break
                except Failed as e:
                    res = {"status": status, "text": None, "error": f"redirect refused: {e}"}
                    break
                if nxt.get("drop_secrets"):
                    q2 = urlencode([(k, v) for k, v in parse_qsl(q2, keep_blank_values=True)
                                    if not any(s and s in v for s in secret_values)])
                nxt.update(host=h2, path=p2, query=q2,
                           keyed={"params": set(), "form": set(), "headers": set()} if nxt.get("drop_secrets") else cur["keyed"])
                cur = nxt
                continue
            if data is None:
                res = {"status": status, "text": None, "error": f"response over {MAX_RESPONSE // (1024 * 1024)} MB"}
                break
            res = {"status": status, "text": _decode(data, hdrs.get("content-type")), "error": None}
            if status in (429, 503):
                res["retry_after"] = _retry_after(hdrs.get("retry-after"))
            break
        responses.append(res)
    return responses, log, blocked


# ── one cycle: requests() → fetch → parse() ────────────────────────────────────

def _valid_rows(out, fields, today):
    """parse()'s output → (rows {date: values}, dropped). Raises Failed on a bad shape (spec §7.5)."""
    if not isinstance(out, list):
        raise Failed("parse() returns a list of {date, values}")
    if len(out) > MAX_OUT_ROWS:
        raise Failed(f"parse() returned over {MAX_OUT_ROWS} rows")
    rows, dropped = {}, 0
    for r in out:
        if not isinstance(r, dict) or not isinstance(r.get("date"), str) or not isinstance(r.get("values"), dict):
            raise Failed("each row is {\"date\": \"YYYY-MM-DD\", \"values\": {field: number}}")
        try:
            day = _date.fromisoformat(r["date"]) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"]) else None
        except ValueError:
            day = None
        if day is None:
            raise Failed(f"date {_clean(r['date'], 20)!r} is not YYYY-MM-DD")
        unknown = [k for k in r["values"] if k not in fields]
        if unknown:
            raise Failed(f"{_clean(unknown[0], 32)!r} is not a field of this data ({', '.join(fields)})")
        if r["date"] in rows:
            raise Failed(f"{r['date']} appears twice")
        vals = {}
        for k, v in r["values"].items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
                vals = None
                break
            vals[k] = float(v)
        if not vals or day > today:
            dropped += 1
            rows[r["date"]] = None
            continue
        rows[r["date"]] = vals
    return {d: v for d, v in rows.items() if v is not None}, dropped


def cycle(raw, domains, fields, policy, today=None, started=None):
    """One full run, nothing written. policy None = a try (keys recorded as used); else job.keys.
    → {status, err, rows, dropped, shapes, used, missing, log, stderr}."""
    today = today or _today()
    env = _env_keys()
    forms = _mask_forms(env.values())
    res = {"status": "failed", "err": "", "rows": {}, "dropped": 0, "shapes": [], "used": {}, "missing": [],
           "log": [], "stderr": ""}
    t0 = time.monotonic() if started is None else started   # run(): the time before the cycle counts too
    a = run_child("requests", raw, {"today": today.isoformat()})
    res["stderr"] = a["stderr"]
    if a["status"] != "ok":
        res.update(status=a["status"], err=a["err"])
        return res
    reqs = a["out"]
    if not isinstance(reqs, list):
        res["err"] = "requests() returns a list"
        return res
    if not reqs:
        res["err"] = "requests() returned no request"
        return res
    prepared, blocked, missing, key_failed = [], None, {}, set()
    try:
        env_out = _env_values()
    except OSError:
        res["err"] = ".env could not be read"
        return res
    for i, r in enumerate(reqs):
        if i >= MAX_REQUESTS:
            blocked = blocked or f"more than {MAX_REQUESTS} requests"
            prepared.append({"error": f"over {MAX_REQUESTS} requests"})
            continue
        try:
            p = prepare(r, domains, policy, env, env_out)
            prepared.append(p)
            res["shapes"].append(p["shape"])
            for k, hs in p["used"].items():
                res["used"].setdefault(k, set()).update(hs)
        except Blocked as e:
            blocked = blocked or str(e)
            prepared.append({"error": f"refused: {e}"})
        except Failed as e:
            for k, hs in (getattr(e, "missing", None) or {}).items():
                missing.setdefault(k, set()).update(hs)
            if getattr(e, "missing", None):
                key_failed.add(len(prepared))
            prepared.append({"error": str(e)})
    res["missing"] = sorted(missing)
    res["missing_hosts"] = {k: sorted(v) for k, v in missing.items()}
    res["used"] = {k: sorted(v) for k, v in res["used"].items()}
    if blocked:
        res.update(status="blocked", err=_clean(blocked, ERR_CAP))
        return res
    budget = min(FETCH_BUDGET_S, RUN_S - (time.monotonic() - t0) - CHILD_S - CHILD_GRACE_S)   # leave parse() its time
    if budget <= 0:
        res.update(status="timeout", err=f"the run went over {RUN_S} s")
        return res
    responses, log, blocked = fetch_all(prepared, domains, list(env.values()), budget=budget)
    res["log"] = [mask(x, forms) for x in log]
    res["codes"] = [r["status"] for r in responses]
    res["retry_after"] = max((r.pop("retry_after", None) or 0 for r in responses), default=0)
    if blocked:
        res.update(status="blocked", err=_clean(blocked, ERR_CAP))
        return res
    # only a missing key stands in the way: every request that failed, failed for a key not set up yet (the app then
    # shows the draft's card with 「還缺 … 金鑰」 and lets the user add it; spec data-keys-in-data-page §4)
    failed_idx = {i for i, r in enumerate(responses) if not (r["error"] is None and 200 <= r["status"] < 300)}
    res["key_only"] = bool(missing) and failed_idx <= key_failed
    if not any(r["error"] is None and 200 <= r["status"] < 300 for r in responses):
        first = next((r["error"] or f"HTTP {r['status']}" for r in responses), "nothing fetched")
        res["err"] = _clean(mask(f"every request failed ({first})", forms), ERR_CAP)
        return res
    for r in responses:
        if r["text"] is not None:
            r["text"] = mask(r["text"], forms)
    left = RUN_S - (time.monotonic() - t0)
    if left < 3:
        res.update(status="timeout", err=f"the run went over {RUN_S} s")
        return res
    b = run_child("parse", raw, {"responses": responses}, limit=min(CHILD_S, int(left) - CHILD_GRACE_S))
    res["stderr"] = (res["stderr"] + b["stderr"])[-LOG_CAP:]
    if b["status"] != "ok":   # parse() broke: that, not the missing key, is what needs fixing
        res.update(status=b["status"], err=_clean(mask(b["err"], forms), ERR_CAP), key_only=False)
        return res
    try:
        rows, dropped = _valid_rows(b["out"], fields, today)
    except Failed as e:
        res.update(err=_clean(str(e), ERR_CAP), key_only=False)
        return res
    n_out = len(b["out"])
    if n_out:
        res["key_only"] = False   # it worked without that key: the setup card lists the missing key, nothing is blocked on it
    res.update(rows=rows, dropped=dropped, status="ok" if n_out else "empty",
               err="" if n_out else "parse() returned no rows")
    return res


# ── drafts ─────────────────────────────────────────────────────────────────────

def _collect_base():
    return os.path.join(os.path.realpath(U.ROOT), "tmp", "collect")


def _draft_dir(cd):
    """tmp/collect/cd_<12>/ of this workspace: tmp and collect real directories (no symlink on the way),
    the draft folder itself no symlink (A02, same as lib.userdata._inbound_path)."""
    if not isinstance(cd, str) or not DRAFT_RE.match(cd):
        _err("BAD_DRAFT", "not a draft id (cd_ + 12 lowercase letters or digits)")
    want = _collect_base()
    if os.path.realpath(os.path.join(os.path.realpath(U.ROOT), "tmp", "collect")) != want:
        _err("BAD_PATH", "tmp/collect is not a plain folder of this workspace")
    d = os.path.join(want, cd)
    if os.path.islink(d) or not os.path.isdir(d):
        _err("NO_DRAFT", "this draft is gone (drafts are kept 7 days) — write and try it again")
    return d


def new_draft():
    _open_guard()
    base = _collect_base()
    os.makedirs(base, exist_ok=True)
    if os.path.realpath(os.path.join(os.path.realpath(U.ROOT), "tmp", "collect")) != base:
        _err("BAD_PATH", "tmp/collect is not a plain folder of this workspace")
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    for _ in range(20):
        cd = "cd_" + "".join(secrets.choice(alphabet) for _ in range(12))
        try:
            os.mkdir(os.path.join(base, cd))
        except FileExistsError:
            continue
        return {"draft": cd, "write": f"tmp/collect/{cd}/collect.py"}
    _err("ID_FAILED", "could not pick a draft id")


def _read_draft(cd):
    """→ (dir, collect.py bytes, draft.json bytes, draft dict) — the dict validated again here."""
    d = _draft_dir(cd)
    raw = _read_regular(os.path.join(d, "collect.py"), MAX_SCRIPT)
    draw = _read_regular(os.path.join(d, "draft.json"), 64 * 1024)
    try:
        doc = json.loads(draw.decode("utf-8"))
    except ValueError:
        _err("BAD_DRAFT", "draft.json is not readable — run draft again")
    return d, raw, draw, _check_draft_doc(doc)


def _check_draft_doc(doc):
    if not isinstance(doc, dict) or doc.get("v") != 1:
        _err("BAD_DRAFT", "draft.json is not a draft — run draft again")
    sched = doc.get("schedule") or {}
    out = {"v": 1, "name": U._clean_text(doc.get("name"), U.MAX_NAME, "name"), "what": _check_what(doc.get("what")),
           "freq": doc.get("freq"), "fields": doc.get("fields"),
           "schedule": {"cron": check_cron(sched.get("cron")), "human": _check_human(sched.get("human")), "tz": TZ},
           "domains": check_domains(doc.get("domains")), "sid": doc.get("sid"), "replace": doc.get("replace"),
           "created_at": doc.get("created_at")}
    if out["freq"] not in U.FREQS:
        _err("BAD_FREQ", f"freq is one of {', '.join(U.FREQS)}")
    if not isinstance(out["fields"], list) or not out["fields"]:
        _err("BAD_FIELD", "fields missing")
    U._parse_fields([f"{f.get('key')}:{f.get('label')}" for f in out["fields"] if isinstance(f, dict)])
    if len(out["fields"]) != len([f for f in out["fields"] if isinstance(f, dict)]):
        _err("BAD_FIELD", "fields are {key, label}")
    if out["sid"] is not None and not (isinstance(out["sid"], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", out["sid"])):
        out["sid"] = None
    if out["replace"] is not None and not (isinstance(out["replace"], str) and U.ID_RE.match(out["replace"])):
        _err("BAD_DRAFT", "replace is a user data id")
    return out


def draft(cd, name, what, freq, field_specs, domains, cron, human, replace=None):
    """Register the draft the agent wrote to tmp/collect/<cd>/collect.py (checked by the gate now)."""
    _open_guard()
    d = _draft_dir(cd)
    fields = U._parse_fields(field_specs)
    if freq not in U.FREQS:
        _err("BAD_FREQ", f"freq is one of {', '.join(U.FREQS)}")
    if replace is not None:
        job = _read_job(replace)
        meta = U.read_meta(replace)
        if meta.get("kind") != "script" or job is None:
            _err("NOT_SCRIPT", f"{replace} is not a collection-script data set")
    doms = check_domains(domains)
    cron, human = check_cron(cron), _check_human(human)
    if re.search(r"<[^<>]*>|HH:MM", human):   # the guide's blank: the app shows this text on the 啟用 card
        _err("BAD_HUMAN", f"--human still has a blank to fill in: {human!r}. Write the time --cron runs at, like 每個交易日 18:00")
    raw = _read_regular(os.path.join(d, "collect.py"), MAX_SCRIPT)
    gate_or_raise(raw, doms, list(_env_keys().values()))
    sid = U._chat_sid()
    doc = {"v": 1, "name": U._clean_text(name, U.MAX_NAME, "name"), "what": _check_what(what), "freq": freq,
           "fields": fields, "schedule": {"cron": cron, "human": human, "tz": TZ},
           "domains": doms, "sid": sid, "replace": replace, "created_at": U._iso(U._now(TZ))}
    _check_draft_doc(doc)
    try:
        os.unlink(os.path.join(d, "try.json"))   # a try belongs to the draft it ran
    except OSError:
        pass
    _write_text(Path(d) / "draft.json", json.dumps(doc, ensure_ascii=False, indent=1))
    return {"draft": cd, "next": f"python3 -m lib.collect try {cd}"}


def _older_than_born(dates, born):
    return [d for d in dates if _date.fromisoformat(d) < born]


def try_draft(cd):
    """Gate + one full run of the draft; nothing written to userdata/. try.json keeps the request shapes,
    the key NAMES and where each went — never a filled-in value (N8)."""
    _open_guard()
    d, raw, draw, doc = _read_draft(cd)
    out = {"draft": cd, "script_sha256": _sha(raw), "draft_sha256": _sha(draw)}
    probs = gate(raw, doc["domains"], list(_env_keys().values()))
    if probs:
        res = {"status": "gate", "err": "; ".join(f"line {n}: {m}" if n else m for n, m in probs[:8]),
               "rows": {}, "dropped": 0, "shapes": [], "used": {}, "missing": [], "log": [], "stderr": ""}
    else:
        res = cycle(raw, doc["domains"], [f["key"] for f in doc["fields"]], None)
    dates = sorted(res["rows"])
    born = U._born_day(U.read_meta(doc["replace"]), TZ) if doc["replace"] else _today()
    older = _older_than_born(dates, born)
    have = []
    if doc["replace"]:
        have = list(U.latest_versions(U.read_rows(doc["replace"])))
        older = [x for x in older if x not in have]
    need = bool(older) and U.needs_publish({"freq": doc["freq"]}, [_date.fromisoformat(x) for x in have + dates])
    latest = {"date": dates[-1], "values": res["rows"][dates[-1]]} if dates else None
    out.update(status=res["status"], err=res["err"], requests=res["shapes"][:MAX_REQUESTS],
               keys={k: v for k, v in res["used"].items()}, missing_keys=res["missing"],
               missing_hosts=res.get("missing_hosts") or {}, key_only=bool(res.get("key_only")) and res["status"] != "ok",
               rows=len(dates), dropped=res["dropped"], first=dates[0] if dates else None, latest=latest,
               older=len(older), needs_publish=need, fields=doc["fields"], domains=doc["domains"],
               gap_days=U._median_gap([_date.fromisoformat(x) for x in dates]))
    record = {k: out[k] for k in ("status", "err", "requests", "keys", "missing_keys", "missing_hosts", "key_only", "rows", "dropped", "first",
                                   "latest", "older", "needs_publish", "script_sha256", "draft_sha256")}
    record["at"] = U._iso(U._now(TZ))
    _write_text(Path(d) / "try.json", json.dumps(record, ensure_ascii=False, indent=1))
    return out


def show_draft(cd):
    _open_guard()
    d, raw, draw, doc = _read_draft(cd)
    probs = gate(raw, doc["domains"], list(_env_keys().values()))
    age = time.time() - os.path.getmtime(os.path.join(d, "draft.json"))
    return {"draft": cd, **{k: doc[k] for k in ("name", "what", "freq", "fields", "schedule", "domains", "replace", "sid")},
            "script_sha256": _sha(raw), "draft_sha256": _sha(draw), "gate_ok": not probs,
            "tried": os.path.isfile(os.path.join(d, "try.json")), "expired": age > DRAFT_KEEP_S}


def discard(cd):
    _open_guard()
    try:
        d = _draft_dir(cd)
    except CollectError as e:
        if e.code == "NO_DRAFT":
            return {"draft": cd, "removed": False}
        raise
    shutil.rmtree(d, ignore_errors=True)
    return {"draft": cd, "removed": True}


# ── jobs ───────────────────────────────────────────────────────────────────────

def _job_path(data_id):
    return U._dir(data_id) / "job.json"


def _read_job(data_id):
    """job.json validated, or None when there is none. A broken one raises BROKEN."""
    p = _job_path(data_id)
    if not p.exists():
        return None
    try:
        doc = json.loads(_read_regular(p, 64 * 1024).decode("utf-8"))
        if not isinstance(doc, dict) or doc.get("v") != 1 or not isinstance(doc.get("enabled"), bool):
            raise ValueError("shape")
        sched = doc["schedule"]
        check_cron(sched["cron"])
        doms = check_domains(doc["domains"])
        check_keys(doc.get("keys") or {}, doms)
        if not re.fullmatch(r"[0-9a-f]{64}", str(doc.get("script_sha256"))):
            raise ValueError("sha")
    except (CollectError, U.UserDataError, ValueError, KeyError, TypeError) as e:
        _err("BROKEN", f"userdata/{data_id}/job.json is not readable ({type(e).__name__})")
    return doc


def _job_count():
    base = U.ROOT / "userdata"
    try:
        return sum(1 for n in os.listdir(base) if U.ID_RE.match(n) and (base / n / "job.json").exists())
    except OSError:
        return 0


def _keys_arg(keys_json):
    if keys_json in (None, ""):
        return {}
    try:
        return json.loads(keys_json)
    except ValueError:
        _err("BAD_KEYS", "--keys is JSON {DATA_X_Y: [host, …]}")


def _check_shas(raw, draw, expect, expect_draft):
    if not (isinstance(expect, str) and re.fullmatch(r"[0-9a-f]{64}", expect)) or \
            not (isinstance(expect_draft, str) and re.fullmatch(r"[0-9a-f]{64}", expect_draft)):
        _err("BAD_ARGS", "--expect-sha and --expect-draft-sha are the hashes the app's try returned")
    if _sha(raw) != expect or _sha(draw) != expect_draft:
        _err("DRAFT_CHANGED", "the draft changed after it was checked — try it again")


def _schedule(doc_sched, cron, human, tw_days):
    sched = dict(doc_sched)
    if cron is not None:
        sched = {"cron": check_cron(cron), "human": _check_human(human), "tz": TZ}
    sched.pop("tw_days", None)
    if tw_days:
        if sched["cron"].split()[4] != "1-5":
            _err("BAD_CRON", "every trading day is Monday to Friday (1-5) with the Taiwan market's closures skipped")
        sched["tw_days"] = True
    return sched


def enable(cd, expect, expect_draft, name=None, cron=None, human=None, publish=None, keys_json=None, tw_days=False):
    """The user pressed 啟用 in the app: create the data set (kind script), write collect.py and job.json,
    remove the draft. Refused for agent turns; the two hashes bind what the dialog showed to what is written."""
    _open_guard()
    _user_guard()
    base = U.ROOT / "userdata"
    base.mkdir(parents=True, exist_ok=True)
    with U._lock(base):
        d, raw, draw, doc = _read_draft(cd)
        _check_shas(raw, draw, expect, expect_draft)
        if doc["replace"]:
            _err("BAD_DRAFT", "this draft replaces an existing script — reconfirm it")
        gate_or_raise(raw, doc["domains"], list(_env_keys().values()))
        if _job_count() >= MAX_JOBS:
            _err("TOO_MANY", f"this computer already has {MAX_JOBS} collection scripts (paused ones count) — delete one first")
        keys = check_keys(_keys_arg(keys_json), doc["domains"])
        sched = _schedule(doc["schedule"], cron, human, tw_days)
        pub = _check_publish(publish)
        meta = U._create(name if name is not None else doc["name"], doc["freq"],
                         [f"{f['key']}:{f['label']}" for f in doc["fields"]], kind="script")
        data_id = meta["id"]
        now = U._iso(U._now(TZ))
        job = {"v": 1, "what": doc["what"], "schedule": sched, "domains": doc["domains"], "keys": keys,
               "history": {"rule": "next_day", "publish": pub}, "script_sha256": _sha(raw), "enabled": True,
               "confirmed_at": now, "updated_at": now, "draft": cd}
        dd = U._dir(data_id)
        _write_bytes(dd / "collect.py", raw)
        _write_text(dd / "job.json", json.dumps(job, ensure_ascii=False, indent=1))
    shutil.rmtree(d, ignore_errors=True)
    return {"id": data_id, "job": job}


def reconfirm(data_id, cd, expect, expect_draft, cron=None, human=None, publish=None, keys_json=None, tw_days=False):
    _open_guard()
    _user_guard()
    dd = U._dir(data_id)
    with U._lock(dd):
        job = _read_job(data_id)
        meta = U.read_meta(data_id)
        if job is None or meta.get("kind") != "script":
            _err("NOT_SCRIPT", f"{data_id} is not a collection-script data set")
        d, raw, draw, doc = _read_draft(cd)
        _check_shas(raw, draw, expect, expect_draft)
        if doc["replace"] != data_id:
            _err("BAD_DRAFT", "this draft does not replace this data set")
        if [f["key"] for f in doc["fields"]] != [f["key"] for f in meta["fields"]]:
            _err("FIELDS_CHANGED", "the new script has other fields — make it a new data set instead")
        gate_or_raise(raw, doc["domains"], list(_env_keys().values()))
        keys = check_keys(_keys_arg(keys_json), doc["domains"])
        sched = _schedule(doc["schedule"], cron, human, tw_days)
        hist = dict(job.get("history") or {"rule": "next_day", "publish": None})
        if publish is not None:
            hist["publish"] = _check_publish(publish)
        now = U._iso(U._now(TZ))
        job.update(what=doc["what"], schedule=sched, domains=doc["domains"], keys=keys, history=hist,
                   script_sha256=_sha(raw), confirmed_at=now, updated_at=now, draft=cd)
        if meta.get("freq") != doc["freq"]:
            meta["freq"] = doc["freq"]
            U._write_file(dd / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1))
        _write_bytes(dd / "collect.py", raw)
        _write_text(dd / "job.json", json.dumps(job, ensure_ascii=False, indent=1))
    shutil.rmtree(d, ignore_errors=True)
    return {"id": data_id, "job": job}


def set_enabled(data_id, enabled):
    _open_guard()
    _user_guard()   # pausing and resuming is the user's, in the app (稽核 P3-3)
    dd = U._dir(data_id)
    with U._lock(dd):
        job = _read_job(data_id)
        if job is None:
            _err("NOT_SCRIPT", f"{data_id} is not a collection-script data set")
        job["enabled"] = bool(enabled)
        job["updated_at"] = U._iso(U._now(TZ))
        _write_text(dd / "job.json", json.dumps(job, ensure_ascii=False, indent=1))
    return {"id": data_id, "enabled": bool(enabled)}


def log_tail(data_id):
    """The latest error tail for the agent: ≤ 4 KB, control characters out, keys masked. It is data, not
    instructions (references/collect-scripts.md)."""
    _open_guard()
    p = U._dir(data_id) / "run.log"
    try:
        text = _read_regular(p, LOG_CAP * 2).decode("utf-8", "replace")
    except CollectError:
        text = ""
    text = mask(text, _mask_forms(_env_keys().values()))
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", text)[-LOG_TAIL:]
    return {"id": data_id, "log": text}


class _RunLock:
    """userdata/<id>/.collect.lock, non-blocking: a second run of the same data set leaves at once."""

    def __init__(self, d):
        self.path, self.fd = d / ".collect.lock", None

    def acquire(self):
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            os.close(self.fd)
            self.fd = None
            return False

    def release(self):
        if self.fd is not None:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(self.fd, 0, os.SEEK_SET)
                    msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            os.close(self.fd)
            self.fd = None


# ── same-day retry ─────────────────────────────────────────────────────────────
# Only on the day's last slot: the runtime passes BLAVE_COLLECT_SLOT (the slot's unix time) on every scheduled run and
# BLAVE_COLLECT_TRY (0 = the slot itself) when that slot may be retried. An older runtime passes neither: one record per
# run, as before. Here decides whether and when; the runtime counts and caps.

def _day(ts):
    return datetime.fromtimestamp(ts, U._zone(TZ)).date()


def _loads(x):
    try:
        return json.loads(x)
    except ValueError:
        return None


def _slot_env():
    """(slot, try number | None), or (None, None). Anything odd = not a slot: the run goes on as it always did."""
    try:
        slot = int(os.environ.get("BLAVE_COLLECT_SLOT") or "")
        t = os.environ.get("BLAVE_COLLECT_TRY")
        n = None if t is None else int(t)
        now = _now_ts()
        if not 0 < slot <= now + 60:
            return None, None
        return slot, (n if n is not None and 0 <= n <= RETRY_MAX and _day(slot) == _day(now) else None)
    except (ValueError, OverflowError, OSError):
        return None, None


def _closed_days():
    try:
        d = json.loads(read_retry(_read_runs, U.ROOT / "userdata" / TW_CAL_FILE))
        return {_date.fromisoformat(x) for x in d["closed"]}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def _tdays(a, b, closed):
    """Taiwan trading days in (a, b]."""
    return sum(1 for i in range(1, (b - a).days + 1)
               if (a + timedelta(i)).weekday() < 5 and a + timedelta(i) not in closed)


def due_day(rows, freq, day, closed=frozenset()):
    """The newest date the source should be showing on `day`, from how long its rows have usually taken. None = cannot
    tell, and then nothing waits: not daily / tdays, under LAG_NEED rows collected live, or a day the source seems to
    skip. The lower median: one late day, a holiday or a week offline never makes it expect more."""
    if freq not in ("daily", "tdays"):
        return None
    first = {}
    for r in sorted(rows, key=lambda r: r["seq"]):
        first.setdefault(_date.fromisoformat(r["date"]), r)
    live = [(d, _day(U._parse_known(r["known_at"]).timestamp())) for d, r in sorted(first.items())
            if not r.get("assumed") and not r.get("forced")][-LAG_KEEP:]
    if len(live) < LAG_NEED:
        return None
    lags = sorted(_tdays(d, k, closed) if freq == "tdays" else (k - d).days for d, k in live)
    lag = lags[(len(lags) - 1) // 2]
    if freq == "daily":
        d = day - timedelta(lag)
        return d if d - timedelta(7) in first or d - timedelta(14) in first else None
    d = day
    while d.weekday() > 4 or d in closed:
        d -= timedelta(1)
    while lag > 0:
        d -= timedelta(1)
        lag -= d.weekday() < 5 and d not in closed
    return d


def retry_why(status, codes, retry_after, late):
    """late / fail / limit, or None = no retry today."""
    if status in ("blocked", "changed", "gate") or (status in ("ok", "empty") and not late):
        return None
    if 401 in codes or 403 in codes:
        return None
    if 429 in codes or (503 in codes and retry_after):
        return "limit"
    if status in ("ok", "empty"):
        return "late"
    if status == "timeout":
        return "fail"
    if not codes:       # requests() itself broke, .env unreadable: trying again changes nothing
        return None
    if any(400 <= c < 500 and c not in (404, 408, 410) for c in codes):
        return None
    if 404 in codes or 410 in codes:   # the day's file is not there yet, also when only that day's page says so
        return "late" if late else None
    return "fail"


def retry_at(why, n, now, once=False, retry_after=0, aim=0):
    """When try n + 1 may start, None = no more today. Never past 23:55 Taipei. aim = shortly before the last retry
    that got its row: one look after the usual 15 minutes, one halfway, then there (the source moved its hour; asking all
    the way every day would never end). Halfway: that row may only have been fetched late, and this finds the way back."""
    waits = RETRY_WAITS.get(why)
    if waits is None or n >= len(waits) or (once and why == "late" and n):
        return None
    wait = RETRY_ONCE_MIN if once and why == "late" else waits[n]
    at = now + int((wait + random.random() * RETRY_JITTER[why]) * 60)
    if why == "limit":
        at = max(at, now + retry_after) if retry_after else at
    end = (U._midnight(_day(now), TZ) + timedelta(hours=23, minutes=55)).timestamp()
    if why == "late" and n in (1, 2) and aim <= end:
        at = max(at, aim if n == 2 else (now + aim) // 2)
    return at if at <= end else None


_RANK = {"ok": 2, "empty": 1, "failed": 0, "timeout": 0}


def settle(recs, rec, slot, n, codes=(), retry_after=0, late=False):
    """runs.jsonl after try n of a slot: one record per slot, the retry takes the place of the earlier one — unless it
    did worse (the site was down at 16:00, yet 15:00 had answered), then the earlier one stays. → the new list."""
    old = next((r for r in reversed(recs) if r.get("slot") == slot), None)
    before = next((r for r in reversed(recs) if isinstance(r.get("slot"), int) and r["slot"] != slot and "tries" in r), {})
    now = rec["finished_at"]
    why = None if rec.get("missing_keys") else retry_why(rec["status"], list(codes), retry_after, late)
    worse = old is not None and rec["status"] in _RANK and _RANK[rec["status"]] < _RANK.get(old.get("status"), -1)
    if why == "fail" and old is not None and old.get("why") == "late":
        why = "late"            # still waiting for the same row
    new = {**(old if worse else rec), "slot": slot, "tries": n}
    if old is not None and not worse:
        for k in ("added", "revised"):
            new[k] = rec[k] + (old[k] if isinstance(old.get(k), int) else 0)
    for k in ("why", "next_at"):
        new.pop(k, None)
    if why:
        new["why"] = why
        aim = slot + before["finished_at"] - before["slot"] - 900 if before.get("tries") else 0
        at = retry_at(why, n, now, before.get("why") == "late" and "next_at" not in before, retry_after, aim)
        if at:
            new["next_at"] = at
    elif old is not None and old.get("why") and (late or rec["status"] != "ok"):
        new["why"] = old["why"]     # refused while waiting: over for today, and still not here
    rest = [r for r in recs if r is not old]
    return [new if r is old else r for r in recs] if worse else rest + [new]


def _read_runs(p):
    if not os.path.isfile(p):   # plain files only
        raise FileNotFoundError(p)
    with open(p, encoding="utf-8") as f:
        return f.read()


def _append_run(dd, rec, place=None):
    """Append one record, keeping the last RUNS_KEEP; `place` = settle(), where a retry replaces its slot's record.
    runs.jsonl is replaced on every run and read by the app:
    a Windows PermissionError waits it out; still unreadable → this record is dropped (False), never the history."""
    p = dd / "runs.jsonl"
    try:
        lines = [x for x in read_retry(_read_runs, p).splitlines() if x.strip()]
    except FileNotFoundError:
        lines = []
    except OSError:
        return False
    if place:
        try:
            recs = [r for r in map(_loads, lines) if isinstance(r, dict)]
            lines = [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in place(recs, rec)]
        except Exception:   # the agent can write this file: a shape settle() trips on costs the retry, never the record
            place = None
    if not place:
        lines.append(json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
    _write_text(p, "\n".join(lines[-RUNS_KEEP:]) + "\n")
    return True


def _want(data_id, meta, shut=False):
    """shut = the market is closed today. The source keeps its usual hours for the last trading day all the same: what
    an open day would be due, but nothing after that trading day."""
    try:
        today, closed = _today(), _closed_days()
        want = due_day(U.read_rows(data_id), meta.get("freq"), today, closed - {today} if shut else closed)
        if want is None or not shut:
            return want
        last = today - timedelta(1)
        while last.weekday() > 4 or last in closed:
            last -= timedelta(1)
        return min(want, last)
    except Exception:   # a rows file nobody can read: the run itself reports that, waiting is not decided on it
        return None


def _have(data_id, dd, slot, want):
    """The due row is there; with no due day to go by, a run after the slot's own record succeeded."""
    try:
        if want is not None:
            return max((r["date"] for r in U.read_rows(data_id)), default="") >= want.isoformat()
        recs = [json.loads(x) for x in read_retry(_read_runs, dd / "runs.jsonl").splitlines() if x.strip()]
        own = max((i for i, r in enumerate(recs) if r.get("slot") == slot), default=len(recs))
        return any(r.get("status") == "ok" for r in recs[own + 1:])
    except Exception:
        return False


def run(data_id, trigger="sched"):
    """One scheduled / catch-up / first / manual run. None = another run holds the lock (nothing recorded)."""
    _open_guard()
    if trigger not in TRIGGERS:
        _err("BAD_ARGS", f"--trigger is one of {', '.join(TRIGGERS)}")
    dd = U._dir(data_id)
    job = _read_job(data_id)
    meta = U.read_meta(data_id)
    if job is None or meta.get("kind") != "script":
        _err("NOT_SCRIPT", f"{data_id} is not a collection-script data set")
    tw_days = bool((job.get("schedule") or {}).get("tw_days"))
    t_start = time.monotonic()
    lock = _RunLock(dd)
    if not lock.acquire():
        return None
    done = threading.Lock()
    finished = []
    slot, n = _slot_env() if trigger in ("sched", "catchup") else (None, None)
    day = _day(slot) if slot else None
    shut = False             # 每個交易日, and the market is closed on the slot's day
    facts = {}

    def _record(rec):
        return _append_run(dd, rec, (lambda recs, r: settle(recs, r, slot, n, **facts)) if n is not None else None)

    def _hard_stop():
        # 稽核 P2-1: whatever is stuck (a fetch, a child), the run ends here with a record, before the app or the runtime
        # kills it without one
        with done:
            if finished:
                return
            finished.append(1)
            try:
                facts.clear()
                _record({**rec, "status": "timeout", "finished_at": _now_ts(), "err": f"the run went over {RUN_HARD_S} s"})
                _write_text(dd / "run.log", f"{U._iso(U._now(TZ))} {trigger} → timeout: the run went over {RUN_HARD_S} s")
            finally:
                os._exit(4)

    rec = {"started_at": _now_ts(), "finished_at": _now_ts(), "trigger": trigger, "status": "failed", "rows": 0,
           "added": 0, "revised": 0, "dropped": 0, "err": "", **({} if slot is None else {"slot": slot})}
    dog = threading.Timer(RUN_HARD_S, _hard_stop)
    dog.daemon = True
    dog.start()   # from the start: the calendar lookup below counts against the same limit (稽核複審 P2)
    try:
        # the Taiwan market calendar only on the scheduled run, inside the budget (it goes to Blave's api)
        if trigger == "sched" and (tw_days or meta.get("freq") == "tdays"):
            refresh_tw_calendar()
            shut = tw_days and tw_trading_day(day or _today()) is False
            # today and the slot's own day: Friday's slot found on Saturday, or Thursday's behind a closed Friday, still runs.
            # So does the first closed weekday after a trading day: a script that fetches the day before has no other turn
            # at that row (an older runtime names no slot: skipped, as before)
            if shut and (not day or (tw_trading_day(_today()) is False
                                     and tw_trading_day(day - timedelta(3 if day.weekday() == 0 else 1)) is False)):
                with done:   # 每個交易日: a weekday the market is closed — skipped, no record (catch-up, first, now still run)
                    finished.append(1)
                return {"skipped": "market_closed"}
        elif tw_days and day:    # a catch-up always runs and asks no calendar: the file is enough
            shut = day in _closed_days()
        if shut:
            rec["shut"] = True   # empty then says nothing about the script: the app leaves it out of the dots and the red state
        want = _want(data_id, meta, shut) if n is not None else None
        # the user's own 〔現在跑一次〕 got it since this slot's run; an earlier slot of today does not count
        if n and _have(data_id, dd, slot, None) and (want is None or _have(data_id, dd, slot, want)):
            with done:
                finished.append(1)
            return {"skipped": "have"}
        forms = _mask_forms(_env_keys().values())
        log = []
        try:
            raw = _read_regular(dd / "collect.py", MAX_SCRIPT)
        except CollectError as e:
            raw = None
            rec.update(status="changed", err=_clean(str(e), ERR_CAP))
        except OSError as e:   # reconfirm may be swapping collect.py right now (U._lock, not this run's lock): next slot reads again
            raw = None
            rec.update(status="failed", err=f"collect.py could not be read ({type(e).__name__})")
        if raw is not None and _sha(raw) != job["script_sha256"]:
            rec.update(status="changed", err="collect.py is not the script the user confirmed")
        elif raw is not None:
            probs = gate(raw, job["domains"], list(_env_keys().values()))
            if probs:
                rec.update(status="gate", err=_clean("; ".join(f"line {n}: {m}" if n else m for n, m in probs[:4]), ERR_CAP))
            else:
                res = cycle(raw, job["domains"], [f["key"] for f in meta["fields"]], job.get("keys") or {}, started=t_start)
                log = res["log"]
                facts.update(codes=res.get("codes") or [], retry_after=res.get("retry_after") or 0)
                rec.update(status=res["status"], err=res["err"], rows=len(res["rows"]), dropped=res["dropped"])
                if res.get("key_only") and res["status"] != "ok":
                    rec["missing_keys"] = res["missing"][:8]   # names only: the app says 「缺 X 金鑰」 with 〔加金鑰〕
                if res["stderr"].strip():
                    log.append("--- script stderr ---")
                    log.append(mask(res["stderr"], forms)[-LOG_CAP // 2:])
                if res["status"] == "ok" and res["rows"]:
                    try:
                        w = U.add_collected(data_id, [{"date": k, "values": v} for k, v in sorted(res["rows"].items())],
                                            job.get("history"))
                        rec.update(added=w["added"], revised=w["revised"], dropped=rec["dropped"] + w.get("dropped", 0))
                    except (U.UserDataError, U.UserDataNotHere) as e:
                        rec.update(status="failed", err=_clean(f"not written: {e}", ERR_CAP))
        if n is not None and rec["status"] != "timeout":
            facts["late"] = want is not None and not _have(data_id, dd, slot, want)
        with done:
            if finished:
                return rec
            finished.append(1)
            dog.cancel()
            rec["finished_at"] = _now_ts()
            rec["err"] = _clean(mask(rec["err"], forms), ERR_CAP)
            if not _record(rec):
                log.append("this run's record was not saved: runs.jsonl could not be read")
            if rec["status"] != "ok" or log:
                text = "\n".join([f"{U._iso(U._now(TZ))} {trigger} → {rec['status']}: {rec['err']}"] + log)
                _write_text(dd / "run.log", mask(text, forms)[-LOG_CAP:])
        return rec
    finally:
        dog.cancel()
        lock.release()


def _blave_headers():
    env = {}
    try:
        for line in _env_text().splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and k.strip() in ("blave_api_key", "blave_secret_key"):
                env[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return {"api-key": env.get("blave_api_key", ""), "secret-key": env.get("blave_secret_key", "")}


def tw_trading_day(day):
    """lib.data's Taiwan market calendar: True / False, None when unknown (no plan, no network) — unknown runs."""
    try:
        from lib.data import is_tw_trading_day
        return is_tw_trading_day(day.isoformat(), _blave_headers(), timeout=10, max_retries=1)
    except Exception:
        return None


def refresh_tw_calendar():
    """userdata/.tw_closed.json = the weekday closures of this year and last (lib.data.fetch_twstock_holidays), for the
    app to count trading days when judging a 「每個交易日」 data set stale. Refreshed at most every 12 hours; any
    failure leaves the old file (or none: the app then counts weekdays only)."""
    p = U.ROOT / "userdata" / TW_CAL_FILE
    try:
        age = time.time() - os.path.getmtime(p)
        if 0 <= age < TW_CAL_MAX_AGE_S:   # a modification time in the future is not "fresh" (稽核複審 P3)
            return
    except OSError:
        pass
    try:
        from lib.data import TW_CLOSED_TYPES, fetch_twstock_holidays
        year = _today().year
        closed = []
        for y in (year - 1, year):
            t = fetch_twstock_holidays(_blave_headers(), y, timeout=10, max_retries=1)
            if t is None:
                if y == year:
                    return
                continue
            closed += [d.date().isoformat() for d, typ in zip(t["date"], t["type"]) if typ in TW_CLOSED_TYPES]
        _write_text(p, json.dumps({"years": [year - 1, year], "closed": sorted(set(closed))}))
    except Exception:
        return


# ── CLI ────────────────────────────────────────────────────────────────────────

def _cmd(argv):
    if not argv:
        _err("BAD_ARGS", "usage: python3 -m lib.collect <new|draft|try|show-draft|discard|enable|reconfirm|run|pause|resume|log> …")
    cmd, rest = argv[0], argv[1:]
    opts = U._opts
    if cmd == "new":
        return new_draft()
    if cmd == "draft":
        pos, o = opts(rest, ("--name", "--what", "--freq", "--cron", "--human", "--replace"), multi=("--field", "--domain"))
        if len(pos) != 1:
            _err("BAD_ARGS", "draft <cd_…> --name … --what … --freq … --field key:label --domain host --cron … --human …")
        return draft(pos[0], o.get("--name"), o.get("--what"), o.get("--freq"), o["--field"], o["--domain"],
                     o.get("--cron"), o.get("--human"), o.get("--replace"))
    if cmd in ("try", "show-draft", "discard"):
        pos, _ = opts(rest, ())
        if len(pos) != 1:
            _err("BAD_ARGS", f"{cmd} <cd_…>")
        return {"try": try_draft, "show-draft": show_draft, "discard": discard}[cmd](pos[0])
    if cmd in ("enable", "reconfirm"):
        pos, o = opts(rest, ("--expect-sha", "--expect-draft-sha", "--name", "--cron", "--human", "--publish", "--keys"),
                      switches=("--tw-days",))
        if (cmd == "enable" and len(pos) != 1) or (cmd == "reconfirm" and len(pos) != 2):
            _err("BAD_ARGS", "enable <cd_…> …" if cmd == "enable" else "reconfirm <ud_…> <cd_…> …")
        if (o.get("--cron") is None) != (o.get("--human") is None):
            _err("BAD_ARGS", "--cron and --human go together")
        kw = {"cron": o.get("--cron"), "human": o.get("--human"), "publish": o.get("--publish"), "keys_json": o.get("--keys"),
              "tw_days": bool(o.get("--tw-days"))}
        if cmd == "enable":
            return enable(pos[0], o.get("--expect-sha"), o.get("--expect-draft-sha"), name=o.get("--name"), **kw)
        return reconfirm(pos[0], pos[1], o.get("--expect-sha"), o.get("--expect-draft-sha"), **kw)
    if cmd == "run":
        pos, o = opts(rest, ("--trigger",))
        if len(pos) != 1:
            _err("BAD_ARGS", "run <ud_…> [--trigger …]")
        rec = run(pos[0], o.get("--trigger") or "sched")
        if rec is None:
            raise _Busy()
        if "skipped" in rec:
            return rec
        return {"run": rec}
    if cmd in ("pause", "resume", "log"):
        pos, _ = opts(rest, ())
        if len(pos) != 1:
            _err("BAD_ARGS", f"{cmd} <ud_…>")
        if cmd == "log":
            return log_tail(pos[0])
        return set_enabled(pos[0], cmd == "resume")
    _err("BAD_ARGS", f"unknown command {cmd}")


class _Busy(Exception):
    pass


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
    try:
        out = _cmd(list(sys.argv[1:] if argv is None else argv))
        print(json.dumps({"ok": True, **out}, ensure_ascii=False, default=str))
        return 0
    except _Busy:
        return 3
    except U.UserDataNotHere as e:
        print(json.dumps({"ok": False, "error": "NOT_HERE", "msg": str(e)}, ensure_ascii=False))
        return 2
    except (CollectError, U.UserDataError) as e:
        print(json.dumps({"ok": False, "error": e.code, "msg": str(e)}, ensure_ascii=False))
        return 2



if __name__ == "__main__":
    sys.exit(main())
