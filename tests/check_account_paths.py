"""Every state/ and manager/ path in lib/, manager/ and runtime/ is classed (spec multi-account-per-host v3 §4.3),
and a file each account keeps its own copy of goes through lib.accounts.p(). No network.

A path = a string literal "state/…" / "manager/…" (no spaces: messages and docstrings are not paths) or
os.path.join(…, "state", "<name>", …). Each one must match a row of CLASSES below; an unmatched one is red
(a new state file is classed when it is written, not found later).

ACCOUNT paths must be the direct argument of accounts.p(...). Batch A measures how far the code is from
that and stops it getting further: UNWRAPPED is the count per path today. More than that is red (a new
unwrapped use); fewer is red too, so the number is lowered with the change that wraps it. Batches B and C
take it to zero (the runtime's copies, runtime/ having no lib.accounts, with their own p()).

Run: cd blave-agent && .venv/bin/python tests/check_account_paths.py
"""
import ast
import os
import re
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIRS = ("lib", "manager", "runtime")
warnings.simplefilter("ignore", SyntaxWarning)  # a scanned file's own escape warnings
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


APPEND, KEYED, ACCOUNT, PASS, MACHINE, ONE_VENUE, CODE, ACCOUNT_DIRS = (
    "append-only, shared, rows carry `account`", "shared, keyed by account id", "one copy per account: accounts.p()",
    "close-all pass", "whole machine",
    "TW broker / paper: one account per venue per machine (coexist spec §2.1); desktop: one account (§4.2)",
    "a script or folder name, not state",
    "the per-account folders themselves (accounts.p's layout; an account's own HALT lives there)")
CLASSES = [
    (APPEND, r"manager/orders\.jsonl|state/orders_log\.lock|state/audit\.jsonl|state/events\.jsonl|manager/order_errors\.json|state/order_errors\.lock"),
    # state/local_reconcilers/<id>.lock|pid: the desktop daemon's per-account lock and pid file, named by account id
    (KEYED, r"manager/ledger_seed\.json|state/unplaced_reads\.json|state/ledger_seed\.lock|manager/account\.json|manager/flow_state\.json"
            r"|state/local_reconcilers"
            r"|manager/venue_ever_ok\.json|manager/hl_wallet_check\.json|manager/hl_vault_watch\.json|state/hl_expiry_told\.json"
            r"|state/account_identity\.json"),
    (ACCOUNT, r"manager/last_reconcile\.json|state/last_reconcile_left\.json|state/venue_account\.json|state/account_id_read\.json"
              r"|state/reconciler_outage\.json|state/signal_gate(_amounts|_books)?\.json|state/signal_wait_hold\.json"
              r"|state/first_signal_wait\.json|state/stale_share\.json|state/protect_legs\.json"
              r"|state/order_unconfirmed\.(json|lock)|state/execution/(inflight|round|kick|hold|hang_kill\.json"
              r"|hang_kills\.json|wake\.json|reject_backoff\.json)|manager/twap/|state/ledger_account_short\.json"
              r"|state/hand_close(_last)?\.(json|lock)|state/order_log_bad_lines\.json|state/book_check\.json|state/side_orders\.(jsonl|d)"
              r"|state/venue_reset_todo\.json|state/last_flatten\.json|state/flatten\.(lock|log)|state/close_all\.|state/entries_unanswered\.json|state/bitunix_tpsl"
              r"|state/hyperliquid_sent\.(json|lock)|state/coinw_(tpsl|sent|closes|fired|away|not_fired)|state/kucoin_(sent|stops)"
              r"|state/stockcoin_(rejected|stops|stop_successors\.json)|state/bitget_account_mode\.json"
              r"|state/heartbeat/reconciler(\.gated|_progress)?|state/reconciler_round_error\.json|state/reconciler\.pid|manager/spot_scope\.json"
              r"|state/downtime_pause\.json|state/signals_frozen\.json|state/unbound_account_state\.json"
              r"|state/contract_rollover_done\.json"),
    (PASS, r"state/close_all_pass\.json"),
    # state/hl_key_missing.json: lib/hl_sign's first-miss stamps, keyed by API wallet address (one per machine, any account)
    # state/hyperliquid_nonce.<signer>.lock: lib/order_hyperliquid's nonce lock, keyed by signer (one per machine, spec §4.5)
    # state/drawings, state/data_gaps.jsonl: what the user drew on a chart, and the data a line needed that Blave has not (lib/drawings)
    # state/close_symbol_asked.json|lock: what this turn asked the user before a close, each question with its account id in it
    (MACHINE, r"state/hl_key_missing\.json|state/hl_vault_watch\.lock|state/hyperliquid_nonce\.|state/HALT|state/flatten_all\.lock|state/reconciler_stopped\.json|state/reconciler_stop_mark|manager/portfolio_config\.json|manager/amounts\.ui\.json"
              r"|manager/credentials\.ui\.json|manager/accounts\.json(\.lock)?|state/deployments\.json"
              r"|state/workspace_update(\.json|\.lock|_job\.json)|state/logs/workspace_update\.log"
              r"|state/update_restart_pending\.json|state/runtime_caps\.json|state/drift_band\.json"
              r"|state/ui_(amounts_alert|amounts_event|credentials_alert)|state/accounts_runtime_missing"
              r"|state/execution/money_pids|state/locks|state/healthcheck_alerts\.json|state/heartbeat/?"
              r"|state/bar_wait/?|state/tw_settled\.json|state/iterate|state/preferences\.md|state/reply_lang|state/timezone"
              r"|state/transfer_in|state/version_events\.jsonl|state/watcher_heartbeat|state/data_access\.json"
              r"|state/clock_skew\.json|state/error_reports\.jsonl|manager/proposal\.json|manager/mgmt_progress\.json"
              r"|manager/ledger_migration\.json|state/contract_rollover\.json|state/unbind_after_close\.json"
              r"|state/drawings|state/data_gaps\.jsonl|state/close_symbol_asked\.(json|lock)"),
    (ONE_VENUE, r"state/(capital|president|sinopac|fubon|touchance)_[A-Za-z0-9_.]+|state/heartbeat/(capital|sinopac|fubon)_worker"
                r"|state/sinopac_orders|state/president_logs"
                r"|state/paper_[a-z_]+\.(json|lock)|state/local_(daemon|reconciler)\.(lock|pid)|state/reconciler\.log"),
    (CODE, r"manager/?|manager/[a-z_]+\.(py|sh|ps1)|manager/executors/?"),
    (ACCOUNT_DIRS, r"(state|manager)/accounts/?"),
]
_CLASS_RE = [(c, re.compile(f"(?:{r})")) for c, r in CLASSES]
_PATH_RE = re.compile(r"^(state|manager)(/[A-Za-z0-9_.\-]*)*$")

