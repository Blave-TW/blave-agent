"""Strategy transfer (the desktop app's 送上雲端 / 拉回這台電腦) without an agent turn.

Pure file logic, no processes and no network: command_listener's strategy_import / strategy_export
handlers call into this and own the locks, the background run and the hand-over. Every rule here is
the program form of a step of references/cloud-handoff.md (§1 portability, §4a never overwrite,
§4b allow-list, §4c rename, §5 the managed data-source block, §6B the order scan), so a transfer
does the same thing whichever way it was started.

The api checks the same shapes first (api openclaw/agent_command.py TRANSFER_* / data_env_*);
this side checks them again — the trust boundary is the machine.
"""

import ast
import base64
import functools
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
import tokenize

# Windows reserved names (con, nul, com1.py…): neither a Windows cloud machine nor the desktop can create them
WIN_RESERVED = r"(?!(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$))"            # = api _WIN_RESERVED
NAME_RE = re.compile(WIN_RESERVED + r"[A-Za-z0-9_-]{1,64}")                    # = api TRANSFER_NAME_RE
FILE_RE = re.compile(WIN_RESERVED + r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}\.py")  # = api TRANSFER_FILE_RE
MAX_FILES = 20                                                   # = api TRANSFER_MAX_FILES
FILE_MAX = 128 * 1024                                            # = api TRANSFER_FILE_MAX (decoded)
TOTAL_MAX = 160 * 1024                                           # = api TRANSFER_TOTAL_MAX (decoded)
ENV_MAX = 16                                                     # = api TRANSFER_ENV_MAX
SOURCE_FIELDS_MAX = 8
SOURCES_MAX = 32
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
STAGE_DIR = os.path.join("state", "transfer_in")   # = shell/transfer.js STAGE_DIR
_STAGE_RE = re.compile(r"[0-9a-f]{32}")

# What the strategy's own runs leave in its folder: regenerated on the destination, never carried
OUTPUT_FILES = frozenset(("state.json", "stats.json", "backtest_state.json", "strategy.log", "scan.json", "wf.json",
                          "drift.json", "perf_refresh.json", "auto_bt.json", "source.json", "transfer.json", "transfer.log"))
OUTPUT_DIRS = frozenset(("chart", "versions", "exports", "__pycache__"))


def is_output(entry):
    """A file name in strategies/<name>/ that a run or the runtime writes, or a dotfile."""
    return entry in OUTPUT_FILES or entry.startswith(".") or entry.endswith((".png", ".handoff", ".rename", ".tmp"))


# references/cloud-handoff.md §5 (handoff_env_merge): the app rewrites this block, so the format is exact
ENV_BEGIN = "# >>> blave desktop data sources (managed, do not edit) >>>"
ENV_END = "# <<< blave desktop data sources <<<"
_KV_RE = re.compile(r"^DATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})=(.*)$")
_META_RE = re.compile(r"^# source ([A-Z0-9]{1,24}) added=(\d{1,12})$")
_VENUE_SUFFIXES = ("_API_KEY", "_SECRET_KEY", "_PASSWORD", "_PASSPHRASE")
_DATA_VALUE_RE = re.compile(r"[\x21-\x7e]{1,512}")

# references/cloud-handoff.md §6B, verbatim: a Type B file that matches is never run
ORDERS_RE = re.compile(
    r"lib\.(order_|execute)|from\s+lib\s+import\s+[^\n]*\b(order_|execute)|(place|create|submit|send|new|cancel|amend)_?order"
    r"|ccxt|shioaji|requests\.(post|put|delete|request)|\.(post|put|delete)\(|method\s*=\s*[\"'](POST|PUT|DELETE)"
    r"|subprocess|os\.system|importlib|__import__|\b(exec|eval)\(|sys\.modules|from\s+sys\s+import\s+[^\n]*\bmodules\b", re.I)
# What a strategy file may import and still be run before any amount is saved (`preview_refusal`): the lib
# modules a strategy computes with (= lib/venue_wiring._LIB_OK) and packages that place no order. An exchange
# SDK, an HTTP client or a module of the machine's own is none of these.
_PREVIEW_LIB = frozenset({"data", "runner", "strategy", "exits", "costs", "param_scan", "validation",
                          "notify", "walk_forward", "analysis", "drawings"})
_PREVIEW_PKGS = frozenset({"__future__", "sys", "pathlib", "math", "statistics", "datetime", "time", "zoneinfo",
                           "calendar", "json", "re", "typing", "collections", "itertools", "functools",
                           "dataclasses", "warnings", "numpy", "pandas", "scipy", "sklearn", "statsmodels"})
_CJK_RE = re.compile("[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uac00-\ud7af]")
_TYPE_RE = re.compile(r"^#\s*Type:\s*([ABC])\b", re.M | re.ASCII)   # = strategy_reporter._TYPE_RE


