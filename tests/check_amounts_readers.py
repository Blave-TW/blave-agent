"""Nothing in lib/, manager/ or runtime/ reads an `amounts` / `exchanges` VALUE outside the places listed
below (spec multi-account-per-host v3 §3.5, N1). No network.

With several accounts, `amounts` holds only the original account's share and `exchanges` only its venue:
a strategy funded on another account reads 0 there, routed to the original venue. So "is it trading",
"how much" and "on which venue" go through lib.portfolio.strategy_amounts / funded_names /
strategy_venues (lib.accounts underneath); only the keys may be read anywhere (membership).

A value read = `x[...]`, `x.get/values/items/pop/setdefault(...)` on `cfg["amounts"]`,
`cfg.get("exchanges")` (also behind `or {}`, a conditional or dict(...)), a name assigned from one, or a
parameter named amounts / exchanges. Key reads (`in`, iteration, set(), sorted(), len()) pass. Each
allowed function carries its reason; a listed function that no longer reads one is red too (stale row).
Part 2 runs the scanner on snippets: a value read it misses, or a key read it flags, is red.

Run: cd blave-agent && .venv/bin/python tests/check_amounts_readers.py
"""
import ast
import os
import warnings

warnings.simplefilter("ignore", SyntaxWarning)  # a scanned file's own escape warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIRS = ("lib", "manager", "runtime")
KEYS = {"amounts", "exchanges"}
VALUE_METHODS = {"get", "values", "items", "pop", "setdefault"}

_RECONCILER = "the reconciler's own routing: B batch makes `exchanges` the process's account (§5.2)"
_ENTRY_OVER = ("inside _entry_over: `read` is what aggregate_portfolio made the round's targets from, strategy_amounts and `exchanges` "
               "of the process's account (tests/check_entry_stops_when_flat.py, added_account)")
_RUNTIME_C = ("runtime command / report path: C batch carries `allocations` through it (§16 C); no machine "
              "has a second account before C ships the writer")