# batch A measured 69 uses of 37 paths; batch B wrapped lib/ and manager/. What is left is runtime/'s
# (batch C: the runtime imports no workspace code and gets its own p())
UNWRAPPED = {
    "manager/last_reconcile.json": 8,
    "state/execution/hold": 1, "state/execution/round": 1,
    "state/flatten.lock": 1, "state/flatten.log": 1,
    "state/reconciler.pid": 1, "state/signal_gate.json": 2,
}
# lib/ and manager/ are done: one unwrapped per-account path there is red, whatever UNWRAPPED says
DONE_DIRS = ("lib", "manager")


def _is_p_call(node):
    f = node.func
    return (isinstance(f, ast.Attribute) and f.attr == "p") or (isinstance(f, ast.Name) and f.id == "p")


def paths(src):
    """[(path, wrapped)] in `src`: literals and os.path.join(…, "state"|"manager", "<name>", …)."""
    tree = ast.parse(src)
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            c._parent = n
    out, in_join = [], set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "join":
            parts = []
            for a in n.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    if parts or a.value in ("state", "manager"):
                        parts.append(a.value)
                        in_join.add(id(a))
                elif parts:
                    break
            if len(parts) > 1:
                out.append(("/".join(parts), isinstance(n._parent, ast.Call) and _is_p_call(n._parent)))
    for n in ast.walk(tree):
        if (isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in in_join
                and "/" in n.value and _PATH_RE.match(n.value)):
            par = n._parent
            out.append((n.value, isinstance(par, ast.Call) and _is_p_call(par) and par.args and par.args[0] is n))
    return out


def classify(path):
    hit = [c for c, r in _CLASS_RE if r.fullmatch(path)]
    return hit[0] if len(hit) == 1 else None if not hit else "ambiguous"


unclassed, ambiguous, unwrapped, done_left = set(), set(), {}, set()
for d in DIRS:
    for f in sorted(os.listdir(os.path.join(ROOT, d))):
        if not f.endswith(".py"):
            continue
        rel = f"{d}/{f}"
        for path, wrapped in paths(open(os.path.join(ROOT, rel), encoding="utf-8").read()):
            c = classify(path)
            if c is None:
                unclassed.add(f"{rel}: {path}")
            elif c == "ambiguous":
                ambiguous.add(f"{rel}: {path}")
            elif c == ACCOUNT and not wrapped:
                unwrapped[path] = unwrapped.get(path, 0) + 1
                if d in DONE_DIRS:
                    done_left.add(f"{rel}: {path}")

check(not unclassed, "every state/ and manager/ path is classed (§4.3)", sorted(unclassed))
check(not done_left, "lib/ and manager/: every per-account path goes through accounts.p() (batch B)", sorted(done_left))
check(not ambiguous, "no path matches two classes", sorted(ambiguous))
grew = {k: (v, UNWRAPPED.get(k, 0)) for k, v in unwrapped.items() if v > UNWRAPPED.get(k, 0)}
check(not grew, "no new per-account path outside accounts.p() (count now, allowed)", grew)
shrank = {k: (unwrapped.get(k, 0), v) for k, v in UNWRAPPED.items() if unwrapped.get(k, 0) < v}
check(not shrank, "UNWRAPPED is not above today's count — lower it with the change (count now, listed)", shrank)
print(f"per-account paths outside accounts.p(): {sum(unwrapped.values())} uses of {len(unwrapped)} paths "
      f"(batch B / C take this to 0)")

# the scanner itself
SNIPPETS = [
    ('X = "state/protect_legs.json"\n', ("state/protect_legs.json", False)),
    ('X = accounts.p("state/protect_legs.json")\n', ("state/protect_legs.json", True)),
    ('X = os.path.join(WS, "state", "venue_account.json")\n', ("state/venue_account.json", False)),
    ('X = accounts.p(os.path.join("state", "venue_account.json"))\n', ("state/venue_account.json", True)),
]
for src, want in SNIPPETS:
    check(paths(src) == [want], f"scanner: {src.strip()} → {want}", paths(src))
check(paths('raise X("state/HALT is set (")\n') == [] and classify("state/unknown_new.json") is None,
      "scanner: a message is not a path; an unknown path is unclassed")

print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