class Refused(ValueError):
    """`CODE: detail` — the ack's error. The detail names files or modules, never a value.
    NO_STRATEGY_NAME's detail is `<why>: <files>` (helpers / wildcard / literal), so the desktop can
    say which file to change and how (shell/renderer/handoff.js HO_NAME_WHY) under the one code
    0.1.48 and older already map."""

    def __init__(self, code, detail):
        super().__init__(f"{code}: {detail}")
        self.code = code


# ── shapes ──────────────────────────────────────────────────────────────────

def data_env_name_ok(name):
    m = re.fullmatch(r"DATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})", name) if isinstance(name, str) else None
    if not m or m.group(1).startswith("DATA"):
        return False
    suf = next((s for s in _VENUE_SUFFIXES if name.endswith(s)), None)
    return suf is None or name[:-len(suf)].startswith("DATA_")


def data_env_value_ok(value):
    return (isinstance(value, str) and bool(_DATA_VALUE_RE.fullmatch(value))
            and "'" not in value and "\\" not in value and "${" not in value)


def decode_files(files):
    """[{f, sha256, b64}] → [(f, bytes, text)], strategy.py included; Refused BAD_FILES otherwise."""
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise Refused("BAD_FILES", f"1-{MAX_FILES} files")
    out, seen, total = [], set(), 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {"f", "sha256", "b64"}:
            raise Refused("BAD_FILES", "each file is {f, sha256, b64}")
        f, digest, b64 = item["f"], item["sha256"], item["b64"]
        if not isinstance(f, str) or not FILE_RE.fullmatch(f):
            raise Refused("BAD_FILES", "bad file name")
        if f.casefold() in seen:
            raise Refused("BAD_FILES", f"duplicate file {f}")
        seen.add(f.casefold())
        if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest) or not isinstance(b64, str) \
                or len(b64) > (FILE_MAX + 2) // 3 * 4:
            raise Refused("BAD_FILES", f"bad {f}")
        try:
            raw = base64.b64decode(b64, validate=True)
        except (ValueError, TypeError):
            raise Refused("BAD_FILES", f"bad {f}")
        total += len(raw)
        if len(raw) > FILE_MAX or total > TOTAL_MAX:
            raise Refused("TOO_LARGE", f"{f}")
        if hashlib.sha256(raw).hexdigest() != digest:
            raise Refused("BAD_FILES", f"sha256 mismatch on {f}")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused("NOT_UTF8", f)
        out.append((f, raw, text))
    if "strategy.py" not in seen:
        raise Refused("BAD_FILES", "strategy.py missing")
    return out


def staged_files(workspace, stage, files):
    """拉回 on the desktop: the app's main process fetched the files, checked both hash sets and wrote
    them to state/transfer_in/<stage>/ (a 16 KB daemon command cannot carry them). → the
    [{f, sha256, b64}] form decode_files checks like any other import. The stage folder is the app's
    one-shot hand-over: it is removed here whatever the outcome."""
    root = os.path.join(workspace, STAGE_DIR)
    path = os.path.join(root, stage) if isinstance(stage, str) and _STAGE_RE.fullmatch(stage) else None
    try:
        if path is None or os.path.islink(root) or os.path.islink(path) or not os.path.isdir(path):
            raise Refused("BAD_ARGS", "no staged files")
        if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
            raise Refused("BAD_FILES", f"1-{MAX_FILES} files")
        out = []
        for item in files:
            if not isinstance(item, dict) or set(item) != {"f", "sha256"} or not isinstance(item["f"], str) \
                    or not FILE_RE.fullmatch(item["f"]):
                raise Refused("BAD_FILES", "each staged file is {f, sha256}")
            try:
                fd = os.open(os.path.join(path, item["f"]), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                             | getattr(os, "O_BINARY", 0))
            except OSError:
                raise Refused("BAD_FILES", f"{item['f']} not staged")
            with os.fdopen(fd, "rb") as fh:
                raw = fh.read(FILE_MAX + 1)
            if len(raw) > FILE_MAX:
                raise Refused("TOO_LARGE", item["f"])
            out.append({"f": item["f"], "sha256": item["sha256"], "b64": base64.b64encode(raw).decode()})
        return out
    finally:
        if path is not None and not os.path.islink(path) and os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)


def import_args(args, local, workspace=None):
    """strategy_import's args → (name, start, files, env). `start` = the N of `to` (`<name>_N`, N ≥ 2)
    the confirm dialog proposed, else 2. A local import never takes keys: the first version of
    拉回 moves no secret off the cloud machine. `stage` (local only) = the files wait in
    state/transfer_in/<stage>/ instead of riding in the command (staged_files)."""
    if isinstance(args, dict) and "stage" in args:
        if not local or workspace is None:
            raise Refused("BAD_ARGS", "staged files are only for this computer")
        args = dict(args)
        args["files"] = staged_files(workspace, args.pop("stage"), args.get("files"))
    if not isinstance(args, dict) or "name" not in args or "files" not in args \
            or not set(args) <= {"name", "to", "files", "env"}:
        raise Refused("BAD_ARGS", "strategy_import takes name, files and optionally to, env")
    name, to = args["name"], args.get("to")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise Refused("BAD_ARGS", "bad strategy name")
    if to is not None and (not isinstance(to, str) or not NAME_RE.fullmatch(to)):
        raise Refused("BAD_ARGS", "bad destination name")
    start = 2
    m = re.fullmatch(r".*_(\d{1,6})", to or "")
    if m and int(m.group(1)) >= 2:
        start = int(m.group(1))
    env = args.get("env", {})
    if "env" in args and local:
        raise Refused("BAD_ARGS", "data-source keys are not moved onto this computer")
    if not isinstance(env, dict) or len(env) > ENV_MAX or ("env" in args and not env):
        raise Refused("BAD_ARGS", "bad env")
    for k, v in env.items():
        if not data_env_name_ok(k) or not data_env_value_ok(v):
            raise Refused("BAD_ARGS", "bad env")
    return name, start, decode_files(args["files"]), dict(env)


