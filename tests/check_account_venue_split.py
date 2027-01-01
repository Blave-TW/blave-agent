"""A venue lib or a venue trait is looked up by VENUE, never by an account id (spec multi-account-per-host v3 §4.4).
No network.

`binance__a2` is an account of `binance`: `lib.order_binance__a2` does not exist and venue_traits knows no
such row, so a lookup handed an account id fails open or silently (S10: portfolio._read_account_id
turned an import failure into `unsupported` and the account guard was skipped). Every dynamic
f"lib.order_{x}" / f"lib.account_{x}" and every venue_traits.get / has(x, …) with a variable `x` must
take accounts.venue_of(x).

The same for the tables keyed by a bare venue id (coexist spec §2.2 (2): _HAND_WIRED, _CLAIMS,
_dormant_venues(), portfolio._PENDING_SENT_PATHS): a lookup by a variable takes
venue_of(x) — a TW broker's account id `sinopac__a2` would miss its row. So does comparing a name that can
hold an account id (ACCOUNT_NAMES) with a broker's constant, and building its lib/<venue>_vault name.

Batch A measures and stops it growing: UNWRAPPED is today's count per file — more is red, fewer is red
too (lower it with the change). Batches B and C take it to zero; runtime/ has its own copy of venue_of
(it imports no workspace code), so a call named venue_of counts there as well.

Run: cd blave-agent && .venv/bin/python tests/check_account_venue_split.py
"""
import ast
import os
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIRS = ("lib", "manager", "runtime")
warnings.simplefilter("ignore", SyntaxWarning)  # a scanned file's own escape warnings
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


# batch A measured 82 in 12 files; batch B took lib/ and manager/ to zero, batch C every runtime/ file but
# command_listener.py, and the listener part (multi-account-lib-021 S1) that one's 14: none is left anywhere
UNWRAPPED = {}
DONE_DIRS = ("lib", "manager", "runtime")


def _venue_of(node):
    f = node.func if isinstance(node, ast.Call) else None
    return (isinstance(f, ast.Attribute) and f.attr == "venue_of") or (isinstance(f, ast.Name) and f.id == "venue_of")


def lookups(src):
    """[(line, what)] of every account-blind lookup in `src`."""
    out = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.JoinedStr):
            head = "".join(v.value for v in n.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
            first = n.values[0] if n.values else None
            if (isinstance(first, ast.Constant) and isinstance(first.value, str)
                    and (first.value.endswith(("lib.order_", "lib.account_", "lib/order_", "lib/account_"))
                         or (first.value.endswith("lib.") and getattr(n.values[-1], "value", None) == "_vault"))):
                expr = next((v.value for v in n.values if isinstance(v, ast.FormattedValue)), None)
                if expr is not None and not isinstance(expr, ast.Constant) and not _venue_of(expr):
                    out.append((n.lineno, head))
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("get", "has")
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "venue_traits" and n.args):
            a = n.args[0]
            if not isinstance(a, ast.Constant) and not _venue_of(a):
                out.append((n.lineno, f"venue_traits.{n.func.attr}"))
        # the tables keyed by a bare venue id (coexist spec §2.2 (2)): `T.get(x)`, `T[x]`, `x in T`
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
                and _bare_table(n.func.value) and n.args and _account_blind(n.args[0])):
            out.append((n.lineno, f"{_bare_table(n.func.value)}.get"))
        if isinstance(n, ast.Subscript) and _bare_table(n.value) and _account_blind(n.slice):
            out.append((n.lineno, f"{_bare_table(n.value)}[]"))
        if (isinstance(n, ast.Compare) and any(isinstance(o, (ast.In, ast.NotIn)) for o in n.ops)
                and any(_bare_table(c) for c in n.comparators) and _account_blind(n.left)):
            out.append((n.lineno, f"in {next(_bare_table(c) for c in n.comparators if _bare_table(c))}"))
        if isinstance(n, ast.Compare):
            sides = [n.left, *n.comparators]
            if any(isinstance(s, ast.Name) and s.id in ACCOUNT_NAMES for s in sides) and any(map(_tw_constant, sides)):
                out.append((n.lineno, "compared with a TW broker's id"))
    return out


