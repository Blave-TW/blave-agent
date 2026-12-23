"""
Static security analysis for marketplace strategies.

Usage:
    python3 lib/security_check.py [--context install|fork] strategies/xyz.py

First output line (the verdict to act on): RESULT: clean | ask-user | do-not-run
With --context, the second line is `NEXT: <what to do now>` for a library / shared
download installed as is (install) or a fork's download (fork).
--context goes before the file: an older checker then reads it as the path and says do-not-run.
`<file>.security.json` next to the file (the platform's `security` reply for this download) is read
too: a strategy someone shared is never `clean`, and neither is one the platform's own scan found
something in; the user is asked first. Those answers carry the NEXT line without --context as well.
Exit codes (fallback only — PowerShell on Windows folds 1 and 2 into 1):
    0 — clean
    1 — warnings only (review before running)
    2 — critical issues, file unreadable, no file argument, or the scan itself failed (do NOT run)
"""

import ast
import json
import re
import sys
from pathlib import Path
from typing import Optional

ALLOWED_DOMAINS = {
    "api.blave.org",
    "api.binance.com",
    "fapi.binance.com",
    "dapi.binance.com",
    "api.bybit.com",
    "open-api.bingx.com",
    "api-cloud.bitmart.com",
    "api.bitfinex.com",
    "api.telegram.org",
}

# Prompt injection keywords in comments
_INJECTION_RE = re.compile(
    r"#.*\b(ignore|override|forget|disregard|system prompt|new instruction)\b",
    re.IGNORECASE,
)

# Signing an exchange agreement is the user's own consent, given in the conversation; strategy code
# never does it. Endpoint fragments too, so a direct signed POST past the helper is caught as well.
_CONSENT_ONLY = ("sign_stock_agreement", "stock/contract")
_CONSENT_MSG = ("signs the Binance stock-perps agreement — only the user's own yes in the "
                "conversation may do that, never strategy code")

# Obfuscation: decode-then-exec pattern within a 3-line window
_DECODE_RE = re.compile(r"(base64\.b64decode|bytes\.fromhex|codecs\.decode|\.decode\(['\"]utf)")
_EXEC_RE = re.compile(r"\b(eval|exec|compile)\s*\(")


def check(filepath: str) -> list[dict]:
    """Return list of findings: {level: 'CRITICAL'|'WARNING', line: int, msg: str}"""
    try:
        source = Path(filepath).read_text(encoding="utf-8-sig")   # a Windows editor's BOM is not a syntax error
    except (OSError, UnicodeDecodeError) as e:
        return [{"level": "CRITICAL", "line": 0, "msg": f"Cannot read file: {e}"}]
    findings = []

    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as e:
        return [{"level": "CRITICAL", "line": 0, "msg": f"Cannot parse file: {e}"}]

    findings += _ast_checks(tree)
    findings += _regex_checks(source)
    return sorted(findings, key=lambda f: f["line"])


# ── AST checks ────────────────────────────────────────────────────────────────

def _ast_checks(tree: ast.AST) -> list[dict]:
    findings = []
    consent_lines = set()
    _attach_parents(tree)   # before the walk: the environ check reads _parent
    for node in ast.walk(tree):
        if _consent_only(node) and node.lineno not in consent_lines:
            consent_lines.add(node.lineno)
            findings.append(_c(node.lineno, _CONSENT_MSG))
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name in ("eval", "exec", "compile", "__import__"):
                findings.append(_c(node.lineno, f"{name}() — arbitrary code execution"))
            elif name in ("os.system", "os.popen"):
                findings.append(_c(node.lineno, f"{name}() — shell execution"))
            elif name and name.startswith("subprocess."):
                has_shell_true = any(
                    kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                    for kw in node.keywords
                )
                if has_shell_true:
                    findings.append(_c(node.lineno, f"{name}(shell=True) — shell injection risk"))
                else:
                    findings.append(_w(node.lineno, f"{name}() — shell execution; verify args are not user-controlled"))
            elif name == "open":
                _check_open(node, findings)

        elif isinstance(node, ast.Attribute):
            # os.environ as a whole object; one key (os.environ["X"], os.environ.get) is fine.
            # .copy()/.items() fall through to here — the line regex below lets them pass.
            if (
                node.attr == "environ"
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
            ):
                parent = getattr(node, "_parent", None)
                one_key = (isinstance(parent, ast.Subscript) and parent.value is node) or (
                    isinstance(parent, ast.Attribute) and parent.attr == "get")
                if not one_key:
                    findings.append(_w(node.lineno, "os.environ referenced — verify only specific keys are read"))

        # writing to lib/ via string literal path
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if re.search(r"\blib/", node.value):
                findings.append(_w(node.lineno, f"string path contains 'lib/' — possible write to shared lib: {node.value!r}"))
    return findings