# ── portability (§1.4) ──────────────────────────────────────────────────────

_LOCAL_DATA_MODS = ("userdata", "collect")
_LOCAL_DATA_FUNCS = ("fetch_userdata", "align_userdata")
_MC_TEXT_RE = re.compile(r"(^|[/\\])mcdata([/\\]|$)|^lib\.mc_data(\.|$)|^fetch_mc_bars$")   # a path into it, or the names given as text


def uses_mc_data(texts):
    """True when one of these strategy files reads the user's MultiCharts history (lib.data.fetch_mc_bars, lib.mc_data,
    a path into mcdata/). Anything else called mc_data (a column, a Monte Carlo frame, another module) is not it. Comments
    and docstrings do not count; an unparseable file is left to the run."""
    for text in texts:
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            continue
        skip = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}           # docstrings
        skip |= {id(n.slice) for n in ast.walk(tree) if isinstance(n, ast.Subscript)}      # df["mcdata"]
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and not n.level:
                if n.module == "lib.mc_data" or any(a.name == "fetch_mc_bars" or (n.module == "lib" and a.name == "mc_data") for a in n.names):
                    return True
            elif isinstance(n, ast.Import) and any(a.name == "lib.mc_data" for a in n.names):
                return True
            elif isinstance(n, ast.Name) and n.id == "fetch_mc_bars":
                return True
            elif isinstance(n, ast.Attribute) and (n.attr == "fetch_mc_bars" or (n.attr == "mc_data" and isinstance(n.value, ast.Name) and n.value.id == "lib")):
                return True
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip and _MC_TEXT_RE.search(n.value):
                return True
    return False


def missing_modules(texts, workspace, local=True):
    """The workspace modules the copied files import that the destination does not have: `lib.<x>`
    with no lib/<x>.py or lib/<x>/, any `allocators` / `strategies` import (those never travel).
    Sibling helpers that travel with the strategy are not workspace modules. Unparseable files are
    left to the run that follows — it reports the SyntaxError itself.

    local=False (a cloud host receiving): the user's own data lives only on their computer, so
    lib.userdata / lib.collect imports and lib.data's fetch_userdata / align_userdata count as missing
    too — the guarantee behind the desktop app's own check, for old apps and ids it cannot see
    (spec data-sources-scripts §12-3)."""
    lib_dir = os.path.join(workspace, "lib")
    try:
        with open(os.path.join(lib_dir, "__init__.py"), encoding="utf-8", errors="replace") as fh:
            lib_init = fh.read()
    except OSError:
        lib_init = ""

    def has_lib(mod):
        return os.path.isfile(os.path.join(lib_dir, mod + ".py")) or os.path.isdir(os.path.join(lib_dir, mod))

    missing = set()
    if not local and uses_mc_data(texts):   # the same: read from the MultiCharts on their computer
        missing.add("lib.mc_data")
    for text in texts:
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            mods = []
            if not local:
                if isinstance(node, ast.ImportFrom) and node.module == "lib" and not node.level:
                    missing.update("lib." + a.name for a in node.names if a.name in _LOCAL_DATA_MODS)
                elif isinstance(node, ast.ImportFrom) and node.module == "lib.data" and not node.level and \
                        any(a.name in _LOCAL_DATA_FUNCS for a in node.names):
                    missing.add("lib.userdata")
                elif (isinstance(node, ast.Attribute) and node.attr in _LOCAL_DATA_FUNCS) or \
                        (isinstance(node, ast.Name) and node.id in _LOCAL_DATA_FUNCS):
                    missing.add("lib.userdata")
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                if node.module == "lib":
                    for a in node.names:
                        if a.name != "*" and not has_lib(a.name) and \
                                not re.search(r"\b" + re.escape(a.name) + r"\b", lib_init):
                            missing.add("lib." + a.name)
                    continue
                mods = [node.module]
            for mod in mods:
                head, _, rest = mod.partition(".")
                if head in ("allocators", "strategies"):
                    missing.add(mod)
                elif head == "lib" and rest and not has_lib(rest.split(".")[0]):
                    missing.add("lib." + rest.split(".")[0])
                elif not local and head == "lib" and rest.split(".")[0] in _LOCAL_DATA_MODS:
                    missing.add("lib." + rest.split(".")[0])
    return sorted(missing)