ACCOUNT_NAMES = ("vid", "exchange", "account", "acct")
_TW = ("CAPITAL", "PRESIDENT", "SINOPAC", "FUBON")


def _tw_constant(node):
    if isinstance(node, (ast.Tuple, ast.Set, ast.List)):
        return any(map(_tw_constant, node.elts))
    return ((isinstance(node, ast.Attribute) and node.attr in _TW)
            or (isinstance(node, ast.Name) and node.id.lstrip("_").removesuffix("_ID") in _TW)
            or (isinstance(node, ast.Constant) and node.value in ("capital", "president", "sinopac", "fubon")))


BARE_TABLES = ("_HAND_WIRED", "_CLAIMS", "_PENDING_SENT_PATHS", "_dormant_venues")


def _bare_table(node):
    if isinstance(node, ast.Call):
        node = node.func
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
    return name if name in BARE_TABLES else None


def _account_blind(node):
    """Not a constant (a literal, `venue_traits.SINOPAC`, a module's `_SINOPAC_ID`) and not venue_of(…)."""
    if isinstance(node, ast.Name) and node.id.lstrip("_").isupper():
        return False
    return not isinstance(node, (ast.Constant, ast.Attribute)) and not _venue_of(node)


# the scanner itself: an account-blind lookup in a bare-id table is found, a wrapped or constant one is not
for src_, want in (("x = _HAND_WIRED.get(venue)", 1), ("x = _HAND_WIRED.get(venue_of(venue))", 0),
                   ("x = v in _CLAIMS", 1), ("x = venue_of(v) in _CLAIMS", 0), ("x = v in _dormant_venues()", 1),
                   ("x = venue_traits.SINOPAC in _CLAIMS", 0), ("x = _PENDING_SENT_PATHS[v]", 1),
                   ("x = v not in _CLAIMS", 1)):
    check(len(lookups(src_)) == want, f"scanner: {src_!r} is {'a' if want else 'no'} bare-table lookup")

found = {}
for d in DIRS:
    for f in sorted(os.listdir(os.path.join(ROOT, d))):
        if f.endswith(".py"):
            rel = f"{d}/{f}"
            n = len(lookups(open(os.path.join(ROOT, rel), encoding="utf-8").read()))
            if n:
                found[rel] = n

done_left = {k: v for k, v in found.items() if k.split("/")[0] in DONE_DIRS}
check(not done_left, "lib/ and manager/: every venue lookup takes venue_of (batch B)", done_left)
grew = {k: (v, UNWRAPPED.get(k, 0)) for k, v in found.items() if v > UNWRAPPED.get(k, 0)}
check(not grew, "no new venue lookup that skips accounts.venue_of (count now, allowed)", grew)
shrank = {k: (found.get(k, 0), v) for k, v in UNWRAPPED.items() if found.get(k, 0) < v}
check(not shrank, "UNWRAPPED is not above today's count — lower it with the change (count now, listed)", shrank)
print(f"venue lookups outside venue_of: {sum(found.values())} in {len(found)} files (batch B / C take this to 0)")

SNIPPETS = [
    ('importlib.import_module(f"lib.order_{vid}")\n', 1),
    ('importlib.import_module(f"lib.order_{accounts.venue_of(acct)}")\n', 0),
    ('venue_traits.get(v, "perp")\n', 1),
    ('venue_traits.has(venue_of(a), "perp")\n', 0),
    ('venue_traits.get("capital", "label")\n', 0),
    ('os.path.isfile(f"lib/account_{vid}.py")\n', 1),
    ('importlib.import_module(f"lib.{vid}_vault")\n', 1),
    ('importlib.import_module(f"lib.{venue_of(vid)}_vault")\n', 0),
    ('x = vid == venue_traits.CAPITAL\n', 1),
    ('x = exchange in (venue_traits.CAPITAL, _SINOPAC_ID)\n', 1),
    ('x = venue_of(vid) == _SINOPAC\n', 0),
]
for src, want in SNIPPETS:
    check(len(lookups(src)) == want, f"scanner: {src.strip()} → {want}", lookups(src))

print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