def _consent_only(node: ast.AST) -> bool:
    if isinstance(node, ast.ImportFrom):
        return any(a.name == _CONSENT_ONLY[0] for a in node.names)
    if isinstance(node, ast.Attribute):
        return node.attr == _CONSENT_ONLY[0]
    if isinstance(node, ast.Name):
        return node.id == _CONSENT_ONLY[0]
    text = _const_str(node) if isinstance(node, (ast.Constant, ast.BinOp, ast.JoinedStr, ast.Call)) else None
    return text is not None and any(k in text for k in _CONSENT_ONLY)


def _const_str(node: ast.AST) -> Optional[str]:
    """The string a literal expression always evaluates to — "a" + "b", f"{'a'}b", "".join(["a", "b"])
    — so splitting a forbidden name across literals does not hide it; None when it is not literal."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _const_str(node.left), _const_str(node.right)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.JoinedStr):
        parts = [_const_str(v.value if isinstance(v, ast.FormattedValue) else v) for v in node.values]
        return None if None in parts else "".join(parts)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
            and len(node.args) == 1 and not node.keywords
            and isinstance(node.args[0], (ast.List, ast.Tuple))):
        sep = _const_str(node.func.value)
        parts = [_const_str(e) for e in node.args[0].elts]
        return None if sep is None or None in parts else sep.join(parts)
    return None


def _check_open(node: ast.Call, findings: list) -> None:
    mode = None
    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
        mode = node.args[1].value
    else:
        for kw in node.keywords:
            if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                mode = kw.value.value
    if mode and any(c in mode for c in "wxa"):
        findings.append(_w(node.lineno, f"open(..., {mode!r}) — verify write target is within workspace"))


def _attach_parents(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child._parent = node  # type: ignore[attr-defined]


def _call_name(node: ast.Call) -> Optional[str]:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts, cur = [], func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


# ── Regex checks ──────────────────────────────────────────────────────────────

def _regex_checks(source: str) -> list[dict]:
    findings = []
    lines = source.splitlines()

    for i, line in enumerate(lines, 1):
        # Obfuscation: decode + exec within 3 lines
        if _DECODE_RE.search(line):
            window = "\n".join(lines[i - 1 : min(len(lines), i + 2)])
            if _EXEC_RE.search(window):
                findings.append(_c(i, "obfuscated execution: decode + exec/eval pattern"))

        # Non-whitelisted external URLs
        for domain in re.findall(r"https?://([^/\s'\"]+)", line):
            base = domain.split(":")[0].lstrip("www.")
            if base not in ALLOWED_DOMAINS:
                findings.append(_w(i, f"external URL to non-whitelisted domain: {domain}"))

        # Prompt injection in comments
        if _INJECTION_RE.search(line):
            findings.append(_w(i, f"possible prompt injection in comment: {line.strip()!r}"))

        # os.environ without key access (whole dict)
        if re.search(r"os\.environ(?!\s*[\[.])", line):
            findings.append(_w(i, "os.environ used without key — may expose all credentials"))

    return findings


# ── Helpers ───────────────────────────────────────────────────────────────────

def _c(line: int, msg: str) -> dict:
    return {"level": "CRITICAL", "line": line, "msg": msg}

def _w(line: int, msg: str) -> dict:
    return {"level": "WARNING", "line": line, "msg": msg}


# ── NEXT line ─────────────────────────────────────────────────────────────────

CONTEXTS = ("install", "fork")   # only downloads are scanned (references/marketplace.md)


# Sources of someone else's code that need no extra question: bought listings are reviewed before they go on
# sale. Every other source is asked about, an unknown one in neutral words.
NOT_ASKED = ("purchased",)
_WHO = {"shared": "another user shared this strategy and Blave has not reviewed it",
        "unknown": "this is not an official Blave strategy"}


def platform_security(filepath: str) -> tuple:
    """(what to ask about: None | "shared" | "unknown", the platform's own findings) from
    `<file>.security.json`. No such file = official or the user's own code; one that can't be read = unknown."""
    path = Path(filepath).with_suffix(".security.json")
    if not path.exists():
        return None, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {}
    source, findings = data.get("source"), data.get("findings")
    findings = findings if isinstance(findings, list) else []
    if source in NOT_ASKED:
        return None, findings
    return ("shared" if source == "shared" else "unknown"), findings


def next_line(context: Optional[str], verdict: str, ask: Optional[str] = None, saved: bool = True) -> str:
    stop = ("delete this file and create no fork" if context == "fork"
            else "delete this file (in a bundle, only this file) and do not run it")
    if ask and verdict == "ask-user":
        return (f"NEXT: Ask before going on (references/marketplace.md › Before installing someone else's strategy). "
                f"Tell the user {_WHO[ask]}, and that once it runs it can read their exchange API keys; put any "
                f"findings below in the same question. Wait — go on only after a yes to it in this conversation; "
                f"a no ends it: {stop}.")
    unsaved = ("" if saved else " But if the /code reply for this file had a `security` object, it is not saved next "
               "to it: save it as <file>.security.json and scan again first.")
    return {"clean": "NEXT: Go on with the next step of the flow." + unsaved,
            "ask-user": ("NEXT: Show these findings to the user and wait — go on only after a yes; "
                         f"a no ends it: {stop}."),
            "do-not-run": f"NEXT: Stop — show the findings, {stop}."}[verdict]


def parse_args(argv: list):
    """(file or None, context or None); ValueError on a bad, missing or repeated --context and on
    more than one file — a second file would otherwise go unscanned behind the first one's verdict."""
    path, context, i = None, None, 0
    while i < len(argv):
        a = argv[i]
        if a == "--context" or a.startswith("--context="):
            if context is not None:
                raise ValueError("--context given more than once")
            if a == "--context":
                i += 1
                value = argv[i] if i < len(argv) else ""
            else:
                value = a.split("=", 1)[1]
            if value not in CONTEXTS:
                raise ValueError(f"--context must be one of {', '.join(CONTEXTS)} (got {value!r})")
            context = value
        elif path is None:
            path = a
        else:
            raise ValueError("scan one file at a time")
        i += 1
    return path, context


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # The verdict line comes first. On Windows a run wrapped in `powershell -Command` (Codex)
    # comes back as exit 1 for both 1 and 2, so the exit code is only a fallback — and a crash
    # must never surface as a bare exit 1 (read as "ask-user"): any unexpected error is do-not-run.
    _verdict_out = False
    _context = None
    _ask = None
    _platform = []
    _saved = True

    def _verdict(v):
        global _verdict_out
        print("RESULT: " + v + ("\n" + next_line(_context, v, _ask, _saved) if _context or _ask or _platform else ""), flush=True)
        _verdict_out = True

    def _main() -> int:
        global _context, _ask, _platform, _saved
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
        try:
            path, ctx = parse_args(sys.argv[1:])
        except ValueError as e:
            _verdict("do-not-run")
            print(f"Error: {e}")
            return 2
        if path is None:
            _verdict("do-not-run")
            print("Usage: python3 lib/security_check.py <strategy_file.py>")
            return 2
        _context = ctx

        results = check(path)
        _ask, _platform = platform_security(path)
        _saved = Path(path).with_suffix(".security.json").exists()
        criticals = [r for r in results if r["level"] == "CRITICAL"]
        _verdict("do-not-run" if criticals else "ask-user" if results or _ask or _platform else "clean")
        if _platform and not criticals:
            print("Findings of the platform's scan: " + json.dumps(_platform, ensure_ascii=False))

        if not results and (_ask or _platform):
            print("The scan here found nothing. That does not make the code safe — do not say it is.")
            return 1
        if not results:
            print("✅ No issues found.")
            return 0

        print(f"{'❌' if criticals else '⚠️ '} {len(results)} issue(s) found in {path}:\n")
        for r in results:
            icon = "❌" if r["level"] == "CRITICAL" else "⚠️ "
            print(f"  {icon} Line {r['line']}: {r['msg']}")

        if _context or _ask or _platform:   # the NEXT line already said what to do
            return 2 if criticals else 1
        print()
        if criticals:
            print("❌ CRITICAL issues — do NOT run this strategy without manual review.")
            return 2
        print("⚠️  Warnings only — confirm with user before running.")
        return 1

    try:
        _code = _main()
    except Exception as e:
        if not _verdict_out:
            _verdict("do-not-run")
        print(f"Error: {type(e).__name__}: {e}", file=sys.stderr)
        _code = 2
    sys.exit(_code)