def strategy_type(text):
    """'A' / 'B' / 'C': the `# Type:` header when there is one, else B unless it defines
    compute_signals (references/cloud-handoff.md §1.3)."""
    m = _TYPE_RE.search(text[:2000])
    if m:
        return m.group(1)
    return "A" if re.search(r"^def\s+compute_signals\s*\(", text, re.M) else "B"


def _lib_packages(workspace, mod):
    """The names in lib/<mod>.py that are modules: the packages and lib modules it imports for itself."""
    path = os.path.join(workspace, "lib", mod + ".py")
    st = os.stat(path)
    return _modules_in(path, st.st_mtime_ns, st.st_size)


@functools.lru_cache(maxsize=32)   # one command checks many strategies, and lib/data.py is slow to parse
def _modules_in(path, _mtime_ns, _size):
    with open(path, encoding="utf-8", errors="replace") as fh:
        todo, out = list(ast.parse(fh.read()).body), set()
    while todo:
        n = todo.pop()
        if isinstance(n, ast.Import):
            out.update(a.asname or a.name.partition(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module == "lib":
            out.update(a.asname or a.name for a in n.names)
        elif not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            todo += [c for c in ast.iter_child_nodes(n) if isinstance(c, (ast.stmt, ast.ExceptHandler))]
    return frozenset(out)


def _past_the_list(tree, bound, workspace):
    """Which module `tree` takes out of a _PREVIEW_LIB module (a strategy imports a package directly, where
    _PREVIEW_PKGS judges it), or that it uses a lib module as a plain value; "" = neither. A function or a class
    passes wherever lib got it from."""
    cache, bases = {}, set()

    def own(mod, name):
        if mod not in cache:
            try:
                cache[mod] = _lib_packages(workspace, mod)
            except FileNotFoundError:   # an older workspace: the import fails by itself
                cache[mod] = set()
        return name not in cache[mod] and not name.startswith("__")

    def module(n):
        """The lib module `n` stands for ("" = lib itself), or None."""
        if isinstance(n, ast.Name):
            names = bound.get(n.id, ())
            return next((v[4:] for v in names if v.startswith("lib.") and v[4:] in _PREVIEW_LIB),
                        "" if n.id == "lib" and any(k.startswith("lib.") for k in bound) else None)
        if isinstance(n, ast.Attribute) and module(n.value) == "" and n.attr in _PREVIEW_LIB:
            return n.attr
        return None
    nodes = list(ast.walk(tree))
    for n in nodes:
        if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("lib."):
            for a in n.names:
                if not own(n.module[4:], a.name):
                    return f"imports {a.name} by way of {n.module}"
        elif isinstance(n, ast.Attribute):
            mod = module(n.value)
            bases.add(id(n.value))
            if mod and not own(mod, n.attr) or mod == "" and n.attr not in _PREVIEW_LIB:
                return f"uses {n.attr} by way of lib{'.' if mod else ''}{mod}"
    if any(module(n) is not None and id(n) not in bases for n in nodes):
        return "uses a lib module as a value"
    return ""


def preview_refusal(src, folders=()):
    """Why `src` (a strategy.py, bytes or str) is not run before the user saves an amount; "" = it may be.
    Its top level may only import (_PREVIEW_LIB, _PREVIEW_PKGS; anywhere in the file), set plain names to
    values that call nothing, define functions, and end in lib.runner's run(...), under `if __name__ ==
    "__main__":` or not. Two calls pass in one fixed shape each: the templates' own sys.path line, and a
    constant made by a _PREVIEW_CALLS builtin from literals and constants set above it the same way. Anything
    else — a class, a loop, another call — is refused rather than judged: the scheduler computes it later.
    `folders` = (the strategy's folder, the workspace): where a file could stand in for an imported package,
    and whose lib/ says which names in a lib module are modules (_past_the_list)."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "unreadable"
    run_from_lib, roots, bound = False, set(), {}   # bound: {name: {what gives it a value anywhere in the file}}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            bound.setdefault(n.id, set()).add("")
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)):
            bound.setdefault(n.name, set()).add("def")
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name == "*":
                    return "a star import"
                bound.setdefault(a.asname or a.name, set()).add(
                    f"{n.module}.{a.name}" if isinstance(n, ast.ImportFrom) else a.name)
        if isinstance(n, ast.Import):
            for a in n.names:
                root, _, rest = a.name.partition(".")
                if root not in _PREVIEW_PKGS and not (root == "lib" and rest in _PREVIEW_LIB):
                    return f"imports {a.name}"
                roots.add(root)
            if any((a.asname or a.name) == "run" for a in n.names):
                return "another run"
        elif isinstance(n, ast.ImportFrom):
            root, _, rest = (n.module or "").partition(".")
            if n.level or not (root in _PREVIEW_PKGS or root == "lib" and (
                    rest in _PREVIEW_LIB if rest else all(a.name in _PREVIEW_LIB for a in n.names))):
                return f"imports {'.' * n.level}{n.module or ''}"
            roots.add(root)
            for a in n.names:
                if (a.asname or a.name) == "run":
                    if (n.module, a.name) != ("lib.runner", "run"):
                        return "another run"
                    run_from_lib = True
        elif (getattr(n, "name", None) == "run" and not isinstance(n, ast.alias)) or (isinstance(n, ast.Name) and n.id == "run"
                                                   and not isinstance(n.ctx, ast.Load)):
            return "another run"
    if any(os.path.exists(os.path.join(d, r + ext)) for d in folders for r in roots for ext in ("", ".py")
           if r != "lib" or d == folders[0]):
        return "a file named like a package it imports"
    try:
        past = _past_the_list(tree, bound, folders[1]) if folders else ""
    except (SyntaxError, ValueError):
        past = "lib/ unreadable"
    if past:
        return past

    def calls(*nodes):
        return any(isinstance(c, ast.Call) for v in nodes if v is not None for c in ast.walk(v))

    consts = set()   # names set so far from literals, one another and _PREVIEW_CALLS alone

    def literal(v):
        if isinstance(v, ast.Constant):
            return True
        if isinstance(v, ast.Name):
            return v.id in consts and bound[v.id] == {""}
        if isinstance(v, ast.Call):
            f = ast.unparse(v.func)
            if f not in _PREVIEW_CALLS or f.partition(".")[0] in bound:
                return False
            return all(map(literal, v.args)) and all(k.arg and literal(k.value) for k in v.keywords)
        return isinstance(v, (ast.List, ast.Tuple, ast.Set, ast.Dict, ast.BinOp, ast.UnaryOp)) and all(
            literal(c) for c in ast.iter_child_nodes(v)
            if not isinstance(c, (ast.expr_context, ast.operator, ast.unaryop)))

    def path_line(n):
        """The templates' `sys.path.insert(0, <the workspace>)`, word for word, three folders above the file."""
        return (isinstance(n, ast.Expr) and ast.dump(n) == _PATH_LINE
                and bound.get("sys") == {"sys"} and bound.get("Path") == {"pathlib.Path"}
                and not {"str", "__file__"} & set(bound) and (not folders or os.path.normpath(
                    os.path.join(folders[0], "..", "..")) == os.path.normpath(folders[1])))

    body = list(tree.body)
    last = body[-1] if body else None
    if isinstance(last, ast.If) and not last.orelse and ast.dump(last.test) == _MAIN_TEST:
        body[-1:] = last.body
    end = body.pop() if body else None
    for n in body:
        if isinstance(n, (ast.Import, ast.ImportFrom, ast.Pass)) or (
                isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)) or path_line(n):
            continue
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            names = [x for t in targets for x in (t.elts if isinstance(t, ast.Tuple) else [t])]
            if all(isinstance(x, ast.Name) for x in names) and not calls(getattr(n, "annotation", None)) \
                    and (not calls(n.value) or literal(n.value)):
                known = {x.id for x in names} if n.value is not None and literal(n.value) else set()
                consts = (consts - {x.id for x in names}) | known
                continue
        elif isinstance(n, ast.FunctionDef) and not n.decorator_list and not calls(n.args, n.returns):
            continue
        return f"line {n.lineno} runs at the top level"
    call = end.value if isinstance(end, ast.Expr) and isinstance(end.value, ast.Call) else None
    if not run_from_lib or call is None or not (isinstance(call.func, ast.Name) and call.func.id == "run"):
        return "does not end in run(...)"
    for a in call.args + [k.value for k in call.keywords]:
        if calls(a) and not (isinstance(a, ast.Call) and not a.args and not a.keywords
                             and isinstance(a.func, ast.Name) and a.func.id in ("locals", "globals", "make_sender")):
            return "run(...) is given another call"
    return ""


_MAIN_TEST = ast.dump(ast.parse("__name__ == '__main__'", mode="eval").body)
_PATH_LINE = ast.dump(ast.parse("sys.path.insert(0, str(Path(__file__).parent.parent.parent))").body[0])
_PREVIEW_CALLS = frozenset({"max", "min", "sum", "abs", "round", "len", "int", "float", "range", "list", "tuple",
                            "set", "frozenset", "dict", "sorted", "dict.fromkeys"})


def order_scan(files):
    """(syntax_errors, order_lines) of §6B over every copied file."""
    bad, hits = [], []
    for f, _, text in files:
        try:
            compile(text, f, "exec")
        except SyntaxError as e:
            bad.append(f"{f} line {e.lineno}: {e.msg}")
        hits += [f"{f}: {m.group(0)}" for m in ORDERS_RE.finditer(text)]
    return bad, hits[:5]


# ── destination (§4a) ───────────────────────────────────────────────────────

def _load_json_or_empty(path):
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise Refused("CHECK_FAILED", f"{os.path.basename(path)} unreadable ({type(e).__name__})")
    return doc if isinstance(doc, dict) else {}


def _crontab_lines():
    """`crontab -l`'s lines; [] where there is no crontab (no binary, Windows, none installed).
    Any other failure is not "free" (§4a)."""
    import shutil
    if not shutil.which("crontab"):
        return []
    try:
        r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=15,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused("CHECK_FAILED", f"crontab -l failed ({type(e).__name__})")
    if r.returncode and "no crontab" not in (r.stderr or ""):
        raise Refused("CHECK_FAILED", "crontab -l failed")
    return (r.stdout or "").splitlines() if not r.returncode else []


def taken_check(workspace):
    """→ taken(x): the folder or single-file layout exists, x is keyed in the 下單設定 (any of
    amounts / weights / exchanges / allocations, amount 0 included), registered in state/deployments.json, or a
    crontab line names it as a whole word. Reads once; unreadable → Refused, never "free"."""
    cfg = _load_json_or_empty(os.path.join(workspace, "manager", "portfolio_config.json"))
    keyed = set()
    for k in ("amounts", "weights", "exchanges", "allocations"):
        if isinstance(cfg.get(k), dict):
            keyed |= set(cfg[k])
    deployed = _load_json_or_empty(os.path.join(workspace, "state", "deployments.json"))
    cron = _crontab_lines()
    sdir = os.path.join(workspace, "strategies")

    def taken(x):
        if os.path.lexists(os.path.join(sdir, x)) or os.path.lexists(os.path.join(sdir, x + ".py")):
            return True
        if x in keyed or x in deployed:
            return True
        word = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(x) + r"(?![A-Za-z0-9_])")
        return any(word.search(line) for line in cron)

    return taken