ALLOWED = {
    ("lib/accounts.py", "account_amounts"): "the per-account read itself",
    ("lib/accounts.py", "total_amounts"): "the sum over accounts itself",
    ("lib/accounts.py", "venues"): "strategy_venues itself",
    ("lib/accounts.py", "shares"): "the per-account split itself",
    ("lib/portfolio.py", "strategy_amounts"): "the sanctioned reader (§3.5)",
    ("lib/portfolio.py", "funded_names"): "the sanctioned reader (§3.5)",
    ("lib/portfolio.py", "_load_ui_mirror"): "parses the UI mirror into the config",
    ("lib/accounts.py", "mirror_valid"): "the same validity test as _load_ui_mirror (numeric amounts)",
    ("runtime/command_listener.py", "_mirror_valid"): "= lib/accounts.mirror_valid (the runtime imports no lib on the save path)",
    ("lib/portfolio.py", "load_portfolio_config"): "applies the UI mirror over the config",
    ("lib/portfolio.py", "aggregate_portfolio"): _RECONCILER,
    ("lib/portfolio.py", "_unrouted_member_keys"): _RECONCILER,
    ("lib/portfolio.py", "_first_signal_keys"): _RECONCILER,
    ("lib/portfolio.py", "_first_signal_holds"): _RECONCILER,
    ("lib/portfolio.py", "_first_signal_targets"): _RECONCILER,
    ("lib/portfolio.py", "spot_symbols"): _RECONCILER,
    ("lib/portfolio.py", "_routes_elsewhere"): _RECONCILER,
    ("lib/portfolio.py", "_tell_elsewhere"): _RECONCILER,
    ("lib/portfolio.py", "_strategy_key"): _RECONCILER,
    ("lib/portfolio.py", "_entry_route"): _ENTRY_OVER,
    ("lib/portfolio.py", "_entry_dropped"): _ENTRY_OVER,
    ("lib/portfolio.py", "_funded_states_unreadable"): _RECONCILER,
    ("lib/venue_wiring.py", "detect_venue"): "picks among bound venues; B batch returns venue_of(BLAVE_ACCOUNT) (§5.2)",
    ("lib/portfolio.py", "_venue_without_config"): "detect_venue's pick while the config does not read: the UI mirror's "
                                                   "routes among bound venues, for whose book it is only, no dollars",
    ("lib/venue_wiring.py", "hand_wired_venue"): "a process for no account only (an account's process returns its "
                                                  "own venue); TW brokers one per machine (coexist spec §2.1)",
    ("lib/venue_wiring.py", "unknown_routes"): "names the routes that are no exchange id; a process for no account only",
    ("lib/venue_wiring.py", "venue_guessed"): "the same, behind unknown_routes",
    ("lib/venue_wiring.py", "route_gate"): "an entry's own strategies: `exchanges` is the process's account view (account_config)",
    ("lib/portfolio.py", "account_config"): "the per-account view itself: the legacy account's drops members "
                                            "routed to another venue (coexist spec §2.2 (3))",
    ("manager/reconciler.py", "_funded"): _RECONCILER,
    ("manager/close_symbol.py", "portfolio_members"): "the legacy route when there is no `allocations`; with it, the accounts it has a cell on, not a sum",
    ("lib/execute.py", "portfolio_execution"): "weights add every account's allocations (copy of runtime/exec_style)",
    ("runtime/exec_style.py", "portfolio_execution"): "weights add every account's allocations (copy of lib/execute)",
    ("runtime/agent_turn.py", "_trading_amounts"): "adds every account's allocations (the runtime cannot import lib)",
    ("runtime/command_listener.py", "_cmd_amounts"): "the writer (§3.5)",
    ("runtime/command_listener.py", "_mirror_members"): "the writer's mirror",
    ("runtime/command_listener.py", "_without_routes_to"): "empties the routes to an evicted venue in a copy, for the two writers "
                                                           "that call it (_clear_evicted_in_ui_mirror, _cmd_credentials): the "
                                                           "legacy route only, as they did (§3.6)",
    ("runtime/command_listener.py", "_cmd_delete_strategy"): "a writer (§3.5 S8)",
    ("runtime/command_listener.py", "_route_first_bind"): "a writer: the first bind's routing",
    ("runtime/command_listener.py", "_routing_block"): "a member with an added account's cell is routed there; "
                                                       "`exchanges` is the original account's route (§3.5)",
    ("runtime/command_listener.py", "_cmd_resume_wait"): "the lib/downtime branch only, never shipped "
                                                         "(_downtime_lib(optional=True) is None)",
    ("runtime/command_listener.py", "_account_cells"): "one account's dollars, saved against being saved (wait_account): "
        "the added accounts' cells are read in the same function",
    ("runtime/command_listener.py", "_signal_gate_baseline"): "the gate's members: the original account's route or "
                                                              "an added account's cell, dollars summed (§5.5)",
    ("runtime/command_listener.py", "_restart_reconciler"): "Windows service setup only; Windows has one account (§4.2)",
    ("runtime/command_listener.py", "_contracts_start_block"): "TW futures only: an added account reads its own "
                                                               "`allocations` cells (spec desktop-multi-account §4.3)",
    ("runtime/portfolio_reporter.py", "tw_lots"): "TW futures only (§1)",
    ("runtime/portfolio_reporter.py", "_recomputed_since"): _RUNTIME_C,
    ("runtime/portfolio_reporter.py", "downtime_pause_view"): _RUNTIME_C,
    ("runtime/portfolio_reporter.py", "funded"): "the report's `funded`: adds every account's allocations (the runtime cannot import lib; = agent_turn._trading_amounts)",
    ("runtime/save_routing.py", "report"): _RUNTIME_C,
    ("runtime/local_daemon.py", "_funded_names"): "the app's strategy telemetry: lib/accounts.funded's rule copied "
                                                  "(`amounts` plus every account's allocations; tests/"
                                                  "check_local_accounts_add pins the two equal case for case)",
    ("runtime/local_daemon.py", "_account_funded"): "one account's money, for the wallet expiry notice: an added account's "
                                                    "own `allocations` cells, the original account's `amounts` by route, the "
                                                    "api's rule (tests/check_hl_expiry_notice.py has both, with and without money)",
    ("runtime/command_listener.py", "_funded_names"): "the automatic re-backtest skips a funded strategy, read as lib trades: "
                                                      "the UI mirror first, `amounts` plus every account's allocations, and a "
                                                      "pre-08-03 config's `weights` > 0 (tests/check_auto_rebacktest.py pins it "
                                                      "to agent_turn._trading_amounts case by case; the listener does not import agent_turn)",
}

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def _is_source(n):
    if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value in KEYS:
        return True
    return (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
            and bool(n.args) and isinstance(n.args[0], ast.Constant) and n.args[0].value in KEYS)


def _direct(n):
    """`n` evaluates to an amounts / exchanges dict itself (not something computed from it)."""
    if _is_source(n):
        return True
    if isinstance(n, ast.BoolOp):
        return any(_direct(v) for v in n.values)
    if isinstance(n, ast.IfExp):
        return _direct(n.body) or _direct(n.orelse)
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "dict" and n.args:
        return _direct(n.args[0])
    return False


def _own_nodes(scope):
    out, stack = [], list(ast.iter_child_nodes(scope))
    while stack:
        n = stack.pop()
        out.append(n)
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(n))
    return out


def value_reads(src):
    """[(line, function)] of every value read in `src`."""
    tree = ast.parse(src)
    scopes = [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))]
    out = []
    for sc in scopes:
        nodes = _own_nodes(sc)
        tainted = set()
        if not isinstance(sc, ast.Module):
            tainted |= {a.arg for a in sc.args.args + sc.args.kwonlyargs if a.arg in KEYS}
        for n in nodes:
            if not isinstance(n, ast.Assign):
                continue
            pairs = [(t, n.value) for t in n.targets]
            for t, v in list(pairs):  # `a, b = x, cfg["exchanges"]`
                if isinstance(t, ast.Tuple) and isinstance(v, ast.Tuple) and len(t.elts) == len(v.elts):
                    pairs += list(zip(t.elts, v.elts))
            tainted |= {x.id for t, v in pairs if _direct(v) for x in ast.walk(t) if isinstance(x, ast.Name)}

        def dict_expr(e):
            while isinstance(e, ast.BoolOp):
                e = e.values[0]
            return _is_source(e) or (isinstance(e, ast.Name) and e.id in tainted)
        name = getattr(sc, "name", "<module>" if isinstance(sc, ast.Module) else "<lambda>")
        for n in nodes:
            if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load) and dict_expr(n.value):
                out.append((n.lineno, name))
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr in VALUE_METHODS and dict_expr(n.func.value)):
                out.append((n.lineno, name))
    return out


# ── 1. the tree ──
found = {}
for d in DIRS:
    for f in sorted(os.listdir(os.path.join(ROOT, d))):
        if not f.endswith(".py"):
            continue
        rel = f"{d}/{f}"
        for line, fn in value_reads(open(os.path.join(ROOT, rel), encoding="utf-8").read()):
            found.setdefault((rel, fn), []).append(line)

unlisted = sorted(f"{k[0]}:{min(v)} {k[1]}" for k, v in found.items() if k not in ALLOWED)
check(not unlisted, f"1 no amounts / exchanges value read outside the {len(ALLOWED)} listed functions "
      f"(go through lib.portfolio.strategy_amounts / funded_names / strategy_venues)", unlisted)
stale = sorted(f"{f} {fn}" for f, fn in ALLOWED if (f, fn) not in found)
check(not stale, "1 every listed function still reads one (no stale row)", stale)
check(all(isinstance(r, str) and r.strip() for r in ALLOWED.values()), "1 every row has its reason")

# ── 2. the scanner itself ──
SNIPPETS = [
    ("def f(cfg):\n    return cfg['amounts'][name] > 0\n", True, "cfg['amounts'][name]"),
    ("def f(cfg):\n    return (cfg.get('amounts') or {}).get(name, 0) > 0\n", True, "(cfg.get('amounts') or {}).get"),
    ("def f(cfg):\n    ex = cfg.get('exchanges') or {}\n    return ex[name]\n", True, "a name assigned from exchanges"),
    ("def f(cfg):\n    a = dict(cfg['amounts'])\n    return [n for n, v in a.items() if v]\n", True, "dict(...).items()"),
    ("def f(amounts):\n    return amounts.get('x')\n", True, "a parameter named amounts"),
    ("def f(cfg):\n    a, ex = 1, cfg.get('exchanges')\n    return ex.get(n)\n", True, "a tuple assignment"),
    ("def f(cfg):\n    return sorted(cfg.get('amounts') or {})\n", False, "sorted(keys)"),
    ("def f(cfg):\n    return name in (cfg.get('exchanges') or {})\n", False, "`in`"),
    ("def f(cfg):\n    return set(cfg['amounts'])\n", False, "set(keys)"),
    ("def f(cfg):\n    s = strategy_amounts(cfg)\n    return s[name]\n", False, "strategy_amounts(...)"),
    ("def f(cfg):\n    cfg['amounts'][name] = 1\n", False, "a write"),
]
for src, want, what in SNIPPETS:
    check(bool(value_reads(src)) == want, f"2 scanner: {what} {'is' if want else 'is not'} a value read")

print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