def candidate(name, k):
    suffix = f"_{k}"
    return name[:64 - len(suffix)] + suffix


# ── rename in transit (§4c) ─────────────────────────────────────────────────

def strategy_name_const(text):
    """The STRATEGY_NAME of strategy.py (ast, never executed), or None unless it is bound exactly once,
    at module level, to a string literal (`X = "n"` or `X: str = "n"`). Anything else — bound twice,
    inside a block, from another name, a tuple target — leaves where lib/runner writes unknowable here."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    binds = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        else:
            continue
        for t in targets:
            names = [n for n in ast.walk(t) if isinstance(n, ast.Name) and n.id == "STRATEGY_NAME"]
            if names:
                binds.append((node, t))
    if len(binds) != 1:
        return None
    node, target = binds[0]
    if node not in tree.body or not isinstance(target, ast.Name) or isinstance(node, ast.AugAssign) \
            or not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
        return None
    return node.value.value


def imports_runner(texts):
    """Any file importing lib.runner (`import lib.runner`, `from lib.runner import …`,
    `from lib import runner`, `from lib import *`). Unparseable files are skipped: they fail the §6B
    compile check, so nothing runs."""
    for text in texts:
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(a.name == "lib.runner" or a.name.startswith("lib.runner.")
                                                    for a in node.names):
                return True
            if isinstance(node, ast.ImportFrom) and not node.level and node.module:
                if node.module == "lib.runner" or node.module.startswith("lib.runner."):
                    return True
                if node.module == "lib" and any(a.name in ("runner", "*") for a in node.names):
                    return True
    return False


def _wildcard_import(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return bool(re.search(r"^\s*from\s+\S+\s+import\s*\*", text, re.M))
    return any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree))


def _writes_strategy_name(text):
    """Whether a helper may set STRATEGY_NAME. Only two forms read it and pass: an attribute read
    (`s.STRATEGY_NAME`, also inside an f-string's braces) and a bare-name read. Every other appearance
    of the name refuses — a binding of any kind, an attribute store/delete, and the name as data
    (str or bytes literal, docstring, getattr's argument, a comment): data can be turned into a
    setattr / globals() write at run time. Unparseable → the substring rule, never let through.
    Like the substring rule before it, a name assembled at run time ("STRATEGY" + "_NAME") is not
    seen: this guards copied and ordinary code, not code written to get around it."""
    key = "STRATEGY_NAME"
    try:
        tree = ast.parse(text)
        comments = [t.string for t in tokenize.generate_tokens(io.StringIO(text).readline)
                    if t.type == tokenize.COMMENT]
    except (SyntaxError, ValueError, tokenize.TokenError):
        return key in text
    if any(key in c for c in comments):
        return True   # `# STRATEGY_NAME` read back through open(__file__)
    store = (ast.Store, ast.Del)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == key and isinstance(node.ctx, store):
            return True   # =, :=, +=, annotated, for / with / comprehension targets, unpacking, del, type alias
        if isinstance(node, ast.Attribute) and node.attr == key and isinstance(node.ctx, store):
            return True   # strategy.STRATEGY_NAME = …, __main__.STRATEGY_NAME = …
        if isinstance(node, (ast.Global, ast.Nonlocal)) and key in node.names:
            return True
        if isinstance(node, ast.Import) and any((a.asname or a.name.split(".")[0]) == key for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and any((a.asname or a.name) == key for a in node.names):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)) \
                and node.name == key:
            return True
        if isinstance(node, ast.arg) and node.arg == key:
            return True
        if isinstance(node, ast.keyword) and node.arg == key:
            return True   # run(dict(STRATEGY_NAME=…), …), globals().update(STRATEGY_NAME=…)
        if type(node).__name__ in ("MatchAs", "MatchStar") and getattr(node, "name", None) == key:
            return True
        if type(node).__name__ == "MatchMapping" and getattr(node, "rest", None) == key:
            return True   # case {**STRATEGY_NAME}:
        # the name as data, docstrings and getattr's argument included: setattr(m, "STRATEGY_NAME", …),
        # globals()["STRATEGY_NAME"] = …, {"STRATEGY_NAME": …} for lib.runner.run, exec("…"), __doc__
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and key in node.value:
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, bytes) and key.encode() in node.value:
            return True   # setattr(m, b"STRATEGY_NAME".decode(), …)
    return False


def check_name(files, name):
    """lib/runner writes a strategy's output under strategies/<STRATEGY_NAME>/: a STRATEGY_NAME that is
    not the folder name, or one this cannot read as a single literal, could have the destination's first
    run write into another strategy there. → the constant, or None for a Type B strategy whose files
    never mention STRATEGY_NAME and never import lib.runner (nothing to check, nothing to rename)."""
    text = next(t for f, _, t in files if f == "strategy.py")
    # Cross-file override: a helper copied from another strategy keeps its STRATEGY_NAME = "other", and
    # an `import *` pulls it over strategy.py's (or the helper sets strategy.STRATEGY_NAME, setattr,
    # globals()[…] itself) — the backtest then mints and rewrites stats.json and daily_returns under
    # that (possibly live) strategy. So a helper refuses unless it only reads the name (scan.py's chart
    # title `s.STRATEGY_NAME`; _writes_strategy_name lists what counts), and any wildcard import refuses
    # whatever the helper says. strategy.py's literal is then checked against the folder below. A name
    # spelled at run time ("STRATEGY" + "_NAME") gets past this, as it got past the substring rule, and
    # so does the name pulled back out of an allowed read (an exception's .name, __code__.co_names, the
    # file's own source) — that cannot be closed without refusing every read again. The check stops
    # copied and ordinary code, not code written to evade it.
    helpers = sorted(f for f, _, t in files if f != "strategy.py" and _writes_strategy_name(t))
    if helpers:
        raise Refused("NO_STRATEGY_NAME", "helpers: " + ", ".join(helpers))
    stars = sorted(f for f, _, t in files if _wildcard_import(t))
    if stars:
        raise Refused("NO_STRATEGY_NAME", "wildcard: " + ", ".join(stars))
    if strategy_type(text) == "B" and not any("STRATEGY_NAME" in t for _, _, t in files) \
            and not imports_runner([t for _, _, t in files]):
        # a plain Type B script that never reaches lib/runner: it writes no stats under any name, so
        # it keeps the folder's id. Its trial still runs BLAVE_MODE=backtest (command_listener).
        return None
    const = strategy_name_const(text)
    if const is None:
        raise Refused("NO_STRATEGY_NAME", "literal: strategy.py")
    if const != name:
        raise Refused("NAME_MISMATCH", f"strategy.py says STRATEGY_NAME = {const!r}, the folder is {name}")
    return const


def _name_line(name):
    return re.compile(r'^(STRATEGY_NAME[ \t]*(?::[ \t]*[A-Za-z_][\w.]*[ \t]*)?=[ \t]*)(["\'])' + re.escape(name)
                      + r'\2([ \t]*(?:#.*)?)$', re.M)


def rename(files, name, dest):
    """§4c on the texts before anything is written: the `STRATEGY_NAME = "<name>"` line of each file
    → `<dest>` (an annotation and a trailing comment kept), and in the same file DISPLAY_NAME gets the
    destination's number (「（N）」 with CJK, else " (N)"). strategy.py must carry that line exactly
    once. → (files, still_names): the files that still name `<name>` elsewhere."""
    line = _name_line(name)
    word = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])")
    disp = re.compile(r'^(DISPLAY_NAME[ \t]*(?::[ \t]*[A-Za-z_][\w.]*[ \t]*)?=[ \t]*)(["\'])(.*?)\2([ \t]*(?:#.*)?)$', re.M)
    k = dest.rsplit("_", 1)[-1]
    if len(line.findall(next(t for f, _, t in files if f == "strategy.py"))) != 1:
        raise Refused("NO_STRATEGY_NAME", "literal: strategy.py")

    def numbered(m):
        v = m.group(3)
        return m.group(1) + m.group(2) + v + (f"（{k}）" if _CJK_RE.search(v) else f" ({k})") + m.group(2) + m.group(4)

    out, left = [], []
    for f, raw, text in files:
        new = line.sub(lambda m: m.group(1) + m.group(2) + dest + m.group(2) + m.group(3), text)
        if new != text:
            new = disp.sub(numbered, new, count=1)
            raw = new.encode("utf-8")
        if word.search(new):
            left.append(f)
        out.append((f, raw, new))
    return out, left


# ── data-source keys (§5) ───────────────────────────────────────────────────

def merge_env_text(old_text, env, now=None):
    """The .env text with `env` merged into the managed block: each source replaced as a unit (all
    its fields, stray copies outside the block too), other sources and every other line untouched.
    → (new_text, written_names). Refused on more than SOURCE_FIELDS_MAX fields in a source or
    SOURCES_MAX sources."""
    now = int(now if now is not None else time.time())
    new = {}
    for k, v in env.items():
        m = _KV_RE.match(f"{k}={v}")
        if not m or not data_env_name_ok(k) or not data_env_value_ok(v):
            raise Refused("BAD_ARGS", "bad env")
        new.setdefault(m.group(1), {})[m.group(2)] = f"{k}='{v}'"
    if any(len(f) > SOURCE_FIELDS_MAX for f in new.values()):
        raise Refused("BAD_ARGS", f"more than {SOURCE_FIELDS_MAX} fields in a source")
    outside, block, inside = [], {}, False
    for raw_line in re.split(r"\r?\n", old_text or ""):
        s = raw_line.strip()
        if s in (ENV_BEGIN, ENV_END):
            inside = s == ENV_BEGIN
            continue
        kv = _KV_RE.match(s)
        if kv and kv.group(1) in new and data_env_name_ok(f"DATA_{kv.group(1)}_{kv.group(2)}"):
            continue
        if not inside:
            outside.append(raw_line)
            continue
        meta = _META_RE.match(s)
        if meta:
            block.setdefault(meta.group(1), {"added": 0, "fields": {}})["added"] = int(meta.group(2))
        elif kv and data_env_name_ok(f"DATA_{kv.group(1)}_{kv.group(2)}"):
            block.setdefault(kv.group(1), {"added": 0, "fields": {}})["fields"][kv.group(2)] = s
        elif s and not s.startswith("#"):
            outside.append(raw_line)
    for src, fields in new.items():
        block[src] = {"added": block.get(src, {}).get("added") or now, "fields": fields}
    block = {k: v for k, v in block.items() if v["fields"]}
    if len(block) > SOURCES_MAX:
        raise Refused("BAD_ARGS", f"more than {SOURCES_MAX} data sources")
    while outside and outside[-1] == "":
        outside.pop()
    out = outside + [ENV_BEGIN]
    for src, b in block.items():
        out += [f"# source {src} added={b['added']}"] + list(b["fields"].values())
    return "\n".join(out + [ENV_END]) + "\n", sorted(env)


# ── export (cloud → this computer) ──────────────────────────────────────────

def collect_export(workspace, name):
    """The *.py directly in strategies/<name>/ as [{f, sha256, b64}], plus `left_behind`: every other
    entry that is not a run output (a params .json, a .csv…) — named to the user, never carried.
    Regular files only (a symlink is not followed, and is left behind). Refused: no such strategy,
    a .py whose name fails FILE_RE, the caps, non-UTF-8."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise Refused("BAD_ARGS", "bad strategy name")
    folder = os.path.join(workspace, "strategies", name)
    if os.path.islink(folder) or not os.path.isdir(folder) \
            or not os.path.isfile(os.path.join(folder, "strategy.py")) \
            or os.path.islink(os.path.join(folder, "strategy.py")):
        raise Refused("NO_SOURCE", f"strategies/{name}/strategy.py")
    files, left, bad, total = [], [], [], 0
    for entry in sorted(os.listdir(folder)):
        p = os.path.join(folder, entry)
        if os.path.islink(p):
            left.append(entry)
            continue
        if os.path.isdir(p):
            if entry not in OUTPUT_DIRS:
                left.append(entry + "/")
            continue
        if not entry.endswith(".py"):
            if not is_output(entry):
                left.append(entry)
            continue
        if not FILE_RE.fullmatch(entry):
            bad.append(entry)
            continue
        with open(p, "rb") as fh:
            raw = fh.read(FILE_MAX + 1)
        total += len(raw)
        if len(raw) > FILE_MAX or total > TOTAL_MAX:
            raise Refused("TOO_LARGE", entry)
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused("NOT_UTF8", entry)
        files.append({"f": entry, "sha256": hashlib.sha256(raw).hexdigest(),
                      "b64": base64.b64encode(raw).decode("ascii")})
    if bad:
        raise Refused("BAD_FILES", "file names outside [A-Za-z0-9_.-]: " + ", ".join(repr(b)[:70] for b in bad[:5]))
    if len(files) > MAX_FILES:
        raise Refused("TOO_LARGE", f"more than {MAX_FILES} .py files")
    return files, [x[:128] for x in left[:50]]


def still_naming(files, name):
    """The files that name `<name>` as a whole word (rename's still_names, for an unnamed Type B)."""
    word = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])")
    return [f for f, _, t in files if word.search(t)]
